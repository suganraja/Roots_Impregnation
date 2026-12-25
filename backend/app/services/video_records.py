"""Recorded-video production records: daily BATCH/BASKET counters and incremental saving.

Everything lives in `AnalysisSessionRecord` rows of kind `memory_video`. Global LIVE tables are
neither read nor written, so recorded video has its own counters.
"""
from __future__ import annotations

import threading
from datetime import date

from sqlalchemy import select

from ..batch_manager.global_live_ids import daily_identifier, next_daily_number
from ..core.time_utils import utc_now
from ..database.models import AnalysisSessionRecord
from ..database.session import session_scope

_LOCK = threading.Lock()
_ISSUED: dict[tuple[str, date], int] = {}   # IDs handed out but maybe not saved yet
_WIDTH = {"BATCH": 3, "BASKET": 4}
_KEYS = {"BATCH": ("batches", "batch_id"), "BASKET": ("baskets", "basket_id")}


def allocate_id(prefix: str, when: date) -> str:
    """Next unused BATCH-YYYYMMDD-NNN or BASKET-YYYYMMDD-NNNN (independent counters)."""
    group, key = _KEYS[prefix]
    with _LOCK:
        with session_scope() as db:
            saved = [
                item.get(key)
                for summary in db.scalars(
                    select(AnalysisSessionRecord.summary).where(AnalysisSessionRecord.kind == "memory_video")
                )
                for item in (summary or {}).get(group) or []
            ]
        number = max(next_daily_number(prefix, when, saved), _ISSUED.get((prefix, when), 0) + 1)
        _ISSUED[(prefix, when)] = number
        return daily_identifier(prefix, when, number, _WIDTH[prefix])


def save_report(report: dict) -> None:
    """Insert the report record, or update it if this run already saved it."""
    ai = report.get("ai_details") or {}
    now = utc_now()
    with session_scope() as db:
        rec = db.get(AnalysisSessionRecord, report["report_id"])
        if rec is None:
            rec = AnalysisSessionRecord(
                id=report["report_id"], kind="memory_video", upload_id=None,
                source_label=report["report_id"], started_at=now,
            )
            db.add(rec)
        rec.camera_id = report.get("camera_id")
        rec.status = report["status"]
        rec.progress = ai.get("percent_processed") or 0
        rec.frames_analysed = ai.get("frames_analyzed") or 0
        rec.total_frames = ai.get("total_frames_estimated") or (
            (ai.get("frames_analyzed") or 0) + (ai.get("frames_skipped") or 0)
        )
        rec.video_pos_s = ai.get("last_processed_timestamp_s") or 0
        rec.ended_at = None if report["status"] == "RUNNING" else now
        rec.summary = report


def close_unfinished(report_id: str) -> None:
    """An analysis that failed after saving records must not stay RUNNING."""
    with session_scope() as db:
        rec = db.get(AnalysisSessionRecord, report_id)
        if rec is not None and rec.status == "RUNNING":
            rec.status = "PARTIAL"
            rec.ended_at = utc_now()
            rec.summary = {**rec.summary, "status": "PARTIAL"}
