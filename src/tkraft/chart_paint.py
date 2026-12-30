"""Puts the parts of a ``chart_scene`` on a canvas, with smooth edges or the quick way. Standard library only.

    painter = Painter(canvas)
    painter.show(sheet.layers, quick=False)     # draws the layers that changed since the last time

Everything with a slanted or round edge is a picture computed by ``paint`` or here. The quick way uses the canvas's own
shapes, whose edges are jagged but cost nothing; the chart does that while it is resized, zoomed or fed.
"""

from __future__ import annotations

import math
import tkinter as tk
from bisect import bisect_right
from collections.abc import Callable, Sequence
from typing import Any

from . import look as look
from . import paint as paint
from .chart_scene import LAYERS, Block, Disc, Fade, Path, Picture, Point, Ribbon, Rule, Shape, Text, Wheel

RGB = tuple[int, int, int]


def area_png(width: int, height: int, runs: Sequence[Sequence[tuple[float, float]]], base: float, colour: tuple[int, int, int],
             opacity: float = 0.22, haze: int = 0) -> bytes:
    """The space between lines and the height ``base``, fading out towards it. The edge along the line is not
    smooth: the line is drawn over it."""
    top = min((y for run in runs for _x, y in run), default=base)
    bottom = max((y for run in runs for _x, y in run), default=base)
    fading = bytearray()
    for row in range(height):
        reach = base - top if row + 0.5 < base else bottom - base
        fading.append(round(255 * opacity * (0.1 + 0.9 * min(1.0, abs(base - row - 0.5) / reach) ** 0.8)) if reach > 0 else 0)
    pixels, stride = _blank(width, height, colour, haze), width * 4
    for run in runs:
        at = 0
        for column in range(max(0, round(run[0][0])), min(width, round(run[-1][0]))):
            x = column + 0.5
            while at < len(run) - 2 and run[at + 1][0] < x:
                at += 1
            (x1, y1), (x2, y2) = run[at], run[at + 1]
            y = y1 + (y2 - y1) * min(1.0, max(0.0, (x - x1) / (x2 - x1))) if x2 > x1 else y1
            first, last = max(0, round(min(y, base))), min(height, round(max(y, base)))
            if last > first:
                begin = first * stride + column * 4 + 3
                pixels[begin:begin + stride * (last - first - 1) + 1:stride] = fading[first:last]
    return _finish(width, height, pixels)


def wheel_png(size: int, hole: float, wedges: Sequence[tuple[float, float, tuple[int, int, int]]], gap: float) -> bytes:
    """A pie, or a ring when ``hole`` (the inner radius) is above zero. A wedge is its first and last angle in radians,
    clockwise from the top, and its colour; ``gap`` pixels stay clear between two wedges."""
    middle, radius, turn = size / 2, size / 2 - 0.5, 2 * math.pi
    rays: list[Point] = [] if len(wedges) < 2 else [(math.sin(first), -math.cos(first)) for first, _last, _colour in wedges]

    starts = [first for first, _last, _colour in wedges]  # in rising order, so that a ring of a thousand wedges is as quick

    def shade(x: float, y: float) -> tuple[int, int, int]:
        angle = math.atan2(x, -y) % turn
        first, last, colour = wedges[max(0, bisect_right(starts, angle) - 1)]
        return colour if first <= angle <= last else wedges[-1][2]

    def at(x: float, y: float, close: Sequence[Point] = (), colour: tuple[int, int, int] | None = None) -> bytes:
        away = math.hypot(x, y)
        cover = min(1.0, radius + 0.5 - away, away - hole + 0.5 if hole else 1.0)
        if cover <= 0:
            return paint.CLEAR
        if close:
            cover = min(cover, away - gap / 2 + 0.5)  # all the gaps meet in the middle
        for right, down in close:
            if x * right + y * down > 0:
                cover = min(cover, abs(x * down - y * right) - gap / 2 + 0.5)
        if cover <= 0:
            return paint.CLEAR
        return bytes((*(colour or shade(x, y)), round(255 * cover)))

    rows = []
    for row in range(size):
        y = row + 0.5 - middle
        # Pixels differ near the circles and the gaps only; between those places the row is one colour.
        busy: list[tuple[int, int, Point | None]] = []

        def near(x: float, reach: float, ray: Point | None = None, busy: list[tuple[int, int, Point | None]] = busy) -> None:
            # A flat ray meets the row far outside the picture: a place there may not make the row longer.
            busy.append((min(size, max(0, math.floor(middle + x - reach))), max(0, min(size, math.ceil(middle + x + reach))), ray))

        for circle in (radius, hole):
            if circle and abs(y) <= circle + 1:
                outer, inner = math.sqrt(max(0.0, (circle + 1) ** 2 - y * y)), math.sqrt(max(0.0, (circle - 1) ** 2 - y * y))
                for side in (-1, 1):
                    near(side * (outer + inner) / 2, (outer - inner) / 2 + 1)
        for right, down in rays:
            if y * down >= -(gap + 1):
                if abs(down) > 0.02:
                    near(y * right / down, (gap / 2 + 1) / abs(down) + 1, (right, down))
                elif abs(y) < gap + size * 0.02:
                    near(0, middle, (right, down))
        line, spot = [], 0
        places: list[tuple[int, int, list[Point]]] = []  # what touches is one place, with the rays that cross it
        for first, last, ray in sorted(busy, key=lambda place: place[:2]):
            crossed = [ray] if ray else []
            if places and first <= places[-1][1]:
                before = places.pop()
                first, last, crossed = before[0], max(last, before[1]), before[2] + crossed
            places.append((first, last, crossed))
        for first, last, close in places:
            if first > spot:
                line.append(at((spot + first) / 2 - middle, y) * (first - spot))
            one = None if close or first >= last else shade((first + last) / 2 - middle, y)
            line += [at(column + 0.5 - middle, y, close, one) for column in range(first, last)]
            spot = last
        if spot < size:
            line.append(at((spot + size) / 2 - middle, y) * (size - spot))
        rows.append(b"".join(line))
    return paint.png(size, size, rows)


HAZE = 1  # opacity of 255 for the empty part of a ragged picture. Tk lists all the clear stretches of a picture, which takes
# most of a second for the area under a noisy line. Nobody sees one part in 255, and then there are none.


def _blank(width: int, height: int, colour: RGB, haze: int = 0) -> bytearray:
    """Clear pixels that already have their colour: only the opacity is left to set."""
    return bytearray(bytes((*colour, haze)) * (width * height))


def _finish(width: int, height: int, pixels: bytearray) -> bytes:
    stride = width * 4
    return paint.png(width, height, [bytes(pixels[row * stride:(row + 1) * stride]) for row in range(height)])


def ribbon_png(width: int, height: int, runs: Sequence[Sequence[tuple[float, float, float]]], colour: RGB, opacity: float, haze: int = 0) -> bytes:
    """The space between two edges, given as runs of ``(x, upper, lower)``. It is filled column by column."""
    pixels, stride = _blank(width, height, colour, haze), width * 4
    for run in runs:
        at = 0
        for column in range(max(0, math.ceil(run[0][0] - 0.5)), min(width, math.floor(run[-1][0] + 0.5))):
            x = column + 0.5
            while at < len(run) - 2 and run[at + 1][0] < x:
                at += 1
            (x1, high1, low1), (x2, high2, low2) = run[at], run[min(at + 1, len(run) - 1)]
            part = min(1.0, max(0.0, (x - x1) / (x2 - x1))) if x2 > x1 else 0.0
            upper, lower = max(0.0, high1 + (high2 - high1) * part), min(float(height), low1 + (low2 - low1) * part)
            if lower - upper < 0.02:
                continue
            first, last = math.floor(upper), min(height, math.ceil(lower))
            column_alpha = bytearray([round(255 * opacity)]) * (last - first)
            column_alpha[0] = round(255 * opacity * (min(first + 1, lower) - upper))
            if last - first > 1:
                column_alpha[-1] = round(255 * opacity * (lower - (last - 1)))
            begin = first * stride + column * 4 + 3
            pixels[begin:begin + stride * (last - first - 1) + 1:stride] = column_alpha
    return _finish(width, height, pixels)


def shape_png(width: int, height: int, points: Sequence[Point], colour: RGB, opacity: float, haze: int = 0) -> bytes:
    """A filled polygon. Its edge is not smooth: a line is drawn over it."""
    pixels, stride, alpha = _blank(width, height, colour, haze), width * 4, round(255 * opacity)
    edges = [(a, b) for a, b in zip(points, [*points[1:], points[0]]) if a[1] != b[1]]
    for row in range(height):
        y = row + 0.5
        cross = sorted(a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1]) for a, b in edges if (a[1] <= y) != (b[1] <= y))
        for left, right in zip(cross[::2], cross[1::2]):
            first, last = max(0, round(left)), min(width, round(right))
            if last > first:
                begin = row * stride + first * 4 + 3
                pixels[begin:begin + (last - first - 1) * 4 + 1:4] = bytes([alpha]) * (last - first)
    return _finish(width, height, pixels)


STEADY = ("grid", "axis", "overview")  # often the same after a zoom or new data: what is there already stays, also for a quick drawing
CROWD = bytes([0, 110, 175, 255] + [255] * 252)  # opacity where there are no, few, several and many points


def cloud_png(width: int, height: int, places: Sequence[tuple[int, int]], colour: RGB, reach: int = 1, haze: int = 0) -> bytes:
    """Very many points: dots of ``2 * reach + 1`` pixels that are more solid where more of them lie on each other."""
    count = bytearray(width * height)
    for x, y in places:
        if 0 <= x < width and 0 <= y < height:
            at = y * width + x
            if count[at] < 255:
                count[at] += 1
    # Rows as whole numbers with a byte for each pixel: a shift by a byte moves the row sideways, so dots grow without a loop.
    masks = [bytes(count).translate(bytes([number >= least for number in range(256)])) for least in (1, 3, 8)]
    level = bytearray(width * height)
    full = (1 << (8 * width)) - 1
    for mask in masks:
        rows = [int.from_bytes(mask[row * width:(row + 1) * width], "little") for row in range(height)]
        wide = []
        for value in rows:
            grown = value
            for step in range(1, reach + 1):
                grown |= (value << (8 * step)) | (value >> (8 * step))
            wide.append(grown & full)
        for row in range(height):
            grown = 0
            for near in range(max(0, row - reach), min(height, row + reach + 1)):
                grown |= wide[near]
            begin = row * width
            total = int.from_bytes(level[begin:begin + width], "little") + grown
            level[begin:begin + width] = total.to_bytes(width, "little")
    pixels = _blank(width, height, colour)
    pixels[3::4] = bytes(level).translate(bytes([haze]) + CROWD[1:])
    return _finish(width, height, pixels)


def cells_png(width: int, height: int, across: Sequence[int], down: Sequence[int], colours: Sequence[Sequence[RGB | None]]) -> bytes:
    """A picture of coloured cells. ``across`` gives the column of cells for each pixel of a row, ``down`` the row for each
    line of pixels; a cell without a colour is clear."""
    lines: dict[int, bytes] = {}
    for row in set(down):
        parts = [bytes((*colour, 255)) if colour is not None else paint.CLEAR for colour in colours[row]]
        lines[row] = b"".join([parts[column] for column in across])
    return paint.png(width, height, [lines[row] for row in down])


# -- on the canvas -------------------------------------------------------------------------


class Painter:
    """Draws layers and remembers them, so that the next drawing leaves alone what stayed the same."""

    SMOOTH_LENGTH = 8000  # all lines together, in design pixels: longer ones take too long to smooth and are too dense to show it

    def __init__(self, canvas: tk.Canvas) -> None:
        self.canvas = canvas
        self.redrawn: list[str] = []  # the layers the last call drew
        self._shown: dict[str, tuple[bool, list[Any]]] = {}
        self._pictures: dict[str, dict[Any, tk.PhotoImage]] = {}  # Tk blanks an image nobody holds
        self._before: dict[Any, tk.PhotoImage] = {}
        self._layer = ""

    def forget(self) -> None:
        """What was drawn is gone from the canvas: the next ``show`` draws every layer, with the pictures it still holds."""
        self._shown.clear()

    def show(self, layers: dict[str, list[Any]], quick: bool) -> None:
        self.redrawn = []
        for name in LAYERS:
            parts = layers.get(name, [])
            rough = quick and any(isinstance(part, (Path, Fade, Ribbon, Shape, Wheel, Picture)) or getattr(part, "minor", False)
                                  or getattr(part, "ends", "") not in ("", "all") for part in parts)
            before, old = self._shown.get(name, (False, []))
            if old == parts and (before == rough or (not before and name in STEADY)):
                continue
            self._draw(name, parts, rough)
        if self.redrawn:
            self._arrange()

    def layer(self, name: str, parts: list[Any]) -> None:
        """Draw one layer again and leave the others alone: what follows the pointer and the focus."""
        if self._shown.get(name, (False, []))[1] != parts:
            self._draw(name, parts, False)
            self._arrange()

    def _arrange(self) -> None:
        for name in LAYERS:
            self.canvas.tag_raise(f"layer:{name}")

    def _draw(self, name: str, parts: list[Any], quick: bool) -> None:
        self.canvas.delete(f"layer:{name}")
        self._layer, self._before, self._pictures[name] = name, self._pictures.get(name, {}), {}
        self.redrawn.append(name)
        at = 0
        while at < len(parts):
            part = parts[at]
            if isinstance(part, Path):  # lines that follow each other share one picture
                end = at
                while end < len(parts) and isinstance(parts[end], Path):
                    end += 1
                self._paths(parts[at:end], quick)
                at = end
                continue
            getattr(self, f"_{type(part).__name__.lower()}")(part, quick)
            at += 1
        self._shown[name] = quick, list(parts)
        self._before = {}

    def _tags(self, tag: str) -> tuple[str, ...]:
        return (f"layer:{self._layer}", tag) if tag else (f"layer:{self._layer}",)

    def _stamp(self, key: Any, build: Callable[[], tk.PhotoImage], x: float, y: float, tag: str) -> None:
        """Put a picture on the canvas; one that the layer had before with the same ``key`` is used again."""
        held = self._pictures[self._layer]
        held[key] = held.get(key) or self._before.get(key) or build()
        self.canvas.create_image(round(x), round(y), image=held[key], anchor="nw", tags=self._tags(tag))

    def _photo(self, data: bytes) -> tk.PhotoImage:
        return tk.PhotoImage(master=self.canvas, data=data, format="png")

    def _text(self, part: Text, _quick: bool) -> None:
        font = look.font(self.canvas, factor=part.factor, weight=part.weight)
        self.canvas.create_text(part.x, part.y, text=part.text, fill=part.fill, anchor=part.anchor, font=font, angle=part.angle,
                                tags=self._tags(part.tag))

    def _rule(self, part: Rule, _quick: bool) -> None:
        dash = {"dash": (6, 4)} if part.dash else {}
        self.canvas.create_line(round(part.x0), round(part.y0), round(part.x1), round(part.y1), fill=part.fill, width=part.width,
                                tags=self._tags(part.tag), **dash)  # type: ignore[arg-type]

    def _block(self, part: Block, quick: bool) -> None:
        canvas, tags = self.canvas, self._tags(part.tag)
        x0, y0, x1, y1 = part.x0, part.y0, part.x1, part.y1
        wide, high = x1 - x0, y1 - y0
        if part.border and not part.ends:
            canvas.create_rectangle(x0, y0, x1 - 1, y1 - 1, fill=part.fill, outline=part.border, tags=tags)
            return
        if part.ends == "all":
            self._stamp((part.fill, part.border, wide, high, part.radius, part.thick, part.relief),
                        lambda: paint.box(canvas, wide, high, part.radius, part.fill, part.border, look.px(canvas, 1) * part.thick, relief=part.relief),
                        x0, y0, part.tag)
            return
        length = high if part.ends in ("top", "bottom") else wide
        if quick or not part.ends or wide < 4 or high < 4 or length < 3:
            canvas.create_rectangle(x0, y0, x1, y1, fill=part.fill, outline="", tags=tags)
            return
        # The end is a small picture and the rest a plain rectangle, so the length costs nothing.
        end = min(length, math.ceil(part.radius) + 1)
        upright = part.ends in ("top", "bottom")
        size = (wide, end) if upright else (end, high)
        at = {"top": (x0, y0), "bottom": (x0, y1 - end), "left": (x0, y0), "right": (x1 - end, y0)}[part.ends]
        self._stamp(("cap", part.fill, size, part.ends), lambda: paint.box(canvas, *size, part.radius, part.fill, corners=part.ends), *at, part.tag)
        if length > end:
            rest = {"top": (x0, y0 + end, x1, y1), "bottom": (x0, y0, x1, y1 - end), "left": (x0 + end, y0, x1, y1), "right": (x0, y0, x1 - end, y1)}
            canvas.create_rectangle(*rest[part.ends], fill=part.fill, outline="", tags=tags)

    def _paths(self, parts: Sequence[Path], quick: bool) -> None:
        lines = [((*part.points, part.points[0]) if part.closed else part.points, part.width, part.colour) for part in parts]
        length = sum(math.dist(a, b) for points, _width, _colour in lines for a, b in zip(points, points[1:]))
        if quick or length > look.px(self.canvas, self.SMOOTH_LENGTH):
            for (points, width, colour), part in zip(lines, parts):
                if len(points) > 1:
                    self.canvas.create_line(*[place for point in points for place in point], fill=colour, width=width, joinstyle="round",
                                            tags=self._tags(part.tag))
            return
        room = math.ceil(max(width for _points, width, _colour in lines)) + 1
        left, top, wide, high = _frame([point for points, _width, _colour in lines for point in points], room)
        inside = [(tuple((round(x - left, 1), round(y - top, 1)) for x, y in points), width, colour) for points, width, colour in lines]
        self._stamp(("lines", wide, high, tuple(inside)), lambda: self._photo(paint.strokes_png(self.canvas, wide, high, inside)), left, top, parts[0].tag)

    def _fade(self, part: Fade, quick: bool) -> None:
        if quick:
            return
        points = [point for run in part.runs for point in run]
        left, top, wide, high = _frame([*points, (points[0][0], part.base)], 1)
        runs = tuple(tuple((round(x - left, 1), round(y - top, 1)) for x, y in run) for run in part.runs)
        base = round(part.base - top, 1)
        self._stamp(("fade", wide, high, runs, base, part.colour, part.opacity), lambda: self._photo(
            area_png(wide, high, runs, base, paint.rgb(self.canvas, part.colour), part.opacity, HAZE)), left, top, part.tag)

    def _ribbon(self, part: Ribbon, quick: bool) -> None:
        if quick:
            solid = look.blend(self.canvas, str(self.canvas.cget("background")), part.colour, part.opacity)
            for run in part.runs:
                edge = [(x, upper) for x, upper, _lower in run] + [(x, lower) for x, _upper, lower in reversed(run)]
                self.canvas.create_polygon(*[place for point in edge for place in point], fill=solid, outline="", tags=self._tags(part.tag))
            return
        left, top, wide, high = _frame([(x, y) for run in part.runs for x, upper, lower in run for y in (upper, lower)], 0)
        runs = tuple(tuple((round(x - left, 1), round(upper - top, 1), round(lower - top, 1)) for x, upper, lower in run) for run in part.runs)
        self._stamp(("ribbon", wide, high, runs, part.colour, part.opacity), lambda: self._photo(
            ribbon_png(wide, high, runs, paint.rgb(self.canvas, part.colour), part.opacity, HAZE)), left, top, part.tag)

    def _shape(self, part: Shape, quick: bool) -> None:
        if quick:
            return
        left, top, wide, high = _frame(part.points, 0)
        points = tuple((round(x - left, 1), round(y - top, 1)) for x, y in part.points)
        self._stamp(("shape", points, part.colour, part.opacity), lambda: self._photo(
            shape_png(wide, high, points, paint.rgb(self.canvas, part.colour), part.opacity, HAZE)), left, top, part.tag)

    def _disc(self, part: Disc, quick: bool) -> None:
        if quick and part.minor:
            return
        self._stamp((part.size, part.fill, part.rim, part.rim_width), lambda: paint.disc(self.canvas, part.size, part.fill, part.rim, part.rim_width),
                    part.x - part.size / 2, part.y - part.size / 2, part.tag)

    def _wheel(self, part: Wheel, quick: bool) -> None:
        canvas, left, top, size = self.canvas, part.left, part.top, part.size
        if not quick:
            wedges = [(math.radians(first), math.radians(last), paint.rgb(canvas, colour)) for first, last, colour in part.wedges]
            self._stamp((size, part.hole, part.wedges), lambda: self._photo(wheel_png(size, part.hole, wedges, part.gap)), left, top, part.tag)
            return
        for first, last, colour in part.wedges:
            if last - first >= 359.99:
                canvas.create_oval(left, top, left + size, top + size, fill=colour, outline=colour, tags=self._tags("wedge"))
            else:
                canvas.create_arc(left, top, left + size, top + size, start=90 - first, extent=first - last, fill=colour, outline=part.back,
                                  width=part.gap, style="pieslice", tags=self._tags("wedge"))
        if part.hole:
            x, y = left + size / 2, top + size / 2
            canvas.create_oval(x - part.hole, y - part.hole, x + part.hole, y + part.hole, fill=part.back, outline=part.back, tags=self._tags("wedge"))

    def _picture(self, part: Picture, quick: bool) -> None:
        if quick:
            for piece in part.quick():
                getattr(self, f"_{type(piece).__name__.lower()}")(piece, True)
            return
        self._stamp(part.key, lambda: self._photo(part.build()), part.x, part.y, part.tag)


def _frame(points: Sequence[Point], room: int) -> tuple[int, int, int, int]:
    """The left, top, width and height in whole pixels of what holds the points with ``room`` around them."""
    left, top = math.floor(min(x for x, _y in points)) - room, math.floor(min(y for _x, y in points)) - room
    return left, top, max(1, math.ceil(max(x for x, _y in points)) + room - left), max(1, math.ceil(max(y for _x, y in points)) + room - top)


__all__ = ["Painter", "area_png", "cells_png", "cloud_png", "ribbon_png", "shape_png", "wheel_png"]
