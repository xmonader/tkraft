"""Read, write and watch the value of a form control, and switch it on or off. Standard library only.

Validation, data binding and expression bindings all need the same four questions about a control:
what is its value, set its value, tell me when it changes, enable or hide it. This module answers
them for the controls of a generated form (Entry, Combobox, Spinbox, Text, Checkbutton, Scale, Label)
and for the TKRad field widgets, which have a ``value`` property and ``watch``/``unwatch`` methods.
"""

from __future__ import annotations

import re
import sys
import tkinter as tk
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation, localcontext
from tkinter import ttk
from typing import Any

Callback = Callable[[], None]

TEXT_VARIABLE_KINDS = frozenset({"Entry", "TEntry", "Spinbox", "TSpinbox", "TCombobox", "Combobox"})
WATCH_TAG = "_tkrad_watchers"


class NoValue(ValueError):
    """The control has no value that can be read or written this way."""


def has_own_value(widget: tk.Misc) -> bool:
    """TKRad field widgets carry their own typed ``value`` and a ``watch`` method."""
    return hasattr(type(widget), "value") and hasattr(widget, "watch")


def report_error(widget: tk.Misc, exc_info: Any = None) -> None:
    """Send the exception being handled the way a handler's exception goes: a window that is a Tk root
    has the method itself, a Toplevel or Frame uses its root's."""
    handler = getattr(widget, "report_callback_exception", None) or widget._root().report_callback_exception  # type: ignore[attr-defined]
    handler(*(exc_info or sys.exc_info()))


def _variable_name(widget: tk.Misc, option: str) -> str:
    try:
        return str(widget.cget(option))
    except tk.TclError:
        return ""


def widget_class(widget: tk.Misc) -> str:
    return str(widget.winfo_class())


def read(widget: tk.Misc) -> Any:
    """The control's value: text for entries, a bool for a check button, a number for a scale."""
    if has_own_value(widget):
        return widget.value  # type: ignore[attr-defined]
    name = widget_class(widget)
    if name in TEXT_VARIABLE_KINDS:
        variable = _variable_name(widget, "textvariable")
        return str(widget.tk.globalgetvar(variable)) if variable else _entry_text(widget)
    if name == "Text":
        return widget.get("1.0", "end-1c")  # type: ignore[attr-defined]
    if name in {"Checkbutton", "TCheckbutton"}:
        variable = _variable_name(widget, "variable")
        return _is_checked(widget, variable) if variable else False
    if name in {"Scale", "TScale"}:
        return float(widget.get())  # type: ignore[attr-defined]
    if name in {"Label", "TLabel", "Button", "TButton"}:
        return str(widget.cget("text"))
    raise NoValue(f"A {name} has no value that can be read")


def _entry_text(widget: tk.Misc) -> str:
    return str(widget.get())  # type: ignore[attr-defined]


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in {"", "0", "false", "no", "off"}
    return bool(value)


def _is_checked(widget: tk.Misc, variable: str) -> bool:
    held = widget.tk.globalgetvar(variable)
    text = str(int(held)) if isinstance(held, bool) else str(held)
    if text == str(widget.cget("onvalue")):
        return True
    return text != str(widget.cget("offvalue")) and _truthy(held)


def write(widget: tk.Misc, value: Any) -> None:
    """Set the control's value; watchers are told through the variable or the widget itself."""
    if has_own_value(widget):
        widget.value = value  # type: ignore[attr-defined]
        return
    name = widget_class(widget)
    if name in TEXT_VARIABLE_KINDS:
        variable = _variable_name(widget, "textvariable")
        text = "" if value is None else str(value)
        if variable:
            widget.tk.globalsetvar(variable, text)
        else:
            widget.delete(0, "end")  # type: ignore[attr-defined]
            widget.insert(0, text)  # type: ignore[attr-defined]
    elif name == "Text":
        state = str(widget.cget("state"))
        widget.configure(state="normal")
        widget.delete("1.0", "end")  # type: ignore[attr-defined]
        widget.insert("1.0", "" if value is None else str(value))  # type: ignore[attr-defined]
        widget.configure(state=state)
        _notify(widget)
    elif name in {"Checkbutton", "TCheckbutton"}:
        variable = _variable_name(widget, "variable")
        if variable:
            widget.tk.globalsetvar(variable, str(widget.cget("onvalue" if _truthy(value) else "offvalue")))
    elif name in {"Scale", "TScale"}:
        widget.set(float(value))  # type: ignore[attr-defined]
    elif name in {"Label", "TLabel"}:
        widget.configure(text="" if value is None else str(value))
    else:
        raise NoValue(f"A {name} has no value that can be written")


def _watchers(widget: tk.Misc) -> list[Callback]:
    found = getattr(widget, WATCH_TAG, None)
    if found is None:
        found = []
        setattr(widget, WATCH_TAG, found)
    return found


def _notify(widget: tk.Misc) -> None:
    for callback in list(getattr(widget, WATCH_TAG, ())):
        callback()


def _notify_if_alive(widget: tk.Misc) -> None:
    if widget.winfo_exists():
        _notify(widget)


def watch(widget: tk.Misc, callback: Callback) -> None:
    """Call ``callback()`` whenever the control's value changes (typing, setting, or a variable write)."""
    if has_own_value(widget):
        widget.watch(callback)  # type: ignore[attr-defined]
        return
    first = not hasattr(widget, WATCH_TAG)
    _watchers(widget).append(callback)
    if not first:
        return
    name = widget_class(widget)
    option = (
        "textvariable" if name in TEXT_VARIABLE_KINDS
        else "variable" if name in {"Checkbutton", "TCheckbutton", "Scale", "TScale"} else ""
    )
    variable = _variable_name(widget, option) if option else ""
    if variable:
        command = widget.register(lambda *_args: _notify(widget))
        widget.tk.call("trace", "add", "variable", variable, "write", command)

        def forget(event: tk.Event) -> None:  # the variable may outlive the widget, whose command goes with it
            if event.widget is widget:
                try:
                    widget.tk.call("trace", "remove", "variable", variable, "write", command)
                except tk.TclError:
                    pass  # the variable went first

        widget.bind("<Destroy>", forget, add="+")
        return
    if name == "Text":
        for sequence in ("<KeyRelease>", "<<Paste>>", "<<Cut>>", "<<Undo>>", "<<Redo>>"):
            widget.bind(sequence, lambda _event: widget._root().after_idle(_notify_if_alive, widget), add="+")
    elif name in {"Scale", "TScale"}:
        own = str(widget.cget("command"))  # a scale made without a variable: its command is the only news

        def moved(position: str) -> None:
            if own:
                widget.tk.call("uplevel", "#0", own, position)
            _notify(widget)

        widget.configure(command=moved)
    elif name in TEXT_VARIABLE_KINDS:
        widget.bind("<KeyRelease>", lambda _event: _notify(widget), add="+")


def unwatch(widget: tk.Misc, callback: Callback) -> None:
    if has_own_value(widget):
        widget.unwatch(callback)  # type: ignore[attr-defined]
        return
    watchers = getattr(widget, WATCH_TAG, None)
    if watchers and callback in watchers:
        watchers.remove(callback)


# -- enabled and visible -----------------------------------------------------------------------


def set_enabled(widget: tk.Misc, enabled: bool, reason: str = "") -> None:
    """Enable or disable a control; a container passes it on to what it holds.

    With a ``reason`` ("validation", "expression") the control stays disabled while any reason still
    blocks it, so a button that an expression enables is still disabled by an invalid field. What a
    container passes down is a reason of its own, so a control inside keeps its other reasons."""
    if reason:
        blocked: set[str] = widget.__dict__.setdefault("_tkrad_blocked", set())
        if enabled:
            blocked.discard(reason)
        else:
            blocked.add(reason)
        enabled = not blocked
    if hasattr(widget, "set_enabled"):
        widget.set_enabled(enabled)
        return
    if isinstance(widget, ttk.Widget):
        widget.state(["!disabled"] if enabled else ["disabled"])
        return
    options = widget.keys() if hasattr(widget, "keys") else []
    if "state" in options:
        switch_state(widget, enabled)
        return
    for child in widget.winfo_children():
        set_enabled(child, enabled, f"in:{widget}")


def switch_state(widget: tk.Misc, enabled: bool) -> None:
    """Set the ``state`` option; a read-only control is read-only again after it was disabled."""
    state = str(widget.cget("state"))
    if not enabled:
        if state != "disabled":
            widget._tkrad_readonly = state == "readonly"  # type: ignore[attr-defined]
        widget.configure(state="disabled")
    elif state == "disabled":
        widget.configure(state="readonly" if getattr(widget, "_tkrad_readonly", False) else "normal")
        widget._tkrad_readonly = False  # type: ignore[attr-defined]  # the program may change it before the next time
    placeholder = getattr(widget, "_tkrad_placeholder", None)
    if placeholder is not None:
        placeholder.refresh()  # its background is the one the entry shows in this state


def is_enabled(widget: tk.Misc) -> bool:
    if hasattr(widget, "set_enabled") and hasattr(widget, "enabled"):
        return bool(widget.enabled)
    if isinstance(widget, ttk.Widget):
        return not widget.instate(["disabled"])
    try:
        return str(widget.cget("state")) != "disabled"
    except tk.TclError:
        return True


def set_visible(widget: tk.Misc, visible: bool) -> None:
    """Show or hide a control, remembering how its geometry manager placed it (and, for pack, where in the row)."""
    hidden: tuple[str, dict[str, Any], list[tk.Misc]] | None = getattr(widget, "_tkrad_hidden", None)
    if visible:
        if hidden is None:
            return
        manager, info, later = hidden
        widget._tkrad_hidden = None  # type: ignore[attr-defined]
        if not info["in"].winfo_exists():
            info = {key: value for key, value in info.items() if key != "in"}
        if manager == "pack":
            container = info.get("in", widget.master)
            neighbour = next(
                (
                    item for item in later
                    if item.winfo_exists() and item.winfo_manager() == "pack" and item.pack_info()["in"] is container
                ),
                None,
            )
            if neighbour is not None:
                info = {**info, "before": neighbour}
        getattr(widget, manager)(**info)
        return
    if hidden is not None:
        return
    manager = widget.winfo_manager()
    if manager not in {"place", "pack", "grid"}:
        return
    info = dict(getattr(widget, f"{manager}_info")())
    later: list[tk.Misc] = []
    if manager == "pack":
        slaves = info["in"].pack_slaves()
        later = slaves[slaves.index(widget) + 1 :] if widget in slaves else []
    forget = {"place": "place_forget", "pack": "pack_forget", "grid": "grid_forget"}[manager]
    widget._tkrad_hidden = (manager, info, later)  # type: ignore[attr-defined]
    getattr(widget, forget)()


def is_visible(widget: tk.Misc) -> bool:
    return getattr(widget, "_tkrad_hidden", None) is None


# -- numbers -------------------------------------------------------------------------------------

_NOISE = re.compile(r"[\s\u00a0'_$\u20ac\u00a3\u00a5%]")
_NUMBER_CHARACTERS = re.compile(r"[\d.,+\-()]+")


def parse_number(text: str, decimals: int | None = None) -> Decimal | None:
    """Read a number the way a person typed it, whatever their country writes it like.

    Returns None for empty text and raises ``ValueError`` for text that is not a number. Spaces,
    apostrophes, underscores, currency signs and a percent sign are ignored, ``(12.50)`` is negative.
    When both ``.`` and ``,`` appear, the one typed last is the decimal mark ("1,234.56" and
    "1.234,56" are both 1234.56). A mark that appears more than once is a thousands mark. A single
    mark followed by exactly three digits is a thousands mark when the field takes fewer than three
    decimals ("1.234" in a whole-number field is 1234), otherwise it is the decimal mark.
    """
    if text is None or not str(text).strip():
        return None
    cleaned = _NOISE.sub("", str(text).replace("\u2212", "-"))
    if not _NUMBER_CHARACTERS.fullmatch(cleaned) or not any(character.isdigit() for character in cleaned):
        raise ValueError(f"{text!r} is not a number")
    negative = cleaned.startswith("-") or (cleaned.startswith("(") and cleaned.endswith(")"))
    if cleaned[:1] in "+-":
        cleaned = cleaned[1:]
    elif cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = cleaned[1:-1]
    if any(character in cleaned for character in "+-()"):
        raise ValueError(f"{text!r} is not a number")
    decimal_mark = ""
    if "." in cleaned and "," in cleaned:
        decimal_mark = "." if cleaned.rindex(".") > cleaned.rindex(",") else ","
    else:
        mark = "." if "." in cleaned else "," if "," in cleaned else ""
        if mark and cleaned.count(mark) == 1:
            head, tail = cleaned.split(mark)
            looks_grouped = len(tail) == 3 and head.isdigit() and len(head) <= 3 and head != "0"
            fewer = decimals is not None and decimals < 3
            if mark == "," and decimals is None:
                decimal_mark = "" if looks_grouped else ","
            elif looks_grouped and fewer:
                decimal_mark = ""
            else:
                decimal_mark = mark
        elif mark:
            decimal_mark = ""
    thousands = ({".", ","} - {decimal_mark}) if decimal_mark else {".", ","}
    whole, _, fraction = (cleaned.partition(decimal_mark) if decimal_mark else (cleaned, "", ""))
    if decimal_mark and any(character in thousands for character in fraction):
        raise ValueError(f"{text!r} is not a number")
    for mark in thousands:
        if mark in whole:
            groups = whole.split(mark)
            if not groups[0] or not all(len(group) == 3 for group in groups[1:]) or len(groups[0]) > 3:
                raise ValueError(f"{text!r} is not a number")
            whole = "".join(groups)
    if not whole.isdigit() and not (whole == "" and fraction.isdigit()):
        raise ValueError(f"{text!r} is not a number")
    if fraction and not fraction.isdigit():
        raise ValueError(f"{text!r} is not a number")
    if len(whole) + len(fraction) > MAX_DIGITS:
        raise ValueError(f"{text!r} has more than {MAX_DIGITS} digits")
    try:
        number = Decimal(f"{whole or '0'}.{fraction}" if fraction else whole or "0")
    except InvalidOperation:
        raise ValueError(f"{text!r} is not a number") from None
    return -number if negative else number


MAX_DIGITS = 40  # more digits than this is not a number a field takes
NUMBER_CONTEXT = Context(prec=2 * MAX_DIGITS)  # the default 28 digits is too few to round a long number


def round_number(value: Decimal | int | float, decimals: int) -> Decimal:
    """``value`` rounded half up to ``decimals`` places; a NaN, an infinity or a number too long to hold is a ValueError."""
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError(f"{value!r} is not a finite number")
    with localcontext(NUMBER_CONTEXT):
        try:
            return number.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
        except InvalidOperation:
            raise ValueError(f"{value!r} has too many digits") from None


def format_number(value: Decimal | int | float, decimals: int = 0, thousands: bool = False) -> str:
    """The text of a number with exactly ``decimals`` places (rounded half up), "." as the decimal mark."""
    exact = round_number(value, decimals)
    text = f"{exact:,.{decimals}f}" if thousands else f"{exact:.{decimals}f}"
    return text
