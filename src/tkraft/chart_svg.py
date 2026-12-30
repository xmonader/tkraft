"""Writes the parts of a ``chart_scene`` as an SVG document. Standard library only; nothing has to be on the screen.

    text = document(widget, sheet.layers, 640, 400, "#ffffff", "Sales by month")

Texts keep the family and size they have in the window, and are escaped.
"""

from __future__ import annotations

import base64
import math
import re
import tkinter as tk
from collections.abc import Iterable, Sequence
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from . import look as look
from . import paint as paint
from .chart_scene import LAYERS, SCREEN_ONLY, Block, Disc, Fade, Path, Picture, Point, Ribbon, Rule, Shape, Text, Wheel

UNFIT = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")  # characters XML does not allow


def document(widget: tk.Misc, layers: dict[str, list[Any]], width: int, height: int, back: str, title: str) -> str:
    """The whole chart as SVG text, on a background of the colour ``back``."""
    writer = _Writer(widget)
    body = [writer.write(part) for name in LAYERS if name not in SCREEN_ONLY for part in layers.get(name, [])]
    name = _plain(title)
    head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label={quoteattr(name)}>',
            f"<title>{escape(name)}</title>"]
    if writer.defs:
        head.append(f"<defs>{''.join(writer.defs)}</defs>")
    head.append(f'<rect width="{width}" height="{height}" fill="{writer.colour(back)}"/>')
    return "\n".join([*head, *body, "</svg>"]) + "\n"


def _plain(text: str) -> str:
    return UNFIT.sub("\ufffd", text)


def _n(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") if value % 1 else str(int(value))


def _points(points: Iterable[Point]) -> str:
    return " ".join(f"{_n(x)},{_n(y)}" for x, y in points)


class _Writer:
    def __init__(self, widget: tk.Misc) -> None:
        self.widget = widget
        self.defs: list[str] = []
        self._fonts: dict[tuple[float, str], tuple[str, float, float]] = {}

    def write(self, part: Any) -> str:
        return str(getattr(self, f"_{type(part).__name__.lower()}")(part))

    def colour(self, name: str) -> str:
        return "#{:02x}{:02x}{:02x}".format(*paint.rgb(self.widget, name))

    def _font(self, factor: float, weight: str) -> tuple[str, float, float]:
        """The attributes of a font, and its ascent and descent."""
        key = factor, weight
        if key not in self._fonts:
            font = look.font(self.widget, factor=factor, weight=weight)
            size = float(font.actual("size"))
            pixels = -size if size < 0 else size * float(self.widget.tk.call("tk", "scaling"))
            family = quoteattr(_plain(f"{font.actual('family')}, sans-serif"))
            heavy = ' font-weight="bold"' if weight == "bold" else ""
            self._fonts[key] = f'font-family={family} font-size="{_n(pixels)}"{heavy}', font.metrics("ascent"), font.metrics("descent")
        return self._fonts[key]

    def _text(self, part: Text) -> str:
        attributes, up, down = self._font(part.factor, part.weight)
        side = "end" if "e" in part.anchor and part.anchor != "center" else "start" if "w" in part.anchor else "middle"
        drop = up if "n" in part.anchor and part.anchor != "center" else -down if part.anchor[:1] == "s" else (up - down) / 2
        turn = f' transform="rotate({-part.angle} {_n(part.x)} {_n(part.y)})"' if part.angle else ""
        return (f'<text x="{_n(part.x)}" y="{_n(part.y + drop)}" text-anchor="{side}" fill="{self.colour(part.fill)}" {attributes}{turn}>'
                f"{escape(_plain(part.text))}</text>")

    def _rule(self, part: Rule) -> str:
        half = 0.5 if round(part.width) % 2 else 0.0  # the middle of a pixel, or a thin line is spread over two
        x0, y0, x1, y1 = (round(place) + half for place in (part.x0, part.y0, part.x1, part.y1))
        dash = ' stroke-dasharray="6 4"' if part.dash else ""
        return f'<line x1="{_n(x0)}" y1="{_n(y0)}" x2="{_n(x1)}" y2="{_n(y1)}" stroke="{self.colour(part.fill)}" stroke-width="{_n(part.width)}"{dash}/>'

    def _block(self, part: Block) -> str:
        x0, y0, x1, y1 = part.x0, part.y0, part.x1, part.y1
        wide, high = x1 - x0, y1 - y0
        paint_ = f'fill="{self.colour(part.fill)}"' if part.fill else 'fill="none"'
        if part.border:
            return (f'<rect x="{x0 + 0.5}" y="{y0 + 0.5}" width="{max(0, wide - 1)}" height="{max(0, high - 1)}" rx="{_n(part.radius)}" {paint_} '
                    f'stroke="{self.colour(part.border)}"' + (f' stroke-width="{_n(part.thick)}"' if part.thick != 1 else "") + "/>")
        r = min(part.radius, wide / 2, high / 2)
        if not part.ends or r <= 0:
            return f'<rect x="{x0}" y="{y0}" width="{wide}" height="{high}" {paint_}/>'
        if part.ends == "all":
            return f'<rect x="{x0}" y="{y0}" width="{wide}" height="{high}" rx="{_n(r)}" {paint_}/>'
        corners = [(x0, y0, "top", "left"), (x1, y0, "top", "right"), (x1, y1, "bottom", "right"), (x0, y1, "bottom", "left")]
        along = [(0, 1), (-1, 0), (0, -1), (1, 0)]  # from each corner, the way to where its curve starts
        steps = []
        for number, (x, y, *sides) in enumerate(corners):
            begin, end = along[number], along[number - 1]
            verb = "L" if steps else "M"
            if part.ends in sides:
                steps.append(f"{verb}{_n(x + begin[0] * r)} {_n(y + begin[1] * r)}A{_n(r)} {_n(r)} 0 0 1 {_n(x + end[0] * r)} {_n(y + end[1] * r)}")
            else:
                steps.append(f"{verb}{x} {y}")
        return f'<path d="{"".join(steps)}Z" {paint_}/>'

    def _path(self, part: Path) -> str:
        name = "polygon" if part.closed else "polyline"
        points = part.points if len(part.points) > 1 else part.points * 2
        return (f'<{name} points="{_points(points)}" fill="none" stroke="{self.colour(part.colour)}" stroke-width="{_n(part.width)}" '
                'stroke-linejoin="round" stroke-linecap="round"/>')

    def _fade(self, part: Fade) -> str:
        colour, places = self.colour(part.colour), [y for run in part.runs for _x, y in run]
        shapes = []
        for up, far in ((True, min(places)), (False, max(places))):  # above the base and below it
            if (far >= part.base) if up else (far <= part.base):
                continue
            name = f"fade{len(self.defs)}"
            self.defs.append(f'<linearGradient id="{name}" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="{_n(far)}" y2="{_n(part.base)}">'
                             f'<stop offset="0" stop-color="{colour}" stop-opacity="{part.opacity:.3f}"/>'
                             f'<stop offset="1" stop-color="{colour}" stop-opacity="{part.opacity / 10:.3f}"/></linearGradient>')
            for run in part.runs:
                edge = _one_side(run, part.base, up)
                shapes.append(f'<polygon points="{_points([(run[0][0], part.base), *edge, (run[-1][0], part.base)])}" fill="url(#{name})"/>')
        return "".join(shapes)

    def _ribbon(self, part: Ribbon) -> str:
        colour = self.colour(part.colour)
        return "".join(
            f'<polygon points="{_points([*((x, upper) for x, upper, _l in run), *((x, lower) for x, _u, lower in reversed(run))])}" '
            f'fill="{colour}" fill-opacity="{part.opacity:.3f}"/>' for run in part.runs)

    def _shape(self, part: Shape) -> str:
        return f'<polygon points="{_points(part.points)}" fill="{self.colour(part.colour)}" fill-opacity="{part.opacity:.3f}"/>'

    def _disc(self, part: Disc) -> str:
        rim = f' stroke="{self.colour(part.rim)}" stroke-width="{_n(part.rim_width)}"' if part.rim else ""
        radius = part.size / 2 - (part.rim_width / 2 if part.rim else 0)
        fill = self.colour(part.fill) if part.fill else "none"
        return f'<circle cx="{_n(part.x)}" cy="{_n(part.y)}" r="{_n(max(0.5, radius))}" fill="{fill}"{rim}/>'

    def _wheel(self, part: Wheel) -> str:
        r, hole = part.size / 2, part.hole
        x, y = part.left + r, part.top + r

        def at(radius: float, angle: float) -> str:
            return f"{_n(x + radius * math.sin(math.radians(angle)))} {_n(y - radius * math.cos(math.radians(angle)))}"

        shapes = []
        for first, last, colour in part.wedges:
            if last - first >= 359.99:  # an arc that ends where it starts would be nothing
                ring = f' fill="none" stroke="{self.colour(colour)}" stroke-width="{_n(r - hole)}"' if hole else f' fill="{self.colour(colour)}"'
                shapes.append(f'<circle cx="{_n(x)}" cy="{_n(y)}" r="{_n((r + hole) / 2 if hole else r)}"{ring}/>')
                continue
            large = int(last - first > 180)
            inner = f"L{at(hole, last)}A{_n(hole)} {_n(hole)} 0 {large} 0 {at(hole, first)}Z" if hole else f"L{_n(x)} {_n(y)}Z"
            shapes.append(f'<path d="M{at(r, first)}A{_n(r)} {_n(r)} 0 {large} 1 {at(r, last)}{inner}" fill="{self.colour(colour)}" '
                          f'stroke="{self.colour(part.back)}" stroke-width="{part.gap}"/>')
        return "".join(shapes)

    def _picture(self, part: Picture) -> str:
        data = base64.b64encode(part.build()).decode("ascii")
        return f'<image x="{part.x}" y="{part.y}" width="{part.width}" height="{part.height}" href="data:image/png;base64,{data}"/>'


def _one_side(run: Sequence[Point], base: float, up: bool) -> list[Point]:
    """The line with everything on the other side of the base pressed onto it."""
    found: list[Point] = []
    for number, (x, y) in enumerate(run):
        if number:
            before_x, before = run[number - 1]
            if (before - base) * (y - base) < 0:
                found.append((before_x + (base - before) * (x - before_x) / (y - before), base))
        found.append((x, min(y, base) if up else max(y, base)))
    return found


__all__ = ["document"]
