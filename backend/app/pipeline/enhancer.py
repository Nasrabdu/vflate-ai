"""vFlat-style visual enhancement: deskew, shadow removal, border/finger cleanup, B&W / Color modes."""
from __future__ import annotations

import cv2
import numpy as np
from skimage.filters import threshold_sauvola


def deskew_image(bgr: np.ndarray, max_angle: float = 10.0) -> tuple[np.ndarray, float]:
    """Estimate and correct small page skew angles (-max_angle..+max_angle degrees)."""
    h, w = bgr.shape[:2]
    scale = min(1.0, 1000.0 / max(h, w))
    small = cv2.resize(bgr, (max(10, int(w * scale)), max(10, int(h * scale))), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

    # Highlight horizontal text lines
    inv = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    # Connect characters horizontally into text-line bars
    k_w = max(15, small.shape[1] // 35)
    connected = cv2.dilate(inv, cv2.getStructuringElement(cv2.MORPH_RECT, (k_w, 1)), iterations=1)

    # Fine projection-variance search (fast and robust for Arabic cursive scripts)
    def _score_angle(angle: float) -> float:
        M = cv2.getRotationMatrix2D((small.shape[1] / 2.0, small.shape[0] / 2.0), angle, 1.0)
        rot = cv2.warpAffine(connected, M, (small.shape[1], small.shape[0]), flags=cv2.INTER_NEAREST)
        proj = rot.sum(axis=1, dtype=np.float64)
        # Sharp peaks & deep white gaps between lines maximize variance of row sums
        return float(np.var(proj))

    # Coarse search: 1.0 deg steps
    coarse_angles = np.arange(-max_angle, max_angle + 0.5, 1.0)
    best_a = max(coarse_angles, key=_score_angle)
    # Fine search: 0.2 deg steps around best_a
    fine_angles = np.arange(best_a - 1.0, best_a + 1.05, 0.2)
    best_a = float(max(fine_angles, key=_score_angle))

    if abs(best_a) < 0.35:
        return bgr, 0.0

    # Only apply if variance genuinely improved over 0 deg
    if _score_angle(best_a) <= _score_angle(0.0) * 1.03:
        return bgr, 0.0

    M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), best_a, 1.0)
    rotated = cv2.warpAffine(
        bgr,
        M,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )
    return rotated, round(best_a, 2)


def clean_scan_borders_and_fingers(bgr: np.ndarray) -> np.ndarray:
    """Clean dark flatbed borders and thumb/finger intrusions touching the outer margins (vFlat style)."""
    h, w = bgr.shape[:2]
    out = bgr.copy()
    gray = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)

    # Estimate bright paper color from the central region
    center = out[h // 5 : 4 * h // 5, w // 5 : 4 * w // 5]
    paper_bgr = tuple(int(np.percentile(center[:, :, c], 88)) for c in range(3))

    # 1) Detect dark scan edge shadows touching the outer 4% border
    margin_x = max(12, int(w * 0.045))
    margin_y = max(12, int(h * 0.045))
    dark_mask = (gray < 95).astype(np.uint8)
    n_labels, labels, stats, _ = cv2.connectedComponentsWithStats(dark_mask, connectivity=8)

    mask_to_clean = np.zeros((h, w), dtype=np.uint8)
    for lbl in range(1, n_labels):
        x, y, bw, bh, area = stats[lbl]
        touches_edge = x <= 2 or y <= 2 or (x + bw) >= w - 2 or (y + bh) >= h - 2
        if not touches_edge:
            continue
        # Only remove thick border artifacts, never small characters near edge
        inside_margin = (
            (x == 0 and bw < w * 0.14)
            or (x + bw >= w - 2 and bw < w * 0.14)
            or (y == 0 and bh < h * 0.12)
            or (y + bh >= h - 2 and bh < h * 0.12)
        )
        if inside_margin and area > (min(w, h) * 0.025) ** 2:
            mask_to_clean[labels == lbl] = 255

    # 2) Detect skin-tone thumb/finger blobs touching left/right outer 12% edges (YCrCb skin range)
    ycrcb = cv2.cvtColor(out, cv2.COLOR_BGR2YCrCb)
    skin = cv2.inRange(ycrcb, (60, 133, 77), (240, 173, 127))
    # Restrict strictly to outer 12% margin band so colored book illustrations in the middle are untouched
    edge_band = np.zeros((h, w), dtype=np.uint8)
    band_x = max(20, int(w * 0.11))
    band_y = max(20, int(h * 0.09))
    edge_band[:, :band_x] = 255
    edge_band[:, w - band_x :] = 255
    edge_band[:band_y, :] = 255
    edge_band[h - band_y :, :] = 255
    skin_edge = cv2.bitwise_and(skin, edge_band)
    skin_edge = cv2.morphologyEx(skin_edge, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))

    n_s, lbl_s, st_s, _ = cv2.connectedComponentsWithStats(skin_edge, connectivity=8)
    min_finger_area = int(w * h * 0.0025)
    max_finger_area = int(w * h * 0.06)
    for lbl in range(1, n_s):
        x, y, bw, bh, area = st_s[lbl]
        touches_edge = x <= 4 or y <= 4 or (x + bw) >= w - 4 or (y + bh) >= h - 4
        if touches_edge and min_finger_area <= area <= max_finger_area:
            mask_to_clean[lbl_s == lbl] = 255

    if np.any(mask_to_clean):
        mask_to_clean = cv2.dilate(mask_to_clean, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)), iterations=1)
        out[mask_to_clean > 0] = paper_bgr
    return out


def remove_shadows_lab(bgr: np.ndarray) -> np.ndarray:
    """Remove uneven lighting & book-spine shadows in LAB space while keeping colors faithful."""
    h, w = bgr.shape[:2]
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)

    # Estimate smooth paper illumination map at 1/4 scale (very fast, eliminates spine gradients)
    sw, sh = max(16, w // 4), max(16, h // 4)
    l_small = cv2.resize(l_ch, (sw, sh), interpolation=cv2.INTER_AREA)
    k = max(11, (min(sw, sh) // 22) | 1)
    dilated = cv2.dilate(l_small, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    bg_small = cv2.GaussianBlur(dilated, (k * 2 + 1, k * 2 + 1), 0)
    bg = cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)

    # Normalize luminance against estimated background
    norm = (l_ch.astype(np.float32) / np.maximum(bg, 18.0)) * 255.0
    norm = np.clip(norm, 0, 255).astype(np.uint8)

    # Gentle contrast stretch to make white paper pure white and ink dark
    p_low = float(np.percentile(norm, 1.5))
    p_high = float(np.percentile(norm, 94.0))
    if p_high - p_low > 20:
        norm = np.clip((norm.astype(np.float32) - p_low) * (255.0 / (p_high - p_low)), 0, 255).astype(np.uint8)

    merged = cv2.merge([norm, a_ch, b_ch])
    return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)


def _unsharp(img: np.ndarray, amount: float = 0.7) -> np.ndarray:
    blur = cv2.GaussianBlur(img, (0, 0), sigmaX=1.2)
    return cv2.addWeighted(img, 1.0 + amount, blur, -amount, 0)


def apply_color_mode(bgr: np.ndarray, color_mode: str = "bw", remove_shadows: bool = True) -> np.ndarray:
    """Apply vFlat color/enhancement profile: original | color | gray | bw."""
    if color_mode == "original":
        return bgr

    work = remove_shadows_lab(bgr) if remove_shadows else bgr

    if color_mode == "color":
        return _unsharp(work, amount=0.55)

    gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)

    if color_mode == "gray":
        # Push near-white paper cleanly to 255 while preserving smooth grayscale anti-aliasing
        stretched = np.clip((gray.astype(np.float32) - 18.0) * (255.0 / 218.0), 0, 255).astype(np.uint8)
        stretched = _unsharp(stretched, amount=0.6)
        return cv2.cvtColor(stretched, cv2.COLOR_GRAY2BGR)

    # color_mode == "bw" (vFlat crisp document look: Sauvola adaptive thresholding)
    # Use a fast window size proportional to image width (works great at 300 DPI)
    win = max(25, min(61, (gray.shape[1] // 45) | 1))
    thresh = threshold_sauvola(gray, window_size=win, k=0.18)
    # Soft-binarization preserves subtle anti-aliasing on Arabic diacritics (tashkeel) while making paper pure white!
    diff = gray.astype(np.float32) - thresh.astype(np.float32)
    # Everything clearly above threshold -> 255 (pure white), dark ink -> deep crisp black
    soft = np.clip(128.0 + diff * 6.5, 0, 255).astype(np.uint8)
    soft[gray > np.minimum(245, thresh + 14)] = 255
    return cv2.cvtColor(soft, cv2.COLOR_GRAY2BGR)
