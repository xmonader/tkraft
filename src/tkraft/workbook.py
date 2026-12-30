"""Workbook: several sheets with tabs below them, whose formulas read each other. Standard library only.

    book = Workbook(parent, {"Prices": [["Tea", 2.5], ["Milk", 1.2]], "Order": [["Tea", 4, "=Prices!B1*B1"]]})
    book.sheet("Order").set("D1", "=SUM(C1:C9)")
    book.rename("Prices", "Price list")          # the formulas now read 'Price list'!B1
    book.add("Notes")
    book.on_change = lambda name, cells: print(name, cells)

Each sheet is a ``sheet.Sheet``, with everything that one does; ``book.sheet(name)`` returns it. A formula reads another
sheet as ``Sheet2!A1`` or ``'My sheet'!A1:B3``. Such references are computed again when the other sheet changes, follow
inserted and deleted rows and columns and cells that are cut and pasted within their sheet, follow a new name, and become
``#REF!`` when their sheet is deleted. A circle of formulas across sheets shows ``#CYCLE!`` like one inside a sheet.

There is one undo history for the whole workbook: ``undo`` in any sheet takes back the last step, wherever it was made,
and shows that sheet. Loading cells into a sheet (``value``, ``read_csv``) forgets the whole history.

``<<SheetSelected>>`` is sent when another sheet is shown and ``<<SheetsChanged>>`` when the sheets, their names, order or
colours change. ``<<Refused>>`` is sent when the user asks for something that cannot be done; ``problem`` says why.

Keys: Ctrl+Page Up and Ctrl+Page Down show the sheet before and after, Shift+F11 adds one. On the tab bar the arrows, Home
and End choose a sheet, F2 or Enter renames it, Delete removes it, Ctrl+Left and Ctrl+Right move it and Shift+F10 opens
its menu. A tab can be dragged to another place; a double click renames it.

Names are compared without regard to case. A name has 1 to 31 characters, none of them ``[ ] : * ? / \\``, and does not
start or end with an apostrophe.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from functools import partial
from typing import Any

from . import ctl as ctl
from . import look as look
from . import navigation as navigation
from . import paint as paint
from . import press as press
from . import sheet as sheets
from . import sheet_formula as formulas
from . import undo as undo_api
from .sheet import Sheet

MAX_SHEETS = 255
MAX_NAME = 31
BAD_NAME = "[]:*?/\\"
TAB_COLOURS = (("Accent", "accent"), ("Red", "danger"), ("Green", "success"), ("Amber", "warning"))
TOKENS = tuple(token for _label, token in TAB_COLOURS)

Changes = dict[formulas.Address, str]


# -- engines that read each other ----------------------------------------------------------------------


class _Links:
    """The engines of the sheets of a workbook and the references between them. An engine computes by itself while no
    formula names a sheet. When one does, a change is followed through all of them in one pass, which finds circles.

    Inside ``batch`` nothing is computed until the end, so that a change of several sheets computes each formula once."""

    def __init__(self) -> None:
        self.engines: dict[str, _Engine] = {}
        self.readers: dict[str, formulas._Ranges] = {}  # by the sheet that is read: (engine, cell) of the formulas
        self.references = 0
        self.changed: dict[_Engine, set[formulas.Address]] = {}  # not yet shown
        self._waiting: dict[_Engine, tuple[set[formulas.Address], dict[formulas.Address, Any]]] = {}
        self.depth = 0
        self.computing = False
        self.reads = 0

    def index(self, engine: _Engine, cell: formulas.Address, formula: formulas.Formula, adding: bool) -> None:
        for name, rect in formula.far:
            ranges = self.readers.setdefault(name, formulas._Ranges())
            if adding:
                ranges.add(rect, (engine, cell))  # type: ignore[arg-type]
                self.references += 1
            else:
                ranges.remove(rect, (engine, cell))  # type: ignore[arg-type]
                self.references -= 1

    def queue(self, engine: _Engine, starts: set[formulas.Address], old: Mapping[formulas.Address, Any]) -> None:
        waiting = self._waiting.setdefault(engine, (set(), {}))
        waiting[0].update(starts)
        for cell, value in old.items():
            waiting[1].setdefault(cell, value)

    def read_again(self, name: str) -> None:
        """Compute the formulas that name the sheet ``name``."""
        ranges = self.readers.get(name)
        for family, end in (ranges.all() if ranges else ()):
            for engine, cell in family.readers[end]:  # type: ignore[misc]
                self.queue(engine, {cell}, {})

    @contextmanager
    def batch(self) -> Iterator[None]:
        self.depth += 1
        try:
            yield
        finally:
            self.depth -= 1
            if not self.depth:
                self._settle()

    def _settle(self) -> None:
        waiting, self._waiting = self._waiting, {}
        seeds = {engine: found for engine, found in waiting.items() if engine.links is self}
        if not seeds:
            return
        if self.references:
            self.recalculate(seeds)
        else:
            for engine, (starts, old) in seeds.items():
                self.changed.setdefault(engine, set()).update(formulas.Engine._recalculate(engine, starts, old))

    def recalculate(self, seeds: dict[_Engine, tuple[set[formulas.Address], dict[formulas.Address, Any]]]) -> dict[_Engine, set[formulas.Address]]:
        """What ``Engine._recalculate`` does, over all sheets: a node is an engine with a cell or a range of it."""
        engines = list(self.engines.values())
        for engine in engines:
            engine._totals, engine.spoiled, engine.evaluated = {}, {}, 0
        cells: dict[_Engine, set[formulas.Address]] = {engine: set() for engine in engines}
        rects: dict[_Engine, set[formulas.Rect]] = {engine: set() for engine in engines}
        queue = {engine: set(starts) for engine, (starts, _old) in seeds.items()}
        searches: dict[str, formulas._Search] = {}
        self.reads, self.computing = 0, True
        try:
            while queue:
                engine, new = queue.popitem()
                new -= cells[engine]
                if not new:
                    continue
                found, more = engine._affected(new)
                fresh = found - cells[engine]
                cells[engine] |= found
                rects[engine] |= more
                ranges = self.readers.get(engine.name or "")
                if ranges is None:
                    continue
                search = searches.setdefault(engine.name or "", formulas._Search(ranges))
                for row, column in fresh:
                    for family, end in search.holding(row, column):
                        for reader, cell in family.readers[end]:  # type: ignore[misc]
                            if cell not in cells[reader]:
                                queue.setdefault(reader, set()).add(cell)
            return self._compute(seeds, cells, rects)
        finally:
            self.computing = False

    def _compute(self, seeds: dict[_Engine, tuple[set[formulas.Address], dict[formulas.Address, Any]]],
                 cells: dict[_Engine, set[formulas.Address]], rects: dict[_Engine, set[formulas.Rect]]) -> dict[_Engine, set[formulas.Address]]:
        before: dict[tuple[_Engine, Any], Any] = {}
        for engine, found in cells.items():
            old = seeds.get(engine, (set(), {}))[1]
            before.update({(engine, cell): old[cell] if cell in old else engine._values.get(cell) for cell in found})
        changed: set[Any] = set()
        waiting = {(engine, cell) for engine, cell in before if cell in engine._formulas}

        def needs_of(node: tuple[_Engine, Any]) -> list[Any]:
            engine, part = node
            found = [(engine, need) for need in engine._needs(part, cells[engine], rects[engine])]
            formula = engine._formulas.get(part) if len(part) == 2 else None
            for name, rect in (formula.far if formula is not None else ()):
                other = self.engines.get(name)
                if other is not None:
                    found += [(other, cell) for cell in engine._look(rect, cells[other])]
            return found

        def ready(group: list[Any], needs: dict[Any, list[Any]]) -> None:
            looped = len(group) > 1 or group[0] in needs[group[0]]
            for node in group:
                engine, part = node
                if len(part) == 4:
                    if looped or any(need in changed for need in needs[node]):
                        changed.add(node)
                    continue
                if part in engine._formulas:
                    was = engine._values.get(part)
                    if looped:
                        engine._values[part] = formulas.CellError(formulas.CYCLE, "The cell needs its own result")
                    elif (part in seeds.get(engine, (set(),))[0] or was == formulas.CellError(formulas.CYCLE)
                          or any(need in changed for need in needs[node])):
                        engine._values[part] = engine._evaluate(engine._formulas[part])
                        engine.evaluated += 1
                    waiting.discard(node)
                if not formulas._same(before[node], engine._values.get(part)):
                    changed.add(node)

        try:
            formulas.Engine._in_order([(engine, cell) for engine, found in cells.items() for cell in sorted(found)], needs_of, ready)
        except formulas._TooMuch:
            for (engine, cell), value in before.items():
                engine.spoiled[cell] = value
            for engine, cell in waiting:
                engine._values[cell] = formulas.CellError(formulas.VALUE, f"The formulas need too much work: more than {formulas.MAX_READS} cells to look at")
        result: dict[_Engine, set[formulas.Address]] = {}
        for (engine, cell), value in before.items():
            if not formulas._same(value, engine._values.get(cell)):
                result.setdefault(engine, set()).add(cell)
        for engine, found in result.items():
            self.changed.setdefault(engine, set()).update(found)
        for engine in cells:
            engine._totals = {}
        return result


class _Engine(formulas.Engine):
    """The engine of one sheet of a workbook. Without ``links`` it is a plain one: a sheet that was deleted."""

    links: _Links | None = None

    def _link(self, cell: formulas.Address, formula: formulas.Formula) -> None:
        super()._link(cell, formula)
        if formula.far and self.links is not None:
            self.links.index(self, cell, formula, True)

    def _unlink(self, cell: formulas.Address) -> None:
        formula = self._formulas.get(cell)
        super()._unlink(cell)
        if formula is not None and formula.far and self.links is not None:
            self.links.index(self, cell, formula, False)

    def set_many(self, changes: Mapping[formulas.Address, str], checked: bool = False) -> set[formulas.Address]:
        changed = super().set_many(changes, checked)
        if self.links is not None:
            self.links.changed.setdefault(self, set()).update(changed)
        return changed

    def _recalculate(self, starts: set[formulas.Address], old: dict[formulas.Address, Any]) -> set[formulas.Address]:
        links = self.links
        if links is None:
            return super()._recalculate(starts, old)
        if links.depth:
            links.queue(self, starts, old)
            self.evaluated, self.spoiled = 0, {}
            return set()
        if not links.references:
            changed = super()._recalculate(starts, old)
        else:
            changed = links.recalculate({self: (starts, old)}).get(self, set())
        links.changed.setdefault(self, set()).update(changed)
        return changed

    def _charge(self, reads: int) -> None:
        if self.links is None or not self.links.computing:
            super()._charge(reads)
            return
        self.links.reads += reads
        if self.links.reads > formulas.MAX_READS:
            raise formulas._TooMuch

    def _far(self, sheet: str, rect: formulas.Rect, single: bool) -> formulas._FarArea | formulas.CellError:
        other = self.links.engines.get(sheet.casefold()) if self.links is not None else None
        if other is None:
            return formulas.CellError(formulas.REF, f"there is no sheet called {sheet[:40]}")
        if rect[2] >= other.rows or rect[3] >= other.columns:
            return formulas.CellError(formulas.REF, f"{formulas.cell_name(*rect[2:])} is outside the sheet {sheet[:40]}")
        return formulas._FarArea(rect, single, other)

    def resize(self, rows: int, columns: int) -> set[formulas.Address]:
        if self.links is None:
            return super().resize(rows, columns)
        with self.links.batch():
            changed = super().resize(rows, columns)
            self.links.read_again(self.name or "")
        return changed

    def _restructure(self, axis: str, span: formulas.Span, growth: int, same: Callable[[int, int], bool]) -> dict[formulas.Address, str]:
        links = self.links
        if links is None:
            return super()._restructure(axis, span, growth, same)
        with links.batch():
            for cell, formula in self._formulas.items():
                links.index(self, cell, formula, False)
            lost = super()._restructure(axis, span, growth, same)  # which links the formulas at their new places
            links.read_again(self.name or "")
        return lost

    def join(self, links: _Links, name: str) -> None:
        self.links, self.name = links, name.casefold()
        links.engines[self.name] = self
        with links.batch():
            for cell, formula in self._formulas.items():
                if formula.far:
                    links.index(self, cell, formula, True)
            links.queue(self, set(self._formulas), {})
            links.read_again(self.name)

    def leave(self) -> None:
        links, name = self.links, self.name
        assert links is not None and name is not None
        with links.batch():
            for cell, formula in self._formulas.items():
                if formula.far:
                    links.index(self, cell, formula, False)
            del links.engines[name]
            links.changed.pop(self, None)
            self.links = self.name = None
            links.read_again(name)

    def rename(self, name: str) -> None:
        links, old = self.links, self.name
        assert links is not None and old is not None
        with links.batch():
            del links.engines[old]
            self.name = name.casefold()
            links.engines[self.name] = self
            links.read_again(old)
            links.read_again(self.name)


# -- one sheet -----------------------------------------------------------------------------------------


class _Log:
    """What a sheet of a workbook has in place of its own undo history: it records in that of the workbook."""

    def __init__(self, book: Workbook, sheet: _Sheet) -> None:
        self.book, self.sheet = book, sheet

    def record(self, name: str, undo: Callable[[], Any], redo: Callable[[], Any]) -> None:
        if self.sheet in self.book._sheets:  # not one that was deleted, which the program still holds
            self.book._record(name, self.sheet, undo, redo)

    def clear(self) -> None:
        self.book.clear_undo()

    @property
    def can_undo(self) -> bool:
        return self.book.can_undo

    @property
    def can_redo(self) -> bool:
        return self.book.can_redo

    def __len__(self) -> int:
        return len(self.book._undo)


class _Sheet(Sheet):
    """A sheet in a workbook: one undo history for all, and references between them that follow."""

    title = ""
    colour: str | None = None

    def __init__(self, book: Workbook, data: Any, **options: Any) -> None:
        self.book = book
        super().__init__(book._body, data, **options)
        self._undo = _Log(book, self)  # type: ignore[assignment]

    def _new_engine(self, rows: int, columns: int) -> formulas.Engine:
        return _Engine(rows, columns)

    def _installed(self, old: formulas.Engine) -> None:
        assert isinstance(old, _Engine) and isinstance(self._engine, _Engine)
        links = old.links
        if links is not None:
            old.leave()
            self._engine.join(links, self.title)

    def undo(self) -> bool:
        return self.book.undo()

    def redo(self) -> bool:
        return self.book.redo()

    def _finish(self, changed: set[formulas.Address], see: bool = False) -> None:
        links = self.book._links
        if links.depth:  # shown when all sheets are computed
            links.changed.setdefault(self._engine, set()).update(changed)  # type: ignore[arg-type]
            return
        super()._finish(changed | links.changed.pop(self._engine, set()), see)  # type: ignore[call-overload]
        self.book._flush()

    def _changed(self) -> None:
        super()._changed()
        if not self._silent and look.alive(self):
            self.book._sheet_changed(self, self.changed_cells)

    def _restructure(self, axis: str, at: int, count: int, inserting: bool) -> None:
        book = self.book
        if self not in book._sheets:  # a deleted sheet that the program still holds: nothing reads it
            super()._restructure(axis, at, count, inserting)
            return
        self._engine._check_part(axis, at, count, inserting)
        most = formulas.MAX_ROWS if axis == "row" else formulas.MAX_COLUMNS
        span = formulas.inserted(at, count, most) if inserting else formulas.deleted(at, count)
        own = self.title.casefold()
        others = book._rewrites(lambda other, source: formulas._along(source, axis, span, own, other.title.casefold()), skip=self)
        book._cancel_all()
        name = f"{'Insert' if inserting else 'Delete'} {axis}s"
        with book._undo.group(name), book._links.batch():
            super()._restructure(axis, at, count, inserting)
            book._apply(name, others)
        book._settle()

    def paste(self, text: str | None = None) -> bool:
        clip = self._clip()
        moving = None
        if text is None and clip is not None and clip.cut and clip.owner() is self and clip.structure == self._structure:
            try:
                moving = clip.rect if self.clipboard_get() == clip.text else None
            except tk.TclError:
                moving = None
        if moving is None:
            return super().paste(text)
        book, own = self.book, self.title.casefold()
        rows, columns = self.selection[0] - moving[0], self.selection[1] - moving[1]
        others = book._rewrites(lambda other, source: formulas.moved(source, moving, rows, columns, own, other.title.casefold()), skip=self)
        book._cancel_all()
        with book._undo.group("Paste"), book._links.batch():
            if not super().paste(text):
                return False
            book._apply("Paste", others)
        book._settle()
        self._see_cell(self._place[2])
        return True

    def edit(self, text: str | None = None) -> bool:
        opened = self._entry is None
        if not super().edit(text):
            return False
        if opened and self._entry is not None:
            for key, way in (("<Control-Prior>", -1), ("<Control-Next>", 1)):
                self._entry.bind(key, partial(self._leave_by_key, way))
        return True

    def _leave_by_key(self, way: int, _event: tk.Event) -> str:
        self.book._step_sheet(way)
        return "break"

    def _key(self, event: tk.Event) -> str | None:
        key, state = event.keysym.removeprefix("KP_"), event.state if isinstance(event.state, int) else 0
        if self.enabled and state & sheets.CONTROL and key in ("Prior", "Next"):
            self.book._step_sheet(-1 if key == "Prior" else 1)
            return "break"
        if self.enabled and state & sheets.SHIFT and key == "F11":
            self.book._ask(self.book.add)
            return "break"
        return super()._key(event)


# -- the tabs ------------------------------------------------------------------------------------------


class _TabBar(ctl.Control):
    """The names of the sheets, with a button that adds one. It is scrolled when there is no room for all."""

    default_size = (240, 34)

    def __init__(self, book: Workbook) -> None:
        self.book = book
        self._first = 0
        self._reveal = True
        self._spots: list[tuple[str, int, int, int]] = []  # kind, number of the sheet, left, right
        self._hot: tuple[str, int] | None = None
        self._pressed: tuple[int, int] | None = None  # the tab that may be dragged and where the pointer was
        self._target: int | None = None  # where the dragged tab will go
        self.editor: tk.Entry | None = None
        self._renamed: _Sheet | None = None
        super().__init__(book)
        self.menu = navigation.PopupMenu(self)
        aqua = self.tk.call("tk", "windowingsystem") == "aqua"
        for sequence, handler in (("<ButtonPress-1>", self._press), ("<Double-Button-1>", self._double), ("<B1-Motion>", self._drag),
                                  ("<ButtonRelease-1>", self._release), ("<Button-2>" if aqua else "<Button-3>", self._context),
                                  ("<Motion>", self._point), ("<Leave>", self._point), ("<MouseWheel>", self._wheel),
                                  ("<Button-4>", self._wheel), ("<Button-5>", self._wheel), ("<KeyPress>", self._key)):
            self.listen(sequence, handler)

    def reveal(self) -> None:
        """Scroll to the current sheet at the next drawing."""
        self._reveal = True
        self.invalidate()

    def _apply_enabled(self) -> None:
        self.close_editor()
        self.menu.close()
        self._hot = self._pressed = self._target = None

    def _width(self, sheet: _Sheet) -> int:
        return min(self.px(180), max(self.px(56), self.font().measure(sheet.title) + self.px(28)))

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        book = self.book
        widths = [self._width(sheet) for sheet in book._sheets]
        arrow, plus, current = self.px(24), self.px(32), book._index
        scrolls = sum(widths) + plus > width
        left, right = (arrow * 2, width - plus) if scrolls else (0, width - plus)
        if not scrolls:
            self._first = 0
        self._first = max(0, min(self._first, len(widths) - 1))
        if self._reveal and current >= 0:
            self._first = min(self._first, current)
            while self._first < current and sum(widths[self._first : current + 1]) > right - left:
                self._first += 1
        self._reveal = False
        self._spots = []
        if scrolls:
            for kind, x, way, possible in (("back", 0, "left", self._first > 0), ("on", arrow, "right", self._first < len(widths) - 1)):
                self._spots.append((kind, -1, x, x + arrow))
                self.chevron(x + arrow / 2, height / 2, self.ink(palette, "text" if possible else "text_muted"), way)
        x = left
        for index in range(self._first, len(widths)):
            wide = min(widths[index], max(self.px(24), right - left))
            if x + wide > right and index > self._first:
                break
            self._tab(index, x, x + wide, height, palette)
            self._spots.append(("tab", index, x, x + wide))
            x += wide
        x = min(x, right) if scrolls else x
        self._spots.append(("add", -1, x, x + plus))
        ink = self.ink(palette, "text" if not book.read_only else "text_muted")
        self.create_text(x + plus / 2, height / 2, text="+", font=self.font(1.3), fill=ink, tags="add")
        if self._hot == ("add", -1) and self.enabled and not book.read_only and not self.classic:
            self.round_rect(x + 2, 3, x + plus - 2, height - 3, self.px(6), outline=palette["border"], tags="add")
        if self._target is not None:
            spot = next((spot for spot in self._spots if spot[:2] == ("tab", self._target)), None)
            if spot is not None:
                at = spot[2] if self._pressed is not None and self._target < self._pressed[0] else spot[3]
                self.create_rectangle(at - 1, 2, at + 2, height - 2, fill=look.style_colour(self, "focus", palette["accent"]), width=0, tags="mark")
        self._place_editor()

    def _tab(self, index: int, left: int, right: int, height: int, palette: dict[str, str]) -> None:
        sheet, current = self.book._sheets[index], index == self.book._index
        fill, ink = palette["surface_alt"], self.ink(palette, "text_muted")
        if current:
            fill, ink = palette["surface"], self.ink(palette)
            if look.solid(self) and self.enabled and not self.classic:
                fill, ink = look.chosen(self, palette, True)
        elif self._hot == ("tab", index) and self.enabled:
            fill = look.lit(self, palette)
        if self.classic:
            press.classic_button(self, left, 0, right, height - 1, palette, latched=current, corners="bottom", tags="tab")
            ink = self.ink(palette)
        else:
            self.round_rect(left + 1, 0, right - 1, height - 2, self.px(6), fill=fill, outline=palette["border"], corners="bottom", tags="tab")
            if current and self.enabled and not look.solid(self):  # seen also when the keyboard is elsewhere
                self.create_rectangle(left + self.px(8), 0, right - self.px(8), self.px(2), fill=palette["accent"], width=0, tags="chosen")
        if sheet.colour is not None:
            colour = palette[sheet.colour] if sheet.colour in TOKENS else sheet.colour
            ground = palette["surface_alt" if current else "window"] if self.classic else fill
            colour = look.legible(self, colour, [ground], 3.0)
            self.create_rectangle(left + self.px(8), height - self.px(10), right - self.px(8), height - self.px(7), fill=colour, width=0, tags="colour")
        text = ctl.fit_text(self.font(), sheet.title, right - left - self.px(16))
        self.create_text((left + right) / 2, height / 2 - 1, text=text, font=self.font(), fill=ink, tags="name")
        if current:
            self.ring(left + 1, 0, right - 1, height - 2, palette, self.px(6))

    def _spot(self, x: int) -> tuple[str, int]:
        return next(((kind, index) for kind, index, left, right in self._spots if left <= x < right), ("", -1))

    def _scroll(self, way: int) -> None:
        self._first += way
        self.close_editor()
        self.invalidate()

    def _press(self, event: tk.Event) -> None:
        self._pressed = None
        if not self.enabled:
            return
        kind, index = self._spot(event.x)
        if kind == "tab":
            self.book._show(self.book._sheets[index], focus=False)
            self._pressed = (self.book._index, event.x)
        elif kind == "add":
            self.book._ask(self.book.add)
        elif kind:
            self._scroll(-1 if kind == "back" else 1)

    def _double(self, event: tk.Event) -> str:
        kind, index = self._spot(event.x)
        if kind == "tab":
            self.book._show(self.book._sheets[index], focus=False)
            self.start_rename()
        else:
            self._press(event)
        return "break"

    def _drag(self, event: tk.Event) -> None:
        if self._pressed is None or not self.enabled or self.book.read_only or abs(event.x - self._pressed[1]) < self.px(6):
            return
        kind, index = self._spot(event.x)
        if kind in ("back", "on"):
            self._scroll(-1 if kind == "back" else 1)
        target = index if kind == "tab" else len(self.book._sheets) - 1 if kind == "add" else None
        if target != self._target:
            self._target = target
            self.invalidate()

    def _release(self, _event: tk.Event) -> None:
        pressed, self._pressed = self._pressed, None
        target, self._target = self._target, None
        if pressed is not None and target is not None and target != pressed[0] and pressed[0] < len(self.book._sheets):
            self.book._ask(self.book.move, self.book._sheets[pressed[0]].title, target)
        self.invalidate()

    def _point(self, event: tk.Event) -> None:
        inside = 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        hot = self._spot(event.x) if inside and str(event.type) != "Leave" else None
        if hot != self._hot:
            self._hot = hot
            self.invalidate()

    def _wheel(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        number = getattr(event, "num", 0)
        self._scroll(-1 if number == 4 or (number != 5 and event.delta > 0) else 1)
        return "break"

    def _context(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        kind, index = self._spot(event.x)
        if kind == "tab":
            self.book._show(self.book._sheets[index], focus=False)
        self.focus_set()
        self.open_menu(event.x_root, event.y_root)
        return "break"

    def open_menu(self, x: int | None = None, y: int | None = None) -> None:
        book, item = self.book, navigation.MenuItem
        name, index, count = book.current, book._index, len(book._sheets)
        free, sheet = not book.read_only, book._sheets[index]
        colours = [item("None", partial(book._ask, book.set_color, name, None), checked=sheet.colour is None)]
        colours += [item(label, partial(book._ask, book.set_color, name, token), checked=sheet.colour == token) for label, token in TAB_COLOURS]
        self.menu.items = [
            item("Add sheet", partial(book._ask, book.add), shortcut="Shift+F11", enabled=free and count < MAX_SHEETS),
            item("Rename", self.start_rename, shortcut="F2", enabled=free),
            item("Copy", partial(book._ask, book.copy, name), enabled=free and count < MAX_SHEETS),
            item("Move left", partial(book._ask, book.move, name, index - 1), shortcut="Ctrl+Left", enabled=free and index > 0),
            item("Move right", partial(book._ask, book.move, name, index + 1), shortcut="Ctrl+Right", enabled=free and index < count - 1),
            item("Colour", items=colours, enabled=free), "-",
            item("Delete", partial(book._ask, book.delete, name), shortcut="Del", enabled=free and count > 1, danger=True)]
        if x is not None and y is not None:
            self.menu.open_at(x, y)
            return
        left = next((left for kind, at, left, _right in self._spots if (kind, at) == ("tab", index)), 0)
        self.menu.open_at(self.winfo_rootx() + left, self.winfo_rooty() + self.winfo_height())
        self.menu.move(1)

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        key, state = event.keysym.removeprefix("KP_"), event.state if isinstance(event.state, int) else 0
        control, shift = bool(state & sheets.CONTROL), bool(state & sheets.SHIFT)
        book, index, count = self.book, self.book._index, len(self.book._sheets)
        if control and key in ("Left", "Right"):
            other = index + (1 if key == "Right" else -1)
            if 0 <= other < count:
                book._ask(book.move, book.current, other)
        elif key in ("Left", "Right", "Home", "End") or (control and key in ("Prior", "Next")):
            other = {"Left": index - 1, "Prior": index - 1, "Right": index + 1, "Next": index + 1, "Home": 0, "End": count - 1}[key]
            book._show(book._sheets[max(0, min(other, count - 1))], focus=False)
        elif key == "Menu" or (key == "F10" and shift):
            self.open_menu()
        elif key == "F11" and shift:
            book._ask(book.add)
        elif key in ("F2", "Return", "Enter"):
            self.start_rename()
        elif key == "Delete":
            book._ask(book.delete, book.current)
        elif control and key.lower() in ("z", "y"):
            book._ask(book.redo if key.lower() == "y" or shift else book.undo)
        else:
            return None
        return "break"

    # -- renaming

    def start_rename(self) -> None:
        if not self.enabled or self.editor is not None:
            return
        if self.book.read_only:
            self.book._refuse("the workbook is read only")
            return
        self._renamed = self.book._sheets[self.book._index]
        self.reveal()
        self.redraw()
        p = look.colours(self)
        entry = self.editor = tk.Entry(self, relief="flat", borderwidth=0, justify="center", font=self.font(), background=p["surface"],
                                       foreground=p["text"], insertbackground=p["text"], selectbackground=p["accent"],
                                       selectforeground=p["accent_text"], highlightthickness=self.px(2),
                                       highlightcolor=look.style_colour(self, "focus", p["accent"]))
        entry.insert(0, self._renamed.title)
        entry.select_range(0, "end")
        entry.icursor("end")
        entry.bind("<Return>", self._take_name)
        entry.bind("<KP_Enter>", self._take_name)
        entry.bind("<Escape>", lambda _event: (self.close_editor(), "break")[1])
        entry.bind("<FocusOut>", self._name_left)
        self._place_editor()
        entry.focus_set()

    def _place_editor(self) -> None:
        if self.editor is None:
            return
        spot = next((spot for spot in self._spots if spot[0] == "tab" and self.book._sheets[spot[1]] is self._renamed), None)
        if spot is None:
            return
        self.editor.place(x=spot[2], y=1, width=max(spot[3] - spot[2], self.px(120)), height=self.winfo_height() - 2)

    def _take_name(self, _event: tk.Event | None = None) -> str:
        entry, sheet = self.editor, self._renamed
        if entry is not None and sheet is not None and sheet in self.book._sheets:
            try:
                self.book.rename(sheet.title, entry.get().strip())
            except ValueError as error:
                self.book._refuse(str(error))
                return "break"
        self.close_editor()
        return "break"

    def _name_left(self, _event: tk.Event) -> None:
        if self.editor is not None:
            self._take_name()
            self.close_editor()  # a name that cannot be taken is dropped

    def close_editor(self) -> None:
        entry, self.editor = self.editor, None
        self._renamed = None
        if entry is None:
            return
        if str(self.tk.call("focus")) == str(entry):
            self.focus_set()
        entry.destroy()


# -- the workbook --------------------------------------------------------------------------------------


class Workbook(look.StateOption, look.Watchable, tk.Frame):
    """Sheets with tabs. See the module text."""

    def __init__(self, master: tk.Misc, sheets: Mapping[str, Any] | None = None, visible_rows: int = 12, visible_columns: int = 6,
                 read_only: bool = False, state: str = "normal", on_change: Callable[[str, list[str]], Any] | None = None,
                 undo_limit: int = 100, **options: Any) -> None:
        self._check_state(state)
        self._visible = ctl.whole(visible_rows, "visible_rows", 1), ctl.whole(visible_columns, "visible_columns", 1)
        self._limit = ctl.whole(undo_limit, "undo_limit", 1)
        super().__init__(master, **options)
        self._init_state(state)
        self._init_watch()
        self.on_change = on_change
        self.problem = ""
        self._read_only = bool(read_only)
        self._links = _Links()
        self._undo = undo_api.UndoManager(self, limit=self._limit, merge_ms=0, bind_keys=False)
        self._sheets: list[_Sheet] = []
        self._detached: list[_Sheet] = []  # deleted, and kept for undo
        self._orphans: set[_Sheet] = set()  # taken back by undo: a new step ends them
        self._current: _Sheet | None = None
        self._goto: _Sheet | None = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._body = tk.Frame(self, borderwidth=0)
        self._body.grid(row=0, column=0, sticky="nsew")
        self._body.grid_columnconfigure(0, weight=1)
        self._body.grid_rowconfigure(0, weight=1)
        self.tabs = _TabBar(self)
        self.tabs.grid(row=1, column=0, sticky="ew")
        self._load({"Sheet1": None} if sheets is None else sheets)
        if not self.enabled:
            self._apply_enabled()

    # -- the sheets ------------------------------------------------------------------------------------

    @property
    def names(self) -> list[str]:
        """The names of the sheets, from left to right."""
        return [sheet.title for sheet in self._sheets]

    @property
    def current(self) -> str:
        """The name of the sheet that is shown."""
        return self._current.title if self._current is not None else ""

    @property
    def _index(self) -> int:
        return self._sheets.index(self._current) if self._current in self._sheets else -1

    def _get(self, name: str) -> _Sheet:
        wanted = name.casefold() if isinstance(name, str) else None
        found = next((sheet for sheet in self._sheets if sheet.title.casefold() == wanted), None)
        if found is None:
            raise ValueError(f"there is no sheet called {name!r}; the sheets are {', '.join(self.names)}")
        return found

    def sheet(self, name: str | None = None) -> Sheet:
        """The sheet with this name, or the one that is shown."""
        if name is None:
            assert self._current is not None
            return self._current
        return self._get(name)

    def _check_name(self, name: Any, own: _Sheet | None = None) -> str:
        if not isinstance(name, str):
            raise ValueError(f"the name of a sheet is text, not {name!r}")
        if not name.strip() or len(name) > MAX_NAME:
            raise ValueError(f"the name of a sheet has 1 to {MAX_NAME} characters, not {name[:40]!r}")
        if any(char in BAD_NAME or not char.isprintable() for char in name) or name[0] == "'" or name[-1] == "'":
            raise ValueError(f"the name of a sheet cannot hold {' '.join(BAD_NAME)} or control characters, or start or end "
                             f"with an apostrophe: {name!r}")
        other = next((sheet for sheet in self._sheets if sheet.title.casefold() == name.casefold() and sheet is not own), None)
        if other is not None:
            raise ValueError(f"there is already a sheet called {other.title!r}")
        return name

    def _free_name(self) -> str:
        taken = {name.casefold() for name in self.names}
        return next(name for number in range(1, len(taken) + 2) if (name := f"Sheet{number}").casefold() not in taken)

    def _make(self, title: str, data: Any, rows: int | None = None, columns: int | None = None) -> _Sheet:
        """A sheet that is not in the workbook yet. Without ``rows`` and ``columns`` it has 100 and 26, or as many as the
        data needs."""
        if data is not None and not isinstance(data, Mapping | str) and hasattr(data, "__iter__"):
            data = [row if isinstance(row, str) else list(row) if hasattr(row, "__iter__") else row for row in data]
        if rows is None or columns is None:
            if isinstance(data, Mapping):
                cells = [formulas.parse_cell(cell) if isinstance(cell, str) else cell for cell in data]
                high, wide = max((cell[0] + 1 for cell in cells), default=0), max((cell[1] + 1 for cell in cells), default=0)
            else:
                lines = data if isinstance(data, list) else []
                high, wide = len(lines), max((len(line) for line in lines if isinstance(line, list)), default=0)
            rows = max(100, min(high, formulas.MAX_ROWS)) if rows is None else rows
            columns = max(26, min(wide, formulas.MAX_COLUMNS)) if columns is None else columns
        sheet = _Sheet(self, data, rows=rows, columns=columns, visible_rows=self._visible[0], visible_columns=self._visible[1],
                       read_only=self._read_only, state=self.state)
        sheet.title = title
        return sheet

    def _attach(self, sheet: _Sheet, index: int) -> None:
        self._orphans.discard(sheet)
        if sheet in self._detached:
            self._detached.remove(sheet)
        self._sheets.insert(index, sheet)
        sheet.grid(row=0, column=0, sticky="nsew")
        sheet.grid_remove()
        sheet.read_only = self._read_only
        sheet.configure(state=self.state)
        assert isinstance(sheet._engine, _Engine)
        sheet._engine.join(self._links, sheet.title)
        if self._current is None:
            self._show(sheet)

    def _detach(self, sheet: _Sheet) -> None:
        index = self._sheets.index(sheet)
        sheet.cancel()
        sheet.menu.close()
        if self._current is sheet:
            self._show(self._sheets[index + 1] if index + 1 < len(self._sheets) else self._sheets[index - 1])
        self._sheets.remove(sheet)
        self._detached.append(sheet)
        assert isinstance(sheet._engine, _Engine)
        sheet._engine.leave()

    def _destroy_sheets(self, sheets: list[_Sheet]) -> None:
        for sheet in sheets:
            if sheet in self._detached:
                self._detached.remove(sheet)
            self._orphans.discard(sheet)
            sheet.destroy()

    def _show(self, sheet: _Sheet, focus: bool = True) -> bool:
        """Show a sheet. False when the editor of the one before holds something that it cannot take."""
        old = self._current
        if sheet is old:
            self.tabs.reveal()
            return True
        held = False
        if old is not None and look.alive(old):
            if old in self._sheets and not old.commit():
                return False
            path = str(self.tk.call("focus"))
            held = path == str(old) or path.startswith(f"{old}.")
            old.menu.close()
            old.grid_remove()
        self.tabs.close_editor()
        self._current = sheet
        sheet.grid()
        if held or (focus and old is None):
            sheet.focus_set()
        self.tabs.reveal()
        self.event_generate("<<SheetSelected>>")
        return True

    def select(self, name: str) -> None:
        """Show a sheet."""
        self._show(self._get(name))

    def _step_sheet(self, way: int) -> None:
        index = self._index + way
        if 0 <= index < len(self._sheets):
            self._show(self._sheets[index])

    # -- changing them ---------------------------------------------------------------------------------

    def _cancel_all(self) -> None:
        self.tabs.close_editor()
        for sheet in self._sheets:
            sheet.cancel()

    def _rewrites(self, change: Callable[[_Sheet, str], str], skip: _Sheet | None = None) -> list[tuple[_Sheet, Changes]]:
        """The formulas of the sheets that ``change`` makes another text of; ValueError when one does not fit in its cell."""
        found = []
        for sheet in self._sheets:
            if sheet is skip:
                continue
            changes = {cell: new for cell, source in sheet._engine.items() if formulas.is_formula(source) and (new := change(sheet, source)) != source}
            if changes:
                sheet._engine.check(changes)
                found.append((sheet, changes))
        return found

    @staticmethod
    def _apply(name: str, rewrites: list[tuple[_Sheet, Changes]]) -> None:
        for sheet, changes in rewrites:
            sheet._write(name, changes)

    def _record(self, name: str, sheet: _Sheet, undo: Callable[[], Any], redo: Callable[[], Any]) -> None:
        def back() -> None:
            self._goto = sheet
            undo()

        def again() -> None:
            self._goto = sheet
            redo()

        self._destroy_sheets(list(self._orphans))  # no step can bring them back any more
        self._undo.record(name, back, again)
        if len(self._detached) > self._limit:  # those deleted longest ago are out of the history
            self._destroy_sheets(self._detached[: len(self._detached) - self._limit])

    def _flush(self) -> None:
        """Show what changed in sheets other than the one that was asked."""
        links = self._links
        while links.changed and not links.depth and look.alive(self):
            engine, cells = links.changed.popitem()
            sheet = next((sheet for sheet in self._sheets if sheet._engine is engine), None)
            if sheet is not None:
                Sheet._finish(sheet, cells)

    def _settle(self) -> None:
        self._flush()
        if not look.alive(self):
            return
        self.tabs.reveal()

    def _sheets_changed(self) -> None:
        self._settle()
        if not look.alive(self):
            return
        self.event_generate("<<SheetsChanged>>")
        if not self._silent and look.alive(self):
            for callback in list(self._watchers):
                callback()

    def _sheet_changed(self, sheet: _Sheet, cells: list[str]) -> None:
        if sheet not in self._sheets:
            return
        for callback in list(self._watchers):
            callback()
        if self.on_change is not None and not self._silent and look.alive(self):
            self.on_change(sheet.title, cells)

    def add(self, name: str = "", data: Any = None, at: int | None = None, rows: int | None = None, columns: int | None = None) -> Sheet:
        """Add a sheet and show it: at the end, or before the one at ``at``. Without a name it is the next free ``SheetN``.
        ``data`` is as for a ``Sheet``."""
        if len(self._sheets) >= MAX_SHEETS:
            raise ValueError(f"a workbook cannot have more than {MAX_SHEETS} sheets")
        title = self._check_name(name) if name != "" else self._free_name()
        index = len(self._sheets) if at is None else ctl.whole(at, "at", 0, len(self._sheets))
        self._cancel_all()
        sheet = self._make(title, data, rows, columns)
        self._new_sheet("Add sheet", sheet, index)
        return sheet

    def _new_sheet(self, name: str, sheet: _Sheet, index: int) -> None:
        def attach() -> None:
            self._attach(sheet, index)
            self._show(sheet)

        def detach() -> None:
            self._detach(sheet)
            self._orphans.add(sheet)

        attach()
        self._record(name, sheet, detach, attach)
        self._sheets_changed()

    def copy(self, name: str, new_name: str = "", at: int | None = None) -> Sheet:
        """Add a copy of a sheet, after it or before the one at ``at``, and show it. Formulas that name the sheet itself
        name the copy there."""
        source = self._get(name)
        if len(self._sheets) >= MAX_SHEETS:
            raise ValueError(f"a workbook cannot have more than {MAX_SHEETS} sheets")
        if new_name != "":
            title = self._check_name(new_name)
        else:
            taken = {other.casefold() for other in self.names}
            title = next(found for number in range(2, len(taken) + 3)
                         if (found := f"{source.title[: MAX_NAME - 6].rstrip()} ({number})").casefold() not in taken)
        index = self._sheets.index(source) + 1 if at is None else ctl.whole(at, "at", 0, len(self._sheets))
        self._cancel_all()
        data = {cell: formulas.renamed(text, source.title, title) for cell, text in source._engine.items()}
        sheet = self._make(title, data, source.rows, source.columns)
        sheet._looks, sheet._place, sheet.colour = source._looks, source._place, source.colour
        sheet._frozen, sheet._usual_width = dict(source._frozen), source._usual_width
        sheet._measure()
        self._new_sheet("Copy sheet", sheet, index)
        return sheet

    def delete(self, name: str) -> None:
        """Take a sheet out. Formulas that read it show ``#REF!``. The last sheet cannot go."""
        sheet = self._get(name)
        if len(self._sheets) == 1:
            raise ValueError("a workbook must have a sheet")
        index, title = self._sheets.index(sheet), sheet.title
        self._cancel_all()
        rewrites = self._rewrites(lambda _other, source: formulas.renamed(source, title, None), skip=sheet)

        def detach() -> None:
            self._detach(sheet)

        def attach() -> None:
            self._attach(sheet, index)
            self._show(sheet)

        with self._undo.group("Delete sheet"), self._links.batch():
            detach()
            self._record("Delete sheet", sheet, attach, detach)
            self._apply("Delete sheet", rewrites)
        self._sheets_changed()

    def rename(self, name: str, new_name: str) -> None:
        """Give a sheet another name; formulas follow."""
        sheet = self._get(name)
        old, new = sheet.title, self._check_name(new_name, own=sheet)
        if old == new:
            return
        self._cancel_all()
        rewrites = self._rewrites(lambda _other, source: formulas.renamed(source, old, new))

        def call(title: str) -> None:
            sheet.title = title
            assert isinstance(sheet._engine, _Engine)
            sheet._engine.rename(title)

        with self._undo.group("Rename sheet"), self._links.batch():
            call(new)
            self._record("Rename sheet", sheet, partial(call, old), partial(call, new))
            self._apply("Rename sheet", rewrites)
        self._sheets_changed()

    def move(self, name: str, to: int) -> None:
        """Put a sheet at another place, counted from 0."""
        sheet = self._get(name)
        start, end = self._sheets.index(sheet), ctl.whole(to, "to", 0, len(self._sheets) - 1)
        if start == end:
            return
        self._cancel_all()

        def put(index: int) -> None:
            self._sheets.remove(sheet)
            self._sheets.insert(index, sheet)

        put(end)
        self._record("Move sheet", sheet, partial(put, start), partial(put, end))
        self._sheets_changed()

    def color(self, name: str) -> str | None:
        """The colour of a tab, or None."""
        return self._get(name).colour

    def set_color(self, name: str, color: str | None) -> None:
        """Mark a tab with a colour: ``accent``, ``danger``, ``success`` or ``warning``, which follow the theme, a Tk colour,
        or None for none."""
        sheet = self._get(name)
        if color is not None and color not in TOKENS:
            try:
                self.winfo_rgb(color)
            except (tk.TclError, TypeError) as error:
                raise ValueError(f"color must be a colour, one of {', '.join(TOKENS)} or None, not {color!r}") from error
        old = sheet.colour
        if old == color:
            return

        def put(value: str | None) -> None:
            sheet.colour = value

        put(color)
        self._record("Tab colour", sheet, partial(put, old), partial(put, color))
        self._sheets_changed()

    # -- undo ------------------------------------------------------------------------------------------

    @property
    def can_undo(self) -> bool:
        return self._undo.can_undo

    @property
    def can_redo(self) -> bool:
        return self._undo.can_redo

    def undo(self) -> bool:
        """Take back the last step, in whichever sheet it was, and show that sheet."""
        return self._history(self._undo.undo)

    def redo(self) -> bool:
        return self._history(self._undo.redo)

    def clear_undo(self) -> None:
        """Forget the history."""
        self._undo.clear()
        self._destroy_sheets(list(self._detached))

    def _history(self, step: Callable[[], bool]) -> bool:
        self._cancel_all()
        clip = self._root().__dict__.get(sheets.CLIP)
        if clip is not None and clip.owner() in self._sheets:
            clip.cut = False  # the cells that were cut may be back
        for sheet in [*self._sheets, *self._detached]:
            sheet._undone = set()
        self._goto = None
        names = self.names, [sheet.colour for sheet in self._sheets]
        with self._links.batch():
            done = step()
        if not done:
            return False
        sheet = self._goto
        if sheet is not None and sheet in self._sheets:
            self._show(sheet)
            sheet._finish(sheet._undone, see=True)
        if (self.names, [other.colour for other in self._sheets]) != names:
            self._sheets_changed()
        else:
            self._settle()
        return True

    # -- all of it -------------------------------------------------------------------------------------

    @property
    def value(self) -> dict[str, dict[str, str]]:
        """What was typed in the filled cells of each sheet, by the names of the sheets in their order. Setting it replaces
        the sheets and forgets the undo history. Formats, merged cells and colours are not part of it."""
        return {sheet.title: sheet.value for sheet in self._sheets}

    @value.setter
    def value(self, data: Mapping[str, Any]) -> None:
        self._load(data)
        self._sheets_changed()

    def _load(self, data: Mapping[str, Any]) -> None:
        if not isinstance(data, Mapping) or not data:
            raise ValueError(f"the sheets are a dict from a name to the data of a sheet, with at least one, not {data!r:.80}")
        if len(data) > MAX_SHEETS:
            raise ValueError(f"a workbook cannot have more than {MAX_SHEETS} sheets")
        old, self._sheets = self._sheets, []  # so that the names of the old ones are free
        made: list[_Sheet] = []
        try:
            for name, cells in data.items():
                made.append(self._make(self._check_name(name), cells))
                self._sheets.append(made[-1])
        except (ValueError, TypeError):
            for sheet in made:
                sheet.destroy()
            self._sheets = old
            raise
        self._sheets = old
        self._cancel_all()
        self._current = None
        self.clear_undo()
        with self._links.batch():
            for sheet in list(self._sheets):
                assert isinstance(sheet._engine, _Engine)
                sheet._engine.leave()
                sheet.destroy()
            self._sheets = []
            for sheet in made:
                self._attach(sheet, len(self._sheets))
        self._links.changed.clear()  # they are new: there is nothing to tell
        self._show(made[0], focus=False)
        self.tabs.reveal()

    @property
    def read_only(self) -> bool:
        """Whether the user cannot change anything."""
        return self._read_only

    @read_only.setter
    def read_only(self, on: bool) -> None:
        self._read_only = bool(on)
        self.tabs.close_editor()
        self.tabs.menu.close()
        for sheet in self._sheets:
            sheet.read_only = self._read_only
        self.tabs.invalidate()

    def _apply_enabled(self) -> None:
        for sheet in self._sheets:
            sheet.configure(state=self.state)
        self.tabs.configure(state=self.state)

    def focus_set(self) -> None:
        if self._current is not None:
            self._current.focus_set()

    def focus_force(self) -> None:
        if self._current is not None:
            self._current.focus_force()

    def _refuse(self, reason: str) -> None:
        self.problem = reason
        self.bell()
        self.event_generate("<<Refused>>")

    def _ask(self, act: Callable[..., Any], *arguments: Any) -> None:
        """Do what the user asked for; say so when it is not possible."""
        if not self.enabled:
            return
        if self.read_only:
            self._refuse("the workbook is read only")
            return
        try:
            act(*arguments)
        except ValueError as error:
            self._refuse(str(error))


__all__ = ["MAX_NAME", "MAX_SHEETS", "TAB_COLOURS", "Workbook"]
