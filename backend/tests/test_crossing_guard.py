# Crossing guard: swapped or look-alike baskets must be held, distinct ones kept.
from app.services.global_live_coordinator import GlobalLiveCoordinator

A, B = [1.0, 0.0], [0.0, 1.0]


def _run(frames, anchors=(A, B)):
    c = GlobalLiveCoordinator()
    c._basket_for_track = lambda cam, ref: (1 if ref.endswith(":1") else 2, "", "")
    held = []
    c._hold_pair = lambda cam, items: held.append(items) or []
    for boxes, sigs in [([0, 100], anchors)] + frames:
        c._guard_identities("CAM-01", [
            {"tracker_session": "s", "tracker_id": i + 1, "bbox": [x, 0, x + 50, 50],
             "_identity_signature": sigs[i]} for i, x in enumerate(boxes)])
    return len(held)


def test_distinct_baskets_keep_identity_after_crossing():
    assert _run([([50, 55], (A, B)), ([100, 0], (A, B))]) == 0


def test_swapped_tracker_ids_are_held():
    assert _run([([50, 55], (A, B)), ([100, 0], (B, A))]) == 1


def test_look_alike_baskets_are_held_after_crossing():
    assert _run([([50, 55], (A, A)), ([100, 0], (A, A))], anchors=(A, A)) == 1
