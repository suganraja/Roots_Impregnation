"""Recorded-video production records: daily BATCH/BASKET counters and incremental saving.

Everything lives in `AnalysisSessionRecord` rows of kind `memory_video`. Global LIVE tables are
neither read nor written, so recorded video has its own counters.
"""
from __future__ import annotations

import threading
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..batch_manager.global_live_ids import daily_identifier, next_daily_number
from ..core.time_utils import utc_now
from ..database.models import AnalysisSessionRecord
from ..database.session import session_scope

_LOCK = threading.Lock()
_SEQ_KIND = "video_seq"   # one row per issued batch number; report purges never touch it


def _next_batch_number(when: date) -> int:
    with session_scope() as db:
        summaries = list(db.scalars(
            select(AnalysisSessionRecord.summary).where(AnalysisSessionRecord.kind == "memory_video")
        ))
        reserved = list(db.scalars(
            select(AnalysisSessionRecord.id).where(AnalysisSessionRecord.kind == _SEQ_KIND)
        ))
    batches = [b.get("batch_id") for s in summaries for b in (s or {}).get("batches") or []]
    baskets = [b.get("basket_id") for s in summaries for b in (s or {}).get("baskets") or []]
    used_baskets = next_daily_number("BASKET", when, baskets) - 1
    return max(
        next_daily_number("BATCH", when, batches),
        next_daily_number("VIDSEQ", when, reserved),
        (used_baskets + 1) // 2 + 1,   # never reuse a basket number from older reports
    )


def allocate_id(prefix: str, when: date) -> str:
    """Reserve the next BATCH-YYYYMMDD-NNN. Basket numbers follow from it (2N-1, 2N).

    The reservation row's primary key makes the number unique across restarts and processes.
    """
    if prefix != "BATCH":
        raise ValueError("Only batch numbers are allocated; basket numbers follow the batch.")
    with _LOCK:
        number = _next_batch_number(when)
        while True:
            key = daily_identifier("VIDSEQ", when, number, 3)
            try:
                with session_scope() as db:
                    db.add(AnalysisSessionRecord(
                        id=key, kind=_SEQ_KIND, source_label=key, status="RESERVED",
                    ))
                return daily_identifier("BATCH", when, number, 3)
            except IntegrityError:
                number += 1   # another worker took it first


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
