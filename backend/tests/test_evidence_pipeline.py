"""Focused isolated tests for the Global LIVE evidence capture & inspection pipeline.

Uses ONLY in-memory SQLite and pytest tmp_path — NEVER touches RCPL_FULL.db, historical evidence,
.env, RTSP streams, or production services.
"""
from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import cv2
import numpy as np
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import evidence as evidence_api
from app.database.global_live_models import BasketImageEvidence
from app.database.models import Base
from app.services import evidence_capture_service as ecs


def _make_jpeg(width: int = 160, height: int = 120) -> bytes:
    img = np.full((height, width, 3), 128, dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    assert ok
    return buf.tobytes()


def _mem_session_scope():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)

    @contextmanager
    def _scope():
        s = Session()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    return _scope


def test_successful_event_image_capture_and_api_inspect(tmp_path, monkeypatch):
    monkeypatch.setattr(ecs, "session_scope", _mem_session_scope())
    monkeypatch.setattr(ecs, "get_settings", lambda: SimpleNamespace(data_dir=str(tmp_path)))
    monkeypatch.setattr(evidence_api, "get_settings", lambda: SimpleNamespace(data_dir=str(tmp_path)))

    svc = ecs.EvidenceCaptureService()
    jpeg = _make_jpeg(160, 120)
    row = svc.capture_sync(
        {
            "event": "zone_transition",
            "basket_id": "BASKET-20261230-0001",
            "batch_id": "BATCH-20261230-0001",
            "camera_id": "CAM-01",
            "zone_id": "Z1",
            "to_zone": "Z1",
            "visit_no": 1,
            "timestamp": "2026-12-30T10:00:00Z",
        },
        jpeg,
        160,
        120,
    )
    assert row is not None
    assert row.capture_status == "SAVED"
    assert row.file_path is not None
    saved_file = tmp_path / row.file_path
    assert saved_file.is_file() and saved_file.stat().st_size == len(jpeg)

    inspected = evidence_api._inspect_evidence_file(row, include_sha256=True)
    assert inspected["file_exists"] is True
    assert inspected["image_readable"] is True
    assert inspected["image_format"] == "JPEG"
    assert inspected["mime_type"] == "image/jpeg"
    assert inspected["file_size_bytes"] == len(jpeg)
    assert inspected["verification_status"] == "SAVED SUCCESSFULLY"


def test_missing_camera_frame_is_never_marked_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(ecs, "session_scope", _mem_session_scope())
    monkeypatch.setattr(ecs, "get_settings", lambda: SimpleNamespace(data_dir=str(tmp_path)))

    svc = ecs.EvidenceCaptureService()
    row = svc.capture_sync(
        {
            "event": "zone_exit",
            "basket_id": "BASKET-20261230-0002",
            "batch_id": "BATCH-20261230-0001",
            "camera_id": "CAM-02",
            "zone_id": "Z3",
            "visit_no": 1,
            "timestamp": "2026-12-30T10:05:00Z",
        },
        None,
    )
    assert row is not None
    assert row.capture_status == "MISSING_FRAME"
    assert row.file_path is None


def test_invalid_jpeg_bytes_report_storage_error(tmp_path, monkeypatch):
    monkeypatch.setattr(ecs, "session_scope", _mem_session_scope())
    monkeypatch.setattr(ecs, "get_settings", lambda: SimpleNamespace(data_dir=str(tmp_path)))

    svc = ecs.EvidenceCaptureService()
    row = svc.capture_sync(
        {
            "event": "zone_exit",
            "basket_id": "BASKET-20261230-0003",
            "batch_id": "BATCH-20261230-0002",
            "camera_id": "CAM-03",
            "zone_id": "Z4",
            "visit_no": 1,
            "timestamp": "2026-12-30T10:10:00Z",
        },
        b"not-a-valid-jpeg",
    )
    assert row is not None
    assert row.capture_status == "STORAGE_ERROR"
    assert row.file_path is None


def test_missing_historical_image_reports_missing_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence_api, "get_settings", lambda: SimpleNamespace(data_dir=str(tmp_path)))
    monkeypatch.setattr(evidence_api, "_HISTORICAL_EVIDENCE_ROOTS", ())
    row = BasketImageEvidence(
        id=99,
        basket_id="BASKET-20261211-0001",
        camera_id="CAM-01",
        zone_id="Z1",
        event_type="ZONE_ENTER",
        event_key="ZONE_ENTER:BASKET-20261211-0001:Z1:1",
        file_path="evidence/2026-12-11/NO_BATCH/BASKET-20261211-0001/Z1_ZONE_ENTER_v1.jpg",
        capture_status="SAVED",
    )
    inspected = evidence_api._inspect_evidence_file(row)
    assert inspected["file_exists"] is False
    assert inspected["image_readable"] is False
    assert inspected["verification_status"] == "MISSING EVIDENCE"


def test_historical_fallback_serves_approved_root_and_blocks_traversal(tmp_path, monkeypatch):
    active_dir = tmp_path / "active"
    hist_dir = tmp_path / "historical"
    rel = "evidence/2026-12-28/BATCH-20261228-0001/BASKET-20261228-0001/Z1_ZONE_ENTER_v1.jpg"
    hist_file = hist_dir / rel
    hist_file.parent.mkdir(parents=True, exist_ok=True)
    jpeg = _make_jpeg(160, 120)
    hist_file.write_bytes(jpeg)

    monkeypatch.setattr(evidence_api, "get_settings", lambda: SimpleNamespace(data_dir=str(active_dir)))
    monkeypatch.setattr(evidence_api, "_HISTORICAL_EVIDENCE_ROOTS", (hist_dir / "evidence",))

    row = BasketImageEvidence(
        id=101,
        basket_id="BASKET-20261228-0001",
        camera_id="CAM-01",
        zone_id="Z1",
        event_type="ZONE_ENTER",
        event_key="ZONE_ENTER:BASKET-20261228-0001:Z1:1",
        file_path=rel,
        capture_status="SAVED",
    )
    inspected = evidence_api._inspect_evidence_file(row)
    assert inspected["file_exists"] is True
    assert inspected["image_readable"] is True
    assert inspected["image_format"] == "JPEG"
    assert inspected["verification_status"] == "SAVED SUCCESSFULLY"

    # Path traversal must be rejected across ALL approved roots
    bad_row = BasketImageEvidence(
        id=102,
        basket_id="BASKET-20261228-0002",
        camera_id="CAM-01",
        zone_id="Z1",
        event_type="ZONE_ENTER",
        event_key="ZONE_ENTER:BASKET-20261228-0002:Z1:1",
        file_path="evidence/../../secret.jpg",
        capture_status="SAVED",
    )
    bad_path, bad_err = evidence_api._resolve_evidence_file(bad_row)
    assert bad_path is None
    assert bad_err == "Invalid evidence path"


def test_nested_unique_filename_match_and_ambiguous_match_rejection(tmp_path, monkeypatch):
    active_dir = tmp_path / "active"
    hist_dir = tmp_path / "historical"
    jpeg = _make_jpeg(160, 120)

    # Unique match inside nested historical folder when stored path omits date/batch folders
    nested = hist_dir / "evidence" / "2026-12-28" / "BATCH-20261228-002" / "BASKET-20261228-0003" / "Z1_ZONE_ENTER_v1.jpg"
    nested.parent.mkdir(parents=True, exist_ok=True)
    nested.write_bytes(jpeg)

    monkeypatch.setattr(evidence_api, "get_settings", lambda: SimpleNamespace(data_dir=str(active_dir)))
    monkeypatch.setattr(evidence_api, "_HISTORICAL_EVIDENCE_ROOTS", (hist_dir / "evidence",))

    row = BasketImageEvidence(
        id=3,
        basket_id="BASKET-20261228-0003",
        batch_id="BATCH-20261228-002",
        camera_id="CAM-01",
        zone_id="Z1",
        event_type="ZONE_ENTER",
        event_key="ZONE_ENTER:BASKET-20261228-0003:Z1:1",
        file_path="Z1_ZONE_ENTER_v1.jpg",
        capture_status="SAVED",
    )
    resolved, err = evidence_api._resolve_evidence_file(row)
    assert err is None
    assert resolved == nested.resolve()

    # Duplicate matches for same basket_id without batch_id disambiguation -> rejected as ambiguous
    dup = hist_dir / "evidence" / "2026-12-29" / "BATCH-20261228-002" / "BASKET-20261228-0003" / "Z1_ZONE_ENTER_v1.jpg"
    dup.parent.mkdir(parents=True, exist_ok=True)
    dup.write_bytes(jpeg)
    ambig_path, ambig_err = evidence_api._resolve_evidence_file(row)
    assert ambig_path is None
    assert ambig_err == "Ambiguous evidence filename match"

