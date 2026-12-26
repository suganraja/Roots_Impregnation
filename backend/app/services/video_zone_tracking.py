"""Manual-video zone geometry, first-zone-only Batch/Basket ID registry, and 10-column report builder.

STRICT INDUSTRIAL RULE:
- Batch IDs and Basket IDs may ONLY be created when a basket is confirmed entering the FIRST configured zone (seq 1 / Tank 1).
- Subsequent zones (Tank 2, Tank 3, ...) NEVER create new Batch or Basket IDs; they only track existing registered identities.
- Any basket detected in a subsequent zone without a registered Tank 1 identity is flagged in `unregistered_review_events`
  for operator review and never enters the official tracking table.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import re
from datetime import date
from typing import Any, Callable

import cv2
import numpy as np

from ..batch_manager.global_live_ids import daily_identifier
from ..database.session import session_scope
from ..zones.store import CAMERA_ZONE_MAP, ZONE_DEFINITIONS
from ..tracking.association import iou as _bbox_iou
from .process_rules import get_duration_limits, limit_state, pending_water_stages, route_done
from .video_association import (
    DISTINCT_SIMILARITY, MAX_SPEED_SIZES, REATTACH_IOU, associate, similarity, size_of,
)

ZONE_PALETTE = [
    "#EF4444", "#F97316", "#EAB308", "#22C55E",
    "#3B82F6", "#A855F7", "#EC4899", "#14B8A6",
]

# ===== IDENTITY PROTECTION (recorded video) =====
DUPLICATE_BOX_IOU = 0.75   # two boxes overlapping this much are one physical basket
Z1_CAPACITY = int(ZONE_DEFINITIONS["Z1"]["capacity"])  # same value Live uses

# ===== ZONE THRESHOLDS (polygon overlap; detection confidence and confirm time are separate) =====
ENTRY_OVERLAP = 0.35       # share of the basket box inside the polygon to count as entering
EXIT_OVERLAP = 0.12        # below this share the basket is leaving
# Closing an unseen Z1 exit from a downstream sighting needs a near-certain colour match.
DOWNSTREAM_SIMILARITY = 0.94
DOWNSTREAM_MARGIN = 0.05
LOOK_ALIKE_SIMILARITY = 0.90  # above this, colour cannot tell two baskets apart


def camera_for_zone(zone_id: str) -> str:
    """Camera that owns the zone in the plant mapping (Z1/Z2 = CAM-01, ...)."""
    return next((cam for cam, zones in CAMERA_ZONE_MAP.items() if zone_id in zones), "MANUAL VIDEO")

TEN_COLUMNS = [
    "Batch ID",
    "Basket ID",
    "Camera",
    "Current Zone",
    "Entry Time",
    "Exit Time",
    "Actual Time / Duration",
    "Duration Limit",
    "Process Status",
    "Tracking Status",
]


def format_video_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    total_s = max(0, int(round(float(seconds))))
    hrs = total_s // 3600
    mins = (total_s % 3600) // 60
    secs = total_s % 60
    return f"{hrs:02d}:{mins:02d}:{secs:02d}"


def format_video_ts(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    total_s = max(0, int(round(float(seconds))))
    hrs = total_s // 3600
    mins = (total_s % 3600) // 60
    secs = total_s % 60
    return f"{hrs:02d}:{mins:02d}:{secs:02d}"


@dataclass
class ManualZone:
    zone_id: str
    zone_name: str
    tank_name: str
    seq: int
    color: str
    polygon: list[list[float]]  # normalized [[nx, ny], ...] in 0..1
    entry_direction: str = "any"
    exit_direction: str = "any"
    duration_limit_s: float | None = None
    entry_threshold: float = ENTRY_OVERLAP
    exit_threshold: float = EXIT_OVERLAP
    _mask: np.ndarray | None = field(default=None, repr=False)
    _mask_size: tuple[int, int] | None = field(default=None, repr=False)

    @classmethod
    def from_dict(cls, raw: dict[str, Any], idx: int) -> "ManualZone":
        pts = raw.get("polygon") or raw.get("points") or []
        norm_pts: list[list[float]] = []
        vw = float(raw.get("video_width") or 0)
        vh = float(raw.get("video_height") or 0)
        for p in pts:
            if not isinstance(p, (list, tuple)) or len(p) < 2:
                continue
            x, y = float(p[0]), float(p[1])
            if (x > 1.0 or y > 1.0) and vw > 0 and vh > 0:
                x = x / vw
                y = y / vh
            norm_pts.append([max(0.0, min(1.0, x)), max(0.0, min(1.0, y))])
        zid = str(raw.get("zone_id") or f"Z{idx + 1}").strip() or f"Z{idx + 1}"
        zname = str(raw.get("zone_name") or f"Zone {idx + 1}").strip()
        tname = str(raw.get("tank_name") or zname).strip()
        dlim_raw = raw.get("duration_limit_s")
        dlim = float(dlim_raw) if dlim_raw not in (None, "", 0, "0") else None
        return cls(
            zone_id=zid,
            zone_name=zname,
            tank_name=tname,
            seq=int(raw.get("seq") or (idx + 1)),
            color=str(raw.get("color") or ZONE_PALETTE[idx % len(ZONE_PALETTE)]),
            polygon=norm_pts,
            entry_direction=str(raw.get("entry_direction") or "any").lower(),
            exit_direction=str(raw.get("exit_direction") or "any").lower(),
            duration_limit_s=dlim,
        )

    def pixel_poly(self, width: int, height: int) -> np.ndarray:
        return np.array([[p[0] * width, p[1] * height] for p in self.polygon], dtype=np.int32)

    def mask(self, width: int, height: int) -> np.ndarray:
        if self._mask is None or self._mask_size != (width, height):
            m = np.zeros((height, width), dtype=np.uint8)
            if len(self.polygon) >= 3:
                cv2.fillPoly(m, [self.pixel_poly(width, height)], 1)
            self._mask, self._mask_size = m, (width, height)
        return self._mask

    def fraction_inside(self, bbox: list[float], width: int, height: int) -> float:
        if len(self.polygon) < 3:
            return 0.0
        x1, y1, x2, y2 = bbox
        ix1, iy1 = max(0, int(round(x1))), max(0, int(round(y1)))
        ix2, iy2 = min(width, int(round(x2))), min(height, int(round(y2)))
        if ix2 <= ix1 or iy2 <= iy1:
            return 0.0
        area = max(1.0, (x2 - x1) * (y2 - y1))
        inside = float(self.mask(width, height)[iy1:iy2, ix1:ix2].sum())
        return min(1.0, inside / area)

    def to_metadata(self) -> dict[str, Any]:
        return {
            "zone_id": self.zone_id,
            "zone_name": self.zone_name,
            "tank_name": self.tank_name,
            "seq": self.seq,
            "color": self.color,
            "polygon": self.polygon,
            "entry_direction": self.entry_direction,
            "exit_direction": self.exit_direction,
            "duration_limit_s": self.duration_limit_s,
        }


def _direction_ok(prev_c: tuple[float, float] | None, curr_c: tuple[float, float], req: str) -> bool:
    if req in ("any", "", None) or prev_c is None:
        return True
    dx = curr_c[0] - prev_c[0]
    dy = curr_c[1] - prev_c[1]
    if abs(dx) < 1.0 and abs(dy) < 1.0:
        return True
    if req == "left_to_right":
        return dx >= -2.0
    if req == "right_to_left":
        return dx <= 2.0
    if req == "top_to_bottom":
        return dy >= -2.0
    if req == "bottom_to_top":
        return dy <= 2.0
    return True


@dataclass
class _BasketTrack:
    internal_key: str
    basket_class: str
    last_bbox: list[float]
    last_center: tuple[float, float]
    prev_center: tuple[float, float] | None
    last_seen_ts: float
    last_seen_frame: int
    first_seen_ts: float
    basket_id: str | None = None          # ONLY assigned upon confirmed FIRST ZONE entry
    batch_id: str | None = None           # ONLY assigned upon confirmed FIRST ZONE entry
    first_zone_reg_frame: int | None = None
    first_zone_reg_ts: float | None = None
    tracking_status: str = "Unregistered"
    review_status: str = "NONE"
    confidences: list[float] = field(default_factory=list)
    active_visit: dict[str, Any] | None = None
    visits: list[dict[str, Any]] = field(default_factory=list)
    pending_zone_id: str | None = None
    pending_zone_hits: int = 0
    pending_exit_hits: int = 0
    uncertain_events: list[dict[str, Any]] = field(default_factory=list)
    pending_started_ts: float = 0.0      # when the current entry streak began
    pending_last_ts: float = 0.0         # last frame that counted for the streak
    pending_exit_ts: float | None = None  # first frame seen outside the tank
    capacity_logged: bool = False
    qualified: bool = False               # seen as a confident basket long enough
    confident_since: float | None = None  # start of the current confident run
    confident_last: float = 0.0
    unregistered_logged_zones: set[str] = field(default_factory=set)
    velocity: tuple[float, float] = (0.0, 0.0)  # pixels per second
    signature: np.ndarray | None = None          # colour fingerprint, memory only
    first_bbox: list[float] = field(default_factory=list)
    slot: int | None = None


class ManualVideoTracker:
    """First-zone-only identity registry and multi-zone tracker for one uploaded video session."""

    def __init__(
        self,
        zones_raw: list[dict[str, Any]],
        width: int,
        height: int,
        *,
        report_id: str = "RPT",
        min_confirm_frames: int = 2,
        min_exit_frames: int = 2,
        max_occlusion_s: float = 2.5,
        confirm_seconds: float = 0.0,
        entry_min_confidence: float = 0.0,
        loaded_only_ids: bool = False,
        max_observation_gap_s: float | None = None,
        id_allocator: Callable[[str, date], str] | None = None,
        require_appearance: bool = False,
    ):
        self.zones = sorted(
            [ManualZone.from_dict(z, i) for i, z in enumerate(zones_raw) if len(z.get("polygon") or z.get("points") or []) >= 3],
            key=lambda z: z.seq,
        )
        self.zones_by_id = {z.zone_id: z for z in self.zones}
        self.first_zone_id = self.zones[0].zone_id if self.zones else None
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        self.report_id = report_id
        day = re.search(r"\d{8}", report_id)
        self.id_day = date(int(day[0][:4]), int(day[0][4:6]), int(day[0][6:])) if day else date.today()
        # The service passes the persistent allocator; the local counters serve isolated use.
        self.id_allocator = id_allocator
        self.require_appearance = bool(require_appearance)
        self.identity_diagnostics: list[dict[str, Any]] = []
        self._diag_seen: set[tuple] = set()
        self.min_confirm_frames = max(1, int(min_confirm_frames))
        self.min_exit_frames = max(1, int(min_exit_frames))
        self.max_occlusion_s = max(0.5, float(max_occlusion_s))
        # Entry/exit rules. The analysis service passes the Live Camera constants.
        self.confirm_seconds = float(confirm_seconds)
        self.entry_min_confidence = float(entry_min_confidence)
        self.loaded_only_ids = bool(loaded_only_ids)
        self.max_observation_gap_s = max_observation_gap_s
        self.max_match_dist = max(160.0, 0.45 * math.hypot(self.width, self.height))

        self.tracks: list[_BasketTrack] = []
        self.batches: dict[str, dict[str, Any]] = {}
        self.identity_registry: dict[str, dict[str, Any]] = {}
        self._cand_seq = 0
        self._batch_seq = 0
        self.identity_reviews: list[dict[str, Any]] = []
        self.unregistered_review_events: list[dict[str, Any]] = []
        self.movement_events: list[dict[str, Any]] = []
        self.id_creation_by_zone: dict[str, dict[str, int]] = {
            z.zone_id: {"batches_created": 0, "baskets_created": 0} for z in self.zones
        }
        self.configured_limits: dict[str, float | None] = {}
        try:
            with session_scope() as db:
                self.configured_limits = get_duration_limits(db)
        except Exception:
            self.configured_limits = {}
        for z in self.zones:
            if z.duration_limit_s is None and self.configured_limits.get(z.zone_id) is not None:
                z.duration_limit_s = self.configured_limits[z.zone_id]

    def _next_cand_key(self) -> str:
        self._cand_seq += 1
        return f"CAND-{self._cand_seq:04d}"

    def _next_batch_id(self) -> str:
        if self.id_allocator:
            return self.id_allocator("BATCH", self.id_day)
        self._batch_seq += 1
        return daily_identifier("BATCH", self.id_day, self._batch_seq, 3)

    def _paired_basket_id(self, batch_id: str, slot: int) -> str:
        """Batch N owns baskets 2N-1 (slot 1) and 2N (slot 2); an unused number stays reserved."""
        number = int(batch_id.rsplit("-", 1)[1])
        return daily_identifier("BASKET", self.id_day, 2 * number - 2 + slot, 4)

    def _batch_departed(self, batch_id: str) -> bool:
        """A batch is closed once one of its baskets is confirmed in a tank after the first."""
        first_seq = self.zones_by_id[self.first_zone_id].seq
        return any(
            self.zones_by_id[v["zone_id"]].seq > first_seq
            for t in self.tracks if t.batch_id == batch_id for v in t.visits
        )

    def _diagnose(self, kind: str, ts: float, message: str, basket_id: str | None = None, once: tuple | None = None) -> None:
        if once is not None:
            if (kind, *once) in self._diag_seen:
                return
            self._diag_seen.add((kind, *once))
        self.identity_diagnostics.append({
            "type": kind, "video_timestamp_s": round(ts, 2), "basket_id": basket_id, "message": message,
        })

    def _best_zone(self, bbox: list[float]) -> tuple[ManualZone | None, float]:
        best_z, best_f = None, 0.0
        for z in self.zones:
            f = z.fraction_inside(bbox, self.width, self.height)
            if f > best_f:
                best_z, best_f = z, f
        return best_z, best_f

    def _register_identity_in_first_zone(
        self,
        track: _BasketTrack,
        zone: ManualZone,
        entry_ts: float,
        entry_frame: int,
        confidence: float,
    ) -> tuple[str, str]:
        """Create permanent Batch & Basket IDs ONLY in the FIRST configured zone."""
        if zone.zone_id != self.first_zone_id:
            raise RuntimeError(f"Attempted ID creation outside first zone: {zone.zone_id}")
        if track.basket_id and track.batch_id:
            return track.batch_id, track.basket_id

        # The next confirmed basket takes the free slot of the open batch, visible or not.
        assigned_batch: str | None = next((
            bid for bid, info in self.batches.items()
            if len(info["basket_ids"]) < Z1_CAPACITY and not self._batch_departed(bid)
        ), None)

        if assigned_batch is None:
            assigned_batch = self._next_batch_id()
            self.batches[assigned_batch] = {
                "batch_id": assigned_batch,
                "created_at_s": round(entry_ts, 2),
                "first_zone_id": zone.zone_id,
                "basket_ids": [],
            }
            self.id_creation_by_zone[zone.zone_id]["batches_created"] += 1

        track.slot = len(self.batches[assigned_batch]["basket_ids"]) + 1
        basket_id = self._paired_basket_id(assigned_batch, track.slot)
        self.id_creation_by_zone[zone.zone_id]["baskets_created"] += 1
        self.batches[assigned_batch]["basket_ids"].append(basket_id)

        track.basket_id = basket_id
        track.batch_id = assigned_batch
        track.first_zone_reg_frame = entry_frame
        track.first_zone_reg_ts = round(entry_ts, 2)
        track.tracking_status = "Tracking"
        track.review_status = "CONFIRMED"

        self.identity_registry[basket_id] = {
            "batch_id": assigned_batch,
            "basket_id": basket_id,
            "first_zone_id": zone.zone_id,
            "first_zone_registration_frame": entry_frame,
            "first_zone_registration_timestamp": round(entry_ts, 2),
            "current_tracker_association": track.internal_key,
            "current_confirmed_zone": f"{zone.tank_name} ({zone.zone_id})",
            "identity_confidence": round(confidence, 3),
            "review_status": "CONFIRMED",
        }
        return assigned_batch, basket_id

    def _match_detections(self, dets: list[dict[str, Any]], ts: float):
        """Return (matched [(track, det)], unresolved [(det, competing tracks)])."""
        matches, ambiguous = associate(
            self.tracks, dets, ts,
            max_occlusion_s=self.max_occlusion_s,
            max_jump_px=self.max_match_dist,
            require_appearance=self.require_appearance,
        )
        matched: list[tuple[_BasketTrack, dict[str, Any]]] = []
        for t_idx, d_idx, kind in matches:
            tr, det = self.tracks[t_idx], dets[d_idx]
            self._update_motion(tr, det, ts, kind, dets)
            if tr.basket_id is not None and tr.review_status == "IDENTITY_REVIEW":
                tr.tracking_status = "Tracking"
                tr.review_status = "CONFIRMED"
                self.identity_registry[tr.basket_id]["review_status"] = "CONFIRMED"
                for rev in tr.uncertain_events:
                    rev["status"] = "AUTO_RECOVERED"
                self._diagnose("IDENTITY_RECOVERED", ts, "Basket seen again; same ID kept", tr.basket_id)
            matched.append((tr, det))

        unresolved = [(dets[d], [self.tracks[t] for t in ids]) for d, ids in ambiguous.items()]
        for d_idx, det in enumerate(dets):
            if d_idx in ambiguous or any(d == d_idx for _, d, _ in matches):
                continue
            bbox = det["bbox"]
            tr = _BasketTrack(
                internal_key=self._next_cand_key(),
                basket_class=det["class_name"],
                last_bbox=bbox,
                last_center=((bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0),
                prev_center=None,
                last_seen_ts=ts,
                last_seen_frame=det["frame_index"],
                first_seen_ts=ts,
                signature=det.get("signature"),
                first_bbox=list(bbox),
            )
            self.tracks.append(tr)
            matched.append((tr, det))
        return matched, unresolved

    def _update_motion(self, tr: _BasketTrack, det: dict[str, Any], ts: float, kind: str, dets: list) -> None:
        """Velocity and colour history; called before the track's position is overwritten."""
        bbox = det["bbox"]
        gap = ts - tr.last_seen_ts
        if kind != "near" or gap <= 0:
            tr.velocity = (0.0, 0.0)
        else:
            vx = ((bbox[0] + bbox[2]) / 2.0 - tr.last_center[0]) / gap
            vy = ((bbox[1] + bbox[3]) / 2.0 - tr.last_center[1]) / gap
            limit = MAX_SPEED_SIZES * size_of(bbox)
            scale = min(1.0, limit / max(math.hypot(vx, vy), 1e-6))
            tr.velocity = (0.5 * tr.velocity[0] + 0.5 * vx * scale, 0.5 * tr.velocity[1] + 0.5 * vy * scale)
        sig = det.get("signature")
        # Never learn the colour while boxes overlap: the crop may contain the other basket.
        if sig is None or any(o is not det and _bbox_iou(bbox, o["bbox"]) > 0.1 for o in dets):
            return
        tr.signature = sig if tr.signature is None else 0.9 * tr.signature + 0.1 * sig

    def _looks_like_lost_basket(self, track: _BasketTrack, ts: float) -> str | None:
        """A new box born on top of a hidden basket may be that basket: give it no new ID."""
        for other in self.tracks:
            if (other is track or not other.basket_id or not other.active_visit
                    or ts - other.last_seen_ts <= self.max_occlusion_s):
                continue
            if _bbox_iou(track.first_bbox, other.last_bbox) < REATTACH_IOU:
                continue
            sim = similarity(track.signature, other.signature)
            if sim is None or sim >= DISTINCT_SIMILARITY:
                return other.basket_id
        return None

    def _recover_downstream(self, cand: _BasketTrack, zone: ManualZone) -> _BasketTrack | None:
        """Hand a later-tank sighting to the lost basket only when colour identifies exactly one."""
        registered = [t for t in self.tracks if t.basket_id]
        scored = sorted(
            ((similarity(cand.signature, t.signature) or 0.0, i, t) for i, t in enumerate(registered)),
            reverse=True,
        )
        if not scored:
            return None
        best, _, track = scored[0]
        runner_up = scored[1][0] if len(scored) > 1 else 0.0
        visit = track.active_visit
        if (best < DOWNSTREAM_SIMILARITY or best - runner_up < DOWNSTREAM_MARGIN
                or runner_up >= LOOK_ALIKE_SIMILARITY or not visit
                or self.zones_by_id[visit["zone_id"]].seq >= zone.seq
                or cand.first_seen_ts <= track.last_seen_ts
                or cand.last_seen_ts - track.last_seen_ts <= self.max_occlusion_s):
            return None
        return track

    def _close_by_downstream(self, track: _BasketTrack, zone: ManualZone, ts: float, frame_index: int,
                             frame_events: list) -> None:
        visit = track.active_visit
        duration = round(max(0.0, ts - visit["entry_timestamp_s"]), 2)
        visit.update({
            "exit_timestamp_s": ts, "exit_frame_index": frame_index, "duration_s": duration,
            "status": "Completed (exit not seen)", "exit_basis": "DOWNSTREAM_CONFIRMED",
        })
        event = {
            "type": "zone_exit", "batch_id": track.batch_id, "basket_id": track.basket_id,
            "zone_id": visit["zone_id"], "tank_name": visit["tank_name"],
            "video_timestamp_s": ts, "frame_index": frame_index, "duration_s": duration,
            "exit_basis": "DOWNSTREAM_CONFIRMED",
        }
        self.movement_events.append(event)
        frame_events.append(event)
        track.active_visit = None
        track.pending_exit_hits = 0
        track.pending_exit_ts = None
        self._diagnose("CONFIRMED_MOVEMENT", ts,
                       f"Confirmed in {zone.tank_name} ({zone.zone_id}); earlier tank closed", track.basket_id)

    def occupancy(self, ts: float) -> dict[str, Any]:
        """First-tank slots: seen now, not seen (exit unconfirmed) and free."""
        inside = [t for t in self.tracks
                  if t.active_visit and t.active_visit["zone_id"] == self.first_zone_id]
        unresolved = [t.basket_id for t in inside if ts - t.last_seen_ts > self.max_occlusion_s]
        available = max(0, Z1_CAPACITY - len(inside))
        message = ""
        if not available:
            message = "Z1 full — exit not seen" if unresolved else "Z1 full"
        return {
            "zone_id": self.first_zone_id, "capacity": Z1_CAPACITY,
            "confirmed": len(inside) - len(unresolved), "unresolved_exit": len(unresolved),
            "unresolved_basket_ids": unresolved, "last_known": len(inside), "available": available,
            "downstream_confirmed": sum(
                1 for e in self.movement_events if e.get("exit_basis") == "DOWNSTREAM_CONFIRMED"),
            "message": message,
        }

    def _row_extras(self, tr: _BasketTrack, is_open: bool, ts: float) -> dict[str, Any]:
        count = len(self.batches[tr.batch_id]["basket_ids"])
        unseen = is_open and ts - tr.last_seen_ts > self.max_occlusion_s
        return {
            "Slot": tr.slot,
            "Occupancy": f"{count}/{Z1_CAPACITY}",
            "Identity Status": "Unresolved" if tr.review_status == "IDENTITY_REVIEW" else "Confirmed",
            "Exit Status": "EXIT_NOT_CONFIRMED" if unseen else ("Inside" if is_open else "Exit confirmed"),
        }

    def process_frame(self, detections: list[dict[str, Any]], ts: float, frame_index: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        frame_events: list[dict[str, Any]] = []
        valid_dets = [
            {**d, "frame_index": frame_index}
            for d in detections
            if not d.get("rejected") and isinstance(d.get("bbox"), list) and len(d["bbox"]) >= 4
        ]
        # Class-wise NMS can leave a loaded and an empty box on one basket: keep the best.
        unique: list[dict[str, Any]] = []
        for det in sorted(valid_dets, key=lambda d: d["confidence"], reverse=True):
            if all(_bbox_iou(det["bbox"], u["bbox"]) < DUPLICATE_BOX_IOU for u in unique):
                unique.append(det)
        matched, unresolved = self._match_detections(unique, ts)
        seen_keys = {tr.internal_key for tr, _ in matched}

        for tr in self.tracks:
            if tr.basket_id is not None and tr.internal_key not in seen_keys:
                gap = ts - tr.last_seen_ts
                if gap > self.max_occlusion_s:
                    if tr.tracking_status != "Identity Review":
                        tr.tracking_status = "Identity Review"
                        tr.review_status = "IDENTITY_REVIEW"
                        self.identity_registry[tr.basket_id]["review_status"] = "IDENTITY_REVIEW"
                        rev = {
                            "basket_id": tr.basket_id,
                            "batch_id": tr.batch_id,
                            "video_timestamp_s": round(ts, 2),
                            "frame_index": frame_index,
                            "reason": f"Registered basket lost for > {self.max_occlusion_s}s (occlusion/gap)",
                            "status": "PENDING_REVIEW",
                        }
                        self.identity_reviews.append(rev)
                        tr.uncertain_events.append(rev)
                        self._diagnose("TRACK_LOST", ts, "Basket not visible (occlusion or lift)", tr.basket_id)
                        if tr.active_visit:
                            self._diagnose("EXIT_NOT_CONFIRMED", ts,
                                           f"Exit from {tr.active_visit['tank_name']} not seen; slot stays occupied",
                                           tr.basket_id)
                elif gap > 0.35:
                    tr.tracking_status = "Temporarily Lost"

        overlay_boxes: list[dict[str, Any]] = []
        for det, rivals in unresolved:
            ids = tuple(sorted(t.basket_id for t in rivals if t.basket_id))
            self._diagnose("IDENTITY_UNRESOLVED", ts,
                           f"Box could be {' or '.join(ids) or 'a tracked basket'}; no ID assigned", once=ids)
            zone, _ = self._best_zone(det["bbox"])
            overlay_boxes.append({
                "class_name": det["class_name"], "confidence": det["confidence"], "bbox": det["bbox"],
                "rejected": False, "unregistered_review": True, "identity_unresolved": True,
                "basket_id": None, "batch_id": None,
                "zone_id": zone.zone_id if zone else None, "tank_name": zone.tank_name if zone else None,
            })

        for tr, det in matched:
            bbox = det["bbox"]
            cx = (bbox[0] + bbox[2]) / 2.0
            cy = (bbox[1] + bbox[3]) / 2.0
            tr.prev_center = tr.last_center
            tr.last_center = (cx, cy)
            tr.last_bbox = bbox
            tr.last_seen_ts = ts
            tr.last_seen_frame = frame_index
            tr.basket_class = det["class_name"]
            tr.confidences.append(det["confidence"])
            if tr.basket_id is not None and tr.tracking_status == "Temporarily Lost":
                tr.tracking_status = "Tracking"

            z, frac = self._best_zone(bbox)
            cur_zone_id = z.zone_id if z else None

            if tr.active_visit is None:
                # STEP 1: prove it is a real basket (confident for confirm_seconds, anywhere).
                # A basket sinking into a tank loses confidence, so Z1 itself cannot demand it.
                right_class = not self.loaded_only_ids or det["class_name"] == "loaded_basket"
                if not tr.qualified and right_class and det["confidence"] >= self.entry_min_confidence:
                    if tr.confident_since is None or (
                        self.max_observation_gap_s is not None
                        and ts - tr.confident_last > self.max_observation_gap_s
                    ):
                        tr.confident_since = ts
                    tr.confident_last = ts
                    tr.qualified = ts - tr.confident_since >= self.confirm_seconds
                # STEP 2: time inside Z1 is counted at the same time (weak frames count too).
                may_count = tr.basket_id is not None or z is None or z.zone_id != self.first_zone_id or right_class
                # A new Z1 ID still needs STEP 1 to have passed.
                needs_proof = tr.basket_id is None and z is not None and z.zone_id == self.first_zone_id
                if may_count and z is not None and frac >= z.entry_threshold and _direction_ok(tr.prev_center, tr.last_center, z.entry_direction):
                    broken = (
                        self.max_observation_gap_s is not None
                        and ts - tr.pending_last_ts > self.max_observation_gap_s
                    )
                    tr.pending_last_ts = ts
                    if tr.pending_zone_id == z.zone_id and not broken:
                        tr.pending_zone_hits += 1
                    else:
                        tr.pending_zone_id = z.zone_id
                        tr.pending_zone_hits = 1
                        tr.pending_started_ts = ts
                        tr._pending_entry_ts = ts
                        tr._pending_entry_frame = frame_index

                    if (tr.pending_zone_hits >= self.min_confirm_frames
                            and (tr.qualified or not needs_proof)
                            and ts - tr.pending_started_ts >= self.confirm_seconds):
                        entry_ts = round(getattr(tr, "_pending_entry_ts", ts), 2)
                        entry_frame = int(getattr(tr, "_pending_entry_frame", frame_index))

                        # Z1 is full: a further box cannot be a new basket.
                        if tr.basket_id is None and z.zone_id == self.first_zone_id and sum(
                            1 for t in self.tracks
                            if t.active_visit and t.active_visit["zone_id"] == z.zone_id
                        ) >= Z1_CAPACITY:
                            if not tr.capacity_logged:
                                tr.capacity_logged = True
                                self.identity_reviews.append({
                                    "basket_id": None, "batch_id": None,
                                    "video_timestamp_s": entry_ts, "frame_index": entry_frame,
                                    "reason": "Z1 capacity full: no new Basket ID created",
                                    "status": "PENDING_REVIEW",
                                })
                                self._diagnose("CAPACITY_BLOCKED", ts,
                                               f"{self.occupancy(ts)['message']}: basket waits without an ID")
                            overlay_boxes.append({
                                "class_name": det["class_name"], "confidence": det["confidence"],
                                "bbox": bbox, "rejected": False, "unregistered_review": True,
                                "basket_id": None, "batch_id": None,
                                "zone_id": z.zone_id, "tank_name": z.tank_name,
                            })
                            continue

                        if tr.basket_id is None and z.zone_id == self.first_zone_id:
                            lost_id = self._looks_like_lost_basket(tr, ts)
                            if lost_id:
                                self._diagnose("IDENTITY_CONFLICT", ts,
                                               f"Box may be hidden basket {lost_id}; no new ID", lost_id,
                                               once=(tr.internal_key,))
                                overlay_boxes.append({
                                    "class_name": det["class_name"], "confidence": det["confidence"],
                                    "bbox": bbox, "rejected": False, "unregistered_review": True,
                                    "identity_unresolved": True, "basket_id": None, "batch_id": None,
                                    "zone_id": z.zone_id, "tank_name": z.tank_name,
                                })
                                continue
                            # FIRST ZONE ONLY: create permanent Batch & Basket IDs
                            batch_id, basket_id = self._register_identity_in_first_zone(
                                tr, z, entry_ts, entry_frame, det["confidence"],
                            )
                        elif tr.basket_id is None:
                            # Later tank: NEVER create an ID, only hand over to a positively identified basket.
                            lost = self._recover_downstream(tr, z)
                            if lost is None:
                                if z.zone_id not in tr.unregistered_logged_zones:
                                    tr.unregistered_logged_zones.add(z.zone_id)
                                    self.unregistered_review_events.append({
                                        "frame_index": entry_frame,
                                        "video_timestamp_s": entry_ts,
                                        "zone_id": z.zone_id,
                                        "tank_name": z.tank_name,
                                        "class_name": det["class_name"],
                                        "confidence": round(det["confidence"], 3),
                                        "reason": f"Detected in {z.tank_name} ({z.zone_id}) without registered Tank 1 identity",
                                        "status": "OPERATOR_REVIEW_REQUIRED",
                                    })
                                tr.pending_zone_id = None
                                tr.pending_zone_hits = 0
                                overlay_boxes.append({
                                    "class_name": det["class_name"], "confidence": det["confidence"],
                                    "bbox": bbox, "rejected": False, "unregistered_review": True,
                                    "basket_id": None, "batch_id": None,
                                    "zone_id": z.zone_id, "tank_name": z.tank_name,
                                })
                                continue
                            self._close_by_downstream(lost, z, entry_ts, entry_frame, frame_events)
                            for name in ("last_bbox", "last_center", "prev_center", "last_seen_ts",
                                         "last_seen_frame", "velocity", "basket_class"):
                                setattr(lost, name, getattr(tr, name))
                            lost.confidences.extend(tr.confidences)
                            lost.tracking_status, lost.review_status = "Tracking", "CONFIRMED"
                            self.identity_registry[lost.basket_id]["review_status"] = "CONFIRMED"
                            self.tracks.remove(tr)
                            tr = lost
                            batch_id, basket_id = tr.batch_id, tr.basket_id
                        else:
                            batch_id, basket_id = tr.batch_id, tr.basket_id

                        visit = {
                            "visit_no": len(tr.visits) + 1,
                            "batch_id": batch_id,
                            "basket_id": basket_id,
                            "basket_class": tr.basket_class,
                            "zone_id": z.zone_id,
                            "zone_name": z.zone_name,
                            "tank_name": z.tank_name,
                            "entry_timestamp_s": entry_ts,
                            "entry_frame_index": entry_frame,
                            "exit_timestamp_s": None,
                            "exit_frame_index": None,
                            "duration_s": None,
                            "duration_limit_s": z.duration_limit_s,
                            "status": "In Progress",
                            "confidence": round(det["confidence"], 3),
                            "uncertain": tr.review_status == "IDENTITY_REVIEW",
                        }
                        tr.active_visit = visit
                        tr.visits.append(visit)
                        self.identity_registry[basket_id]["current_confirmed_zone"] = f"{z.tank_name} ({z.zone_id})"
                        tr.pending_zone_id = None
                        tr.pending_zone_hits = 0
                        ev = {
                            "type": "zone_entry",
                            "batch_id": batch_id,
                            "basket_id": basket_id,
                            "zone_id": z.zone_id,
                            "tank_name": z.tank_name,
                            "video_timestamp_s": entry_ts,
                            "frame_index": entry_frame,
                        }
                        self.movement_events.append(ev)
                        frame_events.append(ev)
                elif may_count or z.zone_id != tr.pending_zone_id:
                    # As in Live, one frame classed empty_basket inside Z1 does not restart the
                    # timer. A run longer than max_observation_gap_s still does (see `broken`).
                    tr.pending_zone_id = None
                    tr.pending_zone_hits = 0
            else:
                az = self.zones_by_id[tr.active_visit["zone_id"]]
                az_frac = az.fraction_inside(bbox, self.width, self.height)
                left_active = az_frac < az.exit_threshold and _direction_ok(tr.prev_center, tr.last_center, az.exit_direction)
                if left_active:
                    tr.pending_exit_hits += 1
                    if tr.pending_exit_ts is None:
                        tr.pending_exit_ts = ts
                    if (tr.pending_exit_hits >= self.min_exit_frames
                            and ts - tr.pending_exit_ts >= self.confirm_seconds):
                        exit_ts = round(tr.pending_exit_ts, 2)
                        tr.active_visit["exit_timestamp_s"] = exit_ts
                        tr.active_visit["exit_frame_index"] = frame_index
                        dur = round(max(0.0, exit_ts - tr.active_visit["entry_timestamp_s"]), 2)
                        tr.active_visit["duration_s"] = dur
                        dlim = tr.active_visit["duration_limit_s"]
                        tr.active_visit["status"] = "Overdue" if (dlim is not None and dur > dlim) else "Completed"
                        ev = {
                            "type": "zone_exit",
                            "batch_id": tr.active_visit["batch_id"],
                            "basket_id": tr.basket_id,
                            "zone_id": az.zone_id,
                            "tank_name": az.tank_name,
                            "video_timestamp_s": exit_ts,
                            "frame_index": frame_index,
                            "duration_s": dur,
                        }
                        self.movement_events.append(ev)
                        frame_events.append(ev)
                        tr.active_visit = None
                        tr.pending_exit_hits = 0
                        tr.pending_exit_ts = None
                else:
                    tr.pending_exit_hits = 0
                    tr.pending_exit_ts = None

            overlay_boxes.append({
                "class_name": det["class_name"],
                "confidence": det["confidence"],
                "bbox": bbox,
                "rejected": False,
                "unregistered_review": tr.basket_id is None,
                "basket_id": tr.basket_id,
                "batch_id": tr.batch_id,
                "zone_id": tr.active_visit["zone_id"] if tr.active_visit else cur_zone_id,
                "tank_name": tr.active_visit["tank_name"] if tr.active_visit else (z.tank_name if z else None),
            })

        return frame_events, overlay_boxes

    def snapshot_tracking_rows(self, current_ts: float) -> list[dict[str, Any]]:
        """Return live 10-column tracking rows (one current/latest row per Batch-Basket) at `current_ts`."""
        rows: list[dict[str, Any]] = []
        for tr in self.tracks:
            if tr.basket_id is None or not tr.visits:
                continue
            v = tr.visits[-1]
            is_open = v["exit_timestamp_s"] is None
            elapsed = round(max(0.0, current_ts - v["entry_timestamp_s"]), 2) if is_open else v["duration_s"]
            dlim = v["duration_limit_s"]
            if is_open:
                st = limit_state(elapsed, dlim)
                proc_st = st if st in {"Overdue", "Limit Reached"} else "In Progress"
            else:
                proc_st = v["status"]
            if v.get("uncertain"):
                proc_st = "Review Required"
            trk_st = "Identity Review" if tr.review_status == "IDENTITY_REVIEW" else ("Completed" if not is_open else tr.tracking_status)
            rows.append({
                "Batch ID": v["batch_id"],
                "Basket ID": v["basket_id"],
                "Camera": camera_for_zone(v["zone_id"]),
                "Current Zone": f"{v['tank_name']} ({v['zone_id']})",
                "Entry Time": format_video_ts(v["entry_timestamp_s"]),
                "Exit Time": "In Progress" if is_open else format_video_ts(v["exit_timestamp_s"]),
                "Actual Time / Duration": format_video_duration(elapsed),
                "Duration Limit": format_video_duration(dlim) if dlim is not None else "Not Set",
                "Process Status": proc_st,
                "Tracking Status": trk_st,
                **self._row_extras(tr, is_open, current_ts),
            })
        return rows

    def finalize(self, video_duration_s: float, *, partial: bool = False) -> dict[str, Any]:
        tracking_rows: list[dict[str, Any]] = []
        basket_summaries: list[dict[str, Any]] = []

        # Official tracking table contains ONLY identities registered in the FIRST ZONE,
        # maintaining ONE current/latest row per unique Batch-Basket relationship.
        # Full chronological visits remain preserved in `baskets[*]["visits"]` and `movement_events`.
        for tr in self.tracks:
            if tr.basket_id is None or not tr.visits:
                continue
            avg_conf = round(sum(tr.confidences) / len(tr.confidences), 3) if tr.confidences else None
            latest = tr.visits[-1]
            is_open_last = latest["exit_timestamp_s"] is None
            elapsed = round(max(0.0, video_duration_s - latest["entry_timestamp_s"]), 2) if is_open_last else latest["duration_s"]
            dlim = latest["duration_limit_s"]
            if is_open_last:
                st = limit_state(elapsed, dlim)
                proc_st = st if st in {"Overdue", "Limit Reached"} else "In Progress"
            else:
                proc_st = latest["status"]
            if latest.get("uncertain"):
                proc_st = "Review Required"
            if tr.review_status == "IDENTITY_REVIEW":
                trk_st = "Identity Review"
            elif not is_open_last:
                trk_st = "Completed"
            else:
                trk_st = tr.tracking_status

            tracking_rows.append({
                "Batch ID": latest["batch_id"],
                "Basket ID": latest["basket_id"],
                "Camera": camera_for_zone(latest["zone_id"]),
                "Current Zone": f"{latest['tank_name']} ({latest['zone_id']})",
                "Entry Time": format_video_ts(latest["entry_timestamp_s"]),
                "Exit Time": "In Progress" if is_open_last else format_video_ts(latest["exit_timestamp_s"]),
                "Actual Time / Duration": format_video_duration(elapsed),
                "Duration Limit": format_video_duration(dlim) if dlim is not None else "Not Set",
                "Process Status": proc_st,
                "Tracking Status": trk_st,
                **self._row_extras(tr, is_open_last, video_duration_s),
            })

            visited_zones = [v["zone_id"] for v in tr.visits]
            basket_summaries.append({
                "batch_id": latest["batch_id"],
                "basket_id": tr.basket_id,
                "basket_class": tr.basket_class,
                "first_zone_registration_frame": tr.first_zone_reg_frame,
                "first_zone_registration_timestamp": tr.first_zone_reg_ts,
                "current_zone": f"{latest['tank_name']} ({latest['zone_id']})",
                "visited_zones": visited_zones,
                "pending_stages": pending_water_stages(visited_zones),
                "automatic_route_complete": route_done(None, set(visited_zones)),
                "process_status": proc_st,
                "tracking_status": "Completed" if not is_open_last else tr.tracking_status,
                "avg_confidence": avg_conf,
                "visits": tr.visits,
                "uncertain_events": tr.uncertain_events,
            })

        return {
            "zones": [z.to_metadata() for z in self.zones],
            "batches": list(self.batches.values()),
            "baskets": basket_summaries,
            "identity_registry": list(self.identity_registry.values()),
            "id_creation_by_zone": self.id_creation_by_zone,
            "tracking_columns": TEN_COLUMNS,
            "tracking_rows": tracking_rows,
            "movement_events": self.movement_events,
            "identity_reviews": self.identity_reviews,
            "unregistered_review_events": self.unregistered_review_events,
            "identity_diagnostics": self.identity_diagnostics,
            "occupancy": self.occupancy(video_duration_s),
            "thresholds": {
                "detection_confidence_for_new_id": self.entry_min_confidence,
                "entry_polygon_overlap": ENTRY_OVERLAP,
                "exit_polygon_overlap_below": EXIT_OVERLAP,
                "entry_confirm_seconds": self.confirm_seconds,
                "exit_confirm_seconds": self.confirm_seconds,
                "min_confirm_frames": self.min_confirm_frames,
            },
        }
