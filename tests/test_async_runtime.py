"""async def handlers: one asyncio loop beside Tk's, overlap choices, closing and vanished widgets."""

import asyncio
import subprocess
import sys
import textwrap
import threading
import time
import tkinter as tk

import pytest

from tkraft import asyncs as tkrad_async
from tkraft.asyncs import AsyncHandler, close_window, spawn


def pump_until(root: tk.Misc, done, limit: float = 10.0) -> None:
    end = time.monotonic() + limit
    while not done():
        root.update()
        assert time.monotonic() < end, "timed out waiting for the event loops"
        time.sleep(0.001)


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    return tk_root


def test_no_loop_exists_until_something_async_is_started(window: tk.Tk) -> None:
    assert not hasattr(window, "_tkrad_async")
    spawn(window, asyncio.sleep(0))
    assert hasattr(window, "_tkrad_async")


def test_a_coroutine_runs_on_the_tk_thread_and_can_touch_widgets(window: tk.Tk) -> None:
    label = tk.Label(window)
    seen: list[int] = []

    async def work():
        await asyncio.sleep(0)
        label.configure(text="done")
        seen.append(threading.get_ident())
        return 5

    task = spawn(window, work())
    pump_until(window, task.done)
    assert label.cget("text") == "done" and seen == [threading.get_ident()] and task.result() == 5


def test_an_exception_in_a_coroutine_goes_to_the_error_path_with_its_traceback(window: tk.Tk) -> None:
    reported: list[BaseException] = []
    window.report_callback_exception = lambda kind, error, trace: reported.append(error)

    async def work():
        await asyncio.sleep(0)
        raise ValueError("async boom")

    task = spawn(window, work())
    pump_until(window, lambda: reported)
    assert isinstance(reported[0], ValueError) and reported[0].__traceback__ is not None
    assert task.done()


def test_closing_the_owner_cancels_its_tasks_and_runs_their_cleanup(window: tk.Tk) -> None:
    form = tk.Toplevel(window)
    started, log = asyncio.Event(), []

    async def work():
        started.set()
        try:
            await asyncio.sleep(60)
        finally:
            log.append("cleaned")

    task = spawn(window, work(), owner=form)
    pump_until(window, started.is_set)
    form.destroy()
    pump_until(window, task.done)
    assert task.cancelled() and log == ["cleaned"]


def run_handler(window, handler_factory, overlap: str, count: int):
    """Call an async handler ``count`` times while the first run is held open; return what ran."""
    gate = asyncio.Event()
    log: list[str] = []

    async def handler(name):
        log.append(f"start {name}")
        try:
            await gate.wait()
            log.append(f"end {name}")
        except asyncio.CancelledError:
            log.append(f"cancel {name}")
            raise

    wrapped = AsyncHandler(window, handler, overlap)
    for number in range(count):
        wrapped(str(number))
        pump_until(window, lambda: True)
        for _ in range(5):
            window.update()
            time.sleep(0.002)
    return wrapped, gate, log


def test_overlap_skip_ignores_a_call_while_one_is_running(window: tk.Tk) -> None:
    wrapped, gate, log = run_handler(window, None, "skip", 3)
    gate.set()
    pump_until(window, lambda: not wrapped.running)
    assert log == ["start 0", "end 0"]


def test_overlap_allow_runs_every_call_at_once(window: tk.Tk) -> None:
    wrapped, gate, log = run_handler(window, None, "allow", 3)
    assert log == ["start 0", "start 1", "start 2"]
    gate.set()
    pump_until(window, lambda: not wrapped.running)
    assert sorted(log[3:]) == ["end 0", "end 1", "end 2"]


def test_overlap_restart_cancels_the_running_call_for_the_newest(window: tk.Tk) -> None:
    wrapped, gate, log = run_handler(window, None, "restart", 3)
    gate.set()
    pump_until(window, lambda: not wrapped.running)
    assert log.count("cancel 0") == 1 and log.count("cancel 1") == 1
    assert log[-1] == "end 2" and "end 0" not in log and "end 1" not in log


def test_overlap_queue_runs_calls_one_after_another_in_order(window: tk.Tk) -> None:
    wrapped, gate, log = run_handler(window, None, "queue", 3)
    assert log == ["start 0"]
    gate.set()
    pump_until(window, lambda: not wrapped.running)
    assert log == ["start 0", "end 0", "start 1", "end 1", "start 2", "end 2"]


def test_a_synchronous_handler_passes_through_without_starting_a_loop(window: tk.Tk) -> None:
    calls: list[int] = []
    wrapped = AsyncHandler(window, lambda value: calls.append(value) or "x", "skip")
    wrapped(4)
    assert calls == [4] and not hasattr(window, "_tkrad_async")


def test_a_widget_destroyed_during_an_await_is_not_an_error(window: tk.Tk) -> None:
    reported: list[BaseException] = []
    window.report_callback_exception = lambda kind, error, trace: reported.append(error)
    button = tk.Button(window)
    gate = asyncio.Event()
    finished: list[str] = []

    async def handler(event):
        await gate.wait()
        try:
            event.widget.configure(text="late")  # the widget is gone by now
        finally:
            finished.append("ran")

    wrapped = AsyncHandler(window, handler, "allow")
    wrapped(type("Event", (), {"widget": button})())  # what the handler gets: an object with .widget
    for _ in range(5):
        window.update()
    button.destroy()
    gate.set()
    pump_until(window, lambda: finished)
    for _ in range(10):
        window.update()
    assert reported == []


def test_any_other_error_after_an_await_is_still_reported(window: tk.Tk) -> None:
    reported: list[BaseException] = []
    window.report_callback_exception = lambda kind, error, trace: reported.append(error)

    async def handler():
        await asyncio.sleep(0)
        raise KeyError("real bug")

    AsyncHandler(window, handler, "skip")()
    pump_until(window, lambda: reported)
    assert isinstance(reported[0], KeyError)


def test_a_close_handler_that_returns_false_keeps_the_window(window: tk.Tk) -> None:
    form = tk.Toplevel(window)
    gate, ran = asyncio.Event(), []

    async def on_close():
        ran.append("asked")
        await gate.wait()
        return False

    close_window(form, on_close)
    close_window(form, on_close)  # a second click while the first is deciding does nothing
    gate.set()
    pump_until(window, lambda: ran)
    for _ in range(20):
        window.update()
    assert ran == ["asked"] and form.winfo_exists()
    gate.clear()
    close_window(form, on_close)  # the guard is released once the decision was made
    pump_until(window, lambda: len(ran) == 2)
    form.destroy()


def test_a_close_handler_that_returns_nothing_closes_the_window_when_it_finishes(window: tk.Tk) -> None:
    form = tk.Toplevel(window)

    async def on_close():
        await asyncio.sleep(0)

    close_window(form, on_close)
    assert form.winfo_exists()  # not yet: the handler is still running
    pump_until(window, lambda: not _exists(form))


def test_a_close_handler_that_raises_keeps_the_window_and_reports(window: tk.Tk) -> None:
    reported: list[BaseException] = []
    window.report_callback_exception = lambda kind, error, trace: reported.append(error)
    form = tk.Toplevel(window)

    async def on_close():
        raise RuntimeError("cannot save")

    close_window(form, on_close)
    pump_until(window, lambda: reported)
    assert form.winfo_exists()
    form.destroy()


def test_a_synchronous_close_handler_works_through_the_same_helper(window: tk.Tk) -> None:
    keep = tk.Toplevel(window)
    close_window(keep, lambda: False)
    assert keep.winfo_exists()
    keep.destroy()
    leave = tk.Toplevel(window)
    close_window(leave, lambda: None)
    assert not _exists(leave)


def test_alive_tells_whether_a_widget_still_exists(window: tk.Tk) -> None:
    button = tk.Button(window)
    assert tkrad_async.alive(button)
    button.destroy()
    assert not tkrad_async.alive(button)


def test_spawning_from_another_thread_is_refused_with_a_clear_message(window: tk.Tk) -> None:
    spawn(window, asyncio.sleep(0))  # the loop belongs to this thread
    errors: list[BaseException] = []

    def other():
        coroutine = asyncio.sleep(0)
        try:
            spawn(window, coroutine)
        except RuntimeError as error:
            errors.append(error)
        finally:
            coroutine.close()

    thread = threading.Thread(target=other)
    thread.start()
    thread.join()
    assert errors and "Tk thread" in str(errors[0])


def _exists(widget: tk.Misc) -> bool:
    return tkrad_async.alive(widget)


def test_application_exit_with_a_running_coroutine_is_quiet_and_exits_zero(tmp_path) -> None:
    script = textwrap.dedent(
        """
        import asyncio, sys, tkinter as tk
        sys.path.insert(0, %r)
        import tkraft.asyncs as tkrad_async
        root = tk.Tk()
        root.withdraw()
        state = {"cleaned": False}
        async def forever():
            try:
                await asyncio.sleep(3600)
            finally:
                state["cleaned"] = True
        tkrad_async.spawn(root, forever())
        for _ in range(10):
            root.update()
        root.destroy()
        print("cleaned", state["cleaned"])
        """
    ) % str(__import__("pathlib").Path(tkrad_async.__file__).parent)
    done = subprocess.run(
        [sys.executable, "-W", "error", "-c", script], capture_output=True, text=True, timeout=30
    )
    assert done.returncode == 0 and done.stderr == "", done.stderr
    assert "cleaned True" in done.stdout
