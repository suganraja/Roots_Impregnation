"""Notification Center. Notifications are generated from real stored review, process, camera, and system events.
Anomaly detection records are excluded from Notification Center while remaining persisted in anomaly storage."""
from __future__ import annotations
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from .auth import get_current_user
from ..core.runtime_settings import get_setting
from ..core.time_utils import ist_iso
from ..database.models import User
from ..database.models_ext import Notification, NotificationPreference, NotificationRead
from ..database.session import session_scope

router = APIRouter(prefix="/api/notifications", tags=["notifications"], dependencies=[Depends(get_current_user)])
SEV_RANK = {"INFO": 0, "WARNING": 1, "CRITICAL": 2}
CATEGORIES = ("REVIEW", "SYSTEM")


class PrefBody(BaseModel):
    muted_categories: list[str] = []
    min_severity: str = "INFO"


def _is_anomaly_notification(category: str | None, dedupe_key: str | None) -> bool:
    cat = str(category or "").strip().upper()
    dk = str(dedupe_key or "").strip().lower()
    return cat == "ANOMALY" or dk.startswith("anomaly:")


def notify(db, severity: str, category: str, title: str, message: str = "", link: str = "",
           audience: str = "ALL", dedupe_key: str | None = None):
    """Create a notification (skips if dedupe_key already exists or if anomaly-originated)."""
    if not get_setting("notification.enabled"):
        return None
    if _is_anomaly_notification(category, dedupe_key):
        return None
    if dedupe_key and db.query(Notification.id).filter(Notification.dedupe_key == dedupe_key).first():
        return None
    n = Notification(severity=severity, category=category, title=title[:160], message=message, link=link,
                     audience=audience, dedupe_key=dedupe_key)
    db.add(n)
    return n


def sync_from_events(db):
    """Anomaly records are intentionally excluded from Notification Center generation."""
    return None


def _visible(db, user: User):
    q = db.query(Notification).filter(
        func.upper(Notification.category) != "ANOMALY",
        (Notification.dedupe_key.is_(None)) | (~func.lower(Notification.dedupe_key).like("anomaly:%")),
    )
    if user.role != "SUPER_ADMIN":
        q = q.filter(Notification.audience == "ALL")
    pref = db.get(NotificationPreference, user.id)
    data = (pref.data if pref else {}) or {}
    muted = [c for c in data.get("muted_categories", []) if c in CATEGORIES]
    if muted:
        q = q.filter(~Notification.category.in_(muted))
    floor = SEV_RANK.get(data.get("min_severity", "INFO"), 0)
    if floor:
        q = q.filter(Notification.severity.in_([s for s, r in SEV_RANK.items() if r >= floor]))
    return q


def _unread_filter(user: User):
    return ~Notification.id.in_(
        select(NotificationRead.notification_id).where(NotificationRead.user_id == user.id))


@router.get("")
def list_notifications(status: str = Query("all", pattern="^(all|unread|read)$"), severity: str | None = None,
                       category: str | None = None, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                       user: User = Depends(get_current_user)):
    with session_scope() as db:
        sync_from_events(db)
        db.flush()
        base = _visible(db, user)
        unread_total = base.filter(_unread_filter(user)).count()
        q = base
        if status == "unread":
            q = q.filter(_unread_filter(user))
        elif status == "read":
            q = q.filter(~_unread_filter(user))
        if severity:
            q = q.filter(Notification.severity == severity)
        if category:
            q = q.filter(Notification.category == category)
        total = q.count()
        rows = q.order_by(Notification.id.desc()).offset(offset).limit(limit).all()
        read_ids = {r[0] for r in db.query(NotificationRead.notification_id)
                    .filter(NotificationRead.user_id == user.id, NotificationRead.notification_id.in_([n.id for n in rows] or [0]))}
        return dict(total=total, unread_count=unread_total, items=[
            dict(id=n.id, severity=n.severity, category=n.category, title=n.title, message=n.message, link=n.link,
                 created_at=ist_iso(n.created_at), read=n.id in read_ids) for n in rows])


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


@router.post("/read-all")
def mark_all_read(user: User = Depends(get_current_user)):
    with session_scope() as db:
        ids = [n.id for n in _visible(db, user).filter(_unread_filter(user)).all()]
        for i in ids:
            db.add(NotificationRead(notification_id=i, user_id=user.id))
        return dict(marked=len(ids))


@router.get("/preferences")
def get_pref(user: User = Depends(get_current_user)):
    with session_scope() as db:
        p = db.get(NotificationPreference, user.id)
        d = (p.data if p else {}) or {}
        muted = [c for c in d.get("muted_categories", []) if c in CATEGORIES]
        return dict(muted_categories=muted, min_severity=d.get("min_severity", "INFO"),
                    categories=list(CATEGORIES), severities=list(SEV_RANK))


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
