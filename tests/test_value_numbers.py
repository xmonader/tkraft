"""Locale-neutral number reading and fixed-decimal formatting."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tkraft.value import format_number, parse_number


@pytest.mark.parametrize(
    ("text", "decimals", "expected"),
    [
        ("1,234.56", 2, "1234.56"),
        ("1.234,56", 2, "1234.56"),
        ("1.234", 0, "1234"),  # a whole-number field: three digits after one mark are a group
        ("1.234", 3, "1.234"),
        ("1,234", None, "1234"),
        ("1,5", 2, "1.5"),
        ("1,234,567", 0, "1234567"),
        ("-3", 0, "-3"),
        ("(12.50)", 2, "-12.50"),
        ("$ 1 000", 0, "1000"),
        ("\u22125", 0, "-5"),
        (".5", 1, "0.5"),
        ("0.123", 2, "0.123"),
        ("1.5%", 1, "1.5"),
        ("  42  ", 0, "42"),
    ],
)
def test_text_is_read_whatever_mark_the_writer_used(text: str, decimals: int | None, expected: str) -> None:
    assert parse_number(text, decimals) == Decimal(expected)


@pytest.mark.parametrize("text", ["abc", "12-3", "1.2,3.4", "1,23,4", "1,234.5.6", "--", "1e5x", "+-3"])
def test_garbage_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        parse_number(text)


def test_empty_text_is_no_number() -> None:
    assert parse_number("") is None and parse_number("   ") is None and parse_number(None) is None  # type: ignore[arg-type]


def test_formatting_rounds_half_up_and_groups_on_request() -> None:
    assert format_number(Decimal("2.675"), 2) == "2.68"
    assert format_number(1234567.891, 2, thousands=True) == "1,234,567.89"
    assert format_number(3, 0) == "3"
    assert format_number(Decimal("-0.005"), 2) == "-0.01"
    assert format_number(0.1, 3) == "0.100"
