"""Independent copy of tank duration & Cold/Hot stage routing rules for Video Analysis."""
from __future__ import annotations

from ..core.config import get_settings
from ..database.global_live_models import GlobalZoneDurationLimit
from ..zones.store import ZONE_DEFINITIONS

WATER_STAGES = {"COLD_WATER": ("Z4", "Z6"), "HOT_WATER": ("Z5", "Z7")}
PAIRED_COLD_FOR_HOT = {"Z5": "Z4", "Z7": "Z6"}


def pending_water_stages(visited) -> list[str]:
    seen = set(visited or [])
    return [name for name, zones in WATER_STAGES.items() if not seen.intersection(zones)]


def route_done(required, zones) -> bool:
    needed = set(required or [])
    return needed.issubset(zones) if needed else not pending_water_stages(zones)


def route_started(required, visited) -> bool:
    water = {z for zones in WATER_STAGES.values() for z in zones}
    return bool((set(required or []) or water) & set(visited or []))


def auto_route_allows(zone_id: str, visited) -> bool:
    seen = set(visited or [])
    if not get_settings().wash_route_paired:
        return (
            zone_id in WATER_STAGES["COLD_WATER"]
            or (
                zone_id in WATER_STAGES["HOT_WATER"]
                and "COLD_WATER" not in pending_water_stages(seen)
            )
        )
    if zone_id in WATER_STAGES["COLD_WATER"]:
        return not (seen & set(WATER_STAGES["COLD_WATER"]) - {zone_id})
    if zone_id in PAIRED_COLD_FOR_HOT:
        return PAIRED_COLD_FOR_HOT[zone_id] in seen
    return False


def get_duration_limits_readonly(db) -> dict[str, float | None]:
    """Read-only lookup of configured zone duration limits."""
    saved = {row.zone_id: row.limit_s for row in db.query(GlobalZoneDurationLimit).all()}
    return {zone_id: saved.get(zone_id) for zone_id in ZONE_DEFINITIONS}


def limit_state(elapsed_s: float, limit_s: float | None) -> str:
    if limit_s is None:
        return "Not Configured"
    if elapsed_s > limit_s:
        return "Overdue"
    if elapsed_s == limit_s:
        return "Limit Reached"
    return "Within Limit"
