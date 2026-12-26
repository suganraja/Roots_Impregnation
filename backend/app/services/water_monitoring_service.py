"""Tank Water Replacement Monitoring service (independent of 2-class basket detector)."""
from __future__ import annotations

from datetime import datetime, timedelta
from sqlalchemy import select

from ..core.time_utils import utc_now
from ..database.global_live_models import TankWaterConfig, TankWaterCycle, TankWaterEvent
from ..database.models import AuditLog
from ..zones.store import CAMERA_ZONE_MAP, ZONE_DEFINITIONS

# Only 5 tanks require automatic water lifecycle monitoring.
# Drain Tank 1 (Z2) and Drain Tank 2 (Z3) remain always empty per factory process.
WATER_MONITORED_ZONES: tuple[str, ...] = ("Z1", "Z4", "Z5", "Z6", "Z7")
WATER_EXCLUDED_ZONES: frozenset[str] = frozenset({"Z2", "Z3"})

WATER_LIFECYCLE_STATES = (
    "INITIAL_UNVERIFIED",
    "VISUAL_UNCERTAIN",
    "WATER_FILLED",
    "IN_USE",
    "REPLACEMENT_DUE",
    "OVERDUE",
    "WATER_DRAINING",
    "TANK_EMPTY",
    "TANK_CLEANING",
    "REFILL_IN_PROGRESS",
    "REFILL_COMPLETED",
)

_STATE_ALIASES = {
    "DRAINING": "WATER_DRAINING",
    "EMPTY": "TANK_EMPTY",
    "FILLING": "REFILL_IN_PROGRESS",
}


def _camera_for_zone(zone_id: str) -> str:
    for cid, zones in CAMERA_ZONE_MAP.items():
        if zone_id in zones:
            return cid
    return "CAM-01"


def get_water_configs(db) -> list[dict]:
    saved = {r.zone_id: r for r in db.scalars(select(TankWaterConfig))}
    out = []
    for zid in WATER_MONITORED_ZONES:
        zdef = ZONE_DEFINITIONS[zid]
        row = saved.get(zid)
        out.append({
            "zone_id": zid,
            "tank_name": zdef["name"],
            "camera_id": _camera_for_zone(zid),
            "replacement_duration_s": row.replacement_duration_s if row else None,
            "warning_lead_s": row.warning_lead_s if row else 1800.0,
            "updated_by": row.updated_by if row else None,
            "updated_at": row.updated_at.isoformat() if row and row.updated_at else None,
        })
    return out


def set_water_config(
    db,
    zone_id: str,
    replacement_duration_s: float | None,
    warning_lead_s: float,
    username: str | None,
    actor_user_id: int | None = None,
) -> dict:
    if zone_id not in WATER_MONITORED_ZONES:
        raise ValueError(f"Zone {zone_id} is excluded from water monitoring.")
    if replacement_duration_s is not None and replacement_duration_s <= 0:
        raise ValueError("Replacement duration must be positive.")
    if warning_lead_s < 0:
        raise ValueError("Warning lead time cannot be negative.")
    row = db.get(TankWaterConfig, zone_id)
    prev_duration = row.replacement_duration_s if row else None
    if row is None:
        row = TankWaterConfig(zone_id=zone_id)
        db.add(row)
    row.replacement_duration_s = replacement_duration_s
    row.warning_lead_s = float(warning_lead_s)
    row.updated_by = username
    row.updated_at = utc_now()
    db.add(AuditLog(
        actor_user_id=actor_user_id,
        actor_username=username or "system",
        action="WATER_CONFIG_UPDATE",
        resource_type="TANK_WATER_CONFIG",
        resource_id=zone_id,
        details={
            "previous_replacement_duration_s": prev_duration,
            "replacement_duration_s": replacement_duration_s,
            "warning_lead_s": float(warning_lead_s),
        },
    ))
    db.flush()
    return next(c for c in get_water_configs(db) if c["zone_id"] == zone_id)


def _active_cycle(db, zone_id: str) -> TankWaterCycle:
    cycle = db.scalar(
        select(TankWaterCycle)
        .where(TankWaterCycle.zone_id == zone_id, TankWaterCycle.refill_completed_at.is_(None))
        .order_by(TankWaterCycle.id.desc())
    )
    if cycle is None:
        now = utc_now()
        cfg = db.get(TankWaterConfig, zone_id)
        due_at = (
            now + timedelta(seconds=cfg.replacement_duration_s)
            if cfg and cfg.replacement_duration_s else None
        )
        cycle = TankWaterCycle(
            zone_id=zone_id,
            camera_id=_camera_for_zone(zone_id),
            state="INITIAL_UNVERIFIED",
            cycle_started_at=now,
            due_at=due_at,
            note="Startup default — awaiting confirmed visual water observation",
        )
        db.add(cycle)
        db.flush()
    return cycle


def apply_tank_visual_observation(
    db,
    zone_id: str,
    observed_state: str,
    *,
    confidence: float = 1.0,
    camera_offline: bool = False,
    ambiguous: bool = False,
    at: datetime | None = None,
    evidence_ref: str | None = None,
    detail: dict | None = None,
) -> TankWaterCycle:
    """Update tank lifecycle state; timer resets ONLY after TANK_EMPTY -> REFILL_COMPLETED/WATER_FILLED."""
    if zone_id not in WATER_MONITORED_ZONES:
        raise ValueError(f"Zone {zone_id} is excluded from water monitoring.")
    observed_state = _STATE_ALIASES.get(observed_state, observed_state)
    now = at or utc_now()
    cycle = _active_cycle(db, zone_id)
    cycle.camera_offline = bool(camera_offline)
    if camera_offline:
        db.add(TankWaterEvent(
            cycle_id=cycle.id, zone_id=zone_id, camera_id=cycle.camera_id,
            event_type="CAMERA_OFFLINE", occurred_at=now,
            detail={"preserved_state": cycle.state, "evidence_ref": evidence_ref, **(detail or {})},
        ))
        return cycle

    if ambiguous or observed_state == "VISUAL_UNCERTAIN":
        cycle.verification_required = True
        cycle.state = "VISUAL_UNCERTAIN"
        cycle.note = "VISUAL_UNCERTAIN: ambiguous or blocked camera visibility"
        db.add(TankWaterEvent(
            cycle_id=cycle.id, zone_id=zone_id, camera_id=cycle.camera_id,
            event_type="VISUAL_UNCERTAIN", confidence=confidence, occurred_at=now,
            detail={"observed_state": observed_state, "evidence_ref": evidence_ref, **(detail or {})},
        ))
        return cycle

    if observed_state not in WATER_LIFECYCLE_STATES:
        raise ValueError(f"Invalid tank water state: {observed_state}")

    prev = cycle.state
    if observed_state == "WATER_FILLED" and prev in {"TANK_EMPTY", "REFILL_IN_PROGRESS"} and cycle.empty_at is not None:
        observed_state = "REFILL_COMPLETED"

    if observed_state == "WATER_DRAINING" and cycle.draining_at is None:
        cycle.draining_at = now
    elif observed_state == "TANK_EMPTY" and cycle.empty_at is None:
        cycle.empty_at = now
    elif observed_state == "TANK_CLEANING" and cycle.cleaning_at is None:
        cycle.cleaning_at = now
    elif observed_state == "REFILL_IN_PROGRESS" and cycle.refill_started_at is None:
        cycle.refill_started_at = now
    elif observed_state == "REFILL_COMPLETED":
        # Timer reset ONLY allowed if tank was actually confirmed empty first
        if cycle.empty_at is None:
            cycle.verification_required = True
            cycle.note = "VERIFICATION_REQUIRED: refill observed without confirmed TANK_EMPTY"
            db.add(TankWaterEvent(
                cycle_id=cycle.id, zone_id=zone_id, camera_id=cycle.camera_id,
                event_type="VERIFICATION_REQUIRED", confidence=confidence, occurred_at=now,
                detail={"reason": "REFILL_WITHOUT_EMPTY", "evidence_ref": evidence_ref, **(detail or {})},
            ))
            return cycle
        cycle.state = "REFILL_COMPLETED"
        cycle.refill_completed_at = now
        db.add(TankWaterEvent(
            cycle_id=cycle.id, zone_id=zone_id, camera_id=cycle.camera_id,
            event_type="REFILL_COMPLETED", confidence=confidence, occurred_at=now,
            detail={"previous_state": prev, "new_state": "REFILL_COMPLETED", "evidence_ref": evidence_ref, **(detail or {})},
        ))
        # Start NEW WATER CYCLE with fresh timer
        cfg = db.get(TankWaterConfig, zone_id)
        due_at = (
            now + timedelta(seconds=cfg.replacement_duration_s)
            if cfg and cfg.replacement_duration_s else None
        )
        new_cycle = TankWaterCycle(
            zone_id=zone_id,
            camera_id=cycle.camera_id,
            state="WATER_FILLED",
            cycle_started_at=now,
            due_at=due_at,
        )
        db.add(new_cycle)
        db.flush()
        db.add(TankWaterEvent(
            cycle_id=new_cycle.id, zone_id=zone_id, camera_id=new_cycle.camera_id,
            event_type="NEW_WATER_CYCLE", confidence=confidence, occurred_at=now,
            detail={"previous_cycle_id": cycle.id, "evidence_ref": evidence_ref},
        ))
        return new_cycle

    cycle.state = observed_state
    cycle.verification_required = False
    cycle.note = ""
    if observed_state != prev:
        db.add(TankWaterEvent(
            cycle_id=cycle.id, zone_id=zone_id, camera_id=cycle.camera_id,
            event_type=observed_state, confidence=confidence, occurred_at=now,
            detail={"previous_state": prev, "new_state": observed_state, "evidence_ref": evidence_ref, **(detail or {})},
        ))
    return cycle


def get_water_status(db, now: datetime | None = None) -> list[dict]:
    ts = now or utc_now()
    configs = {c["zone_id"]: c for c in get_water_configs(db)}
    out = []
    for zid in WATER_MONITORED_ZONES:
        zdef = ZONE_DEFINITIONS[zid]
        cycle = _active_cycle(db, zid)
        cfg = configs[zid]
        dur_s = cfg["replacement_duration_s"]
        warn_s = cfg["warning_lead_s"]
        age_s = max(0.0, (ts - cycle.cycle_started_at).total_seconds())
        computed_state = cycle.state
        duration_limit_status = "NOT_CONFIGURED"
        if dur_s is not None:
            if age_s > dur_s:
                duration_limit_status = "OVERDUE"
            elif age_s >= max(0.0, dur_s - warn_s):
                duration_limit_status = "LIMIT_REACHED"
            else:
                duration_limit_status = "IN_PROGRESS"
        if cycle.state in {"WATER_FILLED", "IN_USE", "REPLACEMENT_DUE", "OVERDUE"} and dur_s is not None:
            if age_s > dur_s:
                computed_state = "OVERDUE"
            elif age_s >= max(0.0, dur_s - warn_s):
                computed_state = "REPLACEMENT_DUE"
        verification_status = (
            "OBSERVER_OFFLINE" if cycle.camera_offline
            else "VISUAL_UNCERTAIN" if (cycle.verification_required or cycle.state == "VISUAL_UNCERTAIN")
            else "UNVERIFIED_STARTUP_DEFAULT" if cycle.state == "INITIAL_UNVERIFIED"
            else "CAMERA_CONFIRMED"
        )
        latest_ev = db.scalar(
            select(TankWaterEvent)
            .where(TankWaterEvent.zone_id == zid)
            .order_by(TankWaterEvent.occurred_at.desc(), TankWaterEvent.id.desc())
            .limit(1)
        )
        last_refill_ev = db.scalar(
            select(TankWaterEvent)
            .where(TankWaterEvent.zone_id == zid, TankWaterEvent.event_type == "REFILL_COMPLETED")
            .order_by(TankWaterEvent.occurred_at.desc(), TankWaterEvent.id.desc())
            .limit(1)
        )
        last_refill_at = (
            cycle.refill_completed_at.isoformat() if cycle.refill_completed_at
            else last_refill_ev.occurred_at.isoformat() if last_refill_ev is not None
            else None
        )
        out.append({
            "cycle_id": cycle.id,
            "zone_id": zid,
            "tank_name": zdef["name"],
            "camera_id": cycle.camera_id,
            "state": "VERIFICATION_REQUIRED" if cycle.verification_required else computed_state,
            "verification_status": verification_status,
            "duration_limit_status": duration_limit_status,
            "cycle_started_at": cycle.cycle_started_at.isoformat(),
            "due_at": cycle.due_at.isoformat() if cycle.due_at else None,
            "last_drain_at": cycle.draining_at.isoformat() if cycle.draining_at else None,
            "last_fill_at": cycle.refill_started_at.isoformat() if cycle.refill_started_at else None,
            "refill_completed_at": last_refill_at,
            "water_age_s": round(age_s, 1),
            "replacement_duration_s": dur_s,
            "remaining_or_overdue_s": round(dur_s - age_s, 1) if dur_s is not None else None,
            "warning_lead_s": warn_s,
            "camera_offline": cycle.camera_offline,
            "verification_required": cycle.verification_required,
            "latest_event": (
                {"event_type": latest_ev.event_type, "occurred_at": latest_ev.occurred_at.isoformat()}
                if latest_ev is not None else None
            ),
            "note": cycle.note,
        })
    return out
