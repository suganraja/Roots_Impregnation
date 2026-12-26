"""Physical identity, paired Batch/Basket IDs and unseen-exit rules (synthetic boxes, no model).

The tracker runs as in production: colour fingerprint required, about 10 frames per second.
"""
from __future__ import annotations

import numpy as np

from app.services.video_zone_tracking import ManualVideoTracker

FPS = 10
SIZE = 120


def _zone(zone_id, seq, x1, x2):
    return {"zone_id": zone_id, "zone_name": zone_id, "tank_name": zone_id, "seq": seq,
            "polygon": [[x1, 0.3], [x2, 0.3], [x2, 0.9], [x1, 0.9]]}


ZONES = [_zone("Z1", 1, 0.0, 0.4), _zone("Z2", 2, 0.6, 1.0)]


def colour(i: int) -> np.ndarray:
    """A distinct fingerprint per basket."""
    h = np.zeros(72, dtype=np.float32)
    h[i] = 1.0
    return h


A, B, C, D = colour(1), colour(2), colour(3), colour(4)


def box(x, y, sig, cls="loaded_basket"):
    return {"class_name": cls, "confidence": 0.92, "rejected": False, "signature": sig,
            "bbox": [x - SIZE / 2, y - SIZE / 2, x + SIZE / 2, y + SIZE / 2]}


class Run:
    def __init__(self, zones=ZONES):
        self.t = ManualVideoTracker(zones, 1000, 600, report_id="RPT VA-20261225-001",
                                    min_confirm_frames=3, min_exit_frames=3, require_appearance=True)
        self.ts = 0.0
        self.frame = 0
        self.overlay = []

    def step(self, boxes):
        _, self.overlay = self.t.process_frame(boxes, round(self.ts, 2), self.frame)
        self.frame += 1
        self.ts += 1 / FPS

    def hold(self, seconds, boxes):
        for _ in range(int(seconds * FPS)):
            self.step(boxes)

    def move(self, seconds, *paths):
        """paths: (start_xy, end_xy, signature)"""
        n = int(seconds * FPS)
        for i in range(1, n + 1):
            self.step([box(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n, s) for a, b, s in paths])

    def ids(self):
        """basket_id -> colour index last learned for that identity."""
        return {t.basket_id: int(np.argmax(t.signature)) for t in self.t.tracks if t.basket_id}

    def shown(self):
        return {b["basket_id"]: ((b["bbox"][0] + b["bbox"][2]) / 2) for b in self.overlay if b["basket_id"]}


ONE, TWO, THREE, FOUR = (f"BASKET-20261225-000{i}" for i in range(1, 5))


def two_in_z1(run):
    run.hold(1, [box(100, 300, A)])
    run.hold(1, [box(100, 300, A), box(300, 300, B)])
    assert run.ids() == {ONE: 1, TWO: 2}


def test_two_baskets_swap_positions():
    r = Run()
    two_in_z1(r)
    r.move(2, ((100, 300), (100, 500), A), ((300, 300), (300, 300), B))
    r.move(2, ((100, 500), (100, 500), A), ((300, 300), (100, 300), B))
    r.move(2, ((100, 500), (300, 300), A), ((100, 300), (100, 300), B))
    assert r.ids() == {ONE: 1, TWO: 2}
    assert r.shown() == {ONE: 300, TWO: 100}


def test_crossing_paths_keep_identity():
    r = Run()
    two_in_z1(r)
    r.move(2, ((100, 300), (300, 300), A), ((300, 300), (100, 300), B))
    assert r.ids() == {ONE: 1, TWO: 2}
    assert r.shown() == {ONE: 300, TWO: 100}


def test_look_alike_overlap_is_unresolved_not_guessed():
    r = Run()
    r.hold(1, [box(100, 300, A)])
    r.hold(1, [box(100, 300, A), box(240, 300, A)])
    r.hold(0.3, [box(170, 300, A)])          # one box exactly between the two identical baskets
    assert r.overlay[0]["basket_id"] is None and r.overlay[0]["identity_unresolved"]
    assert any(d["type"] == "IDENTITY_UNRESOLVED" for d in r.t.identity_diagnostics)
    assert len(r.ids()) == 2 and len(r.t.batches) == 1


def test_three_close_baskets_one_hidden_no_transfer():
    wide = [_zone("Z1", 1, 0.0, 1.0)]
    r = Run(wide)
    r.hold(1, [box(200, 300, A)])
    r.hold(1, [box(200, 300, A), box(350, 300, B)])
    r.hold(1, [box(200, 300, A), box(350, 300, B), box(500, 300, C)])  # Z1 is full: C waits
    r.hold(1.5, [box(200, 300, A), box(500, 300, C)])                  # B hidden
    r.hold(1, [box(200, 300, A), box(350, 300, B), box(500, 300, C)])
    assert r.ids() == {ONE: 1, TWO: 2}
    assert r.shown() == {ONE: 200, TWO: 350}


def test_crane_lift_newcomer_does_not_inherit_id():
    r = Run([_zone("Z1", 1, 0.0, 1.0)])
    r.hold(1, [box(200, 300, A)])
    r.move(1.5, ((800, 300), (200, 300), B))  # A vanishes, B travels into A's place
    r.hold(3, [box(200, 300, B)])
    assert r.ids() == {ONE: 1, TWO: 2}
    assert r.shown() == {TWO: 200}


def test_tracker_reset_recovers_the_same_ids():
    r = Run()
    two_in_z1(r)
    r.hold(6, [])
    r.hold(1, [box(100, 300, A), box(300, 300, B)])
    assert r.ids() == {ONE: 1, TWO: 2}
    assert r.shown() == {ONE: 100, TWO: 300}


def test_unseen_exit_keeps_z1_full():
    r = Run()
    two_in_z1(r)
    r.hold(5, [])                                              # both lifted
    r.hold(4, [box(100, 500, C), box(300, 500, D)])            # newcomers approach inside Z1
    occ = r.t.occupancy(r.ts)
    assert occ["available"] == 0 and occ["unresolved_exit"] == 2
    assert occ["message"] == "Z1 full — exit not seen"
    assert set(r.ids()) == {ONE, TWO}
    out = r.t.finalize(r.ts)
    assert not [e for e in out["movement_events"] if e["type"] == "zone_exit"]
    assert {row["Exit Status"] for row in out["tracking_rows"]} == {"EXIT_NOT_CONFIRMED"}
    assert {row["Exit Time"] for row in out["tracking_rows"]} == {"In Progress"}


def test_downstream_sighting_closes_only_the_same_basket():
    r = Run()
    two_in_z1(r)
    r.hold(5, [])
    r.hold(2, [box(800, 300, A)])                              # A positively identified in Z2
    occ = r.t.occupancy(r.ts)
    assert occ["downstream_confirmed"] == 1 and occ["available"] == 1
    visits = {t.basket_id: [v["zone_id"] for v in t.visits] for t in r.t.tracks if t.basket_id}
    assert visits == {ONE: ["Z1", "Z2"], TWO: ["Z1"]}
    r.hold(2, [box(800, 300, A), box(100, 300, C)])            # freed slot: a new basket is accepted
    assert r.ids() == {ONE: 1, TWO: 2, THREE: 3}


def test_unrelated_basket_downstream_closes_nothing():
    r = Run()
    two_in_z1(r)
    r.hold(5, [])
    r.hold(3, [box(800, 300, C)])
    assert r.t.occupancy(r.ts)["unresolved_exit"] == 2
    assert not [e for e in r.t.movement_events if e["type"] == "zone_exit"]
    assert len(r.t.unregistered_review_events) == 1


def test_paired_ids_reserve_the_unused_second_slot():
    r = Run()
    r.hold(1, [box(100, 300, A)])
    assert r.t.batches["BATCH-20261225-001"]["basket_ids"] == [ONE]
    r.move(2, ((100, 300), (800, 300), A))                     # batch 1 leaves with one basket
    pairs = []
    for sig in (B, C, D, colour(5)):
        r.hold(1, [box(800, 300, A), box(100, 300, sig)])
        r.hold(1, [box(800, 300, A), box(100, 300, sig)])
        track = next(t for t in r.t.tracks if t.signature is not None and np.argmax(t.signature) == np.argmax(sig))
        pairs.append((track.batch_id[-3:], track.basket_id[-4:], track.slot))
        r.move(2, ((100, 300), (500, 300), sig))               # out of Z1 (observed exit)
        r.hold(4, [])
    assert pairs == [("002", "0003", 1), ("002", "0004", 2), ("003", "0005", 1), ("003", "0006", 2)]


def test_second_basket_fills_slot_two_after_first_left_the_frame():
    r = Run()
    r.hold(1, [box(100, 300, A)])
    r.hold(10, [])
    r.hold(1, [box(300, 300, B)])
    assert r.t.batches == {"BATCH-20261225-001": r.t.batches["BATCH-20261225-001"]}
    assert r.t.batches["BATCH-20261225-001"]["basket_ids"] == [ONE, TWO]


def test_repeated_frames_make_one_row_and_one_entry():
    r = Run()
    r.hold(20, [box(100, 300, A)])
    out = r.t.finalize(20)
    assert len(out["tracking_rows"]) == 1
    assert len([e for e in out["movement_events"] if e["type"] == "zone_entry"]) == 1
