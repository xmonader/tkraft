"""The columns of a grid: frozen, hidden, moved, made to fit, and saved. Standard library only.

    grid = DataGrid(root, model=people, frozen=1)
    grid.frozen = "name"                        # every column up to this one stays while the others scroll sideways
    grid.hide_column("notes")
    grid.move_column("team", 0)
    grid.on_columns_changed = lambda layout: settings.set("people", layout)      # a dictionary that JSON can hold
    grid.apply_column_layout(settings.get("people", {}))

A right click on a heading opens a menu for its column: sort by it alone or after the other columns, group, freeze,
move, fit and hide, and the list of the columns. With the keyboard, Ctrl+Left and Ctrl+Right choose a column (a line
under its heading shows which) and Alt+Down, the Menu key or Shift+F10 opens the menu. ``column_menu=False`` turns it
off. When the program binds the Menu key or Shift+F10 on ``grid.tree`` itself, its own menu opens instead. F3 sorts by
the chosen column as a click does, and Shift+F3 as a click with Shift.

A heading can be dragged to another place; ``movable_columns=False`` turns that off. A double click on the border of a
column fits it to the rows on screen.

``frozen`` counts the visible columns at the left that stay, whichever they are: a column that is moved among them
pushes the last of them out. At least one column always scrolls, and when the grid is too narrow for the frozen ones the
last of them scroll along until there is room again.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable, Mapping
from functools import partial
from tkinter import font as tkfont
from tkinter import ttk
from typing import TYPE_CHECKING, Any

from . import cells as cells
from . import look as look
from . import model as models
from . import navigation as navigation
from . import paint as paint

SCROLL_ROOM = 80  # the least width that is left for the columns that scroll, in design pixels
SIDE_STEP = 40  # how far one step sideways goes
DRAG_START = 6  # a heading that moves less than this was clicked
DRAG_EDGE = 36  # so close to an edge a dragged heading scrolls the grid
DRAG_MS = 30


class _HeadingDrag:
    """A heading that the mouse holds: first a click, a drag once the pointer has moved far enough."""

    def __init__(self, tree: ttk.Treeview, key: str, x: int, y: int, add: bool) -> None:
        self.tree, self.key, self.x, self.y = tree, key, x, y  # where it was pressed, on the screen
        self.now = x
        self.add = add  # Shift was held: a click sorts by this column after the others
        self.active = False
        self.slot: int | None = None  # the place among the visible columns that it would get
        self.job: str | None = None
        self.mark: tk.Frame | None = None
        self.ghost: tk.Label | None = None


_DIGITS = (  # as one line each, in a box 4 wide and 6 high
    (2, 0, .6, .7, 0, 3, .6, 5.3, 2, 6, 3.4, 5.3, 4, 3, 3.4, .7, 2, 0),
    (.6, 1.3, 2.3, 0, 2.3, 6),
    (.1, 1.4, .7, .3, 2, 0, 3.4, .4, 3.8, 1.6, 3.2, 3, 0, 6, 4, 6),
    (.2, .5, 1.9, 0, 3.4, .4, 3.7, 1.6, 2.9, 2.6, 1.6, 2.8, 3.1, 3.1, 4, 4.3, 3.4, 5.6, 1.9, 6, 0, 5.4),
    (3, 6, 3, 0, 0, 4.3, 4, 4.3),
    (3.7, 0, .6, 0, .3, 2.7, 2, 2.3, 3.6, 2.9, 4, 4.2, 3.4, 5.5, 1.8, 6, 0, 5.4),
    (3.5, .4, 2, 0, .6, .9, 0, 3, .1, 4.6, .8, 5.7, 2, 6, 3.4, 5.6, 4, 4.3, 3.5, 3, 2, 2.5, .7, 3, .1, 4),
    (0, 0, 4, 0, 1.4, 6),
    (2, 2.8, .6, 2.3, .3, 1.2, .9, .2, 2, 0, 3.1, .2, 3.7, 1.2, 3.4, 2.3, 2, 2.8, .5, 3.5, 0, 4.6, .6, 5.6, 2, 6, 3.4, 5.6, 4, 4.6, 3.5, 3.5, 2, 2.8),
    (.5, 5.6, 2, 6, 3.4, 5.1, 4, 3, 3.9, 1.4, 3.2, .3, 2, 0, .6, .4, 0, 1.7, .5, 3, 2, 3.5, 3.3, 3, 3.9, 2),
)


def sort_mark(widget: tk.Misc, number: int, descending: bool, colour: str) -> tk.PhotoImage:
    """The arrow of a column that sorts together with others, and its place among them. With one digit it fits in the room
    that every heading keeps for the arrow."""
    unit = look.px(widget, 1000) / 1000
    line = 1.15 * unit
    tip, back = (10.5, 7.0) if descending else (3.5, 7.0)
    arrow = [(5.0, 14 - tip), (5.0, tip), (1.5, back), (5.0, tip), (8.5, back)]
    strokes = [([(x * unit, y * unit) for x, y in arrow], line, colour)]
    left = 11.0
    for digit in map(int, str(number)):
        flat = _DIGITS[digit]
        strokes.append(([((left + x * 1.15) * unit, (3.55 + y * 1.15) * unit) for x, y in zip(flat[::2], flat[1::2])], line, colour))
        left += 7
    return paint.strokes(widget, look.px(widget, left - 1), look.px(widget, 14), strokes)


class ColumnTools:
    """The part of ``DataGrid`` that arranges the columns."""

    view: models.ModelView
    tree: ttk.Treeview
    on_columns_changed: Callable[[dict[str, Any]], Any] | None

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...  # the other parts of DataGrid

    def _init_columns(self, column_menu: bool, movable_columns: bool) -> None:
        self.column_menu = bool(column_menu)
        self.movable_columns = bool(movable_columns)
        self.on_columns_changed = None
        self._order: list[str] = []  # every column, in the order of the screen
        self._hidden: set[str] = set()
        self._shown: list[str] = []
        self._frozen_part = 0  # how many of _order are frozen, the hidden ones included
        self._frozen_keys: list[str] = []  # those that are frozen now: fewer in a narrow grid
        self._frozen_wish: Any = 0  # what was asked for while the columns were not known
        self._layout_wish: Mapping[str, Any] | None = None
        self._layout_told: dict[str, Any] = {}
        self._widths: dict[str, float] = {}  # the widths that somebody chose, in design pixels
        self._natural: dict[str, int] = {}  # the widths by the content
        self._least: dict[str, int] = {}  # the widths of the headings
        self._trees: list[ttk.Treeview] = [self.tree]
        self.frozen_tree: ttk.Treeview | None = None
        self._frozen_edge: tk.Frame | None = None
        self._frozen_filters: tk.Frame | None = None
        self._frozen_totals: tk.Frame | None = None
        self._frozen_checks: cells.CheckCells | None = None
        self._resizing: tuple[str, int, int] | None = None  # the column, where the pointer was, its width then
        self._drag: _HeadingDrag | None = None
        self._popup: navigation.PopupMenu | None = None
        self._column_mark: tk.Frame | None = None  # under the heading of the column that the keyboard chose

    # -- what a program calls
    @property
    def column_order(self) -> list[str]:
        """The keys of all columns in the order of the screen, the hidden ones included. It can be set to another order."""
        return list(self._order)

    @column_order.setter
    def column_order(self, keys: Iterable[str]) -> None:
        wanted = list(keys)
        if sorted(wanted) != sorted(self._order):
            raise ValueError(f"column_order must name every column once ({', '.join(self._order)}), not {wanted!r}")
        self._rearrange(wanted)

    @property
    def visible_columns(self) -> list[str]:
        """The keys of the columns that show, from left to right."""
        return list(self._shown)

    @property
    def frozen(self) -> int:
        """How many visible columns stay at the left. Set a number, the key of the last one, or a list of keys (which
        moves those columns to the left)."""
        return sum(key not in self._hidden for key in self._order[:self._frozen_part])

    @frozen.setter
    def frozen(self, wanted: int | str | Iterable[str] | None) -> None:
        if not self._order:
            self._frozen_wish = wanted  # a query has not answered yet
            return
        self._close_editor(True)
        self._freeze(wanted)
        self._arrange()
        self._columns_changed()

    def _freeze(self, wanted: Any) -> None:
        """Note which columns are to be frozen, without drawing."""
        if wanted is None:
            wanted = 0
        if isinstance(wanted, str):
            self._known(wanted, "frozen")
            if wanted in self._hidden:
                raise ValueError(f"frozen names {wanted!r}, which is hidden")
            count = self._visible().index(wanted) + 1
        elif isinstance(wanted, int) and not isinstance(wanted, bool):
            count = wanted
            if not 0 <= count <= len(self._visible()):
                raise ValueError(f"frozen must be 0 to {len(self._visible())}, the number of visible columns, not {wanted}")
        elif isinstance(wanted, Iterable):
            keys = list(wanted)
            for key in keys:
                self._known(key, "frozen")
            if len(set(keys)) != len(keys):
                raise ValueError(f"frozen names a column twice: {keys!r}")
            self._order = keys + [key for key in self._order if key not in keys]
            self._frozen_part = len(keys)
            return
        else:
            raise ValueError(f"frozen must be a number, a column or a list of columns, not {wanted!r}")
        self._frozen_part = self._order.index(self._visible()[count - 1]) + 1 if count else 0

    def hide_column(self, key: str) -> None:
        """Take a column off the screen. Its filter box goes with it, and so does what was typed there. ValueError for the last
        visible one."""
        self._known(key)
        if key in self._hidden:
            return
        if len(self._shown) < 2:
            raise ValueError(f"key names {key!r}, the last visible column, which cannot be hidden")
        self._close_editor(True)
        self._hidden.add(key)
        self._arrange()
        if key in self.view.text_filters:  # nothing on screen would tell why rows are missing
            self.set_filter_text(key, "")
        self._columns_changed()

    def show_column(self, key: str) -> None:
        """Show a hidden column again, in its old place."""
        self._known(key)
        if key in self._hidden:
            self._close_editor(True)
            self._hidden.discard(key)
            self._arrange()
            self._columns_changed()

    def move_column(self, key: str, index: int) -> None:
        """Put a column at a place among the visible ones, counted from 0 at the left."""
        self._known(key)
        others = [name for name in self._visible() if name != key]
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index <= len(others):
            raise ValueError(f"index must be 0 to {len(others)}, not {index!r}")
        order = [name for name in self._order if name != key]
        order.insert(order.index(others[index]) if index < len(others) else order.index(others[-1]) + 1 if others else 0, key)
        self._rearrange(order)

    def _rearrange(self, order: list[str]) -> None:
        if order == self._order:
            return
        self._close_editor(True)
        count = self.frozen
        self._order = order
        self._freeze(count)
        self._arrange()
        self._columns_changed()

    def fit_column(self, key: str) -> None:
        """Make a column as wide as its heading and the texts of the rows on screen need, at most as wide as the grid."""
        self._known(key)
        self._close_editor(True)
        body = tkfont.nametofont("TkDefaultFont", root=self._root())
        rows = [self._row_on(self._first + n) for n in range(min(self._fit + self._partial, self._line_count() - self._first))]
        wide = max((body.measure(self.view.text(row, key).partition("\n")[0]) for row in rows if row is not None), default=0)
        most = max(self.winfo_width() - look.px(self, SCROLL_ROOM), look.px(self, 120))
        self._choose_width(key, max(self._least[key], min(wide + look.px(self, 28), most)))

    def column_layout(self) -> dict[str, Any]:
        """How the columns are arranged, as a dictionary that JSON can hold: ``order``, ``widths`` (in design
        pixels, of the columns whose width somebody chose; the others share the room), ``hidden``, ``frozen``, ``sort`` (``[column, descending]`` or None) and ``groups``.
        When several columns sort, ``sort`` is the first and ``sort_then`` a list of the others."""
        sorts = [list(each) for each in self.view.sort_columns]
        widths = {key: round(self._widths[key]) for key in self._order if key in self._widths}
        layout = {"order": list(self._order), "widths": widths, "hidden": [key for key in self._order if key in self._hidden],
                  "frozen": self.frozen, "sort": sorts[0] if sorts else None, "groups": list(self.view.group_keys)}
        if len(sorts) > 1:
            layout["sort_then"] = sorts[1:]
        return layout

    def apply_column_layout(self, layout: Mapping[str, Any]) -> None:
        """Arrange the columns as ``column_layout`` described them. A part that is missing stays as it is; columns that no
        longer exist and values that make no sense are passed over, so a file of an older version does no harm. A
        column that the layout does not know keeps its place after its neighbour. Before a query has given the grid its
        columns the layout waits for them."""
        if not isinstance(layout, Mapping):
            raise ValueError(f"layout must be a dictionary, not {layout!r}")
        if not self._order:
            self._layout_wish = dict(layout)
            return
        self._close_editor(True)
        count = self.frozen

        def names(part: str) -> list[str] | None:
            found = layout.get(part)
            if not isinstance(found, list | tuple):
                return None
            return list(dict.fromkeys(key for key in found if isinstance(key, str) and key in self._natural))

        order, hidden, widths = names("order"), names("hidden"), layout.get("widths")
        if order:
            for place, key in enumerate(self._order):
                if key not in order:
                    order.insert(order.index(self._order[place - 1]) + 1 if place else 0, key)
            self._order = order
        if hidden is not None:
            self._hidden = set(hidden)
            if len(self._hidden) == len(self._order):
                self._hidden.discard(self._order[0])
        if isinstance(widths, Mapping):
            for key, width in widths.items():
                if key in self._natural and isinstance(width, int | float) and not isinstance(width, bool) and 0 < width < 100_000:
                    self._widths[key] = float(width)
        wanted = layout.get("frozen")
        if isinstance(wanted, int) and not isinstance(wanted, bool) and wanted >= 0:
            count = wanted
        self._freeze(min(count, len(self._visible())))
        self._arrange()
        for key in self._hidden & set(self.view.text_filters):
            self.set_filter_text(key, "")
        sort = layout.get("sort", False)
        if sort is None:
            if self.view.sort_state is not None:
                self.sort(None)
        elif sort is not False:
            others = layout.get("sort_then")
            sorts = self._sorts_from([sort, *(others if isinstance(others, list | tuple) else ())])
            if sorts and sorts != self.view.sort_columns:
                if len(sorts) == 1:
                    self.sort(*sorts[0])
                else:
                    self.sort_columns = sorts
        groups = names("groups")
        if groups is not None and tuple(groups) != self.view.group_keys:
            self.group_by(groups)
        self._columns_changed()

    # -- the state behind it
    def _sorts_from(self, saved: Iterable[Any]) -> list[tuple[str, bool]]:
        """What a saved layout sorts by, without the parts that make no sense here."""
        found: dict[str, bool] = {}
        for item in saved:
            if isinstance(item, list | tuple) and len(item) == 2 and isinstance(item[0], str) and item[0] in self._natural:
                if self.view.column(item[0]).sortable:
                    found.setdefault(item[0], bool(item[1]))
        return list(found.items())

    def _known(self, key: Any, argument: str = "key") -> None:
        if key not in self._order:
            raise ValueError(f"{argument} names {key!r}, which is not a column of the grid")

    def _visible(self) -> list[str]:
        return [key for key in self._order if key not in self._hidden]

    def _columns_changed(self) -> None:
        """Tell the program, once per real change: two grids that copy each other must come to rest."""
        layout = self.column_layout()
        if layout != self._layout_told:
            self._layout_told = layout
            if self.on_columns_changed is not None:
                self.on_columns_changed(layout)

    def _take_columns(self, keys: list[str]) -> None:
        """The model has these columns now. Those that it had before keep their place, width and visibility."""
        first = not self._order
        kept = [key for key in self._order if key in keys]
        count = min(self.frozen, len([key for key in kept if key not in self._hidden]))
        for place, key in enumerate(keys):
            if key not in kept:
                kept.insert(kept.index(keys[place - 1]) + 1 if place else 0, key)
        self._order = kept
        self._hidden &= set(keys)
        if len(self._hidden) == len(kept):
            self._hidden.clear()
        self._widths = {key: width for key, width in self._widths.items() if key in keys}
        if first and keys:
            wish, self._frozen_wish = self._frozen_wish, 0
            self._freeze(wish)
        else:
            self._freeze(count)

    def _scale(self) -> float:
        return look.px(self, 1000) / 1000  # type: ignore[arg-type]

    def _wanted_width(self, key: str) -> int:
        chosen = self._widths.get(key)
        return max(self._least[key], self._natural[key] if chosen is None else round(chosen * self._scale()))

    def _width_of(self, key: str) -> int:
        return int(self._tree_of(key).column(key, "width"))

    def _choose_width(self, key: str, width: int) -> None:
        self._widths[key] = width / self._scale()
        self._arrange()
        self._columns_changed()

    def _tree_of(self, key: str) -> ttk.Treeview:
        """The tree that shows a column."""
        return self.frozen_tree if self.frozen_tree is not None and key in self._frozen_keys else self.tree

    def _anchor_of(self, key: str) -> str:
        return str(self.tree.column(key, "anchor"))

    # -- showing it
    def _fitting_frozen(self) -> list[str]:
        """The columns to freeze: at least one is left to scroll, with some room."""
        found = [key for key in self._order[:self._frozen_part] if key not in self._hidden][:max(0, len(self._shown) - 1)]
        if found and self.winfo_width() > 1:
            bar = self.vbar.winfo_reqwidth() if self._line_count() > self._fit else 0
            room = self.winfo_width() - bar - look.px(self, SCROLL_ROOM)
            while found and sum(map(self._wanted_width, found)) > room:
                found.pop()
        return found

    def _arrange(self) -> None:
        """Bring both trees in line with the order, the hidden and the frozen columns and the widths."""
        self._shown = self._visible()
        self._frozen_keys = self._fitting_frozen()
        if self._frozen_keys and self.frozen_tree is None:
            self._make_frozen()
        rest = self._shown[len(self._frozen_keys):]
        shown = self.tree.tk.splitlist(self.tree.cget("displaycolumns"))
        if tuple(map(str, shown)) != tuple(rest):
            self.tree.configure(displaycolumns=rest)
        if self.frozen_tree is not None:
            self.frozen_tree.configure(displaycolumns=self._frozen_keys)
        self._trees = [self.tree] if not self._frozen_keys or self.frozen_tree is None else [self.tree, self.frozen_tree]
        self._apply_widths()
        self._place_frozen()
        checks = [column.key for column in self.view.columns if column.type == "bool"]
        for boxes, keys in ((self._checks, rest), (self._frozen_checks, self._frozen_keys)):
            if boxes is not None:
                had, boxes.keys = boxes.keys, [key for key in checks if key in keys]
                if boxes.keys != had:
                    boxes.restyle(self._colours, self.enabled)
        self._build_filters(keep=True)
        self._make_total_labels()
        self._headings()
        if self._column_hint in self._hidden:
            self._column_hint = ""
        self._show_column_mark(False)
        if self._iids:
            self._render(force=True)
        self._columns_moved()

    def _apply_widths(self) -> None:
        """A column whose width was chosen keeps it; the others share the room that is left. Next to frozen columns they do
        not shrink below their content: they are there to be scrolled."""
        rest = self._shown[len(self._frozen_keys):]
        for key in self._frozen_keys:
            assert self.frozen_tree is not None
            self.frozen_tree.column(key, minwidth=self._least[key], width=self._wanted_width(key), stretch=False)
        elastic = [key for key in rest if key not in self._widths]
        for key in rest:
            width, least = self._wanted_width(key), self._least[key]
            if not elastic and key == rest[-1]:
                self.tree.column(key, minwidth=width, width=width, stretch=True)  # it fills the grid, and is never narrower than chosen
            else:
                self.tree.column(key, minwidth=width if self._frozen_keys and key in elastic else least, width=width, stretch=key in elastic)

    def _frozen_width(self) -> int:
        """The width of the frozen columns on screen."""
        if not self._frozen_keys or self.frozen_tree is None:
            return 0
        return sum(int(self.frozen_tree.column(key, "width")) for key in self._frozen_keys)

    def _frozen_spans(self) -> list[tuple[str, int, int]]:
        """Where each frozen column is: ``(key, left, width)``."""
        spans, left = [], 0
        for key in self._frozen_keys:
            width = self._width_of(key)
            spans.append((key, left, width))
            left += width
        return spans

    def _make_frozen(self) -> None:
        """The second tree: the same items as the first, with the frozen columns."""
        tree = self.frozen_tree = ttk.Treeview(self, show="headings", selectmode="extended", takefocus=False, columns=self._keys,
                                               style=str(self.tree.cget("style")))
        tk.Misc.lift(tree, self.tree)  # under the round corners of the panel
        self._frozen_edge = tk.Frame(self, borderwidth=0, highlightthickness=0)
        tk.Misc.lift(self._frozen_edge, tree)
        self._frozen_filters = tk.Frame(tree, borderwidth=0, highlightthickness=0, height=1)
        self._frozen_totals = tk.Frame(self.totals, borderwidth=0, highlightthickness=0)
        for iid in self._iids:
            tree.insert("", "end", iid=iid, values=self.tree.item(iid, "values"))
            if iid not in self._attached:
                tree.detach(iid)
        for key in self._keys:
            tree.column(key, anchor=self._anchor_of(key))
        self._hover.trees.append(tree)
        self._hover.listen(tree)
        self._frozen_checks = self._make_checks(tree)
        self._bind_rows(tree)
        tree.bind("<<TreeviewSelect>>", self._native_select)
        for sequence, there in (("<FocusIn>", True), ("<FocusOut>", False)):  # the row with the keyboard looks alike in both
            self.tree.bind(sequence, lambda _event, state=there: tree.state(["focus" if state else "!focus"]), add="+")
        self.bind("<Configure>", lambda _event: self._refit_frozen(), add="+")
        tree.state(["!disabled" if self.enabled else "disabled", "focus" if self.focus_displayof() is self.tree else "!focus"])
        self._style_frozen()

    def _style_frozen(self) -> None:
        if self.frozen_tree is None or self._frozen_edge is None:
            return
        palette = self._colours
        self.frozen_tree.configure(style=str(self.tree.cget("style")))
        self.frozen_tree.tag_configure("hover", background=look.lit(self, palette))  # type: ignore[arg-type]
        self.frozen_tree.tag_configure("odd", background=self._zebra_colour)
        self._frozen_edge.configure(background=look.blend(self, palette["border"], palette["text_muted"], 0.35))  # type: ignore[arg-type]
        for frame in (self._frozen_filters, self._frozen_totals):
            assert frame is not None
            frame.configure(background=palette["surface"])

    def _place_frozen(self) -> None:
        """Give the frozen columns the room they need at the left of the others, over the whole height of the rows."""
        if self.frozen_tree is None or self._frozen_edge is None or self._frozen_totals is None or self._frozen_filters is None:
            return
        width, edge = self._frozen_width(), look.px(self, cells.EDGE)
        self.tree.grid_configure(padx=(edge + width, 0))
        self.hbar.grid_configure(padx=(look.px(self, cells.CAP) + 2 * edge + width, 0))
        if not self.hbar_needed:
            self.hbar.grid_remove()
        if not width:
            for part in (self.frozen_tree, self._frozen_edge, self._frozen_totals, self._frozen_filters):
                part.place_forget()
            return
        line = look.px(self, 1)
        self.frozen_tree.place(in_=self.tree, x=-width, y=0, width=width, relheight=1)
        self._frozen_edge.place(in_=self.tree, x=-line, y=0, width=line, relheight=1)
        self._frozen_totals.place(x=0, y=line, width=width, relheight=1, height=-line)

    @property
    def hbar_needed(self) -> bool:
        """Whether some columns are out of sight at a side."""
        first, last = self.tree.xview()
        return first > 0.0 or last < 1.0

    def _refit_frozen(self) -> None:
        """The grid has another size: maybe there is room for more frozen columns, or for fewer."""
        if self._order and self._frozen_part and self._fitting_frozen() != self._frozen_keys:
            self._close_editor(True)
            self._arrange()

    def _scroll_sideways(self, pixels: int) -> None:
        total = sum(int(self.tree.column(key, "width")) for key in self._shown[len(self._frozen_keys):])
        if total:
            self._xview("moveto", max(0.0, self.tree.xview()[0] + pixels / total))

    def see_column(self, key: str) -> None:
        """Scroll sideways as little as needed to show a column."""
        self._known(key)
        if key in self._hidden:
            raise ValueError(f"key names {key!r}, which is hidden")
        for name, left, width in self._spans():
            if name == key:
                over = left + width - self.tree.winfo_width()
                if left < 0 or over > 0:
                    self._scroll_sideways(left if left < 0 or over > left else over)

    # -- the column that the keyboard is on
    def _step_column(self, step: int) -> None:
        """Ctrl+Left and Ctrl+Right."""
        if not self._shown:
            return
        if self._column_mark is None or not self._column_mark.winfo_manager():
            step = 0  # the first press shows where it is
        place = self._shown.index(self._column_hint) if self._column_hint in self._shown else 0
        self._column_hint = self._shown[max(0, min(len(self._shown) - 1, place + step))]
        self.see_column(self._column_hint)
        self._show_column_mark(True)

    def _show_column_mark(self, on: bool) -> None:
        if not on:
            if self._column_mark is not None:
                self._column_mark.place_forget()
            return
        if self._column_mark is None:
            self._column_mark = tk.Frame(self, borderwidth=0, highlightthickness=0)
        tree = self._tree_of(self._column_hint)
        for key, left, width in [*self._spans(), *self._frozen_spans()]:
            if key == self._column_hint:
                start, end = max(0, left), min(left + width, tree.winfo_width())
                if end <= start or not self._head_h:
                    self._column_mark.place_forget()
                    return
                self._column_mark.configure(background=self._colours["accent"])
                thick = look.px(self, 2)
                self._column_mark.place(in_=tree, x=start, y=self._head_h - thick, width=end - start, height=thick)
                tk.Misc.lift(self._column_mark, self._frozen_edge or self.tree)

    def _leave_column(self) -> None:
        """The keyboard went somewhere else, and not to the menu of the column."""
        if self.focus_displayof() is not self.tree and (self._popup is None or not self._popup.is_open):
            self._show_column_mark(False)

    def _follow_column_mark(self) -> None:
        """The columns moved under the mark."""
        if self._column_mark is not None and self._column_mark.winfo_manager():
            self._show_column_mark(self._column_hint in self._shown)

    # -- the menu of a heading
    def _menu_click(self, event: tk.Event, tree: ttk.Treeview) -> str | None:
        if tree.identify_region(event.x, event.y) not in {"heading", "separator"} or not self.column_menu or not self.enabled:
            return None  # on the rows the program may have a menu of its own
        key = self._column_at(event.x, tree)
        if key is not None:
            self._show_column_mark(False)
            self.open_column_menu(key, event.x_root, event.y_root)
        return "break"

    def open_column_menu(self, key: str, x: int | None = None, y: int | None = None) -> None:
        """Open the menu of a column at a place on the screen, or under its heading."""
        self._known(key)
        self._close_editor(True)
        if self._popup is None:
            self._popup = navigation.PopupMenu(self.tree)
        self._popup.items = self._menu_items(key)
        keyboard = x is None or y is None
        if keyboard:
            tree = self._tree_of(key)
            left = next((start for name, start, _width in [*self._spans(), *self._frozen_spans()] if name == key), 0)
            x, y = tree.winfo_rootx() + max(0, left), tree.winfo_rooty() + self._head_h
        self._popup.open_at(x, y)
        if keyboard:
            self._popup.move(1)

    def _menu_items(self, key: str) -> list[Any]:
        item = navigation.MenuItem
        sorts, groups, shown = self.view.sort_columns, self.view.group_keys, self._shown
        found: list[Any] = []
        if self.sortable and self.view.column(key).sortable:
            for text, descending in (("Sort ascending", False), ("Sort descending", True)):
                found.append(item(text, partial(self.sort, key, descending), checked=sorts == [(key, descending)]))
            if any(name != key for name, _descending in sorts):
                for text, descending in (("Sort ascending too", False), ("Sort descending too", True)):
                    found.append(item(text, partial(self._sort_too, key, descending), checked=(key, descending) in sorts))
                if key in dict(sorts):
                    found.append(item("Stop sorting by this column", partial(self._sort_too, key, None)))
            found += [item("Remove the sort", partial(self.sort, None), enabled=bool(sorts)), "-"]
        if key in groups:
            found.append(item("Stop grouping by this column", lambda: self.group_by([name for name in groups if name != key])))
        else:
            found.append(item("Group by this column", partial(self.group_by, key)))
            if groups:
                found.append(item("Group by this column too", lambda: self.group_by([*groups, key])))
        if groups:
            found += [item("Expand all groups", self.expand_all), item("Collapse all groups", self.collapse_all)]
        found.append("-")
        if key in shown:
            place, frozen = shown.index(key), self.frozen
            found.append(item("Freeze up to here", lambda: setattr(self, "frozen", key), enabled=frozen != place + 1 < len(shown)))
            if frozen:
                found.append(item("Unfreeze the columns", lambda: setattr(self, "frozen", 0)))
            if self.movable_columns:
                found += [item("Move left", partial(self._move_by, key, -1), enabled=place > 0),
                          item("Move right", partial(self._move_by, key, 1), enabled=place < len(shown) - 1)]
            found += [item("Fit width", partial(self.fit_column, key)),
                      item("Hide this column", partial(self.hide_column, key), enabled=len(shown) > 1)]
        found.append(item("Columns", items=[
            item(self.view.column(name).heading, partial(self.hide_column if name in shown else self.show_column, name),
                 checked=name in shown, enabled=name not in shown or len(shown) > 1)
            for name in self._order]))
        return found

    def _sort_too(self, key: str, descending: bool | None) -> None:
        """Sort by this column in its place among the others, or after them; None takes it out."""
        sorts = dict(self.view.sort_columns)
        if descending is None:
            sorts.pop(key, None)
        else:
            sorts[key] = descending
        self.sort_columns = list(sorts.items())

    def _move_by(self, key: str, step: int) -> None:
        self.move_column(key, self._shown.index(key) + step)
        self._column_hint = key
        self.see_column(key)

    # -- the mouse on the headings
    def _press_heading(self, event: tk.Event, tree: ttk.Treeview, region: str) -> str | None:
        """Note what the mouse holds. In the scrolling tree Tk itself sorts and makes columns wider; the frozen one must
        grow with its columns, so there both are done here. A click with Shift means nothing to Tk and is always done here."""
        self._show_column_mark(False)
        key = self._column_at(event.x, tree)
        if key is None or not self.enabled:
            return "break"
        if region == "separator":
            self._resizing = (key, event.x_root, self._width_of(key))
            tree.column(key, minwidth=self._least[key])  # the content does not limit a width that is chosen by hand
        else:
            self._drag = _HeadingDrag(tree, key, event.x_root, event.y_root, add=bool(event.state & 0x1))
            if self._drag.add:
                return "break"
        return None if tree is self.tree else "break"

    def _heading_motion(self, event: tk.Event, tree: ttk.Treeview) -> str | None:
        if self._resizing is not None:
            if tree is self.tree:
                look.later(self, self._columns_moved)  # type: ignore[arg-type]
                return None
            key, x, before = self._resizing
            others = self._frozen_width() - self._width_of(key)
            most = self.tree.winfo_width() + self._frozen_width() - others - look.px(self, SCROLL_ROOM)
            tree.column(key, width=max(self._least[key], min(before + event.x_root - x, most)))
            self._place_frozen()
            self._columns_moved()
            return "break"
        drag = self._drag
        if drag is None:
            return None
        drag.now = event.x_root
        if not drag.active:
            if not self.movable_columns or len(self._shown) < 2 or abs(event.x_root - drag.x) < look.px(self, DRAG_START):
                return None if tree is self.tree else "break"
            self._start_drag(drag)
        self._follow_drag(drag)
        return "break"

    def _heading_release(self, event: tk.Event, tree: ttk.Treeview) -> str | None:
        if self._resizing is not None:
            (key, _x, before), self._resizing = self._resizing, None
            width = self._width_of(key) if key in self._shown else before  # when Tk lets go it shares the room out again

            def settle() -> None:
                if key in self._shown and width != before:
                    self._choose_width(key, width)
                elif key in self._shown:
                    self._apply_widths()
                    self._columns_moved()

            look.later(self, settle)  # type: ignore[arg-type]
            return None if tree is self.tree else "break"
        drag = self._drag
        if drag is None:
            return None
        slot, active = drag.slot, drag.active
        self._end_drag()
        if active:
            if slot is not None:
                self.move_column(drag.key, slot)
            return "break"
        if tree is self.tree and not drag.add:
            return None
        if tree.identify_region(event.x, event.y) == "heading" and self._column_at(event.x, tree) == drag.key:
            self._click_heading(drag.key, drag.add)
        return "break"

    def _click_heading(self, key: str, add: bool) -> None:
        if self.sortable and self.view.column(key).sortable:
            self.sort_by(key, add=True) if add else self.sort_by(key)

    def _start_drag(self, drag: _HeadingDrag) -> None:
        self._close_editor(True)
        drag.active = True
        if drag.tree is self.tree:  # Tk holds the heading as pressed, and would sort when the button is let go
            self.tree.tk.call(self.tree._w, "heading", drag.key, "state", "!pressed")  # type: ignore[attr-defined]
            self.tree.tk.eval("set ::ttk::treeview::State(pressMode) none")
        palette = self._colours
        font, text = look.heading_font(self), self.view.column(drag.key).heading  # type: ignore[arg-type]
        width = font.measure(text) + look.px(self, 24)
        height = font.metrics("linespace") + look.px(self, 12)
        picture = paint.box(self, width, height, look.px(self, 6), palette["accent"])  # type: ignore[arg-type]
        drag.mark = tk.Frame(self, background=palette["accent"], borderwidth=0, highlightthickness=0)
        drag.ghost = tk.Label(self, text=text, image=picture, compound="center", font=font, foreground=palette["accent_text"],
                              background=palette["surface"], borderwidth=0, padx=0, pady=0)
        drag.ghost.picture = picture  # type: ignore[attr-defined]  # Tk does not keep it

    def _follow_drag(self, drag: _HeadingDrag) -> None:
        """Show where the heading would go, and scroll when the pointer is near a side."""
        assert drag.mark is not None and drag.ghost is not None
        frozen, left = self._frozen_width(), self.tree.winfo_x() - self._frozen_width()
        right = self.tree.winfo_x() + self.tree.winfo_width()
        x = max(left, min(drag.now - self.winfo_rootx(), right - 1))
        if x < left + frozen:
            spans = [(key, left + start, width) for key, start, width in self._frozen_spans()]
        else:
            spans = [(key, left + frozen + start, width) for key, start, width in self._spans()]
        drag.slot = None
        drag.mark.place_forget()
        for key, start, width in spans:
            if x < start + width or key == spans[-1][0]:
                after = x >= start + width / 2
                slot, own = self._shown.index(key) + after, self._shown.index(drag.key)
                if slot not in (own, own + 1):
                    drag.slot = slot - (slot > own)
                    thick, line = look.px(self, 3), start + width * after
                    line = max(left + (frozen if x >= left + frozen else 0), min(line - thick // 2, right - thick))
                    drag.mark.place(x=line, y=self.tree.winfo_y(), width=thick, height=self.tree.winfo_height())
                    drag.mark.lift()
                break
        wide = drag.ghost.winfo_reqwidth()
        drag.ghost.place(x=max(left, min(x - wide // 2, right - wide)), y=self.tree.winfo_y() + look.px(self, 4))
        drag.ghost.lift()
        edge = look.px(self, DRAG_EDGE)
        step = -1 if left + frozen <= x < left + frozen + edge else 1 if x >= right - edge else 0
        first, last = self.tree.xview()
        if drag.job is None and (step < 0 < first or step > 0 and last < 1.0):

            def scroll() -> None:
                drag.job = None
                if self._drag is drag:
                    self._scroll_sideways(step * look.px(self, 12))
                    self._follow_drag(drag)

            drag.job = look.later(self, scroll, DRAG_MS)  # type: ignore[arg-type]

    def _end_drag(self) -> None:
        """Let go of the heading without moving it."""
        drag, self._drag = self._drag, None
        if drag is None:
            return
        if drag.job is not None:
            look.cancel_later(self, drag.job)  # type: ignore[arg-type]
        for part in (drag.mark, drag.ghost):
            if part is not None:
                part.destroy()

    def _fit_at(self, event: tk.Event, tree: ttk.Treeview) -> None:
        """A double click on the border at the right of a column."""
        key = self._column_at(event.x, tree)
        self._resizing = None
        if key is not None:
            self.fit_column(key)


__all__ = ["ColumnTools"]
