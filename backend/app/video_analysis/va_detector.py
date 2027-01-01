"""Independent copy of YOLO detection & ByteTrack tracking for 5-Camera Video Analysis.

Maintains its own module-level model reference, FIFO inference lock, class mappings,
and per-camera ByteTrack sessions so Video Analysis NEVER shares mutable runtime state
with the Live Camera detection pipeline.
"""
from __future__ import annotations

from collections import deque
import os
import threading
import numpy as np

from ..core.config import get_settings

EXPECTED_CLASSES: dict[int, str] = {}
CLASS_IDS: dict[str, int] = {}

_SEMANTIC_CLASSES = {
    "loaded basket": "loaded_basket",
    "unloaded basket": "unloaded_basket",
    "empty basket": "unloaded_basket",
}

_va_model = None
_va_model_lock = threading.Lock()
_va_resolved_device = None
_va_cpu_threads_configured = False


def get_va_model():
    """Load the YOLO model once for Video Analysis and verify its two basket classes."""
    global _va_model
    with _va_model_lock:
        if _va_model is None:
            from ultralytics import YOLO

            s = get_settings()
            m = YOLO(s.model_path)
            metadata = m.names
            items = metadata.items() if isinstance(metadata, dict) else enumerate(metadata)
            class_names = {}
            for class_id, label in items:
                try:
                    class_id = int(class_id)
                except (TypeError, ValueError) as exc:
                    raise RuntimeError("Model metadata contains an invalid class ID") from exc
                normalized = " ".join(
                    str(label).strip().lower().replace("_", " ").replace("-", " ").split()
                )
                semantic_name = _SEMANTIC_CLASSES.get(normalized)
                if semantic_name is None:
                    raise RuntimeError(
                        f"Unsupported model class {label!r} at index {class_id}; "
                        "crane_hook and additional operational classes are not allowed"
                    )
                class_names[class_id] = semantic_name
            if len(class_names) != 2 or set(class_names.values()) != {
                "loaded_basket", "unloaded_basket"
            }:
                raise RuntimeError(
                    "Model metadata must contain exactly Loaded Basket and Unloaded Basket"
                )
            EXPECTED_CLASSES.clear()
            EXPECTED_CLASSES.update(class_names)
            CLASS_IDS.clear()
            CLASS_IDS.update({name: class_id for class_id, name in class_names.items()})
            _va_model = m
    return _va_model


def _configure_cpu_threads() -> int | None:
    global _va_cpu_threads_configured
    if _va_cpu_threads_configured:
        return None
    _va_cpu_threads_configured = True
    try:
        import torch
        cpus = os.cpu_count() or 4
        target = min(12, max(1, (cpus * 3) // 5))
        torch.set_num_threads(target)
        return target
    except Exception:
        return None


class _FairInferLock:
    """Strict FIFO lock preventing any single camera from starving the others."""

    def __init__(self):
        self._cond = threading.Condition()
        self._owner = None
        self._queue: deque[int] = deque()

    def __enter__(self):
        tid = threading.get_ident()
        with self._cond:
            self._queue.append(tid)
            while self._owner is not None or self._queue[0] != tid:
                self._cond.wait()
            self._queue.popleft()
            self._owner = tid
        return self

    def __exit__(self, exc_type, exc, tb):
        with self._cond:
            self._owner = None
            self._cond.notify_all()
        return False


def _device():
    global _va_resolved_device
    d = get_settings().device
    if d != "auto":
        return d
    if _va_resolved_device is not None:
        return _va_resolved_device
    try:
        import torch
        _va_resolved_device = 0 if torch.cuda.is_available() else "cpu"
    except Exception:
        _va_resolved_device = "cpu"
    return _va_resolved_device


def valid_bbox(bbox, frame_width: int, frame_height: int) -> tuple[float, float, float, float] | None:
    """Return a finite, positive, frame-clipped bounding box or None."""
    try:
        x1, y1, x2, y2 = (float(value) for value in bbox)
    except (TypeError, ValueError):
        return None
    if not all(np.isfinite(value) for value in (x1, y1, x2, y2)):
        return None
    x1 = max(0.0, min(float(frame_width), x1))
    y1 = max(0.0, min(float(frame_height), y1))
    x2 = max(0.0, min(float(frame_width), x2))
    y2 = max(0.0, min(float(frame_height), y2))
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2, y2


class VideoAnalysisDetector:
    """Independent YOLO detector for offline 5-camera Video Analysis sessions."""

    _infer_lock = _FairInferLock()

    def detect(self, frame: np.ndarray, conf: float, iou: float):
        s = get_settings()
        model = get_va_model()
        dev = _device()
        if dev == "cpu":
            _configure_cpu_threads()
        with self._infer_lock:
            try:
                import torch
                with torch.inference_mode():
                    res = model.predict(
                        frame, conf=conf, iou=iou, imgsz=s.imgsz, device=dev, verbose=False
                    )[0]
            except ImportError:
                res = model.predict(
                    frame, conf=conf, iou=iou, imgsz=s.imgsz, device=dev, verbose=False
                )[0]
        return res.boxes


class VideoAnalysisByteTrackSession:
    """Independent ByteTrack instance per video camera (IDs never leak across cameras/sessions)."""

    def __init__(self, fps: float):
        from ultralytics.trackers.byte_tracker import BYTETracker
        from ultralytics.utils import IterableSimpleNamespace, YAML
        from ultralytics.utils.checks import check_yaml

        cfg = IterableSimpleNamespace(**YAML.load(check_yaml("bytetrack.yaml")))
        cfg.track_buffer = max(30, int(15 * max(fps, 1)))
        self.tracker = BYTETracker(cfg)

    def update(self, boxes, frame) -> list[dict]:
        """Returns [{track_id, cls, conf, bbox}] for tracked detections."""
        if boxes is None or len(boxes) == 0:
            from ultralytics.engine.results import Boxes
            self.tracker.update(
                Boxes(np.zeros((0, 6), dtype=np.float32), frame.shape[:2]), frame
            )
            return []
        det = boxes.cpu().numpy() if hasattr(boxes, "cpu") else boxes
        tr = self.tracker.update(det, frame)
        out = []
        height, width = frame.shape[:2]
        for t in tr:
            x1, y1, x2, y2, tid, conf, cls = t[:7]
            bbox = valid_bbox((x1, y1, x2, y2), width, height)
            confidence = float(conf)
            if bbox is None or not np.isfinite(confidence) or confidence < 0.0 or confidence > 1.0:
                continue
            out.append(dict(track_id=int(tid), cls=int(cls), conf=confidence, bbox=bbox))
        return out
