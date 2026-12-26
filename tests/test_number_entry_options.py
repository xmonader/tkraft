"""NumberEntry: arithmetic, hexadecimal and binary, and units."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Iterator
from decimal import Decimal

import pytest

from tkraft.fields import NumberEntry

UNITS = {"mm": 1, "cm": 10, "m": 1000}


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("500x300+0+0")
    tk_root.update()
    yield tk_root
    assert errors == []


def make(screen: tk.Tk, **options: object) -> NumberEntry:
    field = NumberEntry(screen, **options)  # type: ignore[arg-type]
    field.pack(pady=5)
    screen.update()
    return field


def key(widget: tk.Misc, keysym: str) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym)
    widget.update()


def type_in(field: NumberEntry, text: str) -> str:
    """Type key by key, as a user does, so that the filter of the field is used; then press Enter."""
    field.entry.focus_force()
    field.update()
    field.entry.delete(0, "end")
    for character in text:
        field.entry.insert("insert", character)
    key(field.entry, "Return")
    return field.entry.get()


def leave(screen: tk.Tk) -> None:
    other = tk.Entry(screen)
    other.pack()
    other.focus_force()
    screen.update()
    other.destroy()


@pytest.mark.parametrize(("text", "result"), [
    ("12*3+4", "40.00"), ("2+3*4", "14.00"), ("(2+3)*4", "20.00"), ("-2^2", "-4.00"), ("2**3", "8.00"), ("10/4", "2.50"),
    ("0.1+0.2", "0.30"), ("1,000+1", "1001.00"), ("2*-3", "-6.00"), ("7−2×2÷4", "6.00"),
])
def test_arithmetic_is_worked_out_on_enter(screen: tk.Tk, text: str, result: str) -> None:
    field = make(screen, arithmetic=True)
    assert type_in(field, text) == result and field.value == Decimal(result)


def test_arithmetic_is_worked_out_on_leaving(screen: tk.Tk) -> None:
    field = make(screen, arithmetic=True, mode="integer")
    field.entry.focus_force()
    field.update()
    field.entry.insert(0, "12*3+4")
    leave(screen)
    assert field.entry.get() == "40" and field.value == 40 and not field.invalid


@pytest.mark.parametrize(("text", "message"), [
    ("1/0", "divide by zero"), ("0/0", "divide by zero"), ("2+", "number"), ("(2", "number"), ("9^999999", "too large"),
    ("9^9^9", "too large"), ("10^30*10^30", "too large"), ("10^50/10^20", "too large"), ("2^0.5", "whole"), ("(" * 60 + "1" + ")" * 60, "nested"),
    ("1+" * 150 + "1", "long"),
])
def test_what_cannot_be_worked_out_is_an_invalid_value(screen: tk.Tk, text: str, message: str) -> None:
    field = make(screen, arithmetic=True)
    assert type_in(field, text) == text and field.value is None
    assert message in field.tkrad_problem()
    leave(screen)
    assert field.entry.get() == text and field.backing._look[1] == field.palette()["danger"]


def test_without_arithmetic_the_signs_are_refused(screen: tk.Tk) -> None:
    field = make(screen)
    assert type_in(field, "12*3+4") == "1234"


def test_no_names_or_code_get_in(screen: tk.Tk) -> None:
    field = make(screen, arithmetic=True)
    assert not any(character.isalpha() for character in type_in(field, "__import__('os')"))
    assert field.value is None
    with pytest.raises(ValueError):
        field.value = "abs(1)"


def test_the_limits_apply_to_the_result(screen: tk.Tk) -> None:
    field = make(screen, arithmetic=True, mode="integer", maximum=30)
    type_in(field, "12*3")
    leave(screen)
    assert field.value == 36 and "at most 30" in field.tkrad_problem()


@pytest.mark.parametrize(("base", "typed", "shown", "value"), [
    (16, "ff", "0xFF", 255), (16, "0x1f", "0x1F", 31), (16, "-A", "-0xA", -10), (16, "0b1", "0xB1", 177),
    (2, "101", "0b101", 5), (2, "0b11", "0b11", 3),
])
def test_hexadecimal_and_binary(screen: tk.Tk, base: int, typed: str, shown: str, value: int) -> None:
    field = make(screen, mode="integer", base=base)
    type_in(field, typed)
    assert field.value == value
    leave(screen)
    assert field.entry.get() == shown and field.value == value


def test_digits_outside_the_base_cannot_be_typed_and_values_from_code_show_in_the_base(screen: tk.Tk) -> None:
    field = make(screen, mode="integer", base=2, value=6)
    assert field.entry.get() == "0b110"
    assert type_in(field, "12") == "0b1"
    field.value = 9
    assert field.value == 9 and field.entry.get() == "0b1001"
    with pytest.raises(ValueError):
        field.value = "12"
    limited = make(screen, mode="integer", base=16, maximum=255, value=300)
    assert "0xFF" in limited.tkrad_problem()


def test_arithmetic_in_hexadecimal(screen: tk.Tk) -> None:
    field = make(screen, mode="integer", base=16, arithmetic=True)
    type_in(field, "ff+1")
    assert field.value == 256


def test_a_unit_is_converted_and_the_value_stays_in_the_base_unit(screen: tk.Tk) -> None:
    field = make(screen, units=UNITS, unit="mm", decimals=1, value=40)
    assert field.entry.get() == "40.0 mm" and field.value == Decimal(40)
    type_in(field, "2 cm")
    assert field.value == Decimal(20) and field.entry.get() == "20.0"
    leave(screen)
    assert field.entry.get() == "20.0 mm"
    type_in(field, "1.5m")
    assert field.value == Decimal(1500)
    type_in(field, "7")
    assert field.value == Decimal(7)


def test_a_field_that_shows_a_larger_unit(screen: tk.Tk) -> None:
    field = make(screen, units=UNITS, unit="m", decimals=3, maximum=2000)
    field.value = 1234
    assert field.entry.get() == "1.234 m" and field.value == Decimal(1234)
    type_in(field, "250 cm")
    assert field.value == Decimal(2500) and "at most 2.000 m" in field.tkrad_problem()


def test_an_unknown_unit_is_invalid(screen: tk.Tk) -> None:
    field = make(screen, units=UNITS, unit="mm")
    field.entry.insert(0, "2 cmm")
    assert field.value is None and field.tkrad_problem()


@pytest.mark.parametrize(("text", "value"), [
    ("2 cm + 5 mm", 25), ("2 cm * 3", 60), ("1 m / 4", 250), ("2+3", 5), ("1 cm + 1", 11), ("4 m / 2 m", 2), ("(1+1) cm", 20),
])
def test_arithmetic_with_units(screen: tk.Tk, text: str, value: int) -> None:
    field = make(screen, units=UNITS, unit="mm", arithmetic=True, mode="integer")
    type_in(field, text)
    assert field.value == value


@pytest.mark.parametrize("text", ["2 cm * 3 cm", "2 / 1 cm"])
def test_areas_and_inverse_lengths_are_refused(screen: tk.Tk, text: str) -> None:
    field = make(screen, units=UNITS, unit="mm", arithmetic=True)
    type_in(field, text)
    assert field.value is None and field.tkrad_problem()


def test_text_can_be_pasted(screen: tk.Tk) -> None:
    field = make(screen, units=UNITS, unit="mm", arithmetic=True)
    screen.clipboard_clear()
    screen.clipboard_append("2 cm + 1\n")
    field.entry.event_generate("<<Paste>>")
    screen.update()
    assert field.value == Decimal(21)


@pytest.mark.parametrize(("options", "message"), [
    ({"base": 8}, "base"), ({"base": 16}, "integer"), ({"base": 16, "mode": "integer", "thousands": True}, "thousands"),
    ({"base": 2, "mode": "integer", "units": UNITS, "unit": "mm"}, "units"), ({"units": UNITS, "mode": "currency"}, "units"),
    ({"units": UNITS, "mode": "percent"}, "units"), ({"unit": "mm"}, "unit"), ({"units": UNITS, "unit": "km"}, "km"),
    ({"units": {}}, "units"), ({"units": {"cm": 10}}, "factor 1"), ({"units": {"mm": 1, "x": 0}}, "0"),
    ({"units": {"mm": 1, "2x": 2}}, "2x"), ({"units": {"mm": 1, "a+b": 2}}, "a+b"), ({"units": {"mm": 1, "x": "ten"}}, "ten"),
])
def test_combinations_that_make_no_sense(screen: tk.Tk, options: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError) as raised:
        make(screen, **options)
    assert message in str(raised.value)


@pytest.mark.parametrize(("options", "text", "value"), [
    ({"arithmetic": True}, "1.125*8", "9.00"), ({"arithmetic": True}, "2.500*2", "5.00"), ({"arithmetic": True, "mode": "integer"}, "0.125*8", "1"),
    ({"units": UNITS}, "1.234 m", "1234.00"), ({"units": UNITS, "mode": "integer"}, "1.234 m", "1234"),
    ({"units": UNITS}, "1.250 cm", "12.50"), ({"arithmetic": True, "thousands": True}, "1.234.567+0", "1234567.00"),
    ({"arithmetic": True}, "1,000.500+0", "1000.50"), ({"arithmetic": True}, "1.000,500+0", "1000.50"),
])
def test_a_single_point_is_the_decimal_mark_in_calculations_and_measures(screen: tk.Tk, options: dict[str, object], text: str,
                                                                         value: str) -> None:
    field = make(screen, **options)
    type_in(field, text)
    assert field.value == Decimal(value)


def test_a_plain_field_still_reads_a_point_before_three_digits_as_thousands(screen: tk.Tk) -> None:
    field = make(screen, mode="integer")
    type_in(field, "1.234")
    assert field.value == 1234


@pytest.mark.parametrize("how", ["enter", "focus", "arrive", "paste"])
def test_on_change_may_destroy_the_field(screen: tk.Tk, how: str) -> None:
    field = make(screen, arithmetic=True, thousands=True)
    entry = field.entry
    if how == "arrive":
        field.value = 1234  # shown as 1,234.00 until the focus comes
    else:
        entry.focus_force()
        screen.update()
        entry.insert(0, "1+1")
    field.on_change = lambda _value: field.destroy()
    if how == "arrive":
        entry.focus_force()
    elif how == "enter":
        entry.event_generate("<KeyPress>", keysym="Return")
    elif how == "focus":
        other = tk.Entry(screen)
        other.pack()
        other.focus_force()
    else:
        screen.clipboard_clear()
        screen.clipboard_append("2")
        entry.event_generate("<<Paste>>")
    screen.update()
    assert not field.winfo_exists()
