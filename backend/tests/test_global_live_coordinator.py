from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalZoneCapacity,
    GlobalLiveZoneAvailabilityHistory,
    GlobalZoneVisit,
)
from app.database.models import Base
from app.services import global_live_coordinator as coordinator_module
from app.services.global_live_coordinator import GlobalLiveCoordinator
from app.services.global_live_runtime import _stable_class


@pytest.fixture
def isolated_store(monkeypatch):
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(engine, expire_on_commit=False, future=True)

    @contextmanager
    def session_scope():
        db = session_factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    monkeypatch.setattr(coordinator_module, "session_scope", session_scope)
    yield session_factory
    engine.dispose()


def _basket(number, zone, visited, at):
    return GlobalBasket(
        basket_id=f"BASKET-{at:%Y%m%d}-{number:04d}",
        batch_id=f"BATCH-{at:%Y%m%d}-001",
        current_zone=zone,
        status="ACTIVE",
        tracking_status="TRACKING",
        first_seen_at=at,
        last_seen_at=at,
        process_state={
            "basket_no": number,
            "visited_zones": visited,
            "route": visited,
            "required_process_zones": [],
            "required_process_complete": False,
        },
    )


def _batch_with_members(db, at, first, second, *, status="FORMED"):
    batch_id = first.batch_id
    db.add(GlobalLiveBatch(
        batch_id=batch_id,
        batch_date=at.date(),
        daily_sequence=int(batch_id.rsplit("-", 1)[1]),
        status=status,
        created_at=at,
    ))
    db.flush()
    db.add_all([
        GlobalLiveBatchMembership(
            batch_id=batch_id,
            global_basket_id=first.id,
            slot=1,
            joined_at=at,
        ),
        GlobalLiveBatchMembership(
            batch_id=batch_id,
            global_basket_id=second.id,
            slot=2,
            joined_at=at,
        ),
    ])


def test_unloaded_z1_sighting_never_creates_a_production_basket(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = datetime.utcnow()
    detection = {
        "confidence": 0.91,
        "bbox": [10, 20, 50, 80],
        "zone_id": "Z1",
        "zone_config_version": 3,
        "class_name": "unloaded_basket",
        "tracker_id": 7,
        "tracker_session": "session-a",
        "timestamp": at.isoformat() + "Z",
        "_identity_signature": [0.1, 0.2, 0.3],
    }

    for offset in (0.0, 0.7, 1.4, 2.1):
        item = {**detection, "timestamp": (at + timedelta(seconds=offset)).isoformat() + "Z"}
        coordinator.observe_frame("CAM-01", [item])

    with isolated_store() as db:
        assert db.scalar(select(GlobalBasket).limit(1)) is None
        assert db.scalar(select(GlobalBasketLink).limit(1)) is None


def test_z1_allocates_two_baskets_and_rejects_third(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = datetime.utcnow()
    detection = {
        "confidence": 0.94,
        "bbox": [10, 20, 50, 80],
        "zone_config_version": 3,
    }

    first = coordinator._create_z1_basket(
        "CAM-01", "session-a:1", detection, at, {"session-a:1"}
    )
    second = coordinator._create_z1_basket(
        "CAM-01",
        "session-a:2",
        detection,
        at + timedelta(seconds=1),
        {"session-a:1", "session-a:2"},
    )
    rejected = coordinator._create_z1_basket(
        "CAM-01",
        "session-a:3",
        detection,
        at + timedelta(seconds=2),
        {"session-a:1", "session-a:2", "session-a:3"},
    )

    with isolated_store() as db:
        baskets = list(db.scalars(select(GlobalBasket).order_by(GlobalBasket.first_seen_at)))
        links = list(db.scalars(select(GlobalBasketLink)))
        events = list(db.scalars(select(GlobalBasketEvent)))
        reviews = list(db.scalars(select(GlobalIdentityReview)))

    assert first is not None and second is not None and rejected is None
    assert [basket.basket_id for basket in baskets] == [
        f"BASKET-{at:%Y%m%d}-0001",
        f"BASKET-{at:%Y%m%d}-0002",
    ]
    assert [basket.process_state["basket_no"] for basket in baskets] == [1, 2]
    assert baskets[0].batch_id == baskets[1].batch_id == f"BATCH-{at:%Y%m%d}-001"
    assert all(basket.process_state["zone_config_versions"]["Z1"] == 3 for basket in baskets)
    assert len(links) == 2
    assert any(event.event_type == "CAPACITY_REJECTED" for event in events)
    assert not reviews


def test_new_z1_batch_does_not_reuse_an_existing_batch_slot(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = datetime.utcnow()
    detection = {"confidence": 0.9, "bbox": [1, 2, 30, 40], "zone_config_version": 1}
    coordinator._create_z1_basket("CAM-01", "session-a:1", detection, at, {"session-a:1"})
    coordinator._create_z1_basket(
        "CAM-01",
        "session-a:2",
        detection,
        at + timedelta(seconds=1),
        {"session-a:1", "session-a:2"},
    )
    with isolated_store.begin() as db:
        second = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == f"BASKET-{at:%Y%m%d}-0002"
        ))
        second.current_zone = "Z2"
        second.process_state = {**second.process_state, "visited_zones": ["Z1", "Z2"]}

    third = coordinator._create_z1_basket(
        "CAM-01",
        "session-b:3",
        detection,
        at + timedelta(seconds=2),
        {"session-a:1", "session-b:3"},
    )
    with isolated_store() as db:
        first = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == f"BASKET-{at:%Y%m%d}-0001"
        ))
        new_basket = db.get(GlobalBasket, third)
        assert coordinator._transition_allowed(db, first, "Z3")

    assert new_basket.basket_id == f"BASKET-{at:%Y%m%d}-0003"
    assert new_basket.batch_id == f"BATCH-{at:%Y%m%d}-002"
    assert new_basket.process_state["basket_no"] == 1


def test_independent_drain_entries_and_alternative_process_routes(isolated_store):
    coordinator = GlobalLiveCoordinator()
    coordinator._availability = {
        "Z4": {"status": "AVAILABLE"},
        "Z5": {"status": "AVAILABLE"},
        "Z6": {"status": "AVAILABLE"},
        "Z7": {"status": "AVAILABLE"},
    }
    coordinator._availability_loaded = True
    at = datetime.utcnow()
    with isolated_store() as db:
        first = _basket(1, "Z1", ["Z1"], at)
        second = _basket(2, "Z1", ["Z1"], at)
        first.process_state["required_process_zones"] = ["Z4", "Z5", "Z6", "Z7"]
        second.process_state["required_process_zones"] = ["Z4", "Z5", "Z6", "Z7"]
        db.add_all([first, second])
        db.flush()
        _batch_with_members(db, at, first, second)
        db.add_all([
            GlobalZoneCapacity(zone_id=zone, capacity=1, occupied=0, updated_at=at)
            for zone in ("Z4", "Z5", "Z6", "Z7")
        ])

        assert coordinator._transition_allowed(db, second, "Z2")
        assert coordinator._transition_allowed(db, first, "Z3")
        db.add_all([
            _basket(3, "Z2", ["Z1", "Z2"], at),
            _basket(4, "Z3", ["Z1", "Z3"], at),
        ])
        db.flush()
        assert not coordinator._transition_allowed(db, second, "Z2")
        assert not coordinator._transition_allowed(db, first, "Z3")

        first.current_zone = None
        first.process_state = {
            **first.process_state,
            "visited_zones": ["Z1", "Z3"],
        }
        assert coordinator._transition_allowed(db, first, "Z4")
        assert coordinator._transition_allowed(db, first, "Z6")

        first.current_zone = None
        first.process_state = {
            **first.process_state,
            "visited_zones": ["Z1", "Z3", "Z6"],
        }
        assert coordinator._transition_allowed(db, first, "Z5")
        assert coordinator._transition_allowed(db, first, "Z7")


def test_availability_snapshot_loads_zone_occupancy_without_per_zone_queries(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = datetime.utcnow()
    with isolated_store.begin() as db:
        db.add_all([
            _basket(1, "Z1", ["Z1"], at),
            _basket(2, "Z3", ["Z1", "Z3"], at),
        ])

    statements = []
    engine = isolated_store.kw["bind"]
    def capture_statement(_conn, _cursor, statement, _params, _context, _executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture_statement)
    try:
        snapshot = {row["zone_id"]: row for row in coordinator.availability_snapshot()}
    finally:
        event.remove(engine, "before_cursor_execute", capture_statement)

    assert snapshot["Z1"]["basket_ids"] == [f"BASKET-{at:%Y%m%d}-0001"]
    assert snapshot["Z3"]["basket_ids"] == [f"BASKET-{at:%Y%m%d}-0002"]
    assert sum(statement.lstrip().upper().startswith("SELECT") for statement in statements) <= 3


def test_uncertain_cross_camera_match_holds_identity_without_review_or_visit(isolated_store):
    coordinator = GlobalLiveCoordinator()
    coordinator._availability = {
        "Z4": {"status": "AVAILABLE"},
        "Z5": {"status": "AVAILABLE"},
        "Z6": {"status": "AVAILABLE"},
        "Z7": {"status": "AVAILABLE"},
    }
    coordinator._availability_loaded = True
    at = datetime.utcnow()
    with isolated_store.begin() as db:
        basket = _basket(1, "Z3", ["Z1", "Z3"], at)
        basket.process_state["required_process_zones"] = ["Z4"]
        basket.process_state["_identity_signature"] = [1.0, 0.0]
        db.add(basket)
        db.add(GlobalZoneCapacity(
            zone_id="Z4", capacity=1, occupied=0, updated_at=at,
        ))
        db.flush()
        basket_pk = basket.id
        basket_id = basket.basket_id

    result = coordinator._resolve_or_hold(
        "CAM-03",
        "new-session:9",
        {"confidence": 0.8},
        "Z4",
        at + timedelta(seconds=1),
    )

    with isolated_store() as db:
        baskets = list(db.scalars(select(GlobalBasket)))
        reviews = list(db.scalars(select(GlobalIdentityReview)))
        visits = list(db.scalars(select(GlobalZoneVisit)))
        links = list(db.scalars(select(GlobalBasketLink)))
        held = db.get(GlobalBasket, basket_pk)

    assert result is None
    assert len(baskets) == 1
    assert held.basket_id == basket_id
    assert held.tracking_status == "IDENTITY_HOLD"
    assert held.review_required is False
    assert held.review_reason is None
    assert not reviews
    assert not visits
    assert not links


def test_unconfigured_process_capacity_fails_closed(isolated_store):
    coordinator = GlobalLiveCoordinator()
    coordinator._availability = {zone: {"status": "AVAILABLE"} for zone in ("Z4", "Z5", "Z6", "Z7")}
    coordinator._availability_loaded = True
    at = datetime.utcnow()
    with isolated_store() as db:
        first = _basket(1, "Z3", ["Z1", "Z3"], at)
        second = _basket(2, "Z2", ["Z1", "Z2"], at)
        db.add_all([first, second])
        db.flush()
        _batch_with_members(db, at, first, second)
        assert not coordinator._transition_allowed(db, first, "Z4")


def test_zone_availability_persists_across_coordinator_restart(isolated_store, monkeypatch):
    coordinator = GlobalLiveCoordinator()
    coordinator.set_zone_availability("Z4", "CLEANING", "Scheduled cleaning", "operator")
    monkeypatch.setattr(
        coordinator_module.camera_stream_manager,
        "status",
        lambda camera_id: {"status": "ONLINE"},
    )

    restarted = GlobalLiveCoordinator()
    snapshot = {row["zone_id"]: row for row in restarted.availability_snapshot()}
    with isolated_store() as db:
        history = list(db.scalars(select(GlobalLiveZoneAvailabilityHistory)))

    assert snapshot["Z4"]["status"] == "CLEANING"
    assert snapshot["Z4"]["reason"] == "Scheduled cleaning"
    assert snapshot["Z4"]["updated_by"] == "operator"
    assert len(history) == 1


def test_process_completion_requires_all_configured_stages(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = datetime.utcnow()
    with isolated_store.begin() as db:
        complete = _basket(1, "Z5", ["Z1", "Z3", "Z4", "Z5"], at)
        incomplete = _basket(2, "Z5", ["Z1", "Z2", "Z5"], at)
        incomplete.batch_id = f"BATCH-{at:%Y%m%d}-002"
        complete.process_state["required_process_zones"] = ["Z4", "Z5"]
        incomplete.process_state["required_process_zones"] = ["Z4", "Z5"]
        db.add_all([complete, incomplete])
        db.flush()
        db.add_all([
            GlobalLiveBatch(
                batch_id=complete.batch_id,
                batch_date=at.date(),
                daily_sequence=1,
                status="FORMING",
                created_at=at,
            ),
            GlobalLiveBatch(
                batch_id=incomplete.batch_id,
                batch_date=at.date(),
                daily_sequence=2,
                status="FORMING",
                created_at=at,
            ),
        ])
        db.flush()
        db.add_all([
            GlobalLiveBatchMembership(
                batch_id=complete.batch_id,
                global_basket_id=complete.id,
                slot=1,
                joined_at=at,
            ),
            GlobalLiveBatchMembership(
                batch_id=incomplete.batch_id,
                global_basket_id=incomplete.id,
                slot=2,
                joined_at=at,
            ),
        ])
        db.add_all([
            GlobalZoneVisit(
                global_basket_id=complete.id,
                camera_id="CAM-04",
                zone_id="Z5",
                process_key="Z5",
                visit_no=1,
                entry_at=at,
            ),
            GlobalZoneVisit(
                global_basket_id=incomplete.id,
                camera_id="CAM-04",
                zone_id="Z5",
                process_key="Z5",
                visit_no=1,
                entry_at=at,
            ),
        ])
        complete_id, incomplete_id = complete.id, incomplete.id

    coordinator._exit_current_zone(
        complete_id, "CAM-04", {"confidence": 0.9}, at + timedelta(seconds=5)
    )
    coordinator._exit_current_zone(
        incomplete_id, "CAM-04", {"confidence": 0.9}, at + timedelta(seconds=5)
    )

    with isolated_store() as db:
        completed = db.get(GlobalBasket, complete_id)
        not_completed = db.get(GlobalBasket, incomplete_id)
        events = list(db.scalars(select(GlobalBasketEvent)))

    assert completed.status == "COMPLETED"
    assert completed.process_state["required_process_complete"] is True
    assert not_completed.status == "ACTIVE"
    assert not_completed.process_state["required_process_complete"] is False
    assert sum(event.event_type == "PROCESS_COMPLETED" for event in events) == 1


def test_tracker_classification_requires_consecutive_observations():
    states = {}
    assert _stable_class(states, 7, 0, 0.0) is None
    assert _stable_class(states, 7, 0, 0.1) is None
    assert _stable_class(states, 7, 0, 0.2) == 0
    assert _stable_class(states, 7, 1, 0.3) is None
    assert _stable_class(states, 7, 1, 0.4) is None
    assert _stable_class(states, 7, 1, 0.5) == 1
