"""Pydantic schemas for API requests/responses."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

OcrEngine = Literal[
    "surya",
    "qari_hybrid",
    "gemini_browser",
    "mistral_ocr",
    "openrouter",
    "google_vision",
    "azure_read",
    "gemini_hybrid",
]
ColorMode = Literal["original", "color", "gray", "bw"]


class ProcessingSettings(BaseModel):
    """vFlat-style processing options for a document."""

    preset: Literal["book", "flat", "photo", "custom"] = "flat"
    color_mode: ColorMode = "bw"
    split_spreads: Literal["auto", "off", "force"] = "auto"
    rtl_order: bool = True  # when splitting a spread: right page first (Arabic books)
    auto_crop: bool = True  # detect page borders / perspective
    dewarp: bool = False  # curve correction (UVDoc)
    deskew: bool = True
    remove_shadows: bool = True
    clean_borders: bool = True  # remove dark scan borders / fingers on margins
    ocr_engine: OcrEngine = "surya"
    languages: list[str] = Field(default_factory=lambda: ["ar", "en"])
    keep_digital_pages: bool = True  # pages that already contain a good text layer are kept as-is
    auto_ocr: bool = False  # upload stages pages first; user selects pages or 'Select All' to run OCR
    token_saver: bool = True  # auto-trim white margins + grayscale + optimal resolution + compact JSON
    text_only: bool = False  # omit bounding boxes for maximum speed/token savings (Word/TXT)
    ocr_batch_size: int = 3  # 1..4 pages packed per Gemini API request


PRESETS: dict[str, dict] = {
    "book": dict(color_mode="bw", split_spreads="auto", auto_crop=True, dewarp=True, deskew=True, remove_shadows=True, clean_borders=True),
    "flat": dict(color_mode="bw", split_spreads="off", auto_crop=False, dewarp=False, deskew=True, remove_shadows=True, clean_borders=True),
    "photo": dict(color_mode="color", split_spreads="auto", auto_crop=True, dewarp=True, deskew=True, remove_shadows=True, clean_borders=False),
}


class UploadInit(BaseModel):
    filename: str
    size_bytes: int


class UploadInitOut(BaseModel):
    upload_id: str
    chunk_size: int
    total_chunks: int
    received_chunks: list[int] = []


class DocumentCreate(BaseModel):
    upload_id: str
    title: str | None = None
    settings: ProcessingSettings = Field(default_factory=ProcessingSettings)


class DocumentOut(BaseModel):
    id: str
    title: str
    status: str
    source_page_count: int
    total_pages: int
    done_pages: int
    failed_pages: int
    progress: float
    eta_seconds: int | None = None
    settings: dict
    output_ready: bool
    output_size_bytes: int
    source_size_bytes: int
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    expires_at: datetime | None = None
    stage_counts: dict[str, int] = {}
    cover_page_id: str | None = None
    ocr_done_pages: int = 0


class DocumentPatch(BaseModel):
    title: str


class RunOcrIn(BaseModel):
    ocr_engine: OcrEngine | None = None
    scope: Literal["unrecognized", "all", "selected"] = "unrecognized"
    page_ids: list[str] = []
    re_enhance: bool = False
    preset: Literal["book", "flat", "photo"] | None = None
    token_saver: bool | None = None
    text_only: bool | None = None
    ocr_batch_size: int | None = None


class PageOut(BaseModel):
    id: str
    index: int  # 1-based display position
    source_index: int
    sub_index: int
    split_side: str | None
    status: str
    page_type: str
    width_px: int
    height_px: int
    rotation: int
    avg_confidence: float | None
    ocr_engine: str | None
    text_edited: bool
    error: str | None
    has_clean: bool
    has_text: bool = False
    text_preview: str = ""


class PageDetail(PageOut):
    raw_text: str
    lines: list[dict] = []
    overrides: dict = {}
    timings: dict = {}


class PagePatch(BaseModel):
    rotation: int | None = None
    raw_text: str | None = None
    deleted: bool | None = None


class ReprocessIn(BaseModel):
    overrides: dict = {}


class ReorderIn(BaseModel):
    page_ids: list[str]


class BatchPagesIn(BaseModel):
    page_ids: list[str]
    action: Literal["delete", "rotate_cw"]


class ExportCreate(BaseModel):
    format: Literal["pdf", "txt", "md", "docx", "json"]
    quality: Literal["small", "balanced", "high"] = "balanced"


class ExportOut(BaseModel):
    id: str
    format: str
    status: str
    size_bytes: int
    error: str | None
    created_at: datetime


class BrowserOcrLineIn(BaseModel):
    text: str
    bbox: list[float] | None = None
    confidence: float = 0.97


class BrowserOcrPageResultIn(BaseModel):
    page_id: str
    lines: list[BrowserOcrLineIn] = Field(default_factory=list)
    raw_text: str | None = None
    model: str = "gemini-3.5-flash-lite"
    prompt_tokens: int = 0
    output_tokens: int = 0
    thoughts_tokens: int = 0
    total_tokens: int = 0
    elapsed_s: float = 0.0
    skipped_blank: bool = False


class BrowserOcrSubmitIn(BaseModel):
    results: list[BrowserOcrPageResultIn] = Field(default_factory=list)
    finalize: bool = False
