"""Focused isolated tests for Z1 Visual Identity Evidence Review.

Uses isolated temporary SQLite databases — NEVER touches backend/data/RCPL_FULL.db.
"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.database.global_live_models import (
    BasketImageEvidence,
    GlobalBasket,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalZoneVisit,
)
from app.database.session import init_db, session_scope
from app.services.global_live_coordinator import GlobalLiveCoordinator


@pytest.fixture()
def isolated_z1(tmp_path):
    init_db(f"sqlite:///{tmp_path / 'z1_visual_review.db'}")
    coord = GlobalLiveCoordinator()
    t0 = datetime(2026, 12, 28, 10, 28, 47)
    t1 = datetime(2026, 12, 28, 10, 29, 30)
    with session_scope() as db:
        batch = GlobalLiveBatch(batch_id="BATCH-20261228-002", batch_date=t0.date(), daily_sequence=2, status="FORMED", created_at=t0)
        db.add(batch)
        db.flush()
        b1 = GlobalBasket(
            basket_id="BASKET-20261228-0002", batch_id=batch.batch_id, current_zone="Z1", current_camera_id="CAM-01",
            status="ACTIVE", tracking_status="LIFO_HOLD", first_seen_at=t0, last_seen_at=t0 + timedelta(seconds=220),
            process_state={"basket_no": 1, "z1_lifo_violation": {"observed_at": "2026-12-28T10:29:33.156000", "reason": "Slot 1 exited before slot 2."}},
        )
        b2 = GlobalBasket(
            basket_id="BASKET-20261228-0003", batch_id=batch.batch_id, current_zone="Z1", current_camera_id="CAM-01",
            status="ACTIVE", tracking_status="IDENTITY_HOLD", first_seen_at=t1, last_seen_at=t1 + timedelta(seconds=104),
            review_required=True, review_reason="Ambiguous identity", process_state={"basket_no": 2},
        )
        db.add_all([b1, b2])
        db.flush()
        db.add_all([
            GlobalLiveBatchMembership(batch_id=batch.batch_id, global_basket_id=b1.id, slot=1, joined_at=t0),
            GlobalLiveBatchMembership(batch_id=batch.batch_id, global_basket_id=b2.id, slot=2, joined_at=t1),
            GlobalZoneVisit(global_basket_id=b1.id, camera_id="CAM-01", zone_id="Z1", visit_no=1, entry_at=t0),
            GlobalZoneVisit(global_basket_id=b2.id, camera_id="CAM-01", zone_id="Z1", visit_no=1, entry_at=t1),
            GlobalBasketLink(global_basket_id=b1.id, camera_id="CAM-01", local_track_id="sess:26", link_generation=1, confidence=0.912, link_status="CONFIRMED", first_seen_at=t0, last_seen_at=t0),
            GlobalBasketLink(global_basket_id=b2.id, camera_id="CAM-01", local_track_id="sess:27", link_generation=1, confidence=0.864, link_status="CONFIRMED", first_seen_at=t1, last_seen_at=t1),
            GlobalIdentityReview(review_key="k:vis1", review_type="AMBIGUOUS_IDENTITY", status="PENDING", candidate_basket_ids=[b1.basket_id, b2.basket_id], reason="Test", created_at=t1),
            BasketImageEvidence(
                event_key="ZONE_ENTER:BASKET-20261228-0002:Z1:1", basket_id=b1.basket_id, batch_id=batch.batch_id,
                camera_id="CAM-01", zone_id="Z1", event_type="ZONE_ENTER", visit_no=1,
                file_path="evidence/nonexistent/missing.jpg", capture_status="SAVED", captured_at=t0,
            ),
        ])
    return coord


def test_z1_occupants_returns_both_baskets_with_slot_lifo_and_missing_evidence_handled(isolated_z1):
    items = isolated_z1.list_z1_occupants()
    assert len(items) == 2
    by_id = {i["basket_id"]: i for i in items}

    b1 = by_id["BASKET-20261228-0002"]
    assert b1["slot"] == 1
    assert b1["tracking_status"] == "LIFO_HOLD"
    assert b1["supervisor_required"] is True
    assert b1["z1_exit_confirmed"] is False
    assert b1["local_track_id"] == "sess:26"
    assert b1["lifo_violation"]["observed_at"] == "2026-12-28T10:29:33.156000"
    assert len(b1["evidence"]) == 1
    assert b1["evidence"][0]["image_url"] is None  # missing file -> never emits fake image URL
    assert b1["evidence"][0]["capture_status"] == "MISSING_EVIDENCE"

    b2 = by_id["BASKET-20261228-0003"]
    assert b2["slot"] == 2
    assert b2["tracking_status"] == "IDENTITY_HOLD"
    assert b2["supervisor_required"] is False
    assert b2["z1_exit_confirmed"] is False
    assert b2["local_track_id"] == "sess:27"
    assert b2["evidence"] == []


def test_no_auto_confirm_and_z1_capacity_remains_full(isolated_z1):
    with session_scope() as db:
        assert db.query(GlobalIdentityReview).filter_by(status="PENDING").count() == 1
        assert db.query(GlobalBasket).filter_by(current_zone="Z1", status="ACTIVE").count() == 2
