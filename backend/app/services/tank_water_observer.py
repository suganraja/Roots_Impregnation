"""Lightweight, OpenCV-based Tank Water Visual Observer with temporal confirmation.

Monitored tanks ONLY: Z1 (CAM-01), Z4 (CAM-03), Z5 (CAM-04), Z6 (CAM-05), Z7 (CAM-05).
Drain tanks Z2 and Z3 are excluded from water monitoring while remaining active for baskets.

Limitations (camera-only):
  * Evaluates only visible surface/brightness/texture/edge/motion cues inside tank polygons.
  * Cannot measure exact water level in litres, pH, TDS, temperature, or chemical concentration.
  * Reports VISUAL_UNCERTAIN when steam, lighting glare, occlusion, or poor visibility occurs.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime

import cv2
import numpy as np

from ..core.time_utils import utc_now
from ..database.session import session_scope
from ..zones.store import CAMERA_ZONE_MAP
from .water_monitoring_service import WATER_MONITORED_ZONES, apply_tank_visual_observation

WATER_OBSERVER_INTERVAL_S = 2.0
CONFIRM_FRAMES = 3
MIN_CONFIRM_SPAN_S = 2.0
MIN_CONFIDENCE = 0.70


def classify_water_roi(
    frame: np.ndarray,
    zone,
    prev_gray: np.ndarray | None = None,
    prev_surface_ratio: float | None = None,
    prev_mean_v: float | None = None,
    exclude_bboxes: list[list[float]] | None = None,
    prev_visible_mask: np.ndarray | None = None,
) -> tuple[str, float, dict]:
    """Classify a tank polygon ROI using OpenCV while masking out detected basket bboxes (read-only on frame)."""
    h, w = frame.shape[:2]
    mask = zone.mask(w, h)
    base_roi_mask = mask > 0
    total_roi_pixels = int(np.sum(base_roi_mask))
    if total_roi_pixels < 64:
        return "VISUAL_UNCERTAIN", 0.0, {"reason": "roi_too_small", "pixels": total_roi_pixels}

    occlusion_mask = np.zeros((h, w), dtype=bool)
    for bbox in exclude_bboxes or ():
        try:
            x1, y1, x2, y2 = (int(round(float(v))) for v in bbox[:4])
        except (TypeError, ValueError, IndexError):
            continue
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        if x2 > x1 and y2 > y1:
            occlusion_mask[y1:y2, x1:x2] = True

    roi_mask = base_roi_mask & (~occlusion_mask)
    visible_pixels = int(np.sum(roi_mask))
    visible_fraction = visible_pixels / max(1, total_roi_pixels)
    if visible_pixels < 64 or visible_fraction < 0.30:
        return "VISUAL_UNCERTAIN", 0.35, {
            "reason": "basket_obscures_roi",
            "visible_fraction": round(visible_fraction, 3),
            "visible_pixels": visible_pixels,
        }

    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    roi_v = hsv[:, :, 2][roi_mask]
    roi_s = hsv[:, :, 1][roi_mask]

    mean_v = float(np.mean(roi_v))
    std_v = float(np.std(roi_v))
    mean_s = float(np.mean(roi_s))
    clipped_frac = float(np.mean((roi_v < 20) | (roi_v > 246)))

    # Sharpness (Laplacian variance) to catch steam/fog/blur
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    lap_var = float(np.var(lap[roi_mask]))

    # Edge & horizontal surface-wave energy
    edges = cv2.Canny(gray, 50, 150)
    edge_density = float(np.mean(edges[roi_mask] > 0))
    sobel_y = cv2.Sobel(gray, cv2.CV_64F, 0, 1, ksize=3)
    horiz_energy = float(np.mean(np.abs(sobel_y[roi_mask])))

    # Blurred frame-to-frame difference on mutually unoccluded pixels to ignore entering/leaving baskets
    frame_diff_mean = 0.0
    if prev_gray is not None and prev_gray.shape == gray.shape:
        diff_mask = roi_mask & prev_visible_mask if (prev_visible_mask is not None and prev_visible_mask.shape == roi_mask.shape) else roi_mask
        if int(np.sum(diff_mask)) >= 64:
            g_curr = cv2.GaussianBlur(gray, (5, 5), 0)
            g_prev = cv2.GaussianBlur(prev_gray, (5, 5), 0)
            diff = cv2.absdiff(g_curr, g_prev)
            frame_diff_mean = float(np.mean(diff[diff_mask]))

    # Estimate visible textured/water-surface coverage ratio inside unmasked ROI
    active_pixels = (edges[roi_mask] > 0) | (np.abs(sobel_y[roi_mask]) > 25.0)
    surface_ratio = float(np.mean(active_pixels))
    surface_delta = (surface_ratio - prev_surface_ratio) if prev_surface_ratio is not None else 0.0
    brightness_jump = abs(mean_v - prev_mean_v) if prev_mean_v is not None else 0.0

    cues = {
        "mean_v": round(mean_v, 2),
        "std_v": round(std_v, 2),
        "mean_s": round(mean_s, 2),
        "lap_var": round(lap_var, 2),
        "edge_density": round(edge_density, 4),
        "horiz_energy": round(horiz_energy, 2),
        "frame_diff": round(frame_diff_mean, 2),
        "surface_ratio": round(surface_ratio, 4),
        "surface_delta": round(surface_delta, 4),
        "brightness_jump": round(brightness_jump, 2),
        "clipped_frac": round(clipped_frac, 4),
        "visible_fraction": round(visible_fraction, 3),
        "_visible_mask": roi_mask,
    }

    # Poor lighting, glare, partial occlusion, steam/fog, or sudden lighting jump -> VISUAL_UNCERTAIN
    if mean_v < 22.0 or mean_v > 246.0 or clipped_frac > 0.40:
        return "VISUAL_UNCERTAIN", 0.40, {**cues, "reason": "poor_lighting_or_glare"}
    if lap_var < 10.0 and edge_density < 0.005:
        return "VISUAL_UNCERTAIN", 0.45, {**cues, "reason": "steam_blur_or_occluded"}
    if std_v < 4.5 and edge_density < 0.004:
        return "VISUAL_UNCERTAIN", 0.45, {**cues, "reason": "uniform_occlusion"}
    if brightness_jump > 25.0:
        return "VISUAL_UNCERTAIN", 0.50, {**cues, "reason": "sudden_lighting_or_shadow_shift"}

    # Dynamic level change detection via frame-to-frame difference + surface coverage trend
    if frame_diff_mean >= 3.0 and surface_delta <= -0.05:
        return "WATER_DRAINING", 0.80, cues
    if frame_diff_mean >= 3.0 and surface_delta >= 0.05:
        return "REFILL_IN_PROGRESS", 0.80, cues

    # Stable visible water surface
    if edge_density >= 0.05 and std_v >= 16.0 and surface_ratio >= 0.15:
        return "WATER_FILLED", 0.84, cues

    # Empty tank floor (sharp, low texture, uniform but not dark/steam)
    if std_v < 14.0 and mean_v >= 65.0 and edge_density < 0.03:
        return "TANK_EMPTY", 0.80, cues

    return "VISUAL_UNCERTAIN", 0.55, {**cues, "reason": "ambiguous_surface_cues"}


class TankWaterObserver:
    """Per-zone temporal confirmation & hysteresis wrapper around apply_tank_visual_observation."""

    def __init__(
        self,
        confirm_frames: int = CONFIRM_FRAMES,
        min_confirm_span_s: float = MIN_CONFIRM_SPAN_S,
        min_interval_s: float = WATER_OBSERVER_INTERVAL_S,
    ):
        self._lock = threading.Lock()
        self._confirm_frames = max(1, int(confirm_frames))
        self._min_confirm_span_s = max(0.0, float(min_confirm_span_s))
        self._min_interval_s = max(0.0, float(min_interval_s))
        self._last_camera_run: dict[str, float] = {}
        self._prev_gray: dict[str, np.ndarray] = {}
        self._prev_surface_ratio: dict[str, float] = {}
        self._prev_mean_v: dict[str, float] = {}
        self._prev_visible_mask: dict[str, np.ndarray] = {}
        # zone_id -> (candidate_state, first_seen_at, last_seen_at, count)
        self._streaks: dict[str, tuple[str, datetime, datetime, int]] = {}
        self._confirmed_state: dict[str, str] = {}
        self._last_processing_ms: float = 0.0

    @property
    def last_processing_ms(self) -> float:
        return self._last_processing_ms

    def observe_camera_offline(self, camera_id: str, at: datetime | None = None) -> list[str]:
        ts = at or utc_now()
        zones = [z for z in CAMERA_ZONE_MAP.get(camera_id, []) if z in WATER_MONITORED_ZONES]
        if not zones:
            return []
        with session_scope() as db:
            for zid in zones:
                apply_tank_visual_observation(db, zid, "WATER_FILLED", camera_offline=True, at=ts)
        return list(zones)

    def observe_zone_cue(
        self,
        camera_id: str,
        zone_id: str,
        observed_state: str,
        confidence: float,
        at: datetime | None = None,
        detail: dict | None = None,
    ) -> str | None:
        """Apply temporal confirmation & hysteresis for one tank observation. Returns committed state or None."""
        if zone_id not in WATER_MONITORED_ZONES:
            return None
        ts = at or utc_now()
        is_uncertain = observed_state == "VISUAL_UNCERTAIN" or confidence < MIN_CONFIDENCE
        candidate = "VISUAL_UNCERTAIN" if is_uncertain else observed_state

        with self._lock:
            prev_streak = self._streaks.get(zone_id)
            if prev_streak and prev_streak[0] == candidate:
                _, started_at, _, count = prev_streak
                count += 1
            else:
                started_at = ts
                count = 1
            self._streaks[zone_id] = (candidate, started_at, ts, count)

            if count < self._confirm_frames or (ts - started_at).total_seconds() < self._min_confirm_span_s:
                return None

            if self._confirmed_state.get(zone_id) == candidate:
                return None
            self._confirmed_state[zone_id] = candidate

        with session_scope() as db:
            apply_tank_visual_observation(
                db,
                zone_id,
                candidate,
                confidence=confidence,
                ambiguous=(candidate == "VISUAL_UNCERTAIN"),
                at=ts,
                evidence_ref=f"{camera_id}:{zone_id}:{ts.isoformat(timespec='seconds')}",
                detail=detail,
            )
        return candidate

    def observe_camera_frame(
        self,
        camera_id: str,
        frame: np.ndarray,
        zone_set,
        at: datetime | None = None,
        exclude_bboxes: list[list[float]] | None = None,
    ) -> dict[str, str]:
        """Throttled, lock-independent OpenCV water observation across monitored zones on camera_id."""
        now_mono = time.monotonic()
        with self._lock:
            last_mono = self._last_camera_run.get(camera_id, 0.0)
            if now_mono - last_mono < self._min_interval_s:
                return {}
            self._last_camera_run[camera_id] = now_mono
            prev_gray = self._prev_gray.get(camera_id)

        t0 = time.perf_counter()
        ts = at or utc_now()
        gray_now = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        committed: dict[str, str] = {}
        for zone in getattr(zone_set, "zones", []):
            if zone.zone_id not in WATER_MONITORED_ZONES:
                continue
            with self._lock:
                prev_ratio = self._prev_surface_ratio.get(zone.zone_id)
                prev_v = self._prev_mean_v.get(zone.zone_id)
                prev_vis = self._prev_visible_mask.get(zone.zone_id)
            state, conf, cues = classify_water_roi(
                frame,
                zone,
                prev_gray=prev_gray,
                prev_surface_ratio=prev_ratio,
                prev_mean_v=prev_v,
                exclude_bboxes=exclude_bboxes,
                prev_visible_mask=prev_vis,
            )
            vis_mask = cues.pop("_visible_mask", None)
            with self._lock:
                if state != "VISUAL_UNCERTAIN" and "surface_ratio" in cues:
                    self._prev_surface_ratio[zone.zone_id] = cues["surface_ratio"]
                    self._prev_mean_v[zone.zone_id] = cues["mean_v"]
                    if vis_mask is not None:
                        self._prev_visible_mask[zone.zone_id] = vis_mask
            res = self.observe_zone_cue(camera_id, zone.zone_id, state, conf, at=ts, detail=cues)
            if res is not None:
                committed[zone.zone_id] = res

        with self._lock:
            self._prev_gray[camera_id] = gray_now
        self._last_processing_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return committed


tank_water_observer = TankWaterObserver()
