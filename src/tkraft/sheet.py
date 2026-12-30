"""Sheet: a spreadsheet, addressed by cell, with formulas. Standard library only.

    sheet = Sheet(parent, [["Item", "Price"], ["Tea", 2.5], ["Milk", 1.2], ["Total", "=SUM(B2:B3)"]], frozen_rows=1)
    sheet.set_format("B2:B100", number="#,##0.00")
    sheet.set("B2", 3)                                    # as if it was typed: numbers, text, "=B3*2"
    print(sheet.get("B4"), sheet.text("B4"))              # 4.2 and 4.20
    sheet.on_change = lambda cells: print(cells)          # ["B2", "B4"]

A cell is named ``"B4"`` or by row and column from 0, ``(3, 1)``; a range is ``"A1:B4"`` or ``(0, 0, 3, 1)``, the last ones
included.

The parts, and what each one owns:

* ``sheet_formula.Engine`` has the cells: what was typed, the values, the size of the sheet. It knows no window.
* ``Sheet`` has the formats and the sizes of rows and columns (both kept as replaced, never changed, dictionaries, so
  that an undo step can hold on to the old ones), the selection, the editor, the clipboard and the undo history.
* the canvas ``view`` has nothing: it draws the cells in view, and only those, from the two above. A million rows cost no
  more than a hundred. ``_Axis`` turns row and column numbers into pixels and back.

Every change goes through ``_perform``: it does the change, records its opposite and reports what changed. After it
``<<Changed>>`` is sent and ``on_change(cells)`` called; ``changed_cells`` has the names of the cells whose text or value is
another one, also those of formulas that were computed again. ``<<SelectionChanged>>`` is sent when the selection
or the active cell moves, and ``<<Refused>>`` when the user asks for something that cannot be done; ``problem`` says why.

Keys: the arrows, Page Up and Page Down, Home, End, Ctrl+Home and Ctrl+End move, Ctrl+arrows jump to the edge of the
data, and Shift with them selects. Shift+Space selects the rows, Ctrl+Space the columns, Ctrl+A everything. Typing
replaces a cell and F2 or a double click edits it; Enter and Tab take the text and move, Escape drops it. Delete clears.
Ctrl+C, X, V copy, cut and paste; Ctrl+Z, Ctrl+Y or Ctrl+Shift+Z undo and redo. Ctrl+D and Ctrl+R fill the selection from its
first rows or columns like the handle at its corner: numbers with equal steps, dates and numbered texts go on, the rest is
repeated, and formulas are moved. Ctrl+Plus and Ctrl+Minus insert and delete rows, or columns when whole columns are
selected. Alt+Shift+arrows change the size of the row or column. Shift+F10 opens the menu and Ctrl+Tab leaves the sheet.

Cells can be merged into one, with ``merge``, ``unmerge``, the menu and undo. A merged range shows and keeps the value of
its top left cell; the other cells of it are empty, a formula that names one reads an empty cell, and writing to one is a
ValueError. When a merge would empty cells that hold something, ``on_merge_loss(range, cells)`` is called first and the merge
is not made if it returns False. Merged ranges cannot overlap. They move, grow and shrink with inserted and deleted rows and
columns, are copied with the cells, and are not filled. A CSV file has no merged cells: a program that saves a sheet keeps
``merges`` beside ``value`` and merges again after loading.

``read_only`` refuses the user's changes; the methods still work. Sizes are in design pixels.
"""

from __future__ import annotations

import csv
import datetime
import decimal
import io
import math
import os
import re
import sys
import tkinter as tk
import weakref
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import partial
from tkinter import ttk
from typing import Any

from . import cells as table_cells
from . import ctl as ctl
from . import fieldbox as fieldbox
from . import grid_export as grid_export
from . import look as look
from . import navigation as navigation
from . import paint as paint
from . import press as press
from . import sheet_formula as formulas
from . import undo as undo_api

MAX_CELLS = 1_000_000  # in one copy, paste, fill or file
MAX_FORMATS = 20_000  # ranges with a format of their own
MAX_MERGES = 10_000  # merged ranges
FITTED = 5000  # cells that are measured to fit a column
LEAST = 16  # the smallest size of a row or column
STEP = 8  # what a key changes it by
GRIP = 4  # how near the pointer must be to the border of a heading
WHEEL_ROWS = 3
ALIGNS = ("auto", "left", "center", "right")
PLAIN = {"number": "general", "align": "auto"}
SHIFT, LOCK, CONTROL = 0x1, 0x2, 0x4
ALT = {"win32": 0x20000, "darwin": 0x10}.get(sys.platform, 0x20008)  # the bits of the Alt key in the state of an event
COMMAND = 0x8 if sys.platform == "darwin" else 0
CLIP = "_tkraft_sheet_clip"  # where the application keeps what was copied last

Address = formulas.Address
Rect = formulas.Rect
Cell = str | tuple[int, int]
Range = str | tuple[int, ...]
Formats = dict[tuple[Rect, str], str]
Merges = tuple[Rect, ...]  # sorted, no two of them share a cell
Looks = tuple[Formats, dict[int, float], dict[int, float], Merges]  # formats, heights, widths, merged ranges
Place = tuple[Address, Address, Address]  # the two corners of the selection and the active cell


# -- tables as text ----------------------------------------------------------------------------------

_FIELD = re.compile(r'"((?:[^"]|"")*+)"(?=[\t\r\n]|\Z)|([^\t\r\n]*)')


def write_table(rows: Iterable[Iterable[str]]) -> str:
    """Rows as tab separated text. As in Excel a cell with a tab or a line end in it, or a quote in front, is in quotes."""
    lines = []
    for row in rows:
        found = ['"' + text.replace('"', '""') + '"' if text[:1] == '"' or any(char in text for char in "\t\r\n") else text for text in row]
        lines.append("\t".join(found))
    text = "\n".join(lines)
    return text + "\n" if lines and not lines[-1] and len(lines) > 1 else text  # an empty last line needs its end to count


def read_table(text: str) -> list[list[str]]:
    """The rows of tab separated text, such as Excel puts on the clipboard; ValueError when there are too many cells."""
    rows: list[list[str]] = []
    row: list[str] = []
    at = count = 0
    while at < len(text) or row:
        match = _FIELD.match(text, at)
        assert match is not None  # the second form also matches nothing
        row.append(match[2] if match[1] is None else match[1].replace('""', '"'))
        count += 1
        if count > MAX_CELLS:
            raise ValueError(f"the text has more than {MAX_CELLS} cells")
        at = match.end()
        if text[at : at + 1] == "\t":
            at += 1
            continue
        rows.append(row)
        row = []
        at += 2 if text[at : at + 2] == "\r\n" else 1
    return rows


def _source_of(value: Any) -> str:
    """What to type for a value that a program hands in; text is taken as typed."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int | float | decimal.Decimal):
        if not math.isfinite(value):
            raise ValueError(f"a cell cannot hold {value!r}")
        return str(int(value)) if isinstance(value, float) and value.is_integer() and abs(value) < 1e15 else str(value)
    if isinstance(value, datetime.datetime):
        return value.isoformat(" ")
    if isinstance(value, datetime.date | datetime.time):
        return value.isoformat()
    raise TypeError(f"a cell takes a number, text, a truth value, a date or None, not {type(value).__name__}")


def _overlap(one: Rect, two: Rect) -> Rect | None:
    top, left, bottom, right = max(one[0], two[0]), max(one[1], two[1]), min(one[2], two[2]), min(one[3], two[3])
    return (top, left, bottom, right) if top <= bottom and left <= right else None


def _moved(rect: Rect, rows: int, columns: int) -> Rect:
    return rect[0] + rows, rect[1] + columns, rect[2] + rows, rect[3] + columns


def _inside(rect: Rect, cell: Address) -> bool:
    return rect[0] <= cell[0] <= rect[2] and rect[1] <= cell[1] <= rect[3]


def _area(rect: Rect) -> int:
    return (rect[2] - rect[0] + 1) * (rect[3] - rect[1] + 1)


def _named(rect: Rect) -> str:
    return f"{formulas.cell_name(*rect[:2])}:{formulas.cell_name(*rect[2:])}"


def _expanded(rect: Rect, merges: Merges) -> Rect:
    """``rect`` made larger until no merged range lies partly in it."""
    while True:
        grown = rect
        for merge in merges:
            if _overlap(merge, grown):
                grown = min(grown[0], merge[0]), min(grown[1], merge[1]), max(grown[2], merge[2]), max(grown[3], merge[3])
        if grown == rect:
            return rect
        rect = grown


def _covered(sources: Mapping[Address, str], merges: Merges) -> tuple[Address, Rect] | None:
    """A cell with something to write that a merged range hides, and that range."""
    for merge in merges:
        if _area(merge) <= len(sources):
            inside: Iterable[Address] = ((row, column) for row in range(merge[0], merge[2] + 1) for column in range(merge[1], merge[3] + 1))
        else:
            inside = (cell for cell in sources if _inside(merge, cell))
        for cell in inside:
            if cell != merge[:2] and sources.get(cell):
                return cell, merge
    return None


def with_formats(given: Formats, more: Iterable[tuple[Rect, str, str]]) -> Formats:
    """The formats with some more, one after the other. What a new one covers goes, and a plain one is only kept where it
    hides another. Those covered are looked up by their first cell, as there may be thousands of new ones."""
    more, found = list(more), dict(given)
    if not more:
        return found
    around = (min(rect[0] for rect, _key, _value in more), min(rect[1] for rect, _key, _value in more),
              max(rect[2] for rect, _key, _value in more), max(rect[3] for rect, _key, _value in more))
    near: dict[str, dict[Rect, None]] = {key: {} for key in PLAIN}  # those that a new one may touch, the oldest first
    corners: dict[tuple[str, int, int], list[Rect]] = {}
    for rect, key in given:
        if _overlap(rect, around):
            near[key][rect] = None
            corners.setdefault((key, *rect[:2]), []).append(rect)
    for rect, key, value in more:
        others: Iterable[Rect] = near[key]
        if _area(rect) < len(near[key]):
            others = [other for row in range(rect[0], rect[2] + 1) for column in range(rect[1], rect[3] + 1) for other in corners.get((key, row, column), ())]
        for other in [other for other in others if _overlap(other, rect) == other]:
            del found[other, key], near[key][other]
            corners[key, other[0], other[1]].remove(other)
        if value != PLAIN[key] or any(_overlap(other, rect) for other in near[key]):
            found[rect, key] = value
            near[key][rect] = None
            corners.setdefault((key, *rect[:2]), []).append(rect)
        if len(found) > MAX_FORMATS:
            raise ValueError(f"the sheet cannot have more than {MAX_FORMATS} ranges with a format")
    return found


def with_format(given: Formats, rect: Rect, key: str, value: str) -> Formats:
    """The formats with one more."""
    return with_formats(given, [(rect, key, value)])


def _plain(rect: Rect) -> list[tuple[Rect, str, str]]:
    """What takes the formats of a range away."""
    return [(rect, key, value) for key, value in PLAIN.items()]


class _Axis:
    """The rows or the columns in pixels: all of one size but for a few."""

    def __init__(self, count: int, size: int, sizes: Mapping[int, int]) -> None:
        self.count, self.size, self.sizes = count, size, sizes
        self._own = sorted(sizes)
        self._more = [0]
        for index in self._own:
            self._more.append(self._more[-1] + sizes[index] - size)

    def offset(self, index: int) -> int:
        """Where a row or column starts."""
        return index * self.size + self._more[bisect_left(self._own, index)]

    def at(self, position: int) -> int:
        """The one that is at a place, or the nearest."""
        return max(0, bisect_right(range(self.count), position, key=self.offset) - 1)

    def first_from(self, position: int) -> int:
        """The first one that starts at a place or after it."""
        return min(self.count - 1, bisect_left(range(self.count), position, key=self.offset))

    def of(self, index: int) -> int:
        return self.sizes.get(index, self.size)


@dataclass
class _Clip:
    """What was copied last: the text on the clipboard, and what it means to a sheet of this application."""

    text: str
    owner: weakref.ref[Sheet]
    rect: Rect
    sources: dict[Address, str]  # by the place in the copy
    formats: list[tuple[Rect, str, str]]
    merges: list[Rect]  # by the place in the copy
    cut: bool
    structure: int  # of the owner: after rows came or went, ``rect`` is not the place any more
    whole: tuple[bool, bool]  # whether these are whole columns and whole rows, of which only the filled part is here


@dataclass
class _Drag:
    kind: str  # cell, column, row, fill, column-border or row-border
    index: int = 0
    start: int = 0
    size: int = 0
    pointer: tuple[int, int] = (0, 0)
    wanted: float | None = None  # the size that the row or column has while its border is dragged
    structure: int = 0  # of the sheet, as in ``_Clip``
    target: Rect | None = field(default=None)


class _View(ctl.Control):
    """The canvas of a ``Sheet``; the sheet draws on it."""

    def __init__(self, owner: Sheet, state: str) -> None:
        self.owner = owner
        super().__init__(owner, state=state)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self.owner._paint(width, height, palette)


class Sheet(look.StateOption, look.Watchable, tk.Frame):
    """A spreadsheet. See the module text."""

    def __init__(self, master: tk.Misc, data: Any = None, rows: int = 100, columns: int = 26, frozen_rows: int = 0, frozen_columns: int = 0,
                 column_width: float = 88, visible_rows: int = 12, visible_columns: int = 6, read_only: bool = False, state: str = "normal",
                 on_change: Callable[[list[str]], Any] | None = None, undo_limit: int = 100,
                 on_merge_loss: Callable[[str, list[str]], Any] | None = None, **options: Any) -> None:
        self._check_state(state)
        self._engine = self._new_engine(rows, columns)
        self._frozen = {"row": ctl.whole(frozen_rows, "frozen_rows", 0, rows - 1), "column": ctl.whole(frozen_columns, "frozen_columns", 0, columns - 1)}
        self._usual_width = self._size(column_width, "column_width")
        self._wanted = ctl.whole(visible_rows, "visible_rows", 1), ctl.whole(visible_columns, "visible_columns", 1)
        ctl.whole(undo_limit, "undo_limit", 1)
        self._engine.set_many(self._sources(data))
        super().__init__(master, **options)
        self._init_state(state)
        self._init_watch()
        self.on_change = on_change
        self.on_merge_loss = on_merge_loss
        self._read_only = bool(read_only)
        self._undo = undo_api.UndoManager(self, limit=undo_limit, merge_ms=0, bind_keys=False)
        self._undone: set[Address] = set()  # what the last undo or redo changed
        self._structure = 0
        self._looks: Looks = ({}, {}, {}, ())
        self._place: Place = ((0, 0), (0, 0), (0, 0))
        self._told: tuple[Rect, Address] = ((0, 0, 0, 0), (0, 0))
        self._home: int | None = None  # the column where Tab started: Enter goes back to it
        self.changed_cells: list[str] = []
        self.problem = ""
        self._override: dict[str, str] | None = None
        self._focused = False
        self._entry: tk.Entry | None = None
        self._edited: Address = (0, 0)
        self._typing = False  # the editor was opened by typing: the arrows end it
        self._drag: _Drag | None = None
        self._hot: tuple[str, int] | None = None
        self._scroll_job: str | None = None
        self._top, self._left = self._frozen["row"], self._frozen["column"]
        self._numbers: dict[tuple[Any, str, int], str] = {}

        self.backing = fieldbox.Edge(self)
        self.view = _View(self, state)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.yview)
        self.hbar = ttk.Scrollbar(self, orient="horizontal", command=self.xview)
        inset = look.px(self, look.Backing.INSET)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.view.grid(row=0, column=0, sticky="nsew", padx=(inset, 0), pady=(inset, 0))
        self.vbar.grid(row=0, column=1, sticky="ns", padx=(0, inset), pady=(inset, 0))
        self.hbar.grid(row=1, column=0, sticky="ew", padx=(inset, 0), pady=(0, inset))
        self.grid_rowconfigure(1, minsize=inset)
        self.grid_columnconfigure(1, minsize=inset)
        self._show_vbar = look.hide_when_not_needed(self.vbar)
        self._show_hbar = look.hide_when_not_needed(self.hbar)
        self.vbar.grid_remove()
        self.hbar.grid_remove()
        self._cuts = table_cells.Cuts(self)
        self.menu = navigation.PopupMenu(self.view)

        aqua = self.tk.call("tk", "windowingsystem") == "aqua"
        for sequence, handler in (("<KeyPress>", self._key), ("<ButtonPress-1>", self._press), ("<Double-Button-1>", self._double),
                                  ("<B1-Motion>", self._dragged), ("<ButtonRelease-1>", self._release), ("<Motion>", self._point),
                                  ("<Leave>", self._point), ("<Button-2>" if aqua else "<Button-3>", self._menu_click), ("<MouseWheel>", self._wheel),
                                  ("<Button-4>", self._wheel), ("<Button-5>", self._wheel), ("<FocusIn>", lambda _event: self._focus_changed(True)),
                                  ("<FocusOut>", lambda _event: self._focus_changed(False))):
            self.view.listen(sequence, handler)
        look.follow(self, self._restyle)
        self._restyle()

    # -- names, sizes and values -----------------------------------------------------------------------

    @staticmethod
    def _size(value: Any, name: str) -> float:
        size = ctl.number(value, name)
        if not LEAST <= size <= 2000:
            raise ValueError(f"{name} must be from {LEAST} to 2000, not {value!r}")
        return size

    def _cell(self, cell: Cell) -> Address:
        rect = self._rect(cell)
        if rect[:2] != rect[2:]:
            raise ValueError(f"one cell is needed, not the range {cell!r}")
        return rect[0], rect[1]

    def _rect(self, place: Range) -> Rect:
        if isinstance(place, tuple) and len(place) in (2, 4) and all(isinstance(part, int) and not isinstance(part, bool) for part in place):
            first, last = place[:2], place[-2:]
            rect = min(first[0], last[0]), min(first[1], last[1]), max(first[0], last[0]), max(first[1], last[1])
        elif isinstance(place, str):
            rect = formulas.parse_range(place)
        else:
            raise ValueError(f"a cell is 'B3' or (2, 1) and a range 'A1:B3' or (0, 0, 2, 1), not {place!r}")
        if rect[0] < 0 or rect[1] < 0 or rect[2] >= self.rows or rect[3] >= self.columns:
            raise ValueError(f"{place!r} is not a cell of the sheet, which has {self.rows} rows and {self.columns} columns")
        return rect

    def _sources(self, data: Any) -> dict[Address, str]:
        """What to type for data handed in: a dict by cell, or rows of values."""
        if data is None:
            return {}
        if isinstance(data, Mapping):
            return {self._cell(cell): _source_of(value) for cell, value in data.items()}
        if isinstance(data, str) or not isinstance(data, Iterable):
            raise TypeError(f"data must be rows of values or a dict by cell, not {type(data).__name__}")
        found = {}
        for number, row in enumerate(data):
            if isinstance(row, str) or not isinstance(row, Iterable):
                raise TypeError(f"row {number} of the data must be a list of values, not {type(row).__name__}")
            found.update({(number, column): _source_of(value) for column, value in enumerate(row)})
        return found

    @property
    def rows(self) -> int:
        return self._engine.rows

    @property
    def columns(self) -> int:
        return self._engine.columns

    def get(self, cell: Cell) -> Any:
        """The value of a cell: a number, text, True or False, ``sheet_formula.CellError``, or None when it is empty."""
        return self._engine.value(*self._cell(cell))

    def source(self, cell: Cell) -> str:
        """What was typed in the cell, such as ``=A1+1``."""
        return self._engine.source(*self._cell(cell))

    def text(self, cell: Cell) -> str:
        """What the cell shows, in its number format."""
        return self._text(self._cell(cell))

    def _text(self, cell: Address) -> str:
        return formulas.format_value(self._engine.value(*cell), self._format(cell)[0])

    def set(self, cell: Cell, value: Any) -> None:
        """Put a value in a cell. Text is taken as typed: ``"=A1*2"`` is a formula, ``"12"`` a number and ``"'12"`` text."""
        self.set_many({cell: value})

    def set_many(self, cells: Mapping[Cell, Any]) -> None:
        """Put values in cells, as one step to undo."""
        self._write("Change", {self._cell(cell): _source_of(value) for cell, value in cells.items()})

    def clear(self, place: Range) -> None:
        """Empty the cells; their formats stay."""
        self._write("Clear", dict.fromkeys(self._engine.filled(self._rect(place)), ""))

    @property
    def value(self) -> dict[str, str]:
        """What was typed in the filled cells, by name. Setting it replaces them all and forgets the undo history."""
        return {formulas.cell_name(*cell): source for cell, source in sorted(self._engine.items())}

    @value.setter
    def value(self, data: Any) -> None:
        self._load(self._sources(data), self.rows, self.columns)

    def _load(self, sources: dict[Address, str], rows: int, columns: int) -> None:
        engine = self._new_engine(rows, columns)
        engine.set_many(sources)
        self.cancel()
        before = self._snapshot()
        old, self._engine = self._engine, engine
        self._installed(old)
        # a merged range that would now hide something, or lies outside, is not merged any more
        self._looks = (*self._looks[:3], tuple(merge for merge in self._looks[3]
                                              if merge[2] < rows and merge[3] < columns and not _covered(sources, (merge,))))
        self._structure += 1
        self._undo.clear()
        self._place = ((0, 0), (0, 0), (0, 0))
        self._finish(self._difference(before), see=True)

    def _new_engine(self, rows: int, columns: int) -> formulas.Engine:
        """The engine for the cells; ``workbook`` has sheets whose engines read each other."""
        return formulas.Engine(rows, columns)

    def _installed(self, old: formulas.Engine) -> None:
        """A new engine has taken the place of ``old``, after the cells were loaded."""

    # -- changes and undo ------------------------------------------------------------------------------

    def _perform(self, name: str, forward: Callable[[], set[Address]], backward: Callable[[], set[Address]], place: Place | None = None) -> None:
        """Do a change and record it. ``forward`` and ``backward`` return the cells that changed; ``place`` is the selection
        after it."""
        before = self._place
        known: dict[Address, Any] = {}  # the values from before a change that was too much work

        def do() -> set[Address]:
            nonlocal known
            self._engine.spoiled = {}  # of an older change, when this one computes nothing
            changed = forward()
            known = self._engine.spoiled
            return changed

        changed = do()
        self._place = after = place or before

        def undo() -> None:
            self._undone, self._place = backward() | self._engine.restore(known), before

        def redo() -> None:
            self._undone, self._place = do(), after

        self._undo.record(name, undo, redo)
        self._finish(changed, see=place is not None)

    def _write(self, name: str, changes: dict[Address, str], formats: Formats | None = None, place: Place | None = None,
               merges: Merges | None = None) -> bool:
        """Type into cells and maybe change the formats and merged ranges, as one step. False when everything is so already."""
        engine = self._engine
        engine.check(changes)
        old_looks = self._looks
        new_looks: Looks = (old_looks[0] if formats is None else formats, old_looks[1], old_looks[2], old_looks[3] if merges is None else merges)
        hidden = _covered(changes, new_looks[3])
        if hidden is not None:
            raise ValueError(f"{formulas.cell_name(*hidden[0])} is hidden in the merged range {_named(hidden[1])}: "
                             f"write to {formulas.cell_name(*hidden[1][:2])}")
        changes = {cell: source for cell, source in changes.items() if source != engine.source(*cell)}
        if new_looks == old_looks:
            new_looks = old_looks
        if not changes and new_looks is old_looks:
            if place is not None:
                self._place = place
                self._tell()
            return False
        old = {cell: engine.source(*cell) for cell in changes}

        def put(sources: dict[Address, str], looks: Looks) -> set[Address]:
            self._looks = looks
            return self._engine.set_many(sources, checked=True)

        self._perform(name, lambda: put(changes, new_looks), lambda: put(old, old_looks), place)
        return True

    def _snapshot(self) -> tuple[dict[Address, str], dict[Address, Any]]:
        return dict(self._engine.items()), dict(self._engine.values())

    def _difference(self, before: tuple[dict[Address, str], dict[Address, Any]]) -> set[Address]:
        sources, values = self._snapshot()
        return {cell for cell in before[0].keys() | sources.keys()
                if before[0].get(cell) != sources.get(cell) or before[1].get(cell) != values.get(cell)}

    def _finish(self, changed: set[Address], see: bool = False) -> None:
        """Show a change and tell about it."""
        self._measure()
        self._place = tuple((min(row, self.rows - 1), min(column, self.columns - 1)) for row, column in self._place)  # type: ignore[assignment]
        if see:
            self._see_cell(self._place[2])
        if changed:
            self.changed_cells = [formulas.cell_name(*cell) for cell in sorted(changed)]
            self.event_generate("<<Changed>>")
            if look.alive(self):  # a handler may have destroyed the sheet
                self._changed()
        self._tell()

    def _changed(self) -> None:
        if self._silent:
            return
        cells = self.changed_cells
        for callback in list(self._watchers):
            callback()
        if self.on_change is not None:
            self.on_change(cells)

    @property
    def can_undo(self) -> bool:
        return self._undo.can_undo

    @property
    def can_redo(self) -> bool:
        return self._undo.can_redo

    @property
    def undo_count(self) -> int:
        return len(self._undo)

    def undo(self) -> bool:
        return self._history(self._undo.undo)

    def redo(self) -> bool:
        return self._history(self._undo.redo)

    def clear_undo(self) -> None:
        """Forget the history, for example after the program has filled the sheet."""
        self._undo.clear()

    def _history(self, step: Callable[[], bool]) -> bool:
        self.cancel()
        clip = self._clip()
        if clip is not None and clip.owner() is self:
            clip.cut = False  # the cells that were cut may be back
        if not step():
            return False
        self._finish(self._undone, see=True)
        return True

    # -- merged cells ------------------------------------------------------------------------------------

    @property
    def merges(self) -> list[str]:
        """The merged ranges by name, such as ``["A1:C1"]``, from the top left."""
        return [_named(merge) for merge in self._looks[3]]

    def _span(self, cell: Address) -> Rect:
        """The range that a cell is part of: its merged range, or itself."""
        return next((merge for merge in self._looks[3] if _inside(merge, cell)), (*cell, *cell))

    def _anchor(self, cell: Address) -> Address:
        return self._span(cell)[:2]

    def _lost_by_merge(self, rect: Rect) -> list[Address]:
        """The cells that merging a range would empty; ValueError when it cannot be merged."""
        if rect[:2] == rect[2:]:
            raise ValueError(f"one cell cannot be merged: {formulas.cell_name(*rect[:2])}")
        other = next((merge for merge in self._looks[3] if _overlap(merge, rect)), None)
        if other is not None and other != rect:
            raise ValueError(f"{_named(rect)} overlaps the merged range {_named(other)}")
        if other is None and len(self._looks[3]) >= MAX_MERGES:
            raise ValueError(f"the sheet cannot have more than {MAX_MERGES} merged ranges")
        return [cell for cell in self._engine.filled(rect) if cell != rect[:2]]

    def merge(self, place: Range) -> bool:
        """Make one cell of a range, as one step. The top left cell keeps what it holds and the others are emptied; when some
        of them hold something ``on_merge_loss`` is asked first. False when it says no. ValueError for a single cell and for
        a range that overlaps another merged one."""
        rect = self._rect(place)
        lost = self._lost_by_merge(rect)
        if lost and self.on_merge_loss is not None:
            if self.on_merge_loss(_named(rect), [formulas.cell_name(*cell) for cell in lost]) is False or not look.alive(self):
                return False
            lost = self._lost_by_merge(self._rect(place))  # the sheet may be another one now
        if rect not in self._looks[3]:
            self.cancel()
            self._write("Merge cells", dict.fromkeys(lost, ""), merges=tuple(sorted((*self._looks[3], rect))))
        return True

    def unmerge(self, place: Range) -> bool:
        """Split the merged ranges that share a cell with ``place``, as one step. False when there are none."""
        rect = self._rect(place)
        kept = tuple(merge for merge in self._looks[3] if not _overlap(merge, rect))
        if len(kept) == len(self._looks[3]):
            return False
        self.cancel()
        self._write("Unmerge cells", {}, merges=kept)
        return True

    def _merge_chosen(self, merging: bool) -> None:
        rect = self.selection
        if (self.merge if merging else self.unmerge)(rect) and look.alive(self):
            self._choose((rect[:2], rect[2:], rect[:2]), see=False)

    # -- rows and columns --------------------------------------------------------------------------------

    def insert_rows(self, at: int, count: int = 1) -> None:
        """Put empty rows before row ``at`` (from 0; the number of rows adds them at the end). References follow."""
        self._restructure("row", at, count, True)

    def insert_columns(self, at: int, count: int = 1) -> None:
        self._restructure("column", at, count, True)

    def delete_rows(self, at: int, count: int = 1) -> None:
        """Take rows out. A formula that reads a cell of them shows ``#REF!``; ranges get shorter."""
        self._restructure("row", at, count, False)

    def delete_columns(self, at: int, count: int = 1) -> None:
        self._restructure("column", at, count, False)

    def _restructure(self, axis: str, at: int, count: int, inserting: bool) -> None:
        lost: dict[Address, str] = {}
        before = self._looks

        def change(insert: bool) -> set[Address]:
            shot = self._snapshot()
            gone = (self._engine.insert if insert else self._engine.delete)(axis, at, count)
            self._structure += 1  # not when it was refused
            if insert is inserting:
                lost.clear()
                lost.update(gone)
                self._looks = self._looks_along(before, axis, at, count, insert)
            else:
                self._engine.set_many(lost, checked=True)
                self._looks = before
            return self._difference(shot)

        self.cancel()
        self._perform(f"{'Insert' if inserting else 'Delete'} {axis}s", lambda: change(inserting), lambda: change(not inserting))

    @staticmethod
    def _looks_along(looks: Looks, axis: str, at: int, count: int, inserting: bool) -> Looks:
        """The formats and sizes after rows or columns came or went."""
        rows = axis == "row"
        span = formulas.inserted(at, count, formulas.MAX_ROWS if rows else formulas.MAX_COLUMNS) if inserting else formulas.deleted(at, count)
        formats: Formats = {}
        for (rect, key), value in looks[0].items():
            place = span(rect[0], rect[2]) if rows else span(rect[1], rect[3])
            if place is not None:
                now = (place[0], rect[1], place[1], rect[3]) if rows else (rect[0], place[0], rect[2], place[1])
                formats.pop((now, key), None)  # two ranges may have become the same: the later one counts
                formats[now, key] = value
        sizes = {place[0]: size for index, size in looks[1 if rows else 2].items() if (place := span(index, index)) is not None}
        merges = []
        for rect in looks[3]:
            place = span(rect[0], rect[2]) if rows else span(rect[1], rect[3])
            if place is not None:
                now = (place[0], rect[1], place[1], rect[3]) if rows else (rect[0], place[0], rect[2], place[1])
                if now[:2] != now[2:]:  # what is down to one cell is not merged any more
                    merges.append(now)
        return (formats, sizes if rows else looks[1], looks[2] if rows else sizes, tuple(sorted(merges)))

    def resize(self, rows: int, columns: int) -> None:
        """Change how many rows and columns there are. Those with something in them cannot go."""
        old = self.rows, self.columns

        def change(size: tuple[int, int]) -> set[Address]:
            formulas.Engine._check_size(*size)
            outside = next((merge for merge in self._looks[3] if merge[2] >= size[0] or merge[3] >= size[1]), None)
            if outside is not None:
                raise ValueError(f"the sheet cannot be {size[0]} by {size[1]}: {_named(outside)} is merged")
            changed = self._engine.resize(*size)
            self._structure += 1
            return changed

        if (rows, columns) != old:
            self.cancel()
            self._perform("Resize", lambda: change((rows, columns)), lambda: change(old))

    def _scale(self) -> float:
        return self.view.px(100) / 100

    def _sizes(self, axis: str) -> dict[int, float]:
        """The rows or columns with a size of their own, also the one whose border is dragged."""
        sizes, drag = self._looks[1 if axis == "row" else 2], self._drag
        if drag is None or drag.wanted is None or drag.kind != f"{axis}-border" or drag.structure != self._structure:
            return sizes
        return {**sizes, drag.index: drag.wanted}

    def column_width(self, column: int) -> float:
        return self._sizes("column").get(ctl.whole(column, "column", 0, self.columns - 1), self._usual_width)

    def row_height(self, row: int) -> float:
        height = self._sizes("row").get(ctl.whole(row, "row", 0, self.rows - 1))
        return self._row_px / self._scale() if height is None else height

    def set_column_width(self, column: int, width: float) -> None:
        self._set_size("column", ctl.whole(column, "column", 0, self.columns - 1), self._size(width, "width"))

    def set_row_height(self, row: int, height: float) -> None:
        self._set_size("row", ctl.whole(row, "row", 0, self.rows - 1), self._size(height, "height"))

    def _with_size(self, looks: Looks, axis: str, index: int, size: float | None) -> Looks:
        """The looks with another size for one row or column; None is the usual size."""
        sizes = dict(looks[1 if axis == "row" else 2])
        sizes.pop(index, None)
        if size is not None:
            sizes[index] = size
        return (looks[0], sizes, looks[2], looks[3]) if axis == "row" else (looks[0], looks[1], sizes, looks[3])

    def _set_size(self, axis: str, index: int, size: float | None) -> None:
        """Change a size as a step."""
        old = self._looks
        new = self._with_size(old, axis, index, size)

        def put(looks: Looks) -> set[Address]:
            self._looks = looks
            return set()

        if new != old:
            self._perform(f"{axis.capitalize()} size", lambda: put(new), lambda: put(old))
        else:
            self._finish(set())

    def fit_column(self, column: int) -> None:
        """Make a column as wide as its longest text; of a very long column the first cells count."""
        ctl.whole(column, "column", 0, self.columns - 1)
        found = self._engine.filled((0, column, self.rows - 1, column))[:FITTED]
        texts = [formulas.column_name(column), *(self._text(cell).replace("\n", " ")[:1000] for cell in found
                                                 if self._span(cell)[1] == self._span(cell)[3])]  # not those over several columns
        wide = max(self._font.measure(text) for text in texts) + 2 * self._pad + self.view.px(4)
        self._set_size("column", column, max(LEAST, min(2000, math.ceil(wide / self._scale()))))

    @property
    def frozen_rows(self) -> int:
        """How many rows at the top stay in view."""
        return min(self._frozen["row"], self.rows - 1)

    @frozen_rows.setter
    def frozen_rows(self, count: int) -> None:
        self._frozen["row"] = ctl.whole(count, "frozen_rows", 0, self.rows - 1)
        self.view.invalidate()

    @property
    def frozen_columns(self) -> int:
        return min(self._frozen["column"], self.columns - 1)

    @frozen_columns.setter
    def frozen_columns(self, count: int) -> None:
        self._frozen["column"] = ctl.whole(count, "frozen_columns", 0, self.columns - 1)
        self.view.invalidate()

    # -- formats ---------------------------------------------------------------------------------------

    @property
    def formats(self) -> Formats:
        """The formats by range and kind (``number`` or ``align``); where two overlap the later one counts."""
        return dict(self._looks[0])

    def set_format(self, place: Range, number: str | None = None, align: str | None = None) -> None:
        """Give a range a number format (``general``, ``0.00``, ``#,##0``, ``0%``, ``0.00E+00``, ``"$"0.00``) or an alignment
        (``left``, ``center``, ``right``, or ``auto``: numbers at the right, text at the left). What is not given stays."""
        rect, formats = self._rect(place), self._looks[0]
        if number is None and align is None:
            raise ValueError("set_format needs a number format or an alignment")
        if align is not None and align not in ALIGNS:
            raise ValueError(f"align must be one of {', '.join(ALIGNS)}, not {align!r}")
        if number is not None:
            formats = with_format(formats, rect, "number", formulas.check_format(number))
        if align is not None:
            formats = with_format(formats, rect, "align", align)
        self._write("Format", {}, formats)

    def format_of(self, cell: Cell) -> tuple[str, str]:
        """The number format and the alignment of a cell."""
        return self._format(self._cell(cell))

    def _format(self, cell: Address, formats: Formats | None = None) -> tuple[str, str]:
        found = dict(PLAIN)
        for (rect, key), value in (self._looks[0] if formats is None else formats).items():
            if _inside(rect, cell):
                found[key] = value
        return found["number"], found["align"]

    def _formats_in(self, rect: Rect) -> list[tuple[Rect, str, str]]:
        """The formats of a range, by the place in it."""
        return [(_moved(part, -rect[0], -rect[1]), key, value) for (other, key), value in self._looks[0].items()
                if (part := _overlap(other, rect)) is not None]

    # -- selection ---------------------------------------------------------------------------------------

    @property
    def active(self) -> str:
        """The name of the cell that the keyboard works on; in a merged range its top left cell."""
        return formulas.cell_name(*self._anchor(self._place[2]))

    @property
    def selection(self) -> Rect:
        """The chosen range: first row, first column, last row, last column. It holds each merged range that it touches."""
        (row, column), (far_row, far_column), _active = self._place
        return _expanded((min(row, far_row), min(column, far_column), max(row, far_row), max(column, far_column)), self._looks[3])

    def select(self, place: Range) -> None:
        """Choose a cell or a range; its first cell becomes the active one and is shown."""
        rect = self._rect(place)
        self._choose((rect[:2], rect[2:], rect[:2]))

    def select_all(self) -> None:
        self._choose(((0, 0), (self.rows - 1, self.columns - 1), self._place[2]), see=False)

    def _choose(self, place: Place, see: bool = True) -> None:
        self._place, self._home = place, None
        if see:
            self._see_cell(place[2])
        self._tell()

    def _tell(self) -> None:
        """Draw, and send ``<<SelectionChanged>>`` when the selection is not what was last told."""
        if not look.alive(self):
            return
        self.view.invalidate()
        now = self.selection, self._anchor(self._place[2])
        if now != self._told:
            self._told = now
            self.event_generate("<<SelectionChanged>>")

    def _go(self, row: int, column: int, extend: bool = False) -> None:
        """Move the active cell, or with ``extend`` the far corner of the selection."""
        row, column = max(0, min(row, self.rows - 1)), max(0, min(column, self.columns - 1))
        if not extend:
            self._choose(((row, column), (row, column), (row, column)))
            return
        anchor, far, active = self._place
        self._home = None
        self._place = anchor, (row, column), active
        self._see(row if row != far[0] else None, column if column != far[1] else None)
        self._tell()

    # -- editing -----------------------------------------------------------------------------------------

    @property
    def read_only(self) -> bool:
        """Whether the user cannot change anything."""
        return self._read_only

    @read_only.setter
    def read_only(self, on: bool) -> None:
        self._read_only = bool(on)
        if on:
            self.cancel()
        self.view.invalidate()

    @property
    def editor(self) -> tk.Entry | None:
        """The entry that lies over the cell while it is edited."""
        return self._entry

    @property
    def editing(self) -> bool:
        return self._entry is not None

    def edit(self, text: str | None = None) -> bool:
        """Open the editor on the active cell with what was typed in it, or with ``text`` in its place."""
        if self.read_only or not self.enabled:
            return False
        if self._entry is not None:
            return True
        self._edited, self._typing = self._anchor(self._place[2]), text is not None
        self._see_cell(self._edited)
        entry = self._entry = tk.Entry(self.view, relief="flat", borderwidth=0)
        self._style_entry()
        entry.insert(0, self._engine.source(*self._edited) if text is None else text)
        entry.icursor("end")
        entry.xview_moveto(1.0)
        keys: list[tuple[str, int, int]] = [("<Return>", 1, 0), ("<KP_Enter>", 1, 0), ("<Shift-Return>", -1, 0), ("<Tab>", 0, 1), ("<Shift-Tab>", 0, -1)]
        if self.tk.call("tk", "windowingsystem") == "x11":
            keys.append(("<ISO_Left_Tab>", 0, -1))
        if self._typing:
            keys += [("<Up>", -1, 0), ("<Down>", 1, 0), ("<Left>", 0, -1), ("<Right>", 0, 1)]
        for sequence, rows, columns in keys:
            entry.bind(sequence, partial(self._edit_key, rows, columns, "Return" in sequence or "Enter" in sequence, "Tab" in sequence))
        entry.bind("<Escape>", self._edit_escape)
        entry.bind("<KeyRelease>", lambda _event: self._place_entry())
        entry.bind("<FocusOut>", self._edit_left)
        self._place_entry()
        entry.focus_set()
        self.view.invalidate()
        return True

    def commit(self) -> bool:
        """Take what is in the editor. False when the cell cannot hold it: the editor then stays open."""
        if self._entry is None:
            return True
        text, cell = self._entry.get(), self._edited
        try:
            self._engine.check({cell: text})
        except ValueError as error:
            self._refuse(str(error))
            return False
        self._close_entry()
        formats, value = None, None if formulas.is_formula(text) else formulas.read_input(text)
        if text.rstrip().endswith("%") and isinstance(value, int | float) and self._format(cell)[0] == "general":
            places = len(text.partition(".")[2].rstrip("% "))  # 12.5% is to look like that
            formats = with_format(self._looks[0], (*cell, *cell), "number", f"0.{'0' * min(places, 20)}%" if places else "0%")
        self._write("Typing", {cell: text}, formats)
        return True

    def cancel(self) -> None:
        """Close the editor and leave the cell as it was."""
        if self._entry is not None:
            self._close_entry()

    def _close_entry(self) -> None:
        entry, self._entry = self._entry, None
        assert entry is not None
        if str(self.tk.call("focus")) == str(entry):
            self.view.focus_set()  # Tk would give the keyboard to the window
        entry.destroy()
        self.view.invalidate()

    def _edit_key(self, rows: int, columns: int, enter: bool, tab: bool, _event: tk.Event) -> str:
        if self.commit() and look.alive(self):
            self._step(rows, columns, enter, tab)
        return "break"

    def _edit_escape(self, _event: tk.Event) -> str:
        self.cancel()
        return "break"

    def _edit_left(self, _event: tk.Event) -> None:
        if self._entry is not None and not self.commit():  # a text that no cell can hold is dropped, not left behind
            self.cancel()

    def _step(self, rows: int, columns: int, enter: bool = False, tab: bool = False) -> None:
        """Move on after an edit or a key. Enter goes back to the column where Tab began, to fill row after row."""
        column = self._place[2][1]
        home = self._home
        row, beside = self._beyond(self._place[2], rows, columns)
        if enter and home is not None:
            column, beside = home, home
        self._go(row, beside)
        if tab:
            self._home = column if home is None else home

    def _beyond(self, cell: Address, rows: int, columns: int) -> Address:
        """The cell one step from ``cell``, past the merged range that it is in."""
        top, left, bottom, right = self._span(cell)
        return (bottom + rows if rows > 0 else top + rows if rows < 0 else cell[0],
                right + columns if columns > 0 else left + columns if columns < 0 else cell[1])

    def _style_entry(self) -> None:
        if self._entry is None:
            return
        p = self._colours()
        line = look.style_colour(self, "focus", p["accent"])
        self._entry.configure(background=p["surface"], foreground=p["text"], insertbackground=p["text"], selectbackground=p["accent"],
                              selectforeground=p["accent_text"], highlightthickness=self.view.px(2), highlightcolor=line, highlightbackground=line,
                              font=self._font)

    def _place_entry(self) -> None:
        """Lay the editor over its cell, wider when the text needs it; when the cell is scrolled away, at the edge nearest to it."""
        if self._entry is None:
            return
        row, column = self._edited
        width, height = self._extent()
        box = self.cell_box(self._edited)
        top, left, bottom, right = self._span(self._edited)
        wide = self._columns_axis.offset(right + 1) - self._columns_axis.offset(left)
        high = self._rows_axis.offset(bottom + 1) - self._rows_axis.offset(top)
        if box is not None:
            x, y, wide, high = box[0], box[1], box[2] - box[0], box[3] - box[1]
        else:
            x = self._x(column) if column < self._frozen_now("column") else self._body_x() if column < self._left else width - wide
            y = self._y(row) if row < self._frozen_now("row") else self._body_y() if row < self._top else height - high
            x, y = max(self._head_w, min(x, width - wide)), max(self._head_h, min(y, height - high))
        needed = self._font.measure(self._entry.get()[:2000]) + 4 * self._pad
        self._entry.place(x=x - 1, y=y - 1, width=max(min(max(wide, needed), width - x), self.view.px(40)) + 1, height=high + 1)

    # -- asked by the user -----------------------------------------------------------------------------

    def _refuse(self, reason: str) -> None:
        self.problem = reason
        self.bell()
        self.event_generate("<<Refused>>")

    def _attempt(self, act: Callable[..., Any], *arguments: Any, reading: bool = False) -> None:
        """Do what the user asked for, unless the sheet is only to be read; say so when it is not possible."""
        if not self.enabled:  # an entry of a menu that was open
            return
        if self.read_only and not reading:
            self._refuse("the sheet is read only")
            return
        try:
            act(*arguments)
        except ValueError as error:
            self._refuse(str(error))

    def _whole(self, axis: str) -> bool:
        """Whether the selection is made of whole rows or columns."""
        top, left, bottom, right = self.selection
        return (left, right) == (0, self.columns - 1) if axis == "row" else (top, bottom) == (0, self.rows - 1)

    def _insert_or_delete(self, inserting: bool, axis: str = "") -> None:
        axis = axis or ("column" if self._whole("column") and not self._whole("row") else "row")
        top, left, bottom, right = self.selection
        at, count = (top, bottom - top + 1) if axis == "row" else (left, right - left + 1)
        self._restructure(axis, at, count, inserting)

    # -- fill --------------------------------------------------------------------------------------------

    def fill(self, source: Range, target: Range) -> None:
        """Fill ``target``, which holds ``source`` and is longer in one direction, from ``source``: numbers with equal steps,
        dates and numbered texts go on, everything else is repeated, and the references of formulas move along."""
        given, wanted = self._rect(source), self._rect(target)
        down = given[1] == wanted[1] and given[3] == wanted[3]
        if _overlap(given, wanted) != given or not (down or (given[0] == wanted[0] and given[2] == wanted[2])):
            raise ValueError(f"target must hold source and be longer in one direction: {source!r} and {target!r}")
        if given == wanted:
            return
        merged = next((merge for merge in self._looks[3] if _overlap(merge, wanted)), None)
        if merged is not None:
            raise ValueError(f"merged cells cannot be filled: unmerge {_named(merged)} first")
        start, end = (given[0], given[2]) if down else (given[1], given[3])
        first, last = (wanted[0], wanted[2]) if down else (wanted[1], wanted[3])
        filled_rows, filled_columns = self._engine.extent()
        lines = range(given[1], min(given[3], filled_columns) + 1) if down else range(given[0], min(given[2], filled_rows) + 1)  # past those all is empty
        if len(lines) * (last - first + 1) > MAX_CELLS:
            raise ValueError(f"cannot fill more than {MAX_CELLS} cells")
        length, changes = end - start + 1, {}
        for line in lines:
            sources = [self._engine.source(*((spot, line) if down else (line, spot))) for spot in range(start, end + 1)]
            for backwards, count in ((False, last - end), (True, start - first)):
                series = formulas.continue_series(sources, count, backwards) if count else []
                for number in range(count):
                    spot = start - 1 - number if backwards else end + 1 + number
                    place = length - 1 - number % length if backwards else number % length
                    away = spot - (start + place)
                    text = series[number] if series else formulas.shift(sources[place], away if down else 0, 0 if down else away)
                    changes[(spot, line) if down else (line, spot)] = text
        place = (given[:2], given[2:], self._place[2] if _inside(wanted, self._place[2]) else given[:2])
        corners = (wanted[:2], wanted[2:], place[2])
        self._write("Fill", changes, self._filled_formats(given, wanted, down), corners)

    def _filled_formats(self, given: Rect, wanted: Rect, down: bool) -> Formats:
        """The formats after a fill: those of the source, repeated like the cells."""
        copied, more = self._formats_in(given), []
        axis = 0 if down else 1
        length = given[axis + 2] - given[axis] + 1
        for first, last in ((wanted[axis], given[axis] - 1), (given[axis + 2] + 1, wanted[axis + 2])):
            if first > last:
                continue
            part = (first, given[1], last, given[3]) if down else (given[0], first, given[2], last)
            more += _plain(part)
            for rect, key, value in copied:
                if rect[axis] == 0 and rect[axis + 2] == length - 1:  # the same all along: one range does
                    stretched = (first, given[1] + rect[1], last, given[1] + rect[3]) if down else (given[0] + rect[0], first, given[0] + rect[2], last)
                    more.append((stretched, key, value))
                    continue
                for turn in range((first - given[axis]) // length, (last - given[axis]) // length + 1):
                    away = given[axis] + turn * length
                    tile = _overlap(_moved(rect, away if down else given[0], given[1] if down else away), part)
                    if tile is not None:
                        more.append((tile, key, value))
        return with_formats(self._looks[0], more)

    def _fill_selection(self, down: bool) -> None:
        """Ctrl+D and Ctrl+R: the first rows (or columns) of the selection that hold something fill the rest of it."""
        rect = self.selection
        first, last = (rect[0], rect[2]) if down else (rect[1], rect[3])
        filled = {cell[0 if down else 1] for cell in self._engine.filled(rect)}
        end = first
        while end + 1 in filled and end < last:
            end += 1
        if end == last:
            end = first
        self.fill((first, rect[1], end, rect[3]) if down else (rect[0], first, rect[2], end), rect)

    # -- the clipboard -----------------------------------------------------------------------------------

    def _clip(self) -> _Clip | None:
        return self._root().__dict__.get(CLIP)

    def copy(self) -> None:
        """Put the selection on the clipboard as tab separated text, as it is shown. A sheet of this application pastes
        the formulas and formats. Of whole rows and columns the part that holds something is taken."""
        self._copy(False)

    def cut(self) -> None:
        """Copy the selection and empty it. Pasting it takes the references to it along."""
        self._copy(True)
        self._write("Cut", dict.fromkeys(self._engine.filled(self.selection), ""))

    def _copy(self, cut: bool) -> None:
        top, left, bottom, right = rect = self.selection
        filled = self._engine.filled(rect)
        whole = self._whole("column"), self._whole("row")
        if whole[0]:
            bottom = max((row for row, _column in filled), default=top)
        if whole[1]:
            right = max((column for _row, column in filled), default=left)
        rect = _expanded((top, left, bottom, right), self._looks[3])
        top, left, bottom, right = rect
        if _area(rect) > MAX_CELLS:
            raise ValueError(f"cannot copy {_area(rect)} cells: the most is {MAX_CELLS}")
        formats, numbers = self._formats_in(rect), dict[Address, str]()
        for part, key, value in formats:
            if key == "number":
                numbers.update(dict.fromkeys(self._engine.filled(_moved(part, top, left)), value))
        known = {cell: formulas.format_value(self._engine.value(*cell), numbers.get(cell, PLAIN["number"])) for cell in filled}
        text = write_table([known.get((row, column), "") for column in range(left, right + 1)] for row in range(top, bottom + 1))
        sources = {(row - top, column - left): self._engine.source(row, column) for row, column in filled}
        merges = [_moved(merge, -top, -left) for merge in self._looks[3] if _overlap(merge, rect)]
        self._root().__dict__[CLIP] = _Clip(text, weakref.ref(self), rect, sources, formats, merges, cut, self._structure, whole)
        self.clipboard_clear()
        self.clipboard_append(text)

    def paste(self, text: str | None = None) -> bool:
        """Put what was copied, or tab separated ``text``, at the selection; a selection that is a multiple of it is filled,
        but whole columns are not repeated downwards and whole rows not to the right. False when there is nothing to paste, ValueError when it does not fit."""
        clip = None
        if text is None:
            try:
                text = self.clipboard_get()
            except tk.TclError:  # empty, or no text
                text = ""
            clip = self._clip()
            if clip is not None and clip.text != text:
                clip = None  # another program has copied since
        if clip is None:
            table = read_table(text)
            if not table:
                return False
            height, width = len(table), max(map(len, table))
            sources = {(row, column): cell for row, line in enumerate(table) for column, cell in enumerate(line)}
        else:
            height, width = clip.rect[2] - clip.rect[0] + 1, clip.rect[3] - clip.rect[1] + 1
            sources = clip.sources
        top, left, bottom, right = selected = self.selection
        alone = (height, width) == (1, 1) and selected in self._looks[3]  # one value into a merged cell
        if alone:
            bottom, right = top, left
        down, across = 1, 1
        if not (clip and clip.cut):
            high = height if clip and clip.whole[0] else bottom - top + 1
            wide = width if clip and clip.whole[1] else right - left + 1
            down, across = high // height, wide // width
            if not down or not across or high % height or wide % width:
                down = across = 1
        dest = (top, left, top + height * down - 1, left + width * across - 1)
        if dest[2] >= self.rows or dest[3] >= self.columns:
            raise ValueError(f"{height} rows and {width} columns do not fit at {formulas.cell_name(top, left)}: "
                             f"the sheet has {self.rows} rows and {self.columns} columns")
        if _area(dest) > MAX_CELLS:
            raise ValueError(f"cannot paste into {_area(dest)} cells: the most is {MAX_CELLS}")
        changes = dict.fromkeys(self._engine.filled(dest), "")
        more = [] if clip is None else _plain(dest)
        own = self._engine.name if clip is not None and clip.owner() is self else None  # also means ``Own!A1``
        for tile_row in range(top, dest[2] + 1, height):
            for tile_column in range(left, dest[3] + 1, width):
                for (row, column), source in sources.items():
                    if clip is not None:
                        rows, columns = tile_row - clip.rect[0], tile_column - clip.rect[1]
                        source = formulas.moved(source, clip.rect, rows, columns, own, own) if clip.cut else formulas.shift(source, rows, columns)
                    changes[tile_row + row, tile_column + column] = source
                if clip is not None:
                    more += [(_moved(rect, tile_row, tile_column), key, value) for rect, key, value in clip.formats]
        formats = with_formats(self._looks[0], more)
        moving = clip is not None and clip.cut and clip.owner() is self and clip.structure == self._structure
        merges = self._looks[3]
        if moving:
            merges = tuple(merge for merge in merges if _overlap(merge, clip.rect) != merge)  # they go along
        if not alone:
            cut_through = next((merge for merge in merges if _overlap(merge, dest) not in (None, merge)), None)
            if cut_through is not None:
                raise ValueError(f"the paste would cut the merged range {_named(cut_through)}")
            merges = tuple(merge for merge in merges if not _overlap(merge, dest))
            if clip is not None and clip.merges:
                if len(merges) + down * across * len(clip.merges) > MAX_MERGES:
                    raise ValueError(f"the sheet cannot have more than {MAX_MERGES} merged ranges")
                merges = tuple(sorted([*merges, *(_moved(merge, tile_row, tile_column) for tile_row in range(top, dest[2] + 1, height)
                                                 for tile_column in range(left, dest[3] + 1, width) for merge in clip.merges)]))
        if moving:
            follow = self._engine.after_move(clip.rect, top - clip.rect[0], left - clip.rect[1])
            changes.update({cell: source for cell, source in follow.items() if not _inside(dest, cell)})
        self._engine.check(changes)
        if clip is not None and clip.cut:  # from now on it is a copy of the cells at their new place
            clip.sources = {cell: changes[top + cell[0], left + cell[1]] for cell in sources}
            clip.rect, clip.cut = dest, False
        self._write("Paste", changes, formats, (dest[:2], dest[2:], dest[:2]), merges)
        return True

    # -- files -------------------------------------------------------------------------------------------

    def read_csv(self, target: Any, delimiter: str = ",", encoding: str = "utf-8-sig", formulas_too: bool = True) -> int:
        """Replace the cells with those of a CSV file (a path or an open file) and return how many rows it has. The sheet grows
        when it must; formats stay and the undo history is forgotten. Cells are read as if typed. Without ``formulas_too``
        a cell that starts with ``=`` is text. ValueError when the file cannot be read; the sheet is then as it was."""
        grid_export.check_delimiter(delimiter)
        if isinstance(target, str | os.PathLike):
            with open(target, encoding=encoding, newline="") as handle:
                data = handle.read()
        elif hasattr(target, "read"):
            data = target.read()
            data = data.decode(encoding) if isinstance(data, bytes) else data
        else:
            raise ValueError(f"target must be a path or an open file, not {target!r}")
        sources: dict[Address, str] = {}
        count = width = 0
        try:
            for count, line in enumerate(csv.reader(io.StringIO(data, newline=""), delimiter=delimiter), 1):
                if count > formulas.MAX_ROWS:
                    raise ValueError(f"the file has more than {formulas.MAX_ROWS} rows")
                width = max(width, len(line))
                for column, text in enumerate(line):
                    if text:
                        sources[count - 1, column] = formulas.text_source(text) if text[0] == "=" and not formulas_too else text
        except csv.Error as error:
            raise ValueError(f"the file is not CSV: {error}") from error
        self._load(sources, max(self.rows, count), max(self.columns, width))
        return count

    def write_csv(self, target: Any, delimiter: str = ",", encoding: str = "utf-8", formulas_too: bool = False, formatted: bool = False,
                  safe: bool = True) -> int:
        """Write the cells from A1 to the last filled ones to a path or an open text file; returns how many rows.

        The values are written; with ``formulas_too`` what was typed, which ``read_csv`` reads back unchanged, and with
        ``formatted`` the texts that are shown. ``safe`` puts an apostrophe before a text that another spreadsheet would run as
        a formula. A file that exists is replaced once the new one is complete."""
        grid_export.check_delimiter(delimiter)
        rows, columns = self._engine.extent()
        if rows * columns > 10 * MAX_CELLS:
            raise ValueError(f"cannot write {rows} rows of {columns} columns: the most is {10 * MAX_CELLS} cells")

        def text_of(cell: Address) -> str:
            value = self._engine.value(*cell)
            if value is None or formulas_too:
                return self._engine.source(*cell)
            text = self._text(cell) if formatted else _source_of(value) if isinstance(value, int | float) else str(value)
            return grid_export.safe_text(text) if safe and isinstance(value, str) else text

        def write(handle: Any) -> None:
            for row in range(rows):
                handle.write(grid_export.line_of([text_of((row, column)) for column in range(columns)], delimiter) + "\r\n")

        if isinstance(target, str | os.PathLike):
            grid_export.write_file(target, write, encoding)
        elif hasattr(target, "write"):
            write(target)
        else:
            raise ValueError(f"target must be a path or a file open for writing, not {target!r}")
        return rows

    # -- the keyboard ------------------------------------------------------------------------------------

    def _key(self, event: tk.Event) -> str | None:
        key, state = event.keysym, event.state if isinstance(event.state, int) else 0
        if key.startswith("KP_") and not event.char:
            key = key[3:]
        control, shift = bool(state & CONTROL), bool(state & SHIFT)
        if key in ("Tab", "ISO_Left_Tab"):
            return self._tab(shift or key == "ISO_Left_Tab", control)
        if not self.enabled:
            return None
        if state & ALT and shift and key in ("Left", "Right", "Up", "Down"):
            self._attempt(self._grow, key)
            return "break"
        target = self._target(key, control, self._place[1] if shift else self._place[2])
        if target is not None:
            self._go(*target, extend=shift)
        elif key == "Menu" or (key == "F10" and shift):
            self._open_menu()
        elif control:
            return self._shortcut(key, state)
        elif key in ("Return", "KP_Enter"):
            self._step(-1 if shift else 1, 0, enter=True)
        elif key == "F2":
            self._attempt(self.edit)
        elif key in ("Delete", "BackSpace"):
            self._attempt(self.clear, self.selection)
        elif key == "space" and shift:
            self._choose_whole("row")
        elif state & (ALT | COMMAND):
            return None  # Alt (Command on macOS) with a key belongs to the menu
        elif len(event.char) == 1 and event.char.isprintable():
            self._attempt(self.edit, event.char)
        else:
            return None
        return "break"

    def _tab(self, back: bool, control: bool) -> str | None:
        if not control:
            if not self.enabled:
                return None
            self._step(0, -1 if back else 1, tab=True)
            return "break"
        other = self.view.tk_focusPrev() if back else self.view.tk_focusNext()
        if other is not None:
            other.focus_set()
        return "break"

    def _target(self, key: str, control: bool, base: Address) -> Address | None:
        """Where a key that moves goes from ``base``."""
        row, column = base
        step = {"Left": (0, -1), "Right": (0, 1), "Up": (-1, 0), "Down": (1, 0)}.get(key)
        if step is not None:
            if not control:
                return self._beyond(base, *step)
            top, left, bottom, right = self._span(base)  # a jump starts at the side of a merged cell that it leaves
            return self._jump((bottom if step[0] > 0 else top if step[0] < 0 else row,
                               right if step[1] > 0 else left if step[1] < 0 else column), *step)
        if key in ("Prior", "Next"):
            page = max(1, self._last_full("row") - self._top)
            return row + (page if key == "Next" else -page), column
        if key == "Home":
            return (0, 0) if control else (row, 0)
        if key == "End":
            if control:
                rows, columns = self._engine.extent()
                return max(0, rows - 1), max(0, columns - 1)
            return row, max((column for _row, column in self._engine.filled((row, 0, row, self.columns - 1))), default=0)
        return None

    def _jump(self, base: Address, rows: int, columns: int) -> Address:
        """The end of a run of filled cells, or the next filled cell, or the edge of the sheet."""
        axis = 0 if rows else 1
        way, spot, size = rows + columns, base[axis], (self.rows, self.columns)[axis]
        line = (0, base[1], self.rows - 1, base[1]) if rows else (base[0], 0, base[0], self.columns - 1)
        filled = [cell[axis] for cell in self._engine.filled(line)]
        known = set(filled)
        if spot in known and spot + way in known:
            while spot + way in known:
                spot += way
        else:
            ahead = [other for other in filled if (other - spot) * way > 0]
            spot = (min(ahead) if way > 0 else max(ahead)) if ahead else (size - 1 if way > 0 else 0)
        return (spot, base[1]) if rows else (base[0], spot)

    def _choose_whole(self, axis: str) -> None:
        top, left, bottom, right = self.selection
        corners = ((top, 0), (bottom, self.columns - 1)) if axis == "row" else ((0, left), (self.rows - 1, right))
        self._choose((*corners, self._place[2]), see=False)

    def _shortcut(self, key: str, state: int) -> str | None:
        letter = key.lower()
        if key == "space":
            self._choose_whole("column")
        elif key in ("plus", "equal", "KP_Add"):
            self._attempt(self._insert_or_delete, True)
        elif key in ("minus", "KP_Subtract"):
            self._attempt(self._insert_or_delete, False)
        elif letter == "a":
            self.select_all()
        elif letter == "c":
            self._attempt(self.copy, reading=True)
        elif letter == "x":
            self._attempt(self.cut)
        elif letter == "v":
            self._attempt(self.paste)
        elif letter in ("d", "r"):
            self._attempt(self._fill_selection, letter == "d")
        elif letter in ("z", "y"):
            redo = letter == "y" or bool(state & SHIFT) or (key == "Z" and not state & LOCK)
            self._attempt(self.redo if redo else self.undo)
        else:
            return None
        return "break"

    def _grow(self, key: str) -> None:
        row, column = self._place[2]
        if key in ("Left", "Right"):
            self.set_column_width(column, max(LEAST, min(2000, self.column_width(column) + (STEP if key == "Right" else -STEP))))
        else:
            self.set_row_height(row, max(LEAST, min(2000, self.row_height(row) + (STEP if key == "Down" else -STEP))))

    # -- the menu ----------------------------------------------------------------------------------------

    def _menu_click(self, event: tk.Event) -> str | None:
        if not self.enabled or not self.commit() or not look.alive(self):
            return None
        kind, row, column = self._hit(event.x, event.y)
        self.view.focus_set()
        rect = self.selection
        if kind == "cell" and not _inside(rect, (row, column)):
            self._go(*self._anchor((row, column)))
        elif kind.startswith("column") and not (self._whole("column") and rect[1] <= column <= rect[3]):
            self._choose(((0, column), (self.rows - 1, column), (self._top, column)), see=False)
        elif kind.startswith("row") and not (self._whole("row") and rect[0] <= row <= rect[2]):
            self._choose(((row, 0), (row, self.columns - 1), (row, self._left)), see=False)
        self._open_menu(event.x_root, event.y_root)
        return "break"

    def _open_menu(self, x: int | None = None, y: int | None = None) -> None:
        item, rect, free = navigation.MenuItem, self.selection, not self.read_only

        def ask(act: Callable[..., Any], *arguments: Any, reading: bool = False) -> Callable[[], None]:
            return lambda: self._attempt(act, *arguments, reading=reading)

        found: list[Any] = [item("Cut", ask(self.cut), shortcut="Ctrl+X", enabled=free), item("Copy", ask(self.copy, reading=True), shortcut="Ctrl+C"),
                            item("Paste", ask(self.paste), shortcut="Ctrl+V", enabled=free), item("Clear", ask(self._clear_chosen), shortcut="Del", enabled=free), "-"]
        for axis, size in (("row", rect[2] - rect[0] + 1), ("column", rect[3] - rect[1] + 1)):
            most, now = (formulas.MAX_ROWS, self.rows) if axis == "row" else (formulas.MAX_COLUMNS, self.columns)
            found += [item(f"Insert {axis}s", ask(self._insert_or_delete, True, axis), enabled=free and now + size <= most),
                      item(f"Delete {axis}s", ask(self._insert_or_delete, False, axis), enabled=free and size < now)]
        merged = any(_overlap(merge, rect) for merge in self._looks[3])
        found += ["-", item("Merge cells", ask(self._merge_chosen, True), enabled=free and not merged and _area(rect) > 1),
                  item("Unmerge cells", ask(self._merge_chosen, False), enabled=free and merged)]
        self.menu.items = found
        if x is not None and y is not None:
            self.menu.open_at(x, y)
            return
        box = self.cell_box(self._place[2]) or (self._head_w, self._head_h, 0, self._head_h)
        self.menu.open_at(self.view.winfo_rootx() + box[0], self.view.winfo_rooty() + box[3])
        self.menu.move(1)

    def _clear_chosen(self) -> None:
        self.clear(self.selection)

    # -- the mouse ---------------------------------------------------------------------------------------

    def _column_at(self, x: int) -> int:
        inside = x - self._head_w
        if x >= self._body_x():
            inside = x - self._body_x() + self._columns_axis.offset(self._left)
        return self._columns_axis.at(inside)

    def _row_at(self, y: int) -> int:
        inside = y - self._head_h
        if y >= self._body_y():
            inside = y - self._body_y() + self._rows_axis.offset(self._top)
        return self._rows_axis.at(inside)

    def _hit(self, x: int, y: int) -> tuple[str, int, int]:
        """What is at a place: ``corner``, ``column``, ``row``, their ``-border``, ``handle`` or ``cell``, with row and column."""
        row, column, grip = self._row_at(y), self._column_at(x), self.view.px(GRIP)
        if x < self._head_w and y < self._head_h:
            return "corner", 0, 0
        if y < self._head_h:
            kind, index = self._near("column", x, self._column_at, grip)
            return kind, 0, index
        if x < self._head_w:
            kind, index = self._near("row", y, self._row_at, grip)
            return kind, index, 0
        box = self._handle_box()
        if box is not None and box[0] - 2 <= x <= box[2] + 2 and box[1] - 2 <= y <= box[3] + 2:
            return "handle", row, column
        return "cell", row, column

    def _near(self, axis: str, position: int, at: Callable[[int], int], grip: int) -> tuple[str, int]:
        """The heading at a place, or the border that it is close to: the one at the end of a row or column."""
        index, start, place = at(position), self._head_w if axis == "column" else self._head_h, self._x if axis == "column" else self._y
        lines = self._columns_axis if axis == "column" else self._rows_axis
        end = place(index) + lines.of(index)
        if abs(position - end) <= grip:
            return f"{axis}-border", index
        if position - place(index) < grip and position - grip >= start:
            return f"{axis}-border", at(position - grip)
        return axis, index

    def _press(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        if not self.commit():
            if self._entry is not None:
                self._entry.focus_set()
            return "break"
        if not look.alive(self):
            return "break"
        kind, row, column = self._hit(event.x, event.y)
        extend = bool(isinstance(event.state, int) and event.state & SHIFT)
        anchor, active = self._place[0], self._place[2]
        pointer = (event.x, event.y)
        if kind.endswith("-border"):
            if not self.read_only:
                axis, index = (kind.removesuffix("-border"), column if kind.startswith("column") else row)
                lines = self._columns_axis if axis == "column" else self._rows_axis
                self._drag = _Drag(kind, index, event.x if axis == "column" else event.y, lines.of(index), pointer, structure=self._structure)
        elif kind == "corner":
            self.select_all()
        elif kind == "column":
            first = (0, anchor[1] if extend else column)
            self._drag = _Drag(kind, column, pointer=pointer)
            self._choose((first, (self.rows - 1, column), active if extend else (min(self._top, self.rows - 1) if not self.frozen_rows else 0, column)), see=False)
        elif kind == "row":
            first = (anchor[0] if extend else row, 0)
            self._drag = _Drag(kind, row, pointer=pointer)
            self._choose((first, (row, self.columns - 1), active if extend else (row, self._left if not self.frozen_columns else 0)), see=False)
        elif kind == "handle":
            self._drag = _Drag("fill", pointer=pointer)
        else:
            self._drag = _Drag("cell", pointer=pointer)
            self._go(*((row, column) if extend else self._anchor((row, column))), extend)
        self.view.invalidate()
        return None

    def _double(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        kind, row, column = self._hit(event.x, event.y)
        if kind == "cell" and self._anchor((row, column)) == self._anchor(self._place[2]):
            self._attempt(self.edit)
        elif kind == "column-border":
            self._attempt(self.fit_column, column)
        elif kind == "row-border":
            self._attempt(self._set_size, "row", row, None)
        else:
            return self._press(event)
        return "break"

    def _dragged(self, event: tk.Event) -> None:
        if self._drag is None or not self.enabled:
            return
        self._drag.pointer = (event.x, event.y)
        self._drag_to()
        if self._scroll_job is None and self._outside():
            self._scroll_job = look.later(self, self._autoscroll, 60)

    def _outside(self) -> bool:
        """Whether the pointer of a drag over cells is outside them, so that the view is to move."""
        if self._drag is None or self._drag.kind.endswith("-border"):
            return False
        (x, y), (width, height) = self._drag.pointer, self._extent()
        return (self._drag.kind != "row" and not self._head_w <= x < width) or (self._drag.kind != "column" and not self._head_h <= y < height)

    def _under_pointer(self) -> Address:
        """The cell under the pointer; past an edge the next one that is not in view."""
        assert self._drag is not None
        (x, y), (width, height) = self._drag.pointer, self._extent()
        row = self._last_full("row") + 1 if y >= height else self._row_at(y)
        column = self._last_full("column") + 1 if x >= width else self._column_at(x)
        if y < self._head_h:
            row = self._top - 1 if self._top > self._frozen_now("row") else 0
        if x < self._head_w:
            column = self._left - 1 if self._left > self._frozen_now("column") else 0
        return min(row, self.rows - 1), min(column, self.columns - 1)

    def _drag_to(self) -> None:
        drag = self._drag
        assert drag is not None
        if drag.kind.endswith("-border"):
            axis = drag.kind.removesuffix("-border")
            size = drag.size + drag.pointer[axis == "row"] - drag.start
            drag.wanted = self._dragged_size(size)
            self._measure()
            return
        row, column = self._under_pointer()
        anchor, _far, active = self._place
        if drag.kind == "column":
            self._place = anchor, (self.rows - 1, column), active
            self._see(None, column)
        elif drag.kind == "row":
            self._place = anchor, (row, self.columns - 1), active
            self._see(row, None)
        elif drag.kind == "fill":
            drag.target = self._stretched(row, column)
            self._see(row, column)
        elif (row, column) != self._place[1]:
            self._go(row, column, True)
        self._tell()

    def _dragged_size(self, pixels: int) -> float:
        size = max(LEAST, min(2000, pixels / self._scale()))
        return round(size) if abs(size - round(size)) < 1e-9 else size

    def _stretched(self, row: int, column: int) -> Rect | None:
        """The selection made longer to reach a cell, in the direction where it is farther away."""
        top, left, bottom, right = self.selection
        down, across = max(top - row, row - bottom, 0), max(left - column, column - right, 0)
        if not down and not across:
            return None
        return (min(top, row), left, max(bottom, row), right) if down >= across else (top, min(left, column), bottom, max(right, column))

    def _autoscroll(self) -> None:
        self._scroll_job = None
        if self._outside():
            self._drag_to()
            if look.alive(self):
                self._scroll_job = look.later(self, self._autoscroll, 60)

    def _release(self, event: tk.Event) -> None:
        drag, self._drag = self._drag, None
        if self._scroll_job is not None:
            look.cancel_later(self, self._scroll_job)
            self._scroll_job = None
        if drag is None:
            return
        self.view.invalidate()
        if drag.kind.endswith("-border"):
            axis = drag.kind.removesuffix("-border")
            if drag.wanted is not None and drag.structure == self._structure:
                self._set_size(axis, drag.index, drag.wanted)
        elif drag.kind == "fill" and drag.target is not None:
            self._attempt(self.fill, self.selection, drag.target)
        if look.alive(self):
            self._point(event)

    def _point(self, event: tk.Event) -> None:
        """Follow the pointer: its shape says what a press would do, and the modern style lights a heading."""
        if self._drag is not None:
            return
        width, height = self._extent()
        kind, row, column = self._hit(event.x, event.y) if self.enabled and 0 <= event.x < width and 0 <= event.y < height else ("", 0, 0)
        cursor = {"column-border": "sb_h_double_arrow", "row-border": "sb_v_double_arrow", "handle": "crosshair"}.get(kind, "")
        if (kind.endswith("-border") and self.read_only) or kind == "":
            cursor = ""
        if str(self.view.cget("cursor")) != cursor:
            self.view.configure(cursor=cursor)
        hot = ("column", column) if kind.startswith("column") else ("row", row) if kind.startswith("row") else None
        if hot != self._hot:
            self._hot = hot
            if not self.view.classic:
                self.view.invalidate()

    def _wheel(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        number = getattr(event, "num", 0)
        step = -1 if number == 4 or (number != 5 and event.delta > 0) else 1
        before = (self._top, self._left)
        if isinstance(event.state, int) and event.state & SHIFT:
            self.xview("scroll", step, "units")
        else:
            self.yview("scroll", step * WHEEL_ROWS, "units")
        return "break" if (self._top, self._left) != before else None

    # -- scrolling and places ------------------------------------------------------------------------------

    def _extent(self) -> tuple[int, int]:
        width, height = self.view.winfo_width(), self.view.winfo_height()
        return (width, height) if width > 1 and height > 1 else (int(self.view.cget("width")), int(self.view.cget("height")))

    def _frozen_now(self, axis: str) -> int:
        """How many rows or columns are frozen: fewer than asked for when they would leave no room for the others."""
        lines, head, size = ((self._rows_axis, self._head_h, self._extent()[1]) if axis == "row" else (self._columns_axis, self._head_w, self._extent()[0]))
        count = self.frozen_rows if axis == "row" else self.frozen_columns
        room = size - head - 2 * lines.size
        return count if lines.offset(count) <= room else min(count, lines.at(max(0, room)))

    def _body_x(self) -> int:
        """Where the columns that scroll begin."""
        return self._head_w + self._columns_axis.offset(self._frozen_now("column"))

    def _body_y(self) -> int:
        return self._head_h + self._rows_axis.offset(self._frozen_now("row"))

    def _x(self, column: int) -> int:
        if column < self._frozen_now("column"):
            return self._head_w + self._columns_axis.offset(column)
        return self._body_x() + self._columns_axis.offset(column) - self._columns_axis.offset(self._left)

    def _y(self, row: int) -> int:
        if row < self._frozen_now("row"):
            return self._head_h + self._rows_axis.offset(row)
        return self._body_y() + self._rows_axis.offset(row) - self._rows_axis.offset(self._top)

    def cell_box(self, cell: Cell) -> tuple[int, int, int, int] | None:
        """Where a cell is drawn in ``view``: left, top, right, bottom. None when it is not in view."""
        top, left, bottom, right = self._span(self._cell(cell))  # a merged cell is where its range is
        rows, columns = self._shown_part("row", top, bottom), self._shown_part("column", left, right)
        if rows is None or columns is None:
            return None
        x, y = self._x(columns[0]), self._y(rows[0])
        width, height = self._extent()
        if x >= width or y >= height:
            return None
        return (x, y, self._x(columns[1]) + self._columns_axis.of(columns[1]), self._y(rows[1]) + self._rows_axis.of(rows[1]))

    def _shown_part(self, axis: str, first: int, last: int) -> tuple[int, int] | None:
        """The first and last of these rows or columns that are not scrolled away behind the frozen ones."""
        frozen, start = self._frozen_now(axis), self._top if axis == "row" else self._left
        if frozen <= first < start:
            first = start
        if frozen <= last < start:
            last = frozen - 1
        return (first, last) if first <= last else None

    @property
    def first_row(self) -> int:
        """The first row of those that scroll, from 0."""
        self._hold()
        return self._top

    @property
    def first_column(self) -> int:
        self._hold()
        return self._left

    def _last_full(self, axis: str) -> int:
        """The last row or column that is wholly in view."""
        lines, first, room = self._room(axis)
        return max(first, min(lines.count - 1, lines.at(lines.offset(first) + room) - 1 if lines.offset(lines.count) - lines.offset(first) > room else lines.count - 1))

    def _room(self, axis: str) -> tuple[_Axis, int, int]:
        """The rows or columns, the first one that scrolls, and the pixels there are for those that do."""
        width, height = self._extent()
        if axis == "row":
            return self._rows_axis, self._top, height - self._body_y()
        return self._columns_axis, self._left, width - self._body_x()

    def _furthest(self, axis: str) -> int:
        """The first one in view when the view is at the end."""
        lines, _first, room = self._room(axis)
        return max(self._frozen_now(axis), lines.first_from(lines.offset(lines.count) - max(room, 1)))

    def _hold(self) -> None:
        """Keep the view inside the sheet."""
        self._top = max(self._frozen_now("row"), min(self._top, self._furthest("row")))
        self._left = max(self._frozen_now("column"), min(self._left, self._furthest("column")))

    def yview(self, *args: Any) -> tuple[float, float] | None:
        """As the ``yview`` of a Tk widget: ``moveto`` a fraction or ``scroll`` by units (rows) or pages."""
        return self._scrolled("row", args)

    def xview(self, *args: Any) -> tuple[float, float] | None:
        return self._scrolled("column", args)

    def _scrolled(self, axis: str, args: tuple[Any, ...]) -> tuple[float, float] | None:
        self._hold()
        lines, first, _room = self._room(axis)
        start = self._frozen_now(axis)
        total = lines.count - start
        if not args:
            last = self._last_full(axis) + 1
            return (first - start) / total, 1.0 if first >= self._furthest(axis) else min(1.0, (last - start) / total)
        if args[0] == "moveto":
            first = start + round(float(args[1]) * total)
        else:
            first += int(args[1]) * (max(1, self._last_full(axis) - first) if args[2] == "pages" else 1)
        if axis == "row":
            self._top = first
        else:
            self._left = first
        self._hold()
        self.view.invalidate()
        return None

    def see(self, cell: Cell) -> None:
        """Scroll so that a cell is in view."""
        self._see_cell(self._cell(cell))

    def _see_cell(self, cell: Address) -> None:
        """Show a cell, or as much of its merged range as fits, the top left first."""
        top, left, bottom, right = self._span(cell)
        if (top, left) != (bottom, right):
            self._see(bottom, right)
        self._see(top, left)

    def _see(self, row: int | None, column: int | None) -> None:
        self._hold()
        for axis, index in (("row", row), ("column", column)):
            lines, first, room = self._room(axis)
            if index is None or index < self._frozen_now(axis):
                continue
            if index >= first:
                index = max(first, min(index, lines.first_from(lines.offset(index + 1) - max(room, 1))))
            if axis == "row":
                self._top = index
            else:
                self._left = index
        self.view.invalidate()

    # -- layout and drawing ------------------------------------------------------------------------------

    def _measure(self) -> None:
        """Turn the sizes into pixels; after a change of the sizes, the font or the number of rows."""
        px, scale = self.view.px, self._scale()
        self._font = look.font(self.view)
        self._pad = px(6)
        self._row_px = max(px(24), look.line_height(self.view) + px(8))
        self._head_h = self._row_px
        self._head_w = max(px(32), self._font.measure("0" * len(str(self.rows))) + 2 * self._pad)
        self._rows_axis = _Axis(self.rows, self._row_px, {index: max(1, round(size * scale)) for index, size in self._sizes("row").items() if index < self.rows})
        self._columns_axis = _Axis(self.columns, max(1, round(self._usual_width * scale)),
                                   {index: max(1, round(size * scale)) for index, size in self._sizes("column").items() if index < self.columns})
        self.view.invalidate()

    def _colours(self) -> dict[str, str]:
        return look.colours(self, self._override)

    def apply_palette(self, palette: dict[str, str]) -> None:
        """The designer gives the control the colours of the preview."""
        self._override = dict(palette)
        self.view.apply_palette(palette)
        self._restyle()

    def _restyle(self) -> None:
        surface = self._colours()["surface"]
        tk.Frame.configure(self, background=surface)
        for bar in (self.vbar, self.hbar):
            fieldbox.paint_bar(bar, surface)
        self._cuts.reset()
        self._numbers.clear()
        self._measure()
        self.view.configure(width=self._head_w + min(self._wanted[1], self.columns) * self._columns_axis.size,
                            height=self._head_h + min(self._wanted[0], self.rows) * self._row_px)
        self._style_entry()
        self._edge()

    def _edge(self) -> None:
        p = self._colours()
        self.backing.paint(p["surface"], *look.field_edge(self, p, self._focused and self.enabled and not paint.shape_of(self).classic))

    def _focus_changed(self, focused: bool) -> None:
        self._focused = focused
        self._edge()
        self.view.invalidate()

    def _apply_enabled(self) -> None:
        self.cancel()
        self.menu.close()
        self._drag = self._hot = None
        self._measure()  # a border that was dragged goes back
        self.view.configure(state="normal" if self.enabled else "disabled", cursor="")
        self._edge()

    def focus_set(self) -> None:
        self.view.focus_set()

    def focus_force(self) -> None:
        self.view.focus_force()

    def _spans(self, axis: str) -> list[tuple[int, int, int]]:
        """The rows or columns in view: number, start and end in pixels."""
        width, height = self._extent()
        lines, first, _room = self._room(axis)
        limit, place, found = height if axis == "row" else width, self._y if axis == "row" else self._x, []
        for index in range(self._frozen_now(axis)):
            start = place(index)
            found.append((index, start, start + lines.of(index)))
        at = place(first)
        while first < lines.count and at < limit:
            found.append((first, at, at + lines.of(first)))
            at = found[-1][2]
            first += 1
        return found

    def _paint(self, width: int, height: int, palette: dict[str, str]) -> None:
        view = self.view
        self._hold()
        self._show_vbar(*map(str, self.yview() or (0, 1)))
        self._show_hbar(*map(str, self.xview() or (0, 1)))
        rows, columns = self._spans("row"), self._spans("column")
        view.create_rectangle(0, 0, width, height, fill=palette["surface"], width=0, tags="ground")
        if not rows or not columns:  # there is no room for a cell
            self._place_entry()
            return
        if self.enabled:
            self._paint_chosen(rows, columns, palette)
        end_x, end_y = min(columns[-1][2], width), min(rows[-1][2], height)
        line = palette["window"] if view.classic else palette["border"]
        for _index, _start, end in rows:
            view.create_line(self._head_w, end - 1, end_x, end - 1, fill=line, tags="rule")
        for _index, _start, end in columns:
            view.create_line(end - 1, self._head_h, end - 1, end_y, fill=line, tags="rule")
        merged = self._paint_merges(rows, columns, palette) if self._looks[3] else []
        self._paint_cells(rows, columns, palette, merged)
        frozen = view.ink(palette, "text_muted")
        if self._frozen_now("row"):
            view.create_line(self._head_w, self._body_y() - 1, end_x, self._body_y() - 1, fill=frozen, tags="frozen")
        if self._frozen_now("column"):
            view.create_line(self._body_x() - 1, self._head_h, self._body_x() - 1, end_y, fill=frozen, tags="frozen")
        if self.enabled:
            self._paint_outline(rows, columns, palette)
        self._paint_headings(rows, columns, palette)
        self._place_entry()

    @staticmethod
    def _stretch(spans: list[tuple[int, int, int]], first: int, last: int) -> tuple[int, int] | None:
        """From where to where the numbers from ``first`` to ``last`` are in view."""
        inside = [span for span in spans if first <= span[0] <= last]
        return (inside[0][1], inside[-1][2]) if inside else None

    def _paint_chosen(self, rows: list[tuple[int, int, int]], columns: list[tuple[int, int, int]], palette: dict[str, str]) -> None:
        top, left, bottom, right = self.selection
        down, across = self._stretch(rows, top, bottom), self._stretch(columns, left, right)
        if (top, left, bottom, right) != self._span(self._place[2]) and down and across:
            fill = look.chosen(self, palette, self._focused or self.editing)[0]
            self.view.create_rectangle(across[0], down[0], across[1], down[1], fill=fill, width=0, tags="selection")
        span = self._span(self._place[2])
        down, across = self._stretch(rows, span[0], span[2]), self._stretch(columns, span[1], span[3])
        if down and across:
            self.view.create_rectangle(across[0], down[0], across[1], down[1], fill=palette["surface"], width=0, tags="active")

    def _paint_merges(self, rows: list[tuple[int, int, int]], columns: list[tuple[int, int, int]],
                      palette: dict[str, str]) -> list[tuple[Rect, tuple[int, int, int, int]]]:
        """Cover the lines inside the merged cells that are in view; returns those ranges and where they are."""
        in_view = (rows[0][0], columns[0][0], rows[-1][0], columns[-1][0])
        selected, active, found = self.selection, self._span(self._place[2]), []
        for merge in self._looks[3]:
            if not _overlap(merge, in_view):
                continue
            down, across = self._stretch(rows, merge[0], merge[2]), self._stretch(columns, merge[1], merge[3])
            if not down or not across:
                continue
            chosen = self.enabled and merge != active and selected != active and _overlap(merge, selected) is not None
            fill = look.chosen(self, palette, self._focused or self.editing)[0] if chosen else palette["surface"]
            self.view.create_rectangle(across[0], down[0], across[1] - 1, down[1] - 1, fill=fill, width=0, tags="merge")
            found.append((merge, (across[0], down[0], across[1], down[1])))
        return found

    def _paint_cells(self, rows: list[tuple[int, int, int]], columns: list[tuple[int, int, int]], palette: dict[str, str],
                     merged: list[tuple[Rect, tuple[int, int, int, int]]]) -> None:
        in_view = (rows[0][0], columns[0][0], rows[-1][0], columns[-1][0])
        formats = {place: value for place, value in self._looks[0].items()
                   if _overlap(place[0], in_view) or any(_inside(place[0], merge[:2]) for merge, _box in merged)}
        hidden = {(row, column) for merge, _box in merged for row, *_ in rows if merge[0] <= row <= merge[2]
                  for column, *_ in columns if merge[1] <= column <= merge[3]}
        view, rect, active = self.view, self.selection, self._anchor(self._place[2])
        ink, danger = view.ink(palette), view.ink(palette, "danger")
        chosen_ink = look.chosen(self, palette, self._focused or self.editing)[1]

        def put(row: int, column: int, left: int, top: int, right: int, bottom: int) -> None:
            value = self._engine.value(row, column)
            if value is None or value == "":
                return
            number, align = self._format((row, column), formats)
            numeric = isinstance(value, int | float) and not isinstance(value, bool)
            if align == "auto":
                align = "right" if numeric else "left" if isinstance(value, str) else "center"
            room = right - left - 2 * self._pad
            if numeric:
                text = self._number(value, number, room)
            else:
                text = self._cuts.cut(formulas.value_text(value)[: max(room, 1) + 1].replace("\r\n", " ").replace("\n", " "), max(room, 1))
            colour = danger if isinstance(value, formulas.CellError) else ink
            if self.enabled and (row, column) != active and _inside(rect, (row, column)) and (colour == ink or view.classic):
                colour = chosen_ink
            x, anchor = {"left": (left + self._pad, "w"), "right": (right - self._pad, "e"), "center": ((left + right) // 2, "center")}[align]
            view.create_text(x, (top + bottom) // 2, text=text, anchor=anchor, font=self._font, fill=colour, tags="cell")  # type: ignore[arg-type]

        for row, top, bottom in rows:
            for column, left, right in columns:
                if (row, column) not in hidden:
                    put(row, column, left, top, right, bottom)
        for merge, box in merged:
            put(merge[0], merge[1], *box)

    def _number(self, value: int | float, pattern: str, room: int) -> str:
        """A number in ``room`` pixels. One without a format loses digits after the point; else ``###`` says that it does not
        fit, as a number that is cut would read as another one."""
        key = (value, pattern, room)
        found = self._numbers.get(key)
        if found is not None:
            return found
        text, wide = formulas.format_value(value, pattern), self._font.measure
        if wide(text) > room and pattern == "general":
            shorter = (f"{value:.{digits}g}".upper() for digits in range(15, 0, -1))  # 1.2E+06 is as wide as 1234568
            best = next((found for found in shorter if wide(found) <= room), "")
            text = best if best and (isinstance(value, float) or "E" in best) else text
        if wide(text) > room:
            text = "#" * max(1, room // max(1, wide("#")))
        if len(self._numbers) > 5000:
            self._numbers.clear()
        self._numbers[key] = text
        return text

    def _handle_box(self) -> tuple[int, int, int, int] | None:
        """Where the fill handle is, when it shows."""
        if self.read_only or not self.enabled or self.editing:
            return None
        bottom, right = self.selection[2:]
        box = self.cell_box((bottom, right))
        size = self.view.px(9 if self.view.classic else 7)
        return (box[2] - size + 1, box[3] - size + 1, box[2] + 1, box[3] + 1) if box is not None else None

    def _paint_outline(self, rows: list[tuple[int, int, int]], columns: list[tuple[int, int, int]], palette: dict[str, str]) -> None:
        view, rect = self.view, self.selection
        focused = self._focused or self.editing
        colour = look.style_colour(self, "focus", palette["accent"]) if focused else palette["text_muted"]
        thick = view.px(2) if focused else 1
        down, across = self._stretch(rows, rect[0], rect[2]), self._stretch(columns, rect[1], rect[3])
        if down and across:
            shown_rows, shown_columns = {span[0] for span in rows}, {span[0] for span in columns}
            left, right, top, bottom = across[0], across[1] - 1, down[0], down[1] - 1
            for index, shown, line in ((rect[0], shown_rows, (left, top, right, top)), (rect[2], shown_rows, (left, bottom, right, bottom)),
                                       (rect[1], shown_columns, (left, top, left, bottom)), (rect[3], shown_columns, (right, top, right, bottom))):
                if index in shown:  # a side that is scrolled away is not drawn at the edge of the view
                    view.create_line(*line, fill=colour, width=thick, capstyle="projecting", tags="outline")
        box = self._handle_box()
        if box is not None and view.classic:
            view.round_rect(*box, 0, fill=palette["window"], relief="raised", tags="handle")
        elif box is not None:
            view.create_rectangle(*box, fill=colour, outline=palette["surface"], width=1, tags="handle")
        target = self._drag.target if self._drag is not None else None
        if target is not None:
            down, across = self._stretch(rows, target[0], target[2]), self._stretch(columns, target[1], target[3])
            if down and across:
                view.create_rectangle(across[0], down[0], across[1] - 1, down[1] - 1, outline=palette["text_muted"], dash=(4, 2), tags="preview")

    def _paint_headings(self, rows: list[tuple[int, int, int]], columns: list[tuple[int, int, int]], palette: dict[str, str]) -> None:
        rect = self.selection
        for index, left, right in columns:
            self._heading("column", index, (left, 0, right, self._head_h), rect[1] <= index <= rect[3], palette)
        for index, top, bottom in rows:
            self._heading("row", index, (0, top, self._head_w, bottom), rect[0] <= index <= rect[2], palette)
        self._heading("corner", 0, (0, 0, self._head_w, self._head_h), False, palette)

    def _heading(self, axis: str, index: int, box: tuple[int, int, int, int], chosen: bool, palette: dict[str, str]) -> None:
        view, (left, top, right, bottom) = self.view, box
        chosen = chosen and self.enabled
        if view.classic:
            held = self._drag is not None and (self._drag.kind, self._drag.index) == (axis, index)
            press.classic_button(view, left, top, right, bottom, palette, held=held, latched=chosen, corners="none", tags="heading")
        else:
            fill = look.chosen(view, palette)[0] if chosen else palette["hover"] if self._hot == (axis, index) else palette["surface_alt"]
            view.create_rectangle(left, top, right, bottom, fill=fill, width=0, tags="heading")
            view.create_line(left, bottom - 1, right, bottom - 1, fill=palette["border"], tags="rule")
            view.create_line(right - 1, top, right - 1, bottom, fill=palette["border"], tags="rule")
        if axis != "corner":
            text = formulas.column_name(index) if axis == "column" else str(index + 1)
            ink = view.ink(palette, "text" if chosen or view.classic else "text_muted")
            if chosen and look.solid(view) and not view.classic:
                ink = look.chosen(view, palette)[1]
            view.create_text((left + right) // 2, (top + bottom) // 2, text=text, font=self._font, fill=ink, tags=f"{axis}-heading")


__all__ = ["ALIGNS", "MAX_CELLS", "Sheet", "read_table", "write_table"]
