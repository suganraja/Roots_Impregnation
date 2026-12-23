from datetime import datetime, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc
IST = ZoneInfo("Asia/Kolkata")


def utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def aware_utc_now() -> datetime:
    return datetime.now(UTC)


def to_ist(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            return None
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        try:
            value = datetime.fromisoformat(normalized)
        except ValueError:
            return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(IST)


def ist_iso(value: datetime | str | None) -> str | None:
    converted = to_ist(value)
    return converted.isoformat(timespec="seconds") if converted else None


def format_time(value: datetime | str | None, fallback: str = "—") -> str:
    converted = to_ist(value)
    return converted.strftime("%H:%M:%S") if converted else fallback


def format_date(value: datetime | str | None, fallback: str = "—") -> str:
    converted = to_ist(value)
    return converted.strftime("%d-%m-%Y") if converted else fallback


def format_datetime(value: datetime | str | None, fallback: str = "—") -> str:
    converted = to_ist(value)
    return converted.strftime("%d-%m-%Y %H:%M:%S") if converted else fallback


def get_current_project_time() -> str:
    return aware_utc_now().astimezone(IST).strftime("%H:%M:%S")
