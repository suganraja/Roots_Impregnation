"""Identity helpers: a tracker's integer ID is NOT a batch identity. These helpers let the event engine
re-attach a returning detection to a hidden batch using geometry, time and appearance, and refuse
to guess when the evidence is ambiguous."""
from __future__ import annotations
import math
import numpy as np
import cv2


def appearance_signature(frame: np.ndarray, bbox) -> np.ndarray | None:
    """Small HSV histogram of the basket crop (colour fingerprint of the load/basket)."""
    try:
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = [int(v) for v in bbox]
        x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
        if x2 - x1 < 8 or y2 - y1 < 8:
            return None
        hsv = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [12, 6], [0, 180, 0, 256])
        cv2.normalize(hist, hist, 1.0, 0.0, cv2.NORM_L1)
        return hist.flatten().astype(np.float32)
    except Exception:
        return None


def signature_similarity(a, b) -> float:
    """Bhattacharyya-based similarity in 0..1 (1 = identical). Neutral 0.5 if a signature is missing."""
    if a is None or b is None:
        return 0.5
    bc = float(np.sum(np.sqrt(a * b)))
    return max(0.0, min(1.0, bc))


def center(bbox):
    return (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0


def distance(b1, b2) -> float:
    c1, c2 = center(b1), center(b2)
    return math.hypot(c1[0] - c2[0], c1[1] - c2[1])


def iou(a, b) -> float:
    ix1, iy1, ix2, iy2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def association_score(last_bbox, new_bbox, gap_s, max_gap_s, max_dist_px, sig_a, sig_b) -> float | None:
    """Higher is better. None = candidate rejected by hard gates (too far / too old)."""
    if gap_s > max_gap_s:
        return None
    d = distance(last_bbox, new_bbox)
    # a basket may travel while unseen, so the allowed distance grows a little with the gap
    if d > max_dist_px * (1.0 + min(gap_s, 10.0) / 10.0):
        return None
    geo = 1.0 - min(1.0, d / (max_dist_px * 2.0))
    app = signature_similarity(sig_a, sig_b)
    size_a = (last_bbox[2] - last_bbox[0]) * (last_bbox[3] - last_bbox[1])
    size_b = (new_bbox[2] - new_bbox[0]) * (new_bbox[3] - new_bbox[1])
    size = min(size_a, size_b) / max(size_a, size_b, 1.0)
    return 0.5 * geo + 0.3 * app + 0.2 * size
