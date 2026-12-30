"""UndoPanel: the history of an ``undo.UndoManager`` as a list to go back and forth in. Standard library only.

    history = undo.UndoManager(window)
    panel = UndoPanel(sidebar, history)
    panel.pack(fill="both", expand=True)

The first line is the state before the oldest step that is kept, then comes one line for each step. The steps up to the
current one, which has a tick, are done; the ones below it are undone and grey. A click on a line undoes or redoes
everything up to it. With the keyboard, Up, Down, Home, End, the Page keys and letters move the highlight without
changing anything, and Enter or Space goes to the highlighted line. After ``manager.mark_saved()`` the line of the saved
state says so. A step that raises is dropped by the manager; the jump stops there and the list shows what is left.

``value`` is the number of steps that are done. Setting it goes there, and ``on_change`` is called when it changes.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any

from . import choosers as choosers
from . import ctl as ctl
from . import fieldbox as fieldbox
from . import look as look
from . import overlay as overlay
from . import undo as undo

START = "Start"
SAVED = "saved"


class _Rows(fieldbox.RowList):
    """The lines: done ones in the text colour, undone ones grey, a tick at the current one."""

    def __init__(self, master: tk.Misc, **options: Any) -> None:
        self.position = 0
        self.saved: int | None = None
        super().__init__(master, **options)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        font, high, pad, inset = self.font(), self.row_height, self.px(10), self.px(1)
        note = self.font(factor=0.92)
        for row in range(self._top, min(len(self._rows), self._top + height // high + 1)):
            y = (row - self._top) * high
            done = row <= self.position
            chosen = row in self._chosen_rows and self.enabled
            fill = palette["accent_soft"] if chosen else palette["hover"] if row == self._hot else ""
            ink = self.ink(palette) if done else palette["text_disabled"]
            quiet = self.ink(palette, "text_muted")
            if chosen and look.solid(self):
                fill, ink = overlay.chosen(self, palette)
                quiet = ink
            if fill:
                self.round_rect(0, y + inset, width, y + high - inset, self.px(6), fill=fill)
            if chosen:
                self.ring(0, y + inset, width, y + high - inset, palette, self.px(6))
            right = width - pad
            if row == self.position:
                self.create_text(right, y + high / 2, text="\u2713", anchor="e", font=font, fill=ink, tags="current")
                right -= self.px(20)
            if row == self.saved:
                self.create_text(right, y + high / 2, text=SAVED, anchor="e", font=note, fill=quiet, tags="saved")
                right -= note.measure(SAVED) + pad
            text = ctl.fit_text(font, self._rows[row].replace("\n", " "), right - pad)
            self.create_text(pad, y + high / 2, text=text, anchor="w", font=font, fill=ink,
                             tags=("name", "done" if done else "undone"))


class UndoPanel(look.StateOption, look.Watchable, choosers._Panel):
    """The steps of an UndoManager as a list; choosing a line undoes or redoes up to it. See the module text."""

    def __init__(self, master: tk.Misc, manager: undo.UndoManager, state: str = "normal", outlined: bool = True,
                 width: int | None = None, height: int | None = None) -> None:
        if not isinstance(manager, undo.UndoManager):
            raise ValueError(f"manager must be an UndoManager, not {manager!r}")
        self._check_state(state)
        width = look.px(master, 240) if width is None else ctl.whole(width, "width", 1)
        height = look.px(master, 6 * fieldbox.ROW) if height is None else ctl.whole(height, "height", 1)
        self._ready = False
        super().__init__(master, _Rows, width, height)
        self._init_watch()
        self._init_state(state)
        if not outlined:
            self.backing.destroy()
            self.backing = None
            self.restyle()
        self.manager = manager
        self._position = len(manager)
        self._job: str | None = None
        self.rows.on_pick = self._pick
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            self.rows.listen(key, self._choose)
        self._ready = True
        self._apply_enabled()
        self._refresh(follow=True)
        manager.watch(self._manager_changed)
        self.bind("<Destroy>", self._forget, add="+")

    # -- following the manager

    def _manager_changed(self, _manager: undo.UndoManager) -> None:
        if self._job is None:  # once for the many changes of a long jump
            self._job = look.later(self, self._refresh)

    def _refresh(self, follow: bool = False) -> None:
        if self._job is not None:
            look.cancel_later(self, self._job)
            self._job = None
        rows: _Rows = self.rows
        lines = [START, *self.manager.history]
        position, saved = len(self.manager), self.manager.saved
        follow = follow or position != rows.position or lines != rows.rows
        rows.position, rows.saved = position, saved
        if follow:
            rows.rows = lines
            rows.current, rows.chosen = position, [position]
            rows.see(position)
        rows.invalidate()
        if position != self._position:
            self._position = position
            self._changed()

    def _forget(self, event: tk.Event) -> None:
        if event.widget is self:
            self.manager.unwatch(self._manager_changed)

    # -- going somewhere

    @property
    def value(self) -> int:
        return len(self.manager)

    @value.setter
    def value(self, position: int) -> None:
        self._move(ctl.whole(position, "value", 0, len(self.manager.history)))

    def _pick(self, position: int) -> None:
        """What the user chose: undo or redo until ``position`` steps are done. Nothing when disabled."""
        if not self.enabled:
            return
        if self._job is not None:  # the line that was clicked belongs to what is on show, which is out of date
            self._refresh()
            return
        self._move(position)

    def _move(self, position: int) -> None:
        manager = self.manager
        for step, way in ((manager.undo, 1), (manager.redo, -1)):
            left = (len(manager) - position) * way
            while left > 0 and step():
                before, left = left, (len(manager) - position) * way
                if left >= before:
                    break  # a listener changes the history as fast as the jump does: it would never end
        if look.alive(self):  # a step may have closed the window
            self._refresh(follow=True)

    def _choose(self, _event: tk.Event) -> str:
        if self.enabled and self.rows.current >= 0:
            self._pick(self.rows.current)
        return "break"

    # -- state

    def _apply_enabled(self) -> None:
        if self._ready:
            self.rows.configure(state=self.state)
            self.restyle()


__all__ = ["UndoPanel"]
