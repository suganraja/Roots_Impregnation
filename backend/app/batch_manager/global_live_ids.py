from __future__ import annotations

from datetime import date, datetime
from typing import Iterable


def next_daily_number(prefix: str, when: date | datetime, values: Iterable[str | None]) -> int:
    marker = f"{prefix}-{when:%Y%m%d}-"
    numbers = []
    for value in values:
        if not isinstance(value, str) or not value.startswith(marker):
            continue
        suffix = value[len(marker):]
        if suffix.isdigit():
            numbers.append(int(suffix))
    return max(numbers, default=0) + 1


def daily_identifier(prefix: str, when: date | datetime, number: int, width: int) -> str:
    if not prefix or number < 1 or width < 1:
        raise ValueError("A prefix, positive sequence number, and positive width are required.")
    return f"{prefix}-{when:%Y%m%d}-{number:0{width}d}"
