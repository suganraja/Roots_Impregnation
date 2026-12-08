"""Persistent basket identity and factory-process coordination for Global LIVE."""
from __future__ import annotations

import threading
from datetime import datetime, timezone

from sqlalchemy import select

from ..database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveZoneAvailability,
    GlobalLiveZoneAvailabilityHistory,
    GlobalZoneVisit,
)
from ..database.session import session_scope
from ..services.camera_stream import camera_stream_manager
from ..websocket.hub import hub

CONFIRM_SECONDS = 2.0
MIN_OBSERVATIONS = 3
MAX_OBSERVATION_GAP = 1.25


def _when(value: str | None) -> datetime:
    if not value:
        return datetime.utcnow()
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _number(value: str | None, prefix: str) -> int:
    if not isinstance(value, str):
        return 0
    try:
        return int(value.removeprefix(prefix).lstrip("-"))
    except (TypeError, ValueError):
        return 0


def _safe_key(value: str) -> str:
    return value.replace(":", "-").replace("/", "-")


class GlobalLiveCoordinator:
    """Owns confirmed identities and validated transitions; trackers remain camera-session scoped."""

    def __init__(self):
        self._lock = threading.RLock()
        self._pending: dict[tuple[str, str], tuple[str | None, datetime, datetime, int]] = {}
        self._stable_zone: dict[tuple[str, str], str | None] = {}
        self._last_heartbeat: dict[tuple[str, str], datetime] = {}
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
                if key[0] == camera_id and (datetime.utcnow() - pending[2]).total_seconds() > 120
            ]
            for key in expired:
                self._pending.pop(key, None)
                self._stable_zone.pop(key, None)
                self._last_heartbeat.pop(key, None)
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
                        self._heartbeat(camera_id, track_ref, at, detection)
                        self._last_heartbeat[key] = at
                    continue
                self._stable_zone[key] = zone
                event = self._apply_confirmed_observation(
                    camera_id, track_ref, detection, zone, at, visible_track_refs
                )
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
            if zone_id == "Z1":
                basket_pk = self._create_z1_basket(
                    camera_id, track_ref, detection, at, visible_track_refs
                )
                if basket_pk is None:
                    return None
            else:
                basket_pk = self._resolve_or_review(camera_id, track_ref, detection, zone_id, at)
                if basket_pk is None:
                    return None
        else:
            basket_pk, detection["basket_id"] = identity
        if zone_id is None:
            return self._exit_current_zone(basket_pk, camera_id, detection, at)
        return self._enter_zone(basket_pk, camera_id, track_ref, detection, zone_id, at)

    def _basket_for_track(self, camera_id: str, track_ref: str) -> tuple[int, str] | None:
        with session_scope() as db:
            link = db.execute(
                select(GlobalBasketLink.global_basket_id, GlobalBasket.basket_id)
                .join(GlobalBasket, GlobalBasket.id == GlobalBasketLink.global_basket_id)
                .where(
                    GlobalBasketLink.camera_id == camera_id,
                    GlobalBasketLink.local_track_id == track_ref,
                    GlobalBasketLink.link_status == "CONFIRMED",
                )
                .order_by(GlobalBasketLink.link_generation.desc())
                .limit(1)
            ).first()
            return (link[0], link[1]) if link else None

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
                for basket in baskets:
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
        review_event = None
        created_event = None
        basket_pk = None
        with session_scope() as db:
            occupying = list(db.scalars(
                select(GlobalBasket)
                .where(GlobalBasket.current_zone == "Z1", GlobalBasket.status == "ACTIVE")
                .order_by(GlobalBasket.first_seen_at)
            ))
            if len(occupying) >= 2:
                self._insert_event(
                    db, occupying[-1].id,
                    f"CAPACITY_REJECTED:{camera_id}:{_safe_key(track_ref)}",
                    "CAPACITY_REJECTED", camera_id, "Z1", at,
                    {
                        "attempted_tracker": track_ref,
                        "rejected": True,
                        "capacity": 2,
                        "reason": "Z1 already contains two active baskets",
                    },
                )
                review_event = self._review(
                    db, f"CAPACITY:{camera_id}:{_safe_key(track_ref)}",
                    "CAPACITY_REJECTION", [],
                    "Z1 capacity is two baskets; this confirmed entry was rejected.",
                    at, {"camera_id": camera_id, "tracker": track_ref, "zone_id": "Z1", "detection": detection},
                )
            else:
                old_session_links = list(db.scalars(
                    select(GlobalBasketLink)
                    .join(GlobalBasket, GlobalBasket.id == GlobalBasketLink.global_basket_id)
                    .where(
                        GlobalBasketLink.camera_id == camera_id,
                        GlobalBasketLink.link_status == "CONFIRMED",
                        GlobalBasket.current_zone == "Z1",
                        GlobalBasket.status == "ACTIVE",
                    )
                ))
                # A reconnect can change local tracker IDs. Do not duplicate an active
                # basket when its previous local tracker is absent from the current frame.
                active_old = [
                    link for link in old_session_links
                    if link.local_track_id not in visible_track_refs
                ]
                if active_old:
                    candidates = sorted({
                        db.get(GlobalBasket, link.global_basket_id).basket_id
                        for link in active_old
                        if db.get(GlobalBasket, link.global_basket_id) is not None
                    })
                    review_event = self._review(
                        db, f"HANDOFF:{camera_id}:{_safe_key(track_ref)}",
                        "IDENTITY_AMBIGUITY", candidates,
                        "A new tracker session observed a basket in Z1; confirm whether it is an existing basket.",
                        at, {"camera_id": camera_id, "tracker": track_ref, "zone_id": "Z1",
                             "detection": detection},
                    )
                else:
                    numbers = [
                        _number(row, "BASKET-")
                        for row in db.scalars(select(GlobalBasket.basket_id)).all()
                    ]
                    basket_no, batch_id = self._next_z1_slot(db, occupying)
                    basket_id = f"BASKET-{max(numbers, default=0) + 1:03d}"
                    state = {
                        "basket_no": basket_no,
                        "visited_zones": ["Z1"],
                        "route": [],
                        "basket_state": detection.get("class_name"),
                        "required_process_complete": False,
                        "zone_config_versions": {
                            "Z1": detection.get("zone_config_version")
                        },
                    }
                    basket = GlobalBasket(
                        basket_id=basket_id,
                        batch_id=batch_id,
                        current_zone="Z1",
                        current_camera_id=camera_id,
                        status="ACTIVE",
                        tracking_status="TRACKING",
                        confidence=float(detection["confidence"]),
                        first_seen_at=at,
                        last_seen_at=at,
                        process_state=state,
                    )
                    db.add(basket)
                    db.flush()
                    self._insert_event(
                        db, basket.id, f"BASKET_CREATED:{basket_id}", "BASKET_CREATED",
                        camera_id, "Z1", at, {"basket_id": basket_id, "batch_id": batch_id, **state},
                    )
                    self._insert_visit(db, basket.id, camera_id, "Z1", 1, at, detection)
                    self._insert_event(
                        db, basket.id, f"ZONE_ENTER:{basket_id}:Z1:1", "ZONE_ENTER",
                        camera_id, "Z1", at, detection,
                    )
                    db.flush()
                    basket_pk = basket.id
                    detection["basket_id"] = basket_id
                    self._confirm_link(db, basket_pk, camera_id, track_ref, at, detection)
                    event = {
                        "type": "global_live",
                        "event": "basket_created",
                        "basket_id": basket_id,
                        "batch_id": batch_id,
                        "camera_id": camera_id,
                        "zone_id": "Z1",
                    }
                    created_event = event
        if review_event:
            hub.publish(review_event)
        if created_event:
            hub.publish({"type": "global_live", "event": "zone_transition",
                         "basket_id": created_event["basket_id"], "camera_id": camera_id,
                         "from_zone": None, "to_zone": "Z1", "timestamp": at.isoformat()})
            hub.publish(created_event)
        return basket_pk

    @staticmethod
    def _next_z1_slot(db, occupying: list[GlobalBasket]) -> tuple[int, str]:
        for first in occupying:
            if (first.process_state or {}).get("basket_no") != 1 or not first.batch_id:
                continue
            batch_baskets = db.scalars(
                select(GlobalBasket).where(GlobalBasket.batch_id == first.batch_id)
            ).all()
            has_second = any(
                int((basket.process_state or {}).get("basket_no", 0)) == 2
                for basket in batch_baskets
            )
            if not has_second:
                return 2, first.batch_id
        ids = db.scalars(select(GlobalBasket.batch_id)).all()
        next_number = max((_number(value, "BATCH-") for value in ids), default=0) + 1
        return 1, f"BATCH-{next_number:03d}"

    def _resolve_or_review(self, camera_id: str, track_ref: str, detection: dict,
                           zone_id: str, at: datetime) -> int | None:
        candidates = []
        review_event = None
        with session_scope() as db:
            baskets = list(db.scalars(
                select(GlobalBasket).where(GlobalBasket.status == "ACTIVE")
            ))
            for basket in baskets:
                if self._transition_allowed(db, basket, zone_id, check_only=True):
                    candidates.append(basket)
            if len(candidates) == 1:
                detection["basket_id"] = candidates[0].basket_id
                self._confirm_link(db, candidates[0].id, camera_id, track_ref, at, detection)
                self._insert_event(
                    db, candidates[0].id,
                    f"IDENTITY_LINK:{camera_id}:{_safe_key(track_ref)}",
                    "IDENTITY_LINK_CONFIRMED", camera_id, zone_id, at,
                    {"tracker": track_ref, "confidence": detection.get("confidence"),
                     "resolution": "unique eligible process candidate"},
                )
                return candidates[0].id
            review_key = f"IDENTITY:{camera_id}:{_safe_key(track_ref)}:{zone_id}"
            evidence = {
                "camera_id": camera_id,
                "tracker": track_ref,
                "zone_id": zone_id,
                "detection": detection,
            }
            if candidates:
                latest = db.scalar(select(GlobalBasketLink).where(
                    GlobalBasketLink.camera_id == camera_id,
                    GlobalBasketLink.local_track_id == track_ref,
                ).order_by(GlobalBasketLink.link_generation.desc()).limit(1))
                generation = latest.link_generation + 1 if latest else 1
                for basket in candidates:
                    basket.review_required = True
                    basket.review_reason = "Ambiguous camera handoff"
                    db.add(GlobalBasketLink(
                        global_basket_id=basket.id,
                        camera_id=camera_id,
                        local_track_id=track_ref,
                        link_generation=generation,
                        confidence=float(detection["confidence"]),
                        link_status="PROPOSED",
                        first_seen_at=at,
                        last_seen_at=at,
                        evidence=evidence,
                    ))
                    generation += 1
            review_event = self._review(
                db, review_key, "IDENTITY_AMBIGUITY",
                [basket.basket_id for basket in candidates],
                "The tracker has no confirmed basket identity and process context does not identify one unique candidate.",
                at, evidence,
            )
        if review_event:
            hub.publish(review_event)
        return None

    def _transition_allowed(self, db, basket: GlobalBasket, zone_id: str,
                            check_only: bool = False) -> bool:
        state = basket.process_state or {}
        visited = set(state.get("visited_zones", []))
        current = basket.current_zone
        basket_no = int(state.get("basket_no", 0))
        if zone_id in visited:
            return False
        if zone_id in {"Z2", "Z3"}:
            if current not in {"Z1", None}:
                return False
            expected = "Z2" if basket_no == 2 else "Z3"
            if zone_id != expected:
                return False
            if zone_id == "Z3":
                z1_baskets = list(db.scalars(select(GlobalBasket).where(
                    GlobalBasket.current_zone == "Z1",
                    GlobalBasket.status == "ACTIVE",
                    GlobalBasket.batch_id == basket.batch_id,
                    GlobalBasket.id != basket.id,
                )))
                if any(int((row.process_state or {}).get("basket_no", 0)) == 2 for row in z1_baskets):
                    return False
            return self._capacity_available(db, basket.id, zone_id)
        if zone_id in {"Z4", "Z6"}:
            if not ({"Z2", "Z3"} & visited) or current not in {None, "Z2", "Z3"}:
                return False
            selected = self._cold_route()
            return zone_id == selected
        if zone_id in {"Z5", "Z7"}:
            if not ({"Z4", "Z6"} & visited) or current not in {None, "Z4", "Z6"}:
                return False
            selected = self._hot_route()
            return zone_id == selected
        return False

    def _zone_available(self, zone_id: str) -> bool:
        self._load_availability()
        with self._lock:
            configured = self._availability.get(zone_id)
        if configured:
            return configured["status"] == "AVAILABLE"
        camera_id = {"Z4": "CAM-03", "Z5": "CAM-04", "Z6": "CAM-05", "Z7": "CAM-05"}[zone_id]
        status = camera_stream_manager.status(camera_id).get("status")
        return status in {"ONLINE", "CONNECTED"}

    def _cold_route(self) -> str | None:
        if self._zone_available("Z4"):
            return "Z4"
        return "Z6" if self._zone_available("Z6") else None

    def _hot_route(self) -> str | None:
        if self._zone_available("Z5"):
            return "Z5"
        return "Z7" if self._zone_available("Z7") else None

    def set_zone_availability(self, zone_id: str, status: str, reason: str, username: str):
        if zone_id not in {"Z4", "Z5", "Z6", "Z7"}:
            raise ValueError("Availability can only be changed for the cold/hot water stages")
        if status not in {"AVAILABLE", "UNAVAILABLE", "CLEANING"}:
            raise ValueError("status must be AVAILABLE, UNAVAILABLE, or CLEANING")
        self._load_availability()
        updated_at = datetime.utcnow()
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

    def availability_snapshot(self) -> list[dict]:
        self._load_availability()
        rows = []
        for zone_id in ("Z4", "Z5", "Z6", "Z7"):
            with self._lock:
                override = self._availability.get(zone_id)
            rows.append(override or {
                "zone_id": zone_id,
                "status": "AVAILABLE" if self._zone_available(zone_id) else "UNAVAILABLE",
                "reason": "Camera health-derived; set an operator status to record cleaning or maintenance.",
                "updated_by": "system",
                "updated_at": None,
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
    def _capacity_available(db, basket_pk: int, zone_id: str) -> bool:
        count = db.scalar(select(GlobalBasket.id).where(
            GlobalBasket.current_zone == zone_id,
            GlobalBasket.status == "ACTIVE",
            GlobalBasket.id != basket_pk,
        ).limit(1))
        return count is None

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
                return None
            if not self._transition_allowed(db, basket, zone_id):
                return self._reject_transition(db, basket, camera_id, zone_id, at, detection)
            previous = basket.current_zone
            if previous:
                self._close_current_visit(db, basket, previous, at, detection)
                self._insert_event(
                    db, basket.id, f"ZONE_EXIT:{basket.basket_id}:{previous}:{self._visit_no(db, basket.id, previous)}",
                    "ZONE_EXIT", camera_id, previous, at, detection,
                )
            visit_no = self._visit_no(db, basket.id, zone_id) + 1
            self._insert_visit(db, basket.id, camera_id, zone_id, visit_no, at, detection)
            visited = list(state.get("visited_zones", []))
            visited.append(zone_id)
            state["visited_zones"] = visited
            route = list(state.get("route", []))
            route.append(zone_id)
            state["route"] = route
            versions = dict(state.get("zone_config_versions", {}))
            versions[zone_id] = detection.get("zone_config_version")
            state["zone_config_versions"] = versions
            state["basket_state"] = detection.get("class_name", state.get("basket_state"))
            basket.current_zone = zone_id
            basket.current_camera_id = camera_id
            basket.last_seen_at = at
            basket.confidence = float(detection["confidence"])
            basket.tracking_status = "TRACKING"
            basket.process_state = state
            self._insert_event(
                db, basket.id, f"ZONE_ENTER:{basket.basket_id}:{zone_id}:{visit_no}",
                "ZONE_ENTER", camera_id, zone_id, at, detection,
            )
            event = {
                "type": "global_live",
                "event": "zone_transition",
                "basket_id": basket.basket_id,
                "camera_id": camera_id,
                "from_zone": previous,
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
            self._close_current_visit(db, basket, zone_id, at, detection)
            visit_no = self._visit_no(db, basket.id, zone_id)
            self._insert_event(
                db, basket.id, f"ZONE_EXIT:{basket.basket_id}:{zone_id}:{visit_no}",
                "ZONE_EXIT", camera_id, zone_id, at, detection,
            )
            if was_active and basket.status == "COMPLETED":
                self._insert_event(
                    db, basket.id, f"PROCESS_COMPLETED:{basket.basket_id}",
                    "PROCESS_COMPLETED", camera_id, zone_id, at,
                    {"required_process_complete": True},
                )
            basket.current_zone = None
            basket.current_camera_id = camera_id
            basket.last_seen_at = at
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
        at = datetime.utcnow()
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

    @staticmethod
    def _confirm_link(db, basket_pk: int, camera_id: str, track_ref: str,
                      at: datetime, evidence: dict):
        rows = list(db.scalars(select(GlobalBasketLink).where(
            GlobalBasketLink.camera_id == camera_id,
            GlobalBasketLink.local_track_id == track_ref,
            GlobalBasketLink.link_status.in_(("PROPOSED", "CONFIRMED")),
        )))
        confirmed = None
        for row in rows:
            if row.global_basket_id == basket_pk:
                if confirmed is None:
                    confirmed = row
                    row.link_status = "CONFIRMED"
                    row.last_seen_at = at
                    row.evidence = evidence
                else:
                    row.link_status = "SUPERSEDED"
            else:
                row.link_status = "SUPERSEDED"
        if confirmed is not None:
            return
        latest = db.scalar(select(GlobalBasketLink).where(
            GlobalBasketLink.camera_id == camera_id,
            GlobalBasketLink.local_track_id == track_ref,
        ).order_by(GlobalBasketLink.link_generation.desc()).limit(1))
        generation = latest.link_generation + 1 if latest else 1
        db.add(GlobalBasketLink(
            global_basket_id=basket_pk,
            camera_id=camera_id,
            local_track_id=track_ref,
            link_generation=generation,
            confidence=float(evidence.get("confidence", (evidence.get("detection") or {}).get("confidence", 0))),
            link_status="CONFIRMED",
            first_seen_at=at,
            last_seen_at=at,
            evidence=evidence,
        ))

    @staticmethod
    def _review(db, key: str, review_type: str, candidates: list[str],
                reason: str, at: datetime, evidence: dict):
        review = db.scalar(select(GlobalIdentityReview).where(GlobalIdentityReview.review_key == key))
        if review is None:
            review = GlobalIdentityReview(
                review_key=key,
                review_type=review_type,
                status="PENDING",
                candidate_basket_ids=candidates,
                reason=reason,
                evidence=evidence,
                created_at=at,
            )
            db.add(review)
            db.flush()
        return {
            "type": "global_live",
            "event": "identity_review",
            "review_id": review.id,
            "status": review.status,
            "reason": review.reason,
            "candidates": review.candidate_basket_ids,
        }

    @staticmethod
    def _insert_event(db, basket_pk: int, event_key: str, event_type: str,
                      camera_id: str, zone_id: str | None, at: datetime, detail: dict):
        if db.scalar(select(GlobalBasketEvent.id).where(GlobalBasketEvent.event_key == event_key)):
            return
        db.add(GlobalBasketEvent(
            global_basket_id=basket_pk,
            event_key=event_key,
            event_type=event_type,
            camera_id=camera_id,
            zone_id=zone_id,
            occurred_at=at,
            detail=detail,
        ))

    @staticmethod
    def _insert_visit(db, basket_pk: int, camera_id: str, zone_id: str,
                      visit_no: int, at: datetime, evidence: dict):
        db.add(GlobalZoneVisit(
            global_basket_id=basket_pk,
            camera_id=camera_id,
            zone_id=zone_id,
            process_key=zone_id,
            visit_no=visit_no,
            entry_at=at,
            evidence=evidence,
        ))

    @staticmethod
    def _visit_no(db, basket_pk: int, zone_id: str) -> int:
        return len(list(db.scalars(select(GlobalZoneVisit).where(
            GlobalZoneVisit.global_basket_id == basket_pk,
            GlobalZoneVisit.zone_id == zone_id,
        ))))

    def _close_current_visit(self, db, basket: GlobalBasket, zone_id: str,
                             at: datetime, evidence: dict):
        visit = db.scalar(select(GlobalZoneVisit).where(
            GlobalZoneVisit.global_basket_id == basket.id,
            GlobalZoneVisit.zone_id == zone_id,
            GlobalZoneVisit.exit_at.is_(None),
        ).order_by(GlobalZoneVisit.visit_no.desc()).limit(1))
        if visit is not None:
            visit.exit_at = at
            visit.duration_s = max(0.0, (at - visit.entry_at).total_seconds())
            visit.evidence = dict(visit.evidence or {}, exit_evidence=evidence)
        if zone_id in {"Z5", "Z7"}:
            state = dict(basket.process_state or {})
            visited = set(state.get("visited_zones", []))
            complete = (
                "Z1" in visited
                and bool({"Z2", "Z3"} & visited)
                and bool({"Z4", "Z6"} & visited)
                and bool({"Z5", "Z7"} & visited)
            )
            state["required_process_complete"] = complete
            basket.process_state = state
            if complete:
                basket.status = "COMPLETED"
                basket.completed_at = at


global_live_coordinator = GlobalLiveCoordinator()
