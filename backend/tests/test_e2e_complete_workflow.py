"""Unified Phase 9 End-to-End Integration Test across all RCPL Global LIVE subsystems."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.time_utils import utc_now
from app.database.global_live_models import (
    BasketImageEvidence,
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalLiveZoneAvailability,
    GlobalZoneVisit,
    TankWaterConfig,
    TankWaterCycle,
    TankWaterEvent,
)
from app.database.session import init_db, session_scope
from app.services.camera_stream import CameraStreamSession
from app.services.evidence_capture_service import EvidenceCaptureService
from app.services.global_live_coordinator import GlobalLiveCoordinator
from app.services.tank_water_observer import TankWaterObserver
from app.zones.geometry import Zone, ZoneSet


def _sig(idx: int) -> list[float]:
    v = [0.0] * 72
    v[idx] = 1.0
    return v


def _clear_e2e_tables() -> None:
    from app.database.method2_models import (
        Method2ExceptionEvent,
        Method2ExpectedRoute,
        Method2Z1PendingBasket,
        Method2ZoneQueueItem,
    )
    init_db()
    with session_scope() as db:
        for model in (
            Method2ExceptionEvent,
            Method2ZoneQueueItem,
            Method2ExpectedRoute,
            Method2Z1PendingBasket,
            BasketImageEvidence,
            GlobalIdentityReview,
            GlobalBasketEvent,
            GlobalBasketLink,
            GlobalZoneVisit,
            GlobalLiveBatchMembership,
            GlobalBasket,
            GlobalLiveBatch,
            GlobalLiveZoneAvailability,
            TankWaterEvent,
            TankWaterCycle,
            TankWaterConfig,
        ):
            db.query(model).delete()


@pytest.fixture(autouse=True)
def _isolated_e2e_db():
    _clear_e2e_tables()
    yield
    _clear_e2e_tables()


def test_complete_end_to_end_impregnation_workflow():
    from app.main import app
    from conftest import make_user

    coord = GlobalLiveCoordinator()
    ev_svc = EvidenceCaptureService()
    water_obs = TankWaterObserver(confirm_frames=3, min_confirm_span_s=2.0, min_interval_s=0.0)
    for zid in ("Z4", "Z5", "Z6", "Z7"):
        coord.set_zone_availability(zid, "AVAILABLE", "e2e", "admin")

    # Mocked CameraStreamSession holding 2560x1440 HD frame
    cam_sess = CameraStreamSession("CAM-01")
    hd_frame = np.random.randint(50, 200, (1440, 2560, 3), dtype=np.uint8)
    cam_sess._orig_frame = hd_frame
    cam_sess._orig_width = 2560
    cam_sess._orig_height = 1440
    hd_jpeg, hd_w, hd_h = cam_sess.encode_original_jpeg(quality=92)
    assert (hd_w, hd_h) == (2560, 1440)

    t0 = utc_now()
    sig1, sig2 = _sig(21), _sig(22)

    def _emit_and_capture(cam: str, sess: str, tid: int, zone: str | None, start, sig, bbox=None):
        events = []
        for i in range(4):
            events.extend(coord.observe_frame(cam, [{
                "tracker_session": sess,
                "tracker_id": tid,
                "zone_id": zone,
                "zone_config_version": 1,
                "class_name": "loaded_basket",
                "confidence": 0.93,
                "bbox": bbox or [120.0, 100.0, 240.0, 220.0],
                "timestamp": (start + timedelta(seconds=i * 0.8)).isoformat() + "Z",
                "_identity_signature": sig,
            }]))
        for ev in events:
            ev_svc.capture_sync(ev, hd_jpeg, hd_w, hd_h)
        return events

    # 1. Basket 1 enters Z1 -> strict Method 2 deferred state (NO permanent Batch/Basket ID yet!)
    from app.database.method2_models import Method2Z1PendingBasket
    _emit_and_capture("CAM-01", "c1", 1, "Z1", t0, sig1, bbox=[120.0, 100.0, 240.0, 220.0])
    with session_scope() as db:
        assert db.scalar(select(GlobalLiveBatch)) is None
        assert db.query(GlobalLiveBatchMembership).count() == 0
        pend = list(db.scalars(select(Method2Z1PendingBasket)))
        assert len(pend) == 1
        assert pend[0].status == "WAITING_FOR_SECOND_BASKET"

    # 2. Basket 2 enters Z1 at a distinct non-overlapping position -> atomic Batch 2/2 (FORMED)
    _emit_and_capture("CAM-01", "c1", 2, "Z1", t0 + timedelta(seconds=4), sig2, bbox=[300.0, 100.0, 420.0, 220.0])
    with session_scope() as db:
        batch = db.scalar(select(GlobalLiveBatch))
        assert batch is not None and batch.status == "FORMED"
        assert db.query(GlobalLiveBatchMembership).count() == 2

    # 3. Slot 2 follows Method 2 default route: Z1 -> Z2 -> Z4 -> Z5 -> exit (COMPLETED)
    _emit_and_capture("CAM-01", "c1", 2, None, t0 + timedelta(seconds=10), sig2, bbox=[300.0, 100.0, 420.0, 220.0])
    _emit_and_capture("CAM-01", "c1", 2, "Z2", t0 + timedelta(seconds=15), sig2, bbox=[300.0, 100.0, 420.0, 220.0])
    _emit_and_capture("CAM-01", "c1", 2, None, t0 + timedelta(seconds=20), sig2, bbox=[300.0, 100.0, 420.0, 220.0])
    _emit_and_capture("CAM-03", "c3", 20, "Z4", t0 + timedelta(seconds=25), sig2)
    _emit_and_capture("CAM-03", "c3", 20, None, t0 + timedelta(seconds=30), sig2)
    _emit_and_capture("CAM-04", "c4", 21, "Z5", t0 + timedelta(seconds=35), sig2)
    _emit_and_capture("CAM-04", "c4", 21, None, t0 + timedelta(seconds=40), sig2)

    # 4. Slot 1 follows Method 2 default route: Z1 -> Z3 -> Z4 -> Z5 -> exit (COMPLETED)
    _emit_and_capture("CAM-01", "c1", 1, None, t0 + timedelta(seconds=45), sig1, bbox=[120.0, 100.0, 240.0, 220.0])
    _emit_and_capture("CAM-02", "c2", 10, "Z3", t0 + timedelta(seconds=50), sig1)
    _emit_and_capture("CAM-02", "c2", 10, None, t0 + timedelta(seconds=55), sig1)
    _emit_and_capture("CAM-03", "c3", 11, "Z4", t0 + timedelta(seconds=60), sig1)
    _emit_and_capture("CAM-03", "c3", 11, None, t0 + timedelta(seconds=65), sig1)
    _emit_and_capture("CAM-04", "c4", 12, "Z5", t0 + timedelta(seconds=70), sig1)
    _emit_and_capture("CAM-04", "c4", 12, None, t0 + timedelta(seconds=75), sig1)

    # 5. OpenCV Water Observation on Z1 (with Z2 excluded even if in ZoneSet)
    z1 = Zone("Z1", "VIP Tank", "VIP", 1, "#EF4444", [[100, 60], [340, 60], [340, 300], [100, 300]], 640, 360)
    z2 = Zone("Z2", "Drain Tank 1", "Draining", 2, "#F97316", [[380, 60], [580, 60], [580, 300], [380, 300]], 640, 360)
    rng = np.random.default_rng(99)
    water_frame = np.full((360, 640, 3), 165, dtype=np.uint8)
    water_frame[60:300, 100:340] = rng.integers(50, 220, size=(240, 240, 3), dtype=np.uint8)
    for k in range(3):
        water_obs.observe_camera_frame("CAM-01", water_frame, ZoneSet([z1, z2]), at=t0 + timedelta(seconds=90 + k * 1.1))

    # 6. Simulate one failed image capture (MISSING_FRAME) -> IMAGE_CAPTURE_FAILED event logged with reason
    with session_scope() as db:
        b1, b2 = list(db.scalars(select(GlobalBasket).order_by(GlobalBasket.id)))
        batch_id = b1.batch_id
        b1_id, b2_id = b1.basket_id, b2.basket_id
        assert b1.status == "COMPLETED" and b2.status == "COMPLETED"
        batch_row = db.get(GlobalLiveBatch, batch_id)
        assert batch_row is not None and batch_row.status == "COMPLETED"
        ev_rows = list(db.scalars(select(BasketImageEvidence)))
        assert all((r.width, r.height) == (2560, 1440) for r in ev_rows)
        assert {r.zone_id for r in ev_rows} == {"Z1", "Z2", "Z3", "Z4", "Z5"}

    fail_row = ev_svc.capture_sync(
        {"event": "zone_exit", "basket_id": b1_id, "batch_id": batch_id, "camera_id": "CAM-04", "zone_id": "Z5", "visit_no": 99},
        None,
    )
    assert fail_row.capture_status == "MISSING_FRAME"
    with session_scope() as db:
        fail_ev = db.scalar(select(GlobalBasketEvent).where(GlobalBasketEvent.event_type == "IMAGE_CAPTURE_FAILED"))
        assert fail_ev is not None
        assert "reason" in (fail_ev.detail or {})

    # 7. Verify authenticated APIs: 10-col records, Batch report, Basket report, Evidence, 5-tank Water, Alerts
    with TestClient(app) as client:
        make_user("e2e_admin", "ADMIN")
        assert client.post("/api/auth/login", json={"username": "e2e_admin", "password": "Passw0rd!x"}).status_code == 200

        rec = client.get("/api/global-live/runtime/records").json()
        assert len(rec["columns"]) == 10
        assert len(rec["items"]) == 2

        b_rpt = client.get(f"/api/global-live/runtime/batches/{batch_id}/report").json()
        assert b_rpt["batch"]["confirmed_basket_count"] == 2

        k2_ev = client.get(f"/api/global-live/evidence/baskets/{b2_id}").json()["items"]
        z4_enters = [e for e in k2_ev if e["zone_id"] == "Z4" and e["event_type"] == "ZONE_ENTER"]
        assert [e["visit_number"] for e in z4_enters] == [1]
        assert z4_enters[0]["original_width"] == 2560

        w_items = client.get("/api/global-live/water/status").json()["items"]
        assert [w["zone_id"] for w in w_items] == ["Z1", "Z4", "Z5", "Z6", "Z7"]
        assert next(w for w in w_items if w["zone_id"] == "Z1")["state"] == "WATER_FILLED"
