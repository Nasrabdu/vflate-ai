"""Streaming searchable PDF builder (up to 1,000+ pages, compact size, 1-to-1 RTL/BiDi Unicode text layer, Linearized)."""
from __future__ import annotations

import io
import json
import logging
import os
import threading
from pathlib import Path

import cv2
import fitz  # PyMuPDF
import pikepdf
from bidi.algorithm import get_display
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from PIL import Image

from ..arabic import clean_ocr_text, has_arabic, is_rtl_text
from ..config import get_settings
from ..models import Document, Page
from ..storage import get_storage, output_key, page_key

log = logging.getLogger(__name__)
settings = get_settings()

# Quality profiles for final PDF image compression
QUALITY_PROFILES = {
    "small": {"max_dpi": 160, "jpeg_q": 62, "bw_1bit": True},
    "balanced": {"max_dpi": 210, "jpeg_q": 76, "bw_1bit": False},
    "high": {"max_dpi": 300, "jpeg_q": 88, "bw_1bit": False},
}

_font_lock = threading.Lock()
_INVISIBLE_FONT_PATH = Path(__file__).resolve().parent.parent / "assets" / "VflateInvisible.ttf"


def ensure_invisible_unicode_font() -> Path:
    """Create (once) a tiny ~7KB 1-to-1 Unicode GlyphlessFont TTF for invisible PDF text layers.

    Why not a standard Windows TTF (like Arial/Tahoma)?
    Standard Arabic TTFs map multiple codepoints to the same glyph ID (e.g. 0x0627 & 0xFE8D,
    0x0020 & 0x00A0), which corrupts PDF /ToUnicode CMaps and breaks Arabic Ctrl+F search & copy-paste.
    A 1-to-1 unique-glyph TTF guarantees exact logical Arabic + English Unicode round-tripping
    across Chrome, Edge, Adobe Acrobat, PDF.js, and PyMuPDF with < 8 KB overhead across 1,000 pages.
    """
    if _INVISIBLE_FONT_PATH.exists() and _INVISIBLE_FONT_PATH.stat().st_size > 2000:
        return _INVISIBLE_FONT_PATH

    with _font_lock:
        if _INVISIBLE_FONT_PATH.exists() and _INVISIBLE_FONT_PATH.stat().st_size > 2000:
            return _INVISIBLE_FONT_PATH

        codepoints = (
            list(range(0x0020, 0x007F))  # Basic ASCII
            + [cp for cp in range(0x00A1, 0x0100) if cp != 0x00AD]  # Latin-1 (skip NBSP & soft hyphen)
            + list(range(0x0600, 0x0700))  # Full Arabic block (letters, hamza, tashkeel, digits, punct)
            + list(range(0x0750, 0x0780))  # Arabic Supplement
            + [0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D, 0x2022, 0x2026]
        )

        glyph_order = [".notdef"] + [f"u{cp:04X}" for cp in codepoints]
        cmap = {cp: f"u{cp:04X}" for cp in codepoints}

        fb = FontBuilder(1000, isTTF=True)
        fb.setupGlyphOrder(glyph_order)
        fb.setupCharacterMap(cmap)

        pen = TTGlyphPen(None)
        empty_glyph = pen.glyph()
        fb.setupGlyf({g: empty_glyph for g in glyph_order})

        metrics = {".notdef": (500, 0)}
        for cp in codepoints:
            g = f"u{cp:04X}"
            if 0x064B <= cp <= 0x065F or cp == 0x0670:  # zero-width diacritics (tashkeel)
                w = 0
            elif cp == 0x0020:
                w = 300
            elif 0x0600 <= cp <= 0x077F:
                w = 480
            else:
                w = 520
            metrics[g] = (w, 0)

        fb.setupHorizontalMetrics(metrics)
        fb.setupHorizontalHeader(ascent=850, descent=-200)
        fb.setupNameTable({"familyName": "VflateInvisible", "styleName": "Regular"})
        fb.setupOS2(sTypoAscender=850, sTypoDescender=-200, usWinAscent=850, usWinDescent=200)
        fb.setupPost()
        fb.setupMaxp()

        _INVISIBLE_FONT_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _INVISIBLE_FONT_PATH.with_suffix(".tmp.ttf")
        fb.save(str(tmp))
        os.replace(tmp, _INVISIBLE_FONT_PATH)
        return _INVISIBLE_FONT_PATH


def find_unicode_font() -> Path | None:
    """Locate a visible Arabic+Latin system TrueType font (for rendering test PDFs / drawings)."""
    candidates = [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf",
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "tahoma.ttf",
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "segoeui.ttf",
        Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    for p in candidates:
        if p.exists():
            return p
    return None


def _encode_page_image_for_pdf(img_path: Path, color_mode: str, quality: str, w_pt: float, h_pt: float) -> bytes:
    """Compress cleaned page image cleanly so 1,000 pages stay compact (30–250 MB instead of gigabytes)."""
    prof = QUALITY_PROFILES.get(quality, QUALITY_PROFILES["balanced"])
    target_w = max(400, int(round((w_pt / 72.0) * prof["max_dpi"])))
    target_h = max(400, int(round((h_pt / 72.0) * prof["max_dpi"])))

    bgr = cv2.imread(str(img_path), cv2.IMREAD_COLOR)
    if bgr is None:
        return img_path.read_bytes()

    h, w = bgr.shape[:2]
    if w > target_w or h > target_h:
        scale = min(target_w / max(1, w), target_h / max(1, h))
        bgr = cv2.resize(bgr, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)

    if color_mode == "bw" and prof["bw_1bit"]:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        pil = Image.fromarray(gray).convert("1", dither=Image.Dither.NONE)
        buf = io.BytesIO()
        pil.save(buf, format="PNG", optimize=True)
        return buf.getvalue()

    if color_mode in ("bw", "gray"):
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        pil = Image.fromarray(gray, mode="L")
        buf = io.BytesIO()
        pil.save(buf, format="JPEG", quality=prof["jpeg_q"], optimize=True)
        return buf.getvalue()

    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    pil = Image.fromarray(rgb, mode="RGB")
    buf = io.BytesIO()
    pil.save(buf, format="JPEG", quality=prof["jpeg_q"], optimize=True, progressive=True)
    return buf.getvalue()


def _inject_invisible_text_layer(
    pdf_page: fitz.Page,
    w_pt: float,
    h_pt: float,
    lines: list[dict],
    raw_text: str,
    text_edited: bool,
    inv_font: fitz.Font,
) -> None:
    """Overlay an invisible (render_mode=3) 1-to-1 Unicode BiDi text layer over the scanned image."""
    effective_lines = lines
    if text_edited or (not effective_lines and raw_text.strip()):
        split_lines = [ln for ln in clean_ocr_text(raw_text).splitlines() if ln.strip()]
        n = max(1, len(split_lines))
        effective_lines = [
            {
                "text": ln,
                "bbox": [0.05, 0.04 + (i / n) * 0.92, 0.95, 0.04 + ((i + 1) / n) * 0.92],
                "rtl": is_rtl_text(ln),
                "words": [],
            }
            for i, ln in enumerate(split_lines)
        ]

    if not effective_lines:
        return

    tw = fitz.TextWriter(pdf_page.rect)
    wrote_any = False

    for ln in effective_lines:
        txt = clean_ocr_text(str(ln.get("text", "")))
        if not txt:
            continue
        bbox = ln.get("bbox") or [0.05, 0.05, 0.95, 0.10]
        x0 = max(1.0, float(bbox[0]) * w_pt)
        y0 = max(1.0, float(bbox[1]) * h_pt)
        x1 = min(w_pt - 1.0, float(bbox[2]) * w_pt)
        y1 = min(h_pt - 1.0, float(bbox[3]) * h_pt)
        box_w = max(6.0, x1 - x0)
        box_h = max(6.0, y1 - y0)

        # Visual-order BiDi layout (ISO 32000 PDF convention) with 1-to-1 logical codepoints (no presentation forms)
        if has_arabic(txt):
            base_dir = "R" if is_rtl_text(txt) else "L"
            draw_txt = get_display(txt, base_dir=base_dir)
        else:
            draw_txt = txt

        fs = max(4.0, min(48.0, box_h * 0.78))
        measured_w = inv_font.text_length(draw_txt, fontsize=fs)
        if measured_w > box_w * 1.02 and measured_w > 0:
            fs = max(3.0, fs * (box_w / measured_w))

        baseline_y = min(h_pt - 2.0, max(fs + 1.0, y0 + box_h * 0.80))
        if has_arabic(txt) and is_rtl_text(txt):
            text_w = inv_font.text_length(draw_txt, fontsize=fs)
            start_x = max(x0, x1 - text_w)
        else:
            start_x = x0

        try:
            tw.append(fitz.Point(start_x, baseline_y), draw_txt, font=inv_font, fontsize=fs)
            wrote_any = True
        except Exception as e:  # noqa: BLE001
            log.debug("Failed appending invisible line text '%s': %s", txt[:30], e)

    if wrote_any:
        tw.write_text(pdf_page, render_mode=3)  # 3 Tr = invisible searchable & selectable text


def build_searchable_pdf(
    doc: Document,
    pages: list[Page],
    dest_key: str | None = None,
    quality: str = "balanced",
) -> tuple[str, int]:
    """Assemble all non-deleted pages into a compact, linearized searchable PDF.

    Streams one page at a time so even a 1,000-page book uses bounded memory (< 300 MB).
    Returns (storage_key, size_bytes).
    """
    st = get_storage()
    out_key = dest_key or output_key(doc.id, f"searchable-{quality}.pdf")
    out_path = st.path(out_key)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_raw = out_path.with_suffix(".raw.pdf")
    tmp_lin = out_path.with_suffix(".lin.pdf")

    inv_font = fitz.Font(fontfile=str(ensure_invisible_unicode_font()))

    source_pdf_path = st.path(doc.source_key)
    src_doc = fitz.open(source_pdf_path)
    out_doc = fitz.open()
    doc_settings = doc.settings or {}

    try:
        for p in pages:
            if p.deleted:
                continue

            # Keep native digital pages OR unconverted imported pages intact directly from source PDF
            if (
                (p.page_type == "digital" and doc_settings.get("keep_digital_pages", True))
                or p.status == "imported"
            ) and not p.text_edited and p.rotation == 0 and not p.crop_box and not p.overrides:
                out_doc.insert_pdf(src_doc, from_page=p.source_index, to_page=p.source_index)
                continue

            w_pt = p.width_pt if p.width_pt and p.width_pt > 10 else 595.0
            h_pt = p.height_pt if p.height_pt and p.height_pt > 10 else 842.0
            new_page = out_doc.new_page(width=w_pt, height=h_pt)

            img_candidates = [
                page_key(doc.id, p.id, "clean_full.png"),
                page_key(doc.id, p.id, "clean.webp"),
                page_key(doc.id, p.id, "orig.webp"),
            ]
            chosen = next((st.path(k) for k in img_candidates if st.exists(k)), None)
            if chosen is not None:
                eff_color = (p.overrides or {}).get("color_mode") or doc_settings.get("color_mode", "bw")
                img_bytes = _encode_page_image_for_pdf(chosen, eff_color, quality, w_pt, h_pt)
                new_page.insert_image(fitz.Rect(0, 0, w_pt, h_pt), stream=img_bytes)
            else:
                # Fallback render directly from source PDF (e.g. cropped/rotated imported page not yet enhanced)
                from .processor import render_pdf_page_bgr

                bgr, _, _ = render_pdf_page_bgr(
                    source_pdf_path, p.source_index, dpi=180, crop_box=p.crop_box, rotation=p.rotation
                )
                ok_enc, enc_buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok_enc:
                    new_page.insert_image(fitz.Rect(0, 0, w_pt, h_pt), stream=enc_buf.tobytes())

            ocr_lines: list[dict] = []
            ocr_k = page_key(doc.id, p.id, "ocr.json")
            if st.exists(ocr_k):
                ocr_lines = json.loads(st.get_bytes(ocr_k)).get("lines", [])

            _inject_invisible_text_layer(
                new_page,
                w_pt=w_pt,
                h_pt=h_pt,
                lines=ocr_lines,
                raw_text=p.raw_text or "",
                text_edited=bool(p.text_edited),
                inv_font=inv_font,
            )

        out_doc.set_metadata(
            {
                "title": doc.title,
                "creator": "Vflate PDF Studio",
                "producer": "Vflate PDF Studio (PyMuPDF + pikepdf)",
            }
        )
        out_doc.save(tmp_raw, garbage=4, deflate=True, clean=True)
    finally:
        out_doc.close()
        src_doc.close()

    # Linearize for Fast Web View (so a 1,000-page PDF opens page 1 instantaneously)
    try:
        with pikepdf.open(tmp_raw) as pdf:
            pdf.save(tmp_lin, linearize=True, compress_streams=True)
        os.replace(tmp_lin, out_path)
        tmp_raw.unlink(missing_ok=True)
    except Exception as e:  # noqa: BLE001
        log.warning("pikepdf linearize fallback (%s); saving non-linearized PDF.", e)
        os.replace(tmp_raw, out_path)
        tmp_lin.unlink(missing_ok=True)

    return out_key, out_path.stat().st_size
