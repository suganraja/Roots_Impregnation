"""Master Dashboard API V2: aggregated real-time overview, previous-period KPI comparisons,
shift & production analytics, Excel export, cleaning verification workflow, alert lifecycle,
and production targets."""
from __future__ import annotations

import calendar
import logging
import time as pytime
from collections import defaultdict
from datetime import date, datetime, timedelta
from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .auth import get_current_user, require_roles
from .shifts import shift_of
from ..core.time_utils import format_datetime, format_time, utc_now
from ..database.global_live_models import (
    BasketImageEvidence,
    GlobalBasket,
    GlobalBasketEvent,
    GlobalLiveBatch,
    GlobalZoneVisit,
    TankWaterConfig,
    TankWaterCycle,
)
from ..database.models import AuditLog, Batch, Camera
from ..database.models_ext import AlertLifecycle, CleaningVerification, ProductionTarget, Shift
from ..database.session import session_scope
from ..detection import detector
from ..services.global_live_runtime import global_live_runtime
from ..services.process_rules import get_duration_limits, limit_state
from ..services.water_monitoring_service import WATER_MONITORED_ZONES, get_water_status
from ..zones.store import CAMERA_ZONE_MAP, ZONE_TEMPLATES

_log = logging.getLogger("roots_impregnation.master_dashboard")
_ZONE_CAMERA_MAP = {zid: cid for cid, zids in CAMERA_ZONE_MAP.items() for zid in zids}

router = APIRouter(
    prefix="/api/master-dashboard",
    tags=["master-dashboard"],
    dependencies=[Depends(get_current_user)],
)

ZONE_META = {t["zone_id"]: t for t in ZONE_TEMPLATES}
CLEANING_STEPS = ("drain", "wash", "wash_evidence", "rinse", "refill", "operator_verify", "supervisor_approve")


def _resolve_range(
    range_key: str,
    date_from: date | None,
    date_to: date | None,
) -> tuple[datetime, datetime, datetime, datetime, date, date, str]:
    today = date.today()
    key = (range_key or "today").strip().lower()
    if key == "custom":
        to_d = date_to or today
        frm_d = date_from or (to_d - timedelta(days=6))
    elif key == "yesterday":
        to_d = today - timedelta(days=1)
        frm_d = to_d
    elif key in ("7d", "7days", "week"):
        key = "7d"
        to_d = today
        frm_d = today - timedelta(days=6)
    elif key in ("30d", "last_30_days"):
        key = "30d"
        to_d = today
        frm_d = today - timedelta(days=29)
    elif key in ("this_month", "month"):
        key = "this_month"
        to_d = today
        frm_d = today.replace(day=1)
    elif key == "prev_month":
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        frm_d = last_prev.replace(day=1)
        to_d = last_prev
    else:
        key = "today"
        to_d = today
        frm_d = today

    if frm_d > to_d:
        raise HTTPException(status_code=422, detail="date_from must be on or before date_to")
    if (to_d - frm_d).days > 366:
        raise HTTPException(status_code=422, detail="Date range cannot exceed 366 days")

    span_days = (to_d - frm_d).days + 1
    prev_to_d = frm_d - timedelta(days=1)
    prev_frm_d = prev_to_d - timedelta(days=span_days - 1)

    start_dt = datetime.combine(frm_d, datetime.min.time())
    end_dt = datetime.combine(to_d + timedelta(days=1), datetime.min.time())
    prev_start_dt = datetime.combine(prev_frm_d, datetime.min.time())
    prev_end_dt = datetime.combine(prev_to_d + timedelta(days=1), datetime.min.time())
    return start_dt, end_dt, prev_start_dt, prev_end_dt, frm_d, to_d, key


def _pct_delta(cur: float | int | None, prev: float | int | None) -> float | None:
    if cur is None or prev is None:
        return None
    if prev == 0:
        return 100.0 if cur > 0 else 0.0
    return round(((cur - prev) / prev) * 100.0, 1)


def _serialize_cleaning(row: CleaningVerification) -> dict:
    return {
        "id": row.id,
        "zone_id": row.zone_id,
        "tank_name": row.tank_name,
        "cycle_id": row.cycle_id,
        "drain_done": bool(row.drain_done),
        "wash_done": bool(row.wash_done),
        "wash_evidence_note": row.wash_evidence_note or "",
        "rinse_done": bool(row.rinse_done),
        "refill_done": bool(row.refill_done),
        "operator_verified_by": row.operator_verified_by or "",
        "operator_verified_at": format_datetime(row.operator_verified_at) if row.operator_verified_at else None,
        "supervisor_approved_by": row.supervisor_approved_by or "",
        "supervisor_approved_at": format_datetime(row.supervisor_approved_at) if row.supervisor_approved_at else None,
        "status": row.status,
        "notes": row.notes or "",
        "updated_at": format_datetime(row.updated_at) if row.updated_at else None,
    }


def _ensure_cleaning_rows(db) -> list[CleaningVerification]:
    rows = db.execute(
        select(CleaningVerification)
        .where(CleaningVerification.zone_id.in_(WATER_MONITORED_ZONES))
        .order_by(CleaningVerification.zone_id.asc())
    ).scalars().all()
    existing_zones = {r.zone_id for r in rows}
    created = False
    for zid in WATER_MONITORED_ZONES:
        if zid not in existing_zones:
            meta = ZONE_META.get(zid, {})
            row = CleaningVerification(
                zone_id=zid,
                tank_name=meta.get("name", zid),
                status="PENDING",
            )
            db.add(row)
            created = True
    if created:
        db.flush()
        rows = db.execute(
            select(CleaningVerification)
            .where(CleaningVerification.zone_id.in_(WATER_MONITORED_ZONES))
            .order_by(CleaningVerification.zone_id.asc())
        ).scalars().all()
    return rows


def _collect_live_alerts(db, water_items: list[dict] | None = None) -> list[dict]:
    raw_alerts: list[dict] = []
    for cam in global_live_runtime.snapshot():
        if cam.get("status") in {"DISCONNECTED", "ERROR"}:
            cid = cam.get("camera_id") or "CAM"
            raw_alerts.append({
                "alert_key": f"CAMERA_OFFLINE:{cid}",
                "alert_type": "CAMERA_OFFLINE",
                "severity": "CRITICAL" if cam.get("status") == "ERROR" else "WARNING",
                "zone_id": None,
                "camera_id": cid,
                "basket_id": None,
                "message": f"{cid} is {cam.get('status')}",
                "occurred_at": format_datetime(cam["last_frame_at"]) if cam.get("last_frame_at") else None,
            })

    for item in (water_items if water_items is not None else get_water_status(db)):
        zid = item["zone_id"]
        if item["state"] in {"REPLACEMENT_DUE", "OVERDUE"}:
            sev = "CRITICAL" if item["state"] == "OVERDUE" else "WARNING"
            atype = "WATER_OVERDUE" if item["state"] == "OVERDUE" else "WATER_REPLACEMENT_DUE"
            raw_alerts.append({
                "alert_key": f"{atype}:{zid}",
                "alert_type": atype,
                "severity": sev,
                "zone_id": zid,
                "camera_id": item["camera_id"],
                "basket_id": None,
                "message": f"{item['tank_name']} ({zid}) water replacement {item['state'].replace('_', ' ').lower()}",
                "occurred_at": format_datetime(item["cycle_started_at"]) if item.get("cycle_started_at") else None,
            })

    ev_failures = db.execute(
        select(BasketImageEvidence)
        .where(BasketImageEvidence.capture_status.in_(("STORAGE_ERROR", "MISSING_FRAME")))
        .order_by(BasketImageEvidence.captured_at.desc())
        .limit(10)
    ).scalars().all()
    for ev in ev_failures:
        raw_alerts.append({
            "alert_key": f"IMAGE_CAPTURE_FAILED:{ev.id}",
            "alert_type": "IMAGE_CAPTURE_FAILED",
            "severity": "WARNING",
            "zone_id": ev.zone_id,
            "camera_id": ev.camera_id,
            "basket_id": ev.basket_id,
            "message": f"Evidence capture {ev.capture_status} for {ev.basket_id} at {ev.zone_id}",
            "occurred_at": format_datetime(ev.captured_at) if ev.captured_at else None,
        })

    keys = [a["alert_key"] for a in raw_alerts]
    lifecycle_map: dict[str, AlertLifecycle] = {}
    if keys:
        rows = db.execute(
            select(AlertLifecycle).where(AlertLifecycle.alert_key.in_(keys))
        ).scalars().all()
        lifecycle_map = {r.alert_key: r for r in rows}

    merged: list[dict] = []
    for item in raw_alerts:
        lc = lifecycle_map.get(item["alert_key"])
        merged.append({
            **item,
            "status": lc.status if lc else "ACTIVE",
            "assigned_owner": lc.assigned_owner if lc else "",
            "acknowledged_by": lc.acknowledged_by if lc else "",
            "acknowledged_at": format_datetime(lc.acknowledged_at) if lc and lc.acknowledged_at else None,
            "resolved_by": lc.resolved_by if lc else "",
            "resolved_at": format_datetime(lc.resolved_at) if lc and lc.resolved_at else None,
            "escalated_by": lc.escalated_by if lc else "",
            "escalated_at": format_datetime(lc.escalated_at) if lc and lc.escalated_at else None,
            "escalation_reason": lc.escalation_reason if lc else "",
        })
    return merged


def _build_overview(range_param: str, date_from: date | None, date_to: date | None) -> dict:
    start_dt, end_dt, prev_start_dt, prev_end_dt, frm_d, to_d, range_key = _resolve_range(
        range_param, date_from, date_to
    )

    with session_scope() as db:
        target_key = "7d" if range_key == "7d" else ("month" if range_key in ("30d", "this_month", "prev_month") else "today")
        target_row = db.get(ProductionTarget, target_key)
        target_baskets = target_row.target_baskets if target_row else 40
        target_cycle_s = target_row.target_cycle_time_s if target_row else 900

        baskets = db.execute(
            select(GlobalBasket)
            .where(GlobalBasket.first_seen_at >= start_dt, GlobalBasket.first_seen_at < end_dt)
            .order_by(GlobalBasket.last_seen_at.desc())
        ).scalars().all()
        prev_baskets = db.execute(
            select(GlobalBasket)
            .where(GlobalBasket.first_seen_at >= prev_start_dt, GlobalBasket.first_seen_at < prev_end_dt)
        ).scalars().all()

        legacy_batches = db.execute(
            select(Batch)
            .where(
                func.coalesce(Batch.process_start_at, Batch.first_detected_at) >= start_dt,
                func.coalesce(Batch.process_start_at, Batch.first_detected_at) < end_dt,
            )
        ).scalars().all()
        prev_legacy = db.execute(
            select(Batch)
            .where(
                func.coalesce(Batch.process_start_at, Batch.first_detected_at) >= prev_start_dt,
                func.coalesce(Batch.process_start_at, Batch.first_detected_at) < prev_end_dt,
            )
        ).scalars().all()

        # Batch counts (current & previous period)
        total_batches = db.scalar(
            select(func.count()).select_from(GlobalLiveBatch)
            .where(GlobalLiveBatch.created_at >= start_dt, GlobalLiveBatch.created_at < end_dt)
        ) or 0
        prev_total_batches = db.scalar(
            select(func.count()).select_from(GlobalLiveBatch)
            .where(GlobalLiveBatch.created_at >= prev_start_dt, GlobalLiveBatch.created_at < prev_end_dt)
        ) or 0
        if total_batches == 0 and len(legacy_batches) > 0:
            total_batches = len({b.group_id or b.id for b in legacy_batches})
            prev_total_batches = len({b.group_id or b.id for b in prev_legacy})

        use_global = len(baskets) > 0 or len(legacy_batches) == 0
        total_baskets = len(baskets) if use_global else len(legacy_batches)
        completed_baskets = (
            sum(1 for b in baskets if b.status == "COMPLETED")
            if use_global
            else sum(1 for b in legacy_batches if b.status == "COMPLETED")
        )
        active_baskets = (
            sum(1 for b in baskets if b.status == "ACTIVE")
            if use_global
            else sum(1 for b in legacy_batches if b.status == "ACTIVE")
        )

        prev_total = len(prev_baskets) if prev_baskets else len(prev_legacy)
        prev_completed = (
            sum(1 for b in prev_baskets if b.status == "COMPLETED")
            if prev_baskets
            else sum(1 for b in prev_legacy if b.status == "COMPLETED")
        )

        durations: list[float] = []
        if use_global:
            for b in baskets:
                if b.completed_at and b.first_seen_at:
                    durations.append(max(0.0, (b.completed_at - b.first_seen_at).total_seconds()))
        else:
            for b in legacy_batches:
                if b.total_duration_s is not None:
                    durations.append(float(b.total_duration_s))
        avg_cycle_s = round(sum(durations) / len(durations), 1) if durations else None

        prev_durations: list[float] = []
        if prev_baskets:
            for b in prev_baskets:
                if b.completed_at and b.first_seen_at:
                    prev_durations.append(max(0.0, (b.completed_at - b.first_seen_at).total_seconds()))
        else:
            for b in prev_legacy:
                if b.total_duration_s is not None:
                    prev_durations.append(float(b.total_duration_s))
        prev_avg_cycle_s = round(sum(prev_durations) / len(prev_durations), 1) if prev_durations else None

        efficiency_pct = round((completed_baskets / total_baskets) * 100, 1) if total_baskets else None

        # Camera health from runtime + DB
        db_cams = db.execute(select(Camera).order_by(Camera.id.asc())).scalars().all()
        runtime_cams = {c.get("camera_id"): c for c in global_live_runtime.snapshot()}
        camera_health: list[dict] = []
        seen_cam_ids: set[str] = set()
        for cam in db_cams:
            rt = runtime_cams.get(cam.id, {})
            status = str(rt.get("status") or cam.last_test_status or "OFFLINE").upper()
            online = status in {"CONNECTED", "ONLINE", "STREAMING"}
            camera_health.append({
                "camera_id": cam.id,
                "name": cam.name or cam.id,
                "zone_hint": "",
                "status": status,
                "online": online,
                "camera_fps": rt.get("camera_fps"),
                "inference_fps": rt.get("inference_fps"),
                "inference_latency_ms": rt.get("inference_latency_ms"),
                "error_count": rt.get("error_count", 0),
                "last_frame_at": format_datetime(rt["last_frame_at"]) if rt.get("last_frame_at") else None,
            })
            seen_cam_ids.add(cam.id)
        for cid, rt in sorted(runtime_cams.items()):
            if cid in seen_cam_ids:
                continue
            status = str(rt.get("status") or "OFFLINE").upper()
            camera_health.append({
                "camera_id": cid,
                "name": cid,
                "zone_hint": "",
                "status": status,
                "online": status in {"CONNECTED", "ONLINE", "STREAMING"},
                "camera_fps": rt.get("camera_fps"),
                "inference_fps": rt.get("inference_fps"),
                "inference_latency_ms": rt.get("inference_latency_ms"),
                "error_count": rt.get("error_count", 0),
                "last_frame_at": format_datetime(rt["last_frame_at"]) if rt.get("last_frame_at") else None,
            })

        cameras_total = len(camera_health)
        cameras_online = sum(1 for c in camera_health if c["online"])

        # Tank occupancy (Z1..Z7) from confirmed open GlobalZoneVisit / ACTIVE GlobalBasket
        active_global = db.execute(
            select(GlobalBasket).where(GlobalBasket.status == "ACTIVE")
        ).scalars().all()
        active_basket_map = {gb.id: gb for gb in active_global}
        open_visits = db.execute(
            select(GlobalZoneVisit)
            .where(GlobalZoneVisit.exit_at.is_(None))
            .order_by(GlobalZoneVisit.entry_at.asc(), GlobalZoneVisit.id.asc())
        ).scalars().all()
        now_naive = utc_now().replace(tzinfo=None)
        zone_slots: dict[str, list[dict]] = defaultdict(list)
        seen_slot_baskets: dict[str, set[int]] = defaultdict(set)
        for v in open_visits:
            gb = active_basket_map.get(v.global_basket_id)
            if gb is None:
                continue
            zone_slots[v.zone_id].append({
                "batch_id": gb.batch_id or "PENDING",
                "basket_id": gb.basket_id,
                "camera_id": v.camera_id or _ZONE_CAMERA_MAP.get(v.zone_id),
                "entry_at": format_datetime(v.entry_at) if v.entry_at else None,
                "entry_at_iso": v.entry_at.isoformat() if v.entry_at else None,
                "duration_s": round(max(0.0, (now_naive - v.entry_at.replace(tzinfo=None)).total_seconds()), 1) if v.entry_at else 0.0,
                "visit_no": v.visit_no,
                "status": "OCCUPIED",
            })
            seen_slot_baskets[v.zone_id].add(gb.id)

        occ_counts: dict[str, int] = defaultdict(int)
        for gb in active_global:
            if gb.current_zone:
                occ_counts[gb.current_zone] += 1
                if gb.id not in seen_slot_baskets[gb.current_zone]:
                    zone_slots[gb.current_zone].append({
                        "batch_id": gb.batch_id or "PENDING",
                        "basket_id": gb.basket_id,
                        "camera_id": gb.current_camera_id or _ZONE_CAMERA_MAP.get(gb.current_zone),
                        "entry_at": format_datetime(gb.first_seen_at) if gb.first_seen_at else None,
                        "entry_at_iso": gb.first_seen_at.isoformat() if gb.first_seen_at else None,
                        "duration_s": round(max(0.0, (now_naive - gb.first_seen_at.replace(tzinfo=None)).total_seconds()), 1) if gb.first_seen_at else 0.0,
                        "visit_no": None,
                        "status": "OCCUPIED",
                    })

        latest_zone_events: dict[str, dict] = {}
        ev_candidates = db.execute(
            select(GlobalBasketEvent, GlobalBasket.basket_id)
            .join(GlobalBasket, GlobalBasket.id == GlobalBasketEvent.global_basket_id)
            .where(GlobalBasketEvent.event_type.in_(("ZONE_ENTER", "ZONE_EXIT")))
            .order_by(GlobalBasketEvent.occurred_at.desc(), GlobalBasketEvent.id.desc())
            .limit(40)
        ).all()
        for ev, b_id in ev_candidates:
            if ev.zone_id and ev.zone_id not in latest_zone_events:
                latest_zone_events[ev.zone_id] = {
                    "event_type": ev.event_type,
                    "basket_id": b_id,
                    "occurred_at": format_datetime(ev.occurred_at) if ev.occurred_at else None,
                }

        range_visits = db.execute(
            select(GlobalZoneVisit)
            .where(GlobalZoneVisit.entry_at >= start_dt, GlobalZoneVisit.entry_at < end_dt)
        ).scalars().all()
        inflow_map: dict[str, int] = defaultdict(int)
        outflow_map: dict[str, int] = defaultdict(int)
        last_upd_map: dict[str, datetime] = {}
        for v in range_visits:
            inflow_map[v.zone_id] += 1
            if v.exit_at:
                outflow_map[v.zone_id] += 1
            ts = v.exit_at or v.entry_at
            if v.zone_id not in last_upd_map or ts > last_upd_map[v.zone_id]:
                last_upd_map[v.zone_id] = ts

        cleaning_objs = _ensure_cleaning_rows(db)
        cleaning_map = {c.zone_id: c.status for c in cleaning_objs}

        tank_occupancy = []
        for zid, meta in ZONE_META.items():
            cap = int(meta.get("capacity", 1) or 1)
            slots = zone_slots.get(zid, [])[:cap]
            occ = max(len(slots), occ_counts.get(zid, 0))
            pct = min(100, round((occ / cap) * 100)) if cap else 0
            tank_occupancy.append({
                "zone_id": zid,
                "name": meta["name"],
                "camera_id": _ZONE_CAMERA_MAP.get(zid),
                "occupancy": occ,
                "capacity": cap,
                "pct": pct,
                "status": "OCCUPIED" if occ > 0 else "IDLE",
                "slots": slots,
                "latest_event": latest_zone_events.get(zid),
                "inflow": inflow_map.get(zid, 0),
                "outflow": outflow_map.get(zid, 0),
                "last_update": format_datetime(last_upd_map[zid]) if zid in last_upd_map else None,
                "cleaning_status": cleaning_map.get(zid, "N/A"),
            })

        # Production overview series
        series_map: dict[str, dict] = {}
        if range_key in ("today", "yesterday"):
            for b in baskets:
                hr = b.first_seen_at.strftime("%H:00")
                row = series_map.setdefault(hr, {"production": 0, "completed": 0})
                row["production"] += 1
                if b.status == "COMPLETED":
                    row["completed"] += 1
            if not use_global:
                for b in legacy_batches:
                    ts = b.process_start_at or b.first_detected_at
                    if ts:
                        hr = ts.strftime("%H:00")
                        row = series_map.setdefault(hr, {"production": 0, "completed": 0})
                        row["production"] += 1
                        if b.status == "COMPLETED":
                            row["completed"] += 1
            production_series = [
                {
                    "label": k,
                    "production": v["production"],
                    "completed": v["completed"],
                    "pending": max(0, v["production"] - v["completed"]),
                    "target": max(1, round(target_baskets / 8)),
                }
                for k, v in sorted(series_map.items())
            ]
        else:
            cur_d = frm_d
            while cur_d <= to_d:
                series_map[cur_d.strftime("%d-%m-%Y")] = {"production": 0, "completed": 0}
                cur_d += timedelta(days=1)
            for b in baskets:
                dkey = format_date_obj(b.first_seen_at.date())
                if dkey in series_map:
                    series_map[dkey]["production"] += 1
                    if b.status == "COMPLETED":
                        series_map[dkey]["completed"] += 1
            if not use_global:
                for b in legacy_batches:
                    ts = b.process_start_at or b.first_detected_at
                    if ts:
                        dkey = format_date_obj(ts.date())
                        if dkey in series_map:
                            series_map[dkey]["production"] += 1
                            if b.status == "COMPLETED":
                                series_map[dkey]["completed"] += 1
            production_series = [
                {
                    "label": k,
                    "production": v["production"],
                    "completed": v["completed"],
                    "pending": max(0, v["production"] - v["completed"]),
                    "target": target_baskets,
                }
                for k, v in series_map.items()
            ]

        # Shift-wise production
        shifts = db.execute(select(Shift).where(Shift.is_active.is_(True))).scalars().all()
        shift_counts: dict[str, dict] = {s.name: {"shift": s.name, "baskets": 0, "completed": 0} for s in shifts}
        for b in baskets:
            sh = shift_of(b.first_seen_at, shifts)
            if sh:
                shift_counts[sh.name]["baskets"] += 1
                if b.status == "COMPLETED":
                    shift_counts[sh.name]["completed"] += 1

        # Last 7 Days Report (detailed)
        last7_end = datetime.combine(date.today() + timedelta(days=1), datetime.min.time())
        last7_start = last7_end - timedelta(days=7)
        last7_baskets = db.execute(
            select(GlobalBasket).where(GlobalBasket.first_seen_at >= last7_start, GlobalBasket.first_seen_at < last7_end)
        ).scalars().all()
        last7_visits = db.execute(
            select(GlobalZoneVisit).where(GlobalZoneVisit.entry_at >= last7_start, GlobalZoneVisit.entry_at < last7_end)
        ).scalars().all()
        day_prod: dict[date, int] = defaultdict(int)
        day_comp: dict[date, int] = defaultdict(int)
        day_visits: dict[date, int] = defaultdict(int)
        for b in last7_baskets:
            d = b.first_seen_at.date()
            day_prod[d] += 1
            if b.status == "COMPLETED":
                day_comp[d] += 1
        for v in last7_visits:
            day_visits[v.entry_at.date()] += 1
        last7_report = []
        for offset in range(6, -1, -1):
            d = date.today() - timedelta(days=offset)
            tot = day_prod.get(d, 0)
            comp = day_comp.get(d, 0)
            pend = max(0, tot - comp)
            ach = round((tot / target_baskets) * 100, 1) if target_baskets else 0.0
            last7_report.append({
                "label": d.strftime("%a"),
                "date": d.strftime("%d-%m-%Y"),
                "production": tot,
                "completed": comp,
                "pending": pend,
                "target": target_baskets,
                "achievement_pct": ach,
                "tank_visits": day_visits.get(d, 0),
            })

        # Active Session
        latest_active = active_global[0] if active_global else None
        active_session = None
        if latest_active:
            visited_zones = db.execute(
                select(GlobalZoneVisit.zone_id)
                .where(GlobalZoneVisit.global_basket_id == latest_active.id)
                .order_by(GlobalZoneVisit.entry_at.asc())
            ).scalars().all()
            now_naive = utc_now().replace(tzinfo=None)
            dur_s = round(max(0.0, (now_naive - latest_active.first_seen_at.replace(tzinfo=None)).total_seconds()), 1)
            active_session = {
                "batch_id": latest_active.batch_id or "PENDING",
                "basket_id": latest_active.basket_id,
                "current_zone": latest_active.current_zone,
                "current_zone_name": ZONE_META.get(latest_active.current_zone, {}).get("name", latest_active.current_zone or ""),
                "start_time": format_time(latest_active.first_seen_at),
                "duration_s": dur_s,
                "visited_zones": list(dict.fromkeys(visited_zones)),
                "status": latest_active.status,
            }

        # Basket Traceability summary (latest 10 baskets, batch-loaded visits)
        recent_baskets = db.execute(
            select(GlobalBasket).order_by(GlobalBasket.last_seen_at.desc()).limit(10)
        ).scalars().all()
        recent_ids = [gb.id for gb in recent_baskets]
        visits_by_basket: dict[int, list[GlobalZoneVisit]] = defaultdict(list)
        if recent_ids:
            all_recent_visits = db.execute(
                select(GlobalZoneVisit)
                .where(GlobalZoneVisit.global_basket_id.in_(recent_ids))
                .order_by(GlobalZoneVisit.entry_at.asc())
            ).scalars().all()
            for v in all_recent_visits:
                visits_by_basket[v.global_basket_id].append(v)

        basket_traceability = []
        for gb in recent_baskets:
            visits = visits_by_basket.get(gb.id, [])
            prev_z = visits[-2].zone_id if len(visits) >= 2 else None
            last_v = visits[-1] if visits else None
            dur_s = round(sum(float(v.duration_s or 0) for v in visits), 1)
            basket_traceability.append({
                "basket_id": gb.basket_id,
                "batch_id": gb.batch_id or "—",
                "current_zone": gb.current_zone or "—",
                "previous_zone": prev_z or "—",
                "entry_at": format_datetime(last_v.entry_at) if last_v and last_v.entry_at else None,
                "exit_at": format_datetime(last_v.exit_at) if last_v and last_v.exit_at else None,
                "duration_s": dur_s,
                "status": gb.status,
                "camera_id": gb.current_camera_id or (last_v.camera_id if last_v else "—"),
                "visits": [
                    {
                        "zone_id": v.zone_id,
                        "camera_id": v.camera_id,
                        "entry_at": format_datetime(v.entry_at) if v.entry_at else None,
                        "exit_at": format_datetime(v.exit_at) if v.exit_at else None,
                        "duration_s": round(float(v.duration_s), 1) if v.duration_s is not None else None,
                    }
                    for v in visits
                ],
            })

        # Recent detection / zone events
        recent_visits = db.execute(
            select(GlobalZoneVisit, GlobalBasket.basket_id, GlobalBasket.batch_id)
            .join(GlobalBasket, GlobalZoneVisit.global_basket_id == GlobalBasket.id)
            .order_by(GlobalZoneVisit.entry_at.desc(), GlobalZoneVisit.id.desc())
            .limit(20)
        ).all()
        recent_events = [
            {
                "id": v.id,
                "time": format_datetime(v.exit_at or v.entry_at),
                "event": "Zone Exit" if v.exit_at else "Zone Entry",
                "basket_id": b_id,
                "batch_id": batch_id or "—",
                "zone_id": v.zone_id,
                "camera_id": v.camera_id,
                "status": "Completed" if v.exit_at else "Active",
            }
            for v, b_id, batch_id in recent_visits
        ]

        water_items = get_water_status(db)
        cleaning_rows = [_serialize_cleaning(r) for r in cleaning_objs]
        alerts = _collect_live_alerts(db, water_items=water_items)

        # ---- 4th KPI Card: Active Overdue Baskets (never count completed baskets) ----
        duration_limits = get_duration_limits(db)
        overdue_items: list[dict] = []
        limit_reached_count = 0
        in_progress_count = 0
        for v in open_visits:
            gb = active_basket_map.get(v.global_basket_id)
            if gb is None or gb.status != "ACTIVE" or v.entry_at is None:
                continue
            elapsed_s = round(max(0.0, (now_naive - v.entry_at.replace(tzinfo=None)).total_seconds()), 1)
            allowed_s = duration_limits.get(v.zone_id)
            state_label = limit_state(elapsed_s, allowed_s)
            if state_label == "Overdue" and allowed_s is not None:
                overdue_s = round(max(0.0, elapsed_s - float(allowed_s)), 1)
                overdue_items.append({
                    "batch_id": gb.batch_id or "PENDING",
                    "basket_id": gb.basket_id,
                    "current_zone": v.zone_id,
                    "zone_name": ZONE_META.get(v.zone_id, {}).get("name", v.zone_id),
                    "entry_at": format_datetime(v.entry_at),
                    "allowed_s": float(allowed_s),
                    "actual_s": elapsed_s,
                    "overdue_s": overdue_s,
                    "status": "OVERDUE",
                })
            elif state_label == "Limit Reached":
                limit_reached_count += 1
            else:
                in_progress_count += 1

        overdue_items.sort(key=lambda item: item["overdue_s"], reverse=True)
        affected_batches = {item["batch_id"] for item in overdue_items if item["batch_id"] and item["batch_id"] != "PENDING"}
        overdue_summary = {
            "overdue_basket_count": len(overdue_items),
            "affected_batch_count": len(affected_batches) if affected_batches else (1 if overdue_items else 0),
            "limit_reached_count": limit_reached_count,
            "in_progress_count": in_progress_count,
            "most_delayed": overdue_items[0] if overdue_items else None,
            "items": overdue_items,
        }

        # ---- 5th KPI Card: Water Change Due (Z1, Z4, Z5, Z6, Z7 ONLY; Z2/Z3 excluded) ----
        water_cfg_map = {
            row.zone_id: row
            for row in db.execute(
                select(TankWaterConfig).where(TankWaterConfig.zone_id.in_(WATER_MONITORED_ZONES))
            ).scalars().all()
        }
        cleaning_obj_map = {c.zone_id: c for c in cleaning_objs}
        today_d = date.today()
        water_change_items: list[dict] = []
        earliest_due_item: dict | None = None
        earliest_due_dt: datetime | None = None
        tanks_due_count = 0
        upcoming_count = 0
        overdue_water_count = 0
        configured_water_count = 0

        for zid in WATER_MONITORED_ZONES:
            meta = ZONE_META.get(zid, {})
            cfg = water_cfg_map.get(zid)
            interval_s = cfg.replacement_duration_s if cfg and cfg.replacement_duration_s and cfg.replacement_duration_s > 0 else None

            latest_confirmed_cycle = db.execute(
                select(TankWaterCycle)
                .where(TankWaterCycle.zone_id == zid, TankWaterCycle.refill_completed_at.is_not(None))
                .order_by(TankWaterCycle.refill_completed_at.desc(), TankWaterCycle.id.desc())
                .limit(1)
            ).scalars().first()
            clean_obj = cleaning_obj_map.get(zid)
            clean_confirmed_at = (
                clean_obj.supervisor_approved_at or clean_obj.operator_verified_at
                if clean_obj and clean_obj.refill_done
                else None
            )
            last_change_dt = None
            if latest_confirmed_cycle and latest_confirmed_cycle.refill_completed_at:
                last_change_dt = latest_confirmed_cycle.refill_completed_at
            if clean_confirmed_at and (last_change_dt is None or clean_confirmed_at > last_change_dt):
                last_change_dt = clean_confirmed_at

            if interval_s is None:
                water_change_items.append({
                    "zone_id": zid,
                    "tank_name": meta.get("name", zid),
                    "last_change_date": format_datetime(last_change_dt) if last_change_dt else None,
                    "interval_s": None,
                    "interval_label": "Not Configured",
                    "next_due_date": None,
                    "days_remaining": None,
                    "overdue_days": None,
                    "status": "NOT_CONFIGURED",
                })
                continue

            configured_water_count += 1
            interval_days = round(interval_s / 86400.0, 1)
            interval_hours = round(interval_s / 3600.0, 1)
            interval_label = f"{int(interval_days)}d" if interval_days >= 1 and interval_days == int(interval_days) else (
                f"{interval_days}d" if interval_days >= 1 else f"{interval_hours}h"
            )

            next_due_dt = (last_change_dt + timedelta(seconds=interval_s)) if last_change_dt else None
            if next_due_dt is None:
                water_change_items.append({
                    "zone_id": zid,
                    "tank_name": meta.get("name", zid),
                    "last_change_date": None,
                    "interval_s": float(interval_s),
                    "interval_label": interval_label,
                    "next_due_date": None,
                    "days_remaining": None,
                    "overdue_days": None,
                    "status": "NOT_CONFIGURED",
                })
                continue

            days_delta = (next_due_dt.date() - today_d).days
            if days_delta < 0:
                wc_status = "OVERDUE"
                overdue_water_count += 1
                tanks_due_count += 1
            elif days_delta == 0:
                wc_status = "DUE"
                tanks_due_count += 1
            else:
                wc_status = "UPCOMING"
                upcoming_count += 1

            item_payload = {
                "zone_id": zid,
                "tank_name": meta.get("name", zid),
                "last_change_date": format_datetime(last_change_dt),
                "interval_s": float(interval_s),
                "interval_label": interval_label,
                "next_due_date": next_due_dt.strftime("%d-%m-%Y"),
                "days_remaining": days_delta if days_delta > 0 else 0,
                "overdue_days": abs(days_delta) if days_delta < 0 else 0,
                "status": wc_status,
            }
            water_change_items.append(item_payload)
            if earliest_due_dt is None or next_due_dt < earliest_due_dt:
                earliest_due_dt = next_due_dt
                earliest_due_item = item_payload

        water_change_summary = {
            "tanks_due_count": tanks_due_count,
            "upcoming_count": upcoming_count,
            "overdue_count": overdue_water_count,
            "configured_count": configured_water_count,
            "earliest_due": earliest_due_item,
            "items": water_change_items,
        }
        active_critical_alerts = sum(
            1 for a in alerts if a["status"] in {"ACTIVE", "ESCALATED"} and a["severity"] == "CRITICAL"
        )
        active_alerts_count = sum(1 for a in alerts if a["status"] in {"ACTIVE", "ESCALATED"})

        ev_rows = db.execute(
            select(BasketImageEvidence)
            .order_by(BasketImageEvidence.captured_at.desc(), BasketImageEvidence.id.desc())
            .limit(5)
        ).scalars().all()
        evidence_total = db.scalar(
            select(func.count()).select_from(BasketImageEvidence)
            .where(BasketImageEvidence.captured_at >= start_dt, BasketImageEvidence.captured_at < end_dt)
        ) or 0
        evidence_strip = [
            {
                "id": r.id,
                "basket_id": r.basket_id,
                "batch_id": r.batch_id,
                "zone_id": r.zone_id,
                "zone_name": ZONE_META.get(r.zone_id, {}).get("name", r.zone_id),
                "camera_id": r.camera_id,
                "event_type": r.event_type,
                "capture_status": r.capture_status,
                "captured_at": format_datetime(r.captured_at) if r.captured_at else None,
                "image_url": f"/api/global-live/evidence/image/{r.id}" if r.capture_status == "SAVED" and r.file_path else None,
            }
            for r in ev_rows
        ]

        health_pct = round((cameras_online / cameras_total) * 100, 1) if cameras_total else None
        occupied_capacity = sum(z["occupancy"] for z in tank_occupancy)
        total_capacity = sum(z["capacity"] for z in tank_occupancy)
        overall_occupancy_pct = round((occupied_capacity / total_capacity) * 100, 1) if total_capacity else None

        return {
            "range": range_key,
            "date_from": frm_d.strftime("%d-%m-%Y"),
            "date_to": to_d.strftime("%d-%m-%Y"),
            "system_status": {
                "backend_ok": True,
                "database_ok": True,
                "model_loaded": detector._model is not None,
                "ai_inference_ready": detector._model is not None,
                "server_time": format_datetime(utc_now()),
            },
            "kpis": {
                "total_batches": int(total_batches),
                "total_batches_delta_pct": _pct_delta(total_batches, prev_total_batches) if prev_total_batches else None,
                "total_baskets": total_baskets,
                "total_baskets_delta_pct": _pct_delta(total_baskets, prev_total) if prev_total else None,
                "completed_baskets": completed_baskets,
                "completed_baskets_delta_pct": _pct_delta(completed_baskets, prev_completed) if prev_completed else None,
                "active_baskets": active_baskets,
                "avg_cycle_time_s": avg_cycle_s,
                "avg_cycle_time_delta_pct": _pct_delta(avg_cycle_s, prev_avg_cycle_s),
                "occupied_capacity": occupied_capacity,
                "total_capacity": total_capacity,
                "overall_occupancy_pct": overall_occupancy_pct,
                "cameras_online": cameras_online,
                "cameras_total": cameras_total,
                "system_health_pct": health_pct,
                "production_efficiency_pct": efficiency_pct,
                "active_zones_occupied": sum(1 for z in tank_occupancy if z["occupancy"] > 0),
                "total_zones": len(tank_occupancy),
                "active_alerts": active_alerts_count,
                "active_critical_alerts": active_critical_alerts,
                "evidence_captures": int(evidence_total),
                "overdue_baskets_count": overdue_summary["overdue_basket_count"],
                "water_change_due_count": water_change_summary["tanks_due_count"],
                "target_baskets": target_baskets,
                "target_cycle_time_s": target_cycle_s,
            },
            "overdue_summary": overdue_summary,
            "water_change_summary": water_change_summary,
            "production_overview": production_series,
            "shift_production": list(shift_counts.values()),
            "last_7_days": last7_report,
            "tank_occupancy": tank_occupancy,
            "active_session": active_session,
            "basket_traceability": basket_traceability,
            "tank_water_care": water_items,
            "cleaning_workflows": cleaning_rows,
            "recent_events": recent_events,
            "camera_health": camera_health,
            "alerts": alerts,
            "evidence_strip": evidence_strip,
        }


def format_date_obj(d: date) -> str:
    return d.strftime("%d-%m-%Y")


@router.get("/overview")
def master_dashboard_overview(
    range_param: str = Query(default="today", alias="range"),
    date_from: date | None = None,
    date_to: date | None = None,
):
    t0 = pytime.monotonic()
    try:
        payload = _build_overview(range_param, date_from, date_to)
    except HTTPException:
        raise
    except Exception:
        _log.exception("Failed to build /api/master-dashboard/overview")
        raise HTTPException(status_code=500, detail="Unable to load Master Dashboard overview")
    elapsed_ms = round((pytime.monotonic() - t0) * 1000, 1)
    if elapsed_ms > 500:
        _log.warning("Slow /api/master-dashboard/overview response: %.1f ms (range=%s)", elapsed_ms, range_param)
    return payload


@router.get("/export.xlsx")
def export_master_dashboard_xlsx(
    range_param: str = Query(default="today", alias="range"),
    date_from: date | None = None,
    date_to: date | None = None,
):
    from openpyxl import Workbook

    data = _build_overview(range_param, date_from, date_to)
    wb = Workbook()
    ws_kpi = wb.active
    ws_kpi.title = "KPI Summary"
    ws_kpi.append(["Metric", "Value"])
    for k, v in data["kpis"].items():
        ws_kpi.append([k, v])

    ws_7d = wb.create_sheet("Last 7 Days")
    ws_7d.append(["Day", "Date", "Total Baskets", "Completed", "Pending", "Target", "Achievement %", "Tank Visits"])
    for r in data["last_7_days"]:
        ws_7d.append([r["label"], r["date"], r["production"], r["completed"], r["pending"], r["target"], r["achievement_pct"], r["tank_visits"]])

    ws_tank = wb.create_sheet("Tank Occupancy")
    ws_tank.append(["Zone", "Tank Name", "Occupancy", "Capacity", "Occupancy %", "Inflow", "Outflow", "Cleaning Status", "Last Update"])
    for t in data["tank_occupancy"]:
        ws_tank.append([t["zone_id"], t["name"], t["occupancy"], t["capacity"], t["pct"], t["inflow"], t["outflow"], t["cleaning_status"], t["last_update"] or ""])

    ws_ev = wb.create_sheet("Recent Events")
    ws_ev.append(["Event ID", "Time", "Event", "Basket ID", "Batch ID", "Zone", "Camera", "Status"])
    for ev in data["recent_events"]:
        ws_ev.append([ev["id"], ev["time"], ev["event"], ev["basket_id"], ev["batch_id"], ev["zone_id"], ev["camera_id"], ev["status"]])

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="rcpl-master-dashboard.xlsx"'},
    )


@router.get("/cleaning")
def list_cleaning_workflows():
    with session_scope() as db:
        return {"items": [_serialize_cleaning(r) for r in _ensure_cleaning_rows(db)]}


class CleaningStepPayload(BaseModel):
    step: str = Field(..., description="drain|wash|wash_evidence|rinse|refill|operator_verify|supervisor_approve|reset")
    completed: bool = True
    notes: str = ""
    wash_evidence_note: str = ""


@router.post("/cleaning/{zone_id}/step")
def update_cleaning_step(
    zone_id: str,
    payload: CleaningStepPayload,
    user=Depends(get_current_user),
):
    if zone_id not in WATER_MONITORED_ZONES:
        raise HTTPException(status_code=400, detail=f"Zone {zone_id} is not configured for water cleaning verification")

    step = payload.step.strip().lower()
    if step not in (*CLEANING_STEPS, "reset"):
        raise HTTPException(status_code=422, detail=f"Invalid cleaning step: {step}")

    role = str(getattr(user, "role", "")).upper()
    if step == "supervisor_approve" and role not in {"ADMIN", "SUPER_ADMIN"}:
        raise HTTPException(status_code=403, detail="Supervisor approval requires ADMIN or SUPER_ADMIN role")

    username = getattr(user, "username", "system")
    now = utc_now().replace(tzinfo=None)

    with session_scope() as db:
        _ensure_cleaning_rows(db)
        row = db.execute(
            select(CleaningVerification).where(CleaningVerification.zone_id == zone_id)
        ).scalar_one()

        if step == "reset":
            row.drain_done = False
            row.wash_done = False
            row.wash_evidence_note = ""
            row.rinse_done = False
            row.refill_done = False
            row.operator_verified_by = ""
            row.operator_verified_at = None
            row.supervisor_approved_by = ""
            row.supervisor_approved_at = None
            row.status = "PENDING"
            row.notes = payload.notes or ""
        elif step == "drain":
            row.drain_done = payload.completed
        elif step == "wash":
            row.wash_done = payload.completed
        elif step == "wash_evidence":
            row.wash_evidence_note = payload.wash_evidence_note or payload.notes or "Verified"
        elif step == "rinse":
            row.rinse_done = payload.completed
        elif step == "refill":
            row.refill_done = payload.completed
        elif step == "operator_verify":
            if not (row.drain_done and row.wash_done and row.rinse_done and row.refill_done):
                raise HTTPException(status_code=400, detail="Complete Drain, Wash, Rinse, and Refill before Operator Verification")
            row.operator_verified_by = username
            row.operator_verified_at = now
        elif step == "supervisor_approve":
            if not row.operator_verified_by:
                raise HTTPException(status_code=400, detail="Operator Verification must be completed before Supervisor Approval")
            row.supervisor_approved_by = username
            row.supervisor_approved_at = now

        if payload.notes and step != "reset":
            row.notes = payload.notes

        if step != "reset":
            if row.supervisor_approved_by:
                row.status = "APPROVED"
            elif row.operator_verified_by:
                row.status = "AWAITING_APPROVAL"
            elif row.drain_done or row.wash_done or row.rinse_done or row.refill_done:
                row.status = "IN_PROGRESS"
            else:
                row.status = "PENDING"

        db.add(AuditLog(
            actor_user_id=getattr(user, "id", None),
            actor_username=username,
            action="CLEANING_VERIFICATION_STEP",
            resource_type="cleaning_verification",
            resource_id=zone_id,
            details={"step": step, "status": row.status, "notes": payload.notes},
        ))
        db.flush()
        return _serialize_cleaning(row)


class AlertActionPayload(BaseModel):
    alert_key: str
    alert_type: str = "OPERATIONAL_ALERT"
    severity: str = "WARNING"
    zone_id: str | None = None
    basket_id: str | None = None
    message: str = ""
    action: str = Field(..., description="acknowledge|resolve|escalate|assign")
    assigned_owner: str = ""
    escalation_reason: str = ""


@router.post("/alerts/action")
def perform_alert_action(
    payload: AlertActionPayload,
    user=Depends(get_current_user),
):
    action = payload.action.strip().lower()
    if action not in {"acknowledge", "resolve", "escalate", "assign"}:
        raise HTTPException(status_code=422, detail=f"Unsupported alert action: {action}")

    username = getattr(user, "username", "system")
    now = utc_now().replace(tzinfo=None)

    with session_scope() as db:
        row = db.execute(
            select(AlertLifecycle).where(AlertLifecycle.alert_key == payload.alert_key)
        ).scalar_one_or_none()
        if row is None:
            row = AlertLifecycle(
                alert_key=payload.alert_key,
                alert_type=payload.alert_type,
                severity=payload.severity,
                zone_id=payload.zone_id,
                basket_id=payload.basket_id,
                message=payload.message,
                status="ACTIVE",
            )
            db.add(row)

        if payload.assigned_owner:
            row.assigned_owner = payload.assigned_owner
        if action == "acknowledge":
            row.status = "ACKNOWLEDGED"
            row.acknowledged_by = username
            row.acknowledged_at = now
        elif action == "resolve":
            row.status = "RESOLVED"
            row.resolved_by = username
            row.resolved_at = now
        elif action == "escalate":
            row.status = "ESCALATED"
            row.escalated_by = username
            row.escalated_at = now
            row.escalation_reason = payload.escalation_reason or "Escalated from Master Dashboard"
        elif action == "assign":
            if not payload.assigned_owner:
                raise HTTPException(status_code=422, detail="assigned_owner is required for assign action")
            row.assigned_owner = payload.assigned_owner

        db.add(AuditLog(
            actor_user_id=getattr(user, "id", None),
            actor_username=username,
            action="ALERT_LIFECYCLE_ACTION",
            resource_type="alert_lifecycle",
            resource_id=payload.alert_key,
            details={"action": action, "status": row.status, "assigned_owner": row.assigned_owner},
        ))
        db.flush()
        return {
            "alert_key": row.alert_key,
            "status": row.status,
            "assigned_owner": row.assigned_owner,
            "acknowledged_by": row.acknowledged_by,
            "acknowledged_at": format_datetime(row.acknowledged_at) if row.acknowledged_at else None,
            "resolved_by": row.resolved_by,
            "resolved_at": format_datetime(row.resolved_at) if row.resolved_at else None,
            "escalated_by": row.escalated_by,
            "escalated_at": format_datetime(row.escalated_at) if row.escalated_at else None,
            "escalation_reason": row.escalation_reason,
        }


@router.get("/alerts/history")
def alert_lifecycle_history(limit: int = Query(default=50, ge=1, le=200)):
    with session_scope() as db:
        rows = db.execute(
            select(AlertLifecycle).order_by(AlertLifecycle.updated_at.desc()).limit(limit)
        ).scalars().all()
        return {
            "items": [
                {
                    "id": r.id,
                    "alert_key": r.alert_key,
                    "alert_type": r.alert_type,
                    "severity": r.severity,
                    "zone_id": r.zone_id,
                    "basket_id": r.basket_id,
                    "message": r.message,
                    "status": r.status,
                    "assigned_owner": r.assigned_owner,
                    "acknowledged_by": r.acknowledged_by,
                    "resolved_by": r.resolved_by,
                    "escalated_by": r.escalated_by,
                    "escalation_reason": r.escalation_reason,
                    "updated_at": format_datetime(r.updated_at) if r.updated_at else None,
                }
                for r in rows
            ]
        }


class TargetUpdatePayload(BaseModel):
    period_key: str = Field(default="today")
    target_baskets: int = Field(..., ge=1, le=10000)
    target_cycle_time_s: int = Field(default=900, ge=30, le=86400)


@router.put("/targets")
def update_production_target(
    payload: TargetUpdatePayload,
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    key = payload.period_key.strip().lower()
    if key not in {"today", "7d", "month"}:
        raise HTTPException(status_code=422, detail="period_key must be today, 7d, or month")

    username = getattr(user, "username", "system")
    with session_scope() as db:
        row = db.get(ProductionTarget, key)
        if row is None:
            row = ProductionTarget(period_key=key)
            db.add(row)
        row.target_baskets = payload.target_baskets
        row.target_cycle_time_s = payload.target_cycle_time_s
        row.updated_by = username
        db.add(AuditLog(
            actor_user_id=getattr(user, "id", None),
            actor_username=username,
            action="PRODUCTION_TARGET_UPDATED",
            resource_type="production_target",
            resource_id=key,
            details={"target_baskets": payload.target_baskets, "target_cycle_time_s": payload.target_cycle_time_s},
        ))
        db.flush()
        return {
            "period_key": row.period_key,
            "target_baskets": row.target_baskets,
            "target_cycle_time_s": row.target_cycle_time_s,
            "updated_by": row.updated_by,
        }


def compute_visit_duration_status(
    entry_at: datetime,
    exit_at: datetime | None,
    limit_s: float | None,
    now_naive: datetime | None = None,
) -> dict:
    """Exact duration & status calculation for a confirmed GlobalZoneVisit."""
    ref_now = now_naive or utc_now().replace(tzinfo=None)
    entry_naive = entry_at.replace(tzinfo=None)
    exit_naive = exit_at.replace(tzinfo=None) if exit_at is not None else None
    is_active = exit_naive is None
    end_dt = ref_now if is_active else exit_naive
    actual_s = round(max(0.0, (end_dt - entry_naive).total_seconds()), 3)

    if limit_s is None or limit_s <= 0:
        return {
            "actual_s": actual_s,
            "limit_s": None,
            "diff_s": None,
            "diff_kind": "NOT_CONFIGURED",
            "status": "NOT_CONFIGURED",
            "is_active": is_active,
        }

    limit_val = float(limit_s)
    exact_tolerance = 0.5
    if is_active:
        if abs(actual_s - limit_val) < exact_tolerance:
            status = "LIMIT_REACHED"
            diff_s = 0.0
            diff_kind = "REMAINING"
        elif actual_s < limit_val:
            status = "IN_PROGRESS"
            diff_s = round(limit_val - actual_s, 3)
            diff_kind = "REMAINING"
        else:
            status = "OVERDUE"
            diff_s = round(actual_s - limit_val, 3)
            diff_kind = "OVERDUE"
    else:
        if abs(actual_s - limit_val) < exact_tolerance:
            status = "COMPLETED_ON_TIME"
            diff_s = 0.0
            diff_kind = "ON_TIME"
        elif actual_s < limit_val:
            status = "EARLY_EXIT"
            diff_s = round(limit_val - actual_s, 3)
            diff_kind = "EARLY"
        else:
            status = "COMPLETED_LATE"
            diff_s = round(actual_s - limit_val, 3)
            diff_kind = "LATE"

    return {
        "actual_s": actual_s,
        "limit_s": limit_val,
        "diff_s": diff_s,
        "diff_kind": diff_kind,
        "status": status,
        "is_active": is_active,
    }


def _fmt_duration_hms(seconds: float | None) -> str:
    if seconds is None:
        return "00:00:00"
    total = max(0, int(round(float(seconds))))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _format_duration_diff(record: dict) -> str:
    if record.get("status") == "NOT_CONFIGURED" or record.get("limit_s") is None:
        return "Not Configured"
    diff_s = record.get("diff_s")
    if diff_s is None or diff_s < 0.5 or record.get("status") in {"COMPLETED_ON_TIME", "LIMIT_REACHED"}:
        return "00:00"
    kind = record.get("diff_kind")
    if record.get("is_active"):
        return f"{_fmt_duration_hms(diff_s)} overdue" if kind == "overdue" else f"{_fmt_duration_hms(diff_s)} remaining"
    return f"{_fmt_duration_hms(diff_s)} early" if kind == "early" else f"{_fmt_duration_hms(diff_s)} late"


def _collect_tank_duration_monitoring(
    q: str | None = None,
    zone: str | None = None,
    status: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort_by: str = "entry_time",
    sort_dir: str = "desc",
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from must be on or before date_to")

    with session_scope() as db:
        limits = get_duration_limits(db)
        stmt = (
            select(GlobalZoneVisit, GlobalBasket)
            .join(GlobalBasket, GlobalBasket.id == GlobalZoneVisit.global_basket_id)
            .where(GlobalZoneVisit.entry_at.is_not(None))
        )
        if date_from:
            stmt = stmt.where(GlobalZoneVisit.entry_at >= datetime.combine(date_from, datetime.min.time()))
        if date_to:
            stmt = stmt.where(GlobalZoneVisit.entry_at < datetime.combine(date_to + timedelta(days=1), datetime.min.time()))
        if q and q.strip():
            term = f"%{q.strip()}%"
            stmt = stmt.where(
                (GlobalBasket.basket_id.ilike(term)) | (GlobalBasket.batch_id.ilike(term))
            )

        visit_rows = db.execute(stmt).all()
        now_naive = utc_now().replace(tzinfo=None)

        summary = {
            "total_visits": 0,
            "completed_on_time": 0,
            "early_exits": 0,
            "completed_late": 0,
            "currently_overdue": 0,
            "currently_in_progress": 0,
        }
        tank_stats: dict[str, dict] = {
            t["zone_id"]: {
                "zone_id": t["zone_id"],
                "tank_name": t["name"],
                "is_alternative": t["zone_id"] in {"Z6", "Z7"},
                "configured_limit_s": limits.get(t["zone_id"]),
                "total_visits": 0,
                "active_count": 0,
                "overdue_count": 0,
                "completed_on_time": 0,
                "early_exits": 0,
                "completed_late": 0,
                "_actual_sum": 0.0,
            }
            for t in ZONE_TEMPLATES
        }

        all_records: list[dict] = []
        for v, gb in visit_rows:
            calc = compute_visit_duration_status(v.entry_at, v.exit_at, limits.get(v.zone_id), now_naive=now_naive)
            st = calc["status"]
            summary["total_visits"] += 1
            if st == "COMPLETED_ON_TIME":
                summary["completed_on_time"] += 1
            elif st == "EARLY_EXIT":
                summary["early_exits"] += 1
            elif st == "COMPLETED_LATE":
                summary["completed_late"] += 1
            elif st == "OVERDUE":
                summary["currently_overdue"] += 1
            elif st in {"IN_PROGRESS", "LIMIT_REACHED"}:
                summary["currently_in_progress"] += 1

            ts = tank_stats.get(v.zone_id)
            if ts is not None:
                ts["total_visits"] += 1
                ts["_actual_sum"] += calc["actual_s"]
                if calc["is_active"]:
                    ts["active_count"] += 1
                if st == "OVERDUE":
                    ts["overdue_count"] += 1
                elif st == "COMPLETED_ON_TIME":
                    ts["completed_on_time"] += 1
                elif st == "EARLY_EXIT":
                    ts["early_exits"] += 1
                elif st == "COMPLETED_LATE":
                    ts["completed_late"] += 1

            all_records.append({
                "id": v.id,
                "visit_no": v.visit_no,
                "batch_id": gb.batch_id or "—",
                "basket_id": gb.basket_id,
                "zone_id": v.zone_id,
                "tank_name": ZONE_META.get(v.zone_id, {}).get("name", v.zone_id),
                "camera_id": v.camera_id,
                "entry_at": format_datetime(v.entry_at),
                "entry_at_iso": v.entry_at.isoformat(),
                "exit_at": format_datetime(v.exit_at) if v.exit_at else None,
                "exit_at_iso": v.exit_at.isoformat() if v.exit_at else None,
                "actual_s": calc["actual_s"],
                "limit_s": calc["limit_s"],
                "diff_s": calc["diff_s"],
                "diff_kind": calc["diff_kind"],
                "status": st,
                "is_active": calc["is_active"],
            })

        zone_filter = zone.strip().upper() if zone else None
        status_filter = status.strip().upper() if status else None
        filtered = [
            r for r in all_records
            if (not zone_filter or r["zone_id"].upper() == zone_filter)
            and (not status_filter or r["status"].upper() == status_filter)
        ]

        reverse = sort_dir.lower() != "asc"
        if sort_by == "exit_time":
            filtered.sort(key=lambda r: (r["exit_at_iso"] is not None, r["exit_at_iso"] or ""), reverse=reverse)
        elif sort_by == "actual_duration":
            filtered.sort(key=lambda r: r["actual_s"], reverse=reverse)
        elif sort_by == "time_difference":
            filtered.sort(key=lambda r: (r["diff_s"] is not None, r["diff_s"] if r["diff_s"] is not None else -1.0), reverse=reverse)
        else:
            filtered.sort(key=lambda r: r["entry_at_iso"], reverse=reverse)

        summary["total_batches"] = len({r["batch_id"] for r in filtered if r["batch_id"] and r["batch_id"] != "—"})
        summary["unique_baskets"] = len({r["basket_id"] for r in filtered if r["basket_id"]})
        summary["zones_recorded"] = len({r["zone_id"] for r in filtered if r["zone_id"]})
        summary["filtered_visits"] = len(filtered)

        tank_summary = []
        for t in ZONE_TEMPLATES:
            ts = tank_stats[t["zone_id"]]
            cnt = ts["total_visits"]
            avg_s = round(ts["_actual_sum"] / cnt, 1) if cnt > 0 else None
            tank_summary.append({
                "zone_id": ts["zone_id"],
                "tank_name": ts["tank_name"],
                "is_alternative": ts["is_alternative"],
                "configured_limit_s": ts["configured_limit_s"],
                "total_visits": cnt,
                "active_count": ts["active_count"],
                "overdue_count": ts["overdue_count"],
                "completed_on_time": ts["completed_on_time"],
                "early_exits": ts["early_exits"],
                "completed_late": ts["completed_late"],
                "avg_actual_s": avg_s,
            })

    return summary, tank_summary, filtered


@router.get("/tank-duration-monitoring")
def tank_duration_monitoring(
    q: str | None = None,
    zone: str | None = None,
    status: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort_by: str = "entry_time",
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 10,
):
    """Confirmed tank-wise basket visit durations, configured limits, and statuses."""
    page = max(1, page)
    page_size = min(max(1, page_size), 200)
    t0 = pytime.monotonic()

    summary, tank_summary, filtered = _collect_tank_duration_monitoring(
        q=q,
        zone=zone,
        status=status,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )

    total = len(filtered)
    start = (page - 1) * page_size
    paged = filtered[start:start + page_size]

    elapsed_ms = round((pytime.monotonic() - t0) * 1000, 1)
    if elapsed_ms > 500:
        _log.warning("Slow /api/master-dashboard/tank-duration-monitoring: %.1f ms", elapsed_ms)

    return {
        "summary": summary,
        "tank_summary": tank_summary,
        "items": paged,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
    }


@router.get("/tank-duration-monitoring/export")
def export_tank_duration_monitoring(
    q: str | None = None,
    zone: str | None = None,
    status: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort_by: str = "entry_time",
    sort_dir: str = "desc",
):
    """Export the consolidated Production Batches / Tank Visit report as Excel (.xlsx)."""
    from io import BytesIO
    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    _, _, filtered = _collect_tank_duration_monitoring(
        q=q,
        zone=zone,
        status=status,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Production Batches"

    headers = [
        "Batch ID",
        "Basket ID",
        "Tank / Zone",
        "Entry Date & Time",
        "Exit Date & Time",
        "Actual Duration",
        "Configured Time Limit",
        "Time Difference",
        "Status",
    ]
    ws.append(headers)
    header_fill = PatternFill(start_color="171717", end_color="171717", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center")

    for rec in filtered:
        batch_label = rec["batch_id"] if rec.get("batch_id") and rec["batch_id"] != "—" else "Unassigned"
        zone_label = f"{rec['zone_id']} – {rec['tank_name']}"
        ws.append([
            batch_label,
            rec["basket_id"],
            zone_label,
            rec["entry_at"] or "—",
            rec["exit_at"] or "In Tank",
            _fmt_duration_hms(rec.get("actual_s")),
            _fmt_duration_hms(rec["limit_s"]) if rec.get("limit_s") is not None else "Not Configured",
            _format_duration_diff(rec),
            rec["status"],
        ])

    for idx, width in enumerate([22, 18, 22, 22, 22, 16, 20, 18, 20], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"RCPL_Production_Batches_{utc_now():%Y%m%d_%H%M%S}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
