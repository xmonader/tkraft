"""DurationField: reading, stepping, limits, and binding to a record."""

from __future__ import annotations

import datetime
import sqlite3
import tkinter as tk
from collections.abc import Iterator
from pathlib import Path

import pytest

from tkraft import bind, records, runtime, table, theme
from tkraft.duration import DurationField, format_duration, parse_duration

D = datetime.timedelta


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("500x300+0+0")
    tk_root.update()
    yield tk_root
    assert errors == []


def key(widget: tk.Misc, keysym: str) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym)
    widget.update()


def make(screen: tk.Tk, **options: object) -> DurationField:
    field = DurationField(screen, **options)  # type: ignore[arg-type]
    field.pack(pady=10)
    screen.update()
    return field


def type_in(field: DurationField, text: str) -> None:
    field.entry.delete(0, "end")
    field.entry.insert(0, text)
    key(field.entry, "Return")


@pytest.mark.parametrize(("text", "value"), [
    ("1:30", D(hours=1, minutes=30)), ("1:30:15", D(hours=1, minutes=30, seconds=15)), ("90m", D(minutes=90)), ("1h 30m", D(minutes=90)),
    ("1h30", D(minutes=90)), ("2d 3h", D(days=2, hours=3)), ("2d 04:30", D(days=2, hours=4, minutes=30)), ("45s", D(seconds=45)),
    ("1.5h", D(minutes=90)), ("1,5 hours", D(minutes=90)), ("90", D(minutes=90)), ("100:00", D(hours=100)), ("-1:30", -D(minutes=90)),
    ("2 days, 3:00:00", D(days=2, hours=3)), (str(-D(hours=1)), -D(hours=1)), ("5 min 10 sec", D(minutes=5, seconds=10)),
])
def test_the_ways_to_write_a_duration(text: str, value: datetime.timedelta) -> None:
    assert parse_duration(text) == value


@pytest.mark.parametrize("text", ["", "-", "soon", "1:60", "1:30:60", "30m 1h", "1h 2h", "1:2:3:4", "1.5:00", "10s 5", "9" * 60,
                                  "999999999999h", "1h:30", "--1h"])
def test_what_is_no_duration(text: str) -> None:
    with pytest.raises(ValueError, match="is not a duration"):
        parse_duration(text)


def test_how_a_duration_is_written() -> None:
    assert format_duration(D(hours=30, minutes=5, seconds=9)) == "30:05:09"
    assert format_duration(D(hours=30, minutes=5), seconds=False) == "30:05"
    assert format_duration(D(hours=30, minutes=5), days=True) == "1d 06:05:00"
    assert format_duration(-D(seconds=30)) == "-0:00:30"


def test_value_text_and_typing(screen: tk.Tk) -> None:
    field = make(screen)
    seen: list[object] = []
    field.on_change = seen.append
    assert field.value is None and field.text == ""
    type_in(field, "1h 30m")
    assert field.value == D(minutes=90) and field.text == "1:30:00" and seen[-1] == D(minutes=90)
    type_in(field, "soon")
    assert field.value == D(minutes=90) and "like" in field.error and field.tkrad_problem()
    assert field.backing._look[1] == field.palette()["danger"]
    key(field.entry, "Escape")
    assert field.error == "" and field.text == "1:30:00"
    type_in(field, "")
    assert field.value is None and field.tkrad_problem() == ""


def test_without_seconds_they_are_dropped(screen: tk.Tk) -> None:
    field = make(screen, seconds=False, value=D(minutes=2, seconds=59))
    assert field.value == D(minutes=2) and field.text == "0:02"
    field.value = "1:05"
    assert field.value == D(hours=1, minutes=5)


def test_arrows_step_the_part_under_the_caret_and_carry(screen: tk.Tk) -> None:
    field = make(screen, value=D(hours=1, minutes=59, seconds=59))
    field.entry.icursor("end")
    key(field.entry, "Up")
    assert field.value == D(hours=2) and field.entry.selection_get() == "00"
    field.entry.icursor(0)
    key(field.entry, "Up")
    assert field.value == D(hours=3) and field.entry.selection_get() == "3"
    field.entry.icursor(3)
    key(field.entry, "Down")
    assert field.value == D(hours=2, minutes=59)
    field.entry.icursor(1)
    key(field.entry, "Prior")
    assert field.value == D(hours=12, minutes=59) and field.text == "12:59:00"


def test_step_is_in_minutes_and_days_have_their_own_part(screen: tk.Tk) -> None:
    field = make(screen, days=True, seconds=False, step=15, value=D(hours=23, minutes=50))
    field.entry.icursor("end")
    key(field.entry, "Up")
    assert field.value == D(days=1, minutes=5) and field.text == "1d 00:05"
    field.entry.icursor(0)
    key(field.entry, "Up")
    assert field.value == D(days=2, minutes=5)


def test_stepping_stops_at_the_limits_and_negative_is_refused_unless_allowed(screen: tk.Tk) -> None:
    field = make(screen, value=D(0))
    field.entry.icursor("end")
    key(field.entry, "Down")
    assert field.value == D(0)
    type_in(field, "-1h")
    assert field.value == D(0) and "negative" in field.error
    with pytest.raises(ValueError, match="negative"):
        field.value = -D(hours=1)
    signed = make(screen, value=D(0), negative=True)
    signed.entry.icursor("end")
    key(signed.entry, "Down")
    assert signed.value == -D(seconds=1) and signed.text == "-0:00:01"
    limited = make(screen, value=D(hours=2), minimum=D(hours=1), maximum="3h")
    limited.entry.icursor(0)
    for _ in range(3):
        key(limited.entry, "Up")
    assert limited.value == D(hours=3)
    type_in(limited, "10m")
    assert limited.value == D(hours=3) and "at least 1:00:00" in limited.error


def test_the_first_step_of_an_empty_field_starts_at_the_smallest_allowed(screen: tk.Tk) -> None:
    field = make(screen)
    key(field.entry, "Up")
    assert field.value == D(0)
    limited = make(screen, minimum=D(minutes=30))
    key(limited.entry, "Up")
    assert limited.value == D(minutes=30)


def test_the_wheel_steps_only_the_focused_field(screen: tk.Tk) -> None:
    field, other = make(screen, value=D(hours=1)), make(screen, value=D(hours=1))
    field.focus_force()
    screen.update()
    field.entry.icursor("end")
    wheel = {"delta": 120} if screen.tk.call("tk", "windowingsystem") != "x11" else {}
    field.entry.event_generate("<MouseWheel>" if wheel else "<Button-4>", **wheel)
    other.entry.event_generate("<MouseWheel>" if wheel else "<Button-4>", **wheel)
    screen.update()
    assert field.value == D(hours=1, seconds=1) and other.value == D(hours=1)


def test_read_only_and_disabled_do_not_step(screen: tk.Tk) -> None:
    for state in ("readonly", "disabled"):
        field = make(screen, value=D(hours=1), state=state)
        key(field.entry, "Up")
        assert field.value == D(hours=1)


@pytest.mark.parametrize(("options", "message"), [
    ({"step": 0}, "step"), ({"minimum": "2h", "maximum": "1h"}, "minimum"), ({"minimum": "-1h"}, "negative"),
    ({"value": 5}, "5"), ({"value": "soon"}, "soon"), ({"value": D(days=10**6)}, "longer"),
])
def test_bad_arguments(screen: tk.Tk, options: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        make(screen, **options)


def test_every_style_and_a_change_while_shown(screen: tk.Tk) -> None:
    kit = theme.attach(screen)
    field = make(screen, value="1:00")
    for style in theme.STYLES:
        kit.set_style(style)
        screen.update()
        assert field.entry.cget("background") == field.palette()["surface"]


class Task:
    def __init__(self, spent: object) -> None:
        self.spent = spent


@pytest.mark.parametrize("start", [D(hours=1), None])
def test_it_binds_to_an_object_as_a_timedelta(screen: tk.Tk, start: datetime.timedelta | None) -> None:
    form = tk.Frame(screen)
    form.pack()
    field = DurationField(form)
    field.pack()
    task = Task(start)
    binder = bind.attach(form)
    binder.add(field, "spent")
    binder.bind(task)
    screen.update()
    assert field.value == start
    type_in(field, "2h")
    assert task.spent == D(hours=2)
    task.spent = D(minutes=5)
    binder.sync()
    assert field.value == D(minutes=5)


def test_a_record_of_text_keeps_a_duration(screen: tk.Tk, tmp_path: Path) -> None:
    path = tmp_path / "work.db"
    connection = sqlite3.connect(path)
    connection.executescript("CREATE TABLE work(id INTEGER PRIMARY KEY, spent TEXT)")
    connection.executemany("INSERT INTO work(spent) VALUES (?)", [("1:30:00",), (str(-D(hours=1)),)])
    connection.commit()
    connection.close()
    source = runtime.DataSource(screen, database=path.name, base_dir=str(tmp_path), table="work", active=True)
    field = make(screen, negative=True)
    runtime.bind_field(field, source, "spent")
    assert field.value == D(minutes=90)
    type_in(field, "26h")
    source.next()  # moving to another record posts the edit
    connection = sqlite3.connect(path)
    assert connection.execute("SELECT spent FROM work WHERE id=1").fetchone() == ("26:00:00",)
    connection.close()
    assert field.value == -D(hours=1)


def test_a_table_in_memory_keeps_a_duration(screen: tk.Tk) -> None:
    source = table.MemoryTable(screen, "work", columns=[{"key": "spent"}], rows=[{"spent": "1:30:00"}])
    field = make(screen)
    records.bind_field(field, source, "spent")
    assert field.value == D(minutes=90)
    type_in(field, "26h")
    assert source.post() and source.field("spent") == "26:00:00"


@pytest.mark.parametrize(("options", "typed", "caret", "text"), [
    ({"days": True}, "5:30", "end", "0d 05:31:00"),
    ({}, "45s", "end", "0:00:46"),
    ({}, "90m", "end", "1:31:00"),
    ({}, "90", "end", "1:31:00"),
    ({}, "2h", "end", "3:00:00"),
    ({"days": True}, "2h 5s", 1, "0d 03:00:05"),
    ({"days": True}, "1d 4:30", 2, "2d 04:30:00"),
    ({}, "2d", "end", "49:00:00"),
    ({"seconds": False}, "45s", "end", "0:01"),
    ({}, "1h30", "end", "1:31:00"),
])
def test_the_unit_under_the_caret_steps_in_text_as_it_was_typed(screen: tk.Tk, options: dict[str, object], typed: str,
                                                              caret: int | str, text: str) -> None:
    field = make(screen, **options)
    field.entry.insert(0, typed)
    field.entry.icursor(caret)
    key(field.entry, "Up")
    assert field.text == text


def test_on_change_may_destroy_the_field_while_it_steps(screen: tk.Tk) -> None:
    for typed in ("", "2h"):  # the step reports the change, or reading the typed text does
        field = make(screen, value=D(hours=1))
        told: list[object] = []
        field.on_change = lambda value, field=field, told=told: (told.append(value), field.destroy())
        if typed:
            field.entry.delete(0, "end")
            field.entry.insert(0, typed)
        entry = field.entry
        entry.focus_force()
        entry.update()
        entry.event_generate("<KeyPress>", keysym="Up")
        screen.update()
        assert not field.winfo_exists() and len(told) == 1
