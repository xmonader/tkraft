"""A list or table of rows that any number of views show, edit and keep in step. Standard library only.

``TableModel``   rows (dicts, objects or tuples) and ``Column`` descriptions. ``insert``, ``update``,
                 ``remove`` and ``reset`` tell every subscribed view what changed, so a view redraws
                 only that part. Tk is touched from the main thread only: change a model there.
``ModelView``    the same rows seen sorted and filtered. It has the same read methods as a model, so a
                 grid or list shows either one, and it turns the changes of its source into changes
                 of its own rows.
``Model``        the small interface a view needs. A model that reads rows from a database (or from a
                 file, or computes them) subclasses it: ``count``, ``value`` and ``subscribe`` are
                 required; ``order`` is where a database model pushes sorting and filtering into SQL.
``feed_listbox`` / ``feed_combobox``   keep a Listbox or a Combobox in step with one column.
``ModelClient``  what every TKRad view widget inherits to take a ``model`` and follow its changes.

A row is whatever the program already has: a dict, an object with attributes, or a tuple or list
(read by column position). The view never copies rows; it reads them when it draws them.
"""

from __future__ import annotations

import ast
import bisect
import datetime
import decimal
import math
import re
import sys
import tkinter as tk
import traceback
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from . import validate

TYPES = ("text", "int", "float", "bool", "date", "time", "datetime")
EDITORS = ("", "text", "check", "choice", "date")
ALIGNS = ("", "left", "center", "right")
DEFAULT_FORMATS = {"date": "%Y-%m-%d", "time": "%H:%M", "datetime": "%Y-%m-%d %H:%M"}
TRUE_WORDS = frozenset({"1", "true", "yes", "y", "on", "x", "\u2611", "\u2713"})
FALSE_WORDS = frozenset({"", "0", "false", "no", "n", "off", "\u2610"})
CHECKED, UNCHECKED = "\u2611", "\u2610"
_GROUPED = re.compile(r"[+-]?\d{1,3}(,\d{3})+(\.\d*)?([eE][+-]?\d+)?")

Callback = Callable[["Change"], None]


def report_error(error: BaseException) -> None:
    """Send an exception the model cannot handle itself to the application's one error path
    (``report_callback_exception`` of the main window); with no window it goes to stderr."""
    root = getattr(tk, "_default_root", None)
    try:
        if root is None:
            raise RuntimeError("no window")
        root.report_callback_exception(type(error), error, error.__traceback__)
    except Exception:  # noqa: BLE001 - the error path itself failed: stderr is the last resort
        traceback.print_exception(type(error), error, error.__traceback__, file=sys.stderr)


# -- columns -----------------------------------------------------------------------------------------------


# -- calculated columns ------------------------------------------------------------------------------------


class EditRefused(ValueError):
    """A change a model will not take (the database refused it, the column is calculated). The message is
    shown to the person who typed the value, and what they typed stays in the editor."""


def _ungroup(text: str) -> str:
    """``text`` without its thousands commas; ValueError when a comma is anything else (``3,50``)."""
    if "," in text and not _GROUPED.fullmatch(text):
        raise ValueError("a comma only separates thousands")
    return text.replace(",", "")


def _title(text: Any) -> str:
    return str(text).title()


FORMULA_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "abs": abs, "round": round, "min": min, "max": max, "sum": sum, "len": len, "int": int, "float": float,
    "str": str, "bool": bool, "upper": lambda text: str(text).upper(), "lower": lambda text: str(text).lower(),
    "title": _title,
}


class Formula:
    """A checked arithmetic expression over the values of one row: ``qty * price``, ``round(total * 1.2, 2)``,
    ``upper(first) + ' ' + last``, ``'big' if total > 100 else 'small'``. Only column names, numbers, text,
    operators, comparisons, ``if`` expressions and the functions in ``FORMULA_FUNCTIONS`` are allowed:
    no attributes, indexes or imports, so a formula in a project file cannot run arbitrary code."""

    def __init__(self, source: str, names: frozenset[str], code: Any) -> None:
        self.source = source
        self.names = names  # the columns it reads
        self._code = code

    def __call__(self, scope: dict[str, Any]) -> Any:
        return eval(self._code, {"__builtins__": {}, **FORMULA_FUNCTIONS}, scope)  # noqa: S307 - the tree was checked


_FORMULA_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Call, ast.Name, ast.Constant,
    ast.Load, ast.operator, ast.unaryop, ast.boolop, ast.cmpop, ast.keyword,
)


def compile_formula(source: str, owner: str = "") -> Formula:
    where = f"Column {owner!r}: " if owner else ""
    try:
        tree = ast.parse(source.strip(), mode="eval")
    except SyntaxError as error:
        raise ValueError(f"{where}the formula {source!r} is not an expression ({error.msg})") from None
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, _FORMULA_NODES):
            raise ValueError(f"{where}the formula may only use names, numbers, text, operators and functions, not {type(node).__name__}")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FORMULA_FUNCTIONS:
                raise ValueError(f"{where}the formula calls something that is not one of {', '.join(FORMULA_FUNCTIONS)}")
        elif isinstance(node, ast.Name) and node.id not in FORMULA_FUNCTIONS:
            names.add(node.id)
        elif isinstance(node, ast.Constant) and not isinstance(node.value, int | float | str | bool | type(None)):
            raise ValueError(f"{where}the formula has a value of an unsupported type")
    return Formula(source.strip(), frozenset(names), compile(tree, "<formula>", "eval"))


AGGREGATES = ("sum", "count", "avg", "min", "max")


def summarize(function: str, values: Iterable[Any]) -> Any:
    """``sum``, ``count``, ``avg``, ``min`` or ``max`` of the values that are not blank. Text is not a number:
    ``sum`` and ``avg`` skip it; ``count``, ``min`` and ``max`` take any value that can be compared."""
    if function not in AGGREGATES:
        raise ValueError(f"A total is one of {', '.join(AGGREGATES)}, not {function!r}")
    present = [value for value in values if value is not None and value != ""]
    if function == "count":
        return len(present)
    if function in {"sum", "avg"}:
        numbers = [v for v in present if isinstance(v, int | float | decimal.Decimal) and not isinstance(v, bool)]
        if function == "avg":
            return None if not numbers else summarize("sum", numbers) / len(numbers)
        if any(isinstance(v, decimal.Decimal) for v in numbers):
            exact = [decimal.Decimal(str(v)) if isinstance(v, float) else v for v in numbers]  # the two do not add up
            return sum(exact, decimal.Decimal(0))
        return sum(numbers) if all(isinstance(v, int) for v in numbers) else math.fsum(numbers)
    if not present:
        return None
    try:
        return min(present) if function == "min" else max(present)
    except TypeError:
        return None  # values that cannot be compared with each other


@dataclass
class Column:
    """One column: how to find the value in a row, and how to show, sort, read and check it.

    ``format`` is a Python format spec (``,.2f``), a ``{}`` template, a ``strftime`` pattern for dates,
    ``Yes;No`` for a bool, or a function. ``width`` 0 lets the view choose. ``editor`` is the cell editor
    (text, check, choice, date); empty picks one from the type.
    """

    key: str
    heading: str = ""
    type: str = "text"
    format: Any = ""
    width: int = 0
    align: str = ""
    editable: bool = True
    editor: str = ""
    choices: tuple[str, ...] = ()
    sortable: bool = True
    required: bool = False
    minimum: str = ""
    maximum: str = ""
    pattern: str = ""
    message: str = ""
    formula: Any = ""

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not self.key:
            raise ValueError("A column needs a key")
        if self.formula:
            if not (isinstance(self.formula, str) or callable(self.formula)):
                raise ValueError(f"Column {self.key!r}: the formula must be text or a function")
            if isinstance(self.formula, str):
                compile_formula(self.formula, self.key)
            self.editable = False  # a calculated value cannot be typed over
        if self.type not in TYPES:
            raise ValueError(f"Column {self.key!r}: type must be one of {', '.join(TYPES)}, not {self.type!r}")
        if self.editor not in EDITORS:
            raise ValueError(f"Column {self.key!r}: editor must be one of {', '.join(e or 'empty' for e in EDITORS)}")
        if self.align not in ALIGNS:
            raise ValueError(f"Column {self.key!r}: align must be left, center or right")
        for name in ("heading", "pattern", "message"):
            if not isinstance(getattr(self, name), str):
                raise ValueError(f"Column {self.key!r}: {name} must be text")
        if not (isinstance(self.format, str) or callable(self.format)):
            raise ValueError(f"Column {self.key!r}: format must be text or a function")
        if not isinstance(self.width, int) or isinstance(self.width, bool) or self.width < 0:
            raise ValueError(f"Column {self.key!r}: width must be a whole number, 0 or more")
        if not self.heading:
            self.heading = self.key
        self.choices = tuple(str(item) for item in self.choices)
        if isinstance(self.format, str) and self.type in {"int", "float"} and self.format:
            self._check_format()
        self._check_limits()
        if self.pattern:
            try:
                re.compile(self.pattern)
            except re.error as error:
                raise ValueError(f"Column {self.key!r}: the pattern is not a regular expression: {error}") from None

    def _check_limits(self) -> None:
        """A minimum or maximum typed as text must read as a number or a date of the column's type."""
        for label, limit in (("minimum", self.minimum), ("maximum", self.maximum)):
            if not isinstance(limit, str) or not limit.strip():
                continue
            try:
                if self.type in {"int", "float"}:
                    validate.parse_bound(limit)
                elif self.type in DEFAULT_FORMATS:
                    self.parse(limit)
            except ValueError:
                raise ValueError(f"Column {self.key!r}: the {label} {limit!r} does not suit a {self.type} column") from None

    def _check_format(self) -> None:
        sample = 1 if self.type == "int" else 1.5
        try:
            self.format.format(sample) if "{" in self.format else format(sample, self.format)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, MemoryError, OverflowError):
            raise ValueError(f"Column {self.key!r}: {self.format!r} is not a format for a number") from None

    @staticmethod
    def of(spec: Any) -> Column:
        """A Column from a Column, a key, or a dict of Column fields."""
        if isinstance(spec, Column):
            return spec
        if isinstance(spec, str):
            return Column(spec)
        if isinstance(spec, dict):
            known = {name for name in Column.__dataclass_fields__}
            unknown = sorted(set(spec) - known)
            if unknown:
                raise ValueError(f"A column has no {', '.join(unknown)}")
            spec = dict(spec)
            if spec.get("choices") is None:
                spec.pop("choices", None)
            if isinstance(spec.get("choices"), str):  # a designed column lists them as "a, b, c"
                spec["choices"] = tuple(part.strip() for part in spec["choices"].split(",") if part.strip())
            return Column(**spec)
        raise TypeError(f"A column is a Column, a key or a dict, not {type(spec).__name__}")

    @property
    def anchor(self) -> str:
        """Tk anchor for the column: numbers to the right, a check box in the middle."""
        align = self.align or ("right" if self.type in {"int", "float"} else "center" if self.type == "bool" else "left")
        return {"left": "w", "center": "center", "right": "e"}[align]

    @property
    def editor_kind(self) -> str:
        if self.editor:
            return self.editor
        if self.choices:
            return "choice"
        return {"bool": "check", "date": "date", "datetime": "date"}.get(self.type, "text")

    def display(self, value: Any) -> str:
        """The text of a value."""
        if value is None:
            return ""
        spec = self.format
        if callable(spec):
            return str(spec(value))
        if self.type == "bool":
            if isinstance(spec, str) and ";" in spec:
                yes, _, no = spec.partition(";")
                return yes if value else no
            return CHECKED if value else UNCHECKED
        if self.type in DEFAULT_FORMATS and isinstance(value, datetime.date | datetime.time):
            pattern = spec or DEFAULT_FORMATS[self.type]
            return value.strftime(pattern)
        if isinstance(spec, str) and spec:
            try:
                return spec.format(value) if "{" in spec else format(value, spec)
            except (ValueError, TypeError, KeyError, IndexError, AttributeError, MemoryError, OverflowError):
                return str(value)  # a format that does not suit this value shows the value as it is
        return str(value)

    def parse(self, text: str) -> Any:
        """The typed value of text a person typed; ``ValueError`` with a message to show when it is wrong.

        A comma in a number only separates thousands: ``1,234.5`` is read, ``3,50`` is refused."""
        text = text.strip() if self.type != "text" else text
        if self.type == "text":
            return text
        if self.type == "bool":
            lowered = text.casefold()
            if lowered in TRUE_WORDS:
                return True
            if lowered in FALSE_WORDS:
                return False
            raise ValueError("Enter yes or no.")
        if not text:
            return None
        if self.type == "int":
            try:
                return int(_ungroup(text).replace("_", ""))
            except ValueError:
                raise ValueError("Enter a whole number.") from None
        if self.type == "float":
            try:
                return float(_ungroup(text))
            except ValueError:
                raise ValueError("Enter a number.") from None
        pattern = self.format if isinstance(self.format, str) and self.format else DEFAULT_FORMATS[self.type]
        for candidate in (pattern, DEFAULT_FORMATS[self.type], "%Y-%m-%d %H:%M:%S", "%H:%M:%S"):
            try:
                moment = datetime.datetime.strptime(text, candidate)
            except ValueError:
                continue
            return {"date": moment.date(), "time": moment.time(), "datetime": moment}[self.type]
        raise ValueError(f"Enter a {self.type} like {self.display(_SAMPLES[self.type])}.")

    def coerce(self, value: Any) -> Any:
        """A value from a project file or a program: text in a typed column is read, anything else kept."""
        if isinstance(value, str) and self.type != "text":
            return self.parse(value)
        if self.type == "date" and isinstance(value, datetime.datetime):
            return value.date()
        return value

    def check(self, value: Any) -> str:
        """"" when ``value`` is acceptable for this column, else the message to show (the rules of batch 6)."""
        shown = self.display(value) if value is not None else ""
        if self.required and validate.is_blank(value if self.type != "text" else shown):
            return self.message or validate.REQUIRED_MESSAGE
        if value is None or shown == "":
            return ""
        if self.pattern and not re.search(self.pattern, shown):
            return self.message or validate.PATTERN_MESSAGE
        if self.minimum != "" or self.maximum != "":
            if self.type in {"int", "float"}:
                try:
                    return validate.check_range(
                        value, validate.parse_bound(self.minimum), validate.parse_bound(self.maximum), self.message
                    )
                except (ValueError, decimal.InvalidOperation):  # a limit that is not a number, or a NaN value
                    return self.message or validate.NOT_A_NUMBER_MESSAGE
            if self.type in DEFAULT_FORMATS:
                if self.type == "date" and isinstance(value, datetime.datetime):
                    value = value.date()
                for limit, low in ((self.minimum, True), (self.maximum, False)):
                    if limit == "":
                        continue
                    try:
                        bound = self.parse(limit) if isinstance(limit, str) else limit
                        if bound is not None and (value < bound if low else value > bound):
                            return self.message or (
                                f"Must be on or after {self.display(bound)}." if low
                                else f"Must be on or before {self.display(bound)}."
                            )
                    except (ValueError, TypeError):  # a limit that is no date, or a date against a datetime
                        return self.message or f"Enter a {self.type} like {self.display(_SAMPLES[self.type])}."
        return ""

    def sort_key(self, value: Any) -> Any:
        """A key that orders values of this column and never fails: numbers by size, then datetimes, dates,
        times, then text without case. Values of different kinds never meet in one comparison."""
        if value is None:
            return (9, 0)
        if isinstance(value, bool | int | float | decimal.Decimal):
            return _number_key(value)
        if self.type in {"int", "float", "bool"}:
            try:
                return _number_key(float(value))
            except (TypeError, ValueError, OverflowError):
                return (5, str(value).casefold())
        if isinstance(value, str):
            return (5, value.casefold())
        if isinstance(value, datetime.datetime):
            return (1, value) if value.tzinfo is None else (2, value.timestamp())
        if isinstance(value, datetime.date):
            return (3, value)
        if isinstance(value, datetime.time) and value.tzinfo is None:
            return (4, value)
        return (5, str(value).casefold())


def _number_key(number: Any) -> tuple[int, Any]:
    try:
        if number != number:  # NaN equals nothing, so it would break the order of the rest
            return (6, 0)
    except decimal.InvalidOperation:
        return (6, 0)
    return (0, number)


_SAMPLES = {"date": datetime.date(2030, 12, 31), "time": datetime.time(13, 45), "datetime": datetime.datetime(2030, 12, 31, 13, 45)}


# -- changes and the model interface ------------------------------------------------------------------------


@dataclass(frozen=True)
class Change:
    """What happened to a model: ``insert`` or ``remove`` of ``count`` rows at ``index``, an ``update`` of
    the row at ``index`` (``keys`` says which columns, None means any), or a ``reset`` (everything)."""

    kind: str
    index: int = 0
    count: int = 0
    keys: tuple[str, ...] | None = None


class Record:
    """One row as a read-only mapping and as attributes, with typed values: what a filter function receives."""

    __slots__ = ("_model", "_index")

    def __init__(self, model: Model, index: int) -> None:
        self._model = model
        self._index = index

    def __getitem__(self, key: str) -> Any:
        if key not in self._model.keys:
            raise KeyError(key)
        return self._model.value(self._index, key)

    def get(self, key: str, default: Any = None) -> Any:
        return self[key] if key in self._model.keys else default

    def __getattr__(self, key: str) -> Any:
        try:
            return self[key]
        except KeyError:
            raise AttributeError(key) from None

    @property
    def index(self) -> int:
        return self._index


class Model:
    """What a view needs from the thing it shows. Subclass it for a database or a computed table.

    Required: ``columns``, ``count()``, ``value(index, key)``. ``subscribe`` and ``notify`` come with this
    class. ``order(sort, texts, predicate)`` returns the source indexes of the rows to show, in order;
    the default reads every row, a database model overrides it to ask the database. It is asked for one column at a
    time; ``order_many`` is the same for several and works on top of any ``order``. ``values(key)`` may be
    overridden to read a whole column at once.
    """

    columns: list[Column]

    def __init__(self) -> None:
        self._subscribers: list[Callback] = []
        self.columns = []

    @property
    def keys(self) -> list[str]:
        return [column.key for column in self.columns]

    def column(self, key: str) -> Column:
        for column in self.columns:
            if column.key == key:
                return column
        raise KeyError(f"There is no column {key!r}: the columns are {', '.join(self.keys)}")

    def count(self) -> int:
        raise NotImplementedError

    def __len__(self) -> int:
        return self.count()

    def value(self, index: int, key: str) -> Any:
        raise NotImplementedError

    def text(self, index: int, key: str) -> str:
        return self.column(key).display(self.value(index, key))

    def row(self, index: int) -> Any:
        """The row as the program knows it (a dict, an object or a tuple), when the model has one."""
        return {key: self.value(index, key) for key in self.keys}

    def record(self, index: int) -> Record:
        return Record(self, index)

    def set_value(self, index: int, key: str, value: Any) -> None:
        raise TypeError(f"{type(self).__name__} is read only")

    @property
    def editable(self) -> bool:
        return type(self).set_value is not Model.set_value

    def values(self, key: str) -> list[Any]:
        return [self.value(index, key) for index in range(self.count())]

    def record_dict(self, index: int) -> dict[str, Any]:
        """The row as ``{column: typed value}`` (calculated columns included)."""
        return {key: self.value(index, key) for key in self.keys}

    def order(
        self,
        sort: tuple[str, bool] | None,
        texts: dict[str, str],
        predicate: Callable[[Record], bool] | None,
    ) -> list[int] | range:
        """Source indexes of the rows that pass the filters, sorted by ``sort`` (key, descending).

        Ties keep their source order, also when descending. Blank values come last either way."""
        indexes = _kept(self, texts, predicate)
        return indexes if sort is None else _sorted_by(self, indexes, *sort)

    def order_many(
        self,
        sorts: Sequence[tuple[str, bool]],
        texts: dict[str, str],
        predicate: Callable[[Record], bool] | None,
    ) -> list[int] | range:
        """``order`` for several columns, the first one first. A view calls it only when more than one column sorts.

        A model that has its own ``order`` is asked there for the first column, and rows with equal values in it are
        then sorted by the others here. A database model can override this to ask for all columns at once."""
        if len(sorts) < 2:
            return self.order(sorts[0] if sorts else None, texts, predicate)
        if getattr(self.order, "__func__", None) is Model.order:
            indexes = _kept(self, texts, predicate)
            for key, descending in reversed(sorts):  # each pass keeps the order of the one before it within equal values
                indexes = _sorted_by(self, indexes, key, descending)
            return indexes
        first = list(self.order(sorts[0], texts, predicate))
        runs = _runs_of_equals(self, first, sorts[0][0])
        indexes = sorted(first)
        for key, descending in reversed(sorts[1:]):
            indexes = _sorted_by(self, indexes, key, descending)
        indexes.sort(key=runs.__getitem__)
        return indexes

    def subscribe(self, callback: Callback) -> Callable[[], None]:
        """Call ``callback(change)`` after every change; returns the function that stops it."""
        self._subscribers.append(callback)

        def unsubscribe() -> None:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

        return unsubscribe

    def notify(self, change: Change) -> None:
        """Tell every subscriber. One that raises does not stop the others; each error is reported
        afterwards through the application's error path."""
        errors: list[Exception] = []
        for callback in list(self._subscribers):
            try:
                callback(change)
            except Exception as error:  # noqa: BLE001 - reported below, after the others heard it
                errors.append(error)
        for error in errors:
            report_error(error)


def _kept(model: Model, texts: dict[str, str], predicate: Callable[[Record], bool] | None) -> list[int] | range:
    """The rows of a model that pass the filters, in its own order."""
    indexes: list[int] | range = range(model.count())
    columns = [(model.column(key), needle.casefold(), model.values(key)) for key, needle in texts.items() if needle]
    if columns:
        indexes = [
            i for i in indexes
            if all(needle in column.display(values[i]).casefold() for column, needle, values in columns)
        ]
    if predicate is not None:
        indexes = [i for i in indexes if predicate(Record(model, i))]
    return indexes


def _sorted_by(model: Model, indexes: Iterable[int], key: str, descending: bool) -> list[int]:
    """These rows sorted by one column. Ties keep the order they have, blank values come last."""
    column = model.column(key)
    values = model.values(key)
    present = [i for i in indexes if values[i] is not None]
    blanks = [i for i in indexes if values[i] is None]
    keys = {i: column.sort_key(values[i]) for i in present}
    present.sort(key=keys.__getitem__, reverse=descending)  # reverse keeps ties in the order they had
    return present + blanks


def _runs_of_equals(model: Model, order: list[int], key: str) -> dict[int, int]:
    """For each row of a sorted order the number of its run: neighbours whose values sort as equal share one."""
    column, values = model.column(key), model.values(key)
    runs: dict[int, int] = {}
    number, last = 0, None
    for i in order:
        mine = None if values[i] is None else column.sort_key(values[i])
        if mine != last:
            number, last = number + 1, mine
        runs[i] = number
    return runs


# -- the table model -----------------------------------------------------------------------------------------


def _read(row: Any, key: str, position: int) -> Any:
    if isinstance(row, dict):
        return row.get(key)
    if isinstance(row, list | tuple):
        return row[position] if position < len(row) else None
    return getattr(row, key, None)


def _columns_from(rows: Sequence[Any]) -> list[Column]:
    if not rows:
        return []
    first = rows[0]
    if isinstance(first, dict):
        return [Column(str(key)) for key in first]
    if isinstance(first, list | tuple):
        return [Column(f"c{n}") for n in range(len(first))]
    if hasattr(first, "__dataclass_fields__"):
        return [Column(name) for name in first.__dataclass_fields__]
    return [Column("value")]


class TableModel(Model):
    """Rows and columns held in memory. ``rows`` may be dicts, objects, tuples or lists, or plain values
    for a one column list. ``coerce=True`` reads text cells of typed columns (what a designed table holds)."""

    def __init__(
        self,
        columns: Iterable[Any] = (),
        rows: Iterable[Any] = (),
        *,
        coerce: bool = False,
    ) -> None:
        super().__init__()
        items = list(rows)
        self.columns = [Column.of(spec) for spec in columns] or _columns_from(items)
        seen: set[str] = set()
        for column in self.columns:
            if column.key in seen:
                raise ValueError(f"The column {column.key!r} appears twice")
            seen.add(column.key)
        self._index_columns()
        self._rows: list[Any] = [self._row_from(item, coerce) for item in items]
        self._batch = 0
        self._pending = False

    def _index_columns(self) -> None:
        """Where each stored column sits in a tuple row, and which columns are calculated.

        A calculated column (``Column.formula``) is not part of a row: its value is worked out from the
        other columns whenever it is read, so it is always current and is never stored."""
        stored = [column for column in self.columns if not column.formula]
        self._position = {column.key: n for n, column in enumerate(stored)}
        self._formulas: dict[str, Any] = {}
        for column in self.columns:
            if column.formula:
                self._formulas[column.key] = (
                    column.formula if callable(column.formula) else compile_formula(column.formula, column.key)
                )
        known = {column.key for column in self.columns}
        for key, formula in self._formulas.items():
            if isinstance(formula, Formula):
                for name in sorted(formula.names - known):
                    raise ValueError(f"Column {key!r}: the formula uses {name!r}, which is not a column ({', '.join(sorted(known))})")
        for key in self._formulas:  # a calculated column that needs itself, however far round, has no value
            seen: set[str] = set()
            stack = [key]
            while stack:
                current = stack.pop()
                formula = self._formulas.get(current)
                for name in formula.names if isinstance(formula, Formula) else ():
                    if name == key:
                        raise ValueError(f"Column {key!r}: the formula needs its own value")
                    if name in self._formulas and name not in seen:
                        seen.add(name)
                        stack.append(name)

    def _calculate(self, index: int, key: str) -> Any:
        formula = self._formulas[key]
        try:
            if isinstance(formula, Formula):
                return formula({name: self.value(index, name) for name in formula.names})
            return formula(Record(self, index))
        except Exception:  # noqa: BLE001 - a row the formula cannot work out (blank, divide by zero) has no value
            return None

    def _with_dependents(self, keys: tuple[str, ...]) -> tuple[str, ...]:
        """``keys`` and every calculated column that reads one of them (a function reads any)."""
        if not self._formulas:
            return keys
        found = list(keys)
        grew = True
        while grew:
            grew = False
            for key, formula in self._formulas.items():
                if key not in found and (not isinstance(formula, Formula) or formula.names & set(found)):
                    found.append(key)
                    grew = True
        return tuple(found)

    @classmethod
    def of(cls, source: Any) -> Model:
        """``source`` itself when it is a model, otherwise a one column model of its items."""
        if isinstance(source, Model):
            return source
        return cls(rows=list(source))

    def _row_from(self, item: Any, coerce: bool) -> Any:
        if not self.columns:
            return item
        if isinstance(item, dict) and coerce:
            return {
                column.key: column.coerce(item[column.key]) if column.key in item else None for column in self.columns
            }
        if not isinstance(item, dict | list | tuple) and len(self.columns) == 1 and not hasattr(item, self.columns[0].key):
            return {self.columns[0].key: item}  # a plain value in a one column list
        return item

    # -- reading
    @property
    def rows(self) -> list[Any]:
        """The rows as the program gave them. Change them through the model so views are told."""
        return self._rows

    def count(self) -> int:
        return len(self._rows)

    def row(self, index: int) -> Any:
        return self._rows[index]

    def value(self, index: int, key: str) -> Any:
        if key in self._formulas:
            return self._calculate(index, key)
        return _read(self._rows[index], key, self._position[key])

    def values(self, key: str) -> list[Any]:
        if key in self._formulas:
            return [self._calculate(index, key) for index in range(len(self._rows))]
        position = self._position[key]
        return [_read(row, key, position) for row in self._rows]

    def __iter__(self) -> Iterator[Any]:
        return iter(self._rows)

    # -- changing
    def _emit(self, change: Change) -> None:
        if self._batch:
            self._pending = True
        else:
            self.notify(change)

    def batch(self) -> _Batch:
        """``with model.batch():`` groups many changes into one ``reset``."""
        return _Batch(self)

    def _index(self, index: int, upper: int) -> int:
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index <= upper:
            raise IndexError(f"Row {index!r} is not in 0 to {upper}")
        return index

    def insert(self, index: int, row: Any) -> None:
        self.insert_rows(index, [row])

    def append(self, row: Any) -> None:
        self.insert_rows(len(self._rows), [row])

    def extend(self, rows: Iterable[Any]) -> None:
        self.insert_rows(len(self._rows), rows)

    def insert_rows(self, index: int, rows: Iterable[Any]) -> None:
        index = self._index(index, len(self._rows))
        items = list(rows)
        if not self.columns and items:  # the first rows of a model made without any: they say what the columns are
            self._rows[index:index] = items
            self.columns = _columns_from(items)
            self._index_columns()
            self._rows = [self._row_from(row, False) for row in self._rows]
            self._emit(Change("reset"))
            return
        made = [self._row_from(item, False) for item in items]
        if made:
            self._rows[index:index] = made
            self._emit(Change("insert", index, len(made)))

    def remove(self, index: int, count: int = 1) -> None:
        self._index(index, len(self._rows) - 1)
        count = max(0, min(count, len(self._rows) - index))
        if count:
            del self._rows[index:index + count]
            self._emit(Change("remove", index, count))

    def update(self, index: int, row: Any = None, **fields: Any) -> None:
        """Replace the row, or set some of its columns (``update(3, price=4.5)``)."""
        self._index(index, len(self._rows) - 1)
        if row is not None:
            self._rows[index] = self._row_from(row, False)
            self._emit(Change("update", index, 1))
            return
        self.set_fields(index, fields)

    def set_fields(self, index: int, fields: Mapping[str, Any]) -> None:
        """Set some columns of a row. Unlike ``update`` it takes any column name, ``index`` and ``row`` included."""
        self._index(index, len(self._rows) - 1)
        for key, value in fields.items():
            self._store(index, key, value)
        self._emit(Change("update", index, 1, self._with_dependents(tuple(fields))))

    def set_value(self, index: int, key: str, value: Any) -> None:
        self._index(index, len(self._rows) - 1)
        self._store(index, key, value)
        self._emit(Change("update", index, 1, self._with_dependents((key,))))

    def _store(self, index: int, key: str, value: Any) -> None:
        if key in self._formulas:
            raise EditRefused(f"{self.column(key).heading} is calculated and cannot be edited.")
        if key not in self._position:
            raise KeyError(f"There is no column {key!r}: the columns are {', '.join(self.keys)}")
        row = self._rows[index]
        if isinstance(row, dict):
            row[key] = value
        elif isinstance(row, list):
            position = self._position[key]
            row.extend([None] * (position + 1 - len(row)))
            row[position] = value
        elif isinstance(row, tuple):
            position = self._position[key]
            cells = list(row) + [None] * (position + 1 - len(row))
            cells[position] = value
            self._rows[index] = tuple(cells)
        else:
            setattr(row, key, value)

    def reset(self, rows: Iterable[Any] = ()) -> None:
        """Replace every row."""
        items = list(rows)
        if not self.columns and items:
            self.columns = _columns_from(items)
            self._index_columns()
        self._rows = [self._row_from(item, False) for item in items]
        self._emit(Change("reset"))

    def move(self, source: int, target: int) -> None:
        """Move one row; views see a remove and an insert."""
        self._index(source, len(self._rows) - 1)
        self._index(target, len(self._rows) - 1)
        if source != target:
            row = self._rows.pop(source)
            self._emit(Change("remove", source, 1))
            self._rows.insert(target, row)
            self._emit(Change("insert", target, 1))


class _Batch:
    def __init__(self, model: TableModel) -> None:
        self._model = model

    def __enter__(self) -> TableModel:
        self._model._batch += 1
        return self._model

    def __exit__(self, *_exc: object) -> None:
        model = self._model
        model._batch -= 1
        if not model._batch and model._pending:
            model._pending = False
            model.notify(Change("reset"))


# -- a sorted, filtered view of a model -------------------------------------------------------------------------


class _Token:
    """Orders source rows for ``bisect``: blanks last, ties by source index, either direction."""

    __slots__ = ("blank", "key", "index", "descending")

    def __init__(self, blank: bool, key: Any, index: int, descending: bool) -> None:
        self.blank, self.key, self.index, self.descending = blank, key, index, descending

    def __lt__(self, other: _Token) -> bool:
        if self.blank != other.blank:
            return other.blank
        if not self.blank and self.key != other.key:
            return (self.key > other.key) if self.descending else (self.key < other.key)
        return self.index < other.index


class _Tokens:
    """Orders source rows for ``bisect`` by several columns: by each group in turn, then by each sort."""

    __slots__ = ("parts",)

    def __init__(self, parts: list[_Token]) -> None:
        self.parts = parts  # the last one holds the source index, which settles a tie

    def __lt__(self, other: _Tokens) -> bool:
        for mine, its in zip(self.parts, other.parts):
            if mine < its:
                return True
            if its < mine:
                return False
        return False


def group_key(column: Column, value: Any) -> Any:
    """What the values of one group have in common: they sort as equal, so text is compared without regard to case.
    None and an empty text are both blank, which is None here."""
    return None if value is None or value == "" else column.sort_key(value)


def group_keys_of(column: Column, values: Iterable[Any]) -> list[Any]:
    """``group_key`` of every value. A column that is grouped has few different values: each is worked out once."""
    known: dict[Any, Any] = {}
    found = []
    for value in values:
        try:
            shared = known[value]
        except KeyError:
            shared = known[value] = group_key(column, value)
        except TypeError:  # a list or another value that cannot be looked up
            shared = group_key(column, value)
        found.append(shared)
    return found


class ModelView(Model):
    """A model seen through a sort and filters. It reads from ``source`` and tells its own subscribers
    what changed in terms of its own rows, so a grid on a sorted view moves only the rows that moved."""

    def __init__(self, source: Model | Iterable[Any]) -> None:
        super().__init__()
        self.source = TableModel.of(source)
        self._sorts: tuple[tuple[str, bool], ...] = ()  # the columns that sort, the first one first
        self.group_keys: tuple[str, ...] = ()  # the columns whose equal values are kept together, before the sort
        self._texts: dict[str, str] = {}
        self._predicate: Callable[[Record], bool] | None = None
        self._predicate_failed = False
        self.moving = False  # the remove and the insert being told are one row that changes place
        self._order: list[int] | range = range(self.source.count())
        self._unsubscribe = self.source.subscribe(self._source_changed)

    def close(self) -> None:
        self._unsubscribe()

    @property
    def columns(self) -> list[Column]:  # type: ignore[override]
        return self.source.columns

    @columns.setter
    def columns(self, _value: list[Column]) -> None:
        pass  # a view shows its source's columns

    @property
    def identity(self) -> bool:
        return not self._sorts and not self.group_keys and not self._texts and self._predicate is None

    @property
    def _sorted(self) -> bool:
        """Whether the rows are in another order than in the source."""
        return bool(self._sorts or self.group_keys)

    # -- the read interface
    def count(self) -> int:
        return len(self._order)

    def source_index(self, index: int) -> int:
        return self._order[index]

    def view_index(self, source_index: int) -> int | None:
        """Where a source row is shown, or None when a filter hides it."""
        if isinstance(self._order, range):
            return source_index if 0 <= source_index < len(self._order) else None
        if not self._sorted:
            position = bisect.bisect_left(self._order, source_index)
            return position if position < len(self._order) and self._order[position] == source_index else None
        try:
            return self._order.index(source_index)
        except ValueError:
            return None

    def view_indexes(self, source_indexes: Iterable[int]) -> dict[int, int]:
        """Where each of the source rows is shown (the ones a filter hides are left out). One pass over the
        view however many rows are asked for, where ``view_index`` once per row would be quadratic."""
        wanted = set(source_indexes)
        if len(wanted) <= 4 or isinstance(self._order, range):
            found = {i: self.view_index(i) for i in wanted}
            return {i: shown for i, shown in found.items() if shown is not None}
        return {i: position for position, i in enumerate(self._order) if i in wanted}

    def value(self, index: int, key: str) -> Any:
        return self.source.value(self._order[index], key)

    def text(self, index: int, key: str) -> str:
        return self.source.text(self._order[index], key)

    def row(self, index: int) -> Any:
        return self.source.row(self._order[index])

    def column(self, key: str) -> Column:
        return self.source.column(key)

    def values(self, key: str) -> list[Any]:
        everything = self.source.values(key)
        return [everything[i] for i in self._order]

    def set_value(self, index: int, key: str, value: Any) -> None:
        self.source.set_value(self._order[index], key, value)

    @property
    def editable(self) -> bool:
        return self.source.editable

    # -- sorting and filtering
    @property
    def sort_state(self) -> tuple[str, bool] | None:
        """The first column that sorts and whether it is descending, or None. ``sort_columns`` has all of them."""
        return self._sorts[0] if self._sorts else None

    @sort_state.setter
    def sort_state(self, state: tuple[str, bool] | None) -> None:
        self._sorts = () if state is None else (state,)

    @property
    def sort_columns(self) -> list[tuple[str, bool]]:
        """Every column that sorts as ``(key, descending)``, the first one first. Rows that are equal in one column are
        ordered by the next, and rows equal in all keep their source order. Set a list to sort by it, an empty one for
        the source order. ValueError for a column that is unknown, cannot be sorted or is named twice."""
        return list(self._sorts)

    @sort_columns.setter
    def sort_columns(self, wanted: Iterable[tuple[str, bool]]) -> None:
        if not isinstance(wanted, Iterable):
            raise ValueError(f"sort_columns must be a list of (column, descending), not {wanted!r}")
        found: list[tuple[str, bool]] = []
        for item in wanted:
            if not (isinstance(item, tuple | list) and len(item) == 2 and isinstance(item[0], str) and isinstance(item[1], bool)):
                raise ValueError(f"sort_columns must hold pairs of a column and True (descending) or False, not {item!r}")
            key, descending = item
            if key not in self.source.keys:
                raise ValueError(f"sort_columns names {key!r}, which is not a column ({', '.join(self.source.keys)})")
            if not self.source.column(key).sortable:
                raise ValueError(f"sort_columns names {key!r}, which cannot be sorted")
            if any(key == other for other, _descending in found):
                raise ValueError(f"sort_columns names {key!r} twice")
            found.append((key, descending))
        self._sorts = tuple(found)
        self._rebuild()

    def sort(self, key: str | None, descending: bool = False) -> None:
        """Sort by a column (None: source order). Equal rows keep their source order."""
        if key is not None:
            column = self.source.column(key)
            if not column.sortable:
                raise ValueError(f"The column {key!r} cannot be sorted")
        self.sort_state = None if key is None else (key, bool(descending))
        self._rebuild()

    def cycle_sort(self, key: str, add: bool = False) -> tuple[str, bool] | None:
        """What a click on a heading does: ascending, then descending, then the source order. ``add`` is a click with
        Shift: the other columns go on sorting, and this one is added after them, then reversed, then removed."""
        if add:
            sorts = dict(self._sorts)  # setting a key again keeps its place
            if sorts.get(key) is True:
                del sorts[key]
            else:
                sorts[key] = key in sorts
            self.sort_columns = list(sorts.items())
        elif self.sort_state is None or self.sort_state[0] != key:
            self.sort(key, False)
        elif not self.sort_state[1]:
            self.sort(key, True)
        else:
            self.sort(None)
        return self.sort_state

    def group(self, keys: Iterable[str]) -> None:
        """Keep the rows with equal values in these columns together, the first column first. The groups are in
        ascending order, or in the order of a sort on that column; blank values come last. Inside a
        group the sort applies. No keys: no groups."""
        wanted = tuple(keys)
        for key in wanted:
            self.source.column(key)
        if len(set(wanted)) != len(wanted):
            raise ValueError(f"keys names a column twice: {', '.join(wanted)}")
        self.group_keys = wanted
        self._rebuild()

    def set_text_filter(self, key: str, text: str) -> None:
        """Keep the rows whose column shows ``text`` (case blind); an empty text removes the filter."""
        self.source.column(key)
        if text:
            self._texts[key] = text
        else:
            self._texts.pop(key, None)
        self._rebuild()

    def set_text_filters(self, texts: dict[str, str]) -> None:
        """Replace every column text filter at once (empty texts are dropped); one rebuild."""
        for key in texts:
            self.source.column(key)
        self._texts = {key: text for key, text in texts.items() if text}
        self._rebuild()

    def set_filter(self, predicate: Callable[[Record], bool] | None) -> None:
        """Keep the rows for which ``predicate(record)`` is true; None removes it. A predicate that
        raises is refused: the previous filter stays and the error is reported."""
        previous = self._predicate
        self._predicate = predicate
        try:
            order = self._compute()
        except Exception as error:  # noqa: BLE001 - reported; a bad column name is the caller's own error
            if predicate is None:
                raise
            self._predicate = previous
            report_error(error)
            self._rebuild()
            return
        self._order = order
        self.notify(Change("reset"))

    def clear_filters(self) -> None:
        self._texts.clear()
        self._predicate = None
        self._rebuild()

    @property
    def text_filters(self) -> dict[str, str]:
        return dict(self._texts)

    def _compute(self) -> list[int] | range:
        if len(self._sorts) > 1:
            order = self.source.order_many(self._sorts, dict(self._texts), self._predicate)
        else:
            order = self.source.order(self.sort_state, dict(self._texts), self._predicate)
        if not self.group_keys:
            return order
        order = list(order)
        for key in reversed(self.group_keys):  # each pass keeps the order of the one before it within equal values
            column, values = self.source.column(key), self.source.values(key)
            keys = group_keys_of(column, values)
            present = [i for i in order if keys[i] is not None]
            present.sort(key=keys.__getitem__, reverse=self._group_descends(key))
            order = present + [i for i in order if keys[i] is None]
        return order

    def _group_descends(self, key: str) -> bool:
        return (key, True) in self._sorts

    def _rebuild(self) -> None:
        known = set(self.source.keys)  # after a reset, a sort or filter on a column that went, or a sort it no longer allows, is over
        self._sorts = tuple(each for each in self._sorts if each[0] in known and self.source.column(each[0]).sortable)
        self.group_keys = tuple(key for key in self.group_keys if key in known)
        self._texts = {key: text for key, text in self._texts.items() if key in known}
        try:
            order = self._compute()
        except Exception as error:  # noqa: BLE001 - a filter that fails on the data is dropped
            if self._predicate is None:
                raise
            self._predicate = None
            report_error(error)
            order = self._compute()
        self._order = order
        self.notify(Change("reset"))

    # -- following the source
    def _passes(self, source_index: int) -> bool:
        for key, needle in self._texts.items():
            if needle.casefold() not in self.source.text(source_index, key).casefold():
                return False
        if self._predicate is None:
            return True
        try:
            return bool(self._predicate(Record(self.source, source_index)))
        except Exception as error:  # noqa: BLE001 - drop the filter, show every row, report once
            self._predicate = None
            self._predicate_failed = True
            report_error(error)
            return True

    def _token(self, source_index: int) -> _Token | _Tokens:
        parts = []
        for name in self.group_keys:
            shared = group_key(self.source.column(name), self.source.value(source_index, name))
            parts.append(_Token(shared is None, shared, 0, self._group_descends(name)))
        for key, descending in self._sorts:
            value = self.source.value(source_index, key)
            parts.append(_Token(value is None, None if value is None else self.source.column(key).sort_key(value), 0, descending))
        if parts:
            parts[-1].index = source_index  # the last one settles a tie
        else:
            parts.append(_Token(True, None, source_index, False))
        return parts[0] if len(parts) == 1 else _Tokens(parts)

    def _source_changed(self, change: Change) -> None:
        if change.kind == "reset":
            self._rebuild()
            return
        if self.identity:
            self._order = range(self.source.count())
            self.notify(change)
            return
        order = list(self._order)
        if change.kind == "insert":
            self._insert(order, change)
        elif change.kind == "remove":
            self._remove(order, change)
        else:
            self._update(order, change)
        if self._predicate_failed:  # the filter was dropped part way: show the rows it hid
            self._predicate_failed = False
            self._rebuild()

    def _remove(self, order: list[int], change: Change) -> None:
        low, high = change.index, change.index + change.count
        positions = [p for p, i in enumerate(order) if low <= i < high]
        self._order = [i - change.count if i >= high else i for i in order if not low <= i < high]
        for start, length in reversed(_runs(positions)):
            self.notify(Change("remove", start, length))

    def _insert(self, order: list[int], change: Change) -> None:
        order = [i + change.count if i >= change.index else i for i in order]
        self._order = order
        for source_index in range(change.index, change.index + change.count):
            if not self._passes(source_index):
                continue
            if not self._sorted:
                position = bisect.bisect_left(order, source_index)
            else:
                position = bisect.bisect_left(order, self._token(source_index), key=self._token)
            order.insert(position, source_index)
            self.notify(Change("insert", position, 1))

    def _update(self, order: list[int], change: Change) -> None:
        source_index = change.index
        shown = self.view_index(source_index)
        passes = self._passes(source_index)
        moves = False
        ordering = {*self.group_keys, *(key for key, _descending in self._sorts)}
        if shown is not None and passes and ordering and (change.keys is None or not ordering.isdisjoint(change.keys)):
            rest = order[:shown] + order[shown + 1:]
            wanted = bisect.bisect_left(rest, self._token(source_index), key=self._token)
            moves = wanted != shown
        if shown is not None and passes and not moves:
            self.notify(Change("update", shown, 1, change.keys))
            return
        if shown is not None:
            order.pop(shown)
            self._order = order
            self.moving = passes
            self.notify(Change("remove", shown, 1))
        if passes:
            position = (
                bisect.bisect_left(order, source_index) if not self._sorted
                else bisect.bisect_left(order, self._token(source_index), key=self._token)
            )
            order.insert(position, source_index)
            self._order = order
            self.notify(Change("insert", position, 1))
            self.moving = False


def _runs(positions: list[int]) -> list[tuple[int, int]]:
    """(start, length) of each run of consecutive numbers in a sorted list."""
    runs: list[tuple[int, int]] = []
    for position in positions:
        if runs and runs[-1][0] + runs[-1][1] == position:
            runs[-1] = (runs[-1][0], runs[-1][1] + 1)
        else:
            runs.append((position, 1))
    return runs


# -- views that take a model -------------------------------------------------------------------------------------


class ModelClient:
    """A widget that shows a model. It follows ``model`` for as long as it lives; subclasses say what
    each kind of change does by defining ``_model_changed(change)``."""

    _model: Model | None = None
    _unsubscribe_model: Callable[[], None] | None = None

    @property
    def model(self) -> Model | None:
        return self._model

    @model.setter
    def model(self, source: Any) -> None:
        if self._unsubscribe_model is not None:
            self._unsubscribe_model()
            self._unsubscribe_model = None
        self._model = None if source is None else TableModel.of(source)
        if self._model is not None:
            self._unsubscribe_model = self._model.subscribe(self._on_model_change)
            host = self._model_host()
            if not getattr(self, "_destroy_hooked", False):
                self._destroy_hooked = True
                host.bind("<Destroy>", self._model_widget_destroyed, add="+")
        self._model_changed(Change("reset"))

    def _model_host(self) -> tk.Misc:
        return self  # type: ignore[return-value]

    def _model_widget_destroyed(self, event: tk.Event) -> None:
        if event.widget is self._model_host() and self._unsubscribe_model is not None:
            self._unsubscribe_model()
            self._unsubscribe_model = None

    def _on_model_change(self, change: Change) -> None:
        self._model_changed(change)

    def _model_changed(self, change: Change) -> None:
        raise NotImplementedError


class _Feed(ModelClient):
    """What ``feed_listbox`` and ``feed_combobox`` return: stop with ``detach()``."""

    def __init__(self, widget: tk.Misc, model: Any, column: str, apply: Callable[[_Feed, Change], None]) -> None:
        self.widget = widget
        self.column = column
        self._apply = apply
        self.model = model

    def _model_host(self) -> tk.Misc:
        return self.widget

    def _model_changed(self, change: Change) -> None:
        self._apply(self, change)

    def detach(self) -> None:
        if self._unsubscribe_model is not None:
            self._unsubscribe_model()
            self._unsubscribe_model = None


def first_key(model: Model, column: str = "") -> str:
    """The column a one column view shows: ``column``, else the first one; "" when a model has no columns yet
    (an empty list), which has no rows to show either."""
    if column:
        model.column(column)
        return column
    return model.columns[0].key if model.columns else ""


def feed_listbox(listbox: tk.Listbox, model: Any, column: str = "") -> _Feed:
    """Fill a Listbox with one column of ``model`` and keep it in step: inserted, removed and changed rows
    change only their lines, and the selection follows its rows."""
    def apply(feed: _Feed, change: Change) -> None:
        source: Model = feed.model  # type: ignore[assignment]
        key = first_key(source, feed.column)
        if change.kind == "reset":
            listbox.delete(0, tk.END)
            for index in range(source.count()):
                listbox.insert(tk.END, source.text(index, key))
        elif change.kind == "insert":
            for offset in range(change.count):
                listbox.insert(change.index + offset, source.text(change.index + offset, key))
        elif change.kind == "remove":
            listbox.delete(change.index, change.index + change.count - 1)
        elif change.keys is None or key in change.keys:
            selected = listbox.selection_includes(change.index)
            listbox.delete(change.index)
            listbox.insert(change.index, source.text(change.index, key))
            if selected:
                listbox.selection_set(change.index)

    return _Feed(listbox, model, column, apply)


def feed_combobox(combobox: Any, model: Any, column: str = "") -> _Feed:
    """Make a Combobox's drop-down list one column of ``model``. The text in the box stays."""
    def apply(feed: _Feed, _change: Change) -> None:
        source: Model = feed.model  # type: ignore[assignment]
        key = first_key(source, feed.column)
        combobox.configure(values=[source.text(index, key) for index in range(source.count())])

    return _Feed(combobox, model, column, apply)


def design_model(columns: Iterable[dict[str, Any]], rows: Iterable[dict[str, Any]]) -> TableModel:
    """The model a designer-made component describes: typed columns and rows of text."""
    return TableModel(columns, rows, coerce=True)


__all__ = [
    "AGGREGATES", "Change", "Column", "EditRefused", "Formula", "Model", "ModelClient", "ModelView", "Record", "TableModel",
    "compile_formula", "design_model", "summarize",
    "feed_combobox", "feed_listbox", "first_key",
]
