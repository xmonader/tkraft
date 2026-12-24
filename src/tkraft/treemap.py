"""TreeMap: nested items as rectangles whose areas are their values. Standard library only.

    disk = [{"name": "src", "children": [{"name": "ctl.py", "value": 12}, {"name": "look.py", "value": 26}]},
            {"name": "README", "value": 8, "colour_key": "text"}]
    view = TreeMap(parent, disk, title="Project", on_change=print)
    view.zoom_to(("src",))

An item has a ``name`` and either a ``value`` (a leaf) or ``children`` (a group, worth the sum of them), and may have a
``colour_key``: items with the same key have the same colour, and an item without one takes the key of its group.
Names are unique among siblings. A value that is negative, infinite or not a number is refused. A value of zero, or a
group worth nothing, is left out of the map and cannot be chosen.

An item is told by its path, the tuple of names from the top: ``("src", "ctl.py")``. ``value`` is the path of the
chosen item (``()`` for none) and ``zoom`` the path of the group that fills the map (``()`` for everything).
``<<Changed>>`` follows a change of the choice, ``<<Zoomed>>`` a change of the zoom and ``<<Hover>>`` a change of the
item under the pointer. ``variable`` holds the chosen path as names joined by ``/``, with ``\\/`` for a slash in a
name; text that names no item is ignored.

Click chooses. Double click or Enter zooms into the chosen group (or the group of the chosen item), one click on the
trail above or Backspace goes back. The arrow keys move to the neighbouring rectangle, Home and End to the first and
the last. ``layout`` is the squarified layout on its own, without a window.
"""

from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from . import ctl as ctl
from . import look as look
from . import paint as paint
from . import search as search
from . import theme as theme_api
from . import tooltip as tooltip
from .chart_scale import shown

MAX_DEPTH = 64
KEYS = ("name", "value", "children", "colour_key")
SIDES = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}

PathNames = tuple[str, ...]
Box = tuple[int, int, int, int]  # left, top, right, bottom


@dataclass(frozen=True)
class Item:
    """A leaf with a ``value``, or a group with ``children`` whose ``value`` is their sum."""

    name: str
    value: float | None = None
    children: tuple[Item, ...] = ()
    colour_key: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str):
            raise TypeError(f"name must be text, not {self.name!r}")
        if not self.name:
            raise ValueError("name must not be empty")
        if self.colour_key is not None and not isinstance(self.colour_key, str):
            raise TypeError(f"colour_key must be text or None, not {self.colour_key!r}")
        children = tuple(self.children)
        value = self.value
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise TypeError(f"value of {self.name!r} must be a number, not {value!r}")
            if not 0 <= value < math.inf:
                raise ValueError(f"value of {self.name!r} must be a finite number of zero or more, not {value!r}")
            try:
                value = float(value)
            except OverflowError:  # an int beyond the range of a float
                raise ValueError(f"value of {self.name!r} must be a finite number: this one is too large") from None
        if children:
            total = _total(children)
            if value is not None and not math.isclose(value, total):
                raise ValueError(f"value of the group {self.name!r} must be the sum of its children ({total}) or left out, not {value}")
            value = total
        object.__setattr__(self, "children", children)
        object.__setattr__(self, "value", float(value or 0))
        object.__setattr__(self, "_levels", 1 + max((child._levels for child in children), default=0))  # type: ignore[attr-defined]


def _total(siblings: Sequence[Item]) -> float:
    """The sum of the values of ``siblings``, which must be items with different names."""
    names: set[str] = set()
    for item in siblings:
        if not isinstance(item, Item):
            raise TypeError(f"item must be an Item, not {item!r}")
        if item.name in names:
            raise ValueError(f"the name {item.name!r} is used twice among siblings")
        names.add(item.name)
    total = sum(item.value or 0.0 for item in siblings)
    if not math.isfinite(total):
        raise ValueError("the values are too large to add up")
    return total


def _item(data: Any, depth: int) -> Item:
    made = isinstance(data, Item)
    if not made and not isinstance(data, Mapping):
        raise TypeError(f"each item must be a mapping or an Item, not {data!r}")
    if depth + (data._levels - 1 if made else 0) > MAX_DEPTH:  # an Item brings the levels below it
        raise ValueError(f"items are nested too deep (more than {MAX_DEPTH} levels)")
    if made:
        return data
    unknown = [key for key in data if key not in KEYS]
    if unknown:
        raise ValueError(f"an item has no {unknown[0]!r}: it takes {', '.join(KEYS)}")
    if "name" not in data:
        raise ValueError(f"an item needs a name: {dict(data)!r}")
    if data.get("value") is None and "children" not in data:
        raise ValueError(f"the item {data['name']!r} needs a value or children")
    children = data.get("children", ())
    if isinstance(children, (str, bytes, Mapping)) or not isinstance(children, Iterable):
        raise TypeError(f"children must be a list of items, not {children!r}")
    return Item(data["name"], data.get("value"), tuple(_item(child, depth + 1) for child in children), data.get("colour_key"))


def items(data: Iterable[Any]) -> tuple[Item, ...]:
    """``data`` (mappings or ``Item``) as a checked tuple of items."""
    if isinstance(data, (str, bytes, Mapping)) or not isinstance(data, Iterable):
        raise TypeError(f"items must be a list of items, not {data!r}")
    made = tuple(_item(entry, 1) for entry in data)
    _total(made)
    return made


@dataclass(frozen=True)
class Rect:
    """Where ``item`` goes; ``index`` is its place in the list that was laid out."""

    index: int
    item: Item
    x: float
    y: float
    width: float
    height: float


def _worst(total: float, largest: float, smallest: float, side: float) -> float:
    """The longest side ratio in a row of areas that add up to ``total`` along ``side``."""
    ratio = side / total
    square = ratio * ratio
    return max(square * largest, 1 / (square * smallest) if square * smallest > 0 else math.inf)


def layout(data: Iterable[Any], width: float, height: float) -> list[Rect]:
    """The squarified tree map of one level of items in a box of ``width`` by ``height`` at (0, 0).

    The areas are proportional to the values and the rectangles fill the box without overlapping. They come largest
    first, equal values in the order given. An item worth zero (or so little that its area rounds to zero) is left out.
    """
    for name, size in (("width", width), ("height", height)):
        if isinstance(size, bool) or not isinstance(size, (int, float)):
            raise TypeError(f"{name} must be a number, not {size!r}")
        if not 0 <= size < math.inf:
            raise ValueError(f"{name} must be a finite number of zero or more, not {size!r}")
    entries = items(data)
    total = sum(item.value for item in entries)  # type: ignore[misc]
    if total <= 0 or width <= 0 or height <= 0:
        return []
    scaled = ((index, item, item.value / total * width * height) for index, item in enumerate(entries))  # type: ignore[operator]
    todo = sorted((entry for entry in scaled if entry[2] > 0), key=lambda entry: (-entry[2], entry[0]))
    result: list[Rect] = []
    left, top, right, bottom = 0.0, 0.0, float(width), float(height)
    start = 0
    while start < len(todo):
        wide, high = right - left, bottom - top
        side = min(wide, high)
        row_total, end = todo[start][2], start + 1
        if side > 0:
            worst = _worst(row_total, todo[start][2], todo[start][2], side)
            while end < len(todo):
                joined = row_total + todo[end][2]
                trial = _worst(joined, todo[start][2], todo[end][2], side)
                if trial > worst:
                    break
                worst, row_total, end = trial, joined, end + 1
        else:  # rounding used up the box: what is left shares its edge
            row_total, end = sum(entry[2] for entry in todo[start:]), len(todo)
        column = wide >= high  # a column of tiles on the left, else a row of tiles along the top
        along, across = (high, wide) if column else (wide, high)
        # The last row takes the rest, so that no gap is left by rounding.
        thick = across if end == len(todo) or along <= 0 else min(across, row_total / along)
        done = 0.0
        low = top if column else left
        for index, item, area in todo[start:end]:
            done += area
            next_low = (top if column else left) + along * min(1.0, done / row_total)
            if column:
                result.append(Rect(index, item, left, low, thick, next_low - low))
            else:
                result.append(Rect(index, item, low, top, next_low - low, thick))
            low = next_low
        if column:
            left = min(right, left + thick)
        else:
            top = min(bottom, top + thick)
        start = end
    return result


def _readable(widget: tk.Misc, palette: dict[str, str], fill: str) -> str:
    """A text colour with a contrast of at least 4.5 to 1 on ``fill``: the palette's if one does, else black or white."""
    for role in ("text", "surface"):
        ink = look.blend(widget, palette[role], palette[role], 0)
        if theme_api.contrast_ratio(fill, ink) >= 4.5:
            return ink
    return max(("#000000", "#ffffff"), key=lambda ink: theme_api.contrast_ratio(fill, ink))  # one of the two always does


def tile_colours(widget: tk.Misc, palette: dict[str, str]) -> list[tuple[str, str]]:
    """The fill and the text colour of the tiles, one pair for each colour key in turn.

    A classic style takes solid colours of the palette and leaves out those that mark a chosen tile. The modern style
    tints the surface with a few hues."""
    def solid(colour: str) -> str:
        return look.blend(widget, colour, colour, 0)

    if paint.shape_of(widget).classic:
        taken = {solid(look.chosen(widget, palette, focused)[0]) for focused in (True, False)} | {solid(palette["surface"])}
        roles = ("success", "danger", "warning", "accent_hover", "text_muted", "accent", "surface_alt", "window")
        fills = [fill for fill in dict.fromkeys(solid(palette[role]) for role in roles) if fill not in taken]
    else:
        accent, success, danger = palette["accent"], palette["success"], palette["danger"]
        hues = (accent, success, palette["warning"], danger, look.blend(widget, accent, danger, 0.5),
                look.blend(widget, accent, success, 0.5), palette["text_muted"])
        red, green, blue = paint.rgb(widget, palette["surface"])
        amount = 0.45 if 0.299 * red + 0.587 * green + 0.114 * blue < 128 else 0.28
        fills = [look.blend(widget, palette["surface"], hue, amount) for hue in hues]
    return [(fill, _readable(widget, palette, fill)) for fill in fills]


def _join(path: PathNames) -> str:
    return "/".join(name.replace("\\", "\\\\").replace("/", "\\/") for name in path)


def _split(text: str) -> PathNames:
    names, current, escaped = [], "", False
    for char in text:
        if escaped:
            current, escaped = current + char, False
        elif char == "\\":
            escaped = True
        elif char == "/":
            names.append(current)
            current = ""
        else:
            current += char
    return (*names, current) if text else ()


@dataclass
class _Tile:
    """An item as it is drawn: all of its area, the part that picks it, and the colour of that part."""

    path: PathNames
    area: Box
    pick: Box
    fill: str = ""


def _neighbour(tiles: Sequence[_Tile], here: _Tile, across: int, down: int) -> _Tile | None:
    """The closest tile beyond the side of ``here`` that the arrow points at, one beside it before one at a slant."""
    axis, other, way = (0, 1, across) if across else (1, 0, down)

    def rank(tile: _Tile) -> tuple[bool, float, float] | None:
        a, b = tile.pick, here.pick
        gap = a[axis] - b[axis + 2] if way > 0 else b[axis] - a[axis + 2]
        if tile is here or gap < -1:
            return None
        overlap = min(a[other + 2], b[other + 2]) - max(a[other], b[other])
        offset = abs(a[other] + a[other + 2] - b[other] - b[other + 2]) / 2
        return (False, gap, offset) if overlap > 0 else (True, gap + 2 * offset, offset)

    ranked = [(found, number) for number, tile in enumerate(tiles) if (found := rank(tile)) is not None]
    return tiles[min(ranked)[1]] if ranked else None


class _Trail(search.Breadcrumb):
    """The breadcrumb of the map. It is left out of the Tab order: Backspace does its work from the keyboard."""

    focusable = False


class TreeMap(ctl.Control):
    """A tree map of nested items with a breadcrumb above it. See the module text.

    ``depth`` is how many levels are shown inside one another, ``title`` names the top level in the trail and
    ``format(value)`` writes a value. ``on_change(path)`` runs when the choice changes, ``on_zoom(path)`` when the zoom
    does."""

    default_size = (380, 265)

    def __init__(self, master: tk.Misc, items: Iterable[Any] = (), title: str = "All", depth: int = 2,
                 format: Callable[[float], str] | None = None, variable: tk.StringVar | None = None,
                 on_change: Callable[[PathNames], Any] | None = None, on_zoom: Callable[[PathNames], Any] | None = None,
                 state: str = "normal", **options: Any) -> None:
        if not isinstance(title, str) or not title:
            raise ValueError(f"title must be a text that is not empty, not {title!r}")
        if format is not None and not callable(format):
            raise TypeError(f"format must be a function, not {format!r}")
        if variable is not None and not isinstance(variable, tk.StringVar):
            raise ValueError(f"variable must be a StringVar, not {variable!r}")
        self.title = title
        self._depth = ctl.whole(depth, "depth", 1, 8)
        self.format = format or shown
        self.on_zoom: Callable[[PathNames], Any] | None = None  # set last: reading the variable tells nobody
        self._variable = variable
        self._chosen: PathNames = ()
        self._zoom: PathNames = ()
        self._hovered: PathNames | None = None
        self._reveal: bool | None = None  # a chosen item waits to be brought into view; the flag says to call on_zoom
        self._built = False
        self._tiles: dict[PathNames, _Tile] = {}
        self._backs: dict[int, str] = {}
        self._colour_of: dict[PathNames, int] = {}
        self._items = _checked(items)
        self._colour()
        super().__init__(master, state=state, **options)
        self.trail = _Trail(self, [title], state=state)
        self.trail.on_select = self._trail_chosen
        self.trail.listen("<ButtonRelease-1>", lambda _event: self._keep_keys())  # the keyboard stays with the map
        self.trail.place(x=0, y=0, relwidth=1, height=self.px(28))
        self.tip = tooltip.Tooltip(self, lambda: self.describe(self._hovered) if self._hovered else "", area=self._hover_area)
        self.listen("<Button-1>", self._clicked)
        self.listen("<Double-Button-1>", self._doubled)
        self.listen("<Motion>", self._motion)
        self.listen("<Leave>", lambda _event: self._point(None))
        for name in SIDES:
            self.listen(f"<KeyPress-{name}>", self._arrow)
        for name in ("Home", "End"):
            self.listen(f"<KeyPress-{name}>", self._to_end)
        for sequence in ("<Return>", "<KP_Enter>"):
            self.listen(sequence, self._enter)
        self.listen("<BackSpace>", self._back)
        if variable is not None:
            self._from_variable()
            look.trace(self, variable, self._from_variable)
        self.on_change, self.on_zoom = on_change, on_zoom
        self._built = True

    # -- the items ---------------------------------------------------------------------------------

    @property
    def items(self) -> tuple[Item, ...]:
        return self._items

    @items.setter
    def items(self, data: Iterable[Any]) -> None:
        """New items. The zoom goes up as far as it has to and the choice is kept if the item is still there."""
        self._items = _checked(data)
        self._colour()
        self._point(None)
        if not look.alive(self):  # a handler of <<Hover>> closed it
            return
        zoom = self._zoom
        while zoom and not self._is_group(zoom):
            zoom = zoom[:-1]
        self._set_zoom(zoom)
        if look.alive(self) and self._chosen and not self._shows(self._chosen):
            self._choose(())
        if not look.alive(self):
            return
        if self._variable is not None and not self._chosen:
            self._from_variable()  # it may name an item that has only now arrived
        self.invalidate()

    def _colour(self) -> None:
        """The number of the colour of every item, from its key or the key of its group."""
        order: dict[Any, int] = {}
        self._colour_of = {}

        def walk(siblings: tuple[Item, ...], path: PathNames, inherited: Any) -> None:
            for number, item in enumerate(siblings):
                token = item.colour_key if item.colour_key is not None else inherited if inherited is not None else number
                here = (*path, item.name)
                self._colour_of[here] = order.setdefault(token, len(order))
                walk(item.children, here, token)

        walk(self._items, (), None)

    def _find(self, path: PathNames) -> Item | None:
        siblings, found = self._items, None
        for name in path:
            found = next((item for item in siblings if item.name == name), None)
            if found is None:
                return None
            siblings = found.children
        return found

    def _shows(self, path: PathNames) -> bool:
        """Whether ``path`` names an item that is worth something."""
        item = self._find(path)
        return item is not None and bool(item.value)

    def _is_group(self, path: PathNames) -> bool:
        item = self._find(path)
        return item is not None and bool(item.children) and bool(item.value)

    def describe(self, path: Sequence[str]) -> str:
        """The path, the value and the share of the group around it, as the tool tip shows them."""
        path = tuple(path)
        item = self._find(path)
        if item is None:
            return ""
        around = self._find(path[:-1])
        total = around.value if around is not None else sum(entry.value for entry in self._items)  # type: ignore[misc]
        share = 100 * item.value / total if total else 0.0  # type: ignore[operator]
        names = " \u203a ".join(path)
        return f"{names}: {self.format(item.value)} ({share:.1f}% of {path[-2] if len(path) > 1 else self.title})"  # type: ignore[arg-type]

    # -- the choice and the zoom -------------------------------------------------------------------

    @property
    def variable(self) -> tk.StringVar | None:
        return self._variable

    @property
    def value(self) -> PathNames:
        return self._chosen

    @value.setter
    def value(self, path: Sequence[str]) -> None:
        """Choose an item (``()`` for none). The zoom follows if the item would not be shown: below the levels of
        ``depth``, or inside a group too small to open."""
        path = self._checked_path(path, "value")
        if path and self._find(path) is None:
            raise ValueError(f"value {path!r} names nothing in the items")
        if path and not self._shows(path):
            raise ValueError(f"value {path!r} is empty (worth zero), so it has no place in the map")
        if path:
            self._zoom_within_depth(path)
            if not look.alive(self):
                return
        self._choose(path)
        if path and look.alive(self):
            self._reveal = self._built
            self._show_chosen()

    def _zoom_within_depth(self, path: PathNames) -> None:
        """Zoom out or in until ``path`` is below the zoom by no more than ``depth`` levels."""
        zoom = self._zoom
        while zoom and (path[: len(zoom)] != zoom or len(path) <= len(zoom)):
            zoom = zoom[:-1]
        if len(path) - len(zoom) > self._depth:
            zoom = path[: -self._depth]
        self._set_zoom(zoom)

    def _show_chosen(self) -> None:
        """Zoom to the group of the chosen item if the map has no room to draw it where it is."""
        tell, path = self._reveal, self._chosen
        if tell is None or self.winfo_width() < 4 or self.winfo_height() < 4:
            return  # nothing waits, or the map has no size yet: the first drawing at its size comes back here
        self._reveal = None
        self._current()
        if self._tiles and path and path not in self._tiles and len(path) - 1 > len(self._zoom):
            self._set_zoom(path[:-1], tell)
            if look.alive(self):
                self._current()

    @staticmethod
    def _checked_path(path: Any, name: str) -> PathNames:
        if isinstance(path, (str, bytes)) or not isinstance(path, Iterable):
            raise TypeError(f"{name} must be a sequence of names, not {path!r}")
        return tuple(path)

    @property
    def zoom(self) -> PathNames:
        return self._zoom

    def zoom_to(self, path: Sequence[str]) -> None:
        """Fill the map with a group (``()`` for everything)."""
        path = self._checked_path(path, "zoom")
        if path and not self._is_group(path):
            raise ValueError(f"zoom must name a group that is worth something, not {path!r}")
        self._set_zoom(path)
        if not look.alive(self):
            return
        chosen = self._chosen
        if chosen and not (chosen[: len(path)] == path and 0 < len(chosen) - len(path) <= self._depth):
            self._choose(())

    def zoom_out(self) -> None:
        """One level up; the group that is left becomes the chosen item."""
        if self._zoom:
            self._up_to(len(self._zoom) - 1)

    def _up_to(self, levels: int) -> None:
        if levels >= len(self._zoom):
            return
        left, target = self._zoom[: levels + 1], self._zoom[:levels]
        self.zoom_to(target)
        # on_zoom may have closed the map, zoomed elsewhere or replaced the items
        if look.alive(self) and self._zoom == target and self._shows(left):
            self._choose(left)

    def _set_zoom(self, path: PathNames, tell: bool = True) -> None:
        """Make ``path`` the zoom. A handler may close the map meanwhile, so callers look before they go on."""
        changed = path != self._zoom
        self._zoom = path
        if hasattr(self, "trail"):
            self.trail.path = [self.title, *path]
        if changed:
            self._point(None)
            if not look.alive(self):
                return
            self.invalidate()
            if not tell:  # the item was named before the map was built
                return
            self.event_generate("<<Zoomed>>")
            if look.alive(self) and self.on_zoom is not None:
                self.on_zoom(path)

    def _choose(self, path: PathNames) -> None:
        if path == self._chosen:
            return
        self._chosen = path
        self.invalidate()
        if self._variable is not None:
            self._variable.set(_join(path))
            if not look.alive(self):  # a trace on the variable closed it
                return
        self.event_generate("<<Changed>>")
        self._changed()

    def _from_variable(self) -> None:
        assert self._variable is not None
        path = _split(self._variable.get())
        if path != self._chosen and (not path or self._shows(path)):
            self.value = path

    @property
    def depth(self) -> int:
        return self._depth

    @depth.setter
    def depth(self, depth: int) -> None:
        self._depth = ctl.whole(depth, "depth", 1, 8)
        self.invalidate()
        if self._chosen:
            self._zoom_within_depth(self._chosen)
            if look.alive(self):
                self._reveal = True
                self._show_chosen()

    # -- the pointer and the keys ------------------------------------------------------------------

    @property
    def hovered(self) -> PathNames | None:
        return self._hovered

    @property
    def status(self) -> str:
        """A line about the item under the pointer, else about the chosen one; for a status bar."""
        path = self._hovered or self._chosen
        return self.describe(path) if path else ""

    def area_of(self, path: Sequence[str], whole: bool = False) -> tuple[int, int, int, int] | None:
        """``(x, y, width, height)`` of the part that picks an item (the heading of an open group, or all of it with
        ``whole``), or None while the item is not drawn."""
        self._current()
        tile = self._tiles.get(tuple(path))
        if tile is None:
            return None
        left, top, right, bottom = tile.area if whole else tile.pick
        return left, top, right - left, bottom - top

    def fill_of(self, path: Sequence[str]) -> str:
        """The colour the tile or the heading of a drawn item has."""
        self._current()
        return self._tiles[tuple(path)].fill

    def label_back(self, label: int) -> str:
        """The colour behind a text of the canvas tagged ``label``."""
        return self._backs[label]

    def _current(self) -> None:
        """Draw now if a redraw is waiting, so that the keys and the pointer meet what will be seen."""
        if self._job is not None:
            look.cancel_later(self, self._job)
            self.redraw()

    def _at(self, x: float, y: float) -> PathNames | None:
        self._current()
        for tile in reversed(self._tiles.values()):  # what lies inside is drawn later
            left, top, right, bottom = tile.area
            if left <= x < right and top <= y < bottom:
                return tile.path
        return None

    def _clicked(self, event: tk.Event) -> None:
        path = self._at(event.x, event.y) if self.enabled else None
        if path is not None:
            self._choose(path)

    def _doubled(self, event: tk.Event) -> None:
        path = self._at(event.x, event.y) if self.enabled else None
        if path is not None:
            self._choose(path)
            if look.alive(self):
                self._open(path)

    def _open(self, path: PathNames) -> None:
        """Zoom into the group at ``path``, or into the group a leaf there belongs to."""
        target = path if self._is_group(path) else path[:-1]
        if len(target) > len(self._zoom):
            self.zoom_to(target)

    def _motion(self, event: tk.Event) -> None:
        self._point(self._at(event.x, event.y) if self.enabled else None)

    def _point(self, path: PathNames | None) -> None:
        if path == self._hovered:
            return
        self._hovered = path
        if not hasattr(self, "tip"):
            return
        if path is None:
            self.tip.hide()
        else:
            self.tip.restart()
        self._outline_hover()
        self.event_generate("<<Hover>>")

    def _hover_area(self) -> tuple[int, int, int, int]:
        area = self.area_of(self._hovered) if self._hovered else None
        return area or (0, 0, self.winfo_width(), self.winfo_height())

    def _arrow(self, event: tk.Event) -> str:
        if self.enabled:
            self._current()
            tiles = list(self._tiles.values())
            here = self._tiles.get(self._chosen)
            found = _neighbour(tiles, here, *SIDES[event.keysym]) if here else tiles[0] if tiles else None
            if found is not None:
                self._choose(found.path)
        return "break"

    def _to_end(self, event: tk.Event) -> str:
        if self.enabled:
            self._current()
            if self._tiles:
                self._choose(list(self._tiles)[0 if event.keysym == "Home" else -1])
        return "break"

    def _enter(self, _event: tk.Event) -> str:
        if self.enabled and self._chosen:
            self._open(self._chosen)
        return "break"

    def _back(self, _event: tk.Event) -> str:
        if self.enabled:
            self.zoom_out()
        return "break"

    def _keep_keys(self) -> None:
        if look.alive(self) and self.enabled:  # the click on the trail may have closed the map
            self.focus_set()

    def _trail_chosen(self, index: int, _path: list[str]) -> None:
        self._up_to(index)

    def _apply_enabled(self) -> None:
        self.trail.configure(state=self.state)
        if not self.enabled:
            self._point(None)

    # -- drawing -----------------------------------------------------------------------------------

    def redraw(self) -> None:
        before = str(self.cget("background"))
        super().redraw()
        if not look.alive(self):
            return
        if str(self.cget("background")) != before:
            self.trail.invalidate()  # it takes its background from the map
        self._show_chosen()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self._tiles, self._backs = {}, {}
        classic = self.classic
        top, inset = self.px(28) + self.px(4), self.px(3)
        radius = 0 if classic else self.px(8)
        if height - top < 4:
            return
        self.round_rect(0, top, width, height, radius, palette["surface"], "" if classic else palette["border"], self.px(1),
                        relief="sunken")
        colours = tile_colours(self, palette)
        siblings = self._find(self._zoom).children if self._zoom else self._items  # type: ignore[union-attr]
        box = (inset, top + inset, width - inset, height - inset)
        self._draw_level(siblings, self._zoom, box, 1, palette, colours)
        self._outline_chosen(palette)
        self._outline_hover()
        self.ring(0, top, width, height, palette, radius)

    def _draw_level(self, siblings: tuple[Item, ...], path: PathNames, box: Box, level: int, palette: dict[str, str],
                    colours: list[tuple[str, str]]) -> None:
        left, top, right, bottom = box
        head = self.font(0.9, "bold").metrics("linespace") + self.px(4)
        for rect in layout(siblings, max(0, right - left), max(0, bottom - top)):
            x0, y0 = round(left + rect.x), round(top + rect.y)
            x1, y1 = round(left + rect.x + rect.width), round(top + rect.y + rect.height)
            if x1 - x0 < 1 or y1 - y0 < 1:
                continue
            item, here = rect.item, (*path, rect.item.name)
            is_open = bool(item.children) and level < self._depth and x1 - x0 >= self.px(48) and y1 - y0 >= head + self.px(24)
            tile = _Tile(here, (x0, y0, x1, y1), (x0, y0, x1, y0 + head) if is_open else (x0, y0, x1, y1))
            self._tiles[here] = tile
            colour = colours[self._colour_of[here] % len(colours)]
            tag = f"tile{len(self._tiles)}"
            if is_open:
                self._draw_heading(tile, item, colour, tag, palette)
                gap = self.px(2)
                self._draw_level(item.children, here, (x0 + gap, y0 + head, x1 - gap, y1 - gap), level + 1, palette, colours)
            else:
                self._draw_cell(tile, item, colour, tag, palette)

    def _paints(self, path: PathNames, fill: str, ink: str, palette: dict[str, str]) -> tuple[str, str]:
        """The colours of a tile as it is now: disabled, chosen in a classic style, or its own."""
        if not self.enabled:
            return palette["surface_alt"], palette["text_disabled"]
        if self.classic and path == self._chosen:
            return look.chosen(self, palette, self._focused)
        return fill, ink

    def _label(self, x: float, y: float, text: str, ink: str, back: str, tag: str, font: Any) -> None:
        item = self.create_text(x, y, text=text, anchor="nw", fill=ink, font=font, tags=("label", tag))
        self._backs[item] = back

    def _draw_heading(self, tile: _Tile, item: Item, colour: tuple[str, str], tag: str, palette: dict[str, str]) -> None:
        x0, y0, x1, y1 = tile.pick
        if self.classic:  # a raised strip of the window's grey, like the heading of a column
            fill = look.blend(self, palette["window"], palette["window"], 0)
            fill, ink = self._paints(tile.path, fill, _readable(self, palette, fill), palette)
            self.round_rect(x0, y0, x1, y1, 0, fill, tags=f"head {tag}", relief="raised")
        else:
            left, top, right, bottom = tile.area
            body = palette["surface_alt"] if not self.enabled else look.blend(self, palette["surface"], colour[0], 0.45)
            self.create_rectangle(left, top, right, bottom, fill=body, outline=palette["surface"], tags=("cell", "group", tag))
            fill = look.blend(self, colour[0], palette["text"], 0.08)
            fill, ink = self._paints(tile.path, fill, _readable(self, palette, fill), palette)
            self.create_rectangle(x0, y0, x1, y1, fill=fill, outline=palette["surface"], tags=("cell", "head", tag))
        tile.fill = fill
        font = self.font(0.9, "bold")
        room = x1 - x0 - 2 * self.px(4)
        text = ctl.fit_text(font, f"{item.name}  {self.format(item.value)}", room)  # type: ignore[arg-type]
        if text:
            self._label(x0 + self.px(4), y0 + self.px(2), text, ink, fill, tag, font)

    def _draw_cell(self, tile: _Tile, item: Item, colour: tuple[str, str], tag: str, palette: dict[str, str]) -> None:
        x0, y0, x1, y1 = tile.area
        fill, ink = self._paints(tile.path, *colour, palette)
        tile.fill = fill
        self.create_rectangle(x0, y0, x1, y1, fill=fill, outline=palette["surface"], tags=("cell", tag))
        font = self.font(0.9)
        pad, line = self.px(4), font.metrics("linespace")
        room, high = x1 - x0 - 2 * pad, y1 - y0 - 2 * self.px(2)
        name = ctl.fit_text(font, item.name, room) if high >= line else ""
        if not name:
            return
        self._label(x0 + pad, y0 + self.px(2), name, ink, fill, tag, font)
        amount = str(self.format(item.value))  # type: ignore[arg-type]
        if high >= 2 * line and font.measure(amount) <= room:  # a number that is cut would say something else
            self._label(x0 + pad, y0 + self.px(2) + line, amount, ink, fill, tag, font)

    def _outline_chosen(self, palette: dict[str, str]) -> None:
        tile = self._tiles.get(self._chosen)
        if tile is None or self.classic:  # a classic style fills the chosen tile
            return
        left, top, right, bottom = tile.area
        ink = palette["accent"] if self.enabled else palette["text_disabled"]
        self.create_rectangle(left + 1, top + 1, right - 1, bottom - 1, outline=ink, width=self.px(2), tags="chosen")

    def _outline_hover(self) -> None:
        """A thin line around the tile under the pointer; the classic styles light nothing up."""
        self.delete("hover")
        tile = self._tiles.get(self._hovered) if self._hovered else None
        if tile is None or self.classic or not self.enabled or self._hovered == self._chosen:
            return
        left, top, right, bottom = tile.area
        colour = look.colours(self, self._override)["accent_hover"]
        self.create_rectangle(left + 1, top + 1, right - 1, bottom - 1, outline=colour, width=self.px(1), tags="hover")


def _checked(data: Iterable[Any]) -> tuple[Item, ...]:
    """``items(data)``, for where the name ``items`` means the option of the same name."""
    return items(data)


__all__ = ["Item", "Rect", "TreeMap", "items", "layout", "tile_colours"]
