"""Two-page book spread detection and RTL-aware splitting (Arabic: right page first)."""
from __future__ import annotations

import cv2
import numpy as np


def detect_spread_split(
    bgr: np.ndarray,
    mode: str = "auto",
    rtl_order: bool = True,
) -> list[tuple[str | None, list[float]]]:
    """Decide whether an image is a 2-page spread and return normalized crop boxes.

    Returns a list of (split_side, [x0, y0, x1, y1]) in normalized [0..1] coordinates.
    - Single page: [(None, [0.0, 0.0, 1.0, 1.0])]
    - Two-page spread (RTL): [("right", [sx, 0, 1, 1]), ("left", [0, 0, sx, 1])]
    - Two-page spread (LTR): [("left", [0, 0, sx, 1]), ("right", [sx, 0, 1, 1])]
    """
    if mode == "off":
        return [(None, [0.0, 0.0, 1.0, 1.0])]

    h, w = bgr.shape[:2]
    aspect = w / max(1, h)
    if mode == "auto" and aspect < 1.18:
        return [(None, [0.0, 0.0, 1.0, 1.0])]

    # Downscale for fast gutter analysis
    scale = min(1.0, 800.0 / max(w, h))
    small = cv2.resize(bgr, (max(10, int(w * scale)), max(10, int(h * scale))), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    sh, sw = gray.shape

    # Ignore top/bottom 8% margins (headers, page numbers, table background)
    roi = gray[int(sh * 0.08) : int(sh * 0.92), :]
    # Horizontal text energy: strong Sobel-Y / Sobel-X gradient indicates text strokes crossing that column
    gx = np.abs(cv2.Sobel(roi, cv2.CV_32F, 1, 0, ksize=3))
    gy = np.abs(cv2.Sobel(roi, cv2.CV_32F, 0, 1, ksize=3))
    grad = gx + gy

    # Search center band [42%..58%]
    c0 = int(sw * 0.42)
    c1 = int(sw * 0.58)
    col_grad = grad[:, c0:c1].mean(axis=0)
    col_std = roi[:, c0:c1].std(axis=0)

    # Smooth profile to find valley (gutter has low text variance & low gradient)
    k = max(3, int(sw * 0.015) | 1)
    kernel = np.ones(k, dtype=np.float32) / k
    energy = np.convolve(col_grad + 0.5 * col_std, kernel, mode="same")

    # Gentle quadratic preference for the exact center (0.50)
    xs = np.linspace(-1.0, 1.0, len(energy))
    score = energy * (1.0 + 0.15 * (xs**2))
    best_rel = int(np.argmin(score))
    best_x = (c0 + best_rel) / sw

    if mode == "auto":
        # Verify the gutter is significantly calmer than the text body on left and right halves
        body_grad = float(np.median(grad[:, int(sw * 0.12) : int(sw * 0.88)].mean(axis=0)))
        gutter_grad = float(col_grad[best_rel])
        # Also accept very wide spreads (aspect > 1.32) even with modest gutter shadow
        if aspect < 1.32 and body_grad > 1.0 and gutter_grad > body_grad * 0.78:
            return [(None, [0.0, 0.0, 1.0, 1.0])]

    sx = round(float(np.clip(best_x, 0.43, 0.57)), 4)
    # Add tiny 0.5% overlap safety so no edge glyph gets clipped
    left_box = [0.0, 0.0, min(1.0, round(sx + 0.004, 4)), 1.0]
    right_box = [max(0.0, round(sx - 0.004, 4)), 0.0, 1.0, 1.0]
    if rtl_order:
        return [("right", right_box), ("left", left_box)]
    return [("left", left_box), ("right", right_box)]
