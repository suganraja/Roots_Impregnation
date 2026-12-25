"""Regression tests: recorded video must not multiply Basket IDs (synthetic boxes, temp DB)."""
from __future__ import annotations

from app.services.video_zone_tracking import ManualVideoTracker

# ===== TEST DATA: one tank (Z1) and two fixed basket positions =====
ZONE = [{"zone_id": "Z1", "zone_name": "VIP", "tank_name": "VIP Tank", "seq": 1,
         "polygon": [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]}]
LEFT, RIGHT = [100, 100, 300, 400], [600, 100, 800, 400]


def _box(bbox, cls="loaded_basket", conf=0.9):
    return {"class_name": cls, "confidence": conf, "bbox": bbox, "rejected": False}


def _feed(tracker, start, end, boxes):
    """Send the same boxes every 0.2 s from start to end."""
    for i in range(int(round(start * 5)), int(round(end * 5))):
        tracker.process_frame(boxes, i / 5, i)


def _tracker():
    return ManualVideoTracker(ZONE, 1000, 500, report_id="RPT VA-TEST-1")


# ===== LONG OCCLUSION keeps the same ID =====
def test_long_gaps_do_not_create_new_ids():
    t = _tracker()
    _feed(t, 0, 4, [_box(LEFT), _box(RIGHT)])
    _feed(t, 4, 8, [_box(RIGHT)])              # left basket hidden 4 s
    _feed(t, 8, 10, [_box(LEFT), _box(RIGHT)])
    _feed(t, 10, 14, [])                       # both hidden 4 s
    _feed(t, 14, 16, [_box(LEFT), _box(RIGHT)])
    out = t.finalize(16)
    assert len(out["baskets"]) == 2 and len(out["batches"]) == 1
    assert all(r["Exit Time"] == "In Progress" for r in out["tracking_rows"])


# ===== DUPLICATE BOXES on one basket =====
def test_loaded_and_empty_box_on_same_basket_is_one_id():
    t = _tracker()
    _feed(t, 0, 3, [_box(LEFT), _box([105, 105, 305, 405], "empty_basket", 0.6)])
    assert len(t.finalize(3)["baskets"]) == 1


# ===== CAPACITY: a third box in a full Z1 gets no ID =====
def test_third_box_in_full_z1_gets_no_id():
    t = _tracker()
    _feed(t, 0, 3, [_box(LEFT), _box(RIGHT)])
    _feed(t, 3, 6, [_box(LEFT), _box(RIGHT), _box([350, 100, 550, 400])])
    assert len(t.finalize(6)["baskets"]) == 2


# ===== BATCH: second basket joins even after a long wait =====
def test_second_basket_after_60s_fills_slot_two():
    t = _tracker()
    _feed(t, 0, 60, [_box(LEFT)])
    _feed(t, 60, 63, [_box(LEFT), _box(RIGHT)])
    out = t.finalize(63)
    assert len(out["batches"]) == 1 and len(out["baskets"]) == 2


# ===== SINKING BASKET: confident on the way in, weak once inside the tank =====
def test_confidence_drop_inside_z1_still_creates_the_id():
    zone = [{**ZONE[0], "polygon": [[0.5, 0.0], [1.0, 0.0], [1.0, 1.0], [0.5, 0.0 + 1.0]]}]
    t = ManualVideoTracker(zone, 1000, 500, report_id="RPT VA-TEST-2", confirm_seconds=2.0,
                           entry_min_confidence=0.8, max_observation_gap_s=1.25)
    _feed(t, 0, 3, [_box([300, 100, 500, 400], conf=0.9)])   # outside, confident
    _feed(t, 3, 4, [_box([420, 100, 620, 400], conf=0.9)])   # moving in
    _feed(t, 4, 7, [_box(RIGHT, conf=0.5)])                  # inside, weak
    assert len(t.finalize(7)["baskets"]) == 1


# ===== FALSE POSITIVE: a box that is never confident gets no ID =====
def test_weak_box_alone_gets_no_id():
    t = ManualVideoTracker(ZONE, 1000, 500, report_id="RPT VA-TEST-3", confirm_seconds=2.0,
                           entry_min_confidence=0.8, max_observation_gap_s=1.25)
    _feed(t, 0, 10, [_box(LEFT, conf=0.5)])
    assert len(t.finalize(10)["baskets"]) == 0
