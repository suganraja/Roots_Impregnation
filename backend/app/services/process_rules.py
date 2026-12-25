"""Process rules: tank-wise duration limit + Cold/Hot stage routing (single source of truth)."""
from __future__ import annotations

from ..core.time_utils import utc_now
from ..database.global_live_models import GlobalZoneDurationLimit
from ..zones.store import ZONE_DEFINITIONS

# ---- Water stages: each stage can be done in ANY one of its tanks ----
WATER_STAGES = {"COLD_WATER": ("Z4", "Z6"), "HOT_WATER": ("Z5", "Z7")}


# ---- Routing ----
def pending_water_stages(visited) -> list[str]:
    """Stages the basket has not yet entered."""
    seen = set(visited or [])
    return [name for name, zones in WATER_STAGES.items() if not seen.intersection(zones)]


def route_done(required, zones) -> bool:
    """Manual route set-na adhu; illana oru Cold + oru Hot."""
    needed = set(required or [])
    return needed.issubset(zones) if needed else not pending_water_stages(zones)


def route_started(required, visited) -> bool:
    water = {z for zones in WATER_STAGES.values() for z in zones}
    return bool((set(required or []) or water) & set(visited or []))


def auto_route_allows(zone_id: str, visited) -> bool:
    """Automatic route: any cold tank any time after drain; hot tank only after a cold tank."""
    if zone_id in WATER_STAGES["COLD_WATER"]:
        return True
    if zone_id in WATER_STAGES["HOT_WATER"]:
        return "COLD_WATER" not in pending_water_stages(visited)
    return False


# ---- Duration limits ----
def get_duration_limits(db) -> dict[str, float | None]:
    """Zone -> limit in seconds. None = not configured."""
    saved = {row.zone_id: row.limit_s for row in db.query(GlobalZoneDurationLimit).all()}
    return {zone_id: saved.get(zone_id) for zone_id in ZONE_DEFINITIONS}


def set_duration_limit(db, zone_id: str, limit_s: float | None, username: str) -> None:
    if zone_id not in ZONE_DEFINITIONS:
        raise ValueError("Unknown zone.")
    if limit_s is not None and not 0 < limit_s <= 86400:
        raise ValueError("Duration limit must be between 1 and 86400 seconds.")
    row = db.get(GlobalZoneDurationLimit, zone_id)
    if row is None:
        row = GlobalZoneDurationLimit(zone_id=zone_id)
        db.add(row)
    row.limit_s, row.updated_by, row.updated_at = limit_s, username, utc_now()


def limit_state(elapsed_s: float, limit_s: float | None) -> str:
    """No rounding before compare, so the exact boundary is reliable."""
    if limit_s is None:
        return "Not Configured"
    if elapsed_s > limit_s:
        return "Overdue"
    if elapsed_s == limit_s:
        return "Limit Reached"
    return "Within Limit"
