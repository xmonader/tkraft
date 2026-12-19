"""Debounce and throttle for event handlers. Standard library only.

``debounce(widget, 300, handler)`` runs ``handler`` once, 300 ms after the last call, with the
arguments of that last call. ``throttle(widget, 100, handler)`` runs it at once, then at most once
every 100 ms, and a call that arrives inside the window runs at the end of it with the newest
arguments. Both stop for good when ``widget`` is destroyed: a pending run is cancelled and later
calls do nothing. The wrapper takes whatever the event passes (a Tk event, a scale value), so it
can be bound with ``widget.bind`` or set as a ``command``. A handler's ``"break"`` result has no
effect on a debounced run, because the event is long over when it runs.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any


class _Limiter:
    def __init__(self, widget: Any, milliseconds: int, handler: Callable[..., Any]) -> None:
        if not isinstance(milliseconds, int) or isinstance(milliseconds, bool) or milliseconds < 1:
            raise ValueError(f"the interval must be a whole number of milliseconds, at least 1: {milliseconds!r}")
        self.widget = widget
        self.milliseconds = milliseconds
        self.handler = handler
        self.latest: tuple[tuple, dict] | None = None
        self.job: str | None = None
        self.dead = False
        widget.bind("<Destroy>", self._destroyed, add="+")

    def _destroyed(self, event: Any) -> None:
        if event.widget is self.widget:
            self.cancel()
            self.dead = True

    def cancel(self) -> None:
        """Drop a run that is waiting."""
        if self.job is not None:
            try:
                self.widget.after_cancel(self.job)
            except Exception:  # noqa: BLE001 - the interpreter may already be gone
                pass
            self.job = None
        self.latest = None

    def _fire(self) -> None:
        self.job = None
        pending, self.latest = self.latest, None
        if pending is not None and not self.dead:
            self.handler(*pending[0], **pending[1])


class _Debounced(_Limiter):
    def __call__(self, *args: Any, **kwargs: Any) -> None:
        if self.dead:
            return
        if self.job is not None:
            self.widget.after_cancel(self.job)
        self.latest = (args, kwargs)
        self.job = self.widget.after(self.milliseconds, self._fire)


class _Throttled(_Limiter):
    def __init__(self, widget: Any, milliseconds: int, handler: Callable[..., Any], clock: Callable[[], float]) -> None:
        super().__init__(widget, milliseconds, handler)
        self.clock = clock
        self.last: float | None = None

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        if self.dead:
            return None
        now = self.clock()
        window = self.milliseconds / 1000
        if self.job is None and (self.last is None or now - self.last >= window):
            self.last = now
            return self.handler(*args, **kwargs)
        self.latest = (args, kwargs)
        if self.job is None:
            elapsed = 0.0 if self.last is None else now - self.last
            remaining = max(1, round((window - elapsed) * 1000))
            self.job = self.widget.after(remaining, self._fire)
        return None

    def _fire(self) -> None:
        self.last = self.clock()
        super()._fire()


def debounce(widget: Any, milliseconds: int, handler: Callable[..., Any]) -> Callable[..., None]:
    """Run ``handler`` once ``milliseconds`` after the last call, with the last call's arguments."""
    return _Debounced(widget, milliseconds, handler)


def throttle(
    widget: Any, milliseconds: int, handler: Callable[..., Any], clock: Callable[[], float] = time.monotonic
) -> Callable[..., Any]:
    """Run ``handler`` at once, then at most every ``milliseconds``, ending with the newest call."""
    return _Throttled(widget, milliseconds, handler, clock)
