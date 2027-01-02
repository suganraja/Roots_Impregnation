"""Role-Wise Activity Tracking, Account Timeline & Session History APIs.

Reuses the existing append-only `audit_logs` table (ZERO destructive DB ops, ZERO migrations).
Tracks USER, ADMIN, and SUPER_ADMIN activity independently with strict backend RBAC.
Never logs or returns plain-text passwords, hashes, JWT tokens, cookies, or secrets.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta
import hashlib
import io
import re
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import or_

from .auth import COOKIE_NAME, decode_token, get_current_user, require_roles
from ..core.time_utils import utc_now
from ..database.models import AuditLog, User
from ..database.session import session_scope

router = APIRouter(prefix="/api/activity", tags=["activity-tracking"])

_SENSITIVE_KEY_RE = re.compile(r"(pass|pwd|secret|token|hash|cookie|auth|credential|key)", re.I)
_ALLOWED_CLIENT_ACTIONS = frozenset({
    "PAGE_VIEW", "BUTTON_CLICK", "TAB_SELECT", "MENU_SELECT", "SEARCH",
    "FILTER_APPLY", "FORM_SUBMIT", "MODAL_OPEN", "RECORD_VIEW",
    "REPORT_SELECT", "REPORT_EXPORT", "FILE_DOWNLOAD", "OPERATION_FAILED",
})

_dedupe_lock = threading.Lock()
_recent_events: dict[tuple, float] = {}
DEDUPE_WINDOW_SECONDS = 2.0


def parse_user_agent(ua: str) -> tuple[str, str]:
    text = (ua or "").strip()
    if not text:
        return ("Unknown", "Unknown")
    browser = "Unknown"
    if "Edg/" in text:
        browser = "Edge"
    elif "Chrome/" in text:
        browser = "Chrome"
    elif "Firefox/" in text:
        browser = "Firefox"
    elif "Safari/" in text:
        browser = "Safari"
    os_name = "Unknown"
    if "Windows" in text:
        os_name = "Windows"
    elif "Mac OS X" in text or "Macintosh" in text:
        os_name = "macOS"
    elif "Android" in text:
        os_name = "Android"
    elif "iPhone" in text or "iPad" in text:
        os_name = "iOS"
    elif "Linux" in text:
        os_name = "Linux"
    return (browser, os_name)


def safe_session_ref(request: Request) -> str:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return ""
    try:
        payload = decode_token(token)
        jti = str(payload.get("jti") or "")
        return hashlib.sha256(jti.encode("utf-8")).hexdigest()[:12] if jti else ""
    except Exception:
        return ""


def _sanitize_dict(data: dict | None) -> dict:
    if not isinstance(data, dict):
        return {}
    clean: dict = {}
    for k, v in data.items():
        ks = str(k)[:60]
        if _SENSITIVE_KEY_RE.search(ks):
            continue
        if isinstance(v, (str, int, float, bool)) or v is None:
            clean[ks] = str(v)[:200] if isinstance(v, str) else v
        elif isinstance(v, list):
            clean[ks] = [str(x)[:80] for x in v[:10]]
    return clean


class ActivityEventBody(BaseModel):
    action_type: str = Field(min_length=2, max_length=40)
    module: str = Field(default="GENERAL", max_length=60)
    page: str = Field(default="", max_length=120)
    route: str = Field(default="", max_length=200)
    previous_page: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=240)
    result: str = Field(default="SUCCESS", pattern="^(SUCCESS|FAILURE)$")
    failure_reason: str = Field(default="", max_length=200)
    related_record_id: str = Field(default="", max_length=80)
    metadata: dict = Field(default_factory=dict)


@router.post("/event")
def record_client_event(
    body: ActivityEventBody,
    request: Request,
    actor: User = Depends(get_current_user),
):
    action = body.action_type.strip().upper()
    if action not in _ALLOWED_CLIENT_ACTIONS:
        raise HTTPException(status_code=400, detail="Unsupported activity event type")

    key = (actor.id, action, body.route[:120], body.page[:80], body.description[:80])
    now_ts = time.monotonic()
    with _dedupe_lock:
        last = _recent_events.get(key)
        if last is not None and (now_ts - last) < DEDUPE_WINDOW_SECONDS:
            return {"recorded": False, "deduplicated": True}
        _recent_events[key] = now_ts
        if len(_recent_events) > 2000:
            cutoff = now_ts - 10.0
            for k in [k for k, t in _recent_events.items() if t < cutoff]:
                _recent_events.pop(k, None)

    browser, os_name = parse_user_agent(request.headers.get("user-agent", ""))
    ip_addr = request.client.host if request.client else ""
    sref = safe_session_ref(request)

    details = {
        "actor_role": actor.role,
        "module": body.module[:60],
        "page": body.page[:120],
        "route": body.route[:200],
        "previous_page": body.previous_page[:120],
        "description": body.description[:240],
        "result": body.result,
        "failure_reason": body.failure_reason[:200],
        "related_record_id": body.related_record_id[:80],
        "ip": ip_addr,
        "browser": browser,
        "os": os_name,
        "session_ref": sref,
        "meta": _sanitize_dict(body.metadata),
    }

    with session_scope() as db:
        entry = AuditLog(
            actor_user_id=actor.id,
            actor_username=actor.username,
            action=action,
            resource_type=body.module.strip().upper()[:40] or "UI",
            resource_id=body.related_record_id[:120] or body.route[:120],
            details=details,
        )
        db.add(entry)
        db.flush()
        return {"recorded": True, "event_id": entry.id}


def _normalize_log(l: AuditLog, role_map: dict[int, str]) -> dict:
    d = l.details if isinstance(l.details, dict) else {}
    actor_role = d.get("actor_role") or d.get("role") or role_map.get(l.actor_user_id or -1, "")
    result = d.get("result") or ("FAILURE" if ("FAILED" in (l.action or "") or "BLOCKED" in (l.action or "")) else "SUCCESS")
    return {
        "id": l.id,
        "actor_user_id": l.actor_user_id,
        "actor_username": l.actor_username or "system",
        "actor_role": actor_role or "—",
        "target_type": l.resource_type,
        "target_id": l.resource_id,
        "module": d.get("module") or l.resource_type or "SYSTEM",
        "page": d.get("page") or "",
        "route": d.get("route") or "",
        "action": l.action,
        "description": d.get("description") or "",
        "timestamp": l.created_at.isoformat() if l.created_at else None,
        "ip_address": d.get("ip") or "",
        "browser": d.get("browser") or "",
        "os": d.get("os") or "",
        "session_ref": d.get("session_ref") or "",
        "result": result,
        "failure_reason": d.get("failure_reason") or "",
        "details": d,
    }


def _parse_dt(raw: str) -> datetime | None:
    if not raw or not raw.strip():
        return None
    try:
        return datetime.fromisoformat(raw.strip().replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid date: {raw}")


def _query_role_activity(
    db, actor: User, role: str,
    username: str, account_id: int | None, module: str, page_q: str,
    action_type: str, result: str, ip_address: str, date_from: str, date_to: str,
    session_ref: str, q: str, sort: str,
) -> list[dict]:
    req_role = role.upper()
    if actor.role == "USER":
        if req_role not in {"USER", "OWN"}:
            raise HTTPException(status_code=403, detail="Permission denied")
    elif actor.role == "ADMIN":
        if req_role == "SUPER_ADMIN" or req_role == "ALL":
            raise HTTPException(status_code=403, detail="Super Admin access required")

    user_rows = db.query(User.id, User.role, User.created_by_user_id).all()
    role_map = {r[0]: r[1] for r in user_rows}
    allowed_ids: set[int] | None = None

    if actor.role == "USER":
        allowed_ids = {actor.id}
    elif actor.role == "ADMIN":
        if req_role == "ADMIN":
            allowed_ids = {actor.id}
        else:
            allowed_ids = {r[0] for r in user_rows if r[1] == "USER" and r[2] == actor.id} | {actor.id}
    elif req_role in {"USER", "ADMIN", "SUPER_ADMIN"}:
        allowed_ids = {r[0] for r in user_rows if r[1] == req_role}

    qs = db.query(AuditLog)
    if allowed_ids is not None:
        if not allowed_ids:
            return []
        qs = qs.filter(AuditLog.actor_user_id.in_(allowed_ids))
    if account_id is not None:
        qs = qs.filter(or_(AuditLog.actor_user_id == account_id, AuditLog.resource_id == str(account_id)))
    if username.strip():
        qs = qs.filter(AuditLog.actor_username.ilike(f"%{username.strip()}%"))
    if action_type.strip():
        qs = qs.filter(AuditLog.action == action_type.strip().upper())
    dt_from = _parse_dt(date_from)
    dt_to = _parse_dt(date_to)
    if dt_from:
        qs = qs.filter(AuditLog.created_at >= dt_from)
    if dt_to:
        qs = qs.filter(AuditLog.created_at < dt_to + timedelta(days=1))
    if q.strip():
        like = f"%{q.strip()}%"
        qs = qs.filter(or_(AuditLog.actor_username.ilike(like), AuditLog.action.ilike(like), AuditLog.resource_id.ilike(like), AuditLog.resource_type.ilike(like)))

    order = AuditLog.created_at.asc() if sort == "oldest" else AuditLog.created_at.desc()
    rows = qs.order_by(order, AuditLog.id.asc() if sort == "oldest" else AuditLog.id.desc()).limit(2000).all()

    items = [_normalize_log(r, role_map) for r in rows]
    if module.strip():
        m = module.strip().lower()
        items = [i for i in items if m in (i["module"] or "").lower()]
    if page_q.strip():
        pq = page_q.strip().lower()
        items = [i for i in items if pq in (i["page"] or "").lower() or pq in (i["route"] or "").lower()]
    if result.strip():
        rv = result.strip().upper()
        items = [i for i in items if (i["result"] or "").upper() == rv]
    if ip_address.strip():
        ipq = ip_address.strip()
        items = [i for i in items if ipq in (i["ip_address"] or "")]
    if session_ref.strip():
        sr = session_ref.strip().lower()
        items = [i for i in items if sr in (i["session_ref"] or "").lower()]
    return items


@router.get("/role/{role}")
def list_role_activity(
    role: str,
    username: str = Query(default="", max_length=80),
    account_id: int | None = Query(default=None),
    module: str = Query(default="", max_length=60),
    page_q: str = Query(default="", max_length=120),
    action_type: str = Query(default="", max_length=80),
    result: str = Query(default="", max_length=20),
    ip_address: str = Query(default="", max_length=80),
    date_from: str = Query(default="", max_length=32),
    date_to: str = Query(default="", max_length=32),
    session_ref: str = Query(default="", max_length=64),
    q: str = Query(default="", max_length=120),
    sort: str = Query(default="newest", pattern="^(newest|oldest)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=200),
    actor: User = Depends(get_current_user),
):
    if role.upper() not in {"USER", "ADMIN", "SUPER_ADMIN", "ALL", "OWN"}:
        raise HTTPException(status_code=400, detail="Invalid role filter")
    with session_scope() as db:
        items = _query_role_activity(
            db, actor, role, username, account_id, module, page_q,
            action_type, result, ip_address, date_from, date_to, session_ref, q, sort,
        )
    total = len(items)
    start = (page - 1) * page_size
    return {"role": role.upper(), "total": total, "page": page, "page_size": page_size, "items": items[start:start + page_size]}


@router.get("/timeline/{account_id}")
def account_timeline(
    account_id: int,
    sort: str = Query(default="oldest", pattern="^(newest|oldest)$"),
    actor: User = Depends(get_current_user),
):
    with session_scope() as db:
        target = db.get(User, account_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Account not found")
        if actor.role == "USER" and actor.id != target.id:
            raise HTTPException(status_code=403, detail="Permission denied")
        if actor.role == "ADMIN" and target.id != actor.id and not (target.role == "USER" and target.created_by_user_id == actor.id):
            raise HTTPException(status_code=403, detail="Permission denied")

        role_map = {r[0]: r[1] for r in db.query(User.id, User.role).all()}
        order = AuditLog.created_at.asc() if sort == "oldest" else AuditLog.created_at.desc()
        rows = (
            db.query(AuditLog)
            .filter(or_(AuditLog.actor_user_id == target.id, AuditLog.resource_id == str(target.id)))
            .order_by(order, AuditLog.id.asc() if sort == "oldest" else AuditLog.id.desc())
            .limit(500)
            .all()
        )
        items = [_normalize_log(r, role_map) for r in rows]
        earliest = min((i["timestamp"] for i in items if i["timestamp"]), default=None)
        return {
            "account": {"id": target.id, "username": target.username, "full_name": target.full_name, "role": target.role, "created_at": target.created_at.isoformat() if target.created_at else None},
            "tracking_available_from": earliest,
            "total": len(items),
            "timeline": items,
        }


@router.get("/sessions/{role}")
def role_session_history(
    role: str,
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    req_role = role.upper()
    if req_role not in {"USER", "ADMIN", "SUPER_ADMIN", "ALL"}:
        raise HTTPException(status_code=400, detail="Invalid role")
    if actor.role == "ADMIN" and req_role in {"ADMIN", "SUPER_ADMIN", "ALL"}:
        raise HTTPException(status_code=403, detail="Super Admin access required")

    with session_scope() as db:
        u_q = db.query(User)
        if actor.role == "ADMIN":
            u_q = u_q.filter(User.role == "USER", User.created_by_user_id == actor.id)
        elif req_role != "ALL":
            u_q = u_q.filter(User.role == req_role)
        users = u_q.all()
        imap = {u.id: u for u in users}
        if not imap:
            return {"sessions": []}

        logs = (
            db.query(AuditLog)
            .filter(
                AuditLog.actor_user_id.in_(imap.keys()),
                AuditLog.action.in_(["LOGIN", "LOGOUT", "USER_FORCE_LOGOUT", "ADMIN_FORCE_LOGOUT", "SUPER_ADMIN_FORCE_LOGOUT"]),
            )
            .order_by(AuditLog.created_at.desc())
            .limit(400)
            .all()
        )
        sessions = []
        for l in logs:
            if l.action != "LOGIN":
                continue
            d = l.details if isinstance(l.details, dict) else {}
            u = imap.get(l.actor_user_id)
            sref = d.get("session_ref") or ""
            status = "ACTIVE" if (u and u.is_active and not getattr(u, "is_locked", False) and (utc_now() - l.created_at).total_seconds() < 8 * 3600) else "EXPIRED"
            sessions.append({
                "event_id": l.id,
                "account_id": l.actor_user_id,
                "username": l.actor_username,
                "role": u.role if u else "",
                "login_at": l.created_at.isoformat() if l.created_at else None,
                "logout_at": None,
                "last_activity": u.last_activity_at.isoformat() if (u and getattr(u, "last_activity_at", None)) else None,
                "ip_address": d.get("ip") or "",
                "browser": d.get("browser") or "",
                "os": d.get("os") or "",
                "session_ref": sref,
                "session_status": status,
            })
        return {"sessions": sessions}


@router.get("/export.csv")
def export_activity_csv(
    role: str = Query(default="USER"),
    q: str = Query(default=""),
    action_type: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    sort: str = Query(default="newest"),
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    with session_scope() as db:
        items = _query_role_activity(db, actor, role, "", None, "", "", action_type, "", "", date_from, date_to, "", q, sort)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Event ID", "Account ID", "Username", "Role", "Module", "Page", "Action", "Target", "Timestamp", "IP", "Browser", "OS", "Session Ref", "Result"])
    for i in items:
        w.writerow([i["id"], i["actor_user_id"], i["actor_username"], i["actor_role"], i["module"], i["page"], i["action"], f'{i["target_type"]} #{i["target_id"]}', i["timestamp"], i["ip_address"], i["browser"], i["os"], i["session_ref"], i["result"]])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="rcpl_{role.lower()}_activity.csv"'})


@router.get("/export.xlsx")
def export_activity_xlsx(
    role: str = Query(default="USER"),
    q: str = Query(default=""),
    action_type: str = Query(default=""),
    date_from: str = Query(default=""),
    date_to: str = Query(default=""),
    sort: str = Query(default="newest"),
    actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN")),
):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    with session_scope() as db:
        items = _query_role_activity(db, actor, role, "", None, "", "", action_type, "", "", date_from, date_to, "", q, sort)
    wb = Workbook()
    ws = wb.active
    ws.title = f"{role.upper()} Activity"[:31]
    cols = ["Event ID", "Account ID", "Username", "Role", "Module", "Page", "Action", "Target", "Timestamp", "IP", "Browser", "OS", "Session Ref", "Result"]
    ws.append(cols)
    fill = PatternFill("solid", fgColor="EA580C")
    font = Font(bold=True, color="FFFFFF")
    for idx in range(1, len(cols) + 1):
        c = ws.cell(row=1, column=idx)
        c.fill = fill
        c.font = font
    for i in items:
        ws.append([i["id"], i["actor_user_id"], i["actor_username"], i["actor_role"], i["module"], i["page"], i["action"], f'{i["target_type"]} #{i["target_id"]}', i["timestamp"], i["ip_address"], i["browser"], i["os"], i["session_ref"], i["result"]])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="rcpl_{role.lower()}_activity.xlsx"'})
