"""OCR execution mode (API-only vs Hybrid Local-GPU + API) & authenticated Remote GPU Bridge."""
from __future__ import annotations

import hmac
import importlib.util
import json
import threading
import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..arabic import clean_ocr_text, normalize_for_search
from ..config import get_settings
from ..db import get_db
from ..models import Document, Page, Task
from ..secrets import (
    get_ocr_mode,
    get_remote_gpu_token,
    mask_secret,
    resolve_secret,
    rotate_remote_gpu_token,
    set_ocr_mode,
)
from ..services import queue
from ..storage import get_storage, page_key

router = APIRouter(tags=["remote-gpu"])
settings = get_settings()

_workers_lock = threading.Lock()
_remote_workers: dict[str, dict[str, Any]] = {}


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"


def _local_gpu_capabilities() -> dict[str, Any]:
    has_surya = importlib.util.find_spec("surya") is not None
    has_transformers = importlib.util.find_spec("transformers") is not None
    has_torch = importlib.util.find_spec("torch") is not None
    gpu_name = None
    if has_torch:
        try:
            import torch

            if torch.cuda.is_available():
                gpu_name = torch.cuda.get_device_name(0)
        except Exception:  # noqa: BLE001
            pass
    return {
        "surya": has_surya,
        "qari_hybrid": has_transformers and has_torch,
        "cuda": bool(gpu_name),
        "gpu_name": gpu_name,
    }


def get_active_remote_gpu_workers() -> list[dict[str, Any]]:
    now = time.time()
    ttl = max(15, int(settings.remote_gpu_ttl_seconds))
    active: list[dict[str, Any]] = []
    with _workers_lock:
        stale_ids = [wid for wid, info in _remote_workers.items() if now - float(info.get("last_seen", 0)) > ttl]
        for wid in stale_ids:
            _remote_workers.pop(wid, None)
        for info in _remote_workers.values():
            active.append(
                {
                    "worker_id": info["worker_id"],
                    "hostname": info["hostname"],
                    "gpu_name": info["gpu_name"],
                    "engines": list(info["engines"]),
                    "tasks_completed": int(info.get("tasks_completed", 0)),
                    "last_seen_seconds_ago": max(0, int(now - float(info["last_seen"]))),
                }
            )
    return active


def remote_gpu_supports(engine: str, db: Session | None = None) -> bool:
    if get_ocr_mode(db=db) != "hybrid":
        return False
    return any(engine in w["engines"] for w in get_active_remote_gpu_workers())


def _require_worker_auth(
    x_worker_token: str | None = Header(default=None, alias="X-Worker-Token"),
    db: Session = Depends(get_db),
) -> None:
    expected = get_remote_gpu_token(db=db)
    if not expected:
        raise HTTPException(403, "لم يتم تفعيل رمز ربط جهاز GPU المحلي على الخادم بعد.")
    provided = (x_worker_token or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(401, "رمز ربط جهاز GPU المحلي غير صحيح.")


def _build_mode_status(db: Session) -> dict[str, Any]:
    mode = get_ocr_mode(db=db)
    tok, tok_src, tok_upd = resolve_secret("remote_gpu_token", settings.remote_gpu_token, db=db)
    return {
        "mode": mode,
        "env_default": settings.ocr_mode if settings.ocr_mode in ("cloud_only", "hybrid") else "hybrid",
        "local_gpu": _local_gpu_capabilities(),
        "remote_gpu": {
            "connected": bool(get_active_remote_gpu_workers()),
            "workers": get_active_remote_gpu_workers(),
            "token_configured": bool(tok),
            "token_source": tok_src,
            "masked_token": mask_secret(tok),
            "token_updated_at": tok_upd,
        },
    }


# ---------------------------------------------------------------------------
# UI System Mode & Bridge Token Management
# ---------------------------------------------------------------------------
class OcrModeUpdateIn(BaseModel):
    mode: Literal["cloud_only", "hybrid"]


@router.get("/api/v1/system/ocr-mode")
def get_system_ocr_mode(response: Response, db: Session = Depends(get_db)):
    _no_store(response)
    return _build_mode_status(db)


@router.put("/api/v1/system/ocr-mode")
def update_system_ocr_mode(body: OcrModeUpdateIn, response: Response, db: Session = Depends(get_db)):
    _no_store(response)
    set_ocr_mode(db, body.mode)
    return _build_mode_status(db)


@router.post("/api/v1/system/remote-gpu-token/rotate")
def rotate_bridge_token(response: Response, db: Session = Depends(get_db)):
    """Generate/rotate the encrypted remote GPU worker token and return it ONCE for copying."""
    _no_store(response)
    raw = rotate_remote_gpu_token(db)
    return {
        "token": raw,
        "status": _build_mode_status(db),
    }


# ---------------------------------------------------------------------------
# Remote Local-GPU Worker Protocol (outbound polling from user's PC -> VPS)
# ---------------------------------------------------------------------------
class HeartbeatIn(BaseModel):
    worker_id: str = Field(..., min_length=2, max_length=120)
    hostname: str = Field(default="local-gpu", max_length=120)
    gpu_name: str = Field(default="Local GPU", max_length=200)
    engines: list[str] = Field(default_factory=list)


class ClaimIn(BaseModel):
    worker_id: str = Field(..., min_length=2, max_length=120)
    engines: list[str] = Field(default_factory=lambda: ["surya"])
    limit: int = Field(default=2, ge=1, le=4)


class CompleteTaskIn(BaseModel):
    worker_id: str = Field(..., min_length=2, max_length=120)
    result: dict[str, Any]
    elapsed_s: float = 0.0


class FailTaskIn(BaseModel):
    worker_id: str = Field(..., min_length=2, max_length=120)
    error: str = Field(..., min_length=1, max_length=4000)


@router.post("/api/v1/remote-gpu/heartbeat")
def remote_gpu_heartbeat(
    body: HeartbeatIn,
    db: Session = Depends(get_db),
    _: None = Depends(_require_worker_auth),
):
    allowed_engines = [e for e in body.engines if e in ("surya", "qari_hybrid")]
    now = time.time()
    with _workers_lock:
        prev = _remote_workers.get(body.worker_id) or {}
        _remote_workers[body.worker_id] = {
            "worker_id": body.worker_id,
            "hostname": body.hostname,
            "gpu_name": body.gpu_name,
            "engines": allowed_engines,
            "tasks_completed": int(prev.get("tasks_completed", 0)),
            "last_seen": now,
        }
    mode = get_ocr_mode(db=db)
    return {"ok": True, "ocr_mode": mode, "active": mode == "hybrid"}


@router.post("/api/v1/remote-gpu/claim")
def remote_gpu_claim(
    body: ClaimIn,
    db: Session = Depends(get_db),
    _: None = Depends(_require_worker_auth),
):
    if get_ocr_mode(db=db) != "hybrid":
        return {"tasks": [], "ocr_mode": "cloud_only"}

    supported = {e for e in body.engines if e in ("surya", "qari_hybrid")}
    if not supported:
        return {"tasks": [], "ocr_mode": "hybrid"}

    with _workers_lock:
        if body.worker_id in _remote_workers:
            _remote_workers[body.worker_id]["last_seen"] = time.time()

    claimed = queue.claim(db, body.worker_id, queues=["gpu"], kinds=["ocr_page"], limit=body.limit)
    if not claimed:
        return {"tasks": [], "ocr_mode": "hybrid"}

    st = get_storage()
    out_tasks: list[dict[str, Any]] = []
    for t in claimed:
        doc = db.get(Document, t.document_id) if t.document_id else None
        page = db.get(Page, t.page_id) if t.page_id else None
        if not doc or not page or doc.status == "cancelled" or page.deleted or page.status not in ("ocr_pending", "ocr"):
            queue.complete(db, t)
            continue

        eff = {**(doc.settings or {}), **(page.overrides or {})}
        tp = t.payload or {}
        engine = str(tp.get("engine") or eff.get("ocr_engine") or "surya")
        if engine not in supported:
            # Put back in queue for a worker that supports this engine
            t.status = "pending"
            t.locked_by = None
            t.attempts = max(0, (t.attempts or 1) - 1)
            db.commit()
            continue

        img_k = page_key(doc.id, page.id, "clean_full.png")
        if not st.exists(img_k):
            img_k = page_key(doc.id, page.id, "clean.webp")
        if not st.exists(img_k):
            queue.fail(db, t, "صورة الصفحة المعالجة غير موجودة", retry=False)
            page.status = "failed"
            page.error = "صورة الصفحة المعالجة غير موجودة"
            db.commit()
            continue

        page.status = "ocr"
        queue.log_event(db, doc.id, "page_ocr", f"جاري التعرف على النص عبر GPU المحلي ({engine})...", page_id=page.id)
        db.commit()
        out_tasks.append(
            {
                "task_id": t.id,
                "document_id": doc.id,
                "page_id": page.id,
                "engine": engine,
                "languages": eff.get("languages") or ["ar", "en"],
            }
        )

    return {"tasks": out_tasks, "ocr_mode": "hybrid"}


@router.get("/api/v1/remote-gpu/tasks/{task_id}/image")
def remote_gpu_task_image(
    task_id: int,
    db: Session = Depends(get_db),
    _: None = Depends(_require_worker_auth),
):
    t = db.get(Task, task_id)
    if not t or not t.document_id or not t.page_id:
        raise HTTPException(404, "المهمة غير موجودة")
    st = get_storage()
    for name, media in (("clean_full.png", "image/png"), ("clean.webp", "image/webp")):
        k = page_key(t.document_id, t.page_id, name)
        if st.exists(k):
            return FileResponse(st.path(k), media_type=media)
    raise HTTPException(404, "صورة الصفحة غير موجودة")


@router.post("/api/v1/remote-gpu/tasks/{task_id}/complete")
def remote_gpu_complete(
    task_id: int,
    body: CompleteTaskIn,
    db: Session = Depends(get_db),
    _: None = Depends(_require_worker_auth),
):
    from ..worker import _check_and_trigger_assembly

    t = db.get(Task, task_id)
    if not t:
        raise HTTPException(404, "المهمة غير موجودة")
    if t.locked_by and t.locked_by != body.worker_id:
        raise HTTPException(409, "المهمة مقفلة من عامل آخر")

    page = db.get(Page, t.page_id) if t.page_id else None
    if page and page.status == "ocr" and t.document_id:
        res_dict = body.result or {}
        st = get_storage()
        st.put_bytes(
            page_key(t.document_id, page.id, "ocr.json"),
            json.dumps(res_dict, ensure_ascii=False).encode("utf-8"),
        )
        page.raw_text = clean_ocr_text(str(res_dict.get("text") or ""))
        page.search_text = normalize_for_search(page.raw_text)
        page.avg_confidence = round(float(res_dict.get("avg_confidence") or 0.0), 4)
        page.ocr_engine = str(res_dict.get("engine") or (t.payload or {}).get("engine") or "surya")
        page.status = "done"
        page.error = None
        if body.elapsed_s > 0:
            page.timings = {**(page.timings or {}), "ocr_s": round(float(body.elapsed_s), 3), "via": "remote_gpu"}
        db.commit()

    queue.complete(db, t)
    with _workers_lock:
        if body.worker_id in _remote_workers:
            _remote_workers[body.worker_id]["tasks_completed"] = int(
                _remote_workers[body.worker_id].get("tasks_completed", 0)
            ) + 1
            _remote_workers[body.worker_id]["last_seen"] = time.time()

    if t.document_id:
        _check_and_trigger_assembly(db, t.document_id)
    return {"ok": True}


@router.post("/api/v1/remote-gpu/tasks/{task_id}/fail")
def remote_gpu_fail(
    task_id: int,
    body: FailTaskIn,
    db: Session = Depends(get_db),
    _: None = Depends(_require_worker_auth),
):
    from ..worker import _check_and_trigger_assembly

    t = db.get(Task, task_id)
    if not t:
        raise HTTPException(404, "المهمة غير موجودة")
    retrying = queue.fail(db, t, body.error)
    if not retrying and t.page_id:
        page = db.get(Page, t.page_id)
        if page and page.status in ("ocr_pending", "ocr"):
            page.status = "failed"
            page.error = body.error[:2000]
            db.commit()
        if t.document_id:
            _check_and_trigger_assembly(db, t.document_id)
    return {"ok": True, "retrying": retrying}
