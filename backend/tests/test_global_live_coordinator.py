from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.core.time_utils import utc_now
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

    class CommittingSessionFactory:
        def __call__(self):
            return CommittingSession(session_factory())

        def begin(self):
            return CommittingSession(session_factory())

    CommittingSessionFactory.kw = {"bind": engine}
    CommittingSessionFactory.bind = engine

    class CommittingSession:
        def __init__(self, session):
            self._session = session

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            if exc_type is None:
                self._session.commit()
            else:
                self._session.rollback()
            self._session.close()

        def __getattr__(self, name):
            return getattr(self._session, name)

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
    yield CommittingSessionFactory()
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
    at = utc_now()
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
    at = utc_now()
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
    at = utc_now()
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
        first = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == f"BASKET-{at:%Y%m%d}-0001"
        ))
        second.current_zone = "Z2"
        second.process_state = {**second.process_state, "visited_zones": ["Z1", "Z2"]}
        slot_two_visit = db.scalar(select(GlobalZoneVisit).where(
            GlobalZoneVisit.global_basket_id == second.id,
            GlobalZoneVisit.zone_id == "Z1",
        ))
        slot_two_visit.exit_at = at + timedelta(seconds=1.5)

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
        assert coordinator._transition_allowed(
            db, first, "Z3", at=at + timedelta(seconds=2)
        )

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
    at = utc_now()
    with isolated_store() as db:
        first = _basket(1, "Z1", ["Z1"], at)
        second = _basket(2, "Z1", ["Z1"], at)
        first.process_state["required_process_zones"] = ["Z4", "Z5", "Z6"]
        second.process_state["required_process_zones"] = ["Z4", "Z5", "Z7"]
        db.add_all([first, second])
        db.flush()
        _batch_with_members(db, at, first, second)
        db.add_all([
            GlobalZoneVisit(
                global_basket_id=first.id, camera_id="CAM-01", zone_id="Z1",
                process_key="Z1", visit_no=1, entry_at=at,
            ),
            GlobalZoneVisit(
                global_basket_id=second.id, camera_id="CAM-01", zone_id="Z1",
                process_key="Z1", visit_no=1, entry_at=at + timedelta(seconds=1),
                exit_at=at + timedelta(seconds=2),
            ),
        ])
        db.add_all([
            GlobalZoneCapacity(zone_id=zone, capacity=1, occupied=0, updated_at=at)
            for zone in ("Z4", "Z5", "Z6", "Z7")
        ])

        assert coordinator._transition_allowed(
            db, second, "Z2", at=at + timedelta(seconds=3)
        )
        assert coordinator._transition_allowed(
            db, first, "Z3", at=at + timedelta(seconds=3)
        )
        db.add_all([
            _basket(3, "Z2", ["Z1", "Z2"], at),
            _basket(4, "Z3", ["Z1", "Z3"], at),
        ])
        db.flush()
        assert not coordinator._transition_allowed(
            db, second, "Z2", at=at + timedelta(seconds=3)
        )
        assert not coordinator._transition_allowed(
            db, first, "Z3", at=at + timedelta(seconds=3)
        )

        first.current_zone = None
        first.process_state = {
            **first.process_state,
            "visited_zones": ["Z1", "Z3"],
        }
        assert coordinator._transition_allowed(db, first, "Z4", at=at + timedelta(seconds=3))
        assert coordinator._transition_allowed(db, first, "Z6", at=at + timedelta(seconds=3))
        assert not coordinator._transition_allowed(db, first, "Z7", at=at + timedelta(seconds=3))

        first.current_zone = None
        first.process_state = {
            **first.process_state,
            "visited_zones": ["Z1", "Z3", "Z6"],
        }
        assert coordinator._transition_allowed(db, first, "Z5", at=at + timedelta(seconds=3))
        second.current_zone = None
        second.process_state = {
            **second.process_state,
            "visited_zones": ["Z1", "Z2"],
        }
        assert coordinator._transition_allowed(db, second, "Z7", at=at + timedelta(seconds=3))


def test_availability_snapshot_loads_zone_occupancy_without_per_zone_queries(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = utc_now()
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


def test_uncertain_cross_camera_match_creates_review_and_holds_eligible_candidate(isolated_store):
    coordinator = GlobalLiveCoordinator()
    coordinator._availability = {
        "Z4": {"status": "AVAILABLE"},
        "Z5": {"status": "AVAILABLE"},
        "Z6": {"status": "AVAILABLE"},
        "Z7": {"status": "AVAILABLE"},
    }
    coordinator._availability_loaded = True
    at = utc_now()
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
    assert held.review_required is True
    assert held.review_reason
    assert len(reviews) == 1
    assert reviews[0].candidate_basket_ids == [basket_id]
    assert not visits
    assert not links


def test_ambiguous_z1_candidate_creates_review_without_duplicate_basket(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = utc_now()
    with isolated_store() as db:
        existing = _basket(1, "Z1", ["Z1"], at)
        db.add(existing)
        db.flush()
        db.add(GlobalBasketLink(
            global_basket_id=existing.id,
            camera_id="CAM-01",
            local_track_id="previous-session:1",
            link_generation=1,
            confidence=0.9,
            link_status="CONFIRMED",
            first_seen_at=at,
            last_seen_at=at,
        ))
        existing_id = existing.id

    result = coordinator._create_z1_basket(
        "CAM-01",
        "new-session:2",
        {"confidence": 0.9, "class_name": "loaded_basket"},
        at + timedelta(seconds=1),
        {"new-session:2"},
    )
    with isolated_store() as db:
        baskets = list(db.scalars(select(GlobalBasket)))
        reviews = list(db.scalars(select(GlobalIdentityReview)))
        links = list(db.scalars(select(GlobalBasketLink)))
        existing = db.get(GlobalBasket, existing_id)
    assert result is None
    assert len(baskets) == 1
    assert len(reviews) == 1
    assert reviews[0].candidate_basket_ids == [baskets[0].basket_id]
    assert existing.tracking_status == "IDENTITY_HOLD"
    assert existing.review_required is True
    assert not any(link.local_track_id == "new-session:2" for link in links)


def test_factory_process_capacity_is_used_without_rewriting_legacy_capacity(
    isolated_store, monkeypatch
):
    coordinator = GlobalLiveCoordinator()
    coordinator._availability = {zone: {"status": "AVAILABLE"} for zone in ("Z4", "Z5", "Z6", "Z7")}
    coordinator._availability_loaded = True
    at = utc_now()
    with isolated_store() as db:
        first = _basket(1, "Z3", ["Z1", "Z3"], at)
        first.process_state["required_process_zones"] = ["Z4"]
        second = _basket(2, "Z2", ["Z1", "Z2"], at)
        second.current_zone = "Z4"
        db.add_all([first, second])
        db.flush()
        _batch_with_members(db, at, first, second)
        db.add(GlobalZoneCapacity(
            zone_id="Z4", capacity=8, occupied=7, updated_at=at,
        ))
        assert not coordinator._transition_allowed(db, first, "Z4", at=at)

    published = []
    monkeypatch.setattr(coordinator_module.hub, "publish", published.append)
    result = coordinator.set_zone_capacity("Z4", 1, "operator")
    with isolated_store() as db:
        legacy = db.get(GlobalZoneCapacity, "Z4")
        assert legacy.capacity == 8
        assert legacy.occupied == 7
    assert result == {
        "zone_id": "Z4",
        "capacity": 1,
        "occupancy": 1,
        "capacity_configured": True,
        "updated_by": None,
        "updated_at": None,
    }
    assert not published

    snapshot = {row["zone_id"]: row for row in coordinator.availability_snapshot()}
    assert {zone: snapshot[zone]["capacity"] for zone in snapshot} == {
        "Z1": 2, "Z2": 1, "Z3": 1, "Z4": 1, "Z5": 1, "Z6": 1, "Z7": 1,
    }

    with pytest.raises(ValueError, match="factory-defined capacity"):
        coordinator.set_zone_capacity("Z4", 2, "operator")


def test_route_allows_any_cold_hot_combination(isolated_store):
    coordinator = GlobalLiveCoordinator()
    coordinator._availability = {
        zone: {"status": "AVAILABLE"} for zone in ("Z4", "Z5", "Z6", "Z7")
    }
    coordinator._availability_loaded = True
    at = utc_now()
    with isolated_store() as db:
        basket = _basket(1, "Z1", ["Z1"], at)
        db.add(basket)
        basket_id = basket.basket_id

    assert coordinator.set_basket_route(basket_id, ["Z6"], "admin")[
        "required_process_zones"
    ] == ["Z6"]
    assert coordinator.set_basket_route(basket_id, [], "admin")[
        "required_process_zones"
    ] == []
    assert coordinator.set_basket_route(basket_id, ["Z6", "Z7"], "admin")[
        "required_process_zones"
    ] == ["Z6", "Z7"]
    coordinator.set_basket_route(basket_id, [], "admin")
    with isolated_store() as db:
        basket = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == basket_id,
        ))
    assert basket.process_state["required_process_zones"] == []


def test_invalid_z1_exit_latches_lifo_hold_without_restamping_visit(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = utc_now()
    with isolated_store() as db:
        first = _basket(1, "Z1", ["Z1"], at)
        second = _basket(2, "Z1", ["Z1"], at + timedelta(seconds=1))
        db.add_all([first, second])
        db.flush()
        _batch_with_members(db, at, first, second)
        db.add_all([
            GlobalZoneVisit(
                global_basket_id=first.id, camera_id="CAM-01", zone_id="Z1",
                process_key="Z1", visit_no=1, entry_at=at,
            ),
            GlobalZoneVisit(
                global_basket_id=second.id, camera_id="CAM-01", zone_id="Z1",
                process_key="Z1", visit_no=1, entry_at=at + timedelta(seconds=1),
            ),
        ])
        db.add(GlobalBasketLink(
            global_basket_id=first.id,
            camera_id="CAM-01",
            local_track_id="slot-one:1",
            link_generation=1,
            confidence=0.9,
            link_status="CONFIRMED",
            first_seen_at=at,
            last_seen_at=at,
        ))
        first_id = first.id
        second_id = second.id

    rejected_at = at + timedelta(seconds=2)
    event = coordinator._exit_current_zone(
        first_id, "CAM-01", {"confidence": 0.9}, rejected_at
    )
    assert event and event[0]["event"] == "lifo_violation"

    with isolated_store() as db:
        slot_two_visit = db.scalar(select(GlobalZoneVisit).where(
            GlobalZoneVisit.global_basket_id == second_id,
            GlobalZoneVisit.zone_id == "Z1",
        ))
        slot_two_visit.exit_at = at + timedelta(seconds=3)

    coordinator._heartbeat(
        "CAM-01", "slot-one:1", at + timedelta(seconds=3.5),
        {"confidence": 0.9, "class_name": "loaded_basket"},
    )
    coordinator.mark_camera_lost("CAM-01")
    coordinator._exit_current_zone(
        first_id, "CAM-01", {"confidence": 0.9}, at + timedelta(seconds=4)
    )
    assert coordinator._enter_zone(
        first_id,
        "CAM-02",
        "slot-one:1",
        {"confidence": 0.9, "class_name": "loaded_basket"},
        "Z3",
        at + timedelta(seconds=5),
    ) is None
    with isolated_store() as db:
        first = db.get(GlobalBasket, first_id)
        visit = db.scalar(select(GlobalZoneVisit).where(
            GlobalZoneVisit.global_basket_id == first_id,
            GlobalZoneVisit.zone_id == "Z1",
        ))
        violations = list(db.scalars(select(GlobalBasketEvent).where(
            GlobalBasketEvent.event_type == "Z1_LIFO_VIOLATION",
        )))
    assert first.tracking_status == "LIFO_HOLD"
    assert first.current_zone == "Z1"
    assert first.process_state["z1_lifo_violation"]["observed_at"] == rejected_at.isoformat()
    assert visit.exit_at is None
    assert len(violations) == 1


def test_slot_two_persisted_exit_proves_slot_one_lifo_progression(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = utc_now()
    with isolated_store() as db:
        first = _basket(1, "Z1", ["Z1"], at)
        second = _basket(2, None, ["Z1"], at + timedelta(seconds=1))
        db.add_all([first, second])
        db.flush()
        _batch_with_members(db, at, first, second)
        db.add_all([
            GlobalZoneVisit(
                global_basket_id=first.id, camera_id="CAM-01", zone_id="Z1",
                process_key="Z1", visit_no=1, entry_at=at,
            ),
            GlobalZoneVisit(
                global_basket_id=second.id, camera_id="CAM-01", zone_id="Z1",
                process_key="Z1", visit_no=1, entry_at=at + timedelta(seconds=1),
                exit_at=at + timedelta(seconds=2),
            ),
        ])
        first_id = first.id

    exit_at = at + timedelta(seconds=3)
    exit_events = coordinator._exit_current_zone(
        first_id, "CAM-01", {"confidence": 0.9}, exit_at
    )
    transition = coordinator._enter_zone(
        first_id,
        "CAM-02",
        "slot-one-drain:1",
        {"confidence": 0.9, "class_name": "loaded_basket"},
        "Z3",
        at + timedelta(seconds=4),
    )
    with isolated_store() as db:
        first = db.get(GlobalBasket, first_id)
        visit = db.scalar(select(GlobalZoneVisit).where(
            GlobalZoneVisit.global_basket_id == first_id,
            GlobalZoneVisit.zone_id == "Z1",
        ))
        violations = list(db.scalars(select(GlobalBasketEvent).where(
            GlobalBasketEvent.event_type == "Z1_LIFO_VIOLATION",
        )))
    assert exit_events and exit_events[0]["event"] == "zone_exit"
    assert transition and transition["to_zone"] == "Z3"
    assert visit.exit_at == exit_at
    assert first.current_zone == "Z3"
    assert first.tracking_status == "TRACKING"
    assert not violations


def test_unassigned_single_basket_is_not_marked_as_lifo_violation(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = utc_now()
    with isolated_store() as db:
        basket = _basket(1, "Z1", ["Z1"], at)
        db.add(basket)
        db.flush()
        db.add(GlobalZoneVisit(
            global_basket_id=basket.id, camera_id="CAM-01", zone_id="Z1",
            process_key="Z1", visit_no=1, entry_at=at,
        ))
        basket_id = basket.id

    coordinator._exit_current_zone(
        basket_id, "CAM-01", {"confidence": 0.9}, at + timedelta(seconds=1)
    )
    with isolated_store() as db:
        basket = db.get(GlobalBasket, basket_id)
        visit = db.scalar(select(GlobalZoneVisit).where(
            GlobalZoneVisit.global_basket_id == basket_id,
            GlobalZoneVisit.zone_id == "Z1",
        ))
    assert basket.tracking_status == "TRACKING"
    assert visit.exit_at == at + timedelta(seconds=1)


def test_missing_slot_visit_evidence_rejects_exit_without_fabricating_lifo_violation(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = utc_now()
    with isolated_store() as db:
        first = _basket(1, "Z1", ["Z1"], at)
        second = _basket(2, "Z1", ["Z1"], at + timedelta(seconds=1))
        db.add_all([first, second])
        db.flush()
        _batch_with_members(db, at, first, second)
        first_visit = GlobalZoneVisit(
            global_basket_id=first.id, camera_id="CAM-01", zone_id="Z1",
            process_key="Z1", visit_no=1, entry_at=at,
        )
        db.add(first_visit)
        first_id = first.id

    events = coordinator._exit_current_zone(
        first_id, "CAM-01", {"confidence": 0.9}, at + timedelta(seconds=2)
    )
    with isolated_store() as db:
        first = db.get(GlobalBasket, first_id)
        visit = db.scalar(select(GlobalZoneVisit).where(
            GlobalZoneVisit.global_basket_id == first_id,
            GlobalZoneVisit.zone_id == "Z1",
        ))
        violations = list(db.scalars(select(GlobalBasketEvent).where(
            GlobalBasketEvent.event_type == "Z1_LIFO_VIOLATION",
        )))
    assert events and events[0]["event"] == "transition_rejected"
    assert first.tracking_status == "TRACKING"
    assert first.process_state.get("z1_lifo_violation") is None
    assert visit.exit_at is None
    assert not violations


def test_resolved_identity_review_does_not_suppress_new_episode(isolated_store):
    coordinator = GlobalLiveCoordinator()
    coordinator._availability = {
        zone: {"status": "AVAILABLE"} for zone in ("Z4", "Z5", "Z6", "Z7")
    }
    coordinator._availability_loaded = True
    at = utc_now()
    with isolated_store() as db:
        basket = _basket(1, "Z3", ["Z1", "Z3"], at)
        basket.process_state["required_process_zones"] = ["Z4"]
        basket.process_state["_identity_signature"] = [1.0, 0.0]
        db.add(basket)
        db.flush()
        basket_id = basket.basket_id

    evidence = {"confidence": 0.8}
    coordinator._resolve_or_hold(
        "CAM-03", "new-session:9", evidence, "Z4", at + timedelta(seconds=1)
    )
    coordinator._resolve_or_hold(
        "CAM-03", "new-session:9", evidence, "Z4", at + timedelta(seconds=1.5)
    )
    with isolated_store() as db:
        pending_reviews = list(db.scalars(select(GlobalIdentityReview)))
        assert len(pending_reviews) == 1
        first_review = pending_reviews[0]
        first_review_id = first_review.id
        candidate = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == basket_id,
        ))
        assert candidate.review_required is True

    coordinator.resolve_review(first_review_id, None, False)
    coordinator._resolve_or_hold(
        "CAM-03", "new-session:9", evidence, "Z4", at + timedelta(seconds=2)
    )
    with isolated_store() as db:
        reviews = list(db.scalars(
            select(GlobalIdentityReview).order_by(GlobalIdentityReview.id)
        ))
        candidate = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == basket_id,
        ))
    assert [review.status for review in reviews] == ["REJECTED", "PENDING"]
    assert reviews[0].review_key != reviews[1].review_key
    assert candidate.tracking_status == "IDENTITY_HOLD"


def test_ineligible_identity_candidate_is_not_held_or_reviewed(isolated_store):
    coordinator = GlobalLiveCoordinator()
    coordinator._availability = {
        zone: {"status": "AVAILABLE"} for zone in ("Z4", "Z5", "Z6", "Z7")
    }
    coordinator._availability_loaded = True
    at = utc_now()
    with isolated_store() as db:
        candidate = _basket(1, "Z3", ["Z1", "Z3"], at)
        candidate.process_state["required_process_zones"] = ["Z4"]
        occupying = _basket(2, "Z4", ["Z1", "Z3", "Z4"], at)
        # Occupying basket-ku vera manual route: automatic mode-la adhu relink candidate aagum
        occupying.process_state["required_process_zones"] = ["Z5"]
        db.add_all([candidate, occupying])
        db.flush()
        candidate_id = candidate.id

    result = coordinator._resolve_or_hold(
        "CAM-03",
        "capacity-blocked:1",
        {"confidence": 0.8},
        "Z4",
        at + timedelta(seconds=1),
    )
    with isolated_store() as db:
        candidate = db.get(GlobalBasket, candidate_id)
        reviews = list(db.scalars(select(GlobalIdentityReview)))
    assert result is None
    assert candidate.tracking_status == "TRACKING"
    assert candidate.review_required is False
    assert not reviews


def test_rejecting_one_review_preserves_another_pending_hold(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = utc_now()
    with isolated_store() as db:
        basket = _basket(1, "Z3", ["Z1", "Z3"], at)
        basket.tracking_status = "IDENTITY_HOLD"
        basket.review_required = True
        db.add(basket)
        db.flush()
        reviews = [
            GlobalIdentityReview(
                review_key=f"pending-review-{index}",
                review_type="AMBIGUOUS_IDENTITY",
                status="PENDING",
                candidate_basket_ids=[basket.basket_id],
                reason="Candidate is held",
                evidence={"camera_id": f"CAM-0{index}", "tracker": f"session:{index}"},
                created_at=at + timedelta(seconds=index),
            )
            for index in (1, 2)
        ]
        db.add_all(reviews)
        db.flush()
        review_ids = [review.id for review in reviews]
        basket_id = basket.basket_id

    coordinator.resolve_review(review_ids[0], None, False)
    with isolated_store() as db:
        basket = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == basket_id,
        ))
    assert basket.tracking_status == "IDENTITY_HOLD"
    assert basket.review_required is True

    coordinator.resolve_review(review_ids[1], None, False)
    with isolated_store() as db:
        basket = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == basket_id,
        ))
        links = list(db.scalars(select(GlobalBasketLink)))
    assert basket.tracking_status == "TRACKING"
    assert basket.review_required is False
    assert not links


def test_identity_confirmation_links_and_enters_zone_in_one_transaction(isolated_store):
    coordinator = GlobalLiveCoordinator()
    coordinator._availability = {
        zone: {"status": "AVAILABLE"} for zone in ("Z4", "Z5", "Z6", "Z7")
    }
    coordinator._availability_loaded = True
    at = utc_now()
    with isolated_store() as db:
        basket = _basket(1, "Z3", ["Z1", "Z3"], at)
        basket.process_state["required_process_zones"] = ["Z4"]
        basket.tracking_status = "IDENTITY_HOLD"
        basket.review_required = True
        basket.review_reason = "Ambiguous identity"
        db.add(basket)
        db.flush()
        db.add(GlobalZoneVisit(
            global_basket_id=basket.id, camera_id="CAM-02", zone_id="Z3",
            process_key="Z3", visit_no=1, entry_at=at,
        ))
        review = GlobalIdentityReview(
            review_key="confirm-followup-atomic",
            review_type="AMBIGUOUS_IDENTITY",
            status="PENDING",
            candidate_basket_ids=[basket.basket_id],
            reason="Manual identity confirmation",
            evidence={
                "camera_id": "CAM-03",
                "tracker": "session:14",
                "zone_id": "Z4",
                "detection": {"confidence": 0.9, "class_name": "loaded_basket"},
            },
            created_at=at,
        )
        db.add(review)
        db.flush()
        basket_id = basket.basket_id
        review_id = review.id

    result = coordinator.resolve_review(review_id, basket_id, True)
    with isolated_store() as db:
        review = db.get(GlobalIdentityReview, review_id)
        basket = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == basket_id,
        ))
        link = db.scalar(select(GlobalBasketLink).where(
            GlobalBasketLink.local_track_id == "session:14",
        ))
        visit = db.scalar(select(GlobalZoneVisit).where(
            GlobalZoneVisit.global_basket_id == basket.id,
            GlobalZoneVisit.zone_id == "Z4",
        ))
        drain_visit = db.scalar(select(GlobalZoneVisit).where(
            GlobalZoneVisit.global_basket_id == basket.id,
            GlobalZoneVisit.zone_id == "Z3",
        ))
    assert result["status"] == "CONFIRMED"
    assert review.status == "CONFIRMED"
    assert link.global_basket_id == basket.id
    assert link.link_status == "CONFIRMED"
    assert basket.current_zone == "Z4"
    assert basket.review_required is False
    assert visit is not None
    assert drain_visit.exit_at is not None


def test_identity_confirmation_rolls_back_link_when_followup_transition_fails(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = utc_now()
    with isolated_store() as db:
        basket = _basket(1, "Z3", ["Z1", "Z3"], at)
        basket.process_state["required_process_zones"] = ["Z5"]
        db.add(basket)
        db.flush()
        review = GlobalIdentityReview(
            review_key="confirm-followup-rollback",
            review_type="AMBIGUOUS_IDENTITY",
            status="PENDING",
            candidate_basket_ids=[basket.basket_id],
            reason="Manual identity confirmation",
            evidence={
                "camera_id": "CAM-03",
                "tracker": "session:12",
                "zone_id": "Z4",
                "detection": {"confidence": 0.9},
            },
            created_at=at,
        )
        db.add(review)
        db.flush()
        basket_id = basket.basket_id
        review_id = review.id

    with pytest.raises(ValueError, match="no longer eligible"):
        coordinator.resolve_review(review_id, basket_id, True)
    with isolated_store() as db:
        review = db.get(GlobalIdentityReview, review_id)
        links = list(db.scalars(select(GlobalBasketLink)))
        basket = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == basket_id,
        ))
    assert review.status == "PENDING"
    assert not links
    assert basket.current_zone == "Z3"


def test_identity_confirmation_rejects_basket_not_in_review_candidates(isolated_store):
    coordinator = GlobalLiveCoordinator()
    at = utc_now()
    with isolated_store() as db:
        basket = _basket(1, "Z1", ["Z1"], at)
        db.add(basket)
        db.flush()
        review = GlobalIdentityReview(
            review_key="empty-review-candidates",
            review_type="AMBIGUOUS_IDENTITY",
            status="PENDING",
            candidate_basket_ids=[],
            reason="No eligible candidate",
            evidence={
                "camera_id": "CAM-01",
                "tracker": "session:16",
                "zone_id": "Z1",
                "detection": {"confidence": 0.9},
            },
            created_at=at,
        )
        db.add(review)
        db.flush()
        basket_id = basket.basket_id
        review_id = review.id

    with pytest.raises(ValueError, match="not one of the review candidates"):
        coordinator.resolve_review(review_id, basket_id, True)
    with isolated_store() as db:
        review = db.get(GlobalIdentityReview, review_id)
        links = list(db.scalars(select(GlobalBasketLink)))
        basket = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == basket_id,
        ))
    assert review.status == "PENDING"
    assert basket.current_zone == "Z1"
    assert not links


def test_identity_confirmation_rolls_back_link_when_zone_entry_raises(
    isolated_store, monkeypatch
):
    coordinator = GlobalLiveCoordinator()
    coordinator._availability = {
        zone: {"status": "AVAILABLE"} for zone in ("Z4", "Z5", "Z6", "Z7")
    }
    coordinator._availability_loaded = True
    at = utc_now()
    with isolated_store() as db:
        basket = _basket(1, "Z3", ["Z1", "Z3"], at)
        basket.process_state["required_process_zones"] = ["Z4"]
        basket.tracking_status = "IDENTITY_HOLD"
        basket.review_required = True
        basket.review_reason = "Ambiguous identity"
        db.add(basket)
        db.flush()
        review = GlobalIdentityReview(
            review_key="confirm-followup-exception",
            review_type="AMBIGUOUS_IDENTITY",
            status="PENDING",
            candidate_basket_ids=[basket.basket_id],
            reason="Manual identity confirmation",
            evidence={
                "camera_id": "CAM-03",
                "tracker": "session:15",
                "zone_id": "Z4",
                "detection": {"confidence": 0.9, "class_name": "loaded_basket"},
            },
            created_at=at,
        )
        db.add(review)
        db.flush()
        basket_id = basket.basket_id
        review_id = review.id

    def fail_zone_entry(*_args, **_kwargs):
        raise RuntimeError("zone-entry persistence failed")

    monkeypatch.setattr(coordinator, "_enter_zone_in_session", fail_zone_entry)
    with pytest.raises(RuntimeError, match="zone-entry persistence failed"):
        coordinator.resolve_review(review_id, basket_id, True)
    with isolated_store() as db:
        review = db.get(GlobalIdentityReview, review_id)
        basket = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == basket_id,
        ))
        links = list(db.scalars(select(GlobalBasketLink)))
        events = list(db.scalars(select(GlobalBasketEvent)))
    assert review.status == "PENDING"
    assert basket.current_zone == "Z3"
    assert basket.tracking_status == "IDENTITY_HOLD"
    assert basket.review_required is True
    assert not links
    assert not events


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
    at = utc_now()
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


@pytest.mark.parametrize("cold,hot", [("Z4", "Z5"), ("Z4", "Z7"), ("Z6", "Z5"), ("Z6", "Z7")])
def test_automatic_route_completes_after_one_cold_and_one_hot(isolated_store, cold, hot):
    """Route set pannama: Cold exit-la complete aaga koodadhu, Hot exit-la mattum complete."""
    coordinator = GlobalLiveCoordinator()
    coordinator._availability = {z: {"status": "AVAILABLE"} for z in ("Z4", "Z5", "Z6", "Z7")}
    coordinator._availability_loaded = True
    at = utc_now()
    with isolated_store() as db:
        first = _basket(1, None, ["Z1", "Z3"], at)
        second = _basket(2, None, ["Z1", "Z2"], at)
        db.add_all([first, second])
        db.flush()
        _batch_with_members(db, at, first, second)
        assert coordinator._transition_allowed(db, first, cold, at=at)
        assert not coordinator._transition_allowed(db, first, hot, at=at)
        pk = first.id

    for step, zone in enumerate((cold, hot), start=1):
        with isolated_store() as db:
            basket = db.get(GlobalBasket, pk)
            assert basket.status == "ACTIVE"
            state = dict(basket.process_state)
            state["visited_zones"] = state["visited_zones"] + [zone]
            basket.process_state, basket.current_zone = state, zone
            db.add(GlobalZoneVisit(global_basket_id=pk, camera_id="CAM", zone_id=zone,
                                   process_key=zone, visit_no=1, entry_at=at))
        coordinator._exit_current_zone(pk, "CAM", {"confidence": 0.9}, at + timedelta(seconds=step))

    with isolated_store() as db:
        assert db.get(GlobalBasket, pk).status == "COMPLETED"
