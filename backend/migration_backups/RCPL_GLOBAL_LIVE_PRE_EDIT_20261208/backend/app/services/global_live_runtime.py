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
from ..detection.detector import ByteTrackSession, Detector, EXPECTED_CLASSES, get_model
from ..services.camera_stream import camera_stream_manager
from ..services.zone_config_service import get_camera_with_zones
from ..zones.geometry import Zone, ZoneSet

logger = logging.getLogger(__name__)
CAMERA_IDS = tuple(f"CAM-{index:02d}" for index in range(1, 6))


def _zones_for(camera_id: str) -> ZoneSet:
    data = get_camera_with_zones(camera_id)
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
        for row in data["zones"]
        if row.get("is_active") and len(row.get("points", [])) >= 3
    ]
    return ZoneSet(zones)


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

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name=f"global-live-{self.camera_id}", daemon=True
        )
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=3)

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._latest, detections=[dict(d) for d in self._latest["detections"]])

    def _set(self, **fields):
        with self._lock:
            self._latest.update(fields)

    def _run(self):
        settings = get_settings()
        detector = Detector()
        tracker = None
        zone_refresh_at = 0.0
        zone_set = ZoneSet([])
        previous_jpeg = None

        while not self._stop.is_set():
            try:
                session = camera_stream_manager.get_or_start(self.camera_id)
                self._set(status="RECONNECTING", error=None)
                jpeg, _, _, _, _ = session.snapshot(
                    (settings.camera_open_timeout_ms + settings.camera_read_timeout_ms) / 1000 + 2
                )
                camera_status = session.status()
                if camera_status["status"] != "ONLINE":
                    self._set(status="RECONNECTING", error=None)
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
                        zone_set = _zones_for(self.camera_id)
                    except Exception:
                        logger.exception("Could not load saved zones for %s", self.camera_id)
                    zone_refresh_at = now + 5.0

                boxes = detector.detect(frame, settings.conf_threshold, settings.iou_threshold)
                tracked = tracker.update(boxes, frame)
                height, width = frame.shape[:2]
                detections = []
                for item in tracked:
                    label = EXPECTED_CLASSES.get(item["cls"])
                    if label not in {"loaded_basket", "unloaded_basket"}:
                        continue
                    zone_id, fraction = zone_set.best_zone(item["bbox"], width, height)
                    detections.append({
                        "camera_id": self.camera_id,
                        "tracker_session": self.tracker_session,
                        "tracker_id": item["track_id"],
                        "class_name": label,
                        "class_id": item["cls"],
                        "confidence": item["conf"],
                        "bbox": list(item["bbox"]),
                        "zone_id": zone_id if fraction >= settings.enter_fraction else None,
                        "timestamp": datetime.utcnow().isoformat(timespec="milliseconds") + "Z",
                    })
                self._set(
                    status="CONNECTED",
                    error=None,
                    last_frame_at=camera_status.get("last_frame_at"),
                    frame_width=width,
                    frame_height=height,
                    detections=detections,
                )
            except Exception as exc:
                # The camera stream service reports sanitized status; never forward RTSP/ONVIF details.
                logger.warning("Global LIVE worker %s failed (%s)", self.camera_id, type(exc).__name__)
                try:
                    status = camera_stream_manager.status(self.camera_id)["status"]
                except Exception:
                    status = "ERROR"
                tracker = None
                previous_jpeg = None
                self.tracker_session = str(uuid.uuid4())
                worker_status = (
                    "ERROR" if status == "ERROR"
                    else "DISCONNECTED" if status in {"CONFIGURED", "OFFLINE"}
                    else "RECONNECTING"
                )
                self._set(
                    status=worker_status,
                    error="Camera or inference temporarily unavailable",
                    detections=[],
                    tracker_session=self.tracker_session,
                )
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
            for worker in self._workers.values():
                worker.start()
            self._started = True

    def stop(self):
        with self._lock:
            if not self._started:
                return
            workers = list(self._workers.values())
            self._started = False
        for worker in workers:
            worker.stop()

    def snapshot(self, camera_id: str | None = None) -> list[dict]:
        if camera_id is not None:
            worker = self._workers.get(camera_id)
            if worker is None:
                raise ValueError(f"Unknown Global LIVE camera: {camera_id}")
            return [worker.snapshot()]
        return [worker.snapshot() for worker in self._workers.values()]


global_live_runtime = GlobalLiveRuntime()
