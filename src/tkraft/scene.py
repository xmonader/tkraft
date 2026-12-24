"""Scene and SceneView: graphic items that can be chosen, moved and resized on a surface that zooms. Standard library only.

    drawing = Scene()
    box = drawing.add(RectItem(40, 40, 160, 90, fill="accent_soft", outline="accent", data="order-17"))
    drawing.add(LineItem([(0, 0), (120, 60)], x=200, y=85, thickness=2))
    view = SceneView(parent, drawing, grid_step=20)     # moves snap to the grid; a second SceneView may show the same scene
    view.pack(fill="both", expand=True)
    view.on_select = lambda items: print(len(items), "chosen")
    view.on_move = lambda items: save(drawing.to_dict())
    view.fit()

The parts and what each of them owns:

* An ``Item`` owns its place, its look and ``data``, which belongs to the program. ``x`` and ``y`` are in scene units: at zoom 1
  one unit is one pixel. There are ``RectItem``, ``EllipseItem``, ``LineItem``, ``PolygonItem``, ``TextItem``, ``PictureItem``
  and ``GroupItem``, whose items have places relative to the group and which is chosen and moved as one. Items are not turned.
* A ``Scene`` owns the items, their order, what is chosen and the history of moves and resizes. It needs no window. A
  ``SpatialIndex`` finds the items at a place without looking at all of them.
* A ``SceneView`` owns a ``Camera`` (the zoom and the place in view) and what the mouse is doing. It draws only what is in
  view, and after a change only what changed. While the zoom changes edges are coarse; they become smooth when it rests.

An item with a higher ``order`` is above the others, and of two with the same order the one that was added last. ``visible``,
``movable`` and ``selectable`` are attributes; setting one shows at once. A colour is a name of the palette ("accent",
"text", ...), which follows the theme, a Tk colour, or "" for none. A Tk colour name the display does not know shows as text colour.

The mouse: a click chooses, Ctrl+click adds or takes away, Shift+click adds, and a drag over free space chooses what the band
touches. Dragging a chosen item moves everything chosen; Escape puts it back. The handles around a single chosen item resize
it, with Shift in proportion; a line of a few points has a handle on each point. The middle button, or Space and a drag, moves
the view. The wheel scrolls, with Shift sideways, and with Ctrl it zooms at the pointer. A double click opens an item.

The keys: arrows move what is chosen by one unit (Shift: ten; with a grid: whole steps of it) and otherwise the view, which
Ctrl+arrow always does. Ctrl+Shift+arrow resizes. Page Down and Page Up choose the next and the previous item (Shift adds it),
Home and End the lowest and the highest, Ctrl+A all and Escape none. Return opens. Plus and minus zoom, 0 is the actual size
and F fits everything in the view. Ctrl+Z undoes, Ctrl+Y and Ctrl+Shift+Z do it again.

What happened is told to every view of the scene, as a callback and as a virtual event of the view: ``on_select(items)`` and
<<SelectionChanged>>, ``on_move(items)`` and <<ItemsMoved>>, ``on_resize(item)`` and <<ItemResized>>. A drag tells once, at its
end; an undo tells as well. ``on_open(item)`` with <<ItemOpened>> and ``on_zoom(zoom)`` with <<Zoomed>> come from one view.
``Scene.move`` and ``Scene.resize`` are steps of the history; setting ``item.x``, adding and removing are not. A program that wants
those undone as well records them in ``scene.history``, an ``undo.UndoManager``.

An item of your own is a subclass of ``Item``, or of ``RectItem`` when it is a box that can be resized:

    class Pin(Item):
        kind = "pin"                                     # only needed for to_dict and from_dict

        def box(self) -> Box:                            # left, top, right, bottom around x, y; nothing may be drawn outside
            return -8, -20, 8, 0

        def paint(self, painter: Painter) -> None:       # in the same units; the painter knows the zoom and the colours
            painter.polygon([(-8, -20), (8, -20), (0, 0)], fill="danger")

        def hit(self, x: float, y: float, slack: float) -> bool:      # slack: a few pixels of the screen in scene units
            return abs(x) <= (-y) * 0.4 + slack and -20 <= y <= 0     # left out, the whole box answers

After changing an attribute of its own such an item calls ``self.update()``.
"""

from __future__ import annotations

import bisect
import contextlib
import copy
import io
import itertools
import json
import math
import os
import re
import sys
import threading
import time
import tkinter as tk
import weakref
from collections import OrderedDict, deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import icons as icons
from . import imageview as imageview
from . import imaging as imaging
from . import look as look
from . import paint as paint
from . import undo as undo_api
from .thread import Dispatcher

Point = tuple[float, float]
Box = tuple[float, float, float, float]  # left, top, right, bottom
SMALLEST, LARGEST = 0.01, 64.0  # zoom
STEP = 1.25  # of the wheel and the keys
LIMIT = 1e9  # places and sizes reach this far, so that no sum of them loses its fractions or ends as infinity
DEEPEST = 50  # groups in groups
BOX_HANDLES = ("nw", "n", "ne", "e", "se", "s", "sw", "w")
POINT_HANDLES = 12  # a line with more points has the handles of a box
MANY = 600  # items to draw anew from which on everything is drawn anew
SMOOTH_ITEMS = 400  # in view; with more of them every edge stays coarse
SMOOTH_PIXELS = 360_000  # of one shape
SMOOTH_LENGTH = 40_000  # pixels along the edge times its thickness
SMOOTH_SECONDS = 0.02  # for smooth edges in one redraw; what is left follows in the next one
SMOOTH_TRIES = 8
REST_MS = 180  # after the last change of the zoom the edges become smooth
SCROLL_MS = 30  # between two steps of a view that follows a drag over its edge
SLOWEST_SCROLL_MS = 1000  # the same on a display that takes long to draw
KEPT_IN_VIEW = 40  # design pixels of the content that no pan can push out of view
TALLEST_TEXT = 1000  # pixels; a larger font takes the display seconds to make
TILES = 64  # scaled pictures a view keeps
SHIFT, CONTROL = 0x1, 0x4


# -- geometry, without a window --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Camera:
    """Which part of a scene a view shows: ``left`` and ``top`` are the scene place at the corner of the view."""

    zoom: float = 1.0
    left: float = 0.0
    top: float = 0.0

    def to_scene(self, x: float, y: float) -> Point:
        return self.left + x / self.zoom, self.top + y / self.zoom

    def to_view(self, x: float, y: float) -> Point:
        return (x - self.left) * self.zoom, (y - self.top) * self.zoom

    def box_to_scene(self, box: Box) -> Box:
        return *self.to_scene(box[0], box[1]), *self.to_scene(box[2], box[3])

    def box_to_view(self, box: Box) -> Box:
        return *self.to_view(box[0], box[1]), *self.to_view(box[2], box[3])

    def zoomed(self, zoom: float, x: float, y: float) -> Camera:
        """Another zoom, with what is at the view place ``x``, ``y`` staying there."""
        across, down = self.to_scene(x, y)
        return Camera(zoom, across - x / zoom, down - y / zoom)

    def panned(self, across: float, down: float) -> Camera:
        """The view moved over the scene by so many pixels."""
        return Camera(self.zoom, self.left + across / self.zoom, self.top + down / self.zoom)

    @staticmethod
    def centred(zoom: float, x: float, y: float, width: float, height: float) -> Camera:
        """The scene place ``x``, ``y`` in the middle of a view of ``width`` x ``height`` pixels."""
        return Camera(zoom, x - width / zoom / 2, y - height / zoom / 2)

    @staticmethod
    def fitting(box: Box, width: float, height: float, margin: float = 0, largest: float = LARGEST) -> Camera:
        """``box`` in the middle of the view and as large as there is room for, but not above the zoom ``largest``."""
        across, down = box[2] - box[0], box[3] - box[1]
        room = max(1.0, width - 2 * margin), max(1.0, height - 2 * margin)
        zoom = min(largest, room[0] / across if across else largest, room[1] / down if down else largest)
        return Camera.centred(max(SMALLEST, zoom), (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, width, height)


def snapped(value: float, grid: float) -> float:
    """The multiple of ``grid`` nearest to ``value``; without a grid the value itself."""
    return math.floor(value / grid + 0.5) * grid if grid > 0 else value


def around(boxes: Iterable[Box]) -> Box | None:
    """The box around all ``boxes``, or None without any."""
    found = list(boxes)
    if not found:
        return None
    return min(b[0] for b in found), min(b[1] for b in found), max(b[2] for b in found), max(b[3] for b in found)


def meets(a: Box, b: Box) -> bool:
    """Whether two boxes share a place; an edge in common is enough."""
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def grown(box: Box, by: float) -> Box:
    return box[0] - by, box[1] - by, box[2] + by, box[3] + by


def shifted(box: Box, across: float, down: float) -> Box:
    return box[0] + across, box[1] + down, box[2] + across, box[3] + down


def stretched(box: Box, handle: str, across: float, down: float, keep: bool = False) -> Box:
    """``box`` after its ``handle`` (a name in ``BOX_HANDLES``) was pulled. A side stops one unit before the opposite one, or
    where it was when it is nearer already. ``keep`` keeps the proportions, when a corner is pulled."""
    width, height = box[2] - box[0], box[3] - box[1]
    wide = width + (across if "e" in handle else -across if "w" in handle else 0)
    high = height + (down if "s" in handle else -down if "n" in handle else 0)
    low = min(1.0, width), min(1.0, height)
    if keep and len(handle) == 2 and width and height:
        scale = max(wide / width, high / height, low[0] / width, low[1] / height)
        wide, high = width * scale, height * scale
    wide, high = min(LIMIT, max(low[0], wide)), min(LIMIT, max(low[1], high))
    left = box[2] - wide if "w" in handle else box[0]
    top = box[3] - high if "n" in handle else box[1]
    return left, top, left + wide, top + high


def segment_distance(x: float, y: float, a: Point, b: Point) -> float:
    """How far ``x``, ``y`` is from the straight line between two points."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    square = dx * dx + dy * dy
    t = max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / square)) if square else 0.0
    return math.hypot(x - a[0] - t * dx, y - a[1] - t * dy)


def segment_meets(a: Point, b: Point, box: Box) -> bool:
    """Whether the straight line between two points passes through ``box``."""
    first, last = 0.0, 1.0
    for start, end, low, high in ((a[0], b[0], box[0], box[2]), (a[1], b[1], box[1], box[3])):
        way = end - start
        if way == 0:
            if not low <= start <= high:
                return False
            continue
        near, far = sorted(((low - start) / way, (high - start) / way))
        first, last = max(first, near), min(last, far)
        if first > last:
            return False
    return True


def inside_polygon(x: float, y: float, points: Sequence[Point]) -> bool:
    """Even-odd, as Tk fills a polygon."""
    found = False
    for (x1, y1), (x2, y2) in zip(points, (*points[1:], points[0])):
        if (y1 <= y) != (y2 <= y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            found = not found
    return found


class SpatialIndex:
    """Finds the boxes that meet a box. Each one lies on a grid whose cells are at least its size, so it takes four cells
    at most; there is a grid for every power of two in use. That holds for a mix of dots and sheets, wherever they are."""

    def __init__(self) -> None:
        self._boxes: dict[Any, Box] = {}
        self._cells: dict[Any, tuple[int, int, int, int, int]] = {}  # level, first and last column, first and last row
        self._levels: dict[int, dict[tuple[int, int], set[Any]]] = {}
        self._around: Box | None = None  # everything; None when it has to be found again

    def __len__(self) -> int:
        return len(self._boxes)

    def __contains__(self, key: Any) -> bool:
        return key in self._boxes

    def put(self, key: Any, box: Box) -> None:
        """Add ``key``, or take it to another place."""
        old = self._boxes.get(key)
        if old == box:
            return
        level = max(4, math.frexp(max(box[2] - box[0], box[3] - box[1]))[1])
        size = 2.0 ** level
        place = (level, math.floor(box[0] / size), math.floor(box[2] / size), math.floor(box[1] / size), math.floor(box[3] / size))
        if old is not None:
            if self._cells[key] != place:
                self._take(key)
            self._shrink(old)
        if self._cells.get(key) != place:
            cells = self._levels.setdefault(level, {})
            for cell in itertools.product(range(place[1], place[2] + 1), range(place[3], place[4] + 1)):
                cells.setdefault(cell, set()).add(key)
            self._cells[key] = place
        self._boxes[key] = box
        if len(self._boxes) == 1:
            self._around = box
        elif self._around is not None:
            now = self._around
            self._around = min(now[0], box[0]), min(now[1], box[1]), max(now[2], box[2]), max(now[3], box[3])

    def remove(self, key: Any) -> None:
        """Forget ``key``; one that is not there is no error."""
        box = self._boxes.get(key)
        if box is not None:
            self._take(key)
            del self._boxes[key]
            self._shrink(box)

    def clear(self) -> None:
        self._boxes.clear()
        self._cells.clear()
        self._levels.clear()
        self._around = None

    def _take(self, key: Any) -> None:
        level, first, last, top, bottom = self._cells.pop(key)
        cells = self._levels[level]
        for cell in itertools.product(range(first, last + 1), range(top, bottom + 1)):
            cells[cell].discard(key)
            if not cells[cell]:
                del cells[cell]
        if not cells:
            del self._levels[level]

    def _shrink(self, box: Box) -> None:
        """A box left its place: what is around everything may be smaller now."""
        if self._around is not None and any(a == b for a, b in zip(box, self._around)):
            self._around = None

    def query(self, box: Box) -> list[Any]:
        """The keys whose boxes meet ``box``, in no particular order."""
        found: set[Any] = set()
        for level, cells in self._levels.items():
            size = 2.0 ** level
            first, last = math.floor(box[0] / size), math.floor(box[2] / size)
            top, bottom = math.floor(box[1] / size), math.floor(box[3] / size)
            if (last - first + 1) * (bottom - top + 1) > len(cells):  # fewer cells are in use than the box covers
                for (column, row), keys in cells.items():
                    if first <= column <= last and top <= row <= bottom:
                        found |= keys
            else:
                for cell in itertools.product(range(first, last + 1), range(top, bottom + 1)):
                    found |= cells.get(cell, frozenset())
        boxes = self._boxes
        return [key for key in found if meets(boxes[key], box)]

    @property
    def bounds(self) -> Box | None:
        """The box around everything, or None when it is empty."""
        if self._around is None:
            self._around = around(self._boxes.values())
        return self._around


# -- values that are checked when they are set --------------------------------------------------------------------

_COLOUR = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{9}|[0-9a-fA-F]{12})|[A-Za-z][A-Za-z ]*[0-9]{0,3}")


def _number(value: Any, name: str) -> float:
    try:
        found = ctl.number(value, name)
    except OverflowError:  # a whole number with hundreds of digits
        raise ValueError(f"{name} must be from {-LIMIT:g} to {LIMIT:g}") from None
    if abs(found) > LIMIT:
        raise ValueError(f"{name} must be from {-LIMIT:g} to {LIMIT:g}, not {value!r}")
    return found


def _length(value: Any, name: str) -> float:
    found = _number(value, name)
    if found < 0:
        raise ValueError(f"{name} must be 0 or more, not {value!r}")
    return found


def _above_zero(value: Any, name: str) -> float:
    found = _number(value, name)
    if found <= 0:
        raise ValueError(f"{name} must be above 0, not {value!r}")
    return found


def _flag(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be True or False, not {value!r}")
    return value


def _colour(value: Any, name: str) -> str:
    if not isinstance(value, str) or (value and value not in look.TOKENS and not _COLOUR.fullmatch(value)):
        raise ValueError(f"{name} must be a colour, a name of the palette or empty, not {value!r}")
    return value


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text, not {value!r}")
    try:
        value.encode()
    except UnicodeEncodeError:
        raise ValueError(f"{name} holds half a character") from None  # Tk can neither measure nor show it
    return value


def _points(least: int) -> Callable[[Any, str], tuple[Point, ...]]:
    def check(value: Any, name: str) -> tuple[Point, ...]:
        try:
            pairs = [tuple(pair) for pair in value]
        except TypeError:
            raise ValueError(f"{name} must be pairs of numbers, not {value!r}") from None
        if len(pairs) < least or any(len(pair) != 2 for pair in pairs):
            raise ValueError(f"{name} must be {least} or more pairs of numbers")
        return tuple((_number(x, name), _number(y, name)) for x, y in pairs)

    return check


class Option:
    """An attribute of an item: ``check(value, name)`` returns the value to keep or raises ValueError. ``to_dict`` writes it
    when it is not ``default``, and one with ``shape`` is what a resize changes and an undo puts back."""

    def __init__(self, check: Callable[[Any, str], Any], default: Any, shape: bool = False) -> None:
        self.check, self.default, self.shape = check, default, shape
        self.name = ""

    def __set_name__(self, _owner: type, name: str) -> None:
        self.name = name

    def __get__(self, item: Any, _owner: type | None = None) -> Any:
        return self if item is None else item._values[self.name]

    def __set__(self, item: Item, value: Any) -> None:
        value = self.check(value, self.name)
        if self.name in item._values and item._values[self.name] == value:
            return
        item._values[self.name] = value
        item._touched(self.name)


# -- items --------------------------------------------------------------------------------------------------------


class Item:
    """The base of everything in a scene. The module text says how to write one of your own."""

    kind = ""  # the name in ``to_dict``
    resizable = False
    options: dict[str, Option] = {}
    _serials = itertools.count(1)

    x: Any = Option(_number, 0.0)
    y: Any = Option(_number, 0.0)
    order: Any = Option(_number, 0.0)
    visible: Any = Option(_flag, True)
    movable: Any = Option(_flag, True)
    selectable: Any = Option(_flag, True)

    def __init__(self, x: float = 0, y: float = 0, *, order: float = 0, visible: bool = True, movable: bool = True, selectable: bool = True,
                 data: Any = None) -> None:
        self._values: dict[str, Any] = {}
        self._owner: Scene | GroupItem | None = None
        self._extent: Box | None = None
        self._revision = 0  # changes with everything but the place
        self._serial = next(self._serials)
        self.data = data
        self.x, self.y, self.order = x, y, order
        self.visible, self.movable, self.selectable = visible, movable, selectable

    def __init_subclass__(cls, **options: Any) -> None:
        super().__init_subclass__(**options)
        cls.options = {name: value for base in reversed(cls.__mro__) for name, value in vars(base).items() if isinstance(value, Option)}

    # -- what a subclass says about itself ----------------------------------------------------------------------

    def box(self) -> Box:
        """Left, top, right and bottom, relative to ``x`` and ``y``."""
        return 0.0, 0.0, 0.0, 0.0

    def bounds(self) -> Box:
        """The box with the thickness of the outline around it: nothing is drawn or hit outside of it."""
        return self.box()

    def paint(self, painter: Painter) -> None:
        """Draw the item, relative to ``x`` and ``y``."""
        raise NotImplementedError(f"{type(self).__name__} has no paint method")

    def hit(self, x: float, y: float, slack: float) -> bool:
        """Whether the item is at this place, relative to its own. ``slack`` helps with what is thin."""
        return _in_box(x, y, self.box(), slack)

    def touches(self, box: Box) -> bool:
        """Whether the item has a part in ``box``, relative to its own place. Asked when its bounds meet the box."""
        return True

    def handles(self) -> dict[str, Point]:
        """The names and places of what can be pulled: the corners and sides of the box when it is resizable."""
        if not self.resizable:
            return {}
        left, top, right, bottom = self.box()
        across = {"w": left, "e": right} if right > left else {}
        down = {"n": top, "s": bottom} if bottom > top else {}
        middle = (left + right) / 2, (top + bottom) / 2
        found = {}
        for name in BOX_HANDLES:
            if all(letter in across or letter in down for letter in name):
                found[name] = across.get(name[-1], middle[0]), down.get(name[0], middle[1])
        return found

    def pull(self, handle: str, across: float, down: float, keep: bool = False) -> None:
        """A handle was moved by so many units from where it is now."""
        self.resize(*stretched(self.box(), handle, across, down, keep))

    def resize(self, left: float, top: float, right: float, bottom: float) -> None:
        """Take this box, relative to the place the item has now."""
        raise ValueError(f"a {self.kind or type(self).__name__} cannot be resized")

    def geometry(self) -> Any:
        """All that a move or a resize changes, for ``restore``."""
        return {name: self._values[name] for name, option in self.options.items() if option.shape or name in ("x", "y")}

    def restore(self, geometry: Any) -> None:
        """Take back what ``geometry`` returned."""
        self._take(geometry)

    # -- for everyone -------------------------------------------------------------------------------------------

    def update(self) -> None:
        """Measure and draw the item anew."""
        self._touched()

    def move_to(self, x: float, y: float) -> None:
        """Another place, without a step in the history."""
        self._take({"x": _number(x, "x"), "y": _number(y, "y")})

    @property
    def scene(self) -> Scene | None:
        """The scene it is in, also as a part of a group."""
        owner = self._owner
        return owner.scene if isinstance(owner, GroupItem) else owner

    @property
    def group(self) -> GroupItem | None:
        return self._owner if isinstance(self._owner, GroupItem) else None

    @property
    def scene_position(self) -> Point:
        """Its place in the scene; for a part of a group that differs from ``x`` and ``y``."""
        x, y, owner = self.x, self.y, self._owner
        while isinstance(owner, GroupItem):
            x, y, owner = x + owner.x, y + owner.y, owner._owner
        return x, y

    @property
    def scene_box(self) -> Box:
        return shifted(self.box(), *self.scene_position)

    def walk(self) -> Iterator[Item]:
        """The item itself, and the parts of a group."""
        yield self

    def to_dict(self) -> dict[str, Any]:
        """What ``item_from_dict`` needs to make it again, ready for ``json``."""
        if not self.kind:
            raise ValueError(f"{type(self).__name__} has no kind, so it cannot be written")
        found: dict[str, Any] = {"kind": self.kind, "x": self.x, "y": self.y}
        for name, option in self.options.items():
            value = self._values[name]
            if name not in found and value != option.default:
                found[name] = [list(point) for point in value] if isinstance(value, tuple) else value
        if self.data is not None:
            try:
                json.dumps(self.data)
            except (TypeError, ValueError, RecursionError) as error:
                raise ValueError(f"the data of a {self.kind} cannot be written as JSON: {error}") from error
            found["data"] = copy.deepcopy(self.data)
        return found

    def _take(self, values: dict[str, Any]) -> None:
        """Several values that were checked before, as one change."""
        changed = [name for name, value in values.items() if self._values[name] != value]
        if changed:
            self._values.update(values)
            self._touched("x" if all(name in ("x", "y") for name in changed) else "")

    def _reshape(self, values: dict[str, Any]) -> None:
        """The same with values that a resize worked out: ValueError when one of them is further than places and sizes reach."""
        for name in ("x", "y"):
            if LIMIT < abs(values[name]) < LIMIT + 1e-6:  # rounding took it over the end
                values[name] = math.copysign(LIMIT, values[name])
        self._take({name: self.options[name].check(value, name) for name, value in values.items()})

    def _touched(self, name: str = "") -> None:
        if name not in ("x", "y"):
            self._revision += 1
            self._extent = None
        owner = self._owner
        if isinstance(owner, GroupItem):
            owner._touched()
        elif owner is not None:
            owner._item_touched(self, name)

    def _bounds(self) -> Box:
        """``bounds``, remembered until the item changes."""
        if self._extent is None:
            self._extent = self.bounds()
        return self._extent

    def _scene_bounds(self) -> Box:
        return shifted(self._bounds(), *self.scene_position)

    def _rescale(self, left: float, top: float, across: float, down: float) -> None:
        """A part of a group that is resized: ``left`` and ``top`` stay, everything else is scaled from there."""
        box = shifted(self.box(), self.x, self.y)
        new = left + (box[0] - left) * across, top + (box[1] - top) * down, left + (box[2] - left) * across, top + (box[3] - top) * down
        if self.resizable:
            self.resize(*shifted(new, -self.x, -self.y))
        else:
            self.move_to(left + (self.x - left) * across, top + (self.y - top) * down)


def _in_box(x: float, y: float, box: Box, slack: float) -> bool:
    if min(box[2] - box[0], box[3] - box[1]) < 2 * slack:  # so small on the screen that nobody could hit it
        box = grown(box, slack)
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


class _Shape(Item):
    """What has an outline."""

    resizable = True
    outline: Any = Option(_colour, "text_muted")
    thickness: Any = Option(_length, 1.0)  # in scene units, and never thinner than a pixel

    def _half(self) -> float:
        return self.thickness / 2 if self.outline else 0.0

    def bounds(self) -> Box:
        return grown(self.box(), self._half())


class RectItem(_Shape):
    """A box with its left top corner at ``x``, ``y``. Without a ``fill`` only its outline can be hit."""

    kind = "rect"
    width: Any = Option(_length, 100.0, shape=True)
    height: Any = Option(_length, 60.0, shape=True)
    fill: Any = Option(_colour, "surface_alt")
    radius: Any = Option(_length, 0.0)

    def __init__(self, x: float = 0, y: float = 0, width: float = 100, height: float = 60, *, fill: str = "surface_alt", outline: str = "text_muted",
                 thickness: float = 1, radius: float = 0, **common: Any) -> None:
        super().__init__(x, y, **common)
        self.width, self.height, self.radius = width, height, radius
        self.fill, self.outline, self.thickness = fill, outline, thickness

    def box(self) -> Box:
        return 0.0, 0.0, self.width, self.height

    def resize(self, left: float, top: float, right: float, bottom: float) -> None:
        self._reshape({"x": self.x + left, "y": self.y + top, "width": right - left, "height": bottom - top})

    def paint(self, painter: Painter) -> None:
        painter.rect(*self.box(), fill=self.fill, outline=self.outline, thickness=self.thickness, radius=self.radius)

    def hit(self, x: float, y: float, slack: float) -> bool:
        if self.fill:
            return _in_box(x, y, grown(self.box(), self._half()), slack)
        reach = self._half() + slack
        inner = grown(self.box(), -reach)
        return _in_box(x, y, grown(self.box(), reach), 0) and not (inner[0] < x < inner[2] and inner[1] < y < inner[3])

    def touches(self, box: Box) -> bool:
        inner = grown(self.box(), -self._half())
        return bool(self.fill) or not (inner[0] < box[0] and box[2] < inner[2] and inner[1] < box[1] and box[3] < inner[3])


class EllipseItem(RectItem):
    """An ellipse in the box of ``width`` x ``height`` at ``x``, ``y``."""

    kind = "ellipse"

    def __init__(self, x: float = 0, y: float = 0, width: float = 100, height: float = 60, *, fill: str = "surface_alt", outline: str = "text_muted",
                 thickness: float = 1, **common: Any) -> None:
        super().__init__(x, y, width, height, fill=fill, outline=outline, thickness=thickness, **common)

    def paint(self, painter: Painter) -> None:
        painter.ellipse(*self.box(), fill=self.fill, outline=self.outline, thickness=self.thickness)

    def _within(self, x: float, y: float, by: float) -> bool:
        across, down = self.width / 2 + by, self.height / 2 + by
        return across > 0 and down > 0 and ((x - self.width / 2) / across) ** 2 + ((y - self.height / 2) / down) ** 2 <= 1

    def hit(self, x: float, y: float, slack: float) -> bool:
        reach = self._half() + (slack if not self.fill or min(self.width, self.height) < 2 * slack else 0)
        return self._within(x, y, reach) and (bool(self.fill) or not self._within(x, y, -reach))

    def touches(self, box: Box) -> bool:
        half = self._half()
        nearest = max(box[0], min(self.width / 2, box[2])), max(box[1], min(self.height / 2, box[3]))
        corners = itertools.product((box[0], box[2]), (box[1], box[3]))
        return self._within(*nearest, half) and (bool(self.fill) or not all(self._within(x, y, -half) for x, y in corners))


class _Path(_Shape):
    """What consists of points relative to ``x``, ``y``."""

    points: Any
    _closed = False

    def box(self) -> Box:
        across, down = zip(*self.points)
        return min(across), min(down), max(across), max(down)

    def resize(self, left: float, top: float, right: float, bottom: float) -> None:
        old = self.box()
        across = (right - left) / (old[2] - old[0]) if old[2] > old[0] else 1.0
        down = (bottom - top) / (old[3] - old[1]) if old[3] > old[1] else 1.0
        self.points = [(left + (x - old[0]) * across, top + (y - old[1]) * down) for x, y in self.points]

    def _rescale(self, left: float, top: float, across: float, down: float) -> None:
        self._reshape({"x": left + (self.x - left) * across, "y": top + (self.y - top) * down, "points": tuple((x * across, y * down) for x, y in self.points)})

    def _sides(self) -> Iterator[tuple[Point, Point]]:
        points = self.points
        return zip(points, (*points[1:], points[0]) if self._closed else points[1:])

    def _on_line(self, x: float, y: float, reach: float) -> bool:
        return any(segment_distance(x, y, a, b) <= reach for a, b in self._sides())

    def _line_meets(self, box: Box) -> bool:
        wide = grown(box, self._half())
        return any(segment_meets(a, b, wide) for a, b in self._sides())


class LineItem(_Path):
    """A line through ``points``, which are relative to ``x``, ``y``; its colour is ``outline``."""

    kind = "line"
    points: Any = Option(_points(2), None, shape=True)
    outline: Any = Option(_colour, "text")

    def __init__(self, points: Iterable[Sequence[float]], x: float = 0, y: float = 0, *, outline: str = "text", thickness: float = 1, **common: Any) -> None:
        super().__init__(x, y, **common)
        self.points, self.outline, self.thickness = points, outline, thickness

    def paint(self, painter: Painter) -> None:
        painter.line(self.points, self.outline, self.thickness)

    def hit(self, x: float, y: float, slack: float) -> bool:
        return self._on_line(x, y, self._half() + slack)

    def touches(self, box: Box) -> bool:
        return self._line_meets(box)

    def handles(self) -> dict[str, Point]:
        if len(self.points) > POINT_HANDLES:
            return super().handles()
        return {str(number): point for number, point in enumerate(self.points)}

    def pull(self, handle: str, across: float, down: float, keep: bool = False) -> None:
        if handle in BOX_HANDLES:
            super().pull(handle, across, down, keep)
            return
        points = list(self.points)
        x, y = points[int(handle)]
        points[int(handle)] = x + across, y + down
        self.points = points


class PolygonItem(_Path):
    """A closed shape through ``points``, which are relative to ``x``, ``y``. Without a ``fill`` only its outline can be hit."""

    kind = "polygon"
    _closed = True
    points: Any = Option(_points(3), None, shape=True)
    fill: Any = Option(_colour, "surface_alt")

    def __init__(self, points: Iterable[Sequence[float]], x: float = 0, y: float = 0, *, fill: str = "surface_alt", outline: str = "text_muted",
                 thickness: float = 1, **common: Any) -> None:
        super().__init__(x, y, **common)
        self.points, self.fill, self.outline, self.thickness = points, fill, outline, thickness

    def paint(self, painter: Painter) -> None:
        painter.polygon(self.points, fill=self.fill, outline=self.outline, thickness=self.thickness)

    def hit(self, x: float, y: float, slack: float) -> bool:
        if self.fill and inside_polygon(x, y, self.points):
            return True
        box = self.box()
        small = min(box[2] - box[0], box[3] - box[1]) < 2 * slack
        return self._on_line(x, y, self._half() + (slack if small or not self.fill else 0))

    def touches(self, box: Box) -> bool:
        return self._line_meets(box) or (bool(self.fill) and inside_polygon(box[0], box[1], self.points))


class _Ruler:
    """Measures text for the scene, in heights of the font. A font has other widths at every size; this one is the measure."""

    SIZE = 100

    def __init__(self, widget: tk.Misc) -> None:
        root = widget._root()
        family = tkfont.nametofont("TkDefaultFont", root=root).actual("family")
        self._fonts = [tkfont.Font(root=root, family=family, size=-self.SIZE, weight=weight) for weight in ("normal", "bold")]
        self.line = self._fonts[0].metrics("linespace") / self.SIZE
        self.name = family, self.line
        self._known: dict[tuple[str, bool], float] = {}

    def width(self, text: str, bold: bool) -> float:
        """The sum of its letters: each is measured once, because a question to Tk for every piece of a long text takes seconds."""
        known, total = self._known, 0.0
        for letter in text:
            wide = known.get((letter, bold))
            if wide is None:
                wide = known[letter, bold] = self._fonts[bold].measure(letter) / self.SIZE
            total += wide
        return total


class _Guess:
    """The same without a window."""

    line = 1.2
    name = ("", line)

    def width(self, text: str, bold: bool) -> float:
        return len(text) * (0.6 if bold else 0.55)


class TextItem(Item):
    """Text whose letters are ``size`` units high. ``width`` breaks it into lines; 0 leaves the lines as they are written.
    The room it takes is measured with the font of the window; a scene without a view estimates it."""

    kind = "text"
    text: Any = Option(_text, "")
    size: Any = Option(_above_zero, 14.0, shape=True)
    width: Any = Option(_length, 0.0, shape=True)
    fill: Any = Option(_colour, "text")
    bold: Any = Option(_flag, False)
    resizable = True

    def __init__(self, text: str = "", x: float = 0, y: float = 0, *, size: float = 14, width: float = 0, fill: str = "text", bold: bool = False,
                 **common: Any) -> None:
        super().__init__(x, y, **common)
        self._laid: tuple[Any, ...] | None = None
        self.text, self.size, self.width, self.fill, self.bold = text, size, width, fill, bold

    def layout(self) -> tuple[list[str], float, float]:
        """The lines, the width of the widest one and the height of each."""
        scene = self.scene
        ruler: Any = scene._ruler if scene is not None else _GUESS
        key = (self.text, self.size, self.width, self.bold)
        # A scene that lost its last view keeps what was measured: a guess is no better.
        if self._laid is None or self._laid[0] != key or (ruler is not _GUESS and self._laid[2] != ruler.name):
            lines = [line.expandtabs(4) for line in self.text.split("\n")]  # Tk draws a tab up to a stop that depends on the pixels
            if self.width:
                room = self.width / self.size * (1 + 1e-9)  # what fits exactly must not break because of a rounding
                lines = [part for line in lines for part in _wrapped(line, room, lambda text: ruler.width(text, self.bold))]
            widest = max(ruler.width(line, self.bold) for line in lines) * self.size
            self._laid = key, (lines, widest, ruler.line * self.size), ruler.name
        return self._laid[1]

    def box(self) -> Box:
        lines, widest, line = self.layout()
        return 0.0, 0.0, self.width or widest, line * len(lines)

    def handles(self) -> dict[str, Point]:
        return {name: place for name, place in super().handles().items() if name in ("w", "e")}  # the height follows from the text

    def resize(self, left: float, top: float, right: float, bottom: float) -> None:
        self._reshape({"x": self.x + left, "y": self.y + top, "width": max(1.0, right - left)})

    def _rescale(self, left: float, top: float, across: float, down: float) -> None:
        self._reshape({"x": left + (self.x - left) * across, "y": top + (self.y - top) * down, "size": max(0.01, self.size * down), "width": self.width * across})

    def paint(self, painter: Painter) -> None:
        lines, _widest, line = self.layout()
        for number, text in enumerate(lines):
            if text.strip():
                painter.text(0, number * line, text, self.size, self.fill, self.bold)


def _wrapped(line: str, room: float, measure: Callable[[str], float]) -> list[str]:
    """``line`` broken at spaces, and inside a word that is wider than the ``room``."""
    lines, current, used, space = [], "", 0.0, measure(" ")
    for number, word in enumerate(line.split(" ")):
        wide = measure(word)
        if number and used + space + wide <= room:
            current, used = f"{current} {word}", used + space + wide
            continue
        if number:
            lines.append(current)
        if wide > room:
            start, wide = 0, 0.0
            for place, letter in enumerate(word):
                more = measure(letter)
                if place > start and wide + more > room:
                    lines.append(word[start:place])
                    start, wide = place, 0.0
                wide += more
            word = word[start:]
        current, used = word, wide
    return [*lines, current]


def _source(value: Any, name: str) -> Any:
    if isinstance(value, tk.PhotoImage):
        return value
    if not isinstance(value, (str, os.PathLike)) or not os.fspath(value) or not isinstance(os.fspath(value), str):
        raise ValueError(f"{name} must be a path or a PhotoImage, not {value!r}")
    return os.fspath(value)


class PictureItem(Item):
    """A picture: a path, which is read in the background when a view first shows it, or a ``PhotoImage``. A ``width`` or
    ``height`` of 0 follows from the picture. JPEG and WebP files and smooth scaling need the Pillow package."""

    kind = "picture"
    resizable = True
    UNKNOWN = (120, 90)  # its size until it is read
    source: Any = Option(_source, None)
    width: Any = Option(_length, 0.0, shape=True)
    height: Any = Option(_length, 0.0, shape=True)

    def __init__(self, source: Any, x: float = 0, y: float = 0, width: float = 0, height: float = 0, **common: Any) -> None:
        super().__init__(x, y, **common)
        self._file: _File | None = None
        self.source, self.width, self.height = source, width, height

    @property
    def error(self) -> str:
        """What is wrong with the picture, or "" while nothing is known to be."""
        return self._file.error if self._file is not None else ""

    def file(self) -> _File:
        """The picture itself; items of a scene with the same path share it."""
        if self._file is None or self._file.source != self.source:
            scene = self.scene
            known = scene._files if scene is not None else {}
            key = self.source if isinstance(self.source, str) else id(self.source)
            found = known.get(key)
            if found is None or found.source != self.source:
                found = _File(self.source)
                if scene is not None:
                    scene._files[key] = found
            self._file = found
        self._file.users.add(self)
        return self._file

    def box(self) -> Box:
        width, height = self.width, self.height
        if not width or not height:
            own = self.file().size or self.UNKNOWN
            width, height = width or (height * own[0] / own[1] if height else own[0]), height or (width * own[1] / own[0] if width else own[1])
        return 0.0, 0.0, float(width), float(height)

    def resize(self, left: float, top: float, right: float, bottom: float) -> None:
        self._reshape({"x": self.x + left, "y": self.y + top, "width": right - left, "height": bottom - top})

    def paint(self, painter: Painter) -> None:
        painter._picture(self.file(), self.box(), os.path.basename(self.source) if isinstance(self.source, str) else "")

    def to_dict(self) -> dict[str, Any]:
        if not isinstance(self.source, str):
            raise ValueError("a picture made from a PhotoImage cannot be written: give the path of a file")
        return super().to_dict()


class _File:
    """A picture and how far its loading has come. It lives as long as an item uses it."""

    def __init__(self, source: Any) -> None:
        self.source = source
        self.picture: imageview.Picture | None = None
        self.error = ""
        self.users: weakref.WeakSet[PictureItem] = weakref.WeakSet()
        self._asked: Any = None  # the application that loads it: a loaded Tk picture is worth nothing in another one
        if isinstance(source, tk.PhotoImage):
            try:
                self.picture = imageview.TkPicture(source)
            except tk.TclError as error:
                self.error = f"the picture is gone: {error}"

    @property
    def size(self) -> tuple[int, int] | None:
        return (self.picture.width, self.picture.height) if self.picture is not None else None

    def ask(self, widget: tk.Misc) -> None:
        """Load the file unless that was done or is under way."""
        root = widget._root()
        if isinstance(self.source, tk.PhotoImage) or (self._asked is not None and self._asked() is root):
            return
        if isinstance(self.picture, imageview.PillowPicture):  # it belongs to no application
            return
        self._asked, self.picture, self.error = weakref.ref(root), None, ""
        _Loader.of(root).load(self)

    def loaded(self, picture: imageview.Picture | None, error: str) -> None:
        if picture is not None and (picture.width < 1 or picture.height < 1):
            picture, error = None, "the picture is empty"
        self.picture, self.error = picture, error
        for item in list(self.users):
            item.update()


class _Loader:
    """Reads picture files for one application, one after the other, on a thread that ends when there is nothing to do."""

    def __init__(self, root: tk.Misc) -> None:
        self._root = weakref.ref(root)
        self._dispatcher = Dispatcher.of(root)
        self._lock = threading.Lock()
        self._waiting: deque[tuple[weakref.ref[_File], str]] = deque()
        self._running = False

    @staticmethod
    def of(root: tk.Misc) -> _Loader:
        found = root.__dict__.get("_tkraft_scene_loader")
        if found is None:
            found = root.__dict__["_tkraft_scene_loader"] = _Loader(root)
        return found

    def load(self, file: _File) -> None:
        wanted = weakref.ref(file), file.source
        if not imageview.has_pillow():
            self._dispatcher.post(self._read_here, *wanted)
            return
        with self._lock:
            self._waiting.append(wanted)
            if self._running:
                return
            self._running = True
        threading.Thread(target=self._work, name="tkraft-scene-pictures", daemon=True).start()

    def _work(self) -> None:
        while True:
            with self._lock:
                if not self._waiting:
                    self._running = False
                    return
                file, path = self._waiting.popleft()
            if file() is None:
                continue  # its items went while it waited
            picture, error = None, ""
            try:
                picture = imageview.read_with_pillow(path)
            except Exception as problem:  # a broken file can make a decoder fail in any way: the person has to see it
                error = imaging.describe_failure(problem)
            self._dispatcher.post(_deliver, file, picture, error)

    def _read_here(self, file: weakref.ref[_File], path: str) -> None:
        root = self._root()
        if file() is None or root is None:
            return
        try:
            _deliver(file, imageview.read_with_tk(root, path), "")
        except imaging.ImagingError as problem:
            _deliver(file, None, imaging.describe_failure(problem))


def _deliver(file: weakref.ref[_File], picture: imageview.Picture | None, error: str) -> None:
    found = file()
    if found is not None:
        found.loaded(picture, error)


class GroupItem(Item):
    """Items that are chosen, moved and resized as one. Their places are relative to the place of the group."""

    kind = "group"
    resizable = True

    def __init__(self, items: Iterable[Item] = (), x: float = 0, y: float = 0, **common: Any) -> None:
        super().__init__(x, y, **common)
        self._quiet = False  # the parts change together: tell once, at the end
        self._items: list[Item] = []
        for item in items:
            self.add(item)

    @property
    def items(self) -> tuple[Item, ...]:
        """The parts, from the back to the front."""
        return tuple(sorted(self._items, key=_place_in_order))

    def add(self, item: Item) -> Item:
        _check_free(item)
        owner: Any = self
        above = 0
        while isinstance(owner, GroupItem):
            if owner is item:
                raise ValueError("a group cannot be a part of itself")
            owner, above = owner._owner, above + 1
        if above + _depth_of(item) > DEEPEST:  # a file with it could not be read again
            raise ValueError(f"groups may lie in each other {DEEPEST} deep")
        self._items.append(item)
        item._owner = self
        item._serial = next(Item._serials)
        _forget_measures(item)
        self._touched()
        return item

    def remove(self, item: Item) -> None:
        if item._owner is not self:
            raise ValueError(f"{item!r} is not in this group")
        self._items.remove(item)
        item._owner = None
        self._touched()

    def _touched(self, name: str = "") -> None:
        if not self.__dict__.get("_quiet"):
            super()._touched(name)

    def walk(self) -> Iterator[Item]:
        yield self
        for item in self._items:
            yield from item.walk()

    def _shown(self) -> list[Item]:
        return [item for item in self._items if item.visible]

    def box(self) -> Box:
        return around(shifted(item.box(), item.x, item.y) for item in self._shown()) or (0.0, 0.0, 0.0, 0.0)

    def bounds(self) -> Box:
        return around(shifted(item._bounds(), item.x, item.y) for item in self._shown()) or (0.0, 0.0, 0.0, 0.0)

    def hit(self, x: float, y: float, slack: float) -> bool:
        return any(item.hit(x - item.x, y - item.y, slack) for item in self._shown())

    def touches(self, box: Box) -> bool:
        parts = ((item, shifted(box, -item.x, -item.y)) for item in self._shown())
        return any(meets(item._bounds(), part) and item.touches(part) for item, part in parts)

    def resize(self, left: float, top: float, right: float, bottom: float) -> None:
        old = self.box()
        across = (right - left) / (old[2] - old[0]) if old[2] > old[0] else 1.0
        down = (bottom - top) / (old[3] - old[1]) if old[3] > old[1] else 1.0
        before, edge = self.geometry(), old[0] + right - left
        last = [item for item in self._shown() if isinstance(item, TextItem) and not item.width and math.isclose(item.x + item.box()[2], old[2])]
        self._quiet = True
        try:
            for item in self._items:
                item._rescale(old[0], old[1], across, down)
            if across > 1:  # letters grow with the height only: text that reached the right side gets a width to reach it again
                for item in last:
                    if item.x + item.box()[2] < edge - 1e-6 * (right - left):
                        item.width = edge - item.x
            self.move_to(self.x + left - old[0], self.y + top - old[1])
        except Exception:  # a part would be too far away: none of them changes
            self.restore(before)
            raise
        finally:
            self._quiet = False
        self._touched()

    def geometry(self) -> Any:
        return self.x, self.y, [(item, item.geometry()) for item in self._items]

    def restore(self, geometry: Any) -> None:
        x, y, parts = geometry
        self._quiet = True
        try:
            for item, own in parts:
                if item._owner is self:
                    item.restore(own)
            self.move_to(x, y)
        finally:
            self._quiet = False
        self._touched()

    def paint(self, painter: Painter) -> None:
        for item in self.items:
            if item.visible:
                painter.item(item)

    def to_dict(self) -> dict[str, Any]:
        return {**super().to_dict(), "items": [item.to_dict() for item in self.items]}


_GUESS = _Guess()


def _place_in_order(item: Item) -> tuple[float, int]:
    return item.order, item._serial


def _check_free(item: Any) -> None:
    if not isinstance(item, Item):
        raise TypeError(f"only an Item can be added, not {item!r}")
    if item._owner is not None:
        raise ValueError(f"{item!r} is in a {'group' if isinstance(item._owner, GroupItem) else 'scene'} already")


def _depth_of(item: Item) -> int:
    """How many groups lie around the deepest part of an item, the item itself included."""
    depth, parts = 0, [item]
    while parts := [part for group in parts if isinstance(group, GroupItem) for part in group._items]:
        depth += 1
    return depth


def _forget_measures(item: Item) -> None:
    """Text has another size where there is another ruler, and so has a group around it."""
    for part in item.walk():
        part._extent = None
        part._revision += 1


KINDS: dict[str, type[Item]] = {kind.kind: kind for kind in (RectItem, EllipseItem, LineItem, PolygonItem, TextItem, PictureItem, GroupItem)}


def item_from_dict(data: Any, kinds: Mapping[str, type[Item]] | None = None, _depth: int = 0) -> Item:
    """The item that ``to_dict`` wrote. ``kinds`` names classes of your own, whose constructors take their options by name."""
    if not isinstance(data, Mapping):
        raise ValueError(f"an item must be a dict, not {data!r}")
    if _depth > DEEPEST:
        raise ValueError(f"groups may lie in each other {DEEPEST} deep")
    values = dict(data)
    kind = values.pop("kind", None)
    known = {**KINDS, **(kinds or {})}
    if not isinstance(kind, str) or kind not in known:
        raise ValueError(f"an item is one of {', '.join(sorted(known))}, not {kind!r}")
    made = known[kind]
    parts = values.pop("items", ()) if issubclass(made, GroupItem) else ()
    unknown = [str(name) for name in values if name not in made.options and name != "data"]
    if unknown:
        raise ValueError(f"a {kind} has no {', '.join(sorted(unknown))}")
    missing = [name for name in ("points", "source") if name in made.options and name not in values]
    if missing:
        raise ValueError(f"a {kind} needs {missing[0]}")
    if "data" in values:
        values["data"] = copy.deepcopy(values["data"])
    item = made(**values)
    if isinstance(item, GroupItem):
        for part in _items_from(parts, kinds, _depth + 1):
            item.add(part)
    return item


def _items_from(data: Any, kinds: Mapping[str, type[Item]] | None, depth: int) -> list[Item]:
    if not isinstance(data, (list, tuple)):
        raise ValueError(f"items must be a list, not {data!r}")
    found = []
    for number, one in enumerate(data):
        try:
            found.append(item_from_dict(one, kinds, depth))
        except (ValueError, TypeError) as error:
            raise ValueError(f"items[{number}]: {error}") from error
    return found


# -- the scene ----------------------------------------------------------------------------------------------------


class _Errors:
    """Where the history reports an error: the window of a view that shows the scene, or the console."""

    def __init__(self, scene: Scene) -> None:
        self._scene = weakref.ref(scene)

    def _root(self) -> _Errors:
        return self

    def report_callback_exception(self, *error: Any) -> None:
        scene = self._scene()
        if scene is not None and scene._views:
            scene._views[0]._root().report_callback_exception(*error)
        else:
            sys.excepthook(*error)


class Scene:
    """The items, their order, what is chosen and the history of moves and resizes. It works without a window; with one,
    use it on the Tk thread only. ``history`` may be an ``undo.UndoManager`` that the program has already."""

    def __init__(self, items: Iterable[Item] = (), history: undo_api.UndoManager | None = None) -> None:
        self._items: dict[Item, None] = {}
        self._sorted: tuple[Item, ...] | None = ()
        self._index = SpatialIndex()
        self._chosen: dict[Item, None] = {}
        self._views: list[SceneView] = []
        self._ruler: Any = _GUESS
        self._files: weakref.WeakValueDictionary[Any, _File] = weakref.WeakValueDictionary()
        errors: Any = _Errors(self)
        self.history = history if history is not None else undo_api.UndoManager(errors, bind_keys=False)
        for item in items:
            self.add(item)

    # -- what is in it ------------------------------------------------------------------------------------------

    def add(self, item: Item) -> Item:
        """Put an item in the scene and return it."""
        _check_free(item)
        item._owner = self
        _forget_measures(item)
        try:
            if item.visible:
                self._index.put(item, item._scene_bounds())
        except Exception:
            item._owner = None
            raise
        item._serial = next(Item._serials)
        self._items[item] = None
        self._sorted = None
        self._show(item)
        return item

    def remove(self, item: Item) -> None:
        self._check_own(item)
        del self._items[item]
        self._index.remove(item)
        self._sorted = None
        item._owner = None
        self._show(item)
        if item in self._chosen:
            self._choose([other for other in self._chosen if other is not item])

    def clear(self) -> None:
        """Take everything out. The history stays: its steps leave alone what is no longer in the scene."""
        for item in self._items:
            item._owner = None
        self._items.clear()
        self._index.clear()
        self._sorted = ()
        for view in self._views:
            view.stage.start_over()
        self._choose([])

    @property
    def items(self) -> tuple[Item, ...]:
        """Everything, from the back to the front."""
        if self._sorted is None:
            self._sorted = tuple(sorted(self._items, key=_place_in_order))
        return self._sorted

    def __iter__(self) -> Iterator[Item]:
        return iter(self.items)

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, item: Any) -> bool:
        return isinstance(item, Item) and item in self._items

    @property
    def bounds(self) -> Box | None:
        """The box around all visible items, or None when there are none."""
        return self._index.bounds

    def items_at(self, x: float, y: float, slack: float = 0) -> list[Item]:
        """The visible items at a place, the highest first."""
        found = [item for item in self._index.query((x - slack, y - slack, x + slack, y + slack)) if item.hit(x - item.x, y - item.y, slack)]
        return sorted(found, key=_place_in_order, reverse=True)

    def item_at(self, x: float, y: float, slack: float = 0) -> Item | None:
        """The highest visible item at a place."""
        found = self.items_at(x, y, slack)
        return found[0] if found else None

    def items_in(self, left: float, top: float, right: float, bottom: float, whole: bool = False) -> list[Item]:
        """The visible items with a part in a box, or with ``whole`` the ones completely inside, from the back to the front."""
        box = min(left, right), min(top, bottom), max(left, right), max(top, bottom)
        found = []
        for item in self._index.query(box):
            if whole:
                own = item._scene_bounds()
                fits = box[0] <= own[0] and box[1] <= own[1] and own[2] <= box[2] and own[3] <= box[3]
            else:
                fits = item.touches(shifted(box, -item.x, -item.y))
            if fits:
                found.append(item)
        return sorted(found, key=_place_in_order)

    # -- what is chosen -----------------------------------------------------------------------------------------

    @property
    def selection(self) -> tuple[Item, ...]:
        """What is chosen, in the order in which it was."""
        return tuple(self._chosen)

    def select(self, items: Item | Iterable[Item] = (), add: bool = False) -> None:
        """Choose these items, and with ``add`` keep what is chosen. Without items nothing is chosen."""
        wanted = [items] if isinstance(items, Item) else list(items)
        for item in wanted:
            self._check_own(item)
            if not (item.selectable and item.visible):
                raise ValueError(f"{item!r} cannot be chosen: it is {'not selectable' if item.visible else 'hidden'}")
        self._choose([*self._chosen, *wanted] if add else wanted)

    def toggle(self, item: Item) -> None:
        """Choose an item, or take it out of what is chosen."""
        if item in self._chosen:
            self._choose([other for other in self._chosen if other is not item])
        else:
            self.select(item, add=True)

    def select_all(self) -> None:
        self._choose([item for item in self.items if item.selectable and item.visible])

    def _choose(self, items: Iterable[Item]) -> None:
        chosen = dict.fromkeys(items)
        if chosen.keys() == self._chosen.keys():
            return
        self._chosen = chosen
        self._tell("on_select", self.selection, lambda: self._chosen is chosen)

    # -- moving and resizing, as steps of the history -------------------------------------------------------------

    def move(self, items: Item | Iterable[Item], across: float, down: float, merge: str = "") -> None:
        """Move items by so many units. Moves of the same items with the same ``merge`` that follow each other closely
        are one step to undo."""
        moved = [items] if isinstance(items, Item) else list(dict.fromkeys(items))
        for item in moved:
            self._check_own(item)
        places = {item: (item.x, item.y) for item in moved}
        self._shift(places, _number(across, "across"), _number(down, "down"))
        self._record_move(places, merge)

    def resize(self, item: Item, left: float, top: float, right: float, bottom: float) -> None:
        """Give an item another box in the scene."""
        self._check_own(item)
        box = _number(left, "left"), _number(top, "top"), _number(right, "right"), _number(bottom, "bottom")
        if box[2] < box[0] or box[3] < box[1]:
            raise ValueError(f"the right and the bottom must not be before the left and the top: {box}")
        _number(box[2] - box[0], "the width")
        _number(box[3] - box[1], "the height")
        before = item.geometry()
        item.resize(*shifted(box, -item.x, -item.y))
        self._record_resize(item, before)

    def undo(self) -> bool:
        """Take the last step back; False when there is none."""
        return self.history.undo()

    def redo(self) -> bool:
        return self.history.redo()

    def _shift(self, places: dict[Item, Point], across: float, down: float) -> None:
        """Put items at ``places`` plus a way, as far as places reach and all by the same way."""
        if not places:
            return
        xs, ys = [x for x, _y in places.values()], [y for _x, y in places.values()]
        across = max(-LIMIT - min(xs), min(LIMIT - max(xs), across))
        down = max(-LIMIT - min(ys), min(LIMIT - max(ys), down))
        for item, (x, y) in places.items():
            if item._owner is self:
                item._take({"x": x + across, "y": y + down})

    def _record_move(self, before: dict[Item, Point], merge: str = "") -> None:
        """Items were moved: remember it as one step and tell the views."""
        before = {item: place for item, place in before.items() if item._owner is self and place != (item.x, item.y)}
        if not before:
            return
        after = {item: (item.x, item.y) for item in before}

        def put(places: dict[Item, Point]) -> None:
            here = [item for item in places if item._owner is self]
            for item in here:
                item.move_to(*places[item])
            if here:
                self._tell("on_move", tuple(here))

        key = (merge, id(self), *(item._serial for item in before)) if merge else None
        self.history.record("Move item" if len(before) == 1 else f"Move {len(before)} items", lambda: put(before), lambda: put(after), key)
        self._tell("on_move", tuple(before))

    def _record_resize(self, item: Item, before: Any, merge: str = "") -> None:
        after = item.geometry()
        if item._owner is not self or after == before:
            return

        def put(geometry: Any) -> None:
            if item._owner is self:
                item.restore(geometry)
                self._tell("on_resize", item)

        key = (merge, id(self), item._serial) if merge else None
        self.history.record("Resize item", lambda: put(before), lambda: put(after), key)
        self._tell("on_resize", item)

    # -- files --------------------------------------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """All items, ready for ``json``. What is chosen and the history are not part of it."""
        return {"version": 1, "items": [item.to_dict() for item in self.items]}

    @classmethod
    def from_dict(cls, data: Any, kinds: Mapping[str, type[Item]] | None = None) -> Scene:
        """The scene that ``to_dict`` wrote; ValueError says what is wrong with ``data``."""
        if not isinstance(data, Mapping) or data.get("version") != 1:
            raise ValueError("this is not a scene of version 1")
        return cls(_items_from(data.get("items"), kinds, 0))

    # -- the views ----------------------------------------------------------------------------------------------

    def _check_own(self, item: Any) -> None:
        if item not in self:
            raise ValueError(f"{item!r} is not in this scene")

    def _item_touched(self, item: Item, name: str) -> None:
        """An item changed: ``name`` is the attribute, or "" for any."""
        if name in ("movable", "selectable"):
            if not item.selectable and item in self._chosen:
                self._choose([other for other in self._chosen if other is not item])
            self._show(item)
            return
        if name in ("", "order"):
            self._sorted = None
        if item.visible:
            self._index.put(item, item._scene_bounds())
        else:
            self._index.remove(item)
        self._show(item)
        if not item.visible and item in self._chosen:
            self._choose([other for other in self._chosen if other is not item])

    def _show(self, item: Item) -> None:
        for view in self._views:
            view.stage.touch(item)

    def _tell(self, name: str, what: Any, still: Callable[[], bool] = lambda: True) -> None:
        """Tell every view, for as long as it is ``still`` so: a callback that changes it again has told all of them already."""
        for view in tuple(self._views):
            if not still():
                return
            try:
                if view in self._views:  # a callback of the one before may have closed it
                    view._told(name, what)
            except Exception:  # noqa: BLE001 - a fault in one callback must not keep the news from the other views
                view._root().report_callback_exception(*sys.exc_info())

    def _attach(self, view: SceneView) -> None:
        self._views.append(view)
        if self._ruler is _GUESS:
            self._measure(_Ruler(view))

    def _detach(self, view: SceneView) -> None:
        if view in self._views:
            self._views.remove(view)
        if not self._views:
            self._ruler = _GUESS  # a font lasts no longer than its window; the text keeps the size it was measured with

    def _follow_font(self, view: SceneView) -> None:
        """The theme changed, and maybe its font: text is measured with the one it is drawn with. One view does it for all."""
        if view is self._views[0] and tkfont.nametofont("TkDefaultFont", root=view._root()).actual("family") != self._ruler.name[0]:
            self._measure(_Ruler(view))

    def _measure(self, ruler: _Ruler) -> None:
        self._ruler = ruler
        for item in self._items:
            if any(isinstance(part, TextItem) for part in item.walk()):
                _forget_measures(item)
                self._item_touched(item, "")


# -- drawing ------------------------------------------------------------------------------------------------------


class Painter:
    """What an item draws with: places in scene units relative to the item, colours by their name in the palette. ``zoom``
    is pixels for one unit, ``palette`` the colours of the theme and ``widget`` the control that is drawn on."""

    def __init__(self, stage: _Stage, palette: dict[str, str], width: int, height: int, seconds: float) -> None:
        self.widget, self.palette, self.zoom = stage, palette, stage.camera.zoom
        self._stage, self._width, self._height = stage, width, height
        self._seconds = seconds  # that may still go into smooth edges
        self._call, self._path = stage.tk.call, str(stage)
        self._colours: dict[str, str] = {"": ""}
        self._family = tkfont.nametofont("TkDefaultFont", root=stage._root()).actual("family")
        self.start(0, 0)

    def start(self, x: int, y: int) -> None:
        """Begin with the next item, whose place is at these pixels."""
        self._x, self._y = x, y
        self._ids: list[int] = []
        self._held: list[tk.PhotoImage] = []
        self._cut = False  # a part outside the view was left out, so the item cannot be moved as it is
        self._rough = False  # an edge is to become smooth later

    def colour(self, name: str) -> str:
        """A name of the palette or a Tk colour as Tk wants it, faded while the view is disabled."""
        found = self._colours.get(name)
        if found is None:
            try:
                found = look.hex_of(paint.rgb(self._stage, self.palette.get(name) or name))
            except tk.TclError:
                found = self.palette["text"]
            found = self._colours[name] = self._stage.faded(found, self.palette)
        return found

    def _pen(self, thickness: float) -> int:
        return max(1, round(thickness * self.zoom))

    def _create(self, kind: str, *arguments: Any) -> None:
        self._ids.append(self._call(self._path, "create", kind, *arguments, "-tags", "item"))

    def item(self, item: Item) -> None:
        """Draw a part of a group at its own place."""
        x, y = self._x, self._y
        self._x, self._y = x + round(item.x * self.zoom), y + round(item.y * self.zoom)
        if meets(shifted(tuple(edge * self.zoom for edge in item._bounds()), self._x, self._y), (-4, -4, self._width + 4, self._height + 4)):  # type: ignore[arg-type]
            item.paint(self)
        else:
            self._cut = True
        self._x, self._y = x, y

    def rect(self, left: float, top: float, right: float, bottom: float, *, fill: str = "", outline: str = "", thickness: float = 1,
             radius: float = 0) -> None:
        zoom = self.zoom
        x0, y0 = self._x + round(left * zoom), self._y + round(top * zoom)
        x1, y1 = max(x0 + 1, self._x + round(right * zoom)), max(y0 + 1, self._y + round(bottom * zoom))
        line = self._pen(thickness) if outline and thickness else 0
        if x1 - x0 < 4 and y1 - y0 < 4:  # a dot: the outline is all there is
            if fill or line:
                self._create("rectangle", x0, y0, x1, y1, "-fill", self.colour(outline if line else fill), "-width", 0)
            return
        round_ = min(radius * zoom, (x1 - x0) / 2, (y1 - y0) / 2)
        if round_ >= 1.5:
            self._closed(_rounded_points(x0, y0, x1, y1, round_), fill, outline if line else "", line)
            return
        far = line + 100  # the display server counts places with 16 bits
        clipped = max(-far, x0), max(-far, y0), min(self._width + far, x1), min(self._height + far, y1)
        self._cut = self._cut or clipped != (x0, y0, x1, y1)
        if clipped[0] < clipped[2] and clipped[1] < clipped[3]:
            self._create("rectangle", *clipped, "-fill", self.colour(fill), "-outline", self.colour(outline) if line else "", "-width", line)

    def ellipse(self, left: float, top: float, right: float, bottom: float, *, fill: str = "", outline: str = "", thickness: float = 1) -> None:
        zoom = self.zoom
        x0, y0 = self._x + round(left * zoom), self._y + round(top * zoom)
        x1, y1 = max(x0 + 1, self._x + round(right * zoom)), max(y0 + 1, self._y + round(bottom * zoom))
        line = self._pen(thickness) if outline and thickness else 0
        if x1 - x0 < 4 and y1 - y0 < 4:
            self.rect(left, top, right, bottom, fill=fill, outline=outline, thickness=thickness)
            return
        across, down = (x1 - x0) / 2, (y1 - y0) / 2
        count = min(2000, 4 * math.ceil(math.sqrt(max(across, down)) + 2))
        turns = [2 * math.pi * step / count for step in range(count)]
        self._closed([(x0 + across * (1 + math.cos(turn)), y0 + down * (1 + math.sin(turn))) for turn in turns], fill, outline if line else "", line)

    def polygon(self, points: Sequence[Point], *, fill: str = "", outline: str = "", thickness: float = 1) -> None:
        line = self._pen(thickness) if outline and thickness else 0
        self._closed([(self._x + x * self.zoom, self._y + y * self.zoom) for x, y in points], fill, outline if line else "", line)

    def line(self, points: Sequence[Point], colour: str = "text", thickness: float = 1) -> None:
        if colour and thickness and len(points) > 1:
            self._edge([(self._x + x * self.zoom, self._y + y * self.zoom) for x, y in points], colour, self._pen(thickness))

    def text(self, x: float, y: float, text: str, size: float = 14, fill: str = "text", bold: bool = False, anchor: str = "nw") -> None:
        """One line of text whose letters are ``size`` units high."""
        pixels, x, y = min(TALLEST_TEXT, round(size * self.zoom)), self._x + round(x * self.zoom), self._y + round(y * self.zoom)
        if anchor == "nw" and (y > self._height or y + 2 * pixels < 0 or x > self._width):  # a line of a long text that is not in view
            self._cut = True
            return
        if pixels < 4 and anchor == "nw":  # nobody can read it: a grey line is quicker and looks the same
            colour = look.blend(self._stage, self.colour(fill), self.palette["surface"], 0.5) if fill else ""
            self._create("rectangle", x, y + pixels // 3, x + max(1, round(len(text) * 0.5 * size * self.zoom)), y + pixels // 3 + 1, "-fill", colour, "-width", 0)
            return
        font = (self._family, -max(1, pixels), *(("bold",) if bold else ()))
        self._create("text", x, y, "-text", text, "-font", font, "-fill", self.colour(fill), "-anchor", anchor)

    def image(self, photo: tk.PhotoImage, left: float, top: float, right: float, bottom: float) -> None:
        """A picture in a box."""
        self._picture(_File(photo), (left, top, right, bottom), "")

    # -- the work behind it -------------------------------------------------------------------------------------

    def _closed(self, points: list[Point], fill: str, outline: str, line: int) -> None:
        if fill:
            self._create("polygon", *itertools.chain.from_iterable(points), "-fill", self.colour(fill), "-outline", "")
        if outline or fill:  # without an outline an edge in the colour of the inside, which makes it smooth
            self._edge([*points, points[0]], outline or fill, line or 2, bare=not outline)

    def _edge(self, points: list[Point], colour: str, line: int, bare: bool = False) -> None:
        """A line through these pixels: a smooth picture where that is worth its time, else a line of Tk's own."""
        slanted = any(a[0] != b[0] and a[1] != b[1] for a, b in itertools.pairwise(points))
        if slanted and self._stage.smooths:
            if bare:  # Tk fills the pixels whose left top corner is inside: half a pixel further than the picture
                points = [(x + 0.5, y + 0.5) for x, y in points]
            across, down = [x for x, _y in points], [y for _x, y in points]
            left, top = math.floor(min(across) - line / 2 - 1), math.floor(min(down) - line / 2 - 1)
            width, height = math.ceil(max(across) + line / 2 + 1) - left, math.ceil(max(down) + line / 2 + 1) - top
            if width * height <= SMOOTH_PIXELS and sum(math.dist(a, b) for a, b in itertools.pairwise(points)) * line <= SMOOTH_LENGTH:
                if self._seconds > 0:
                    began = time.perf_counter()
                    own = [(round(x - left, 2), round(y - top, 2)) for x, y in points]
                    self._place(paint.strokes(self._stage, width, height, [(own, line, self.colour(colour))]), left, top)
                    self._seconds -= time.perf_counter() - began
                    return
                self._rough = True
        if not bare:
            self._create("line", *itertools.chain.from_iterable(points), "-fill", self.colour(colour), "-width", line, "-capstyle", "round", "-joinstyle", "round")

    def _place(self, image: tk.PhotoImage, x: float, y: float) -> None:
        self._held.append(image)
        self._create("image", round(x), round(y), "-image", str(image), "-anchor", "nw")

    def _picture(self, file: _File, box: Box, name: str) -> None:
        zoom = self.zoom
        x0, y0 = self._x + round(box[0] * zoom), self._y + round(box[1] * zoom)
        width, height = max(1, round((box[2] - box[0]) * zoom)), max(1, round((box[3] - box[1]) * zoom))
        if file.picture is None or file.error:
            self._no_picture(file, x0, y0, width, height, name)
        if file.picture is None:
            file.ask(self._stage)
            return
        part = 0, 0, width, height
        if width * height > 1_500_000 or max(width, height) > 8000:  # only what is in view is made
            part = max(0, -x0), max(0, -y0), min(width, self._width - x0), min(height, self._height - y0)
            self._cut = True
            if part[0] >= part[2] or part[1] >= part[3]:
                return
        quick = self._seconds <= 0
        try:
            image, exact = self._stage.tile(file.picture, width, height, part, quick)
        except tk.TclError:  # a PhotoImage of a window that was closed
            file.error = "the picture is gone"
            self._no_picture(file, x0, y0, width, height, name)
            return
        self._rough = self._rough or not exact
        self._place(image, x0 + part[0], y0 + part[1])

    def _no_picture(self, file: _File, x: int, y: int, width: int, height: int, name: str) -> None:
        """A box in place of a picture that is not there yet, or cannot be read."""
        far = 100
        clipped = max(-far, x), max(-far, y), min(self._width + far, x + width), min(self._height + far, y + height)
        self._cut = True
        if clipped[0] >= clipped[2] or clipped[1] >= clipped[3]:
            return
        self._create("rectangle", *clipped, "-fill", self.colour("surface_alt"), "-outline", self.colour("danger" if file.error else "border"), "-width", 1)
        size, font = self._stage.px(20), self._stage.font(0.9)
        middle = x + width // 2, y + height // 2
        if min(width, height) >= size + 8:
            image = icons.image(self._stage, "warning" if file.error else "image", size, self.colour("danger" if file.error else "text_muted"))
            self._place(image, middle[0] - size // 2, middle[1] - size // 2)
        if height >= size + 3 * look.line_height(self._stage):
            text = ctl.fit_text(font, name, width - 8)
            self._create("text", middle[0], middle[1] + size // 2 + 2, "-text", text, "-font", str(font), "-fill", self.colour("text_muted"), "-anchor", "n")


def _rounded_points(x0: float, y0: float, x1: float, y1: float, radius: float) -> list[Point]:
    count = max(2, math.ceil(math.sqrt(radius) * 1.2))
    found = []
    for number, (x, y) in enumerate(((x1 - radius, y1 - radius), (x0 + radius, y1 - radius), (x0 + radius, y0 + radius), (x1 - radius, y0 + radius))):
        for step in range(count + 1):
            turn = math.pi / 2 * (number + step / count)
            found.append((round(x + radius * math.cos(turn), 3), round(y + radius * math.sin(turn), 3)))
    return found


def _scaled(widget: tk.Misc, picture: imageview.Picture, width: int, height: int, part: tuple[int, int, int, int], quick: bool) -> tk.PhotoImage:
    """The ``part`` of a picture that is scaled to ``width`` x ``height`` pixels. ``quick`` leaves the pixels rough."""
    size = part[2] - part[0], part[3] - part[1]
    if isinstance(picture, imageview.PillowPicture):
        module = imaging.pillow()
        fine = max(0, math.floor(math.log2(max(1.0, min(picture.width / width, picture.height / height)))))
        source = picture.levels[min(len(picture.levels) - 1, fine)]
        across, down = source.width / width, source.height / height
        area = part[0] * across, part[1] * down, min(source.width, part[2] * across), min(source.height, part[3] * down)
        shown = source.resize(size, module.Resampling.NEAREST if quick else module.Resampling.BICUBIC, box=area)
        file = io.BytesIO()
        shown.save(file, "PNG", compress_level=1) if shown.mode == "RGBA" else shown.save(file, "PPM")
        return tk.PhotoImage(master=widget, data=file.getvalue())
    photo = picture.photo  # type: ignore[attr-defined]
    if (width, height) == (picture.width, picture.height) and part == (0, 0, width, height):
        photo.width()  # raises when it is gone
        return photo
    grow, shrink = imaging.ratio(width, picture.width, at_least=True)
    tall, flat = imaging.ratio(height, picture.height, at_least=True)
    first, last = part[0] * picture.width // width, min(picture.width, -(-part[2] * picture.width // width) + 1)
    top, bottom = part[1] * picture.height // height, min(picture.height, -(-part[3] * picture.height // height) + 1)
    scaled, out = tk.PhotoImage(master=widget), tk.PhotoImage(master=widget, width=size[0], height=size[1])
    widget.tk.call(scaled, "copy", photo, "-from", first, top, last, bottom, "-zoom", grow, tall, "-subsample", shrink, flat)
    x, y = max(0, part[0] - round(first * width / picture.width)), max(0, part[1] - round(top * height / picture.height))
    x, y = min(x, scaled.width() - 1), min(y, scaled.height() - 1)
    widget.tk.call(out, "copy", scaled, "-from", x, y, min(scaled.width(), x + size[0]), min(scaled.height(), y + size[1]), "-to", 0, 0)
    return out


# -- what the mouse is doing --------------------------------------------------------------------------------------


class _Gesture:
    """Something that began with a button and lasts until it is let go. It counts as a click until the pointer has moved a
    little. ``follow`` gets the pointer in pixels, ``finish`` and ``cancel`` end it."""

    cursor = ""
    scrolls = False  # the view follows the pointer over its edge

    def __init__(self, view: SceneView, event: tk.Event, button: int = 1) -> None:
        self.view, self.button = view, button
        self.x, self.y = event.x, event.y
        self.start = view.camera.to_scene(event.x, event.y)
        self.moving = False

    def follow(self, x: int, y: int, state: int) -> None:
        raise NotImplementedError

    def way(self, x: int, y: int) -> Point:
        """How far the pointer went in the scene, also when the view moved."""
        now = self.view.camera.to_scene(x, y)
        return now[0] - self.start[0], now[1] - self.start[1]

    def finish(self) -> None:
        """The button was let go."""

    def cancel(self) -> None:
        """Put everything back."""


class _Pan(_Gesture):
    cursor = "fleur"

    def __init__(self, view: SceneView, event: tk.Event, button: int) -> None:
        super().__init__(view, event, button)
        self.before = view.camera

    def follow(self, x: int, y: int, state: int) -> None:
        self.view.pan(self.x - x, self.y - y)
        self.x, self.y = x, y

    def cancel(self) -> None:
        self.view.camera = Camera(self.view.zoom, self.before.left, self.before.top)


class _Move(_Gesture):
    cursor, scrolls = "fleur", True

    def __init__(self, view: SceneView, event: tk.Event, item: Item, alone: bool) -> None:
        """``alone``: a click without a drag chooses only this item."""
        super().__init__(view, event)
        self.item, self.alone = item, alone
        chosen = view.scene._chosen
        moved = [one for one in chosen if one.movable] if item in chosen else [item]
        self.places = {one: (one.x, one.y) for one in moved} if item.movable else {}
        box = item.scene_box
        self.corner = box[0], box[1]

    def follow(self, x: int, y: int, state: int) -> None:
        across, down = self.way(x, y)
        grid = self.view._snap_grid()
        if grid:  # the item under the pointer is what lies on the grid; the others keep their distance to it
            across, down = snapped(self.corner[0] + across, grid) - self.corner[0], snapped(self.corner[1] + down, grid) - self.corner[1]
        self.view.scene._shift(self.places, across, down)

    def finish(self) -> None:
        if self.moving:
            self.view.scene._record_move(self.places)
        elif self.alone and self.item in self.view.scene:
            self.view.scene.select(self.item)

    def cancel(self) -> None:
        if self.moving:
            self.view.scene._shift(self.places, 0, 0)


class _Resize(_Gesture):
    scrolls = True

    def __init__(self, view: SceneView, event: tk.Event, item: Item, handle: str) -> None:
        super().__init__(view, event)
        self.item, self.handle, self.before = item, handle, item.geometry()
        self.cursor = CURSORS.get(handle, "crosshair")

    def follow(self, x: int, y: int, state: int) -> None:
        if self.item in self.view.scene:
            self.item.restore(self.before)
            self.view._pull(self.item, self.handle, *self.way(x, y), keep=bool(state & SHIFT))

    def finish(self) -> None:
        if self.moving:
            self.view.scene._record_resize(self.item, self.before)

    def cancel(self) -> None:
        if self.item in self.view.scene:
            self.item.restore(self.before)


class _Band(_Gesture):
    scrolls = True

    def __init__(self, view: SceneView, event: tk.Event, adds: bool, toggles: bool) -> None:
        super().__init__(view, event)
        self.before = dict.fromkeys(view.scene.selection) if adds or toggles else {}
        self.toggles = toggles
        self.box: Box | None = None  # in the scene

    def follow(self, x: int, y: int, state: int) -> None:
        end = self.view.camera.to_scene(x, y)
        self.box = min(self.start[0], end[0]), min(self.start[1], end[1]), max(self.start[0], end[0]), max(self.start[1], end[1])
        scene = self.view.scene
        touched = dict.fromkeys(item for item in scene.items_in(*self.box) if item.selectable)
        kept = [item for item in self.before if item in scene and item.selectable and item.visible and not (self.toggles and item in touched)]
        self.view.stage.invalidate()
        scene._choose([*kept, *(item for item in touched if not (self.toggles and item in self.before))])

    def cancel(self) -> None:
        scene = self.view.scene
        scene._choose([item for item in self.before if item in scene and item.selectable and item.visible])


CURSORS = {"nw": "top_left_corner", "se": "bottom_right_corner", "ne": "top_right_corner", "sw": "bottom_left_corner",
           "n": "sb_v_double_arrow", "s": "sb_v_double_arrow", "e": "sb_h_double_arrow", "w": "sb_h_double_arrow"}
ARROWS = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1), "KP_Left": (-1, 0), "KP_Right": (1, 0), "KP_Up": (0, -1), "KP_Down": (0, 1)}


@dataclass(slots=True)
class _Drawn:
    """An item on the canvas: its pictures, where it was drawn and what it looked like then."""

    key: tuple[float, int]
    ids: list[int]
    held: list[tk.PhotoImage]
    x: int
    y: int
    revision: int
    cut: bool
    rough: bool
    tries: int = 0


class _Stage(ctl.Control):
    """The drawing area of a view. What is on the canvas stays there until it changes; places are in whole pixels and the
    canvas is moved as a whole when the view is, so an item looks the same wherever it is."""

    def __init__(self, view: SceneView, width: int, height: int) -> None:
        self.view = view
        self.camera = view._camera  # what is drawn now
        self.smooths = True
        self._shown: dict[Item, _Drawn] = {}
        self._keys: list[tuple[float, int]] = []
        self._by_key: dict[tuple[float, int], Item] = {}
        self._dirty: set[Item] = set()
        self._again: set[Item] = set()  # to be drawn anew although nothing about them changed
        self._anew = True
        self._seen: tuple[Any, ...] = ()  # the size and the place that the items on the canvas are for
        self._broken: weakref.WeakSet[Item] = weakref.WeakSet()
        self._tiles: OrderedDict[tuple[Any, ...], tuple[tk.PhotoImage, imageview.Picture]] = OrderedDict()
        self._rest_job: str | None = None
        self._resting = True  # the zoom has not changed for a while
        super().__init__(view, width=width, height=height)

    # -- what has to be drawn -------------------------------------------------------------------------------------

    def touch(self, item: Item) -> None:
        self._dirty.add(item)
        self.invalidate()

    def start_over(self) -> None:
        """Draw everything anew."""
        self._anew = True
        self.invalidate()

    def _apply_enabled(self) -> None:
        self.start_over()

    @property
    def room(self) -> tuple[int, int]:
        """The size, or the one asked for while there is no window yet."""
        width, height = self.winfo_width(), self.winfo_height()
        return (width, height) if width > 3 and height > 3 else (int(self["width"]), int(self["height"]))

    def _origin(self) -> tuple[int, int]:
        """The pixels of the scene place 0, 0."""
        return round(-self.camera.left * self.camera.zoom), round(-self.camera.top * self.camera.zoom)

    def redraw(self) -> None:
        self._job = None
        if not look.alive(self):
            return
        self.view._arrange()
        camera = self.view.camera
        if camera.zoom != self.camera.zoom:
            self._anew, self._resting = True, False
            self._rest(REST_MS)
        if self._anew:
            self.camera = camera
            super().redraw()
            return
        old = self._origin()
        self.camera = camera
        now = self._origin()
        self.delete("over", "grid")
        if old != now:
            self.tk.call(str(self), "move", "all", now[0] - old[0], now[1] - old[1])
            for drawn in self._shown.values():
                drawn.x += now[0] - old[0]
                drawn.y += now[1] - old[1]
        palette = look.colours(self, self._override)
        self._change(palette)
        if self._anew:  # so much changed that everything is quicker
            super().redraw()
            return
        self._finish(palette)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self._shown, self._keys, self._by_key = {}, [], {}
        self._dirty.clear()
        self._again.clear()
        self._anew = False
        wanted = sorted(self._in_view(width, height), key=_place_in_order)
        self.smooths = len(wanted) <= SMOOTH_ITEMS
        painter = self._painter(palette)
        for item in wanted:
            self._keys.append(self._draw_item(painter, item).key)
        self._seen = width, height, *self._origin()
        self._finish(palette)

    def _painter(self, palette: dict[str, str]) -> Painter:
        return Painter(self, palette, *self.room, SMOOTH_SECONDS if self._resting else 0)

    def _in_view(self, width: int, height: int) -> list[Item]:
        edge = 3  # pixels: a line is never thinner than one, and places are rounded
        return self.view.scene._index.query(self.camera.box_to_scene((-edge, -edge, width + edge, height + edge)))

    def _change(self, palette: dict[str, str]) -> None:
        """Bring the canvas up to date with what changed and with what came into view."""
        width, height = self.room
        index, seen = self.view.scene._index, (width, height, *self._origin())
        dirty, self._dirty = self._dirty, set()
        dirty |= self._again
        if seen != self._seen:
            self._seen = seen
            wanted = set(self._in_view(width, height))
            gone = [item for item in self._shown if item not in wanted]
            dirty |= wanted.difference(self._shown)
            dirty.update(item for item, drawn in self._shown.items() if drawn.cut)
        else:
            view = grown(self.camera.box_to_scene((0, 0, width, height)), 3 / self.camera.zoom)
            wanted = {item for item in dirty if item in index and meets(index._boxes[item], view)}
            gone = [item for item in dirty if item not in wanted and item in self._shown]
        for item in gone:
            self._wipe(item)
        again, self._again = self._again, set()
        anew = []
        for item in dirty:
            if item not in wanted:
                continue
            drawn = self._shown.get(item)
            if drawn is None or drawn.revision != item._revision or drawn.cut or item in again or drawn.key != _place_in_order(item):
                anew.append(item)
                continue
            x, y = self._pixels(item)
            if (x, y) != (drawn.x, drawn.y):
                for number in drawn.ids:
                    self.tk.call(str(self), "move", number, x - drawn.x, y - drawn.y)
                drawn.x, drawn.y = x, y
        self.smooths = len(self._shown) <= SMOOTH_ITEMS
        if len(anew) > MANY:
            self._anew = True
            return
        painter = self._painter(palette)
        for item in sorted(anew, key=_place_in_order):
            old = self._shown.get(item)
            self._wipe(item)
            drawn = self._draw_item(painter, item)
            if old is not None and item in again:
                drawn.tries = old.tries + 1
            place = bisect.bisect(self._keys, drawn.key)
            above = next((self._shown[self._by_key[key]].ids[0] for key in itertools.islice(self._keys, place, None) if self._shown[self._by_key[key]].ids), None)
            self._keys.insert(place, drawn.key)
            if above is not None:
                for number in drawn.ids:
                    self.tk.call(str(self), "lower", number, above)

    def _pixels(self, item: Item) -> tuple[int, int]:
        origin = self._origin()
        return origin[0] + round(item.x * self.camera.zoom), origin[1] + round(item.y * self.camera.zoom)

    def _draw_item(self, painter: Painter, item: Item) -> _Drawn:
        x, y = self._pixels(item)
        painter.start(x, y)
        try:
            item.paint(painter)
        except Exception:  # noqa: BLE001 - an item with a fault must not take the others with it, nor report it at every redraw
            for number in painter._ids:
                self.tk.call(str(self), "delete", number)
            painter.start(x, y)
            painter.rect(*item._bounds(), outline="danger")
            if item not in self._broken:
                self._broken.add(item)
                self._root().report_callback_exception(*sys.exc_info())
        drawn = _Drawn(_place_in_order(item), painter._ids, painter._held, x, y, item._revision, painter._cut, painter._rough)
        self._shown[item] = drawn
        self._by_key[drawn.key] = item
        return drawn

    def _wipe(self, item: Item) -> None:
        drawn = self._shown.pop(item, None)
        if drawn is not None:
            self.tk.call(str(self), "delete", *drawn.ids)
            del self._keys[bisect.bisect_left(self._keys, drawn.key)]
            del self._by_key[drawn.key]

    def tile(self, picture: imageview.Picture, width: int, height: int, part: tuple[int, int, int, int], quick: bool) -> tuple[tk.PhotoImage, bool]:
        """A scaled picture, and whether it is as good as it gets."""
        key = id(getattr(picture, "photo", picture)), width, height, part
        found = self._tiles.get(key)
        exact = not quick or not isinstance(picture, imageview.PillowPicture)
        if found is None:
            found = _scaled(self, picture, width, height, part, quick), picture  # the picture is held, or its id could come again
            if exact:
                self._tiles[key] = found
                while len(self._tiles) > TILES:
                    self._tiles.popitem(last=False)
        else:
            self._tiles.move_to_end(key)
            exact = True
        return found[0], exact

    # -- smooth edges, once there is time ---------------------------------------------------------------------------

    def _rest(self, delay: int) -> None:
        if self._rest_job is not None:
            look.cancel_later(self, self._rest_job)
        self._rest_job = look.later(self, self._smooth, delay)

    def _smooth(self) -> None:
        self._rest_job, self._resting = None, True
        self._again.update(self._rough())
        if self._again:
            self.invalidate()

    def _rough(self) -> list[Item]:
        if not self.smooths:
            return []
        return [item for item, drawn in self._shown.items() if drawn.rough and drawn.tries < SMOOTH_TRIES]

    def _forget(self, event: tk.Event) -> None:
        super()._forget(event)
        if event.widget is self and self._rest_job is not None:
            look.cancel_later(self, self._rest_job)
            self._rest_job = None

    # -- what is drawn around the items ---------------------------------------------------------------------------

    def _finish(self, palette: dict[str, str]) -> None:
        self._pictures = []
        width, height = self.room
        self._draw_grid(width, height, palette)
        if self.enabled:
            self._draw_marks(width, height, palette)
        gesture = self.view._gesture
        if isinstance(gesture, _Band) and gesture.box is not None:
            left, top, right, bottom = (round(edge) for edge in self.camera.box_to_view(gesture.box))
            self.create_rectangle(max(-9, left), max(-9, top), min(width + 9, right), min(height + 9, bottom), width=1, tags=("over", "band"),
                                  outline=palette["text"] if self.classic else palette["accent"], dash=(2, 2) if self.classic else "")
        if self._rest_job is None and self._resting and self._rough():
            self._rest(1)

    def _draw_grid(self, width: int, height: int, palette: dict[str, str]) -> None:
        step = self.view.grid_step
        if not step or not self.view.show_grid:
            return
        while step * self.camera.zoom < self.px(9):
            step *= 5
        colour = look.blend(self, palette["surface"], palette["border"], 0.45)
        left, top, right, bottom = self.camera.box_to_scene((0, 0, width, height))
        origin, zoom = self._origin(), self.camera.zoom
        for number in range(math.ceil(left / step), math.floor(right / step) + 1):
            x = origin[0] + round(number * step * zoom)
            self.tk.call(str(self), "create", "line", x, 0, x, height, "-fill", colour, "-tags", "grid")
        for number in range(math.ceil(top / step), math.floor(bottom / step) + 1):
            y = origin[1] + round(number * step * zoom)
            self.tk.call(str(self), "create", "line", 0, y, width, y, "-fill", colour, "-tags", "grid")
        if self.find_withtag("grid"):
            self.tag_lower("grid")

    def _draw_marks(self, width: int, height: int, palette: dict[str, str]) -> None:
        """The frames around what is chosen, and the handles."""
        colour = look.style_colour(self, "focus", palette["accent"]) if self._focused else palette["text_muted"]
        origin, zoom, gap = self._origin(), self.camera.zoom, self.px(2)
        for item in self.view.scene._chosen:
            if item not in self._shown:
                continue
            x, y = origin[0] + round(item.x * zoom), origin[1] + round(item.y * zoom)
            box = item.box()
            left, top = max(-9, x + round(box[0] * zoom) - gap), max(-9, y + round(box[1] * zoom) - gap)
            right, bottom = min(width + 9, x + round(box[2] * zoom) + gap), min(height + 9, y + round(box[3] * zoom) + gap)
            self.tk.call(str(self), "create", "rectangle", left, top, right, bottom, "-outline", colour, "-tags", "over mark")
        half = self.px(9) / 2
        for x, y in self.view.grips().values():
            if -half <= x <= width + half and -half <= y <= height + half:
                if self.classic:
                    self.round_rect(x - half, y - half, x + half, y + half, 0, fill=palette["window"], tags="over handle", relief="raised")
                else:
                    self.round_rect(x - half, y - half, x + half, y + half, self.px(2), fill=palette["surface"], outline=colour, width=self.px(1.5), tags="over handle")


# -- the view -----------------------------------------------------------------------------------------------------


class SceneView(look.StateOption, tk.Frame):
    """Shows a ``Scene`` and lets a person work on it. See the module text for the mouse, the keys and the events.

    ``grid_step`` is the distance of the grid lines in scene units, 0 for none; ``show_grid`` draws them and ``snap`` makes moves and
    resizes stop at them. ``variable`` (a DoubleVar) holds the zoom. ``outlined=False`` leaves out the box around the view,
    for a panel that has one. ``width`` and ``height`` are in pixels."""

    def __init__(self, master: tk.Misc, scene: Scene | None = None, zoom: float = 1.0, grid_step: float = 0, show_grid: bool = True, snap: bool = True,
                 variable: tk.Variable | None = None, outlined: bool = True, state: str = "normal", width: int | None = None, height: int | None = None,
                 **options: Any) -> None:
        self._init_state(self._check_state(state))
        if variable is not None and (not isinstance(variable, tk.Variable) or isinstance(variable, (tk.IntVar, tk.BooleanVar))):
            raise ValueError(f"variable must be a DoubleVar or a StringVar, which can hold a fraction, not {variable!r}")
        self._scene = self._check_scene(scene if scene is not None else Scene())
        self._grid = _length(grid_step, "grid_step")
        self._show_grid, self._snaps = _flag(show_grid, "show_grid"), _flag(snap, "snap")
        self._camera = Camera(_check_zoom(zoom))
        wide = look.px(master, 480) if width is None else ctl.whole(width, "width", 1, 32000)
        high = look.px(master, 360) if height is None else ctl.whole(height, "height", 1, 32000)
        super().__init__(master, width=wide, height=high, borderwidth=0, highlightthickness=0, takefocus=0, **options)
        self.on_select: Callable[[tuple[Item, ...]], Any] | None = None
        self.on_move: Callable[[tuple[Item, ...]], Any] | None = None
        self.on_resize: Callable[[Item], Any] | None = None
        self.on_open: Callable[[Item], Any] | None = None
        self.on_zoom: Callable[[float], Any] | None = None
        self._gesture: _Gesture | None = None
        self._pointer = (0, 0, 0)
        self._scroll_job: str | None = None
        self._scroll_due = 0.0  # when it should run
        self._space = False  # it is held down
        self._space_job: str | None = None
        self._fit_waits: int | None = None  # the margin of a ``fit`` that was called before the view had its size
        self._held_range: dict[int, tuple[float, float]] = {}  # of a scroll bar that is being dragged
        self._variable = variable
        self.outlined = bool(outlined)

        inset = look.px(self, look.Backing.INSET) if self.outlined else 0
        self.backing = fieldbox.Edge(self) if self.outlined else None
        self.stage = _Stage(self, max(1, wide - 2 * inset), max(1, high - 2 * inset))
        self.bars = (ttk.Scrollbar(self, orient="horizontal", command=lambda *how: self._scroll(0, how), takefocus=0),
                     ttk.Scrollbar(self, orient="vertical", command=lambda *how: self._scroll(1, how), takefocus=0))
        self.grid_propagate(False)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(2, minsize=inset)
        self.rowconfigure(2, minsize=inset)
        self.stage.grid(row=0, column=0, sticky="nsew", padx=(inset, 0), pady=(inset, 0))
        self.bars[0].grid(row=1, column=0, sticky="ew", padx=(inset, 0))
        self.bars[1].grid(row=0, column=1, sticky="ns", pady=(inset, 0))
        for axis, bar in enumerate(self.bars):
            bar.grid_remove()
            bar.bind("<ButtonPress-1>", lambda _event, axis=axis: self._held_range.update({axis: self._range(axis)}), add="+")
            bar.bind("<ButtonRelease-1>", lambda _event: self._bar_let_go(), add="+")
        self.bind("<Configure>", self._resized, add="+")
        self.bind("<Destroy>", self._closed, add="+")
        self._listen()
        if variable is not None:
            try:
                self._camera = Camera(_check_zoom(float(variable.get())))
            except (tk.TclError, ValueError):  # a new variable is empty or 0
                variable.set(self.zoom)
            look.trace(self, variable, self._from_variable)
        self._scene._attach(self)
        look.follow(self, self.restyle)
        self.restyle()
        self._apply_enabled()

    @staticmethod
    def _check_scene(scene: Any) -> Scene:
        if not isinstance(scene, Scene):
            raise TypeError(f"scene must be a Scene, not {scene!r}")
        return scene

    def _listen(self) -> None:
        listen = self.stage.listen
        listen("<ButtonPress-1>", self._press)
        listen("<Double-ButtonPress-1>", self._double)
        listen("<Triple-ButtonPress-1>", self._press)
        listen("<ButtonPress-2>", self._press_middle)
        for button in (1, 2):
            listen(f"<B{button}-Motion>", self._drag)
            listen(f"<ButtonRelease-{button}>", self._release)
        listen("<Motion>", self._hover)
        listen("<Unmap>", lambda _event: self.cancel())
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            listen(sequence, self._wheel)
        listen("<KeyPress>", self._key)
        listen("<KeyRelease-space>", self._space_up)
        listen("<FocusIn>", lambda _event: self._paint_edge(True))
        listen("<FocusOut>", lambda _event: self._focus_lost())

    # -- options ------------------------------------------------------------------------------------------------

    @property
    def scene(self) -> Scene:
        return self._scene

    @scene.setter
    def scene(self, scene: Scene) -> None:
        self._check_scene(scene)
        if scene is not self._scene:
            self.cancel()
            self._scene._detach(self)
            self._scene = scene
            scene._attach(self)
            self.stage.start_over()

    @property
    def grid_step(self) -> float:
        """The distance of the grid lines in scene units; 0 for no grid."""
        return self._grid

    @grid_step.setter
    def grid_step(self, step: float) -> None:
        self._grid = _length(step, "grid_step")
        self.stage.invalidate()

    @property
    def show_grid(self) -> bool:
        return self._show_grid

    @show_grid.setter
    def show_grid(self, shown: bool) -> None:
        self._show_grid = _flag(shown, "show_grid")
        self.stage.invalidate()

    @property
    def snap(self) -> bool:
        return self._snaps

    @snap.setter
    def snap(self, snap: bool) -> None:
        self._snaps = _flag(snap, "snap")

    def _snap_grid(self) -> float:
        return self._grid if self._snaps else 0.0

    @property
    def variable(self) -> tk.Variable | None:
        return self._variable

    # -- the camera ---------------------------------------------------------------------------------------------

    @property
    def camera(self) -> Camera:
        """The zoom and the place in view. It can be set, for example to what another view shows."""
        return self._camera

    @camera.setter
    def camera(self, camera: Camera) -> None:
        if not isinstance(camera, Camera):
            raise TypeError(f"camera must be a Camera, not {camera!r}")
        _check_zoom(camera.zoom)
        ctl.number(camera.left, "left")
        ctl.number(camera.top, "top")
        self._fit_waits = None
        self._look_at(camera)

    def _look_at(self, camera: Camera) -> None:
        far = 2 * LIMIT
        camera = Camera(float(camera.zoom), max(-far, min(far, camera.left)), max(-far, min(far, camera.top)))
        if camera == self._camera:
            return
        zoomed, self._camera = camera.zoom != self._camera.zoom, camera
        self.stage.invalidate()
        if zoomed:
            if self._variable is not None:
                self._variable.set(camera.zoom)
            if look.alive(self):
                self._told("on_zoom", camera.zoom)

    @property
    def zoom(self) -> float:
        """Pixels for one unit of the scene. Setting it keeps the middle of the view in place."""
        return self._camera.zoom

    @zoom.setter
    def zoom(self, zoom: float) -> None:
        self.zoom_to(zoom)

    def zoom_to(self, zoom: float, at: tuple[float, float] | None = None) -> None:
        """Another zoom; the place ``at`` in the view (its middle when left out) stays where it is."""
        x, y = at if at is not None else (self.stage.room[0] / 2, self.stage.room[1] / 2)
        self._fit_waits = None
        self._look_at(self._camera.zoomed(_check_zoom(zoom), x, y))

    def zoom_by(self, steps: int, at: tuple[float, float] | None = None) -> None:
        """Zoom in, or out below zero. It stops at the actual size on the way."""
        old = self.zoom
        wanted = old * STEP ** ctl.whole(steps, "steps", -200, 200)
        if old < 1 < wanted or wanted < 1 < old or abs(wanted - 1) < 0.02:
            wanted = 1.0
        self.zoom_to(max(SMALLEST, min(LARGEST, wanted)), at)

    def fit(self, items: Iterable[Item] | None = None, margin: int = 24) -> None:
        """Show everything, or these items, in the middle of the view. What is small is not enlarged. A view that has no size
        yet does it once it has one."""
        ctl.whole(margin, "margin", 0)
        if items is None:
            box = self._scene.bounds
        else:
            wanted = list(items)
            for item in wanted:
                self._scene._check_own(item)
            box = around(item._scene_bounds() for item in wanted)
        self._fit_waits = margin if items is None and self.winfo_width() < 4 else None
        if box is not None:
            self._look_at(Camera.fitting(box, *self._whole_room(), look.px(self, margin) if margin else 0, 1.0))

    def pan(self, across: float, down: float) -> None:
        """Move the view over the scene, in pixels. A bit of the content always stays in view."""
        wanted, now, bounds = self._camera.panned(across, down), self._camera, self._scene.bounds
        left, top = wanted.left, wanted.top
        if bounds is not None:
            room, kept = self.stage.room, look.px(self, KEPT_IN_VIEW)
            left = _held(left, now.left, bounds[0] - (room[0] - kept) / now.zoom, bounds[2] - kept / now.zoom)
            top = _held(top, now.top, bounds[1] - (room[1] - kept) / now.zoom, bounds[3] - kept / now.zoom)
        self._fit_waits = None
        self._look_at(Camera(now.zoom, left, top))

    def center_on(self, x: float, y: float) -> None:
        """Put a place of the scene in the middle of the view."""
        self._fit_waits = None
        self._look_at(Camera.centred(self.zoom, _number(x, "x"), _number(y, "y"), *self.stage.room))

    def see(self, item: Item) -> None:
        """Move the view as little as it takes to show an item."""
        self._scene._check_own(item)
        gap, room = look.px(self, 12) / self.zoom, self.stage.room
        box, camera = grown(item._scene_bounds(), gap), self._camera
        places = []
        for first, last, start, size in ((box[0], box[2], camera.left, room[0] / self.zoom), (box[1], box[3], camera.top, room[1] / self.zoom)):
            places.append(first if first < start or last - first > size else last - size if last > start + size else start)
        self._look_at(Camera(self.zoom, *places))

    def item_at(self, x: float, y: float) -> Item | None:
        """The highest item at a place of the view, in pixels, with a little help for what is thin."""
        return self._scene.item_at(*self._camera.to_scene(x, y), self._slack())

    def _slack(self) -> float:
        return look.px(self, 4) / self.zoom

    def _from_variable(self) -> None:
        with contextlib.suppress(tk.TclError, ValueError):  # half typed text in an entry with the same variable
            zoom = _check_zoom(float(self._variable.get()))  # type: ignore[union-attr]
            if zoom != self.zoom:
                self.zoom_to(zoom)

    # -- scroll bars --------------------------------------------------------------------------------------------

    def _whole_room(self) -> tuple[int, int]:
        """The room for the drawing without scroll bars."""
        inset = look.px(self, look.Backing.INSET) if self.outlined else 0
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            width, height = int(self["width"]), int(self["height"])
        return max(1, width - 2 * inset), max(1, height - 2 * inset)

    def _range(self, axis: int) -> tuple[float, float]:
        """What a scroll bar reaches: all items and what is in view."""
        if axis in self._held_range:
            return self._held_range[axis]
        start = (self._camera.left, self._camera.top)[axis]
        end = start + self.stage.room[axis] / self.zoom
        bounds = self._scene.bounds
        return (start, end) if bounds is None else (min(start, bounds[axis]), max(end, bounds[axis + 2]))

    def _arrange(self) -> None:
        """Show the scroll bars that are needed, with their places."""
        room, bounds = self._whole_room(), self._scene.bounds
        if self._gesture is None and not self._held_range and self.winfo_width() > 3:
            thick = self.bars[0].winfo_reqheight(), self.bars[1].winfo_reqwidth()
            needed = [False, False]
            for _again in range(2):  # one bar takes room, which can make the other one necessary
                for axis, start in enumerate((self._camera.left, self._camera.top)):
                    end = start + (room[axis] - (thick[1 - axis] if needed[1 - axis] else 0)) / self.zoom
                    pixel = 1 / self.zoom
                    needed[axis] = bounds is not None and (bounds[axis] < start - pixel or bounds[axis + 2] > end + pixel)
            for wanted, bar in zip(needed, self.bars):
                if wanted != bool(bar.winfo_manager()):
                    bar.grid() if wanted else bar.grid_remove()
        for axis, bar in enumerate(self.bars):
            low, high = self._range(axis)
            start = (self._camera.left, self._camera.top)[axis]
            whole = max(high - low, 1e-12)
            bar.set(max(0.0, (start - low) / whole), min(1.0, (start + self.stage.room[axis] / self.zoom - low) / whole))

    def _scroll(self, axis: int, how: tuple[str, ...]) -> None:
        if not self.enabled:
            return
        if how[0] == "moveto":
            low, high = self._range(axis)
            place = low + float(how[1]) * (high - low)
            camera = self._camera
            self._look_at(Camera(self.zoom, place, camera.top) if axis == 0 else Camera(self.zoom, camera.left, place))
        else:
            way = int(how[1]) * (self.stage.room[axis] * 0.9 if how[2].startswith("page") else look.px(self, 40))
            self.pan(*((way, 0) if axis == 0 else (0, way)))

    def _bar_let_go(self) -> None:
        self._held_range.clear()
        self.stage.invalidate()

    def _resized(self, event: tk.Event) -> None:
        if event.widget is self:
            if self._fit_waits is not None and event.width > 3:
                self.fit(margin=self._fit_waits)
            self.stage.invalidate()

    # -- handles ------------------------------------------------------------------------------------------------

    def grips(self) -> dict[str, tuple[float, float]]:
        """The handles that show now and their places in the view, in pixels."""
        chosen = self._scene._chosen
        if len(chosen) != 1 or not self.enabled:
            return {}
        item = next(iter(chosen))
        if item not in self._scene._index:
            return {}
        box, zoom, out = item.box(), self.zoom, look.px(self, 2)
        x, y = self.stage._pixels(item)
        found = {}
        for name, (across, down) in item.handles().items():
            place = [x + across * zoom, y + down * zoom]
            if name in BOX_HANDLES:
                if len(name) == 1 and min(box[2] - box[0], box[3] - box[1]) * zoom < look.px(self, 30) and len(item.handles()) > 2:
                    continue  # on a small item the corners take all the room
                place[0] += out * (("e" in name) - ("w" in name))
                place[1] += out * (("s" in name) - ("n" in name))
            found[name] = (place[0], place[1])
        return found

    def _grip_at(self, x: int, y: int) -> str:
        reach = look.px(self, 7)
        near = [(math.hypot(x - at[0], y - at[1]), name) for name, at in self.grips().items() if max(abs(x - at[0]), abs(y - at[1])) <= reach]
        return min(near)[1] if near else ""

    def _pull(self, item: Item, handle: str, across: float, down: float, keep: bool = False, snaps: tuple[bool, bool] = (True, True)) -> None:
        """Move a handle of an item, to the grid when there is one. ``snaps``: whether it goes to the lines across and down."""
        grid = self._snap_grid()
        if grid:
            start, place = item.handles().get(handle, (0.0, 0.0)), item.scene_position
            if snaps[0]:
                across = snapped(place[0] + start[0] + across, grid) - place[0] - start[0]
            if snaps[1]:
                down = snapped(place[1] + start[1] + down, grid) - place[1] - start[1]
        item.pull(handle, across, down, keep)

    # -- the mouse ----------------------------------------------------------------------------------------------

    def _press(self, event: tk.Event) -> None:
        if not self.enabled or self._gesture is not None:
            return
        if self._space:
            self._begin(_Pan(self, event, 1))
            return
        grip = self._grip_at(event.x, event.y)
        if grip:
            self._begin(_Resize(self, event, self._scene.selection[0], grip))
            return
        item, state = self.item_at(event.x, event.y), int(event.state)
        toggles, adds = bool(state & CONTROL), bool(state & SHIFT)
        if item is None or not (item.selectable or item.movable):
            if not toggles and not adds:
                self._scene.select()
            self._start_if_alive(lambda: _Band(self, event, adds, toggles))
            return
        alone = False
        if item.selectable:
            chosen = item in self._scene.selection
            if toggles:
                self._scene.toggle(item)
                if chosen:
                    return
            elif not chosen:
                self._scene.select(item, add=adds)
            else:
                alone = not adds
        self._start_if_alive(lambda: _Move(self, event, item, alone) if item in self._scene else None)

    def _start_if_alive(self, make: Callable[[], _Gesture | None]) -> None:
        """A callback may have closed the view or begun something else."""
        if look.alive(self) and self.enabled and self._gesture is None:
            gesture = make()
            if gesture is not None:
                self._begin(gesture)

    def _begin(self, gesture: _Gesture) -> None:
        self._gesture = gesture
        if isinstance(gesture, _Pan):
            self._cursor(gesture.cursor)

    def _press_middle(self, event: tk.Event) -> None:
        if self.enabled and self._gesture is None:
            self.stage.focus_set()
            self._begin(_Pan(self, event, 2))

    def _double(self, event: tk.Event) -> None:
        if not self.enabled or self._gesture is not None:
            return
        item = self.item_at(event.x, event.y)
        if item is None or int(event.state) & (SHIFT | CONTROL) or self._space or self._grip_at(event.x, event.y):
            self._press(event)
            return
        if item.selectable:
            self._scene.select(item)
        self._open(item)

    def _open(self, item: Item) -> None:
        if look.alive(self) and item in self._scene:
            self._told("on_open", item)

    def _drag(self, event: tk.Event) -> None:
        gesture = self._gesture
        if gesture is None:
            return
        self._pointer = event.x, event.y, int(event.state)
        if not gesture.moving:
            if max(abs(event.x - gesture.x), abs(event.y - gesture.y)) < look.px(self, 3) and not isinstance(gesture, _Pan):
                return
            gesture.moving = True
            self._cursor(gesture.cursor)
        gesture.follow(*self._pointer)
        if self._gesture is gesture and gesture.scrolls and self._scroll_job is None and self._outside() != (0, 0):
            self._scroll_soon(SCROLL_MS)

    def _scroll_soon(self, delay: int) -> None:
        self._scroll_due = time.monotonic() + delay / 1000
        self._scroll_job = look.later(self, self._scroll_on, delay)

    def _outside(self) -> tuple[int, int]:
        """How far the pointer is over the edge of the view."""
        width, height = self.stage.room
        x, y, _state = self._pointer
        return min(0, x) + max(0, x - width + 1), min(0, y) + max(0, y - height + 1)

    def _scroll_on(self) -> None:
        """The pointer is held outside the view: go on in its direction."""
        self._scroll_job = None
        across, down = self._outside()
        if self._gesture is None or (across, down) == (0, 0):
            return
        most = look.px(self, 40)
        now = self._camera.panned(max(-most, min(most, across)), max(-most, min(most, down)))
        self._look_at(now)
        late = max(0.0, time.monotonic() - self._scroll_due)  # drawing takes longer than a step: leave time for everything else
        self._gesture.follow(*self._pointer)
        if self._gesture is not None:
            self._scroll_soon(min(SLOWEST_SCROLL_MS, SCROLL_MS + round(2000 * late)))

    def _release(self, event: tk.Event) -> None:
        if self._gesture is not None and event.num == self._gesture.button:
            self._end().finish()

    def _end(self) -> Any:
        """Stop following the pointer; the gesture is returned to be finished or cancelled."""
        gesture, self._gesture = self._gesture, None
        if self._scroll_job is not None:
            look.cancel_later(self, self._scroll_job)
            self._scroll_job = None
        self._cursor("")
        self.stage.invalidate()
        return gesture

    def cancel(self) -> bool:
        """Stop what the mouse is doing and put everything back; False when it was doing nothing."""
        if self._gesture is None:
            return False
        self._end().cancel()
        return True

    def _hover(self, event: tk.Event) -> None:
        if self._gesture is not None:
            if not int(event.state) & (0x100 << (self._gesture.button - 1)):  # the button was let go where nobody saw it
                self._end().finish()
            return
        if self.enabled:
            self._cursor("fleur" if self._space else CURSORS.get(grip, "crosshair") if (grip := self._grip_at(event.x, event.y)) else "")

    def _cursor(self, name: str) -> None:
        if look.alive(self.stage) and str(tk.Canvas.cget(self.stage, "cursor")) != name:
            tk.Canvas.configure(self.stage, cursor=name)

    def _wheel(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        number, delta, state = event.num, event.delta, int(event.state)
        steps = {4: 1.0, 5: -1.0}.get(number, 0.0) if number in (4, 5) else delta / (1 if self.tk.call("tk", "windowingsystem") == "aqua" else 120)  # type: ignore[call-overload]
        if not steps:
            return None
        before = self._camera
        if state & CONTROL:
            whole = max(1, round(abs(steps))) * (1 if steps > 0 else -1)
            self.zoom_by(max(-200, min(200, whole)), (event.x, event.y))
        else:
            way = -steps * look.px(self, 40)
            self.pan(*((way, 0) if state & SHIFT else (0, way)))
        if self._gesture is not None and self._gesture.moving:
            self._gesture.follow(event.x, event.y, state)
        return "break" if self._camera != before or state & CONTROL else None  # at the end what is around may scroll

    # -- the keyboard -------------------------------------------------------------------------------------------

    def _key(self, event: tk.Event) -> str | None:
        state, name = int(event.state), event.keysym
        system = self.tk.call("tk", "windowingsystem")
        control = bool(state & (0x8 if system == "aqua" else CONTROL))
        alt = bool(state & (0x10 if system == "aqua" else 0x20000 if system == "win32" else 0x8))
        if not self.enabled or alt:
            return None  # those are shortcuts of the program
        if name == "Escape":
            if self.cancel():
                return "break"
            if not self._scene.selection:
                return None  # it may close the dialog around the view
            self._scene.select()
            return "break"
        action = self._action(name, control, bool(state & SHIFT))
        if action is None:
            return None
        if self._gesture is None or name == "space":
            action()
        return "break"

    def _action(self, name: str, control: bool, shift: bool) -> Callable[[], Any] | None:
        """What a key does, or None when it is not one of the view."""
        if name in ARROWS:
            across, down = ARROWS[name]
            if control and shift:
                return lambda: self._nudge_size(across, down)
            if not control and any(item.movable for item in self._scene.selection):
                return lambda: self._nudge(across, down, 10 if shift else 1)
            far = self.stage.room[0] * 0.9 if across else self.stage.room[1] * 0.9
            way = far if shift else look.px(self, 40)
            return lambda: self.pan(across * way, down * way)
        if name in ("plus", "equal", "KP_Add"):
            return lambda: self.zoom_by(1)
        if name in ("minus", "KP_Subtract"):
            return lambda: self.zoom_by(-1)
        if name in ("0", "KP_0"):
            return lambda: self.zoom_to(1.0)
        letter = name.lower() if len(name) == 1 else ""
        if control:
            if letter == "z":
                return self._scene.redo if shift else self._scene.undo
            return {"y": self._scene.redo, "a": self._scene.select_all}.get(letter)
        if letter == "f":
            return self.fit
        if name == "space":
            return self._space_down
        if name in ("Next", "Prior", "KP_Next", "KP_Prior"):
            return lambda: self._step(1 if name.endswith("Next") else -1, shift)
        if name in ("Home", "End", "KP_Home", "KP_End"):
            return lambda: self._step_to(0 if name.endswith("Home") else -1, shift)
        if name in ("Return", "KP_Enter") and len(self._scene.selection) == 1:
            return lambda: self._open(self._scene.selection[0])
        return None

    def _nudge(self, across: int, down: int, units: int) -> None:
        moved = [item for item in self._scene.selection if item.movable]
        grid = self._snap_grid()
        if grid:
            corner = around(item.scene_box for item in moved)
            assert corner is not None
            ways = []
            for place, way in ((corner[0], across), (corner[1], down)):  # what lies between two lines goes to the next one first
                steps = place / grid
                on = math.isclose(steps, round(steps), abs_tol=1e-6)
                target = round(steps) + way * units if on else (math.floor(steps) + units if way > 0 else math.ceil(steps) - units)
                ways.append(target * grid - place if way else 0.0)
            self._scene.move(moved, ways[0], ways[1], merge="keys")
        else:
            self._scene.move(moved, across * units, down * units, merge="keys")
        if look.alive(self) and len(moved) == 1 and moved[0] in self._scene:
            self.see(moved[0])

    def _nudge_size(self, across: int, down: int) -> None:
        """Pull the right bottom corner of the chosen item, or the last point of a line."""
        chosen = self._scene.selection
        if len(chosen) != 1:
            return
        item, step = chosen[0], self._snap_grid() or 1.0
        handles = list(item.handles())
        useful = [name for name in handles if name not in BOX_HANDLES or (("e" in name) if across else ("s" in name)) and "n" not in name and "w" not in name]
        if not useful:
            return
        before = item.geometry()
        self._pull(item, "se" if "se" in useful else useful[-1], across * step, down * step, snaps=(across != 0, down != 0))
        self._scene._record_resize(item, before, "keys")

    def _step(self, way: int, add: bool) -> None:
        """Choose the next item, or the previous one, in the order from the back to the front."""
        items, chosen = self._selectable(), self._scene.selection
        if items:
            last = items.index(chosen[-1]) if chosen else (-1 if way > 0 else 0)
            self._take_item(items[(last + way) % len(items)], add)

    def _step_to(self, place: int, add: bool) -> None:
        items = self._selectable()
        if items:
            self._take_item(items[place], add)

    def _selectable(self) -> list[Item]:
        return [item for item in self._scene.items if item.selectable and item.visible]

    def _take_item(self, item: Item, add: bool) -> None:
        self._scene.select(item, add=add)
        if look.alive(self) and item in self._scene:
            self.see(item)

    def _space_down(self) -> None:
        """A held key repeats: X11 sends a release and a press each time."""
        if self._space_job is not None:
            look.cancel_later(self, self._space_job)
            self._space_job = None
        if not self._space:
            self._space = True
            if self._gesture is None:
                self._cursor("fleur")

    def _space_up(self, _event: tk.Event) -> None:
        if self._space and self._space_job is None:
            self._space_job = look.later(self, self._space_gone, 40)

    def _space_gone(self) -> None:
        self._space_job, self._space = None, False
        if self._gesture is None:
            self._cursor("")

    # -- events -------------------------------------------------------------------------------------------------

    def _told(self, name: str, what: Any) -> None:
        """Pass on what happened: first the redraw, then the callback, then the virtual event."""
        self.stage.invalidate()
        callback = getattr(self, name)
        try:
            if callback is not None:
                callback(what)
        finally:
            if look.alive(self):
                self.event_generate(EVENTS[name])

    # -- looks --------------------------------------------------------------------------------------------------

    def focus_set(self) -> None:
        self.stage.focus_set()

    def _focus_lost(self) -> None:
        self._space_gone()
        self._paint_edge(False)

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self.cancel()
            self._space_gone()
        self.stage.configure(state="normal" if self.enabled else "disabled")
        for bar in self.bars:
            bar.state(["!disabled" if self.enabled else "disabled"])
        self.restyle()

    def _paint_edge(self, focused: bool) -> None:
        if self.backing is not None:
            palette = look.colours(self)
            self.backing.paint(str(self["background"]), *look.field_edge(self, palette, focused=focused and self.enabled))

    def restyle(self) -> None:
        """Take the colours and the font of the theme."""
        self._scene._follow_font(self)
        palette = look.colours(self)
        fill = palette["surface"] if self.enabled else palette["surface_alt"]
        tk.Frame.configure(self, background=fill)
        self._paint_edge(self.stage._focused)
        for bar in self.bars:
            fieldbox.paint_bar(bar, fill)
        self.stage.start_over()

    def _closed(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        for job in (self._scroll_job, self._space_job):
            if job is not None:
                look.cancel_later(self, job)
        self._gesture = self._scroll_job = self._space_job = None
        self._scene._detach(self)


EVENTS = {"on_select": "<<SelectionChanged>>", "on_move": "<<ItemsMoved>>", "on_resize": "<<ItemResized>>", "on_open": "<<ItemOpened>>",
          "on_zoom": "<<Zoomed>>"}


def _check_zoom(zoom: Any) -> float:
    value = ctl.number(zoom, "zoom")
    if not SMALLEST <= value <= LARGEST:
        raise ValueError(f"zoom must be from {SMALLEST} to {LARGEST:g}, not {zoom!r}")
    return value


def _held(wanted: float, now: float, low: float, high: float) -> float:
    """``wanted`` between two ends. A place that is outside already may stay, but go no further."""
    return max(min(low, now), min(max(high, now), wanted))


__all__ = ["Box", "Camera", "EllipseItem", "GroupItem", "Item", "LineItem", "Option", "Painter", "PictureItem", "Point", "PolygonItem", "RectItem",
           "Scene", "SceneView", "SpatialIndex", "TextItem", "item_from_dict", "snapped", "stretched"]
