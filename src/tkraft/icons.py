"""A built-in set of line icons, drawn by TKRad at any size (standard library only).

Every icon is a few strokes on a 24 unit grid, rasterised with supersampling into a PNG that Tk
shows. Nothing is bundled as a picture file, so the set has no third party licence: the drawings
are TKRad's own and are licensed under the same terms as TKRad (MIT).

    icons.names()                  # every icon name
    icons.search("arrow")          # names whose name or tags contain every word
    icons.image(root, "plus", 16, "#2060c0")      # a PhotoImage
    icons.attach(button, "plus", size=16)         # follows the widget's colours and state

``attach`` draws the icon in the widget's foreground colour (or the colour you give: ``#rrggbb``,
or a theme colour name such as ``accent``), dims it while the widget is disabled and draws it again
when the appearance, the foreground or the state changes.
"""

from __future__ import annotations

import base64
import math
import struct
import tkinter as tk
import zlib
from collections.abc import Callable, Sequence
from tkinter import ttk
from typing import Any

from . import look as look
from . import theme as theme_api

GRID = 24
STROKE = 1.75
Point = tuple[float, float]
Op = tuple[str, list[Point]]  # ("stroke" | "closed" | "fill", points)


class MissingIcon(KeyError):
    """No icon of that name is in the set."""


# -- drawing language: each helper returns one op ----------------------------------------


def _pairs(flat: Sequence[float]) -> list[Point]:
    return [(float(flat[i]), float(flat[i + 1])) for i in range(0, len(flat) - 1, 2)]


def L(*flat: float) -> Op:  # noqa: N802 - a one letter drawing language keeps the table readable
    return ("stroke", _pairs(flat))


def P(*flat: float) -> Op:  # noqa: N802
    return ("closed", _pairs(flat))


def F(*flat: float) -> Op:  # noqa: N802
    return ("fill", _pairs(flat))


def EA(cx: float, cy: float, rx: float, ry: float, a0: float = 0, a1: float = 360) -> Op:  # noqa: N802
    steps = max(6, int(abs(a1 - a0) / 7.5))
    pts = [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / steps)), cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / steps))) for i in range(steps + 1)]
    return ("closed" if abs(a1 - a0) >= 360 else "stroke", pts[:-1] if abs(a1 - a0) >= 360 else pts)


def A(cx: float, cy: float, r: float, a0: float, a1: float) -> Op:  # noqa: N802
    return EA(cx, cy, r, r, a0, a1)


def C(cx: float, cy: float, r: float) -> Op:  # noqa: N802
    return EA(cx, cy, r, r)


def E(cx: float, cy: float, rx: float, ry: float) -> Op:  # noqa: N802
    return EA(cx, cy, rx, ry)


def D(cx: float, cy: float, r: float = 1.1) -> Op:  # noqa: N802
    return ("fill", EA(cx, cy, r, r)[1])


def R(x: float, y: float, w: float, h: float, r: float = 0) -> Op:  # noqa: N802
    if r <= 0:
        return ("closed", [(x, y), (x + w, y), (x + w, y + h), (x, y + h)])
    pts: list[Point] = []
    for cx, cy, start in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        pts.extend(EA(cx, cy, r, r, start, start + 90)[1])
    return ("closed", pts)


def _star() -> Op:
    pts = []
    for i in range(10):
        radius = 9.2 if i % 2 == 0 else 4.0
        angle = math.radians(-90 + i * 36)
        pts.append((12 + radius * math.cos(angle), 12.6 + radius * math.sin(angle)))
    return ("closed", pts)


def _heart() -> Op:
    pts = []
    for i in range(48):
        t = 2 * math.pi * i / 48
        pts.append((12 + 0.52 * 16 * math.sin(t) ** 3, 11.2 - 0.5 * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))))
    return ("closed", pts)


def _gear() -> list[Op]:
    spokes = [L(12 + 6.8 * math.cos(math.radians(a)), 12 + 6.8 * math.sin(math.radians(a)), 12 + 9.2 * math.cos(math.radians(a)), 12 + 9.2 * math.sin(math.radians(a))) for a in range(0, 360, 45)]
    return [C(12, 12, 3.2), C(12, 12, 6.8), *spokes]


# Name -> (search tags, ops). Tags are lower case words people look for.
ICONS: dict[str, tuple[str, list[Op]]] = {
    "plus": ("add new create", [L(12, 5, 12, 19), L(5, 12, 19, 12)]),
    "minus": ("remove subtract less", [L(5, 12, 19, 12)]),
    "check": ("ok done tick yes accept", [L(5, 12.5, 10, 17.5, 19, 7)]),
    "close": ("x cancel remove dismiss", [L(6, 6, 18, 18), L(18, 6, 6, 18)]),
    "search": ("find magnifier lookup", [C(10.5, 10.5, 6), L(15, 15, 20, 20)]),
    "home": ("house start main", [P(4, 11, 12, 4, 20, 11), L(6, 10, 6, 20, 18, 20, 18, 10), L(10, 20, 10, 14, 14, 14, 14, 20)]),
    "settings": ("gear options preferences configure", _gear()),
    "user": ("person account profile", [C(12, 8, 4), A(12, 21, 8, 180, 360)]),
    "mail": ("email message envelope", [R(3, 5, 18, 14, 2), L(3.5, 7, 12, 13.5, 20.5, 7)]),
    "bell": ("notification alert alarm", [L(6, 17, 6, 11), A(12, 11, 6, 180, 360), L(18, 11, 18, 17), L(4.5, 17, 19.5, 17), L(10, 20, 14, 20)]),
    "star": ("favourite favorite rating bookmark", [_star()]),
    "heart": ("like love favourite", [_heart()]),
    "trash": ("delete bin remove garbage", [L(4, 7, 20, 7), L(9, 7, 9, 4, 15, 4, 15, 7), P(6, 7, 7, 20, 17, 20, 18, 7), L(10, 11, 10, 16), L(14, 11, 14, 16)]),
    "edit": ("pencil write change modify", [P(4, 20, 5, 15, 16, 4, 20, 8, 9, 19), L(14, 6, 18, 10)]),
    "save": ("floppy disk store", [R(4, 4, 16, 16, 2), L(8, 4, 8, 9, 15, 9, 15, 4), R(8, 14, 8, 6, 1)]),
    "folder": ("directory open files", [P(3, 6, 9, 6, 11, 8, 21, 8, 21, 19, 3, 19)]),
    "file": ("document page paper", [P(6, 3, 14, 3, 19, 8, 19, 21, 6, 21), L(14, 3, 14, 8, 19, 8)]),
    "copy": ("duplicate clone", [R(8, 8, 12, 12, 2), L(16, 8, 16, 6, 14, 4, 6, 4, 4, 6, 4, 14, 6, 16, 8, 16)]),
    "refresh": ("reload sync update again", [A(12, 12, 7, 40, 330), L(19.5, 4.5, 19.5, 10, 14, 10)]),
    "download": ("get save arrow down", [L(12, 4, 12, 15), L(7, 10.5, 12, 15.5, 17, 10.5), L(5, 19, 19, 19)]),
    "upload": ("send publish arrow up", [L(12, 16, 12, 5), L(7, 9.5, 12, 4.5, 17, 9.5), L(5, 19, 19, 19)]),
    "play": ("start run go", [F(8, 5, 19, 12, 8, 19)]),
    "pause": ("wait hold", [F(7, 5, 10.5, 5, 10.5, 19, 7, 19), F(13.5, 5, 17, 5, 17, 19, 13.5, 19)]),
    "stop": ("halt square end", [F(6, 6, 18, 6, 18, 18, 6, 18)]),
    "arrow_left": ("back previous west", [L(19, 12, 5, 12), L(11, 6, 5, 12, 11, 18)]),
    "arrow_right": ("forward next east", [L(5, 12, 19, 12), L(13, 6, 19, 12, 13, 18)]),
    "arrow_up": ("north increase", [L(12, 19, 12, 5), L(6, 11, 12, 5, 18, 11)]),
    "arrow_down": ("south decrease", [L(12, 5, 12, 19), L(6, 13, 12, 19, 18, 13)]),
    "chevron_left": ("back less", [L(15, 6, 9, 12, 15, 18)]),
    "chevron_right": ("forward more", [L(9, 6, 15, 12, 9, 18)]),
    "chevron_up": ("collapse", [L(6, 15, 12, 9, 18, 15)]),
    "chevron_down": ("expand dropdown", [L(6, 9, 12, 15, 18, 9)]),
    "info": ("information about details", [C(12, 12, 9), L(12, 11, 12, 17), D(12, 7.7)]),
    "warning": ("caution alert danger triangle", [P(12, 3.5, 21.5, 20, 2.5, 20), L(12, 9.5, 12, 14.5), D(12, 17.3)]),
    "error": ("problem fail wrong cross", [C(12, 12, 9), L(9, 9, 15, 15), L(15, 9, 9, 15)]),
    "help": ("question support", [C(12, 12, 9), A(12, 9.7, 3, 200, 440), L(12, 12.7, 12, 14), D(12, 17)]),
    "lock": ("secure private password closed", [R(5, 11, 14, 9, 2), L(8, 11, 8, 8), A(12, 8, 4, 180, 360), L(16, 8, 16, 11)]),
    "unlock": ("open public", [R(5, 11, 14, 9, 2), L(8, 11, 8, 8), A(12, 8, 4, 180, 330)]),
    "calendar": ("date day schedule", [R(4, 5, 16, 15, 2), L(4, 10, 20, 10), L(8, 3, 8, 7), L(16, 3, 16, 7)]),
    "clock": ("time hour watch", [C(12, 12, 9), L(12, 7, 12, 12, 15.5, 14)]),
    "print": ("printer paper", [R(3, 9, 18, 8, 2), R(7, 3, 10, 6, 1), R(7, 14, 10, 7, 1)]),
    "filter": ("funnel narrow", [P(4, 5, 20, 5, 14, 12, 14, 19, 10, 17, 10, 12)]),
    "sort": ("order arrange", [L(8, 5, 8, 19), L(5, 16, 8, 19, 11, 16), L(16, 19, 16, 5), L(13, 8, 16, 5, 19, 8)]),
    "menu": ("hamburger list navigation", [L(4, 6, 20, 6), L(4, 12, 20, 12), L(4, 18, 20, 18)]),
    "more": ("dots options overflow menu", [D(5, 12, 1.6), D(12, 12, 1.6), D(19, 12, 1.6)]),
    "link": ("chain url attach", [R(3, 9, 10, 6, 3), R(11, 9, 10, 6, 3), L(9, 12, 15, 12)]),
    "image": ("picture photo", [R(3, 5, 18, 14, 2), C(9, 10, 1.8), L(4, 18, 10, 13, 14, 16, 16, 14, 20, 18)]),
    "camera": ("photo snapshot", [R(3, 7, 18, 13, 2), L(8, 7, 9.5, 4, 14.5, 4, 16, 7), C(12, 13, 3.5)]),
    "cloud": ("weather online storage", [A(7.5, 14.5, 4.5, 90, 270), A(12, 10.5, 5.5, 200, 340), A(17, 14.5, 4.5, 270, 450), L(7.5, 19, 17, 19)]),
    "chart": ("graph statistics bars report", [L(4, 4, 4, 20, 20, 20), L(8, 17, 8, 12), L(12, 17, 12, 8), L(16, 17, 16, 13)]),
    "database": ("data storage table sql", [E(12, 6, 7, 3), EA(12, 12, 7, 3, 0, 180), EA(12, 18, 7, 3, 0, 180), L(5, 6, 5, 18), L(19, 6, 19, 18)]),
    "terminal": ("console shell command", [R(3, 5, 18, 14, 2), L(7, 10, 10, 12.5, 7, 15), L(12, 15, 16, 15)]),
    "bookmark": ("save later flag", [P(6, 3, 18, 3, 18, 21, 12, 16.5, 6, 21)]),
    "globe": ("world web internet language", [C(12, 12, 9), L(3, 12, 21, 12), E(12, 12, 4, 9)]),
    "bolt": ("flash fast power lightning", [P(13, 3, 5, 13.5, 11, 13.5, 10, 21, 19, 10.5, 13, 10.5)]),
    "eye": ("view show visible preview", [E(12, 12, 9.5, 5.5), C(12, 12, 2.5)]),
    "pin": ("keep fixed stay hold", [L(7.5, 4, 16.5, 4), P(9.5, 4, 14.5, 4, 14.5, 10.5, 18, 15, 6, 15, 9.5, 10.5), L(12, 15, 12, 21)]),
    "pin_off": ("unpin auto hide loose", [L(20, 7.5, 20, 16.5), P(20, 9.5, 20, 14.5, 13.5, 14.5, 9, 18, 9, 6, 13.5, 9.5), L(9, 12, 3, 12)]),
    "zoom_in": ("magnify larger enlarge plus", [C(10.5, 10.5, 6.5), L(15.3, 15.3, 20, 20), L(10.5, 7.5, 10.5, 13.5), L(7.5, 10.5, 13.5, 10.5)]),
    "zoom_out": ("magnify smaller reduce minus", [C(10.5, 10.5, 6.5), L(15.3, 15.3, 20, 20), L(7.5, 10.5, 13.5, 10.5)]),
    "fit": ("whole window expand fullscreen maximize", [L(4, 9, 4, 4, 9, 4), L(15, 4, 20, 4, 20, 9), L(20, 15, 20, 20, 15, 20), L(9, 20, 4, 20, 4, 15)]),
    "rotate_left": ("turn anticlockwise counterclockwise", [A(12, 12.5, 7.5, 215, 500), L(4.5, 4, 4.5, 9.5, 10, 9.5)]),
    "rotate_right": ("turn clockwise", [A(12, 12.5, 7.5, 40, 325), L(19.5, 4, 19.5, 9.5, 14, 9.5)]),
    "mirror": ("flip horizontal reflect", [L(12, 4, 12, 20), P(9, 7, 9, 17, 3, 17), F(15, 7, 15, 17, 21, 17)]),
    "pipette": ("dropper eyedropper pick colour color", [P(4, 20, 4.8, 16.2, 13, 8, 16, 11, 7.8, 19.2), L(11.5, 6.5, 17.5, 12.5), P(14.5, 9.5, 18, 4, 20, 6)]),
    # Text editing. The colour buttons of a format bar draw a stripe under text_color and highlight.
    "undo": ("back revert", [L(8, 4.5, 4, 8.5, 8, 12.5), L(4, 8.5, 14, 8.5), A(14, 13.75, 5.25, 270, 450), L(14, 19, 8, 19)]),
    "redo": ("again repeat", [L(16, 4.5, 20, 8.5, 16, 12.5), L(20, 8.5, 10, 8.5), A(10, 13.75, 5.25, 90, 270), L(10, 19, 16, 19)]),
    "bold": ("strong text format", [L(7.5, 5, 7.5, 19), L(8.5, 5, 8.5, 19), L(7.5, 5, 13, 5), A(13, 8.4, 3.4, 270, 450), L(7.5, 11.8, 14, 11.8), A(13.7, 15.4, 3.6, 270, 450), L(7.5, 19, 13.7, 19)]),
    "italic": ("slanted emphasis text format", [L(10.5, 5, 17.5, 5), L(14, 5, 10, 19), L(6.5, 19, 13.5, 19)]),
    "underline": ("line text format", [L(7, 4, 7, 10.5), A(12, 10.5, 5, 0, 180), L(17, 10.5, 17, 4), L(6, 20, 18, 20)]),
    "strikethrough": ("crossed deleted text format", [EA(12, 8, 4.5, 3.6, -25, -190), EA(12, 15.8, 4.6, 3.7, -10, 160), L(4, 12, 20, 12)]),
    "code": ("source program text format", [L(8, 7, 3, 12, 8, 17), L(16, 7, 21, 12, 16, 17), L(13.5, 5, 10.5, 19)]),
    "list_bullet": ("items points text format", [D(4.5, 6, 1.5), D(4.5, 12, 1.5), D(4.5, 18, 1.5), L(9.5, 6, 20, 6), L(9.5, 12, 20, 12), L(9.5, 18, 20, 18)]),
    "list_number": ("ordered items text format", [L(3.5, 4.8, 5.2, 3.8, 5.2, 9.2), L(3.3, 15.4, 4.8, 14.6, 6.3, 15.8, 3.4, 20, 6.6, 20), L(10.5, 6, 20, 6), L(10.5, 12, 20, 12), L(10.5, 18, 20, 18)]),
    "list_check": ("tasks todo ticked items text format", [L(3.2, 6.8, 5.2, 8.8, 9, 4.6), L(3.2, 16.8, 5.2, 18.8, 9, 14.6), L(13, 7, 20.5, 7), L(13, 17, 20.5, 17)]),
    "table": ("grid rows columns cells text format", [R(3, 5, 18, 14, 2), L(3, 9.7, 21, 9.7), L(3, 14.3, 21, 14.3), L(9, 9.7, 9, 19), L(15, 9.7, 15, 19)]),
    "quote": ("citation text format", [L(4.5, 5, 4.5, 19), L(9.5, 7, 20, 7), L(9.5, 12, 20, 12), L(9.5, 17, 16, 17)]),
    "align_left": ("paragraph text format", [L(4, 5, 20, 5), L(4, 9.7, 14, 9.7), L(4, 14.3, 20, 14.3), L(4, 19, 11, 19)]),
    "align_center": ("centre paragraph text format", [L(4, 5, 20, 5), L(7, 9.7, 17, 9.7), L(4, 14.3, 20, 14.3), L(8.5, 19, 15.5, 19)]),
    "align_right": ("paragraph text format", [L(4, 5, 20, 5), L(10, 9.7, 20, 9.7), L(4, 14.3, 20, 14.3), L(13, 19, 20, 19)]),
    "indent": ("increase level right text format", [L(4, 5, 20, 5), L(4, 19, 20, 19), L(11, 9.7, 20, 9.7), L(11, 14.3, 20, 14.3), L(4, 9, 7, 12, 4, 15)]),
    "outdent": ("decrease level left text format", [L(4, 5, 20, 5), L(4, 19, 20, 19), L(11, 9.7, 20, 9.7), L(11, 14.3, 20, 14.3), L(7, 9, 4, 12, 7, 15)]),
    "text_color": ("colour letter font text format", [L(6.5, 16, 12, 3.5, 17.5, 16), L(8.4, 11.8, 15.6, 11.8)]),
    "highlight": ("marker pen background colour text format", [P(8.5, 10.5, 15, 3.5, 19.5, 8, 12.5, 14.5), L(8.5, 10.5, 7, 16, 12.5, 14.5)]),
    "clear_format": ("remove plain text format", [L(5, 7, 5, 4.5, 17, 4.5, 17, 7), L(11, 4.5, 9, 19), L(6.5, 19, 11, 19), L(15, 14, 20.5, 19.5), L(20.5, 14, 15, 19.5)]),
}


def names() -> list[str]:
    return sorted(ICONS)


def search(query: str) -> list[str]:
    """Icon names whose name or tags contain every word of ``query`` (all names for an empty query)."""
    words = query.lower().split()
    return [name for name in names() if all(word in f"{name.replace('_', ' ')} {ICONS[name][0]}" for word in words)]


def tags(name: str) -> str:
    return ICONS[_icon(name)][0]


def _icon(name: str) -> str:
    if name not in ICONS:
        raise MissingIcon(f"no icon named {name!r}; try one of: {', '.join(names()[:8])} ...")
    return name


# -- rasterising -----------------------------------------------------------------------------


def _stamp(mask: bytearray, width: int, cx: float, cy: float, radius: float) -> None:
    top, bottom = max(0, int(cy - radius)), min(width - 1, int(cy + radius))
    for row in range(top, bottom + 1):
        offset = row + 0.5 - cy
        span = radius * radius - offset * offset
        if span < 0:
            continue
        half = math.sqrt(span)
        left, right = max(0, int(cx - half + 0.5)), min(width, int(cx + half + 0.5))
        if right > left:
            base = row * width
            mask[base + left:base + right] = b"\x01" * (right - left)


def _stroke(mask: bytearray, width: int, points: list[Point], radius: float, closed: bool) -> None:
    pts = points + points[:1] if closed else points
    if len(pts) == 1:
        _stamp(mask, width, pts[0][0], pts[0][1], radius)
    step = max(0.3, radius * 0.4)
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        length = math.hypot(x1 - x0, y1 - y0)
        count = max(1, int(length / step))
        for i in range(count + 1):
            t = i / count
            _stamp(mask, width, x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, radius)


def _fill(mask: bytearray, width: int, points: list[Point]) -> None:
    ys = [p[1] for p in points]
    for row in range(max(0, int(min(ys))), min(width - 1, int(max(ys))) + 1):
        y = row + 0.5
        crossings = []
        for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
            if (y0 <= y < y1) or (y1 <= y < y0):
                crossings.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
        crossings.sort()
        for left, right in zip(crossings[0::2], crossings[1::2]):
            a, b = max(0, int(left + 0.5)), min(width, int(right + 0.5))
            if b > a:
                mask[row * width + a:row * width + b] = b"\x01" * (b - a)


def coverage(name: str, size: int, stroke: float = STROKE) -> bytes:
    """``size`` x ``size`` alpha values (0 to 255) of the icon, antialiased."""
    ops = ICONS[_icon(name)][1]
    ss = 4 if size <= 32 else 3
    width = size * ss
    k = width / GRID
    mask = bytearray(width * width)
    radius = max(0.6, stroke * k / 2) if size >= 12 else max(0.5, stroke * k / 2 * 0.85)
    for kind, pts in ops:
        scaled = [(x * k, y * k) for x, y in pts]
        if kind == "fill":
            _fill(mask, width, scaled)
        else:
            _stroke(mask, width, scaled, radius, kind == "closed")
    out = bytearray()
    area = ss * ss
    for y in range(size):
        acc = [0] * size
        for dy in range(ss):
            line = mask[(y * ss + dy) * width:(y * ss + dy + 1) * width]
            for dx in range(ss):
                acc = [a + b for a, b in zip(acc, line[dx::ss])]
        out.extend(min(255, a * 255 // area) for a in acc)
    return bytes(out)


def _png(width: int, height: int, rgba: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + rgba[y * width * 4:(y + 1) * width * 4] for y in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


_masks: dict[tuple[str, int], bytes] = {}
_images: dict[tuple[Any, ...], tk.PhotoImage] = {}


def _hex(widget: tk.Misc, colour: str) -> tuple[int, int, int]:
    red, green, blue = widget.winfo_rgb(colour)
    return red >> 8, green >> 8, blue >> 8


def image(master: tk.Misc, name: str, size: int = 16, colour: str = "#000000", opacity: float = 1.0) -> tk.PhotoImage:
    """The icon as a ``size`` pixel PhotoImage in ``colour`` (any Tk colour). Cached."""
    size = max(8, int(size))
    key = (id(master._root()), name, size, colour, round(opacity, 2))
    found = _images.get(key)
    if found is not None:
        try:
            found.width()
            return found
        except tk.TclError:
            pass
    alpha = _masks.get((name, size))
    if alpha is None:
        alpha = _masks[(name, size)] = coverage(name, size)
    red, green, blue = _hex(master, colour)
    pixels = bytearray()
    for a in alpha:
        pixels.extend((red, green, blue, round(a * opacity)))
    picture = tk.PhotoImage(master=master, data=base64.b64encode(_png(size, size, bytes(pixels))))
    _images[key] = picture
    return picture


# -- following a widget ---------------------------------------------------------------------


def _option(widget: tk.Misc, name: str) -> str:
    try:
        return str(widget.cget(name))
    except tk.TclError:
        return ""


def _style_colour(widget: tk.Misc, state: tuple[str, ...]) -> str:
    """The text colour a ttk widget gets from its style; empty for a classic widget."""
    if not isinstance(widget, ttk.Widget):
        return ""
    style = _option(widget, "style") or widget.winfo_class()
    return str(ttk.Style(widget).lookup(style, "foreground", state) or "")


class Icon:
    """Keeps an icon on a Label or Button in step with its colour, its state and the theme."""

    def __init__(self, widget: tk.Misc, name: str, size: int = 16, colour: str = "") -> None:
        _icon(name)
        self.widget, self.name, self.size, self.colour = widget, name, size, colour
        self._busy = False
        self._shown: tk.PhotoImage | None = None
        original = widget.configure

        def configure(cnf: Any = None, **options: Any) -> Any:
            result = original(cnf, **options) if cnf is not None else original(**options)
            changed = {*options, *cnf} if isinstance(cnf, dict) else set(options)  # widget["state"] = ... is a dict
            if {"state", "style", "foreground", "fg", "background", "bg", "disabledforeground"} & changed:
                self.refresh()
            return result

        widget.configure = configure  # type: ignore[method-assign]
        widget.config = configure  # type: ignore[method-assign]
        if isinstance(widget, ttk.Widget):
            change_state = widget.state

            def state(statespec: Any = None) -> Any:
                result = change_state(statespec)
                if statespec is not None:
                    self.refresh()
                return result

            widget.state = state  # type: ignore[method-assign]
        if look is not None:
            look.follow(widget, self.refresh)  # forgotten when the widget is destroyed
        self.refresh()

    def scale(self) -> float:
        theme = theme_api.get(self.widget) if theme_api is not None else None
        return float(getattr(theme, "scale", 1.0)) if theme is not None else 1.0

    def current_colour(self) -> tuple[str, float]:
        """The colour to draw in and its opacity, for the widget as it is now."""
        widget = self.widget
        themed = isinstance(widget, ttk.Widget)
        disabled = widget.instate(["disabled"]) if themed else _option(widget, "state") == "disabled"
        base = self.colour
        theme = theme_api.get(widget) if theme_api is not None else None
        if base.startswith("@"):
            base = base[1:]
        if base and not base.startswith("#"):
            try:
                base = theme.colour(base) if theme is not None else look.colours(widget)[base]
            except Exception:  # noqa: BLE001 - not a token: leave it to Tk as a colour name
                pass
        if not base:
            base = _option(widget, "foreground") or _style_colour(widget, ()) or "#000000"
        if disabled:
            muted = _option(widget, "disabledforeground") or _style_colour(widget, ("disabled",))
            if muted and muted != base and not self.colour:
                return muted, 1.0
            return base, 0.4
        return base, 1.0

    def refresh(self) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            widget = self.widget
            if not widget.winfo_exists():
                return
            colour, opacity = self.current_colour()
            self._shown = image(widget, self.name, max(8, round(self.size * self.scale())), colour, opacity)
            options: dict[str, Any] = {"image": self._shown}
            if _option(widget, "text") and _option(widget, "compound") not in {"left", "right", "top", "bottom"}:
                options["compound"] = "left"
            widget.tk.call(widget._w, "configure", *[item for key, value in options.items() for item in (f"-{key}", value)])
        except tk.TclError:
            pass
        finally:
            self._busy = False


def attach(widget: tk.Misc, name: str, size: int = 16, colour: str = "") -> Icon:
    """Show icon ``name`` on a Label or Button and keep it matching the widget (see the module text)."""
    icon = Icon(widget, name, size, colour)
    widget._tkrad_icon = icon  # type: ignore[attr-defined]
    return icon


def refresh_all(root: tk.Misc, update: Callable[[Icon], None] | None = None) -> int:
    """Redraw every icon below ``root``; returns how many there were."""
    count = 0
    pending = [root]
    while pending:
        current = pending.pop()
        pending.extend(current.winfo_children())
        icon = getattr(current, "_tkrad_icon", None)
        if icon is not None:
            (update or Icon.refresh)(icon)
            count += 1
    return count
