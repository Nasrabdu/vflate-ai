"""Automatic 48-hour (2-day) file retention & disk cleanup service."""
from __future__ import annotations

import logging
import shutil
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Document, Event, Export, Task, Upload, utcnow
from ..storage import doc_prefix, get_storage, upload_dir

log = logging.getLogger(__name__)


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, _, files in path.walk() if hasattr(path, "walk") else []:
        for fname in files:
            try:
                total += (root / fname).stat().st_size
            except OSError:
                pass
    if total == 0:
        # Python 3.11 compatible fallback (Path.walk was added in 3.12)
        for p in path.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
    return total


def enforce_retention_bounds(db: Session, ttl_hours: int | None = None) -> int:
    """Ensure every document has expires_at <= created_at + ttl_hours (default 48h)."""
    hours = ttl_hours if ttl_hours is not None else max(1, int(get_settings().document_ttl_hours))
    updated = 0
    docs = db.query(Document).all()
    for d in docs:
        if not d.created_at:
            continue
        max_exp = d.created_at + timedelta(hours=hours)
        if d.expires_at is None or d.expires_at > max_exp:
            d.expires_at = max_exp
            updated += 1
    if updated:
        db.commit()
    return updated


def cleanup_expired_storage(db: Session, ttl_hours: int | None = None) -> dict:
    """Delete documents, uploads, DB rows, and orphan files older than the retention window (default 48h)."""
    s = get_settings()
    hours = ttl_hours if ttl_hours is not None else max(1, int(s.document_ttl_hours))
    upload_hours = max(1, min(hours, int(s.upload_ttl_hours)))

    enforce_retention_bounds(db, ttl_hours=hours)

    now = utcnow()
    doc_cutoff = now - timedelta(hours=hours)
    upload_cutoff = now - timedelta(hours=upload_hours)
    st = get_storage()

    deleted_docs = 0
    deleted_uploads = 0
    deleted_orphans = 0
    freed_bytes = 0

    # 1. Expired documents (expires_at <= now OR created_at <= cutoff)
    expired_docs = (
        db.query(Document)
        .filter((Document.expires_at <= now) | (Document.created_at <= doc_cutoff))
        .all()
    )
    for d in expired_docs:
        p = st.path(doc_prefix(d.id))
        freed_bytes += _dir_size_bytes(p)
        log.info("Auto-deleting expired document %s (%s, created=%s)", d.id, d.title, d.created_at)
        db.query(Task).filter(Task.document_id == d.id).delete()
        db.query(Event).filter(Event.document_id == d.id).delete()
        db.query(Export).filter(Export.document_id == d.id).delete()
        db.delete(d)
        st.delete_prefix(doc_prefix(d.id))
        deleted_docs += 1

    # 2. Expired/abandoned chunked uploads
    expired_uploads = db.query(Upload).filter(Upload.created_at <= upload_cutoff).all()
    for u in expired_uploads:
        p = st.path(upload_dir(u.id))
        freed_bytes += _dir_size_bytes(p)
        db.delete(u)
        st.delete_prefix(upload_dir(u.id))
        deleted_uploads += 1

    if deleted_docs or deleted_uploads:
        db.commit()

    # 3. Orphan directories on disk (not referenced in DB and older than retention window)
    now_ts = time.time()
    active_doc_ids = {row[0] for row in db.query(Document.id).all()}
    docs_root = st.path("docs")
    if docs_root.is_dir():
        for child in docs_root.iterdir():
            if not child.is_dir() or child.name in active_doc_ids:
                continue
            try:
                age_s = now_ts - child.stat().st_mtime
                if age_s >= hours * 3600:
                    freed_bytes += _dir_size_bytes(child)
                    shutil.rmtree(child, ignore_errors=True)
                    deleted_orphans += 1
            except OSError:
                pass

    active_upload_ids = {row[0] for row in db.query(Upload.id).all()}
    uploads_root = st.path("uploads")
    if uploads_root.is_dir():
        for child in uploads_root.iterdir():
            if not child.is_dir() or child.name in active_upload_ids:
                continue
            try:
                age_s = now_ts - child.stat().st_mtime
                if age_s >= upload_hours * 3600:
                    freed_bytes += _dir_size_bytes(child)
                    shutil.rmtree(child, ignore_errors=True)
                    deleted_orphans += 1
            except OSError:
                pass

    if deleted_docs or deleted_uploads or deleted_orphans:
        log.info(
            "Retention cleanup completed: docs=%d uploads=%d orphans=%d freed=%.2f MB (ttl=%dh)",
            deleted_docs,
            deleted_uploads,
            deleted_orphans,
            freed_bytes / (1024 * 1024),
            hours,
        )

    return {
        "deleted_documents": deleted_docs,
        "deleted_uploads": deleted_uploads,
        "deleted_orphans": deleted_orphans,
        "freed_bytes": freed_bytes,
        "retention_hours": hours,
    }


def get_storage_status(db: Session) -> dict:
    """Return current storage usage and 48-hour retention policy info."""
    s = get_settings()
    hours = max(1, int(s.document_ttl_hours))
    st = get_storage()
    total_bytes = _dir_size_bytes(st.root)
    docs = db.query(Document.id, Document.expires_at, Document.created_at).all()
    next_exp = None
    for _, exp, crt in docs:
        eff = exp or (crt + timedelta(hours=hours) if crt else None)
        if eff and (next_exp is None or eff < next_exp):
            next_exp = eff
    return {
        "retention_hours": hours,
        "retention_days": round(hours / 24, 1),
        "total_bytes": total_bytes,
        "document_count": len(docs),
        "next_expiry_at": next_exp.isoformat() if next_exp else None,
    }
