"""Pure tests of the standard report format (no DB, no API)."""
from app.reports.rows import COLUMNS, batch_summary, flatten, group_status, hms, tracking_text, journey_fields


def basket(bid, gid, no, status, finished, visits, total, tracking="track #5", start="2026-11-24 10:00:00", end=None, review=None):
    return dict(basket_id=bid, batch_id=gid, basket_no=no, status=status, finished=finished, visits=visits, total_s=total,
                tracking=tracking, start_at=start, end_at=end, review_reason=review)


def v(zid, name, n, entry, exit_, actual, running=False):
    return dict(zone_id=zid, zone_name=name, visit_no=n, entry_at=entry, exit_at=exit_, actual_s=actual, running=running)


def test_columns_are_exactly_the_requested_ones():
    assert [l for _, l in COLUMNS] == ["Batch ID", "Basket ID", "Zone name", "Last Processed Tank", "Entered configured process zone",
                                       "Entry time", "Exit time", "Actual time", "Total Duration", "Tracking", "Status"]


def test_alternative_process_zones_count_as_configured_process_entry():
    assert journey_fields([v("Z6", "Cold Water 2", 1, "t0", "t1", 10)])["reached_final_tank"] is True
    assert journey_fields([v("Z7", "Hot Water 2", 1, "t0", "t1", 10)])["reached_final_tank"] is True
    assert journey_fields([v("Z1", "VIP Tank", 1, "t0", "t1", 10)])["reached_final_tank"] is False


def test_flatten_one_row_per_basket_per_tank_visit_sorted_by_batch_then_basket():
    b2 = basket("RCPL-0002", "BATCH-001", 2, "ACTIVE", False, [v("Z1", "VIP Tank", 1, "t1", None, 30.0, True)], 30.0, "hidden / occluded (kept alive)")
    b1 = basket("RCPL-0001", "BATCH-001", 1, "ACTIVE", False,
                [v("Z1", "VIP Tank", 1, "t0", "t2", 90.0), v("Z2", "Drain Tank 1", 1, "t3", None, 5.0, True)], 100.0)
    rows = flatten([b2, b1])
    assert [(r["basket_id"], r["zone_name"]) for r in rows] == [("RCPL-0001", "VIP Tank"), ("RCPL-0001", "Drain Tank 1"), ("RCPL-0002", "VIP Tank")]
    assert rows[0]["batch_id"] == "BATCH-001" and rows[0]["total_s"] == 100.0 and rows[2]["tracking"].startswith("hidden")


def test_basket_without_visit_still_listed():
    rows = flatten([basket("RCPL-0009", None, 1, "ACTIVE", False, [], None)])
    assert len(rows) == 1 and rows[0]["zone_name"] == "—" and rows[0]["batch_id"] == "—"


def test_tracking_text():
    assert tracking_text(3, False, False) == "track #3"
    assert tracking_text(None, True, False) == "hidden / occluded (kept alive)"
    assert tracking_text(3, False, True) == "completed"


def test_hms():
    assert hms(None) == "" and hms(0) == "00:00:00" and hms(3725.4) == "01:02:05"


def test_batch_summary_finished_only_when_all_baskets_finished():
    a = basket("A", "BATCH-001", 1, "COMPLETED", True, [], 600, start="2026-11-24 10:00:00", end="2026-11-24 10:10:00")
    b = basket("B", "BATCH-001", 2, "ACTIVE", False, [], 300, start="2026-11-24 10:01:00")
    g = batch_summary([a, b])[0]
    assert g["basket_count"] == 2 and g["end_at"] is None and g["status"] == "ACTIVE" and g["baskets"] == "A, B"
    b.update(finished=True, status="COMPLETED", end_at="2026-11-24 10:12:00")
    g = batch_summary([a, b])[0]
    assert g["status"] == "COMPLETED" and g["total_s"] == 720 and g["end_at"] == "2026-11-24 10:12:00"


def test_group_status_precedence():
    assert group_status(["COMPLETED", "ACTIVE"], [True, True]) == "COMPLETED"
    assert group_status(["COMPLETED", "INCOMPLETE"], [True, True]) == "INCOMPLETE"
    assert group_status(["COMPLETED", "ACTIVE"], [True, False]) == "ACTIVE"
