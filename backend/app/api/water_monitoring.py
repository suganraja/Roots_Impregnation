"""Authenticated Tank Water Replacement Monitoring APIs."""
from __future__ import annotations

import csv
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import get_current_user, require_roles
from ..core.time_utils import format_datetime
from ..database.global_live_models import TankWaterCycle, TankWaterEvent
from ..database.session import session_scope
from ..services.water_monitoring_service import (
    WATER_MONITORED_ZONES,
    get_water_configs,
    get_water_status,
    set_water_config,
)

router = APIRouter(
    prefix="/api/global-live/water",
    tags=["global-live-water"],
    dependencies=[Depends(get_current_user)],
)


class WaterConfigUpdate(BaseModel):
    replacement_duration_s: float | None = Field(default=None, gt=0)
    warning_lead_s: float = Field(default=1800.0, ge=0)


@router.get("/config")
def water_configs():
    with session_scope() as db:
        return {"items": get_water_configs(db)}


@router.put("/config/{zone_id}")
def update_water_config(
    zone_id: str,
    payload: WaterConfigUpdate,
    user=Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        try:
            row = set_water_config(
                db,
                zone_id,
                payload.replacement_duration_s,
                payload.warning_lead_s,
                getattr(user, "username", None),
                actor_user_id=getattr(user, "id", None),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return row


@router.get("/status")
def water_status():
    with session_scope() as db:
        return {"items": get_water_status(db)}


@router.get("/history")
def water_history(
    zone_id: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
):
    with session_scope() as db:
        ev_stmt = (
            select(TankWaterEvent)
            .where(TankWaterEvent.zone_id.in_(WATER_MONITORED_ZONES))
            .order_by(TankWaterEvent.occurred_at.desc(), TankWaterEvent.id.desc())
            .limit(limit)
        )
        cyc_stmt = (
            select(TankWaterCycle)
            .where(TankWaterCycle.zone_id.in_(WATER_MONITORED_ZONES))
            .order_by(TankWaterCycle.cycle_started_at.desc(), TankWaterCycle.id.desc())
            .limit(limit)
        )
        if zone_id:
            ev_stmt = ev_stmt.where(TankWaterEvent.zone_id == zone_id)
            cyc_stmt = cyc_stmt.where(TankWaterCycle.zone_id == zone_id)
        events = db.execute(ev_stmt).scalars().all()
        cycles = db.execute(cyc_stmt).scalars().all()
        return {
            "events": [
                {
                    "id": e.id,
                    "cycle_id": e.cycle_id,
                    "zone_id": e.zone_id,
                    "camera_id": e.camera_id,
                    "event_type": e.event_type,
                    "confidence": e.confidence,
                    "occurred_at": format_datetime(e.occurred_at) if e.occurred_at else None,
                    "detail": e.detail or {},
                }
                for e in events
            ],
            "cycles": [
                {
                    "id": c.id,
                    "zone_id": c.zone_id,
                    "camera_id": c.camera_id,
                    "state": c.state,
                    "cycle_started_at": format_datetime(c.cycle_started_at) if c.cycle_started_at else None,
                    "due_at": format_datetime(c.due_at) if c.due_at else None,
                    "draining_at": format_datetime(c.draining_at) if c.draining_at else None,
                    "empty_at": format_datetime(c.empty_at) if c.empty_at else None,
                    "cleaning_at": format_datetime(c.cleaning_at) if c.cleaning_at else None,
                    "refill_started_at": format_datetime(c.refill_started_at) if c.refill_started_at else None,
                    "refill_completed_at": format_datetime(c.refill_completed_at) if c.refill_completed_at else None,
                    "verification_required": bool(c.verification_required),
                    "camera_offline": bool(c.camera_offline),
                    "note": c.note or "",
                }
                for c in cycles
            ],
        }


@router.get("/alerts")
def water_alerts():
    with session_scope() as db:
        items = get_water_status(db)
        alerts = [
            item for item in items
            if item.get("state") in {"REPLACEMENT_DUE", "OVERDUE", "VERIFICATION_REQUIRED"}
            or item.get("verification_required")
            or item.get("camera_offline")
        ]
        return {"items": alerts}


@router.get("/report.csv")
def water_report_csv():
    with session_scope() as db:
        items = get_water_status(db)
        buf = StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "Zone ID",
            "Tank Name",
            "Camera ID",
            "Water State",
            "Water Age (s)",
            "Replacement Limit (s)",
            "Cycle Started At",
            "Verification Required",
            "Camera Offline",
        ])
        for item in items:
            started_at = item.get("cycle_started_at")
            writer.writerow([
                item.get("zone_id"),
                item.get("tank_name"),
                item.get("camera_id"),
                item.get("state"),
                item.get("water_age_s"),
                item.get("replacement_duration_s"),
                format_datetime(started_at) if started_at else "",
                "YES" if item.get("verification_required") else "NO",
                "YES" if item.get("camera_offline") else "NO",
            ])
        return Response(
            content=buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="tank_water_monitoring_report.csv"'},
        )
