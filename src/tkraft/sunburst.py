"""Sunburst: a hierarchy as rings around a centre. Standard library only.

    disk = [{"name": "src", "children": [{"name": "ctl.py", "value": 12}, {"name": "look.py", "value": 26}]},
            {"name": "README", "value": 8, "colour_key": "text"}]
    view = Sunburst(parent, disk, title="Project", on_change=print)
    view.zoom_to(("src",))

The items are those of ``treemap.TreeMap``: a ``name``, then a ``value`` or ``children``, and maybe a ``colour_key``; see
``treemap``. The inner ring holds the items of the group in view, each ring further out their children, and the angle of
a segment is its share. A value of zero is left out, and so is a segment too thin to see; zoom into its group to reach it.

``value`` is the path of the chosen item (``()`` for none) and ``zoom`` the path of the group in the centre (``()`` for
everything). ``<<Changed>>`` follows a change of the choice, ``<<Zoomed>>`` of the zoom and ``<<Hover>>`` of the segment
under the pointer.

A click on a group goes into it and a click on anything else chooses it. A click on the centre, on the trail above or
Backspace goes back. Left and Right move round a ring, Up to the parent and Down to the first child, Home and End to the
first and the last of a ring, Enter or Space goes into the chosen group and Escape chooses nothing.
"""

from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from . import ctl as ctl
from . import look as look
from . import paint as paint
from . import search as search
from . import tooltip as tooltip
from . import treemap as treemap
from .chart_paint import Painter
from .chart_scale import shown
from .chart_scene import LAYERS, Wheel

PathNames = tuple[str, ...]
TURN = 2 * math.pi


@dataclass(frozen=True)
class Arc:
    """The segment of ``item`` in ring ``level`` (1 is the inner one), from ``start`` to ``end`` in radians clockwise from
    the top."""

    path: PathNames
    item: treemap.Item
    level: int
    start: float
    end: float


def arcs(items: Sequence[treemap.Item], path: PathNames = (), depth: int = 3, least: float = 0.0) -> list[Arc]:
    """The segments of ``depth`` rings for the items of one group, inner ring first. A segment of less than ``least``
    radians in the first ring (proportionally less further out) is left out together with what is in it."""
    found: list[Arc] = []
    work = [(tuple(items), path, 1, 0.0, TURN)]
    for siblings, above, level, start, end in work:  # grows while it is read: ring by ring
        total = sum(item.value or 0.0 for item in siblings)
        at, so_far = start, 0.0
        for item in siblings:
            if not item.value:
                continue
            so_far += item.value
            following = start + (end - start) * min(1.0, so_far / total)
            if following - at >= least / level:
                here = (*above, item.name)
                found.append(Arc(here, item, level, at, following))
                if item.children and level < depth:
                    work.append((item.children, here, level + 1, at, following))
            at = following
    return found


class _Trail(search.Breadcrumb):
    """The breadcrumb above the rings. It is left out of the Tab order: Backspace does its work from the keyboard."""

    focusable = False


class Sunburst(ctl.Control):
    """A sunburst of nested items with a breadcrumb above it. See the module text.

    ``depth`` is how many rings are shown, ``title`` names the top level and ``format(value)`` writes a value.
    ``on_change(path)`` runs when the choice changes, ``on_zoom(path)`` when the zoom does."""

    default_size = (320, 340)

    def __init__(self, master: tk.Misc, items: Iterable[Any] = (), title: str = "All", depth: int = 3,
                 format: Callable[[float], str] | None = None, on_change: Callable[[PathNames], Any] | None = None,
                 on_zoom: Callable[[PathNames], Any] | None = None, state: str = "normal", **options: Any) -> None:
        if not isinstance(title, str) or not title:
            raise ValueError(f"title must be a text that is not empty, not {title!r}")
        if format is not None and not callable(format):
            raise ValueError(f"format must be a function, not {format!r}")
        self.title, self.format = title, format or shown
        self._depth = ctl.whole(depth, "depth", 1, 8)
        self._items = treemap.items(items)
        self._chosen: PathNames = ()
        self._zoom: PathNames = ()
        self._hovered: PathNames | None = None
        self._pointer = (0, 0)
        self._arcs: dict[PathNames, Arc] = {}
        self._centre = (0.0, 0.0)
        self._hole = self._ring = self._radius = 0.0
        self._over_centre = False
        self._colour()
        super().__init__(master, state=state, **options)
        self.on_zoom = on_zoom
        self.trail = _Trail(self, [title], state=state)
        self.trail.on_select = lambda index, _path: self._up_to(index)
        self.trail.listen("<ButtonRelease-1>", lambda _event: self._keep_keys())  # the keyboard stays with the rings
        self.trail.place(x=0, y=0, relwidth=1, height=self.px(28))
        self.tip = tooltip.Tooltip(self, lambda: self.describe(self._hovered) if self._hovered else "",
                                   area=lambda: (self._pointer[0] - self.px(8), self._pointer[1] - self.px(8), self.px(16), self.px(16)))
        self.listen("<Button-1>", self._clicked)
        self.listen("<Motion>", self._motion)
        self.listen("<Leave>", lambda _event: self._point(None))
        for name in ("Left", "Right", "Up", "Down", "Home", "End"):
            self.listen(f"<KeyPress-{name}>", self._arrow)
        for sequence in ("<Return>", "<KP_Enter>", "<space>"):
            self.listen(sequence, self._enter)
        self.listen("<BackSpace>", self._back)
        self.listen("<Escape>", self._escape)
        self.on_change = on_change

    # -- the items ---------------------------------------------------------------------------------

    @property
    def items(self) -> tuple[treemap.Item, ...]:
        return self._items

    @items.setter
    def items(self, data: Iterable[Any]) -> None:
        """New items. The zoom goes up as far as it has to and the choice is kept if the item is still there."""
        self._items = treemap.items(data)
        self._colour()
        self._point(None)
        zoom = self._zoom
        while zoom and not self._is_group(zoom):
            zoom = zoom[:-1]
        self._set_zoom(zoom)
        if look.alive(self) and self._chosen and not self._shows(self._chosen):
            self._choose(())
        if look.alive(self):
            self.invalidate()

    def _colour(self) -> None:
        """The number of the colour of every item, from its key or that of its group."""
        order: dict[Any, int] = {}
        self._colour_of: dict[PathNames, int] = {}
        work: list[tuple[tuple[treemap.Item, ...], PathNames, Any]] = [(self._items, (), None)]
        for siblings, path, inherited in work:
            for number, item in enumerate(siblings):
                token = item.colour_key if item.colour_key is not None else inherited if inherited is not None else number
                here = (*path, item.name)
                self._colour_of[here] = order.setdefault(token, len(order))
                if item.children:
                    work.append((item.children, here, token))

    def _find(self, path: PathNames) -> treemap.Item | None:
        siblings, found = self._items, None
        for name in path:
            found = next((item for item in siblings if item.name == name), None)
            if found is None:
                return None
            siblings = found.children
        return found

    def _shows(self, path: PathNames) -> bool:
        item = self._find(path)
        return item is not None and bool(item.value)

    def _is_group(self, path: PathNames) -> bool:
        item = self._find(path)
        return item is not None and bool(item.children) and bool(item.value)

    def _siblings_of_zoom(self) -> tuple[treemap.Item, ...]:
        group = self._find(self._zoom)
        return group.children if group is not None else self._items

    def _total(self) -> float:
        return sum(item.value or 0.0 for item in self._siblings_of_zoom())

    def describe(self, path: Sequence[str]) -> str:
        """The path, the value and the share of the group around it, as the tool tip shows them."""
        path = tuple(path)
        item = self._find(path)
        if item is None:
            return ""
        around = self._find(path[:-1])
        total = around.value if around is not None else sum(entry.value or 0.0 for entry in self._items)
        share = 100 * item.value / total if total else 0.0  # type: ignore[operator]
        names = " \u203a ".join(path)
        return f"{names}: {self.format(item.value)} ({share:.1f}% of {path[-2] if len(path) > 1 else self.title})"  # type: ignore[arg-type]

    # -- the choice and the zoom -------------------------------------------------------------------

    @property
    def value(self) -> PathNames:
        return self._chosen

    @value.setter
    def value(self, path: Sequence[str]) -> None:
        """Choose an item (``()`` for none). The zoom follows if the item would not be in the rings."""
        path = self._checked(path, "value")
        if path and self._find(path) is None:
            raise ValueError(f"value {path!r} names nothing in the items")
        if path and not self._shows(path):
            raise ValueError(f"value {path!r} is empty (worth zero), so it has no segment")
        if path:
            zoom = self._zoom
            while zoom and (path[: len(zoom)] != zoom or len(path) <= len(zoom)):
                zoom = zoom[:-1]
            if len(path) - len(zoom) > self._depth:
                zoom = path[: -self._depth]
            self._set_zoom(zoom)
            if not look.alive(self):
                return
            self._current()
            if self._arcs and path not in self._arcs and len(path) - 1 > len(self._zoom):  # too thin where it is
                self._set_zoom(path[:-1])
                if not look.alive(self):
                    return
        self._choose(path)

    @staticmethod
    def _checked(path: Any, name: str) -> PathNames:
        if isinstance(path, (str, bytes)) or not isinstance(path, Iterable):
            raise ValueError(f"{name} must be a sequence of names, not {path!r}")
        return tuple(path)

    def _choose(self, path: PathNames) -> None:
        if path == self._chosen:
            return
        self._chosen = path
        self.invalidate()
        self.event_generate("<<Changed>>")
        if look.alive(self):
            self._changed()

    @property
    def zoom(self) -> PathNames:
        return self._zoom

    def zoom_to(self, path: Sequence[str]) -> None:
        """Put a group in the centre (``()`` for everything)."""
        path = self._checked(path, "zoom")
        if path and not self._is_group(path):
            raise ValueError(f"zoom must name a group that is worth something, not {path!r}")
        self._set_zoom(path)
        chosen = self._chosen
        if look.alive(self) and chosen and not (chosen[: len(path)] == path and 0 < len(chosen) - len(path) <= self._depth):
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
        if look.alive(self) and self._zoom == target and self._shows(left):  # a handler may have gone elsewhere
            self._choose(left)

    def _set_zoom(self, path: PathNames) -> None:
        """Make ``path`` the zoom. A handler may close the widget meanwhile, so callers look before they go on."""
        changed = path != self._zoom
        self._zoom = path
        self.trail.path = [self.title, *path]
        if not changed:
            return
        self._point(None)
        if not look.alive(self):
            return
        self.invalidate()
        self.event_generate("<<Zoomed>>")
        if look.alive(self) and self.on_zoom is not None:
            self.on_zoom(path)

    @property
    def depth(self) -> int:
        return self._depth

    @depth.setter
    def depth(self, depth: int) -> None:
        self._depth = ctl.whole(depth, "depth", 1, 8)
        self.invalidate()

    # -- where the segments are --------------------------------------------------------------------

    def _current(self) -> None:
        """Draw now if a redraw is waiting, so that the keys and the pointer meet what will be seen."""
        if self._job is not None:
            look.cancel_later(self, self._job)
            self.redraw()

    @property
    def shown_paths(self) -> list[PathNames]:
        """The paths that have a segment, inner ring first."""
        self._current()
        return list(self._arcs)

    def point_of(self, path: Sequence[str]) -> tuple[int, int] | None:
        """The place in the middle of the segment of ``path``, or None while it has none."""
        self._current()
        arc = self._arcs.get(tuple(path))
        if arc is None:
            return None
        angle = (arc.start + arc.end) / 2
        away = self._hole + (arc.level - 0.5) * self._ring
        return round(self._centre[0] + away * math.sin(angle)), round(self._centre[1] - away * math.cos(angle))

    def path_at(self, x: float, y: float) -> PathNames | None:
        """The path of the segment at (x, y), or None for the centre and the places around the rings."""
        self._current()
        away = math.dist((x, y), self._centre)
        if not self._ring or not self._hole <= away <= self._radius:
            return None
        level = int((away - self._hole) / self._ring) + 1
        angle = math.atan2(x - self._centre[0], self._centre[1] - y) % TURN
        return next((arc.path for arc in self._arcs.values() if arc.level == level and arc.start <= angle < arc.end), None)

    def _in_centre(self, x: float, y: float) -> bool:
        return self._hole > 0 and math.dist((x, y), self._centre) < self._hole

    @property
    def hovered(self) -> PathNames | None:
        return self._hovered

    @property
    def status(self) -> str:
        """A line about the segment under the pointer, else about the chosen item; for a status bar."""
        path = self._hovered or self._chosen
        return self.describe(path) if path else ""

    # -- the pointer and the keys ------------------------------------------------------------------

    def _clicked(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        path = self.path_at(event.x, event.y)
        if path is None:
            if self._in_centre(event.x, event.y):
                self.zoom_out()
        elif self._is_group(path):
            self.zoom_to(path)
        else:
            self._choose(path)

    def _motion(self, event: tk.Event) -> None:
        self._pointer = (event.x, event.y)
        path = self.path_at(event.x, event.y) if self.enabled else None
        over = self.enabled and bool(self._zoom) and self._in_centre(event.x, event.y)
        wanted = "hand2" if over or (path is not None and self._is_group(path)) else ""
        if str(self.cget("cursor")) != wanted:
            super().configure(cursor=wanted)
        if over != self._over_centre:
            self._over_centre = over
            self.invalidate()
        self._point(path)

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
        self._outline("hover")
        self.event_generate("<<Hover>>")

    def _arrow(self, event: tk.Event) -> str:
        if not self.enabled:
            return "break"
        self._current()
        key, here = event.keysym, self._arcs.get(self._chosen)
        if here is None:
            if self._arcs:
                self._choose(next(iter(self._arcs)))
            return "break"
        ring = [arc.path for arc in sorted(self._arcs.values(), key=lambda arc: arc.start) if arc.level == here.level]
        if key in ("Left", "Right"):
            self._choose(ring[(ring.index(here.path) + (1 if key == "Right" else -1)) % len(ring)])
        elif key in ("Home", "End"):
            self._choose(ring[0 if key == "Home" else -1])
        elif key == "Up":
            if here.level > 1:
                self._choose(here.path[:-1])
        else:
            child = next((path for path in self._arcs if len(path) == len(here.path) + 1 and path[:-1] == here.path), None)
            if child is not None:
                self._choose(child)
        return "break"

    def _enter(self, _event: tk.Event) -> str:
        if not self.enabled or not self._chosen:
            return "break"
        chosen = self._chosen
        target = chosen if self._is_group(chosen) else chosen[:-1]
        if len(target) > len(self._zoom):
            self.zoom_to(target)
            if look.alive(self):
                self._current()
                inside = next((path for path in self._arcs if len(path) == len(target) + 1), None)
                if target == chosen and inside is not None:
                    self._choose(inside)
        return "break"

    def _back(self, _event: tk.Event) -> str:
        if self.enabled:
            self.zoom_out()
        return "break"

    def _escape(self, _event: tk.Event) -> str | None:
        if not self.enabled or not self._chosen:
            return None  # it may close the dialog around the rings
        self._choose(())
        return "break"

    def _keep_keys(self) -> None:
        if look.alive(self) and self.enabled:
            self.focus_set()

    def _apply_enabled(self) -> None:
        self.trail.configure(state=self.state)
        if not self.enabled:
            self._over_centre = False
            self._point(None)

    # -- drawing -----------------------------------------------------------------------------------

    def redraw(self) -> None:
        before = str(self.cget("background"))
        super().redraw()
        if look.alive(self) and str(self.cget("background")) != before:
            self.trail.invalidate()  # it takes its background from here

    def _fill(self, arc: Arc, palette: dict[str, str], colours: list[tuple[str, str]]) -> str:
        if not self.enabled:
            return palette["surface_alt"]
        fill = colours[self._colour_of[arc.path] % len(colours)][0]
        return look.blend(self, fill, palette["surface"], min(0.45, 0.15 * (arc.level - 1)))

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self._arcs, self._ring, self._hole, self._radius = {}, 0.0, 0.0, 0.0
        classic = self.classic
        top = self.px(28) + self.px(4)
        radius = 0 if classic else self.px(8)
        if height - top < 4:
            return
        self.round_rect(0, top, width, height, radius, palette["surface"], "" if classic else palette["border"], self.px(1), relief="sunken")
        size = int(min(width, height - top) - 2 * self.px(10))
        self._centre = (round(width / 2), round(top + (height - top) / 2))
        total = self._total()
        if size < self.px(60) or not total:
            if not total:
                self.create_text(*self._centre, text="No data", fill=palette["text_muted"], font=self.font(1.0), tags="empty")
            self.ring(0, top, width, height, palette, radius)
            return
        size -= size % 2
        self._radius = size / 2
        least = 1.5 / self._radius
        found = arcs(self._siblings_of_zoom(), self._zoom, self._depth, least)
        levels = max((arc.level for arc in found), default=1)
        self._hole = self._radius * 0.34
        self._ring = (self._radius - self._hole) / levels
        self._arcs = {arc.path: arc for arc in found}
        colours = treemap.tile_colours(self, palette)
        self._draw_rings(found, levels, palette, colours)
        self._draw_names(found, palette, colours)
        self._draw_centre(total, palette)
        self._outline("chosen")
        self._outline("hover")
        self.ring(0, top, width, height, palette, radius)

    def _draw_rings(self, found: list[Arc], levels: int, palette: dict[str, str], colours: list[tuple[str, str]]) -> None:
        parts = []
        cx, cy = self._centre
        for level in range(1, levels + 1):
            wedges: list[tuple[float, float, str]] = []
            at = 0.0
            for arc in sorted((arc for arc in found if arc.level == level), key=lambda arc: arc.start):
                if arc.start - at > 1e-9:
                    wedges.append((math.degrees(at), math.degrees(arc.start), palette["surface"]))  # a filler
                wedges.append((math.degrees(arc.start), math.degrees(arc.end), self._fill(arc, palette, colours)))
                at = arc.end
            if TURN - at > 1e-9:
                wedges.append((math.degrees(at), 360.0, palette["surface"]))
            outer = round(self._hole + level * self._ring)
            parts.append(Wheel(cx - outer, cy - outer, 2 * outer, outer - self._ring + self.px(1), tuple(wedges), self.px(1.5), palette["surface"]))
        self._painter = Painter(self)
        self._painter.show({name: parts if name == "marks" else [] for name in LAYERS}, False)

    def _draw_names(self, found: list[Arc], palette: dict[str, str], colours: list[tuple[str, str]]) -> None:
        font = self.font(0.85)
        line = font.metrics("linespace")
        for arc in found:
            away = self._hole + (arc.level - 0.5) * self._ring
            middle = (arc.start + arc.end) / 2
            x, y = self._centre[0] + away * math.sin(middle), self._centre[1] - away * math.cos(middle)
            if (arc.end - arc.start) * away < line or self._ring < line:
                continue
            for room in (font.measure(arc.item.name), self._ring * 1.6, self._ring):
                text = ctl.fit_text(font, arc.item.name, int(room))
                if text and self._holds(arc, x, y, font.measure(text) / 2 + 1, line / 2):
                    fill = self._fill(arc, palette, colours)
                    ink = treemap._readable(self, palette, fill) if self.enabled else palette["text_disabled"]
                    self.create_text(x, y, text=text, fill=ink, font=font, tags="name")
                    break

    def _holds(self, arc: Arc, x: float, y: float, half_wide: float, half_high: float) -> bool:
        """Whether a box around (x, y) lies inside a segment: its corners and the middles of its sides are tried."""
        inner = self._hole + (arc.level - 1) * self._ring
        for right in (-1, 0, 1):
            for down in (-1, 0, 1):
                dx, dy = x + right * half_wide - self._centre[0], y + down * half_high - self._centre[1]
                if not inner <= math.hypot(dx, dy) <= inner + self._ring:
                    return False
                if arc.end - arc.start < TURN - 1e-6 and (math.atan2(dx, -dy) - arc.start) % TURN > arc.end - arc.start:
                    return False
        return True

    def _draw_centre(self, total: float, palette: dict[str, str]) -> None:
        cx, cy = self._centre
        reach = self._hole - self.px(4)
        fill = look.lit(self, palette) if self._over_centre else palette["surface_alt"]
        self.disc(cx, cy, reach, fill, tags="centre")
        name = self._zoom[-1] if self._zoom else self.title
        bold, plain = self.font(0.95, "bold"), self.font(0.85)
        self.create_text(cx, cy, anchor="s", text=ctl.fit_text(bold, name, int(reach * 1.7)), fill=self.ink(palette), font=bold, tags="centre-text")
        self.create_text(cx, cy + self.px(2), anchor="n", text=ctl.fit_text(plain, str(self.format(total)), int(reach * 1.7)),
                         fill=self.ink(palette, "text_muted"), font=plain, tags="centre-text")
        if self._zoom and reach > 2 * bold.metrics("linespace"):
            self.chevron(cx, cy - reach * 0.68, self.ink(palette, "text_muted"), "up", 4)

    def _outline(self, what: str) -> None:
        """A smooth line around the chosen segment, or a thin one around the segment under the pointer."""
        self.delete(what)
        path = self._chosen if what == "chosen" else self._hovered
        arc = self._arcs.get(path) if path else None
        if arc is None or (what == "hover" and (path == self._chosen or not self.enabled)):
            return
        palette = look.colours(self, self._override)
        colour = palette["text_disabled"] if not self.enabled else palette["text"]
        thick = self.px(2.5 if what == "chosen" else 1)
        outer = self._hole + arc.level * self._ring - thick / 2 - 1
        inner = self._hole + (arc.level - 1) * self._ring + thick / 2 + 1
        reach = math.ceil(outer + thick) + 1
        steps = max(2, int((arc.end - arc.start) * outer / 4) + 1)

        def at(radius: float, number: int) -> tuple[float, float]:
            angle = arc.start + (arc.end - arc.start) * number / steps
            return round(reach + radius * math.sin(angle), 1), round(reach - radius * math.cos(angle), 1)

        round_about = [at(outer, number) for number in range(steps + 1)]
        back = [at(inner, number) for number in range(steps, -1, -1)]
        whole = arc.end - arc.start > TURN - 1e-6
        lines = [round_about, back] if whole else [[*round_about, *back, round_about[0]]]
        image = paint.strokes(self, 2 * reach, 2 * reach, [(line, thick, colour) for line in lines])
        item = self.create_image(self._centre[0] - reach, self._centre[1] - reach, anchor="nw", image=image, tags=what)
        self._pictures.append(image)
        self.tag_raise(item)
        self.tag_raise("ring")


__all__ = ["Arc", "Sunburst", "arcs"]
