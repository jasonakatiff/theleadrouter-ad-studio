"""Unit tests for the database-free adstudio_time contract package."""

from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from adstudio_time import (
    DEFAULT_WORKSPACE_TIMEZONE,
    format_utc_iso,
    utc_now,
    validate_timezone,
    workspace_date_bounds_utc,
    workspace_midnight_utc,
)


def test_default_workspace_timezone_and_validation() -> None:
    assert DEFAULT_WORKSPACE_TIMEZONE == "America/Los_Angeles"
    assert validate_timezone(None) == "America/Los_Angeles"
    assert validate_timezone("") == "America/Los_Angeles"
    assert validate_timezone("   ") == "America/Los_Angeles"
    assert validate_timezone("UTC") == "UTC"
    assert validate_timezone("America/New_York") == "America/New_York"

    for invalid_zone in ["Not/A_Real_Zone", "Mars/Olympus", "../UTC", "/var/zoneinfo/UTC"]:
        with pytest.raises(ValueError):
            validate_timezone(invalid_zone)


def test_utc_now_returns_timezone_aware_utc() -> None:
    now = utc_now()
    assert isinstance(now, datetime)
    assert now.tzinfo == timezone.utc
    assert now.utcoffset() == timedelta(0)


def test_workspace_midnight_utc_handles_standard_daylight_and_dst() -> None:
    winter = workspace_midnight_utc("2026-01-15")
    assert winter == datetime(2026, 1, 15, 8, 0, 0, tzinfo=timezone.utc)

    summer = workspace_midnight_utc("2026-07-15", "America/Los_Angeles")
    assert summer == datetime(2026, 7, 15, 7, 0, 0, tzinfo=timezone.utc)

    spring_start = workspace_midnight_utc("2026-03-08", "America/Los_Angeles")
    spring_next = workspace_midnight_utc("2026-03-09", "America/Los_Angeles")
    assert spring_start == datetime(2026, 3, 8, 8, 0, 0, tzinfo=timezone.utc)
    assert spring_next == datetime(2026, 3, 9, 7, 0, 0, tzinfo=timezone.utc)
    assert spring_next - spring_start == timedelta(hours=23)

    fall_start = workspace_midnight_utc("2026-11-01", "America/Los_Angeles")
    fall_next = workspace_midnight_utc("2026-11-02", "America/Los_Angeles")
    assert fall_start == datetime(2026, 11, 1, 7, 0, 0, tzinfo=timezone.utc)
    assert fall_next == datetime(2026, 11, 2, 8, 0, 0, tzinfo=timezone.utc)
    assert fall_next - fall_start == timedelta(hours=25)

    for bad_date in ["2026-02-30", "20261206", "2026-12-06T00:00:00", "", "bad-date"]:
        with pytest.raises(ValueError):
            workspace_midnight_utc(bad_date)


def test_workspace_date_bounds_utc_half_open_and_validation() -> None:
    spring_lo, spring_hi = workspace_date_bounds_utc(
        "2026-03-08", "2026-03-08", "America/Los_Angeles"
    )
    assert spring_lo == datetime(2026, 3, 8, 8, 0, 0, tzinfo=timezone.utc)
    assert spring_hi == datetime(2026, 3, 9, 7, 0, 0, tzinfo=timezone.utc)
    assert spring_hi - spring_lo == timedelta(hours=23)

    fall_lo, fall_hi = workspace_date_bounds_utc(
        "2026-11-01", "2026-11-01", "America/Los_Angeles"
    )
    assert fall_hi - fall_lo == timedelta(hours=25)

    week_lo, week_hi = workspace_date_bounds_utc("2026-01-01", "2026-01-07", "UTC")
    assert week_lo == datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    assert week_hi == datetime(2026, 1, 8, 0, 0, 0, tzinfo=timezone.utc)

    with pytest.raises(ValueError):
        workspace_date_bounds_utc("2026-05-10", "2026-05-09", "America/Los_Angeles")


def test_format_utc_iso_converts_offsets_and_rejects_naive() -> None:
    utc_dt = datetime(2026, 12, 6, 21, 40, 15, tzinfo=timezone.utc)
    assert format_utc_iso(utc_dt) == "2026-12-06T21:40:15Z"

    la_dt = datetime(2026, 12, 6, 13, 40, 15, tzinfo=ZoneInfo("America/Los_Angeles"))
    assert format_utc_iso(la_dt) == "2026-12-06T21:40:15Z"

    with pytest.raises(ValueError):
        format_utc_iso(datetime(2026, 12, 6, 21, 40, 15))


def test_package_has_zero_app_backend_or_orm_imports() -> None:
    pkg_init = Path(__file__).resolve().parents[1] / "__init__.py"
    tree = ast.parse(pkg_init.read_text(), filename=str(pkg_init))
    forbidden_prefixes = ("app", "backend", "sqlalchemy")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(forbidden_prefixes)
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith(forbidden_prefixes)
