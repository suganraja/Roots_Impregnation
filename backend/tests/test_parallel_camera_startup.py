"""Focused isolated tests for concurrent 5-camera startup, URI caching, and honest status timing.

Uses ONLY synthetic mocks — never connects to RTSP cameras, .env, DB, or YOLO model weights.
"""
from __future__ import annotations

import time
import numpy as np

from app.services.camera_stream import CameraStreamSession


class _FakeCapture:
    def __init__(self, delay_s: float = 0.0, fail_read: bool = False):
        self._delay_s = delay_s
        self._fail_read = fail_read
        self._frame = np.zeros((120, 160, 3), dtype=np.uint8)
        self.released = False

    def read(self):
        if self._delay_s > 0:
            time.sleep(self._delay_s)
        if self._fail_read:
            return False, None
        return True, self._frame

    def get(self, _prop):
        return 15.0

    def release(self):
        self.released = True


def test_five_cameras_initialize_concurrently_and_report_timings():
    per_cam_delay = 0.3
    sessions = []
    t0 = time.monotonic()
    for i in range(1, 6):
        s = CameraStreamSession(
            f"CAM-{i:02d}",
            source_loader=lambda _cid: (time.sleep(per_cam_delay) or f"rtsp://fake/{_cid}"),
            capture_factory=lambda _src: _FakeCapture(),
        )
        sessions.append(s)
        s.acquire()

    # Wait until all 5 reach ONLINE (never ONLINE before first valid frame)
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        if all(s.status()["status"] == "ONLINE" for s in sessions):
            break
        time.sleep(0.05)

    elapsed = time.monotonic() - t0
    try:
        for s in sessions:
            st = s.status()
            assert st["status"] == "ONLINE"
            assert st["open_ms"] is not None
            assert st["first_frame_ms"] is not None
            assert st["sequence"] >= 1
        # Sequential would take >= 5 * 0.3s = 1.5s; parallel completes well below 1.2s
        assert elapsed < 1.2, f"Expected concurrent startup, took {elapsed:.2f}s"
    finally:
        for s in sessions:
            s.stop()


def test_one_unavailable_camera_does_not_block_other_four():
    def _loader(cid: str):
        if cid == "CAM-02":
            raise RuntimeError("unreachable")
        return f"rtsp://fake/{cid}"

    sessions = [
        CameraStreamSession(
            f"CAM-{i:02d}",
            source_loader=_loader,
            capture_factory=lambda _src: _FakeCapture(),
        )
        for i in range(1, 6)
    ]
    for s in sessions:
        s.acquire()

    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        healthy = [s for s in sessions if s.camera_id != "CAM-02"]
        if all(s.status()["status"] == "ONLINE" for s in healthy):
            break
        time.sleep(0.05)

    try:
        for s in sessions:
            st = s.status()
            if s.camera_id == "CAM-02":
                assert st["status"] != "ONLINE"
            else:
                assert st["status"] == "ONLINE"
    finally:
        for s in sessions:
            s.stop()


def test_cached_source_cleared_when_open_fails():
    calls = {"load": 0, "opened_sources": []}

    def _loader(cid: str):
        calls["load"] += 1
        return f"rtsp://onvif-fresh/{cid}"

    def _factory(src: str):
        calls["opened_sources"].append(src)
        # 1st attempt uses cached URI and fails -> must clear cache and trigger fresh _source_loader()
        if len(calls["opened_sources"]) == 1:
            raise RuntimeError("Camera stream could not be opened")
        return _FakeCapture()

    s = CameraStreamSession("CAM-01", source_loader=_loader, capture_factory=_factory)
    s._cached_source = "rtsp://cached/CAM-01"
    s.acquire()
    worker_thread = s._thread

    # Wait for retry cycle (initial retry_delay is 1.0s) to complete fresh ONVIF discovery & reach ONLINE
    deadline = time.monotonic() + 4.0
    while time.monotonic() < deadline and s.status()["status"] != "ONLINE":
        time.sleep(0.05)

    try:
        assert s.status()["status"] == "ONLINE"
        assert calls["opened_sources"] == ["rtsp://cached/CAM-01", "rtsp://onvif-fresh/CAM-01"]
        assert calls["load"] == 1
        assert s._cached_source == "rtsp://onvif-fresh/CAM-01"
        assert s._thread is worker_thread  # no duplicate camera worker created
    finally:
        s.stop()
