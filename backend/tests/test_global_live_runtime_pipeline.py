from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.time_utils import utc_now
from app.database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalZoneVisit,
)
from app.database.models import Base
from app.main import app
from app.services import global_live_coordinator as coordinator_module
from app.services import global_live_runtime as runtime_module
from app.services.global_live_coordinator import GlobalLiveCoordinator
from app.services.global_live_runtime import (
    CLASS_STABILITY_OBSERVATIONS,
    CameraWorker,
    _stable_class,
)
from app.zones.geometry import Zone, ZoneSet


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


def test_exit_confirm_seconds_respects_settings_override(isolated_store, monkeypatch):
    coordinator = GlobalLiveCoordinator()
    t0 = utc_now()

    for off in (0.0, 1.0, 2.1):
        coordinator.observe_frame("CAM-01", [_det(at=t0 + timedelta(seconds=off))])

    # Override exit_confirm_s to 5.0s via settings
    monkeypatch.setattr(
        coordinator_module,
        "get_settings",
        lambda: SimpleNamespace(exit_confirm_s=5.0),
    )

    # 3 frames over 2.5s must NOT confirm exit when exit_confirm_s=5.0
    for off in (3.0, 4.2, 5.5):
        evs = coordinator.observe_frame("CAM-01", [_det(zone_id=None, at=t0 + timedelta(seconds=off))])
        assert not any(e.get("event") == "zone_exit" for e in evs)

    # Continuing past 5.0s (3.0 -> 8.2 = 5.2s) confirms exit
    evs = coordinator.observe_frame("CAM-01", [_det(zone_id=None, at=t0 + timedelta(seconds=8.2))])
    assert any(e.get("event") == "zone_exit" for e in evs)


def test_repeated_low_confidence_exit_frames_do_not_increment_or_confirm(isolated_store):
    coordinator = GlobalLiveCoordinator()
    t0 = utc_now()

    for off in (0.0, 1.0, 2.1):
        coordinator.observe_frame("CAM-01", [_det(at=t0 + timedelta(seconds=off))])

    # 5 repeated low-confidence exit frames (< 0.35) over 4 seconds must NEVER confirm exit
    for off in (3.0, 4.0, 5.0, 6.0, 7.0):
        evs = coordinator.observe_frame(
            "CAM-01",
            [_det(zone_id=None, confidence=0.20, at=t0 + timedelta(seconds=off))],
        )
        assert not any(e.get("event") == "zone_exit" for e in evs)

    assert any(d["status"] == "EXIT_REJECTED_LOW_CONFIDENCE" for d in coordinator.exit_diagnostics())

    # After low-confidence frames, 2 valid frames are still insufficient (count=2 < 3)
    for off in (8.0, 9.0):
        evs = coordinator.observe_frame(
            "CAM-01",
            [_det(zone_id=None, confidence=0.85, at=t0 + timedelta(seconds=off))],
        )
        assert not any(e.get("event") == "zone_exit" for e in evs)

    # 3rd valid frame over >= 2.0s confirms exit
    evs = coordinator.observe_frame(
        "CAM-01",
        [_det(zone_id=None, confidence=0.85, at=t0 + timedelta(seconds=10.1))],
    )
    assert any(e.get("event") == "zone_exit" for e in evs)


def test_six_hour_handoff_requires_active_persisted_visit_and_blocks_stale_or_closed(isolated_store):
    coordinator = GlobalLiveCoordinator()
    t0 = utc_now()
    old_seen = t0 - timedelta(minutes=30)

    with isolated_store() as db:
        # Basket A: stale current_zone="Z2" with NO open GlobalZoneVisit -> must NOT get 6h handoff
        b_stale = GlobalBasket(
            basket_id="BASKET-20261229-0001",
            batch_id="BATCH-20261229-001",
            current_zone="Z2",
            status="ACTIVE",
            tracking_status="TRACKING",
            first_seen_at=old_seen,
            last_seen_at=old_seen,
            process_state={
                "basket_no": 2,
                "visited_zones": ["Z1", "Z2"],
                "route": ["Z1", "Z2"],
                "_identity_signature": [0.95, 0.05, 0.05],
                "_last_bbox": [10, 10, 60, 60],
            },
        )
        # Basket B: closed visit (exit_at set) -> must NOT get 6h handoff
        b_closed = GlobalBasket(
            basket_id="BASKET-20261229-0002",
            batch_id="BATCH-20261229-002",
            current_zone="Z2",
            status="ACTIVE",
            tracking_status="TRACKING",
            first_seen_at=old_seen,
            last_seen_at=old_seen,
            process_state={
                "basket_no": 2,
                "visited_zones": ["Z1", "Z2"],
                "route": ["Z1", "Z2"],
                "_identity_signature": [0.05, 0.95, 0.05],
                "_last_bbox": [10, 10, 60, 60],
            },
        )
        # Basket C: active open GlobalZoneVisit(exit_at=None) in Z2 -> DOES get 6h handoff
        b_active = GlobalBasket(
            basket_id="BASKET-20261229-0003",
            batch_id="BATCH-20261229-003",
            current_zone="Z2",
            status="ACTIVE",
            tracking_status="TRACKING",
            first_seen_at=old_seen,
            last_seen_at=old_seen,
            process_state={
                "basket_no": 2,
                "visited_zones": ["Z1", "Z2"],
                "route": ["Z1", "Z2"],
                "_identity_signature": [0.05, 0.05, 0.95],
                "_last_bbox": [10, 10, 60, 60],
            },
        )
        db.add_all([b_stale, b_closed, b_active])
        db.flush()
        db.add(GlobalZoneVisit(
            global_basket_id=b_closed.id, camera_id="CAM-01", zone_id="Z2",
            process_key="Z2", visit_no=1, entry_at=old_seen, exit_at=old_seen + timedelta(minutes=5),
        ))
        db.add(GlobalZoneVisit(
            global_basket_id=b_active.id, camera_id="CAM-01", zone_id="Z2",
            process_key="Z2", visit_no=1, entry_at=old_seen, exit_at=None,
        ))
        stale_id, closed_id, active_id = b_stale.id, b_closed.id, b_active.id

    assert coordinator._resolve_or_hold(
        "CAM-03", "s3:1", _det(camera_id="CAM-03", zone_id="Z4", sig=(0.95, 0.05, 0.05), at=t0), "Z4", t0
    ) is None
    assert coordinator._resolve_or_hold(
        "CAM-03", "s3:2", _det(camera_id="CAM-03", zone_id="Z4", sig=(0.05, 0.95, 0.05), at=t0), "Z4", t0
    ) is None
    assert coordinator._resolve_or_hold(
        "CAM-03", "s3:3", _det(camera_id="CAM-03", zone_id="Z4", sig=(0.05, 0.05, 0.95), at=t0), "Z4", t0
    ) == active_id


def test_double_stabilization_sequence_and_flicker_handling():
    states = {}
    # First (CLASS_STABILITY_OBSERVATIONS - 1) frames return None, Nth frame stabilizes
    for i in range(CLASS_STABILITY_OBSERVATIONS - 1):
        assert _stable_class(states, 10, 0, i * 0.2) is None
    assert _stable_class(states, 10, 0, 0.4) == 0
    # Single-frame class flicker to 1 returns None, then resuming 0 passes immediately
    assert _stable_class(states, 10, 1, 0.6) is None
    assert _stable_class(states, 10, 0, 0.8) == 0


def test_exit_diagnostics_endpoint_auth_and_payload(monkeypatch):
    client = TestClient(app)
    assert client.get("/api/global-live/runtime/exit-diagnostics").status_code == 401

    from app.api import auth as auth_mod
    app.dependency_overrides[auth_mod.get_current_user] = lambda: SimpleNamespace(
        id=1, username="tester", role="USER", is_active=True
    )
    try:
        monkeypatch.setattr(global_live_coordinator_ref(), "exit_diagnostics", lambda: [])
        r_empty = client.get("/api/global-live/runtime/exit-diagnostics")
        assert r_empty.status_code == 200
        assert r_empty.json() == {"items": []}

        sample = [{"status": "EXIT_CONFIRMED", "camera_id": "CAM-01", "zone_id": "Z1", "basket_id": "BASKET-1"}]
        monkeypatch.setattr(global_live_coordinator_ref(), "exit_diagnostics", lambda: sample)
        r_pop = client.get("/api/global-live/runtime/exit-diagnostics")
        assert r_pop.status_code == 200
        assert r_pop.json() == {"items": sample}
    finally:
        app.dependency_overrides.clear()


def global_live_coordinator_ref():
    from app.api import global_live_runtime as api_mod
    return api_mod.global_live_coordinator


def test_full_runtime_pipeline_worker_to_persistence(isolated_store, monkeypatch):
    """Exercise CameraWorker._run -> Detector -> ByteTrackSession -> _stable_class -> ZoneSet -> observe_frame -> Persistence."""
    local_coord = GlobalLiveCoordinator()
    monkeypatch.setattr(runtime_module, "global_live_coordinator", local_coord)
    monkeypatch.setattr(runtime_module, "EXPECTED_CLASSES", {0: "loaded_basket", 1: "unloaded_basket"})
    monkeypatch.setattr(runtime_module.hub, "publish", lambda *a, **kw: None)
    monkeypatch.setattr(runtime_module.evidence_capture_service, "enqueue_event_image", lambda *a, **kw: None)
    monkeypatch.setattr(runtime_module.tank_water_observer, "observe_camera_frame", lambda *a, **kw: None)
    monkeypatch.setattr(runtime_module.tank_water_observer, "observe_camera_offline", lambda *a, **kw: None)

    # Synthetic JPEG frame
    img = np.zeros((200, 200, 3), dtype=np.uint8)
    img[20:80, 20:80] = (0, 200, 50)
    ok, enc = cv2.imencode(".jpg", img)
    assert ok
    jpeg_bytes = enc.tobytes()

    z1 = Zone("Z1", "VIP Tank", "Impregnation", 1, "#ff0000", [[10, 10], [100, 10], [100, 100], [10, 100]], 200, 200)
    zone_set = ZoneSet([z1])
    monkeypatch.setattr(runtime_module, "_zones_for", lambda cid: (zone_set, {"Z1": 1}))

    # Scripted frames:
    # 0-4: loaded_basket inside Z1 (stabilizes on frame 2, then 3+ observations over >=2.0s)
    # 5: single missing frame (occlusion)
    # 6: class flicker to unloaded_basket inside Z1
    # 7-11: unloaded_basket outside Z1 (stabilizes and confirms exit)
    # 12-16: re-entry into Z1 with a new tracker_id (same spot/appearance -> new visit_no=2)
    base_t = utc_now()
    script = [
        (0.0, [{"track_id": 1, "cls": 0, "conf": 0.92, "bbox": [20, 20, 80, 80]}]),
        (0.5, [{"track_id": 1, "cls": 0, "conf": 0.92, "bbox": [20, 20, 80, 80]}]),
        (1.0, [{"track_id": 1, "cls": 0, "conf": 0.92, "bbox": [20, 20, 80, 80]}]),
        (2.0, [{"track_id": 1, "cls": 0, "conf": 0.92, "bbox": [20, 20, 80, 80]}]),
        (3.2, [{"track_id": 1, "cls": 0, "conf": 0.92, "bbox": [20, 20, 80, 80]}]),
        (3.8, []),  # short occlusion / missing detection
        (4.2, [{"track_id": 1, "cls": 1, "conf": 0.85, "bbox": [20, 20, 80, 80]}]),  # 1-frame flicker
        (5.0, [{"track_id": 1, "cls": 1, "conf": 0.85, "bbox": [130, 130, 180, 180]}]),
        (5.5, [{"track_id": 1, "cls": 1, "conf": 0.85, "bbox": [130, 130, 180, 180]}]),
        (6.0, [{"track_id": 1, "cls": 1, "conf": 0.85, "bbox": [130, 130, 180, 180]}]),
        (7.1, [{"track_id": 1, "cls": 1, "conf": 0.85, "bbox": [130, 130, 180, 180]}]),
        (8.2, [{"track_id": 1, "cls": 1, "conf": 0.85, "bbox": [130, 130, 180, 180]}]),
        # Re-entry with new tracker_id=9 at same spot/appearance
        (9.0, [{"track_id": 9, "cls": 0, "conf": 0.93, "bbox": [20, 20, 80, 80]}]),
        (9.5, [{"track_id": 9, "cls": 0, "conf": 0.93, "bbox": [20, 20, 80, 80]}]),
        (10.0, [{"track_id": 9, "cls": 0, "conf": 0.93, "bbox": [20, 20, 80, 80]}]),
        (11.1, [{"track_id": 9, "cls": 0, "conf": 0.93, "bbox": [20, 20, 80, 80]}]),
        (12.2, [{"track_id": 9, "cls": 0, "conf": 0.93, "bbox": [20, 20, 80, 80]}]),
    ]
    idx = {"i": 0}
    worker = CameraWorker("CAM-01")

    class FakeSession:
        def snapshot(self, timeout):
            return jpeg_bytes, 200, 200, 200, 200

        def status(self):
            i = idx["i"]
            if i >= len(script):
                worker._stop.set()
                return {"status": "OFFLINE", "sequence": i, "camera_fps": 5.0}
            return {"status": "ONLINE", "sequence": i, "camera_fps": 5.0, "last_frame_at": (base_t + timedelta(seconds=script[i][0])).isoformat() + "Z"}

        def encode_original_jpeg(self, quality=92):
            return jpeg_bytes, 200, 200

    fake_session = FakeSession()
    monkeypatch.setattr(runtime_module.camera_stream_manager, "get_or_start", lambda cid: fake_session)
    monkeypatch.setattr(runtime_module, "Detector", lambda: SimpleNamespace(detect=lambda f, c, i: []))

    class FakeTracker:
        def __init__(self, fps):
            pass

        def update(self, boxes, frame):
            i = idx["i"]
            idx["i"] += 1
            if i < len(script):
                return script[i][1]
            return []

    monkeypatch.setattr(runtime_module, "ByteTrackSession", FakeTracker)

    def fake_utc_now():
        cur = min(idx["i"] - 1 if idx["i"] > 0 else 0, len(script) - 1)
        return base_t + timedelta(seconds=script[cur][0])

    monkeypatch.setattr(runtime_module, "utc_now", fake_utc_now)
    monkeypatch.setattr(coordinator_module, "utc_now", fake_utc_now)

    # Ensure each frame's jpeg bytes are genuinely distinct (a 1-pixel tweak can be rounded away by JPEG quantization)
    def snap_varying(timeout):
        i = idx["i"]
        if i >= len(script):
            worker._stop.set()
            return jpeg_bytes, 200, 200, 200, 200
        varied = img.copy()
        cv2.putText(varied, f"F{i}", (10, 190), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        _, buf = cv2.imencode(".jpg", varied)
        return buf.tobytes(), 200, 200, 200, 200

    fake_session.snapshot = snap_varying

    worker._run()

    with isolated_store() as db:
        from app.database.method2_models import Method2Z1PendingBasket
        # Strict Method 2 contract: a single physical basket in Z1 (even across occlusion,
        # class flicker, exit, and ByteTrack ID churn 1 -> 9) MUST NOT create a permanent
        # GlobalBasket or Batch ID until a second DISTINCT physical basket enters Z1.
        baskets = list(db.scalars(select(GlobalBasket)))
        pending = list(db.scalars(select(Method2Z1PendingBasket)))
        assert len(baskets) == 0
        assert len(pending) == 1
        assert pending[0].status == "WAITING_FOR_SECOND_BASKET"
        assert pending[0].linked_batch_id is None
        assert pending[0].linked_basket_id is None
