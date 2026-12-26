"""Unified OCR dispatcher across local GPU engines and Cloud APIs."""
from __future__ import annotations

import importlib.util

from PIL import Image

from ..secrets import (
    get_azure_docintel_credentials,
    get_gemini_api_key,
    get_google_vision_api_key,
    get_mistral_api_key,
    get_ocr_mode,
    get_openrouter_api_key,
)
from .base import OCRResult
from .cloud_providers import (
    recognize_azure_read,
    recognize_gemini_batch,
    recognize_google_vision,
    recognize_mistral_ocr,
    recognize_openrouter_vision,
)
from .qari_provider import recognize_pages_qari_hybrid
from .surya_provider import recognize_pages_surya


def queue_for_engine(engine: str) -> str:
    if engine in ("mistral_ocr", "openrouter", "google_vision", "azure_read", "gemini_hybrid"):
        return "cloud"
    return "gpu"


def is_engine_available(engine: str) -> bool:
    mode = get_ocr_mode()
    if engine in ("surya", "qari_hybrid"):
        if mode == "cloud_only":
            return False
        from ..routers.remote_gpu import remote_gpu_supports

        if engine == "surya":
            return (importlib.util.find_spec("surya") is not None) or remote_gpu_supports("surya")
        return (
            importlib.util.find_spec("transformers") is not None
            and importlib.util.find_spec("torch") is not None
        ) or remote_gpu_supports("qari_hybrid")
    if engine == "mistral_ocr":
        return bool(get_mistral_api_key())
    if engine == "openrouter":
        return bool(get_openrouter_api_key())
    if engine == "google_vision":
        return bool(get_google_vision_api_key())
    if engine == "azure_read":
        ep, key = get_azure_docintel_credentials()
        return bool(ep and key)
    if engine == "gemini_hybrid":
        return bool(get_gemini_api_key())
    return False


def first_available_engine(preferred: str = "surya") -> str | None:
    if is_engine_available(preferred):
        return preferred
    mode = get_ocr_mode()
    order = (
        ("mistral_ocr", "openrouter", "gemini_hybrid", "google_vision", "azure_read")
        if mode == "cloud_only"
        else ("surya", "mistral_ocr", "openrouter", "gemini_hybrid", "google_vision", "azure_read", "qari_hybrid")
    )
    for cand in order:
        if is_engine_available(cand):
            return cand
    return None


def run_ocr_batch(
    engine: str,
    images: list[Image.Image],
    languages: list[str] | None = None,
    options: dict | None = None,
) -> list[OCRResult]:
    langs = languages or ["ar", "en"]
    opts = options or {}
    if engine == "surya":
        return recognize_pages_surya(images, langs)
    if engine == "qari_hybrid":
        return recognize_pages_qari_hybrid(images, langs)
    if engine == "mistral_ocr":
        return [recognize_mistral_ocr(im, langs, token_saver=bool(opts.get("token_saver", True))) for im in images]
    if engine == "openrouter":
        return [
            recognize_openrouter_vision(
                im,
                langs,
                token_saver=bool(opts.get("token_saver", True)),
                text_only=bool(opts.get("text_only", False)),
            )
            for im in images
        ]
    if engine == "google_vision":
        return [recognize_google_vision(im, langs) for im in images]
    if engine == "azure_read":
        return [recognize_azure_read(im, langs) for im in images]
    if engine == "gemini_hybrid":
        return recognize_gemini_batch(
            images,
            langs,
            token_saver=bool(opts.get("token_saver", True)),
            text_only=bool(opts.get("text_only", False)),
        )
    raise ValueError(f"Unsupported OCR engine: {engine}")
