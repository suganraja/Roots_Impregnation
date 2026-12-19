"""Authenticated Global LIVE monitoring, identity, process, and report APIs."""
import csv
from datetime import date, datetime, time
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from .auth import get_current_user, require_roles
from ..database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalLiveZoneAvailabilityHistory,
    GlobalZoneVisit,
)
from ..database.session import session_scope
from ..services.global_live_coordinator import global_live_coordinator
from ..services.global_live_runtime import CAMERA_IDS, global_live_runtime
from ..core.time_utils import utc_now, ist_iso
from ..zones.store import ZONE_DEFINITIONS

router = APIRouter(
    prefix="/api/global-live/runtime",
    tags=["global-live-runtime"],
    dependencies=[Depends(get_current_user)],
)


@router.get("/cameras")
def runtime_cameras(user=Depends(get_current_user)):
    return global_live_runtime.snapshot()


@router.get("/cameras/{camera_id}")
def runtime_camera(camera_id: str, user=Depends(get_current_user)):
    if camera_id not in CAMERA_IDS:
        raise HTTPException(status_code=404, detail="Global LIVE camera not found")
    return global_live_runtime.snapshot(camera_id)[0]


class ReviewResolution(BaseModel):
    basket_id: str | None = Field(default=None, min_length=1, max_length=40)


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
    if {"Z6", "Z7"}.issubset(required_zones):
        return "INVALID_ROUTE"
    if state.get("z1_lifo_violation") or basket.tracking_status == "LIFO_HOLD":
        return "LIFO_HOLD"
    closed_zones = {
        visit.zone_id for visit in visits if _visit_duration(visit) is not None
    }
    drain_zone = "Z2" if state.get("basket_no") == 2 else "Z3"
    completed = (
        basket.status == "COMPLETED"
        and basket.completed_at is not None
        and bool(required_zones)
        and state.get("required_process_complete") is True
        and required_zones.issubset(closed_zones)
        and {"Z1", drain_zone}.issubset(closed_zones)
    )
    if completed:
        return "COMPLETED"
    if basket.tracking_status == "IDENTITY_HOLD":
        return "IDENTITY_HOLD"
    if required_zones.intersection(visited_zones):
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
            "YES"
            if required_zones
            and _report_status(basket, state, visits) == "COMPLETED"
            else "NO" if required_zones else "NOT CONFIGURED"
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
        "route_configuration_error": (
            "Z6 and Z7 are alternative routes and cannot both be required."
            if {"Z6", "Z7"}.issubset(set(required_zones))
            else None
        ),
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
            and not {"Z6", "Z7"}.issubset(set(required_zones))
            if required_zones else None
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
        payload.update({
            "visits": [{
                "camera_id": row.camera_id,
                "zone_id": row.zone_id,
                "process_key": row.process_key,
                "visit_no": row.visit_no,
                "entry_at": row.entry_at.isoformat(),
                "exit_at": row.exit_at.isoformat() if row.exit_at else None,
                "duration_s": row.duration_s,
                "evidence": row.evidence or {},
            } for row in visits],
            "events": [{
                "event_type": row.event_type,
                "camera_id": row.camera_id,
                "zone_id": row.zone_id,
                "occurred_at": row.occurred_at.isoformat(),
                "detail": row.detail or {},
            } for row in events],
            "links": [{
                "camera_id": row.camera_id,
                "local_track_id": row.local_track_id,
                "link_generation": row.link_generation,
                "link_status": row.link_status,
                "confidence": row.confidence,
                "first_seen_at": row.first_seen_at.isoformat(),
                "last_seen_at": row.last_seen_at.isoformat(),
                "evidence": row.evidence or {},
            } for row in links],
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
    if {"Z6", "Z7"}.issubset(payload.required_zones):
        raise HTTPException(
            status_code=422,
            detail="Z6 and Z7 are alternative routes and cannot both be selected",
        )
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
        rows = list(db.scalars(select(GlobalBasket).order_by(GlobalBasket.first_seen_at)))
        now = utc_now()
        active_baskets = [row for row in rows if row.status == "ACTIVE"]
        completed_baskets = [
            row for row in rows
            if row.status == "COMPLETED"
            and row.completed_at is not None
            and (row.process_state or {}).get("required_process_complete") is True
            and not {"Z6", "Z7"}.issubset(
                set((row.process_state or {}).get("required_process_zones") or [])
            )
        ]
        process_started = lambda row: bool(
            set((row.process_state or {}).get("required_process_zones") or [])
            & set((row.process_state or {}).get("visited_zones") or [])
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
            "pending_process_count": pending_count,
            "identity_hold_count": sum(
                row.tracking_status == "IDENTITY_HOLD" for row in active_baskets
            ),
            "lifo_hold_count": sum(
                row.tracking_status == "LIFO_HOLD" for row in active_baskets
            ),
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
    q: str | None = None,
    user=Depends(get_current_user),
):
    report = _global_live_report_data(date_from, date_to, q)
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(report["columns"])
    writer.writerows(
        [
            ist_iso(row.get(column)) if column in {"Entry", "Exit"} and row.get(column) else
            row.get(column)
            for column in report["columns"]
        ]
        for row in report["rows"]
    )
    return Response(
        content=output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="rcpl-global-live-report.csv"'
        },
    )
