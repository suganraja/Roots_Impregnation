"""Asynchronous, deduplicated Entry/Exit JPEG image evidence capture for Global LIVE."""
from __future__ import annotations

import logging
import queue
import threading
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy import select

from ..core.config import get_settings
from ..core.time_utils import utc_now
from ..database.global_live_models import (
    BasketImageEvidence,
    GlobalBasket,
    GlobalBasketEvent,
    GlobalLiveBatchMembership,
)
from ..database.session import session_scope

logger = logging.getLogger(__name__)


def _safe_seg(val: str | None, fallback: str) -> str:
    raw = (val or "").strip() or fallback
    return "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in raw)


def _parse_ts(val: str | None) -> datetime:
    if not val:
        return utc_now()
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        return dt.replace(tzinfo=None) if dt.tzinfo else dt
    except Exception:
        return utc_now()


def evaluate_image_quality(jpeg_bytes: bytes) -> dict:
    """Inspect decoded JPEG sharpness, exposure, and validity without modifying pixels."""
    arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None or img.size == 0:
        return {"valid": False, "sharpness_score": 0.0, "exposure_mean": 0.0, "quality_status": "INVALID_IMAGE"}
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    exposure = float(np.mean(gray))
    if exposure < 18.0 or exposure > 248.0:
        q_status = "LOW_EXPOSURE"
    elif sharpness < 15.0:
        q_status = "BLURRY"
    else:
        q_status = "GOOD"
    return {
        "valid": True,
        "width": int(w),
        "height": int(h),
        "sharpness_score": round(sharpness, 2),
        "exposure_mean": round(exposure, 2),
        "quality_status": q_status,
    }


class EvidenceCaptureService:
    """Bounded async writer so disk I/O never blocks live YOLO inference."""

    def __init__(self):
        self._queue: queue.Queue = queue.Queue(maxsize=128)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._dropped_count: int = 0

    def status(self) -> dict:
        return {
            "queue_depth": self._queue.qsize(),
            "queue_maxsize": self._queue.maxsize,
            "dropped_count": self._dropped_count,
        }

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run, name="basket-evidence-writer", daemon=True
                )
                self._thread.start()

    def enqueue_event_image(
        self,
        event: dict,
        jpeg_bytes: bytes | None,
        width: int | None = None,
        height: int | None = None,
    ) -> bool:
        ev_name = (event or {}).get("event")
        is_entry = ev_name == "zone_entry" or (ev_name == "zone_transition" and bool((event or {}).get("to_zone")))
        if not is_entry and ev_name != "zone_exit":
            return False
        self._ensure_worker()
        try:
            self._queue.put_nowait((dict(event), jpeg_bytes, width, height))
            return True
        except queue.Full:
            self._dropped_count += 1
            logger.warning("Evidence capture queue full; dropping %s (dropped=%d)", ev_name, self._dropped_count)
            return False

    def _run(self) -> None:
        while True:
            event, jpeg_bytes, width, height = self._queue.get()
            try:
                self.capture_sync(event, jpeg_bytes, width, height)
            except Exception:
                logger.exception("Failed persisting basket image evidence")
            finally:
                self._queue.task_done()

    def capture_sync(
        self,
        event: dict,
        jpeg_bytes: bytes | None,
        width: int | None = None,
        height: int | None = None,
    ) -> BasketImageEvidence | None:
        ev_name = event.get("event")
        is_entry = ev_name == "zone_entry" or (ev_name == "zone_transition" and bool(event.get("to_zone")))
        if not is_entry and ev_name != "zone_exit":
            return None
        event_type = "ZONE_ENTER" if is_entry else "ZONE_EXIT"
        basket_id = event.get("basket_id")
        zone_id = str(event.get("zone_id") or event.get("to_zone") or "")
        camera_id = str(event.get("camera_id") or "")
        visit_no = int(event.get("visit_no") or 1)
        captured_at = _parse_ts(event.get("timestamp"))
        event_key = f"{event_type}:{basket_id or 'UNRESOLVED'}:{zone_id}:{visit_no}"

        with session_scope() as db:
            existing = db.scalar(
                select(BasketImageEvidence).where(BasketImageEvidence.event_key == event_key)
            )
            if existing is not None:
                return existing

            global_basket_id = None
            batch_id = event.get("batch_id")
            if basket_id:
                basket = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == basket_id))
                if basket is not None:
                    global_basket_id = basket.id
                    if not batch_id:
                        mem = db.scalar(
                            select(GlobalLiveBatchMembership).where(
                                GlobalLiveBatchMembership.global_basket_id == basket.id
                            )
                        )
                        if mem is not None:
                            batch_id = mem.batch_id

            failure_reason = None
            if not basket_id:
                status = "UNRESOLVED"
                rel_path = None
                failure_reason = "Unresolved basket identity"
            elif not jpeg_bytes:
                status = "MISSING_FRAME"
                rel_path = None
                failure_reason = "Camera frame bytes unavailable"
            else:
                q_info = evaluate_image_quality(jpeg_bytes)
                if not q_info.get("valid"):
                    status = "STORAGE_ERROR"
                    rel_path = None
                    failure_reason = "Decoded evidence image is invalid or corrupted"
                else:
                    width = width or q_info.get("width")
                    height = height or q_info.get("height")
                    rel_path = None
                    status = "STORAGE_ERROR"
                    failure_reason = "Evidence disk write failed after bounded retry"
                    for attempt in range(2):
                        try:
                            data_dir = Path(get_settings().data_dir).resolve()
                            day_str = captured_at.strftime("%Y-%m-%d")
                            rel = (
                                Path("evidence")
                                / day_str
                                / _safe_seg(batch_id, "NO_BATCH")
                                / _safe_seg(basket_id, "UNRESOLVED")
                                / f"{_safe_seg(zone_id, 'Z')}_{event_type}_v{visit_no}.jpg"
                            )
                            target = (data_dir / rel).resolve()
                            if data_dir not in target.parents:
                                raise ValueError("Unsafe evidence path")
                            target.parent.mkdir(parents=True, exist_ok=True)
                            tmp = target.with_suffix(".tmp")
                            tmp.write_bytes(jpeg_bytes)
                            tmp.replace(target)
                            if not target.is_file() or target.stat().st_size == 0:
                                raise OSError("Written evidence file missing or empty")
                            rel_path = rel.as_posix()
                            status = "SAVED"
                            failure_reason = None
                            break
                        except Exception as exc:
                            failure_reason = f"Evidence disk write failed: {type(exc).__name__}"
                            if attempt == 1:
                                logger.exception("Evidence disk write failed for %s", event_key)

            row = BasketImageEvidence(
                global_basket_id=global_basket_id,
                batch_id=batch_id,
                basket_id=basket_id,
                camera_id=camera_id,
                zone_id=zone_id,
                visit_no=visit_no,
                event_type=event_type,
                event_key=event_key,
                captured_at=captured_at,
                file_path=rel_path,
                capture_status=status,
                width=width,
                height=height,
            )
            db.add(row)
            if status in {"STORAGE_ERROR", "MISSING_FRAME"} and global_basket_id is not None:
                fail_key = f"IMAGE_CAPTURE_FAILED:{event_key}"
                if db.scalar(select(GlobalBasketEvent.id).where(GlobalBasketEvent.event_key == fail_key)) is None:
                    db.add(GlobalBasketEvent(
                        global_basket_id=global_basket_id,
                        event_key=fail_key,
                        event_type="IMAGE_CAPTURE_FAILED",
                        camera_id=camera_id,
                        zone_id=zone_id,
                        occurred_at=captured_at,
                        detail={"reason": failure_reason or status, "event_key": event_key, "capture_status": status},
                    ))
            db.flush()
            db.expunge(row)
            return row


evidence_capture_service = EvidenceCaptureService()
