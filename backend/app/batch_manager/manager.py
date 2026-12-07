"""Persistence for batches. DbSink writes every engine event to the database; MemorySink is used by tests."""
from __future__ import annotations
import threading
from datetime import datetime
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..core.config import get_settings
from ..database.models import Anomaly, Batch, BatchEvent, ZoneVisit
from ..database.session import session_scope


def _next_number(existing: list[str | None]) -> int:
    nums = []
    for v in existing:
        try:
            nums.append(int(v.rsplit("-", 1)[1]))
        except (AttributeError, ValueError, IndexError):
            pass
    return (max(nums) + 1) if nums else 1


class DbSink:
    """ID rules
    * BASKET ID  RCPL-YYYYMMDD-NNNN : one per physical basket, allocated ONCE when the basket enters the first tank.
    * BATCH ID   BATCH-YYYYMMDD-NNN : shared by the baskets that go through the tanks together (2 per batch).
    Both numbers are allocated inside ONE lock + ONE transaction, together with the row insert, so a number is never
    reserved and then lost (no gaps) and two analysis threads can never take the same number.
    (The column `batches.batch_id` historically stores the BASKET id; `batches.group_id` holds the BATCH id.)"""
    _id_lock = threading.Lock()   # shared by every analysis thread

    def __init__(self, camera_id: str, source_kind: str, source_ref: str,
                 session_id: str | None = None, video_job_id: str | None = None):
        self.camera_id, self.source_kind, self.source_ref = camera_id, source_kind, source_ref
        self.session_id, self.video_job_id = session_id, video_job_id

    def create_basket(self, entry_at, first_detected_at, track_id, conf, join_group, basket_no):
        cfg = get_settings()
        with self._id_lock:
            for _ in range(5):          # retry only if something outside this process grabbed the number
                try:
                    with session_scope() as s:
                        bp = f"{cfg.batch_prefix}-{entry_at:%Y%m%d}-"
                        bid = f"{bp}{_next_number(list(s.scalars(select(Batch.batch_id).where(Batch.batch_id.like(bp + '%'))))):04d}"
                        gid = join_group
                        if gid is None:
                            gp = f"{cfg.group_prefix}-{entry_at:%Y%m%d}-"
                            gid = f"{gp}{_next_number(list(s.scalars(select(Batch.group_id).where(Batch.group_id.like(gp + '%')).distinct()))):03d}"
                        b = Batch(batch_id=bid, group_id=gid, basket_no=basket_no, camera_id=self.camera_id,
                                  source_kind=self.source_kind, source_ref=self.source_ref,
                                  session_id=self.session_id, video_job_id=self.video_job_id,
                                  first_detected_at=first_detected_at, tracking_id=track_id, confidence=conf, status="ACTIVE")
                        s.add(b)
                        s.flush()
                        return b.id, bid, gid
                except IntegrityError:
                    continue
        raise RuntimeError("could not allocate a unique basket id")

    def update_batch(self, pk, **fields):
        with session_scope() as s:
            b = s.get(Batch, pk)
            for k, v in fields.items():
                setattr(b, k, v)

    def open_visit(self, pk, zone_id, visit_no, entry_at):
        with session_scope() as s:
            if not s.scalar(select(ZoneVisit).where(ZoneVisit.batch_pk == pk, ZoneVisit.zone_id == zone_id,
                                                    ZoneVisit.visit_no == visit_no)):
                s.add(ZoneVisit(batch_pk=pk, zone_id=zone_id, visit_no=visit_no, entry_at=entry_at))

    def close_visit(self, pk, zone_id, visit_no, exit_at, duration_s):
        with session_scope() as s:
            v = s.scalar(select(ZoneVisit).where(ZoneVisit.batch_pk == pk, ZoneVisit.zone_id == zone_id,
                                                 ZoneVisit.visit_no == visit_no))
            v.exit_at, v.duration_s = exit_at, duration_s

    def event(self, pk, key, etype, zone_id, at, detail) -> bool:
        try:
            with session_scope() as s:
                s.add(BatchEvent(batch_pk=pk, event_key=key, event_type=etype, zone_id=zone_id,
                                 occurred_at=at, detail=detail))
            return True
        except IntegrityError:
            return False                 # duplicate event suppressed by the unique constraint

    def anomaly(self, at, kind, detail):
        with session_scope() as s:
            s.add(Anomaly(occurred_at=at, camera_id=self.camera_id, kind=kind, detail=detail, source_ref=self.source_ref))


class MemorySink:
    """In-memory sink for tests and offline experiments (same ID rules as DbSink)."""

    def __init__(self):
        self.batches, self.visits, self.events, self.anomalies = {}, {}, [], []
        self._n = 0
        self._groups: dict[str, int] = {}

    def create_basket(self, entry_at, first_detected_at, track_id, conf, join_group, basket_no):
        self._n += 1
        bid = f"RCPL-{entry_at:%Y%m%d}-{self._n:04d}"
        gid = join_group
        if gid is None:
            day = f"{entry_at:%Y%m%d}"
            self._groups[day] = self._groups.get(day, 0) + 1
            gid = f"BATCH-{day}-{self._groups[day]:03d}"
        self.batches[self._n] = dict(basket_id=bid, batch_id=gid, basket_no=basket_no, first_detected_at=first_detected_at,
                                     tracking_id=track_id, status="ACTIVE")
        return self._n, bid, gid

    def update_batch(self, pk, **f):
        self.batches[pk].update(f)

    def open_visit(self, pk, zone_id, visit_no, entry_at):
        self.visits[(pk, zone_id, visit_no)] = dict(entry=entry_at, exit=None, duration=None)

    def close_visit(self, pk, zone_id, visit_no, exit_at, duration_s):
        self.visits[(pk, zone_id, visit_no)].update(exit=exit_at, duration=duration_s)

    def event(self, pk, key, etype, zone_id, at, detail):
        if any(e["pk"] == pk and e["key"] == key for e in self.events):
            return False
        self.events.append(dict(pk=pk, key=key, type=etype, zone=zone_id, at=at, detail=detail))
        return True

    def anomaly(self, at, kind, detail):
        self.anomalies.append(dict(at=at, kind=kind, detail=detail))

    def types(self, pk=None):
        return [e["type"] for e in self.events if pk is None or e["pk"] == pk]
