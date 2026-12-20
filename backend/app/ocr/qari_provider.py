"""Hybrid Qari-OCR + Surya Detection engine for maximum Arabic & Tashkeel accuracy + accurate PDF bboxes."""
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
from ..config import get_settings
from .base import OCRLine, OCRResult, build_ocr_result, clamp_bbox, split_line_to_words
from .surya_provider import detect_lines_surya, unload_surya

log = logging.getLogger(__name__)
settings = get_settings()

_lock = threading.Lock()
_model = None
_processor = None

_LINE_PROMPT = (
    "اقرأ النص الموجود في هذا السطر بدقة تامة كما هو (بالعربية أو الإنجليزية) مع الحفاظ على التشكيل إن وجد. "
    "أعد النص المستخرج فقط بدون أي شرح أو علامات إضافية."
)
_PAGE_PROMPT = (
    "Below is the image of one page of a document. Just return the plain text representation "
    "of this document as if you were reading it naturally. Do not hallucinate."
)


def _ensure_qari():
    global _model, _processor
    if _model is not None and _processor is not None:
        return _model, _processor
    with _lock:
        if _model is not None and _processor is not None:
            return _model, _processor
        import torch
        from transformers import AutoProcessor, Qwen2VLForConditionalGeneration

        if settings.low_vram:
            unload_surya(include_detection=True)

        model_id = settings.qari_model_id
        log.info("Loading Qari OCR model: %s ...", model_id)
        use_cuda = (settings.device == "cuda") or (settings.device == "auto" and torch.cuda.is_available())
        dtype = torch.bfloat16 if (use_cuda and torch.cuda.is_bf16_supported()) else (torch.float16 if use_cuda else torch.float32)

        kwargs: dict = {"torch_dtype": dtype}
        if use_cuda:
            kwargs["device_map"] = "auto"

        _model = Qwen2VLForConditionalGeneration.from_pretrained(model_id, **kwargs)
        _model.eval()
        _processor = AutoProcessor.from_pretrained(model_id, min_pixels=256 * 28 * 28, max_pixels=768 * 28 * 28)
        log.info("Qari OCR loaded on %s.", _model.device)
        return _model, _processor


def unload_qari() -> None:
    global _model, _processor
    with _lock:
        _model = None
        _processor = None
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        pass


def _infer_crops(crops: list[Image.Image], prompt: str, max_new_tokens: int) -> list[str]:
    import torch

    model, processor = _ensure_qari()
    texts: list[str] = []
    batch_sz = max(1, settings.qari_line_batch)

    for i in range(0, len(crops), batch_sz):
        chunk = [im.convert("RGB") for im in crops[i : i + batch_sz]]
        prompts = []
        for _ in chunk:
            messages = [
                {
                    "role": "user",
                    "content": [
                        {"type": "image"},
                        {"type": "text", "text": prompt},
                    ],
                }
            ]
            prompts.append(processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True))

        inputs = processor(text=prompts, images=chunk, padding=True, return_tensors="pt")
        inputs = {k: v.to(model.device) if hasattr(v, "to") else v for k, v in inputs.items()}

        with torch.inference_mode():
            gen_ids = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)

        in_len = inputs["input_ids"].shape[1]
        trimmed = gen_ids[:, in_len:]
        decoded = processor.batch_decode(trimmed, skip_special_tokens=True, clean_up_tokenization_spaces=False)
        texts.extend(clean_ocr_text(d) for d in decoded)
    return texts


def recognize_pages_qari_hybrid(images: list[Image.Image], languages: list[str] | None = None) -> list[OCRResult]:
    """Stage 1: Surya (or OpenCV) detects line boxes. Stage 2: Qari reads each line accurately."""
    rtl_pref = "ar" in (languages or ["ar", "en"])
    # Stage 1: detect all line boxes for the batch first (so we only swap VRAM once on 8 GB GPUs!)
    page_boxes = detect_lines_surya(images, rtl=rtl_pref)
    if settings.low_vram:
        unload_surya(include_detection=True)

    results: list[OCRResult] = []
    for img, boxes in zip(images, page_boxes):
        rgb = img.convert("RGB")
        w, h = rgb.size
        if not boxes:
            # Fallback to whole-page Qari transcription
            page_text = _infer_crops([rgb], _PAGE_PROMPT, max_new_tokens=1400)[0]
            raw_lines = [ln for ln in page_text.splitlines() if ln.strip()]
            n = max(1, len(raw_lines))
            ocr_lines = []
            for idx, ln in enumerate(raw_lines):
                y0 = idx / n
                y1 = (idx + 1) / n
                bbox = clamp_bbox([0.05, y0, 0.95, y1])
                ocr_lines.append(
                    OCRLine(text=ln, bbox=bbox, confidence=0.95, rtl=is_rtl_text(ln), words=split_line_to_words(ln, bbox, 0.95))
                )
            results.append(build_ocr_result(ocr_lines, engine="qari_hybrid"))
            continue

        crops: list[Image.Image] = []
        valid_boxes: list[list[float]] = []
        for b in boxes:
            x0 = max(0, int(b[0] * w) - 6)
            y0 = max(0, int(b[1] * h) - 6)
            x1 = min(w, int(b[2] * w) + 6)
            y1 = min(h, int(b[3] * h) + 6)
            if x1 - x0 < 8 or y1 - y0 < 8:
                continue
            crop = rgb.crop((x0, y0, x1, y1))
            # Ensure minimum height >= 42 px so Qwen2-VL patchifier reads Arabic dots/tashkeel crisply
            if crop.height < 42:
                scale = 42.0 / crop.height
                crop = crop.resize((max(28, int(crop.width * scale)), 42), Image.Resampling.BICUBIC)
            crops.append(crop)
            valid_boxes.append(b)

        transcriptions = _infer_crops(crops, _LINE_PROMPT, max_new_tokens=settings.qari_max_new_tokens)
        ocr_lines = []
        for text, bbox in zip(transcriptions, valid_boxes):
            # Keep single-line clean output
            line_text = clean_ocr_text(" ".join(text.splitlines()))
            if not line_text:
                continue
            words = split_line_to_words(line_text, bbox, confidence=0.96)
            ocr_lines.append(OCRLine(text=line_text, bbox=bbox, confidence=0.96, rtl=is_rtl_text(line_text), words=words))
        results.append(build_ocr_result(ocr_lines, engine="qari_hybrid"))

    return results
