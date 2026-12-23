"""A live dashboard of this machine: stat cards, progress rings, a sparkline and a line chart that scrolls, fed off the Tk thread."""

from __future__ import annotations

import os
import shutil
import sys
from collections import deque
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import buttons, cards, chart, feedback, look, press, schedule, tasks, theme

Reading = dict[str, float | None]  # a number for each of MEASURES, None where this system does not offer it
MEASURES = {"cpu": "Processor", "memory": "Memory", "disk": "Disk", "load": "Load average"}
SHARES = ("cpu", "memory", "disk")  # the measures that are a percentage; the load is a number of waiting programs
INTERVALS = {"1 s": 1.0, "2 s": 2.0, "5 s": 5.0}
KEPT = 60  # samples in the chart and the small charts
MISSING = "Not available on this system"
NO_VALUE = "n/a"  # short enough for a stat card; the alert above the cards says it in full


def processor_times() -> tuple[int, int] | None:
    """The time the processors were idle and the time in all, counted since the machine started (Linux)."""
    try:
        with open("/proc/stat", encoding="ascii") as file:
            times = [int(field) for field in file.readline().split()[1:]]
        return times[3] + times[4], sum(times)  # idle and waiting for a disk
    except (OSError, ValueError, IndexError):
        return None


def memory_used() -> float | None:
    """The share of the memory that programs cannot have, in percent (Linux)."""
    try:
        with open("/proc/meminfo", encoding="ascii") as file:
            sizes = {name: int(rest.split()[0]) for name, _, rest in (line.partition(":") for line in file)}
        return 100 * (1 - sizes["MemAvailable"] / sizes["MemTotal"])
    except (OSError, ValueError, IndexError, KeyError, ZeroDivisionError):
        return None


def disk_used(path: str = os.path.abspath(os.sep)) -> float | None:
    try:
        usage = shutil.disk_usage(path)
        return 100 * usage.used / usage.total
    except (OSError, ZeroDivisionError):
        return None


def load_average() -> float | None:
    try:
        return os.getloadavg()[0]  # over the last minute
    except (OSError, AttributeError):  # Windows has no such function
        return None


class Machine:
    """Call it for a reading. The processor share is the busy time since the call before, so it needs two calls."""

    def __init__(self) -> None:
        self.before = processor_times()

    def __call__(self) -> Reading:
        before, now = self.before, processor_times()
        self.before = now
        busy = None
        if before is not None and now is not None and now[1] > before[1]:
            busy = 100 * (1 - (now[0] - before[0]) / (now[1] - before[1]))
        return {"cpu": busy, "memory": memory_used(), "disk": disk_used(), "load": load_average()}


def shown(name: str, value: float | None) -> str:
    if value is None:
        return NO_VALUE
    return f"{value:.0f}%" if name in SHARES else f"{value:.2f}"


def change(name: str, value: float, before: float) -> str | None:
    """The step from the reading before, as a stat card shows it; nothing when the number stood still."""
    step = round(value - before, 0 if name in SHARES else 2)
    if not step:
        return None
    return f"{step:+.0f} points" if name in SHARES else f"{step:+.2f}"


class Monitor:
    def __init__(self, root: tk.Tk, sample: Callable[[], Reading], interval: str = "2 s") -> None:
        self.root, self.sample = root, sample
        self.history: dict[str, deque[float]] = {name: deque(maxlen=KEPT) for name in MEASURES}
        self.samples = 0

        def px(value: int) -> int:  # design pixels as pixels of this screen
            return look.px(root, value)


        bar = ttk.Frame(root)
        bar.pack(fill="x", padx=px(16), pady=(px(16), px(8)))
        self.status = ttk.Label(bar, text="Waiting for the first sample")
        self.status.pack(side="left")
        self.pause_button = press.Button(bar, "Pause", self.toggle_pause, icon="pause")
        self.pause_button.pack(side="right")
        self.pace = buttons.ButtonGroup(bar, items=list(INTERVALS), value=interval)
        self.pace.on_change = self.set_interval
        self.pace.pack(side="right", padx=px(12))
        ttk.Label(bar, text="Sample every").pack(side="right")

        self.notice = feedback.Alert(root, MISSING, kind="warning")  # packed below the bar while a source is missing
        self.bar, self.gap = bar, px(16)
        row = ttk.Frame(root)
        row.pack(fill="x", padx=px(8))
        self.cards: dict[str, cards.StatCard] = {}
        for column, (name, label) in enumerate(MEASURES.items()):
            self.cards[name] = cards.StatCard(row, label, "", lower_is_better=True)
            self.cards[name].grid(row=0, column=column, sticky="nsew", padx=px(8), pady=px(8))
            row.columnconfigure(column, weight=1, uniform="cards")

        side = ttk.Frame(root)
        side.pack(side="left", fill="y", padx=(px(8), 0), pady=(0, px(8)))
        now = cards.Card(side, "Right now", "The share that is in use")
        now.pack(fill="x", padx=px(8), pady=px(8))
        self.rings: dict[str, feedback.ProgressRing] = {}
        for column, name in enumerate(SHARES):
            self.rings[name] = feedback.ProgressRing(now.body, 0, kind="accent", size=72)
            self.rings[name].grid(row=0, column=column, padx=px(10))
            ttk.Label(now.body, text=MEASURES[name], style="Muted.TLabel").grid(row=1, column=column, pady=(px(6), 0))
        load = cards.Card(side, "Load average", "Programs that wait for a processor")
        load.pack(fill="both", expand=True, padx=px(8), pady=px(8))
        self.load_text = ttk.Label(load.body, text="No sample yet", style="Muted.TLabel")
        self.load_text.pack(side="bottom", anchor="w", pady=(px(8), 0))  # packed first, so a short window cuts the chart and not the text
        self.load_line = feedback.Sparkline(load.body, kind="area", height=px(72))
        self.load_line.pack(fill="both", expand=True)

        panel = cards.Card(root, "Processor and memory", f"The last {KEPT} samples, in percent")
        panel.pack(side="left", fill="both", expand=True, padx=px(16), pady=(px(8), px(16)))
        self.chart = chart.Chart(panel.body, kind="line", area=False)
        self.chart.set_axis("y", minimum=0, maximum=100)
        self.chart.pack(fill="both", expand=True)

        # The reading is taken on a worker thread: a disk that does not answer must not freeze the window.
        self.reader = tasks.BackgroundTask(root, name="sampler")
        self.reader.work = lambda _run: self.sample()
        self.reader.done = lambda _run, reading: self.show(reading)
        self.reader.error = lambda _run, error: self.status.configure(text=f"The sample failed: {error}")
        self.timer = schedule.Scheduler(root, mode="every", seconds=INTERVALS[interval])
        self.timer.run = self.reader.start  # a sample that is still being taken is not started twice
        self.reader.start()

    @property
    def paused(self) -> bool:
        return not self.timer.enabled

    def toggle_pause(self) -> None:
        self.timer.enabled = self.paused
        self.pause_button.configure(text="Resume" if self.paused else "Pause", icon="play" if self.paused else "pause")
        if self.paused:
            self.status.configure(text=f"Paused after {self.samples} samples")
        else:
            self.reader.start()

    def set_interval(self, choice: str) -> None:
        self.timer.seconds = INTERVALS[choice]
        if not self.paused:
            self.timer.start()  # count the new interval from now

    def show(self, reading: Reading) -> None:
        """One reading has arrived from the worker thread; this runs on the Tk thread."""
        if self.paused:
            return  # it was on its way when Pause was pressed
        self.samples += 1
        for name, card in self.cards.items():
            value, known = reading.get(name), self.history[name]
            card.value = shown(name, value)
            card.delta = change(name, value, known[-1]) if value is not None and known else None
            if value is not None:
                known.append(value)
            card.trend = tuple(known)
        for name, ring in self.rings.items():
            ring.value = reading.get(name) or 0
            ring.configure(show_text=reading.get(name) is not None, state="disabled" if reading.get(name) is None else "normal")
        missing = [label for name, label in MEASURES.items() if reading.get(name) is None]
        if missing:
            self.notice.configure(text=", ".join(missing))
            self.notice.pack(fill="x", padx=self.gap, pady=(0, self.gap // 2), after=self.bar)
        else:
            self.notice.pack_forget()
        self.load_line.values = tuple(self.history["load"])
        self.load_text.configure(text=MISSING if reading.get("load") is None else f"{reading['load']:.2f} now, {max(self.history['load']):.2f} at most")
        self.chart.append(datetime.now().strftime("%H:%M:%S"), {MEASURES[name]: reading.get(name) for name in ("cpu", "memory")}, keep=KEPT)
        self.status.configure(text=f"{self.samples} sample{'' if self.samples == 1 else 's'}, the last one at {datetime.now():%H:%M:%S}")


def main() -> None:
    root = tk.Tk()
    root.title("TKraft monitor")
    kit = theme.attach(root, {"mode": "system"})
    root.geometry(kit.size(1080, 740))
    root.minsize(kit.px(860), kit.px(620))
    root.monitor = Monitor(root, Machine())  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
