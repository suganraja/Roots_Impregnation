"""Zone / batch state machine.

Pure logic: no OpenCV, no YOLO, no DB. It consumes per-frame basket detections (already tracked) with a
real timestamp and emits events through a `Sink`. All durations are computed from event timestamps.

Key rules
- A batch is created only when a *loaded_basket* track is confirmed fully inside the first zone.
- Entry: >= enter_fraction of the box inside the polygon for enter_confirm_s of continuous sightings.
- Exit : <= exit_fraction of the box inside the polygon for exit_confirm_s of continuous sightings.
  A basket that merely disappears is never treated as having left; it stays "hidden" inside its zone.
- Tracker IDs are not identities. ONE PHYSICAL BASKET = ONE BASKET ID (RCPL-YYYYMMDD-NNNN), in every tank.
  Baskets that go through the process together are grouped under one BATCH ID (BATCH-YYYYMMDD-NNN, 2 baskets).
  Rules for keeping the basket ID:
  * A basket hidden INSIDE a tank (lid closed / submerged) may stay hidden for as long as the process takes
    (`tank_hidden_max_s`, hours) - the old 120 s limit made the returning basket look "new" and created a duplicate ID.
  * Several baskets hidden in the same tank: the LAST one in is the FIRST one out (stack order, `stack_order`).
  * The first tank holds at most `tank_capacity` baskets; one more fully-inside track than that can only be a
    basket re-emerging, never a new one.
  * A new track is re-attached to a hidden batch only if exactly one candidate passes the gates with a clear
    margin, measured from where the NEW track was FIRST SEEN (not from where it is now); else flagged for review.
  * A batch that vanished INSIDE a tank can only be claimed (after `inplace_after_s`) by a track that first appeared
    inside that same tank. A basket that arrives from outside is a different basket and gets its own batch.
  * A track that reappears under an old tracker id after a long gap is treated as a brand-new sighting.
  * If a re-associated track enters a tank its batch had already FINISHED, it was a wrong merge: the track is
    released and handled as a different basket.
  * A basket carried unseen from tank N to tank N+1 is matched by process order, only when unambiguous.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Protocol
import numpy as np

from ..tracking.association import association_score, distance, iou

ACTIVE, COMPLETED, INCOMPLETE = "ACTIVE", "COMPLETED", "INCOMPLETE"
LOADED, EMPTY = "loaded_basket", "unloaded_basket"


@dataclass
class Rules:
    enter_fraction: float = 0.80
    exit_fraction: float = 0.03
    enter_confirm_s: float = 2.0
    exit_confirm_s: float = 2.0
    flicker_tol_s: float = 1.0        # gaps up to this keep a pending confirmation alive
    lost_s: float = 1.5               # track unseen this long => batch becomes "hidden" (unbound)
    max_hidden_s: float = 900.0
    reassoc_max_gap_s: float = 120.0
    reassoc_max_dist_px: float = 350.0
    reassoc_margin: float = 0.12
    reassoc_min_score: float = 0.55
    inplace_after_s: float = 8.0      # hidden longer than this inside a tank => strict "same tank" identity check
    inplace_min_fraction: float = 0.5  # a returning basket must FIRST appear at least this much inside that tank
    min_track_frames: int = 3
    camera_gap_review_s: float = 30.0
    tank_hidden_max_s: float = 6 * 3600.0   # a basket hidden INSIDE a tank may stay hidden this long and still be itself
    inplace_min_score: float = 0.35         # looser appearance/geometry score for baskets re-emerging in their own tank
    tank_capacity: int = 2                  # baskets that can sit in the first tank at once
    stack_order: str = "LIFO"               # several baskets hidden in one tank: LIFO = last in, first out (FIFO optional)
    baskets_per_batch: int = 2              # baskets that travel together under one Batch ID


@dataclass
class Det:
    track_id: int | None
    cls: str
    conf: float
    bbox: tuple
    sig: np.ndarray | None = None


class Sink(Protocol):
    def create_basket(self, entry_at: datetime, first_detected_at: datetime, track_id: int, conf: float,
                      join_group: str | None, basket_no: int) -> tuple[int, str, str]:
        """Allocates BASKET id + (new or joined) BATCH id atomically. Returns (pk, basket_id, batch_group_id)."""
    def update_batch(self, pk: int, **fields) -> None: ...
    def open_visit(self, pk: int, zone_id: str, visit_no: int, entry_at: datetime) -> None: ...
    def close_visit(self, pk: int, zone_id: str, visit_no: int, exit_at: datetime, duration_s: float) -> None: ...
    def event(self, pk: int, key: str, etype: str, zone_id: str | None, at: datetime, detail: str) -> bool: ...
    def anomaly(self, at: datetime, kind: str, detail: str) -> None: ...


@dataclass
class TrackInfo:
    track_id: int
    first_ts: datetime
    last_ts: datetime
    frames: int = 0
    batch: "BatchRT | None" = None
    pend_zone: str | None = None
    pend_since: datetime | None = None
    pend_last: datetime | None = None
    orphan_reported: bool = False
    ambiguous_reported: bool = False
    last_bbox: tuple | None = None
    sig: np.ndarray | None = None
    first_bbox: tuple | None = None       # where this track was FIRST seen (re-set when an old id re-appears)


@dataclass
class BatchRT:
    pk: int
    basket_id: str                         # RCPL-YYYYMMDD-NNNN : one physical basket, same in EVERY tank
    group_id: str                          # BATCH-YYYYMMDD-NNN : the baskets that go through the process together
    basket_no: int
    track_id: int | None
    created_ts: datetime
    cur_zone: str | None = None
    cur_visit_no: int = 0
    visit_entry: dict = field(default_factory=dict)      # zone -> entry datetime of the open visit
    visits: dict = field(default_factory=dict)           # zone -> [(visit_no, entry, exit|None)]
    process_start: datetime | None = None
    process_end: datetime | None = None
    last_seen: datetime | None = None
    last_bbox: tuple | None = None
    last_conf: float = 0.0
    sig: np.ndarray | None = None
    pend_enter: tuple | None = None                      # (zone, since, last_seen)
    pend_exit: tuple | None = None                       # (since, last_seen)
    status: str = ACTIVE
    warnings: list = field(default_factory=list)
    hidden_flagged: bool = False
    finished: bool = False
    reassociated: bool = False            # a track was attached by re-association (not the original track)
    prebind: tuple | None = None          # (last_seen, last_bbox, sig) before the latest re-association (for undo)

    def add_warning(self, reason: str):
        if reason not in self.warnings:
            self.warnings.append(reason)


class ProcessEngine:
    def __init__(self, zone_set, sink: Sink, rules: Rules | None = None,
                 on_change: Callable[[], None] | None = None):
        self.zones = zone_set
        self.sink = sink
        self.rules = rules or Rules()
        self.on_change = on_change or (lambda: None)
        self.tracks: dict[int, TrackInfo] = {}
        self.batches: dict[int, BatchRT] = {}
        self.last_ts: datetime | None = None
        self.frame_size = (1920, 1080)
        self.group_members: list[BatchRT] = []     # baskets of the newest Batch ID

    # ------------------------------------------------------------------ main entry
    def process_frame(self, ts: datetime, frame_size: tuple, dets: list[Det]) -> bool:
        """Returns False if the frame was ignored (repeated / out-of-order timestamp)."""
        if self.last_ts is not None and ts <= self.last_ts:
            return False                              # repeated frame => no duplicate events
        self.last_ts = ts
        self.frame_size = frame_size
        seen_batches = set()
        for d in dets:
            if d.track_id is None or d.cls not in (LOADED, EMPTY):
                continue
            ti = self.tracks.get(d.track_id)
            if ti is None:
                ti = self.tracks[d.track_id] = TrackInfo(d.track_id, ts, ts, first_bbox=d.bbox)
            elif ti.batch is None and (ts - ti.last_ts).total_seconds() > self.rules.lost_s:
                # tracker re-used an old id after a gap: this is a NEW sighting, so forget the old birth point
                ti.first_ts, ti.first_bbox, ti.frames = ts, d.bbox, 0
                ti.pend_zone = ti.pend_since = ti.pend_last = None
                ti.ambiguous_reported = False
            ti.last_ts, ti.frames, ti.last_bbox = ts, ti.frames + 1, d.bbox
            if d.sig is not None:
                ti.sig = d.sig
            if ti.batch is not None:                  # bound track follows its batch even if the class flickers
                bt = ti.batch                     # _update_batch may finish the batch and unbind the track
                if d.cls == LOADED:
                    self._update_batch(bt, d, ts)
                else:
                    # An unloaded sighting preserves the physical basket's identity and visit.
                    # It is not evidence of a zone entry or exit.
                    bt.last_seen = ts
                    bt.last_bbox = d.bbox
                    bt.last_conf = d.conf
                seen_batches.add(bt.pk)
            elif d.cls == LOADED:
                self._handle_unbound(ti, d, ts)
        self._tick(ts, seen_batches)
        self.on_change()
        return True

    # ------------------------------------------------------------------ unbound track handling
    def _handle_unbound(self, ti: TrackInfo, d: Det, ts):
        r = self.rules
        # entry clock starts at the first frame fully inside a zone (before any gating), so stamps are exact
        zid, frac = self.zones.best_zone(d.bbox, *self.frame_size)
        if zid is not None and frac >= r.enter_fraction:
            if ti.pend_zone == zid and ti.pend_last and (ts - ti.pend_last).total_seconds() <= r.flicker_tol_s:
                ti.pend_last = ts
            else:
                ti.pend_zone, ti.pend_since, ti.pend_last = zid, ts, ts
        else:
            ti.pend_zone = ti.pend_since = ti.pend_last = None
        if ti.frames < r.min_track_frames:
            return
        fb = ti.first_bbox or d.bbox
        # 1) can it be a returning hidden basket? (same physical basket => SAME basket ID)
        cands = []
        for b in self.batches.values():
            if b.finished or b.track_id is not None or b.last_bbox is None:
                continue
            if not self._could_be_same_basket(b, ti):         # identity gates (see docstring)
                continue
            sc = self._reassoc_score(b, ti, fb)
            if sc is not None:
                cands.append((sc, b))
        cands.sort(key=lambda x: -x[0])
        if cands:
            viable = [(sc, b) for sc, b in cands if sc >= self._min_score(b)]
            stacked = self._stack_pick(viable, fb)            # several baskets hidden in ONE tank: last in = first out
            if stacked is not None:
                self._bind(ti, stacked, d, ts, f"re-emerged from {self.zones.by_id[stacked.cur_zone].name} "
                                               f"({self.rules.stack_order.upper()} stack order)")
                return
            best_sc, best = cands[0]
            margin_ok = len(cands) == 1 or best_sc - cands[1][0] >= r.reassoc_margin
            if best_sc >= self._min_score(best) and margin_ok:
                self._bind(ti, best, d, ts, "re-associated after occlusion/ID change")
                return
            if not ti.ambiguous_reported:
                ti.ambiguous_reported = True
                names = ", ".join(c[1].basket_id for c in cands[:3])
                self.sink.anomaly(ts, "AMBIGUOUS_IDENTITY",
                                  f"Track {ti.track_id} could belong to [{names}]; not merged automatically")
                for _, b in cands[:3]:
                    self._record_warning(b, ts, f"Ambiguous identity with returning track {ti.track_id}")
            return
        # 2) no hidden basket matches: only a confirmed full entry into the FIRST zone can start a new basket
        first = self.zones.order[0] if self.zones.order else None
        if ti.pend_zone and (ts - ti.pend_since).total_seconds() >= r.enter_confirm_s:
            if ti.pend_zone == first:
                inside = [b for b in self.batches.values() if not b.finished and b.cur_zone == first]
                hidden_inside = [b for b in inside if b.track_id is None]
                if hidden_inside and len(inside) >= r.tank_capacity:
                    # the first tank is already full: one more basket cannot be a NEW one, it is the one already inside
                    b = self._stack_choose(hidden_inside)
                    self._bind(ti, b, d, ts, f"re-emerged: {self.zones.by_id[first].name} already holds "
                                             f"{len(inside)} basket(s) (capacity {r.tank_capacity}), so this is NOT a new basket")
                    return
                self._create_batch(ti, d, ts, ti.pend_since)
            elif not ti.orphan_reported:
                ti.orphan_reported = True
                z = self.zones.by_id[ti.pend_zone]
                carried = self._carried_candidates(ti.pend_zone, ts)
                if len(carried) > 1:
                    pick = self._carried_pick(carried)
                    carried = [pick] if pick is not None else carried
                if len(carried) == 1:                       # exactly one basket could have been carried here unseen
                    b = carried[0]
                    self._bind(ti, b, d, ts, "carried between tanks while not visible (matched by process order)")
                    self._record_warning(b, ts, f"Moved to {z.name} while not visible; times approximate")
                elif len(carried) > 1:
                    names = ", ".join(c.basket_id for c in carried[:3])
                    self.sink.anomaly(ti.pend_since, "AMBIGUOUS_IDENTITY",
                                      f"Track {ti.track_id} entered {z.name}; could be [{names}]; not merged automatically")
                    for b in carried[:3]:
                        self._record_warning(b, ts, f"Ambiguous identity: a track entered {z.name} (track {ti.track_id})")
                else:
                    self.sink.anomaly(ti.pend_since, "LOADED_BASKET_NOT_STARTED_IN_FIRST_ZONE",
                                      f"Loaded basket (track {ti.track_id}) first seen inside {z.name} without a VIP entry; "
                                      f"no batch created and no times invented")

    # ------------------------------------------------------------------ identity helpers
    def _min_score(self, b: BatchRT) -> float:
        return self.rules.inplace_min_score if b.cur_zone is not None else self.rules.reassoc_min_score

    def _reassoc_score(self, b: BatchRT, ti: TrackInfo, fb) -> float | None:
        """Score of `ti` being the hidden basket `b`, measured from where/when the track was BORN.
        A basket hidden INSIDE a tank can legitimately stay hidden for the whole tank time (hours), so only a
        basket that vanished between tanks is subject to the short `reassoc_max_gap_s`."""
        r = self.rules
        gap = max(0.0, (ti.first_ts - b.last_seen).total_seconds())
        if b.cur_zone is not None:
            return association_score(b.last_bbox, fb, gap, r.tank_hidden_max_s, r.reassoc_max_dist_px * 2.0, b.sig, ti.sig)
        return association_score(b.last_bbox, fb, gap, r.reassoc_max_gap_s, r.reassoc_max_dist_px, b.sig, ti.sig)

    def _stack_choose(self, bs: list):
        """Several baskets sit in the same tank: LIFO = the one that went in LAST comes out FIRST."""
        key = lambda b: (b.visit_entry.get(b.cur_zone) or b.created_ts, b.basket_no)
        return min(bs, key=key) if self.rules.stack_order.upper() == "FIFO" else max(bs, key=key)

    def _stack_pick(self, viable: list, fb):
        """If >= 2 viable candidates are hidden in the SAME tank and the track was born inside that tank,
        the stack order decides (no ambiguity, no review flag). Returns the batch or None."""
        if self.rules.stack_order.upper() not in ("LIFO", "FIFO"):
            return None
        by_zone: dict = {}
        for _, b in viable:
            z = self.zones.by_id.get(b.cur_zone) if b.cur_zone else None
            if z is not None and z.fraction_inside(fb, *self.frame_size) >= self.rules.inplace_min_fraction:
                by_zone.setdefault(b.cur_zone, []).append(b)
        for zid, bs in by_zone.items():
            if len(bs) >= 2:
                return self._stack_choose(bs)
        return None

    def _carried_pick(self, carried: list):
        """Tie-break for several baskets that could have been carried unseen into the next tank."""
        if self.rules.stack_order.upper() not in ("LIFO", "FIFO"):
            return None
        if all(b.cur_zone is not None for b in carried) and len({b.cur_zone for b in carried}) == 1:
            return self._stack_choose(carried)                   # all still inside the previous tank
        if all(b.cur_zone is None for b in carried):             # all already left it: the first one out arrives first
            def left(b):
                ex = [v[2] for vs in b.visits.values() for v in vs if v[2] is not None]
                return max(ex) if ex else b.created_ts
            ordered = sorted(carried, key=left)
            return ordered[0] if len(ordered) == 1 or left(ordered[0]) < left(ordered[1]) else None
        return None

    def _could_be_same_basket(self, b: BatchRT, ti: TrackInfo) -> bool:
        """Physical gates: can the new track `ti` really be the hidden batch `b`?"""
        r = self.rules
        # (a) the track is fully inside a tank that `b` already FINISHED -> some other basket is arriving there
        pz = ti.pend_zone
        if pz and b.cur_zone != pz and b.visits.get(pz) and b.visits[pz][0][2] is not None:
            return False
        # (b) `b` vanished INSIDE a tank for a while: it can only come back inside that same tank. A track that
        #     first appeared OUTSIDE the tank (and walked / was lowered in) is a different basket.
        gap = (ti.first_ts - b.last_seen).total_seconds()
        if b.cur_zone is not None and gap > r.inplace_after_s and ti.first_bbox is not None:
            z = self.zones.by_id.get(b.cur_zone)
            if z is not None and z.fraction_inside(ti.first_bbox, *self.frame_size) < r.inplace_min_fraction:
                return False
        return True

    def _carried_candidates(self, zid: str, ts: datetime) -> list:
        """Hidden batches that could have been carried (unseen) into tank `zid`: they were last in the tank before
        it, or already left it and are waiting for `zid` next."""
        order = self.zones.order
        if zid not in order or order.index(zid) == 0:
            return []                                       # the FIRST tank is only ever entered by a NEW basket
        prev = order[order.index(zid) - 1]
        out = []
        for b in self.batches.values():
            if b.finished or b.track_id is not None or b.last_seen is None:
                continue
            # hidden INSIDE the previous tank => may have been there for the whole tank time
            limit = self.rules.tank_hidden_max_s if b.cur_zone == prev else self.rules.reassoc_max_gap_s
            if (ts - b.last_seen).total_seconds() > limit:
                continue
            if b.visits.get(zid) and b.visits[zid][0][2] is not None:
                continue                                    # this tank is already finished for that batch
            if b.cur_zone == prev or (b.cur_zone is None and self._expected_next(b) == zid):
                out.append(b)
        return out

    def _foreign_reentry(self, b: BatchRT, zid: str) -> bool:
        """A re-associated track is entering a tank that its batch had already finished = wrong merge."""
        return bool(b.reassociated and b.cur_zone != zid and b.visits.get(zid) and b.visits[zid][0][2] is not None)

    def _release_track(self, b: BatchRT, ts: datetime):
        """Undo a wrong merge: the batch gets back its own last sighting, the track becomes a free track."""
        tid = b.track_id
        ti = self.tracks.get(tid) if tid is not None else None
        b.track_id = None
        if b.prebind:
            b.last_seen, b.last_bbox, b.sig = b.prebind
        b.reassociated, b.prebind = False, None
        b.pend_enter = b.pend_exit = None
        self.sink.update_batch(b.pk, tracking_id=None)
        self.sink.event(b.pk, f"RELEASE-{tid}-{int(ts.timestamp()*1000)}", "TRACK_RELEASED", b.cur_zone, ts,
                        f"track {tid} entered a tank this batch had already finished, so it is a different basket; released")
        if ti is not None:
            ti.batch = None

    def _open_group(self):
        """Join the newest Batch ID while it has room AND one of its baskets is still in the first tank
        (the baskets of one batch go into the VIP tank together); otherwise start a new Batch ID."""
        first = self.zones.order[0]
        g = self.group_members
        if g and len(g) < self.rules.baskets_per_batch and any((not m.finished and m.cur_zone == first) for m in g):
            return g[0].group_id, len(g) + 1
        return None, 1

    def _create_batch(self, ti: TrackInfo, d: Det, ts, entry_ts):
        join, no = self._open_group()
        pk, bid, gid = self.sink.create_basket(entry_ts, ti.first_ts, d.track_id, d.conf, join, no)
        b = BatchRT(pk=pk, basket_id=bid, group_id=gid, basket_no=no, track_id=d.track_id, created_ts=ts)
        b.last_seen, b.last_bbox, b.last_conf, b.sig = ts, d.bbox, d.conf, d.sig
        self.batches[pk] = b
        if join is None:
            self.group_members = [b]
        else:
            self.group_members.append(b)
        ti.batch = b
        self.sink.event(pk, "FIRST_DETECTED", "FIRST_DETECTED", None, ti.first_ts,
                        f"track {d.track_id} conf {d.conf:.2f}; basket {bid} #{no} of batch {gid}")
        self._enter_zone(b, self.zones.order[0], entry_ts, d)
        b.pend_enter = None

    def _bind(self, ti: TrackInfo, b: BatchRT, d: Det, ts, why: str):
        gap = (ts - b.last_seen).total_seconds()
        old = b.track_id
        b.prebind = (b.last_seen, b.last_bbox, b.sig)
        b.reassociated = True
        b.track_id = ti.track_id
        ti.batch = b
        b.hidden_flagged = False
        self.sink.event(b.pk, f"REASSOC-{ti.track_id}-{int(ts.timestamp()*1000)}", "TRACK_REASSOCIATED", b.cur_zone, ts,
                        f"{why}; hidden {gap:.1f}s; track {old}->{ti.track_id}")
        self.sink.update_batch(b.pk, tracking_id=ti.track_id)
        self._update_batch(b, d, ts)

    # ------------------------------------------------------------------ bound batch update
    def _update_batch(self, b: BatchRT, d: Det, ts):
        r = self.rules
        b.last_seen, b.last_bbox, b.last_conf = ts, d.bbox, (d.conf if d.cls == LOADED else b.last_conf)
        if d.sig is not None and d.cls == LOADED:
            b.sig = d.sig
        if b.finished:
            return
        w, h = self.frame_size
        if b.cur_zone is None:
            zid, frac = self.zones.best_zone(d.bbox, w, h)
            if zid is not None and frac >= r.enter_fraction:
                if b.pend_enter and b.pend_enter[0] == zid and (ts - b.pend_enter[2]).total_seconds() <= r.flicker_tol_s:
                    b.pend_enter = (zid, b.pend_enter[1], ts)
                else:
                    b.pend_enter = (zid, ts, ts)
                if (ts - b.pend_enter[1]).total_seconds() >= r.enter_confirm_s:
                    if self._foreign_reentry(b, zid):         # wrong merge: this is a different basket
                        ti, entry_ts = self.tracks.get(b.track_id), b.pend_enter[1]
                        self._release_track(b, ts)
                        if ti is not None:
                            ti.pend_zone, ti.pend_since, ti.pend_last = zid, entry_ts, ts
                            self._handle_unbound(ti, d, ts)   # becomes its own batch (or is flagged)
                        return
                    self._enter_zone(b, zid, b.pend_enter[1], d)
                    b.pend_enter = None
            else:
                b.pend_enter = None
        else:
            z = self.zones.by_id.get(b.cur_zone)
            frac = z.fraction_inside(d.bbox, w, h) if z else 0.0
            if frac <= r.exit_fraction:
                if b.pend_exit and (ts - b.pend_exit[1]).total_seconds() <= r.flicker_tol_s:
                    b.pend_exit = (b.pend_exit[0], ts)
                else:
                    b.pend_exit = (ts, ts)
                if (ts - b.pend_exit[0]).total_seconds() >= r.exit_confirm_s:
                    self._exit_zone(b, b.pend_exit[0])
                    b.pend_exit = None
            else:
                b.pend_exit = None

    # ------------------------------------------------------------------ transitions
    def _expected_next(self, b: BatchRT) -> str | None:
        order = self.zones.order
        done = [z for z in order if z in b.visits and b.visits[z] and b.visits[z][0][2] is not None]
        if b.cur_zone:
            return None
        for z in order:
            if z not in done:
                return z
        return None

    def _enter_zone(self, b: BatchRT, zid: str, at: datetime, d: Det):
        zone = self.zones.by_id[zid]
        expected = self._expected_next(b) if b.process_start else zid
        n = len(b.visits.get(zid, [])) + 1
        if b.process_start is None:
            b.process_start = at
            self.sink.update_batch(b.pk, process_start_at=at, status=ACTIVE)
            self.sink.event(b.pk, "PROCESS_START", "PROCESS_START", zid, at, "overall process timer started")
        b.cur_zone, b.cur_visit_no = zid, n
        b.visit_entry[zid] = at
        b.visits.setdefault(zid, []).append((n, at, None))
        self.sink.open_visit(b.pk, zid, n, at)
        self.sink.update_batch(b.pk, current_zone=zid)
        self.sink.event(b.pk, f"ENTER-{zid}-{n}", "ZONE_ENTRY", zid, at, f"entered {zone.name}")
        if n > 1:
            self._record_warning(b, at, f"Re-entered {zone.name} (visit {n})")
        elif expected is not None and expected != zid:
            self._record_warning(b, at, f"Unexpected transition: entered {zone.name} but expected {self.zones.by_id[expected].name}")

    def _exit_zone(self, b: BatchRT, at: datetime):
        zid, n = b.cur_zone, b.cur_visit_no
        entry = b.visit_entry[zid]
        dur = max(0.0, (at - entry).total_seconds())
        b.visits[zid][-1] = (n, entry, at)
        b.cur_zone = None
        self.sink.close_visit(b.pk, zid, n, at, dur)
        self.sink.update_batch(b.pk, current_zone=None)
        self.sink.event(b.pk, f"EXIT-{zid}-{n}", "ZONE_EXIT", zid, at,
                        f"left {self.zones.by_id[zid].name} after {dur:.1f}s")
        if zid == self.zones.order[-1]:
            self._finish(b, at)

    def _finish(self, b: BatchRT, at: datetime):
        b.finished = True
        b.process_end = at
        total = (at - b.process_start).total_seconds()
        missing = [z for z in self.zones.order if not (b.visits.get(z) and b.visits[z][0][2] is not None)]
        if missing:
            status = INCOMPLETE
            b.add_warning("Missing zones: " + ", ".join(missing))
        else:
            status = COMPLETED
        b.status = status
        self.sink.update_batch(b.pk, process_end_at=at, total_duration_s=total, status=status,
                               current_zone=None)
        self.sink.event(b.pk, "PROCESS_END", "PROCESS_END", self.zones.order[-1], at,
                        f"process ended, total {total:.1f}s, status {status}")
        if b.track_id is not None and b.track_id in self.tracks:
            self.tracks[b.track_id].batch = None
            self.tracks[b.track_id].orphan_reported = True   # leftover track must not spawn a new batch
        b.track_id = None

    def _record_warning(self, b: BatchRT, at: datetime, reason: str):
        """Record an anomaly without changing the basket lifecycle status."""
        b.add_warning(reason)
        self.sink.event(b.pk, f"WARNING-{len(b.warnings)}", "PROCESS_WARNING", b.cur_zone, at, reason)

    # ------------------------------------------------------------------ housekeeping
    def _tick(self, ts: datetime, seen: set):
        r = self.rules
        for b in list(self.batches.values()):
            if b.finished or b.pk in seen or b.last_seen is None:
                continue
            unseen = (ts - b.last_seen).total_seconds()
            if unseen > r.flicker_tol_s:
                b.pend_enter = None
                b.pend_exit = None          # cannot confirm anything while it is not visible
            if unseen > r.lost_s and b.track_id is not None:
                t = self.tracks.get(b.track_id)
                if t:
                    t.batch = None
                b.track_id = None           # keep the batch alive; track may come back under a new id
                self.sink.update_batch(b.pk, tracking_id=None)
                self.sink.event(b.pk, f"HIDDEN-{int(b.last_seen.timestamp()*1000)}", "HIDDEN", b.cur_zone, b.last_seen,
                                "not detected; state kept alive")
            if unseen > r.max_hidden_s and not b.hidden_flagged:
                b.hidden_flagged = True
                self._record_warning(b, ts, f"Hidden for more than {int(r.max_hidden_s)}s")

    def camera_gap(self, start: datetime, end: datetime, reason: str = "camera interruption"):
        """Call when the video source was unavailable. Nothing is invented; unfinished batches are flagged."""
        gap = (end - start).total_seconds()
        for b in self.batches.values():
            if b.finished:
                continue
            b.pend_enter = b.pend_exit = None
            self.sink.event(b.pk, f"GAP-{int(start.timestamp()*1000)}", "CAMERA_GAP", b.cur_zone, start,
                            f"{reason}: no video for {gap:.0f}s")
            if gap >= self.rules.camera_gap_review_s:
                self._record_warning(b, end, f"Video gap of {gap:.0f}s while batch was active")
        self.last_ts = max(self.last_ts or end, start)
        self.on_change()

    def finish_stream(self, ts: datetime):
        """End of an uploaded file. Unfinished batches stay ACTIVE/hidden (the process may continue elsewhere)."""
        for b in self.batches.values():
            if not b.finished:
                self.sink.event(b.pk, f"STREAM_END-{int(ts.timestamp())}", "STREAM_END", b.cur_zone, ts,
                                "analysis source ended while batch unfinished")

    # ------------------------------------------------------------------ live view for overlays / UI
    def snapshot(self, ts: datetime) -> list[dict]:
        """One dict per basket. `visits` = one entry per tank visit, in the SAME shape the stored (DB) records use,
        so the live table and the saved report show identical columns."""
        out = []
        for b in self.batches.values():
            zone_t = None
            if b.cur_zone:
                zone_t = (ts - b.visit_entry[b.cur_zone]).total_seconds()
            total = None
            if b.process_start:
                total = ((b.process_end or ts) - b.process_start).total_seconds()
            visits = []
            for zid in self.zones.order:
                for (n, entry, exit_) in b.visits.get(zid, []):
                    end = exit_ or ts
                    visits.append(dict(zone_id=zid, zone_name=self.zones.by_id[zid].name, visit_no=n,
                                       entry_at=_iso(entry), exit_at=_iso(exit_),
                                       actual_s=max(0.0, (end - entry).total_seconds()), running=exit_ is None))
            visits.sort(key=lambda v: (v["entry_at"], v["visit_no"]))
            out.append(dict(basket_id=b.basket_id, batch_id=b.group_id, basket_no=b.basket_no, pk=b.pk, zone=b.cur_zone,
                            zone_elapsed_s=zone_t, total_elapsed_s=total, status=b.status, track_id=b.track_id,
                            bbox=b.last_bbox, hidden=b.track_id is None and not b.finished, finished=b.finished,
                            visits=visits))
        return out


def _iso(d: datetime | None):
    return d.isoformat(sep=" ", timespec="seconds") if d else None
