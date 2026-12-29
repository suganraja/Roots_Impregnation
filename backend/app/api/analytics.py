"""Reports & Analytics: real aggregates from stored batches / zone visits / anomalies, with CSV and PDF export.
Nothing here is estimated - empty ranges simply return zeros."""
from __future__ import annotations
import csv
import io
from collections import defaultdict
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func
from sqlalchemy.orm import selectinload

from .auth import get_current_user
from ..core.runtime_settings import get_setting
from ..database.models import Anomaly, Batch
from ..database.global_live_models import GlobalBasket, GlobalZoneVisit
from ..database.models_ext import Shift
from ..database.session import session_scope
from .shifts import shift_of
from ..zones.store import ZONE_TEMPLATES
from ..batch_manager.queries import _effective_status

router = APIRouter(prefix="/api/reports", tags=["reports"], dependencies=[Depends(get_current_user)])
ZONE_NAME = {t["zone_id"]: t["name"] for t in ZONE_TEMPLATES}


def _range(date_from: date | None, date_to: date | None):
    to = date_to or date.today()
    frm = date_from or (to - timedelta(days=6))
    if frm > to:
        raise HTTPException(422, "date_from must be on or before date_to")
    if (to - frm).days > 366:
        raise HTTPException(422, "Range cannot exceed 366 days")
    return datetime.combine(frm, datetime.min.time()), datetime.combine(to + timedelta(days=1), datetime.min.time()), frm, to


def _bucket(d: datetime, gran: str) -> str:
    if gran == "month":
        return d.strftime("%Y-%m")
    if gran == "week":
        monday = d.date() - timedelta(days=d.weekday())
        return monday.isoformat()
    return d.date().isoformat()


def _when(b: Batch) -> datetime:
    return b.process_start_at or b.first_detected_at


def build_summary(date_from, date_to, gran: str, shift_id: int | None):
    start, end, frm, to = _range(date_from, date_to)
    if gran not in ("day", "week", "month"):
        raise HTTPException(422, "granularity must be day, week or month")
    with session_scope() as db:
        when = func.coalesce(Batch.process_start_at, Batch.first_detected_at)
        shifts = db.query(Shift).filter(Shift.is_active.is_(True)).all()
        batches = (db.query(Batch).options(selectinload(Batch.visits))
                   .filter(when >= start, when < end).order_by(when).all())
        shift_obj = None
        if shift_id:
            shift_obj = db.get(Shift, shift_id)
            if shift_obj is None:
                raise HTTPException(404, "Shift not found")
            batches = [b for b in batches if (shift_of(_when(b), [shift_obj]) is not None)]
        anomalies = db.query(Anomaly).filter(Anomaly.occurred_at >= start, Anomaly.occurred_at < end).all()

        status_counts: dict[str, int] = defaultdict(int)
        series: dict[str, dict] = {}
        zone_stats = {z: dict(visits=0, total_s=0.0, min_s=None, max_s=None) for z in ZONE_NAME}
        shift_counts: dict[str, dict] = {s.name: dict(baskets=0, completed=0) for s in shifts}
        shift_counts["(no shift configured for this time)"] = dict(baskets=0, completed=0)

        reached_final_count = 0
        for b in batches:
            effective_status = _effective_status(b)
            status_counts[effective_status] += 1
            k = _bucket(_when(b), gran)
            row = series.setdefault(k, dict(period=k, baskets=0, completed=0))
            row["baskets"] += 1
            row["completed"] += effective_status == "COMPLETED"
            reached_final_count += any(v.zone_id in {"Z4", "Z5", "Z6", "Z7"} for v in b.visits)
            sh = shift_of(_when(b), shifts)
            key = sh.name if sh else "(no shift configured for this time)"
            shift_counts[key]["baskets"] += 1
            shift_counts[key]["completed"] += effective_status == "COMPLETED"
            for v in b.visits:
                if v.duration_s is None:
                    continue
                z = zone_stats.setdefault(v.zone_id, dict(visits=0, total_s=0.0, min_s=None, max_s=None))
                z["visits"] += 1
                z["total_s"] += v.duration_s
                z["min_s"] = v.duration_s if z["min_s"] is None else min(z["min_s"], v.duration_s)
                z["max_s"] = v.duration_s if z["max_s"] is None else max(z["max_s"], v.duration_s)

        durs = [b.total_duration_s for b in batches if _effective_status(b) == "COMPLETED" and b.total_duration_s is not None]

        # Also include persisted Global LIVE baskets (GlobalBasket + GlobalZoneVisit) not already in Batch
        seen_basket_ids = {b.batch_id for b in batches if b.batch_id}
        seen_batch_groups = {b.group_id for b in batches if b.group_id}
        gb_rows = (
            db.query(GlobalBasket)
            .filter(GlobalBasket.first_seen_at >= start, GlobalBasket.first_seen_at < end)
            .order_by(GlobalBasket.first_seen_at)
            .all()
        )
        gb_rows = [gb for gb in gb_rows if gb.basket_id not in seen_basket_ids]
        gb_ids = [gb.id for gb in gb_rows]
        gb_visits_map: dict[int, list[GlobalZoneVisit]] = {gid: [] for gid in gb_ids}
        if gb_ids:
            for gv in db.query(GlobalZoneVisit).filter(GlobalZoneVisit.global_basket_id.in_(gb_ids)).all():
                gb_visits_map.setdefault(gv.global_basket_id, []).append(gv)

        included_gb: list[GlobalBasket] = []
        for gb in gb_rows:
            if shift_obj and shift_of(gb.first_seen_at, [shift_obj]) is None:
                continue
            included_gb.append(gb)
            gb_visits = gb_visits_map.get(gb.id, [])
            eff_st = "COMPLETED" if gb.status == "COMPLETED" else "INCOMPLETE"
            status_counts[eff_st] += 1
            if gb.batch_id:
                seen_batch_groups.add(gb.batch_id)
            k = _bucket(gb.first_seen_at, gran)
            row = series.setdefault(k, dict(period=k, baskets=0, completed=0))
            row["baskets"] += 1
            row["completed"] += eff_st == "COMPLETED"
            reached_final_count += any(v.zone_id in {"Z4", "Z5", "Z6", "Z7"} for v in gb_visits)
            sh = shift_of(gb.first_seen_at, shifts)
            key = sh.name if sh else "(no shift configured for this time)"
            shift_counts[key]["baskets"] += 1
            shift_counts[key]["completed"] += eff_st == "COMPLETED"
            gb_total_dur = 0.0
            for gv in gb_visits:
                dur = gv.duration_s
                if dur is None and gv.entry_at and gv.exit_at:
                    dur = max(0.0, (gv.exit_at - gv.entry_at).total_seconds())
                if dur is None:
                    continue
                gb_total_dur += dur
                z = zone_stats.setdefault(gv.zone_id, dict(visits=0, total_s=0.0, min_s=None, max_s=None))
                z["visits"] += 1
                z["total_s"] += dur
                z["min_s"] = dur if z["min_s"] is None else min(z["min_s"], dur)
                z["max_s"] = dur if z["max_s"] is None else max(z["max_s"], dur)
            if eff_st == "COMPLETED" and gb_total_dur > 0:
                durs.append(gb_total_dur)

        total_baskets_count = len(batches) + len(included_gb)
        all_occ = sum(z["total_s"] for z in zone_stats.values())
        zones = [dict(zone_id=z, zone_name=ZONE_NAME.get(z, z), visits=d["visits"],
                      occupied_s=round(d["total_s"], 1), avg_dwell_s=round(d["total_s"] / d["visits"], 1) if d["visits"] else None,
                      min_dwell_s=d["min_s"], max_dwell_s=d["max_s"],
                      share_of_occupied_pct=round(100 * d["total_s"] / all_occ, 1) if all_occ else None)
                 for z, d in sorted(zone_stats.items())]
        an: dict[str, int] = defaultdict(int)
        for a in anomalies:
            an[a.kind] += 1
        return dict(
            plant=get_setting("app.plant_name"), date_from=frm.isoformat(), date_to=to.isoformat(), granularity=gran,
            shift=shift_obj.name if shift_obj else None,
            totals=dict(baskets=total_baskets_count, batches=len(seen_batch_groups),
                        completed=status_counts.get("COMPLETED", 0), incomplete=status_counts.get("INCOMPLETE", 0),
                        active=status_counts.get("ACTIVE", 0), reached_final_tank=reached_final_count,
                        avg_duration_s=(sum(durs) / len(durs)) if durs else None),
            series=[series[k] for k in sorted(series)], zones=zones,
            shifts=[dict(shift=k, **v) for k, v in shift_counts.items() if v["baskets"] or k in {s.name for s in shifts}],
            anomalies=[dict(kind=k, count=c) for k, c in sorted(an.items())],
            _rows=[dict(basket_id=b.batch_id, batch_id=b.group_id or "", status=_effective_status(b),
                        camera=b.camera_id, start=_when(b).isoformat(sep=" ", timespec="seconds"),
                        end=b.process_end_at.isoformat(sep=" ", timespec="seconds") if b.process_end_at else "",
                        total_s=b.total_duration_s,
                        last_processed_tank=ZONE_NAME.get(max(b.visits, key=lambda v: (v.entry_at, v.visit_no or 0)).zone_id) if b.visits else "",
                        reached_final_tank="Yes" if any(v.zone_id in {"Z4", "Z5", "Z6", "Z7"} for v in b.visits) else "No",
                        **{f"{z}_s": next((v.duration_s for v in b.visits if v.zone_id == z), None) for z in ZONE_NAME})
                   for b in batches],
        )


@router.get("/summary")
def summary(date_from: date | None = None, date_to: date | None = None,
            granularity: str = Query("day"), shift_id: int | None = None):
    d = build_summary(date_from, date_to, granularity, shift_id)
    d.pop("_rows")
    return d


def _safe(v):
    """CSV/Excel formula injection guard: =,+,-,@ la start aana cell-ku ' prefix."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return "" if v is None else v


@router.get("/export.csv")
def export_csv(date_from: date | None = None, date_to: date | None = None, shift_id: int | None = None):
    d = build_summary(date_from, date_to, "day", shift_id)
    cols = ["basket_id", "batch_id", "status", "camera", "start", "end", "last_processed_tank", "reached_final_tank", "total_s"] + [f"{z}_s" for z in ZONE_NAME]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in d["_rows"]:
        w.writerow([_safe(r.get(c)) for c in cols])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="rcpl_report_{d["date_from"]}_{d["date_to"]}.csv"'})


def _fmt(sec):
    if sec is None:
        return "-"
    s = int(round(sec))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


@router.get("/export.pdf")
def export_pdf(date_from: date | None = None, date_to: date | None = None, shift_id: int | None = None,
               granularity: str = "day"):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    d = build_summary(date_from, date_to, granularity, shift_id)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=28, rightMargin=28, topMargin=28, bottomMargin=28)
    st = getSampleStyleSheet()

    def table(head, rows):
        t = Table([head] + rows, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#101a2b")),
                               ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, -1), 8),
                               ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")])]))
        return t

    t = d["totals"]
    story = [Paragraph(f"{d['plant']} - Production Report", st["Title"]),
             Paragraph(f"Period {d['date_from']} to {d['date_to']}" + (f" | Shift {d['shift']}" if d["shift"] else ""), st["Normal"]),
             Spacer(1, 10),
             table(["Baskets", "Batches", "Completed", "Incomplete", "Active", "Entered process zone", "Avg duration"],
                   [[t["baskets"], t["batches"], t["completed"], t["incomplete"], t["active"], t["reached_final_tank"], _fmt(t["avg_duration_s"])]]),
             Spacer(1, 10), Paragraph("Production trend", st["Heading3"]),
             table(["Period", "Baskets", "Completed"],
                   [[r["period"], r["baskets"], r["completed"]] for r in d["series"]] or [["-", 0, 0]]),
             Spacer(1, 10), Paragraph("Tank utilisation and dwell time", st["Heading3"]),
             table(["Tank", "Visits", "Occupied", "Avg dwell", "Min", "Max", "Share %"],
                   [[z["zone_name"], z["visits"], _fmt(z["occupied_s"]), _fmt(z["avg_dwell_s"]), _fmt(z["min_dwell_s"]),
                     _fmt(z["max_dwell_s"]), z["share_of_occupied_pct"] if z["share_of_occupied_pct"] is not None else "-"] for z in d["zones"]]),
             Spacer(1, 10), Paragraph("Shift production", st["Heading3"]),
             table(["Shift", "Baskets", "Completed"], [[s["shift"], s["baskets"], s["completed"]] for s in d["shifts"]] or [["-", 0, 0]]),
             Spacer(1, 10), Paragraph("Anomalies", st["Heading3"]),
             table(["Kind", "Count"], [[a["kind"], a["count"]] for a in d["anomalies"]] or [["None recorded", 0]])]
    doc.build(story)
    return Response(buf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="rcpl_report_{d["date_from"]}_{d["date_to"]}.pdf"'})
