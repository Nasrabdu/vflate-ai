"""FastAPI application entrypoint."""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db import SessionLocal, init_db
from .routers import api_keys, documents, events, exports, maintenance, pages, search, uploads, usage
from .secrets import get_azure_docintel_credentials, get_gemini_api_key, get_google_vision_api_key
from .services.retention import cleanup_expired_storage

log = logging.getLogger(__name__)
settings = get_settings()
_cleanup_stop = threading.Event()


def _retention_loop() -> None:
    interval = max(60, int(settings.cleanup_interval_seconds))
    while not _cleanup_stop.is_set():
        try:
            with SessionLocal() as db:
                cleanup_expired_storage(db)
        except Exception as e:  # noqa: BLE001
            log.warning("Periodic retention cleanup error: %s", e)
        _cleanup_stop.wait(interval)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    _cleanup_stop.clear()
    try:
        with SessionLocal() as db:
            cleanup_expired_storage(db)
    except Exception as e:  # noqa: BLE001
        log.warning("Startup retention cleanup error: %s", e)
    th = threading.Thread(target=_retention_loop, name="retention-cleaner", daemon=True)
    th.start()
    try:
        yield
    finally:
        _cleanup_stop.set()


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
_allow_all_origins = "*" in settings.cors_origin_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=[] if _allow_all_origins else settings.cors_origin_list,
    allow_origin_regex=".*" if _allow_all_origins else None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


for r in (
    uploads.router,
    documents.router,
    pages.router,
    search.router,
    exports.router,
    events.router,
    usage.router,
    api_keys.router,
    maintenance.router,
):
    app.include_router(r)


@app.get("/api/v1/health")
def health():
    return {"ok": True}


@app.get("/api/v1/engines")
def engines():
    """OCR engines and whether local models / cloud API keys are ready."""
    import importlib.util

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

    az_ep, az_key = get_azure_docintel_credentials()

    return {
        "limits": {
            "max_pages": settings.max_pages,
            "max_upload_mb": settings.max_upload_mb,
            "retention_hours": settings.document_ttl_hours,
        },
        "hardware": {"cuda": bool(gpu_name), "gpu_name": gpu_name},
        "engines": [
            {
                "id": "surya",
                "name": "Surya (GPU محلي)",
                "kind": "local",
                "available": has_surya,
                "description": "سريع ودقيق للعربية والإنجليزية مع ترتيب القراءة وصناديق السطور",
            },
            {
                "id": "qari_hybrid",
                "name": "Qari OCR + Surya (أعلى دقة عربية)",
                "kind": "local",
                "available": has_transformers and has_torch,
                "description": "كشف السطور بـ Surya وقراءتها بنموذج Qari المتخصص بالعربية والتشكيل",
            },
            {
                "id": "google_vision",
                "name": "Google Cloud Vision",
                "kind": "cloud",
                "available": bool(get_google_vision_api_key()),
                "description": "سحابي سريع جداً مع صناديق كلمات دقيقة للعربية والإنجليزية",
            },
            {
                "id": "azure_read",
                "name": "Azure Document Intelligence",
                "kind": "cloud",
                "available": bool(az_ep and az_key),
                "description": "سحابي ممتاز للمستندات العربية مع صناديق كلمات",
            },
            {
                "id": "gemini_hybrid",
                "name": "Gemini + Surya",
                "kind": "cloud",
                "available": bool(get_gemini_api_key()),
                "description": "كشف السطور محلياً وقراءتها بنموذج Gemini بدقة عالية",
            },
        ],
    }
