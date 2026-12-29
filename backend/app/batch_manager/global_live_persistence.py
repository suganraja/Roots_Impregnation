"""Persistence service for the separate five-camera Global LIVE system.

This module writes only to the new global_live_* tables.
The legacy DbSink and Video Analysis tables are not modified.
"""
from __future__ import annotations

import threading
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalZoneVisit,
)
from ..database.session import session_scope
from .global_live_ids import daily_identifier, next_daily_number


_id_lock = threading.Lock()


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

    def create_batch(self, session, entry_at: datetime) -> str:
        with _id_lock:
            sequences = session.scalars(
                select(GlobalLiveBatch.daily_sequence).where(
                    GlobalLiveBatch.batch_date == entry_at.date()
                )
            ).all()
            number = max(sequences, default=0) + 1
            batch_id = daily_identifier("BATCH", entry_at, number, 3)
            session.add(GlobalLiveBatch(
                batch_id=batch_id,
                batch_date=entry_at.date(),
                daily_sequence=number,
                status="FORMING",
                created_at=entry_at,
            ))
            session.flush()
            return batch_id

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
            batch = session.get(GlobalLiveBatch, batch_id)
            if batch is None or batch.status != "FORMING":
                raise ValueError("The Global LIVE batch is not accepting baskets.")
            members = list(session.scalars(
                select(GlobalLiveBatchMembership)
                .where(GlobalLiveBatchMembership.batch_id == batch_id)
                .order_by(GlobalLiveBatchMembership.slot)
            ))
            expected_slot = 1 if not members else 2
            if basket_no != expected_slot or len(members) >= 2:
                raise ValueError("A Global LIVE batch accepts exactly slots 1 and 2.")
            if members:
                first_basket = session.get(GlobalBasket, members[0].global_basket_id)
                if (
                    members[0].slot != 1
                    or first_basket is None
                    or first_basket.status != "ACTIVE"
                    or first_basket.current_zone != "Z1"
                ):
                    raise ValueError(
                        "The second basket can join only while slot 1 is active in Z1."
                    )

            existing_ids = session.scalars(
                select(GlobalBasket.basket_id).where(
                    GlobalBasket.basket_id.like(f"BASKET-{entry_at:%Y%m%d}-%")
                )
            ).all()
            basket_number = next_daily_number("BASKET", entry_at, existing_ids)
            basket_id = daily_identifier("BASKET", entry_at, basket_number, 4)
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
            session.add(GlobalLiveBatchMembership(
                batch_id=batch_id,
                global_basket_id=basket.id,
                slot=basket_no,
                joined_at=entry_at,
            ))
            if basket_no == 2:
                batch.status = "FORMED"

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
        if zone_id != "Z1":
            raise ValueError(
                "A new Global LIVE basket can only be created after a confirmed Z1 entry."
            )
        first_seen_at = first_seen_at or entry_at

        with session_scope() as session:
            if join_batch_id:
                batch_id = join_batch_id
                basket_no = 2
            else:
                batch_id = self.create_batch(session, entry_at)
                basket_no = 1
            state = {
                "basket_no": basket_no,
                "visited_zones": ["Z1"],
                "route": [],
                "required_process_zones": [],
                "required_process_complete": False,
            }
            basket_pk, basket_id = self.create_coordinated_basket(
                session,
                entry_at,
                camera_id,
                zone_id,
                confidence,
                batch_id,
                basket_no,
                state,
                evidence,
            )
            if first_seen_at != entry_at:
                session.get(GlobalBasket, basket_pk).first_seen_at = first_seen_at
            return basket_pk, basket_id, batch_id, basket_no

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
            other_open = session.scalar(
                select(GlobalZoneVisit.id).where(
                    GlobalZoneVisit.global_basket_id == basket_pk,
                    GlobalZoneVisit.exit_at.is_(None),
                )
            )
            if other_open is not None:
                raise ValueError(
                    f"Basket {basket_pk} already has an open visit; close it before opening {zone_id}#{visit_no}."
                )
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
    ) -> tuple[int, bool]:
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
            return existing.id, False

        review = GlobalIdentityReview(
            review_key=review_key,
            review_type=review_type,
            status="PENDING",
            candidate_basket_ids=candidate_basket_ids,
            evidence=evidence or {},
            reason=reason,
            created_at=created_at,
        )
        try:
            with session.begin_nested():
                session.add(review)
                session.flush()
        except IntegrityError:
            existing = session.scalar(
                select(GlobalIdentityReview).where(
                    GlobalIdentityReview.review_key == review_key
                )
            )
            if existing is None:
                raise
            return existing.id, False
        return review.id, True
