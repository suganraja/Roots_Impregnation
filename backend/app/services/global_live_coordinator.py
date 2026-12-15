"""Persistent basket identity and factory-process coordination for Global LIVE."""
from __future__ import annotations

import threading
from datetime import datetime, timezone

import numpy as np
from sqlalchemy import func, select

from ..batch_manager.global_live_persistence import GlobalLivePersistence
from ..database.global_live_models import (
    GlobalBasket,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalZoneCapacity,
    GlobalLiveZoneAvailability,
    GlobalLiveZoneAvailabilityHistory,
    GlobalZoneVisit,
)
from ..database.session import session_scope
from ..services.camera_stream import camera_stream_manager
from ..tracking.association import signature_similarity
from ..core.time_utils import utc_now
from ..websocket.hub import hub

CONFIRM_SECONDS = 2.0
MIN_OBSERVATIONS = 3
MAX_OBSERVATION_GAP = 1.25
IDENTITY_MATCH_THRESHOLD = 0.94
IDENTITY_MATCH_MARGIN = 0.05
IDENTITY_DISTINCT_THRESHOLD = 0.45
IDENTITY_HANDOFF_MAX_SECONDS = 120
PROCESS_ZONES = {"Z4", "Z5", "Z6", "Z7"}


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
        self._lock = threading.RLock()
        self._persistence = GlobalLivePersistence()
        self._pending: dict[tuple[str, str], tuple[str | None, datetime, datetime, int]] = {}
        self._stable_zone: dict[tuple[str, str], str | None] = {}
        self._last_heartbeat: dict[tuple[str, str], datetime] = {}
        self._transition_retries: dict[tuple[str, str], datetime] = {}
        self._availability: dict[str, dict] = {}
        self._availability_loaded = False

    def observe_frame(self, camera_id: str, detections: list[dict]) -> None:
        events = []
        visible_track_refs = {
            f"{detection['tracker_session']}:{detection['tracker_id']}"
            for detection in detections
        }
        with self._lock:
            expired = [
                key for key, pending in self._pending.items()
                if key[0] == camera_id and (utc_now() - pending[2]).total_seconds() > 120
            ]
            for key in expired:
                self._pending.pop(key, None)
                self._stable_zone.pop(key, None)
                self._last_heartbeat.pop(key, None)
                self._transition_retries.pop(key, None)
            for detection in detections:
                track_ref = f"{detection['tracker_session']}:{detection['tracker_id']}"
                at = _when(detection.get("timestamp"))
                zone_id = detection.get("zone_id")
                key = (camera_id, track_ref)
                pending = self._pending.get(key)
                if pending and pending[0] == zone_id and (at - pending[2]).total_seconds() <= MAX_OBSERVATION_GAP:
                    zone, started, _, count = pending
                    self._pending[key] = (zone, started, at, count + 1)
                else:
                    self._pending[key] = (zone_id, at, at, 1)
                    continue
                zone, started, _, count = self._pending[key]
                if count < MIN_OBSERVATIONS or (at - started).total_seconds() < CONFIRM_SECONDS:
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
                if event:
                    events.extend(event if isinstance(event, list) else [event])
                elif zone is not None:
                    last = self._last_heartbeat.get(key)
                    if last is None or (at - last).total_seconds() >= 5:
                        self._heartbeat(camera_id, track_ref, at, detection)
                        self._last_heartbeat[key] = at
        for event in events:
            hub.publish(event)

    def _apply_confirmed_observation(self, camera_id: str, track_ref: str,
                                     detection: dict, zone_id: str | None,
                                     at: datetime,
                                     visible_track_refs: set[str]):
        identity = self._basket_for_track(camera_id, track_ref)
        if identity is None:
            if zone_id is None:
                return None
            if detection.get("class_name") != "loaded_basket":
                return None
            if zone_id == "Z1":
                basket_pk = self._create_z1_basket(
                    camera_id, track_ref, detection, at, visible_track_refs
                )
                if basket_pk is None:
                    return None
            else:
                basket_pk = self._resolve_or_hold(camera_id, track_ref, detection, zone_id, at)
                if basket_pk is None:
                    return None
        else:
            basket_pk, detection["basket_id"], detection["batch_id"] = identity
            if detection.get("class_name") == "unloaded_basket":
                self._heartbeat(camera_id, track_ref, at, detection)
                return None
        if zone_id is None:
            return self._exit_current_zone(basket_pk, camera_id, detection, at)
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
            basket.tracking_status = "TRACKING"
            state = dict(basket.process_state or {})
            state["basket_state"] = detection.get("class_name", state.get("basket_state"))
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
                        GlobalBasket.tracking_status != "LOST",
                    )
                )
                messages = []
                now = utc_now()
                for basket in baskets:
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
        identity_event = None
        basket_pk = None
        with session_scope() as db:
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
            matched = self._best_identity_match(uncertain_candidates, detection, at)
            if matched is not None:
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
            elif uncertain_candidates and not self._clearly_distinct(
                uncertain_candidates, detection
            ):
                self._mark_identity_hold(uncertain_candidates)
                return None
            else:
                capacity = 2
                if len(occupying) >= capacity:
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
                                "reason": "Z1 capacity is full or not configured",
                            },
                        )
                    return None

                basket_no, batch_id = self._next_z1_slot(db, occupying, at)
                state = {
                    "basket_no": basket_no,
                    "visited_zones": ["Z1"],
                    "route": [],
                    "required_process_zones": [],
                    "basket_state": detection.get("class_name"),
                    "required_process_complete": False,
                    "zone_config_versions": {
                        "Z1": detection.get("zone_config_version")
                    },
                }
                self._remember_detection(state, detection)
                basket_pk, basket_id = self._persistence.create_coordinated_basket(
                    db,
                    at,
                    camera_id,
                    "Z1",
                    float(detection["confidence"]),
                    batch_id,
                    basket_no,
                    state,
                    self._public_evidence(detection),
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
                created_event = {
                    "type": "global_live",
                    "event": "basket_created",
                    "basket_id": basket_id,
                    "batch_id": batch_id,
                    "camera_id": camera_id,
                    "zone_id": "Z1",
                }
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
        with session_scope() as db:
            baskets = list(db.scalars(
                select(GlobalBasket).where(GlobalBasket.status == "ACTIVE")
            ))
            possible = [
                basket for basket in baskets
                if self._identity_handoff_possible(basket, zone_id, at)
            ]
            candidates = [
                basket for basket in possible
                if self._transition_allowed(db, basket, zone_id, check_only=True)
            ]
            matched = self._best_identity_match(candidates, detection, at)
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
                    {"tracker": track_ref, "resolution": "unique appearance match", **detection},
                )
                return matched.id
            self._mark_identity_hold(possible)
            return None

    @staticmethod
    def _identity_handoff_possible(basket: GlobalBasket, zone_id: str,
                                   at: datetime) -> bool:
        if basket.last_seen_at is None:
            return False
        gap = (at - basket.last_seen_at).total_seconds()
        if gap < 0 or gap > IDENTITY_HANDOFF_MAX_SECONDS:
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
        return not required_zones or zone_id in required_zones

    @staticmethod
    def _remember_detection(state: dict, detection: dict) -> None:
        signature = detection.get("_identity_signature")
        if signature is not None:
            state["_identity_signature"] = [float(value) for value in signature]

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
    def _mark_identity_hold(candidates: list[GlobalBasket]) -> None:
        for basket in candidates:
            basket.tracking_status = "IDENTITY_HOLD"
            basket.review_required = False
            basket.review_reason = None

    @staticmethod
    def _best_identity_match(candidates: list[GlobalBasket],
                             detection: dict,
                             at: datetime) -> GlobalBasket | None:
        current = detection.get("_identity_signature")
        if not isinstance(current, (list, tuple)) or not current:
            return None
        current_signature = np.asarray(current, dtype=np.float32)
        if current_signature.ndim != 1 or not np.isfinite(current_signature).all():
            return None
        scored = []
        for basket in candidates:
            gap = (at - basket.last_seen_at).total_seconds() if basket.last_seen_at else 0
            if gap < 0 or gap > IDENTITY_HANDOFF_MAX_SECONDS:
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
            except (TypeError, ValueError):
                continue
            scored.append((score, basket))
        scored.sort(key=lambda item: item[0], reverse=True)
        if not scored or scored[0][0] < IDENTITY_MATCH_THRESHOLD:
            return None
        if len(scored) > 1 and scored[0][0] - scored[1][0] < IDENTITY_MATCH_MARGIN:
            return None
        return scored[0][1]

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
                            check_only: bool = False) -> bool:
        state = basket.process_state or {}
        visited = set(state.get("visited_zones", []))
        current = basket.current_zone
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
            expected = "Z2" if membership.slot == 2 else "Z3"
            if zone_id != expected:
                return False
            return self._capacity_available(db, basket.id, zone_id)
        if zone_id not in PROCESS_ZONES:
            return False
        if not ({"Z2", "Z3"} & visited):
            return False
        required_zones = set(state.get("required_process_zones") or [])
        if not required_zones or zone_id not in required_zones:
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
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
            raise ValueError("capacity must be a positive integer.")
        with self._lock, session_scope() as db:
            occupied = db.scalar(
                select(func.count()).select_from(GlobalBasket).where(
                    GlobalBasket.current_zone == zone_id,
                    GlobalBasket.status == "ACTIVE",
                )
            ) or 0
            if occupied > capacity:
                raise ValueError(
                    f"Capacity cannot be set below the current occupancy ({occupied})."
                )
            row = db.get(GlobalZoneCapacity, zone_id)
            if row is None:
                row = GlobalZoneCapacity(
                    zone_id=zone_id,
                    capacity=capacity,
                    occupied=occupied,
                    updated_at=utc_now(),
                )
                db.add(row)
            else:
                row.capacity = capacity
                row.occupied = occupied
                row.updated_at = utc_now()
            result = {
                "zone_id": zone_id,
                "capacity": capacity,
                "occupancy": occupied,
                "updated_by": username,
                "updated_at": row.updated_at.isoformat(),
            }
        hub.publish({"type": "global_live", "event": "zone_capacity", **result})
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
            existing_zones = set(state.get("required_process_zones") or [])
            newly_required = set(zones) - existing_zones
            unavailable_new = [
                zone for zone in newly_required if not self._zone_available(zone)
            ]
            if unavailable_new:
                raise ValueError(
                    "Unavailable process tanks cannot be added to a basket route: "
                    + ", ".join(sorted(unavailable_new))
                )
            if existing_zones != set(zones):
                unavailable_existing = [
                    zone for zone in existing_zones if not self._zone_available(zone)
                ]
                if unavailable_existing:
                    raise ValueError(
                        "A saved route is held while a required tank is unavailable: "
                        + ", ".join(sorted(unavailable_existing))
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
            configured_capacity = {
                row.zone_id: int(row.capacity)
                for row in db.scalars(select(GlobalZoneCapacity))
            }

        fixed_capacity = {"Z1": 2, "Z2": 1, "Z3": 1}
        for zone_id in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7"):
            with self._lock:
                override = self._availability.get(zone_id)
            basket_ids = occupied[zone_id]
            capacity = fixed_capacity.get(zone_id, configured_capacity.get(zone_id))
            occupancy = len(basket_ids)

            if zone_id in fixed_capacity:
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
                reason = override["reason"].strip() if override and override.get("reason", "").strip() else None
                if status == "CLEANING" and not reason:
                    reason = "Cleaning reason not recorded"
                if status == "MAINTENANCE" and not reason:
                    reason = "Maintenance reason not recorded"
                data_source = "operator_override" if override else "camera_health"
                updated_at = override["updated_at"] if override else None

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
                "updated_by": override["updated_by"] if override else "system",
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
        row = db.get(GlobalZoneCapacity, zone_id)
        if row is None or row.capacity < 1:
            return None
        return int(row.capacity)

    @classmethod
    def _capacity_available(cls, db, basket_pk: int, zone_id: str) -> bool:
        capacity = 1 if zone_id in {"Z2", "Z3"} else cls._zone_capacity(db, zone_id)
        if capacity is None:
            return False
        occupied = db.scalar(select(func.count()).select_from(GlobalBasket).where(
            GlobalBasket.current_zone == zone_id,
            GlobalBasket.status == "ACTIVE",
            GlobalBasket.id != basket_pk,
        )) or 0
        return occupied < capacity

    def _enter_zone(self, basket_pk: int, camera_id: str, track_ref: str,
                    detection: dict, zone_id: str, at: datetime):
        with session_scope() as db:
            basket = db.get(GlobalBasket, basket_pk)
            if basket is None or basket.status != "ACTIVE":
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
            if not self._transition_allowed(db, basket, zone_id):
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
            event = {
                "type": "global_live",
                "event": "zone_transition",
                "basket_id": basket.basket_id,
                "camera_id": camera_id,
                "from_zone": previous_location,
                "to_zone": zone_id,
                "timestamp": at.isoformat(),
            }
            return event

    def _exit_current_zone(self, basket_pk: int, camera_id: str,
                           detection: dict, at: datetime):
        with session_scope() as db:
            basket = db.get(GlobalBasket, basket_pk)
            if basket is None or not basket.current_zone:
                return None
            zone_id = basket.current_zone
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
                membership = db.scalar(
                    select(GlobalLiveBatchMembership).where(
                        GlobalLiveBatchMembership.global_basket_id == basket.id
                    )
                )
                batch = db.get(GlobalLiveBatch, membership.batch_id) if membership else None
                if batch is not None:
                    members = list(db.scalars(
                        select(GlobalLiveBatchMembership).where(
                            GlobalLiveBatchMembership.batch_id == batch.batch_id
                        )
                    ))
                    member_baskets = [
                        db.get(GlobalBasket, member.global_basket_id)
                        for member in members
                    ]
                    if len(member_baskets) == 2 and all(
                        member is not None and member.status == "COMPLETED"
                        for member in member_baskets
                    ):
                        batch.status = "COMPLETED"
                        batch.completed_at = at
            event = [{
                "type": "global_live",
                "event": "zone_exit",
                "basket_id": basket.basket_id,
                "camera_id": camera_id,
                "zone_id": zone_id,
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
        at = utc_now()
        follow_up = None
        emitted = None
        with session_scope() as db:
            review = db.get(GlobalIdentityReview, review_id)
            if review is None:
                return None
            if review.status != "PENDING":
                raise ValueError("Identity review is already resolved")
            if accepted and review.review_type == "CAPACITY_REJECTION":
                raise ValueError("A capacity rejection cannot be converted into a basket")
            resolution = dict(review.resolution or {})
            if accepted:
                candidate = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == basket_id))
                if candidate is None:
                    raise ValueError("Selected basket does not exist")
                if candidate.status != "ACTIVE":
                    raise ValueError("Selected basket is not active")
                if review.candidate_basket_ids and basket_id not in review.candidate_basket_ids:
                    raise ValueError("Selected basket is not one of the review candidates")
                camera_id = review.evidence.get("camera_id")
                track_ref = review.evidence.get("tracker")
                zone_id = review.evidence.get("zone_id")
                if not camera_id or not track_ref:
                    raise ValueError("Review does not contain a resolvable tracker reference")
                if (
                    zone_id
                    and candidate.current_zone != zone_id
                    and not self._transition_allowed(db, candidate, zone_id)
                ):
                    raise ValueError("Selected basket is no longer eligible for this zone transition")
                self._confirm_link(db, candidate.id, camera_id, track_ref, at, review.evidence)
                self._insert_event(
                    db, candidate.id, f"IDENTITY_REVIEW_CONFIRMED:{review.id}",
                    "IDENTITY_LINK_CONFIRMED", camera_id,
                    zone_id, at,
                    {"review_id": review.id, "tracker": track_ref, "manual": True},
                )
                candidate.review_required = False
                candidate.review_reason = None
                candidate.current_camera_id = camera_id
                candidate.last_seen_at = at
                candidate.tracking_status = "TRACKING"
                resolution.update({"basket_id": basket_id, "action": "CONFIRMED"})
                detection = review.evidence.get("detection")
                if detection and zone_id:
                    detection["basket_id"] = candidate.basket_id
                    follow_up = (candidate.id, camera_id, track_ref, detection, zone_id)
            else:
                resolution["action"] = "REJECTED"
                camera_id = review.evidence.get("camera_id")
                track_ref = review.evidence.get("tracker")
                if camera_id and track_ref:
                    proposed = db.scalars(select(GlobalBasketLink).where(
                        GlobalBasketLink.camera_id == camera_id,
                        GlobalBasketLink.local_track_id == track_ref,
                        GlobalBasketLink.link_status == "PROPOSED",
                    )).all()
                    for link in proposed:
                        link.link_status = "SUPERSEDED"
            review.status = "CONFIRMED" if accepted else "REJECTED"
            review.resolution = resolution
            review.resolved_at = at
            result = {"id": review.id, "status": review.status, "resolution": resolution}
            emitted = {
                "type": "global_live",
                "event": "identity_review_resolved",
                "review_id": review.id,
                "status": review.status,
                "basket_id": basket_id,
            }
        if emitted:
            hub.publish(emitted)
        if follow_up:
            event = self._enter_zone(*follow_up, at=at)
            if event:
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

    def _review(self, db, key: str, review_type: str, candidates: list[str],
                reason: str, at: datetime, evidence: dict):
        review_id = self._persistence.create_identity_review(
            key, review_type, candidates, reason, at, evidence, session=db
        )
        review = db.get(GlobalIdentityReview, review_id)
        return {
            "type": "global_live",
            "event": "identity_review",
            "review_id": review.id,
            "status": review.status,
            "reason": review.reason,
            "candidates": review.candidate_basket_ids,
        }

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
            state = dict(basket.process_state or {})
            visited = set(state.get("visited_zones", []))
            required_zones = set(state.get("required_process_zones") or [])
            membership = db.scalar(
                select(GlobalLiveBatchMembership).where(
                    GlobalLiveBatchMembership.global_basket_id == basket.id
                )
            )
            expected_drain = (
                "Z2" if membership and membership.slot == 2 else "Z3"
            )
            complete = bool(required_zones) and (
                "Z1" in visited
                and expected_drain in visited
                and required_zones.issubset(visited)
            )
            state["required_process_complete"] = complete
            basket.process_state = state
            if complete:
                basket.status = "COMPLETED"
                basket.completed_at = at


global_live_coordinator = GlobalLiveCoordinator()
