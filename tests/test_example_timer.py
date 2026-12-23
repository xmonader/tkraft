"""The focus timer example: the time left comes from the clock, so the test moves the clock and looks."""

import runpy
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from driving import wait_for

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "timer.py"


class Clock:
    """A clock that only moves when the test says so."""

    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def timer(tk_root: tk.Tk, clock: Clock) -> Any:
    made = runpy.run_path(str(EXAMPLE), run_name="example")["Timer"](tk_root, clock)
    tk_root.geometry("440x660+0+0")
    tk_root.deiconify()
    tk_root.update()
    return made


def later(timer: Any, clock: Clock, seconds: float) -> None:
    """The clock moves on and the scheduler looks at it once, as it does a few times a second."""
    clock.now += seconds
    timer.scheduler.run_now()
    timer.root.update()


def shown(timer: Any) -> tuple[str, str]:
    return str(timer.name.cget("text")), str(timer.time.cget("text"))


def click(stepper: Any, part: str) -> None:
    x = 5 if part == "minus" else stepper.winfo_width() - 5
    stepper.event_generate("<ButtonPress-1>", x=x, y=stepper.winfo_height() // 2)
    stepper.event_generate("<ButtonRelease-1>", x=x, y=stepper.winfo_height() // 2)
    stepper.update()


def enabled(*controls: Any) -> list[bool]:
    return [str(control.cget("state")) == "normal" for control in controls]


def test_the_time_left_follows_the_clock_also_after_a_long_gap(timer: Any, clock: Clock, errors: list[Any]) -> None:
    assert shown(timer) == ("Work, ready to start", "25:00") and timer.ring.value == 100
    assert enabled(timer.start_button, timer.pause_button, timer.reset_button) == [True, False, False]
    timer.start_button.invoke()
    assert timer.scheduler.enabled and enabled(timer.start_button, timer.pause_button, timer.reset_button) == [False, True, True]
    later(timer, clock, 1)
    assert shown(timer) == ("Work", "24:59")
    later(timer, clock, 14 * 60 + 59)  # no look at the clock in a quarter of an hour: a busy window, a lid that was closed
    assert shown(timer) == ("Work", "10:00") and timer.ring.value == pytest.approx(40)
    later(timer, clock, -3600)  # the clock of the computer was set back
    assert shown(timer) == ("Work", "25:00"), "a period never shows more than its length"
    later(timer, clock, 25 * 60)
    assert timer.finished == 1, "and it does not last longer either"
    assert errors == []


def test_pause_keeps_the_time_and_reset_brings_back_a_whole_work_period(timer: Any, clock: Clock, errors: list[Any]) -> None:
    timer.start_button.invoke()
    later(timer, clock, 300)
    timer.pause_button.invoke()
    assert not timer.scheduler.enabled and enabled(timer.start_button, timer.pause_button, timer.reset_button) == [True, False, True]
    later(timer, clock, 900)
    assert shown(timer) == ("Work", "20:00"), "the clock goes on, the paused period does not"
    timer.start_button.invoke()
    later(timer, clock, 60)
    assert shown(timer) == ("Work", "19:00")
    timer.reset_button.invoke()
    later(timer, clock, 60)
    assert shown(timer) == ("Work, ready to start", "25:00") and not timer.scheduler.enabled and timer.finished == 0
    assert errors == []


def test_the_end_of_a_period_is_counted_announced_and_followed_by_the_other_one(timer: Any, clock: Clock, errors: list[Any]) -> None:
    timer.start_button.invoke()
    later(timer, clock, 25 * 60 - 1)
    assert timer.finished == 0 and shown(timer) == ("Work", "00:01")
    later(timer, clock, 1)
    assert timer.finished == 1 and shown(timer) == ("Break", "05:00") and timer.ring.kind == "success"
    assert str(timer.count.cget("text")) == "Finished work periods: 1"
    assert timer.toast.history[-1][1:] == ("success", "Work period finished. Time for a break.")
    later(timer, clock, 8 * 3600)  # the computer slept through the break and much more
    assert timer.finished == 1 and shown(timer) == ("Work", "25:00"), "one period ends, and the next one starts when it is noticed"
    assert timer.toast.history[-1][1:] == ("info", "The break is over. Back to work.") and len(timer.toast.history) == 2
    later(timer, clock, 25 * 60)
    assert timer.finished == 2 and shown(timer) == ("Break", "05:00")
    assert errors == []


def test_with_the_switch_off_the_next_period_waits_for_start(timer: Any, clock: Clock, errors: list[Any]) -> None:
    timer.auto.toggle()
    timer.start_button.invoke()
    later(timer, clock, 25 * 60)
    assert shown(timer) == ("Break, ready to start", "05:00") and not timer.scheduler.enabled
    assert enabled(timer.start_button, timer.pause_button, timer.reset_button) == [True, False, True]
    later(timer, clock, 600)
    assert shown(timer) == ("Break, ready to start", "05:00") and timer.finished == 1
    timer.start_button.invoke()
    later(timer, clock, 60)
    assert shown(timer) == ("Break", "04:00")
    assert errors == []


def test_a_new_length_counts_for_a_period_that_has_not_begun(timer: Any, clock: Clock, errors: list[Any]) -> None:
    click(timer.minutes["work"], "plus")
    click(timer.minutes["work"], "plus")
    click(timer.minutes["break"], "minus")
    assert shown(timer) == ("Work, ready to start", "27:00") and timer.minutes["break"].value == 4
    timer.start_button.invoke()
    later(timer, clock, 60)
    click(timer.minutes["work"], "minus")
    assert shown(timer) == ("Work", "26:00"), "the period that runs keeps its length"
    timer.pause_button.invoke()
    click(timer.minutes["work"], "minus")
    assert shown(timer) == ("Work", "26:00") and timer.minutes["work"].value == 25, "and so does one that was begun and stands still"
    timer.start_button.invoke()
    later(timer, clock, 26 * 60)
    assert shown(timer) == ("Break", "04:00")
    later(timer, clock, 4 * 60)
    assert shown(timer) == ("Work", "25:00") and timer.ring.value == 100
    assert errors == []


def test_the_scheduler_itself_notices_the_end(timer: Any, clock: Clock, errors: list[Any]) -> None:
    timer.start_button.invoke()
    clock.now += 25 * 60
    wait_for(timer.root, lambda: timer.finished == 1)
    assert shown(timer) == ("Break", "05:00")
    timer.pause_button.invoke()
    clock.now += 5 * 60
    wait_for(timer.root, lambda: False if timer.scheduler.enabled else True)
    for _look in range(60):  # longer than two ticks of the scheduler
        timer.root.update()
        timer.root.after(10)
    assert shown(timer) == ("Break", "05:00") and len(timer.toast.history) == 1, "a paused timer does not look at the clock"
    assert errors == []
