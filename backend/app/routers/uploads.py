"""Resumable chunked uploads (large PDFs up to ~1 GB / 1000 pages)."""
from __future__ import annotations

import math

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import Upload
from ..schemas import UploadInit, UploadInitOut
from ..services.pdf_validate import validate_pdf
from ..storage import get_storage, upload_dir

router = APIRouter(prefix="/api/v1/uploads", tags=["uploads"])
settings = get_settings()


@router.post("/init", response_model=UploadInitOut)
def init_upload(body: UploadInit, db: Session = Depends(get_db)):
    if not body.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "يُقبل فقط ملفات PDF")
    if body.size_bytes <= 0 or body.size_bytes > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"الحد الأقصى لحجم الملف {settings.max_upload_mb} ميجابايت")
    chunk = settings.upload_chunk_mb * 1024 * 1024
    up = Upload(
        filename=body.filename[:500],
        size_bytes=body.size_bytes,
        chunk_size=chunk,
        total_chunks=max(1, math.ceil(body.size_bytes / chunk)),
        received_chunks=[],
    )
    db.add(up)
    db.commit()
    return UploadInitOut(upload_id=up.id, chunk_size=chunk, total_chunks=up.total_chunks)


@router.get("/{upload_id}", response_model=UploadInitOut)
def upload_status(upload_id: str, db: Session = Depends(get_db)):
    up = db.get(Upload, upload_id)
    if not up:
        raise HTTPException(404, "upload not found")
    return UploadInitOut(
        upload_id=up.id, chunk_size=up.chunk_size, total_chunks=up.total_chunks, received_chunks=sorted(up.received_chunks)
    )


@router.put("/{upload_id}/chunks/{index}")
async def put_chunk(upload_id: str, index: int, request: Request, db: Session = Depends(get_db)):
    up = db.get(Upload, upload_id)
    if not up or up.status != "uploading":
        raise HTTPException(404, "upload not found")
    if index < 0 or index >= up.total_chunks:
        raise HTTPException(400, "invalid chunk index")
    data = await request.body()
    expected = up.chunk_size if index < up.total_chunks - 1 else up.size_bytes - up.chunk_size * (up.total_chunks - 1)
    if len(data) != expected:
        raise HTTPException(400, f"chunk size mismatch ({len(data)} != {expected})")
    if index == 0 and not data.startswith(b"%PDF-"):
        raise HTTPException(400, "الملف ليس PDF صالحاً")
    get_storage().put_bytes(f"{upload_dir(upload_id)}/{index:05d}.part", data)
    received = set(up.received_chunks or [])
    received.add(index)
    up.received_chunks = sorted(received)
    db.commit()
    return {"received": len(received), "total": up.total_chunks}


@router.post("/{upload_id}/complete")
def complete_upload(upload_id: str, db: Session = Depends(get_db)):
    up = db.get(Upload, upload_id)
    if not up:
        raise HTTPException(404, "upload not found")
    if up.status == "completed":
        return {"upload_id": up.id, "status": "completed"}
    missing = sorted(set(range(up.total_chunks)) - set(up.received_chunks or []))
    if missing:
        raise HTTPException(409, {"missing_chunks": missing[:50]})
    st = get_storage()
    final = st.path(f"{upload_dir(upload_id)}/file.pdf")
    with open(final, "wb") as out:
        for i in range(up.total_chunks):
            part = st.path(f"{upload_dir(upload_id)}/{i:05d}.part")
            out.write(part.read_bytes())
            part.unlink()
    try:
        info = validate_pdf(final, settings.max_pages)
    except ValueError as e:
        up.status = "failed"
        db.commit()
        st.delete_prefix(upload_dir(upload_id))
        raise HTTPException(422, str(e))
    up.status = "completed"
    db.commit()
    return {"upload_id": up.id, "status": "completed", **info}
