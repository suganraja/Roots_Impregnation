from datetime import datetime, timedelta

from app.api.global_live_runtime import (
    GLOBAL_LIVE_REPORT_COLUMNS,
    _report_rows,
)
from app.database.global_live_models import GlobalBasket, GlobalZoneVisit
from app.zones.store import ZONE_DEFINITIONS


def _basket(at, *, status="ACTIVE", tracking_status="TRACKING", process_state=None):
    return GlobalBasket(
        id=1,
        basket_id="BASKET-20261211-0001",
        batch_id="BATCH-20261211-001",
        status=status,
        tracking_status=tracking_status,
        first_seen_at=at,
        completed_at=at + timedelta(seconds=20) if status == "COMPLETED" else None,
        process_state=process_state or {},
    )


def _visit(zone_id, entry_at, *, exit_at=None, duration_s=None, visit_no=1):
    return GlobalZoneVisit(
        global_basket_id=1,
        camera_id="CAM-03",
        zone_id=zone_id,
        process_key=zone_id,
        visit_no=visit_no,
        entry_at=entry_at,
        exit_at=exit_at,
        duration_s=duration_s,
    )


def test_report_has_one_chronological_row_per_visit_and_no_open_duration():
    started = datetime(2026, 12, 11, 10, 0, 0)
    basket = _basket(
        started,
        tracking_status="IDENTITY_HOLD",
        process_state={
            "required_process_zones": ["Z4"],
            "visited_zones": ["Z1", "Z4"],
        },
    )
    later_visit = _visit(
        "Z4",
        started + timedelta(seconds=20),
        exit_at=started + timedelta(seconds=23),
        duration_s=999,
    )
    open_visit = _visit("Z1", started + timedelta(seconds=2))

    report_rows = _report_rows(
        [basket],
        {basket.id: [later_visit, open_visit]},
        started + timedelta(seconds=50),
    )

    assert GLOBAL_LIVE_REPORT_COLUMNS == [
        "Batch ID",
        "Basket ID",
        "Zone Name",
        "Last Processed Tank",
        "Required Process Complete",
        "Entry",
        "Exit",
        "Actual",
        "Total Duration",
        "Tracking",
        "Status",
    ]
    assert [row["Zone Name"] for row in report_rows] == [
        ZONE_DEFINITIONS["Z1"]["name"],
        ZONE_DEFINITIONS["Z4"]["name"],
    ]
    assert report_rows[0]["Entry"] == (started + timedelta(seconds=2)).isoformat()
    assert report_rows[0]["Exit"] is None
    assert report_rows[0]["Actual"] is None
    assert report_rows[1]["Actual"] == 3
    assert all(row["Status"] == "IDENTITY_HOLD" for row in report_rows)
    assert all(row["Required Process Complete"] == "NO" for row in report_rows)


def test_report_marks_completion_only_with_confirmed_completed_state():
    started = datetime(2026, 12, 11, 10, 0, 0)
    basket = _basket(
        started,
        status="COMPLETED",
        process_state={
            "required_process_zones": ["Z4", "Z6"],
            "visited_zones": ["Z1", "Z3", "Z4", "Z6"],
            "required_process_complete": True,
            "basket_no": 1,
        },
    )
    visits = [
        _visit(
            "Z1",
            started,
            exit_at=started + timedelta(seconds=1),
        ),
        _visit(
            "Z3",
            started + timedelta(seconds=1),
            exit_at=started + timedelta(seconds=2),
        ),
        _visit(
            "Z4",
            started + timedelta(seconds=2),
            exit_at=started + timedelta(seconds=5),
        ),
        _visit(
            "Z6",
            started + timedelta(seconds=10),
            exit_at=started + timedelta(seconds=16),
        ),
    ]

    report_rows = _report_rows(
        [basket],
        {basket.id: visits},
        started + timedelta(seconds=30),
    )

    assert all(row["Required Process Complete"] == "YES" for row in report_rows)
    assert all(row["Status"] == "COMPLETED" for row in report_rows)
    assert all(row["Last Processed Tank"] == ZONE_DEFINITIONS["Z6"]["name"] for row in report_rows)


def test_report_does_not_claim_completion_without_closed_required_visits():
    started = datetime(2026, 12, 11, 10, 0, 0)
    basket = _basket(
        started,
        status="COMPLETED",
        process_state={
            "required_process_zones": ["Z4", "Z6"],
            "visited_zones": ["Z1", "Z3", "Z4", "Z6"],
            "required_process_complete": True,
            "basket_no": 1,
        },
    )
    visits = [
        _visit("Z1", started, exit_at=started + timedelta(seconds=1)),
        _visit("Z3", started + timedelta(seconds=1), exit_at=started + timedelta(seconds=2)),
        _visit("Z4", started + timedelta(seconds=2), exit_at=started + timedelta(seconds=3)),
    ]

    report_rows = _report_rows(
        [basket],
        {basket.id: visits},
        started + timedelta(seconds=30),
    )

    assert all(row["Required Process Complete"] == "NO" for row in report_rows)
    assert all(row["Status"] == "IN_PROGRESS" for row in report_rows)
