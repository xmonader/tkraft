"""UndoManager: undo and redo for your own program. Standard library only.

    self.undo = undo.UndoManager(self, limit=100, merge_ms=1000)
    self.undo.undo_action = self.edit_undo        # an Action: its enabled state and text follow the stacks
    self.undo.record("Move item", undo=lambda: put_back(), redo=lambda: move())   # something already done
    self.undo.execute("Delete row", do=delete_row, undo=restore_row)              # do it now and record it
    with self.undo.group("Paste 3 rows"): ...      # everything inside is one step
    self.undo.attach(self.entry1)                   # typing in an Entry or Text becomes steps (merged)

A step is a pair of functions. ``undo()`` runs the last step's undo and moves it to the redo stack; a new
step clears the redo stack; the oldest steps are dropped beyond ``limit``. Steps made with the same
``merge_key`` within ``merge_ms`` of each other become one (typing "hello" is one step, not five): the
first undo and the latest redo are kept. Changes made while a step is being undone or redone are not
recorded, so a handler that records changes cannot record its own undo. A step whose undo or redo raises
is removed, the error goes to the normal error path, and the rest of the stacks stay usable.

Ctrl+Z, Ctrl+Y and Ctrl+Shift+Z (Command on macOS) work in the whole window, except while a Text that has
Tk's own undo switched on has the focus. ``attach`` switches the native undo of a Text off, so the two
never both run. ``changed`` fires whenever the stacks change; ``undo_action`` and ``redo_action`` are
kept enabled or disabled, and their text reads "Undo <step>" and "Redo <step>". ``watch`` tells more than one listener
about changes, ``history`` lists the steps, and ``mark_saved`` notes the step the program last saved. Tk thread only.
"""

from __future__ import annotations

import contextlib
import os
import sys
import time
import tkinter as tk
from collections.abc import Callable, Iterator
from typing import Any

Handler = Callable[..., Any]
_NOTHING = object()  # the saved state is the one before the oldest step


class Step:
    """One undoable change."""

    __slots__ = ("name", "undo", "redo", "merge_key", "stamp")

    def __init__(self, name: str, undo: Callable[[], Any], redo: Callable[[], Any], merge_key: Any = None, stamp: float = 0.0) -> None:
        self.name, self.undo, self.redo, self.merge_key, self.stamp = name, undo, redo, merge_key, stamp


class UndoManager:
    """See the module text."""

    changed: Handler | None = None  # (manager)

    def __init__(self, master: tk.Misc, name: str = "", limit: int = 100, merge_ms: int = 1000, bind_keys: bool = True,
                 undo_action: Any = "", redo_action: Any = "", attach_to: Any = "",
                 clock: Callable[[], float] = time.monotonic) -> None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError(f"UndoManager limit must be a whole number from 1: {limit!r}")
        if isinstance(merge_ms, bool) or not isinstance(merge_ms, int) or merge_ms < 0:
            raise ValueError(f"UndoManager merge_ms must be 0 or more milliseconds: {merge_ms!r}")
        self.master, self.name = master, name
        self.limit, self.merge_ms, self.clock = limit, merge_ms, clock
        self._undo: list[Step] = []
        self._redo: list[Step] = []
        self._running = False
        self._group: list[Step] | None = None
        self._undo_action: Any = None
        self._redo_action: Any = None
        self._watched: dict[tk.Misc, str] = {}
        self._listeners: list[Handler] = []
        self._saved: Any = None  # the last step of the saved state, _NOTHING, or None when no state is marked
        if bind_keys:
            self._bind_keys()
        if not isinstance(undo_action, str):
            self.undo_action = undo_action
        if not isinstance(redo_action, str):
            self.redo_action = redo_action
        if attach_to and not isinstance(attach_to, str):
            self.attach(attach_to)

    # -- the stacks ---------------------------------------------------------------------

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def undo_name(self) -> str:
        return self._undo[-1].name if self._undo else ""

    @property
    def redo_name(self) -> str:
        return self._redo[-1].name if self._redo else ""

    def __len__(self) -> int:
        return len(self._undo)

    @property
    def history(self) -> tuple[str, ...]:
        """The names of the steps from the oldest to the newest. The first ``len(manager)`` are done, the rest undone."""
        return tuple(step.name for step in (*self._undo, *reversed(self._redo)))

    def mark_saved(self) -> None:
        """Note that the program's data is saved as it is now. Later changes are not merged into the last step."""
        if self._group:
            self._saved = None  # half of a group is saved: no position of the history is that state
        elif self._undo:
            self._saved = self._undo[-1]
            self._saved.merge_key = None  # a merge would change the step, and with it what "saved" means
        else:
            self._saved = _NOTHING
        self._changed()

    @property
    def saved(self) -> int | None:
        """How many steps are done in the saved state; None when nothing was marked or the state cannot be reached."""
        if self._saved is _NOTHING:
            return 0
        steps = (*self._undo, *reversed(self._redo))
        return next((number for number, step in enumerate(steps, 1) if step is self._saved), None)

    def watch(self, callback: Callable[[UndoManager], Any]) -> None:
        """Call ``callback(manager)`` after every change of the stacks, next to ``changed``."""
        if callback not in self._listeners:
            self._listeners.append(callback)

    def unwatch(self, callback: Callable[[UndoManager], Any]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def clear(self) -> None:
        if self.saved != len(self._undo):
            self._saved = None
        elif self._saved is not None:
            self._saved = _NOTHING
        self._undo.clear()
        self._redo.clear()
        self._changed()

    # -- recording ------------------------------------------------------------------------

    def record(self, name: str, undo: Callable[[], Any], redo: Callable[[], Any], merge_key: Any = None) -> None:
        """Remember a change that has already been made."""
        if self._running:
            return  # a change made by an undo or redo is not a new step
        step = Step(name, undo, redo, merge_key, self.clock())
        if self._group is not None:
            self._group.append(step)
            return
        self._push(step)

    def execute(self, name: str, do: Callable[[], Any], undo: Callable[[], Any], merge_key: Any = None) -> Any:
        """Make a change now and remember it (nothing is remembered when ``do`` raises)."""
        result = do()
        self.record(name, undo, do, merge_key)
        return result

    @contextlib.contextmanager
    def group(self, name: str) -> Iterator[None]:
        """Steps recorded inside the block become one step called ``name`` (a block that records nothing adds none)."""
        if self._group is not None:
            yield  # nested: the outer group takes everything
            return
        self._group = []
        try:
            yield
        finally:
            steps, self._group = self._group, None
            if steps:
                self._push(self._combine(name, steps))

    @staticmethod
    def _combine(name: str, steps: list[Step]) -> Step:
        def undo() -> None:
            for step in reversed(steps):
                step.undo()

        def redo() -> None:
            for step in steps:
                step.redo()

        return Step(name, undo, redo, None, steps[-1].stamp)

    def _push(self, step: Step) -> None:
        last = self._undo[-1] if self._undo else None
        if (last is not None and step.merge_key is not None and last.merge_key == step.merge_key
                and not self._redo and (step.stamp - last.stamp) * 1000 <= self.merge_ms):
            last.redo, last.stamp = step.redo, step.stamp  # one step: the first undo, the latest redo
        else:
            self._undo.append(step)
            if len(self._undo) > self.limit:
                dropped = len(self._undo) - self.limit
                if self._saved is self._undo[dropped - 1]:
                    self._saved = _NOTHING  # the state after it is now the oldest one there is
                elif self._saved is _NOTHING:
                    self._saved = None
                del self._undo[:dropped]
        self._redo.clear()
        self._changed()

    # -- undoing and redoing ----------------------------------------------------------------

    def undo(self) -> bool:
        """Undo the last step; False when there is nothing to undo."""
        return self._run(self._undo, self._redo, "undo")

    def redo(self) -> bool:
        return self._run(self._redo, self._undo, "redo")

    def _run(self, source: list[Step], target: list[Step], which: str) -> bool:
        if self._running or not source:
            return False
        step = source.pop()
        self._running = True
        try:
            getattr(step, which)()
        except Exception:  # noqa: BLE001 - the step is dropped, the error is reported, the rest stays usable
            self._running = False
            self._saved = None  # the step may have stopped half way: no position is known to be the saved state
            self._changed()
            self.master._root().report_callback_exception(*sys.exc_info())
            return False
        finally:
            self._running = False
        step.stamp = 0.0  # never merged into
        target.append(step)
        self._refresh_watched()
        self._changed()
        return True

    # -- the window -------------------------------------------------------------------------

    def _bind_keys(self) -> None:
        window = self.master.winfo_toplevel()
        keys = [("<Control-z>", self._key_undo), ("<Control-y>", self._key_redo), ("<Control-Z>", self._key_redo)]
        if sys.platform == "darwin":
            keys += [("<Command-z>", self._key_undo), ("<Command-Z>", self._key_redo)]
        for sequence, handler in keys:
            window.bind(sequence, handler, add="+")

    def _native_undo_owns(self, event: Any) -> bool:
        widget = getattr(event, "widget", None)
        if isinstance(widget, tk.Text) and widget not in self._watched:
            try:
                return bool(widget.cget("undo"))
            except tk.TclError:
                return False
        return False

    def _key_undo(self, event: Any) -> str | None:
        if self._native_undo_owns(event):
            return None
        self.undo()
        return "break"

    def _key_redo(self, event: Any) -> str | None:
        if self._native_undo_owns(event):
            return None
        self.redo()
        return "break"

    # -- the Edit menu ----------------------------------------------------------------------------

    @property
    def undo_action(self) -> Any:
        return self._undo_action

    @undo_action.setter
    def undo_action(self, action: Any) -> None:
        self._undo_action = self._link(action, self.undo)
        self._changed()

    @property
    def redo_action(self) -> Any:
        return self._redo_action

    @redo_action.setter
    def redo_action(self, action: Any) -> None:
        self._redo_action = self._link(action, self.redo)
        self._changed()

    @staticmethod
    def _link(action: Any, command: Callable[[], Any]) -> Any:
        if action is None or isinstance(action, str):
            return None
        if getattr(action, "command", None) is None:
            action.command = command  # the form may still give it a handler of its own
        return action

    def _changed(self) -> None:
        for action, word, name, can in ((self._undo_action, "Undo", self.undo_name, self.can_undo),
                                        (self._redo_action, "Redo", self.redo_name, self.can_redo)):
            if action is not None:
                action.enabled = can
                action.text = f"{word} {name.replace('&', '&&')}" if name else word  # a caption's single & underlines
        for listener in (self.changed, *self._listeners):
            if listener is None:
                continue
            try:
                listener(self)
            except Exception:  # noqa: BLE001
                self.master._root().report_callback_exception(*sys.exc_info())

    # -- typing in an Entry or a Text ---------------------------------------------------------------------

    @property
    def attach_to(self) -> Any:
        return next(iter(self._watched), None)

    @attach_to.setter
    def attach_to(self, widget: Any) -> None:
        if widget and not isinstance(widget, str):
            self.attach(widget)

    def attach(self, widget: tk.Misc, name: str = "Typing") -> None:
        """Record what is typed or pasted into an Entry, Spinbox, Combobox or Text as steps (merged)."""
        if widget in self._watched:
            return
        if isinstance(widget, tk.Text):
            widget.configure(undo=False)  # Tk's own undo would run next to ours
            widget.edit_modified(False)
            self._watched[widget] = self._read(widget)
            widget.bind("<<Modified>>", lambda _e, w=widget, n=name: self._text_modified(w, n), add="+")
        elif hasattr(widget, "get") and hasattr(widget, "delete") and hasattr(widget, "insert"):
            self._watched[widget] = self._read(widget)
            for sequence in ("<KeyRelease>", "<<Paste>>", "<<Cut>>", "<<Clear>>", "<ButtonRelease-2>"):
                widget.bind(sequence, lambda _e, w=widget, n=name: self._after_edit(w, n), add="+")
            widget.bind("<FocusOut>", lambda _e, w=widget, n=name: self._edited(w, n), add="+")
        else:
            raise TypeError(f"cannot track typing in a {type(widget).__name__}: use record() for it")
        widget.bind("<Destroy>", lambda e, w=widget: self._watched.pop(w, None) if e.widget is w else None, add="+")

    @staticmethod
    def _read(widget: Any) -> str:
        return widget.get("1.0", "end-1c") if isinstance(widget, tk.Text) else str(widget.get())

    @staticmethod
    def _write(widget: Any, value: str) -> None:
        if isinstance(widget, tk.Text) and (widget.image_names() or widget.window_names()):
            widget.delete("1.0", "end")  # ``_read`` leaves embedded objects out, so its offsets are not positions
            widget.insert("1.0", value)
        elif isinstance(widget, tk.Text):
            # Only the part that differs, so tags, marks and the view elsewhere stay as they are.
            old = UndoManager._read(widget)
            start = len(os.path.commonprefix((old, value)))
            tail = len(os.path.commonprefix((old[start:][::-1], value[start:][::-1])))
            first, last = f"1.0 + {start} chars", f"1.0 + {len(old) - tail} chars"
            widget.mark_set("insert", last)  # inserting there carries the cursor to the end of the new part
            widget.delete(first, last)
            widget.insert("insert", value[start:len(value) - tail])
            widget.see("insert")
        else:
            widget.delete(0, "end")
            widget.insert(0, value)

    def _refresh_watched(self) -> None:
        for widget in list(self._watched):
            try:
                self._watched[widget] = self._read(widget)
            except tk.TclError:
                self._watched.pop(widget, None)

    def _after_edit(self, widget: Any, name: str) -> None:
        widget.after_idle(lambda: self._edited(widget, name))

    def _text_modified(self, widget: tk.Text, name: str) -> None:
        if widget.edit_modified():
            widget.edit_modified(False)
            self._edited(widget, name)

    def sync(self, widget: tk.Misc, name: str = "Edit") -> None:
        """Record, as one step that is never merged, whatever code has just changed in a followed widget."""
        if widget in self._watched:
            if isinstance(widget, tk.Text):
                widget.edit_modified(False)  # the pending <<Modified>> must not record it a second time
            self._edited(widget, name, merge=False)

    def _edited(self, widget: Any, name: str, merge: bool = True) -> None:
        if self._running:
            return
        try:
            now = self._read(widget)
        except tk.TclError:
            return
        before = self._watched.get(widget, now)
        if now == before:
            return
        self._watched[widget] = now

        def apply(text: str) -> Callable[[], None]:
            return lambda: (self._write(widget, text), self._watched.__setitem__(widget, text))

        self.record(name, apply(before), apply(now), merge_key=("typing", id(widget)) if merge else None)


__all__ = ["Step", "UndoManager"]
