"""Tank duration limit + automatic Cold/Hot routing tests (synthetic temp DB)."""
import pytest
from datetime import timedelta
from types import SimpleNamespace

import conftest  # noqa: F401  (temp DB env)
from app.api.global_live_runtime import _duration_status, _visit_status
from app.core.time_utils import utc_now
from app.database.session import init_db, session_scope
from app.core.config import get_settings
from app.services.process_rules import (
    auto_route_allows, get_duration_limits, limit_state, pending_water_stages, set_duration_limit,
)


@pytest.mark.parametrize("elapsed,limit,expected", [
    (900, None, "Not Configured"), (59.999999, 60, "Within Limit"),
    (60, 60, "Limit Reached"), (60.000001, 60, "Overdue"),
])
def test_limit_boundary(elapsed, limit, expected):
    assert limit_state(elapsed, limit) == expected


def test_visit_status_open_and_closed():
    now = utc_now()
    visit = SimpleNamespace(zone_id="Z4", entry_at=now - timedelta(seconds=700), exit_at=None)
    assert _visit_status(visit, now, {"Z4": None}) == "In Progress"       # no 600s default
    assert _visit_status(visit, now, {"Z4": 600}) == "Overdue"
    visit.exit_at = now
    assert _visit_status(visit, now, {"Z4": 600}) == "Completed"
    assert _duration_status(visit, now, {"Z4": 600}) == "Overdue"


@pytest.mark.parametrize("cold", ["Z4", "Z6"])
@pytest.mark.parametrize("hot", ["Z5", "Z7"])
def test_every_cold_hot_mix(cold, hot, monkeypatch):
    monkeypatch.setattr(get_settings(), "wash_route_paired", False)   # mix mode
    assert auto_route_allows(cold, ["Z1", "Z2"])
    assert not auto_route_allows(hot, ["Z1", "Z2"])            # hot before cold blocked
    assert auto_route_allows(hot, ["Z1", "Z2", cold])
    assert pending_water_stages(["Z1", "Z2", cold, hot]) == []


def test_limits_saved_per_tank():
    init_db()
    with session_scope() as db:
        set_duration_limit(db, "Z4", 120, "tester")
    with session_scope() as db:
        limits = get_duration_limits(db)
        assert limits["Z4"] == 120 and limits["Z5"] is None
        with pytest.raises(ValueError):
            set_duration_limit(db, "Z4", -1, "tester")
        set_duration_limit(db, "Z4", None, "tester")


# ---- Reports + settings API ----
def test_report_status_for_automatic_route():
    from app.api.global_live_runtime import _report_status
    now = utc_now()
    zones = ["Z1", "Z2", "Z6", "Z5"]
    visits = [SimpleNamespace(zone_id=z, entry_at=now - timedelta(seconds=9), exit_at=now) for z in zones]
    basket = SimpleNamespace(status="COMPLETED", completed_at=now, tracking_status="TRACKING")
    state = {"basket_no": 2, "visited_zones": zones, "required_process_complete": True}
    assert _report_status(basket, state, visits) == "COMPLETED"
    assert _report_status(basket, state, visits[:3]) == "IN_PROGRESS"   # hot exit illa


def test_duration_limit_api_and_rbac():
    from app.main import app
    init_db()
    conftest.make_user("limit_admin", "ADMIN")
    client = conftest.login_client(app, "limit_admin")
    url = "/api/global-live/runtime/process/duration-limits"
    assert client.put(f"{url}/Z5", json={"limit_s": 300}).json()["Z5"] == 300
    assert client.put(f"{url}/Z5", json={"limit_s": -5}).status_code == 422
    assert client.put(f"{url}/Z5", json={"limit_s": None}).json()["Z5"] is None
    from fastapi.testclient import TestClient
    assert TestClient(app).get(url).status_code == 401
