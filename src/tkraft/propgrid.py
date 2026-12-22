"""PropertyGrid: show and edit the attributes of a dict or an object with a typed editor for each. Standard library only.

    grid = PropertyGrid(parent)
    grid.load(settings)                      # a dict or an object: the fields are worked out from the values
    grid.load(person, fields=[Field("name"), Field("born", "date", category="Details"), Field("id", readonly=True)])
    grid.on_change = lambda name, value: print(name, value)

Types: ``text``, ``int``, ``float``, ``bool``, ``choice`` (needs ``choices``), ``colour``, ``font`` and ``date``.
Edits are written back to the target (``target[name] = value`` for a dict, ``setattr`` for an object) and
reported to ``on_change(name, value)``. A value the editor or the target refuses is put back and
reported to ``on_invalid(name, message)``. Fields with the same ``category`` are listed under one heading;
a ``readonly`` field is shown but cannot be edited.

The editors are ``LabeledEntry`` for text, ``NumberEntry`` for numbers, ``Switch`` for booleans,
``AutoCombobox`` for choices, ``ColorField``, ``PickerField`` for fonts and ``DateField``.
"""

from __future__ import annotations

import datetime
import math
import re
import tkinter as tk
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from tkinter import ttk
from typing import Any

from . import buttons as buttons
from . import ctl as ctl
from . import fieldbox as fieldbox
from . import fields as fields_module
from . import look as look
from . import pickers as pickers
from . import scroll as scroll

TYPES = ("text", "int", "float", "bool", "choice", "colour", "font", "date")
MAX_LABEL = 200
MAX_HEIGHT = 430  # about ten rows; a grid with more of them scrolls


@dataclass
class Field:
    """One row of the grid. ``name`` is the key or attribute; ``label`` defaults to the name."""

    name: str
    type: str = "text"
    label: str = ""
    category: str = ""
    choices: tuple[str, ...] = ()
    readonly: bool = False
    value: Any = None  # the starting value when the grid has no target
    minimum: float | None = None
    maximum: float | None = None

    @classmethod
    def of(cls, item: Any) -> Field:
        """A Field from a Field or from a dict such as the property sheet stores (``choices`` may be comma separated text)."""
        if isinstance(item, Field):
            field = item
        elif isinstance(item, Mapping):
            unknown = set(item) - {"name", "type", "label", "category", "choices", "readonly", "value", "minimum", "maximum"}
            if unknown:
                raise ValueError(f"a field has no {sorted(unknown)[0]!r}")
            field = cls(**{key: value for key, value in item.items() if key != "choices"})
            field.choices = tuple(ctl.text_list(item.get("choices", ()), "choices"))
        else:
            raise ValueError(f"a field must be a Field or a dict, not {item!r}")
        if not isinstance(field.name, str) or not field.name or "\n" in field.name:
            raise ValueError(f"a field needs a name: {field.name!r}")
        if field.type not in TYPES:
            raise ValueError(f"field {field.name!r}: type must be one of {', '.join(TYPES)}, not {field.type!r}")
        if field.type == "choice" and not field.choices:
            raise ValueError(f"field {field.name!r}: a choice needs choices")
        if len(str(field.label)) > MAX_LABEL or len(str(field.category)) > MAX_LABEL:
            raise ValueError(f"field {field.name!r}: the label and category are at most {MAX_LABEL} characters")
        field.choices = tuple(str(choice) for choice in field.choices)
        return field


def coerce(field: Field, value: Any) -> Any:
    """``value`` as the field's type, or ValueError saying why not."""
    kind = field.type
    if kind == "bool":
        if isinstance(value, str):
            return ctl.truthy(value)
        return bool(value)
    if kind == "int":
        if isinstance(value, bool):
            raise ValueError("a whole number is needed")
        if value is None:
            raise ValueError("a whole number is needed")
        try:
            number = int(value)
        except (TypeError, ValueError, OverflowError):  # OverflowError: infinity
            raise ValueError(f"{value!r} is not a whole number") from None
        if not isinstance(value, str) and number != value:
            raise ValueError(f"{value!r} is not a whole number")
        return _in_range(field, number)
    if kind == "float":
        if isinstance(value, bool):
            raise ValueError("a number is needed")
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{value!r} is not a number") from None
        if not math.isfinite(number):
            raise ValueError("the number must be finite")
        return _in_range(field, number)
    if kind == "choice":
        if str(value) not in field.choices:
            raise ValueError(f"{value!r} is not one of {', '.join(field.choices)}")
        return str(value)
    if kind == "date":
        if isinstance(value, datetime.datetime):
            return value.date()
        if isinstance(value, datetime.date):
            return value
        try:
            return datetime.date.fromisoformat(str(value))
        except ValueError:
            raise ValueError(f"{value!r} is not a date (use year-month-day)") from None
    text = "" if value is None else str(value)
    if kind == "colour" and text:
        probe = tk._default_root  # type: ignore[attr-defined]
        if probe is not None:
            try:
                probe.winfo_rgb(text)
            except tk.TclError:
                raise ValueError(f"{text!r} is not a colour") from None
        elif not re.fullmatch(r"#(?:[0-9a-fA-F]{3}){1,4}|[A-Za-z][A-Za-z ]*", text):  # no Tk yet (the IDE checking a form): the shapes Tk accepts
            raise ValueError(f"{text!r} is not a colour")
    return text


def _in_range(field: Field, number: Any) -> Any:
    if field.minimum is not None and number < field.minimum:
        raise ValueError(f"{number:g} is below the minimum {field.minimum:g}")
    if field.maximum is not None and number > field.maximum:
        raise ValueError(f"{number:g} is above the maximum {field.maximum:g}")
    return number


def infer_fields(target: Any) -> list[Field]:
    """Fields for the simple values (text, numbers, booleans, dates) of a dict or an object."""
    if isinstance(target, Mapping):
        pairs = list(target.items())
    else:
        try:
            pairs = list(vars(target).items())
        except TypeError:
            pairs = [(name, getattr(target, name, None)) for name in dir(target) if not name.startswith("_")]
    found: list[Field] = []
    for name, value in pairs:
        if not isinstance(name, str) or name.startswith("_") or callable(value):
            continue
        kind = "bool" if isinstance(value, bool) else "int" if isinstance(value, int) else "float" if isinstance(value, float) else \
            "date" if isinstance(value, datetime.date) and not isinstance(value, datetime.datetime) else "text" if isinstance(value, str) else ""
        if kind:
            found.append(Field(name, kind, label=name.replace("_", " ").capitalize()))
    return found


class _Row:
    def __init__(self, field: Field, label: tk.Label, editor: tk.Misc, read: Callable[[], Any], write: Callable[[Any], None]) -> None:
        self.field, self.label, self.editor, self.read, self.write = field, label, editor, read, write


class PropertyGrid(look.StateOption, look.Watchable, tk.Frame):
    """The grid. ``value`` is a dict of the current values by field name."""

    on_invalid: Callable[[str, str], Any] | None = None

    def __init__(self, master: tk.Misc, fields: Iterable[Any] = (), target: Any = None, label_width: int = 140, state: str = "normal", **options: Any) -> None:
        self._check_state(state)
        super().__init__(master, borderwidth=0, takefocus=0, **options)
        self._init_watch()
        self.on_change = None  # (name, value)
        self._init_state(state)
        self.backing = fieldbox.Edge(self)
        self.label_width = ctl.whole(label_width, "label_width", 40, 1000)
        self._override: dict[str, str] | None = None
        self.design_size = False
        self._rows: dict[str, _Row] = {}
        self._headers: list[tk.Label] = []
        self._strips: list[fieldbox.Edge] = []
        self._rules: list[tk.Frame] = []
        self._values: dict[str, Any] = {}
        self._target: Any = None
        self._fields: list[Field] = []
        self._busy = False
        self.scroller = scroll.ScrollFrame(self, scrollbars="vertical", fit_width=True, borderwidth=0, highlightthickness=0)
        self.scroller.pack(fill="both", expand=True, padx=look.px(self, 3), pady=look.px(self, 3))
        self.body = self.scroller.body
        self.body.columnconfigure(0, minsize=look.px(self, self.label_width))
        self.body.columnconfigure(1, weight=1)
        look.follow(self, self.restyle)
        self.load(target, list(fields) or None)

    # -- loading -------------------------------------------------------------------------------------

    def load(self, target: Any = None, fields: Iterable[Any] | None = None) -> None:
        """Show ``target`` (a dict or an object; None shows the fields' own values) with ``fields`` (worked out from
        the target's values when not given)."""
        chosen = [Field.of(item) for item in fields] if fields else (infer_fields(target) if target is not None else [])
        names = [field.name for field in chosen]
        if len(set(names)) != len(names):
            raise ValueError("a field name appears twice")
        self._target, self._fields = target, chosen
        self._values = {}
        for field in chosen:
            try:
                found = self._read(field)
                blank = found is None and field.type == "int"  # shown as an empty box until a number is typed
                self._values[field.name] = None if blank else coerce(field, found)
            except (KeyError, AttributeError) as error:
                raise ValueError(f"the target has no {field.name!r}") from error
        self._rebuild()

    def _read(self, field: Field) -> Any:
        if self._target is None:
            return field.value if field.value is not None else self._blank(field)
        if isinstance(self._target, Mapping):
            return self._target[field.name]
        return getattr(self._target, field.name)

    @staticmethod
    def _blank(field: Field) -> Any:
        return {"int": 0, "float": 0.0, "bool": False, "choice": field.choices[0] if field.choices else "", "date": datetime.date.today()}.get(field.type, "")

    def _store(self, field: Field, value: Any) -> None:
        target = self._target
        if target is None:
            return
        if isinstance(target, Mapping):
            target[field.name] = value  # type: ignore[index]
        else:
            setattr(target, field.name, value)

    @property
    def fields(self) -> list[Field]:
        return list(self._fields)

    @property
    def value(self) -> dict[str, Any]:
        return dict(self._values)

    @value.setter
    def value(self, values: Mapping[str, Any]) -> None:
        for name, new in values.items():
            self.set_value(name, new)

    def set_value(self, name: str, value: Any) -> None:
        """Change one field as an edit would: written to the target and reported."""
        row = self._rows.get(name)
        if row is None:
            raise KeyError(f"there is no field {name!r}")
        self._commit(row, value)

    # -- editing -------------------------------------------------------------------------------------

    def _commit(self, row: _Row, raw: Any) -> None:
        if self._busy or not self.enabled or row.field.readonly:
            return
        field = row.field
        try:
            value = coerce(field, raw)
            if value == self._values[field.name] or (field.type == "colour" and self._same_colour(value, self._values[field.name])):
                return
            self._store(field, value)
        except (ValueError, TypeError, AttributeError) as error:
            self._reject(row, str(error))
            return
        self._values[field.name] = value
        if row.read() != value:  # an editor that has it already may be in the middle of a word
            self._show(row, value)
        self._notify(field.name, value)

    def _same_colour(self, one: str, other: str) -> bool:
        """The colour editor writes ``red`` as #ff0000: that is no edit."""
        return pickers.as_colour(self, one) == pickers.as_colour(self, other)

    def _reject(self, row: _Row, message: str) -> None:
        self._show(row, self._values[row.field.name])
        if self.on_invalid is not None:
            self.on_invalid(row.field.name, message)

    def _notify(self, name: str, value: Any) -> None:
        for callback in list(self._watchers):
            callback()
        if self.on_change is not None:
            self.on_change(name, value)

    def _show(self, row: _Row, value: Any) -> None:
        self._busy = True
        try:
            row.write(value)
        finally:
            self._busy = False

    # -- building the rows -------------------------------------------------------------------------------

    def _rebuild(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        self._rows, self._headers, self._strips, self._rules = {}, [], [], []
        edge, space = look.px(self, 12), look.px(self, 4)
        grid_row = 0
        for category in dict.fromkeys(field.category for field in self._fields):
            if category:
                strip = tk.Frame(self.body, borderwidth=0)
                strip.grid(row=grid_row, column=0, columnspan=2, sticky="ew", padx=space, pady=space)
                self._strips.append(fieldbox.Edge(strip, radius=6))
                header = tk.Label(strip, text=category, anchor="w", padx=0, borderwidth=0)
                header.pack(fill="x", padx=(edge - space, 0), pady=look.px(self, 6))
                self._headers.append(header)
                grid_row += 1
            for place, field in enumerate(item for item in self._fields if item.category == category):
                if place or (grid_row and not category):
                    rule = tk.Frame(self.body, height=look.px(self, 1), borderwidth=0)
                    rule.grid(row=grid_row, column=0, columnspan=2, sticky="ew", padx=edge)
                    self._rules.append(rule)
                    grid_row += 1
                label = tk.Label(self.body, text=field.label or field.name, anchor="w", borderwidth=0, padx=0)
                label.grid(row=grid_row, column=0, sticky="ew", padx=(edge, look.px(self, 8)), pady=space)
                editor, read, write = self._editor(field)
                editor.grid(row=grid_row, column=1, sticky="w" if field.type == "bool" else "ew", padx=(0, look.px(self, 8)), pady=space)
                row = _Row(field, label, editor, read, write)
                self._rows[field.name] = row
                self._wire(row)
                self._show(row, self._values[field.name])
                grid_row += 1
        self.restyle()
        self._ask_for_room()
        self.scroller.refresh()

    def _editor(self, field: Field) -> tuple[tk.Misc, Callable[[], Any], Callable[[Any], None]]:
        kind, state = field.type, "normal" if self.enabled and not field.readonly else "disabled"
        editor: Any
        if kind == "bool":
            editor = buttons.Switch(self.body, state=state, width=look.px(self, 44), height=look.px(self, fieldbox.HEIGHT))
        elif kind == "choice":
            editor = pickers.AutoCombobox(self.body, items=list(dict.fromkeys(field.choices)), state=state, width=4)
        elif kind in ("int", "float"):
            editor = fields_module.NumberEntry(self.body, mode="integer" if kind == "int" else "decimal", justify="left", state=state, width=4)
        elif kind == "colour":
            editor = pickers.ColorField(self.body, state=state, width=4)
        elif kind == "font":
            editor = fields_module.PickerField(self.body, mode="font", state=state, width=4)
        elif kind == "date":
            editor = pickers.DateField(self.body, mode="date", state=state, width=4)
        else:
            editor = fields_module.LabeledEntry(self.body, clear_button=False, state="readonly" if self.enabled and field.readonly else state, width=4)
        return editor, lambda: editor.value, lambda value: setattr(editor, "value", value)

    def _wire(self, row: _Row) -> None:
        field, editor = row.field, row.editor
        if field.readonly or not self.enabled:
            return
        if field.type in ("bool", "choice"):
            editor.watch(lambda: self._commit(row, row.read()))  # type: ignore[attr-defined]
            return
        if field.type in ("date", "colour", "font"):  # these also change through their panel or dialog
            editor.watch(lambda: self._picked(row))  # type: ignore[attr-defined]
        for sequence in ("<Return>", "<KP_Enter>", "<FocusOut>"):
            editor.entry.bind(sequence, lambda _e: self._typed(row), add="+")  # type: ignore[attr-defined]

    def _picked(self, row: _Row) -> None:
        """The value changed: take it at once, unless the user is typing it."""
        typing = str(self.tk.call("focus")) == str(row.editor.entry) and not getattr(row.editor, "is_open", False)  # type: ignore[attr-defined]
        if row.read() is not None and (row.field.type == "date" or not typing):
            self._commit(row, row.read())

    def _typed(self, row: _Row) -> None:
        """Enter was pressed or the editor was left."""
        problem = getattr(row.editor, "error", "")
        if problem:
            self._reject(row, problem)
        elif row.field.type != "date" or row.read() is not None:
            self._commit(row, row.read())

    # -- state and look --------------------------------------------------------------------------------

    def configure(self, cnf: Any = None, **options: Any) -> Any:  # type: ignore[override]
        result = super().configure(cnf, **options)
        if {"width", "height"} & {*options, *(cnf if isinstance(cnf, dict) else ())}:
            self._ask_for_room()
        return result

    config = configure  # type: ignore[assignment]

    def _ask_for_room(self) -> None:
        """Ask for the size of the rows, up to a limit, or for the ``width`` and ``height`` that were set."""
        self.body.update_idletasks()
        edge = 2 * look.px(self, 3)
        width, height = int(str(self.cget("width"))), int(str(self.cget("height")))
        self.scroller.configure(width=max(1, width - edge) if width else self.body.winfo_reqwidth(),
                                height=max(1, height - edge) if height else max(1, min(self.body.winfo_reqheight(), look.px(self, MAX_HEIGHT))))

    def _apply_enabled(self) -> None:
        self._rebuild()

    def apply_palette(self, colours: dict[str, str]) -> None:
        self._override = dict(colours)
        self.restyle()

    def use_design_size(self) -> None:
        self.design_size = True
        self.restyle()

    def restyle(self) -> None:
        if not fieldbox.alive(self):
            return
        palette = look.colours(self, self._override)
        surface = palette["surface"]
        font, bold = look.font(self), look.font(self, weight="bold")
        tk.Frame.configure(self, background=surface)
        self.backing.paint(surface, palette["border"], look.px(self, 1))
        for part in (self.scroller, self.body, self.scroller.canvas):
            part.configure(background=surface)
        for child in self.scroller.winfo_children():
            if isinstance(child, ttk.Scrollbar):
                fieldbox.paint_bar(child, surface)
        for strip in self._strips:
            strip.paint(palette["surface_alt"], palette["surface_alt"])
        for header in self._headers:
            header.configure(background=palette["surface_alt"], foreground=palette["text" if self.enabled else "text_disabled"], font=bold)
        for rule in self._rules:
            rule.configure(background=look.blend(self, surface, palette["border"], 0.7))
        for row in self._rows.values():
            row.label.configure(background=surface, foreground=palette["text" if self.enabled else "text_disabled"], font=font)
            row.editor.apply_palette(self._override or {})  # type: ignore[attr-defined]
