"""Automatic page border detection and perspective rectification (vFlat-style desk/background cropping)."""
from __future__ import annotations

import cv2
import numpy as np


def _order_quad(pts: np.ndarray) -> np.ndarray:
    rect = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]  # top-left
    rect[2] = pts[np.argmax(s)]  # bottom-right
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]  # top-right
    rect[3] = pts[np.argmax(diff)]  # bottom-left
    return rect


def auto_crop_perspective(bgr: np.ndarray) -> tuple[np.ndarray, bool]:
    """Detect a photographed page quad against a darker/contrasting background and warp it flat.

    Safety rule: if the page is already a clean full-bleed flatbed scan (no obvious desk border),
    return the original image unchanged so text near margins is never clipped.
    """
    h, w = bgr.shape[:2]
    img_area = float(h * w)

    # Quick check: if borders are already mostly bright paper (> 200), skip perspective warp
    border_strip = np.concatenate(
        [
            bgr[: max(4, h // 40), :].reshape(-1, 3),
            bgr[-max(4, h // 40) :, :].reshape(-1, 3),
            bgr[:, : max(4, w // 40)].reshape(-1, 3),
            bgr[:, -max(4, w // 40) :].reshape(-1, 3),
        ],
        axis=0,
    )
    border_luma = float(np.mean(border_strip))
    center_luma = float(np.mean(bgr[h // 4 : 3 * h // 4, w // 4 : 3 * w // 4]))
    if border_luma > 205 and abs(center_luma - border_luma) < 35:
        return bgr, False

    scale = min(1.0, 900.0 / max(h, w))
    small = cv2.resize(bgr, (max(10, int(w * scale)), max(10, int(h * scale))), interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    small_area = float(sh * sw)

    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (7, 7), 0)

    # Try both Canny edge detection and Otsu foreground mask (works well for bright page on dark desk)
    candidates: list[np.ndarray] = []

    edges = cv2.Canny(blur, 40, 140)
    edges = cv2.dilate(edges, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=2)
    cnts, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates.extend(sorted(cnts, key=cv2.contourArea, reverse=True)[:5])

    _, otsu = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    otsu = cv2.morphologyEx(otsu, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (11, 11)), iterations=2)
    cnts2, _ = cv2.findContours(otsu, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates.extend(sorted(cnts2, key=cv2.contourArea, reverse=True)[:3])

    best_quad: np.ndarray | None = None
    best_area = 0.0

    for c in candidates:
        area = cv2.contourArea(c)
        ratio = area / small_area
        if ratio < 0.38 or ratio > 0.96:
            continue
        peri = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.025 * peri, True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            if area > best_area:
                best_area = area
                best_quad = approx.reshape(4, 2).astype("float32") / scale

    if best_quad is None:
        return bgr, False

    rect = _order_quad(best_quad)
    tl, tr, br, bl = rect
    w_top = np.linalg.norm(tr - tl)
    w_bot = np.linalg.norm(br - bl)
    h_left = np.linalg.norm(bl - tl)
    h_right = np.linalg.norm(br - tr)

    max_w = int(round(max(w_top, w_bot)))
    max_h = int(round(max(h_left, h_right)))
    if max_w < w * 0.45 or max_h < h * 0.45:
        return bgr, False
    # Reject severely distorted quads
    if min(w_top, w_bot) / max(1.0, max_w) < 0.65 or min(h_left, h_right) / max(1.0, max_h) < 0.65:
        return bgr, False

    dst = np.array([[0, 0], [max_w - 1, 0], [max_w - 1, max_h - 1], [0, max_h - 1]], dtype="float32")
    M = cv2.getPerspectiveTransform(rect, dst)
    warped = cv2.warpPerspective(bgr, M, (max_w, max_h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    if warped.shape[0] * warped.shape[1] < img_area * 0.30:
        return bgr, False
    return warped, True
