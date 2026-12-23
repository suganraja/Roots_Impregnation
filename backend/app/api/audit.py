"""Audit Logs (SUPER_ADMIN only): search, filter, paginate, CSV export. READ-ONLY - there is deliberately no
update/delete endpoint and SQLite triggers block UPDATE/DELETE on audit_logs."""
from __future__ import annotations
import csv
import io
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import or_

from .auth import require_roles
from .analytics import _safe
from ..core.audit import write_audit
from ..core.time_utils import format_datetime
from ..database.models import AuditLog, User
from ..database.session import session_scope

router = APIRouter(prefix="/api/audit", tags=["audit"], dependencies=[Depends(require_roles("SUPER_ADMIN"))])


def _query(db, actor, action, resource_type, date_from, date_to, q, result):
    qs = db.query(AuditLog)
    if actor:
        qs = qs.filter(AuditLog.actor_username == actor)
    if action:
        qs = qs.filter(AuditLog.action == action)
    if resource_type:
        qs = qs.filter(AuditLog.resource_type == resource_type)
    if result == "FAILURE":
        qs = qs.filter(AuditLog.action.like("%FAILED%") | AuditLog.action.like("%DENIED%"))
    elif result == "SUCCESS":
        qs = qs.filter(~(AuditLog.action.like("%FAILED%") | AuditLog.action.like("%DENIED%")))
    if date_from:
        qs = qs.filter(AuditLog.created_at >= datetime.combine(date_from, datetime.min.time()))
    if date_to:
        qs = qs.filter(AuditLog.created_at < datetime.combine(date_to + timedelta(days=1), datetime.min.time()))
    if q:
        like = f"%{q}%"
        qs = qs.filter(or_(AuditLog.actor_username.like(like), AuditLog.action.like(like),
                           AuditLog.resource_type.like(like), AuditLog.resource_id.like(like)))
    return qs


def _row(a: AuditLog) -> dict:
    failed = "FAILED" in a.action or "DENIED" in a.action
    return dict(id=a.id, actor=a.actor_username, actor_user_id=a.actor_user_id, action=a.action, target_type=a.resource_type,
                target_id=a.resource_id, result="FAILURE" if failed else "SUCCESS", details=a.details or {},
                created_at=a.created_at.isoformat(sep=" ", timespec="seconds"))


@router.get("")
def list_audit(actor: str | None = None, action: str | None = None, resource_type: str | None = None,
               result: str | None = Query(None, pattern="^(SUCCESS|FAILURE)$"),
               date_from: date | None = None, date_to: date | None = None, q: str | None = Query(None, max_length=100),
               page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)):
    with session_scope() as db:
        qs = _query(db, actor, action, resource_type, date_from, date_to, q, result)
        total = qs.count()
        rows = qs.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
        return dict(total=total, page=page, page_size=page_size, items=[_row(a) for a in rows])


@router.get("/facets")
def facets():
    with session_scope() as db:
        return dict(actions=[r[0] for r in db.query(AuditLog.action).distinct().order_by(AuditLog.action)],
                    resource_types=[r[0] for r in db.query(AuditLog.resource_type).distinct().order_by(AuditLog.resource_type) if r[0]],
                    actors=[r[0] for r in db.query(AuditLog.actor_username).distinct().order_by(AuditLog.actor_username) if r[0]])


@router.get("/export.csv")
def export_csv(actor: str | None = None, action: str | None = None, resource_type: str | None = None,
               result: str | None = Query(None, pattern="^(SUCCESS|FAILURE)$"),
               date_from: date | None = None, date_to: date | None = None, q: str | None = Query(None, max_length=100),
               me: User = Depends(require_roles("SUPER_ADMIN"))):
    with session_scope() as db:
        rows = _query(db, actor, action, resource_type, date_from, date_to, q, result).order_by(AuditLog.id.desc()).limit(50000).all()
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "time", "actor", "action", "target_type", "target_id", "result", "details"])
        for a in rows:
            r = _row(a)
            w.writerow([r["id"], format_datetime(a.created_at), _safe(r["actor"]), _safe(r["action"]), _safe(r["target_type"]),
                        _safe(r["target_id"]), r["result"], _safe(str(r["details"]))])
        write_audit(db, me, "AUDIT_EXPORTED", "AUDIT", "", {"rows": len(rows)})
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="rcpl_audit_log.csv"'})
