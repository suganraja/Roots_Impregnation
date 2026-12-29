import threading
import time
from types import SimpleNamespace

from app.services import camera_stream


class BurstCapture:
    """Produces frames continuously with incrementing counter."""

    def __init__(self, source):
        self.source = source
        self.count = 0
        self.released = False

    def read(self):
        time.sleep(0.01)
        self.count += 1
        return True, f"{self.source}:{self.count}".encode("ascii")

    def release(self):
        self.released = True


def test_slow_ai_does_not_block_mjpeg_and_reads_latest_raw_frame(monkeypatch):
    settings = SimpleNamespace(
        camera_preview_fps=5,
        camera_read_timeout_ms=5000,
        camera_reconnect_max_s=2,
    )
    monkeypatch.setattr(camera_stream, "get_settings", lambda: settings)
    monkeypatch.setattr(camera_stream, "_encode_preview", lambda frame, _: (frame, 320, 180))

    session = camera_stream.CameraStreamSession(
        "CAM-01",
        source_loader=lambda cid: cid,
        capture_factory=BurstCapture,
    )
    stream = session.mjpeg()
    try:
        # Advance MJPEG frames while simulating slow AI reading raw frames
        first_chunk = next(stream)
        assert b"CAM-01:" in first_chunk

        raw1, seq1, st1 = session.latest_raw_frame(0)
        assert raw1 is not None and seq1 >= 1 and st1["status"] == "ONLINE"

        # Calling again with same seq returns None (no duplicate inference on stale frame)
        raw_same, seq_same, _ = session.latest_raw_frame(seq1)
        assert raw_same is None and seq_same == seq1

        # Simulate slow AI pause (~120ms): MJPEG keeps delivering new frames uninterrupted
        time.sleep(0.12)
        second_chunk = next(stream)
        assert b"CAM-01:" in second_chunk
        assert second_chunk != first_chunk

        # AI wakes up and gets the latest frame (obsolete intermediate frames skipped)
        raw2, seq2, _ = session.latest_raw_frame(seq1)
        assert raw2 is not None and seq2 > seq1 + 1
    finally:
        stream.close()
        session.stop()
