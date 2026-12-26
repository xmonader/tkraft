"""Shapes with smooth edges, as Tk images. Standard library only.

Tk draws canvas shapes without antialiasing on X11 and Windows: a small circle comes out as an octagon.
This module computes the pixels itself and hands Tk a PNG with an alpha channel:

    paint.box(widget, 120, 36, radius=8, fill="#2563eb")                       # a rounded rectangle
    paint.box(widget, 300, 160, radius=12, fill="#fff", border="#ddd", shadow=12)
    paint.disc(widget, 18, fill="#fff", border="#2563eb", border_width=2)
    paint.ring(widget, 96, 10, start=-135, sweep=170, fill="#2563eb", track="#e9ecf1")
    paint.strokes(widget, 400, 200, [([(0, 9), (50, 80)], 2, "#2563eb")])      # smooth lines
    paint.polygon(widget, 24, 24, points, fill="#e8a600")

A box costs its four corners, not its area, so a card of any size takes about as long as a button.
Images are kept (the most recently used ones), and the caller has to keep the one it shows: Tk
blanks an image once Python has dropped the last reference to it.

A shadow needs room around the box: the picture of ``box(w, h, shadow=s)`` is ``shadow_pad(s)``
pixels larger on every side.

A style changes how every box is drawn (``Shape``): Windows 95 and BeOS have square or nearly square corners,
no shadows, and edges of two tones. A caller says what a box is with ``relief``: ``raised`` for something to press,
``sunken`` for something to type in or look into, ``pressed`` while it is held down. The modern style ignores it.
"""

from __future__ import annotations

import math
import struct
import tkinter as tk
import zlib
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

KEEP = 600  # images kept per application
KEEP_PIXELS = 4_000_000  # and their pixels together: two full screens
LARGEST = 32_000  # X11 ends the program when a picture has a side of 32768 or more
CLEAR = b"\x00\x00\x00\x00"
Point = tuple[float, float]
RGB = tuple[int, int, int]
Ring = tuple[RGB | None, RGB | None]  # one line of an edge: its colour at the top and left, and at the bottom and right
RELIEFS = ("", "raised", "sunken", "pressed")


@dataclass(frozen=True)
class Shape:
    """How a style draws its boxes. ``corner`` is the most a corner is rounded, in design pixels (None: as the caller asks).
    ``raised``, ``sunken`` and ``pressed`` are the lines of an edge from the outside in."""

    name: str = "modern"
    corner: float | None = None
    shadows: bool = True
    raised: tuple[Ring, ...] = ()
    sunken: tuple[Ring, ...] = ()
    pressed: tuple[Ring, ...] = ()
    group: tuple[Ring, ...] = ()  # around a card or another panel that holds controls
    trough: tuple[Ring, ...] = ()  # around the way of a scroll bar
    band: tuple[Ring, ...] = ()  # around a menu bar
    grey: bool = False  # a panel that holds controls has the grey of the window; False: the surface colour
    shades: tuple[tuple[str, float, float], ...] = ()  # relief, tint at the top, tint at the bottom: the face runs from one to the other
    focus: RGB | None = None  # the line around what has the keyboard; None: the accent colour
    main: RGB | None = None  # the line around the main button; None: the text colour
    mark: RGB | None = None  # a tick or a dot; None: the text colour
    cross: bool = False  # a chosen check box has a cross where the others have a tick
    bar: RGB | None = None  # the filled part of a progress bar; None: the accent colour
    chosen: RGB | None = None  # a chosen row, with the text colour on it; None: the accent colour with its text
    chosen_menu: RGB | None = None  # the same for the entry of a menu
    contrast: bool = False  # high contrast: the modern shapes with thicker focus lines and filled chosen rows

    @property
    def classic(self) -> bool:
        """Whether the edges have two tones, as on the desktops of the 1990s."""
        return self.corner is not None


_WHITE, _BLACK, _LIGHT, _GREY = (255, 255, 255), (0, 0, 0), (223, 223, 223), (128, 128, 128)
MODERN = Shape()
HIGH_CONTRAST = Shape(contrast=True)  # not a style of its own: the modern one while the contrast is high
WIN95 = Shape("win95", 0, False, raised=((_WHITE, _BLACK), (_LIGHT, _GREY)), sunken=((_GREY, _WHITE), (_BLACK, _LIGHT)),
              group=((_GREY, _WHITE), (_BLACK, _LIGHT)), pressed=((_BLACK, _BLACK), (_GREY, _GREY)))


def tint(colour: RGB, amount: float) -> RGB:
    """Haiku's ``tint_color``: below 1 the colour goes towards white, above 1 towards black, and 1 leaves it."""
    if amount < 1:
        return tuple(int(255 - (255 - part) * amount) for part in colour)  # type: ignore[return-value]
    return tuple(int(part * (2 - amount)) for part in colour)  # type: ignore[return-value]


# The numbers of Haiku's own drawing code (HaikuControlLook.cpp, InterfaceDefs.cpp) on its grey of 216. A control has, from the
# outside in: a faint edge that lies in, a frame of middle grey, and a bevel; its face is lighter at the top than at the bottom.
_PANEL = (216, 216, 216)
_RECESS = (tint(_PANEL, 1.0735), tint(_PANEL, 0.59))
_FRAME = (tint(_PANEL, 1.35), tint(_PANEL, 1.485))
BEOS = Shape(
    "beos", 3, False,
    raised=(_RECESS, _FRAME, (tint(_PANEL, 0.2), tint(_PANEL, 1.105))),
    sunken=(_RECESS, (tint(_PANEL, 1.40), tint(_PANEL, 1.38))),
    pressed=(_RECESS, _FRAME, (tint(_PANEL, 1.17), tint(_PANEL, 1.17))),
    group=((tint(_PANEL, 1.03), tint(_PANEL, 0.8)), (tint(_PANEL, 1.3), tint(_PANEL, 1.3)), (tint(_PANEL, 0.8), tint(_PANEL, 1.03))),
    trough=((tint(_PANEL, 1.295), tint(_PANEL, 1.295)),),
    band=((tint(_PANEL, 0.5), tint(_PANEL, 1.295)),), grey=True,
    shades=(("raised", 0.6, 1.01), ("pressed", 1.2, 1.1), ("trough", 1.10, 1.05), ("band", 0.69, 1.03)),
    focus=(0, 0, 229), main=(172, 172, 172), mark=(27, 82, 140), cross=True, bar=(50, 150, 255), chosen=(190, 190, 190), chosen_menu=(153, 153, 153))
SHAPES = {shape.name: shape for shape in (MODERN, WIN95, BEOS)}


def shape_of(widget: tk.Misc) -> Shape:
    """The shape of the style of the widget's application; the theme sets it."""
    return widget._root().__dict__.get("_tkrad_shape", MODERN)


def unit_of(widget: tk.Misc) -> int:
    """How many pixels one line of an edge is thick on this display."""
    theme = widget._root().__dict__.get("_tkrad_theme")
    return max(1, round(theme.scale)) if theme is not None else 1


# -- pixels to image --------------------------------------------------------------------------------


def png(width: int, height: int, rows: Sequence[bytes]) -> bytes:
    """A PNG from ``height`` rows of RGBA bytes."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    body = zlib.compress(b"".join([b"\x00" + row for row in rows]), 1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", body) + chunk(b"IEND", b"")


def rgb(widget: tk.Misc, colour: str) -> RGB:
    """A Tk colour as 0 to 255 parts; ``#rrggbb`` is read without asking Tk."""
    if len(colour) == 7 and colour[0] == "#":
        return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)
    red, green, blue = widget.winfo_rgb(colour)
    return red >> 8, green >> 8, blue >> 8


def _cached(widget: tk.Misc, key: tuple[Any, ...], build: Callable[[], bytes]) -> tk.PhotoImage:
    root = widget._root()
    images: OrderedDict[tuple[Any, ...], tuple[tk.PhotoImage, int]] = root.__dict__.setdefault("_tkrad_paint", OrderedDict())
    found = images.get(key)
    if found is not None:
        images.move_to_end(key)
        return found[0]
    image = tk.PhotoImage(master=root, data=build(), format="png")
    pixels = image.width() * image.height()
    images[key] = image, pixels
    total = root.__dict__["_tkrad_paint_pixels"] = root.__dict__.get("_tkrad_paint_pixels", 0) + pixels
    while len(images) > 1 and (len(images) > KEEP or total > KEEP_PIXELS):  # a widget holds on to what it shows
        total -= images.popitem(last=False)[1][1]
        root.__dict__["_tkrad_paint_pixels"] = total
    return image


def _over(top: tuple[RGB, float], below: tuple[RGB, float]) -> tuple[RGB, float]:
    """``top`` painted over ``below``; each a colour and its opacity."""
    (a, alpha), (b, beta) = top, below
    if alpha >= 1 or beta <= 0:
        return top
    if alpha <= 0:
        return below
    total = alpha + beta * (1 - alpha)
    red, green, blue = ((x * alpha + y * beta * (1 - alpha)) / total for x, y in zip(a, b))
    return (round(red), round(green), round(blue)), total


def _pixel(colour: RGB, alpha: float) -> bytes:
    return bytes((*colour, round(alpha * 255))) if alpha > 0.002 else CLEAR


def _clamp(value: float) -> float:
    return 0.0 if value < 0 else 1.0 if value > 1 else value


# -- boxes ------------------------------------------------------------------------------------------


def shadow_pad(shadow: int) -> int:
    """How many pixels a shadow of this size adds on every side."""
    return math.ceil(shadow * 1.25) if shadow > 0 else 0


def _rounded(x: float, y: float, half_w: float, half_h: float, radius: float) -> float:
    """Distance of a point (from the centre) to the edge of a rounded box; negative inside."""
    dx, dy = abs(x) - half_w + radius, abs(y) - half_h + radius
    if dx > 0 and dy > 0:
        return math.hypot(dx, dy) - radius
    return max(dx, dy) - radius


@lru_cache(maxsize=512)
def box_png(width: int, height: int, radius: float, fill: RGB | None, border: RGB | None = None, border_width: float = 1,
            shadow: int = 0, shade: float = 0.16, corners: str = "all", relief: str = "", shape: Shape = MODERN, unit: int = 1,
            across: bool = False) -> bytes:
    """The PNG of a rounded box. ``corners`` rounds ``all`` of them, or the ``left``, ``right``, ``top`` or
    ``bottom`` pair only. In a classic ``shape`` the corners are cut back, the shadow is left out (its room stays),
    and ``relief`` gives the box an edge of two tones inside its border, each line ``unit`` pixels thick. A shaded face
    runs from the top to the bottom, or ``across`` from the left to the right, as on an upright scroll bar."""
    pad = shadow_pad(shadow)
    full_w, full_h = width + 2 * pad, height + 2 * pad
    radius = max(0.0, min(radius, width / 2, height / 2))
    rings: tuple[Ring, ...] = ()
    circle = width == height and radius >= width / 2 - 0.5  # stays one in every style: a radio button, a light, a face
    if shape.classic:
        if not circle:
            radius = min(radius, (shape.corner or 0) * unit)
        shade = 0.0
        rings = getattr(shape, relief) if relief else ()
    shades = next(((top, bottom) for name, top, bottom in shape.shades if name == relief), None) if fill is not None else None
    half_w, half_h, drop = width / 2, height / 2, shadow / 4
    band = border_width if border is not None else 0.0
    if rings:
        plain = round(band)  # a border is a plain line around the two tones
        band = float(plain + len(rings) * unit)
    base = fill or border or (0, 0, 0)

    def face(column: int, row: int) -> RGB | None:
        """The fill at this place: a style may shade it from one side to the other."""
        if shades is None or fill is None:
            return fill
        share = (column - pad) / max(1, width - 1) if across else (row - pad) / max(1, height - 1)
        share = min(1.0, max(0.0, share))
        return tint(fill, shades[0] + (shades[1] - shades[0]) * share)

    def at(column: int, row: int) -> bytes:
        x, y = column + 0.5 - full_w / 2, row + 0.5 - full_h / 2
        square = (corners == "left" and x > 0) or (corners == "right" and x < 0) or (corners == "top" and y > 0) or (corners == "bottom" and y < 0)
        edge = _rounded(x, y, half_w, half_h, 0 if square else radius)
        if edge < -band - 1:
            return solid if shades is None else _pixel(face(column, row), 1.0)  # type: ignore[arg-type]
        outer, inner = _clamp(0.5 - edge), _clamp(0.5 - edge - band)
        if rings:
            left, top = column - pad, row - pad
            lit, dim = min(left, top), min(width - 1 - left, height - 1 - top)  # where they meet, the dim side wins
            depth = min(lit, dim)
            if radius and not circle:  # the lines follow the rounded corner
                depth = int(max(0.0, -edge))
            if circle:  # the lines follow the curve, lit on the upper left half
                depth, lit, dim = int(max(0.0, -edge - 0.25)), 0, int(left + top < width)
            tone = border if depth < plain else rings[(depth - plain) // unit][dim <= lit] if depth < band else face(column, row)
            return _pixel(tone, outer) if tone is not None else CLEAR
        if border is None:
            colour, alpha = base, outer if fill is not None else 0.0
        elif fill is None:
            colour, alpha = border, outer - inner
        else:
            mix = inner / outer if outer else 0.0
            colour = (round(border[0] + (fill[0] - border[0]) * mix), round(border[1] + (fill[1] - border[1]) * mix),
                      round(border[2] + (fill[2] - border[2]) * mix))
            alpha = outer
        if shadow and alpha < 1:
            far = _clamp((_rounded(x, y - drop, half_w, half_h, radius) + shadow * 0.5) / (shadow * 1.5))
            colour, alpha = _over((colour, alpha), ((0, 0, 0), shade * (1 - far) ** 2))
        return _pixel(colour, alpha)

    # Only the corners differ from pixel to pixel; between them a row or column repeats.
    reach = math.ceil(max(radius, band)) + 1 + pad
    side, end = min(reach, full_w // 2), min(reach + math.ceil(drop), full_h // 2)
    solid = _pixel(base, 1.0) if fill is not None else CLEAR
    mirrored = corners not in ("left", "right") and not rings

    def line(row: int) -> bytes:
        left = [at(column, row) for column in range(side)]
        right = left[::-1] if mirrored else [at(column, row) for column in range(full_w - side, full_w)]
        middle = full_w - 2 * side
        if shades and across:
            return b"".join(at(column, row) for column in range(full_w))
        return b"".join(left) + (at(full_w // 2, row) * middle if middle else b"") + b"".join(right)

    rows = [line(row) for row in range(end)]
    if full_h > 2 * end:
        rows += [line(row) for row in range(end, full_h - end)] if shades and not across else [line(full_h // 2)] * (full_h - 2 * end)
    if shadow or rings or corners in ("top", "bottom"):
        rows += [line(row) for row in range(full_h - end, full_h)]
    else:
        rows += rows[:end][::-1]
    return png(full_w, full_h, rows)


def box(widget: tk.Misc, width: float, height: float, radius: float = 0, fill: str = "", border: str = "", border_width: float = 1,
        shadow: int = 0, shade: float = 0.16, corners: str = "all", relief: str = "") -> tk.PhotoImage:
    """A rounded rectangle; an empty ``fill`` or ``border`` leaves that part out. ``relief`` says what the box is
    (``raised``, ``sunken`` or ``pressed``) for the styles that draw edges of two tones."""
    width, height = min(LARGEST, max(1, round(width))), min(LARGEST, max(1, round(height)))
    shape = shape_of(widget)
    unit = unit_of(widget) if shape.classic else 1
    key = ("box", width, height, round(radius, 1), fill, border, border_width, shadow, shade, corners, relief if shape.classic else "", shape.name, unit)
    return _cached(widget, key, lambda: box_png(
        width, height, radius, rgb(widget, fill) if fill else None, rgb(widget, border) if border else None, border_width, shadow, shade, corners,
        relief, shape, unit))


def corners(widget: tk.Misc, radius: int, fill: str, border: str, border_width: float) -> tuple[int, list[tk.PhotoImage]]:
    """The four corners of a rounded rectangle (top left, top right, bottom left, bottom right) and the length of their
    sides. With plain rectangles between them they make a box of any size without a new picture."""
    root = widget._root()
    kept: dict[tuple[Any, ...], tuple[int, list[tk.PhotoImage]]] = root.__dict__.setdefault("_tkrad_corners", {})
    key = (radius, fill, border, border_width, shape_of(widget).name)
    if key not in kept:
        part = radius + math.ceil(border_width) + 1
        whole, pictures = box(widget, 2 * part, 2 * part, radius, fill, border, border_width), []
        for x, y in ((0, 0), (part, 0), (0, part), (part, part)):
            picture = tk.PhotoImage(master=root, width=part, height=part)
            root.tk.call(picture, "copy", whole, "-from", x, y, x + part, y + part)
            pictures.append(picture)
        if len(kept) >= 100:
            kept.pop(next(iter(kept)))  # the oldest; the widgets hold on to what they show
        kept[key] = part, pictures
    return kept[key]


def disc(widget: tk.Misc, size: float, fill: str = "", border: str = "", border_width: float = 1, shadow: int = 0) -> tk.PhotoImage:
    return box(widget, size, size, size / 2, fill, border, border_width, shadow)


# -- rings, lines and polygons ------------------------------------------------------------------------


def ring(widget: tk.Misc, size: int, thickness: float, start: float = 0, sweep: float = 360, fill: str = "", track: str = "",
         track_start: float = 0, track_sweep: float = 360) -> tk.PhotoImage:
    """An arc with round ends on an optional track. Angles are degrees clockwise from the top."""
    size = max(3, round(size))
    key = ("ring", size, round(thickness, 1), round(start, 1), round(sweep, 1), fill, track, round(track_start, 1), round(track_sweep, 1))

    def build() -> bytes:
        middle, half = size / 2, thickness / 2
        radius = middle - half - 0.5
        arcs = []
        for colour, begin, length in ((track, track_start, track_sweep), (fill, start, sweep)):
            if colour and length:
                first = math.radians(begin if length > 0 else begin + length)
                angle = math.radians(min(360, abs(length)))
                ends = [(math.sin(a) * radius, -math.cos(a) * radius) for a in (first, first + angle)]
                arcs.append((rgb(widget, colour), first, angle, ends))
        turn = 2 * math.pi

        def pixel(x: float, y: float) -> bytes:
            away = abs(math.hypot(x, y) - radius) - half
            if away >= 0.5:
                return CLEAR
            shown: tuple[RGB, float] = ((0, 0, 0), 0.0)
            for colour, first, angle, ends in arcs:
                edge = away
                if (math.atan2(x, -y) - first) % turn > angle:
                    edge = min(math.hypot(x - ends[0][0], y - ends[0][1]), math.hypot(x - ends[1][0], y - ends[1][1])) - half
                shown = _over((colour, _clamp(0.5 - edge)), shown)
            return _pixel(*shown)

        def chord(distance: float, y: float) -> float:
            return math.sqrt(distance * distance - y * y) if distance > abs(y) else 0.0

        rows = []
        for row in range(size):
            y = row + 0.5 - middle
            outside, hole = chord(radius + half + 0.5, y), chord(radius - half - 0.5, y)
            solid = chord(radius - half + 0.5, y) + 1e-6, chord(radius + half - 0.5, y) - 1e-6  # full colour from here to there
            cuts = []  # where the colour changes inside the solid part: the ends of the arcs and their round caps
            for _colour, first, angle, ends in arcs:
                for ray, (end_x, end_y) in zip((first, first + angle), ends):
                    if abs(y - end_y) <= half + 1:
                        cuts.append((end_x - half - 1, end_x + half + 1))
                    if abs(math.cos(ray)) < 1e-9:
                        if abs(y) <= 1:
                            cuts.append((-size, size))
                    elif y * math.cos(ray) < 0:
                        cross = -y * math.tan(ray)
                        cuts.append((cross - 1, cross + 1))
            line, column = [], 0
            while column < size:
                x = column + 0.5 - middle
                if abs(x) >= outside or abs(x) < hole - 1:
                    stop = -outside if x <= -outside else size if x >= outside else hole - 1
                    piece = CLEAR
                elif solid[0] <= abs(x) <= solid[1] and not any(low <= x <= high for low, high in cuts):
                    stop = min([solid[1] if x > 0 else -solid[0], *(low for low, _high in cuts if low > x)])
                    piece = pixel(x, y)
                else:
                    stop, piece = x, pixel(x, y)
                count = min(size - column, max(1, math.floor(stop - x)))
                line.append(piece * count)
                column += count
            rows.append(b"".join(line))
        return png(size, size, rows)

    return _cached(widget, key, build)


Stroke = tuple[Sequence[Point], float, str]


def _stroke(cover: dict[int, dict[int, float]], points: Sequence[Point], thickness: float, width: int, height: int) -> None:
    """Add the coverage of a line with round joins; only pixels near the line are looked at."""
    half = max(thickness, 1) / 2
    strength = min(1.0, thickness)
    if len(points) == 1:
        points = [points[0], points[0]]
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        dx, dy = x2 - x1, y2 - y1
        square = dx * dx + dy * dy
        length = math.sqrt(square)
        for row in range(max(0, math.floor(min(y1, y2) - half - 1)), min(height, math.ceil(max(y1, y2) + half + 1))):
            y = row + 0.5
            low, high = min(x1, x2), max(x1, x2)
            if dy and length:  # the part of the row that the slanted band crosses
                centre = x1 + (y - y1) * dx / dy
                reach = (half + 1) * length / abs(dy)
                low, high = max(low, centre - reach), min(high, centre + reach)
            line = cover.setdefault(row, {})
            for column in range(max(0, math.floor(low - half - 1)), min(width, math.ceil(high + half + 1))):
                x = column + 0.5
                t = _clamp(((x - x1) * dx + (y - y1) * dy) / square) if square else 0.0
                part = _clamp(half + 0.5 - math.hypot(x - x1 - t * dx, y - y1 - t * dy)) * strength
                if part > line.get(column, 0.0):
                    line[column] = part


def _fill(cover: dict[int, dict[int, float]], points: Sequence[Point], width: int, height: int, samples: int = 4) -> None:
    """Add the coverage of a polygon: exact along a row, ``samples`` lines per pixel down it (even-odd rule)."""
    edges = [(a, b) for a, b in zip(points, [*points[1:], points[0]]) if a[1] != b[1]]
    top, bottom = min(p[1] for p in points), max(p[1] for p in points)
    for row in range(max(0, math.floor(top)), min(height, math.ceil(bottom))):
        line = cover.setdefault(row, {})
        for sample in range(samples):
            y = row + (sample + 0.5) / samples
            cross = sorted(a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1]) for a, b in edges if (a[1] <= y) != (b[1] <= y))
            for left, right in zip(cross[::2], cross[1::2]):
                left, right = max(0.0, left), min(float(width), right)
                for column in range(math.floor(left), math.ceil(right)):
                    line[column] = line.get(column, 0.0) + (min(right, column + 1) - max(left, column)) / samples


def _layers(width: int, height: int, layers: Sequence[tuple[RGB, float, dict[int, dict[int, float]]]]) -> bytes:
    empty = CLEAR * width
    rows = []
    for row in range(height):
        parts = [(colour, opacity, cover[row]) for colour, opacity, cover in layers if cover.get(row)]
        if not parts:
            rows.append(empty)
            continue
        line = bytearray(empty)
        shown: dict[int, tuple[RGB, float]] = {}
        for colour, opacity, cover in parts:
            for column, part in cover.items():
                top = (colour, min(1.0, part) * opacity)
                shown[column] = _over(top, shown[column]) if column in shown else top
        for column, (colour, alpha) in shown.items():
            line[column * 4:column * 4 + 4] = _pixel(colour, alpha)
        rows.append(bytes(line))
    return png(width, height, rows)


def strokes(widget: tk.Misc, width: int, height: int, lines: Sequence[Stroke]) -> tk.PhotoImage:
    """Lines with round joins and ends, each ``(points, thickness, colour)``, in one picture."""
    width, height = max(1, round(width)), max(1, round(height))
    key = ("strokes", width, height, tuple((tuple(points), thickness, colour) for points, thickness, colour in lines))
    return _cached(widget, key, lambda: strokes_png(widget, width, height, lines))


def strokes_png(widget: tk.Misc, width: int, height: int, lines: Sequence[Stroke]) -> bytes:
    layers = []
    for points, thickness, colour in lines:
        cover: dict[int, dict[int, float]] = {}
        _stroke(cover, points, thickness, width, height)
        layers.append((rgb(widget, colour), 1.0, cover))
    return _layers(width, height, layers)


def polygon(widget: tk.Misc, width: int, height: int, points: Sequence[Point], fill: str = "", outline: str = "", thickness: float = 1,
            opacity: float = 1.0) -> tk.PhotoImage:
    """A closed shape with an optional outline; ``opacity`` is the fill's."""
    width, height = max(1, round(width)), max(1, round(height))
    points = tuple(points)
    key = ("polygon", width, height, points, fill, outline, thickness, opacity)

    def build() -> bytes:
        layers = []
        if fill and len(points) > 2:
            inside: dict[int, dict[int, float]] = {}
            _fill(inside, points, width, height)
            layers.append((rgb(widget, fill), opacity, inside))
        if outline and points:
            edge: dict[int, dict[int, float]] = {}
            _stroke(edge, [*points, points[0]], thickness, width, height)
            layers.append((rgb(widget, outline), 1.0, edge))
        return _layers(width, height, layers)

    return _cached(widget, key, build)


def outside_disc(widget: tk.Misc, size: int, colour: str) -> tk.PhotoImage:
    """``colour`` everywhere but in the circle that fits the square: laid over a photo it makes it round."""
    size = max(1, round(size))

    def build() -> bytes:
        ink, middle = rgb(widget, colour), size / 2
        return png(size, size, [
            b"".join(_pixel(ink, _clamp(0.5 + math.hypot(column + 0.5 - middle, row + 0.5 - middle) - middle)) for column in range(size))
            for row in range(size)])

    return _cached(widget, ("outside", size, colour), build)


# -- the parts of the ttk skin ------------------------------------------------------------------------


def toggle_png(widget: tk.Misc, size: int, gap: int, kind: str, fill: str, border: str, border_width: float, mark: str = "") -> bytes:
    """A check box or radio button with ``gap`` clear pixels at its right. ``mark`` is the colour of the
    tick or the dot; with a leading minus sign it is the dash of a mixed check box."""
    ink = rgb(widget, mark.lstrip("-")) if mark else None
    shape = shape_of(widget)
    return _toggle(size, gap, kind, rgb(widget, fill), rgb(widget, border), border_width, ink, mark[:1] == "-", shape, unit_of(widget) if shape.classic else 1)


@lru_cache(maxsize=128)
def _toggle(size: int, gap: int, kind: str, inside: RGB, edge: RGB, border_width: float, ink: RGB | None, mixed: bool,
            shape: Shape = MODERN, unit: int = 1) -> bytes:
    radius = size / 2 if kind == "radio" else 0.0 if shape.classic else size * 0.28
    rings = shape.sunken if shape.classic else ()
    cover: dict[int, dict[int, float]] = {}
    if ink is not None:
        thick = max(1.5, size * 0.12)
        if kind == "radio":
            _stroke(cover, [(size / 2, size / 2)], size * 0.42, size, size)
        elif shape.cross and not mixed:
            for line in ([(size * 0.28, size * 0.28), (size * 0.72, size * 0.72)], [(size * 0.28, size * 0.72), (size * 0.72, size * 0.28)]):
                _stroke(cover, line, max(2.0, size / 5), size, size)
        elif mixed:
            _stroke(cover, [(size * 0.28, size / 2), (size * 0.72, size / 2)], thick, size, size)
        else:
            _stroke(cover, [(size * 0.26, size * 0.52), (size * 0.43, size * 0.69), (size * 0.75, size * 0.34)], thick, size, size)
    rows = []
    for row in range(size):
        line = []
        for column in range(size):
            far = _rounded(column + 0.5 - size / 2, row + 0.5 - size / 2, size / 2, size / 2, radius)
            inner = _clamp(0.5 - far - border_width)
            shown = (inside, 1.0) if inner >= 1 else _over((inside, inner), (edge, _clamp(0.5 - far)))
            if rings:  # the box lies in: the lines of its edge by their depth, shaded at the top and left
                depth = int(max(0.0, -far - 0.25) // unit) if kind == "radio" else min(column, row, size - 1 - column, size - 1 - row) // unit
                dim = column + row >= size if kind == "radio" else min(size - 1 - column, size - 1 - row) <= min(column, row)
                tone = rings[depth][dim] if depth < len(rings) else None
                shown = (tone or inside, _clamp(0.5 - far))
            part = cover.get(row, {}).get(column, 0.0)
            line.append(_pixel(*(_over((ink, part), shown) if part and ink else shown)))
        rows.append(b"".join(line) + CLEAR * gap)
    return png(size + gap, size, rows)


def track_png(widget: tk.Misc, thickness: int, across: int, horizontal: bool, colour: str) -> bytes:
    """The line a slider runs on: ``thickness`` pixels in the middle of ``across``."""
    long = 48
    ink = rgb(widget, colour)
    first = (across - thickness) // 2
    flat = []
    for row in range(across):
        near = first <= row < first + thickness
        line = []
        for column in range(long):
            edge = _rounded(column + 0.5 - long / 2, row + 0.5 - first - thickness / 2, long / 2, thickness / 2, thickness / 2) if near else 1.0
            line.append(_pixel(ink, _clamp(0.5 - edge)))
        flat.append(line)
    if horizontal:
        return png(long, across, [b"".join(line) for line in flat])
    return png(across, long, [b"".join(flat[row][column] for row in range(across)) for column in range(long)])


def thumb_png(widget: tk.Misc, across: int, length: int, inset: int, horizontal: bool, colour: str) -> bytes:
    """The handle of a scroll bar: a pill ``inset`` pixels in from the bar's sides."""
    ink = rgb(widget, colour)
    width, height = (length, across) if horizontal else (across, length)
    pad_x, pad_y = (1, inset) if horizontal else (inset, 1)
    radius = (across - 2 * inset) / 2
    return png(width, height, [
        b"".join(_pixel(ink, _clamp(0.5 - _rounded(column + 0.5 - width / 2, row + 0.5 - height / 2, width / 2 - pad_x, height / 2 - pad_y, radius)))
                 for column in range(width)) for row in range(height)])


def underline_png(widget: tk.Misc, width: int, height: int, thickness: int, colour: str, back: str) -> bytes:
    """A flat area with a line along its lower edge."""
    line, clear = _pixel(rgb(widget, colour), 1.0) * width, _pixel(rgb(widget, back), 1.0) * width
    return png(width, height, [clear] * (height - thickness) + [line] * thickness)


__all__ = ["BEOS", "MODERN", "SHAPES", "WIN95", "Shape", "box", "box_png", "disc", "outside_disc", "png", "polygon", "rgb", "ring", "shadow_pad",
           "shape_of", "strokes", "strokes_png", "tint"]
