"""The calculation of a pivot table, without a window. Standard library only.

    data = pivot_data.Data([{"city": "Oslo", "year": 2030, "total": 12.5}, ...])      # or a model.Model
    found = data.pivot(rows=["city"], columns=["year"], values=[pivot_data.Value("total", "sum")])
    oslo = found.rows.children[0]
    found.value(oslo, found.columns, 0)       # the total of Oslo over all years
    found.source(oslo, found.columns)         # the numbers of the rows of the data behind it

``Data`` reads the rows once and keeps what it has worked out about a field, so another arrangement of the same data is
quick. A ``Pivot`` has two trees, ``rows`` and ``columns``, whose roots stand for everything. The rows of the data are
sorted into the cells where the leaves meet, and every subtotal and grand total is worked out from the rows behind it,
never from other results: an average of a group is the average of its rows.

Blank values (None, empty text, NaN) group under ``(blank)`` and are not counted. Text is grouped without regard to
case, like the grid. ``sum`` and ``avg`` use numbers only; a cell with none is empty, not zero.
"""

from __future__ import annotations

import copy
import datetime
import decimal
import math
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from . import model as models

FUNCTIONS = ("sum", "count", "avg", "min", "max", "distinct")
FUNCTION_NAMES = {"sum": "Sum", "count": "Count", "avg": "Average", "min": "Min", "max": "Max", "distinct": "Distinct count"}
BLANK = "(blank)"
TOTAL = "Total"
MAX_FIELDS = 8  # in rows, in columns and in values each: more cannot be read
MAX_COLUMNS = 100_000  # columns of the result


@dataclass(frozen=True)
class Value:
    """One field that is summed up: ``function`` is one of ``FUNCTIONS``, ``label`` the heading, ``format`` a Python format
    spec such as ``,.2f``."""

    field: str
    function: str = "sum"
    label: str = ""
    format: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.field, str) or not self.field:
            raise ValueError(f"A value needs the key of a field, not {self.field!r}")
        if self.function not in FUNCTIONS:
            raise ValueError(f"The function of {self.field!r} must be one of {', '.join(FUNCTIONS)}, not {self.function!r}")
        if not isinstance(self.label, str) or not isinstance(self.format, str):
            raise ValueError(f"The label and the format of {self.field!r} must be text")
        if self.format and not (_formats(1.5, self.format) or _formats(1, self.format)):  # "d" suits a count only
            raise ValueError(f"{self.format!r} is not a format for a number")


def _formats(number: int | float, spec: str) -> bool:
    try:
        format(number, spec)
    except (ValueError, TypeError, OverflowError, MemoryError):
        return False
    return True


class Node:
    """A group of the rows or of the columns: ``children`` are the groups inside it. The root has depth 0."""

    __slots__ = ("id", "key", "label", "depth", "parent", "kids")

    def __init__(self, number: int, key: Any, label: str, parent: Node | None) -> None:
        self.id, self.key, self.label, self.parent = number, key, label, parent
        self.depth: int = 0 if parent is None else parent.depth + 1
        self.kids: dict[Any, Node] = {}

    @property
    def children(self) -> list[Node]:
        """In the order of their values, blanks last."""
        return sorted(self.kids.values(), key=_label_order)

    @property
    def path(self) -> tuple[Any, ...]:
        """What names the group, from the outermost: stays the same when the pivot is worked out again."""
        found: list[Any] = []
        node: Node | None = self
        while node is not None and node.parent is not None:
            found.append(node.key)
            node = node.parent
        return tuple(reversed(found))

    def chain(self) -> list[Node]:
        """The node and all above it, up to the root."""
        found: list[Node] = [self]
        while found[-1].parent is not None:
            found.append(found[-1].parent)
        return found

    def __repr__(self) -> str:
        return f"Node({'/'.join(node.label for node in reversed(self.chain()[:-1])) or 'all'})"


def _label_order(node: Node) -> tuple[bool, Any]:
    return (True, 0) if node.key is None else (False, node.key)


_ANY = models.Column("any")  # its sort key orders values of every kind


def _blank(value: Any) -> bool:
    if isinstance(value, decimal.Decimal):
        return value.is_nan()  # also a signaling NaN, which raises when it is compared
    if value is None or value == "":
        return True
    try:
        return bool(value != value)  # NaN
    except (TypeError, ValueError, decimal.InvalidOperation):
        return False


class Data:
    """The rows that are summed up: a ``model.Model``, or a list of dicts, whose keys become the fields."""

    def __init__(self, source: Any = ()) -> None:
        if isinstance(source, models.Model):
            self.model: models.Model = source
        else:
            if isinstance(source, str | bytes | Mapping):
                raise ValueError(f"data must be a model or a list of dicts, not {type(source).__name__}")
            rows = list(source)
            keys: dict[str, None] = {}
            for row in rows:
                if not isinstance(row, Mapping):
                    raise ValueError(f"data must be a model or a list of dicts, not a list with {type(row).__name__}")
                for key in row:
                    if not isinstance(key, str) or not key:
                        raise ValueError(f"A key of a row must be a text, not {key!r}")
                    keys[key] = None
            columns = [models.Column(key, type=_type_of(rows, key)) for key in keys]
            self.model = models.TableModel(columns, [row if isinstance(row, dict) else dict(row) for row in rows])
        self.count = self.model.count()
        self.fields = {column.key: column for column in self.model.columns}
        self._values: dict[str, list[Any]] = {}
        self._keys: dict[str, list[Any]] = {}
        self._labels: dict[str, dict[Any, str]] = {}
        self._numbers: dict[str, tuple[list[Any], bool]] = {}
        self._first: dict[str, dict[Any, Any]] = {}

    def column(self, field: str) -> models.Column:
        try:
            return self.fields[field]
        except (KeyError, TypeError):
            raise ValueError(f"The data has no field {field!r}") from None

    def values(self, field: str) -> list[Any]:
        """The values of a field, one for each row, None where blank."""
        found = self._values.get(field)
        if found is None:
            column = self.column(field)
            raw = self.model.values(field)
            if column.type != "text":  # a database may give dates and numbers as text
                raw = [_read(column, value) if isinstance(value, str) else value for value in raw]
            found = self._values[field] = [None if _blank(value) else value for value in raw]
        return found

    def keys(self, field: str) -> list[Any]:
        """The group of each row by this field (``model.group_key``)."""
        found = self._keys.get(field)
        if found is None:
            column = self.column(field)
            found = self._keys[field] = models.group_keys_of(column, self.values(field))
        return found

    def labels(self, field: str) -> dict[Any, str]:
        """The text of each group of a field: that of the first row in it."""
        found = self._labels.get(field)
        if found is None:
            column = self.column(field)
            found = self._labels[field] = {key: label_of(column, value) for key, value in self.firsts(field).items()}
        return found

    def firsts(self, field: str) -> dict[Any, Any]:
        """The value of the first row of each group of a field."""
        found = self._first.get(field)
        if found is None:
            found = self._first[field] = {}
            for key, value in zip(self.keys(field), self.values(field)):
                if key not in found:
                    found[key] = value
        return found

    def items(self, field: str) -> list[tuple[Any, str]]:
        """Each group of a field with its text, in the order of the values: what a filter lets a person choose from."""
        labels = self.labels(field)
        return [(key, labels[key]) for key in sorted(labels, key=lambda key: (True, 0) if key is None else (False, key))]

    def numbers(self, field: str) -> tuple[list[Any], bool]:
        """The numbers of a field, None for what is not one, and whether any is a fraction. Where there are Decimals,
        floats are made Decimals too: the two do not add up."""
        found = self._numbers.get(field)
        if found is None:
            numbers = [value if isinstance(value, int | float | decimal.Decimal) and not isinstance(value, bool) else None
                       for value in self.values(field)]
            kinds = set(map(type, numbers))
            exact = any(issubclass(kind, decimal.Decimal) for kind in kinds)
            fraction = not exact and any(issubclass(kind, float) for kind in kinds)
            if exact and any(issubclass(kind, float) for kind in kinds):
                numbers = [decimal.Decimal(str(value)) if isinstance(value, float) else value for value in numbers]
            found = self._numbers[field] = numbers, fraction
        return found

    def usual_function(self, field: str) -> str:
        """What a field is summed up with when it is added: ``sum`` for numbers, else ``count``."""
        column = self.column(field)
        numeric = column.type in {"int", "float"} or (column.type == "text" and any(number is not None for number in self.numbers(field)[0]))
        return "sum" if numeric else "count"

    def pivot(self, rows: Iterable[str] = (), columns: Iterable[str] = (), values: Iterable[Value] = (),
              excluded: Mapping[str, Collection[Any]] | None = None) -> Pivot:
        """Group by the ``rows`` and ``columns`` fields. ``excluded`` leaves out the rows whose group of a field is listed."""
        down, across, measures = list(rows), list(columns), list(values)
        for name, found in (("rows", down), ("columns", across), ("values", measures)):
            if len(found) > MAX_FIELDS:
                raise ValueError(f"At most {MAX_FIELDS} fields go into {name}, not {len(found)}")
        for field in (*down, *across, *(value.field for value in measures), *(excluded or {})):
            self.column(field)
        kept: Iterable[int] = range(self.count)
        for field, left_out in (excluded or {}).items():
            gone = set(left_out)
            if gone:
                keys = self.keys(field)
                kept = [index for index in kept if keys[index] not in gone]
        return Pivot(self, down, across, measures, kept if isinstance(kept, list) else list(kept))


def _type_of(rows: list[Any], key: str) -> str:
    """The type of a column of dicts, from its first value that is not blank: it decides how a label reads."""
    for row in rows:
        value = row.get(key)
        if _blank(value):
            continue
        for kind, name in ((bool, "bool"), (datetime.datetime, "datetime"), (datetime.date, "date"), (datetime.time, "time")):
            if isinstance(value, kind):
                return name
        return "text"
    return "text"


def _read(column: models.Column, value: str) -> Any:
    try:
        return column.coerce(value)
    except ValueError:
        return value


def label_of(column: models.Column, value: Any) -> str:
    """The text of a group."""
    if value is None:
        return BLANK
    try:
        text = column.display(value)
    except (ValueError, TypeError, OverflowError):
        text = str(value)
    return {models.CHECKED: "Yes", models.UNCHECKED: "No"}.get(text, text) or BLANK


class Pivot:
    """The result: see the module text."""

    def __init__(self, data: Data, rows: list[str], columns: list[str], values: list[Value], kept: list[int]) -> None:
        self.data, self.row_fields, self.column_fields, self.measures = data, rows, columns, values
        self.count = len(kept)  # rows of the data that the filters keep
        self._made = 0
        self.rows = self._node(None, "", None)
        self.columns = self._node(None, "", None)
        down = self._grow(self.rows, rows, kept)
        across = self._grow(self.columns, columns, kept)
        leaves: dict[tuple[Node, Node], list[int]] = {}
        for index, row, column in zip(kept, down, across):
            found = leaves.get((row, column))
            if found is None:
                leaves[row, column] = [index]
            else:
                found.append(index)
        self._cells: dict[tuple[int, int], list[int]] = {}
        cells = self._cells
        for (row, column), indexes in leaves.items():
            above_column = column.chain()
            for first in row.chain():
                for second in above_column:
                    place = (first.id, second.id)
                    held = cells.get(place)
                    if held is None:
                        cells[place] = indexes.copy()
                    else:
                        held += indexes
        self._results: dict[tuple[int, int, int], Any] = {}

    def with_values(self, values: Iterable[Value]) -> Pivot:
        """The same groups with other values: quick, as the rows are sorted into their cells already."""
        measures = list(values)
        if len(measures) > MAX_FIELDS:
            raise ValueError(f"At most {MAX_FIELDS} fields go into values, not {len(measures)}")
        for value in measures:
            self.data.column(value.field)
        found = copy.copy(self)
        found.measures, found._results = measures, {}
        return found

    def _node(self, key: Any, label: str, parent: Node | None) -> Node:
        self._made += 1
        return Node(self._made, key, label, parent)

    def _grow(self, root: Node, fields: list[str], kept: list[int]) -> list[Node]:
        """The leaf of each kept row, growing the tree on the way."""
        if not fields:
            return [root] * len(kept)
        keys = [self.data.keys(field) for field in fields]
        labels = [self.data.labels(field) for field in fields]
        known: dict[tuple[Any, ...], Node] = {}
        found = []
        for group in zip(*([column[index] for index in kept] for column in keys)):
            leaf = known.get(group)
            if leaf is None:
                leaf = root
                for depth, key in enumerate(group):
                    child = leaf.kids.get(key)
                    if child is None:
                        child = leaf.kids[key] = self._node(key, labels[depth][key], leaf)
                    leaf = child
                known[group] = leaf
            found.append(leaf)
        return found

    def source(self, row: Node, column: Node) -> list[int]:
        """The numbers of the rows of the data behind a cell, in their order."""
        return sorted(self._cells.get((row.id, column.id), ()))

    def value(self, row: Node, column: Node, measure: int) -> Any:
        """The result of one of the values for a row group and a column group; None where there is nothing."""
        place = (row.id, column.id, measure)
        try:
            return self._results[place]
        except KeyError:
            pass
        indexes = self._cells.get((row.id, column.id))
        result = self._results[place] = None if indexes is None else self._sum_up(self.measures[measure], indexes)
        return result

    def _sum_up(self, measure: Value, indexes: list[int]) -> Any:
        function, data, field = measure.function, self.data, measure.field
        if function in ("sum", "avg"):
            numbers, fraction = data.numbers(field)
            found = [number for number in map(numbers.__getitem__, indexes) if number is not None]
            if not found:
                return None
            try:
                total = math.fsum(found) if fraction else sum(found)
                return total / len(found) if function == "avg" else total
            except (OverflowError, ValueError, decimal.DecimalException):
                return None  # infinities of both signs, or too large to add up
        if function == "distinct":
            keys = data.keys(field)
            return len({keys[index] for index in indexes} - {None})
        values = data.values(field)
        present = [value for value in map(values.__getitem__, indexes) if value is not None]
        return models.summarize(function, present)

    # -- arranging -------------------------------------------------------------------------------------------

    def column_list(self) -> list[tuple[Node, int]]:
        """The columns of the result from left to right: each is a column group and the number of a value. A group with
        groups inside is followed by them and then by its total; the grand total comes last."""
        measures = range(len(self.measures))
        found: list[tuple[Node, int]] = []

        def add(node: Node) -> None:
            for child in node.children:
                add(child)
            found.extend((node, number) for number in measures)
            if len(found) > MAX_COLUMNS:
                raise ValueError(f"The result would have more than {MAX_COLUMNS} columns: take a field out of the columns")

        add(self.columns)
        return found

    def order(self, sort: tuple[Node | None, int, bool] = (None, 0, False)) -> dict[int, list[Node]]:
        """The row groups inside each row group, by id. ``sort`` is (column group, value, descending); without a column
        group the labels sort. Blanks, and groups without a result, come last either way."""
        column, measure, descending = sort
        found: dict[int, list[Node]] = {}
        stack = [self.rows]
        while stack:
            node = stack.pop()
            if not node.kids:
                continue
            children = node.children
            if column is None:
                if descending:
                    blank = [child for child in children if child.key is None]
                    children = [child for child in reversed(children) if child.key is not None] + blank
            else:
                results = [(child, self.value(child, column, measure)) for child in children]
                present = [(child, result) for child, result in results if result is not None]
                present.sort(key=lambda pair: _ANY.sort_key(pair[1]), reverse=descending)
                children = [child for child, _ in present] + [child for child, result in results if result is None]
            found[node.id] = children
            stack.extend(children)
        return found

    def lines(self, order: dict[int, list[Node]] | None = None, folded: Collection[tuple[Any, ...]] = ()) -> list[Node]:
        """The rows of the result from top to bottom: each group, then what is inside it unless its path is in
        ``folded``, and the grand total (the root) last."""
        order = self.order() if order is None else order
        closed = set(folded)
        found: list[Node] = []
        stack = list(reversed(order.get(self.rows.id, ())))
        while stack:
            node = stack.pop()
            found.append(node)
            if node.kids and not (closed and node.path in closed):
                stack.extend(reversed(order[node.id]))
        found.append(self.rows)
        return found

    # -- as a table ------------------------------------------------------------------------------------------

    def heading(self, measure: int) -> str:
        value = self.measures[measure]
        return value.label or f"{FUNCTION_NAMES[value.function]} of {self.data.column(value.field).heading}"

    def headings(self, columns: list[tuple[Node, int]]) -> list[list[str]]:
        """The rows of headings over the columns, one text for each column at each level: a level for each column field,
        and one with the names of the values when there are several values or no column field."""
        levels = len(self.column_fields)
        found: list[list[str]] = [[] for _ in range(levels)]
        for node, _ in columns:
            names = [part.label for part in reversed(node.chain()[:-1])]
            for level in range(levels):
                found[level].append(names[level] if level < len(names) else TOTAL if level == len(names) else "")
        if not levels or len(self.measures) > 1:
            found.append([self.heading(number) for _, number in columns])
        return found

    def table(self, lines: list[Node], columns: list[tuple[Node, int]]) -> tuple[list[list[Any]], int]:
        """The result as rows of cells for a file, and how many of them are headings. Each row field has a column of its
        own; a subtotal leaves those inside it empty; values keep their types."""
        names = [self.data.column(field).heading for field in self.row_fields] or [""]
        head = self.headings(columns) or [[]]
        found: list[list[Any]] = []
        for level, texts in enumerate(head):
            found.append([*(names if level == len(head) - 1 else [""] * len(names)),
                          *("" if place and level < len(self.column_fields) and same_group(columns, level, place) else text for place, text in enumerate(texts))])
        for node in lines:
            labels = [part.label for part in reversed(node.chain()[:-1])] or [TOTAL]
            found.append([*labels, *[""] * (len(names) - len(labels)), *(self.value(node, group, number) for group, number in columns)])
        return found, len(head)

    def text(self, value: Any, measure: int) -> str:
        """A result as text."""
        if value is None:
            return ""
        spec = self.measures[measure].format
        function = self.measures[measure].function
        column = self.data.column(self.measures[measure].field)
        if isinstance(value, datetime.date | datetime.time):
            return column.display(value)
        if not isinstance(value, int | float | decimal.Decimal) or isinstance(value, bool):
            return label_of(column, value)
        if not spec and function not in ("count", "distinct"):
            own = column.format if isinstance(column.format, str) and column.type in {"int", "float"} and "{" not in column.format else ""
            spec = own if own and (function != "avg" or column.type == "float") else ""
        if not spec:
            spec = ",d" if isinstance(value, int) else ",.2f"
        try:
            return format(value, spec)
        except (ValueError, TypeError, OverflowError):
            return format(value, ",.2f") if not isinstance(value, int) else str(value)


def same_group(columns: list[tuple[Node, int]], level: int, place: int) -> bool:
    """Whether the heading of a column at a level only repeats the one before it. The last level, with the names of
    the values, never does."""
    here, before = columns[place][0], columns[place - 1][0]
    if here is before:
        return True
    if level >= min(here.depth, before.depth):  # a total is a group of its own
        return False
    return here.chain()[-2 - level] is before.chain()[-2 - level]


__all__ = ["BLANK", "FUNCTIONS", "FUNCTION_NAMES", "MAX_COLUMNS", "MAX_FIELDS", "TOTAL", "Data", "Node", "Pivot", "Value", "label_of", "same_group"]
