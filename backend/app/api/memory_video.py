"""Authenticated Memory-Only Video Analysis API (zero video persistence, report-only storage).

Parses multipart/form-data streams directly in memory using python_multipart.MultipartParser
so uploads up to 2 GiB never trigger Starlette's 1 MiB SpooledTemporaryFile disk rollover.
"""
from __future__ import annotations

import asyncio
import csv
from datetime import date
import hashlib
from io import BytesIO, StringIO
import json
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from python_multipart.multipart import MultipartParser, parse_options_header
from sqlalchemy import select

from .auth import require_roles
from ..core.time_utils import IST, aware_utc_now, format_datetime, ist_iso, to_ist
from ..database.models import AnalysisSessionRecord
from ..database.session import session_scope
from ..reports.letterhead import build_rcpl_letterhead_flowables, draw_rcpl_footer
from ..services.video_records import allocate_id, close_unfinished, save_report
from ..services.video_zone_tracking import TEN_COLUMNS, format_video_duration, format_video_ts
from ..services.memory_video_analysis import (
    MAX_MEMORY_VIDEO_BYTES,
    MemoryVideoError,
    analyze_video_bytes,
    clear_cancel_token,
    clear_progress,
    clear_stream_queue,
    drain_stream_events,
    ensure_memory_available,
    get_progress,
    init_stream_queue,
    publish_stream_event,
    register_cancel_token,
    trigger_cancel,
    update_progress,
    validate_filename_extension,
)

router = APIRouter(
    prefix="/api/video-analysis",
    tags=["video-analysis"],
    dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))],
)

_REPORT_SEQ_LOCK = threading.Lock()
_ISSUED_REPORT_IDS: set[str] = set()   # running analyses that have not saved anything yet
_MULTIPART_OVERHEAD_BYTES = 4 * 1024 * 1024
# Held in RAM only (no hash is written anywhere): (session, video hash, zones) -> report ID.
_REPLAY_CACHE: dict[tuple[str, str, str], str] = {}


def _replay_key(session_id: str | None, buf: bytearray, zones: list | None):
    if not session_id:
        return None
    zones_text = json.dumps(zones or [], sort_keys=True)
    return session_id, hashlib.sha256(buf).hexdigest(), hashlib.sha256(zones_text.encode()).hexdigest()


def _saved_replay(key) -> dict | None:
    report_id = _REPLAY_CACHE.get(key) if key else None
    if not report_id:
        return None
    with session_scope() as db:
        rec = db.get(AnalysisSessionRecord, report_id)
        return dict(rec.summary) if rec is not None and rec.summary else None


def _allocate_va_report_id() -> str:
    day = aware_utc_now().astimezone(IST).strftime("%Y%m%d")
    prefix = f"RPT VA-{day}-"
    with _REPORT_SEQ_LOCK, session_scope() as db:
        existing = list(db.scalars(
            select(AnalysisSessionRecord.id).where(AnalysisSessionRecord.id.like(f"{prefix}%"))
        ))
        nums = []
        for rid in [*existing, *(r for r in _ISSUED_REPORT_IDS if r.startswith(prefix))]:
            try:
                nums.append(int(rid.rsplit("-", 1)[1]))
            except (IndexError, ValueError):
                pass
        nxt = (max(nums) if nums else 0) + 1
        report_id = f"{prefix}{nxt:03d}"
        _ISSUED_REPORT_IDS.add(report_id)
        return report_id


async def _parse_multipart_in_memory(
    request: Request,
    *,
    buf: bytearray,
    cancel_ev: threading.Event | None,
) -> tuple[str, str, str]:
    """Stream multipart/form-data strictly in RAM with zero disk spooling."""
    ct = request.headers.get("content-type", "")
    media_type, params = parse_options_header(ct.encode("latin-1"))
    if media_type != b"multipart/form-data" or b"boundary" not in params:
        raise MemoryVideoError("Expected multipart/form-data upload.", status_code=400)
    boundary = params[b"boundary"]

    content_len_raw = request.headers.get("content-length")
    if content_len_raw:
        try:
            content_len = int(content_len_raw)
        except ValueError:
            content_len = 0
        if content_len > MAX_MEMORY_VIDEO_BYTES + _MULTIPART_OVERHEAD_BYTES:
            raise MemoryVideoError(
                f"Video exceeds memory-only limit ({MAX_MEMORY_VIDEO_BYTES // (1024 * 1024)} MB).",
                status_code=413,
            )
        ensure_memory_available(content_len)

    fields: dict[str, bytearray] = {}
    current_name = ""
    current_filename: str | None = None
    file_filename = ""
    saw_file = False
    header_name = bytearray()
    header_val = bytearray()

    def on_part_begin() -> None:
        nonlocal current_name, current_filename
        current_name = ""
        current_filename = None
        header_name.clear()
        header_val.clear()

    def on_header_field(data: bytes, start: int, end: int) -> None:
        header_name.extend(data[start:end])

    def on_header_value(data: bytes, start: int, end: int) -> None:
        header_val.extend(data[start:end])

    def on_header_end() -> None:
        nonlocal current_name, current_filename, file_filename, saw_file
        h_name = bytes(header_name).decode("latin-1").strip().lower()
        h_val = bytes(header_val)
        header_name.clear()
        header_val.clear()
        if h_name == "content-disposition":
            _, disp_params = parse_options_header(h_val)
            if b"name" in disp_params:
                current_name = disp_params[b"name"].decode("utf-8", errors="replace")
            if b"filename" in disp_params:
                current_filename = disp_params[b"filename"].decode("utf-8", errors="replace")
                if current_name == "file":
                    saw_file = True
                    file_filename = current_filename
                    validate_filename_extension(current_filename)

    def on_part_data(data: bytes, start: int, end: int) -> None:
        chunk_len = end - start
        if current_name == "file" or current_filename is not None:
            if len(buf) + chunk_len > MAX_MEMORY_VIDEO_BYTES:
                raise MemoryVideoError(
                    f"Video exceeds memory-only limit ({MAX_MEMORY_VIDEO_BYTES // (1024 * 1024)} MB).",
                    status_code=413,
                )
            buf.extend(data[start:end])
        elif current_name:
            fbuf = fields.setdefault(current_name, bytearray())
            max_field_bytes = 512 * 1024 if current_name == "zones_json" else 64 * 1024
            if len(fbuf) + chunk_len <= max_field_bytes:
                fbuf.extend(data[start:end])

    parser = MultipartParser(
        boundary,
        callbacks={
            "on_part_begin": on_part_begin,
            "on_header_field": on_header_field,
            "on_header_value": on_header_value,
            "on_header_end": on_header_end,
            "on_part_data": on_part_data,
        },
    )

    try:
        async for chunk in request.stream():
            if cancel_ev and cancel_ev.is_set():
                raise MemoryVideoError("Video analysis cancelled by user.", status_code=499)
            if chunk:
                parser.write(chunk)
        parser.finalize()
    finally:
        header_name.clear()
        header_val.clear()

    if not saw_file:
        raise MemoryVideoError("Missing video file field 'file'.", status_code=400)

    camera_id = bytes(fields.get("camera_id", b"")).decode("utf-8", errors="replace").strip() or "MANUAL_UPLOAD"
    req_id = bytes(fields.get("client_request_id", b"")).decode("utf-8", errors="replace").strip()
    session_id = bytes(fields.get("video_session_id", b"")).decode("utf-8", errors="replace").strip() or None
    zones_raw_str = bytes(fields.get("zones_json", b"")).decode("utf-8", errors="replace").strip()
    manual_zones = None
    if zones_raw_str:
        try:
            parsed_z = json.loads(zones_raw_str)
            if not isinstance(parsed_z, list):
                raise MemoryVideoError("zones_json must be a JSON array.", status_code=422)
            manual_zones = parsed_z
        except MemoryVideoError:
            raise
        except Exception as exc:
            raise MemoryVideoError(f"Invalid zones_json: {exc}", status_code=422) from exc
    return file_filename, camera_id, req_id, manual_zones, session_id


@router.post("/analyze")
async def analyze_memory_video(
    request: Request,
    client_request_id: str = Query(""),
):
    req_id = (client_request_id or request.headers.get("x-request-id") or "").strip()
    cancel_ev = register_cancel_token(req_id) if req_id else None
    buf = bytearray()
    disconnected = False
    report_id = ""
    upload_t0 = time.monotonic()

    try:
        if req_id:
            init_stream_queue(req_id)
            update_progress(req_id, stage="uploading", upload_pct=0, decode_pct=0, inference_pct=0)

        orig_filename, camera_id, form_req_id, manual_zones, video_session_id = await _parse_multipart_in_memory(
            request, buf=buf, cancel_ev=cancel_ev
        )
        if not req_id and form_req_id:
            req_id = form_req_id
            cancel_ev = register_cancel_token(req_id)
            init_stream_queue(req_id)

        upload_duration_s = round(time.monotonic() - upload_t0, 3)
        ensure_memory_available(len(buf))

        if req_id:
            update_progress(req_id, stage="decoding", upload_pct=100, elapsed_s=upload_duration_s)

        key = _replay_key(video_session_id, buf, manual_zones)
        saved = _saved_replay(key)
        if saved is not None:
            if req_id:
                update_progress(req_id, stage="completed", upload_pct=100, decode_pct=100,
                                inference_pct=100, report_id=saved["report_id"])
                publish_stream_event(req_id, {"type": "complete", "report_id": saved["report_id"],
                                              "status": saved["status"]})
            return {**saved, "replayed": True}

        report_id = _allocate_va_report_id()
        report = await run_in_threadpool(
            analyze_video_bytes,
            buf,
            camera_id=camera_id,
            request_id=req_id,
            cancel_event=cancel_ev,
            is_disconnected=lambda: disconnected,
            report_id=report_id,
            upload_duration_s=upload_duration_s,
            filename=orig_filename,
            manual_zones=manual_zones,
            session_id=video_session_id,
            id_allocator=allocate_id,
            on_records=save_report,
        )

        save_report(report)
        if key and report["status"] == "COMPLETED":
            _REPLAY_CACHE[key] = report["report_id"]
        if req_id:
            pct_done = report["ai_details"]["percent_processed"]
            update_progress(
                req_id,
                stage="partial" if report["status"] == "PARTIAL" else "completed",
                upload_pct=100,
                decode_pct=pct_done,
                inference_pct=pct_done,
                report_id=report_id,
            )
            publish_stream_event(req_id, {"type": "complete", "report_id": report_id, "status": report["status"]})
        return report
    except MemoryVideoError as exc:
        if req_id:
            update_progress(req_id, stage="error", error=str(exc))
            publish_stream_event(req_id, {"type": "error", "detail": str(exc), "status_code": exc.status_code})
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        if report_id:
            close_unfinished(report_id)   # no effect once the final report is saved
        buf.clear()
        if req_id:
            clear_cancel_token(req_id)


@router.get("/stream/{request_id}")
async def stream_memory_video_events(request: Request, request_id: str):
    """Server-Sent Events stream for real-time frame detections, progress, and completion.

    Decoupled from the analysis job lifecycle: an SSE disconnect does NOT cancel the job
    or discard its stream queue, allowing clients to reconnect and receive keepalives.
    """
    async def event_gen():
        cursor = 0
        last_keepalive = time.monotonic()
        while True:
            if await request.is_disconnected():
                break
            events, cursor = drain_stream_events(request_id, cursor)
            for ev in events:
                yield f"data: {json.dumps(ev)}\n\n"
                last_keepalive = time.monotonic()
                if ev.get("type") in ("complete", "error"):
                    return
            prog = get_progress(request_id)
            if prog and prog.get("stage") in ("completed", "partial", "cancelled", "error") and not events:
                yield f"data: {json.dumps({'type': prog['stage'], **prog})}\n\n"
                return
            if time.monotonic() - last_keepalive >= 5.0:
                yield ": keepalive\n\n"
                last_keepalive = time.monotonic()
            await asyncio.sleep(0.05)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/progress/{request_id}")
def get_memory_video_progress(request_id: str):
    prog = get_progress(request_id)
    if prog is None:
        return {"request_id": request_id, "stage": "idle"}
    return {"request_id": request_id, **prog}


@router.post("/cancel/{request_id}")
def cancel_memory_video(request_id: str):
    cancelled = trigger_cancel(request_id)
    update_progress(request_id, stage="cancelled")
    return {"request_id": request_id, "cancelled": cancelled}


@router.get("/reports")
def list_video_reports(
    q: str | None = None,
    status: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from must not be after date_to")
    with session_scope() as db:
        rows = list(db.scalars(
            select(AnalysisSessionRecord)
            .where(AnalysisSessionRecord.kind == "memory_video")
            .order_by(AnalysisSessionRecord.created_at.desc())
        ))
    items = []
    for r in rows:
        rep = r.summary or {}
        if status and r.status != status.upper():
            continue
        if q and q.strip().lower() not in f"{r.id} {r.camera_id}".lower():
            continue
        if date_from or date_to:
            dt = to_ist(r.created_at)
            if dt is None:
                continue
            d = dt.date()
            if date_from and d < date_from:
                continue
            if date_to and d > date_to:
                continue
        items.append({
            "report_id": r.id,
            "generated_at": rep.get("generated_at") or ist_iso(r.created_at),
            "camera_id": r.camera_id,
            "status": r.status,
            "duration_s": (rep.get("video_metadata") or {}).get("duration_s"),
            "total_detections": (rep.get("detection_summary") or {}).get("total_detections", 0),
            "report_available": bool(rep.get("tracking_rows")),
        })
    total = len(items)
    pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    return {"total": total, "page": page, "page_size": page_size, "pages": pages, "items": items[start:start + page_size]}


def _is_current_video_report_format(summary: dict | None) -> bool:
    if not isinstance(summary, dict):
        return False
    return (
        summary.get("tracking_columns") == TEN_COLUMNS
        and isinstance(summary.get("id_creation_by_zone"), dict)
    )


def purge_video_analysis_reports(*, only_obsolete: bool = True) -> dict[str, object]:
    """Permanently delete Video Analysis reports (`kind == 'memory_video'`).

    When `only_obsolete=True` (default), deletes only pre-10-column / legacy Video Analysis
    reports and retains current-format 10-column reports. Leaves all other module tables,
    Batch/Basket records, Global LIVE, audit logs, and other AnalysisSessionRecord kinds
    completely untouched. Idempotent and transaction-safe.
    """
    with session_scope() as db:
        rows = list(db.scalars(
            select(AnalysisSessionRecord).where(AnalysisSessionRecord.kind == "memory_video")
        ))
        before_count = len(rows)
        purged_ids: list[str] = []
        retained_ids: list[str] = []
        for r in rows:
            if only_obsolete and _is_current_video_report_format(r.summary):
                retained_ids.append(r.id)
                continue
            purged_ids.append(r.id)
            db.delete(r)
        return {
            "before_count": before_count,
            "after_count": before_count - len(purged_ids),
            "purged_count": len(purged_ids),
            "purged_ids": purged_ids,
            "retained_ids": retained_ids,
        }


@router.delete("/reports")
def delete_all_video_reports(include_current: bool = False):
    return purge_video_analysis_reports(only_obsolete=not include_current)


def _load_report(report_id: str) -> dict:
    with session_scope() as db:
        rec = db.scalar(
            select(AnalysisSessionRecord).where(
                AnalysisSessionRecord.id == report_id,
                AnalysisSessionRecord.kind == "memory_video",
            )
        )
        if rec is None or not rec.summary:
            raise HTTPException(status_code=404, detail="Video analysis report not found")
        if not rec.summary.get("tracking_rows"):
            raise HTTPException(
                status_code=404,
                detail="No report available: this analysis confirmed no Tank 1 Batch/Basket entry.",
            )
        return dict(rec.summary)


def _visit_status_match(row: dict, visit_status: str | None) -> bool:
    if not visit_status or visit_status == "all":
        return True
    is_open = row.get("Exit Time") == "In Progress"
    if visit_status == "open":
        return is_open
    if visit_status == "closed":
        return not is_open
    return True


def _filter_tracking_rows(
    rows: list[dict],
    *,
    batch_id: str | None = None,
    basket_id: str | None = None,
    zone: str | None = None,
    process_status: str | None = None,
    tracking_status: str | None = None,
    visit_status: str | None = None,
    sort: str = "Entry Time",
    direction: str = "desc",
) -> list[dict]:
    out = []
    b_q = (batch_id or "").strip().lower()
    k_q = (basket_id or "").strip().lower()
    z_q = (zone or "").strip().lower()
    p_q = (process_status or "").strip().lower()
    t_q = (tracking_status or "").strip().lower()
    for row in rows:
        if b_q and b_q not in str(row.get("Batch ID") or "").lower():
            continue
        if k_q and k_q not in str(row.get("Basket ID") or "").lower():
            continue
        if z_q and z_q != "all" and z_q not in str(row.get("Current Zone") or "").lower():
            continue
        if p_q and p_q != "all" and p_q != str(row.get("Process Status") or "").lower():
            continue
        if t_q and t_q != "all" and t_q != str(row.get("Tracking Status") or "").lower():
            continue
        if not _visit_status_match(row, visit_status):
            continue
        out.append(row)
    sort_col = sort if sort in TEN_COLUMNS else "Entry Time"
    rev = (direction or "desc").lower() == "desc"
    out.sort(key=lambda r: str(r.get(sort_col) or ""), reverse=rev)
    return out


def _chronological_history_rows(rep: dict) -> list[list[str]]:
    rows: list[list[str]] = []
    for bs in rep.get("baskets") or []:
        for v in bs.get("visits") or []:
            is_open = v.get("exit_timestamp_s") is None
            dlim = v.get("duration_limit_s")
            rows.append([
                str(v.get("batch_id") or bs.get("batch_id") or ""),
                str(v.get("basket_id") or bs.get("basket_id") or ""),
                f"{v.get('tank_name', '')} ({v.get('zone_id', '')})",
                format_video_ts(v.get("entry_timestamp_s")),
                "In Progress" if is_open else format_video_ts(v.get("exit_timestamp_s")),
                format_video_duration(v.get("duration_s") or 0),
                format_video_duration(dlim) if dlim is not None else "Not Set",
                str(v.get("status") or ""),
            ])
    return rows


@router.get("/reports/{report_id}/records")
def get_video_report_records(
    report_id: str,
    batch_id: str | None = None,
    basket_id: str | None = None,
    zone: str | None = None,
    process_status: str | None = None,
    tracking_status: str | None = None,
    visit_status: str | None = None,
    sort: str = "Entry Time",
    direction: str = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
):
    rep = _load_report(report_id)
    filtered = _filter_tracking_rows(
        list(rep.get("tracking_rows") or []),
        batch_id=batch_id,
        basket_id=basket_id,
        zone=zone,
        process_status=process_status,
        tracking_status=tracking_status,
        visit_status=visit_status,
        sort=sort,
        direction=direction,
    )
    total = len(filtered)
    pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    return {
        "report_id": report_id,
        "columns": rep.get("tracking_columns") or TEN_COLUMNS,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "rows": filtered[start:start + page_size],
    }


@router.get("/reports/{report_id}.csv")
def export_video_report_csv(report_id: str):
    rep = _load_report(report_id)
    buf = StringIO(newline="")
    w = csv.writer(buf)
    cols = rep.get("tracking_columns") or TEN_COLUMNS
    w.writerow(cols)
    for row in rep.get("tracking_rows") or []:
        w.writerow([row.get(c, "") for c in cols])
    history = _chronological_history_rows(rep)
    if history:
        w.writerow([])
        w.writerow(["Batch ID", "Basket ID", "Zone", "Entry Time", "Exit Time", "Duration", "Duration Limit", "Status"])
        for hr in history:
            w.writerow(hr)
    w.writerow([])
    w.writerow([
        "Report ID", "Generated At", "Camera", "Title", "Duration", "Original FPS",
        "Processed Frames", "Effective Inference FPS", "Sampling Interval (frames)",
        "Device", "Upload Duration", "Processing Duration",
        "Total Detections", "Loaded", "Empty", "Rejected",
    ])
    det = rep.get("detection_summary") or {}
    meta = rep.get("video_metadata") or {}
    ai = rep.get("ai_details") or {}
    w.writerow([
        rep["report_id"], format_datetime(rep["generated_at"]), rep.get("camera_id", ""),
        "Report", format_video_duration(meta.get("duration_s") or 0), meta.get("fps", ""),
        ai.get("frames_analyzed", 0), ai.get("effective_inference_fps", ""),
        ai.get("sampling_interval_frames", ""), ai.get("device", ""),
        format_video_duration(ai.get("upload_duration_s") or 0),
        format_video_duration(ai.get("processing_duration_s") or 0),
        det.get("total_detections", 0), det.get("loaded_basket_count", 0),
        det.get("empty_basket_count", 0), det.get("rejected_count", 0),
    ])
    return Response(
        buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="RCPL_Video_Report_{report_id}.csv"'},
    )


@router.get("/reports/{report_id}.xlsx")
def export_video_report_xlsx(report_id: str):
    from openpyxl import Workbook
    rep = _load_report(report_id)
    wb = Workbook()
    tr_ws = wb.active
    tr_ws.title = "Batch Basket Tracking"
    cols = rep.get("tracking_columns") or TEN_COLUMNS
    tr_ws.append(cols)
    for row in rep.get("tracking_rows") or []:
        tr_ws.append([row.get(c, "") for c in cols])

    history = _chronological_history_rows(rep)
    if history:
        mh_ws = wb.create_sheet("Movement History")
        mh_ws.append(["Batch ID", "Basket ID", "Zone", "Entry Time", "Exit Time", "Duration", "Duration Limit", "Status"])
        for hr in history:
            mh_ws.append(hr)

    ws = wb.create_sheet("Report Summary")
    det = rep.get("detection_summary") or {}
    meta = rep.get("video_metadata") or {}
    ai = rep.get("ai_details") or {}
    ws.append([
        "Report ID", "Generated At", "Camera", "Title", "Duration", "Original FPS",
        "Resolution", "Processed Frames", "Effective Inference FPS", "Sampling Interval (frames)",
        "Device", "Upload Duration", "Processing Duration",
        "Total Detections", "Loaded", "Empty",
    ])
    ws.append([
        rep["report_id"], format_datetime(rep["generated_at"]), rep.get("camera_id", ""),
        "Report", format_video_duration(meta.get("duration_s") or 0), meta.get("fps", ""),
        f"{meta.get('width', 0)}x{meta.get('height', 0)}",
        ai.get("frames_analyzed", 0), ai.get("effective_inference_fps", ""),
        ai.get("sampling_interval_frames", ""), ai.get("device", ""),
        format_video_duration(ai.get("upload_duration_s") or 0),
        format_video_duration(ai.get("processing_duration_s") or 0),
        det.get("total_detections", 0), det.get("loaded_basket_count", 0), det.get("empty_basket_count", 0),
    ])
    if rep.get("batches"):
        b_ws = wb.create_sheet("Batches")
        b_ws.append(["Batch ID", "Created Time", "First Zone", "Basket IDs", "Occupancy"])
        for b in rep["batches"]:
            b_ws.append([b.get("batch_id"), format_video_ts(b.get("created_at_s")), b.get("first_zone_id"), ", ".join(b.get("basket_ids") or []), f"{len(b.get('basket_ids') or [])}/2"])
    out = BytesIO()
    wb.save(out)
    return Response(
        out.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="RCPL_Video_Report_{report_id}.xlsx"'},
    )


@router.get("/reports/{report_id}.pdf")
def export_video_report_pdf(report_id: str):
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    rep = _load_report(report_id)
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=16 * mm)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle("VATitle", parent=styles["Heading1"], fontSize=14, textColor=colors.HexColor("#0F172A")))
    styles.add(ParagraphStyle("VASec", parent=styles["Heading2"], fontSize=10, textColor=colors.HexColor("#1E3A8A"), spaceBefore=8, spaceAfter=4))
    story = build_rcpl_letterhead_flowables(styles)
    story.append(Paragraph("Report", styles["VASec"]))
    story.append(Paragraph(f"Report ID: {escape(rep['report_id'])}", styles["VATitle"]))
    story.append(Spacer(1, 3 * mm))

    det = rep.get("detection_summary") or {}
    meta = rep.get("video_metadata") or {}
    ai = rep.get("ai_details") or {}
    info = [
        ["Title", "Report"],
        ["Generated At", format_datetime(rep["generated_at"])],
        ["Camera / Source", rep.get("camera_id", "")],
        ["Video Metadata", f"{meta.get('width', 0)}x{meta.get('height', 0)}, {meta.get('fps', 0)} FPS, {format_video_duration(meta.get('duration_s') or 0)} ({meta.get('codec', '')})"],
        ["Total / Loaded / Empty", f"{det.get('total_detections', 0)} / {det.get('loaded_basket_count', 0)} / {det.get('empty_basket_count', 0)}"],
        ["Processed / Skipped Frames", f"{ai.get('frames_analyzed', 0)} / {ai.get('frames_skipped', 0)} (step={ai.get('sampling_interval_frames', 1)})"],
        ["AI Device / Inference FPS", f"{ai.get('device', 'cpu')} · {ai.get('effective_inference_fps', 0)} FPS ({ai.get('real_time_factor', 0)}x real-time)"],
        ["Upload / Processing Time", f"{format_video_duration(ai.get('upload_duration_s') or 0)} / {format_video_duration(ai.get('processing_duration_s') or 0)}"],
        ["Review Flags", ", ".join(rep.get("review_flags") or []) or "None"],
        ["Batch Occupancy", ", ".join(f"{b.get('batch_id')}: {len(b.get('basket_ids') or [])}/2" for b in rep.get("batches") or []) or "None"],
    ]
    tbl = Table(info, colWidths=[50 * mm, 130 * mm])
    tbl.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
    ]))
    story.append(tbl)
    if rep.get("tracking_rows"):
        story.append(Paragraph("BATCH & BASKET TRACKING TABLE", styles["VASec"]))
        cols = rep.get("tracking_columns") or TEN_COLUMNS
        t_rows = [cols]
        for r in rep["tracking_rows"]:
            t_rows.append([str(r.get(c, "")) for c in cols])
        ttbl = Table(t_rows, repeatRows=1)
        ttbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 6.5),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ]))
        story.append(ttbl)
    history = _chronological_history_rows(rep)
    if history:
        story.append(Paragraph("CHRONOLOGICAL MOVEMENT HISTORY", styles["VASec"]))
        h_rows = [["Batch ID", "Basket ID", "Zone", "Entry Time", "Exit Time", "Duration", "Limit", "Status"]]
        h_rows.extend(history)
        htbl = Table(h_rows, repeatRows=1)
        htbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 6.5),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ]))
        story.append(htbl)
    story.append(Paragraph("EXECUTIVE SUMMARY", styles["VASec"]))
    story.append(Paragraph(escape((rep.get("executive_summary") or {}).get("summary_text", "")), styles["Normal"]))
    story.append(Paragraph("CONCLUSION", styles["VASec"]))
    story.append(Paragraph(escape((rep.get("conclusion") or {}).get("findings", "")), styles["Normal"]))

    doc.build(story, onFirstPage=draw_rcpl_footer, onLaterPages=draw_rcpl_footer)
    return Response(
        buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="RCPL_Video_Report_{report_id}.pdf"'},
    )


@router.get("/reports/{report_id}")
def get_video_report(report_id: str):
    return _load_report(report_id)
