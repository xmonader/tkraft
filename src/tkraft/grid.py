"""A grid that shows a model: sortable, filterable, editable, and fast with a million rows. Standard library only.

``DataGrid`` draws a ``ttk.Treeview`` that holds only the rows that fit on screen. Scrolling changes the
text of those few items, so the cost of showing a table does not depend on how many rows it has. Rows come
from a model (``model``): a list of dicts, objects or tuples, or a model that reads a database. The
grid keeps its own ``ModelView``, so clicking a heading sorts without touching the model.

* Click a heading to sort (again for descending, a third time for the original order). An arrow
  shows in the heading. Numbers, dates and times sort by value, text without regard to case; equal rows
  keep their order.
* ``filter_row`` puts a box under each heading: type to keep only the rows that show that text. A
  program can also set ``grid.view.set_filter(function)``.
* With ``editable`` a cell is edited in place: double click, F2 or Enter; Tab moves to the next cell;
  Escape cancels. The value is read as the column's type, checked by the column's rules and by
  ``on_validate`` (return a message to refuse), then written to the model. Check box columns toggle.
* Selection (``browse`` one row, ``extended`` many with Ctrl and Shift) is kept by row, not by what is
  on screen, so it survives scrolling and sorting.

``zebra`` shades every other row. ``empty_text`` is what an empty grid says; a filter that leaves nothing
says "No matching rows".

Events are attributes: ``on_select(rows)``, ``on_activate(row)``, ``on_sort(key, descending)``,
``on_edit(row, key, value)``, ``on_validate(row, key, value)``. A ``row`` is the index in the grid.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from . import cells as cells
from . import icons as icons
from . import look as look
from . import model as models

SELECT_MODES = ("browse", "extended", "none")
WHEEL_ROWS = 3
SELECT_ALL_LIMIT = 200_000
FILTER_HEIGHT = 28
NO_MATCH = "No matching rows"


def _check_footer(spec: Iterable[Any]) -> list[dict[str, str]]:
    """Footer rows: ``{"key": column, "function": sum|count|avg|min|max, "label": text}``."""
    found: list[dict[str, str]] = []
    for item in spec or ():
        if not isinstance(item, dict) or set(item) - {"key", "function", "label"} or not item.get("key"):
            raise ValueError("A footer total is {'key': column, 'function': one of sum, count, avg, min, max}")
        if item.get("function", "sum") not in models.AGGREGATES:
            raise ValueError(f"The footer total of {item['key']!r} must be one of {', '.join(models.AGGREGATES)}, not {item.get('function')!r}")
        if any(other["key"] == item["key"] for other in found):
            raise ValueError(f"The column {item['key']!r} has two footer totals")
        found.append({"key": str(item["key"]), "function": item.get("function", "sum"), "label": str(item.get("label", ""))})
    return found


class _FilterBox(tk.Frame):
    """A small rounded field with a filter icon, above the rows of one column."""

    def __init__(self, master: tk.Misc, variable: tk.StringVar) -> None:
        super().__init__(master, borderwidth=0, highlightthickness=0)
        self._backing = look.Backing(self, radius=6)
        self._focused = False
        self._palette: dict[str, str] = {}
        self.icon = tk.Label(self, borderwidth=0, padx=0, pady=0, cursor="xterm")
        self.entry = tk.Entry(self, borderwidth=2, highlightthickness=0, relief="flat", textvariable=variable, width=1)
        self.hint = look.Hint(self.entry, variable, "Filter")
        self.icon.bind("<Button-1>", lambda _e: self.entry.focus_set())
        for sequence, focused in (("<FocusIn>", True), ("<FocusOut>", False)):
            self.entry.bind(sequence, lambda _e, f=focused: self._focus(f), add="+")

    def fit(self, width: int, height: int) -> None:
        """Lay the parts out for this size; a narrow column has no room for the icon."""
        px = lambda value: look.px(self, value)  # noqa: E731
        with_icon = width >= px(84)
        left = px(26) if with_icon else px(6)
        if with_icon:
            self.icon.place(x=px(8), y=px(3), width=px(16), height=height - px(6))
        else:
            self.icon.place_forget()
        self.entry.place(x=left, y=px(3), width=max(1, width - left - px(6)), height=height - px(6))

    def _focus(self, focused: bool) -> None:
        self._focused = focused
        if self._palette:
            self.restyle(self._palette)

    def restyle(self, palette: dict[str, str]) -> None:
        self._palette = palette
        on = str(self.entry.cget("state")) != "disabled"
        field, ink = (palette["surface"], palette["text"]) if on else (palette["surface_alt"], palette["text_disabled"])
        self.configure(background=palette["surface"])
        self._backing.paint(field, *look.field_edge(self, palette, self._focused and on))
        self.icon.configure(background=field, image=icons.image(self, "filter", look.px(self, 12), palette["text_muted"] if on else palette["text_disabled"]))
        self.entry.configure(background=field, foreground=ink, insertbackground=ink, disabledbackground=field, disabledforeground=ink,
                             selectbackground=palette["accent"], selectforeground=palette["accent_text"])
        self.hint.restyle(field, palette["text_disabled"], self.entry.cget("font"))


class DataGrid(look.Watchable, cells.Panel):
    """A table of a model's rows, drawn from a window of tree items."""

    def __init__(
        self,
        master: tk.Misc,
        columns: Iterable[Any] = (),
        rows: Iterable[Any] = (),
        model: Any = None,
        sortable: bool = True,
        filter_row: bool = False,
        editable: bool = False,
        selectmode: str = "browse",
        first_weekday: int = 0,
        state: str = "normal",
        footer: Iterable[Any] = (),
        zebra: bool = False,
        empty_text: str = "No rows",
        **options: Any,
    ) -> None:
        super().__init__(master, borderwidth=0, highlightthickness=0)
        self._init_panel(options.get("background") or "")
        for name in ("background", "foreground", "font"):
            options.pop(name, None)
        if options:
            raise TypeError(f"DataGrid does not take {', '.join(sorted(options))}")
        if selectmode not in SELECT_MODES:
            raise ValueError(f"selectmode must be one of {', '.join(SELECT_MODES)}, not {selectmode!r}")
        self._init_watch()
        self.sortable = bool(sortable)
        self.editable = bool(editable)
        self.selectmode = selectmode
        self.first_weekday = first_weekday
        self.zebra = bool(zebra)
        self.empty_text = empty_text
        self._source: models.Model | None = None
        self.view: models.ModelView = models.ModelView(models.TableModel())
        self._unsubscribe: Callable[[], None] | None = None
        self._keys: list[str] = []
        self._first = 0
        self._fit = 1  # rows that fit
        self._partial = 0  # 1 when a part of one more row shows at the bottom
        self._row_h = 0
        self._head_h = 0
        self._estimated = False
        self._measure_job: str | None = None
        self._rooms: dict[str, int] = {}  # the space for text in each column
        self._cuts = cells.Cuts(self)
        self._iids: list[str] = []
        self._attached: set[str] = set()
        self._cache: dict[str, tuple[int, tuple[str, ...]]] = {}
        self._selected: set[int] = set()
        self._cursor = -1
        self._anchor = -1
        self._syncing = False
        self._holding = False
        self._column_hint = ""
        self._editor: cells.CellEditor | None = None
        self._edit_row: int | None = None  # where the edited record is now: rows move under an open editor
        self._edit_key = ""
        self._committing = False
        self._carried: dict[str, bool] = {}  # what the row that is changing place was
        self._filter_entries: dict[str, tk.Entry] = {}
        self._filter_boxes: dict[str, _FilterBox] = {}
        self._filter_job: str | None = None
        self._filter_row = bool(filter_row)
        self._state = state if state in {"normal", "disabled"} else "normal"
        self.on_select: Callable[[list[int]], Any] | None = None
        self.on_activate: Callable[[int], Any] | None = None
        self.on_sort: Callable[[str | None, bool], Any] | None = None
        self.on_edit: Callable[[int, str, Any], Any] | None = None
        self.on_validate: Callable[[int, str, Any], Any] | None = None
        self._footer: list[dict[str, str]] = _check_footer(footer)
        self._totals_job: str | None = None
        self._total_labels: dict[str, tk.Label] = {}
        self._total_texts: dict[str, tuple[str, str]] = {}  # per column: the label with its value, and the value alone
        self._build()
        self.model = model if model is not None else models.TableModel(columns, rows, coerce=True)
        self.bind("<Destroy>", self._destroyed, add="+")
        look.follow(self, self._restyle)
        if self._state == "disabled":
            self.set_enabled(False)

    # -- construction
    def _build(self) -> None:
        # Never shown. Tk drops a font that nothing uses, and then loads it again for every measurement.
        self._font_user = tk.Label(self, font="TkDefaultFont")
        edge, cap = look.px(self, cells.EDGE), look.px(self, cells.CAP)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.rowconfigure(0, minsize=cap)
        self.rowconfigure(4, minsize=cap)
        self.tree = self.body = ttk.Treeview(self, show="headings", selectmode="extended")
        self.filters = tk.Frame(self.tree, borderwidth=0, highlightthickness=0, height=1)
        self._side = tk.Frame(self, borderwidth=0, highlightthickness=0)  # the scroll bar, beside the rows only
        self._side_rule = tk.Frame(self._side, borderwidth=0, highlightthickness=0, height=look.px(self, 1))
        self.vbar = ttk.Scrollbar(self._side, orient="vertical", command=self._yview)
        self.hbar = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        hide = look.hide_when_not_needed(self.hbar)

        def x_scrolled(first: str, last: str) -> None:
            hide(first, last)
            self._columns_moved()

        self.tree.configure(xscrollcommand=x_scrolled)
        self.tree.grid(row=1, column=0, sticky="nsew", padx=(edge, 0))
        self.columnconfigure(2, minsize=edge)
        self._side.grid(row=1, column=1, sticky="ns")
        self._side.grid_remove()
        self._side.configure(width=self.vbar.winfo_reqwidth())
        self.hbar.grid(row=2, column=0, sticky="ew", padx=(cap + 2 * edge, 0))
        self.hbar.grid_remove()
        self._hover = cells.Hover(self.tree, lambda: self.enabled, lambda: self._checks.tint())
        self._checks = cells.CheckCells(self.tree, self._check_state, self._row_colour, {
            "<Button-1>": self._press, "<Double-1>": self._double, "<Motion>": lambda event: self._hover.at(event.y),
            **dict.fromkeys(cells.WHEEL, self._wheel), "<Shift-MouseWheel>": self._hwheel})
        self._watch_focus(self.tree)
        self.totals = tk.Frame(self, borderwidth=0, highlightthickness=0)
        self._totals_rule = tk.Frame(self.totals, borderwidth=0, highlightthickness=0)
        if self._footer:
            self.totals.grid(row=3, column=0, columnspan=2, sticky="ew", padx=(edge, 0))
        for sequence, handler in (
            ("<Button-1>", self._press), ("<Double-1>", self._double), ("<Key>", self._key),
            ("<MouseWheel>", self._wheel), ("<Button-4>", self._wheel), ("<Button-5>", self._wheel),
            ("<Shift-MouseWheel>", self._hwheel), ("<Configure>", self._resized), ("<Map>", lambda _e: self._measure_again()),
        ):
            self.tree.bind(sequence, handler, add="+")
        for sequence in ("<B1-Motion>", "<ButtonRelease-1>"):  # a column is being made wider
            self.tree.bind(sequence, lambda _e: look.later(self, self._columns_moved), add="+")
        for sequence in ("<<TreeviewSelect>>",):
            self.tree.bind(sequence, self._native_select)

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self:
            if self._unsubscribe is not None:
                self._unsubscribe()
                self._unsubscribe = None
            self.view.close()

    # -- the model
    @property
    def model(self) -> models.Model | None:
        return self._source

    @model.setter
    def model(self, source: Any) -> None:
        self._close_editor(False)
        if self._unsubscribe is not None:
            self._unsubscribe()
        self.view.close()
        self._source = None if source is None else models.TableModel.of(source)
        self.view = models.ModelView(self._source if self._source is not None else models.TableModel())
        self._unsubscribe = self.view.subscribe(self._view_changed)
        self._selected.clear()
        self._cursor = self._anchor = -1
        self._first = 0
        self._set_columns()
        self._render(force=True)

    def _set_columns(self) -> None:
        columns = self.view.columns
        self._keys = [column.key for column in columns]
        self.tree.configure(columns=self._keys, displaycolumns=self._keys)
        for column in columns:
            self.tree.column(column.key, anchor=self._side_of(column), stretch=True)
        self._checks.keys = [column.key for column in columns if column.type == "bool"]
        self._build_filters()
        self._build_totals()
        self._restyle()

    def _side_of(self, column: models.Column) -> str:
        return cells.anchor_for(column, (self.view.value(row, column.key) for row in range(min(self.view.count(), 20))))

    def _align_columns(self) -> None:
        """Line the columns up again when the first rows are other ones: those without a type go by their values."""
        for column in self.view.columns:
            anchor = self._side_of(column)
            if anchor != str(self.tree.column(column.key, "anchor")):
                self.tree.column(column.key, anchor=anchor)
                self.tree.heading(column.key, anchor=anchor)
                if column.key in self._total_labels:
                    self._total_labels[column.key].configure(anchor=anchor)

    def _restyle(self) -> None:
        if not self.winfo_exists():
            return
        palette = self.palette()
        below = look.px(self, FILTER_HEIGHT + 2) if self._filter_row else 0
        name = look.tree_style(self, palette, look.row_height(self), below=below)
        self.tree.configure(style=name)
        self.tree.tag_configure("hover", background=palette["hover"])
        self._zebra_colour = look.blend(self, palette["surface"], palette["surface_alt"], 0.55)
        self.tree.tag_configure("odd", background=self._zebra_colour)
        self._colours = palette
        prefix = name.partition(".")[0]
        self.vbar.configure(style=f"{prefix}.Vertical.TScrollbar")
        self.hbar.configure(style=f"{prefix}.Horizontal.TScrollbar")
        self._side.configure(background=palette["surface"])
        self._side_rule.configure(background=palette["border"])
        self.filters.configure(background=palette["surface"])
        for box in self._filter_boxes.values():
            box.restyle(palette)
        self.totals.configure(background=palette["surface"])
        self._totals_rule.configure(background=palette["border"])
        for label in self._total_labels.values():
            label.configure(background=palette["surface"], foreground=palette["text"], font=look.font(self, weight="bold"))
        self._checks.restyle(palette, self.enabled)
        self._paint_panel(self.focus_displayof() is self.tree if self.winfo_ismapped() else False)
        self._headings()
        self._cuts.reset()
        self._measure_widths()
        self._row_h = 0
        look.later(self, self._resized)

    def apply_palette(self, palette: dict[str, str] | None) -> None:
        """Colours the designer chose for the preview; a running program gets them from its theme."""
        self._override = palette
        self._restyle()

    def _measure_widths(self) -> None:
        font = look.heading_font(self)
        body = tkfont.nametofont("TkDefaultFont", root=self._root())
        pad = look.px(self, 24 + 20)  # the space at both sides and the sort arrow
        view = self.view
        sample = min(view.count(), 50)
        for column in view.columns:
            wanted = font.measure(column.heading) + pad
            if column.width:
                width = look.px(self, column.width)
            else:
                cell = max((body.measure(view.text(row, column.key)) for row in range(sample)), default=0) + look.px(self, 28)
                width = min(max(wanted, cell, look.px(self, 60)), look.px(self, 320))
            self.tree.column(column.key, minwidth=wanted, width=max(width, wanted))

    def _headings(self) -> None:
        state = self.view.sort_state
        for column in self.view.columns:
            arrow: Any = ""
            if state is not None and state[0] == column.key:
                arrow = icons.image(self, "arrow_down" if state[1] else "arrow_up", look.px(self, 14), self._colours["accent"])
            click = (lambda key=column.key: self.sort_by(key)) if self.sortable and column.sortable else ""
            self.tree.heading(column.key, text=column.heading, image=arrow, anchor=str(self.tree.column(column.key, "anchor")), command=click)

    # -- the filter row
    def _build_filters(self) -> None:
        for box in self._filter_boxes.values():
            box.destroy()
        self._filter_entries, self._filter_boxes = {}, {}
        if not self._filter_row:
            return
        for column in self.view.columns:
            variable = tk.StringVar(self, self.view.text_filters.get(column.key, ""))
            box = _FilterBox(self.filters, variable)
            entry = box.entry
            entry.bind("<KeyRelease>", lambda _e: self._filter_soon())
            entry.bind("<Escape>", lambda _e, key=column.key: self.set_filter_text(key, ""))
            entry.bind("<Down>", lambda _e: self.tree.focus_set())
            entry.configure(state="normal" if self.enabled else "disabled")
            self._filter_entries[column.key], self._filter_boxes[column.key] = entry, box
        look.later(self, self._layout_filters)

    def _columns_moved(self) -> None:
        pad = look.px(self, 24)
        rooms = {key: width - pad for key, _left, width in self._spans() if key not in self._checks.keys}
        if rooms != self._rooms:
            self._rooms = rooms
            if self._iids and self._head_h:
                self._render(force=True)
        self._layout_filters()
        self._layout_totals()
        self._checks.soon()

    def _spans(self) -> list[tuple[str, int, int]]:
        """Where each column is in the window of the tree: ``(key, left, width)``."""
        widths = [int(self.tree.column(key, "width")) for key in self._keys]
        left = round(-self.tree.xview()[0] * sum(widths)) if widths else 0
        spans = []
        for key, width in zip(self._keys, widths):
            spans.append((key, left, width))
            left += width
        return spans

    def _layout_filters(self) -> None:
        if not self._filter_boxes or not self.winfo_exists() or not self._head_h:
            return
        height, gap = look.px(self, FILTER_HEIGHT), look.px(self, 4)
        self.filters.place(x=0, y=self._head_h - height - look.px(self, 8), relwidth=1, height=height)
        for key, left, width in self._spans():
            wide = max(1, width - 2 * gap)
            box = self._filter_boxes[key]
            box.place(x=left + gap, y=0, width=wide, height=height)
            box.fit(wide, height)

    def _filter_soon(self) -> None:
        if self._filter_job is not None:
            self.after_cancel(self._filter_job)
        self._filter_job = self.after(150, self._apply_filters)

    def _apply_filters(self) -> None:
        self._filter_job = None
        if not self.winfo_exists():
            return
        texts = {key: entry.get() for key, entry in self._filter_entries.items()}
        self._preserving(lambda: self.view.set_text_filters(texts))

    def set_filter_text(self, key: str, text: str) -> None:
        """Show only the rows whose ``key`` column contains ``text`` (an empty text removes the filter)."""
        self.view.source.column(key)
        if key in self._filter_entries:
            entry = self._filter_entries[key]
            entry.delete(0, tk.END)
            entry.insert(0, text)
        self._preserving(lambda: self.view.set_text_filter(key, text))

    def set_filter(self, predicate: Callable[[models.Record], bool] | None) -> None:
        """Keep the rows for which ``predicate(record)`` is true."""
        self._preserving(lambda: self.view.set_filter(predicate))

    def clear_filters(self) -> None:
        for entry in self._filter_entries.values():
            entry.delete(0, tk.END)
        self._preserving(self.view.clear_filters)

    # -- the footer: totals of the rows that show
    @property
    def footer(self) -> list[dict[str, str]]:
        return [dict(item) for item in self._footer]

    @footer.setter
    def footer(self, spec: Iterable[Any]) -> None:
        self._footer = _check_footer(spec)
        self._build_totals()

    def _build_totals(self) -> None:
        for label in self._total_labels.values():
            label.destroy()
        self._total_labels = {}
        if not self._footer:
            self.totals.grid_remove()
            return
        known = {column.key for column in self.view.columns}
        if not known:
            self.totals.grid_remove()  # a query has not answered yet: the totals are built when its columns arrive
            return
        for item in self._footer:
            if item["key"] not in known:
                raise ValueError(f"The footer total {item['function']} of {item['key']!r}: the columns are {', '.join(sorted(known))}")
        self.totals.grid()
        self.totals.configure(height=look.px(self, 34))
        for item in self._footer:
            column = self.view.source.column(item["key"])
            self._total_labels[item["key"]] = tk.Label(
                self.totals, anchor=self._side_of(column), borderwidth=0, padx=look.px(self, 12), pady=0
            )
        self._restyle()
        look.later(self, self._layout_totals)
        self._totals_soon()

    def _layout_totals(self) -> None:
        if not self._total_labels or not self.winfo_exists():
            return
        rule = look.px(self, 1)
        height = max(self.totals.winfo_height(), look.px(self, 34)) - rule
        self._totals_rule.place(x=0, y=0, relwidth=1, height=rule)
        font = look.font(self, weight="bold")
        for key, left, width in self._spans():
            label = self._total_labels.get(key)
            if label is not None:
                full, short = self._total_texts.get(key, ("", ""))
                # "Items 50" when the column is wide enough, else only the number (a label that is cut off reads wrong)
                label.configure(text=full if not short or font.measure(full) <= width - look.px(self, 24) else short)
                label.place(x=left, y=rule, width=max(1, width), height=height)

    def _totals_soon(self) -> None:
        if not self._footer or self._totals_job is not None or not self.winfo_exists():
            return
        self._totals_job = self.after_idle(self._show_totals)

    def totals_now(self) -> dict[str, Any]:
        """The footer values, by column: what the rows that show add up to (a filter changes them)."""
        found: dict[str, Any] = {}
        for item in self._footer:
            found[item["key"]] = models.summarize(item["function"], self.view.values(item["key"]))
        return found

    def _show_totals(self) -> None:
        self._totals_job = None
        if not self.winfo_exists() or not self._footer:
            return
        values = self.totals_now()
        for item in self._footer:
            label = self._total_labels.get(item["key"])
            if label is None:
                continue
            value = values[item["key"]]
            if item["function"] == "count":
                text = f"{value:,}"
            else:
                text = self.view.source.column(item["key"]).display(value)
            prefix = item.get("label", "")
            self._total_texts[item["key"]] = (f"{prefix} {text}".strip() if text or prefix else "", text)
        self._layout_totals()

    # -- sorting
    def sort_by(self, key: str) -> None:
        """What a click on a heading does: ascending, then descending, then the model's order."""
        self._close_editor(True)
        self._preserving(lambda: self.view.cycle_sort(key), to_top=True)
        self._headings()
        if self.on_sort is not None:
            state = self.view.sort_state
            self.on_sort(state[0] if state else None, bool(state and state[1]))

    def sort(self, key: str | None, descending: bool = False) -> None:
        self._preserving(lambda: self.view.sort(key, descending), to_top=True)
        self._headings()
        if self.on_sort is not None:
            self.on_sort(key, bool(key and descending))

    def _preserving(self, change: Callable[[], Any], to_top: bool = False) -> None:
        """Run a change that rebuilds the view and keep the same rows selected and in view.

        ``to_top`` (a sort) starts from the first row, so the user sees the head of the new order;
        the cursor row is still brought into sight."""
        self._close_editor(True)  # its row number means nothing once the rows move or are hidden
        sources = [self.view.source_index(row) for row in self._selected if row < self.view.count()]
        before = len(sources)
        cursor = self.view.source_index(self._cursor) if 0 <= self._cursor < self.view.count() else None
        self._holding = True
        try:
            change()
        finally:
            self._holding = False
        self._selected = set(self.view.view_indexes(sources).values())
        self._cursor = self.view_index_of(cursor) if cursor is not None else -1
        if self._cursor is None:
            self._cursor = -1
        self._anchor = self._cursor
        self._first = 0 if to_top else max(0, min(self._first, self.view.count() - self._fit))
        if self._cursor >= 0:
            self._reveal(self._cursor)
        self._render(force=True)
        self._totals_soon()
        if len(self._selected) != before:
            self._selection_changed()  # a filter hid selected rows

    def view_index_of(self, source_index: int) -> int | None:
        return self.view.view_index(source_index)

    # -- the window of rows
    def _resized(self, _event: tk.Event | None = None) -> None:
        if not self.winfo_exists():
            return
        if self.tree.winfo_height() <= 1:
            self._close_editor(True)
            return
        self._measure()
        space = self.tree.winfo_height() - self._head_h
        rows = max(1, space // max(1, self._row_h))
        partial = int(space - rows * self._row_h >= look.px(self, 4))
        if (rows, partial) != (self._fit, self._partial) or not self._iids:
            self._fit, self._partial = rows, partial
            self._render(force=True)
        self._scrollbar()
        self._columns_moved()
        if self.editor is not None:
            self._follow_cell()

    def _follow_cell(self) -> None:
        """Keep the open editor on its cell when the grid gets another size (also by its own scroll bar)."""
        position = -1 if self._edit_row is None else self._edit_row - self._first
        shown = 0 <= position < min(self._fit, len(self._iids))
        box = cells.cell_box(self.tree, self._iids[position], self._edit_key) if shown else None
        if box is None or self.editor is None:
            self._close_editor(True)
        else:
            self.editor.move_to(box)

    def _measure(self) -> None:
        """Row height and heading height as the theme draws them (needs one row on screen)."""
        if self._row_h and self._head_h:
            return
        if not self._iids:
            self._iids.append(self.tree.insert("", "end", iid="g0", values=[""] * len(self._keys)))
            self._attached.add("g0")
        first = self._iids[0]
        if first not in self._attached:  # an empty grid: Tk only tells the place of an item that shows
            self.tree.move(first, "", 0)
        self.tree.update_idletasks()
        box = self.tree.bbox(first)
        if first not in self._attached:
            self.tree.detach(first)
        if box and box[1] > box[3] // 2:  # before it is on screen Tk may give the headings a height of 1
            self._head_h, self._row_h, self._estimated = box[1], box[3], False
            return
        self._row_h = look.row_height(self)
        self._head_h = self._head_h or self._row_h
        self._estimated = True
        if self._measure_job is None and self.tree.winfo_viewable():
            self._measure_job = look.later(self, self._measure_again, 20)

    def _measure_again(self) -> None:
        """Tk had not laid the tree out when it was asked, or it was not on screen: the heights were a guess."""
        self._measure_job = None
        if self._estimated:
            self._row_h = 0
            self._resized()

    @property
    def visible_rows(self) -> int:
        """How many rows fit in the grid."""
        return self._fit

    @property
    def first_visible(self) -> int:
        return self._first

    @property
    def row_count(self) -> int:
        return self.view.count()

    def _render(self, force: bool = False) -> None:
        """Make the tree items show the rows from ``first`` on: those that fit, and one that shows in part."""
        count = self.view.count()
        self._first = max(0, min(self._first, max(0, count - self._fit)))
        shown = min(self._fit + self._partial, count - self._first)
        while len(self._iids) < max(shown, 1):
            iid = f"g{len(self._iids)}"
            self._iids.append(self.tree.insert("", "end", iid=iid, values=[""] * len(self._keys)))
            self._attached.add(iid)
        if force:
            self._cache.clear()
        for position, iid in enumerate(self._iids):
            if position < shown:
                self._draw_row(position, iid)
            elif iid in self._attached:
                self.tree.detach(iid)
                self._attached.discard(iid)
                self._cache.pop(iid, None)
        self._sync_selection()
        self._scrollbar()
        self._hover.refresh()
        self._checks.soon()
        filtered = count == 0 and self._source is not None and self._source.count() > 0
        self._show_empty("" if count else NO_MATCH if filtered else self.empty_text, 0.6)

    def _draw_row(self, position: int, iid: str) -> None:
        row = self._first + position
        view = self.view
        texts = tuple(self._cuts.cut(view.text(row, key), self._rooms.get(key, 0)) for key in self._keys)
        if self._cache.get(iid) != (row, texts):
            self.tree.tk.call(self.tree._w, "item", iid, "-values", texts)  # type: ignore[attr-defined]
            if self.zebra:
                self.tree.tk.call(self.tree._w, "tag", "add" if row % 2 else "remove", "odd", iid)  # type: ignore[attr-defined]
            if self._checks.keys:
                self._checks.soon()
            self._cache[iid] = (row, texts)
        if iid not in self._attached:
            self.tree.move(iid, "", position)
            self._attached.add(iid)

    def _scrollbar(self) -> None:
        count = self.view.count()
        if count <= self._fit:
            self.vbar.set(0.0, 1.0)
            self._side.grid_remove()
            return
        rule = look.px(self, 1)
        self._side_rule.place(x=0, y=self._head_h - rule, relwidth=1, height=rule)
        self.vbar.place(x=0, y=self._head_h, relwidth=1, relheight=1, height=-self._head_h)
        self._side.grid()
        self.vbar.set(self._first / count, min(1.0, (self._first + self._fit) / count))

    def _yview(self, what: str, amount: str, unit: str | None = None) -> None:
        count = self.view.count()
        if what == "moveto":
            first = round(float(amount) * count)
        else:
            step = int(float(amount)) * (self._fit - 1 if unit == "pages" else 1)
            first = self._first + step
        self.scroll_to(first)

    def scroll_to(self, first: int) -> None:
        """Show the rows from ``first`` on (the last rows fill the window)."""
        self._close_editor(True)
        first = max(0, min(int(first), max(0, self.view.count() - self._fit)))
        if first != self._first:
            self._first = first
            self._render()

    def see(self, row: int) -> None:
        """Scroll as little as needed to show a row."""
        self._reveal(row)
        self._render()

    def _reveal(self, row: int) -> None:
        if row < self._first:
            self._first = row
        elif row >= self._first + self._fit:
            self._first = row - self._fit + 1
        self._first = max(0, min(self._first, max(0, self.view.count() - self._fit)))

    def _wheel(self, event: tk.Event) -> str:
        if not self.enabled:
            return "break"
        if event.num == 4 or getattr(event, "delta", 0) > 0:
            step = -WHEEL_ROWS
        else:
            step = WHEEL_ROWS
        if getattr(event, "delta", 0) and abs(event.delta) < 120:  # a smooth wheel sends small deltas
            step = -1 if event.delta > 0 else 1
        self.scroll_to(self._first + step)
        return "break"

    def _hwheel(self, event: tk.Event) -> str:
        self.tree.xview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    # -- following the model
    def _view_changed(self, change: models.Change) -> None:
        if self._holding:
            return
        self._totals_soon()
        count = self.view.count()
        if change.kind == "reset" or self._committing:  # its value is in the model: on_edit must find it closed
            self._close_editor(False)
        if change.kind == "reset":
            self._selected.clear()
            self._cursor = self._anchor = -1
            self._first = 0 if count <= self._fit else min(self._first, count - self._fit)
            if [column.key for column in self.view.columns] != self._keys:
                self._set_columns()
            else:
                self._align_columns()
            self._render(force=True)
            self._selection_changed()
            return
        if change.kind == "update":
            if change.index == self._edit_row and (change.keys is None or self._edit_key in change.keys):
                self._close_editor(False)  # the cell being edited got another value
            position = change.index - self._first
            if 0 <= position < self._fit + self._partial and position < len(self._iids) and change.index < count:
                self._draw_row(position, self._iids[position])
            return
        if change.kind == "insert" and count == change.count:  # the first rows of an empty grid
            self._align_columns()
        self._shift_selection(change)
        if self.editor is not None and self._edit_row is not None:
            self._reveal(self._edit_row)
            self._render()
            box = cells.cell_box(self.tree, self._iids[self._edit_row - self._first], self._edit_key)
            if box is not None:
                self.editor.move_to(box)
        elif change.index < self._first + self._fit + self._partial:
            self._render()
        else:
            self._scrollbar()
        if not self._carried:  # the row is on its way to its new place: tell once, when it is there
            self._selection_changed()

    def _shift_selection(self, change: models.Change) -> None:
        low, amount = change.index, change.count
        if change.kind == "insert":
            self._selected = {row + amount if row >= low else row for row in self._selected}
            for name in ("_cursor", "_anchor"):
                value = getattr(self, name)
                if value >= low:
                    setattr(self, name, value + amount)
            if self._edit_row is not None and self._edit_row >= low:
                self._edit_row += amount
            carried, self._carried = self._carried, {}
            if carried.get("selected"):
                self._selected.add(low)
            for name in ("_cursor", "_anchor", "_edit_row"):
                if carried.get(name):
                    setattr(self, name, low)
            return
        high = low + amount
        if self.view.moving:
            self._carried = {name: getattr(self, name) == low for name in ("_cursor", "_anchor", "_edit_row")}
            self._carried["selected"] = low in self._selected
        if self._edit_row is not None:
            if self._edit_row >= high:
                self._edit_row -= amount
            elif self._edit_row >= low:
                self._edit_row = None
                if not self.view.moving:
                    self._close_editor(False)
        self._selected = {row - amount if row >= high else row for row in self._selected if not low <= row < high}
        for name in ("_cursor", "_anchor"):
            value = getattr(self, name)
            if low <= value < high:
                setattr(self, name, -1)
            elif value >= high:
                setattr(self, name, value - amount)

    # -- selection
    @property
    def selection(self) -> list[int]:
        """The selected rows, as grid indexes in order."""
        return sorted(self._selected)

    @property
    def selected_rows(self) -> list[Any]:
        """The model's rows that are selected (dicts, objects or tuples as the program gave them)."""
        return [self.view.row(row) for row in sorted(self._selected)]

    @property
    def cursor(self) -> int:
        return self._cursor

    def select(self, row: int, extend: bool = False, toggle: bool = False) -> None:
        """Select a row (all rows between the anchor and it with ``extend``, or flip it with ``toggle``)."""
        count = self.view.count()
        if self.selectmode == "none" or not 0 <= row < count:
            return
        if self.selectmode == "browse":
            extend = toggle = False
        if extend and self._anchor >= 0:
            low, high = sorted((self._anchor, row))
            self._selected = set(range(low, high + 1))
        elif toggle:
            self._selected ^= {row}
            self._anchor = row
        else:
            self._selected = {row}
            self._anchor = row
        self._cursor = row
        self._reveal(row)
        self._render()
        self._selection_changed()

    def select_all(self) -> None:
        if self.selectmode == "extended" and self.view.count() <= SELECT_ALL_LIMIT:
            self._selected = set(range(self.view.count()))
            self._sync_selection()
            self._selection_changed()

    def clear_selection(self) -> None:
        if self._selected:
            self._selected.clear()
            self._sync_selection()
            self._selection_changed()

    def _selection_changed(self) -> None:
        if self.on_select is not None:
            self.on_select(self.selection)
        self._changed()

    @property
    def value(self) -> list[int]:
        return self.selection

    @value.setter
    def value(self, rows: Iterable[int] | None) -> None:
        wanted = {int(row) for row in rows or ()}
        if any(not 0 <= row < self.view.count() for row in wanted):
            raise ValueError("A selected row is not in the grid")
        self._selected = wanted if self.selectmode == "extended" else set(sorted(wanted)[:1])
        self._cursor = self._anchor = min(self._selected, default=-1)
        self._sync_selection()
        self._selection_changed()

    def _sync_selection(self) -> None:
        wanted = [
            iid for position, iid in enumerate(self._iids)
            if iid in self._attached and self._first + position in self._selected
        ]
        self._syncing = True
        try:
            current = set(self.tree.selection())
            if current != set(wanted):
                self.tree.selection_set(wanted)
            focus = ""
            if self._first <= self._cursor < self._first + min(self._fit + self._partial, len(self._iids)):
                focus = self._iids[self._cursor - self._first]
            self.tree.focus(focus)
        finally:
            self._syncing = False
        self._checks.soon()

    def _check_state(self, iid: str, key: str) -> str:
        """The picture for a cell of a yes-or-no column; "" for one without a value."""
        text = self.tree.set(iid, key)
        return {models.CHECKED: "on", models.UNCHECKED: "off"}.get(text, "")

    def _row_colour(self, iid: str) -> str:
        """The background that the tree gives a row now."""
        row = self._first + self._iids.index(iid)
        if row in self._selected:
            return self._colours["accent_soft"]
        if row == self._cursor and self.focus_displayof() is self.tree or iid == self._hover.row:
            return self._colours["hover"]
        return self._zebra_colour if self.zebra and row % 2 else self._colours["surface"]

    def _native_select(self, _event: tk.Event) -> None:
        if not self._syncing:  # a native selection the grid did not make: put its own back
            self._sync_selection()

    def _row_at(self, y: int) -> int | None:
        iid = self.tree.identify_row(y)
        if iid not in self._attached or iid not in self._iids:
            return None
        row = self._first + self._iids.index(iid)
        return row if row < self.view.count() else None

    def _column_at(self, x: int) -> str | None:
        name = self.tree.identify_column(x)
        if not name.startswith("#") or int(name[1:]) < 1:
            return None
        return self._keys[int(name[1:]) - 1]

    def _press(self, event: tk.Event) -> str | None:
        self._close_editor(True)
        region = self.tree.identify_region(event.x, event.y)
        self.tree.focus_set()
        if region in {"heading", "separator"}:
            return None  # the heading's own command sorts and the separator resizes
        row = self._row_at(event.y)
        if row is None or not self.enabled:
            return "break"
        key = self._column_at(event.x)
        self._column_hint = key or self._column_hint
        control, shift = bool(event.state & 0x4), bool(event.state & 0x1)
        self.select(row, extend=shift, toggle=control)
        if key is not None and self.editable and self._is_check(key) and not (shift or control):
            self.toggle_cell(row, key)
        return "break"

    def _double(self, event: tk.Event) -> str | None:
        region = self.tree.identify_region(event.x, event.y)
        if region != "cell" or not self.enabled:
            return None
        row = self._row_at(event.y)
        key = self._column_at(event.x)
        if row is None:
            return "break"
        self.select(row)
        if self.editable and key is not None and self._can_edit(key):
            if not self._is_check(key):
                self.edit(row, key)
        elif self.on_activate is not None:
            self.on_activate(row)
        return "break"

    def _is_check(self, key: str) -> bool:
        return self.view.column(key).editor_kind == "check" and self._can_edit(key)

    def _can_edit(self, key: str) -> bool:
        return self.editable and self.view.editable and self.view.column(key).editable

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        key = event.keysym
        shift, control = bool(event.state & 0x1), bool(event.state & 0x4)
        count = self.view.count()
        if key in {"Up", "Down", "Prior", "Next", "Home", "End"}:
            if not count:
                return "break"
            cursor = self._cursor if self._cursor >= 0 else (0 if key in {"Down", "Next"} else count - 1)
            if key == "Home":
                target = 0
            elif key == "End":
                target = count - 1
            else:
                step = {"Up": -1, "Down": 1, "Prior": -max(1, self._fit - 1), "Next": max(1, self._fit - 1)}[key]
                target = cursor + step if self._cursor >= 0 else cursor
            target = max(0, min(count - 1, target))
            if control and key not in {"Home", "End"}:
                self._cursor = target
                self._reveal(target)
                self._render()
            else:
                self.select(target, extend=shift)
            return "break"
        if key in {"a", "A"} and control:
            self.select_all()
            return "break"
        if key == "space" and self._cursor >= 0:
            if control:
                self.select(self._cursor, toggle=True)
            elif self.editable:
                target = self._check_key()
                if target is not None:
                    self.toggle_cell(self._cursor, target)
            return "break"
        if key in {"F2", "Return", "KP_Enter"} and self._cursor >= 0:
            if self.editable:
                target = self._first_editable_key()
                if target is not None:
                    self.edit(self._cursor, target)
            elif key != "F2" and self.on_activate is not None:
                self.on_activate(self._cursor)
            return "break"
        if key == "Escape":
            self.clear_selection()
            return "break"
        if key in {"Left", "Right"}:
            self.tree.xview_scroll(-1 if key == "Left" else 1, "units")
            return "break"
        return None

    # -- editing
    def _editable_keys(self) -> list[str]:
        return [column.key for column in self.view.columns if self._can_edit(column.key) and column.editor_kind != "check"]

    def _check_key(self) -> str | None:
        """The check box column Space toggles: the one last clicked, else the first."""
        keys = [key for key in self._keys if self._is_check(key)]
        return self._column_hint if self._column_hint in keys else keys[0] if keys else None

    def _first_editable_key(self) -> str | None:
        keys = self._editable_keys()
        if self._column_hint in keys:
            return self._column_hint
        return keys[0] if keys else None

    @property
    def editor(self) -> cells.CellEditor | None:
        return self._editor if self._editor is not None and not self._editor.closed else None

    def toggle_cell(self, row: int, key: str) -> None:
        """Flip a check box cell and write it to the model."""
        if not self._is_check(key):
            raise ValueError(f"{key!r} is not a check box column")
        current = self.view.value(row, key)
        self._store(row, key, not bool(current))

    def edit(self, row: int, key: str) -> bool:
        """Open the editor on a cell. Returns False when the cell cannot be edited."""
        if not 0 <= row < self.view.count() or key not in self._keys or not self._can_edit(key):
            return False
        column = self.view.column(key)
        if column.editor_kind == "check":
            self.toggle_cell(row, key)
            return True
        self._close_editor(True)
        self.select(row)
        self._reveal(row)
        self._render()
        self.tree.update_idletasks()
        iid = self._iids[row - self._first]
        box = cells.cell_box(self.tree, iid, key)
        if box is None:
            return False
        self._column_hint = key
        self._edit_row, self._edit_key = row, key
        stored: list[int | None] = []  # where the record went when the value was stored
        self._editor = cells.CellEditor(
            self.tree, box, column, self.view.value(row, key), lambda value: self._accept_edit(value, stored), lambda: None,
            lambda step: self._move_edit(step, stored[-1] if stored else self._edit_row, key), self._colours, self.first_weekday,
        )
        return True

    def _accept_edit(self, value: Any, stored: list[int | None]) -> str:
        """What the open editor calls with its value; Tab then goes on from where the record is now."""
        if self._edit_row is None:
            return ""
        editor = self._editor
        source = self.view.source_index(self._edit_row)
        self._committing = True
        try:
            message = self._store(self._edit_row, self._edit_key, value)
        finally:
            self._committing = False
        if not message:
            stored.append(self.view.view_index(source))
            if self._editor is None or self._editor is editor:  # on_edit may have opened the next one
                self._edit_row = stored[-1]
        return message

    def _store(self, row: int, key: str, value: Any) -> str:
        """Take an edited value: ``on_validate`` may refuse it, then it goes to the model, then ``on_edit``."""
        if self.on_validate is not None:
            reason = self.on_validate(row, key, value)
            if isinstance(reason, str) and reason:
                return reason
            if reason is False:
                return "This value is not accepted."
        source = self.view.source_index(row)
        try:
            self.view.set_value(row, key, value)  # the model announces it and the row redraws
        except models.EditRefused as refusal:
            return str(refusal)  # the editor stays open with what was typed, and shows why
        finally:
            self._committing = False
        moved = self.view.view_index(source)
        if moved is not None and moved != row:
            self.select(moved)  # a sort on this column moved the row: the selection goes with it
        if self.on_edit is not None:
            self.on_edit(moved if moved is not None else row, key, value)
        return ""

    def _move_edit(self, step: int, row: int | None, key: str) -> None:
        keys = self._editable_keys()
        count = self.view.count()
        if not keys or not count or row is None:  # None: a filter hid the record because of the edit
            return
        spot = row * len(keys) + (keys.index(key) if key in keys else 0) + step
        if not 0 <= spot < count * len(keys):
            return
        target = (spot // len(keys), keys[spot % len(keys)])
        look.later(self, lambda: self.edit(*target))

    def _close_editor(self, accept: bool) -> None:
        editor = self._editor
        self._editor = None
        if editor is None or editor.closed:
            return
        if accept and editor.finish(True):
            return
        editor.finish(False)

    # -- enabled
    def _apply_enabled(self) -> None:
        self._state = "normal" if self.enabled else "disabled"
        self.tree.state(["!disabled"] if self.enabled else ["disabled"])
        for box in self._filter_boxes.values():
            box.entry.configure(state="normal" if self.enabled else "disabled")
            box.restyle(self._colours)
        self._hover.refresh()
        self._checks.restyle(self._colours, self.enabled)


__all__ = ["DataGrid"]
