"""Neural curve-correction / document unwarping using UVDoc (vFlat's signature book-flattening step)."""
from __future__ import annotations

import logging
import threading

import cv2
import numpy as np
from PIL import Image

log = logging.getLogger(__name__)

_lock = threading.Lock()
_unwarp = None
_unwarp_failed = False


def _get_uvdoc():
    global _unwarp, _unwarp_failed
    if _unwarp_failed:
        return None
    if _unwarp is not None:
        return _unwarp
    with _lock:
        if _unwarp is not None:
            return _unwarp
        try:
            from docuwarp.unwarp import Unwarp

            log.info("Loading UVDoc (docuwarp) ONNX model...")
            _unwarp = Unwarp()
            log.info("UVDoc loaded successfully.")
        except Exception as e:  # noqa: BLE001
            log.warning("UVDoc unavailable (%s); falling back to geometric pass-through.", e)
            _unwarp_failed = True
            return None
        return _unwarp


def dewarp_page(bgr: np.ndarray) -> tuple[np.ndarray, bool]:
    """Flatten curved book pages using UVDoc.

    Returns (result_bgr, applied_bool).
    """
    model = _get_uvdoc()
    if model is None:
        return bgr, False
    try:
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        pil_in = Image.fromarray(rgb)
        pil_out = model.inference(pil_in)
        out_rgb = np.array(pil_out)
        if out_rgb.ndim == 2:
            out_bgr = cv2.cvtColor(out_rgb, cv2.COLOR_GRAY2BGR)
        else:
            out_bgr = cv2.cvtColor(out_rgb, cv2.COLOR_RGB2BGR)
        # Preserve original resolution if UVDoc resized significantly
        oh, ow = bgr.shape[:2]
        if abs(out_bgr.shape[0] - oh) > 8 or abs(out_bgr.shape[1] - ow) > 8:
            out_bgr = cv2.resize(out_bgr, (ow, oh), interpolation=cv2.INTER_CUBIC)
        return out_bgr, True
    except Exception as e:  # noqa: BLE001
        log.warning("UVDoc inference failed on page: %s", e)
        return bgr, False
