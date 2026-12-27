"""FastAPI application entrypoint."""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .auth import verify_session_token
from .config import get_settings
from .db import SessionLocal, init_db
from .routers import api_keys, auth, documents, events, exports, maintenance, pages, remote_gpu, search, uploads, usage
from .secrets import (
    get_azure_docintel_credentials,
    get_gemini_api_key,
    get_google_vision_api_key,
    get_mistral_api_key,
    get_ocr_mode,
    get_openrouter_api_key,
)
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


_PUBLIC_API_PATHS = frozenset(
    {
        "/api/v1/health",
        "/api/v1/auth/status",
        "/api/v1/auth/login",
        "/api/v1/auth/logout",
    }
)


@app.middleware("http")
async def auth_guard_middleware(request: Request, call_next):
    cfg = get_settings()
    if not cfg.auth_enabled or request.method == "OPTIONS":
        return await call_next(request)

    path = request.url.path
    if path in _PUBLIC_API_PATHS or path.startswith("/api/v1/remote-gpu/"):
        return await call_next(request)

    if path.startswith("/api/") or path in ("/docs", "/redoc", "/openapi.json"):
        cookie = request.cookies.get(cfg.auth_cookie_name)
        if not verify_session_token(cookie):
            return JSONResponse({"detail": "يرجى تسجيل الدخول أولاً"}, status_code=401)

    return await call_next(request)


for r in (
    auth.router,
    uploads.router,
    documents.router,
    pages.router,
    search.router,
    exports.router,
    events.router,
    usage.router,
    api_keys.router,
    maintenance.router,
    remote_gpu.router,
):
    app.include_router(r)


@app.get("/api/v1/health")
def health():
    return {"ok": True}


@app.get("/api/v1/engines")
def engines():
    """OCR engines and whether local models / remote local-GPU bridge / cloud API keys are ready."""
    import importlib.util

    mode = get_ocr_mode()
    has_surya_local = importlib.util.find_spec("surya") is not None
    has_transformers = importlib.util.find_spec("transformers") is not None
    has_torch = importlib.util.find_spec("torch") is not None
    has_qari_local = has_transformers and has_torch
    gpu_name = None
    if has_torch:
        try:
            import torch

            if torch.cuda.is_available():
                gpu_name = torch.cuda.get_device_name(0)
        except Exception:  # noqa: BLE001
            pass

    remote_workers = remote_gpu.get_active_remote_gpu_workers()
    remote_has_surya = any("surya" in w["engines"] for w in remote_workers)
    remote_has_qari = any("qari_hybrid" in w["engines"] for w in remote_workers)
    remote_gpu_names = [w["gpu_name"] for w in remote_workers if w.get("gpu_name")]

    az_ep, az_key = get_azure_docintel_credentials()

    cloud_engines = [
        {
            "id": "gemini_browser",
            "name": "Gemini مباشر من جهازك (مجاني وسريع)",
            "kind": "browser",
            "available": False,
            "description": "يتصل بـ Gemini المجاني مباشرة من متصفح جوالك أو كمبيوترك بدون قيود السيرفر (تجميع 2–4 صفحات)",
        },
        {
            "id": "mistral_ocr",
            "name": "Mistral OCR (ممتاز للعربي — يعمل في أوروبا)",
            "kind": "cloud",
            "available": bool(get_mistral_api_key()),
            "description": "استخراج عالي الدقة للكتب العربية والجداول بدون حظر جغرافي (مجاني للبدء بدون بطاقة)",
        },
        {
            "id": "openrouter",
            "name": "OpenRouter (Gemini / Qwen / GPT Vision)",
            "kind": "cloud",
            "available": bool(get_openrouter_api_key()),
            "description": "يشغّل نماذج Gemini Flash و Qwen VL و GPT-4o Mini من أوروبا بدون حظر جغرافي",
        },
        {
            "id": "gemini_hybrid",
            "name": "Gemini API (الأفضل للعربي)",
            "kind": "cloud",
            "available": bool(get_gemini_api_key()),
            "description": "استخراج سحابي عالي الدقة للعربية والإنجليزية مع توفير التوكن وتجميع الصفحات",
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
            "description": "سحابي ممتاز للمستندات العربية والجداول مع صناديق كلمات",
        },
    ]

    local_engines = [
        {
            "id": "surya",
            "name": (
                "Surya (GPU محلي مرتبط)"
                if (not has_surya_local and remote_has_surya)
                else "Surya (GPU محلي)"
            ),
            "kind": "local",
            "available": has_surya_local or remote_has_surya,
            "via_remote": bool(not has_surya_local and remote_has_surya),
            "description": (
                f"يعمل عبر جهازك المحلي المتصل ({remote_gpu_names[0]})"
                if (not has_surya_local and remote_has_surya and remote_gpu_names)
                else "سريع ودقيق للعربية والإنجليزية مع ترتيب القراءة وصناديق السطور"
            ),
        },
        {
            "id": "qari_hybrid",
            "name": (
                "Qari + Surya (GPU محلي مرتبط)"
                if (not has_qari_local and remote_has_qari)
                else "Qari OCR + Surya (أعلى دقة عربية)"
            ),
            "kind": "local",
            "available": has_qari_local or remote_has_qari,
            "via_remote": bool(not has_qari_local and remote_has_qari),
            "description": (
                f"كشف وقراءة بنموذج Qari عبر جهازك المحلي المتصل ({remote_gpu_names[0]})"
                if (not has_qari_local and remote_has_qari and remote_gpu_names)
                else "كشف السطور بـ Surya وقراءتها بنموذج Qari المتخصص بالعربية والتشكيل"
            ),
        },
    ]

    # In cloud_only mode, expose ONLY Cloud API engines; in hybrid mode expose both Cloud + Local GPU
    if mode == "cloud_only":
        engine_list = cloud_engines
    else:
        engine_list = (local_engines + cloud_engines) if (has_surya_local or remote_has_surya) else (cloud_engines + local_engines)

    return {
        "ocr_mode": mode,
        "limits": {
            "max_pages": settings.max_pages,
            "max_upload_mb": settings.max_upload_mb,
            "retention_hours": settings.document_ttl_hours,
        },
        "hardware": {
            "cuda": bool(gpu_name),
            "gpu_name": gpu_name,
            "remote_gpu_connected": bool(remote_workers),
            "remote_workers": remote_workers,
        },
        "engines": engine_list,
    }
