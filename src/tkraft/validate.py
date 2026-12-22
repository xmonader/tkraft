"""Validation rules, inline error messages and a form that cannot be accepted while it is invalid.

A form that has any validated field gets one ``Validator``. Each field carries rules: required,
a numeric range, a regular expression, and a custom function (the field's ``on_validate`` event).
A rule that fails shows its message next to the field. The rules run when the field loses focus
and when the form is submitted, and on every key only for a field set to ``validate_on = "key"``.
A message that is showing goes away as soon as the value is valid again.

A button can be tied to the form: ``guard(button, "disable")`` keeps it disabled until every field
is valid (checked quietly on every change, without showing messages), and ``guard(button, "refuse")``
shows all messages instead of running the button's command while a field is invalid.

Standard library only.
"""

from __future__ import annotations

import re
import sys
import tkinter as tk
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from . import fieldbox
from . import look as look
from . import theme as theme_api
from . import value as value_module

ERROR_COLOUR = "#c62828"
POSITIONS = ("below", "right")
TRIGGERS = ("focus_out", "key")

REQUIRED_MESSAGE = "This field is required."
PATTERN_MESSAGE = "This does not match the expected format."
NOT_A_NUMBER_MESSAGE = "Enter a number."
INCOMPLETE_MESSAGE = "Complete the value."


def is_blank(value: Any) -> bool:
    """Nothing entered: empty or white space text, no selection, None. A number or False is a value."""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, list | tuple | set | frozenset | dict):
        return not value
    return False


def as_number(value: Any) -> Decimal:
    """The number in a field value (text is read like a person typed it); ValueError when it is not one."""
    if isinstance(value, bool):
        raise ValueError("a yes or no is not a number")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int | float):
        return Decimal(str(value))
    parsed = value_module.parse_number(str(value))
    if parsed is None:
        raise ValueError("empty")
    return parsed


def _bound_text(number: Decimal | None) -> str:
    return "" if number is None else format(number.normalize(), "f")


def check_range(value: Any, minimum: Decimal | None, maximum: Decimal | None, message: str = "") -> str:
    """"" when ``value`` is a number inside the range, else the message to show."""
    try:
        number = as_number(value)
    except ValueError:
        return message or NOT_A_NUMBER_MESSAGE
    low, high = _bound_text(minimum), _bound_text(maximum)
    if minimum is not None and number < minimum:
        return message or (f"Enter a value from {low} to {high}." if maximum is not None else f"Must be at least {low}.")
    if maximum is not None and number > maximum:
        return message or (f"Enter a value from {low} to {high}." if minimum is not None else f"Must be at most {high}.")
    return ""


def parse_bound(text: Any) -> Decimal | None:
    """A range limit as typed in the inspector: a number or empty (no limit)."""
    if text is None or (isinstance(text, str) and not text.strip()):
        return None
    if isinstance(text, Decimal):
        return text
    return as_number(text)


def _with_descendants(widget: tk.Misc) -> list[tk.Misc]:
    found = [widget]
    for child in widget.winfo_children():
        found.extend(_with_descendants(child))
    return found


class Field:
    """The rules of one control, and the message it is showing."""

    def __init__(
        self,
        validator: Validator,
        widget: tk.Misc,
        *,
        required: bool = False,
        minimum: Any = None,
        maximum: Any = None,
        pattern: str = "",
        message: str = "",
        trigger: str = "focus_out",
        position: str = "below",
    ) -> None:
        if trigger not in TRIGGERS:
            raise ValueError(f"validate_on must be one of {', '.join(TRIGGERS)}, not {trigger!r}")
        if position not in POSITIONS:
            raise ValueError(f"error_position must be one of {', '.join(POSITIONS)}, not {position!r}")
        self.validator = validator
        self.widget = widget
        self.required = bool(required)
        self.minimum = parse_bound(minimum)
        self.maximum = parse_bound(maximum)
        self.pattern = re.compile(pattern) if pattern else None
        self.message = message
        self.trigger = trigger
        self.position = position
        self.shown = ""  # the text of the visible message
        self.touched = False  # validated at least once: from now on a change re-checks at once
        self._label: tk.Label | None = None
        self._reported = ""
        self._bindings: list[tuple[tk.Misc, str, str]] = []
        for target in _with_descendants(widget):  # a field made of several controls loses focus from any of them
            self._bind(target, "<FocusOut>", self._left)
        value_module.watch(widget, self._changed)
        self._bind(widget, "<Destroy>", self._destroyed)

    def _bind(self, target: tk.Misc, sequence: str, handler: Callable[[tk.Event], None]) -> None:
        self._bindings.append((target, sequence, target.bind(sequence, handler, add="+")))

    def release(self) -> None:
        """Stop checking the control and take the message away."""
        for target, sequence, identifier in self._bindings:
            look.unbind(target, sequence, identifier)
        self._bindings = []
        value_module.unwatch(self.widget, self._changed)
        if self.shown:
            self._outline(False)
        self._remove_label()

    def _remove_label(self) -> None:
        label, self._label, self.shown = self._label, None, ""
        if label is not None and label.winfo_exists():
            label.destroy()

    # -- the rules -----------------------------------------------------------------------

    @property
    def name(self) -> str:
        return str(self.widget.winfo_name())

    def problem(self) -> str:
        """The first rule the current value breaks, as a message; "" when it is valid."""
        try:
            value = value_module.read(self.widget)
        except tk.TclError:
            return ""  # the control is gone
        intrinsic = getattr(self.widget, "tkrad_problem", None)  # a number field that holds text that is not a number
        if callable(intrinsic) and (found := intrinsic()):
            return found
        conversion = getattr(self.widget, "tkrad_conversion", None)  # text a bound attribute cannot take
        if callable(conversion) and (found := conversion()):
            return found
        incomplete = getattr(self.widget, "tkrad_incomplete", None)  # a mask that is only partly filled
        if callable(incomplete) and incomplete():
            return INCOMPLETE_MESSAGE
        if is_blank(value):
            return (self.message or REQUIRED_MESSAGE) if self.required else ""
        if self.minimum is not None or self.maximum is not None:
            found = check_range(value, self.minimum, self.maximum, self.message)
            if found:
                return found
        if self.pattern is not None and not self.pattern.fullmatch(str(value)):
            return self.message or PATTERN_MESSAGE
        custom = getattr(self.widget, "on_validate", None)
        if custom is not None:
            return self._custom(custom, value)
        return ""

    def _custom(self, function: Callable[[Any], Any], value: Any) -> str:
        try:
            answer = function(value)
        except Exception as error:  # noqa: BLE001 - a failing user function is reported, and the field counts as invalid
            text = f"{type(error).__name__}: {error}"
            if text != self._reported:  # the form asks on every key; one dialog per distinct failure, not one per key
                self._reported = text
                self.validator.report(*sys.exc_info())
            return "This value could not be checked."
        self._reported = ""
        if answer is None or answer is True:
            return ""
        if answer is False:
            return self.message or "This value is not valid."
        return str(answer)

    # -- showing -------------------------------------------------------------------------

    def validate(self, show: bool = True) -> bool:
        """Check the field; with ``show`` the message appears (or disappears) next to it."""
        found = self.problem()
        if show:
            self.touched = True
            self._show(found)
        return not found

    def _show(self, text: str) -> None:
        self.shown = text
        self._outline(bool(text))
        if not text:
            if self._label is not None:
                self._label.place_forget()
            return
        label = self._ensure_label()
        label.configure(text=text)
        self._place(label)
        label.lift()

    def _outline(self, wrong: bool) -> None:
        """A field of this library shows a red outline; other widgets have the message alone."""
        if isinstance(self.widget, fieldbox.FieldBox) and self.widget.winfo_exists():
            self.widget.invalid = wrong

    def _ensure_label(self) -> tk.Label:
        if self._label is None or not self._label.winfo_exists():
            parent = self.widget.master
            self._label = tk.Label(parent, anchor="w", justify="left", wraplength=0, borderwidth=0, padx=0, pady=0)
            theme = theme_api.get(self.widget) if theme_api is not None else None
            if theme is not None:
                self._label.configure(font=theme.font("caption"))
                theme.bind(self._label, foreground="danger")
            else:
                self._label.configure(foreground=ERROR_COLOUR)
            self.restyle()
        return self._label

    def restyle(self) -> None:
        """Take the container's background (the label has no colour of its own)."""
        if self._label is None or not self._label.winfo_exists():
            return
        try:
            background = str(self.widget.master.cget("background"))
        except tk.TclError:  # a ttk container
            background = ""
            theme = theme_api.get(self.widget) if theme_api is not None else None
            if theme is not None:
                background = theme.colour("window")
        if background:
            self._label.configure(background=background)

    def _place(self, label: tk.Label) -> None:
        theme = theme_api.get(self.widget) if theme_api is not None else None
        px = theme.px if theme is not None else (lambda value: int(value))
        inset = self._inset()  # place() measures inside the border, the message belongs outside it
        if self.position == "right":
            label.place(in_=self.widget, relx=1.0, x=inset + px(8), rely=0.5, anchor="w")
        else:
            label.place(in_=self.widget, x=-inset, rely=1.0, y=inset + px(2), anchor="nw")

    def _inset(self) -> int:
        total = 0
        for option in ("borderwidth", "highlightthickness"):
            try:
                total += int(float(str(self.widget.cget(option))))
            except (tk.TclError, ValueError):
                pass
        return total

    # -- events --------------------------------------------------------------------------

    def _left(self, _event: object = None) -> None:
        if self.trigger == "focus_out":
            self.validator.check(self.widget, show=True)

    def _changed(self) -> None:
        if self.trigger == "key" or self.touched:
            self.validator.check(self.widget, show=True)
        self.validator.changed()

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self.widget:
            self._remove_label()
            self.validator.forget(self)


class Validator:
    """All the validated fields of one form."""

    def __init__(self, form: tk.Misc) -> None:
        self.form = form
        self.fields: list[Field] = []
        self._listeners: list[Callable[[], None]] = []
        self._guards: list[tuple[tk.Misc, str]] = []
        self._last_valid: bool | None = None
        look.follow(form, self.restyle)

    def report(self, kind: type, error: BaseException, trace: Any) -> None:
        """An exception in a custom rule goes the way a handler's exception goes (the error dialog and log)."""
        value_module.report_error(self.form, (kind, error, trace))

    def add(self, widget: tk.Misc, **rules: Any) -> Field:
        """Attach rules to a control: ``required``, ``minimum``, ``maximum``, ``pattern``, ``message``,
        ``trigger`` ("focus_out" or "key") and ``position`` ("below" or "right")."""
        added = Field(self, widget, **rules)
        existing = self.field(widget)
        if existing is not None:
            existing.release()
            self.fields = [item for item in self.fields if item is not existing]
        self.fields.append(added)
        if existing is not None:
            self.changed()
        return added

    def drop(self, widget: tk.Misc) -> None:
        """Remove the rules of a control, and the message it shows."""
        field = self.field(widget)
        if field is not None:
            field.release()
            self.fields = [item for item in self.fields if item is not field]
            self.changed()

    def forget(self, field: Field) -> None:
        """A control was destroyed. The form is asked again when idle, so not at all when it is closing."""
        if field in self.fields:
            self.fields = [item for item in self.fields if item is not field]
            look.later(self.form, self.changed)

    def field(self, widget: tk.Misc) -> Field | None:
        return next((item for item in self.fields if item.widget is widget), None)

    def check(self, widget: tk.Misc, show: bool = True) -> bool:
        field = self.field(widget)
        return True if field is None else field.validate(show)

    def validate_all(self, show: bool = True, focus: bool = True) -> bool:
        """Check every field (showing messages); the first invalid one gets the focus."""
        first_bad: Field | None = None
        for field in list(self.fields):
            if not field.validate(show) and first_bad is None:
                first_bad = field
        if first_bad is not None and show and focus:
            try:
                first_bad.widget.focus_set()
            except tk.TclError:
                pass
        self.changed()
        return first_bad is None

    @property
    def valid(self) -> bool:
        """Whether every field is valid right now. Nothing is shown."""
        return all(not field.problem() for field in self.fields)

    def errors(self) -> dict[str, str]:
        """The messages of the invalid fields, by widget path name."""
        return {field.name: found for field in self.fields if (found := field.problem())}

    def on_change(self, callback: Callable[[], None]) -> None:
        """Call ``callback()`` whenever the form turns valid or invalid."""
        self._listeners.append(callback)

    def changed(self) -> None:
        valid = self.valid
        for button, mode in self._guards:
            if mode == "disable":
                try:
                    value_module.set_enabled(button, valid, "validation")
                except tk.TclError:
                    continue
        if valid != self._last_valid:
            self._last_valid = valid
            for callback in list(self._listeners):
                callback()

    def restyle(self) -> None:
        for field in self.fields:
            field.restyle()

    def guard(self, button: tk.Misc, mode: str = "disable") -> None:
        """Tie a button to the form. ``"disable"``: disabled until every field is valid.
        ``"refuse"``: clicking it shows the messages and does not run its command while a field is invalid."""
        if mode not in {"disable", "refuse"}:
            raise ValueError("guard mode must be 'disable' or 'refuse'")
        self._guards.append((button, mode))
        if mode == "refuse":
            command = button.cget("command")
            original = self._resolve(button, command)

            def guarded() -> Any:
                if not self.validate_all(show=True):
                    return None
                return original() if original is not None else None

            button.configure(command=guarded)
        self.changed()

    @staticmethod
    def _resolve(button: tk.Misc, command: Any) -> Callable[[], Any] | None:
        if callable(command):
            return command
        if not command:
            return None
        return lambda: button.tk.call(str(command))


def attach(form: tk.Misc) -> Validator:
    """The form's validator, made on first use."""
    found = getattr(form, "validator", None)
    if not isinstance(found, Validator):
        found = Validator(form)
        form.validator = found  # type: ignore[attr-defined]
    return found
