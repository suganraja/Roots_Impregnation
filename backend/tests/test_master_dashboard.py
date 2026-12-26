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
