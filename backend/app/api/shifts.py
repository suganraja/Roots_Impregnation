"""Shift Management: configurable shifts (no invented timings), handover notes, shift-wise production mapping
(counts come from REAL batch rows; a basket belongs to the shift in which its process started)."""
from __future__ import annotations
import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import selectinload

from .auth import get_current_user, require_roles
from ..core.audit import write_audit
from ..database.models import Batch, User
from ..database.models_ext import Shift, ShiftHandover
from ..database.session import session_scope
from ..batch_manager.queries import _effective_status

router = APIRouter(prefix="/api/shifts", tags=["shifts"], dependencies=[Depends(get_current_user)])
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# ---------- request models ----------
class ShiftBody(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    start_time: str
    end_time: str
    is_active: bool = True

    @field_validator("start_time", "end_time")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        if not _HHMM.match(v):
            raise ValueError("Time must be HH:MM (24 hour)")
        return v


class HandoverBody(BaseModel):
    shift_id: int
    handover_date: date
    notes: str = Field(min_length=1, max_length=2000)


# ---------- helpers ----------
def _mins(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def _covered(shift: Shift) -> set[int]:
    """Set of minute-of-day covered by the shift (handles crossing midnight)."""
    a, b = _mins(shift.start_time), _mins(shift.end_time)
    return set(range(a, b)) if a < b else set(range(a, 1440)) | set(range(0, b))


def shift_of(dt: datetime, shifts: list[Shift]) -> Shift | None:
    m = dt.hour * 60 + dt.minute
    for s in shifts:
        if m in _covered(s):
            return s
    return None


def _d(s: Shift) -> dict:
    return dict(id=s.id, name=s.name, start_time=s.start_time, end_time=s.end_time, is_active=s.is_active,
                crosses_midnight=_mins(s.end_time) <= _mins(s.start_time),
                created_by=s.created_by, updated_at=s.updated_at.isoformat() if s.updated_at else None)


def _check_overlap(db, body: ShiftBody, exclude_id: int | None):
    if not body.is_active:
        return
    probe = Shift(name=body.name, start_time=body.start_time, end_time=body.end_time)
    if _mins(body.start_time) == _mins(body.end_time):
        raise HTTPException(422, "Start and end time cannot be the same")
    mine = _covered(probe)
    for other in db.query(Shift).filter(Shift.is_active.is_(True)).all():
        if other.id != exclude_id and mine & _covered(other):
            raise HTTPException(409, f"Shift time overlaps with active shift '{other.name}'")


# ---------- endpoints ----------
@router.get("")
def list_shifts():
    with session_scope() as db:
        return [_d(s) for s in db.query(Shift).order_by(Shift.start_time, Shift.id).all()]


@router.post("", status_code=201)
def create_shift(body: ShiftBody, actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN"))):
    with session_scope() as db:
        if db.query(Shift).filter(func.lower(Shift.name) == body.name.strip().lower()).first():
            raise HTTPException(409, "A shift with this name already exists")
        _check_overlap(db, body, None)
        s = Shift(name=body.name.strip(), start_time=body.start_time, end_time=body.end_time,
                  is_active=body.is_active, created_by=actor.username)
        db.add(s)
        db.flush()
        write_audit(db, actor, "SHIFT_CREATED", "SHIFT", s.id, body.model_dump())
        return _d(s)


@router.put("/{shift_id}")
def update_shift(shift_id: int, body: ShiftBody, actor: User = Depends(require_roles("ADMIN", "SUPER_ADMIN"))):
    with session_scope() as db:
        s = db.get(Shift, shift_id)
        if s is None:
            raise HTTPException(404, "Shift not found")
        dup = db.query(Shift).filter(func.lower(Shift.name) == body.name.strip().lower(), Shift.id != shift_id).first()
        if dup:
            raise HTTPException(409, "A shift with this name already exists")
        _check_overlap(db, body, shift_id)
        before = _d(s)
        s.name, s.start_time, s.end_time, s.is_active = body.name.strip(), body.start_time, body.end_time, body.is_active
        write_audit(db, actor, "SHIFT_UPDATED", "SHIFT", s.id, {"before": before, "after": body.model_dump()})
        return _d(s)


@router.get("/summary")
def shift_summary(day: date = Query(...)):
    """Production per active shift for one date (real baskets whose process started inside the shift window)."""
    with session_scope() as db:
        shifts = db.query(Shift).filter(Shift.is_active.is_(True)).order_by(Shift.start_time).all()
        out = []
        for s in shifts:
            start = datetime.combine(day, datetime.min.time()) + timedelta(minutes=_mins(s.start_time))
            end = datetime.combine(day, datetime.min.time()) + timedelta(minutes=_mins(s.end_time))
            if end <= start:
                end += timedelta(days=1)
            when = func.coalesce(Batch.process_start_at, Batch.first_detected_at)
            rows = db.query(Batch).options(selectinload(Batch.visits)).filter(when >= start, when < end).all()
            durs = [b.total_duration_s for b in rows if _effective_status(b) == "COMPLETED" and b.total_duration_s is not None]
            out.append(dict(shift=_d(s), window_start=start.isoformat(sep=" "), window_end=end.isoformat(sep=" "),
                            baskets=len(rows), batches=len({b.group_id for b in rows if b.group_id}),
                            completed=sum(1 for b in rows if _effective_status(b) == "COMPLETED"),
                            incomplete=sum(1 for b in rows if _effective_status(b) == "INCOMPLETE"),
                            active=sum(1 for b in rows if _effective_status(b) == "ACTIVE"),
                            reached_final_tank=sum(1 for b in rows if any(v.zone_id in {"Z4", "Z5", "Z6", "Z7"} for v in b.visits)),
                            avg_duration_s=(sum(durs) / len(durs)) if durs else None))
        return dict(date=day.isoformat(), shifts=out)


@router.get("/handovers")
def list_handovers(shift_id: int | None = None, date_from: date | None = None, date_to: date | None = None,
                   limit: int = Query(100, ge=1, le=500)):
    with session_scope() as db:
        q = db.query(ShiftHandover)
        if shift_id:
            q = q.filter(ShiftHandover.shift_id == shift_id)
        if date_from:
            q = q.filter(ShiftHandover.handover_date >= date_from)
        if date_to:
            q = q.filter(ShiftHandover.handover_date <= date_to)
        rows = q.order_by(ShiftHandover.created_at.desc()).limit(limit).all()
        return [dict(id=h.id, shift_id=h.shift_id, shift_name=h.shift_name, handover_date=h.handover_date.isoformat(),
                     author=h.author_username, notes=h.notes, created_at=h.created_at.isoformat()) for h in rows]


@router.post("/handovers", status_code=201)
def create_handover(body: HandoverBody, actor: User = Depends(get_current_user)):
    with session_scope() as db:
        s = db.get(Shift, body.shift_id)
        if s is None:
            raise HTTPException(404, "Shift not found")
        h = ShiftHandover(shift_id=s.id, shift_name=s.name, handover_date=body.handover_date,
                          author_user_id=actor.id, author_username=actor.username, notes=body.notes.strip())
        db.add(h)
        db.flush()
        write_audit(db, actor, "SHIFT_HANDOVER_ADDED", "SHIFT", s.id, {"date": body.handover_date.isoformat()})
        return dict(id=h.id)
