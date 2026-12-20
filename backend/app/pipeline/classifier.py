"""Classify PDF pages as digital (usable native text), scanned (image-only / garbled text), or blank."""
from __future__ import annotations

import fitz  # PyMuPDF

from ..arabic import clean_ocr_text, is_garbled_text_layer, is_rtl_text


def classify_pdf_page(page: fitz.Page) -> tuple[str, dict | None]:
    """Return (page_type, native_ocr_payload_or_None).

    page_type in {"digital", "scanned", "blank"}.
    If "digital", returns an OCR-compatible payload {"text", "lines", "width_pt", "height_pt"}
    directly from the native PDF text layer so no redundant OCR is needed.
    """
    rect = page.rect
    page_area = max(1.0, rect.width * rect.height)
    raw_text = page.get_text("text") or ""
    cleaned = clean_ocr_text(raw_text)
    non_ws = len("".join(cleaned.split()))

    # Measure fraction of the page covered by raster images
    img_area = 0.0
    try:
        for info in page.get_image_info(xrefs=False):
            bbox = info.get("bbox")
            if bbox:
                w = max(0.0, min(rect.x1, bbox[2]) - max(rect.x0, bbox[0]))
                h = max(0.0, min(rect.y1, bbox[3]) - max(rect.y0, bbox[1]))
                img_area += w * h
    except Exception:  # noqa: BLE001
        img_area = 0.0
    img_ratio = min(1.0, img_area / page_area)

    # Purely blank page (no text, no images, no drawings)
    if non_ws == 0 and img_ratio < 0.01:
        drawings = page.get_drawings()
        if not drawings:
            return "blank", {"text": "", "lines": [], "avg_confidence": 1.0}

    # Check if native text layer is healthy and substantial
    if non_ws >= 35 and not is_garbled_text_layer(cleaned):
        # If there is a giant scan image behind tiny hidden/header text, still OCR it
        if img_ratio > 0.72 and non_ws < 120:
            return "scanned", None
        return "digital", extract_native_ocr_payload(page)

    return "scanned", None


def extract_native_ocr_payload(page: fitz.Page) -> dict:
    """Convert native PyMuPDF text blocks into our unified normalized-coordinate OCR format."""
    rect = page.rect
    W = max(1.0, rect.width)
    H = max(1.0, rect.height)

    words = page.get_text("words")  # (x0, y0, x1, y1, word, block_no, line_no, word_no)
    # Group by (block_no, line_no)
    grouped: dict[tuple[int, int], list[tuple]] = {}
    for w in words:
        key = (int(w[5]), int(w[6]))
        grouped.setdefault(key, []).append(w)

    lines = []
    text_lines = []
    for key in sorted(grouped.keys()):
        ws = grouped[key]
        ws.sort(key=lambda item: item[7])
        raw_line = " ".join(str(item[4]) for item in ws)
        line_text = clean_ocr_text(raw_line)
        if not line_text:
            continue
        x0 = min(item[0] for item in ws) / W
        y0 = min(item[1] for item in ws) / H
        x1 = max(item[2] for item in ws) / W
        y1 = max(item[3] for item in ws) / H
        word_items = [
            {
                "text": clean_ocr_text(str(item[4])),
                "bbox": [
                    round(max(0.0, item[0] / W), 5),
                    round(max(0.0, item[1] / H), 5),
                    round(min(1.0, item[2] / W), 5),
                    round(min(1.0, item[3] / H), 5),
                ],
                "confidence": 1.0,
            }
            for item in ws
            if clean_ocr_text(str(item[4]))
        ]
        lines.append(
            {
                "text": line_text,
                "bbox": [round(max(0.0, x0), 5), round(max(0.0, y0), 5), round(min(1.0, x1), 5), round(min(1.0, y1), 5)],
                "confidence": 1.0,
                "rtl": is_rtl_text(line_text),
                "words": word_items,
            }
        )
        text_lines.append(line_text)

    return {
        "text": "\n".join(text_lines),
        "lines": lines,
        "avg_confidence": 1.0,
        "engine": "native_pdf",
    }
