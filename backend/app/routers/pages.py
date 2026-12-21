"""Page endpoints for the vFlat page containers grid and review studio."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..arabic import clean_ocr_text, normalize_for_search
from ..db import get_db
from ..models import Document, Page, Task
from ..pipeline.processor import render_pdf_page_bgr, save_preview_assets
from ..schemas import BatchPagesIn, PageDetail, PageOut, PagePatch, ReorderIn, ReprocessIn
from ..services import queue
from ..storage import get_storage, page_key

router = APIRouter(prefix="/api/v1", tags=["pages"])

IMAGE_KINDS = {"thumb": "thumb.webp", "clean_thumb": "clean_thumb.webp", "orig": "orig.webp", "clean": "clean.webp"}


def page_out(p: Page, index: int, detail: bool = False) -> dict:
    st = get_storage()
    has_text = bool((p.raw_text or "").strip()) or (p.status == "done" and bool(p.ocr_engine))
    return dict(
        id=p.id,
        index=index,
        source_index=p.source_index,
        sub_index=p.sub_index,
        split_side=p.split_side,
        status=p.status,
        page_type=p.page_type,
        width_px=p.width_px,
        height_px=p.height_px,
        rotation=p.rotation,
        avg_confidence=p.avg_confidence,
        ocr_engine=p.ocr_engine,
        text_edited=p.text_edited,
        error=p.error,
        has_clean=st.exists(page_key(p.document_id, p.id, "clean.webp")),
        has_text=has_text,
        text_preview=(p.raw_text or "")[:140],
    )


def _ordered_pages(db: Session, doc_id: str) -> list[Page]:
    return (
        db.query(Page)
        .filter(Page.document_id == doc_id, Page.deleted.is_(False))
        .order_by(Page.order_key, Page.sub_index)
        .all()
    )


@router.get("/documents/{doc_id}/pages", response_model=list[PageOut])
def list_pages(
    doc_id: str,
    offset: int = 0,
    limit: int = Query(1000, le=1000),
    status: str | None = None,
    db: Session = Depends(get_db),
):
    pages = _ordered_pages(db, doc_id)
    out = [page_out(p, i + 1) for i, p in enumerate(pages)]
    if status == "attention":
        out = [
            o
            for o in out
            if o["status"] in ("failed", "enhanced")
            or not o["has_text"]
            or (o["avg_confidence"] is not None and o["avg_confidence"] < 0.8)
        ]
    elif status == "unrecognized":
        out = [o for o in out if not o["has_text"]]
    elif status:
        out = [o for o in out if o["status"] == status]
    return out[offset : offset + limit]


def _get_page(db: Session, page_id: str) -> Page:
    p = db.get(Page, page_id)
    if not p:
        raise HTTPException(404, "الصفحة غير موجودة")
    return p


@router.get("/pages/{page_id}", response_model=PageDetail)
def page_detail(page_id: str, db: Session = Depends(get_db)):
    p = _get_page(db, page_id)
    pages = _ordered_pages(db, p.document_id)
    idx = next((i + 1 for i, x in enumerate(pages) if x.id == p.id), 0)
    st = get_storage()
    lines: list = []
    k = page_key(p.document_id, p.id, "ocr.json")
    if st.exists(k):
        lines = json.loads(st.get_bytes(k)).get("lines", [])
    return {
        **page_out(p, idx),
        "raw_text": p.raw_text or "",
        "lines": lines,
        "overrides": p.overrides or {},
        "timings": p.timings or {},
    }


@router.get("/pages/{page_id}/image/{kind}")
def page_image(page_id: str, kind: str, db: Session = Depends(get_db)):
    """Serve page thumbnail or full preview; render on-the-fly from source PDF if worker hasn't reached it yet."""
    if kind not in IMAGE_KINDS:
        raise HTTPException(400, "invalid kind")
    p = _get_page(db, page_id)
    st = get_storage()
    k = page_key(p.document_id, p.id, IMAGE_KINDS[kind])
    if not st.exists(k):
        alt = page_key(p.document_id, p.id, "thumb.webp" if "thumb" in kind else "orig.webp")
        if not st.exists(alt):
            doc = db.get(Document, p.document_id)
            if not doc or not st.exists(doc.source_key):
                raise HTTPException(404, "الصورة غير جاهزة")
            dpi = 115 if "thumb" in kind else 180
            bgr, _, _ = render_pdf_page_bgr(
                st.path(doc.source_key),
                p.source_index,
                dpi=dpi,
                crop_box=p.crop_box,
                rotation=p.rotation,
            )
            save_preview_assets(p.document_id, p.id, bgr, prefix="")
        k = alt
    return FileResponse(st.path(k), media_type="image/webp", headers={"Cache-Control": "no-cache"})


@router.patch("/pages/{page_id}", response_model=PageOut)
def patch_page(page_id: str, body: PagePatch, db: Session = Depends(get_db)):
    p = _get_page(db, page_id)
    d = db.get(Document, p.document_id)
    if body.raw_text is not None:
        p.raw_text = clean_ocr_text(body.raw_text)
        p.search_text = normalize_for_search(p.raw_text)
        p.text_edited = True
        if p.status == "enhanced":
            p.status = "done"
    if body.deleted is not None:
        p.deleted = body.deleted
    if body.rotation is not None:
        rot = body.rotation % 360
        if rot not in (0, 90, 180, 270):
            raise HTTPException(400, "rotation must be a multiple of 90")
        if rot != p.rotation:
            p.rotation = rot
            _requeue_page(db, d, p)
    db.commit()
    return page_out(p, 0)


@router.post("/pages/{page_id}/cancel", response_model=PageOut)
def cancel_page_ocr(page_id: str, db: Session = Depends(get_db)):
    """Cancel pending/active OCR or enhancement for a single page (vFlat 'Cancel' pill button)."""
    p = _get_page(db, page_id)
    d = db.get(Document, p.document_id)
    st = get_storage()

    # Cancel any pending or running tasks for this specific page
    db.query(Task).filter(
        Task.page_id == p.id,
        Task.status.in_(["pending", "running"]),
    ).update({"status": "cancelled"}, synchronize_session=False)

    # Restore clean idle state for this page
    has_text = bool((p.raw_text or "").strip()) and bool(p.ocr_engine)
    has_clean = st.exists(page_key(p.document_id, p.id, "clean.webp"))
    if p.status in ("pending", "processing", "ocr_pending", "ocr"):
        p.status = "done" if has_text else ("enhanced" if has_clean else "imported")
        p.error = None

    if d and d.status == "processing":
        active_left = (
            db.query(Page)
            .filter(
                Page.document_id == d.id,
                Page.deleted.is_(False),
                Page.status.in_(["pending", "processing", "ocr_pending", "ocr"]),
            )
            .count()
        )
        if active_left == 0:
            done_cnt = (
                db.query(Page)
                .filter(Page.document_id == d.id, Page.deleted.is_(False), Page.status == "done")
                .count()
            )
            d.done_pages = done_cnt
            d.status = "completed" if (done_cnt > 0 and d.output_key and st.exists(d.output_key)) else "ready"

    if d:
        queue.log_event(db, d.id, "page_cancelled", "تم إلغاء معالجة الصفحة", page_id=p.id)
    db.commit()
    pages = _ordered_pages(db, p.document_id)
    idx = next((i + 1 for i, x in enumerate(pages) if x.id == p.id), 0)
    return page_out(p, idx)


@router.post("/pages/{page_id}/reprocess", response_model=PageOut)
def reprocess_page(page_id: str, body: ReprocessIn, db: Session = Depends(get_db)):
    p = _get_page(db, page_id)
    d = db.get(Document, p.document_id)
    allowed = {
        "color_mode",
        "dewarp",
        "auto_crop",
        "deskew",
        "remove_shadows",
        "clean_borders",
        "ocr_engine",
        "split_spreads",
        "auto_ocr",
    }
    p.overrides = {**(p.overrides or {}), **{k: v for k, v in body.overrides.items() if k in allowed}}
    _requeue_page(db, d, p)
    db.commit()
    return page_out(p, 0)


@router.post("/pages/{page_id}/cancel", response_model=PageOut)
def cancel_page_ocr(page_id: str, db: Session = Depends(get_db)):
    """Cancel pending/active OCR or enhancement for a single page (vFlat 'Cancel' pill button)."""
    p = _get_page(db, page_id)
    d = db.get(Document, p.document_id)
    st = get_storage()

    # Cancel any pending or running tasks for this specific page
    db.query(Task).filter(
        Task.page_id == p.id,
        Task.status.in_(["pending", "running"]),
    ).update({"status": "cancelled"}, synchronize_session=False)

    # Restore clean idle state for this page
    has_text = bool((p.raw_text or "").strip()) and bool(p.ocr_engine)
    has_clean = st.exists(page_key(p.document_id, p.id, "clean.webp"))
    if p.status in ("pending", "processing", "ocr_pending", "ocr"):
        p.status = "done" if has_text else ("enhanced" if has_clean else "imported")
        p.error = None

    if d and d.status == "processing":
        active_left = (
            db.query(Page)
            .filter(
                Page.document_id == d.id,
                Page.deleted.is_(False),
                Page.status.in_(["pending", "processing", "ocr_pending", "ocr"]),
            )
            .count()
        )
        if active_left == 0:
            done_cnt = (
                db.query(Page)
                .filter(Page.document_id == d.id, Page.deleted.is_(False), Page.status == "done")
                .count()
            )
            d.done_pages = done_cnt
            d.status = "completed" if (done_cnt > 0 and d.output_key and st.exists(d.output_key)) else "ready"

    if d:
        queue.log_event(db, d.id, "page_cancelled", "تم إلغاء معالجة الصفحة", page_id=p.id)
    db.commit()
    pages = _ordered_pages(db, p.document_id)
    idx = next((i + 1 for i, x in enumerate(pages) if x.id == p.id), 0)
    return page_out(p, idx)


def _requeue_page(db: Session, d: Document, p: Page) -> None:
    if p.status in ("done", "enhanced"):
        d.done_pages = max(0, d.done_pages - 1)
    elif p.status == "failed":
        d.failed_pages = max(0, d.failed_pages - 1)
    p.status = "pending"
    p.error = None
    p.text_edited = False
    if d.status in ("ready", "completed", "completed_with_errors", "failed"):
        d.status = "processing"
        d.finished_at = None
    queue.enqueue(db, "process_page", "cpu", document_id=d.id, page_id=p.id, priority=1)
    queue.log_event(db, d.id, "page_requeued", "إعادة معالجة صفحة", page_id=p.id)


@router.post("/documents/{doc_id}/pages/reorder")
def reorder(doc_id: str, body: ReorderIn, db: Session = Depends(get_db)):
    pages = {p.id: p for p in db.query(Page).filter(Page.document_id == doc_id).all()}
    for i, pid in enumerate(body.page_ids):
        if pid in pages:
            pages[pid].order_key = float(i)
            pages[pid].sub_index = 0
    db.commit()
    return {"ok": True}


@router.post("/documents/{doc_id}/pages/batch")
def batch_pages(doc_id: str, body: BatchPagesIn, db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if not d:
        raise HTTPException(404, "المستند غير موجود")
    pages = (
        db.query(Page)
        .filter(Page.document_id == doc_id, Page.id.in_(body.page_ids), Page.deleted.is_(False))
        .all()
    )
    for p in pages:
        if body.action == "delete":
            p.deleted = True
            if p.status in ("done", "enhanced"):
                d.done_pages = max(0, d.done_pages - 1)
            d.total_pages = max(0, (d.total_pages or 1) - 1)
        elif body.action == "rotate_cw":
            p.rotation = (p.rotation + 90) % 360
            _requeue_page(db, d, p)
    db.commit()
    return {"updated": len(pages)}
