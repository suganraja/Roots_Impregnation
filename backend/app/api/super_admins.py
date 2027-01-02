"""Super Admin Account Management, Rich Role-Wise Overview & Administration Reports APIs.

Strictly enforces SUPER_ADMIN RBAC on Admin/Super Admin management and reports.
Protects the last active SUPER_ADMIN account from deactivation.
Never exposes password hashes, tokens, or secrets.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta
import io

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import or_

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


def _account_status(user: User, now: datetime) -> str:
    if getattr(user, "is_locked", False):
        return "LOCKED"
    exp = getattr(user, "account_expires_at", None)
    if exp and exp < now:
        return "EXPIRED"
    if not user.is_active:
        return "DEACTIVATED"
    return "ACTIVE"


def _role_stats(rows: list[User], now: datetime) -> dict:
    return {
        "total": len(rows),
        "active": sum(1 for u in rows if _account_status(u, now) == "ACTIVE"),
        "deactivated": sum(1 for u in rows if _account_status(u, now) == "DEACTIVATED"),
        "locked": sum(1 for u in rows if _account_status(u, now) == "LOCKED"),
        "expired": sum(1 for u in rows if _account_status(u, now) == "EXPIRED"),
    }


def _sa_data(user: User, now: datetime | None = None) -> dict:
    ref = now or utc_now()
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
        "is_locked": bool(getattr(user, "is_locked", False)),
        "failed_login_attempts": int(getattr(user, "failed_login_attempts", 0) or 0),
        "must_change_password": bool(getattr(user, "must_change_password", False)),
        "account_status": _account_status(user, ref),
        "created_by_user_id": user.created_by_user_id,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "updated_at": user.updated_at.isoformat() if user.updated_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "last_activity_at": getattr(user, "last_activity_at", None).isoformat() if getattr(user, "last_activity_at", None) else None,
        "last_password_reset_at": getattr(user, "last_password_reset_at", None).isoformat() if getattr(user, "last_password_reset_at", None) else None,
        "account_expires_at": getattr(user, "account_expires_at", None).isoformat() if getattr(user, "account_expires_at", None) else None,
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


def _parse_dt(raw: str | None) -> datetime | None:
    if not raw or not raw.strip():
        return None
    try:
        return datetime.fromisoformat(raw.strip().replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid date format: {raw}")


@router.get("/overview")
def admin_security_overview(actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN"))):
    now = utc_now()
    soon_cutoff = now + timedelta(days=30)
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
        total_locked = sum(1 for u in all_visible if getattr(u, "is_locked", False))
        total_expired = sum(1 for u in all_visible if _account_status(u, now) == "EXPIRED")
        expiring_count = sum(
            1 for u in all_visible
            if getattr(u, "account_expires_at", None) and now <= u.account_expires_at <= soon_cutoff
        )
        reset_required = sum(1 for u in all_visible if getattr(u, "must_change_password", False))
        online_users = sum(
            1 for u in all_visible
            if u.is_active
            and not getattr(u, "is_locked", False)
            and (getattr(u, "last_activity_at", None) or u.last_login_at) is not None
            and (getattr(u, "last_activity_at", None) or u.last_login_at) >= online_cutoff
        )

        sec_logs = (
            db.query(AuditLog)
            .filter(AuditLog.action.in_([
                "LOGIN_FAILED", "ACCOUNT_AUTO_LOCKED", "LOGIN_LOCKED_BLOCKED",
                "LOGIN_EXPIRED_BLOCKED", "USER_PASSWORD_RESET", "ADMIN_PASSWORD_RESET",
                "SUPER_ADMIN_PASSWORD_RESET", "USER_FORCE_LOGOUT", "ADMIN_FORCE_LOGOUT",
                "SUPER_ADMIN_FORCE_LOGOUT", "USER_UNLOCKED", "ADMIN_UNLOCKED", "SUPER_ADMIN_UNLOCKED",
            ]))
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(15)
            .all()
        )
        recent_events = [
            {
                "id": l.id,
                "action": l.action,
                "actor_username": l.actor_username,
                "resource_type": l.resource_type,
                "resource_id": l.resource_id,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in sec_logs
        ]

        user_stats = _role_stats(users, now)
        admin_stats = _role_stats(admins, now) if actor.role == "SUPER_ADMIN" else None
        sa_stats = _role_stats(super_admins, now) if actor.role == "SUPER_ADMIN" else None

        return {
            "role": actor.role,
            "users": user_stats,
            "admins": admin_stats,
            "super_admins": sa_stats,
            "security": {
                "total_locked": total_locked,
                "pending_recovery_requests": pending_recovery,
                "expired_accounts": total_expired,
                "expiring_accounts": expiring_count,
                "password_reset_required": reset_required,
                "online_sessions": online_users,
                "recent_security_events": recent_events,
            },
            # Backward-compatible flat counts
            "counts": {
                "total_users": user_stats["total"],
                "active_users": user_stats["active"],
                "inactive_users": user_stats["deactivated"],
                "total_admins": admin_stats["total"] if admin_stats else 0,
                "active_admins": admin_stats["active"] if admin_stats else 0,
                "total_super_admins": sa_stats["total"] if sa_stats else 0,
                "active_super_admins": sa_stats["active"] if sa_stats else 0,
                "locked_accounts": total_locked,
                "pending_recovery_requests": pending_recovery,
                "password_reset_required": reset_required,
                "online_sessions": online_users,
            },
        }


def _build_report_rows(
    db, actor: User, report_type: str, role: str, status: str,
    department: str, date_from: str, date_to: str, activity_type: str, q: str,
) -> tuple[str, list[str], list[list]]:
    now = utc_now()
    dt_from = _parse_dt(date_from)
    dt_to = _parse_dt(date_to)
    if dt_to is not None:
        dt_to = dt_to + timedelta(days=1)

    activity_map = {
        "failed_logins": ["LOGIN_FAILED"],
        "account_lockouts": ["ACCOUNT_AUTO_LOCKED", "LOGIN_LOCKED_BLOCKED"],
        "password_resets": ["USER_PASSWORD_RESET", "ADMIN_PASSWORD_RESET", "SUPER_ADMIN_PASSWORD_RESET"],
        "account_unlocks": ["USER_UNLOCKED", "ADMIN_UNLOCKED", "SUPER_ADMIN_UNLOCKED"],
        "force_logouts": ["USER_FORCE_LOGOUT", "ADMIN_FORCE_LOGOUT", "SUPER_ADMIN_FORCE_LOGOUT"],
        "security_incidents": ["LOGIN_FAILED", "ACCOUNT_AUTO_LOCKED", "LOGIN_LOCKED_BLOCKED", "LOGIN_EXPIRED_BLOCKED"],
        "login_history": ["LOGIN"],
        "logout_history": ["LOGOUT"],
        "account_creation_events": ["USER_CREATED", "ADMIN_CREATED", "SUPER_ADMIN_CREATED"],
        "profile_modifications": ["USER_UPDATED", "ADMIN_UPDATED", "SUPER_ADMIN_UPDATED"],
        "activation_events": ["USER_ACTIVATED", "USER_DEACTIVATED"],
        "admin_actions": ["ADMIN_CREATED", "ADMIN_UPDATED", "ADMIN_PASSWORD_RESET", "SUPER_ADMIN_CREATED", "SUPER_ADMIN_UPDATED", "SUPER_ADMIN_PASSWORD_RESET"],
    }

    if report_type == "password_recovery":
        rq = db.query(PasswordRecoveryRequest).join(User, PasswordRecoveryRequest.user_id == User.id)
        if actor.role == "ADMIN":
            rq = rq.filter(User.role == "USER", User.created_by_user_id == actor.id)
        if dt_from:
            rq = rq.filter(PasswordRecoveryRequest.created_at >= dt_from)
        if dt_to:
            rq = rq.filter(PasswordRecoveryRequest.created_at < dt_to)
        rows = rq.order_by(PasswordRecoveryRequest.created_at.desc()).limit(2000).all()
        return (
            "Password Recovery Report",
            ["Request ID", "User ID", "Username", "Status", "Created At", "Reviewed At", "Reviewer", "Note"],
            [[r.id, r.user_id, r.username, r.status, r.created_at.isoformat() if r.created_at else "",
              r.reviewed_at.isoformat() if r.reviewed_at else "", r.reviewer_username, r.resolution_note] for r in rows],
        )

    if report_type in activity_map:
        aq = db.query(AuditLog).filter(AuditLog.action.in_(activity_map[report_type]))
        if actor.role == "ADMIN":
            aq = aq.filter(or_(AuditLog.resource_type == "USER", AuditLog.actor_user_id == actor.id))
        if activity_type.strip():
            aq = aq.filter(AuditLog.action == activity_type.strip().upper())
        if q.strip():
            like = f"%{q.strip()}%"
            aq = aq.filter(or_(AuditLog.actor_username.ilike(like), AuditLog.resource_id.ilike(like), AuditLog.action.ilike(like)))
        if dt_from:
            aq = aq.filter(AuditLog.created_at >= dt_from)
        if dt_to:
            aq = aq.filter(AuditLog.created_at < dt_to)
        rows = aq.order_by(AuditLog.created_at.desc()).limit(3000).all()
        return (
            report_type.replace("_", " ").title(),
            ["Event ID", "Timestamp", "Action", "Actor", "Resource Type", "Target ID", "IP Address", "Details"],
            [[l.id, l.created_at.isoformat() if l.created_at else "", l.action, l.actor_username,
              l.resource_type, l.resource_id, (l.details or {}).get("ip", "") if isinstance(l.details, dict) else "",
              str(l.details or {})] for l in rows],
        )

    # Account-based reports
    uq = db.query(User)
    if actor.role == "ADMIN":
        uq = uq.filter(User.role == "USER", User.created_by_user_id == actor.id)
    elif role.strip().upper() in {"USER", "ADMIN", "SUPER_ADMIN"}:
        uq = uq.filter(User.role == role.strip().upper())

    if report_type.endswith("_users"):
        uq = uq.filter(User.role == "USER")
    elif report_type.endswith("_admins") and not report_type.endswith("super_admins"):
        if actor.role != "SUPER_ADMIN":
            raise HTTPException(status_code=403, detail="Super Admin access required for Admin reports")
        uq = uq.filter(User.role == "ADMIN")
    elif report_type.endswith("super_admins"):
        if actor.role != "SUPER_ADMIN":
            raise HTTPException(status_code=403, detail="Super Admin access required for Super Admin reports")
        uq = uq.filter(User.role == "SUPER_ADMIN")

    if department.strip():
        uq = uq.filter(User.department == department.strip())
    if q.strip():
        like = f"%{q.strip()}%"
        uq = uq.filter(or_(User.username.ilike(like), User.full_name.ilike(like), User.email.ilike(like), User.employee_id.ilike(like)))
    if dt_from:
        uq = uq.filter(User.created_at >= dt_from)
    if dt_to:
        uq = uq.filter(User.created_at < dt_to)
    if report_type.startswith("new_"):
        uq = uq.filter(User.created_at >= now - timedelta(days=30))

    items = [_sa_data(u, now) for u in uq.order_by(User.created_at.desc()).all()]

    st_filter = status.strip().upper()
    if report_type.startswith("active_") or report_type == "all_active":
        st_filter = "ACTIVE"
    elif report_type.startswith("deactivated_") or report_type == "all_deactivated":
        st_filter = "DEACTIVATED"
    elif report_type.startswith("locked_") or report_type == "all_locked":
        st_filter = "LOCKED"
    elif report_type.startswith("expired_") or report_type == "all_expired":
        st_filter = "EXPIRED"
    if st_filter:
        items = [x for x in items if x["account_status"] == st_filter]

    if report_type == "role_summary":
        counts: dict[str, dict] = {}
        for x in items:
            r = x["role"]
            counts.setdefault(r, {"TOTAL": 0, "ACTIVE": 0, "DEACTIVATED": 0, "LOCKED": 0, "EXPIRED": 0})
            counts[r]["TOTAL"] += 1
            counts[r][x["account_status"]] = counts[r].get(x["account_status"], 0) + 1
        return (
            "Role-wise Account Summary",
            ["Role", "Total", "Active", "Deactivated", "Locked", "Expired"],
            [[r, c["TOTAL"], c["ACTIVE"], c["DEACTIVATED"], c["LOCKED"], c["EXPIRED"]] for r, c in sorted(counts.items())],
        )

    if report_type in {"department_users", "department_summary"}:
        dcounts: dict[str, int] = {}
        for x in items:
            d = x["department"] or "Unassigned"
            dcounts[d] = dcounts.get(d, 0) + 1
        return (
            "Department Summary",
            ["Department", "Account Count"],
            [[d, c] for d, c in sorted(dcounts.items())],
        )

    cols = [
        "ID", "Full Name", "Username", "Employee ID", "Email", "Department",
        "Designation", "Role", "Status", "Failed Logins", "Reset Required",
        "Expiry Date", "Last Login", "Created Date",
    ]
    return (
        report_type.replace("_", " ").title(),
        cols,
        [[x["id"], x["full_name"], x["username"], x["employee_id"], x["email"], x["department"],
          x["designation"], x["role"], x["account_status"], x["failed_login_attempts"],
          x["must_change_password"], x["account_expires_at"], x["last_login_at"], x["created_at"]] for x in items],
    )


@router.get("/reports/export.csv")
def export_admin_report_csv(
    report_type: str = Query(default="all_accounts", max_length=64),
    role: str = Query(default="", max_length=32),
    status: str = Query(default="", max_length=32),
    department: str = Query(default="", max_length=120),
    date_from: str = Query(default="", max_length=32),
    date_to: str = Query(default="", max_length=32),
    activity_type: str = Query(default="", max_length=80),
    q: str = Query(default="", max_length=120),
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        _, cols, data_rows = _build_report_rows(db, actor, report_type, role, status, department, date_from, date_to, activity_type, q)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for row in data_rows:
        w.writerow(row)
    return Response(
        buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="rcpl_{report_type}.csv"'},
    )


@router.get("/reports/export.xlsx")
def export_admin_report_xlsx(
    report_type: str = Query(default="all_accounts", max_length=64),
    role: str = Query(default="", max_length=32),
    status: str = Query(default="", max_length=32),
    department: str = Query(default="", max_length=120),
    date_from: str = Query(default="", max_length=32),
    date_to: str = Query(default="", max_length=32),
    activity_type: str = Query(default="", max_length=80),
    q: str = Query(default="", max_length=120),
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    with session_scope() as db:
        title, cols, data_rows = _build_report_rows(db, actor, report_type, role, status, department, date_from, date_to, activity_type, q)
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append(cols)
    fill = PatternFill("solid", fgColor="EA580C")
    font = Font(bold=True, color="FFFFFF")
    for idx in range(1, len(cols) + 1):
        c = ws.cell(row=1, column=idx)
        c.fill = fill
        c.font = font
    for row in data_rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="rcpl_{report_type}.xlsx"'},
    )


@router.get("/")
def list_super_admins(actor: User = Depends(require_roles("SUPER_ADMIN"))):
    now = utc_now()
    with session_scope() as db:
        items = db.query(User).filter(User.role == "SUPER_ADMIN").order_by(User.created_at.desc(), User.id.desc()).all()
        active_count = sum(1 for s in items if s.is_active and not getattr(s, "is_locked", False))
        return {"super_admins": [_sa_data(s, now) for s in items], "active_count": active_count}


@router.get("/{sa_id}")
def get_super_admin_detail(sa_id: int, actor: User = Depends(require_roles("SUPER_ADMIN"))):
    with session_scope() as db:
        sa = _get_sa(db, sa_id)
        logs = db.query(AuditLog).filter(or_(AuditLog.actor_user_id == sa.id, AuditLog.resource_id == str(sa.id))).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(40).all()
        return {
            "super_admin": _sa_data(sa),
            "activity": [
                {"id": l.id, "action": l.action, "resource_type": l.resource_type, "resource_id": l.resource_id,
                 "actor_username": l.actor_username, "details": l.details or {},
                 "created_at": l.created_at.isoformat() if l.created_at else None}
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
            username=username, full_name=full_name,
            email=(body.email.strip().lower() if body.email and body.email.strip() else None),
            employee_id=(body.employee_id.strip() if body.employee_id and body.employee_id.strip() else None),
            department=(body.department.strip() if body.department and body.department.strip() else None),
            designation=(body.designation.strip() if body.designation and body.designation.strip() else None),
            password_hash=password_hasher.hash(body.password),
            role="SUPER_ADMIN", is_active=True, must_change_password=False,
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
                raise HTTPException(status_code=409, detail="Cannot deactivate the last active Super Admin account.")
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
def reset_super_admin_password(sa_id: int, body: SuperAdminPasswordResetBody, actor: User = Depends(require_roles("SUPER_ADMIN"))):
    with session_scope() as db:
        sa = _get_sa(db, sa_id)
        sa.password_hash = password_hasher.hash(body.password)
        sa.last_password_reset_at = utc_now()
        sa.must_change_password = bool(body.must_change_password)
        _audit(db, actor, "SUPER_ADMIN_PASSWORD_RESET", sa, {"username": sa.username, "must_change_password": bool(body.must_change_password)})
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
