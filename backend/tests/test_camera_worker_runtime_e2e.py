"""Real CameraWorker._run() end-to-end runtime integration test (mocked stream/YOLO, real coordinator/evidence/water/APIs)."""
from __future__ import annotations

import threading
import time
from datetime import timedelta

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
    GlobalLiveZoneConfig,
    GlobalZoneVisit,
    TankWaterConfig,
    TankWaterCycle,
    TankWaterEvent,
)
from app.database.models import Camera
from app.database.session import init_db, session_scope
from app.services import global_live_runtime as glr_mod
from app.services import tank_water_observer as two_mod
from app.services.evidence_capture_service import evidence_capture_service
from app.services.global_live_coordinator import GlobalLiveCoordinator
from app.services.global_live_runtime import CameraWorker
from app.services.zone_config_service import ensure_camera_zone_assignments, save_zone_config
from app.zones.store import ensure_camera


def _clear_runtime_e2e_tables() -> None:
    init_db()
    with session_scope() as db:
        for model in (
            BasketImageEvidence,
            GlobalIdentityReview,
            GlobalBasketEvent,
            GlobalBasketLink,
            GlobalZoneVisit,
            GlobalLiveBatchMembership,
            GlobalBasket,
            GlobalLiveBatch,
            GlobalLiveZoneConfig,
            TankWaterEvent,
            TankWaterCycle,
            TankWaterConfig,
        ):
            db.query(model).delete()


@pytest.fixture(autouse=True)
def _clean_runtime_e2e():
    _clear_runtime_e2e_tables()
    yield
    _clear_runtime_e2e_tables()


def test_real_camera_worker_runtime_path_from_frame_to_report(monkeypatch):
    from app.main import app
    from conftest import make_user

    # Setup CAM-01..CAM-05 and Z1/Z2 via real zone_config_service
    for n in range(1, 6):
        ensure_camera(f"CAM-{n:02d}", f"Impregnation Camera {n}")
    ensure_camera_zone_assignments()
    save_zone_config("CAM-01", "Z1", {"points": [[50, 50], [280, 50], [280, 310], [50, 310]], "frame_width": 640, "frame_height": 360}, None)
    save_zone_config("CAM-01", "Z2", {"points": [[350, 50], [590, 50], [590, 310], [350, 310]], "frame_width": 640, "frame_height": 360}, None)

    # Build real 2560x1440 HD frame and 640x360 preview JPEG with water texture in Z1
    rng = np.random.default_rng(7)
    hd_frame = np.full((1440, 2560, 3), 160, dtype=np.uint8)
    hd_frame[200:1240, 200:1120] = rng.integers(50, 220, size=(1040, 920, 3), dtype=np.uint8)
    preview_frame = cv2.resize(hd_frame, (640, 360))

    # Controlled simulated clock so CameraWorker runs in <1s without 2s real sleeps
    sim_clock = {"t": utc_now()}
    monkeypatch.setattr(glr_mod, "utc_now", lambda: sim_clock["t"])
    monkeypatch.setattr(two_mod, "utc_now", lambda: sim_clock["t"])

    # Isolated coordinator & observer for this test
    fresh_coord = GlobalLiveCoordinator()
    fresh_obs = two_mod.TankWaterObserver(confirm_frames=3, min_confirm_span_s=1.5, min_interval_s=0.0)
    monkeypatch.setattr(glr_mod, "global_live_coordinator", fresh_coord)
    monkeypatch.setattr(glr_mod, "tank_water_observer", fresh_obs)

    # Sequence of mocked ByteTrack outputs across frames:
    # Frames 0..5: Basket 1 in Z1 (3 frames class stability + 3 frames >= 2s Z1 confirm)
    # Frames 6..11: Basket 2 joins Z1 (while Basket 1 stays in Z1) -> Batch 2/2
    # Frames 12..14: Basket 2 exits Z1 -> outside zone
    # Frames 15..20: Basket 2 enters Z2 (Drain Tank 1)
    b1_z1 = {"track_id": 101, "cls": 0, "conf": 0.92, "bbox": (80.0, 80.0, 240.0, 260.0)}
    b2_z1 = {"track_id": 202, "cls": 0, "conf": 0.91, "bbox": (90.0, 90.0, 250.0, 270.0)}
    b2_out = {"track_id": 202, "cls": 0, "conf": 0.91, "bbox": (295.0, 80.0, 340.0, 260.0)}
    b2_z2 = {"track_id": 202, "cls": 0, "conf": 0.91, "bbox": (380.0, 80.0, 560.0, 260.0)}

    # Paint distinct colour patches for Basket 1 and Basket 2 on separate frames so appearance differs
    def _frame_for_step(step: int) -> np.ndarray:
        f = preview_frame.copy()
        if step <= 11:
            f[80:260, 80:240] = (20, 200, 20)  # green basket 1
        if 6 <= step <= 11:
            f[90:270, 90:250] = (200, 20, 20)  # blue basket 2
        elif 12 <= step <= 14:
            f[80:260, 295:340] = (200, 20, 20)
        elif step >= 15:
            f[80:260, 380:560] = (200, 20, 20)
        cv2.putText(f, str(step), (5, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        return f

    step_tracks = (
        [[b1_z1]] * 6
        + [[b1_z1, b2_z1]] * 6
        + [[b1_z1, b2_out]] * 3
        + [[b1_z1, b2_z2]] * 6
    )

    state = {"idx": -1, "done": threading.Event()}

    class _FakeSession:
        def snapshot(self, timeout):
            state["idx"] += 1
            if state["idx"] >= len(step_tracks):
                state["done"].set()
                # Return same jpeg so worker idles until stop
                f = _frame_for_step(len(step_tracks) - 1)
                ok, buf = cv2.imencode(".jpg", f)
                return buf.tobytes(), 640, 360, 2560, 1440
            sim_clock["t"] = sim_clock["t"] + timedelta(seconds=1.1)
            f = _frame_for_step(state["idx"])
            ok, buf = cv2.imencode(".jpg", f)
            return buf.tobytes(), 640, 360, 2560, 1440

        def status(self):
            return {
                "camera_id": "CAM-01",
                "status": "ONLINE",
                "last_frame_at": sim_clock["t"].isoformat(timespec="seconds"),
                "camera_fps": 5.0,
                "sequence": max(1, state["idx"] + 1),
            }

        def encode_original_jpeg(self, quality: int = 92):
            ok, buf = cv2.imencode(".jpg", hd_frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
            return buf.tobytes(), 2560, 1440

    class _FakeManager:
        def get_or_start(self, cid):
            return _FakeSession()

        def status(self, cid):
            return {"status": "ONLINE"}

    class _FakeDetector:
        def detect(self, frame, conf, iou):
            return []

    class _FakeTracker:
        def __init__(self, fps):
            pass

        def update(self, boxes, frame):
            idx = min(max(0, state["idx"]), len(step_tracks) - 1)
            return step_tracks[idx]

    monkeypatch.setattr(glr_mod, "camera_stream_manager", _FakeManager())
    monkeypatch.setattr(glr_mod, "Detector", _FakeDetector)
    monkeypatch.setattr(glr_mod, "ByteTrackSession", _FakeTracker)
    monkeypatch.setattr(glr_mod, "EXPECTED_CLASSES", {0: "loaded_basket", 1: "unloaded_basket"})

    worker = CameraWorker("CAM-01")
    worker.start()
    assert state["done"].wait(timeout=15), "CameraWorker did not complete simulated frames"
    worker.stop(timeout=3)
    evidence_capture_service._queue.join()

    snap = worker.snapshot()
    assert snap["sequence"] >= len(step_tracks)
    assert snap["camera_fps"] == 5.0
    assert snap["inference_latency_ms"] >= 0.0

    # Verify DB persistence from the REAL CameraWorker._run() path
    with session_scope() as db:
        batches = list(db.scalars(select(GlobalLiveBatch)))
        baskets = list(db.scalars(select(GlobalBasket).order_by(GlobalBasket.id)))
        ev_rows = list(db.scalars(select(BasketImageEvidence).order_by(BasketImageEvidence.id)))
        visits = list(db.scalars(select(GlobalZoneVisit).order_by(GlobalZoneVisit.id)))
        water_cycles = list(db.scalars(select(TankWaterCycle)))

        assert len(batches) == 1
        assert batches[0].status == "FORMED"
        assert len(baskets) == 2
        assert baskets[0].batch_id == batches[0].batch_id
        assert baskets[1].batch_id == batches[0].batch_id
        assert baskets[1].current_zone == "Z2"
        assert [(e.zone_id, e.event_type, e.width, e.height) for e in ev_rows] == [
            ("Z1", "ZONE_ENTER", 2560, 1440),
            ("Z1", "ZONE_ENTER", 2560, 1440),
            ("Z1", "ZONE_EXIT", 2560, 1440),
            ("Z2", "ZONE_ENTER", 2560, 1440),
        ]
        # Water monitoring triggered by CameraWorker._run() for Z1 ONLY (never Z2)
        assert {c.zone_id for c in water_cycles} == {"Z1"}
        assert water_cycles[0].state == "WATER_FILLED"

    with TestClient(app) as client:
        make_user("cw_admin", "ADMIN")
        assert client.post("/api/auth/login", json={"username": "cw_admin", "password": "Passw0rd!x"}).status_code == 200
        rec = client.get("/api/global-live/runtime/records").json()
        assert len(rec["columns"]) == 10
        assert len(rec["items"]) == 2
        w_items = client.get("/api/global-live/water/status").json()["items"]
        assert [w["zone_id"] for w in w_items] == ["Z1", "Z4", "Z5", "Z6", "Z7"]
        assert w_items[0]["state"] == "WATER_FILLED"
        assert w_items[0]["verification_status"] == "CAMERA_CONFIRMED"
