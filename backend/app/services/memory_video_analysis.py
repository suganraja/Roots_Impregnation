"""True memory-only video analysis using PyAV (av) and zero-copy MemoryViewStream.

Never writes uploaded video bytes, frames, thumbnails, or hashes to disk,
temporary directories, or database BLOBs. Only structured report metadata
and detection/timeline summaries are returned and persisted.

Note: Python and OS memory management cannot guarantee forensic zeroization
of freed process memory, though all buffers and decoder references are
explicitly cleared and released in finally blocks.
"""
from __future__ import annotations

import ctypes
import io
import os
import threading
import time
from typing import Callable

import av
import numpy as np
import torch

from ..core.config import get_settings
from ..core.time_utils import aware_utc_now, ist_iso
from ..detection import detector
from ..tracking.association import appearance_signature

MAX_MEMORY_VIDEO_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB exact limit
LARGE_VIDEO_THRESHOLD_BYTES = 200 * 1024 * 1024  # 200 MiB threshold for exclusive large-video lock
MEMORY_SAFETY_HEADROOM_BYTES = 768 * 1024 * 1024  # 768 MiB headroom for decode + inference + OS
MAX_MEMORY_VIDEO_DURATION_S: float | None = None  # Bounded by 2 GiB file limit and available RAM
MAX_RESOLUTION_DIM = 4096
MAX_CONCURRENT_ANALYSES = 2
DEFAULT_TIMEOUT_S: float | None = None  # Computed dynamically from video duration & device
DEFAULT_SAMPLE_FPS = 2.0
INFERENCE_BATCH_SIZE = 8
ALLOWED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm"}

_CONCURRENCY_SEM = threading.Semaphore(MAX_CONCURRENT_ANALYSES)
_LARGE_VIDEO_SEM = threading.Semaphore(1)
_CANCEL_LOCK = threading.Lock()
_CANCEL_EVENTS: dict[str, threading.Event] = {}
_PROGRESS_LOCK = threading.Lock()
_PROGRESS_MAP: dict[str, dict] = {}
_STREAM_LOCK = threading.Lock()
_STREAM_QUEUES: dict[str, list] = {}


def init_stream_queue(request_id: str) -> None:
    if not request_id:
        return
    with _STREAM_LOCK:
        _STREAM_QUEUES[request_id] = []


def publish_stream_event(request_id: str, event: dict) -> None:
    if not request_id:
        return
    with _STREAM_LOCK:
        q = _STREAM_QUEUES.get(request_id)
        if q is not None:
            q.append(event)


def drain_stream_events(request_id: str, cursor: int) -> tuple[list[dict], int]:
    with _STREAM_LOCK:
        q = _STREAM_QUEUES.get(request_id)
        if q is None:
            return [], cursor
        items = q[cursor:]
        return items, len(q)


def clear_stream_queue(request_id: str) -> None:
    if not request_id:
        return
    with _STREAM_LOCK:
        _STREAM_QUEUES.pop(request_id, None)


class MemoryVideoError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


class MemoryViewStream(io.RawIOBase):
    """Seekable, read-only stream over a bytearray with zero extra buffer copy."""

    def __init__(self, buf: bytes | bytearray):
        self._mv = memoryview(buf)
        self._pos = 0
        self._len = len(self._mv)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            new_pos = offset
        elif whence == io.SEEK_CUR:
            new_pos = self._pos + offset
        elif whence == io.SEEK_END:
            new_pos = self._len + offset
        else:
            raise ValueError(f"Unsupported whence: {whence}")
        if new_pos < 0:
            raise ValueError("Negative seek position")
        self._pos = min(new_pos, self._len)
        return self._pos

    def readinto(self, b) -> int:
        if self._pos >= self._len:
            return 0
        n = min(len(b), self._len - self._pos)
        b[:n] = self._mv[self._pos:self._pos + n]
        self._pos += n
        return n

    def close(self) -> None:
        try:
            self._mv.release()
        except Exception:
            pass
        super().close()


def get_available_memory_bytes() -> int:
    """Return available physical RAM in bytes (Windows/Linux)."""
    if os.name == "nt":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        stat = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return int(stat.ullAvailPhys)
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except Exception:
        pass
    return 0


def ensure_memory_available(required_bytes: int) -> None:
    """Reject large allocations cleanly when available RAM is insufficient."""
    if required_bytes <= 64 * 1024 * 1024:
        return
    avail = get_available_memory_bytes()
    if avail > 0 and avail < required_bytes + MEMORY_SAFETY_HEADROOM_BYTES:
        raise MemoryVideoError(
            "Insufficient server memory available for in-memory video processing. "
            f"Available: {avail // (1024 * 1024)} MB, required with headroom: "
            f"{(required_bytes + MEMORY_SAFETY_HEADROOM_BYTES) // (1024 * 1024)} MB.",
            status_code=507,
        )


def register_cancel_token(request_id: str) -> threading.Event:
    ev = threading.Event()
    with _CANCEL_LOCK:
        _CANCEL_EVENTS[request_id] = ev
    return ev


def trigger_cancel(request_id: str) -> bool:
    with _CANCEL_LOCK:
        ev = _CANCEL_EVENTS.get(request_id)
        if ev is not None:
            ev.set()
            return True
        return False


def clear_cancel_token(request_id: str) -> None:
    with _CANCEL_LOCK:
        _CANCEL_EVENTS.pop(request_id, None)


def update_progress(request_id: str, **fields) -> None:
    if not request_id:
        return
    with _PROGRESS_LOCK:
        cur = _PROGRESS_MAP.get(request_id, {})
        cur.update(fields)
        _PROGRESS_MAP[request_id] = cur


def get_progress(request_id: str) -> dict | None:
    if not request_id:
        return None
    with _PROGRESS_LOCK:
        cur = _PROGRESS_MAP.get(request_id)
        return dict(cur) if cur is not None else None


def clear_progress(request_id: str) -> None:
    if not request_id:
        return
    with _PROGRESS_LOCK:
        _PROGRESS_MAP.pop(request_id, None)


def validate_filename_extension(filename: str | None) -> str:
    ext = os.path.splitext((filename or "").strip())[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise MemoryVideoError(
            f"Unsupported video format '{ext or 'unknown'}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
            status_code=415,
        )
    return ext


def _resolve_runtime_device(model) -> tuple[str, bool, int | str]:
    target = detector._device() if hasattr(detector, "_device") else (0 if torch.cuda.is_available() else "cpu")
    cuda_ok = bool(torch.cuda.is_available()) and target != "cpu"
    if cuda_ok:
        gpu_name = torch.cuda.get_device_name(0) if torch.cuda.device_count() > 0 else "cuda:0"
        return f"cuda:0 ({gpu_name})", True, target
    return "cpu", False, "cpu"


def analyze_video_bytes(
    raw_bytes: bytes | bytearray,
    *,
    camera_id: str | None = None,
    request_id: str = "",
    cancel_event: threading.Event | None = None,
    timeout_s: float | None = DEFAULT_TIMEOUT_S,
    is_disconnected: Callable[[], bool] | None = None,
    report_id: str = "",
    upload_duration_s: float = 0.0,
    filename: str | None = None,
    sample_fps: float | None = None,
    inference_imgsz: int | None = None,
    force_cpu: bool = False,
    batch_size: int | None = None,
    manual_zones: list[dict] | None = None,
    session_id: str | None = None,
    id_allocator: Callable | None = None,
    on_records: Callable[[dict], None] | None = None,
) -> dict:
    """Decode and analyze video bytes strictly in memory via PyAV + MemoryViewStream."""
    if not raw_bytes:
        raise MemoryVideoError("Uploaded video is empty.", status_code=400)
    size_bytes = len(raw_bytes)
    if size_bytes > MAX_MEMORY_VIDEO_BYTES:
        raise MemoryVideoError(
            f"Video exceeds memory-only limit ({MAX_MEMORY_VIDEO_BYTES // (1024 * 1024)} MB).",
            status_code=413,
        )

    is_large = size_bytes > LARGE_VIDEO_THRESHOLD_BYTES
    large_acquired = False
    if is_large:
        large_acquired = _LARGE_VIDEO_SEM.acquire(timeout=1.0)
        if not large_acquired:
            raise MemoryVideoError(
                "Another large (>200 MB) video analysis is already running. Please retry after it completes.",
                status_code=429,
            )

    sem_acquired = _CONCURRENCY_SEM.acquire(timeout=5.0)
    if not sem_acquired:
        if large_acquired:
            _LARGE_VIDEO_SEM.release()
        raise MemoryVideoError("Too many concurrent video analyses in progress. Please retry shortly.", status_code=429)

    started = time.monotonic()
    effective_camera_id = (camera_id or "").strip() or "MANUAL_UPLOAD"
    stream_obj: MemoryViewStream | None = None
    container = None
    frame = None
    batch_frames: list[np.ndarray] = []
    batch_meta: list[tuple[float, int]] = []

    try:
        update_progress(
            request_id,
            stage="decoding",
            decode_pct=0,
            inference_pct=0,
            processed_frames=0,
            processed_duration_s=0.0,
            elapsed_s=round(upload_duration_s, 2),
        )

        stream_obj = MemoryViewStream(raw_bytes)
        try:
            container = av.open(stream_obj, mode="r")
        except Exception as exc:
            raise MemoryVideoError(f"Invalid or unreadable video container: {exc}", status_code=422) from exc

        video_streams = [s for s in container.streams if s.type == "video"]
        if not video_streams:
            raise MemoryVideoError("No video stream found in uploaded file.", status_code=422)

        stream = video_streams[0]
        codec_name = getattr(stream.codec_context, "name", None) or "unknown"
        width = int(getattr(stream.codec_context, "width", 0) or 0)
        height = int(getattr(stream.codec_context, "height", 0) or 0)
        if width <= 0 or height <= 0 or width > MAX_RESOLUTION_DIM or height > MAX_RESOLUTION_DIM:
            raise MemoryVideoError(f"Unsupported video resolution: {width}x{height}.", status_code=422)

        fps = float(stream.average_rate) if stream.average_rate else 25.0
        if fps <= 0:
            fps = 25.0
        duration_s = (
            float(container.duration / av.time_base)
            if container.duration is not None
            else (float(stream.duration * stream.time_base) if stream.duration and stream.time_base else 0.0)
        )
        if MAX_MEMORY_VIDEO_DURATION_S is not None and duration_s > MAX_MEMORY_VIDEO_DURATION_S:
            raise MemoryVideoError(
                f"Video duration ({round(duration_s, 1)}s) exceeds limit ({int(MAX_MEMORY_VIDEO_DURATION_S)}s).",
                status_code=422,
            )

        settings = get_settings()
        model = None
        model_name = "ultralytics-yolo"
        runtime_device = "cpu"
        using_cuda = False
        predict_device: int | str = "cpu"
        warnings: list[str] = []
        try:
            model = detector.get_model()
            if force_cpu:
                runtime_device, using_cuda, predict_device = "cpu", False, "cpu"
            else:
                runtime_device, using_cuda, predict_device = _resolve_runtime_device(model)
        except Exception as exc:
            raise MemoryVideoError(f"AI model unavailable, no frame was analyzed: {exc}", status_code=503) from exc
        if model is None:
            raise MemoryVideoError("AI model unavailable, no frame was analyzed.", status_code=503)

        eff_sample_fps = float(
            sample_fps
            if sample_fps is not None
            else fps
        )
        # Every decoded frame goes to YOLO (CPU too) unless a caller asks to sample.
        sample_step = 1 if sample_fps is None else max(1, int(round(fps / max(0.5, eff_sample_fps))))
        est_sampled_frames = max(1, int(round((duration_s * fps) / sample_step))) if duration_s > 0 else 0
        est_total_frames = max(est_sampled_frames, int(round(duration_s * fps))) if duration_s > 0 else 0
        eff_timeout_s = float(
            timeout_s
            if timeout_s is not None
            else max(1800.0, duration_s * (2.0 if using_cuda else 5.0) + 300.0)
        )

        eff_imgsz = int(
            inference_imgsz
            if inference_imgsz is not None
            else settings.imgsz  # same input size as Live, on GPU and CPU
        )
        eff_batch_size = max(1, int(batch_size if batch_size is not None else INFERENCE_BATCH_SIZE))

        zone_set = None
        if effective_camera_id != "MANUAL_UPLOAD":
            try:
                from ..zones.store import load_zone_set
                zone_set = load_zone_set(effective_camera_id)
            except Exception:
                zone_set = None

        manual_tracker = None
        if manual_zones:
            from .video_zone_tracking import ManualVideoTracker
            from .global_live_coordinator import (
                CONFIRM_SECONDS, ENTRY_MIN_CONFIDENCE, MAX_OBSERVATION_GAP, MIN_OBSERVATIONS,
            )
            # Same entry rules as the Live Camera (single source: the coordinator).
            manual_tracker = ManualVideoTracker(
                manual_zones, width, height, report_id=report_id or "RPT",
                min_confirm_frames=MIN_OBSERVATIONS, min_exit_frames=MIN_OBSERVATIONS,
                confirm_seconds=CONFIRM_SECONDS,
                entry_min_confidence=ENTRY_MIN_CONFIDENCE,
                loaded_only_ids=True,
                max_observation_gap_s=MAX_OBSERVATION_GAP,
                id_allocator=id_allocator,
                require_appearance=True,
            )

        frames_decoded = 0
        frames_analyzed = 0
        frames_skipped = 0
        frames_inferred = 0   # frames actually sent to YOLO
        loaded_count = 0
        empty_count = 0
        rejected_count = 0
        low_conf_count = 0
        multi_basket_frames = 0
        confidences: list[float] = []
        timeline: list[dict] = []
        active_zone_visits: dict[str, dict] = {}
        zone_movements: list[dict] = []
        decode_s = 0.0
        inference_s = 0.0
        saved_report_id: str | None = None
        saved_events = 0
        saved_at = 0.0

        def _save_records(current_ts: float) -> None:
            """Persist as soon as a Tank 1 entry exists, then on every movement and every 5 s."""
            nonlocal saved_report_id, saved_events, saved_at
            if on_records is None or manual_tracker is None or not manual_tracker.identity_registry:
                return
            events = len(manual_tracker.movement_events)
            if events == saved_events and time.monotonic() - saved_at < 5.0:
                return
            on_records({
                **manual_tracker.finalize(current_ts, partial=True),
                "report_available": True,
                "report_id": report_id,
                "video_session_id": session_id,
                "generated_at": ist_iso(aware_utc_now()),
                "status": "RUNNING",
                "camera_id": effective_camera_id,
                "video_metadata": {
                    "filename": os.path.basename((filename or "").strip()) or None,
                    "duration_s": round(duration_s, 2), "width": width, "height": height,
                    "fps": round(fps, 2), "codec": codec_name,
                },
                "detection_summary": {
                    "total_detections": loaded_count + empty_count,
                    "loaded_basket_count": loaded_count, "empty_basket_count": empty_count,
                },
                "ai_details": {
                    "device": runtime_device, "frames_analyzed": frames_analyzed,
                    "frames_decoded": frames_decoded, "frames_skipped": frames_skipped,
                    "total_frames_estimated": est_total_frames, "sampling_interval_frames": sample_step,
                    "last_processed_timestamp_s": round(current_ts, 2),
                    "percent_processed": min(99, int(round(current_ts / duration_s * 100))) if duration_s > 0 else 0,
                },
                "review_flags": ["ANALYSIS_STILL_RUNNING"],
            })
            saved_report_id, saved_events, saved_at = report_id, events, time.monotonic()

        def _close_stale_zones(current_ts: float, seen_zones: set[str]) -> None:
            for zid in list(active_zone_visits.keys()):
                if zid not in seen_zones:
                    vis = active_zone_visits.pop(zid)
                    exit_ts = round(current_ts, 2)
                    dur = round(max(0.0, exit_ts - vis["entry_timestamp_s"]), 2)
                    uncertain = bool(sample_step > 1 and (vis.get("sample_hits", 1) <= 1 or dur <= 1.0))
                    zone_movements.append({
                        "camera_id": effective_camera_id,
                        "zone_id": zid,
                        "zone_name": vis["zone_name"],
                        "basket_class": vis["basket_class"],
                        "entry_timestamp_s": vis["entry_timestamp_s"],
                        "exit_timestamp_s": exit_ts,
                        "duration_s": dur,
                        "avg_confidence": round(sum(vis["confs"]) / len(vis["confs"]), 3) if vis["confs"] else None,
                        "uncertain": uncertain,
                    })

        def _flush_batch() -> None:
            nonlocal inference_s, frames_analyzed, frames_inferred, loaded_count, empty_count, rejected_count
            nonlocal low_conf_count, multi_basket_frames
            if not batch_frames:
                return
            ti0 = time.monotonic()
            if model is not None:
                with torch.inference_mode():
                    res = model.predict(
                        source=batch_frames,
                        conf=settings.conf_threshold,
                        iou=settings.iou_threshold,
                        imgsz=eff_imgsz,
                        device=predict_device,
                        verbose=False,
                    )
                names = getattr(model, "names", {}) or {}
                frames_inferred += len(res)
                for b_idx, r in enumerate(res):
                    v_ts, f_idx = batch_meta[b_idx] if b_idx < len(batch_meta) else (0.0, b_idx)
                    boxes = getattr(r, "boxes", None)
                    if boxes is None:
                        if manual_tracker is not None:
                            manual_tracker.process_frame([], v_ts, f_idx)
                        _close_stale_zones(v_ts, set())
                        continue
                    frame_valid_baskets = 0
                    seen_zones_in_frame: set[str] = set()
                    frame_boxes_payload: list[dict] = []
                    for box in boxes:
                        cls_idx = int(box.cls[0])
                        conf = float(box.conf[0])
                        xyxy_raw = getattr(box, "xyxy", None)
                        bbox_coords = [round(float(v), 1) for v in xyxy_raw[0]] if (xyxy_raw is not None and len(xyxy_raw) > 0) else None
                        raw_name = " ".join(
                            str(names.get(cls_idx, cls_idx)).strip().lower().replace("_", " ").replace("-", " ").split()
                        )
                        semantic = detector._SEMANTIC_CLASSES.get(raw_name)
                        if semantic in ("loaded_basket", "unloaded_basket"):
                            frame_valid_baskets += 1
                            if conf < 0.50:
                                low_conf_count += 1
                            b_cls = "loaded_basket" if semantic == "loaded_basket" else "empty_basket"
                            if b_cls == "loaded_basket":
                                loaded_count += 1
                            else:
                                empty_count += 1
                            confidences.append(conf)
                            if bbox_coords is not None:
                                frame_boxes_payload.append({
                                    "class_name": b_cls,
                                    "confidence": round(conf, 3),
                                    "bbox": bbox_coords,
                                    "rejected": False,
                                })

                            zone_id = None
                            zone_name = None
                            if zone_set and getattr(zone_set, "zones", None):
                                if xyxy_raw is not None and len(xyxy_raw) > 0:
                                    xyxy = [float(v) for v in xyxy_raw[0]]
                                    zid, frac = zone_set.best_zone(xyxy, width, height)
                                    if zid and frac >= 0.25:
                                        zone_id = zid
                                        zone_name = zone_set.by_id[zid].name
                                        seen_zones_in_frame.add(zid)
                                        if zid not in active_zone_visits:
                                            active_zone_visits[zid] = {
                                                "zone_name": zone_name,
                                                "basket_class": b_cls,
                                                "entry_timestamp_s": round(v_ts, 2),
                                                "sample_hits": 1,
                                                "confs": [conf],
                                            }
                                        else:
                                            active_zone_visits[zid]["basket_class"] = b_cls
                                            active_zone_visits[zid]["sample_hits"] += 1
                                            active_zone_visits[zid]["confs"].append(conf)

                            if len(timeline) < 200:
                                timeline.append({
                                    "video_timestamp_s": v_ts,
                                    "event_type": "DETECTION",
                                    "detected_class": b_cls,
                                    "zone_id": zone_id,
                                    "zone_name": zone_name,
                                    "confidence": round(conf, 3),
                                    "observation": (
                                        f"{'Loaded' if b_cls == 'loaded_basket' else 'Empty/unloaded'} basket detected"
                                        + (f" in {zone_name} ({zone_id})" if zone_id else "")
                                    ),
                                })
                        else:
                            rejected_count += 1
                            if bbox_coords is not None:
                                frame_boxes_payload.append({
                                    "class_name": raw_name or "crane_hook",
                                    "confidence": round(conf, 3),
                                    "bbox": bbox_coords,
                                    "rejected": True,
                                })
                    if manual_tracker is not None:
                        for item in frame_boxes_payload:
                            if not item["rejected"]:
                                item["signature"] = appearance_signature(batch_frames[b_idx], item["bbox"])
                        f_events, enriched_valid = manual_tracker.process_frame(frame_boxes_payload, v_ts, f_idx)
                        rejected_only = [b for b in frame_boxes_payload if b.get("rejected")]
                        emit_boxes = enriched_valid + rejected_only
                        for fev in f_events:
                            publish_stream_event(request_id, fev)
                    else:
                        emit_boxes = frame_boxes_payload
                    if emit_boxes:
                        publish_stream_event(request_id, {
                            "type": "detections",
                            "video_timestamp_s": v_ts,
                            "frame_index": f_idx,
                            "frame_width": width,
                            "frame_height": height,
                            "boxes": emit_boxes,
                        })
                    if frame_valid_baskets > 1:
                        multi_basket_frames += 1
                    _close_stale_zones(v_ts, seen_zones_in_frame)
            inference_s += time.monotonic() - ti0
            frames_analyzed += len(batch_frames)
            last_ts = batch_meta[-1][0] if batch_meta else 0.0
            _save_records(last_ts)
            elapsed = time.monotonic() - started
            inf_fps = round(frames_analyzed / max(inference_s, 1e-6), 2)
            pct = min(99, int(round((last_ts / duration_s) * 100))) if duration_s > 0 else 50
            eta_s = round((elapsed / max(pct / 100.0, 0.01)) - elapsed, 1) if pct >= 10 else None
            prog_payload = {
                "stage": "inference",
                "decode_pct": pct,
                "inference_pct": pct,
                "video_duration_s": round(duration_s, 2),
                "processed_duration_s": round(last_ts, 2),
                "processed_frames": frames_analyzed,
                "saved_report_id": saved_report_id,
                "frames_decoded": frames_decoded,
                "frames_inferred": frames_inferred,
                "frames_skipped": frames_skipped,
                "frames_failed": frames_analyzed - frames_inferred,
                "basket_detections": loaded_count + empty_count,
                "confirmed_entries": sum(e["type"] == "zone_entry" for e in manual_tracker.movement_events) if manual_tracker else 0,
                "confirmed_exits": sum(e["type"] == "zone_exit" for e in manual_tracker.movement_events) if manual_tracker else 0,
                "total_frames": est_total_frames,
                "total_sampled_frames": est_sampled_frames,
                "effective_inference_fps": inf_fps,
                "elapsed_s": round(elapsed, 2),
                "eta_s": eta_s,
            }
            update_progress(request_id, **prog_payload)
            publish_stream_event(request_id, {"type": "progress", **prog_payload})
            if manual_tracker is not None:
                publish_stream_event(request_id, {
                    "type": "tracking_update",
                    "video_timestamp_s": round(last_ts, 2),
                    "tracking_rows": manual_tracker.snapshot_tracking_rows(last_ts),
                    "unregistered_review_events": list(manual_tracker.unregistered_review_events),
                    "identity_diagnostics": manual_tracker.identity_diagnostics[-50:],
                    "occupancy": manual_tracker.occupancy(last_ts),
                })
            batch_frames.clear()
            batch_meta.clear()

        user_stopped = False
        reached_eof = False
        last_processed_ts = 0.0

        for idx, frame in enumerate(container.decode(video=0)):
            if cancel_event and cancel_event.is_set():
                user_stopped = True
                break
            if is_disconnected and is_disconnected():
                update_progress(request_id, stage="cancelled")
                raise MemoryVideoError("Client disconnected during video analysis.", status_code=499)
            if time.monotonic() - started > eff_timeout_s:
                update_progress(request_id, stage="error")
                raise MemoryVideoError("Video analysis timed out.", status_code=504)

            frames_decoded += 1
            if idx % sample_step != 0:
                frames_skipped += 1
                continue

            td0 = time.monotonic()
            bgr = frame.to_ndarray(format="bgr24")
            decode_s += time.monotonic() - td0
            video_ts = round(float(frame.pts * stream.time_base), 2) if (frame.pts is not None and stream.time_base) else round(idx / fps, 2)
            batch_frames.append(bgr)
            batch_meta.append((video_ts, idx))
            frame = None

            if len(batch_frames) >= eff_batch_size:
                _flush_batch()
                if batch_meta:
                    pass
                last_processed_ts = round(video_ts, 2)
        else:
            reached_eof = True

        if not user_stopped:
            _flush_batch()
            if frames_analyzed > 0 and duration_s > 0:
                last_processed_ts = round(duration_s, 2)
        else:
            batch_frames.clear()
            batch_meta.clear()
            if frames_analyzed == 0:
                update_progress(request_id, stage="cancelled")
                raise MemoryVideoError("Analysis stopped before any frame was processed.", status_code=499)
            if timeline:
                last_processed_ts = max(last_processed_ts, float(timeline[-1]["video_timestamp_s"]))

        if frames_decoded == 0:
            raise MemoryVideoError("No decodable video frames found.", status_code=422)

        if duration_s <= 0:
            duration_s = round(frames_decoded / fps, 2)
        if reached_eof:
            last_processed_ts = round(duration_s, 2)

        effective_end_ts = last_processed_ts if user_stopped else duration_s
        _close_stale_zones(effective_end_ts, set())

        zone_time_summary: dict[str, dict] = {}
        for mv in zone_movements:
            zid = mv["zone_id"]
            entry = zone_time_summary.setdefault(zid, {
                "zone_name": mv["zone_name"],
                "total_duration_s": 0.0,
                "visit_count": 0,
            })
            entry["total_duration_s"] = round(entry["total_duration_s"] + mv["duration_s"], 2)
            entry["visit_count"] += 1

        uncertain_movements = sum(1 for mv in zone_movements if mv.get("uncertain"))
        review_flags: list[str] = []
        if effective_camera_id != "MANUAL_UPLOAD" and not (zone_set and getattr(zone_set, "zones", None)):
            review_flags.append("NO_ZONES_CONFIGURED_FOR_CAMERA")
        if low_conf_count > 0:
            review_flags.append(f"LOW_CONFIDENCE_DETECTIONS ({low_conf_count})")
        if multi_basket_frames > 0:
            review_flags.append(f"MULTI_BASKET_FRAMES ({multi_basket_frames})")
        if uncertain_movements > 0:
            review_flags.append(f"SAMPLING_GAP_UNCERTAIN_MOVEMENTS ({uncertain_movements})")

        percent_processed = 100.0 if reached_eof else round(min(99.9, (effective_end_ts / max(duration_s, 1e-6)) * 100.0), 1)
        final_status = "PARTIAL" if user_stopped else "COMPLETED"
        stop_reason = "USER_STOPPED" if user_stopped else None

        update_progress(
            request_id,
            stage="partial" if user_stopped else "report",
            decode_pct=percent_processed,
            inference_pct=percent_processed,
            video_duration_s=round(duration_s, 2),
            processed_duration_s=round(effective_end_ts, 2),
            processed_frames=frames_analyzed,
        )

        proc_s = round(time.monotonic() - started, 3)
        eff_inf_fps = round(frames_analyzed / max(inference_s, 1e-6), 2)
        real_time_factor = round(effective_end_ts / max(proc_s, 1e-6), 2)
        cuda_alloc_mb = round(torch.cuda.memory_allocated(0) / (1024 * 1024), 2) if using_cuda else 0.0
        cuda_max_mb = round(torch.cuda.max_memory_allocated(0) / (1024 * 1024), 2) if using_cuda else 0.0
        total_valid = loaded_count + empty_count
        generated_at = ist_iso(aware_utc_now())

        tracker_out = manual_tracker.finalize(effective_end_ts, partial=user_stopped) if manual_tracker is not None else {
            "zones": [],
            "batches": [],
            "baskets": [],
            "identity_registry": [],
            "id_creation_by_zone": {},
            "tracking_columns": [
                "Batch ID", "Basket ID", "Camera", "Current Zone", "Entry Time",
                "Exit Time", "Actual Time / Duration", "Duration Limit",
                "Process Status", "Tracking Status",
            ],
            "tracking_rows": [],
            "movement_events": [],
            "identity_reviews": [],
            "unregistered_review_events": [],
        }
        if tracker_out.get("unregistered_review_events"):
            review_flags.append(f"UNREGISTERED_NON_FIRST_ZONE_DETECTIONS ({len(tracker_out['unregistered_review_events'])})")

        return {
            "report_available": bool(tracker_out.get("tracking_rows")),
            "report_id": report_id,
            "video_session_id": session_id,
            "generated_at": generated_at,
            "status": final_status,
            "stop_reason": stop_reason,
            "reached_eof": reached_eof,
            "camera_id": effective_camera_id,
            "video_metadata": {
                "filename": os.path.basename((filename or "").strip()) or None,
                "duration_s": round(duration_s, 2),
                "width": width,
                "height": height,
                "fps": round(fps, 2),
                "codec": codec_name,
            },
            "executive_summary": {
                "outcome": "COMPLETED",
                "summary_text": (
                    f"Memory-only PyAV analysis completed on {frames_analyzed} sampled frames "
                    f"(sampling every {sample_step} frames from {frames_decoded} decoded) on {runtime_device.upper()}. "
                    f"Detected {loaded_count} loaded and {empty_count} empty basket sightings."
                ),
                "observations": [
                    f"Video resolution {width}x{height}, {round(fps, 2)} FPS, duration {round(duration_s, 2)}s.",
                    f"Valid basket detections: {total_valid}; non-basket/rejected detections: {rejected_count}.",
                ],
            },
            "detection_summary": {
                "total_detections": total_valid,
                "loaded_basket_count": loaded_count,
                "empty_basket_count": empty_count,
                "rejected_count": rejected_count,
                "min_confidence": round(min(confidences), 3) if confidences else None,
                "avg_confidence": round(sum(confidences) / len(confidences), 3) if confidences else None,
                "max_confidence": round(max(confidences), 3) if confidences else None,
                "classes_detected": [
                    c for c, cnt in (("loaded_basket", loaded_count), ("empty_basket", empty_count)) if cnt > 0
                ],
            },
            "timeline": timeline,
            "zone_movements": zone_movements,
            "zone_time_summary": zone_time_summary,
            "review_flags": review_flags,
            **tracker_out,
            "zone_analysis": {
                "observed_in_video": f"{total_valid} visual basket detections across {frames_analyzed} analyzed frames ({len(zone_movements)} zone intervals).",
                "inferred_by_analysis": "Visual-only detection classification; no live multi-camera correlation.",
                "not_verifiable": "Physical tank entry/exit, Global Basket ID continuity, and PLC state cannot be confirmed from an offline video upload alone.",
            },
            "ai_details": {
                "model_name": model_name,
                "device": runtime_device,
                "cuda_available": using_cuda,
                "cuda_mem_allocated_mb": cuda_alloc_mb,
                "cuda_max_mem_mb": cuda_max_mb,
                "inference_imgsz": eff_imgsz,
                "sampling_interval_frames": sample_step,
                "sample_fps": round(fps / sample_step, 2),
                "upload_duration_s": round(upload_duration_s, 3),
                "decode_duration_s": round(decode_s, 3),
                "inference_duration_s": round(inference_s, 3),
                "processing_duration_s": proc_s,
                "effective_inference_fps": eff_inf_fps,
                "real_time_factor": real_time_factor,
                "last_processed_timestamp_s": round(effective_end_ts, 2),
                "percent_processed": percent_processed,
                "total_frames_estimated": est_total_frames,
                "frames_analyzed": frames_analyzed,
                "frames_skipped": frames_skipped,
                "frames_decoded": frames_decoded,
                "frames_inferred": frames_inferred,
                "frames_without_inference": frames_analyzed - frames_inferred,
                "conf_threshold": settings.conf_threshold,
                "warnings": warnings,
                "limitations": [
                    "Memory-only processing: uploaded video bytes and decoded frames were released immediately after analysis.",
                    f"Frame sampling processed 1 of every {sample_step} frames; sub-interval events between sampled frames may not appear.",
                    "Python/OS memory management does not guarantee forensic zeroization of freed process memory.",
                ],
            },
            "conclusion": {
                "overall_result": "ANALYSIS_COMPLETED",
                "findings": f"{total_valid} valid basket detections recorded without persisting any video data.",
                "human_verification_required": [
                    "Verify physical tank entry/exit and batch assignment in Global LIVE / Batch Management.",
                ],
            },
        }
    finally:
        batch_frames.clear()
        batch_meta.clear()
        frame = None
        if container is not None:
            try:
                container.close()
            except Exception:
                pass
        if stream_obj is not None:
            try:
                stream_obj.close()
            except Exception:
                pass
        if isinstance(raw_bytes, bytearray):
            try:
                raw_bytes.clear()
            except Exception:
                pass
        _CONCURRENCY_SEM.release()
        if large_acquired:
            _LARGE_VIDEO_SEM.release()
