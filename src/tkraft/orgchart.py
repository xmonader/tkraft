"""OrgChart: a tree of people or units, laid out by itself. Standard library only.

    company = {"title": "Ada Lovelace", "subtitle": "Director", "children": [
        {"title": "Grace Hopper", "subtitle": "Engineering", "children": [{"title": "Alan Turing"}]},
        {"title": "Katherine Johnson", "subtitle": "Science"}]}
    chart = OrgChart(parent, company, on_change=print)
    chart.fit()
    chart.to_svg("company.svg")

An item is a mapping with a ``title`` and, when wanted, a ``subtitle``, a ``picture`` (a ``tk.PhotoImage`` the program
holds), an ``id`` and ``children``. Without a picture the card shows initials. The id tells one card from another; without
one it is the title, so two cards with the same title need ids. A list of items makes several trees side by side. At most
``MAX_NODES`` items in ``MAX_DEPTH`` levels are taken.

``value`` is the id of the chosen card or None, ``folded`` the ids of the cards whose people are hidden. ``<<Changed>>``
follows a change of the choice and ``<<Folded>>`` of what is folded.

A click chooses a card, a click on the button below it folds or unfolds, a double click opens (``on_open``). A drag moves
the view, the wheel scrolls, with Shift sideways, and with Ctrl it zooms at the pointer.

With the keys, Up goes to the parent, Down to the first child, Left and Right to the sibling and past the last one to the
next card of the same level. Home goes to the top, Space folds or unfolds, Return opens, Ctrl+arrow moves the view, plus
and minus zoom, 0 is the actual size, F fits everything and Escape chooses nothing.
"""

from __future__ import annotations

import math
import os
import tkinter as tk
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path as FilePath
from typing import Any

from . import chart_svg as chart_svg
from . import ctl as ctl
from . import imaging as imaging
from . import look as look
from . import paint as paint
from . import tooltip as tooltip
from .chart_paint import Painter
from .chart_scene import LAYERS, Block, Disc, Picture, Rule, Text
from .indicators import AVATAR_COLOURS, initials
from .input import wheel_units
from .scene import Camera

MAX_NODES = 10_000
MAX_DEPTH = 100
MAX_TEXT = 200  # characters of a title or subtitle that are kept
KEYS = ("title", "subtitle", "picture", "id", "children")
SHIFT, CONTROL = 0x1, 0x4
SMALLEST, LARGEST = 0.0002, 4.0
STEP = 1.25  # one step of the zoom


@dataclass(eq=False)
class Person:
    """A card of the chart: what it says, who is under it and, after the layout, its box (``x`` is its middle)."""

    id: str
    title: str
    subtitle: str = ""
    picture: tk.PhotoImage | None = None
    parent: Person | None = None
    children: list[Person] = field(default_factory=list)
    level: int = 0
    x: float = 0.0
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    below: int = 0  # how many are under it, at any depth


def people(data: Any) -> list[Person]:
    """``data`` (one item or a list of them) as checked trees; returns the top cards."""
    if data is None:
        return []
    if isinstance(data, Mapping):
        data = [data]
    if isinstance(data, (str, bytes)) or not isinstance(data, Iterable):
        raise ValueError(f"items must be a mapping or a list of them, not {data!r}")
    roots: list[Person] = []
    seen: set[str] = set()
    found: list[Person] = []
    work: list[tuple[Any, Person | None]] = [(entry, None) for entry in reversed(list(data))]
    while work:  # without recursion: a deep or circular input ends at the limits, not in a crash
        entry, parent = work.pop()
        person = _person(entry, parent)
        if person.level >= MAX_DEPTH:
            raise ValueError(f"items are nested too deep (more than {MAX_DEPTH} levels)")
        if person.id in seen:
            raise ValueError(f"the id {person.id!r} is used twice; give each item an id of its own")
        seen.add(person.id)
        found.append(person)
        if len(found) > MAX_NODES:
            raise ValueError(f"items may hold at most {MAX_NODES} cards")
        (parent.children if parent else roots).append(person)
        children = entry.get("children", ())
        if isinstance(children, (str, bytes, Mapping)) or not isinstance(children, Iterable):
            raise ValueError(f"children must be a list of items, not {children!r}")
        work.extend((child, person) for child in reversed(list(children)))
    for person in reversed(found):
        if person.parent is not None:
            person.parent.below += person.below + 1
    return roots


def _person(entry: Any, parent: Person | None) -> Person:
    if not isinstance(entry, Mapping):
        raise ValueError(f"each item must be a mapping, not {entry!r}")
    unknown = [key for key in entry if key not in KEYS]
    if unknown:
        raise ValueError(f"an item has no {unknown[0]!r}: it takes {', '.join(KEYS)}")
    title, subtitle, picture = entry.get("title"), entry.get("subtitle") or "", entry.get("picture")
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"an item needs a title that is not empty, not {title!r}")
    if not isinstance(subtitle, str):
        raise ValueError(f"subtitle of {title!r} must be text, not {subtitle!r}")
    if picture is not None and not isinstance(picture, tk.PhotoImage):
        raise ValueError(f"picture of {title!r} must be a PhotoImage, not {picture!r}")
    identity = entry.get("id", title)
    if not isinstance(identity, str) or not identity:
        raise ValueError(f"id of {title!r} must be text that is not empty, not {identity!r}")
    one_line = " ".join(title[:MAX_TEXT].split()), " ".join(subtitle[:MAX_TEXT].split())
    return Person(identity, one_line[0], one_line[1], picture, parent, level=0 if parent is None else parent.level + 1)


# -- the tidy tree ------------------------------------------------------------------------------


class _Spot:
    """A card while it is placed, with the bookkeeping of the algorithm of Buchheim, Juenger and Leipert (2002)."""

    __slots__ = ("person", "parent", "children", "number", "width", "prelim", "mod", "change", "shift", "thread", "ancestor")

    def __init__(self, person: Person | None, parent: _Spot | None, number: int) -> None:
        self.person, self.parent, self.number = person, parent, number
        self.width = person.width if person else 0.0
        self.children: list[_Spot] = []
        self.prelim = self.mod = self.change = self.shift = 0.0
        self.thread: _Spot | None = None
        self.ancestor = self

    def left(self) -> _Spot | None:
        return self.children[0] if self.children else self.thread

    def right(self) -> _Spot | None:
        return self.children[-1] if self.children else self.thread


def tidy(roots: Sequence[Person], folded: frozenset[str] | set[str] = frozenset(), gap: float = 24, drop: float = 40) -> list[Person]:
    """Place the cards that are shown: those not under a folded one. Sets ``x`` (the middle) and ``y`` (the top) of each and
    returns them, level by level. Cards of one level share their top, parents stand above the middle of their children and
    no two overlap, whatever their sizes. The time grows in proportion to the number of cards."""
    top = _Spot(None, None, 0)
    order = [top]
    for spot in order:  # grows while it is read: level by level
        under: Sequence[Person] = roots if spot.person is None else () if spot.person.id in folded else spot.person.children
        spot.children = [_Spot(person, spot, number) for number, person in enumerate(under)]
        order += spot.children

    def apart(a: _Spot, b: _Spot) -> float:
        return (a.width + b.width) / 2 + (gap if a.parent is b.parent else gap * 2)

    def first_walk(spot: _Spot) -> None:  # no deeper than MAX_DEPTH
        before = spot.parent.children[spot.number - 1] if spot.parent and spot.number else None
        if not spot.children:
            spot.prelim = before.prelim + apart(before, spot) if before else 0.0
            return
        default = spot.children[0]
        for child in spot.children:
            first_walk(child)
            default = apportion(child, default)
        shift = change = 0.0
        for child in reversed(spot.children):
            child.prelim += shift
            child.mod += shift
            change += child.change
            shift += child.shift + change
        middle = (spot.children[0].prelim + spot.children[-1].prelim) / 2
        if before:
            spot.prelim = before.prelim + apart(before, spot)
            spot.mod = spot.prelim - middle
        else:
            spot.prelim = middle

    def apportion(spot: _Spot, default: _Spot) -> _Spot:
        """Move the subtree of ``spot`` right until it clears those to its left, walking their facing edges."""
        if not spot.number:
            return default
        assert spot.parent is not None
        inner_right = outer_right = spot
        inner_left, outer_left = spot.parent.children[spot.number - 1], spot.parent.children[0]
        sum_ir = sum_or = spot.mod
        sum_il, sum_ol = inner_left.mod, outer_left.mod
        while inner_left.right() and inner_right.left():
            inner_left, inner_right = inner_left.right(), inner_right.left()  # type: ignore[assignment]
            outer_left, outer_right = outer_left.left(), outer_right.right()  # type: ignore[assignment]
            outer_right.ancestor = spot
            shift = inner_left.prelim + sum_il - inner_right.prelim - sum_ir + apart(inner_left, inner_right)
            if shift > 0:
                moved = inner_left.ancestor if inner_left.ancestor.parent is spot.parent else default
                parts = spot.number - moved.number
                spot.change -= shift / parts
                spot.shift += shift
                moved.change += shift / parts
                spot.prelim += shift
                spot.mod += shift
                sum_ir += shift
                sum_or += shift
            sum_il += inner_left.mod
            sum_ir += inner_right.mod
            sum_ol += outer_left.mod
            sum_or += outer_right.mod
        if inner_left.right() and not outer_right.right():
            outer_right.thread = inner_left.right()
            outer_right.mod += sum_il - sum_or
        if inner_right.left() and not outer_left.left():
            outer_left.thread = inner_right.left()
            outer_left.mod += sum_ir - sum_ol
            default = spot
        return default

    first_walk(top)
    shown: list[Person] = []
    offsets = {top: 0.0}
    for spot in order:
        offset = offsets[spot]
        for child in spot.children:
            offsets[child] = offset + spot.mod
        if spot.person is not None:
            spot.person.x = spot.prelim + offset
            shown.append(spot.person)
    rows: dict[int, float] = {}
    for person in shown:
        rows[person.level] = max(rows.get(person.level, 0.0), person.height)
    tops, y = {}, 0.0
    for level in sorted(rows):
        tops[level], y = y, y + rows[level] + drop
    least = min((person.x - person.width / 2 for person in shown), default=0.0)
    for person in shown:
        person.x -= least
        person.y = tops[person.level]
    return shown


# -- the widget ---------------------------------------------------------------------------------


class OrgChart(ctl.Control):
    """A chart of a tree of cards. See the module text.

    ``on_change(id)`` runs when the choice changes and ``on_open(id)`` on a double click or Return."""

    default_size = (520, 340)
    on_open: Callable[[str], Any] | None = None

    def __init__(self, master: tk.Misc, items: Any = None, on_change: Callable[[str | None], Any] | None = None,
                 on_open: Callable[[str], Any] | None = None, state: str = "normal", **options: Any) -> None:
        roots = people(items)
        self._camera = Camera()
        self._placed = False  # whether the first view was set
        self._chosen: str | None = None
        self._hovered: str | None = None
        self._folded: set[str] = set()
        self._shown: list[Person] = []
        self._by_id: dict[str, Person] = {}
        self._roots: list[Person] = []
        self._dirty = True  # the layout is out of date
        self._press: tuple[int, int, Camera] | None = None
        self._dragging = False
        self._pointer = (0, 0)
        self._fitted: dict[tuple[str, float, int, str], str] = {}
        self._measured: tuple[int, ...] = ()
        self._thumbs: dict[tuple[str, int], tk.PhotoImage] = {}
        self._painter: Painter | None = None
        super().__init__(master, state=state, **options)
        self._painter = Painter(self)
        self._load(roots)
        self.on_open = on_open
        self.tip = tooltip.Tooltip(self, lambda: self.describe(self._hovered) if self._hovered else "",
                                   area=lambda: (self._pointer[0] - self.px(8), self._pointer[1] - self.px(8), self.px(16), self.px(16)))
        for sequence, handler in (("<Button-1>", self._pressed), ("<B1-Motion>", self._dragged), ("<ButtonRelease-1>", self._released),
                                  ("<Double-Button-1>", self._doubled), ("<Motion>", self._motion), ("<Leave>", self._left),
                                  ("<MouseWheel>", self._wheel), ("<Button-4>", self._wheel), ("<Button-5>", self._wheel),
                                  ("<KeyPress>", self._key)):
            self.listen(sequence, handler)
        self.on_change = on_change

    # -- the cards ---------------------------------------------------------------------------------

    def _load(self, roots: list[Person]) -> None:
        self._roots = roots
        self._by_id = {}
        work = list(roots)
        for person in work:  # grows while it is read
            self._by_id[person.id] = person
            work += person.children
        self._fitted, self._thumbs = {}, {}
        self._measure()
        self._folded &= {person.id for person in self._by_id.values() if person.children}
        self._dirty, self._placed = True, False

    def _sizes(self) -> tuple[int, ...]:
        """What the sizes of the cards come from: the scale and the two fonts."""
        fonts = self.font(0.9, "bold"), self.font(0.85)
        return (self.px(100), *(font.measure("Organisation") for font in fonts), *(font.metrics("linespace") for font in fonts))

    def _measure(self) -> None:
        self._measured = self._sizes()
        bold, plain = self.font(0.9, "bold"), self.font(0.85)
        for person in self._by_id.values():
            words = max(bold.measure(person.title), plain.measure(person.subtitle) if person.subtitle else 0)
            wide = words + self.px(36 + 30)
            unit = self.px(20)  # few different widths: the pictures of the boxes are made once for each
            person.width = min(self.px(260), max(self.px(140), math.ceil(wide / unit) * unit))
            person.height = self.px(58 if person.subtitle else 50)

    @property
    def items(self) -> list[Person]:
        """The top cards. Setting takes items as the constructor does; the choice stays if its id is still there."""
        return list(self._roots)

    @items.setter
    def items(self, data: Any) -> None:
        self._load(people(data))
        self._point(None)
        if look.alive(self) and self._chosen is not None:
            seen = self._by_id.get(self._chosen)
            above = None if seen is None else seen.parent
            while above is not None:  # the choice goes up to the outermost folded card that hides it
                if above.id in self._folded:
                    seen = above
                above = above.parent
            identity = None if seen is None else seen.id
            if identity != self._chosen:
                self.value = identity
        if look.alive(self):
            self.invalidate()

    def person(self, identity: str) -> Person:
        """The card with this id."""
        if identity not in self._by_id:
            raise ValueError(f"there is no card with the id {identity!r}")
        return self._by_id[identity]

    def describe(self, identity: str) -> str:
        """A card as a line of text: title, subtitle and how many are under it."""
        person = self._by_id.get(identity)
        if person is None:
            return ""
        parts = [person.title, person.subtitle, f"{person.below} below" if person.below else ""]
        return ", ".join(part for part in parts if part)

    def layout(self) -> list[Person]:
        """The cards that are shown, placed; in the units of the chart at its actual size."""
        if self._sizes() != self._measured:  # the font or the scale of the display changed
            self._fitted = {}
            self._measure()
            self._dirty = True
        if self._dirty:
            self._dirty = False
            self._shown = tidy(self._roots, self._folded, self.px(20), self.px(44))
        return self._shown

    # -- the choice and folding --------------------------------------------------------------------

    @property
    def value(self) -> str | None:
        return self._chosen

    @value.setter
    def value(self, identity: str | None) -> None:
        """Choose a card (None for none); the cards above it unfold and the view moves so that it can be seen."""
        if identity is not None:
            above = self.person(identity).parent
            opened = False
            while above is not None:
                if above.id in self._folded:
                    self._folded.discard(above.id)
                    opened = self._dirty = True
                above = above.parent
            if opened:
                self.event_generate("<<Folded>>")
        if identity != self._chosen:
            self._chosen = identity
            self.invalidate()
            self.event_generate("<<Changed>>")
            if look.alive(self):
                self._changed()
        if identity is not None and look.alive(self) and self._chosen == identity:
            self.see(identity)

    @property
    def folded(self) -> set[str]:
        return set(self._folded)

    def fold(self, identity: str, folded: bool = True) -> None:
        """Hide (or with False show) the cards under a card. The card stays where it is on the screen."""
        person = self.person(identity)
        if not person.children or folded == (identity in self._folded):
            return
        self.layout()
        visible = person in self._shown
        before = self._camera.to_view(person.x, person.y)
        (self._folded.add if folded else self._folded.discard)(identity)
        self._dirty = True
        self.layout()
        if visible:
            after = self._camera.to_view(person.x, person.y)
            self._camera = self._camera.panned(after[0] - before[0], after[1] - before[1])
        chosen = self._by_id.get(self._chosen or "")
        self.invalidate()
        self.event_generate("<<Folded>>")
        if look.alive(self) and folded and chosen is not None and chosen not in self.layout():
            self.value = identity

    def unfold(self, identity: str) -> None:
        self.fold(identity, False)

    def expand_all(self) -> None:
        if self._folded:
            self._folded.clear()
            self._dirty = True
            self.invalidate()
            self.event_generate("<<Folded>>")

    # -- the view ----------------------------------------------------------------------------------

    def _size(self) -> tuple[int, int]:
        width, height = self.winfo_width(), self.winfo_height()
        return (width, height) if width > 4 else (int(self.cget("width")), int(self.cget("height")))

    def _bounds(self) -> tuple[float, float, float, float]:
        shown = self.layout()
        if not shown:
            return 0.0, 0.0, 0.0, 0.0
        return (min(p.x - p.width / 2 for p in shown), min(p.y for p in shown), max(p.x + p.width / 2 for p in shown),
                max(p.y + p.height for p in shown) + self.px(12))

    def _move(self, camera: Camera) -> None:
        """Look through ``camera``, held so that the chart does not leave the view."""
        width, height = self._size()
        left, top, right, bottom = self._bounds()
        keep = self.px(48) / camera.zoom  # this much of the chart stays in view, or half of one that is smaller
        across, down = min(keep, (right - left) / 2), min(keep, (bottom - top) / 2)
        x = min(max(camera.left, left - width / camera.zoom + across), right - across)
        y = min(max(camera.top, top - height / camera.zoom + down), bottom - down)
        camera = Camera(camera.zoom, x, y)
        if camera != self._camera:
            self._camera = camera
            self.invalidate()

    @property
    def zoom(self) -> float:
        return self._camera.zoom

    @zoom.setter
    def zoom(self, zoom: float) -> None:
        self.zoom_to(zoom)

    def zoom_to(self, zoom: float, at: tuple[float, float] | None = None) -> None:
        """Set the zoom (1 is the actual size); what is at ``at`` on the widget, or in the middle, stays there."""
        if isinstance(zoom, bool) or not isinstance(zoom, (int, float)) or not 0 < zoom < math.inf:
            raise ValueError(f"zoom must be a number above zero, not {zoom!r}")
        width, height = self._size()
        x, y = at if at is not None else (width / 2, height / 2)
        self._current()
        self._move(self._camera.zoomed(min(LARGEST, max(SMALLEST, zoom)), x, y))

    def pan(self, across: float, down: float) -> None:
        """Move the view over the chart by so many pixels."""
        self._current()
        self._move(self._camera.panned(across, down))

    def fit(self) -> None:
        """All of the chart in view, at most at its actual size."""
        self._current()
        width, height = self._size()
        left, top, right, bottom = self._bounds()
        if right <= left:
            return
        room = width - 2 * self.px(16), height - 2 * self.px(16)  # Camera.fitting stops at the zoom of a scene, which is larger
        zoom = max(SMALLEST, min(1.0, room[0] / (right - left), room[1] / (bottom - top)))
        self._move(Camera.centred(zoom, (left + right) / 2, (top + bottom) / 2, width, height))

    def see(self, identity: str) -> None:
        """Move the view as little as it takes to show a card."""
        person = self.person(identity)
        self._current()
        if person not in self.layout():
            return
        width, height = self._size()
        margin = self.px(12)
        x0, y0 = self._camera.to_view(person.x - person.width / 2, person.y)
        x1, y1 = self._camera.to_view(person.x + person.width / 2, person.y + person.height)

        def shift(low: float, high: float, room: int) -> float:
            if high - low > room - 2 * margin:
                return (low + high - room) / 2
            return low - margin if low < margin else high - room + margin if high > room - margin else 0.0

        self._move(self._camera.panned(shift(x0, x1, width), shift(y0, y1, height)))

    def _start(self) -> None:
        """The first view: actual size, the first top card in the middle at the top."""
        width, _height = self._size()
        first = self.layout()[0]
        self._camera = Camera(1.0, first.x - width / 2, first.y - self.px(16))

    def _current(self) -> None:
        if self._job is not None:
            look.cancel_later(self, self._job)
            self.redraw()

    # -- where things are --------------------------------------------------------------------------

    def box_of(self, identity: str) -> tuple[int, int, int, int] | None:
        """Left, top, right and bottom of a card on the widget, or None while it is folded away."""
        person = self.person(identity)
        self._current()
        if person not in self.layout():
            return None
        x0, y0 = self._camera.to_view(person.x - person.width / 2, person.y)
        x1, y1 = self._camera.to_view(person.x + person.width / 2, person.y + person.height)
        return round(x0), round(y0), round(x1), round(y1)

    def button_of(self, identity: str) -> tuple[int, int] | None:
        """The middle of the fold button of a card, or None when it has none on the screen."""
        box = self.box_of(identity)
        if box is None or not self.person(identity).children or self._camera.zoom < 0.4:
            return None
        return round((box[0] + box[2]) / 2), box[3]

    def card_at(self, x: float, y: float) -> str | None:
        """The id of the card at (x, y) on the widget, or None."""
        self._current()
        sx, sy = self._camera.to_scene(x, y)
        return next((p.id for p in self.layout() if p.x - p.width / 2 <= sx <= p.x + p.width / 2 and p.y <= sy <= p.y + p.height), None)

    def _button_at(self, x: float, y: float) -> str | None:
        if self._camera.zoom < 0.4:
            return None
        zoom = self._camera.zoom
        sx, sy = self._camera.to_scene(x, y)
        wide, high = self.px(22), self.px(10)
        return next((p.id for p in self.layout() if p.children and abs(sx - p.x) <= wide and abs(sy - p.y - p.height) <= high + 2 / zoom), None)

    # -- the pointer and the keys ------------------------------------------------------------------

    def _pressed(self, event: tk.Event) -> None:
        if self.enabled:
            self._press = event.x, event.y, self._camera
            self._dragging = False

    def _dragged(self, event: tk.Event) -> None:
        if self._press is None:
            return
        x, y, camera = self._press
        if not self._dragging and max(abs(event.x - x), abs(event.y - y)) < self.px(4):
            return
        self._dragging = True
        self._point(None)
        self._move(camera.panned(x - event.x, y - event.y))

    def _released(self, event: tk.Event) -> None:
        press, self._press = self._press, None
        if press is None or self._dragging or not self.enabled:
            return
        button = self._button_at(event.x, event.y)
        if button is not None:
            self.fold(button, button not in self._folded)
            return
        self.value = self.card_at(event.x, event.y)

    def _doubled(self, event: tk.Event) -> None:
        self._pressed(event)
        found = self.card_at(event.x, event.y) if self.enabled and self._button_at(event.x, event.y) is None else None
        if found is not None and self.on_open is not None:
            self.on_open(found)

    def _motion(self, event: tk.Event) -> None:
        self._pointer = (event.x, event.y)
        if not self.enabled or self._press is not None:
            return
        button = self._button_at(event.x, event.y)
        wanted = "hand2" if button else ""
        if str(self.cget("cursor")) != wanted:
            super().configure(cursor=wanted)
        self._point(None if button else self.card_at(event.x, event.y))

    def _left(self, _event: tk.Event) -> None:
        self._point(None)

    def _point(self, identity: str | None) -> None:
        if identity == self._hovered:
            return
        self._hovered = identity
        if not hasattr(self, "tip"):
            return
        if identity is None:
            self.tip.hide()
        else:
            self.tip.restart()

    def _wheel(self, event: tk.Event) -> str | None:
        if not self.enabled or not self._shown:
            return None
        units = wheel_units(event, self.tk.call("tk", "windowingsystem"))
        if not units:
            return None
        before = self._camera
        if int(event.state) & CONTROL:
            self.zoom_to(self.zoom * STEP ** -max(-20, min(20, units)), (event.x, event.y))
            return "break"
        way = units * self.px(40)
        self.pan(*((way, 0) if int(event.state) & SHIFT else (0, way)))
        return "break" if self._camera != before else None  # at the end what is around may scroll

    def _key(self, event: tk.Event) -> str | None:
        key, state = event.keysym, int(event.state)
        if not self.enabled or not self._roots:
            return None
        self._current()
        arrows = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}
        chosen = self._by_id.get(self._chosen or "")
        if key in arrows and state & CONTROL:
            self.pan(arrows[key][0] * self.px(40), arrows[key][1] * self.px(40))
        elif key in (*arrows, "Home"):
            if chosen is None or key == "Home":
                self.value = self._roots[0].id
            else:
                found = self._neighbour(chosen, key)
                if found is not None:
                    self.value = found.id
                else:
                    self.see(chosen.id)
        elif key == "space" and chosen is not None:
            self.fold(chosen.id, chosen.id not in self._folded)
        elif key in ("Return", "KP_Enter") and chosen is not None:
            if self.on_open is not None:
                self.on_open(chosen.id)
        elif key == "Escape" and chosen is not None:
            self.value = None
        elif key in ("plus", "equal", "KP_Add"):
            self.zoom_to(self.zoom * STEP)
        elif key in ("minus", "KP_Subtract"):
            self.zoom_to(self.zoom / STEP)
        elif key in ("0", "KP_0"):
            self.zoom_to(1.0)
        elif key in ("f", "F"):
            self.fit()
        else:
            return None
        return "break"

    def _neighbour(self, person: Person, key: str) -> Person | None:
        if key == "Up":
            return person.parent
        if key == "Down":
            return person.children[0] if person.children and person.id not in self._folded else None
        level = [other for other in self.layout() if other.level == person.level]  # siblings stand together, in order
        here = level.index(person) + (1 if key == "Right" else -1)
        return level[here] if 0 <= here < len(level) else None

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._press = None
            self._point(None)

    # -- drawing -----------------------------------------------------------------------------------

    def _colours(self, palette: dict[str, str], person: Person, chosen: bool) -> tuple[str, str, str, str]:
        """The fill, border, title and subtitle colour of a card."""
        if not self.enabled:
            return palette["surface_alt"], palette["border"], palette["text_disabled"], palette["text_disabled"]
        if not chosen:
            return palette["surface"], palette["border"], palette["text"], palette["text_muted"]
        if look.solid(self):
            fill, ink = look.chosen(self, palette, self._focused)
            return fill, palette["text"], ink, ink
        return palette["accent_soft"], palette["accent"], palette["text"], palette["text_muted"]

    def _fit_words(self, text: str, factor: float, weight: str, width: int) -> str:
        key = text, round(factor, 2), width, weight
        if key not in self._fitted:
            if len(self._fitted) > 4000:
                self._fitted.clear()
            self._fitted[key] = ctl.fit_text(self.font(factor, weight), text, width)
        return self._fitted[key]

    def _thumbnail(self, person: Person, size: int) -> tk.PhotoImage:
        """The middle square of the picture of a card, about ``size`` pixels wide."""
        key = person.id, size
        if key not in self._thumbs:
            if len(self._thumbs) > 500:
                self._thumbs.clear()
            source = person.picture
            assert source is not None
            side = max(1, min(source.width(), source.height()))
            zoom, subsample = imaging.ratio(size, side, at_most=True)
            left, top = (source.width() - side) // 2, (source.height() - side) // 2
            made = tk.PhotoImage(master=self)
            self.tk.call(made, "copy", source, "-from", left, top, left + side, top + side, "-zoom", zoom, "-subsample", subsample)
            self._thumbs[key] = made
        return self._thumbs[key]

    def _parts(self, shown: Sequence[Person], camera: Camera, palette: dict[str, str], view: tuple[float, float] | None,
               chosen: str | None) -> dict[str, list[Any]]:
        """What the chart consists of, as ``chart_scene`` parts: for the canvas the cards in ``view``, for a file all."""
        layers: dict[str, list[Any]] = {name: [] for name in LAYERS}
        zoom = camera.zoom

        def px(value: float) -> int:
            return max(1, round(self.px(value) * zoom))

        def seen(x0: float, y0: float, x1: float, y1: float) -> bool:
            return view is None or (x1 >= 0 and y1 >= 0 and x0 <= view[0] and y0 <= view[1])

        def clip(value: float, room: float) -> int:
            return round(value if view is None else min(room + 10, max(-10, value)))

        width, height = view or (0, 0)
        line = look.blend(self, palette["window"], palette["text_muted"], 0.6)
        for person in shown:
            x0, y0 = camera.to_view(person.x - person.width / 2, person.y)
            x1, y1 = camera.to_view(person.x + person.width / 2, person.y + person.height)
            if person.children and person.id not in self._folded:
                first, last = person.children[0], person.children[-1]
                left, _ = camera.to_view(first.x, 0)
                right, _ = camera.to_view(last.x, 0)
                middle, child_top = camera.to_view(person.x, first.y)
                bar = (y1 + child_top) / 2 if y1 < child_top else y1
                if seen(min(left, middle), y1, max(right, middle), child_top):
                    across = clip(bar, height)
                    layers["grid"].append(Rule(round(middle), clip(y1, height), round(middle), across, line, tag="link"))
                    layers["grid"].append(Rule(clip(min(left, middle), width), across, clip(max(right, middle), width), across, line, tag="link"))
                    for child in person.children:
                        cx, _ = camera.to_view(child.x, 0)
                        if view is None or -1 <= cx <= width + 1:
                            layers["grid"].append(Rule(round(cx), across, round(cx), clip(child_top, height), line, tag="link"))
            if not seen(x0, y0, x1, y1 + px(10)):
                continue
            left, top, right, bottom = round(x0), round(y0), round(x1), round(y1)
            fill, border, ink, quiet = self._colours(palette, person, person.id == chosen)
            if zoom < 0.3:  # too small for round corners or words
                layers["marks"].append(Block(left, top, max(left + 2, right), max(top + 2, bottom), border if person.id != chosen else palette["accent"],
                                             tag="card"))
                continue
            layers["marks"].append(Block(left, top, right, bottom, fill, "all", px(8), border, "card", 2 if person.id == chosen else 1,
                                         "raised" if self.classic else ""))
            self._face(layers, person, left, top, bottom, px, palette, fill)
            text_left = left + px(52)
            room = max(0, right - text_left - px(8))
            if 9 * zoom >= 5:
                title = self._fit_words(person.title, 0.9 * zoom, "bold", room)
                middle_y = (top + bottom) / 2
                if person.subtitle:
                    under = self._fit_words(person.subtitle, 0.85 * zoom, "normal", room)
                    layers["notes"].append(Text(text_left, middle_y, title, ink, "sw", 0.9 * zoom, "bold", tag="title"))
                    layers["notes"].append(Text(text_left, middle_y + px(1), under, quiet, "nw", 0.85 * zoom, tag="subtitle"))
                else:
                    layers["notes"].append(Text(text_left, middle_y, title, ink, "w", 0.9 * zoom, "bold", tag="title"))
            if person.children and zoom >= 0.4:
                count = f"+{person.below}" if person.id in self._folded else "\u2212"
                half, high, middle = max(px(11), px(4 + 4 * len(count))), px(9), round((left + right) / 2)
                layers["marks"].append(Block(middle - half, bottom - high, middle + half, bottom + high, palette["surface_alt"], "all",
                                             high, palette["border"], "button"))
                layers["notes"].append(Text(middle, bottom, count, palette["text"] if self.enabled else palette["text_disabled"],
                                            "center", 0.8 * zoom, tag="count"))
        return layers

    def _face(self, layers: dict[str, list[Any]], person: Person, left: int, top: int, bottom: int,
              px: Callable[[float], int], palette: dict[str, str], fill: str) -> None:
        """The picture of a card, or its initials on a colour taken from the name."""
        size = px(34)
        if size < 10:
            return
        cx, cy = left + px(9) + size / 2, (top + bottom) / 2
        if person.picture is not None:
            thumb = self._thumbnail(person, size)
            wide = thumb.width()
            x, y = round(cx - wide / 2), round(cy - wide / 2)
            layers["notes"].append(Picture(x, y, wide, wide, ("face", person.id, wide),
                                           lambda thumb=thumb: _png(self, thumb), lambda: [], tag="picture"))
            mask = paint.outside_disc(self, wide, fill)
            layers["notes"].append(Picture(x, y, wide, wide, ("mask", wide, fill), lambda mask=mask: _png(self, mask), lambda: [], tag="mask"))
            return
        colour = AVATAR_COLOURS[sum(map(ord, person.title)) % len(AVATAR_COLOURS)]
        colour = look.legible(self, colour, ["#ffffff"]) if self.enabled else palette["surface_alt"]
        layers["marks"].append(Disc(cx, cy, size, colour, tag="face"))
        if 9 * self._scale_of(size) >= 5:
            layers["notes"].append(Text(cx, cy, initials(person.title), "#ffffff" if self.enabled else palette["text_disabled"],
                                        "center", 0.85 * self._scale_of(size), "bold", tag="initials"))

    def _scale_of(self, size: int) -> float:
        return size / self.px(34)

    def redraw(self) -> None:
        if self._painter is not None:
            self._painter.forget()  # the items go with delete("all")
        super().redraw()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self._painter is None:
            return
        classic = self.classic
        radius = 0 if classic else self.px(8)
        self.round_rect(0, 0, width, height, radius, palette["window"], "" if classic else palette["border"], self.px(1), relief="sunken")
        shown = self.layout()
        if not shown:
            self.create_text(width / 2, height / 2, text="No data", fill=palette["text_muted"], font=self.font(1.0), tags="empty")
        else:
            if not self._placed and self.winfo_width() > 4:
                self._placed = True
                self._start()
            self._painter.show(self._parts(shown, self._camera, palette, (width, height), self._chosen), False)
        self.ring(0, 0, width, height, palette, radius)

    def to_svg(self, path: str | os.PathLike[str] | None = None) -> str:
        """The whole chart at its actual size as an SVG picture, written to ``path`` when one is given. What is folded
        stays folded, and no card is marked as chosen."""
        shown = self.layout()
        palette = look.colours(self, self._override)
        left, top, right, bottom = self._bounds()
        margin = self.px(16)
        width, height = max(1, math.ceil(right - left)) + 2 * margin, max(1, math.ceil(bottom - top)) + 2 * margin
        camera = Camera(1.0, left - margin, top - margin)
        text = chart_svg.document(self, self._parts(shown, camera, palette, None, None), width, height, palette["window"], "Organisation chart")
        if path is not None:
            FilePath(path).write_text(text, encoding="utf-8")
        return text


def _png(widget: tk.Misc, image: tk.PhotoImage) -> bytes:
    return bytes(widget.tk.call(image, "data", "-format", "png"))


__all__ = ["MAX_DEPTH", "MAX_NODES", "OrgChart", "Person", "people", "tidy"]
