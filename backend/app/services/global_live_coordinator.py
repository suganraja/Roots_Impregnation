"""Persistent basket identity and factory-process coordination for Global LIVE."""
from __future__ import annotations

import hashlib
import logging
import threading
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

import numpy as np
from sqlalchemy import func, select

from ..batch_manager.global_live_persistence import GlobalLivePersistence
from ..database.global_live_models import (
    GlobalBasket,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalLiveZoneAvailability,
    GlobalLiveZoneAvailabilityHistory,
    GlobalZoneVisit,
)
from ..database.session import session_scope
from ..services.camera_stream import camera_stream_manager
from ..services.process_rules import auto_route_allows, pending_water_stages
from ..tracking.association import iou, signature_similarity
from ..core.config import get_settings
from ..core.time_utils import utc_now
from ..websocket.hub import hub
from ..zones.store import CAMERA_ZONE_MAP, ZONE_DEFINITIONS

CONFIRM_SECONDS = 2.0
MIN_OBSERVATIONS = 3
# FIX: AI slow aana (5-camera CPU frame gap ~2-10s) count reset aagi entry varaama irundhuchu
MAX_OBSERVATION_GAP = 12.0
# Authoritative fallback constants; runtime exit confirmation reads get_settings().exit_confirm_s.
EXIT_MIN_CONFIDENCE = 0.35
# FIX: tracker ID maarinaalum, adhe idathula irukkura basket-ku adhe ID
SAME_SPOT_IOU = 0.60
SAME_SPOT_MAX_SECONDS = 30
# --- Z1 ENTRY RULE: a NEW Basket ID needs high confidence for the full confirm time ---
ENTRY_MIN_CONFIDENCE = 0.80
IDENTITY_MATCH_THRESHOLD = 0.94
IDENTITY_MATCH_MARGIN = 0.05
IDENTITY_DISTINCT_THRESHOLD = 0.45
IDENTITY_HANDOFF_MAX_SECONDS = 120
TANK_DWELL_HANDOFF_MAX_SECONDS = 6 * 3600
CROSSING_IOU = 0.30            # box overlap that counts as "baskets are crossing"
LOOK_ALIKE_THRESHOLD = 0.90    # above this, colour cannot tell two baskets apart
PROCESS_ZONES = {"Z4", "Z5", "Z6", "Z7"}
# --- ARRIVAL RULE: zone-ku veliya irundhu ulla vandha track = pudhu basket ---
ARRIVAL_MAX_IOU = 0.30         # veliya first box-um Z1 box-um ivlo kulla overlap = nagandhu vandhadhu
# --- SEQUENCE HANDOFF: matha candidate innum tank-la theriyanum (seconds) ---
STILL_IN_TANK_SECONDS = 10


def _when(value: str | None) -> datetime:
    if not value:
        return utc_now()
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _safe_key(value: str) -> str:
    return value.replace(":", "-").replace("/", "-")


class GlobalLiveCoordinator:
    """Owns confirmed identities and validated transitions; trackers remain camera-session scoped."""

    def __init__(self):
        # Caption: (camera, track) -> (veliya paatha first box, frames)
        self._outside: dict = {}
        self._lock = threading.RLock()
        self._persistence = GlobalLivePersistence()
        self._pending: dict[tuple[str, str], tuple[str | None, datetime, datetime, int]] = {}
        self._entry_streak: dict = {}   # Z1 high-confidence streak per track
        self._anchor: dict = {}         # first clean appearance per (camera, track, basket)
        self._crossed: set = set()      # track pairs that overlapped and need re-checking
        self._stable_zone: dict[tuple[str, str], str | None] = {}
        self._last_heartbeat: dict[tuple[str, str], datetime] = {}
        self._transition_retries: dict[tuple[str, str], datetime] = {}
        self._exit_diagnostics: dict[str, dict] = {}
        self._last_diag_log: dict[tuple[str, str], str] = {}
        self._availability: dict[str, dict] = {}
        self._availability_loaded = False

    def _diag_once(
        self,
        camera_id: str,
        track_ref: str,
        stage: str,
        reason: str,
        *,
        zone_id: str | None = None,
        detection: dict | None = None,
        extra: str = "",
    ) -> None:
        """Emit structured pipeline diagnostics only when a track's decision/reason changes."""
        sig = f"{stage}:{zone_id}:{reason}"
        key = (camera_id, track_ref)
        if self._last_diag_log.get(key) == sig:
            return
        self._last_diag_log[key] = sig
        if len(self._last_diag_log) > 500:
            self._last_diag_log.pop(next(iter(self._last_diag_log)), None)
        det = detection or {}
        bbox = det.get("bbox")
        bbox_str = (
            f"[{','.join(f'{float(v):.0f}' for v in bbox[:4])}]"
            if isinstance(bbox, (list, tuple)) and len(bbox) >= 4
            else "none"
        )
        logger.info(
            "GL_PIPELINE stage=%s camera=%s track=%s zone=%s class=%s conf=%.2f bbox=%s reason=%s%s",
            stage,
            camera_id,
            track_ref,
            zone_id or "OUTSIDE",
            det.get("class_name") or "unknown",
            float(det.get("confidence") or 0.0),
            bbox_str,
            reason,
            f" {extra}" if extra else "",
        )

    def _record_exit_diagnostic(
        self,
        key: str,
        status: str,
        *,
        camera_id: str | None = None,
        zone_id: str | None = None,
        basket_id: str | None = None,
        detail: str | None = None,
    ) -> None:
        self._exit_diagnostics[key] = {
            "status": status,
            "camera_id": camera_id,
            "zone_id": zone_id,
            "basket_id": basket_id,
            "detail": detail,
            "updated_at": utc_now().isoformat(),
        }
        if len(self._exit_diagnostics) > 200:
            oldest = next(iter(self._exit_diagnostics))
            self._exit_diagnostics.pop(oldest, None)

    def exit_diagnostics(self) -> list[dict]:
        with self._lock:
            return list(self._exit_diagnostics.values())

    @staticmethod
    def _exit_confirm_seconds() -> float:
        return max(0.0, float(get_settings().exit_confirm_s))

    @staticmethod
    def _enter_confirm_seconds() -> float:
        return max(0.0, float(getattr(get_settings(), "enter_confirm_s", CONFIRM_SECONDS)))

    @staticmethod
    def _tank_dwell_handoff_max_seconds() -> float:
        return max(
            float(IDENTITY_HANDOFF_MAX_SECONDS),
            float(getattr(get_settings(), "tank_hidden_max_s", TANK_DWELL_HANDOFF_MAX_SECONDS)),
        )

    def observe_frame(self, camera_id: str, detections: list[dict]) -> list[dict]:
        events = []
        visible_track_refs = {
            f"{detection['tracker_session']}:{detection['tracker_id']}"
            for detection in detections
        }
        with self._lock:
            events.extend(self._guard_identities(camera_id, detections))
            expired = [
                key for key, pending in self._pending.items()
                if key[0] == camera_id and (utc_now() - pending[2]).total_seconds() > 120
            ]
            for key in expired:
                self._pending.pop(key, None)
                self._outside.pop(key, None)
                self._entry_streak.pop(key, None)
                self._stable_zone.pop(key, None)
                self._last_heartbeat.pop(key, None)
                self._transition_retries.pop(key, None)
            for detection in detections:
                track_ref = f"{detection['tracker_session']}:{detection['tracker_id']}"
                at = _when(detection.get("timestamp"))
                zone_id = detection.get("zone_id")
                key = (camera_id, track_ref)
                # Track the unbroken high-confidence streak inside Z1 (start, last seen, frames).
                streak = self._entry_streak.get(key)
                if zone_id == "Z1" and float(detection["confidence"]) >= ENTRY_MIN_CONFIDENCE:
                    if streak and (at - streak[1]).total_seconds() <= MAX_OBSERVATION_GAP:
                        self._entry_streak[key] = (streak[0], at, streak[2] + 1)
                    else:
                        self._entry_streak[key] = (at, at, 1)
                elif zone_id != "Z1":
                    # Z1-a vittu veliya pona mattum reset; oru low-confidence frame reset pannaadhu
                    self._entry_streak.pop(key, None)
                if zone_id is None and float(detection.get("confidence", 0.0)) < EXIT_MIN_CONFIDENCE:
                    if self._stable_zone.get(key) is not None:
                        self._record_exit_diagnostic(
                            f"{camera_id}:{track_ref}",
                            "EXIT_REJECTED_LOW_CONFIDENCE",
                            camera_id=camera_id,
                            zone_id=self._stable_zone.get(key),
                        )
                    continue
                # Caption: track endha zone-kum veliya irundha, first box + count nyabagam
                if zone_id is None and self._stable_zone.get(key) is None and detection.get("bbox"):
                    first_box, seen = self._outside.get(key, (detection["bbox"], 0))
                    self._outside[key] = (first_box, seen + 1)
                if zone_id == "Z1":
                    detection["_arrived_from_outside"] = self._arrived(key, detection)
                pending = self._pending.get(key)
                if pending and pending[0] == zone_id and (at - pending[2]).total_seconds() <= MAX_OBSERVATION_GAP:
                    zone, started, _, count = pending
                    self._pending[key] = (zone, started, at, count + 1)
                else:
                    self._pending[key] = (zone_id, at, at, 1)
                    if zone_id is None and self._stable_zone.get(key) is not None:
                        self._record_exit_diagnostic(
                            f"{camera_id}:{track_ref}",
                            "EXIT_CANDIDATE_CREATED",
                            camera_id=camera_id,
                            zone_id=self._stable_zone.get(key),
                        )
                    continue
                zone, started, _, count = self._pending[key]
                need_s = self._exit_confirm_seconds() if zone is None else CONFIRM_SECONDS
                if count < MIN_OBSERVATIONS or (at - started).total_seconds() < need_s:
                    if zone is None and self._stable_zone.get(key) is not None:
                        diag_status = (
                            "EXIT_REJECTED_INSUFFICIENT_OBSERVATIONS"
                            if count < MIN_OBSERVATIONS
                            else "EXIT_CONFIRMATION_PENDING"
                        )
                        self._record_exit_diagnostic(
                            f"{camera_id}:{track_ref}",
                            diag_status,
                            camera_id=camera_id,
                            zone_id=self._stable_zone.get(key),
                            detail=f"count={count}, elapsed={(at - started).total_seconds():.2f}s",
                        )
                    continue
                if self._stable_zone.get(key, object()) == zone:
                    last = self._last_heartbeat.get(key)
                    if last is None or (at - last).total_seconds() >= 5:
                        retry_at = self._transition_retries.get(key)
                        if retry_at and (at - retry_at).total_seconds() >= 5:
                            event = self._apply_confirmed_observation(
                                camera_id, track_ref, detection, zone, at,
                                visible_track_refs,
                            )
                            if event:
                                events.extend(
                                    event if isinstance(event, list) else [event]
                                )
                            emitted = event if isinstance(event, list) else [event]
                            if any(
                                item and item.get("event") == "transition_rejected"
                                for item in emitted
                            ):
                                self._transition_retries[key] = at
                            else:
                                self._transition_retries.pop(key, None)
                        else:
                            self._heartbeat(camera_id, track_ref, at, detection)
                        self._last_heartbeat[key] = at
                    continue
                # New (unlinked) basket in Z1: wait until the 80% streak is long enough.
                # _stable_zone is NOT set here, so the next frame checks again.
                if zone == "Z1" and self._basket_for_track(camera_id, track_ref) is None:
                    streak = self._entry_streak.get(key)
                    if (not streak or streak[2] < MIN_OBSERVATIONS
                            or (at - streak[0]).total_seconds() < CONFIRM_SECONDS):
                        reason = (
                            f"conf_below_{ENTRY_MIN_CONFIDENCE:.2f}"
                            if float(detection.get("confidence") or 0.0) < ENTRY_MIN_CONFIDENCE
                            else "z1_high_conf_streak_pending"
                        )
                        self._diag_once(
                            camera_id, track_ref, "Z1_ENTRY_GATE", reason,
                            zone_id="Z1", detection=detection,
                            extra=f"streak={streak[2] if streak else 0}/{MIN_OBSERVATIONS}",
                        )
                        continue
                self._stable_zone[key] = zone
                event = self._apply_confirmed_observation(
                    camera_id, track_ref, detection, zone, at, visible_track_refs
                )
                emitted = event if isinstance(event, list) else [event]
                if any(
                    item and item.get("event") == "transition_rejected"
                    for item in emitted
                ):
                    self._transition_retries[key] = at
                else:
                    self._transition_retries.pop(key, None)
                # FIX: basket create aagala na "mudinjadhu" nu vekkaama aduthu thirumba try pannu
                if zone == "Z1" and self._basket_for_track(camera_id, track_ref) is None:
                    self._stable_zone.pop(key, None)
                if event:
                    events.extend(event if isinstance(event, list) else [event])
                elif zone is not None:
                    last = self._last_heartbeat.get(key)
                    if last is None or (at - last).total_seconds() >= 5:
                        self._heartbeat(camera_id, track_ref, at, detection)
                        self._last_heartbeat[key] = at
            self._stamp_identities(camera_id, detections)
        for event in events:
            hub.publish(event)
        return events

    # ===== ARRIVAL: veliya irundhu ulla nagandhu vandha basket-a? =====
    def _arrived(self, key: tuple, detection: dict) -> bool:
        first_box, seen = self._outside.get(key, (None, 0))
        box = detection.get("bbox")
        if not first_box or not box or seen < MIN_OBSERVATIONS:
            return False
        return iou(first_box, box) < ARRIVAL_MAX_IOU

    # ===== CROSSING GUARD: two baskets crossing must never silently swap IDs =====
    def _guard_identities(self, camera_id: str, detections: list[dict]) -> list[dict]:
        """Hold both baskets for review when appearance cannot prove who is who."""
        linked = []
        for det in detections:
            track_ref = f"{det['tracker_session']}:{det['tracker_id']}"
            identity = self._basket_for_track(camera_id, track_ref)
            if identity and det.get("_identity_signature") and det.get("bbox"):
                linked.append((det, track_ref, identity[0]))
        # Mark boxes that overlap now: their crops are mixed, so do not learn from them.
        overlaps = set()
        for i, (a, ref_a, pk_a) in enumerate(linked):
            for b, ref_b, pk_b in linked[i + 1:]:
                if iou(a["bbox"], b["bbox"]) > CROSSING_IOU:
                    a["_overlapping"] = b["_overlapping"] = True
                    overlaps.add(frozenset(((camera_id, ref_a, pk_a), (camera_id, ref_b, pk_b))))
        self._crossed |= overlaps
        # Remember each track's first clean appearance (the reference never drifts).
        for det, ref, pk in linked:
            if not det.get("_overlapping"):
                self._anchor.setdefault((camera_id, ref, pk), det["_identity_signature"])
        events = []
        for i, (a, ref_a, pk_a) in enumerate(linked):
            for b, ref_b, pk_b in linked[i + 1:]:
                key_a, key_b = (camera_id, ref_a, pk_a), (camera_id, ref_b, pk_b)
                pair = frozenset((key_a, key_b))
                old_a, old_b = self._anchor.get(key_a), self._anchor.get(key_b)
                if pair in overlaps or old_a is None or old_b is None:
                    continue
                sim = lambda x, y: signature_similarity(
                    np.asarray(x, dtype=np.float32), np.asarray(y, dtype=np.float32))
                same = sim(a["_identity_signature"], old_a) + sim(b["_identity_signature"], old_b)
                swapped = sim(a["_identity_signature"], old_b) + sim(b["_identity_signature"], old_a)
                just_separated = pair in self._crossed
                self._crossed.discard(pair)
                look_alike = sim(old_a, old_b) >= LOOK_ALIKE_THRESHOLD
                if swapped - same > IDENTITY_MATCH_MARGIN or (just_separated and look_alike):
                    events.extend(self._hold_pair(camera_id, [(a, ref_a, pk_a), (b, ref_b, pk_b)]))
        return events

    def _hold_pair(self, camera_id: str, items: list) -> list[dict]:
        """One review per track; the operator picks the correct basket for each."""
        events = []
        with session_scope() as db:
            baskets = [db.get(GlobalBasket, pk) for _, _, pk in items]
            if any(b is None or b.status != "ACTIVE" or b.tracking_status in
                   {"IDENTITY_HOLD", "LIFO_HOLD"} for b in baskets):
                return events
            for det, ref, pk in items:
                zone = det.get("zone_id") or db.get(GlobalBasket, pk).current_zone or "Z1"
                event = self._review(
                    db, camera_id, ref, zone, "AMBIGUOUS_IDENTITY", baskets,
                    "Baskets crossed; identity cannot be proven from appearance.",
                    _when(det.get("timestamp")),
                    {"camera_id": camera_id, "tracker": ref, "zone_id": zone, "detection": det})
                if event:
                    events.append(event)
        return events

    # ===== LABEL STAMP: every frame carries the committed Batch ID / Basket ID =====
    def _stamp_identities(self, camera_id: str, detections: list[dict]) -> None:
        with session_scope() as db:
            for det in detections:
                ref = f"{det['tracker_session']}:{det['tracker_id']}"
                row = db.execute(
                    select(GlobalBasket.basket_id, GlobalBasket.batch_id, GlobalBasket.tracking_status)
                    .join(GlobalBasketLink, GlobalBasketLink.global_basket_id == GlobalBasket.id)
                    .where(GlobalBasketLink.camera_id == camera_id,
                           GlobalBasketLink.local_track_id == ref,
                           GlobalBasketLink.link_status == "CONFIRMED")
                    .order_by(GlobalBasketLink.link_generation.desc()).limit(1)).first()
                review = (row[2] == "IDENTITY_HOLD") if row else bool(
                    det.get("zone_id") and self._pending_identity_review(db, camera_id, ref, det["zone_id"]))
                # FIX: review-la irundhaalum commit aana ID-a maraikkaadhe (status thaniya kaattum)
                det["basket_id"] = row[0] if row else None
                det["batch_id"] = row[1] if row else None
                det["identity_status"] = ("IDENTITY_REVIEW" if review
                                          else "CONFIRMED" if row else "UNCONFIRMED")

    def _apply_confirmed_observation(self, camera_id: str, track_ref: str,
                                     detection: dict, zone_id: str | None,
                                     at: datetime,
                                     visible_track_refs: set[str]):
        identity = self._basket_for_track(camera_id, track_ref)
        if identity is None:
            if zone_id is None:
                return None
            if detection.get("class_name") != "loaded_basket":
                self._diag_once(
                    camera_id, track_ref, "CLASS_GATE", "unlinked_not_loaded_basket",
                    zone_id=zone_id, detection=detection,
                )
                return None
            if zone_id == "Z1":
                basket_pk = self._create_z1_basket(
                    camera_id, track_ref, detection, at, visible_track_refs
                )
                if basket_pk is None:
                    return None
                if detection.get("basket_id"):
                    return {
                        "type": "global_live",
                        "event": "zone_entry",
                        "basket_id": detection["basket_id"],
                        "batch_id": detection.get("batch_id"),
                        "camera_id": camera_id,
                        "zone_id": "Z1",
                        "visit_no": 1,
                        "timestamp": at.isoformat(),
                    }
            else:
                basket_pk = self._resolve_or_hold(camera_id, track_ref, detection, zone_id, at)
                if basket_pk is None:
                    return None
        else:
            basket_pk, detection["basket_id"], detection["batch_id"] = identity
            if zone_id is not None and detection.get("class_name") == "unloaded_basket":
                self._heartbeat(camera_id, track_ref, at, detection)
                return None
        if zone_id is None:
            result = self._exit_current_zone(basket_pk, camera_id, detection, at)
            if result and any(ev.get("event") == "zone_exit" for ev in result):
                self._record_exit_diagnostic(
                    f"{camera_id}:{track_ref}",
                    "EXIT_CONFIRMED",
                    camera_id=camera_id,
                    zone_id=result[0].get("zone_id"),
                    basket_id=detection.get("basket_id"),
                )
            return result
        return self._enter_zone(basket_pk, camera_id, track_ref, detection, zone_id, at)

    def _basket_for_track(self, camera_id: str, track_ref: str) -> tuple[int, str, str | None] | None:
        with session_scope() as db:
            link = db.execute(
                select(
                    GlobalBasketLink.global_basket_id,
                    GlobalBasket.basket_id,
                    GlobalBasket.batch_id,
                )
                .join(GlobalBasket, GlobalBasket.id == GlobalBasketLink.global_basket_id)
                .where(
                    GlobalBasketLink.camera_id == camera_id,
                    GlobalBasketLink.local_track_id == track_ref,
                    GlobalBasketLink.link_status == "CONFIRMED",
                )
                .order_by(GlobalBasketLink.link_generation.desc())
                .limit(1)
            ).first()
            return (link[0], link[1], link[2]) if link else None

    def _heartbeat(self, camera_id: str, track_ref: str, at: datetime, detection: dict):
        with session_scope() as db:
            link = db.scalar(
                select(GlobalBasketLink)
                .where(
                    GlobalBasketLink.camera_id == camera_id,
                    GlobalBasketLink.local_track_id == track_ref,
                    GlobalBasketLink.link_status == "CONFIRMED",
                )
                .order_by(GlobalBasketLink.link_generation.desc())
                .limit(1)
            )
            if link is None:
                return
            basket = db.get(GlobalBasket, link.global_basket_id)
            if basket is None or basket.status != "ACTIVE":
                return
            basket.last_seen_at = at
            basket.current_camera_id = camera_id
            basket.confidence = float(detection["confidence"])
            if (basket.process_state or {}).get("z1_lifo_violation"):
                basket.tracking_status = "LIFO_HOLD"
            elif basket.tracking_status not in {"IDENTITY_HOLD", "LIFO_HOLD"}:
                basket.tracking_status = "TRACKING"
            state = dict(basket.process_state or {})
            state["basket_state"] = detection.get("class_name", state.get("basket_state"))
            # Never learn appearance from mixed (overlapping) or disputed crops.
            if not detection.get("_overlapping") and basket.tracking_status != "IDENTITY_HOLD":
                self._remember_detection(state, detection)
            basket.process_state = state
            link.last_seen_at = at
            link.confidence = float(detection["confidence"])

    def mark_camera_lost(self, camera_id: str) -> None:
        with self._lock:
            with session_scope() as db:
                baskets = db.scalars(
                    select(GlobalBasket).where(
                        GlobalBasket.current_camera_id == camera_id,
                        GlobalBasket.status == "ACTIVE",
                        GlobalBasket.tracking_status.notin_(
                            ("LOST", "IDENTITY_HOLD", "LIFO_HOLD")
                        ),
                    )
                )
                messages = []
                now = utc_now()
                for basket in baskets:
                    if basket.current_zone:
                        self._record_exit_diagnostic(
                            f"{camera_id}:{basket.basket_id}",
                            "EXIT_WAITING_FOR_CAMERA_EVIDENCE",
                            camera_id=camera_id,
                            zone_id=basket.current_zone,
                            basket_id=basket.basket_id,
                            detail="Camera offline or lost; active visit preserved",
                        )
                    violation = (basket.process_state or {}).get("z1_lifo_violation")
                    if violation:
                        basket.tracking_status = "LIFO_HOLD"
                        basket.review_required = False
                        basket.review_reason = violation.get("reason")
                        continue
                    gap = (
                        (now - basket.last_seen_at).total_seconds()
                        if basket.last_seen_at is not None
                        else float("inf")
                    )
                    if gap < IDENTITY_HANDOFF_MAX_SECONDS:
                        continue
                    basket.tracking_status = "LOST"
                    messages.append({
                        "type": "global_live",
                        "event": "basket_tracking",
                        "basket_id": basket.basket_id,
                        "camera_id": camera_id,
                        "tracking_status": "LOST",
                    })
        for message in messages:
            hub.publish(message)

    def _create_z1_basket(self, camera_id: str, track_ref: str,
                          detection: dict, at: datetime,
                          visible_track_refs: set[str]) -> int | None:
        created_event = None
        waiting_event = None
        identity_event = None
        review_event = None
        basket_pk = None
        with self._lock, session_scope() as db:
            occupying = list(db.scalars(
                select(GlobalBasket)
                .where(GlobalBasket.current_zone == "Z1", GlobalBasket.status == "ACTIVE")
                .order_by(GlobalBasket.first_seen_at)
            ))
            active_links = list(db.scalars(
                select(GlobalBasketLink)
                .join(GlobalBasket, GlobalBasket.id == GlobalBasketLink.global_basket_id)
                .where(
                    GlobalBasketLink.camera_id == camera_id,
                    GlobalBasketLink.link_status == "CONFIRMED",
                    GlobalBasket.current_zone == "Z1",
                    GlobalBasket.status == "ACTIVE",
                )
            ))
            visible_basket_ids = {
                link.global_basket_id for link in active_links
                if link.local_track_id in visible_track_refs
            }
            uncertain_candidates = [
                basket for basket in occupying if basket.id not in visible_basket_ids
            ]
            eligible_candidates = [
                basket for basket in uncertain_candidates
                if basket.tracking_status not in {"IDENTITY_HOLD", "LIFO_HOLD"}
            ]
            pending_review = self._pending_identity_review(
                db, camera_id, track_ref, "Z1"
            )
            matched = None
            # Caption: veliya irundhu vandha track-a pazhaya basket-oda serkka koodadhu
            arrived = (bool(detection.get("_arrived_from_outside"))
                       and len(occupying) < int(ZONE_DEFINITIONS["Z1"]["capacity"]))
            if arrived:
                eligible_candidates, uncertain_candidates = [], []
            if not pending_review:
                # Caption: mudhal-la idam (position) paaru, apram colour
                matched = (
                    # Caption: colour muzhusa vera-na same idam irundhaalum adhe basket illa
                    self._same_spot_match(
                        [b for b in eligible_candidates
                         if not self._clearly_distinct([b], detection)],
                        detection, at)
                    or self._best_identity_match(eligible_candidates, detection, at)
                )
            if pending_review:
                self._diag_once(
                    camera_id, track_ref, "Z1_IDENTITY", "blocked_by_pending_review",
                    zone_id="Z1", detection=detection,
                    extra=f"review_id={pending_review.id}",
                )
                review_event = self._review(
                    db,
                    camera_id,
                    track_ref,
                    "Z1",
                    "AMBIGUOUS_IDENTITY",
                    eligible_candidates,
                    "A tracker may refer to more than one active basket.",
                    at,
                    {"camera_id": camera_id, "tracker": track_ref, "zone_id": "Z1",
                     "detection": detection},
                )
            elif matched is not None:
                state = dict(matched.process_state or {})
                self._remember_detection(state, detection)
                matched.process_state = state
                matched.current_camera_id = camera_id
                matched.last_seen_at = at
                matched.confidence = float(detection["confidence"])
                matched.tracking_status = "TRACKING"
                matched.review_required = False
                matched.review_reason = None
                detection["basket_id"] = matched.basket_id
                detection["batch_id"] = matched.batch_id
                self._confirm_link(db, matched.id, camera_id, track_ref, at, detection)
                self._insert_event(
                    db,
                    matched.id,
                    f"IDENTITY_LINK:{camera_id}:{_safe_key(track_ref)}",
                    "IDENTITY_LINK_CONFIRMED",
                    camera_id,
                    "Z1",
                    at,
                    {"resolution": "unique same-camera appearance match", **detection},
                )
                basket_pk = matched.id
                identity_event = {
                    "type": "global_live",
                    "event": "identity_link_confirmed",
                    "basket_id": matched.basket_id,
                    "batch_id": matched.batch_id,
                    "camera_id": camera_id,
                    "zone_id": "Z1",
                }
            elif eligible_candidates and not self._clearly_distinct(
                eligible_candidates, detection
            ):
                self._diag_once(
                    camera_id, track_ref, "Z1_IDENTITY", "ambiguous_with_eligible_z1_basket",
                    zone_id="Z1", detection=detection,
                    extra=f"candidates={','.join(b.basket_id for b in eligible_candidates)}",
                )
                review_event = self._review(
                    db,
                    camera_id,
                    track_ref,
                    "Z1",
                    "AMBIGUOUS_IDENTITY",
                    eligible_candidates,
                    "A tracker may refer to more than one active basket.",
                    at,
                    {"camera_id": camera_id, "tracker": track_ref, "zone_id": "Z1",
                     "detection": detection},
                )
            elif (not eligible_candidates and uncertain_candidates
                  and not self._clearly_distinct(uncertain_candidates, detection)):
                # FIX: hold basket irundha amaidhiya vidaama, operator-ku review kaattu
                self._diag_once(
                    camera_id, track_ref, "Z1_IDENTITY", "blocked_by_held_z1_basket",
                    zone_id="Z1", detection=detection,
                    extra=f"held={','.join(b.basket_id for b in uncertain_candidates)}",
                )
                review_event = self._review(
                    db, camera_id, track_ref, "Z1", "AMBIGUOUS_IDENTITY",
                    uncertain_candidates,
                    "A held basket in Z1 may be this basket; please confirm.", at,
                    {"camera_id": camera_id, "tracker": track_ref, "zone_id": "Z1",
                     "detection": detection},
                )
            else:
                capacity = int(ZONE_DEFINITIONS["Z1"]["capacity"])
                if len(occupying) >= capacity:
                    self._diag_once(
                        camera_id, track_ref, "Z1_CAPACITY", "z1_capacity_full",
                        zone_id="Z1", detection=detection,
                        extra=f"occupying={','.join(b.basket_id for b in occupying)} cap={capacity}",
                    )
                    if occupying:
                        self._insert_event(
                            db,
                            occupying[-1].id,
                            f"CAPACITY_REJECTED:{camera_id}:{_safe_key(track_ref)}",
                            "CAPACITY_REJECTED",
                            camera_id,
                            "Z1",
                            at,
                            {
                                "attempted_tracker": track_ref,
                                "rejected": True,
                                "capacity": capacity,
                                "reason": "Factory-defined Z1 capacity is full",
                            },
                        )
                        self._insert_event(
                            db,
                            occupying[-1].id,
                            f"TARGET_ZONE_FULL:{camera_id}:{_safe_key(track_ref)}",
                            "TARGET_ZONE_FULL",
                            camera_id,
                            "Z1",
                            at,
                            {
                                "attempted_tracker": track_ref,
                                "rejected": True,
                                "capacity": capacity,
                                "reason": "Factory-defined Z1 capacity is full",
                            },
                        )
                    return None

                # STRICT METHOD 2 Z1 DEFERRED PERMANENT ID CREATION
                # 1. If a legacy FORMING batch already occupies Z1 (historical record compatibility),
                #    complete it via slot 2 without destructive migration.
                legacy_slot1 = None
                for occ in occupying:
                    mem = db.scalar(
                        select(GlobalLiveBatchMembership).where(
                            GlobalLiveBatchMembership.global_basket_id == occ.id
                        )
                    )
                    b_row = db.get(GlobalLiveBatch, occ.batch_id) if occ.batch_id else None
                    if mem and mem.slot == 1 and b_row and b_row.status == "FORMING":
                        m_count = len(list(db.scalars(
                            select(GlobalLiveBatchMembership).where(
                                GlobalLiveBatchMembership.batch_id == occ.batch_id
                            )
                        )))
                        if m_count == 1:
                            legacy_slot1 = occ
                            break

                if legacy_slot1 is not None:
                    basket_no, batch_id = 2, legacy_slot1.batch_id
                    state = {
                        "basket_no": basket_no,
                        "visited_zones": ["Z1"],
                        "route": [],
                        "required_process_zones": [],
                        "basket_state": detection.get("class_name"),
                        "required_process_complete": False,
                        "zone_config_versions": {"Z1": detection.get("zone_config_version")},
                    }
                    self._remember_detection(state, detection)
                    basket_pk, basket_id = self._persistence.create_coordinated_basket(
                        db, at, camera_id, "Z1", float(detection["confidence"]),
                        batch_id, basket_no, state, self._public_evidence(detection),
                    )
                    self._insert_visit(db, basket_pk, camera_id, "Z1", 1, at, detection)
                    self._insert_event(
                        db, basket_pk, f"ZONE_ENTER:{basket_id}:Z1:1", "ZONE_ENTER",
                        camera_id, "Z1", at,
                        {**detection, "previous_zone": None, "current_zone": "Z1"},
                    )
                    db.flush()
                    detection["basket_id"] = basket_id
                    detection["batch_id"] = batch_id
                    self._confirm_link(db, basket_pk, camera_id, track_ref, at, detection)
                    try:
                        from .method2_engine import sync_formed_batch_to_method2
                        sync_formed_batch_to_method2(db, batch_id)
                    except Exception:
                        logger.exception("Method 2 legacy slot-2 sync failed for batch=%s", batch_id)
                    created_event = {
                        "type": "global_live", "event": "basket_created",
                        "basket_id": basket_id, "batch_id": batch_id,
                        "camera_id": camera_id, "zone_id": "Z1",
                    }
                else:
                    # Pure Method 2 deferred ID path: check for an unlinked WAITING_FOR_SECOND_BASKET row
                    from ..database.method2_models import Method2Z1PendingBasket
                    from .method2_engine import (
                        confirm_z1_pair_and_create_batch,
                        register_z1_first_basket,
                    )
                    pending_first = db.scalar(
                        select(Method2Z1PendingBasket)
                        .where(
                            Method2Z1PendingBasket.status == "WAITING_FOR_SECOND_BASKET",
                            Method2Z1PendingBasket.linked_batch_id.is_(None),
                        )
                        .order_by(Method2Z1PendingBasket.original_entry_at.asc())
                        .limit(1)
                    )
                    first_aliases = list((pending_first.metadata_json or {}).get("relinked_track_ids") or []) if pending_first else []
                    is_same_as_first = (
                        pending_first is not None
                        and (pending_first.temp_track_id == track_ref or track_ref in first_aliases)
                    )
                    if pending_first is None or is_same_as_first:
                        # FIRST BASKET: record temporary pending state ONLY — NO permanent Batch or Basket ID!
                        pending_row = register_z1_first_basket(
                            db, camera_id, pending_first.temp_track_id if is_same_as_first else track_ref,
                            entry_at=at,
                            confidence=float(detection["confidence"]),
                            metadata={
                                "zone_config_version": detection.get("zone_config_version"),
                                "bbox": list(detection["bbox"]) if detection.get("bbox") else None,
                                "signature": list(detection["_identity_signature"]) if detection.get("_identity_signature") else None,
                            },
                        )
                        waiting_event = {
                            "type": "global_live",
                            "event": "z1_first_basket_waiting",
                            "camera_id": camera_id,
                            "zone_id": "Z1",
                            "temp_track_id": pending_row.temp_track_id,
                            "original_entry_at": pending_row.original_entry_at.isoformat(),
                            "status": pending_row.status,
                        }
                        self._diag_once(
                            camera_id, track_ref, "Z1_METHOD2", "z1_first_basket_waiting",
                            zone_id="Z1", detection=detection,
                            extra=f"pending_id={pending_row.id}",
                        )
                    else:
                        # PLAN 3: ByteTrack ID churn guard — a changed track_id alone must NOT confirm slot 2.
                        first_meta = pending_first.metadata_json or {}
                        first_bbox = first_meta.get("bbox")
                        first_sig = first_meta.get("signature")
                        curr_bbox = detection.get("bbox")
                        curr_sig = detection.get("_identity_signature")
                        both_visible = (
                            pending_first.temp_track_id in visible_track_refs
                            or any(alias in visible_track_refs for alias in first_aliases)
                        )
                        same_spot = bool(first_bbox and curr_bbox and iou(first_bbox, curr_bbox) >= SAME_SPOT_IOU)
                        sig_sim = None
                        if first_sig and curr_sig:
                            sig_sim = float(signature_similarity(
                                np.asarray(curr_sig, dtype=np.float32),
                                np.asarray(first_sig, dtype=np.float32),
                            ))
                        # If slot 1 track vanished AND new track is in the same spot (or visually indistinguishable),
                        # treat as ByteTrack ID churn on the SAME physical basket and re-link pending_first.
                        if not both_visible and (same_spot or (sig_sim is not None and sig_sim >= IDENTITY_MATCH_THRESHOLD)):
                            existing_holder = db.scalar(
                                select(Method2Z1PendingBasket).where(
                                    Method2Z1PendingBasket.temp_track_id == track_ref,
                                    Method2Z1PendingBasket.id != pending_first.id,
                                )
                            )
                            new_meta = dict(first_meta)
                            if existing_holder is None:
                                pending_first.temp_track_id = track_ref
                            else:
                                # Preserve the UNIQUE constraint & historical row — record alias without colliding.
                                aliases = list(new_meta.get("relinked_track_ids") or [])
                                if track_ref not in aliases:
                                    aliases.append(track_ref)
                                new_meta["relinked_track_ids"] = aliases[-20:]
                                new_meta["relink_collision_avoided"] = True
                            pending_first.last_seen_at = at
                            pending_first.confidence = float(detection["confidence"])
                            if curr_bbox:
                                new_meta["bbox"] = list(curr_bbox)
                            if curr_sig:
                                new_meta["signature"] = list(curr_sig)
                            new_meta["relinked_from_churn"] = True
                            pending_first.metadata_json = new_meta
                            db.flush()
                            waiting_event = {
                                "type": "global_live",
                                "event": "z1_first_basket_relinked",
                                "camera_id": camera_id,
                                "zone_id": "Z1",
                                "temp_track_id": pending_first.temp_track_id,
                                "relinked_alias": track_ref,
                                "original_entry_at": pending_first.original_entry_at.isoformat(),
                                "status": pending_first.status,
                            }
                        elif not both_visible and not first_bbox:
                            # Insufficient evidence to distinguish physical baskets -> HOLD (never force pair creation)
                            waiting_event = {
                                "type": "global_live",
                                "event": "z1_second_basket_hold",
                                "camera_id": camera_id,
                                "zone_id": "Z1",
                                "temp_track_id": track_ref,
                                "reason": "Slot 1 not simultaneously visible and no reference bbox to distinguish baskets.",
                            }
                        else:
                            # SECOND DISTINCT BASKET CONFIRMED: atomically create 1 Batch + 2 permanent Basket IDs
                            t1 = pending_first.original_entry_at
                            batch_id = self._persistence.create_batch(db, t1)
                            state1 = {
                                "basket_no": 1,
                                "visited_zones": ["Z1"],
                                "route": [],
                                "required_process_zones": [],
                                "basket_state": "loaded_basket",
                                "required_process_complete": False,
                                "zone_config_versions": {"Z1": first_meta.get("zone_config_version")},
                            }
                            b1_pk, b1_id = self._persistence.create_coordinated_basket(
                                db, t1, pending_first.camera_id, "Z1",
                                float(pending_first.confidence or 0.0),
                                batch_id, 1, state1,
                                {"temp_track_id": pending_first.temp_track_id, "source": "method2_deferred_z1"},
                            )
                            self._insert_visit(db, b1_pk, pending_first.camera_id, "Z1", 1, t1, {"temp_track_id": pending_first.temp_track_id})
                            self._insert_event(
                                db, b1_pk, f"ZONE_ENTER:{b1_id}:Z1:1", "ZONE_ENTER",
                                pending_first.camera_id, "Z1", t1,
                                {"previous_zone": None, "current_zone": "Z1", "temp_track_id": pending_first.temp_track_id},
                            )
                            self._confirm_link(db, b1_pk, pending_first.camera_id, pending_first.temp_track_id, t1, {"confidence": float(pending_first.confidence or 0.0)})

                            state2 = {
                                "basket_no": 2,
                                "visited_zones": ["Z1"],
                                "route": [],
                                "required_process_zones": [],
                                "basket_state": detection.get("class_name"),
                                "required_process_complete": False,
                                "zone_config_versions": {"Z1": detection.get("zone_config_version")},
                            }
                            self._remember_detection(state2, detection)
                            basket_pk, basket_id = self._persistence.create_coordinated_basket(
                                db, at, camera_id, "Z1", float(detection["confidence"]),
                                batch_id, 2, state2, self._public_evidence(detection),
                            )
                            self._insert_visit(db, basket_pk, camera_id, "Z1", 1, at, detection)
                            self._insert_event(
                                db, basket_pk, f"ZONE_ENTER:{basket_id}:Z1:1", "ZONE_ENTER",
                                camera_id, "Z1", at,
                                {**detection, "previous_zone": None, "current_zone": "Z1"},
                            )
                            db.flush()
                            detection["basket_id"] = basket_id
                            detection["batch_id"] = batch_id
                            self._confirm_link(db, basket_pk, camera_id, track_ref, at, detection)
                            # PLAN 1 (HIGH Defect 1): Do NOT swallow exceptions!
                            # Re-raising rolls back the entire session_scope() transaction atomically:
                            # 1 Batch + 2 Baskets + 2 Memberships + Routes + Queues commit/rollback together.
                            try:
                                confirm_z1_pair_and_create_batch(
                                    db,
                                    first_temp_track_id=pending_first.temp_track_id,
                                    second_temp_track_id=track_ref,
                                    batch_id=batch_id,
                                    basket1_id=b1_id,
                                    basket2_id=basket_id,
                                    second_entry_at=at,
                                )
                            except Exception:
                                logger.exception(
                                    "Method 2 deferred pair confirmation failed; rolling back batch=%s b1=%s b2=%s",
                                    batch_id, b1_id, basket_id,
                                )
                                raise
                            created_event = {
                                "type": "global_live",
                                "event": "basket_created",
                                "basket_id": basket_id,
                                "batch_id": batch_id,
                                "slot1_basket_id": b1_id,
                                "camera_id": camera_id,
                                "zone_id": "Z1",
                            }
                            self._diag_once(
                                camera_id, track_ref, "Z1_METHOD2", "z1_pair_confirmed_batch_created",
                                zone_id="Z1", detection=detection,
                                extra=f"batch_id={batch_id} b1={b1_id} b2={basket_id}",
                            )
        if waiting_event:
            hub.publish(waiting_event)
        if review_event:
            hub.publish(review_event)
        if identity_event:
            hub.publish(identity_event)
        if created_event:
            hub.publish({"type": "global_live", "event": "zone_transition",
                         "basket_id": created_event["basket_id"], "camera_id": camera_id,
                         "from_zone": None, "to_zone": "Z1", "timestamp": at.isoformat()})
            hub.publish(created_event)
        return basket_pk

    def _next_z1_slot(self, db, occupying: list[GlobalBasket],
                      at: datetime) -> tuple[int, str]:
        for first in occupying:
            membership = db.scalar(
                select(GlobalLiveBatchMembership).where(
                    GlobalLiveBatchMembership.global_basket_id == first.id
                )
            )
            batch = db.get(GlobalLiveBatch, first.batch_id) if first.batch_id else None
            if (
                membership is None
                or membership.slot != 1
                or batch is None
                or batch.status != "FORMING"
            ):
                continue
            members = list(db.scalars(
                select(GlobalLiveBatchMembership).where(
                    GlobalLiveBatchMembership.batch_id == first.batch_id
                )
            ))
            if len(members) == 1:
                return 2, first.batch_id
        return 1, self._persistence.create_batch(db, at)

    def _resolve_or_hold(self, camera_id: str, track_ref: str, detection: dict,
                         zone_id: str, at: datetime) -> int | None:
        review_event = None
        matched_id = None
        with self._lock, session_scope() as db:
            baskets = list(db.scalars(
                select(GlobalBasket).where(GlobalBasket.status == "ACTIVE")
            ))
            open_visits = set(db.execute(
                select(GlobalZoneVisit.global_basket_id, GlobalZoneVisit.zone_id).where(
                    GlobalZoneVisit.exit_at.is_(None)
                )
            ).all())
            active_visit_basket_ids = {
                basket.id for basket in baskets
                if basket.current_zone is not None and (basket.id, basket.current_zone) in open_visits
            }
            possible = [
                basket for basket in baskets
                if self._identity_handoff_possible(
                    basket, zone_id, at, active_visit_basket_ids=active_visit_basket_ids
                )
            ]
            candidates = [
                basket for basket in possible
                if self._transition_allowed(db, basket, zone_id, at=at, check_only=True)
                and basket.tracking_status not in {"IDENTITY_HOLD", "LIFO_HOLD"}
            ]
            pending_review = self._pending_identity_review(
                db, camera_id, track_ref, zone_id
            )
            matched, how = None, "unique appearance match"
            if not pending_review:
                matched = self._sequence_match(candidates, active_visit_basket_ids, at)
                if matched is not None:
                    how = "unique process sequence (only basket in transit)"
                else:
                    matched = self._best_identity_match(
                        candidates, detection, at,
                        active_visit_basket_ids=active_visit_basket_ids,
                    )
            if matched is not None:
                state = dict(matched.process_state or {})
                self._remember_detection(state, detection)
                matched.process_state = state
                matched.review_required = False
                matched.review_reason = None
                matched.tracking_status = "TRACKING"
                detection["basket_id"] = matched.basket_id
                detection["batch_id"] = matched.batch_id
                self._confirm_link(db, matched.id, camera_id, track_ref, at, detection)
                self._insert_event(
                    db, matched.id,
                    f"IDENTITY_LINK:{camera_id}:{_safe_key(track_ref)}",
                    "IDENTITY_LINK_CONFIRMED", camera_id, zone_id, at,
                    {"tracker": track_ref, "resolution": how, **detection},
                )
                matched_id = matched.id
                self._diag_once(
                    camera_id, track_ref, "CROSS_CAM_ID", "matched",
                    zone_id=zone_id, detection=detection,
                    extra=f"basket_id={matched.basket_id} batch_id={matched.batch_id} how={how}",
                )
            elif candidates or pending_review:
                self._diag_once(
                    camera_id, track_ref, "CROSS_CAM_ID", "hold_ambiguous_identity",
                    zone_id=zone_id, detection=detection,
                    extra=f"candidates={','.join(b.basket_id for b in candidates)}",
                )
                review_event = self._review(
                    db,
                    camera_id,
                    track_ref,
                    zone_id,
                    "AMBIGUOUS_IDENTITY",
                    candidates,
                    "No unique eligible basket identity match was found.",
                    at,
                    {"camera_id": camera_id, "tracker": track_ref, "zone_id": zone_id,
                     "detection": detection},
                )
            else:
                self._diag_once(
                    camera_id, track_ref, "CROSS_CAM_ID", "no_eligible_candidates",
                    zone_id=zone_id, detection=detection,
                    extra=f"active_baskets={len(baskets)} possible={len(possible)}",
                )
        if review_event:
            hub.publish(review_event)
        return matched_id

    # ===== SEQUENCE: ore colour baskets-ku process order dhaan proof =====
    @staticmethod
    def _sequence_match(candidates, active_visit_basket_ids: set[int], at: datetime):
        """Pick a basket only when exactly ONE eligible basket has left its tank
        and every other eligible basket is still being seen inside its own tank."""
        # Caption: current_zone None = exit confirm aana basket mattum
        in_transit = [b for b in candidates
                      if b.id not in active_visit_basket_ids and b.current_zone is None]
        others = [b for b in candidates if b.id in active_visit_basket_ids]
        if len(in_transit) != 1:
            return None
        if any(b.last_seen_at is None
               or (at - b.last_seen_at).total_seconds() > STILL_IN_TANK_SECONDS
               for b in others):
            return None
        return in_transit[0]

    @staticmethod
    def _identity_handoff_possible(
        basket: GlobalBasket,
        zone_id: str,
        at: datetime,
        active_visit_basket_ids: set[int] | None = None,
    ) -> bool:
        if basket.last_seen_at is None:
            return False
        gap = (at - basket.last_seen_at).total_seconds()
        has_active_visit = (
            getattr(basket, "id", None) in active_visit_basket_ids
            if active_visit_basket_ids is not None
            else getattr(basket, "current_zone", None) is not None
        )
        max_gap = (
            GlobalLiveCoordinator._tank_dwell_handoff_max_seconds()
            if has_active_visit
            else IDENTITY_HANDOFF_MAX_SECONDS
        )
        if gap < 0 or gap > max_gap:
            return False
        state = basket.process_state or {}
        visited = set(state.get("visited_zones") or [])
        if zone_id in {"Z2", "Z3"}:
            return (
                zone_id not in visited
                and basket.current_zone in {"Z1", None}
                and basket.batch_id is not None
            )
        if zone_id not in PROCESS_ZONES or not ({"Z2", "Z3"} & visited):
            return False
        if basket.current_zone not in {None, "Z2", "Z3", "Z4", "Z5", "Z6", "Z7"}:
            return False
        required_zones = set(state.get("required_process_zones") or [])
        if required_zones:
            return zone_id in required_zones
        return auto_route_allows(zone_id, visited)

    @staticmethod
    def _remember_detection(state: dict, detection: dict) -> None:
        signature = detection.get("_identity_signature")
        if signature is not None:
            state["_identity_signature"] = [float(value) for value in signature]
        bbox = detection.get("bbox")
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            state["_last_bbox"] = [float(v) for v in bbox]
        if detection.get("confidence") is not None:
            state["_last_confidence"] = float(detection["confidence"])

    @staticmethod
    def _public_evidence(value):
        if isinstance(value, dict):
            return {
                key: GlobalLiveCoordinator._public_evidence(item)
                for key, item in value.items()
                if not key.startswith("_")
            }
        if isinstance(value, list):
            return [GlobalLiveCoordinator._public_evidence(item) for item in value]
        return value

    @staticmethod
    def _mark_identity_hold(candidates: list[GlobalBasket], reason: str) -> None:
        for basket in candidates:
            if basket.tracking_status != "IDENTITY_HOLD":
                state = dict(basket.process_state or {})
                state["_identity_hold_previous_status"] = basket.tracking_status
                basket.process_state = state
            basket.tracking_status = "IDENTITY_HOLD"
            basket.review_required = True
            basket.review_reason = reason

    @staticmethod
    def _best_identity_match(
        candidates: list[GlobalBasket],
        detection: dict,
        at: datetime,
        active_visit_basket_ids: set[int] | None = None,
    ) -> GlobalBasket | None:
        current = detection.get("_identity_signature")
        if not isinstance(current, (list, tuple)) or not current:
            return None
        current_signature = np.asarray(current, dtype=np.float32)
        if current_signature.ndim != 1 or not np.isfinite(current_signature).all():
            return None
        scored = []
        for basket in candidates:
            gap = (at - basket.last_seen_at).total_seconds() if basket.last_seen_at else 0
            has_active_visit = (
                getattr(basket, "id", None) in active_visit_basket_ids
                if active_visit_basket_ids is not None
                else getattr(basket, "current_zone", None) is not None
            )
            max_gap = (
                GlobalLiveCoordinator._tank_dwell_handoff_max_seconds()
                if has_active_visit
                else IDENTITY_HANDOFF_MAX_SECONDS
            )
            if gap < 0 or gap > max_gap:
                continue
            previous = (basket.process_state or {}).get("_identity_signature")
            if not isinstance(previous, (list, tuple)) or not previous:
                continue
            try:
                previous_signature = np.asarray(previous, dtype=np.float32)
                if (
                    previous_signature.shape != current_signature.shape
                    or not np.isfinite(previous_signature).all()
                ):
                    continue
                score = signature_similarity(previous_signature, current_signature)
                prev_bbox = (basket.process_state or {}).get("_last_bbox")
                curr_bbox = detection.get("bbox")
                if (
                    isinstance(prev_bbox, (list, tuple)) and len(prev_bbox) == 4
                    and isinstance(curr_bbox, (list, tuple)) and len(curr_bbox) == 4
                ):
                    area_p = max(1.0, (prev_bbox[2] - prev_bbox[0]) * (prev_bbox[3] - prev_bbox[1]))
                    area_c = max(1.0, (curr_bbox[2] - curr_bbox[0]) * (curr_bbox[3] - curr_bbox[1]))
                    dim_sim = min(area_p, area_c) / max(area_p, area_c)
                    if dim_sim < 0.25:
                        continue
                    score = 0.90 * score + 0.10 * dim_sim
            except (TypeError, ValueError):
                continue
            scored.append((score, basket))
        scored.sort(key=lambda item: item[0], reverse=True)
        if not scored or scored[0][0] < IDENTITY_MATCH_THRESHOLD:
            return None
        if len(scored) > 1 and scored[0][0] - scored[1][0] < IDENTITY_MATCH_MARGIN:
            return None
        return scored[0][1]

    # ===== SAME SPOT: nagaraadha basket-ku pazhaya ID-ye =====
    @staticmethod
    def _same_spot_match(candidates, detection: dict, at: datetime):
        """Relink only when exactly ONE recently seen basket was at this position."""
        box = detection.get("bbox")
        if not box:
            return None
        hits = []
        for basket in candidates:
            last_box = (basket.process_state or {}).get("_last_bbox")
            if not last_box or basket.last_seen_at is None:
                continue
            gap = (at - basket.last_seen_at).total_seconds()
            if 0 <= gap <= SAME_SPOT_MAX_SECONDS and iou(last_box, box) >= SAME_SPOT_IOU:
                hits.append(basket)
        return hits[0] if len(hits) == 1 else None

    @staticmethod
    def _clearly_distinct(candidates: list[GlobalBasket],
                          detection: dict) -> bool:
        current = detection.get("_identity_signature")
        if not isinstance(current, (list, tuple)) or not current:
            return False
        current_signature = np.asarray(current, dtype=np.float32)
        if current_signature.ndim != 1 or not np.isfinite(current_signature).all():
            return False
        scores = []
        for basket in candidates:
            previous = (basket.process_state or {}).get("_identity_signature")
            if not isinstance(previous, (list, tuple)) or not previous:
                return False
            try:
                previous_signature = np.asarray(previous, dtype=np.float32)
                if (
                    previous_signature.shape != current_signature.shape
                    or not np.isfinite(previous_signature).all()
                ):
                    return False
                scores.append(signature_similarity(previous_signature, current_signature))
            except (TypeError, ValueError):
                return False
        return bool(scores) and max(scores) < IDENTITY_DISTINCT_THRESHOLD

    def _transition_allowed(self, db, basket: GlobalBasket, zone_id: str,
                            at: datetime | None = None,
                            check_only: bool = False) -> bool:
        state = basket.process_state or {}
        visited = set(state.get("visited_zones", []))
        current = basket.current_zone
        required_zones = set(state.get("required_process_zones") or [])
        if (
            basket.tracking_status in {"IDENTITY_HOLD", "LIFO_HOLD"}
            or state.get("z1_lifo_violation")
        ):
            return False
        if zone_id in {"Z2", "Z3"}:
            if zone_id in visited or current not in {"Z1", None}:
                return False
            membership = db.scalar(
                select(GlobalLiveBatchMembership).where(
                    GlobalLiveBatchMembership.global_basket_id == basket.id
                )
            )
            if membership is None:
                return False
            batch = db.get(GlobalLiveBatch, membership.batch_id)
            if batch is None or batch.status != "FORMED":
                return False
            members = list(db.scalars(
                select(GlobalLiveBatchMembership).where(
                    GlobalLiveBatchMembership.batch_id == membership.batch_id
                )
            ))
            if (
                len(members) != 2
                or {member.slot for member in members} != {1, 2}
            ):
                return False
            expected = "Z2" if membership.slot == 2 else "Z3"
            if zone_id != expected:
                return False
            if zone_id == "Z3":
                slot_two_id = self._valid_slot_two_id(db, basket)
                if (
                    slot_two_id is None
                    or self._z1_lifo_assessment(
                        db, basket.id, slot_two_id, at
                    ) != "PROVEN"
                ):
                    return False
            return self._capacity_available(db, basket.id, zone_id)
        if zone_id not in PROCESS_ZONES:
            return False
        if not ({"Z2", "Z3"} & visited):
            return False
        # Manual route set panniyirundha adha follow; illana automatic Cold -> Hot
        if required_zones:
            if zone_id not in required_zones:
                return False
        elif not auto_route_allows(zone_id, visited):
            return False
        if current not in {None, "Z2", "Z3", "Z4", "Z5", "Z6", "Z7"}:
            return False
        return self._zone_available(zone_id) and self._capacity_available(
            db, basket.id, zone_id
        )

    def _zone_available(self, zone_id: str) -> bool:
        self._load_availability()
        with self._lock:
            configured = self._availability.get(zone_id)
        if configured:
            return configured["status"] == "AVAILABLE"
        camera_id = {"Z4": "CAM-03", "Z5": "CAM-04", "Z6": "CAM-05", "Z7": "CAM-05"}[zone_id]
        status = camera_stream_manager.status(camera_id).get("status")
        return status in {"ONLINE", "CONNECTED"}

    def set_zone_availability(self, zone_id: str, status: str, reason: str, username: str):
        if zone_id not in {"Z4", "Z5", "Z6", "Z7"}:
            raise ValueError("Availability can only be changed for the cold/hot water stages")
        if status not in {"AVAILABLE", "UNAVAILABLE", "CLEANING", "MAINTENANCE"}:
            raise ValueError("status must be AVAILABLE, UNAVAILABLE, CLEANING, or MAINTENANCE")
        self._load_availability()
        updated_at = utc_now()
        item = {
            "zone_id": zone_id,
            "status": status,
            "reason": reason.strip(),
            "updated_by": username,
            "updated_at": updated_at.isoformat(),
        }
        with self._lock:
            with session_scope() as db:
                row = db.get(GlobalLiveZoneAvailability, zone_id)
                if row is None:
                    row = GlobalLiveZoneAvailability(zone_id=zone_id)
                    db.add(row)
                row.status = status
                row.reason = item["reason"]
                row.updated_by = username
                row.updated_at = updated_at
                db.add(GlobalLiveZoneAvailabilityHistory(
                    zone_id=zone_id,
                    status=status,
                    reason=item["reason"],
                    updated_by=username,
                    updated_at=updated_at,
                ))
            self._availability[zone_id] = item
            self._availability_loaded = True
        hub.publish({"type": "global_live", "event": "zone_availability", **item})
        return item

    def set_zone_capacity(self, zone_id: str, capacity: int, username: str) -> dict:
        if zone_id not in PROCESS_ZONES:
            raise ValueError("Capacity can only be configured for process tanks Z4-Z7.")
        factory_capacity = int(ZONE_DEFINITIONS[zone_id]["capacity"])
        if isinstance(capacity, bool) or not isinstance(capacity, int):
            raise ValueError("capacity must match the factory-defined capacity.")
        if capacity != factory_capacity:
            raise ValueError(
                f"{zone_id} has a factory-defined capacity of {factory_capacity}."
            )
        result = {
            "zone_id": zone_id,
            "capacity": factory_capacity,
            "occupancy": sum(
                row["occupancy"] for row in self.availability_snapshot()
                if row["zone_id"] == zone_id
            ),
            "capacity_configured": True,
            "updated_by": None,
            "updated_at": None,
        }
        return result

    def set_basket_route(self, basket_id: str, required_zones: list[str],
                         username: str) -> dict:
        zones = list(dict.fromkeys(required_zones))
        if any(zone not in PROCESS_ZONES for zone in zones):
            raise ValueError("Required process zones must be selected from Z4-Z7.")
        with self._lock, session_scope() as db:
            basket = db.scalar(
                select(GlobalBasket).where(GlobalBasket.basket_id == basket_id)
            )
            if basket is None:
                raise ValueError("Global LIVE basket not found.")
            if basket.status != "ACTIVE":
                raise ValueError("A completed basket route cannot be changed.")
            state = dict(basket.process_state or {})
            unavailable_zones = [
                zone for zone in zones if not self._zone_available(zone)
            ]
            if unavailable_zones:
                raise ValueError(
                    "Unavailable process tanks cannot be selected for a basket route: "
                    + ", ".join(sorted(unavailable_zones))
                )
            visited = set(state.get("visited_zones", []))
            if basket.current_zone not in {"Z1", "Z2", "Z3", None} or visited & PROCESS_ZONES:
                raise ValueError(
                    "The route can only be configured before the basket enters a process tank."
                )
            state["required_process_zones"] = zones
            state["required_process_complete"] = False
            basket.process_state = state
            at = utc_now()
            self._insert_event(
                db,
                basket.id,
                f"ROUTE_CONFIGURED:{basket.basket_id}:{at.isoformat(timespec='microseconds')}",
                "ROUTE_CONFIGURED",
                basket.current_camera_id or "",
                basket.current_zone,
                at,
                {"required_process_zones": zones, "updated_by": username},
            )
            return {
                "basket_id": basket.basket_id,
                "batch_id": basket.batch_id,
                "required_process_zones": zones,
                "required_process_complete": False,
            }

    def availability_snapshot(self) -> list[dict]:
        self._load_availability()
        rows = []
        with session_scope() as db:
            occupied = {
                zone_id: []
                for zone_id in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7")
            }
            active_baskets = db.execute(
                select(GlobalBasket.current_zone, GlobalBasket.basket_id).where(
                    GlobalBasket.status == "ACTIVE",
                    GlobalBasket.current_zone.is_not(None),
                )
            )
            for zone_id, basket_id in active_baskets:
                if zone_id in occupied:
                    occupied[zone_id].append(basket_id)

        for zone_id in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7"):
            with self._lock:
                override = self._availability.get(zone_id)
            basket_ids = occupied[zone_id]
            capacity = int(ZONE_DEFINITIONS[zone_id]["capacity"])
            occupancy = len(basket_ids)

            if zone_id in {"Z1", "Z2", "Z3"}:
                status = "OCCUPIED" if capacity is not None and occupancy >= capacity else "AVAILABLE"
                operational_status = "ACTIVE"
                cleaning_status = "NOT_CLEANING"
                maintenance_status = "NO_MAINTENANCE"
                reason = None
                data_source = "factory_rules"
                updated_at = None
            else:
                operator_status = override["status"] if override else None
                if operator_status in {"CLEANING", "MAINTENANCE", "UNAVAILABLE"}:
                    status = operator_status
                elif capacity is not None and occupancy >= capacity:
                    status = "OCCUPIED"
                elif operator_status == "AVAILABLE":
                    status = "AVAILABLE"
                else:
                    status = "AVAILABLE" if self._zone_available(zone_id) else "UNAVAILABLE"
                operational_status = status
                cleaning_status = "CLEANING" if status == "CLEANING" else "NOT_CLEANING"
                maintenance_status = "MAINTENANCE" if status == "MAINTENANCE" else "NO_MAINTENANCE"
                reason = override.get("reason", "").strip() if override and override.get("reason", "") else None
                if status == "CLEANING" and not reason:
                    reason = "Cleaning reason not recorded"
                if status == "MAINTENANCE" and not reason:
                    reason = "Maintenance reason not recorded"
                data_source = "operator_override" if override else "camera_health"
                updated_at = override.get("updated_at") if override else None

            rows.append({
                "zone_id": zone_id,
                "status": status,
                "operational_status": operational_status,
                "cleaning_status": cleaning_status,
                "maintenance_status": maintenance_status,
                "reason": reason,
                "occupancy": occupancy,
                "capacity": capacity,
                "capacity_configured": capacity is not None,
                "basket_ids": basket_ids,
                "updated_by": override.get("updated_by") if override else None,
                "updated_at": updated_at,
                "data_source": data_source,
            })
        return rows

    def _load_availability(self) -> None:
        with self._lock:
            if self._availability_loaded:
                return
            with session_scope() as db:
                saved = list(db.scalars(select(GlobalLiveZoneAvailability)))
            self._availability = {
                row.zone_id: {
                    "zone_id": row.zone_id,
                    "status": row.status,
                    "reason": row.reason,
                    "updated_by": row.updated_by,
                    "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                }
                for row in saved
            }
            self._availability_loaded = True

    @staticmethod
    def _zone_capacity(db, zone_id: str) -> int | None:
        capacity = ZONE_DEFINITIONS.get(zone_id, {}).get("capacity")
        return int(capacity) if capacity is not None else None

    @classmethod
    def _capacity_available(cls, db, basket_pk: int, zone_id: str) -> bool:
        capacity = cls._zone_capacity(db, zone_id)
        if capacity is None:
            return False
        occupied = db.scalar(select(func.count()).select_from(GlobalBasket).where(
            GlobalBasket.current_zone == zone_id,
            GlobalBasket.status == "ACTIVE",
            GlobalBasket.id != basket_pk,
        )) or 0
        return occupied < capacity

    @staticmethod
    def _valid_slot_two_id(db, basket: GlobalBasket) -> int | None:
        slot_one = db.scalar(
            select(GlobalLiveBatchMembership).where(
                GlobalLiveBatchMembership.global_basket_id == basket.id,
                GlobalLiveBatchMembership.slot == 1,
            )
        )
        batch = db.get(GlobalLiveBatch, slot_one.batch_id) if slot_one else None
        if batch is None or batch.status != "FORMED":
            return None
        members = list(db.scalars(
            select(GlobalLiveBatchMembership).where(
                GlobalLiveBatchMembership.batch_id == batch.batch_id
            )
        ))
        if len(members) != 2 or {member.slot for member in members} != {1, 2}:
            return None
        slot_two = next(member for member in members if member.slot == 2)
        return slot_two.global_basket_id

    @staticmethod
    def _latest_z1_visit(db, basket_pk: int) -> GlobalZoneVisit | None:
        return db.scalar(
            select(GlobalZoneVisit)
            .where(
                GlobalZoneVisit.global_basket_id == basket_pk,
                GlobalZoneVisit.zone_id == "Z1",
            )
            .order_by(GlobalZoneVisit.entry_at.desc(), GlobalZoneVisit.visit_no.desc())
            .limit(1)
        )

    def _z1_lifo_assessment(
        self,
        db,
        slot_one_id: int,
        slot_two_id: int,
        slot_one_exit_at: datetime | None,
    ) -> str:
        slot_one_visit = self._latest_z1_visit(db, slot_one_id)
        slot_two_visit = self._latest_z1_visit(db, slot_two_id)
        if (
            slot_one_visit is None
            or slot_two_visit is None
            or slot_one_visit.entry_at is None
            or slot_two_visit.entry_at is None
            or "Z1" not in CAMERA_ZONE_MAP.get(slot_one_visit.camera_id, [])
            or "Z1" not in CAMERA_ZONE_MAP.get(slot_two_visit.camera_id, [])
            or slot_one_visit.entry_at >= slot_two_visit.entry_at
        ):
            return "UNVERIFIED"
        if (
            slot_one_visit.exit_at is not None
            and slot_one_visit.exit_at < slot_one_visit.entry_at
        ):
            return "UNVERIFIED"
        if slot_two_visit.exit_at is not None and slot_two_visit.exit_at < slot_two_visit.entry_at:
            return "UNVERIFIED"
        if (
            slot_one_exit_at is not None
            and slot_one_exit_at < slot_one_visit.entry_at
        ):
            return "UNVERIFIED"
        if (
            slot_one_visit.exit_at is not None
            and slot_one_exit_at is not None
            and slot_one_exit_at < slot_one_visit.exit_at
        ):
            return "UNVERIFIED"
        first_exit = slot_one_visit.exit_at or slot_one_exit_at
        if first_exit is None:
            return "UNVERIFIED"
        if slot_two_visit.exit_at is None or slot_two_visit.exit_at >= first_exit:
            return "VIOLATION"
        return "PROVEN"

    def _latch_lifo_violation(
        self,
        db,
        basket: GlobalBasket,
        camera_id: str,
        at: datetime,
        detection: dict,
    ) -> dict | None:
        state = dict(basket.process_state or {})
        if state.get("z1_lifo_violation"):
            return None
        visit_no = self._visit_no(db, basket.id, "Z1")
        violation = {
            "observed_at": at.isoformat(),
            "visit_no": visit_no,
            "reason": "Slot 1 attempted to exit Z1 before slot 2's persisted Z1 exit.",
        }
        state["z1_lifo_violation"] = violation
        basket.process_state = state
        basket.tracking_status = "LIFO_HOLD"
        basket.review_required = False
        basket.review_reason = violation["reason"]
        self._insert_event(
            db,
            basket.id,
            f"Z1_LIFO_VIOLATION:{basket.basket_id}:{visit_no}",
            "Z1_LIFO_VIOLATION",
            camera_id,
            "Z1",
            at,
            {**violation, **detection},
        )
        self._insert_event(
            db,
            basket.id,
            f"VIP_LIFO_ORDER_NOT_SATISFIED:{basket.basket_id}:{visit_no}",
            "VIP_LIFO_ORDER_NOT_SATISFIED",
            camera_id,
            "Z1",
            at,
            {**violation, **detection},
        )
        return {
            "type": "global_live",
            "event": "lifo_violation",
            "basket_id": basket.basket_id,
            "camera_id": camera_id,
            "zone_id": "Z1",
            "tracking_status": "LIFO_HOLD",
            "violation": violation,
        }

    def _enter_zone(self, basket_pk: int, camera_id: str, track_ref: str,
                    detection: dict, zone_id: str, at: datetime):
        with session_scope() as db:
            return self._enter_zone_in_session(
                db, basket_pk, camera_id, track_ref, detection, zone_id, at
            )

    def _enter_zone_in_session(
        self,
        db,
        basket_pk: int,
        camera_id: str,
        track_ref: str,
        detection: dict,
        zone_id: str,
        at: datetime,
    ):
        basket = db.get(GlobalBasket, basket_pk)
        if basket is None or basket.status != "ACTIVE":
            return None
        violation = (basket.process_state or {}).get("z1_lifo_violation")
        if violation:
            basket.tracking_status = "LIFO_HOLD"
            basket.review_required = False
            basket.review_reason = violation.get("reason")
            return None
        if basket.tracking_status in {"IDENTITY_HOLD", "LIFO_HOLD"}:
            basket.last_seen_at = at
            basket.confidence = float(detection["confidence"])
            basket.current_camera_id = camera_id
            return None
        state = dict(basket.process_state or {})
        if basket.current_zone == zone_id:
            basket.last_seen_at = at
            basket.confidence = float(detection["confidence"])
            basket.current_camera_id = camera_id
            basket.tracking_status = "TRACKING"
            self._remember_detection(state, detection)
            basket.process_state = state
            return None
        slot_two_id = (
            self._valid_slot_two_id(db, basket) if zone_id == "Z3" else None
        )
        if slot_two_id is not None:
            lifo_assessment = self._z1_lifo_assessment(
                db, basket.id, slot_two_id, at
            )
            if lifo_assessment == "VIOLATION":
                return self._latch_lifo_violation(db, basket, camera_id, at, detection)
            if lifo_assessment != "PROVEN":
                return self._reject_transition(
                    db, basket, camera_id, zone_id, at, detection
                )
        if not self._transition_allowed(db, basket, zone_id, at=at):
            return self._reject_transition(db, basket, camera_id, zone_id, at, detection)
        # PLAN 2 (HIGH Defect 2): Validation-first Method 2 entry gating (preserves legacy pre-Method-2 batches).
        if zone_id != "Z1" and basket.batch_id:
            from ..database.method2_models import Method2ExpectedRoute
            from .method2_engine import validate_and_activate_zone_entry
            has_m2_route = db.scalar(
                select(Method2ExpectedRoute.id)
                .where(
                    Method2ExpectedRoute.batch_id == basket.batch_id,
                    Method2ExpectedRoute.basket_id == basket.basket_id,
                )
                .limit(1)
            ) is not None
            if has_m2_route:
                m2_res = validate_and_activate_zone_entry(
                    db,
                    zone_id=zone_id,
                    camera_id=camera_id,
                    batch_id=basket.batch_id,
                    basket_id=basket.basket_id,
                    entry_at=at,
                    temp_track_id=track_ref,
                    confidence=float(detection["confidence"]),
                )
                if not m2_res.get("accepted"):
                    return self._reject_transition(db, basket, camera_id, zone_id, at, detection)
        previous = basket.current_zone
        previous_location = previous or state.get("previous_zone")
        if previous:
            self._close_current_visit(db, basket, previous, at, detection)
            self._insert_event(
                db, basket.id, f"ZONE_EXIT:{basket.basket_id}:{previous}:{self._visit_no(db, basket.id, previous)}",
                "ZONE_EXIT", camera_id, previous, at,
                {
                    **detection,
                    "previous_location": previous,
                    "current_location": zone_id,
                },
            )
        visit_no = self._visit_no(db, basket.id, zone_id) + 1
        self._insert_visit(db, basket.id, camera_id, zone_id, visit_no, at, detection)
        visited = list(state.get("visited_zones", []))
        if zone_id not in visited:
            visited.append(zone_id)
        state["visited_zones"] = visited
        route = list(state.get("route", []))
        route.append(zone_id)
        state["route"] = route
        versions = dict(state.get("zone_config_versions", {}))
        versions[zone_id] = detection.get("zone_config_version")
        state["zone_config_versions"] = versions
        state["basket_state"] = detection.get("class_name", state.get("basket_state"))
        state["previous_zone"] = previous_location
        self._remember_detection(state, detection)
        basket.current_zone = zone_id
        basket.current_camera_id = camera_id
        basket.last_seen_at = at
        basket.confidence = float(detection["confidence"])
        basket.tracking_status = "TRACKING"
        basket.process_state = state
        self._insert_event(
            db, basket.id, f"ZONE_ENTER:{basket.basket_id}:{zone_id}:{visit_no}",
            "ZONE_ENTER", camera_id, zone_id, at,
            {
                **detection,
                "previous_location": previous_location,
                "current_location": zone_id,
            },
        )
        return {
            "type": "global_live",
            "event": "zone_transition",
            "basket_id": basket.basket_id,
            "batch_id": basket.batch_id,
            "camera_id": camera_id,
            "from_zone": previous_location,
            "to_zone": zone_id,
            "zone_id": zone_id,
            "visit_no": visit_no,
            "timestamp": at.isoformat(),
        }

    def _exit_current_zone(self, basket_pk: int, camera_id: str,
                           detection: dict, at: datetime):
        with session_scope() as db:
            basket = db.get(GlobalBasket, basket_pk)
            if basket is None or not basket.current_zone:
                return None
            zone_id = basket.current_zone
            violation = (basket.process_state or {}).get("z1_lifo_violation")
            if violation:
                basket.tracking_status = "LIFO_HOLD"
                basket.review_required = False
                basket.review_reason = violation.get("reason")
                return None
            if basket.tracking_status in {"IDENTITY_HOLD", "LIFO_HOLD"}:
                self._record_exit_diagnostic(
                    f"{camera_id}:{basket.basket_id}",
                    "EXIT_REJECTED_IDENTITY_AMBIGUOUS"
                    if basket.tracking_status == "IDENTITY_HOLD"
                    else "EXIT_REJECTED_TRACK_UNCERTAIN",
                    camera_id=camera_id,
                    zone_id=zone_id,
                    basket_id=basket.basket_id,
                    detail=f"Blocked by {basket.tracking_status}",
                )
                return None
            slot_two_id = (
                self._valid_slot_two_id(db, basket) if zone_id == "Z1" else None
            )
            if slot_two_id is not None:
                lifo_assessment = self._z1_lifo_assessment(
                    db, basket.id, slot_two_id, at
                )
                if lifo_assessment == "VIOLATION":
                    event = self._latch_lifo_violation(
                        db, basket, camera_id, at, detection
                    )
                    return [event] if event else None
                if lifo_assessment != "PROVEN":
                    event = self._reject_transition(
                        db, basket, camera_id, zone_id, at, detection
                    )
                    return [event]
            was_active = basket.status == "ACTIVE"
            self._close_current_visit(db, basket, zone_id, at, detection, allow_complete=True)
            visit_no = self._visit_no(db, basket.id, zone_id)
            transition_detail = {
                **detection,
                "previous_location": zone_id,
                "current_location": None,
            }
            self._insert_event(
                db, basket.id, f"ZONE_EXIT:{basket.basket_id}:{zone_id}:{visit_no}",
                "ZONE_EXIT", camera_id, zone_id, at, transition_detail,
            )
            if was_active and basket.status == "COMPLETED":
                self._insert_event(
                    db, basket.id, f"PROCESS_COMPLETED:{basket.basket_id}",
                    "PROCESS_COMPLETED", camera_id, zone_id, at,
                    {"required_process_complete": True},
                )
            state = dict(basket.process_state or {})
            state["previous_zone"] = zone_id
            basket.process_state = state
            basket.current_zone = None
            basket.current_camera_id = camera_id
            basket.last_seen_at = at
            if was_active and basket.status == "COMPLETED":
                self._evaluate_batch_completion(db, basket.batch_id, at)
            # Method 2 bridge: confirm live Z2..Z7 physical exit & advance queue.
            if zone_id != "Z1" and basket.batch_id:
                try:
                    from .method2_engine import confirm_zone_exit
                    confirm_zone_exit(
                        db,
                        zone_id=zone_id,
                        batch_id=basket.batch_id,
                        basket_id=basket.basket_id,
                        exit_at=at,
                    )
                except ValueError:
                    pass  # Basket may not have a Method 2 queue row (e.g. legacy pre-Method-2 batch)
                except Exception:
                    logger.exception(
                        "Method 2 exit sync failed for batch=%s basket=%s zone=%s",
                        basket.batch_id, basket.basket_id, zone_id,
                    )
            event = [{
                "type": "global_live",
                "event": "zone_exit",
                "basket_id": basket.basket_id,
                "batch_id": basket.batch_id,
                "camera_id": camera_id,
                "zone_id": zone_id,
                "visit_no": visit_no,
                "timestamp": at.isoformat(),
            }]
            if was_active and basket.status == "COMPLETED":
                event.append({
                    "type": "global_live",
                    "event": "process_completed",
                    "basket_id": basket.basket_id,
                    "camera_id": camera_id,
                    "zone_id": zone_id,
                    "timestamp": at.isoformat(),
                })
            return event

    def _reject_transition(self, db, basket: GlobalBasket, camera_id: str,
                           zone_id: str, at: datetime, detection: dict):
        event_key = f"REJECT:{basket.basket_id}:{zone_id}:{int(at.timestamp())}"
        self._insert_event(
            db, basket.id, event_key, "TRANSITION_REJECTED", camera_id,
            zone_id, at, {"reason": "Factory route, LIFO order, or capacity validation failed", **detection},
        )
        if not self._capacity_available(db, basket.id, zone_id):
            self._insert_event(
                db, basket.id, f"TARGET_ZONE_FULL:{basket.basket_id}:{zone_id}:{int(at.timestamp())}",
                "TARGET_ZONE_FULL", camera_id, zone_id, at,
                {"reason": f"Target zone {zone_id} is at capacity", **detection},
            )
        else:
            self._insert_event(
                db, basket.id, f"INVALID_ROUTE:{basket.basket_id}:{zone_id}:{int(at.timestamp())}",
                "INVALID_ROUTE_TRANSITION", camera_id, zone_id, at,
                {"reason": f"Invalid route transition from {basket.current_zone} to {zone_id}", **detection},
            )
        return {
            "type": "global_live",
            "event": "transition_rejected",
            "basket_id": basket.basket_id,
            "camera_id": camera_id,
            "zone_id": zone_id,
            "timestamp": at.isoformat(),
        }

    def resolve_review(self, review_id: int, basket_id: str | None, accepted: bool):
        with self._lock:
            return self._resolve_review(review_id, basket_id, accepted)

    def _resolve_review(self, review_id: int, basket_id: str | None, accepted: bool):
        self._anchor.clear()     # operator decision: learn appearances again
        self._crossed.clear()
        at = utc_now()
        emitted = []
        failure = None
        with session_scope() as db:
            review = db.get(GlobalIdentityReview, review_id)
            if review is None:
                return None
            if review.status != "PENDING":
                raise ValueError("Identity review is already resolved")
            if accepted and review.review_type == "CAPACITY_REJECTION":
                raise ValueError("A capacity rejection cannot be converted into a basket")
            resolution = dict(review.resolution or {})
            selected = None
            if accepted:
                candidate = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == basket_id))
                if candidate is None:
                    raise ValueError("Selected basket does not exist")
                if candidate.status != "ACTIVE":
                    raise ValueError("Selected basket is not active")
                if basket_id not in (review.candidate_basket_ids or []):
                    raise ValueError("Selected basket is not one of the review candidates")
                camera_id = review.evidence.get("camera_id")
                track_ref = review.evidence.get("tracker")
                zone_id = review.evidence.get("zone_id")
                if not camera_id or not track_ref:
                    raise ValueError("Review does not contain a resolvable tracker reference")
                pending_reviews = list(db.scalars(
                    select(GlobalIdentityReview).where(
                        GlobalIdentityReview.status == "PENDING",
                        GlobalIdentityReview.id != review.id,
                    )
                ))
                other_pending_reviews = [
                    pending for pending in pending_reviews
                    if candidate.basket_id in (pending.candidate_basket_ids or [])
                ]
                if (
                    candidate.tracking_status == "LIFO_HOLD"
                    or (candidate.process_state or {}).get("z1_lifo_violation")
                ):
                    raise ValueError("Selected basket is held for a Z1 LIFO violation")
                if zone_id and candidate.current_zone != zone_id and not other_pending_reviews:
                    slot_two_id = (
                        self._valid_slot_two_id(db, candidate)
                        if zone_id == "Z3" else None
                    )
                    lifo_assessment = (
                        self._z1_lifo_assessment(
                            db, candidate.id, slot_two_id, at
                        )
                        if slot_two_id is not None else "UNVERIFIED"
                    )
                    if lifo_assessment == "VIOLATION":
                        violation_event = self._latch_lifo_violation(
                            db, candidate, camera_id, at,
                            review.evidence.get("detection") or review.evidence,
                        )
                        if violation_event:
                            emitted.append(violation_event)
                        failure = "Selected basket is held because Z1 exit order is not proven"
                    else:
                        if zone_id == "Z3" and lifo_assessment != "PROVEN":
                            raise ValueError(
                                "Selected basket's persisted Z1 visits do not prove the required exit order"
                            )
                        previous_status = candidate.tracking_status
                        if previous_status == "IDENTITY_HOLD":
                            candidate.tracking_status = "TRACKING"
                        if not self._transition_allowed(db, candidate, zone_id, at=at):
                            candidate.tracking_status = previous_status
                            raise ValueError(
                                "Selected basket is no longer eligible for this zone transition"
                            )
                if failure is None:
                    self._confirm_link(
                        db, candidate.id, camera_id, track_ref, at, review.evidence
                    )
                    self._insert_event(
                        db, candidate.id, f"IDENTITY_REVIEW_CONFIRMED:{review.id}",
                        "IDENTITY_LINK_CONFIRMED", camera_id,
                        zone_id, at,
                        {"review_id": review.id, "tracker": track_ref, "manual": True},
                    )
                    candidate.current_camera_id = camera_id
                    candidate.last_seen_at = at
                    resolution.update({"basket_id": basket_id, "action": "CONFIRMED"})
                    detection = dict(review.evidence.get("detection") or {})
                    if detection:
                        detection["basket_id"] = candidate.basket_id
                        if not other_pending_reviews and zone_id:
                            follow_up_event = self._enter_zone_in_session(
                                db, candidate.id, camera_id, track_ref,
                                detection, zone_id, at,
                            )
                            if follow_up_event and follow_up_event.get("event") == "transition_rejected":
                                raise ValueError(
                                    "Selected basket is no longer eligible for this zone transition"
                                )
                            if follow_up_event:
                                emitted.append(follow_up_event)
                    selected = candidate
            else:
                resolution["action"] = "REJECTED"
            if failure is None:
                review.status = "CONFIRMED" if accepted else "REJECTED"
                review.resolution = resolution
                review.resolved_at = at
                candidate_ids = list(review.candidate_basket_ids or [])
                self._recompute_identity_holds(
                    db,
                    candidate_ids,
                    confirmed_basket_id=selected.basket_id if selected else None,
                )
                result = {"id": review.id, "status": review.status, "resolution": resolution}
                emitted.append({
                    "type": "global_live",
                    "event": "identity_review_resolved",
                    "review_id": review.id,
                    "status": review.status,
                    "basket_id": basket_id,
                })
        if failure:
            for event in emitted:
                hub.publish(event)
            raise ValueError(failure)
        for event in emitted:
            hub.publish(event)
        return result

    def _confirm_link(self, db, basket_pk: int, camera_id: str, track_ref: str,
                      at: datetime, evidence: dict):
        confidence = evidence.get(
            "confidence", (evidence.get("detection") or {}).get("confidence", 0)
        )
        return self._persistence.link_track(
            basket_pk,
            camera_id,
            track_ref,
            float(confidence),
            at,
            self._public_evidence(evidence),
            "CONFIRMED",
            session=db,
        )

    @staticmethod
    def _identity_review_prefix(
        camera_id: str, track_ref: str, zone_id: str
    ) -> str:
        identity = "\0".join((camera_id, track_ref, zone_id))
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        return f"global-live:{digest}:"

    def _pending_identity_review(
        self, db, camera_id: str, track_ref: str, zone_id: str
    ) -> GlobalIdentityReview | None:
        prefix = self._identity_review_prefix(camera_id, track_ref, zone_id)
        return db.scalar(
            select(GlobalIdentityReview)
            .where(
                GlobalIdentityReview.review_key.like(f"{prefix}%"),
                GlobalIdentityReview.status == "PENDING",
            )
            .order_by(GlobalIdentityReview.created_at.desc(), GlobalIdentityReview.id.desc())
            .limit(1)
        )

    def _review(
        self,
        db,
        camera_id: str,
        track_ref: str,
        zone_id: str,
        review_type: str,
        candidates: list[GlobalBasket],
        reason: str,
        at: datetime,
        evidence: dict,
    ):
        prefix = self._identity_review_prefix(camera_id, track_ref, zone_id)
        reviews = list(db.scalars(
            select(GlobalIdentityReview)
            .where(GlobalIdentityReview.review_key.like(f"{prefix}%"))
            .order_by(GlobalIdentityReview.id)
        ))
        review = next(
            (row for row in reversed(reviews) if row.status == "PENDING"),
            None,
        )
        created = False
        if review is None:
            generations = []
            for row in reviews:
                try:
                    generations.append(int(row.review_key[len(prefix):]))
                except ValueError:
                    continue
            generation = max(generations, default=0) + 1
            while review is None:
                review_id, created = self._persistence.create_identity_review(
                    f"{prefix}{generation}",
                    review_type,
                    [],
                    reason,
                    at,
                    self._public_evidence(evidence),
                    session=db,
                )
                review = db.get(GlobalIdentityReview, review_id)
                if review.status != "PENDING":
                    generation += 1
                    review = None
        previous_ids = list(review.candidate_basket_ids or [])
        candidate_ids = list(dict.fromkeys(
            previous_ids + [basket.basket_id for basket in candidates]
        ))
        if candidate_ids != previous_ids:
            review.candidate_basket_ids = candidate_ids
        by_basket_id = {basket.basket_id: basket for basket in candidates}
        for candidate_id in candidate_ids:
            candidate = by_basket_id.get(candidate_id) or db.scalar(
                select(GlobalBasket).where(GlobalBasket.basket_id == candidate_id)
            )
            if candidate is not None and candidate.tracking_status != "LIFO_HOLD":
                self._mark_identity_hold([candidate], review.reason)
        if not created and candidate_ids == previous_ids:
            return None
        return {
            "type": "global_live",
            "event": "identity_review",
            "review_id": review.id,
            "status": review.status,
            "reason": review.reason,
            "candidates": review.candidate_basket_ids,
        }

    def _recompute_identity_holds(
        self,
        db,
        basket_ids: list[str],
        confirmed_basket_id: str | None = None,
    ) -> None:
        pending_reviews = list(db.scalars(
            select(GlobalIdentityReview).where(
                GlobalIdentityReview.status == "PENDING"
            ).order_by(GlobalIdentityReview.created_at, GlobalIdentityReview.id)
        ))
        for basket_id in basket_ids:
            basket = db.scalar(
                select(GlobalBasket).where(GlobalBasket.basket_id == basket_id)
            )
            if basket is None:
                continue
            if (basket.process_state or {}).get("z1_lifo_violation"):
                basket.tracking_status = "LIFO_HOLD"
                basket.review_required = False
                basket.review_reason = (
                    (basket.process_state or {}).get("z1_lifo_violation", {}).get("reason")
                )
                continue
            if basket.tracking_status == "LIFO_HOLD":
                continue
            holding_reviews = [
                review for review in pending_reviews
                if basket_id in (review.candidate_basket_ids or [])
            ]
            if holding_reviews:
                self._mark_identity_hold(
                    [basket], holding_reviews[-1].reason
                )
            elif basket.tracking_status == "IDENTITY_HOLD" or basket.review_required:
                state = dict(basket.process_state or {})
                previous_status = state.pop("_identity_hold_previous_status", None)
                basket.process_state = state
                if basket.tracking_status == "IDENTITY_HOLD":
                    basket.tracking_status = (
                        "TRACKING"
                        if basket_id == confirmed_basket_id
                        else previous_status or "TRACKING"
                    )
                basket.review_required = False
                basket.review_reason = None

    def _insert_event(self, db, basket_pk: int, event_key: str, event_type: str,
                      camera_id: str, zone_id: str | None, at: datetime, detail: dict):
        return self._persistence.record_event(
            basket_pk,
            event_key,
            event_type,
            at,
            camera_id,
            zone_id,
            self._public_evidence(detail),
            session=db,
        )

    def _insert_visit(self, db, basket_pk: int, camera_id: str, zone_id: str,
                      visit_no: int, at: datetime, evidence: dict):
        return self._persistence.open_visit(
            basket_pk,
            camera_id,
            zone_id,
            zone_id,
            visit_no,
            at,
            self._public_evidence(evidence),
            session=db,
        )

    @staticmethod
    def _visit_no(db, basket_pk: int, zone_id: str) -> int:
        return len(list(db.scalars(select(GlobalZoneVisit).where(
            GlobalZoneVisit.global_basket_id == basket_pk,
            GlobalZoneVisit.zone_id == zone_id,
        ))))

    def _evaluate_basket_completion(self, db, basket: GlobalBasket, at: datetime) -> bool:
        """Authoritative Basket completion evaluator backed by persisted visits and holds."""
        if basket.status == "COMPLETED":
            return True
        state = dict(basket.process_state or {})
        if (
            basket.tracking_status in {"IDENTITY_HOLD", "LIFO_HOLD"}
            or state.get("z1_lifo_violation")
        ):
            state["required_process_complete"] = False
            basket.process_state = state
            return False
        open_visit = db.scalar(
            select(GlobalZoneVisit.id).where(
                GlobalZoneVisit.global_basket_id == basket.id,
                GlobalZoneVisit.exit_at.is_(None),
            )
        )
        if open_visit is not None:
            state["required_process_complete"] = False
            basket.process_state = state
            return False
        visited = set(state.get("visited_zones", []))
        required_zones = set(state.get("required_process_zones") or [])
        membership = db.scalar(
            select(GlobalLiveBatchMembership).where(
                GlobalLiveBatchMembership.global_basket_id == basket.id
            )
        )
        expected_drain = "Z2" if membership and membership.slot == 2 else "Z3"
        water_done = (
            required_zones.issubset(visited) if required_zones
            else not pending_water_stages(visited)
        )
        complete = (
            membership is not None
            and "Z1" in visited
            and expected_drain in visited
            and water_done
        )
        state["required_process_complete"] = complete
        basket.process_state = state
        if complete:
            basket.status = "COMPLETED"
            basket.completed_at = basket.completed_at or at
        return complete

    def _evaluate_batch_completion(self, db, batch_id: str | None, at: datetime) -> bool:
        """Authoritative Batch completion evaluator: requires all 2 member baskets COMPLETED with no open visits."""
        if not batch_id:
            return False
        batch = db.get(GlobalLiveBatch, batch_id)
        if batch is None:
            return False
        if batch.status == "COMPLETED":
            return True
        if batch.status != "FORMED":
            return False
        members = list(db.scalars(
            select(GlobalLiveBatchMembership).where(
                GlobalLiveBatchMembership.batch_id == batch.batch_id
            )
        ))
        if len(members) != 2 or {m.slot for m in members} != {1, 2}:
            return False
        member_baskets = [db.get(GlobalBasket, m.global_basket_id) for m in members]
        if not all(m is not None and m.status == "COMPLETED" for m in member_baskets):
            return False
        member_ids = [m.id for m in member_baskets if m is not None]
        open_visit = db.scalar(
            select(GlobalZoneVisit.id).where(
                GlobalZoneVisit.global_basket_id.in_(member_ids),
                GlobalZoneVisit.exit_at.is_(None),
            )
        )
        if open_visit is not None:
            return False
        if any(
            m.tracking_status in {"IDENTITY_HOLD", "LIFO_HOLD"}
            or (m.process_state or {}).get("z1_lifo_violation")
            for m in member_baskets if m is not None
        ):
            return False
        batch.status = "COMPLETED"
        batch.completed_at = batch.completed_at or at
        return True

    def reconcile_completion(self) -> dict[str, int]:
        """Idempotent restart-recovery helper: recompute Basket/Batch completion from persisted DB state."""
        baskets_completed = 0
        batches_completed = 0
        now = utc_now()
        with self._lock, session_scope() as db:
            active_baskets = list(db.scalars(
                select(GlobalBasket).where(GlobalBasket.status == "ACTIVE")
            ))
            for basket in active_baskets:
                if self._evaluate_basket_completion(db, basket, now):
                    baskets_completed += 1
                    if self._evaluate_batch_completion(db, basket.batch_id, now):
                        batches_completed += 1
            formed_batches = list(db.scalars(
                select(GlobalLiveBatch).where(GlobalLiveBatch.status == "FORMED")
            ))
            for batch in formed_batches:
                if self._evaluate_batch_completion(db, batch.batch_id, now):
                    batches_completed += 1
        return {"baskets_completed": baskets_completed, "batches_completed": batches_completed}

    def _close_current_visit(self, db, basket: GlobalBasket, zone_id: str,
                             at: datetime, evidence: dict,
                             allow_complete: bool = False):
        visit_no = self._visit_no(db, basket.id, zone_id)
        if visit_no:
            self._persistence.close_visit(
                basket.id,
                zone_id,
                visit_no,
                at,
                evidence=self._public_evidence(evidence),
                session=db,
            )
        if allow_complete:
            self._evaluate_basket_completion(db, basket, at)

    def list_z1_occupants(self) -> list[dict]:
        """Read-only list of ACTIVE baskets currently occupying Z1 with slot, LIFO, review, and visual evidence."""
        from ..database.global_live_models import BasketImageEvidence

        now = utc_now()
        with session_scope() as db:
            baskets = list(db.scalars(
                select(GlobalBasket)
                .where(GlobalBasket.current_zone == "Z1", GlobalBasket.status == "ACTIVE")
                .order_by(GlobalBasket.first_seen_at.asc())
            ))
            pending_reviews = list(db.scalars(
                select(GlobalIdentityReview)
                .where(GlobalIdentityReview.status == "PENDING")
                .order_by(GlobalIdentityReview.created_at.desc())
            ))
            basket_ids = [b.basket_id for b in baskets]
            evidence_by_basket: dict[str, list[BasketImageEvidence]] = {bid: [] for bid in basket_ids}
            if basket_ids:
                for ev in db.scalars(
                    select(BasketImageEvidence)
                    .where(BasketImageEvidence.basket_id.in_(basket_ids))
                    .order_by(BasketImageEvidence.captured_at.desc(), BasketImageEvidence.id.desc())
                ):
                    evidence_by_basket.setdefault(ev.basket_id, []).append(ev)

            rows = []
            for basket in baskets:
                visit = self._latest_z1_visit(db, basket.id)
                entered_at = visit.entry_at if visit else basket.first_seen_at
                age_s = max(0.0, (now - entered_at).total_seconds()) if entered_at else None
                membership = db.scalar(
                    select(GlobalLiveBatchMembership).where(
                        GlobalLiveBatchMembership.global_basket_id == basket.id
                    )
                )
                link = db.scalar(
                    select(GlobalBasketLink)
                    .where(
                        GlobalBasketLink.global_basket_id == basket.id,
                        GlobalBasketLink.link_status == "CONFIRMED",
                    )
                    .order_by(GlobalBasketLink.link_generation.desc())
                    .limit(1)
                )
                review_ids = [
                    r.id for r in pending_reviews
                    if basket.basket_id in (r.candidate_basket_ids or [])
                ]
                lifo_violation = (basket.process_state or {}).get("z1_lifo_violation")
                ev_items = []
                for ev in evidence_by_basket.get(basket.basket_id, []):
                    has_file = False
                    if ev.capture_status == "SAVED" and ev.file_path:
                        try:
                            from ..api.evidence import _resolve_evidence_file
                            cand, path_err = _resolve_evidence_file(ev)
                            has_file = (not path_err) and cand is not None and cand.is_file()
                        except Exception:
                            has_file = False
                    ev_items.append({
                        "id": ev.id,
                        "event_type": ev.event_type,
                        "zone_id": ev.zone_id,
                        "camera_id": ev.camera_id,
                        "capture_status": ev.capture_status if has_file or ev.capture_status != "SAVED" else "MISSING_EVIDENCE",
                        "captured_at": ev.captured_at.isoformat() if ev.captured_at else None,
                        "width": ev.width,
                        "height": ev.height,
                        "image_url": f"/api/global-live/evidence/image/{ev.id}" if has_file else None,
                    })
                rows.append({
                    "basket_id": basket.basket_id,
                    "batch_id": basket.batch_id,
                    "slot": membership.slot if membership else None,
                    "zone_id": basket.current_zone,
                    "camera_id": basket.current_camera_id,
                    "local_track_id": link.local_track_id if link else None,
                    "link_confidence": link.confidence if link else None,
                    "status": basket.status,
                    "tracking_status": basket.tracking_status,
                    "review_required": bool(basket.review_required),
                    "review_reason": basket.review_reason,
                    "lifo_violation": lifo_violation,
                    "supervisor_required": bool(basket.tracking_status == "LIFO_HOLD" or lifo_violation),
                    "z1_exit_confirmed": bool(visit and visit.exit_at is not None),
                    "first_seen_at": basket.first_seen_at.isoformat() if basket.first_seen_at else None,
                    "entered_z1_at": entered_at.isoformat() if entered_at else None,
                    "last_seen_at": basket.last_seen_at.isoformat() if basket.last_seen_at else None,
                    "time_in_z1_s": round(age_s, 1) if age_s is not None else None,
                    "pending_review_ids": review_ids,
                    "evidence": ev_items,
                })
            return rows

    def reconcile_basket_absent(
        self,
        basket_id: str,
        zone_id: str,
        *,
        reason: str,
        physical_verification: bool,
        acknowledge_no_auto_exit: bool,
        admin_username: str,
        admin_id: int | None = None,
    ) -> dict:
        """Atomically mark a physically verified absent ACTIVE basket as RECONCILED_ABSENT.

        Preserves GlobalBasket, GlobalLiveBatchMembership, GlobalZoneVisit, detection evidence,
        and GlobalIdentityReview history. NEVER deletes rows, NEVER emits ZONE_EXIT, and NEVER
        completes the basket or batch.
        """
        from ..database.models import AuditLog

        clean_reason = (reason or "").strip()
        if not physical_verification:
            raise ValueError("INVALID:physical_verification must be confirmed True.")
        if not acknowledge_no_auto_exit:
            raise ValueError("INVALID:acknowledge_no_auto_exit must be confirmed True.")
        if len(clean_reason) < 15:
            raise ValueError("INVALID:Operator reason must be at least 15 characters.")
        target_zone = (zone_id or "").strip().upper()
        if target_zone != "Z1":
            raise ValueError("INVALID:Safe absence reconciliation is currently scoped to Z1.")

        at = utc_now()
        with self._lock, session_scope() as db:
            basket = db.scalar(
                select(GlobalBasket).where(GlobalBasket.basket_id == basket_id)
            )
            if basket is None:
                raise LookupError(f"Basket '{basket_id}' not found.")
            if basket.status != "ACTIVE" or basket.current_zone != target_zone:
                raise RuntimeError(
                    f"Basket '{basket_id}' is not ACTIVE in {target_zone} "
                    f"(status={basket.status}, current_zone={basket.current_zone})."
                )
            # Fail closed if a confirmed link for this basket was recently seen live on camera.
            recent_link = db.scalar(
                select(GlobalBasketLink)
                .where(
                    GlobalBasketLink.global_basket_id == basket.id,
                    GlobalBasketLink.link_status == "CONFIRMED",
                )
                .order_by(GlobalBasketLink.last_seen_at.desc())
                .limit(1)
            )
            if (
                recent_link is not None
                and recent_link.last_seen_at is not None
                and (at - recent_link.last_seen_at).total_seconds() <= STILL_IN_TANK_SECONDS
            ):
                raise RuntimeError(
                    f"Basket '{basket_id}' appears live in camera view "
                    f"(seen {(at - recent_link.last_seen_at).total_seconds():.1f}s ago); "
                    "cannot reconcile absent."
                )

            previous_status = basket.status
            previous_zone = basket.current_zone
            previous_tracking = basket.tracking_status
            state = dict(basket.process_state or {})
            reconciliation_record = {
                "admin_username": admin_username,
                "admin_id": admin_id,
                "reason": clean_reason,
                "physical_verification": True,
                "acknowledge_no_auto_exit": True,
                "reconciled_at": at.isoformat(),
                "previous_status": previous_status,
                "previous_zone": previous_zone,
                "previous_tracking_status": previous_tracking,
            }
            # Preserve any existing z1_lifo_violation intact for audit history.
            state["manual_reconciliation"] = reconciliation_record
            basket.status = "RECONCILED_ABSENT"
            basket.current_zone = None
            basket.tracking_status = "RECONCILED_ABSENT"
            basket.review_required = False
            basket.review_reason = None
            basket.process_state = state

            self._insert_event(
                db,
                basket.id,
                f"RECONCILE_ABSENT:{basket.basket_id}:{at.isoformat(timespec='microseconds')}",
                "MANUAL_RECONCILED_ABSENT",
                basket.current_camera_id or "CAM-01",
                previous_zone,
                at,
                reconciliation_record,
            )

            # Close ONLY pending reviews where ALL candidate baskets are now RECONCILED_ABSENT
            # (never touches any review that still references an ACTIVE basket).
            pending_reviews = list(db.scalars(
                select(GlobalIdentityReview).where(GlobalIdentityReview.status == "PENDING")
            ))
            closed_review_ids: list[int] = []
            for rev in pending_reviews:
                candidates = list(rev.candidate_basket_ids or [])
                if not candidates or basket.basket_id not in candidates:
                    continue
                other_ids = [cid for cid in candidates if cid != basket.basket_id]
                all_others_reconciled = True
                if other_ids:
                    active_others = db.scalar(
                        select(func.count(GlobalBasket.id)).where(
                            GlobalBasket.basket_id.in_(other_ids),
                            GlobalBasket.status != "RECONCILED_ABSENT",
                        )
                    ) or 0
                    all_others_reconciled = active_others == 0
                if all_others_reconciled:
                    rev.status = "REJECTED"
                    rev.resolved_at = at
                    rev.resolution = {
                        "action": "RECONCILED_ABSENT",
                        "basket_id": basket.basket_id,
                        "all_candidates_reconciled": True,
                        "by": admin_username,
                        "reason": clean_reason,
                        "reconciled_at": at.isoformat(),
                    }
                    closed_review_ids.append(rev.id)

            db.add(AuditLog(
                actor_user_id=admin_id,
                actor_username=admin_username,
                action="Z1_BASKET_RECONCILED_ABSENT",
                resource_type="global_basket",
                resource_id=basket.basket_id,
                details={
                    **reconciliation_record,
                    "batch_id": basket.batch_id,
                    "closed_review_ids": closed_review_ids,
                },
                created_at=at,
            ))
            db.flush()

            result = {
                "basket_id": basket.basket_id,
                "batch_id": basket.batch_id,
                "status": basket.status,
                "tracking_status": basket.tracking_status,
                "previous_status": previous_status,
                "previous_zone": previous_zone,
                "previous_tracking_status": previous_tracking,
                "closed_review_ids": closed_review_ids,
                "reconciled_at": at.isoformat(),
                "reconciled_by": admin_username,
            }

        # Publish WebSocket notification strictly AFTER atomic DB commit succeeds.
        hub.publish({
            "type": "global_live",
            "event": "basket_reconciled_absent",
            "basket_id": result["basket_id"],
            "batch_id": result["batch_id"],
            "zone_id": target_zone,
            "timestamp": result["reconciled_at"],
        })
        return result


global_live_coordinator = GlobalLiveCoordinator()