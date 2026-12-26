"""FilterBuilder: conditions the user builds row by row, as data and as a filter. Standard library only.

    builder = FilterBuilder(window, fields=[Field("name", "Name"), Field("price", "Price", "number")])
    builder.on_change = lambda _value: grid.set_filter(builder.predicate())
    saved = json.dumps(builder.value)          # later: builder.value = json.loads(saved)

A row is a field, an operator and a value. A group joins its rows and groups with "all" (and) or "any" (or).
The value is plain data::

    {"match": "all", "rules": [{"field": "price", "op": "between", "value": [1, 5]},
                               {"match": "any", "rules": [{"field": "name", "op": "is_empty"}]}]}

A date is written as ``"2026-03-01"``, a choice as the value the field declares. A row that lacks a value is shown as incomplete and is left out, and so is
a group that holds no complete row. A record without a value, or with a value of another type than the field,
matches no comparison, the negated ones included; only "is empty" matches a missing value.
"""

from __future__ import annotations

import datetime
import difflib
import math
import operator
import re
import tkinter as tk
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from . import buttons as buttons
from . import fieldbox as fieldbox
from . import fields as fields
from . import look as look
from . import pickers as pickers
from . import press as press
from . import value as values

KINDS = ("text", "number", "date", "boolean", "choice")
MATCHES = ("all", "any")
MAX_RULES = 50  # rows and groups together; a row is about twenty Tk widgets and takes long to make
MAX_DEPTH = 16  # of groups in data

_EMPTY = ("is_empty", "is_not_empty")
OPERATORS: dict[str, tuple[str, ...]] = {
    "text": ("contains", "not_contains", "equals", "not_equals", "starts_with", "ends_with", *_EMPTY),
    "number": ("equals", "not_equals", "less", "less_or_equal", "greater", "greater_or_equal", "between", *_EMPTY),
    "date": ("equals", "not_equals", "before", "after", "on_or_before", "on_or_after", "between", *_EMPTY),
    "boolean": ("equals", *_EMPTY),
    "choice": ("equals", "not_equals", *_EMPTY),
}
_LABELS = {
    "not_contains": "does not contain", "not_equals": "does not equal", "less": "less than", "less_or_equal": "at most",
    "greater": "greater than", "greater_or_equal": "at least", "on_or_before": "on or before", "on_or_after": "on or after",
}
_YES_NO = {"Yes": True, "No": False}
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _label(name: str) -> str:
    return _LABELS.get(name, name.replace("_", " "))


def _sort_of(value: Any) -> str | None:
    """What a choice is, so that 1 is neither "1" nor True; None for what cannot be a choice."""
    if isinstance(value, bool):
        return "yes or no"
    if isinstance(value, str):
        return "text"
    if isinstance(value, float):
        return "number" if math.isfinite(value) else None
    if isinstance(value, Decimal):
        return "number" if value.is_finite() else None
    return "number" if isinstance(value, int) else None


@dataclass(frozen=True)
class Field:
    """A field a condition can be about: ``key`` in a record, ``title`` on screen, ``kind`` of its value."""

    key: str
    title: str = ""
    kind: str = "text"
    choices: tuple[Any, ...] = ()  # texts or numbers; data holds them as they are given
    decimals: int = 2

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not self.key:
            raise ValueError(f"key of a field must be text that is not empty, not {self.key!r}")
        if self.kind not in KINDS:
            raise ValueError(f"kind of {self.key!r} must be one of {', '.join(KINDS)}, not {self.kind!r}")
        if not self.title:
            object.__setattr__(self, "title", self.key)
        if isinstance(self.choices, str):
            raise ValueError(f"choices of {self.key!r} must be a list of texts, not {self.choices!r}")
        object.__setattr__(self, "choices", tuple(self.choices))
        texts = [str(item) for item in self.choices]
        if any(_sort_of(item) is None for item in self.choices) or "" in texts or len(set(texts)) != len(texts):
            raise ValueError(f"choices of {self.key!r} must be texts or finite numbers that read differently, not {self.choices!r}")
        if self.kind == "choice" and not self.choices:
            raise ValueError(f"choices of {self.key!r} must be at least one, not {self.choices!r}")
        if not isinstance(self.decimals, int) or isinstance(self.decimals, bool) or not 0 <= self.decimals <= 12:
            raise ValueError(f"decimals of {self.key!r} must be a whole number from 0 to 12, not {self.decimals!r}")


def _fields(declared: Iterable[Any]) -> dict[str, Field]:
    found: dict[str, Field] = {}
    for item in declared:
        if isinstance(item, Field):
            field = item
        elif isinstance(item, Mapping):
            field = Field(**item)
        else:
            field = Field(item) if isinstance(item, str) else Field(*item)
        if field.key in found or any(other.title == field.title for other in found.values()):
            raise ValueError(f"fields must have different keys and titles; {field.key!r} ({field.title!r}) is there twice")
        found[field.key] = field
    if not found:
        raise ValueError("fields must name at least one field, not none")
    return found


# -- the values of conditions --------------------------------------------------------------------------


def _operand(field: Field, raw: Any) -> Any:
    """One value of a condition, typed: what data or an editor gives. Raises ValueError."""
    wrong = ValueError(f"value of {field.key!r} is not a {field.kind} value: {raw!r}")
    if field.kind == "text":
        if isinstance(raw, str) and raw:
            return raw
    elif field.kind == "choice":
        sort = _sort_of(raw)
        for choice in field.choices:
            if sort == _sort_of(choice) and raw == choice:
                return choice
    elif field.kind == "boolean":
        if isinstance(raw, bool):
            return raw
    elif field.kind == "date":
        if type(raw) is datetime.date:
            return raw
        if isinstance(raw, str) and _ISO_DATE.fullmatch(raw):
            try:
                return datetime.date.fromisoformat(raw)
            except ValueError:
                raise wrong from None
    elif isinstance(raw, (int, float, Decimal, str)) and not isinstance(raw, bool):
        try:
            exact = Decimal(str(raw))
            number = values.round_number(exact, field.decimals)
        except ArithmeticError:
            raise wrong from None
        if number != exact:  # rounding would change which records the condition keeps
            raise ValueError(f"value of {field.key!r} has more than {field.decimals} decimals: {raw!r}")
        return number
    raise wrong


def _operands(field: Field, condition: Mapping[str, Any]) -> list[Any]:
    """The typed values of a condition in its usual form."""
    if "value" not in condition:
        return []
    raw = condition["value"]
    return [_operand(field, end) for end in (raw if condition["op"] == "between" else [raw])]


def _plain(value: Any) -> Any:
    """A typed value as JSON holds it."""
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        short = float(value)
        return short if Decimal(repr(short)) == value else str(value)
    return value


def _check(data: Any, known: dict[str, Field], depth: int, max_depth: int, room: list[int]) -> dict[str, Any]:
    """``data`` as a group in its usual form: values typed alike and groups without rules left out."""
    if not isinstance(data, Mapping) or set(data) != {"match", "rules"}:
        raise ValueError(f"a group must hold match and rules, not {data!r}")
    if data["match"] not in MATCHES or not isinstance(data["rules"], (list, tuple)):
        raise ValueError(f"match must be all or any and rules a list, not {data!r}")
    rules: list[dict[str, Any]] = []
    for item in data["rules"]:
        room[0] -= 1
        if room[0] < 0:
            raise ValueError(f"rules: a filter holds at most {MAX_RULES} rows and groups")
        if isinstance(item, Mapping) and "rules" in item:
            if depth >= max_depth:
                raise ValueError(f"rules: groups are nested deeper than {max_depth}")
            group = _check(item, known, depth + 1, max_depth, room)
            if group["rules"]:
                rules.append(group)
        else:
            rules.append(_check_condition(item, known))
    return {"match": data["match"], "rules": rules}


def _check_condition(item: Any, known: dict[str, Field]) -> dict[str, Any]:
    if not isinstance(item, Mapping) or not isinstance(item.get("field"), str) or item["field"] not in known:
        raise ValueError(f"a condition must name one of the fields {', '.join(known)}, not {item!r}")
    field, name = known[item["field"]], item.get("op")
    if name not in OPERATORS[field.kind]:
        raise ValueError(f"op of {field.key!r} must be one of {', '.join(OPERATORS[field.kind])}, not {name!r}")
    found: dict[str, Any] = {"field": field.key, "op": name}
    if set(item) != ({"field", "op"} if name in _EMPTY else {"field", "op", "value"}):
        raise ValueError(f"a condition with {name} must hold {'no value' if name in _EMPTY else 'a value'}: {item!r}")
    if name == "between":
        ends = item["value"]
        if not isinstance(ends, (list, tuple)) or len(ends) != 2:
            raise ValueError(f"value of between must be a list of two, not {ends!r}")
        found["value"] = [_plain(_operand(field, end)) for end in ends]
    elif name not in _EMPTY:
        found["value"] = _plain(_operand(field, item["value"]))
    return found


# -- the predicate -------------------------------------------------------------------------------------


def _is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _typed(kind: str, value: Any) -> Any:
    """The value of a record as this kind compares it, or None when it is of another type."""
    if kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
            return None
        number = Decimal(float.__repr__(value)) if isinstance(value, float) else Decimal(value)
        return None if number.is_nan() else number
    if kind == "date":
        if isinstance(value, datetime.datetime):
            return value.date()
        return value if isinstance(value, datetime.date) else None
    if kind == "boolean":
        return value if isinstance(value, bool) else None
    if kind == "choice":
        return None if _sort_of(value) is None else value
    return value if isinstance(value, str) else None


_COMPARE: dict[str, Callable[[Any, Any], bool]] = {
    "equals": operator.eq, "not_equals": operator.ne, "less": operator.lt, "before": operator.lt,
    "less_or_equal": operator.le, "on_or_before": operator.le, "greater": operator.gt, "after": operator.gt,
    "greater_or_equal": operator.ge, "on_or_after": operator.ge,
    "contains": lambda text, part: part in text, "not_contains": lambda text, part: part not in text,
    "starts_with": str.startswith, "ends_with": str.endswith,
}


def _test(condition: dict[str, Any], field: Field, case_sensitive: bool) -> Callable[[Any], bool]:
    key, name = field.key, condition["op"]
    if name == "is_empty":
        return lambda record: _is_empty(record.get(key))
    if name == "is_not_empty":
        return lambda record: not _is_empty(record.get(key))

    def fold(value: Any) -> Any:
        return value.casefold() if field.kind == "text" and not case_sensitive else value

    if name == "between":
        low, high = sorted(_operand(field, end) for end in condition["value"])

        def inside(record: Any) -> bool:
            found = _typed(field.kind, record.get(key))
            return found is not None and bool(low <= found <= high)

        return inside
    wanted, compare = fold(_operand(field, condition["value"])), _COMPARE[name]

    def test(record: Any) -> bool:
        found = _typed(field.kind, record.get(key))
        if found is None or (field.kind == "choice" and _sort_of(found) != _sort_of(wanted)):
            return False
        return compare(fold(found), wanted)

    return test


def _compile(group: dict[str, Any], known: dict[str, Field], case_sensitive: bool) -> Callable[[Any], bool]:
    tests = [_compile(item, known, case_sensitive) if "rules" in item else _test(item, known[item["field"]], case_sensitive)
             for item in group["rules"]]
    if not tests:
        return lambda _record: True
    join = all if group["match"] == "all" else any
    return lambda record: join(test(record) for test in tests)


def make_predicate(data: Any, fields: Iterable[Any], case_sensitive: bool = False) -> Callable[[Any], bool]:
    """A function of a record (a ``model.Record`` or a mapping) that says whether the filter ``data`` keeps it.

    For a saved filter, without a builder on screen. Malformed data raises ``ValueError``."""
    known = _fields(fields)
    return _compile(_check(data, known, 1, MAX_DEPTH, [MAX_RULES]), known, bool(case_sensitive))


# -- the rows on screen --------------------------------------------------------------------------------


class _Condition:
    """One row. It owns the typed values; the editors write into it."""

    def __init__(self, group: _Group, field: Field, name: str, operands: list[Any]) -> None:
        self.builder, self.group, self.field, self.op = group.builder, group, field, name
        self.operands: list[Any] = [*operands, None, None][:2]
        self.editors: list[Any] = []
        self.labels: list[tk.Label] = []
        builder = self.builder
        gap = look.px(builder, 8)
        back = fieldbox.outside(builder)  # the fields read the colour behind them as they are made
        self.frame = tk.Frame(group.body, borderwidth=0, background=back)
        self.frame.columnconfigure(2, weight=1)
        self.frame.columnconfigure(3, minsize=look.font(builder).measure("Incomplete") + gap)
        titles = [item.title for item in builder.fields.values()]
        self.field_box = pickers.AutoCombobox(self.frame, titles, field.title, width=10)
        self.op_box = pickers.AutoCombobox(self.frame, [_label(item) for item in OPERATORS[field.kind]], _label(name), width=14)
        self.holder = tk.Frame(self.frame, borderwidth=0, background=back)
        self.status = tk.Label(self.frame, text="Incomplete", borderwidth=0, padx=0, pady=0, anchor="e")
        self.remove = press.IconButton(self.frame, "close", self.delete, tooltip="Remove condition")
        for column, widget in enumerate((self.field_box, self.op_box, self.holder, self.status, self.remove)):
            widget.grid(row=0, column=column, sticky="e" if widget is self.status else "ew", padx=(0, 0 if column == 4 else gap))
        self.frame.pack(fill="x", pady=(0, gap))
        self.field_box.watch(self._field_picked)
        self.op_box.watch(self._op_picked)
        self._make_editors()

    def snapshot(self) -> dict[str, Any]:
        """The row as it is, complete or not."""
        return self.data()

    def update(self, condition: dict[str, Any]) -> None:
        """Show a condition in this row. The editors stay while the field and the operator do."""
        field, name = self.builder.fields[condition["field"]], condition["op"]
        same = (field, name) == (self.field, self.op)
        self.field, self.op = field, name
        self.operands = [*_operands(field, condition), None, None][:2]
        self.field_box.value = field.title
        self.op_box.items = [_label(item) for item in OPERATORS[field.kind]]
        self.op_box.value = _label(name)
        if not same:
            self._make_editors()
            return
        wanted = list(self.operands)
        for editor, operand in zip(self.editors, wanted):
            editor.value = self._editor_value(operand)
        self.operands = wanted  # an editor that cannot show a very long number must not empty the condition

    def _field_picked(self) -> None:
        field = next((item for item in self.builder.fields.values() if item.title == self.field_box.value), None)
        if field is None:  # the box was emptied: a row always has a field
            self.field_box.value = self.field.title
            return
        if field == self.field:
            return
        self.field = field
        self.operands = [None, None]
        if self.op not in OPERATORS[field.kind]:
            self.op = OPERATORS[field.kind][0]
        self.op_box.items = [_label(item) for item in OPERATORS[field.kind]]
        self.op_box.value = _label(self.op)
        self._make_editors()
        self.builder._edited()

    def _op_picked(self) -> None:
        name = next((item for item in OPERATORS[self.field.kind] if _label(item) == self.op_box.value), None)
        if name is None:
            self.op_box.value = _label(self.op)
            return
        if name == self.op:
            return
        self.op = name
        self._make_editors()
        self.builder._edited()

    def _wanted(self) -> int:
        return 0 if self.op in _EMPTY else 2 if self.op == "between" else 1

    def _make_editors(self) -> None:
        for widget in (*self.editors, *self.labels):
            widget.destroy()
        self.editors, self.labels = [], []
        gap = look.px(self.builder, 8)
        for column in (0, 2):  # the two ends of a range share the room
            used = 2 * self._wanted() > column
            self.holder.columnconfigure(column, weight=int(used), uniform="end" if used else "")
        for index in range(self._wanted()):
            if index:
                label = tk.Label(self.holder, text="and", borderwidth=0, padx=0, pady=0)
                label.grid(row=0, column=1, padx=gap)
                self.labels.append(label)
            editor = self._editor(self.operands[index])
            editor.grid(row=0, column=2 * index, sticky="ew")
            editor.watch(lambda index=index: self._read(index))
            if self.field.kind == "date":  # a date that cannot be read is told when the field is left
                for sequence in ("<FocusOut>", "<Return>", "<KP_Enter>", "<Escape>"):
                    editor.entry.bind(sequence, lambda _event, index=index: self._read(index), add="+")
            self.editors.append(editor)
        self.builder._dress_row(self)
        if not self.builder.enabled:
            self.builder._enable(self)

    def _editor_value(self, operand: Any) -> Any:
        """An operand as the editor of this kind takes it."""
        if self.field.kind == "date":
            return operand
        if operand is None:
            return ""
        if self.field.kind == "boolean":
            return next(text for text, flag in _YES_NO.items() if flag is operand)
        return str(operand) if self.field.kind == "choice" else operand

    def _editor(self, operand: Any) -> Any:
        kind = self.field.kind
        width = 11 if kind == "date" else 8 if self.op == "between" else 14
        shown = self._editor_value(operand)
        if kind == "text":
            return fields.LabeledEntry(self.holder, shown, clear_button=False, width=width)
        if kind == "number":
            mode = "integer" if self.field.decimals == 0 else "decimal"
            return fields.NumberEntry(self.holder, mode, shown, decimals=self.field.decimals, width=width)
        if kind == "date":
            return pickers.DateField(self.holder, value=shown, width=width)
        choices = list(_YES_NO) if kind == "boolean" else [str(choice) for choice in self.field.choices]
        return pickers.AutoCombobox(self.holder, choices, shown, width=width)

    def _read(self, index: int) -> None:
        if not look.alive(self.frame) or index >= len(self.editors):
            return
        editor = self.editors[index]
        raw = editor.value
        if self.field.kind == "boolean":
            raw = _YES_NO.get(raw)
        elif self.field.kind == "choice":
            raw = next((choice for choice in self.field.choices if str(choice) == raw), None)
        elif self.field.kind == "date" and editor.error:
            raw = None
        try:
            self.operands[index] = None if raw is None or raw == "" else _operand(self.field, raw)
        except ValueError:  # typed text that is no value of this kind: the row is incomplete, which it shows
            self.operands[index] = None
        self.builder._edited()

    @property
    def complete(self) -> bool:
        return all(operand is not None for operand in self.operands[:self._wanted()])

    def data(self) -> dict[str, Any]:
        found: dict[str, Any] = {"field": self.field.key, "op": self.op}
        operands = [_plain(operand) for operand in self.operands[:self._wanted()]]
        if operands:
            found["value"] = operands if self.op == "between" else operands[0]
        return found

    def delete(self) -> None:
        self.group.delete(self)

    def focus_first(self) -> None:
        self.field_box.focus_set()


class _Group:
    """Rows and groups joined by all or any, with the buttons that add to them."""

    def __init__(self, builder: FilterBuilder, parent: _Group | None, match: str) -> None:
        self.builder, self.parent = builder, parent
        self.depth = 1 if parent is None else parent.depth + 1
        self.items: list[_Condition | _Group] = []
        gap = look.px(builder, 8)
        self.frame = tk.Frame(builder if parent is None else parent.body, borderwidth=0)
        self.rule: tk.Frame | None = None
        if parent is not None:  # a line beside a nested group shows what belongs to it
            self.rule = tk.Frame(self.frame, width=look.px(builder, 2), borderwidth=0)
            self.rule.pack(side="left", fill="y", padx=(0, look.px(builder, 12)))
        inner = tk.Frame(self.frame, borderwidth=0)
        inner.pack(side="left", fill="x", expand=True)
        header = tk.Frame(inner, borderwidth=0)
        header.pack(fill="x", pady=(0, gap))
        self.caption = tk.Label(header, text="Match", borderwidth=0, padx=0, pady=0)
        self.caption.pack(side="left", padx=(0, gap))
        self.switch = buttons.ButtonGroup(header, ("All", "Any"), value=match.title(), width=look.px(builder, 128), height=look.px(builder, 34))
        self.switch.pack(side="left")
        self.switch.watch(builder._edited)
        self.remove: press.IconButton | None = None
        if parent is not None:
            self.remove = press.IconButton(header, "close", self.delete_self, tooltip="Remove group")
            self.remove.pack(side="right")
        self.body = tk.Frame(inner, borderwidth=0, height=1)
        self.body.pack(fill="x")
        footer = tk.Frame(inner, borderwidth=0)
        footer.pack(fill="x", pady=(0, gap if parent is not None else 0))
        self.add = press.Button(footer, "Add condition", self.add_condition, kind="ghost", icon="plus")
        self.add.pack(side="left")
        self.add_group_button: press.Button | None = None
        if self.depth < builder.max_depth:
            self.add_group_button = press.Button(footer, "Add group", self.add_group, kind="ghost", icon="plus")
            self.add_group_button.pack(side="left", padx=(gap, 0))
        self.hint: tk.Label | None = None
        if parent is None:
            self.hint = tk.Label(footer, text="No conditions: every record matches.", borderwidth=0, padx=0, pady=0)
        self.frames = [self.frame, inner, header, self.body, footer]
        self.frame.pack(fill="x", pady=(0, 0 if parent is None else gap))
        builder._dress_group(self)
        if not builder.enabled:
            builder._enable(self)

    @property
    def match(self) -> str:
        return str(self.switch.value).lower()

    def add_condition(self) -> None:
        if self.builder._size() >= MAX_RULES:
            return
        field = next(iter(self.builder.fields.values()))
        condition = _Condition(self, field, OPERATORS[field.kind][0], [])
        self.items.append(condition)
        condition.focus_first()
        self.builder._added()  # last: the program may destroy the builder

    def add_group(self) -> None:
        if self.builder._size() >= MAX_RULES:
            return
        group = _Group(self.builder, self, "all")
        self.items.append(group)
        group.add.focus_set()
        self.builder._added()

    def snapshot(self) -> dict[str, Any]:
        """The group with every row, complete or not."""
        return {"match": self.match, "rules": [item.snapshot() for item in self.items]}

    def update(self, data: dict[str, Any]) -> None:
        """Show a group of data. Rows that stay as they are keep their widgets, others are changed in place where a
        row can take the place of a row and a group that of a group."""
        self.switch.value = data["match"].title()
        rules, old = data["rules"], self.items
        matcher = difflib.SequenceMatcher(
            None, [repr(item.snapshot()) for item in old], [repr(rule) for rule in rules], autojunk=False)
        kept: dict[int, _Condition | _Group] = {}
        for _tag, first, last, low, high in matcher.get_opcodes():
            for item, at in zip(old[first:last], range(low, high)):
                if isinstance(item, _Group) == ("rules" in rules[at]):
                    kept[at] = item
        stay = {id(item) for item in kept.values()}
        for item in old:
            if id(item) not in stay:
                item.frame.destroy()
        self.items = []
        for at, rule in enumerate(rules):
            found = kept.get(at)
            if found is None:
                found = self._make(rule)
            else:
                found.update(rule)
            self.items.append(found)
        if not self.items:
            self.body.configure(height=1)  # Tk leaves a frame as large as it was when its last child goes
        frames = [item.frame for item in self.items]
        if self.body.pack_slaves() != frames:  # a new row was put in above an old one
            for frame in frames:
                frame.pack_forget()
                frame.pack(fill="x", pady=(0, look.px(self.builder, 8)))
                frame.lift()  # Tab goes through widgets in the order in which they are stacked

    def _make(self, rule: dict[str, Any]) -> _Condition | _Group:
        if "rules" in rule:
            group = _Group(self.builder, self, rule["match"])
            group.update(rule)
            return group
        field = self.builder.fields[rule["field"]]
        return _Condition(self, field, rule["op"], _operands(field, rule))

    def delete(self, item: _Condition | _Group) -> None:
        if item not in self.items or not self.builder.enabled:
            return
        at = self.items.index(item)
        self.items.remove(item)
        item.frame.destroy()
        if not self.items:
            self.body.configure(height=1)  # Tk leaves a frame as large as it was when its last child goes
            self.add.focus_set()
        else:
            self.items[min(at, len(self.items) - 1)].focus_first()
        self.builder._added()  # last: the program may clear, replace or destroy the builder

    def delete_self(self) -> None:
        assert self.parent is not None
        self.parent.delete(self)

    def focus_first(self) -> None:
        self.switch.focus_set()

    def walk(self) -> Iterable[_Condition | _Group]:
        yield self
        for item in self.items:
            if isinstance(item, _Group):
                yield from item.walk()
            else:
                yield item

    def data(self) -> dict[str, Any]:
        rules = []
        for item in self.items:
            if isinstance(item, _Group):
                found = item.data()
                if found["rules"]:
                    rules.append(found)
            elif item.complete:
                rules.append(item.data())
        return {"match": self.match, "rules": rules}


class FilterBuilder(look.StateOption, look.Watchable, tk.Frame):
    """Rows of field, operator and value that the user adds, joined by all or any, in groups."""

    def __init__(self, master: tk.Misc, fields: Iterable[Any], value: Any = None, max_depth: int = 3,
                 case_sensitive: bool = False, state: str = "normal", **options: Any) -> None:
        self._check_state(state)
        self.fields = _fields(fields)
        if not isinstance(max_depth, int) or isinstance(max_depth, bool) or not 1 <= max_depth <= MAX_DEPTH:
            raise ValueError(f"max_depth must be a whole number from 1 to {MAX_DEPTH}, not {max_depth!r}")
        super().__init__(master, borderwidth=0, highlightthickness=0, **options)
        self._init_watch()
        self._init_state(state)
        self.max_depth = max_depth
        self.case_sensitive = bool(case_sensitive)
        self._last: dict[str, Any] = {"match": "all", "rules": []}
        self._top = _Group(self, None, "all")
        look.follow(self, self.restyle)
        self._apply_enabled()
        self._edited()
        if value is not None:
            self.value = value

    # -- the value
    @property
    def value(self) -> dict[str, Any]:
        """The complete conditions as plain data, a new copy at every read. Setting it replaces the rows."""
        return self._top.data()

    @value.setter
    def value(self, data: Any) -> None:
        clean = _check({"match": "all", "rules": []} if data is None else data, self.fields, 1, self.max_depth, [MAX_RULES])
        self._silent += 1
        try:
            self._top.update(clean)
        finally:
            self._silent -= 1
        self._added()

    def predicate(self) -> Callable[[Any], bool]:
        """The filter as it is now, as a function of a record, for ``DataGrid.set_filter``. It does not follow later
        changes: ask again in ``on_change``."""
        return _compile(self.value, self.fields, self.case_sensitive)

    @property
    def incomplete(self) -> int:
        """How many rows lack a value and are left out."""
        return sum(isinstance(item, _Condition) and not item.complete for item in self._top.walk())

    def clear(self) -> None:
        """Remove every row and group."""
        self.value = None

    # -- keeping in step
    def _size(self) -> int:
        return sum(1 for _ in self._top.walk()) - 1

    def _added(self) -> None:
        """Rows came or went."""
        self._offer_more()
        self._edited()

    def _edited(self) -> None:
        if self._silent:  # the value is being set: the rows are looked at once, when all of them are there
            return
        for item in self._top.walk():
            if isinstance(item, _Condition):
                if item.complete:
                    item.status.grid_remove()
                else:
                    item.status.grid()
        hint = self._top.hint
        assert hint is not None
        if self._top.items:
            hint.pack_forget()
        else:
            hint.pack(side="left", padx=(look.px(self, 12), 0))
        data = self.value
        if data != self._last:
            self._last = data
            self._changed()

    def _enable(self, item: _Condition | _Group) -> None:
        """Make the controls of one row or group follow the state of the builder; ``_offer_more`` does the add buttons."""
        on = self.enabled
        if isinstance(item, _Group):
            item.switch.set_enabled(on)
            for button in (item.add, item.add_group_button, item.remove):
                if button is not None:
                    button.set_enabled(on)
        else:
            for widget in (item.field_box, item.op_box, item.remove, *item.editors):
                widget.set_enabled(on)

    def _offer_more(self) -> None:
        """The add buttons work while the builder does and there is room."""
        on = self.enabled and self._size() < MAX_RULES
        for item in self._top.walk():
            if isinstance(item, _Group):
                for button in (item.add, item.add_group_button):
                    if button is not None and button.enabled != on:
                        button.set_enabled(on)

    def _apply_enabled(self) -> None:
        for item in self._top.walk():
            self._enable(item)
        self._offer_more()
        self._dress_all()  # the controls have drawn themselves for their new state

    # -- looking right
    def restyle(self) -> None:
        if not fieldbox.alive(self):
            return
        self._dress_all()
        for item in self._top.walk():
            if isinstance(item, _Group):
                for control in (item.switch, item.add, item.add_group_button, item.remove):
                    if control is not None:
                        control.invalidate()
            else:
                item.remove.invalidate()
                for field in (item.field_box, item.op_box, *item.editors):
                    field.restyle()

    def _dress_all(self) -> None:
        """The colours of everything that does not dress itself."""
        self.configure(background=fieldbox.outside(self))
        for item in self._top.walk():
            if isinstance(item, _Group):
                self._dress_group(item)
            else:
                self._dress_row(item)

    def _dress_group(self, group: _Group) -> None:
        palette, back = look.colours(self), fieldbox.outside(self)
        for frame in group.frames:
            frame.configure(background=back)
        group.caption.configure(background=back, foreground=palette["text" if self.enabled else "text_disabled"], font=look.font(self))
        if group.hint is not None:
            group.hint.configure(background=back, foreground=palette["text_muted"], font=look.font(self))
        if group.rule is not None:
            group.rule.configure(background=palette["border"])

    def _dress_row(self, row: _Condition) -> None:
        """The colours of what a row is made of, apart from its fields, which dress themselves."""
        palette, back = look.colours(self), fieldbox.outside(self)
        row.frame.configure(background=back)
        row.holder.configure(background=back)
        row.status.configure(background=back, foreground=palette["text_muted"], font=look.font(self))
        for label in row.labels:
            label.configure(background=back, foreground=palette["text_muted"], font=look.font(self))


__all__ = ["KINDS", "MAX_RULES", "OPERATORS", "Field", "FilterBuilder", "make_predicate"]
