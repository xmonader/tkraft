"""The dashboard of the examples: known samples through the window, and the real readings of this machine."""

import os
import runpy
import threading
import time
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from driving import button, wait_for

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "monitor.py"


@pytest.fixture
def program() -> dict[str, Any]:
    return runpy.run_path(str(EXAMPLE), run_name="example")


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


class Samples:
    """Stands in for the machine: hands out the given readings in turn, then the last one again and again."""

    def __init__(self, *readings: Any) -> None:
        self.readings = list(readings)
        self.taken = 0

    def __call__(self) -> dict[str, float | None]:
        reading = self.readings[min(self.taken, len(self.readings) - 1)]
        self.taken += 1
        if isinstance(reading, Exception):
            raise reading
        return reading


def in_turn(sample: Callable[[], Any], turns: threading.Semaphore) -> Callable[[], Any]:
    """Each reading waits until ``turns`` is released, so a slow machine cannot take several between two checks."""

    def take() -> Any:
        turns.acquire(timeout=30)
        return sample()

    return take


def watch(root: tk.Tk, program: dict[str, Any], sample: Callable[[], Any], interval: str = "5 s") -> Any:
    program["theme"].attach(root, {"mode": "light"})
    root.geometry("1080x740")
    root.deiconify()
    app = program["Monitor"](root, sample, interval)
    root.update()
    return app


def idle(root: tk.Tk, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        time.sleep(0.005)


def choose_interval(root: tk.Tk, app: Any, text: str) -> None:
    """Click one of the buttons of the interval, which share the width of their group."""
    names = app.pace.items
    x = int(app.pace.winfo_width() * (names.index(text) + 0.5) / len(names))
    for sequence in ("<ButtonPress-1>", "<ButtonRelease-1>"):
        app.pace.event_generate(sequence, x=x, y=app.pace.winfo_height() // 2)
    root.update()


def text(widget: tk.Misc) -> str:
    return str(widget.cget("text"))


def test_monitor_shows_each_sample_in_the_cards_the_rings_and_the_chart(tk_root: tk.Tk, program: dict[str, Any], errors: list[Any]) -> None:
    sample = Samples({"cpu": 25.0, "memory": 40.4, "disk": 80.0, "load": 1.5}, {"cpu": 75.0, "memory": 40.0, "disk": 80.0, "load": 0.25})
    turns = threading.Semaphore(1)
    app = watch(tk_root, program, in_turn(sample, turns), "1 s")
    wait_for(tk_root, lambda: app.samples == 1)
    assert {name: card.value for name, card in app.cards.items()} == {"cpu": "25%", "memory": "40%", "disk": "80%", "load": "1.50"}
    assert {name: ring.value for name, ring in app.rings.items()} == {"cpu": 25.0, "memory": 40.4, "disk": 80.0}
    assert app.cards["cpu"].delta is None and app.chart.series == {"Processor": [25.0], "Memory": [40.4]}
    assert text(app.status).startswith("1 sample, the last one at ") and not app.notice.winfo_ismapped()

    turns.release()
    wait_for(tk_root, lambda: app.samples == 2)  # the timer asks for the next one by itself
    assert app.cards["cpu"].value == "75%" and app.cards["cpu"].delta == "+50 points" and app.cards["cpu"].trend == (25.0, 75.0)
    assert app.cards["load"].value == "0.25" and app.cards["load"].delta == "-1.25" and app.cards["disk"].delta is None
    assert app.rings["cpu"].value == 75.0 and app.load_line.values == (1.5, 0.25) and text(app.load_text) == "0.25 now, 1.50 at most"
    assert app.chart.series == {"Processor": [25.0, 75.0], "Memory": [40.4, 40.0]} and len(app.chart.labels) == 2
    assert errors == []
    turns.release()  # nothing stays waiting when the window closes


def test_monitor_pauses_resumes_and_changes_its_interval(tk_root: tk.Tk, program: dict[str, Any], errors: list[Any]) -> None:
    sample = Samples({"cpu": 10.0, "memory": 20.0, "disk": 30.0, "load": 0.5})
    app = watch(tk_root, program, sample)
    wait_for(tk_root, lambda: app.samples == 1)
    idle(tk_root, 1.3)
    assert app.samples == 1 and app.timer.seconds == 5.0, "five seconds are not over"
    choose_interval(tk_root, app, "1 s")
    assert app.pace.value == "1 s" and app.timer.seconds == 1.0
    wait_for(tk_root, lambda: app.samples >= 2, seconds=2.5)

    button(tk_root, "Pause").invoke()
    seen, taken = app.samples, sample.taken
    assert app.paused and app.pause_button.text == "Resume" and text(app.status) == f"Paused after {seen} samples"
    idle(tk_root, 1.6)
    assert app.samples == seen and sample.taken == taken and len(app.chart.labels) == seen, "a paused monitor takes no samples"
    button(tk_root, "Resume").invoke()
    assert not app.paused and app.pause_button.text == "Pause"
    wait_for(tk_root, lambda: app.samples == seen + 1, seconds=0.8)  # at once, not after another interval
    assert errors == []


def test_monitor_drops_a_sample_that_was_on_its_way_when_pause_was_pressed(tk_root: tk.Tk, program: dict[str, Any], errors: list[Any]) -> None:
    arrive = threading.Event()

    def slow() -> dict[str, float | None]:
        arrive.wait(10)
        return {"cpu": 10.0, "memory": 20.0, "disk": 30.0, "load": 0.5}

    app = watch(tk_root, program, slow)
    idle(tk_root, 0.2)
    assert app.samples == 0 and text(app.status) == "Waiting for the first sample", "the window does not wait for the reading"
    button(tk_root, "Pause").invoke()
    arrive.set()
    idle(tk_root, 0.5)
    assert app.samples == 0 and app.cards["cpu"].value == "" and text(app.status) == "Paused after 0 samples"
    button(tk_root, "Resume").invoke()
    wait_for(tk_root, lambda: app.samples == 1 and app.cards["cpu"].value == "10%", seconds=3)
    assert errors == []


def test_monitor_keeps_the_last_samples_so_that_the_chart_scrolls(tk_root: tk.Tk, program: dict[str, Any], errors: list[Any]) -> None:
    app = watch(tk_root, program, Samples({"cpu": 0.0, "memory": 0.0, "disk": 0.0, "load": 0.0}))
    wait_for(tk_root, lambda: app.samples == 1)
    kept = program["KEPT"]
    for number in range(1, kept + 10):
        app.show({"cpu": float(number), "memory": 50.0, "disk": 60.0, "load": number / 10})
    tk_root.update()
    assert len(app.chart.labels) == kept and app.chart.series["Processor"] == [float(number) for number in range(10, kept + 10)]
    assert app.cards["cpu"].trend == tuple(app.chart.series["Processor"]) and len(app.load_line.values) == kept
    assert errors == []


def test_monitor_says_which_source_is_missing_and_reports_a_failed_sample(tk_root: tk.Tk, program: dict[str, Any], errors: list[Any]) -> None:
    whole = {"cpu": 5.0, "memory": 20.0, "disk": 30.0, "load": 0.5}
    turns = threading.Semaphore(1)
    app = watch(tk_root, program, in_turn(Samples({**whole, "cpu": None, "load": None}, OSError("the disk went away"), whole), turns), "1 s")
    wait_for(tk_root, lambda: app.samples == 1)
    assert app.cards["cpu"].value == "n/a" and app.cards["load"].value == "n/a" and app.cards["memory"].value == "20%"
    assert app.notice.winfo_ismapped() and app.notice.title == "Not available on this system" and app.notice.text == "Processor, Load average"
    assert app.rings["cpu"].state == "disabled" and app.rings["memory"].state == "normal"
    assert text(app.load_text) == "Not available on this system" and app.chart.series == {"Processor": [None], "Memory": [20.0]}

    turns.release()
    wait_for(tk_root, lambda: text(app.status) == "The sample failed: the disk went away")
    assert app.samples == 1
    turns.release()
    wait_for(tk_root, lambda: app.samples == 2)  # the next one is taken all the same
    tk_root.update()
    assert app.cards["cpu"].value == "5%" and app.rings["cpu"].state == "normal" and not app.notice.winfo_ismapped()
    assert errors == []
    turns.release()


def test_the_real_readings_of_this_machine_are_in_range_or_missing(program: dict[str, Any]) -> None:
    machine = program["Machine"]()
    time.sleep(0.3)  # the processor share is measured between two readings
    reading = machine()
    assert set(reading) == set(program["MEASURES"])
    for name in program["SHARES"]:
        assert reading[name] is None or 0 <= reading[name] <= 100, (name, reading[name])
    assert reading["load"] is None or 0 <= reading["load"] < 100_000
    assert reading["disk"] is not None, "every system has a disk to measure"
    assert (reading["load"] is not None) == hasattr(os, "getloadavg")
    if Path("/proc/stat").exists() and Path("/proc/meminfo").exists():
        assert reading["cpu"] is not None and reading["memory"] is not None and reading["memory"] > 0


def test_a_source_that_is_not_there_reads_as_missing(program: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def no_file(path: str, *_how: Any, **_options: Any) -> Any:
        raise FileNotFoundError(path)

    def no_load() -> Any:
        raise OSError("the load average is unobtainable")

    assert program["disk_used"](str(tmp_path / "gone")) is None
    monkeypatch.setitem(program["Machine"].__call__.__globals__, "open", no_file)  # what a system without /proc answers
    monkeypatch.setattr(os, "getloadavg", no_load, raising=False)
    reading = program["Machine"]()()
    assert reading["cpu"] is None and reading["memory"] is None and reading["load"] is None
    assert program["shown"]("cpu", None) == "n/a" and program["shown"]("cpu", 7.6) == "8%" and program["shown"]("load", 0.5) == "0.50"
