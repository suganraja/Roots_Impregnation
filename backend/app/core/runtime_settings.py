"""Runtime settings stored in DB (System Settings page). Only settings that the code REALLY uses are defined here."""
from __future__ import annotations
import time
from ..database.models_ext import SystemSetting
from ..database.session import session_scope

# key -> (type, default, min, max, group, label)
SCHEMA: dict[str, dict] = {
    "app.plant_name":            dict(type="str",  default="RCPL Impregnation Plant", max=120, group="Application", label="Plant name (shown in PDF reports)"),
    "security.session_hours":    dict(type="int",  default=8,   min=1, max=24,   group="Security", label="Session length (hours, applies to new logins)"),
    "security.max_login_attempts": dict(type="int", default=5,  min=3, max=20,   group="Security", label="Failed logins before lockout"),
    "security.lockout_minutes":  dict(type="int",  default=15,  min=1, max=240,  group="Security", label="Lockout duration (minutes)"),
    "notification.enabled":      dict(type="bool", default=True, group="Notification", label="Generate in-app notifications"),
    "notification.anomaly_alerts": dict(type="bool", default=True, group="Notification", label="Notify on new anomalies / review items"),
    "connectivity.stale_after_s": dict(type="int", default=60,  min=10, max=3600, group="Connectivity", label="Mark machine communication stale after (seconds)"),
    "backup.retention_count":    dict(type="int",  default=14,  min=1, max=200,  group="Backup", label="Keep newest N automatic/manual backups"),
}
_cache: dict = {"t": 0.0, "v": {}}


def _load() -> dict:
    if time.time() - _cache["t"] < 15 and _cache["v"]:
        return _cache["v"]
    with session_scope() as db:
        stored = {r.key: (r.value or {}).get("v") for r in db.query(SystemSetting).all()}
    vals = {k: stored.get(k, d["default"]) for k, d in SCHEMA.items()}
    _cache.update(t=time.time(), v=vals)
    return vals


def get_setting(key: str):
    try:
        return _load()[key]
    except Exception:                     # DB not ready => safe default
        return SCHEMA[key]["default"]


def invalidate():
    _cache.update(t=0.0, v={})


# iugfhcuofuocuuffrufififryhb

def validate(key: str, value):
    """Return the cleaned value or raise ValueError (server-side validation of every setting)."""
    d = SCHEMA.get(key)
    if d is None:
        raise ValueError(f"Unknown setting: {key}")
    t = d["type"]
    if t == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be true/false")
        return value
    if t == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{key} must be a whole number")
        if value < d["min"] or value > d["max"]:
            raise ValueError(f"{key} must be between {d['min']} and {d['max']}")
        return value
    if not isinstance(value, str) or not value.strip() or len(value) > d["max"]:
        raise ValueError(f"{key} must be 1-{d['max']} characters")
    return value.strip()
