"""BackgroundTask: events on the Tk thread, cooperative cancel and what happens on restart and exit."""

import threading
import time
import tkinter as tk

import pytest

from tkraft.tasks import BackgroundTask
from tkraft.thread import UiClosed


def pump_until(root: tk.Misc, done, limit: float = 10.0) -> None:
    end = time.monotonic() + limit
    while not done():
        root.update()
        assert time.monotonic() < end, "timed out waiting for the Tk thread"
        time.sleep(0.001)


class Recorder:
    """Collects the events of a task with the thread each one ran on."""

    def __init__(self, task: BackgroundTask) -> None:
        self.events: list[tuple] = []
        self.threads: list[int] = []
        for name in ("started", "progress", "done", "error", "cancelled"):
            setattr(task, name, self._record(name))

    def _record(self, name: str):
        def record(run, *rest):
            self.threads.append(threading.get_ident())
            self.events.append((name, *rest))

        return record

    def names(self) -> list[str]:
        return [event[0] for event in self.events]


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    return tk_root


def test_started_progress_and_done_arrive_in_order_on_the_tk_thread(window: tk.Tk) -> None:
    task = BackgroundTask(window, name="load")
    recorder = Recorder(task)
    worker_threads: list[int] = []

    def work(run, count):
        worker_threads.append(threading.get_ident())
        run.progress(50, "half")
        return count * 2

    task.work = work
    assert task.start(21) is True
    pump_until(window, lambda: "done" in recorder.names())
    assert recorder.names() == ["started", "progress", "done"]
    assert recorder.events[1] == ("progress", 50, "half")
    assert recorder.events[2] == ("done", 42)
    assert set(recorder.threads) == {threading.get_ident()}
    assert worker_threads and worker_threads[0] != threading.get_ident()
    assert task.running is False and task.result == 42


def test_the_worker_thread_is_named_after_the_task_and_is_a_daemon(window: tk.Tk) -> None:
    task = BackgroundTask(window, name="search")
    seen: list[tuple[str, bool]] = []
    task.work = lambda run: seen.append((threading.current_thread().name, threading.current_thread().daemon))
    task.start()
    pump_until(window, lambda: seen)
    assert seen == [("task:search", True)]


def test_a_burst_of_progress_reports_delivers_the_latest_before_done(window: tk.Tk) -> None:
    task = BackgroundTask(window)
    recorder = Recorder(task)

    def work(run):
        for step in range(500):
            run.progress(step)
        return "ok"

    task.work = work
    task.start()
    pump_until(window, lambda: "done" in recorder.names())
    progress = [event[1] for event in recorder.events if event[0] == "progress"]
    assert progress[-1] == 499 and progress == sorted(progress)
    assert recorder.names()[-1] == "done"


def test_cancel_stops_a_worker_that_checks_and_reports_cancelled_not_done(window: tk.Tk) -> None:
    task = BackgroundTask(window)
    recorder = Recorder(task)
    entered = threading.Event()

    def work(run):
        entered.set()
        while True:
            run.sleep(10)  # wakes the moment cancel is requested

    task.work = work
    task.start()
    pump_until(window, entered.is_set)
    assert task.cancel() is True
    pump_until(window, lambda: "cancelled" in recorder.names())
    assert recorder.names() == ["started", "cancelled"]
    assert task.running is False
    assert task.cancel() is False


def test_a_worker_that_finishes_after_a_cancel_request_still_reports_cancelled(window: tk.Tk) -> None:
    task = BackgroundTask(window)
    recorder = Recorder(task)
    entered, release = threading.Event(), threading.Event()

    def work(run):
        entered.set()
        release.wait(10)
        return "late"

    task.work = work
    task.start()
    pump_until(window, entered.is_set)
    task.cancel()
    release.set()
    pump_until(window, lambda: "cancelled" in recorder.names())
    assert "done" not in recorder.names()


def test_an_exception_in_the_worker_reaches_the_error_event_with_its_traceback(window: tk.Tk) -> None:
    task = BackgroundTask(window, name="boom")
    recorder = Recorder(task)

    def work(run):
        raise ValueError("bad input")

    task.work = work
    task.start()
    pump_until(window, lambda: "error" in recorder.names())
    assert recorder.names() == ["started", "error"]
    error = recorder.events[1][1]
    assert isinstance(error, ValueError) and "bad input" in str(error)
    assert error.__traceback__ is not None
    assert task.running is False


def test_an_error_nobody_handles_goes_to_the_applications_error_path(window: tk.Tk) -> None:
    reported: list[BaseException] = []
    window.report_callback_exception = lambda kind, error, trace: reported.append(error)
    task = BackgroundTask(window, name="boom")
    task.work = lambda run: 1 / 0
    task.start()
    pump_until(window, lambda: reported)
    assert isinstance(reported[0], ZeroDivisionError)
    assert any("boom" in note for note in getattr(reported[0], "__notes__", []))


def test_a_handler_that_raises_is_reported_and_does_not_stop_the_task(window: tk.Tk) -> None:
    reported: list[BaseException] = []
    window.report_callback_exception = lambda kind, error, trace: reported.append(error)
    task = BackgroundTask(window)
    after: list[str] = []
    task.work = lambda run: "ok"
    task.started = lambda run: 1 / 0
    task.done = lambda run, result: after.append(result)
    task.start()
    pump_until(window, lambda: after)
    assert [type(error) for error in reported] == [ZeroDivisionError]


def test_starting_again_while_running_is_ignored_by_default(window: tk.Tk) -> None:
    task = BackgroundTask(window)
    recorder = Recorder(task)
    entered, release = threading.Event(), threading.Event()
    calls: list[int] = []

    def work(run, number):
        calls.append(number)
        entered.set()
        release.wait(10)

    task.work = work
    assert task.start(1) is True
    pump_until(window, entered.is_set)
    assert task.start(2) is False
    release.set()
    pump_until(window, lambda: "done" in recorder.names())
    assert calls == [1]


def test_restart_cancels_the_running_one_and_runs_the_newest_request(window: tk.Tk) -> None:
    task = BackgroundTask(window, when_started_again="restart")
    recorder = Recorder(task)
    results: list[int] = []
    entered = threading.Event()

    def work(run, number):
        entered.set()
        if number == 1:
            run.sleep(10)
        results.append(number)
        return number

    task.work = work
    task.start(1)
    pump_until(window, entered.is_set)
    assert task.start(2) is True
    assert task.start(3) is True  # replaces 2: only the newest request waits
    pump_until(window, lambda: "done" in recorder.names())
    assert results == [3]
    assert recorder.names() == ["started", "cancelled", "started", "done"]
    assert recorder.events[-1] == ("done", 3)


def test_queue_runs_every_request_in_order(window: tk.Tk) -> None:
    task = BackgroundTask(window, when_started_again="queue")
    done: list[int] = []
    release = threading.Event()
    order: list[int] = []

    def work(run, number):
        order.append(number)
        if number == 1:
            release.wait(10)
        return number

    task.work = work
    task.done = lambda run, result: done.append(result)
    task.start(1)
    task.start(2)
    task.start(3)
    release.set()
    pump_until(window, lambda: len(done) == 3)
    assert order == done == [1, 2, 3]


def test_closing_the_form_cancels_the_task_and_delivers_no_more_events(window: tk.Tk) -> None:
    form = tk.Toplevel(window)
    task = BackgroundTask(form, name="t")
    recorder = Recorder(task)
    entered, finished = threading.Event(), threading.Event()
    token_seen: list[bool] = []

    def work(run):
        entered.set()
        run.token.wait(10)
        token_seen.append(run.cancelled)
        finished.set()

    task.work = work
    task.start()
    pump_until(window, entered.is_set)
    form.destroy()
    pump_until(window, finished.is_set)
    for _ in range(20):
        window.update()
    assert token_seen == [True]
    assert recorder.names() == ["started"]
    assert task.start() is False  # a task of a closed form cannot start


def test_app_exit_releases_a_worker_waiting_for_the_ui_and_does_not_keep_the_process() -> None:
    root = tk.Tk()
    root.withdraw()
    task = BackgroundTask(root)
    entered = threading.Event()
    outcome: list[str] = []

    def work(run):
        entered.set()
        try:
            run.ui_call(lambda: None, timeout=None)
            run.ui_call(lambda: time.sleep(0))
            while True:
                run.ui_call(lambda: None)
                run.sleep(0.001)
        except UiClosed:
            outcome.append("released")
            raise

    task.work = work
    task.start()
    pump_until(root, entered.is_set)
    root.destroy()
    end = time.monotonic() + 10
    while not outcome and time.monotonic() < end:
        time.sleep(0.005)
    assert outcome == ["released"]
    assert all(thread.daemon for thread in threading.enumerate() if thread.name == "task:task")


def test_wait_on_exit_gives_the_worker_a_moment_to_finish_after_cancel() -> None:
    root = tk.Tk()
    root.withdraw()
    task = BackgroundTask(root, wait_on_exit=True, exit_wait=5)
    entered = threading.Event()
    finished: list[str] = []

    def work(run):
        entered.set()
        run.token.wait(10)  # wakes when the exit cancels it
        time.sleep(0.05)
        finished.append("cleaned up")

    task.work = work
    task.start()
    pump_until(root, entered.is_set)
    root.destroy()
    assert finished == ["cleaned up"]  # destroy() returned only after the worker was done


def test_without_wait_on_exit_destroy_does_not_wait_for_a_stubborn_worker() -> None:
    root = tk.Tk()
    root.withdraw()
    task = BackgroundTask(root)
    entered, release = threading.Event(), threading.Event()
    task.work = lambda run: (entered.set(), release.wait(30))
    task.start()
    pump_until(root, entered.is_set)
    started = time.monotonic()
    root.destroy()
    assert time.monotonic() - started < 2
    release.set()


def test_ui_posts_and_ui_calls_from_the_worker_run_on_the_tk_thread(window: tk.Tk) -> None:
    task = BackgroundTask(window)
    seen: dict[str, object] = {}

    def work(run):
        run.ui(lambda: seen.setdefault("post", threading.get_ident()))
        seen["call"] = run.ui_call(threading.get_ident)

    task.work = work
    task.start()
    pump_until(window, lambda: "call" in seen and "post" in seen)
    assert seen["call"] == seen["post"] == threading.get_ident()


def test_an_async_work_method_runs_to_completion_in_the_worker(window: tk.Tk) -> None:
    import asyncio

    task = BackgroundTask(window)
    results: list[int] = []

    async def work(run, number):
        await asyncio.sleep(0)
        return number + 1

    task.work = work
    task.done = lambda run, result: results.append(result)
    task.start(1)
    pump_until(window, lambda: results)
    assert results == [2]


def test_a_task_without_a_work_method_refuses_to_start_with_a_clear_message(window: tk.Tk) -> None:
    task = BackgroundTask(window, name="empty")
    with pytest.raises(RuntimeError, match="empty has no work method"):
        task.start()


def test_unknown_policy_is_refused(window: tk.Tk) -> None:
    with pytest.raises(ValueError, match="when_started_again"):
        BackgroundTask(window, when_started_again="sometimes")
