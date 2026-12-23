import base64
import io
import re
import zlib
from pathlib import Path
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    chunks = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, re.DOTALL):
        raw = match.group(1).strip()
        decoded = raw
        if raw.endswith(b"~>"):
            try:
                decoded = base64.a85decode(raw[:-2], adobe=False)
            except Exception:
                pass
        try:
            decoded = zlib.decompress(decoded)
        except zlib.error:
            pass
        text = decoded.decode("latin-1", errors="ignore")
        for lit in re.findall(r"\(([^()]*)\)", text):
            chunks.append(lit)
    return " ".join(chunks)

from app.database.global_live_models import (
    GlobalBasket,
    GlobalLiveBatch,
    GlobalLiveBatchMembership,
    GlobalZoneVisit,
)
from app.database.session import session_scope


@pytest.fixture(scope="module")
def acceptance_client():
    from app.main import app
    from conftest import make_user

    with TestClient(app) as client:
        make_user("acceptance_admin", "ADMIN")
        response = client.post(
            "/api/auth/login",
            json={"username": "acceptance_admin", "password": "Passw0rd!x"},
        )
        assert response.status_code == 200
        yield client


@pytest.fixture(scope="module")
def isolated_records(acceptance_client):
    at = datetime(2026, 12, 22, 9, 0, 0)
    batch_id = "BATCH-20261222-001"
    basket_id = "BASKET-20261222-001"
    with session_scope() as db:
        batch = GlobalLiveBatch(
            batch_id=batch_id,
            batch_date=date(2026, 12, 22),
            daily_sequence=1,
            status="COMPLETED",
            created_at=at,
            completed_at=at + timedelta(minutes=25),
        )
        db.add(batch)
        basket = GlobalBasket(
            basket_id=basket_id,
            batch_id=batch_id,
            current_zone="Z1",
            current_camera_id="CAM-01",
            status="COMPLETED",
            tracking_status="TRACKING",
            first_seen_at=at,
            last_seen_at=at + timedelta(minutes=25),
            completed_at=at + timedelta(minutes=25),
            process_state={"basket_no": 1, "visited_zones": ["Z1", "Z4"]},
        )
        db.add(basket)
        db.flush()
        db.add(GlobalLiveBatchMembership(
            batch_id=batch_id,
            global_basket_id=basket.id,
            slot=1,
            joined_at=at,
        ))
        db.add_all([
            GlobalZoneVisit(
                global_basket_id=basket.id,
                camera_id="CAM-01",
                zone_id="Z1",
                visit_no=1,
                entry_at=at,
                exit_at=at + timedelta(minutes=5),
            ),
            GlobalZoneVisit(
                global_basket_id=basket.id,
                camera_id="CAM-01",
                zone_id="Z1",
                visit_no=2,
                entry_at=at + timedelta(minutes=10),
                exit_at=at + timedelta(minutes=16),
            ),
            GlobalZoneVisit(
                global_basket_id=basket.id,
                camera_id="CAM-03",
                zone_id="Z4",
                visit_no=1,
                entry_at=at + timedelta(minutes=20),
                exit_at=at + timedelta(minutes=25),
            ),
        ])
    return batch_id, basket_id


def test_acceptance_records_clickthrough_filters_and_exports(acceptance_client, isolated_records):
    batch_id, basket_id = isolated_records

    records = acceptance_client.get(
        "/api/global-live/runtime/records",
        params={"q": "BASKET-20261222", "sort_by": "entry_time", "sort_dir": "asc"},
    )
    assert records.status_code == 200
    payload = records.json()
    assert payload["total"] >= 1
    assert any(row["Basket ID"] == basket_id for row in payload["rows"])
    assert len(payload["columns"]) == 10

    batch_detail = acceptance_client.get(
        f"/api/global-live/runtime/batches/{batch_id}/details"
    )
    assert batch_detail.status_code == 200
    assert batch_detail.json()["batch_id"] == batch_id
    assert batch_detail.json()["confirmed_basket_count"] >= 1

    movement = acceptance_client.get(
        f"/api/global-live/runtime/baskets/{basket_id}/movement-history"
    )
    assert movement.status_code == 200
    visits = movement.json()["visits"]
    assert [visit["visit_no"] for visit in visits if visit["zone_id"] == "Z1"] == [1, 2]
    assert [visit["entry_at"] for visit in visits] == sorted(
        visit["entry_at"] for visit in visits
    )

    csv_response = acceptance_client.get(
        "/api/global-live/runtime/reports/export.csv",
        params={"q": basket_id},
    )
    assert csv_response.status_code == 200
    assert "text/csv" in csv_response.headers["content-type"]
    assert basket_id in csv_response.text

    excel_response = acceptance_client.get(
        "/api/global-live/runtime/reports/export.xlsx",
        params={"q": basket_id},
    )
    assert excel_response.status_code == 200
    workbook = load_workbook(io.BytesIO(excel_response.content))
    assert "Global LIVE" in workbook.sheetnames
    assert workbook["Global LIVE"].freeze_panes == "A2"

    assert acceptance_client.get(
        "/api/global-live/runtime/records",
        params={"sort_by": "invalid_field"},
    ).status_code == 422

    batch_search = acceptance_client.get(
        "/api/global-live/runtime/records",
        params={"search_batch": batch_id, "search_basket": basket_id},
    )
    assert batch_search.status_code == 200
    assert any(row["Basket ID"] == basket_id for row in batch_search.json()["rows"])

    csv_page = acceptance_client.get(
        "/api/global-live/runtime/reports/export.csv",
        params={"q": basket_id, "scope": "page", "page": 1, "page_size": 1},
    )
    assert csv_page.status_code == 200
    assert basket_id in csv_page.text

    artifacts = Path(__file__).resolve().parents[1] / "artifacts" / "acceptance_audit"
    artifacts.mkdir(parents=True, exist_ok=True)
    (artifacts / "global_live.csv").write_bytes(csv_response.content)
    (artifacts / "global_live.xlsx").write_bytes(excel_response.content)
    global_pdf = acceptance_client.get("/api/global-live/runtime/reports/export.pdf")
    assert global_pdf.status_code == 200
    assert global_pdf.content.startswith(b"%PDF")
    (artifacts / "global_live.pdf").write_bytes(global_pdf.content)


def test_acceptance_batch_and_basket_reports_pdf_headings_and_ids(acceptance_client, isolated_records):
    batch_id, basket_id = isolated_records

    first_batch = acceptance_client.get(
        f"/api/global-live/runtime/batches/{batch_id}/report"
    )
    second_batch = acceptance_client.get(
        f"/api/global-live/runtime/batches/{batch_id}/report"
    )
    assert first_batch.status_code == 200
    assert second_batch.status_code == 200
    assert first_batch.json()["batch_id"] == batch_id
    assert first_batch.json()["report_type"] == "BATCH PRODUCTION REPORT"
    from zoneinfo import ZoneInfo
    today_str = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y%m%d")
    assert first_batch.json()["report_id"].startswith(f"RPT BT-{today_str}-")
    assert second_batch.json()["report_id"] == first_batch.json()["report_id"]
    new_batch = acceptance_client.get(
        f"/api/global-live/runtime/batches/{batch_id}/report",
        params={"new_report": "true"},
    )
    assert new_batch.status_code == 200
    assert new_batch.json()["report_id"] != first_batch.json()["report_id"]

    first_basket = acceptance_client.get(
        f"/api/global-live/runtime/baskets/{basket_id}/report"
    )
    second_basket = acceptance_client.get(
        f"/api/global-live/runtime/baskets/{basket_id}/report"
    )
    assert first_basket.status_code == 200
    assert second_basket.status_code == 200
    assert first_basket.json()["basket_id"] == basket_id
    assert first_basket.json()["basket"]["batch_id"] == batch_id
    assert first_basket.json()["report_type"] == "BASKET PRODUCTION REPORT"
    assert first_basket.json()["report_id"].startswith(f"RPT BS-{today_str}-")
    assert second_basket.json()["report_id"] == first_basket.json()["report_id"]
    new_basket = acceptance_client.get(
        f"/api/global-live/runtime/baskets/{basket_id}/report",
        params={"new_report": "true"},
    )
    assert new_basket.status_code == 200
    assert new_basket.json()["report_id"] != first_basket.json()["report_id"]

    batch_pdf = acceptance_client.get(
        f"/api/global-live/runtime/batches/{batch_id}/report.pdf"
    )
    basket_pdf = acceptance_client.get(
        f"/api/global-live/runtime/baskets/{basket_id}/report.pdf"
    )
    assert batch_pdf.status_code == 200
    assert basket_pdf.status_code == 200
    assert batch_pdf.content.startswith(b"%PDF")
    assert basket_pdf.content.startswith(b"%PDF")
    artifacts = Path(__file__).resolve().parents[1] / "artifacts" / "acceptance_audit"
    artifacts.mkdir(parents=True, exist_ok=True)
    (artifacts / "batch_production.pdf").write_bytes(batch_pdf.content)
    (artifacts / "basket_production.pdf").write_bytes(basket_pdf.content)

    batch_text_compact = " ".join(_extract_pdf_text(batch_pdf.content).split())
    basket_text_compact = " ".join(_extract_pdf_text(basket_pdf.content).split())
    assert "ROOTS CAST PRIVATE LIMITED" in batch_text_compact
    assert "COIMBATORE - IMPREGNATION PROCESS MONITORING" in batch_text_compact
    assert "PRODUCTION QUALITY & PROCESS RECORD" in batch_text_compact
    assert "BATCH PRODUCTION REPORT" in batch_text_compact
    assert "Batch ID" in batch_text_compact
    assert batch_id in batch_text_compact
    assert "Report ID" in batch_text_compact
    assert "Generated At" in batch_text_compact
    assert "Report Type" in batch_text_compact
    assert "1st Entry" in batch_text_compact
    assert "2nd Entry" in batch_text_compact

    assert "PRODUCTION QUALITY & PROCESS RECORD" in basket_text_compact
    assert "BASKET PRODUCTION REPORT" in basket_text_compact
    assert "Basket ID" in basket_text_compact
    assert basket_id in basket_text_compact
    assert "Report ID" in basket_text_compact
    assert "Generated At" in basket_text_compact
    assert "Report Type" in basket_text_compact
    assert "1st Entry" in basket_text_compact
    assert "2nd Entry" in basket_text_compact


def test_acceptance_pdf_pages_render_and_export_files_open():
    artifacts = Path(__file__).resolve().parents[1] / "artifacts" / "acceptance_audit"
    for filename in ("batch_production.pdf", "basket_production.pdf", "global_live.pdf"):
        path = artifacts / filename
        assert path.exists()
        raw = path.read_bytes()
        assert raw.startswith(b"%PDF")
        assert b"%%EOF" in raw
        assert len(_extract_pdf_text(raw)) > 40
    wb = load_workbook(artifacts / "global_live.xlsx")
    assert "Global LIVE" in wb.sheetnames
    assert (artifacts / "global_live.csv").read_text(encoding="utf-8").startswith("Batch ID,Basket ID")


def test_acceptance_multipage_export_scopes_and_visit_states(acceptance_client):
    at = datetime(2026, 12, 21, 8, 0, 0)
    with session_scope() as db:
        b2 = GlobalLiveBatch(
            batch_id="BATCH-20261221-002",
            batch_date=date(2026, 12, 21),
            daily_sequence=2,
            status="FORMED",
            created_at=at,
        )
        db.add(b2)
        b_open = GlobalBasket(
            basket_id="BASKET-20261221-0002",
            batch_id="BATCH-20261221-002",
            current_zone="Z1",
            current_camera_id="CAM-01",
            status="ACTIVE",
            tracking_status="TRACKING",
            first_seen_at=at,
            last_seen_at=at,
            process_state={"basket_no": 1, "visited_zones": ["Z1"]},
        )
        b_limit = GlobalBasket(
            basket_id="BASKET-20261221-0003",
            batch_id="BATCH-20261221-002",
            current_zone="Z2",
            current_camera_id="CAM-01",
            status="COMPLETED",
            tracking_status="TRACKING",
            first_seen_at=at,
            last_seen_at=at + timedelta(seconds=600),
            completed_at=at + timedelta(seconds=600),
            process_state={"basket_no": 2, "visited_zones": ["Z1", "Z2"], "required_process_complete": True},
        )
        b_overdue = GlobalBasket(
            basket_id="BASKET-20261221-0004",
            batch_id="BATCH-20261221-003",
            current_zone="Z4",
            current_camera_id="CAM-03",
            status="ACTIVE",
            tracking_status="IDENTITY_HOLD",
            first_seen_at=at,
            last_seen_at=at + timedelta(seconds=720),
            process_state={"basket_no": 1, "visited_zones": ["Z1", "Z4"]},
        )
        db.add_all([b_open, b_limit, b_overdue])
        db.flush()
        db.add_all([
            GlobalLiveBatchMembership(batch_id="BATCH-20261221-002", global_basket_id=b_open.id, slot=1, joined_at=at),
            GlobalLiveBatchMembership(batch_id="BATCH-20261221-002", global_basket_id=b_limit.id, slot=2, joined_at=at),
            GlobalZoneVisit(global_basket_id=b_open.id, camera_id="CAM-01", zone_id="Z1", visit_no=1, entry_at=at, exit_at=None),
            GlobalZoneVisit(global_basket_id=b_limit.id, camera_id="CAM-01", zone_id="Z2", visit_no=1, entry_at=at, exit_at=at + timedelta(seconds=600)),
            GlobalZoneVisit(global_basket_id=b_overdue.id, camera_id="CAM-03", zone_id="Z4", visit_no=1, entry_at=at, exit_at=at + timedelta(seconds=720)),
        ])

    # All filtered across pages (3 rows for 2026-12-21)
    page1 = acceptance_client.get(
        "/api/global-live/runtime/records",
        params={"search_basket": "BASKET-20261221", "page": 1, "page_size": 2, "sort_by": "basket_id", "sort_dir": "asc"},
    )
    assert page1.status_code == 200
    assert page1.json()["filtered_count"] == 3
    assert page1.json()["pages"] == 2
    assert len(page1.json()["items"]) == 2
    assert page1.json()["items"][0]["Exit Time"] == "In Progress"

    # CSV: scope=all returns all 3 rows, scope=page&page=2&page_size=2 returns 1 row
    csv_all = acceptance_client.get(
        "/api/global-live/runtime/reports/export.csv",
        params={"search_basket": "BASKET-20261221", "scope": "all"},
    )
    csv_p2 = acceptance_client.get(
        "/api/global-live/runtime/reports/export.csv",
        params={"search_basket": "BASKET-20261221", "scope": "page", "page": 2, "page_size": 2, "sort_by": "basket_id", "sort_dir": "asc"},
    )
    assert len(csv_all.text.strip().splitlines()) == 4  # header + 3 rows
    assert len(csv_p2.text.strip().splitlines()) == 2   # header + 1 row
    assert "BASKET-20261221-0004" in csv_p2.text

    # XLSX: scope=all vs scope=page
    xlsx_all = acceptance_client.get(
        "/api/global-live/runtime/reports/export.xlsx",
        params={"search_basket": "BASKET-20261221", "scope": "all"},
    )
    xlsx_p1 = acceptance_client.get(
        "/api/global-live/runtime/reports/export.xlsx",
        params={"search_basket": "BASKET-20261221", "scope": "page", "page": 1, "page_size": 2},
    )
    wb_all = load_workbook(io.BytesIO(xlsx_all.content))
    wb_p1 = load_workbook(io.BytesIO(xlsx_p1.content))
    assert wb_all["Global LIVE"].max_row == 4
    assert wb_p1["Global LIVE"].max_row == 3

    # PDF: scope=all vs scope=page
    pdf_all = acceptance_client.get(
        "/api/global-live/runtime/reports/export.pdf",
        params={"search_basket": "BASKET-20261221", "scope": "all"},
    )
    pdf_p2 = acceptance_client.get(
        "/api/global-live/runtime/reports/export.pdf",
        params={"search_basket": "BASKET-20261221", "scope": "page", "page": 2, "page_size": 2, "sort_by": "basket_id", "sort_dir": "asc"},
    )
    pdf_all_compact = re.sub(r"\s+", "", _extract_pdf_text(pdf_all.content))
    pdf_p2_compact = re.sub(r"\s+", "", _extract_pdf_text(pdf_p2.content))
    assert "BASKET-20261221-0002" in pdf_all_compact
    assert "BASKET-20261221-0004" in pdf_p2_compact
    assert "BASKET-20261221-0002" not in pdf_p2_compact
