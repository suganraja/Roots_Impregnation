from datetime import datetime

from app.core.time_utils import (
    format_date,
    format_datetime,
    format_time,
    get_current_project_time,
)


def test_backend_time_utils_standard_format():
    assert format_time("2026-12-23T03:44:35Z") == "09:14:35"
    assert format_time("2026-12-23T09:14:35+05:30") == "09:14:35"
    assert format_time("2026-12-23T09:14:35.234+05:30") == "09:14:35"
    assert format_date("2026-12-22T18:30:05Z") == "23-12-2026"
    assert format_datetime("2026-12-22T18:30:05Z") == "23-12-2026 00:00:05"
    assert format_datetime(datetime(2026, 12, 23, 3, 44, 35)) == "23-12-2026 09:14:35"
    assert format_time(None) == "—"
    assert format_datetime("invalid-ts") == "—"
    assert len(get_current_project_time()) == 8 and get_current_project_time()[2] == ":"
