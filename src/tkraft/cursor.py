"""Cursors: a busy cursor for the whole window while something runs. Standard library only.

    with cursor.busy(self):          # every widget of the application shows the watch cursor
        slow_work()                        # restored when the block ends, also after an error

``begin(widget)`` and ``end(widget)`` do the same without a block and nest: the cursors come back when
the last ``end`` has run. Each widget gets its own cursor back, so a text field keeps its I-beam.

``auto(widget, True)`` (the Application property ``busy_cursor = "handlers"``) shows the busy cursor
while a button, menu or other ``command`` handler of your own code runs, or a handler of a click or a
virtual event such as ``<<ListboxSelect>>``. Mouse motion, key presses, redraws and timer callbacks do
not count: they fire too often for a cursor change to make sense. A ``BackgroundTask`` with
``busy_cursor`` shows it from start to done, error or cancel.

Tk draws a changed cursor at the next flush, and a handler that blocks the event loop never lets it, so
``begin`` flushes pending drawing at once. Tk only, on the Tk thread only.
"""

from __future__ import annotations

import contextlib
import os
import tkinter as tk
from collections.abc import Iterator
from typing import Any

BUSY = "watch"
_TKINTER_DIR = os.path.dirname(tk.__file__)
_LIBRARY_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "")
# X event numbers (the %T of a binding) that fire too often to be worth a cursor change: key presses and
# releases, motion, enter and leave, focus, expose, visibility, destroy, map and unmap, configure, wheel.
_QUIET_EVENTS = {"2", "3", "6", "7", "8", "9", "10", "12", "15", "17", "18", "19", "22", "38"}
_TYPE_FIELD = 15  # position of %T in the arguments tkinter passes to a binding


class _State:
    def __init__(self) -> None:
        self.depth = 0
        self.saved: dict[tk.Misc, str] = {}


def _state(root: tk.Misc) -> _State:
    found = getattr(root, "_tkrad_busy", None)
    if found is None:
        found = root._tkrad_busy = _State()  # type: ignore[attr-defined]
    return found


def _everything(root: tk.Misc) -> Iterator[tk.Misc]:
    pending = [root]
    while pending:
        widget = pending.pop()
        yield widget
        try:
            pending.extend(widget.winfo_children())
        except tk.TclError:
            continue


def begin(widget: tk.Misc, cursor: str = BUSY) -> None:
    """Show ``cursor`` on every widget of the application until the matching ``end``."""
    root = widget._root()
    state = _state(root)
    if state.depth == 0:
        state.saved = {}
        for item in _everything(root):
            try:
                state.saved[item] = str(item.cget("cursor"))
                item.configure(cursor=cursor)
            except tk.TclError:
                continue  # a widget without a cursor option, or one that just went away
        try:
            root.update_idletasks()
        except tk.TclError:
            pass
    state.depth += 1


def end(widget: tk.Misc) -> None:
    """Undo one ``begin``; the original cursors return after the last one."""
    root = widget._root()
    state = _state(root)
    if state.depth == 0:
        return
    state.depth -= 1
    if state.depth:
        return
    saved, state.saved = state.saved, {}
    for item, cursor in saved.items():
        try:
            item.configure(cursor=cursor)
        except tk.TclError:
            continue  # destroyed while busy
    try:
        root.update_idletasks()
    except tk.TclError:
        pass


def is_busy(widget: tk.Misc) -> bool:
    return _state(widget._root()).depth > 0


@contextlib.contextmanager
def busy(widget: tk.Misc, cursor: str = BUSY) -> Iterator[None]:
    begin(widget, cursor)
    try:
        yield
    finally:
        end(widget)


# -- the automatic busy cursor ------------------------------------------------------------------

_roots: set[int] = set()


def _is_user_callback(func: Any) -> bool:
    """Whether ``func`` was written by the program's author (not by tkinter or by this library)."""
    code = getattr(getattr(func, "__func__", func), "__code__", None)
    if code is None:
        return False
    path = code.co_filename
    return not (path.startswith((_TKINTER_DIR, _LIBRARY_DIR)) or "<frozen" in path)


def _wanted(wrapper: Any, args: tuple) -> bool:
    if not _is_user_callback(wrapper.func):
        return False
    if wrapper.subst is None:
        return True  # a command= callback
    return not (len(args) > _TYPE_FIELD and str(args[_TYPE_FIELD]) in _QUIET_EVENTS)


_original_call = tk.CallWrapper.__call__


def _patched_call(self: Any, *args: Any) -> Any:
    if not _roots:
        return _original_call(self, *args)
    try:
        widget = self.widget
        wanted = id(widget._root()) in _roots and _wanted(self, args)
    except (tk.TclError, AttributeError):
        wanted = False
    if not wanted:
        return _original_call(self, *args)
    begin(widget)
    try:
        return _original_call(self, *args)
    finally:
        end(widget)


# Tk binds a callback to the wrapper method that exists when the widget is made, so the patch must be
# in place before the program's widgets are: it is installed when this module is imported, and it does
# nothing for an application that did not call ``auto``.
if tk.CallWrapper.__call__ is not _patched_call:
    tk.CallWrapper.__call__ = _patched_call  # type: ignore[method-assign]


def auto(widget: tk.Misc, enabled: bool = True) -> None:
    """Turn the automatic busy cursor on or off for the widget's application."""
    root = widget._root()
    key = id(root)
    if enabled:
        _roots.add(key)
        root.bind("<Destroy>", lambda event: _roots.discard(key) if event.widget is root else None, add="+")
    else:
        _roots.discard(key)


__all__ = ["BUSY", "auto", "begin", "busy", "end", "is_busy"]
