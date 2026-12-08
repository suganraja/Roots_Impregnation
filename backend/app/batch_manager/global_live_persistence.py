"""Persistence service for the separate five-camera Global LIVE system.

This module writes only to the new global_live_* tables.
The legacy DbSink and Video Analysis tables are not modified.
"""
from __future__ import annotations

import threading
from datetime import datetime

from sqlalchemy import select

from ..core.config import get_settings
from ..database.models import Batch
from ..database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalZoneVisit,
)
from ..database.session import session_scope


_id_lock = threading.Lock()


def _next_number(values: list[str | None]) -> int:
    numbers = []
    for value in values:
        try:
            numbers.append(int(value.rsplit("-", 1)[1]))
        except (AttributeError, ValueError, IndexError):
            continue
    return max(numbers, default=0) + 1


def _event_once(session, basket_pk: int, event_key: str, event_type: str,
                camera_id: str | None, zone_id: str | None,
                occurred_at: datetime, detail: dict | None = None) -> bool:
    existing = session.scalar(
        select(GlobalBasketEvent.id).where(
            GlobalBasketEvent.event_key == event_key
        )
    )
    if existing is not None:
        return False

    session.add(GlobalBasketEvent(
        global_basket_id=basket_pk,
        event_key=event_key,
        event_type=event_type,
        camera_id=camera_id,
        zone_id=zone_id,
        occurred_at=occurred_at,
        detail=detail or {},
    ))
    return True


class GlobalLivePersistence:
    """Atomic ID allocation and persistence for Global LIVE baskets."""

    def create_coordinated_basket(
        self,
        session,
        entry_at: datetime,
        camera_id: str,
        zone_id: str,
        confidence: float,
        batch_id: str,
        basket_no: int,
        process_state: dict,
        evidence: dict | None = None,
    ) -> tuple[int, str]:
        if zone_id != "Z1" or basket_no not in {1, 2}:
            raise ValueError("Coordinated baskets must enter through Z1 in slot 1 or 2.")
        if not batch_id:
            raise ValueError("A batch ID is required for a coordinated basket.")

        with _id_lock:
            existing_ids = session.scalars(select(GlobalBasket.basket_id)).all()
            next_number = max(
                (
                    int(value.removeprefix("BASKET-"))
                    for value in existing_ids
                    if value.startswith("BASKET-")
                    and value.removeprefix("BASKET-").isdigit()
                ),
                default=0,
            ) + 1
            basket_id = f"BASKET-{next_number:03d}"
            basket = GlobalBasket(
                basket_id=basket_id,
                batch_id=batch_id,
                current_zone=zone_id,
                current_camera_id=camera_id,
                status="ACTIVE",
                tracking_status="TRACKING",
                confidence=float(confidence),
                first_seen_at=entry_at,
                last_seen_at=entry_at,
                process_state=process_state,
            )
            session.add(basket)
            session.flush()
            _event_once(
                session,
                basket.id,
                f"BASKET_CREATED:{basket_id}",
                "BASKET_CREATED",
                camera_id,
                zone_id,
                entry_at,
                {
                    "basket_id": basket_id,
                    "batch_id": batch_id,
                    "basket_no": basket_no,
                    "confidence": float(confidence),
                    "evidence": evidence or {},
                },
            )
            return basket.id, basket_id

    def create_basket(
        self,
        entry_at: datetime,
        camera_id: str,
        zone_id: str,
        confidence: float,
        first_seen_at: datetime | None = None,
        join_batch_id: str | None = None,
        evidence: dict | None = None,
    ) -> tuple[int, str, str, int]:
        cfg = get_settings()
        if zone_id != "Z1":
            raise ValueError(
                "A new Global LIVE basket can only be created after a confirmed Z1 entry."
            )
        first_seen_at = first_seen_at or entry_at

        with _id_lock:
            with session_scope() as session:
                basket_prefix = f"{cfg.batch_prefix}-{entry_at:%Y%m%d}-"
                old_basket_ids = list(session.scalars(
                    select(Batch.batch_id).where(
                        Batch.batch_id.like(basket_prefix + "%")
                    )
                ))
                global_basket_ids = list(session.scalars(
                    select(GlobalBasket.basket_id).where(
                        GlobalBasket.basket_id.like(basket_prefix + "%")
                    )
                ))
                basket_number = _next_number(old_basket_ids + global_basket_ids)
                basket_id = f"{basket_prefix}{basket_number:04d}"

                if join_batch_id:
                    members = list(session.scalars(
                        select(GlobalBasket).where(
                            GlobalBasket.batch_id == join_batch_id,
                            GlobalBasket.status == "ACTIVE",
                        )
                    ))
                    if len(members) != 1 or members[0].current_zone != "Z1":
                        raise ValueError(
                            "A Global LIVE batch can accept its second basket "
                            "only while exactly one active member remains in Z1."
                        )
                    batch_id = join_batch_id
                    basket_no = 2
                else:
                    group_prefix = f"{cfg.group_prefix}-{entry_at:%Y%m%d}-"
                    old_group_ids = list(session.scalars(
                        select(Batch.group_id).where(
                            Batch.group_id.like(group_prefix + "%")
                        ).distinct()
                    ))
                    global_group_ids = list(session.scalars(
                        select(GlobalBasket.batch_id).where(
                            GlobalBasket.batch_id.like(group_prefix + "%")
                        ).distinct()
                    ))
                    group_number = _next_number(old_group_ids + global_group_ids)
                    batch_id = f"{group_prefix}{group_number:03d}"
                    basket_no = 1

                basket = GlobalBasket(
                    basket_id=basket_id,
                    batch_id=batch_id,
                    current_zone=zone_id,
                    current_camera_id=camera_id,
                    status="ACTIVE",
                    tracking_status="TRACKING",
                    confidence=float(confidence),
                    first_seen_at=first_seen_at,
                    last_seen_at=entry_at,
                    review_required=False,
                    process_state={
                        "basket_no": basket_no,
                        "visited_zones": [],
                        "completed_processes": [],
                    },
                )
                session.add(basket)
                session.flush()

                _event_once(
                    session,
                    basket.id,
                    f"BASKET_CREATED:{basket_id}",
                    "BASKET_CREATED",
                    camera_id,
                    zone_id,
                    entry_at,
                    {
                        "basket_id": basket_id,
                        "batch_id": batch_id,
                        "basket_no": basket_no,
                        "confidence": float(confidence),
                        "evidence": evidence or {},
                    },
                )
                return basket.id, basket_id, batch_id, basket_no

    def update_basket(self, basket_pk: int, **fields) -> None:
        allowed = {
            "current_zone", "current_camera_id", "status", "tracking_status",
            "confidence", "last_seen_at", "completed_at",
            "review_required", "review_reason", "process_state",
        }
        invalid = set(fields) - allowed
        if invalid:
            raise ValueError(f"Unsupported GlobalBasket fields: {sorted(invalid)}")

        with session_scope() as session:
            basket = session.get(GlobalBasket, basket_pk)
            if basket is None:
                raise ValueError(f"Global basket not found: {basket_pk}")
            for key, value in fields.items():
                setattr(basket, key, value)

    def open_visit(
        self,
        basket_pk: int,
        camera_id: str,
        zone_id: str,
        process_key: str,
        visit_no: int,
        entry_at: datetime,
        evidence: dict | None = None,
        *,
        session=None,
    ) -> None:
        if session is None:
            with session_scope() as session:
                self.open_visit(
                    basket_pk, camera_id, zone_id, process_key, visit_no,
                    entry_at, evidence, session=session,
                )
            return
        existing = session.scalar(
            select(GlobalZoneVisit).where(
                GlobalZoneVisit.global_basket_id == basket_pk,
                GlobalZoneVisit.zone_id == zone_id,
                GlobalZoneVisit.visit_no == visit_no,
            )
        )
        if existing is None:
            session.add(GlobalZoneVisit(
                global_basket_id=basket_pk,
                camera_id=camera_id,
                zone_id=zone_id,
                process_key=process_key,
                visit_no=visit_no,
                entry_at=entry_at,
                evidence=evidence or {},
            ))
        elif existing.exit_at is not None:
            raise ValueError("Visit is closed; use a new visit_no.")

    def close_visit(
        self,
        basket_pk: int,
        zone_id: str,
        visit_no: int,
        exit_at: datetime,
        duration_s: float | None = None,
        evidence: dict | None = None,
        *,
        session=None,
    ) -> None:
        if session is None:
            with session_scope() as session:
                self.close_visit(
                    basket_pk, zone_id, visit_no, exit_at, duration_s,
                    evidence, session=session,
                )
            return
        visit = session.scalar(
            select(GlobalZoneVisit).where(
                GlobalZoneVisit.global_basket_id == basket_pk,
                GlobalZoneVisit.zone_id == zone_id,
                GlobalZoneVisit.visit_no == visit_no,
            )
        )
        if visit is None:
            raise ValueError(
                f"Global zone visit not found: basket={basket_pk}, "
                f"zone={zone_id}, visit={visit_no}"
            )
        if visit.exit_at is None:
            visit.exit_at = exit_at
            elapsed = (exit_at - visit.entry_at).total_seconds()
            visit.duration_s = max(
                0.0,
                float(duration_s if duration_s is not None else elapsed),
            )
            if evidence:
                visit.evidence = dict(visit.evidence or {}, exit_evidence=evidence)

    def record_event(
        self,
        basket_pk: int,
        event_key: str,
        event_type: str,
        occurred_at: datetime,
        camera_id: str | None = None,
        zone_id: str | None = None,
        detail: dict | None = None,
        *,
        session=None,
    ) -> bool:
        if session is not None:
            return _event_once(
                session, basket_pk, event_key, event_type,
                camera_id, zone_id, occurred_at, detail,
            )
        with session_scope() as session:
            return _event_once(
                session, basket_pk, event_key, event_type,
                camera_id, zone_id, occurred_at, detail,
            )

    def link_track(
        self,
        basket_pk: int,
        camera_id: str,
        local_track_id: int | str,
        confidence: float,
        seen_at: datetime,
        evidence: dict | None = None,
        link_status: str = "PROPOSED",
        *,
        session=None,
    ) -> tuple[int, int]:
        if link_status not in {"PROPOSED", "CONFIRMED"}:
            raise ValueError("link_status must be PROPOSED or CONFIRMED")

        if session is None:
            with session_scope() as session:
                return self.link_track(
                    basket_pk, camera_id, local_track_id, confidence, seen_at,
                    evidence, link_status, session=session,
                )

        track_key = str(local_track_id)
        rows = session.scalars(
            select(GlobalBasketLink)
            .where(
                GlobalBasketLink.camera_id == camera_id,
                GlobalBasketLink.local_track_id == track_key,
            )
            .order_by(GlobalBasketLink.link_generation)
        ).all()
        latest = rows[-1] if rows else None
        active = [
            row for row in rows
            if row.link_status in {"PROPOSED", "CONFIRMED"}
        ]
        same_basket = next(
            (
                row for row in reversed(rows)
                if row.global_basket_id == basket_pk
                and row.link_status in {"PROPOSED", "CONFIRMED"}
            ),
            None,
        )

        if same_basket is not None:
            same_basket.last_seen_at = seen_at
            same_basket.confidence = float(confidence)
            same_basket.evidence = evidence or same_basket.evidence or {}
            if link_status == "PROPOSED" and same_basket.link_status == "CONFIRMED":
                return same_basket.id, same_basket.link_generation
            if link_status == "CONFIRMED":
                same_basket.link_status = "CONFIRMED"
                for row in active:
                    if row.id != same_basket.id:
                        row.link_status = "SUPERSEDED"
            return same_basket.id, same_basket.link_generation

        if link_status == "CONFIRMED":
            for row in active:
                row.link_status = "SUPERSEDED"

        generation = (latest.link_generation + 1) if latest else 1
        link = GlobalBasketLink(
            global_basket_id=basket_pk,
            camera_id=camera_id,
            local_track_id=track_key,
            link_generation=generation,
            confidence=float(confidence),
            link_status=link_status,
            first_seen_at=seen_at,
            last_seen_at=seen_at,
            evidence=evidence or {},
        )
        session.add(link)
        session.flush()
        return link.id, generation

    def record_zone_transition(
        self,
        basket_pk: int,
        event_key: str,
        event_type: str,
        camera_id: str,
        zone_id: str,
        process_key: str,
        visit_no: int,
        occurred_at: datetime,
        confidence: float | None = None,
        current_zone_after: str | None = None,
        duration_s: float | None = None,
        evidence: dict | None = None,
        process_state: dict | None = None,
    ) -> bool:
        """Atomically persist a zone transition, visit and basket state."""
        if event_type not in ("ZONE_ENTER", "ZONE_EXIT"):
            raise ValueError("event_type must be ZONE_ENTER or ZONE_EXIT")

        with session_scope() as session:
            duplicate = session.scalar(
                select(GlobalBasketEvent.id).where(
                    GlobalBasketEvent.event_key == event_key
                )
            )
            if duplicate is not None:
                return False

            basket = session.get(GlobalBasket, basket_pk)
            if basket is None:
                raise ValueError(f"Global basket not found: {basket_pk}")

            visit = session.scalar(
                select(GlobalZoneVisit).where(
                    GlobalZoneVisit.global_basket_id == basket_pk,
                    GlobalZoneVisit.zone_id == zone_id,
                    GlobalZoneVisit.visit_no == visit_no,
                )
            )

            if event_type == "ZONE_ENTER":
                if visit is None:
                    session.add(GlobalZoneVisit(
                        global_basket_id=basket_pk,
                        camera_id=camera_id,
                        zone_id=zone_id,
                        process_key=process_key,
                        visit_no=visit_no,
                        entry_at=occurred_at,
                        evidence=evidence or {},
                    ))
                elif visit.exit_at is not None:
                    raise ValueError("Visit is closed; use a new visit_no.")
                basket.current_zone = zone_id
            else:
                if visit is None:
                    raise ValueError("Cannot close a visit that does not exist.")
                if visit.exit_at is None:
                    visit.exit_at = occurred_at
                    elapsed = (occurred_at - visit.entry_at).total_seconds()
                    visit.duration_s = max(
                        0.0,
                        float(duration_s if duration_s is not None else elapsed),
                    )
                basket.current_zone = current_zone_after

            basket.current_camera_id = camera_id
            basket.last_seen_at = occurred_at
            if confidence is not None:
                basket.confidence = float(confidence)
            if process_state is not None:
                basket.process_state = process_state

            session.add(GlobalBasketEvent(
                global_basket_id=basket_pk,
                event_key=event_key,
                event_type=event_type,
                camera_id=camera_id,
                zone_id=zone_id,
                occurred_at=occurred_at,
                detail=evidence or {},
            ))
            return True

    def create_identity_review(
        self,
        review_key: str,
        review_type: str,
        candidate_basket_ids: list[str],
        reason: str,
        created_at: datetime,
        evidence: dict | None = None,
        *,
        session=None,
    ) -> int:
        if session is None:
            with session_scope() as session:
                return self.create_identity_review(
                    review_key, review_type, candidate_basket_ids,
                    reason, created_at, evidence, session=session,
                )
        existing = session.scalar(
            select(GlobalIdentityReview).where(
                GlobalIdentityReview.review_key == review_key
            )
        )
        if existing is not None:
            return existing.id

        review = GlobalIdentityReview(
            review_key=review_key,
            review_type=review_type,
            status="PENDING",
            candidate_basket_ids=candidate_basket_ids,
            evidence=evidence or {},
            reason=reason,
            created_at=created_at,
        )
        session.add(review)
        session.flush()
        return review.id
