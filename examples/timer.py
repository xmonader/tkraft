"""A focus timer: work and break periods on a ring that counts down, with schedule, feedback.ProgressRing, slider.NumberStepper, buttons.Switch and toast."""

from __future__ import annotations

import math
import sys
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import buttons, cards, feedback, look, press, schedule, slider, theme, toast

TICK = 0.25  # seconds between two looks at the clock while a period runs
NAMES = {"work": "Work", "break": "Break"}
KINDS = {"work": "accent", "break": "success"}  # the colour of the ring


class Timer:
    """The window. A running period is its end as a time of ``clock``; what is left is worked out from the clock at every
    look, so a window that was busy or a computer that slept shows the right time as soon as it looks again."""

    def __init__(self, root: tk.Tk, clock: Callable[[], float] = time.time) -> None:
        self.root, self.clock = root, clock
        self.mode = "work"
        self.finished = 0  # work periods that ran to their end
        self.ends: float | None = None  # when the running period ends; None while the timer stands still
        self.fresh = True  # the period has not been started yet, so a new length still applies to it
        self.toast = toast.Toast(root, position="top_right")
        root.title("TKraft focus timer")
        gap = look.px(root, 8)

        card = cards.Card(root, title="Focus timer", subtitle="Work, take a break, and again")
        card.pack(fill="both", expand=True, padx=gap, pady=gap)
        self.name = ttk.Label(card.body, style="Title.TLabel", font=look.font(root, factor=1.3, weight="bold"))
        self.name.pack(pady=(gap, 0))
        self.ring = feedback.ProgressRing(card.body, 100, show_text=False, size=220, thickness=12)
        self.ring.pack(pady=2 * gap)
        self.time = ttk.Label(card.body, style="Surface.TLabel", font=look.font(root, factor=3.0, weight="bold"))
        self.time.place(in_=self.ring, relx=0.5, rely=0.5, anchor="center")  # the ring writes a percentage only

        row = ttk.Frame(card.body, style="Surface.TFrame")
        row.pack()
        self.start_button = press.Button(row, "Start", self.start, kind="accent", icon="play")
        self.pause_button = press.Button(row, "Pause", self.pause, icon="pause")
        self.reset_button = press.Button(row, "Reset", self.reset, icon="refresh")
        for button in (self.start_button, self.pause_button, self.reset_button):
            button.pack(side="left", padx=gap // 2)
        self.count = ttk.Label(card.body, style="Muted.TLabel")
        self.count.pack(pady=(2 * gap, gap))

        lengths = ttk.Frame(card.body, style="Surface.TFrame")
        lengths.pack(pady=gap)
        self.minutes: dict[str, slider.NumberStepper] = {}
        for column, (mode, most, usual) in enumerate((("work", 120, 25), ("break", 60, 5))):
            ttk.Label(lengths, text=f"{NAMES[mode]} minutes", style="Muted.TLabel").grid(row=0, column=column, padx=2 * gap, pady=(0, gap // 2))
            stepper = self.minutes[mode] = slider.NumberStepper(lengths, 1, most, usual)
            stepper.grid(row=1, column=column, padx=2 * gap)
            stepper.on_change = lambda _minutes, mode=mode: self.length_changed(mode)
        self.auto = buttons.Switch(card.body, checked=True, text="Start the next period by itself")
        self.auto.pack(pady=gap)
        ttk.Label(card.body, text="A new length counts from the next period on.", style="Muted.TLabel").pack()

        self.total = self.left = self.length("work")  # seconds of the whole period, and of what is left while it stands still
        self.scheduler = schedule.Scheduler(root, mode="every", seconds=TICK, enabled=False)
        self.scheduler.run = self.tick
        self.show()

    def length(self, mode: str) -> float:
        return 60.0 * self.minutes[mode].value

    @property
    def running(self) -> bool:
        return self.ends is not None

    def remaining(self) -> float:
        """Seconds left in the period. A clock that was set back cannot make the period longer than it is."""
        left = self.ends - self.clock() if self.ends is not None else self.left
        return max(0.0, min(self.total, left))

    def show(self) -> None:
        seconds = math.ceil(self.remaining())
        self.time.configure(text=f"{seconds // 60:02d}:{seconds % 60:02d}")
        self.ring.kind = KINDS[self.mode]
        self.ring.value = 100 * self.remaining() / self.total
        self.name.configure(text=NAMES[self.mode] if self.running or not self.fresh else f"{NAMES[self.mode]}, ready to start")
        self.count.configure(text=f"Finished work periods: {self.finished}")
        self.start_button.configure(state="disabled" if self.running else "normal")
        self.pause_button.configure(state="normal" if self.running else "disabled")
        self.reset_button.configure(state="disabled" if self.fresh and self.mode == "work" else "normal")

    # -- the buttons --------------------------------------------------------------------------

    def start(self) -> None:
        if not self.running:
            self.ends, self.fresh = self.clock() + self.left, False
            self.scheduler.start()
            self.show()

    def pause(self) -> None:
        if self.running:
            self.left, self.ends = self.remaining(), None
            self.scheduler.stop()
            self.show()

    def reset(self) -> None:
        """Back to a whole work period that waits for Start. The count of finished periods stays."""
        self.scheduler.stop()
        self.prepare("work")
        self.show()

    def prepare(self, mode: str) -> None:
        self.mode, self.ends, self.fresh = mode, None, True
        self.total = self.left = self.length(mode)

    def length_changed(self, mode: str) -> None:
        if mode == self.mode and self.fresh:
            self.total = self.left = self.length(mode)
            self.show()

    # -- the clock ------------------------------------------------------------------------------

    def tick(self) -> None:
        """The scheduler calls this a few times a second while a period runs."""
        if self.running and self.ends - self.clock() > self.total:
            self.ends = self.clock() + self.total  # the clock was set back: go on from there, or the period would last that much longer
        if self.running and self.remaining() <= 0:
            self.finish()
        self.show()

    def finish(self) -> None:
        if self.mode == "work":
            self.finished += 1
            self.toast.success("Work period finished. Time for a break.")
        else:
            self.toast.info("The break is over. Back to work.")
        # The next period starts now, also when the end was noticed late: time the computer slept is not a break taken.
        self.prepare("break" if self.mode == "work" else "work")
        if self.auto.value:
            self.start()
        else:
            self.scheduler.stop()


def main() -> None:
    root = tk.Tk()
    kit = theme.attach(root, {"mode": "system"})
    root.geometry(kit.size(440, 660))
    root.timer = Timer(root, time.time)  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
