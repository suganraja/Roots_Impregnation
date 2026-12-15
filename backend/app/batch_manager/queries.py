"""Read-side helpers: composes the flat per-zone columns from the relational ZoneVisit rows."""
from __future__ import annotations
from datetime import datetime, date, timedelta
from sqlalchemy import select, func, or_
from sqlalchemy.orm import Session, selectinload

from ..database.models import Batch
from ..reports.rows import tracking_text
from ..zones.store import ZONE_TEMPLATES

LEGACY_PROCESS_ZONE_IDS = ("Z1", "Z2", "Z3", "Z4")
LEGACY_ZONE_NAME_OVERRIDES = {}


def _iso(d):
    return d.isoformat(sep=" ", timespec="seconds") if d else None


def _effective_status(b: Batch) -> str:
    """Map legacy review records without modifying historical database rows."""
    if b.status != "NEEDS_REVIEW":
        return b.status
    if b.process_end_at is None:
        return "ACTIVE"

    first_visits = {}
    for visit in sorted(b.visits, key=lambda v: (v.visit_no or 0, v.id or 0)):
        first_visits.setdefault(visit.zone_id, visit)

    complete = all(
        first_visits.get(zone_id) is not None
        and first_visits[zone_id].exit_at is not None
        for zone_id in LEGACY_PROCESS_ZONE_IDS
    )
    return "COMPLETED" if complete else "INCOMPLETE"


def serialize(b: Batch, zone_names: dict | None = None, now: datetime | None = None, detail: bool = False) -> dict:
    if zone_names is None:
        zone_names = {t["zone_id"]: t["name"] for t in ZONE_TEMPLATES}
        zone_names.update(LEGACY_ZONE_NAME_OVERRIDES)
    zones = {}
    for v in b.visits:
        z = zones.setdefault(v.zone_id, dict(entry_at=None, exit_at=None, duration_s=None, visits=0))
        z["visits"] += 1
        if z["entry_at"] is None:         # first visit is the process visit; later ones are flagged re-entries
            z["entry_at"], z["exit_at"], z["duration_s"] = _iso(v.entry_at), _iso(v.exit_at), v.duration_s
            z["_entry"] = v.entry_at
            if v.exit_at is None and b.process_end_at is None and now:
                z["running_s"] = max(0.0, (now - v.entry_at).total_seconds())
    for z in zones.values():
        z.pop("_entry", None)
    total = b.total_duration_s
    if total is None and b.process_start_at and now and b.process_end_at is None:
        total = max(0.0, (now - b.process_start_at).total_seconds())
    finished = b.process_end_at is not None
    final_zone_id = LEGACY_PROCESS_ZONE_IDS[-1]
    last_visit = max(b.visits, key=lambda v: (v.entry_at, v.visit_no or 0), default=None)
    last_processed_zone = last_visit.zone_id if last_visit else None
    reached_final_tank = any(v.zone_id == final_zone_id for v in b.visits)
    effective_status = _effective_status(b)
    visits = []
    for v in b.visits:
        running = v.exit_at is None
        actual = v.duration_s if not running else (
            max(0.0, (now - v.entry_at).total_seconds()) if (now and not finished) else None)
        visits.append(dict(zone_id=v.zone_id, zone_name=zone_names.get(v.zone_id, v.zone_id), visit_no=v.visit_no,
                           entry_at=_iso(v.entry_at), exit_at=_iso(v.exit_at), actual_s=actual, running=running))
    # NAMING: `basket_id` = RCPL-... (one physical basket) | `batch_id` = BATCH-... (baskets processed together)
    d = dict(id=b.id, basket_id=b.batch_id, batch_id=b.group_id, basket_no=b.basket_no or 1,
             camera_id=b.camera_id, source_kind=b.source_kind, source_ref=b.source_ref,
             first_detected_at=_iso(b.first_detected_at), process_start_at=_iso(b.process_start_at),
             process_end_at=_iso(b.process_end_at), start_at=_iso(b.process_start_at), end_at=_iso(b.process_end_at),
             total_duration_s=total, total_s=total, finished=finished,
             current_zone=b.current_zone, current_zone_name=zone_names.get(b.current_zone) if b.current_zone else None,
             last_processed_zone=last_processed_zone,
             last_processed_zone_name=zone_names.get(last_processed_zone) if last_processed_zone else None,
             reached_final_tank=reached_final_tank,
             status=effective_status, confidence=b.confidence, tracking_id=b.tracking_id,
             tracking=tracking_text(b.tracking_id, b.tracking_id is None, finished), visits=visits,
             created_at=_iso(b.created_at), zones=zones)
    if detail:
        d["events"] = [dict(id=e.id, type=e.event_type, zone_id=e.zone_id, at=_iso(e.occurred_at), detail=e.detail)
                       for e in sorted(b.events, key=lambda e: (e.occurred_at, e.id))]
    return d


def filtered(s: Session, date_from: date | None = None, date_to: date | None = None, status: str | None = None,
             zone: str | None = None, q: str | None = None):
    stmt = select(Batch).options(selectinload(Batch.visits), selectinload(Batch.events))
    # filter on process time when known, else on first detection (so every batch is reachable by date)
    when = func.coalesce(Batch.process_start_at, Batch.first_detected_at)
    if date_from:
        stmt = stmt.where(when >= datetime.combine(date_from, datetime.min.time()))
    if date_to:
        stmt = stmt.where(when < datetime.combine(date_to + timedelta(days=1), datetime.min.time()))
    if status:
        if status == "ACTIVE_ANY":
            stmt = stmt.where(Batch.process_end_at.is_(None))
        else:
            stmt = stmt.where(Batch.status == status)
    if zone:
        stmt = stmt.where(Batch.current_zone == zone)
    if q:
        stmt = stmt.where(or_(Batch.batch_id.ilike(f"%{q}%"), Batch.group_id.ilike(f"%{q}%")))
    return list(s.scalars(stmt.order_by(Batch.id.desc())).unique())


def stats(s: Session, now: datetime | None = None) -> dict:
    total = s.scalar(select(func.count()).select_from(Batch)) or 0
    active = s.scalar(
        select(func.count()).select_from(Batch).where(
            Batch.process_end_at.is_(None),
            Batch.status != "NEEDS_REVIEW",
        )
    ) or 0
    completed = s.scalar(
        select(func.count()).select_from(Batch).where(
            Batch.status == "COMPLETED",
            Batch.process_end_at.is_not(None),
        )
    ) or 0
    incomplete = s.scalar(
        select(func.count()).select_from(Batch).where(
            Batch.status == "INCOMPLETE",
        )
    ) or 0
    avg_duration = s.scalar(
        select(func.avg(Batch.total_duration_s)).where(
            Batch.status == "COMPLETED",
            Batch.total_duration_s.is_not(None),
        )
    )
    active_rows = s.execute(
        select(Batch.current_zone).where(
            Batch.process_end_at.is_(None),
            Batch.status != "NEEDS_REVIEW",
            Batch.current_zone.is_not(None),
        )
    ).all()
    by_zone = {t["zone_id"]: 0 for t in ZONE_TEMPLATES}
    for (zone_id,) in active_rows:
        if zone_id in by_zone:
            by_zone[zone_id] += 1
    batch_count = s.scalar(
        select(func.count(func.distinct(Batch.group_id))).where(
            Batch.group_id.is_not(None),
        )
    ) or 0
    return dict(
        total=total,
        batches=batch_count,
        active=active,
        completed=completed,
        incomplete=incomplete,
        avg_duration_s=avg_duration,
        by_zone=by_zone,
    )
