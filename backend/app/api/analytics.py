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
from ..database.models import Anomaly, Batch, DigitalLog
from ..database.global_live_models import GlobalBasket, GlobalZoneVisit
from ..database.models_ext import Shift
from ..database.session import session_scope
from .shifts import shift_of
from ..services.process_rules import get_duration_limits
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


def _range_minutes(t_from: str | None, t_to: str | None) -> float | None:
    if not t_from or not t_to or ":" not in str(t_from) or ":" not in str(t_to):
        return None
    try:
        h1, m1 = [int(x) for x in str(t_from).strip().split(":")[:2]]
        h2, m2 = [int(x) for x in str(t_to).strip().split(":")[:2]]
        if not (0 <= h1 <= 23 and 0 <= m1 <= 59 and 0 <= h2 <= 23 and 0 <= m2 <= 59):
            return None
        return float(((h2 * 60 + m2) - (h1 * 60 + m1) + 1440) % 1440)
    except (TypeError, ValueError):
        return None


def _to_float(val) -> float | None:
    if val is None or val == "":
        return None
    try:
        n = float(str(val).strip())
        return n if n == n else None
    except (TypeError, ValueError):
        return None


def _shift_matches(name: str | None, shift_filter: str | None) -> bool:
    if not shift_filter or not shift_filter.strip():
        return True
    target = shift_filter.strip().lower()
    return (name or "").strip().lower() == target


def _classify_visit_status(
    actual_s: float | None,
    limit_s: float | None,
    is_active: bool,
    needs_review: bool,
) -> tuple[str, float | None]:
    if needs_review:
        return "NEEDS REVIEW", None
    if is_active:
        if limit_s is not None and actual_s is not None and actual_s > limit_s:
            return "DELAYED", round(actual_s - limit_s, 1)
        return "IN PROGRESS", None
    if actual_s is None:
        return "INCOMPLETE", None
    if limit_s is None:
        return "NOT CONFIGURED", None
    if actual_s > limit_s:
        return "DELAYED", round(actual_s - limit_s, 1)
    return "WITHIN LIMIT", 0.0


def build_full_report(
    date_from: date | None,
    date_to: date | None,
    period: str = "daily",
    part_q: str | None = None,
    search_id: str | None = None,
    batch_id: str | None = None,
    basket_id: str | None = None,
    zone: str | None = None,
    shift_name: str | None = None,
    status_filter: str | None = None,
) -> dict:
    start, end, frm, to = _range(date_from, date_to)
    part_term = (part_q or "").strip().lower()
    id_term = (search_id or "").strip().lower()
    batch_term = (batch_id or "").strip().lower()
    basket_term = (basket_id or "").strip().lower()
    zone_term = (zone or "").strip().upper()
    status_term = (status_filter or "").strip().upper()
    shift_term = (shift_name or "").strip()

    with session_scope() as db:
        limits = get_duration_limits(db)
        configured_shifts = db.query(Shift).filter(Shift.is_active.is_(True)).order_by(Shift.name.asc()).all()
        logs = (
            db.query(DigitalLog)
            .filter(DigitalLog.log_date >= frm, DigitalLog.log_date <= to)
            .order_by(DigitalLog.log_date.asc(), DigitalLog.id.asc())
            .all()
        )
        when_col = func.coalesce(Batch.process_start_at, Batch.first_detected_at)
        batches = (
            db.query(Batch)
            .options(selectinload(Batch.visits))
            .filter(when_col >= start, when_col < end)
            .order_by(when_col.asc())
            .all()
        )
        gb_rows = (
            db.query(GlobalBasket)
            .filter(GlobalBasket.first_seen_at >= start, GlobalBasket.first_seen_at < end)
            .order_by(GlobalBasket.first_seen_at.asc())
            .all()
        )
        anomalies = (
            db.query(Anomaly)
            .filter(Anomaly.occurred_at >= start, Anomaly.occurred_at < end)
            .order_by(Anomaly.occurred_at.desc())
            .all()
        )
        gb_ids = [gb.id for gb in gb_rows]
        gb_visits_map: dict[int, list[GlobalZoneVisit]] = {gid: [] for gid in gb_ids}
        if gb_ids:
            for gv in (
                db.query(GlobalZoneVisit)
                .filter(GlobalZoneVisit.global_basket_id.in_(gb_ids))
                .order_by(GlobalZoneVisit.entry_at.asc(), GlobalZoneVisit.visit_no.asc())
                .all()
            ):
                gb_visits_map.setdefault(gv.global_basket_id, []).append(gv)

    # 1. Parse saved DigitalLog sheets for real product quantities & running/idle time
    product_groups: dict[tuple[str, str], dict] = {}
    batch_product_map: dict[str, tuple[str, str, str, float | None, float | None]] = {}
    shift_log_stats: dict[str, dict] = {}
    trend_map: dict[str, dict] = {}
    total_prod_qty = 0.0
    any_prod_qty = False
    total_planned_qty = 0.0
    any_planned_qty = False
    total_air_clean_qty = 0.0
    any_air_clean_qty = False
    total_blue_mark_qty = 0.0
    any_blue_mark_qty = False
    total_inspection_qty = 0.0
    any_inspection_qty = False
    total_rework_qty = 0.0
    any_rework_qty = False
    total_running_hrs = 0.0
    any_running_hrs = False
    total_idle_hrs = 0.0
    any_idle_hrs = False
    log_rows_count = 0
    breakdowns: list[dict] = []
    idle_records: list[dict] = []
    water_maintenance: list[dict] = []
    quality_rows: list[dict] = []

    for sh in logs:
        if not _shift_matches(sh.shift, shift_term):
            continue
        sh_name = (sh.shift or "").strip() or "Unconfigured"
        d = sh.data or {}
        footer = d.get("footer") or {}
        verif = d.get("verification") or {}
        date_key = sh.log_date.isoformat()
        rework_v = _to_float(verif.get("rework_qty"))
        if rework_v is not None:
            total_rework_qty += rework_v
            any_rework_qty = True
        run_h = _to_float(footer.get("running_time"))
        idle_h = _to_float(footer.get("idle_time"))
        sh_acc = shift_log_stats.setdefault(
            sh_name,
            dict(planned_qty=0.0, prod_qty=0.0, any_prod=False, run_hrs=0.0, any_run=False, idle_hrs=0.0, any_idle=False, batches=0),
        )
        if run_h is not None:
            total_running_hrs += run_h
            any_running_hrs = True
            sh_acc["run_hrs"] += run_h
            sh_acc["any_run"] = True
        if idle_h is not None:
            total_idle_hrs += idle_h
            any_idle_hrs = True
            sh_acc["idle_hrs"] += idle_h
            sh_acc["any_idle"] = True
            idle_records.append(dict(
                date=date_key,
                shift=sh_name,
                idle_time_hrs=idle_h,
                reason=str(footer.get("idle_reason") or "").strip() or "—",
            ))

        for label, fk, tk in (
            ("Machine Breakdown 1", "bd1_from", "bd1_to"),
            ("Machine Breakdown 2", "bd2_from", "bd2_to"),
        ):
            bf = str(footer.get(fk) or "").strip()
            bt = str(footer.get(tk) or "").strip()
            if bf or bt:
                breakdowns.append(dict(
                    date=date_key,
                    shift=sh_name,
                    event=label,
                    start_time=bf or "—",
                    end_time=bt or "—",
                    duration_min=_range_minutes(bf, bt),
                    reason=str(footer.get("idle_reason") or "").strip() or "—",
                ))

        cf = str(footer.get("cold_change_from") or "").strip()
        ct = str(footer.get("cold_change_to") or "").strip()
        hf = str(footer.get("hot_change_from") or "").strip()
        ht = str(footer.get("hot_change_to") or "").strip()
        chiller = str(footer.get("chiller_temp") or "").strip()
        if cf or ct or hf or ht or chiller:
            water_maintenance.append(dict(
                date=date_key,
                shift=sh_name,
                cold_change_from=cf or "—",
                cold_change_to=ct or "—",
                hot_change_from=hf or "—",
                hot_change_to=ht or "—",
                chiller_temp=chiller or "—",
            ))

        for r in (d.get("rows") or []):
            pno = str(r.get("part_no") or "").strip()
            pname = str(r.get("part_name") or "").strip()
            bref = str(r.get("batch_ref") or "").strip()
            if not (pno or pname or bref or r.get("prod_qty") or r.get("planned_qty")):
                continue
            if part_term and part_term not in f"{pno} {pname}".lower():
                continue
            if id_term and id_term not in bref.lower():
                continue
            if batch_term and batch_term not in bref.lower():
                continue
            if basket_term:
                continue
            log_rows_count += 1
            planned = _to_float(r.get("planned_qty"))
            prod = _to_float(r.get("prod_qty"))
            air_q = _to_float(r.get("air_cleaning_qty"))
            blue_q = _to_float(r.get("blue_mark_qty"))
            insp = _to_float(r.get("inspection_qty"))
            if planned is not None:
                total_planned_qty += planned
                any_planned_qty = True
                sh_acc["planned_qty"] += planned
            if prod is not None:
                total_prod_qty += prod
                any_prod_qty = True
                sh_acc["prod_qty"] += prod
                sh_acc["any_prod"] = True
                tr = trend_map.setdefault(date_key, dict(period=date_key, production_qty=0.0, batches=set(), baskets=0, completed=0))
                tr["production_qty"] += prod
            if air_q is not None:
                total_air_clean_qty += air_q
                any_air_clean_qty = True
            if blue_q is not None:
                total_blue_mark_qty += blue_q
                any_blue_mark_qty = True
            if insp is not None:
                total_inspection_qty += insp
                any_inspection_qty = True
            if any(x is not None for x in (planned, prod, air_q, blue_q, insp)):
                pending_row = max(0.0, round(planned - prod, 2)) if (planned is not None and prod is not None) else None
                quality_rows.append(dict(
                    date=date_key,
                    shift=sh_name,
                    part_no=pno or "—",
                    part_name=pname or "—",
                    planned_qty=planned,
                    production_qty=prod,
                    pending_qty=pending_row,
                    air_cleaning_qty=air_q,
                    blue_mark_qty=blue_q,
                    inspection_qty=insp,
                ))
            sh_acc["batches"] += 1
            if bref:
                batch_product_map[bref] = (pno, pname, sh_name, planned, prod)
                tr = trend_map.setdefault(date_key, dict(period=date_key, production_qty=0.0, batches=set(), baskets=0, completed=0))
                tr["batches"].add(bref)

            pkey = (pno or "—", pname or "—")
            pg = product_groups.setdefault(
                pkey,
                dict(
                    part_no=pkey[0],
                    part_name=pkey[1],
                    total_planned_qty=0.0,
                    any_planned=False,
                    total_production_qty=0.0,
                    any_prod=False,
                    completed_qty=0.0,
                    any_comp=False,
                    batches=0,
                    dates=set(),
                ),
            )
            if planned is not None:
                pg["total_planned_qty"] += planned
                pg["any_planned"] = True
            if prod is not None:
                pg["total_production_qty"] += prod
                pg["any_prod"] = True
            if insp is not None:
                pg["completed_qty"] += insp
                pg["any_comp"] = True
            pg["batches"] += 1
            pg["dates"].add(date_key)

    product_summary = []
    for idx, pg in enumerate(sorted(product_groups.values(), key=lambda x: (x["part_no"], x["part_name"])), start=1):
        pending = None
        if pg["any_planned"] and pg["any_prod"]:
            pending = max(0.0, round(pg["total_planned_qty"] - pg["total_production_qty"], 2))
        product_summary.append(
            dict(
                s_no=idx,
                part_no=pg["part_no"],
                part_name=pg["part_name"],
                total_planned_qty=round(pg["total_planned_qty"], 2) if pg["any_planned"] else None,
                total_production_qty=round(pg["total_production_qty"], 2) if pg["any_prod"] else None,
                completed_qty=round(pg["completed_qty"], 2) if pg["any_comp"] else None,
                pending_qty=pending,
                batch_count=pg["batches"],
                production_date=", ".join(sorted(pg["dates"])),
            )
        )

    # 2. Tank performance (all 7 zones) & Process delay records from GlobalBasket + Batch
    tank_acc = {
        z: dict(zone_id=z, tank_name=ZONE_NAME.get(z, z), total_visits=0, completed_visits=0, incomplete_visits=0,
                total_s=0.0, min_s=None, max_s=None, delayed_visits=0)
        for z in sorted(ZONE_NAME.keys())
    }
    shift_basket_stats: dict[str, dict] = {
        s.name: dict(batches=set(), baskets=0, completed=0, incomplete=0) for s in configured_shifts
    }
    batch_acc: dict[str, dict] = {}
    delay_rows: list[dict] = []
    movement_rows: list[dict] = []
    completed_durs: list[float] = []
    total_baskets = 0
    completed_baskets = 0
    incomplete_baskets = 0
    delayed_basket_ids: set[str] = set()
    camera_counts: dict[str, int] = defaultdict(int)
    now_naive = datetime.now()

    seen_basket_ids: set[str] = set()
    all_batch_ids: set[str] = set()

    def _process_basket_record(
        basket_id: str,
        batch_id: str,
        entry_dt: datetime,
        is_completed: bool,
        total_dur_s: float | None,
        visits: list[tuple[str, datetime | None, datetime | None, float | None, bool]],
    ) -> None:
        nonlocal total_baskets, completed_baskets, incomplete_baskets
        sh_obj = shift_of(entry_dt, configured_shifts)
        sh_label = sh_obj.name if sh_obj else "Unconfigured"
        linked = batch_product_map.get(batch_id) if batch_id else None
        pno = linked[0] if linked else ""
        pname = linked[1] if linked else ""
        if shift_term and not _shift_matches(sh_label, shift_term):
            return
        if id_term and id_term not in f"{batch_id} {basket_id}".lower():
            return
        if batch_term and batch_term not in (batch_id or "").lower():
            return
        if basket_term and basket_term not in (basket_id or "").lower():
            return
        if part_term and part_term not in f"{pno} {pname}".lower():
            return
        if zone_term and not any(v[0] == zone_term for v in visits):
            return
        if status_term == "COMPLETED" and not is_completed:
            return
        if status_term == "INCOMPLETE" and is_completed:
            return

        total_baskets += 1
        if batch_id:
            all_batch_ids.add(batch_id)
        if is_completed:
            completed_baskets += 1
            if total_dur_s is not None:
                completed_durs.append(total_dur_s)
        else:
            incomplete_baskets += 1

        d_key = entry_dt.date().isoformat()
        tr = trend_map.setdefault(d_key, dict(period=d_key, production_qty=0.0, batches=set(), baskets=0, completed=0))
        tr["baskets"] += 1
        tr["completed"] += 1 if is_completed else 0
        if batch_id:
            tr["batches"].add(batch_id)

        sh_b = shift_basket_stats.setdefault(sh_label, dict(batches=set(), baskets=0, completed=0, incomplete=0))
        sh_b["baskets"] += 1
        if batch_id:
            sh_b["batches"].add(batch_id)
        if is_completed:
            sh_b["completed"] += 1
        else:
            sh_b["incomplete"] += 1

        bkey = batch_id or "Unassigned"
        ba = batch_acc.setdefault(
            bkey,
            dict(
                batch_id=bkey,
                production_date=d_key,
                shift=sh_label,
                part_no=pno or "—",
                part_name=pname or "—",
                planned_qty=linked[3] if linked else None,
                production_qty=linked[4] if linked else None,
                baskets=set(),
                completed_count=0,
                delayed=False,
            ),
        )
        ba["baskets"].add(basket_id)
        if is_completed:
            ba["completed_count"] += 1

        sorted_visits = sorted(visits, key=lambda v: (v[1] or datetime.min))
        if sorted_visits:
            first_v = sorted_visits[0]
            last_v = sorted_visits[-1]
            seq_str = " → ".join(v[0] for v in sorted_visits)
            movement_rows.append(dict(
                basket_id=basket_id,
                batch_id=batch_id or "Unassigned",
                part_no=pno or "—",
                entry_tank=f"{first_v[0]} – {ZONE_NAME.get(first_v[0], first_v[0])}",
                exit_tank=f"{last_v[0]} – {ZONE_NAME.get(last_v[0], last_v[0])}" if last_v[2] else "In Tank",
                entry_at=first_v[1].isoformat(sep=" ", timespec="seconds") if first_v[1] else "—",
                exit_at=last_v[2].isoformat(sep=" ", timespec="seconds") if last_v[2] else "—",
                duration_s=round(total_dur_s, 1) if total_dur_s is not None else None,
                sequence=seq_str,
                status="COMPLETED" if is_completed else "INCOMPLETE",
            ))

        for z_id, v_in, v_out, v_dur, v_review in visits:
            if zone_term and z_id != zone_term:
                continue
            ta = tank_acc.setdefault(
                z_id,
                dict(zone_id=z_id, tank_name=ZONE_NAME.get(z_id, z_id), total_visits=0, completed_visits=0,
                     incomplete_visits=0, total_s=0.0, min_s=None, max_s=None, delayed_visits=0),
            )
            ta["total_visits"] += 1
            is_active = v_out is None
            actual_s = v_dur
            if actual_s is None and v_in and v_out:
                actual_s = max(0.0, (v_out - v_in).total_seconds())
            elif actual_s is None and v_in and is_active:
                actual_s = max(0.0, (now_naive - v_in).total_seconds())

            limit_s = limits.get(z_id)
            st_label, delay_s = _classify_visit_status(actual_s, limit_s, is_active, v_review)
            if not is_active and actual_s is not None:
                ta["completed_visits"] += 1
                ta["total_s"] += actual_s
                ta["min_s"] = actual_s if ta["min_s"] is None else min(ta["min_s"], actual_s)
                ta["max_s"] = actual_s if ta["max_s"] is None else max(ta["max_s"], actual_s)
            else:
                ta["incomplete_visits"] += 1

            if st_label == "DELAYED":
                ta["delayed_visits"] += 1
                delayed_basket_ids.add(basket_id)
                ba["delayed"] = True

            if not status_term or st_label == status_term or (status_term in {"COMPLETED", "INCOMPLETE"}):
                delay_rows.append(
                    dict(
                        basket_id=basket_id,
                        batch_id=batch_id or "Unassigned",
                        part_no=pno or "—",
                        zone_id=z_id,
                        tank_name=ZONE_NAME.get(z_id, z_id),
                        expected_s=limit_s,
                        actual_s=round(actual_s, 1) if actual_s is not None else None,
                        delay_s=delay_s,
                        status=st_label,
                        date=(v_in.date().isoformat() if v_in else d_key),
                    )
                )

    for b in batches:
        seen_basket_ids.add(b.batch_id)
        if b.camera_id:
            camera_counts[b.camera_id] += 1
        eff = _effective_status(b)
        v_list = [(v.zone_id, v.entry_at, v.exit_at, v.duration_s, False) for v in b.visits]
        _process_basket_record(
            b.batch_id, b.group_id or "", _when(b), eff == "COMPLETED", b.total_duration_s, v_list
        )

    for gb in gb_rows:
        if gb.basket_id in seen_basket_ids:
            continue
        gvs = gb_visits_map.get(gb.id, [])
        needs_rev = gb.tracking_status in {"IDENTITY_HOLD", "LIFO_HOLD"} or bool(gb.review_required)
        v_list = [(v.zone_id, v.entry_at, v.exit_at, v.duration_s, needs_rev) for v in gvs]
        tot_dur = None
        if gb.status == "COMPLETED":
            durs_sum = [
                (v.duration_s if v.duration_s is not None else max(0.0, (v.exit_at - v.entry_at).total_seconds()))
                for v in gvs if v.entry_at and v.exit_at
            ]
            tot_dur = round(sum(durs_sum), 1) if durs_sum else None
        _process_basket_record(
            gb.basket_id, gb.batch_id or "", gb.first_seen_at, gb.status == "COMPLETED", tot_dur, v_list
        )

    tank_performance = [
        dict(
            zone_id=d["zone_id"],
            tank_name=f"{d['zone_id']} – {d['tank_name']}",
            total_visits=d["total_visits"],
            completed_visits=d["completed_visits"],
            incomplete_visits=d["incomplete_visits"],
            avg_dwell_s=round(d["total_s"] / d["completed_visits"], 1) if d["completed_visits"] else None,
            min_dwell_s=round(d["min_s"], 1) if d["min_s"] is not None else None,
            max_dwell_s=round(d["max_s"], 1) if d["max_s"] is not None else None,
            total_occupied_s=round(d["total_s"], 1) if d["completed_visits"] else 0.0,
            delayed_visits=d["delayed_visits"],
        )
        for _, d in sorted(tank_acc.items())
    ]

    all_shift_names = sorted(set(shift_basket_stats.keys()) | set(shift_log_stats.keys()))
    shift_summary = []
    for sn in all_shift_names:
        sb = shift_basket_stats.get(sn, dict(batches=set(), baskets=0, completed=0, incomplete=0))
        sl = shift_log_stats.get(sn)
        shift_summary.append(
            dict(
                shift=sn,
                total_batches=len(sb["batches"]) or (sl["batches"] if sl else 0),
                total_baskets=sb["baskets"],
                planned_qty=round(sl["planned_qty"], 2) if (sl and sl["planned_qty"]) else None,
                production_qty=round(sl["prod_qty"], 2) if (sl and sl["any_prod"]) else None,
                completed_baskets=sb["completed"],
                incomplete_baskets=sb["incomplete"],
                running_time_hrs=round(sl["run_hrs"], 2) if (sl and sl["any_run"]) else None,
                idle_time_hrs=round(sl["idle_hrs"], 2) if (sl and sl["any_idle"]) else None,
            )
        )

    batch_report = [
        dict(
            batch_id=ba["batch_id"],
            production_date=ba["production_date"],
            shift=ba["shift"],
            part_no=ba["part_no"],
            part_name=ba["part_name"],
            planned_qty=ba["planned_qty"],
            production_qty=ba["production_qty"],
            basket_count=len(ba["baskets"]),
            process_status="DELAYED" if ba["delayed"] else "NORMAL",
            completion_status="COMPLETED" if (ba["baskets"] and ba["completed_count"] == len(ba["baskets"])) else "INCOMPLETE",
        )
        for ba in sorted(batch_acc.values(), key=lambda x: (x["production_date"], x["batch_id"]))
    ]

    trend = [
        dict(
            period=k,
            production_qty=round(v["production_qty"], 2) if v["production_qty"] > 0 else 0,
            batches=len(v["batches"]),
            baskets=v["baskets"],
            completed=v["completed"],
        )
        for k, v in sorted(trend_map.items())
    ]

    # AI Monitoring reports (kept strictly separate from confirmed production totals)
    identity_hold_count = sum(1 for gb in gb_rows if gb.tracking_status == "IDENTITY_HOLD")
    lifo_hold_count = sum(1 for gb in gb_rows if gb.tracking_status == "LIFO_HOLD")
    review_required_count = sum(1 for gb in gb_rows if gb.review_required)
    ambiguous_history = [
        dict(
            kind=a.kind,
            message=a.message,
            zone_id=a.zone_id or "—",
            occurred_at=a.occurred_at.isoformat(sep=" ", timespec="seconds") if a.occurred_at else "—",
        )
        for a in anomalies
        if any(tok in (a.kind or "").upper() for tok in ("AMBIGUOUS", "IDENTITY", "HOLD"))
    ]
    transition_rejections = [
        dict(
            kind=a.kind,
            message=a.message,
            zone_id=a.zone_id or "—",
            occurred_at=a.occurred_at.isoformat(sep=" ", timespec="seconds") if a.occurred_at else "—",
        )
        for a in anomalies
        if any(tok in (a.kind or "").upper() for tok in ("TRANSITION", "ROUTE", "SEQUENCE", "REJECT"))
    ]
    camera_summary = [dict(camera_id=cid, detections=cnt) for cid, cnt in sorted(camera_counts.items())]

    best_day = None
    prod_days = [t for t in trend if t["production_qty"] > 0]
    if prod_days:
        top = max(prod_days, key=lambda x: x["production_qty"])
        best_day = dict(date=top["period"], production_qty=top["production_qty"])

    completion_pct = round(100.0 * completed_baskets / total_baskets, 1) if total_baskets > 0 else None
    pending_total = (
        max(0.0, round(total_planned_qty - total_prod_qty, 2))
        if (any_planned_qty and any_prod_qty)
        else None
    )

    is_future = frm > date.today()
    has_records = bool(total_baskets > 0 or log_rows_count > 0 or anomalies)
    return dict(
        company="ROOTS CAST PRIVATE LTD., COIMBATORE",
        title="IMPREGNATION PRODUCTION REPORT",
        period=period,
        date_from=frm.isoformat(),
        date_to=to.isoformat(),
        generated_at=datetime.now().strftime("%d-%m-%Y %H:%M:%S"),
        is_future=is_future,
        has_records=has_records,
        kpis=dict(
            total_batches=len(all_batch_ids) if all_batch_ids else (log_rows_count if log_rows_count else 0),
            total_baskets=total_baskets,
            total_planned_qty=round(total_planned_qty, 2) if any_planned_qty else None,
            total_production_qty=round(total_prod_qty, 2) if any_prod_qty else None,
            completed_baskets=completed_baskets,
            incomplete_baskets=incomplete_baskets,
            completion_pct=completion_pct,
            total_running_time_hrs=round(total_running_hrs, 2) if any_running_hrs else None,
            total_idle_time_hrs=round(total_idle_hrs, 2) if any_idle_hrs else None,
            delayed_baskets=len(delayed_basket_ids),
            avg_completed_duration_s=round(sum(completed_durs) / len(completed_durs), 1) if completed_durs else None,
            best_production_day=best_day,
        ),
        product_summary=product_summary,
        batch_report=batch_report,
        tank_performance=tank_performance,
        basket_movement=movement_rows,
        shift_summary=shift_summary,
        process_delays=delay_rows,
        trend=trend,
        maintenance=dict(
            breakdowns=breakdowns,
            idle_records=idle_records,
            water_maintenance=water_maintenance,
        ),
        quality=dict(
            summary=dict(
                planned_qty=round(total_planned_qty, 2) if any_planned_qty else None,
                production_qty=round(total_prod_qty, 2) if any_prod_qty else None,
                pending_qty=pending_total,
                air_cleaning_qty=round(total_air_clean_qty, 2) if any_air_clean_qty else None,
                blue_mark_qty=round(total_blue_mark_qty, 2) if any_blue_mark_qty else None,
                inspection_qty=round(total_inspection_qty, 2) if any_inspection_qty else None,
                rework_qty=round(total_rework_qty, 2) if any_rework_qty else None,
            ),
            rows=quality_rows,
        ),
        ai_monitoring=dict(
            identity_hold_count=identity_hold_count,
            lifo_hold_count=lifo_hold_count,
            review_required_count=review_required_count,
            ambiguous_history=ambiguous_history,
            transition_rejections=transition_rejections,
            camera_summary=camera_summary,
        ),
    )


@router.get("/full")
def full_report(
    date_from: date | None = None,
    date_to: date | None = None,
    period: str = Query("daily"),
    part_q: str | None = None,
    search_id: str | None = None,
    batch_id: str | None = None,
    basket_id: str | None = None,
    zone: str | None = None,
    shift: str | None = None,
    status: str | None = None,
):
    return build_full_report(date_from, date_to, period, part_q, search_id, batch_id, basket_id, zone, shift, status)


@router.get("/export.xlsx")
def export_xlsx(
    date_from: date | None = None,
    date_to: date | None = None,
    period: str = Query("daily"),
    part_q: str | None = None,
    search_id: str | None = None,
    batch_id: str | None = None,
    basket_id: str | None = None,
    zone: str | None = None,
    shift: str | None = None,
    status: str | None = None,
):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    d = build_full_report(date_from, date_to, period, part_q, search_id, batch_id, basket_id, zone, shift, status)
    wb = Workbook()
    head_fill = PatternFill("solid", fgColor="171717")
    head_font = Font(bold=True, color="FFFFFF")

    def write_sheet(ws, headers, rows):
        ws.append([d["company"]])
        ws.append([f"{d['title']} ({d['period'].upper()}: {d['date_from']} to {d['date_to']})"])
        ws.append([f"Generated: {d['generated_at']}"])
        ws.append([])
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=5, column=col_idx)
            c.fill = head_fill
            c.font = head_font
        for row in rows:
            ws.append([_safe(v) for v in row])

    k = d["kpis"]
    ws1 = wb.active
    ws1.title = "Summary"
    write_sheet(ws1, ["Metric", "Value"], [
        ["Total Batches", k["total_batches"]],
        ["Total Baskets", k["total_baskets"]],
        ["Total Production Quantity", k["total_production_qty"] if k["total_production_qty"] is not None else "—"],
        ["Completed Baskets", k["completed_baskets"]],
        ["Incomplete Baskets", k["incomplete_baskets"]],
        ["Total Running Time (hrs)", k["total_running_time_hrs"] if k["total_running_time_hrs"] is not None else "—"],
        ["Total Idle Time (hrs)", k["total_idle_time_hrs"] if k["total_idle_time_hrs"] is not None else "—"],
        ["Delayed Baskets", k["delayed_baskets"]],
        ["Average Completed Duration", _fmt(k["avg_completed_duration_s"])],
    ])
    write_sheet(wb.create_sheet("Period Production"),
                ["Period Date", "Production Qty", "Batches", "Baskets", "Completed"],
                [[t["period"], t["production_qty"], t["batches"], t["baskets"], t["completed"]] for t in d["trend"]])
    write_sheet(wb.create_sheet("Product-wise Production"),
                ["S.No", "Part Number", "Part Name", "Total Planned Qty", "Total Production Qty", "Completed Qty", "Pending Qty", "Batch Count", "Production Date"],
                [[p["s_no"], p["part_no"], p["part_name"], p["total_planned_qty"], p["total_production_qty"], p["completed_qty"], p["pending_qty"], p["batch_count"], p["production_date"]] for p in d["product_summary"]])
    write_sheet(wb.create_sheet("Batch-wise Report"),
                ["Batch ID", "Production Date", "Shift", "Part Number", "Part Name", "Planned Qty", "Production Qty", "Basket Count", "Process Status", "Completion Status"],
                [[b["batch_id"], b["production_date"], b["shift"], b["part_no"], b["part_name"], b["planned_qty"], b["production_qty"], b["basket_count"], b["process_status"], b["completion_status"]] for b in d["batch_report"]])
    write_sheet(wb.create_sheet("Tank Performance"),
                ["Tank Name", "Total Visits", "Completed Visits", "Incomplete Visits", "Avg Dwell", "Min Dwell", "Max Dwell", "Total Occupied", "Delayed Visits"],
                [[t["tank_name"], t["total_visits"], t["completed_visits"], t["incomplete_visits"], _fmt(t["avg_dwell_s"]), _fmt(t["min_dwell_s"]), _fmt(t["max_dwell_s"]), _fmt(t["total_occupied_s"]), t["delayed_visits"]] for t in d["tank_performance"]])
    write_sheet(wb.create_sheet("Basket Movement"),
                ["Basket ID", "Batch ID", "Part Number", "Entry Tank", "Exit Tank", "Entry Timestamp", "Exit Timestamp", "Duration", "Sequence", "Status"],
                [[m["basket_id"], m["batch_id"], m["part_no"], m["entry_tank"], m["exit_tank"], m["entry_at"], m["exit_at"], _fmt(m["duration_s"]), m["sequence"], m["status"]] for m in d["basket_movement"]])
    write_sheet(wb.create_sheet("Shift Production"),
                ["Shift", "Total Batches", "Total Baskets", "Planned Qty", "Production Qty", "Completed Baskets", "Incomplete Baskets", "Running Time (hrs)", "Idle Time (hrs)"],
                [[s["shift"], s["total_batches"], s["total_baskets"], s["planned_qty"], s["production_qty"], s["completed_baskets"], s["incomplete_baskets"], s["running_time_hrs"], s["idle_time_hrs"]] for s in d["shift_summary"]])
    maint = d["maintenance"]
    maint_rows = (
        [[b["event"], b["date"], b["shift"], b["start_time"], b["end_time"], b["duration_min"], b["reason"]] for b in maint["breakdowns"]]
        + [["Idle Time", i["date"], i["shift"], "—", "—", i["idle_time_hrs"], i["reason"]] for i in maint["idle_records"]]
        + [["Water Change / Chiller", w["date"], w["shift"], w["cold_change_from"], w["cold_change_to"], w["chiller_temp"], f"Hot: {w['hot_change_from']}–{w['hot_change_to']}"] for w in maint["water_maintenance"]]
    )
    write_sheet(wb.create_sheet("Maintenance"),
                ["Type", "Date", "Shift", "From / Cold From", "To / Cold To", "Duration / Hrs / Chiller", "Reason / Hot Change"],
                maint_rows)
    qs = d["quality"]["summary"]
    write_sheet(wb.create_sheet("Quality"),
                ["Planned Qty", "Production Qty", "Pending Qty", "Air Cleaning Qty", "Blue Mark Qty", "Inspection Qty", "Recorded Rework Qty"],
                [[qs["planned_qty"], qs["production_qty"], qs["pending_qty"], qs["air_cleaning_qty"], qs["blue_mark_qty"], qs["inspection_qty"], qs["rework_qty"]]])
    ai = d["ai_monitoring"]
    ai_rows = (
        [["Summary", "Identity Hold Count", ai["identity_hold_count"], "—", "—"],
         ["Summary", "LIFO Hold Count", ai["lifo_hold_count"], "—", "—"],
         ["Summary", "Review Required Count", ai["review_required_count"], "—", "—"]]
        + [["Ambiguous / Identity", a["kind"], a["message"], a["zone_id"], a["occurred_at"]] for a in ai["ambiguous_history"]]
        + [["Transition Rejection", a["kind"], a["message"], a["zone_id"], a["occurred_at"]] for a in ai["transition_rejections"]]
        + [["Camera Detection", c["camera_id"], c["detections"], "—", "—"] for c in ai["camera_summary"]]
    )
    write_sheet(wb.create_sheet("AI Monitoring"),
                ["Category", "Kind / Metric", "Detail / Count", "Zone", "Occurred At"],
                ai_rows)

    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="rcpl_report_{d["period"]}_{d["date_from"]}_{d["date_to"]}.xlsx"'},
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
def export_csv(
    date_from: date | None = None,
    date_to: date | None = None,
    shift_id: int | None = None,
    period: str = Query("daily"),
    part_q: str | None = None,
    search_id: str | None = None,
    batch_id: str | None = None,
    basket_id: str | None = None,
    zone: str | None = None,
    shift: str | None = None,
    status: str | None = None,
):
    d = build_full_report(date_from, date_to, period, part_q, search_id, batch_id, basket_id, zone, shift, status)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([d["company"]])
    w.writerow([f"{d['title']} ({d['period'].upper()}: {d['date_from']} to {d['date_to']})"])
    w.writerow([f"Generated: {d['generated_at']}"])
    w.writerow([])
    w.writerow(["Batch ID", "Production Date", "Shift", "Part Number", "Part Name", "Planned Qty", "Production Qty", "Basket Count", "Process Status", "Completion Status"])
    for b in d["batch_report"]:
        w.writerow([_safe(b[c]) for c in ["batch_id", "production_date", "shift", "part_no", "part_name", "planned_qty", "production_qty", "basket_count", "process_status", "completion_status"]])
    w.writerow([])
    w.writerow(["Tank Performance"])
    w.writerow(["Tank Name", "Total Visits", "Completed Visits", "Incomplete Visits", "Avg Dwell", "Min Dwell", "Max Dwell", "Total Occupied", "Delayed Visits"])
    for t in d["tank_performance"]:
        w.writerow([_safe(t["tank_name"]), t["total_visits"], t["completed_visits"], t["incomplete_visits"], _fmt(t["avg_dwell_s"]), _fmt(t["min_dwell_s"]), _fmt(t["max_dwell_s"]), _fmt(t["total_occupied_s"]), t["delayed_visits"]])
    return Response(
        buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="rcpl_report_{d["period"]}_{d["date_from"]}_{d["date_to"]}.csv"'},
    )


def _fmt(sec):
    if sec is None:
        return "-"
    s = int(round(sec))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


@router.get("/export.pdf")
def export_pdf(
    date_from: date | None = None,
    date_to: date | None = None,
    shift_id: int | None = None,
    granularity: str = "day",
    period: str = Query("daily"),
    part_q: str | None = None,
    search_id: str | None = None,
    batch_id: str | None = None,
    basket_id: str | None = None,
    zone: str | None = None,
    shift: str | None = None,
    status: str | None = None,
):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    d = build_full_report(date_from, date_to, period, part_q, search_id, batch_id, basket_id, zone, shift, status)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    st = getSampleStyleSheet()

    def table(head, rows):
        t = Table([head] + rows, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#171717")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ]))
        return t

    k = d["kpis"]
    story = [
        Paragraph(d["company"], st["Title"]),
        Paragraph(f"{d['title']} — {d['period'].upper()} ({d['date_from']} to {d['date_to']}) | Generated: {d['generated_at']}", st["Normal"]),
        Spacer(1, 8),
        table(
            ["Total Batches", "Total Baskets", "Production Qty", "Completed", "Incomplete", "Running (hrs)", "Idle (hrs)", "Delayed"],
            [[k["total_batches"], k["total_baskets"], k["total_production_qty"] if k["total_production_qty"] is not None else "—",
              k["completed_baskets"], k["incomplete_baskets"], k["total_running_time_hrs"] if k["total_running_time_hrs"] is not None else "—",
              k["total_idle_time_hrs"] if k["total_idle_time_hrs"] is not None else "—", k["delayed_baskets"]]],
        ),
        Spacer(1, 8), Paragraph("Product-wise Production Summary", st["Heading3"]),
        table(
            ["S.No", "Part No", "Part Name", "Planned", "Production", "Completed", "Pending", "Batches", "Date"],
            [[p["s_no"], p["part_no"], p["part_name"], p["total_planned_qty"] if p["total_planned_qty"] is not None else "—",
              p["total_production_qty"] if p["total_production_qty"] is not None else "—",
              p["completed_qty"] if p["completed_qty"] is not None else "—",
              p["pending_qty"] if p["pending_qty"] is not None else "—", p["batch_count"], p["production_date"]]
             for p in d["product_summary"]] or [["—", "No records", "—", "—", "—", "—", "—", 0, "—"]],
        ),
        Spacer(1, 8), Paragraph("Batch-wise Report", st["Heading3"]),
        table(
            ["Batch ID", "Date", "Shift", "Part No", "Part Name", "Planned", "Prod Qty", "Baskets", "Process", "Completion"],
            [[b["batch_id"], b["production_date"], b["shift"], b["part_no"], b["part_name"],
              b["planned_qty"] if b["planned_qty"] is not None else "—",
              b["production_qty"] if b["production_qty"] is not None else "—",
              b["basket_count"], b["process_status"], b["completion_status"]]
             for b in d["batch_report"]] or [["—", "—", "—", "—", "No records", "—", "—", 0, "—", "—"]],
        ),
        Spacer(1, 8), Paragraph("Tank Performance Report", st["Heading3"]),
        table(
            ["Tank", "Total Visits", "Completed", "Incomplete", "Avg Dwell", "Min", "Max", "Occupied", "Delayed"],
            [[t["tank_name"], t["total_visits"], t["completed_visits"], t["incomplete_visits"],
              _fmt(t["avg_dwell_s"]), _fmt(t["min_dwell_s"]), _fmt(t["max_dwell_s"]), _fmt(t["total_occupied_s"]), t["delayed_visits"]]
             for t in d["tank_performance"]],
        ),
        Spacer(1, 8), Paragraph("Shift Production Summary", st["Heading3"]),
        table(
            ["Shift", "Batches", "Baskets", "Planned", "Prod Qty", "Completed", "Incomplete", "Run (hrs)", "Idle (hrs)"],
            [[s["shift"], s["total_batches"], s["total_baskets"],
              s["planned_qty"] if s["planned_qty"] is not None else "—",
              s["production_qty"] if s["production_qty"] is not None else "—",
              s["completed_baskets"], s["incomplete_baskets"],
              s["running_time_hrs"] if s["running_time_hrs"] is not None else "—",
              s["idle_time_hrs"] if s["idle_time_hrs"] is not None else "—"]
             for s in d["shift_summary"]] or [["Unconfigured", 0, 0, "—", "—", 0, 0, "—", "—"]],
        ),
        Spacer(1, 8), Paragraph("Process Delay & Exception Report", st["Heading3"]),
        table(
            ["Basket ID", "Batch ID", "Part No", "Tank", "Expected", "Actual", "Delay", "Status", "Date"],
            [[r["basket_id"], r["batch_id"], r["part_no"], r["tank_name"],
              _fmt(r["expected_s"]), _fmt(r["actual_s"]), _fmt(r["delay_s"]), r["status"], r["date"]]
             for r in d["process_delays"][:100]] or [["—", "—", "—", "No records", "—", "—", "—", "—", "—"]],
        ),
    ]
    doc.build(story)
    return Response(
        buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="rcpl_report_{d["period"]}_{d["date_from"]}_{d["date_to"]}.pdf"'},
    )
