"""Writes PDF files. Standard library only, and no display is needed.

    book = Pdf(title="Invoice 1042", author="Amira")
    page = book.add_page("A4")                              # or "Letter", (300, 500), landscape=True
    page.text(72, 90, "Total: 1 250,00 \u20ac", family="Helvetica", size=14, bold=True, colour="#1d4ed8")
    page.line(72, 100, 300, 100, colour="#cccccc")
    page.round_rect(72, 120, 200, 60, 8, fill="#eef2ff", outline="#1d4ed8")
    with page.clip(72, 200, 100, 100):
        page.image(72, 200, 150, 100, Image.load("photo.jpg"))
    page.link(72, 78, 120, 16, "https://www.python.org")
    book.save("invoice.pdf")

Lengths are points (72 to an inch, ``mm(20)`` converts). The origin is the top left corner of the page and y grows
downwards; the y of a text is its baseline.

Text is set in the 14 standard fonts, which every PDF reader has. Characters they lack (Polish, Greek, Cyrillic,
Chinese and so on) come from a TrueType font of the system, and only the letters that are used are put in the file.
A character that no font has is shown as a hollow box and reported once with a ``FontWarning``. Naming the family of an
installed TrueType font uses that font. Fonts whose licence forbids embedding are left alone, and so are fonts with PostScript
outlines.

Letters are placed one after the other, from left to right. Scripts whose letters change shape or order (Arabic, Hebrew,
Devanagari, Thai with stacked marks and others) need a shaping engine and are out of scope: their letters are
shown one by one and in the order they are stored.
"""

from __future__ import annotations

import array
import bisect
import contextlib
import datetime
import hashlib
import io
import itertools
import math
import os
import re
import struct
import sys
import tempfile
import threading
import unicodedata
import warnings
import zlib
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import IO, Any
from urllib.parse import quote

PAGE_SIZES = {  # width and height in points, upright
    "A3": (841.89, 1190.55), "A4": (595.28, 841.89), "A5": (419.53, 595.28), "Letter": (612.0, 792.0), "Legal": (612.0, 1008.0),
}
LARGEST_SIDE = 14_400.0  # what the PDF format allows
MAX_PIXELS = 200_000_000  # a small file can claim a picture that fills the memory
COLOURS = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000", "blue": "#0000ff", "yellow": "#ffff00",
    "orange": "#ffa500", "purple": "#800080", "pink": "#ffc0cb", "brown": "#a52a2a", "gray": "#808080", "grey": "#808080",
    "cyan": "#00ffff", "magenta": "#ff00ff", "navy": "#000080", "teal": "#008080", "maroon": "#800000", "olive": "#808000",
    "silver": "#c0c0c0", "gold": "#ffd700",
}
MISSING = "\u274f"  # the hollow box of ZapfDingbats, a standard font: it can always be shown


class PdfError(Exception):
    """A picture or a font could not be read, or the document could not be written; the message is for the person."""


class FontWarning(UserWarning):
    """A character has no font, or a font that was asked for is not installed."""


def mm(length: float) -> float:
    """Millimetres in points."""
    return length * 72 / 25.4


def page_size(size: str | Sequence[float] = "A4", landscape: bool = False) -> tuple[float, float]:
    """Width and height in points of a named size or of a ``(width, height)`` of your own."""
    if isinstance(size, str):
        found = next((value for name, value in PAGE_SIZES.items() if name.lower() == size.lower()), None)
        if found is None:
            raise ValueError(f"size must be one of {', '.join(PAGE_SIZES)} or a width and a height, not {size!r}")
        width, height = found
    else:
        try:
            width, height = (float(side) for side in size)
        except (TypeError, ValueError):
            raise ValueError(f"size must be a name or a width and a height in points, not {size!r}") from None
        if not (1 <= width <= LARGEST_SIDE and 1 <= height <= LARGEST_SIDE):
            raise ValueError(f"size must have sides from 1 to {LARGEST_SIDE:.0f} points, not {size!r}")
    return (max(width, height), min(width, height)) if landscape else (width, height)


def rgb(colour: str | Sequence[int], name: str = "colour") -> tuple[int, int, int]:
    """The three parts, 0 to 255, of ``#rgb``, ``#rrggbb``, a common colour name or three numbers."""
    if isinstance(colour, str):
        text = COLOURS.get(colour.strip().lower(), colour.strip())
        if re.fullmatch(r"#[0-9a-fA-F]{3}", text):
            text = "#" + "".join(2 * digit for digit in text[1:])
        if re.fullmatch(r"#[0-9a-fA-F]{6}", text):
            return int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16)
    else:
        try:
            parts = tuple(int(part) for part in colour)
        except (TypeError, ValueError):
            parts = ()
        if len(parts) == 3 and all(0 <= part <= 255 for part in parts):
            return parts  # type: ignore[return-value]
    raise ValueError(f"{name} must look like #1d4ed8 or be a colour name, not {colour!r}")


# -- the 14 standard fonts ---------------------------------------------------------------------------------------
# Widths of the characters 32 to 255 in thousandths of the text size, from the Adobe font metrics (AFM) files.

_WIDTHS = {
    "Helvetica": """
        278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 556 556 278 278 584 584 584 556 1015 667
        667 722 722 667 611 778 722 278 500 667 556 833 722 778 667 778 722 667 611 722 667 944 667 667 611 278 278 278 469 556 333 556 556 500
        556 556 278 556 556 222 222 500 222 833 556 556 556 556 333 500 278 556 500 722 500 500 500 334 260 334 584 350 556 350 222 556 333 1000
        556 556 333 1000 667 333 1000 350 611 350 350 222 222 333 333 350 556 1000 333 1000 500 333 944 350 500 667 278 333 556 556 556 556 260
        556 333 737 370 556 584 333 737 333 400 584 333 333 333 556 537 278 333 333 365 556 834 834 834 611 667 667 667 667 667 667 1000 722 667
        667 667 667 278 278 278 278 722 722 778 778 778 778 778 584 778 722 722 722 722 667 667 611 556 556 556 556 556 556 889 500 556 556 556
        556 278 278 278 278 556 556 556 556 556 556 556 584 611 556 556 556 556 500 556 500""",
    "Helvetica-Bold": """
        278 333 474 556 556 889 722 238 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 556 556 333 333 584 584 584 611 975 722
        722 722 722 667 611 778 722 278 556 722 611 833 722 778 667 778 722 667 611 722 667 944 667 667 611 333 278 333 584 556 333 556 611 556
        611 556 333 611 611 278 278 556 278 889 611 611 611 611 389 556 333 611 556 778 556 556 500 389 280 389 584 350 556 350 278 556 500 1000
        556 556 333 1000 667 333 1000 350 611 350 350 278 278 500 500 350 556 1000 333 1000 556 333 944 350 500 667 278 333 556 556 556 556 280
        556 333 737 370 556 584 333 737 333 400 584 333 333 333 611 556 278 333 333 365 556 834 834 834 611 722 722 722 722 722 722 1000 722 667
        667 667 667 278 278 278 278 722 722 778 778 778 778 778 584 778 722 722 722 722 667 667 611 556 556 556 556 556 556 889 556 556 556 556
        556 278 278 278 278 611 611 611 611 611 611 611 584 611 611 611 611 611 556 611 556""",
    "Times-Roman": """
        250 333 408 500 500 833 778 180 333 333 500 564 250 333 250 278 500 500 500 500 500 500 500 500 500 500 278 278 564 564 564 444 921 722
        667 667 722 611 556 722 722 333 389 722 611 889 722 722 556 722 667 556 611 722 722 944 722 722 611 333 278 333 469 500 333 444 500 444
        500 444 333 500 500 278 278 500 278 778 500 500 500 500 333 389 278 500 500 722 500 500 444 480 200 480 541 350 500 350 333 500 444 1000
        500 500 333 1000 556 333 889 350 611 350 350 333 333 444 444 350 500 1000 333 980 389 333 722 350 444 722 250 333 500 500 500 500 200
        500 333 760 276 500 564 333 760 333 400 564 300 300 333 500 453 250 333 300 310 500 750 750 750 444 722 722 722 722 722 722 889 667 611
        611 611 611 333 333 333 333 722 722 722 722 722 722 722 564 722 722 722 722 722 722 556 500 444 444 444 444 444 444 667 444 444 444 444
        444 278 278 278 278 500 500 500 500 500 500 500 564 500 500 500 500 500 500 500 500""",
    "Times-Bold": """
        250 333 555 500 500 1000 833 278 333 333 500 570 250 333 250 278 500 500 500 500 500 500 500 500 500 500 333 333 570 570 570 500 930 722
        667 722 722 667 611 778 778 389 500 778 667 944 722 778 611 778 722 556 667 722 722 1000 722 722 667 333 278 333 581 500 333 500 556 444
        556 444 333 500 556 278 333 556 278 833 556 500 556 556 444 389 333 556 500 722 500 500 444 394 220 394 520 350 500 350 333 500 500 1000
        500 500 333 1000 556 333 1000 350 667 350 350 333 333 500 500 350 500 1000 333 1000 389 333 722 350 444 722 250 333 500 500 500 500 220
        500 333 747 300 500 570 333 747 333 400 570 300 300 333 556 540 250 333 300 330 500 750 750 750 500 722 722 722 722 722 722 1000 722 667
        667 667 667 389 389 389 389 722 722 778 778 778 778 778 570 778 722 722 722 722 722 611 556 500 500 500 500 500 500 722 444 444 444 444
        444 278 278 278 278 500 556 500 500 500 500 500 570 500 556 556 556 556 500 556 500""",
    "Times-Italic": """
        250 333 420 500 500 833 778 214 333 333 500 675 250 333 250 278 500 500 500 500 500 500 500 500 500 500 333 333 675 675 675 500 920 611
        611 667 722 611 611 722 722 333 444 667 556 833 667 722 611 722 611 500 556 722 611 833 611 556 556 389 278 389 422 500 333 500 500 444
        500 444 278 500 500 278 278 444 278 722 500 500 500 500 389 389 278 500 444 667 444 444 389 400 275 400 541 350 500 350 333 500 556 889
        500 500 333 1000 500 333 944 350 556 350 350 333 333 556 556 350 500 889 333 980 389 333 667 350 389 556 250 389 500 500 500 500 275 500
        333 760 276 500 675 333 760 333 400 675 300 300 333 500 523 250 333 300 310 500 750 750 750 500 611 611 611 611 611 611 889 667 611 611
        611 611 333 333 333 333 722 667 722 722 722 722 722 675 722 722 722 722 722 556 611 500 500 500 500 500 500 500 667 444 444 444 444 444
        278 278 278 278 500 500 500 500 500 500 500 675 500 500 500 500 500 444 500 444""",
    "Times-BoldItalic": """
        250 389 555 500 500 833 778 278 333 333 500 570 250 333 250 278 500 500 500 500 500 500 500 500 500 500 333 333 570 570 570 500 832 667
        667 667 722 667 667 722 778 389 500 667 611 889 722 722 611 722 667 556 611 722 667 889 667 611 611 333 278 333 570 500 333 500 500 444
        500 444 333 500 556 278 278 500 278 778 556 500 500 500 389 389 278 556 444 667 500 444 389 348 220 348 570 350 500 350 333 500 500 1000
        500 500 333 1000 556 333 944 350 611 350 350 333 333 500 500 350 500 1000 333 1000 389 333 722 350 389 611 250 389 500 500 500 500 220
        500 333 747 266 500 606 333 747 333 400 570 300 300 333 576 500 250 333 300 300 500 750 750 750 500 667 667 667 667 667 667 944 667 667
        667 667 667 389 389 389 389 722 722 722 722 722 722 722 570 722 722 722 722 722 611 611 500 500 500 500 500 500 500 722 444 444 444 444
        444 278 278 278 278 500 556 500 500 500 500 500 570 500 556 556 556 556 444 500 444""",
}
_SYMBOL = (
    " !∀#∃%&∋()∗+,−./0123456789:;<=>?≅ΑΒΧ∆ΕΦΓΗΙϑΚΛΜΝΟΠΘΡΣΤΥςΩΞΨΖ[∴]⊥_\x00αβχδεφγηιϕ"
    "κλµνοπθρστυϖωξψζ{|}∼\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00€ϒ′≤⁄∞ƒ♣♦♥♠↔←↑→↓°±″≥×∝"
    "∂•÷≠≡≈…\x00\x00↵ℵℑℜ℘⊗⊕∅∩∪⊃⊇⊄⊂⊆∈∉∠∇\x00\x00\x00∏√⋅¬∧∨⇔⇐⇑⇒⇓◊〈\x00\x00\x00∑\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00〉∫⌠\x00⌡\x00\x00\x00\x00\x00\x00\x00\x00\x00"
)
_SYMBOL_WIDTHS = """
250 333 713 500 549 833 778 439 333 333 500 549 250 549 250 278 500 500 500 500 500 500 500 500 500 500 278 278 549 549 549 444 549 722
667 722 612 611 763 603 722 333 631 722 686 889 722 722 768 741 556 592 611 690 439 768 645 795 611 333 863 333 658 500 0 631 549 549
494 439 521 411 603 329 603 549 549 576 521 549 549 521 549 603 439 576 713 686 493 686 494 480 200 480 549 0 0 0 0 0 0 0 0 0 0 0 0 0 0
0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 750 620 247 549 167 713 500 753 753 753 753 1042 987 603 987 603 400 549 411 549 549 713 494 460
549 549 549 549 1000 0 0 658 823 686 795 987 768 768 823 768 768 713 713 713 713 713 713 713 768 713 0 0 0 823 549 250 713 603 603 1042
987 603 987 603 494 329 0 0 0 713 0 0 0 0 0 0 0 0 0 0 0 329 274 686 0 686 0 0 0 0 0 0 0 0 0"""
_DINGBATS = (
    " ✁✂✃✄☎✆✇✈✉☛☞✌✍✎✏✐✑✒✓✔✕✖✗✘✙✚✛✜✝✞✟✠✡✢✣✤✥✦✧★✩✪✫✬✭✮✯✰✱✲✳✴✵✶✷✸✹✺✻✼✽✾✿❀❁❂❃❄❅❆❇❈❉❊"
    "❋●❍■❏❐❑❒▲▼◆❖◗❘❙❚❛❜❝❞\x00❨❩❪❫❬❭❮❯❰❱❲❳❴❵\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00❡❢❣❤❥❦❧♣♦♥♠①②③④⑤⑥⑦⑧⑨⑩"
    "❶❷❸❹❺❻❼❽❾❿➀➁➂➃➄➅➆➇➈➉➊➋➌➍➎➏➐➑➒➓➔→↔↕➘➙➚➛➜➝➞➟➠➡➢➣➤➥➦➧➨➩➪➫➬➭➮➯\x00➱➲➳➴➵➶➷➸➹➺➻➼➽➾"
)
_DINGBATS_WIDTHS = """
278 974 961 974 980 719 789 790 791 690 960 939 549 855 911 933 911 945 974 755 846 762 761 571 677 763 760 759 754 494 552 537 577 692
786 788 788 790 793 794 816 823 789 841 823 833 816 831 923 744 723 749 790 792 695 776 768 792 759 707 708 682 701 826 815 789 789 707
687 696 689 786 787 713 791 785 791 873 761 762 762 759 759 892 892 788 784 438 138 277 415 392 392 668 668 0 390 390 317 317 276 276
509 509 410 410 234 234 334 334 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 732 544 544 910 667 760 760 776 595 694 626 788 788 788 788 788
788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788 788
788 894 838 1016 458 748 924 748 918 927 928 928 834 873 828 924 924 917 930 931 463 883 836 836 867 867 696 696 874 0 874 760 946 771
865 771 888 967 888 831 873 927 970 918"""


def _win_ansi() -> dict[str, int]:
    table = {}
    for code in range(32, 256):
        with contextlib.suppress(UnicodeDecodeError):
            table[bytes([code]).decode("cp1252")] = code
    del table["\x7f"], table["\xad"]
    return table


_WIN_ANSI = _win_ansi()
_ALWAYS_PLAIN = re.compile("[" + re.escape("".join(_WIN_ANSI)) + "]*")


class StandardFont:
    """One of the fonts every PDF reader has. ``name`` is its PDF name, ``generic`` sans, serif, mono or symbol."""

    embedded = False
    fake_bold = fake_italic = False

    def __init__(self, name: str, generic: str, bold: bool, italic: bool, codes: dict[str, int], widths: dict[str, int]) -> None:
        self.name, self.generic, self.bold, self.italic = name, generic, bold, italic
        self.codes, self.widths = codes, widths
        self.family = name.partition("-")[0]

    def __repr__(self) -> str:
        return f"<StandardFont {self.name}>"

    def covers(self, char: str) -> bool:
        return char in self.codes

    def width(self, text: str, size: float = 1000) -> float:
        """The width of ``text``, all of whose characters are in this font."""
        return sum(map(self.widths.__getitem__, text)) * size / 1000

    def encode(self, text: str) -> str:
        return _literal(bytes(map(self.codes.__getitem__, text)))


def _standard_fonts() -> dict[str, StandardFont]:
    fonts = {}
    for family, generic, names in (("Helvetica", "sans", ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique")),
                                   ("Times", "serif", ("Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic")),
                                   ("Courier", "mono", ("Courier", "Courier-Bold", "Courier-Oblique", "Courier-BoldOblique"))):
        for number, name in enumerate(names):
            table = _WIDTHS.get(name) or _WIDTHS.get(name.replace("BoldOblique", "Bold").replace("-Oblique", ""))
            widths = [int(width) for width in table.split()] if table else [600] * 224
            fonts[name] = StandardFont(name, generic, bool(number & 1), number > 1, _WIN_ANSI,
                                       {char: widths[code - 32] for char, code in _WIN_ANSI.items()})
            fonts[name].family = family
    for name, chars, widths in (("Symbol", _SYMBOL, _SYMBOL_WIDTHS), ("ZapfDingbats", _DINGBATS, _DINGBATS_WIDTHS)):
        codes = {char: 32 + number for number, char in enumerate(chars) if char != "\0"}
        table = {char: int(width) for char, width in zip(chars, widths.split()) if char != "\0"}
        if name == "Symbol":
            for char, same in (("\u0394", "\u2206"), ("\u03bc", "\xb5"), ("\u03a9", "\u2126")):
                codes[char], table[char] = codes[same], table[same]
        fonts[name] = StandardFont(name, "symbol", False, False, codes, table)
    return fonts


STANDARD_FONTS = _standard_fonts()
_FAMILIES = {  # a family, bold, italic
    (font.family, font.bold, font.italic): font for font in STANDARD_FONTS.values() if font.generic != "symbol"
}


# -- TrueType fonts ----------------------------------------------------------------------------------------------


def _signed(value: int) -> int:
    return value - 0x10000 if value >= 0x8000 else value


class _Coverage:
    """The character table of a font: which characters it has, and the glyph of each."""

    def __init__(self, data: bytes) -> None:
        best, place = 0, 0
        for number in range(struct.unpack_from(">H", data, 2)[0]):
            platform, encoding, offset = struct.unpack_from(">HHL", data, 4 + 8 * number)
            rank = {(3, 10): 5, (0, 6): 4, (0, 4): 4, (3, 1): 3, (0, 3): 2, (0, 2): 1, (0, 1): 1, (0, 0): 1}.get((platform, encoding), 0)
            if rank > best and struct.unpack_from(">H", data, offset)[0] in (4, 6, 12):
                best, place = rank, offset
        if not best:
            raise PdfError("the font has no Unicode character table")
        self.starts, self.ends = array.array("L"), array.array("L")
        self._shift = array.array("l")  # glyph minus character, or the place of a list of glyphs
        self._lists: dict[int, tuple[int, int]] = {}  # number of the range: where its glyphs are listed, what to add
        self._data = b""
        kind = struct.unpack_from(">H", data, place)[0]
        if kind == 12:
            for first, last, glyph in struct.iter_unpack(">LLL", data[place + 16:place + 16 + 12 * struct.unpack_from(">L", data, place + 12)[0]]):
                self._add(first, last, glyph - first)
        elif kind == 6:
            first, count = struct.unpack_from(">HH", data, place + 6)
            self._lists[0], self._data = (place + 10, 0), data
            self._add(first, first + count - 1, 0)
        else:
            self._read_segments(data, place)

    def _add(self, first: int, last: int, shift: int) -> None:
        self.starts.append(first)
        self.ends.append(last)
        self._shift.append(shift)

    def _read_segments(self, data: bytes, place: int) -> None:
        count = struct.unpack_from(">H", data, place + 6)[0] // 2
        table = struct.Struct(f">{count}H")
        ends = table.unpack_from(data, place + 14)
        starts = table.unpack_from(data, place + 16 + 2 * count)
        shifts = table.unpack_from(data, place + 16 + 4 * count)
        ranges = place + 16 + 6 * count
        for number, (first, last, shift, offset) in enumerate(zip(starts, ends, shifts, table.unpack_from(data, ranges))):
            if first == 0xFFFF or first > last:
                continue
            if offset:
                self._lists[len(self.starts)] = (ranges + 2 * number + offset, shift)
                self._data = data
                shift = 0
            self._add(first, last, shift)

    def glyph(self, code: int) -> int:
        """The number of the glyph of a character, 0 when the font does not have it."""
        number = bisect.bisect_right(self.starts, code) - 1
        if number < 0 or code > self.ends[number]:
            return 0
        listed = self._lists.get(number)
        if listed is None:
            glyph = code + self._shift[number]
            return glyph & 0xFFFF
        place = listed[0] + 2 * (code - self.starts[number])
        if place + 2 > len(self._data):
            return 0
        glyph = struct.unpack_from(">H", self._data, place)[0]
        return (glyph + listed[1]) & 0xFFFF if glyph else 0


def _tables(stream: IO[bytes], number: int = 0) -> dict[str, tuple[int, int]]:
    """Where the tables of a font file are: offset and length. ``number`` picks a font of a collection."""
    stream.seek(0)
    head = stream.read(12)
    if head[:4] == b"ttcf":
        count = struct.unpack(">L", head[8:12])[0]
        if number >= count:
            raise PdfError(f"the collection has {count} fonts, not {number + 1}")
        stream.seek(12 + 4 * number)
        stream.seek(struct.unpack(">L", stream.read(4))[0])
        head = stream.read(12)
    if head[:4] not in (b"\0\1\0\0", b"true"):
        raise PdfError("not a font with TrueType outlines")
    found = {}
    for _number in range(struct.unpack(">H", head[4:6])[0]):
        tag, _check, offset, length = struct.unpack(">4sLLL", stream.read(16))
        found[tag.decode("latin-1")] = (offset, length)
    return found


def _names(data: bytes) -> dict[int, str]:
    """The names of a font by number; the English ones win."""
    count, texts = struct.unpack_from(">HH", data, 2)
    found: dict[int, tuple[int, str]] = {}
    for number in range(count):
        platform, _encoding, language, name, length, offset = struct.unpack_from(">6H", data, 6 + 12 * number)
        if name not in (1, 2, 6, 16):
            continue
        raw = data[texts + offset:texts + offset + length]
        text = raw.decode("utf-16-be", "replace") if platform in (0, 3) else raw.decode("latin-1")
        rank = 3 if platform == 3 and language == 0x409 else 2 if platform == 3 else 1
        if text.strip("\0 ") and rank > found.get(name, (0, ""))[0]:
            found[name] = (rank, text.strip("\0 "))
    return {name: text for name, (_rank, text) in found.items()}


class TrueTypeFont:
    """A font file with TrueType outlines. ``number`` picks a font of a ``.ttc`` collection."""

    def __init__(self, path: str | os.PathLike[str], number: int = 0) -> None:
        self.path, self.number = str(path), number
        try:
            with open(path, "rb") as stream:
                self._places = _tables(stream, number)
                stream.seek(0)
                self._data = stream.read()
            missing = [name for name in ("head", "hhea", "hmtx", "maxp", "cmap", "loca", "glyf") if name not in self._places]
            if missing:
                raise PdfError(f"it has no {', '.join(missing)} table")
            head, hhea = self.table("head"), self.table("hhea")
            self.units = struct.unpack_from(">H", head, 18)[0]
            self.box = struct.unpack_from(">4h", head, 36)
            self._long = struct.unpack_from(">h", head, 50)[0] == 1
            self.ascent, self.descent = struct.unpack_from(">hh", hhea, 4)
            self.glyphs = struct.unpack_from(">H", self.table("maxp"), 4)[0]
            wide = struct.unpack_from(">H", hhea, 34)[0]
            self._advances = struct.unpack_from(">" + "Hh" * wide, self.table("hmtx"))[::2]
            if not self.units or not self._advances:
                raise PdfError("it has no sizes")
            self.coverage = _Coverage(self.table("cmap"))
            self.names = _names(self.table("name")) if "name" in self._places else {}
        except OSError as error:
            raise PdfError(f"cannot read the font {self.path}: {error.strerror or error}") from error
        except (struct.error, IndexError, PdfError) as error:
            raise PdfError(f"cannot use the font {self.path}: {error}") from error
        self.family = self.names.get(1) or Path(self.path).stem

    def table(self, name: str) -> bytes:
        offset, length = self._places[name]
        return self._data[offset:offset + length]

    def glyph(self, char: str) -> int:
        glyph = self.coverage.glyph(ord(char))
        return glyph if glyph < self.glyphs else 0

    def advance(self, glyph: int) -> float:
        """The width of a glyph in thousandths of the text size."""
        return self._advances[min(glyph, len(self._advances) - 1)] * 1000 / self.units

    def _outlines(self) -> tuple[int, ...]:
        data = self.table("loca")
        if self._long:
            return struct.unpack_from(f">{self.glyphs + 1}L", data)
        return tuple(2 * offset for offset in struct.unpack_from(f">{self.glyphs + 1}H", data))

    def subset(self, used: Iterable[int]) -> bytes:
        """A font file with the outlines of these glyphs only. The glyphs keep their numbers."""
        try:
            return self._subset(used)
        except (struct.error, IndexError) as error:
            raise PdfError(f"the font {self.path} is damaged: {error}") from error

    def _subset(self, used: Iterable[int]) -> bytes:
        places, outlines = self._outlines(), self.table("glyf")
        wanted, queue = {0}, list(used)
        while queue:
            glyph = queue.pop()
            if glyph in wanted or glyph >= self.glyphs:
                continue
            wanted.add(glyph)
            queue += self._parts(outlines[places[glyph]:places[glyph + 1]])
        body, offsets, at = [], [], 0
        for glyph in range(max(wanted) + 1):
            offsets.append(at)
            if glyph in wanted:
                outline = outlines[places[glyph]:places[glyph + 1]]
                outline += bytes(-len(outline) % 4)
                body.append(outline)
                at += len(outline)
        offsets.append(at)
        count = len(offsets) - 1
        head = bytearray(self.table("head"))
        head[8:12] = bytes(4)
        head[50:52] = b"\0\1"  # long offsets
        hhea = bytearray(self.table("hhea"))
        wide = min(count, len(self._advances))
        hhea[34:36] = struct.pack(">H", wide)
        maxp = bytearray(self.table("maxp"))
        maxp[4:6] = struct.pack(">H", count)
        tables = {
            "glyf": b"".join(body), "head": bytes(head), "hhea": bytes(hhea), "hmtx": self.table("hmtx")[:4 * wide + 2 * (count - wide)],
            "loca": struct.pack(f">{len(offsets)}L", *offsets), "maxp": bytes(maxp),
        }
        tables.update({name: self.table(name) for name in ("cvt ", "fpgm", "prep") if name in self._places})
        return _font_file(tables)

    @staticmethod
    def _parts(outline: bytes) -> list[int]:
        """The glyphs a composite glyph is made of."""
        if len(outline) < 10 or struct.unpack_from(">h", outline)[0] >= 0:
            return []
        parts, at, more = [], 10, True
        while more:
            flags, glyph = struct.unpack_from(">HH", outline, at)
            parts.append(glyph)
            at += 4 + (4 if flags & 1 else 2) + (2 if flags & 8 else 4 if flags & 0x40 else 8 if flags & 0x80 else 0)
            more = bool(flags & 0x20)
        return parts


def _font_file(tables: dict[str, bytes]) -> bytes:
    def total(data: bytes) -> int:
        data += bytes(-len(data) % 4)
        return sum(struct.unpack(f">{len(data) // 4}L", data)) & 0xFFFFFFFF

    count = len(tables)
    power = count.bit_length() - 1
    out = [struct.pack(">LHHHH", 0x10000, count, 16 << power, power, 16 * count - (16 << power))]
    at, body, head_at = 12 + 16 * count, [], 0
    for name in sorted(tables):
        data = tables[name]
        head_at = at if name == "head" else head_at
        out.append(struct.pack(">4sLLL", name.encode("latin-1"), total(data), at, len(data)))
        body.append(data + bytes(-len(data) % 4))
        at += len(body[-1])
    made = bytearray(b"".join(out + body))
    made[head_at + 8:head_at + 12] = struct.pack(">L", (0xB1B0AFBA - total(bytes(made))) & 0xFFFFFFFF)
    return bytes(made)


class EmbeddedFont:
    """A ``TrueTypeFont`` in a style. Without a file of its own for bold or italic, the letters are thickened or slanted."""

    embedded = True

    def __init__(self, font: TrueTypeFont, bold: bool = False, italic: bool = False, fake_bold: bool = False, fake_italic: bool = False) -> None:
        self.font, self.bold, self.italic, self.fake_bold, self.fake_italic = font, bold, italic, fake_bold, fake_italic
        self.name, self.family = font.names.get(6) or Path(font.path).stem, font.family
        self._widths: dict[str, float] = {}

    def __repr__(self) -> str:
        return f"<EmbeddedFont {self.name}>"

    def covers(self, char: str) -> bool:
        return self.font.glyph(char) != 0

    def width(self, text: str, size: float = 1000) -> float:
        """The width of ``text``, all of whose characters are in this font."""
        widths = self._widths
        for char in text:
            if char not in widths:
                widths[char] = self.font.advance(self.font.glyph(char))
        return sum(map(widths.__getitem__, text)) * size / 1000


Font = StandardFont | EmbeddedFont

# -- finding fonts -----------------------------------------------------------------------------------------------

_LOOKALIKES = {  # fonts with the shapes of the standard ones and more letters
    "sans": ("liberation sans", "arial", "arimo", "nimbus sans", "freesans"),
    "serif": ("liberation serif", "times new roman", "tinos", "freeserif"),
    "mono": ("liberation mono", "courier new", "cousine", "freemono"),
}
_WIDE_FONTS = ("dejavu sans", "noto sans", "segoe ui", "segoe ui symbol", "arial unicode ms", "noto sans symbols", "noto sans symbols2",
               "noto sans math", "droid sans fallback", "wenquanyi zen hei", "microsoft yahei", "simsun", "ms gothic", "yu gothic",
               "malgun gothic", "stheiti", "apple sd gothic neo")
_EMPTY_FONTS = ("lastresort", "adobeblank", "notdef", "tofu", "redacted", "barcode")
_OTHER_NAMES = {"arial": "Helvetica", "helvetica neue": "Helvetica", "times": "Times", "times roman": "Times", "courier": "Courier",
                "helvetica": "Helvetica", "times new roman": "Times", "courier new": "Courier", "sans-serif": "Helvetica", "sans": "Helvetica",
                "serif": "Times", "monospace": "Courier", "mono": "Courier", "tkdefaultfont": "Helvetica", "tktextfont": "Helvetica",
                "tkfixedfont": "Courier", "tkheadingfont": "Helvetica", "": "Helvetica",
                "nimbus sans": "Helvetica", "nimbus roman": "Times", "nimbus mono ps": "Courier"}


def font_folders() -> list[str]:
    """The folders where this system keeps its fonts."""
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        found = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"), os.path.join(os.environ.get("LOCALAPPDATA", home), r"Microsoft\Windows\Fonts")]
    elif sys.platform == "darwin":
        found = ["/System/Library/Fonts", "/Library/Fonts", os.path.join(home, "Library/Fonts")]
    else:
        data = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local/share")
        found = ["/usr/share/fonts", "/usr/local/share/fonts", os.path.join(data, "fonts"), os.path.join(home, ".fonts")]
    return [folder for folder in found if os.path.isdir(folder)]


class _Entry:
    """A font file in the index. Only its names are read until a character is looked for."""

    __slots__ = ("path", "number", "family", "bold", "italic", "plain", "_coverage", "_font")

    def __init__(self, path: str, number: int, family: str, bold: bool, italic: bool, plain: bool) -> None:
        self.path, self.number, self.family, self.bold, self.italic, self.plain = path, number, family, bold, italic, plain
        self._coverage: _Coverage | bool | None = None
        self._font: TrueTypeFont | bool | None = None

    def covers(self, char: str) -> bool:
        if self._coverage is None:
            try:
                with open(self.path, "rb") as stream:
                    offset, length = _tables(stream, self.number)["cmap"]
                    stream.seek(offset)
                    self._coverage = _Coverage(stream.read(length))
            except (OSError, struct.error, IndexError, PdfError):
                self._coverage = False  # a damaged file on this system is not this document's problem
        return bool(self._coverage) and self._coverage.glyph(ord(char)) != 0  # type: ignore[union-attr]

    def font(self) -> TrueTypeFont | None:
        if self._font is None:
            try:
                self._font = TrueTypeFont(self.path, self.number)
            except PdfError:
                self._font = False
        return self._font or None  # type: ignore[return-value]


class FontBook:
    """The fonts of the system. It reads their names when a document first needs one, and never again.

    ``folders`` are searched with everything below them; without them ``font_folders()`` is."""

    def __init__(self, folders: Iterable[str] | None = None) -> None:
        self._folders = None if folders is None else list(folders)
        self._lock = threading.RLock()  # a layout can run beside the window
        self._entries: list[_Entry] | None = None
        self._families: dict[str, list[_Entry]] = {}
        self._faces: dict[tuple[str, int, bool, bool], EmbeddedFont] = {}
        self._chosen: dict[tuple[str, bool, bool], Font] = {}
        self._fallbacks: dict[tuple[str, str, bool, bool], Font | None] = {}
        self._reported: set[str] = set()

    # -- the index -------------------------------------------------------------------------------------------

    def _index(self) -> list[_Entry]:
        with self._lock:
            if self._entries is None:
                entries: list[_Entry] = []
                for folder in font_folders() if self._folders is None else self._folders:
                    for base, folders, files in os.walk(folder):
                        folders.sort()
                        for name in sorted(files):
                            if name.lower().endswith((".ttf", ".ttc", ".otf")):
                                entries += self._read(os.path.join(base, name))
                entries.sort(key=lambda entry: (not entry.plain, len(entry.family), entry.family, entry.path))
                for entry in entries:
                    self._families.setdefault(entry.family.lower(), []).append(entry)
                self._entries = entries
            return self._entries

    @staticmethod
    def _read(path: str) -> list[_Entry]:
        found: list[_Entry] = []
        try:
            with open(path, "rb") as stream:
                head = stream.read(12)
                count = struct.unpack(">L", head[8:12])[0] if head[:4] == b"ttcf" else 1
                for number in range(min(count, 64)):
                    places = _tables(stream, number)
                    if not {"glyf", "loca", "cmap", "name", "head", "hmtx"} <= set(places):
                        continue

                    def table(name: str, places: dict[str, tuple[int, int]] = places) -> bytes:
                        stream.seek(places[name][0])  # noqa: B023 - called at once
                        return stream.read(places[name][1])  # noqa: B023

                    names, style = _names(table("name")), struct.unpack_from(">H", table("head"), 44)[0]
                    weight, stretch, licence = 400, 5, 0
                    if "OS/2" in places:
                        _version, _average, weight, stretch, licence = struct.unpack_from(">HhHHH", table("OS/2"))
                    family = names.get(1, "")
                    if not family or licence & 0xF == 2 or any(word in family.lower().replace(" ", "") for word in _EMPTY_FONTS):
                        continue  # 2: the owner does not allow the font to be put in a document
                    bold, italic = bool(style & 1), bool(style & 2)
                    found.append(_Entry(path, number, family, bold, italic, 350 <= weight <= 450 and stretch == 5 and not italic))
        except (OSError, struct.error, IndexError, PdfError):
            pass  # not a font this module can use
        return found

    def _face(self, entry: _Entry, bold: bool, italic: bool) -> EmbeddedFont | None:
        """The face of the entry's family that is nearest to the style."""
        family = self._families.get(entry.family.lower(), [entry])
        best = min(family, key=lambda other: ((other.bold != bold) + (other.italic != italic), other.bold and not bold, other.italic and not italic))
        key = (best.path, best.number, bold, italic)
        if key not in self._faces:
            font = best.font()
            if font is None:
                return None
            self._faces[key] = EmbeddedFont(font, bold, italic, bold and not best.bold, italic and not best.italic)
        return self._faces[key]

    # -- choosing ----------------------------------------------------------------------------------------------

    def font(self, family: str = "Helvetica", bold: bool = False, italic: bool = False) -> Font:
        """The font of a family: a standard one, an installed one, or the standard font that is most like it."""
        bold, italic = bool(bold), bool(italic)
        key = (family, bold, italic)
        found = self._chosen.get(key)
        if found is None:
            with self._lock:
                found = self._chosen[key] = self._choose(family, bold, italic)
        return found

    def _choose(self, family: str, bold: bool, italic: bool) -> Font:
        name = family.strip().lower()
        if name in _OTHER_NAMES:
            return _FAMILIES[_OTHER_NAMES[name], bold, italic]
        if family in STANDARD_FONTS:
            font = STANDARD_FONTS[family]
            return font if font.generic == "symbol" else _FAMILIES[font.family, font.bold or bold, font.italic or italic]
        self._index()
        for entry in self._families.get(name, ()):
            face = self._face(entry, bold, italic)
            if face is not None:
                return face
        mono = any(part in name for part in ("mono", "courier", "code", "consol", "terminal", "fixed", "menlo"))
        serif = "sans" not in name and any(part in name for part in ("serif", "times", "roman", "georgia", "garamond", "cambria", "palatino", "book"))
        instead = "Courier" if mono else "Times" if serif else "Helvetica"
        self._report(f"family {name}", f"The font {family!r} cannot be put in a PDF: it is not installed, has no TrueType outlines or its licence forbids it. "
                     f"{instead} is used instead.")
        return _FAMILIES[instead, bold, italic]

    def _report(self, what: str, message: str) -> None:
        if what not in self._reported:
            self._reported.add(what)
            warnings.warn(message, FontWarning, stacklevel=2)

    def _fallback(self, char: str, first: Font) -> Font | None:
        """A font that has a character ``first`` lacks."""
        generic = getattr(first, "generic", "sans")
        key = (char, generic, first.bold, first.italic)
        if key in self._fallbacks:
            return self._fallbacks[key]
        with self._lock:
            found = self._search(char, generic, first.bold, first.italic)
            self._fallbacks[key] = found
        return found

    def _search(self, char: str, generic: str, bold: bool, italic: bool) -> Font | None:
        letter = char.isalpha()
        if not letter:  # arrows, signs and ticks need no font in the file
            for name in ("Helvetica", "Symbol", "ZapfDingbats"):
                if STANDARD_FONTS[name].covers(char):
                    return STANDARD_FONTS[name]
        if not 0xE000 <= ord(char) < 0xF900 and unicodedata.category(char) not in ("Cn", "Cs", "Co"):  # those mean nothing outside one font
            entries = self._index()
            preferred = (entry for name in (*_LOOKALIKES.get(generic, ()), *_WIDE_FONTS) for entry in self._families.get(name, ()))
            for entry in itertools.chain(preferred, entries):
                if entry.covers(char):
                    face = self._face(entry, bold, italic)
                    if face is not None and face.covers(char):
                        return face
                    font = entry.font()  # the bold file of a family can have fewer letters
                    if font is not None:
                        return EmbeddedFont(font, bold, italic, bold and not entry.bold, italic and not entry.italic)
        return STANDARD_FONTS["Symbol"] if STANDARD_FONTS["Symbol"].covers(char) else None

    def split(self, text: str, family: str = "Helvetica", bold: bool = False, italic: bool = False) -> list[tuple[Font, str]]:
        """``text`` cut into parts that each have one font. Characters that show nothing are dropped, and those
        without a font become ``MISSING``."""
        first = self.font(family, bold, italic)
        if first.embedded is False and first.codes is _WIN_ANSI and _ALWAYS_PLAIN.fullmatch(text):  # type: ignore[union-attr]
            return [(first, text)] if text else []
        text = unicodedata.normalize("NFC", text.expandtabs(4))
        parts: list[tuple[Font, list[str]]] = []
        for word in re.findall(r"\w+|\W", text):
            # A word in two fonts looks broken: one letter that is missing moves the whole word.
            other = next((self._fallback(char, first) for char in word if char.isalpha() and not first.covers(char)), None)
            for char in word:
                if unicodedata.category(char) in ("Cc", "Cf") or 0xFE00 <= ord(char) <= 0xFE0F:
                    continue
                font: Font | None = other if other is not None and other.covers(char) else first if first.covers(char) else None
                if font is None and parts and parts[-1][0].covers(char) and parts[-1][0].embedded:
                    font = parts[-1][0]
                if font is None:
                    font = self._fallback(char, first)
                if font is None:
                    self._report(f"U+{ord(char):04X}", f"No font on this system has the character U+{ord(char):04X} "
                                 f"({unicodedata.name(char, 'unnamed')}). A hollow box is shown for it.")
                    font, char = STANDARD_FONTS["ZapfDingbats"], MISSING
                if parts and parts[-1][0] is font:
                    parts[-1][1].append(char)
                else:
                    parts.append((font, [char]))
        return [(font, "".join(chars)) for font, chars in parts]

    def width(self, text: str, family: str = "Helvetica", size: float = 11, bold: bool = False, italic: bool = False) -> float:
        """The width of a line of text in points."""
        first = self.font(family, bold, italic)
        try:
            return first.width(text, size) if not first.embedded else sum(font.width(part, size) for font, part in self.split(text, family, bold, italic))
        except KeyError:
            return sum(font.width(part, size) for font, part in self.split(text, family, bold, italic))


fonts = FontBook()  # shared: the names of the installed fonts are read once per program


# -- pictures ----------------------------------------------------------------------------------------------------


# Where a photo goes that is stored turned or mirrored, by the orientation in its Exif data: a matrix for a box of 1 x 1.
_TURNS = {1: (1, 0, 0, 1, 0, 0), 2: (-1, 0, 0, 1, 1, 0), 3: (-1, 0, 0, -1, 1, 1), 4: (1, 0, 0, -1, 0, 1),
          5: (0, -1, -1, 0, 1, 1), 6: (0, -1, 1, 0, 0, 1), 7: (0, 1, 1, 0, 0, 0), 8: (0, 1, -1, 0, 1, 0)}


def _orientation(exif: bytes) -> int:
    """The orientation in the Exif data of a photo; 1, upright, when it has none or is not readable."""
    try:
        order = {b"II": "<", b"MM": ">"}[exif[:2]]
        start = struct.unpack_from(order + "L", exif, 4)[0]
        for place in range(struct.unpack_from(order + "H", exif, start)[0]):
            tag, _kind, _count, value = struct.unpack_from(order + "HHLH", exif, start + 2 + 12 * place)
            if tag == 0x112:
                return value if value in _TURNS else 1
    except (KeyError, struct.error):
        pass  # the picture itself can be good
    return 1


class Image:
    """A picture for a PDF: ``width`` and ``height`` in pixels as it is seen and ``data``, the file it came from (PNG or
    JPEG). A photo that a camera stored on its side is turned upright."""

    def __init__(self, data: bytes) -> None:
        self.data = bytes(data)
        self.turned = 1  # as in Exif
        self.kind = "png" if self.data[:8] == b"\x89PNG\r\n\x1a\n" else "jpeg" if self.data[:2] == b"\xff\xd8" else ""
        if not self.kind:
            raise PdfError("The picture is neither PNG nor JPEG.")
        self._parts: tuple[dict[str, str], bytes, tuple[dict[str, str], bytes] | None]
        try:
            self._parts = self._read_png() if self.kind == "png" else self._read_jpeg()
        except (struct.error, IndexError, zlib.error) as error:
            raise PdfError(f"The {self.kind.upper()} picture is damaged: {error}") from error

    @classmethod
    def load(cls, source: Any) -> Image:
        """From a path, the bytes of a PNG or JPEG file, a ``tk.PhotoImage`` or a Pillow image.

        Other files (GIF, WebP, BMP) are read with Pillow when it is installed."""
        if isinstance(source, Image):
            return source
        if isinstance(source, bytes | bytearray | memoryview):
            return cls(bytes(source))
        if isinstance(source, str | os.PathLike):
            try:
                path = Path(source)
                if path.exists() and not path.is_file() and not path.is_dir():  # reading a device or a pipe may never end
                    raise ValueError("it is not a file")
                data = path.read_bytes()
            except (OSError, ValueError) as error:
                raise PdfError(f"Cannot read the picture {os.fspath(source)}: {getattr(error, 'strerror', None) or error}") from error
            if data[:8] == b"\x89PNG\r\n\x1a\n" or data[:2] == b"\xff\xd8":
                return cls(data)
            try:
                from PIL import Image as pillow
            except ImportError as error:
                raise PdfError(f"{Path(source).name} is neither PNG nor JPEG. Other pictures need the Pillow package: pip install Pillow") from error
            try:
                with pillow.open(io.BytesIO(data)) as opened:
                    return cls._from_pillow(opened)
            except (OSError, ValueError, pillow.DecompressionBombError) as error:
                raise PdfError(f"Cannot read the picture {Path(source).name}: {error}") from error
        if hasattr(source, "tk") and hasattr(source, "subsample"):  # a tk.PhotoImage
            if not source.width() or not source.height():
                raise PdfError("The picture is empty.")
            return cls(source.tk.call(source, "data", "-format", "png"))
        if hasattr(source, "convert") and hasattr(source, "save"):
            return cls._from_pillow(source)
        raise ValueError(f"source must be a path, bytes, a PhotoImage or a Pillow image, not {source!r}")

    @classmethod
    def _from_pillow(cls, picture: Any) -> Image:
        buffer = io.BytesIO()
        (picture if picture.mode in ("RGB", "RGBA", "L") else picture.convert("RGBA")).save(buffer, format="PNG")
        return cls(buffer.getvalue())

    # -- JPEG: the file itself goes into the PDF ----------------------------------------------------------------

    def _read_jpeg(self) -> tuple[dict[str, str], bytes, None]:
        data, at, adobe, frame = self.data, 2, False, -1
        while True:
            while data[at] != 0xFF:
                at += 1
            while data[at] == 0xFF:
                at += 1
            marker = data[at]
            at += 1
            if marker == 0x01 or 0xD0 <= marker <= 0xD8:
                continue
            if marker in (0xD9, 0xDA):
                if frame < 0:
                    raise PdfError("The JPEG picture has no size.")
                break  # the pixels: a file that ends before them is damaged
            length = struct.unpack_from(">H", data, at)[0]
            if marker == 0xEE and data[at + 2:at + 7] == b"Adobe":
                adobe = True
            if marker == 0xE1 and data[at + 2:at + 8] == b"Exif\0\0":
                self.turned = _orientation(data[at + 8:at + length])
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                frame = at
            at += length
        bits, self.height, self.width, parts = struct.unpack_from(">BHHB", data, frame + 2)
        if parts not in (1, 3, 4) or not self.width or not self.height or bits != 8:
            raise PdfError(f"This kind of JPEG picture ({parts} colours of {bits} bits) cannot be put in a PDF.")
        space = {1: "/DeviceGray", 3: "/DeviceRGB", 4: "/DeviceCMYK"}[parts]
        entries = {"Width": str(self.width), "Height": str(self.height), "ColorSpace": space, "BitsPerComponent": "8", "Filter": "/DCTDecode"}
        if self.turned >= 5:  # it lies on its side
            self.width, self.height = self.height, self.width
        if parts == 4 and adobe:
            entries["Decode"] = "[1 0 1 0 1 0 1 0]"  # Adobe stores the inks the other way round
        return entries, data, None

    # -- PNG: its rows are compressed the way a PDF wants them ---------------------------------------------------

    def _read_png(self) -> tuple[dict[str, str], bytes, tuple[dict[str, str], bytes] | None]:
        at, packed, colours, clear = 8, [], b"", b""
        header = b""
        while at + 8 <= len(self.data):
            length, kind = struct.unpack_from(">L4s", self.data, at)
            body = self.data[at + 8:at + 8 + length]
            if len(body) < length:
                raise PdfError("The PNG picture is cut off.")
            if kind == b"IHDR":
                header = body
            elif kind == b"PLTE":
                colours = body
            elif kind == b"tRNS":
                clear = body
            elif kind == b"IDAT":
                packed.append(body)
            elif kind == b"IEND":
                break
            at += 12 + length
        self.width, self.height, bits, colour, _method, _filter, laced = struct.unpack(">LLBBBBB", header)
        parts = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour)
        if parts is None or bits not in (1, 2, 4, 8, 16) or not self.width or not self.height:
            raise PdfError("This kind of PNG picture is unknown.")
        if self.width * self.height > MAX_PIXELS:
            raise PdfError(f"The picture is too large: {self.width} x {self.height} pixels.")
        if colour == 3 and not colours:
            raise PdfError("The PNG picture has no palette.")
        stream = b"".join(packed)
        rows = _unpack(stream, _png_length(self.width, self.height, bits * parts, laced))  # also finds a damaged file now, not in the reader
        if laced:
            rows, stream = _unlace(rows, self.width, self.height, bits * parts), b""
        space = {0: "/DeviceGray", 2: "/DeviceRGB", 4: "/DeviceGray", 6: "/DeviceRGB"}.get(colour) or (
            f"[/Indexed /DeviceRGB {len(colours) // 3 - 1} <{colours[:len(colours) // 3 * 3].hex()}>]")

        def part(rows: bytes, space: str, count: int, bits: int = bits, ready: bytes = b"") -> tuple[dict[str, str], bytes]:
            predictor = f"<< /Predictor 15 /Colors {count} /BitsPerComponent {bits} /Columns {self.width} >>"
            entries = {"ColorSpace": space, "BitsPerComponent": str(bits), "Filter": "/FlateDecode", "DecodeParms": predictor}
            return entries, ready or zlib.compress(rows, 6)

        if colour in (4, 6):
            # A PNG filter works on each byte of a pixel by itself, so the colours and the alpha can be parted as they are.
            size, wide = bits // 8, bits // 8 * parts
            line = self.width * wide + 1
            shades, alphas = [], []
            for start in range(0, len(rows), line):
                row = rows[start:start + line]
                inks = bytearray(self.width * (wide - size))
                for byte in range(wide - size):
                    inks[byte::wide - size] = row[1 + byte::wide]
                alpha = bytearray(self.width * size)
                for byte in range(size):
                    alpha[byte::size] = row[1 + wide - size + byte::wide]
                shades += [row[:1], inks]
                alphas += [row[:1], alpha]
            entries, body = part(b"".join(shades), space, parts - 1)
            return entries, body, part(b"".join(alphas), "/DeviceGray", 1)
        entries, body = part(rows, space, parts, ready=stream)
        if clear and colour == 3:
            seen = _unfilter(rows, (self.width * bits + 7) // 8, 1)
            values = clear[:256] + b"\xff" * (256 - len(clear[:256]))
            row_size = (self.width * bits + 7) // 8
            lines = []
            for start in range(0, len(seen), row_size):
                line_of = seen[start:start + row_size]
                if bits < 8:
                    line_of = bytes(byte >> shift & (1 << bits) - 1 for byte in line_of for shift in range(8 - bits, -1, -bits))[:self.width]
                lines.append(b"\0" + line_of.translate(values))
            return entries, body, part(b"".join(lines), "/DeviceGray", 1, 8)
        if clear and colour in (0, 2) and len(clear) >= 2 * parts:
            entries["Mask"] = "[" + " ".join(f"{value} {value}" for value in struct.unpack_from(f">{parts}H", clear)) + "]"
        return entries, body, None


_LACES = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))  # x, y, step x, step y


def _laced_sizes(width: int, height: int) -> Iterator[tuple[int, int, int, int, int, int]]:
    for x, y, across, down in _LACES:
        wide, high = (width - x + across - 1) // across, (height - y + down - 1) // down
        if wide > 0 and high > 0:
            yield x, y, across, down, wide, high


def _png_length(width: int, height: int, pixel: int, laced: int) -> int:
    if not laced:
        return height * (1 + (width * pixel + 7) // 8)
    return sum(high * (1 + (wide * pixel + 7) // 8) for *_rest, wide, high in _laced_sizes(width, height))


def _unpack(stream: bytes, length: int) -> bytes:
    rows = zlib.decompressobj().decompress(stream, length)  # never more than the header promised
    if len(rows) < length:
        raise PdfError("The PNG picture is cut off.")
    return rows


def _unfilter(rows: bytes, size: int, pixel: int) -> bytes:
    """The bytes of a PNG without its filters. ``size`` is the length of a row and ``pixel`` that of a pixel."""
    out, above = bytearray(), bytearray(size)
    for start in range(0, len(rows), size + 1):
        kind, row = rows[start], bytearray(rows[start + 1:start + 1 + size])
        if kind == 1:
            for at in range(pixel, size):
                row[at] = (row[at] + row[at - pixel]) & 255
        elif kind == 2:
            row = bytearray((byte + up) & 255 for byte, up in zip(row, above))
        elif kind == 3:
            for at in range(size):
                row[at] = (row[at] + ((row[at - pixel] if at >= pixel else 0) + above[at] >> 1)) & 255
        elif kind == 4:
            for at in range(size):
                left, up, corner = (row[at - pixel], above[at], above[at - pixel]) if at >= pixel else (0, above[at], 0)
                guess = left + up - corner
                far = abs(guess - left), abs(guess - up), abs(guess - corner)
                row[at] = (row[at] + (left if far[0] <= far[1] and far[0] <= far[2] else up if far[1] <= far[2] else corner)) & 255
        elif kind:
            raise PdfError("The PNG picture is damaged.")
        out += row
        above = row
    return bytes(out)


def _unlace(rows: bytes, width: int, height: int, pixel: int) -> bytes:
    """The rows of an interlaced PNG in their usual order, unfiltered, each with a filter byte of zero."""
    size, line = max(1, pixel // 8), (width * pixel + 7) // 8
    out, start = [bytearray(line) for _row in range(height)], 0
    for x, y, across, down, wide, high in _laced_sizes(width, height):
        row_size = (wide * pixel + 7) // 8
        length = high * (row_size + 1)
        plain = _unfilter(rows[start:start + length], row_size, size)
        start += length
        for number in range(high):
            row, target = plain[number * row_size:(number + 1) * row_size], out[y + number * down]
            if pixel >= 8:
                for byte in range(size):
                    target[x * size + byte::across * size] = row[byte::size]
            else:
                for column in range(wide):
                    value = row[column * pixel // 8] >> 8 - pixel - column * pixel % 8 & (1 << pixel) - 1
                    place = (x + column * across) * pixel
                    target[place // 8] |= value << 8 - pixel - place % 8
    return b"".join(b"\0" + bytes(row) for row in out)


# -- writing -----------------------------------------------------------------------------------------------------


def _literal(data: bytes) -> str:
    """A PDF string. Brackets and backslashes are escaped, and so is everything that is not plain ASCII."""
    if re.fullmatch(rb"[ -'*-\[\]-~]*", data):
        return f"({data.decode('ascii')})"
    return "(" + "".join(chr(byte) if 32 <= byte < 127 and byte not in b"()\\" else f"\\{byte:03o}" for byte in data) + ")"


def _text_string(text: str) -> str:
    """A string of the document information: Unicode when it has to be."""
    if text.isascii():
        return _literal(text.encode("ascii"))
    return "<" + (b"\xfe\xff" + text.encode("utf-16-be", "replace")).hex() + ">"


def _n(value: float) -> str:
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    if "n" in text:  # nan, inf
        raise ValueError(f"a length must be a finite number, not {value!r}")
    return "0" if text == "-0" else text


def _name(text: str) -> str:
    return "".join(char if char.isascii() and (char.isalnum() or char in "-_+.") else "" for char in text) or "Font"


def _ink(colour: Any, operator: str, name: str = "colour") -> str:
    return " ".join(_n(part / 255) for part in rgb(colour, name)) + " " + operator


class Page:
    """One page. ``width`` and ``height`` are in points. Made by ``Pdf.add_page``."""

    def __init__(self, pdf: Pdf, width: float, height: float) -> None:
        self.pdf, self.width, self.height = pdf, width, height
        self._out: list[str] = []
        self._fonts: set[str] = set()
        self._images: set[str] = set()
        self._links: list[tuple[float, float, float, float, str]] = []

    def text(self, x: float, y: float, text: str, family: str = "Helvetica", size: float = 11, bold: bool = False, italic: bool = False,
             colour: Any = "#000000", angle: float = 0) -> float:
        """Write one line that starts at ``x`` with its baseline at ``y``, turned counter-clockwise by ``angle`` degrees.
        Returns its width."""
        across, turn = 0.0, math.radians(angle)
        for font, part in self.pdf.fonts.split(str(text), family, bold, italic):
            self.glyphs(x + across * math.cos(turn), y - across * math.sin(turn), part, font, size, colour, angle)
            across += font.width(part, size)
        return across

    def glyphs(self, x: float, y: float, text: str, font: Font, size: float, colour: Any = "#000000", angle: float = 0) -> None:
        """Write text in a font that has all of its characters (what ``FontBook.split`` returns)."""
        if not size > 0:
            raise ValueError(f"size must be above 0, not {size!r}")
        name, shown = self.pdf._use_font(font, text)
        self._fonts.add(name)
        cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        slant = 0.21 if font.fake_italic else 0
        place = " ".join(_n(value) for value in (cos, sin, slant * cos - sin, slant * sin + cos, x, self.height - y))
        heavy = f"{_ink(colour, 'RG')} {_n(size / 30)} w 2 Tr " if font.fake_bold else ""
        end = " 0 Tr" if font.fake_bold else ""
        self._out.append(f"BT /{name} {_n(size)} Tf {_ink(colour, 'rg')} {heavy}{place} Tm {shown} Tj{end} ET")

    def line(self, x1: float, y1: float, x2: float, y2: float, colour: Any = "#000000", width: float = 1) -> None:
        """A straight line."""
        self._out.append(f"{_ink(colour, 'RG')} {_n(width)} w {_n(x1)} {_n(self.height - y1)} m {_n(x2)} {_n(self.height - y2)} l S")

    def _shape(self, path: str, fill: Any, outline: Any, width: float) -> None:
        if not fill and not outline:
            return
        inks = ([_ink(fill, "rg", "fill")] if fill else []) + ([_ink(outline, "RG", "outline"), _n(width), "w"] if outline else [])
        self._out.append(" ".join([*inks, path, "B" if fill and outline else "f" if fill else "S"]))

    def rect(self, x: float, y: float, width: float, height: float, fill: Any = "", outline: Any = "", line_width: float = 1) -> None:
        """A rectangle; an empty ``fill`` or ``outline`` leaves that part out."""
        self._shape(f"{_n(x)} {_n(self.height - y - height)} {_n(width)} {_n(height)} re", fill, outline, line_width)

    def round_rect(self, x: float, y: float, width: float, height: float, radius: float, fill: Any = "", outline: Any = "", line_width: float = 1) -> None:
        """A rectangle with rounded corners."""
        self._shape(self._round_path(x, y, width, height, radius), fill, outline, line_width)

    def _round_path(self, x: float, y: float, width: float, height: float, radius: float) -> str:
        radius = max(0.0, min(radius, width / 2, height / 2))
        if not radius:
            return f"{_n(x)} {_n(self.height - y - height)} {_n(width)} {_n(height)} re"
        low, bend = self.height - y - height, radius * 0.44772  # how far the handles of the curve are from the corner
        right, high = x + width, low + height
        points = [((x + radius, low),), ((right - radius, low),), ((right - bend, low), (right, low + bend), (right, low + radius)),
                  ((right, high - radius),), ((right, high - bend), (right - bend, high), (right - radius, high)),
                  ((x + radius, high),), ((x + bend, high), (x, high - bend), (x, high - radius)),
                  ((x, low + radius),), ((x, low + bend), (x + bend, low), (x + radius, low))]
        steps = []
        for number, step in enumerate(points):
            steps.append(" ".join(f"{_n(across)} {_n(up)}" for across, up in step) + (" m" if not number else " l" if len(step) == 1 else " c"))
        return " ".join(steps) + " h"

    def polygon(self, points: Sequence[tuple[float, float]], fill: Any = "", outline: Any = "", line_width: float = 1, closed: bool = True) -> None:
        """A shape with straight sides, or with ``closed=False`` a line through the points. Corners and ends are round."""
        if len(points) < 2:
            return
        path = " ".join(f"{_n(x)} {_n(self.height - y)} {'l' if number else 'm'}" for number, (x, y) in enumerate(points))
        self._shape("1 J 1 j " + path + (" h" if closed else ""), fill if closed else "", outline, line_width)

    def image(self, x: float, y: float, width: float, height: float, image: Image) -> None:
        """A picture stretched to a box."""
        name = self.pdf._use_image(image)
        self._images.add(name)
        a, b, c, d, right, up = _TURNS[image.turned]
        place = (a * width, b * height, c * width, d * height, x + right * width, self.height - y - height + up * height)
        self._out.append(f"q {' '.join(map(_n, place))} cm /{name} Do Q")

    def link(self, x: float, y: float, width: float, height: float, url: str) -> None:
        """Make an area open an address."""
        if not str(url).strip():
            raise ValueError("url must not be empty")
        self._links.append((x, self.height - y - height, x + width, self.height - y, str(url)))

    @contextlib.contextmanager
    def clip(self, x: float, y: float, width: float, height: float, radius: float = 0) -> Iterator[None]:
        """Within this ``with`` block only what is inside the box shows."""
        self._out.append(f"q {self._round_path(x, y, width, height, radius)} W n")
        try:
            yield
        finally:
            self._out.append("Q")


class Pdf:
    """A PDF document. Add pages, draw on them, then ``save(path)`` or ``to_bytes()``."""

    def __init__(self, title: str = "", author: str = "", subject: str = "", keywords: str = "", creator: str = "TKraft",
                 created: datetime.datetime | None = None, font_book: FontBook | None = None) -> None:
        self.title, self.author, self.subject, self.keywords, self.creator = title, author, subject, keywords, creator
        self.created = created
        self.fonts = font_book or fonts
        self.pages: list[Page] = []
        self._font_names: dict[Any, str] = {}
        self._used: dict[int, tuple[TrueTypeFont, str, dict[int, str]]] = {}
        self._image_names: dict[bytes, tuple[str, Image]] = {}

    def add_page(self, size: str | Sequence[float] = "A4", landscape: bool = False) -> Page:
        """A new page at the end."""
        page = Page(self, *page_size(size, landscape))
        self.pages.append(page)
        return page

    # -- resources -----------------------------------------------------------------------------------------------

    def _use_font(self, font: Font, text: str) -> tuple[str, str]:
        """The name of the font in the file and the text as the font wants it."""
        if isinstance(font, StandardFont):
            name = self._font_names.setdefault(font.name, f"F{len(self._font_names) + 1}")
            return name, font.encode(text)
        source = font.font
        name = self._font_names.setdefault(id(source), f"F{len(self._font_names) + 1}")
        seen = self._used.setdefault(id(source), (source, name, {}))[2]
        shown = []
        for char in text:
            glyph = source.glyph(char)
            seen.setdefault(glyph, char)
            shown.append(f"{glyph:04X}")
        return name, f"<{''.join(shown)}>"

    def _use_image(self, image: Image) -> str:
        key = hashlib.sha256(image.data).digest()
        if key not in self._image_names:
            self._image_names[key] = f"I{len(self._image_names) + 1}", image
        return self._image_names[key][0]

    # -- the file --------------------------------------------------------------------------------------------------

    def to_bytes(self) -> bytes:
        """The whole file."""
        writer = _Writer()
        catalogue, pages, resources = writer.reserve(), writer.reserve(), writer.reserve()
        numbers: dict[str, int] = {}
        for font, name in ((STANDARD_FONTS[key], name) for key, name in self._font_names.items() if isinstance(key, str)):
            encoding = "" if font.generic == "symbol" else " /Encoding /WinAnsiEncoding"
            numbers[name] = writer.add(f"<< /Type /Font /Subtype /Type1 /BaseFont /{font.name}{encoding} >>")
        for source, name, seen in self._used.values():
            numbers[name] = _embed(writer, source, seen)
        for name, image in self._image_names.values():
            numbers[name] = _write_image(writer, image)
        made = []
        for page in self.pages or [Page(self, *PAGE_SIZES["A4"])]:  # a PDF without a page cannot be opened
            body = writer.stream({"Filter": "/FlateDecode"}, zlib.compress("\n".join(page._out).encode("ascii"), 6))
            links = [writer.add(f"<< /Type /Annot /Subtype /Link /Rect [{_n(left)} {_n(low)} {_n(right)} {_n(high)}] /Border [0 0 0] "
                                f"/A << /S /URI /URI {_literal(_address(url).encode('ascii'))} >> >>") for left, low, right, high, url in page._links]
            notes = f" /Annots [{' '.join(f'{number} 0 R' for number in links)}]" if links else ""
            made.append(writer.add(f"<< /Type /Page /Parent {pages} 0 R /MediaBox [0 0 {_n(page.width)} {_n(page.height)}] /Resources {resources} 0 R "
                                   f"/Contents {body} 0 R{notes} >>"))
        writer.fill(pages, f"<< /Type /Pages /Count {len(made)} /Kids [{' '.join(f'{number} 0 R' for number in made)}] >>")

        def listed(first: str) -> str:
            return " ".join(f"/{name} {number} 0 R" for name, number in numbers.items() if name[0] == first)

        writer.fill(resources, f"<< /Font << {listed('F')} >> /XObject << {listed('I')} >> /ProcSet [/PDF /Text /ImageB /ImageC /ImageI] >>")
        writer.fill(catalogue, f"<< /Type /Catalog /Pages {pages} 0 R /ViewerPreferences << /DisplayDocTitle {'true' if self.title else 'false'} >> >>")
        created = self.created or datetime.datetime.now().astimezone()
        zone = created.strftime("%z")
        facts = {"Title": self.title, "Author": self.author, "Subject": self.subject, "Keywords": self.keywords, "Creator": self.creator, "Producer": "TKraft"}
        entries = " ".join(f"/{name} {_text_string(str(text))}" for name, text in facts.items() if text)
        info = writer.add(f"<< {entries} /CreationDate (D:{created:%Y%m%d%H%M%S}{f'{zone[:3]}{chr(39)}{zone[3:5]}{chr(39)}' if zone else ''}) >>")
        return writer.finish(catalogue, info)

    def save(self, target: str | os.PathLike[str] | IO[bytes]) -> None:
        """Write the file to a path or an open binary stream. A file that is there is replaced only once the new
        one is complete."""
        write_file(target, self.to_bytes())


def write_file(target: str | os.PathLike[str] | IO[bytes], data: bytes) -> None:
    """Write bytes to a path, by way of a temporary file beside it, or to an open stream."""
    if hasattr(target, "write"):
        target.write(data)  # type: ignore[union-attr]
        return
    path = os.path.realpath(os.fspath(target))  # type: ignore[arg-type]
    if os.path.exists(path) and not os.path.isfile(path) or not os.access(os.path.dirname(path), os.W_OK):
        with open(path, "wb") as stream:  # a device, or a file in a folder where no other can be made
            stream.write(data)
        return
    handle, beside = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".pdf-")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        if os.path.exists(path):
            mode = os.stat(path).st_mode & 0o7777
        else:
            mask = os.umask(0)
            os.umask(mask)
            mode = 0o666 & ~mask
        os.chmod(beside, mode)
        os.replace(beside, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(beside)
        raise


def _address(url: str) -> str:
    """An address in the ASCII form a PDF asks for."""
    return quote(url.strip().encode("utf-8", "replace"), safe="%/:=&?~#+!$,;'@()*[]")


class _Writer:
    """The numbered objects of a PDF file and the list of where they are."""

    def __init__(self) -> None:
        self.objects: list[bytes] = []

    def reserve(self) -> int:
        self.objects.append(b"")
        return len(self.objects)

    def fill(self, number: int, body: str | bytes) -> None:
        self.objects[number - 1] = body.encode("latin-1") if isinstance(body, str) else body

    def add(self, body: str | bytes) -> int:
        number = self.reserve()
        self.fill(number, body)
        return number

    def stream(self, entries: dict[str, str], data: bytes) -> int:
        listed = " ".join(f"/{name} {value}" for name, value in entries.items())
        return self.add(f"<< {listed} /Length {len(data)} >>\nstream\n".encode("latin-1") + data + b"\nendstream")

    def finish(self, catalogue: int, info: int) -> bytes:
        out, places, at = [b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"], [], 0
        at = len(out[0])
        for number, body in enumerate(self.objects, 1):
            places.append(at)
            out.append(b"%d 0 obj\n%b\nendobj\n" % (number, body))
            at += len(out[-1])
        mark = hashlib.md5(b"".join(out), usedforsecurity=False).hexdigest()
        out.append(b"xref\n0 %d\n0000000000 65535 f \n" % (len(places) + 1) + b"".join(b"%010d 00000 n \n" % place for place in places))
        out.append(f"trailer\n<< /Size {len(places) + 1} /Root {catalogue} 0 R /Info {info} 0 R /ID [<{mark}> <{mark}>] >>\nstartxref\n{at}\n%%EOF\n".encode())
        return b"".join(out)


def _write_image(writer: _Writer, image: Image) -> int:
    entries, data, alpha = image._parts
    head = {"Type": "/XObject", "Subtype": "/Image", "Width": str(image.width), "Height": str(image.height)}
    if alpha is not None:
        entries = {**entries, "SMask": f"{writer.stream({**head, **alpha[0]}, alpha[1])} 0 R"}
    return writer.stream({**head, **entries}, data)


def _embed(writer: _Writer, font: TrueTypeFont, seen: dict[int, str]) -> int:
    """Put the used glyphs of a font in the file, with their widths and the characters they stand for."""
    glyphs = sorted(seen)
    data = font.subset(glyphs)
    mark = hashlib.md5(repr(glyphs).encode(), usedforsecurity=False).digest()
    name = "".join(chr(65 + byte % 26) for byte in mark[:6]) + "+" + _name(font.names.get(6) or font.family)
    scale = 1000 / font.units
    program = writer.stream({"Filter": "/FlateDecode", "Length1": str(len(data))}, zlib.compress(data, 6))
    box = " ".join(_n(edge * scale) for edge in font.box)
    descriptor = writer.add(f"<< /Type /FontDescriptor /FontName /{name} /Flags 4 /FontBBox [{box}] /ItalicAngle 0 /Ascent {_n(font.ascent * scale)} "
                            f"/Descent {_n(font.descent * scale)} /CapHeight {_n(font.ascent * scale)} /StemV 80 /FontFile2 {program} 0 R >>")
    widths = " ".join(f"{glyph} [{_n(font.advance(glyph))}]" for glyph in glyphs)
    inner = writer.add(f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{name} /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
                       f"/FontDescriptor {descriptor} 0 R /DW 1000 /W [{widths}] /CIDToGIDMap /Identity >>")
    pairs = [f"<{glyph:04X}> <{seen[glyph].encode('utf-16-be').hex().upper()}>" for glyph in glyphs]
    groups = "\n".join(f"{len(group)} beginbfchar\n" + "\n".join(group) + "\nendbfchar" for group in (pairs[at:at + 100] for at in range(0, len(pairs), 100)))
    table = ("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
             "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
             f"{groups}\nendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend")
    unicode = writer.stream({"Filter": "/FlateDecode"}, zlib.compress(table.encode("ascii"), 6))
    return writer.add(f"<< /Type /Font /Subtype /Type0 /BaseFont /{name} /Encoding /Identity-H /DescendantFonts [{inner} 0 R] /ToUnicode {unicode} 0 R >>")


__all__ = ["COLOURS", "EmbeddedFont", "Font", "FontBook", "FontWarning", "Image", "MISSING", "PAGE_SIZES", "Page", "Pdf", "PdfError", "STANDARD_FONTS",
           "StandardFont", "TrueTypeFont", "font_folders", "fonts", "mm", "page_size", "rgb", "write_file"]
