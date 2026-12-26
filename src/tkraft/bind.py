"""Two-way binding of controls to Python objects, and expression bindings for enabled and visible.

A form with bound controls gets one ``Binder`` (``form.binder``). ``binder.bind(person)`` shows the
object's values in the controls; from then on typing in a control writes to the object, and changing
the object changes the control. The object can be a dataclass, any object with attributes, or a dict.

    path        "name" or "address.city" (attributes, dict keys or list positions, separated by dots)
    converter   how the control's text becomes the attribute's type: "auto" (the type the attribute
                has now), "str", "int", "float", "decimal", "bool", "date", "datetime", "duration" or "list"

Nothing loops: a write from the control is remembered, so the check that looks for changes made to
the object does not write it back. A control whose validation rules fail does not write, and neither does
one whose value the object refuses (a property setter that raises ValueError): the object keeps its last
good value. The object is looked at every ``POLL_MS`` milliseconds (and ``sync()``
looks right away), because a plain object cannot tell anyone that an attribute changed.

An expression binding makes ``enabled`` or ``visible`` of a control follow a Python expression
such as ``self.name_entry.value != ''`` or ``model.age >= 18``. In the expression ``self.<control>``
has ``.value``, ``.text``, ``.checked``, ``.enabled``, ``.visible``, ``.valid`` and ``.empty``, and
``model`` is the bound object. Whatever the expression reads is watched, and it is evaluated again
when any of it changes. An expression that raises is reported (the error dialog and log) once until
it works again, and leaves the control as it was.

An expression is a limited form of Python, checked when it is added (BindingError). It may use names,
constants, attributes, indexes and slices, lists and tuples, ``and or not``, comparisons (``in`` and ``is``
too), ``a if b else c``, and the operators ``+ - * / // % & | ^ ~ << >>``. Refused are:

    calls and methods       ``len(x)``, ``x.strip()``; use ``self.<control>.length`` or ``.empty``
    ``**`` and ``@``        and assignments with ``:=``
    set and dict displays   ``{1, 2}``; use a tuple: ``x in ('a', 'b')``
    f-strings, ``lambda``, comprehensions, ``*`` unpacking, ``await`` and ``yield``
    private names           any name or attribute that starts with an underscore
    the names               ``eval``, ``exec``, ``open``, ``getattr`` and ``setattr``

No builtins are there either: only ``self`` and ``model`` have a value, any other name fails when it runs.

Standard library only.
"""

from __future__ import annotations

import ast
import dataclasses
import datetime
import tkinter as tk
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any

from . import value as values
from .duration import parse_duration

POLL_MS = 50
CONVERTERS = ("auto", "str", "int", "float", "decimal", "bool", "date", "datetime", "duration", "list")
PROPERTIES = ("enabled", "visible")
MAX_PASSES = 20
MISSING = object()


class BindingError(Exception):
    """A binding could not be set up or evaluated."""


# -- paths ---------------------------------------------------------------------------------------------


def split_path(path: str) -> list[str]:
    parts = [part.strip() for part in str(path).split(".")]
    if not path or not all(part.isidentifier() or part.isdigit() for part in parts):
        raise BindingError(f"{path!r} is not an attribute path (use names separated by dots, such as 'address.city')")
    return parts


def _step(owner: Any, part: str) -> Any:
    if isinstance(owner, Mapping):
        return owner[part]
    if part.isdigit() and isinstance(owner, Sequence) and not isinstance(owner, str):
        return owner[int(part)]
    return getattr(owner, part)


def _snapshot(value: Any) -> Any:
    """``value`` to compare with later: a list, dict or set is copied, because it can change in place."""
    return value.copy() if type(value) in (list, dict, set) else value


def resolve(owner: Any, path: str) -> Any:
    """The value at ``path`` below ``owner``; raises BindingError naming the step that is missing."""
    current = owner
    for part in split_path(path):
        try:
            current = _step(current, part)
        except (KeyError, IndexError, AttributeError) as error:
            raise BindingError(f"{path!r}: {type(current).__name__} has no {part!r}") from error
    return current


def assign(owner: Any, path: str, value: Any) -> None:
    parts = split_path(path)
    holder = resolve(owner, ".".join(parts[:-1])) if len(parts) > 1 else owner
    last = parts[-1]
    try:
        if isinstance(holder, MutableMapping):
            holder[last] = value
        elif last.isdigit() and isinstance(holder, list):
            holder[int(last)] = value
        else:
            setattr(holder, last, value)
    except (AttributeError, TypeError, dataclasses.FrozenInstanceError) as error:
        raise BindingError(f"{path!r} cannot be set on a {type(holder).__name__}: {error}") from error


# -- converters ----------------------------------------------------------------------------------------


def _to_bool(text: Any) -> bool:
    if isinstance(text, bool):
        return text
    word = str(text).strip().lower()
    if word in {"1", "true", "yes", "y", "on"}:
        return True
    if word in {"0", "false", "no", "n", "off", ""}:
        return False
    raise ValueError(f"{text!r} is not yes or no")


def _to_int(text: Any) -> int:
    if isinstance(text, bool):
        raise ValueError("a yes or no is not a whole number")
    if isinstance(text, int):
        return text
    number = values.parse_number(str(text), 0)
    if number is None:
        raise ValueError("empty")
    if number != number.to_integral_value():
        raise ValueError(f"{text!r} is not a whole number")
    return int(number)


def _to_float(text: Any) -> float:
    if isinstance(text, int | float | Decimal) and not isinstance(text, bool):
        return float(text)
    number = values.parse_number(str(text))
    if number is None:
        raise ValueError("empty")
    return float(number)


def _to_decimal(text: Any) -> Decimal:
    if isinstance(text, Decimal):
        return text
    if isinstance(text, int | float) and not isinstance(text, bool):
        return Decimal(str(text))
    number = values.parse_number(str(text))
    if number is None:
        raise ValueError("empty")
    return number


def _to_date(text: Any) -> datetime.date:
    if isinstance(text, datetime.datetime):
        return text.date()
    if isinstance(text, datetime.date):
        return text
    return datetime.date.fromisoformat(str(text).strip())


def _to_datetime(text: Any) -> datetime.datetime:
    if isinstance(text, datetime.datetime):
        return text
    return datetime.datetime.fromisoformat(str(text).strip())


def _to_duration(text: Any) -> datetime.timedelta:
    if isinstance(text, datetime.timedelta):
        return text
    return parse_duration("" if text is None else str(text))


def _to_list(text: Any) -> list[str]:
    if isinstance(text, list | tuple):
        return [str(item) for item in text]
    return [item.strip() for item in str(text).split(",") if item.strip()]


PARSERS: dict[str, Callable[[Any], Any]] = {
    "str": lambda text: "" if text is None else str(text),
    "int": _to_int, "float": _to_float, "decimal": _to_decimal, "bool": _to_bool,
    "date": _to_date, "datetime": _to_datetime, "duration": _to_duration, "list": _to_list,
}
NEEDS_TEXT = frozenset({"int", "float", "decimal", "date", "datetime", "duration"})  # an empty control has no value for these


def converter_for(name: str, current: Any) -> str:
    """The converter to use: the named one, or for "auto" the one that matches the attribute's type."""
    if name != "auto":
        if name not in PARSERS:
            raise BindingError(f"Unknown converter {name!r}; use one of {', '.join(CONVERTERS)}")
        return name
    if isinstance(current, bool):
        return "bool"
    if isinstance(current, int):
        return "int"
    if isinstance(current, float):
        return "float"
    if isinstance(current, Decimal):
        return "decimal"
    if isinstance(current, datetime.datetime):
        return "datetime"
    if isinstance(current, datetime.date):
        return "date"
    if isinstance(current, datetime.timedelta):
        return "duration"
    if isinstance(current, list | tuple):
        return "list"
    return "str"


def to_control(value: Any, widget: tk.Misc) -> Any:
    """What to put in a control for an attribute value."""
    if values.has_own_value(widget) or widget.winfo_class() in {"Checkbutton", "TCheckbutton", "Scale", "TScale"}:
        if isinstance(value, Decimal) and widget.winfo_class() in {"Scale", "TScale"}:
            return float(value)
        return value
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, datetime.date | datetime.datetime):
        return value.isoformat()
    if isinstance(value, list | tuple):
        return ", ".join(str(item) for item in value)
    return str(value)


def from_control(raw: Any, name: str, current: Any) -> Any:
    """The attribute value for what a control holds; ValueError when it does not convert."""
    chosen = converter_for(name, current)
    if name == "auto" and current is None and isinstance(raw, datetime.timedelta):
        chosen = "duration"  # an empty attribute has no type of its own to go by
    if isinstance(raw, str) and not raw.strip() and chosen in NEEDS_TEXT:
        raise ValueError("empty")
    return PARSERS[chosen](raw)


# -- expressions -----------------------------------------------------------------------------------------


class ExpressionError(BindingError):
    """An expression binding raised."""


class Recorder:
    """What one evaluation read: controls, and values inside the bound object."""

    def __init__(self) -> None:
        self.widgets: dict[int, tk.Misc] = {}
        self.objects: dict[str, Any] = {}  # path below the model -> value seen

    def widget(self, widget: tk.Misc) -> None:
        self.widgets[id(widget)] = widget


class WidgetView:
    """A control as an expression sees it."""

    __slots__ = ("_widget", "_recorder", "_binder")

    def __init__(self, widget: tk.Misc, recorder: Recorder, binder: Binder) -> None:
        object.__setattr__(self, "_widget", widget)
        object.__setattr__(self, "_recorder", recorder)
        object.__setattr__(self, "_binder", binder)

    def _read(self) -> Any:
        self._recorder.widget(self._widget)
        return values.read(self._widget)

    @property
    def value(self) -> Any:
        return self._read()

    @property
    def text(self) -> str:
        found = self._read()
        return "" if found is None else str(found)

    @property
    def checked(self) -> bool:
        return bool(self._read())

    @property
    def empty(self) -> bool:
        from_value = self._read()
        return from_value is None or (isinstance(from_value, str | list | tuple) and not from_value)

    @property
    def length(self) -> int:
        return len(self.text)

    @property
    def enabled(self) -> bool:
        self._recorder.widget(self._widget)
        return values.is_enabled(self._widget)

    @property
    def visible(self) -> bool:
        self._recorder.widget(self._widget)
        return values.is_visible(self._widget)

    @property
    def valid(self) -> bool:
        self._recorder.widget(self._widget)
        validator = getattr(self._binder.form, "validator", None)
        field = validator.field(self._widget) if validator is not None else None
        return field is None or not field.problem()

    def __repr__(self) -> str:
        return f"<control {self._widget.winfo_name()}>"


class ObjectView:
    """The bound object (or something inside it) as an expression sees it: reads are recorded."""

    __slots__ = ("_path", "_recorder", "_binder")

    def __init__(self, path: str, recorder: Recorder, binder: Binder) -> None:
        object.__setattr__(self, "_path", path)
        object.__setattr__(self, "_recorder", recorder)
        object.__setattr__(self, "_binder", binder)

    def __getattr__(self, name: str) -> Any:
        path = f"{self._path}.{name}" if self._path else name
        found = resolve(self._binder.model, path)
        self._recorder.objects[path] = _snapshot(found)
        if _is_plain(found):
            return found
        return ObjectView(path, self._recorder, self._binder)

    def __getitem__(self, key: Any) -> Any:
        return self.__getattr__(str(key))

    def __repr__(self) -> str:
        return f"<model {self._path or ''}>"


def _is_plain(value: Any) -> bool:
    return value is None or isinstance(
        value, str | int | float | bool | Decimal | datetime.date | datetime.datetime | bytes | list | tuple | set | dict
    )


class FormView:
    """``self`` inside an expression: controls become views, other attributes are read as they are."""

    __slots__ = ("_form", "_recorder", "_binder")

    def __init__(self, form: tk.Misc, recorder: Recorder, binder: Binder) -> None:
        object.__setattr__(self, "_form", form)
        object.__setattr__(self, "_recorder", recorder)
        object.__setattr__(self, "_binder", binder)

    def __getattr__(self, name: str) -> Any:
        if name == "model":
            return ObjectView("", self._recorder, self._binder) if self._binder.model is not None else None
        found = getattr(self._form, name)
        if isinstance(found, tk.Misc) and found is not self._form and not isinstance(found, tk.Variable):
            return WidgetView(found, self._recorder, self._binder)
        return found


_EXPRESSION_NODES = (
    ast.Expression, ast.BoolOp, ast.UnaryOp, ast.BinOp, ast.Compare, ast.IfExp,
    ast.Name, ast.Attribute, ast.Constant, ast.Load, ast.Subscript, ast.Slice,
    ast.List, ast.Tuple, ast.And, ast.Or, ast.Not, ast.UAdd, ast.USub, ast.Invert,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Is, ast.IsNot, ast.In, ast.NotIn,
    ast.BitAnd, ast.BitOr, ast.BitXor, ast.LShift, ast.RShift,
)


def compile_expression(source: str, owner: str = "") -> Any:
    """Compile a binding expression after refusing calls, imports and private names."""
    where = f"{owner}: " if owner else ""
    text = source.strip()
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as error:
        raise BindingError(f"{where}{error.msg} in {source!r}") from error
    for node in ast.walk(tree):
        if not isinstance(node, _EXPRESSION_NODES):
            raise BindingError(f"{where}the expression may not use {type(node).__name__}")
        if isinstance(node, ast.Name) and (node.id.startswith("_") or node.id in {"eval", "exec", "open", "getattr", "setattr"}):
            raise BindingError(f"{where}the expression may not use the name {node.id!r}")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise BindingError(f"{where}the expression may not read {node.attr!r}")
    return compile(tree, f"<{owner or 'expression'}>", "eval")


class Expression:
    """One expression bound to ``enabled`` or ``visible`` of one control."""

    def __init__(self, widget: tk.Misc, prop: str, source: str) -> None:
        if prop not in PROPERTIES:
            raise BindingError(f"An expression can drive {', '.join(PROPERTIES)}, not {prop!r}")
        self.widget, self.prop, self.source = widget, prop, source
        self.code = compile_expression(source, f"{widget.winfo_name()} {prop}")
        self.recorder = Recorder()
        self.failed = ""  # the message of the failure already reported, until it works again
        self.last: bool | None = None


# -- the binder -------------------------------------------------------------------------------------------


class Entry:
    def __init__(self, widget: tk.Misc, path: str, converter: str) -> None:
        self.widget, self.path, self.converter = widget, path, converter
        self.object_seen: Any = MISSING  # the object's value as last pushed or pulled
        self.problem = ""


class Binder:
    """The bindings of one form."""

    def __init__(self, form: tk.Misc) -> None:
        self.form = form
        self.model: Any = None
        self.entries: list[Entry] = []
        self.expressions: list[Expression] = []
        self._busy = False
        self._poll_job: str | None = None
        self._closed = False
        self._watched: set[int] = set()
        self.on_model_changed: list[Callable[[], None]] = []
        form.bind("<Destroy>", self._destroyed, add="+")

    # -- binding controls ------------------------------------------------------------------

    def add(self, widget: tk.Misc, path: str, converter: str = "auto") -> Entry:
        """Bind a control to an attribute path of the model."""
        split_path(path)
        if converter not in CONVERTERS:
            raise BindingError(f"Unknown converter {converter!r}; use one of {', '.join(CONVERTERS)}")
        entry = Entry(widget, path, converter)
        self.entries.append(entry)
        self._watch_widget(widget)
        if getattr(widget, "tkrad_problem", None) is None:
            widget.tkrad_conversion = lambda e=entry: e.problem  # type: ignore[attr-defined]
        if self.model is not None:
            self._push(entry)
        return entry

    def bind(self, model: Any) -> None:
        """Show ``model`` in the bound controls and keep both in step from now on (None unbinds)."""
        self.model = model
        for entry in self.entries:
            entry.object_seen = MISSING
            entry.problem = ""
        if model is not None:
            for entry in self.entries:
                self._push(entry)
            self._schedule()
        for callback in list(self.on_model_changed):
            callback()
        self.evaluate_all()

    def _watch_widget(self, widget: tk.Misc) -> None:
        if id(widget) in self._watched:
            return
        self._watched.add(id(widget))
        values.watch(widget, lambda w=widget: self._widget_changed(w))

    def _push(self, entry: Entry) -> None:
        """Object to control."""
        try:
            current = resolve(self.model, entry.path)
        except BindingError as error:
            self._report(error)
            return
        entry.object_seen = _snapshot(current)
        shown = to_control(current, entry.widget)
        self._busy = True
        try:
            values.write(entry.widget, shown)
        except (tk.TclError, ValueError) as error:
            self._report(BindingError(f"{entry.path!r}: the control cannot show {current!r}: {error}"))
        finally:
            self._busy = False
        entry.problem = ""
        self.evaluate_expressions_for(entry.widget)  # the control's own watchers were skipped while busy

    def _widget_changed(self, widget: tk.Misc) -> None:
        """Control to object."""
        if self._busy:
            return
        changed = False
        for entry in self.entries:
            if entry.widget is widget:
                changed |= self._pull(entry)
        self.evaluate_expressions_for(widget)
        if changed:
            self.evaluate_all()

    def _pull(self, entry: Entry) -> bool:
        if self.model is None:
            return False
        try:
            raw = values.read(entry.widget)
            current = resolve(self.model, entry.path)
        except (BindingError, tk.TclError, values.NoValue):
            return False
        try:
            converted = from_control(raw, entry.converter, current)
            entry.problem = ""
        except (ValueError, InvalidOperation, OverflowError):
            entry.problem = self._conversion_message(entry, current)
            return False
        validator = getattr(self.form, "validator", None)
        field = validator.field(entry.widget) if validator is not None else None
        if field is not None and field.problem():
            return False  # invalid input never reaches the object
        if converted == current and type(converted) is type(current):
            return False
        try:
            assign(self.model, entry.path, converted)
        except ValueError as error:  # the object's own setter refused it
            entry.problem = str(error) or self._conversion_message(entry, current)
            return False
        except BindingError as error:
            self._report(error)
            return False
        entry.object_seen = _snapshot(converted)
        return True

    @staticmethod
    def _conversion_message(entry: Entry, current: Any) -> str:
        chosen = converter_for(entry.converter, current)
        return {
            "int": "Enter a whole number.", "float": "Enter a number.", "decimal": "Enter a number.",
            "date": "Enter a date as year-month-day.", "datetime": "Enter a date and time as year-month-day hour:minute.",
            "bool": "Enter yes or no.", "duration": "Enter a duration, such as 1:30 or 1h 30m.",
        }.get(chosen, "This value cannot be used.")

    # -- the object changed ----------------------------------------------------------------

    def sync(self) -> None:
        """Look at the object now: controls follow changes made to it, expressions run again."""
        if self.model is None or self._closed:
            self.evaluate_changed()
            return
        for entry in self.entries:
            try:
                current = resolve(self.model, entry.path)
            except BindingError:
                continue
            if entry.object_seen is MISSING or current != entry.object_seen or type(current) is not type(entry.object_seen):
                self._push(entry)
        self.evaluate_changed()

    def refresh(self) -> None:
        """Push every value of the object into its control, even if nothing seems to have changed."""
        if self.model is not None:
            for entry in self.entries:
                self._push(entry)
        self.evaluate_all()

    def _schedule(self) -> None:
        if self._poll_job is None and not self._closed:
            self._poll_job = self.form.after(POLL_MS, self._tick)

    def _tick(self) -> None:
        self._poll_job = None
        if self._closed or not self.form.winfo_exists():
            return
        try:
            self.sync()
        except Exception:  # noqa: BLE001 - a failing poll is reported, and polling goes on
            values.report_error(self.form)
        if self.model is not None or self.expressions:
            self._schedule()

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self.form:
            self._closed = True
            if self._poll_job is not None:
                try:
                    self.form.after_cancel(self._poll_job)
                except tk.TclError:
                    pass
                self._poll_job = None

    def _report(self, error: Exception) -> None:
        try:
            raise error
        except BindingError:
            values.report_error(self.form)

    # -- expressions ------------------------------------------------------------------------

    def expression(self, widget: tk.Misc, prop: str, source: str) -> Expression:
        """Make ``enabled`` or ``visible`` of a control follow a Python expression."""
        found = Expression(widget, prop, source)
        self.expressions = [item for item in self.expressions if not (item.widget is widget and item.prop == prop)]
        self.expressions.append(found)
        return found

    def start(self) -> None:
        """Evaluate every expression once and start watching what they read."""
        self.evaluate_all()
        if self.expressions:
            self._schedule()

    def _namespace(self, recorder: Recorder) -> dict[str, Any]:
        return {
            "self": FormView(self.form, recorder, self),
            "model": ObjectView("", recorder, self) if self.model is not None else None,
        }

    def _evaluate(self, expression: Expression) -> None:
        if self.model is None and "model" in expression.code.co_names:
            return  # waits for bind(): a form starts before the program has an object to show
        recorder = Recorder()
        try:
            answer = bool(eval(expression.code, {"__builtins__": {}}, self._namespace(recorder)))  # noqa: S307
        except Exception as error:  # noqa: BLE001 - reported with the expression named, the control keeps its state
            message = f"{expression.widget.winfo_name()} {expression.prop} = {expression.source!r}: {type(error).__name__}: {error}"
            if message != expression.failed:
                expression.failed = message
                try:
                    raise ExpressionError(message) from error
                except ExpressionError:
                    values.report_error(self.form)
            expression.recorder = recorder
            self._watch_reads(recorder)
            return
        expression.failed = ""
        expression.recorder = recorder
        self._watch_reads(recorder)
        if answer is expression.last:
            return
        expression.last = answer
        if expression.prop == "enabled":
            values.set_enabled(expression.widget, answer, "expression")
        else:
            values.set_visible(expression.widget, answer)

    def _watch_reads(self, recorder: Recorder) -> None:
        for widget in recorder.widgets.values():
            if id(widget) not in self._watched:
                self._watched.add(id(widget))
                values.watch(widget, lambda w=widget: self._widget_changed(w))

    def evaluate_all(self) -> None:
        """Run every expression, and again while one expression's result changes what another reads."""
        for _ in range(MAX_PASSES):
            before = [item.last for item in self.expressions]
            for expression in list(self.expressions):
                self._evaluate(expression)
            if [item.last for item in self.expressions] == before:
                return
        raise ExpressionError("The expression bindings keep changing each other; check them for a loop")

    def evaluate_expressions_for(self, widget: tk.Misc) -> None:
        for expression in list(self.expressions):
            if id(widget) in expression.recorder.widgets:
                self._evaluate(expression)

    def evaluate_changed(self) -> None:
        """Run the expressions that read a value of the model which is not what they saw."""
        for expression in list(self.expressions):
            if self.model is None:
                if expression.recorder.objects:
                    self._evaluate(expression)
                continue
            for path, seen in list(expression.recorder.objects.items()):
                try:
                    now = resolve(self.model, path)
                except BindingError:
                    now = MISSING
                if now is MISSING or now != seen or type(now) is not type(seen):
                    self._evaluate(expression)
                    break


def attach(form: tk.Misc) -> Binder:
    """The form's binder, made on first use."""
    found = getattr(form, "binder", None)
    if not isinstance(found, Binder):
        found = Binder(form)
        form.binder = found  # type: ignore[attr-defined]
    return found
