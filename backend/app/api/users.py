"""Enterprise User Administration & Security Management APIs.

Extends existing `/api/users` endpoints with full backward compatibility:
- Enforces ADMIN / SUPER_ADMIN RBAC on every endpoint.
- Always assigns role="USER" securely on account creation (no privilege escalation).
- Never exposes password hashes, tokens, or secret credentials.
- Never permits permanent account deletion (preserves audit history).
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta
import io
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import or_

from .auth import password_hasher, require_roles
from ..core.time_utils import utc_now
from ..database.models import AuditLog, User
from ..database.session import session_scope

router = APIRouter(prefix="/api/users", tags=["user-management"])

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ONLINE_WINDOW_MINUTES = 15


class UserCreateBody(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=256)
    email: str | None = Field(default=None, max_length=160)
    employee_id: str | None = Field(default=None, max_length=80)
    department: str | None = Field(default=None, max_length=120)
    designation: str | None = Field(default=None, max_length=120)
    is_active: bool = True
    must_change_password: bool = False
    account_expires_at: str | None = None
    activate_at: str | None = None


class UserUpdateBody(BaseModel):
    full_name: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, max_length=160)
    employee_id: str | None = Field(default=None, max_length=80)
    department: str | None = Field(default=None, max_length=120)
    designation: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None
    must_change_password: bool | None = None
    account_expires_at: str | None = None
    activate_at: str | None = None


class PasswordResetBody(BaseModel):
    password: str = Field(min_length=8, max_length=256)
    must_change_password: bool = True


class BulkStatusBody(BaseModel):
    user_ids: list[int] = Field(min_length=1, max_length=200)
    action: str = Field(pattern="^(activate|deactivate|unlock)$")


def _parse_optional_dt(raw: str | None, field_name: str) -> datetime | None:
    if raw is None or not str(raw).strip():
        return None
    text = str(raw).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
        return dt.replace(tzinfo=None)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid date format for {field_name}")


def _clean_email(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    val = raw.strip().lower()
    if not _EMAIL_RE.match(val):
        raise HTTPException(status_code=400, detail="Invalid email address format")
    return val


def _account_status(user: User, now: datetime) -> str:
    if getattr(user, "is_locked", False):
        return "LOCKED"
    exp = getattr(user, "account_expires_at", None)
    if exp and exp < now:
        return "EXPIRED"
    act = getattr(user, "activate_at", None)
    if not user.is_active:
        if act and act > now:
            return "PENDING_ACTIVATION"
        return "INACTIVE"
    if act and act > now:
        return "PENDING_ACTIVATION"
    return "ACTIVE"


def _user_data(user: User, now: datetime | None = None, creator_map: dict[int, str] | None = None) -> dict:
    ref_now = now or utc_now()
    last_act = getattr(user, "last_activity_at", None) or user.last_login_at
    online = bool(
        user.is_active
        and not getattr(user, "is_locked", False)
        and last_act is not None
        and (ref_now - last_act).total_seconds() <= ONLINE_WINDOW_MINUTES * 60
    )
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
        "account_status": _account_status(user, ref_now),
        "is_online": online,
        "created_by_user_id": user.created_by_user_id,
        "created_by_username": (creator_map or {}).get(user.created_by_user_id) if user.created_by_user_id else None,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "updated_at": user.updated_at.isoformat() if user.updated_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "last_activity_at": getattr(user, "last_activity_at", None).isoformat() if getattr(user, "last_activity_at", None) else None,
        "last_password_reset_at": getattr(user, "last_password_reset_at", None).isoformat() if getattr(user, "last_password_reset_at", None) else None,
        "account_expires_at": getattr(user, "account_expires_at", None).isoformat() if getattr(user, "account_expires_at", None) else None,
        "activate_at": getattr(user, "activate_at", None).isoformat() if getattr(user, "activate_at", None) else None,
    }


def _audit(db, actor: User, action: str, target: User, details: dict):
    db.add(AuditLog(
        actor_user_id=actor.id,
        actor_username=actor.username,
        action=action,
        resource_type="USER",
        resource_id=str(target.id),
        details=details,
    ))


def _scoped_users_query(db, actor: User):
    query = db.query(User).filter(User.role == "USER")
    if actor.role == "ADMIN":
        query = query.filter(User.created_by_user_id == actor.id)
    return query


def _get_owned_user(db, user_id: int, actor: User) -> User:
    user = _scoped_users_query(db, actor).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


def _creator_map(db, users: list[User]) -> dict[int, str]:
    ids = {u.created_by_user_id for u in users if u.created_by_user_id}
    if not ids:
        return {}
    rows = db.query(User.id, User.username).filter(User.id.in_(ids)).all()
    return {r[0]: r[1] for r in rows}


@router.get("/overview")
def users_overview(actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN"))):
    now = utc_now()
    seven_days_ago = now - timedelta(days=7)
    thirty_days_ago = now - timedelta(days=30)
    fourteen_days_ago = now - timedelta(days=14)
    with session_scope() as db:
        users = _scoped_users_query(db, actor).all()
        total = len(users)
        active = sum(1 for u in users if _account_status(u, now) == "ACTIVE")
        inactive = sum(1 for u in users if _account_status(u, now) == "INACTIVE")
        locked = sum(1 for u in users if getattr(u, "is_locked", False))
        expired = sum(1 for u in users if _account_status(u, now) == "EXPIRED")
        pending_act = sum(1 for u in users if _account_status(u, now) == "PENDING_ACTIVATION")
        reset_req = sum(1 for u in users if getattr(u, "must_change_password", False))
        recent_7d = sum(1 for u in users if u.created_at and u.created_at >= seven_days_ago)
        soon_cutoff = now + timedelta(days=30)
        expiring_soon = [
            _user_data(u, now) for u in users
            if getattr(u, "account_expires_at", None) and now <= u.account_expires_at <= soon_cutoff
        ]
        expired_accounts = [_user_data(u, now) for u in users if _account_status(u, now) == "EXPIRED"]
        online = sum(
            1 for u in users
            if u.is_active
            and not getattr(u, "is_locked", False)
            and (getattr(u, "last_activity_at", None) or u.last_login_at) is not None
            and (now - (getattr(u, "last_activity_at", None) or u.last_login_at)).total_seconds() <= ONLINE_WINDOW_MINUTES * 60
        )

        # Department distribution (real DB values)
        dept_counts: dict[str, int] = {}
        for u in users:
            d = (getattr(u, "department", None) or "Unassigned").strip() or "Unassigned"
            dept_counts[d] = dept_counts.get(d, 0) + 1

        # 30-day registration trend
        reg_by_day: dict[str, int] = {}
        for u in users:
            if u.created_at and u.created_at >= thirty_days_ago:
                day = u.created_at.strftime("%Y-%m-%d")
                reg_by_day[day] = reg_by_day.get(day, 0) + 1

        # 14-day login/security activity from AuditLog
        sec_actions = [
            "LOGIN", "LOGIN_FAILED", "LOGOUT", "ACCOUNT_AUTO_LOCKED",
            "LOGIN_LOCKED_BLOCKED", "LOGIN_EXPIRED_BLOCKED", "LOGIN_PENDING_BLOCKED",
            "USER_PASSWORD_RESET", "USER_UNLOCKED", "USER_FORCE_LOGOUT",
            "USER_ACTIVATED", "USER_DEACTIVATED",
        ]
        sec_logs = (
            db.query(AuditLog)
            .filter(or_(AuditLog.resource_type == "USER", AuditLog.action.in_(sec_actions)))
            .order_by(AuditLog.created_at.desc())
            .limit(40)
            .all()
        )
        ack_rows = (
            db.query(AuditLog.resource_id)
            .filter(AuditLog.action == "SECURITY_NOTIFICATION_ACK")
            .all()
        )
        acked_ids = {str(r[0]) for r in ack_rows}

        login_by_day: dict[str, int] = {}
        notifications = []
        severity_map = {
            "ACCOUNT_AUTO_LOCKED": "CRITICAL",
            "LOGIN_LOCKED_BLOCKED": "HIGH",
            "LOGIN_EXPIRED_BLOCKED": "HIGH",
            "LOGIN_FAILED": "MEDIUM",
            "USER_PASSWORD_RESET": "MEDIUM",
            "USER_FORCE_LOGOUT": "MEDIUM",
            "USER_DEACTIVATED": "INFO",
            "USER_ACTIVATED": "INFO",
            "USER_UNLOCKED": "INFO",
        }
        for log in sec_logs:
            if log.action == "LOGIN" and log.created_at and log.created_at >= fourteen_days_ago:
                day = log.created_at.strftime("%Y-%m-%d")
                login_by_day[day] = login_by_day.get(day, 0) + 1
            if log.action in severity_map and len(notifications) < 25:
                notifications.append({
                    "id": log.id,
                    "severity": severity_map[log.action],
                    "action": log.action,
                    "actor_username": log.actor_username,
                    "target_user_id": log.resource_id,
                    "details": log.details or {},
                    "created_at": log.created_at.isoformat() if log.created_at else None,
                    "acknowledged": str(log.id) in acked_ids,
                })

        return {
            "counts": {
                "total_users": total,
                "active_users": active,
                "inactive_users": inactive,
                "locked_accounts": locked,
                "expired_accounts": expired,
                "pending_activation": pending_act,
                "online_users": online,
                "recently_created_7d": recent_7d,
                "password_reset_required": reset_req,
            },
            "departments": [{"department": k, "count": v} for k, v in sorted(dept_counts.items())],
            "registration_trend": [{"date": k, "count": v} for k, v in sorted(reg_by_day.items())],
            "login_trend": [{"date": k, "count": v} for k, v in sorted(login_by_day.items())],
            "expiring_soon": expiring_soon,
            "expired_accounts": expired_accounts,
            "security_notifications": notifications,
            "recent_security_events": [
                {
                    "id": l.id,
                    "action": l.action,
                    "actor_username": l.actor_username,
                    "resource_id": l.resource_id,
                    "details": l.details or {},
                    "created_at": l.created_at.isoformat() if l.created_at else None,
                }
                for l in sec_logs[:12]
            ],
        }


@router.get("/check-username")
def check_username(
    username: str = Query(..., min_length=1, max_length=80),
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    clean = username.strip()
    with session_scope() as db:
        exists = db.query(User.id).filter(User.username == clean).first() is not None
        return {"username": clean, "available": not exists}


@router.post("/security-notifications/{event_id}/acknowledge")
def acknowledge_security_notification(
    event_id: int,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        ev = db.get(AuditLog, event_id)
        if ev is None:
            raise HTTPException(status_code=404, detail="Security notification event not found")
        existing = (
            db.query(AuditLog.id)
            .filter(AuditLog.action == "SECURITY_NOTIFICATION_ACK", AuditLog.resource_id == str(event_id))
            .first()
        )
        if not existing:
            db.add(AuditLog(
                actor_user_id=actor.id,
                actor_username=actor.username,
                action="SECURITY_NOTIFICATION_ACK",
                resource_type="SECURITY_NOTIFICATION",
                resource_id=str(event_id),
                details={"event_action": ev.action, "acknowledged_by": actor.username},
            ))
        return {"acknowledged": True, "event_id": event_id}


@router.get("/audit-logs")
def list_user_audit_logs(
    q: str = Query(default="", max_length=120),
    action: str = Query(default="", max_length=80),
    user_q: str = Query(default="", max_length=80),
    date_from: str = Query(default="", max_length=32),
    date_to: str = Query(default="", max_length=32),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    dt_from = _parse_optional_dt(date_from, "date_from") if date_from.strip() else None
    dt_to = _parse_optional_dt(date_to, "date_to") if date_to.strip() else None
    if dt_to is not None:
        dt_to = dt_to + timedelta(days=1)

    with session_scope() as db:
        query = db.query(AuditLog).filter(
            or_(
                AuditLog.resource_type == "USER",
                AuditLog.action.in_([
                    "LOGIN", "LOGIN_FAILED", "LOGOUT", "ACCOUNT_AUTO_LOCKED",
                    "LOGIN_LOCKED_BLOCKED", "LOGIN_EXPIRED_BLOCKED", "LOGIN_PENDING_BLOCKED",
                    "SECURITY_NOTIFICATION_ACK",
                ]),
            )
        )
        if action.strip():
            query = query.filter(AuditLog.action == action.strip().upper())
        if user_q.strip():
            ulike = f"%{user_q.strip()}%"
            query = query.filter(or_(AuditLog.actor_username.ilike(ulike), AuditLog.resource_id.ilike(ulike)))
        if q.strip():
            like = f"%{q.strip()}%"
            query = query.filter(or_(AuditLog.actor_username.ilike(like), AuditLog.resource_id.ilike(like), AuditLog.action.ilike(like)))
        if dt_from is not None:
            query = query.filter(AuditLog.created_at >= dt_from)
        if dt_to is not None:
            query = query.filter(AuditLog.created_at < dt_to)
        total = query.count()
        rows = (
            query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "items": [
                {
                    "id": l.id,
                    "action": l.action,
                    "actor_username": l.actor_username,
                    "resource_type": l.resource_type,
                    "resource_id": l.resource_id,
                    "ip_address": (l.details or {}).get("ip") if isinstance(l.details, dict) else None,
                    "status": "FAILURE" if ("FAILED" in (l.action or "") or "BLOCKED" in (l.action or "")) else "SUCCESS",
                    "details": l.details or {},
                    "created_at": l.created_at.isoformat() if l.created_at else None,
                }
                for l in rows
            ],
        }


def _filter_users_for_export(
    db, actor: User, now: datetime,
    report_type: str, q: str, department: str, status: str, date_from: str, date_to: str,
) -> list[dict]:
    query = _scoped_users_query(db, actor)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(
            User.username.ilike(like), User.full_name.ilike(like),
            User.email.ilike(like), User.employee_id.ilike(like), User.department.ilike(like),
        ))
    if department.strip():
        query = query.filter(User.department == department.strip())
    if date_from.strip():
        query = query.filter(User.created_at >= _parse_optional_dt(date_from, "date_from"))
    if date_to.strip():
        query = query.filter(User.created_at < (_parse_optional_dt(date_to, "date_to") + timedelta(days=1)))
    users = query.order_by(User.created_at.desc()).all()
    cmap = _creator_map(db, users)
    rows = [_user_data(u, now, cmap) for u in users]
    st_filter = status.strip().upper()
    if report_type == "active":
        st_filter = "ACTIVE"
    elif report_type == "inactive":
        st_filter = "INACTIVE"
    elif report_type == "locked":
        st_filter = "LOCKED"
    elif report_type == "expiring":
        rows = [r for r in rows if r["account_expires_at"] is not None]
    if st_filter:
        rows = [r for r in rows if r["account_status"] == st_filter]
    return rows


@router.get("/export.csv")
def export_users_csv(
    report_type: str = Query(default="all", max_length=32),
    q: str = Query(default="", max_length=120),
    department: str = Query(default="", max_length=120),
    status: str = Query(default="", max_length=32),
    date_from: str = Query(default="", max_length=32),
    date_to: str = Query(default="", max_length=32),
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    now = utc_now()
    buf = io.StringIO()
    writer = csv.writer(buf)
    with session_scope() as db:
        if report_type == "activity":
            logs = (
                db.query(AuditLog)
                .filter(or_(AuditLog.resource_type == "USER", AuditLog.action.in_(["LOGIN", "LOGIN_FAILED", "LOGOUT"])))
                .order_by(AuditLog.created_at.desc())
                .limit(2000)
                .all()
            )
            writer.writerow(["event_id", "timestamp", "action", "actor", "target_id", "ip_address", "details"])
            for l in logs:
                writer.writerow([
                    l.id, l.created_at.isoformat() if l.created_at else "", l.action,
                    l.actor_username, l.resource_id, (l.details or {}).get("ip", ""), str(l.details or {}),
                ])
        elif report_type == "departments":
            serialized = _filter_users_for_export(db, actor, now, "all", q, department, status, date_from, date_to)
            counts: dict[str, int] = {}
            for row in serialized:
                d = row["department"] or "Unassigned"
                counts[d] = counts.get(d, 0) + 1
            writer.writerow(["department", "user_count"])
            for k, v in sorted(counts.items()):
                writer.writerow([k, v])
        else:
            serialized = _filter_users_for_export(db, actor, now, report_type, q, department, status, date_from, date_to)
            cols = [
                "id", "username", "full_name", "employee_id", "email", "department", "designation",
                "role", "account_status", "is_active", "is_locked", "failed_login_attempts",
                "must_change_password", "created_by_username", "activate_at", "account_expires_at",
                "last_login_at", "created_at",
            ]
            writer.writerow(cols)
            for row in serialized:
                writer.writerow([row.get(c, "") for c in cols])

    fname = f"rcpl_users_{report_type or 'all'}.csv"
    return Response(
        buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/export.xlsx")
def export_users_xlsx(
    report_type: str = Query(default="all", max_length=32),
    q: str = Query(default="", max_length=120),
    department: str = Query(default="", max_length=120),
    status: str = Query(default="", max_length=32),
    date_from: str = Query(default="", max_length=32),
    date_to: str = Query(default="", max_length=32),
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    now = utc_now()
    with session_scope() as db:
        serialized = _filter_users_for_export(db, actor, now, report_type, q, department, status, date_from, date_to)
        logs = (
            db.query(AuditLog)
            .filter(or_(AuditLog.resource_type == "USER", AuditLog.action.in_(["LOGIN", "LOGIN_FAILED", "LOGOUT"])))
            .order_by(AuditLog.created_at.desc())
            .limit(500)
            .all()
        )

    wb = Workbook()
    ws = wb.active
    ws.title = "Users"
    cols = [
        "User ID", "Username", "Full Name", "Employee ID", "Email", "Department", "Designation",
        "Role", "Status", "Locked", "Failed Logins", "Reset Required",
        "Created By", "Activation Date", "Expiry Date", "Last Login", "Created At",
    ]
    ws.append(cols)
    fill = PatternFill("solid", fgColor="EA580C")
    font = Font(bold=True, color="FFFFFF")
    for idx in range(1, len(cols) + 1):
        cell = ws.cell(row=1, column=idx)
        cell.fill = fill
        cell.font = font
    for u in serialized:
        ws.append([
            u["id"], u["username"], u["full_name"], u["employee_id"], u["email"],
            u["department"], u["designation"], u["role"], u["account_status"],
            u["is_locked"], u["failed_login_attempts"], u["must_change_password"],
            u["created_by_username"], u["activate_at"], u["account_expires_at"],
            u["last_login_at"], u["created_at"],
        ])

    ws_audit = wb.create_sheet("Activity Log")
    acols = ["Event ID", "Timestamp", "Action", "Performed By", "Target User ID", "IP Address", "Details"]
    ws_audit.append(acols)
    for idx in range(1, len(acols) + 1):
        cell = ws_audit.cell(row=1, column=idx)
        cell.fill = fill
        cell.font = font
    for l in logs:
        ws_audit.append([
            l.id, l.created_at.isoformat() if l.created_at else "", l.action,
            l.actor_username, l.resource_id, (l.details or {}).get("ip", ""), str(l.details or {}),
        ])

    buf = io.BytesIO()
    wb.save(buf)
    fname = f"rcpl_users_{report_type or 'all'}.xlsx"
    return Response(
        buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/")
def list_users(
    q: str = Query(default="", max_length=120),
    department: str = Query(default="", max_length=120),
    status: str = Query(default="", max_length=32),
    created_from: str = Query(default="", max_length=32),
    created_to: str = Query(default="", max_length=32),
    sort: str = Query(default="created_desc", max_length=32),
    page: int | None = Query(default=None, ge=1),
    page_size: int | None = Query(default=None, ge=1, le=200),
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    now = utc_now()
    dt_from = _parse_optional_dt(created_from, "created_from") if created_from.strip() else None
    dt_to = _parse_optional_dt(created_to, "created_to") if created_to.strip() else None
    if dt_to is not None:
        dt_to = dt_to + timedelta(days=1)

    with session_scope() as db:
        all_dept_rows = _scoped_users_query(db, actor).with_entities(User.department).all()
        departments = sorted({r[0] for r in all_dept_rows if r[0]})

        query = _scoped_users_query(db, actor)
        if q.strip():
            like = f"%{q.strip()}%"
            query = query.filter(
                or_(
                    User.username.ilike(like),
                    User.full_name.ilike(like),
                    User.email.ilike(like),
                    User.employee_id.ilike(like),
                    User.department.ilike(like),
                )
            )
        if department.strip():
            query = query.filter(User.department == department.strip())
        if dt_from is not None:
            query = query.filter(User.created_at >= dt_from)
        if dt_to is not None:
            query = query.filter(User.created_at < dt_to)

        users = query.order_by(User.created_at.desc(), User.id.desc()).all()
        cmap = _creator_map(db, users)
        items = [_user_data(u, now, cmap) for u in users]
        if status.strip():
            st = status.strip().upper()
            items = [item for item in items if item["account_status"] == st]

        if sort == "name_asc":
            items.sort(key=lambda x: (x["full_name"] or "").lower())
        elif sort == "status":
            items.sort(key=lambda x: x["account_status"] or "")
        elif sort == "last_login":
            items.sort(key=lambda x: x["last_login_at"] or "", reverse=True)
        elif sort == "created_asc":
            items.sort(key=lambda x: x["created_at"] or "")
        else:
            items.sort(key=lambda x: x["created_at"] or "", reverse=True)

        total = len(items)
        if page is not None and page_size is not None:
            start = (page - 1) * page_size
            items = items[start:start + page_size]

        return {
            "users": items,
            "total": total,
            "page": page or 1,
            "page_size": page_size or total,
            "departments": departments,
        }


@router.get("/{user_id}")
def get_user_detail(
    user_id: int,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    now = utc_now()
    with session_scope() as db:
        user = _get_owned_user(db, user_id, actor)
        cmap = _creator_map(db, [user])
        logs = (
            db.query(AuditLog)
            .filter(AuditLog.resource_type == "USER", AuditLog.resource_id == str(user.id))
            .order_by(AuditLog.created_at.desc())
            .limit(40)
            .all()
        )
        return {
            "user": _user_data(user, now, cmap),
            "activity": [
                {
                    "id": l.id,
                    "action": l.action,
                    "actor_username": l.actor_username,
                    "details": l.details or {},
                    "created_at": l.created_at.isoformat() if l.created_at else None,
                }
                for l in logs
            ],
        }


@router.post("/", status_code=201)
def create_user(
    body: UserCreateBody,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    username = body.username.strip()
    full_name = body.full_name.strip()
    email = _clean_email(body.email)
    employee_id = body.employee_id.strip() if body.employee_id and body.employee_id.strip() else None
    department = body.department.strip() if body.department and body.department.strip() else None
    designation = body.designation.strip() if body.designation and body.designation.strip() else None
    expires_at = _parse_optional_dt(body.account_expires_at, "account_expires_at")
    activate_at = _parse_optional_dt(body.activate_at, "activate_at")

    if not username or not full_name:
        raise HTTPException(status_code=400, detail="Username and full name are required")

    with session_scope() as db:
        if db.query(User).filter(User.username == username).first():
            raise HTTPException(status_code=409, detail="Username already exists")
        if employee_id and db.query(User).filter(User.employee_id == employee_id).first():
            raise HTTPException(status_code=409, detail="Employee ID already exists")

        user = User(
            username=username,
            full_name=full_name,
            email=email,
            employee_id=employee_id,
            department=department,
            designation=designation,
            password_hash=password_hasher.hash(body.password),
            role="USER",
            is_active=bool(body.is_active),
            must_change_password=bool(body.must_change_password),
            account_expires_at=expires_at,
            activate_at=activate_at,
            created_by_user_id=actor.id,
        )
        db.add(user)
        db.flush()

        _audit(db, actor, "USER_CREATED", user, {
            "username": username,
            "role": "USER",
            "department": department,
            "employee_id": employee_id,
            "is_active": bool(body.is_active),
            "must_change_password": bool(body.must_change_password),
        })

        db.refresh(user)
        return {"user": _user_data(user, utc_now(), {actor.id: actor.username}), "message": "User account created"}


@router.patch("/{user_id}")
def update_user(
    user_id: int,
    body: UserUpdateBody,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="No changes supplied")

    with session_scope() as db:
        user = _get_owned_user(db, user_id, actor)
        audit_changes = {}

        if "full_name" in changes:
            full_name = (changes["full_name"] or "").strip()
            if not full_name:
                raise HTTPException(status_code=400, detail="Full name cannot be empty")
            user.full_name = full_name
            audit_changes["full_name"] = full_name

        if "email" in changes:
            email = _clean_email(changes["email"])
            user.email = email
            audit_changes["email"] = email

        if "employee_id" in changes:
            emp = (changes["employee_id"] or "").strip() or None
            if emp and db.query(User).filter(User.employee_id == emp, User.id != user.id).first():
                raise HTTPException(status_code=409, detail="Employee ID already exists")
            user.employee_id = emp
            audit_changes["employee_id"] = emp

        if "department" in changes:
            user.department = (changes["department"] or "").strip() or None
            audit_changes["department"] = user.department

        if "designation" in changes:
            user.designation = (changes["designation"] or "").strip() or None
            audit_changes["designation"] = user.designation

        if "is_active" in changes:
            if changes["is_active"] is None:
                raise HTTPException(status_code=400, detail="Account status is required")
            user.is_active = bool(changes["is_active"])
            audit_changes["is_active"] = bool(changes["is_active"])

        if "must_change_password" in changes and changes["must_change_password"] is not None:
            user.must_change_password = bool(changes["must_change_password"])
            audit_changes["must_change_password"] = user.must_change_password

        if "account_expires_at" in changes:
            user.account_expires_at = _parse_optional_dt(changes["account_expires_at"], "account_expires_at")
            audit_changes["account_expires_at"] = changes["account_expires_at"]

        if "activate_at" in changes:
            user.activate_at = _parse_optional_dt(changes["activate_at"], "activate_at")
            audit_changes["activate_at"] = changes["activate_at"]

        if not audit_changes:
            raise HTTPException(status_code=400, detail="No valid changes supplied")

        action = "USER_UPDATED"
        if list(audit_changes.keys()) == ["is_active"]:
            action = "USER_ACTIVATED" if audit_changes["is_active"] else "USER_DEACTIVATED"

        _audit(db, actor, action, user, audit_changes)
        db.flush()
        db.refresh(user)
        cmap = _creator_map(db, [user])
        return {"user": _user_data(user, utc_now(), cmap), "message": "User account updated"}


@router.post("/{user_id}/reset-password")
def reset_user_password(
    user_id: int,
    body: PasswordResetBody,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        user = _get_owned_user(db, user_id, actor)
        user.password_hash = password_hasher.hash(body.password)
        user.last_password_reset_at = utc_now()
        user.must_change_password = bool(body.must_change_password)
        _audit(db, actor, "USER_PASSWORD_RESET", user, {
            "username": user.username,
            "must_change_password": bool(body.must_change_password),
        })
        db.flush()
        return {"message": "Password reset successfully"}


@router.post("/{user_id}/unlock")
def unlock_user(
    user_id: int,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        user = _get_owned_user(db, user_id, actor)
        user.is_locked = False
        user.failed_login_attempts = 0
        _audit(db, actor, "USER_UNLOCKED", user, {"username": user.username})
        db.flush()
        db.refresh(user)
        return {"user": _user_data(user, utc_now(), _creator_map(db, [user])), "message": "Account unlocked"}


@router.post("/{user_id}/force-logout")
def force_logout_user(
    user_id: int,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        user = _get_owned_user(db, user_id, actor)
        user.last_activity_at = None
        _audit(db, actor, "USER_FORCE_LOGOUT", user, {"username": user.username})
        db.flush()
        return {"message": f"Force logout recorded for {user.username}"}


@router.post("/bulk-status")
def bulk_update_status(
    body: BulkStatusBody,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    updated = 0
    with session_scope() as db:
        for uid in set(body.user_ids):
            user = _scoped_users_query(db, actor).filter(User.id == uid).first()
            if user is None:
                continue
            if body.action == "activate":
                user.is_active = True
                _audit(db, actor, "USER_ACTIVATED", user, {"bulk": True})
            elif body.action == "deactivate":
                user.is_active = False
                _audit(db, actor, "USER_DEACTIVATED", user, {"bulk": True})
            elif body.action == "unlock":
                user.is_locked = False
                user.failed_login_attempts = 0
                _audit(db, actor, "USER_UNLOCKED", user, {"bulk": True})
            updated += 1
    return {"updated": updated, "action": body.action}
