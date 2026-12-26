"""Cloud OCR providers: Google Cloud Vision, Azure AI Document Intelligence, and Gemini Hybrid."""
from __future__ import annotations

import base64
import io
import json
import logging
import re
import time

import cv2
import httpx
import numpy as np
from PIL import Image

from ..arabic import clean_ocr_text, is_rtl_text
from ..config import get_settings
from ..secrets import (
    get_azure_docintel_credentials,
    get_gemini_api_key,
    get_gemini_model,
    get_google_vision_api_key,
    get_mistral_api_key,
    get_mistral_ocr_model,
    get_openrouter_api_key,
    get_openrouter_model,
)
from .base import OCRLine, OCRResult, OCRWord, build_ocr_result, clamp_bbox, split_line_to_words

log = logging.getLogger(__name__)
settings = get_settings()


def _pil_to_jpeg_bytes(img: Image.Image, max_dim: int = 2600, quality: int = 90) -> tuple[bytes, int, int]:
    work = img.convert("RGB")
    if max(work.size) > max_dim:
        scale = max_dim / max(work.size)
        work = work.resize((int(work.width * scale), int(work.height * scale)), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    work.save(buf, format="JPEG", quality=quality)
    return buf.getvalue(), work.width, work.height


def _poly_to_norm_bbox(vertices: list[dict], w: int, h: int) -> list[float]:
    xs = [float(v.get("x", 0)) / max(1, w) for v in vertices]
    ys = [float(v.get("y", 0)) / max(1, h) for v in vertices]
    return clamp_bbox([min(xs), min(ys), max(xs), max(ys)])


# ---------------------------------------------------------------------------
# 1. Google Cloud Vision (DOCUMENT_TEXT_DETECTION)
# ---------------------------------------------------------------------------
def recognize_google_vision(img: Image.Image, languages: list[str] | None = None) -> OCRResult:
    api_key = get_google_vision_api_key()
    if not api_key:
        raise RuntimeError("لم يتم ضبط مفتاح Google Cloud Vision — أضفه من إعدادات مفاتيح API في الواجهة.")

    jpg_bytes, w, h = _pil_to_jpeg_bytes(img)
    payload = {
        "requests": [
            {
                "image": {"content": base64.b64encode(jpg_bytes).decode("ascii")},
                "features": [{"type": "DOCUMENT_TEXT_DETECTION"}],
                "imageContext": {"languageHints": languages or ["ar", "en"]},
            }
        ]
    }
    url = "https://vision.googleapis.com/v1/images:annotate"
    with httpx.Client(timeout=60.0) as client:
        resp = client.post(url, headers={"X-Goog-Api-Key": api_key}, json=payload)
        resp.raise_for_status()
        data = resp.json()

    r0 = (data.get("responses") or [{}])[0]
    if "error" in r0:
        raise RuntimeError(f"Google Vision error: {r0['error'].get('message')}")

    fta = r0.get("fullTextAnnotation") or {}
    ocr_lines: list[OCRLine] = []

    for page in fta.get("pages", []):
        pw = int(page.get("width") or w)
        ph = int(page.get("height") or h)
        for block in page.get("blocks", []):
            for para in block.get("paragraphs", []):
                # Reconstruct lines inside paragraph using detectedBreak (EOL_SURE_SPACE / LINE_BREAK)
                cur_words: list[OCRWord] = []
                for word in para.get("words", []):
                    syms = word.get("symbols", [])
                    w_text = clean_ocr_text("".join(s.get("text", "") for s in syms))
                    verts = (word.get("boundingBox") or {}).get("vertices", [])
                    w_conf = float(word.get("confidence", 0.95))
                    if w_text and verts:
                        cur_words.append(OCRWord(text=w_text, bbox=_poly_to_norm_bbox(verts, pw, ph), confidence=w_conf))
                    brk = ((syms[-1].get("property") or {}).get("detectedBreak") or {}).get("type", "") if syms else ""
                    if brk in ("EOL_SURE_SPACE", "LINE_BREAK", "HYPHEN") and cur_words:
                        ocr_lines.append(_words_to_line(cur_words))
                        cur_words = []
                if cur_words:
                    ocr_lines.append(_words_to_line(cur_words))

    return build_ocr_result(ocr_lines, engine="google_vision")


def _words_to_line(words: list[OCRWord]) -> OCRLine:
    x0 = min(w.bbox[0] for w in words)
    y0 = min(w.bbox[1] for w in words)
    x1 = max(w.bbox[2] for w in words)
    y1 = max(w.bbox[3] for w in words)
    text = clean_ocr_text(" ".join(w.text for w in words))
    conf = sum(w.confidence for w in words) / max(1, len(words))
    return OCRLine(text=text, bbox=clamp_bbox([x0, y0, x1, y1]), confidence=conf, rtl=is_rtl_text(text), words=words)


# ---------------------------------------------------------------------------
# 2. Azure AI Document Intelligence (prebuilt-read)
# ---------------------------------------------------------------------------
def recognize_azure_read(img: Image.Image, languages: list[str] | None = None) -> OCRResult:
    endpoint, key = get_azure_docintel_credentials()
    if not endpoint or not key:
        raise RuntimeError("لم يتم ضبط مفاتيح Azure Document Intelligence — أضفها من إعدادات مفاتيح API في الواجهة.")

    jpg_bytes, w, h = _pil_to_jpeg_bytes(img)
    headers = {"Ocp-Apim-Subscription-Key": key, "Content-Type": "image/jpeg"}
    url = f"{endpoint}/documentintelligence/documentModels/prebuilt-read:analyze?api-version=2024-11-30"

    with httpx.Client(timeout=60.0) as client:
        resp = client.post(url, headers=headers, content=jpg_bytes)
        if resp.status_code == 404:
            # Fallback to v3.1 Form Recognizer route
            url_v3 = f"{endpoint}/formrecognizer/documentModels/prebuilt-read:analyze?api-version=2023-07-31"
            resp = client.post(url_v3, headers=headers, content=jpg_bytes)
        resp.raise_for_status()
        op_url = resp.headers.get("operation-location") or resp.headers.get("Operation-Location")
        if not op_url:
            raise RuntimeError("Azure did not return Operation-Location header")

        poll_headers = {"Ocp-Apim-Subscription-Key": key}
        result_json = None
        for _ in range(45):
            time.sleep(0.8)
            r = client.get(op_url, headers=poll_headers)
            r.raise_for_status()
            body = r.json()
            st = body.get("status", "")
            if st == "succeeded":
                result_json = body.get("analyzeResult") or {}
                break
            if st == "failed":
                raise RuntimeError(f"Azure OCR failed: {body}")
        if result_json is None:
            raise RuntimeError("Azure OCR polling timed out")

    ocr_lines: list[OCRLine] = []
    for page in result_json.get("pages", []):
        pw = float(page.get("width") or w)
        ph = float(page.get("height") or h)
        # Index words by span offset so each line gets exact word boxes
        page_words = []
        for wd in page.get("words", []):
            poly = wd.get("polygon") or []
            if len(poly) >= 8:
                xs = poly[0::2]
                ys = poly[1::2]
                bbox = clamp_bbox([min(xs) / pw, min(ys) / ph, max(xs) / pw, max(ys) / ph])
                span = wd.get("span") or {}
                page_words.append(
                    (
                        int(span.get("offset", 0)),
                        int(span.get("length", 0)),
                        OCRWord(text=clean_ocr_text(wd.get("content", "")), bbox=bbox, confidence=float(wd.get("confidence", 0.95))),
                    )
                )

        for ln in page.get("lines", []):
            poly = ln.get("polygon") or []
            text = clean_ocr_text(ln.get("content", ""))
            if not text or len(poly) < 8:
                continue
            xs = poly[0::2]
            ys = poly[1::2]
            bbox = clamp_bbox([min(xs) / pw, min(ys) / ph, max(xs) / pw, max(ys) / ph])
            spans = ln.get("spans") or []
            matched_words: list[OCRWord] = []
            for sp in spans:
                s0 = int(sp.get("offset", 0))
                s1 = s0 + int(sp.get("length", 0))
                for wo, wl, ow in page_words:
                    if wo >= s0 and (wo + wl) <= s1 and ow.text:
                        matched_words.append(ow)
            if not matched_words:
                matched_words = split_line_to_words(text, bbox, confidence=0.95)
            conf = sum(mw.confidence for mw in matched_words) / max(1, len(matched_words))
            ocr_lines.append(OCRLine(text=text, bbox=bbox, confidence=conf, rtl=is_rtl_text(text), words=matched_words))

    return build_ocr_result(ocr_lines, engine="azure_read")


# ---------------------------------------------------------------------------
# 3. Gemini Cloud OCR (Smart Margin Trim + Grayscale + Compact JSON + Batching)
# ---------------------------------------------------------------------------
def _prepare_gemini_image(
    img: Image.Image,
    token_saver: bool = True,
) -> tuple[bytes, tuple[float, float, float, float], bool]:
    """Prepare a page image for Gemini OCR.

    Returns (jpeg_bytes, crop_norm, is_blank) where crop_norm = (nx0, ny0, nx1, ny1)
    maps cropped-image normalized coordinates back onto the original full page.
    """
    orig_w, orig_h = img.size
    if orig_w <= 0 or orig_h <= 0:
        return b"", (0.0, 0.0, 1.0, 1.0), True

    if not token_saver:
        jpg, _, _ = _pil_to_jpeg_bytes(img, max_dim=2200, quality=88)
        return jpg, (0.0, 0.0, 1.0, 1.0), False

    # Fast grayscale conversion + blank-page & tight-content-box detection
    gray = np.array(img.convert("L"))
    # Estimate paper brightness from 85th percentile (handles slightly creamy scans too)
    bg_val = float(np.percentile(gray, 85))
    ink_thresh = max(110.0, bg_val - 35.0)
    ink = (gray < ink_thresh).astype(np.uint8) * 255
    # Ignore tiny 1-2px dust speckles so margins stay tightly cropped
    ink_clean = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))

    ink_ratio = float(np.count_nonzero(ink_clean)) / max(1, gray.size)
    if ink_ratio < 0.0003:
        return b"", (0.0, 0.0, 1.0, 1.0), True

    pts = cv2.findNonZero(ink_clean)
    if pts is not None:
        x, y, cw, ch = cv2.boundingRect(pts)
        # Safety padding (2.5% of shorter side, min 18px) so Arabic diacritics/dots never touch edges
        pad = max(18, int(min(orig_w, orig_h) * 0.025))
        x0 = max(0, x - pad)
        y0 = max(0, y - pad)
        x1 = min(orig_w, x + cw + pad)
        y1 = min(orig_h, y + ch + pad)
        # Only crop if it actually saves >= 8% of area
        if (x1 - x0) * (y1 - y0) < orig_w * orig_h * 0.92 and (x1 - x0) >= 40 and (y1 - y0) >= 24:
            cropped_gray = gray[y0:y1, x0:x1]
            crop_norm = (x0 / orig_w, y0 / orig_h, x1 / orig_w, y1 / orig_h)
        else:
            cropped_gray = gray
            crop_norm = (0.0, 0.0, 1.0, 1.0)
    else:
        cropped_gray = gray
        crop_norm = (0.0, 0.0, 1.0, 1.0)

    work = Image.fromarray(cropped_gray, mode="L")
    max_dim = max(768, int(settings.gemini_smart_max_dim))
    if max(work.size) > max_dim:
        scale = max_dim / max(work.size)
        work = work.resize((max(1, int(work.width * scale)), max(1, int(work.height * scale))), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    work.save(buf, format="JPEG", quality=80, optimize=True)
    return buf.getvalue(), crop_norm, False


def _remap_crop_bbox(ymin: float, xmin: float, ymax: float, xmax: float, crop_norm: tuple[float, float, float, float]) -> list[float]:
    nx0, ny0, nx1, ny1 = crop_norm
    cw = max(1e-5, nx1 - nx0)
    ch = max(1e-5, ny1 - ny0)
    return clamp_bbox([
        nx0 + (xmin / 1000.0) * cw,
        ny0 + (ymin / 1000.0) * ch,
        nx0 + (xmax / 1000.0) * cw,
        ny0 + (ymax / 1000.0) * ch,
    ])


def _parse_compact_page_lines(
    raw_lines: list,
    crop_norm: tuple[float, float, float, float],
    text_only: bool,
) -> list[OCRLine]:
    ocr_lines: list[OCRLine] = []
    if not isinstance(raw_lines, list):
        return ocr_lines

    nx0, ny0, nx1, ny1 = crop_norm
    cw = max(1e-5, nx1 - nx0)
    ch = max(1e-5, ny1 - ny0)

    valid = []
    for item in raw_lines:
        if isinstance(item, str):
            txt = clean_ocr_text(item)
            if txt:
                valid.append((txt, None))
        elif isinstance(item, list) and len(item) >= 1:
            txt = clean_ocr_text(str(item[0]))
            if not txt:
                continue
            coords = item[1:5] if (not text_only and len(item) >= 5) else None
            valid.append((txt, coords))
        elif isinstance(item, dict):
            txt = clean_ocr_text(str(item.get("text") or item.get("t") or ""))
            if not txt:
                continue
            b2d = item.get("box_2d") or item.get("b")
            coords = b2d if (not text_only and isinstance(b2d, list) and len(b2d) == 4) else None
            valid.append((txt, coords))

    n = max(1, len(valid))
    for idx, (txt, coords) in enumerate(valid):
        bbox: list[float] | None = None
        if coords is not None:
            try:
                ymin, xmin, ymax, xmax = [float(v) for v in coords]
                bbox = _remap_crop_bbox(ymin, xmin, ymax, xmax, crop_norm)
            except (TypeError, ValueError):
                bbox = None
        if bbox is None:
            # Distribute cleanly inside the cropped content region when in text_only mode
            bbox = clamp_bbox([
                nx0 + 0.01 * cw,
                ny0 + (idx / n) * ch,
                nx1 - 0.01 * cw,
                ny0 + ((idx + 1) / n) * ch,
            ])
        ocr_lines.append(
            OCRLine(text=txt, bbox=bbox, confidence=0.97, rtl=is_rtl_text(txt), words=split_line_to_words(txt, bbox, 0.97))
        )
    return ocr_lines


def _split_usage(meta: dict, model: str, weights: list[int]) -> list[dict]:
    """Split Gemini usageMetadata across N pages so sum(per_page) == exact totalTokenCount."""
    n = max(1, len(weights))
    actual_model = str(meta.get("_model") or model)
    prompt_t = int(meta.get("promptTokenCount") or 0)
    output_t = int(meta.get("candidatesTokenCount") or 0)
    thoughts_t = int(meta.get("thoughtsTokenCount") or 0)
    total_t = int(meta.get("totalTokenCount") or (prompt_t + output_t + thoughts_t))

    w_sum = sum(max(1, w) for w in weights)
    out_list: list[dict] = []
    acc_p = acc_o = acc_th = acc_tot = 0
    for i, w in enumerate(weights):
        if i == n - 1:
            p_i = max(0, prompt_t - acc_p)
            o_i = max(0, output_t - acc_o)
            th_i = max(0, thoughts_t - acc_th)
            tot_i = max(0, total_t - acc_tot)
        else:
            frac = max(1, w) / w_sum
            p_i = prompt_t // n
            o_i = int(round(output_t * frac))
            th_i = int(round(thoughts_t * frac))
            tot_i = p_i + o_i + th_i
            acc_p += p_i
            acc_o += o_i
            acc_th += th_i
            acc_tot += tot_i
        out_list.append({
            "model": actual_model,
            "prompt_tokens": p_i,
            "output_tokens": o_i,
            "thoughts_tokens": th_i,
            "total_tokens": tot_i,
            "batch_size": n,
        })
    return out_list


def is_vertex_express_key(api_key: str) -> bool:
    """Google Auth keys starting with 'AQ.' can work on AI Studio OR Vertex AI Express depending on enabled APIs."""
    return (api_key or "").strip().startswith("AQ.")


def gemini_model_candidates(model: str) -> list[str]:
    """Return ordered model IDs with sensible fallbacks if a model ID returns 404."""
    mdl = (model or "gemini-3.5-flash-lite").strip()
    out: list[str] = [mdl]
    fallback_map = {
        "gemini-3.5-flash-lite": ["gemini-3.1-flash-lite", "gemini-2.5-flash"],
        "gemini-3.5-flash": ["gemini-3.5-flash-lite", "gemini-2.5-flash"],
        "gemini-3.1-flash-lite": ["gemini-3.5-flash-lite", "gemini-2.5-flash"],
        "gemini-2.5-flash": ["gemini-3.5-flash-lite"],
        "gemini-2.5-pro": ["gemini-3.5-flash", "gemini-3.5-flash-lite"],
    }
    for cand in fallback_map.get(mdl, []):
        if cand not in out:
            out.append(cand)
    return out


def gemini_endpoint_urls(api_key: str, model: str, method: str) -> list[tuple[str, str]]:
    """Build ordered (backend_name, url) list trying AI Studio first, then Vertex AI Express."""
    return [
        ("aistudio_v1beta", f"https://generativelanguage.googleapis.com/v1beta/models/{model}:{method}"),
        ("vertex_v1beta1", f"https://aiplatform.googleapis.com/v1beta1/publishers/google/models/{model}:{method}"),
        ("vertex_v1", f"https://aiplatform.googleapis.com/v1/publishers/google/models/{model}:{method}"),
    ]


def _call_gemini_multi(
    prepared: list[tuple[bytes, tuple[float, float, float, float], str]],
    token_saver: bool,
    text_only: bool,
) -> tuple[list[list[OCRLine]], dict]:
    api_key = get_gemini_api_key()
    if not api_key:
        raise RuntimeError("لم يتم ضبط مفتاح Gemini API — يمكنك إضافته بأمان من خيار «مفاتيح API» في الواجهة.")

    n = len(prepared)
    if text_only:
        if n == 1:
            prompt = (
                "OCR this page in reading order (AR/EN). Keep tashkeel, numbers, punctuation. No hallucination. "
                'Return ONLY compact JSON: {"p":["line1","line2",...]}'
            )
        else:
            prompt = (
                f"OCR {n} pages in order (AR/EN). Keep tashkeel, numbers, punctuation. No hallucination. "
                f'Return ONLY compact JSON with exactly {n} inner string arrays (one per page): '
                '{"p":[["p1_l1","p1_l2"],["p2_l1","p2_l2"]]}'
            )
    else:
        if n == 1:
            prompt = (
                "OCR this page in reading order (AR/EN). Keep tashkeel, numbers, punctuation. No hallucination. "
                "Each line is [text,ymin,xmin,ymax,xmax] (box 0-1000). "
                'Return ONLY compact JSON: {"p":[["txt",y0,x0,y1,x1],...]}'
            )
        else:
            prompt = (
                f"OCR {n} pages in order (AR/EN). Keep tashkeel, numbers, punctuation. No hallucination. "
                "Each line is [text,ymin,xmin,ymax,xmax] (box 0-1000). "
                f'Return ONLY compact JSON with exactly {n} page arrays: '
                '{"p":[[["txt",y0,x0,y1,x1]],[["txt",y0,x0,y1,x1]]]}'
            )

    parts_payload: list[dict] = [{"text": prompt}]
    for idx, (jpg_bytes, _, _) in enumerate(prepared):
        if n > 1:
            parts_payload.append({"text": f"P{idx + 1}:"})
        parts_payload.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(jpg_bytes).decode("ascii")}})

    # Pick highest required mediaResolution across pages in the batch:
    # token_saver=True uses MEDIA_RESOLUTION_LOW (~280 tok) for sparse pages, MEDIA_RESOLUTION_MEDIUM (~560 tok) for dense books.
    # token_saver=False uses MEDIA_RESOLUTION_HIGH (~1,120 tok) for maximum precision on tiny/degraded scans.
    gen_cfg: dict = {"temperature": 0.0, "responseMimeType": "application/json"}
    if token_saver:
        res_levels = [item[2] for item in prepared]
        if "MEDIA_RESOLUTION_HIGH" in res_levels:
            gen_cfg["mediaResolution"] = "MEDIA_RESOLUTION_HIGH"
        elif "MEDIA_RESOLUTION_MEDIUM" in res_levels:
            gen_cfg["mediaResolution"] = "MEDIA_RESOLUTION_MEDIUM"
        else:
            gen_cfg["mediaResolution"] = "MEDIA_RESOLUTION_LOW"
    else:
        gen_cfg["mediaResolution"] = "MEDIA_RESOLUTION_HIGH"

    model = get_gemini_model()
    models_to_try = gemini_model_candidates(model)

    body = None
    used_model = model
    last_err = ""
    with httpx.Client(timeout=120.0) as client:
        for cand_model in models_to_try:
            for backend_name, url in gemini_endpoint_urls(api_key, cand_model, "generateContent"):
                active_cfg = dict(gen_cfg)
                if backend_name == "vertex_v1":
                    # Vertex v1 stable schema may reject preview-only mediaResolution field
                    active_cfg.pop("mediaResolution", None)
                payload = {"contents": [{"role": "user", "parts": parts_payload}], "generationConfig": active_cfg}

                move_next_endpoint = False
                for attempt in range(3):
                    try:
                        resp = client.post(
                            url,
                            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                            json=payload,
                        )
                    except httpx.TimeoutException as te:
                        last_err = f"timeout on {cand_model} ({backend_name}): {te}"
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    if resp.status_code in (429, 500, 502, 503, 504):
                        last_err = f"Gemini API error ({resp.status_code}) on {cand_model}: {resp.text[:240]}"
                        time.sleep(1.5 * (2**attempt))
                        continue
                    if resp.status_code == 400 and "mediaresolution" in resp.text.lower() and "mediaResolution" in active_cfg:
                        active_cfg.pop("mediaResolution", None)
                        payload = {"contents": [{"role": "user", "parts": parts_payload}], "generationConfig": active_cfg}
                        continue
                    if resp.status_code in (401, 403, 404):
                        last_err = f"Gemini API ({resp.status_code}) on {cand_model}/{backend_name}: {resp.text[:240]}"
                        move_next_endpoint = True
                        break
                    if resp.status_code >= 400:
                        raise RuntimeError(f"Gemini API error ({resp.status_code}): {resp.text[:300]}")
                    body = resp.json()
                    used_model = cand_model
                    break
                if body is not None:
                    break
                if not move_next_endpoint:
                    break
            if body is not None:
                break
    if body is None:
        raise RuntimeError(last_err or "Gemini API temporarily unavailable")

    candidates = body.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini returned no candidates: {body}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    raw_str = next(
        (p["text"] for p in reversed(parts) if not p.get("thought") and isinstance(p.get("text"), str)),
        parts[-1].get("text", "{}") if parts else "{}",
    ).strip()
    if raw_str.startswith("```"):
        raw_str = raw_str.strip("`").removeprefix("json").strip()

    parsed = json.loads(raw_str)
    pages_arr = parsed.get("p") if isinstance(parsed, dict) else parsed
    if not isinstance(pages_arr, list):
        raise ValueError("Unexpected compact JSON shape (missing 'p' array)")
    if n == 1:
        # Unwrap [["line1", "line2"]] or wrap flat ["line1", "line2"] / [["txt", y, x, y2, x2], ...]
        if (
            len(pages_arr) == 1
            and isinstance(pages_arr[0], list)
            and pages_arr[0]
            and (
                isinstance(pages_arr[0][0], list)
                or (text_only and all(isinstance(x, str) for x in pages_arr[0]))
            )
        ):
            pass  # already wrapped as [page_lines]
        else:
            pages_arr = [pages_arr]

    if len(pages_arr) != n:
        raise ValueError(f"Batch page count mismatch: expected {n}, got {len(pages_arr)}")

    lines_per_page = [
        _parse_compact_page_lines(pages_arr[i], prepared[i][1], text_only=text_only)
        for i in range(n)
    ]
    meta = dict(body.get("usageMetadata") or {})
    meta["_model"] = used_model
    return lines_per_page, meta


def recognize_gemini_batch(
    images: list[Image.Image],
    languages: list[str] | None = None,
    token_saver: bool = True,
    text_only: bool = False,
) -> list[OCRResult]:
    """Run Gemini OCR on 1..4 pages in a single request with smart margin trim, grayscale, and compact JSON."""
    if not images:
        return []

    model = get_gemini_model()
    final: list[OCRResult | None] = [None] * len(images)
    active_indices: list[int] = []
    active_prepared: list[tuple[bytes, tuple[float, float, float, float], str]] = []

    for i, im in enumerate(images):
        jpg_bytes, crop_norm, is_blank = _prepare_gemini_image(im, token_saver=token_saver)
        if is_blank:
            final[i] = build_ocr_result(
                [],
                engine="gemini_hybrid",
                usage={"model": model, "prompt_tokens": 0, "output_tokens": 0, "thoughts_tokens": 0, "total_tokens": 0, "skipped_blank": True},
            )
        else:
            # Estimate text density from cropped aspect & image area to pick LOW vs MEDIUM resolution safely
            crop_h_frac = crop_norm[3] - crop_norm[1]
            # Tall dense pages (> 58% vertical height filled with ink) get MEDIUM (~560 tok); shorter/sparse get LOW (~280 tok)
            med_res = "MEDIA_RESOLUTION_MEDIUM" if (crop_h_frac > 0.58 or im.height * crop_h_frac > 1500) else "MEDIA_RESOLUTION_LOW"
            active_indices.append(i)
            active_prepared.append((jpg_bytes, crop_norm, med_res))

    if not active_prepared:
        return [r for r in final if r is not None]

    try:
        lines_list, meta = _call_gemini_multi(active_prepared, token_saver=token_saver, text_only=text_only)
        weights = [sum(len(ln.text) for ln in lns) + 10 for lns in lines_list]
        usages = _split_usage(meta, model, weights)
        for orig_i, lns, u in zip(active_indices, lines_list, usages):
            final[orig_i] = build_ocr_result(lns, engine="gemini_hybrid", usage=u)
    except Exception as e:  # noqa: BLE001
        if len(active_prepared) == 1:
            raise
        # Transparent safety fallback: if a multi-page batch mismatches JSON/count, run each page individually
        log.warning("Gemini multi-page batch (%d) fallback to single-page (%s)", len(active_prepared), e)
        for orig_i, prep in zip(active_indices, active_prepared):
            lns_list, meta = _call_gemini_multi([prep], token_saver=token_saver, text_only=text_only)
            u = _split_usage(meta, model, [1])[0]
            final[orig_i] = build_ocr_result(lns_list[0], engine="gemini_hybrid", usage=u)

    return [r for r in final if r is not None]


def recognize_gemini_hybrid(
    img: Image.Image,
    languages: list[str] | None = None,
    token_saver: bool = True,
    text_only: bool = False,
) -> OCRResult:
    return recognize_gemini_batch([img], languages=languages, token_saver=token_saver, text_only=text_only)[0]


# ---------------------------------------------------------------------------
# 4. Mistral OCR (https://api.mistral.ai/v1/ocr — EU-native, no EU geo-block!)
# ---------------------------------------------------------------------------
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_MD_HEADING_RE = re.compile(r"^\s*#{1,6}\s+")


def _markdown_to_ocr_lines(
    markdown: str,
    crop_norm: tuple[float, float, float, float],
    confidence: float = 0.96,
) -> list[OCRLine]:
    cleaned_md = _MD_IMAGE_RE.sub("", markdown or "")
    raw_lines: list[str] = []
    for ln in cleaned_md.splitlines():
        s = _MD_HEADING_RE.sub("", ln).strip()
        if not s:
            continue
        # Skip pure markdown table divider lines like | --- | --- |
        if re.fullmatch(r"[\|\s:\-]+", s):
            continue
        if s.startswith("|") and s.endswith("|"):
            s = "  ".join(part.strip() for part in s.strip("|").split("|") if part.strip())
        txt = clean_ocr_text(s)
        if txt:
            raw_lines.append(txt)

    if not raw_lines:
        return []

    nx0, ny0, nx1, ny1 = crop_norm
    cw = max(1e-5, nx1 - nx0)
    ch = max(1e-5, ny1 - ny0)
    n = max(1, len(raw_lines))
    ocr_lines: list[OCRLine] = []
    for idx, txt in enumerate(raw_lines):
        bbox = clamp_bbox([
            nx0 + 0.01 * cw,
            ny0 + (idx / n) * ch,
            nx1 - 0.01 * cw,
            ny0 + ((idx + 1) / n) * ch,
        ])
        ocr_lines.append(
            OCRLine(
                text=txt,
                bbox=bbox,
                confidence=confidence,
                rtl=is_rtl_text(txt),
                words=split_line_to_words(txt, bbox, confidence),
            )
        )
    return ocr_lines


def recognize_mistral_ocr(
    img: Image.Image,
    languages: list[str] | None = None,
    token_saver: bool = True,
) -> OCRResult:
    api_key = get_mistral_api_key()
    if not api_key:
        raise RuntimeError("لم يتم ضبط مفتاح Mistral OCR — أضفه من خيار «مفاتيح API» في الواجهة.")

    jpg_bytes, crop_norm, is_blank = _prepare_gemini_image(img, token_saver=token_saver)
    model = get_mistral_ocr_model()
    if is_blank:
        return build_ocr_result([], engine="mistral_ocr", usage={"model": model, "total_tokens": 0, "skipped_blank": True})

    b64 = base64.b64encode(jpg_bytes).decode("ascii")
    payload = {
        "model": model,
        "document": {
            "type": "image_url",
            "image_url": f"data:image/jpeg;base64,{b64}",
        },
        "include_image_base64": False,
    }
    url = "https://api.mistral.ai/v1/ocr"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    data = None
    last_err = ""
    with httpx.Client(timeout=90.0) as client:
        for attempt in range(3):
            try:
                resp = client.post(url, headers=headers, json=payload)
            except httpx.TimeoutException as te:
                last_err = f"Mistral OCR timeout: {te}"
                time.sleep(1.5 * (attempt + 1))
                continue
            if resp.status_code in (429, 500, 502, 503, 504):
                last_err = f"Mistral OCR error ({resp.status_code}): {resp.text[:240]}"
                time.sleep(2.0 * (2**attempt))
                continue
            if resp.status_code == 402 or "billing_no_api_budget_configured" in resp.text:
                raise RuntimeError(
                    "مفتاح Mistral سليم لكن الخطة المجانية غير مفعّلة بعد — ادخل إلى console.mistral.ai ثم Billing وفعّل خطة Experiment (المجانية بدون بطاقة)."
                )
            if resp.status_code >= 400:
                raise RuntimeError(f"Mistral OCR error ({resp.status_code}): {resp.text[:300]}")
            data = resp.json()
            break
    if data is None:
        raise RuntimeError(last_err or "Mistral OCR temporarily unavailable")

    pages = data.get("pages") or []
    md_parts = [str(p.get("markdown") or "") for p in pages if isinstance(p, dict)]
    full_md = "\n".join(md_parts).strip()
    ocr_lines = _markdown_to_ocr_lines(full_md, crop_norm, confidence=0.96)
    used_model = str(data.get("model") or model)
    return build_ocr_result(
        ocr_lines,
        engine="mistral_ocr",
        usage={"model": used_model, "prompt_tokens": 0, "output_tokens": 0, "total_tokens": 0},
    )


# ---------------------------------------------------------------------------
# 5. OpenRouter Vision / OCR (https://openrouter.ai/api/v1/chat/completions)
# ---------------------------------------------------------------------------
OPENROUTER_FREE_VISION_POOL = [
    "particle-ai/particle-1:free",
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "nvidia/nemotron-3.5-super-vl:free",
]


def _openrouter_candidates(model: str) -> list[str]:
    mdl = (model or "particle-ai/particle-1:free").strip()
    # Map retired OpenRouter model IDs automatically
    if mdl == "google/gemini-2.5-flash":
        mdl = "google/gemini-3.5-flash-lite"
    if mdl == "openrouter/free" or mdl.endswith(":free"):
        out = [mdl] if mdl != "openrouter/free" else []
        for cand in OPENROUTER_FREE_VISION_POOL:
            if cand not in out:
                out.append(cand)
        return out
    fallbacks = {
        "google/gemini-3.5-flash-lite": ["google/gemini-3.1-flash-lite", "google/gemini-2.5-flash-lite"],
        "google/gemini-3.1-flash-lite": ["google/gemini-3.5-flash-lite", "google/gemini-2.5-flash-lite"],
    }
    out = [mdl]
    for cand in fallbacks.get(mdl, []):
        if cand not in out:
            out.append(cand)
    return out


def recognize_openrouter_vision(
    img: Image.Image,
    languages: list[str] | None = None,
    token_saver: bool = True,
    text_only: bool = False,
) -> OCRResult:
    api_key = get_openrouter_api_key()
    if not api_key:
        raise RuntimeError("لم يتم ضبط مفتاح OpenRouter — أضفه من خيار «مفاتيح API» في الواجهة.")

    jpg_bytes, crop_norm, is_blank = _prepare_gemini_image(img, token_saver=token_saver)
    model = get_openrouter_model()
    if is_blank:
        return build_ocr_result(
            [],
            engine="openrouter",
            usage={"model": model, "prompt_tokens": 0, "output_tokens": 0, "total_tokens": 0, "skipped_blank": True},
        )

    b64 = base64.b64encode(jpg_bytes).decode("ascii")
    if text_only:
        prompt = (
            "Extract all text from this scanned page in exact reading order (Arabic/English). "
            "Preserve diacritics (tashkeel), numbers, and punctuation accurately. Do not add commentary or markdown fences. "
            "Output ONLY the extracted text lines."
        )
    else:
        prompt = (
            "OCR this page in exact reading order (Arabic/English). Preserve tashkeel, numbers, punctuation. No hallucination. "
            "Each line is [text,ymin,xmin,ymax,xmax] on a 0-1000 box scale. "
            'Return ONLY valid JSON: {"p":[["line text",y0,x0,y1,x1],...]}'
        )

    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://vflate-ai.duckdns.org",
        "X-Title": "Vflate PDF Studio",
    }

    candidates = _openrouter_candidates(model)
    data = None
    last_err = ""
    with httpx.Client(timeout=90.0) as client:
        # Up to 2 full passes across candidate models (handles burst 429 on shared :free tier gracefully)
        for pass_idx in range(2):
            for cand_model in candidates:
                payload: dict = {
                    "model": cand_model,
                    "temperature": 0.0,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                            ],
                        }
                    ],
                }
                try:
                    resp = client.post(url, headers=headers, json=payload)
                except httpx.TimeoutException as te:
                    last_err = f"OpenRouter timeout ({cand_model}): {te}"
                    continue

                if resp.status_code == 200:
                    data = resp.json()
                    break
                if resp.status_code == 402:
                    raise RuntimeError(
                        "رصيد OpenRouter غير كافٍ لهذا النموذج المدفوع — اختر نموذجاً مجانياً (:free) من إعدادات مفاتيح API أو اشحن $1–$5 في OpenRouter (تكفي لآلاف الصفحات)."
                    )
                if resp.status_code in (404, 429, 500, 502, 503, 504):
                    last_err = f"OpenRouter ({resp.status_code} on {cand_model}): {resp.text[:220]}"
                    continue
                if resp.status_code >= 400:
                    raise RuntimeError(f"OpenRouter API error ({resp.status_code}): {resp.text[:300]}")
            if data is not None:
                break
            if pass_idx == 0:
                time.sleep(3.5)
    if data is None:
        if "429" in last_err:
            raise RuntimeError(
                "النماذج المجانية المشتركة في OpenRouter مشغولة مؤقتاً (حد 429) — جرّب معالجة عدد أقل من الصفحات أو اشحن $1 في OpenRouter لاستخدام Qwen 4 / Gemini 3.5 بلا حدود."
            )
        raise RuntimeError(last_err or "OpenRouter API temporarily unavailable")

    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"OpenRouter returned no choices: {str(data)[:240]}")
    content = (choices[0].get("message") or {}).get("content") or ""
    if isinstance(content, list):
        content = "\n".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    raw_str = str(content).strip()
    if raw_str.startswith("```"):
        raw_str = raw_str.strip("`").removeprefix("json").removeprefix("markdown").strip()

    ocr_lines: list[OCRLine] = []
    if not text_only:
        try:
            parsed = json.loads(raw_str)
            pages_arr = parsed.get("p") if isinstance(parsed, dict) else parsed
            if isinstance(pages_arr, list):
                if len(pages_arr) == 1 and isinstance(pages_arr[0], list) and pages_arr[0] and isinstance(pages_arr[0][0], list):
                    pages_arr = pages_arr[0]
                ocr_lines = _parse_compact_page_lines(pages_arr, crop_norm, text_only=False)
        except Exception:  # noqa: BLE001
            ocr_lines = []

    if not ocr_lines and raw_str:
        ocr_lines = _markdown_to_ocr_lines(raw_str, crop_norm, confidence=0.95)

    u = data.get("usage") or {}
    p_tok = int(u.get("prompt_tokens") or 0)
    o_tok = int(u.get("completion_tokens") or 0)
    t_tok = int(u.get("total_tokens") or (p_tok + o_tok))
    used_model = str(data.get("model") or model)
    return build_ocr_result(
        ocr_lines,
        engine="openrouter",
        usage={
            "model": used_model,
            "prompt_tokens": p_tok,
            "output_tokens": o_tok,
            "thoughts_tokens": 0,
            "total_tokens": t_tok,
        },
    )
