"""AnalysisSession: one thread that reads a source (uploaded MP4 or RTSP), detects, tracks, runs the
process engine, persists via DbSink and publishes live updates. Uploaded-file mode and live-camera mode
are two distinct input modes with different timing/reconnect behaviour."""
from __future__ import annotations
import os
import threading
import time
import uuid
from datetime import datetime, timedelta
from typing import Callable

import cv2
import numpy as np  # np.isfinite: detection confidence check-ku thevai

from ..batch_manager.manager import DbSink
from ..core.config import get_settings
from ..database.models import AnalysisSessionRecord
from ..database.session import session_scope
from ..events.engine import Det, ProcessEngine, Rules
from ..reports.rows import flatten, from_snapshot
from ..tracking.association import appearance_signature
from ..zones.store import load_zone_set
from .detector import Detector, ByteTrackSession, EXPECTED_CLASSES, valid_bbox
from .overlay import draw


def mask_url(url: str | None) -> str | None:
    """rtsp://user:pass@host/x -> rtsp://***@host/x  (credentials never leave the backend)."""
    if not url or "@" not in url:
        return url
    scheme, rest = url.split("://", 1) if "://" in url else ("", url)
    host = rest.rsplit("@", 1)[1]
    return f"{scheme}://***@{host}" if scheme else f"***@{host}"


class AnalysisSession:
    def __init__(self, kind: str, source: str, camera_id: str, rules: Rules, conf: float, iou: float,
                 process_fps: float, base_time: datetime | None = None,
                 source_label: str = "", publish: Callable[[dict], None] | None = None,
                 upload_id: str | None = None):
        self.id = uuid.uuid4().hex[:10]
        self.kind, self.source, self.camera_id = kind, source, camera_id
        self.rules, self.conf, self.iou, self.process_fps = rules, conf, iou, process_fps
        self.base_time = base_time or datetime.now()
        self.source_label = source_label or (os.path.basename(source) if kind == "video" else camera_id)
        self.publish = publish or (lambda m: None)
        self.upload_id = upload_id
        self.state = "CREATED"      # CREATED RUNNING PAUSED DISCONNECTED COMPLETED STOPPED FAILED
        self.error: str | None = None
        self.progress = 0.0
        self.frames_analysed = 0
        self.total_frames = 0
        self.video_pos_s = 0.0
        self.latest_jpeg: bytes | None = None
        self.snapshot: list[dict] = []
        self._stop = threading.Event()
        self._run = threading.Event()
        self._run.set()
        self._thread: threading.Thread | None = None
        self._last_pub = 0.0
        self.started_at = None
        self.ended_at = None
        self._last_persist = 0.0
        self.persistence_error: str | None = None
        self.frame_size = (0, 0)
        self.detections_last: list[dict] = []

    # --------------------------------------------------------------- control
    def start(self):
        # Create the durable session row before processing begins.
        self._persist_record(force=True, required=True)
        self._thread = threading.Thread(target=self._guard, daemon=True, name=f"analysis-{self.id}")
        self._thread.start()

    def pause(self):
        if self.state == "RUNNING":
            self._run.clear(); self.state = "PAUSED"; self._emit(force=True)

    def resume(self):
        if self.state == "PAUSED":
            self._run.set(); self.state = "RUNNING"; self._emit(force=True)

    def stop(self):
        self._stop.set(); self._run.set()

    def stop_and_wait(self, timeout: float = 20.0) -> bool:
        """Stop and wait for the analysis thread to end, so two runs never allocate IDs at the same time."""
        self.stop()
        if self._thread is not None and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout)
        return self._thread is None or not self._thread.is_alive()

    def info(self) -> dict:
        return dict(id=self.id, kind=self.kind, camera_id=self.camera_id, state=self.state, error=self.error,
                    progress=round(self.progress, 4), frames_analysed=self.frames_analysed, total_frames=self.total_frames,
                    video_pos_s=round(self.video_pos_s, 2), source=self.source_label, output=None,
                    frame_size=list(self.frame_size), started_at=self.started_at, ended_at=self.ended_at,
                    detections=self.detections_last, batches=self.snapshot,
                    rows=flatten([from_snapshot(x) for x in self.snapshot]))   # the standard report rows, live

    def _persist_record(self, force=False, required=False):
        now = time.monotonic()
        if not force and now - self._last_persist < 2.0:
            return

        snapshot = self.snapshot or []
        summary = {
            "baskets_tracked": len(snapshot),
            "completed": sum(1 for b in snapshot if b.get("status") == "COMPLETED"),
            "active": sum(1 for b in snapshot if b.get("status") == "ACTIVE"),
            "incomplete": sum(1 for b in snapshot if b.get("status") == "INCOMPLETE"),
        }

        def as_datetime(value):
            return datetime.fromisoformat(value) if value else None

        try:
            with session_scope() as db:
                record = db.get(AnalysisSessionRecord, self.id)
                if record is None:
                    record = AnalysisSessionRecord(
                        id=self.id,
                        kind=self.kind,
                        camera_id=self.camera_id,
                        upload_id=self.upload_id,
                        source_label=self.source_label,
                    )
                    db.add(record)

                record.status = self.state
                record.progress = round(self.progress, 4)
                record.frames_analysed = self.frames_analysed
                record.total_frames = self.total_frames
                record.video_pos_s = round(self.video_pos_s, 2)
                record.started_at = as_datetime(self.started_at)
                record.ended_at = as_datetime(self.ended_at)
                record.error = self.error
                record.summary = summary

            self._last_persist = now
            self.persistence_error = None
        except Exception as exc:
            self.persistence_error = f"{type(exc).__name__}: {exc}"
            if required:
                raise RuntimeError(
                    f"Could not create persistent analysis session: {self.persistence_error}"
                ) from exc

    def _emit(self, force=False):
        now = time.time()
        if force or now - self._last_pub > 0.4:
            self._last_pub = now
            self._persist_record(force=force)
            self.publish({"type": "session", "session": self.info()})

    # --------------------------------------------------------------- main loop
    def _guard(self):
        try:
            self._loop()
        except Exception as e:      # noqa
            self.state, self.error = "FAILED", f"{type(e).__name__}: {e}"
            self.ended_at = datetime.now().isoformat()
            self._emit(force=True)

    def _open(self):
        if self.kind == "live":
            params = [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
                cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000,
            ]
            cap = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG, params)
        else:
            cap = cv2.VideoCapture(self.source)
        return cap if cap.isOpened() else None

    def _loop(self):
        s = get_settings()
        detector = Detector()
        names = EXPECTED_CLASSES
        zone_set = load_zone_set(self.camera_id)
        if not zone_set.zones:
            raise RuntimeError("No zones configured for this camera. Draw the camera's assigned zones from the Zone & Tank Setup page.")
        sink = DbSink(self.camera_id, self.kind, self.source_label,
                      session_id=self.id, video_job_id=self.upload_id)
        engine = ProcessEngine(zone_set, sink, self.rules, on_change=lambda: None)
        cap = self._open()
        if cap is None:
            if self.kind == "video":
                raise RuntimeError("Cannot open video file")
            self.state = "DISCONNECTED"; self.error = "Camera connection failed"; self._emit(force=True)
        src_fps = (cap.get(cv2.CAP_PROP_FPS) if cap else 0) or 25.0
        if src_fps > 120 or src_fps < 1:
            src_fps = 25.0
        self.total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) if cap and self.kind == "video" else 0
        stride = max(1, int(round(src_fps / self.process_fps))) if self.kind == "video" else 1
        eff_fps = src_fps / stride if self.kind == "video" else self.process_fps
        tracker = ByteTrackSession(eff_fps)
        self.started_at = datetime.now().isoformat()
        self.state = "RUNNING" if cap else "DISCONNECTED"
        self._emit(force=True)
        frame_idx = 0
        last_live_proc = 0.0
        gap_start = None
        reconnect_delay = 1.0
        last_ts = None
        try:
            while not self._stop.is_set():
                self._run.wait()
                if self._stop.is_set():
                    break
                if cap is None:                                   # live camera down: retry with backoff
                    if gap_start is None:
                        gap_start = datetime.now()
                    self.state, self.error = "DISCONNECTED", "Camera connection lost - retrying"
                    self._emit(force=True)
                    if self._stop.wait(reconnect_delay):
                        break
                    reconnect_delay = min(30.0, reconnect_delay * 2)
                    if self._stop.is_set():
                        break
                    cap = self._open()
                    if cap is not None:
                        self.state, self.error, reconnect_delay = "RUNNING", None, 1.0
                        engine.camera_gap(gap_start, datetime.now())
                        gap_start = None
                        tracker = ByteTrackSession(eff_fps)       # old track ids are meaningless after a gap
                    continue
                if self.kind == "video" and stride > 1:
                    ok = True
                    for _ in range(stride - 1):
                        ok = cap.grab(); frame_idx += 1
                        if not ok:
                            break
                    if not ok:
                        break
                ok, frame = cap.read()
                if not ok:
                    if self.kind == "video":
                        break
                    cap.release(); cap = None; continue
                if self.kind == "live":
                    now = time.time()
                    if now - last_live_proc < 1.0 / self.process_fps:
                        continue
                    last_live_proc = now
                    ts = datetime.now()
                else:
                    pos_ms = cap.get(cv2.CAP_PROP_POS_MSEC)
                    pos = pos_ms / 1000.0 if pos_ms and pos_ms > 0 else frame_idx / src_fps
                    ts = self.base_time + timedelta(seconds=pos)
                    self.video_pos_s = pos
                frame_idx += 1
                h, w = frame.shape[:2]
                self.frame_size = (w, h)

                boxes = detector.detect(frame, self.conf, self.iou)
                tracked = tracker.update(boxes, frame)
                dets = []
                for t in tracked:
                    cname = names.get(t["cls"])
                    bbox = valid_bbox(t["bbox"], w, h)
                    if cname not in {"loaded_basket", "unloaded_basket"} or bbox is None:
                        continue
                    if not np.isfinite(t["conf"]) or t["conf"] < self.conf:
                        continue
                    sig = appearance_signature(frame, bbox) if cname == "loaded_basket" else None
                    dets.append(Det(t["track_id"], cname, t["conf"], bbox, sig))
                engine.process_frame(ts, (w, h), dets)
                last_ts = ts
                self.frames_analysed += 1
                self.snapshot = engine.snapshot(ts)
                self.detections_last = [dict(track_id=t["track_id"], cls=names.get(t["cls"]), conf=round(t["conf"], 3),
                                             bbox=[round(v, 1) for v in t["bbox"]]) for t in tracked]
                b_by_track = {tid: ti.batch.basket_id for tid, ti in engine.tracks.items() if ti.batch}
                vis = draw(frame, zone_set, tracked, b_by_track, self.snapshot, names,
                           f"{self.kind.upper()} {ts:%Y-%m-%d %H:%M:%S}")
                ok_j, jpg = cv2.imencode(".jpg", vis, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok_j:
                    self.latest_jpeg = jpg.tobytes()
                if self.total_frames:
                    self.progress = min(1.0, frame_idx / self.total_frames)
                self._emit()
            if last_ts is not None:
                engine.finish_stream(last_ts)
            self.snapshot = engine.snapshot(last_ts) if last_ts else []
            self.state = "STOPPED" if self._stop.is_set() else "COMPLETED"
            if self.state == "COMPLETED":
                self.progress = 1.0
            self.ended_at = datetime.now().isoformat()
            self._emit(force=True)
        finally:
            if cap is not None:
                cap.release()

class SessionRegistry:
    def __init__(self):
        self.sessions: dict[str, AnalysisSession] = {}
        self._lock = threading.Lock()

    def add(self, s: AnalysisSession):
        with self._lock:
            self.sessions[s.id] = s

    def add_if_camera_available(self, s: AnalysisSession) -> bool:
        with self._lock:
            if any(
                existing.camera_id == s.camera_id
                and self.is_active(existing)
                for existing in self.sessions.values()
            ):
                return False
            self.sessions[s.id] = s
            return True

    def remove(self, sid: str):
        with self._lock:
            return self.sessions.pop(sid, None)

    def all_sessions(self) -> list[AnalysisSession]:
        with self._lock:
            return list(self.sessions.values())

    def get(self, sid: str) -> AnalysisSession | None:
        with self._lock:
            return self.sessions.get(sid)

    ACTIVE_STATES = ("CREATED", "RUNNING", "PAUSED", "DISCONNECTED")

    @classmethod
    def is_active(cls, session) -> bool:
        thread = getattr(session, "_thread", None)
        return (
            session.state in cls.ACTIVE_STATES
            or (thread is not None and thread.is_alive())
        )

    def active_for_camera(self, camera_id: str) -> list:
        with self._lock:
            return [
                s for s in self.sessions.values()
                if s.camera_id == camera_id and self.is_active(s)
            ]

    def active_live(self, camera_id: str):
        with self._lock:
            for s in self.sessions.values():
                if (
                    s.kind == "live"
                    and s.camera_id == camera_id
                    and self.is_active(s)
                ):
                    return s
            return None
