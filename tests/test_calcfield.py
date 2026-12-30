"""Calculator and CalcField: exact arithmetic, the keys, the mouse, errors, and the panel of the field."""

from __future__ import annotations

import tkinter as tk
from decimal import Decimal
from typing import Any

import pytest

from tkraft import theme
from tkraft.calcfield import CalcField, Calculator, calculate


def show_calc(root: tk.Tk, **options: Any) -> Calculator:
    root.deiconify()
    calc = Calculator(root, **options)
    calc.pack()
    root.update()
    calc.focus_force()
    root.update()
    return calc


def show_field(root: tk.Tk, **options: Any) -> CalcField:
    root.deiconify()
    root.geometry("300x80+0+0")
    field = CalcField(root, **options)
    field.pack(fill="x", padx=10, pady=10)
    root.update()
    field.entry.focus_force()
    root.update()
    return field


def keys(widget: tk.Misc, text: str) -> None:
    names = {"+": "plus", "-": "minus", "*": "asterisk", "/": "slash", ".": "period", ",": "comma", "(": "parenleft", ")": "parenright",
             "=": "equal", "^": "asciicircum", "\n": "Return", "\b": "BackSpace", "\x1b": "Escape"}
    for char in text:
        widget.event_generate(f"<KeyPress-{names.get(char, char)}>")
    widget.update()


def click(calc: Calculator, key: str) -> None:
    left, top, right, bottom = calc.box_of(key)
    for sequence in ("<Button-1>", "<ButtonRelease-1>"):
        calc.event_generate(sequence, x=(left + right) // 2, y=(top + bottom) // 2)
    calc.update()


def line(calc: Calculator) -> str:
    calc.update()
    return str(calc.itemcget(calc.find_withtag("line")[0], "text"))


@pytest.mark.parametrize(("text", "result"), [
    ("0.1+0.2", "0.3"), ("1/3*3", "1"), ("2+3*4", "14"), ("(2+3)*4", "20"), ("1,000+5", "1005"), ("2^10", "1024"), ("-5^2", "-25"),
    ("10/4", "2.5"),
])
def test_calculate(text: str, result: str) -> None:
    assert str(calculate(text)) == result


@pytest.mark.parametrize("text", ["", "1/0", "(1", "1.2.3", "__import__('os')", "9" * 500, "2^1000", "(" * 100 + "1"])
def test_calculate_refuses(text: str) -> None:
    with pytest.raises(ValueError, match=r"\w"):
        calculate(text)


def test_typing_and_equals(tk_root: tk.Tk) -> None:
    calc = show_calc(tk_root)
    told: list[Any] = []
    calc.on_change = told.append
    keys(calc, "12*3")
    assert line(calc) == "12\u00d73" and calc.value is None
    keys(calc, "\n")
    assert calc.value == 36 and line(calc) == "36" and told == [Decimal(36)]
    keys(calc, "+4=")
    assert calc.value == 40
    keys(calc, "7")  # a digit after a result starts over
    assert line(calc) == "7" and calc.value == 40


def test_the_chain_keeps_more_digits_than_shown_and_a_negative_result_stays_one_number(tk_root: tk.Tk) -> None:
    calc = show_calc(tk_root)
    keys(calc, "1/3\n")
    assert line(calc) == "0.3333333333333333"
    keys(calc, "*3\n")
    assert calc.value == 1
    keys(calc, "\x1b0-5\n^2\n")
    assert calc.value == 25


def test_backspace_clear_and_comma(tk_root: tk.Tk) -> None:
    calc = show_calc(tk_root)
    keys(calc, "12,5\b")
    assert line(calc) == "12."
    keys(calc, "\x1b")
    assert line(calc) == "0"
    keys(calc, "9\n\b")  # Backspace on a result empties it
    assert line(calc) == "0" and calc.value == 9


def test_an_error_keeps_the_value_and_what_was_typed(tk_root: tk.Tk) -> None:
    calc = show_calc(tk_root, value=7)
    keys(calc, "\x1b1/0\n")
    assert calc.value == 7 and calc.error == "Cannot divide by zero." and line(calc) == "1\u00f70"
    keys(calc, "\b2\n")
    assert calc.error == "" and calc.value == Decimal("0.5")


def test_clicking_the_keys(tk_root: tk.Tk) -> None:
    calc = show_calc(tk_root)
    for key in ("8", "-", "3", "="):
        click(calc, key)
    assert calc.value == 5
    calc.event_generate("<Button-1>", x=calc.box_of("1")[0] + 5, y=calc.box_of("1")[1] + 5)
    calc.event_generate("<ButtonRelease-1>", x=1, y=1)  # let go elsewhere: nothing
    calc.update()
    assert line(calc) == "5"


def test_paste_takes_a_number_or_a_calculation(tk_root: tk.Tk) -> None:
    calc = show_calc(tk_root)
    calc.clipboard_clear()
    calc.clipboard_append(" 1,250.5 \n")
    calc.event_generate("<<Paste>>")
    assert line(calc) == "1250.5"
    calc.clipboard_clear()
    calc.clipboard_append("rm -rf")
    calc.event_generate("<<Paste>>")
    assert line(calc) == "1250.5"


def test_a_long_entry_stops_and_shows_its_end(tk_root: tk.Tk) -> None:
    calc = show_calc(tk_root)
    for _ in range(300):
        calc.press("1")
    assert len(calc.expression) == 200 and line(calc).startswith("\u2026")
    with pytest.raises(ValueError, match="key"):
        calc.press("x")


@pytest.mark.parametrize("value", [float("nan"), float("inf"), "abc", True, Decimal("1e500"), [1]])
def test_bad_values(tk_root: tk.Tk, value: Any) -> None:
    with pytest.raises(ValueError, match="value"):
        Calculator(tk_root, value=value)
    with pytest.raises(ValueError, match="value"):
        CalcField(tk_root, value=value)


def test_disabled(tk_root: tk.Tk) -> None:
    calc = show_calc(tk_root, state="disabled")
    keys(calc, "1\n")
    click(calc, "2")
    assert line(calc) == "0" and calc.value is None
    field = show_field(tk_root, state="disabled", value=3)
    field.open_popup()
    assert not field.is_open


def test_the_field_reads_a_number_or_a_calculation(tk_root: tk.Tk) -> None:
    field = show_field(tk_root, value="12.50")
    assert field.value == Decimal("12.5") and field.text == "12.5"
    field.entry.delete(0, "end")
    field.entry.insert(0, "2*(3+4)")
    keys(field.entry, "\n")
    assert field.value == 14 and field.text == "14"
    field.entry.delete(0, "end")
    field.entry.insert(0, "2*")
    keys(field.entry, "\n")
    assert field.error and field.value == 14
    keys(field.entry, "\x1b")
    assert field.text == "14" and field.error == ""
    field.entry.delete(0, "end")
    keys(field.entry, "\n")
    assert field.value is None


def test_the_panel_puts_the_result_in_the_field(tk_root: tk.Tk) -> None:
    field = show_field(tk_root, value=10)
    told: list[Any] = []
    field.on_change = told.append
    field.entry.event_generate("<F4>")
    tk_root.update()
    calc = field.calculator
    assert field.is_open and calc is not None and tk_root.focus_get() is calc
    keys(calc, "*3\n")
    assert field.value == 30 and field.text == "30" and told == [Decimal(30)]
    assert not field.is_open and field.calculator is None and tk_root.focus_lastfor() is field.entry


@pytest.mark.parametrize("key", ["<Escape>", "<Tab>"])
def test_the_panel_closes_without_a_change(tk_root: tk.Tk, key: str) -> None:
    field = show_field(tk_root, value=10)
    field.toggle_popup()
    tk_root.update()
    assert field.calculator is not None
    keys(field.calculator, "+5")
    field.calculator.event_generate(key)
    tk_root.update()
    assert not field.is_open and field.value == 10 and field.text == "10"


@pytest.mark.parametrize("style", ["modern", "win95", "beos"])
def test_styles_and_clean_destroy(tk_root: tk.Tk, style: str, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda *args: errors.append(args))
    look = theme.attach(tk_root, {"style": style})
    field = show_field(tk_root, value=10)
    field.open_popup()
    look.set_mode("dark")
    look.set_contrast("high")
    tk_root.update()
    field.destroy()
    tk_root.update()
    assert errors == []
