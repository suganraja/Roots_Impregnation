"""Tests for Master Dashboard API: overview ranges, cleaning verification workflow & RBAC,
alert lifecycle actions, and production targets."""
from __future__ import annotations

from conftest import login_client, make_user


def _setup_app():
    from app.database.session import init_db
    from app.main import app

    init_db()
    make_user("md_operator", "USER")
    make_user("md_admin", "ADMIN")
    return app


def test_master_dashboard_overview_and_ranges():
    app = _setup_app()
    client = login_client(app, "md_operator")

    for rkey in ("today", "yesterday", "7d", "30d", "this_month", "prev_month"):
        resp = client.get(f"/api/master-dashboard/overview?range={rkey}")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["range"] == rkey
        assert "system_status" in data
        assert data["system_status"]["backend_ok"] is True
        assert "kpis" in data
        assert "production_efficiency_pct" in data["kpis"]
        assert "active_critical_alerts" in data["kpis"]
        assert "production_overview" in data
        assert "last_7_days" in data
        assert len(data["last_7_days"]) == 7
        assert "tank_occupancy" in data
        assert len(data["tank_occupancy"]) == 7
        assert "basket_traceability" in data
        assert "cleaning_workflows" in data
        assert {w["zone_id"] for w in data["cleaning_workflows"]} == {"Z1", "Z4", "Z5", "Z6", "Z7"}

    xlsx_resp = client.get("/api/master-dashboard/export.xlsx?range=today")
    assert xlsx_resp.status_code == 200
    assert "spreadsheetml.sheet" in xlsx_resp.headers.get("content-type", "")
    assert len(xlsx_resp.content) > 100

    bad = client.get("/api/master-dashboard/overview?range=custom&date_from=2026-12-26&date_to=2026-12-20")
    assert bad.status_code == 422


def test_cleaning_verification_workflow_and_rbac():
    app = _setup_app()
    op_client = login_client(app, "md_operator")
    admin_client = login_client(app, "md_admin")

    # Reset Z1 first
    r = op_client.post("/api/master-dashboard/cleaning/Z1/step", json={"step": "reset"})
    assert r.status_code == 200

    # Operator cannot verify before drain/wash/rinse/refill
    r = op_client.post("/api/master-dashboard/cleaning/Z1/step", json={"step": "operator_verify"})
    assert r.status_code == 400

    for step in ("drain", "wash", "wash_evidence", "rinse", "refill"):
        r = op_client.post("/api/master-dashboard/cleaning/Z1/step", json={"step": step, "completed": True})
        assert r.status_code == 200, r.text

    r = op_client.post("/api/master-dashboard/cleaning/Z1/step", json={"step": "operator_verify"})
    assert r.status_code == 200
    assert r.json()["status"] == "AWAITING_APPROVAL"

    # Operator cannot supervisor_approve
    r = op_client.post("/api/master-dashboard/cleaning/Z1/step", json={"step": "supervisor_approve"})
    assert r.status_code == 403

    # Admin can supervisor_approve
    r = admin_client.post("/api/master-dashboard/cleaning/Z1/step", json={"step": "supervisor_approve"})
    assert r.status_code == 200
    assert r.json()["status"] == "APPROVED"
    assert r.json()["supervisor_approved_by"] == "md_admin"


def test_alert_lifecycle_and_targets():
    app = _setup_app()
    op_client = login_client(app, "md_operator")
    admin_client = login_client(app, "md_admin")

    # Alert acknowledge -> escalate -> resolve
    base = {
        "alert_key": "WATER_OVERDUE:Z4",
        "alert_type": "WATER_OVERDUE",
        "severity": "CRITICAL",
        "zone_id": "Z4",
        "message": "Cold Water 1 overdue",
    }
    r1 = op_client.post("/api/master-dashboard/alerts/action", json={**base, "action": "acknowledge"})
    assert r1.status_code == 200
    assert r1.json()["status"] == "ACKNOWLEDGED"

    r2 = op_client.post(
        "/api/master-dashboard/alerts/action",
        json={**base, "action": "escalate", "escalation_reason": "Needs supervisor"},
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "ESCALATED"

    r3 = op_client.post("/api/master-dashboard/alerts/action", json={**base, "action": "resolve"})
    assert r3.status_code == 200
    assert r3.json()["status"] == "RESOLVED"

    hist = op_client.get("/api/master-dashboard/alerts/history")
    assert hist.status_code == 200
    assert any(item["alert_key"] == "WATER_OVERDUE:Z4" and item["status"] == "RESOLVED" for item in hist.json()["items"])

    # Production target RBAC
    assert op_client.put("/api/master-dashboard/targets", json={"period_key": "today", "target_baskets": 50}).status_code == 403
    t_resp = admin_client.put(
        "/api/master-dashboard/targets",
        json={"period_key": "today", "target_baskets": 60, "target_cycle_time_s": 720},
    )
    assert t_resp.status_code == 200
    assert t_resp.json()["target_baskets"] == 60


def test_overdue_baskets_and_water_change_due_summaries():
    from datetime import timedelta
    from app.core.time_utils import utc_now
    from app.database.global_live_models import (
        GlobalBasket,
        GlobalZoneDurationLimit,
        GlobalZoneVisit,
        TankWaterConfig,
        TankWaterCycle,
    )
    from app.database.session import session_scope

    app = _setup_app()
    client = login_client(app, "md_admin")
    now = utc_now().replace(tzinfo=None)

    with session_scope() as db:
        db.add(GlobalZoneDurationLimit(zone_id="Z1", limit_s=60.0, updated_by="md_admin", updated_at=now))
        b_active = GlobalBasket(
            basket_id="OVD-BS-001",
            batch_id="OVD-BT-001",
            status="ACTIVE",
            current_zone="Z1",
            current_camera_id="CAM-01",
            first_seen_at=now - timedelta(minutes=5),
            last_seen_at=now,
        )
        b_done = GlobalBasket(
            basket_id="CMP-BS-002",
            batch_id="OVD-BT-002",
            status="COMPLETED",
            current_zone="Z1",
            current_camera_id="CAM-01",
            first_seen_at=now - timedelta(minutes=20),
            last_seen_at=now - timedelta(minutes=10),
            completed_at=now - timedelta(minutes=10),
        )
        db.add_all([b_active, b_done])
        db.flush()
        db.add(GlobalZoneVisit(
            global_basket_id=b_active.id,
            camera_id="CAM-01",
            zone_id="Z1",
            visit_no=1,
            entry_at=now - timedelta(minutes=5),
            exit_at=None,
        ))
        db.add(GlobalZoneVisit(
            global_basket_id=b_done.id,
            camera_id="CAM-01",
            zone_id="Z1",
            visit_no=1,
            entry_at=now - timedelta(minutes=20),
            exit_at=now - timedelta(minutes=10),
            duration_s=600.0,
        ))

        # Reset any prior Z1 cleaning confirmation from earlier tests in the shared temp DB
        prior_z1 = db.query(CleaningVerification).filter(CleaningVerification.zone_id == "Z1").first() if False else None
        from app.database.models_ext import CleaningVerification
        db.query(CleaningVerification).filter(CleaningVerification.zone_id == "Z1").delete()
        # Configure Z1 (overdue by 2 days) and Z4 (upcoming in 2 days); leave Z5/Z6/Z7 unconfigured
        db.add(TankWaterConfig(zone_id="Z1", replacement_duration_s=86400.0, warning_lead_s=3600.0, updated_by="md_admin", updated_at=now))
        db.add(TankWaterConfig(zone_id="Z4", replacement_duration_s=3 * 86400.0, warning_lead_s=3600.0, updated_by="md_admin", updated_at=now))
        db.add(TankWaterCycle(
            zone_id="Z1",
            camera_id="CAM-01",
            state="WATER_FILLED",
            cycle_started_at=now - timedelta(days=3),
            refill_completed_at=now - timedelta(days=3),
        ))
        db.add(TankWaterCycle(
            zone_id="Z4",
            camera_id="CAM-03",
            state="WATER_FILLED",
            cycle_started_at=now - timedelta(days=1),
            refill_completed_at=now - timedelta(days=1),
        ))

    resp = client.get("/api/master-dashboard/overview?range=today")
    assert resp.status_code == 200
    body = resp.json()

    ovd = body["overdue_summary"]
    assert ovd["overdue_basket_count"] == 1
    assert ovd["affected_batch_count"] == 1
    assert ovd["most_delayed"]["basket_id"] == "OVD-BS-001"
    assert all(item["basket_id"] != "CMP-BS-002" for item in ovd["items"])

    wc = body["water_change_summary"]
    assert [item["zone_id"] for item in wc["items"]] == ["Z1", "Z4", "Z5", "Z6", "Z7"]
    assert wc["tanks_due_count"] == 1
    assert wc["overdue_count"] == 1
    assert wc["upcoming_count"] == 1
    by_zone = {item["zone_id"]: item for item in wc["items"]}
    assert by_zone["Z1"]["status"] == "OVERDUE"
    assert by_zone["Z4"]["status"] == "UPCOMING"
    assert by_zone["Z5"]["status"] == "NOT_CONFIGURED"
    assert "Z2" not in by_zone and "Z3" not in by_zone


def test_tank_duration_monitoring_exact_statuses_and_reentry():
    from datetime import timedelta
    from app.api.master_dashboard import compute_visit_duration_status
    from app.core.time_utils import utc_now
    from app.database.global_live_models import GlobalBasket, GlobalZoneDurationLimit, GlobalZoneVisit
    from app.database.session import session_scope

    # Unit checks for all 7 exact duration/status rules (30 min = 1800s)
    t0 = utc_now().replace(tzinfo=None)
    assert compute_visit_duration_status(t0 - timedelta(minutes=30), t0, 1800.0, t0)["status"] == "COMPLETED_ON_TIME"
    early = compute_visit_duration_status(t0 - timedelta(minutes=25), t0, 1800.0, t0)
    assert early["status"] == "EARLY_EXIT" and early["diff_s"] == 300.0
    late = compute_visit_duration_status(t0 - timedelta(minutes=35), t0, 1800.0, t0)
    assert late["status"] == "COMPLETED_LATE" and late["diff_s"] == 300.0
    ovd = compute_visit_duration_status(t0 - timedelta(minutes=40), None, 1800.0, t0)
    assert ovd["status"] == "OVERDUE" and ovd["diff_s"] == 600.0
    lim = compute_visit_duration_status(t0 - timedelta(minutes=30), None, 1800.0, t0)
    assert lim["status"] == "LIMIT_REACHED" and lim["diff_s"] == 0.0
    inp = compute_visit_duration_status(t0 - timedelta(minutes=10), None, 1800.0, t0)
    assert inp["status"] == "IN_PROGRESS" and inp["diff_s"] == 1200.0
    nc = compute_visit_duration_status(t0 - timedelta(minutes=10), None, None, t0)
    assert nc["status"] == "NOT_CONFIGURED" and nc["diff_s"] is None

    # End-to-end API test with re-entry, multiple tanks, and missing limit
    app = _setup_app()
    client = login_client(app, "md_admin")
    with session_scope() as db:
        db.query(GlobalZoneVisit).delete()
        db.query(GlobalBasket).delete()
        db.query(GlobalZoneDurationLimit).delete()
        db.add(GlobalZoneDurationLimit(zone_id="Z1", limit_s=1800.0, updated_by="md_admin", updated_at=t0))
        # Z2 intentionally left NOT_CONFIGURED
        b1 = GlobalBasket(basket_id="DUR-BS-1", batch_id="DUR-BT-1", status="ACTIVE", current_zone="Z1", first_seen_at=t0 - timedelta(hours=2), last_seen_at=t0)
        b2 = GlobalBasket(basket_id="DUR-BS-2", batch_id="DUR-BT-1", status="ACTIVE", current_zone="Z2", first_seen_at=t0 - timedelta(minutes=15), last_seen_at=t0)
        db.add_all([b1, b2])
        db.flush()
        # b1 visit 1: Z1 early exit (25m)
        db.add(GlobalZoneVisit(global_basket_id=b1.id, camera_id="CAM-01", zone_id="Z1", visit_no=1, entry_at=t0 - timedelta(minutes=90), exit_at=t0 - timedelta(minutes=65), duration_s=1500.0))
        # b1 visit 2: Z1 re-entry, still active & overdue (40m)
        db.add(GlobalZoneVisit(global_basket_id=b1.id, camera_id="CAM-01", zone_id="Z1", visit_no=2, entry_at=t0 - timedelta(minutes=40), exit_at=None))
        # b2 visit 1: Z2 not configured
        db.add(GlobalZoneVisit(global_basket_id=b2.id, camera_id="CAM-01", zone_id="Z2", visit_no=1, entry_at=t0 - timedelta(minutes=15), exit_at=None))

    resp = client.get("/api/master-dashboard/tank-duration-monitoring?page=1&page_size=10")
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"]["total_visits"] == 3
    assert data["summary"]["early_exits"] == 1
    assert data["summary"]["currently_overdue"] == 1
    assert len(data["tank_summary"]) == 7
    alt_zones = {t["zone_id"]: t["is_alternative"] for t in data["tank_summary"]}
    assert alt_zones["Z6"] is True and alt_zones["Z7"] is True and alt_zones["Z1"] is False
    statuses = {(r["basket_id"], r["visit_no"]): r["status"] for r in data["items"]}
    assert statuses[("DUR-BS-1", 1)] == "EARLY_EXIT"
    assert statuses[("DUR-BS-1", 2)] == "OVERDUE"
    assert statuses[("DUR-BS-2", 1)] == "NOT_CONFIGURED"


def test_reports_summary_batch_report_and_excel_export():
    from io import BytesIO
    from openpyxl import load_workbook

    app = _setup_app()
    client = login_client(app, "md_admin")

    # Seeded by previous test or fresh: ensure we test against DUR-BT-1 if present, or seed if isolated
    resp = client.get("/api/reports/summary")
    assert resp.status_code == 200
    summary = resp.json()
    assert "totals" in summary
    assert summary["totals"]["baskets"] >= 2
    assert summary["totals"]["batches"] >= 1

    br = client.get("/api/batch-reports/DUR-BT-1")
    assert br.status_code == 200
    br_json = br.json()
    assert br_json["batch_id"] == "DUR-BT-1"
    assert br_json["summary"]["total_baskets"] >= 2
    assert br_json["summary"]["total_tank_visits"] >= 3

    missing = client.get("/api/batch-reports/DOES-NOT-EXIST-999")
    assert missing.status_code == 404

    xlsx_resp = client.get("/api/master-dashboard/tank-duration-monitoring/export")
    assert xlsx_resp.status_code == 200
    assert "spreadsheetml.sheet" in xlsx_resp.headers.get("content-type", "")
    wb = load_workbook(BytesIO(xlsx_resp.content))
    ws = wb.active
    headers = [ws.cell(row=1, column=c).value for c in range(1, 10)]
    assert headers == [
        "Batch ID",
        "Basket ID",
        "Tank / Zone",
        "Entry Date & Time",
        "Exit Date & Time",
        "Actual Duration",
        "Configured Time Limit",
        "Time Difference",
        "Status",
    ]
    assert ws.max_row >= 4

    batch_xlsx = client.get("/api/batch-reports/DUR-BT-1/xlsx")
    assert batch_xlsx.status_code == 200
    assert "spreadsheetml.sheet" in batch_xlsx.headers.get("content-type", "")

    # Basket details endpoint for Global LIVE baskets (re-entry + ongoing visit)
    basket_resp = client.get("/api/baskets/DUR-BS-1")
    assert basket_resp.status_code == 200
    basket_json = basket_resp.json()
    assert basket_json["basket_id"] == "DUR-BS-1"
    assert basket_json["batch_id"] == "DUR-BT-1"
    assert basket_json["total_visits"] == 2
    assert len(basket_json["visits"]) == 2
    assert basket_json["visits"][0]["exit_at"] is not None
    assert basket_json["visits"][1]["exit_at"] is None
    assert basket_json["visits"][1]["running"] is True
    assert any(a["batch_id"] == "DUR-BT-1" for a in basket_json["batch_assignments"])

    missing_basket = client.get("/api/baskets/DOES-NOT-EXIST-999")
    assert missing_basket.status_code == 404

    from fastapi.testclient import TestClient
    unauth_client = TestClient(app)
    assert unauth_client.get("/api/baskets/DUR-BS-1").status_code == 401


def test_evidence_management_pairing_timeline_verify_and_exports(tmp_path):
    from io import BytesIO
    from pathlib import Path
    import zipfile
    from datetime import timedelta
    from PIL import Image
    from openpyxl import load_workbook
    from app.core.config import get_settings
    from app.core.time_utils import utc_now
    from app.database.global_live_models import BasketImageEvidence
    from app.database.session import session_scope

    app = _setup_app()
    client = login_client(app, "md_admin")

    data_dir = Path(get_settings().data_dir)
    ev_dir = data_dir / "evidence" / "test_basket"
    ev_dir.mkdir(parents=True, exist_ok=True)
    img1_path = ev_dir / "ev_entry_z1.jpg"
    img2_path = ev_dir / "ev_exit_z1.jpg"
    Image.new("RGB", (64, 48), color=(252, 92, 2)).save(img1_path, format="JPEG")
    Image.new("RGB", (64, 48), color=(23, 23, 23)).save(img2_path, format="JPEG")

    t0 = utc_now().replace(tzinfo=None)
    with session_scope() as db:
        db.query(BasketImageEvidence).delete()
        e1 = BasketImageEvidence(
            basket_id="EV-BS-1", batch_id="EV-BT-1", camera_id="CAM-01", zone_id="Z1",
            visit_no=1, event_type="ZONE_ENTER", event_key="ev-key-1",
            captured_at=t0 - timedelta(minutes=10), file_path=str(img1_path),
            capture_status="SAVED", width=64, height=48,
        )
        e2 = BasketImageEvidence(
            basket_id="EV-BS-1", batch_id="EV-BT-1", camera_id="CAM-01", zone_id="Z1",
            visit_no=1, event_type="ZONE_EXIT", event_key="ev-key-2",
            captured_at=t0 - timedelta(minutes=5), file_path=str(img2_path),
            capture_status="SAVED", width=64, height=48,
        )
        e3 = BasketImageEvidence(
            basket_id="EV-BS-1", batch_id="EV-BT-1", camera_id="CAM-01", zone_id="Z2",
            visit_no=1, event_type="ZONE_ENTER", event_key="ev-key-3",
            captured_at=t0 - timedelta(minutes=2), file_path=str(ev_dir / "missing.jpg"),
            capture_status="SAVED", width=64, height=48,
        )
        e4 = BasketImageEvidence(
            basket_id="EV-BS-OTHER", batch_id="EV-BT-2", camera_id="CAM-02", zone_id="Z3",
            visit_no=1, event_type="ZONE_ENTER", event_key="ev-key-4",
            captured_at=t0 - timedelta(minutes=1), file_path=str(img1_path),
            capture_status="SAVED", width=64, height=48,
        )
        db.add_all([e1, e2, e3, e4])
        db.flush()
        id1, id2, id3 = e1.id, e2.id, e3.id

    lst = client.get("/api/global-live/evidence/list?q=EV-BS-1")
    assert lst.status_code == 200
    lj = lst.json()
    assert lj["summary"]["total_images"] == 4
    assert lj["summary"]["filtered_captures"] == 3
    assert lj["summary"]["baskets_with_evidence"] == 2

    pairs = client.get("/api/global-live/evidence/baskets/EV-BS-1/pairs")
    assert pairs.status_code == 200
    pj = pairs.json()["pairs"]
    assert len(pj) == 2
    assert pj[0]["zone_id"] == "Z1" and pj[0]["pair_status"] == "PAIRED EVIDENCE"
    assert pj[1]["zone_id"] == "Z2" and pj[1]["pair_status"] == "EXIT EVIDENCE NOT AVAILABLE"
    assert all(p["basket_id"] == "EV-BS-1" for p in pj)

    tl = client.get("/api/global-live/evidence/baskets/EV-BS-1/timeline")
    assert tl.status_code == 200
    assert tl.json()["total"] == 3
    assert [x["event_label"] for x in tl.json()["items"]] == ["ENTRY", "EXIT", "ENTRY"]

    v1 = client.get(f"/api/global-live/evidence/{id1}/verify")
    assert v1.status_code == 200
    assert v1.json()["verification_status"] == "SAVED SUCCESSFULLY"
    assert len(v1.json()["sha256"]) == 64

    v3 = client.get(f"/api/global-live/evidence/{id3}/verify")
    assert v3.status_code == 200
    assert v3.json()["verification_status"] == "MISSING EVIDENCE"

    img_dl = client.get(f"/api/global-live/evidence/image/{id1}?download=1")
    assert img_dl.status_code == 200
    assert "attachment" in img_dl.headers.get("content-disposition", "")

    csv_resp = client.get("/api/global-live/evidence/export.csv?q=EV-BS-1")
    assert csv_resp.status_code == 200
    assert "Evidence ID,Basket ID,Batch ID" in csv_resp.text

    xlsx_resp = client.get("/api/global-live/evidence/export.xlsx?q=EV-BS-1")
    assert xlsx_resp.status_code == 200
    wb = load_workbook(BytesIO(xlsx_resp.content))
    assert wb.active.max_row == 4

    zip_resp = client.post("/api/global-live/evidence/export.zip", json={"evidence_ids": [id1, id2]})
    assert zip_resp.status_code == 200
    with zipfile.ZipFile(BytesIO(zip_resp.content)) as zf:
        assert len(zf.namelist()) == 2
