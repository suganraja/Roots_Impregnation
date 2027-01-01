"""Reusable, strictly in-memory video playback service for 5-Camera Recorded Video Analysis.

- Never saves extracted frames, JPG/PNG screenshots, or evidence images to disk.
- Never modifies original uploaded videos.
- Decoupled from YOLO/ByteTrack/Global Basket ID/Batch ID/LIFO processing.
- Tries multiple OpenCV capture backends (default -> CAP_FFMPEG -> CAP_MSMF) for codec compatibility.
- Pre-validates first-frame decode and JPEG encoding BEFORE returning HTTP 200 streaming responses.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Iterator

import cv2
import numpy as np

logger = logging.getLogger(__name__)

MJPEG_BOUNDARY = "frame"
MJPEG_MEDIA_TYPE = f"multipart/x-mixed-replace; boundary={MJPEG_BOUNDARY}"
MAX_PLAYBACK_FPS = 15.0
DEFAULT_JPEG_QUALITY = 75


class PlaybackDecodeError(RuntimeError):
    """Raised when a video file cannot be opened, decoded, or JPEG-encoded in memory."""


def _fourcc_to_str(value: float) -> str:
    try:
        code = int(value)
        raw = "".join(chr((code >> (8 * i)) & 0xFF) for i in range(4))
        cleaned = "".join(ch for ch in raw if 32 <= ord(ch) <= 126).strip().lower()
        return cleaned or "unknown"
    except Exception:
        return "unknown"


def _resize_if_needed(frame: np.ndarray, max_width: int) -> np.ndarray:
    h, w = frame.shape[:2]
    if w > max_width and max_width > 0:
        scale = max_width / float(w)
        new_h = max(2, int(round(h * scale)))
        return cv2.resize(frame, (max_width, new_h), interpolation=cv2.INTER_AREA)
    return frame


def _encode_jpeg(frame: np.ndarray, quality: int = DEFAULT_JPEG_QUALITY) -> bytes:
    q = max(40, min(95, int(quality)))
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), q])
    if not ok or buf is None or len(buf) == 0:
        raise PlaybackDecodeError("OpenCV JPEG encoding failed for decoded frame.")
    return buf.tobytes()


def _format_mjpeg_chunk(jpg: bytes) -> bytes:
    return (
        b"--frame\r\n"
        b"Content-Type: image/jpeg\r\n"
        b"Content-Length: " + str(len(jpg)).encode("ascii") + b"\r\n\r\n"
        + jpg + b"\r\n"
    )


class VA5PlaybackService:
    """Thread-safe in-memory OpenCV playback service shared across all 5 cameras."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active_streams: int = 0

    def active_streams_count(self) -> int:
        with self._lock:
            return self._active_streams

    def open_capture(self, video_path: str) -> tuple[cv2.VideoCapture, str]:
        """Open a VideoCapture trying default, FFMPEG, and MSMF backends in order."""
        candidates: list[tuple[str, int | None]] = [("default", None)]
        for name, attr in (("ffmpeg", "CAP_FFMPEG"), ("msmf", "CAP_MSMF")):
            backend = getattr(cv2, attr, None)
            if isinstance(backend, int):
                candidates.append((name, backend))

        for name, backend in candidates:
            try:
                cap = cv2.VideoCapture(video_path) if backend is None else cv2.VideoCapture(video_path, backend)
            except Exception:
                continue
            if cap is not None and cap.isOpened():
                try:
                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                except Exception:
                    pass
                logger.info("5-cam VA playback: opened video via OpenCV backend=%s", name)
                return cap, name
            if cap is not None:
                cap.release()

        logger.error("5-cam VA playback: all OpenCV backends failed (default/CAP_FFMPEG/CAP_MSMF)")
        raise PlaybackDecodeError(
            "OpenCV could not open video using default, FFMPEG, or MSMF backends."
        )

    def _read_frame_at(self, cap: cv2.VideoCapture, start_s: float) -> np.ndarray:
        """Seek to start_s and decode a frame, falling back to frame 0 if seek misses."""
        if start_s > 0:
            cap.set(cv2.CAP_PROP_POS_MSEC, start_s * 1000.0)
        ok, frame = cap.read()
        if (not ok or frame is None or frame.size == 0) and start_s > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        if not ok or frame is None or frame.size == 0:
            raise PlaybackDecodeError("OpenCV opened the video but could not decode any frame.")
        return frame

    def probe_metadata(self, video_path: str) -> dict:
        cap, backend_name = self.open_capture(video_path)
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            codec = _fourcc_to_str(cap.get(cv2.CAP_PROP_FOURCC))
            frame = self._read_frame_at(cap, 0.0)
            if width <= 0 or height <= 0:
                height, width = frame.shape[:2]
            duration_s = round(frames / fps, 2) if fps > 0 and frames > 0 else 0.0
            return {
                "decoder_backend": backend_name,
                "codec": codec,
                "fps": round(fps, 2),
                "total_frames": frames,
                "width": width,
                "height": height,
                "duration_s": duration_s,
            }
        finally:
            cap.release()

    def decode_single_frame_jpeg(
        self,
        video_path: str,
        time_s: float = 0.0,
        max_width: int = 960,
        quality: int = 78,
    ) -> tuple[bytes, dict]:
        """Decode and JPEG-encode one frame strictly in memory (zero disk writes)."""
        cap, backend_name = self.open_capture(video_path)
        try:
            frame = self._read_frame_at(cap, max(0.0, float(time_s)))
            frame = _resize_if_needed(frame, max_width)
            jpg = _encode_jpeg(frame, quality)
            return jpg, {"X-Decoder-Backend": backend_name, "X-Playback-Mode": "opencv-frame-in-memory"}
        finally:
            cap.release()

    def create_mjpeg_stream(
        self,
        video_path: str,
        *,
        session_id: str,
        camera_id: str,
        start_s: float = 0.0,
        speed: float = 1.0,
        max_width: int = 960,
        quality: int = DEFAULT_JPEG_QUALITY,
    ) -> tuple[Callable[[], Iterator[bytes]], dict[str, str]]:
        """Pre-validate capture + first frame + JPEG encode BEFORE returning streaming iterator."""
        cap, backend_name = self.open_capture(video_path)
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 15.0)
            if fps <= 0 or fps > 120:
                fps = 15.0
            first_frame = _resize_if_needed(self._read_frame_at(cap, max(0.0, float(start_s))), max_width)
            first_jpg = _encode_jpeg(first_frame, quality)
            fh, fw = first_frame.shape[:2]
            logger.info(
                "5-cam VA MJPEG %s/%s: ready backend=%s size=%dx%d fps=%.1f start_s=%.1f first_jpg=%dB",
                session_id, camera_id, backend_name, fw, fh, fps, start_s, len(first_jpg),
            )
        except Exception:
            cap.release()
            raise

        step = max(1, int(round((fps * speed) / MAX_PLAYBACK_FPS))) if (fps * speed) > 20.0 else 1
        frame_dt = (step / max(1.0, fps)) / max(0.25, speed)

        def _generate() -> Iterator[bytes]:
            with self._lock:
                self._active_streams += 1
            try:
                yield _format_mjpeg_chunk(first_jpg)
                while True:
                    t0 = time.monotonic()
                    ok, frame = cap.read()
                    if not ok or frame is None or frame.size == 0:
                        break
                    frame = _resize_if_needed(frame, max_width)
                    try:
                        jpg = _encode_jpeg(frame, quality)
                    except PlaybackDecodeError:
                        continue
                    yield _format_mjpeg_chunk(jpg)
                    for _ in range(step - 1):
                        if not cap.grab():
                            return
                    sleep_s = frame_dt - (time.monotonic() - t0)
                    if sleep_s > 0.002:
                        time.sleep(sleep_s)
            except Exception:
                logger.exception("5-cam VA MJPEG %s/%s interrupted", session_id, camera_id)
            finally:
                cap.release()
                with self._lock:
                    self._active_streams = max(0, self._active_streams - 1)

        headers = {
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Decoder-Backend": backend_name,
            "X-Playback-Mode": "opencv-mjpeg-in-memory",
        }
        return _generate, headers


va5_playback_service = VA5PlaybackService()
