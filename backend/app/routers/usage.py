"""Token usage tracking & configurable quota budget endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import AppSetting, TokenUsage

router = APIRouter(prefix="/api/v1/usage", tags=["usage"])
settings = get_settings()

BUDGET_KEY = "token_budget"


def _get_budget(db: Session) -> int:
    row = db.get(AppSetting, BUDGET_KEY)
    if row:
        try:
            v = int(row.value)
            if v >= 0:
                return v
        except ValueError:
            pass
    return int(settings.gemini_token_budget)


def _serialize_entry(u: TokenUsage) -> dict:
    return {
        "id": u.id,
        "document_id": u.document_id,
        "document_title": u.document_title,
        "page_id": u.page_id,
        "page_number": u.page_number,
        "engine": u.engine,
        "model": u.model,
        "prompt_tokens": u.prompt_tokens,
        "output_tokens": u.output_tokens,
        "thoughts_tokens": u.thoughts_tokens,
        "total_tokens": u.total_tokens,
        "created_at": u.created_at.isoformat() + "Z",
    }


@router.get("")
def get_usage(
    document_id: str | None = None,
    limit: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_db),
):
    budget = _get_budget(db)
    total_used = int(db.query(func.coalesce(func.sum(TokenUsage.total_tokens), 0)).scalar() or 0)
    total_ops = int(db.query(func.count(TokenUsage.id)).scalar() or 0)
    remaining = max(0, budget - total_used)
    used_pct = round(min(100.0, (100.0 * total_used / budget) if budget > 0 else 0.0), 2)

    doc_used = 0
    doc_ops = 0
    if document_id:
        doc_used = int(
            db.query(func.coalesce(func.sum(TokenUsage.total_tokens), 0))
            .filter(TokenUsage.document_id == document_id)
            .scalar()
            or 0
        )
        doc_ops = int(db.query(func.count(TokenUsage.id)).filter(TokenUsage.document_id == document_id).scalar() or 0)

    q = db.query(TokenUsage).order_by(TokenUsage.id.desc())
    recent_rows = q.limit(limit).all()
    last_op = _serialize_entry(recent_rows[0]) if recent_rows else None

    return {
        "budget": budget,
        "total_used": total_used,
        "remaining": remaining,
        "used_pct": used_pct,
        "total_ops": total_ops,
        "document_used": doc_used,
        "document_ops": doc_ops,
        "last_operation": last_op,
        "recent": [_serialize_entry(r) for r in recent_rows],
    }


class BudgetUpdate(BaseModel):
    budget: int


@router.patch("/budget")
def update_budget(body: BudgetUpdate, db: Session = Depends(get_db)):
    if body.budget < 0 or body.budget > 10_000_000_000:
        raise HTTPException(400, "قيمة الرصيد غير صالحة")
    row = db.get(AppSetting, BUDGET_KEY)
    if row:
        row.value = str(body.budget)
    else:
        db.add(AppSetting(key=BUDGET_KEY, value=str(body.budget)))
    db.commit()
    return get_usage(document_id=None, limit=30, db=db)


@router.post("/reset")
def reset_usage(db: Session = Depends(get_db)):
    db.query(TokenUsage).delete()
    db.commit()
    return get_usage(document_id=None, limit=30, db=db)
