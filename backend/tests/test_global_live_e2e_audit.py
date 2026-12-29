from contextlib import contextmanager
from datetime import timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.time_utils import utc_now
from app.database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalLiveBatch,
    GlobalZoneVisit,
)
from app.database.models import Base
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


def _det(
    *,
    camera_id="CAM-01",
    session="s1",
    track_id=1,
    zone_id="Z1",
    class_name="loaded_basket",
    confidence=0.92,
    bbox=(10, 10, 60, 60),
    sig=(0.9, 0.1, 0.1),
    at=None,
):
    return {
        "camera_id": camera_id,
        "tracker_session": session,
        "tracker_id": track_id,
        "zone_id": zone_id,
        "zone_config_version": 1,
        "class_name": class_name,
        "confidence": confidence,
        "bbox": list(bbox),
        "_identity_signature": list(sig),
        "timestamp": (at or utc_now()).isoformat() + "Z",
    }


def test_observe_frame_exit_confirmed_even_when_unloaded_and_diagnostics_recorded(isolated_store):
    coordinator = GlobalLiveCoordinator()
    t0 = utc_now()

    # 1. Confirm Z1 entry
    for off in (0.0, 1.0, 2.1):
        coordinator.observe_frame("CAM-01", [_det(at=t0 + timedelta(seconds=off))])

    with isolated_store() as db:
        basket = db.scalar(select(GlobalBasket))
        assert basket is not None and basket.current_zone == "Z1"
        basket_id = basket.basket_id

    # 2. Insufficient exit observations (< 3 frames) -> rejected diagnostic, visit stays open
    coordinator.observe_frame("CAM-01", [_det(zone_id=None, at=t0 + timedelta(seconds=3.0))])
    coordinator.observe_frame("CAM-01", [_det(zone_id=None, at=t0 + timedelta(seconds=3.8))])
    diags = {d["status"] for d in coordinator.exit_diagnostics()}
    assert "EXIT_REJECTED_INSUFFICIENT_OBSERVATIONS" in diags

    # 3. Low-confidence exit -> rejected, visit stays open
    coordinator.observe_frame("CAM-01", [_det(zone_id=None, confidence=0.20, at=t0 + timedelta(seconds=5.2))])
    diags = {d["status"] for d in coordinator.exit_diagnostics()}
    assert "EXIT_REJECTED_LOW_CONFIDENCE" in diags

    with isolated_store() as db:
        assert db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == basket_id)).current_zone == "Z1"

    # 4. Valid exit with >= 3 observations over >= 2.0s even if class flickers to unloaded_basket
    exit_events = []
    for off in (6.0, 7.1, 8.2):
        exit_events.extend(
            coordinator.observe_frame(
                "CAM-01",
                [_det(zone_id=None, class_name="unloaded_basket", confidence=0.88, at=t0 + timedelta(seconds=off))],
            )
        )

    assert any(ev["event"] == "zone_exit" and ev["zone_id"] == "Z1" for ev in exit_events)
    diags = {d["status"] for d in coordinator.exit_diagnostics()}
    assert "EXIT_CONFIRMED" in diags

    with isolated_store() as db:
        basket = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == basket_id))
        visit = db.scalar(select(GlobalZoneVisit).where(GlobalZoneVisit.global_basket_id == basket.id))
        assert basket.current_zone is None
        assert visit.exit_at is not None
        assert visit.duration_s is not None and visit.duration_s >= 0


def test_camera_loss_never_closes_active_visit(isolated_store):
    coordinator = GlobalLiveCoordinator()
    t0 = utc_now()
    for off in (0.0, 1.0, 2.1):
        coordinator.observe_frame("CAM-01", [_det(at=t0 + timedelta(seconds=off))])

    coordinator.mark_camera_lost("CAM-01")
    diags = {d["status"] for d in coordinator.exit_diagnostics()}
    assert "EXIT_WAITING_FOR_CAMERA_EVIDENCE" in diags

    with isolated_store() as db:
        visit = db.scalar(select(GlobalZoneVisit))
        assert visit is not None and visit.exit_at is None


def test_end_to_end_two_basket_lifo_and_alternative_z6_z7_completion(isolated_store):
    coordinator = GlobalLiveCoordinator()
    t0 = utc_now()

    sig1 = (0.95, 0.05, 0.05)
    sig2 = (0.05, 0.95, 0.05)

    # Basket 1 enters Z1 (Slot 1)
    for off in (0.0, 1.0, 2.1):
        coordinator.observe_frame(
            "CAM-01",
            [_det(track_id=1, bbox=(10, 10, 50, 50), sig=sig1, at=t0 + timedelta(seconds=off))],
        )
    # Basket 2 enters Z1 (Slot 2)
    for off in (3.0, 4.0, 5.1):
        coordinator.observe_frame(
            "CAM-01",
            [
                _det(track_id=1, bbox=(10, 10, 50, 50), sig=sig1, at=t0 + timedelta(seconds=off)),
                _det(track_id=2, bbox=(100, 10, 150, 50), sig=sig2, at=t0 + timedelta(seconds=off)),
            ],
        )

    with isolated_store() as db:
        baskets = list(db.scalars(select(GlobalBasket).order_by(GlobalBasket.id)))
        assert len(baskets) == 2
        b1_id, b2_id = baskets[0].basket_id, baskets[1].basket_id
        batch_id = baskets[0].batch_id
        assert baskets[1].batch_id == batch_id

    # Basket 2 exits Z1 (LIFO valid) -> enters Z2 (CAM-01) -> exits Z2 -> Z4 (CAM-03) -> Z5 (CAM-04)
    for off in (6.0, 7.1, 8.2):
        coordinator.observe_frame(
            "CAM-01",
            [
                _det(track_id=1, bbox=(10, 10, 50, 50), sig=sig1, at=t0 + timedelta(seconds=off)),
                _det(track_id=2, zone_id=None, bbox=(100, 80, 150, 120), sig=sig2, at=t0 + timedelta(seconds=off)),
            ],
        )

    def _run_stage(cam, sess, tid, zone, sig, start_s):
        for off in (0.0, 1.0, 2.1):
            coordinator.observe_frame(
                cam,
                [_det(camera_id=cam, session=sess, track_id=tid, zone_id=zone, sig=sig, at=t0 + timedelta(seconds=start_s + off))],
            )
        for off in (3.0, 4.0, 5.1):
            coordinator.observe_frame(
                cam,
                [_det(camera_id=cam, session=sess, track_id=tid, zone_id=None, sig=sig, at=t0 + timedelta(seconds=start_s + off))],
            )

    _run_stage("CAM-01", "s1", 2, "Z2", sig2, 9.0)
    _run_stage("CAM-03", "s3", 12, "Z4", sig2, 16.0)
    _run_stage("CAM-04", "s4", 22, "Z5", sig2, 23.0)

    # Basket 1 exits Z1 (LIFO proven) -> Z3 (CAM-02) -> Z6 (CAM-05) -> Z7 (CAM-05)
    for off in (30.0, 31.1, 32.2):
        coordinator.observe_frame(
            "CAM-01",
            [_det(track_id=1, zone_id=None, bbox=(10, 80, 50, 120), sig=sig1, at=t0 + timedelta(seconds=off))],
        )
    _run_stage("CAM-02", "s2", 31, "Z3", sig1, 33.0)
    _run_stage("CAM-05", "s5", 41, "Z6", sig1, 40.0)
    _run_stage("CAM-05", "s5", 41, "Z7", sig1, 47.0)

    with isolated_store() as db:
        b1 = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == b1_id))
        b2 = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == b2_id))
        batch = db.get(GlobalLiveBatch, batch_id)
        assert b1.status == "COMPLETED"
        assert b2.status == "COMPLETED"
        assert batch.status == "COMPLETED"
        b1_visits = list(db.scalars(select(GlobalZoneVisit).where(GlobalZoneVisit.global_basket_id == b1.id)))
        b2_visits = list(db.scalars(select(GlobalZoneVisit).where(GlobalZoneVisit.global_basket_id == b2.id)))
        assert [v.zone_id for v in b1_visits] == ["Z1", "Z3", "Z6", "Z7"]
        assert [v.zone_id for v in b2_visits] == ["Z1", "Z2", "Z4", "Z5"]
        assert all(v.exit_at is not None for v in b1_visits + b2_visits)
        events = list(db.scalars(select(GlobalBasketEvent)))
        assert any(e.event_type == "PROCESS_COMPLETED" for e in events)
