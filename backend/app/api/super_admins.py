"""Super Admin Account Management & Unified Administration Overview APIs.

Strictly enforces SUPER_ADMIN RBAC on Super Admin account management.
Protects the last active SUPER_ADMIN account from deactivation or lockout.
Never exposes password hashes, tokens, or secrets.
"""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .auth import password_hasher, require_roles
from ..core.time_utils import utc_now
from ..database.models import AuditLog, PasswordRecoveryRequest, User
from ..database.session import session_scope

router = APIRouter(prefix="/api/super-admins", tags=["super-admin-management"])

ONLINE_WINDOW_MINUTES = 15


class SuperAdminCreateBody(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=256)
    email: str | None = Field(default=None, max_length=160)
    employee_id: str | None = Field(default=None, max_length=80)
    department: str | None = Field(default=None, max_length=120)
    designation: str | None = Field(default=None, max_length=120)


class SuperAdminUpdateBody(BaseModel):
    full_name: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, max_length=160)
    employee_id: str | None = Field(default=None, max_length=80)
    department: str | None = Field(default=None, max_length=120)
    designation: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None
    must_change_password: bool | None = None


class SuperAdminPasswordResetBody(BaseModel):
    password: str = Field(min_length=8, max_length=256)
    must_change_password: bool = False


def _sa_data(user: User) -> dict:
    is_locked = bool(getattr(user, "is_locked", False))
    status = "LOCKED" if is_locked else ("ACTIVE" if user.is_active else "INACTIVE")
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "email": getattr(user, "email", None),
        "employee_id": getattr(user, "employee_id", None),
        "department": getattr(user, "department", None),
        "designation": getattr(user, "designation", None),
        "role": user.role,
        "is_active": bool(user.is_active),
        "is_locked": is_locked,
        "failed_login_attempts": int(getattr(user, "failed_login_attempts", 0) or 0),
        "must_change_password": bool(getattr(user, "must_change_password", False)),
        "account_status": status,
        "created_by_user_id": user.created_by_user_id,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "updated_at": user.updated_at.isoformat() if user.updated_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "last_activity_at": getattr(user, "last_activity_at", None).isoformat() if getattr(user, "last_activity_at", None) else None,
        "last_password_reset_at": getattr(user, "last_password_reset_at", None).isoformat() if getattr(user, "last_password_reset_at", None) else None,
    }


def _audit(db, actor: User, action: str, target: User, details: dict):
    db.add(AuditLog(
        actor_user_id=actor.id,
        actor_username=actor.username,
        action=action,
        resource_type="SUPER_ADMIN",
        resource_id=str(target.id),
        details=details,
    ))


def _get_sa(db, sa_id: int) -> User:
    sa = db.query(User).filter(User.id == sa_id, User.role == "SUPER_ADMIN").first()
    if sa is None:
        raise HTTPException(status_code=404, detail="Super Admin account not found")
    return sa


@router.get("/overview")
def admin_security_overview(actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN"))):
    now = utc_now()
    online_cutoff = now - timedelta(minutes=ONLINE_WINDOW_MINUTES)
    with session_scope() as db:
        user_q = db.query(User).filter(User.role == "USER")
        if actor.role == "ADMIN":
            user_q = user_q.filter(User.created_by_user_id == actor.id)
        users = user_q.all()

        admins = db.query(User).filter(User.role == "ADMIN").all() if actor.role == "SUPER_ADMIN" else []
        super_admins = db.query(User).filter(User.role == "SUPER_ADMIN").all() if actor.role == "SUPER_ADMIN" else []

        pending_q = db.query(PasswordRecoveryRequest).join(User, PasswordRecoveryRequest.user_id == User.id).filter(
            PasswordRecoveryRequest.status == "PENDING"
        )
        if actor.role == "ADMIN":
            pending_q = pending_q.filter(User.role == "USER", User.created_by_user_id == actor.id)
        else:
            pending_q = pending_q.filter(User.role.in_(["USER", "ADMIN"]))
        pending_recovery = pending_q.count()

        all_visible = users + admins + super_admins
        locked_accounts = sum(1 for u in all_visible if getattr(u, "is_locked", False))
        reset_required = sum(1 for u in all_visible if getattr(u, "must_change_password", False))
        online_users = sum(
            1 for u in all_visible
            if u.is_active
            and not getattr(u, "is_locked", False)
            and (getattr(u, "last_activity_at", None) or u.last_login_at) is not None
            and (getattr(u, "last_activity_at", None) or u.last_login_at) >= online_cutoff
        )

        return {
            "role": actor.role,
            "counts": {
                "total_users": len(users),
                "active_users": sum(1 for u in users if u.is_active and not getattr(u, "is_locked", False)),
                "inactive_users": sum(1 for u in users if not u.is_active),
                "total_admins": len(admins),
                "active_admins": sum(1 for a in admins if a.is_active and not getattr(a, "is_locked", False)),
                "total_super_admins": len(super_admins),
                "active_super_admins": sum(1 for s in super_admins if s.is_active and not getattr(s, "is_locked", False)),
                "locked_accounts": locked_accounts,
                "pending_recovery_requests": pending_recovery,
                "password_reset_required": reset_required,
                "online_sessions": online_users,
            },
        }


@router.get("/")
def list_super_admins(actor: User = Depends(require_roles("SUPER_ADMIN"))):
    with session_scope() as db:
        items = (
            db.query(User)
            .filter(User.role == "SUPER_ADMIN")
            .order_by(User.created_at.desc(), User.id.desc())
            .all()
        )
        active_count = sum(1 for s in items if s.is_active and not getattr(s, "is_locked", False))
        return {
            "super_admins": [_sa_data(s) for s in items],
            "active_count": active_count,
        }


@router.get("/{sa_id}")
def get_super_admin_detail(sa_id: int, actor: User = Depends(require_roles("SUPER_ADMIN"))):
    with session_scope() as db:
        sa = _get_sa(db, sa_id)
        logs = (
            db.query(AuditLog)
            .filter(AuditLog.actor_user_id == sa.id)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(40)
            .all()
        )
        return {
            "super_admin": _sa_data(sa),
            "activity": [
                {
                    "id": l.id,
                    "action": l.action,
                    "resource_type": l.resource_type,
                    "resource_id": l.resource_id,
                    "details": l.details or {},
                    "created_at": l.created_at.isoformat() if l.created_at else None,
                }
                for l in logs
            ],
        }


@router.post("/", status_code=201)
def create_super_admin(body: SuperAdminCreateBody, actor: User = Depends(require_roles("SUPER_ADMIN"))):
    username = body.username.strip()
    full_name = body.full_name.strip()
    if not username or not full_name:
        raise HTTPException(status_code=400, detail="Username and full name are required")

    with session_scope() as db:
        if db.query(User).filter(User.username == username).first():
            raise HTTPException(status_code=409, detail="Username already exists")

        sa = User(
            username=username,
            full_name=full_name,
            email=(body.email.strip().lower() if body.email and body.email.strip() else None),
            employee_id=(body.employee_id.strip() if body.employee_id and body.employee_id.strip() else None),
            department=(body.department.strip() if body.department and body.department.strip() else None),
            designation=(body.designation.strip() if body.designation and body.designation.strip() else None),
            password_hash=password_hasher.hash(body.password),
            role="SUPER_ADMIN",
            is_active=True,
            must_change_password=False,
            created_by_user_id=actor.id,
        )
        db.add(sa)
        db.flush()
        _audit(db, actor, "SUPER_ADMIN_CREATED", sa, {"username": username, "role": "SUPER_ADMIN"})
        db.refresh(sa)
        return {"super_admin": _sa_data(sa), "message": "Super Admin account created"}


@router.patch("/{sa_id}")
def update_super_admin(sa_id: int, body: SuperAdminUpdateBody, actor: User = Depends(require_roles("SUPER_ADMIN"))):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="No changes supplied")

    with session_scope() as db:
        sa = _get_sa(db, sa_id)
        audit_changes = {}

        if "is_active" in changes and changes["is_active"] is False and sa.is_active:
            active_count = db.query(User).filter(User.role == "SUPER_ADMIN", User.is_active.is_(True)).count()
            if active_count <= 1:
                raise HTTPException(
                    status_code=409,
                    detail="Cannot deactivate the last active Super Admin account.",
                )
            sa.is_active = False
            audit_changes["is_active"] = False
        elif "is_active" in changes and changes["is_active"] is True:
            sa.is_active = True
            audit_changes["is_active"] = True

        if "full_name" in changes:
            val = (changes["full_name"] or "").strip()
            if not val:
                raise HTTPException(status_code=400, detail="Full name cannot be empty")
            sa.full_name = val
            audit_changes["full_name"] = val

        for field in ("email", "employee_id", "department", "designation"):
            if field in changes:
                val = (changes[field] or "").strip() or None
                if field == "email" and val:
                    val = val.lower()
                setattr(sa, field, val)
                audit_changes[field] = val

        if "must_change_password" in changes and changes["must_change_password"] is not None:
            sa.must_change_password = bool(changes["must_change_password"])
            audit_changes["must_change_password"] = sa.must_change_password

        if not audit_changes:
            raise HTTPException(status_code=400, detail="No valid changes supplied")

        _audit(db, actor, "SUPER_ADMIN_UPDATED", sa, audit_changes)
        db.flush()
        db.refresh(sa)
        return {"super_admin": _sa_data(sa), "message": "Super Admin account updated"}


@router.post("/{sa_id}/reset-password")
def reset_super_admin_password(
    sa_id: int,
    body: SuperAdminPasswordResetBody,
    actor: User = Depends(require_roles("SUPER_ADMIN")),
):
    with session_scope() as db:
        sa = _get_sa(db, sa_id)
        sa.password_hash = password_hasher.hash(body.password)
        sa.last_password_reset_at = utc_now()
        sa.must_change_password = bool(body.must_change_password)
        _audit(db, actor, "SUPER_ADMIN_PASSWORD_RESET", sa, {
            "username": sa.username,
            "must_change_password": bool(body.must_change_password),
        })
        db.flush()
        return {"message": "Super Admin password reset successfully"}


@router.post("/{sa_id}/unlock")
def unlock_super_admin(sa_id: int, actor: User = Depends(require_roles("SUPER_ADMIN"))):
    with session_scope() as db:
        sa = _get_sa(db, sa_id)
        sa.is_locked = False
        sa.failed_login_attempts = 0
        _audit(db, actor, "SUPER_ADMIN_UNLOCKED", sa, {"username": sa.username})
        db.flush()
        db.refresh(sa)
        return {"super_admin": _sa_data(sa), "message": "Super Admin account unlocked"}


@router.post("/{sa_id}/force-logout")
def force_logout_super_admin(sa_id: int, actor: User = Depends(require_roles("SUPER_ADMIN"))):
    with session_scope() as db:
        sa = _get_sa(db, sa_id)
        sa.last_activity_at = None
        _audit(db, actor, "SUPER_ADMIN_FORCE_LOGOUT", sa, {"username": sa.username})
        db.flush()
        return {"message": f"Force logout recorded for {sa.username}"}
