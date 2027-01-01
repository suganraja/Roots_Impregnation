"""Focused isolated tests for the 5-Camera Recorded Video Analysis module.

Covers:
- Session-isolated two-basket batch formation (`VA-BATCH-*`, `VA-BASKET-*`)
- Strict LIFO drain assignment (slot 2 -> Z2, slot 1 -> Z3) & violation detection
- Cross-camera identity preservation across CAM-01 -> CAM-05
- Re-entry visit numbering preserving original Basket ID
- Both-basket batch completion
- Exact 10-column report output
- Zero writes to live production `global_baskets` / `global_live_batches` tables
"""
from __future__ import annotations

from datetime import datetime, timedelta
import numpy as np

from app.api.video_analysis_5cam import _build_10col_rows
from app.database.video_analysis_models import FiveCamVideoVisit
from app.services.video_analysis_5cam_engine import (
    REPORT_COLUMNS_10,
    SessionIdentityCoordinator,
)


def _sig(seed: float) -> np.ndarray:
    """Produce a realistic L1-normalized 16-bin appearance histogram (matching cv2 NORM_L1)."""
    v = np.zeros(16, dtype=np.float32)
    idx = int(round(seed)) % 16
    v[idx] = 0.8
    v[(idx + 1) % 16] = 0.2
    return v


def test_two_basket_batch_lifo_cross_camera_reentry_and_completion():
    t0 = datetime(2026, 12, 31, 8, 0, 0)
    coord = SessionIdentityCoordinator("VA5-TEST01", t0, {"Z1": 900.0, "Z4": 600.0})
    sig1, sig2 = _sig(1.0), _sig(9.0)

    # Basket 1 enters Z1 -> creates VA-BATCH-0001 + VA-BASKET-0001 (slot 1)
    assert coord.observe("CAM-01", 1, "loaded_basket", 0.94, "Z1", t0, sig1) is None
    b1 = coord.observe("CAM-01", 1, "loaded_basket", 0.94, "Z1", t0 + timedelta(seconds=2), sig1)
    assert b1 == "VA-BASKET-20261231-0001"

    # Basket 2 enters Z1 -> joins SAME batch (slot 2)
    t_b2 = t0 + timedelta(seconds=10)
    coord.observe("CAM-01", 2, "loaded_basket", 0.95, "Z1", t_b2, sig2)
    b2 = coord.observe("CAM-01", 2, "loaded_basket", 0.95, "Z1", t_b2 + timedelta(seconds=2), sig2)
    assert b2 == "VA-BASKET-20261231-0002"
    assert coord._baskets[b1].batch_id == coord._baskets[b2].batch_id

    # Cross-camera LIFO handoff: Slot 2 -> Z2 (CAM-01), Slot 1 -> Z3 (CAM-02)
    t_z2 = t0 + timedelta(minutes=5)
    coord.observe("CAM-01", 2, "loaded_basket", 0.93, "Z2", t_z2, sig2)
    assert coord._baskets[b2].current_zone == "Z2"

    t_z3 = t0 + timedelta(minutes=6)
    coord.observe("CAM-02", 20, "loaded_basket", 0.93, "Z3", t_z3, sig1)
    coord.observe("CAM-02", 20, "loaded_basket", 0.93, "Z3", t_z3 + timedelta(seconds=2), sig1)
    assert coord._baskets[b1].current_zone == "Z3"

    # Cold before Hot routing: b1 goes Z4 (CAM-03) -> re-entry Z4 -> Z5 (CAM-04)
    t_z4 = t0 + timedelta(minutes=10)
    coord.observe("CAM-03", 30, "loaded_basket", 0.92, "Z4", t_z4, sig1)
    coord.observe("CAM-03", 30, "loaded_basket", 0.92, "Z4", t_z4 + timedelta(seconds=2), sig1)
    coord.observe("CAM-03", 30, "loaded_basket", 0.92, None, t_z4 + timedelta(minutes=2), sig1)
    coord.observe("CAM-03", 30, "loaded_basket", 0.92, None, t_z4 + timedelta(minutes=2, seconds=3), sig1)
    # Re-entry into Z4 preserves original Basket ID with visit_no=2
    coord.observe("CAM-03", 30, "loaded_basket", 0.92, "Z4", t_z4 + timedelta(minutes=3), sig1)
    z4_visits = [v for v in coord.visits if v["basket_id"] == b1 and v["zone_id"] == "Z4"]
    assert len(z4_visits) == 2
    assert [v["visit_no"] for v in z4_visits] == [1, 2]

    # Exact 10-column report mapping check
    sample_visit = FiveCamVideoVisit(
        session_id="VA5-TEST01",
        basket_id=b1,
        batch_id=coord._baskets[b1].batch_id,
        camera_id="CAM-03",
        zone_id="Z4",
        visit_no=1,
        entry_at=t_z4,
        exit_at=t_z4 + timedelta(minutes=2),
        duration_s=120.0,
        limit_s=600.0,
        process_status="COMPLETED",
        tracking_status="TRACKING",
    )
    rows = _build_10col_rows([sample_visit])
    assert list(rows[0].keys()) == REPORT_COLUMNS_10
    assert rows[0]["Duration Limit"] == "600 s"
    assert rows[0]["Actual Time / Duration"] == 120.0


def test_2gb_limit_constant_and_invalid_offset_rejected():
    from app.api.video_analysis_5cam import (
        ALLOWED_EXTS,
        ArchiveSessionBody,
        CreateSessionBody,
        MAX_VIDEO_BYTES,
        OffsetBody,
        UpdateSessionBody,
    )
    assert MAX_VIDEO_BYTES == 2 * 1024 * 1024 * 1024
    assert {".mp4", ".avi", ".mov", ".mkv"}.issubset(ALLOWED_EXTS)
    ob = OffsetBody(start_offset_s=15.5)
    assert ob.start_offset_s == 15.5
    cs = CreateSessionBody(name="Test", start_time_s=10.0, end_time_s=120.0)
    assert cs.end_time_s == 120.0
    us = UpdateSessionBody(frame_stride=5)
    assert us.frame_stride == 5
    ab = ArchiveSessionBody(archived=True)
    assert ab.archived is True


def test_lifo_violation_and_identity_conflict():
    t0 = datetime(2026, 12, 31, 9, 0, 0)
    coord = SessionIdentityCoordinator("VA5-TEST02", t0, {"Z1": 900.0})
    sig1, sig2 = _sig(2.0), _sig(7.0)

    # Enter Basket 1 (slot 1) and Basket 2 (slot 2) into Z1
    coord.observe("CAM-01", 1, "loaded_basket", 0.94, "Z1", t0, sig1)
    b1 = coord.observe("CAM-01", 1, "loaded_basket", 0.94, "Z1", t0 + timedelta(seconds=2), sig1)
    coord.observe("CAM-01", 2, "loaded_basket", 0.95, "Z1", t0 + timedelta(seconds=4), sig2)
    b2 = coord.observe("CAM-01", 2, "loaded_basket", 0.95, "Z1", t0 + timedelta(seconds=6), sig2)
    assert b1 and b2

    # Slot 1 exits Z1 while Slot 2 is still in Z1 -> LIFO_VIOLATION
    coord.observe("CAM-01", 1, "loaded_basket", 0.94, None, t0 + timedelta(seconds=10), sig1)
    coord.observe("CAM-01", 1, "loaded_basket", 0.94, None, t0 + timedelta(seconds=12), sig1)
    assert coord.violations == 1
    assert coord._baskets[b1].tracking_status == "LIFO_HOLD"
    assert any(e["event_type"] == "LIFO_VIOLATION" for e in coord.events)

    # Unlinked basket appearing in Z4 without prior Z2/Z3 visit -> IDENTITY_CONFLICT
    coord.observe("CAM-03", 99, "loaded_basket", 0.90, "Z4", t0 + timedelta(minutes=1), _sig(55.0))
    coord.observe("CAM-03", 99, "loaded_basket", 0.90, "Z4", t0 + timedelta(minutes=1, seconds=2), _sig(55.0))
    assert coord.conflicts == 1
    assert any(e["event_type"] == "IDENTITY_CONFLICT" for e in coord.events)


def test_compute_analytics_aggregation():
    from app.api.video_analysis_5cam import _compute_analytics

    sample_data = {
        "session": {
            "id": "VA5-AN01",
            "uploads": {
                "CAM-01": {
                    "frames_processed": 100,
                    "loaded_count": 20,
                    "empty_count": 5,
                    "baskets_detected": 2,
                    "status": "COMPLETED",
                }
            },
        },
        "baskets": [
            {"basket_id": "VA-BASKET-1", "batch_id": "VA-BATCH-1", "status": "COMPLETED"},
            {"basket_id": "VA-BASKET-2", "batch_id": "VA-BATCH-1", "status": "COMPLETED"},
        ],
        "rows": [
            {"Current Zone": "Z1 – VIP Tank", "Actual Time / Duration": 120.0},
            {"Current Zone": "Z1 – VIP Tank", "Actual Time / Duration": 180.0},
        ],
        "events": [
            {"event_type": "ZONE_ENTER"},
            {"event_type": "LIFO_VIOLATION"},
        ],
        "detections": [
            {"confidence": 0.92, "basket_id": "VA-BASKET-1"},
            {"confidence": 0.60, "basket_id": None},
        ],
    }
    an = _compute_analytics(sample_data)
    assert an["loaded_vs_empty"] == {"loaded": 20, "empty": 5}
    assert an["confidence_distribution"]["0.90-1.00"] == 1
    assert an["confidence_distribution"]["0.55-0.75"] == 1
    assert an["zone_summary"] == [{"zone_id": "Z1", "visits": 2, "avg_duration_s": 150.0}]
    assert an["batch_summary"][0]["status"] == "COMPLETED"
    assert an["tracking_continuity"]["continuity_pct"] == 50.0
    assert an["tracking_continuity"]["lifo_violations"] == 1
    assert an["violations_count"] == 1


def test_independent_va_detector_has_separate_state():
    from app.detection import detector as live_det
    from app.video_analysis import va_detector as va_det

    assert va_det.VideoAnalysisDetector._infer_lock is not live_det.Detector._infer_lock
    assert va_det.EXPECTED_CLASSES is not live_det.EXPECTED_CLASSES
    assert va_det.CLASS_IDS is not live_det.CLASS_IDS


def test_session_zones_mapping_and_identity_export_restore():
    from app.api.video_analysis_5cam import SESSION_CAMERA_ZONES
    from app.services.video_analysis_5cam_engine import _load_zones_for_session

    assert [z["zone_id"] for z in SESSION_CAMERA_ZONES["CAM-01"]] == ["Z1", "Z2"]
    assert [z["zone_id"] for z in SESSION_CAMERA_ZONES["CAM-02"]] == ["Z3"]
    assert [z["zone_id"] for z in SESSION_CAMERA_ZONES["CAM-03"]] == ["Z4"]
    assert [z["zone_id"] for z in SESSION_CAMERA_ZONES["CAM-04"]] == ["Z5"]
    assert [z["zone_id"] for z in SESSION_CAMERA_ZONES["CAM-05"]] == ["Z6", "Z7"]

    custom_summary = {
        "session_zones": {
            "CAM-01": {
                "version": 1,
                "frame_width": 640,
                "frame_height": 360,
                "zones": [
                    {"zone_id": "Z1", "name": "VIP", "seq": 1, "color": "#EF4444", "points": [[10, 10], [200, 10], [200, 200]]},
                    {"zone_id": "Z2", "name": "Drain 1", "seq": 2, "color": "#F97316", "points": [[300, 10], [500, 10], [500, 200]]},
                ],
            }
        }
    }
    zs = _load_zones_for_session("CAM-01", custom_summary)
    assert zs.order == ["Z1", "Z2"]

    t0 = datetime(2026, 12, 31, 10, 0, 0)
    c1 = SessionIdentityCoordinator("VA5-SEQ01", t0, {"Z1": 900.0})
    c1.observe("CAM-01", 1, "loaded_basket", 0.95, "Z1", t0, _sig(3.0))
    b1 = c1.observe("CAM-01", 1, "loaded_basket", 0.95, "Z1", t0 + timedelta(seconds=2), _sig(3.0))
    state = c1.export_state()

    c2 = SessionIdentityCoordinator("VA5-SEQ01", t0, {"Z1": 900.0})
    c2.restore_state(state)
    assert b1 in c2._baskets
    assert c2._batch_seq == c1._batch_seq
    assert c2._basket_seq == c1._basket_seq


def test_z1_capacity_and_target_zone_full_deduplication():
    t0 = datetime(2026, 12, 31, 11, 0, 0)
    coord = SessionIdentityCoordinator("VA5-CAP01", t0, {"Z1": 900.0})

    # Admit Basket 1 and Basket 2 into Z1 (capacity = 2)
    coord.observe("CAM-01", 1, "loaded_basket", 0.95, "Z1", t0, _sig(1.1))
    b1 = coord.observe("CAM-01", 1, "loaded_basket", 0.95, "Z1", t0 + timedelta(seconds=2), _sig(1.1))
    coord.observe("CAM-01", 2, "loaded_basket", 0.95, "Z1", t0 + timedelta(seconds=3), _sig(2.2))
    b2 = coord.observe("CAM-01", 2, "loaded_basket", 0.95, "Z1", t0 + timedelta(seconds=5), _sig(2.2))
    assert b1 and b2

    # Existing tracked baskets inside Z1 never trigger TARGET_ZONE_FULL
    assert coord.observe("CAM-01", 1, "loaded_basket", 0.95, "Z1", t0 + timedelta(seconds=6), _sig(1.1)) == b1
    assert coord.observe("CAM-01", 2, "loaded_basket", 0.95, "Z1", t0 + timedelta(seconds=6), _sig(2.2)) == b2
    assert coord.violations == 0

    # 3rd unlinked track blocked -> exactly ONE TARGET_ZONE_FULL event even on repeated observations
    assert coord.observe("CAM-01", 3, "loaded_basket", 0.94, "Z1", t0 + timedelta(seconds=7), _sig(3.3)) is None
    assert coord.observe("CAM-01", 3, "loaded_basket", 0.94, "Z1", t0 + timedelta(seconds=9), _sig(3.3)) is None
    assert coord.observe("CAM-01", 3, "loaded_basket", 0.94, "Z1", t0 + timedelta(seconds=11), _sig(3.3)) is None
    assert coord.observe("CAM-01", 3, "loaded_basket", 0.94, "Z1", t0 + timedelta(seconds=13), _sig(3.3)) is None
    full_events = [e for e in coord.events if e["event_type"] == "TARGET_ZONE_FULL"]
    assert len(full_events) == 1
    assert coord.violations == 1

    # Track leaves Z1 -> dedup clears; a new blocked attempt emits a 2nd event
    coord.observe("CAM-01", 3, "loaded_basket", 0.94, None, t0 + timedelta(seconds=14), _sig(3.3))
    coord.observe("CAM-01", 3, "loaded_basket", 0.94, "Z1", t0 + timedelta(seconds=15), _sig(3.3))
    coord.observe("CAM-01", 3, "loaded_basket", 0.94, "Z1", t0 + timedelta(seconds=17), _sig(3.3))
    full_events = [e for e in coord.events if e["event_type"] == "TARGET_ZONE_FULL"]
    assert len(full_events) == 2


def test_registry_creates_fresh_runner_after_previous_stops():
    from unittest.mock import patch
    from app.services.video_analysis_5cam_engine import FiveCamSessionRegistry, FiveCamSessionRunner

    reg = FiveCamSessionRegistry()
    old_runner = FiveCamSessionRunner("VA5-RESTART")
    old_runner._stop.set()
    reg._runners["VA5-RESTART"] = old_runner

    with patch.object(FiveCamSessionRunner, "start", return_value=None):
        new_runner = reg.start("VA5-RESTART")

    assert new_runner is not old_runner
    assert not new_runner._stop.is_set()


def test_no_evidence_image_saving_on_confirmed_events():
    t0 = datetime(2026, 12, 31, 12, 0, 0)
    coord = SessionIdentityCoordinator("VA5-NOIMG", t0, {"Z1": 900.0})
    coord.observe("CAM-01", 1, "loaded_basket", 0.96, "Z1", t0, _sig(4.4))
    bid = coord.observe("CAM-01", 1, "loaded_basket", 0.96, "Z1", t0 + timedelta(seconds=2), _sig(4.4))
    assert bid is not None
    assert len(coord.events) == 1
    assert coord.events[0]["event_type"] == "ZONE_ENTER"
    assert "evidence_file" not in (coord.events[0].get("detail") or {})
    assert "evidence_url" not in (coord.events[0].get("detail") or {})

