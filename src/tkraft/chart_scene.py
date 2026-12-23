"""What a ``chart`` consists of, before anything is drawn: texts, rules, blocks, lines, areas and wheels with their places
and colours. ``chart_paint`` puts them on the canvas and ``chart_svg`` writes them to a file, so both show the same chart.

    sheet = Sheet(widget, back, colours, shades, dark=False, width=400)
    sheet.add("grid", Rule(40, 100, 380, 100, "#d8dce4", tag="grid"))
    sheet.layers["grid"]
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import look as look
from . import paint as paint
from .ctl import fit_text

Point = tuple[float, float]
# From the back to the front. A redraw leaves a layer alone whose parts did not change.
LAYERS = ("mark", "bands", "select", "grid", "axis", "window", "marks", "notes", "points", "frame", "legend", "overview", "grips", "button", "focus")
SCREEN_ONLY = ("mark", "select", "points", "grips", "button", "focus")  # not part of a saved picture


@dataclass(frozen=True, slots=True)
class Text:
    x: float
    y: float
    text: str
    fill: str
    anchor: str = "center"
    factor: float = 0.9
    weight: str = "normal"
    angle: int = 0
    tag: str = ""


@dataclass(frozen=True, slots=True)
class Rule:
    """A horizontal or vertical line."""

    x0: float
    y0: float
    x1: float
    y1: float
    fill: str
    width: float = 1
    dash: bool = False
    tag: str = ""


@dataclass(frozen=True, slots=True)
class Block:
    """A rectangle; ``ends`` names the side with round corners: top, bottom, left, right or all."""

    x0: int
    y0: int
    x1: int
    y1: int
    fill: str
    ends: str = ""
    radius: float = 0
    border: str = ""
    tag: str = ""
    thick: float = 1  # of the border, in design pixels
    relief: str = ""  # what a box with ``ends`` all is for a style with edges of two tones: raised, sunken or pressed


@dataclass(frozen=True, slots=True)
class Path:
    points: tuple[Point, ...]
    colour: str
    width: float
    closed: bool = False
    tag: str = "line"


@dataclass(frozen=True, slots=True)
class Fade:
    """The space between lines and a base, fading out towards the base."""

    runs: tuple[tuple[Point, ...], ...]
    base: float
    colour: str
    opacity: float
    tag: str = "area"


@dataclass(frozen=True, slots=True)
class Ribbon:
    """The space between an upper and a lower edge: runs of ``(x, upper, lower)``."""

    runs: tuple[tuple[tuple[float, float, float], ...], ...]
    colour: str
    opacity: float
    tag: str = "area"


@dataclass(frozen=True, slots=True)
class Shape:
    """A filled polygon whose edge something else is drawn over."""

    points: tuple[Point, ...]
    colour: str
    opacity: float
    tag: str = "area"


@dataclass(frozen=True, slots=True)
class Disc:
    """A circle with an optional rim. A ``minor`` one is left out while the chart is drawn the quick way."""

    x: float
    y: float
    size: int
    fill: str
    rim: str = ""
    rim_width: float = 1
    minor: bool = False
    tag: str = "dot"


@dataclass(frozen=True, slots=True)
class Wheel:
    """A pie or ring; each wedge is its first and last angle in degrees clockwise from the top, and its colour."""

    left: int
    top: int
    size: int
    hole: float
    wedges: tuple[tuple[float, float, str], ...]
    gap: int
    back: str
    tag: str = "wheel"


@dataclass(frozen=True, slots=True)
class Picture:
    """Pixels computed by ``build()`` as a PNG; ``quick()`` gives simpler parts for quick drawing. ``key`` tells
    pictures apart."""

    x: int
    y: int
    width: int
    height: int
    key: Any
    build: Callable[[], bytes] = field(compare=False)
    quick: Callable[[], Sequence[Any]] = field(compare=False)
    tag: str = "picture"


@dataclass(frozen=True, slots=True)
class Hit:
    """A mark that can be pointed at: its shape for the test, its series, its index in the data and its value."""

    shape: str
    geometry: tuple[float, ...]
    series: str
    index: int
    value: Any
    text: Callable[[], str] = field(compare=False)


class Sheet:
    """Sizes, fonts and colours for one drawing of a chart, and the layers it fills."""

    def __init__(self, widget: tk.Misc, back: str, colours: dict[str, str], shades: tuple[str, ...], dark: bool, width: int) -> None:
        self.widget, self.back, self.colours, self.shades, self.dark, self.width = widget, back, colours, shades, dark, width
        self.layers: dict[str, list[Any]] = {name: [] for name in LAYERS}
        self.muted = colours["text_muted"]
        self.classic = paint.shape_of(widget).classic  # the frame of the chart is drawn with the parts of an old desktop
        self.rule = look.blend(widget, back, colours["border"], 0.7)
        self.axis = look.blend(widget, colours["border"], colours["text_muted"], 0.4)
        self.line = self.height()

    def add(self, layer: str, *parts: Any) -> None:
        self.layers[layer].extend(parts)

    def px(self, value: float) -> int:
        return look.px(self.widget, value)  # type: ignore[arg-type]

    def font(self, factor: float = 0.9, weight: str = "normal") -> Any:
        return look.font(self.widget, factor=factor, weight=weight)

    def measure(self, text: str, factor: float = 0.9, weight: str = "normal") -> int:
        return int(self.font(factor, weight).measure(text))

    def height(self, factor: float = 0.9, weight: str = "normal") -> int:
        return int(self.font(factor, weight).metrics("linespace"))

    def fit(self, text: str, width: float, factor: float = 0.9, weight: str = "normal") -> str:
        """``text`` on one line, cut with an ellipsis when it is wider than ``width``."""
        return fit_text(self.font(factor, weight), " ".join(text.split()), int(width))

    def blend(self, first: str, second: str, amount: float) -> str:
        return look.blend(self.widget, first, second, amount)

    def shade(self, number: int, colour: str = "") -> str:
        """The colour of a series: its own, or the one that belongs to its place."""
        if colour:
            return self.colours.get(colour, colour)
        return self.shades[number % len(self.shades)]


def apart(places: Sequence[tuple[float, float]], gap: float) -> list[int]:
    """Which of the labels, each a centre and a width in rising or falling order, to show so that none touches another:
    every second, third and so on if they are regular, and in any case no two closer than ``gap``."""
    if not places:
        return []
    for step in (1, 2, 3, 4, 5, 10, 20, 50, 100):
        kept = list(range(0, len(places), step))
        if all(abs(places[a][0] - places[b][0]) >= (places[a][1] + places[b][1]) / 2 + gap for a, b in zip(kept, kept[1:])):
            return kept
    return [0]


# -- clipping -----------------------------------------------------------------------------


def clip_run(points: Sequence[Point], box: tuple[float, float, float, float]) -> list[list[Point]]:
    """The parts of a line that lie inside ``box`` (left, top, right, bottom)."""
    left, top, right, bottom = box
    if all(left <= x <= right and top <= y <= bottom for x, y in points):
        return [list(points)] if points else []
    runs: list[list[Point]] = []
    joined = False
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        dx, dy = x2 - x1, y2 - y1
        enter, leave = 0.0, 1.0
        for delta, room in ((-dx, x1 - left), (dx, right - x1), (-dy, y1 - top), (dy, bottom - y1)):
            if delta == 0:
                if room < 0:
                    leave = -1.0
            elif delta < 0:
                enter = max(enter, room / delta)
            else:
                leave = min(leave, room / delta)
        if enter > leave:
            joined = False
            continue
        if not joined or enter > 0:
            runs.append([(x1 + enter * dx, y1 + enter * dy)])
        runs[-1].append((x1 + leave * dx, y1 + leave * dy))
        joined = leave >= 1
    return runs


def clamp_edge(points: Sequence[Point], box: tuple[float, float, float, float]) -> list[Point]:
    """A line cut off at the left and right of ``box``, and pressed flat along its top and bottom: the edge of an area."""
    left, top, right, bottom = box
    found: list[Point] = []
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        if x2 < left or x1 > right:
            continue
        cuts = {0.0, 1.0}
        for limit, start, delta in ((left, x1, x2 - x1), (right, x1, x2 - x1), (top, y1, y2 - y1), (bottom, y1, y2 - y1)):
            if delta and 0 < (limit - start) / delta < 1:
                cuts.add((limit - start) / delta)
        for t in sorted(cuts):
            x, y = x1 + t * (x2 - x1), y1 + t * (y2 - y1)
            if left - 1e-6 <= x <= right + 1e-6:
                place = (x, min(bottom, max(top, y)))
                if not found or found[-1] != place:
                    found.append(place)
    return found


__all__ = ["LAYERS", "SCREEN_ONLY", "Block", "Disc", "Fade", "Hit", "Path", "Picture", "Point", "Ribbon", "Rule", "Shape", "Sheet", "Text",
           "Wheel", "apart", "clamp_edge", "clip_run"]
