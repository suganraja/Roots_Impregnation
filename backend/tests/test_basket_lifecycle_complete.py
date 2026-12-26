"""Complete Global Basket ID Lifecycle Audit Tests (Scenarios A through J)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.time_utils import utc_now
from app.database.global_live_models import (
    BasketImageEvidence,
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalLiveZoneAvailability,
    GlobalZoneVisit,
)
from app.database.session import init_db, session_scope
from app.services.global_live_coordinator import GlobalLiveCoordinator


def _sig(primary_bin: int, secondary_bin: int = -1, weight: float = 0.99) -> list[float]:
    vec = [0.0] * 72
    if secondary_bin >= 0:
        vec[primary_bin] = weight
        vec[secondary_bin] = round(1.0 - weight, 6)
    else:
        vec[primary_bin] = 1.0
    return vec


def _det(
    session_id: str,
    track_id: int,
    zone_id: str | None,
    ts: datetime,
    sig: list[float],
    conf: float = 0.92,
    bbox: list[float] | None = None,
    cls_name: str = "loaded_basket",
) -> dict:
    return {
        "tracker_session": session_id,
        "tracker_id": track_id,
        "zone_id": zone_id,
        "zone_config_version": 1,
        "class_name": cls_name,
        "confidence": conf,
        "bbox": bbox or [100.0, 100.0, 220.0, 220.0],
        "timestamp": ts.isoformat() + "Z",
        "_identity_signature": sig,
    }


def _confirm_frames(
    coord: GlobalLiveCoordinator,
    camera_id: str,
    session_id: str,
    track_id: int,
    zone_id: str | None,
    start: datetime,
    sig: list[float],
    conf: float = 0.92,
    bbox: list[float] | None = None,
) -> list[dict]:
    events = []
    for i in range(4):
        events.extend(
            coord.observe_frame(
                camera_id,
                [_det(session_id, track_id, zone_id, start + timedelta(seconds=i * 0.8), sig, conf, bbox)],
            )
        )
    return events


def _clear_all() -> None:
    init_db()
    with session_scope() as db:
        for model in (
            BasketImageEvidence,
            GlobalIdentityReview,
            GlobalBasketEvent,
            GlobalBasketLink,
            GlobalZoneVisit,
            GlobalLiveBatchMembership,
            GlobalBasket,
            GlobalLiveBatch,
            GlobalLiveZoneAvailability,
        ):
            db.query(model).delete()


@pytest.fixture(autouse=True)
def _isolated_lifecycle_db():
    _clear_all()
    yield
    _clear_all()


def _make_all_process_zones_available(coord: GlobalLiveCoordinator) -> None:
    for zid in ("Z4", "Z5", "Z6", "Z7"):
        coord.set_zone_availability(zid, "AVAILABLE", "test", "admin")


def test_scenario_a_z1_official_id_creation_and_no_z2_z7_creation():
    coord = GlobalLiveCoordinator()
    t0 = utc_now()
    sig1 = _sig(0)
    sig2 = _sig(10)

    # Z2 detection without prior Z1 entry must NEVER create an official Basket ID
    _confirm_frames(coord, "CAM-01", "s1", 50, "Z2", t0, _sig(20))
    with session_scope() as db:
        assert db.query(GlobalBasket).count() == 0

    # First confirmed Z1 entry creates BATCH-001 and BASKET-0001
    _confirm_frames(coord, "CAM-01", "s1", 1, "Z1", t0 + timedelta(seconds=5), sig1)
    # Second confirmed Z1 entry creates BASKET-0002 in the same batch
    _confirm_frames(coord, "CAM-01", "s1", 2, "Z1", t0 + timedelta(seconds=10), sig2)

    with session_scope() as db:
        baskets = list(db.scalars(select(GlobalBasket).order_by(GlobalBasket.id)))
        batches = list(db.scalars(select(GlobalLiveBatch)))
        assert len(baskets) == 2
        assert len(batches) == 1
        assert batches[0].status == "FORMED"
        assert baskets[0].batch_id == batches[0].batch_id
        assert baskets[1].batch_id == batches[0].batch_id
        assert baskets[0].basket_id.endswith("-0001")
        assert baskets[1].basket_id.endswith("-0002")


def test_scenario_b_temporary_invisibility_and_tracker_id_change_preserves_id():
    coord = GlobalLiveCoordinator()
    t0 = utc_now()
    sig1 = _sig(1)

    _confirm_frames(coord, "CAM-01", "s1", 11, "Z1", t0, sig1)
    with session_scope() as db:
        b0 = db.scalar(select(GlobalBasket))
        orig_basket_id, orig_batch_id = b0.basket_id, b0.batch_id

    # Basket disappears, then returns with a completely different tracker ID (99)
    _confirm_frames(coord, "CAM-01", "s1", 99, "Z1", t0 + timedelta(seconds=8), sig1)
    with session_scope() as db:
        baskets = list(db.scalars(select(GlobalBasket)))
        assert len(baskets) == 1
        assert baskets[0].basket_id == orig_basket_id
        assert baskets[0].batch_id == orig_batch_id


def test_scenario_c_and_d_cross_camera_full_route_and_10_col_records():
    from app.main import app
    from conftest import make_user

    coord = GlobalLiveCoordinator()
    _make_all_process_zones_available(coord)
    t0 = utc_now()
    sig1, sig2 = _sig(2), _sig(12)

    # Both enter Z1 (Slot 1 = sig1, Slot 2 = sig2)
    _confirm_frames(coord, "CAM-01", "c1", 1, "Z1", t0, sig1)
    _confirm_frames(coord, "CAM-01", "c1", 2, "Z1", t0 + timedelta(seconds=4), sig2)

    # LIFO: Slot 2 exits Z1 first -> enters Z2 (CAM-01) -> exits Z2 -> CAM-03 Z4 -> CAM-04 Z5 -> exits Z5
    _confirm_frames(coord, "CAM-01", "c1", 2, None, t0 + timedelta(seconds=10), sig2)
    _confirm_frames(coord, "CAM-01", "c1", 2, "Z2", t0 + timedelta(seconds=15), sig2)
    _confirm_frames(coord, "CAM-01", "c1", 2, None, t0 + timedelta(seconds=20), sig2)
    _confirm_frames(coord, "CAM-03", "c3", 20, "Z4", t0 + timedelta(seconds=26), sig2)
    _confirm_frames(coord, "CAM-03", "c3", 20, None, t0 + timedelta(seconds=32), sig2)
    _confirm_frames(coord, "CAM-04", "c4", 21, "Z5", t0 + timedelta(seconds=38), sig2)
    _confirm_frames(coord, "CAM-04", "c4", 21, None, t0 + timedelta(seconds=44), sig2)

    # Slot 1 exits Z1 -> CAM-02 Z3 -> exits Z3 -> CAM-05 Z6 -> CAM-05 Z7 -> exits Z7
    _confirm_frames(coord, "CAM-01", "c1", 1, None, t0 + timedelta(seconds=50), sig1)
    _confirm_frames(coord, "CAM-02", "c2", 10, "Z3", t0 + timedelta(seconds=56), sig1)
    _confirm_frames(coord, "CAM-02", "c2", 10, None, t0 + timedelta(seconds=62), sig1)
    _confirm_frames(coord, "CAM-05", "c5", 11, "Z6", t0 + timedelta(seconds=68), sig1)
    _confirm_frames(coord, "CAM-05", "c5", 11, None, t0 + timedelta(seconds=74), sig1)
    _confirm_frames(coord, "CAM-05", "c5", 11, "Z7", t0 + timedelta(seconds=80), sig1)
    _confirm_frames(coord, "CAM-05", "c5", 11, None, t0 + timedelta(seconds=86), sig1)

    with session_scope() as db:
        baskets = list(db.scalars(select(GlobalBasket).order_by(GlobalBasket.id)))
        assert len(baskets) == 2
        b1, b2 = baskets
        assert b1.status == "COMPLETED"
        assert b2.status == "COMPLETED"
        assert b1.process_state["visited_zones"] == ["Z1", "Z3", "Z6", "Z7"]
        assert b2.process_state["visited_zones"] == ["Z1", "Z2", "Z4", "Z5"]

    with TestClient(app) as client:
        make_user("lc_admin", "ADMIN")
        assert client.post("/api/auth/login", json={"username": "lc_admin", "password": "Passw0rd!x"}).status_code == 200
        rec = client.get("/api/global-live/runtime/records")
        assert rec.status_code == 200
        payload = rec.json()
        assert len(payload["columns"]) == 10
        rows = payload["items"]
        assert len(rows) == 2
        assert {r["Basket ID"] for r in rows} == {b1.basket_id, b2.basket_id}
        assert {r["Batch ID"] for r in rows} == {b1.batch_id}
        rpt = client.get(f"/api/global-live/runtime/baskets/{b1.basket_id}/report")
        assert rpt.status_code == 200
        assert [m["zone_id"] for m in rpt.json()["movement_history"]] == ["Z1", "Z3", "Z6", "Z7"]


def test_scenario_e_crossing_baskets_never_silently_swap():
    coord = GlobalLiveCoordinator()
    t0 = utc_now()
    sig1, sig2 = _sig(3), _sig(15)

    _confirm_frames(coord, "CAM-01", "c1", 1, "Z1", t0, sig1, bbox=[10, 10, 100, 100])
    _confirm_frames(coord, "CAM-01", "c1", 2, "Z1", t0 + timedelta(seconds=4), sig2, bbox=[200, 10, 290, 100])

    # Clean separated frame so _guard_identities records _anchor for both linked tracks
    coord.observe_frame("CAM-01", [
        _det("c1", 1, "Z1", t0 + timedelta(seconds=9), sig1, bbox=[10, 10, 100, 100]),
        _det("c1", 2, "Z1", t0 + timedelta(seconds=9), sig2, bbox=[200, 10, 290, 100]),
    ])
    # Baskets overlap (>30% IoU)
    coord.observe_frame("CAM-01", [
        _det("c1", 1, "Z1", t0 + timedelta(seconds=10), sig1, bbox=[100, 10, 190, 100]),
        _det("c1", 2, "Z1", t0 + timedelta(seconds=10), sig2, bbox=[105, 10, 195, 100]),
    ])
    # After separation, signatures appear swapped -> must hold for review, never silently swap
    events = coord.observe_frame("CAM-01", [
        _det("c1", 1, "Z1", t0 + timedelta(seconds=11), sig2, bbox=[200, 10, 290, 100]),
        _det("c1", 2, "Z1", t0 + timedelta(seconds=11), sig1, bbox=[10, 10, 100, 100]),
    ])
    assert any(ev.get("event") == "identity_review" for ev in events)
    with session_scope() as db:
        baskets = list(db.scalars(select(GlobalBasket).order_by(GlobalBasket.id)))
        assert all(b.tracking_status == "IDENTITY_HOLD" for b in baskets)


def test_scenario_f_zone_reentry_preserves_id_and_increments_visit_no():
    coord = GlobalLiveCoordinator()
    _make_all_process_zones_available(coord)
    t0 = utc_now()
    sig1, sig2 = _sig(4), _sig(14)

    _confirm_frames(coord, "CAM-01", "c1", 1, "Z1", t0, sig1)
    _confirm_frames(coord, "CAM-01", "c1", 2, "Z1", t0 + timedelta(seconds=4), sig2)
    _confirm_frames(coord, "CAM-01", "c1", 2, None, t0 + timedelta(seconds=10), sig2)
    _confirm_frames(coord, "CAM-01", "c1", 2, "Z2", t0 + timedelta(seconds=15), sig2)
    _confirm_frames(coord, "CAM-01", "c1", 2, None, t0 + timedelta(seconds=20), sig2)

    # Enter Z4 (visit 1), exit Z4, re-enter Z4 (visit 2)
    _confirm_frames(coord, "CAM-03", "c3", 20, "Z4", t0 + timedelta(seconds=26), sig2)
    _confirm_frames(coord, "CAM-03", "c3", 20, None, t0 + timedelta(seconds=32), sig2)
    _confirm_frames(coord, "CAM-03", "c3", 20, "Z4", t0 + timedelta(seconds=38), sig2)

    with session_scope() as db:
        b2 = list(db.scalars(select(GlobalBasket).order_by(GlobalBasket.id)))[1]
        z4_visits = list(db.scalars(
            select(GlobalZoneVisit)
            .where(GlobalZoneVisit.global_basket_id == b2.id, GlobalZoneVisit.zone_id == "Z4")
            .order_by(GlobalZoneVisit.visit_no)
        ))
        assert [v.visit_no for v in z4_visits] == [1, 2]


def test_scenario_g_camera_disconnect_and_reconnect_no_false_exit_or_new_id():
    coord = GlobalLiveCoordinator()
    t0 = utc_now()
    sig1 = _sig(5)

    _confirm_frames(coord, "CAM-01", "c1", 1, "Z1", t0, sig1)
    coord.mark_camera_lost("CAM-01")

    with session_scope() as db:
        b = db.scalar(select(GlobalBasket))
        visit = db.scalar(select(GlobalZoneVisit).where(GlobalZoneVisit.global_basket_id == b.id))
        assert visit.exit_at is None
        orig_id = b.basket_id

    # Reconnects with new tracker session -> same Basket ID, still 1 basket
    _confirm_frames(coord, "CAM-01", "c1-reconnected", 7, "Z1", t0 + timedelta(seconds=6), sig1)
    with session_scope() as db:
        baskets = list(db.scalars(select(GlobalBasket)))
        assert len(baskets) == 1
        assert baskets[0].basket_id == orig_id


def test_scenario_h_ambiguous_cross_camera_matching_holds_for_review():
    coord = GlobalLiveCoordinator()
    _make_all_process_zones_available(coord)
    t0 = utc_now()
    sig_a = _sig(6, 7, 0.96)
    sig_b = _sig(6, 8, 0.96)

    # Batch 1 + Batch 2 both have a slot-2 basket ready after Z2
    for offset, sig in ((0, sig_a), (30, sig_b)):
        slot1_sig = _sig(20 + offset)
        _confirm_frames(coord, "CAM-01", "c1", 100 + offset, "Z1", t0 + timedelta(seconds=offset), slot1_sig)
        _confirm_frames(coord, "CAM-01", "c1", 101 + offset, "Z1", t0 + timedelta(seconds=offset + 4), sig)
        _confirm_frames(coord, "CAM-01", "c1", 101 + offset, None, t0 + timedelta(seconds=offset + 10), sig)
        _confirm_frames(coord, "CAM-01", "c1", 101 + offset, "Z2", t0 + timedelta(seconds=offset + 15), sig)
        _confirm_frames(coord, "CAM-01", "c1", 101 + offset, None, t0 + timedelta(seconds=offset + 20), sig)
        _confirm_frames(coord, "CAM-01", "c1", 100 + offset, None, t0 + timedelta(seconds=offset + 23), slot1_sig)

    # Ambiguous signature in Z4 (almost equal to sig_a and sig_b) -> must NOT guess
    _confirm_frames(coord, "CAM-03", "c3", 500, "Z4", t0 + timedelta(seconds=55), _sig(6))
    with session_scope() as db:
        reviews = list(db.scalars(select(GlobalIdentityReview).where(GlobalIdentityReview.status == "PENDING")))
        assert len(reviews) == 1
        assert len(reviews[0].candidate_basket_ids) == 2


def test_scenario_i_duplicate_frames_produce_no_duplicate_ids_or_visits():
    coord = GlobalLiveCoordinator()
    t0 = utc_now()
    sig1 = _sig(9)

    for i in range(10):
        coord.observe_frame("CAM-01", [_det("c1", 1, "Z1", t0 + timedelta(seconds=i * 0.8), sig1)])

    with session_scope() as db:
        assert db.query(GlobalBasket).count() == 1
        assert db.query(GlobalZoneVisit).count() == 1
        enters = list(db.scalars(select(GlobalBasketEvent).where(GlobalBasketEvent.event_type == "ZONE_ENTER")))
        assert len(enters) == 1


def test_scenario_j_full_zone_and_lifo_violations_emit_required_events():
    coord = GlobalLiveCoordinator()
    t0 = utc_now()
    sig1, sig2, sig3 = _sig(11), _sig(12), _sig(13)

    _confirm_frames(coord, "CAM-01", "c1", 1, "Z1", t0, sig1)
    _confirm_frames(coord, "CAM-01", "c1", 2, "Z1", t0 + timedelta(seconds=4), sig2)
    # 3rd basket in Z1 -> TARGET_ZONE_FULL + CAPACITY_REJECTED
    _confirm_frames(coord, "CAM-01", "c1", 3, "Z1", t0 + timedelta(seconds=8), sig3)

    # Slot 1 tries to exit Z1 before Slot 2 -> Z1_LIFO_VIOLATION + VIP_LIFO_ORDER_NOT_SATISFIED
    _confirm_frames(coord, "CAM-01", "c1", 1, None, t0 + timedelta(seconds=14), sig1)

    with session_scope() as db:
        assert db.query(GlobalBasket).count() == 2
        ev_types = {e.event_type for e in db.scalars(select(GlobalBasketEvent))}
        assert "CAPACITY_REJECTED" in ev_types
        assert "TARGET_ZONE_FULL" in ev_types
        assert "Z1_LIFO_VIOLATION" in ev_types
        assert "VIP_LIFO_ORDER_NOT_SATISFIED" in ev_types


def test_coordinator_events_capture_entry_and_exit_evidence_and_10_section_batch_report():
    from app.database.global_live_models import BasketImageEvidence
    from app.detection.detector import _SEMANTIC_CLASSES
    from app.main import app
    from app.services.evidence_capture_service import EvidenceCaptureService
    from conftest import make_user

    assert _SEMANTIC_CLASSES["loaded basket"] == "loaded_basket"
    assert _SEMANTIC_CLASSES["empty basket"] == "unloaded_basket"
    assert "crane hook" not in _SEMANTIC_CLASSES

    coord = GlobalLiveCoordinator()
    svc = EvidenceCaptureService()
    fake_jpeg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
    t0 = utc_now()
    sig1, sig2 = _sig(14), _sig(15)

    with session_scope() as db:
        db.query(BasketImageEvidence).delete()

    events = []
    events.extend(_confirm_frames(coord, "CAM-01", "c1", 1, "Z1", t0, sig1))
    events.extend(_confirm_frames(coord, "CAM-01", "c1", 2, "Z1", t0 + timedelta(seconds=4), sig2))
    events.extend(_confirm_frames(coord, "CAM-01", "c1", 2, None, t0 + timedelta(seconds=10), sig2))
    events.extend(_confirm_frames(coord, "CAM-01", "c1", 2, "Z2", t0 + timedelta(seconds=15), sig2))

    for ev in events:
        svc.capture_sync(ev, fake_jpeg, 640, 360)

    with session_scope() as db:
        saved = list(db.scalars(select(BasketImageEvidence).order_by(BasketImageEvidence.id)))
        pairs = {(r.zone_id, r.event_type) for r in saved}
        assert ("Z1", "ZONE_ENTER") in pairs
        assert ("Z1", "ZONE_EXIT") in pairs
        assert ("Z2", "ZONE_ENTER") in pairs
        batch_id = saved[0].batch_id

    with TestClient(app) as client:
        make_user("rpt_admin", "ADMIN")
        assert client.post("/api/auth/login", json={"username": "rpt_admin", "password": "Passw0rd!x"}).status_code == 200
        assert client.get("/api/global-live/evidence/status").status_code == 200
        rpt = client.get(f"/api/global-live/runtime/batches/{batch_id}/report")
        assert rpt.status_code == 200
        data = rpt.json()
        for key in ("report_id", "batch", "baskets", "movement_history", "assignment_history", "tracker_links", "event_timeline", "recovery_diagnostics", "summary"):
            assert key in data
        assert data["batch"]["confirmed_basket_count"] == 2

