"""Sankey: how amounts flow from node to node, as bands whose thickness is the amount. Standard library only.

    flows = [("Coal", "Power", 25), ("Gas", "Power", 40), ("Power", "Homes", 30), ("Power", "Industry", 35)]
    view = Sankey(parent, flows, on_change=print)

A link is ``(source, target, value)`` or a mapping with those three keys. The nodes are the names in the links. Two links
between the same nodes are added up, a link worth zero (or below 1e-150) is left out, and a value that is negative or not a finite number is
refused. A flow that comes back to where it started cannot be drawn: it raises ``ValueError`` that names the circle. At most
``MAX_LINKS`` links are taken.

A node stands in the column after the furthest of its sources, and a node that nothing leaves in the last column. The order
in each column is chosen to make the bands cross little (``layout``, which needs no window). A node is as tall as the larger
of what comes in and what goes out.

The pointer on a node lights up the flows into and out of it, on a band that flow. ``value`` is the chosen node (its name),
the chosen link ``(source, target)`` or None; ``<<Changed>>`` follows a change of it and ``<<Hover>>`` of what is under the
pointer.

With the keys, Up and Down move in a column, Home and End to the top and the bottom of it. Right goes from a node into its
first flow and from a flow to the node it leads to, Left the other way. On a flow, Up and Down go through the flows of the
node it was entered from. Escape chooses nothing.
"""

from __future__ import annotations

import math
import tkinter as tk
from bisect import bisect_left, insort
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from . import ctl as ctl
from . import look as look
from . import tooltip as tooltip
from .chart import SERIES_DARK, SERIES_LIGHT
from .chart_paint import Painter
from .chart_scale import shown
from .chart_scene import LAYERS, Block, Path, Ribbon, Text

MAX_LINKS = 5000
MAX_NODES = 2000
MAX_SEGMENTS = 20_000  # the pieces of all links, one for each column a link crosses
SMOOTH_LINKS = 300  # more links than this are drawn as plain polygons: pictures of them would take too much memory
TRANSPOSE_LIMIT = 1500  # pieces up to which neighbours are also swapped one by one
SWEEPS = 8

Key = tuple[str, str]
Choice = str | Key


@dataclass(frozen=True)
class Link:
    source: str
    target: str
    value: float


def links(data: Iterable[Any]) -> tuple[Link, ...]:
    """``data`` as checked links: added up per pair, without those worth zero, and free of circles."""
    if isinstance(data, (str, bytes, Mapping)) or not isinstance(data, Iterable):
        raise ValueError(f"links must be a list of links, not {data!r}")
    total: dict[Key, float] = {}
    for count, entry in enumerate(data, 1):
        if count > MAX_LINKS:
            raise ValueError(f"links may hold at most {MAX_LINKS} links")
        if isinstance(entry, Link):
            parts: Any = (entry.source, entry.target, entry.value)
        elif isinstance(entry, Mapping):
            if set(entry) != {"source", "target", "value"}:
                raise ValueError(f"a link needs source, target and value and nothing else, not {dict(entry)!r}")
            parts = entry["source"], entry["target"], entry["value"]
        else:
            parts = entry
        if not isinstance(parts, (tuple, list)) or len(parts) != 3:
            raise ValueError(f"a link must be (source, target, value), not {entry!r}")
        source, target, value = parts
        for name in (source, target):
            if not isinstance(name, str) or not name:
                raise ValueError(f"the names of a link must be text that is not empty, not {name!r} in {entry!r}")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1e150:
            raise ValueError(f"the value of a link must be a finite number of zero or more, not {value!r} in {entry!r}")
        if value >= 1e-150:  # less cannot be given a thickness: the pixels for one unit would be without end
            total[source, target] = total.get((source, target), 0.0) + value
    made = tuple(Link(source, target, value) for (source, target), value in total.items())
    names = {name for link in made for name in (link.source, link.target)}
    if len(names) > MAX_NODES:
        raise ValueError(f"links may join at most {MAX_NODES} nodes, not {len(names)}")
    _columns(made)  # raises on a circle
    return made


def _columns(made: Sequence[Link]) -> dict[str, int]:
    """The column of each node: one more than the furthest of its sources, the last one for a node nothing leaves."""
    out: dict[str, list[str]] = {}
    waiting: dict[str, int] = {}
    for link in made:
        out.setdefault(link.source, []).append(link.target)
        out.setdefault(link.target, [])
        waiting[link.target] = waiting.get(link.target, 0) + 1
        waiting.setdefault(link.source, 0)
    ready = [name for name, count in waiting.items() if not count]
    column = dict.fromkeys(out, 0)
    for name in ready:  # grows while it is read
        for target in out[name]:
            column[target] = max(column[target], column[name] + 1)
            waiting[target] -= 1
            if not waiting[target]:
                ready.append(target)
    if len(ready) < len(out):
        raise ValueError(f"links go round in a circle, which a Sankey diagram cannot show: {_circle(out, set(out) - set(ready))}")
    last = max(column.values(), default=0)
    for name, targets in out.items():
        if not targets:
            column[name] = last
    return column


def _circle(out: Mapping[str, list[str]], stuck: set[str]) -> str:
    """One circle among the nodes that never became ready, written as ``a -> b -> a``."""
    into = {target: source for source in stuck for target in out[source] if target in stuck}  # each stuck node has such a source
    name, seen = next(iter(sorted(stuck))), []
    while name not in seen:
        seen.append(name)
        name = into[name]
    circle = [name, *reversed(seen[seen.index(name):])]
    text = circle if len(circle) <= 8 else [*circle[:4], "...", *circle[-3:]]
    return " -> ".join(text)


def crossings(left: Sequence[Any], right: Sequence[Any], edges: Iterable[tuple[Any, Any]]) -> int:
    """How many pairs of ``edges`` between two columns cross, with the columns in the order given."""
    high = {node: place for place, node in enumerate(left)}
    low = {node: place for place, node in enumerate(right)}
    seen: list[int] = []
    found = 0
    for _from, to in sorted((high[a], low[b]) for a, b in edges):
        found += len(seen) - bisect_left(seen, to + 1)
        insort(seen, to)
    return found


class _Graph:
    """The columns with a stand-in node wherever a link passes through one, so that order and places treat it like any
    other. Nodes are numbers; ``names[n]`` is empty for a stand-in."""

    def __init__(self, made: Sequence[Link]) -> None:
        column = _columns(made)
        self.names: list[str] = list(column)
        number = {name: place for place, name in enumerate(self.names)}
        self.column = [column[name] for name in self.names]
        self.paths: list[list[int]] = []  # the nodes each link passes, from source to target
        self.pieces: list[tuple[int, int, float]] = []
        for link in made:
            path = [number[link.source]]
            for between in range(column[link.source] + 1, column[link.target]):
                path.append(len(self.names))
                self.names.append("")
                self.column.append(between)
            path.append(number[link.target])
            self.paths.append(path)
            self.pieces += [(a, b, link.value) for a, b in zip(path, path[1:])]
            if len(self.pieces) > MAX_SEGMENTS:
                raise ValueError(f"links are too many and too long to lay out (more than {MAX_SEGMENTS} pieces)")
        self.before: list[list[tuple[int, float]]] = [[] for _name in self.names]
        self.after: list[list[tuple[int, float]]] = [[] for _name in self.names]
        for a, b, value in self.pieces:
            self.after[a].append((b, value))
            self.before[b].append((a, value))
        self.size = [max(sum(value for _n, value in self.before[n]), sum(value for _n, value in self.after[n])) for n in range(len(self.names))]
        self.columns: list[list[int]] = [[] for _column in range(max(self.column, default=-1) + 1)]
        for node, place in enumerate(self.column):
            self.columns[place].append(node)

    def crossed(self, order: Sequence[Sequence[int]]) -> int:
        between: list[list[tuple[int, int]]] = [[] for _column in order]
        for a, b, _value in self.pieces:
            between[self.column[a]].append((a, b))
        return sum(crossings(order[at], order[at + 1], between[at]) for at in range(len(order) - 1))

    def arrange(self) -> None:
        """Order each column by the weighted mean place of the neighbours, to and fro, and keep the best that was seen."""
        order = [list(column) for column in self.columns]
        best, least = [list(column) for column in order], self.crossed(order)
        swap = len(self.pieces) <= TRANSPOSE_LIMIT
        for sweep in range(SWEEPS):
            if not least:
                break
            forward = sweep % 2 == 0
            sides = self.before if forward else self.after
            for at in range(1, len(order)) if forward else range(len(order) - 2, -1, -1):
                other = order[at - 1 if forward else at + 1]
                place = {node: number / max(1, len(other) - 1) for number, node in enumerate(other)}
                own = {node: number / max(1, len(order[at]) - 1) for number, node in enumerate(order[at])}

                means = {}
                for node in order[at]:
                    total = sum(value for _n, value in sides[node])
                    means[node] = sum(place[n] * value for n, value in sides[node]) / total if total else own[node]
                order[at].sort(key=means.__getitem__)
            if swap:
                self._transpose(order)
            found = self.crossed(order)
            if found < least:
                best, least = [list(column) for column in order], found
        self.columns = best

    def _transpose(self, order: list[list[int]]) -> None:
        """Swap neighbours as long as that removes crossings (a few rounds at most)."""
        place = {node: number for column in order for number, node in enumerate(column)}

        def cost(upper: int, lower: int) -> int:
            return sum(1 for side in (self.before, self.after) for a, _v in side[upper] for b, _w in side[lower] if place[a] > place[b])

        for _round in range(4):
            moved = False
            for column in order:
                for number in range(len(column) - 1):
                    upper, lower = column[number], column[number + 1]
                    if cost(lower, upper) < cost(upper, lower):
                        column[number], column[number + 1] = lower, upper
                        place[upper], place[lower] = number + 1, number
                        moved = True
            if not moved:
                return

    def positions(self, height: float, gap: float) -> tuple[list[float], list[float], float]:
        """The top and the height of every node in ``height``, and the pixels for one unit of value."""
        gaps = [min(gap, 0.5 * height / max(1, len(column))) for column in self.columns]
        scale = min(((height - gaps[at] * (len(column) - 1)) / sum(self.size[n] for n in column)
                     for at, column in enumerate(self.columns)), default=0.0)
        high = [size * scale for size in self.size]
        top = [0.0] * len(self.names)
        for at, column in enumerate(self.columns):
            y = max(0.0, (height - sum(high[n] for n in column) - gaps[at] * (len(column) - 1)) / 2)
            for node in column:
                top[node] = y
                y += high[node] + gaps[at]
        for round_ in range(24):  # pull each node towards its neighbours, keeping the order and the gaps
            forward = round_ % 2 == 0
            sides = self.before if forward else self.after
            for at in range(len(self.columns)) if forward else range(len(self.columns) - 1, -1, -1):
                column = self.columns[at]
                for node in column:
                    total = sum(value for _n, value in sides[node])
                    if total:
                        top[node] = sum((top[n] + high[n] / 2) * value for n, value in sides[node]) / total - high[node] / 2
                low = 0.0
                for node in column:
                    top[node] = max(top[node], low)
                    low = top[node] + high[node] + gaps[at]
                ceiling = height
                for node in reversed(column):
                    top[node] = min(top[node], ceiling - high[node])
                    ceiling = top[node] - gaps[at]
        return top, high, scale


@dataclass(frozen=True)
class NodeBox:
    name: str
    column: int
    x: float
    y: float
    width: float
    height: float
    value: float


@dataclass(frozen=True)
class Band:
    """A link as drawn: ``points`` are ``(x, y)`` of its upper edge at each end of a node it passes, ``thick`` its height."""

    link: Link
    points: tuple[tuple[float, float], ...]
    thick: float


def layout(data: Iterable[Any], width: float, height: float, node_width: float = 14, gap: float = 10) -> tuple[list[NodeBox], list[Band]]:
    """Where the nodes and bands of ``data`` go in ``width`` by ``height``. Nodes come column by column from the top."""
    made = links(data)
    if not made or width <= node_width or height <= 0:
        return [], []
    graph = _Graph(made)
    graph.arrange()
    top, high, scale = graph.positions(height, gap)
    step = (width - node_width) / max(1, len(graph.columns) - 1)
    x = [column * step for column in graph.column]
    # Where each piece leaves and arrives: stacked at a node in the order of the other ends, so that bands do not cross there.
    start: dict[tuple[int, int], float] = {}
    end: dict[tuple[int, int], float] = {}
    for node in range(len(graph.names)):
        y = top[node]
        for other, value in sorted(graph.after[node], key=lambda entry: top[entry[0]]):
            start[node, other] = y
            y += value * scale
        y = top[node]
        for other, value in sorted(graph.before[node], key=lambda entry: top[entry[0]]):
            end[other, node] = y
            y += value * scale
    boxes = [NodeBox(graph.names[n], at, x[n], top[n], node_width, high[n], graph.size[n])
             for at, column in enumerate(graph.columns) for n in column if graph.names[n]]
    bands = []
    for link, path in zip(made, graph.paths):
        points: list[tuple[float, float]] = []
        for a, b in zip(path, path[1:]):
            points += [(x[a] + node_width, start[a, b]), (x[b], end[a, b])]
        bands.append(Band(link, tuple(points), link.value * scale))
    return boxes, bands


def outline(points: Sequence[tuple[float, float]], step: float = 6) -> list[tuple[float, float]]:
    """The upper edge of a band: level through the nodes it passes and an S bend between them, a point every ``step``."""
    found = [points[0]]
    for number, ((x0, y0), (x1, y1)) in enumerate(zip(points, points[1:])):
        count = max(1, int((x1 - x0) / step)) if number % 2 == 0 else 1
        for part in range(1, count + 1):
            t = part / count
            found.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t * t * (3 - 2 * t)))
    return found


class Sankey(ctl.Control):
    """A Sankey diagram. See the module text.

    ``format(value)`` writes an amount and ``on_change(value)`` runs when the choice changes."""

    default_size = (460, 300)

    def __init__(self, master: tk.Misc, data: Iterable[Any] = (), format: Callable[[float], str] | None = None,
                 on_change: Callable[[Choice | None], Any] | None = None, state: str = "normal", **options: Any) -> None:
        if format is not None and not callable(format):
            raise ValueError(f"format must be a function, not {format!r}")
        self.format = format or shown
        self._set(data)
        self._chosen: Choice | None = None
        self._hovered: Choice | None = None
        self._anchor: tuple[str, str] | None = None  # the node a flow was entered from, and the side: "out" or "in"
        self._pointer = (0, 0)
        self.boxes: dict[str, NodeBox] = {}
        self.bands: dict[Key, Band] = {}
        self._edges: dict[Key, list[tuple[float, float]]] = {}
        self._offset = (0.0, 0.0)
        self._painter: Painter | None = None
        super().__init__(master, state=state, **options)
        self.tip = tooltip.Tooltip(self, lambda: self.describe(self._hovered) if self._hovered is not None else "",
                                   area=lambda: (self._pointer[0] - self.px(8), self._pointer[1] - self.px(8), self.px(16), self.px(16)))
        self.listen("<Motion>", self._motion)
        self.listen("<Leave>", lambda _event: self._point(None))
        self.listen("<Button-1>", self._clicked)
        for name in ("Left", "Right", "Up", "Down", "Home", "End"):
            self.listen(f"<KeyPress-{name}>", self._key)
        self.listen("<Escape>", self._escape)
        self.on_change = on_change

    # -- the links ---------------------------------------------------------------------------------

    def _set(self, data: Iterable[Any]) -> None:
        made = links(data)
        _Graph(made)  # raises when the pieces are too many
        self._links = made
        self._names = dict.fromkeys(name for link in made for name in (link.source, link.target))

    @property
    def links(self) -> tuple[Link, ...]:
        return self._links

    @links.setter
    def links(self, data: Iterable[Any]) -> None:
        self._set(data)
        self._point(None)
        if look.alive(self) and self._chosen is not None and not self._exists(self._chosen):
            self.value = None
        if look.alive(self):
            self.invalidate()

    def _exists(self, choice: Choice) -> bool:
        if isinstance(choice, str):
            return choice in self._names
        return any((link.source, link.target) == choice for link in self._links)

    def total(self, name: str) -> tuple[float, float]:
        """What comes into a node and what goes out of it."""
        return (sum(link.value for link in self._links if link.target == name), sum(link.value for link in self._links if link.source == name))

    def describe(self, choice: Choice) -> str:
        """A node or a link as one line of text, as the tool tip shows it."""
        if not self._exists(choice):
            return ""
        if isinstance(choice, str):
            came, went = self.total(choice)
            if came and went:
                return f"{choice}: in {self.format(came)}, out {self.format(went)}"
            return f"{choice}: {self.format(came or went)}"
        source, target = choice
        value = next(link.value for link in self._links if (link.source, link.target) == choice)
        share = 100 * value / self.total(source)[1]
        return f"{source} \u2192 {target}: {self.format(value)} ({share:.0f}% of {source})"

    # -- the choice --------------------------------------------------------------------------------

    @property
    def value(self) -> Choice | None:
        return self._chosen

    @value.setter
    def value(self, choice: Choice | None) -> None:
        if isinstance(choice, list):
            choice = tuple(choice)  # type: ignore[assignment]
        if choice is not None and not self._exists(choice):
            raise ValueError(f"value must be a node, a link as (source, target) or None, not {choice!r}")
        if choice == self._chosen:
            return
        self._chosen = choice
        self._light()
        self.event_generate("<<Changed>>")
        if look.alive(self):
            self._changed()

    @property
    def hovered(self) -> Choice | None:
        return self._hovered

    @property
    def status(self) -> str:
        choice = self._hovered if self._hovered is not None else self._chosen
        return self.describe(choice) if choice is not None else ""

    def connected(self, choice: Choice) -> list[Key]:
        """The links that light up with a node or a link."""
        if isinstance(choice, str):
            return [(link.source, link.target) for link in self._links if choice in (link.source, link.target)]
        return [choice] if self._exists(choice) else []

    # -- the pointer and the keys ------------------------------------------------------------------

    def _current(self) -> None:
        if self._job is not None:
            look.cancel_later(self, self._job)
            self.redraw()

    def at(self, x: float, y: float) -> Choice | None:
        """The node or the link at (x, y) on the widget, or None."""
        self._current()
        left, top = self._offset
        x, y = x - left, y - top
        for name, box in self.boxes.items():
            if box.x <= x <= box.x + box.width and box.y - 1 <= y <= box.y + max(box.height, 2) + 1:
                return name
        for key, edge in reversed(self._edges.items()):
            place = bisect_left(edge, (x,))
            if 0 < place < len(edge):
                (x0, y0), (x1, y1) = edge[place - 1], edge[place]
                upper = y0 + (y1 - y0) * (x - x0) / (x1 - x0) if x1 > x0 else y0
                if upper - 1 <= y <= upper + max(self.bands[key].thick, 2) + 1:
                    return key
        return None

    def point_of(self, choice: Choice) -> tuple[int, int] | None:
        """A place on the widget that belongs to a node or a link, or None while it is not drawn."""
        self._current()
        left, top = self._offset
        if isinstance(choice, str):
            box = self.boxes.get(choice)
            return None if box is None else (round(left + box.x + box.width / 2), round(top + box.y + box.height / 2))
        edge = self._edges.get(choice)
        if edge is None:
            return None
        x, y = edge[len(edge) // 2] if len(edge) > 2 else ((edge[0][0] + edge[-1][0]) / 2, (edge[0][1] + edge[-1][1]) / 2)
        return round(left + x), round(top + y + self.bands[choice].thick / 2)

    def _motion(self, event: tk.Event) -> None:
        self._pointer = (event.x, event.y)
        self._point(self.at(event.x, event.y) if self.enabled else None)

    def _point(self, choice: Choice | None) -> None:
        if choice == self._hovered:
            return
        self._hovered = choice
        if not hasattr(self, "tip"):
            return
        if choice is None:
            self.tip.hide()
        else:
            self.tip.restart()
        self._light()
        self.event_generate("<<Hover>>")

    def _clicked(self, event: tk.Event) -> None:
        if self.enabled:
            found = self.at(event.x, event.y)
            self._anchor = None
            self.value = found

    def _flows(self, name: str, side: str) -> list[Key]:
        """The links that leave ("out") or enter ("in") a node, from the top."""
        keys = [(link.source, link.target) for link in self._links if name == (link.source if side == "out" else link.target)]
        other = 1 if side == "out" else 0
        return sorted(keys, key=lambda key: self.boxes[key[other]].y)

    def _key(self, event: tk.Event) -> str:
        self._current()
        if not self.enabled or not self.boxes:
            return "break"
        key, chosen = event.keysym, self._chosen
        if chosen is None:
            self.value = next(iter(self.boxes))
        elif isinstance(chosen, str):
            column = [name for name, box in self.boxes.items() if box.column == self.boxes[chosen].column]
            here = column.index(chosen)
            if key in ("Up", "Down", "Home", "End"):
                place = {"Up": max(0, here - 1), "Down": min(len(column) - 1, here + 1), "Home": 0, "End": len(column) - 1}[key]
                self.value = column[place]
            else:
                side = "out" if key == "Right" else "in"
                flows = self._flows(chosen, side)
                if flows:
                    self._anchor = chosen, side
                    self.value = flows[0]
        else:
            source, target = chosen
            if key in ("Left", "Right"):
                self.value = target if key == "Right" else source
            else:
                anchor = self._anchor
                if anchor is None or anchor[0] != (source if anchor[1] == "out" else target):
                    anchor = self._anchor = source, "out"
                flows = self._flows(*anchor)
                here = flows.index(chosen)
                place = {"Up": max(0, here - 1), "Down": min(len(flows) - 1, here + 1), "Home": 0, "End": len(flows) - 1}[key]
                self.value = flows[place]
        return "break"

    def _escape(self, _event: tk.Event) -> str | None:
        if not self.enabled or self._chosen is None:
            return None
        self.value = None
        return "break"

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._point(None)

    # -- drawing -----------------------------------------------------------------------------------

    def _palette_of(self, name: str, palette: dict[str, str]) -> str:
        if not self.enabled:
            return palette["text_disabled"]
        shades = SERIES_DARK if self.dark else SERIES_LIGHT
        return shades[list(self._names).index(name) % len(shades)]

    def _parts(self, keys: Iterable[Key], opacity: float, palette: dict[str, str]) -> list[Any]:
        """The bands of ``keys``: tinted insides with a smooth line along both edges."""
        left, top = self._offset
        smooth = len(self.bands) <= SMOOTH_LINKS
        parts: list[Any] = []
        for key in keys:
            edge = self._edges.get(key)
            if edge is None:
                continue
            thick = max(1.0, self.bands[key].thick)
            colour = self._palette_of(key[0], palette)
            upper = tuple((left + x, top + y) for x, y in edge)
            lower = tuple((x, y + thick) for x, y in upper)
            if smooth:
                parts.append(Ribbon((tuple((x, a, b) for (x, a), (_x, b) in zip(upper, lower)),), colour, opacity, tag="band"))
                line = look.blend(self, palette["surface"], colour, min(1.0, opacity + 0.2))
                parts += [Path(upper, line, 1, tag="edge"), Path(lower, line, 1, tag="edge")]
            else:
                fill = look.blend(self, palette["surface"], colour, opacity)
                parts.append(Ribbon((tuple((x, a, b) for (x, a), (_x, b) in zip(upper, lower)),), fill, 1.0, tag="band"))
        return parts

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self.boxes, self.bands, self._edges = {}, {}, {}
        classic = self.classic
        radius = 0 if classic else self.px(8)
        self.round_rect(0, 0, width, height, radius, palette["surface"], "" if classic else palette["border"], self.px(1), relief="sunken")
        pad = self.px(12)
        self._offset = (pad, pad)
        boxes, bands = layout(self._links, width - 2 * pad, height - 2 * pad, self.px(14), self.px(12))
        if not boxes:
            self.create_text(width / 2, height / 2, text="No data" if not self._links else "No room", fill=palette["text_muted"],
                             font=self.font(1.0), tags="empty")
            self.ring(0, 0, width, height, palette, radius)
            return
        self.boxes = {box.name: box for box in boxes}
        self.bands = {(band.link.source, band.link.target): band for band in bands}
        self._edges = {key: outline(band.points, self.px(6)) for key, band in self.bands.items()}
        self._painter = Painter(self)
        layers: dict[str, list[Any]] = {name: [] for name in LAYERS}
        layers["bands"] = self._parts(self._edges, 0.32 if len(self.bands) <= SMOOTH_LINKS else 0.4, palette)
        layers["notes"], layers["marks"] = self._node_parts(width, palette)
        self._painter.show(layers, len(self.bands) > SMOOTH_LINKS)
        self._light()
        self.ring(0, 0, width, height, palette, radius)

    def _node_parts(self, width: int, palette: dict[str, str]) -> tuple[list[Any], list[Any]]:
        left, top = self._offset
        font = self.font(0.9)
        line = font.metrics("linespace")
        columns = max(box.column for box in self.boxes.values()) + 1
        step = (width - 2 * left) / max(1, columns - 1)
        texts: list[Any] = []
        blocks: list[Any] = []
        below: dict[int, float] = {}  # the lowest name written in each column: names must not lie on each other
        for name, box in self.boxes.items():
            x0, y0 = round(left + box.x), round(top + box.y)
            x1, y1 = round(left + box.x + box.width), max(y0 + 2, round(top + box.y + box.height))
            colour = self._palette_of(name, palette)
            blocks.append(Block(x0, y0, x1, y1, colour, tag="node"))
            middle = max(below.get(box.column, -math.inf) + line / 2, (y0 + y1) / 2)
            if middle > (y0 + y1) / 2 + max(line / 2, (y1 - y0) / 2):
                continue
            last = box.column == columns - 1
            text = ctl.fit_text(font, name, int(min(step - box.width, self.px(220)) - self.px(12)))
            if text:
                below[box.column] = middle + line / 2
                ink = palette["text"] if self.enabled else palette["text_disabled"]
                texts.append(Text(x0 - self.px(6) if last and columns > 1 else x1 + self.px(6), middle, text, ink,
                                  "e" if last and columns > 1 else "w", tag="name"))
        return texts, blocks

    def _light(self) -> None:
        """Draw the flows of what is chosen and under the pointer once more, stronger, and mark the choice."""
        if self._painter is None or not self.boxes:
            return
        palette = look.colours(self, self._override)
        keys: list[Key] = []
        for choice in (self._chosen, self._hovered):
            if choice is not None and self.enabled:
                keys += [key for key in self.connected(choice) if key not in keys]
        self._painter.layer("select", self._parts(keys, 0.62, palette))
        marks: list[Any] = []
        left, top = self._offset
        ink = palette["text"] if self.enabled else palette["text_disabled"]
        if isinstance(self._chosen, str) and self._chosen in self.boxes:
            box = self.boxes[self._chosen]
            x0, y0 = round(left + box.x) - 3, round(top + box.y) - 3
            x1, y1 = round(left + box.x + box.width) + 3, max(y0 + 8, round(top + box.y + box.height) + 3)
            marks.append(Block(x0, y0, x1, y1, "", "all", self.px(4), ink, "chosen", 2))
        elif self._chosen in self._edges:
            edge = tuple((left + x, top + y) for x, y in self._edges[self._chosen])  # type: ignore[index]
            thick = max(1.0, self.bands[self._chosen].thick)  # type: ignore[index]
            marks += [Path(edge, ink, self.px(2), tag="chosen"), Path(tuple((x, y + thick) for x, y in edge), ink, self.px(2), tag="chosen")]
        self._painter.layer("points", marks)
        self.tag_raise("ring")


__all__ = ["MAX_LINKS", "MAX_NODES", "Band", "Link", "NodeBox", "Sankey", "crossings", "layout", "links", "outline"]
