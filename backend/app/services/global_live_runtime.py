"""Shared-model, camera-isolated Global LIVE detection runtime."""
from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import datetime

import cv2
import numpy as np

from ..core.config import get_settings
from ..core.time_utils import utc_now
from ..detection.detector import ByteTrackSession, Detector, EXPECTED_CLASSES, get_model
from ..services.camera_stream import camera_stream_manager
from ..services.global_live_coordinator import global_live_coordinator
from ..services.zone_config_service import get_camera_with_zones
from ..tracking.association import appearance_signature
from ..websocket.hub import hub
from ..zones.geometry import Zone, ZoneSet

logger = logging.getLogger(__name__)
CAMERA_IDS = tuple(f"CAM-{index:02d}" for index in range(1, 6))
CLASS_STABILITY_OBSERVATIONS = 3
CLASS_STATE_TTL_SECONDS = 30.0


def _stable_class(class_states: dict, track_id: int, class_id: int, now: float) -> int | None:
    previous = class_states.get(track_id)
    if previous and previous[0] == class_id:
        candidate, count, stable, _ = previous
        count += 1
    else:
        candidate, count = class_id, 1
        stable = previous[2] if previous else None
    if count >= CLASS_STABILITY_OBSERVATIONS:
        stable = candidate
    class_states[track_id] = (candidate, count, stable, now)
    return stable if stable == class_id else None


def _zones_for(camera_id: str) -> tuple[ZoneSet, dict[str, int]]:
    data = get_camera_with_zones(camera_id)
    active_zones = [
        row for row in data["zones"]
        if row.get("is_active") and len(row.get("points", [])) >= 3
    ]
    zones = [
        Zone(
            zone_id=row["zone_id"],
            name=row["name"],
            process=row["process"],
            seq=row["seq"],
            color=row["color"],
            points=row["points"],
            frame_width=row["frame_width"],
            frame_height=row["frame_height"],
        )
        for row in active_zones
    ]
    versions = {row["zone_id"]: int(row.get("version", 0)) for row in active_zones}
    return ZoneSet(zones), versions


class CameraWorker:
    def __init__(self, camera_id: str):
        self.camera_id = camera_id
        self.tracker_session = str(uuid.uuid4())
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._latest: dict = {
            "camera_id": camera_id,
            "status": "DISCONNECTED",
            "tracker_session": self.tracker_session,
            "last_frame_at": None,
            "frame_width": None,
            "frame_height": None,
            "detections": [],
            "error": None,
        }

    def start(self) -> bool:
        if self._thread and self._thread.is_alive():
            return False
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name=f"global-live-{self.camera_id}", daemon=True
        )
        try:
            self._thread.start()
        except Exception as exc:
            self._thread = None
            self._set(status="ERROR", error=f"{type(exc).__name__}: {exc}")
            raise
        return True

    def stop(self, timeout: float = 3) -> bool:
        self._stop.set()
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        stopped = thread is None or not thread.is_alive()
        if stopped:
            self._set(status="DISCONNECTED", error=None)
        return stopped

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._latest, detections=[dict(d) for d in self._latest["detections"]])

    def _set(self, **fields):
        with self._lock:
            previous_status = self._latest.get("status")
            self._latest.update(fields)
            return self._latest.get("status") != previous_status

    def _run(self):
        settings = get_settings()
        detector = Detector()
        tracker = None
        class_states = {}
        zone_refresh_at = 0.0
        zone_set = ZoneSet([])
        zone_versions: dict[str, int] = {}
        previous_jpeg = None
        tracking_lost = False

        while not self._stop.is_set():
            try:
                session = camera_stream_manager.get_or_start(self.camera_id)
                jpeg, _, _, _, _ = session.snapshot(
                    (settings.camera_open_timeout_ms + settings.camera_read_timeout_ms) / 1000 + 2
                )
                camera_status = session.status()
                if camera_status["status"] != "ONLINE":
                    if not tracking_lost:
                        tracker = None
                        class_states.clear()
                        previous_jpeg = None
                        self.tracker_session = str(uuid.uuid4())
                        self._set(tracker_session=self.tracker_session)
                        global_live_coordinator.mark_camera_lost(self.camera_id)
                        tracking_lost = True
                    source_status = camera_status["status"]
                    worker_status = (
                        "ERROR" if source_status == "ERROR"
                        else "DISCONNECTED" if source_status in {"CONFIGURED", "OFFLINE"}
                        else "RECONNECTING"
                    )
                    if self._set(status=worker_status, error=None):
                        hub.publish({
                            "type": "global_live",
                            "event": "camera_status",
                            "camera_id": self.camera_id,
                            "status": worker_status,
                        })
                    self._stop.wait(0.25)
                    continue
                if jpeg == previous_jpeg:
                    self._stop.wait(0.1)
                    continue
                previous_jpeg = jpeg

                frame = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
                if frame is None:
                    raise RuntimeError("Could not decode camera preview frame")
                if tracker is None:
                    tracker = ByteTrackSession(settings.camera_preview_fps)
                now = time.monotonic()
                if now >= zone_refresh_at:
                    try:
                        zone_set, zone_versions = _zones_for(self.camera_id)
                    except Exception:
                        logger.exception("Could not load saved zones for %s", self.camera_id)
                    zone_refresh_at = now + 5.0

                boxes = detector.detect(frame, settings.conf_threshold, settings.iou_threshold)
                tracked = tracker.update(boxes, frame)
                height, width = frame.shape[:2]
                detections = []
                detection_time = time.monotonic()
                class_states = {
                    track_id: value for track_id, value in class_states.items()
                    if detection_time - value[3] <= CLASS_STATE_TTL_SECONDS
                }
                for item in tracked:
                    stable_class_id = _stable_class(
                        class_states, item["track_id"], item["cls"], detection_time
                    )
                    if stable_class_id is None:
                        continue
                    label = EXPECTED_CLASSES.get(stable_class_id)
                    if label not in {"loaded_basket", "unloaded_basket"}:
                        continue
                    try:
                        bbox = [float(value) for value in item["bbox"]]
                    except (TypeError, ValueError):
                        continue
                    if (
                        len(bbox) != 4
                        or not all(np.isfinite(value) for value in bbox)
                        or bbox[2] <= bbox[0]
                        or bbox[3] <= bbox[1]
                        or float(item["conf"]) < settings.conf_threshold
                    ):
                        continue
                    bbox = [
                        max(0.0, min(float(width), bbox[0])),
                        max(0.0, min(float(height), bbox[1])),
                        max(0.0, min(float(width), bbox[2])),
                        max(0.0, min(float(height), bbox[3]))
                    ]
                    if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
                        continue
                    zone_id, fraction = zone_set.best_zone(bbox, width, height)
                    signature = appearance_signature(frame, bbox)
                    detections.append({
                        "camera_id": self.camera_id,
                        "tracker_session": self.tracker_session,
                        "tracker_id": item["track_id"],
                        "class_name": label,
                        "class_id": stable_class_id,
                        "confidence": item["conf"],
                        "bbox": bbox,
                        "zone_id": zone_id if fraction >= settings.enter_fraction else None,
                        "zone_config_version": zone_versions.get(zone_id) if zone_id else None,
                        "timestamp": utc_now().isoformat(timespec="milliseconds") + "Z",
                        "_identity_signature": signature.tolist() if signature is not None else None,
                    })
                tracking_lost = False
                global_live_coordinator.observe_frame(self.camera_id, detections)
                public_detections = [
                    {key: value for key, value in detection.items() if not key.startswith("_")}
                    for detection in detections
                ]
                self._set(
                    status="CONNECTED",
                    error=None,
                    last_frame_at=camera_status.get("last_frame_at"),
                    frame_width=width,
                    frame_height=height,
                    detections=public_detections,
                )
                hub.publish({
                    "type": "global_live",
                    "event": "camera_update",
                    "camera_id": self.camera_id,
                    "status": "CONNECTED",
                    "last_frame_at": camera_status.get("last_frame_at"),
                    "frame_width": width,
                    "frame_height": height,
                    "detections": public_detections,
                })
            except Exception as exc:
                # The camera stream service reports sanitized status; never forward RTSP/ONVIF details.
                logger.warning("Global LIVE worker %s failed (%s)", self.camera_id, type(exc).__name__)
                try:
                    status = camera_stream_manager.status(self.camera_id)["status"]
                except Exception:
                    status = "ERROR"
                tracker = None
                class_states.clear()
                previous_jpeg = None
                self.tracker_session = str(uuid.uuid4())
                if not tracking_lost:
                    global_live_coordinator.mark_camera_lost(self.camera_id)
                    tracking_lost = True
                worker_status = (
                    "ERROR" if status == "ERROR"
                    else "DISCONNECTED" if status in {"CONFIGURED", "OFFLINE"}
                    else "RECONNECTING"
                )
                status_changed = self._set(
                    status=worker_status,
                    error="Camera or inference temporarily unavailable",
                    detections=[],
                    tracker_session=self.tracker_session,
                )
                if status_changed:
                    hub.publish({
                        "type": "global_live",
                        "event": "camera_status",
                        "camera_id": self.camera_id,
                        "status": worker_status,
                    })
                self._stop.wait(1.0)


class GlobalLiveRuntime:
    def __init__(self):
        self._lock = threading.Lock()
        self._workers = {camera_id: CameraWorker(camera_id) for camera_id in CAMERA_IDS}
        self._started = False

    def start(self):
        with self._lock:
            if self._started:
                return
            get_model()
            try:
                for worker in self._workers.values():
                    if not worker.start():
                        raise RuntimeError(
                            f"Previous Global LIVE worker for {worker.camera_id} has not exited"
                        )
            except Exception as exc:
                still_running = [
                    worker.camera_id for worker in self._workers.values()
                    if not worker.stop()
                ]
                if still_running:
                    raise RuntimeError(
                        "Global LIVE startup failed and workers remain active: "
                        + ", ".join(still_running)
                    ) from exc
                raise
            self._started = True

    def stop(self):
        with self._lock:
            workers = list(self._workers.values())
            self._started = False
        still_running = []
        for worker in workers:
            if not worker.stop():
                still_running.append(worker.camera_id)
        if still_running:
            raise RuntimeError(
                "Global LIVE workers did not exit before shutdown: "
                + ", ".join(still_running)
            )

    def snapshot(self, camera_id: str | None = None) -> list[dict]:
        if camera_id is not None:
            worker = self._workers.get(camera_id)
            if worker is None:
                raise ValueError(f"Unknown Global LIVE camera: {camera_id}")
            return [worker.snapshot()]
        return [worker.snapshot() for worker in self._workers.values()]


global_live_runtime = GlobalLiveRuntime()
