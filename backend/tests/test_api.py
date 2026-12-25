"""API tests: zones persistence, DB persistence + Excel export of real stored rows, uploads, credential masking."""
import io, os
from datetime import datetime
import pytest
from sqlalchemy import select
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from app.core.time_utils import utc_now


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
    classes = {
        " ".join(label.lower().replace("_", " ").replace("-", " ").split())
        for label in h["classes"].values()
    }
    assert classes == {"loaded basket", "unloaded basket"}
    assert len(h["classes"]) == 2


def test_legacy_review_records_complete_after_the_four_video_analysis_zones():
    from types import SimpleNamespace
    from app.batch_manager.queries import _effective_status

    completed_at = datetime(2026, 11, 20, 10, 0, 0)
    visits = [
        SimpleNamespace(zone_id=f"Z{number}", visit_no=1, id=number, exit_at=completed_at)
        for number in range(1, 5)
    ]
    legacy_batch = SimpleNamespace(
        status="NEEDS_REVIEW",
        process_end_at=completed_at,
        visits=visits,
    )

    assert _effective_status(legacy_batch) == "COMPLETED"


def test_global_live_runtime_report_and_camera_contract(client):
    expected_columns = [
        "Batch ID", "Basket ID", "Zone Name", "Last Processed Tank",
        "Required Process Complete", "Entry", "Exit", "Actual",
        "Total Duration", "Tracking", "Status",
    ]
    report = client.get("/api/global-live/runtime/reports")
    assert report.status_code == 200
    assert report.json()["columns"] == expected_columns
    cameras = client.get("/api/global-live/runtime/cameras")
    assert cameras.status_code == 200
    assert [camera["camera_id"] for camera in cameras.json()] == [
        "CAM-01", "CAM-02", "CAM-03", "CAM-04", "CAM-05",
    ]


def test_global_live_identity_review_api(client):
    from app.database.global_live_models import GlobalBasket, GlobalIdentityReview
    from app.database.session import session_scope

    at = utc_now()
    with session_scope() as db:
        basket = GlobalBasket(
            basket_id="BASKET-API-REVIEW",
            batch_id="BATCH-API-REVIEW",
            current_zone="Z1",
            current_camera_id="CAM-01",
            status="ACTIVE",
            tracking_status="LOST",
            first_seen_at=at,
            last_seen_at=at,
            process_state={
                "basket_no": 1,
                "visited_zones": ["Z1"],
                "route": ["Z1"],
                "required_process_complete": False,
            },
        )
        db.add(basket)
        db.flush()
        review = GlobalIdentityReview(
            review_key="API-IDENTITY-REVIEW-TEST",
            review_type="IDENTITY_AMBIGUITY",
            status="PENDING",
            candidate_basket_ids=[basket.basket_id],
            reason="Test camera handoff review",
            evidence={
                "camera_id": "CAM-01",
                "tracker": "test-session:1",
                "zone_id": "Z1",
                "detection": {"confidence": 0.9},
            },
        )
        db.add(review)
        db.flush()
        review_id = review.id

    assert any(row["id"] == review_id for row in client.get(
        "/api/global-live/runtime/identity-reviews"
    ).json())
    assert client.get(
        f"/api/global-live/runtime/identity-reviews/{review_id}"
    ).json()["status"] == "PENDING"
    resolved = client.post(
        f"/api/global-live/runtime/identity-reviews/{review_id}/confirm",
        json={"basket_id": "BASKET-API-REVIEW"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "CONFIRMED"

    with session_scope() as db:
        rejected_review = GlobalIdentityReview(
            review_key="API-IDENTITY-REVIEW-REJECT-TEST",
            review_type="IDENTITY_AMBIGUITY",
            status="PENDING",
            candidate_basket_ids=[],
            reason="Uncertain handoff rejected by operator",
            evidence={"camera_id": "CAM-02", "tracker": "reject-session:1", "zone_id": "Z3"},
        )
        db.add(rejected_review)
        db.flush()
        rejected_id = rejected_review.id
    rejected = client.post(
        f"/api/global-live/runtime/identity-reviews/{rejected_id}/reject"
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "REJECTED"


def test_global_live_identity_review_read_requires_admin(client):
    from conftest import make_user

    make_user("t_user_identity_review", "USER")
    user_login = client.post(
        "/api/auth/login",
        json={"username": "t_user_identity_review", "password": "Passw0rd!x"},
    )
    assert user_login.status_code == 200
    try:
        assert client.get(
            "/api/global-live/runtime/identity-reviews"
        ).status_code == 403
        assert client.get(
            "/api/global-live/runtime/identity-reviews/1"
        ).status_code == 403
        assert client.post(
            "/api/global-live/runtime/identity-reviews/1/confirm",
            json={"basket_id": "BASKET-API-REVIEW"},
        ).status_code == 403
        assert client.post(
            "/api/global-live/runtime/identity-reviews/1/reject"
        ).status_code == 403
    finally:
        admin_login = client.post(
            "/api/auth/login",
            json={"username": "t_admin", "password": "Passw0rd!x"},
        )
        assert admin_login.status_code == 200


def test_global_live_lifo_hold_is_exposed_in_basket_api(client):
    from app.database.global_live_models import GlobalBasket
    from app.database.session import session_scope

    at = utc_now()
    basket_id = "BASKET-LIFO-HOLD-API"
    with session_scope() as db:
        db.add(GlobalBasket(
            basket_id=basket_id,
            batch_id=None,
            current_zone="Z1",
            current_camera_id="CAM-01",
            status="ACTIVE",
            tracking_status="LIFO_HOLD",
            review_required=False,
            review_reason="Slot 1 exited before slot 2.",
            first_seen_at=at,
            last_seen_at=at,
            process_state={
                "basket_no": 1,
                "visited_zones": ["Z1"],
                "route": ["Z1"],
                "required_process_complete": False,
                "z1_lifo_violation": {
                    "observed_at": at.isoformat(),
                    "reason": "Slot 1 exited before slot 2.",
                },
            },
        ))

    response = client.get(
        f"/api/global-live/runtime/baskets/{basket_id}"
    )
    assert response.status_code == 200
    assert response.json()["tracking_status"] == "LIFO_HOLD"
    assert response.json()["process_hold"]["reason"] == "Slot 1 exited before slot 2."
    assert response.json()["process_hold_reason"] == "Slot 1 exited before slot 2."


def test_global_live_route_alternatives_and_factory_capacity_contract(client, monkeypatch):
    from uuid import uuid4
    from app.database.global_live_models import GlobalBasket, GlobalZoneCapacity
    from app.database.session import session_scope
    from app.services.global_live_coordinator import global_live_coordinator

    monkeypatch.setattr(global_live_coordinator, "_zone_available", lambda _zone_id: True)

    basket_id = f"BASKET-HISTORIC-{uuid4().hex}"
    at = utc_now()
    with session_scope() as db:
        db.add(GlobalBasket(
            basket_id=basket_id,
            batch_id=None,
            current_zone="Z1",
            status="ACTIVE",
            tracking_status="TRACKING",
            first_seen_at=at,
            last_seen_at=at,
            process_state={
                "basket_no": 1,
                "visited_zones": ["Z1"],
                "route": ["Z1"],
                "required_process_zones": ["Z6", "Z7"],
                "required_process_complete": False,
            },
        ))
        db.add(GlobalZoneCapacity(
            zone_id="Z4", capacity=8, occupied=7, updated_at=at,
        ))

    detail = client.get(
        f"/api/global-live/runtime/baskets/{basket_id}"
    )
    assert detail.status_code == 200
    assert detail.json()["required_process_zones"] == ["Z6", "Z7"]
    assert detail.json()["route_configuration_error"] is None      # Z6 + Z7 allowed
    report_rows = client.get("/api/global-live/runtime/reports").json()["rows"]
    invalid_route_row = next(row for row in report_rows if row["Basket ID"] == basket_id)
    assert invalid_route_row["Status"] == "PENDING"
    assert invalid_route_row["Required Process Complete"] == "NO"
    invalid_update = client.put(
        f"/api/global-live/runtime/baskets/{basket_id}/route",
        json={"required_zones": ["Z6", "Z7"]},
    )
    assert invalid_update.status_code == 200
    with session_scope() as db:
        stored = db.scalar(select(GlobalBasket).where(
            GlobalBasket.basket_id == basket_id,
        ))
        legacy_capacity = db.get(GlobalZoneCapacity, "Z4")
        assert stored.process_state["required_process_zones"] == ["Z6", "Z7"]
        assert legacy_capacity.capacity == 8
        assert legacy_capacity.occupied == 7

    occupancy = client.get("/api/global-live/runtime/zones/occupancy")
    assert occupancy.status_code == 200
    capacities = {row["zone_id"]: row for row in occupancy.json()}
    assert {
        zone: capacities[zone]["capacity"]
        for zone in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7")
    } == {"Z1": 2, "Z2": 1, "Z3": 1, "Z4": 1, "Z5": 1, "Z6": 1, "Z7": 1}
    assert all(capacities[zone]["capacity_configured"] for zone in capacities)

    capacity_update = client.put(
        "/api/global-live/runtime/process/capacity/Z4",
        json={"capacity": 1},
    )
    assert capacity_update.status_code == 200
    assert capacity_update.json()["capacity_configured"] is True
    assert capacity_update.json()["updated_by"] is None
    assert capacity_update.json()["updated_at"] is None
    with session_scope() as db:
        assert db.get(GlobalZoneCapacity, "Z4").capacity == 8


def test_factory_capacity_noop_does_not_publish_websocket_event(client, monkeypatch):
    from app.websocket.hub import hub

    events = []
    monkeypatch.setattr(hub, "publish", events.append)

    response = client.put(
        "/api/global-live/runtime/process/capacity/Z4",
        json={"capacity": 1},
    )

    assert response.status_code == 200
    assert response.json()["capacity_configured"] is True
    assert response.json()["updated_by"] is None
    assert response.json()["updated_at"] is None
    assert events == []


def test_global_live_zone_availability_is_audited(client):
    updated = client.put(
        "/api/global-live/runtime/process/availability/Z4",
        json={"status": "CLEANING", "reason": "Scheduled maintenance"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "CLEANING"
    availability = client.get("/api/global-live/runtime/process/availability").json()
    assert next(row for row in availability if row["zone_id"] == "Z4")["status"] == "CLEANING"
    history = client.get(
        "/api/global-live/runtime/process/availability/history"
    ).json()
    assert any(row["zone_id"] == "Z4" and row["reason"] == "Scheduled maintenance" for row in history)


def test_global_live_websocket_broadcast(client):
    from app.websocket.hub import hub

    with client.websocket_connect("/ws") as websocket:
        hub.publish({
            "type": "global_live",
            "event": "identity_review",
            "review_id": 92831,
        })
        message = websocket.receive_json()
    assert message == {
        "type": "global_live",
        "event": "identity_review",
        "review_id": 92831,
    }


def test_zone_save_and_restore(client):
    r = client.put("/api/cameras/CAM-01/zones", json=dict(frame_width=1918, frame_height=1028, zones=ZONES))
    assert r.status_code == 200
    legacy_zones = client.get("/api/cameras/CAM-01/zones").json()["zones"]
    assert legacy_zones
    assert all("capacity" not in zone and "capacity_configured" not in zone for zone in legacy_zones)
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
    assert [c["label"] for c in rep["columns"]] == ["Batch ID", "Basket ID", "Zone name", "Last Processed Tank", "Entered configured process zone",
                                                    "Entry time", "Exit time", "Actual time", "Total Duration",
                                                    "Tracking", "Status"]
    assert [r["zone_name"] for r in rep["rows"]] == ["VIP Tank", "Drain Tank 1", "Drain Tank 2", "Cold Water 1"]
    assert all(r["basket_id"] == rows[0]["basket_id"] and r["batch_id"] == rows[0]["batch_id"] and r["exit_at"] for r in rep["rows"])
    assert rep["batches"][0]["batch_id"] == rows[0]["batch_id"] and rep["batches"][0]["status"] == "COMPLETED"
    assert rep["batches"][0]["reached_final_tank_count"] == 1
    x = client.get("/api/export/excel?date_from=2026-11-20&date_to=2026-11-20")
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Report", "Batch Summary", "Event History"]
    head = [c.value for c in wb["Report"][1]]
    assert head == ["Batch ID", "Basket ID", "Zone name", "Last Processed Tank", "Entered configured process zone",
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
    overflow = client.put(
        f"/api/uploads/{u}/chunk",
        params={"offset": 1000},
        content=iter([b"x" * 500, b"x" * 1500]),
    )
    assert overflow.status_code == 413
    from app.database.models import VideoJob
    from app.database.session import session_scope
    with session_scope() as db:
        upload_path = db.get(VideoJob, u).path
    assert os.path.getsize(upload_path) == 1000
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
    assert session.stop_and_wait(timeout=10) is True
    assert session.state == "STOPPED"

    client.put("/api/cameras/CAM-01", json=dict(rtsp_url=""))
