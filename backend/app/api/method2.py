"""Authenticated Method 2 (Pre-Assigned Batch Queue + Zone Waiting State) REST APIs."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import get_current_user, require_roles
from ..core.time_utils import utc_now
from ..database.method2_models import (
    Method2ExceptionEvent,
    Method2ExpectedRoute,
    Method2Z1PendingBasket,
    Method2ZoneQueueItem,
)
from ..database.session import session_scope
from ..services import method2_engine

router = APIRouter(
    prefix="/api/method2",
    tags=["method2-queue"],
    dependencies=[Depends(get_current_user)],
)


class Z1FirstBody(BaseModel):
    camera_id: str = Field(default="CAM-01", max_length=40)
    temp_track_id: str = Field(min_length=1, max_length=120)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class Z1ConfirmPairBody(BaseModel):
    first_temp_track_id: str = Field(min_length=1, max_length=120)
    second_temp_track_id: str = Field(min_length=1, max_length=120)
    batch_id: str = Field(min_length=1, max_length=40)
    basket1_id: str = Field(min_length=1, max_length=40)
    basket2_id: str = Field(min_length=1, max_length=40)
    route_1: list[str] | None = None
    route_2: list[str] | None = None
    optional_zones: list[str] | None = None


class ZoneEntryBody(BaseModel):
    camera_id: str = Field(min_length=1, max_length=40)
    batch_id: str | None = Field(default=None, max_length=40)
    basket_id: str | None = Field(default=None, max_length=40)
    temp_track_id: str | None = Field(default=None, max_length=120)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class ZoneExitBody(BaseModel):
    batch_id: str = Field(min_length=1, max_length=40)
    basket_id: str = Field(min_length=1, max_length=40)


class ResolveExceptionBody(BaseModel):
    status: str = Field(pattern="^(ACKNOWLEDGED|RESOLVED)$")
    resolution_note: str = Field(default="", max_length=400)


class TimeoutCheckBody(BaseModel):
    timeout_seconds: int = Field(default=method2_engine.DEFAULT_Z1_SECOND_BASKET_TIMEOUT_S, ge=60, le=86400)


@router.get("/dashboard")
def method2_dashboard():
    with session_scope() as db:
        return method2_engine.get_method2_dashboard_snapshot(db)


@router.get("/vip-tank")
def method2_vip_tank():
    with session_scope() as db:
        snap = method2_engine.get_method2_dashboard_snapshot(db)
        return snap["vip_tank"]


@router.get("/zones")
def method2_zones():
    with session_scope() as db:
        return {"zones": [method2_engine.get_zone_queue_snapshot(db, z) for z in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7")]}


@router.get("/zones/{zone_id}/queue")
def method2_zone_queue(zone_id: str):
    zid = zone_id.upper()
    if zid not in {"Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7"}:
        raise HTTPException(status_code=404, detail="Unknown zone")
    with session_scope() as db:
        return method2_engine.get_zone_queue_snapshot(db, zid)


@router.get("/batches")
def method2_batches():
    with session_scope() as db:
        return {"batches": method2_engine.get_method2_dashboard_snapshot(db)["batches"]}


@router.get("/batches/{batch_id}")
def method2_batch_detail(batch_id: str):
    with session_scope() as db:
        steps = list(db.scalars(
            select(Method2ExpectedRoute)
            .where(Method2ExpectedRoute.batch_id == batch_id)
            .order_by(Method2ExpectedRoute.basket_id.asc(), Method2ExpectedRoute.sequence_no.asc())
        ))
        if not steps:
            raise HTTPException(status_code=404, detail="Method 2 batch route not found")
        total_mandatory = sum(1 for s in steps if s.is_mandatory)
        done_mandatory = sum(1 for s in steps if s.is_mandatory and s.route_status == "COMPLETED")
        return {
            "batch_id": batch_id,
            "baskets": sorted({s.basket_id for s in steps}),
            "status": "COMPLETED" if total_mandatory > 0 and done_mandatory >= total_mandatory else "ACTIVE",
            "routes": [
                {
                    "basket_id": s.basket_id,
                    "zone_id": s.zone_id,
                    "sequence_no": s.sequence_no,
                    "is_mandatory": s.is_mandatory,
                    "route_status": s.route_status,
                    "entered_at": s.entered_at.isoformat() if s.entered_at else None,
                    "exited_at": s.exited_at.isoformat() if s.exited_at else None,
                    "duration_s": s.duration_s,
                }
                for s in steps
            ],
        }


@router.get("/baskets/{basket_id}")
def method2_basket_detail(basket_id: str):
    with session_scope() as db:
        steps = list(db.scalars(
            select(Method2ExpectedRoute)
            .where(Method2ExpectedRoute.basket_id == basket_id)
            .order_by(Method2ExpectedRoute.sequence_no.asc())
        ))
        if not steps:
            raise HTTPException(status_code=404, detail="Method 2 basket route not found")
        q_items = list(db.scalars(
            select(Method2ZoneQueueItem)
            .where(Method2ZoneQueueItem.basket_id == basket_id)
            .order_by(Method2ZoneQueueItem.id.asc())
        ))
        return {
            "basket_id": basket_id,
            "batch_id": steps[0].batch_id,
            "expected_route": [
                {"zone_id": s.zone_id, "sequence_no": s.sequence_no, "is_mandatory": s.is_mandatory, "route_status": s.route_status, "duration_s": s.duration_s}
                for s in steps
            ],
            "queue_history": [
                {"zone_id": q.zone_id, "queue_state": q.queue_state, "queue_position": q.queue_position, "entry_at": q.entry_at.isoformat() if q.entry_at else None, "exit_at": q.exit_at.isoformat() if q.exit_at else None, "duration_s": q.duration_s}
                for q in q_items
            ],
        }


@router.get("/exceptions")
def method2_exceptions(status: str = "OPEN"):
    st = status.upper()
    with session_scope() as db:
        rows = list(db.scalars(
            select(Method2ExceptionEvent)
            .where(Method2ExceptionEvent.status == st)
            .order_by(Method2ExceptionEvent.occurred_at.desc())
            .limit(100)
        ))
        return {
            "exceptions": [
                {
                    "id": e.id, "exception_type": e.exception_type, "zone_id": e.zone_id,
                    "batch_id": e.batch_id, "basket_id": e.basket_id, "temp_track_id": e.temp_track_id,
                    "reason": e.reason, "status": e.status, "resolution_note": e.resolution_note,
                    "resolved_by": e.resolved_by, "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None,
                }
                for e in rows
            ]
        }


@router.post("/exceptions/{exc_id}/resolve")
def resolve_exception(
    exc_id: int,
    body: ResolveExceptionBody,
    actor=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        exc = db.get(Method2ExceptionEvent, exc_id)
        if exc is None:
            raise HTTPException(status_code=404, detail="Exception not found")
        exc.status = body.status
        exc.resolution_note = body.resolution_note.strip()
        exc.resolved_by = actor.username
        exc.resolved_at = utc_now()
        return {"resolved": True, "id": exc.id, "status": exc.status}


@router.post("/vip-tank/check-timeouts")
def check_z1_timeouts(
    body: TimeoutCheckBody,
    actor=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        flagged = method2_engine.handle_z1_timeouts(db, timeout_seconds=body.timeout_seconds)
        return {"flagged_count": len(flagged), "flagged_ids": flagged}


@router.post("/z1/first")
def api_register_z1_first(
    body: Z1FirstBody,
    actor=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        pending = method2_engine.register_z1_first_basket(
            db, body.camera_id, body.temp_track_id, confidence=body.confidence
        )
        return {"id": pending.id, "temp_track_id": pending.temp_track_id, "status": pending.status, "original_entry_at": pending.original_entry_at.isoformat()}


@router.post("/z1/confirm-pair")
def api_confirm_z1_pair(
    body: Z1ConfirmPairBody,
    actor=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        try:
            return method2_engine.confirm_z1_pair_and_create_batch(
                db,
                first_temp_track_id=body.first_temp_track_id,
                second_temp_track_id=body.second_temp_track_id,
                batch_id=body.batch_id,
                basket1_id=body.basket1_id,
                basket2_id=body.basket2_id,
                route_1=body.route_1,
                route_2=body.route_2,
                optional_zones=body.optional_zones,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))


@router.post("/zones/{zone_id}/validate-entry")
def api_validate_zone_entry(
    zone_id: str,
    body: ZoneEntryBody,
    actor=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        return method2_engine.validate_and_activate_zone_entry(
            db,
            zone_id=zone_id.upper(),
            camera_id=body.camera_id,
            batch_id=body.batch_id,
            basket_id=body.basket_id,
            temp_track_id=body.temp_track_id,
            confidence=body.confidence,
        )


@router.post("/zones/{zone_id}/confirm-exit")
def api_confirm_zone_exit(
    zone_id: str,
    body: ZoneExitBody,
    actor=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        try:
            return method2_engine.confirm_zone_exit(
                db,
                zone_id=zone_id.upper(),
                batch_id=body.batch_id,
                basket_id=body.basket_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
