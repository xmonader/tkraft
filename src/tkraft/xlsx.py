"""Reading and writing ``.xlsx`` workbooks. Standard library only.

    from tkraft import xlsx

    xlsx.write("orders.xlsx", [xlsx.Worksheet("Orders", [["Item", "Price", "Sum"], ["Tea", Decimal("2.50"), xlsx.Formula("B2*4")]],
                                              widths=[24, 12], formats={1: "#,##0.00"}, header=True)])
    book = xlsx.read("orders.xlsx")
    book.names                        # ["Orders"]
    book["Orders"].get(1, 1)           # 2.5: row and column count from 0
    book["Orders"].rows()              # a list of lists, None where nothing is

A cell takes a text, an int, a float, a ``Decimal``, a bool, a date, a time, a datetime, None or a ``Formula``. A text is
always stored as a text, also when it starts with ``=``: only a ``Formula`` is run by a spreadsheet. What a file cannot
hold as it is goes in as a text, so that nothing is lost: a whole number beyond 2**53, a date before 1900 and a datetime
with a time zone. NaN and infinity become the error ``#NUM!``.

A file that is read may come from anyone. Its unpacked size and its number of cells are limited, entity declarations are
refused, nothing is ever unpacked to disk, and what is wrong with a file is said by an ``XlsxError``.
"""

from __future__ import annotations

import datetime
import decimal
import math
import os
import posixpath
import re
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import IO, Any
from xml.parsers import expat
from xml.sax.saxutils import escape

from .grid_export import write_file

MAX_ROWS, MAX_COLUMNS = 1_048_576, 16_384
MAX_TEXT = 32_767  # characters in one cell
MAX_SIZE = 200_000_000  # bytes of a file once it is unpacked
MAX_CELLS = 2_000_000
MAX_PARTS = 10_000  # files inside the package
MAX_DEPTH = 100  # elements inside one another
EXACT = 2**53  # beyond this a float, which is what a spreadsheet keeps, skips whole numbers

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_DATE_FORMAT, _TIME_FORMAT, _DATETIME_FORMAT = "yyyy\\-mm\\-dd", "hh:mm:ss", "yyyy\\-mm\\-dd\\ hh:mm:ss"
# Characters that XML cannot hold, and \r, which a reader of XML turns into \n. A file writes them as _x000D_.
_UNSAFE = re.compile("[\x00-\x08\x0b-\x1f\ud800-\udfff\ufffe\uffff]")
# The "_" that ends the look of an escape may be the start of the escape of the character that follows.
_ESCAPE_LIKE = re.compile("_(?=x[0-9A-Fa-f]{4}(?:_|[\x00-\x08\x0b-\x1f\ud800-\udfff\ufffe\uffff]))")
_ESCAPED = re.compile("_x([0-9A-Fa-f]{4})_")
_BAD_NAME = re.compile(r"[\[\]:*?/\\\x00-\x1f\ud800-\udfff\ufffe\uffff]")


class XlsxError(ValueError):
    """A file that is not a workbook this module reads, or one that goes beyond a limit."""


class CellError(str):
    """The value of a cell that holds an error, such as ``#DIV/0!``."""

    def __repr__(self) -> str:
        return f"CellError({str(self)!r})"


@dataclass(frozen=True)
class Formula:
    """A formula in the language of spreadsheets, such as ``SUM(A1:A3)``; a ``=`` in front is taken off. ``value`` is what
    a program that does not calculate shows: give it when you know it."""

    text: str
    value: Any = None

    def __post_init__(self) -> None:
        if not isinstance(self.text, str) or not self.text.lstrip("=").strip():
            raise ValueError(f"A formula needs a text, not {self.text!r}")
        if isinstance(self.value, Formula):
            raise ValueError("The value of a formula cannot be a formula")
        object.__setattr__(self, "text", self.text.removeprefix("="))


@dataclass
class Worksheet:
    """One sheet to write. ``rows`` is any iterable of rows of cells. ``widths`` are in characters, by column from 0, as a
    list or a dict; ``formats`` are number formats of a spreadsheet (``#,##0.00``, ``0%``) by column. ``header`` is how many
    of the first rows are headings (True is 1): they are bold and stay in sight while the rest scrolls."""

    name: str
    rows: Iterable[Iterable[Any]] = ()
    widths: Sequence[float | None] | Mapping[int, float] = ()
    formats: Mapping[int, str] = field(default_factory=dict)
    header: int = 0


def check_name(name: Any, used: set[str]) -> str:
    """A name that a sheet can have and that no sheet before it has."""
    if (not isinstance(name, str) or not name.strip() or len(name) > 31 or _BAD_NAME.search(name)
            or name.startswith("'") or name.endswith("'") or name.casefold() == "history"):
        raise ValueError(f"A sheet name has 1 to 31 characters, none of []:*?/\\, no apostrophe at an end and is not History: {name!r}")
    if name.casefold() in used:
        raise ValueError(f"Two sheets are named {name!r}")
    used.add(name.casefold())
    return name


def number_format(spec: Any) -> str:
    """The number format of a spreadsheet for a Python format such as ``,.2f``, ``d`` or ``.1%``; "" when there is none."""
    found = re.fullmatch(r"(?:\{(?::)?)?([^{}]*)\}?", spec) if isinstance(spec, str) and spec else None
    parts = re.fullmatch(r"[<>^]?[+ ]?\d*(,|_)?(?:\.(\d+))?([dfF%n])?", found[1]) if found else None
    if not parts or not (parts[1] or parts[2] or parts[3]):
        return ""
    group, places, kind = parts[1], parts[2], parts[3]
    digits = int(places) if places is not None else (6 if kind in ("f", "F", "%") else 0)
    if digits > 30:
        return ""
    body = ("#,##0" if group else "0") + ("." + "0" * digits if digits else "")
    return body + "%" if kind == "%" else body


# -- writing ----------------------------------------------------------------------------------------------------


def _finite(value: int | float | decimal.Decimal) -> bool:
    """Whether a cell can hold the number; a huge int and a signaling NaN cannot be asked of ``math.isfinite``."""
    try:
        return math.isfinite(value)
    except (OverflowError, ValueError):
        return False


def column_letters(column: int) -> str:
    """The letters of a column counted from 0: A, B, ... Z, AA."""
    letters = ""
    column += 1
    while column:
        column, rest = divmod(column - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _xml_text(text: str) -> str:
    if len(text) > MAX_TEXT:
        raise ValueError(f"A cell holds at most {MAX_TEXT} characters, not {len(text)}")
    text = _ESCAPE_LIKE.sub("_x005F_", text)
    return escape(_UNSAFE.sub(lambda found: f"_x{ord(found[0]):04X}_", text))


def _serial(value: datetime.date | datetime.time) -> float | None:
    """The number a spreadsheet keeps for a moment; None when it has none (before 1900, or with a time zone)."""
    if isinstance(value, datetime.time):
        if value.tzinfo is not None:
            return None
        return (value.hour * 3600 + value.minute * 60 + value.second + value.microsecond / 1e6) / 86400
    day = value.date() if isinstance(value, datetime.datetime) else value
    if day.year < 1900 or (isinstance(value, datetime.datetime) and value.tzinfo is not None):
        return None
    # A spreadsheet counts a 29 February 1900 that never was, so the days before it are one less.
    whole = (day - datetime.date(1899, 12, 30 if day >= datetime.date(1900, 3, 1) else 31)).days
    return whole + _serial(value.time()) if isinstance(value, datetime.datetime) else whole  # type: ignore[operator]


def _usual_format(value: datetime.date | datetime.time) -> str:
    if isinstance(value, datetime.datetime):
        return _DATETIME_FORMAT
    return _TIME_FORMAT if isinstance(value, datetime.time) else _DATE_FORMAT


class _Styles:
    """The looks of cells that the file needs, each listed once."""

    def __init__(self) -> None:
        self.found: dict[tuple[str, bool], int] = {("", False): 0}
        self.codes: list[str] = []

    def of(self, code: str, bold: bool) -> int:
        if code == "General":
            code = ""
        if _UNSAFE.search(code):
            raise ValueError(f"A number format cannot hold control characters: {code!r}")
        key = (code, bold)
        if key not in self.found:
            if code and code not in self.codes:
                self.codes.append(code)
            self.found[key] = len(self.found)
        return self.found[key]

    def xml(self) -> str:
        formats = "".join(f'<numFmt numFmtId="{164 + n}" formatCode="{escape(code, {chr(34): "&quot;"})}"/>' for n, code in enumerate(self.codes))
        looks = "".join(
            f'<xf numFmtId="{164 + self.codes.index(code) if code else 0}" fontId="{int(bold)}" fillId="0" borderId="0" xfId="0"'
            f'{" applyNumberFormat=" + chr(34) + "1" + chr(34) if code else ""}{" applyFont=" + chr(34) + "1" + chr(34) if bold else ""}/>'
            for code, bold in self.found)
        font = '<sz val="11"/><name val="Calibri"/><family val="2"/>'
        return (f'{_HEAD}<styleSheet xmlns="{_MAIN}">' + (f'<numFmts count="{len(self.codes)}">{formats}</numFmts>' if formats else "")
                + f'<fonts count="2"><font>{font}</font><font><b/>{font}</font></fonts>'
                + '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
                + '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
                + '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                + f'<cellXfs count="{len(self.found)}">{looks}</cellXfs>'
                + '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


class _Writer:
    def __init__(self) -> None:
        self.styles = _Styles()
        self.shared: dict[str, int] = {}

    def text(self, value: str) -> int:
        found = self.shared.get(value)
        if found is None:
            found = self.shared[value] = len(self.shared)
        return found

    def cell(self, place: str, value: Any, code: str, bold: bool) -> str:
        if value is None:
            return ""
        kind, inner = "", ""
        if isinstance(value, Formula):
            return self.formula(place, value, code, bold)
        if isinstance(value, bool):
            kind, inner = "b", "1" if value else "0"
        elif isinstance(value, int) and -EXACT <= value <= EXACT:
            inner = str(int(value))
        elif isinstance(value, float | decimal.Decimal):
            if isinstance(value, decimal.Decimal) and value.is_finite() and decimal.Decimal(repr(float(value))) != value:
                return self.cell(place, str(value), "", bold)  # more digits, or a size, that a float does not have
            if _finite(value):
                inner = repr(float(value)) if isinstance(value, float) else str(value)
            else:
                kind, inner = "e", "#NUM!"
        elif isinstance(value, datetime.date | datetime.time):
            serial = _serial(value)
            if serial is None:
                return self.cell(place, value.isoformat(), "", bold)
            inner = repr(serial)
            code = code or _usual_format(value)
        elif isinstance(value, CellError):
            kind, inner = "e", escape(value)
        else:
            kind, inner, code = "s", str(self.text(_xml_text(str(value)))), ""
        style = self.styles.of(code, bold)
        return f'<c r="{place}"{f" s={chr(34)}{style}{chr(34)}" if style else ""}{f" t={chr(34)}{kind}{chr(34)}" if kind else ""}><v>{inner}</v></c>'

    def formula(self, place: str, formula: Formula, code: str, bold: bool) -> str:
        value, kind, cached = formula.value, "", ""
        if isinstance(value, bool):
            kind, cached = "b", "1" if value else "0"
        elif isinstance(value, int | float | decimal.Decimal) and _finite(value):
            cached = str(value)
        elif isinstance(value, datetime.date | datetime.time) and (serial := _serial(value)) is not None:
            cached, code = repr(serial), code or _usual_format(value)
        elif value is not None:
            kind, cached = "e" if isinstance(value, CellError) else "str", _xml_text(str(value))
        style = self.styles.of(code, bold)
        return (f'<c r="{place}"{f" s={chr(34)}{style}{chr(34)}" if style else ""}{f" t={chr(34)}{kind}{chr(34)}" if kind else ""}>'
                f"<f>{_xml_text(formula.text)}</f>" + (f"<v>{cached}</v>" if value is not None else "") + "</c>")

    def sheet(self, sheet: Worksheet, handle: IO[bytes]) -> None:
        header = int(sheet.header)
        if header < 0:
            raise ValueError(f"header must be a number of rows, not {sheet.header!r}")
        parts = [f'{_HEAD}<worksheet xmlns="{_MAIN}">']
        if header:
            parts.append(f'<sheetViews><sheetView workbookViewId="0"><pane ySplit="{header}" topLeftCell="A{header + 1}" activePane="bottomLeft" state="frozen"/>'
                         '<selection pane="bottomLeft"/></sheetView></sheetViews>')
        parts.append('<sheetFormatPr defaultRowHeight="15"/>')
        parts.append(self.columns(sheet.widths))
        parts.append("<sheetData>")
        handle.write("".join(parts).encode())
        formats = dict(sheet.formats)
        letters: list[str] = []
        chunk: list[str] = []
        for number, row in enumerate(sheet.rows):
            if number >= MAX_ROWS:
                raise ValueError(f"A sheet holds at most {MAX_ROWS} rows")
            if isinstance(row, str | bytes):
                raise ValueError(f"A row is a list of cells, not {row!r}")
            bold = number < header
            cells = []
            for column, value in enumerate(row):
                if column >= MAX_COLUMNS:
                    raise ValueError(f"A sheet holds at most {MAX_COLUMNS} columns")
                if column == len(letters):
                    letters.append(column_letters(column))
                cells.append(self.cell(f"{letters[column]}{number + 1}", value, "" if bold else formats.get(column, ""), bold))
            chunk.append(f'<row r="{number + 1}">{"".join(cells)}</row>')
            if len(chunk) >= 1000:
                handle.write("".join(chunk).encode())
                chunk.clear()
        handle.write(("".join(chunk) + "</sheetData></worksheet>").encode())

    @staticmethod
    def columns(widths: Any) -> str:
        items = widths.items() if isinstance(widths, Mapping) else enumerate(widths)
        found = []
        for column, width in sorted(items):
            if width is None:
                continue
            if not 0 <= column < MAX_COLUMNS or not 0 < width <= 255:
                raise ValueError(f"A column width is from 0 to 255 characters, not {width!r} for column {column!r}")
            found.append(f'<col min="{column + 1}" max="{column + 1}" width="{width}" customWidth="1"/>')
        return f"<cols>{''.join(found)}</cols>" if found else ""


def _package(handle: IO[bytes], sheets: list[Worksheet]) -> None:
    writer, used = _Writer(), set()
    names = [check_name(sheet.name, used) for sheet in sheets]
    numbers = range(1, len(sheets) + 1)
    with zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as package:
        for number, sheet in zip(numbers, sheets):
            with package.open(f"xl/worksheets/sheet{number}.xml", "w") as part:
                writer.sheet(sheet, part)
        with package.open("xl/sharedStrings.xml", "w") as part:
            part.write(f'{_HEAD}<sst xmlns="{_MAIN}" uniqueCount="{len(writer.shared)}">'.encode())
            for text in writer.shared:
                part.write(f'<si><t xml:space="preserve">{text}</t></si>'.encode())
            part.write(b"</sst>")
        package.writestr("xl/styles.xml", writer.styles.xml())
        quoted = {'"': "&quot;"}
        package.writestr("xl/workbook.xml", f'{_HEAD}<workbook xmlns="{_MAIN}" xmlns:r="{_REL}"><bookViews><workbookView/></bookViews><sheets>'
                         + "".join(f'<sheet name="{escape(_ESCAPE_LIKE.sub("_x005F_", name), quoted)}" sheetId="{n}" r:id="rId{n}"/>' for n, name in zip(numbers, names))
                         + '</sheets><calcPr calcId="191029" fullCalcOnLoad="1"/></workbook>')
        relations = [f'<Relationship Id="rId{n}" Type="{_REL}/worksheet" Target="worksheets/sheet{n}.xml"/>' for n in numbers]
        relations.append(f'<Relationship Id="rId{len(sheets) + 1}" Type="{_REL}/styles" Target="styles.xml"/>')
        relations.append(f'<Relationship Id="rId{len(sheets) + 2}" Type="{_REL}/sharedStrings" Target="sharedStrings.xml"/>')
        package.writestr("xl/_rels/workbook.xml.rels", f'{_HEAD}<Relationships xmlns="{_PACKAGE}/relationships">{"".join(relations)}</Relationships>')
        package.writestr("_rels/.rels", f'{_HEAD}<Relationships xmlns="{_PACKAGE}/relationships">'
                         f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        kinds = [f'<Override PartName="/xl/workbook.xml" ContentType="{_TYPE}.sheet.main+xml"/>',
                 f'<Override PartName="/xl/styles.xml" ContentType="{_TYPE}.styles+xml"/>',
                 f'<Override PartName="/xl/sharedStrings.xml" ContentType="{_TYPE}.sharedStrings+xml"/>']
        kinds += [f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="{_TYPE}.worksheet+xml"/>' for n in numbers]
        package.writestr("[Content_Types].xml", f'{_HEAD}<Types xmlns="{_PACKAGE}/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         f'<Default Extension="xml" ContentType="application/xml"/>{"".join(kinds)}</Types>')


def write(target: Any, sheets: Worksheet | Iterable[Worksheet]) -> None:
    """Write one sheet or several to a path or a binary file. A file at the path is replaced once the new one is complete."""
    listed = [sheets] if isinstance(sheets, Worksheet) else list(sheets)
    if not listed or not all(isinstance(sheet, Worksheet) for sheet in listed):
        raise ValueError("A workbook needs at least one Worksheet")
    if isinstance(target, str | os.PathLike):
        write_file(target, lambda handle: _package(handle, listed), None)
    elif hasattr(target, "write"):
        _package(target, listed)
    else:
        raise ValueError(f"target must be a path or a binary file open for writing, not {target!r}")


# -- reading ----------------------------------------------------------------------------------------------------


@dataclass
class ReadSheet:
    """One sheet of a file that was read. ``cells`` holds only the cells that have a value, by (row, column) from 0.
    ``formulas`` holds the text of the formula of a cell; its value in ``cells`` is the one the file has stored for it.
    A formula that a file shares between cells is listed at the first of them."""

    name: str
    cells: dict[tuple[int, int], Any] = field(default_factory=dict)
    formulas: dict[tuple[int, int], str] = field(default_factory=dict)

    def get(self, row: int, column: int) -> Any:
        return self.cells.get((row, column))

    @property
    def size(self) -> tuple[int, int]:
        """How many rows and columns reach to the last cell."""
        if not self.cells:
            return 0, 0
        return max(row for row, _ in self.cells) + 1, max(column for _, column in self.cells) + 1

    def rows(self, limit: int = MAX_CELLS) -> list[list[Any]]:
        """Every row up to the last cell, with None where nothing is. A few cells far apart can make a huge table: beyond
        ``limit`` cells an ``XlsxError`` is raised, and ``cells`` is the way to read the sheet."""
        rows, columns = self.size
        if rows * columns > limit:
            raise XlsxError(f"The sheet {self.name!r} spans {rows} by {columns} cells, more than {limit}: read its cells")
        return [[self.cells.get((row, column)) for column in range(columns)] for row in range(rows)]


@dataclass
class Workbook:
    """The sheets of a file that was read, by number or name."""

    sheets: list[ReadSheet]

    @property
    def names(self) -> list[str]:
        return [sheet.name for sheet in self.sheets]

    def __getitem__(self, key: int | str) -> ReadSheet:
        if isinstance(key, str):
            for sheet in self.sheets:
                if sheet.name == key:
                    return sheet
            raise KeyError(key)
        return self.sheets[key]

    def __len__(self) -> int:
        return len(self.sheets)

    def __iter__(self) -> Iterator[ReadSheet]:
        return iter(self.sheets)


Start = Callable[[str, dict[str, str]], None]


class _Package:
    """The parts of a file, read with limits."""

    def __init__(self, package: zipfile.ZipFile, max_size: int) -> None:
        self.package, self.left = package, max_size
        infos = package.infolist()
        if len(infos) > MAX_PARTS:
            raise XlsxError(f"The file has more than {MAX_PARTS} parts")
        self.parts: dict[str, zipfile.ZipInfo] = {}
        total = 0
        for info in infos:
            name = info.filename
            if name.startswith("/") or "\\" in name or ":" in name or ".." in name.split("/"):
                raise XlsxError(f"The file has a part with a path that leads out of it: {name!r}")
            if name.casefold() in self.parts:
                raise XlsxError(f"The file has two parts named {name!r}")
            if info.flag_bits & 1:
                raise XlsxError("The file is encrypted")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise XlsxError(f"The part {name!r} is packed in a way that a workbook does not use")
            self.parts[name.casefold()] = info  # names of parts are compared without regard to case
            total += info.file_size
        if total > max_size:
            raise XlsxError(f"The file unpacks to more than {max_size} bytes")

    def has(self, name: str) -> bool:
        return name.casefold() in self.parts

    def parse(self, name: str, start: Start, end: Callable[[str], None] | None = None, text: Callable[[str], None] | None = None) -> None:
        """Run the XML of a part past three functions. Elements and attributes come without their namespaces, but for
        an attribute of another namespace than the element's, which is named ``rel:`` and its name."""
        if not self.has(name):
            raise XlsxError(f"The file has no part {name!r}")
        parser = expat.ParserCreate(namespace_separator=" ")
        parser.buffer_text = True
        depth = 0

        def refuse(*_args: Any) -> None:
            raise XlsxError(f"The part {name!r} declares a document type or an entity, which a workbook never does")

        def started(tag: str, attributes: dict[str, str]) -> None:
            nonlocal depth
            depth += 1
            if depth > MAX_DEPTH:
                raise XlsxError(f"The part {name!r} nests more than {MAX_DEPTH} elements")
            start(tag.rpartition(" ")[2], {("rel:" + key.rpartition(" ")[2] if " " in key else key): value for key, value in attributes.items()})

        def ended(tag: str) -> None:
            nonlocal depth
            depth -= 1
            if end is not None:
                end(tag.rpartition(" ")[2])

        parser.StartElementHandler = started
        parser.EndElementHandler = ended
        parser.StartDoctypeDeclHandler = refuse
        parser.EntityDeclHandler = refuse
        if text is not None:
            parser.CharacterDataHandler = text
        with self.package.open(self.parts[name.casefold()]) as handle:
            while chunk := handle.read(65536):
                self.left -= len(chunk)
                if self.left < 0:
                    raise XlsxError("The file unpacks to more than it may")
                parser.Parse(chunk, False)
        parser.Parse(b"", True)

    def relations(self, part: str) -> dict[str, tuple[str, str]]:
        """What a part points to: by id, the kind of the relation and the name of the part it leads to."""
        folder, _, base = part.rpartition("/")
        name = posixpath.join(folder, "_rels", f"{base}.rels")
        found: dict[str, tuple[str, str]] = {}
        if not self.has(name):
            return found

        def start(tag: str, attributes: dict[str, str]) -> None:
            if tag != "Relationship" or attributes.get("TargetMode") == "External":
                return
            target = attributes.get("Target", "")
            path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join(folder, target))
            if path == ".." or path.startswith("../"):
                raise XlsxError(f"The file points outside itself: {target!r}")
            found[attributes.get("Id", "")] = (attributes.get("Type", "").rpartition("/")[2], path)

        self.parse(name, start)
        return found


def _unescape(text: str) -> str:
    """The characters that a file writes as _x000D_. Two of them can be the halves of one character."""
    if "_x" not in text:
        return text
    found = _ESCAPED.sub(lambda match: chr(int(match[1], 16)), text)
    return found.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _strings(package: _Package, part: str) -> list[str]:
    found: list[str] = []
    pieces: list[str] = []
    inside = hidden = False

    def start(tag: str, _attributes: dict[str, str]) -> None:
        nonlocal inside, hidden
        if tag == "si":
            pieces.clear()
        elif tag == "rPh":  # how a text is read aloud: not a part of it
            hidden = True
        elif tag == "t":
            inside = not hidden

    def end(tag: str) -> None:
        nonlocal inside, hidden
        if tag == "si":
            found.append(_unescape("".join(pieces)))
        elif tag == "rPh":
            hidden = False
        elif tag == "t":
            inside = False

    def text(data: str) -> None:
        if inside:
            pieces.append(data)

    package.parse(part, start, end, text)
    return found


def date_kind(number: int, code: str) -> str:
    """What a number format shows: ``date``, ``time``, ``datetime`` or "" for a number. ``number`` is the id of the
    format and ``code`` its text, "" for a built-in one. A format of elapsed time, such as ``[h]:mm``, is a number."""
    if not code:
        if number in (14, 15, 16, 17, *range(27, 32), 36, *range(50, 59)):
            return "date"
        if number in (18, 19, 20, 21, 32, 33, 34, 35, 45, 47):
            return "time"
        return "datetime" if number == 22 else ""
    if len(code) > 255:  # longer than a spreadsheet takes, and the patterns below are slow on a long run of brackets
        return ""
    plain = re.sub(r'"[^"]*"|\\.|_.|\*.', "", code).partition(";")[0].lower()
    if plain == "general" or re.search(r"\[(h+|m+|s+)\]", plain):
        return ""
    plain = re.sub(r"\[[^\]]*\]", "", plain)
    day = "y" in plain or "d" in plain
    clock = "h" in plain or "s" in plain or "am/pm" in plain
    if not day and not clock:
        day = "m" in plain and not re.search(r"[0#?]", plain)  # a month by its name
    return "datetime" if day and clock else "date" if day else "time" if clock else ""


def _moment(serial: float, kind: str, from_1904: bool) -> Any:
    """The date or time that a number stands for; the number itself when it stands for none."""
    if not 0 <= serial < 2_958_466:  # the last day is 31 December 9999
        return serial
    total = round(serial * 86_400_000)  # to the millisecond, which is as fine as a spreadsheet shows
    if serial < 1:
        total = min(total, 86_399_999)  # the last instant of a day must not round into the next one
    days, rest = divmod(total, 86_400_000)
    clock = (datetime.datetime.min + datetime.timedelta(milliseconds=rest)).time()
    if not from_1904:
        if days == 0:
            return clock
        if days == 60:  # the 29 February 1900 that never was
            return serial
        base = datetime.date(1899, 12, 31 if days < 60 else 30)
    else:
        if days == 0 and kind == "time":
            return clock
        base = datetime.date(1904, 1, 1)
    try:
        day = base + datetime.timedelta(days=days)
    except OverflowError:
        return serial
    if kind == "date" and not rest:
        return day
    return datetime.datetime.combine(day, clock)


def _styles(package: _Package, part: str) -> list[str]:
    """For each look of a cell, what kind of moment its number is, "" for a plain number."""
    codes: dict[int, str] = {}
    looks: list[int] = []
    inside = False

    def start(tag: str, attributes: dict[str, str]) -> None:
        nonlocal inside
        if tag == "numFmt":
            codes[int(attributes.get("numFmtId", "0"))] = attributes.get("formatCode", "")
        elif tag == "cellXfs":
            inside = True
        elif tag == "xf" and inside:
            looks.append(int(attributes.get("numFmtId", "0")))

    def end(tag: str) -> None:
        nonlocal inside
        if tag == "cellXfs":
            inside = False

    package.parse(part, start, end)
    return [date_kind(number, codes.get(number, "")) for number in looks]


def _place(reference: str) -> tuple[int, int]:
    """Row and column, from 0, of a reference such as B4."""
    found = re.fullmatch(r"([A-Z]{1,3})([1-9]\d{0,6})", reference)
    if not found:
        raise XlsxError(f"{reference!r} is not a cell")
    column = 0
    for letter in found[1]:
        column = column * 26 + ord(letter) - 64
    row, column = int(found[2]) - 1, column - 1
    if row >= MAX_ROWS or column >= MAX_COLUMNS:
        raise XlsxError(f"The cell {reference} is outside a sheet")
    return row, column


class _SheetReader:
    def __init__(self, sheet: ReadSheet, shared: list[str], kinds: list[str], from_1904: bool, budget: list[int]) -> None:
        self.sheet, self.shared, self.kinds, self.from_1904, self.budget = sheet, shared, kinds, from_1904, budget
        self.row, self.column = -1, -1
        self.kind, self.style = "", 0
        self.value: list[str] = []
        self.formula: list[str] = []
        self.inline: list[str] = []
        self.into: list[str] | None = None
        self.hidden = False

    def start(self, tag: str, attributes: dict[str, str]) -> None:
        if tag == "row":
            number = attributes.get("r")
            if number is not None and not (number.isascii() and number.isdigit() and 0 < int(number) <= MAX_ROWS):
                raise XlsxError(f"{number!r} is not a row")
            self.row, self.column = self.row + 1 if number is None else int(number) - 1, -1
        elif tag == "c":
            reference = attributes.get("r")
            if reference is None:
                self.row, self.column = max(self.row, 0), self.column + 1
                if self.row >= MAX_ROWS or self.column >= MAX_COLUMNS:
                    raise XlsxError("A cell is outside a sheet")
            else:
                self.row, self.column = _place(reference)
            self.kind, style = attributes.get("t", "n"), attributes.get("s", "0")
            self.style = int(style) if style.isascii() and style.isdigit() else 0
            self.value.clear()
            self.formula.clear()
            self.inline.clear()
        elif tag == "v":
            self.into = self.value
        elif tag == "f":
            self.into = self.formula
        elif tag == "rPh":
            self.hidden = True
        elif tag == "t" and not self.hidden:
            self.into = self.inline

    def text(self, data: str) -> None:
        if self.into is not None:
            self.into.append(data)

    def end(self, tag: str) -> None:
        if tag in ("v", "f", "t"):
            self.into = None
        elif tag == "rPh":
            self.hidden = False
        elif tag == "c":
            self.finish()

    def finish(self) -> None:
        value, place = self.read(), (self.row, self.column)
        formula = "".join(self.formula)
        if value is None and not formula:
            return
        self.budget[0] -= 1
        if self.budget[0] < 0:
            raise XlsxError("The file has more cells than it may")
        if value is not None:
            self.sheet.cells[place] = value
        if formula:
            self.sheet.formulas[place] = _unescape(formula)

    def read(self) -> Any:
        if self.kind == "inlineStr":
            return _unescape("".join(self.inline))
        text = "".join(self.value)
        if self.kind == "str":
            return _unescape(text)
        if not text:
            return None
        if self.kind == "s":
            if not (text.isascii() and text.isdigit() and int(text) < len(self.shared)):
                raise XlsxError(f"A cell points to the shared text {text!r}, which the file does not have")
            return self.shared[int(text)]
        if self.kind == "b":
            return text.strip() in ("1", "true")
        if self.kind == "e":
            return CellError(text)
        if self.kind == "d":
            for read in (datetime.date.fromisoformat, datetime.datetime.fromisoformat, datetime.time.fromisoformat):
                try:
                    return read(text.removesuffix("Z"))
                except ValueError:
                    pass
            raise XlsxError(f"{text!r} is not a date")
        number: int | float
        try:
            number = int(text) if re.fullmatch(r"\s*-?\d{1,18}\s*", text) else float(text)
        except ValueError:
            raise XlsxError(f"{text[:40]!r} is not a number") from None
        if not math.isfinite(number):
            raise XlsxError(f"{text[:40]!r} is not a number")
        kind = self.kinds[self.style] if self.style < len(self.kinds) else ""
        return _moment(number, kind, self.from_1904) if kind else number


def _read(package: _Package, max_cells: int) -> Workbook:
    main = next((path for kind, path in package.relations("").values() if kind == "officeDocument"), "xl/workbook.xml")
    listed: list[tuple[str, str]] = []
    from_1904 = False

    def start(tag: str, attributes: dict[str, str]) -> None:
        nonlocal from_1904
        if tag == "workbookPr":
            from_1904 = attributes.get("date1904", "") in ("1", "true", "on")
        elif tag == "sheet":
            listed.append((_unescape(attributes.get("name", "")), attributes.get("rel:id", "")))

    package.parse(main, start)
    relations = package.relations(main)
    by_kind = {kind: path for kind, path in relations.values()}
    shared = _strings(package, by_kind["sharedStrings"]) if "sharedStrings" in by_kind else []
    kinds = _styles(package, by_kind["styles"]) if "styles" in by_kind else []
    budget = [max_cells]
    sheets = []
    for name, link in listed:
        kind, path = relations.get(link, ("", ""))
        if not path:
            raise XlsxError(f"The file does not say where the sheet {name!r} is")
        if kind != "worksheet":
            continue  # a chart on a sheet of its own
        sheet = ReadSheet(name)
        reader = _SheetReader(sheet, shared, kinds, from_1904, budget)
        package.parse(path, reader.start, reader.end, reader.text)
        sheets.append(sheet)
    return Workbook(sheets)


def read(source: Any, max_size: int = MAX_SIZE, max_cells: int = MAX_CELLS) -> Workbook:
    """Read a workbook from a path or a binary file. ``max_size`` limits the bytes it unpacks to and ``max_cells`` how many
    cells with something in them there may be, over all sheets."""
    try:
        with zipfile.ZipFile(source) as archive:
            return _read(_Package(archive, max_size), max_cells)
    except XlsxError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, expat.ExpatError, EOFError, NotImplementedError, RuntimeError,
            ValueError, OverflowError, LookupError) as error:
        raise XlsxError(f"This is not an xlsx file that can be read: {error}") from error


__all__ = ["CellError", "Formula", "ReadSheet", "Workbook", "Worksheet", "XlsxError", "check_name", "column_letters", "date_kind",
           "number_format", "read", "write"]
