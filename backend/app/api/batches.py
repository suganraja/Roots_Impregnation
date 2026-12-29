from __future__ import annotations
from datetime import date, datetime
import csv
import io
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import selectinload

from ..batch_manager.queries import filtered, serialize, stats
from ..core.time_utils import aware_utc_now, format_datetime, ist_iso
from ..database.models import Anomaly, Batch
from ..database.session import session_scope
from ..reports.excel import build_workbook
from ..reports.rows import COLUMNS, apply_live, batch_summary, flatten
from .sessions import registry

from .auth import get_current_user

router = APIRouter(prefix="/api", tags=["batches"], dependencies=[Depends(get_current_user)])


def _live_map() -> dict:
    """basket_id -> live snapshot of the newest analysis that knows this basket."""
    out = {}
    for s in registry.all_sessions():
        if s.state in ("RUNNING", "PAUSED", "DISCONNECTED", "COMPLETED", "STOPPED"):
            for b in s.snapshot:
                out[b["basket_id"]] = b
    return out


def _parse(d: str | None):
    try:
        return date.fromisoformat(d) if d else None
    except ValueError:
        raise HTTPException(400, f"Bad date '{d}', use YYYY-MM-DD")


@router.get("/batch-reports/{batch_id}")
def get_individual_batch_report(batch_id: str):
    """Read-only report data for one batch (supports both Batch.group_id and GlobalBasket.batch_id)."""
    from ..core.time_utils import utc_now
    from ..database.global_live_models import GlobalBasket, GlobalBasketEvent, GlobalZoneVisit
    from ..zones.store import ZONE_TEMPLATES
    from .master_dashboard import compute_visit_duration_status, get_duration_limits

    live = _live_map()
    zone_names = {t["zone_id"]: t["name"] for t in ZONE_TEMPLATES}

    with session_scope() as s:
        limits = get_duration_limits(s)
        records = (
            s.query(Batch)
            .options(selectinload(Batch.visits), selectinload(Batch.events))
            .filter(Batch.group_id == batch_id)
            .order_by(Batch.basket_no.asc(), Batch.id.asc())
            .all()
        )

        if records:
            baskets = [
                apply_live(serialize(record, detail=True), live)
                for record in records
            ]
        else:
            gb_rows = (
                s.query(GlobalBasket)
                .filter(GlobalBasket.batch_id == batch_id)
                .order_by(GlobalBasket.first_seen_at.asc(), GlobalBasket.id.asc())
                .all()
            )
            if not gb_rows:
                raise HTTPException(404, "Batch report not found")

            gb_ids = [gb.id for gb in gb_rows]
            visits_by_gb: dict[int, list[GlobalZoneVisit]] = {gid: [] for gid in gb_ids}
            for v in (
                s.query(GlobalZoneVisit)
                .filter(GlobalZoneVisit.global_basket_id.in_(gb_ids))
                .order_by(GlobalZoneVisit.entry_at.asc(), GlobalZoneVisit.id.asc())
                .all()
            ):
                visits_by_gb.setdefault(v.global_basket_id, []).append(v)

            events_by_gb: dict[int, list[GlobalBasketEvent]] = {gid: [] for gid in gb_ids}
            for ev in (
                s.query(GlobalBasketEvent)
                .filter(GlobalBasketEvent.global_basket_id.in_(gb_ids))
                .order_by(GlobalBasketEvent.occurred_at.asc(), GlobalBasketEvent.id.asc())
                .all()
            ):
                events_by_gb.setdefault(ev.global_basket_id, []).append(ev)

            now_naive = utc_now().replace(tzinfo=None)
            baskets = []
            for idx, gb in enumerate(gb_rows, start=1):
                gb_visits = visits_by_gb.get(gb.id, [])
                gb_events = events_by_gb.get(gb.id, [])
                serialized_visits = []
                for v in gb_visits:
                    calc = compute_visit_duration_status(
                        v.entry_at,
                        v.exit_at,
                        limits.get(v.zone_id),
                        now_naive=now_naive,
                    )
                    serialized_visits.append({
                        "zone_id": v.zone_id,
                        "zone_name": zone_names.get(v.zone_id, v.zone_id),
                        "visit_no": v.visit_no,
                        "entry_at": ist_iso(v.entry_at) if v.entry_at else None,
                        "exit_at": ist_iso(v.exit_at) if v.exit_at else None,
                        "actual_s": round(calc["actual_s"], 1),
                        "limit_s": calc["limit_s"],
                        "diff_s": calc["diff_s"],
                        "diff_kind": calc["diff_kind"],
                        "visit_status": calc["status"],
                        "running": calc["is_active"],
                    })

                serialized_events = [
                    {
                        "id": ev.id,
                        "at": ist_iso(ev.occurred_at) if ev.occurred_at else None,
                        "type": ev.event_type,
                        "zone_id": ev.zone_id,
                        "detail": (ev.detail or {}).get("reason") or (ev.detail or {}).get("camera_id") or "",
                    }
                    for ev in gb_events
                ]

                is_completed = gb.status == "COMPLETED" or bool(gb.completed_at)
                last_zone = gb.current_zone or (gb_visits[-1].zone_id if gb_visits else None)
                total_dur = sum(v["actual_s"] for v in serialized_visits)
                baskets.append({
                    "basket_id": gb.basket_id,
                    "basket_no": idx,
                    "batch_id": gb.batch_id,
                    "status": gb.status,
                    "finished": is_completed,
                    "total_duration_s": round(total_dur, 1),
                    "process_start_at": ist_iso(gb.first_seen_at) if gb.first_seen_at else None,
                    "process_end_at": ist_iso(gb.completed_at) if gb.completed_at else None,
                    "last_processed_tank": zone_names.get(last_zone, last_zone) if last_zone else None,
                    "last_processed_zone_name": zone_names.get(last_zone, last_zone) if last_zone else None,
                    "reached_final_tank": any(v.zone_id in {"Z4", "Z5", "Z6", "Z7"} for v in gb_visits),
                    "visits": serialized_visits,
                    "events": serialized_events,
                })

    generated_at = ist_iso(aware_utc_now())
    report_id = f"RPT-{datetime.now():%Y%m%d-%H%M%S}"

    total_baskets = len(baskets)
    completed = sum(1 for basket in baskets if basket.get("status") == "COMPLETED")
    in_progress = sum(
        1 for basket in baskets
        if basket.get("status") == "ACTIVE" and not basket.get("finished")
    )
    tank_visits = sum(len(basket.get("visits") or []) for basket in baskets)

    start_times = [b.get("process_start_at") for b in baskets if b.get("process_start_at")]
    end_times = [b.get("process_end_at") for b in baskets if b.get("process_end_at")]
    batch_start_at = min(start_times) if start_times else None
    batch_end_at = max(end_times) if end_times and completed == total_baskets else None

    statuses = [basket.get("status") or "UNKNOWN" for basket in baskets]
    all_finished = all(bool(basket.get("finished")) for basket in baskets)

    if all_finished and all(status == "COMPLETED" for status in statuses):
        production_status = "COMPLETED"
    elif in_progress or any(any(v.get("running") for v in (b.get("visits") or [])) for b in baskets):
        production_status = "IN PROGRESS"
    else:
        production_status = "INCOMPLETE"

    return {
        "report_id": report_id,
        "generated_at": generated_at,
        "report_type": "BATCH PRODUCTION REPORT",
        "batch_id": batch_id,
        "batch_start_at": batch_start_at,
        "batch_end_at": batch_end_at,
        "production_status": production_status,
        "summary": {
            "total_baskets": total_baskets,
            "completed_baskets": completed,
            "in_progress_baskets": in_progress,
            "total_tank_visits": tank_visits,
        },
        "baskets": baskets,
    }


@router.get("/batch-reports/{batch_id}/pdf")
def export_individual_batch_pdf(batch_id: str):
    from io import BytesIO
    from pathlib import Path
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
        Image as ReportImage, KeepTogether,
    )

    data = get_individual_batch_report(batch_id)
    output = BytesIO()

    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=15 * mm,
        leftMargin=15 * mm,
        topMargin=17 * mm,
        bottomMargin=17 * mm,
        title=f"RCPL Batch Production Report - {batch_id}",
        author="ROOTS CAST PRIVATE LIMITED",
    )

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="RCPLCompany",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=19,
        textColor=colors.HexColor("#222222"),
        alignment=TA_LEFT,
        spaceAfter=2,
    ))
    styles.add(ParagraphStyle(
        name="RCPLSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#555555"),
    ))
    styles.add(ParagraphStyle(
        name="RCPLReportTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=14,
        leading=18,
        textColor=colors.HexColor("#222222"),
        alignment=TA_CENTER,
        spaceBefore=8,
        spaceAfter=10,
    ))
    styles.add(ParagraphStyle(
        name="RCPLSection",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=13,
        textColor=colors.HexColor("#222222"),
        spaceBefore=9,
        spaceAfter=5,
        keepWithNext=True,
    ))
    styles.add(ParagraphStyle(
        name="RCPLCell",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=7,
        leading=9,
        textColor=colors.HexColor("#222222"),
        spaceAfter=0,
    ))
    styles.add(ParagraphStyle(
        name="RCPLSmall",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#333333"),
    ))

    def cell(value):
        if value is None:
            value = ""
        return Paragraph(escape(str(value)), styles["RCPLCell"])

    from ..reports.letterhead import build_rcpl_letterhead_flowables, draw_rcpl_footer
    story = build_rcpl_letterhead_flowables(styles)

    story.append(Paragraph(
        "BATCH PRODUCTION REPORT", styles["RCPLReportTitle"]
    ))

    info_rows = [
        ["Batch ID", data["batch_id"]],
        ["Report ID", data["report_id"]],
        ["Generated At", format_datetime(data["generated_at"])],
        ["Report Type", data["report_type"]],
        ["Production Status", data["production_status"]],
    ]
    info_data = [[cell("Report Information"), cell("Actual Value")]]
    info_data += [[cell(k), cell(v)] for k, v in info_rows]

    summary = data["summary"]
    summary_data = [
        [cell("Production Metric"), cell("Actual Value")],
        [cell("Total Baskets"), cell(summary["total_baskets"])],
        [cell("Completed Baskets"), cell(summary["completed_baskets"])],
        [cell("In-Progress Baskets"), cell(summary["in_progress_baskets"])],
        [cell("Total Tank Visits"), cell(summary["total_tank_visits"])],
    ]

    def make_table(rows, widths, header=True):
        table = Table(
            rows,
            colWidths=widths,
            repeatRows=1 if header else 0,
            splitByRow=1,
            hAlign="LEFT",
        )
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.white),
            ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#222222")),
            ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#D9DDE2")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor("#AEB4BC")),
        ]))
        return table

    story.append(make_table(info_data, [48 * mm, 132 * mm]))
    story.append(Paragraph("PRODUCTION SUMMARY", styles["RCPLSection"]))
    story.append(make_table(summary_data, [90 * mm, 90 * mm]))

    story.append(Paragraph(
        "BASKET & TANK DETAILS", styles["RCPLSection"]
    ))
    detail_headers = [
        "Basket ID", "Status", "Tank", "Visit",
        "Entry Time", "Exit Time", "Duration (sec)",
    ]
    detail_rows = [[cell(x) for x in detail_headers]]

    for basket in data["baskets"]:
        visits = basket.get("visits") or []
        if not visits:
            detail_rows.append([
                cell(basket.get("basket_id")),
                cell(basket.get("status")),
                cell("No recorded visit"),
                cell(""),
                cell(""),
                cell(""),
                cell(""),
            ])
            continue

        for visit in visits:
            tank = " - ".join(str(x) for x in (
                visit.get("zone_id") or "",
                visit.get("zone_name") or "",
            ) if x)
            duration = visit.get("actual_s")
            detail_rows.append([
                cell(basket.get("basket_id")),
                cell(basket.get("status")),
                cell(tank),
                cell(visit.get("visit_no")),
                cell(format_datetime(visit.get("entry_at")) if visit.get("entry_at") else "—"),
                cell(format_datetime(visit.get("exit_at")) if visit.get("exit_at") else "In Progress"),
                cell(duration if duration is not None else ""),
            ])

    story.append(make_table(
        detail_rows,
        [27 * mm, 22 * mm, 35 * mm, 13 * mm, 32 * mm, 32 * mm, 19 * mm],
    ))

    story.append(Paragraph("PROCESS JOURNEY", styles["RCPLSection"]))
    journey_rows = [[
        cell("Basket ID"), cell("Recorded Tank Journey"),
        cell("Last Processed Tank"), cell("Entered configured process zone"),
    ]]

    for basket in data["baskets"]:
        visits = basket.get("visits") or []
        tank_names = []
        for visit in visits:
            tank = visit.get("zone_id") or visit.get("zone_name")
            if tank and str(tank) not in tank_names:
                tank_names.append(str(tank))

        journey_rows.append([
            cell(basket.get("basket_id")),
            cell(" -> ".join(tank_names) if tank_names else "No recorded visits"),
            cell(basket.get("last_processed_tank")),
            cell("Yes" if basket.get("reached_final_tank") else "No"),
        ])

    story.append(make_table(
        journey_rows,
        [35 * mm, 75 * mm, 40 * mm, 30 * mm],
    ))

    events_exist = any(
        basket.get("events") for basket in data["baskets"]
    )
    if events_exist:
        story.append(Paragraph("EVENT HISTORY", styles["RCPLSection"]))
        event_rows = [[
            cell("Basket ID"), cell("Event"), cell("Tank"),
            cell("Occurred At"), cell("Details"),
        ]]
        for basket in data["baskets"]:
            for event in basket.get("events") or []:
                event_rows.append([
                    cell(basket.get("basket_id")),
                    cell(event.get("event_type") or event.get("event_key")),
                    cell(event.get("zone_id")),
                    cell(format_datetime(event.get("occurred_at")) if event.get("occurred_at") else "—"),
                    cell(event.get("detail")),
                ])
        story.append(make_table(
            event_rows,
            [30 * mm, 35 * mm, 25 * mm, 40 * mm, 50 * mm],
        ))

    doc.build(
        story,
        onFirstPage=draw_rcpl_footer,
        onLaterPages=draw_rcpl_footer,
    )

    safe_batch_id = "".join(
        char if char.isalnum() or char in "-_" else "_"
        for char in batch_id
    )

    return Response(
        output.getvalue(),
        media_type="application/pdf",
        headers={
            "Content-Disposition":
                f'attachment; filename="RCPL_Batch_Report_{safe_batch_id}.pdf"'
        },
    )


@router.get("/batch-reports/{batch_id}/xlsx")
def export_individual_batch_excel(batch_id: str):
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Border, Side, Alignment
    from openpyxl.utils import get_column_letter

    data = get_individual_batch_report(batch_id)
    workbook = Workbook()

    info = workbook.active
    info.title = "Report Information"
    info.append(["ROOTS CAST PRIVATE LIMITED"])
    info.append(["COIMBATORE - IMPREGNATION PROCESS MONITORING"])
    info.append(["BATCH PRODUCTION REPORT"])
    info.append([])
    info.append(["Field", "Value"])
    info.append(["Batch ID", data["batch_id"]])
    info.append(["Report ID", data["report_id"]])
    info.append(["Generated At", format_datetime(data["generated_at"])])
    info.append(["Report Type", data["report_type"]])
    info.append(["Production Status", data["production_status"]])

    summary = workbook.create_sheet("Production Summary")
    summary.append(["Metric", "Actual Value"])
    summary.append(["Total Baskets", data["summary"]["total_baskets"]])
    summary.append(["Completed Baskets", data["summary"]["completed_baskets"]])
    summary.append(["In-Progress Baskets", data["summary"]["in_progress_baskets"]])
    summary.append(["Total Tank Visits", data["summary"]["total_tank_visits"]])

    details = workbook.create_sheet("Basket & Tank Details")
    detail_headers = [
        "Batch ID", "Basket ID", "Basket No", "Basket Status",
        "Tank ID", "Tank Name", "Visit No", "Entry Time",
        "Exit Time", "Actual Duration (seconds)", "In Progress",
    ]
    details.append(detail_headers)

    journey = workbook.create_sheet("Process Journey")
    journey.append([
        "Batch ID", "Basket ID", "Basket Status",
        "Tank Journey", "Last Processed Tank",         "Entered configured process zone",
    ])

    for basket in data["baskets"]:
        visits = basket.get("visits") or []
        common = [
            data["batch_id"],
            basket.get("basket_id") or "",
            basket.get("basket_no") or "",
            basket.get("status") or "",
        ]

        if visits:
            for visit in visits:
                details.append(common + [
                    visit.get("zone_id") or "",
                    visit.get("zone_name") or "",
                    visit.get("visit_no") or "",
                    format_datetime(visit.get("entry_at")) if visit.get("entry_at") else "",
                    format_datetime(visit.get("exit_at")) if visit.get("exit_at") else "",
                    visit.get("actual_s") if visit.get("actual_s") is not None else "",
                    "Yes" if visit.get("running") else "No",
                ])
        else:
            details.append(common + ["", "", "", "", "", "", ""])

        journey.append([
            data["batch_id"],
            basket.get("basket_id") or "",
            basket.get("status") or "",
            " -> ".join(
                str(v.get("zone_id") or "")
                for v in visits if v.get("zone_id")
            ),
            basket.get("last_processed_tank") or "",
            "Yes" if basket.get("reached_final_tank") else "No",
        ])

    thin_gray = Side(style="thin", color="E5E7EB")
    border = Border(
        left=thin_gray, right=thin_gray,
        top=thin_gray, bottom=thin_gray,
    )

    for sheet in workbook.worksheets:
        sheet.sheet_view.showGridLines = False
        sheet.freeze_panes = "A2"
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.paperSize = sheet.PAPERSIZE_A4

        for row in sheet.iter_rows():
            for cell in row:
                cell.fill = PatternFill(fill_type=None)
                cell.font = Font(name="Arial", size=10, color="222222")
                cell.border = border
                cell.alignment = Alignment(
                    vertical="center",
                    wrap_text=True,
                )

        if sheet.title == "Report Information":
            for row_num in (1, 2, 3):
                sheet.cell(row_num, 1).font = Font(
                    name="Arial", size=13 if row_num == 1 else 11,
                    bold=True, color="222222",
                )
            sheet["A5"].font = Font(bold=True, color="222222")
            sheet["B5"].font = Font(bold=True, color="222222")
        else:
            for cell in sheet[1]:
                cell.font = Font(bold=True, color="222222")

        for column_cells in sheet.columns:
            max_length = max(
                (len(str(cell.value or "")) for cell in column_cells),
                default=10,
            )
            width = min(max(max_length + 3, 14), 38)
            sheet.column_dimensions[
                get_column_letter(column_cells[0].column)
            ].width = width

        for row_num in range(1, sheet.max_row + 1):
            sheet.row_dimensions[row_num].height = 22

        sheet.auto_filter.ref = (
            f"A1:{get_column_letter(sheet.max_column)}{sheet.max_row}"
            if sheet.max_row > 1 else "A1:A1"
        )

    output = BytesIO()
    workbook.save(output)
    safe_batch_id = "".join(
        char if char.isalnum() or char in "-_" else "_"
        for char in batch_id
    )

    return Response(
        output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition":
                f'attachment; filename="RCPL_Batch_Report_{safe_batch_id}.xlsx"'
        },
    )


@router.get("/batch-reports/{batch_id}/csv")
def export_individual_batch_csv(batch_id: str):
    data = get_individual_batch_report(batch_id)

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)

    writer.writerow(["ROOTS CAST PRIVATE LIMITED"])
    writer.writerow(["COIMBATORE - IMPREGNATION PROCESS MONITORING"])
    writer.writerow(["BATCH PRODUCTION REPORT"])
    writer.writerow(["Batch ID", data["batch_id"]])
    writer.writerow(["Report ID", data["report_id"]])
    writer.writerow(["Generated At", format_datetime(data["generated_at"])])
    writer.writerow(["Production Status", data["production_status"]])
    writer.writerow([])

    summary = data["summary"]
    writer.writerow(["PRODUCTION SUMMARY"])
    writer.writerow(["Total Baskets", summary["total_baskets"]])
    writer.writerow(["Completed Baskets", summary["completed_baskets"]])
    writer.writerow(["In-Progress Baskets", summary["in_progress_baskets"]])
    writer.writerow(["Total Tank Visits", summary["total_tank_visits"]])
    writer.writerow([])

    writer.writerow([
        "Batch ID", "Basket ID", "Basket No", "Basket Status",
        "Tank ID", "Tank Name", "Visit No", "Entry Time",
        "Exit Time", "Actual Duration (seconds)", "In Progress",
        "Last Processed Tank", "Entered configured process zone"
    ])

    for basket in data["baskets"]:
        visits = basket.get("visits") or []

        if not visits:
            writer.writerow([
                data["batch_id"],
                basket.get("basket_id") or "",
                basket.get("basket_no") or "",
                basket.get("status") or "",
                "", "", "", "", "", "", "",
                basket.get("last_processed_tank") or "",
                "Yes" if basket.get("reached_final_tank") else "No",
            ])
            continue

        for visit in visits:
            writer.writerow([
                data["batch_id"],
                basket.get("basket_id") or "",
                basket.get("basket_no") or "",
                basket.get("status") or "",
                visit.get("zone_id") or "",
                visit.get("zone_name") or "",
                visit.get("visit_no") or "",
                format_datetime(visit.get("entry_at")) if visit.get("entry_at") else "",
                format_datetime(visit.get("exit_at")) if visit.get("exit_at") else "",
                visit.get("actual_s") if visit.get("actual_s") is not None else "",
                "Yes" if visit.get("running") else "No",
                basket.get("last_processed_tank") or "",
                "Yes" if basket.get("reached_final_tank") else "No",
            ])

    safe_batch_id = "".join(
        char if char.isalnum() or char in "-_" else "_"
        for char in batch_id
    )

    return Response(
        buffer.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="RCPL_Batch_Report_{safe_batch_id}.csv"'
        },
    )


@router.get("/batches")
def list_baskets(status: str | None = None, zone: str | None = None, q: str | None = None,
                 date_from: str | None = None, date_to: str | None = None):
    """One record per BASKET (basket_id) carrying its Batch ID (batch_id), tank visits and live timers."""
    live = _live_map()
    with session_scope() as s:
        rows = filtered(s, _parse(date_from), _parse(date_to), status, zone, q)
        return [apply_live(serialize(b), live) for b in rows]


@router.get("/report")
def report(status: str | None = None, zone: str | None = None, q: str | None = None,
           date_from: str | None = None, date_to: str | None = None, limit: int | None = None):
    """The standard report, ready to render: Batch ID | Basket ID | Zone name | Entry time | Exit time | Actual time |
    Total Duration | Tracking | Status. `rows` = one per basket per tank visit, `batches` = one line per Batch ID."""
    live = _live_map()
    with session_scope() as s:
        found = filtered(s, _parse(date_from), _parse(date_to), status, zone, q)
        baskets = [apply_live(serialize(b), live) for b in (found[:limit] if limit else found)]   # newest first
    return dict(columns=[dict(key=k, label=l) for k, l in COLUMNS], rows=flatten(baskets), batches=batch_summary(baskets))


@router.get("/batches/{basket_id}")
@router.get("/baskets/{basket_id}")
def get_basket(basket_id: str):
    from ..core.time_utils import utc_now
    from ..database.global_live_models import (
        BasketImageEvidence,
        GlobalBasket,
        GlobalBasketEvent,
        GlobalLiveBatch,
        GlobalLiveBatchMembership,
        GlobalZoneVisit,
    )
    from ..zones.store import ZONE_TEMPLATES
    from .evidence import _serialize_evidence
    from .master_dashboard import compute_visit_duration_status, get_duration_limits

    zone_names = {t["zone_id"]: t["name"] for t in ZONE_TEMPLATES}

    with session_scope() as s:
        evidence_rows = (
            s.query(BasketImageEvidence)
            .filter(BasketImageEvidence.basket_id == basket_id)
            .order_by(BasketImageEvidence.captured_at.asc(), BasketImageEvidence.id.asc())
            .all()
        )
        serialized_evidence = [_serialize_evidence(ev) for ev in evidence_rows]

        rows = filtered(s, q=basket_id)
        b = next((r for r in rows if r.batch_id == basket_id), None)
        if b:
            payload = apply_live(serialize(b, detail=True), _live_map())
            payload.setdefault("basket_id", b.batch_id)
            payload.setdefault("current_zone_name", payload.get("last_processed_zone_name"))
            payload.setdefault("first_entry_at", payload.get("process_start_at") or payload.get("first_detected_at"))
            payload.setdefault("latest_movement_at", payload.get("process_end_at") or payload.get("process_start_at"))
            payload.setdefault("total_visits", len(payload.get("visits") or []))
            payload["batch_assignments"] = (
                [{"batch_id": b.group_id, "slot": b.basket_no, "assigned_at": payload.get("first_detected_at"), "batch_status": payload.get("status")}]
                if b.group_id else []
            )
            payload["evidence"] = serialized_evidence
            return payload

        gb = s.query(GlobalBasket).filter(GlobalBasket.basket_id == basket_id).first()
        if not gb:
            raise HTTPException(404, "Basket not found")

        limits = get_duration_limits(s)
        now_naive = utc_now().replace(tzinfo=None)

        visit_rows = (
            s.query(GlobalZoneVisit)
            .filter(GlobalZoneVisit.global_basket_id == gb.id)
            .order_by(GlobalZoneVisit.entry_at.asc(), GlobalZoneVisit.visit_no.asc(), GlobalZoneVisit.id.asc())
            .all()
        )
        event_rows = (
            s.query(GlobalBasketEvent)
            .filter(GlobalBasketEvent.global_basket_id == gb.id)
            .order_by(GlobalBasketEvent.occurred_at.asc(), GlobalBasketEvent.id.asc())
            .all()
        )
        membership_rows = (
            s.query(GlobalLiveBatchMembership, GlobalLiveBatch)
            .outerjoin(GlobalLiveBatch, GlobalLiveBatch.batch_id == GlobalLiveBatchMembership.batch_id)
            .filter(GlobalLiveBatchMembership.global_basket_id == gb.id)
            .order_by(GlobalLiveBatchMembership.joined_at.asc(), GlobalLiveBatchMembership.id.asc())
            .all()
        )

        visits = []
        for v in visit_rows:
            calc = compute_visit_duration_status(v.entry_at, v.exit_at, limits.get(v.zone_id), now_naive=now_naive)
            visits.append({
                "visit_no": v.visit_no,
                "batch_id": gb.batch_id,
                "basket_id": gb.basket_id,
                "zone_id": v.zone_id,
                "zone_name": zone_names.get(v.zone_id, v.zone_id),
                "camera_id": v.camera_id,
                "entry_at": ist_iso(v.entry_at) if v.entry_at else None,
                "exit_at": ist_iso(v.exit_at) if v.exit_at else None,
                "actual_s": round(calc["actual_s"], 1),
                "limit_s": calc["limit_s"],
                "diff_s": calc["diff_s"],
                "diff_kind": calc["diff_kind"],
                "visit_status": calc["status"],
                "running": calc["is_active"],
            })

        events = [
            {
                "id": ev.id,
                "at": ist_iso(ev.occurred_at) if ev.occurred_at else None,
                "type": ev.event_type,
                "zone_id": ev.zone_id,
                "detail": (ev.detail or {}).get("reason") or (ev.detail or {}).get("camera_id") or "",
            }
            for ev in event_rows
        ]

        batch_assignments = [
            {
                "batch_id": m.batch_id,
                "slot": m.slot,
                "assigned_at": ist_iso(m.joined_at) if m.joined_at else None,
                "batch_status": batch_row.status if batch_row else None,
            }
            for m, batch_row in membership_rows
        ]
        if gb.batch_id and not any(a["batch_id"] == gb.batch_id for a in batch_assignments):
            batch_assignments.append({
                "batch_id": gb.batch_id,
                "slot": None,
                "assigned_at": ist_iso(gb.first_seen_at) if gb.first_seen_at else None,
                "batch_status": gb.status,
            })

        first_entry_at = visits[0]["entry_at"] if visits else (ist_iso(gb.first_seen_at) if gb.first_seen_at else None)
        latest_movement_at = (
            events[-1]["at"] if events else (
                visits[-1]["exit_at"] or visits[-1]["entry_at"] if visits else (ist_iso(gb.last_seen_at) if gb.last_seen_at else None)
            )
        )
        last_zone = gb.current_zone or (visits[-1]["zone_id"] if visits else None)
        total_dur = sum(v["actual_s"] for v in visits)

        return {
            "basket_id": gb.basket_id,
            "batch_id": gb.batch_id,
            "status": gb.status,
            "tracking": gb.tracking_status,
            "confidence": gb.confidence,
            "current_zone": last_zone,
            "current_zone_name": zone_names.get(last_zone, last_zone) if last_zone else None,
            "camera_id": gb.current_camera_id or (visits[-1]["camera_id"] if visits else None),
            "first_entry_at": first_entry_at,
            "latest_movement_at": latest_movement_at,
            "total_visits": len(visits),
            "total_duration_s": round(total_dur, 1),
            "process_start_at": first_entry_at,
            "process_end_at": ist_iso(gb.completed_at) if gb.completed_at else None,
            "first_detected_at": ist_iso(gb.first_seen_at) if gb.first_seen_at else None,
            "last_processed_zone": last_zone,
            "last_processed_zone_name": zone_names.get(last_zone, last_zone) if last_zone else None,
            "reached_final_tank": any(v["zone_id"] in {"Z4", "Z5", "Z6", "Z7"} for v in visits),
            "batch_assignments": batch_assignments,
            "visits": visits,
            "events": events,
            "evidence": serialized_evidence,
        }


@router.get("/stats")
def get_stats():
    with session_scope() as s:
        st = stats(s)
        recent = s.query(Batch).order_by(Batch.id.desc()).limit(8).all()
        live = _live_map()
        st["recent"] = [apply_live(serialize(b), live) for b in recent]
        return st


@router.get("/anomalies")
def anomalies(limit: int = 100):
    with session_scope() as s:
        rows = s.query(Anomaly).order_by(Anomaly.id.desc()).limit(limit).all()
        return [dict(id=a.id, at=ist_iso(a.occurred_at), kind=a.kind, detail=a.detail,
                     camera_id=a.camera_id, source=a.source_ref) for a in rows]


@router.get("/export/excel")
def export_excel(date_from: str | None = None, date_to: str | None = None, status: str | None = None):
    data = build_workbook(_parse(date_from), _parse(date_to), status, _live_map())
    name = f"RCPL_impregnation_report_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
