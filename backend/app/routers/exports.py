"""Exports (searchable PDF in different quality profiles, TXT, Markdown, DOCX, JSON)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Document, Export
from ..schemas import ExportCreate, ExportOut
from ..services import queue
from ..storage import get_storage

router = APIRouter(prefix="/api/v1", tags=["exports"])

MEDIA = {
    "pdf": "application/pdf",
    "txt": "text/plain; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "json": "application/json",
}


def _out(e: Export) -> ExportOut:
    return ExportOut(id=e.id, format=e.format, status=e.status, size_bytes=e.size_bytes, error=e.error, created_at=e.created_at)


@router.post("/documents/{doc_id}/exports", response_model=ExportOut)
def create_export(doc_id: str, body: ExportCreate, db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if not d:
        raise HTTPException(404, "المستند غير موجود")
    if d.status not in ("ready", "completed", "completed_with_errors"):
        raise HTTPException(409, "انتظر اكتمال المعالجة قبل التصدير")
    e = Export(document_id=doc_id, format=body.format, options={"quality": body.quality})
    db.add(e)
    db.flush()
    queue.enqueue(db, "export", "cpu", document_id=doc_id, payload={"export_id": e.id}, priority=5)
    db.commit()
    return _out(e)


@router.get("/documents/{doc_id}/exports", response_model=list[ExportOut])
def list_exports(doc_id: str, db: Session = Depends(get_db)):
    return [_out(e) for e in db.query(Export).filter(Export.document_id == doc_id).order_by(Export.created_at.desc())]


@router.get("/exports/{export_id}/download")
def download_export(export_id: str, db: Session = Depends(get_db)):
    e = db.get(Export, export_id)
    st = get_storage()
    if not e or e.status != "done" or not st.exists(e.output_key):
        raise HTTPException(404, "الملف غير جاهز")
    d = db.get(Document, e.document_id)
    suffix = {"pdf": "-searchable.pdf"}.get(e.format, f".{e.format}")
    return FileResponse(st.path(e.output_key), media_type=MEDIA[e.format], filename=f"{d.title}{suffix}")
