"""Documents that flow over pages: headings, paragraphs, lists, tables and pictures. Standard library only.

    report = Document(title="Sales in March", header="{title}", footer="{page} / {pages}")
    report.heading("Sales in March")
    report.paragraph(["The north sold ", {"text": "1 204 units", "bold": True}, ", more than ever."])
    report.bullets(["Prices went up on the 12th", "Two new shops"])
    report.table(["Shop", {"title": "Units", "align": "right"}], [["Cairo", 804], ["Giza", 400]])
    report.save("sales.pdf")

    Document.from_markdown(text), Document.from_text(text), Document.from_model(grid), Document.from_blocks(blocks)

``layout()`` places everything once and records what to draw on each page. The PDF and the preview on the screen
(``printing.PrintPreview``) are both drawn from that record, so lines and pages break at the same places in both.
It needs no display and may run in a worker thread.

A text is a string or a list of runs. A run is a string or a dictionary with ``text`` and any of ``bold``, ``italic``,
``underline``, ``strike``, ``code``, ``colour``, ``highlight``, ``size``, ``family`` and ``link``. Lengths are points; ``pdf.mm`` converts.
``header`` and ``footer`` are a text or three texts (left, middle, right) in which ``{page}``, ``{pages}``, ``{title}`` and
``{date}`` are filled in.

Text runs from left to right only: Arabic, Hebrew and other scripts that need shaping are out of scope (see ``pdf``).
"""

from __future__ import annotations

import base64
import binascii
import datetime
import math
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import pdf, rich_format

ALIGNS = ("left", "center", "right", "justify")
RUN_KEYS = ("text", "bold", "italic", "underline", "strike", "code", "colour", "color", "highlight", "size", "family", "link")
BLOCK_TYPES = ("paragraph", "heading", "bullet", "number", "check", "quote", "code", "rule", "image")
LINKS = ("http", "https", "mailto")
INK, MUTED, RULE, SHADE, LINK = "#1f2328", "#59636e", "#d1d9e0", "#f3f5f7", "#0b57d0"
HEADINGS = {1: 2.0, 2: 1.5, 3: 1.25, 4: 1.1, 5: 1.0, 6: 0.9}
LEADING = 1.4  # the height of a line for a text size of 1
CELL_X, CELL_Y = 6.0, 4.0
LEAST_AREA = 72.0  # an inch: less room for the text than this is a mistake in the margins
FIELD = re.compile(r"\{(page|pages|title|date)\}")
Check = Callable[[], Any]

# -- what is drawn -----------------------------------------------------------------------------------------------


@dataclass(slots=True)
class TextOp:
    """One piece of a line in one font. ``y`` is the baseline; ``angle`` turns it counter-clockwise."""

    x: float
    y: float
    text: str
    font: pdf.Font
    size: float
    colour: str
    width: float
    angle: float = 0


@dataclass(slots=True)
class BoxOp:
    """A rectangle, also used for every straight rule."""

    x: float
    y: float
    width: float
    height: float
    fill: str = ""
    outline: str = ""
    line: float = 1
    radius: float = 0


@dataclass(slots=True)
class PathOp:
    """A line through points, or with ``closed`` a shape."""

    points: list[tuple[float, float]]
    fill: str = ""
    outline: str = ""
    line: float = 1
    closed: bool = False


@dataclass(slots=True)
class ImageOp:
    x: float
    y: float
    width: float
    height: float
    image: pdf.Image


@dataclass(slots=True)
class LinkOp:
    x: float
    y: float
    width: float
    height: float
    url: str


Op = TextOp | BoxOp | PathOp | ImageOp | LinkOp


def moved(op: Op, x: float, y: float, scale: float = 1) -> Op:
    """A copy of an operation, scaled around the origin and then moved."""
    if isinstance(op, PathOp):
        return replace(op, points=[(x + px * scale, y + py * scale) for px, py in op.points], line=op.line * scale)
    new = replace(op, x=x + op.x * scale, y=y + op.y * scale, width=op.width * scale)
    if isinstance(new, TextOp):
        new.size *= scale
    else:
        new.height *= scale
        if isinstance(new, BoxOp):
            new.line, new.radius = new.line * scale, new.radius * scale
    return new


@dataclass
class Layout:
    """The pages of a document: what is drawn on each, in order. All pages have one size."""

    width: float
    height: float
    title: str = ""
    author: str = ""
    pages: list[list[Op]] = field(default_factory=list)

    def to_pdf(self, pages: Sequence[int] | None = None, copies: int = 1) -> bytes:
        """The PDF of these pages (numbers from 1; all of them without), repeated ``copies`` times."""
        book = pdf.Pdf(title=self.title, author=self.author)
        for _copy in range(copies):
            for number in pages if pages is not None else range(1, len(self.pages) + 1):
                _draw(book.add_page((self.width, self.height)), self.pages[number - 1])
        return book.to_bytes()


def _draw(page: pdf.Page, ops: Iterable[Op]) -> None:
    for op in ops:
        if isinstance(op, TextOp):
            page.glyphs(op.x, op.y, op.text, op.font, op.size, op.colour, op.angle)
        elif isinstance(op, BoxOp):
            page.round_rect(op.x, op.y, op.width, op.height, op.radius, op.fill, op.outline, op.line)
        elif isinstance(op, PathOp):
            page.polygon(op.points, op.fill, op.outline, op.line, op.closed)
        elif isinstance(op, ImageOp):
            page.image(op.x, op.y, op.width, op.height, op.image)
        else:
            page.link(op.x, op.y, op.width, op.height, op.url)


# -- text --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Style:
    """How a run looks."""

    family: str = "Helvetica"
    size: float = 10.5
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    colour: str = INK
    highlight: str = ""
    link: str = ""

    def width(self, text: str) -> float:
        return pdf.fonts.width(text, self.family, self.size, self.bold, self.italic)


Run = tuple[str, Style]


def _size(value: Any, name: str = "size") -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 1 <= value <= 1000:
        raise ValueError(f"{name} must be a number from 1 to 1000, not {value!r}")
    return float(value)


def _flag_colour(value: Any, name: str) -> str:
    if not value:
        return ""
    return "#{:02x}{:02x}{:02x}".format(*pdf.rgb(value, name))


def safe_link(url: Any) -> str:
    """The address when it may be opened from a document (web and mail), else an empty text."""
    text = str(url or "").strip()
    try:
        return text if urlsplit(text).scheme.lower() in LINKS else ""
    except ValueError:
        return ""


def runs_of(content: Any, base: Style, name: str = "text", strict: bool = True) -> list[Run]:
    """The runs of a text. ``strict`` refuses a key that no run has."""
    if content is None:
        return []
    if isinstance(content, str | dict) or not isinstance(content, Iterable):
        content = [content]
    found: list[Run] = []
    for run in content:
        if run is None:
            continue
        if not isinstance(run, dict):
            found.append((str(run), base))
            continue
        unknown = sorted(set(run) - set(RUN_KEYS), key=str)
        if unknown and strict:
            raise ValueError(f"{name}: a run has no {unknown[0]!r}; it has {', '.join(RUN_KEYS)}")
        link = safe_link(run.get("link"))
        colour = _flag_colour(run.get("colour") or run.get("color"), "colour") or (LINK if link else base.colour)
        code = bool(run.get("code"))
        size = _size(run["size"]) if run.get("size") else base.size * (0.92 if code and base.family != "Courier" else 1)
        text = run.get("text")
        found.append(("" if text is None else str(text), Style(
            str(run.get("family") or ("Courier" if code else base.family)), size, base.bold or bool(run.get("bold")), base.italic or bool(run.get("italic")),
            base.underline or bool(run.get("underline")) or bool(link), base.strike or bool(run.get("strike")), colour,
            _flag_colour(run.get("highlight"), "highlight") or (SHADE if code and base.family != "Courier" else base.highlight), link)))
    return found


@dataclass(slots=True)
class Line:
    """A line of text that has been broken: its pieces and its size."""

    pieces: list[tuple[str, Style, float]]
    width: float
    size: float
    last: bool = True  # the last of its paragraph: it is not stretched


_CJK = "\u1100-\u11ff\u2e80-\u2fdf\u3040-\u30ff\u3100-\u31ff\u3400-\u9fff\ua960-\ua97f\uac00-\ud7ff\uf900-\ufaff\uff00-\uffef\U00020000-\U0003ffff"
_CLOSING = "\u3001\u3002\u30fb\u3009\u300b\u300d\u300f\u3011\u3015\u3017\uff01\uff09\uff0c\uff0e\uff1a\uff1b\uff1f\uff3d\uff5d"
_PARTS = re.compile(rf"\n|[ \t\u3000]+|[{_CJK}][{_CLOSING}]*|(?:(?![{_CJK}])[^ \t\n\u3000])+")
_AFTER_DASH = re.compile(r"(?<=[^\W\d_][-\u2013\u2014/])(?=[^\W\d_])")


def break_lines(runs: Sequence[Run], width: float, size: float) -> list[Line]:
    """Break runs into lines of at most ``width``. ``size`` is the text size of a line with nothing on it."""
    if len(runs) == 1:  # most cells of a table: one text that fits
        text, style = runs[0]
        if "\n" not in text and "\t" not in text and "\r" not in text:
            wide = style.width(text)
            if wide <= width:
                return [Line([(text, style, wide)] if text else [], wide, style.size)]
    lines: list[Line] = []
    pieces: list[tuple[str, Style, float]] = []
    used, blank = 0.0, runs[-1][1].size if runs else size

    def finish(last: bool) -> None:
        nonlocal pieces, used
        while pieces and not pieces[-1][0].strip(" ") and (len(pieces) > 1 or not last):
            used -= pieces.pop()[2]
        lines.append(Line(pieces, used, max((style.size for _text, style, _wide in pieces), default=blank), last))
        pieces, used = [], 0.0

    for group in _groups(runs):
        text = group[0][0]
        if text == "\n":
            blank = group[0][1].size
            finish(True)
            continue
        wide = sum(piece[2] for piece in group)
        if text.isspace() and text != "\u3000":
            if pieces or not lines or lines[-1].last:  # the space at which a line was broken is not shown
                pieces += group
                used += wide
            continue
        if used + wide > width + 0.01 and any(not piece[0].isspace() for piece in pieces):
            finish(False)
        for piece in group:
            for part in _fitting(piece, width, used):
                if part is None:
                    finish(False)
                else:
                    pieces.append(part)
                    used += part[2]
    finish(True)
    return lines


def _groups(runs: Sequence[Run]) -> Iterable[list[tuple[str, Style, float]]]:
    """Spaces, line ends and the pieces that must stay on one line."""
    group: list[tuple[str, Style, float]] = []
    for text, style in runs:
        first = True
        for match in _PARTS.finditer(text.replace("\r\n", "\n").replace("\r", "\n")):
            part = match.group()
            if part[0] in " \t\n\u3000":
                if group:
                    yield group
                    group = []
                part = part.replace("\t", "    ")
                yield [(part, style, 0.0 if part == "\n" else style.width(part))]
                first = False
                continue
            for number, word in enumerate(_AFTER_DASH.split(part)):
                joined = first and not number and group and not re.match(rf"[{_CJK}]", word)
                if group and not joined:
                    yield group
                    group = []
                group.append((word, style, style.width(word)))
                first = False
    if group:
        yield group


def _fitting(piece: tuple[str, Style, float], width: float, used: float) -> Iterable[tuple[str, Style, float] | None]:
    """A piece, cut where it is wider than a whole line; None stands for a new line."""
    text, style, wide = piece
    start = 0
    while start < len(text):
        room = width - used
        if wide <= room + 0.01:
            yield text[start:], style, wide
            return
        low, high = 0, 32  # the most characters that fit; never the whole text at once, which can be very long
        while high < len(text) - start and style.width(text[start:start + high]) <= room:
            low, high = high, 2 * high
        high = min(high, len(text) - start)
        while low < high:
            middle = (low + high + 1) // 2
            if style.width(text[start:start + middle]) <= room:
                low = middle
            else:
                high = middle - 1
        if not low and used > 0:
            yield None
            used = 0.0
            continue
        part = text[start:start + max(1, low)]  # a letter wider than the line has to go somewhere
        length = style.width(part)
        yield part, style, length
        start += len(part)
        wide -= length
        if start < len(text):
            yield None
            used = 0.0


def draw_line(ops: list[Op], line: Line, x: float, top: float, width: float, align: str, leading: float) -> None:
    """Record a line whose box starts at ``x``, ``top``."""
    tall = line.size * leading
    base = top + (tall - line.size) / 2 + line.size * 0.79
    spare, stretch = width - line.width, 0.0
    if align == "right":
        x += spare
    elif align == "center":
        x += spare / 2
    elif align == "justify" and not line.last and spare > 0:
        spaces = sum(len(text) for text, _style, _wide in line.pieces if text.isspace())
        stretch = spare / spaces if spaces else 0.0
    joined: list[tuple[str, Style, float]] = []
    for text, style, wide in line.pieces:
        if text.isspace():
            wide += stretch * len(text)
        if joined and joined[-1][1] == style and not stretch:
            before = joined[-1]
            joined[-1] = (before[0] + text, style, before[2] + wide)
        else:
            joined.append((text, style, wide))
    number, start = 0, x
    while number < len(joined):  # decorations run through the words of one style
        style, wide, first = joined[number][1], 0.0, number
        while number < len(joined) and joined[number][1] == style:
            wide += joined[number][2]
            number += 1
        if style.highlight:
            ops.append(BoxOp(start, base - 0.92 * style.size, wide, 1.18 * style.size, style.highlight, radius=1.5))
        at = start
        for text, _style, part in joined[first:number]:
            if not text.isspace():
                _draw_text(ops, text, style, at, base)
            at += part
        thick = max(0.4, style.size / 18)
        if style.underline:
            ops.append(BoxOp(start, base + style.size * 0.11, wide, thick, style.colour))
        if style.strike:
            ops.append(BoxOp(start, base - style.size * 0.27, wide, thick, style.colour))
        if style.link:
            ops.append(LinkOp(start, base - 0.92 * style.size, wide, 1.18 * style.size, style.link))
        start += wide


def _draw_text(ops: list[Op], text: str, style: Style, x: float, base: float) -> None:
    for font, part in pdf.fonts.split(text, style.family, style.bold, style.italic):
        wide = font.width(part, style.size)
        ops.append(TextOp(x, base, part, font, style.size, style.colour, wide))
        x += wide


# -- the flow over the pages -------------------------------------------------------------------------------------


class _Flow:
    """Where the next thing goes."""

    def __init__(self, left: float, width: float, top: float, bottom: float, check: Check | None) -> None:
        self.left, self.width, self.top, self.bottom = left, width, top, bottom
        self.check = check or (lambda: None)
        self.pages: list[list[Op]] = [[]]
        self.y, self.fresh = top, True  # fresh: nothing is on this page yet

    @property
    def ops(self) -> list[Op]:
        return self.pages[-1]

    @property
    def room(self) -> float:
        return self.bottom - self.y

    @property
    def tall(self) -> float:
        return self.bottom - self.top

    def new_page(self) -> None:
        self.check()
        self.pages.append([])
        self.y, self.fresh = self.top, True

    def used(self, height: float) -> None:
        self.y += height
        self.fresh = False


class _Block:
    before = after = 0.0  # space above and below; between two blocks the larger one counts
    keep = False  # stays on the page of what follows it

    def lead(self, flow: _Flow) -> float:
        """How much of it must be on a page with the heading above it."""
        return 0.0

    def place(self, flow: _Flow) -> None:
        raise NotImplementedError


class _Text(_Block):
    """A paragraph, a heading, an item of a list, a quote or a piece of code."""

    def __init__(self, runs: list[Run], base: Style, align: str = "left", indent: float = 0, before: float = 0, after: float = 0, leading: float = LEADING,
                 keep: bool = False, marker: str = "", mark: str = "", bar: bool = False, shade: bool = False) -> None:
        self.runs, self.base, self.align, self.indent = runs, base, align, indent
        self.before, self.after, self.leading, self.keep = before, after, leading, keep
        self.marker, self.mark = marker, mark  # a text, or a box: "open" or "done"
        self.bar, self.shade, self.pad = bar, shade, 8.0 if shade else 0.0
        self._lines: tuple[float, list[Line]] = (-1, [])

    def lines(self, flow: _Flow) -> list[Line]:
        width = max(12.0, flow.width - self.indent - 2 * self.pad)
        if self._lines[0] != width:
            self._lines = (width, break_lines(self.runs, width, self.base.size))
        return self._lines[1]

    def lead(self, flow: _Flow) -> float:
        lines = self.lines(flow)
        few = lines if self.keep or len(lines) < 4 else lines[:2]
        return sum(line.size for line in few) * self.leading + 2 * self.pad

    def place(self, flow: _Flow) -> None:
        lines, at = self.lines(flow), 0
        while at < len(lines):
            count, height, room = 0, 0.0, flow.room - 2 * self.pad
            for line in lines[at:]:
                height += line.size * self.leading
                if height > room + 0.01:
                    break
                count += 1
            left = len(lines) - at
            if count < left and not flow.fresh:
                # No single line of a paragraph alone at the end or at the start of a page.
                if left - count == 1 and count > 1:
                    count -= 1
                if count == 1 and not at or left <= 3 and not at and not self.shade:
                    count = 0
            if not count:
                if not flow.fresh:
                    flow.new_page()
                    continue
                count = 1  # a line taller than the page
            self._put(flow, lines[at:at + count], not at)
            at += count
            if at < len(lines):
                flow.new_page()

    def _put(self, flow: _Flow, lines: list[Line], first: bool) -> None:
        x, top, width = flow.left + self.indent, flow.y, flow.width - self.indent
        height = sum(line.size for line in lines) * self.leading + 2 * self.pad
        if self.shade:
            flow.ops.append(BoxOp(x, top, width, height, SHADE, radius=4))
        if self.bar:
            flow.ops.append(BoxOp(x - 12, top, 2.5, height, RULE))
        if first and (self.marker or self.mark):
            self._put_marker(flow.ops, x, top, lines[0].size)
        y = top + self.pad
        for line in lines:
            draw_line(flow.ops, line, x + self.pad, y, width - 2 * self.pad, self.align, self.leading)
            y += line.size * self.leading
        flow.used(height)

    def _put_marker(self, ops: list[Op], x: float, top: float, size: float) -> None:
        if self.marker:
            wide = self.base.width(self.marker)
            draw_line(ops, Line([(self.marker, replace(self.base, bold=False, italic=False), wide)], wide, size), x - 6 - wide, top, wide, "left", self.leading)
            return
        side = self.base.size * 0.88
        left, high = x - 6 - side, top + (size * self.leading - side) / 2
        done = self.mark == "done"
        ops.append(BoxOp(left, high, side, side, LINK if done else "", LINK if done else MUTED, 0.8, 1.8))
        if done:
            ops.append(PathOp([(left + side * a, high + side * b) for a, b in ((0.24, 0.53), (0.43, 0.72), (0.77, 0.31))], outline="#ffffff", line=1.2))


class _Rule(_Block):
    before = after = 10.0

    def __init__(self, colour: str, width: float) -> None:
        self.colour, self.thick = colour, width

    def place(self, flow: _Flow) -> None:
        if flow.room < self.thick and not flow.fresh:
            flow.new_page()
        flow.ops.append(BoxOp(flow.left, flow.y, flow.width, self.thick, self.colour))
        flow.used(self.thick)


class _Space(_Block):
    def __init__(self, height: float) -> None:
        self.height = height

    def place(self, flow: _Flow) -> None:
        if self.height > flow.room:
            flow.new_page()  # it has done its work: the next page starts at the top
        else:
            flow.used(self.height)


class _PageBreak(_Block):
    def place(self, flow: _Flow) -> None:
        flow.new_page()


class _Drawing(_Block):
    """A picture, or recorded operations, in a box that is made smaller when it does not fit."""

    before = after = 8.0

    def __init__(self, ops: list[Op], width: float, height: float, align: str) -> None:
        self.ops, self.width, self.height, self.align = ops, width, height, align

    def _scale(self, flow: _Flow) -> float:
        return min(1.0, flow.width / self.width, flow.tall / self.height)

    def lead(self, flow: _Flow) -> float:
        return self.height * self._scale(flow)

    def place(self, flow: _Flow) -> None:
        scale = self._scale(flow)
        if self.height * scale > flow.room + 0.01 and not flow.fresh:
            flow.new_page()
        spare = flow.width - self.width * scale
        x = flow.left + {"left": 0.0, "center": spare / 2, "right": spare}[self.align]
        flow.ops.extend(moved(op, x, flow.y, scale) for op in self.ops)
        flow.used(self.height * scale)


class _Table(_Block):
    """Rows under a heading that is repeated on every page."""

    before = after = 8.0

    def __init__(self, titles: list[list[Run]], rows: list[list[list[Run]]], aligns: list[str], widths: list[float], base: Style, stretch: bool,
                 total: bool = False) -> None:
        self.titles, self.rows, self.aligns, self.fixed, self.base, self.stretch, self.total = titles, rows, aligns, widths, base, stretch, total
        self.headed = any(text for title in titles for text, _style in title)
        self._sized: tuple[float, list[float]] = (-1, [])

    def widths(self, flow: _Flow) -> list[float]:
        if self._sized[0] != flow.width:
            self._sized = (flow.width, self._share(flow))
        return self._sized[1]

    def _share(self, flow: _Flow) -> list[float]:
        """The width of each column: what its text needs, and when that is too much, a fair part of the page."""
        least, natural = [], []
        cap = flow.width / max(1, len(self.titles))
        for number, title in enumerate(self.titles):
            flow.check()
            if self.fixed[number]:
                least.append(self.fixed[number])
                natural.append(self.fixed[number])
                continue
            widest = longest = 0.0
            for cell in (title, *(row[number] for row in self.rows)):
                wide = 0.0
                for text, style in cell:
                    if "\n" in text:
                        wide = max(wide, *(style.width(part) for part in text.split("\n")))
                    else:
                        wide += style.width(text)
                if wide > widest:
                    widest = wide
                if longest < cap and wide > longest:
                    longest = max(longest, *(style.width(max(text.split(), key=len, default="")) for text, style in cell))
            natural.append(widest + 2 * CELL_X + 0.1)
            least.append(min(widest, longest, cap) + 2 * CELL_X + 0.1)
        room = flow.width
        if sum(natural) <= room:
            free = [0.0 if fixed else wide for fixed, wide in zip(self.fixed, natural)]
            spare = (room - sum(natural)) if self.stretch and any(free) else 0.0
            return [wide + spare * part / (sum(free) or 1) for wide, part in zip(natural, free)]
        if sum(least) >= room:
            return [wide * room / sum(least) for wide in least]
        # Share what is left evenly, so that a column that needs a little more gets it before a long text takes it all.
        widths, spare = list(least), room - sum(least)
        waiting = sorted(range(len(widths)), key=lambda number: natural[number] - least[number])
        for done, number in enumerate(waiting):
            more = min(natural[number] - least[number], spare / (len(waiting) - done))
            widths[number] += more
            spare -= more
        return widths

    def _cells(self, row: list[list[Run]], widths: list[float]) -> list[list[Line]]:
        return [break_lines(cell, max(4.0, wide - 2 * CELL_X), self.base.size) for cell, wide in zip(row, widths)]

    @staticmethod
    def _height(cells: list[list[Line]]) -> float:
        return max((sum(line.size for line in lines) for lines in cells), default=0.0) * LEADING + 2 * CELL_Y

    def lead(self, flow: _Flow) -> float:
        widths = self.widths(flow)
        head = self._height(self._cells(self.titles, widths)) if self.headed else 0.0
        first = self._height(self._cells(self.rows[0], widths)) if self.rows else 0.0
        return head + (first if head + first <= flow.tall else self._some())

    def _some(self) -> float:
        """The height of three lines: less of a row is not worth starting at the end of a page."""
        return 3 * self.base.size * LEADING + 2 * CELL_Y

    def place(self, flow: _Flow) -> None:
        widths = self.widths(flow)
        head = self._cells(self.titles, widths) if self.headed else []
        tall = self._height(head) if head else 0.0
        repeat = tall <= flow.tall / 2  # else a page would have no room for the rows
        if self.lead(flow) > flow.room and not flow.fresh:
            flow.new_page()
        if head:
            self._row(flow, head, widths, True, not repeat)
        room = flow.tall - (tall if repeat else 0.0)

        def turn() -> None:
            flow.new_page()
            if head and repeat:
                self._row(flow, head, widths, True, False)

        for number, row in enumerate(self.rows):
            if number % 500 == 499:
                flow.check()
            cells = self._cells(row, widths)
            height = self._height(cells)
            if height > flow.room + 0.01 and (height <= room + 0.01 or flow.room < min(self._some(), room)):
                turn()
            self._row(flow, cells, widths, False, height > flow.room + 0.01, turn, self.total and number == len(self.rows) - 1)

    def _row(self, flow: _Flow, cells: list[list[Line]], widths: list[float], head: bool, split: bool, turn: Callable[[], None] | None = None,
             total: bool = False) -> None:
        """Draw a row; one that has to be ``split`` goes on over as many pages as it needs."""
        while True:
            now, rest = (self._cut(cells, flow.room - 2 * CELL_Y) if split else (cells, []))
            height = self._height(now)
            if head:
                flow.ops.append(BoxOp(flow.left, flow.y, sum(widths), height, SHADE))
            x = flow.left
            for lines, wide, align in zip(now, widths, self.aligns):
                y = flow.y + CELL_Y
                for line in lines:
                    draw_line(flow.ops, line, x + CELL_X, y, wide - 2 * CELL_X, align, LEADING)
                    y += line.size * LEADING
                x += wide
            if total:
                flow.ops.append(BoxOp(flow.left, flow.y - 0.4, sum(widths), 0.8, MUTED))
            flow.ops.append(BoxOp(flow.left, flow.y + height - 0.5, sum(widths), 0.8 if head else 0.5, "#afb8c1" if head else RULE))
            flow.used(height)
            if not any(rest):
                return
            cells = rest
            (turn or flow.new_page)()

    @staticmethod
    def _cut(cells: list[list[Line]], room: float) -> tuple[list[list[Line]], list[list[Line]]]:
        """The lines of each cell that fit, and the rest. At least one line fits, so that it always ends."""
        now, rest = [], []
        for lines in cells:
            height, count = 0.0, 0
            for line in lines:
                height += line.size * LEADING
                if height > room + 0.01:
                    break
                count += 1
            now.append(lines[:count])
            rest.append(lines[count:])
        if not any(now):
            now, rest = [lines[:1] for lines in cells], [lines[1:] for lines in cells]
        return now, rest


# -- the document -----------------------------------------------------------------------------------------------


def _parts(template: Any, name: str, middle: bool) -> tuple[str, str, str]:
    """A header or footer as its left, middle and right text."""
    if template is None or isinstance(template, str):
        return ("", template or "", "") if middle else (template or "", "", "")
    parts = tuple(template)
    if len(parts) != 3 or not all(isinstance(part, str) for part in parts):
        raise ValueError(f"{name} must be a text or three texts (left, middle, right), not {template!r}")
    return parts  # type: ignore[return-value]


def _editor_picture(source: str, base_dir: str) -> pdf.Image | None:
    """The picture of a ``src``: a file or a ``data:`` address. None when it cannot be read."""
    try:
        if source.startswith("data:"):
            head, _comma, body = source.partition(",")
            return pdf.Image.load(base64.b64decode(body, validate=True)) if head.endswith(";base64") else None
        return None if "://" in source else pdf.Image.load(Path(base_dir or ".") / source)
    except (pdf.PdfError, binascii.Error, OSError, ValueError):
        return None


class Document:
    """A document that is laid out over pages. Each method that adds something returns the document, so calls can be chained.

    ``paper`` is a name of ``pdf.PAGE_SIZES`` or a width and a height, ``margins`` one length or four (left, top, right,
    bottom), ``family`` and ``size`` the font of the text. ``date`` is what ``{date}`` shows, today unless you give another."""

    def __init__(self, title: str = "", paper: str | Sequence[float] = "A4", landscape: bool = False, margins: float | Sequence[float] = 56.7,
                 family: str = "Helvetica", size: float = 10.5, header: str | Sequence[str] = "", footer: str | Sequence[str] = "{page} / {pages}",
                 author: str = "", date: str = "") -> None:
        self.title, self.author, self.date = str(title), str(author), str(date)
        self.family, self.size = str(family), _size(size)
        self._blocks: list[_Block] = []
        self._layout: tuple[tuple[Any, ...], Layout] | None = None  # what it was made from, and the result
        self._changes = 0
        self.paper: str | tuple[float, float] = "A4"
        self.landscape = False
        self.margins: tuple[float, float, float, float] = (56.7,) * 4
        self.header: str | Sequence[str] = _parts(header, "header", False)
        self.footer: str | Sequence[str] = _parts(footer, "footer", True)
        self.setup(paper, landscape, margins)

    @property
    def style(self) -> Style:
        """How plain text looks."""
        return Style(self.family, self.size)

    def setup(self, paper: str | Sequence[float] | None = None, landscape: bool | None = None, margins: float | Sequence[float] | None = None) -> Document:
        """Change the paper, the direction or the margins; what is None stays."""
        new_paper = self.paper if paper is None else paper if isinstance(paper, str) else tuple(float(side) for side in paper)
        new_way = self.landscape if landscape is None else bool(landscape)
        if margins is None:
            edges = self.margins
        else:
            try:
                edges = (float(margins),) * 4 if isinstance(margins, int | float) else tuple(float(edge) for edge in margins)  # type: ignore[assignment]
            except (TypeError, ValueError):
                edges = ()  # type: ignore[assignment]
            if len(edges) != 4 or not all(math.isfinite(edge) and edge >= 0 for edge in edges):
                raise ValueError(f"margins must be one length or four (left, top, right, bottom), 0 or more, not {margins!r}")
        width, height = pdf.page_size(new_paper, new_way)  # type: ignore[arg-type]
        if width - edges[0] - edges[2] < LEAST_AREA or height - edges[1] - edges[3] < LEAST_AREA:
            raise ValueError(f"margins {tuple(round(edge, 1) for edge in edges)} leave no room for the text on a page of {width:.0f} x {height:.0f} points")
        if isinstance(new_paper, str):
            new_paper = next(name for name in pdf.PAGE_SIZES if name.lower() == new_paper.lower())
        self.paper, self.landscape, self.margins = new_paper, new_way, edges  # type: ignore[assignment]
        self._changes += 1
        return self

    @property
    def page_size(self) -> tuple[float, float]:
        """Width and height of a page in points, turned when it is landscape."""
        return pdf.page_size(self.paper, self.landscape)

    def _add(self, block: _Block) -> Document:
        self._blocks.append(block)
        self._changes += 1
        return self

    # -- adding ------------------------------------------------------------------------------------------------

    def heading(self, text: Any, level: int = 1, align: str = "left") -> Document:
        """A heading of level 1 to 6. It is never the last thing on a page."""
        if level not in HEADINGS or isinstance(level, bool):
            raise ValueError(f"level must be from 1 to 6, not {level!r}")
        self._check_align(align)
        size = self.size * HEADINGS[level]
        base = replace(self.style, size=size, bold=True, colour=INK if level < 6 else MUTED)
        return self._add(_Text(runs_of(text, base), base, align, 0, size * (1.0 if level > 1 else 0.8), size * 0.45, 1.25, keep=True))

    def paragraph(self, text: Any = "", align: str = "left", size: float | None = None, colour: str = "", indent: float = 0) -> Document:
        """A paragraph: a text or a list of runs."""
        self._check_align(align)
        base = replace(self.style, size=self.size if size is None else _size(size), colour=_flag_colour(colour, "colour") or INK)
        return self._add(_Text(runs_of(text, base), base, align, self._indent(indent), 0, base.size * 0.65))

    def bullets(self, items: Iterable[Any], ordered: bool = False, level: int = 0) -> Document:
        """A list with dots, or numbers when ``ordered``. An item that is a list of its own is one level deeper; to give an
        item runs, wrap them in a tuple."""
        if isinstance(items, str):
            raise ValueError(f"items must be a list, not {items!r}")
        number = 0
        for item in items:
            if isinstance(item, list):
                self.bullets(item, ordered, level + 1)
                continue
            number += 1
            self._item(item, f"{number}." if ordered else self._dot(level), "", level)
        if self._blocks and not level:
            self._blocks[-1].after = self.size * 0.65
        return self

    @staticmethod
    def _dot(level: int) -> str:
        return ("\u2022", "\u2013", "\xb7")[min(level, 2)]

    def _item(self, content: Any, marker: str, mark: str, level: int, align: str = "left", strict: bool = True) -> None:
        base = self.style
        indent = self._indent(self.size * (1.6 + 1.7 * min(level, 12)))
        self._add(_Text(runs_of(content, base, "item", strict), base, align, indent, self.size * 0.2, self.size * 0.2, marker=marker, mark=mark))

    def _indent(self, indent: float) -> float:
        if not isinstance(indent, int | float) or not 0 <= indent < 10_000:
            raise ValueError(f"indent must be a length of 0 or more, not {indent!r}")
        return float(indent)

    def quote(self, text: Any, align: str = "left") -> Document:
        """A quotation, with a bar beside it."""
        self._check_align(align)
        base = replace(self.style, colour=MUTED)
        return self._add(_Text(runs_of(text, base), base, align, 14, self.size * 0.5, self.size * 0.8, bar=True))

    def code(self, text: str) -> Document:
        """Text in a fixed-width font on a grey ground, with its spaces and line ends as they are."""
        base = replace(self.style, family="Courier", size=self.size * 0.88)
        return self._add(_Text(runs_of(str(text).rstrip("\n"), base), base, "left", 0, self.size * 0.6, self.size * 0.9, 1.3, shade=True))

    def table(self, columns: Iterable[Any], rows: Iterable[Iterable[Any]], stretch: bool = True, size: float | None = None) -> Document:
        """A table. A column is a title or a dictionary with ``title``, ``align`` and ``width`` (points); without a width it
        gets what its text needs. Numbers stand at the right unless ``align`` says otherwise. A cell is a value, a text
        or a list of runs. ``stretch`` makes the table as wide as the text."""
        base = replace(self.style, size=self.size * 0.92 if size is None else _size(size))
        specs = []
        for column in columns:
            spec = dict(column) if isinstance(column, dict) else {"title": column}
            unknown = sorted(set(spec) - {"title", "align", "width"}, key=str)
            if unknown:
                raise ValueError(f"columns: a column has no {unknown[0]!r}; it has title, align and width")
            if spec.get("align"):
                self._check_align(spec["align"])
            if spec.get("width"):
                _size(spec["width"], "width")
            specs.append(spec)
        if not specs:
            raise ValueError("columns must name at least one column")
        made, numbers, filled = [], [True] * len(specs), [False] * len(specs)
        for row in rows:
            values = list(row)
            if len(values) > len(specs):
                raise ValueError(f"rows: a row has {len(values)} cells, but there are {len(specs)} columns: {values!r}")
            values += [None] * (len(specs) - len(values))
            for number, value in enumerate(values):
                if value is not None and value != "":
                    filled[number] = True
                    if isinstance(value, bool) or not isinstance(value, int | float):
                        numbers[number] = False
            made.append([[(value, base)] if type(value) is str else runs_of(value, base, "cell") for value in values])
        aligns = [spec.get("align") or ("right" if numbers[number] and filled[number] else "left") for number, spec in enumerate(specs)]
        head = replace(base, bold=True)
        titles = [runs_of(spec.get("title"), head, "title") for spec in specs]
        return self._add(_Table(titles, made, aligns, [float(spec.get("width") or 0) for spec in specs], base, bool(stretch)))

    def image(self, source: Any, width: float | None = None, height: float | None = None, align: str = "left") -> Document:
        """A picture: a path, bytes, a ``PhotoImage`` or a Pillow image. With one of ``width`` and ``height`` the other
        follows; with neither a pixel is 1/96 inch. A picture that does not fit is made smaller."""
        self._check_align(align, ALIGNS[:3])
        picture = pdf.Image.load(source)
        for name, value in (("width", width), ("height", height)):
            if value is not None and (isinstance(value, bool) or not isinstance(value, int | float) or not 0 < value < math.inf):
                raise ValueError(f"{name} must be a length above 0, not {value!r}")
        ratio = picture.height / picture.width
        wide = width if width is not None else height / ratio if height is not None else picture.width * 0.75
        tall = height if height is not None else wide * ratio
        return self._add(_Drawing([ImageOp(0, 0, wide, tall, picture)], wide, tall, align))

    def drawing(self, ops: Iterable[Op], width: float, height: float, align: str = "left") -> Document:
        """Recorded operations in a box of this size, for example those of ``printing.canvas_ops``."""
        self._check_align(align, ALIGNS[:3])
        if not (0 < width < math.inf and 0 < height < math.inf):
            raise ValueError(f"width and height must be above 0, not {width!r} and {height!r}")
        return self._add(_Drawing(list(ops), width, height, align))

    def rule(self, colour: str = RULE, width: float = 0.75) -> Document:
        """A horizontal line over the width of the text."""
        if not 0 < width <= 100:
            raise ValueError(f"width must be above 0 and at most 100, not {width!r}")
        return self._add(_Rule(_flag_colour(colour, "colour") or RULE, width))

    def space(self, height: float = 12) -> Document:
        """Empty room. It ends at the end of the page."""
        if not 0 <= height < math.inf:
            raise ValueError(f"height must be 0 or more, not {height!r}")
        return self._add(_Space(height))

    def page_break(self) -> Document:
        """What follows starts on a new page."""
        return self._add(_PageBreak())

    @staticmethod
    def _check_align(align: Any, allowed: tuple[str, ...] = ALIGNS) -> None:
        if align not in allowed:
            raise ValueError(f"align must be one of {', '.join(allowed)}, not {align!r}")

    # -- from other things ----------------------------------------------------------------------------------------

    @classmethod
    def from_text(cls, text: str, monospace: bool = False, **options: Any) -> Document:
        """Plain text, line by line. Spaces are kept, tabs go to every eighth column and a form feed starts a page."""
        if monospace:
            options.setdefault("family", "Courier")
        document = cls(**options)
        base = document.style
        for number, page in enumerate(str(text).replace("\r\n", "\n").replace("\r", "\n").split("\f")):
            if number:
                document.page_break()
            for line in page.removesuffix("\n").split("\n") if page else ():
                document._add(_Text([(line.expandtabs(8), base)], base, leading=1.3))
        return document

    @classmethod
    def from_markdown(cls, text: str, base_dir: str = "", **options: Any) -> Document:
        """What ``MarkdownView`` shows. Pictures are read from files below ``base_dir`` only; for one that cannot be
        read the document has its description."""
        from . import markdown

        document = cls(**options)

        def inline(content: str) -> list[dict[str, Any]]:
            runs = []
            for kind, styles, part in markdown.parse_inline(content):
                run: dict[str, Any] = {"text": part, "bold": "bold" in styles, "italic": "italic" in styles, "code": kind == "code"}
                target = next((style[1:] for style in styles if style.startswith("=")), "")
                if kind == "link":
                    run["link"] = target
                elif kind == "image":
                    run.update(text=f"[{part or target}]", italic=True)
                runs.append(run)
            return runs

        blocks = markdown.parse_blocks(str(text))
        for number, (kind, data) in enumerate(blocks):
            following = blocks[number + 1][0] if number + 1 < len(blocks) else ""
            if kind == "heading":
                document.heading(inline(data[1]), data[0])
            elif kind == "paragraph":
                spans = markdown.parse_inline(data)
                picture = document._local_picture(spans[0][1][-1][1:], base_dir) if len(spans) == 1 and spans[0][0] == "image" else None
                if picture is not None:
                    document.image(picture)
                else:
                    document.paragraph(inline(data))
            elif kind == "bullet":
                document._item(inline(data[1]), cls._dot(data[0]), "", data[0])
            elif kind == "number":
                document._item(inline(data[2]), f"{data[1]}.", "", data[0])
            elif kind == "quote":
                before = number and blocks[number - 1][0] == "quote"
                if before:  # the lines of one quotation
                    last = document._blocks[-1]
                    assert isinstance(last, _Text)
                    last.runs += [("\n", last.base), *runs_of(inline(data), last.base)]
                else:
                    document.quote(inline(data))
            elif kind == "code":
                document.code(data[0])
            elif kind == "rule":
                document.rule()
            elif kind == "table":
                header, aligns, rows = data
                document.table([{"title": inline(title), "align": align} for title, align in zip(header, aligns)], [[inline(cell) for cell in row] for row in rows])
            if kind in ("bullet", "number") and following not in ("bullet", "number"):
                document._blocks[-1].after = document.size * 0.65
        return document

    @staticmethod
    def _local_picture(source: str, base_dir: str) -> pdf.Image | None:
        root = Path(base_dir or ".").resolve()
        try:
            path = (root / source).resolve()
            return pdf.Image.load(path) if path.is_relative_to(root) and path.is_file() else None
        except (pdf.PdfError, OSError, ValueError):
            return None  # its description is shown

    @classmethod
    def from_model(cls, source: Any, columns: Iterable[str] | None = None, heading: bool = True, **options: Any) -> Document:
        """A table of a ``model.Model``, a list of dictionaries, or a ``DataGrid`` as it shows: sorted, filtered, with
        its totals and without its hidden columns. ``columns`` picks columns by key. The title is also a heading unless ``heading`` is False."""
        from . import model as models

        totals: dict[str, str] = {}
        shown_columns = None
        if hasattr(source, "view") and hasattr(source, "totals_now"):  # a DataGrid
            grid, source = source, source.view
            shown_columns = grid.visible_columns
            values = grid.totals_now()
            for item in grid.footer:
                value = values[item["key"]]
                shown = f"{value:,}" if item["function"] == "count" else source.column(item["key"]).display(value)
                totals[item["key"]] = f"{item.get('label', '')} {shown}".strip()
        model = models.TableModel.of(source)
        if columns is None:
            columns = shown_columns
        found = [model.column(key) for key in columns] if columns is not None else list(model.columns)
        document = cls(**options)
        if document.title and heading:
            document.heading(document.title)
        if not found:
            return document.paragraph("There are no rows.", colour=MUTED)
        specs, shows = [], []
        for column in found:
            kind = column.type
            numeric = kind in ("int", "float") or not column.align and kind == "text" and _numeric(model, column.key)
            align = column.align or ("right" if numeric else "center" if kind == "bool" else "left")
            specs.append({"title": column.heading, "align": align})
            shows.append((lambda value: "\u2713" if value else "") if kind == "bool" and not column.format else column.display)
        keys = [column.key for column in found]
        rows = [[show(model.value(index, key)) for show, key in zip(shows, keys)] for index in range(model.count())]
        shown_totals = any(totals.get(key) for key in keys)
        if shown_totals:
            rows.append([{"text": totals.get(key, ""), "bold": True} for key in keys])
        document.table(specs, rows)
        block = document._blocks[-1]
        assert isinstance(block, _Table)
        block.total = shown_totals
        return document

    @classmethod
    def from_blocks(cls, blocks: Iterable[dict[str, Any]], base_dir: str = "", **options: Any) -> Document:
        """The blocks of the rich text editor: dictionaries with ``type``, ``level``, ``align`` and ``runs``. Keys that are
        missing have their usual value and keys that are unknown are ignored. A check block is ticked when ``checked`` is
        true; the picture of an image block is its ``image``, ``source``, ``src``, ``path`` or ``data``. The path of a ``src``
        starts at ``base_dir``, its ``width`` is in pixels of 1/96 inch, and its ``alt`` is printed when it cannot be read;
        pictures are not fetched from the web. A block with ``table``, as ``rich_format`` describes it, is a table: its header
        row is bold and repeated on every page, and its columns are aligned as ``aligns`` says."""
        document = cls(**options)
        numbers: dict[int, int] = {}
        before = ""
        for block in blocks:
            kind = str(block.get("type") or "paragraph")
            if kind not in BLOCK_TYPES:
                raise ValueError(f"type must be one of {', '.join(BLOCK_TYPES)}, not {kind!r}")
            level, align, runs = int(block.get("level") or 0), str(block.get("align") or "left"), block.get("runs") or []
            cls._check_align(align)
            if kind not in ("bullet", "number", "check"):
                numbers.clear()
                if before in ("bullet", "number", "check"):
                    document._blocks[-1].after = document.size * 0.65
            last = document._blocks[-1] if document._blocks else None
            base = document.style
            if kind in ("quote", "code") and kind == before and isinstance(last, _Text) and last.align == align:
                last.runs += [("\n", last.base), *runs_of(runs, last.base, strict=False)]  # one box around lines that belong together
            elif kind == "quote":
                document.quote("", align)._last_text().runs = runs_of(runs, replace(base, colour=MUTED), strict=False)
            elif kind == "code":
                text = document.code("")._last_text()
                text.runs, text.align = runs_of(runs, text.base, strict=False), align
            elif kind == "heading":
                text = document.heading("", min(6, max(1, level or 1)), align)._last_text()
                text.runs = runs_of(runs, text.base, strict=False)
            elif kind in ("bullet", "number", "check"):
                level = max(0, level)
                for deeper in [key for key in numbers if key > level or key == level and kind != "number"]:
                    del numbers[deeper]
                if kind == "number":
                    numbers[level] = numbers.get(level, 0) + 1
                marker = {"bullet": cls._dot(level), "number": f"{numbers.get(level)}."}.get(kind, "")
                document._item(runs, marker, "" if kind != "check" else "done" if block.get("checked") else "open", level, align, strict=False)
            elif block.get("table") is not None:
                document._rich_table(block)
                kind = "table"
            elif kind == "rule":
                document.rule()
            elif kind == "image":
                source = next((block[key] for key in ("image", "source", "src", "path", "data") if block.get(key) is not None), None)
                if source is None:
                    raise ValueError("an image block needs its picture in image, source, src, path or data")
                side = align if align != "justify" else "left"
                if source is block.get("src"):
                    picture = _editor_picture(str(source), base_dir)
                    if picture is None:
                        document.paragraph({"text": str(block.get("alt") or "") or "[picture]", "italic": True}, align)
                    else:
                        document.image(picture, (block.get("width") or 0) * 0.75 or None, None, side)
                else:
                    document.image(source, block.get("width") or None, block.get("height") or None, side)
            else:
                document.paragraph("", align)._last_text().runs = runs_of(runs, base, strict=False)
            before = kind
        return document

    def _rich_table(self, block: dict[str, Any]) -> None:
        """A table of the rich text editor. Unlike ``table`` its numbers stand where the column says."""
        table = rich_format.clean([block])[0]["table"]  # checks it and makes every row as long as the widest
        base = replace(self.style, size=self.size * 0.92)
        head = replace(base, bold=True)
        rows = [[runs_of(cell, head if table["header"] and not number else base, "cell", strict=False) for cell in row]
                for number, row in enumerate(table["rows"])]
        titles = rows.pop(0) if table["header"] else [[] for _ in table["aligns"]]
        self._add(_Table(titles, rows, table["aligns"], [0.0] * len(titles), base, True))

    def _last_text(self) -> _Text:
        last = self._blocks[-1]
        assert isinstance(last, _Text)
        return last

    # -- the result ----------------------------------------------------------------------------------------------------

    def layout(self, check: Check | None = None) -> Layout:
        """Place everything on pages. The result is kept until the document changes. ``check`` is called now and then; it
        may raise to stop the work."""
        date = self.date or datetime.date.today().isoformat()
        header, footer = _parts(self.header, "header", False), _parts(self.footer, "footer", True)
        made_from = (self._changes, self.title, self.author, date, header, footer, self.family, self.size)
        kept = self._layout
        if kept is not None and kept[0] == made_from:
            return kept[1]
        width, height = self.page_size
        left, top, right, bottom = self.margins
        # A header or footer needs its line also when the margin is small.
        small = self.size * 0.82
        above = max(top, 2.8 * small) if any(header) else top
        below = max(bottom, 2.8 * small) if any(footer) else bottom
        flow = _Flow(left, width - left - right, above, height - below, check)
        blocks, gap = list(self._blocks), 0.0
        for number, block in enumerate(blocks):
            if number % 200 == 199:
                flow.check()
            space = 0.0 if flow.fresh and (len(flow.pages) > 1 or not number) else max(gap, block.before)
            if block.keep and not flow.fresh:
                need = space + self._kept(blocks, number, flow)
                if need > flow.room and need - space <= flow.tall:
                    flow.new_page()
                    space = 0.0
            flow.y += min(space, max(0.0, flow.room))
            block.place(flow)
            gap = block.after
        made = Layout(width, height, self.title, self.author, flow.pages)
        self._margins_text(made, header, footer, date, left, right, above, height - below, small)
        self._layout = made_from, made  # with its key: the document may have changed while this ran
        return made

    @staticmethod
    def _kept(blocks: list[_Block], number: int, flow: _Flow) -> float:
        """The height of a heading, the headings right under it, and the start of what follows."""
        need = blocks[number].lead(flow)
        while blocks[number].keep and number + 1 < len(blocks) and need <= flow.tall:
            need += max(blocks[number].after, blocks[number + 1].before)
            number += 1
            need += blocks[number].lead(flow)
        return need

    def _margins_text(self, layout: Layout, header: tuple[str, ...], footer: tuple[str, ...], date: str, left: float, right: float, top: float, bottom: float, size: float) -> None:
        style = Style(self.family, size, colour=MUTED)
        facts = {"title": self.title, "pages": str(len(layout.pages)), "date": date}
        room = layout.width - left - right
        for template, y in ((header, max(0.0, top / 2 - size * 0.7)), (footer, bottom + (layout.height - bottom) / 2 - size * 0.7)):
            share = room if sum(map(bool, template)) == 1 else (room - 16) / 2 if not template[1] else (room - 32) / 3
            for number, ops in enumerate(layout.pages, 1) if any(template) else ():
                for part, align in zip(template, ("left", "center", "right")):
                    text = FIELD.sub(lambda match, number=number: str(number) if match[1] == "page" else facts[match[1]], part)
                    text = " ".join(text.split())
                    if text:
                        text = _shorten(text, style, share)
                        draw_line(ops, Line([(text, style, style.width(text))], style.width(text), size), left, y, room, align, 1.4)

    def to_bytes(self) -> bytes:
        """The document as a PDF."""
        return self.layout().to_pdf()

    def save(self, target: Any) -> None:
        """Write the PDF to a path or an open binary stream."""
        pdf.write_file(target, self.to_bytes())


def _numeric(model: Any, key: str) -> bool:
    """Whether a column without a type holds numbers, by its first rows, the way the grid decides it."""
    values = [value for value in (model.value(index, key) for index in range(min(model.count(), 20))) if value is not None]
    return bool(values) and all(isinstance(value, int | float) and not isinstance(value, bool) for value in values)


def _shorten(text: str, style: Style, room: float) -> str:
    if style.width(text) <= room:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if style.width(text[:middle] + "\u2026") <= room:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + "\u2026"


__all__ = ["ALIGNS", "BLOCK_TYPES", "BoxOp", "Document", "ImageOp", "Layout", "Line", "LinkOp", "PathOp", "RUN_KEYS", "Style", "TextOp", "break_lines",
           "moved", "runs_of", "safe_link"]
