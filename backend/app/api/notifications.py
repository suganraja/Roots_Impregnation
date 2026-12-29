"""Unified Notification Center API.

Consolidates important persisted events from:
- Process Alerts (GlobalBasketEvent: LIFO violations, capacity/transition/route rejections)
- Anomalies (Anomaly records including AMBIGUOUS_IDENTITY — historical records never deleted)
- Review Items (pending GlobalIdentityReview records)
- System Events (backup/restore, camera/system notifications)

Per-user read/acknowledgment state is preserved via NotificationRead without modifying source records.
"""
from __future__ import annotations

from datetime import date, datetime, time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from .auth import get_current_user
from ..core.runtime_settings import get_setting
from ..core.time_utils import ist_iso
from ..database.global_live_models import GlobalBasket, GlobalBasketEvent, GlobalIdentityReview
from ..database.models import Anomaly, User
from ..database.models_ext import Notification, NotificationPreference, NotificationRead
from ..database.session import session_scope

router = APIRouter(prefix="/api/notifications", tags=["notifications"], dependencies=[Depends(get_current_user)])
SEV_RANK = {"INFO": 0, "WARNING": 1, "CRITICAL": 2}
CATEGORIES = ("PROCESS_ALERT", "ANOMALY", "REVIEW", "SYSTEM")

IMPORTANT_PROCESS_EVENTS = {
    "Z1_LIFO_VIOLATION": ("CRITICAL", "VIP LIFO Violation"),
    "VIP_LIFO_ORDER_NOT_SATISFIED": ("CRITICAL", "VIP LIFO Order Not Satisfied"),
    "CAPACITY_REJECTED": ("WARNING", "Tank Capacity Full"),
    "TARGET_ZONE_FULL": ("WARNING", "Target Tank Full"),
    "INVALID_ROUTE_TRANSITION": ("WARNING", "Invalid Route Transition"),
    "TRANSITION_REJECTED": ("WARNING", "Tank Transition Rejected"),
}


class PrefBody(BaseModel):
    muted_categories: list[str] = []
    min_severity: str = "INFO"


def _source_for_notification(n: Notification) -> str:
    dk = str(n.dedupe_key or "").lower()
    if dk.startswith("proc:"):
        return "Global LIVE Process"
    if dk.startswith("anomaly:"):
        return "Anomaly History"
    if dk.startswith("review:"):
        return "Identity Review"
    if dk.startswith("backup:") or dk.startswith("restore:"):
        return "Database Backup"
    if dk.startswith("camera:"):
        return "Camera Monitoring"
    if n.category == "PROCESS_ALERT":
        return "Global LIVE Process"
    if n.category == "ANOMALY":
        return "Anomaly History"
    if n.category == "REVIEW":
        return "Identity Review"
    return "System"


def notify(db, severity: str, category: str, title: str, message: str = "", link: str = "",
           audience: str = "ALL", dedupe_key: str | None = None, created_at: datetime | None = None):
    """Create a notification idempotently (skips if dedupe_key already exists)."""
    if not get_setting("notification.enabled"):
        return None
    if dedupe_key and db.query(Notification.id).filter(Notification.dedupe_key == dedupe_key).first():
        return None
    sev = str(severity or "INFO").upper()
    if sev not in SEV_RANK:
        sev = "INFO"
    cat = str(category or "SYSTEM").upper()
    kwargs = dict(
        severity=sev,
        category=cat,
        title=title[:160],
        message=message or "",
        link=link or "",
        audience=audience,
        dedupe_key=dedupe_key,
    )
    if created_at is not None:
        kwargs["created_at"] = created_at
    n = Notification(**kwargs)
    db.add(n)
    return n


def sync_from_events(db):
    """Idempotently ingest important persisted events from Anomalies, Process Alerts, and Reviews."""
    if not get_setting("notification.enabled"):
        return

    # 1. Important persisted Anomaly records (including AMBIGUOUS_IDENTITY)
    for a in db.query(Anomaly).filter(Anomaly.id > 0).order_by(Anomaly.id.desc()).limit(100).all():
        kind_u = str(a.kind or "ANOMALY").upper()
        sev = "CRITICAL" if kind_u in {"AMBIGUOUS_IDENTITY", "LIFO_VIOLATION", "IDENTITY_SWAP"} else "WARNING"
        cam = f" ({a.camera_id})" if a.camera_id else ""
        notify(
            db,
            sev,
            "ANOMALY",
            f"Anomaly: {a.kind}",
            f"{a.detail or ''}{cam}".strip(),
            "/notifications?category=ANOMALY",
            audience="ALL",
            dedupe_key=f"anomaly:{a.id}",
            created_at=a.occurred_at,
        )

    # 2. Important persisted Global LIVE Process Alert events
    ev_rows = db.execute(
        select(GlobalBasketEvent, GlobalBasket.basket_id, GlobalBasket.batch_id)
        .outerjoin(GlobalBasket, GlobalBasket.id == GlobalBasketEvent.global_basket_id)
        .where(GlobalBasketEvent.event_type.in_(tuple(IMPORTANT_PROCESS_EVENTS.keys())))
        .order_by(GlobalBasketEvent.id.desc())
        .limit(100)
    ).all()
    for ev, basket_id, batch_id in ev_rows:
        sev, label = IMPORTANT_PROCESS_EVENTS.get(ev.event_type, ("WARNING", ev.event_type))
        parts = []
        if basket_id:
            parts.append(f"Basket {basket_id}")
        if batch_id:
            parts.append(f"Batch {batch_id}")
        if ev.zone_id:
            parts.append(f"Zone {ev.zone_id}")
        if ev.camera_id:
            parts.append(f"Camera {ev.camera_id}")
        detail = (ev.detail or {}).get("reason") if isinstance(ev.detail, dict) else None
        msg = " | ".join(parts + ([str(detail)] if detail else []))
        notify(
            db,
            sev,
            "PROCESS_ALERT",
            f"{label}: {basket_id or ev.zone_id or ev.event_type}",
            msg,
            "/live",
            audience="ALL",
            dedupe_key=f"proc:{ev.id}",
            created_at=ev.occurred_at,
        )

    # 3. Unresolved pending GlobalIdentityReview records
    pending_reviews = db.execute(
        select(GlobalIdentityReview)
        .where(GlobalIdentityReview.status == "PENDING")
        .order_by(GlobalIdentityReview.id.desc())
        .limit(100)
    ).scalars().all()
    for rev in pending_reviews:
        ev = rev.evidence or {}
        cam = ev.get("camera_id")
        zone = ev.get("zone_id")
        candidates = ", ".join(rev.candidate_basket_ids or [])
        parts = [p for p in [f"Candidates: {candidates}" if candidates else "", f"Zone {zone}" if zone else "", f"Camera {cam}" if cam else ""] if p]
        notify(
            db,
            "WARNING",
            "REVIEW",
            f"Identity Review Required: {rev.review_type}",
            f"{rev.reason or 'Manual verification required.'} {' | '.join(parts)}".strip(),
            "/global-identity-reviews",
            audience="ALL",
            dedupe_key=f"review:{rev.id}",
            created_at=rev.created_at,
        )


def _visible(db, user: User):
    """Unified visibility scoped strictly by role RBAC (no hidden category/severity preferences)."""
    q = db.query(Notification)
    if user.role != "SUPER_ADMIN":
        q = q.filter(Notification.audience == "ALL")
    return q


def _unread_filter(user: User):
    return ~Notification.id.in_(
        select(NotificationRead.notification_id).where(NotificationRead.user_id == user.id)
    )


@router.get("")
def list_notifications(
    status: str = Query("all", pattern="^(all|unread|read)$"),
    severity: str | None = None,
    category: str | None = None,
    q: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
):
    with session_scope() as db:
        sync_from_events(db)
        db.flush()
        base = _visible(db, user)
        unread_total = base.filter(_unread_filter(user)).count()
        critical_total = base.filter(Notification.severity == "CRITICAL").count()
        warning_total = base.filter(Notification.severity == "WARNING").count()

        qry = base
        if status == "unread":
            qry = qry.filter(_unread_filter(user))
        elif status == "read":
            qry = qry.filter(~_unread_filter(user))
        if severity:
            qry = qry.filter(Notification.severity == severity.upper())
        if category:
            qry = qry.filter(Notification.category == category.upper())
        if q and q.strip():
            term = f"%{q.strip().lower()}%"
            qry = qry.filter(or_(
                func.lower(Notification.title).like(term),
                func.lower(Notification.message).like(term),
                func.lower(Notification.category).like(term),
            ))
        if date_from:
            qry = qry.filter(Notification.created_at >= datetime.combine(date_from, time.min))
        if date_to:
            qry = qry.filter(Notification.created_at <= datetime.combine(date_to, time.max))

        total = qry.count()
        rows = qry.order_by(Notification.created_at.desc(), Notification.id.desc()).offset(offset).limit(limit).all()
        read_ids = {
            r[0] for r in db.query(NotificationRead.notification_id)
            .filter(NotificationRead.user_id == user.id, NotificationRead.notification_id.in_([n.id for n in rows] or [0]))
        }
        return dict(
            total=total,
            unread_count=unread_total,
            critical_count=critical_total,
            warning_count=warning_total,
            items=[
                dict(
                    id=n.id,
                    severity=n.severity,
                    category=n.category,
                    source=_source_for_notification(n),
                    title=n.title,
                    message=n.message,
                    link=n.link,
                    created_at=ist_iso(n.created_at),
                    read=n.id in read_ids,
                )
                for n in rows
            ],
        )


@router.get("/unread-count")
def unread_count(user: User = Depends(get_current_user)):
    with session_scope() as db:
        sync_from_events(db)
        db.flush()
        return dict(unread_count=_visible(db, user).filter(_unread_filter(user)).count())


@router.post("/{nid}/read")
def mark_read(nid: int, user: User = Depends(get_current_user)):
    with session_scope() as db:
        if db.query(Notification).filter(Notification.id == nid).first() is None or \
           _visible(db, user).filter(Notification.id == nid).first() is None:
            raise HTTPException(404, "Notification not found")
        if not db.query(NotificationRead).filter_by(notification_id=nid, user_id=user.id).first():
            db.add(NotificationRead(notification_id=nid, user_id=user.id))
    return dict(ok=True)


@router.post("/{nid}/unread")
def mark_unread(nid: int, user: User = Depends(get_current_user)):
    with session_scope() as db:
        if db.query(Notification).filter(Notification.id == nid).first() is None or \
           _visible(db, user).filter(Notification.id == nid).first() is None:
            raise HTTPException(404, "Notification not found")
        existing = db.query(NotificationRead).filter_by(notification_id=nid, user_id=user.id).first()
        if existing:
            db.delete(existing)
    return dict(ok=True)


@router.post("/read-all")
def mark_all_read(user: User = Depends(get_current_user)):
    with session_scope() as db:
        ids = [n.id for n in _visible(db, user).filter(_unread_filter(user)).all()]
        for i in ids:
            db.add(NotificationRead(notification_id=i, user_id=user.id))
        return dict(marked=len(ids))


@router.get("/preferences")
def get_pref(user: User = Depends(get_current_user)):
    """Backward-compatible endpoint; all important categories are now always unified."""
    with session_scope() as db:
        p = db.get(NotificationPreference, user.id)
        d = (p.data if p else {}) or {}
        muted = [c for c in d.get("muted_categories", []) if c in CATEGORIES]
        return dict(
            muted_categories=muted,
            min_severity=d.get("min_severity", "INFO"),
            categories=list(CATEGORIES),
            severities=list(SEV_RANK),
        )


@router.put("/preferences")
def put_pref(body: PrefBody, user: User = Depends(get_current_user)):
    if body.min_severity not in SEV_RANK or any(c not in CATEGORIES for c in body.muted_categories):
        raise HTTPException(422, "Invalid preference values")
    with session_scope() as db:
        p = db.get(NotificationPreference, user.id)
        data = dict(muted_categories=sorted(set(body.muted_categories)), min_severity=body.min_severity)
        if p:
            p.data = data
        else:
            db.add(NotificationPreference(user_id=user.id, data=data))
    return data
