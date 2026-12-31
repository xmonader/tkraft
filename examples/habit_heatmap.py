"""A habit tracker as a year heatmap: choose a habit, change the year, mark days and see your streaks.

    python examples/habit_heatmap.py
"""

from __future__ import annotations

import datetime
import random
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import buttons, cards, look, press, theme, window, yearheatmap

HABITS = ("Read", "Walk", "Meditate")
LEVELS = 3  # sessions in a day are 1, 2 or 3


def sample_sessions(habit: str, year: int, today: datetime.date | None = None) -> dict[datetime.date, float]:
    """The days of ``year`` that the sample habit was done, with how many sessions; the same every time.

    With ``today`` no day after it has a value, so the current year is not filled into the future.
    """
    rng = random.Random(f"tkraft-habit:{habit}:{year}")
    found: dict[datetime.date, float] = {}
    day, end = datetime.date(year, 1, 1), datetime.date(year, 12, 31)
    while day <= end:
        if rng.random() < 0.72:
            found[day] = float(rng.choice((1, 1, 2, 3)))
        day += datetime.timedelta(days=1)
    if today is not None:
        found = {day: value for day, value in found.items() if day <= today}
    return found


def longest_streak(days: set[datetime.date]) -> int:
    """The most days in a row."""
    best = run = 0
    previous: datetime.date | None = None
    for day in sorted(days):
        run = run + 1 if previous is not None and (day - previous).days == 1 else 1
        best = max(best, run)
        previous = day
    return best


def streak_ending(days: set[datetime.date], last: datetime.date) -> int:
    """How many days in a row end on ``last``."""
    count, day = 0, last
    while day in days:
        count += 1
        day -= datetime.timedelta(days=1)
    return count


def describe(day: datetime.date, value: float | None) -> str:
    """The selected day in words."""
    when = f"{day.strftime('%A')} {day.day} {day.strftime('%B %Y')}"
    if value is None:
        return f"{when}: not done"
    sessions = int(value)
    return f"{when}: {sessions} session{'s' if sessions != 1 else ''}"


class HabitHeatmap:
    """The window: the habits, the year, the heatmap, the selected day and the figures for the habit."""

    def __init__(self, root: tk.Tk, today: datetime.date | None = None, year: int | None = None) -> None:
        self.root = root
        self.today = today or datetime.date.today()
        self.year = self.today.year if year is None else int(year)
        self.habit = HABITS[0]
        self.sessions: dict[tuple[str, int], dict[datetime.date, float]] = {}
        px = theme.attach(root, {"mode": "system"}).px
        self.app = window.AppWindow(root, "Habit heatmap", size=(1080, 620), min_size=(760, 480))
        pad = px(16)
        body = ttk.Frame(self.app.body, padding=(pad, pad, pad, pad))
        body.pack(fill="both", expand=True)

        head = ttk.Frame(body)
        head.pack(fill="x", pady=(0, pad))
        self.habit_group = buttons.ButtonGroup(head, items=HABITS, mode="single", value=self.habit)
        self.habit_group.pack(side="left")
        self.habit_group.on_change = lambda value: self.choose_habit(str(value))
        self.next_button = press.IconButton(head, "chevron_right", lambda: self.show_year(self.year + 1), tooltip="Next year")
        self.next_button.pack(side="right")
        self.year_label = ttk.Label(head, text=str(self.year), font=look.font(root, factor=1.3, weight="bold"))
        self.year_label.pack(side="right", padx=px(10))
        self.previous_button = press.IconButton(head, "chevron_left", lambda: self.show_year(self.year - 1), tooltip="Previous year")
        self.previous_button.pack(side="right")

        self.heat = yearheatmap.YearHeatmap(body, data=self.current_data(), year=self.year, colour="success", levels=LEVELS, legend=True)
        self.heat.on_activate = self.toggle
        self.heat.on_change = lambda day: self.show_detail(day)
        self.heat.pack(fill="x", pady=(0, pad))

        self.detail = ttk.Label(body, text="Choose a day to see it; double-click it or press Enter to mark it done or not done.", style="Muted.TLabel")
        self.detail.pack(fill="x", pady=(0, pad))

        figures = ttk.Frame(body)
        figures.pack(fill="x")
        self.cards = {
            "days": cards.StatCard(figures, label="Days done", value="0", icon="check"),
            "current": cards.StatCard(figures, label="Current streak", value="0 days", icon="bolt"),
            "longest": cards.StatCard(figures, label="Longest streak", value="0 days", icon="star"),
            "sessions": cards.StatCard(figures, label="Sessions", value="0", icon="refresh"),
        }
        for column, card in enumerate(self.cards.values()):
            card.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else pad // 2, 0))
            figures.columnconfigure(column, weight=1, uniform="figures")
        self.update_figures()

    # -- data ---------------------------------------------------------------------------------------

    def current_data(self) -> dict[datetime.date, float]:
        """The values of the chosen habit and year, made the first time they are asked for."""
        key = (self.habit, self.year)
        if key not in self.sessions:
            self.sessions[key] = sample_sessions(self.habit, self.year, self.today)
        return self.sessions[key]

    def choose_habit(self, name: str) -> None:
        """Show another habit's year."""
        if name not in HABITS or name == self.habit:
            return
        self.habit = name
        self.refresh()
        self.heat.value = None
        self.show_detail(None)

    def show_year(self, year: int) -> None:
        """Show another year of the chosen habit."""
        if year < datetime.MINYEAR or year > datetime.MAXYEAR or year == self.year:
            return
        self.year = year
        self.year_label.configure(text=str(year))
        self.refresh()
        self.heat.set_year(year)
        self.heat.value = None
        self.show_detail(None)

    def refresh(self) -> None:
        """Fill the heatmap and the figures from the chosen habit and year."""
        self.heat.data = dict(self.current_data())
        self.update_figures()

    def toggle(self, day: datetime.date) -> bool:
        """Mark a day done with one session, or take that mark away. Returns whether it is done now."""
        data = self.current_data()
        if day in data:
            del data[day]
            done = False
        else:
            data[day] = 1.0
            done = True
        self.heat.set_day(day, data.get(day))
        self.heat.value = day
        self.show_detail(day)
        self.update_figures()
        return done

    def show_detail(self, day: datetime.date | None) -> None:
        if day is None:
            self.detail.configure(text="Choose a day to see it; double-click it or press Enter to mark it done or not done.")
        else:
            self.detail.configure(text=describe(day, self.current_data().get(day)))

    def update_figures(self) -> None:
        data = self.current_data()
        days = set(data)
        end = min(self.today, datetime.date(self.year, 12, 31)) if self.year <= self.today.year else None
        values: Mapping[str, Any] = {
            "days": f"{len(days):,}",
            "current": f"{streak_ending(days, end) if end is not None else 0:,} days",
            "longest": f"{longest_streak(days):,} days",
            "sessions": f"{int(sum(data.values())):,}",
        }
        for key, value in values.items():
            self.cards[key].value = value


def main() -> None:
    root = tk.Tk()
    root.habits = HabitHeatmap(root)  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
