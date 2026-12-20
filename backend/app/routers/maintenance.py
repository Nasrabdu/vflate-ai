"""Storage retention & cleanup maintenance endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.retention import cleanup_expired_storage, get_storage_status

router = APIRouter(prefix="/api/v1/storage", tags=["storage"])


@router.get("/status")
def storage_status(db: Session = Depends(get_db)):
    return get_storage_status(db)


@router.post("/cleanup")
def trigger_cleanup(db: Session = Depends(get_db)):
    result = cleanup_expired_storage(db)
    status = get_storage_status(db)
    return {**result, "status": status}
