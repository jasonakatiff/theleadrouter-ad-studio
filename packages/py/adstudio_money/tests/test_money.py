"""Unit tests for the database-free adstudio_money contract package."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from adstudio_money import (
    assert_non_negative_minor,
    format_minor,
    money_add,
    money_sub,
    parse_major_to_minor,
)

FORBIDDEN_FLOAT_MSG = (
    "Floating-point values are forbidden for money; use integer minor units or Decimal strings"
)


@pytest.mark.parametrize("bad_float", [19.99, 0.0, -1.25, float("nan"), float("inf")])
def test_rejects_floats_across_all_operations_with_canonical_message(bad_float: float) -> None:
    calls = [
        lambda: money_add(bad_float, 100),  # type: ignore[arg-type]
        lambda: money_add(100, bad_float),  # type: ignore[arg-type]
        lambda: money_sub(bad_float, 100),  # type: ignore[arg-type]
        lambda: money_sub(100, bad_float),  # type: ignore[arg-type]
        lambda: parse_major_to_minor(bad_float),  # type: ignore[arg-type]
        lambda: format_minor(bad_float),  # type: ignore[arg-type]
        lambda: assert_non_negative_minor(bad_float),  # type: ignore[arg-type]
    ]
    for fn in calls:
        with pytest.raises(TypeError) as exc_info:
            fn()
        assert str(exc_info.value) == FORBIDDEN_FLOAT_MSG


@pytest.mark.parametrize("bad_bool", [True, False])
def test_rejects_booleans_across_all_operations(bad_bool: bool) -> None:
    calls = [
        lambda: money_add(bad_bool, 100),
        lambda: money_add(100, bad_bool),
        lambda: money_sub(bad_bool, 100),
        lambda: money_sub(100, bad_bool),
        lambda: parse_major_to_minor(bad_bool),
        lambda: parse_major_to_minor("10.00", decimals=bad_bool),
        lambda: format_minor(bad_bool),
        lambda: format_minor(100, decimals=bad_bool),
        lambda: assert_non_negative_minor(bad_bool),
    ]
    for fn in calls:
        with pytest.raises(TypeError):
            fn()


def test_money_add_and_sub_integer_minor_units() -> None:
    assert money_add(1999, 1) == 2000
    assert money_add(0, 0) == 0
    assert money_add(-500, 250) == -250
    assert money_add(10_000_000_00, 55) == 10_000_000_55

    assert money_sub(2000, 1) == 1999
    assert money_sub(100, 250) == -150
    assert money_sub(-100, -100) == 0


def test_parse_major_to_minor_exact_decimal_conversion() -> None:
    assert parse_major_to_minor("19.99") == 1999
    assert parse_major_to_minor("0.29") == 29
    assert parse_major_to_minor("0.10") + parse_major_to_minor("0.20") == 30
    assert parse_major_to_minor("-0.50") == -50
    assert parse_major_to_minor("19.5") == 1950
    assert parse_major_to_minor("42") == 4200
    assert parse_major_to_minor(42) == 4200
    assert parse_major_to_minor(0) == 0
    assert parse_major_to_minor(-7) == -700
    assert parse_major_to_minor("1.234567", decimals=6) == 1234567
    assert parse_major_to_minor("500", decimals=0) == 500


@pytest.mark.parametrize(
    "bad_amount,decimals",
    [
        ("19.999", 2),
        ("19.990", 2),
        ("0.001", 2),
        ("42.5", 0),
        ("NaN", 2),
        ("sNaN", 2),
        ("Infinity", 2),
        ("-Infinity", 2),
        ("Inf", 2),
        ("", 2),
        ("   ", 2),
        ("not-a-number", 2),
    ],
)
def test_parse_major_to_minor_rejects_excess_precision_and_non_finite(
    bad_amount: str, decimals: int
) -> None:
    with pytest.raises(ValueError):
        parse_major_to_minor(bad_amount, decimals=decimals)


def test_format_minor_renders_signed_fixed_decimals() -> None:
    assert format_minor(1999) == "19.99"
    assert format_minor(-50) == "-0.50"
    assert format_minor(-5) == "-0.05"
    assert format_minor(0) == "0.00"
    assert format_minor(5) == "0.05"
    assert format_minor(-1999) == "-19.99"
    assert format_minor(500, decimals=0) == "500"
    assert format_minor(-500, decimals=0) == "-500"
    assert format_minor(123456, decimals=6) == "0.123456"

    with pytest.raises(ValueError):
        format_minor(100, decimals=-1)


def test_assert_non_negative_minor() -> None:
    assert assert_non_negative_minor(0) == 0
    assert assert_non_negative_minor(2500, field="daily_budget_minor") == 2500

    with pytest.raises(ValueError) as exc_info:
        assert_non_negative_minor(-1, field="daily_budget_minor")
    assert "daily_budget_minor" in str(exc_info.value)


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
