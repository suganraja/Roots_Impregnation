"""Isolated tests for RCPL Z1 Safe Reconciliation System.

Uses isolated temporary SQLite databases — NEVER touches backend/data/RCPL_FULL.db.
"""
from datetime import datetime, timedelta
import threading

import pytest
from sqlalchemy import select

from app.api.global_live_runtime import _report_status
from app.database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalZoneVisit,
)
from app.database.method2_models import Method2Z1PendingBasket
from app.database.models import AuditLog, User
from app.database.session import init_db, session_scope
from app.services.global_live_coordinator import GlobalLiveCoordinator


def _seed_admin_user(username: str = "admin", role: str = "ADMIN") -> int:
    with session_scope() as db:
        existing = db.scalar(select(User).where(User.username == username))
        if existing is not None:
            return existing.id
        user = User(
            username=username,
            full_name=f"Test {role}",
            password_hash="not-a-real-hash-test-only",
            role=role,
            is_active=True,
        )
        db.add(user)
        db.flush()
        return user.id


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


def _seed_stale_z1_basket(basket_id: str, batch_id: str, tracking_status: str = "IDENTITY_HOLD",
                          *, slot: int = 1, seq: int = 1, age_s: int = 3600,
                          with_lifo: bool = False, signature=None):
    t0 = datetime.utcnow() - timedelta(seconds=age_s)
    with session_scope() as db:
        batch = db.get(GlobalLiveBatch, batch_id)
        if batch is None:
            batch = GlobalLiveBatch(batch_id=batch_id, batch_date=t0.date(), daily_sequence=seq, status="FORMED", created_at=t0)
            db.add(batch)
            db.flush()
        state = {"visited_zones": ["Z1"], "route": ["Z1"], "basket_no": slot}
        if signature is not None:
            state["_identity_signature"] = signature
        if with_lifo:
            state["z1_lifo_violation"] = {"reason": "Slot 1 exited Z1 before slot 2."}
        basket = GlobalBasket(
            basket_id=basket_id,
            batch_id=batch_id,
            current_zone="Z1",
            current_camera_id="CAM-01",
            status="ACTIVE",
            tracking_status=tracking_status,
            confidence=0.90,
            first_seen_at=t0,
            last_seen_at=t0,
            review_required=(tracking_status == "IDENTITY_HOLD"),
            review_reason="Stale test hold" if tracking_status == "IDENTITY_HOLD" else None,
            process_state=state,
        )
        db.add(basket)
        db.flush()
        db.add(GlobalLiveBatchMembership(batch_id=batch_id, global_basket_id=basket.id, slot=slot, joined_at=t0))
        db.add(GlobalZoneVisit(global_basket_id=basket.id, camera_id="CAM-01", zone_id="Z1", visit_no=1, entry_at=t0))
        db.add(GlobalBasketLink(
            global_basket_id=basket.id, camera_id="CAM-01", local_track_id=f"old:{basket_id}",
            link_generation=1, confidence=0.9, link_status="CONFIRMED", first_seen_at=t0, last_seen_at=t0,
        ))
        return basket.id, t0


@pytest.fixture()
def isolated_env(tmp_path):
    db_file = tmp_path / "z1_reconcile.db"
    init_db(f"sqlite:///{db_file}")
    return GlobalLiveCoordinator()


def test_stale_identity_hold_blocks_new_z1_basket(isolated_env):
    _seed_stale_z1_basket("RCPL-STALE-1", "BATCH-STALE-1", "IDENTITY_HOLD")
    t_now = datetime.utcnow()
    for step in range(4):
        isolated_env.observe_frame("CAM-01", [_det(1, "Z1", t_now + timedelta(seconds=step), [10, 10, 100, 100])])
    with session_scope() as db:
        assert db.query(GlobalIdentityReview).filter_by(status="PENDING").count() == 1
        assert db.query(Method2Z1PendingBasket).count() == 0


def test_two_stale_held_baskets_block_z1_capacity_full(isolated_env):
    _seed_stale_z1_basket("RCPL-STALE-A", "BATCH-STALE-AB", "IDENTITY_HOLD", slot=1, signature=[1.0, 0.0, 0.0])
    _seed_stale_z1_basket("RCPL-STALE-B", "BATCH-STALE-AB", "LIFO_HOLD", slot=2, with_lifo=True, signature=[1.0, 0.0, 0.0])
    t_now = datetime.utcnow()
    det = _det(2, "Z1", t_now, [10, 10, 100, 100])
    det["_identity_signature"] = [0.0, 1.0, 0.0]
    for step in range(4):
        d = dict(det, timestamp=(t_now + timedelta(seconds=step)).isoformat())
        isolated_env.observe_frame("CAM-01", [d])
    with session_scope() as db:
        assert db.query(GlobalBasketEvent).filter_by(event_type="TARGET_ZONE_FULL").count() >= 1
        assert db.query(Method2Z1PendingBasket).count() == 0


def test_reject_identity_review_does_not_clear_active_z1_occupancy(isolated_env):
    _seed_stale_z1_basket("RCPL-REV-1", "BATCH-REV-1", "IDENTITY_HOLD")
    with session_scope() as db:
        rev = GlobalIdentityReview(
            review_key="k:rev1", review_type="AMBIGUOUS_IDENTITY", status="PENDING",
            candidate_basket_ids=["RCPL-REV-1"], reason="Test", created_at=datetime.utcnow(),
        )
        db.add(rev)
        db.flush()
        rev_id = rev.id
    isolated_env.resolve_review(rev_id, None, False)
    with session_scope() as db:
        b = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == "RCPL-REV-1"))
        assert b.status == "ACTIVE"
        assert b.current_zone == "Z1"
        assert b.tracking_status == "IDENTITY_HOLD" or b.tracking_status == "TRACKING"


def test_lifo_hold_cannot_be_confirmed_or_forged_as_exit(isolated_env):
    admin_id = _seed_admin_user("admin", "ADMIN")
    _seed_stale_z1_basket("RCPL-LIFO-1", "BATCH-LIFO-1", "LIFO_HOLD", with_lifo=True)
    with session_scope() as db:
        rev = GlobalIdentityReview(
            review_key="k:lifo1", review_type="AMBIGUOUS_IDENTITY", status="PENDING",
            candidate_basket_ids=["RCPL-LIFO-1"], reason="LIFO test", created_at=datetime.utcnow(),
            evidence={"camera_id": "CAM-01", "tracker": "cam1:9", "zone_id": "Z1"},
        )
        db.add(rev)
        db.flush()
        rev_id = rev.id
    with pytest.raises(ValueError, match="LIFO"):
        isolated_env.resolve_review(rev_id, "RCPL-LIFO-1", True)

    res = isolated_env.reconcile_basket_absent(
        "RCPL-LIFO-1", "Z1", reason="Physically checked VIP tank Z1; basket absent.",
        physical_verification=True, acknowledge_no_auto_exit=True, admin_username="admin", admin_id=admin_id,
    )
    assert res["status"] == "RECONCILED_ABSENT"
    with session_scope() as db:
        b = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == "RCPL-LIFO-1"))
        assert b.process_state.get("z1_lifo_violation") is not None
        assert db.query(GlobalBasketEvent).filter_by(global_basket_id=b.id, event_type="ZONE_EXIT").count() == 0
        assert db.query(GlobalBasketEvent).filter_by(global_basket_id=b.id, event_type="MANUAL_RECONCILED_ABSENT").count() == 1
        audit = db.scalar(select(AuditLog).where(AuditLog.action == "Z1_BASKET_RECONCILED_ABSENT", AuditLog.resource_id == "RCPL-LIFO-1"))
        assert audit is not None and audit.actor_user_id == admin_id


def test_verified_manual_reconciliation_releases_z1_and_preserves_history(isolated_env):
    super_id = _seed_admin_user("superadmin", "SUPER_ADMIN")
    b_pk, _ = _seed_stale_z1_basket("RCPL-REC-1", "BATCH-REC-1", "IDENTITY_HOLD")
    res = isolated_env.reconcile_basket_absent(
        "RCPL-REC-1", "Z1", reason="Physically verified Z1 empty after power cycle.",
        physical_verification=True, acknowledge_no_auto_exit=True, admin_username="superadmin", admin_id=super_id,
    )
    assert res["status"] == "RECONCILED_ABSENT"
    with session_scope() as db:
        b = db.get(GlobalBasket, b_pk)
        assert b is not None
        assert b.status == "RECONCILED_ABSENT"
        assert b.current_zone is None
        assert b.completed_at is None
        assert db.query(GlobalLiveBatchMembership).filter_by(global_basket_id=b_pk).count() == 1
        visit = db.scalar(select(GlobalZoneVisit).where(GlobalZoneVisit.global_basket_id == b_pk))
        assert visit is not None and visit.exit_at is None
        assert db.query(GlobalBasketEvent).filter_by(global_basket_id=b_pk, event_type="MANUAL_RECONCILED_ABSENT").count() == 1
        assert db.query(GlobalBasketEvent).filter_by(global_basket_id=b_pk, event_type="ZONE_EXIT").count() == 0
        audit = db.scalar(select(AuditLog).where(AuditLog.action == "Z1_BASKET_RECONCILED_ABSENT", AuditLog.resource_id == "RCPL-REC-1"))
        assert audit is not None and audit.actor_user_id == super_id


def test_unverified_reconciliation_rejected(isolated_env):
    _seed_stale_z1_basket("RCPL-UNV-1", "BATCH-UNV-1", "IDENTITY_HOLD", age_s=3600)
    with pytest.raises(ValueError, match="physical_verification"):
        isolated_env.reconcile_basket_absent(
            "RCPL-UNV-1", "Z1", reason="Checked visually from control room.",
            physical_verification=False, acknowledge_no_auto_exit=True, admin_username="admin",
        )
    with pytest.raises(ValueError, match="acknowledge_no_auto_exit"):
        isolated_env.reconcile_basket_absent(
            "RCPL-UNV-1", "Z1", reason="Checked visually from control room.",
            physical_verification=True, acknowledge_no_auto_exit=False, admin_username="admin",
        )
    with pytest.raises(ValueError, match="15 characters"):
        isolated_env.reconcile_basket_absent(
            "RCPL-UNV-1", "Z1", reason="too short",
            physical_verification=True, acknowledge_no_auto_exit=True, admin_username="admin",
        )
    # Recently visible live basket must be rejected
    _seed_stale_z1_basket("RCPL-LIVE-1", "BATCH-LIVE-1", "IDENTITY_HOLD", seq=2, age_s=1)
    with pytest.raises(RuntimeError, match="live in camera view"):
        isolated_env.reconcile_basket_absent(
            "RCPL-LIVE-1", "Z1", reason="Attempting to close live basket incorrectly.",
            physical_verification=True, acknowledge_no_auto_exit=True, admin_username="admin",
        )


def test_new_z1_basket_registers_after_safe_reconciliation(isolated_env):
    _seed_stale_z1_basket("RCPL-OLD-1", "BATCH-OLD-1", "IDENTITY_HOLD")
    isolated_env.reconcile_basket_absent(
        "RCPL-OLD-1", "Z1", reason="Physically verified old basket removed from Z1.",
        physical_verification=True, acknowledge_no_auto_exit=True, admin_username="admin",
    )
    t_now = datetime.utcnow()
    for step in range(4):
        isolated_env.observe_frame("CAM-01", [_det(10, "Z1", t_now + timedelta(seconds=step), [10, 10, 100, 100])])
    with session_scope() as db:
        assert db.query(Method2Z1PendingBasket).count() == 1
        pend = db.scalar(select(Method2Z1PendingBasket))
        assert pend.status == "WAITING_FOR_SECOND_BASKET"
        assert pend.linked_batch_id is None


def test_reconciliation_rolls_back_atomically_on_audit_failure(isolated_env, monkeypatch):
    b_pk, _ = _seed_stale_z1_basket("RCPL-RB-1", "BATCH-RB-1", "IDENTITY_HOLD")

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated event insert failure")

    monkeypatch.setattr(isolated_env, "_insert_event", _boom)
    with pytest.raises(RuntimeError, match="Simulated event insert failure"):
        isolated_env.reconcile_basket_absent(
            "RCPL-RB-1", "Z1", reason="Physically checked tank; rollback test case.",
            physical_verification=True, acknowledge_no_auto_exit=True, admin_username="admin",
        )
    with session_scope() as db:
        b = db.get(GlobalBasket, b_pk)
        assert b.status == "ACTIVE"
        assert b.current_zone == "Z1"
        assert b.tracking_status == "IDENTITY_HOLD"
        assert db.query(AuditLog).filter_by(resource_id="RCPL-RB-1").count() == 0


def test_reconciled_absent_not_counted_as_completed_or_batch_complete(isolated_env):
    b1_pk, _ = _seed_stale_z1_basket("RCPL-KPI-1", "BATCH-KPI-1", "IDENTITY_HOLD", slot=1)
    _seed_stale_z1_basket("RCPL-KPI-2", "BATCH-KPI-1", "IDENTITY_HOLD", slot=2)
    isolated_env.reconcile_basket_absent(
        "RCPL-KPI-1", "Z1", reason="Physically verified basket 1 absent from Z1.",
        physical_verification=True, acknowledge_no_auto_exit=True, admin_username="admin",
    )
    with session_scope() as db:
        b1 = db.get(GlobalBasket, b1_pk)
        visits = list(db.scalars(select(GlobalZoneVisit).where(GlobalZoneVisit.global_basket_id == b1_pk)))
        assert _report_status(b1, b1.process_state or {}, visits) != "COMPLETED"
        batch = db.get(GlobalLiveBatch, "BATCH-KPI-1")
        assert batch.status != "COMPLETED"


def test_reconciliation_does_not_modify_other_baskets_pending_review(isolated_env):
    _seed_stale_z1_basket("RCPL-R1", "BATCH-R12", "IDENTITY_HOLD", slot=1)
    _seed_stale_z1_basket("RCPL-R2", "BATCH-R12", "IDENTITY_HOLD", slot=2)
    with session_scope() as db:
        sole_rev = GlobalIdentityReview(
            review_key="k:sole", review_type="AMBIGUOUS_IDENTITY", status="PENDING",
            candidate_basket_ids=["RCPL-R1"], reason="Sole", created_at=datetime.utcnow(),
        )
        shared_rev = GlobalIdentityReview(
            review_key="k:shared", review_type="AMBIGUOUS_IDENTITY", status="PENDING",
            candidate_basket_ids=["RCPL-R1", "RCPL-R2"], reason="Shared", created_at=datetime.utcnow(),
        )
        db.add_all([sole_rev, shared_rev])
        db.flush()
        sole_id, shared_id = sole_rev.id, shared_rev.id
    isolated_env.reconcile_basket_absent(
        "RCPL-R1", "Z1", reason="Physically checked tank; only RCPL-R1 absent.",
        physical_verification=True, acknowledge_no_auto_exit=True, admin_username="admin",
    )
    with session_scope() as db:
        assert db.get(GlobalIdentityReview, sole_id).status == "REJECTED"
        assert db.get(GlobalIdentityReview, shared_id).status == "PENDING"


def test_repeated_reconciliation_safely_rejected(isolated_env):
    _seed_stale_z1_basket("RCPL-REP-1", "BATCH-REP-1", "IDENTITY_HOLD")
    isolated_env.reconcile_basket_absent(
        "RCPL-REP-1", "Z1", reason="Physically verified basket absent first time.",
        physical_verification=True, acknowledge_no_auto_exit=True, admin_username="admin",
    )
    with pytest.raises(RuntimeError, match="not ACTIVE"):
        isolated_env.reconcile_basket_absent(
            "RCPL-REP-1", "Z1", reason="Attempting duplicate reconciliation second time.",
            physical_verification=True, acknowledge_no_auto_exit=True, admin_username="admin",
        )


def test_concurrent_reconciliation_and_camera_observation(isolated_env):
    _seed_stale_z1_basket("RCPL-CONC-1", "BATCH-CONC-1", "IDENTITY_HOLD")
    errors = []
    def do_reconcile():
        try:
            isolated_env.reconcile_basket_absent(
                "RCPL-CONC-1", "Z1", reason="Concurrent reconciliation test verified absent.",
                physical_verification=True, acknowledge_no_auto_exit=True, admin_username="admin",
            )
        except Exception as exc:
            errors.append(exc)
    def do_observe():
        try:
            t_now = datetime.utcnow()
            for step in range(4):
                isolated_env.observe_frame("CAM-01", [_det(55, "Z1", t_now + timedelta(seconds=step), [10, 10, 100, 100])])
        except Exception as exc:
            errors.append(exc)
    t1 = threading.Thread(target=do_reconcile)
    t2 = threading.Thread(target=do_observe)
    t1.start(); t2.start(); t1.join(); t2.join()
    assert errors == []
    with session_scope() as db:
        b = db.scalar(select(GlobalBasket).where(GlobalBasket.basket_id == "RCPL-CONC-1"))
        assert b.status == "RECONCILED_ABSENT"
        assert db.query(GlobalLiveBatch).filter_by(batch_id="BATCH-CONC-1").count() == 1


def test_reconciling_both_stale_z1_baskets_closes_shared_review_and_unblocks_method2_pair(isolated_env):
    """Mirrors the confirmed production state: 1 LIFO_HOLD + 1 IDENTITY_HOLD + shared pending review."""
    admin_id = _seed_admin_user("plant_admin", "ADMIN")
    _seed_stale_z1_basket("RCPL-P-0002", "BATCH-P-1", "LIFO_HOLD", slot=1, with_lifo=True)
    _seed_stale_z1_basket("RCPL-P-0003", "BATCH-P-1", "IDENTITY_HOLD", slot=2)
    with session_scope() as db:
        shared = GlobalIdentityReview(
            review_key="k:prod-shared", review_type="AMBIGUOUS_IDENTITY", status="PENDING",
            candidate_basket_ids=["RCPL-P-0002", "RCPL-P-0003"],
            reason="Shared hold review", created_at=datetime.utcnow() - timedelta(days=5),
        )
        db.add(shared)
        db.flush()
        shared_id = shared.id

    # Reconciling ONLY the first basket keeps the shared review PENDING (second is still ACTIVE)
    isolated_env.reconcile_basket_absent(
        "RCPL-P-0002", "Z1", reason="Physically verified BASKET-0002 absent from Z1.",
        physical_verification=True, acknowledge_no_auto_exit=True, admin_username="plant_admin", admin_id=admin_id,
    )
    with session_scope() as db:
        assert db.get(GlobalIdentityReview, shared_id).status == "PENDING"

    # Reconciling the second basket closes the shared review because ALL candidates are RECONCILED_ABSENT
    isolated_env.reconcile_basket_absent(
        "RCPL-P-0003", "Z1", reason="Physically verified BASKET-0003 absent from Z1.",
        physical_verification=True, acknowledge_no_auto_exit=True, admin_username="plant_admin", admin_id=admin_id,
    )
    with session_scope() as db:
        rev = db.get(GlobalIdentityReview, shared_id)
        assert rev.status == "REJECTED"
        assert rev.resolution.get("all_candidates_reconciled") is True

    # Now a new physical pair registers cleanly via Method 2 (1 pending -> 1 Batch + 2 permanent Baskets)
    t_now = datetime.utcnow()
    for step in range(4):
        isolated_env.observe_frame("CAM-01", [_det(10, "Z1", t_now + timedelta(seconds=step), [10, 10, 100, 100])])
    with session_scope() as db:
        pend = list(db.scalars(select(Method2Z1PendingBasket)))
        assert len(pend) == 1 and pend[0].status == "WAITING_FOR_SECOND_BASKET"
        assert db.query(GlobalLiveBatch).filter(GlobalLiveBatch.batch_id != "BATCH-P-1").count() == 0

    t2 = t_now + timedelta(seconds=10)
    for step in range(4):
        ts = t2 + timedelta(seconds=step)
        isolated_env.observe_frame("CAM-01", [
            _det(10, "Z1", ts, [10, 10, 100, 100]),
            _det(11, "Z1", ts, [300, 300, 420, 420]),
        ])
    with session_scope() as db:
        new_batches = list(db.scalars(select(GlobalLiveBatch).where(GlobalLiveBatch.batch_id != "BATCH-P-1")))
        assert len(new_batches) == 1
        assert db.query(GlobalLiveBatchMembership).filter_by(batch_id=new_batches[0].batch_id).count() == 2
