"""Authenticated Global LIVE monitoring, identity, process, and report APIs."""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .auth import get_current_user, require_roles
from ..database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalZoneCapacity,
    GlobalLiveZoneAvailabilityHistory,
    GlobalZoneVisit,
)
from ..database.session import session_scope
from ..services.global_live_coordinator import global_live_coordinator
from ..services.global_live_runtime import CAMERA_IDS, global_live_runtime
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


def _basket_payload(db, basket: GlobalBasket) -> dict:
    state = basket.process_state or {}
    required_zones = list(state.get("required_process_zones") or [])
    public_state = {key: value for key, value in state.items() if not key.startswith("_")}
    return {
        "basket_id": basket.basket_id,
        "batch_id": basket.batch_id,
        "status": basket.status,
        "tracking_status": basket.tracking_status,
        "current_zone": basket.current_zone,
        "current_camera_id": basket.current_camera_id,
        "confidence": basket.confidence,
        "basket_state": state.get("basket_state"),
        "first_seen_at": basket.first_seen_at.isoformat() if basket.first_seen_at else None,
        "last_seen_at": basket.last_seen_at.isoformat() if basket.last_seen_at else None,
        "completed_at": basket.completed_at.isoformat() if basket.completed_at else None,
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
            bool(state.get("required_process_complete")) and basket.status == "COMPLETED"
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
        result = []
        for batch in batch_rows:
            memberships = list(db.scalars(
                select(GlobalLiveBatchMembership)
                .where(GlobalLiveBatchMembership.batch_id == batch.batch_id)
                .order_by(GlobalLiveBatchMembership.slot)
            ))
            member_rows = []
            for membership in memberships:
                basket = db.get(GlobalBasket, membership.global_basket_id)
                if basket is None:
                    continue
                member_rows.append({
                    "slot": membership.slot,
                    "basket_id": basket.basket_id,
                    "status": basket.status,
                    "current_zone": basket.current_zone,
                    "tracking_status": basket.tracking_status,
                })
            result.append({
                "batch_id": batch.batch_id,
                "status": batch.status,
                "basket_count": len(member_rows),
                "baskets": member_rows,
                "created_at": batch.created_at.isoformat() if batch.created_at else None,
                "completed_at": batch.completed_at.isoformat() if batch.completed_at else None,
            })
        return result


@router.get("/baskets")
def baskets(status: str | None = None, user=Depends(get_current_user)):
    with session_scope() as db:
        query = select(GlobalBasket).order_by(GlobalBasket.first_seen_at.desc())
        if status:
            query = query.where(GlobalBasket.status == status.upper())
        rows = list(db.scalars(query))
        return [_basket_payload(db, row) for row in rows]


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
    try:
        return global_live_coordinator.set_basket_route(
            basket_id,
            payload.required_zones,
            getattr(user, "username", None) or str(getattr(user, "id", "admin")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/identity-reviews")
def identity_reviews(status: str = "PENDING", user=Depends(get_current_user)):
    with session_scope() as db:
        rows = db.scalars(
            select(GlobalIdentityReview)
            .where(GlobalIdentityReview.status == status.upper())
            .order_by(GlobalIdentityReview.created_at.desc())
        )
        return [_review_payload(row) for row in rows]


@router.get("/identity-reviews/{review_id}")
def identity_review(review_id: int, user=Depends(get_current_user)):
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
        occupied = {zone_id: [] for zone_id in ZONE_DEFINITIONS}
        baskets = db.scalars(select(GlobalBasket).where(GlobalBasket.status == "ACTIVE"))
        for basket in baskets:
            if basket.current_zone in occupied:
                occupied[basket.current_zone].append(basket.basket_id)
        result = []
        for zone_id, definition in ZONE_DEFINITIONS.items():
            capacity_row = db.get(GlobalZoneCapacity, zone_id)
            capacity = int(capacity_row.capacity) if capacity_row else None
            result.append({
                "zone_id": zone_id,
                "name": definition["name"],
                "capacity": capacity,
                "capacity_configured": capacity is not None,
                "occupancy": len(occupied[zone_id]),
                "basket_ids": occupied[zone_id],
            })
        return result


@router.get("/process/status")
def process_status(user=Depends(get_current_user)):
    with session_scope() as db:
        rows = list(db.scalars(select(GlobalBasket).order_by(GlobalBasket.first_seen_at)))
        return {
            "active_baskets": [_basket_payload(db, row) for row in rows if row.status == "ACTIVE"],
            "completed_count": sum(row.status == "COMPLETED" for row in rows),
            "identity_review_count": db.scalar(
                select(func.count()).select_from(GlobalIdentityReview)
                .where(GlobalIdentityReview.status == "PENDING")
            ),
            "occupancy": zone_occupancy(),
            "availability": global_live_coordinator.availability_snapshot(),
        }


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
        rows = db.scalars(
            select(GlobalBasketEvent).order_by(GlobalBasketEvent.occurred_at.desc()).limit(min(max(limit, 1), 1000))
        )
        result = []
        for row in rows:
            basket = db.get(GlobalBasket, row.global_basket_id)
            if basket is None:
                continue
            result.append({
                "basket_id": basket.basket_id,
                "batch_id": basket.batch_id,
                "event_type": row.event_type,
                "camera_id": row.camera_id,
                "zone_id": row.zone_id,
                "occurred_at": row.occurred_at.isoformat(),
                "detail": row.detail or {},
            })
        return result


@router.get("/reports")
def global_live_report(user=Depends(get_current_user)):
    labels = [
        "Batch ID", "Basket ID", "Zone Name", "Last Processed Tank",
        "Required Process Complete", "Entry", "Exit", "Actual",
        "Total Duration", "Tracking", "Status",
    ]
    with session_scope() as db:
        baskets = list(db.scalars(select(GlobalBasket).order_by(GlobalBasket.first_seen_at)))
        rows = []
        now = datetime.utcnow()
        for basket in baskets:
            visits = list(db.scalars(
                select(GlobalZoneVisit)
                .where(GlobalZoneVisit.global_basket_id == basket.id)
                .order_by(GlobalZoneVisit.entry_at)
            ))
            last_visit = visits[-1] if visits else None
            last_zone = last_visit.zone_id if last_visit else None
            process_visits = [visit for visit in visits if visit.zone_id in {"Z4", "Z5", "Z6", "Z7"}]
            last_process_visit = process_visits[-1] if process_visits else None
            duration = (basket.completed_at or now) - basket.first_seen_at
            state = basket.process_state or {}
            required_zones = list(state.get("required_process_zones") or [])
            required_complete = (
                "YES" if required_zones and basket.status == "COMPLETED"
                and bool(state.get("required_process_complete"))
                else "NO" if required_zones
                else "NOT CONFIGURED"
            )
            actual = (
                max(0.0, ((last_visit.exit_at or now) - last_visit.entry_at).total_seconds())
                if last_visit else None
            )
            rows.append({
                "Batch ID": basket.batch_id,
                "Basket ID": basket.basket_id,
                "Zone Name": ZONE_DEFINITIONS.get(last_zone, {}).get("name") if last_zone else None,
                "Last Processed Tank": (
                    ZONE_DEFINITIONS.get(last_process_visit.zone_id, {}).get("name")
                    if last_process_visit else None
                ),
                "Required Process Complete": required_complete,
                "Entry": basket.first_seen_at.isoformat() if basket.first_seen_at else None,
                "Exit": basket.completed_at.isoformat() if basket.completed_at else None,
                "Actual": actual,
                "Total Duration": max(0.0, duration.total_seconds()),
                "Tracking": basket.tracking_status,
                "Status": basket.status,
            })
    return {"columns": labels, "rows": rows}
