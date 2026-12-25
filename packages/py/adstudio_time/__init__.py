"""Database-free UTC timestamp and workspace timezone date-boundary utilities."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

__all__ = [
    "DEFAULT_WORKSPACE_TIMEZONE",
    "format_utc_iso",
    "utc_now",
    "validate_timezone",
    "workspace_date_bounds_utc",
    "workspace_midnight_utc",
]

DEFAULT_WORKSPACE_TIMEZONE = "America/Los_Angeles"
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_timezone(tz_name: str | None) -> str:
    """Validate an IANA timezone name, defaulting empty or None to America/Los_Angeles."""
    if tz_name is None:
        return DEFAULT_WORKSPACE_TIMEZONE
    if not isinstance(tz_name, str):
        raise TypeError("Timezone name must be a string or None")

    cleaned = tz_name.strip()
    if not cleaned:
        return DEFAULT_WORKSPACE_TIMEZONE
    if cleaned.startswith("/") or ".." in cleaned:
        raise ValueError(f"Invalid IANA timezone: {cleaned!r}")

    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        raise ValueError(f"Invalid IANA timezone: {cleaned!r}") from None

    return cleaned


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def _parse_iso_date(date_str: str) -> date:
    if not isinstance(date_str, str):
        raise TypeError("Date value must be a YYYY-MM-DD string")
    if not _ISO_DATE_RE.fullmatch(date_str):
        raise ValueError(f"Date must match YYYY-MM-DD, got {date_str!r}")
    return date.fromisoformat(date_str)


def workspace_midnight_utc(date_str: str, tz_name: str | None = None) -> datetime:
    """Convert YYYY-MM-DD local midnight in tz_name into an exact UTC datetime."""
    local_date = _parse_iso_date(date_str)
    zone = ZoneInfo(validate_timezone(tz_name))
    local_midnight = datetime(
        local_date.year,
        local_date.month,
        local_date.day,
        0,
        0,
        0,
        fold=0,
        tzinfo=zone,
    )
    return local_midnight.astimezone(timezone.utc)


def workspace_date_bounds_utc(
    start_date: str, end_date: str, tz_name: str | None = None
) -> tuple[datetime, datetime]:
    """Return half-open UTC bounds [start_midnight_utc, day_after_end_midnight_utc)."""
    start_d = _parse_iso_date(start_date)
    end_d = _parse_iso_date(end_date)
    resolved_tz = validate_timezone(tz_name)
    if end_d < start_d:
        raise ValueError("end_date must be on or after start_date")

    next_day = end_d + timedelta(days=1)
    return (
        workspace_midnight_utc(start_d.isoformat(), resolved_tz),
        workspace_midnight_utc(next_day.isoformat(), resolved_tz),
    )


def format_utc_iso(dt: datetime) -> str:
    """Format a timezone-aware datetime as a UTC ISO8601 string ending in Z."""
    if not isinstance(dt, datetime):
        raise TypeError("Expected a datetime instance")
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError("Naive datetimes are forbidden; supply a timezone-aware datetime")
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
