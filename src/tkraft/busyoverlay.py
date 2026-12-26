"""A cover over one widget while work runs (standard library only).

    overlay = BusyOverlay(grid, message="Loading orders")
    overlay.show()                      # the grid takes no mouse and no keyboard from now on
    ...
    overlay.hide()

    with overlay:                       # the same, and hidden again when the work fails
        ...

Blocking starts in ``show()``. The cover itself appears ``delay`` milliseconds later, so that quick work does not flash.
Until then ``tk busy`` holds an invisible window over the widget, and after that the cover takes its place: a solid panel
(Tk has no transparency) with a spinner, an optional message, an optional progress bar and an optional cancel button.
Tab passes over the covered widget, and focus that code puts into it is moved on. The rest of the window keeps working.

The work has to leave the Tk event loop running, in a thread or a ``tasks.BackgroundTask`` for example: work that blocks
the loop keeps the cover from being drawn.

The keyboard moves only when it is in the covered widget's window. While another window has it, a dialog for example,
showing and hiding change only where the keyboard goes when that window gets it back. Raising the covered widget leaves
the cover on top.

Every ``show()`` needs its ``hide()``. The cover goes with the last one.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import ctl as ctl
from . import look as look
from . import press as press
from .feedback import ProgressBar
from .indicators import BusySpinner

Handler = Callable[["BusyOverlay"], Any]
_ACTIVE = "_tkraft_busy"  # on a toplevel: the overlays that block parts of it now
_COVERS = "_tkraft_covers"  # on a toplevel: the paths of the overlays that have blocked a part of it
_OWED = "_tkraft_owed"  # on a toplevel: the widget that gets the keyboard when the window does
_PAYING = "_tkraft_paying"  # on a toplevel: the binding that gives it
STACK_MS = 100  # between two looks at whether the cover is still above the covered widget


def _within(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(".") + ".")


def _blocked(top: tk.Misc, path: str) -> bool:
    return any(overlay._covers(path) for overlay in top.__dict__.get(_ACTIVE, ()))


def _next_free(top: tk.Misc, path: str, backward: bool = False) -> str:
    """The next widget after ``path`` in the Tab order that nothing covers, or an empty string."""
    seen: set[str] = set()
    command = "tk_focusPrev" if backward else "tk_focusNext"
    while path not in seen:
        seen.add(path)
        path = str(top.tk.call(command, path))
        if not path or not _blocked(top, path):
            return path
    return ""


def _last_focus(top: tk.Misc) -> str:
    """The widget of the window that has the keyboard, or gets it when the window does."""
    return str(top.tk.call("focus", "-lastfor", str(top)))


def _give(top: tk.Misc, path: str) -> bool:
    """Move the keyboard to ``path`` unless another window has it now; the answer says whether it was done."""
    now = str(top.tk.call("focus"))
    if now and str(top.tk.call("winfo", "toplevel", now)) != str(top):
        return False
    top.tk.call("focus", path)
    return True


def _parked(top: tk.Misc, path: str) -> bool:
    """Whether ``path`` is where an overlay puts the keyboard: the window itself or a cover."""
    return path == str(top) or any(_within(path, cover) for cover in top.__dict__.get(_COVERS, ()))


def _park(top: tk.Misc) -> str:
    """Where the keyboard waits while a widget is covered: the newest cover on show, else the window itself."""
    for overlay in reversed(top.__dict__.get(_ACTIVE, ())):
        if overlay.winfo_manager():
            overlay.update_idletasks()  # focus goes only to a widget that is on show
            return str(overlay)
    return str(top)


def _owe(top: tk.Misc, back: str) -> None:
    """Another window has the keyboard: give it to ``back`` when this one gets it again."""
    top.__dict__[_OWED] = back
    if _PAYING in top.__dict__:
        return

    def pay(_event: tk.Event) -> None:
        look.unbind(top, "<FocusIn>", top.__dict__.pop(_PAYING))
        owed = top.__dict__.pop(_OWED, "")
        if owed and _parked(top, _last_focus(top)) and int(top.tk.call("winfo", "exists", owed)):
            _give(top, owed)

    top.__dict__[_PAYING] = top.bind("<FocusIn>", pay, add="+")


class BusyOverlay(tk.Frame):
    """A cover over ``target`` while work runs. See the module text.

    ``on_cancel(overlay)`` adds a cancel button (Escape does the same while the cover has the keyboard). It only asks:
    the cover stays until ``hide()``. ``progress`` from 0 to 100 adds a bar, None leaves the spinner alone."""

    def __init__(self, target: tk.Misc, message: str = "", on_cancel: Handler | None = None, cancel_text: str = "Cancel",
                 delay: int = 200, progress: float | None = None) -> None:
        self.delay = ctl.whole(delay, "delay", 0)
        press.handler(on_cancel, "on_cancel")
        progress = None if progress is None else ctl.number(progress, "progress")
        top = target.winfo_toplevel()
        super().__init__(target if target is top else target.master, borderwidth=0, takefocus=0, cursor="watch")
        self.target, self._top = target, top
        self.cancelled = False
        self._message = self._usual = str(message)
        self._progress = progress
        self._on_cancel = on_cancel
        self._count = 0
        self._job: str | None = None
        self._stacking: str | None = None
        self._holding = False  # tk busy holds the invisible window
        self._bound: list[tuple[str, str]] = []
        self._return_to = ""
        self._backward = False
        self._dead = False
        self.box = tk.Frame(self, borderwidth=0)
        self.box.place(relx=0.5, rely=0.5, anchor="center")
        self.spinner = BusySpinner(self.box, active=False)
        self.label = tk.Label(self.box, borderwidth=0, justify="center", font=look.font(self))
        self.bar = ProgressBar(self.box, value=progress or 0, show_text=True)
        self.button = press.Button(self.box, cancel_text, command=self.cancel)
        for part in (self, self.button):
            part.bind("<Escape>", lambda _event: self.cancel(), add="+")
        self.bind("<Configure>", lambda _event: self._fit(), add="+")
        self.bind("<Destroy>", lambda event: self._gone() if event.widget is self else None, add="+")
        self.bind("<Visibility>", lambda _event: self._raise_above(), add="+")  # at once where the system tells
        self._target_binding = target.bind("<Destroy>", self._target_destroyed, add="+")
        look.follow(self, self._restyle)
        self._restyle()

    # -- what the program sets ----------------------------------------------------------------

    @property
    def shown(self) -> bool:
        """Whether the widget is blocked now; the cover itself may still be waiting for ``delay``."""
        return self._count > 0

    @property
    def message(self) -> str:
        return self._message

    @message.setter
    def message(self, message: str) -> None:
        self._message = str(message)
        if not self._dead:
            self.label.configure(text=self._message)
            self._fit()

    @property
    def progress(self) -> float | None:
        return self._progress

    @progress.setter
    def progress(self, progress: float | None) -> None:
        progress = None if progress is None else ctl.number(progress, "progress")
        had, self._progress = self._progress is not None, progress
        if self._dead:
            return
        if progress is not None:
            self.bar.value = progress
        if had != (progress is not None):
            self._fit()

    @property
    def on_cancel(self) -> Handler | None:
        return self._on_cancel

    @on_cancel.setter
    def on_cancel(self, handler: Handler | None) -> None:
        self._on_cancel = press.handler(handler, "on_cancel")
        if not self._dead:
            self._fit()

    # -- showing and hiding -------------------------------------------------------------------

    def show(self, message: str | None = None, progress: float | None = None) -> None:
        """Block the widget, and count one more user of the cover. A ``message`` or ``progress`` given here replaces
        the present one. Does nothing once the widget is gone."""
        if progress is not None:
            self.progress = progress
        if message is not None:
            self.message = message
        if self._dead:
            return
        self._count += 1
        if self._count > 1:
            return
        self.cancelled = False
        self.button.configure(state="normal")
        self._block()
        if self.delay and self.tk.call("tk", "windowingsystem") != "aqua":  # where tk busy blocks nothing
            self._hold()
            self._job = look.later(self, self._appear, self.delay)
        else:
            self._appear()

    def hide(self) -> None:
        """Take one user away. The last one removes the cover and gives the focus back."""
        if self._dead or not self._count:
            return
        self._count -= 1
        if not self._count:
            self._end()
            self._message = self._usual
            self.label.configure(text=self._message)
            self._progress = None

    def cancel(self) -> None:
        """What the cancel button does: call ``on_cancel`` once and set ``cancelled``. The cover stays."""
        if self._count and not self.cancelled and self._on_cancel is not None:
            self.cancelled = True
            self.button.configure(state="disabled")
            self._on_cancel(self)

    def __enter__(self) -> BusyOverlay:
        self.show()
        return self

    def __exit__(self, *_exception: object) -> None:
        self.hide()

    # -- blocking -----------------------------------------------------------------------------

    def _covers(self, path: str) -> bool:
        """Whether the widget at ``path`` is one that this overlay keeps the user from."""
        if path == str(self._top) or not _within(path, str(self.target)) or _within(path, str(self)):
            return False
        try:  # a window of its own, such as a dialog that the covered widget opened, is not covered
            return str(self.tk.call("winfo", "toplevel", path)) == str(self._top)
        except tk.TclError:
            return False

    def _block(self) -> None:
        self._top.__dict__.setdefault(_ACTIVE, []).append(self)
        self._top.__dict__.setdefault(_COVERS, set()).add(str(self))
        for sequence, handler in (("<<NextWindow>>", lambda event: self._traverse(event, False)),
                                  ("<<PrevWindow>>", lambda event: self._traverse(event, True)),
                                  ("<FocusIn>", lambda _event: self._guard())):
            self._bound.append((sequence, self._top.bind(sequence, handler, add="+")))
        current = _last_focus(self._top)
        if _parked(self._top, current):  # the window, or another cover: that one knows where the keyboard was
            self._return_to = self._top.__dict__.pop(_OWED, "")  # not given back yet: this cover does it
        elif self._covers(current):
            self._return_to = current
            _give(self._top, str(self._top))  # the cover may not be on show yet, and only a shown widget takes focus

    def _traverse(self, event: tk.Event, backward: bool) -> str:
        self._backward = backward
        found = _next_free(self._top, str(event.widget), backward)
        if found:
            self.tk.call("tk::TabToWindow", found)
        return "break"

    def _guard(self) -> None:
        """Move on a focus that code, or a traversal of its own, put into the covered widget, and one that the window
        brought back with it."""
        current = _last_focus(self._top)
        active = self._top.__dict__.get(_ACTIVE, ())
        hidden = _parked(self._top, current) and current != str(self._top) and not int(self.tk.call("winfo", "ismapped", current))
        if hidden or any(overlay._return_to == current and overlay._covers(current) for overlay in active):
            _give(self._top, _park(self._top))
        elif self._covers(current):
            _give(self._top, _next_free(self._top, current, self._backward) or str(self._top))

    def _hold(self) -> None:
        if not int(self.tk.call("tk", "busy", "status", str(self.target))):  # one that the program holds is left to it
            self.tk.call("tk", "busy", "hold", str(self.target))
            self._holding = True

    def _release_hold(self) -> None:
        if self._holding:
            self._holding = False
            if look.alive(self.target):
                self.tk.call("tk", "busy", "forget", str(self.target))

    def _appear(self) -> None:
        self._job = None
        self._release_hold()  # Tk keeps raising its window, which would end up over the cancel button
        self.place(in_=self.target, x=0, y=0, relwidth=1, relheight=1, bordermode="outside")
        tk.Misc.lift(self)
        self.spinner.start()
        self._fit()
        self._stay_above()
        if self._return_to and _last_focus(self._top) == str(self._top):
            self.update_idletasks()  # focus goes only to a widget that is on show
            _give(self._top, str(self))

    def _stay_above(self) -> None:
        self._raise_above()
        self._stacking = look.later(self, self._stay_above, STACK_MS)

    def _raise_above(self) -> None:
        """Put the cover over the covered widget again when the program has raised that one."""
        if not self._count or self.target is self._top or not self.winfo_manager():
            return
        order = [str(child) for child in self.tk.splitlist(self.tk.call("winfo", "children", str(self.master)))]
        if order.index(str(self)) < order.index(str(self.target)):
            tk.Misc.lift(self, self.target)

    def _end(self) -> None:
        for job in (self._job, self._stacking):
            if job is not None:
                look.cancel_later(self, job)
        self._job = self._stacking = None
        current, back = _last_focus(self._top), self._return_to
        self._return_to = ""
        active = self._top.__dict__.get(_ACTIVE, [])
        if self in active:
            active.remove(self)
        for sequence, identifier in self._bound:
            look.unbind(self._top, sequence, identifier)
        self._bound = []
        self._release_hold()
        self.spinner.stop()
        self.place_forget()
        # Only a focus that is still where an overlay put it is moved: the user may have gone elsewhere.
        if not _parked(self._top, current):
            return
        for other in active:
            if back and other._covers(back):  # another cover still lies over it: that one gives it back
                other._return_to = other._return_to or back
                back = ""
                break
        if back and int(self.tk.call("winfo", "exists", back)):
            if not _give(self._top, back):
                _owe(self._top, back)
        elif _within(current, str(self)):
            _give(self._top, _park(self._top))  # not left on a cover that is gone

    def _target_destroyed(self, event: tk.Event) -> None:
        if str(event.widget) == str(self.target):  # a window also hears of its children going
            self._gone()
            look.later(self, self.destroy)

    def _gone(self) -> None:
        if self._dead:
            return
        self._dead = True
        try:
            if self._count:
                self._count = 0
                self._end()
        except tk.TclError:
            pass  # the application is closing: there is nothing left to unblock

    # -- drawing ------------------------------------------------------------------------------

    def _restyle(self) -> None:
        palette = look.colours(self)
        fill = look.ground(self, palette)  # where the spinner and the bar are made to be seen
        self.configure(background=fill)
        self.box.configure(background=fill)
        self.label.configure(background=fill, foreground=palette["text"], text=self._message)
        for part in (self.spinner, self.bar, self.button):
            part.invalidate()

    def _fit(self) -> None:
        """Stack what there is to show. A widget too low for all of it loses the spinner first, then the message, then
        the bar: the cancel button stays."""
        width, height = self.winfo_width(), self.winfo_height()
        room = max(look.px(self, 40), width - look.px(self, 32))
        self.label.configure(wraplength=room)
        self.bar.configure(width=min(room, look.px(self, 240)))
        parts = [part for part, wanted in ((self.spinner, True), (self.label, bool(self._message)),
                                           (self.bar, self._progress is not None), (self.button, self._on_cancel is not None)) if wanted]
        gap = look.px(self, 10)
        keep = list(parts)
        if height > 1:
            while len(keep) > 1 and sum(part.winfo_reqheight() + gap for part in keep) > height:
                keep.pop(0)
        for part in (self.spinner, self.label, self.bar, self.button):
            part.pack_forget()
        for number, part in enumerate(keep):
            part.pack(side="top", pady=(gap if number else 0, 0))


__all__ = ["BusyOverlay"]
