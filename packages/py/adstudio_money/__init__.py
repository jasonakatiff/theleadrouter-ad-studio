"""Database-free integer minor-unit money arithmetic and formatting."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, localcontext

__all__ = [
    "assert_non_negative_minor",
    "format_minor",
    "money_add",
    "money_sub",
    "parse_major_to_minor",
]

_FLOAT_FORBIDDEN_MESSAGE = (
    "Floating-point values are forbidden for money; use integer minor units or Decimal strings"
)


def _require_minor_int(value: object, field: str = "amount") -> int:
    if isinstance(value, float):
        raise TypeError(_FLOAT_FORBIDDEN_MESSAGE)
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field} must be an integer minor-unit value")
    return value


def _require_decimals(decimals: int) -> int:
    if isinstance(decimals, float):
        raise TypeError(_FLOAT_FORBIDDEN_MESSAGE)
    if isinstance(decimals, bool) or not isinstance(decimals, int):
        raise TypeError("decimals must be a non-negative integer")
    if decimals < 0:
        raise ValueError("decimals must be non-negative")
    return decimals


def money_add(a_minor: int, b_minor: int) -> int:
    """Add two integer minor-unit money amounts."""
    left = _require_minor_int(a_minor, "a_minor")
    right = _require_minor_int(b_minor, "b_minor")
    return left + right


def money_sub(a_minor: int, b_minor: int) -> int:
    """Subtract b_minor from a_minor using integer minor units."""
    left = _require_minor_int(a_minor, "a_minor")
    right = _require_minor_int(b_minor, "b_minor")
    return left - right


def parse_major_to_minor(amount: str | int, decimals: int = 2) -> int:
    """Convert an exact major-unit Decimal string or integer to integer minor units."""
    scale_decimals = _require_decimals(decimals)
    if isinstance(amount, float):
        raise TypeError(_FLOAT_FORBIDDEN_MESSAGE)
    if isinstance(amount, bool) or not isinstance(amount, (str, int)):
        raise TypeError("amount must be an integer or Decimal string")

    with localcontext() as ctx:
        ctx.prec = max(64, len(str(amount)) + scale_decimals + 8)
        if isinstance(amount, int):
            dec = Decimal(amount)
        else:
            if not amount or not amount.strip() or amount.strip() != amount:
                raise ValueError("Money string must be a trimmed non-empty decimal value")
            try:
                dec = Decimal(amount)
            except InvalidOperation:
                raise ValueError(f"Invalid decimal money string: {amount!r}") from None

        if not dec.is_finite():
            raise ValueError("Money amount must be a finite decimal value")

        exponent = dec.as_tuple().exponent
        if not isinstance(exponent, int) or exponent < -scale_decimals:
            raise ValueError(
                f"Money amount exceeds maximum precision of {scale_decimals} decimal places"
            )

        scaled = dec.scaleb(scale_decimals)
        if scaled != scaled.to_integral_exact():
            raise ValueError(
                f"Money amount exceeds maximum precision of {scale_decimals} decimal places"
            )
        return int(scaled)


def format_minor(amount_minor: int, decimals: int = 2) -> str:
    """Format integer minor units as a fixed-point major-unit string."""
    minor_value = _require_minor_int(amount_minor, "amount_minor")
    scale_decimals = _require_decimals(decimals)

    sign = "-" if minor_value < 0 else ""
    abs_minor = abs(minor_value)
    if scale_decimals == 0:
        return f"{sign}{abs_minor}"

    divisor = 10**scale_decimals
    major_part, frac_part = divmod(abs_minor, divisor)
    return f"{sign}{major_part}.{frac_part:0{scale_decimals}d}"


def assert_non_negative_minor(amount_minor: int, field: str = "amount") -> int:
    """Validate that an integer minor-unit value is >= 0 and return it."""
    minor_value = _require_minor_int(amount_minor, field)
    if minor_value < 0:
        raise ValueError(f"{field} must be non-negative, got {minor_value}")
    return minor_value
