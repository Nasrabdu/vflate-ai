"""Unified OCR dispatcher across local GPU engines and Cloud APIs."""
from __future__ import annotations

import importlib.util

from PIL import Image

from ..secrets import (
    get_azure_docintel_credentials,
    get_gemini_api_key,
    get_google_vision_api_key,
)
from .base import OCRResult
from .cloud_providers import recognize_azure_read, recognize_gemini_batch, recognize_google_vision
from .qari_provider import recognize_pages_qari_hybrid
from .surya_provider import recognize_pages_surya


def queue_for_engine(engine: str) -> str:
    if engine in ("google_vision", "azure_read", "gemini_hybrid"):
        return "cloud"
    return "gpu"


def is_engine_available(engine: str) -> bool:
    if engine == "surya":
        return importlib.util.find_spec("surya") is not None
    if engine == "qari_hybrid":
        return importlib.util.find_spec("transformers") is not None and importlib.util.find_spec("torch") is not None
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
    for cand in ("surya", "gemini_hybrid", "google_vision", "azure_read", "qari_hybrid"):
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
