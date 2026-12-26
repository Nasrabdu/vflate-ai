"""Central configuration loaded from environment variables / .env file."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    # --- Core ---
    app_name: str = "Vflate PDF Studio"
    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'vflate.db').as_posix()}"
    storage_dir: Path = BASE_DIR / "data" / "storage"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # --- Authentication ---
    auth_enabled: bool = False
    auth_session_hours: int = 168  # 7 days
    auth_cookie_name: str = "vflate_session"

    # --- Limits ---
    max_pages: int = 1000
    max_upload_mb: int = 1024
    upload_chunk_mb: int = 2
    max_render_pixels: int = 40_000_000  # guard against decompression bombs
    document_ttl_hours: int = 48  # auto-delete uploaded files after 2 days to save disk space
    upload_ttl_hours: int = 24  # auto-delete abandoned partial uploads after 24 hours
    cleanup_interval_seconds: int = 900  # periodic retention sweep every 15 minutes

    # --- Rendering / output ---
    render_dpi: int = 300  # DPI used for processing + OCR
    output_color_dpi: int = 200  # DPI of colour/greyscale images embedded in final PDF
    output_jpeg_quality: int = 75

    # --- Queue / worker ---
    task_max_attempts: int = 3
    task_lock_timeout_s: int = 900
    gpu_batch_pages: int = 4  # pages claimed together by a GPU OCR worker
    cloud_concurrency: int = 6

    # --- Models / OCR execution mode ---
    # cloud_only: VPS API-only mode (Gemini / Google Vision / Azure only)
    # hybrid: Cloud APIs + local GPU engines (either directly installed or via remote GPU bridge)
    ocr_mode: str = "hybrid"  # cloud_only | hybrid
    remote_gpu_token: str = ""
    remote_gpu_ttl_seconds: int = 45
    device: str = "auto"  # auto | cuda | cpu
    enable_dewarp: bool = True
    qari_model_id: str = "NAMAA-Space/Qari-OCR-v0.3-VL-2B-Instruct"
    qari_load_in_4bit: bool = False
    qari_line_batch: int = 16
    qari_max_new_tokens: int = 160
    low_vram: bool = True  # unload Surya recognition when Qari is used (8GB GPUs)

    # --- Cloud OCR providers ---
    mistral_api_key: str = ""
    mistral_ocr_model: str = "mistral-ocr-latest"
    openrouter_api_key: str = ""
    openrouter_model: str = "particle-ai/particle-1:free"
    google_vision_api_key: str = ""
    azure_docintel_endpoint: str = ""  # e.g. https://<name>.cognitiveservices.azure.com
    azure_docintel_key: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_token_budget: int = 1_000_000
    gemini_batch_pages: int = 3
    gemini_smart_max_dim: int = 1344

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.storage_dir.mkdir(parents=True, exist_ok=True)
    if s.database_url.startswith("sqlite"):
        (BASE_DIR / "data").mkdir(parents=True, exist_ok=True)
    return s
