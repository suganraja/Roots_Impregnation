"""Comprehensive tests for 2 GiB memory-only PyAV video analysis (zero video persistence)."""
from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import threading

import av
import numpy as np
from openpyxl import load_workbook
import pytest

from conftest import login_client, make_user


def _make_synthetic_mp4_bytes(num_frames: int = 10, width: int = 64, height: int = 64, fps: int = 10) -> bytes:
    """Create a valid MP4 video strictly in memory using PyAV."""
    bio = BytesIO()
    with av.open(bio, mode="w", format="mp4") as container:
        stream = container.add_stream("mpeg4", rate=fps)
        stream.cctx.width = width
        stream.cctx.height = height
        stream.cctx.pix_fmt = "yuv420p"
        for i in range(num_frames):
            arr = np.full((height, width, 3), fill_value=(i * 25) % 255, dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    return bio.getvalue()


class _FakeBox:
    def __init__(self, cls_id: int, conf: float):
        self.cls = [cls_id]
        self.conf = [conf]


class _FakeResult:
    def __init__(self):
        self.boxes = [_FakeBox(0, 0.92), _FakeBox(1, 0.85), _FakeBox(2, 0.95)]


class _FakeModel:
    names = {0: "loaded_basket", 1: "unloaded_basket", 2: "crane_hook"}
    device = "cpu"
    predict_calls = 0

    def predict(self, source=None, conf=0.35, iou=0.45, imgsz=640, device="cpu", half=False, verbose=False):
        self.predict_calls += 1
        batch_len = len(source) if isinstance(source, list) else 1
        return [_FakeResult() for _ in range(batch_len)]


@pytest.fixture()
def admin_client(monkeypatch):
    from app.database.session import init_db
    from app.detection import detector
    from app.main import app

    init_db()
    make_user("va_admin", "ADMIN")
    fake = _FakeModel()
    monkeypatch.setattr(detector, "get_model", lambda: fake)
    return login_client(app, "va_admin")


def test_static_zero_disk_or_tempfile_in_memory_video_modules():
    backend_root = Path(__file__).resolve().parents[1]
    for rel in ("app/services/memory_video_analysis.py", "app/api/memory_video.py"):
        src = (backend_root / rel).read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "tempfile", f"tempfile imported in {rel}"
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "tempfile", f"tempfile imported in {rel}"
                assert "UploadFile" not in [a.name for a in node.names], f"Starlette UploadFile imported in {rel}"
            elif isinstance(node, ast.Name):
                assert node.id not in {"NamedTemporaryFile", "mkstemp", "TemporaryDirectory", "SpooledTemporaryFile"}


def test_memory_video_2gb_limit_and_boundary(admin_client, monkeypatch):
    import app.services.memory_video_analysis as svc

    assert svc.MAX_MEMORY_VIDEO_BYTES == 2 * 1024 * 1024 * 1024
    assert svc.MAX_MEMORY_VIDEO_DURATION_S is None
    assert svc.DEFAULT_TIMEOUT_S is None

    # Mock available RAM high enough for boundary check without allocating 2 GiB
    monkeypatch.setattr(svc, "get_available_memory_bytes", lambda: 16 * 1024 ** 3)
    svc.ensure_memory_available(svc.MAX_MEMORY_VIDEO_BYTES - 1)  # just below 2 GiB passes

    # Oversized Content-Length > 2 GiB + overhead rejected with 413 immediately
    over_res = admin_client.post(
        "/api/video-analysis/analyze",
        headers={
            "Content-Type": "multipart/form-data; boundary=----abc",
            "Content-Length": str(svc.MAX_MEMORY_VIDEO_BYTES + 10 * 1024 * 1024),
        },
        content=b"",
    )
    assert over_res.status_code == 413

    # Insufficient RAM returns 507
    monkeypatch.setattr(svc, "get_available_memory_bytes", lambda: 100 * 1024 * 1024)
    with pytest.raises(svc.MemoryVideoError) as exc_mem:
        svc.ensure_memory_available(256 * 1024 * 1024)
    assert exc_mem.value.status_code == 507


def test_memory_video_concurrent_large_video_rejected(monkeypatch):
    import app.services.memory_video_analysis as svc

    monkeypatch.setattr(svc, "LARGE_VIDEO_THRESHOLD_BYTES", 10)
    assert svc._LARGE_VIDEO_SEM.acquire(blocking=False)
    try:
        with pytest.raises(svc.MemoryVideoError) as exc:
            svc.analyze_video_bytes(b"x" * 20, report_id="RPT VA-LARGE-BUSY")
        assert exc.value.status_code == 429
    finally:
        svc._LARGE_VIDEO_SEM.release()


def test_memory_video_upload_analyze_report_progress_and_exports(admin_client):
    from app.core.config import get_settings
    from app.database.models import AnalysisSessionRecord
    from app.database.session import session_scope
    import app.services.memory_video_analysis as svc

    uploads_dir = Path(get_settings().data_dir) / "uploads"
    before_files = set(uploads_dir.rglob("*")) if uploads_dir.exists() else set()

    mp4_bytes = _make_synthetic_mp4_bytes(num_frames=10, width=64, height=64, fps=10)
    res = admin_client.post(
        "/api/video-analysis/analyze",
        files={"file": ("sample.mp4", mp4_bytes, "video/mp4")},
        data={"client_request_id": "req-ok-2gb"},
    )
    assert res.status_code == 200, res.text
    report = res.json()
    report_id = report["report_id"]
    assert report_id.startswith("RPT VA-")
    assert report["status"] == "COMPLETED"
    assert report["camera_id"] == "MANUAL_UPLOAD"
    assert report["video_metadata"]["filename"] == "sample.mp4"
    assert report["video_metadata"]["width"] == 64
    assert report["video_metadata"]["height"] == 64
    assert report["ai_details"]["frames_analyzed"] > 0
    assert report["ai_details"]["effective_inference_fps"] > 0
    assert report["ai_details"]["real_time_factor"] >= 0
    assert "zone_movements" in report
    assert "zone_time_summary" in report
    assert "review_flags" in report
    assert report["ai_details"]["device"].startswith(("cpu", "cuda"))
    assert report["detection_summary"]["loaded_basket_count"] > 0
    assert report["detection_summary"]["empty_basket_count"] > 0
    assert report["detection_summary"]["rejected_count"] > 0  # crane_hook rejected
    assert "crane_hook" not in report["detection_summary"]["classes_detected"]

    prog_res = admin_client.get("/api/video-analysis/progress/req-ok-2gb")
    assert prog_res.status_code == 200
    assert prog_res.json()["stage"] == "completed"

    sse_res = admin_client.get("/api/video-analysis/stream/req-ok-2gb")
    assert sse_res.status_code == 200
    assert "text/event-stream" in sse_res.headers.get("content-type", "")
    assert "complete" in sse_res.text

    after_files = set(uploads_dir.rglob("*")) if uploads_dir.exists() else set()
    assert after_files == before_files
    assert "req-ok-2gb" not in svc._CANCEL_EVENTS

    with session_scope() as db:
        rec = db.query(AnalysisSessionRecord).filter(AnalysisSessionRecord.id == report_id).first()
        assert rec is not None
        assert rec.kind == "memory_video"
        assert rec.upload_id is None
        assert rec.source_label == report_id

    list_res = admin_client.get("/api/video-analysis/reports", params={"q": report_id, "status": "COMPLETED"})
    assert list_res.status_code == 200
    assert any(item["report_id"] == report_id for item in list_res.json()["items"])

    detail_res = admin_client.get(f"/api/video-analysis/reports/{report_id}")
    assert detail_res.status_code == 200
    assert detail_res.json()["report_id"] == report_id

    csv_res = admin_client.get(f"/api/video-analysis/reports/{report_id}.csv")
    assert csv_res.status_code == 200
    assert "Effective Inference FPS" in csv_res.text
    assert report_id in csv_res.text

    xlsx_res = admin_client.get(f"/api/video-analysis/reports/{report_id}.xlsx")
    assert xlsx_res.status_code == 200
    wb = load_workbook(BytesIO(xlsx_res.content))
    assert wb.sheetnames[0] == "Batch Basket Tracking"
    assert "Report Summary" in wb.sheetnames
    assert "Timeline" not in wb.sheetnames

    pdf_res = admin_client.get(f"/api/video-analysis/reports/{report_id}.pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF-")


def test_memory_video_rejects_invalid_empty_and_unsupported(admin_client):
    bad_ext = admin_client.post(
        "/api/video-analysis/analyze",
        files={"file": ("notes.txt", b"hello", "text/plain")},
        data={"camera_id": "CAM-01"},
    )
    assert bad_ext.status_code == 415

    empty_mp4 = admin_client.post(
        "/api/video-analysis/analyze",
        files={"file": ("empty.mp4", b"", "video/mp4")},
        data={"camera_id": "CAM-01"},
    )
    assert empty_mp4.status_code == 400

    corrupt_mp4 = admin_client.post(
        "/api/video-analysis/analyze",
        files={"file": ("corrupt.mp4", b"not-a-valid-mp4-stream", "video/mp4")},
        data={"camera_id": "CAM-01"},
    )
    assert corrupt_mp4.status_code == 422


def test_memory_video_oversized_upload_returns_413(admin_client, monkeypatch):
    import app.api.memory_video as api_mod

    monkeypatch.setattr(api_mod, "MAX_MEMORY_VIDEO_BYTES", 64)
    mp4_bytes = _make_synthetic_mp4_bytes(num_frames=4)
    res = admin_client.post(
        "/api/video-analysis/analyze",
        files={"file": ("big.mp4", mp4_bytes, "video/mp4")},
        data={"camera_id": "CAM-01"},
    )
    assert res.status_code == 413


def test_memory_video_cancel_timeout_disconnect_and_concurrency(monkeypatch):
    from app.detection import detector
    import app.services.memory_video_analysis as svc

    monkeypatch.setattr(detector, "get_model", lambda: _FakeModel())
    mp4_bytes = _make_synthetic_mp4_bytes(num_frames=10)

    ev = threading.Event()
    ev.set()
    buf1 = bytearray(mp4_bytes)
    with pytest.raises(svc.MemoryVideoError) as exc_cancel:
        svc.analyze_video_bytes(buf1, cancel_event=ev, report_id="RPT VA-TEST-CANCEL")
    assert exc_cancel.value.status_code == 499
    assert len(buf1) == 0

    # Stop mid-analysis after first batch -> produces PARTIAL report with USER_STOPPED
    ev_mid = threading.Event()
    orig_predict = _FakeModel.predict

    def _stop_after_first_batch(self, source=None, **kw):
        res = orig_predict(self, source=source, **kw)
        ev_mid.set()
        return res

    monkeypatch.setattr(_FakeModel, "predict", _stop_after_first_batch)
    buf_partial = bytearray(_make_synthetic_mp4_bytes(num_frames=20, fps=10))
    partial_rep = svc.analyze_video_bytes(
        buf_partial,
        cancel_event=ev_mid,
        batch_size=4,
        sample_fps=10.0,
        report_id="RPT VA-TEST-PARTIAL",
    )
    assert partial_rep["status"] == "PARTIAL"
    assert partial_rep["stop_reason"] == "USER_STOPPED"
    assert partial_rep["reached_eof"] is False
    assert partial_rep["ai_details"]["frames_analyzed"] == 4
    assert len(buf_partial) == 0
    monkeypatch.setattr(_FakeModel, "predict", orig_predict)

    buf2 = bytearray(mp4_bytes)
    with pytest.raises(svc.MemoryVideoError) as exc_timeout:
        svc.analyze_video_bytes(buf2, timeout_s=-1.0, report_id="RPT VA-TEST-TIMEOUT")
    assert exc_timeout.value.status_code == 504
    assert len(buf2) == 0

    buf3 = bytearray(mp4_bytes)
    with pytest.raises(svc.MemoryVideoError) as exc_disc:
        svc.analyze_video_bytes(buf3, is_disconnected=lambda: True, report_id="RPT VA-TEST-DISC")
    assert exc_disc.value.status_code == 499
    assert len(buf3) == 0

    def _run_one(idx: int):
        b = bytearray(mp4_bytes)
        rep = svc.analyze_video_bytes(b, camera_id=f"CAM-0{idx}", report_id=f"RPT VA-CONC-{idx}")
        assert len(b) == 0
        return rep

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_run_one, [1, 2]))
    assert len(results) == 2
    assert results[0]["status"] == "COMPLETED"
    assert results[1]["status"] == "COMPLETED"


def test_memory_video_cancel_endpoint(admin_client):
    import app.services.memory_video_analysis as svc

    ev = svc.register_cancel_token("req-cancel-99")
    try:
        r = admin_client.post("/api/video-analysis/cancel/req-cancel-99")
        assert r.status_code == 200
        assert r.json()["cancelled"] is True
        assert ev.is_set()
    finally:
        svc.clear_cancel_token("req-cancel-99")
