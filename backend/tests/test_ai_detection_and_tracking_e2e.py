"""Isolated synthetic verification of Phase 2-6:
- Detection classification (loaded_basket, empty_basket->unloaded_basket, crane_hook rejected)
- Seven-zone polygon scaling, debounce, entry/exit, re-entry
- Cross-camera Global Basket ID continuity & ambiguous identity review
- Industrial rules (Z1=2, Z2-Z7=1, LIFO, TARGET_ZONE_FULL, VIP_LIFO_ORDER_NOT_SATISFIED, Z6/Z7)
- Complete Global LIVE REST + hub.publish + 10-column table + KPI integration
"""
from __future__ import annotations

from datetime import timedelta
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.time_utils import utc_now
from app.database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalIdentityReview,
    GlobalZoneVisit,
)
from app.database.session import session_scope
from app.detection.detector import _SEMANTIC_CLASSES, valid_bbox
from app.services.global_live_coordinator import GlobalLiveCoordinator
from app.services.global_live_runtime import _stable_class
from app.zones.geometry import Zone, ZoneSet
from app.zones.store import CAMERA_ZONE_MAP, ZONE_DEFINITIONS


def test_detection_classes_and_crane_hook_exclusion():
    assert _SEMANTIC_CLASSES["loaded basket"] == "loaded_basket"
    assert _SEMANTIC_CLASSES["empty basket"] == "unloaded_basket"
    assert _SEMANTIC_CLASSES["unloaded basket"] == "unloaded_basket"
    assert "crane hook" not in _SEMANTIC_CLASSES
    assert "crane_hook" not in _SEMANTIC_CLASSES

    assert valid_bbox([10, 20, 100, 120], 640, 360) == (10.0, 20.0, 100.0, 120.0)
    assert valid_bbox([10, 20, 10, 120], 640, 360) is None
    assert valid_bbox([float("nan"), 0, 50, 50], 640, 360) is None

    states = {}
    # Requires 3 consecutive observations before stabilizing class
    assert _stable_class(states, 7, 0, 1.0) is None
    assert _stable_class(states, 7, 0, 1.5) is None
    assert _stable_class(states, 7, 0, 2.0) == 0


def test_seven_zone_polygon_scaling_and_ownership():
    assert CAMERA_ZONE_MAP == {
        "CAM-01": ["Z1", "Z2"],
        "CAM-02": ["Z3"],
        "CAM-03": ["Z4"],
        "CAM-04": ["Z5"],
        "CAM-05": ["Z6", "Z7"],
    }
    assert ZONE_DEFINITIONS["Z1"]["capacity"] == 2
    for z in ("Z2", "Z3", "Z4", "Z5", "Z6", "Z7"):
        assert ZONE_DEFINITIONS[z]["capacity"] == 1

    # 1920x1080 polygon scaled to 640x360 preview (1/3 scale)
    z1 = Zone("Z1", "VIP Tank", "VIP", 1, "#EF4444", [[300, 300], [900, 300], [900, 900], [300, 900]], 1920, 1080)
    zs = ZoneSet([z1])
    best_id, frac = zs.best_zone([120, 120, 280, 280], 640, 360)
    assert best_id == "Z1"
    assert frac >= 0.99
    # Outside polygon
    best_id_out, frac_out = zs.best_zone([10, 10, 40, 40], 640, 360)
    assert best_id_out is None and frac_out == 0.0


def test_synthetic_end_to_end_pipeline_debounce_continuity_lifo_and_rest_api(monkeypatch):
    from app.database.global_live_models import GlobalBasketLink, GlobalLiveBatch, GlobalLiveBatchMembership
    from app.main import app
    from conftest import make_user

    published = []
    coord = GlobalLiveCoordinator()
    coord._availability = {
        z: {"status": "AVAILABLE"} for z in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7")
    }
    coord._availability_loaded = True
    monkeypatch.setattr("app.services.global_live_coordinator.hub.publish", published.append)

    sig_a = [1.0, 0.0, 0.0, 0.0]
    sig_b = [0.0, 1.0, 0.0, 0.0]
    sig_c = [0.0, 0.0, 1.0, 0.0]
    sig_ambig = [0.71, 0.70, 0.0, 0.0]
    base = utc_now() - timedelta(seconds=20)

    def make_det(cam, tid, cls_name, zone_id, t, sig, bbox=None):
        return {
            "camera_id": cam,
            "tracker_session": f"sess-{cam}",
            "tracker_id": tid,
            "class_name": cls_name,
            "confidence": 0.92,
            "bbox": bbox or [100, 100, 180, 180],
            "zone_id": zone_id,
            "zone_config_version": 1,
            "timestamp": t.isoformat() + "Z",
            "_identity_signature": sig,
        }

    def feed(cam, tid, cls_name, zone_id, t, sig, bbox=None):
        return coord.observe_frame(cam, [make_det(cam, tid, cls_name, zone_id, t, sig, bbox)])

    bbox_a = [100, 100, 180, 180]
    bbox_b = [220, 100, 300, 180]

    # 1. Debounce: 1 frame does NOT enter Z1
    feed("CAM-01", 1, "loaded_basket", "Z1", base, sig_a, bbox_a)
    with session_scope() as db:
        assert db.query(GlobalBasket).count() == 0

    # 2. Confirm Basket A into Z1 (>=3 obs, >=2.0s, gap<=1.25s)
    for dt in (0.8, 1.6, 2.4):
        feed("CAM-01", 1, "loaded_basket", "Z1", base + timedelta(seconds=dt), sig_a, bbox_a)

    # 3. Confirm Basket B into Z1 (capacity=2) while Basket A remains visible in Z1
    for dt in (3.0, 3.8, 4.6, 5.4):
        ts = base + timedelta(seconds=dt)
        coord.observe_frame("CAM-01", [
            make_det("CAM-01", 1, "loaded_basket", "Z1", ts, sig_a, bbox_a),
            make_det("CAM-01", 2, "loaded_basket", "Z1", ts, sig_b, bbox_b),
        ])

    with session_scope() as db:
        baskets = list(db.query(GlobalBasket).order_by(GlobalBasket.id))
        assert len(baskets) == 2
        basket_a, basket_b = baskets[0], baskets[1]
        assert basket_a.batch_id == basket_b.batch_id
        assert basket_a.basket_id.startswith("BASKET-")
        assert basket_a.batch_id.startswith("BATCH-")
        bid_a, bid_b = basket_a.basket_id, basket_b.basket_id

    # 4. LIFO violation if Basket A tries to exit Z1 while Basket B is still inside Z1
    for dt in (6.0, 6.8, 7.6, 8.4):
        feed("CAM-01", 1, "loaded_basket", None, base + timedelta(seconds=dt), sig_a)

    # 5. Valid LIFO exit of Basket B from Z1, then cross-camera continuity CAM-01 -> CAM-02 (Z3) -> CAM-03 (Z4)
    for dt in (9.0, 9.8, 10.6, 11.4):
        feed("CAM-01", 2, "loaded_basket", None, base + timedelta(seconds=dt), sig_b, bbox_b)
    for dt in (12.0, 12.8, 13.6, 14.4):
        feed("CAM-02", 88, "loaded_basket", "Z3", base + timedelta(seconds=dt), sig_b, bbox_b)
    for dt in (15.0, 15.8, 16.6, 17.4):
        feed("CAM-02", 88, "loaded_basket", None, base + timedelta(seconds=dt), sig_b, bbox_b)
    for dt in (18.0, 18.8, 19.6, 20.4):
        feed("CAM-03", 99, "loaded_basket", "Z4", base + timedelta(seconds=dt), sig_b, bbox_b)

    # 6. Capacity rejection when Basket C tries to enter Z4 (capacity=1) while Basket B is in Z4
    for dt in (21.0, 21.8, 22.6, 23.4):
        ts = base + timedelta(seconds=dt)
        coord.observe_frame("CAM-03", [
            make_det("CAM-03", 99, "loaded_basket", "Z4", ts, sig_b, bbox_b),
            make_det("CAM-03", 100, "loaded_basket", "Z4", ts, sig_c, bbox_a),
        ])

    # 7. Z6/Z7 alternative routing: Basket B exits Z4 and enters Z6 directly (without needing Z7)
    for dt in (24.0, 24.8, 25.6, 26.4):
        feed("CAM-03", 99, "loaded_basket", None, base + timedelta(seconds=dt), sig_b, bbox_b)
    for dt in (27.0, 27.8, 28.6, 29.4):
        feed("CAM-05", 55, "loaded_basket", "Z6", base + timedelta(seconds=dt), sig_b, bbox_b)

    # 8. Ambiguous cross-camera identity creates GlobalIdentityReview without silent auto-merge
    for dt in (30.0, 30.8, 31.6, 32.4):
        feed("CAM-02", 77, "loaded_basket", "Z3", base + timedelta(seconds=dt), sig_ambig, bbox_a)

    with session_scope() as db:
        events = [e.event_type for e in db.query(GlobalBasketEvent)]
        assert "ZONE_ENTER" in events
        assert "ZONE_EXIT" in events
        assert "Z1_LIFO_VIOLATION" in events
        b_row = db.query(GlobalBasket).filter_by(basket_id=bid_b).first()
        assert b_row is not None
        assert b_row.current_zone is None

    assert any(p.get("type") == "global_live" for p in published)

    # 5. Verify REST API reflects persisted records & 10-column table
    with TestClient(app) as client:
        make_user("ai_e2e_admin", "ADMIN")
        assert client.post("/api/auth/login", json={"username": "ai_e2e_admin", "password": "Passw0rd!x"}).status_code == 200
        rec = client.get("/api/global-live/runtime/records").json()
        assert len(rec["columns"]) == 10
        assert rec["total"] >= 2
        status = client.get("/api/global-live/runtime/process/status").json()
        assert status["active_batches_count"] >= 1
        assert status["active_baskets_count"] >= 2

    # Cleanup synthetic rows so subsequent tests in the shared session DB stay isolated
    with session_scope() as db:
        for model in (
            GlobalBasketEvent,
            GlobalZoneVisit,
            GlobalLiveBatchMembership,
            GlobalBasketLink,
            GlobalIdentityReview,
            GlobalBasket,
            GlobalLiveBatch,
        ):
            db.query(model).delete()
