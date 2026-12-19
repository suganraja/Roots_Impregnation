"""Profile: own information, session information, own recent activity and password change.
Role can never be changed here."""
from datetime import datetime, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .auth import COOKIE_NAME, decode_token, get_current_user, password_hasher
from ..core.time_utils import utc_now
from ..core.audit import write_audit
from ..database.models import AuditLog, User
from ..database.session import session_scope

router = APIRouter(prefix="/api/profile", tags=["profile"], dependencies=[Depends(get_current_user)])


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class NameUpdate(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)


def _iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds") if ts else None


@router.get("")
def get_profile(request: Request, user: User = Depends(get_current_user)):
    sess = {}
    try:
        p = decode_token(request.cookies.get(COOKIE_NAME, ""))
        sess = dict(issued_at=_iso(p.get("iat")), expires_at=_iso(p.get("exp")))
    except (jwt.InvalidTokenError, ValueError):
        pass
    with session_scope() as db:
        creator = db.get(User, user.created_by_user_id) if user.created_by_user_id else None
        recent = (db.query(AuditLog).filter(AuditLog.actor_user_id == user.id)
                  .order_by(AuditLog.id.desc()).limit(15).all())
        return dict(
            user=dict(id=user.id, username=user.username, full_name=user.full_name, role=user.role, is_active=user.is_active,
                      created_at=user.created_at.isoformat(timespec="seconds") if user.created_at else None,
                      last_login_at=user.last_login_at.isoformat(timespec="seconds") if user.last_login_at else None,
                      created_by=creator.username if creator else None),
            session=dict(**sess, client_ip=request.client.host if request.client else None),
            recent_activity=[dict(action=a.action, resource_type=a.resource_type, resource_id=a.resource_id,
                                  at=a.created_at.isoformat(sep=" ", timespec="seconds")) for a in recent])


@router.put("")
def update_name(body: NameUpdate, user: User = Depends(get_current_user)):
    with session_scope() as db:
        u = db.get(User, user.id)
        old, u.full_name = u.full_name, body.full_name.strip()
        write_audit(db, u, "PROFILE_UPDATED", "USER", u.id, {"full_name": {"from": old, "to": u.full_name}})
    return dict(full_name=body.full_name.strip())


@router.post("/change-password")
def change_password(body: PasswordChange, user: User = Depends(get_current_user)):
    with session_scope() as db:
        u = db.get(User, user.id)
        if not password_hasher.verify(body.current_password, u.password_hash):
            write_audit(db, u, "PASSWORD_CHANGE_FAILED", "USER", u.id, {"reason": "wrong current password"})
            db.commit()
            raise HTTPException(400, "Current password is incorrect")
        if body.current_password == body.new_password:
            raise HTTPException(422, "New password must be different from the current password")
        u.password_hash = password_hasher.hash(body.new_password)
        u.updated_at = utc_now()
        write_audit(db, u, "PASSWORD_CHANGED", "USER", u.id)
    return dict(ok=True)
