"""GridCombo: a field whose drop-down is a grid with several columns and headings. Standard library only.

    airport = GridCombo(form, rows=[{"code": "CAI", "name": "Cairo International", "city": "Cairo"}],
                        columns=[{"key": "code", "heading": "Code"}, {"key": "name", "heading": "Name"}, "city"],
                        key="code", text="name")
    airport.value = "CAI"           # shows "Cairo International"
    airport.value                   # "CAI"; None when nothing is chosen

The rows are a list of dicts or any model (``model``), and ``columns`` are those shown: keys or ``model.Column``
specs, by default all of the model. ``key`` is the column that ``value`` holds (the first by default), ``text`` the one
the field shows (the second by default). Typing keeps the rows in which any shown column holds what was typed: those
with a column that is exactly that first, then those with a column that starts with it. Rows are drawn only while in view, so a hundred thousand of them are no slower
to show than ten.

It behaves as ``pickers.AutoCombobox`` does: Down, Up, Page Down and Page Up open and move, Enter chooses, Escape
closes, F4 and Alt+Down open and close. A row with no key cannot be chosen and is not listed; two rows with the same
key are refused.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Iterable, Sequence
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import look as look
from . import model as models
from . import treecombo as treecombo

ROW = 32  # design pixels
NARROWEST, WIDEST = 48, 320  # of a column that measures itself
SAMPLE = 200  # rows looked at to size a column


class _GridRows(ctl.Control):
    """The headings and the rows of the panel. Only the rows in view are drawn. The keys stay with the text box, so it
    takes no focus; ``rows`` are numbers that ``cells`` turns into texts."""

    focusable = False
    default_size = (300, 4 * ROW)

    def __init__(self, master: tk.Misc, headings: Sequence[tuple[str, str, int]], cells: Any, empty_text: str = "") -> None:
        self.headings = list(headings)  # (text, anchor, width in screen pixels)
        self.cells = cells
        self.rows: Sequence[int] = ()
        self.chosen = -1
        self.marked = -1
        self.top = 0
        self._hot = -1
        self.on_pick: Any = None
        self.on_scroll: Any = None
        super().__init__(master)
        self.listen("<Motion>", lambda event: self._heat(self.row_at(event.y)))
        self.listen("<Leave>", lambda _event: self._heat(-1))
        self.listen("<ButtonRelease-1>", self._released)
        self.listen("<MouseWheel>", lambda event: self._wheel(-3 if event.delta > 0 else 3))
        self.listen("<Button-4>", lambda _event: self._wheel(-3))
        self.listen("<Button-5>", lambda _event: self._wheel(3))
        self.listen("<Configure>", lambda _event: self._scrolled())

    def _take_focus(self, _event: tk.Event) -> None:
        pass  # a click must leave the keyboard in the text box

    @property
    def row_height(self) -> int:
        return max(self.px(ROW), self.font().metrics("linespace") + self.px(8))

    def page(self) -> int:
        """How many whole rows fit under the headings."""
        high = self.winfo_height() if self.winfo_height() > 3 else int(self.cget("height"))
        return max(1, high // self.row_height - 1)

    def show_rows(self, rows: Sequence[int], chosen: int = -1, marked: int = -1) -> None:
        """New rows, by their place: ``chosen`` is the highlighted one and ``marked`` the one that is the value."""
        self.rows, self.chosen, self.marked, self._hot = rows, chosen, marked, -1
        self.top = 0
        if chosen >= 0:
            self.see(chosen)
        self._scrolled()

    def choose(self, row: int) -> None:
        self.chosen = row
        self.see(row)
        self._scrolled()

    def see(self, row: int) -> None:
        if row < self.top:
            self.top = row
        elif row >= self.top + self.page():
            self.top = row - self.page() + 1

    def scroll_to(self, *how: str) -> None:
        if how[0] == "moveto":
            self.top = round(float(how[1]) * len(self.rows))
        else:
            self.top += int(how[1]) * (self.page() if how[2].startswith("page") else 1)
        self._scrolled()

    def _scrolled(self) -> None:
        count, page = len(self.rows), self.page()
        self.top = max(0, min(self.top, count - page))
        if self.on_scroll is not None:
            self.on_scroll(str(self.top / count if count else 0.0), str(min(1.0, (self.top + page) / count) if count else 1.0))
        self.invalidate()

    def _wheel(self, rows: int) -> str:
        self.top += rows
        self._scrolled()
        return "break"

    def row_at(self, y: int) -> int:
        """The place of the row at a height, or -1 (also on the headings)."""
        row = self.top + y // self.row_height - 1
        return row if y >= self.row_height and row < len(self.rows) else -1

    def row_middle(self, row: int) -> int:
        return (row - self.top + 1) * self.row_height + self.row_height // 2

    def _heat(self, row: int) -> None:
        if row != self._hot:
            self._hot = row
            self.invalidate()

    def _released(self, event: tk.Event) -> None:
        row = self.row_at(event.y)
        if row >= 0 and 0 <= event.x < self.winfo_width() and self.on_pick is not None:
            self.on_pick(row)

    def widths(self, width: int) -> list[int]:
        """The column widths that fill ``width``: the last one takes what is left, all shrink when there is too little."""
        wanted = [column[2] for column in self.headings]
        total = sum(wanted)
        if total > width:
            wanted = [max(1, w * width // total) for w in wanted]
        if wanted:
            wanted[-1] = max(1, width - sum(wanted[:-1]))
        return wanted

    def _line(self, y: float, width: int, texts: Sequence[str], widths: Sequence[int], font: Any, colour: str) -> None:
        left, pad = 0, self.px(10)
        for text, (_heading, anchor, _width), wide in zip(texts, self.headings, widths):
            shown = ctl.fit_text(font, text.replace("\n", " "), wide - 2 * pad)
            x = left + wide - pad if anchor == "e" else left + wide / 2 if anchor == "center" else left + pad
            self.create_text(x, y, text=shown, anchor=anchor, font=font, fill=colour)
            left += wide

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        high, widths = self.row_height, self.widths(width)
        heading = look.heading_font(self)
        self._line(high / 2, width, [column[0] for column in self.headings], widths, heading, palette["text_muted"])
        self.create_rectangle(0, high - 1, width, high, fill=palette["border"], width=0, tags="rule")
        font, inset = self.font(), self.px(1)
        for place in range(self.top, min(len(self.rows), self.top + height // high)):
            y = (place - self.top + 1) * high
            fill, ink = "", palette["text"]
            if place == self.chosen:
                fill, ink = look.chosen(self, palette, True)
            elif place == self._hot:
                fill = look.lit(self, palette)
            if fill:
                self.round_rect(0, y + inset, width, y + high - inset, self.px(6), fill=fill, tags="chosen" if place == self.chosen else "hot")
            if self.rows[place] == self.marked:  # a bar at the left marks the value, whatever the row's colour
                self.create_rectangle(0, y + self.px(8), self.px(3), y + high - self.px(8), width=0, tags="marked",
                                      fill=ink if look.solid(self) and place == self.chosen else palette["accent"])
            self._line(y + high / 2, width, self.cells(self.rows[place]), widths, font, ink)


class GridCombo(models.ModelClient, treecombo.DropCombo):
    """A field whose drop-down is a grid; ``value`` is the key of a row."""

    def __init__(
        self,
        master: tk.Misc,
        rows: Iterable[Any] | None = None,
        columns: Iterable[Any] = (),
        key: str = "",
        text: str = "",
        value: Any = None,
        max_rows: int = 8,
        placeholder: str = "",
        state: str = "normal",
        model: Any = None,
        **options: Any,
    ) -> None:
        if model is not None and rows is not None:
            raise ValueError("give rows or model, not both")
        super().__init__(master, state=state, placeholder=placeholder, max_rows=max_rows, **options)
        self.key, self.text_column = key, text
        self._asked = [models.Column.of(spec) for spec in columns]
        self._columns: list[models.Column] = []
        self._key = self._shown_key = ""
        self._index: dict[str, int] = {}  # key as text: row
        self._listed: Sequence[int] = ()  # the rows that have a key
        self._haystack: list[str] | None = None  # per row, its shown cells folded; made on the first search
        self.grid_rows: _GridRows | None = None
        self.model = model if model is not None else self._table(rows or ())
        self.value = value
        self._finish()

    # -- the data ------------------------------------------------------------------------------------
    @property
    def rows(self) -> list[Any]:
        source = self.model
        return [] if source is None else [source.row(index) for index in range(source.count())]

    @rows.setter
    def rows(self, rows: Iterable[Any]) -> None:
        self.model = self._table(rows)

    def _table(self, rows: Iterable[Any]) -> models.TableModel:
        """A model of ``rows`` that also has the columns that are not shown, such as the key."""
        items = list(rows)
        columns = list(self._asked)
        if columns:
            first = items[0] if items and isinstance(items[0], dict) else {}
            for name in (*first, self.key, self.text_column):
                if name and all(column.key != name for column in columns):
                    columns.append(models.Column(str(name)))
        return models.TableModel(columns, items)

    def _model_changed(self, change: models.Change) -> None:
        source = self.model
        self._haystack = None
        before = [column.key for column in self._columns]
        self._index, self._listed, self._columns = {}, (), []
        if source is not None and source.columns:
            self._key = self.key or source.columns[0].key
            self._shown_key = self.text_column or source.columns[min(1, len(source.columns) - 1)].key
            for argument, name in (("key", self._key), ("text", self._shown_key)):
                if name not in source.keys:
                    raise ValueError(f"{argument} must be a column of the rows, not {name!r}")
            self._columns = self._asked or list(source.columns)
            for column in self._columns:
                source.column(column.key)
            index: dict[str, int] = {}
            listed: list[int] = []
            for row, identifier in enumerate(source.values(self._key)):
                if identifier is None or identifier == "":
                    continue
                if str(identifier) in index:
                    raise ValueError(f"Rows {index[str(identifier)] + 1} and {row + 1} have the same {self._key} {identifier!r}")
                index[str(identifier)] = row
                listed.append(row)
            self._index = index
            self._listed = range(source.count()) if len(listed) == source.count() else listed
        if self.is_open and [column.key for column in self._columns] != before:  # other columns need another panel
            self.close_list()
        self._data_changed()

    def _has_data(self) -> bool:
        return bool(self._index)

    def _canonical(self, identifier: Any) -> Any:
        row = self._index.get(str(identifier))
        return treecombo.MISSING if row is None else self.model.value(row, self._key)  # type: ignore[union-attr]

    def _label(self, identifier: Any) -> str:
        row = self._index.get(str(identifier))
        return "" if row is None else self.model.text(row, self._shown_key)  # type: ignore[union-attr]

    def _strings(self) -> list[str]:
        """What the search looks in: each row's shown cells, folded, each after a NUL so a match starts a cell or not."""
        if self._haystack is None:
            source = self.model
            assert source is not None
            columns = []
            for column in self._columns:
                named = source.column(column.key)
                columns.append([named.display(value).casefold() for value in source.values(column.key)])
            self._haystack = ["\0" + "\0".join(cells) for cells in zip(*columns)]
        return self._haystack

    def matching(self, text: str) -> list[int]:
        """The rows of the model that typing ``text`` would list: those with a cell that is it first, then those with
        a cell that starts with it, then the rest."""
        needle = text.casefold()
        if not needle or "\0" in needle:
            return list(self._listed) if not needle else []
        strings = self._strings()
        found = [row for row in self._listed if needle in strings[row]]
        start = "\0" + needle
        whole = start + "\0"

        def rank(row: int) -> int:
            cells = strings[row] + "\0"
            return 0 if whole in cells else 1 if start in cells else 2

        return sorted(found, key=rank)  # a stable sort: rows of one rank keep their order

    def _find_typed(self, text: str) -> Any:
        source = self.model
        if source is None or not self._index:
            return treecombo.MISSING
        wanted = text.casefold()
        strings = self._strings()
        candidates = [row for row in self._listed if wanted in strings[row]]
        for key in (self._shown_key, self._key):
            found = [row for row in candidates if source.text(row, key).casefold() == wanted]
            if len(found) == 1:
                return source.value(found[0], self._key)
        row = self._index.get(text)
        return treecombo.MISSING if row is None else source.value(row, self._key)

    # -- the panel -----------------------------------------------------------------------------------
    def _column_widths(self) -> list[tuple[str, str, int]]:
        source = self.model
        assert source is not None
        font, heading = look.font(self), look.heading_font(self)
        sample = list(self._listed[:SAMPLE])
        headings = []
        for column in self._columns:
            named = source.column(column.key)
            if column.width:
                wide = self.px(column.width)
            else:
                texts = [named.display(source.value(row, column.key)) for row in sample]
                wide = max([heading.measure(column.heading), *(font.measure(text) for text in texts)]) + self.px(24)
                wide = max(self.px(NARROWEST), min(self.px(WIDEST), wide))
            headings.append((column.heading, {"left": "w", "right": "e"}.get(column.anchor, column.anchor), wide))
        return headings

    def _cells(self, row: int) -> list[str]:
        source = self.model
        assert source is not None
        return [source.column(column.key).display(source.value(row, column.key)) for column in self._columns]

    def _build_panel(self, popup: fieldbox.Drop) -> None:
        palette = look.colours(self, self._override)
        body = popup.body
        headings = self._column_widths() if self._columns else []
        grid = _GridRows(body, headings, self._cells)
        if self._override:
            grid.apply_palette(palette)
        bar = ttk.Scrollbar(body, orient="vertical", command=grid.scroll_to, takefocus=0)
        fieldbox.paint_bar(bar, palette["surface"])
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        inset = look.px(self, 4)
        grid.grid(row=0, column=0, sticky="nsew", padx=inset, pady=inset)
        bar.grid(row=0, column=1, sticky="ns", pady=inset, padx=(0, inset))
        bar.grid_remove()
        grid.on_scroll = look.hide_when_not_needed(bar)
        grid.on_pick = lambda place: self._choose(self.model.value(grid.rows[place], self._key))  # type: ignore[union-attr]
        self.grid_rows = grid

    def _show_query(self, query: str) -> bool:
        grid = self.grid_rows
        if grid is None:
            return False
        rows: Sequence[int] = self.matching(query) if query else self._listed
        if not len(rows):
            return False
        current = None if self._value is None else self._index.get(str(self._value))
        chosen = 0 if query else -1
        if not query and current is not None:
            chosen = current if isinstance(rows, range) else rows.index(current)  # a range: the place is the row
        grid.configure(height=(min(self.max_rows, len(rows)) + 1) * grid.row_height,
                       width=min(sum(column[2] for column in grid.headings), self.winfo_screenwidth() - look.px(self, 80)))
        grid.show_rows(rows, chosen, -1 if current is None else current)
        return True

    def _panel_width(self) -> int:
        grid = self.grid_rows
        assert grid is not None
        return max(self.winfo_width(), int(grid.cget("width")) + look.px(self, 28))

    def _move(self, key: str) -> None:
        grid = self.grid_rows
        if grid is None or not len(grid.rows):
            return
        step = {"Up": -1, "Down": 1, "Prior": -grid.page(), "Next": grid.page()}[key]
        at = grid.chosen + step if grid.chosen >= 0 else (0 if step > 0 else len(grid.rows) - 1)
        grid.choose(max(0, min(len(grid.rows) - 1, at)))

    def _active_id(self) -> Any:
        grid = self.grid_rows
        if grid is None or not 0 <= grid.chosen < len(grid.rows):
            return treecombo.MISSING
        return self.model.value(grid.rows[grid.chosen], self._key)  # type: ignore[union-attr]

    def _forget_panel(self) -> None:
        self.grid_rows = None


__all__ = ["GridCombo"]
