"""Focused isolated unit tests for Method 2 (Pre-Assigned Batch Queue + Zone Waiting State).

Uses an isolated in-memory SQLite DB — NEVER touches production RCPL_FULL.db.
"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.database.method2_models import (
    Method2ExceptionEvent,
    Method2ExpectedRoute,
    Method2Z1PendingBasket,
    Method2ZoneQueueItem,
)
from app.database.session import init_db, session_scope
from app.services import method2_engine


@pytest.fixture()
def isolated_db():
    init_db("sqlite:///:memory:")
    yield


def test_z1_first_basket_waits_without_permanent_id(isolated_db):
    t0 = datetime(2027, 1, 2, 10, 0, 0)
    with session_scope() as db:
        pending = method2_engine.register_z1_first_basket(db, "CAM-01", "sess:1", entry_at=t0, confidence=0.91)
        assert pending.status == "WAITING_FOR_SECOND_BASKET"
        assert pending.linked_batch_id is None
        assert pending.linked_basket_id is None
        assert pending.original_entry_at == t0


def test_z1_pair_confirmation_preserves_timestamps_and_prevents_duplicates(isolated_db):
    t1 = datetime(2027, 1, 2, 10, 0, 0)
    t2 = t1 + timedelta(seconds=15)
    with session_scope() as db:
        method2_engine.register_z1_first_basket(db, "CAM-01", "sess:1", entry_at=t1)
        with pytest.raises(ValueError):
            method2_engine.confirm_z1_pair_and_create_batch(
                db,
                first_temp_track_id="sess:1",
                second_temp_track_id="sess:1",
                batch_id="BATCH-001",
                basket1_id="BASKET-001",
                basket2_id="BASKET-002",
                second_entry_at=t2,
            )
        result = method2_engine.confirm_z1_pair_and_create_batch(
            db,
            first_temp_track_id="sess:1",
            second_temp_track_id="sess:2",
            batch_id="BATCH-001",
            basket1_id="BASKET-001",
            basket2_id="BASKET-002",
            second_entry_at=t2,
        )
        assert result["first_entry_at"] == t1.isoformat()
        assert result["second_entry_at"] == t2.isoformat()

        # Idempotent route check: calling again creates zero duplicates
        extra = method2_engine.generate_expected_route(db, "BATCH-001", "BASKET-001", "BASKET-002")
        assert extra == []
        z2_q = list(db.scalars(select(Method2ZoneQueueItem).where(Method2ZoneQueueItem.zone_id == "Z2")))
        z3_q = list(db.scalars(select(Method2ZoneQueueItem).where(Method2ZoneQueueItem.zone_id == "Z3")))
        # Authoritative LIFO mapping: Slot 1 (BASKET-001) -> Z3, Slot 2 (BASKET-002) -> Z2
        assert [x.basket_id for x in z3_q] == ["BASKET-001"]
        assert [x.basket_id for x in z2_q] == ["BASKET-002"]


def test_wrong_basket_and_single_capacity_sequential_z4(isolated_db):
    t0 = datetime(2027, 1, 2, 10, 0, 0)
    with session_scope() as db:
        method2_engine.register_z1_first_basket(db, "CAM-01", "t1", entry_at=t0)
        method2_engine.confirm_z1_pair_and_create_batch(
            db,
            first_temp_track_id="t1", second_temp_track_id="t2",
            batch_id="BATCH-001", basket1_id="BASKET-001", basket2_id="BASKET-002",
            second_entry_at=t0 + timedelta(seconds=10),
        )
        # Wrong basket in Z2 -> EXCEPTION without overwriting queue (BASKET-001 belongs in Z3, not Z2)
        bad = method2_engine.validate_and_activate_zone_entry(
            db, zone_id="Z2", camera_id="CAM-01", batch_id="BATCH-001", basket_id="BASKET-001", entry_at=t0 + timedelta(seconds=30)
        )
        assert bad["accepted"] is False
        assert bad["status"] == "EXCEPTION"

        # Unknown identity -> HOLD
        unk = method2_engine.validate_and_activate_zone_entry(
            db, zone_id="Z2", camera_id="CAM-01", batch_id=None, basket_id=None, entry_at=t0 + timedelta(seconds=35)
        )
        assert unk["accepted"] is False
        assert unk["status"] == "HOLD"

        # Complete Z3 for B1 (slot 1) and Z2 for B2 (slot 2) per LIFO rules
        assert method2_engine.validate_and_activate_zone_entry(
            db, zone_id="Z3", camera_id="CAM-02", batch_id="BATCH-001", basket_id="BASKET-001", entry_at=t0 + timedelta(seconds=40)
        )["accepted"] is True
        res_z3 = method2_engine.confirm_zone_exit(
            db, zone_id="Z3", batch_id="BATCH-001", basket_id="BASKET-001", exit_at=t0 + timedelta(seconds=100)
        )
        assert res_z3["duration_s"] == 60.0

        assert method2_engine.validate_and_activate_zone_entry(
            db, zone_id="Z2", camera_id="CAM-01", batch_id="BATCH-001", basket_id="BASKET-002", entry_at=t0 + timedelta(seconds=45)
        )["accepted"] is True
        method2_engine.confirm_zone_exit(
            db, zone_id="Z2", batch_id="BATCH-001", basket_id="BASKET-002", exit_at=t0 + timedelta(seconds=110)
        )

        # Z4 single capacity: B1 enters -> B2 blocked until B1 exits!
        assert method2_engine.validate_and_activate_zone_entry(
            db, zone_id="Z4", camera_id="CAM-03", batch_id="BATCH-001", basket_id="BASKET-001", entry_at=t0 + timedelta(seconds=120)
        )["accepted"] is True
        blocked = method2_engine.validate_and_activate_zone_entry(
            db, zone_id="Z4", camera_id="CAM-03", batch_id="BATCH-001", basket_id="BASKET-002", entry_at=t0 + timedelta(seconds=130)
        )
        assert blocked["accepted"] is False
        assert blocked["status"] == "WAITING"

        # B1 exits Z4 -> B2 now allowed!
        method2_engine.confirm_zone_exit(
            db, zone_id="Z4", batch_id="BATCH-001", basket_id="BASKET-001", exit_at=t0 + timedelta(seconds=200)
        )
        assert method2_engine.validate_and_activate_zone_entry(
            db, zone_id="Z4", camera_id="CAM-03", batch_id="BATCH-001", basket_id="BASKET-002", entry_at=t0 + timedelta(seconds=210)
        )["accepted"] is True


def test_z1_timeout_flags_without_deleting(isolated_db):
    t0 = datetime(2027, 1, 2, 10, 0, 0)
    with session_scope() as db:
        p = method2_engine.register_z1_first_basket(db, "CAM-01", "stale:1", entry_at=t0)
        flagged = method2_engine.handle_z1_timeouts(db, timeout_seconds=600, now=t0 + timedelta(seconds=700))
        assert flagged == [p.id]
        reloaded = db.get(Method2Z1PendingBasket, p.id)
        assert reloaded is not None
        assert reloaded.status == "TIMEOUT_EXCEPTION"
        assert db.query(Method2ExceptionEvent).filter_by(exception_type="Z1_SECOND_BASKET_TIMEOUT").count() == 1


def test_full_batch_completion(isolated_db):
    t0 = datetime(2027, 1, 2, 10, 0, 0)
    with session_scope() as db:
        method2_engine.register_z1_first_basket(db, "CAM-01", "a", entry_at=t0)
        method2_engine.confirm_z1_pair_and_create_batch(
            db, first_temp_track_id="a", second_temp_track_id="b",
            batch_id="BATCH-010", basket1_id="BASKET-011", basket2_id="BASKET-012",
            second_entry_at=t0 + timedelta(seconds=5),
        )
        # B1 (slot 1): Z3 -> Z4 -> Z5
        for idx, (z, cam) in enumerate((("Z3", "CAM-02"), ("Z4", "CAM-03"), ("Z5", "CAM-04"))):
            t_in = t0 + timedelta(seconds=20 + idx * 100)
            assert method2_engine.validate_and_activate_zone_entry(db, zone_id=z, camera_id=cam, batch_id="BATCH-010", basket_id="BASKET-011", entry_at=t_in)["accepted"]
            res = method2_engine.confirm_zone_exit(db, zone_id=z, batch_id="BATCH-010", basket_id="BASKET-011", exit_at=t_in + timedelta(seconds=50))
            assert res["batch_completed"] is False
        # B2 (slot 2): Z2 -> Z4 -> Z5
        for idx, (z, cam) in enumerate((("Z2", "CAM-01"), ("Z4", "CAM-03"), ("Z5", "CAM-04"))):
            t_in = t0 + timedelta(seconds=400 + idx * 100)
            assert method2_engine.validate_and_activate_zone_entry(db, zone_id=z, camera_id=cam, batch_id="BATCH-010", basket_id="BASKET-012", entry_at=t_in)["accepted"]
            res = method2_engine.confirm_zone_exit(db, zone_id=z, batch_id="BATCH-010", basket_id="BASKET-012", exit_at=t_in + timedelta(seconds=50))
        assert res["batch_completed"] is True


def test_duplicate_timeout_prevented_and_z6_z7_optional(isolated_db):
    t0 = datetime(2027, 1, 2, 10, 0, 0)
    with session_scope() as db:
        p = method2_engine.register_z1_first_basket(db, "CAM-01", "dup:1", entry_at=t0)
        method2_engine.handle_z1_timeouts(db, timeout_seconds=60, now=t0 + timedelta(seconds=120))
        method2_engine.handle_z1_timeouts(db, timeout_seconds=60, now=t0 + timedelta(seconds=240))
        assert db.query(Method2ExceptionEvent).filter_by(exception_type="Z1_SECOND_BASKET_TIMEOUT", temp_track_id="dup:1").count() == 1
        assert db.get(Method2Z1PendingBasket, p.id).linked_batch_id is None

        # Explicit Z6 -> Z7 route supported cleanly
        method2_engine.register_z1_first_basket(db, "CAM-01", "w1", entry_at=t0)
        method2_engine.confirm_z1_pair_and_create_batch(
            db, first_temp_track_id="w1", second_temp_track_id="w2",
            batch_id="BATCH-Z67", basket1_id="BASKET-Z67-1", basket2_id="BASKET-Z67-2",
            route_1=["Z1", "Z3", "Z6", "Z7"], route_2=["Z1", "Z2", "Z6", "Z7"],
            second_entry_at=t0 + timedelta(seconds=5),
        )
        z6_q = list(db.scalars(select(Method2ZoneQueueItem).where(Method2ZoneQueueItem.zone_id == "Z6", Method2ZoneQueueItem.batch_id == "BATCH-Z67")))
        assert len(z6_q) == 2
        z4_q = list(db.scalars(select(Method2ZoneQueueItem).where(Method2ZoneQueueItem.zone_id == "Z4", Method2ZoneQueueItem.batch_id == "BATCH-Z67")))
        assert len(z4_q) == 0


def test_restart_recovery_persists_pending_and_active_occupancy(tmp_path):
    db_file = tmp_path / "m2_recovery.db"
    url = f"sqlite:///{db_file}"
    init_db(url)
    t0 = datetime(2027, 1, 2, 10, 0, 0)
    with session_scope() as db:
        method2_engine.register_z1_first_basket(db, "CAM-01", "rec:pending", entry_at=t0)
        method2_engine.register_z1_first_basket(db, "CAM-01", "rec:1", entry_at=t0)
        method2_engine.confirm_z1_pair_and_create_batch(
            db, first_temp_track_id="rec:1", second_temp_track_id="rec:2",
            batch_id="BATCH-REC", basket1_id="BASKET-R1", basket2_id="BASKET-R2",
            second_entry_at=t0 + timedelta(seconds=5),
        )
        method2_engine.validate_and_activate_zone_entry(db, zone_id="Z3", camera_id="CAM-02", batch_id="BATCH-REC", basket_id="BASKET-R1", entry_at=t0 + timedelta(seconds=10))

    # Simulate backend restart
    init_db(url)
    with session_scope() as db:
        snap = method2_engine.get_method2_dashboard_snapshot(db)
        assert any(p["temp_track_id"] == "rec:pending" for p in snap["vip_tank"]["waiting_baskets"])
        z3 = next(z for z in snap["zones"] if z["zone_id"] == "Z3")
        assert len(z3["active"]) == 1
        assert z3["active"][0]["basket_id"] == "BASKET-R1"


def test_concurrent_z4_entry_allows_only_one_active(tmp_path):
    """Uses a temp file-backed SQLite DB so both worker threads share the exact same DB & tables
    (plain sqlite:///:memory: gives each new thread connection its own empty database)."""
    import threading

    db_file = tmp_path / "m2_concurrent_z4.db"
    init_db(f"sqlite:///{db_file}")

    t0 = datetime(2027, 1, 2, 10, 0, 0)
    with session_scope() as db:
        method2_engine.register_z1_first_basket(db, "CAM-01", "c1", entry_at=t0)
        method2_engine.confirm_z1_pair_and_create_batch(
            db, first_temp_track_id="c1", second_temp_track_id="c2",
            batch_id="BATCH-CONC", basket1_id="BASKET-C1", basket2_id="BASKET-C2",
            second_entry_at=t0 + timedelta(seconds=5),
        )
        # Complete Z3 for C1 and Z2 for C2
        method2_engine.validate_and_activate_zone_entry(db, zone_id="Z3", camera_id="CAM-02", batch_id="BATCH-CONC", basket_id="BASKET-C1", entry_at=t0 + timedelta(seconds=10))
        method2_engine.confirm_zone_exit(db, zone_id="Z3", batch_id="BATCH-CONC", basket_id="BASKET-C1", exit_at=t0 + timedelta(seconds=20))
        method2_engine.validate_and_activate_zone_entry(db, zone_id="Z2", camera_id="CAM-01", batch_id="BATCH-CONC", basket_id="BASKET-C2", entry_at=t0 + timedelta(seconds=10))
        method2_engine.confirm_zone_exit(db, zone_id="Z2", batch_id="BATCH-CONC", basket_id="BASKET-C2", exit_at=t0 + timedelta(seconds=20))

    barrier = threading.Barrier(2)
    results = []
    errors = []

    def try_enter(bid):
        barrier.wait()
        try:
            with session_scope() as db:
                results.append(method2_engine.validate_and_activate_zone_entry(
                    db, zone_id="Z4", camera_id="CAM-03", batch_id="BATCH-CONC", basket_id=bid, entry_at=t0 + timedelta(seconds=30),
                ))
        except Exception as exc:
            errors.append(exc)

    t1 = threading.Thread(target=try_enter, args=("BASKET-C1",))
    t2 = threading.Thread(target=try_enter, args=("BASKET-C2",))
    t1.start(); t2.start(); t1.join(); t2.join()
    assert errors == [], f"Unexpected thread errors: {errors}"
    accepted = [r for r in results if r["accepted"]]
    waiting = [r for r in results if not r["accepted"] and r["status"] == "WAITING"]
    assert len(accepted) == 1
    assert len(waiting) == 1
    with session_scope() as db:
        active_z4 = list(db.scalars(select(Method2ZoneQueueItem).where(
            Method2ZoneQueueItem.zone_id == "Z4",
            Method2ZoneQueueItem.queue_state == "PROCESSING",
        )))
        assert len(active_z4) == 1
