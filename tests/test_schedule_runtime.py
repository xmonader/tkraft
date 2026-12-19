"""tkrad_schedule: run at a time, daily, every N seconds or after the user was idle. Fake clocks only."""

import datetime as dt
import time
import tkinter as tk

import pytest

from tkraft.schedule import LATE_SECONDS, IdleWatcher, Scheduler


class Clocks:
    """A wall clock and a monotonic clock that move only when the test says so."""

    def __init__(self, wall: dt.datetime) -> None:
        self.wall_time = wall
        self.mono_time = 5000.0

    def wall(self) -> dt.datetime:
        return self.wall_time

    def mono(self) -> float:
        return self.mono_time

    def advance(self, seconds: float) -> None:
        self.wall_time += dt.timedelta(seconds=seconds)
        self.mono_time += seconds

    def suspend(self, seconds: float) -> None:
        """The computer sleeps: the wall clock moves, the monotonic clock may not (Linux)."""
        self.wall_time += dt.timedelta(seconds=seconds)

    def set_wall(self, value: dt.datetime) -> None:
        self.wall_time = value


class FakeWatcher:
    def __init__(self, clocks: Clocks) -> None:
        self.clocks = clocks
        self.last = clocks.mono_time

    def touch(self) -> None:
        self.last = self.clocks.mono_time


def make(tk_root: tk.Tk, clocks: Clocks, **options) -> tuple[Scheduler, list[float]]:
    runs: list[float] = []
    scheduler = Scheduler(tk_root, wall=clocks.wall, mono=clocks.mono, watcher=FakeWatcher(clocks), **options)
    scheduler.run = lambda: runs.append(clocks.mono_time)
    return scheduler, runs


def at(hour: int, minute: int = 0, day: int = 10) -> dt.datetime:
    return dt.datetime(2030, 6, day, hour, minute)


def test_every_runs_once_per_interval_without_catching_up(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(9))
    scheduler, runs = make(tk_root, clocks, mode="every", seconds=10)
    clocks.advance(9)
    scheduler.check()
    assert runs == []
    clocks.advance(1)
    scheduler.check()
    assert len(runs) == 1
    clocks.advance(10)
    scheduler.check()
    assert len(runs) == 2 and scheduler.runs == 2


def test_a_long_gap_applies_the_missed_policy_and_never_runs_several_times(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(9))
    skipping, skipped_runs = make(tk_root, clocks, mode="every", seconds=10, missed="skip")
    once, once_runs = make(tk_root, clocks, mode="every", seconds=10, missed="run_once")
    clocks.advance(10 * 50)  # 50 intervals went by (frozen or slow machine)
    skipping.check()
    once.check()
    assert skipped_runs == [] and skipping.missed_runs == 1
    assert len(once_runs) == 1 and once.missed_runs == 1
    clocks.advance(5)
    skipping.check()
    assert skipped_runs == []  # the next run is a full interval after the one that was skipped
    clocks.advance(5)
    skipping.check()
    assert len(skipped_runs) == 1


def test_a_sleep_that_only_the_wall_clock_saw_counts_as_missed_time(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(9))
    scheduler, runs = make(tk_root, clocks, mode="every", seconds=3600, missed="run_once")
    clocks.advance(60)
    scheduler.check()
    assert runs == []
    clocks.suspend(7200)  # slept for two hours; time.monotonic did not move
    scheduler.check()
    assert len(runs) == 1 and scheduler.missed_runs == 1


def test_daily_runs_at_the_time_each_day(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(8, 59, day=10))
    scheduler, runs = make(tk_root, clocks, mode="daily", at="09:00")
    assert scheduler.next_run == at(9, 0, day=10)
    scheduler.check()
    assert runs == []
    clocks.advance(60)
    scheduler.check()
    assert len(runs) == 1 and scheduler.next_run == at(9, 0, day=11)
    clocks.advance(30)
    scheduler.check()
    assert len(runs) == 1


def test_daily_after_the_time_has_passed_starts_with_tomorrow(tk_root: tk.Tk) -> None:
    scheduler, _ = make(tk_root, Clocks(at(9, 30)), mode="daily", at="09:00")
    assert scheduler.next_run == at(9, 0, day=11)


def test_daily_that_woke_up_late_follows_the_missed_policy(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(8, 0))
    skipping, skipped_runs = make(tk_root, clocks, mode="daily", at="09:00", missed="skip")
    once, once_runs = make(tk_root, clocks, mode="daily", at="09:00", missed="run_once")
    clocks.suspend(3 * 3600)  # asleep through 09:00, awake at 11:00
    skipping.check()
    once.check()
    assert skipped_runs == [] and skipping.next_run == at(9, 0, day=11)
    assert len(once_runs) == 1 and once.next_run == at(9, 0, day=11)


def test_a_clock_set_back_never_repeats_a_daily_run(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(8, 59))
    scheduler, runs = make(tk_root, clocks, mode="daily", at="09:00")
    clocks.advance(60)
    scheduler.check()
    assert len(runs) == 1
    clocks.set_wall(at(7, 0))  # the clock was set back two hours
    scheduler.check()
    clocks.set_wall(at(9, 0, day=11) - dt.timedelta(days=2))  # and back by days
    scheduler.check()
    clocks.set_wall(at(9, 0, day=10) + dt.timedelta(seconds=2))  # the same moment again, on time
    scheduler.check()
    assert len(runs) == 1
    assert scheduler.next_run == at(9, 0, day=11)


def test_a_clock_set_forward_a_few_seconds_still_runs_on_time(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(8, 59))
    scheduler, runs = make(tk_root, clocks, mode="daily", at="09:00")
    clocks.suspend(LATE_SECONDS - 1)
    clocks.advance(60)
    scheduler.check()
    assert len(runs) == 1 and scheduler.missed_runs == 0


def test_at_runs_once_and_then_stops(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(9))
    scheduler, runs = make(tk_root, clocks, mode="at", at="2030-06-10 10:00")
    clocks.advance(3600)
    scheduler.check()
    assert len(runs) == 1 and not scheduler.enabled and scheduler.next_run is None
    clocks.advance(86400)
    scheduler.check()
    assert len(runs) == 1


def test_at_in_the_past_follows_the_missed_policy_at_once(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(12))
    skipping, skipped_runs = make(tk_root, clocks, mode="at", at="2030-06-10 10:00", missed="skip")
    once, once_runs = make(tk_root, clocks, mode="at", at="2030-06-10 10:00", missed="run_once")
    skipping.check()
    once.check()
    assert skipped_runs == [] and not skipping.enabled and skipping.missed_runs == 1
    assert len(once_runs) == 1 and not once.enabled


def test_idle_runs_once_per_idle_period(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(9))
    scheduler, runs = make(tk_root, clocks, mode="idle", idle_seconds=60)
    clocks.advance(59)
    scheduler.check()
    assert runs == []
    clocks.advance(2)
    scheduler.check()
    assert len(runs) == 1
    clocks.advance(600)  # still idle: not again
    scheduler.check()
    assert len(runs) == 1
    scheduler.watcher.touch()  # the user came back
    clocks.advance(30)
    scheduler.check()
    clocks.advance(40)
    scheduler.check()
    assert len(runs) == 2


def test_a_sleep_counts_as_the_user_coming_back_for_idle(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(9))
    scheduler, runs = make(tk_root, clocks, mode="idle", idle_seconds=60)
    clocks.advance(30)
    scheduler.check()
    clocks.suspend(3600)
    scheduler.check()
    assert runs == []
    clocks.advance(61)
    scheduler.check()
    assert len(runs) == 1


def test_a_run_still_going_is_skipped_not_queued(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(9))
    scheduler, runs = make(tk_root, clocks, mode="every", seconds=10)

    class Busy:
        running = True

        def __call__(self) -> None:
            runs.append(clocks.mono_time)

    scheduler.run = Busy()
    for _ in range(3):
        clocks.advance(10)
        scheduler.check()
    assert runs == [] and scheduler.skipped_runs == 3
    scheduler.run.running = False
    clocks.advance(10)
    scheduler.check()
    assert len(runs) == 1  # one run, not four


def test_a_slow_handler_does_not_make_the_next_run_follow_at_once(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(9))
    scheduler, runs = make(tk_root, clocks, mode="every", seconds=10)
    scheduler.run = lambda: (runs.append(clocks.mono_time), clocks.advance(35))  # takes 3.5 intervals
    clocks.advance(10)
    scheduler.check()
    scheduler.check()
    assert len(runs) == 1
    clocks.advance(9)
    scheduler.check()
    assert len(runs) == 1
    clocks.advance(2)
    scheduler.check()
    assert len(runs) == 2 and scheduler.missed_runs == 0


def test_a_failing_handler_is_reported_and_the_schedule_goes_on(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(9))
    scheduler, runs = make(tk_root, clocks, mode="every", seconds=10)
    reported = []
    tk_root.report_callback_exception = lambda kind, error, trace: reported.append(error)

    def broken():
        runs.append(1)
        raise RuntimeError("handler failed")

    scheduler.run = broken
    clocks.advance(10)
    scheduler.check()
    clocks.advance(10)
    scheduler.check()
    assert len(runs) == 2 and [str(error) for error in reported] == ["handler failed"] * 2


def test_stop_start_and_run_now(tk_root: tk.Tk) -> None:
    clocks = Clocks(at(9))
    scheduler, runs = make(tk_root, clocks, mode="every", seconds=10)
    scheduler.stop()
    clocks.advance(100)
    scheduler.check()
    assert runs == [] and not scheduler.enabled
    scheduler.run_now()
    assert len(runs) == 1
    scheduler.start()
    clocks.advance(10)
    scheduler.check()
    assert len(runs) == 2


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"mode": "weekly"}, "mode"),
        ({"mode": "every", "seconds": 0}, "seconds"),
        ({"mode": "every", "seconds": "ten"}, "seconds"),
        ({"mode": "daily", "at": "25:00"}, "HH:MM"),
        ({"mode": "daily", "at": ""}, "HH:MM"),
        ({"mode": "at", "at": "tomorrow"}, "YYYY-MM-DD HH:MM"),
        ({"mode": "idle", "idle_seconds": -1}, "idle_seconds"),
        ({"mode": "every", "missed": "queue"}, "missed"),
    ],
)
def test_bad_settings_are_refused_with_a_message(tk_root: tk.Tk, options: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Scheduler(tk_root, **options)


def test_the_real_clock_runs_the_handler_and_stops_when_the_form_is_destroyed(tk_root: tk.Tk) -> None:
    form = tk.Toplevel(tk_root)
    runs: list[int] = []
    scheduler = Scheduler(form, mode="every", seconds=0.02)
    scheduler.run = lambda: runs.append(1)
    end = time.monotonic() + 10
    while len(runs) < 3 and time.monotonic() < end:
        tk_root.update()
        time.sleep(0.002)
    assert len(runs) >= 3
    form.destroy()
    tk_root.update()
    count = len(runs)
    for _ in range(20):
        tk_root.update()
        time.sleep(0.003)
    assert len(runs) == count and not scheduler.enabled


def test_the_idle_watcher_sees_keys_clicks_and_motion(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    tk_root.update()
    tk_root.focus_force()
    tk_root.update()
    watcher = IdleWatcher.of(tk_root)
    assert IdleWatcher.of(tk_root) is watcher
    for sequence in ("<KeyPress>", "<ButtonPress-1>", "<Motion>"):
        watcher.last = 0.0
        tk_root.event_generate(sequence, x=3, y=3) if sequence != "<KeyPress>" else tk_root.event_generate(sequence, keysym="a")
        tk_root.update()
        assert watcher.last > 0.0, sequence
