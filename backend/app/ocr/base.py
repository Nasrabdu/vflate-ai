"""Unified OCR data structures, RTL/LTR word-box synthesis, and zero-GPU OpenCV line detector."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import cv2
import numpy as np
from PIL import Image

from ..arabic import clean_ocr_text, is_rtl_text


@dataclass
class OCRWord:
    text: str
    bbox: list[float]  # normalized [x0, y0, x1, y1] in 0..1
    confidence: float = 0.95


@dataclass
class OCRLine:
    text: str
    bbox: list[float]  # normalized [x0, y0, x1, y1] in 0..1
    confidence: float = 0.95
    rtl: bool = True
    words: list[OCRWord] = field(default_factory=list)


@dataclass
class OCRResult:
    text: str
    lines: list[OCRLine]
    avg_confidence: float
    engine: str
    usage: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "lines": [
                {
                    "text": ln.text,
                    "bbox": ln.bbox,
                    "confidence": round(float(ln.confidence), 4),
                    "rtl": ln.rtl,
                    "words": [asdict(w) for w in ln.words],
                }
                for ln in self.lines
            ],
            "avg_confidence": round(float(self.avg_confidence), 4),
            "engine": self.engine,
            "usage": self.usage or {},
        }


def clamp_bbox(bbox: list[float]) -> list[float]:
    x0, y0, x1, y1 = [float(v) for v in bbox]
    x0, x1 = max(0.0, min(x0, x1)), min(1.0, max(x0, x1))
    y0, y1 = max(0.0, min(y0, y1)), min(1.0, max(y0, y1))
    return [round(x0, 5), round(y0, 5), round(x1, 5), round(y1, 5)]


def split_line_to_words(line_text: str, line_bbox: list[float], confidence: float = 0.95) -> list[OCRWord]:
    """Generate proportional word bounding boxes within a line bbox, respecting RTL vs LTR order."""
    cleaned = clean_ocr_text(line_text)
    tokens = [t for t in cleaned.split(" ") if t]
    if not tokens:
        return []
    x0, y0, x1, y1 = clamp_bbox(line_bbox)
    width = max(1e-5, x1 - x0)
    rtl = is_rtl_text(cleaned)

    # Weight each word by character count (+0.6 for inter-word spacing)
    weights = [max(1.0, float(len(t))) for t in tokens]
    space_w = 0.65
    total_w = sum(weights) + space_w * max(0, len(tokens) - 1)

    words: list[OCRWord] = []
    if rtl:
        # Word 0 starts on the RIGHT edge and progresses leftward
        cursor = x1
        for i, (tok, w_len) in enumerate(zip(tokens, weights)):
            frac = w_len / total_w
            wx1 = cursor
            wx0 = max(x0, cursor - frac * width)
            words.append(OCRWord(text=tok, bbox=clamp_bbox([wx0, y0, wx1, y1]), confidence=confidence))
            cursor = wx0 - (space_w / total_w) * width if i < len(tokens) - 1 else x0
    else:
        cursor = x0
        for i, (tok, w_len) in enumerate(zip(tokens, weights)):
            frac = w_len / total_w
            wx0 = cursor
            wx1 = min(x1, cursor + frac * width)
            words.append(OCRWord(text=tok, bbox=clamp_bbox([wx0, y0, wx1, y1]), confidence=confidence))
            cursor = wx1 + (space_w / total_w) * width if i < len(tokens) - 1 else x1
    return words


def build_ocr_result(lines: list[OCRLine], engine: str, usage: dict | None = None) -> OCRResult:
    valid = [ln for ln in lines if ln.text.strip()]
    full_text = "\n".join(ln.text for ln in valid)
    avg_conf = sum(ln.confidence for ln in valid) / len(valid) if valid else 1.0
    return OCRResult(text=full_text, lines=valid, avg_confidence=avg_conf, engine=engine, usage=usage or {})


def sort_reading_order(bboxes: list[list[float]], rtl: bool = True) -> list[list[float]]:
    """Sort normalized [x0, y0, x1, y1] boxes into natural top-to-bottom, RTL/LTR reading order."""
    if not bboxes:
        return []
    # Group boxes whose vertical centers are within 0.55 * median height
    heights = sorted(max(1e-4, b[3] - b[1]) for b in bboxes)
    med_h = heights[len(heights) // 2]
    row_tol = med_h * 0.55

    ordered = sorted(bboxes, key=lambda b: (b[1] + b[3]) / 2.0)
    rows: list[list[list[float]]] = []
    for b in ordered:
        cy = (b[1] + b[3]) / 2.0
        if not rows:
            rows.append([b])
            continue
        last_cy = sum((r[1] + r[3]) / 2.0 for r in rows[-1]) / len(rows[-1])
        if abs(cy - last_cy) <= row_tol:
            rows[-1].append(b)
        else:
            rows.append([b])

    out: list[list[float]] = []
    for row in rows:
        row.sort(key=lambda b: -b[2] if rtl else b[0])
        out.extend(row)
    return out


def detect_lines_opencv(pil_img: Image.Image, rtl: bool = True) -> list[list[float]]:
    """Fast zero-GPU fallback line detector using morphological horizontal smearing."""
    rgb = np.array(pil_img.convert("RGB"))
    h, w = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    # Adaptive dark-ink mask
    bw = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 15)
    # Remove tiny noise speckles
    bw = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2)))

    # Connect letters horizontally into text lines
    kw = max(18, int(w * 0.028))
    kh = max(2, int(h * 0.0025))
    smeared = cv2.dilate(bw, cv2.getStructuringElement(cv2.MORPH_RECT, (kw, kh)), iterations=1)

    cnts, _ = cv2.findContours(smeared, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes: list[list[float]] = []
    min_h = max(8, int(h * 0.006))
    min_w = max(16, int(w * 0.015))
    pad_x = int(w * 0.005)
    pad_y = int(h * 0.003)

    for c in cnts:
        x, y, bw_c, bh_c = cv2.boundingRect(c)
        if bh_c < min_h or bw_c < min_w:
            continue
        if bh_c > h * 0.25 and bw_c > w * 0.7:
            # Large merged block: subdivide by horizontal projection valleys
            sub = bw[y : y + bh_c, x : x + bw_c]
            proj = sub.sum(axis=1)
            in_line = False
            start = 0
            thresh = max(1.0, proj.max() * 0.04)
            for r in range(len(proj)):
                if proj[r] > thresh and not in_line:
                    in_line = True
                    start = r
                elif proj[r] <= thresh and in_line:
                    in_line = False
                    if r - start >= min_h:
                        boxes.append(
                            clamp_bbox(
                                [
                                    (x - pad_x) / w,
                                    (y + start - pad_y) / h,
                                    (x + bw_c + pad_x) / w,
                                    (y + r + pad_y) / h,
                                ]
                            )
                        )
            if in_line and len(proj) - start >= min_h:
                boxes.append(
                    clamp_bbox(
                        [
                            (x - pad_x) / w,
                            (y + start - pad_y) / h,
                            (x + bw_c + pad_x) / w,
                            (y + len(proj) + pad_y) / h,
                        ]
                    )
                )
            continue

        boxes.append(clamp_bbox([(x - pad_x) / w, (y - pad_y) / h, (x + bw_c + pad_x) / w, (y + bh_c + pad_y) / h]))

    return sort_reading_order(boxes, rtl=rtl)
