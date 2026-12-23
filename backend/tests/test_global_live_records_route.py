"""Minimal regression test verifying GET /api/global-live/runtime/records route & contract."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalIdentityReview,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalZoneVisit,
)
from app.database.session import init_db, session_scope


def _clear_global_live_tables() -> None:
    init_db()
    with session_scope() as db:
        for model in (
            GlobalIdentityReview,
            GlobalBasketEvent,
            GlobalBasketLink,
            GlobalZoneVisit,
            GlobalLiveBatchMembership,
            GlobalBasket,
            GlobalLiveBatch,
        ):
            db.query(model).delete()


@pytest.fixture(autouse=True)
def _clean_global_live_state():
    _clear_global_live_tables()
    yield
    _clear_global_live_tables()


def test_global_live_records_route_registered_and_empty_returns_200():
    from app.main import app
    from conftest import make_user

    with TestClient(app) as client:
        openapi_paths = client.get("/openapi.json").json()["paths"]
        assert "/api/global-live/runtime/records" in openapi_paths
        assert "get" in openapi_paths["/api/global-live/runtime/records"]

        unauth = client.get("/api/global-live/runtime/records")
        assert unauth.status_code == 401

        make_user("records_reg_admin", "ADMIN")
        assert client.post(
            "/api/auth/login",
            json={"username": "records_reg_admin", "password": "Passw0rd!x"},
        ).status_code == 200

        empty_resp = client.get("/api/global-live/runtime/records")
        assert empty_resp.status_code == 200
        payload = empty_resp.json()
        assert len(payload["columns"]) == 10
        assert payload["items"] == []
        assert payload["filtered_count"] == 0
        assert payload["total"] == 0


def test_global_live_records_supports_active_historical_search_filter_sort_pagination():
    from app.main import app
    from conftest import make_user

    at = datetime(2026, 12, 22, 9, 0, 0)
    with session_scope() as db:
        b1 = GlobalLiveBatch(
            batch_id="BATCH-20261222-011",
            batch_date=date(2026, 12, 22),
            daily_sequence=11,
            status="FORMED",
            created_at=at,
        )
        b2 = GlobalLiveBatch(
            batch_id="BATCH-20261222-012",
            batch_date=date(2026, 12, 22),
            daily_sequence=12,
            status="COMPLETED",
            created_at=at + timedelta(minutes=10),
            completed_at=at + timedelta(minutes=30),
        )
        db.add_all([b1, b2])
        k1 = GlobalBasket(
            basket_id="BASKET-20261222-0011",
            batch_id=b1.batch_id,
            current_zone="Z1",
            current_camera_id="CAM-01",
            status="ACTIVE",
            tracking_status="TRACKING",
            first_seen_at=at,
            last_seen_at=at + timedelta(minutes=5),
            process_state={"basket_no": 1, "visited_zones": ["Z1"]},
        )
        k2 = GlobalBasket(
            basket_id="BASKET-20261222-0012",
            batch_id=b2.batch_id,
            current_zone="Z4",
            current_camera_id="CAM-03",
            status="COMPLETED",
            tracking_status="TRACKING",
            first_seen_at=at + timedelta(minutes=10),
            last_seen_at=at + timedelta(minutes=30),
            completed_at=at + timedelta(minutes=30),
            process_state={"basket_no": 1, "visited_zones": ["Z1", "Z4"]},
        )
        db.add_all([k1, k2])
        db.flush()
        db.add_all([
            GlobalLiveBatchMembership(batch_id=b1.batch_id, global_basket_id=k1.id, slot=1, joined_at=at),
            GlobalLiveBatchMembership(batch_id=b2.batch_id, global_basket_id=k2.id, slot=1, joined_at=at + timedelta(minutes=10)),
            GlobalZoneVisit(global_basket_id=k1.id, camera_id="CAM-01", zone_id="Z1", visit_no=1, entry_at=at),
            GlobalZoneVisit(global_basket_id=k2.id, camera_id="CAM-03", zone_id="Z4", visit_no=1, entry_at=at + timedelta(minutes=10), exit_at=at + timedelta(minutes=30)),
        ])

    try:
        with TestClient(app) as client:
            make_user("records_reg_admin", "ADMIN")
            assert client.post(
                "/api/auth/login",
                json={"username": "records_reg_admin", "password": "Passw0rd!x"},
            ).status_code == 200

            all_resp = client.get(
                "/api/global-live/runtime/records",
                params={"sort_by": "entry_time", "sort_dir": "asc", "page": 1, "page_size": 1},
            )
            assert all_resp.status_code == 200
            data = all_resp.json()
            assert len(data["columns"]) == 10
            assert data["total"] == 2
            assert data["filtered_count"] == 2
            assert data["pages"] == 2
            assert len(data["items"]) == 1
            assert data["items"][0]["Basket ID"] == "BASKET-20261222-0011"

            filtered = client.get(
                "/api/global-live/runtime/records",
                params={"camera": "CAM-03", "zone": "Z4", "process_status": "COMPLETED", "search_batch": "012"},
            )
            assert filtered.status_code == 200
            fdata = filtered.json()
            assert fdata["filtered_count"] == 1
            assert fdata["items"][0]["Basket ID"] == "BASKET-20261222-0012"

            miss = client.get("/api/global-live/runtime/records", params={"q": "NO-SUCH-RECORD"})
            assert miss.status_code == 200
            assert miss.json()["filtered_count"] == 0
            assert miss.json()["items"] == []

            # Batch & Basket report JSON + Excel advanced-details opt-in + 404 checks
            from io import BytesIO
            from openpyxl import load_workbook

            bt_rep = client.get("/api/global-live/runtime/batches/BATCH-20261222-011/report")
            assert bt_rep.status_code == 200
            bt_json = bt_rep.json()
            assert bt_json["summary"]["active_baskets"] == 1
            assert bt_json["baskets"][0]["current_camera"] == "CAM-01"
            assert bt_json["advanced"] == {}

            bs_rep = client.get("/api/global-live/runtime/baskets/BASKET-20261222-0012/report")
            assert bs_rep.status_code == 200
            bs_json = bs_rep.json()
            assert bs_json["summary"]["total_visits"] == 1
            assert bs_json["advanced"] == {}

            xlsx_no_adv = client.get("/api/global-live/runtime/batches/BATCH-20261222-011/report.xlsx")
            assert xlsx_no_adv.status_code == 200
            wb_no_adv = load_workbook(BytesIO(xlsx_no_adv.content))
            assert "Advanced Event Timeline" not in wb_no_adv.sheetnames

            xlsx_adv = client.get(
                "/api/global-live/runtime/batches/BATCH-20261222-011/report.xlsx",
                params={"include_advanced": "true"},
            )
            assert xlsx_adv.status_code == 200
            wb_adv = load_workbook(BytesIO(xlsx_adv.content))
            assert "Advanced Event Timeline" in wb_adv.sheetnames

            assert client.get("/api/global-live/runtime/batches/BATCH-MISSING/report").status_code == 404
            assert client.get("/api/global-live/runtime/baskets/BASKET-MISSING/report").status_code == 404
    finally:
        with session_scope() as db:
            for model in (GlobalZoneVisit, GlobalLiveBatchMembership, GlobalBasket, GlobalLiveBatch):
                db.query(model).delete()
