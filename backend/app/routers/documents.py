"""Document (job) endpoints."""
from __future__ import annotations

from datetime import timedelta
import json
import os
from pathlib import Path
import tempfile

import cv2
import fitz
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..arabic import clean_ocr_text, is_rtl_text, normalize_for_search
from ..config import get_settings
from ..db import get_db
from ..models import Document, Page, Task, TokenUsage, Upload, utcnow
from ..ocr.base import OCRLine, build_ocr_result, clamp_bbox, split_line_to_words
from ..ocr.router import is_engine_available, queue_for_engine
from ..pipeline.processor import render_pdf_page_bgr
from ..schemas import (
    PRESETS,
    BrowserOcrSubmitIn,
    DocumentCreate,
    DocumentOut,
    DocumentPatch,
    ProcessingSettings,
    RunOcrIn,
)
from ..services import queue
from ..services.pdf_validate import validate_pdf
from ..storage import doc_prefix, get_storage, page_key, source_key, upload_dir

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
settings = get_settings()

ACTIVE = {"queued", "ingesting", "processing", "assembling"}


def to_out(db: Session, d: Document) -> DocumentOut:
    total = d.total_pages or d.source_page_count or 0
    finished = d.done_pages + d.failed_pages
    counts = dict(
        db.query(Page.status, func.count(Page.id))
        .filter(Page.document_id == d.id, Page.deleted.is_(False))
        .group_by(Page.status)
        .all()
    )
    active_left = (
        counts.get("pending", 0)
        + counts.get("processing", 0)
        + counts.get("ocr_pending", 0)
        + counts.get("ocr", 0)
    )
    doc_s = d.settings or {}
    batch_total = int(doc_s.get("_batch_total") or 0)
    progress = 0.0
    if d.status in ("completed", "completed_with_errors"):
        progress = 100.0
    elif d.status == "processing" and batch_total > 0:
        batch_done = max(0, batch_total - active_left)
        progress = min(99.0, 100.0 * batch_done / batch_total)
    elif total:
        progress = min(99.0, 100.0 * finished / total)
    eta = None
    if d.started_at and d.status in ACTIVE and active_left > 0:
        done_for_eta = max(0, batch_total - active_left) if batch_total > 0 else finished
        if done_for_eta > 0:
            elapsed = (utcnow() - d.started_at).total_seconds()
            eta = int(elapsed / done_for_eta * active_left)
    first_page = (
        db.query(Page.id)
        .filter(Page.document_id == d.id, Page.deleted.is_(False))
        .order_by(Page.order_key, Page.sub_index)
        .first()
    )
    ocr_done = (
        db.query(func.count(Page.id))
        .filter(
            Page.document_id == d.id,
            Page.deleted.is_(False),
            (Page.ocr_engine.isnot(None)) | (Page.text_edited.is_(True)),
        )
        .scalar()
        or 0
    )
    return DocumentOut(
        id=d.id,
        title=d.title,
        status=d.status,
        source_page_count=d.source_page_count,
        total_pages=total,
        done_pages=d.done_pages,
        failed_pages=d.failed_pages,
        progress=round(progress, 1),
        eta_seconds=eta,
        settings=d.settings or {},
        output_ready=bool(d.output_key) and get_storage().exists(d.output_key),
        output_size_bytes=d.output_size_bytes or 0,
        source_size_bytes=d.source_size_bytes or 0,
        error=d.error,
        created_at=d.created_at,
        started_at=d.started_at,
        finished_at=d.finished_at,
        expires_at=d.expires_at or (d.created_at + timedelta(hours=settings.document_ttl_hours) if d.created_at else None),
        stage_counts=counts,
        cover_page_id=first_page[0] if first_page else None,
        ocr_done_pages=int(ocr_done),
    )


def get_doc_or_404(db: Session, doc_id: str) -> Document:
    d = db.get(Document, doc_id)
    if not d:
        raise HTTPException(404, "المستند غير موجود")
    return d


def _quick_pdf_page_count(pdf_path: Path) -> int:
    try:
        with fitz.open(pdf_path) as pdf:
            return int(pdf.page_count)
    except Exception:  # noqa: BLE001
        return 0


def _finalize_new_document(
    db: Session,
    pdf_path: Path,
    filename: str,
    title_override: str | None,
    settings_obj: ProcessingSettings,
    page_count: int | None = None,
) -> Document:
    st = get_storage()
    s = settings_obj.model_dump()
    if s["preset"] in PRESETS:
        s.update(PRESETS[s["preset"]])
    title = (title_override or filename).rsplit(".pdf", 1)[0][:500] or "مستند PDF"
    n_pages = page_count if page_count is not None else _quick_pdf_page_count(pdf_path)
    d = Document(
        title=title,
        source_key="",
        settings=s,
        status="queued",
        source_page_count=n_pages,
        total_pages=n_pages,
    )
    db.add(d)
    db.flush()
    st.put_file(source_key(d.id), pdf_path, move=True)
    d.source_key = source_key(d.id)
    d.source_size_bytes = st.size(d.source_key)
    d.expires_at = utcnow() + timedelta(hours=settings.document_ttl_hours)
    queue.enqueue(db, "ingest", "cpu", document_id=d.id, priority=10)
    queue.log_event(db, d.id, "created", "تم استيراد الملف وإضافته إلى المكتبة")
    return d


@router.post("", response_model=DocumentOut)
def create_document(body: DocumentCreate, db: Session = Depends(get_db)):
    up = db.get(Upload, body.upload_id)
    if not up or up.status != "completed":
        raise HTTPException(400, "الرفع غير مكتمل")
    st = get_storage()
    pdf_path = st.path(f"{upload_dir(up.id)}/file.pdf")
    d = _finalize_new_document(db, pdf_path, up.filename, body.title, body.settings)
    st.delete_prefix(upload_dir(up.id))
    db.delete(up)
    db.commit()
    return to_out(db, d)


@router.post("/quick-import", response_model=DocumentOut)
async def quick_import_document(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    settings_json: str | None = Form(default=None),
    db: Session = Depends(get_db),
):
    """Single-request fast PDF import (skips 4-step chunk dance for small/medium files)."""
    fname = (file.filename or "document.pdf")[:500]
    if not fname.lower().endswith(".pdf"):
        raise HTTPException(400, "يُقبل فقط ملفات PDF")

    parsed_settings = ProcessingSettings()
    if settings_json:
        try:
            parsed_settings = ProcessingSettings.model_validate(json.loads(settings_json))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(422, f"إعدادات غير صالحة: {e}") from e

    max_bytes = settings.max_upload_mb * 1024 * 1024
    st = get_storage()
    tmp_dir = st.path("uploads")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="quick_", suffix=".pdf", dir=str(tmp_dir))
    tmp_path = Path(tmp_name)
    total = 0
    first_chunk = True
    try:
        with os.fdopen(fd, "wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                if first_chunk:
                    first_chunk = False
                    if not chunk.startswith(b"%PDF-"):
                        raise HTTPException(400, "الملف ليس PDF صالحاً")
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(413, f"الحد الأقصى لحجم الملف {settings.max_upload_mb} ميجابايت")
                out.write(chunk)
        if total == 0:
            raise HTTPException(400, "الملف فارغ")
        try:
            info = validate_pdf(tmp_path, settings.max_pages)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

        d = _finalize_new_document(
            db,
            tmp_path,
            fname,
            title,
            parsed_settings,
            page_count=int(info.get("page_count") or 0),
        )
        db.commit()
        return to_out(db, d)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


@router.get("", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db)):
    docs = db.query(Document).order_by(Document.created_at.desc()).limit(200).all()
    return [to_out(db, d) for d in docs]


@router.get("/{doc_id}", response_model=DocumentOut)
def get_document(doc_id: str, db: Session = Depends(get_db)):
    return to_out(db, get_doc_or_404(db, doc_id))


@router.patch("/{doc_id}", response_model=DocumentOut)
def patch_document(doc_id: str, body: DocumentPatch, db: Session = Depends(get_db)):
    d = get_doc_or_404(db, doc_id)
    t = body.title.strip()
    if t:
        d.title = t[:500]
        db.commit()
    return to_out(db, d)


@router.get("/{doc_id}/cover")
def document_cover(doc_id: str, db: Session = Depends(get_db)):
    """Serve Page 1 cover image for the vFlat Library card (renders immediately from source.pdf if needed)."""
    d = get_doc_or_404(db, doc_id)
    st = get_storage()
    first = (
        db.query(Page)
        .filter(Page.document_id == d.id, Page.deleted.is_(False))
        .order_by(Page.order_key, Page.sub_index)
        .first()
    )
    if first:
        for name in ("clean_thumb.webp", "thumb.webp"):
            k = page_key(d.id, first.id, name)
            if st.exists(k):
                return FileResponse(st.path(k), media_type="image/webp", headers={"Cache-Control": "no-cache"})

    cover_k = f"{doc_prefix(d.id)}/cover.webp"
    if not st.exists(cover_k):
        if not st.exists(d.source_key):
            raise HTTPException(404, "الغلاف غير جاهز")
        bgr, _, _ = render_pdf_page_bgr(st.path(d.source_key), 0, dpi=110)
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        pil = Image.fromarray(rgb)
        p = st.path(cover_k)
        p.parent.mkdir(parents=True, exist_ok=True)
        pil.save(p, format="WEBP", quality=78)
    return FileResponse(st.path(cover_k), media_type="image/webp", headers={"Cache-Control": "no-cache"})


@router.post("/{doc_id}/run-ocr", response_model=DocumentOut)
def run_ocr_on_document(doc_id: str, body: RunOcrIn, db: Session = Depends(get_db)):
    """Triggered by the vFlat [T] 'نص' action bar button to recognize text across pages."""
    d = get_doc_or_404(db, doc_id)
    doc_s = dict(d.settings or {})
    from ..secrets import get_ocr_mode

    mode = get_ocr_mode(db=db)
    default_eng = "gemini_hybrid" if mode == "cloud_only" else "surya"
    engine = body.ocr_engine or doc_s.get("ocr_engine") or default_eng
    if engine == "gemini_browser":
        raise HTTPException(
            422,
            "محرك «Gemini مباشر من جهازك» يعمل مباشرة من متصفح جهازك — استخدم زر بدء الاستخراج من الواجهة.",
        )
    if not is_engine_available(engine):
        if engine in ("surya", "qari_hybrid"):
            if mode == "cloud_only":
                raise HTTPException(
                    422,
                    f"الخادم يعمل بوضع API فقط حالياً — اختر محركاً سحابياً (Gemini / Vision / Azure) أو فعّل الوضع الهجين (محلي + API) من الإعدادات واربط جهازك المحلي.",
                )
            raise HTTPException(
                422,
                f"محرك القراءة المحلي ({engine}) غير متصل — شغّل جسر GPU المحلي عبر connect_local_gpu.ps1 أو ثبّت النماذج المحلية، أو استخدم محرك API سحابي.",
            )
        raise HTTPException(
            422,
            f"محرك القراءة السحابي ({engine}) غير مفعّل بعد — أضف مفتاح API من خيار «مفاتيح API» في الواجهة.",
        )
    doc_s["ocr_engine"] = engine
    doc_s["auto_ocr"] = True
    if body.token_saver is not None:
        doc_s["token_saver"] = body.token_saver
    if body.text_only is not None:
        doc_s["text_only"] = body.text_only
    if body.ocr_batch_size is not None:
        doc_s["ocr_batch_size"] = max(1, min(4, int(body.ocr_batch_size)))
    if body.preset and body.preset in PRESETS:
        doc_s["preset"] = body.preset
        doc_s.update(PRESETS[body.preset])
    d.settings = doc_s

    q = db.query(Page).filter(Page.document_id == d.id, Page.deleted.is_(False))
    if body.scope == "selected":
        if not body.page_ids:
            raise HTTPException(400, "يرجى تحديد صفحة واحدة على الأقل للتحويل")
        q = q.filter(Page.id.in_(body.page_ids))
    elif body.scope == "unrecognized":
        q = q.filter((Page.ocr_engine.is_(None)) | (Page.status.in_(["imported", "failed", "enhanced"])))
    targets = q.order_by(Page.order_key, Page.sub_index).all()
    if not targets:
        return to_out(db, d)

    doc_s["_batch_total"] = len(targets)
    d.settings = doc_s
    d.started_at = utcnow()

    st = get_storage()
    ocr_q = queue_for_engine(engine)
    for idx, p in enumerate(targets):
        if p.status in ("done", "enhanced"):
            d.done_pages = max(0, d.done_pages - 1)
        elif p.status == "failed":
            d.failed_pages = max(0, d.failed_pages - 1)
        p.error = None
        has_clean_img = st.exists(page_key(d.id, p.id, "clean_full.png")) or st.exists(page_key(d.id, p.id, "clean.webp"))
        if body.re_enhance or not has_clean_img:
            p.status = "pending"
            queue.enqueue(db, "process_page", "cpu", document_id=d.id, page_id=p.id, priority=15 + idx)
        else:
            p.status = "ocr_pending"
            queue.enqueue(
                db,
                "ocr_page",
                ocr_q,
                document_id=d.id,
                page_id=p.id,
                payload={
                    "engine": engine,
                    "token_saver": bool(doc_s.get("token_saver", True)),
                    "text_only": bool(doc_s.get("text_only", False)),
                    "batch_size": max(1, min(4, int(doc_s.get("ocr_batch_size") or settings.gemini_batch_pages))),
                },
                priority=15 + idx,
            )

    d.status = "processing"
    d.finished_at = None
    queue.log_event(db, d.id, "ocr_started", f"بدء استخراج النص ({engine}) لـ {len(targets)} صفحة")
    db.commit()
    return to_out(db, d)


@router.post("/{doc_id}/browser-ocr-results", response_model=DocumentOut)
def submit_browser_ocr_results(doc_id: str, body: BrowserOcrSubmitIn, db: Session = Depends(get_db)):
    """Save OCR results produced directly by the user's browser (Client-Side Direct Gemini OCR)."""
    d = get_doc_or_404(db, doc_id)
    st = get_storage()
    saved_count = 0

    for item in body.results:
        page = db.get(Page, item.page_id)
        if not page or page.document_id != d.id or page.deleted:
            continue

        # Cancel any stale queued/running server OCR tasks for this page
        db.query(Task).filter(
            Task.page_id == page.id,
            Task.kind == "ocr_page",
            Task.status.in_(["pending", "running"]),
        ).update({"status": "cancelled"}, synchronize_session=False)

        ocr_lines: list[OCRLine] = []
        if item.lines:
            n = max(1, len(item.lines))
            for idx, ln in enumerate(item.lines):
                txt = clean_ocr_text(ln.text)
                if not txt:
                    continue
                if ln.bbox and len(ln.bbox) == 4:
                    bbox = clamp_bbox([float(v) for v in ln.bbox])
                else:
                    bbox = clamp_bbox([0.04, idx / n, 0.96, (idx + 1) / n])
                conf = max(0.0, min(1.0, float(ln.confidence or 0.97)))
                ocr_lines.append(
                    OCRLine(
                        text=txt,
                        bbox=bbox,
                        confidence=conf,
                        rtl=is_rtl_text(txt),
                        words=split_line_to_words(txt, bbox, conf),
                    )
                )
        elif item.raw_text:
            raw_lines = [clean_ocr_text(s) for s in item.raw_text.splitlines() if clean_ocr_text(s)]
            n = max(1, len(raw_lines))
            for idx, txt in enumerate(raw_lines):
                bbox = clamp_bbox([0.04, idx / n, 0.96, (idx + 1) / n])
                ocr_lines.append(
                    OCRLine(
                        text=txt,
                        bbox=bbox,
                        confidence=0.97,
                        rtl=is_rtl_text(txt),
                        words=split_line_to_words(txt, bbox, 0.97),
                    )
                )

        usage_dict: dict = {
            "model": item.model or "gemini-3.5-flash-lite",
            "prompt_tokens": max(0, int(item.prompt_tokens)),
            "output_tokens": max(0, int(item.output_tokens)),
            "thoughts_tokens": max(0, int(item.thoughts_tokens)),
            "total_tokens": max(0, int(item.total_tokens)),
        }
        if item.skipped_blank:
            usage_dict["skipped_blank"] = True

        res = build_ocr_result(ocr_lines, engine="gemini_browser", usage=usage_dict)
        st.put_bytes(
            page_key(d.id, page.id, "ocr.json"),
            json.dumps(res.to_dict(), ensure_ascii=False).encode("utf-8"),
        )
        page.raw_text = clean_ocr_text(res.text)
        page.search_text = normalize_for_search(page.raw_text)
        page.avg_confidence = round(float(res.avg_confidence), 4)
        page.ocr_engine = "gemini_browser"
        page.status = "done"
        page.error = None
        page.text_edited = False

        total_t = usage_dict["total_tokens"]
        page.timings = {
            **(page.timings or {}),
            "ocr_s": round(max(0.0, float(item.elapsed_s)), 3),
            **({"tokens": total_t, "token_usage": usage_dict} if total_t > 0 else {}),
        }
        if total_t > 0:
            db.add(
                TokenUsage(
                    document_id=d.id,
                    document_title=d.title,
                    page_id=page.id,
                    page_number=int(page.source_index) + 1,
                    engine="gemini_browser",
                    model=usage_dict["model"],
                    prompt_tokens=usage_dict["prompt_tokens"],
                    output_tokens=usage_dict["output_tokens"],
                    thoughts_tokens=usage_dict["thoughts_tokens"],
                    total_tokens=total_t,
                )
            )
        saved_count += 1

    # Flush updated page statuses before recounting document progress/assembly state
    db.flush()

    # Recompute document counters accurately
    d.done_pages = (
        db.query(func.count(Page.id))
        .filter(Page.document_id == d.id, Page.deleted.is_(False), Page.status.in_(["done", "enhanced"]))
        .scalar()
        or 0
    )
    d.failed_pages = (
        db.query(func.count(Page.id))
        .filter(Page.document_id == d.id, Page.deleted.is_(False), Page.status == "failed")
        .scalar()
        or 0
    )

    if saved_count > 0:
        queue.log_event(
            db,
            d.id,
            "browser_ocr_saved",
            f"تم حفظ نص {saved_count} صفحة عبر Gemini من متصفح جهازك",
        )

    if body.finalize and d.status != "cancelled":
        active_left = (
            db.query(func.count(Page.id))
            .filter(
                Page.document_id == d.id,
                Page.deleted.is_(False),
                Page.status.in_(["pending", "processing", "ocr_pending", "ocr"]),
            )
            .scalar()
            or 0
        )
        if active_left == 0:
            d.status = "assembling"
            d.finished_at = None
            queue.enqueue(db, "assemble", "cpu", document_id=d.id, priority=5)
            queue.log_event(db, d.id, "assembling", "جاري تجميع ملف PDF القابل للبحث بعد استخراج النص من متصفحك")

    db.commit()
    return to_out(db, d)


@router.post("/{doc_id}/pause", response_model=DocumentOut)
def pause(doc_id: str, db: Session = Depends(get_db)):
    d = get_doc_or_404(db, doc_id)
    if d.status in ("processing", "queued", "ingesting"):
        d.settings = {**(d.settings or {}), "_resume_status": d.status}
        d.status = "paused"
        queue.log_event(db, d.id, "paused", "تم إيقاف المعالجة مؤقتاً")
        db.commit()
    return to_out(db, d)


@router.post("/{doc_id}/resume", response_model=DocumentOut)
def resume(doc_id: str, db: Session = Depends(get_db)):
    d = get_doc_or_404(db, doc_id)
    if d.status == "paused":
        s = dict(d.settings or {})
        d.status = s.pop("_resume_status", "processing")
        d.settings = s
        queue.log_event(db, d.id, "resumed", "تم استئناف المعالجة")
        db.commit()
        _maybe_finish(db, d)
    return to_out(db, d)


@router.post("/{doc_id}/cancel", response_model=DocumentOut)
def cancel(doc_id: str, db: Session = Depends(get_db)):
    d = get_doc_or_404(db, doc_id)
    if d.status in ACTIVE or d.status == "paused":
        d.status = "cancelled"
        queue.cancel_document_tasks(db, d.id)
        queue.log_event(db, d.id, "cancelled", "تم إلغاء المعالجة", level="warning")
        db.commit()
    return to_out(db, d)


@router.post("/{doc_id}/retry-failed", response_model=DocumentOut)
def retry_failed(doc_id: str, db: Session = Depends(get_db)):
    d = get_doc_or_404(db, doc_id)
    failed = db.query(Page).filter(Page.document_id == d.id, Page.status == "failed", Page.deleted.is_(False)).all()
    if not failed:
        return to_out(db, d)
    for p in failed:
        p.status = "pending"
        p.error = None
        p.retry_count += 1
        queue.enqueue(db, "process_page", "cpu", document_id=d.id, page_id=p.id, priority=20)
    d.failed_pages = max(0, d.failed_pages - len(failed))
    d.status = "processing"
    d.finished_at = None
    queue.log_event(db, d.id, "retry", f"إعادة معالجة {len(failed)} صفحة فاشلة")
    db.commit()
    return to_out(db, d)


@router.post("/{doc_id}/rebuild", response_model=DocumentOut)
def rebuild(doc_id: str, db: Session = Depends(get_db)):
    """Re-assemble the searchable PDF after manual edits (rotation, order, text, deletions)."""
    d = get_doc_or_404(db, doc_id)
    if d.status in ACTIVE:
        raise HTTPException(409, "المستند قيد المعالجة")
    d.status = "assembling"
    queue.enqueue(db, "assemble", "cpu", document_id=d.id, priority=5)
    db.commit()
    return to_out(db, d)


@router.delete("/{doc_id}")
def delete_document(doc_id: str, db: Session = Depends(get_db)):
    d = get_doc_or_404(db, doc_id)
    queue.cancel_document_tasks(db, d.id)
    db.query(Task).filter(Task.document_id == d.id).delete()
    db.delete(d)
    db.commit()
    get_storage().delete_prefix(doc_prefix(doc_id))
    return {"deleted": True}


@router.get("/{doc_id}/download")
def download(doc_id: str, db: Session = Depends(get_db)):
    d = get_doc_or_404(db, doc_id)
    st = get_storage()
    if not d.output_key or not st.exists(d.output_key):
        raise HTTPException(404, "الملف الناتج غير جاهز بعد")
    return FileResponse(st.path(d.output_key), media_type="application/pdf", filename=f"{d.title}-searchable.pdf")


@router.get("/{doc_id}/source")
def source(doc_id: str, db: Session = Depends(get_db)):
    d = get_doc_or_404(db, doc_id)
    return FileResponse(get_storage().path(d.source_key), media_type="application/pdf", filename=f"{d.title}.pdf")


def _maybe_finish(db: Session, d: Document) -> None:
    """If no page is left unfinished, trigger assembly (used after resume)."""
    left = (
        db.query(func.count(Page.id))
        .filter(
            Page.document_id == d.id,
            Page.deleted.is_(False),
            Page.status.in_(["pending", "processing", "ocr_pending", "ocr"]),
        )
        .scalar()
    )
    if d.status == "processing" and left == 0 and d.total_pages:
        d.status = "assembling"
        queue.enqueue(db, "assemble", "cpu", document_id=d.id, priority=5)
        db.commit()
