"""SvgView: shows an SVG drawing, rendered here with smooth edges. Standard library only.

Drawn: ``svg`` with viewBox and preserveAspectRatio, ``g``, ``a``, ``path`` (every command), ``rect`` with round
corners, ``circle``, ``ellipse``, ``line``, ``polyline``, ``polygon``, ``text`` with ``tspan``, ``use``, ``defs``,
``symbol``, linear and radial gradients, transforms, fill and stroke (width, caps, joins, mitre limit, dashes),
opacity, both fill rules, ``style`` attributes and ``<style>`` rules for tags, classes and ids.

What a file asks for and is not drawn is named in ``unsupported``; nothing is left out without being named.
Nothing outside the file is ever fetched, and a file that declares entities is refused.

Shapes are rasterised into pictures; text is written by Tk between them, so it keeps the order of the file.
Text is placed with the fonts of the system, can be turned but not sheared, and takes one colour.
"""

from __future__ import annotations

import colorsys
import math
import os
import re
import time
import tkinter as tk
import tkinter.font as tkfont
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from xml.parsers import expat

from . import ctl, look, paint

MAX_BYTES = 5 * 1024 * 1024
MAX_ELEMENTS = 20_000  # in the file, and drawn (a ``use`` draws its target again)
MAX_DEPTH = 64  # of elements inside elements, ``use`` targets counted
MAX_SEGMENTS = 400_000  # straight pieces the curves of one drawing are cut into
MAX_WORK = 2_000_000  # runs of pixels painted, and pixels crossed by edges
MAX_GRADIENT_PIXELS = 4_000_000
MAX_SIDE = 2048  # of the drawn picture, in pixels
MAX_CSS = 200_000  # characters of <style> text
MAX_RULES = 2000
MAX_STOPS = 256  # of one gradient
MAX_SECONDS = 2.0  # of drawing: it runs on the thread of the window
MAX_LAYER_PIXELS = 16_000_000  # of all pictures between texts together, four bytes each
SVG_SPACE = "http://www.w3.org/2000/svg"

Matrix = tuple[float, float, float, float, float, float]  # x' = a x + c y + e, y' = b x + d y + f
Point = tuple[float, float]
Path = list[tuple[list[Point], bool]]  # subpaths and whether each is closed
RGBA = tuple[int, int, int, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

_NAMED = (
    "aliceblue:f0f8ff antiquewhite:faebd7 aqua:00ffff aquamarine:7fffd4 azure:f0ffff beige:f5f5dc bisque:ffe4c4 black:000000 "
    "blanchedalmond:ffebcd blue:0000ff blueviolet:8a2be2 brown:a52a2a burlywood:deb887 cadetblue:5f9ea0 chartreuse:7fff00 "
    "chocolate:d2691e coral:ff7f50 cornflowerblue:6495ed cornsilk:fff8dc crimson:dc143c cyan:00ffff darkblue:00008b "
    "darkcyan:008b8b darkgoldenrod:b8860b darkgray:a9a9a9 darkgreen:006400 darkgrey:a9a9a9 darkkhaki:bdb76b "
    "darkmagenta:8b008b darkolivegreen:556b2f darkorange:ff8c00 darkorchid:9932cc darkred:8b0000 darksalmon:e9967a "
    "darkseagreen:8fbc8f darkslateblue:483d8b darkslategray:2f4f4f darkslategrey:2f4f4f darkturquoise:00ced1 "
    "darkviolet:9400d3 deeppink:ff1493 deepskyblue:00bfff dimgray:696969 dimgrey:696969 dodgerblue:1e90ff firebrick:b22222 "
    "floralwhite:fffaf0 forestgreen:228b22 fuchsia:ff00ff gainsboro:dcdcdc ghostwhite:f8f8ff gold:ffd700 goldenrod:daa520 "
    "gray:808080 green:008000 greenyellow:adff2f grey:808080 honeydew:f0fff0 hotpink:ff69b4 indianred:cd5c5c indigo:4b0082 "
    "ivory:fffff0 khaki:f0e68c lavender:e6e6fa lavenderblush:fff0f5 lawngreen:7cfc00 lemonchiffon:fffacd lightblue:add8e6 "
    "lightcoral:f08080 lightcyan:e0ffff lightgoldenrodyellow:fafad2 lightgray:d3d3d3 lightgreen:90ee90 lightgrey:d3d3d3 "
    "lightpink:ffb6c1 lightsalmon:ffa07a lightseagreen:20b2aa lightskyblue:87cefa lightslategray:778899 lightslategrey:778899 "
    "lightsteelblue:b0c4de lightyellow:ffffe0 lime:00ff00 limegreen:32cd32 linen:faf0e6 magenta:ff00ff maroon:800000 "
    "mediumaquamarine:66cdaa mediumblue:0000cd mediumorchid:ba55d3 mediumpurple:9370db mediumseagreen:3cb371 "
    "mediumslateblue:7b68ee mediumspringgreen:00fa9a mediumturquoise:48d1cc mediumvioletred:c71585 midnightblue:191970 "
    "mintcream:f5fffa mistyrose:ffe4e1 moccasin:ffe4b5 navajowhite:ffdead navy:000080 oldlace:fdf5e6 olive:808000 "
    "olivedrab:6b8e23 orange:ffa500 orangered:ff4500 orchid:da70d6 palegoldenrod:eee8aa palegreen:98fb98 paleturquoise:afeeee "
    "palevioletred:db7093 papayawhip:ffefd5 peachpuff:ffdab9 peru:cd853f pink:ffc0cb plum:dda0dd powderblue:b0e0e6 "
    "purple:800080 rebeccapurple:663399 red:ff0000 rosybrown:bc8f8f royalblue:4169e1 saddlebrown:8b4513 salmon:fa8072 "
    "sandybrown:f4a460 seagreen:2e8b57 seashell:fff5ee sienna:a0522d silver:c0c0c0 skyblue:87ceeb slateblue:6a5acd "
    "slategray:708090 slategrey:708090 snow:fffafa springgreen:00ff7f steelblue:4682b4 tan:d2b48c teal:008080 thistle:d8bfd8 "
    "tomato:ff6347 turquoise:40e0d0 violet:ee82ee wheat:f5deb3 white:ffffff whitesmoke:f5f5f5 yellow:ffff00 "
    "yellowgreen:9acd32 "
)
NAMED = {name: value for name, _sep, value in (part.partition(":") for part in _NAMED.split())}


class SvgError(ValueError):
    """A drawing that cannot be read; the message is meant for the person using the program."""


class _Stop(Exception):
    """A limit on the work of drawing was reached."""


def _in_time(deadline: float) -> None:
    if time.monotonic() >= deadline:
        raise _Stop("drawing takes too long")


# -- reading the file ----------------------------------------------------------------------------------------------


def parse(data: bytes) -> ElementTree.Element:
    """The root element of an SVG document, with limits on size, number and depth, and no entity declarations."""
    if len(data) > MAX_BYTES:
        raise SvgError(f"the drawing is larger than {MAX_BYTES // 1024 // 1024} MB")
    builder = ElementTree.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator="}")
    depth = count = 0

    def name(found: str) -> str:
        return "{" + found if "}" in found else found

    def start(tag: str, attributes: dict[str, str]) -> None:
        nonlocal depth, count
        depth, count = depth + 1, count + 1
        if depth > MAX_DEPTH:
            raise SvgError(f"the drawing is nested more than {MAX_DEPTH} deep")
        if count > MAX_ELEMENTS:
            raise SvgError(f"the drawing has more than {MAX_ELEMENTS} elements")
        builder.start(name(tag), {name(key): value for key, value in attributes.items()})

    def end(tag: str) -> None:
        nonlocal depth
        depth -= 1
        builder.end(name(tag))

    def entity(*_declaration: Any) -> None:
        raise SvgError("the drawing declares XML entities, which are refused")

    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler = builder.data
    parser.EntityDeclHandler = entity
    try:
        parser.Parse(data, True)
    except expat.ExpatError as error:
        raise SvgError(f"the drawing is not well-formed XML: {error}") from None
    except (LookupError, UnicodeError) as error:
        raise SvgError(f"the drawing is in an encoding that cannot be read: {error}") from None
    root = builder.close()
    if root.tag not in ("svg", "{" + SVG_SPACE + "}svg"):
        raise SvgError("this is XML, but not an SVG drawing")
    return root


def _local(tag: str) -> str:
    """The name of an SVG element; "" for one of another vocabulary."""
    if tag.startswith("{"):
        space, _sep, name = tag[1:].partition("}")
        return name if space == SVG_SPACE else ""
    return tag


def _href(element: ElementTree.Element) -> str:
    return element.get("href", element.get("{http://www.w3.org/1999/xlink}href", "")).strip()


# -- numbers, lengths, colours, transforms -------------------------------------------------------------------------

_NUMBER = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")
_UNITS = {"": 1.0, "px": 1.0, "pt": 4 / 3, "pc": 16.0, "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96.0, "q": 96 / 101.6}


def _finite(value: float) -> float:
    if not -1e9 < value < 1e9:  # also refuses nan and infinity
        raise ValueError("number out of range")
    return value


def numbers(text: str) -> list[float]:
    """The numbers of a list separated by commas or spaces; ValueError for anything else in it."""
    found = [_finite(float(match)) for match in _NUMBER.findall(text)]
    if _NUMBER.sub("", text).strip(" \t\r\n,"):
        raise ValueError(f"not a list of numbers: {text[:40]!r}")
    return found


def length(text: str, whole: float, font_size: float = 16.0) -> float:
    """A length with a unit; ``%`` is of ``whole``. ValueError when it is none."""
    text = text.strip().lower()
    match = _NUMBER.match(text)
    if not match:
        raise ValueError(f"not a length: {text[:40]!r}")
    value, unit = float(match.group()), text[match.end():]
    if unit == "%":
        return _finite(value * whole / 100)
    if unit in ("em", "rem"):
        return _finite(value * (font_size if unit == "em" else 16))
    if unit == "ex":
        return _finite(value * font_size / 2)
    if unit not in _UNITS:
        raise ValueError(f"unknown unit: {unit[:10]!r}")
    return _finite(value * _UNITS[unit])


def colour(text: str) -> RGBA:
    """A CSS colour as red, green, blue (0 to 255) and opacity; ValueError when it is none."""
    text = text.strip().lower()
    if text == "transparent":
        return 0, 0, 0, 0.0
    text = "#" + NAMED[text] if text in NAMED else text
    if re.fullmatch(r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})", text):
        digits = text[1:]
        if len(digits) < 5:
            digits = "".join(digit * 2 for digit in digits)
        return int(digits[:2], 16), int(digits[2:4], 16), int(digits[4:6], 16), int(digits[6:] or "ff", 16) / 255
    match = re.fullmatch(r"(rgb|hsl)a?\(([^()]*)\)", text)
    if match:
        parts = [part for part in re.split(r"[\s,/]+", match.group(2).strip()) if part]
        if len(parts) in (3, 4):
            alpha = 1.0
            if len(parts) == 4:
                alpha = min(1.0, max(0.0, length(parts[3], 1.0)))
            if match.group(1) == "rgb":
                red, green, blue = (min(255, max(0, round(length(part, 255)))) for part in parts[:3])
                return red, green, blue, alpha
            hue = length(parts[0].removesuffix("deg"), 360) / 360
            saturation, light = (min(1.0, max(0.0, length(part, 1.0))) for part in parts[1:3])
            red, green, blue = (round(255 * part) for part in colorsys.hls_to_rgb(hue % 1, light, saturation))
            return red, green, blue, alpha
    raise ValueError(f"not a colour: {text[:40]!r}")


def multiply(outer: Matrix, inner: Matrix) -> Matrix:
    a, b, c, d, e, f = outer
    g, h, i, j, k, m = inner
    return a * g + c * h, b * g + d * h, a * i + c * j, b * i + d * j, a * k + c * m + e, b * k + d * m + f


def apply(matrix: Matrix, point: Point) -> Point:
    a, b, c, d, e, f = matrix
    return a * point[0] + c * point[1] + e, b * point[0] + d * point[1] + f


def invert(matrix: Matrix) -> Matrix | None:
    a, b, c, d, e, f = matrix
    det = a * d - b * c
    if abs(det) < 1e-12:
        return None
    return d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det


def stretch(matrix: Matrix) -> float:
    """The most a length grows under ``matrix``."""
    a, b, c, d = matrix[:4]
    total, det = a * a + b * b + c * c + d * d, a * d - b * c
    return math.sqrt((total + math.sqrt(max(0.0, total * total - 4 * det * det))) / 2)


def transform(text: str) -> Matrix:
    """The matrix of a ``transform`` attribute; ValueError when it is not one."""
    result = IDENTITY
    # a name is only looked for where one begins, and separators are left over: both keep this a single pass
    step_pattern = re.compile(r"(?<![a-zA-Z])([a-zA-Z]+)\s*\(([^()]*)\)")
    for match in step_pattern.finditer(text):
        kind, values = match.group(1), numbers(match.group(2))
        count = len(values)
        if kind == "matrix" and count == 6:
            step: Matrix = (values[0], values[1], values[2], values[3], values[4], values[5])
        elif kind == "translate" and count in (1, 2):
            step = (1, 0, 0, 1, values[0], values[1] if count == 2 else 0)
        elif kind == "scale" and count in (1, 2):
            step = (values[0], 0, 0, values[-1], 0, 0)
        elif kind == "rotate" and count in (1, 3):
            cos, sin = math.cos(math.radians(values[0])), math.sin(math.radians(values[0]))
            x, y = values[1:] if count == 3 else (0, 0)
            step = (cos, sin, -sin, cos, x - cos * x + sin * y, y - sin * x - cos * y)
        elif kind in ("skewX", "skewY") and count == 1:
            slope = math.tan(math.radians(values[0]))
            step = (1, 0, slope, 1, 0, 0) if kind == "skewX" else (1, slope, 0, 1, 0, 0)
        else:
            raise ValueError(f"unknown transform: {match.group()[:40]!r}")
        result = multiply(result, step)
    if step_pattern.sub("", text).strip(" \t\r\n,"):
        raise ValueError(f"unknown transform: {text[:40]!r}")
    return result


def view_box(box: tuple[float, float, float, float], width: float, height: float, keep: str) -> Matrix:
    """The matrix that puts ``box`` into a viewport of ``width`` by ``height`` as ``preserveAspectRatio`` says."""
    x, y, wide, tall = box
    sx, sy = width / wide, height / tall
    parts = [part for part in keep.split() if part != "defer"] or ["xMidYMid"]
    if parts[0] != "none":
        sx = sy = max(sx, sy) if parts[-1] == "slice" else min(sx, sy)
    share = {"Min": 0.0, "Mid": 0.5, "Max": 1.0}
    match = re.fullmatch(r"x(Min|Mid|Max)Y(Min|Mid|Max)", parts[0])
    across, down = (share[match.group(1)], share[match.group(2)]) if match else (0.5, 0.5)
    return sx, 0, 0, sy, (width - wide * sx) * across - x * sx, (height - tall * sy) * down - y * sy


# -- paths ---------------------------------------------------------------------------------------------------------


class Builder:
    """Collects subpaths, cutting curves into straight pieces no further than ``tolerance`` from them."""

    def __init__(self, tolerance: float, budget: list[int]) -> None:
        self.tolerance = max(tolerance, 1e-9)
        self.budget = budget  # straight pieces left, shared by the whole drawing
        self.done: Path = []
        self.points: list[Point] = []
        self.at: Point = (0.0, 0.0)
        self.start: Point = (0.0, 0.0)

    def _spend(self, count: int) -> None:
        self.budget[0] -= count
        if self.budget[0] < 0:
            raise _Stop("too many curves and line pieces")

    def _end(self, closed: bool) -> None:
        if self.points:
            self.done.append((self.points, closed))
        self.points = []

    def move(self, point: Point) -> None:
        self._end(False)
        self._spend(1)
        self.at = self.start = point
        self.points = [point]

    def line(self, point: Point) -> None:
        if not self.points:
            self.points = [self.at]
        self._spend(1)
        self.points.append(point)
        self.at = point

    def close(self) -> None:
        self._spend(1)
        self._end(True)
        self.at = self.start

    def cubic(self, one: Point, two: Point, end: Point) -> None:
        start = self.at
        bend = max(math.hypot(start[0] - 2 * one[0] + two[0], start[1] - 2 * one[1] + two[1]),
                   math.hypot(one[0] - 2 * two[0] + end[0], one[1] - 2 * two[1] + end[1]))
        count = max(1, min(500, math.ceil(math.sqrt(0.75 * bend / self.tolerance))))
        for step in range(1, count + 1):
            t = step / count
            u = 1 - t
            a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
            self.line((a * start[0] + b * one[0] + c * two[0] + d * end[0], a * start[1] + b * one[1] + c * two[1] + d * end[1]))

    def quadratic(self, one: Point, end: Point) -> None:
        start = self.at
        self.cubic((start[0] + 2 / 3 * (one[0] - start[0]), start[1] + 2 / 3 * (one[1] - start[1])),
                   (end[0] + 2 / 3 * (one[0] - end[0]), end[1] + 2 / 3 * (one[1] - end[1])), end)

    def turn(self, cx: float, cy: float, rx: float, ry: float, tilt: float, start: float, sweep: float) -> None:
        """Along an ellipse from the angle ``start`` through ``sweep`` (radians)."""
        radius = max(rx, ry)
        step = 2 * math.acos(max(-1.0, 1 - self.tolerance / radius)) if radius > 0 else math.pi
        count = max(1, min(1000, math.ceil(abs(sweep) / max(step, 1e-3))))
        cos, sin = math.cos(tilt), math.sin(tilt)
        for number in range(1, count + 1):
            angle = start + sweep * number / count
            x, y = rx * math.cos(angle), ry * math.sin(angle)
            self.line((cx + cos * x - sin * y, cy + sin * x + cos * y))

    def arc(self, rx: float, ry: float, degrees: float, large: bool, positive: bool, end: Point) -> None:
        """The elliptical arc of the path command A (conversion to centre form, as the SVG specification gives it)."""
        x1, y1 = self.at
        rx, ry = abs(rx), abs(ry)
        if (x1, y1) == end:
            return
        if rx < 1e-9 or ry < 1e-9:  # too small to divide by, and too small to see
            self.line(end)
            return
        tilt = math.radians(degrees % 360)
        cos, sin = math.cos(tilt), math.sin(tilt)
        dx, dy = (x1 - end[0]) / 2, (y1 - end[1]) / 2
        x, y = cos * dx + sin * dy, -sin * dx + cos * dy
        grow = (x / rx) ** 2 + (y / ry) ** 2
        if grow > 1:
            rx, ry = rx * math.sqrt(grow), ry * math.sqrt(grow)
        bottom = (rx * y) ** 2 + (ry * x) ** 2
        factor = math.sqrt(max(0.0, ((rx * ry) ** 2 - bottom) / bottom)) if bottom else 0.0
        if large == positive:
            factor = -factor
        px, py = factor * rx * y / ry, -factor * ry * x / rx
        cx, cy = cos * px - sin * py + (x1 + end[0]) / 2, sin * px + cos * py + (y1 + end[1]) / 2
        start = math.atan2((y - py) / ry, (x - px) / rx)
        sweep = math.atan2((-y - py) / ry, (-x - px) / rx) - start
        if positive and sweep < 0:
            sweep += 2 * math.pi
        elif not positive and sweep > 0:
            sweep -= 2 * math.pi
        self.turn(cx, cy, rx, ry, tilt, start, sweep)
        self.points[-1] = self.at = end

    def finish(self) -> Path:
        self._end(False)
        return self.done


_COMMAND = re.compile(r"[\s,]*([MmZzLlHhVvCcSsQqTtAa])")
_ARGUMENT = re.compile(r"[\s,]*(" + _NUMBER.pattern + ")")
_FLAG = re.compile(r"[\s,]*([01])")
_REST = re.compile(r"[\s,]*\Z")
_ARGUMENTS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def path(data: str, builder: Builder) -> bool:
    """Run the commands of a ``d`` attribute. False when it has an error; what comes before the error is drawn."""
    at, command, last, control = 0, "", "", (0.0, 0.0)
    while not _REST.match(data, at):
        found = _COMMAND.match(data, at)
        if found:
            command, at = found.group(1), found.end()
        elif not command or command in "Zz":
            return False
        elif command in "Mm":  # more pairs after a move are lines
            command = "l" if command == "m" else "L"
        if not last and command not in "Mm":
            return False
        kind = command.upper()
        values = []
        for number in range(_ARGUMENTS[kind]):
            value = (_FLAG if kind == "A" and number in (3, 4) else _ARGUMENT).match(data, at)
            if not value:
                return False
            try:
                values.append(_finite(float(value.group(1))))
            except ValueError:
                return False
            at = value.end()
        x, y = builder.at
        ox, oy = (x, y) if command.islower() else (0.0, 0.0)
        if kind == "Z":
            builder.close()
        elif kind == "M":
            builder.move((ox + values[0], oy + values[1]))
        elif kind == "L":
            builder.line((ox + values[0], oy + values[1]))
        elif kind == "H":
            builder.line((ox + values[0], y))
        elif kind == "V":
            builder.line((x, oy + values[0]))
        elif kind == "A":
            builder.arc(values[0], values[1], values[2], bool(values[3]), bool(values[4]), (ox + values[5], oy + values[6]))
        else:
            points = [(ox + values[i], oy + values[i + 1]) for i in range(0, len(values), 2)]
            if kind in "ST":  # the first control point mirrors the last one of the curve before
                family = "CS" if kind == "S" else "QT"
                points.insert(0, (2 * x - control[0], 2 * y - control[1]) if last and last in family else (x, y))
            control = points[-2]
            if kind in "CS":
                builder.cubic(points[0], points[1], points[2])
            else:
                builder.quadratic(points[0], points[1])
        last = kind
    return True


# -- strokes -------------------------------------------------------------------------------------------------------


def _oriented(points: list[Point]) -> list[Point]:
    """Every piece of a stroke turns the same way round, so that overlapping pieces add and none cancel."""
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))
    return points if area >= 0 else points[::-1]


def _fan(centre: Point, radius: float, start: float, sweep: float, tolerance: float) -> list[Point]:
    step = 2 * math.acos(max(-1.0, 1 - tolerance / radius))
    count = max(1, min(100, math.ceil(abs(sweep) / max(step, 0.05))))
    return [centre, *((centre[0] + radius * math.cos(start + sweep * i / count), centre[1] + radius * math.sin(start + sweep * i / count))
                      for i in range(count + 1))]


def dashed(subpaths: Path, pattern: list[float], offset: float, budget: list[int]) -> Path:
    """The dashes of ``subpaths``."""
    if len(pattern) % 2:
        pattern = pattern * 2
    total = sum(pattern)
    if total <= 0 or min(pattern) < 0:
        return subpaths
    out: Path = []
    for points, closed in subpaths:
        if closed:
            points = [*points, points[0]]
        index, left = 0, pattern[0]
        skip = offset % total
        while skip >= left:
            skip -= left
            index = (index + 1) % len(pattern)
            left = pattern[index]
        left -= skip
        piece = [points[0]] if index % 2 == 0 else []
        for a, b in zip(points, points[1:]):
            size, done = math.dist(a, b), 0.0
            while size - done > left:
                done += left
                budget[0] -= 1
                if budget[0] < 0:
                    raise _Stop("too many dashes")
                here = (a[0] + (b[0] - a[0]) * done / size, a[1] + (b[1] - a[1]) * done / size)
                if index % 2 == 0:
                    out.append(([*piece, here], False))
                    piece = []
                else:
                    piece = [here]
                index = (index + 1) % len(pattern)
                left = pattern[index]
            left -= size - done
            if index % 2 == 0:
                piece.append(b)
        if len(piece) > 1:
            out.append((piece, False))
    return out


def stroke(subpaths: Path, width: float, cap: str, join: str, limit: float, tolerance: float, budget: list[int]) -> list[list[Point]]:
    """The outline of a stroke as polygons to be filled together with the nonzero rule."""
    half = width / 2
    out: list[list[Point]] = []

    def add(points: list[Point]) -> None:
        budget[0] -= len(points)
        if budget[0] < 0:
            raise _Stop("too many curves and line pieces")
        out.append(_oriented(points))

    for raw, closed in subpaths:
        points = [raw[0]]
        points += [b for a, b in zip(raw, raw[1:]) if math.dist(a, b) > 1e-9]
        if closed and len(points) > 1 and math.dist(points[0], points[-1]) <= 1e-9:
            points.pop()
        if len(points) < 2:
            if (len(raw) > 1 or closed) and cap == "round":  # a line of no length is a dot
                add(_fan(points[0], half, 0, 2 * math.pi, tolerance)[1:])
            elif (len(raw) > 1 or closed) and cap == "square":
                x, y = points[0]
                add([(x - half, y - half), (x + half, y - half), (x + half, y + half), (x - half, y + half)])
            continue
        ends = [*points, points[0]] if closed else points
        ways = []
        for a, b in zip(ends, ends[1:]):
            size = math.dist(a, b)
            ways.append(((b[0] - a[0]) / size, (b[1] - a[1]) / size))
        for number, ((a, b), (ux, uy)) in enumerate(zip(zip(ends, ends[1:]), ways)):
            nx, ny = -uy * half, ux * half
            if cap == "square" and not closed:
                if number == 0:
                    a = (a[0] - ux * half, a[1] - uy * half)
                if number == len(ways) - 1:
                    b = (b[0] + ux * half, b[1] + uy * half)
            add([(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)])
        corners = range(len(ways)) if closed else range(1, len(ways))
        for number in corners:
            (ux, uy), (vx, vy), corner = ways[number - 1], ways[number], ends[number]
            cross, dot = ux * vy - uy * vx, ux * vx + uy * vy
            if abs(cross) < 1e-9 and dot > 0:
                continue
            side = -half if cross > 0 else half
            first = (corner[0] - uy * side, corner[1] + ux * side)
            second = (corner[0] - vy * side, corner[1] + vx * side)
            if join == "round":
                start = math.atan2(first[1] - corner[1], first[0] - corner[0])
                sweep = math.atan2(second[1] - corner[1], second[0] - corner[0]) - start
                sweep = (sweep + math.pi) % (2 * math.pi) - math.pi
                add(_fan(corner, half, start, sweep, tolerance))
            elif join != "bevel" and dot > -0.999999 and math.sqrt(2 / (1 + dot)) <= limit:
                reach = 1 / (1 + dot)
                tip = (corner[0] + (-uy - vy) * side * reach, corner[1] + (ux + vx) * side * reach)
                add([corner, first, tip, second])
            else:
                add([corner, first, second])
        if cap == "round" and not closed:
            for end, (ux, uy) in ((points[0], (-ways[0][0], -ways[0][1])), (points[-1], ways[-1])):
                add(_fan(end, half, math.atan2(uy, ux) - math.pi / 2, math.pi, tolerance))
    return out


# -- painting pixels ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Gradient:
    """A gradient ready to paint: ``at(x, y)`` gives the place along it of a pixel."""

    colours: list[RGBA]  # 256 steps along the gradient
    at: Callable[[float, float], float]
    spread: str


Paint = RGBA | Gradient


class Surface:
    """Pixels with premultiplied alpha, painted with polygons with exact coverage of partly covered pixels."""

    def __init__(self, width: int, height: int) -> None:
        self.width, self.height = width, height
        self.pixels = bytearray(width * height * 4)
        self.box: list[int] | None = None  # left, top, right, bottom of what has been painted
        self.work = MAX_WORK
        self.deadline = math.inf
        self.gradient_pixels = MAX_GRADIENT_PIXELS
        self._tables: dict[tuple[int, int], bytes] = {}

    def fill(self, polygons: list[list[Point]], paint_: Paint, opacity: float = 1.0, even_odd: bool = False) -> None:
        width, height = self.width, self.height
        rows: dict[int, dict[int, float]] = {}
        for points in polygons:
            for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
                if y0 == y1 or max(y0, y1) <= 0 or min(y0, y1) >= height:
                    continue
                cuts = [0.0, 1.0]  # split where the edge leaves the sides; outside it counts as running along the side
                if x0 != x1:
                    cuts += [t for t in (-x0 / (x1 - x0), (width - x0) / (x1 - x0)) if 0 < t < 1]
                    cuts.sort()
                for start, stop in zip(cuts, cuts[1:]):
                    self._edge(rows, min(width, max(0.0, x0 + (x1 - x0) * start)), y0 + (y1 - y0) * start,
                               min(width, max(0.0, x0 + (x1 - x0) * stop)), y0 + (y1 - y0) * stop)
        for row, cells in rows.items():
            total, before = 0.0, 0
            for column in sorted(cells):
                if column > before:
                    self._run(row, before, column, total, paint_, opacity, even_odd)
                total += cells[column]
                if column < width:
                    self._run(row, column, column + 1, total, paint_, opacity, even_odd)
                before = column + 1

    def _edge(self, rows: dict[int, dict[int, float]], x0: float, y0: float, x1: float, y1: float) -> None:
        """Add the signed area right of one edge, cell by cell."""
        if y0 == y1:
            return
        sign = 1.0
        if y0 > y1:
            x0, y0, x1, y1, sign = x1, y1, x0, y0, -1.0
        slope = (x1 - x0) / (y1 - y0)
        top, bottom = max(0.0, y0), min(float(self.height), y1)
        _in_time(self.deadline)
        self.work -= int(bottom - top + abs(x1 - x0)) // 2
        if self.work < 0:
            raise _Stop("too much to paint")
        row = int(top)
        while row < bottom:
            upper, lower = max(top, row), min(bottom, row + 1)
            xa, xb = x0 + slope * (upper - y0), x0 + slope * (lower - y0)
            if xa > xb:
                xa, xb = xb, xa
            rise = (lower - upper) * sign
            cells = rows.get(row)
            if cells is None:
                cells = rows[row] = {}
            first, last = int(xa), int(xb)
            if first == last:
                middle = (xa + xb) / 2 - first
                cells[first] = cells.get(first, 0.0) + rise * (1 - middle)
                cells[first + 1] = cells.get(first + 1, 0.0) + rise * middle
            else:
                per = rise / (xb - xa)
                for cell in range(first, last + 1):
                    left, right = max(xa, cell), min(xb, cell + 1)
                    if right > left:
                        part, middle = (right - left) * per, (left + right) / 2 - cell
                        cells[cell] = cells.get(cell, 0.0) + part * (1 - middle)
                        cells[cell + 1] = cells.get(cell + 1, 0.0) + part * middle
            row += 1

    def _run(self, row: int, start: int, stop: int, total: float, paint_: Paint, opacity: float, even_odd: bool) -> None:
        cover = abs(total)
        if even_odd:
            cover %= 2
            cover = 2 - cover if cover > 1 else cover
        elif cover > 1:
            cover = 1.0
        stop = min(stop, self.width)
        if cover < 0.002 or stop <= start:
            return
        _in_time(self.deadline)
        self.work -= 1 + (stop - start) // 256
        if self.work < 0:
            raise _Stop("too much to paint")
        box = self.box
        if box is None:
            self.box = [start, row, stop, row + 1]
        else:
            box[0], box[1], box[2], box[3] = min(box[0], start), min(box[1], row), max(box[2], stop), max(box[3], row + 1)
        pixels, base = self.pixels, row * self.width * 4
        if isinstance(paint_, Gradient):
            self.gradient_pixels -= stop - start
            if self.gradient_pixels < 0:
                raise _Stop("too many gradient pixels")
            colours, at, spread = paint_.colours, paint_.at, paint_.spread
            for column in range(start, stop):
                t = at(column + 0.5, row + 0.5)
                if spread == "repeat":
                    t %= 1.0
                elif spread == "reflect":
                    t %= 2.0
                    t = 2 - t if t > 1 else t
                red, green, blue, alpha = colours[0 if t <= 0 else 255 if t >= 1 else int(t * 255 + 0.5)]
                alpha *= cover * opacity
                place = base + column * 4
                rest = 1 - alpha
                pixels[place] = int(red * alpha + pixels[place] * rest + 0.5)
                pixels[place + 1] = int(green * alpha + pixels[place + 1] * rest + 0.5)
                pixels[place + 2] = int(blue * alpha + pixels[place + 2] * rest + 0.5)
                pixels[place + 3] = int(255 * alpha + pixels[place + 3] * rest + 0.5)
            return
        red, green, blue, alpha = paint_
        alpha *= cover * opacity
        first, end = base + start * 4, base + stop * 4
        if alpha >= 0.998:
            pixels[first:end] = bytes((red, green, blue, 255)) * (stop - start)
            return
        level = round(alpha * 255)
        if not level:
            return
        for channel, value in enumerate((red, green, blue, 255)):
            table = self._tables.get((value, level))
            if table is None:
                table = self._tables[value, level] = bytes((value * level + old * (255 - level) + 127) // 255 for old in range(256))
            pixels[first + channel:end:4] = pixels[first + channel:end:4].translate(table)

    def take(self) -> tuple[int, int, int, int, bytes] | None:
        """What has been painted as ``(left, top, width, height, png)``, and start again on a clear surface."""
        if self.box is None:
            return None
        left, top, right, bottom = self.box
        self.box = None
        rows = []
        for row in range(top, bottom):
            first, end = (row * self.width + left) * 4, (row * self.width + right) * 4
            line = self.pixels[first:end]
            self.pixels[first:end] = bytes(end - first)
            alphas = line[3::4]
            if alphas.translate(None, b"\x00\xff"):  # some pixels are partly clear: PNG wants plain alpha
                for column, alpha in enumerate(alphas):
                    if 0 < alpha < 255:
                        place = column * 4
                        line[place] = min(255, (line[place] * 255 + alpha // 2) // alpha)
                        line[place + 1] = min(255, (line[place + 1] * 255 + alpha // 2) // alpha)
                        line[place + 2] = min(255, (line[place + 2] * 255 + alpha // 2) // alpha)
            rows.append(bytes(line))
        return left, top, right - left, bottom - top, paint.png(right - left, bottom - top, rows)


# -- style ----------------------------------------------------------------------------------------------------------

INHERITED = ("fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit", "stroke-dasharray",
             "stroke-dashoffset", "fill-opacity", "stroke-opacity", "fill-rule", "color", "visibility", "font-size",
             "font-family", "font-weight", "font-style", "text-anchor")
OWN = ("opacity", "display", "stop-color", "stop-opacity")
# named when a file uses them with another value than this
IGNORED = {"clip-path": "none", "mask": "none", "filter": "none", "marker": "none", "marker-start": "none", "marker-mid": "none",
           "marker-end": "none", "mix-blend-mode": "normal", "vector-effect": "none", "paint-order": "normal", "text-decoration": "none",
           "letter-spacing": "normal", "word-spacing": "normal", "dominant-baseline": "auto", "alignment-baseline": "auto",
           "baseline-shift": "baseline", "writing-mode": "lr-tb"}
INITIAL = {"fill": "black", "stroke": "none", "stroke-width": "1", "stroke-linecap": "butt", "stroke-linejoin": "miter",
           "stroke-miterlimit": "4", "stroke-dasharray": "none", "stroke-dashoffset": "0", "fill-opacity": "1", "stroke-opacity": "1",
           "fill-rule": "nonzero", "visibility": "visible", "font-size": "16", "font-family": "sans-serif", "font-weight": "normal",
           "font-style": "normal", "text-anchor": "start"}
_SELECTOR = re.compile(r"(\*|[A-Za-z][\w-]*)?((?:[.#][\w-]+)*)")
Rule = tuple[tuple[int, int, int, int], str, frozenset[str], str, dict[str, str]]  # order, tag, classes, id, declarations


def declarations(text: str) -> dict[str, str]:
    found = {}
    for part in text.split(";"):
        name, colon, value = part.partition(":")
        value = value.replace("!important", "").strip()
        if colon and value:
            found[name.strip().lower()] = value
    return found


def style_rules(text: str, unsupported: set[str]) -> list[Rule]:
    """The rules of ``<style>`` text for tags, classes and ids, weakest first."""
    if len(text) > MAX_CSS:
        unsupported.add("style sheet that is too long (ignored)")
        return []
    text = re.sub(r"/\*.*?(\*/|$)", " ", text, flags=re.S)
    # matches from any @, closed or not, so that no text is scanned twice
    at_rule = r"@[^{};]*+(?:;|\{(?:[^{}]++|\{[^{}]*+\})*+\}?)?"
    if "@" in text:
        unsupported.add("CSS at-rules")
        text = re.sub(at_rule, " ", text)
    rules: list[Rule] = []
    for number, block in enumerate(text.split("}")):
        selectors, brace, body = block.partition("{")
        if not brace:
            continue
        found = declarations(body)
        for selector in selectors.split(","):
            selector = selector.strip()
            match = _SELECTOR.fullmatch(selector)
            if not selector or not match:
                unsupported.add(f"CSS selector {selector[:40]!r}")
                continue
            tag = "" if match.group(1) in (None, "*") else match.group(1)
            parts = re.findall(r"[.#][\w-]+", match.group(2))
            classes = frozenset(part[1:] for part in parts if part[0] == ".")
            identity = next((part[1:] for part in parts if part[0] == "#"), "")
            rules.append(((bool(identity), len(classes), bool(tag), number), tag, classes, identity, found))
    if len(rules) > MAX_RULES:
        unsupported.add(f"more than {MAX_RULES} style rules (the rest ignored)")
    return sorted(rules[:MAX_RULES], key=lambda rule: rule[0])


# -- the drawing ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TextItem:
    x: float  # start of the baseline
    y: float
    text: str
    font: tuple[str, int, str, str]
    fill: RGBA
    angle: float  # degrees, anticlockwise


Layer = tuple[int, int, int, int, bytes] | TextItem


class Drawing:
    """A parsed SVG document that can be rendered at any size."""

    def __init__(self, data: bytes) -> None:
        self.root = parse(data)
        self.ids: dict[str, ElementTree.Element] = {}
        self.unsupported: set[str] = set()
        css = []
        for element in self.root.iter():
            if element.get("id"):
                self.ids.setdefault(element.get("id", ""), element)
            if _local(element.tag) == "style":
                css.append("".join(element.itertext()))
        self.rules = style_rules("\n".join(css), self.unsupported)

    def view(self, element: ElementTree.Element) -> tuple[float, float, float, float] | None:
        text = element.get("viewBox")
        if text is None:
            return None
        try:
            x, y, width, height = numbers(text)
            if width <= 0 or height <= 0:
                raise ValueError
        except ValueError:
            self.unsupported.add("viewBox that is not four numbers with a size")
            return None
        return x, y, width, height

    @property
    def size(self) -> tuple[float, float]:
        """The width and height the file asks for: its own, else its viewBox, else 300 by 150."""
        box = self.view(self.root)
        sizes = []
        for name, other, fallback in (("width", 2, 300.0), ("height", 3, 150.0)):
            text = self.root.get(name, "").strip()
            try:
                value = 0.0 if not text or text.endswith("%") else length(text, 0)
            except ValueError:
                value = 0.0
                self.unsupported.add(f"{name} {text[:20]!r}")
            sizes.append(value if value > 0 else box[other] if box else fallback)
        return sizes[0], sizes[1]


class Renderer:
    """One rendering of a ``Drawing`` into layers, bottom first: pictures and pieces of text."""

    def __init__(self, drawing: Drawing, width: int, height: int, measure: Callable[[tuple[str, int, str, str], str], tuple[int, int]],
                 current: str = "#000000", fade: RGBA | None = None, families: dict[str, str] | None = None) -> None:
        self.drawing = drawing
        self.surface = Surface(width, height)
        self.layers: list[Layer] = []
        self.unsupported = set(drawing.unsupported)
        self.measure = measure
        self.current = current
        self.fade = fade  # the background colour a disabled drawing fades into
        self.families = families or {"serif": "Times", "sans-serif": "Helvetica", "monospace": "Courier"}
        self.budget = [MAX_SEGMENTS]
        self.drawn = 0
        self.layer_pixels = 0
        self.stops: dict[tuple[ElementTree.Element, str], list[tuple[float, RGBA]]] = {}
        self.using: list[ElementTree.Element] = []

    def render(self) -> list[Layer]:
        root = self.drawing.root
        width, height = self.surface.width, self.surface.height
        box = self.drawing.view(root) or (0.0, 0.0, *self.drawing.size)
        matrix = view_box(box, width, height, root.get("preserveAspectRatio", ""))
        self.surface.deadline = time.monotonic() + MAX_SECONDS
        try:
            style = self._style(root, {**INITIAL, "color": self.current})
            if style.get("display") != "none":
                self._children(root, matrix, style, self._opacity(style), (box[2], box[3]), 1)
        except _Stop as stop:
            self.unsupported.add(f"the rest of the drawing: {stop}")
        self._flush()
        return self.layers

    def _flush(self) -> None:
        taken = self.surface.take()
        if taken is not None:
            self.layer_pixels += taken[2] * taken[3]
            self.layers.append(taken)

    # -- style -------------------------------------------------------------------------------------------------------

    def _style(self, element: ElementTree.Element, inherited: dict[str, str]) -> dict[str, str]:
        own: dict[str, str] = {}
        for name, value in element.attrib.items():
            if name in INHERITED or name in OWN or name in IGNORED:
                own[name] = value.strip()
        if self.drawing.rules:
            classes = set(element.get("class", "").split())
            for _order, tag, wanted, identity, found in self.drawing.rules:
                if (not tag or tag == _local(element.tag)) and wanted <= classes and (not identity or identity == element.get("id")):
                    own.update(found)
        own.update(declarations(element.get("style", "")))
        style = {name: value for name, value in inherited.items() if name in INHERITED}
        for name, value in own.items():
            if name in IGNORED:
                if value != IGNORED[name]:
                    self.unsupported.add(name)
            elif value == "inherit":
                if name in inherited:
                    style[name] = inherited[name]
            elif name == "color" and value.lower() == "currentcolor":
                continue
            elif name == "font-size":
                try:
                    size = length(value, float(inherited.get("font-size", 16)), float(inherited.get("font-size", 16)))
                    style[name] = str(size)
                except ValueError:
                    self.unsupported.add(f"font-size {value[:20]!r}")
            else:
                style[name] = value
        return style

    def _number(self, style: dict[str, str], name: str, whole: float = 1.0) -> float:
        try:
            return length(style[name], whole, float(style.get("font-size", 16)))
        except ValueError:
            self.unsupported.add(f"{name} {style[name][:20]!r}")
            return float(INITIAL.get(name, "1"))

    def _opacity(self, style: dict[str, str], name: str = "opacity") -> float:
        return min(1.0, max(0.0, self._number(style, name))) if name in style else 1.0

    def _colour(self, text: str, style: dict[str, str]) -> RGBA | None:
        if text.lower() == "currentcolor":
            text = style.get("color", self.current)
        try:
            return colour(text)
        except ValueError:
            self.unsupported.add(f"colour {text[:30]!r}")
            return None

    def _faded(self, value: RGBA) -> RGBA:
        if self.fade is None:
            return value
        red, green, blue = (round(own + (back - own) * 0.55) for own, back in zip(value[:3], self.fade[:3]))
        return red, green, blue, value[3]

    # -- walking the tree ----------------------------------------------------------------------------------------------

    def _children(self, element: ElementTree.Element, matrix: Matrix, style: dict[str, str], opacity: float,
                  viewport: tuple[float, float], depth: int) -> None:
        for child in element:
            self._element(child, matrix, style, opacity, viewport, depth + 1)

    def _element(self, element: ElementTree.Element, matrix: Matrix, inherited: dict[str, str], opacity: float,
                 viewport: tuple[float, float], depth: int) -> None:
        tag = _local(element.tag)
        if tag in ("", "defs", "title", "desc", "metadata", "style", "symbol", "linearGradient", "radialGradient", "stop"):
            return
        if tag not in ("svg", "g", "a", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "use"):
            if tag in ("animate", "animateTransform", "animateMotion", "set"):
                self.unsupported.add("animation")
            else:
                self.unsupported.add(f"element <{tag}>")
            return
        _in_time(self.surface.deadline)
        self.drawn += 1
        if self.drawn > MAX_ELEMENTS:
            raise _Stop(f"more than {MAX_ELEMENTS} elements to draw")
        if depth > MAX_DEPTH:
            raise _Stop(f"nested more than {MAX_DEPTH} deep")
        style = self._style(element, inherited)
        if style.get("display") == "none":
            return
        own = self._opacity(style)
        if own < 1 and tag in ("g", "svg", "a", "use") and (len(element) > 1 or tag == "use"):
            self.unsupported.add("group opacity (applied to each shape)")
        opacity *= own
        text = element.get("transform")
        if text:
            try:
                matrix = multiply(matrix, transform(text))
            except ValueError:
                self.unsupported.add(f"transform {text[:40]!r}")
                return
        if tag in ("g", "a"):
            self._children(element, matrix, style, opacity, viewport, depth)
        elif tag == "svg":
            self._viewport(element, element, matrix, style, opacity, viewport, depth)
        elif tag == "use":
            self._use(element, matrix, style, opacity, viewport, depth)
        elif tag == "text":
            self._text(element, matrix, style, opacity, viewport)
        else:
            self._shape(tag, element, matrix, style, opacity, viewport)

    def _lengths(self, element: ElementTree.Element, style: dict[str, str], viewport: tuple[float, float]) -> Callable[..., float]:
        """``get(name, axis, default)``: a length attribute; percentages are of the viewport's width, height or diagonal."""
        def get(name: str, axis: str, default: float = 0.0) -> float:
            text = element.get(name)
            if text is None or text.strip() == "auto":
                return default
            whole = viewport[0] if axis == "x" else viewport[1] if axis == "y" else math.hypot(*viewport) / math.sqrt(2)
            try:
                return length(text, whole, float(style.get("font-size", 16)))
            except ValueError:
                self.unsupported.add(f"{name} {text[:20]!r}")
                return default

        return get

    def _viewport(self, element: ElementTree.Element, target: ElementTree.Element, matrix: Matrix, style: dict[str, str],
                  opacity: float, viewport: tuple[float, float], depth: int) -> None:
        """An inner ``svg``, or a ``symbol`` through ``use``; ``element`` gives the place and size."""
        get = self._lengths(element, style, viewport)
        inner = self._lengths(target, style, viewport)
        width = get("width", "x", inner("width", "x", viewport[0]))
        height = get("height", "y", inner("height", "y", viewport[1]))
        if width <= 0 or height <= 0:
            return
        if element is target:
            matrix = multiply(matrix, (1, 0, 0, 1, get("x", "x"), get("y", "y")))
        box = self.drawing.view(target)
        if box:
            keep = target.get("preserveAspectRatio", "")
            if keep.endswith("slice"):
                self.unsupported.add("clipping of an inner viewport")
            matrix = multiply(matrix, view_box(box, width, height, keep))
        self._children(target, matrix, style, opacity, (box[2], box[3]) if box else (width, height), depth)

    def _use(self, element: ElementTree.Element, matrix: Matrix, style: dict[str, str], opacity: float,
             viewport: tuple[float, float], depth: int) -> None:
        href = _href(element)
        if not href.startswith("#"):
            if href:
                self.unsupported.add("external reference")
            return
        target = self.drawing.ids.get(href[1:])
        if target is None:
            self.unsupported.add(f"missing reference {href[:40]!r}")
            return
        if target in self.using or target is element:
            self.unsupported.add("use that refers to itself")
            return
        get = self._lengths(element, style, viewport)
        matrix = multiply(matrix, (1, 0, 0, 1, get("x", "x"), get("y", "y")))
        self.using.append(target)
        try:
            if _local(target.tag) in ("symbol", "svg"):
                own = self._style(target, style)
                self._viewport(element, target, matrix, own, opacity * self._opacity(own), viewport, depth + 1)
            else:
                self._element(target, matrix, style, opacity, viewport, depth + 1)
        finally:
            self.using.pop()

    def _scale(self, matrix: Matrix) -> float:
        """The stretch of ``matrix``; 0 when it flattens everything or its numbers are too large to draw with."""
        if not all(-1e12 < value < 1e12 for value in matrix):  # also refuses nan
            self.unsupported.add("transform out of range")
            return 0.0
        scale = stretch(matrix)
        return scale if scale > 1e-9 else 0.0

    # -- shapes --------------------------------------------------------------------------------------------------------

    def _outline(self, tag: str, element: ElementTree.Element, style: dict[str, str], viewport: tuple[float, float],
                 builder: Builder) -> None:
        get = self._lengths(element, style, viewport)
        if tag == "path":
            if not path(element.get("d", ""), builder):
                self.unsupported.add("path data with an error (drawn up to it)")
        elif tag == "rect":
            x, y, width, height = get("x", "x"), get("y", "y"), get("width", "x"), get("height", "y")
            if width <= 0 or height <= 0:
                return
            rx, ry = get("rx", "x", -1), get("ry", "y", -1)
            rx, ry = (ry if rx < 0 else rx), (rx if ry < 0 else ry)
            rx, ry = max(0.0, min(rx, width / 2)), max(0.0, min(ry, height / 2))
            if rx and ry:
                builder.move((x + rx, y))
                for start, centre, angle in (
                        ((x + width - rx, y), (x + width - rx, y + ry), -90), ((x + width, y + height - ry), (x + width - rx, y + height - ry), 0),
                        ((x + rx, y + height), (x + rx, y + height - ry), 90), ((x, y + ry), (x + rx, y + ry), 180)):
                    builder.line(start)
                    builder.turn(*centre, rx, ry, 0, math.radians(angle), math.pi / 2)
                builder.close()
            else:
                builder.move((x, y))
                for point in ((x + width, y), (x + width, y + height), (x, y + height)):
                    builder.line(point)
                builder.close()
        elif tag in ("circle", "ellipse"):
            cx, cy = get("cx", "x"), get("cy", "y")
            if tag == "circle":
                rx = ry = get("r", "d")
            else:
                rx, ry = get("rx", "x", -1), get("ry", "y", -1)
                rx, ry = (ry if rx < 0 else rx), (rx if ry < 0 else ry)
            if rx <= 0 or ry <= 0:
                return
            builder.move((cx + rx, cy))
            builder.turn(cx, cy, rx, ry, 0, 0, 2 * math.pi)
            builder.points.pop()
            builder.close()
        elif tag == "line":
            builder.move((get("x1", "x"), get("y1", "y")))
            builder.line((get("x2", "x"), get("y2", "y")))
        else:
            try:
                values = numbers(element.get("points", ""))
            except ValueError:
                self.unsupported.add("points that are not numbers")
                return
            if len(values) % 2:
                self.unsupported.add("points with a number left over")
            for number in range(len(values) // 2):
                point = values[2 * number], values[2 * number + 1]
                if number:
                    builder.line(point)
                else:
                    builder.move(point)
            if tag == "polygon" and len(values) >= 2:
                builder.close()

    def _shape(self, tag: str, element: ElementTree.Element, matrix: Matrix, style: dict[str, str], opacity: float,
               viewport: tuple[float, float]) -> None:
        scale = self._scale(matrix)
        if style.get("visibility") != "visible" or not scale or opacity <= 0:
            return
        builder = Builder(0.05 / scale, self.budget)
        self._outline(tag, element, style, viewport, builder)
        subpaths = builder.finish()
        if not subpaths:
            return
        xs = [x for points, _closed in subpaths for x, _y in points]
        ys = [y for points, _closed in subpaths for _x, y in points]
        bounds = min(xs), min(ys), max(xs), max(ys)

        def device(polygons: list[list[Point]]) -> list[list[Point]]:
            return [[apply(matrix, point) for point in points] for points in polygons]

        filled = self._paint("fill", style, matrix, bounds, viewport) if tag != "line" else None
        if filled is not None:
            self.surface.fill(device([points for points, _closed in subpaths]), filled, opacity * self._opacity(style, "fill-opacity"),
                              style.get("fill-rule") == "evenodd")
        width = self._number(style, "stroke-width", math.hypot(*viewport) / math.sqrt(2))
        lined = self._paint("stroke", style, matrix, bounds, viewport) if width > 0 else None
        if lined is None:
            return
        dashes = style.get("stroke-dasharray", "none")
        if dashes != "none":
            try:
                pattern = [length(part, math.hypot(*viewport) / math.sqrt(2)) for part in re.split(r"[\s,]+", dashes.strip()) if part]
                # dashes far shorter than a pixel cannot be seen: the line is then whole
                if sum(pattern) * scale > 0.5:
                    subpaths = dashed(subpaths, pattern, self._number(style, "stroke-dashoffset"), self.budget)
            except ValueError:
                self.unsupported.add(f"stroke-dasharray {dashes[:20]!r}")
        polygons = stroke(subpaths, width, style.get("stroke-linecap", "butt"), style.get("stroke-linejoin", "miter"),
                          self._number(style, "stroke-miterlimit"), 0.05 / scale, self.budget)
        self.surface.fill(device(polygons), lined, opacity * self._opacity(style, "stroke-opacity"))

    # -- paints ----------------------------------------------------------------------------------------------------------

    def _paint(self, name: str, style: dict[str, str], matrix: Matrix, bounds: tuple[float, float, float, float],
               viewport: tuple[float, float]) -> Paint | None:
        value = style.get(name, "none").strip()
        match = re.match(r"url\(\s*+['\"]?([^'\")\s]*+)['\"]?\s*+\)\s*(.*)", value)
        if match:
            href, fallback = match.group(1), match.group(2)
            if not href.startswith("#"):
                self.unsupported.add("external reference")
            else:
                target = self.drawing.ids.get(href[1:])
                if target is not None and _local(target.tag) in ("linearGradient", "radialGradient"):
                    return self._gradient(target, style, matrix, bounds, viewport)
                self.unsupported.add("paint that is not a colour or a gradient" if target is not None else f"missing reference {href[:40]!r}")
            value = fallback or "none"
        if value == "none":
            return None
        found = self._colour(value, style)
        return None if found is None else self._faded(found)

    def _stops(self, chain: list[ElementTree.Element], style: dict[str, str]) -> list[tuple[float, RGBA]]:
        stops: list[tuple[float, RGBA]] = []
        _in_time(self.surface.deadline)
        for element in chain:
            for child in element:
                if _local(child.tag) != "stop":
                    continue
                if len(stops) >= MAX_STOPS:
                    self.unsupported.add(f"more than {MAX_STOPS} stops in a gradient")
                    break
                own = self._style(child, style)
                try:
                    offset = length(child.get("offset", "0"), 1.0)
                except ValueError:
                    offset = 0.0
                    self.unsupported.add("gradient stop offset")
                found = self._colour(own.get("stop-color", "black"), own)
                if found is None:
                    continue
                red, green, blue, alpha = self._faded(found)
                offset = max(stops[-1][0] if stops else 0.0, min(1.0, max(0.0, offset)))
                stops.append((offset, (red, green, blue, alpha * self._opacity(own, "stop-opacity"))))
            if stops:
                break
        return stops

    def _gradient(self, element: ElementTree.Element, style: dict[str, str], matrix: Matrix,
                  bounds: tuple[float, float, float, float], viewport: tuple[float, float]) -> Paint | None:
        chain = [element]  # a gradient takes what it does not say from the one it refers to
        while True:
            href = _href(chain[-1])
            other = self.drawing.ids.get(href[1:]) if href.startswith("#") else None
            if other is None or other in chain or len(chain) > 16 or _local(other.tag) not in ("linearGradient", "radialGradient"):
                break
            chain.append(other)

        def said(name: str, default: str) -> str:
            return next((found.get(name, "") for found in chain if found.get(name) is not None), default)

        key = element, style.get("color", self.current)
        if key not in self.stops:
            self.stops[key] = self._stops(chain, self._style(element, style))
        stops = self.stops[key]
        if not stops:
            return None
        colours: list[RGBA] = []
        place = 0
        for step in range(256):
            t = step / 255
            while place < len(stops) and stops[place][0] <= t:
                place += 1
            if place == 0 or place == len(stops):
                colours.append(stops[min(place, len(stops) - 1)][1])
                continue
            (start, first), (end, second) = stops[place - 1], stops[place]
            share = (t - start) / (end - start)
            red, green, blue = (round(a + (b - a) * share) for a, b in zip(first[:3], second[:3]))
            colours.append((red, green, blue, first[3] + (second[3] - first[3]) * share))
        if len(stops) == 1:
            return stops[0][1]
        in_box = said("gradientUnits", "objectBoundingBox") != "userSpaceOnUse"
        if in_box:
            left, top, right, bottom = bounds
            if right <= left or bottom <= top:
                return None
            matrix = multiply(matrix, (right - left, 0, 0, bottom - top, left, top))
        try:
            matrix = multiply(matrix, transform(said("gradientTransform", "")))
        except ValueError:
            self.unsupported.add("gradientTransform")
        back = invert(matrix)
        if back is None:
            return None
        spread = said("spreadMethod", "pad")

        def get(name: str, default: str, whole: float) -> float:
            try:
                return length(said(name, default), 1.0 if in_box else whole)
            except ValueError:
                self.unsupported.add(f"gradient {name}")
                return length(default, 1.0 if in_box else whole)

        a, b, c, d, e, f = back
        diagonal = math.hypot(*viewport) / math.sqrt(2)
        if _local(element.tag) == "linearGradient":
            x1, y1 = get("x1", "0%", viewport[0]), get("y1", "0%", viewport[1])
            dx, dy = get("x2", "100%", viewport[0]) - x1, get("y2", "0%", viewport[1]) - y1
            size = dx * dx + dy * dy
            if size < 1e-18:
                return stops[-1][1]
            across, down = (a * dx + b * dy) / size, (c * dx + d * dy) / size
            start = ((e - x1) * dx + (f - y1) * dy) / size
            return Gradient(colours, lambda x, y: across * x + down * y + start, spread)
        cx, cy, radius = get("cx", "50%", viewport[0]), get("cy", "50%", viewport[1]), get("r", "50%", diagonal)
        if radius <= 0:
            return stops[-1][1]
        fx = get("fx", said("cx", "50%"), viewport[0])
        fy = get("fy", said("cy", "50%"), viewport[1])
        if said("fr", "0") not in ("0", "0%"):
            self.unsupported.add("gradient fr")
        ex, ey = cx - fx, cy - fy
        if math.hypot(ex, ey) > radius * 0.999:  # a focus outside the circle is moved onto it
            shrink = radius * 0.999 / math.hypot(ex, ey)
            ex, ey = ex * shrink, ey * shrink
            fx, fy = cx - ex, cy - ey
        bend = ex * ex + ey * ey - radius * radius  # below zero

        if not bend:  # a radius too small to square
            return stops[-1][1]

        def radial(x: float, y: float) -> float:
            dx, dy = a * x + c * y + e - fx, b * x + d * y + f - fy
            along = dx * ex + dy * ey
            return (along - math.sqrt(max(0.0, along * along - bend * (dx * dx + dy * dy)))) / bend

        return Gradient(colours, radial, spread)

    # -- text ------------------------------------------------------------------------------------------------------------

    def _text(self, element: ElementTree.Element, matrix: Matrix, style: dict[str, str], opacity: float,
              viewport: tuple[float, float]) -> None:
        if not self._scale(matrix):
            return
        scale = math.sqrt(abs(matrix[0] * matrix[3] - matrix[1] * matrix[2]))
        if scale < 1e-9:
            return
        a, b, c, d = matrix[:4]
        if abs(a * c + b * d) > 0.02 * scale * scale or abs(math.hypot(a, b) - math.hypot(c, d)) > 0.02 * scale or a * d < b * c:
            self.unsupported.add("text with skew or uneven scale")
        angle = -math.degrees(math.atan2(b, a))
        runs: list[dict[str, Any]] = []
        preserve = element.get("{http://www.w3.org/XML/1998/namespace}space") == "preserve"

        def collect(node: ElementTree.Element, style: dict[str, str], opacity: float, depth: int) -> None:
            place: dict[str, float] = {}
            for name, axis in (("x", "x"), ("y", "y"), ("dx", "x"), ("dy", "y")):
                parts = re.split(r"[\s,]+", node.get(name, "").strip())
                if parts[0]:
                    if len(parts) > 1:
                        self.unsupported.add("a position for each letter of a text")
                    try:
                        place[name] = length(parts[0], viewport[0 if axis == "x" else 1], float(style["font-size"]))
                    except ValueError:
                        self.unsupported.add(f"{name} of a text")
            if node.get("rotate") or node.get("textLength"):
                self.unsupported.add("rotate and textLength of a text")
            visible = style.get("visibility") == "visible"
            runs.append({"text": node.text or "", "style": style, "opacity": opacity if visible else 0, **place})
            for child in node:
                if _local(child.tag) == "tspan" and depth < MAX_DEPTH:
                    own = self._style(child, style)
                    if own.get("display") != "none":
                        collect(child, own, opacity * self._opacity(own), depth + 1)
                elif _local(child.tag):
                    self.unsupported.add(f"element <{_local(child.tag)}> in a text")
                runs.append({"text": child.tail or "", "style": style, "opacity": opacity if visible else 0})

        collect(element, style, opacity, 0)
        after_space = True
        for run in runs:
            text = run["text"]
            if preserve:
                text = re.sub(r"[\t\r\n]", " ", text)
            else:
                text = re.sub(r"[ \t\r\n]+", " ", text)
                if after_space:
                    text = text.lstrip(" ")
            if text:
                after_space = text.endswith(" ")
            run["text"] = text
        if not preserve:
            for run in reversed(runs):
                run["text"] = run["text"].rstrip(" ")
                if run["text"]:
                    break
        x = y = 0.0
        chunks: list[list[tuple[float, float, float, dict[str, Any]]]] = [[]]  # x, y, width of each piece
        pending: dict[str, float] = {}
        for run in runs:
            for name in ("x", "y"):
                if name in run:
                    pending[name] = run[name]
            for name in ("dx", "dy"):
                if name in run:
                    pending[name] = pending.get(name, 0.0) + run[name]
            if not run["text"]:
                continue
            if "x" in pending or "y" in pending:
                chunks.append([])
            x = pending.get("x", x) + pending.get("dx", 0.0)
            y = pending.get("y", y) + pending.get("dy", 0.0)
            pending = {}
            own = run["style"]
            family = self._family(own["font-family"])
            weight = "bold" if own["font-weight"] in ("bold", "bolder", "600", "700", "800", "900") else "normal"
            slant = "italic" if own["font-style"] in ("italic", "oblique") else "roman"
            size = float(own["font-size"])
            pixels = min(1000, max(1, round(size * scale)))
            run["font"] = family, -pixels, weight, slant
            wide = self.measure(run["font"], run["text"])[0] / scale if size > 0 else 0.0
            chunks[-1].append((x, y, wide, run))
            x += wide
        for chunk in chunks:
            if not chunk:
                continue
            total = chunk[-1][0] + chunk[-1][2] - chunk[0][0]
            anchor = chunk[0][3]["style"]["text-anchor"]
            shift = total / 2 if anchor == "middle" else total if anchor == "end" else 0.0
            for left, base, _wide, run in chunk:
                own = run["style"]
                if own.get("stroke", "none") != "none":
                    self.unsupported.add("outline of a text")
                value = own.get("fill", "black")
                if value.startswith("url("):
                    self.unsupported.add("gradient on a text")
                    paint_ = self._paint("fill", own, matrix, (left, base - float(own["font-size"]), left + _wide, base), viewport)
                    fill = paint_.colours[128] if isinstance(paint_, Gradient) else paint_
                else:
                    fill = None if value == "none" else self._colour(value, own)
                    fill = None if fill is None else self._faded(fill)
                alpha = run["opacity"] * self._opacity(own, "fill-opacity")
                if fill is None or fill[3] * alpha <= 0 or float(own["font-size"]) <= 0:
                    continue
                if self.layer_pixels >= MAX_LAYER_PIXELS:
                    raise _Stop("too many layers of text and shapes")
                self._flush()
                px, py = apply(matrix, (left - shift, base))
                self.layers.append(TextItem(px, py, run["text"][:10_000], run["font"], (*fill[:3], fill[3] * alpha), angle))

    def _family(self, names: str) -> str:
        for name in names.split(","):
            name = name.strip().strip("'\"")
            if name.lower() in self.families:
                return self.families[name.lower()]
            if name:
                return name  # Tk falls back to a default for a family it does not have
        return self.families["sans-serif"]


# -- the widget ------------------------------------------------------------------------------------------------------


class SvgView(ctl.Control):
    """Shows an SVG drawing and draws it again at every size, as its viewBox and preserveAspectRatio say.

    ``source`` is a path, or the drawing itself as text that begins with ``<`` or as bytes. ``value`` is the
    source. ``unsupported`` names what the drawing asks for and is not drawn. ``currentColor`` and the default
    of ``color`` are the text colour of the theme. A drawing that cannot be read raises ``SvgError`` and leaves
    the widget as it was.
    """

    focusable = False

    def __init__(self, master: tk.Misc, source: str | os.PathLike[str] | bytes | None = None, state: str = "normal",
                 **options: Any) -> None:
        self._drawing: Drawing | None = None
        self._source: str | os.PathLike[str] | bytes | None = None
        self._unsupported: set[str] = set()
        self._cache: tuple[Any, list[Layer]] | None = None
        self._fonts: dict[tuple[str, int, str, str], tkfont.Font] = {}
        self._given = {name for name in ("width", "height") if name in options}
        super().__init__(master, state=state, **options)
        if source is not None:
            self.load(source)

    def load(self, source: str | os.PathLike[str] | bytes | None) -> None:
        """Show another drawing, or nothing for None or an empty text."""
        drawing = None
        if source is not None and source != "" and source != b"":
            drawing = Drawing(self._read(source))
        changed = source != self._source
        self._drawing, self._source, self._cache = drawing, source, None
        self._unsupported = set(drawing.unsupported) if drawing else set()
        self._fonts = {}
        width, height = drawing.size if drawing else (self.default_size[0], self.default_size[1])
        scale = look.px(self, 100) / 100
        wanted = {"width": max(1, min(round(width * scale), self.winfo_screenwidth())),
                  "height": max(1, min(round(height * scale), self.winfo_screenheight()))}
        self.configure(**{name: value for name, value in wanted.items() if name not in self._given})
        self.invalidate()
        if changed:
            self._changed()

    @staticmethod
    def _read(source: str | os.PathLike[str] | bytes) -> bytes:
        if isinstance(source, bytes):
            return source
        if isinstance(source, str) and source.lstrip("\ufeff \t\r\n").startswith("<"):
            text = re.sub(r"^\s*<\?xml[^>]*\?>", "", source.lstrip("\ufeff"))  # the text is no longer in its file's encoding
            try:
                return text.lstrip().encode("utf-8")
            except UnicodeEncodeError:
                raise SvgError("the drawing is not valid text") from None
        try:
            with open(source, "rb") as file:
                return file.read(MAX_BYTES + 1)
        except (OSError, ValueError) as error:
            raise SvgError(f"cannot read the drawing: {getattr(error, 'strerror', None) or error}") from error

    @property
    def value(self) -> str | os.PathLike[str] | bytes | None:
        return self._source

    @value.setter
    def value(self, source: str | os.PathLike[str] | bytes | None) -> None:
        self.load(source)

    @property
    def unsupported(self) -> list[str]:
        """What the drawing asks for and is not drawn, sorted."""
        if self._drawing is not None and self._cache is None:  # much of it is only found by drawing
            if self._job is not None:
                look.cancel_later(self, self._job)
            self.redraw()
        return sorted(self._unsupported)

    def _font(self, spec: tuple[str, int, str, str]) -> tkfont.Font:
        font = self._fonts.get(spec)
        if font is None:
            if len(self._fonts) >= 64:
                self._fonts.clear()
            font = self._fonts[spec] = tkfont.Font(root=self, family=spec[0], size=spec[1], weight=spec[2], slant=spec[3])
        return font

    def _measure(self, spec: tuple[str, int, str, str], text: str) -> tuple[int, int]:
        font = self._font(spec)
        return font.measure(text[:10_000]), font.metrics("descent")

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self._drawing is None:
            return
        width, height = min(width, MAX_SIDE), min(height, MAX_SIDE)
        back = (*paint.rgb(self, self.backdrop()), 1.0)
        current = look.hex_of(paint.rgb(self, palette["text"]))
        key = width, height, back, current, self.enabled
        if self._cache is None or self._cache[0] != key:
            families = {"serif": "DejaVu Serif", "sans-serif": self.font().actual("family"),
                        "monospace": tkfont.nametofont("TkFixedFont", root=self).actual("family")}
            renderer = Renderer(self._drawing, width, height, self._measure, current, None if self.enabled else back, families)
            self._cache = key, renderer.render()
            self._unsupported = renderer.unsupported
        left, top = (self.winfo_width() - width) // 2 if self.winfo_width() > width else 0, 0
        if self.winfo_height() > height:
            top = (self.winfo_height() - height) // 2
        for layer in self._cache[1]:
            if isinstance(layer, TextItem):
                self._write(layer, left, top, back)
            else:
                x, y, _width, _height, data = layer
                self.stamp(tk.PhotoImage(master=self, data=data, format="png"), left + x, top + y, tags="shapes")

    def _write(self, item: TextItem, left: int, top: int, back: tuple[int, int, int, float]) -> None:
        red, green, blue, alpha = item.fill
        mixed = look.hex_of(tuple(round(b + (own - b) * alpha) for own, b in zip((red, green, blue), back[:3])))  # type: ignore[arg-type]
        below = self._font(item.font).metrics("descent")  # the anchor is the bottom of the line; the position given is its baseline
        turn = math.radians(item.angle)
        x, y = item.x + below * math.sin(turn), item.y + below * math.cos(turn)
        self.create_text(round(left + x), round(top + y), text=item.text, anchor="sw", fill=mixed, font=item.font,
                         angle=item.angle % 360, tags="text")


__all__ = ["SvgView", "SvgError", "Drawing", "Renderer", "Surface", "TextItem", "parse"]
