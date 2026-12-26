"""One list of items seen as large icons, small icons, a list or a table with headings. Standard library only.

``ListView(parent, items, columns=..., view="large")`` takes items that are text or dicts with ``text``, ``icon`` (a
name from ``icons``), ``image`` (a file or a ``tk.PhotoImage``), ``values`` (for the columns) and ``checked``. Set
``view`` to one of ``large``, ``small``, ``list`` or ``details`` at any time: the choice, the focus item and the scroll
position stay. Only the items in view are drawn.

An item is named by its index in ``items``, which does not change when the view is sorted; ``order`` lists the
indexes as they stand on screen.

Click chooses, Ctrl+click toggles and Shift+click extends (``selectmode="extended"``); a drag from empty space draws a
rubber band in the two icon views. Arrows, Home, End and Page keys move as the items are laid out, typing jumps to an
item, Enter or a double click activates, F2 or a slow second click renames (``renamable=True``), Space toggles the
check boxes (``checkboxes=True``) or the choice of the focus item.

In ``details`` a click on a heading sorts and a drag on the line between two headings resizes. With the keyboard,
Ctrl+Left and Ctrl+Right mark a column, Ctrl+Enter sorts by it and Ctrl+Shift+Left or Right changes its width.

Events: ``<<Changed>>`` (choice), ``<<Activated>>``, ``<<Renamed>>`` (see ``renamed``) and ``<<Checked>>``. ``on_change``,
``watch``, ``on_activate(index)`` work as in the other controls. ``on_rename(index, text)`` may refuse a new name by
returning ``False`` or a message to show.
"""

from __future__ import annotations

import math
import numbers
import tkinter as tk
from collections.abc import Callable, Iterable, Mapping
from decimal import Decimal
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from . import cells as cells
from . import ctl as ctl
from . import icons as icons
from . import look as look
from . import paint as paint
from . import textsearch as textsearch
from . import tiles as tiles

VIEWS = ("large", "small", "list", "details")
ICON_VIEWS = ("large", "small")
SELECT_MODES = ("browse", "extended", "none")
ANCHORS = ("w", "center", "e")
ITEM_KEYS = ("text", "icon", "image", "values", "checked")
TEXT = "text"  # the key of the first column, the text of the items
SHIFT, CONTROL, ALT = 0x1, 0x4, 0x8
SLOW_CLICK = 500  # a second click later than this (not a double click) renames, after the same time again
TYPE_PAUSE = 1000
BAND_PAUSE = 40
PICTURE_CACHE = 600
WHEEL_STEP = 40
MIN_COLUMN = 32


class _Item:
    __slots__ = ("text", "icon", "image", "values")

    def __init__(self, text: str, icon: str, image: Any, values: dict[str, Any]) -> None:
        self.text, self.icon, self.image, self.values = text, icon, image, values


class _Column:
    __slots__ = ("key", "heading", "width", "anchor")

    def __init__(self, key: str, heading: str, width: int, anchor: str) -> None:
        self.key, self.heading, self.width, self.anchor = key, heading, width, anchor


def _columns(given: Iterable[Any]) -> list[_Column]:
    made: list[_Column] = []
    for spec in given:
        if isinstance(spec, str):
            spec = {"key": spec}
        if not isinstance(spec, Mapping):
            raise TypeError(f"A column is a key or a dict with key, heading, width and anchor, not {spec!r}")
        unknown = sorted(set(spec) - {"key", "heading", "width", "anchor"})
        key = spec.get("key")
        if unknown or not isinstance(key, str) or not key:
            raise ValueError(f"A column needs a key and takes heading, width and anchor, not {dict(spec)!r}")
        if key == TEXT or any(column.key == key for column in made):
            raise ValueError(f"The column key {key!r} is taken")
        anchor = spec.get("anchor", "w")
        if anchor not in ANCHORS:
            raise ValueError(f"anchor must be one of {', '.join(ANCHORS)}, not {anchor!r}")
        width = ctl.whole(spec.get("width", 100), "width", MIN_COLUMN, 4000)
        made.append(_Column(key, str(spec.get("heading", key.title())), width, anchor))
    return made


def _sort_value(value: Any) -> tuple[int, Any] | None:
    """What a value sorts as: numbers by size, then anything else as text without regard to case. None is missing."""
    if isinstance(value, Decimal) and value.is_nan():  # comparing a signalling one raises
        return None
    if value is None or value == "" or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, (numbers.Real, Decimal)):
        return 0, value
    return 1, str(value).casefold()


class ListView(textsearch.Searchable, look.StateOption, look.Watchable, cells.Panel):
    """A list of items with four views. See the module text."""

    empty_text = "No items"

    def __init__(
        self,
        master: tk.Misc,
        items: Iterable[Any] = (),
        columns: Iterable[Any] = (),
        view: str = "large",
        selectmode: str = "extended",
        checkboxes: bool = False,
        renamable: bool = False,
        heading: str = "Name",
        name_width: int = 200,
        tile_width: int = 96,
        icon_size: int = 48,
        variable: tk.Variable | None = None,
        loader: Callable[[str], tk.PhotoImage] | None = None,
        on_rename: Callable[[int, str], Any] | None = None,
        state: str = "normal",
        **options: Any,
    ) -> None:
        if options:
            raise TypeError(f"ListView does not take {', '.join(sorted(options))}")
        if view not in VIEWS:
            raise ValueError(f"view must be one of {', '.join(VIEWS)}, not {view!r}")
        if selectmode not in SELECT_MODES:
            raise ValueError(f"selectmode must be one of {', '.join(SELECT_MODES)}, not {selectmode!r}")
        if isinstance(variable, tk.IntVar) and selectmode == "extended":
            raise ValueError("An IntVar holds one index: use it with selectmode='browse', or pass a StringVar")
        self._check_state(state)
        first_column = _Column(TEXT, str(heading), ctl.whole(name_width, "name_width", MIN_COLUMN, 4000), "w")
        self._columns = [first_column, *_columns(columns)]
        self._tile_width = ctl.whole(tile_width, "tile_width", 48, 600)
        self._icon_size = ctl.whole(icon_size, "icon_size", 8, 256)
        super().__init__(master, borderwidth=0, highlightthickness=0)
        self._init_panel(radius=8)  # a smaller corner: the rows reach the top of the canvas
        self._init_watch()
        self._init_state(state)
        self.selectmode, self.checkboxes, self.renamable = selectmode, bool(checkboxes), bool(renamable)
        self.on_rename = on_rename
        self.on_activate: Callable[[int], Any] | None = None
        self._loader = loader
        self._view = view
        self._items: list[_Item] = []
        self._sorted: list[int] = []  # every item as sorted
        self._order: list[int] = []  # item index at each place on screen: fewer while only matches show
        self._place_of: list[int] = []  # the place of each item, -1 while it is not shown
        self._sort: tuple[str, bool] | None = None
        self._selected: set[int] = set()
        self._checked: set[int] = set()
        self._cursor = self._anchor = -1
        self._top = self._left = 0
        self._first = 0  # the place of the first item in view, kept through a change of view
        self._cols, self._shape = 1, ("", 0, 0)
        self._room = (1, 1)  # the size of the canvas as laid out
        self._hovered: int | str = -1  # a place, or the key of a heading
        self._marked = ""  # the column the keyboard works on
        self._held = ""  # the heading that the mouse holds down
        self._resizing: tuple[_Column, int, int] | None = None
        self._band: tuple[int, int, int, int] | None = None
        self._band_base: tuple[set[int], bool] = (set(), False)
        self._band_job: str | None = None
        self._shifted: int | None = None  # the item pressed, when closing the editor moved it from under the pointer
        self._cursor_seen = False  # whether the focus item was in view when last drawn
        self._pointer = (0, 0)
        self._typed, self._typed_at = "", 0
        self._last_press = 0
        self._slow: int | None = None  # an item that a release will set up for renaming
        self._slow_job: str | None = None
        self._pictures: dict[tuple[str, int], tk.PhotoImage | None] = {}
        self._marks: dict[str, tk.PhotoImage] = {}  # the check boxes of the modern style
        self._shown: list[tk.PhotoImage] = []  # what is on the canvas: Tk blanks an image nobody holds
        self._captions: dict[tuple[str, int], str] = {}
        self._editor: ttk.Entry | None = None
        self._editing = -1
        self._message: tk.Label | None = None
        self._asking = False
        self.error = ""
        self.renamed: tuple[int, str] | None = None  # the item and its old name, for <<Renamed>>
        self._variable = variable
        self._writing = False
        self._font = tkfont.Font(font="TkDefaultFont")
        # Never shown. Tk drops a font nothing uses, and then loads it again for every measurement of a redraw.
        self._font_user = tk.Label(self, font=self._font)
        self._cuts = cells.Cuts(self)

        edge, cap = look.px(self, cells.EDGE), look.px(self, cells.CAP)
        self.columnconfigure(0, weight=1)
        self.columnconfigure(2, minsize=edge)
        self.rowconfigure(0, weight=1)
        self.rowconfigure(2, minsize=cap)
        self.canvas = self.body = tk.Canvas(self, highlightthickness=0, borderwidth=0, width=look.px(self, 420), height=look.px(self, 260))
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=lambda *args: self._bar("y", *args))
        self.hbar = ttk.Scrollbar(self, orient="horizontal", command=lambda *args: self._bar("x", *args))
        self.canvas.grid(row=0, column=0, sticky="nsew", padx=(edge, 0), pady=(cap, 0))
        self.vbar.grid(row=0, column=1, sticky="ns", pady=(cap, 0))
        self.hbar.grid(row=1, column=0, sticky="ew", padx=(edge, 0))
        self.vbar.grid_remove()
        self.hbar.grid_remove()
        for sequence, handler in (
            ("<Configure>", lambda _e: self._layout()), ("<ButtonPress-1>", self._press), ("<Double-Button-1>", self._double),
            ("<B1-Motion>", self._drag), ("<ButtonRelease-1>", self._release), ("<Motion>", self._motion),
            ("<Leave>", lambda _e: self._hover(-1)), ("<Key>", self._key), ("<MouseWheel>", self._wheel),
            ("<Button-4>", self._wheel), ("<Button-5>", self._wheel),
        ):
            self.canvas.bind(sequence, handler)
        self.canvas.bind("<FocusIn>", lambda _e: self._focus_changed(True))
        self.canvas.bind("<FocusOut>", lambda _e: self._focus_changed(False))

        self._silent += 1
        try:
            self.items = items
            if variable is not None:
                raw: Any = variable.get()
                # an IntVar starts at 0, which is no choice where there is no item to hold it
                unset = isinstance(variable, tk.IntVar) and raw == 0 and (not self._items or selectmode == "none")
                if raw != "" and not unset:
                    self._select_only(self._read_variable())
                self._write_variable()
                look.trace(self, variable, self._variable_written)
        except Exception:
            self.destroy()  # a refused view is not left in its parent
            raise
        finally:
            self._silent -= 1
        look.follow(self, self._restyle)
        self._restyle()
        self._apply_enabled()

    # -- items -------------------------------------------------------------------------------------------------
    @property
    def items(self) -> list[dict[str, Any]]:
        return [self._as_dict(index) for index in range(len(self._items))]

    def _as_dict(self, index: int) -> dict[str, Any]:
        item = self._items[index]
        return {"text": item.text, "icon": item.icon, "image": item.image, "values": dict(item.values), "checked": index in self._checked}

    @items.setter
    def items(self, items: Iterable[Any]) -> None:
        known = set(icons.names())
        keys = [column.key for column in self._columns[1:]]
        made: list[_Item] = []
        checked: set[int] = set()
        for item in items:
            if isinstance(item, str):
                made.append(_Item(item, "", None, {}))
                continue
            if not isinstance(item, Mapping):
                raise TypeError(f"An item is text or a dict, not {item!r}")
            unknown = sorted(set(item) - set(ITEM_KEYS))
            if unknown:
                raise ValueError(f"An item does not take {', '.join(unknown)}")
            icon = item.get("icon") or ""
            if icon and icon not in known:
                raise ValueError(f"icon {icon!r} is not in tkraft.icons")
            image = item.get("image") or None
            if image is not None and not isinstance(image, (str, tk.PhotoImage)):
                raise TypeError(f"image must be a file name or a PhotoImage, not {image!r}")
            values = item.get("values") or {}
            if not isinstance(values, Mapping):
                if not isinstance(values, (list, tuple)) or len(values) > len(keys):
                    raise ValueError(f"values must be a dict or at most {len(keys)} values, not {values!r}")
                values = dict(zip(keys, values, strict=False))
            elif not set(values) <= set(keys):
                raise ValueError(f"values has keys that are no columns: {', '.join(sorted(map(str, set(values) - set(keys))))}")
            if item.get("checked"):
                checked.add(len(made))
            made.append(_Item(str(item.get("text", "")), icon, image, dict(values)))
        self.end_rename(False)
        self._stop_pointer_work()
        self._now = None  # an index names another item now
        had = bool(self._selected)
        self._items, self._checked = made, checked
        self._selected = set()
        self._cursor = self._anchor = -1
        self._top = self._left = self._first = 0
        self._typed = ""
        self._shifted = None
        self._pictures.clear()
        self._arrange()
        self._layout()
        if had:
            self._announce()
        if self.winfo_exists():  # a callback may have destroyed the view
            self._search_tell()

    @property
    def order(self) -> list[int]:
        """The indexes of the items as they stand on screen."""
        return list(self._order)

    @property
    def sort_state(self) -> tuple[str, bool] | None:
        return self._sort

    def sort(self, key: str | None, descending: bool = False) -> None:
        """Sort by the column ``key`` (``text`` is the name); None goes back to the order of ``items``."""
        if key is not None and key not in [column.key for column in self._columns]:
            raise ValueError(f"key must be one of {', '.join(column.key for column in self._columns)}, not {key!r}")
        self._editor_left()
        self._sort = None if key is None else (key, bool(descending))
        self._arrange()
        self._layout()

    def _arrange(self) -> None:
        count = len(self._items)
        order = list(range(count))
        if self._sort is not None:
            key, descending = self._sort
            found = [_sort_value(item.text if key == TEXT else item.values.get(key)) for item in self._items]
            present = [i for i in order if found[i] is not None]
            present.sort(key=found.__getitem__, reverse=descending)  # type: ignore[arg-type]  # ties keep their order
            order = present + [i for i in order if found[i] is None]
        self._sorted = order
        if self._query:
            self._search_refresh()
        else:
            self._put_in_order(order)

    def _put_in_order(self, order: list[int]) -> None:
        self._order = order
        self._place_of = [-1] * len(self._items)
        for place, index in enumerate(order):
            self._place_of[index] = place

    # -- search ------------------------------------------------------------------------------------------------
    def _shown_texts(self, item: _Item) -> Iterable[str]:
        """The texts of an item that the view shows."""
        yield textsearch.one_line(item.text)
        if self._view == "details":
            for column in self._columns[1:]:
                value = item.values.get(column.key)
                if value is not None:
                    yield textsearch.one_line(str(value))

    def _search_find(self, query: str) -> list[int]:
        return [index for index in self._sorted if any(textsearch.contains(text, query) for text in self._shown_texts(self._items[index]))]

    def _search_show(self) -> None:
        order = self._found if self._query and self._matches_only else self._sorted
        if order != self._order or len(self._place_of) != len(self._items):
            if self._editing >= 0 and self._editing not in set(order):
                self.end_rename(False)
            self._put_in_order(list(order))
            self._hovered = -1
            if self._cursor >= 0 and self._place_of[self._cursor] < 0:  # the keys act on an item in view
                self._cursor = self._anchor = order[0] if order else -1
        self._layout()

    def _search_goto(self, index: int) -> None:
        self._editor_left()
        if self.winfo_exists():
            self.select(index)

    # -- views -------------------------------------------------------------------------------------------------
    @property
    def view(self) -> str:
        return self._view

    @view.setter
    def view(self, view: str) -> None:
        if view not in VIEWS:
            raise ValueError(f"view must be one of {', '.join(VIEWS)}, not {view!r}")
        if view == self._view:
            return
        self._editor_left()
        self._stop_pointer_work()
        seen = self._cursor >= 0 and self._in_view(self._cursor)
        self._view, self._marked, self._hovered, self._left = view, "", -1, 0
        if self._query:
            self._search_refresh()  # other texts show now
        else:
            self._layout()
        if seen:
            self.see(self._cursor)
        self._search_tell()

    @property
    def columns_shown(self) -> int:
        """How many items stand side by side."""
        return self._cols

    @property
    def column_widths(self) -> dict[str, int]:
        """The width of each column of the details view, in screen pixels."""
        return {column.key: look.px(self, column.width) for column in self._columns}

    def column_span(self, key: str) -> tuple[int, int]:
        """The left and right edge of a column on the canvas."""
        x = -self._left
        for column in self._columns:
            width = look.px(self, column.width)
            if column.key == key:
                return x, x + width
            x += width
        raise ValueError(f"No column {key!r}")

    def _resize(self, column: _Column, width: int) -> None:
        """``width`` in screen pixels."""
        scale = look.px(self, 100) / 100
        column.width = max(MIN_COLUMN, min(4000, round(width / scale)))
        self._layout()

    # -- geometry ----------------------------------------------------------------------------------------------
    def _px(self, value: float) -> int:
        return look.px(self, value)  # type: ignore[arg-type]

    @property
    def _line(self) -> int:
        return int(self._font.metrics("linespace"))

    @property
    def _head(self) -> int:
        return look.row_height(self) if self._view == "details" else 0

    @property
    def _margin(self) -> int:
        return self._px(4) if self._view in ICON_VIEWS else 0

    @property
    def _total_width(self) -> int:
        return sum(self.column_widths.values()) if self._view == "details" else 0

    @property
    def _cell(self) -> tuple[int, int]:
        """The width and height of the space of one item."""
        px = self._px
        if self._view == "large":
            return max(px(self._tile_width), px(self._icon_size) + px(16)), px(6) + px(self._icon_size) + px(4) + 2 * self._line + px(6)
        if self._view == "small":
            return px(180), max(px(26), self._line + px(8))
        if self._view == "list":
            return self._room[0], max(px(28), self._line + px(8))
        return max(self._total_width, self._room[0]), look.row_height(self)

    def _layout(self) -> None:
        if not self.winfo_exists():
            return
        px = self._px
        wide, high = self.winfo_width() - 2 * px(cells.EDGE), self.winfo_height() - 2 * px(cells.CAP)
        if self.winfo_width() <= 1:
            wide, high = int(self.canvas.cget("width")), int(self.canvas.cget("height"))
        bar_w, bar_h = self.vbar.winfo_reqwidth(), self.hbar.winfo_reqheight()

        def rows_high(width: int) -> int:
            item_w, item_h = self._cell
            cols = max(1, (width - self._margin) // item_w) if self._view in ICON_VIEWS else 1
            return math.ceil(len(self._order) / cols) * item_h

        self._room = (max(1, wide), max(1, high))
        across = self._total_width > wide
        down = rows_high(wide) > high - self._head - (bar_h if across else 0)
        if down and not across:
            across = self._total_width > wide - bar_w
        self._room = (max(1, wide - (bar_w if down else 0)), max(1, high - (bar_h if across else 0)))
        for bar, needed in ((self.vbar, down), (self.hbar, across)):
            if needed:
                bar.grid()
            else:
                bar.grid_remove()
        item_w, item_h = self._cell
        self._cols = max(1, (self._room[0] - self._margin) // item_w) if self._view in ICON_VIEWS else 1
        shape = (self._view, self._cols, item_h)
        if shape != self._shape:  # another view or width: the same item stays at the top
            self._shape = shape
            self._top = self._first // self._cols * item_h
        self._top = max(0, min(self._top, self._max_top()))
        self._left = max(0, min(self._left, self._total_width - self._room[0]))
        self.redraw()
        self._place_editor()

    def _total_height(self) -> int:
        return math.ceil(len(self._order) / self._cols) * self._cell[1]

    @property
    def _body_height(self) -> int:
        return max(1, self._room[1] - self._head)

    def _max_top(self) -> int:
        return max(0, self._total_height() - self._body_height)

    def _origin(self, place: int) -> tuple[int, int]:
        """Where the space of a place starts on the canvas."""
        row, column = divmod(place, self._cols)
        width, height = self._cell
        return self._margin + column * width - self._left, row * height - self._top + self._head

    def bbox(self, index: int) -> tuple[int, int, int, int]:
        """The space of an item on the canvas, in view or not; all zero while a search hides it."""
        self._check_index(index)
        if self._place_of[index] < 0:
            return 0, 0, 0, 0
        x, y = self._origin(self._place_of[index])
        width, height = self._cell
        return x, y, x + width, y + height

    @property
    def _text_offset(self) -> int:
        """Where the text starts in a row."""
        px = self._px
        return px(6) + (px(16) + px(6) if self.checkboxes else 0) + px(16) + px(6)

    def label_box(self, index: int) -> tuple[int, int, int, int]:
        """Where the text of an item is."""
        x, y, right, bottom = self.bbox(index)
        px = self._px
        if self._view == "large":
            top = y + px(6) + px(self._icon_size) + px(4)
            return x + px(4), top, right - px(4), top + 2 * self._line
        if self._view == "small":
            return x + self._text_offset, y, right - px(4), bottom
        if self._view == "details":
            return x + self._text_offset, y, x + px(self._columns[0].width) - px(4), bottom
        return x + self._text_offset, y, right - px(4), bottom

    def check_box(self, index: int) -> tuple[int, int, int, int]:
        """Where the check box of an item is."""
        x, y, _right, bottom = self.bbox(index)
        size = self._px(16)
        left, top = (x + self._px(8), y + self._px(4)) if self._view == "large" else (x + self._px(6), (y + bottom - size) // 2)
        return left, top, left + size, top + size

    def _hit_box(self, index: int) -> tuple[int, int, int, int]:
        """The part of the space that belongs to the item; a press beside it is on nothing."""
        x, y, right, bottom = self.bbox(index)
        px = self._px
        if self._view == "large":
            return x + px(6), y + px(2), right - px(6), bottom - px(2)
        if self._view == "small":
            used = self._text_offset + self._font.measure(textsearch.one_line(self._items[index].text)) + px(6)
            return x + px(2), y + 1, min(right - px(2), x + used), bottom - 1
        if self._view == "details":
            return x, y, x + self._total_width, bottom
        return x, y, right, bottom

    def index_at(self, x: int, y: int) -> int | None:
        """The item at a point of the canvas."""
        if y < self._head or not self._order:
            return None
        width, height = self._cell
        column = (x + self._left - self._margin) // width
        if not 0 <= column < self._cols:
            return None
        place = (y - self._head + self._top) // height * self._cols + column
        if not 0 <= place < len(self._order):
            return None
        index = self._order[place]
        left, top, right, bottom = self._hit_box(index)
        return index if left <= x < right and top <= y < bottom else None

    # -- scrolling ---------------------------------------------------------------------------------------------
    @property
    def first_visible(self) -> int:
        """The first item in view, -1 when there are none."""
        return self._order[min(self._first, len(self._order) - 1)] if self._order else -1

    def scroll_to(self, index: int) -> None:
        """Put the row of an item at the top, as far as the end of the list allows."""
        self._check_index(index)
        place = self._place_of[index]
        if place < 0:
            return
        self._scroll(place // self._cols * self._cell[1])
        self._first = place

    def _scroll(self, top: int, left: int | None = None, keep_editor: bool = False) -> None:
        top = max(0, min(top, self._max_top()))
        left = self._left if left is None else max(0, min(left, self._total_width - self._room[0]))
        if (top, left) == (self._top, self._left):
            return
        if not keep_editor:
            self._editor_left()
        self._cancel_slow()
        if top != self._top:
            row = top // self._cell[1]
            if self._first // self._cols != row:
                self._first = row * self._cols
        self._top, self._left, self._hovered = top, left, -1
        self.redraw()
        self._place_editor()

    def _bar(self, axis: str, what: str, amount: str, unit: str | None = None) -> None:
        total, page = (self._total_height(), self._body_height) if axis == "y" else (self._total_width, self._room[0])
        now = self._top if axis == "y" else self._left
        if what == "moveto":
            now = round(float(amount) * total)
        else:
            now += int(float(amount)) * (max(1, page - WHEEL_STEP) if unit == "pages" else WHEEL_STEP)
        if axis == "y":
            self._scroll(now)
        else:
            self._scroll(self._top, now)

    def _wheel(self, event: tk.Event) -> str:
        up = event.num == 4 or getattr(event, "delta", 0) > 0
        step = (-2 if up else 2) * WHEEL_STEP
        if int(event.state) & SHIFT:
            self._scroll(self._top, self._left + step)
        else:
            self._scroll(self._top + step)
        return "break"

    def _in_view(self, index: int) -> bool:
        if self._place_of[index] < 0:
            return False
        _x, top, _right, bottom = self.bbox(index)
        return top >= self._head and bottom <= self._room[1]

    def see(self, index: int) -> None:
        """Scroll as little as needed to show an item."""
        self._check_index(index)
        self._scroll(self._top_showing(index))

    def _top_showing(self, index: int) -> int:
        """The scroll position nearest to the present one that shows an item."""
        if self._place_of[index] < 0:
            return self._top
        _x, top, _right, bottom = self.bbox(index)
        if top < self._head:
            return self._top - (self._head - top)
        if bottom > self._room[1]:
            return self._top + min(bottom - self._room[1], top - self._head)
        return self._top

    # -- choice ------------------------------------------------------------------------------------------------
    def _check_index(self, index: Any) -> int:
        return ctl.whole(index, "index", 0, len(self._items) - 1)

    @property
    def value(self) -> list[int]:
        """The chosen items, by index."""
        return sorted(self._selected)

    @value.setter
    def value(self, indexes: Iterable[int] | int | None) -> None:
        if indexes is None:
            indexes = []
        elif isinstance(indexes, int):
            indexes = [indexes]
        wanted = {self._check_index(index) for index in indexes}
        if self.selectmode == "none":
            wanted = set()
        elif self.selectmode == "browse" and len(wanted) > 1:
            wanted = {min(wanted)}
        self._select_only(wanted)
        self.redraw()
        self._announce()

    def _select_only(self, wanted: set[int]) -> None:
        self._selected = wanted
        if wanted:
            self._cursor = self._anchor = min(wanted)

    @property
    def cursor(self) -> int:
        """The focus item, -1 before there is one."""
        return self._cursor

    def select(self, index: int, extend: bool = False, toggle: bool = False) -> None:
        """Make ``index`` the focus item and choose it. ``extend`` takes everything from the last item chosen
        without it, ``toggle`` flips this one; both together add the range."""
        self._check_index(index)
        before = set(self._selected)
        if self.selectmode != "extended":
            extend = toggle = False
        if extend and self._anchor >= 0 and self._place_of[self._anchor] >= 0 and self._place_of[index] >= 0:
            low, high = sorted((self._place_of[self._anchor], self._place_of[index]))
            span = set(self._order[low:high + 1])
            self._selected = self._selected | span if toggle else span
        else:
            if self.selectmode != "none":
                self._selected = self._selected ^ {index} if toggle else {index}
            self._anchor = index
        self._cursor = index
        self.see(index)
        self.redraw()
        if self._selected != before:
            self._announce()

    def select_all(self) -> None:
        if self.selectmode == "extended" and self._selected != set(self._order):
            self._selected = set(self._order)
            self.redraw()
            self._announce()

    def clear_selection(self) -> None:
        if self._selected:
            self._selected = set()
            self.redraw()
            self._announce()

    def _announce(self) -> None:
        self._write_variable()
        if not self._silent:
            self._changed()
            if self.winfo_exists():  # a callback may have destroyed the view
                self.event_generate("<<Changed>>")

    # -- the variable ------------------------------------------------------------------------------------------
    @property
    def variable(self) -> tk.Variable | None:
        return self._variable

    def _read_variable(self) -> set[int]:
        """The choice the variable asks for; ValueError when it is none of this view."""
        assert self._variable is not None
        try:
            raw: Any = self._variable.get()
            if isinstance(self._variable, tk.IntVar):
                parts: tuple[Any, ...] = () if raw == -1 else (raw,)
            else:
                parts = (raw,) if isinstance(raw, int) else self.tk.splitlist(raw)
            wanted = {int(str(part)) for part in parts}
        except (tk.TclError, TypeError) as error:
            raise ValueError(f"variable does not hold item indexes: {error}") from error
        if any(not 0 <= index < len(self._items) for index in wanted):
            raise ValueError(f"variable names an item that is not in the view: {sorted(wanted)}")
        if (self.selectmode == "none" and wanted) or (self.selectmode == "browse" and len(wanted) > 1):
            raise ValueError(f"selectmode {self.selectmode!r} does not take the choice {sorted(wanted)}")
        return wanted

    def _write_variable(self) -> None:
        if self._variable is None:
            return
        self._writing = True
        try:
            if isinstance(self._variable, tk.IntVar):
                self._variable.set(min(self._selected, default=-1))
            elif isinstance(self._variable, tk.StringVar):
                self._variable.set(" ".join(map(str, sorted(self._selected))))
            else:
                self._variable.set(tuple(sorted(self._selected)))  # type: ignore[arg-type]
        finally:
            self._writing = False

    def _variable_written(self) -> None:
        if self._writing:
            return
        try:
            wanted = self._read_variable()
        except ValueError:  # the program wrote something that is no choice: it gets the choice back
            self._write_variable()
            return
        if wanted == self._selected:
            return
        self._selected = wanted
        if wanted:
            self._cursor = self._anchor = min(wanted)
        self.redraw()
        self._announce()

    # -- check boxes -------------------------------------------------------------------------------------------
    @property
    def checked(self) -> list[int]:
        return sorted(self._checked)

    @checked.setter
    def checked(self, indexes: Iterable[int]) -> None:
        self._need_boxes()
        self._checked = {self._check_index(index) for index in indexes}
        self.redraw()
        self.event_generate("<<Checked>>")

    def set_checked(self, index: int, checked: bool) -> None:
        self._need_boxes()
        self._check_index(index)
        self._check_many([index], bool(checked))

    def _need_boxes(self) -> None:
        if not self.checkboxes:
            raise ValueError("The view has no check boxes: make it with checkboxes=True")

    def _check_many(self, indexes: Iterable[int], checked: bool) -> None:
        before = set(self._checked)
        if checked:
            self._checked.update(indexes)
        else:
            self._checked.difference_update(indexes)
        if self._checked != before:
            self.redraw()
            self.event_generate("<<Checked>>")

    # -- the look ----------------------------------------------------------------------------------------------
    def apply_palette(self, palette: dict[str, str] | None) -> None:
        self._override = palette
        self._restyle()

    def _restyle(self) -> None:
        if not self.winfo_exists():
            return
        prefix = look.tree_style(self, self.palette()).partition(".")[0]
        self.vbar.configure(style=f"{prefix}.Vertical.TScrollbar")
        self.hbar.configure(style=f"{prefix}.Horizontal.TScrollbar")
        self._font = tkfont.Font(font="TkDefaultFont")
        self._font_user.configure(font=self._font)
        self._cuts = cells.Cuts(self)
        self._captions.clear()
        self._shape = ("", 0, 0)
        self._hovered = -1  # the new style may light nothing
        self._paint_panel(self._has_focus())
        seen = self._cursor_seen
        self._layout()
        if self._editor is not None:
            self._editor.configure(style=look.entry_style(self, self.palette(), "TEntry"))
        if self._message is not None:
            self._colour_message()
        if seen and self._cursor >= 0:
            self._scroll(self._top_showing(self._cursor), keep_editor=True)  # taller rows may have pushed it out

    @property
    def _classic(self) -> bool:
        return paint.shape_of(self).classic

    def _has_focus(self) -> bool:
        try:
            return self.focus_get() is self.canvas
        except KeyError:  # a pop-up of Tk's own has it
            return False

    def focus_set(self) -> None:
        self.canvas.focus_set()

    def _focus_changed(self, focused: bool) -> None:
        if not focused:
            self._cancel_slow()
        self._paint_panel(focused)
        self.redraw()

    def redraw(self) -> None:
        """Draw what is in view."""
        if not self.winfo_exists():
            return
        palette = self.palette()
        canvas = self.canvas
        canvas.delete("all")
        self._shown = []
        self._marks = {}
        canvas.configure(background=palette["surface"])
        self._show_empty("" if self._order else textsearch.NO_MATCHES if self._items else self.empty_text)
        _width, height = self._cell
        first = self._top // height * self._cols
        last = min(len(self._order), (math.ceil((self._top + self._body_height) / height)) * self._cols)
        if len(self._pictures) > max(PICTURE_CACHE, 2 * (last - first)):
            self._pictures.clear()  # between frames: a picture on the canvas must stay alive until the next one
        focused = self._has_focus()
        for place in range(first, last):
            self._draw_item(self._order[place], palette, focused)
        if self._view == "details":
            self._draw_headings(palette, focused)
        if self._band is not None:
            self._draw_band(palette)
        self._cursor_seen = self._cursor >= 0 and self._in_view(self._cursor)
        total = self._total_height()
        self.vbar.set(self._top / total if total else 0.0, min(1.0, (self._top + self._body_height) / total) if total else 1.0)
        across = self._total_width
        self.hbar.set(self._left / across if across else 0.0, min(1.0, (self._left + self._room[0]) / across) if across else 1.0)

    def _keep(self, picture: tk.PhotoImage) -> tk.PhotoImage:
        self._shown.append(picture)
        return picture

    def _fill_box(self, box: tuple[int, int, int, int], tags: tuple[str, ...], fill: str = "", edge: str = "", thick: float = 1) -> None:
        """A selection, hover or focus box: square lines in a classic style, smooth round ones in the modern one."""
        left, top, right, bottom = box
        if self._classic:
            self.canvas.create_rectangle(left, top, right - (1 if edge else 0), bottom - (1 if edge else 0), fill=fill, outline=edge,
                                         width=thick if edge else 0, tags=tags)
        else:
            image = self._keep(paint.box(self, right - left, bottom - top, self._px(6), fill, edge, thick))
            self.canvas.create_image(left, top, image=image, anchor="nw", tags=tags)

    def _picture(self, item: _Item, size: int) -> tk.PhotoImage | None:
        source = item.image
        if source is None:
            return None
        key = (str(source), size)
        if key in self._pictures:
            return self._pictures[key]
        image: tk.PhotoImage | None = None
        try:
            if isinstance(source, tk.PhotoImage):
                image = source
            elif self._loader is not None:
                image = self._loader(source)
            else:
                image = tk.PhotoImage(master=self, file=source)
            factor = math.ceil(max(image.width(), image.height()) / max(1, size))
            if factor > 1:
                image = image.subsample(factor, factor)
        except (tk.TclError, KeyError, OSError):
            image = None  # a missing or broken file shows the plain file sign
        self._pictures[key] = image
        return image

    def _draw_item(self, index: int, palette: dict[str, str], focused: bool) -> None:
        canvas, item, tag, px = self.canvas, self._items[index], f"item{index}", self._px
        x, y, _right, _bottom = self.bbox(index)
        chosen = index in self._selected
        ink = palette["text"] if self.enabled else palette["text_disabled"]
        frame = self._hit_box(index)
        if self._view == "details":
            frame = (frame[0], frame[1], min(frame[2], self._room[0]), frame[3])
        row_fill = ""
        if chosen:
            back, chosen_ink = look.chosen(self, palette, focused)
            row_fill = back
            self._fill_box(frame, (tag, "back"), back)
            if self.enabled:
                ink = chosen_ink
        elif self._hovered == self._place_of[index]:
            self._fill_box(frame, (tag, "hover"), palette["hover"])
        if index == self._cursor and focused and self.enabled:
            high = paint.shape_of(self).contrast
            ring = palette["accent_text"] if high and chosen else look.style_colour(self, "focus", palette["accent"])
            self._fill_box(frame, (tag, "focus"), edge=ring, thick=look.focus_width(self) if (chosen or high) and not self._classic else px(1))
        if self.checkboxes:
            self._draw_check(index, palette, tag)
        large = self._view == "large"
        size = px(self._icon_size) if large else px(16)
        if large:
            centre = (x + self._cell[0] // 2, y + px(6) + size // 2)
        else:
            centre = (x + self._text_offset - px(6) - size // 2, y + self._cell[1] // 2)
        # a name column made very narrow has no room for the picture: it would cover the next column
        if self._view != "details" or self._text_offset - px(6) <= px(self._columns[0].width):
            picture = self._picture(item, size)
            if picture is None:
                quiet = palette["text_muted"] if self.enabled else palette["text_disabled"]
                picture = icons.image(self, item.icon or "file", size, ink if item.icon or chosen else quiet)
            canvas.create_image(*centre, image=self._keep(picture), tags=(tag, "picture"))
            if not self.enabled and item.image is not None:
                veil = paint.polygon(self, size, size, [(0, 0), (size, 0), (size, size), (0, size)], fill=palette["surface"], opacity=0.6)
                canvas.create_image(*centre, image=self._keep(veil), tags=tag)
        left, top, right, bottom = self.label_box(index)
        marked = textsearch.colours(palette, row_fill)  # of the highlights on this item
        if large:
            room = right - left - px(4)
            caption = self._captions.get((item.text, room))
            if caption is None:
                if len(self._captions) > 5000:
                    self._captions.clear()
                caption = self._captions[item.text, room] = tiles.wrap_caption(self._font, item.text, room)
            canvas.create_text((left + right) // 2, top, text=caption, anchor="n", justify="center", font=self._font, fill=ink,
                               tags=(tag, "label"))
            if self._query:
                self._mark_caption(textsearch.one_line(item.text), caption, (left + right) // 2, top, tag, marked)
        elif self._view != "details" or right > left:  # with no room, ``cut`` would keep the whole text
            full = textsearch.one_line(item.text)
            shown = self._cuts.cut(full, right - left)
            canvas.create_text(left, (top + bottom) // 2, text=shown, anchor="w", font=self._font, fill=ink, tags=(tag, "label"))
            self._mark(left, (top + bottom) // 2, full, shown, tag, marked)
        if self._view == "details":
            self._draw_values(index, ink, tag, marked)

    def _mark(self, left: float, middle: float, full: str, shown: str, tag: str, pair: tuple[str, str], offset: int = 0) -> None:
        """Highlight the matched parts of a text drawn from ``left``."""
        if not self._query:
            return
        found = textsearch.shown_spans(full, shown, self._query, offset)
        if found:
            textsearch.draw(self.canvas, left, middle, shown, found, self._font, *pair, (tag,))

    def _mark_caption(self, full: str, caption: str, centre: float, top: float, tag: str, pair: tuple[str, str]) -> None:
        offset = 0
        for number, line in enumerate(caption.split("\n")):
            at = full.find(line.removesuffix(textsearch.ELLIPSIS), offset)
            whole, at = (full, at) if at >= 0 else (line, 0)  # spaces dropped at the wrap: search the line alone
            self._mark(centre - self._font.measure(line) / 2, top + (number + 0.5) * self._line, whole, line, tag, pair, at)
            offset = at + len(line)

    def _draw_values(self, index: int, ink: str, tag: str, pair: tuple[str, str]) -> None:
        item, pad = self._items[index], self._px(8)
        _x, y, _right, bottom = self.bbox(index)
        for column in self._columns[1:]:
            left, right = self.column_span(column.key)
            value = item.values.get(column.key)
            if value is None or right < 0 or left > self._room[0]:
                continue
            x = right - pad if column.anchor == "e" else (left + right) // 2 if column.anchor == "center" else left + pad
            full = textsearch.one_line(str(value))
            shown = self._cuts.cut(full, right - left - 2 * pad)
            self.canvas.create_text(x, (y + bottom) // 2, text=shown, anchor=column.anchor, font=self._font, fill=ink, tags=(tag, "value"))
            if self._query:
                width = 0 if column.anchor == "w" else self._font.measure(shown)
                self._mark(x - (width if column.anchor == "e" else width / 2), (y + bottom) // 2, full, shown, tag, pair)

    def _draw_check(self, index: int, palette: dict[str, str], tag: str) -> None:
        left, top, right, _bottom = self.check_box(index)
        size, on = right - left, index in self._checked
        if not self._classic:
            if not self._marks:  # made once for a redraw: they are not cached
                self._marks = look.check_images(self, palette, enabled=self.enabled)
            picture = self._marks["on" if on else "off"]
            self.canvas.create_image(left + size // 2, top + size // 2, image=self._keep(picture), tags=(tag, "check"))
            return
        fill = palette["surface"] if self.enabled else palette["surface_alt"]
        box = self._keep(paint.box(self, size, size, self._px(3), fill, relief="sunken"))
        self.canvas.create_image(left, top, image=box, anchor="nw", tags=(tag, "check"))
        if not on:
            return
        ink = look.style_colour(self, "mark", palette["text"]) if self.enabled else palette["text_disabled"]
        lines = [[(0.27, 0.52), (0.43, 0.68), (0.74, 0.35)]]
        thick = max(1.6, size * 0.11)
        if paint.shape_of(self).cross:
            lines, thick = [[(0.3, 0.3), (0.7, 0.7)], [(0.3, 0.7), (0.7, 0.3)]], max(2.0, size / 5)
        mark = paint.strokes(self, size, size, [([(x * size, y * size) for x, y in line], thick, ink) for line in lines])
        self.canvas.create_image(left, top, image=self._keep(mark), anchor="nw", tags=(tag, "tick"))

    def _draw_headings(self, palette: dict[str, str], focused: bool) -> None:
        canvas, px, high = self.canvas, self._px, self._head
        room, pad = self._room[0], px(8)
        font = look.heading_font(self)
        canvas.create_rectangle(0, 0, room, high, fill=palette["surface"], width=0, tags="heading")
        spans = [(column, *self.column_span(column.key)) for column in self._columns]
        for column, left, right in spans:
            if right < 0 or left > room:
                continue
            tag = f"head:{column.key}"
            if self._classic:
                box = self._keep(paint.box(self, right - left, high, 0, palette["window"],
                                           relief="pressed" if self._held == column.key else "raised"))
                canvas.create_image(left, 0, image=box, anchor="nw", tags=("heading", tag))
            else:
                if self.enabled and column.key in (self._held, self._hovered):
                    canvas.create_rectangle(left, 0, right, high, fill=palette["hover"], width=0, tags=("heading", tag))
                canvas.create_line(right - 1, px(7), right - 1, high - px(7), fill=palette["border"], tags="heading")
            arrow = px(16) if self._sort is not None and self._sort[0] == column.key else 0
            wide = right - left - 2 * pad - arrow
            x = right - pad - arrow if column.anchor == "e" else (left + right - arrow) // 2 if column.anchor == "center" else left + pad
            ink = palette["text"] if self._classic else palette["text_muted"]
            canvas.create_text(x, high // 2, text=ctl.fit_text(font, column.heading, wide), anchor=column.anchor, font=font,
                               fill=ink if self.enabled else palette["text_disabled"], tags=("heading", tag, "title"))
            if arrow and self._sort is not None:
                reach = px(4)
                tip = -reach / 2 if not self._sort[1] else reach / 2
                middle = reach + 2
                line = [(middle - reach, middle - tip), (middle, middle + tip), (middle + reach, middle - tip)]
                mark = paint.strokes(self, 2 * middle, 2 * middle, [(line, max(1.4, px(3) / 2), ink)])
                canvas.create_image(right - pad - px(5), high // 2, image=self._keep(mark), tags=("heading", tag, "arrow"))
            if column.key == self._marked and focused:
                canvas.create_rectangle(left + px(2), px(2), right - px(3), high - px(3), tags=("heading", "mark"),
                                        outline=look.style_colour(self, "focus", palette["accent"]), width=px(1))
        end = spans[-1][2]
        if self._classic and end < room:
            box = self._keep(paint.box(self, room - end, high, 0, palette["window"], relief="raised"))
            canvas.create_image(end, 0, image=box, anchor="nw", tags="heading")
        elif not self._classic:
            canvas.create_line(0, high - 1, room, high - 1, fill=palette["border"], tags="heading")

    def _draw_band(self, palette: dict[str, str]) -> None:
        assert self._band is not None
        x0, y0, x1, y1 = self._band
        shift = self._head - self._top
        colour = palette["text"] if self._classic else palette["accent"]
        self.canvas.create_rectangle(min(x0, x1) - self._left, min(y0, y1) + shift, max(x0, x1) - self._left, max(y0, y1) + shift,
                                     outline=colour, width=1, dash=(2, 2) if self._classic else "", tags="band")

    # -- the mouse ---------------------------------------------------------------------------------------------
    def _heading_at(self, x: int) -> tuple[_Column | None, bool]:
        """The column at ``x`` among the headings, and whether it is its right edge (for resizing)."""
        reach = self._px(4)
        for column in self._columns:
            left, right = self.column_span(column.key)
            if abs(x - right) <= reach:
                return column, True
            if left <= x < right:
                return column, False
        return None, False

    def _on_check(self, x: int, y: int) -> int | None:
        if not self.checkboxes or y < self._head:
            return None
        width, height = self._cell
        column = (x + self._left - self._margin) // width
        place = (y - self._head + self._top) // height * self._cols + column
        if not (0 <= column < self._cols and 0 <= place < len(self._order)):
            return None
        index = self._order[place]
        left, top, right, bottom = self.check_box(index)
        return index if left <= x < right and top <= y < bottom else None

    def _press(self, event: tk.Event) -> str:
        had_focus = self._has_focus()
        slow = event.time - self._last_press > SLOW_CLICK
        self._last_press = event.time
        self._cancel_slow()
        self._typed = ""
        self._shifted = None
        if not self.enabled:
            return "break"
        x, y, state = event.x, event.y, int(event.state)
        # found before an open editor is closed: a new name may move the rows of a sorted view
        shown = self._items
        box, index = self._on_check(x, y), self.index_at(x, y)
        self._editor_left()
        if not self.winfo_exists():
            return "break"
        if self._items is not shown:  # the program replaced the items on <<Renamed>>
            box, index = self._on_check(x, y), self.index_at(x, y)
        elif index is not None and self.index_at(x, y) != index:
            self._shifted = index
        self.canvas.focus_set()
        if y < self._head:
            column, edge = self._heading_at(x)
            if column is not None and edge:
                self._resizing = (column, event.x_root, self._px(column.width))
            elif column is not None:
                self._held = column.key
                self.redraw()
            return "break"
        if box is not None:
            self._cursor = box
            self._check_many([box], box not in self._checked)
            self.redraw()
            return "break"
        ctrl, shift = bool(state & CONTROL), bool(state & SHIFT)
        if index is None:
            keep = (ctrl or shift) and self.selectmode == "extended"
            if not keep:
                self.clear_selection()
            if self._view in ICON_VIEWS and self.selectmode == "extended":
                cx, cy = x + self._left, y - self._head + self._top
                self._band = (cx, cy, cx, cy)
                self._band_base = (set(self._selected), ctrl and not shift)
                self._pointer = (x, y)
            return "break"
        left, top, right, bottom = self.label_box(index)
        again = (had_focus and slow and not (ctrl or shift) and index == self._cursor and self._selected == {index}
                 and left <= x < right and top <= y < bottom)
        self.select(index, extend=shift, toggle=ctrl)
        if again and self.renamable:
            self._slow = index
        return "break"

    def _double(self, event: tk.Event) -> str:
        self._cancel_slow()
        if not self.enabled:
            return "break"
        if event.y < self._head or self._on_check(event.x, event.y) is not None:
            return self._press(event)  # a quick second press on a heading or a box is one more press
        index = self._shifted if self._shifted is not None else self.index_at(event.x, event.y)
        self._shifted = None
        if index is not None:
            if index not in self._selected:
                items = self._items
                self.select(index)
                if not self.winfo_exists() or self._items is not items:  # a callback did away with the item
                    return "break"
            self._cursor = index
            self._activate(index)
        return "break"

    def _activate(self, index: int) -> None:
        if self.on_activate is not None:
            self.on_activate(index)
        if self.winfo_exists():
            self.event_generate("<<Activated>>")

    def _drag(self, event: tk.Event) -> str:
        self._slow = None
        if self._resizing is not None:
            column, start, width = self._resizing
            self._resize(column, width + event.x_root - start)
        elif self._band is not None:
            self._pointer = (event.x, event.y)
            self._stretch_band()
            if not self._head <= event.y < self._room[1] and self._band_job is None:
                self._band_job = look.later(self, self._band_scroll, BAND_PAUSE)
        return "break"

    def _release(self, event: tk.Event) -> str:
        if self._held:
            key, self._held = self._held, ""
            column, edge = self._heading_at(event.x)
            if column is not None and column.key == key and not edge and 0 <= event.y < self._head:
                self.sort(key, descending=self._sort == (key, False))
            else:
                self.redraw()
        slow, self._slow = self._slow, None
        self._stop_pointer_work()
        if slow is not None:
            self._slow_job = look.later(self, lambda: self._slow_rename(slow), SLOW_CLICK)
        return "break"

    def _stop_pointer_work(self) -> None:
        self._resizing, self._held = None, ""
        if self._band_job is not None:
            look.cancel_later(self, self._band_job)
            self._band_job = None
        if self._band is not None:
            self._band = None
            self.redraw()

    def _band_scroll(self) -> None:
        self._band_job = None
        if self._band is None:
            return
        y = self._pointer[1]
        step = y - self._head if y < self._head else y - self._room[1] + 1 if y >= self._room[1] else 0
        if not step:
            return
        step = int(math.copysign(max(self._px(12), min(abs(step), self._px(120))), step))
        self._scroll(self._top + step)
        self._stretch_band()
        self._band_job = look.later(self, self._band_scroll, BAND_PAUSE)

    def _stretch_band(self) -> None:
        """Take the band to the pointer and choose what it touches."""
        assert self._band is not None
        x = max(0, min(self._pointer[0], self._room[0] - 1)) + self._left
        y = max(self._head, min(self._pointer[1], self._room[1] - 1)) - self._head + self._top
        x0, y0 = self._band[0], self._band[1]
        self._band = (x0, y0, x, y)
        low_x, high_x, low_y, high_y = min(x0, x), max(x0, x), min(y0, y), max(y0, y)
        width, height = self._cell
        hits: set[int] = set()
        shift_x, shift_y = self._left, self._top - self._head  # from the canvas to the whole list
        for row in range(low_y // height, high_y // height + 1):
            for column in range(max(0, (low_x - self._margin) // width), min(self._cols, (high_x - self._margin) // width + 1)):
                place = row * self._cols + column
                if place >= len(self._order):
                    break
                left, top, right, bottom = self._hit_box(self._order[place])
                if left + shift_x <= high_x and right + shift_x > low_x and top + shift_y <= high_y and bottom + shift_y > low_y:
                    hits.add(self._order[place])
        base, toggling = self._band_base
        wanted = base ^ hits if toggling else base | hits
        changed = wanted != self._selected
        self._selected = wanted
        if hits:
            self._cursor = self._order[min(self._place_of[i] for i in hits)]
        self.redraw()
        if changed:
            self._announce()

    def _motion(self, event: tk.Event) -> None:
        cursor = ""
        hovered: int | str = -1
        if self.enabled:
            if event.y < self._head:
                column, edge = self._heading_at(event.x)
                if column is not None and edge:
                    cursor = "sb_h_double_arrow"
                elif column is not None:
                    hovered = column.key
            else:
                index = self.index_at(event.x, event.y)
                if index is not None:
                    hovered = self._place_of[index]
        self.canvas.configure(cursor=cursor)
        self._hover(hovered)

    def _hover(self, hovered: int | str) -> None:
        """Light what is under the pointer; the classic styles light nothing."""
        if self._classic:
            hovered = -1
        if hovered != self._hovered:
            self._hovered = hovered
            self.redraw()

    # -- the keyboard ------------------------------------------------------------------------------------------
    def _key(self, event: tk.Event) -> str | None:
        self._cancel_slow()
        if not self.enabled:
            return None
        key, state = event.keysym, int(event.state)
        shift, ctrl = bool(state & SHIFT), bool(state & CONTROL)
        typing = self._typed and event.time - self._typed_at <= TYPE_PAUSE
        if event.char and event.char.isprintable() and not state & (CONTROL | ALT) and (key != "space" or typing):
            self._type(event.char, event.time)
            return "break"
        if self._view == "details" and ctrl and self._column_key(key, shift):
            return "break"
        if key in {"Left", "Right", "Up", "Down", "Home", "End", "Prior", "Next"}:
            self._typed = ""
            self._arrow(key, shift, ctrl)
            return "break"
        if key in {"Return", "KP_Enter"} and self._cursor >= 0:
            self._activate(self._cursor)
            return "break"
        if key == "F2" and self._cursor >= 0:
            self.begin_rename(self._cursor)
            return "break"
        if key == "space" and self._cursor >= 0:
            if self.checkboxes and not ctrl:
                group = {i for i in self._selected if self._place_of[i] >= 0} if self._cursor in self._selected else {self._cursor}
                self._check_many(group, self._cursor not in self._checked)
            elif self.selectmode == "extended":
                self.select(self._cursor, toggle=True)
            elif self.selectmode == "browse":
                self.select(self._cursor)
            return "break"
        if key in {"a", "A"} and ctrl and self.selectmode == "extended":
            self.select_all()
            return "break"
        if key == "Escape" and (self._marked or self._selected):
            if self._marked:
                self._marked = ""
                self.redraw()
            else:
                self.clear_selection()
            return "break"
        return None

    def _column_key(self, key: str, shift: bool) -> bool:
        """The keys for the headings: mark a column, sort by it, change its width."""
        keys = [column.key for column in self._columns]
        at = keys.index(self._marked) if self._marked else -1
        if key in {"Return", "KP_Enter"} and at >= 0:
            self.sort(self._marked, descending=self._sort == (self._marked, False))
        elif key in {"Left", "Right"}:
            if shift:
                if at >= 0:
                    column = self._columns[at]
                    self._resize(column, self._px(column.width) + self._px(16) * (1 if key == "Right" else -1))
            else:
                at = max(0, min(len(keys) - 1, at + (1 if key == "Right" else -1)))
                self._marked = keys[at]
                left, right = self.column_span(self._marked)
                if left < 0:
                    self._scroll(self._top, self._left + left)
                elif right > self._room[0]:
                    self._scroll(self._top, self._left + min(left, right - self._room[0]))
                self.redraw()
        else:
            return False
        return True

    def _arrow(self, key: str, shift: bool, ctrl: bool) -> None:
        count = len(self._order)
        if self._view == "details" and key in {"Left", "Right"}:
            self._scroll(self._top, self._left + (WHEEL_STEP if key == "Right" else -WHEEL_STEP))
            return
        if not count or (self._view == "list" and key in {"Left", "Right"}):
            return
        cols = self._cols
        if self._cursor < 0 or self._place_of[self._cursor] < 0:
            target = count - 1 if key == "End" else 0
        else:
            place = self._place_of[self._cursor]
            page = max(1, self._body_height // self._cell[1]) * cols
            if key == "Home":
                target = 0
            elif key == "End":
                target = count - 1
            elif key == "Up":
                target = place - cols if place >= cols else place
            elif key == "Down":  # from above a short last row to its last item
                target = min(count - 1, place + cols) if place // cols < (count - 1) // cols else place
            else:
                target = place + {"Left": -1, "Right": 1, "Prior": -page, "Next": page}[key]
        index = self._order[max(0, min(count - 1, target))]
        if ctrl and not shift and self.selectmode == "extended":
            self._cursor = index
            self.see(index)
            self.redraw()
        else:
            self.select(index, extend=shift, toggle=shift and ctrl)

    def _type(self, char: str, time: int) -> None:
        """Jump to the next item that starts with what was typed. The same letter again goes to the next one."""
        if time - self._typed_at > TYPE_PAUSE:
            self._typed = ""
        self._typed += char.casefold()
        self._typed_at = time
        count = len(self._order)
        if not count:
            return
        repeated = len(set(self._typed)) == 1
        wanted = self._typed[0] if repeated else self._typed
        start = 0 if self._cursor < 0 or self._place_of[self._cursor] < 0 else self._place_of[self._cursor] + (1 if repeated else 0)
        for step in range(count):
            index = self._order[(start + step) % count]
            if self._items[index].text.casefold().startswith(wanted):
                self.select(index)
                return

    # -- renaming ----------------------------------------------------------------------------------------------
    @property
    def editor(self) -> ttk.Entry | None:
        """The entry over the item that is being renamed."""
        return self._editor

    def _slow_rename(self, index: int) -> None:
        self._slow_job = None
        if self._has_focus() and self._selected == {index}:
            self.begin_rename(index)

    def _cancel_slow(self) -> None:
        self._slow = None
        if self._slow_job is not None:
            look.cancel_later(self, self._slow_job)
            self._slow_job = None

    def begin_rename(self, index: int) -> bool:
        """Open an entry over the item. False when the view does not allow it."""
        self._check_index(index)
        if not (self.renamable and self.enabled):
            return False
        self.end_rename(True)
        # the rename before may have been refused, or its callback destroyed the view or shortened the list
        if not self.winfo_exists() or self._editor is not None or index >= len(self._items):
            return False
        if self._place_of[index] < 0:
            return False
        self.see(index)
        entry = ttk.Entry(self.canvas, style=look.entry_style(self, self.palette(), "TEntry"), font="TkDefaultFont")
        entry.insert(0, self._items[index].text)
        entry.select_range(0, tk.END)
        self._editor, self._editing = entry, index
        self._place_editor()
        for sequence in ("<Return>", "<KP_Enter>"):
            entry.bind(sequence, lambda _e: self._finish_key(True))
        entry.bind("<Escape>", lambda _e: self._finish_key(False))
        entry.bind("<FocusOut>", lambda _e: self._editor_left())
        entry.focus_force()
        return True

    def _place_editor(self) -> None:
        if self._editor is None:
            return
        left, top, right, bottom = self.label_box(self._editing)
        high = max(self._line + self._px(8), self._editor.winfo_reqheight())
        if self._view == "large":
            bottom = top + high
        wide = min(self._room[0], max(right - left, self._px(120)))
        left = max(0, min(left, self._room[0] - wide))
        self._editor.place(x=left, y=(top + bottom - high) // 2, width=wide, height=high)
        if self._message is not None:
            self._message.place(x=left, y=(top + bottom + high) // 2 + self._px(2))
            self._message.lift()

    def _finish_key(self, commit: bool) -> str:
        if self.end_rename(commit) and self.winfo_exists():
            self.canvas.focus_set()
        return "break"

    def _editor_left(self) -> None:
        """What is done when the editor has to go: a good name is taken, a refused one is dropped."""
        if self._editor is not None and not self._asking:
            self.end_rename(True)
            self.end_rename(False)  # a name that was refused is dropped, not left half typed

    def end_rename(self, commit: bool) -> bool:
        """Take or drop what is in the entry. False while a refused name keeps it open."""
        entry = self._editor
        if entry is None:
            return True
        if commit and self._asking:
            return False
        index = self._editing
        old, new = self._items[index].text, entry.get()
        if commit and new != old:
            message = "" if new.strip() else "A name is needed"
            if not message and self.on_rename is not None:
                self._asking = True  # the program may ask the user, which takes the keyboard from the entry
                try:
                    answer = self.on_rename(index, new)
                finally:
                    self._asking = False
                if self._editor is not entry:  # the program closed it meanwhile
                    return True
                if answer is False:
                    message = "That name is not accepted"
                elif isinstance(answer, str):
                    message = answer
            if message:
                if not self.winfo_exists():  # nowhere to show it: the name is dropped
                    return True
                self._show_error(message)
                return False
        had_focus = str(self.tk.call("focus")) == str(entry)
        self._editor, self._editing, self.error = None, -1, ""
        entry.destroy()
        if self._message is not None:
            self._message.destroy()
            self._message = None
        if had_focus:
            self.canvas.focus_set()
        if commit and new != old:
            self._items[index].text = new
            self.renamed = (index, old)
            if self._query or (self._sort is not None and self._sort[0] == TEXT):
                self._arrange()
                self._layout()
                self._search_tell()
            else:
                self.redraw()
            if self.winfo_exists():
                self.event_generate("<<Renamed>>")
        return True

    def _show_error(self, message: str) -> None:
        self.error = message
        if self._message is None:
            self._message = tk.Label(self.canvas, borderwidth=0, padx=self._px(8), pady=self._px(3))
        self._message.configure(text=message)
        self._colour_message()
        self._place_editor()

    def _colour_message(self) -> None:
        assert self._message is not None
        palette = self.palette()
        self._message.configure(background=palette["danger"], foreground=palette["accent_text"], font=look.font(self))

    # -- state -------------------------------------------------------------------------------------------------
    def _apply_enabled(self) -> None:
        if not self.enabled:
            self.end_rename(False)
            self._cancel_slow()
            self._stop_pointer_work()
            self._hovered, self._marked = -1, ""
        self.canvas.configure(takefocus=1 if self.enabled else 0, cursor="")
        self.redraw()


__all__ = ["ListView", "VIEWS"]
