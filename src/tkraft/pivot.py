"""PivotTable: data summed up by the fields a person puts into rows, columns and values. Standard library only.

    table = PivotTable(parent, orders, rows=["city", "product"], columns=["year"], values=[("total", "sum")])
    table.on_drill = lambda rows: print(len(rows), "rows of the data")
    table.to_xlsx("totals.xlsx")

``data`` is a list of dicts or a ``model.Model``; a change of the model is followed. ``rows`` and ``columns`` are field
keys, ``values`` are keys, ``(key, function)`` pairs or ``pivot_data.Value``, and ``filters`` maps a field to the values
it leaves out (a list of keys leaves nothing out). The calculation is ``pivot_data``.

A row group has its subtotal on its own line, and what is inside it below; the arrow before it folds it. The grand total
is the last line, and the last column when there are column fields. Only the cells in view are worked out and drawn.

The panel at the right has the fields, and the areas that they go into. Drag a field to an area, or choose it with the
keys: Up and Down move through them, R, C, V and F send a field to the rows, columns, values or filters, Delete takes it
out, Alt+Up and Alt+Down change its place, and Enter, Space, a right click or the arrow at its end open a menu with all
of this, the functions of a value and the values of a filter.

In the table: the arrows, Page Up and Page Down, Home and End, and Ctrl+Home and Ctrl+End move, with Shift they select;
Ctrl+A selects all. Up from the first line reaches the headings, where Enter or a click sorts. On a group, Enter or Space
folds and unfolds, Left folds or goes to the group around it, Right unfolds. Enter or a double click on a number gives the
rows of the data behind it (``on_drill(rows)``). Ctrl+C copies the selection.
"""

from __future__ import annotations

import decimal
import tkinter as tk
from bisect import bisect_right
from collections.abc import Callable, Iterable, Mapping
from tkinter import ttk
from typing import Any

from . import cells as table_cells
from . import ctl as ctl
from . import fieldbox as fieldbox
from . import grid as grid
from . import grid_export as grid_export
from . import look as look
from . import model as models
from . import navigation as navigation
from . import paint as paint
from . import pivot_data as pivot_data
from . import press as press
from . import xlsx as xlsx
from .pivot_data import FUNCTION_NAMES, FUNCTIONS, Data, Node, Value

AREAS = ("fields", "filters", "columns", "rows", "values")
AREA_NAMES = {"fields": "Fields", "filters": "Filters", "columns": "Columns", "rows": "Rows", "values": "Values"}
AREA_KEYS = {"r": "rows", "c": "columns", "v": "values", "f": "filters"}
ROW, CHIP, PANEL = 28, 28, 210  # design pixels: a line of the table, a field in the panel and the width of the panel
MOVED = 5  # pixels the pointer moves before a press becomes a drag


def _value_of(spec: Any, data: Data) -> Value:
    if isinstance(spec, Value):
        return spec
    if isinstance(spec, str):
        return Value(spec, data.usual_function(spec) if spec in data.fields else "count")
    if isinstance(spec, Mapping):
        unknown = sorted(set(spec) - {"field", "function", "label", "format"})
        if unknown or "field" not in spec:
            raise ValueError(f"A value is a dict with field, function, label and format, not {dict(spec)!r}")
        return Value(**spec)
    if isinstance(spec, tuple | list) and len(spec) == 2:
        return Value(*spec)
    raise ValueError(f"A value is a field, a (field, function) pair or a Value, not {spec!r}")


def _names(found: Any, name: str, data: Data) -> list[str]:
    if isinstance(found, str):
        raise ValueError(f"{name} must be a list of fields, not the text {found!r}")
    listed = list(found)
    for field in listed:
        data.column(field)
    if len(set(listed)) != len(listed):
        raise ValueError(f"{name} names a field twice: {listed}")
    return listed


def _check_layout(data: Data, rows: Any, columns: Any, values: Any, filters: Any) -> tuple[list[str], list[str], list[Value], dict[str, dict[Any, Any]]]:
    down, across = _names(rows, "rows", data), _names(columns, "columns", data)
    if isinstance(values, str):
        raise ValueError(f"values must be a list, not the text {values!r}")
    measures = [_value_of(spec, data) for spec in values]
    for value in measures:
        data.column(value.field)
    if isinstance(filters, str):
        raise ValueError(f"filters must be a dict or a list of fields, not the text {filters!r}")
    if not isinstance(filters, Mapping):
        filters = dict.fromkeys(_names(filters, "filters", data), ())
    left_out: dict[str, dict[Any, Any]] = {}
    for field, gone in filters.items():
        column = data.column(field)
        if isinstance(gone, str):
            raise ValueError(f"The filter of {field!r} must list the values it leaves out, not the text {gone!r}")
        left_out[field] = _left_out(column, gone)
    both = (set(down) & set(across)) | (set(down) & set(left_out)) | (set(across) & set(left_out))
    if both:
        raise ValueError(f"A field goes into one of rows, columns and filters, not two: {', '.join(sorted(both))}")
    for name, found in (("rows", down), ("columns", across), ("values", measures)):
        if len(found) > pivot_data.MAX_FIELDS:
            raise ValueError(f"At most {pivot_data.MAX_FIELDS} fields go into {name}, not {len(found)}")
    return down, across, measures, left_out


def _left_out(column: models.Column, values: Iterable[Any]) -> dict[Any, Any]:
    """The values that a filter leaves out, by their group. A blank value is None."""
    found = {}
    for value in values:
        if isinstance(value, str) and column.type != "text":  # a saved arrangement holds dates as text, as data may
            try:
                value = column.coerce(value)
            except ValueError:
                pass
        key = models.group_key(column, value)
        found[key] = None if key is None else value
    return found


class _View(ctl.Control):
    """The canvas of the table; the ``PivotTable`` draws on it."""

    def __init__(self, master: tk.Misc, owner: PivotTable, state: str) -> None:
        self.owner = owner
        super().__init__(master, state=state)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self.owner._paint(width, height, palette)


class _Panel(ctl.Control):
    """The fields and the areas they go into, as one list: each area is a heading and its fields under it."""

    def __init__(self, owner: PivotTable, state: str) -> None:
        self.owner = owner
        super().__init__(owner, state=state, width=look.px(owner, PANEL), height=look.px(owner, 100))
        self.chosen: tuple[str, int] = ("fields", 0)  # area and place of the field that the keys act on
        self.top = 0  # pixels scrolled
        self.menu = navigation.PopupMenu(self)
        self._press: tuple[str, int, int, int] | None = None  # area, place and where the pointer went down
        self._drag: tuple[str, int, str] | None = None  # area, place and field that is dragged
        self._pointer = (0, 0)
        aqua = self.tk.call("tk", "windowingsystem") == "aqua"
        for sequence, handler in (("<KeyPress>", self._key), ("<ButtonPress-1>", self._down), ("<B1-Motion>", self._moved),
                                  ("<ButtonRelease-1>", self._up), ("<Double-Button-1>", self._double), ("<Button-2>" if aqua else "<Button-3>", self._context),
                                  ("<MouseWheel>", self._wheel), ("<Button-4>", self._wheel), ("<Button-5>", self._wheel)):
            self.listen(sequence, handler)
        self.listen("<Alt-KeyPress-Up>", lambda _event: self._shift(-1))
        self.listen("<Alt-KeyPress-Down>", lambda _event: self._shift(1))

    # -- the list

    def entries(self, area: str) -> list[str]:
        """The texts of the fields of an area."""
        owner = self.owner
        if area == "fields":
            return [column.heading for column in owner._data.model.columns]
        if area == "values":
            return [f"{FUNCTION_NAMES[value.function]} of {owner._data.column(value.field).heading}" if not value.label else value.label
                    for value in owner._values]
        fields = owner._filters if area == "filters" else owner._columns if area == "columns" else owner._rows
        found = []
        for field in fields:
            left_out = owner._filters.get(field) if area == "filters" else None
            found.append(owner._data.column(field).heading + (f" ({len(left_out)} out)" if left_out else ""))
        return found

    def field(self, area: str, place: int) -> str:
        owner = self.owner
        if area == "fields":
            return owner._data.model.columns[place].key
        if area == "values":
            return owner._values[place].field
        return list(owner._filters if area == "filters" else owner._columns if area == "columns" else owner._rows)[place]

    def places(self) -> list[tuple[str, int]]:
        """Every field on the panel, from top to bottom."""
        return [(area, place) for area in AREAS for place in range(len(self.entries(area)))]

    def layout(self) -> list[tuple[str, str, int, int, int]]:
        """(kind, area, place, top, bottom) of each line: a heading, a field, or the room of an empty area."""
        high, head, found, y = self.px(CHIP), self.px(24), [], self.px(4)
        for area in AREAS:
            found.append(("head", area, -1, y, y + head))
            y += head
            count = len(self.entries(area))
            if not count:
                found.append(("empty", area, -1, y, y + high))
                y += high
            for place in range(count):
                found.append(("chip", area, place, y, y + high))
                y += high
            y += self.px(4)
        return found

    def box(self, area: str, place: int) -> tuple[int, int, int, int] | None:
        """Where a field is on the panel, which may be out of sight."""
        for kind, found, number, top, bottom in self.layout():
            if kind == "chip" and (found, number) == (area, place):
                return self.px(8), top - self.top + 1, self.winfo_width() - self.px(8), bottom - self.top - 1
        return None

    def _height(self) -> int:
        lines = self.layout()
        return lines[-1][4] + self.px(4)

    def scroll(self, top: int) -> None:
        height = self.winfo_height() if self.winfo_height() > 4 else int(self.cget("height"))
        self.top = max(0, min(top, self._height() - height))
        self.invalidate()

    def yview(self, *args: Any) -> None:
        total = max(1, self._height())
        if args[0] == "moveto":
            self.scroll(round(float(args[1]) * total))
        else:
            step = self.px(CHIP) if args[2] == "units" else self.winfo_height()
            self.scroll(self.top + int(args[1]) * step)

    def see(self) -> None:
        area, place = self.chosen
        for kind, found, number, top, bottom in self.layout():
            if kind == "chip" and (found, number) == (area, place):
                height = self.winfo_height() if self.winfo_height() > 4 else int(self.cget("height"))
                if top - self.px(24) < self.top:
                    self.scroll(top - self.px(24))
                elif bottom > self.top + height:
                    self.scroll(bottom - height)
        self.invalidate()

    def choose(self, area: str, place: int) -> None:
        """Make a field the one the keys act on; the nearest one when it is gone."""
        places = self.places()
        if not places:
            return
        inside = [number for found, number in places if found == area]
        if inside:
            self.chosen = (area, max(0, min(place, len(inside) - 1)))
        else:
            order = [name for name, _ in places]
            after = next((index for index, name in enumerate(order) if AREAS.index(name) > AREAS.index(area)), len(places) - 1)
            self.chosen = places[after]
        self.see()

    def settle(self) -> None:
        """Let go of a press or a drag whose field is not at its place now: the arrangement or the data changed."""
        for area, place in ([self._drag[:2]] if self._drag else []) + ([self._press[:2]] if self._press else []):
            if place >= len(self.entries(area)) or (self._drag and self.field(area, place) != self._drag[2]):
                self._press = self._drag = None
                return

    # -- drawing

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        total = self._height()
        self.top = max(0, min(self.top, total - height))
        self.owner._panel_bar(self.top / total, min(1.0, (self.top + height) / total))
        ground = look.ground(self, palette)
        self.create_rectangle(0, 0, width, height, fill=ground, width=0)
        font, bold, muted = self.font(), self.font(weight="bold"), self.ink(palette, "text_muted")
        cuts = self.owner._cuts
        places = self.places()
        if places and self.chosen not in places:
            self.chosen = places[0]
        labels = {area: self.entries(area) for area in AREAS}
        used = {*self.owner._rows, *self.owner._columns, *self.owner._filters, *(value.field for value in self.owner._values)}
        for kind, area, place, top, bottom in self.layout():
            top, bottom = top - self.top, bottom - self.top
            if bottom <= 0 or top >= height:
                continue
            if kind == "head":
                self.create_text(self.px(10), (top + bottom) // 2, text=AREA_NAMES[area], anchor="w", font=bold, fill=muted, tags="heading")
                continue
            left, right = self.px(8), width - self.px(8)
            if kind == "empty":
                self.create_rectangle(left, top + 1, right - 1, bottom - 2, outline=palette["border"], dash=(3, 3), tags="empty")
                hint = "No fields" if area == "fields" else "Drop a field here"
                self.create_text(left + self.px(8), (top + bottom) // 2, text=hint, anchor="w", font=font, fill=muted, tags="hint")
                continue
            focused = self._focused and (area, place) == self.chosen and self.enabled
            face, ink = palette["surface"], self.ink(palette)
            if self.classic:
                press.classic_button(self, left, top + 1, right, bottom - 1, palette, marked=focused, tags="chip")
            else:
                self.round_rect(left, top + 1, right, bottom - 1, self.px(6), fill=face, outline=palette["border"], width=self.px(1), tags="chip")
            if focused:
                self.round_rect(left, top + 1, right, bottom - 1, self.px(6), outline=look.style_colour(self, "focus", palette["accent"]),
                                width=look.focus_width(self), tags="ring")
            if area == "fields" and self.field(area, place) not in used:
                ink = self.ink(palette, "text")
            elif area == "fields":
                ink = muted
            text = cuts.cut(labels[area][place], right - left - self.px(30))
            self.create_text(left + self.px(8), (top + bottom) // 2, text=text, anchor="w", font=font, fill=ink, tags=("label", f"label-{area}"))
            self.chevron(right - self.px(12), (top + bottom) // 2, muted, "down", 3)
        if self._drag is not None:
            self._draw_drag(width, height, palette)

    def _draw_drag(self, width: int, height: int, palette: dict[str, str]) -> None:
        area, place, _field = self._drag  # type: ignore[misc]
        target = self.drop_at(*self._pointer)
        if target is not None:
            line = self._gap(*target) - self.top
            self.create_line(self.px(8), line, width - self.px(8), line, fill=palette["accent"], width=self.px(3), tags="drop")
        x, y = self._pointer
        high = self.px(CHIP)
        self.round_rect(x - self.px(20), y - high // 2, x - self.px(20) + width - self.px(40), y + high // 2, self.px(6),
                        fill=palette["accent_soft"], outline=palette["accent"], width=self.px(1), tags="ghost")
        self.create_text(x - self.px(12), y, text=self.owner._cuts.cut(self.entries(area)[place], width - self.px(60)), anchor="w",
                         font=self.font(), fill=palette["text"], tags="ghost")

    def _gap(self, area: str, place: int) -> int:
        """Where the line of an insert before ``place`` goes, not scrolled."""
        lines = [line for line in self.layout() if line[1] == area and line[0] != "head"]
        if place < len(lines):
            return lines[place][3]
        return lines[-1][4]

    def area_at(self, y: int) -> str | None:
        where = y + self.top
        for area in AREAS:
            lines = [line for line in self.layout() if line[1] == area]
            if lines[0][3] <= where < lines[-1][4] + self.px(4):
                return area
        return None

    def drop_at(self, x: int, y: int) -> tuple[str, int] | None:
        """Where a field dropped at this place would go: the area and before which of its fields."""
        width = self.winfo_width()
        area = self.area_at(y) if 0 <= x < width and 0 <= y < self.winfo_height() else None
        if area is None:
            return None
        where = y + self.top
        chips = [line for line in self.layout() if line[1] == area and line[0] == "chip"]
        return area, sum(where > (line[3] + line[4]) // 2 for line in chips)

    def chip_at(self, y: int) -> tuple[str, int] | None:
        where = y + self.top
        return next(((area, place) for kind, area, place, top, bottom in self.layout() if kind == "chip" and top <= where < bottom), None)

    # -- the mouse

    def _down(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        found = self.chip_at(event.y)
        self._press = None if found is None else (*found, event.x, event.y)
        if found is not None:
            self.chosen = found
            self.invalidate()

    def _moved(self, event: tk.Event) -> None:
        if not self.enabled or self._press is None:
            return
        area, place, x, y = self._press
        if self._drag is None and max(abs(event.x - x), abs(event.y - y)) < look.px(self, MOVED):
            return
        self._drag = (area, place, self.field(area, place))
        self._pointer = (event.x, event.y)
        height = self.winfo_height()
        if event.y < self.px(16) or event.y > height - self.px(16):
            self.scroll(self.top + (self.px(12) if event.y > height // 2 else -self.px(12)))
        self.invalidate()

    def _up(self, event: tk.Event) -> None:
        pressed, self._press = self._press, None
        drag, self._drag = self._drag, None
        self.invalidate()
        if not self.enabled or pressed is None:
            return
        if drag is None:
            area, place = pressed[0], pressed[1]
            if event.x >= self.winfo_width() - self.px(28) and self.chip_at(event.y) == (area, place):
                self.open_menu(area, place)  # the arrow at the end
            return
        target = self.drop_at(event.x, event.y)
        if target is not None:
            self.owner.move_field(drag[2], drag[0], target[0], target[1], drag[1])

    def _double(self, event: tk.Event) -> None:
        found = self.chip_at(event.y)
        if self.enabled and found is not None and found[0] == "filters" and event.x < self.winfo_width() - self.px(28):
            self.owner.choose_values(self.field(*found))
        else:
            self._down(event)  # the second press of two soon after one another: it can start a drag

    def _context(self, event: tk.Event) -> None:
        found = self.chip_at(event.y)
        if self.enabled and found is not None:
            self.focus_set()
            self.chosen = found
            self.invalidate()
            self.open_menu(*found, event.x_root, event.y_root)

    def _wheel(self, event: tk.Event) -> str:
        way = -1 if event.num == 4 or event.delta > 0 else 1
        self.scroll(self.top + way * self.px(CHIP))
        return "break"

    # -- the menu and the keys

    def menu_items(self, area: str, place: int) -> list[Any]:
        owner, field = self.owner, self.field(area, place)
        move = owner.move_field
        items: list[Any] = []
        if area == "filters":
            items.append(navigation.MenuItem("Choose values\u2026", lambda: owner.choose_values(field)))
            items.append("-")
        if area == "values":
            now = owner._values[place].function
            items += [navigation.MenuItem(FUNCTION_NAMES[name], lambda name=name: owner.set_function(place, name), checked=name == now)
                      for name in FUNCTIONS]
            items.append("-")
        verb = "Add to" if area == "fields" else "Move to"
        items += [navigation.MenuItem(f"{verb} {AREA_NAMES[name]}", lambda name=name: move(field, area, name, None, place),
                                      shortcut=name[0].upper()) for name in ("rows", "columns", "values", "filters") if name != area]
        if area != "fields":
            count = len(self.entries(area))
            items += ["-", navigation.MenuItem("Move up", lambda: move(field, area, area, place - 1, place), shortcut="Alt+Up", enabled=place > 0),
                      navigation.MenuItem("Move down", lambda: move(field, area, area, place + 2, place), shortcut="Alt+Down", enabled=place < count - 1),
                      navigation.MenuItem("Remove", lambda: move(field, area, "fields", None, place), shortcut="Delete")]
        return items

    def open_menu(self, area: str, place: int, x: int | None = None, y: int | None = None) -> None:
        self.menu.items = self.menu_items(area, place)
        box = self.box(area, place)
        if x is None:
            x, y = self.winfo_rootx() + (box[0] if box else 0), self.winfo_rooty() + (box[3] if box else 0)
        self.menu.open_at(x, y)  # type: ignore[arg-type]

    def _shift(self, way: int) -> str:
        """Change the place of the chosen field within its area."""
        area, place = self.chosen
        if self.enabled and area != "fields" and self.chosen in self.places() and 0 <= place + way < len(self.entries(area)):
            self.owner.move_field(self.field(area, place), area, area, place - 1 if way < 0 else place + 2, place)
        return "break"

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        key = event.keysym
        state = event.state if isinstance(event.state, int) else 0
        places = self.places()
        if key == "Escape" and self._drag is not None:
            self._drag = self._press = None
            self.invalidate()
            return "break"
        if not places or state & 0x4:
            return None
        area, place = self.chosen if self.chosen in places else places[0]
        index = places.index((area, place))
        if key in ("Up", "Down", "Home", "End"):
            index = {"Up": max(0, index - 1), "Down": min(len(places) - 1, index + 1), "Home": 0, "End": len(places) - 1}[key]
            self.chosen = places[index]
            self.see()
            return "break"
        if key in ("Return", "KP_Enter", "space", "Menu") or (key == "F10" and state & 0x1):
            self.open_menu(area, place)
            if self.menu.is_open:
                self.menu.move(1)
            return "break"
        if key in ("Delete", "BackSpace"):
            if area != "fields":
                self.owner.move_field(self.field(area, place), area, "fields", None, place)
            return "break"
        target = AREA_KEYS.get(key.lower())
        if target is not None and target != area:
            self.owner.move_field(self.field(area, place), area, target, None, place)
            return "break"
        return None


class PivotTable(look.StateOption, look.Watchable, tk.Frame):
    """Data summed up by fields in rows, columns and values. See the module text."""

    def __init__(self, master: tk.Misc, data: Any = (), rows: Iterable[str] = (), columns: Iterable[str] = (), values: Iterable[Any] = (),
                 filters: Any = (), panel: bool = True, state: str = "normal", **options: Any) -> None:
        self._check_state(state)
        source = Data(data)
        layout = _check_layout(source, rows, columns, values, filters)
        super().__init__(master, **options)
        self._init_state(state)
        self._init_watch()
        self._data = source
        self._rows, self._columns, self._values, self._filters = layout
        self.on_drill: Callable[[list[Any]], Any] | None = None
        self.on_change: Callable[[dict[str, Any]], Any] | None = None
        self._override: dict[str, str] | None = None
        self._focused = False
        self._pivot: pivot_data.Pivot | None = None
        self._grouping: tuple[Any, ...] | None = None
        self._folded: set[tuple[Any, ...]] = set()
        self._sort: tuple[tuple[Any, ...] | None, int, bool] = (None, 0, False)  # column path, value, descending
        self._cursor = self._anchor = (0, -1)  # line (-1 is the headings) and column (-1 is the labels)
        self._top = self._left = 0  # the first line and the pixels scrolled sideways
        self._problem = ""
        self._chooser: look.Popup | None = None
        self._stale: str | None = None
        self._unsubscribe: Callable[[], None] | None = None
        self._cuts = table_cells.Cuts(self)

        box = tk.Frame(self, borderwidth=0, highlightthickness=0)  # the table and its scroll bars, inside one edge
        self.backing = fieldbox.Edge(box)
        self.view = _View(box, self, state)
        self.vbar = ttk.Scrollbar(box, orient="vertical", command=self.yview)
        self.hbar = ttk.Scrollbar(box, orient="horizontal", command=self.xview)
        self.panel: _Panel | None = _Panel(self, state) if panel else None
        inset = look.px(self, look.Backing.INSET)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        box.grid(row=0, column=0, sticky="nsew")
        box.grid_columnconfigure(0, weight=1)
        box.grid_rowconfigure(0, weight=1)
        self.view.grid(row=0, column=0, sticky="nsew", padx=(inset, 0), pady=(inset, 0))
        self.vbar.grid(row=0, column=1, sticky="ns", padx=(0, inset), pady=(inset, 0))
        self.hbar.grid(row=1, column=0, sticky="ew", padx=(inset, 0), pady=(0, inset))
        box.grid_rowconfigure(1, minsize=inset)
        box.grid_columnconfigure(1, minsize=inset)
        self._box = box
        self._show_vbar = look.hide_when_not_needed(self.vbar)
        self._show_hbar = look.hide_when_not_needed(self.hbar)
        self.vbar.grid_remove()
        self.hbar.grid_remove()
        self._pbar = None
        if self.panel is not None:
            self.panel.grid(row=0, column=1, sticky="ns", padx=(look.px(self, 8), 0))
            self._pbar = ttk.Scrollbar(self, orient="vertical", command=self.panel.yview)
            self._pbar.grid(row=0, column=2, sticky="ns")
            self._show_pbar = look.hide_when_not_needed(self._pbar)
            self._pbar.grid_remove()

        for sequence, handler in (("<KeyPress>", self._key), ("<ButtonPress-1>", self._press), ("<Double-Button-1>", self._double),
                                  ("<B1-Motion>", self._dragged), ("<MouseWheel>", self._wheel), ("<Button-4>", self._wheel),
                                  ("<Button-5>", self._wheel), ("<Shift-MouseWheel>", self._hwheel),
                                  ("<FocusIn>", lambda _event: self._focus_view(True)), ("<FocusOut>", lambda _event: self._focus_view(False))):
            self.view.listen(sequence, handler)
        self.bind("<Destroy>", self._gone, add="+")
        look.follow(self, self._restyle)
        self._compute()
        self._follow_model()
        self._restyle()

    # -- the data and the arrangement ------------------------------------------------------------------

    def _follow_model(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
        self._unsubscribe = self._data.model.subscribe(self._model_changed)

    def _model_changed(self, _change: models.Change) -> None:
        if self._stale is None:
            self._stale = look.later(self, self.refresh)

    def refresh(self) -> None:
        """Read the data again, as after a change that the model did not tell of. A field that is gone leaves the layout."""
        if self._stale is not None:
            look.cancel_later(self, self._stale)
            self._stale = None
        self._use(Data(self._data.model))

    def _use(self, data: Data) -> None:
        self._data = data
        self._rows = [field for field in self._rows if field in data.fields]
        self._columns = [field for field in self._columns if field in data.fields]
        self._values = [value for value in self._values if value.field in data.fields]
        self._filters = {field: gone for field, gone in self._filters.items() if field in data.fields}
        self._compute()
        self._redraw()

    @property
    def data(self) -> Any:
        """The model that is summed up. Setting it takes a list of dicts or a model, and keeps the fields it still has."""
        return self._data.model

    @data.setter
    def data(self, data: Any) -> None:
        self._use(Data(data))
        self._follow_model()

    @property
    def value(self) -> dict[str, Any]:
        """The arrangement: ``rows``, ``columns``, ``values`` as (field, function) pairs and ``filters`` with the groups
        each leaves out. Setting it takes the same, or a part of it."""
        return {"rows": list(self._rows), "columns": list(self._columns), "values": [(value.field, value.function) for value in self._values],
                "filters": {field: list(gone.values()) for field, gone in self._filters.items()}}

    @value.setter
    def value(self, layout: Mapping[str, Any]) -> None:
        if not isinstance(layout, Mapping) or set(layout) - {"rows", "columns", "values", "filters"}:
            raise ValueError(f"value must be a dict with rows, columns, values and filters, not {layout!r}")
        filters = layout["filters"] if "filters" in layout else self.value["filters"]
        previous = {(value.field, value.function): value for value in self._values}
        values = [previous.get(tuple(item), item) if isinstance(item, tuple | list) else item for item in layout.get("values", self._values)]
        checked = _check_layout(self._data, layout.get("rows", self._rows), layout.get("columns", self._columns), values, filters)
        self._apply(*checked)

    def _apply(self, rows: list[str], columns: list[str], values: list[Value], filters: dict[str, dict[Any, Any]]) -> None:
        if (rows, columns, values, filters) == (self._rows, self._columns, self._values, self._filters):
            return
        if rows != self._rows:
            self._folded.clear()
        if values != self._values or columns != self._columns:
            self._sort = (None, 0, self._sort[2] if self._sort[0] is None else False)
        self._rows, self._columns, self._values, self._filters = rows, columns, values, filters
        self._compute()
        self._redraw()
        self._changed()

    def move_field(self, field: str, source: str, target: str, before: int | None = None, place: int | None = None) -> None:
        """Move a field from one area to another, or within one. ``source`` and ``target`` are ``fields``, ``rows``,
        ``columns``, ``values`` or ``filters``; ``before`` is the position it goes in front of, None for the end; ``place``
        says which of two values of the same field is meant."""
        if source not in AREAS or target not in AREAS:
            raise ValueError(f"A field moves between {', '.join(AREAS)}, not from {source!r} to {target!r}")
        self._data.column(field)
        areas: dict[str, list[Any]] = {"rows": list(self._rows), "columns": list(self._columns), "values": list(self._values),
                                       "filters": list(self._filters.items())}

        def where(area: str) -> int | None:
            names = [item.field if area == "values" else item[0] if area == "filters" else item for item in areas[area]]
            if area == "values" and place is not None and 0 <= place < len(names) and names[place] == field:
                return place
            return names.index(field) if field in names else None

        taken: Any = None
        if source != "fields":
            found = where(source)
            if found is None:
                raise ValueError(f"{field!r} is not in {source}")
            taken = areas[source].pop(found)
            if source == target and before is not None and before > found:
                before -= 1
        if target != "fields":
            if target != "values":  # a field is in one of rows, columns and filters
                for other in ("rows", "columns", "filters"):
                    found = where(other)
                    if found is not None:
                        areas[other].pop(found)
            if target == "values":
                item: Any = taken if source == "values" else Value(field, self._data.usual_function(field))
            elif target == "filters":
                item = taken if source == "filters" else (field, {})
            else:
                item = field
            position = len(areas[target]) if before is None else max(0, min(before, len(areas[target])))
            areas[target].insert(position, item)
        for name in ("rows", "columns", "values"):
            if len(areas[name]) > pivot_data.MAX_FIELDS:
                self._problem = f"At most {pivot_data.MAX_FIELDS} fields go into {name}."
                self.bell()
                return
        self._apply(areas["rows"], areas["columns"], areas["values"], dict(areas["filters"]))
        if self.panel is not None:
            now = [item.field if target == "values" else item for item in (self._values if target == "values" else
                   list(self._filters) if target == "filters" else self._columns if target == "columns" else self._rows)]
            if target != "fields" and field in now:
                at = len(now) - 1 - now[::-1].index(field) if before is None else max(0, min(before, len(now) - 1))
                self.panel.choose(target, at)
            elif source != "fields":
                self.panel.choose(source, self.panel.chosen[1])

    def set_function(self, place: int, function: str) -> None:
        """Sum up the value at ``place`` with another function."""
        old = self._values[ctl.whole(place, "place", 0, len(self._values) - 1)]
        label = old.label if old.function == function else ""
        form = old.format if function not in ("count", "distinct") else ""
        values = list(self._values)
        values[place] = Value(old.field, function, label, form)
        self._apply(list(self._rows), list(self._columns), values, dict(self._filters))

    def set_filter(self, field: str, left_out: Iterable[Any]) -> None:
        """Leave out the rows with these values of a field, and put the field among the filters."""
        column = self._data.column(field)
        filters = {**self._filters, field: _left_out(column, left_out)}
        self._apply([name for name in self._rows if name != field], [name for name in self._columns if name != field], list(self._values), filters)

    def choose_values(self, field: str) -> None:
        """Open the list of the values of a filter field, each with a check box."""
        self._data.column(field)
        if self._chooser is not None and self._chooser.is_open:
            self._chooser.close()
        items = self._data.items(field)
        gone = self._filters.get(field, {})
        firsts = self._data.firsts(field)  # of the list as it opens: the data can change while it is open
        owner: tk.Misc = self.panel if self.panel is not None else self.view
        popup = self._chooser = look.Popup(owner)
        palette = look.colours(self, self._override)
        popup.configure(background=palette["border"])
        inner = ttk.Frame(popup, style="Panel.TFrame", padding=look.px(self, 8))
        inner.pack(padx=1, pady=1, fill="both", expand=True)

        def listed(ticked: Callable[[Any], bool]) -> models.TableModel:
            columns = [{"key": "shown", "heading": "Show", "type": "bool", "width": look.px(self, 56)},
                       {"key": "value", "heading": self._data.column(field).heading, "editable": False}]
            return models.TableModel(columns, [[ticked(key), label] for key, label in items])

        # a grid draws only the rows in view: a field can have very many values
        checks = grid.DataGrid(inner, model=listed(lambda key: key not in gone), editable=True, sortable=False, column_menu=False,
                               movable_columns=False, outlined=False)
        checks.tree.configure(height=max(2, min(8, len(items))))
        checks.pack(fill="both", expand=True)

        def tick(on: bool) -> None:
            checks.model = listed(lambda _key: on)

        def done() -> None:
            ticked = checks.model.values("shown")  # type: ignore[union-attr]
            if field not in self._data.fields:
                cancel()
                return
            left_out = {key: value for key, value in gone.items() if key not in firsts}  # values the data does not have now
            left_out.update({key: firsts[key] for (key, _), shown in zip(items, ticked) if not shown})
            popup.close()
            filters = {**self._filters, field: left_out}
            self._apply(list(self._rows), list(self._columns), list(self._values), filters)
            owner.focus_set()

        def cancel() -> None:
            popup.close()
            owner.focus_set()

        bar = ttk.Frame(inner, style="Panel.TFrame")
        bar.pack(fill="x", pady=(look.px(self, 8), 0))
        buttons = [ttk.Button(bar, text="All", command=lambda: tick(True), width=6),
                   ttk.Button(bar, text="None", command=lambda: tick(False), width=6),
                   ttk.Button(bar, text="OK", command=done, style="Accent.TButton", width=6),
                   ttk.Button(bar, text="Cancel", command=cancel, width=7)]
        for button, side, gap in zip(buttons, ("left", "left", "right", "right"), (4, 4, 0, 4)):
            button.pack(side=side, padx=(0, look.px(self, gap)))
            button.bind("<Return>", lambda _event, pressed=button: pressed.invoke() and "break" or "break")
        checks.tree.bind("<Return>", lambda _event: done())  # in place of the grid's own
        popup.bind("<Escape>", lambda _event: cancel())
        popup.checks, popup.done, popup.cancel, popup.buttons = checks, done, cancel, buttons  # type: ignore[attr-defined]
        popup.show(width=look.px(self, 300))
        if self.panel is not None:  # beside its field, not under the whole panel
            box = self.panel.box("filters", list(self._filters).index(field)) if field in self._filters else None
            popup.update_idletasks()
            wide, high = max(look.px(self, 300), popup.winfo_reqwidth()), popup.winfo_reqheight()
            x = self.panel.winfo_rootx() - wide
            y = self.panel.winfo_rooty() + (box[1] if box else 0)
            x = max(0, min(x, popup.winfo_screenwidth() - wide))
            y = max(0, min(y, popup.winfo_screenheight() - high))
            popup.geometry(f"{wide}x{high}+{x}+{y}")
        if items:
            checks.select(0)
        checks.tree.focus_set()

    # -- calculation -----------------------------------------------------------------------------------

    def _compute(self) -> None:
        self._problem = ""
        excluded = {field: gone for field, gone in self._filters.items() if gone}
        old = self._pivot
        grouping = (self._rows, self._columns, {field: set(gone) for field, gone in excluded.items()})
        if old is not None and old.data is self._data and grouping == self._grouping:
            found = old.with_values(self._values)
        else:
            found = self._data.pivot(self._rows, self._columns, self._values, excluded)
        self._grouping = grouping
        try:
            columns = found.column_list()
        except ValueError as error:
            self._problem = str(error)
            found = self._data.pivot(self._rows, (), self._values, excluded)
            self._grouping = None
            columns = found.column_list()
        self._pivot = found
        self._cols = columns
        self._head = found.headings(columns) if columns else [[]]
        self._reorder()
        self._widths()
        self._cursor = self._clamp(self._cursor)
        self._anchor = self._cursor
        if self.panel is not None:
            self.panel.settle()
            self.panel.invalidate()

    def _sort_node(self) -> Node | None:
        path = self._sort[0]
        if path is None:
            return None
        node = self._pivot.columns
        for key in path:
            node = node.kids.get(key)  # type: ignore[assignment]
            if node is None:
                return None
        return node

    def _reorder(self) -> None:
        node = self._sort_node()
        if node is not None and self._sort[1] >= len(self._values):
            node = None  # the value that it sorted by is gone
        if node is None:
            self._sort = (None, 0, self._sort[2] if self._sort[0] is None else False)
        measure = min(self._sort[1], max(0, len(self._values) - 1))
        self._order = self._pivot.order((node, measure, self._sort[2]))
        self._relist()

    def _relist(self) -> None:
        self._lines = self._pivot.lines(self._order, self._folded)

    def sort(self, column: int | None = None, descending: bool = False) -> None:
        """Order the row groups by the number in a column (counted from 0 from the left), or by their names with None.
        Groups without a number stay last."""
        if column is None:
            self._sort = (None, 0, bool(descending))
        else:
            node, measure = self._cols[ctl.whole(column, "column", 0, len(self._cols) - 1)]
            self._sort = (node.path, measure, bool(descending))
        current = self._lines[self._cursor[0]] if self._cursor[0] >= 0 else None
        self._reorder()
        if current is not None:
            self._cursor = self._anchor = (self._lines.index(current), self._cursor[1])
        self._redraw()

    @property
    def sorted_by(self) -> tuple[int | None, bool]:
        """The column that sorts, None for the names, and whether from high to low."""
        node = self._sort_node()
        if node is None:
            return None, self._sort[2]
        return self._cols.index((node, self._sort[1])), self._sort[2]

    def _sort_click(self, column: int) -> None:
        now, down = self.sorted_by
        if column < 0:
            self.sort(None, now is None and not down)
        elif now != column:
            self.sort(column)
        elif not down:
            self.sort(column, True)
        else:
            self.sort(None)

    # -- folding ----------------------------------------------------------------------------------------

    def fold(self, line: int, folded: bool | None = None) -> None:
        """Close or open the group at a line of the table (``folded`` None turns it over)."""
        node = self._lines[ctl.whole(line, "line", 0, len(self._lines) - 1)]
        if not node.kids or node.parent is None:
            return
        closed = node.path in self._folded
        folded = not closed if folded is None else folded
        if folded == closed:
            return
        if folded:
            self._folded.add(node.path)
        else:
            self._folded.discard(node.path)
        current = self._lines[self._cursor[0]] if self._cursor[0] >= 0 else None
        self._relist()
        if current is not None:
            chain = current.chain()
            visible = next((item for item in chain if item in self._lines), node)
            self._cursor = self._anchor = (self._lines.index(visible), self._cursor[1])
        self._redraw()

    def collapse_all(self) -> None:
        """Close every group."""
        self._folded = set()
        stack = [self._pivot.rows]
        while stack:
            node = stack.pop()
            for child in node.kids.values():
                if child.kids:
                    self._folded.add(child.path)
                    stack.append(child)
        self._relist()
        self._cursor = self._anchor = self._clamp((0, self._cursor[1]))
        self._top = 0
        self._redraw()

    def expand_all(self) -> None:
        """Open every group."""
        self._folded = set()
        self._relist()
        self._redraw()

    # -- the result -------------------------------------------------------------------------------------

    @property
    def result(self) -> pivot_data.Pivot:
        """The calculation behind the table."""
        return self._pivot

    @property
    def line_count(self) -> int:
        """The lines of the table that show: the groups that are not folded away and the grand total."""
        return len(self._lines)

    @property
    def column_count(self) -> int:
        return len(self._cols)

    def label(self, line: int) -> str:
        """The name of the group at a line, or Total for the last one."""
        node = self._lines[ctl.whole(line, "line", 0, len(self._lines) - 1)]
        return pivot_data.TOTAL if node.parent is None else node.label

    def cell(self, line: int, column: int) -> Any:
        """The number of a cell; None where there is nothing."""
        node, measure = self._cols[ctl.whole(column, "column", 0, len(self._cols) - 1)]
        return self._pivot.value(self._lines[ctl.whole(line, "line", 0, len(self._lines) - 1)], node, measure)

    def text(self, line: int, column: int) -> str:
        """The text of a cell."""
        return self._pivot.text(self.cell(line, column), self._cols[column][1])

    def source_rows(self, line: int, column: int = -1) -> list[Any]:
        """The rows of the data behind a cell, as the model gives them; column -1 is the whole line."""
        node = self._lines[ctl.whole(line, "line", 0, len(self._lines) - 1)]
        group = self._pivot.columns if column == -1 else self._cols[ctl.whole(column, "column", 0, len(self._cols) - 1)][0]
        return [self._data.model.row(index) for index in self._pivot.source(node, group)]

    def table(self) -> list[list[Any]]:
        """The table as shown, as rows of cells with the headings first and numbers as numbers."""
        return self._pivot.table(self._lines, self._cols)[0]

    def to_csv(self, target: Any, delimiter: str = ",", safe: bool = True, encoding: str = "utf-8") -> int:
        """Write the table as shown to a path or an open text file. Returns how many lines of data it has. ``safe`` keeps a
        spreadsheet from running a text as a formula, as in ``DataGrid.to_csv``."""
        grid_export.check_delimiter(delimiter)
        rows, _head = self._pivot.table(self._lines, self._cols)
        column = models.Column("cell")
        lines = [grid_export.line_of([grid_export.cell_text(column, value, safe=safe) for value in row], delimiter) for row in rows]

        grid_export.write_lines(target, lines, encoding)
        return len(self._lines)

    def to_xlsx(self, target: Any) -> int:
        """Write the table as shown to a workbook, at a path or in a binary file, with numbers as numbers and the headings
        bold. Returns how many lines of data it has."""
        rows, head = self._pivot.table(self._lines, self._cols)
        labels = max(1, len(self._rows))
        formats = {}
        for place, (_node, measure) in enumerate(self._cols):
            value = self._values[measure]
            spec = value.format or self._data.column(value.field).format
            code = "#,##0" if value.function in ("count", "distinct") else xlsx.number_format(spec) or ("#,##0.00" if value.function == "avg" else "")
            if code:
                formats[labels + place] = code
        rows = [[None if value == "" else value for value in row] for row in rows]
        widths = [24] * labels + [max(12, min(40, 3 + len(self._pivot.heading(measure)))) for _, measure in self._cols]
        xlsx.write(target, xlsx.Worksheet("Pivot", rows, widths=widths, formats=formats, header=head))
        return len(self._lines)

    def to_text(self) -> str:
        """The table as shown, as lines of tab separated cells with the headings."""
        return self._block(0, len(self._lines) - 1, 0, len(self._cols) - 1, True)

    def _block(self, top: int, bottom: int, left: int, right: int, labels: bool) -> str:
        columns = self._cols[left:right + 1] if right >= 0 else []
        head = self._pivot.headings(columns) if columns else [[]]
        names = " / ".join(self._data.column(field).heading for field in self._rows)
        safe = grid_export.safe_text
        lines = []
        for level, texts in enumerate(head):
            row = [("" if level < len(head) - 1 else names)] if labels else []
            row += ["" if place and level < len(self._pivot.column_fields) and pivot_data.same_group(columns, level, place) else text
                    for place, text in enumerate(texts)]
            lines.append([safe(text) for text in row])
        for node in self._lines[top:bottom + 1]:
            row = ["  " * max(0, node.depth - 1) + (pivot_data.TOTAL if node.parent is None else node.label)] if labels else []
            lines.append([safe(text) for text in row] + [self._safe_result(node, group, measure) for group, measure in columns])
        return "\n".join("\t".join(row) for row in lines)

    def _safe_result(self, node: Node, group: Node, measure: int) -> str:
        """A result for the clipboard: a number stays as it is, also a negative one; a text could be run as a formula."""
        value = self._pivot.value(node, group, measure)
        text = self._pivot.text(value, measure)
        return text if isinstance(value, int | float | decimal.Decimal) else grid_export.safe_text(text)

    def copy(self) -> str:
        """Put the selection on the clipboard, as Ctrl+C does, and give it back: one cell as its text, more with the names
        of their lines and columns."""
        (line, column), (other_line, other) = self._anchor, self._cursor
        top, bottom = sorted((max(0, line), max(0, other_line)))
        left, right = sorted((column, other))
        if (line, column) == (other_line, other):
            if other_line < 0:
                text = "" if column < 0 else self._head[-1][column]
            elif column < 0:
                text = self.label(other_line)
            if other_line >= 0 and column >= 0:
                group, measure = self._cols[column]
                text = self._safe_result(self._lines[other_line], group, measure)
            else:
                text = grid_export.safe_text(text)
        else:
            text = self._block(top, bottom, max(0, left), right, left < 0)
        self.clipboard_clear()
        self.clipboard_append(text)
        return text

    # -- where things are -------------------------------------------------------------------------------

    def _scale(self, value: float) -> int:
        return self.view.px(value)

    @property
    def _row_h(self) -> int:
        return max(self._scale(ROW), self.view.font().metrics("linespace") + self._scale(8))

    @property
    def _head_h(self) -> int:
        return self._row_h * max(1, len(self._head))

    def _widths(self) -> None:
        """How wide the column of names and each column of numbers are: from the longest names and the largest numbers."""
        bold = self.view.font(weight="bold")
        pad, indent = self._scale(10), self._scale(16)
        longest: list[tuple[int, Node]] = []
        for node in self._lines[:2000]:
            longest.append((len(node.label) * 2 + node.depth * 3, node))
        longest.sort(key=lambda pair: pair[0], reverse=True)
        names = " / ".join(self._data.column(field).heading for field in self._rows)
        widest = max([bold.measure(names), bold.measure(pivot_data.TOTAL),
                      *(bold.measure(node.label) + max(0, node.depth - 1) * indent for _, node in longest[:30])])
        self._label_w = max(self._scale(120), min(self._scale(320), widest + 2 * pad + indent + self._scale(14)))
        total = self._pivot.columns
        per: list[int] = []
        for measure in range(len(self._values)):
            texts = [self._pivot.text(self._pivot.value(node, total, measure), measure) for node in [self._pivot.rows, *self._lines[:40]]]
            wide = max(bold.measure(text) for text in texts)
            if len(self._values) > 1 or not self._columns:
                wide = max(wide, bold.measure(self._pivot.heading(measure)) + self._scale(14))
            per.append(max(self._scale(80), min(self._scale(240), wide + 2 * pad)))
        offsets = [0]
        for _node, measure in self._cols:
            offsets.append(offsets[-1] + per[measure])
        self._offsets = offsets

    def _room(self) -> tuple[int, int]:
        width = self.view.winfo_width() if self.view.winfo_width() > 4 else int(self.view.cget("width"))
        height = self.view.winfo_height() if self.view.winfo_height() > 4 else int(self.view.cget("height"))
        return width, height

    def _label_width(self) -> int:
        return min(self._label_w, max(self._scale(80), self._room()[0] * 2 // 3))

    def _rows_fit(self) -> int:
        return max(1, (self._room()[1] - self._head_h) // self._row_h)

    def _clamp(self, cell: tuple[int, int]) -> tuple[int, int]:
        line, column = cell
        return max(-1, min(line, len(self._lines) - 1)), max(-1, min(column, len(self._cols) - 1))

    def _hold(self) -> None:
        self._top = max(0, min(self._top, len(self._lines) - self._rows_fit()))
        self._left = max(0, min(self._left, self._offsets[-1] - (self._room()[0] - self._label_width())))

    def cell_box(self, line: int, column: int) -> tuple[int, int, int, int] | None:
        """Left, top, right and bottom of a cell on the table's canvas (column -1 is the names, line -1 the headings);
        None when it is scrolled out of sight."""
        self._hold()
        width, height = self._room()
        labels, high = self._label_width(), self._row_h
        if line < 0:
            top, bottom = self._head_h - high, self._head_h
        else:
            top = self._head_h + (line - self._top) * high
            bottom = top + high
            if line < self._top or top >= height:
                return None
        if column < 0:
            return 0, top, labels, bottom
        left = labels + self._offsets[column] - self._left
        right = labels + self._offsets[column + 1] - self._left
        return None if right <= labels or left >= width else (max(left, labels), top, right, bottom)

    def cell_at(self, x: int, y: int) -> tuple[int, int] | None:
        """The line and column at a place on the table's canvas, or None."""
        labels = self._label_width()
        if x < 0 or y < 0 or (y < self._head_h and y < self._head_h - self._row_h and x >= labels):
            return None
        line = -1 if y < self._head_h else self._top + (y - self._head_h) // self._row_h
        if line >= len(self._lines):
            return None
        if x < labels:
            return line, -1
        place = x - labels + self._left
        if place >= self._offsets[-1]:
            return None
        return line, bisect_right(self._offsets, place) - 1

    def see(self, line: int, column: int = -1) -> None:
        """Scroll so that a cell shows."""
        if line >= 0:
            fit = self._rows_fit()
            if line < self._top:
                self._top = line
            elif line >= self._top + fit:
                self._top = line - fit + 1
        if column >= 0 and column < len(self._cols):
            room = self._room()[0] - self._label_width()
            start, end = self._offsets[column], self._offsets[column + 1]
            if start < self._left:
                self._left = start
            elif end > self._left + room:
                self._left = min(start, end - room)
        self._redraw()

    def yview(self, *args: Any) -> Any:
        total = max(1, len(self._lines))
        if not args:
            return self._top / total, min(1.0, (self._top + self._rows_fit()) / total)
        if args[0] == "moveto":
            self._top = round(float(args[1]) * total)
        else:
            self._top += int(args[1]) * (self._rows_fit() if args[2] == "pages" else 1)
        self._redraw()
        return None

    def xview(self, *args: Any) -> Any:
        total = max(1, self._offsets[-1])
        room = max(1, self._room()[0] - self._label_width())
        if not args:
            return self._left / total, min(1.0, (self._left + room) / total)
        if args[0] == "moveto":
            self._left = round(float(args[1]) * total)
        else:
            self._left += int(args[1]) * (room if args[2] == "pages" else self._scale(40))
        self._redraw()
        return None

    # -- drawing ----------------------------------------------------------------------------------------

    def _redraw(self) -> None:
        self.view.invalidate()
        if self.panel is not None:
            self.panel.invalidate()

    def _panel_bar(self, first: float, last: float) -> None:
        if self._pbar is not None:
            self._show_pbar(str(first), str(last))

    def _restyle(self) -> None:
        palette = look.colours(self, self._override)
        behind = look.behind(self, self._override)
        self.configure(background=behind)
        self._box.configure(background=behind)
        self.backing.paint(palette["surface"], *look.field_edge(self, palette, self._focused and self.enabled and not paint.shape_of(self).classic))
        self._cuts.reset()
        self._widths()
        self._redraw()

    def apply_palette(self, colours: dict[str, str]) -> None:
        self._override = dict(colours)
        for part in (self.view, self.panel):
            if part is not None:
                part.apply_palette(colours)
        self._restyle()

    def _apply_enabled(self) -> None:
        for part in (self.view, self.panel):
            if part is not None:
                part.configure(state=self.state)
        if self._chooser is not None and self._chooser.is_open and not self.enabled:
            self._chooser.close()
        self._restyle()

    def _focus_view(self, focused: bool) -> None:
        self._focused = focused
        self._restyle()

    def _paint(self, width: int, height: int, palette: dict[str, str]) -> None:
        view = self.view
        self._hold()
        self._show_vbar(*map(str, self.yview()))
        self._show_hbar(*map(str, self.xview()))
        view.create_rectangle(0, 0, width, height, fill=palette["surface"], width=0, tags="ground")
        labels, high, head = self._label_width(), self._row_h, self._head_h
        plain, bold = view.font(), view.font(weight="bold")
        pad = self._scale(10)
        ink, muted = view.ink(palette), view.ink(palette, "text_muted")
        rule = palette["border"]
        first = max(0, bisect_right(self._offsets, self._left) - 1)
        columns: list[tuple[int, int, int]] = []
        place = first
        while place < len(self._cols) and labels + self._offsets[place] - self._left < width:
            columns.append((place, labels + self._offsets[place] - self._left, labels + self._offsets[place + 1] - self._left))
            place += 1
        end = min(width, labels + self._offsets[-1] - self._left)

        chosen = self._selected_lines(), self._selected_columns()
        fill, chosen_ink = look.chosen(self, palette, self._focused)
        for line in range(self._top, len(self._lines)):
            top = head + (line - self._top) * high
            if top >= height:
                break
            node = self._lines[line]
            total = node.parent is None
            group = bool(node.kids) or total
            selected = self.enabled and line in chosen[0] and self._cursor[0] >= 0
            if total:
                view.create_rectangle(0, top, end, top + high, fill=palette["surface_alt"], width=0, tags="total")
            font = bold if group and (self._rows or total) else plain
            for column, left, right in columns:
                over = selected and column in chosen[1]
                if over:
                    view.create_rectangle(left, top, right, top + high, fill=fill, width=0, tags="selection")
                group_node, measure = self._cols[column]
                value = self._pivot.value(node, group_node, measure)
                if value is None:
                    continue
                text = self._pivot.text(value, measure)
                room = right - left - 2 * pad
                if font.measure(text) > room:
                    text = "#" * max(1, room // max(1, font.measure("#")))  # a cut number reads as another one
                bold_column = group_node.parent is None and self._columns or group_node.kids
                view.create_text(right - pad, top + high // 2, text=text, anchor="e", font=bold if bold_column else font,
                                 fill=chosen_ink if over else ink, tags="cell")
            view.create_line(0, top + high - 1, end, top + high - 1, fill=rule, tags="rule")
            if total:
                view.create_line(0, top, end, top, fill=muted, tags="rule")
        for _column, _left, right in columns:
            view.create_line(right - 1, head, right - 1, min(height, head + (len(self._lines) - self._top) * high), fill=rule, tags="rule")

        # the names, over whatever was scrolled under them
        for line in range(self._top, len(self._lines)):
            top = head + (line - self._top) * high
            if top >= height:
                break
            node = self._lines[line]
            total = node.parent is None
            selected = self.enabled and line in chosen[0] and -1 in chosen[1] and self._cursor[0] >= 0
            ground = fill if selected else palette["surface_alt"] if total else palette["surface"]
            view.create_rectangle(0, top, labels, top + high - 1, fill=ground, width=0, tags="name-ground")
            colour = chosen_ink if selected else ink
            x = pad + max(0, node.depth - 1) * self._scale(16)
            if node.kids and not total:
                view.chevron(x + self._scale(5), top + high // 2, colour if selected else muted,
                             "right" if node.path in self._folded else "down", 4)
            x += self._scale(16) if self._rows else 0
            text = pivot_data.TOTAL if total else node.label
            view.create_text(x, top + high // 2, text=self._cuts.cut(text, max(1, labels - x - pad)), anchor="w",
                             font=bold if node.kids or total else plain, fill=colour, tags="name")
            view.create_line(0, top + high - 1, labels, top + high - 1, fill=rule, tags="rule")
            if total:
                view.create_line(0, top, labels, top, fill=muted, tags="rule")
        view.create_line(labels - 1, 0, labels - 1, min(height, head + (len(self._lines) - self._top) * high), fill=muted, tags="rule")
        self._paint_headings(columns, palette, labels, width, end)
        if self.enabled and self._focused:
            self._paint_cursor(palette)
        if self._problem:
            view.create_text(width // 2, head + high, text=self._problem, anchor="n", width=width - 2 * pad, font=plain,
                             fill=view.ink(palette, "danger"), tags="problem")
        elif not self._pivot.count:
            view.create_text(labels + pad, head + high + high // 2, text="No rows", anchor="w", font=plain, fill=muted, tags="empty")
        elif not self._values:
            view.create_text(labels + pad, head + high // 2, text="Add a field to Values", anchor="w", font=plain, fill=muted, tags="empty")

    def _heading_box(self, left: int, top: int, right: int, bottom: int, palette: dict[str, str]) -> None:
        view = self.view
        if view.classic:
            press.classic_button(view, left, top, right, bottom, palette, corners="none", tags="heading")
        else:
            view.create_rectangle(left, top, right, bottom, fill=palette["surface_alt"], width=0, tags="heading")
            view.create_line(left, bottom - 1, right, bottom - 1, fill=palette["border"], tags="rule")
            view.create_line(right - 1, top, right - 1, bottom, fill=palette["border"], tags="rule")

    def _paint_headings(self, columns: list[tuple[int, int, int]], palette: dict[str, str], labels: int, width: int, end: int) -> None:
        view, high = self.view, self._row_h
        bold, pad = view.font(weight="bold"), self._scale(10)
        ink = view.ink(palette, "text")
        sorted_column, descending = self.sorted_by
        arrow = "down" if descending else "up"
        shown = [self._cols[column] for column, _, _ in columns]
        levels = len(self._head) if self._cols else 1
        groups = len(self._pivot.column_fields)
        for level in range(levels):
            top = level * high
            last = level == levels - 1
            start = 0
            while start < len(columns):
                stop = start + 1
                while stop < len(columns) and not last and level < groups and pivot_data.same_group(shown, level, stop):
                    stop += 1
                left, right = columns[start][1], columns[stop - 1][2]
                left = max(left, labels)
                self._heading_box(left, top, right, top + high, palette)
                text = self._head[level][columns[start][0]] if self._cols else ""
                marked = last and columns[start][0] == sorted_column
                room = right - left - 2 * pad - (self._scale(14) if marked else 0)
                if text and room > 0:
                    view.create_text(right - pad if last else left + pad, top + high // 2, text=self._cuts.cut(text, room),
                                     anchor="e" if last else "w", font=bold, fill=ink, tags="column-heading")
                if marked:
                    view.chevron(left + pad, top + high // 2, ink, arrow, 4)
                start = stop
        if end < width:
            self._heading_box(max(labels, end), 0, width, levels * high, palette)
        self._heading_box(0, 0, labels, levels * high, palette)
        names = " / ".join(self._data.column(field).heading for field in self._rows)
        marked = sorted_column is None and bool(self._rows)
        view.create_text(pad, levels * high - high // 2, text=self._cuts.cut(names, max(1, labels - 2 * pad - self._scale(14))),
                         anchor="w", font=bold, fill=ink, tags="corner")
        if marked:
            view.chevron(labels - pad - self._scale(4), levels * high - high // 2, ink, arrow, 4)

    def _selected_lines(self) -> range:
        low, high = sorted((self._anchor[0], self._cursor[0]))
        return range(low, high + 1)

    def _selected_columns(self) -> range:
        low, high = sorted((self._anchor[1], self._cursor[1]))
        return range(low, high + 1)

    def _paint_cursor(self, palette: dict[str, str]) -> None:
        box = self.cell_box(*self._cursor)
        if box is None:
            return
        left, top, right, bottom = box
        colour = look.style_colour(self, "focus", palette["accent"])
        thick = look.focus_width(self)
        self.view.create_rectangle(left + thick // 2, top + thick // 2, right - 1 - thick // 2, bottom - 1 - thick // 2,
                                   outline=colour, width=thick, tags="cursor")
        if paint.shape_of(self).contrast:
            self.view.create_rectangle(left + thick, top + thick, right - 1 - thick, bottom - 1 - thick,
                                       outline=palette["accent_text"], width=1, tags="cursor")

    # -- the mouse and the keys --------------------------------------------------------------------------

    @property
    def cursor(self) -> tuple[int, int]:
        """The line and column of the cell the keys act on (-1: the headings, or the names)."""
        return self._cursor

    @property
    def selection(self) -> tuple[int, int, int, int]:
        """The selected block: top line, left column, bottom line, right column."""
        lines, columns = self._selected_lines(), self._selected_columns()
        return lines[0], columns[0], lines[-1], columns[-1]

    def select(self, line: int, column: int = -1, extend: bool = False) -> None:
        """Move to a cell and scroll to it; with ``extend`` select the block from where the selection began."""
        self._cursor = self._clamp((line, column))
        if not extend:
            self._anchor = self._cursor
        self.see(*self._cursor)

    def drill(self, line: int, column: int) -> None:
        """Call ``on_drill`` with the rows of the data behind a cell, as a double click on it does."""
        rows = self.source_rows(line, column)
        if rows and self.on_drill is not None:
            self.on_drill(rows)

    def _press(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        found = self.cell_at(event.x, event.y)
        if found is None:
            return
        line, column = found
        extend = bool(isinstance(event.state, int) and event.state & 0x1)
        if line < 0:
            self._cursor = self._anchor = (-1, column)
            self._sort_click(column)
            return
        if self._on_arrow(line, column, event.x):
            self.select(line, -1)
            self.fold(line)
            return
        self.select(line, column, extend)

    def _on_arrow(self, line: int, column: int, x: int) -> bool:
        """Whether a place in the names is on the arrow that folds a group."""
        if column >= 0 or line < 0 or not self._lines[line].kids or self._lines[line].parent is None:
            return False
        start = self._scale(10) + max(0, self._lines[line].depth - 1) * self._scale(16)
        return start - self._scale(4) <= x < start + self._scale(16)

    def _dragged(self, event: tk.Event) -> None:
        found = self.cell_at(event.x, event.y)
        if self.enabled and found is not None and found[0] >= 0 and self._cursor[0] >= 0:
            self.select(*found, extend=True)

    def _double(self, event: tk.Event) -> None:
        found = self.cell_at(event.x, event.y)
        if not self.enabled or found is None:
            return
        line, column = found
        if line < 0 or self._on_arrow(line, column, event.x):
            self._press(event)  # two quick clicks on a heading or an arrow are two clicks
        elif column < 0:
            self.fold(line)
        else:
            self.drill(line, column)

    def _wheel(self, event: tk.Event) -> str | None:
        way = -1 if event.num == 4 or event.delta > 0 else 1
        before = self._top
        self._top += way * 3
        self._hold()
        if self._top == before:
            return None  # a page around the table may scroll
        self._redraw()
        return "break"

    def _hwheel(self, event: tk.Event) -> str:
        way = -1 if event.delta > 0 else 1
        self._left += way * self._scale(60)
        self._redraw()
        return "break"

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        key = event.keysym
        state = event.state if isinstance(event.state, int) else 0
        shift, control = bool(state & 0x1), bool(state & 0x4)
        line, column = self._cursor
        last, final = len(self._lines) - 1, len(self._cols) - 1
        if control and key.lower() == "c":
            self.copy()
            return "break"
        if control and key.lower() == "a":
            self._anchor, self._cursor = (0, -1), (last, final)
            self._redraw()
            return "break"
        node = self._lines[line] if line >= 0 else None
        group = node is not None and bool(node.kids) and node.parent is not None
        if key in ("Return", "KP_Enter", "space"):
            if line < 0:
                self._sort_click(column)
            elif column < 0:
                self.fold(line)
            else:
                self.drill(line, column)
            return "break"
        if column < 0 and line >= 0 and not shift and key in ("Left", "Right", "plus", "minus", "KP_Add", "KP_Subtract"):
            opened = group and node.path not in self._folded  # type: ignore[union-attr]
            if key in ("Left", "minus", "KP_Subtract"):
                if opened:
                    self.fold(line, True)
                elif node is not None and node.parent is not None and node.parent.parent is not None:
                    self.select(self._lines.index(node.parent), -1)
                return "break"
            if group and not opened:
                self.fold(line, False)
                return "break"
            if key != "Right":
                return "break"
        page = self._rows_fit()
        moves = {"Up": (line - 1, column), "Down": (line + 1, column), "Left": (line, column - 1), "Right": (line, column + 1),
                 "Prior": (line - page, column), "Next": (line + page, column), "Home": (line, -1), "End": (line, final)}
        if control:
            moves.update({"Home": (0, -1), "End": (last, final), "Up": (0, column), "Down": (last, column), "Left": (line, -1), "Right": (line, final)})
        if key not in moves:
            return None
        to_line, to_column = moves[key]
        if key in ("Prior", "Next"):
            to_line = max(0, min(to_line, last))
        if shift:
            to_line = max(0, to_line)
        self.select(to_line, to_column, shift and line >= 0)
        return "break"

    def _gone(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self._stale is not None:
            look.cancel_later(self, self._stale)
            self._stale = None
        self._chooser = None


__all__ = ["AREAS", "PivotTable", "Value"]
