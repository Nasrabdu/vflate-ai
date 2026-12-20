"""Full-text search inside a document (Arabic-normalised: hamza/tashkeel/ta-marbuta insensitive)."""
from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..arabic import normalize_for_search
from ..db import get_db
from ..models import Page
from ..storage import get_storage, page_key

router = APIRouter(prefix="/api/v1", tags=["search"])


def _snippet(raw: str, norm_tokens: list[str], width: int = 70) -> str:
    """Find the first raw line whose normalised form contains a token and cut a snippet around it."""
    for line in raw.splitlines():
        nl = normalize_for_search(line)
        for t in norm_tokens:
            pos = nl.find(t)
            if pos >= 0:
                ratio = pos / max(1, len(nl))
                center = int(ratio * len(line))
                start = max(0, center - width)
                return ("…" if start else "") + line[start : center + width] + ("…" if center + width < len(line) else "")
    return raw[: width * 2]


@router.get("/documents/{doc_id}/search")
def search(doc_id: str, q: str = Query(..., min_length=1, max_length=200), limit: int = 200, db: Session = Depends(get_db)):
    norm = normalize_for_search(q)
    tokens = [t for t in re.split(r"\s+", norm) if t]
    if not tokens:
        return {"query": q, "total": 0, "results": []}
    query = db.query(Page).filter(Page.document_id == doc_id, Page.deleted.is_(False))
    for t in tokens:
        query = query.filter(Page.search_text.contains(t))
    pages = query.order_by(Page.order_key, Page.sub_index).all()

    # page display numbers
    all_ids = [
        pid
        for (pid,) in db.query(Page.id)
        .filter(Page.document_id == doc_id, Page.deleted.is_(False))
        .order_by(Page.order_key, Page.sub_index)
    ]
    pos = {pid: i + 1 for i, pid in enumerate(all_ids)}
    st = get_storage()
    results = []
    for p in pages[:limit]:
        boxes = []
        k = page_key(doc_id, p.id, "ocr.json")
        if st.exists(k):
            data = json.loads(st.get_bytes(k))
            for line in data.get("lines", []):
                for w in line.get("words", []):
                    nw = normalize_for_search(w["text"])
                    if nw and any(t in nw or (len(nw) > 2 and nw in t) for t in tokens):
                        boxes.append(w["bbox"])
        count = sum(p.search_text.count(t) for t in tokens)
        results.append(
            {"page_id": p.id, "page_number": pos.get(p.id, 0), "matches": count, "snippet": _snippet(p.raw_text or "", tokens), "boxes": boxes[:50]}
        )
    return {"query": q, "total": len(pages), "results": results}
