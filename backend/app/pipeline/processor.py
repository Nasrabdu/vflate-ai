"""Per-page streaming renderer & vFlat image processing orchestrator."""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import cv2
import fitz  # PyMuPDF
import numpy as np
from PIL import Image

from ..config import get_settings
from ..storage import get_storage, page_key
from .dewarper import dewarp_page
from .enhancer import apply_color_mode, clean_scan_borders_and_fingers, deskew_image
from .perspective import auto_crop_perspective

settings = get_settings()


def render_pdf_page_bgr(
    pdf_path: Path,
    source_index: int,
    dpi: int | None = None,
    crop_box: list[float] | None = None,
    rotation: int = 0,
) -> tuple[np.ndarray, float, float]:
    """Render a single PDF page to a BGR numpy array with decompression-bomb protection."""
    target_dpi = dpi or settings.render_dpi
    doc = fitz.open(pdf_path)
    try:
        page = doc[source_index]
        rect = page.rect
        w_pt, h_pt = float(rect.width), float(rect.height)

        clip = None
        if crop_box and len(crop_box) == 4:
            x0, y0, x1, y1 = crop_box
            clip = fitz.Rect(rect.x0 + x0 * w_pt, rect.y0 + y0 * h_pt, rect.x0 + x1 * w_pt, rect.y0 + y1 * h_pt)
            w_pt, h_pt = float(clip.width), float(clip.height)

        zoom = target_dpi / 72.0
        est_pixels = (w_pt * zoom) * (h_pt * zoom)
        if est_pixels > settings.max_render_pixels:
            scale_down = (settings.max_render_pixels / max(1.0, est_pixels)) ** 0.5
            zoom *= scale_down

        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
        rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        if pix.n == 1:
            bgr = cv2.cvtColor(rgb, cv2.COLOR_GRAY2BGR)
        else:
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    finally:
        doc.close()

    rot = rotation % 360
    if rot == 90:
        bgr = cv2.rotate(bgr, cv2.ROTATE_90_CLOCKWISE)
        w_pt, h_pt = h_pt, w_pt
    elif rot == 180:
        bgr = cv2.rotate(bgr, cv2.ROTATE_180)
    elif rot == 270:
        bgr = cv2.rotate(bgr, cv2.ROTATE_90_COUNTERCLOCKWISE)
        w_pt, h_pt = h_pt, w_pt

    return bgr, w_pt, h_pt


def _save_webp(bgr: np.ndarray, key: str, max_dim: int | None = None, quality: int = 82) -> None:
    img = bgr
    if max_dim and max(img.shape[:2]) > max_dim:
        h, w = img.shape[:2]
        scale = max_dim / max(h, w)
        img = cv2.resize(img, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    pil = Image.fromarray(rgb)
    st = get_storage()
    p = st.path(key)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp.webp")
    pil.save(tmp, format="WEBP", quality=quality, method=4)
    tmp.replace(p)


def save_preview_assets(doc_id: str, page_id: str, bgr: np.ndarray, prefix: str = "") -> None:
    """Save full-view preview and fast virtual-grid thumbnail."""
    full_name = f"{prefix}orig.webp" if not prefix else f"{prefix}.webp"
    thumb_name = "thumb.webp" if not prefix else f"{prefix}_thumb.webp"
    _save_webp(bgr, page_key(doc_id, page_id, full_name), max_dim=1800, quality=82)
    _save_webp(bgr, page_key(doc_id, page_id, thumb_name), max_dim=320, quality=72)


def process_page_image(
    doc_id: str,
    page_id: str,
    pdf_path: Path,
    source_index: int,
    crop_box: list[float] | None,
    rotation: int,
    effective_settings: dict,
) -> dict:
    """Run full vFlat enhancement on one page and persist preview + OCR-ready images.

    Returns dict with width_px, height_px, width_pt, height_pt, sha256, timings, ocr_image_key.
    """
    t0 = time.perf_counter()
    timings: dict[str, float] = {}

    bgr, w_pt, h_pt = render_pdf_page_bgr(pdf_path, source_index, crop_box=crop_box, rotation=rotation)
    timings["render_s"] = round(time.perf_counter() - t0, 3)

    # Save "Before" preview images for the studio Before/After slider
    save_preview_assets(doc_id, page_id, bgr, prefix="")

    work = bgr
    if effective_settings.get("auto_crop", False):
        ts = time.perf_counter()
        work, cropped = auto_crop_perspective(work)
        timings["crop_s"] = round(time.perf_counter() - ts, 3)
        timings["cropped"] = 1.0 if cropped else 0.0

    if effective_settings.get("dewarp", False) and settings.enable_dewarp:
        ts = time.perf_counter()
        work, dewarped = dewarp_page(work)
        timings["dewarp_s"] = round(time.perf_counter() - ts, 3)
        timings["dewarped"] = 1.0 if dewarped else 0.0

    if effective_settings.get("deskew", True):
        ts = time.perf_counter()
        work, angle = deskew_image(work)
        timings["deskew_s"] = round(time.perf_counter() - ts, 3)
        timings["skew_deg"] = angle

    if effective_settings.get("clean_borders", True):
        ts = time.perf_counter()
        work = clean_scan_borders_and_fingers(work)
        timings["borders_s"] = round(time.perf_counter() - ts, 3)

    ts = time.perf_counter()
    color_mode = effective_settings.get("color_mode", "bw")
    remove_shadows = bool(effective_settings.get("remove_shadows", True))
    work = apply_color_mode(work, color_mode=color_mode, remove_shadows=remove_shadows)
    timings["enhance_s"] = round(time.perf_counter() - ts, 3)

    # Save "After" preview + thumbnail
    save_preview_assets(doc_id, page_id, work, prefix="clean")

    # Save high-res clean PNG/JPG for OCR & final PDF assembly
    ocr_key = page_key(doc_id, page_id, "clean_full.png")
    st = get_storage()
    p = st.path(ocr_key)
    p.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", work, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    if not ok:
        raise RuntimeError("Failed to encode cleaned page image")
    raw_bytes = buf.tobytes()
    st.put_bytes(ocr_key, raw_bytes)

    # Content hash for OCR cache/deduplication (downscaled grayscale hash is fast & deterministic)
    small_hash = cv2.resize(cv2.cvtColor(work, cv2.COLOR_BGR2GRAY), (256, 256), interpolation=cv2.INTER_AREA)
    sha = hashlib.sha256(small_hash.tobytes()).hexdigest()

    h_px, w_px = work.shape[:2]
    # Keep proportional PDF points based on final cleaned aspect ratio
    if h_px > 0 and w_px > 0 and h_pt > 0:
        w_pt = h_pt * (w_px / h_px)

    timings["enhance_total_s"] = round(time.perf_counter() - t0, 3)
    return {
        "width_px": int(w_px),
        "height_px": int(h_px),
        "width_pt": round(float(w_pt), 2),
        "height_pt": round(float(h_pt), 2),
        "sha256": sha,
        "timings": timings,
        "ocr_image_key": ocr_key,
    }
