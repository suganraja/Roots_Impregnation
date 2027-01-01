"""Isolated 5-Camera Recorded Video Analysis Engine.

Reuses existing Live Camera Detector, ByteTrackSession, ZoneSet polygons, and process_rules
READ-ONLY — NEVER modifies Live Camera files or writes to production global_live_* / batches tables.

Designed for 16GB RAM / NVIDIA T600 4GB VRAM:
- Streams frames incrementally (never loads 5 full videos into RAM).
- Shares the single existing YOLO Detector instance.
- Uses independent per-camera ByteTrackSession instances.
- Supports start-time offsets, pause, resume, cancellation, and partial uploads (1-5 cameras).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import threading
import time
from typing import Any

from pathlib import Path
import cv2
import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.orm.attributes import flag_modified

from ..core.config import get_settings
from ..core.time_utils import utc_now
from ..database.session import session_scope
from ..database.video_analysis_models import (
    FiveCamVideoBasket,
    FiveCamVideoDetection,
    FiveCamVideoEvent,
    FiveCamVideoSession,
    FiveCamVideoUpload,
    FiveCamVideoVisit,
)
from ..services.zone_config_service import get_camera_with_zones
from ..video_analysis.va_association import appearance_signature, signature_similarity
from ..video_analysis.va_detector import (
    EXPECTED_CLASSES,
    VideoAnalysisByteTrackSession as ByteTrackSession,
    VideoAnalysisDetector as Detector,
    valid_bbox,
)
from ..video_analysis.va_process_rules import (
    auto_route_allows,
    get_duration_limits_readonly as get_duration_limits,
    pending_water_stages,
)
from ..video_analysis.va_zones import VAZone as Zone, VAZoneSet as ZoneSet

logger = logging.getLogger(__name__)

FIVE_CAM_IDS: tuple[str, ...] = ("CAM-01", "CAM-02", "CAM-03", "CAM-04", "CAM-05")
REPORT_COLUMNS_10 = [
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

ENTER_FRACTION = 0.80
EXIT_FRACTION = 0.03
CONFIRM_SECONDS = 1.5
HANDOFF_MIN_SIM = 0.80


@dataclass
class _SessionBasket:
    basket_id: str
    batch_id: str
    slot: int
    first_seen_at: datetime
    last_seen_at: datetime
    current_camera_id: str | None = None
    current_zone: str | None = None
    status: str = "ACTIVE"
    tracking_status: str = "TRACKING"
    visited_zones: list[str] = field(default_factory=list)
    completed_at: datetime | None = None
    signature: np.ndarray | None = None
    open_visit_no: dict[str, int] = field(default_factory=dict)
    visit_counts: dict[str, int] = field(default_factory=dict)


class SessionIdentityCoordinator:
    """Thread-safe, session-isolated basket/batch/LIFO/cross-camera identity manager."""

    def __init__(self, session_id: str, base_time: datetime, limits: dict[str, float | None]):
        self.session_id = session_id
        self.base_time = base_time
        self.limits = limits
        self._lock = threading.Lock()
        self._batch_seq = 0
        self._basket_seq = 0
        self._baskets: dict[str, _SessionBasket] = {}
        self._batches: dict[str, list[str]] = {}  # batch_id -> [basket_id, ...]
        self._track_to_basket: dict[tuple[str, int], str] = {}
        self._pending_enter: dict[tuple[str, int], tuple[str, datetime]] = {}
        self._pending_exit: dict[tuple[str, int], tuple[str, datetime]] = {}
        self._zone_full_reported: set[tuple[str, int]] = set()
        self.visits: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self.conflicts: int = 0
        self.violations: int = 0

    def _next_batch_id(self) -> str:
        self._batch_seq += 1
        return f"VA-BATCH-{self.base_time:%Y%m%d}-{self._batch_seq:04d}"

    def _next_basket_id(self) -> str:
        self._basket_seq += 1
        return f"VA-BASKET-{self.base_time:%Y%m%d}-{self._basket_seq:04d}"

    def _record_event(
        self,
        camera_id: str,
        zone_id: str | None,
        event_type: str,
        at: datetime,
        basket_id: str | None = None,
        batch_id: str | None = None,
        detail: dict | None = None,
    ) -> None:
        self.events.append({
            "camera_id": camera_id,
            "zone_id": zone_id,
            "event_type": event_type,
            "basket_id": basket_id,
            "batch_id": batch_id,
            "occurred_at": at,
            "detail": detail or {},
        })

    def _active_forming_batch(self) -> tuple[str, int] | None:
        for batch_id, member_ids in self._batches.items():
            if len(member_ids) == 1:
                first = self._baskets[member_ids[0]]
                if first.status == "ACTIVE" and first.current_zone == "Z1":
                    return batch_id, 2
        return None

    def _match_cross_camera(
        self,
        zone_id: str,
        at: datetime,
        sig: np.ndarray | None,
    ) -> _SessionBasket | None:
        candidates: list[tuple[float, _SessionBasket]] = []
        for basket in self._baskets.values():
            if basket.status != "ACTIVE" or basket.current_zone == zone_id:
                continue
            gap_s = (at - basket.last_seen_at).total_seconds()
            if gap_s < -5.0 or gap_s > 6 * 3600:
                continue
            # Enforce route compatibility: Z2 for slot 2, Z3 for slot 1; Cold before Hot for Z4-Z7
            if zone_id == "Z2" and basket.slot != 2:
                continue
            if zone_id == "Z3" and basket.slot != 1:
                continue
            if zone_id in {"Z4", "Z5", "Z6", "Z7"}:
                if not ({"Z2", "Z3"} & set(basket.visited_zones)):
                    continue
                if not auto_route_allows(zone_id, basket.visited_zones):
                    continue
            sim = 0.0
            if sig is not None and basket.signature is not None:
                try:
                    sim = float(signature_similarity(basket.signature, sig))
                except Exception:
                    sim = 0.0
            score = (0.65 * sim) + (0.35 if zone_id in {"Z2", "Z3"} else 0.25)
            candidates.append((score, basket))

        candidates.sort(key=lambda pair: pair[0], reverse=True)
        if not candidates:
            return None
        if len(candidates) == 1 and (candidates[0][0] >= 0.25 or zone_id in {"Z2", "Z3"}):
            return candidates[0][1]
        if candidates[0][0] >= HANDOFF_MIN_SIM * 0.65 and (candidates[0][0] - candidates[1][0]) >= 0.10:
            return candidates[0][1]
        return None

    def observe(
        self,
        camera_id: str,
        tracker_id: int,
        class_name: str,
        confidence: float,
        zone_id: str | None,
        at: datetime,
        sig: np.ndarray | None,
    ) -> str | None:
        key = (camera_id, tracker_id)
        with self._lock:
            bid = self._track_to_basket.get(key)
            if bid is not None:
                basket = self._baskets[bid]
                basket.last_seen_at = at
                if sig is not None:
                    basket.signature = sig
                if zone_id and zone_id != basket.current_zone:
                    # Confirmed zone exit from previous zone if still open
                    if basket.current_zone:
                        self._close_visit(basket, basket.current_zone, camera_id, at)
                    self._open_visit(basket, camera_id, zone_id, at, confidence)
                elif zone_id is None and basket.current_zone is not None:
                    prev_pend = self._pending_exit.get(key)
                    if prev_pend and prev_pend[0] == basket.current_zone:
                        if (at - prev_pend[1]).total_seconds() >= CONFIRM_SECONDS:
                            self._close_visit(basket, basket.current_zone, camera_id, at)
                            self._pending_exit.pop(key, None)
                    else:
                        self._pending_exit[key] = (basket.current_zone, at)
                else:
                    self._pending_exit.pop(key, None)
                return bid

            # Unlinked track must be inside a zone continuously for CONFIRM_SECONDS
            if zone_id is None or class_name != "loaded_basket":
                self._pending_enter.pop(key, None)
                self._zone_full_reported.discard(key)
                return None

            pend = self._pending_enter.get(key)
            if not pend or pend[0] != zone_id:
                self._pending_enter[key] = (zone_id, at)
                return None
            if (at - pend[1]).total_seconds() < CONFIRM_SECONDS:
                return None
            self._pending_enter.pop(key, None)

            if zone_id == "Z1":
                z1_open = sum(1 for b in self._baskets.values() if b.current_zone == "Z1")
                if z1_open >= 2:
                    if key not in self._zone_full_reported:
                        self._zone_full_reported.add(key)
                        self.violations += 1
                        self._record_event(
                            camera_id,
                            "Z1",
                            "TARGET_ZONE_FULL",
                            at,
                            detail={"tracker_id": tracker_id, "zone": "Z1", "capacity": 2, "occupancy": z1_open},
                        )
                    return None
                self._zone_full_reported.discard(key)
                forming = self._active_forming_batch()
                if forming is None:
                    batch_id = self._next_batch_id()
                    slot = 1
                    self._batches[batch_id] = []
                else:
                    batch_id, slot = forming
                basket_id = self._next_basket_id()
                basket = _SessionBasket(
                    basket_id=basket_id,
                    batch_id=batch_id,
                    slot=slot,
                    first_seen_at=at,
                    last_seen_at=at,
                    current_camera_id=camera_id,
                    signature=sig,
                )
                self._baskets[basket_id] = basket
                self._batches[batch_id].append(basket_id)
                self._track_to_basket[key] = basket_id
                self._open_visit(basket, camera_id, "Z1", at, confidence)
                return basket_id

            # Cross-camera handoff for Z2-Z7
            matched = self._match_cross_camera(zone_id, at, sig)
            if matched is None:
                self.conflicts += 1
                self._record_event(
                    camera_id,
                    zone_id,
                    "IDENTITY_CONFLICT",
                    at,
                    detail={"tracker_id": tracker_id, "reason": "No unambiguous basket match for zone entry"},
                )
                return None
            if matched.current_zone:
                self._close_visit(matched, matched.current_zone, camera_id, at)
            self._track_to_basket[key] = matched.basket_id
            self._open_visit(matched, camera_id, zone_id, at, confidence)
            if zone_id in {"Z2", "Z3"}:
                self._record_event(
                    camera_id,
                    zone_id,
                    "LIFO_ASSIGN",
                    at,
                    matched.basket_id,
                    matched.batch_id,
                    {"slot": matched.slot, "assigned_zone": zone_id},
                )
            return matched.basket_id

    def _open_visit(
        self,
        basket: _SessionBasket,
        camera_id: str,
        zone_id: str,
        at: datetime,
        conf: float,
    ) -> None:
        vno = basket.visit_counts.get(zone_id, 0) + 1
        basket.visit_counts[zone_id] = vno
        basket.open_visit_no[zone_id] = vno
        basket.current_camera_id = camera_id
        basket.current_zone = zone_id
        if zone_id not in basket.visited_zones:
            basket.visited_zones.append(zone_id)
        self.visits.append({
            "basket_id": basket.basket_id,
            "batch_id": basket.batch_id,
            "camera_id": camera_id,
            "zone_id": zone_id,
            "visit_no": vno,
            "entry_at": at,
            "exit_at": None,
            "duration_s": None,
            "limit_s": self.limits.get(zone_id),
            "process_status": "IN_PROGRESS",
            "tracking_status": basket.tracking_status,
            "entry_conf": round(float(conf), 4),
        })
        self._record_event(camera_id, zone_id, "ZONE_ENTER", at, basket.basket_id, basket.batch_id, {"visit_no": vno})

    def _close_visit(self, basket: _SessionBasket, zone_id: str, camera_id: str, at: datetime) -> None:
        vno = basket.open_visit_no.pop(zone_id, None)
        if vno is None:
            return
        # LIFO violation check: slot 1 leaving Z1 while slot 2 is still in Z1
        if zone_id == "Z1" and basket.slot == 1:
            members = self._batches.get(basket.batch_id, [])
            if len(members) == 2:
                slot2 = self._baskets.get(members[1])
                if slot2 and slot2.current_zone == "Z1":
                    basket.tracking_status = "LIFO_HOLD"
                    self.violations += 1
                    self._record_event(
                        camera_id, "Z1", "LIFO_VIOLATION", at,
                        basket.basket_id, basket.batch_id,
                        {"reason": "Slot 1 exited Z1 before Slot 2"},
                    )
        for v in reversed(self.visits):
            if v["basket_id"] == basket.basket_id and v["zone_id"] == zone_id and v["visit_no"] == vno:
                v["exit_at"] = at
                dur = max(0.0, (at - v["entry_at"]).total_seconds())
                v["duration_s"] = round(dur, 2)
                v["process_status"] = "COMPLETED"
                break
        basket.current_zone = None
        self._record_event(camera_id, zone_id, "ZONE_EXIT", at, basket.basket_id, basket.batch_id, {"visit_no": vno})
        self._evaluate_completion(basket, at)

    def _evaluate_completion(self, basket: _SessionBasket, at: datetime) -> None:
        if basket.status == "COMPLETED" or basket.tracking_status == "LIFO_HOLD":
            return
        expected_drain = "Z2" if basket.slot == 2 else "Z3"
        if (
            "Z1" in basket.visited_zones
            and expected_drain in basket.visited_zones
            and not pending_water_stages(basket.visited_zones)
            and not basket.open_visit_no
        ):
            basket.status = "COMPLETED"
            basket.completed_at = at
            self._record_event(
                basket.current_camera_id or "CAM-05",
                None,
                "PROCESS_COMPLETED",
                at,
                basket.basket_id,
                basket.batch_id,
            )
            members = self._batches.get(basket.batch_id, [])
            if len(members) == 2 and all(self._baskets[m].status == "COMPLETED" for m in members):
                self._record_event(
                    basket.current_camera_id or "CAM-05",
                    None,
                    "BATCH_COMPLETED",
                    at,
                    None,
                    basket.batch_id,
                )

    def export_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "batch_seq": self._batch_seq,
                "basket_seq": self._basket_seq,
                "conflicts": self.conflicts,
                "violations": self.violations,
                "batches": {k: list(v) for k, v in self._batches.items()},
                "baskets": {
                    bid: {
                        "basket_id": b.basket_id,
                        "batch_id": b.batch_id,
                        "slot": b.slot,
                        "first_seen_at": b.first_seen_at.isoformat(),
                        "last_seen_at": b.last_seen_at.isoformat(),
                        "current_camera_id": b.current_camera_id,
                        "current_zone": b.current_zone,
                        "status": b.status,
                        "tracking_status": b.tracking_status,
                        "visited_zones": list(b.visited_zones),
                        "completed_at": b.completed_at.isoformat() if b.completed_at else None,
                        "open_visit_no": dict(b.open_visit_no),
                        "visit_counts": dict(b.visit_counts),
                    }
                    for bid, b in self._baskets.items()
                },
            }

    def restore_state(self, state: dict[str, Any] | None) -> None:
        if not state:
            return
        with self._lock:
            self._batch_seq = int(state.get("batch_seq") or 0)
            self._basket_seq = int(state.get("basket_seq") or 0)
            self.conflicts = int(state.get("conflicts") or 0)
            self.violations = int(state.get("violations") or 0)
            self._batches = {k: list(v) for k, v in (state.get("batches") or {}).items()}
            self._baskets = {}
            for bid, raw in (state.get("baskets") or {}).items():
                self._baskets[bid] = _SessionBasket(
                    basket_id=raw["basket_id"],
                    batch_id=raw["batch_id"],
                    slot=int(raw["slot"]),
                    first_seen_at=datetime.fromisoformat(raw["first_seen_at"]),
                    last_seen_at=datetime.fromisoformat(raw["last_seen_at"]),
                    current_camera_id=raw.get("current_camera_id"),
                    current_zone=raw.get("current_zone"),
                    status=raw.get("status", "ACTIVE"),
                    tracking_status=raw.get("tracking_status", "TRACKING"),
                    visited_zones=list(raw.get("visited_zones") or []),
                    completed_at=datetime.fromisoformat(raw["completed_at"]) if raw.get("completed_at") else None,
                    signature=None,
                    open_visit_no=dict(raw.get("open_visit_no") or {}),
                    visit_counts=dict(raw.get("visit_counts") or {}),
                )

    def snapshot_baskets(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "basket_id": b.basket_id,
                    "batch_id": b.batch_id,
                    "slot": b.slot,
                    "status": b.status,
                    "tracking_status": b.tracking_status,
                    "current_camera_id": b.current_camera_id,
                    "current_zone": b.current_zone,
                    "first_seen_at": b.first_seen_at,
                    "last_seen_at": b.last_seen_at,
                    "completed_at": b.completed_at,
                    "process_state": {"visited_zones": list(b.visited_zones)},
                }
                for b in self._baskets.values()
            ]


# Image evidence saving is disabled for Recorded Video Analysis:
# frames are processed strictly in memory for YOLO/ByteTrack and never written as image files.


def _load_zones_for_session(camera_id: str, session_summary: dict | None = None) -> ZoneSet:
    """Load session-specific drawn zones first; fall back to read-only production zones."""
    saved_all = (session_summary or {}).get("session_zones") or {}
    cam_saved = saved_all.get(camera_id)
    if cam_saved and cam_saved.get("zones"):
        w = int(cam_saved.get("frame_width") or 640)
        h = int(cam_saved.get("frame_height") or 360)
        zones = []
        for idx, z in enumerate(cam_saved["zones"], start=1):
            pts = z.get("points") or []
            if len(pts) < 3:
                continue
            zones.append(
                Zone(
                    zone_id=z["zone_id"],
                    name=z.get("name") or z["zone_id"],
                    process=z.get("process") or z["zone_id"],
                    seq=int(z.get("seq") or idx),
                    color=z.get("color") or "#22C55E",
                    points=pts,
                    frame_width=int(z.get("frame_width") or w),
                    frame_height=int(z.get("frame_height") or h),
                )
            )
        if zones:
            return ZoneSet(zones)
    return _load_zones_readonly(camera_id)


def _load_zones_readonly(camera_id: str) -> ZoneSet:
    try:
        data = get_camera_with_zones(camera_id)
        active = [
            z for z in data.get("zones", [])
            if z.get("is_active") and len(z.get("points", [])) >= 3
        ]
        return ZoneSet([
            Zone(
                zone_id=z["zone_id"],
                name=z["name"],
                process=z["process"],
                seq=z["seq"],
                color=z["color"],
                points=z["points"],
                frame_width=z["frame_width"],
                frame_height=z["frame_height"],
            )
            for z in active
        ])
    except Exception:
        logger.exception("5-cam VA: could not load zones for %s", camera_id)
        return ZoneSet([])


class FiveCamSessionRunner:
    """Background runner for one isolated 5-camera recorded video analysis session."""

    def __init__(self, session_id: str):
        self.session_id = session_id
        self._stop = threading.Event()
        self._run = threading.Event()
        self._run.set()
        self._flush_lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._guard, name=f"va5-{self.session_id}", daemon=True
        )
        self._thread.start()

    def pause(self) -> None:
        self._run.clear()
        with session_scope() as db:
            sess = db.get(FiveCamVideoSession, self.session_id)
            if sess and sess.status == "RUNNING":
                sess.status = "PAUSED"

    def resume(self) -> None:
        self._run.set()
        with session_scope() as db:
            sess = db.get(FiveCamVideoSession, self.session_id)
            if sess and sess.status == "PAUSED":
                sess.status = "RUNNING"

    def cancel(self) -> None:
        self._stop.set()
        self._run.set()

    def _guard(self) -> None:
        try:
            self._execute()
        except Exception as exc:
            logger.exception("5-cam VA session %s failed", self.session_id)
            with session_scope() as db:
                sess = db.get(FiveCamVideoSession, self.session_id)
                if sess:
                    sess.status = "FAILED"
                    sess.error = str(exc)
                    sess.ended_at = utc_now()

    def _flush_coordinator_db(
        self,
        coord: SessionIdentityCoordinator,
        *,
        total_loaded: int,
        total_empty: int,
        camera_progress: dict[str, dict[str, Any]],
        last_camera_id: str | None = None,
        last_frame_idx: int = 0,
        finalize: bool = False,
        run_started_mono: float | None = None,
    ) -> None:
        """Atomically and idempotently persist coordinator baskets, visits, events, and summary to SQLite."""
        baskets_snap = coord.snapshot_baskets()
        with coord._lock:
            visits_snap = [dict(v) for v in coord.visits]
            events_snap = [dict(ev) for ev in coord.events]
            batches_count = len(coord._batches)
            conflicts = coord.conflicts
            violations = coord.violations
            id_state = coord.export_state()

        with self._flush_lock:
            with session_scope() as db:
                # Replace session-scoped identity tables atomically -> zero duplicates, crash-safe
                for model in (FiveCamVideoBasket, FiveCamVideoVisit, FiveCamVideoEvent):
                    db.execute(delete(model).where(model.session_id == self.session_id))
                for b in baskets_snap:
                    db.add(FiveCamVideoBasket(session_id=self.session_id, **b))
                for v in visits_snap:
                    db.add(FiveCamVideoVisit(session_id=self.session_id, **v))
                for ev in events_snap:
                    db.add(FiveCamVideoEvent(session_id=self.session_id, **ev))
                sess = db.get(FiveCamVideoSession, self.session_id)
                if sess is not None:
                    merged_summary = dict(sess.summary or {})
                    merged_summary.update({
                        "total_baskets": len(baskets_snap),
                        "total_batches": batches_count,
                        "loaded_detections": total_loaded,
                        "empty_detections": total_empty,
                        "identity_conflicts": conflicts,
                        "process_violations": violations,
                        "total_visits": len(visits_snap),
                        "total_events": len(events_snap),
                        "camera_progress": camera_progress,
                        "identity_state": id_state,
                        "checkpoint": {
                            "last_camera_id": last_camera_id,
                            "last_frame_idx": last_frame_idx,
                            "updated_at": utc_now().isoformat(),
                        },
                    })
                    if finalize:
                        if run_started_mono is not None:
                            merged_summary["elapsed_s"] = round(time.monotonic() - run_started_mono, 2)
                        sess.status = "CANCELLED" if self._stop.is_set() else "COMPLETED"
                        if not self._stop.is_set():
                            sess.progress = 1.0
                        sess.ended_at = utc_now()
                    sess.summary = merged_summary
                    flag_modified(sess, "summary")

    def _execute(self) -> None:
        with session_scope() as db:
            sess = db.get(FiveCamVideoSession, self.session_id)
            if sess is None:
                return
            uploads = list(db.scalars(
                select(FiveCamVideoUpload)
                .where(FiveCamVideoUpload.session_id == self.session_id)
                .order_by(FiveCamVideoUpload.camera_id)
            ))
            if not uploads:
                sess.status = "FAILED"
                sess.error = "No videos uploaded for this session."
                return
            stride = max(1, int(sess.frame_stride or 3))
            conf = float(sess.conf_threshold or 0.35)
            iou = float(sess.iou_threshold or 0.50)
            existing_summary = dict(sess.summary or {})
            analysis_cfg = existing_summary.get("analysis_config") or {}
            start_time_s = float(analysis_cfg.get("start_time_s") or 0.0)
            end_time_s_raw = analysis_cfg.get("end_time_s")
            end_time_s = float(end_time_s_raw) if end_time_s_raw is not None else None
            limits = get_duration_limits(db)
            base_time = sess.created_at or utc_now()
            sess.status = "RUNNING"
            sess.started_at = utc_now()
            sess.progress = 0.0
            upload_specs = [
                {
                    "id": u.id,
                    "camera_id": u.camera_id,
                    "stored_path": u.stored_path,
                    "fps": u.fps or 15.0,
                    "total_frames": u.total_frames or 0,
                    "start_offset_s": float(u.start_offset_s or 0.0),
                }
                for u in uploads
            ]
            # Enforce strict sequential camera order: CAM-01 -> CAM-02 -> CAM-03 -> CAM-04 -> CAM-05
            order_idx = {cid: idx for idx, cid in enumerate(FIVE_CAM_IDS)}
            upload_specs.sort(key=lambda u: order_idx.get(u["camera_id"], 99))
            # Clear prior session-only results on clean restart
            for model in (FiveCamVideoBasket, FiveCamVideoVisit, FiveCamVideoEvent, FiveCamVideoDetection):
                db.execute(delete(model).where(model.session_id == self.session_id))

        detector = Detector()
        coord = SessionIdentityCoordinator(self.session_id, base_time, limits)
        total_est = max(1, sum(max(1, u["total_frames"]) for u in upload_specs))
        global_done = 0
        det_buffer: list[FiveCamVideoDetection] = []
        total_loaded = 0
        total_empty = 0
        camera_progress: dict[str, dict[str, Any]] = {}
        run_started_mono = time.monotonic()

        for spec in upload_specs:
            if self._stop.is_set():
                break
            cam_id = spec["camera_id"]
            zone_set = _load_zones_for_session(cam_id, existing_summary)
            tracker = ByteTrackSession(max(1.0, spec["fps"] / stride))
            cap = cv2.VideoCapture(spec["stored_path"])
            if not cap.isOpened():
                with session_scope() as db:
                    u = db.get(FiveCamVideoUpload, spec["id"])
                    if u:
                        u.status = "FAILED"
                        u.error = "Could not open uploaded video file"
                continue

            with session_scope() as db:
                u = db.get(FiveCamVideoUpload, spec["id"])
                if u:
                    u.status = "PROCESSING"

            cam_processed = 0
            cam_loaded = 0
            cam_empty = 0
            cam_raw_dets = 0
            cam_local_tracks: set[int] = set()
            cam_baskets: set[str] = set()
            frame_idx = 0
            cam_started_mono = time.monotonic()
            cam_fps_src = max(1.0, spec["fps"])
            try:
                while not self._stop.is_set():
                    self._run.wait()
                    if self._stop.is_set():
                        break
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        break
                    frame_idx += 1
                    global_done += 1
                    raw_video_t = frame_idx / cam_fps_src
                    if raw_video_t < start_time_s:
                        continue
                    if end_time_s is not None and raw_video_t > end_time_s:
                        break
                    if stride > 1 and (frame_idx - 1) % stride != 0:
                        continue
                    video_t = spec["start_offset_s"] + raw_video_t
                    at = base_time + timedelta(seconds=video_t)
                    h, w = frame.shape[:2]

                    boxes = detector.detect(frame, conf, iou)
                    tracked = tracker.update(boxes, frame)
                    new_confirmed_event = False
                    for t in tracked:
                        cname = EXPECTED_CLASSES.get(t["cls"])
                        if cname not in {"loaded_basket", "unloaded_basket"}:
                            continue
                        bbox = valid_bbox(t["bbox"], w, h)
                        if bbox is None:
                            continue
                        cam_raw_dets += 1
                        cam_local_tracks.add(int(t["track_id"]))
                        if cname == "loaded_basket":
                            cam_loaded += 1
                            total_loaded += 1
                        else:
                            cam_empty += 1
                            total_empty += 1
                        zid, frac = zone_set.best_zone(bbox, w, h)
                        assigned_zone = zid if (zid and frac >= ENTER_FRACTION) else None
                        sig = appearance_signature(frame, bbox) if cname == "loaded_basket" else None
                        prev_ev_len = len(coord.events)
                        bid = coord.observe(cam_id, t["track_id"], cname, t["conf"], assigned_zone, at, sig)
                        if bid:
                            cam_baskets.add(bid)
                        if len(coord.events) > prev_ev_len:
                            new_confirmed_event = True
                        if cam_processed % 2 == 0:
                            det_buffer.append(FiveCamVideoDetection(
                                session_id=self.session_id,
                                camera_id=cam_id,
                                frame_idx=frame_idx,
                                video_time_s=round(video_t, 2),
                                tracker_id=t["track_id"],
                                basket_id=bid,
                                class_name=cname,
                                confidence=round(float(t["conf"]), 4),
                                bbox=[round(float(v), 1) for v in bbox],
                                zone_id=assigned_zone,
                            ))
                    cam_processed += 1
                    if len(det_buffer) >= 200:
                        with session_scope() as db:
                            db.add_all(det_buffer)
                        det_buffer.clear()
                    if new_confirmed_event:
                        camera_progress[cam_id] = {
                            "upload_id": spec["id"],
                            "fps": round(cam_fps_src, 2),
                            "processing_fps": round(cam_processed / max(0.05, time.monotonic() - cam_started_mono), 2),
                            "eta_s": None,
                            "last_frame_idx": frame_idx,
                            "frames_processed": cam_processed,
                            "raw_detections": cam_raw_dets,
                            "unique_local_tracks": len(cam_local_tracks),
                            "confirmed_baskets": len(cam_baskets),
                        }
                        self._flush_coordinator_db(
                            coord,
                            total_loaded=total_loaded,
                            total_empty=total_empty,
                            camera_progress=camera_progress,
                            last_camera_id=cam_id,
                            last_frame_idx=frame_idx,
                        )
                    if cam_processed % 15 == 0:
                        elapsed_cam = max(0.05, time.monotonic() - cam_started_mono)
                        proc_fps = round(cam_processed / elapsed_cam, 2)
                        rem_frames = max(0, spec["total_frames"] - frame_idx)
                        rem_eval = rem_frames / max(1, stride)
                        eta_s = round(rem_eval / max(0.05, proc_fps), 1) if proc_fps > 0 else None
                        camera_progress[cam_id] = {
                            "upload_id": spec["id"],
                            "fps": round(cam_fps_src, 2),
                            "processing_fps": proc_fps,
                            "eta_s": eta_s,
                            "last_frame_idx": frame_idx,
                            "frames_processed": cam_processed,
                            "raw_detections": cam_raw_dets,
                            "unique_local_tracks": len(cam_local_tracks),
                            "confirmed_baskets": len(cam_baskets),
                        }
                        with session_scope() as db:
                            sess = db.get(FiveCamVideoSession, self.session_id)
                            if sess:
                                sess.progress = round(min(0.99, global_done / total_est), 4)
                                cur_sum = dict(sess.summary or {})
                                cur_sum["camera_progress"] = camera_progress
                                cur_sum["checkpoint"] = {
                                    "last_camera_id": cam_id,
                                    "last_frame_idx": frame_idx,
                                    "updated_at": utc_now().isoformat(),
                                }
                                sess.summary = cur_sum
                                flag_modified(sess, "summary")
                            u = db.get(FiveCamVideoUpload, spec["id"])
                            if u:
                                u.frames_processed = cam_processed
                                u.baskets_detected = len(cam_baskets)
                                u.loaded_count = cam_loaded
                                u.empty_count = cam_empty
            finally:
                cap.release()

            elapsed_cam = max(0.05, time.monotonic() - cam_started_mono)
            camera_progress[cam_id] = {
                "upload_id": spec["id"],
                "fps": round(cam_fps_src, 2),
                "processing_fps": round(cam_processed / elapsed_cam, 2),
                "eta_s": 0.0,
                "last_frame_idx": frame_idx,
                "frames_processed": cam_processed,
                "raw_detections": cam_raw_dets,
                "unique_local_tracks": len(cam_local_tracks),
                "confirmed_baskets": len(cam_baskets),
            }
            with session_scope() as db:
                u = db.get(FiveCamVideoUpload, spec["id"])
                if u:
                    u.status = "CANCELLED" if self._stop.is_set() else "COMPLETED"
                    u.frames_processed = cam_processed
                    u.baskets_detected = len(cam_baskets)
                    u.loaded_count = cam_loaded
                    u.empty_count = cam_empty
                if det_buffer:
                    db.add_all(det_buffer)
            if det_buffer:
                det_buffer.clear()
            self._flush_coordinator_db(
                coord,
                total_loaded=total_loaded,
                total_empty=total_empty,
                camera_progress=camera_progress,
                last_camera_id=cam_id,
                last_frame_idx=frame_idx,
            )

        # Final atomic flush & session completion
        if det_buffer:
            with session_scope() as db:
                db.add_all(det_buffer)
            det_buffer.clear()
        self._flush_coordinator_db(
            coord,
            total_loaded=total_loaded,
            total_empty=total_empty,
            camera_progress=camera_progress,
            last_camera_id=upload_specs[-1]["camera_id"] if upload_specs else None,
            last_frame_idx=camera_progress.get(upload_specs[-1]["camera_id"], {}).get("last_frame_idx", 0) if upload_specs else 0,
            finalize=True,
            run_started_mono=run_started_mono,
        )


class FiveCamSessionRegistry:
    def __init__(self):
        self._lock = threading.Lock()
        self._runners: dict[str, FiveCamSessionRunner] = {}

    def start(self, session_id: str) -> FiveCamSessionRunner:
        with self._lock:
            runner = self._runners.get(session_id)
            if runner is None or not (runner._thread and runner._thread.is_alive()):
                runner = FiveCamSessionRunner(session_id)
                self._runners[session_id] = runner
            runner.start()
            return runner

    def get(self, session_id: str) -> FiveCamSessionRunner | None:
        with self._lock:
            return self._runners.get(session_id)


va5_registry = FiveCamSessionRegistry()
