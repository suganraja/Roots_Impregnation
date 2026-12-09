"""YOLO detection (best.pt, loaded once) and per-session ByteTrack tracking."""
from __future__ import annotations
import threading
from types import SimpleNamespace
import numpy as np

from ..core.config import get_settings

EXPECTED_CLASSES: dict[int, str] = {}
CLASS_IDS: dict[str, int] = {}

_SEMANTIC_CLASSES = {
    "loaded basket": "loaded_basket",
    "unloaded basket": "unloaded_basket",
    "empty basket": "unloaded_basket",
}

_model = None
_model_lock = threading.Lock()


def get_model():
    """Load the shared model once and derive its two basket classes from model metadata."""
    global _model
    with _model_lock:
        if _model is None:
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
                        "Model metadata must contain exactly Loaded Basket and Unloaded Basket"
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
            _model = m
    return _model


def _device():
    d = get_settings().device
    if d != "auto":
        return d
    try:
        import torch
        return 0 if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


class Detector:
    """Stateless detection; safe to share between sessions (inference is serialised by a lock)."""
    _infer_lock = threading.Lock()

    def detect(self, frame: np.ndarray, conf: float, iou: float):
        s = get_settings()
        model = get_model()
        with self._infer_lock:
            res = model.predict(frame, conf=conf, iou=iou, imgsz=s.imgsz, device=_device(), verbose=False)[0]
        return res.boxes   # ultralytics Boxes: .xyxy .conf .cls .xywh


class ByteTrackSession:
    """One independent ByteTrack instance per analysis session (IDs never leak between sources)."""

    def __init__(self, fps: float):
        from ultralytics.trackers.byte_tracker import BYTETracker
        from ultralytics.utils import IterableSimpleNamespace, YAML
        from ultralytics.utils.checks import check_yaml
        cfg = IterableSimpleNamespace(**YAML.load(check_yaml("bytetrack.yaml")))
        cfg.track_buffer = max(30, int(15 * max(fps, 1)))   # lost tracks are kept ~15 s (this version counts frames)
        self.tracker = BYTETracker(cfg)

    def update(self, boxes, frame) -> list[dict]:
        """Returns [{track_id, cls, conf, bbox}] for tracked detections."""
        if boxes is None or len(boxes) == 0:
            from ultralytics.engine.results import Boxes
            self.tracker.update(Boxes(np.zeros((0, 6), dtype=np.float32), frame.shape[:2]), frame)   # ages lost tracks
            return []
        det = boxes.cpu().numpy() if hasattr(boxes, "cpu") else boxes
        tr = self.tracker.update(det, frame)
        out = []
        for t in tr:
            x1, y1, x2, y2, tid, conf, cls = t[:7]
            out.append(dict(track_id=int(tid), cls=int(cls), conf=float(conf), bbox=(float(x1), float(y1), float(x2), float(y2))))
        return out
