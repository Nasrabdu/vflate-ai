"""Background worker engine (CPU + GPU + Cloud queues) for streaming 1,000-page PDF processing.

Run modes:
  python -m app.worker --mode all     # Runs CPU, GPU, and Cloud worker threads in one process (great for local PC)
  python -m app.worker --mode cpu     # Dedicated CPU ingest / enhance / assembly worker
  python -m app.worker --mode gpu     # Dedicated GPU OCR worker (Surya / Qari batching)
  python -m app.worker --mode cloud   # Dedicated Cloud API OCR worker (concurrent HTTP)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import socket
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

import fitz  # PyMuPDF
from PIL import Image
from sqlalchemy import func

from .arabic import clean_ocr_text, normalize_for_search
from .config import get_settings
from .db import SessionLocal, init_db
from .models import Document, Export, Page, Task, TokenUsage, utcnow
from .ocr.router import first_available_engine, queue_for_engine, run_ocr_batch
from .pipeline.classifier import classify_pdf_page
from .pipeline.exporters import run_export
from .pipeline.pdf_builder import build_searchable_pdf
from .pipeline.processor import process_page_image, render_pdf_page_bgr, save_preview_assets
from .pipeline.spread_split import detect_spread_split
from .services import queue
from .storage import get_storage, page_key

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("vflate.worker")
settings = get_settings()

_stop = threading.Event()


def _effective_settings(doc: Document, page: Page) -> dict:
    return {**(doc.settings or {}), **(page.overrides or {})}


def _check_and_trigger_assembly(db, doc_id: str) -> None:
    """Recompute document counters from Page table and enqueue assembly when all pages finish."""
    doc = db.get(Document, doc_id)
    if not doc or doc.status in ("cancelled", "paused", "assembling", "completed", "completed_with_errors"):
        return

    counts = dict(
        db.query(Page.status, func.count(Page.id))
        .filter(Page.document_id == doc_id, Page.deleted.is_(False))
        .group_by(Page.status)
        .all()
    )
    total = sum(counts.values())
    done = counts.get("done", 0) + counts.get("skipped", 0) + counts.get("enhanced", 0)
    failed = counts.get("failed", 0)
    active_remaining = (
        counts.get("pending", 0)
        + counts.get("processing", 0)
        + counts.get("ocr_pending", 0)
        + counts.get("ocr", 0)
    )
    doc.total_pages = total
    doc.done_pages = done
    doc.failed_pages = failed

    if total > 0 and active_remaining == 0 and doc.status == "processing":
        doc.status = "assembling"
        queue.enqueue(db, "assemble", "cpu", document_id=doc.id, priority=5)
        queue.log_event(db, doc.id, "assembling", f"اكتمل تحويل الصفحات ({done}) — جاري تجميع ملف PDF القابل للبحث...")
    db.commit()


# ---------------------------------------------------------------------------
# 1. INGEST: stream through up to 1,000 pages, classify & split spreads
# ---------------------------------------------------------------------------
def handle_ingest(task: Task) -> None:
    st = get_storage()
    with SessionLocal() as db:
        doc = db.get(Document, task.document_id)
        if not doc or doc.status == "cancelled":
            return
        doc.status = "ingesting"
        doc.started_at = doc.started_at or utcnow()
        queue.log_event(db, doc.id, "ingesting", "جاري تحليل صفحات ملف PDF...")
        db.commit()

        pdf_path = st.path(doc.source_key)
        doc_settings = doc.settings or {}
        split_mode = doc_settings.get("split_spreads", "auto")
        rtl_order = bool(doc_settings.get("rtl_order", True))
        keep_digital = bool(doc_settings.get("keep_digital_pages", True))
        auto_ocr = bool(doc_settings.get("auto_ocr", False))
        enqueued_any = False

        pdf = fitz.open(pdf_path)
        try:
            n_src = pdf.page_count
            doc.source_page_count = n_src
            db.commit()

            created_pages: list[Page] = []
            for src_idx in range(n_src):
                # Re-check cancellation periodically on huge 1,000-page books
                if src_idx % 25 == 0:
                    db.refresh(doc)
                    if doc.status == "cancelled":
                        return

                fitz_page = pdf[src_idx]
                rect = fitz_page.rect
                w_pt, h_pt = float(rect.width), float(rect.height)

                # Decide spread splitting on landscape / forced spreads (fast 96 DPI preview check)
                splits: list[tuple[str | None, list[float]]] = [(None, [0.0, 0.0, 1.0, 1.0])]
                if split_mode == "force" or (split_mode == "auto" and w_pt > h_pt * 1.18):
                    low_bgr, _, _ = render_pdf_page_bgr(pdf_path, src_idx, dpi=96)
                    splits = detect_spread_split(low_bgr, mode=split_mode, rtl_order=rtl_order)

                if len(splits) == 1:
                    p_type, native_payload = classify_pdf_page(fitz_page)
                    p = Page(
                        document_id=doc.id,
                        source_index=src_idx,
                        sub_index=0,
                        order_key=float(src_idx),
                        split_side=None,
                        status="pending" if auto_ocr else "imported",
                        page_type=p_type,
                        width_pt=w_pt,
                        height_pt=h_pt,
                    )
                    db.add(p)
                    db.flush()

                    if p_type == "blank":
                        p.status = "skipped"
                        p.raw_text = ""
                        p.search_text = ""
                        p.avg_confidence = 1.0
                    elif p_type == "digital" and keep_digital and native_payload:
                        # Fast path: native digital text already exists (0 OCR cost)
                        thumb_bgr, _, _ = render_pdf_page_bgr(pdf_path, src_idx, dpi=140)
                        save_preview_assets(doc.id, p.id, thumb_bgr, prefix="")
                        save_preview_assets(doc.id, p.id, thumb_bgr, prefix="clean")
                        p.width_px, p.height_px = thumb_bgr.shape[1], thumb_bgr.shape[0]
                        p.raw_text = clean_ocr_text(native_payload["text"])
                        p.search_text = normalize_for_search(p.raw_text)
                        p.avg_confidence = 1.0
                        p.ocr_engine = "native_pdf"
                        p.status = "done"
                        st.put_bytes(
                            page_key(doc.id, p.id, "ocr.json"),
                            json.dumps(native_payload, ensure_ascii=False).encode("utf-8"),
                        )
                    elif auto_ocr:
                        queue.enqueue(db, "process_page", "cpu", document_id=doc.id, page_id=p.id, priority=50 + src_idx)
                        enqueued_any = True
                    created_pages.append(p)
                else:
                    # Two-page spread split into 2 independent pages (RTL: right page = sub_index 0, left = 1)
                    for sub_i, (side, box) in enumerate(splits):
                        p = Page(
                            document_id=doc.id,
                            source_index=src_idx,
                            sub_index=sub_i,
                            order_key=float(src_idx) + sub_i * 0.5,
                            split_side=side,
                            status="pending" if auto_ocr else "imported",
                            page_type="scanned",
                            crop_box=box,
                            width_pt=w_pt * (box[2] - box[0]),
                            height_pt=h_pt * (box[3] - box[1]),
                        )
                        db.add(p)
                        db.flush()
                        if auto_ocr:
                            queue.enqueue(db, "process_page", "cpu", document_id=doc.id, page_id=p.id, priority=50 + src_idx)
                            enqueued_any = True
                        created_pages.append(p)

                # Commit every 20 pages so the frontend immediately sees pages & progress!
                if (src_idx + 1) % 20 == 0:
                    doc.total_pages = len(created_pages)
                    db.commit()

            doc.total_pages = len(created_pages)
            done_now = sum(1 for cp in created_pages if cp.status in ("done", "skipped"))
            doc.done_pages = done_now
            if enqueued_any:
                doc.status = "processing"
                queue.log_event(
                    db,
                    doc.id,
                    "ingested",
                    f"تم تفكيك {n_src} صفحة أصلية إلى {len(created_pages)} صفحة للمعالجة",
                    data={"source_pages": n_src, "total_pages": len(created_pages)},
                )
            else:
                doc.status = "ready" if done_now < len(created_pages) else "processing"
                queue.log_event(
                    db,
                    doc.id,
                    "ingested",
                    f"تم عرض {len(created_pages)} صفحة — حدد الصفحات المطلوبة أو اضغط «تحديد الكل» لتحويلها إلى نص",
                    data={"source_pages": n_src, "total_pages": len(created_pages)},
                )
            db.commit()
        finally:
            pdf.close()

        if doc.status == "processing":
            _check_and_trigger_assembly(db, doc.id)


# ---------------------------------------------------------------------------
# 2. PROCESS_PAGE (CPU): render + vFlat dewarp/shadow/B&W + SHA-256 cache check
# ---------------------------------------------------------------------------
def handle_process_page(task: Task) -> None:
    st = get_storage()
    with SessionLocal() as db:
        doc = db.get(Document, task.document_id)
        page = db.get(Page, task.page_id)
        if not doc or not page or doc.status == "cancelled" or page.deleted:
            return
        if page.status not in ("pending", "processing"):
            return

        page.status = "processing"
        queue.log_event(db, doc.id, "page_processing", "جاري تحسين الصفحة...", page_id=page.id)
        db.commit()

        eff = _effective_settings(doc, page)
        engine = eff.get("ocr_engine", "surya")
        pdf_path = st.path(doc.source_key)

        meta = process_page_image(
            doc_id=doc.id,
            page_id=page.id,
            pdf_path=pdf_path,
            source_index=page.source_index,
            crop_box=page.crop_box,
            rotation=page.rotation,
            effective_settings=eff,
        )
        page.width_px = meta["width_px"]
        page.height_px = meta["height_px"]
        page.width_pt = meta["width_pt"]
        page.height_pt = meta["height_pt"]
        page.content_sha256 = meta["sha256"]
        page.timings = {**(page.timings or {}), **meta["timings"]}

        # Check SHA-256 deduplication cache (same cleaned image + same engine already OCR'd)
        cached = (
            db.query(Page)
            .filter(
                Page.content_sha256 == page.content_sha256,
                Page.ocr_engine == engine,
                Page.status == "done",
                Page.id != page.id,
            )
            .first()
        )
        if cached and st.exists(page_key(cached.document_id, cached.id, "ocr.json")):
            ocr_bytes = st.get_bytes(page_key(cached.document_id, cached.id, "ocr.json"))
            st.put_bytes(page_key(doc.id, page.id, "ocr.json"), ocr_bytes)
            page.raw_text = cached.raw_text
            page.search_text = cached.search_text
            page.avg_confidence = cached.avg_confidence
            page.ocr_engine = engine
            page.status = "done"
            db.commit()
            _check_and_trigger_assembly(db, doc.id)
            return

        # Re-check in case user clicked Cancel on this page during image enhancement
        db.refresh(page)
        if page.status != "processing" or page.deleted:
            return

        auto_ocr = bool(eff.get("auto_ocr", True))
        chosen_engine = first_available_engine(engine) if auto_ocr else None
        if not chosen_engine:
            page.status = "enhanced"
            db.commit()
            _check_and_trigger_assembly(db, doc.id)
            return

        page.status = "ocr_pending"
        ocr_queue = queue_for_engine(chosen_engine)
        batch_sz = max(1, min(4, int(eff.get("ocr_batch_size") or settings.gemini_batch_pages)))
        queue.enqueue(
            db,
            "ocr_page",
            ocr_queue,
            document_id=doc.id,
            page_id=page.id,
            payload={
                "engine": chosen_engine,
                "token_saver": bool(eff.get("token_saver", True)),
                "text_only": bool(eff.get("text_only", False)),
                "batch_size": batch_sz,
            },
            priority=task.priority,
        )
        db.commit()


# ---------------------------------------------------------------------------
# 3. OCR_PAGE (GPU batching or Cloud parallel)
# ---------------------------------------------------------------------------
def handle_ocr_tasks(tasks: list[Task]) -> dict[int, str | None]:
    """Process 1..N OCR tasks grouped by engine so GPU workers batch efficiently.

    Returns {task_id: error_message_or_None}.
    """
    st = get_storage()
    errors: dict[int, str | None] = {t.id: None for t in tasks}

    # Group claimed tasks by (engine, token_saver, text_only) so GPU/Gemini batches share identical options
    groups: dict[tuple[str, bool, bool], list[tuple[Task, str, str, list[str], Path]]] = {}
    with SessionLocal() as db:
        for t in tasks:
            doc = db.get(Document, t.document_id)
            page = db.get(Page, t.page_id)
            if not doc or not page or doc.status == "cancelled" or page.deleted:
                continue
            if page.status not in ("ocr_pending", "ocr"):
                continue
            eff = _effective_settings(doc, page)
            tp = t.payload or {}
            engine = tp.get("engine") or eff.get("ocr_engine", "surya")
            token_saver = bool(tp["token_saver"]) if "token_saver" in tp else bool(eff.get("token_saver", True))
            text_only = bool(tp["text_only"]) if "text_only" in tp else bool(eff.get("text_only", False))
            langs = eff.get("languages") or ["ar", "en"]
            img_k = page_key(doc.id, page.id, "clean_full.png")
            if not st.exists(img_k):
                img_k = page_key(doc.id, page.id, "clean.webp")
            if not st.exists(img_k):
                errors[t.id] = "صورة الصفحة المعالجة غير موجودة"
                continue
            page.status = "ocr"
            queue.log_event(db, doc.id, "page_ocr", "جاري التعرف على النص...", page_id=page.id)
            groups.setdefault((engine, token_saver, text_only), []).append((t, doc.id, page.id, langs, st.path(img_k)))
        db.commit()

    touched_docs: set[str] = set()
    for (engine, token_saver, text_only), items in groups.items():
        t0 = time.perf_counter()
        pil_images = []
        try:
            for _, _, _, _, path in items:
                with Image.open(path) as im:
                    pil_images.append(im.convert("RGB").copy())
            langs = items[0][3]
            results = run_ocr_batch(
                engine,
                pil_images,
                languages=langs,
                options={"token_saver": token_saver, "text_only": text_only},
            )
            elapsed_each = round((time.perf_counter() - t0) / max(1, len(items)), 3)

            with SessionLocal() as db:
                for (t, doc_id, page_id, _, _), res in zip(items, results):
                    page = db.get(Page, page_id)
                    if not page or page.status != "ocr":
                        continue
                    data_dict = res.to_dict()
                    st.put_bytes(
                        page_key(doc_id, page_id, "ocr.json"),
                        json.dumps(data_dict, ensure_ascii=False).encode("utf-8"),
                    )
                    page.raw_text = clean_ocr_text(res.text)
                    page.search_text = normalize_for_search(page.raw_text)
                    page.avg_confidence = round(float(res.avg_confidence), 4)
                    page.ocr_engine = res.engine
                    page.status = "done"
                    page.error = None
                    usage = getattr(res, "usage", None) or {}
                    total_t = int(usage.get("total_tokens") or 0)
                    page.timings = {
                        **(page.timings or {}),
                        "ocr_s": elapsed_each,
                        **({"tokens": total_t, "token_usage": usage} if total_t > 0 else {}),
                    }
                    if total_t > 0:
                        doc_row = db.get(Document, doc_id)
                        db.add(
                            TokenUsage(
                                document_id=doc_id,
                                document_title=doc_row.title if doc_row else "",
                                page_id=page_id,
                                page_number=int(page.source_index) + 1,
                                engine=res.engine,
                                model=str(usage.get("model") or ""),
                                prompt_tokens=int(usage.get("prompt_tokens") or 0),
                                output_tokens=int(usage.get("output_tokens") or 0),
                                thoughts_tokens=int(usage.get("thoughts_tokens") or 0),
                                total_tokens=total_t,
                            )
                        )
                    touched_docs.add(doc_id)
                db.commit()
        except Exception as e:  # noqa: BLE001
            log.error("OCR batch failed (%s): %s\n%s", engine, e, traceback.format_exc())
            for t, doc_id, _, _, _ in items:
                errors[t.id] = str(e)
                touched_docs.add(doc_id)
        finally:
            for im in pil_images:
                im.close()

    with SessionLocal() as db:
        for doc_id in touched_docs:
            _check_and_trigger_assembly(db, doc_id)

    return errors


# ---------------------------------------------------------------------------
# 4. ASSEMBLE & EXPORT
# ---------------------------------------------------------------------------
def handle_assemble(task: Task) -> None:
    with SessionLocal() as db:
        doc = db.get(Document, task.document_id)
        if not doc or doc.status == "cancelled":
            return
        pages = (
            db.query(Page)
            .filter(Page.document_id == doc.id, Page.deleted.is_(False))
            .order_by(Page.order_key, Page.sub_index)
            .all()
        )
        out_k, out_sz = build_searchable_pdf(doc, pages, quality="balanced")
        doc.output_key = out_k
        doc.output_size_bytes = out_sz
        doc.finished_at = utcnow()
        doc.status = "completed_with_errors" if doc.failed_pages > 0 else "completed"
        queue.log_event(
            db,
            doc.id,
            "completed",
            f"اكتمل بناء ملف PDF القابل للبحث ({round(out_sz / (1024 * 1024), 2)} MB)",
            data={"size_bytes": out_sz, "done_pages": doc.done_pages, "failed_pages": doc.failed_pages},
        )
        db.commit()


def handle_export(task: Task) -> None:
    export_id = (task.payload or {}).get("export_id")
    with SessionLocal() as db:
        exp = db.get(Export, export_id)
        if not exp:
            return
        doc = db.get(Document, exp.document_id)
        if not doc:
            exp.status = "failed"
            exp.error = "المستند غير موجود"
            db.commit()
            return
        exp.status = "running"
        db.commit()
        try:
            pages = (
                db.query(Page)
                .filter(Page.document_id == doc.id, Page.deleted.is_(False))
                .order_by(Page.order_key, Page.sub_index)
                .all()
            )
            quality = (exp.options or {}).get("quality", "balanced")
            k, sz = run_export(doc, pages, exp.format, exp.id, quality=quality)
            exp.output_key = k
            exp.size_bytes = sz
            exp.status = "done"
            db.commit()
        except Exception as e:  # noqa: BLE001
            exp.status = "failed"
            exp.error = str(e)
            db.commit()
            raise


# ---------------------------------------------------------------------------
# Worker Loops
# ---------------------------------------------------------------------------
def _mark_page_failed_if_terminal(task: Task, err: str) -> None:
    if task.page_id:
        with SessionLocal() as db:
            p = db.get(Page, task.page_id)
            if p:
                p.status = "failed"
                p.error = err[:1000]
                queue.log_event(db, p.document_id, "page_failed", f"فشلت الصفحة: {err[:180]}", level="error", page_id=p.id)
                db.commit()
                _check_and_trigger_assembly(db, p.document_id)
    elif task.document_id and task.kind in ("ingest", "assemble"):
        with SessionLocal() as db:
            d = db.get(Document, task.document_id)
            if d:
                d.status = "failed"
                d.error = err[:2000]
                queue.log_event(db, d.id, "failed", f"فشلت المهمة: {err[:200]}", level="error")
                db.commit()


def cpu_loop(worker_id: str) -> None:
    log.info("CPU worker started: %s", worker_id)
    while not _stop.is_set():
        with SessionLocal() as db:
            tasks = queue.claim(db, worker_id, queues=["cpu"], limit=1)
        if not tasks:
            _stop.wait(0.6)
            continue
        t = tasks[0]
        try:
            if t.kind == "ingest":
                handle_ingest(t)
            elif t.kind == "process_page":
                handle_process_page(t)
            elif t.kind == "assemble":
                handle_assemble(t)
            elif t.kind == "export":
                handle_export(t)
            with SessionLocal() as db:
                db_t = db.get(Task, t.id)
                if db_t:
                    queue.complete(db, db_t)
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
            log.error("CPU task %s (%s) failed: %s\n%s", t.id, t.kind, err, traceback.format_exc())
            with SessionLocal() as db:
                db_t = db.get(Task, t.id)
                retrying = queue.fail(db, db_t, err) if db_t else False
            if not retrying:
                _mark_page_failed_if_terminal(t, err)


def gpu_loop(worker_id: str) -> None:
    log.info("GPU OCR worker started: %s (batch=%d)", worker_id, settings.gpu_batch_pages)
    while not _stop.is_set():
        with SessionLocal() as db:
            tasks = queue.claim(db, worker_id, queues=["gpu"], kinds=["ocr_page"], limit=settings.gpu_batch_pages)
        if not tasks:
            _stop.wait(0.8)
            continue
        errs = handle_ocr_tasks(tasks)
        for t in tasks:
            err = errs.get(t.id)
            with SessionLocal() as db:
                db_t = db.get(Task, t.id)
                if not db_t:
                    continue
                if err is None:
                    queue.complete(db, db_t)
                else:
                    retrying = queue.fail(db, db_t, err)
                    if not retrying:
                        _mark_page_failed_if_terminal(t, err)


def cloud_loop(worker_id: str) -> None:
    max_batch = max(1, min(4, int(settings.gemini_batch_pages)))
    claim_limit = max(settings.cloud_concurrency, settings.cloud_concurrency * max_batch)
    log.info(
        "Cloud OCR worker started: %s (concurrency=%d, gemini_batch=%d)",
        worker_id,
        settings.cloud_concurrency,
        max_batch,
    )
    with ThreadPoolExecutor(max_workers=settings.cloud_concurrency) as pool:
        while not _stop.is_set():
            with SessionLocal() as db:
                tasks = queue.claim(db, worker_id, queues=["cloud"], kinds=["ocr_page"], limit=claim_limit)
            if not tasks:
                _stop.wait(1.0)
                continue

            # Pack gemini_hybrid tasks with matching (token_saver, text_only) into batches of 1..4 pages per API call
            buckets: dict[tuple[str, bool, bool, int], list[Task]] = {}
            for t in tasks:
                tp = t.payload or {}
                eng = str(tp.get("engine") or "gemini_hybrid")
                if eng == "gemini_hybrid":
                    bsz = max(1, min(4, int(tp.get("batch_size") or max_batch)))
                    key = (eng, bool(tp.get("token_saver", True)), bool(tp.get("text_only", False)), bsz)
                else:
                    key = (eng, False, False, 1)
                buckets.setdefault(key, []).append(t)

            batches: list[list[Task]] = []
            for (_, _, _, bsz), b_tasks in buckets.items():
                for i in range(0, len(b_tasks), bsz):
                    batches.append(b_tasks[i : i + bsz])

            def _run_batch(batch_tasks: list[Task]):
                errs = handle_ocr_tasks(batch_tasks)
                for task in batch_tasks:
                    err = errs.get(task.id)
                    with SessionLocal() as db:
                        db_t = db.get(Task, task.id)
                        if not db_t:
                            continue
                        if err is None:
                            queue.complete(db, db_t)
                        else:
                            retrying = queue.fail(db, db_t, err)
                            if not retrying:
                                _mark_page_failed_if_terminal(task, err)

            futs = [pool.submit(_run_batch, b) for b in batches]
            for f in futs:
                f.result()


def reaper_loop() -> None:
    """Periodically requeue stale tasks locked by crashed workers and clean expired documents (48h retention)."""
    from .services.retention import cleanup_expired_storage

    tick = 0
    while not _stop.is_set():
        try:
            with SessionLocal() as db:
                n = queue.requeue_stale(db)
                if n:
                    log.warning("Requeued %d stale tasks", n)
                if tick % 20 == 0:  # immediately on startup and every ~10 minutes
                    cleanup_expired_storage(db)
                tick += 1
        except Exception as e:  # noqa: BLE001
            log.error("Reaper error: %s", e)
        _stop.wait(30.0)


def main() -> None:
    parser = argparse.ArgumentParser(description="Vflate PDF Studio Worker")
    parser.add_argument(
        "--mode",
        choices=["all", "vps", "cpu", "gpu", "cloud"],
        default="all",
        help="vps = cpu + cloud + reaper (leaves gpu queue for optional remote local-GPU bridge)",
    )
    parser.add_argument("--cpu-threads", type=int, default=max(1, min(4, (os.cpu_count() or 2) // 2)))
    args = parser.parse_args()

    init_db()
    host = f"{socket.gethostname()}-{os.getpid()}"

    def _sig(*_):
        log.info("Shutting down workers gracefully...")
        _stop.set()

    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)

    threads: list[threading.Thread] = [threading.Thread(target=reaper_loop, name="reaper", daemon=True)]
    if args.mode in ("all", "vps", "cpu"):
        for i in range(args.cpu_threads):
            threads.append(threading.Thread(target=cpu_loop, args=(f"{host}-cpu-{i}",), name=f"cpu-{i}", daemon=True))
    if args.mode in ("all", "gpu"):
        threads.append(threading.Thread(target=gpu_loop, args=(f"{host}-gpu-0",), name="gpu-0", daemon=True))
    if args.mode in ("all", "vps", "cloud"):
        threads.append(threading.Thread(target=cloud_loop, args=(f"{host}-cloud-0",), name="cloud-0", daemon=True))

    for th in threads:
        th.start()
    log.info("Worker pool running in mode=%s (%d threads).", args.mode, len(threads))

    while not _stop.is_set():
        time.sleep(0.5)
    for th in threads:
        th.join(timeout=5.0)


if __name__ == "__main__":
    main()
