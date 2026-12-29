from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.time_utils import utc_now
from app.database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalZoneVisit,
)
from app.database.models import Base
from app.main import app
from app.services import global_live_coordinator as coordinator_module
from app.services.global_live_coordinator import GlobalLiveCoordinator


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
    monkeypatch.setattr(
        coordinator_module.camera_stream_manager,
        "status",
        lambda camera_id: {"status": "ONLINE"},
    )
    yield session_scope
    engine.dispose()


def test_open_visit_prevents_two_simultaneous_open_visits(isolated_store):
    coordinator = GlobalLiveCoordinator()
    t0 = utc_now()
    with isolated_store() as db:
        b = GlobalBasket(
            basket_id="BASKET-20261229-0001",
            batch_id="BATCH-20261229-001",
            current_zone="Z1",
            status="ACTIVE",
            tracking_status="TRACKING",
            first_seen_at=t0,
            last_seen_at=t0,
            process_state={"basket_no": 1, "visited_zones": ["Z1"]},
        )
        db.add(b)
        db.flush()
        coordinator._persistence.open_visit(b.id, "CAM-01", "Z1", "Z1", 1, t0, session=db)
        with pytest.raises(ValueError, match="already has an open visit"):
            coordinator._persistence.open_visit(b.id, "CAM-01", "Z2", "Z2", 1, t0 + timedelta(seconds=5), session=db)


def test_invalid_route_transition_emits_event(isolated_store):
    coordinator = GlobalLiveCoordinator()
    t0 = utc_now()
    with isolated_store() as db:
        b = GlobalBasket(
            basket_id="BASKET-20261229-0010",
            batch_id="BATCH-20261229-010",
            current_zone="Z2",
            status="ACTIVE",
            tracking_status="TRACKING",
            first_seen_at=t0,
            last_seen_at=t0,
            process_state={"basket_no": 2, "visited_zones": ["Z1", "Z2"], "route": ["Z1", "Z2"]},
        )
        db.add(b)
        db.flush()
        # Attempting Hot Water (Z5) before Cold Water (Z4/Z6) must emit INVALID_ROUTE_TRANSITION
        ev = coordinator._enter_zone_in_session(
            db, b.id, "CAM-04", "s4:1", {"confidence": 0.9, "class_name": "loaded_basket"}, "Z5", t0 + timedelta(seconds=10)
        )
        assert ev and ev["event"] == "transition_rejected"
        invalid_ev = db.scalar(select(GlobalBasketEvent).where(GlobalBasketEvent.event_type == "INVALID_ROUTE_TRANSITION"))
        assert invalid_ev is not None
        assert invalid_ev.zone_id == "Z5"


def test_authoritative_basket_and_batch_completion_and_reconcile(isolated_store):
    coordinator = GlobalLiveCoordinator()
    t0 = utc_now()
    with isolated_store() as db:
        batch = GlobalLiveBatch(
            batch_id="BATCH-20261229-020",
            batch_date=t0.date(),
            daily_sequence=20,
            status="FORMED",
            created_at=t0,
        )
        b1 = GlobalBasket(
            basket_id="BASKET-20261229-0021",
            batch_id=batch.batch_id,
            current_zone=None,
            status="ACTIVE",
            tracking_status="TRACKING",
            first_seen_at=t0,
            last_seen_at=t0,
            process_state={"basket_no": 1, "visited_zones": ["Z1", "Z3", "Z4", "Z5"]},
        )
        b2 = GlobalBasket(
            basket_id="BASKET-20261229-0022",
            batch_id=batch.batch_id,
            current_zone=None,
            status="ACTIVE",
            tracking_status="IDENTITY_HOLD",
            first_seen_at=t0,
            last_seen_at=t0,
            process_state={"basket_no": 2, "visited_zones": ["Z1", "Z2", "Z6", "Z7"]},
        )
        db.add_all([batch, b1, b2])
        db.flush()
        db.add_all([
            GlobalLiveBatchMembership(batch_id=batch.batch_id, global_basket_id=b1.id, slot=1, joined_at=t0),
            GlobalLiveBatchMembership(batch_id=batch.batch_id, global_basket_id=b2.id, slot=2, joined_at=t0),
            GlobalZoneVisit(global_basket_id=b1.id, camera_id="CAM-01", zone_id="Z1", process_key="Z1", visit_no=1, entry_at=t0, exit_at=t0 + timedelta(seconds=5)),
        ])
        b1_id, b2_id, batch_id = b1.id, b2.id, batch.batch_id

    # Reconcile completes b1 only; b2 is blocked by IDENTITY_HOLD so batch must NOT complete
    res = coordinator.reconcile_completion()
    assert res == {"baskets_completed": 1, "batches_completed": 0}

    with isolated_store() as db:
        b1 = db.get(GlobalBasket, b1_id)
        b2 = db.get(GlobalBasket, b2_id)
        batch = db.get(GlobalLiveBatch, batch_id)
        assert b1.status == "COMPLETED"
        assert b2.status == "ACTIVE"
        assert batch.status == "FORMED"
        # Clear b2's hold, then verify an open visit still blocks completion
        b2.tracking_status = "TRACKING"
        db.add(GlobalZoneVisit(global_basket_id=b2.id, camera_id="CAM-05", zone_id="Z7", process_key="Z7", visit_no=1, entry_at=t0, exit_at=None))

    assert coordinator.reconcile_completion() == {"baskets_completed": 0, "batches_completed": 0}

    # Close b2's visit -> reconcile completes b2 AND batch
    with isolated_store() as db:
        v = db.scalar(select(GlobalZoneVisit).where(GlobalZoneVisit.global_basket_id == b2_id))
        v.exit_at = t0 + timedelta(seconds=20)
        v.duration_s = 20.0

    assert coordinator.reconcile_completion() == {"baskets_completed": 1, "batches_completed": 1}
    with isolated_store() as db:
        assert db.get(GlobalBasket, b2_id).status == "COMPLETED"
        assert db.get(GlobalLiveBatch, batch_id).status == "COMPLETED"


def test_tank_dwell_handoff_respects_settings(monkeypatch):
    monkeypatch.setattr(
        coordinator_module,
        "get_settings",
        lambda: SimpleNamespace(tank_hidden_max_s=900.0, exit_confirm_s=2.0, enter_confirm_s=2.0),
    )
    assert GlobalLiveCoordinator._tank_dwell_handoff_max_seconds() == 900.0


def test_exit_diagnostics_api_auth_and_response(monkeypatch):
    client = TestClient(app)
    assert client.get("/api/global-live/runtime/exit-diagnostics").status_code == 401

    from app.api import auth as auth_mod
    from app.api import global_live_runtime as api_mod
    app.dependency_overrides[auth_mod.get_current_user] = lambda: SimpleNamespace(
        id=1, username="tester", role="USER", is_active=True
    )
    try:
        monkeypatch.setattr(api_mod.global_live_coordinator, "exit_diagnostics", lambda: [])
        r = client.get("/api/global-live/runtime/exit-diagnostics")
        assert r.status_code == 200
        assert r.json() == {"items": []}
    finally:
        app.dependency_overrides.clear()
