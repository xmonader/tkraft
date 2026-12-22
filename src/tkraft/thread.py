"""Hand work to the Tk thread, and stop work that runs somewhere else. Standard library only.

Tk may be touched from one thread only: the thread that created the root window. Everything in
TKRad that has to reach Tk from another thread (background tasks, the log viewer, folder
watchers, scheduled runs) goes through one ``Dispatcher`` per application, so there is a single
place where ordering, errors and shutdown are decided.

The rules, which every caller can rely on:

- ``post(fn)`` and ``post_latest(key, fn)`` queue ``fn`` for the Tk thread and return at once. They
  never block and never touch Tk, so they cannot deadlock. They return False and drop the work when
  the application is closing.
- ``call(fn)`` queues ``fn`` and waits for its result. It raises ``UiClosed`` when the application
  closes before the work ran, so a worker blocked in ``call`` is always released when the last
  window goes away. Called on the Tk thread it runs ``fn`` at once.
- The Tk thread runs queued work every ``TICK_MS`` milliseconds, for at most ``BATCH_SECONDS`` at a
  time, so a flood of posts cannot freeze the window. ``post_latest`` replaces work that has not
  run yet under the same key, which is how a worker can report progress a thousand times a second.
- Work runs in the order it was posted, one item after the other, also when an item calls ``update()``.
  An item that opens a modal window (one with a grab) does not hold up the rest: later items run while
  that window is open, up to ``MAX_NESTED`` levels deep.
- An exception in posted work goes to ``root.report_callback_exception``, the same path as an
  exception in a button handler.
"""

from __future__ import annotations

import collections
import sys
import threading
import time
import traceback
from collections.abc import Callable
from typing import Any

TICK_MS = 20
BATCH_SECONDS = 0.008
CALL_POLL_SECONDS = 0.05
MAX_NESTED = 10  # handlers that run an event loop inside each other; more would exhaust the stack

NOT_TK_THREAD_MESSAGE = (
    "Dispatcher.of() was first called on thread {name!r}, which is not the main thread, so TKRad cannot tell "
    "that it is the Tk thread. Create the window and call Dispatcher.of(widget) on the Tk thread before any "
    "worker starts. If the window really lives on another thread, call Dispatcher.claim(root) on that thread."
)


class UiClosed(RuntimeError):
    """The window or the application the work was meant for is gone."""


class Cancelled(Exception):
    """Raised inside a worker by ``check`` or ``sleep`` once it was asked to stop."""


class CancelToken:
    """A flag a worker checks to find out that it should stop (cooperative cancellation)."""

    def __init__(self) -> None:
        self._event = threading.Event()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()

    def check(self) -> None:
        """Raise ``Cancelled`` when a stop was requested; call it between steps of the work."""
        if self._event.is_set():
            raise Cancelled()

    def wait(self, timeout: float | None = None) -> bool:
        """Block up to ``timeout`` seconds; True as soon as a stop was requested."""
        return self._event.wait(timeout)

    def sleep(self, seconds: float) -> None:
        """Sleep, but wake at once (raising ``Cancelled``) when a stop is requested."""
        if self._event.wait(seconds):
            raise Cancelled()


class _Item:
    __slots__ = ("fn", "args", "kwargs", "key", "done", "result", "error", "abandoned")

    def __init__(self, fn: Callable[..., Any], args: tuple, kwargs: dict, key: Any = None, wait: bool = False) -> None:
        self.fn, self.args, self.kwargs, self.key = fn, args, kwargs, key
        self.done = threading.Event() if wait else None
        self.result: Any = None
        self.error: BaseException | None = None
        self.abandoned = False


class Dispatcher:
    """The queue between worker threads and the Tk thread of one application."""

    def __init__(self, root: Any, tick_ms: int = TICK_MS) -> None:
        self.root = root
        self.tick_ms = tick_ms
        self._thread = threading.get_ident()
        self._lock = threading.Lock()
        self._items: collections.deque[_Item] = collections.deque()
        self._keyed: dict[Any, _Item] = {}
        self._closed = False
        self.closing_since: float | None = None  # when close() began; tasks share one exit deadline
        self._after: str | None = None
        self._depth = 0  # ticks that are running now, one inside the other
        self._grab = ""  # the window that had the grab when the innermost of them began
        self._close_hooks: list[Callable[[], None]] = []
        root.bind("<Destroy>", self._destroyed, add="+")
        self._schedule(self.tick_ms)

    @staticmethod
    def of(widget: Any) -> Dispatcher:
        """The dispatcher of the widget's application, made on first use.

        The first call must come from the Tk thread. A worker cannot be told apart from the Tk thread
        by looking at the call, so a first call from any thread but the main one raises RuntimeError
        (a window run on another thread says so with ``claim``).
        """
        root = widget._root()
        found = getattr(root, "_tkrad_dispatcher", None)
        if found is None:
            current = threading.current_thread()
            if current is not threading.main_thread():
                raise RuntimeError(NOT_TK_THREAD_MESSAGE.format(name=current.name))
            found = Dispatcher(root)
            root._tkrad_dispatcher = found
        return found

    @staticmethod
    def claim(root: Any) -> Dispatcher:
        """Make the dispatcher of a window that runs on a thread other than the main thread.

        Call it on the thread that owns the window (the one that created it and runs its loop), once,
        before any worker starts. It is the only way a non-main thread can become the Tk thread.
        """
        found = getattr(root, "_tkrad_dispatcher", None)
        if found is None:
            found = Dispatcher(root._root())
            root._root()._tkrad_dispatcher = found
        elif not found.on_ui_thread():
            raise RuntimeError("Dispatcher.claim() was called on a thread that is not the one that owns the window")
        return found

    @property
    def closed(self) -> bool:
        return self._closed

    def _ui_thread_alive(self) -> bool:
        return any(thread.ident == self._thread and thread.is_alive() for thread in threading.enumerate())

    def on_ui_thread(self) -> bool:
        return threading.get_ident() == self._thread

    # -- handing work over -------------------------------------------------------------

    def post(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> bool:
        """Run ``fn`` on the Tk thread soon. Never blocks; False when the application is closing."""
        with self._lock:
            if self._closed:
                return False
            self._items.append(_Item(fn, args, kwargs))
        return True

    def post_latest(self, key: Any, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> bool:
        """Like ``post``, but work under the same ``key`` that has not run yet is replaced by this."""
        with self._lock:
            if self._closed:
                return False
            waiting = self._keyed.get(key)
            if waiting is not None:
                waiting.fn, waiting.args, waiting.kwargs = fn, args, kwargs
                return True
            item = _Item(fn, args, kwargs, key=key)
            self._keyed[key] = item
            self._items.append(item)
        return True

    def call(self, fn: Callable[..., Any], *args: Any, timeout: float | None = None, **kwargs: Any) -> Any:
        """Run ``fn`` on the Tk thread and return its result (or raise what it raised).

        Raises ``UiClosed`` if the application closes first and ``TimeoutError`` after ``timeout``
        seconds; in both cases ``fn`` does not run later.
        """
        if self._closed:
            raise UiClosed("the application is closing")
        if self.on_ui_thread():
            return fn(*args, **kwargs)
        item = _Item(fn, args, kwargs, wait=True)
        with self._lock:
            if self._closed:
                raise UiClosed("the application is closing")
            self._items.append(item)
        deadline = None if timeout is None else time.monotonic() + timeout
        assert item.done is not None
        while not item.done.wait(CALL_POLL_SECONDS):
            if self._closed or not self._ui_thread_alive():
                # The window was destroyed, or the thread that runs Tk has ended (its loop was left
                # with quit() and the program is finishing): nobody will ever run this call.
                item.abandoned = True
                raise UiClosed("the application is closing")
            if deadline is not None and time.monotonic() >= deadline:
                item.abandoned = True
                raise TimeoutError(f"the Tk thread did not run the call within {timeout} s")
        if item.error is not None:
            raise item.error
        return item.result

    def on_close(self, hook: Callable[[], None]) -> None:
        """Run ``hook`` on the Tk thread when the application closes, after new work is refused."""
        self._close_hooks.append(hook)

    def remove_close_hook(self, hook: Callable[[], None]) -> None:
        if hook in self._close_hooks:
            self._close_hooks.remove(hook)

    # -- the Tk side -------------------------------------------------------------------

    def pump(self) -> int:
        """Run queued work now (Tk thread only); returns how many items ran."""
        started = time.monotonic()
        count = 0
        while True:
            with self._lock:
                if not self._items:
                    break
                item = self._items.popleft()
                if item.key is not None and self._keyed.get(item.key) is item:
                    del self._keyed[item.key]
            if item.abandoned:
                continue
            self._run(item)
            count += 1
            if time.monotonic() - started > BATCH_SECONDS:
                break
        return count

    def _run(self, item: _Item) -> None:
        try:
            item.result = item.fn(*item.args, **item.kwargs)
        except BaseException as error:  # noqa: BLE001 - handed to the caller or reported below
            if item.done is not None:
                item.error = error
            elif isinstance(error, Exception):
                self.report(*sys.exc_info())
            else:
                raise
        finally:
            if item.done is not None:
                item.done.set()

    def report(self, kind: type[BaseException], error: BaseException, trace: Any) -> None:
        """Send an exception to the application's one error path (Tk's report_callback_exception)."""
        try:
            self.root.report_callback_exception(kind, error, trace)
        except Exception:  # noqa: BLE001 - the error path itself failed: the last resort is stderr
            traceback.print_exception(kind, error, trace)

    def _schedule(self, delay: int) -> None:
        try:
            self._after = self.root.after(delay, self._tick)
        except Exception:  # noqa: BLE001 - the root is already gone
            self._after = None
            self.close()

    def _tick(self) -> None:
        self._after = None
        if self._closed:
            return
        # The next tick is set first, so that a dialog opened by an item keeps the queue moving.
        self._schedule(self.tick_ms)
        grab = str(self.root.tk.call("grab", "current"))
        if self._depth and (self._depth >= MAX_NESTED or grab in ("", self._grab)):
            return  # an item is only updating the window: the next one waits until it ends
        outer, self._grab = self._grab, grab
        self._depth += 1
        try:
            self.pump()
        finally:
            self._depth -= 1
            self._grab = outer
            if self._items and not self._closed:
                self._hurry()

    def _hurry(self) -> None:
        """Move the next tick forward: more work is waiting."""
        if self._after is not None:
            try:
                self.root.after_cancel(self._after)
            except Exception:  # noqa: BLE001 - the root is going away; _schedule finds out
                pass
        self._schedule(1)

    def _destroyed(self, event: Any) -> None:
        if event.widget is self.root:
            self.close()

    def close(self) -> None:
        """Refuse new work, release every worker blocked in ``call``, then run the close hooks."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self.closing_since = time.monotonic()
            pending = list(self._items)
            self._items.clear()
            self._keyed.clear()
        for item in pending:
            if item.done is not None:
                item.error = UiClosed("the application is closing")
                item.done.set()
        if self._after is not None:
            try:
                self.root.after_cancel(self._after)
            except Exception:  # noqa: BLE001 - nothing left to cancel
                pass
            self._after = None
        for hook in list(self._close_hooks):  # a hook may remove itself
            try:
                hook()
            except Exception:  # noqa: BLE001 - one failing hook must not stop the others
                traceback.print_exc()
