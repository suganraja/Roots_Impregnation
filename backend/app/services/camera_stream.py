"""Secure camera credential handling and ONVIF RTSP stream resolution."""
from __future__ import annotations

import ipaddress
import logging
import threading
import time
from datetime import datetime
from types import SimpleNamespace
from urllib.parse import quote, urlsplit, urlunsplit

import cv2
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from onvif import ONVIFCamera
from zeep.transports import Transport

from ..core.config import get_settings
from ..core.time_utils import utc_now
from ..database.models import Camera
from ..database.session import session_scope

logger = logging.getLogger(__name__)


def _fernet() -> Fernet:
    key = get_settings().camera_encryption_key.encode("ascii")
    return Fernet(key)


def encrypt_camera_password(password: str) -> str:
    if not isinstance(password, str) or not password:
        raise ValueError("Camera password cannot be empty")
    return _fernet().encrypt(password.encode("utf-8")).decode("ascii")


def decrypt_camera_password(encrypted: str) -> str:
    try:
        return _fernet().decrypt(encrypted.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeError):
        raise HTTPException(status_code=500, detail="Stored camera credentials could not be decrypted")


def validate_camera_address(address: str) -> str:
    value = (address or "").strip()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        raise HTTPException(status_code=422, detail="Enter a valid camera IPv4 or IPv6 address")


def validate_onvif_port(port: int) -> int:
    if isinstance(port, bool) or not 1 <= int(port) <= 65535:
        raise HTTPException(status_code=422, detail="ONVIF port must be between 1 and 65535")
    return int(port)


def _inject_credentials(uri: str, username: str, password: str) -> str:
    try:
        parsed = urlsplit(uri)
        if parsed.scheme.lower() != "rtsp" or not parsed.hostname:
            raise ValueError("Invalid RTSP URI")
        host = parsed.hostname
        if parsed.port:
            host = f"{host}:{parsed.port}"
        if ":" in parsed.hostname and not parsed.hostname.startswith("["):
            host = f"[{parsed.hostname}]" + (f":{parsed.port}" if parsed.port else "")
        user_info = f"{quote(username, safe='')}:{quote(password, safe='')}@"
        return urlunsplit(("rtsp", user_info + host, parsed.path, parsed.query, parsed.fragment))
    except (ValueError, TypeError):
        raise HTTPException(status_code=502, detail="Camera returned an invalid RTSP stream address")


def _saved_rtsp_uri(camera, username: str | None, password: str | None) -> str | None:
    legacy_url = getattr(camera, "rtsp_url", None)
    if not legacy_url:
        return None
    try:
        parsed = urlsplit(legacy_url)
        if parsed.scheme.lower() != "rtsp" or not parsed.hostname:
            return None
        parsed.port
    except ValueError:
        return None

    if parsed.username is not None or parsed.password is not None:
        return legacy_url
    if username and password:
        return _inject_credentials(legacy_url, username, password)
    return legacy_url


def _onvif_error(phase: str, exc: Exception) -> str:
    error_type = type(exc).__name__
    normalized_type = error_type.lower()

    if "auth" in normalized_type or "unauthorized" in normalized_type:
        reason = "camera rejected ONVIF authentication"
    elif "refused" in normalized_type:
        reason = "ONVIF TCP connection was refused"
    elif "timeout" in normalized_type:
        reason = "ONVIF request timed out"
    elif "connection" in normalized_type or "maxretry" in normalized_type:
        reason = "ONVIF service could not be reached"
    elif error_type == "Fault":
        fault_context = " ".join((
            str(getattr(exc, "code", "") or ""),
            str(getattr(exc, "message", "") or ""),
        )).lower()
        if "notauthorized" in fault_context or "unauthorized" in fault_context:
            reason = "camera rejected ONVIF authentication"
        elif "notsupported" in fault_context or "actionnotsupported" in fault_context:
            reason = "camera does not support the requested ONVIF operation"
        else:
            reason = "camera rejected the ONVIF SOAP request"
    else:
        reason = f"ONVIF operation failed ({error_type})"
    return f"ONVIF {phase}: {reason}"


def resolve_camera_stream(camera) -> str:
    """Prefer ONVIF discovery, then use an existing saved RTSP URI if discovery fails."""
    address = getattr(camera, "ip_address", None)
    username = getattr(camera, "username", None)
    encrypted = getattr(camera, "password_encrypted", None)
    camera_id = getattr(camera, "id", "unknown")
    password = None
    onvif_error = None
    onvif_status = 502

    if address and username and encrypted:
        phase = "device service"
        try:
            address = validate_camera_address(address)
            port = validate_onvif_port(getattr(camera, "onvif_port", None) or 80)
            password = decrypt_camera_password(encrypted)
            timeout = get_settings().camera_open_timeout_ms / 1000
            transport = Transport(timeout=timeout, operation_timeout=timeout)
            device = ONVIFCamera(address, port, username, password, transport=transport)
            phase = "media service"
            media = device.create_media_service()
            phase = "profile discovery"
            profiles = media.GetProfiles()
            if not profiles:
                onvif_error = "ONVIF profile discovery: camera returned no media profiles"
            else:
                phase = "RTSP URI lookup"
                result = media.GetStreamUri({
                    "StreamSetup": {
                        "Stream": "RTP-Unicast",
                        "Transport": {"Protocol": "RTSP"},
                    },
                    "ProfileToken": profiles[0].token,
                })
                uri = getattr(result, "Uri", None)
                if uri:
                    return _inject_credentials(uri, username, password)
                onvif_error = "ONVIF RTSP URI lookup: camera returned no stream URI"
        except HTTPException as exc:
            onvif_error = str(exc.detail)
            onvif_status = exc.status_code
        except Exception as exc:
            onvif_error = _onvif_error(phase, exc)
            logger.warning(
                "Camera %s %s (%s)",
                camera_id,
                onvif_error,
                type(exc).__name__,
            )

    try:
        saved_rtsp_uri = _saved_rtsp_uri(camera, username, password)
    except HTTPException as exc:
        saved_rtsp_uri = None
        rtsp_error = str(exc.detail)
    else:
        rtsp_error = None

    if saved_rtsp_uri:
        if onvif_error:
            logger.warning("Camera %s: using saved RTSP configuration after %s", camera_id, onvif_error)
        return saved_rtsp_uri
    if rtsp_error:
        if onvif_error:
            raise HTTPException(502, f"{rtsp_error}; {onvif_error}")
        raise HTTPException(400, rtsp_error)
    if onvif_error:
        raise HTTPException(status_code=onvif_status, detail=onvif_error)

    raise HTTPException(status_code=400, detail="Camera is not configured; add its IP and ONVIF credentials")


def _load_camera_source(camera_id: str) -> str:
    with session_scope() as db:
        camera = db.get(Camera, camera_id)
        if camera is None:
            raise HTTPException(status_code=404, detail="Camera not found")
        config = SimpleNamespace(
            id=camera.id,
            ip_address=camera.ip_address,
            username=camera.username,
            password_encrypted=camera.password_encrypted,
            onvif_port=camera.onvif_port,
            rtsp_url=camera.rtsp_url,
        )
    return resolve_camera_stream(config)


def open_camera_capture(source: str):
    settings = get_settings()
    capture = cv2.VideoCapture(
        source,
        cv2.CAP_FFMPEG,
        [
            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
            settings.camera_open_timeout_ms,
            cv2.CAP_PROP_READ_TIMEOUT_MSEC,
            settings.camera_read_timeout_ms,
        ],
    )
    if not capture.isOpened():
        capture.release()
        raise RuntimeError("Camera stream could not be opened")
    capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return capture


def _encode_preview(frame, settings) -> tuple[bytes, int, int]:
    height, width = frame.shape[:2]
    if width > settings.camera_preview_width:
        target_height = max(1, round(height * settings.camera_preview_width / width))
        frame = cv2.resize(frame, (settings.camera_preview_width, target_height), interpolation=cv2.INTER_LINEAR)
        height, width = frame.shape[:2]
    ok, encoded = cv2.imencode(
        ".jpg",
        frame,
        [cv2.IMWRITE_JPEG_QUALITY, settings.camera_jpeg_quality],
    )
    if not ok:
        raise RuntimeError("Camera frame could not be encoded")
    return encoded.tobytes(), width, height


class CameraStreamSession:
    """Owns one capture thread and the latest browser-ready frame for one camera ID."""

    def __init__(self, camera_id: str, source_loader=None, capture_factory=None):
        self.camera_id = camera_id
        self._source_loader = source_loader or _load_camera_source
        self._capture_factory = capture_factory or open_camera_capture
        self._condition = threading.Condition()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._sequence = 0
        self._raw_seq = 0
        self._jpeg: bytes | None = None
        self._orig_frame = None
        self._width = 0          # encoded/preview frame width (what clients receive)
        self._height = 0         # encoded/preview frame height
        self._orig_width = 0     # original camera frame width (pixels of the source)
        self._orig_height = 0    # original camera frame height
        self._state = "CONNECTING"
        self._error: str | None = None
        self._error_status_code: int | None = None
        self._last_frame_at: datetime | None = None
        self._last_seq_at: float | None = None
        self._camera_fps: float = 0.0
        self._source_fps: float = 0.0
        self._reconnect_count: int = 0
        self._cached_source: str | None = None
        self._connect_started_mono: float | None = None
        self._open_ms: float | None = None
        self._first_frame_ms: float | None = None
        self._has_frame = False
        self._clients = 0
        self._idle_since: float | None = None

    def _start_locked(self):
        if self._thread is None or not self._thread.is_alive():
            self._stop = threading.Event()
            self._state = "CONNECTING" if not self._has_frame else "RECONNECTING"
            self._thread = threading.Thread(
                target=self._capture_loop,
                name=f"camera-preview-{self.camera_id}",
                daemon=True,
            )
            self._thread.start()

    def acquire(self):
        with self._condition:
            self._clients += 1
            self._idle_since = None
            self._start_locked()

    def release(self):
        with self._condition:
            self._clients = max(0, self._clients - 1)
            if self._clients == 0:
                self._idle_since = time.monotonic()
            self._condition.notify_all()

    def _set_failure(self, error: str, status_code: int | None = None):
        with self._condition:
            self._state = "RECONNECTING"
            self._error = error
            self._error_status_code = status_code
            self._condition.notify_all()

    def _capture_loop(self):
        retry_delay = 1.0
        idle_exit = False
        try:
            settings = get_settings()
            while not self._stop.is_set():
                with self._condition:
                    if self._clients == 0 and self._idle_since is not None:
                        if time.monotonic() - self._idle_since >= 15:
                            idle_exit = True
                            break
                capture = None
                try:
                    t_connect = time.monotonic()
                    with self._condition:
                        self._connect_started_mono = t_connect
                    used_cached = self._cached_source is not None
                    source = self._cached_source or self._source_loader(self.camera_id)
                    if self._stop.is_set():
                        break
                    try:
                        capture = self._capture_factory(source)
                    except Exception:
                        # Clear cached URI on open failure so next retry runs fresh ONVIF discovery.
                        if used_cached:
                            self._cached_source = None
                        raise
                    self._cached_source = source
                    open_ms = round((time.monotonic() - t_connect) * 1000.0, 1)
                    with self._condition:
                        self._open_ms = open_ms
                    getter = getattr(capture, "get", None)
                    if getter:
                        self._orig_width = int(getter(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                        self._orig_height = int(getter(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                        reported_fps = float(getter(cv2.CAP_PROP_FPS) or 0.0)
                        self._source_fps = reported_fps if 1.0 <= reported_fps <= 60.0 else 0.0
                    last_encoded_at = 0.0
                    # True 1x CCTV playback: follow the camera's reported FPS when valid, otherwise never throttle below 15 FPS.
                    target_preview_fps = self._source_fps if self._source_fps >= 1.0 else max(float(settings.camera_preview_fps), 15.0)
                    frame_interval = 1.0 / min(max(target_preview_fps, 1.0), 30.0)

                    while not self._stop.is_set():
                        with self._condition:
                            if self._clients == 0 and self._idle_since is not None:
                                if time.monotonic() - self._idle_since >= 15:
                                    idle_exit = True
                                    break
                        ok, frame = capture.read()
                        if not ok or frame is None:
                            raise RuntimeError("No frames received from camera")

                        now = time.monotonic()
                        # Always publish the latest raw frame into the bounded 1-slot buffer for AI detection.
                        with self._condition:
                            self._orig_frame = frame
                            self._raw_seq += 1

                        remaining = frame_interval - (now - last_encoded_at)
                        # Never sleep here: drain camera buffer continuously and only throttle JPEG encoding.
                        if remaining > 0:
                            continue

                        jpeg, width, height = _encode_preview(frame, settings)
                        with self._condition:
                            self._jpeg = jpeg
                            self._width = width
                            self._height = height
                            self._sequence += 1
                            if self._last_seq_at is not None and now > self._last_seq_at:
                                inst_fps = 1.0 / (now - self._last_seq_at)
                                self._camera_fps = inst_fps if self._camera_fps <= 0 else (0.7 * self._camera_fps + 0.3 * inst_fps)
                            self._last_seq_at = now
                            self._last_frame_at = utc_now()
                            if self._first_frame_ms is None and self._connect_started_mono is not None:
                                self._first_frame_ms = round((now - self._connect_started_mono) * 1000.0, 1)
                            self._has_frame = True
                            self._state = "ONLINE"
                            self._error = None
                            self._error_status_code = None
                            self._condition.notify_all()
                        last_encoded_at = now
                        retry_delay = 1.0
                except HTTPException as exc:
                    error = exc.detail if isinstance(exc.detail, str) else "Camera connection failed"
                    logger.warning("Camera stream %s failed (HTTP %s)", self.camera_id, exc.status_code)
                    self._set_failure(error[:200], exc.status_code)
                    if exc.status_code in (400, 404, 422, 500):
                        return
                except Exception as exc:
                    safe_errors = {
                        "Camera stream could not be opened",
                        "No frames received from camera",
                        "Camera frame could not be encoded",
                    }
                    error = (
                        str(exc)
                        if type(exc) is RuntimeError and str(exc) in safe_errors
                        else "Camera stream connection failed"
                    )
                    logger.warning("Camera stream %s failed (%s)", self.camera_id, type(exc).__name__)
                    self._set_failure(error)
                finally:
                    if capture is not None:
                        capture.release()

                if idle_exit:
                    break
                if not self._stop.wait(retry_delay):
                    with self._condition:
                        self._reconnect_count += 1
                    retry_delay = min(retry_delay * 2, settings.camera_reconnect_max_s)
        except Exception as exc:
            logger.warning("Camera stream %s could not initialize (%s)", self.camera_id, type(exc).__name__)
            self._set_failure("Camera stream service could not be initialized")
        finally:
            with self._condition:
                if self._stop.is_set():
                    self._state = "OFFLINE"
                restart = idle_exit and self._clients > 0 and not self._stop.is_set()
                self._thread = None
                self._condition.notify_all()
                if restart:
                    self._start_locked()

    def latest_raw_frame(self, last_seq: int = 0) -> tuple[object | None, int, dict]:
        """Non-blocking latest-frame read for AI detection (zero JPEG decode, minimal lock hold)."""
        with self._condition:
            frame = self._orig_frame
            raw_seq = self._raw_seq
        status = self.status()
        if frame is None or raw_seq == last_seq:
            return None, raw_seq, status
        return frame, raw_seq, status

    @property
    def original_dimensions(self) -> tuple[int, int]:
        with self._condition:
            return (self._orig_width or self._width, self._orig_height or self._height)

    def encode_original_jpeg(self, quality: int = 92) -> tuple[bytes | None, int | None, int | None]:
        """Encode the latest native-resolution camera frame to JPEG on demand (for event evidence)."""
        with self._condition:
            frame = self._orig_frame
            fallback_jpeg = self._jpeg
            fallback_w = self._width or None
            fallback_h = self._height or None
        if frame is not None:
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
            if ok:
                h, w = frame.shape[:2]
                return buf.tobytes(), int(w), int(h)
        return fallback_jpeg, fallback_w, fallback_h

    def status(self) -> dict:
        with self._condition:
            state = self._state
            error = self._error
            last_frame_at = self._last_frame_at
            if self._error_status_code in (400, 404, 422, 500):
                state = "ERROR"
            elif state == "ONLINE" and last_frame_at is not None:
                stale_after = get_settings().camera_read_timeout_ms / 1000 + 1
                if (utc_now() - last_frame_at).total_seconds() > stale_after:
                    state = "RECONNECTING"
                    error = "No recent frames received"
            orig_w, orig_h = self.original_dimensions
            frame_age_ms = (
                round(max(0.0, (utc_now() - last_frame_at).total_seconds() * 1000.0), 1)
                if last_frame_at is not None else None
            )
            return {
                "camera_id": self.camera_id,
                "status": state,
                "error": error,
                "last_frame_at": last_frame_at.isoformat(timespec="seconds") if last_frame_at else None,
                "width": self._width or None,
                "height": self._height or None,
                "original_width": orig_w or None,
                "original_height": orig_h or None,
                "camera_fps": round(self._camera_fps, 2),
                "source_fps": round(self._source_fps, 2) if self._source_fps else None,
                "frame_age_ms": frame_age_ms,
                "open_ms": self._open_ms,
                "first_frame_ms": self._first_frame_ms,
                "reconnect_count": self._reconnect_count,
                "sequence": self._sequence,
            }

    def snapshot(self, timeout: float) -> tuple[bytes, int, int, int, int]:
        self.acquire()
        deadline = time.monotonic() + timeout
        try:
            with self._condition:
                while True:
                    if self._stop.is_set():
                        raise HTTPException(
                            status_code=503,
                            detail="Camera stream service is shutting down",
                        )
                    if self._error_status_code in (400, 404, 422, 500):
                        raise HTTPException(
                            status_code=self._error_status_code,
                            detail=self._error or "Camera configuration is invalid",
                        )
                    fresh = (
                        self._jpeg is not None
                        and self._last_frame_at is not None
                        and (utc_now() - self._last_frame_at).total_seconds()
                        <= get_settings().camera_read_timeout_ms / 1000 + 1
                    )
                    if fresh:
                        return (
                            self._jpeg,
                            self._width,
                            self._height,
                            self._orig_width or self._width,
                            self._orig_height or self._height,
                        )
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise HTTPException(
                            status_code=502,
                            detail=self._error or "No live frame was received from the camera",
                        )
                    self._condition.wait(timeout=remaining)
        finally:
            self.release()

    def mjpeg(self):
        self.acquire()
        sequence = 0
        try:
            while not self._stop.is_set():
                with self._condition:
                    if self._error_status_code in (400, 404, 422, 500):
                        return
                    if self._sequence == sequence:
                        self._condition.wait(timeout=1.0)
                    if self._stop.is_set():
                        return
                    if self._sequence == sequence or self._jpeg is None:
                        continue
                    sequence = self._sequence
                    jpeg = self._jpeg
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    + f"Content-Length: {len(jpeg)}\r\n\r\n".encode("ascii")
                    + jpeg
                    + b"\r\n"
                )
        finally:
            self.release()

    def stop(self):
        with self._condition:
            self._stop.set()
            self._condition.notify_all()
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=get_settings().camera_read_timeout_ms / 1000 + 1)


class CameraStreamManager:
    """Keeps one independent streaming session per camera and shares it between clients."""

    def __init__(self):
        self._lock = threading.Lock()
        self._sessions: dict[str, CameraStreamSession] = {}
        self._closed = False

    def get_or_start(self, camera_id: str) -> CameraStreamSession:
        with self._lock:
            if self._closed:
                raise HTTPException(status_code=503, detail="Camera stream service is shutting down")
            session = self._sessions.get(camera_id)
            if session is None:
                session = CameraStreamSession(camera_id)
                self._sessions[camera_id] = session
            return session

    def status(self, camera_id: str) -> dict:
        with self._lock:
            session = self._sessions.get(camera_id)
        if session is None:
            try:
                with session_scope() as db:
                    camera = db.get(Camera, camera_id)
                    configured = bool(camera) and (
                        bool(camera.ip_address and camera.username and camera.password_encrypted)
                        or bool(camera.rtsp_url)
                    )
            except Exception:
                configured = False
            return {
                "camera_id": camera_id,
                "status": "CONFIGURED" if configured else "OFFLINE",
                "error": None,
                "last_frame_at": None,
                "width": None,
                "height": None,
            }
        return session.status()

    def stop(self, camera_id: str):
        with self._lock:
            session = self._sessions.pop(camera_id, None)
        if session is not None:
            session.stop()

    def shutdown(self):
        with self._lock:
            self._closed = True
            sessions = list(self._sessions.values())
            self._sessions.clear()
        try:
            for session in sessions:
                session.stop()
        finally:
            with self._lock:
                self._closed = False


camera_stream_manager = CameraStreamManager()
