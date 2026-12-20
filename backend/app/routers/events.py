"""Server-Sent Events: live progress stream for a document."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from ..db import SessionLocal
from ..models import Document, Event
from .documents import to_out

router = APIRouter(prefix="/api/v1", tags=["events"])


@router.get("/documents/{doc_id}/events")
async def events(doc_id: str, request: Request, after: int = 0):
    async def gen():
        last_id = after
        last_state = None
        while True:
            if await request.is_disconnected():
                break
            db = SessionLocal()
            try:
                d = db.get(Document, doc_id)
                if not d:
                    yield "event: error\ndata: {\"detail\": \"not found\"}\n\n"
                    break
                evs = (
                    db.query(Event)
                    .filter(Event.document_id == doc_id, Event.id > last_id)
                    .order_by(Event.id)
                    .limit(200)
                    .all()
                )
                for e in evs:
                    last_id = e.id
                    payload = {"id": e.id, "kind": e.kind, "level": e.level, "message": e.message, "page_id": e.page_id, "data": e.data}
                    yield f"id: {e.id}\nevent: log\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                state = to_out(db, d).model_dump(mode="json")
                key = json.dumps(state, sort_keys=True, default=str)
                if key != last_state:
                    last_state = key
                    yield f"event: progress\ndata: {json.dumps(state, ensure_ascii=False)}\n\n"
                else:
                    yield ": keep-alive\n\n"
            finally:
                db.close()
            await asyncio.sleep(1.0)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
