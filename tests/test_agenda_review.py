"""Faults that a review found in the agenda, each with the case that showed it."""

from __future__ import annotations

import datetime
import tkinter as tk
from zoneinfo import ZoneInfo

import pytest

from tkraft.agenda import Agenda, Event

BERLIN = ZoneInfo("Europe/Berlin")


def spring(hour: int, minute: int = 0) -> datetime.datetime:
    """A time on the day on which the clocks in Berlin go from 2:00 to 3:00."""
    return datetime.datetime(2027, 3, 28, hour, minute, tzinfo=BERLIN)


@pytest.fixture
def agenda(tk_root: tk.Tk) -> Agenda:
    tk_root.deiconify()
    made = Agenda(tk_root, tz="Europe/Berlin", date="2027-03-28", view="day")
    made.pack(fill="both", expand=True)
    tk_root.update()
    made.board.focus_force()
    tk_root.update()
    return made


def press(agenda: Agenda, key: str, times: int) -> None:
    for _time in range(times):
        agenda.board.event_generate(key)
        agenda.update()


def test_an_event_moves_up_past_the_hour_that_is_left_out(agenda: Agenda) -> None:
    agenda.add(Event(1, "Early", spring(3, 30), spring(4, 30)))
    agenda.select(1)
    starts = []
    for _time in range(3):
        press(agenda, "<Alt-Up>", 1)
        starts.append(agenda.get(1).start)
    assert starts == [spring(3), spring(1, 30), spring(1)]
    assert agenda.get(1).end == spring(3)  # still an hour of real time
    press(agenda, "<Alt-Down>", 2)
    assert agenda.get(1).start == spring(3)


def test_the_end_moves_up_past_the_hour_that_is_left_out(agenda: Agenda) -> None:
    agenda.add(Event(1, "Early", spring(1), spring(3)))
    agenda.select(1)
    press(agenda, "<Alt-Shift-Up>", 1)
    assert (agenda.get(1).start, agenda.get(1).end) == (spring(1), spring(1, 30))


def test_an_event_keeps_a_length_beside_the_hour_that_is_left_out(agenda: Agenda) -> None:
    agenda.add(Event(1, "Short", spring(1, 30), spring(3)))
    agenda.select(1)
    press(agenda, "<Alt-Shift-Up>", 1)
    assert agenda.get(1).end == spring(3)


def test_a_move_to_another_day_takes_the_hour_after_the_gap(agenda: Agenda) -> None:
    event = Event(1, "Night", spring(2, 30) + datetime.timedelta(days=1), spring(3, 30) + datetime.timedelta(days=1))
    agenda.add(event)
    agenda.date = "2027-03-29"
    agenda.select(1)
    press(agenda, "<Alt-Left>", 1)
    assert agenda.get(1).start == spring(3, 30)
