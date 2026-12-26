"""Tests for manual-video zone drawing, Batch/Basket tracking, and 10-column exports."""
from __future__ import annotations

from io import BytesIO
import json
import re

import av
import numpy as np
from openpyxl import load_workbook

from app.services.video_zone_tracking import ManualVideoTracker, ManualZone, TEN_COLUMNS
from conftest import login_client, make_user


def _make_mp4(num_frames: int = 20, fps: int = 10, w: int = 640, h: int = 360) -> bytes:
    bio = BytesIO()
    with av.open(bio, mode="w", format="mp4") as container:
        stream = container.add_stream("mpeg4", rate=fps)
        stream.cctx.width = w
        stream.cctx.height = h
        stream.cctx.pix_fmt = "yuv420p"
        for i in range(num_frames):
            arr = np.full((h, w, 3), fill_value=(i * 10) % 255, dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    return bio.getvalue()


def test_normalized_zone_alignment_across_resolutions():
    z = ManualZone.from_dict({
        "zone_id": "Z1",
        "zone_name": "Tank 1",
        "tank_name": "VIP Tank",
        "polygon": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.9], [0.1, 0.9]],
    }, 0)
    # 640x360 vs 1280x720 scaled box should yield identical inside fraction
    f_sd = z.fraction_inside([80, 50, 220, 280], 640, 360)
    f_hd = z.fraction_inside([160, 100, 440, 560], 1280, 720)
    assert f_sd > 0.95
    assert abs(f_sd - f_hd) < 0.02


def test_two_baskets_one_batch_transitions_reentry_and_occlusion():
    zones = [
        {"zone_id": "Z1", "zone_name": "Zone 1", "tank_name": "Tank 1", "seq": 1, "polygon": [[0.05, 0.1], [0.30, 0.1], [0.30, 0.9], [0.05, 0.9]], "duration_limit_s": 10.0},
        {"zone_id": "Z2", "zone_name": "Zone 2", "tank_name": "Tank 2", "seq": 2, "polygon": [[0.38, 0.1], [0.63, 0.1], [0.63, 0.9], [0.38, 0.9]], "duration_limit_s": 10.0},
        {"zone_id": "Z3", "zone_name": "Zone 3", "tank_name": "Tank 3", "seq": 3, "polygon": [[0.70, 0.1], [0.95, 0.1], [0.95, 0.9], [0.70, 0.9]], "duration_limit_s": 10.0},
    ]
    tracker = ManualVideoTracker(zones, 1000, 500, report_id="RPT VA-20261223-777", min_confirm_frames=2, min_exit_frames=2, max_occlusion_s=1.5)

    b1_z1 = [60, 80, 160, 350]
    b2_z1 = [180, 80, 280, 350]
    b1_z2 = [410, 80, 580, 350]
    b2_z2 = [420, 100, 590, 370]
    b1_z3 = [740, 80, 900, 350]

    # Frames 0..3 (t=0.0..0.6): both baskets enter Tank 1
    for i, ts in enumerate((0.0, 0.2, 0.4, 0.6)):
        tracker.process_frame([
            {"class_name": "loaded_basket", "confidence": 0.92, "bbox": b1_z1, "rejected": False},
            {"class_name": "empty_basket", "confidence": 0.88, "bbox": b2_z1, "rejected": False},
        ], ts, i)

    # Frames 4..7 (t=1.0..1.6): Basket 1 moves to Tank 2, Basket 2 stays in Tank 1
    for i, ts in enumerate((1.0, 1.2, 1.4, 1.6), start=4):
        tracker.process_frame([
            {"class_name": "loaded_basket", "confidence": 0.91, "bbox": b1_z2, "rejected": False},
            {"class_name": "empty_basket", "confidence": 0.87, "bbox": b2_z1, "rejected": False},
        ], ts, i)

    # Frames 8..11 (t=2.0..2.6): Basket 1 re-enters Tank 1 while Basket 2 is still in Tank 1
    for i, ts in enumerate((2.0, 2.2, 2.4, 2.6), start=8):
        tracker.process_frame([
            {"class_name": "loaded_basket", "confidence": 0.93, "bbox": b1_z1, "rejected": False},
            {"class_name": "empty_basket", "confidence": 0.89, "bbox": b2_z1, "rejected": False},
        ], ts, i)

    # Frames 12..13 (t=2.8..3.0): Basket 2 moves to Tank 2; Basket 1 stays in Z1
    for i, ts in enumerate((2.8, 3.0), start=12):
        tracker.process_frame([
            {"class_name": "loaded_basket", "confidence": 0.93, "bbox": b1_z1, "rejected": False},
            {"class_name": "empty_basket", "confidence": 0.89, "bbox": b2_z2, "rejected": False},
        ], ts, i)

    # Frame 14 (t=3.2): Basket 1 exits Tank 1 toward Tank 3 (outside Z1, not overlapping b2 in Z2)
    tracker.process_frame([
        {"class_name": "loaded_basket", "confidence": 0.93, "bbox": [310, 80, 375, 350], "rejected": False},
        {"class_name": "empty_basket", "confidence": 0.87, "bbox": b2_z2, "rejected": False},
    ], 3.2, 14)

    # Frames 15..18 (t=3.4..4.0): Basket 1 enters Tank 3 (open visit at end), Basket 2 in Tank 2
    for i, ts in enumerate((3.4, 3.6, 3.8, 4.0), start=15):
        tracker.process_frame([
            {"class_name": "loaded_basket", "confidence": 0.94, "bbox": b1_z3, "rejected": False},
            {"class_name": "empty_basket", "confidence": 0.86, "bbox": b2_z2, "rejected": False},
        ], ts, i)

    # Temporary occlusion of Basket 1 in Tank 3 (0.6s < max_occlusion_s=1.5s) -> must recover WITHOUT new ID
    tracker.process_frame([
        {"class_name": "empty_basket", "confidence": 0.86, "bbox": b2_z2, "rejected": False},
    ], 4.4, 19)
    tracker.process_frame([
        {"class_name": "loaded_basket", "confidence": 0.94, "bbox": b1_z3, "rejected": False},
        {"class_name": "empty_basket", "confidence": 0.86, "bbox": b2_z2, "rejected": False},
    ], 4.8, 20)

    # Unknown basket first detected in Tank 2 (Z2) without Tank 1 registration -> MUST NOT get official ID
    for i, ts in enumerate((5.0, 5.2, 5.4), start=21):
        tracker.process_frame([
            {"class_name": "loaded_basket", "confidence": 0.94, "bbox": b1_z3, "rejected": False},
            {"class_name": "empty_basket", "confidence": 0.86, "bbox": b2_z2, "rejected": False},
            {"class_name": "loaded_basket", "confidence": 0.90, "bbox": [400, 380, 480, 480], "rejected": False},
        ], ts, i)

    out = tracker.finalize(video_duration_s=10.5)

    assert out["tracking_columns"] == TEN_COLUMNS
    # STRICT FIRST-ZONE-ONLY RULE: 1 Batch & 2 Baskets created in Z1 ONLY; 0 in Z2 & Z3
    assert out["id_creation_by_zone"]["Z1"] == {"batches_created": 1, "baskets_created": 2}
    assert out["id_creation_by_zone"]["Z2"] == {"batches_created": 0, "baskets_created": 0}
    assert out["id_creation_by_zone"]["Z3"] == {"batches_created": 0, "baskets_created": 0}

    assert len(out["batches"]) == 1
    assert len(out["batches"][0]["basket_ids"]) == 2
    assert len(out["baskets"]) == 2
    bs1, bs2 = out["baskets"][0], out["baskets"][1]
    assert bs1["batch_id"] == bs2["batch_id"]
    assert bs1["basket_id"] != bs2["basket_id"]

    # Basket 1 visited Z1 -> Z2 -> Z1 (re-entry) -> Z3 with exact same ID
    assert [v["zone_id"] for v in bs1["visits"]] == ["Z1", "Z2", "Z1", "Z3"]
    # Basket 2 visited Z1 -> Z2 with exact same ID
    assert [v["zone_id"] for v in bs2["visits"]] == ["Z1", "Z2"]
    # One current/latest row per unique Batch-Basket relationship in tracking_rows
    assert len(out["tracking_rows"]) == 2
    assert out["tracking_rows"][0]["Current Zone"] == "Tank 3 (Z3)"
    assert out["tracking_rows"][1]["Current Zone"] == "Tank 2 (Z2)"
    assert [r["Camera"] for r in out["tracking_rows"]] == ["CAM-02", "CAM-01"]
    # Unknown basket in Z2 flagged for operator review without official ID
    assert len(out["unregistered_review_events"]) >= 1
    assert out["unregistered_review_events"][0]["zone_id"] == "Z2"
    assert out["unregistered_review_events"][0]["status"] == "OPERATOR_REVIEW_REQUIRED"


def test_end_to_end_manual_zones_upload_and_exports(monkeypatch):
    from app.database.session import init_db
    from app.detection import detector
    from app.main import app

    class _Box:
        def __init__(self, cls_id, conf, xyxy):
            self.cls = [cls_id]
            self.conf = [conf]
            self.xyxy = [xyxy]

    class _Res:
        def __init__(self, boxes):
            self.boxes = boxes

    class _TwoBasketModel:
        names = {0: "loaded_basket", 1: "unloaded_basket"}
        device = "cpu"

        def predict(self, source=None, conf=0.35, iou=0.45, imgsz=640, device="cpu", verbose=False):
            return [
                _Res([
                    _Box(0, 0.91, [40.0, 40.0, 160.0, 280.0]),
                    _Box(0, 0.88, [60.0, 60.0, 180.0, 300.0]),
                ])
                for _ in source
            ]

    init_db()
    make_user("zone_admin", "ADMIN")
    monkeypatch.setattr(detector, "get_model", lambda: _TwoBasketModel())
    client = login_client(app, "zone_admin")

    zones = [
        {"zone_id": "Z1", "zone_name": "First Tank", "tank_name": "Tank 1", "seq": 1, "polygon": [[0.02, 0.05], [0.45, 0.05], [0.45, 0.95], [0.02, 0.95]], "duration_limit_s": 60},
    ]
    mp4 = _make_mp4(num_frames=30, fps=10, w=640, h=360)
    res = client.post(
        "/api/video-analysis/analyze?client_request_id=req-zones-1",
        files={"file": ("two_baskets.mp4", mp4, "video/mp4")},
        data={
            "client_request_id": "req-zones-1",
            "video_session_id": "sess-isolated-1",
            "zones_json": json.dumps(zones),
        },
    )
    assert res.status_code == 200, res.text
    rep = res.json()
    assert rep["video_session_id"] == "sess-isolated-1"
    assert len(rep["batches"]) == 1
    assert len(rep["baskets"]) == 2
    assert len(rep["tracking_rows"]) == 2
    assert rep["tracking_rows"][0]["Camera"] == "CAM-01"
    assert re.fullmatch(r"BATCH-\d{8}-\d{3}", rep["batches"][0]["batch_id"])
    ids = [b["basket_id"] for b in rep["baskets"]]
    assert len(set(ids)) == 2 and all(re.fullmatch(r"BASKET-\d{8}-\d{4}", i) for i in ids)

    rid = rep["report_id"]
    rec_res = client.get(f"/api/video-analysis/reports/{rid}/records?page=1&page_size=10&sort=Basket+ID&direction=asc")
    assert rec_res.status_code == 200
    rec_json = rec_res.json()
    assert rec_json["total"] == 2
    assert rec_json["columns"] == TEN_COLUMNS
    assert len(rec_json["rows"]) == 2

    filt_res = client.get(f"/api/video-analysis/reports/{rid}/records?basket_id={rep['baskets'][0]['basket_id']}")
    assert filt_res.status_code == 200
    assert filt_res.json()["total"] == 1

    xlsx_res = client.get(f"/api/video-analysis/reports/{rid}.xlsx")
    assert xlsx_res.status_code == 200
    wb = load_workbook(BytesIO(xlsx_res.content))
    assert wb.sheetnames[0] == "Batch Basket Tracking"
    assert "Movement History" in wb.sheetnames
    assert "Batches" in wb.sheetnames
    assert "Timeline" not in wb.sheetnames
    assert "Zone Movements" not in wb.sheetnames

    csv_res = client.get(f"/api/video-analysis/reports/{rid}.csv")
    assert csv_res.status_code == 200
    assert csv_res.text.splitlines()[0].startswith("Batch ID,Basket ID,Camera,Current Zone")
    assert "CAM-01" in csv_res.text
    assert "Video Time,Event Type" not in csv_res.text

    pdf_res = client.get(f"/api/video-analysis/reports/{rid}.pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF-")


def test_user_stopped_report_preserves_internal_metadata_and_uses_strict_report_naming():
    from app.database.models import AnalysisSessionRecord
    from app.database.session import init_db, session_scope
    from app.main import app

    init_db()
    make_user("strict_admin", "ADMIN")
    client = login_client(app, "strict_admin")

    rid = "RPT VA-20261223-888"
    rep_payload = {
        "report_id": rid,
        "video_session_id": "sess-strict-1",
        "generated_at": "2026-12-23T14:05:00+05:30",
        "status": "PARTIAL",
        "stop_reason": "USER_STOPPED",
        "reached_eof": False,
        "camera_id": "MANUAL VIDEO",
        "video_metadata": {"filename": "sample.mp4", "duration_s": 20.0, "width": 640, "height": 360, "fps": 10.0, "codec": "h264"},
        "ai_details": {"frames_analyzed": 50, "frames_skipped": 0, "sampling_interval_frames": 1, "device": "cpu", "effective_inference_fps": 25.0, "real_time_factor": 2.5, "upload_duration_s": 0.1, "processing_duration_s": 2.0, "last_processed_timestamp_s": 5.0, "percent_processed": 25.0},
        "detection_summary": {"total_detections": 2, "loaded_basket_count": 2, "empty_basket_count": 0, "rejected_count": 0},
        "tracking_columns": TEN_COLUMNS,
        "tracking_rows": [{
            "Batch ID": "RPT BT-20261223-888-01",
            "Basket ID": "RPT BS-20261223-888-01-01",
            "Camera": "MANUAL VIDEO",
            "Current Zone": "Tank 1 (Z1)",
            "Entry Time": "00:00:01",
            "Exit Time": "In Progress",
            "Actual Time / Duration": "00:00:04",
            "Duration Limit": "00:01:00",
            "Process Status": "In Progress",
            "Tracking Status": "Active",
        }],
        "baskets": [],
        "timeline": [],
        "zone_movements": [],
        "executive_summary": {"summary_text": "Analysis completed."},
        "conclusion": {"findings": "Done."},
        "review_flags": [],
    }
    with session_scope() as db:
        db.add(AnalysisSessionRecord(
            id=rid,
            kind="memory_video",
            camera_id="MANUAL VIDEO",
            status="PARTIAL",
            progress=25,
            frames_analysed=50,
            total_frames=200,
            video_pos_s=5.0,
            summary=rep_payload,
        ))

    # Internal JSON preserves exact metadata
    rep_res = client.get(f"/api/video-analysis/reports/{rid}")
    assert rep_res.status_code == 200
    body = rep_res.json()
    assert body["status"] == "PARTIAL"
    assert body["stop_reason"] == "USER_STOPPED"
    assert body["ai_details"]["frames_analyzed"] == 50
    assert body["ai_details"]["last_processed_timestamp_s"] == 5.0
    assert body["ai_details"]["percent_processed"] == 25.0

    # User-facing exports use "Report" only and never expose PARTIAL / USER_STOPPED / INTERRUPTED
    forbidden = ("partial", "user_stopped", "interrupted", "full report")
    csv_res = client.get(f"/api/video-analysis/reports/{rid}.csv")
    assert csv_res.status_code == 200
    assert "Report" in csv_res.text
    for tok in forbidden:
        assert tok not in csv_res.text.lower()
        assert tok not in csv_res.headers.get("content-disposition", "").lower()

    xlsx_res = client.get(f"/api/video-analysis/reports/{rid}.xlsx")
    assert xlsx_res.status_code == 200
    wb = load_workbook(BytesIO(xlsx_res.content))
    summary_vals = " ".join(str(c) for row in wb["Report Summary"].iter_rows(values_only=True) for c in row if c is not None)
    assert "Report" in summary_vals
    for tok in forbidden:
        assert tok not in summary_vals.lower()
        assert tok not in xlsx_res.headers.get("content-disposition", "").lower()

    pdf_res = client.get(f"/api/video-analysis/reports/{rid}.pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF-")
    for tok in forbidden:
        assert tok not in pdf_res.headers.get("content-disposition", "").lower()


def test_scoped_video_analysis_report_purge_preserves_other_modules():
    from app.core.time_utils import utc_now
    from app.database.models import AnalysisSessionRecord, Batch, BatchEvent
    from app.database.session import init_db, session_scope
    from app.main import app

    init_db()
    make_user("purge_admin", "ADMIN")
    client = login_client(app, "purge_admin")
    client.delete("/api/video-analysis/reports?include_current=true")

    with session_scope() as db:
        b = Batch(batch_id="RPT BS-KEEP-001-01", group_id="RPT BT-KEEP-001", first_detected_at=utc_now(), status="ACTIVE")
        db.add(b)
        db.flush()
        db.add(BatchEvent(batch_pk=b.id, event_key="ev-keep-1", event_type="ZONE_ENTER", zone_id="Z1", occurred_at=utc_now(), detail="Kept event"))
        # Two obsolete Video Analysis reports (no TEN_COLUMNS / id_creation_by_zone)
        db.add(AnalysisSessionRecord(
            id="RPT VA-OLD-001",
            kind="memory_video",
            camera_id="CAM-01",
            status="COMPLETED",
            summary={"report_id": "RPT VA-OLD-001", "timeline": [{"video_timestamp_s": 1.0}]},
        ))
        db.add(AnalysisSessionRecord(
            id="RPT VA-OLD-002",
            kind="memory_video",
            camera_id="MANUAL_UPLOAD",
            status="COMPLETED",
            summary={"report_id": "RPT VA-OLD-002"},
        ))
        # One current-format Video Analysis report
        db.add(AnalysisSessionRecord(
            id="RPT VA-CURR-001",
            kind="memory_video",
            camera_id="MANUAL VIDEO",
            status="COMPLETED",
            summary={
                "report_id": "RPT VA-CURR-001",
                "tracking_columns": TEN_COLUMNS,
                "id_creation_by_zone": {"Z1": {"batches_created": 1, "baskets_created": 1}},
            },
        ))
        # Unrelated Global LIVE session
        db.add(AnalysisSessionRecord(
            id="LIVE-SESS-KEEP-001",
            kind="global_live",
            camera_id="CAM-01",
            status="RUNNING",
            summary={"keep": True},
        ))

    del_res = client.delete("/api/video-analysis/reports")
    assert del_res.status_code == 200
    body = del_res.json()
    assert body["before_count"] == 3
    assert body["after_count"] == 1
    assert body["purged_count"] == 2
    assert set(body["purged_ids"]) == {"RPT VA-OLD-001", "RPT VA-OLD-002"}
    assert body["retained_ids"] == ["RPT VA-CURR-001"]

    # Idempotent re-run must delete 0 and preserve current-format report + unrelated records
    re_res = client.delete("/api/video-analysis/reports")
    assert re_res.status_code == 200
    assert re_res.json()["before_count"] == 1
    assert re_res.json()["after_count"] == 1
    assert re_res.json()["purged_count"] == 0

    list_res = client.get("/api/video-analysis/reports")
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1
    assert list_res.json()["items"][0]["report_id"] == "RPT VA-CURR-001"

    with session_scope() as db:
        assert db.query(Batch).filter(Batch.batch_id == "RPT BS-KEEP-001-01").first() is not None
        assert db.query(BatchEvent).filter(BatchEvent.detail == "Kept event").first() is not None
        assert db.query(AnalysisSessionRecord).filter(AnalysisSessionRecord.id == "LIVE-SESS-KEEP-001").first() is not None


def test_more_than_60_detection_events_processes_to_eof_and_ignores_outside_zones(monkeypatch):
    from app.database.session import init_db
    from app.detection import detector
    from app.main import app

    class _Box:
        def __init__(self, cls_id, conf, xyxy):
            self.cls = [cls_id]
            self.conf = [conf]
            self.xyxy = [xyxy]

    class _Res:
        def __init__(self, boxes):
            self.boxes = boxes

    class _LongSequenceModel:
        names = {0: "loaded_basket", 1: "unloaded_basket"}
        device = "cpu"

        def __init__(self):
            self.calls = 0

        def predict(self, source=None, conf=0.35, iou=0.45, imgsz=640, device="cpu", verbose=False):
            out = []
            for _ in source:
                # First 2 sampled frames: outside Z1 (x=500..600) -> must NOT create table rows
                if self.calls < 2:
                    out.append(_Res([_Box(0, 0.91, [500.0, 40.0, 600.0, 280.0])]))
                else:
                    # Remaining sampled frames: 5 detections per frame inside Z1 (> 60 detections total)
                    out.append(_Res([_Box(0, 0.92, [40.0, 40.0, 160.0, 280.0]) for _ in range(5)]))
                self.calls += 1
            return out

    init_db()
    make_user("eof_admin", "ADMIN")
    monkeypatch.setattr(detector, "get_model", lambda: _LongSequenceModel())
    client = login_client(app, "eof_admin")

    zones = [
        {"zone_id": "Z1", "zone_name": "First Tank", "tank_name": "Tank 1", "seq": 1, "polygon": [[0.02, 0.05], [0.35, 0.05], [0.35, 0.95], [0.02, 0.95]], "duration_limit_s": 60},
    ]
    mp4 = _make_mp4(num_frames=80, fps=10, w=640, h=360)
    res = client.post(
        "/api/video-analysis/analyze?client_request_id=req-eof-80",
        files={"file": ("long_80.mp4", mp4, "video/mp4")},
        data={
            "client_request_id": "req-eof-80",
            "video_session_id": "sess-eof-80",
            "zones_json": json.dumps(zones),
        },
    )
    assert res.status_code == 200, res.text
    rep = res.json()
    assert rep["reached_eof"] is True
    assert rep["status"] == "COMPLETED"
    assert rep["ai_details"]["frames_analyzed"] + rep["ai_details"]["frames_skipped"] == 80
    assert rep["detection_summary"]["total_detections"] > 60
    assert len(rep["tracking_rows"]) == 1  # 5 identical boxes = one physical basket
    assert rep["tracking_rows"][0]["Current Zone"] == "Tank 1 (Z1)"


def test_video_tracking_uses_shared_process_rules_limits_and_routing():
    from app.database.session import init_db, session_scope
    from app.services.process_rules import set_duration_limit

    init_db()
    with session_scope() as db:
        set_duration_limit(db, "Z1", 3.0, "test_admin")
        set_duration_limit(db, "Z6", 10.0, "test_admin")
        set_duration_limit(db, "Z7", 10.0, "test_admin")

    zones = [
        {"zone_id": "Z1", "zone_name": "VIP Tank", "tank_name": "VIP Tank", "seq": 1, "polygon": [[0.05, 0.1], [0.30, 0.1], [0.30, 0.9], [0.05, 0.9]]},
        {"zone_id": "Z6", "zone_name": "Cold Water 2", "tank_name": "Cold Water 2", "seq": 6, "polygon": [[0.38, 0.1], [0.63, 0.1], [0.63, 0.9], [0.38, 0.9]]},
        {"zone_id": "Z7", "zone_name": "Hot Water 2", "tank_name": "Hot Water 2", "seq": 7, "polygon": [[0.70, 0.1], [0.95, 0.1], [0.95, 0.9], [0.70, 0.9]]},
    ]
    tracker = ManualVideoTracker(zones, 1000, 500, report_id="RPT VA-RULES-1", min_confirm_frames=2, min_exit_frames=2, max_occlusion_s=4.0)

    # Enter Z1 (limit 3.0s from GlobalZoneDurationLimit) -> exit at t=4.0 -> enter Z6 -> exit -> enter Z7 (open & overdue at t=15.0? Z7 limit=10s, stays open)
    for i, ts in enumerate((0.0, 0.5, 1.0), start=0):
        tracker.process_frame([{"class_name": "loaded_basket", "confidence": 0.92, "bbox": [80, 80, 220, 350], "rejected": False}], ts, i)
    # Check live snapshot at t=4.0 while still in Z1 -> Overdue (> 3.0s)
    snap = tracker.snapshot_tracking_rows(4.0)
    assert len(snap) == 1
    assert snap[0]["Process Status"] == "Overdue"
    assert snap[0]["Duration Limit"] == "00:00:03"

    for i, ts in enumerate((4.5, 5.0, 5.5, 6.0), start=3):
        tracker.process_frame([{"class_name": "loaded_basket", "confidence": 0.92, "bbox": [430, 80, 570, 350], "rejected": False}], ts, i)
    for i, ts in enumerate((6.5, 7.0, 7.5, 8.0), start=7):
        tracker.process_frame([{"class_name": "loaded_basket", "confidence": 0.92, "bbox": [750, 80, 890, 350], "rejected": False}], ts, i)

    out = tracker.finalize(video_duration_s=10.0)
    assert len(out["baskets"]) == 1
    b = out["baskets"][0]
    assert b["visited_zones"] == ["Z1", "Z6", "Z7"]
    assert b["pending_stages"] == []
    assert b["automatic_route_complete"] is True


def test_records_are_saved_updated_and_counters_continue():
    from datetime import date

    from app.database.models import AnalysisSessionRecord
    from app.database.session import init_db, session_scope
    from app.services.video_records import allocate_id, close_unfinished, save_report

    init_db()
    day = date(2031, 1, 5)
    batch = allocate_id("BATCH", day)
    # Baskets are paired with the batch number (2N-1, 2N); they have no counter of their own.
    first, second = "BASKET-20310105-0001", "BASKET-20310105-0002"
    assert batch == "BATCH-20310105-001"
    report = {
        "report_id": "RPT VA-20310105-001", "status": "RUNNING", "camera_id": "MANUAL_UPLOAD",
        "batches": [{"batch_id": batch}], "baskets": [{"basket_id": first}], "ai_details": {},
    }
    save_report(report)
    save_report({**report, "baskets": [{"basket_id": first}, {"basket_id": second}]})
    close_unfinished(report["report_id"])
    with session_scope() as db:
        rec = db.get(AnalysisSessionRecord, report["report_id"])
        assert rec.status == "PARTIAL" and len(rec.summary["baskets"]) == 2
        db.delete(rec)
    assert allocate_id("BATCH", day) == "BATCH-20310105-002"

