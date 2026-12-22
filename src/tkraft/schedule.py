"""Scheduler: call a handler at a time, every day, every N seconds or after the user was idle.

    self.backup.run = self.on_backup_run     # the handler; ``async def`` handlers work too
    Scheduler(self, mode="daily", at="02:30")

Modes: ``every`` (N seconds), ``daily`` (``at="HH:MM"`` local time), ``at`` (once, ``at="YYYY-MM-DD
HH:MM"``) and ``idle`` (once each time the user has not touched the keyboard or mouse of any window
of the application for ``idle_seconds``; it runs again after the user was active in between).

A run that could not happen on time because the computer slept, the Tk thread was blocked or the clock
was set forward is a missed run when it is more than ``LATE_SECONDS`` late. ``missed="skip"`` (the
default) drops it and waits for the next regular time; ``missed="run_once"`` runs the handler once now.
Several missed runs are never made up. A handler that is still running (an async handler) at the next
time is skipped, and a handler that takes longer than the interval delays the next run by a full
interval after it ended, so runs never pile up. A clock set back never repeats a run that already
happened. ``every`` and ``idle`` measure real time, so a change to or from daylight saving time does not
move them; ``daily`` and ``at`` follow the local clock. Every check runs on the Tk thread from an ``after`` timer; the handler needs no locking.
Standard library only.
"""

from __future__ import annotations

import datetime as dt
import re
import sys
import time
import tkinter as tk
from collections.abc import Callable
from typing import Any

LATE_SECONDS = 5.0
MODES = ("every", "daily", "at", "idle")
MISSED = ("skip", "run_once")
MAX_TICK_MS = 500
_CLOCK = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_STAMP = "%Y-%m-%d %H:%M"


class IdleWatcher:
    """When the user last pressed a key, clicked or moved the mouse in any window of the application."""

    _SEQUENCES = ("<Key>", "<Button>", "<Motion>", "<MouseWheel>")

    def __init__(self, root: tk.Misc, mono: Callable[[], float] = time.monotonic) -> None:
        self.mono = mono
        self.last = mono()
        for sequence in self._SEQUENCES:
            root.bind_all(sequence, self._touched, add="+")

    @staticmethod
    def of(widget: tk.Misc) -> IdleWatcher:
        """The application's watcher, made on first use."""
        root = widget._root()
        found = getattr(root, "_tkrad_idle", None)
        if found is None:
            found = IdleWatcher(root)
            root._tkrad_idle = found  # type: ignore[attr-defined]
        return found

    def _touched(self, _event: Any = None) -> None:
        self.last = self.mono()

    def idle_seconds(self) -> float:
        return self.mono() - self.last


def _number(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        raise ValueError(f"Scheduler {name} must be a number greater than 0: {value!r}")
    return float(value)


def check_settings(
    mode: str, seconds: Any, at: str, idle_seconds: Any, missed: str
) -> tuple[float, tuple[int, int] | None, dt.datetime | None]:
    """Refuse bad settings with a message (ValueError); the seconds, the daily clock and the one-time target."""
    if mode not in MODES:
        raise ValueError(f"Scheduler mode must be one of {', '.join(MODES)}: {mode!r}")
    if missed not in MISSED:
        raise ValueError(f"Scheduler missed must be one of {', '.join(MISSED)}: {missed!r}")
    clock = target = None
    if mode == "every":
        seconds = _number("seconds", seconds)
    elif mode == "idle":
        idle_seconds = _number("idle_seconds", idle_seconds)
    elif mode == "daily":
        found = _CLOCK.match(at or "")
        if found is None:
            raise ValueError(f"Scheduler at must be a time as HH:MM for daily: {at!r}")
        clock = (int(found.group(1)), int(found.group(2)))
    else:
        try:
            target = dt.datetime.strptime(at or "", _STAMP)
        except ValueError:
            raise ValueError(f"Scheduler at must be a date and time as YYYY-MM-DD HH:MM: {at!r}") from None
    return seconds, clock, target


class Scheduler:
    """Calls ``run()`` on a schedule while ``enabled``. See the module text for the rules."""

    def __init__(
        self,
        master: tk.Misc,
        name: str = "",
        mode: str = "every",
        seconds: float = 60,
        at: str = "",
        idle_seconds: float = 300,
        missed: str = "skip",
        enabled: bool = True,
        *,
        wall: Callable[[], dt.datetime] | None = None,
        mono: Callable[[], float] = time.monotonic,
        utc: Callable[[], float] | None = None,
        watcher: Any = None,
    ) -> None:
        self.seconds, self._clock, self._target = check_settings(mode, seconds, at, idle_seconds, missed)
        self.master = master
        self.name = name
        self.mode = mode
        self.missed = missed
        self.idle_seconds = idle_seconds
        self.at = at
        self.run: Callable[[], Any] | None = None
        self.runs = 0
        self.missed_runs = 0
        self.skipped_runs = 0
        self._wall = wall or dt.datetime.now
        # Seconds that no time zone change can move. A test that brings only its own wall clock is
        # measured by that clock.
        self._utc = utc or (time.time if wall is None else None)
        self._mono = mono
        self.watcher = watcher if watcher is not None else (IdleWatcher.of(master) if mode == "idle" else None)
        self._job: str | None = None
        self._enabled = False
        self._due = 0.0  # monotonic time of the next run (every)
        self._next: dt.datetime | None = None  # wall time of the next run (daily, at)
        self._last_target: dt.datetime | None = None
        self._armed = True
        self._reset = 0.0
        self._note_clocks()
        master.bind("<Destroy>", self._master_destroyed, add="+")
        if enabled:
            self.start()

    # -- control -----------------------------------------------------------------------

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self.start() if value else self.stop()

    @property
    def next_run(self) -> dt.datetime | None:
        """When the next run is due as a local time (every and idle report an estimate, or None)."""
        if not self._enabled:
            return None
        if self.mode == "every":
            return self._last_wall + dt.timedelta(seconds=max(0.0, self._due - self._last_mono))
        if self.mode == "idle":
            return None
        return self._next

    def start(self) -> None:
        """Start (or restart) the schedule from now."""
        self.stop()
        now_wall, now_mono = self._note_clocks()
        self._enabled = True
        if self.mode == "every":
            self._due = now_mono + self.seconds
        elif self.mode == "daily":
            self._next = self._after(now_wall)
        elif self.mode == "at":
            self._next = self._target
        else:
            self._armed = True
            self._reset = now_mono
        self._schedule()

    def stop(self) -> None:
        self._enabled = False
        job, self._job = self._job, None
        if job is not None:
            try:
                self.master.after_cancel(job)
            except tk.TclError:
                pass  # the master window is already gone

    def run_now(self) -> None:
        """Call the handler now, whatever the schedule says (it does not move the next run)."""
        self._call()

    def _master_destroyed(self, event: Any) -> None:
        if event.widget is self.master:
            self.stop()

    # -- timer -------------------------------------------------------------------------

    def _interval_ms(self) -> int:
        if self.mode == "every":
            return int(min(MAX_TICK_MS, max(5, self.seconds * 250)))
        return MAX_TICK_MS

    def _schedule(self) -> None:
        try:
            self._job = self.master.after(self._interval_ms(), self._tick)
        except tk.TclError:
            self._job = None
            self._enabled = False

    def _tick(self) -> None:
        self._job = None
        if not self._enabled:
            return
        try:
            self.check()
        finally:
            if self._enabled and self._job is None:
                self._schedule()

    # -- the rules ---------------------------------------------------------------------

    def _after(self, moment: dt.datetime) -> dt.datetime:
        """The first time of day strictly after ``moment``."""
        hour, minute = self._clock  # type: ignore[misc]
        candidate = moment.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= moment:
            candidate += dt.timedelta(days=1)
        return candidate

    def _note_clocks(self) -> tuple[dt.datetime, float]:
        """Read the clocks and remember them for the next check."""
        self._last_wall, self._last_mono = self._wall(), self._mono()
        self._last_utc = self._utc() if self._utc is not None else 0.0
        return self._last_wall, self._last_mono

    def _busy(self) -> bool:
        return bool(getattr(self.run, "running", False))

    def _call(self) -> None:
        handler = self.run
        if handler is None:
            return
        self.runs += 1
        try:
            handler()
        except Exception:  # noqa: BLE001 - the application's error path decides what the user sees
            self.master._root().report_callback_exception(*sys.exc_info())

    def _fire(self) -> bool:
        """Run the handler unless it is still busy; True when it ran."""
        if self._busy():
            self.skipped_runs += 1
            return False
        self._call()
        return True

    def check(self) -> None:
        """Run the handler if it is due. Called by the timer; tests call it directly."""
        if not self._enabled:
            return
        last_wall, last_mono, last_utc = self._last_wall, self._last_mono, self._last_utc
        wall, mono = self._note_clocks()
        passed = self._last_utc - last_utc if self._utc is not None else (wall - last_wall).total_seconds()
        # The clock ran ahead of the monotonic one: the computer slept (or the clock was set forward).
        ahead = passed - (mono - last_mono)
        if ahead <= LATE_SECONDS:
            ahead = 0.0
        if self.mode == "every":
            self._check_every(mono, ahead)
        elif self.mode == "idle":
            self._check_idle(mono, ahead)
        else:
            self._check_dated(wall)

    def _check_every(self, mono: float, ahead: float) -> None:
        due = self._due - ahead
        late = mono - due
        if late < 0:
            self._due = due
            return
        if late > LATE_SECONDS:
            self.missed_runs += 1
            if self.missed == "skip":
                self._due = mono + self.seconds
                return
            self._fire()
            self._due = self._mono() + self.seconds
            return
        self._fire()
        following = due + self.seconds
        after = self._mono()
        self._due = following if following > after else after + self.seconds

    def _check_dated(self, wall: dt.datetime) -> None:
        target = self._next
        if target is None:
            return
        if self.mode == "daily" and target - wall > dt.timedelta(hours=25):
            # The clock was set back by more than the normal wait: find the next time again, but
            # never one that already ran.
            target = self._after(wall)
            if target == self._last_target:
                target += dt.timedelta(days=1)
            self._next = target
        late = (wall - target).total_seconds()
        if late < 0:
            return
        if self.mode == "at":
            self._next = None
            self._enabled = False
        else:
            self._next = self._after(wall)
            if self._next == target:
                self._next += dt.timedelta(days=1)
        if late > LATE_SECONDS:
            self.missed_runs += 1
            if self.missed == "skip":
                return
        self._last_target = target
        self._fire()

    def _check_idle(self, mono: float, ahead: float) -> None:
        if ahead:
            self._reset = mono  # a sleep counts as the user coming back
            self._armed = True
        last = max(self.watcher.last, self._reset)
        if last > getattr(self, "_fired_at", float("-inf")):
            self._armed = True
        if not self._armed or mono - last < self.idle_seconds:
            return
        self._armed = False
        self._fired_at = last
        self._fire()
