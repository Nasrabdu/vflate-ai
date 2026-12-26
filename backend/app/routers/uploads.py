"""Resumable parallel-safe chunked uploads (large PDFs up to ~1 GB / 1000 pages)."""
from __future__ import annotations

import math
import os
import shutil
import threading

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

_locks_guard = threading.Lock()
_upload_locks: dict[str, threading.Lock] = {}


def _get_upload_lock(upload_id: str) -> threading.Lock:
    with _locks_guard:
        lock = _upload_locks.get(upload_id)
        if lock is None:
            lock = threading.Lock()
            _upload_locks[upload_id] = lock
        return lock


def _choose_chunk_bytes(size_bytes: int) -> int:
    """Adaptive chunk size: 1 MB for typical books (proxy-friendly + fast parallel upload),
    2 MB for medium files, up to 4 MB for huge 250 MB–1 GB scans."""
    mb = 1024 * 1024
    if size_bytes <= 50 * mb:
        return 1 * mb
    if size_bytes <= 250 * mb:
        return min(max(1, settings.upload_chunk_mb), 2) * mb
    return min(max(2, settings.upload_chunk_mb), 4) * mb


@router.post("/init", response_model=UploadInitOut)
def init_upload(body: UploadInit, db: Session = Depends(get_db)):
    if not body.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "يُقبل فقط ملفات PDF")
    if body.size_bytes <= 0 or body.size_bytes > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"الحد الأقصى لحجم الملف {settings.max_upload_mb} ميجابايت")
    chunk = _choose_chunk_bytes(body.size_bytes)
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
    expected = up.chunk_size if index < up.total_chunks - 1 else up.size_bytes - up.chunk_size * (up.total_chunks - 1)
    total_chunks = up.total_chunks

    data = await request.body()
    if len(data) != expected:
        raise HTTPException(400, f"chunk size mismatch ({len(data)} != {expected})")
    if index == 0 and not data.startswith(b"%PDF-"):
        raise HTTPException(400, "الملف ليس PDF صالحاً")

    # Write chunk to its own file outside the lock so concurrent chunks stream to disk in parallel
    st = get_storage()
    part_path = st.path(f"{upload_dir(upload_id)}/{index:05d}.part")
    part_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = part_path.with_suffix(".part.tmp")
    tmp_path.write_bytes(data)
    os.replace(tmp_path, part_path)

    # Serialize only the fast SQLite JSON array update to prevent lost updates under parallel PUTs
    with _get_upload_lock(upload_id):
        db.expire_all()
        up_fresh = db.get(Upload, upload_id)
        if not up_fresh or up_fresh.status != "uploading":
            raise HTTPException(404, "upload not found")
        received = set(up_fresh.received_chunks or [])
        received.add(index)
        up_fresh.received_chunks = sorted(received)
        db.commit()
        rec_count = len(received)

    return {"received": rec_count, "total": total_chunks}


@router.post("/{upload_id}/complete")
def complete_upload(upload_id: str, db: Session = Depends(get_db)):
    lock = _get_upload_lock(upload_id)
    try:
        with lock:
            db.expire_all()
            up = db.get(Upload, upload_id)
            if not up:
                raise HTTPException(404, "upload not found")
            if up.status == "completed":
                return {"upload_id": up.id, "status": "completed"}

            st = get_storage()
            received_set = set(up.received_chunks or [])
            # Also reconcile directly with .part files on disk
            for i in range(up.total_chunks):
                if i not in received_set and st.path(f"{upload_dir(upload_id)}/{i:05d}.part").exists():
                    received_set.add(i)

            missing = sorted(set(range(up.total_chunks)) - received_set)
            if missing:
                raise HTTPException(409, {"missing_chunks": missing[:50]})

            final = st.path(f"{upload_dir(upload_id)}/file.pdf")
            final.parent.mkdir(parents=True, exist_ok=True)
            if up.total_chunks == 1:
                # Zero-copy atomic rename for single-chunk uploads
                part0 = st.path(f"{upload_dir(upload_id)}/00000.part")
                os.replace(part0, final)
            else:
                with open(final, "wb") as out:
                    for i in range(up.total_chunks):
                        part = st.path(f"{upload_dir(upload_id)}/{i:05d}.part")
                        with open(part, "rb") as src:
                            shutil.copyfileobj(src, out, length=1024 * 1024)
                        part.unlink(missing_ok=True)
            try:
                info = validate_pdf(final, settings.max_pages)
            except ValueError as e:
                up.status = "failed"
                db.commit()
                st.delete_prefix(upload_dir(upload_id))
                raise HTTPException(422, str(e))
            up.status = "completed"
            up.received_chunks = list(range(up.total_chunks))
            db.commit()
            return {"upload_id": up.id, "status": "completed", **info}
    finally:
        with _locks_guard:
            _upload_locks.pop(upload_id, None)
