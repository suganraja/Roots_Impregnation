"""Focused isolated tests verifying decoupled tank water observer in CameraWorker.

Uses ONLY synthetic mocks — never touches RCPL_FULL.db, RTSP streams, YOLO weights, or live services.
"""
from __future__ import annotations

import threading
import time
import numpy as np

from app.services import global_live_runtime as glr
from app.services.global_live_runtime import CameraWorker, WATER_OFFLINE_GRACE_S


def test_only_cameras_with_monitored_water_zones_spawn_water_observer():
    assert CameraWorker("CAM-01")._has_water_zones is True   # Z1
    assert CameraWorker("CAM-02")._has_water_zones is False  # Z3 (drain only)
    assert CameraWorker("CAM-03")._has_water_zones is True   # Z4
    assert CameraWorker("CAM-04")._has_water_zones is True   # Z5
    assert CameraWorker("CAM-05")._has_water_zones is True   # Z6, Z7


def test_water_loop_processes_frames_without_waiting_for_yolo(monkeypatch):
    observed: list[tuple[str, int]] = []
    offline_calls: list[str] = []

    class _FakeZone:
        zone_id = "Z5"

    class _FakeZoneSet:
        zones = [_FakeZone()]

    class _FakeSession:
        def __init__(self):
            self._seq = 0

        def latest_raw_frame(self, last_seq=0):
            self._seq += 1
            return np.zeros((64, 64, 3), dtype=np.uint8), self._seq, {"status": "ONLINE"}

    fake_session = _FakeSession()
    monkeypatch.setattr(glr.camera_stream_manager, "get_or_start", lambda _cid: fake_session)
    monkeypatch.setattr(glr, "_zones_for", lambda _cid: (_FakeZoneSet(), {"Z5": 1}))
    monkeypatch.setattr(glr, "WATER_OBSERVER_INTERVAL_S", 0.05)

    def _fake_observe(camera_id, _frame, _zone_set, _at, exclude_bboxes=None):
        observed.append((camera_id, len(exclude_bboxes or [])))
        return {}

    monkeypatch.setattr(glr.tank_water_observer, "observe_camera_frame", _fake_observe)
    monkeypatch.setattr(glr.tank_water_observer, "observe_camera_offline", lambda cid: offline_calls.append(cid))

    worker = CameraWorker("CAM-04")
    worker._latest_exclude_bboxes = [[1, 2, 10, 10]]
    t = threading.Thread(target=worker._water_loop, daemon=True)
    t.start()
    time.sleep(0.25)
    worker._stop.set()
    t.join(timeout=2.0)

    assert len(observed) >= 1
    assert observed[0] == ("CAM-04", 1)
    assert offline_calls == []


def test_transient_disconnect_under_grace_does_not_mark_offline(monkeypatch):
    offline_calls: list[str] = []
    clock = [100.0]

    class _OfflineSession:
        def latest_raw_frame(self, last_seq=0):
            return None, last_seq, {"status": "RECONNECTING"}

    monkeypatch.setattr(glr.camera_stream_manager, "get_or_start", lambda _cid: _OfflineSession())
    monkeypatch.setattr(glr.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(glr.tank_water_observer, "observe_camera_offline", lambda cid: offline_calls.append(cid))

    worker = CameraWorker("CAM-05")
    t = threading.Thread(target=worker._water_loop, daemon=True)
    t.start()
    # Transient hiccup shorter than WATER_OFFLINE_GRACE_S -> NO offline event
    time.sleep(0.15)
    assert offline_calls == []

    # Sustained offline past grace -> emitted EXACTLY ONCE
    clock[0] = 100.0 + WATER_OFFLINE_GRACE_S + 1.0
    time.sleep(0.7)
    worker._stop.set()
    t.join(timeout=2.0)
    assert offline_calls == ["CAM-05"]
