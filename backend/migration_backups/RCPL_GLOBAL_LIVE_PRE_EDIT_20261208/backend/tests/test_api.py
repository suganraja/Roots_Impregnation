"""API tests: zones persistence, DB persistence + Excel export of real stored rows, uploads, credential masking."""
import io, os
from datetime import datetime
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook


@pytest.fixture(scope="module")
def client():
    """Authenticated ADMIN client (all API routes now require a session)."""
    from app.main import app
    from conftest import make_user
    with TestClient(app) as c:
        make_user("t_admin", "ADMIN")
        assert c.post("/api/auth/login", json=dict(username="t_admin", password="Passw0rd!x")).status_code == 200
        yield c


ZONES = [dict(zone_id=f"Z{i+1}", name=n, process="p", seq=i + 1, color="#123456",
              points=[[i * 300 + 10, 10], [i * 300 + 250, 10], [i * 300 + 250, 300], [i * 300 + 10, 300]])
         for i, n in enumerate(["VIP Tank", "Drain Tank 1", "Drain Tank 2", "Cold Water Tank"])]


def test_health_model_and_classes(client):
    h = client.get("/api/health").json()
    assert h["model_loaded"] and h["model_error"] is None
    assert [h["classes"][str(i)] for i in range(3)] == ["crane_hook", "empty_basket", "loaded_basket"]


def test_zone_save_and_restore(client):
    r = client.put("/api/cameras/CAM-01/zones", json=dict(frame_width=1918, frame_height=1028, zones=ZONES))
    assert r.status_code == 200
    from app.zones.store import load_zone_set
    zs = load_zone_set("CAM-01")                         # what a fresh process would read after restart
    assert zs.order == ["Z1", "Z2", "Z3", "Z4"] and zs.zones[0].frame_width == 1918
    bad = client.put("/api/cameras/CAM-01/zones", json=dict(frame_width=100, frame_height=100, zones=ZONES))
    assert bad.status_code == 400


def test_rtsp_credentials_never_returned(client):
    client.put("/api/cameras/CAM-01", json=dict(rtsp_url="rtsp://admin:SECRET99@10.0.0.5:554/s1"))
    txt = client.get("/api/cameras").text
    assert "SECRET99" not in txt and "admin" not in txt and "10.0.0.5" in txt
    client.put("/api/cameras/CAM-01", json=dict(rtsp_url=""))


def test_live_start_without_url_rejected(client):
    assert client.post("/api/sessions", json=dict(kind="live", camera_id="CAM-01")).status_code == 400


def test_batches_persist_and_excel_export(client):
    from app.batch_manager.manager import DbSink
    from app.events.engine import Det, ProcessEngine, Rules, LOADED
    from app.zones.store import load_zone_set
    from datetime import timedelta
    sink = DbSink("CAM-01", "video", "unit-test")
    eng = ProcessEngine(load_zone_set("CAM-01"), sink, Rules())
    t0 = datetime(2026, 11, 20, 9, 0, 0)
    seq = [("Z1", 4), (None, 3), ("Z2", 4), (None, 3), ("Z3", 4), (None, 3), ("Z4", 4), (None, 3)]
    t = 0.0
    for z, secs in seq:
        n = int(secs / 0.5)
        for _ in range(n):
            t += 0.5
            cx = (ZONES[int(z[1]) - 1]["points"][0][0] + 120) if z else None
            if z:
                b = (cx - 40, 100, cx + 40, 200)
            else:
                b = (270 + (int(t) % 2), 100, 290, 200)   # far from zones
            eng.process_frame(t0 + timedelta(seconds=t), (1918, 1028), [Det(1, LOADED, 0.9, b)])
    rows = client.get("/api/batches").json()
    assert len(rows) == 1 and rows[0]["status"] == "COMPLETED"
    assert client.get("/api/stats").json()["completed"] == 1
    assert rows[0]["basket_id"].startswith("RCPL-20261120-") and rows[0]["batch_id"].startswith("BATCH-20261120-")
    d = client.get(f"/api/batches/{rows[0]['basket_id']}").json()
    assert len(d["events"]) >= 10 and all(d["zones"][z]["duration_s"] > 0 for z in ("Z1", "Z2", "Z3", "Z4"))
    assert client.get("/api/batches?status=COMPLETED&date_from=2026-11-20&date_to=2026-11-20").json()
    assert client.get("/api/batches?date_from=2030-01-01").json() == []
    rep = client.get("/api/report?date_from=2026-11-20&date_to=2026-11-20").json()
    assert [c["label"] for c in rep["columns"]] == ["Batch ID", "Basket ID", "Zone name", "Last Processed Tank", "Reached Z4",
                                                    "Entry time", "Exit time", "Actual time", "Total Duration",
                                                    "Tracking", "Status"]
    assert [r["zone_name"] for r in rep["rows"]] == ["VIP Tank", "Drain Tank 1", "Drain Tank 2", "Cold Water Tank"]
    assert all(r["basket_id"] == rows[0]["basket_id"] and r["batch_id"] == rows[0]["batch_id"] and r["exit_at"] for r in rep["rows"])
    assert rep["batches"][0]["batch_id"] == rows[0]["batch_id"] and rep["batches"][0]["status"] == "COMPLETED"
    x = client.get("/api/export/excel?date_from=2026-11-20&date_to=2026-11-20")
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Report", "Batch Summary", "Event History"]
    head = [c.value for c in wb["Report"][1]]
    assert head == ["Batch ID", "Basket ID", "Zone name", "Last Processed Tank", "Reached Z4",
           "Entry time", "Exit time", "Actual time", "Total Duration", "Tracking", "Status"]
    assert wb["Report"].max_row == 5 and wb["Report"]["A2"].value == rows[0]["batch_id"] and wb["Report"]["B2"].value == rows[0]["basket_id"]
    assert wb["Batch Summary"].max_row == 2 and wb["Event History"].max_row > 5
    empty = load_workbook(io.BytesIO(client.get("/api/export/excel?date_from=2031-01-01").content))
    assert empty["Report"].max_row == 1


def test_batch_and_basket_ids_are_allocated_without_gaps():
    from app.batch_manager.manager import DbSink
    sink = DbSink("CAM-01", "video", "unit-test-ids")
    when = datetime(2026, 12, 1, 8, 0, 0)
    # join_group = existing BATCH id to join (None => allocate a new BATCH id). Baskets 2 and 4 join the batch of 1 and 3.
    got = []
    for i in range(1, 5):
        join = got[-1][2] if i % 2 == 0 else None
        got.append(sink.create_basket(when, when, 1, 0.9, join, 1 if i % 2 else 2))
    assert [g[1] for g in got] == [f"RCPL-20261201-{n:04d}" for n in (1, 2, 3, 4)]      # basket ids 0001..0004, nothing skipped
    assert got[0][2] == "BATCH-20261201-001" and got[1][2] == got[0][2] and got[2][2] == "BATCH-20261201-002"   # new batch id only when not joining


def test_upload_limits_and_validation(client):
    big = client.post("/api/uploads/init", json=dict(filename="a.mp4", size=2 * 1024 ** 3 + 1))
    assert big.status_code == 413
    assert client.post("/api/uploads/init", json=dict(filename="a.avi", size=10)).status_code == 415
    assert client.post("/api/uploads/init", json=dict(filename="a.mp4", size=0)).status_code == 400
    ok = client.post("/api/uploads/init", json=dict(filename="a.mp4", size=2 * 1024 ** 3)).json()
    assert ok["chunk_size"] == 8 * 1024 * 1024        # 2 GB is accepted, sent as 8 MB chunks


def test_chunked_upload_resume_and_invalid_file(client):
    u = client.post("/api/uploads/init", json=dict(filename="fake.mp4", size=2000)).json()["upload_id"]
    assert client.put(f"/api/uploads/{u}/chunk", params={"offset": 0}, content=b"x" * 1000).json()["received"] == 1000
    r = client.put(f"/api/uploads/{u}/chunk", params={"offset": 0}, content=b"x" * 1000)
    assert r.status_code == 409 and r.json()["detail"]["received"] == 1000        # resume point reported
    assert client.put(f"/api/uploads/{u}/chunk", params={"offset": 1000}, content=b"x" * 2000).status_code == 413
    assert client.post(f"/api/uploads/{u}/complete").status_code == 409            # incomplete
    client.put(f"/api/uploads/{u}/chunk", params={"offset": 1000}, content=b"y" * 1000)
    assert client.post(f"/api/uploads/{u}/complete").status_code == 422            # not a real mp4


def test_unreachable_camera_reports_disconnected_and_can_be_stopped(client):
    import time
    client.put("/api/cameras/CAM-01/zones", json=dict(frame_width=1918, frame_height=1028, zones=ZONES))
    client.put("/api/cameras/CAM-01", json=dict(rtsp_url="rtsp://user:pw@127.0.0.1:1/none"))
    s = client.post("/api/sessions", json=dict(kind="live", camera_id="CAM-01")).json()
    state = None
    for _ in range(40):
        state = client.get(f"/api/sessions/{s['id']}").json()
        if state["state"] == "DISCONNECTED":
            break
        time.sleep(0.5)
    assert state["state"] == "DISCONNECTED" and "pw" not in str(state)
    assert client.post("/api/sessions", json=dict(kind="live", camera_id="CAM-01")).status_code == 409   # no duplicate live session
    client.post(f"/api/sessions/{s['id']}/stop")

    # Wait for the worker to finish before other tests perform backup restore.
    from app.api.sessions import registry
    session = registry.get(s["id"])
    assert session is not None
    session.stop_and_wait(timeout=10)
    assert session.state == "STOPPED"

    client.put("/api/cameras/CAM-01", json=dict(rtsp_url=""))
