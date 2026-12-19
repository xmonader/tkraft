"""Debounce and throttle wrappers, driven by a fake clock and a fake scheduler (no sleeping)."""

import tkinter as tk
from types import SimpleNamespace

import pytest

from tkraft.events import debounce, throttle


class FakeWidget:
    """A widget that only knows ``after``, ``after_cancel`` and ``bind``, on a clock the test moves."""

    def __init__(self) -> None:
        self.now = 0.0
        self.jobs: dict[str, tuple[float, object]] = {}
        self.counter = 0
        self.destroy_callbacks: list = []

    def clock(self) -> float:
        return self.now

    def after(self, milliseconds: int, callback) -> str:
        self.counter += 1
        name = f"job{self.counter}"
        self.jobs[name] = (self.now + milliseconds / 1000, callback)
        return name

    def after_cancel(self, name: str) -> None:
        self.jobs.pop(name, None)

    def bind(self, sequence: str, callback, add=None) -> None:
        assert sequence == "<Destroy>"
        self.destroy_callbacks.append(callback)

    def advance(self, seconds: float) -> None:
        """Move the clock, running every job that falls due on the way, in time order."""
        target = self.now + seconds
        while True:
            due = sorted((when, name) for name, (when, _) in self.jobs.items() if when <= target)
            if not due:
                break
            when, name = due[0]
            _, callback = self.jobs.pop(name)
            self.now = when
            callback()
        self.now = target

    def destroy(self) -> None:
        for callback in self.destroy_callbacks:
            callback(SimpleNamespace(widget=self))


def make(kind, milliseconds: int):
    widget = FakeWidget()
    calls: list[tuple] = []
    wrapper = kind(widget, milliseconds, lambda *args: calls.append(args), **({"clock": widget.clock} if kind is throttle else {}))
    return widget, wrapper, calls


def test_debounce_runs_once_after_the_quiet_period_with_the_latest_event() -> None:
    widget, wrapper, calls = make(debounce, 300)
    for number in range(5):
        wrapper(f"event{number}")
        widget.advance(0.1)
    assert calls == []
    widget.advance(0.3)
    assert calls == [("event4",)]
    widget.advance(5)
    assert calls == [("event4",)]


def test_debounce_waits_the_full_period_again_after_each_event() -> None:
    widget, wrapper, calls = make(debounce, 300)
    wrapper("a")
    widget.advance(0.29)
    wrapper("b")
    widget.advance(0.29)
    assert calls == []
    widget.advance(0.02)
    assert calls == [("b",)]


def test_a_destroyed_widget_runs_nothing_that_was_waiting() -> None:
    widget, wrapper, calls = make(debounce, 300)
    wrapper("a")
    widget.destroy()
    widget.advance(1)
    assert calls == []
    assert widget.jobs == {}
    wrapper("late")  # a stray event after destruction is ignored
    assert widget.jobs == {} and calls == []


def test_throttle_runs_the_first_event_at_once_and_the_latest_at_the_end_of_the_window() -> None:
    widget, wrapper, calls = make(throttle, 100)
    wrapper("a")
    assert calls == [("a",)]
    widget.advance(0.02)
    wrapper("b")
    widget.advance(0.02)
    wrapper("c")
    assert calls == [("a",)]
    widget.advance(0.07)
    assert calls == [("a",), ("c",)]
    widget.advance(1)
    assert calls == [("a",), ("c",)]


def test_throttle_allows_an_event_after_a_quiet_window_at_once() -> None:
    widget, wrapper, calls = make(throttle, 100)
    wrapper("a")
    widget.advance(0.5)
    wrapper("b")
    assert calls == [("a",), ("b",)]
    assert widget.jobs == {}


def test_throttle_spaces_a_steady_stream_by_at_least_the_interval() -> None:
    widget, wrapper, calls = make(throttle, 100)
    stamps: list[float] = []
    wrapper_inner = throttle(widget, 100, lambda n: stamps.append(widget.now), clock=widget.clock)
    for step in range(100):
        wrapper_inner(step)
        widget.advance(0.01)
    widget.advance(1)
    gaps = [round(b - a, 3) for a, b in zip(stamps, stamps[1:])]
    assert gaps and min(gaps) >= 0.1 - 1e-9
    assert len(stamps) <= 11


def test_a_destroyed_widget_stops_a_pending_throttled_run() -> None:
    widget, wrapper, calls = make(throttle, 100)
    wrapper("a")
    wrapper("b")
    widget.destroy()
    widget.advance(1)
    assert calls == [("a",)]


def test_invalid_intervals_are_refused() -> None:
    widget = FakeWidget()
    for kind in (debounce, throttle):
        with pytest.raises(ValueError, match="milliseconds"):
            kind(widget, 0, lambda: None)


def test_real_tk_debounce_collapses_a_burst_and_keeps_the_last_event(tk_root: tk.Tk) -> None:
    import time

    entry = tk.Entry(tk_root)
    entry.pack()
    seen: list[str] = []
    entry.bind("<KeyRelease>", debounce(entry, 30, lambda event: seen.append(event.keysym)))
    tk_root.deiconify()
    tk_root.update()
    entry.focus_force()
    tk_root.update()
    for key in ("a", "b", "c"):
        entry.event_generate("<KeyPress>", keysym=key)
        entry.event_generate("<KeyRelease>", keysym=key)
    end = time.monotonic() + 5
    while not seen and time.monotonic() < end:
        tk_root.update()
        time.sleep(0.005)
    for _ in range(10):
        tk_root.update()
        time.sleep(0.005)
    assert seen == ["c"]
