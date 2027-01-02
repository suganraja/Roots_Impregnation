"""Coordinator-level observe_frame() integration tests for Method 2 critical defects.

Uses an isolated in-memory SQLite DB — NEVER touches production RCPL_FULL.db.
Covers:
- Plan 1: Atomic rollback on confirm_z1_pair_and_create_batch() failure.
- Plan 2: Validation-first entry gating in _enter_zone_in_session().
- Plan 3: ByteTrack ID churn guard in Z1 (same-spot vanished track relinks instead of confirming pair).
- Plan 4: observe_frame() deferred Z1 IDs, LIFO Z3/Z2 mapping, camera loss protection.
"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.database.global_live_models import (
    GlobalBasket,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalZoneVisit,
)
from app.database.method2_models import (
    Method2ExpectedRoute,
    Method2Z1PendingBasket,
    Method2ZoneQueueItem,
)
from app.database.session import init_db, session_scope
from app.services import method2_engine
from app.services.global_live_coordinator import GlobalLiveCoordinator


def _det(tracker_id: int, zone_id: str | None, ts: datetime, bbox, conf: float = 0.92, session: str = "cam1"):
    return {
        "tracker_session": session,
        "tracker_id": tracker_id,
        "class_name": "loaded_basket",
        "confidence": conf,
        "zone_id": zone_id,
        "bbox": list(bbox),
        "timestamp": ts.isoformat(),
        "zone_config_version": 1,
    }


@pytest.fixture()
def isolated_coord():
    init_db("sqlite:///:memory:")
    return GlobalLiveCoordinator()


def _confirm_z1_track(coord, tid: int, bbox, t0: datetime, extra=None):
    for step in range(4):
        dets = [_det(tid, "Z1", t0 + timedelta(seconds=step), bbox)]
        if extra:
            dets.extend(extra)
        coord.observe_frame("CAM-01", dets)


def test_observe_frame_deferred_id_and_id_churn_guard(isolated_coord):
    t0 = datetime(2027, 1, 2, 12, 0, 0)
    # Track 1 enters Z1 -> ONLY pending record created (ZERO permanent IDs!)
    _confirm_z1_track(isolated_coord, 1, [10, 10, 100, 100], t0)
    with session_scope() as db:
        assert db.query(GlobalLiveBatch).count() == 0
        assert db.query(GlobalBasket).count() == 0
        pend = list(db.scalars(select(Method2Z1PendingBasket)))
        assert len(pend) == 1
        assert pend[0].linked_batch_id is None
        assert pend[0].linked_basket_id is None

    # ByteTrack ID churn: Track 1 disappears, Track 2 appears at SAME bbox -> relinks, NO batch created!
    _confirm_z1_track(isolated_coord, 2, [12, 12, 102, 102], t0 + timedelta(seconds=10))
    with session_scope() as db:
        assert db.query(GlobalLiveBatch).count() == 0
        assert db.query(GlobalBasket).count() == 0
        pend = list(db.scalars(select(Method2Z1PendingBasket)))
        assert len(pend) == 1
        assert pend[0].temp_track_id == "cam1:2"

    # Distinct second basket simultaneously visible at non-overlapping bbox -> 1 Batch + 2 Baskets + LIFO routes!
    t2 = t0 + timedelta(seconds=20)
    for step in range(4):
        ts = t2 + timedelta(seconds=step)
        isolated_coord.observe_frame("CAM-01", [
            _det(2, "Z1", ts, [12, 12, 102, 102]),
            _det(3, "Z1", ts, [300, 300, 420, 420]),
        ])
    with session_scope() as db:
        assert db.query(GlobalLiveBatch).count() == 1
        assert db.query(GlobalBasket).count() == 2
        assert db.query(GlobalLiveBatchMembership).count() == 2
        z3_q = list(db.scalars(select(Method2ZoneQueueItem).where(Method2ZoneQueueItem.zone_id == "Z3")))
        z2_q = list(db.scalars(select(Method2ZoneQueueItem).where(Method2ZoneQueueItem.zone_id == "Z2")))
        assert len(z3_q) == 1 and len(z2_q) == 1


def test_z1_pair_confirmation_rolls_back_atomically_on_failure(isolated_coord, monkeypatch):
    t0 = datetime(2027, 1, 2, 12, 0, 0)
    _confirm_z1_track(isolated_coord, 10, [10, 10, 100, 100], t0)

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated route creation failure")

    monkeypatch.setattr(method2_engine, "confirm_z1_pair_and_create_batch", _boom)

    with pytest.raises(RuntimeError, match="Simulated route creation failure"):
        t2 = t0 + timedelta(seconds=10)
        for step in range(4):
            ts = t2 + timedelta(seconds=step)
            isolated_coord.observe_frame("CAM-01", [
                _det(10, "Z1", ts, [10, 10, 100, 100]),
                _det(11, "Z1", ts, [300, 300, 420, 420]),
            ])

    with session_scope() as db:
        assert db.query(GlobalLiveBatch).count() == 0
        assert db.query(GlobalBasket).count() == 0
        assert db.query(GlobalLiveBatchMembership).count() == 0
        assert db.query(Method2ExpectedRoute).count() == 0
        pend = list(db.scalars(select(Method2Z1PendingBasket)))
        assert len(pend) == 1
        assert pend[0].status == "WAITING_FOR_SECOND_BASKET"
        assert pend[0].linked_batch_id is None


def test_camera_loss_preserves_open_visits(isolated_coord):
    t0 = datetime(2027, 1, 2, 12, 0, 0)
    _confirm_z1_track(isolated_coord, 1, [10, 10, 100, 100], t0)
    t2 = t0 + timedelta(seconds=10)
    for step in range(4):
        ts = t2 + timedelta(seconds=step)
        isolated_coord.observe_frame("CAM-01", [
            _det(1, "Z1", ts, [10, 10, 100, 100]),
            _det(2, "Z1", ts, [300, 300, 420, 420]),
        ])
    isolated_coord.mark_camera_lost("CAM-01")
    with session_scope() as db:
        open_visits = list(db.scalars(select(GlobalZoneVisit).where(GlobalZoneVisit.exit_at.is_(None))))
        assert len(open_visits) == 2


def test_main_live_records_shows_pending_z1_then_replaces_with_two_permanent_rows(isolated_coord):
    from app.api.global_live_runtime import _main_live_records

    t0 = datetime(2027, 1, 2, 12, 0, 0)
    _confirm_z1_track(isolated_coord, 51, [10, 10, 100, 100], t0)
    with session_scope() as db:
        rows = _main_live_records(db)
        assert len(rows) == 1
        row = rows[0]
        assert row["Batch ID"] == "PENDING"
        assert row["Basket ID"] == "PENDING (cam1:51)"
        assert row["Camera"] == "CAM-01"
        assert row["Current Zone"] == "VIP Tank (Z1)"
        assert row["Process Status"] == "WAITING"
        assert row["Tracking Status"] == "WAITING_FOR_SECOND_BASKET"
        assert row["Exit Time"] == "In Progress"

    t2 = t0 + timedelta(seconds=15)
    for step in range(4):
        ts = t2 + timedelta(seconds=step)
        isolated_coord.observe_frame("CAM-01", [
            _det(51, "Z1", ts, [10, 10, 100, 100]),
            _det(52, "Z1", ts, [300, 300, 420, 420]),
        ])
    with session_scope() as db:
        rows = _main_live_records(db)
        assert len(rows) == 2
        assert all(r["Batch ID"] != "PENDING" for r in rows)
        assert all(not str(r["Basket ID"]).startswith("PENDING") for r in rows)
        assert len({r["Batch ID"] for r in rows}) == 1
        assert len({r["Basket ID"] for r in rows}) == 2


def test_enter_zone_validation_rejection_preserves_basket_zone(isolated_coord):
    t0 = datetime(2027, 1, 2, 12, 0, 0)
    _confirm_z1_track(isolated_coord, 1, [10, 10, 100, 100], t0)
    t2 = t0 + timedelta(seconds=10)
    for step in range(4):
        ts = t2 + timedelta(seconds=step)
        isolated_coord.observe_frame("CAM-01", [
            _det(1, "Z1", ts, [10, 10, 100, 100]),
            _det(2, "Z1", ts, [300, 300, 420, 420]),
        ])
    with session_scope() as db:
        slot1 = db.scalar(
            select(GlobalBasket)
            .join(GlobalLiveBatchMembership, GlobalLiveBatchMembership.global_basket_id == GlobalBasket.id)
            .where(GlobalLiveBatchMembership.slot == 1)
        )
        assert slot1 is not None
        # Attempt to enter Z2 with slot 1 (expected drain is Z3 per LIFO) -> rejected cleanly
        slot1.current_zone = None
        db.flush()
        det = _det(1, "Z2", t2 + timedelta(seconds=30), [10, 10, 100, 100])
        res = isolated_coord._enter_zone_in_session(db, slot1.id, "CAM-01", "cam1:1", det, "Z2", t2 + timedelta(seconds=30))
        assert res is None or res.get("event") != "zone_transition"
        db.refresh(slot1)
        assert slot1.current_zone is None


def test_legacy_pre_method2_batch_transition_allowed_without_m2_route(isolated_coord):
    t0 = datetime(2027, 1, 2, 12, 0, 0)
    with session_scope() as db:
        batch = GlobalLiveBatch(
            batch_id="BATCH-LEGACY-1",
            batch_date=t0.date(),
            daily_sequence=1,
            status="FORMED",
            created_at=t0,
        )
        db.add(batch)
        db.flush()
        basket1 = GlobalBasket(
            basket_id="BASKET-LEGACY-1",
            batch_id=batch.batch_id,
            status="ACTIVE",
            tracking_status="TRACKING",
            current_zone="Z1",
            current_camera_id="CAM-01",
            first_seen_at=t0,
            last_seen_at=t0,
            confidence=0.95,
            process_state={"visited_zones": ["Z1"], "route": ["Z1"], "required_process_zones": ["Z1", "Z3", "Z4", "Z5"]},
        )
        basket2 = GlobalBasket(
            basket_id="BASKET-LEGACY-2",
            batch_id=batch.batch_id,
            status="ACTIVE",
            tracking_status="TRACKING",
            current_zone="Z2",
            current_camera_id="CAM-01",
            first_seen_at=t0 + timedelta(seconds=5),
            last_seen_at=t0 + timedelta(seconds=12),
            confidence=0.95,
            process_state={"visited_zones": ["Z1", "Z2"], "route": ["Z1", "Z2"], "required_process_zones": ["Z1", "Z2", "Z4", "Z5"]},
        )
        db.add_all([basket1, basket2])
        db.flush()
        db.add_all([
            GlobalLiveBatchMembership(batch_id=batch.batch_id, global_basket_id=basket1.id, slot=1, joined_at=t0),
            GlobalLiveBatchMembership(batch_id=batch.batch_id, global_basket_id=basket2.id, slot=2, joined_at=t0 + timedelta(seconds=5)),
        ])
        db.add_all([
            GlobalZoneVisit(
                global_basket_id=basket1.id,
                camera_id="CAM-01",
                zone_id="Z1",
                visit_no=1,
                entry_at=t0,
                evidence={"confidence": 0.95},
            ),
            GlobalZoneVisit(
                global_basket_id=basket2.id,
                camera_id="CAM-01",
                zone_id="Z1",
                visit_no=1,
                entry_at=t0 + timedelta(seconds=5),
                exit_at=t0 + timedelta(seconds=12),
                duration_s=7.0,
                evidence={"confidence": 0.95},
            ),
        ])
        db.flush()
        assert db.query(Method2ExpectedRoute).filter_by(batch_id=batch.batch_id).count() == 0
        det = _det(99, "Z3", t0 + timedelta(seconds=20), [50, 50, 150, 150], session="cam2")
        res = isolated_coord._enter_zone_in_session(db, basket1.id, "CAM-02", "cam2:99", det, "Z3", t0 + timedelta(seconds=20))
        assert res is not None and res.get("event") == "zone_transition"
        db.refresh(basket1)
        assert basket1.current_zone == "Z3"


def test_resolve_or_hold_cross_camera_handoff_no_name_error(isolated_coord):
    """Regression test: _resolve_or_hold() previously referenced undefined `waiting_event`."""
    t0 = datetime(2027, 1, 2, 12, 0, 0)
    _confirm_z1_track(isolated_coord, 1, [10, 10, 100, 100], t0)
    t2 = t0 + timedelta(seconds=10)
    for step in range(4):
        ts = t2 + timedelta(seconds=step)
        isolated_coord.observe_frame("CAM-01", [
            _det(1, "Z1", ts, [10, 10, 100, 100]),
            _det(2, "Z1", ts, [300, 300, 420, 420]),
        ])
    det = _det(77, "Z3", t2 + timedelta(seconds=25), [50, 50, 150, 150], session="cam2")
    # Must not raise NameError regardless of whether it matches or holds
    result = isolated_coord._resolve_or_hold("CAM-02", "cam2:77", det, "Z3", t2 + timedelta(seconds=25))
    assert result is None or isinstance(result, int)


def test_z1_churn_relink_and_second_confirm_avoid_temp_track_id_unique_collision(isolated_coord):
    """Scenario F: colliding with an existing historical CONFIRMED temp_track_id must never crash."""
    t0 = datetime(2027, 1, 2, 12, 0, 0)
    with session_scope() as db:
        db.add(Method2Z1PendingBasket(
            camera_id="CAM-01",
            temp_track_id="cam1:9",
            original_entry_at=t0 - timedelta(hours=1),
            last_seen_at=t0 - timedelta(hours=1),
            status="CONFIRMED",
            linked_batch_id="BATCH-HIST-1",
            linked_basket_id="BASKET-HIST-1",
        ))
        db.flush()

    # First basket waits on cam1:1
    _confirm_z1_track(isolated_coord, 1, [10, 10, 100, 100], t0)
    # Churn relink to cam1:9 (already CONFIRMED in history) -> must NOT raise IntegrityError!
    _confirm_z1_track(isolated_coord, 9, [12, 12, 102, 102], t0 + timedelta(seconds=8))
    with session_scope() as db:
        pend = list(db.scalars(select(Method2Z1PendingBasket).where(
            Method2Z1PendingBasket.status == "WAITING_FOR_SECOND_BASKET"
        )))
        assert len(pend) == 1
        assert pend[0].temp_track_id == "cam1:1"
        assert "cam1:9" in (pend[0].metadata_json or {}).get("relinked_track_ids", [])

    # Historical CONFIRMED row remains completely untouched!
    with session_scope() as db:
        hist = db.scalar(select(Method2Z1PendingBasket).where(Method2Z1PendingBasket.temp_track_id == "cam1:9"))
        assert hist is not None and hist.linked_batch_id == "BATCH-HIST-1"
