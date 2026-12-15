import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services import camera_stream
from app.api import cameras, global_live


class FakeCapture:
    def __init__(self, source):
        self.source = source
        self.released = False

    def read(self):
        time.sleep(0.002)
        return True, self.source.encode("ascii")

    def release(self):
        self.released = True


def test_camera_stream_sessions_keep_frames_and_captures_independent(monkeypatch):
    settings = SimpleNamespace(
        camera_preview_fps=20,
        camera_read_timeout_ms=5000,
        camera_reconnect_max_s=2,
    )
    monkeypatch.setattr(camera_stream, "get_settings", lambda: settings)
    monkeypatch.setattr(
        camera_stream,
        "_encode_preview",
        lambda frame, _: (frame, 320, 180),
    )
    captures = []
    lock = threading.Lock()

    def capture_factory(source):
        capture = FakeCapture(source)
        with lock:
            captures.append(capture)
        return capture

    first = camera_stream.CameraStreamSession(
        "CAM-01", source_loader=lambda cid: cid, capture_factory=capture_factory
    )
    second = camera_stream.CameraStreamSession(
        "CAM-02", source_loader=lambda cid: cid, capture_factory=capture_factory
    )
    first_stream = first.mjpeg()
    second_stream = second.mjpeg()

    try:
        first_part = next(first_stream)
        second_part = next(second_stream)

        assert b"Content-Type: image/jpeg" in first_part
        assert b"CAM-01" in first_part
        assert b"CAM-02" in second_part
        assert first.status()["status"] == "ONLINE"
        assert second.status()["status"] == "ONLINE"
        assert first is not second
        assert {capture.source for capture in captures} == {"CAM-01", "CAM-02"}
    finally:
        first_stream.close()
        second_stream.close()
        first.stop()
        second.stop()


def test_transient_camera_failure_reports_reconnecting():
    session = camera_stream.CameraStreamSession("CAM-01")

    session._set_failure("No frames received from camera")

    assert session.status()["status"] == "RECONNECTING"


def test_unstarted_manager_status_is_honest(monkeypatch):
    manager = camera_stream.CameraStreamManager()

    class NoCameraSession:
        def __enter__(self):
            return SimpleNamespace(get=lambda _id: None)

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(camera_stream, "session_scope", lambda: NoCameraSession())

    assert manager.status("CAM-01")["status"] == "OFFLINE"


def test_resolve_camera_stream_falls_back_to_saved_rtsp_after_onvif_failure(monkeypatch):
    settings = SimpleNamespace(camera_open_timeout_ms=1000)
    camera = SimpleNamespace(
        id="CAM-04",
        ip_address="192.0.2.4",
        username="camera-user",
        password_encrypted="encrypted-value",
        onvif_port=8080,
        rtsp_url="rtsp://192.0.2.4:8554/saved/path",
    )

    class FailedOnvif:
        def __init__(self, *args, **kwargs):
            raise TimeoutError()

    monkeypatch.setattr(camera_stream, "get_settings", lambda: settings)
    monkeypatch.setattr(camera_stream, "decrypt_camera_password", lambda _: "camera-pass")
    monkeypatch.setattr(camera_stream, "ONVIFCamera", FailedOnvif)

    source = camera_stream.resolve_camera_stream(camera)

    assert source == "rtsp://camera-user:camera-pass@192.0.2.4:8554/saved/path"


def test_onvif_failure_without_saved_rtsp_reports_specific_safe_error(monkeypatch):
    settings = SimpleNamespace(camera_open_timeout_ms=1000)
    camera = SimpleNamespace(
        id="CAM-05",
        ip_address="192.0.2.5",
        username="camera-user",
        password_encrypted="encrypted-value",
        onvif_port=8080,
        rtsp_url=None,
    )

    class RefusedOnvif:
        def __init__(self, *args, **kwargs):
            raise ConnectionRefusedError()

    monkeypatch.setattr(camera_stream, "get_settings", lambda: settings)
    monkeypatch.setattr(camera_stream, "decrypt_camera_password", lambda _: "camera-pass")
    monkeypatch.setattr(camera_stream, "ONVIFCamera", RefusedOnvif)

    with pytest.raises(HTTPException) as raised:
        camera_stream.resolve_camera_stream(camera)

    assert raised.value.status_code == 502
    assert raised.value.detail == "ONVIF device service: ONVIF TCP connection was refused"
    assert "camera-pass" not in raised.value.detail


def test_camera_test_endpoint_unpacks_snapshot_metadata(monkeypatch):
    settings = SimpleNamespace(camera_open_timeout_ms=1000, camera_read_timeout_ms=1000)
    monkeypatch.setattr(cameras, "get_settings", lambda: settings)
    monkeypatch.setattr(
        cameras.camera_stream_manager,
        "get_or_start",
        lambda _: SimpleNamespace(snapshot=lambda _: (b"jpeg", 640, 360, 1920, 1080)),
    )
    monkeypatch.setattr(cameras, "_record_test", lambda *args: None)

    assert cameras.test_camera("CAM-01") == {"ok": True, "width": 640, "height": 360}


def test_global_live_frame_endpoint_returns_original_dimensions(monkeypatch):
    settings = SimpleNamespace(camera_open_timeout_ms=1000, camera_read_timeout_ms=1000)
    monkeypatch.setattr(global_live, "get_settings", lambda: settings)
    monkeypatch.setattr(
        global_live.camera_stream_manager,
        "get_or_start",
        lambda _: SimpleNamespace(snapshot=lambda _: (b"jpeg", 640, 360, 1920, 1080)),
    )

    response = global_live.global_live_camera_frame("CAM-01")

    assert response.body == b"jpeg"
    assert response.headers["X-Frame-Width"] == "640"
    assert response.headers["X-Frame-Height"] == "360"
    assert response.headers["X-Frame-Original-Width"] == "1920"
    assert response.headers["X-Frame-Original-Height"] == "1080"
