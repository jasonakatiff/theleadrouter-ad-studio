"""Delivery job state machine, minor-unit budget validation, and timezone date bounds."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

try:
    from adstudio_money import assert_non_negative_minor, parse_major_to_minor
    from adstudio_time import utc_now, validate_timezone, workspace_date_bounds_utc
except ModuleNotFoundError:
    for _pkg_path in (
        Path(__file__).resolve().parents[4] / "packages/py",
        Path("/opt/adstudio/py"),
    ):
        if _pkg_path.exists() and str(_pkg_path) not in sys.path:
            sys.path.append(str(_pkg_path))
    from adstudio_money import assert_non_negative_minor, parse_major_to_minor
    from adstudio_time import utc_now, validate_timezone, workspace_date_bounds_utc

from .models import DeliveryJob

DELIVERY_JOB_STATUSES: tuple[str, ...] = (
    "queued",
    "working",
    "succeeded",
    "failed",
    "needs_reconciliation",
    "cancelled",
)

DELIVERY_JOB_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "queued": ("working", "failed", "cancelled"),
    "working": ("queued", "succeeded", "failed", "needs_reconciliation"),
    "succeeded": (),
    "failed": ("queued",),
    "needs_reconciliation": ("succeeded",),
    "cancelled": (),
}


class InvalidDeliveryTransitionError(ValueError):
    """Raised when a delivery job attempts an unsupported status transition."""

    def __init__(self, from_status: str, to_status: str) -> None:
        super().__init__(
            f"Invalid delivery_job state transition from '{from_status}' to '{to_status}'."
        )
        self.from_status = from_status
        self.to_status = to_status


def can_transition_delivery_job(from_status: str, to_status: str) -> bool:
    """Return True when transitioning from from_status to to_status is permitted."""
    allowed = DELIVERY_JOB_TRANSITIONS.get(from_status)
    if allowed is None or to_status not in DELIVERY_JOB_TRANSITIONS:
        return False
    return to_status in allowed


def validate_delivery_job_transition(from_status: str, to_status: str) -> str:
    """Validate a delivery job status transition and return to_status."""
    if not can_transition_delivery_job(from_status, to_status):
        raise InvalidDeliveryTransitionError(from_status, to_status)
    return to_status


def transition_delivery_job(job: DeliveryJob, to_status: str) -> DeliveryJob:
    """Validate and apply a status transition on a DeliveryJob model instance."""
    job.status = validate_delivery_job_transition(str(job.status), to_status)
    return job


def validate_budget_minor(
    amount: str | int | None,
    *,
    decimals: int = 2,
    min_minor: int = 0,
    field: str = "daily_budget_minor",
) -> int | None:
    """Parse or validate a budget value into integer minor units without floats."""
    if amount is None or amount == "":
        return None
    if isinstance(amount, float):
        raise TypeError("Floating-point values are forbidden for money; use minor ints or strings")
    if isinstance(amount, str):
        minor = parse_major_to_minor(amount.strip(), decimals=decimals)
    elif isinstance(amount, int) and not isinstance(amount, bool):
        minor = amount
    else:
        raise TypeError(f"{field} must be an integer minor-unit value or decimal string")
    assert_non_negative_minor(minor, field=field)
    if minor < min_minor:
        raise ValueError(f"{field} ({minor}) is below minimum {min_minor}")
    return minor


def delivery_report_bounds_utc(
    days: int,
    tz_name: str | None = None,
    *,
    reference_utc: datetime | None = None,
) -> tuple[date, date, datetime, datetime]:
    """Compute inclusive local [start_date, end_date] and half-open UTC bounds for days."""
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise ValueError("days must be a positive integer")
    resolved_tz = validate_timezone(tz_name)
    now_val = reference_utc if reference_utc is not None else utc_now()
    local_today = now_val.astimezone(ZoneInfo(resolved_tz)).date()
    local_start = local_today - timedelta(days=days - 1)
    utc_start, utc_end = workspace_date_bounds_utc(
        local_start.isoformat(), local_today.isoformat(), resolved_tz
    )
    return local_start, local_today, utc_start, utc_end
