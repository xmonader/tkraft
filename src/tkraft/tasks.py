"""BackgroundTask: run a method off the Tk thread and get its events back on it. Standard library only.

    self.search.work = self.search_work          # runs in a worker thread: never touch widgets here
    self.search.progress = self.show_progress    # started, progress, done, error and cancelled
    self.search.start("query")                   # run on the Tk thread; returns False when refused

The worker receives a ``Run`` as its first argument. ``run.progress(value, message)`` reports
progress, ``run.check()`` or ``run.sleep(seconds)`` stop the work with ``Cancelled`` once ``cancel()``
was called, and ``run.ui(fn)`` or ``run.ui_call(fn)`` run ``fn`` on the Tk thread without waiting
or waiting for the result. The same ``Run`` is the first argument of every event handler.

Starting a task that is running does what ``when_started_again`` says: ``ignore`` (start returns
False), ``restart`` (cancel the running one, then run the newest request) or ``queue`` (run every
request in order). Closing the form cancels its tasks and delivers nothing more to it. When the
application exits every task is cancelled; with ``wait_on_exit`` the exit waits up to ``exit_wait``
seconds for the workers to return. Workers are daemon threads, so one that ignores the cancel never
keeps the process alive.
"""

from __future__ import annotations

import asyncio
import collections
import inspect
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import cursor
from .thread import Cancelled, CancelToken, Dispatcher, UiClosed

POLICIES = ("ignore", "restart", "queue")
Callback = Callable[..., Any]


class Run:
    """One execution of a task: what the worker uses and what the event handlers read."""

    def __init__(self, task: BackgroundTask, args: tuple, kwargs: dict) -> None:
        self.task = task
        self.args = args
        self.kwargs = kwargs
        self.token = CancelToken()
        self.status = "running"
        self.result: Any = None
        self.error: BaseException | None = None
        self.detached = False  # the form is gone: nothing may be delivered any more

    @property
    def cancelled(self) -> bool:
        return self.token.cancelled

    def check(self) -> None:
        """Raise ``Cancelled`` in the worker once a cancel was requested."""
        self.token.check()

    def sleep(self, seconds: float) -> None:
        """Sleep in the worker, waking at once with ``Cancelled`` when a cancel is requested."""
        self.token.sleep(seconds)

    def progress(self, value: Any = None, message: str = "") -> None:
        """Report progress from the worker; only the newest report that has not been shown is kept."""
        self.task._dispatcher.post_latest((id(self), "progress"), self.task._deliver_progress, self, value, message)

    def ui(self, fn: Callback, *args: Any, **kwargs: Any) -> bool:
        """Run ``fn`` on the Tk thread without waiting (False when the application is closing)."""
        return self.task._dispatcher.post(fn, *args, **kwargs)

    def ui_call(self, fn: Callback, *args: Any, timeout: float | None = None, **kwargs: Any) -> Any:
        """Run ``fn`` on the Tk thread and return its result; raises ``UiClosed`` when the application closes."""
        return self.task._dispatcher.call(fn, *args, timeout=timeout, **kwargs)


class BackgroundTask:
    """A component that runs ``work`` in a worker thread and reports back on the Tk thread."""

    def __init__(
        self,
        master: Any,
        name: str = "task",
        when_started_again: str = "ignore",
        wait_on_exit: bool = False,
        exit_wait: float = 2.0,
        busy_cursor: bool = False,
    ) -> None:
        if when_started_again not in POLICIES:
            raise ValueError(f"when_started_again must be one of {', '.join(POLICIES)}, not {when_started_again!r}")
        if exit_wait < 0:
            raise ValueError("exit_wait cannot be negative")
        self.master = master
        self.name = name
        self.when_started_again = when_started_again
        self.wait_on_exit = wait_on_exit
        self.exit_wait = float(exit_wait)
        self.busy_cursor = bool(busy_cursor)  # the busy cursor shows from start to done, error or cancel
        self._busy = False
        self.work: Callback | None = None
        self.started: Callback | None = None
        self.progress: Callback | None = None
        self.done: Callback | None = None
        self.error: Callback | None = None
        self.cancelled: Callback | None = None
        self.result: Any = None
        self._dispatcher = Dispatcher.of(master)
        self._run: Run | None = None
        self._waiting: collections.deque[tuple[tuple, dict]] = collections.deque()
        self._thread: threading.Thread | None = None
        self._closed = False
        self._dispatcher.on_close(self._app_closing)
        master.bind("<Destroy>", self._master_destroyed, add="+")

    @property
    def running(self) -> bool:
        return self._run is not None

    # -- starting and stopping -------------------------------------------------------------

    def start(self, *args: Any, **kwargs: Any) -> bool:
        """Run ``work(run, *args, **kwargs)`` in a worker thread. Call it on the Tk thread.

        Returns False when the request was not started now: refused (``ignore``, or the form or the
        application is closing). A request that ``restart`` or ``queue`` holds back returns True.
        """
        if self.work is None:
            raise RuntimeError(f"{self.name} has no work method: set task.work before start()")
        if not self._dispatcher.on_ui_thread():
            return self._dispatcher.post(self.start, *args, **kwargs)
        if self._closed or self._dispatcher.closed:
            return False
        # Requests can be waiting with nothing running: in an event handler, before the next one is launched.
        if self._run is not None or self._waiting:
            if self.when_started_again == "ignore":
                return False
            if self.when_started_again == "restart":
                self._waiting.clear()
                self._waiting.append((args, kwargs))
                if self._run is not None:
                    self._run.token.cancel()
            else:
                self._waiting.append((args, kwargs))
            return True
        self._launch(args, kwargs)
        return True

    def cancel(self) -> bool:
        """Ask the running work to stop (and drop queued requests); False when nothing was running."""
        self._waiting.clear()
        if self._run is None:
            return False
        self._run.token.cancel()
        return True

    def _launch(self, args: tuple, kwargs: dict) -> None:
        run = Run(self, args, kwargs)
        self._run = run
        self._set_busy(True)
        self._deliver(self.started, run)
        thread = threading.Thread(target=self._body, args=(run,), name=f"task:{self.name}", daemon=True)
        self._thread = thread
        thread.start()

    # -- the worker thread ---------------------------------------------------------------

    def _body(self, run: Run) -> None:
        outcome: tuple[str, Any]
        try:
            work = self.work
            assert work is not None
            if inspect.iscoroutinefunction(work):
                value = asyncio.run(work(run, *run.args, **run.kwargs))
            else:
                value = work(run, *run.args, **run.kwargs)
            outcome = ("cancelled", None) if run.cancelled else ("done", value)
        except (Cancelled, UiClosed):
            outcome = ("cancelled", None)
        except BaseException as error:  # noqa: BLE001 - every failure of the work is delivered, none is lost
            outcome = ("error", error)
        self._dispatcher.post(self._finish, run, outcome)

    # -- the Tk thread -----------------------------------------------------------------

    def _finish(self, run: Run, outcome: tuple[str, Any]) -> None:
        if run is not self._run:
            return
        self._run = None
        self._thread = None
        if not (self._waiting and not self._closed and not self._dispatcher.closed):
            self._set_busy(False)
        run.status, payload = outcome
        if not run.detached:
            if run.status == "done":
                run.result = self.result = payload
                self._deliver(self.done, run, payload)
            elif run.status == "error":
                run.error = payload
                self._finish_error(run, payload)
            else:
                self._deliver(self.cancelled, run)
        if self._run is not None:
            return  # the handler started a run itself; what waits follows when that one ends
        if self._waiting and not self._closed and not self._dispatcher.closed:
            args, kwargs = self._waiting.popleft()
            self._launch(args, kwargs)
        else:
            self._set_busy(False)  # the handler may have dropped the requests that were waiting

    def _finish_error(self, run: Run, error: BaseException) -> None:
        if self.error is not None:
            self._deliver(self.error, run, error)
            return
        if hasattr(error, "add_note"):
            error.add_note(f"raised in background task {self.name}")
        self._dispatcher.report(type(error), error, error.__traceback__)

    def _deliver_progress(self, run: Run, value: Any, message: str) -> None:
        if run is self._run and not run.detached:
            self._deliver(self.progress, run, value, message)

    def _deliver(self, callback: Callback | None, run: Run, *rest: Any) -> None:
        if callback is None or run.detached:
            return
        try:
            callback(run, *rest)
        except Exception:  # noqa: BLE001 - a failing handler is reported, the task goes on
            self._dispatcher.report(*sys.exc_info())

    def _set_busy(self, on: bool) -> None:
        if not self.busy_cursor or on == self._busy:
            return
        self._busy = on
        try:
            (cursor.begin if on else cursor.end)(self.master)
        except tk.TclError:
            pass  # the window is gone

    # -- closing -----------------------------------------------------------------------

    def _master_destroyed(self, event: Any) -> None:
        if event.widget is self.master:
            if self._busy:  # the other windows live on and need their cursors back
                self._dispatcher.post(cursor.end, self._dispatcher.root)
            self._stop_for_good()
            self._dispatcher.remove_close_hook(self._app_closing)

    def _stop_for_good(self) -> None:
        self._closed = True
        self._busy = False
        self._waiting.clear()
        if self._run is not None:
            self._run.detached = True
            self._run.token.cancel()

    def _app_closing(self) -> None:
        self._stop_for_good()
        thread = self._thread
        if self.wait_on_exit and thread is not None and thread is not threading.current_thread():
            started = self._dispatcher.closing_since or time.monotonic()
            # One deadline for every task: several stuck tasks wait together, not one after another.
            thread.join(max(0.0, started + self.exit_wait - time.monotonic()))

