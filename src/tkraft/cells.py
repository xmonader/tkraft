"""The editor a grid or a tree puts over one cell. Standard library only.

``CellEditor`` reads what was typed or picked, turns it into the column's type, checks the column's
rules (``Column.check``, the rules of batch 6) and asks the owner to accept it. A value that is not
accepted keeps the editor open with the reason under it. Enter accepts, Escape cancels, Tab accepts and
asks the owner to move to the next cell, Shift+Tab to the previous one. Leaving the cell accepts a value
that is good and cancels one that is not. Text that was not changed is never written back: the cell shows
the value as formatted, which may have fewer digits than the value.

The editor is a text entry, a drop-down list of the column's choices, or a date field, by the column's
``editor_kind``. A check box has no editor: the grid toggles it.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from . import look as look
from . import model as models
from . import pickers as pickers


def cell_box(tree: ttk.Treeview, iid: str, key: str) -> tuple[int, int, int, int] | None:
    """Where a cell is, after scrolling sideways when its column is not all in view; None when it is not shown."""
    box = tree.bbox(iid, key)
    if not box:
        return None
    if box[0] < 0 or (box[0] > 0 and box[0] + box[2] > tree.winfo_width()):
        shown = [*(["#0"] if "tree" in str(tree.cget("show")) else []), *tree.tk.splitlist(tree.cget("displaycolumns"))]
        total = sum(int(tree.column(column, "width")) for column in shown)
        tree.xview_moveto((box[0] + tree.xview()[0] * total) / total)
        tree.update_idletasks()
        box = tree.bbox(iid, key)
    return box or None


class CellEditor:
    """One open editor. ``accept(value)`` returns "" to take the value or a message to show."""

    def __init__(
        self,
        tree: ttk.Treeview,
        box: tuple[int, int, int, int],
        column: models.Column,
        value: Any,
        accept: Callable[[Any], str],
        cancelled: Callable[[], None],
        move: Callable[[int], None],
        palette: dict[str, str] | None = None,
        first_weekday: int = 0,
    ) -> None:
        self.tree = tree
        self.column = column
        self._accept = accept
        self._cancelled = cancelled
        self._move = move
        self.error = ""
        self._closed = False
        self._message: tk.Label | None = None
        x, y, width, height = box
        self.palette = look.colours(tree, palette)
        kind = column.editor_kind
        shown = column.display(value) if value is not None else ""
        if column.type == "text" and value is not None:
            shown = str(value)
        if kind == "choice":
            self.widget: tk.Widget = ttk.Combobox(tree, values=list(column.choices), state="readonly")
            self.widget.set(shown)
            self.widget.bind("<<ComboboxSelected>>", lambda _e: self.finish(True))
        elif kind == "date" and column.type in {"date", "datetime"}:
            fmt = column.format if isinstance(column.format, str) else ""
            try:
                if fmt:
                    pickers.check_date_format(column.type, fmt)
            except ValueError:  # a display format that cannot be typed back (no year): edit in the standard one
                fmt = ""
            try:
                pickers._moment(column.type, value)
            except ValueError:  # the model holds something that is no date (a "n/a", a number): the editor starts empty
                value = None
            field = pickers.DateField(tree, mode=column.type, value=value, format=fmt, first_weekday=first_weekday)
            field.apply_palette(palette or look.colours(tree))
            self.widget = field
        else:
            self.widget = tk.Entry(
                tree, relief="solid", borderwidth=1, highlightthickness=0, background=self.palette["surface"],
                foreground=self.palette["text"], insertbackground=self.palette["text"],
                selectbackground=self.palette["accent"], selectforeground=self.palette["accent_text"],
            )
            self.widget.insert(0, shown)
            self.widget.select_range(0, tk.END)
        self.widget.place(x=x, y=y, width=width, height=height)
        target = self._focus_target()
        self._initial = target.get()  # type: ignore[attr-defined]
        for sequence in ("<Return>", "<KP_Enter>"):
            target.bind(sequence, lambda _e: self.finish(True), add="+")
        for widget in {self.widget, target}:
            widget.bind("<Escape>", self._escape)
            widget.bind("<Tab>", lambda _e: self._tab(1))
            widget.bind("<ISO_Left_Tab>", lambda _e: self._tab(-1))
            widget.bind("<Shift-Tab>", lambda _e: self._tab(-1))
        if kind != "choice":
            target.bind("<FocusOut>", self._left)
        target.focus_force()

    def _focus_target(self) -> tk.Widget:
        return self.widget.entry if isinstance(self.widget, pickers.DateField) else self.widget  # type: ignore[attr-defined]

    def move_to(self, box: tuple[int, int, int, int]) -> None:
        """Put the editor (and its message) over the cell's new place."""
        x, y, width, height = box
        self.widget.place(x=x, y=y, width=width, height=height)
        if self._message is not None:
            self._message.place(x=x, y=y + height)

    # -- reading
    def read(self) -> Any:
        """The typed value; ValueError with a message when the text is not one."""
        if isinstance(self.widget, pickers.DateField):
            self.widget._commit(False)
            if self.widget.error:
                raise ValueError(self.widget.error)
            return self.widget.value
        text = self.widget.get()  # type: ignore[attr-defined]
        return self.column.parse(text)

    def finish(self, commit: bool) -> bool:
        """Accept (or drop) what is in the editor. Returns True when the editor is closed."""
        if self._closed:
            return True
        if not commit:
            self.close()
            self._cancelled()
            return True
        if self._focus_target().get() == self._initial:  # type: ignore[attr-defined]
            self.close()
            return True
        try:
            value = self.read()
        except ValueError as error:
            return self._show_error(str(error))
        message = self.column.check(value) or self._accept(value)
        if message:
            return self._show_error(message)
        self.close()
        return True

    def _show_error(self, message: str) -> bool:
        self.error = message
        if self._message is None:
            self._message = tk.Label(
                self.tree, text=message, background=self.palette["danger"], foreground="#ffffff", padx=look.px(self.tree, 6),
                anchor="w",
            )
        self._message.configure(text=message)
        info = self.widget.place_info()
        self._message.place(x=int(info["x"]), y=int(info["y"]) + int(info["height"]))
        self._message.lift()
        return False

    def _escape(self, _event: tk.Event) -> str:
        self.finish(False)
        return "break"

    def _tab(self, step: int) -> str:
        if self.finish(True):
            self._move(step)
        return "break"

    def _left(self, _event: tk.Event) -> None:
        if self._closed:
            return
        picker = isinstance(self.widget, pickers.DateField) and self.widget._popup is not None and self.widget._popup.is_open
        if picker:
            return
        if not self.finish(True):  # a value that is not good is dropped, not left half typed
            self.finish(False)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if str(self.tree.tk.call("focus")).startswith(str(self.widget)):
            self.tree.focus_set()  # Tk would give the keyboard to the window, and the arrow keys would be dead
        for part in (self._message, self.widget):
            if part is not None:
                try:
                    part.destroy()
                except tk.TclError:
                    pass
        self._message = None

    @property
    def closed(self) -> bool:
        return self._closed
