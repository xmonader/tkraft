"""The cells of a sheet and their formulas, without a window. Standard library only; it does not need Tk.

    cells = Engine(rows=1000, columns=26)
    cells.set_many({(0, 0): "2", (1, 0): "3", (2, 0): "=SUM(A1:A2)*10%"})
    cells.value(2, 0)                                 # 0.5
    cells.set_many({(0, 0): "7"})                     # {(0, 0), (2, 0)}: the cells that changed
    cells.insert("row", 1, 1)                         # the formula now reads A1:A3

A cell is a pair (row, column) counted from 0; ``cell_name`` and ``parse_cell`` change between that and ``B3``. The engine
owns two things for each filled cell: its source (the text that was typed, such as ``=A1+1``) and its value (a number,
text, True, False or a ``CellError``). Empty cells take no memory. What a plain text means is decided by ``read_input``.

A formula has numbers, text in double quotes, TRUE, FALSE, references (``A1``, ``$A$1``, ``A1:B9``), the operators
``+ - * / ^ % & = <> < <= > >=`` and the functions SUM, AVERAGE, MIN, MAX, COUNT, IF, ROUND, ABS, LEN and CONCAT. As
in other spreadsheets ``-2^2`` is 4, ``2^3^2`` is 64, text is compared without regard to case, and the functions over
a range skip text and empty cells. The text is read by the parser below into steps for a small stack machine; Python
never runs any of it.

A reference may name a sheet: ``Sheet2!A1`` or ``'My sheet'!A1:B3``. An engine by itself has no other sheets, so such a
reference is ``#REF!``; ``workbook`` has engines that read each other. The name in front stays as typed when a formula is
copied, and ``renamed`` changes or removes it.

An error is a value and goes on into what reads it: ``#CYCLE!`` (the cell needs its own result), ``#DIV/0!``, ``#REF!``
(a cell that is not in the sheet), ``#NAME?`` (an unknown function or name) and ``#VALUE!`` (anything else, also a
formula that cannot be read). ``CellError.reason`` says it in words.

After a change the cells that read the changed ones are found through an index of references, put in order by Tarjan's
algorithm (its groups of more than one cell are the cycles) and computed once each. A cell whose inputs came out the
same is not computed. Ranges with the same columns and the same first or last row, such as running totals, build on each
other, so a column of them costs one row per formula. Sums are exact until the end, so that it makes no difference in
which order the parts are added.

Limits keep a hostile sheet from stopping the program: ``MAX_TEXT`` characters in a cell or a result, ``MAX_DEPTH``
nested parentheses, numbers below 1.8E+308, and ``MAX_READS`` cells looked at in one recalculation, where long texts and
long formulas count as more. The formulas left when that is used up show ``#VALUE!``, and ``spoiled`` has the values that
were there before, for undo.
"""

from __future__ import annotations

import datetime
import decimal
import math
import re
from bisect import bisect_left, bisect_right, insort
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, ClassVar

MAX_ROWS = 1_048_576
MAX_COLUMNS = 16_384
MAX_TEXT = 32_767  # characters in one cell, typed or computed
MAX_DEPTH = 64
MAX_READS = 4_000_000  # cells looked at in one recalculation: about three seconds of work
MAX_SEARCH = 2 * MAX_READS  # places looked at to find what a change affects; past that every formula is taken
READ_TEXT = 256  # characters of a text that is compared or joined, for the work of one cell
MADE_TEXT = 16  # characters of a text that a formula makes, for the same: this limits the memory that they take
STEPS = 4  # steps of a formula for the work of one cell
EXACT = 2 ** 53  # whole numbers beyond this are kept as floats, so that they cannot grow without end
FUNCTIONS = {  # name: the least and the most arguments
    "SUM": (1, None), "AVERAGE": (1, None), "MIN": (1, None), "MAX": (1, None), "COUNT": (1, None), "CONCAT": (1, None),
    "IF": (2, 3), "ROUND": (1, 2), "ABS": (1, 1), "LEN": (1, 1),
}
AXES = ("row", "column")
SIGNS = "'=+-@"  # an apostrophe before one of these is not part of the text; exports put it there to be safe

Address = tuple[int, int]  # row, column
Rect = tuple[int, int, int, int]  # first row, first column, last row, last column
Span = Callable[[int, int], tuple[int, int] | None]


@dataclass(frozen=True)
class CellError:
    """An error as the value of a cell. Two are equal when their codes are; ``reason`` is for people."""

    code: str
    reason: str = field(default="", compare=False)

    def __str__(self) -> str:
        return self.code


CYCLE, DIV0, REF, NAME, VALUE = "#CYCLE!", "#DIV/0!", "#REF!", "#NAME?", "#VALUE!"
CODES = (CYCLE, DIV0, REF, NAME, VALUE)


# -- names of cells ----------------------------------------------------------------------------------


def column_name(index: int) -> str:
    """The letters of a column: 0 is A, 26 is AA."""
    letters = ""
    index += 1
    while index > 0:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def column_index(name: str) -> int:
    index = 0
    for letter in name.upper():
        index = index * 26 + ord(letter) - 64
    return index - 1


def cell_name(row: int, column: int) -> str:
    return f"{column_name(column)}{row + 1}"


_CELL = re.compile(r"\$?([A-Za-z]{1,3})\$?([1-9][0-9]{0,6})")


def parse_cell(name: str) -> Address:
    """``B3`` as (2, 1); ValueError for anything else."""
    match = _CELL.fullmatch(name) if isinstance(name, str) else None
    if match is not None:
        row, column = int(match[2]) - 1, column_index(match[1])
        if row < MAX_ROWS and column < MAX_COLUMNS:
            return row, column
    raise ValueError(f"a cell is named like B3, not {name!r}")


def parse_range(name: str) -> Rect:
    """``A1:B9`` (or one cell) as (first row, first column, last row, last column)."""
    parts = name.split(":") if isinstance(name, str) else []
    if len(parts) not in (1, 2):
        raise ValueError(f"a range of cells is named like A1:B9, not {name!r}")
    first, last = parse_cell(parts[0]), parse_cell(parts[-1])
    return min(first[0], last[0]), min(first[1], last[1]), max(first[0], last[0]), max(first[1], last[1])


# -- plain cells -------------------------------------------------------------------------------------

_NUMBER = re.compile(r"([+-]?(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+|[0-9]+)?(?:\.[0-9]*)?(?:[eE][+-]?[0-9]+)?)(%?)")
_CODE = re.compile(r"[+-]?0[0-9]")  # a post code, a phone number: the zeros in front mean something


def to_number(text: str) -> int | float | None:
    """The number that ``text`` shows, with thousands commas or a percent sign; None when it is not one."""
    match = _NUMBER.fullmatch(text.strip(" "))
    if match is None or not match[1].strip("+-") or match[1].strip("+-")[0] in "eE":
        return None
    try:
        value = float(match[1].replace(",", ""))
    except ValueError:  # only a point
        return None
    if math.isinf(value):
        return None
    if match[2]:
        value = float(decimal.Decimal(repr(value)).scaleb(-2))
    return int(value) if value.is_integer() and abs(value) <= EXACT else value


def read_input(text: str) -> Any:
    """What a typed text that is not a formula means: None, a number, True, False or text. An apostrophe in front makes text
    of what would be something else, and a number that starts with zeros (``007``) stays text."""
    if text == "":
        return None
    if text.upper() in ("TRUE", "FALSE"):
        return text.upper() == "TRUE"
    if text[0] == "'":
        rest = text[1:]
        return rest if rest and (rest[0] in SIGNS or not isinstance(read_input(rest), str)) else text
    if len(text) > 400 or _CODE.match(text.strip(" ")):
        return text
    number = to_number(text)
    return text if number is None else number


def is_formula(source: str) -> bool:
    return len(source) > 1 and source[0] == "="


def text_source(text: str) -> str:
    """What to type for a cell that holds exactly this text."""
    return "'" + text if text and (is_formula(text) or read_input(text) != text) else text


def number_text(value: int | float) -> str:
    """A number as a sheet shows it without a format: at most 15 digits."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.15g}".upper()


def value_text(value: Any) -> str:
    """Any value of a cell as text."""
    if value is None:
        return ""
    return number_text(value) if isinstance(value, int | float) else str(value)


# -- reading a formula -------------------------------------------------------------------------------

_TOKEN = re.compile(r"""
    (?P<space>[ \t\r\n]+)
  | (?P<number>(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)
  | (?P<text>"(?:[^"]|"")*")
  | (?P<error>\#(?:CYCLE!|DIV/0!|REF!|NAME\?|VALUE!))
  | (?P<sheet>(?:'(?:[^']|'')+'|[A-Za-z_][A-Za-z0-9_.]*)!)
  | (?P<ref>\$?[A-Za-z]{1,3}\$?[1-9][0-9]{0,6}(?![A-Za-z0-9_.(]))
  | (?P<name>[A-Za-z_][A-Za-z0-9_.]*)
  | (?P<sign><=|>=|<>|[-+*/^&=<>%(),:])
""", re.VERBOSE)
_BINDING = {"=": 1, "<>": 1, "<": 1, "<=": 1, ">": 1, ">=": 1, "&": 2, "+": 3, "-": 3, "*": 4, "/": 4, "^": 5}


class FormulaError(ValueError):
    """A text that is not a formula."""


@dataclass(frozen=True)
class _Corner:
    row: int
    column: int
    fixed_row: bool
    fixed_column: bool

    @classmethod
    def read(cls, text: str) -> _Corner:
        match = _CELL.fullmatch(text)
        assert match is not None  # the tokenizer uses the same form
        return cls(int(match[2]) - 1, column_index(match[1]), "$" in text[1:], text[0] == "$")

    def __str__(self) -> str:
        return f"{'$' * self.fixed_column}{column_name(self.column)}{'$' * self.fixed_row}{self.row + 1}"


_PLAIN_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")


def sheet_prefix(name: str) -> str:
    """What stands before a reference to a cell of the sheet ``name``: ``Sheet2!`` or ``'My sheet'!``."""
    return f"{name}!" if _PLAIN_NAME.fullmatch(name) else "'" + name.replace("'", "''") + "'!"


@dataclass(frozen=True)
class _Reference:
    """One reference and the place of its text in the formula."""

    start: int  # of the corners; the name of a sheet is before it, from ``begin``
    end: int
    corners: tuple[_Corner, ...]
    begin: int
    sheet: str | None = None  # as typed, without quotes

    def means(self, sheet: str | None, own: str | None) -> bool:
        """Whether this is a reference to the sheet ``sheet`` when it stands in the sheet ``own`` (names in one case)."""
        return (own if self.sheet is None else self.sheet.casefold()) == sheet

    @property
    def rect(self) -> Rect:
        first, last = self.corners[0], self.corners[-1]
        return min(first.row, last.row), min(first.column, last.column), max(first.row, last.row), max(first.column, last.column)


@dataclass(frozen=True)
class Formula:
    """A formula that was read: the steps of the stack machine and the references."""

    steps: tuple[tuple[str, Any], ...]
    references: tuple[_Reference, ...]
    cells: frozenset[Address]
    ranges: frozenset[Rect]
    error: str = ""  # why the text could not be read
    far: frozenset[tuple[str, Rect]] = frozenset()  # references that name a sheet, by the name without regard to case


class _Parser:
    def __init__(self, source: str) -> None:
        self.source = source
        self.tokens: list[tuple[str, str, int]] = []
        position = 1
        while position < len(source):
            match = _TOKEN.match(source, position)
            if match is None:
                raise FormulaError(f"{source[position : position + 10]!r} is not part of a formula")
            if match.lastgroup != "space":
                self.tokens.append((str(match.lastgroup), match[0], position))
            position = match.end()
        self.at = 0
        self.depth = 0
        self.steps: list[tuple[str, Any]] = []
        self.references: list[_Reference] = []

    def read(self) -> Formula:
        self.expression(1)
        if self.at < len(self.tokens):
            raise FormulaError(f"{self.tokens[self.at][1][:20]!r} is not expected there")
        cells = frozenset(ref.rect[:2] for ref in self.references if len(ref.corners) == 1 and ref.sheet is None)
        ranges = frozenset(ref.rect for ref in self.references if len(ref.corners) == 2 and ref.sheet is None)
        far = frozenset((ref.sheet.casefold(), ref.rect) for ref in self.references if ref.sheet is not None)
        return Formula(tuple(self.steps), tuple(self.references), cells, ranges, far=far)

    def sign(self) -> str:
        """The operator or bracket that comes next, or nothing."""
        kind, text, _start = self.tokens[self.at] if self.at < len(self.tokens) else ("", "", 0)
        return text if kind == "sign" else ""

    def expect(self, sign: str) -> None:
        if self.sign() != sign:
            found = repr(self.tokens[self.at][1][:20]) if self.at < len(self.tokens) else "the end"
            raise FormulaError(f"{sign!r} is expected in place of {found}")
        self.at += 1

    def expression(self, least: int) -> None:
        """Operators that bind at least as tightly as ``least``; all of them join from the left."""
        self.operand()
        while (binding := _BINDING.get(self.sign(), 0)) >= least:
            operator = self.sign()
            self.at += 1
            self.expression(binding + 1)
            self.steps.append(("operator", operator))

    def deeper(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise FormulaError(f"there are more than {MAX_DEPTH} levels of parentheses")

    def operand(self) -> None:
        minus = 0
        while self.sign() in ("+", "-"):
            minus += self.sign() == "-"
            self.at += 1
        self.primary()
        while self.sign() == "%":
            self.at += 1
            self.steps.append(("percent", None))
        if minus:
            self.steps += [("minus", None)] * (2 - minus % 2)

    def primary(self) -> None:
        if self.at >= len(self.tokens):
            raise FormulaError("the formula ends too early")
        kind, text, start = self.tokens[self.at]
        self.at += 1
        if kind == "number":
            number = to_number(text)
            self.steps.append(("value", CellError(VALUE, "the number is too large") if number is None else number))
        elif kind == "text":
            self.steps.append(("value", text[1:-1].replace('""', '"')))
        elif kind == "error":
            self.steps.append(("value", CellError(text, "the formula has the error in it")))
        elif kind == "ref":
            self.reference(text, start)
        elif kind == "sheet":
            sheet = text[1:-2].replace("''", "'") if text[0] == "'" else text[:-1]
            kind, text, after = self.tokens[self.at] if self.at < len(self.tokens) else ("", "", 0)
            if kind != "ref":
                raise FormulaError("a cell is expected after the name of a sheet")
            self.at += 1
            self.reference(text, after, sheet, start)
        elif kind == "name":
            self.name(text)
        elif text == "(":
            self.deeper()
            self.expression(1)
            self.expect(")")
            self.depth -= 1
        else:
            raise FormulaError(f"{text!r} is not expected there")

    def reference(self, text: str, start: int, sheet: str | None = None, begin: int | None = None) -> None:
        corners, end = [_Corner.read(text)], start + len(text)
        if self.sign() == ":":
            self.at += 1
            kind, text, after = self.tokens[self.at] if self.at < len(self.tokens) else ("", "", 0)
            if kind != "ref":
                raise FormulaError("a range needs a cell after the colon")
            self.at += 1
            corners.append(_Corner.read(text))
            end = after + len(text)
        found = _Reference(start, end, tuple(corners), start if begin is None else begin, sheet)
        self.references.append(found)
        if sheet is None:
            self.steps.append(("area" if len(corners) == 2 else "cell", found.rect))
        else:
            self.steps.append(("far", (sheet, found.rect, len(corners) == 1)))

    def name(self, text: str) -> None:
        name = text.upper()
        if self.sign() != "(":
            known = {"TRUE": True, "FALSE": False}
            self.steps.append(("value", known[name] if name in known else CellError(NAME, f"there is nothing called {text[:40]}")))
            return
        self.at += 1
        self.deeper()
        count = 0
        while self.sign() != ")" or count:
            if self.sign() in (",", ")"):
                self.steps.append(("value", None))  # an argument that was left out
            else:
                self.expression(1)
            count += 1
            if self.sign() != ",":
                break
            self.at += 1
        self.expect(")")
        self.depth -= 1
        self.steps.append(("call", (name, count)))


@lru_cache(maxsize=4096)
def read_formula(source: str) -> Formula:
    """Read ``=A1+1``. A text that is no formula gives one whose value is ``#VALUE!``."""
    try:
        return _Parser(source).read()
    except FormulaError as error:
        return Formula((("value", CellError(VALUE, f"The formula cannot be read: {error}")),), (), frozenset(), frozenset(), str(error))


# -- references that follow the cells ----------------------------------------------------------------


def _rewrite(source: str, change: Callable[[_Reference], tuple[_Corner, ...] | None]) -> str:
    """``source`` with other corners for some references. Everything between them stays as it was typed."""
    if not is_formula(source):
        return source
    parts, done = [], 0
    for ref in read_formula(source).references:
        corners = change(ref)
        if corners == ref.corners:
            continue
        parts += [source[done : ref.begin], REF] if corners is None else [source[done : ref.start], ":".join(map(str, corners))]
        done = ref.end
    return "".join([*parts, source[done:]])


def shift(source: str, rows: int, columns: int) -> str:
    """The formula as it is after copying its cell ``rows`` down and ``columns`` to the right: the parts of the references
    without a ``$`` move along."""
    def change(ref: _Reference) -> tuple[_Corner, ...] | None:
        found = tuple(_Corner(c.row + rows * (not c.fixed_row), c.column + columns * (not c.fixed_column), c.fixed_row, c.fixed_column) for c in ref.corners)
        return found if all(0 <= c.row < MAX_ROWS and 0 <= c.column < MAX_COLUMNS for c in found) else None

    return _rewrite(source, change)


def renamed(source: str, old: str, new: str | None) -> str:
    """The formula after the sheet ``old`` got the name ``new``, or with None after it was deleted: its references are then
    ``#REF!``."""
    if not is_formula(source):
        return source
    parts, done = [], 0
    for ref in read_formula(source).references:
        if ref.sheet is None or ref.sheet.casefold() != old.casefold():
            continue
        parts += [source[done : ref.begin], REF if new is None else sheet_prefix(new)]
        done = ref.end if new is None else ref.start
    return "".join([*parts, source[done:]])


def moved(source: str, block: Rect, rows: int, columns: int, sheet: str | None = None, own: str | None = None) -> str:
    """The formula after the cells of ``block`` were moved: the references that lie wholly in it go along. ``sheet`` is the
    sheet of the block and ``own`` that of the formula, when they are sheets of a workbook (names in lower case)."""
    def change(ref: _Reference) -> tuple[_Corner, ...] | None:
        top, left, bottom, right = ref.rect
        if not (ref.means(sheet, own) and block[0] <= top and block[1] <= left and bottom <= block[2] and right <= block[3]):
            return ref.corners
        found = tuple(_Corner(c.row + rows, c.column + columns, c.fixed_row, c.fixed_column) for c in ref.corners)
        return found if all(0 <= c.row < MAX_ROWS and 0 <= c.column < MAX_COLUMNS for c in found) else None

    return _rewrite(source, change)


def _along(source: str, axis: str, span: Span, sheet: str | None = None, own: str | None = None) -> str:
    """The formula after rows or columns were inserted or deleted: ``span`` says where a stretch of them is now. In a workbook
    ``sheet`` is the sheet where that happened and ``own`` the sheet of the formula (names in lower case)."""
    def change(ref: _Reference) -> tuple[_Corner, ...] | None:
        if not ref.means(sheet, own):
            return ref.corners
        spots = [corner.row if axis == "row" else corner.column for corner in ref.corners]
        found = span(min(spots), max(spots))
        if found is None:
            return None
        ends = found if spots[0] <= spots[-1] else found[::-1]
        return tuple(_Corner(end, c.column, c.fixed_row, c.fixed_column) if axis == "row" else _Corner(c.row, end, c.fixed_row, c.fixed_column)
                     for c, end in zip(ref.corners, ends))

    return _rewrite(source, change)


def inserted(at: int, count: int, most: int) -> Span:
    """Where a stretch of rows or columns is after ``count`` were put in before ``at``."""
    def span(first: int, last: int) -> tuple[int, int] | None:
        first, last = first + count * (first >= at), last + count * (last >= at)
        return (first, min(last, most - 1)) if first < most else None

    return span


def deleted(at: int, count: int) -> Span:
    """Where a stretch of rows or columns is after ``count`` from ``at`` were taken out; None when nothing is left of it."""
    def span(first: int, last: int) -> tuple[int, int] | None:
        first = first if first < at else max(at, first - count)
        last = last if last < at else last - count if last >= at + count else at - 1
        return (first, last) if first <= last else None

    return span


# -- the index of the ranges -------------------------------------------------------------------------


class _Family:
    """The ranges with the same first row and the same columns, by their last row."""

    __slots__ = ("top", "left", "right", "ends", "readers", "tiles")

    def __init__(self, top: int, left: int, right: int) -> None:
        self.top, self.left, self.right = top, left, right
        self.ends: list[int] = []
        self.readers: dict[int, set[Address]] = {}
        self.tiles: set[tuple[int, int, int, int]] = set()


class _Ranges:
    """Finds the ranges that hold a cell. A family lies on tiles about as large as it is, so it is on four at most, and
    a cell looks on one tile of each size in use."""

    def __init__(self) -> None:
        self.families: dict[tuple[int, int, int], _Family] = {}
        self.tiles: dict[tuple[int, int, int, int], set[_Family]] = {}
        self.sizes: dict[tuple[int, int], int] = {}
        self.starts: dict[tuple[int, int, int], list[int]] = {}  # first rows, by the columns and the last row

    def add(self, rect: Rect, reader: Address) -> None:
        top, left, bottom, right = rect
        family = self.families.get((top, left, right))
        if family is None:
            family = self.families[top, left, right] = _Family(top, left, right)
        if bottom not in family.readers:
            family.readers[bottom] = set()
            insort(family.ends, bottom)
            insort(self.starts.setdefault((left, right, bottom), []), top)
            self._place(family)
        family.readers[bottom].add(reader)

    def remove(self, rect: Rect, reader: Address) -> None:
        top, left, bottom, right = rect
        family = self.families[top, left, right]
        family.readers[bottom].discard(reader)
        if not family.readers[bottom]:
            del family.readers[bottom]
            del family.ends[bisect_left(family.ends, bottom)]
            starts = self.starts[left, right, bottom]
            del starts[bisect_left(starts, top)]
            if not starts:
                del self.starts[left, right, bottom]
            self._place(family)
            if not family.ends:
                del self.families[top, left, right]

    def _place(self, family: _Family) -> None:
        tiles: set[tuple[int, int, int, int]] = set()
        if family.ends:
            high, wide = (family.ends[-1] - family.top).bit_length(), (family.right - family.left).bit_length()
            tiles = {(high, wide, row, column) for row in range(family.top >> high, (family.ends[-1] >> high) + 1)
                     for column in range(family.left >> wide, (family.right >> wide) + 1)}
        for tile in family.tiles - tiles:
            self.tiles[tile].discard(family)
            if not self.tiles[tile]:
                del self.tiles[tile]
            self.sizes[tile[:2]] -= 1
            if not self.sizes[tile[:2]]:
                del self.sizes[tile[:2]]
        for tile in tiles - family.tiles:
            self.tiles.setdefault(tile, set()).add(family)
            self.sizes[tile[:2]] = self.sizes.get(tile[:2], 0) + 1
        family.tiles = tiles

    def all(self) -> Iterator[tuple[_Family, int]]:
        """Every range, as its family and its last row."""
        return ((family, end) for family in self.families.values() for end in family.ends)

    def within(self, rect: Rect) -> tuple[Rect, Rect] | None:
        """The largest other range with the same columns and the same first or last row that lies in this one, and what is
        left of this one without it."""
        top, left, bottom, right = rect
        family = self.families.get((top, left, right))
        place = bisect_left(family.ends, bottom) if family else 0
        end = family.ends[place - 1] if family and place else top - 1
        starts = self.starts.get((left, right, bottom), [])
        place = bisect_right(starts, top)
        start = starts[place] if place < len(starts) else bottom + 1
        if end < top and start > bottom:
            return None
        if end - top >= bottom - start:
            return (top, left, end, right), (end + 1, left, bottom, right)
        return (start, left, bottom, right), (top, left, start - 1, right)


class _Unfound:
    """The ranges of some families with the same columns that a search has not come to yet. A tree over the families in the
    order of their first rows, where each node has the last row that is reached below it, leads to those that hold a row
    without a look at the others."""

    def __init__(self, families: Iterable[_Family]) -> None:
        self.families = sorted(families, key=lambda family: family.top)
        self.tops = [family.top for family in self.families]
        self.size = 1 << (len(self.tops) - 1).bit_length()
        self.reach = [-1] * self.size + [family.ends[-1] for family in self.families] + [-1] * (self.size - len(self.tops))
        for node in range(self.size - 1, 0, -1):
            self.reach[node] = max(self.reach[2 * node], self.reach[2 * node + 1])

    def take(self, row: int) -> list[tuple[_Family, int]]:
        """The ranges that hold the row, each one only once, as their family and last row."""
        until, reach, found = bisect_right(self.tops, row), self.reach, []
        waiting = [(1, 0, self.size)]
        while waiting:
            node, start, count = waiting.pop()
            if start >= until or reach[node] < row:
                continue
            if count > 1:
                waiting += [(2 * node, start, count // 2), (2 * node + 1, start + count // 2, count // 2)]
                continue
            family = self.families[start]
            first = bisect_left(family.ends, row)
            found += [(family, end) for end in family.ends[first : bisect_right(family.ends, reach[node])]]
            reach[node] = family.ends[first - 1] if first else -1
            while node > 1:
                node //= 2
                reach[node] = max(reach[2 * node], reach[2 * node + 1])
        return found


class _Search:
    """Finds the ranges that hold one of many cells. ``visits`` counts the places it looked at."""

    def __init__(self, ranges: _Ranges) -> None:
        self.ranges = ranges
        self.tiles: dict[tuple[int, int, int, int], dict[tuple[int, int], _Unfound]] = {}
        self.visits = 0

    def holding(self, row: int, column: int) -> Iterator[tuple[_Family, int]]:
        """The ranges that hold the cell, without those that this found for other cells. One may come up to four times."""
        for high, wide in self.ranges.sizes:
            self.visits += 1
            tile = (high, wide, row >> high, column >> wide)
            if tile not in self.ranges.tiles:
                continue
            for (left, right), unfound in self._groups(tile).items():
                self.visits += 1
                if left <= column <= right:
                    yield from unfound.take(row)

    def _groups(self, tile: tuple[int, int, int, int]) -> dict[tuple[int, int], _Unfound]:
        if tile not in self.tiles:
            groups: dict[tuple[int, int], list[_Family]] = {}
            for family in self.ranges.tiles[tile]:
                groups.setdefault((family.left, family.right), []).append(family)
            self.visits += len(self.ranges.tiles[tile])
            self.tiles[tile] = {columns: _Unfound(families) for columns, families in groups.items()}
        return self.tiles[tile]


def _plus(parts: tuple[float, ...], value: float) -> tuple[float, ...]:
    """One number more in a sum that is kept as parts, so that no digit is lost (the method of ``math.fsum``)."""
    kept = []
    for part in parts:
        if abs(value) < abs(part):
            value, part = part, value
        high = value + part
        low = part - (high - value)
        if low:
            kept.append(low)
        value = high
    return (*kept, value)


@dataclass(frozen=True)
class _Totals:
    """What the functions need to know of a range. The sum is exact: whole numbers, and the parts of the others."""

    whole: int = 0
    parts: tuple[float, ...] = ()
    count: int = 0
    low: int | float = math.inf
    high: int | float = -math.inf
    error: CellError | None = None

    @classmethod
    def of(cls, number: int | float) -> _Totals:
        return cls(number, (), 1, number, number) if isinstance(number, int) else cls(0, (number,), 1, number, number)

    @property
    def total(self) -> int | float:
        if not self.parts:
            return self.whole
        try:
            return math.fsum(_plus(self.parts, float(self.whole)))
        except (OverflowError, ValueError):  # past the largest number
            return math.inf

    def and_then(self, other: _Totals) -> _Totals:
        """The totals of two ranges, where this one comes first."""
        parts = self.parts
        for part in other.parts:
            parts = _plus(parts, part)
        return _Totals(self.whole + other.whole, parts, self.count + other.count, min(self.low, other.low), max(self.high, other.high),
                       self.error or other.error)


class _TooMuch(Exception):
    """The recalculation has looked at ``MAX_READS`` cells."""


# -- computing ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Area:
    """A reference on the stack; its cells are only read when a step needs them."""

    rect: Rect
    single: bool
    home: ClassVar[Engine | None] = None


@dataclass(frozen=True)
class _FarArea(_Area):
    """A reference to the cells of another sheet, which its engine has."""

    home: Engine  # type: ignore[misc]


def _tidy(value: Any) -> Any:
    """The result of a calculation as a number that a cell may hold."""
    if isinstance(value, complex) or math.isnan(value) or math.isinf(value):
        return CellError(VALUE, "The result is not a number or is too large")
    return float(value) if isinstance(value, int) and abs(value) > EXACT else value


def _as_number(value: Any) -> Any:
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, str):
        number = to_number(value) if len(value) <= 400 else None
        return CellError(VALUE, f"{value[:40]!r} is not a number") if number is None else number
    return value


def _power(base: int | float, exponent: int | float) -> Any:
    result = float(base) ** float(exponent)
    if isinstance(base, int) and isinstance(exponent, int) and exponent >= 0 and abs(result) <= EXACT:
        return base ** exponent
    return result


_ARITHMETIC: dict[str, Callable[[Any, Any], Any]] = {
    "+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b, "/": lambda a, b: a / b, "^": _power,
}


def _rank(value: Any) -> tuple[int, Any]:
    """The order of values of different kinds: numbers, then text, then FALSE and TRUE."""
    if isinstance(value, bool):
        return 2, value
    if isinstance(value, str):
        return 1, value.casefold()
    return 0, float(f"{value:.15g}")  # 0.1 + 0.2 is 0.3 here, as people expect


def _compare(operator: str, a: Any, b: Any) -> bool:
    blank = {str: "", bool: False}
    if a is None:
        a = blank.get(type(b), 0)
    if b is None:
        b = blank.get(type(a), 0)
    first, second = _rank(a), _rank(b)
    return {"=": first == second, "<>": first != second, "<": first < second, "<=": first <= second, ">": first > second,
            ">=": first >= second}[operator]


def _join(parts: Iterable[Any]) -> Any:
    texts, length = [], 0
    for part in parts:
        if isinstance(part, CellError):
            return part
        texts.append(value_text(part))
        length += len(texts[-1])
        if length > MAX_TEXT:
            return CellError(VALUE, f"The text is longer than {MAX_TEXT} characters")
    return "".join(texts)


def _operate(operator: str, a: Any, b: Any) -> Any:
    if isinstance(a, CellError) or isinstance(b, CellError):
        return a if isinstance(a, CellError) else b
    if operator == "&":
        return _join((a, b))
    if operator not in _ARITHMETIC:
        return _compare(operator, a, b)
    a, b = _as_number(a), _as_number(b)
    if isinstance(a, CellError) or isinstance(b, CellError):
        return a if isinstance(a, CellError) else b
    try:
        return _tidy(_ARITHMETIC[operator](a, b))
    except ZeroDivisionError:
        return CellError(DIV0, "A number is divided by zero")
    except OverflowError:
        return CellError(VALUE, "The result is too large")


def round_half_up(value: int | float, digits: int) -> Any:
    """``value`` rounded to ``digits`` after the point, a half away from zero; negative digits round before the point."""
    if digits > 330 or not value:
        return value
    if digits < -330:
        return 0
    with decimal.localcontext(prec=700, rounding=decimal.ROUND_HALF_UP):
        rounded = decimal.Decimal(repr(value)).quantize(decimal.Decimal(1).scaleb(-digits))
        return int(rounded) if rounded == rounded.to_integral_value() and abs(rounded) <= EXACT else _tidy(float(rounded))


def _same(a: Any, b: Any) -> bool:
    return a == b and isinstance(a, bool) == isinstance(b, bool)


class Engine:
    """The cells of a sheet. See the module text."""

    name: str | None = None  # of the sheet in a workbook, in lower case

    def __init__(self, rows: int = 100, columns: int = 26) -> None:
        self.rows, self.columns = 1, 1
        self._check_size(rows, columns)
        self.rows, self.columns = rows, columns
        self._sources: dict[Address, str] = {}
        self._values: dict[Address, Any] = {}
        self._formulas: dict[Address, Formula] = {}
        self._readers: dict[Address, set[Address]] = {}
        self._ranges = _Ranges()
        self.evaluated = 0  # the formulas computed by the last change
        self.reads = 0  # the cells it looked at
        self.spoiled: dict[Address, Any] = {}  # when it was too much work, the values from before it, of all it affected
        self._totals: dict[Rect, _Totals] = {}

    @staticmethod
    def _check_size(rows: int, columns: int) -> None:
        for value, name, most in ((rows, "rows", MAX_ROWS), (columns, "columns", MAX_COLUMNS)):
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= most:
                raise ValueError(f"{name} must be a whole number from 1 to {most}, not {value!r}")

    # -- reading

    def source(self, row: int, column: int) -> str:
        """What was typed in the cell; empty for an empty cell."""
        return self._sources.get((row, column), "")

    def value(self, row: int, column: int) -> Any:
        """The number, text, truth value or ``CellError`` of the cell; None for an empty one."""
        return self._values.get((row, column))

    def items(self) -> Iterator[tuple[Address, str]]:
        """The filled cells with their sources, in no special order."""
        return iter(self._sources.items())

    def values(self) -> Iterator[tuple[Address, Any]]:
        return iter(self._values.items())

    def __len__(self) -> int:
        return len(self._sources)

    def filled(self, rect: Rect) -> list[Address]:
        """The filled cells of a range, row by row."""
        return self._within(rect, self._sources)

    @staticmethod
    def _within(rect: Rect, cells: Any) -> list[Address]:
        top, left, bottom, right = rect
        if (bottom - top + 1) * (right - left + 1) <= len(cells):
            return [(row, column) for row in range(top, bottom + 1) for column in range(left, right + 1) if (row, column) in cells]
        return sorted(cell for cell in cells if top <= cell[0] <= bottom and left <= cell[1] <= right)

    def extent(self) -> tuple[int, int]:
        """How many rows and columns from A1 hold all the filled cells."""
        return max((row for row, _ in self._sources), default=-1) + 1, max((column for _, column in self._sources), default=-1) + 1

    # -- changing

    def check(self, changes: Mapping[Address, str]) -> None:
        """Whether ``set_many`` would take the changes; ValueError or TypeError says why not."""
        for (row, column), source in changes.items():
            if not (0 <= row < self.rows and 0 <= column < self.columns):
                raise ValueError(f"the cell in row {row + 1} and column {column + 1} is outside the sheet of {self.rows} by {self.columns}")
            if not isinstance(source, str):
                raise TypeError(f"cell {cell_name(row, column)} takes text, not {type(source).__name__}")
            if len(source) > MAX_TEXT:
                raise ValueError(f"cell {cell_name(row, column)} takes at most {MAX_TEXT} characters, not {len(source)}")

    def set_many(self, changes: Mapping[Address, str], checked: bool = False) -> set[Address]:
        """Type into cells; empty text clears one. Returns the cells whose source or value changed. ``checked`` is for texts
        that were in the sheet before."""
        if not checked:
            self.check(changes)
        starts = {cell: source for cell, source in changes.items() if source != self._sources.get(cell, "")}
        old = {}
        for cell, source in starts.items():
            old[cell] = self._values.get(cell)
            self._store(cell, source)
        return self._recalculate(set(starts), old) | set(starts)

    def _store(self, cell: Address, source: str) -> None:
        self._unlink(cell)
        if not source:
            self._sources.pop(cell, None)
            self._values.pop(cell, None)
            return
        self._sources[cell] = source
        if is_formula(source):
            self._link(cell, read_formula(source))
            self._values.setdefault(cell, None)
        else:
            self._values[cell] = read_input(source)

    def _link(self, cell: Address, formula: Formula) -> None:
        self._formulas[cell] = formula
        for other in formula.cells:
            self._readers.setdefault(other, set()).add(cell)
        for rect in formula.ranges:
            self._ranges.add(rect, cell)

    def _unlink(self, cell: Address) -> None:
        formula = self._formulas.pop(cell, None)
        if formula is None:
            return
        for other in formula.cells:
            self._readers[other].discard(cell)
            if not self._readers[other]:
                del self._readers[other]
        for rect in formula.ranges:
            self._ranges.remove(rect, cell)

    def restore(self, values: Mapping[Address, Any]) -> set[Address]:
        """Give formulas the values they had when the sheet was the same as now: what ``spoiled`` had after the change that
        was undone. Returns the cells whose value changed."""
        changed = {cell for cell, value in values.items() if cell in self._formulas and not _same(self._values[cell], value)}
        self._values.update({cell: values[cell] for cell in changed})
        return changed

    def recalculate(self) -> set[Address]:
        """Compute every formula again; returns the cells whose value changed."""
        return self._recalculate(set(self._formulas), {})

    def resize(self, rows: int, columns: int) -> set[Address]:
        """Change the size. Rows and columns that hold something cannot go. Returns the cells whose value changed."""
        self._check_size(rows, columns)
        for row, column in self._sources:
            if row >= rows or column >= columns:
                raise ValueError(f"the sheet cannot be {rows} by {columns}: there is something in {cell_name(row, column)}")
        low = (min(rows, self.rows), min(columns, self.columns))
        self.rows, self.columns = rows, columns
        return self._recalculate({cell for cell, formula in self._formulas.items() if self._reaches(formula, *low)}, {})

    @staticmethod
    def _reaches(formula: Formula, rows: int, columns: int) -> bool:
        return any(ref.rect[2] >= rows or ref.rect[3] >= columns for ref in formula.references)

    def insert(self, axis: str, at: int, count: int = 1) -> dict[Address, str]:
        """Put empty rows or columns in before ``at``. Returns, for undo, the old sources of the formulas that changed."""
        size, most = self._check_part(axis, at, count, True)
        if size + count > most:
            raise ValueError(f"the sheet has {size} {axis}s and cannot have more than {most}")
        return self._restructure(axis, inserted(at, count, most), count, lambda first, last: last < at or last + count < most)

    def delete(self, axis: str, at: int, count: int = 1) -> dict[Address, str]:
        """Take rows or columns out. Returns, for undo, the sources that went and those of the formulas that changed, by
        the cells they were in."""
        size, _most = self._check_part(axis, at, count, False)
        if at + count > size or count == size:
            raise ValueError(f"cannot delete {count} {axis}s from number {at + 1} of a sheet with {size}: one must stay")
        span, empty = deleted(at, count), not any(at <= cell[axis != "row"] < at + count for cell in self._sources)

        def same(first: int, last: int) -> bool:
            left = span(first, last)
            return last < at or first >= at + count or (empty and left is not None and left[0] < left[1])

        return self._restructure(axis, span, -count, same)

    def _check_part(self, axis: str, at: int, count: int, inserting: bool) -> tuple[int, int]:
        if axis not in AXES:
            raise ValueError(f"axis must be row or column, not {axis!r}")
        size, most = (self.rows, MAX_ROWS) if axis == "row" else (self.columns, MAX_COLUMNS)
        if isinstance(at, bool) or not isinstance(at, int) or not 0 <= at < size + inserting:
            raise ValueError(f"at must be a {axis} from 0 to {size - 1 + inserting}, not {at!r}")
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError(f"count must be a whole number from 1, not {count!r}")
        return size, most

    def _restructure(self, axis: str, span: Span, growth: int, same: Callable[[int, int], bool]) -> dict[Address, str]:
        """``same`` says whether a stretch of rows or columns still has all that was in it. A formula that only reads such
        ones keeps its value."""
        sources, values, lost, dirty = {}, {}, {}, set()
        before, side = self._values, 0 if axis == "row" else 1
        for cell, source in self._sources.items():
            place = span(cell[axis != "row"], cell[axis != "row"])
            if place is None:
                lost[cell] = source
                continue
            now = (place[0], cell[1]) if axis == "row" else (cell[0], place[0])
            text = source
            if cell in self._formulas:
                text = _along(source, axis, span, self.name, self.name)
                if not all(same(ref.rect[side], ref.rect[side + 2]) for ref in self._formulas[cell].references if ref.means(self.name, self.name)):
                    dirty.add(now)
                if text != source or now in dirty:  # a range that was cut off at the last row may read the same
                    lost[cell] = source
            sources[now], values[now] = text, self._values[cell]
        if axis == "row":
            self.rows += growth
        else:
            self.columns += growth
        self._sources, self._values = sources, values
        self._formulas, self._readers, self._ranges = {}, {}, _Ranges()
        for cell, source in sources.items():
            if is_formula(source):
                self._link(cell, read_formula(source))
        self._recalculate(dirty, {})
        if self.spoiled:
            self.spoiled = before  # by the places that the cells have again after undo
        return lost

    def after_move(self, block: Rect, rows: int, columns: int) -> dict[Address, str]:
        """The formulas that read cells of ``block``, as they are to be once the block has moved."""
        found = {cell: moved(self._sources[cell], block, rows, columns, self.name, self.name) for cell in self._formulas}
        return {cell: source for cell, source in found.items() if source != self._sources[cell]}

    # -- recalculating

    def _charge(self, reads: int) -> None:
        self.reads += reads
        if self.reads > MAX_READS:
            raise _TooMuch

    def _look(self, rect: Rect, cells: Any) -> list[Address]:
        self._charge(min((rect[2] - rect[0] + 1) * (rect[3] - rect[1] + 1), len(cells)))
        return self._within(rect, cells)

    def _affected(self, starts: set[Address]) -> tuple[set[Address], set[Rect]]:
        """The cells to look at after ``starts`` changed, and the ranges that hold one of them. When the search gets too long
        it is all formulas and all ranges."""
        cells, rects = set(starts), set()
        waiting = list(starts)
        search = _Search(self._ranges)
        while waiting:
            row, column = waiting.pop()
            readers = list(self._readers.get((row, column), ()))
            for family, end in search.holding(row, column):
                rect = (family.top, family.left, end, family.right)
                if rect not in rects:
                    rects.add(rect)
                    readers += family.readers[end]
            if search.visits > MAX_SEARCH:
                return cells | self._formulas.keys(), {(family.top, family.left, end, family.right) for family, end in self._ranges.all()}
            for reader in readers:
                if reader not in cells:
                    cells.add(reader)
                    waiting.append(reader)
        return cells, rects

    def _needs(self, node: Any, cells: set[Address], rects: set[Rect]) -> list[Any]:
        """The cells and ranges among those looked at that must be ready before ``node``, a cell or a range."""
        if len(node) == 2:
            formula = self._formulas.get(node)
            if formula is None:
                return []
            self._charge(1 + len(formula.cells))
            return [*(cell for cell in formula.cells if cell in cells), *(rect for rect in formula.ranges if rect in rects)]
        inner = self._ranges.within(node)
        if inner is None:
            return self._look(node, cells)
        part, rest = inner
        return [*([part] if part in rects else []), *self._look(rest, cells)]

    def _recalculate(self, starts: set[Address], old: dict[Address, Any]) -> set[Address]:
        """Compute what depends on ``starts``, cells whose source changed; ``old`` has the values they had."""
        self.evaluated = self.reads = 0
        self._totals, self.spoiled = {}, {}
        if not starts:
            return set()
        cells, rects = self._affected(starts)
        before = {cell: old[cell] if cell in old else self._values.get(cell) for cell in cells}
        changed: set[Any] = set()  # cells and ranges with another value than before
        waiting = {cell for cell in cells if cell in self._formulas}

        def ready(group: list[Any], needs: dict[Any, list[Any]]) -> None:
            node = group[0]
            looped = len(group) > 1 or node in needs[node]
            for node in group:
                if len(node) == 4:
                    if looped or any(need in changed for need in needs[node]):
                        changed.add(node)
                    continue
                if node in self._formulas:
                    was = self._values.get(node)
                    if looped:
                        self._values[node] = CellError(CYCLE, "The cell needs its own result")
                    elif node in starts or was == CellError(CYCLE) or any(need in changed for need in needs[node]):
                        self._values[node] = self._evaluate(self._formulas[node])
                        self.evaluated += 1
                    waiting.discard(node)  # only now: the work may have been too much for this one
                if not _same(before[node], self._values.get(node)):
                    changed.add(node)

        try:
            self._in_order(sorted(cells), lambda node: self._needs(node, cells, rects), ready)
        except _TooMuch:
            self.spoiled = before
            for cell in waiting:
                self._values[cell] = CellError(VALUE, f"The formulas need too much work: more than {MAX_READS} cells to look at")
        self._totals = {}
        return {cell for cell in cells if not _same(before[cell], self._values.get(cell))}

    @staticmethod
    def _in_order(roots: Iterable[Any], needs_of: Callable[[Any], list[Any]], ready: Callable[[list[Any], dict[Any, list[Any]]], None]) -> None:
        """Tarjan's algorithm with a stack of its own: calls ``ready`` with each group of nodes that need each other, after
        everything that the group needs. A node outside a cycle is a group by itself."""
        number: dict[Any, int] = {}
        low: dict[Any, int] = {}
        needs: dict[Any, list[Any]] = {}
        open_nodes: list[Any] = []
        is_open: set[Any] = set()

        def enter(node: Any) -> tuple[Any, Iterator[Any]]:
            number[node] = low[node] = len(number)
            open_nodes.append(node)
            is_open.add(node)
            needs[node] = needs_of(node)
            return node, iter(needs[node])

        for root in roots:
            if root in number:
                continue
            path = [enter(root)]
            while path:
                node, left = path[-1]
                deeper = None
                for need in left:
                    if need not in number:
                        deeper = need
                        break
                    if need in is_open:
                        low[node] = min(low[node], number[need])
                if deeper is not None:
                    path.append(enter(deeper))
                    continue
                path.pop()
                if path:
                    low[path[-1][0]] = min(low[path[-1][0]], low[node])
                if low[node] == number[node]:
                    group = []
                    while not group or group[-1] != node:
                        group.append(open_nodes.pop())
                        is_open.discard(group[-1])
                    ready(group, needs)
                    for member in group:
                        needs[member] = []

    # -- one formula

    def _evaluate(self, formula: Formula) -> Any:
        self._charge(len(formula.steps) // STEPS)
        stack: list[Any] = []
        for step, detail in formula.steps:
            if step == "value":
                stack.append(detail)
            elif step in ("cell", "area"):
                inside = detail[2] < self.rows and detail[3] < self.columns
                stack.append(_Area(detail, step == "cell") if inside else CellError(REF, f"{cell_name(detail[2], detail[3])} is outside the sheet"))
            elif step == "far":
                stack.append(self._far(*detail))
            elif step == "operator":
                second, first = self._one(stack.pop()), self._one(stack.pop())
                found = _operate(detail, first, second)
                stack.append(self._made(found) if detail == "&" else found)
            elif step == "minus":
                stack.append(_operate("-", 0, self._one(stack.pop())))
            elif step == "percent":
                stack.append(_operate("/", self._one(stack.pop()), 100))
            else:
                name, count = detail
                arguments = stack[len(stack) - count :]
                del stack[len(stack) - count :]
                stack.append(self._call(name, arguments))
        result = self._one(stack.pop())
        if result is None:
            return 0
        if isinstance(result, str) and len(result) > MAX_TEXT:
            return CellError(VALUE, f"The text is longer than {MAX_TEXT} characters")
        return result

    def _far(self, sheet: str, rect: Rect, single: bool) -> _FarArea | CellError:
        """A reference that names a sheet; the engine of a workbook finds it."""
        return CellError(REF, f"there are no other sheets, so no {sheet[:40]}")

    def _one(self, value: Any) -> Any:
        """The value itself, where a reference stands for the value of its cell."""
        if isinstance(value, _Area):
            if not value.single and value.rect[:2] != value.rect[2:]:
                return CellError(VALUE, "A range stands where one value is needed")
            value = (self if value.home is None else value.home)._values.get(value.rect[:2])
        if isinstance(value, str):
            self._charge(len(value) // READ_TEXT)
        return value

    def _made(self, value: Any) -> Any:
        """A text that a formula put together, after counting the room that it takes."""
        if isinstance(value, str):
            self._charge(len(value) // MADE_TEXT)
        return value

    def _call(self, name: str, arguments: list[Any]) -> Any:
        if name not in FUNCTIONS:
            return CellError(NAME, f"There is no function {name[:40]}")
        least, most = FUNCTIONS[name]
        if len(arguments) < least or (most is not None and len(arguments) > most):
            return CellError(VALUE, f"{name} takes {least if least == most else f'{least} or more' if most is None else f'{least} to {most}'} arguments, "
                                    f"not {len(arguments)}")
        if name == "CONCAT":
            return self._made(_join(self._each(arguments)))
        if name in ("SUM", "AVERAGE", "MIN", "MAX", "COUNT"):
            return self._aggregate(name, arguments)
        values = [self._one(argument) for argument in arguments]
        if name == "IF":
            return self._if(*values)
        if isinstance(values[0], CellError):
            return values[0]
        if name == "LEN":
            return len(value_text(values[0]))
        numbers = [_as_number(value) for value in values]
        for number in numbers:
            if isinstance(number, CellError):
                return number
        if name == "ABS":
            return abs(numbers[0])
        return round_half_up(numbers[0], int(numbers[1]) if len(numbers) > 1 else 0)

    @staticmethod
    def _if(condition: Any, yes: Any, no: Any = False) -> Any:
        if isinstance(condition, str):
            word = condition.upper()
            condition = word == "TRUE" if word in ("TRUE", "FALSE") else CellError(VALUE, "IF needs TRUE, FALSE or a number")
        if isinstance(condition, CellError):
            return condition
        return yes if condition else no

    def _each(self, arguments: Iterable[Any]) -> Iterator[Any]:
        for argument in arguments:
            if isinstance(argument, _Area):
                values = (self if argument.home is None else argument.home)._values
                for cell in self._look(argument.rect, values):
                    yield values[cell]
            else:
                yield argument

    def _aggregate(self, name: str, arguments: list[Any]) -> Any:
        total: int | float = 0
        count, low, high = 0, math.inf, -math.inf
        for argument in arguments:
            if isinstance(argument, _Area):
                part = self._total(argument.rect) if argument.home is None else self._add(argument.rect, argument.home._values)
            else:
                number = _as_number(argument)
                part = _Totals(error=number) if isinstance(number, CellError) else _Totals.of(number)
            if part.error is not None and name != "COUNT":
                return part.error
            total, count, low, high = total + part.total, count + part.count, min(low, part.low), max(high, part.high)
        if name == "COUNT":
            return count
        if name == "AVERAGE":
            return _tidy(total / count) if count else CellError(DIV0, "There are no numbers to average")
        if name == "SUM":
            return _tidy(total)
        return (low if name == "MIN" else high) if count else 0

    def _total(self, rect: Rect) -> _Totals:
        """The totals of a range, built on those of the largest range in it, and so on."""
        chain: list[tuple[Rect, Rect | None, Rect]] = []  # a range, the one in it, and the rest
        now: Rect | None = rect
        while now is not None and now not in self._totals:
            part, rest = self._ranges.within(now) or (None, now)
            chain.append((now, part, rest))
            now = part
        for whole, part, rest in reversed(chain):
            found = self._add(rest)
            if part is not None:
                known = self._totals[part]
                found = known.and_then(found) if part[0] == whole[0] else found.and_then(known)
            self._totals[whole] = found
        return self._totals[rect]

    def _add(self, rect: Rect, values: dict[Address, Any] | None = None) -> _Totals:
        """The totals of a range from its cells, here or in another sheet."""
        values = self._values if values is None else values
        whole, parts, count, low, high, error = 0, (), 0, math.inf, -math.inf, None
        for cell in self._look(rect, values):
            value = values[cell]
            if isinstance(value, int | float) and not isinstance(value, bool):
                if isinstance(value, int):
                    whole += value
                else:
                    parts = _plus(parts, value)
                count += 1
                low, high = min(low, value), max(high, value)
            elif error is None and isinstance(value, CellError):
                error = value
        return _Totals(whole, parts, count, low, high, error)


# -- series ------------------------------------------------------------------------------------------

_NUMBERED = re.compile(r"(.*?)([0-9]{1,15})", re.DOTALL)
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def continue_series(sources: Sequence[str], count: int, backwards: bool = False) -> list[str] | None:
    """The next ``count`` cells after ``sources``, or before them with ``backwards`` (the nearest first): numbers with equal
    steps, dates written as 2024-01-31, and texts that end in a number. None when there is no series and the cells are to
    be repeated. One number alone is repeated too."""
    if not sources or any(not source or is_formula(source) for source in sources):
        return None
    values = [read_input(source) for source in sources]
    write: Callable[[Any], str]
    if all(isinstance(value, int | float) and not isinstance(value, bool) for value in values):
        if len(values) < 2:
            return None
        steps = [decimal.Decimal(repr(value)) for value in values]

        def write(number: Any) -> str:
            return str(int(number)) if number == number.to_integral_value() and abs(number) <= EXACT else number_text(float(number))
    elif all(isinstance(value, str) and _DATE.fullmatch(value) for value in values):
        try:
            steps = [decimal.Decimal(datetime.date.fromisoformat(value).toordinal()) for value in values]
        except ValueError:  # there is no 31 February
            return None

        def write(number: Any) -> str:
            return datetime.date.fromordinal(int(number)).isoformat()
    elif all(isinstance(value, str) for value in values):
        matches = [_NUMBERED.fullmatch(value) for value in values]
        if any(match is None or match[1] != matches[0][1] for match in matches):  # type: ignore[index]
            return None
        steps = [decimal.Decimal(match[2]) for match in matches]  # type: ignore[index]
        lead, digits = matches[0][1], matches[0][2]  # type: ignore[index]

        def write(number: Any) -> str:
            if number < 0:
                raise ValueError("a numbered text does not go below 0")
            return text_source(f"{lead}{int(number):0{len(digits) if digits[0] == '0' else 1}d}")
    else:
        return None
    step = steps[1] - steps[0] if len(steps) > 1 else decimal.Decimal(1)
    if any(after - before != step for before, after in zip(steps, steps[1:])):
        return None
    start, step = (steps[0], -step) if backwards else (steps[-1], step)
    try:
        return [write(start + step * place) for place in range(1, count + 1)]
    except (ValueError, OverflowError):  # the calendar or the counting ends before that
        return None


# -- number formats ----------------------------------------------------------------------------------

_FORMAT = re.compile(r"""(?P<before>(?:"[^"]*"|[$\u20ac\u00a3\u00a5\u0020])*)(?P<whole>\#,\#\#0|0{1,20})(?:\.(?P<part>0{1,20}))?
                         (?P<power>E\+00)?(?P<percent>%?)(?P<after>(?:"[^"]*"|[$\u20ac\u00a3\u00a5\u0020])*)""", re.VERBOSE)


@lru_cache(maxsize=256)
def _read_format(pattern: str) -> dict[str, str] | None:
    match = _FORMAT.fullmatch(pattern)
    if match is None:
        raise ValueError(f"a number format is general, @ or a pattern such as 0.00, #,##0, 0% or \"$\"0.00, not {pattern!r}")
    return match.groupdict("")


def check_format(pattern: Any) -> str:
    """``pattern`` when it is a number format, else ValueError.

    ``general`` shows a number as it is and ``@`` as text. ``0.00`` has two places, ``#,##0`` separates thousands,
    ``000`` fills with zeros, ``0%`` shows a hundredfold and ``0.00E+00`` a power of ten. Currency signs and text in double
    quotes may stand before and after."""
    if not isinstance(pattern, str) or len(pattern) > 100:
        raise ValueError(f"a number format is text such as 0.00, not {pattern!r}")
    if pattern not in ("general", "@"):
        _read_format(pattern)
    return pattern


def format_value(value: Any, pattern: str = "general") -> str:
    """The text that a cell shows. Only numbers follow the pattern."""
    if pattern in ("general", "@") or isinstance(value, bool) or not isinstance(value, int | float):
        return value_text(value)
    found = _read_format(pattern)
    assert found is not None
    number, places = decimal.Decimal(repr(value)), len(found["part"])
    with decimal.localcontext(prec=700, rounding=decimal.ROUND_HALF_UP):
        if found["percent"]:
            number = number.scaleb(2)
        if found["power"]:
            digits = f"{float(number):.{places}E}".lstrip("-")
        else:
            digits = f"{abs(number):{',' if ',' in found['whole'] else ''}.{places}f}"
            if "," not in found["whole"]:
                digits = digits.zfill(len(found["whole"]) + (places + 1 if places else 0))
    minus = "-" if number < 0 and any(char in "123456789" for char in digits) else ""
    return f"{minus}{found['before'].replace(chr(34), '')}{digits}{found['percent']}{found['after'].replace(chr(34), '')}"


__all__ = [
    "AXES", "Address", "CODES", "CellError", "Engine", "FUNCTIONS", "Formula", "MAX_COLUMNS", "MAX_DEPTH", "MAX_READS", "MAX_ROWS", "MAX_TEXT",
    "Rect", "cell_name", "check_format", "column_index", "column_name", "continue_series", "deleted", "format_value", "inserted", "is_formula",
    "moved", "number_text", "parse_cell", "parse_range", "read_formula", "read_input", "renamed", "sheet_prefix", "shift", "text_source",
    "to_number", "value_text",
]
