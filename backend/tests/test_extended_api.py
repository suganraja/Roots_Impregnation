"""Tests for the added production modules: auth hardening, RBAC on every new route, shifts, reports, audit,
settings, backup/restore, notifications, help, profile, live connection."""
from datetime import datetime, date, timezone
import pytest
from fastapi.testclient import TestClient
from conftest import make_user, login_client
from app.core.time_utils import IST, to_ist, utc_now


@pytest.fixture(scope="module")
def app():
    from app.main import app
    with TestClient(app):              # runs lifespan (init_db etc.)
        make_user("t_super", "SUPER_ADMIN")
        aid = make_user("t_admin2", "ADMIN")
        make_user("t_user", "USER", created_by=aid)
        yield app


@pytest.fixture(scope="module")
def sup(app): return login_client(app, "t_super")
@pytest.fixture(scope="module")
def adm(app): return login_client(app, "t_admin2")
@pytest.fixture(scope="module")
def usr(app): return login_client(app, "t_user")


def test_utc_now_preserves_naive_utc_storage_and_ist_display():
    timestamp = utc_now()
    assert timestamp.tzinfo is None
    assert timestamp.replace(tzinfo=timezone.utc).astimezone(IST).utcoffset().total_seconds() == 19800
    assert to_ist("2026-10-05T00:00:00Z").isoformat() == "2026-10-05T05:30:00+05:30"


# ---------- RBAC matrix: every new route, every role ----------
SUPER_ONLY = ["/api/audit", "/api/settings", "/api/backup"]
PRIVILEGED_ONLY = ["/api/connection"]
ALL_AUTH = ["/api/shifts", "/api/reports/summary", "/api/notifications", "/api/notifications/unread-count",
            "/api/help/articles", "/api/help/tickets", "/api/profile"]


def test_unauthenticated_everything_401(app):
    c = TestClient(app)
    for path in SUPER_ONLY + ALL_AUTH:
        assert c.get(path).status_code == 401, path


@pytest.mark.parametrize("path", SUPER_ONLY)
def test_super_admin_only_routes(path, sup, adm, usr):
    assert usr.get(path).status_code == 403
    assert adm.get(path).status_code == 403
    assert sup.get(path).status_code == 200


@pytest.mark.parametrize("path", PRIVILEGED_ONLY)
def test_privileged_routes(path, sup, adm, usr):
    assert usr.get(path).status_code == 403
    assert adm.get(path).status_code == 200
    assert sup.get(path).status_code == 200


@pytest.mark.parametrize("path", ALL_AUTH)
def test_all_roles_routes(path, sup, adm, usr):
    for c in (sup, adm, usr):
        assert c.get(path).status_code == 200, path


# ---------- auth hardening ----------
def test_login_short_window_rate_limit_and_audit(app):
    from app.api.auth import reset_rate_limits
    reset_rate_limits()
    c = TestClient(app)
    for _ in range(10):
        assert c.post("/api/auth/login", json=dict(username="t_user", password="wrong")).status_code == 401
    r = c.post("/api/auth/login", json=dict(username="t_user", password="Passw0rd!x"))
    assert r.status_code == 429 and "Retry-After" in r.headers
    reset_rate_limits()
    assert c.post("/api/auth/login", json=dict(username="t_user", password="Passw0rd!x")).status_code == 200


def test_logout_revokes_session_server_side(app):
    c = login_client(app, "t_user")
    old_cookie = c.cookies.get("rcpl_session")
    assert c.get("/api/auth/me").status_code == 200
    assert c.post("/api/auth/logout").status_code == 200
    replay = TestClient(app)
    replay.cookies.set("rcpl_session", old_cookie)           # attacker re-uses the stolen cookie
    assert replay.get("/api/auth/me").status_code == 401


def test_security_headers(app):
    r = TestClient(app).get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"


# ---------- audit log protection ----------
def test_audit_is_append_only(sup):
    from app.database.session import session_scope
    from sqlalchemy import text
    with pytest.raises(Exception):
        with session_scope() as db:
            db.execute(text("DELETE FROM audit_logs"))
    with pytest.raises(Exception):
        with session_scope() as db:
            db.execute(text("UPDATE audit_logs SET action='X'"))
    d = sup.get("/api/audit?action=LOGIN").json()
    assert d["total"] >= 1 and all(i["action"] == "LOGIN" for i in d["items"])
    assert sup.get("/api/audit/export.csv").headers["content-type"].startswith("text/csv")


# ---------- shifts ----------
def test_shift_crud_validation_and_overlap(sup, adm, usr):
    assert usr.post("/api/shifts", json=dict(name="A", start_time="06:00", end_time="14:00")).status_code == 403
    assert adm.post("/api/shifts", json=dict(name="A", start_time="06:00", end_time="14:00")).status_code == 201
    assert adm.post("/api/shifts", json=dict(name="Bad", start_time="25:00", end_time="14:00")).status_code == 422
    assert adm.post("/api/shifts", json=dict(name="Over", start_time="13:00", end_time="15:00")).status_code == 409
    assert adm.post("/api/shifts", json=dict(name="A", start_time="14:00", end_time="22:00")).status_code == 409
    r = adm.post("/api/shifts", json=dict(name="C", start_time="22:00", end_time="06:00"))
    assert r.status_code == 201 and r.json()["crosses_midnight"] is True
    h = usr.post("/api/shifts/handovers", json=dict(shift_id=r.json()["id"], handover_date="2026-10-05", notes="Tank 2 checked"))
    assert h.status_code == 201
    assert usr.get("/api/shifts/handovers").json()[0]["author"] == "t_user"


def _seed_batches():
    from app.database.models import Batch, ZoneVisit
    from app.database.session import session_scope
    with session_scope() as db:
        for i, (hr, status) in enumerate([(8, "COMPLETED"), (9, "COMPLETED"), (23, "NEEDS_REVIEW")]):
            t = datetime(2026, 10, 5, hr, 0)
            b = Batch(batch_id=f"RCPL-TEST-{i}", group_id="BATCH-TEST-1", first_detected_at=t, process_start_at=t,
                      process_end_at=datetime(2026, 10, 5, hr, 30) if status == "COMPLETED" else None,
                      total_duration_s=1800 if status == "COMPLETED" else None, status=status)
            db.add(b)
            db.flush()
            db.add(ZoneVisit(batch_pk=b.id, zone_id="Z1", visit_no=1, entry_at=t, exit_at=t.replace(minute=10), duration_s=600))


def test_reports_and_shift_mapping(sup, usr):
    _seed_batches()
    d = usr.get("/api/reports/summary?date_from=2026-10-05&date_to=2026-10-05").json()
    assert d["totals"]["baskets"] == 3 and d["totals"]["completed"] == 2
    assert "reached_final_tank" in d["totals"]
    assert "reached_final_tank_count" not in d["totals"]
    assert d["totals"]["active"] == 1 and d["totals"]["incomplete"] == 0
    assert "needs_review" not in d["totals"]
    assert d["totals"]["avg_duration_s"] == 1800 and d["series"][0]["period"] == "2026-10-05"
    z1 = next(z for z in d["zones"] if z["zone_id"] == "Z1")
    assert z1["visits"] == 3 and z1["avg_dwell_s"] == 600
    by_shift = {s["shift"]: s["baskets"] for s in d["shifts"]}
    assert by_shift["A"] == 2 and by_shift["C"] == 1          # 08h,09h => A ; 23h => C (crosses midnight)
    s = usr.get("/api/shifts/summary?day=2026-10-05").json()
    assert {x["shift"]["name"]: x["baskets"] for x in s["shifts"]} == {"A": 2, "C": 1}
    assert all(x["reached_final_tank"] == 0 for x in s["shifts"])
    csv = usr.get("/api/reports/export.csv?date_from=2026-10-05&date_to=2026-10-05")
    assert csv.text.count("RCPL-TEST-") == 3
    pdf = usr.get("/api/reports/export.pdf?date_from=2026-10-05&date_to=2026-10-05")
    assert pdf.content[:4] == b"%PDF"
    assert usr.get("/api/reports/summary?date_from=2026-12-01&date_to=2026-11-01").status_code == 422
    assert usr.get("/api/reports/summary?date_from=2020-01-01&date_to=2026-11-01").status_code == 422


# ---------- settings ----------
def test_settings_validation_and_audit(sup):
    assert sup.put("/api/settings", json=dict(values={"security.max_login_attempts": 999})).status_code == 422
    assert sup.put("/api/settings", json=dict(values={"nope": 1})).status_code == 422
    r = sup.put("/api/settings", json=dict(values={"app.plant_name": "RCPL Test Plant", "backup.retention_count": 3}))
    assert r.status_code == 200 and "app.plant_name" in r.json()["changed"]
    assert any(i["action"] == "SETTINGS_UPDATED" for i in sup.get("/api/audit?action=SETTINGS_UPDATED").json()["items"])
    assert "AUTH_SECRET" not in sup.get("/api/settings").text


# ---------- backup / restore ----------
def test_backup_verify_restore_rollback(sup):
    # Seed a known record before backup; this test must not depend on another test.
    from app.database.models import Batch
    from app.database.session import session_scope
    with session_scope() as db:
        db.add(Batch(batch_id="RCPL-BEFORE-BACKUP", first_detected_at=datetime(2026, 11, 20, 8, 0), status="ACTIVE"))

    b = sup.post("/api/backup", json=dict(note="unit test")).json()
    name = b["name"]
    v = sup.get(f"/api/backup/{name}/verify").json()
    assert v["valid"] is True
    # change data AFTER the backup, then restore and confirm the change is gone
    from app.database.models import Batch
    from app.database.session import session_scope
    with session_scope() as db:
        db.add(Batch(batch_id="RCPL-AFTER-BACKUP", first_detected_at=datetime(2026, 11, 21, 8, 0), status="ACTIVE"))
    assert sup.post(f"/api/backup/{name}/restore", json=dict(confirm="wrong")).status_code == 400
    from fastapi import HTTPException
    from app.api.backup import _resolve
    for bad in ("../../etc/passwd", "..\\x.db", "rcpl_manual_20260101_000000.db/../../x", "/etc/passwd"):
        with pytest.raises(HTTPException) as ei:                 # path traversal names rejected by strict regex
            _resolve(bad)
        assert ei.value.status_code == 400
    assert sup.get("/api/does-not-exist").status_code == 404      # API never falls back to index.html
    assert sup.get("/api/backup/evil.db/verify").status_code == 400
    r = sup.post(f"/api/backup/{name}/restore", json=dict(confirm=f"RESTORE {name}"))
    assert r.status_code == 200, r.text
    with session_scope() as db:
        assert db.query(Batch).filter(Batch.batch_id == "RCPL-AFTER-BACKUP").count() == 0
        assert db.query(Batch).filter(Batch.batch_id == "RCPL-BEFORE-BACKUP").count() == 1  # pre-backup data preserved
    # rollback: restoring the automatic rollback point brings the post-backup row back
    rb = r.json()["rollback_point"]
    assert sup.post(f"/api/backup/{rb}/restore", json=dict(confirm=f"RESTORE {rb}")).status_code == 200
    with session_scope() as db:
        assert db.query(Batch).filter(Batch.batch_id == "RCPL-AFTER-BACKUP").count() == 1
    assert any(i["name"] == name for i in sup.get("/api/backup").json()["items"])


def test_backup_tamper_detected(sup):
    from pathlib import Path
    from app.api.backup import _dir
    name = sup.post("/api/backup", json={}).json()["name"]
    with open(Path(_dir()) / name, "ab") as f:
        f.write(b"tamper")
    assert sup.get(f"/api/backup/{name}/verify").json()["valid"] is False
    assert sup.post(f"/api/backup/{name}/restore", json=dict(confirm=f"RESTORE {name}")).status_code == 422


# ---------- notifications ----------
def test_notifications_from_real_events_and_read_state(sup, usr):
    from app.api.notifications import notify
    from app.database.models import Anomaly
    from app.database.models_ext import Notification
    from app.database.session import session_scope

    with session_scope() as db:
        # 1. AMBIGUOUS_IDENTITY anomaly record must remain in Anomaly table and NEVER enter Notification Center
        ambig = Anomaly(occurred_at=datetime(2026, 10, 5, 9, 0), kind="AMBIGUOUS_IDENTITY", detail="Two baskets overlap", camera_id="CAM-01")
        db.add(ambig)
        db.flush()
        ambig_id = ambig.id

        # Direct notify() with ANOMALY or anomaly:* must be skipped
        assert notify(db, "WARNING", "ANOMALY", "Anomaly: AMBIGUOUS_IDENTITY", "detail", "/alerts", dedupe_key=f"anomaly:{ambig_id}") is None

        # Pre-existing legacy ANOMALY row in Notification table must be hidden by _visible()
        legacy = Notification(severity="WARNING", category="ANOMALY", title="Legacy Anomaly", message="m", link="/alerts", audience="ALL", dedupe_key="anomaly:99999")
        db.add(legacy)
        db.flush()
        legacy_id = legacy.id

        # Genuine persisted notifications (REVIEW, SYSTEM backup/restore, process/camera)
        notify(db, "WARNING", "REVIEW", "Process alert: Basket review", "BASKET-01 requires review", "/live", audience="ALL", dedupe_key="review:test-1")
        notify(db, "INFO", "SYSTEM", "Backup created: backup_test.db", "By superadmin", "/backup", audience="SUPER_ADMIN", dedupe_key="backup:test-1")
        notify(db, "CRITICAL", "SYSTEM", "Database restored from backup_test.db", "By superadmin", "/backup", audience="SUPER_ADMIN", dedupe_key="restore:test-1")
        notify(db, "WARNING", "SYSTEM", "Camera CAM-02 disconnected", "Stream offline", "/camera", audience="ALL", dedupe_key="camera:test-1")

    # Anomaly record is preserved in Anomaly table (never deleted)
    with session_scope() as db:
        assert db.get(Anomaly, ambig_id) is not None

    # Regular user sees REVIEW and ALL-audience SYSTEM alerts, never ANOMALY or SUPER_ADMIN-only SYSTEM
    for st in ("all", "unread", "read"):
        res = usr.get(f"/api/notifications?status={st}").json()
        assert all(i["category"] != "ANOMALY" and "AMBIGUOUS_IDENTITY" not in i["title"] for i in res["items"])
    for sev in ("INFO", "WARNING", "CRITICAL"):
        res = usr.get(f"/api/notifications?severity={sev}").json()
        assert all(i["category"] != "ANOMALY" for i in res["items"])

    # Legacy anomaly notification is inaccessible via mark-read
    assert usr.post(f"/api/notifications/{legacy_id}/read").status_code == 404

    # Superadmin sees backup/restore SYSTEM notifications as well
    sup_items = sup.get("/api/notifications?status=all").json()["items"]
    assert any("Backup created" in i["title"] for i in sup_items)
    assert any("Database restored" in i["title"] for i in sup_items)
    assert all(i["category"] != "ANOMALY" for i in sup_items)

    n = usr.get("/api/notifications?status=unread").json()
    assert n["unread_count"] >= 2
    assert any(i["category"] == "REVIEW" for i in n["items"])
    assert any("Camera CAM-02" in i["title"] for i in n["items"])
    assert all("Backup created" not in i["title"] for i in n["items"])  # SUPER_ADMIN-only hidden from usr

    nid = next(i["id"] for i in n["items"] if i["category"] == "REVIEW")
    assert usr.post(f"/api/notifications/{nid}/read").status_code == 200
    assert nid not in [i["id"] for i in usr.get("/api/notifications?status=unread").json()["items"]]
    assert nid in [i["id"] for i in sup.get("/api/notifications?status=unread").json()["items"]]   # read state per user

    # Preferences exclude ANOMALY and support REVIEW / SYSTEM
    prefs = usr.get("/api/notifications/preferences").json()
    assert "ANOMALY" not in prefs["categories"]
    assert set(prefs["categories"]) == {"REVIEW", "SYSTEM"}
    assert usr.put("/api/notifications/preferences", json=dict(muted_categories=["REVIEW"], min_severity="INFO")).status_code == 200
    assert all(i["category"] != "REVIEW" for i in usr.get("/api/notifications").json()["items"])
    assert usr.put("/api/notifications/preferences", json=dict(muted_categories=["ANOMALY"], min_severity="INFO")).status_code == 422
    assert usr.put("/api/notifications/preferences", json=dict(muted_categories=["X"], min_severity="INFO")).status_code == 422
    assert usr.put("/api/notifications/preferences", json=dict(muted_categories=[], min_severity="INFO")).status_code == 200
    assert usr.post("/api/notifications/read-all").status_code == 200


# ---------- help / profile / connection ----------
def test_support_ticket_visibility(sup, adm, usr):
    t = usr.post("/api/help/tickets", json=dict(subject="Camera issue", message="CAM-02 black", category="CAMERA")).json()
    assert any(x["id"] == t["id"] for x in adm.get("/api/help/tickets").json())          # admin sees own user's ticket
    assert usr.patch(f"/api/help/tickets/{t['id']}", json=dict(status="RESOLVED")).status_code == 403
    assert adm.patch(f"/api/help/tickets/{t['id']}", json=dict(status="RESOLVED", response="fixed")).json()["status"] == "RESOLVED"
    assert all(x["username"] == "t_user" for x in usr.get("/api/help/tickets").json())


def test_profile_password_change(app):
    make_user("t_pw", "USER", password="OldPassw0rd!")
    c = login_client(app, "t_pw", "OldPassw0rd!")
    assert c.post("/api/profile/change-password", json=dict(current_password="bad", new_password="NewPassw0rd!")).status_code == 400
    assert c.post("/api/profile/change-password", json=dict(current_password="OldPassw0rd!", new_password="short")).status_code == 422
    assert c.post("/api/profile/change-password", json=dict(current_password="OldPassw0rd!", new_password="NewPassw0rd!")).status_code == 200
    login_client(app, "t_pw", "NewPassw0rd!")
    p = c.get("/api/profile").json()
    assert p["user"]["role"] == "USER" and p["session"]["expires_at"] and "password" not in str(p).lower().replace("password_", "")


def test_connection_is_honest(sup):
    d = sup.get("/api/connection").json()
    assert d["database"]["status"] == "ONLINE" and len(d["cameras"]) == 5
    assert all(c["status"] in ("NOT_CONFIGURED", "CONFIGURED", "STREAMING", "DISCONNECTED") for c in d["cameras"])
    assert "rtsp://" not in str(d).lower()

