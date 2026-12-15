"""State-machine tests. The detections here are SYNTHETIC (scripted boxes) - they test the logic, not the model.
Real-model/real-video checks are in test_model_and_video.py and tests/e2e_sample_video.py."""
from datetime import datetime, timedelta
import pytest
from app.batch_manager.manager import MemorySink
from app.events.engine import Det, ProcessEngine, Rules, LOADED, EMPTY
from app.zones.geometry import Zone, ZoneSet

FRAME = (1600, 400)
T0 = datetime(2026, 11, 20, 8, 0, 0)
XS = {"Z1": 0, "Z2": 400, "Z3": 800, "Z4": 1200}


def rect(x, w=300):
    return [[x, 0], [x + w, 0], [x + w, 400], [x, 400]]


def make(rules=None):
    zs = ZoneSet([Zone(z, n, "", i + 1, "#fff", rect(XS[z]), *FRAME) for i, (z, n) in
                  enumerate([("Z1", "VIP"), ("Z2", "Drain1"), ("Z3", "Drain2"), ("Z4", "Cold")])])
    sink = MemorySink()
    return ProcessEngine(zs, sink, rules or Rules()), sink


def box(zone=None, x=None):
    cx = (XS[zone] + 150) if zone else x
    return (cx - 50, 150, cx + 50, 250)


class Clock:
    def __init__(self, eng): self.e, self.t = eng, 0.0

    def feed(self, secs, dets_fn, step=0.2):
        end = self.t + secs
        while self.t < end - 1e-9:
            self.t = round(self.t + step, 3)
            self.e.process_frame(T0 + timedelta(seconds=self.t), FRAME, dets_fn())


def L(tid, b, cls=LOADED): return Det(tid, cls, 0.9, b)


def run_cycle(c, tid=1, dwell=(10, 8, 6, 5), start_zone_idx=0):
    for i, z in enumerate(["Z1", "Z2", "Z3", "Z4"][start_zone_idx:]):
        c.feed(dwell[i], lambda z=z: [L(tid, box(z))])
        c.feed(3, lambda: [L(tid, box(x=350))])   # travelling between tanks (outside every zone)


def test_full_cycle_exact_durations():
    e, s = make(); c = Clock(e)
    run_cycle(c)
    b = s.batches[1]
    assert b["basket_id"] == "RCPL-20261120-0001" and b["status"] == "COMPLETED"
    d = {k[1]: v["duration"] for k, v in s.visits.items()}
    # timestamps are first-sighting inside / first-sighting outside, so dwell = frames inside * 0.2 s
    assert d["Z1"] == pytest.approx(10, abs=0.01) and d["Z2"] == pytest.approx(8, abs=0.01)
    assert d["Z3"] == pytest.approx(6, abs=0.01) and d["Z4"] == pytest.approx(5, abs=0.01)
    start = s.visits[(1, "Z1", 1)]["entry"]
    assert b["total_duration_s"] == pytest.approx((s.visits[(1, "Z4", 1)]["exit"] - start).total_seconds())
    assert s.types(1).count("ZONE_ENTRY") == 4 and s.types(1).count("ZONE_EXIT") == 4
    assert s.types(1).count("PROCESS_START") == 1 and s.types(1).count("PROCESS_END") == 1


def test_empty_basket_never_creates_batch():
    e, s = make(); c = Clock(e)
    c.feed(20, lambda: [Det(5, EMPTY, 0.9, box("Z1"))])
    assert not s.batches


def test_unloaded_basket_detection_keeps_an_existing_track_bound():
    e, s = make(); c = Clock(e)
    c.feed(5, lambda: [L(1, box("Z1"))])
    track = e.tracks[1]
    bound_batch = track.batch

    c.feed(1, lambda: [L(1, box("Z1"), cls=EMPTY)])

    assert bound_batch is not None
    assert track.batch is bound_batch
    assert track.last_ts == T0 + timedelta(seconds=c.t)


def test_unloaded_basket_sighting_does_not_close_an_existing_zone_visit():
    e, s = make(); c = Clock(e)
    c.feed(6, lambda: [L(1, box("Z1"))])
    c.feed(3, lambda: [L(1, box("Z1"), cls=EMPTY)])
    c.feed(3, lambda: [L(1, box("Z2"), cls=EMPTY)])

    assert s.visits[(1, "Z1", 1)]["exit"] is None
    assert (1, "Z2", 1) not in s.visits


def test_flicker_does_not_start_or_stop_timers():
    e, s = make(); c = Clock(e)
    c.feed(5, lambda: [L(1, box("Z1"))])
    # 0.6 s of "outside" glitch (< exit confirm 2 s) must not close the visit
    c.feed(0.6, lambda: [L(1, box(x=350))])
    c.feed(5, lambda: [L(1, box("Z1"))])
    assert s.visits[(1, "Z1", 1)]["exit"] is None
    assert s.types(1).count("ZONE_EXIT") == 0


def test_brief_pass_through_zone_is_not_an_entry():
    e, s = make(); c = Clock(e)
    c.feed(5, lambda: [L(1, box("Z1"))]); c.feed(3, lambda: [L(1, box(x=350))])
    c.feed(1.0, lambda: [L(1, box("Z2"))])        # < 2 s confirm
    c.feed(3, lambda: [L(1, box(x=350))])
    assert (1, "Z2", 1) not in s.visits


def test_partial_overlap_is_not_fully_inside():
    e, s = make(); c = Clock(e)
    c.feed(5, lambda: [L(1, (250, 150, 350, 250))])   # half in Z1
    assert not s.batches


def test_occlusion_and_track_id_change_keep_same_batch():
    e, s = make(); c = Clock(e)
    c.feed(6, lambda: [L(1, box("Z1"))])
    c.feed(20, lambda: [])                              # fully hidden inside the VIP tank
    assert s.visits[(1, "Z1", 1)]["exit"] is None and len(s.batches) == 1
    c.feed(4, lambda: [L(7, box("Z1"))])                # comes back under a NEW tracker id
    assert len(s.batches) == 1
    assert "TRACK_REASSOCIATED" in s.types(1)
    c.feed(3, lambda: [L(7, box(x=350))])
    assert s.visits[(1, "Z1", 1)]["exit"] is not None
    assert s.types(1).count("ZONE_ENTRY") == 1          # no duplicate entry


def test_two_baskets_have_independent_batches_and_timers():
    e, s = make(); c = Clock(e)
    c.feed(5, lambda: [L(1, box("Z1"))])
    c.feed(3, lambda: [L(1, box(x=350))])
    c.feed(10, lambda: [L(1, box("Z2")), L(2, box("Z1"))])
    assert len(s.batches) == 2
    assert s.batches[1]["basket_id"] != s.batches[2]["basket_id"]
    assert s.visits[(1, "Z2", 1)]["exit"] is None and s.visits[(2, "Z1", 1)]["exit"] is None
    assert s.visits[(1, "Z2", 1)]["entry"] > s.visits[(1, "Z1", 1)]["exit"]
    assert s.visits[(2, "Z1", 1)]["entry"] > s.visits[(1, "Z1", 1)]["entry"]


def test_ambiguous_returning_track_is_flagged_not_merged():
    """Ambiguous identity is recorded as an anomaly; baskets are never merged automatically."""
    e, s = make(Rules(stack_order="NONE")); c = Clock(e)
    c.feed(6, lambda: [L(1, (40, 150, 140, 250)), L(2, (160, 150, 260, 250))])   # two baskets side by side in Z1
    c.feed(15, lambda: [])                                                        # both vanish
    c.feed(4, lambda: [L(9, (100, 150, 200, 250))])                               # one returns midway between them
    assert len(s.batches) == 2                                                    # never silently merged / duplicated
    assert [a["kind"] for a in s.anomalies] == ["AMBIGUOUS_IDENTITY"]
    assert all(b["status"] == "ACTIVE" for b in s.batches.values())
    assert all("PROCESS_WARNING" in s.types(pk) for pk in s.batches)


def test_repeated_frame_ignored():
    e, s = make()
    t = T0 + timedelta(seconds=1)
    assert e.process_frame(t, FRAME, []) is True
    assert e.process_frame(t, FRAME, []) is False
    assert e.process_frame(t - timedelta(seconds=1), FRAME, []) is False


def test_loaded_basket_first_seen_mid_process_is_not_invented():
    e, s = make(); c = Clock(e)
    c.feed(10, lambda: [L(1, box("Z2"))])
    assert not s.batches
    assert [a["kind"] for a in s.anomalies] == ["LOADED_BASKET_NOT_STARTED_IN_FIRST_ZONE"]


def test_skipped_zone_is_not_marked_completed():
    e, s = make(); c = Clock(e)
    c.feed(6, lambda: [L(1, box("Z1"))]); c.feed(3, lambda: [L(1, box(x=350))])
    c.feed(6, lambda: [L(1, box("Z3"))]); c.feed(3, lambda: [L(1, box(x=1150))])   # skipped Z2
    c.feed(6, lambda: [L(1, box("Z4"))]); c.feed(3, lambda: [L(1, box(x=1550))])
    assert s.batches[1]["status"] == "INCOMPLETE"
    assert "PROCESS_WARNING" in s.types(1)


def test_camera_gap_flags_active_batch_and_invents_nothing():
    e, s = make(); c = Clock(e)
    c.feed(6, lambda: [L(1, box("Z1"))])
    e.camera_gap(T0 + timedelta(seconds=7), T0 + timedelta(seconds=70))
    assert "CAMERA_GAP" in s.types(1) and s.batches[1]["status"] == "ACTIVE"
    assert "PROCESS_WARNING" in s.types(1)
    assert s.visits[(1, "Z1", 1)]["exit"] is None


def test_duplicate_events_suppressed():
    s = MemorySink()
    assert s.event(1, "k", "X", None, T0, "") and not s.event(1, "k", "X", None, T0, "")


# =====================================================================================================
# IDENTITY TESTS: one physical basket = one batch ID, in EVERY tank (VIP, Drain 1, Drain 2, Cold water)
# =====================================================================================================
def test_second_basket_into_first_tank_while_first_is_hidden_gets_own_id():
    """Basket A is hidden inside VIP. Basket B arrives from outside and goes into VIP -> B must NOT take A's id."""
    e, s = make(); c = Clock(e)
    c.feed(6, lambda: [L(1, box("Z1"))])                 # A goes into VIP
    c.feed(20, lambda: [])                               # A hidden inside VIP
    c.feed(3, lambda: [L(2, box(x=350))])                # B arrives from outside
    c.feed(6, lambda: [L(2, box("Z1"))])                 # B goes into VIP
    assert len(s.batches) == 2
    assert s.batches[1]["basket_id"] != s.batches[2]["basket_id"]
    assert "TRACK_REASSOCIATED" not in s.types(1)        # A was never handed to B's track
    assert s.visits[(1, "Z1", 1)]["exit"] is None and (2, "Z1", 1) in s.visits
    assert (1, "Z1", 2) not in s.visits                  # no fake "re-entry" of A


def test_tracker_reusing_old_id_for_new_basket_gets_own_batch():
    """ByteTrack may give the lost track's id (1) to the NEW basket. That must still be a new batch."""
    e, s = make(); c = Clock(e)
    c.feed(6, lambda: [L(1, box("Z1"))])
    c.feed(10, lambda: [])
    c.feed(3, lambda: [L(1, box(x=350))])                # same id 1, but appears from outside
    c.feed(6, lambda: [L(1, box("Z1"))])
    assert len(s.batches) == 2 and s.batches[1]["basket_id"] != s.batches[2]["basket_id"]


def test_basket_hidden_in_transit_then_new_basket_into_vip_is_split():
    """A left VIP and vanished between tanks. A new track born at the same spot first looks like A, but when it
    enters VIP (already finished for A) it is released and becomes its own batch."""
    e, s = make(); c = Clock(e)
    c.feed(6, lambda: [L(1, box("Z1"))])
    c.feed(4, lambda: [L(1, box(x=350))])                # A leaves VIP (exit confirmed), then vanishes in transit
    c.feed(10, lambda: [])
    c.feed(3, lambda: [L(2, box(x=350))])                # looks exactly like A coming back
    c.feed(6, lambda: [L(2, box("Z1"))])                 # ... but it walks into VIP again
    assert len(s.batches) == 2 and s.batches[1]["basket_id"] != s.batches[2]["basket_id"]
    assert s.types(1).count("ZONE_ENTRY") == 1           # A never "re-entered" VIP
    assert "TRACK_RELEASED" in s.types(1)                # audit trail of the undone merge
    assert s.batches[1]["status"] == "ACTIVE"            # A is not polluted


def test_id_switch_in_second_tank_keeps_each_basket_its_own_id():
    """A hidden inside Drain 1. B (own batch) loses its track between tanks and walks into Drain 1 under a new id:
    it must be matched to B, never to A."""
    e, s = make(); c = Clock(e)
    c.feed(5, lambda: [L(1, box("Z1"))]); c.feed(3, lambda: [L(1, box(x=350))])
    c.feed(5, lambda: [L(1, box("Z2"))])
    c.feed(15, lambda: [])                               # A hidden inside Drain 1
    c.feed(5, lambda: [L(2, box("Z1"))])                 # B starts: batch 2
    c.feed(4, lambda: [L(2, box(x=350))])                # B leaves VIP
    c.feed(10, lambda: [])                               # B vanishes in transit
    c.feed(3, lambda: [L(3, box(x=350))])                # new tracker id appears where B vanished
    c.feed(8, lambda: [L(3, box("Z2"))])                 # ... and walks into Drain 1 where A is hidden
    assert len(s.batches) == 2
    assert "TRACK_REASSOCIATED" in s.types(2) and "TRACK_REASSOCIATED" not in s.types(1)
    assert (2, "Z2", 1) in s.visits and (1, "Z2", 2) not in s.visits
    assert s.visits[(1, "Z2", 1)]["exit"] is None        # A is still inside Drain 1, untouched


def test_basket_carried_unseen_to_next_tank_is_matched_by_process_order():
    """Only one batch exists and it vanished in VIP; a track first seen outside VIP enters Drain 1 -> same basket."""
    e, s = make(); c = Clock(e)
    c.feed(6, lambda: [L(1, box("Z1"))])
    c.feed(20, lambda: [])
    c.feed(3, lambda: [L(2, box(x=350))])
    c.feed(10, lambda: [L(2, box("Z2"))])
    assert len(s.batches) == 1 and "TRACK_REASSOCIATED" in s.types(1)
    assert s.batches[1]["status"] == "ACTIVE"      # tracking reassociation does not change lifecycle status
    assert (1, "Z2", 1) in s.visits


def test_two_hidden_baskets_and_one_new_track_in_next_tank_is_flagged_not_merged():
    e, s = make(Rules(stack_order="NONE")); c = Clock(e)
    c.feed(6, lambda: [L(1, (40, 150, 140, 250)), L(2, (160, 150, 260, 250))])   # two baskets in VIP
    c.feed(20, lambda: [])
    c.feed(3, lambda: [L(9, box(x=350))])
    c.feed(6, lambda: [L(9, box("Z2"))])
    assert len(s.batches) == 2
    assert "AMBIGUOUS_IDENTITY" in [a["kind"] for a in s.anomalies]
    assert all(b["status"] == "ACTIVE" for b in s.batches.values())
    assert all("PROCESS_WARNING" in s.types(pk) for pk in s.batches)
    assert "TRACK_REASSOCIATED" not in s.types(1) and "TRACK_REASSOCIATED" not in s.types(2)


# =====================================================================================================
# THE REAL-VIDEO BUG: baskets sit INSIDE the VIP tank for many minutes (lid closed = hidden). When one comes out,
# it used to get a NEW id (RCPL-...-0011) because re-association was limited to 120 s.
# =====================================================================================================
def test_basket_hidden_in_tank_for_12_minutes_keeps_its_id():
    e, s = make(); c = Clock(e)
    c.feed(6, lambda: [L(1, box("Z1"))])
    c.feed(720, lambda: [], step=5.0)                      # 12 minutes hidden inside the VIP tank
    c.feed(4, lambda: [L(7, box("Z1"))])                   # comes back under a new tracker id
    assert len(s.batches) == 1, "a returning basket must NOT get a new basket id"
    assert "TRACK_REASSOCIATED" in s.types(1)
    c.feed(4, lambda: [L(7, box(x=350))])                  # lifted out of VIP
    assert s.visits[(1, "Z1", 1)]["exit"] is not None and s.types(1).count("ZONE_ENTRY") == 1


def _two_stacked_baskets(e, c):
    c.feed(6, lambda: [L(1, box("Z1"))])                   # basket A goes into VIP
    c.feed(20, lambda: [])                                 # A hidden (lid closed)
    c.feed(3, lambda: [L(2, box(x=350))])                  # basket B arrives from outside
    c.feed(6, lambda: [L(2, box("Z1"))])                   # B goes into the SAME tank on top of A
    c.feed(720, lambda: [], step=5.0)                      # 12 minutes: both hidden in VIP


def test_two_baskets_in_vip_last_in_is_first_out_keeps_ids():
    """User's case: baskets 0007 (first in) and 0009 (second in). The 2nd basket comes out FIRST and must keep ITS id,
    and nothing new (0011) may be created."""
    e, s = make(); c = Clock(e)
    _two_stacked_baskets(e, c)
    assert [s.batches[k]["basket_id"] for k in (1, 2)] == ["RCPL-20261120-0001", "RCPL-20261120-0002"]
    c.feed(4, lambda: [L(9, box("Z1"))])                   # first thing out of the tank
    assert len(s.batches) == 2                             # no third basket id
    assert "TRACK_REASSOCIATED" in s.types(2) and "TRACK_REASSOCIATED" not in s.types(1)   # last in (2) = first out
    c.feed(4, lambda: [L(9, box(x=350))])
    assert s.visits[(2, "Z1", 1)]["exit"] is not None and s.visits[(1, "Z1", 1)]["exit"] is None
    c.feed(5, lambda: [])
    c.feed(4, lambda: [L(10, box("Z1"))])                  # then the first basket comes out
    assert len(s.batches) == 2 and "TRACK_REASSOCIATED" in s.types(1)
    assert s.batches[1]["status"] != "NEEDS_REVIEW" and s.batches[2]["status"] != "NEEDS_REVIEW"   # stack order is not a doubt


def test_full_first_tank_never_creates_a_new_basket():
    """VIP holds 2 baskets. A track that first shows up half-outside (being lifted), then sits fully inside VIP,
    must be one of them - not a third basket."""
    e, s = make(); c = Clock(e)
    _two_stacked_baskets(e, c)
    c.feed(1, lambda: [L(9, (XS["Z1"] + 250, 150, XS["Z1"] + 350, 250))])        # born mostly outside the polygon
    c.feed(6, lambda: [L(9, box("Z1"))])                                            # ... settles inside
    assert len(s.batches) == 2


def test_stack_order_fifo_is_configurable():
    e, s = make(Rules(stack_order="FIFO")); c = Clock(e)
    _two_stacked_baskets(e, c)
    c.feed(4, lambda: [L(9, box("Z1"))])
    assert "TRACK_REASSOCIATED" in s.types(1) and "TRACK_REASSOCIATED" not in s.types(2)


def test_new_basket_into_tank_that_is_not_full_still_gets_its_own_id():
    """Capacity rule must not swallow a real second basket: A hidden in VIP, B arrives from outside -> own id."""
    e, s = make(); c = Clock(e)
    c.feed(6, lambda: [L(1, box("Z1"))]); c.feed(720, lambda: [], step=5.0)
    c.feed(3, lambda: [L(2, box(x=350))]); c.feed(6, lambda: [L(2, box("Z1"))])
    assert len(s.batches) == 2 and "TRACK_REASSOCIATED" not in s.types(1)


# ------------------------------------------------------------------ BATCH ID (group) vs BASKET ID
def test_two_baskets_share_one_batch_id_with_their_own_basket_ids():
    e, s = make(); c = Clock(e)
    _two_stacked_baskets(e, c)
    a, b = s.batches[1], s.batches[2]
    assert a["basket_id"] != b["basket_id"]
    assert a["batch_id"] == b["batch_id"] == "BATCH-20261120-001"
    assert (a["basket_no"], b["basket_no"]) == (1, 2)


def test_next_pair_gets_a_new_batch_id_and_numbers_have_no_gaps():
    e, s = make(); c = Clock(e)
    def pair(a, b):
        c.feed(3, lambda: [L(a, box(x=350))])
        c.feed(6, lambda: [L(a, box("Z1"))])                              # first basket in VIP
        c.feed(3, lambda: [L(a, box("Z1")), L(b, box(x=350))])
        c.feed(6, lambda: [L(a, box("Z1")), L(b, box("Z1"))])             # second basket joins it
        c.feed(5, lambda: [L(a, box(x=350)), L(b, box(x=350))])           # both leave VIP
        c.feed(5, lambda: [])
    pair(1, 2); pair(3, 4)
    ids = [s.batches[k]["basket_id"] for k in sorted(s.batches)]
    groups = [s.batches[k]["batch_id"] for k in sorted(s.batches)]
    assert ids == [f"RCPL-20261120-{n:04d}" for n in (1, 2, 3, 4)]
    assert groups == ["BATCH-20261120-001", "BATCH-20261120-001", "BATCH-20261120-002", "BATCH-20261120-002"]


def test_single_basket_batch_when_the_next_basket_comes_after_it_left_vip():
    e, s = make(); c = Clock(e)
    run_cycle(c, tid=1, dwell=(6, 5, 5, 5))
    c.feed(3, lambda: [L(2, box(x=350))]); c.feed(6, lambda: [L(2, box("Z1"))])
    assert s.batches[1]["batch_id"] != s.batches[2]["batch_id"]


def test_snapshot_rows_match_the_report_format():
    from app.reports.rows import flatten, from_snapshot
    e, s = make(); c = Clock(e)
    run_cycle(c, tid=1, dwell=(10, 8, 6, 5))
    rows = flatten([from_snapshot(x) for x in e.snapshot(T0 + timedelta(seconds=c.t))])
    assert [r["zone_name"] for r in rows] == ["VIP", "Drain1", "Drain2", "Cold"]
    assert [round(r["actual_s"]) for r in rows] == [10, 8, 6, 5]
    assert all(r["batch_id"] == "BATCH-20261120-001" and r["basket_id"] == "RCPL-20261120-0001" for r in rows)
    assert all(r["tracking"] == "completed" and r["status"] == "COMPLETED" and r["exit_at"] for r in rows)
    assert rows[0]["total_s"] == pytest.approx(sum(r["actual_s"] for r in rows) + 9, abs=1.5)   # + 3 s travel x 3
