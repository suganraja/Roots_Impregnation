from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.core.time_utils import utc_now
from app.batch_manager.global_live_persistence import GlobalLivePersistence
from app.database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalZoneVisit,
)
from app.database.models import Base


@pytest.fixture
def isolated_store():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False, future=True)
    yield factory
    engine.dispose()


def _create_basket(persistence, session, at, basket_no):
    batch_id = f"BATCH-{at:%Y%m%d}-001"
    if session.get(GlobalLiveBatch, batch_id) is None:
        session.add(GlobalLiveBatch(
            batch_id=batch_id,
            batch_date=at.date(),
            daily_sequence=1,
            status="FORMING",
            created_at=at,
        ))
        session.flush()
    return persistence.create_coordinated_basket(
        session,
        at,
        "CAM-01",
        "Z1",
        0.9,
        batch_id,
        basket_no,
        {"basket_no": basket_no, "visited_zones": ["Z1"]},
    )


def test_coordinated_ids_events_and_tracker_sessions_are_idempotent(isolated_store):
    persistence = GlobalLivePersistence()
    at = utc_now()
    with isolated_store.begin() as db:
        first_pk, first_id = _create_basket(persistence, db, at, 1)
        second_pk, second_id = _create_basket(persistence, db, at, 2)

        assert first_id == f"BASKET-{at:%Y%m%d}-0001"
        assert second_id == f"BASKET-{at:%Y%m%d}-0002"
        assert persistence.record_event(
            first_pk, "OBSERVATION:once", "OBSERVATION", at, "CAM-01", "Z1",
            session=db,
        )
        assert not persistence.record_event(
            first_pk, "OBSERVATION:once", "OBSERVATION", at, "CAM-01", "Z1",
            session=db,
        )

        persistence.link_track(
            first_pk, "CAM-01", "session-a:7", 0.8, at, link_status="PROPOSED",
            session=db,
        )
        persistence.link_track(
            second_pk, "CAM-01", "session-a:7", 0.9, at, link_status="PROPOSED",
            session=db,
        )
        persistence.link_track(
            second_pk, "CAM-01", "session-a:7", 0.95, at, link_status="CONFIRMED",
            session=db,
        )
        persistence.link_track(
            second_pk, "CAM-01", "session-b:7", 0.95, at, link_status="CONFIRMED",
            session=db,
        )

    with isolated_store() as db:
        assert db.scalar(select(func.count()).select_from(GlobalBasketEvent).where(
            GlobalBasketEvent.event_key == "OBSERVATION:once"
        )) == 1
        session_a_links = list(db.scalars(
            select(GlobalBasketLink).where(
                GlobalBasketLink.camera_id == "CAM-01",
                GlobalBasketLink.local_track_id == "session-a:7",
            ).order_by(GlobalBasketLink.link_generation)
        ))
        session_b_links = list(db.scalars(
            select(GlobalBasketLink).where(
                GlobalBasketLink.camera_id == "CAM-01",
                GlobalBasketLink.local_track_id == "session-b:7",
            )
        ))

    assert [link.link_status for link in session_a_links] == ["SUPERSEDED", "CONFIRMED"]
    assert len(session_b_links) == 1
    assert session_b_links[0].link_status == "CONFIRMED"


def test_closed_zone_visit_cannot_be_reopened(isolated_store):
    persistence = GlobalLivePersistence()
    at = utc_now()
    with isolated_store.begin() as db:
        basket_pk, _ = _create_basket(persistence, db, at, 1)
        persistence.open_visit(
            basket_pk, "CAM-01", "Z1", "Z1", 1, at, session=db,
        )
        persistence.close_visit(
            basket_pk, "Z1", 1, at + timedelta(seconds=3), evidence={"exit": True},
            session=db,
        )

    with pytest.raises(ValueError, match="Visit is closed"):
        with isolated_store.begin() as db:
            persistence.open_visit(
                basket_pk, "CAM-01", "Z1", "Z1", 1, at, session=db,
            )

    with isolated_store() as db:
        visit = db.scalar(select(GlobalZoneVisit).where(
            GlobalZoneVisit.global_basket_id == basket_pk
        ))
    assert visit.exit_at == at + timedelta(seconds=3)
    assert visit.duration_s == 3
    assert visit.evidence["exit_evidence"] == {"exit": True}


def test_session_rollback_removes_basket_and_creation_event(isolated_store):
    persistence = GlobalLivePersistence()
    at = utc_now()

    with pytest.raises(RuntimeError, match="rollback"):
        with isolated_store.begin() as db:
            _create_basket(persistence, db, at, 1)
            raise RuntimeError("rollback")

    with isolated_store() as db:
        assert db.scalar(select(func.count()).select_from(GlobalBasket)) == 0
        assert db.scalar(select(func.count()).select_from(GlobalBasketEvent)) == 0
        assert db.scalar(select(func.count()).select_from(GlobalLiveBatch)) == 0


def test_identity_review_creation_is_idempotent_for_a_unique_event_key(isolated_store):
    persistence = GlobalLivePersistence()
    at = utc_now()
    with isolated_store.begin() as db:
        first_id, first_created = persistence.create_identity_review(
            "identity-event-key",
            "AMBIGUOUS_IDENTITY",
            ["BASKET-ONE"],
            "Ambiguous match",
            at,
            {"camera_id": "CAM-03"},
            session=db,
        )
        duplicate_id, duplicate_created = persistence.create_identity_review(
            "identity-event-key",
            "AMBIGUOUS_IDENTITY",
            ["BASKET-TWO"],
            "Duplicate observation",
            at + timedelta(seconds=1),
            {"camera_id": "CAM-03"},
            session=db,
        )
    with isolated_store() as db:
        reviews = list(db.scalars(select(GlobalIdentityReview)))
    assert first_id == duplicate_id
    assert first_created is True
    assert duplicate_created is False
    assert len(reviews) == 1
    assert reviews[0].candidate_basket_ids == ["BASKET-ONE"]
