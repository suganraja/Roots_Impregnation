"""Start/stop/pause analysis sessions and stream annotated frames (MJPEG)."""
from __future__ import annotations
import time
import csv
import io
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..core.config import get_settings
from ..database.models import AnalysisSessionRecord, Batch, Camera, VideoJob
from ..database.session import session_scope
from ..batch_manager.queries import serialize
from ..reports.rows import flatten
from ..detection.pipeline import AnalysisSession, SessionRegistry
from ..events.engine import Rules
from ..websocket.hub import hub
from ..zones.store import load_zone_set
from .uploads import resolve_path   # NEW: video file-oda unmaiyaana path-ku (vera PC path problem fix)
from ..services.camera_stream import resolve_camera_stream

from .auth import get_current_user, require_roles

router = APIRouter(
    prefix="/api/sessions",
    tags=["sessions"],
    dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))],
)
registry = SessionRegistry()


# ---------- START REQUEST BODY ----------
# Analysis start panna frontend anuppura settings
class StartBody(BaseModel):
    kind: str                         # "video" | "live"
    camera_id: str = "CAM-01"
    upload_id: str | None = None
    conf: float | None = None
    iou: float | None = None
    process_fps: float | None = None
    enter_fraction: float | None = None
    exit_fraction: float | None = None
    enter_confirm_s: float | None = None
    exit_confirm_s: float | None = None
    recorded_at: str | None = None    # ISO time of the first frame of an uploaded video


# ---------- BUILD RULES ----------
# UI settings + .env default settings combine panni zone rules object create pannum
def build_rules(b: StartBody) -> Rules:
    s = get_settings()
    return Rules(enter_fraction=b.enter_fraction or s.enter_fraction, exit_fraction=b.exit_fraction if b.exit_fraction is not None else s.exit_fraction,
                 enter_confirm_s=b.enter_confirm_s if b.enter_confirm_s is not None else s.enter_confirm_s,
                 exit_confirm_s=b.exit_confirm_s if b.exit_confirm_s is not None else s.exit_confirm_s,
                 max_hidden_s=s.max_hidden_s, reassoc_max_gap_s=s.reassoc_max_gap_s,
                 reassoc_max_dist_px=s.reassoc_max_dist_px, min_track_frames=s.min_track_frames,
                 camera_gap_review_s=s.camera_gap_review_s, tank_hidden_max_s=s.tank_hidden_max_s,
                 tank_capacity=s.tank_capacity, stack_order=s.stack_order, baskets_per_batch=s.baskets_per_batch)


# ---------- DEFAULT SETTINGS ----------
# "Detection & zone-rule settings" panel-ku default values
@router.get("/defaults")
def defaults():
    s = get_settings()
    return dict(conf=s.conf_threshold, iou=s.iou_threshold, process_fps=s.process_fps, enter_fraction=s.enter_fraction,
                exit_fraction=s.exit_fraction, enter_confirm_s=s.enter_confirm_s, exit_confirm_s=s.exit_confirm_s)


# ---------- START ANALYSIS ----------
# Video (upload) alladhu live (CCTV) analysis start pannum
@router.post("", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def start(body: StartBody):
    s = get_settings()
    if not load_zone_set(body.camera_id).zones:
        raise HTTPException(400, "No zones configured for this camera. Open Zone Setup and draw the zones first.")
    # ONE analysis per camera at a time. Two runs at once share the ID counter, so the numbers interleave
    # (0007, 0009, 0011 in one run and 0008, 0010 in the other) and the same basket is recorded twice.
    if body.kind == "video":
        if registry.active_live(body.camera_id):
            raise HTTPException(409, "Live analysis is running for this camera. Stop it before analysing a video.")
        for old in registry.active_for_camera(body.camera_id):      # an older video run still going -> stop it first
            if not old.stop_and_wait():
                raise HTTPException(
                    409,
                    "The previous analysis is still stopping. Retry after its camera worker has exited.",
                )
    if body.kind == "video":
        if not body.upload_id:
            raise HTTPException(400, "upload_id required")
        with session_scope() as db:
            j = db.get(VideoJob, body.upload_id)
            if not j or j.status != "READY":
                raise HTTPException(404, "Video not ready")
            source = resolve_path(j)            # UPDATED: DB path-ku badhila current PC-la unmaiyaana path
            if not source:                      # file illana clear message kudukkum (Cannot open video file varaathu)
                raise HTTPException(404, "Video file is missing on this PC. Please upload it again.")
            label = j.filename
        base = datetime.fromisoformat(body.recorded_at) if body.recorded_at else None
    elif body.kind == "live":
        if registry.active_for_camera(body.camera_id):
            raise HTTPException(409, "An analysis is already running for this camera")
        with session_scope() as db:
            c = db.get(Camera, body.camera_id)
            if not c:
                raise HTTPException(404, "Camera not found")
            source = resolve_camera_stream(c)
        label, base = body.camera_id, None
    else:
        raise HTTPException(400, "kind must be 'video' or 'live'")
    sess = AnalysisSession(body.kind, source, body.camera_id, build_rules(body), body.conf or s.conf_threshold,
                           body.iou or s.iou_threshold, body.process_fps or s.process_fps, base,
                           label, hub.publish, upload_id=body.upload_id)
    if not registry.add_if_camera_available(sess):
        raise HTTPException(409, "An analysis is already running for this camera")
    try:
        sess.start()
    except Exception:
        registry.remove(sess.id)
        raise
    return sess.info()


# ---------- PERSISTENT SESSION HISTORY ----------
def _record_dict(record):
    return dict(
        id=record.id,
        kind=record.kind,
        camera_id=record.camera_id,
        state=record.status,
        error=record.error,
        progress=round(record.progress or 0.0, 4),
        frames_analysed=record.frames_analysed or 0,
        total_frames=record.total_frames or 0,
        video_pos_s=round(record.video_pos_s or 0.0, 2),
        source=record.source_label,
        output=None,
        frame_size=[0, 0],
        started_at=record.started_at.isoformat() if record.started_at else None,
        ended_at=record.ended_at.isoformat() if record.ended_at else None,
        detections=[],
        batches=None,
        rows=None,
        summary=record.summary,
        upload_id=record.upload_id,
    )


def _stored_session(sid):
    with session_scope() as db:
        record = db.get(AnalysisSessionRecord, sid)
        if record is None:
            return None

        result = _record_dict(record)
        stored_batches = list(db.scalars(
            select(Batch)
            .options(selectinload(Batch.visits), selectinload(Batch.events))
            .where(Batch.session_id == sid)
            .order_by(Batch.id.asc())
        ).unique())

        basket_records = [serialize(item) for item in stored_batches]
        result["batches"] = basket_records
        result["rows"] = flatten(basket_records)
        return result


# ---------- LIST SESSIONS ----------
@router.get("")
def list_sessions():
    with session_scope() as db:
        records = list(db.scalars(
            select(AnalysisSessionRecord)
            .where(AnalysisSessionRecord.kind != "video_seq")
            .order_by(AnalysisSessionRecord.created_at.desc())
        ))
        history = [_record_dict(item) for item in records]

    # In-memory state is fresher for sessions that are still running.
    active = {
        item.id: dict(item.info(), detections=None, batches=None, rows=None)
        for item in registry.all_sessions()
    }

    merged = []
    seen = set()
    for item in history:
        sid = item["id"]
        merged.append(active.get(sid, item))
        seen.add(sid)

    for sid, item in active.items():
        if sid not in seen:
            merged.insert(0, item)

    return merged


# ---------- SESSION LOOKUP HELPER ----------
def _get(sid):
    # Controls and streaming must only operate on a live in-memory session.
    s = registry.get(sid)
    if not s:
        raise HTTPException(404, "Unknown active session")
    return s


# ---------- SESSION INFO / CONTROLS ----------
@router.get("/{sid}")
def get_session(sid: str):
    live = registry.get(sid)
    if live:
        return live.info()

    stored = _stored_session(sid)
    if stored is None:
        raise HTTPException(404, "Unknown session")
    return stored




# ---------- SESSION-SPECIFIC REPORT EXPORTS ----------
# Exports use only the selected stored video session.
# No database writes are performed.

def _session_report_data(sid: str):
    data = _stored_session(sid)

    if data is None:
        raise HTTPException(404, "Unknown session")

    if data.get("kind") != "video":
        raise HTTPException(400, "Report exports are available only for video sessions")

    if data.get("state") not in ("COMPLETED", "STOPPED", "FAILED"):
        raise HTTPException(409, "Session report is available after analysis has finished")

    return data


def _report_filename(sid: str, extension: str) -> str:
    safe_id = "".join(ch for ch in str(sid) if ch.isalnum() or ch in "-_")
    return f"RCPL_Session_Report_{safe_id}.{extension}"


def _report_rows(data):
    from ..reports.rows import COLUMNS, hms

    rows = data.get("rows") or []
    output = []

    for row in rows:
        output.append([
            row.get("batch_id") or "",
            row.get("basket_id") or "",
            row.get("zone_name") or "",
            row.get("last_processed_tank") or "",
            row.get("reached_final_tank") or "",
            row.get("entry_at") or "",
            row.get("exit_at") or "",
            hms(row.get("actual_s")),
            hms(row.get("total_s")),
            row.get("tracking") or "",
            row.get("status") or "",
        ])

    return [label for _, label in COLUMNS], output


def _csv_safe(value):
    if value is None:
        return ""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


@router.get("/{sid}/report.csv")
def export_session_csv(sid: str):
    data = _session_report_data(sid)
    headers, rows = _report_rows(data)

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(headers)

    for row in rows:
        writer.writerow([_csv_safe(value) for value in row])

    return Response(
        buffer.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{_report_filename(sid, "csv")}"'
        },
    )


@router.get("/{sid}/report.xlsx")
def export_session_excel(sid: str):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter
    from ..reports.rows import batch_summary, hms

    data = _session_report_data(sid)
    baskets = data.get("batches") or []
    headers, rows = _report_rows(data)

    workbook = Workbook()
    report = workbook.active
    report.title = "Report"
    report.append(headers)

    for row in rows:
        report.append(row)

    summary_sheet = workbook.create_sheet("Batch Summary")
    summary_sheet.append([
        "Batch ID", "Baskets", "No. of baskets", "Start", "End",
        "Total Duration", "Status", "Baskets entered process zone", "Last processed tanks"
    ])

    for item in batch_summary(baskets):
        summary_sheet.append([
            item.get("batch_id", ""),
            item.get("baskets", ""),
            item.get("basket_count", 0),
            item.get("start_at") or "",
            item.get("end_at") or "",
            hms(item.get("total_s")),
            item.get("status", ""),
            item.get("reached_final_tank_count", 0),
            item.get("last_processed_tanks", ""),
        ])

    events_sheet = workbook.create_sheet("Event History")
    events_sheet.append(["Batch ID", "Basket ID", "Time", "Event", "Zone", "Detail"])

    for basket in baskets:
        for event in basket.get("events") or []:
            events_sheet.append([
                basket.get("batch_id") or "",
                basket.get("basket_id") or "",
                event.get("at") or "",
                event.get("type") or "",
                event.get("zone_id") or "",
                event.get("detail") or "",
            ])

    header_fill = PatternFill("solid", fgColor="171717")
    header_font = Font(bold=True, color="FFFFFF")
    accent_fill = PatternFill("solid", fgColor="E85D04")
    thin_gray = Side(style="thin", color="E5E7EB")

    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.sheet_view.showGridLines = False
        sheet.row_dimensions[1].height = 30

        for cell in sheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        for row_index in range(2, sheet.max_row + 1):
            for cell in sheet[row_index]:
                cell.border = Border(bottom=thin_gray)
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                if row_index % 2 == 0:
                    cell.fill = PatternFill("solid", fgColor="FFF7F1")

        for index, column in enumerate(sheet.columns, 1):
            width = max(
                (len(str(cell.value)) if cell.value is not None else 0)
                for cell in column
            )
            sheet.column_dimensions[get_column_letter(index)].width = min(55, max(13, width + 2))

    report.sheet_properties.tabColor = "E85D04"
    summary_sheet.sheet_properties.tabColor = "F48C06"
    events_sheet.sheet_properties.tabColor = "171717"

    output = io.BytesIO()
    workbook.save(output)

    return Response(
        output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{_report_filename(sid, "xlsx")}"'
        },
    )


@router.get("/{sid}/report.pdf")
def export_session_pdf(sid: str):
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle, KeepTogether
    )
    from ..reports.rows import batch_summary, hms

    data = _session_report_data(sid)
    baskets = data.get("batches") or []
    headers, rows = _report_rows(data)

    unique = {
        item.get("basket_id"): item
        for item in baskets
        if item.get("basket_id")
    }
    total = len(unique)
    completed = sum(1 for item in unique.values() if item.get("status") == "COMPLETED")
    active = sum(
        1 for item in unique.values()
        if item.get("status") == "ACTIVE" and item.get("finished") is not True
    )

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title=f"RCPL Session Report - {sid}",
        author="RCPL Impregnation Control System",
    )

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="RCPLSubtitle",
        parent=styles["Normal"],
        textColor=colors.HexColor("#666666"),
        fontSize=8,
        leading=11,
    ))
    styles.add(ParagraphStyle(
        name="RCPLSection",
        parent=styles["Heading2"],
        textColor=colors.HexColor("#171717"),
        fontSize=11,
        leading=14,
        spaceBefore=7,
        spaceAfter=6,
    ))
    styles.add(ParagraphStyle(
        name="RCPLCell",
        parent=styles["Normal"],
        fontSize=6.5,
        leading=8,
        wordWrap="CJK",
    ))
    styles.add(ParagraphStyle(
        name="RCPLCellHeader",
        parent=styles["Normal"],
        fontSize=6.5,
        leading=8,
        textColor=colors.white,
        fontName="Helvetica-Bold",
        alignment=TA_LEFT,
    ))

    def cell(value):
        return Paragraph(escape(str(value if value is not None else "")), styles["RCPLCell"])

    def make_table(head, body, widths=None):
        content = [
            [Paragraph(escape(str(value)), styles["RCPLCellHeader"]) for value in head]
        ]
        content.extend([[cell(value) for value in row] for row in body])

        table = Table(content, colWidths=widths, repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#171717")),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D9DDE2")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
                colors.white, colors.HexColor("#FFF7F1")
            ]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        return table

    source = escape(str(data.get("source") or "Uploaded video"))
    started = escape(str(data.get("started_at") or "Unavailable"))
    ended = escape(str(data.get("ended_at") or "Unavailable"))
    state = escape(str(data.get("state") or "UNKNOWN"))

    story = [
        Paragraph("RCPL", styles["Title"]),
        Paragraph("VIDEO ANALYSIS SESSION REPORT", styles["Heading2"]),
        Paragraph(
            f"Source: {source} &nbsp;&nbsp; | &nbsp;&nbsp; "
            f"Session ID: {escape(str(sid))}",
            styles["RCPLSubtitle"],
        ),
        Paragraph(
            f"Started: {started} &nbsp;&nbsp; | &nbsp;&nbsp; Ended: {ended} "
            f"&nbsp;&nbsp; | &nbsp;&nbsp; State: {state}",
            styles["RCPLSubtitle"],
        ),
        Spacer(1, 7),
        make_table(
            ["Baskets tracked", "Completed baskets", "Active baskets", "Frames analysed",
             "Total frames", "Progress"],
            [[
                total,
                completed,
                active,
                data.get("frames_analysed", 0),
                data.get("total_frames", 0),
                f'{float(data.get("progress") or 0) * 100:.2f}%',
            ]],
        ),
        Paragraph("Basket & Tank Report", styles["RCPLSection"]),
    ]

    report_widths = [22*mm, 25*mm, 21*mm, 24*mm, 11*mm, 23*mm, 23*mm, 16*mm, 18*mm, 24*mm, 17*mm]
    story.append(make_table(headers, rows, report_widths))

    summaries = batch_summary(baskets)
    if summaries:
        story.append(Paragraph("Batch Summary", styles["RCPLSection"]))
        summary_headers = [
            "Batch ID", "No. of baskets", "Start", "End",
            "Duration", "Status", "Entered configured process zone", "Last processed tanks"
        ]
        summary_rows = [[
            item.get("batch_id", ""),
            item.get("basket_count", 0),
            item.get("start_at") or "",
            item.get("end_at") or "",
            hms(item.get("total_s")),
            item.get("status", ""),
            item.get("reached_final_tank_count", 0),
            item.get("last_processed_tanks", ""),
        ] for item in summaries]
        story.append(make_table(summary_headers, summary_rows))

    if data.get("state") == "STOPPED":
        story.append(Spacer(1, 6))
        story.append(Paragraph(
            "PARTIAL REPORT: Analysis was stopped before the video finished.",
            styles["RCPLSubtitle"],
        ))
    elif data.get("state") == "FAILED":
        story.append(Spacer(1, 6))
        story.append(Paragraph(
            "PARTIAL REPORT: Analysis failed. Values represent records available before failure.",
            styles["RCPLSubtitle"],
        ))

    doc.build(story)

    return Response(
        buffer.getvalue(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{_report_filename(sid, "pdf")}"'
        },
    )


@router.post("/{sid}/pause", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def pause(sid: str):
    s = _get(sid); s.pause(); return s.info()


@router.post("/{sid}/resume", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def resume(sid: str):
    s = _get(sid); s.resume(); return s.info()


@router.post("/{sid}/stop", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def stop(sid: str):
    s = _get(sid); s.stop(); return s.info()


# ---------- LATEST FRAME (single image) ----------
@router.get("/{sid}/frame.jpg")
def frame(sid: str):
    s = _get(sid)
    if not s.latest_jpeg:
        raise HTTPException(404, "No frame yet")
    return Response(s.latest_jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# ---------- LIVE ANNOTATED STREAM (MJPEG) ----------
@router.get("/{sid}/stream")
def stream(sid: str):
    s = _get(sid)

    def gen():
        last = None
        while True:
            jpg = s.latest_jpeg
            if jpg is not None and jpg is not last:
                last = jpg
                yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n"
            elif s.state in ("COMPLETED", "STOPPED", "FAILED") and jpg is last:
                break
            time.sleep(0.08)
    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame")


