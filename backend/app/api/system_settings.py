"""System Settings (SUPER_ADMIN only). Only whitelisted, validated settings that the backend really uses.
Secrets (AUTH_SECRET_KEY, RTSP credentials) are NEVER exposed or editable here."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .auth import require_roles
from ..core import runtime_settings as rs
from ..core.audit import write_audit
from ..database.models import User
from ..database.models_ext import SystemSetting
from ..database.session import session_scope

router = APIRouter(prefix="/api/settings", tags=["settings"], dependencies=[Depends(require_roles("SUPER_ADMIN"))])


class SettingsBody(BaseModel):
    values: dict


def _all() -> list[dict]:
    rs.invalidate()
    vals = rs._load()
    return [dict(key=k, group=d["group"], label=d["label"], type=d["type"], value=vals[k], default=d["default"],
                 min=d.get("min"), max=d.get("max")) for k, d in rs.SCHEMA.items()]


@router.get("")
def get_settings_list():
    return dict(settings=_all())


@router.put("")
def update_settings(body: SettingsBody, actor: User = Depends(require_roles("SUPER_ADMIN"))):
    cleaned = {}
    for k, v in body.values.items():                       # validate everything BEFORE saving anything
        try:
            cleaned[k] = rs.validate(k, v)
        except ValueError as e:
            raise HTTPException(422, str(e))
    with session_scope() as db:
        changes = {}
        for k, v in cleaned.items():
            row = db.get(SystemSetting, k)
            old = (row.value or {}).get("v") if row else rs.SCHEMA[k]["default"]
            if old != v:
                changes[k] = {"from": old, "to": v}
            if row:
                row.value, row.updated_by = {"v": v}, actor.username
            else:
                db.add(SystemSetting(key=k, value={"v": v}, updated_by=actor.username))
        if changes:
            write_audit(db, actor, "SETTINGS_UPDATED", "SETTINGS", "", changes)
    return dict(settings=_all(), changed=list(changes))
