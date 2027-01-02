"""Tests for Basket Entry/Exit Image Evidence, Tank Water Replacement Monitoring, and CameraWorker telemetry."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.time_utils import utc_now
from app.database.global_live_models import (
    BasketImageEvidence,
    TankWaterConfig,
    TankWaterCycle,
    TankWaterEvent,
)
from app.database.session import init_db, session_scope
from app.services.evidence_capture_service import EvidenceCaptureService
from app.services.global_live_runtime import CameraWorker
from app.services.water_monitoring_service import (
    apply_tank_visual_observation,
    get_water_configs,
    get_water_status,
    set_water_config,
)


def _clear_tables() -> None:
    init_db()
    with session_scope() as db:
        for model in (
            BasketImageEvidence,
            TankWaterEvent,
            TankWaterCycle,
            TankWaterConfig,
        ):
            db.query(model).delete()


@pytest.fixture(autouse=True)
def _clean_state():
    _clear_tables()
    yield
    _clear_tables()


def test_evidence_capture_sync_and_authenticated_api():
    from app.main import app
    from conftest import make_user

    import cv2
    import numpy as np

    svc = EvidenceCaptureService()
    fake_jpeg = cv2.imencode(".jpg", np.full((360, 640, 3), 120, dtype=np.uint8))[1].tobytes()

    ev_enter = {
        "event": "zone_entry",
        "event_key": "BASKET-001:Z1:1:ZONE_ENTER",
        "batch_id": "BATCH-001",
        "basket_id": "BASKET-001",
        "camera_id": "CAM-01",
        "zone_id": "Z1",
        "visit_no": 1,
    }
    ev_exit = {
        "event": "zone_exit",
        "event_key": "BASKET-001:Z1:1:ZONE_EXIT",
        "batch_id": "BATCH-001",
        "basket_id": "BASKET-001",
        "camera_id": "CAM-01",
        "zone_id": "Z1",
        "visit_no": 1,
    }
    ev_unresolved = {
        "event": "zone_entry",
        "event_key": "UNRESOLVED:Z2:1:ZONE_ENTER",
        "camera_id": "CAM-01",
        "zone_id": "Z2",
        "visit_no": 1,
    }
    ev_missing = {
        "event": "zone_exit",
        "event_key": "BASKET-001:Z2:1:ZONE_EXIT",
        "batch_id": "BATCH-001",
        "basket_id": "BASKET-001",
        "camera_id": "CAM-01",
        "zone_id": "Z2",
        "visit_no": 1,
    }

    r1 = svc.capture_sync(ev_enter, fake_jpeg, 640, 360)
    r1_dup = svc.capture_sync(ev_enter, fake_jpeg, 640, 360)
    r2 = svc.capture_sync(ev_exit, fake_jpeg, 640, 360)
    r3 = svc.capture_sync(ev_unresolved, fake_jpeg, 640, 360)
    r4 = svc.capture_sync(ev_missing, None, None, None)

    assert r1.capture_status == "SAVED"
    assert r1_dup.id == r1.id
    assert r2.capture_status == "SAVED"
    assert r3.capture_status == "UNRESOLVED"
    assert r4.capture_status == "MISSING_FRAME"
    assert (Path(get_settings().data_dir) / r1.file_path).is_file()

    with TestClient(app) as client:
        assert client.get("/api/global-live/evidence/baskets/BASKET-001").status_code == 401
        assert client.get(f"/api/global-live/evidence/image/{r1.id}").status_code == 401

        make_user("ev_op", "USER")
        login_res = client.post(
            "/api/auth/login",
            json={"username": "ev_op", "password": "Passw0rd!x"},
        )
        assert login_res.status_code == 200, login_res.text

        res = client.get("/api/global-live/evidence/baskets/BASKET-001")
        assert res.status_code == 200
        items = res.json()["items"]
        assert len(items) == 3
        assert [i["event_type"] for i in items] == ["ZONE_ENTER", "ZONE_EXIT", "ZONE_EXIT"]

        img_res = client.get(f"/api/global-live/evidence/image/{r1.id}")
        assert img_res.status_code == 200
        assert img_res.headers["content-type"] == "image/jpeg"
        assert img_res.headers.get("cache-control") == "no-store"
        assert img_res.content == fake_jpeg


def test_water_monitoring_lifecycle_and_api_permissions():
    from app.main import app
    from conftest import make_user

    with session_scope() as db:
        set_water_config(db, "Z1", 3600.0, 600.0, "admin1")
        set_water_config(db, "Z4", 7200.0, 900.0, "admin1")
        configs = {c["zone_id"]: c for c in get_water_configs(db)}
        assert configs["Z1"]["replacement_duration_s"] == 3600.0
        assert configs["Z4"]["replacement_duration_s"] == 7200.0

        t0 = utc_now() - timedelta(hours=2)
        apply_tank_visual_observation(db, "Z1", "TANK_EMPTY", confidence=0.95, at=t0 - timedelta(minutes=5))
        apply_tank_visual_observation(db, "Z1", "REFILL_COMPLETED", confidence=0.95, at=t0)
        status_overdue = {s["zone_id"]: s for s in get_water_status(db, now=utc_now())}
        assert status_overdue["Z1"]["state"] == "OVERDUE"

        # Non-empty refill does NOT reset timer; must go through TANK_EMPTY -> REFILL_COMPLETED
        apply_tank_visual_observation(db, "Z1", "WATER_DRAINING", confidence=0.92, at=utc_now() - timedelta(minutes=10))
        apply_tank_visual_observation(db, "Z1", "TANK_EMPTY", confidence=0.95, at=utc_now() - timedelta(minutes=5))
        apply_tank_visual_observation(db, "Z1", "REFILL_COMPLETED", confidence=0.96, at=utc_now())

        status_reset = {s["zone_id"]: s for s in get_water_status(db, now=utc_now())}
        assert status_reset["Z1"]["state"] == "WATER_FILLED"

        apply_tank_visual_observation(db, "Z4", "WATER_FILLED", camera_offline=True, at=utc_now())
        status_offline = {s["zone_id"]: s for s in get_water_status(db, now=utc_now())}
        assert status_offline["Z4"]["camera_offline"] is True

    with TestClient(app) as client:
        make_user("water_op", "USER")
        assert client.post(
            "/api/auth/login",
            json={"username": "water_op", "password": "Passw0rd!x"},
        ).status_code == 200
        assert client.put("/api/global-live/water/config/Z1", json={"replacement_duration_s": 1800}).status_code == 403

        make_user("water_admin", "ADMIN")
        assert client.post(
            "/api/auth/login",
            json={"username": "water_admin", "password": "Passw0rd!x"},
        ).status_code == 200
        put_res = client.put("/api/global-live/water/config/Z1", json={"replacement_duration_s": 1800, "warning_lead_s": 300})
        assert put_res.status_code == 200
        assert put_res.json()["replacement_duration_s"] == 1800.0

        assert client.get("/api/global-live/water/status").status_code == 200
        assert client.get("/api/global-live/water/history").status_code == 200
        alerts = client.get("/api/global-live/water/alerts")
        assert alerts.status_code == 200
        assert any(a["zone_id"] == "Z4" for a in alerts.json()["items"])
        csv_res = client.get("/api/global-live/water/report.csv")
        assert csv_res.status_code == 200
        assert "Zone ID,Tank Name" in csv_res.text

        alerts_res = client.get("/api/global-live/runtime/alerts")
        assert alerts_res.status_code == 200
        alert_types = {a["alert_type"] for a in alerts_res.json()["items"]}
        assert "CAMERA_OFFLINE" in alert_types

        recent_res = client.get("/api/global-live/evidence/recent?limit=10")
        assert recent_res.status_code == 200
        assert "failure_count" in recent_res.json()
        assert "queue_status" in recent_res.json()


def test_camera_worker_snapshot_exposes_telemetry_fields():
    worker = CameraWorker("CAM-01")
    snap = worker.snapshot()
    for field in ("sequence", "camera_fps", "inference_fps", "inference_latency_ms", "ai_lag_s", "dropped_frames"):
        assert field in snap


def test_water_config_writes_audit_log_and_evidence_handles_missing_file_and_queue_full():
    from app.core.config import get_settings
    from app.database.models import AuditLog
    from app.main import app
    from app.services.evidence_capture_service import evidence_capture_service
    from conftest import make_user

    with TestClient(app) as client:
        make_user("audit_admin", "ADMIN")
        assert client.post("/api/auth/login", json={"username": "audit_admin", "password": "Passw0rd!x"}).status_code == 200
        res = client.put("/api/global-live/water/config/Z4", json={"replacement_duration_s": 5400, "warning_lead_s": 600})
        assert res.status_code == 200

        with session_scope() as db:
            audit = db.query(AuditLog).filter(
                AuditLog.action == "WATER_CONFIG_UPDATE",
                AuditLog.resource_id == "Z4",
            ).order_by(AuditLog.id.desc()).first()
            assert audit is not None
            assert audit.details["replacement_duration_s"] == 5400.0

        # Missing file on disk returns 404 safely
        import cv2
        import numpy as np

        svc = EvidenceCaptureService()
        real_jpg = cv2.imencode(".jpg", np.full((360, 640, 3), 120, dtype=np.uint8))[1].tobytes()
        row = svc.capture_sync(
            {"event": "zone_entry", "basket_id": "B-MISS", "zone_id": "Z1", "camera_id": "CAM-01", "visit_no": 1},
            real_jpg,
            640,
            360,
        )
        (Path(get_settings().data_dir) / row.file_path).unlink()
        assert client.get(f"/api/global-live/evidence/image/{row.id}").status_code == 404

        # Queue-full overflow visibility in /alerts
        prev_dropped = evidence_capture_service._dropped_count
        evidence_capture_service._dropped_count = 1
        try:
            alerts = client.get("/api/global-live/runtime/alerts").json()["items"]
            assert any(a["alert_type"] == "EVIDENCE_QUEUE_FULL" for a in alerts)
        finally:
            evidence_capture_service._dropped_count = prev_dropped


def test_water_observer_temporal_confirmation_startup_default_and_uncertainty():
    import cv2
    import numpy as np
    from app.services.tank_water_observer import TankWaterObserver, classify_water_roi
    from app.zones.geometry import Zone

    # Startup default is INITIAL_UNVERIFIED, never camera-confirmed WATER_FILLED
    with session_scope() as db:
        init_status = {s["zone_id"]: s for s in get_water_status(db)}
        assert init_status["Z1"]["state"] == "INITIAL_UNVERIFIED"
        assert init_status["Z1"]["verification_status"] == "UNVERIFIED_STARTUP_DEFAULT"
        assert init_status["Z1"]["duration_limit_status"] == "NOT_CONFIGURED"

    obs = TankWaterObserver(confirm_frames=3, min_confirm_span_s=2.0, min_interval_s=0.0)
    t0 = utc_now()

    # Single noisy frame must NOT trigger transition
    assert obs.observe_zone_cue("CAM-01", "Z1", "WATER_FILLED", 0.9, at=t0) is None
    with session_scope() as db:
        assert {s["zone_id"]: s for s in get_water_status(db)}["Z1"]["state"] == "INITIAL_UNVERIFIED"

    # 3 frames spanning >= 2s confirm WATER_FILLED -> DRAINING -> EMPTY -> FILLING -> WATER_FILLED (resets)
    for idx, state in enumerate(("WATER_FILLED", "DRAINING", "EMPTY", "FILLING", "WATER_FILLED")):
        base = t0 + timedelta(seconds=10 * (idx + 1))
        r_a = obs.observe_zone_cue("CAM-01", "Z1", state, 0.88, at=base)
        r_b = obs.observe_zone_cue("CAM-01", "Z1", state, 0.88, at=base + timedelta(seconds=1.1))
        r_c = obs.observe_zone_cue("CAM-01", "Z1", state, 0.88, at=base + timedelta(seconds=2.2))
        assert any(r is not None for r in (r_a, r_b, r_c))

    with session_scope() as db:
        st = {s["zone_id"]: s for s in get_water_status(db)}
        assert st["Z1"]["state"] == "WATER_FILLED"
        assert st["Z1"]["verification_status"] == "CAMERA_CONFIRMED"
        assert st["Z1"]["refill_completed_at"] is not None
        # Independent tank Z4 remains untouched
        assert st["Z4"]["state"] == "INITIAL_UNVERIFIED"

    # Poor visibility (dark/occluded frame) -> VISUAL_UNCERTAIN
    dark_frame = np.zeros((360, 640, 3), dtype=np.uint8)
    z = Zone("Z1", "VIP", "VIP", 1, "#EF4444", [[50, 50], [250, 50], [250, 250], [50, 250]], 640, 360)
    raw_state, _, _ = classify_water_roi(dark_frame, z)
    assert raw_state == "VISUAL_UNCERTAIN"


def test_hd_original_jpeg_quality_and_device_fallback(monkeypatch):
    import cv2
    import numpy as np
    from app.detection import detector as det_mod
    from app.services.camera_stream import CameraStreamSession
    from app.services.evidence_capture_service import evaluate_image_quality

    # Original 2560x1440 frame preserved by encode_original_jpeg
    sess = CameraStreamSession("CAM-01")
    hd_frame = np.random.randint(40, 200, (1440, 2560, 3), dtype=np.uint8)
    sess._orig_frame = hd_frame
    sess._orig_width = 2560
    sess._orig_height = 1440
    jpeg_bytes, w, h = sess.encode_original_jpeg(quality=92)
    assert (w, h) == (2560, 1440)
    assert jpeg_bytes is not None

    q = evaluate_image_quality(jpeg_bytes)
    assert q["valid"] is True
    assert (q["width"], q["height"]) == (2560, 1440)
    assert q["quality_status"] == "GOOD"

    # Blurry / dark frame detection
    dark_jpg = cv2.imencode(".jpg", np.zeros((360, 640, 3), dtype=np.uint8))[1].tobytes()
    assert evaluate_image_quality(dark_jpg)["quality_status"] == "LOW_EXPOSURE"
    assert evaluate_image_quality(b"not-a-jpeg")["valid"] is False

    # CPU fallback vs GPU detection check (reset module cache before each simulated CUDA state)
    import torch
    monkeypatch.setattr(det_mod, "_resolved_device", None)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    assert det_mod._device() == "cpu"
    monkeypatch.setattr(det_mod, "_resolved_device", None)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    assert det_mod._device() == 0


def test_five_tank_water_exclusion_and_live_vs_historical_alerts():
    from sqlalchemy import select
    from app.database.global_live_models import GlobalIdentityReview
    from app.main import app
    from app.services.tank_water_observer import TankWaterObserver
    from app.services.water_monitoring_service import WATER_MONITORED_ZONES
    from conftest import make_user

    assert WATER_MONITORED_ZONES == ("Z1", "Z4", "Z5", "Z6", "Z7")
    with session_scope() as db:
        cfgs = get_water_configs(db)
        assert [c["zone_id"] for c in cfgs] == ["Z1", "Z4", "Z5", "Z6", "Z7"]
        statuses = get_water_status(db)
        assert [s["zone_id"] for s in statuses] == ["Z1", "Z4", "Z5", "Z6", "Z7"]

        for excluded in ("Z2", "Z3"):
            with pytest.raises(ValueError):
                set_water_config(db, excluded, 3600.0, 600.0, "admin1")
            with pytest.raises(ValueError):
                apply_tank_visual_observation(db, excluded, "WATER_FILLED")

    obs = TankWaterObserver(confirm_frames=1, min_confirm_span_s=0.0, min_interval_s=0.0)
    assert obs.observe_zone_cue("CAM-01", "Z2", "WATER_FILLED", 0.95) is None
    assert obs.observe_zone_cue("CAM-02", "Z3", "WATER_FILLED", 0.95) is None
    assert obs.observe_camera_offline("CAM-02") == []
    assert obs.observe_camera_offline("CAM-01") == ["Z1"]

    # Historical (>24h) PENDING review must remain untouched in DB and be excluded from default live alerts
    old_time = utc_now() - timedelta(days=8)
    with session_scope() as db:
        db.query(GlobalIdentityReview).delete()
        db.add(GlobalIdentityReview(
            review_key="hist-test-review-1",
            review_type="AMBIGUOUS_IDENTITY",
            status="PENDING",
            candidate_basket_ids=["BASKET-20261211-0002"],
            reason="Historical unresolved identity",
            evidence={"camera_id": "CAM-01", "zone_id": "Z1"},
            created_at=old_time,
        ))

    with TestClient(app) as client:
        make_user("hist_admin", "ADMIN")
        assert client.post("/api/auth/login", json={"username": "hist_admin", "password": "Passw0rd!x"}).status_code == 200
        assert client.put("/api/global-live/water/config/Z2", json={"replacement_duration_s": 3600}).status_code == 400

        live_alerts = client.get("/api/global-live/runtime/alerts").json()
        assert live_alerts["historical_count"] == 1
        assert all(not a["is_historical"] for a in live_alerts["items"])
        assert not any(a["alert_type"] == "IDENTITY_UNRESOLVED" for a in live_alerts["items"])

        all_alerts = client.get("/api/global-live/runtime/alerts?include_historical=true").json()
        hist_items = [a for a in all_alerts["items"] if a["alert_type"] == "IDENTITY_UNRESOLVED"]
        assert len(hist_items) == 1
        assert hist_items[0]["is_historical"] is True
        assert hist_items[0]["status"] == "HISTORICAL"

    with session_scope() as db:
        rev = db.scalar(select(GlobalIdentityReview).where(GlobalIdentityReview.review_key == "hist-test-review-1"))
        assert rev is not None and rev.status == "PENDING"
        db.query(GlobalIdentityReview).delete()
