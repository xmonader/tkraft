"""async def event handlers: one asyncio loop per application, stepped by Tk's own loop.

The loop is made the first time something asynchronous starts, never before. It runs on the Tk
thread, in short slices between Tk events, so a coroutine may configure widgets directly and the
window never freezes while it awaits. Nothing here uses a thread.

    self.search.bind("<Return>", asyncs.wrap(self, self.on_search, overlap="restart"))

``wrap`` turns a handler into a callable Tk can call: when the handler is an ``async def`` it
becomes a task of the application loop. ``overlap`` says what happens when the handler is called
again while a run is still going:

- ``skip``: the new call is ignored (the default; a double click on Save runs it once)
- ``restart``: the running one is cancelled and the new call runs (a search as you type)
- ``queue``: the new call waits and runs when the earlier ones finished, in order
- ``allow``: every call runs at once

An exception goes to the application's error path (``report_callback_exception``) with its
traceback. Tasks of a form are cancelled when the form closes, so a coroutine is never resumed
into a window that is gone; the ``finally`` blocks of a cancelled task run. A ``TclError`` raised
because the widget of the event was destroyed during an ``await`` is ignored, since the user closed
it on purpose; use ``alive(widget)`` to check before touching a widget after an await.
"""

from __future__ import annotations

import asyncio
import inspect
import threading
import time
import tkinter as tk
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

OVERLAPS = ("skip", "restart", "queue", "allow")
SLICE_SECONDS = 0.003
MAX_HOPS = 16
BUSY_MS = 4
IDLE_MS = 25
CLOSE_WAIT = 0.5


def alive(widget: Any) -> bool:
    """Whether the widget still exists (False after it or its application was destroyed)."""
    try:
        return bool(widget.winfo_exists())
    except (tk.TclError, AttributeError):
        return False


class Loop:
    """The asyncio loop of one application, advanced from Tk's event loop."""

    def __init__(self, root: Any) -> None:
        self.root = root
        self.loop = asyncio.new_event_loop()
        self.loop.set_exception_handler(self._loop_error)
        self._thread = threading.get_ident()
        self._tasks: set[asyncio.Task] = set()
        self._owned: dict[Any, set[asyncio.Task]] = {}
        self._quiet: dict[asyncio.Task, Callable[[], bool]] = {}
        self._after: str | None = None
        self._ticking = False
        self._closed = False
        self._close_later = False
        root.bind("<Destroy>", self._root_destroyed, add="+")
        self._schedule(0)

    @staticmethod
    def of(widget: Any) -> Loop:
        root = widget._root()
        found = getattr(root, "_tkrad_async", None)
        if found is None:
            found = Loop(root)
            root._tkrad_async = found
        return found

    # -- tasks -------------------------------------------------------------------------

    def spawn(
        self,
        coroutine: Coroutine[Any, Any, Any],
        owner: Any = None,
        quiet: Callable[[], bool] | None = None,
    ) -> asyncio.Task:
        """Run a coroutine as a task. ``owner`` (a widget) cancels it when destroyed; ``quiet`` says
        whether a TclError of the task is expected because a widget it used is gone."""
        if threading.get_ident() != self._thread:
            coroutine.close()
            raise RuntimeError(
                "async tasks start on the Tk thread: use run.ui(...) to call this from a worker thread"
            )
        if self._closed:
            coroutine.close()
            raise RuntimeError("the application is closing: no new async task can start")
        task = self.loop.create_task(coroutine)
        self._tasks.add(task)
        if quiet is not None:
            self._quiet[task] = quiet
        if owner is not None:
            first = owner not in self._owned
            self._owned.setdefault(owner, set()).add(task)
            if first:
                owner.bind("<Destroy>", lambda event, item=owner: self._owner_destroyed(event, item), add="+")
        task.add_done_callback(self._finished)
        self._schedule(0)
        return task

    def _finished(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        quiet = self._quiet.pop(task, None)
        for tasks in self._owned.values():
            tasks.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if error is None:
            return
        if isinstance(error, tk.TclError) and quiet is not None and quiet():
            return
        self._report(error)

    def _report(self, error: BaseException) -> None:
        try:
            self.root.report_callback_exception(type(error), error, error.__traceback__)
        except Exception:  # noqa: BLE001 - the error path itself failed
            import traceback

            traceback.print_exception(type(error), error, error.__traceback__)

    def _loop_error(self, loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        error = context.get("exception")
        if isinstance(error, Exception):
            self._report(error)
        else:
            loop.default_exception_handler(context)

    def _owner_destroyed(self, event: Any, owner: Any) -> None:
        if event.widget is not owner:
            return
        for task in tuple(self._owned.pop(owner, ())):
            task.cancel()

    # -- advancing the loop ----------------------------------------------------------

    def _schedule(self, delay: int) -> None:
        if self._closed:
            return
        if self._after is not None:
            if delay != 0:
                return
            try:
                self.root.after_cancel(self._after)
            except tk.TclError:
                pass
        try:
            self._after = self.root.after(delay, self._tick)
        except tk.TclError:
            self._after = None

    def _tick(self) -> None:
        self._after = None
        if self._closed:
            return
        if self._ticking:  # a coroutine ran a nested Tk loop: let the outer slice finish first
            self._schedule(BUSY_MS)
            return
        self._ticking = True
        try:
            end = time.monotonic() + SLICE_SECONDS
            for _ in range(MAX_HOPS):
                self.loop.call_soon(self.loop.stop)
                self.loop.run_forever()
                if time.monotonic() >= end:
                    break
        finally:
            self._ticking = False
        if self._close_later:
            self._finish_close()
        else:
            self._schedule(BUSY_MS if self._tasks else IDLE_MS)

    # -- closing ----------------------------------------------------------------------

    def _root_destroyed(self, event: Any) -> None:
        if event.widget is self.root:
            self.close()

    def close(self) -> None:
        """Cancel every task, let their cleanup run for a moment, and close the loop."""
        if self._closed:
            return
        self._closed = True
        if self._after is not None:
            try:
                self.root.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        for task in tuple(self._tasks):
            task.cancel()
        if self._ticking:  # destroyed from inside a coroutine: finish when the slice returns
            self._close_later = True
            return
        self._finish_close()

    def _finish_close(self) -> None:
        self._close_later = False
        pending = [task for task in self._tasks if not task.done()]
        try:
            if pending:
                self.loop.run_until_complete(asyncio.wait(pending, timeout=CLOSE_WAIT))
            self.loop.run_until_complete(self.loop.shutdown_asyncgens())
        finally:
            self.loop.close()


def spawn(widget: Any, coroutine: Coroutine[Any, Any, Any], owner: Any = None) -> asyncio.Task:
    """Run a coroutine on the application loop of ``widget`` (cancelled when ``owner`` is destroyed)."""
    return Loop.of(widget).spawn(coroutine, owner)


def _as_coroutine(awaitable: Awaitable[Any]) -> Coroutine[Any, Any, Any]:
    if inspect.iscoroutine(awaitable):
        return awaitable

    async def wait() -> Any:
        return await awaitable

    return wait()


class AsyncHandler:
    """A handler Tk can call: a plain handler runs as it is, an async one runs on the application loop."""

    def __init__(self, owner: Any, handler: Callable[..., Any], overlap: str = "skip") -> None:
        if overlap not in OVERLAPS:
            raise ValueError(f"overlap must be one of {', '.join(OVERLAPS)}, not {overlap!r}")
        self.owner = owner
        self.handler = handler
        self.overlap = overlap
        self._tasks: set[asyncio.Task] = set()
        self._queue: deque[tuple[tuple, dict]] = deque()

    @property
    def running(self) -> bool:
        """Whether a run of the handler is still going (or waiting in the queue)."""
        return bool(self._tasks or self._queue)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        if self._tasks:
            if self.overlap == "skip":
                return None
            if self.overlap == "queue":
                self._queue.append((args, kwargs))
                return None
            if self.overlap == "restart":
                for task in tuple(self._tasks):
                    task.cancel()
        return self._start(args, kwargs)

    def _start(self, args: tuple, kwargs: dict) -> Any:
        result = self.handler(*args, **kwargs)
        if not inspect.isawaitable(result):
            return result
        task = Loop.of(self.owner).spawn(
            _as_coroutine(result), owner=self.owner, quiet=lambda: self._vanished(args)
        )
        self._tasks.add(task)
        task.add_done_callback(self._finished)
        return None

    def _vanished(self, args: tuple) -> bool:
        """Whether the form or the widget of the event is gone, so a TclError was to be expected."""
        if not alive(self.owner):
            return True
        return any(not alive(widget) for widget in (getattr(arg, "widget", None) for arg in args) if widget is not None)

    def _finished(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if self._queue and not self._tasks and alive(self.owner):
            args, kwargs = self._queue.popleft()
            try:
                self._start(args, kwargs)
            except Exception as error:  # noqa: BLE001 - reported like any handler failure
                Loop.of(self.owner)._report(error)


def wrap(owner: Any, handler: Callable[..., Any], overlap: str = "skip") -> AsyncHandler:
    """Make ``handler`` callable from Tk; an ``async def`` handler runs on the application loop."""
    return AsyncHandler(owner, handler, overlap)


def close_window(window: Any, handler: Callable[..., Any]) -> None:
    """Window close button: run the close handler, and close unless it returns False.

    A synchronous handler decides at once. An async one is awaited first and the window stays open
    meanwhile (a second click on the close button while it decides is ignored). The window is also
    kept when the handler raises, so a bug in it cannot make the window impossible to leave open
    or closed silently.
    """
    if getattr(window, "_tkrad_closing", False):
        return
    result = handler()
    if not inspect.isawaitable(result):
        _close_unless_false(window, result)
        return
    window._tkrad_closing = True
    task = Loop.of(window).spawn(_as_coroutine(result))
    task.add_done_callback(lambda finished: _decided(window, finished))


def _decided(window: Any, task: asyncio.Task) -> None:
    window._tkrad_closing = False
    if task.cancelled() or task.exception() is not None:
        return
    _close_unless_false(window, task.result())


def _close_unless_false(window: Any, answer: Any) -> None:
    if answer is not False and alive(window):
        window.destroy()
