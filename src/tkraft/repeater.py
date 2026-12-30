"""Repeater: a scrolling list in which every row is made of widgets. Standard library only.

    def make(frame):                       # builds the widgets of one row in ``frame``
        name = ttk.Label(frame)
        name.pack(side="left", padx=8, pady=6)
        amount = ttk.Entry(frame, width=8)
        amount.pack(side="right", padx=8)
        return {"name": name, "amount": amount}

    def fill(parts, record):               # shows one record in a row that was built before
        parts["name"].configure(text=record["name"])
        parts["amount"].delete(0, "end")
        parts["amount"].insert(0, record["amount"])

    stock = Repeater(parent, items, make, fill)

``model`` is a ``model.Model`` or a list. ``make`` returns whatever ``fill`` needs (the frame itself when it returns
None). Only the rows near the view exist and they are used again for other records while the list scrolls, so
``fill`` must set everything the row shows. ``record`` is ``model.record(index)``: ``record["name"]``,
``record.index`` and ``model.row(record.index)`` for the object of the program.

The rows are all ``row_height`` design pixels high, or, without it, as high as their widgets ask for (use ``pack``
or ``grid`` in ``make``), measured when a row is first shown. ``columns`` puts several records side by side.

A row that holds the keyboard focus is never given to another record. It stays, out of view if need be, until the
focus leaves it, so a half typed entry keeps its text; typing brings it back into view. When the model changes the
record of that row it is filled again, and an entry whose value in the model did not change keeps what was typed.
A row whose record is removed is destroyed and the list takes the keyboard. A row with a mouse button down in it,
or with an open menu or list, is kept for its record in the same way.

Only entries keep unsaved text. A check box, radio button or slider shows what ``fill`` sets whenever the row is
filled again, so save it in its ``command``: a click does not give it the keyboard, and no ``<FocusOut>`` follows.
Save an entry on ``<FocusOut>`` or on a key. Ask ``index_of(widget)`` which record the widget stands for.

Click chooses a record (Ctrl toggles and Shift extends with ``selectmode="extended"``), a double click or Enter
activates it. Keys on the list: arrows, Home, End and Page keys move, Space toggles, Ctrl+A chooses all, Tab goes
into the row. In a row, Tab moves through its widgets and on to the next record, Escape goes back to the list.

``value`` is the sorted list of chosen indexes, ``<<Changed>>`` and ``<<Activated>>`` are sent, and
``on_activate(index)`` is called.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from . import cells as cells
from . import ctl as ctl
from . import look as look
from . import model as models
from . import scroll as scroll

SELECT_MODES = ("browse", "extended", "none")
SHIFT, CONTROL = 0x1, 0x4
WHEEL_STEP = 48  # design pixels
INSET = 3  # design pixels between the edge of a row and the widgets
FOCUS_SEARCH = 50  # rows looked at for a widget that takes the keyboard, when Tab leaves a row
ENTRIES = ("Entry", "TEntry", "TCombobox", "Spinbox", "TSpinbox", "Text")
CHANGES_ON_WHEEL = ("TCombobox", "TSpinbox", "Spinbox", "TScale", "Scale")  # the wheel over them must not edit a record
TINTED_TTK = ("TFrame", "TLabel", "TCheckbutton", "TRadiobutton")
TINTED_STYLES = ("Surface.TFrame", "Surface.TLabel", "Title.TLabel", "Muted.TLabel", "Caption.TLabel")
ROUNDED_TTK = ("TEntry", "TCombobox", "TSpinbox", "TButton", "TMenubutton")  # their corners show the style background
TINTED_TK = ("Frame", "Label", "Checkbutton", "Radiobutton", "Canvas")
ARROWS = ("Up", "Down", "Left", "Right", "Home", "End", "Prior", "Next")


class _Heights:
    """Where each row of rows starts, when each is as high as measured or, until then, ``estimate``. A Fenwick tree
    over the differences from the estimate, so measuring one row is cheap among 100,000."""

    def __init__(self, count: int, estimate: int, measured: dict[int, int]) -> None:
        self.count, self.estimate, self.measured = count, estimate, measured
        self.tree = [0] * (count + 1)
        for row, height in measured.items():
            if row < count:
                self._add(row, height - estimate)

    def _add(self, row: int, amount: int) -> None:
        at = row + 1
        while at <= self.count:
            self.tree[at] += amount
            at += at & -at

    def set(self, row: int, height: int) -> None:
        old = self.measured.get(row, self.estimate)
        self.measured[row] = height
        if height != old:
            self._add(row, height - old)

    def of(self, row: int) -> int:
        return self.measured.get(row, self.estimate)

    def offset(self, row: int) -> int:
        """The top of a row, in pixels from the top of the first."""
        at, total = min(row, self.count), 0
        total += at * self.estimate
        while at > 0:
            total += self.tree[at]
            at -= at & -at
        return total

    def find(self, y: int) -> int:
        """The row at ``y`` pixels from the top, the last one below all."""
        low, high = 0, max(0, self.count - 1)
        while low < high:
            middle = (low + high + 1) // 2
            if self.offset(middle) <= y:
                low = middle
            else:
                high = middle - 1
        return low


class _Row:
    """The widgets of one row of the screen: a holder that shows the choice, and in it the frame of the program."""

    def __init__(self, viewport: tk.Misc) -> None:
        self.holder = tk.Frame(viewport, takefocus=0, borderwidth=0, highlightthickness=0)
        self.content = tk.Frame(self.holder, takefocus=0, borderwidth=0, highlightthickness=0)
        self.line: tk.Frame | None = None
        self.parts: Any = None
        self.index = -1  # the record on show, -1 while the row waits for one
        self.failed: tk.Label | None = None
        self.broken = False  # ``make`` failed: the row is not used again
        self.typed: dict[tk.Misc, str] = {}  # what ``fill`` put into each entry
        self.disabled: dict[tk.Misc, Any] = {}  # the widgets the list disabled, and what they were
        self.stale = True
        self.record: Any = None  # the object of the program on show, to find it again after a reset
        self.unshown = False  # ``fill`` raised: the widgets may still show another record


def _descendants(widget: tk.Misc) -> list[tk.Misc]:
    """``widget`` and everything in it, in the order Tab takes: stacking order, parents first."""
    found, waiting = [], [widget]
    while waiting:
        now = waiting.pop()
        if isinstance(now, tk.Toplevel):
            continue
        found.append(now)
        names = now.tk.splitlist(now.tk.call("winfo", "children", now._w))  # type: ignore[attr-defined]
        for name in reversed(names):
            try:
                waiting.append(now.nametowidget(name))
            except KeyError:  # a window Tk made on its own, such as the list of a Combobox
                continue
    return found


def _takes_focus(widget: tk.Misc) -> bool:
    try:
        return bool(int(widget.tk.call("tk::FocusOK", widget._w)))  # type: ignore[attr-defined]
    except (tk.TclError, ValueError):
        return False


def _entry_text(widget: tk.Misc) -> str:
    return widget.get("1.0", "end-1c") if isinstance(widget, tk.Text) else str(widget.get())  # type: ignore[attr-defined]


class Repeater(look.StateOption, look.Watchable, models.ModelClient, cells.Panel):
    """A scrolling list whose rows are made of widgets. See the module text."""

    empty_text = "No rows"

    def __init__(
        self,
        master: tk.Misc,
        model: Any,
        make: Callable[[tk.Frame], Any],
        fill: Callable[[Any, Any], Any],
        row_height: int | None = None,
        columns: int = 1,
        selectmode: str = "browse",
        empty_text: str = "No rows",
        state: str = "normal",
        outlined: bool = True,
        **options: Any,
    ) -> None:
        if options:
            raise TypeError(f"Repeater does not take {', '.join(sorted(options))}")
        if not callable(make) or not callable(fill):
            raise ValueError(f"make and fill must be functions, not {make!r} and {fill!r}")
        if selectmode not in SELECT_MODES:
            raise ValueError(f"selectmode must be one of {', '.join(SELECT_MODES)}, not {selectmode!r}")
        self._check_state(state)
        height = None if row_height is None else ctl.whole(row_height, "row_height", 8, 2000)
        across = ctl.whole(columns, "columns", 1, 64)
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=1)
        self._init_panel(radius=8, outlined=bool(outlined))
        self._init_watch()
        self._init_state(state)
        self._make, self._fill, self._row_height, self._columns = make, fill, height, across
        self.selectmode = selectmode
        self.empty_text = str(empty_text)
        self.on_activate: Callable[[int], Any] | None = None
        self._selected: dict[int, Any] = {}  # index to the object of the program, to find it again after a reset
        self._cursor = self._anchor = -1
        self._top_item, self._offset = 0, 0  # the record at the top of the view, and how far it is scrolled up
        self._rows: dict[int, _Row] = {}
        self._pool: list[_Row] = []
        self._by_holder: dict[str, _Row] = {}
        self._heights: _Heights | None = None
        self._measured: dict[int, int] = {}  # row of rows to height
        self._estimate = 0
        self._width = 0
        self._view_height = 0
        self._shown: tuple[int, int] = (0, -1)  # the first and last record in view
        self._job: str | None = None
        self._busy = False
        self._again = False
        self._filling: int = -1
        self._shape = 0  # counts the changes that move records, so that a row under way is not put in the wrong place
        self._pressed = ""  # the widget of a row on which a mouse button is down
        self._presses = 0
        self._moved: tuple[bool, bool, bool, Any, _Row | None] | None = None
        self._stable = True  # whether model.row(i) is the same object every time, so a record is found again
        self._bar_for: tuple[int, int] = (-1, -1)
        self._reported: set[tuple[str, str]] = set()
        self._styles: set[str] = set()
        self._handlers: list[str] = []
        self._tags = tuple(f"TkRadRepeater{part}{id(self)}" for part in ("Wheel", "Row", "Press"))

        edge, cap = look.px(self, cells.EDGE), cells.cap(self)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.rowconfigure(1, minsize=cap)
        self.viewport = self.body = tk.Frame(self, width=look.px(self, 360), height=look.px(self, 320), borderwidth=0, takefocus=0)
        self.viewport.grid(row=0, column=0, sticky="nsew", padx=edge, pady=(cap, 0))
        self.viewport.grid_propagate(False)
        self.viewport.pack_propagate(False)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self._bar)
        self.vbar.grid(row=0, column=1, sticky="ns", pady=(cap, 0), padx=(0, edge))
        self.vbar.grid_remove()
        self._empty = tk.Label(self.viewport, borderwidth=0, takefocus=0, text=self.empty_text)
        self._bind_tags()
        self.viewport.bind("<Configure>", lambda _e: self._resized(), add="+")
        for sequence, handler in (("<Key>", self._key), ("<Tab>", self._tab_in), ("<Shift-Tab>", self._leave_back),
                                  ("<ISO_Left_Tab>", self._leave_back), ("<FocusIn>", self._focus_changed),
                                  ("<FocusOut>", self._focus_changed), ("<Button-1>", self._click_empty)):
            self.bind(sequence, handler, add="+")
        for widget in (self, self.viewport, self._empty):
            for sequence in cells.WHEEL:
                widget.bind(sequence, self._wheel, add="+")
        for widget in (self.viewport, self._empty):
            widget.bind("<Button-1>", self._click_empty, add="+")
        self.bind("<Destroy>", self._forget, add="+")
        try:
            self.model = [] if model is None else model
        except Exception:
            self.destroy()  # a refused view is not left in its parent
            raise
        look.follow(self, self._restyle)
        self._restyle()

    # -- the public face ----------------------------------------------------------------------------------------
    @property
    def columns(self) -> int:
        """How many records stand side by side."""
        return self._columns

    @columns.setter
    def columns(self, columns: int) -> None:
        columns = ctl.whole(columns, "columns", 1, 64)
        if columns != self._columns:
            self._columns = columns
            self._forget_heights()
            self._drop_rows()  # the look of a single column differs from that of a grid
            self._schedule()

    @property
    def row_height(self) -> int | None:
        """The height of every row in design pixels, or None when each row is measured."""
        return self._row_height

    @row_height.setter
    def row_height(self, height: int | None) -> None:
        height = None if height is None else ctl.whole(height, "row_height", 8, 2000)
        if height != self._row_height:
            self._row_height = height
            self._forget_heights()
            self._drop_rows()
            self._schedule()

    @property
    def selection(self) -> list[int]:
        """The chosen indexes, in order."""
        return sorted(self._selected)

    @property
    def cursor(self) -> int:
        """The record the keys act on, -1 when there is none."""
        return self._cursor

    @property
    def value(self) -> list[int]:
        return self.selection

    @value.setter
    def value(self, indexes: Any) -> None:
        if indexes is None:
            indexes = []
        if isinstance(indexes, int) and not isinstance(indexes, bool):
            indexes = [indexes]
        wanted = sorted({self._check_index(index) for index in indexes})
        if self.selectmode == "none":
            wanted = []
        elif self.selectmode == "browse":
            wanted = wanted[:1]
        if wanted:
            self._cursor = self._anchor = wanted[0]
        self._choose(wanted)

    def select(self, index: int) -> None:
        """Choose one record, put the keyboard cursor on it and scroll it into view."""
        self._check_index(index)
        self._cursor = self._anchor = index
        self._choose([] if self.selectmode == "none" else [index])
        self.see(index)

    def select_all(self) -> None:
        if self.selectmode == "extended":
            self._choose(range(self._count()))

    def clear_selection(self) -> None:
        self._choose([])

    def activate(self, index: int) -> None:
        """What a double click and Enter do."""
        self._check_index(index)
        self.event_generate("<<Activated>>")
        if self.on_activate is not None and self.winfo_exists():
            self.on_activate(index)

    @property
    def first_visible(self) -> int:
        """The first record in view, -1 when there are none."""
        self._update_now()
        return self._shown[0] if self._shown[1] >= self._shown[0] else -1

    @property
    def visible(self) -> range:
        """The records that are in view now."""
        self._update_now()
        return range(self._shown[0], self._shown[1] + 1)

    def index_of(self, widget: tk.Misc) -> int | None:
        """The record that a widget of a row stands for, or None for a widget that is in no row."""
        row = self._row_of(widget)
        return None if row is None or row.index < 0 else row.index

    def widgets(self, index: int) -> Any:
        """What ``make`` returned for the row that shows ``index``, or None while the record has no row."""
        self._check_index(index)
        self._update_now()
        row = self._rows.get(index)
        return None if row is None else row.parts

    def refresh(self) -> None:
        """Fill every row again, for data that changed without the model knowing."""
        for row in self._rows.values():
            row.stale = True
        self._measured.clear()
        self._heights = None
        self._schedule()

    def see(self, index: int) -> None:
        """Scroll as little as needed to show a record."""
        self._check_index(index)
        self._update_now()
        if not self._view_height:
            self._top_item, self._offset = index, 0
            return
        number = index // self._columns
        height = self._row_size(number)
        top = self._top_item // self._columns
        if number < top or (number == top and self._offset > 0):
            self._top_item, self._offset = number * self._columns, 0
        elif number >= top:
            heights = self._tree()
            y = heights.offset(number) - heights.offset(top) - self._offset
            if y + height <= self._view_height:
                return
            self._top_item = number * self._columns
            self._offset = min(0, height - self._view_height)
        self._layout()

    def scroll_to(self, index: int) -> None:
        """Put the row of a record at the top, as far as the end of the list allows."""
        self._check_index(index)
        self._top_item, self._offset = index // self._columns * self._columns, 0
        if self._view_height:
            self._layout()

    # -- the model ------------------------------------------------------------------------------------------------
    def _count(self) -> int:
        return 0 if self.model is None else self.model.count()

    def _check_index(self, index: int) -> int:
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < self._count():
            raise ValueError(f"There is no record {index!r} among {self._count()}")
        return index

    def _object(self, index: int) -> Any:
        return self.model.row(index)  # type: ignore[union-attr]

    def _model_changed(self, change: models.Change) -> None:
        if not look.alive(self):
            return
        count = self._count()
        before = self.selection
        moving = bool(getattr(self.model, "moving", False))
        if change.kind != "update":
            self._shape += 1
            self._filling = -1
        if change.kind == "reset":
            self._reset()
        elif change.kind == "insert":
            self._inserted(change.index, change.count, moving)
        elif change.kind == "remove":
            self._removed(change.index, change.count, moving)
        else:
            self._updated(change.index, change.count)
        self._cursor = min(self._cursor, count - 1)
        self._anchor = min(self._anchor, count - 1)
        if self._busy:
            self._again = True
        self._schedule()
        if before != self.selection and not (moving and change.kind == "remove"):
            self._announce()

    def _inserted(self, at: int, count: int, moving: bool) -> None:
        def shift(index: int) -> int:
            return index + count if index >= at else index

        self._shift(shift, at, count)
        if self._top_item >= at and (self._top_item or self._offset):  # what is in view stays where it is
            self._top_item += count
        if moving and self._moved is not None and count == 1:
            chosen, cursor, anchor, obj, row = self._moved
            self._moved = None
            if chosen:
                self._selected[at] = obj
            if cursor:
                self._cursor = at
            if anchor:
                self._anchor = at
            if row is not None:
                row.index, row.stale = at, True
                self._rows[at] = row

    def _removed(self, at: int, count: int, moving: bool) -> None:
        end = at + count
        if moving and count == 1:  # the same record comes back somewhere else: keep what belongs to it
            row = self._rows.pop(at, None)
            if row is not None and not self._held(row):
                self._release(row)
                row = None
            self._moved = (at in self._selected, self._cursor == at, self._anchor == at, self._selected.get(at), row)
            if row is not None:
                row.index = -1
        for index in [index for index in self._rows if at <= index < end]:
            self._retire(self._rows.pop(index))
        for index in range(at, end):
            self._selected.pop(index, None)

        def shift(index: int) -> int:
            return index - count if index >= end else min(index, at)

        self._shift(shift, at, -count)
        if self._top_item >= end:
            self._top_item -= count
        elif self._top_item > at:
            self._top_item, self._offset = at, 0

    def _shift(self, shift: Callable[[int], int], at: int, count: int) -> None:
        self._selected = {shift(index): obj for index, obj in self._selected.items()}
        self._cursor = shift(self._cursor) if self._cursor >= 0 else -1
        self._anchor = shift(self._anchor) if self._anchor >= 0 else -1
        rows = self._rows
        self._rows = {}
        for index, row in rows.items():
            row.index = shift(index)
            self._rows[row.index] = row
        columns = self._columns
        if columns == 1:
            self._measured = {(row + count if row >= at else row): height for row, height in self._measured.items()
                              if not (count < 0 and at <= row < at - count)}
        else:
            self._measured = {row: height for row, height in self._measured.items() if row < at // columns}
        self._heights = None

    def _updated(self, at: int, count: int) -> None:
        def changed(known: dict[int, Any]) -> list[int]:
            return [i for i in (range(at, at + count) if count < len(known) else known) if at <= i < at + count and i in known]

        if count == 1 and at == self._filling:  # ``fill`` itself wrote it, through a trace or a command: it shows it
            return
        for index in changed(self._rows):
            if index != self._filling:
                self._rows[index].stale = True
        for index in changed(self._selected):
            self._selected[index] = self._object(index)
        for number in range(at // self._columns, (at + count - 1) // self._columns + 1):
            self._measured.pop(number, None)
        self._heights = None

    def _reset(self) -> None:
        count = self._count()
        self._stable = count == 0 or self.model.row(0) is self.model.row(0)  # type: ignore[union-attr]
        held = sorted((row for row in self._rows.values() if self._held(row)), key=lambda row: not self._holds_focus(row))
        wanted = {id(obj) for obj in self._selected.values()} | {id(row.record) for row in held if row.record is not None}
        found: dict[int, int] = {}
        if self._stable and wanted:
            for index in range(count):
                key = id(self.model.row(index))  # type: ignore[union-attr]
                if key in wanted:
                    found.setdefault(key, index)
        cursor_object = self._selected.get(self._cursor)
        self._selected = {found[id(obj)]: obj for obj in self._selected.values() if id(obj) in found}
        self._cursor = self._anchor = found.get(id(cursor_object), -1) if cursor_object is not None else -1
        for row in list(self._rows.values()):
            if row not in held:
                self._release(row)
        self._rows.clear()
        for row in held:
            index = found.get(id(row.record)) if row.record is not None else None
            if index is None or index in self._rows:
                self._retire(row)
            else:
                row.index, row.stale = index, True
                self._rows[index] = row
        self._forget_heights()
        self._reported.clear()
        self._top_item = max(0, min(self._top_item, count - 1))
        self._offset = 0

    def _forget_heights(self) -> None:
        self._measured.clear()
        self._heights = None
        self._estimate = 0

    # -- the rows -------------------------------------------------------------------------------------------------
    def _bind_tags(self) -> None:
        wheel, keys, press = self._tags
        for tag, sequence, handler in (
            *((press, f"<ButtonPress-{button}>", self._hold) for button in (1, 2, 3)),
            *((press, f"<ButtonRelease-{button}>", self._let_go) for button in (1, 2, 3)),
            *((wheel, sequence, self._wheel) for sequence in cells.WHEEL),
            (keys, "<ButtonPress-1>", self._press), (keys, "<Double-Button-1>", self._double), (keys, "<Tab>", self._tab),
            (keys, "<Shift-Tab>", self._tab_back), (keys, "<ISO_Left_Tab>", self._tab_back), (keys, "<Key-Escape>", self._escape),
            (keys, "<KeyPress>", self._typing), (keys, "<FocusIn>", self._row_focused), (keys, "<FocusOut>", self._row_left),
        ):
            self._handlers.append(self.bind_class(tag, sequence, handler, add="+"))

    def _tag(self, row: _Row) -> None:
        """Give the widgets of a row the bindings of the list: the buttons before all others, so that none can stop
        them, the wheel before their own class, the rest after it."""
        wheel, keys, press = self._tags
        for widget in _descendants(row.holder):
            tags = list(widget.bindtags())
            if keys in tags:
                continue
            kind = widget.winfo_class()
            at = tags.index(kind) if kind in tags else 1
            tags.insert(at, wheel)
            tags.insert(min(len(tags), at + 2), keys)
            widget.bindtags((press, *tags))

    def _new_row(self) -> _Row:
        row = _Row(self.viewport)
        self._by_holder[str(row.holder)] = row
        if self._columns == 1:
            row.line = tk.Frame(row.holder, height=1, takefocus=0)
        try:
            row.parts = self._make(row.content)
            if row.parts is None:
                row.parts = row.content
        except Exception as error:  # noqa: BLE001 - reported; the row says that it could not be built
            self._report("make", error)
            row.broken = True
            if not look.alive(row.content):
                return row
            for child in row.content.winfo_children():
                child.destroy()
            self._show_failure(row, "This row could not be built")
        if not look.alive(row.content):
            return row
        if self._row_height is None:
            row.content.bind("<Configure>", lambda _event, row=row: self._content_sized(row), add="+")
        self._tag(row)
        return row

    def _content_sized(self, row: _Row) -> None:
        """A row that grew or shrank after it was measured: a label wrapped, a part was shown."""
        if row.index < 0 or self._busy:
            return
        number = row.index // self._columns
        if number in self._measured and row.content.winfo_reqheight() + self._extra() > self._measured[number]:
            self._schedule()
        elif number in self._measured and self._columns == 1 and row.content.winfo_reqheight() + self._extra() < self._measured[number]:
            self._schedule()

    def _show_failure(self, row: _Row, text: str) -> None:
        if row.failed is None:
            row.failed = tk.Label(row.content, anchor="w", takefocus=0, padx=8, pady=4)
        row.failed.configure(text=text, foreground=look.colours(self)["danger"])
        if row.broken:
            row.failed.pack(fill="x")
        else:
            row.failed.place(x=0, y=0, relwidth=1, relheight=1)
            row.failed.lift()

    def _report(self, what: str, error: Exception) -> None:
        """Tell the program once about each way a function fails, not once for every row."""
        key = (what, f"{type(error).__name__}: {error}")
        if key in self._reported:
            return
        self._reported.add(key)
        self._root().report_callback_exception(type(error), error, error.__traceback__)  # type: ignore[attr-defined]

    def _release(self, row: _Row) -> None:
        """Put a row aside for another record."""
        row.index, row.record = -1, None
        row.typed.clear()
        if not look.alive(row.holder):
            return
        row.holder.place_forget()
        if row.broken:
            self._destroy_row(row)
        else:
            self._pool.append(row)

    def _retire(self, row: _Row) -> None:
        """The record of a row is gone. A row that the user works in is destroyed, not used again: an event that
        still waits for it then finds no record, and nothing typed for one record shows in another."""
        if self._held(row):
            row.index = -1
            if self._holds_focus(row):
                self.focus_set()
            self._destroy_row(row)
        else:
            self._release(row)

    def _destroy_row(self, row: _Row) -> None:
        row.index = -1
        self._by_holder.pop(str(row.holder), None)
        if look.alive(row.holder):
            row.holder.destroy()

    def _drop_rows(self) -> None:
        if any(self._holds_focus(row) for row in self._rows.values()):
            self.focus_set()
        for row in [*self._rows.values(), *self._pool]:
            self._destroy_row(row)
        self._rows.clear()
        self._pool.clear()

    def _row_of(self, widget: Any) -> _Row | None:
        if not isinstance(widget, (tk.Misc, str)):
            return None
        path = str(widget)
        stem = str(self.viewport) + "."
        if not path.startswith(stem):
            return None
        return self._by_holder.get(stem + path[len(stem):].partition(".")[0])

    def _focus_path(self) -> str:
        """The widget that has the keyboard in this window, also while another window has it."""
        try:
            return str(self.tk.call("focus", "-lastfor", self.winfo_toplevel()._w))  # type: ignore[attr-defined]
        except tk.TclError:
            return ""

    def _holds_focus(self, row: _Row) -> bool:
        path, holder = self._focus_path(), str(row.holder)
        return path == holder or path.startswith(holder + ".")

    def _held(self, row: _Row) -> bool:
        """Whether the user works in a row: it has the keyboard, a mouse button is down in it, or a menu or list
        that belongs to it is open. Such a row is not given to another record."""
        if self._holds_focus(row):
            return True
        holder = str(row.holder)
        grab = str(self.tk.call("grab", "current", self._w))  # type: ignore[attr-defined]
        return any(path == holder or path.startswith(holder + ".") for path in (self._pressed, grab))

    def _hold(self, event: tk.Event) -> None:
        self._presses += 1
        self._pressed = str(event.widget)

    def _let_go(self, _event: tk.Event) -> None:
        def over(press: int = self._presses) -> None:
            if press == self._presses:
                self._pressed = ""
                self._schedule()

        look.later(self, over)  # after the command of the widget, which asks which record it stands for

    def _update_row(self, row: _Row, index: int) -> None:
        """Show record ``index`` in a row."""
        row.index, row.stale, row.unshown = index, False, False
        if row.broken:
            return
        kept: list[tuple[Any, str, str, str]] = []  # typed and not yet in the model: widget, was, text, cursor
        if row.typed and self._holds_focus(row):  # only a row that shows the same record as before has any
            for widget, was in row.typed.items():
                if look.alive(widget) and _entry_text(widget) != was:
                    kept.append((widget, was, _entry_text(widget), str(widget.index("insert"))))  # type: ignore[attr-defined]
        self._set_disabled(row, False)
        self._paint_row(row)  # before ``fill``: a new style would undo what it sets on a check box without a variable
        row.record = self._object(index) if self._stable else None
        if row.failed is not None:
            row.failed.place_forget()
        self._filling, shape = index, self._shape
        try:
            self._fill(row.parts, self.model.record(index))  # type: ignore[union-attr]
        except Exception as error:  # noqa: BLE001 - reported; the row says so instead of showing another record's text
            self._report("fill", error)
            if look.alive(row.holder):
                row.unshown = True
                self._show_failure(row, "This record could not be shown")
        finally:
            self._filling = -1
        if not look.alive(row.holder):
            return
        row.stale = shape != self._shape  # ``fill`` moved the records, and may have read its values from another
        self._tag(row)  # ``fill`` may have added widgets
        row.typed = {widget: _entry_text(widget) for widget in _descendants(row.content) if widget.winfo_class() in ENTRIES}
        for widget, was, text, cursor in kept:
            if row.typed.get(widget) == was:  # the model did not change this value: what was typed stays
                self._restore(widget, text, cursor)
        self._set_disabled(row, row.unshown or not self.enabled)  # what could not be shown is not to be edited

    def _restore(self, widget: Any, text: str, cursor: str) -> None:
        if isinstance(widget, tk.Text):
            widget.delete("1.0", "end")
            widget.insert("1.0", text)
            widget.mark_set("insert", cursor)
        else:
            widget.delete(0, "end")
            widget.insert(0, text)
            widget.icursor(int(cursor))

    def _set_disabled(self, row: _Row, disabled: bool) -> None:
        if not disabled:
            for widget, was in row.disabled.items():
                if look.alive(widget):
                    if isinstance(widget, ttk.Widget):
                        widget.state(["!disabled"])
                    else:
                        widget.configure(state=was)  # type: ignore[call-arg]
            row.disabled.clear()
            return
        for widget in _descendants(row.content):
            if widget in row.disabled:
                continue
            if isinstance(widget, ttk.Widget):
                if not widget.instate(["disabled"]) and widget.winfo_class() not in ("TFrame", "TLabelframe", "TSeparator"):
                    widget.state(["disabled"])
                    row.disabled[widget] = True
                continue
            try:
                was = str(widget.cget("state"))
            except tk.TclError:
                continue
            if was != "disabled":
                widget.configure(state="disabled")  # type: ignore[call-arg]
                row.disabled[widget] = was

    # -- colours ----------------------------------------------------------------------------------------------------
    def _paint_row(self, row: _Row) -> None:
        palette = self.palette()
        chosen = row.index in self._selected
        focused = self._focus_path() == str(self)
        fill = look.chosen(self, palette, focused)[0] if chosen else palette["surface"]
        solid = look.solid(self)
        ground = palette["surface"] if solid else fill  # a strong colour frames the row: the text on it stays readable
        ring = palette["border"] if self._columns > 1 else fill
        if focused and row.index == self._cursor and self.enabled:
            ring = look.style_colour(self, "focus", palette["accent"])
        width = look.focus_width(self)
        if str(row.holder.cget("highlightthickness")) != str(width):
            row.holder.configure(highlightthickness=width)
        row.holder.configure(background=fill, highlightbackground=ring, highlightcolor=ring)
        if row.line is not None:
            row.line.configure(background=palette["border"])
        self._tint(row.content, ground)

    def _tint(self, widget: tk.Misc, colour: str) -> None:
        """Give the frames and labels of a row the colour of the row. A colour that the program chose stays."""
        if callable(getattr(widget, "invalidate", None)):  # a drawn control takes its ground from its parent
            widget.invalidate()  # type: ignore[attr-defined]
            return
        given = getattr(widget, "_tkraft_given", None)
        kind = widget.winfo_class()
        if isinstance(widget, ttk.Widget):
            style = str(widget.cget("style"))
            base = style.partition(".")[2] if style == given else style or kind
            rounded = kind in ROUNDED_TTK and base.endswith(kind) and look.theme_of(self) is not None
            if rounded or (kind in TINTED_TTK and (base == kind or base in TINTED_STYLES)):
                name = f"Row{colour.lstrip('#')}.{base}"  # a style of this name keeps the font and ink of ``base``
                if name not in self._styles:
                    ttk.Style(self).configure(name, background=colour)
                    self._styles.add(name)
                if style != name:
                    flags = ("selected", "alternate")  # a check box without a variable loses these with its style
                    before = [flag if widget.instate([flag]) else f"!{flag}" for flag in flags] if "button" in kind else []
                    widget.configure(style=name)  # type: ignore[call-arg]
                    if before:
                        widget.state(before)
                widget._tkraft_given = name  # type: ignore[attr-defined]
        elif kind in TINTED_TK:
            now = str(widget.cget("background"))
            if given is None and now not in self._plain(widget):
                return  # chosen by the program
            if given is None or now == given:
                widget.configure(background=colour)  # type: ignore[call-arg]
                widget._tkraft_given = str(widget.cget("background"))  # type: ignore[attr-defined]
        for child in widget.winfo_children():
            if not isinstance(child, tk.Toplevel):
                self._tint(child, colour)

    def _plain(self, widget: tk.Misc) -> set[str]:
        """The backgrounds that nobody chose: the one Tk gives and the window colours of the theme."""
        found = {str(tk.Misc.configure(widget, "background")[3])}
        theme = look.theme_of(self)
        if theme is not None:
            found |= theme.window_colours()
        return found

    def _repaint(self) -> None:
        for row in self._rows.values():
            self._paint_row(row)

    def _restyle(self) -> None:
        if not look.alive(self):
            return
        focused = self._focus_path() == str(self)
        self._paint_panel(focused)
        palette = self.palette()
        self.viewport.configure(background=palette["surface"])
        self._empty.configure(background=palette["surface"], foreground=palette["text_muted"])
        self._styles.clear()  # another theme has none of them
        self._forget_heights()  # other fonts, other heights
        for row in [*self._rows.values(), *self._pool]:
            row.stale = True
        self._repaint()
        self._schedule()

    # -- layout ----------------------------------------------------------------------------------------------------
    def _schedule(self) -> None:
        if self._job is None and look.alive(self):
            self._job = look.later(self, self._layout)

    def _update_now(self) -> None:
        if self._job is not None and not self._busy:
            self._layout()

    def _resized(self) -> None:
        width, height = self.viewport.winfo_width(), self.viewport.winfo_height()
        if (width, height) == (self._width, self._view_height):
            return
        if width != self._width:
            self._forget_heights()
        self._schedule()

    def _fixed(self) -> int:
        """The room of a row of rows of a given height, the space between cards included; 0 when rows are measured."""
        return 0 if self._row_height is None else look.px(self, self._row_height) + self._gap()

    def _number_of_rows(self) -> int:
        return (self._count() + self._columns - 1) // self._columns

    def _tree(self) -> _Heights:
        number = self._number_of_rows()
        estimate = self._fixed() or self._estimate or look.row_height(self)
        if self._heights is None or self._heights.count != number or self._heights.estimate != estimate:
            self._heights = _Heights(number, estimate, {row: height for row, height in self._measured.items() if row < number})
        return self._heights

    def _cell_width(self) -> int:
        return max(1, (self._width - self._gap() * (self._columns - 1)) // self._columns)

    def _gap(self) -> int:
        return look.px(self, 8) if self._columns > 1 else 0

    def _extra(self) -> int:
        """The height a row takes besides what its widgets ask for."""
        return 2 * (look.focus_width(self) + look.px(self, INSET)) + self._gap()

    def _build(self, number: int) -> int:
        """Make sure that the records of a row of rows have their widgets, and answer its height."""
        if not look.alive(self):
            return 1
        shape = self._shape
        first = number * self._columns
        items = range(first, min(first + self._columns, self._count()))
        fixed, fresh = self._fixed(), []
        for index in items:
            row = self._rows.get(index)
            if row is None:
                row = self._pool.pop() if self._pool else self._new_row()
                if not look.alive(row.holder):
                    return 1
                if shape != self._shape:  # ``make`` moved the records: this place may be another one's now
                    self._pool.append(row)
                    return fixed or look.row_height(self)
                self._rows[index] = row
                row.stale = True
            if row.stale:
                self._update_row(row, index)
                fresh.append(row)
                if not look.alive(self) or shape != self._shape:
                    return fixed or 1
        if not all(look.alive(self._rows[index].holder) for index in items if index in self._rows):
            return fixed or look.row_height(self)
        width, inset = self._cell_width(), look.px(self, INSET)
        for index in items:
            row = self._rows.get(index)
            if row is None:
                continue
            self._paint_row(row)
            if fixed:
                row.content.place(x=inset, y=inset, relwidth=1, relheight=1, width=-2 * inset, height=-2 * inset)
            else:  # no height: it is as high as its widgets ask
                row.content.place(x=inset, y=inset, relwidth=1, width=-2 * inset)
            if not row.holder.winfo_manager():
                row.holder.place(x=0, y=self._view_height + 10, width=width, height=fixed or look.row_height(self))
            else:
                row.holder.place_configure(width=width)
        if fixed:
            return fixed
        if fresh or number not in self._measured:
            self.update_idletasks()  # the sizes that the widgets ask for are known once Tk has been idle
        if not look.alive(self):
            return look.row_height(self)
        height = max((self._rows[index].content.winfo_reqheight() for index in items if index in self._rows), default=1)
        height += self._extra()
        if number < self._number_of_rows():
            self._measured[number] = height
            if self._heights is not None:
                self._heights.set(number, height)
        return height

    def _row_size(self, number: int) -> int:
        return self._fixed() or self._measured.get(number) or self._build(number)

    def _layout(self) -> None:
        if self._job is not None:
            look.cancel_later(self, self._job)
            self._job = None
        if not look.alive(self) or self._busy:
            self._again = self._busy
            return
        self._busy = True
        try:
            for _attempt in range(4):  # the functions of the program may change the model while the rows are made
                self._again = False
                self._arrange()
                if not self._again or not look.alive(self):
                    break
        finally:
            self._busy = False
        if self._again and look.alive(self):
            self._schedule()

    def _arrange(self) -> None:
        self._width, self._view_height = self.viewport.winfo_width(), self.viewport.winfo_height()
        if self._width <= 1:
            self._view_height = 0
            return
        count = self._count()
        if not count:
            for index in list(self._rows):
                self._retire(self._rows.pop(index))
            self._shown = (0, -1)
            self._top_item = self._offset = 0
            self._empty.place(relx=0.5, rely=0.4, anchor="center")
            self._empty.lift()
            self.vbar.grid_remove()
            return
        self._empty.place_forget()
        total_rows, view = self._number_of_rows(), self._view_height
        self._top_item = max(0, min(self._top_item, count - 1))
        top = self._top_item // self._columns
        estimate = self._fixed() or self._estimate or look.row_height(self)
        self._release_far(top, view // max(8, estimate) + 2)

        offset = self._offset
        height = self._build(top)
        while offset >= height and top < total_rows - 1:
            offset -= height
            top += 1
            height = self._build(top)
        while offset < 0:
            if top == 0:
                offset = 0
                break
            top -= 1
            offset += self._build(top)
        sizes: list[int] = []
        number, y = top, -offset
        while number < total_rows and y < view:
            sizes.append(self._build(number))
            y += sizes[-1]
            number += 1
        if y < view:  # the end is in view with room under it: bring the rows above down
            offset -= view - y
            while offset < 0 and top > 0:
                top -= 1
                sizes.insert(0, self._build(top))
                offset += sizes[0]
            offset = max(0, offset)
        offset = min(offset, max(0, sizes[0] - 1)) if sizes else 0
        last = top + len(sizes) - 1
        if self._fixed() == 0 and not self._estimate:  # kept from now on, so that the scroll bar stays put
            self._estimate = max(8, sum(sizes) // max(1, len(sizes)))
            self._heights = None
        if not look.alive(self) or self._again:
            return
        above = self._build(top - 1) if top > 0 else 0
        below = self._build(last + 1) if last + 1 < total_rows else 0
        self._top_item, self._offset = top * self._columns, offset
        self._shown = (self._top_item, min(count, (last + 1) * self._columns) - 1)
        self._place(top, last, offset, sizes, above, below)
        self._scroll_bar(top, last, offset, sizes)

    def _release_far(self, top: int, span: int) -> None:
        low, high = (top - span) * self._columns, (top + 2 * span) * self._columns
        for index, row in list(self._rows.items()):
            if not low <= index < high and not self._held(row):
                self._release(self._rows.pop(index))

    def _place(self, top: int, last: int, offset: int, sizes: list[int], above: int, below: int) -> None:
        columns, width, gap, view = self._columns, self._cell_width(), self._gap(), self._view_height
        first_built = max(0, top - 1) * columns
        end_built = min(self._count(), (last + 2) * columns)
        for index, row in list(self._rows.items()):
            if not first_built <= index < end_built and not self._held(row):
                self._release(self._rows.pop(index))
        tops = {top - 1: -offset - above}
        y = -offset
        for number, size in enumerate(sizes, top):
            tops[number] = y
            y += size
        tops[last + 1] = y
        heights = dict(enumerate(sizes, top))
        heights[top - 1], heights[last + 1] = above, below
        order = sorted(self._rows)
        for index in order:
            row = self._rows[index]
            number = index // columns
            if number in tops:
                y, height = tops[number], heights[number]
            else:  # kept for the keyboard: just outside the view, so that it stays a window that is mapped
                height = self._row_size(number)
                y = -height - 10 if number < top else view + 10
            row.holder.place(x=(index % columns) * (width + gap), y=y, width=width, height=max(1, height - (gap if columns > 1 else 0)))
            if row.line is not None:
                row.line.place(x=0, rely=1.0, y=-1, relwidth=1, height=1, bordermode="outside")
            row.holder.lift()  # Tk walks windows in stacking order: Shift+Tab from after the list enters at its last row
        for row in self._pool[len(order) + 2:]:
            self._destroy_row(row)
        del self._pool[len(order) + 2:]

    def _scroll_bar(self, top: int, last: int, offset: int, sizes: list[int]) -> None:
        heights = self._tree()
        total = heights.offset(heights.count)
        y = heights.offset(top) + offset
        at_end = last == heights.count - 1 and sum(sizes) - offset <= self._view_height
        room = (self._count(), self._view_height)
        if top == 0 and offset == 0 and at_end:
            if self._bar_for != room:  # showing the bar narrows the rows: hiding it again for that would not end
                self.vbar.grid_remove()
                return
            self.vbar.set(0.0, 1.0)
            return
        self._bar_for = room
        total = max(total, y + self._view_height)
        first = y / total
        self.vbar.set(*(((total - self._view_height) / total, 1.0) if at_end else (first, (y + self._view_height) / total)))
        self.vbar.grid()

    # -- scrolling ----------------------------------------------------------------------------------------------------
    def _scroll_by(self, pixels: int) -> bool:
        """Move the view; False when it is at that end already."""
        self._update_now()
        before = (self._top_item, self._offset)
        self._offset += pixels
        self._layout()
        return (self._top_item, self._offset) != before

    def _bar(self, what: str, amount: str, unit: str | None = None) -> None:
        if not self._count() or not self._view_height:
            return
        if what == "moveto":
            heights = self._tree()
            total = heights.offset(heights.count)
            y = max(0, round(float(amount) * total))
            number = heights.find(y)
            self._top_item, self._offset = number * self._columns, y - heights.offset(number)
            self._layout()
        else:
            step = max(1, self._view_height - look.px(self, WHEEL_STEP)) if unit == "pages" else look.px(self, WHEEL_STEP)
            self._scroll_by(int(float(amount)) * step)

    def _wheel(self, event: tk.Event) -> str | None:
        widget = event.widget
        kind = widget.winfo_class() if isinstance(widget, tk.Misc) else ""
        if isinstance(widget, tk.Misc) and widget is not self.viewport and self._row_of(widget) is not None:
            if scroll._scrolls_itself(widget, False):
                return None
        up = event.num == 4 or getattr(event, "delta", 0) > 0
        moved = self._scroll_by((-1 if up else 1) * look.px(self, WHEEL_STEP))
        return "break" if moved or kind in CHANGES_ON_WHEEL else None

    # -- choosing ----------------------------------------------------------------------------------------------------
    def _choose(self, indexes: Any) -> None:
        new = {index: self._object(index) for index in indexes}
        changed = new.keys() != self._selected.keys()
        self._selected = new
        self._repaint()
        if changed:
            self._announce()

    def _announce(self) -> None:
        self.event_generate("<<Changed>>")
        if look.alive(self):
            self._changed()

    def _pick(self, index: int, state: int) -> None:
        """A click or a key on a record, with its modifiers."""
        if self.selectmode == "none":
            self._cursor = self._anchor = index
            self._repaint()
        elif self.selectmode == "extended" and state & SHIFT and self._anchor >= 0:
            self._cursor = index
            low, high = sorted((self._anchor, index))
            self._choose(range(low, high + 1))
        elif self.selectmode == "extended" and state & CONTROL:
            self._cursor = self._anchor = index
            self._choose(set(self._selected) ^ {index})
        else:
            self._cursor = self._anchor = index
            self._choose([index])

    def _press(self, event: tk.Event) -> str | None:
        row = self._row_of(event.widget)
        if row is None or row.index < 0 or not self.enabled:
            return None
        state = int(event.state)
        if isinstance(event.widget, tk.Misc) and _takes_focus(event.widget):  # a widget the user works with
            if not state & (SHIFT | CONTROL) and row.index not in self._selected:
                self._pick(row.index, 0)
            else:
                self._cursor = row.index
                self._repaint()
        else:
            self.focus_set()
            self._pick(row.index, state)
        return None

    def _double(self, event: tk.Event) -> str | None:
        row = self._row_of(event.widget)
        if row is not None and row.index >= 0 and self.enabled and isinstance(event.widget, tk.Misc) and not _takes_focus(event.widget):
            self.activate(row.index)
        return None

    def _click_empty(self, _event: tk.Event) -> None:
        if self.enabled:
            self.focus_set()

    def _key(self, event: tk.Event) -> str | None:
        count = self._count()
        if not self.enabled or not count:
            return None
        key, state = event.keysym, int(event.state)
        columns, cursor = self._columns, self._cursor
        if key in ARROWS:
            if cursor < 0:
                self._update_now()
                target = max(0, self._shown[0])
            else:
                page = max(1, len(self.visible) // columns - 1) * columns
                step = {"Up": -columns, "Down": columns, "Left": -1, "Right": 1, "Prior": -page, "Next": page}
                target = 0 if key == "Home" else count - 1 if key == "End" else cursor + step[key]
                if key in ("Left", "Right") and columns == 1:
                    return "break"
                if not 0 <= target < count:
                    target = cursor if key in ("Up", "Down", "Left", "Right") else max(0, min(count - 1, target))
            if state & CONTROL and not state & SHIFT:
                self._cursor = target
                self._repaint()
            else:
                self._pick(target, state & SHIFT)
            if look.alive(self):
                self.see(target)
            return "break"
        if key in ("Return", "KP_Enter") and cursor >= 0:
            self.activate(cursor)
            return "break"
        if key == "space" and cursor >= 0:
            self._pick(cursor, CONTROL if self.selectmode == "extended" else 0)
            return "break"
        if key in ("a", "A") and state & CONTROL and self.selectmode == "extended":
            self.select_all()
            return "break"
        return None

    # -- the keyboard in the rows ---------------------------------------------------------------------------------------
    def _focus_changed(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        self._paint_panel(self._focus_path() == str(self))
        if self._cursor < 0 and self._count() and str(event.type) == "FocusIn":
            self._cursor = max(0, self._shown[0])
        self._repaint()

    def _row_focused(self, event: tk.Event) -> None:
        row = self._row_of(event.widget)
        if row is None or row.index < 0:
            return
        if self._cursor != row.index:
            self._cursor = row.index
            self._repaint()

    def _row_left(self, _event: tk.Event) -> None:
        self._schedule()  # a row that was kept for the keyboard can go once the program has heard of this

    def _typing(self, event: tk.Event) -> None:
        row = self._row_of(event.widget)
        if row is None or row.index < 0 or event.keysym in ("Tab", "ISO_Left_Tab", "Escape", "Shift_L", "Shift_R", "Control_L", "Control_R"):
            return
        if row.index not in self.visible:
            self.see(row.index)

    def _escape(self, event: tk.Event) -> str | None:
        row = self._row_of(event.widget)
        if row is None or row.index < 0:
            return None
        self._cursor = row.index
        self.focus_set()
        self.see(row.index)
        return "break"

    def _focusable(self, index: int) -> list[tk.Misc]:
        row = self._rows.get(index)
        if row is None:
            return []
        return [widget for widget in _descendants(row.content) if _takes_focus(widget)]

    def _enter(self, index: int, step: int) -> bool:
        """Give the keyboard to the first widget of a record (the last when going back), looking further on when
        a row has none."""
        for _attempt in range(FOCUS_SEARCH):
            if not 0 <= index < self._count():
                return False
            self.see(index)
            if not look.alive(self):
                return True
            self.update_idletasks()
            found = self._focusable(index)
            if found:
                widget = found[0 if step > 0 else -1]
                widget.focus_set()
                if widget.winfo_class() in ("Entry", "TEntry", "TCombobox", "Spinbox", "TSpinbox"):
                    widget.select_range(0, "end")  # type: ignore[attr-defined]  # as Tab does on its own
                self._cursor = index
                self._repaint()
                return True
            index += step
        return False

    def _outside(self, back: bool) -> None:
        """Move the keyboard to the widget after or before the whole list."""
        widget: tk.Misc = self
        for _attempt in range(10_000):
            found = widget.tk_focusPrev() if back else widget.tk_focusNext()
            if found is None or found is self:
                return
            path = str(found)
            if not path.startswith(str(self) + "."):
                found.focus_set()
                return
            widget = found

    def _move_in_row(self, event: tk.Event, step: int) -> str | None:
        row = self._row_of(event.widget)
        if row is None or row.index < 0:
            return None
        found = [widget for widget in _descendants(row.content) if _takes_focus(widget)]
        at = next((n for n, widget in enumerate(found) if widget is event.widget), -1)
        if 0 <= at + step < len(found) and at >= 0:
            found[at + step].focus_set()
            return "break"
        if not self._enter(row.index + step, step):
            if step > 0:
                self._outside(False)
            else:
                self.focus_set()
        return "break"

    def _tab(self, event: tk.Event) -> str | None:
        return self._move_in_row(event, 1)

    def _tab_back(self, event: tk.Event) -> str | None:
        return self._move_in_row(event, -1)

    def _tab_in(self, event: tk.Event) -> str | None:
        if event.widget is not self:
            return None
        self._update_now()
        index = self._cursor if self._cursor >= 0 else self._shown[0]
        if not (self.enabled and self._count() and self._enter(max(0, index), 1)):
            self._outside(False)
        return "break"

    def _leave_back(self, event: tk.Event) -> str | None:
        if event.widget is not self:
            return None
        self._outside(True)
        return "break"

    # -- state and end ------------------------------------------------------------------------------------------------
    def _apply_enabled(self) -> None:
        tk.Frame.configure(self, takefocus=1 if self.enabled else 0)
        if not self.enabled and self._focus_path().startswith(str(self)):
            self.winfo_toplevel().focus_set()
        for row in [*self._rows.values(), *self._pool]:
            self._set_disabled(row, row.unshown or not self.enabled)
        self._repaint()

    def _forget(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        if self._job is not None:
            look.cancel_later(self, self._job)
            self._job = None
        for tag in self._tags:
            for sequence in self.bind_class(tag):
                try:
                    self.unbind_class(tag, sequence)
                except tk.TclError:
                    pass
        look.drop_commands(self, self._handlers)
        self._rows.clear()
        self._pool.clear()
        self._by_holder.clear()


__all__ = ["Repeater", "SELECT_MODES"]
