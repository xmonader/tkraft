"""TimeField: typing, stepping, the list, limits, looks."""

from __future__ import annotations

import datetime
import tkinter as tk
from collections.abc import Iterator

import pytest

from tkraft import theme
from tkraft.pickers import TimeField, parse_time

T = datetime.time

@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    """A visible window; a test fails when a callback raised."""
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("700x600+0+0")
    tk_root.update()
    yield tk_root
    assert errors == []


def key(widget: tk.Misc, keysym: str, state: int = 0) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    widget.update()


def click(widget: tk.Misc, x: int, y: int, state: int = 0) -> None:
    widget.event_generate("<ButtonPress-1>", x=x, y=y, state=state)
    widget.event_generate("<ButtonRelease-1>", x=x, y=y, state=state)
    widget.update()



@pytest.mark.parametrize(
    ("text", "time"),
    [("9", T(9)), ("930", T(9, 30)), ("0930", T(9, 30)), ("9:30", T(9, 30)), ("21.05", T(21, 5)), ("9:30 pm", T(21, 30)), ("12 am", T(0)),
     ("12p", T(12)), ("9.15 a.m.", T(9, 15)), ("9:30:15", T(9, 30, 15)), ("093015", T(9, 30, 15))],
)
def test_the_ways_to_write_a_time(text: str, time: datetime.time) -> None:
    assert parse_time(text) == time


@pytest.mark.parametrize("text", ["", "24", "9:60", "15 pm", "0 am", "9:3x", "nine", "9:30:61", "12345678"])
def test_what_is_no_time(text: str) -> None:
    with pytest.raises(ValueError, match="is not a time"):
        parse_time(text)


def make(screen: tk.Tk, **options: object) -> TimeField:
    field = TimeField(screen, **options)  # type: ignore[arg-type]
    field.pack(pady=10)
    screen.update()
    return field


def test_the_value_is_shown_in_the_chosen_form(screen: tk.Tk) -> None:
    assert make(screen, value="21:05").text == "21:05"
    assert make(screen, value=T(21, 5), hour12=True).text == "9:05 PM"
    assert make(screen, value=T(0, 5, 9), seconds=True).text == "00:05:09"
    assert make(screen, value=T(0, 5), hour12=True).text == "12:05 AM"
    field = make(screen)
    assert field.value is None and field.text == ""


def test_typed_text_is_read_on_enter_and_an_error_marks_the_field(screen: tk.Tk) -> None:
    field = make(screen)
    seen: list[object] = []
    field.on_change = seen.append
    field.entry.insert(0, "930")
    key(field.entry, "Return")
    assert field.value == T(9, 30) and field.text == "09:30" and seen == [T(9, 30)]
    field.entry.delete(0, "end")
    field.entry.insert(0, "soon")
    key(field.entry, "Return")
    assert field.value == T(9, 30) and "like 13:45" in field.error
    assert field.backing._look[1] == field.palette()["danger"]
    key(field.entry, "Escape")
    assert field.error == "" and field.text == "09:30"
    field.entry.delete(0, "end")
    key(field.entry, "Return")
    assert field.value is None


def test_up_and_down_change_the_part_the_cursor_is_in(screen: tk.Tk) -> None:
    field = make(screen, value=T(9, 30), step=15, hour12=True)
    field.entry.icursor(0)
    key(field.entry, "Up")
    assert field.value == T(10, 30)
    field.entry.selection_clear()
    field.entry.icursor(4)
    key(field.entry, "Down")
    assert field.value == T(10, 15)
    field.entry.icursor("end")
    key(field.entry, "Up")
    assert field.value == T(22, 15) and field.text == "10:15 PM"
    late = make(screen, value=T(23, 50), step=15)
    late.entry.icursor("end")
    key(late.entry, "Up")
    assert late.value == T(0, 5)
    empty = make(screen)
    key(empty.entry, "Up")
    assert empty.value is not None


def test_the_list_opens_at_the_value_and_a_click_picks(screen: tk.Tk) -> None:
    field = make(screen, value=T(9, 30))
    click(field.button, 4, 4)
    assert field.is_open and field._list is not None
    rows = field._list
    assert rows.rows[rows.marked] == "09:30" and rows.row_box(rows.marked) is not None and rows.rows[0] == "00:00"
    left, top, _wide, high = rows.row_box(rows.marked + 1)  # type: ignore[misc]
    click(rows, left + 5, top + high // 2)
    assert field.value == T(10, 0) and not field.is_open


def test_the_keys_open_the_list_move_in_it_and_pick(screen: tk.Tk) -> None:
    field = make(screen, value=T(9), list_step=60)
    key(field.entry, "F4")
    assert field.is_open
    for _ in range(2):
        field.entry.event_generate("<KeyPress>", keysym="Down")
    assert field.value == T(9)  # not before Enter
    field.entry.event_generate("<KeyPress>", keysym="Return")
    screen.update()
    assert field.value == T(11) and not field.is_open
    key(field.entry, "F4")
    field.entry.event_generate("<KeyPress>", keysym="Escape")
    screen.update()
    assert not field.is_open and field.value == T(11)


def test_limits_bound_the_list_the_keys_and_the_text(screen: tk.Tk) -> None:
    field = make(screen, value=T(9), minimum=T(9), maximum="17:00", list_step=60)
    field.open_popup()
    assert field._list is not None and (field._list.rows[0], field._list.rows[-1]) == ("09:00", "17:00")
    field.close_popup()
    field.entry.icursor(0)
    key(field.entry, "Down")
    assert field.value == T(9)
    with pytest.raises(ValueError, match="on or before 17:00"):
        field.value = T(18)
    field.entry.delete(0, "end")
    field.entry.insert(0, "8")
    key(field.entry, "Return")
    assert field.value == T(9) and "on or after 09:00" in field.error


@pytest.mark.parametrize(
    ("options", "message"),
    [({"step": 0}, "step"), ({"list_step": -1}, "list_step"), ({"state": "asleep"}, "state"), ({"value": "nonsense"}, "nonsense"),
     ({"minimum": T(9), "maximum": T(8)}, "after the maximum")],
)
def test_bad_arguments_are_refused(screen: tk.Tk, options: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        TimeField(screen, **options)  # type: ignore[arg-type]


@pytest.mark.parametrize("state", ["disabled", "readonly"])
def test_a_field_that_cannot_be_edited_does_not_react(screen: tk.Tk, state: str) -> None:
    field = make(screen, value=T(9), state=state)
    click(field.button, 4, 4)
    key(field.entry, "Up")
    key(field.entry, "F4")
    assert field.value == T(9) and not field.is_open
    field.set_enabled(True)
    field.configure(state="normal")
    field.open_popup()
    assert field.is_open
    field.set_enabled(False)
    assert not field.is_open


def test_the_theme_may_change_and_the_field_go_while_the_list_is_open(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    field = make(screen, value=T(9))
    field.open_popup()
    screen.update()
    popup = field._popup
    assert popup is not None
    before = str(popup.body.cget("background"))
    attached.set_mode("dark")
    screen.update()
    assert str(popup.body.cget("background")) == field.palette()["surface"] != before
    field.destroy()
    screen.update()
    assert not popup.is_open
