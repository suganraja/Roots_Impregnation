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
from ..services.evidence_capture_service import evidence_capture_service
from ..services.global_live_coordinator import global_live_coordinator
from ..services.tank_water_observer import WATER_OBSERVER_INTERVAL_S, tank_water_observer
from ..services.water_monitoring_service import WATER_MONITORED_ZONES
from ..services.zone_config_service import get_camera_with_zones
from ..tracking.association import appearance_signature
from ..websocket.hub import hub
from ..zones.geometry import Zone, ZoneSet
from ..zones.store import CAMERA_ZONE_MAP

logger = logging.getLogger(__name__)
CAMERA_IDS = tuple(f"CAM-{index:02d}" for index in range(1, 6))
CLASS_STABILITY_OBSERVATIONS = 3
CLASS_STATE_TTL_SECONDS = 30.0
WATER_OFFLINE_GRACE_S = 15.0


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
        self._water_thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._latest_exclude_bboxes: list[list[float]] = []
        self._has_water_zones: bool = any(
            z in WATER_MONITORED_ZONES for z in CAMERA_ZONE_MAP.get(camera_id, [])
        )
        self._latest: dict = {
            "camera_id": camera_id,
            "status": "DISCONNECTED",
            "tracker_session": self.tracker_session,
            "last_frame_at": None,
            "frame_width": None,
            "frame_height": None,
            "detections": [],
            "sequence": None,
            "camera_fps": 0.0,
            "inference_fps": 0.0,
            "inference_latency_ms": 0.0,
            "ai_lag_s": 0.0,
            "dropped_frames": 0,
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
        if self._has_water_zones and (self._water_thread is None or not self._water_thread.is_alive()):
            self._water_thread = threading.Thread(
                target=self._water_loop, name=f"water-observer-{self.camera_id}", daemon=True
            )
            self._water_thread.start()
        return True

    def stop(self, timeout: float = 3) -> bool:
        self._stop.set()
        thread = self._thread
        water_thread = self._water_thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        if water_thread and water_thread is not threading.current_thread():
            water_thread.join(timeout=timeout)
        stopped = (thread is None or not thread.is_alive()) and (
            water_thread is None or not water_thread.is_alive()
        )
        if stopped:
            self._set(status="DISCONNECTED", error=None)
        return stopped

    def _water_loop(self) -> None:
        """Independent tank-water observer loop — never waits for YOLO inference."""
        last_raw_seq = 0
        zone_refresh_at = 0.0
        zone_set = ZoneSet([])
        offline_since: float | None = None
        offline_reported = False
        poll_interval = max(0.5, float(WATER_OBSERVER_INTERVAL_S))

        while not self._stop.is_set():
            try:
                now = time.monotonic()
                session = camera_stream_manager.get_or_start(self.camera_id)
                if not hasattr(session, "latest_raw_frame"):
                    self._stop.wait(0.5)
                    continue
                raw_frame, raw_seq, cam_status = session.latest_raw_frame(last_raw_seq)
                if cam_status.get("status") != "ONLINE":
                    if offline_since is None:
                        offline_since = now
                    elif (not offline_reported) and (now - offline_since >= WATER_OFFLINE_GRACE_S):
                        tank_water_observer.observe_camera_offline(self.camera_id)
                        offline_reported = True
                    self._stop.wait(0.5)
                    continue

                offline_since = None
                offline_reported = False
                if raw_frame is None or raw_seq == last_raw_seq:
                    self._stop.wait(0.25)
                    continue
                last_raw_seq = raw_seq

                if now >= zone_refresh_at:
                    try:
                        zone_set, _ = _zones_for(self.camera_id)
                    except Exception:
                        logger.exception("Water observer could not load zones for %s", self.camera_id)
                    zone_refresh_at = now + 5.0

                if zone_set.zones:
                    with self._lock:
                        exclude_bboxes = list(self._latest_exclude_bboxes)
                    tank_water_observer.observe_camera_frame(
                        self.camera_id,
                        raw_frame,
                        zone_set,
                        utc_now(),
                        exclude_bboxes=exclude_bboxes,
                    )
            except Exception:
                logger.exception("Independent water observer failed for %s", self.camera_id)
            self._stop.wait(poll_interval)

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
        prev_zone_by_track: dict[int, str] = {}
        previous_jpeg = None
        last_raw_seq = 0
        tracking_lost = False
        last_seq: int | None = None
        dropped_frames = 0
        ema_inf_fps = 0.0
        last_inf_at: float | None = None
        min_ai_interval = 1.0 / max(1.0, float(settings.camera_preview_fps))

        while not self._stop.is_set():
            try:
                session = camera_stream_manager.get_or_start(self.camera_id)
                use_raw = hasattr(session, "latest_raw_frame")
                jpeg = None
                frame = None
                if use_raw:
                    raw_frame, raw_seq, camera_status = session.latest_raw_frame(last_raw_seq)
                    if camera_status["status"] == "ONLINE":
                        if raw_frame is None or raw_seq == last_raw_seq:
                            self._stop.wait(0.05)
                            continue
                        now_ai = time.perf_counter()
                        if last_inf_at is not None and (now_ai - last_inf_at) < min_ai_interval:
                            self._stop.wait(min(0.05, min_ai_interval - (now_ai - last_inf_at)))
                            continue
                        frame = raw_frame
                        last_raw_seq = raw_seq
                else:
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
                if frame is None:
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

                seq = camera_status.get("sequence")
                if isinstance(seq, int):
                    if last_seq is not None and seq > last_seq + 1:
                        dropped_frames += seq - last_seq - 1
                    last_seq = seq

                inf_start = time.perf_counter()
                boxes = detector.detect(frame, settings.conf_threshold, settings.iou_threshold)
                tracked = tracker.update(boxes, frame)
                inf_end = time.perf_counter()
                inference_latency_ms = round((inf_end - inf_start) * 1000.0, 2)
                if last_inf_at is not None:
                    dt = inf_end - last_inf_at
                    if dt > 0:
                        inst_fps = 1.0 / dt
                        ema_inf_fps = inst_fps if ema_inf_fps == 0.0 else (0.25 * inst_fps + 0.75 * ema_inf_fps)
                last_inf_at = inf_end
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
                    prev_zone = prev_zone_by_track.get(item["track_id"])
                    if prev_zone and prev_zone in zone_set.by_id:
                        prev_frac = zone_set.by_id[prev_zone].fraction_inside(bbox, width, height)
                        if prev_frac > settings.exit_fraction:
                            assigned_zone = prev_zone
                        else:
                            assigned_zone = zone_id if fraction >= settings.enter_fraction else None
                    else:
                        assigned_zone = zone_id if fraction >= settings.enter_fraction else None
                    if assigned_zone:
                        prev_zone_by_track[item["track_id"]] = assigned_zone
                    else:
                        prev_zone_by_track.pop(item["track_id"], None)
                    signature = appearance_signature(frame, bbox)
                    detections.append({
                        "camera_id": self.camera_id,
                        "tracker_session": self.tracker_session,
                        "tracker_id": item["track_id"],
                        "class_name": label,
                        "class_id": stable_class_id,
                        "confidence": item["conf"],
                        "bbox": bbox,
                        "zone_id": assigned_zone,
                        "zone_config_version": zone_versions.get(assigned_zone) if assigned_zone else None,
                        "timestamp": utc_now().isoformat(timespec="milliseconds") + "Z",
                        "_identity_signature": signature.tolist() if signature is not None else None,
                    })
                tracking_lost = False
                # Share latest detected basket boxes with the independent water observer thread
                # so entering/leaving baskets stay masked out without blocking water observation on YOLO.
                with self._lock:
                    self._latest_exclude_bboxes = [list(d["bbox"]) for d in detections]
                events = global_live_coordinator.observe_frame(self.camera_id, detections)
                if events:
                    hd_jpeg, hd_w, hd_h = session.encode_original_jpeg(quality=92)
                    if hd_jpeg is None and frame is not None:
                        ok_ev, buf_ev = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
                        if ok_ev:
                            hd_jpeg = buf_ev.tobytes()
                            hd_h, hd_w = frame.shape[:2]
                    for ev in events:
                        evidence_capture_service.enqueue_event_image(
                            ev,
                            hd_jpeg if hd_jpeg is not None else jpeg,
                            hd_w or width,
                            hd_h or height,
                        )
                ai_lag_s = 0.0
                last_frame_at_str = camera_status.get("last_frame_at")
                if isinstance(last_frame_at_str, str) and last_frame_at_str:
                    try:
                        parsed_frame_at = datetime.fromisoformat(last_frame_at_str.rstrip("Z"))
                        ai_lag_s = round(
                            max(0.0, (utc_now().replace(tzinfo=None) - parsed_frame_at.replace(tzinfo=None)).total_seconds()),
                            2,
                        )
                    except ValueError:
                        ai_lag_s = 0.0
                camera_fps = float(camera_status.get("camera_fps") or 0.0)
                inference_fps = round(ema_inf_fps, 2)
                public_detections = [
                    {key: value for key, value in detection.items() if not key.startswith("_")}
                    for detection in detections
                ]
                self._set(
                    status="CONNECTED",
                    error=None,
                    last_frame_at=last_frame_at_str,
                    frame_width=width,
                    frame_height=height,
                    detections=public_detections,
                    sequence=seq if isinstance(seq, int) else None,
                    camera_fps=camera_fps,
                    inference_fps=inference_fps,
                    inference_latency_ms=inference_latency_ms,
                    ai_lag_s=ai_lag_s,
                    dropped_frames=dropped_frames,
                )
                hub.publish({
                    "type": "global_live",
                    "event": "camera_update",
                    "camera_id": self.camera_id,
                    "status": "CONNECTED",
                    "last_frame_at": last_frame_at_str,
                    "frame_width": width,
                    "frame_height": height,
                    "detections": public_detections,
                    "sequence": seq if isinstance(seq, int) else None,
                    "camera_fps": camera_fps,
                    "inference_fps": inference_fps,
                    "inference_latency_ms": inference_latency_ms,
                    "ai_lag_s": ai_lag_s,
                    "dropped_frames": dropped_frames,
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
