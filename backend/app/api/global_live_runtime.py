"""Authenticated Global LIVE monitoring, identity, process, and report APIs."""
import csv
import json
import logging
import os
import time as pytime
from datetime import date, datetime, time, timedelta
from io import BytesIO, StringIO
from pathlib import Path
import re
import threading

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from .auth import get_current_user, require_roles
from ..database.global_live_models import (
    BasketImageEvidence,
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalLiveZoneConfigHistory,
    GlobalLiveZoneAvailabilityHistory,
    GlobalZoneVisit,
)
from ..database.session import session_scope
from ..services.evidence_capture_service import evidence_capture_service
from ..services.global_live_coordinator import global_live_coordinator
from ..services.global_live_runtime import CAMERA_IDS, global_live_runtime
from ..services.water_monitoring_service import get_water_status
from ..core.time_utils import format_datetime, utc_now, ist_iso
from ..core.config import get_settings
from ..zones.store import ZONE_DEFINITIONS
from ..services.process_rules import (
    get_duration_limits, limit_state, pending_water_stages, route_done, route_started,
    set_duration_limit,
)

router = APIRouter(
    prefix="/api/global-live/runtime",
    tags=["global-live-runtime"],
    dependencies=[Depends(get_current_user)],
)


KOLKATA_TZ = __import__("zoneinfo").ZoneInfo("Asia/Kolkata")
REPORT_ID_LOCK = threading.Lock()
REPORT_ID_PATTERN = re.compile(r"(RPT (?:BT|BS)-\d{8}-)(\d{3})")


@router.get("/cameras")
def runtime_cameras(user=Depends(get_current_user)):
    return global_live_runtime.snapshot()


@router.get("/cameras/{camera_id}")
def runtime_camera(camera_id: str, user=Depends(get_current_user)):
    if camera_id not in CAMERA_IDS:
        raise HTTPException(status_code=404, detail="Global LIVE camera not found")
    return global_live_runtime.snapshot(camera_id)[0]


@router.get("/exit-diagnostics")
def runtime_exit_diagnostics(user=Depends(get_current_user)):
    return {"items": global_live_coordinator.exit_diagnostics()}


class ReviewResolution(BaseModel):
    basket_id: str | None = Field(default=None, min_length=1, max_length=40)


class ReconcileAbsentPayload(BaseModel):
    basket_id: str = Field(..., min_length=1, max_length=40)
    zone_id: str = Field(default="Z1", min_length=1, max_length=20)
    physical_verification: bool = Field(...)
    acknowledge_no_auto_exit: bool = Field(...)
    reason: str = Field(..., min_length=15, max_length=500)


class AvailabilityUpdate(BaseModel):
    status: str
    reason: str = Field(default="", max_length=300)


class CapacityUpdate(BaseModel):
    capacity: int = Field(ge=1, le=100)


class BasketRouteUpdate(BaseModel):
    required_zones: list[str] = Field(default_factory=list, max_length=4)


PROCESS_ZONE_IDS = ("Z4", "Z5", "Z6", "Z7")
GLOBAL_LIVE_REPORT_COLUMNS = [
    "Batch ID", "Basket ID", "Zone Name", "Last Processed Tank",
    "Required Process Complete", "Entry", "Exit", "Actual",
    "Total Duration", "Tracking", "Status",
]


def _elapsed_seconds(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None or end < start:
        return None
    return max(0.0, (end - start).total_seconds())


def _visit_duration(visit: GlobalZoneVisit) -> float | None:
    if visit.exit_at is None:
        return None
    return _elapsed_seconds(visit.entry_at, visit.exit_at)


def _report_status(
    basket: GlobalBasket,
    state: dict,
    visits: list[GlobalZoneVisit],
) -> str:
    required_zones = set(state.get("required_process_zones") or [])
    visited_zones = set(state.get("visited_zones") or [])
    if state.get("z1_lifo_violation") or basket.tracking_status == "LIFO_HOLD":
        return "LIFO_HOLD"
    closed_zones = {
        visit.zone_id for visit in visits if _visit_duration(visit) is not None
    }
    drain_zone = "Z2" if state.get("basket_no") == 2 else "Z3"
    completed = (
        basket.status == "COMPLETED"
        and basket.completed_at is not None
        and state.get("required_process_complete") is True
        and route_done(required_zones, closed_zones)
        and {"Z1", drain_zone}.issubset(closed_zones)
    )
    if completed:
        return "COMPLETED"
    if basket.tracking_status == "IDENTITY_HOLD":
        return "IDENTITY_HOLD"
    if route_started(required_zones, visited_zones):
        return "IN_PROGRESS"
    return "PENDING"


def _report_rows(
    baskets: list[GlobalBasket],
    visits_by_basket: dict[int, list[GlobalZoneVisit]],
    now: datetime,
) -> list[dict]:
    rows = []
    for basket in baskets:
        visits = sorted(
            visits_by_basket.get(basket.id, []),
            key=lambda visit: (visit.entry_at, visit.visit_no),
        )
        state = basket.process_state or {}
        required_zones = list(state.get("required_process_zones") or [])
        required_complete = (
            "YES" if _report_status(basket, state, visits) == "COMPLETED" else "NO"
        )
        completed_process_visits = [
            visit for visit in visits
            if visit.zone_id in PROCESS_ZONE_IDS
            and _visit_duration(visit) is not None
        ]
        last_process_visit = completed_process_visits[-1] if completed_process_visits else None
        last_processed_tank = (
            ZONE_DEFINITIONS.get(last_process_visit.zone_id, {}).get("name")
            if last_process_visit else None
        )
        total_duration = _elapsed_seconds(
            basket.first_seen_at,
            basket.completed_at or now,
        )

        for visit in visits or [None]:
            rows.append({
                "Batch ID": basket.batch_id,
                "Basket ID": basket.basket_id,
                "Zone Name": (
                    ZONE_DEFINITIONS.get(visit.zone_id, {}).get("name")
                    if visit else None
                ),
                "Last Processed Tank": last_processed_tank,
                "Required Process Complete": required_complete,
                "Entry": visit.entry_at.isoformat() if visit and visit.entry_at else None,
                "Exit": visit.exit_at.isoformat() if visit and visit.exit_at else None,
                "Actual": _visit_duration(visit) if visit else None,
                "Total Duration": total_duration,
                "Tracking": basket.tracking_status,
                "Status": _report_status(basket, state, visits),
            })
    return rows


def _zone_label(zone_id: str | None) -> str:
    if not zone_id:
        return "Not Entered"
    definition = ZONE_DEFINITIONS.get(zone_id)
    return f"{definition['name']} ({zone_id})" if definition else zone_id


def _visit_duration_s(visit: GlobalZoneVisit, now: datetime) -> float:
    end = visit.exit_at or now
    if end and visit.entry_at and end >= visit.entry_at:
        return (end - visit.entry_at).total_seconds()
    return 0.0


# ---- Visit status: confirmed exit = Completed; open visit is checked against tank limit ----
def _visit_status(visit: GlobalZoneVisit | None, now: datetime, limits: dict) -> str:
    if visit is None:
        return "Not Entered"
    if visit.exit_at is not None:
        return "Completed"
    state = limit_state(_visit_duration_s(visit, now), limits.get(visit.zone_id))
    return state if state in {"Overdue", "Limit Reached"} else "In Progress"


def _duration_status(visit: GlobalZoneVisit | None, now: datetime, limits: dict) -> str:
    if visit is None:
        return "Not Entered"
    return limit_state(_visit_duration_s(visit, now), limits.get(visit.zone_id))


def _limit_label(limit_s: float | None) -> str:
    return "Not configured" if limit_s is None else f"{limit_s:g} s"


def _process_status(basket: GlobalBasket) -> str:
    status = (basket.status or "ACTIVE").upper()
    if status in {"COMPLETED", "HOLD"}:
        return status
    return "ACTIVE"


_log = logging.getLogger("roots_impregnation.global_live_runtime")


def _latest_visits_by_basket(db, basket_ids: list[int]) -> dict[int, GlobalZoneVisit]:
    if not basket_ids:
        return {}
    latest: dict[int, GlobalZoneVisit] = {}
    chunk_size = 800
    for idx in range(0, len(basket_ids), chunk_size):
        chunk = basket_ids[idx:idx + chunk_size]
        visits = db.scalars(
            select(GlobalZoneVisit)
            .where(GlobalZoneVisit.global_basket_id.in_(chunk))
            .order_by(
                GlobalZoneVisit.global_basket_id.asc(),
                GlobalZoneVisit.entry_at.desc(),
                GlobalZoneVisit.visit_no.desc(),
            )
        )
        for v in visits:
            if v.global_basket_id not in latest:
                latest[v.global_basket_id] = v
    return latest


def _latest_visit(db, basket_id: int) -> GlobalZoneVisit | None:
    return db.scalar(
        select(GlobalZoneVisit)
        .where(GlobalZoneVisit.global_basket_id == basket_id)
        .order_by(GlobalZoneVisit.entry_at.desc(), GlobalZoneVisit.visit_no.desc())
        .limit(1)
    )


def _main_live_records(
    db,
    *,
    search_batch: str | None = None,
    search_basket: str | None = None,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    camera: str | None = None,
    zone: str | None = None,
    process_status: str | None = None,
    tracking_status: str | None = None,
    visit_status: str | None = None,
    duration_status: str | None = None,
    sort_by: str = "entry_time",
    sort_dir: str = "desc",
) -> list[dict]:
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from must not be after date_to")

    memberships = db.execute(
        select(GlobalLiveBatchMembership, GlobalBasket)
        .join(GlobalBasket, GlobalBasket.id == GlobalLiveBatchMembership.global_basket_id)
        .order_by(GlobalLiveBatchMembership.batch_id, GlobalLiveBatchMembership.slot)
    )
    basket_links = [(membership, basket) for membership, basket in memberships]
    linked_basket_ids = {basket.id for _, basket in basket_links}

    fallback_baskets = list(db.scalars(
        select(GlobalBasket).where(
            GlobalBasket.batch_id.is_not(None),
            GlobalBasket.id.not_in(linked_basket_ids),
        )
    )) if linked_basket_ids else list(db.scalars(
        select(GlobalBasket).where(GlobalBasket.batch_id.is_not(None))
    ))

    relationships = basket_links + [
        (None, basket)
        for basket in fallback_baskets
    ]
    now = utc_now()
    limits = get_duration_limits(db)
    latest_visits = _latest_visits_by_basket(db, [basket.id for _, basket in relationships])
    rows = []
    for membership, basket in relationships:
        batch_id = membership.batch_id if membership else basket.batch_id
        visit = latest_visits.get(basket.id)
        zone_id = visit.zone_id if visit else basket.current_zone
        camera_id = visit.camera_id if visit else basket.current_camera_id
        entry_at = visit.entry_at if visit else None
        exit_at = visit.exit_at if visit else None
        duration_s = _visit_duration_s(visit, now) if visit else 0.0
        actual_status = _visit_status(visit, now, limits)
        duration_label = _duration_status(visit, now, limits)
        row = {
            "Batch ID": batch_id,
            "Basket ID": basket.basket_id,
            "Camera": camera_id,
            "Current Zone": _zone_label(zone_id),
            "Entry Time": entry_at.isoformat() if entry_at else None,
            "Exit Time": exit_at.isoformat() if exit_at else "In Progress" if visit else None,
            "Actual Time / Duration": duration_s if visit else None,
            "Duration Limit": _limit_label(limits.get(zone_id)),
            "Process Status": _process_status(basket),
            "Tracking Status": basket.tracking_status,
            "_entry_dt": entry_at,
            "_exit_dt": exit_at,
            "_zone_id": zone_id,
            "_visit_status": actual_status,
            "_duration_status": duration_label,
            "_visit": visit,
        }
        rows.append(row)

    # Method 2: Include unlinked Z1 pending first-basket rows (zero fabricated permanent IDs).
    # Automatically replaced once slot 2 confirms and sets status='CONFIRMED' / linked_batch_id.
    try:
        from ..database.method2_models import Method2Z1PendingBasket
        pending_z1_rows = list(db.scalars(
            select(Method2Z1PendingBasket).where(
                Method2Z1PendingBasket.status.in_(["WAITING_FOR_SECOND_BASKET", "TIMEOUT_EXCEPTION"]),
                Method2Z1PendingBasket.linked_batch_id.is_(None),
            )
        ))
        for pending in pending_z1_rows:
            p_entry = pending.original_entry_at
            p_dur = max(0.0, (now - p_entry).total_seconds()) if p_entry and now >= p_entry else 0.0
            rows.append({
                "Batch ID": "PENDING",
                "Basket ID": f"PENDING ({pending.temp_track_id})",
                "Camera": pending.camera_id,
                "Current Zone": _zone_label("Z1"),
                "Entry Time": p_entry.isoformat() if p_entry else None,
                "Exit Time": "In Progress",
                "Actual Time / Duration": p_dur,
                "Duration Limit": _limit_label(limits.get("Z1")),
                "Process Status": "EXCEPTION" if pending.status == "TIMEOUT_EXCEPTION" else "WAITING",
                "Tracking Status": pending.status,
                "_entry_dt": p_entry,
                "_exit_dt": None,
                "_zone_id": "Z1",
                "_visit_status": "In Progress",
                "_duration_status": limit_state(p_dur, limits.get("Z1")),
                "_visit": None,
            })
    except Exception:
        _log.exception("Failed to include Method 2 pending Z1 rows in Global LIVE records")

    def text(value):
        return str(value or "").strip()

    search_batch = text(search_batch).lower()
    search_basket = text(search_basket).lower()
    search_query = text(q).lower()
    if search_query:
        rows = [
            row for row in rows
            if search_query in text(row["Batch ID"]).lower()
            or search_query in text(row["Basket ID"]).lower()
        ]
    if search_batch:
        rows = [row for row in rows if search_batch in text(row["Batch ID"]).lower()]
    if search_basket:
        rows = [row for row in rows if search_basket in text(row["Basket ID"]).lower()]
    if date_from:
        rows = [
            row for row in rows
            if row["_entry_dt"] is not None
            and row["_entry_dt"].date() >= date_from
        ]
    if date_to:
        rows = [
            row for row in rows
            if row["_entry_dt"] is not None
            and row["_entry_dt"].date() <= date_to
        ]
    if camera:
        rows = [row for row in rows if text(row["Camera"]).upper() == camera.upper()]
    if zone:
        rows = [
            row for row in rows
            if text(row["_zone_id"]).upper() == zone.upper()
        ]
    if process_status:
        rows = [row for row in rows if text(row["Process Status"]).upper() == process_status.upper()]
    if tracking_status:
        rows = [row for row in rows if text(row["Tracking Status"]).upper() == tracking_status.upper()]
    if visit_status:
        rows = [row for row in rows if text(row["_visit_status"]).lower() == visit_status.lower()]
    if duration_status:
        rows = [row for row in rows if text(row["_duration_status"]).lower() == duration_status.lower()]

    sort_keys = {
        "entry_time": lambda row: row["_entry_dt"] or datetime.min,
        "exit_time": lambda row: row["_exit_dt"] or datetime.max,
        "actual_duration": lambda row: row["Actual Time / Duration"] or 0,
        "batch_id": lambda row: text(row["Batch ID"]),
        "basket_id": lambda row: text(row["Basket ID"]),
    }
    if sort_by not in sort_keys:
        raise HTTPException(status_code=422, detail=f"Unsupported sort_by: {sort_by}")
    if sort_dir.lower() not in {"asc", "desc"}:
        raise HTTPException(status_code=422, detail="sort_dir must be asc or desc")
    key = sort_keys[sort_by]
    reverse = sort_dir.lower() != "asc"
    rows.sort(key=key, reverse=reverse)
    return rows


def _global_live_report_data(
    date_from: date | None = None,
    date_to: date | None = None,
    q: str | None = None,
) -> dict:
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from must not be after date_to")

    with session_scope() as db:
        query = select(GlobalBasket).order_by(
            GlobalBasket.first_seen_at, GlobalBasket.basket_id
        )
        if date_from:
            query = query.where(
                GlobalBasket.first_seen_at >= datetime.combine(date_from, time.min)
            )
        if date_to:
            query = query.where(
                GlobalBasket.first_seen_at <= datetime.combine(date_to, time.max)
            )
        search = (q or "").strip()
        if search:
            pattern = f"%{search}%"
            query = query.where(or_(
                GlobalBasket.batch_id.ilike(pattern),
                GlobalBasket.basket_id.ilike(pattern),
            ))

        baskets = list(db.scalars(query))
        visits_by_basket: dict[int, list[GlobalZoneVisit]] = {}
        if baskets:
            visits = db.scalars(
                select(GlobalZoneVisit)
                .where(GlobalZoneVisit.global_basket_id.in_(
                    [basket.id for basket in baskets]
                ))
                .order_by(
                    GlobalZoneVisit.global_basket_id,
                    GlobalZoneVisit.entry_at,
                    GlobalZoneVisit.visit_no,
                )
            )
            for visit in visits:
                visits_by_basket.setdefault(visit.global_basket_id, []).append(visit)

        return {
            "columns": GLOBAL_LIVE_REPORT_COLUMNS,
            "rows": _report_rows(baskets, visits_by_basket, utc_now()),
        }


def _last_process_visits_by_basket(db, basket_ids: list[int]) -> dict[int, GlobalZoneVisit]:
    if not basket_ids:
        return {}
    latest_visit_id = (
        select(GlobalZoneVisit.id)
        .where(
            GlobalZoneVisit.global_basket_id == GlobalBasket.id,
            GlobalZoneVisit.zone_id.in_(PROCESS_ZONE_IDS),
            GlobalZoneVisit.exit_at.is_not(None),
        )
        .order_by(GlobalZoneVisit.entry_at.desc(), GlobalZoneVisit.visit_no.desc())
        .limit(1)
        .correlate(GlobalBasket)
        .scalar_subquery()
    )
    rows = db.execute(
        select(GlobalBasket.id, GlobalZoneVisit)
        .outerjoin(GlobalZoneVisit, GlobalZoneVisit.id == latest_visit_id)
        .where(GlobalBasket.id.in_(basket_ids))
    )
    return {
        basket_id: visit
        for basket_id, visit in rows
        if visit is not None
    }


def _basket_payload(
    db,
    basket: GlobalBasket,
    last_process_visit: GlobalZoneVisit | None = None,
    *,
    load_last_process_visit: bool = True,
) -> dict:
    state = basket.process_state or {}
    required_zones = list(state.get("required_process_zones") or [])
    public_state = {key: value for key, value in state.items() if not key.startswith("_")}
    if load_last_process_visit:
        last_process_visit = db.scalar(
            select(GlobalZoneVisit)
            .where(
                GlobalZoneVisit.global_basket_id == basket.id,
                GlobalZoneVisit.zone_id.in_(PROCESS_ZONE_IDS),
                GlobalZoneVisit.exit_at.is_not(None),
            )
            .order_by(GlobalZoneVisit.entry_at.desc(), GlobalZoneVisit.visit_no.desc())
            .limit(1)
        )
    last_processed_tank = (
        ZONE_DEFINITIONS.get(last_process_visit.zone_id, {}).get("name")
        if last_process_visit and _visit_duration(last_process_visit) is not None
        else None
    )
    lifo_violation = public_state.get("z1_lifo_violation")
    process_hold = dict(lifo_violation) if isinstance(lifo_violation, dict) else None
    process_hold_reason = None
    if basket.tracking_status == "LIFO_HOLD" or process_hold:
        process_hold_reason = (
            (process_hold or {}).get("reason") or basket.review_reason
        )
    now = utc_now()
    return {
        "basket_id": basket.basket_id,
        "batch_id": basket.batch_id,
        "status": basket.status,
        "tracking_status": basket.tracking_status,
        "process_hold": process_hold,
        "process_hold_reason": process_hold_reason,
        "route_configuration_error": None,
        "current_zone": basket.current_zone,
        "previous_zone": state.get("previous_zone"),
        "current_camera_id": basket.current_camera_id,
        "last_processed_tank": last_processed_tank,
        "confidence": basket.confidence,
        "basket_state": state.get("basket_state"),
        "first_seen_at": basket.first_seen_at.isoformat() if basket.first_seen_at else None,
        "last_seen_at": basket.last_seen_at.isoformat() if basket.last_seen_at else None,
        "completed_at": basket.completed_at.isoformat() if basket.completed_at else None,
        "total_duration_s": _elapsed_seconds(
            basket.first_seen_at, basket.completed_at or now
        ),
        "review_required": basket.review_required,
        "review_reason": basket.review_reason,
        "process_state": public_state,
        "required_process_zones": required_zones,
        "process_route_configured": bool(required_zones),
        "process_route_editable": (
            basket.status == "ACTIVE"
            and basket.current_zone in {"Z1", "Z2", "Z3", None}
            and not set(state.get("visited_zones", [])) & {"Z4", "Z5", "Z6", "Z7"}
        ),
        "required_process_complete": (
            bool(state.get("required_process_complete"))
            and basket.status == "COMPLETED"
            and basket.completed_at is not None
        ),
        "basket_no": state.get("basket_no"),
    }


@router.get("/batches")
def batches(user=Depends(get_current_user)):
    with session_scope() as db:
        batch_rows = list(db.scalars(
            select(GlobalLiveBatch).order_by(
                GlobalLiveBatch.created_at.desc(), GlobalLiveBatch.daily_sequence.desc()
            )
        ))
        batch_ids = [batch.batch_id for batch in batch_rows]
        members_by_batch: dict[str, list[dict]] = {batch_id: [] for batch_id in batch_ids}
        if batch_ids:
            memberships = db.execute(
                select(GlobalLiveBatchMembership, GlobalBasket)
                .join(
                    GlobalBasket,
                    GlobalBasket.id == GlobalLiveBatchMembership.global_basket_id,
                )
                .where(GlobalLiveBatchMembership.batch_id.in_(batch_ids))
                .order_by(GlobalLiveBatchMembership.batch_id, GlobalLiveBatchMembership.slot)
            )
            for membership, basket in memberships:
                members_by_batch[membership.batch_id].append({
                    "slot": membership.slot,
                    "basket_id": basket.basket_id,
                    "status": basket.status,
                    "current_zone": basket.current_zone,
                    "tracking_status": basket.tracking_status,
                })
        return [{
                "batch_id": batch.batch_id,
                "status": batch.status,
                "basket_count": len(members_by_batch[batch.batch_id]),
                "baskets": members_by_batch[batch.batch_id],
                "created_at": batch.created_at.isoformat() if batch.created_at else None,
                "completed_at": batch.completed_at.isoformat() if batch.completed_at else None,
            }
            for batch in batch_rows]


@router.get("/baskets")
def baskets(status: str | None = None, user=Depends(get_current_user)):
    with session_scope() as db:
        query = select(GlobalBasket).order_by(GlobalBasket.first_seen_at.desc())
        if status:
            query = query.where(GlobalBasket.status == status.upper())
        rows = list(db.scalars(query))
        last_visits = _last_process_visits_by_basket(db, [row.id for row in rows])
        return [
            _basket_payload(
                db,
                row,
                last_visits.get(row.id),
                load_last_process_visit=False,
            )
            for row in rows
        ]


@router.get("/baskets/{basket_id}")
def basket_detail(basket_id: str, user=Depends(get_current_user)):
    with session_scope() as db:
        basket = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == basket_id))
        if basket is None:
            raise HTTPException(status_code=404, detail="Basket not found")
        payload = _basket_payload(db, basket)
        visits = list(db.scalars(
            select(GlobalZoneVisit)
            .where(GlobalZoneVisit.global_basket_id == basket.id)
            .order_by(GlobalZoneVisit.entry_at, GlobalZoneVisit.visit_no)
        ))
        events = list(db.scalars(
            select(GlobalBasketEvent)
            .where(GlobalBasketEvent.global_basket_id == basket.id)
            .order_by(GlobalBasketEvent.occurred_at)
        ))
        links = list(db.scalars(
            select(GlobalBasketLink)
            .where(GlobalBasketLink.global_basket_id == basket.id)
            .order_by(GlobalBasketLink.first_seen_at)
        ))
        zone_config_history: list[dict] = []
        if links:
            from sqlalchemy import inspect as _sa_inspect, text as _sa_text
            cam_ids = sorted({link.camera_id for link in links if link.camera_id})
            if cam_ids:
                hist_cols = {
                    c["name"]
                    for c in _sa_inspect(db.get_bind()).get_columns("global_live_zone_config_history")
                }
                if {"version", "archived_at", "points"}.issubset(hist_cols):
                    zone_config_history = [{
                        "camera_id": row.camera_id,
                        "zone_id": row.zone_id,
                        "version": row.version,
                        "name": row.name,
                        "process": row.process,
                        "points": row.points or [],
                        "frame_width": row.frame_width,
                        "frame_height": row.frame_height,
                        "created_at": row.created_at.isoformat() if row.created_at else None,
                        "archived_at": row.archived_at.isoformat() if row.archived_at else None,
                        "reason": row.reason,
                    } for row in db.scalars(
                        select(GlobalLiveZoneConfigHistory)
                        .where(GlobalLiveZoneConfigHistory.camera_id.in_(cam_ids))
                        .order_by(GlobalLiveZoneConfigHistory.archived_at.desc())
                    )]
                elif {"config_version", "current_points", "changed_at"}.issubset(hist_cols):
                    placeholders = ", ".join(f":c{i}" for i in range(len(cam_ids)))
                    params = {f"c{i}": cid for i, cid in enumerate(cam_ids)}
                    rows_legacy = db.execute(
                        _sa_text(
                            f"SELECT camera_id, zone_id, config_version, current_points, "
                            f"frame_width, frame_height, changed_at, change_reason, action "
                            f"FROM global_live_zone_config_history "
                            f"WHERE camera_id IN ({placeholders}) "
                            f"ORDER BY changed_at DESC"
                        ),
                        params,
                    ).mappings().all()
                    for lr in rows_legacy:
                        pts = lr["current_points"]
                        if isinstance(pts, str):
                            try:
                                pts = json.loads(pts)
                            except (ValueError, TypeError):
                                pts = []
                        zone_config_history.append({
                            "camera_id": lr["camera_id"],
                            "zone_id": lr["zone_id"],
                            "version": lr["config_version"],
                            "name": ZONE_DEFINITIONS.get(lr["zone_id"], {}).get("name", lr["zone_id"]),
                            "process": ZONE_DEFINITIONS.get(lr["zone_id"], {}).get("process", ""),
                            "points": pts or [],
                            "frame_width": lr["frame_width"],
                            "frame_height": lr["frame_height"],
                            "created_at": str(lr["changed_at"]) if lr["changed_at"] else None,
                            "archived_at": str(lr["changed_at"]) if lr["changed_at"] else None,
                            "reason": lr["change_reason"] or lr["action"] or "",
                        })

        payload.update({
            "visits": [{
                "camera_id": row.camera_id,
                "zone_id": row.zone_id,
                "process_key": row.process_key,
                "visit_no": row.visit_no,
                "entry_at": row.entry_at.isoformat() if row.entry_at else None,
                "exit_at": row.exit_at.isoformat() if row.exit_at else None,
                "duration_s": row.duration_s,
                "evidence": row.evidence or {},
            } for row in visits],
            "events": [{
                "event_type": row.event_type,
                "camera_id": row.camera_id,
                "zone_id": row.zone_id,
                "occurred_at": row.occurred_at.isoformat() if row.occurred_at else None,
                "detail": row.detail or {},
            } for row in events],
            "links": [{
                "camera_id": row.camera_id,
                "local_track_id": row.local_track_id,
                "link_generation": row.link_generation,
                "link_status": row.link_status,
                "confidence": row.confidence,
                "first_seen_at": row.first_seen_at.isoformat() if row.first_seen_at else None,
                "last_seen_at": row.last_seen_at.isoformat() if row.last_seen_at else None,
                "evidence": row.evidence or {},
            } for row in links],
            "identity_reviews": [{
                "review_key": row.review_key,
                "review_type": row.review_type,
                "status": row.status,
                "candidate_basket_ids": row.candidate_basket_ids or [],
                "reason": row.reason,
                "resolution": row.resolution or {},
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
            } for row in db.scalars(
                select(GlobalIdentityReview)
                .order_by(GlobalIdentityReview.created_at.desc())
            ) if basket.basket_id in (row.candidate_basket_ids or [])],
            "zone_config_history": zone_config_history,
        })
        return payload


@router.get("/baskets/{basket_id}/history")
def basket_history(basket_id: str, user=Depends(get_current_user)):
    with session_scope() as db:
        basket = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == basket_id))
        if basket is None:
            raise HTTPException(status_code=404, detail="Basket not found")
        rows = list(db.scalars(
            select(GlobalBasketEvent)
            .where(GlobalBasketEvent.global_basket_id == basket.id)
            .order_by(GlobalBasketEvent.occurred_at)
        ))
        return [{
            "event_type": event.event_type,
            "camera_id": event.camera_id,
            "zone_id": event.zone_id,
            "occurred_at": event.occurred_at.isoformat(),
            "detail": event.detail or {},
        } for event in rows]


def _review_payload(row: GlobalIdentityReview) -> dict:
    return {
        "id": row.id,
        "review_key": row.review_key,
        "review_type": row.review_type,
        "status": row.status,
        "candidate_basket_ids": row.candidate_basket_ids or [],
        "reason": row.reason,
        "evidence": row.evidence or {},
        "resolution": row.resolution or {},
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
    }


@router.put("/baskets/{basket_id}/route")
def configure_basket_route(
    basket_id: str,
    payload: BasketRouteUpdate,
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    if len(set(payload.required_zones)) != len(payload.required_zones):
        raise HTTPException(status_code=422, detail="required_zones must not contain duplicates")
    if any(zone not in {"Z4", "Z5", "Z6", "Z7"} for zone in payload.required_zones):
        raise HTTPException(status_code=422, detail="required_zones must contain only Z4-Z7")
    try:
        return global_live_coordinator.set_basket_route(
            basket_id,
            payload.required_zones,
            getattr(user, "username", None) or str(getattr(user, "id", "admin")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/identity-reviews")
def identity_reviews(
    status: str = "PENDING",
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        rows = db.scalars(
            select(GlobalIdentityReview)
            .where(GlobalIdentityReview.status == status.upper())
            .order_by(GlobalIdentityReview.created_at.desc())
        )
        return [_review_payload(row) for row in rows]


@router.get("/identity-reviews/{review_id}")
def identity_review(
    review_id: int,
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        row = db.get(GlobalIdentityReview, review_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Identity review not found")
        return _review_payload(row)


@router.post("/identity-reviews/{review_id}/confirm")
def confirm_identity_review(
    review_id: int,
    payload: ReviewResolution,
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    if not payload.basket_id:
        raise HTTPException(status_code=422, detail="basket_id is required")
    try:
        result = global_live_coordinator.resolve_review(review_id, payload.basket_id, True)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Identity review not found")
    return result


@router.post("/identity-reviews/{review_id}/reject")
def reject_identity_review(
    review_id: int,
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    try:
        result = global_live_coordinator.resolve_review(review_id, None, False)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Identity review not found")
    return result


@router.get("/z1-occupants")
def z1_occupants(user=Depends(get_current_user)):
    """Read-only list of ACTIVE baskets currently occupying Z1."""
    return {"items": global_live_coordinator.list_z1_occupants()}


@router.post("/baskets/{basket_id}/reconcile-absent")
def reconcile_basket_absent(
    basket_id: str,
    payload: ReconcileAbsentPayload,
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    """ADMIN/SUPER_ADMIN manual reconciliation for a physically verified absent Z1 basket."""
    if payload.basket_id != basket_id:
        raise HTTPException(status_code=422, detail="Payload basket_id must match URL basket_id.")
    try:
        return global_live_coordinator.reconcile_basket_absent(
            basket_id,
            payload.zone_id,
            reason=payload.reason,
            physical_verification=payload.physical_verification,
            acknowledge_no_auto_exit=payload.acknowledge_no_auto_exit,
            admin_username=getattr(user, "username", None) or str(getattr(user, "id", "admin")),
            admin_id=getattr(user, "id", None),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        detail = str(exc)
        if detail.startswith("INVALID:"):
            detail = detail[len("INVALID:"):]
        raise HTTPException(status_code=422, detail=detail) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/zones/occupancy")
def zone_occupancy(user=Depends(get_current_user)):
    with session_scope() as db:
        return _zone_occupancy(db)


def _zone_occupancy(db) -> list[dict]:
    occupied = {zone_id: [] for zone_id in ZONE_DEFINITIONS}
    baskets = db.scalars(select(GlobalBasket).where(GlobalBasket.status == "ACTIVE"))
    for basket in baskets:
        if basket.current_zone in occupied:
            occupied[basket.current_zone].append(basket.basket_id)
    return [{
        "zone_id": zone_id,
        "name": definition["name"],
        "capacity": int(definition["capacity"]),
        "capacity_configured": True,
        "occupancy": len(occupied[zone_id]),
        "basket_ids": occupied[zone_id],
    } for zone_id, definition in ZONE_DEFINITIONS.items()]


@router.get("/process/status")
def process_status(user=Depends(get_current_user)):
    with session_scope() as db:
        limits = get_duration_limits(db)
        rows = list(db.scalars(select(GlobalBasket).order_by(GlobalBasket.first_seen_at)))
        now = utc_now()
        active_baskets = [row for row in rows if row.status == "ACTIVE"]
        completed_baskets = [
            row for row in rows
            if row.status == "COMPLETED"
            and row.completed_at is not None
            and (row.process_state or {}).get("required_process_complete") is True
        ]
        process_started = lambda row: route_started(
            (row.process_state or {}).get("required_process_zones"),
            (row.process_state or {}).get("visited_zones"),
        )
        in_progress_count = sum(process_started(row) for row in active_baskets)
        pending_count = len(active_baskets) - in_progress_count
        total_elapsed_s = sum(
            elapsed
            for row in rows
            if (elapsed := _elapsed_seconds(
                row.first_seen_at, row.completed_at or now
            )) is not None
        )
        active_elapsed_s = sum(
            elapsed
            for row in active_baskets
            if (elapsed := _elapsed_seconds(row.first_seen_at, now)) is not None
        )
        active_batch_count = db.scalar(
            select(func.count()).select_from(GlobalLiveBatch).where(
                GlobalLiveBatch.status.in_(("FORMING", "FORMED"))
            )
        ) or 0
        last_visits = _last_process_visits_by_basket(
            db, [row.id for row in active_baskets]
        )
        all_visits = list(db.scalars(select(GlobalZoneVisit)))
        visit_durations = [
            _visit_duration_s(visit, now)
            for visit in all_visits
            if visit.entry_at is not None
        ]
        result = {
            "active_batches_count": active_batch_count,
            "active_baskets_count": len(active_baskets),
            "active_baskets": [
                _basket_payload(
                    db,
                    row,
                    last_visits.get(row.id),
                    load_last_process_visit=False,
                )
                for row in active_baskets
            ],
            "completed_count": len(completed_baskets),
            "completed_baskets_count": len(completed_baskets),
            "in_progress_baskets_count": in_progress_count,
            "in_progress_visits_count": sum(
                visit.exit_at is None for visit in all_visits
            ),
            "overdue_visits_count": sum(
                limit_state(_visit_duration_s(visit, utc_now()), limits.get(visit.zone_id)) == "Overdue"
                for visit in all_visits
            ),
            "limit_reached_visits_count": sum(
                limit_state(_visit_duration_s(visit, utc_now()), limits.get(visit.zone_id)) == "Limit Reached"
                for visit in all_visits
            ),
            "pending_process_count": pending_count,
            "identity_hold_count": sum(
                row.tracking_status == "IDENTITY_HOLD" for row in active_baskets
            ),
            "lifo_hold_count": sum(
                row.tracking_status == "LIFO_HOLD" for row in active_baskets
            ),
            "active_process_holds_count": sum(
                row.tracking_status in {"IDENTITY_HOLD", "LIFO_HOLD"}
                for row in active_baskets
            ),
            "baskets_on_hold_count": len({
                row.basket_id for row in rows
                if row.status in {"IDENTITY_HOLD", "LIFO_HOLD", "HOLD"}
                or row.tracking_status in {"IDENTITY_HOLD", "LIFO_HOLD", "HOLD"}
                or bool(row.review_required)
            }),
            "total_elapsed_s": total_elapsed_s,
            "active_elapsed_s": active_elapsed_s,
            "identity_review_count": db.scalar(
                select(func.count()).select_from(GlobalIdentityReview)
                .where(GlobalIdentityReview.status == "PENDING")
            ),
        }
    availability = global_live_coordinator.availability_snapshot()
    result["availability"] = availability
    result["occupancy"] = [
        {
            "zone_id": row["zone_id"],
            "name": ZONE_DEFINITIONS[row["zone_id"]]["name"],
            "capacity": row["capacity"],
            "capacity_configured": row["capacity_configured"],
            "occupancy": row["occupancy"],
            "basket_ids": row["basket_ids"],
        }
        for row in availability
    ]
    return result


@router.get("/process/availability")
def process_availability(user=Depends(get_current_user)):
    return global_live_coordinator.availability_snapshot()


@router.get("/process/availability/history")
def process_availability_history(limit: int = 100, user=Depends(get_current_user)):
    with session_scope() as db:
        rows = db.scalars(
            select(GlobalLiveZoneAvailabilityHistory)
            .order_by(GlobalLiveZoneAvailabilityHistory.updated_at.desc())
            .limit(min(max(limit, 1), 500))
        )
        return [{
            "zone_id": row.zone_id,
            "status": row.status,
            "reason": row.reason,
            "updated_by": row.updated_by,
            "updated_at": row.updated_at.isoformat(),
        } for row in rows]


@router.put("/process/availability/{zone_id}")
def set_process_availability(
    zone_id: str,
    payload: AvailabilityUpdate,
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    try:
        return global_live_coordinator.set_zone_availability(
            zone_id,
            payload.status.strip().upper(),
            payload.reason,
            getattr(user, "username", None) or str(getattr(user, "id", "admin")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/process/capacity/{zone_id}")
def set_process_capacity(
    zone_id: str,
    payload: CapacityUpdate,
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    try:
        return global_live_coordinator.set_zone_capacity(
            zone_id,
            payload.capacity,
            getattr(user, "username", None) or str(getattr(user, "id", "admin")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# ---- Tank-wise duration limit settings ----
class DurationLimitUpdate(BaseModel):
    limit_s: float | None = None   # null = limit remove (Not configured)


@router.get("/process/duration-limits")
def duration_limits(user=Depends(get_current_user)):
    with session_scope() as db:
        return get_duration_limits(db)


@router.put("/process/duration-limits/{zone_id}")
def update_duration_limit(
    zone_id: str,
    payload: DurationLimitUpdate,
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    try:
        with session_scope() as db:
            set_duration_limit(db, zone_id, payload.limit_s,
                               str(getattr(user, "username", None) or user.id))
            db.flush()
            return get_duration_limits(db)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/process/timeline")
def process_timeline(limit: int = 300, user=Depends(get_current_user)):
    with session_scope() as db:
        rows = db.execute(
            select(GlobalBasketEvent, GlobalBasket)
            .join(GlobalBasket, GlobalBasket.id == GlobalBasketEvent.global_basket_id)
            .order_by(GlobalBasketEvent.occurred_at.desc())
            .limit(min(max(limit, 1), 1000))
        )
        return [{
                "basket_id": basket.basket_id,
                "batch_id": basket.batch_id,
                "event_type": row.event_type,
                "camera_id": row.camera_id,
                "zone_id": row.zone_id,
                "occurred_at": row.occurred_at.isoformat(),
                "detail": row.detail or {},
            }
            for row, basket in rows]


def _allocate_report_id(category: str, entity_id: str | None = None, *, new_report: bool = False) -> str:
    if category not in {"BT", "BS"}:
        raise ValueError("Invalid report category")
    day = datetime.now(KOLKATA_TZ).strftime("%Y%m%d")
    prefix = f"RPT {category}-{day}-"
    settings = get_settings()
    output_dir = Path(settings.data_dir) / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    with REPORT_ID_LOCK:
        lock_path = output_dir / "report_registry.lock"
        with lock_path.open("a+b") as lock_file:
            try:
                import msvcrt
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            except (ImportError, OSError):
                pass
            try:
                registry_path = output_dir / "report_registry.json"
                registry = {}
                if registry_path.exists():
                    try:
                        registry = json.loads(registry_path.read_text(encoding="utf-8"))
                    except (json.JSONDecodeError, OSError):
                        registry = {}
                registry_key = f"{category}:{day}:{entity_id or 'GLOBAL'}"
                existing = registry.get(registry_key)
                if existing and not new_report:
                    return existing
                highest = 0
                for value in registry.values():
                    match = re.search(rf"RPT\s*{category}-{day}-(\d{{3}})", str(value))
                    if match:
                        highest = max(highest, int(match.group(1)))
                sequence = highest + 1
                report_id = f"{prefix}{sequence:03d}"
                registry[registry_key] = report_id
                temporary = registry_path.with_suffix(".json.tmp")
                temporary.write_text(
                    json.dumps(registry, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                os.replace(temporary, registry_path)
                return report_id
            finally:
                try:
                    import msvcrt
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                except (ImportError, OSError):
                    pass


def _report_generated_at() -> str:
    return datetime.now(KOLKATA_TZ).isoformat(timespec="seconds")


def _visit_number_label(visit_no: int) -> str:
    if visit_no == 1:
        return "1st Entry"
    if visit_no == 2:
        return "2nd Entry"
    if visit_no == 3:
        return "3rd Entry"
    if 10 <= visit_no % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(visit_no % 10, "th")
    return f"{visit_no}{suffix} Entry"


def _global_report_pdf(report_title: str, entity_label: str, entity_id: str, report_id: str,
                       generated_at: str, sections: list[tuple[str, list[tuple[str, str]]]],
                       tables: list[tuple[str, list[str], list[list[str]]]]) -> bytes:
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    )
    from ..reports.letterhead import build_rcpl_letterhead_flowables, draw_rcpl_footer

    output = BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=17 * mm,
        bottomMargin=17 * mm,
        title=f"RCPL {report_title} - {entity_id}",
        author="ROOTS CAST PRIVATE LIMITED",
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="RCPLTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=16,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#222222"),
        spaceBefore=4,
        spaceAfter=4,
    ))
    styles.add(ParagraphStyle(
        name="RCPLSection",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=13,
        textColor=colors.HexColor("#222222"),
        spaceBefore=8,
        spaceAfter=4,
        keepWithNext=True,
    ))
    styles.add(ParagraphStyle(
        name="RCPLCell",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=6.8,
        leading=8.5,
        textColor=colors.HexColor("#222222"),
        spaceAfter=0,
    ))
    styles.add(ParagraphStyle(
        name="RCPLHeaderCell",
        parent=styles["BodyText"],
        fontName="Helvetica-Bold",
        fontSize=6.8,
        leading=8.5,
        textColor=colors.white,
        spaceAfter=0,
    ))

    story = build_rcpl_letterhead_flowables(styles)
    story.append(Paragraph("PRODUCTION QUALITY & PROCESS RECORD", styles["RCPLTitle"]))
    story.append(Paragraph(escape(report_title), styles["RCPLTitle"]))
    story.append(Spacer(1, 3 * mm))
    info = [
        [entity_label, entity_id],
        ["Report ID", report_id],
        ["Generated At", format_datetime(generated_at)],
        ["Report Type", report_title],
    ]
    info_table = Table(info, colWidths=[40 * mm, 140 * mm])
    info_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#222222")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
    ]))
    story.append(info_table)

    for section_title, fields in sections:
        story.append(Paragraph(escape(section_title), styles["RCPLSection"]))
        section_rows = [
            [Paragraph(escape(str(name)), styles["RCPLCell"]),
             Paragraph(escape(str(value or "Not Available")), styles["RCPLCell"])]
            for name, value in fields
        ]
        section_table = Table(section_rows, colWidths=[55 * mm, 125 * mm], repeatRows=0)
        section_table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(section_table)

    for table_title, headers, rows in tables:
        story.append(Paragraph(escape(table_title), styles["RCPLSection"]))
        data = [[Paragraph(escape(str(value)), styles["RCPLHeaderCell"]) for value in headers]]
        for row in rows:
            data.append([
                Paragraph(escape(str(value if value not in (None, "") else "Not Available")), styles["RCPLCell"])
                for value in row
            ])
        col_count = max(1, len(headers))
        col_widths = [180 * mm / col_count] * col_count
        if col_count == 10:
            col_widths = [22 * mm, 24 * mm, 14 * mm, 18 * mm, 20 * mm, 20 * mm, 16 * mm, 14 * mm, 15 * mm, 17 * mm]
        table = Table(data, colWidths=col_widths, repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#111111")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(table)
        story.append(Spacer(1, 3 * mm))

    doc.build(story, onFirstPage=draw_rcpl_footer, onLaterPages=draw_rcpl_footer)
    return output.getvalue()


@router.get("/records")
def global_live_records(
    search_batch: str | None = None,
    search_basket: str | None = None,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    camera: str | None = None,
    zone: str | None = None,
    process_status: str | None = None,
    tracking_status: str | None = None,
    visit_status: str | None = None,
    duration_status: str | None = None,
    sort_by: str = "entry_time",
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 50,
    user=Depends(get_current_user),
):
    t0 = pytime.monotonic()
    page = max(1, page)
    page_size = min(max(1, page_size), 500)
    try:
        with session_scope() as db:
            all_rows = _main_live_records(
                db,
                search_batch=search_batch,
                search_basket=search_basket,
                q=q,
                date_from=date_from,
                date_to=date_to,
                camera=camera,
                zone=zone,
                process_status=process_status,
                tracking_status=tracking_status,
                visit_status=visit_status,
                duration_status=duration_status,
                sort_by=sort_by,
                sort_dir=sort_dir,
            )
    except HTTPException:
        raise
    except Exception:
        _log.exception("Failed to load /api/global-live/runtime/records")
        raise HTTPException(status_code=500, detail="Unable to load tracked basket records")
    elapsed_ms = round((pytime.monotonic() - t0) * 1000, 1)
    if elapsed_ms > 500:
        _log.warning("Slow /api/global-live/runtime/records response: %.1f ms (rows=%d)", elapsed_ms, len(all_rows))
    total = len(all_rows)
    start = (page - 1) * page_size
    public_rows = [
        {key: value for key, value in row.items() if not key.startswith("_")}
        for row in all_rows[start:start + page_size]
    ]
    return {
        "items": public_rows,
        "rows": public_rows,
        "total": total,
        "filtered_count": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
        "columns": [
            "Batch ID", "Basket ID", "Camera", "Current Zone",
            "Entry Time", "Exit Time", "Actual Time / Duration",
            "Duration Limit", "Process Status", "Tracking Status",
        ],
    }


@router.get("/batches/{batch_id}/details")
def batch_details(batch_id: str, user=Depends(get_current_user)):
    with session_scope() as db:
        batch = db.scalar(select(GlobalLiveBatch).where(GlobalLiveBatch.batch_id == batch_id))
        if batch is None:
            raise HTTPException(status_code=404, detail="Batch not found")
        memberships = db.execute(
            select(GlobalLiveBatchMembership, GlobalBasket)
            .join(GlobalBasket, GlobalBasket.id == GlobalLiveBatchMembership.global_basket_id)
            .where(GlobalLiveBatchMembership.batch_id == batch_id)
            .order_by(GlobalLiveBatchMembership.slot)
        )
        baskets = []
        for membership, basket in memberships:
            last_visit = _latest_visit(db, basket.id)
            baskets.append({
                "slot": membership.slot,
                "basket_id": basket.basket_id,
                "assignment_status": "ASSIGNED",
                "joined_at": membership.joined_at.isoformat(),
                "camera": last_visit.camera_id if last_visit else basket.current_camera_id,
                "zone": _zone_label(last_visit.zone_id if last_visit else basket.current_zone),
                "tracking_status": basket.tracking_status,
                "process_status": basket.status,
            })
        batch_events = list(db.scalars(
            select(GlobalBasketEvent)
            .join(GlobalBasket, GlobalBasket.id == GlobalBasketEvent.global_basket_id)
            .join(GlobalLiveBatchMembership,
                  GlobalLiveBatchMembership.global_basket_id == GlobalBasket.id)
            .where(GlobalLiveBatchMembership.batch_id == batch_id)
            .order_by(GlobalBasketEvent.occurred_at)
        ))
        return {
            "batch_id": batch.batch_id,
            "created_at": batch.created_at.isoformat() if batch.created_at else None,
            "status": batch.status,
            "capacity": 2,
            "confirmed_basket_count": len(baskets),
            "pending_basket_slots": max(0, 2 - len(baskets)),
            "completion_status": "COMPLETED" if batch.status == "COMPLETED" else "IN PROGRESS",
            "baskets": baskets,
            "basket_assignments": baskets,
            "completed_at": batch.completed_at.isoformat() if batch.completed_at else None,
            "alerts": [
                {
                    "basket_id": basket["basket_id"],
                    "tracking_status": basket["tracking_status"],
                    "process_status": basket["process_status"],
                }
                for basket in baskets
                if basket["tracking_status"] != "TRACKING"
                or basket["process_status"] == "HOLD"
            ],
            "event_timeline": [{
                "event_type": event.event_type,
                "camera_id": event.camera_id,
                "zone_id": event.zone_id,
                "occurred_at": event.occurred_at.isoformat(),
                "detail": event.detail or {},
            } for event in batch_events],
            "assignment_history": [{
                "slot": basket["slot"],
                "basket_id": basket["basket_id"],
                "assigned_at": basket["joined_at"],
                "assignment_status": basket["assignment_status"],
            } for basket in baskets],
        }


@router.get("/baskets/{basket_id}/movement-history")
def basket_movement_history(basket_id: str, user=Depends(get_current_user)):
    with session_scope() as db:
        limits = get_duration_limits(db)
        basket = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == basket_id))
        if basket is None:
            raise HTTPException(status_code=404, detail="Basket not found")
        visits = list(db.scalars(
            select(GlobalZoneVisit)
            .where(GlobalZoneVisit.global_basket_id == basket.id)
            .order_by(GlobalZoneVisit.entry_at, GlobalZoneVisit.visit_no)
        ))
        now = utc_now()
        return {
            "basket_id": basket.basket_id,
            "batch_id": basket.batch_id,
            "visits": [{
                "visit_id": visit.id,
                "basket_id": basket.basket_id,
                "batch_id": basket.batch_id,
                "zone_id": visit.zone_id,
                "tank_name": ZONE_DEFINITIONS.get(visit.zone_id, {}).get("name"),
                "camera_id": visit.camera_id,
                "visit_no": visit.visit_no,
                "entry_at": visit.entry_at.isoformat(),
                "exit_at": visit.exit_at.isoformat() if visit.exit_at else None,
                "actual_duration_s": _visit_duration_s(visit, now),
                "allowed_duration_s": limits.get(visit.zone_id),
                "visit_status": _visit_status(visit, now, limits),
                "duration_status": _duration_status(visit, now, limits),
            } for visit in visits],
        }


@router.get("/batches/{batch_id}/report")
def batch_production_report(
    batch_id: str,
    include_advanced: bool = False,
    new_report: bool = False,
    user=Depends(get_current_user),
):
    with session_scope() as db:
        limits = get_duration_limits(db)
        batch = db.scalar(select(GlobalLiveBatch).where(GlobalLiveBatch.batch_id == batch_id))
        if batch is None:
            raise HTTPException(status_code=404, detail="Batch not found")
        memberships = db.execute(
            select(GlobalLiveBatchMembership, GlobalBasket)
            .join(GlobalBasket, GlobalBasket.id == GlobalLiveBatchMembership.global_basket_id)
            .where(GlobalLiveBatchMembership.batch_id == batch_id)
            .order_by(GlobalLiveBatchMembership.slot)
        )
        baskets = []
        total_duration_s = 0.0
        overdue_visits = 0
        identity_hold_count = 0
        completed_baskets = 0
        active_baskets = 0
        now = utc_now()
        movement_history = []
        basket_pk_to_id = {}
        for membership, basket in memberships:
            basket_pk_to_id[basket.id] = basket.basket_id
            visits = list(db.scalars(
                select(GlobalZoneVisit)
                .where(GlobalZoneVisit.global_basket_id == basket.id)
                .order_by(GlobalZoneVisit.entry_at, GlobalZoneVisit.visit_no)
            ))
            state = basket.process_state or {}
            req_zones = list(state.get("required_process_zones") or [])
            visited = list(state.get("visited_zones") or [])
            completed_stages = [z for z in req_zones if z in visited]
            pending_stages = (
                [z for z in req_zones if z not in visited] if req_zones
                else pending_water_stages(visited)
            )
            visit_rows = []
            basket_dur_s = 0.0
            basket_overdue = 0
            for visit in visits:
                dur = _visit_duration_s(visit, now)
                total_duration_s += dur
                basket_dur_s += dur
                dur_status = limit_state(dur, limits.get(visit.zone_id))
                if dur_status == "Overdue":
                    overdue_visits += 1
                    basket_overdue += 1
                v_row = {
                    "basket_id": basket.basket_id,
                    "slot": membership.slot,
                    "zone": _zone_label(visit.zone_id),
                    "zone_id": visit.zone_id,
                    "camera_id": visit.camera_id,
                    "visit_no": visit.visit_no,
                    "entry_at": visit.entry_at.isoformat(),
                    "exit_at": visit.exit_at.isoformat() if visit.exit_at else None,
                    "duration_s": dur,
                    "allowed_duration_s": limits.get(visit.zone_id),
                    "visit_status": _visit_status(visit, now, limits),
                    "duration_status": dur_status,
                }
                visit_rows.append(v_row)
                movement_history.append(v_row)
            if basket.status == "COMPLETED":
                completed_baskets += 1
            elif basket.status == "ACTIVE":
                active_baskets += 1
            if basket.tracking_status in {"IDENTITY_HOLD", "LIFO_HOLD"} or basket.review_required:
                identity_hold_count += 1
            baskets.append({
                "slot": membership.slot,
                "basket_id": basket.basket_id,
                "assigned_at": membership.joined_at.isoformat(),
                "assignment_status": "CONFIRMED",
                "status": basket.status,
                "tracking_status": basket.tracking_status,
                "current_camera": basket.current_camera_id,
                "current_zone": _zone_label(basket.current_zone),
                "required_process_zones": req_zones,
                "completed_stages": completed_stages,
                "pending_stages": pending_stages,
                "total_duration_s": round(basket_dur_s, 2),
                "overdue_visits": basket_overdue,
                "visits": visit_rows,
            })
        movement_history.sort(key=lambda r: (r["entry_at"], r["visit_no"]))

        assignment_history = [{
            "slot": b["slot"],
            "basket_id": b["basket_id"],
            "assigned_at": b["assigned_at"],
            "assignment_status": b["assignment_status"],
        } for b in baskets]

        basket_pks = list(basket_pk_to_id.keys())
        tracker_links = [{
            "basket_id": basket_pk_to_id.get(link.global_basket_id, str(link.global_basket_id)),
            "camera_id": link.camera_id,
            "local_track_id": link.local_track_id,
            "link_generation": link.link_generation,
            "link_status": link.link_status,
            "confidence": link.confidence,
            "first_seen_at": link.first_seen_at.isoformat() if link.first_seen_at else None,
            "last_seen_at": link.last_seen_at.isoformat() if link.last_seen_at else None,
        } for link in (db.scalars(
            select(GlobalBasketLink)
            .where(GlobalBasketLink.global_basket_id.in_(basket_pks))
            .order_by(GlobalBasketLink.first_seen_at, GlobalBasketLink.id)
        ) if basket_pks else [])]

        event_timeline = [{
            "id": event.id,
            "basket_id": basket_pk_to_id.get(event.global_basket_id, ""),
            "event_type": event.event_type,
            "camera_id": event.camera_id,
            "zone_id": event.zone_id,
            "occurred_at": event.occurred_at.isoformat(),
            "detail": event.detail or {},
        } for event in db.scalars(
            select(GlobalBasketEvent)
            .join(GlobalBasket, GlobalBasket.id == GlobalBasketEvent.global_basket_id)
            .join(GlobalLiveBatchMembership,
                  GlobalLiveBatchMembership.global_basket_id == GlobalBasket.id)
            .where(GlobalLiveBatchMembership.batch_id == batch_id)
            .order_by(GlobalBasketEvent.occurred_at, GlobalBasketEvent.id)
        )]

        batch_alerts = [ev for ev in event_timeline if ev["event_type"] in {
            "Z1_LIFO_VIOLATION", "CAPACITY_REJECTED", "TRANSITION_REJECTED", "AMBIGUOUS_IDENTITY",
        }]

        basket_id_set = set(basket_pk_to_id.values())
        recovery_diagnostics = [{
            "id": rev.id,
            "basket_id": ", ".join(str(x) for x in (rev.candidate_basket_ids or [])),
            "camera_id": (rev.evidence or {}).get("camera_id", ""),
            "zone_id": (rev.evidence or {}).get("zone_id", ""),
            "status": rev.status,
            "reason": rev.reason,
            "created_at": rev.created_at.isoformat() if rev.created_at else None,
            "resolved_at": rev.resolved_at.isoformat() if rev.resolved_at else None,
        } for rev in (db.scalars(
            select(GlobalIdentityReview).order_by(GlobalIdentityReview.created_at)
        ) if basket_pks else []) if (
            basket_id_set.intersection(set(rev.candidate_basket_ids or []))
            or set(basket_pks).intersection(set(rev.candidate_basket_ids or []))
        )]

        advanced = {}
        if include_advanced:
            advanced = {
                "event_timeline": event_timeline,
                "assignment_history": assignment_history,
                "tracker_links": tracker_links,
            }
    report_id = _allocate_report_id("BT", batch_id, new_report=new_report)
    generated_at = _report_generated_at()
    completion_pct = 100 if batch.status == "COMPLETED" else round((completed_baskets / 2) * 100)
    return {
        "report_id": report_id,
        "generated_at": generated_at,
        "report_type": "BATCH PRODUCTION REPORT",
        "batch_id": batch.batch_id,
        "batch": {
            "batch_id": batch.batch_id,
            "created_at": batch.created_at.isoformat() if batch.created_at else None,
            "status": batch.status,
            "capacity": 2,
            "confirmed_basket_count": len(baskets),
            "pending_basket_slots": max(0, 2 - len(baskets)),
            "completion_status": "COMPLETED" if batch.status == "COMPLETED" else "IN PROGRESS",
            "completion_percent": completion_pct,
            "completed_at": batch.completed_at.isoformat() if batch.completed_at else None,
        },
        "movement_history": movement_history,
        "assignment_history": assignment_history,
        "tracker_links": tracker_links,
        "event_timeline": event_timeline,
        "recovery_diagnostics": recovery_diagnostics,
        "summary": {
            "total_process_duration_s": round(total_duration_s, 2),
            "completed_baskets": completed_baskets,
            "pending_baskets": max(0, 2 - len(baskets)),
            "active_baskets": active_baskets,
            "overdue_visits": overdue_visits,
            "identity_hold_count": identity_hold_count,
            "alerts": batch_alerts,
        },
        "baskets": baskets,
        "advanced": advanced,
    }


@router.get("/batches/{batch_id}/report.pdf")
def batch_production_report_pdf(
    batch_id: str,
    new_report: bool = False,
    include_advanced: bool = False,
    user=Depends(get_current_user),
):
    data = batch_production_report(
        batch_id=batch_id,
        include_advanced=include_advanced,
        new_report=new_report,
        user=user,
    )
    batch = data["batch"]
    basket_summary_rows = [[
        basket["basket_id"], str(basket["slot"]), basket["current_zone"],
        ", ".join(basket["completed_stages"]) or "None",
        ", ".join(basket["pending_stages"]) or "None",
        str(basket.get("total_duration_s", 0)),
        basket["status"], basket["tracking_status"],
    ] for basket in data["baskets"]]
    detail_rows = [[
        basket["basket_id"], str(basket["slot"]), format_datetime(basket["assigned_at"]),
        basket["assignment_status"], basket.get("current_camera") or "—",
        str(len(basket.get("visits") or [])), str(basket.get("overdue_visits", 0)),
    ] for basket in data["baskets"]]
    movement_rows = [[
        visit["basket_id"], str(visit["slot"]), visit["zone"],
        _visit_number_label(visit["visit_no"]), format_datetime(visit["entry_at"]),
        format_datetime(visit["exit_at"]) if visit["exit_at"] else "In Progress",
        str(round(visit["duration_s"], 2)), visit.get("visit_status", ""),
    ] for visit in data.get("movement_history", [])]
    assignment_rows = [[
        str(row["slot"]), row["basket_id"], format_datetime(row["assigned_at"]), row["assignment_status"],
    ] for row in data.get("assignment_history", [])]
    link_rows = [[
        row["basket_id"], row["camera_id"], row["local_track_id"], row["link_status"],
        str(round(row["confidence"], 3)), format_datetime(row["first_seen_at"]) if row["first_seen_at"] else "—",
    ] for row in data.get("tracker_links", [])]
    event_rows = [[
        format_datetime(row["occurred_at"]), row["basket_id"], row["event_type"],
        row["camera_id"] or "", row["zone_id"] or "", str(row["detail"]),
    ] for row in data.get("event_timeline", [])]
    diag_rows = [[
        row["basket_id"], row["camera_id"], row["zone_id"], row["status"],
        row["reason"] or "", format_datetime(row["created_at"]) if row["created_at"] else "—",
    ] for row in data.get("recovery_diagnostics", [])]
    report_tables = [
        ("3. BASKET-WISE PRODUCTION SUMMARY", [
            "Basket ID", "Slot", "Current Zone", "Completed Stages", "Pending Stages", "Duration (s)", "Process Status", "Tracking Status",
        ], basket_summary_rows),
        ("4. INDIVIDUAL BASKET DETAILS", [
            "Basket ID", "Slot", "Assigned At", "Assignment", "Camera", "Visits", "Overdue",
        ], detail_rows),
        ("5. COMPLETE TANK MOVEMENT HISTORY", [
            "Basket ID", "Slot", "Tank / Zone", "Visit", "Entry", "Exit", "Duration (s)", "Status",
        ], movement_rows),
        ("6. BASKET ASSIGNMENT HISTORY", [
            "Slot", "Basket ID", "Assigned At", "Status",
        ], assignment_rows),
        ("7. ADVANCED TRACKER & IDENTITY LINK HISTORY", [
            "Basket ID", "Camera", "Local Track", "Link Status", "Confidence", "First Seen",
        ], link_rows),
        ("8. COMPLETE AUDIT / EVENT TIMELINE", [
            "Occurred At", "Basket ID", "Event", "Camera", "Zone", "Detail",
        ], event_rows),
        ("9. PROCESS EXCEPTIONS & AUTOMATIC RECOVERY DIAGNOSTICS", [
            "Basket ID", "Camera", "Zone", "Status", "Reason", "Created At",
        ], diag_rows),
    ]
    pdf = _global_report_pdf(
        "BATCH PRODUCTION REPORT",
        "Batch ID",
        batch_id,
        data["report_id"],
        data["generated_at"],
        [
            ("BATCH OVERVIEW", [
                ("Batch Status", batch["status"]),
                ("Production Information", "Database-backed Global LIVE production batch"),
                ("Creation Information", format_datetime(batch["created_at"])),
                ("Created Date and Time", format_datetime(batch["created_at"])),
                ("Batch Capacity", str(batch["capacity"])),
                ("Confirmed Basket Count", str(batch["confirmed_basket_count"])),
                ("Pending Basket Slots", str(batch["pending_basket_slots"])),
                ("Completion Status", batch["completion_status"]),
                ("Identity Confirmation Status",
                 "No Identity Hold" if all(
                     basket["tracking_status"] != "IDENTITY_HOLD"
                     for basket in data["baskets"]
                 ) else "Identity Hold Present"),
                ("Tracking Status", ", ".join(sorted({
                     basket["tracking_status"] for basket in data["baskets"]
                 })) or "Not Available"),
                ("Alerts and Anomalies", "No active alert" if all(
                    basket["tracking_status"] == "TRACKING"
                    for basket in data["baskets"]
                ) else "Review required"),
            ]),
        ],
        report_tables,
    )
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="RCPL_Batch_Report_{batch_id}.pdf"'},
    )


@router.get("/baskets/{basket_id}/report")
def basket_production_report(
    basket_id: str,
    include_advanced: bool = False,
    new_report: bool = False,
    user=Depends(get_current_user),
):
    with session_scope() as db:
        limits = get_duration_limits(db)
        basket = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == basket_id))
        if basket is None:
            raise HTTPException(status_code=404, detail="Basket not found")
        visits = list(db.scalars(
            select(GlobalZoneVisit)
            .where(GlobalZoneVisit.global_basket_id == basket.id)
            .order_by(GlobalZoneVisit.entry_at, GlobalZoneVisit.visit_no)
        ))
        now = utc_now()
        movement = [{
            "zone": _zone_label(visit.zone_id),
            "zone_id": visit.zone_id,
            "camera_id": visit.camera_id,
            "visit_no": visit.visit_no,
            "entry_at": visit.entry_at.isoformat(),
            "exit_at": visit.exit_at.isoformat() if visit.exit_at else None,
            "duration_s": _visit_duration_s(visit, now),
            "allowed_duration_s": limits.get(visit.zone_id),
            "visit_status": _visit_status(visit, now, limits),
            "duration_status": _duration_status(visit, now, limits),
        } for visit in visits]
        state = basket.process_state or {}
        req_zones = list(state.get("required_process_zones") or [])
        visited_zones = list(state.get("visited_zones") or [])
        completed_zones = list(dict.fromkeys(v["zone_id"] for v in movement if v["exit_at"] is not None))
        pending_stages = (
            [z for z in req_zones if z not in visited_zones] if req_zones
            else pending_water_stages(visited_zones)
        )
        overdue_durations = [
            v["duration_s"] - v["allowed_duration_s"] for v in movement
            if v["allowed_duration_s"] is not None and v["duration_s"] > v["allowed_duration_s"]
        ]
        reentry_visits = [v for v in movement if v["visit_no"] > 1]
        basket_alerts = [{
            "event_type": event.event_type,
            "camera_id": event.camera_id,
            "zone_id": event.zone_id,
            "occurred_at": event.occurred_at.isoformat(),
        } for event in db.scalars(
            select(GlobalBasketEvent)
            .where(
                GlobalBasketEvent.global_basket_id == basket.id,
                GlobalBasketEvent.event_type.in_([
                    "Z1_LIFO_VIOLATION", "CAPACITY_REJECTED", "TRANSITION_REJECTED", "AMBIGUOUS_IDENTITY",
                ]),
            )
            .order_by(GlobalBasketEvent.occurred_at)
        )]
        advanced = {}
        if include_advanced:
            advanced = {
                "tracker_links": [{
                    "camera_id": link.camera_id,
                    "local_track_id": link.local_track_id,
                    "link_generation": link.link_generation,
                    "link_status": link.link_status,
                    "confidence": link.confidence,
                    "first_seen_at": link.first_seen_at.isoformat(),
                    "last_seen_at": link.last_seen_at.isoformat(),
                } for link in db.scalars(
                    select(GlobalBasketLink)
                    .where(GlobalBasketLink.global_basket_id == basket.id)
                    .order_by(GlobalBasketLink.first_seen_at)
                )],
                "events": [{
                    "id": event.id,
                    "event_type": event.event_type,
                    "camera_id": event.camera_id,
                    "zone_id": event.zone_id,
                    "occurred_at": event.occurred_at.isoformat(),
                    "detail": event.detail or {},
                } for event in db.scalars(
                    select(GlobalBasketEvent)
                    .where(GlobalBasketEvent.global_basket_id == basket.id)
                    .order_by(GlobalBasketEvent.occurred_at)
                )],
            }
    report_id = _allocate_report_id("BS", basket_id, new_report=new_report)
    generated_at = _report_generated_at()
    return {
        "report_id": report_id,
        "generated_at": generated_at,
        "report_type": "BASKET PRODUCTION REPORT",
        "basket_id": basket.basket_id,
        "basket": {
            "basket_id": basket.basket_id,
            "batch_id": basket.batch_id,
            "current_camera": basket.current_camera_id,
            "current_zone": _zone_label(basket.current_zone),
            "process_status": basket.status,
            "tracking_status": basket.tracking_status,
            "first_seen_at": basket.first_seen_at.isoformat(),
            "last_seen_at": basket.last_seen_at.isoformat(),
            "review_required": basket.review_required,
            "review_reason": basket.review_reason,
        },
        "summary": {
            "total_visits": len(movement),
            "total_duration_s": round(sum(v["duration_s"] for v in movement), 2),
            "completed_zones": completed_zones,
            "current_zone": _zone_label(basket.current_zone),
            "pending_stages": pending_stages,
            "overdue_visits": len(overdue_durations),
            "overdue_duration_s": round(sum(overdue_durations), 2),
            "reentry_count": len(reentry_visits),
            "reentry_zones": list(dict.fromkeys(v["zone_id"] for v in reentry_visits)),
            "tracking_status": basket.tracking_status,
            "identity_review_status": "REVIEW_REQUIRED" if basket.review_required else "CONFIRMED",
            "alerts": basket_alerts,
        },
        "movement_history": movement,
        "advanced": advanced,
    }


@router.get("/baskets/{basket_id}/report.pdf")
def basket_production_report_pdf(
    basket_id: str,
    new_report: bool = False,
    include_advanced: bool = False,
    user=Depends(get_current_user),
):
    data = basket_production_report(
        basket_id=basket_id,
        include_advanced=include_advanced,
        new_report=new_report,
        user=user,
    )
    basket = data["basket"]
    movement_rows = [[
        visit["zone"], _visit_number_label(visit["visit_no"]), visit["camera_id"],
        format_datetime(visit["entry_at"]),
        format_datetime(visit["exit_at"]) if visit["exit_at"] else "In Progress",
        str(round(visit["duration_s"], 2)), str(visit["allowed_duration_s"] if visit["allowed_duration_s"] is not None else "Not configured"),
        visit["visit_status"],
    ] for visit in data["movement_history"]]
    report_tables = [("COMPLETE TANK MOVEMENT HISTORY", [
        "Tank / Zone", "Visit", "Camera", "Entry", "Exit",
        "Duration (s)", "Allowed (s)", "Visit Status",
    ], movement_rows)]
    if include_advanced:
        advanced = data.get("advanced") or {}
        tracker_rows = [[
            row["camera_id"], row["local_track_id"], str(row["link_generation"]),
            row["link_status"], str(row["confidence"]),
            format_datetime(row["first_seen_at"]), format_datetime(row["last_seen_at"]),
        ] for row in advanced.get("tracker_links", [])]
        event_rows = [[
            format_datetime(row["occurred_at"]), row["event_type"], row["camera_id"] or "",
            row["zone_id"] or "", str(row["detail"]),
        ] for row in advanced.get("events", [])]
        report_tables.extend([
            ("ADVANCED TRACKER AND LINK HISTORY", [
                "Camera", "Local Tracker", "Generation", "Link Status",
                "Confidence", "First Seen", "Last Seen",
            ], tracker_rows),
            ("ADVANCED AUDIT / EVENT TIMELINE", [
                "Occurred At", "Event", "Camera", "Zone", "Detail",
            ], event_rows),
        ])
    pdf = _global_report_pdf(
        "BASKET PRODUCTION REPORT",
        "Basket ID",
        basket_id,
        data["report_id"],
        data["generated_at"],
        [
            ("BASKET OVERVIEW", [
                ("Linked Batch ID", basket["batch_id"]),
                ("Current Camera", basket["current_camera"]),
                ("Current Tank / Zone", basket["current_zone"]),
                ("Process Status", basket["process_status"]),
                ("Tracking Status", basket["tracking_status"]),
                ("First Seen", format_datetime(basket["first_seen_at"])),
                ("Last Seen", format_datetime(basket["last_seen_at"])),
                ("Review Required", "YES" if basket["review_required"] else "NO"),
                ("Review Reason", basket["review_reason"]),
                ("Basket Production Information", "Database-backed Global LIVE basket"),
                ("Basket Creation Information", format_datetime(basket["first_seen_at"])),
                ("Total Confirmed Tank Visits", str(len(data["movement_history"]))),
                ("Total Process Duration (s)", str(round(sum(
                    visit["duration_s"] for visit in data["movement_history"]
                ), 2))),
                ("Duration Limit Analysis", "10 Minutes per confirmed visit"),
                ("Tracking History", "Database-backed tracker links and events"),
                ("Identity Review and Confirmation", (
                    "Identity hold review required" if basket["review_required"]
                    else "No identity hold"
                )),
            ]),
        ],
        report_tables,
    )
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="RCPL_Basket_Report_{basket_id}.pdf"'},
    )


@router.get("/reports")
def global_live_report(
    date_from: date | None = None,
    date_to: date | None = None,
    q: str | None = None,
    user=Depends(get_current_user),
):
    return _global_live_report_data(date_from, date_to, q)


@router.get("/reports/export.csv")
def export_global_live_report(
    date_from: date | None = None,
    date_to: date | None = None,
    search_batch: str | None = None,
    search_basket: str | None = None,
    q: str | None = None,
    camera: str | None = None,
    zone: str | None = None,
    process_status: str | None = None,
    tracking_status: str | None = None,
    visit_status: str | None = None,
    duration_status: str | None = None,
    sort_by: str = "entry_time",
    sort_dir: str = "desc",
    scope: str = "all",
    page: int = 1,
    page_size: int = 50,
    user=Depends(get_current_user),
):
    with session_scope() as db:
        rows = _main_live_records(
            db,
            search_batch=search_batch,
            search_basket=search_basket,
            q=q,
            date_from=date_from,
            date_to=date_to,
            camera=camera,
            zone=zone,
            process_status=process_status,
            tracking_status=tracking_status,
            visit_status=visit_status,
            duration_status=duration_status,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
    if scope == "page":
        page = max(1, page)
        page_size = min(max(1, page_size), 500)
        start = (page - 1) * page_size
        rows = rows[start:start + page_size]
    columns = [
        "Batch ID", "Basket ID", "Camera", "Current Zone",
        "Entry Time", "Exit Time", "Actual Time / Duration",
        "Duration Limit", "Process Status", "Tracking Status",
    ]
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(columns)
    writer.writerows(
        [
            format_datetime(row.get(column)) if column in {"Entry Time", "Exit Time"}
            and row.get(column) not in {None, "In Progress"} else
            row.get(column)
            for column in columns
        ]
        for row in rows
    )
    return Response(
        content=output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="rcpl-global-live-report.csv"'
        },
    )


@router.get("/reports/export.xlsx")
def export_global_live_excel(
    date_from: date | None = None,
    date_to: date | None = None,
    search_batch: str | None = None,
    search_basket: str | None = None,
    q: str | None = None,
    camera: str | None = None,
    zone: str | None = None,
    process_status: str | None = None,
    tracking_status: str | None = None,
    visit_status: str | None = None,
    duration_status: str | None = None,
    sort_by: str = "entry_time",
    sort_dir: str = "desc",
    scope: str = "all",
    page: int = 1,
    page_size: int = 50,
    user=Depends(get_current_user),
):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    with session_scope() as db:
        rows = _main_live_records(
            db,
            search_batch=search_batch,
            search_basket=search_basket,
            q=q,
            date_from=date_from,
            date_to=date_to,
            camera=camera,
            zone=zone,
            process_status=process_status,
            tracking_status=tracking_status,
            visit_status=visit_status,
            duration_status=duration_status,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
    if scope == "page":
        page = max(1, page)
        page_size = min(max(1, page_size), 500)
        start = (page - 1) * page_size
        rows = rows[start:start + page_size]
    columns = [
        "Batch ID", "Basket ID", "Camera", "Current Zone",
        "Entry Time", "Exit Time", "Actual Time / Duration",
        "Duration Limit", "Process Status", "Tracking Status",
    ]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Global LIVE"
    sheet.append(columns)
    for row in rows:
        sheet.append([
            format_datetime(row.get(column))
            if column in {"Entry Time", "Exit Time"} and row.get(column) not in {None, "In Progress"}
            else row.get(column)
            for column in columns
        ])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="FC5C02")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for index, column in enumerate(sheet.columns, start=1):
        width = max(len(str(cell.value)) if cell.value is not None else 0 for cell in column)
        sheet.column_dimensions[get_column_letter(index)].width = min(60, max(12, width + 2))
    output = BytesIO()
    workbook.save(output)
    return Response(
        output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="RCPL_Global_LIVE.xlsx"'},
    )


@router.get("/reports/export.pdf")
def export_global_live_pdf(
    date_from: date | None = None,
    date_to: date | None = None,
    search_batch: str | None = None,
    search_basket: str | None = None,
    q: str | None = None,
    camera: str | None = None,
    zone: str | None = None,
    process_status: str | None = None,
    tracking_status: str | None = None,
    visit_status: str | None = None,
    duration_status: str | None = None,
    sort_by: str = "entry_time",
    sort_dir: str = "desc",
    scope: str = "all",
    page: int = 1,
    page_size: int = 50,
    user=Depends(get_current_user),
):
    with session_scope() as db:
        rows = _main_live_records(
            db,
            search_batch=search_batch,
            search_basket=search_basket,
            q=q,
            date_from=date_from,
            date_to=date_to,
            camera=camera,
            zone=zone,
            process_status=process_status,
            tracking_status=tracking_status,
            visit_status=visit_status,
            duration_status=duration_status,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
    if scope == "page":
        page = max(1, page)
        page_size = min(max(1, page_size), 500)
        start = (page - 1) * page_size
        rows = rows[start:start + page_size]
    columns = [
        "Batch ID", "Basket ID", "Camera", "Current Zone",
        "Entry Time", "Exit Time", "Actual Time / Duration",
        "Duration Limit", "Process Status", "Tracking Status",
    ]
    report_id = _allocate_report_id("BT", "GLOBAL")
    generated_at = _report_generated_at()
    rows = [[
        format_datetime(row.get(column))
        if column in {"Entry Time", "Exit Time"} and row.get(column) not in {None, "In Progress"}
        else str(row.get(column) if row.get(column) is not None else "")
        for column in columns
    ] for row in rows]
    pdf = _global_report_pdf(
        "GLOBAL LIVE REPORT",
        "Scope",
        "ALL HISTORICAL + CURRENT RECORDS",
        report_id,
        generated_at,
        [("REPORT INFORMATION", [
            ("Date From", date_from.isoformat() if date_from else "Not Set"),
            ("Date To", date_to.isoformat() if date_to else "Not Set"),
            ("Search", q or "Not Set"),
            ("Record Count", str(len(rows))),
        ])],
        [("GLOBAL LIVE RECORDS", columns, rows)],
    )
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="RCPL_Global_LIVE.pdf"'},
    )


@router.get("/batches/{batch_id}/report.xlsx")
def batch_production_report_excel(
    batch_id: str,
    include_advanced: bool = False,
    user=Depends(get_current_user),
):
    from openpyxl import Workbook
    data = batch_production_report(batch_id=batch_id, include_advanced=include_advanced, user=user)
    workbook = Workbook()
    info = workbook.active
    info.title = "1 Report Information"
    info.append(["Batch ID", "Report ID", "Generated At", "Report Type", "Status", "Completion %"])
    info.append([
        batch_id, data["report_id"], format_datetime(data["generated_at"]),
        data["report_type"], data["batch"]["status"], data["batch"]["completion_percent"],
    ])
    b_ws = workbook.create_sheet("3 Basket Summary")
    b_ws.append(["Basket ID", "Slot", "Current Zone", "Completed Stages", "Pending Stages", "Duration (s)", "Status", "Tracking"])
    for basket in data["baskets"]:
        b_ws.append([
            basket["basket_id"], basket["slot"], basket["current_zone"],
            ", ".join(basket["completed_stages"]) or "None",
            ", ".join(basket["pending_stages"]) or "None",
            basket.get("total_duration_s", 0), basket["status"], basket["tracking_status"],
        ])
    movement = workbook.create_sheet("5 Movement History")
    movement.append(["Batch ID", "Basket ID", "Slot", "Tank / Zone", "Visit", "Entry", "Exit", "Duration (s)", "Status"])
    for visit in data.get("movement_history", []):
        movement.append([
            batch_id, visit["basket_id"], visit["slot"], visit["zone"],
            visit["visit_no"], format_datetime(visit["entry_at"]),
            format_datetime(visit["exit_at"]) if visit["exit_at"] else "In Progress",
            visit["duration_s"], visit.get("visit_status", ""),
        ])
    assign_ws = workbook.create_sheet("6 Assignment History")
    assign_ws.append(["Slot", "Basket ID", "Assigned At", "Status"])
    for row in data.get("assignment_history", []):
        assign_ws.append([row["slot"], row["basket_id"], format_datetime(row["assigned_at"]), row["assignment_status"]])
    link_ws = workbook.create_sheet("7 Tracker Links")
    link_ws.append(["Basket ID", "Camera", "Local Track", "Link Status", "Confidence", "First Seen"])
    for row in data.get("tracker_links", []):
        link_ws.append([row["basket_id"], row["camera_id"], row["local_track_id"], row["link_status"], row["confidence"], format_datetime(row["first_seen_at"]) if row["first_seen_at"] else ""])
    ev_ws = workbook.create_sheet("8 Event Timeline")
    ev_ws.append(["Occurred At", "Basket ID", "Event", "Camera", "Zone", "Detail"])
    for row in data.get("event_timeline", []):
        ev_ws.append([format_datetime(row["occurred_at"]), row["basket_id"], row["event_type"], row["camera_id"] or "", row["zone_id"] or "", str(row["detail"])])
    diag_ws = workbook.create_sheet("9 Recovery Diagnostics")
    diag_ws.append(["Basket ID", "Camera", "Zone", "Status", "Reason", "Created At"])
    for row in data.get("recovery_diagnostics", []):
        diag_ws.append([row["basket_id"], row["camera_id"], row["zone_id"], row["status"], row["reason"] or "", format_datetime(row["created_at"]) if row["created_at"] else ""])
    if include_advanced:
        adv_ws = workbook.create_sheet("Advanced Event Timeline")
        adv_ws.append(["Occurred At", "Basket ID", "Event", "Camera", "Zone", "Detail"])
        for row in (data.get("advanced") or {}).get("event_timeline", []):
            adv_ws.append([format_datetime(row["occurred_at"]), row["basket_id"], row["event_type"], row["camera_id"] or "", row["zone_id"] or "", str(row["detail"])])
    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    workbook.save(output)
    return Response(
        output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="RCPL_Batch_Report_{batch_id}.xlsx"'},
    )


@router.get("/batches/{batch_id}/report.csv")
def batch_production_report_csv(batch_id: str, user=Depends(get_current_user)):
    data = batch_production_report(batch_id=batch_id, include_advanced=False, user=user)
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Batch ID", "Basket ID", "Slot", "Tank / Zone", "Visit", "Entry", "Exit", "Duration (s)"])
    for basket in data["baskets"]:
        for visit in basket["visits"]:
            writer.writerow([
                batch_id, basket["basket_id"], basket["slot"], visit["zone"],
                visit["visit_no"], format_datetime(visit["entry_at"]),
                format_datetime(visit["exit_at"]) if visit["exit_at"] else "In Progress",
                round(visit["duration_s"], 2),
            ])
    return Response(
        output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="RCPL_Batch_Report_{batch_id}.csv"'},
    )


@router.get("/baskets/{basket_id}/report.xlsx")
def basket_production_report_excel(
    basket_id: str,
    include_advanced: bool = False,
    user=Depends(get_current_user),
):
    from openpyxl import Workbook
    data = basket_production_report(basket_id=basket_id, include_advanced=include_advanced, user=user)
    workbook = Workbook()
    info = workbook.active
    info.title = "Basket Summary"
    info.append(["Basket ID", "Linked Batch ID", "Report ID", "Generated At", "Report Type"])
    info.append([
        basket_id, data["basket"]["batch_id"], data["report_id"],
        format_datetime(data["generated_at"]), data["report_type"],
    ])
    movement = workbook.create_sheet("Basket Movement History")
    movement.append([
        "Basket ID", "Tank / Zone", "Visit", "Camera", "Entry", "Exit",
        "Duration (s)", "Allowed (s)", "Visit Status",
    ])
    for visit in data["movement_history"]:
        movement.append([
            basket_id, visit["zone"], visit["visit_no"], visit["camera_id"],
            format_datetime(visit["entry_at"]),
            format_datetime(visit["exit_at"]) if visit["exit_at"] else "In Progress",
            visit["duration_s"], visit["allowed_duration_s"] or "Not configured", visit["visit_status"],
        ])
    if include_advanced:
        adv = data.get("advanced") or {}
        link_ws = workbook.create_sheet("Advanced Tracker Links")
        link_ws.append(["Camera", "Local Tracker", "Generation", "Link Status", "Confidence", "First Seen", "Last Seen"])
        for row in adv.get("tracker_links", []):
            link_ws.append([row["camera_id"], row["local_track_id"], row["link_generation"], row["link_status"], row["confidence"], format_datetime(row["first_seen_at"]), format_datetime(row["last_seen_at"])])
        ev_ws = workbook.create_sheet("Advanced Event Timeline")
        ev_ws.append(["Occurred At", "Event", "Camera", "Zone", "Detail"])
        for row in adv.get("events", []):
            ev_ws.append([format_datetime(row["occurred_at"]), row["event_type"], row["camera_id"] or "", row["zone_id"] or "", str(row["detail"])])
    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    workbook.save(output)
    return Response(
        output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="RCPL_Basket_Report_{basket_id}.xlsx"'},
    )


@router.get("/baskets/{basket_id}/report.csv")
def basket_production_report_csv(basket_id: str, user=Depends(get_current_user)):
    data = basket_production_report(basket_id=basket_id, include_advanced=False, user=user)
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "Basket ID", "Tank / Zone", "Visit", "Camera", "Entry", "Exit",
        "Duration (s)", "Allowed (s)", "Visit Status",
    ])
    for visit in data["movement_history"]:
        writer.writerow([
            basket_id, visit["zone"], visit["visit_no"], visit["camera_id"],
            format_datetime(visit["entry_at"]),
            format_datetime(visit["exit_at"]) if visit["exit_at"] else "In Progress",
            round(visit["duration_s"], 2), visit["allowed_duration_s"] or "Not configured", visit["visit_status"],
        ])
    return Response(
        output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="RCPL_Basket_Report_{basket_id}.csv"'},
    )


LIVE_ALERT_MAX_AGE_S = 24 * 3600


@router.get("/alerts")
def operational_alerts(
    limit: int = 50,
    include_historical: bool = False,
    max_age_hours: float = 24.0,
    user=Depends(get_current_user),
):
    now = utc_now().replace(tzinfo=None)
    cutoff_s = max(0.0, float(max_age_hours) * 3600.0)
    alerts: list[dict] = []

    def _age_meta(dt_val) -> tuple[float | None, bool]:
        if dt_val is None:
            return None, False
        if isinstance(dt_val, str):
            try:
                dt_val = datetime.fromisoformat(dt_val.rstrip("Z"))
            except ValueError:
                return None, False
        age = round(max(0.0, (now - dt_val.replace(tzinfo=None)).total_seconds()), 1)
        return age, age > cutoff_s

    for cam in global_live_runtime.snapshot():
        if cam.get("status") in {"DISCONNECTED", "ERROR"}:
            age_s, _ = _age_meta(cam.get("last_frame_at"))
            alerts.append({
                "alert_type": "CAMERA_OFFLINE",
                "severity": "error" if cam.get("status") == "ERROR" else "warning",
                "status": "ACTIVE",
                "is_historical": False,
                "age_s": age_s,
                "camera_id": cam.get("camera_id"),
                "zone_id": None,
                "message": f"{cam.get('camera_id')} is {cam.get('status')}",
                "occurred_at": format_datetime(cam["last_frame_at"]) if cam.get("last_frame_at") else None,
            })

    with session_scope() as db:
        for item in get_water_status(db):
            age_s, _ = _age_meta(item.get("cycle_started_at"))
            if item["state"] == "REPLACEMENT_DUE":
                alerts.append({
                    "alert_type": "WATER_REPLACEMENT_DUE",
                    "severity": "warning",
                    "status": "ACTIVE",
                    "is_historical": False,
                    "age_s": age_s,
                    "camera_id": item["camera_id"],
                    "zone_id": item["zone_id"],
                    "message": f"{item['tank_name']} ({item['zone_id']}) water replacement due",
                    "occurred_at": format_datetime(item["cycle_started_at"]),
                })
            elif item["state"] == "OVERDUE":
                alerts.append({
                    "alert_type": "WATER_OVERDUE",
                    "severity": "error",
                    "status": "ACTIVE",
                    "is_historical": False,
                    "age_s": age_s,
                    "camera_id": item["camera_id"],
                    "zone_id": item["zone_id"],
                    "message": f"{item['tank_name']} ({item['zone_id']}) water replacement overdue",
                    "occurred_at": format_datetime(item["cycle_started_at"]),
                })
            if item.get("verification_required"):
                alerts.append({
                    "alert_type": "VERIFICATION_REQUIRED",
                    "severity": "warning",
                    "status": "ACTIVE",
                    "is_historical": False,
                    "age_s": age_s,
                    "camera_id": item["camera_id"],
                    "zone_id": item["zone_id"],
                    "message": f"{item['tank_name']} ({item['zone_id']}) water state verification required",
                    "occurred_at": format_datetime(item["cycle_started_at"]),
                })

        ev_rows = db.execute(
            select(GlobalBasketEvent, GlobalBasket.basket_id, GlobalBasket.batch_id)
            .join(GlobalBasket, GlobalBasket.id == GlobalBasketEvent.global_basket_id)
            .where(GlobalBasketEvent.event_type.in_(("TARGET_ZONE_FULL", "VIP_LIFO_ORDER_NOT_SATISFIED")))
            .order_by(GlobalBasketEvent.occurred_at.desc(), GlobalBasketEvent.id.desc())
            .limit(20)
        ).all()
        for ev, b_id, bt_id in ev_rows:
            age_s, is_hist = _age_meta(ev.occurred_at)
            alerts.append({
                "alert_type": ev.event_type,
                "severity": "error",
                "status": "HISTORICAL" if is_hist else "ACTIVE",
                "is_historical": is_hist,
                "age_s": age_s,
                "camera_id": ev.camera_id,
                "zone_id": ev.zone_id,
                "basket_id": b_id,
                "batch_id": bt_id,
                "message": f"{ev.event_type} in {ev.zone_id or '—'} ({ev.camera_id or '—'})",
                "occurred_at": format_datetime(ev.occurred_at) if ev.occurred_at else None,
            })

        pending_reviews = db.execute(
            select(GlobalIdentityReview)
            .where(GlobalIdentityReview.status == "PENDING")
            .order_by(GlobalIdentityReview.created_at.desc())
            .limit(20)
        ).scalars().all()
        for rev in pending_reviews:
            age_s, is_hist = _age_meta(rev.created_at)
            alerts.append({
                "alert_type": "IDENTITY_UNRESOLVED",
                "severity": "warning",
                "status": "HISTORICAL" if is_hist else "ACTIVE",
                "is_historical": is_hist,
                "age_s": age_s,
                "camera_id": (rev.evidence or {}).get("camera_id"),
                "zone_id": (rev.evidence or {}).get("zone_id"),
                "basket_id": ", ".join(rev.candidate_basket_ids or []) or None,
                "batch_id": None,
                "message": rev.reason or "Basket identity unresolved",
                "occurred_at": format_datetime(rev.created_at) if rev.created_at else None,
            })

        failed_ev = db.execute(
            select(BasketImageEvidence)
            .where(BasketImageEvidence.capture_status == "STORAGE_ERROR")
            .order_by(BasketImageEvidence.captured_at.desc())
            .limit(10)
        ).scalars().all()
        for img_ev in failed_ev:
            age_s, is_hist = _age_meta(img_ev.captured_at)
            alerts.append({
                "alert_type": "IMAGE_CAPTURE_FAILED",
                "severity": "error",
                "status": "HISTORICAL" if is_hist else "ACTIVE",
                "is_historical": is_hist,
                "age_s": age_s,
                "camera_id": img_ev.camera_id,
                "zone_id": img_ev.zone_id,
                "basket_id": img_ev.basket_id,
                "batch_id": img_ev.batch_id,
                "message": f"Image capture failed for {img_ev.basket_id or 'UNRESOLVED'} ({img_ev.zone_id})",
                "occurred_at": format_datetime(img_ev.captured_at) if img_ev.captured_at else None,
            })

    q_status = evidence_capture_service.status()
    if q_status.get("dropped_count", 0) > 0:
        alerts.append({
            "alert_type": "EVIDENCE_QUEUE_FULL",
            "severity": "error",
            "status": "ACTIVE",
            "is_historical": False,
            "age_s": 0.0,
            "camera_id": None,
            "zone_id": None,
            "message": f"Evidence queue dropped {q_status['dropped_count']} event(s)",
            "occurred_at": None,
        })

    deduped: list[dict] = []
    seen_keys: set[tuple] = set()
    for item in alerts:
        key = (item.get("alert_type"), item.get("camera_id"), item.get("zone_id"), item.get("basket_id"))
        if key not in seen_keys:
            seen_keys.add(key)
            deduped.append(item)

    historical_count = sum(1 for item in deduped if item.get("is_historical"))
    visible = deduped if include_historical else [item for item in deduped if not item.get("is_historical")]
    items_out = visible[:max(1, min(limit, 100))]
    active_items = [
        item for item in items_out
        if not item.get("is_historical") and str(item.get("status") or "").upper() not in {"RESOLVED", "HISTORICAL"}
    ]
    critical_count = sum(
        1 for item in active_items if str(item.get("severity") or "").upper() in {"ERROR", "CRITICAL"}
    )
    warning_count = sum(
        1 for item in active_items if str(item.get("severity") or "").upper() == "WARNING"
    )

    return {
        "items": items_out,
        "historical_count": historical_count,
        "include_historical": include_historical,
        "summary": {
            "critical": critical_count,
            "warning": warning_count,
            "active": len(active_items),
            "total_visible": len(items_out),
        },
    }


@router.get("/movement-evidence")
def global_live_movement_evidence(
    q: str | None = None,
    zone: str | None = None,
    event_type: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 10,
    user=Depends(get_current_user),
):
    """Confirmed ZONE_ENTER / ZONE_EXIT movement events paired with saved image evidence."""
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from must not be after date_to")
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    t0 = pytime.monotonic()

    try:
        with session_scope() as db:
            stmt = (
                select(GlobalBasketEvent, GlobalBasket)
                .join(GlobalBasket, GlobalBasket.id == GlobalBasketEvent.global_basket_id)
                .where(GlobalBasketEvent.event_type.in_(("ZONE_ENTER", "ZONE_EXIT")))
            )
            if zone:
                stmt = stmt.where(GlobalBasketEvent.zone_id == zone.strip().upper())
            if event_type:
                stmt = stmt.where(GlobalBasketEvent.event_type == event_type.strip().upper())
            if date_from:
                stmt = stmt.where(GlobalBasketEvent.occurred_at >= datetime.combine(date_from, time.min))
            if date_to:
                stmt = stmt.where(GlobalBasketEvent.occurred_at < datetime.combine(date_to + timedelta(days=1), time.min))
            if q and q.strip():
                term = f"%{q.strip()}%"
                stmt = stmt.where(
                    or_(
                        GlobalBasket.basket_id.ilike(term),
                        GlobalBasket.batch_id.ilike(term),
                    )
                )

            order_col = GlobalBasketEvent.occurred_at.asc() if sort_dir.lower() == "asc" else GlobalBasketEvent.occurred_at.desc()
            id_col = GlobalBasketEvent.id.asc() if sort_dir.lower() == "asc" else GlobalBasketEvent.id.desc()

            total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
            offset = (page - 1) * page_size
            rows = db.execute(stmt.order_by(order_col, id_col).offset(offset).limit(page_size)).all()

            ev_keys = [ev.event_key for ev, _ in rows if ev.event_key]
            evidence_map: dict[str, BasketImageEvidence] = {}
            if ev_keys:
                ev_rows = db.scalars(
                    select(BasketImageEvidence).where(BasketImageEvidence.event_key.in_(ev_keys))
                ).all()
                evidence_map = {er.event_key: er for er in ev_rows}

            items = []
            for ev, basket in rows:
                detail = ev.detail if isinstance(ev.detail, dict) else {}
                er = evidence_map.get(ev.event_key)
                if ev.event_type == "ZONE_ENTER":
                    source_zone = detail.get("previous_zone") or detail.get("source_zone") or "—"
                    dest_zone = ev.zone_id or "—"
                else:
                    source_zone = ev.zone_id or "—"
                    dest_zone = detail.get("next_zone") or detail.get("destination_zone") or "—"

                evidence_payload = None
                if er is not None:
                    file_exists = False
                    if er.capture_status == "SAVED" and er.file_path:
                        try:
                            from .evidence import _resolve_evidence_file
                            candidate, path_err = _resolve_evidence_file(er)
                            file_exists = (not path_err) and candidate is not None and candidate.is_file()
                        except Exception:
                            file_exists = False
                    is_saved = er.capture_status == "SAVED" and file_exists
                    is_missing_file = er.capture_status == "SAVED" and not file_exists
                    is_capture_failed = er.capture_status in {"STORAGE_ERROR", "MISSING_FRAME"}
                    display_capture_status = (
                        "MISSING_EVIDENCE"
                        if is_missing_file
                        else ("IMAGE_CAPTURE_FAILED" if is_capture_failed else er.capture_status)
                    )
                    evidence_payload = {
                        "id": er.id,
                        "evidence_id": er.id,
                        "capture_status": display_capture_status,
                        "raw_capture_status": er.capture_status,
                        "image_url": f"/api/global-live/evidence/image/{er.id}" if is_saved else None,
                        "width": er.width,
                        "height": er.height,
                        "resolution": f"{er.width}x{er.height}" if er.width and er.height else None,
                        "captured_at": format_datetime(er.captured_at) if er.captured_at else None,
                        "event_type": er.event_type,
                        "zone_id": er.zone_id,
                        "camera_id": er.camera_id,
                    }

                items.append({
                    "id": ev.id,
                    "event_key": ev.event_key,
                    "event_time": format_datetime(ev.occurred_at) if ev.occurred_at else None,
                    "event_time_iso": ev.occurred_at.isoformat() if ev.occurred_at else None,
                    "batch_id": basket.batch_id or "—",
                    "basket_id": basket.basket_id,
                    "event_type": ev.event_type,
                    "source_zone": source_zone,
                    "destination_zone": dest_zone,
                    "zone_id": ev.zone_id,
                    "camera_id": ev.camera_id or "—",
                    "process_status": basket.status or "—",
                    "visit_no": detail.get("visit_no"),
                    "evidence": evidence_payload,
                })
    except HTTPException:
        raise
    except Exception:
        _log.exception("Failed to load /api/global-live/runtime/movement-evidence")
        raise HTTPException(status_code=500, detail="Unable to load live basket movement & evidence")

    elapsed_ms = round((pytime.monotonic() - t0) * 1000, 1)
    if elapsed_ms > 500:
        _log.warning("Slow /api/global-live/runtime/movement-evidence response: %.1f ms", elapsed_ms)

    return {
        "items": items,
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "pages": max(1, (int(total) + page_size - 1) // page_size),
    }
