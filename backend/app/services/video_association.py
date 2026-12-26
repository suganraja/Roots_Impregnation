"""Detection -> track association for recorded video.

Rule: an unresolved association is always preferred over a wrong physical identity.
Gates scale with basket size and elapsed time; the frame diagonal is only an upper cap.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.optimize import linear_sum_assignment

from ..tracking.association import center, iou, signature_similarity

MIN_SCORE = 0.25               # weaker pairs are never matched
AMBIGUITY_MARGIN = 0.08        # a second assignment this close to the best one = unresolved
DISTINCT_SIMILARITY = 0.45     # below this the colour says "different basket"
AFTER_GAP_SIMILARITY = 0.80    # needed to continue a track after a visible gap
JUMP_SIMILARITY = 0.90         # needed for a large movement after a gap
REATTACH_SIMILARITY = 0.85     # needed to revive a long-lost basket
REATTACH_IOU = 0.30            # a lost basket must reappear over its last position
MAX_SPEED_SIZES = 3.0          # fastest plausible movement, in basket sizes per second
NO_COLOUR_SPEED_SIZES = 10.0   # boxes-only input (tests/replayed boxes) with coarse time steps
_BLOCKED = -1e6


def size_of(box) -> float:
    return math.sqrt(max(1.0, (box[2] - box[0]) * (box[3] - box[1])))


def similarity(a, b) -> float | None:
    return None if a is None or b is None else signature_similarity(a, b)


def _area_ratio(a, b) -> float:
    x, y = size_of(a) ** 2, size_of(b) ** 2
    return min(x, y) / max(x, y)


def _score(track, det, ts: float, max_occlusion_s: float) -> float | None:
    gap = ts - track.last_seen_ts
    if gap > (max_occlusion_s if track.basket_id else min(1.0, max_occlusion_s)):
        return None
    box = det["bbox"]
    overlap = iou(track.last_bbox, box)
    ratio = _area_ratio(track.last_bbox, box)
    if ratio < 0.35 and overlap < 0.3:
        return None
    sim = similarity(track.signature, det.get("signature"))
    if sim is not None:
        if sim < DISTINCT_SIMILARITY:
            return None
        if track.basket_id and gap > 0.5 and sim < AFTER_GAP_SIMILARITY:
            return None
    size = max(size_of(track.last_bbox), size_of(box))
    ahead = min(max(gap, 0.0), 0.5)
    px = track.last_center[0] + track.velocity[0] * ahead
    py = track.last_center[1] + track.velocity[1] * ahead
    cx, cy = center(box)
    dist = math.hypot(cx - px, cy - py)
    radius = size * min(2.5, 0.6 + 1.2 * max(gap, 0.0))
    if dist > radius and overlap < 0.3:
        return None
    score = (0.45 * max(0.0, 1.0 - dist / radius) + 0.2 * overlap + 0.15 * ratio
             + 0.2 * (0.5 if sim is None else sim))
    if det.get("class_name") == track.basket_class:
        score += 0.05
    return score


def _solve(matrix: np.ndarray) -> tuple[float, list[tuple[int, int]]]:
    """Best one-to-one assignment; any track or detection may stay unmatched."""
    n_t, n_d = matrix.shape
    padded = np.concatenate([matrix, np.zeros((n_t, n_t))], axis=1)
    rows, cols = linear_sum_assignment(padded, maximize=True)
    pairs = [(int(r), int(c)) for r, c in zip(rows, cols) if c < n_d and matrix[r, c] > 0]
    return float(sum(matrix[r, c] for r, c in pairs)), pairs


def associate(tracks, dets, ts: float, *, max_occlusion_s: float, max_jump_px: float,
              require_appearance: bool = False):
    """Return ([(track_idx, det_idx, kind)], {det_idx: [competing track_idx]}).

    kind: "near" (continuous motion), "jump" (large unique move), "revived" (long-lost basket).
    """
    matches: list[tuple[int, int, str]] = []
    ambiguous: dict[int, list[int]] = {}
    if tracks and dets:
        matrix = np.full((len(tracks), len(dets)), _BLOCKED)
        for t, track in enumerate(tracks):
            for d, det in enumerate(dets):
                score = _score(track, det, ts, max_occlusion_s)
                if score is not None and score >= MIN_SCORE:
                    matrix[t, d] = score
        best, pairs = _solve(matrix)
        for t, d in pairs:
            without = matrix.copy()
            without[t, d] = _BLOCKED
            alt, alt_pairs = _solve(without)
            if best - alt >= AMBIGUITY_MARGIN:
                matches.append((t, d, "near"))
                continue
            rivals = {a for a, b in alt_pairs if b == d and a != t}
            moved = any(a == t for a, _ in alt_pairs)
            registered = tracks[t].basket_id or any(tracks[r].basket_id for r in rivals)
            if registered and (rivals or moved):
                ambiguous[d] = sorted(rivals | {t})
            else:
                matches.append((t, d, "near"))

    used_t = {t for t, _, _ in matches} | {t for ids in ambiguous.values() for t in ids}
    used_d = {d for _, d, _ in matches} | set(ambiguous)

    def one_to_one(links, kind):
        for t, d in links:
            if sum(a == t for a, _ in links) == 1 and sum(b == d for _, b in links) == 1:
                matches.append((t, d, kind))
                used_t.add(t)
                used_d.add(d)

    def looks_like(track, det, needed) -> bool:
        sim = similarity(track.signature, det.get("signature"))
        return not require_appearance if sim is None else sim >= needed

    jumps, revivals = [], []
    for t, track in enumerate(tracks):
        if track.basket_id is None or t in used_t:
            continue
        gap = ts - track.last_seen_ts
        for d, det in enumerate(dets):
            if d in used_d:
                continue
            box = det["bbox"]
            if gap > max_occlusion_s:
                if iou(track.last_bbox, box) >= REATTACH_IOU and looks_like(track, det, REATTACH_SIMILARITY):
                    revivals.append((t, d))
            elif gap > 0.1:
                size = max(size_of(track.last_bbox), size_of(box))
                cx, cy = center(box)
                dist = math.hypot(cx - track.last_center[0], cy - track.last_center[1])
                speed = MAX_SPEED_SIZES if require_appearance else NO_COLOUR_SPEED_SIZES
                if (dist <= min(max_jump_px, size * (0.6 + speed * gap))
                        and _area_ratio(track.last_bbox, box) >= 0.4
                        and looks_like(track, det, JUMP_SIMILARITY)):
                    jumps.append((t, d))
    one_to_one(jumps, "jump")
    one_to_one([(t, d) for t, d in revivals if t not in used_t and d not in used_d], "revived")
    return matches, ambiguous
