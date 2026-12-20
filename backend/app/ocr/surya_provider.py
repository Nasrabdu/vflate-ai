"""Local GPU Surya OCR provider (Detection + Recognition) with VRAM management for 8GB GPUs."""
from __future__ import annotations

import gc
import logging
import os
import threading

os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("USE_TORCH", "1")
os.environ.setdefault("TRANSFORMERS_NO_TF", "1")

from PIL import Image

from ..arabic import clean_ocr_text, is_rtl_text
from .base import OCRLine, OCRResult, build_ocr_result, clamp_bbox, detect_lines_opencv, sort_reading_order, split_line_to_words

log = logging.getLogger(__name__)

_lock = threading.Lock()
_det_predictor = None
_foundation = None
_rec_predictor = None
_api_mode: str | None = None  # "foundation" | "manager" | "legacy"


def _ensure_detection():
    global _det_predictor
    if _det_predictor is not None:
        return _det_predictor
    with _lock:
        if _det_predictor is not None:
            return _det_predictor
        from surya.detection import DetectionPredictor

        log.info("Loading Surya DetectionPredictor...")
        _det_predictor = DetectionPredictor()
        return _det_predictor


def _ensure_recognition():
    global _foundation, _rec_predictor, _api_mode
    if _rec_predictor is not None:
        return _rec_predictor
    with _lock:
        if _rec_predictor is not None:
            return _rec_predictor
        # Support Surya 0.15-0.17 (FoundationPredictor), Surya 0.24+ (SuryaInferenceManager), and Surya <=0.14
        try:
            from surya.foundation import FoundationPredictor
            from surya.recognition import RecognitionPredictor

            log.info("Loading Surya FoundationPredictor + RecognitionPredictor (PyTorch CUDA)...")
            _foundation = FoundationPredictor()
            _rec_predictor = RecognitionPredictor(_foundation)
            _api_mode = "foundation"
            return _rec_predictor
        except ImportError:
            pass

        try:
            from surya import SuryaInferenceManager
            from surya.recognition import RecognitionPredictor

            log.info("Loading Surya SuryaInferenceManager + RecognitionPredictor...")
            _foundation = SuryaInferenceManager()
            _rec_predictor = RecognitionPredictor(_foundation)
            _api_mode = "manager"
            return _rec_predictor
        except ImportError:
            pass

        from surya.recognition import RecognitionPredictor

        log.info("Loading legacy Surya RecognitionPredictor...")
        _rec_predictor = RecognitionPredictor()
        _api_mode = "legacy"
        return _rec_predictor


def unload_surya(include_detection: bool = False) -> None:
    """Free GPU VRAM before loading another large model (like Qari OCR) on 8 GB GPUs."""
    global _foundation, _rec_predictor, _det_predictor
    with _lock:
        _rec_predictor = None
        _foundation = None
        if include_detection:
            _det_predictor = None
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        pass


def detect_lines_surya(images: list[Image.Image], rtl: bool = True) -> list[list[list[float]]]:
    """Return normalized [x0, y0, x1, y1] line boxes per image using Surya (falls back to OpenCV)."""
    try:
        det = _ensure_detection()
        preds = det(images)
    except Exception as e:  # noqa: BLE001
        log.warning("Surya DetectionPredictor unavailable (%s); falling back to OpenCV line detection.", e)
        return [detect_lines_opencv(img, rtl=rtl) for img in images]

    out: list[list[list[float]]] = []
    for img, pred in zip(images, preds):
        w, h = max(1, img.width), max(1, img.height)
        boxes: list[list[float]] = []
        raw_boxes = getattr(pred, "bboxes", None) or []
        for b in raw_boxes:
            coords = getattr(b, "bbox", None)
            if not coords or len(coords) != 4:
                continue
            boxes.append(clamp_bbox([coords[0] / w, coords[1] / h, coords[2] / w, coords[3] / h]))
        out.append(sort_reading_order(boxes, rtl=rtl))
    return out


def recognize_pages_surya(images: list[Image.Image], languages: list[str] | None = None) -> list[OCRResult]:
    """Run Surya Detection + Recognition on a batch of PIL images."""
    rec = _ensure_recognition()
    det = _ensure_detection()
    rgb_images = [im.convert("RGB") for im in images]

    # Call signature varies slightly across Surya versions; cap batch size for 8GB GPUs (RTX 4060)
    try:
        if _api_mode == "foundation":
            preds = rec(
                rgb_images,
                det_predictor=det,
                detection_batch_size=4,
                recognition_batch_size=48,
                sort_lines=True,
                math_mode=False,
            )
        elif _api_mode == "manager":
            preds = rec(rgb_images)
        else:
            langs = [languages or ["ar", "en"] for _ in rgb_images]
            preds = rec(rgb_images, langs, det)
    except TypeError:
        preds = rec(rgb_images, det_predictor=det)

    results: list[OCRResult] = []
    for img, pred in zip(rgb_images, preds):
        w, h = max(1, img.width), max(1, img.height)
        ocr_lines: list[OCRLine] = []
        text_lines = getattr(pred, "text_lines", None) or []
        for tl in text_lines:
            text = clean_ocr_text(getattr(tl, "text", "") or "")
            if not text:
                continue
            raw_bbox = getattr(tl, "bbox", None)
            if raw_bbox and len(raw_bbox) == 4:
                bbox = clamp_bbox([raw_bbox[0] / w, raw_bbox[1] / h, raw_bbox[2] / w, raw_bbox[3] / h])
            else:
                bbox = [0.0, 0.0, 1.0, 1.0]
            conf = float(getattr(tl, "confidence", None) or 0.92)
            words = split_line_to_words(text, bbox, confidence=conf)
            ocr_lines.append(OCRLine(text=text, bbox=bbox, confidence=conf, rtl=is_rtl_text(text), words=words))
        results.append(build_ocr_result(ocr_lines, engine="surya"))
    return results
