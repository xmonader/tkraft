"""Text input behaviour for generated forms: placeholder text, input masks, number fields, and the
same wheel, right-click menu and select-all everywhere. Standard library only.

``Placeholder``       a grey hint over an empty Entry that is never part of its value.
``Mask``              a pattern such as ``(###) ###-####``; ``MaskedEntry`` types into one.
``NumberBehaviour``   what makes an Entry a number field (filter, paste, fixed decimals, range).
``install(root)``     Ctrl+A, the right-click Cut/Copy/Paste/Select all/Undo menu and the wheel,
                      for every Entry, Text, Spinbox and Combobox of the application.

Mask characters: ``#`` a digit, ``A`` a letter, ``*`` a letter or digit. A backslash makes the next
character literal. Everything else is a literal that is added as the user types past it.
"""

from __future__ import annotations

import re
import sys
import tkinter as tk
from collections.abc import Callable, Mapping
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any

from . import look as look
from . import theme as theme_api
from . import value as values

PLACEHOLDER_COLOUR = "#8a8f99"
INCOMPLETE_MESSAGE = "Complete the value."
NOT_A_NUMBER_MESSAGE = "Enter a number."


def _theme(widget: tk.Misc) -> Any:
    return theme_api.get(widget) if theme_api is not None else None


def _text_variable(entry: tk.Misc) -> tuple[str, bool]:
    """The name of the Tcl variable behind an Entry, made when it has none."""
    name = str(entry.cget("textvariable"))
    if name:
        return name, False
    variable = tk.StringVar(entry, value=str(entry.get()))  # type: ignore[attr-defined]
    entry.configure(textvariable=variable)
    entry._tkrad_variable = variable  # type: ignore[attr-defined]  # keep it alive
    return str(variable), True


def _get(entry: tk.Misc) -> str:
    name = str(entry.cget("textvariable"))
    return str(entry.tk.globalgetvar(name)) if name else str(entry.get())  # type: ignore[attr-defined]


def _set(entry: tk.Misc, text: str) -> None:
    name = str(entry.cget("textvariable"))
    if name:
        entry.tk.globalsetvar(name, text)
    else:
        entry.delete(0, "end")  # type: ignore[attr-defined]
        entry.insert(0, text)  # type: ignore[attr-defined]


# -- placeholder -------------------------------------------------------------------------------------


class Placeholder:
    """A hint shown over an empty, unfocused Entry. It is a label on top of the Entry, so the
    Entry's text and variable never contain it and ``get()`` is empty while the hint shows."""

    def __init__(self, entry: tk.Misc, text: str = "") -> None:
        self.entry = entry
        self._text = text
        self.label = tk.Label(entry, text=text, anchor="w", borderwidth=0, padx=0, pady=0, cursor="xterm")
        self._focused = False
        self._place()
        self.label.bind("<Button-1>", self._clicked)
        entry.bind("<FocusIn>", self._focus_in, add="+")
        entry.bind("<FocusOut>", self._focus_out, add="+")
        entry.bind("<Configure>", lambda _event: self.refresh(), add="+")
        entry.bind("<Destroy>", self._destroyed, add="+")
        values.watch(entry, self.refresh)
        look.follow(entry, self.refresh)
        self.refresh()

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, value: str) -> None:
        self._text = value
        self.label.configure(text=value)
        self.refresh()

    @property
    def showing(self) -> bool:
        return bool(self.label.winfo_manager())

    def _place(self) -> None:
        theme = _theme(self.entry)
        offset = theme.px(2) if theme is not None else 2
        self.label.place(x=self._inset() + offset, rely=0.5, anchor="w")
        self.label.place_forget()

    def _inset(self) -> int:
        total = 0
        for option in ("borderwidth", "highlightthickness"):
            try:
                total += int(float(str(self.entry.cget(option))))
            except (tk.TclError, ValueError):
                pass
        return total

    def refresh(self) -> None:
        """Show the hint when the Entry is empty and not focused; match the Entry's colours and font."""
        try:
            wanted = not _get(self.entry) and not self._focused
            self._paint()
            if wanted and not self.showing:
                theme = _theme(self.entry)
                offset = theme.px(2) if theme is not None else 2
                self.label.place(x=self._inset() + offset, rely=0.5, anchor="w")
                self.label.lift()
            elif not wanted and self.showing:
                self.label.place_forget()
        except tk.TclError:
            pass  # the Entry is going away

    def _paint(self) -> None:
        theme = _theme(self.entry)
        colour = theme.colour("text_muted") if theme is not None else PLACEHOLDER_COLOUR
        try:
            background = look.shown_background(self.entry)
        except tk.TclError:  # an entry class without these options
            background = str(self.entry.cget("background"))
        self.label.configure(foreground=colour, background=background, font=str(self.entry.cget("font")))

    def _clicked(self, _event: tk.Event) -> str:
        self.entry.focus_set()
        return "break"

    def _focus_in(self, _event: object) -> None:
        self._focused = True
        self.refresh()

    def _focus_out(self, _event: object) -> None:
        self._focused = False
        self.refresh()

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self.entry:
            self.label.destroy()


def attach_placeholder(entry: tk.Misc, text: str) -> Placeholder:
    """Give an Entry a placeholder (an empty text removes the hint)."""
    existing = getattr(entry, "_tkrad_placeholder", None)
    if existing is not None:
        existing.text = text
        return existing
    made = Placeholder(entry, text)
    entry._tkrad_placeholder = made  # type: ignore[attr-defined]
    return made


# -- masks -------------------------------------------------------------------------------------------

SLOT_KINDS = {"#": str.isdigit, "A": str.isalpha, "*": str.isalnum}


class Mask:
    """A pattern: some characters are slots the user types into, the rest is added for them."""

    def __init__(self, pattern: str) -> None:
        self.pattern = pattern
        self.cells: list[tuple[str, bool]] = []  # (character, is_slot)
        escaped = False
        for character in pattern:
            if escaped:
                self.cells.append((character, False))
                escaped = False
            elif character == "\\":
                escaped = True
            elif character in SLOT_KINDS:
                self.cells.append((character, True))
            else:
                self.cells.append((character, False))
        if escaped:
            raise ValueError("A mask cannot end with a backslash")
        self.slots = [index for index, (_, slot) in enumerate(self.cells) if slot]
        if not self.slots:
            raise ValueError(f"The mask {pattern!r} has no place to type into (use #, A or *)")

    def accepts(self, slot: int, character: str) -> bool:
        return len(character) == 1 and SLOT_KINDS[self.cells[self.slots[slot]][0]](character)

    def fits(self, raw: str) -> bool:
        return len(raw) <= len(self.slots) and all(self.accepts(i, c) for i, c in enumerate(raw))

    def render(self, raw: str) -> str:
        """The text for the typed characters: literals before a typed slot are added, nothing after the last."""
        text: list[str] = []
        used = 0
        for character, slot in self.cells:
            if used >= len(raw):
                break
            if slot:
                text.append(raw[used])
                used += 1
            else:
                text.append(character)
        return "".join(text)

    def parse(self, text: str) -> str:
        """The slot characters in ``text``, taken in order. Literals of the mask are skipped, and a
        character the next slot does not accept is dropped (so pasting "+1 555-1234" into a digits
        mask keeps the digits)."""
        aligned = self._aligned(text)
        if aligned is not None:
            return aligned
        raw: list[str] = []
        for character in text:
            if len(raw) >= len(self.slots):
                break
            if self.accepts(len(raw), character):
                raw.append(character)
        return "".join(raw)

    def _aligned(self, text: str) -> str | None:
        """The typed characters of a text that is laid out as the mask lays it out (every literal where
        the mask has it), or None. A literal that is also a digit, as in ``20##-##``, is not a typed one."""
        if len(text) > len(self.cells):
            return None
        raw: list[str] = []
        for (character, slot), found in zip(self.cells, text, strict=False):
            if slot:
                if not SLOT_KINDS[character](found):
                    return None
                raw.append(found)
            elif found != character:
                return None
        return "".join(raw)

    def complete(self, raw: str) -> bool:
        return len(raw) == len(self.slots)

    def caret_after(self, raw: str, slots_before: int) -> int:
        """The text position just after the first ``slots_before`` typed characters."""
        if slots_before <= 0:
            return 0
        return self.slots[slots_before - 1] + 1


class MaskedEntry:
    """Types into an Entry through a ``Mask``. The Entry's text is always the rendered mask."""

    def __init__(self, entry: tk.Misc, mask: str) -> None:
        self.entry = entry
        self.mask = Mask(mask)
        self._busy = False
        _text_variable(entry)
        self._normalize()
        entry.bind("<KeyPress>", self._key)  # an instance binding runs before the class binding it replaces by "break"
        entry.bind("<<Paste>>", self._paste)
        entry.bind("<<Cut>>", self._cut)
        entry.bind("<<Clear>>", self._clear)
        values.watch(entry, self._normalize)
        entry.tkrad_incomplete = self.incomplete  # type: ignore[attr-defined]

    @property
    def raw(self) -> str:
        return self.mask.parse(_get(self.entry))

    def incomplete(self) -> bool:
        raw = self.raw
        return bool(raw) and not self.mask.complete(raw)

    def _selection(self) -> tuple[int, int] | None:
        try:
            return int(self.entry.index("sel.first")), int(self.entry.index("sel.last"))
        except tk.TclError:
            return None

    def _slots_before(self, position: int, raw: str) -> int:
        return sum(1 for index in self.mask.slots[: len(raw)] if index < position)

    def _show(self, raw: str, caret_slots: int) -> None:
        self._busy = True
        try:
            _set(self.entry, self.mask.render(raw))
            self.entry.icursor(self.mask.caret_after(raw, caret_slots))
            self.entry.selection_clear()
        finally:
            self._busy = False

    def _normalize(self) -> None:
        if self._busy:
            return
        text = _get(self.entry)
        raw = self.mask.parse(text)
        rendered = self.mask.render(raw)
        if rendered != text:
            self._busy = True
            try:
                _set(self.entry, rendered)
            finally:
                self._busy = False

    def _edit(self, raw: str, replace: tuple[int, int] | None, position: int, insert: str) -> str | None:
        """The new raw text after replacing the selected slots and inserting ``insert``; None if it does not fit."""
        first = self._slots_before(replace[0], raw) if replace else self._slots_before(position, raw)
        last = self._slots_before(replace[1], raw) if replace else first
        new = raw[:first] + insert + raw[last:]
        return new if self.mask.fits(new) else None

    def _key(self, event: tk.Event) -> str | None:
        if str(self.entry.cget("state")) in {"readonly", "disabled"}:
            return None
        altgr_on_windows = sys.platform == "win32" and bool(event.state & 0x20000)  # AltGr arrives as Ctrl+Alt
        if event.state & 0x4 and not altgr_on_windows:
            return None  # a Ctrl chord is a shortcut, not typing
        raw = self.raw
        position = int(self.entry.index("insert"))
        selection = self._selection()
        if event.keysym in {"BackSpace", "Delete"}:
            if selection is not None:
                new = self._edit(raw, selection, position, "")
                caret = self._slots_before(selection[0], raw)
            else:
                before = self._slots_before(position, raw)
                if event.keysym == "BackSpace":
                    if before == 0:
                        return "break"
                    new, caret = raw[: before - 1] + raw[before:], before - 1
                else:
                    if before >= len(raw):
                        return "break"
                    new, caret = raw[:before] + raw[before + 1 :], before
            if new is None or not self.mask.fits(new):
                self.entry.bell()
                return "break"
            self._show(new, caret)
            return "break"
        character = event.char
        if not character or not character.isprintable():
            return None
        new = self._edit(raw, selection, position, character)
        if new is None:
            self.entry.bell()
            return "break"
        caret = (self._slots_before(selection[0], raw) if selection else self._slots_before(position, raw)) + 1
        self._show(new, caret)
        return "break"

    def _paste(self, _event: object = None) -> str:
        try:
            clip = self.entry.clipboard_get()
        except tk.TclError:
            return "break"
        pasted = self.mask.parse(clip)
        if not pasted:
            self.entry.bell()
            return "break"
        raw = self.raw
        position = int(self.entry.index("insert"))
        selection = self._selection()
        first = self._slots_before(selection[0], raw) if selection else self._slots_before(position, raw)
        last = self._slots_before(selection[1], raw) if selection else first
        merged = raw[:first] + pasted + raw[last:]
        merged = merged[: len(self.mask.slots)]
        if not self.mask.fits(merged):  # what follows no longer fits the slots: keep only the start
            merged = raw[:first] + pasted
            merged = merged[: len(self.mask.slots)]
            if not self.mask.fits(merged):
                self.entry.bell()
                return "break"
        self._show(merged, min(first + len(pasted), len(merged)))
        return "break"

    def _cut(self, _event: object = None) -> str:
        if self._selection() is not None:
            try:
                self.entry.clipboard_clear()
                self.entry.clipboard_append(self.entry.selection_get())
            except tk.TclError:
                pass
        return self._clear()

    def _clear(self, _event: object = None) -> str:
        selection = self._selection()
        if selection is None or str(self.entry.cget("state")) in {"readonly", "disabled"}:
            return "break"
        raw = self.raw
        new = self._edit(raw, selection, selection[0], "")
        if new is not None:
            self._show(new, self._slots_before(selection[0], raw))
        return "break"


def attach_mask(entry: tk.Misc, pattern: str) -> MaskedEntry:
    """Make an Entry type into a mask such as ``(###) ###-####``."""
    made = MaskedEntry(entry, pattern)
    entry._tkrad_mask = made  # type: ignore[attr-defined]
    return made


# -- numbers -----------------------------------------------------------------------------------------

MODES = ("integer", "decimal", "currency", "percent")
CURRENCY_SYMBOL = "$"
_ALLOWED_TYPING = set("0123456789.,- \u00a0'_")


BASES = {2: ("0b", "01", "b"), 10: ("", "0-9", ""), 16: ("0x", "0-9a-f", "x")}  # prefix, digits, letters to type
MAX_EXPRESSION = 200  # characters
MAX_NESTING = 30
MAX_POWER = 100
_OPERATOR_CHARACTERS = "+-*/^()\u00d7\u00f7\u2212"
_SPACING = re.compile(r"[\s\u00a0'_$\u20ac\u00a3\u00a5%]")  # what ``value.parse_number`` ignores as well
_UNIT_NAME = re.compile(r"[^\d\s+\-*/^().,'_$%\u00d7\u00f7\u2212\u20ac\u00a3\u00a5][^\s+\-*/^().,'_$%\u00d7\u00f7\u2212\u20ac\u00a3\u00a5]*")


class _CalculationError(ValueError):
    """Why a calculation has no result, in words for the user."""


class _Calculation:
    """Works out a text such as ``2 cm + 5 mm`` or ``(FF+1)*2`` with a small parser; nothing is evaluated as code.

    Every step is a pair of a number and whether it is a measure. A measure is held in the base unit, and a number
    without a unit that is added to one is read in the unit that the field shows."""

    def __init__(self, text: str, number: Callable[[str], Decimal], units: dict[str, Decimal], shown: Decimal,
                 base: int, operators: bool) -> None:
        if len(text) > MAX_EXPRESSION:
            raise _CalculationError("The text is too long.")
        prefix, digits, _letters = BASES[base]
        value = rf"(?:{prefix})?[{digits}]+" if prefix else r"\d[\d.,]*|[.,]\d+"
        names = "|".join(re.escape(name) for name in sorted(units, key=len, reverse=True))
        symbols = r"\*\*|[+\-*/^()\u00d7\u00f7\u2212]"
        kinds = f"(?P<number>(?i:{value}))|(?P<symbol>{symbols})" + (f"|(?P<unit>{names})" if names else "")
        cleaned = _SPACING.sub("", text)
        self.tokens: list[tuple[str, str]] = []
        at = 0
        while at < len(cleaned):
            found = re.compile(kinds).match(cleaned, at)
            if found is None:
                raise _CalculationError(NOT_A_NUMBER_MESSAGE)
            self.tokens.append((str(found.lastgroup), found[0]))
            at = found.end()
        self.number, self.units, self.shown, self.operators = number, units, shown, operators
        self.at = self.depth = 0
        self.limit = Decimal(10) ** values.MAX_DIGITS

    def result(self) -> Decimal:
        """The number in the unit that the field shows."""
        with localcontext(values.NUMBER_CONTEXT):
            try:
                number, measure = self._sum() if self.operators else self._factor()
                if self.at < len(self.tokens):
                    raise _CalculationError(NOT_A_NUMBER_MESSAGE)
                return number / self.shown if measure else number
            except ArithmeticError:  # what Decimal cannot do, such as zero to the power of zero
                raise _CalculationError(NOT_A_NUMBER_MESSAGE) from None

    def _take(self, *symbols: str) -> str:
        if self.at < len(self.tokens) and self.tokens[self.at][0] == "symbol" and self.tokens[self.at][1] in symbols:
            self.at += 1
            return self.tokens[self.at - 1][1]
        return ""

    def _bounded(self, number: Decimal) -> Decimal:
        if abs(number) >= self.limit:
            raise _CalculationError("The result is too large.")
        return number

    def _sum(self) -> tuple[Decimal, bool]:
        number, measure = self._product()
        while sign := self._take("+", "-", "\u2212"):
            other, other_measure = self._product()
            if measure != other_measure:
                number, other = (number, other * self.shown) if measure else (number * self.shown, other)
                measure = True
            number = self._bounded(number + other if sign == "+" else number - other)
        return number, measure

    def _product(self) -> tuple[Decimal, bool]:
        number, measure = self._factor()
        while sign := self._take("*", "/", "\u00d7", "\u00f7"):
            other, other_measure = self._factor()
            if sign in ("*", "\u00d7"):
                if measure and other_measure:
                    raise _CalculationError("Two measures cannot be multiplied.")
                number, measure = number * other, measure or other_measure
            else:
                if not other:
                    raise _CalculationError("Cannot divide by zero.")
                if other_measure and not measure:
                    raise _CalculationError("A number cannot be divided by a measure.")
                number, measure = number / other, measure and not other_measure
            number = self._bounded(number)
        return number, measure

    def _factor(self) -> tuple[Decimal, bool]:
        self.depth += 1
        if self.depth > MAX_NESTING:
            raise _CalculationError("The calculation is nested too deeply.")
        sign = self._take("+", "-", "\u2212")
        if sign:
            number, measure = self._factor()
            found = (number if sign == "+" else -number), measure
        else:
            found = self._power()
        self.depth -= 1
        return found

    def _power(self) -> tuple[Decimal, bool]:
        number, measure = self._atom()
        if not (self.operators and self._take("^", "**")):
            return number, measure
        power, power_measure = self._factor()
        if measure or power_measure:
            raise _CalculationError("A measure cannot be used in a power.")
        if abs(power) > MAX_POWER:
            raise _CalculationError("The power is too large.")
        if power != power.to_integral_value():
            raise _CalculationError("A power must be a whole number.")
        if not number and power < 0:
            raise _CalculationError("Cannot divide by zero.")
        return self._bounded(number ** int(power)), False

    def _atom(self) -> tuple[Decimal, bool]:
        if self.operators and self._take("("):
            number, measure = self._sum()
            if not self._take(")"):
                raise _CalculationError(NOT_A_NUMBER_MESSAGE)
        elif self.at < len(self.tokens) and self.tokens[self.at][0] == "number":
            number, measure = self._bounded(self.number(self.tokens[self.at][1])), False
            self.at += 1
        else:
            raise _CalculationError(NOT_A_NUMBER_MESSAGE)
        if self.at < len(self.tokens) and self.tokens[self.at][0] == "unit":
            if measure:
                raise _CalculationError(NOT_A_NUMBER_MESSAGE)
            number, measure = self._bounded(number * self.units[self.tokens[self.at][1]]), True
            self.at += 1
        return number, measure


def _unit_factors(units: Any) -> dict[str, Decimal]:
    """The units of a field with their factors, checked."""
    if not isinstance(units, Mapping) or not units:
        raise ValueError(f"units must be names with their factors, such as {{'mm': 1, 'cm': 10}}, not {units!r}")
    found: dict[str, Decimal] = {}
    for name, factor in units.items():
        if not isinstance(name, str) or not _UNIT_NAME.fullmatch(name):
            raise ValueError(f"units: {name!r} cannot be a unit name; it starts with no digit and has no space or operator")
        try:
            number = Decimal(str(factor))
        except InvalidOperation:
            number = Decimal(0)
        if isinstance(factor, bool) or not number.is_finite() or number <= 0:
            raise ValueError(f"units: the factor of {name!r} must be a number above 0, not {factor!r}")
        found[name] = number
    if 1 not in found.values():
        raise ValueError(f"units needs a base unit with the factor 1, not {units!r}")
    return found


class NumberBehaviour:
    """Turns an Entry into a number field.

    While typing, only characters a number can contain are accepted and the text is never rewritten,
    so the caret stays where the user put it. When the field loses focus the text is parsed and shown
    with fixed decimals (and a currency sign or grouping when asked); when it gains focus the plain
    number is shown and selected. Pasted text is cleaned (``$1,234.50`` becomes ``1234.50``) and refused
    when the result is not a number.

    Three extras are off by default. ``arithmetic`` accepts a calculation such as ``12*3+4`` and shows its result on
    Enter or when the field is left. ``base`` 16 or 2 shows and reads whole numbers in that base. ``units`` gives names
    with factors, such as ``{"mm": 1, "cm": 10}``: the field shows ``unit``, the user may type another one, and the
    value and the limits are in the base unit (the factor 1). In a field with any of the three, a single point is the
    decimal mark ("1.125" is not 1125, whatever ``decimals`` is); a plain field may read it as thousands.
    """

    def __init__(
        self,
        entry: tk.Misc,
        mode: str = "decimal",
        minimum: Decimal | None = None,
        maximum: Decimal | None = None,
        decimals: int | None = None,
        thousands: bool = False,
        symbol: str = CURRENCY_SYMBOL,
        arithmetic: bool = False,
        base: int = 10,
        units: Mapping[str, Any] | None = None,
        unit: str = "",
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"A number field is one of {', '.join(MODES)}, not {mode!r}")
        self.entry = entry
        self.mode = mode
        self.decimals = (0 if mode == "integer" else 2 if mode == "currency" else 2) if decimals is None else int(decimals)
        if mode == "integer":
            self.decimals = 0
        if not 0 <= self.decimals <= 12:
            raise ValueError("decimals must be from 0 to 12")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError("minimum is larger than maximum")
        self.minimum, self.maximum = minimum, maximum
        self.thousands = thousands or mode == "currency"
        self.symbol = symbol if mode == "currency" else ""
        self.arithmetic = bool(arithmetic)
        if base not in BASES:
            raise ValueError(f"base must be 2, 10 or 16, not {base!r}")
        if base != 10 and mode != "integer":
            raise ValueError(f"base {base} needs an integer field, not mode {mode!r}")
        if base != 10 and (thousands or units is not None):
            raise ValueError(f"base {base} does not go with {'thousands' if thousands else 'units'}")
        self.base = base
        self.units: dict[str, Decimal] = {}
        self.unit, self.factor = "", Decimal(1)
        if units is not None:
            if mode not in ("integer", "decimal"):
                raise ValueError(f"units do not go with mode {mode!r}")
            self.units = _unit_factors(units)
            self.unit = unit or next(name for name, factor in self.units.items() if factor == 1)
            if self.unit not in self.units:
                raise ValueError(f"unit must be one of {', '.join(self.units)}, not {unit!r}")
            self.factor = self.units[self.unit]
            if mode == "integer" and self.factor != self.factor.to_integral_value():
                raise ValueError(f"An integer field cannot show the unit {self.unit!r}, whose factor is {self.factor}")
        elif unit:
            raise ValueError(f"unit {unit!r} needs units")
        self.extended = self.arithmetic or base != 10 or bool(self.units)
        letters = BASES[base][2] + ("abcdef" if base == 16 else "")
        self._typable = _ALLOWED_TYPING | set("".join(self.units)) | set(letters + letters.upper())
        if base == 2:
            self._typable -= set("23456789")
        if self.arithmetic:
            self._typable |= set(_OPERATOR_CHARACTERS)
        self._busy = False
        self.focused = False
        _text_variable(entry)
        command = entry.register(self._allow)
        entry.configure(validate="key", validatecommand=(command, "%P", "%S", "%d"))
        entry.bind("<FocusIn>", self._focus_in, add="+")
        entry.bind("<FocusOut>", self._focus_out, add="+")
        entry.bind("<<Paste>>", self._paste)
        if self.extended:
            for key in ("<Return>", "<KP_Enter>"):
                entry.bind(key, self._work_out, add="+")
        entry.tkrad_problem = self.problem  # type: ignore[attr-defined]

    # -- the value -----------------------------------------------------------------------

    def _parse(self, text: str) -> Decimal | None:
        """The number that ``text`` stands for, in the unit the field shows; None for an empty text, ValueError else."""
        if not self.extended:
            return values.parse_number(text, self.decimals)
        if not text.strip():
            return None
        return _Calculation(text, self._read_digits, self.units, self.factor, self.base, self.arithmetic).result()

    def _read_digits(self, token: str) -> Decimal:
        if self.base != 10:
            return Decimal(int(token, self.base))
        # In a calculation or a measure a single point is the decimal mark: "1.125*8" must not be read as 1125 times 8.
        single_point = token.count(".") == 1 and "," not in token
        number = values.parse_number(token, None if single_point else self.decimals)
        assert number is not None  # a token has at least one digit
        return number

    def number(self) -> Decimal | None:
        """The number in the text (in the unit shown), or None when the field is empty or does not hold a number."""
        try:
            return self._parse(_get(self.entry))
        except ValueError:
            return None

    @property
    def value(self) -> int | Decimal | None:
        number = self.number()
        if number is None:
            return None
        rounded = values.round_number(number, self.decimals)
        if self.factor != 1:
            with localcontext(values.NUMBER_CONTEXT):
                rounded *= self.factor
        return int(rounded) if self.mode == "integer" else rounded

    def display(self, number: Decimal | None) -> str:
        if number is None:
            return ""
        if self.base != 10:
            return self._in_base(number)
        text = values.format_number(number, self.decimals, self.thousands)
        if self.unit:
            return f"{text} {self.unit}"
        if self.mode == "percent":
            return f"{text}%"
        if self.symbol:
            return f"-{self.symbol}{text[1:]}" if text.startswith("-") else f"{self.symbol}{text}"
        return text

    def plain(self, number: Decimal | None) -> str:
        if number is None:
            return ""
        return self._in_base(number) if self.base != 10 else values.format_number(number, self.decimals)

    def _in_base(self, number: Decimal) -> str:
        whole = int(values.round_number(number, 0))
        digits = format(abs(whole), "X" if self.base == 16 else "b")
        return f"{'-' if whole < 0 else ''}{BASES[self.base][0]}{digits}"

    def set(self, value: Any) -> None:
        """Show a number in the base unit (or text a person could have typed, or None to empty the field)."""
        if value is None or value == "":
            number = None
        elif isinstance(value, bool):
            raise ValueError("a yes or no is not a number")
        elif isinstance(value, str):
            number = self._parse(value)
            if number is not None:
                number = values.round_number(number, self.decimals)
        else:
            if self.factor != 1:
                with localcontext(values.NUMBER_CONTEXT):
                    value = Decimal(str(value)) / self.factor
            number = values.round_number(value, self.decimals)
        self._busy = True
        try:
            _set(self.entry, self.plain(number) if self.focused else self.display(number))
        finally:
            self._busy = False

    def problem(self) -> str:
        """"" for an empty field or a valid number; otherwise what is wrong with the text."""
        text = _get(self.entry)
        if not text.strip():
            return ""
        try:
            number = self._parse(text)
        except _CalculationError as error:
            return str(error)
        except ValueError:
            return NOT_A_NUMBER_MESSAGE
        if number is None:
            return ""
        if self.factor != 1:
            with localcontext(values.NUMBER_CONTEXT):
                number *= self.factor
        if self.minimum is not None and number < self.minimum:
            return self._range_message()
        if self.maximum is not None and number > self.maximum:
            return self._range_message()
        return ""

    def _range_message(self) -> str:
        def shown(limit: Decimal) -> str:
            if self.units or self.base != 10:
                with localcontext(values.NUMBER_CONTEXT):
                    return self.display(limit / self.factor)
            return values.format_number(limit, self.decimals)

        if self.minimum is not None and self.maximum is not None:
            return f"Enter a value from {shown(self.minimum)} to {shown(self.maximum)}."
        if self.minimum is not None:
            return f"Must be at least {shown(self.minimum)}."
        return f"Must be at most {shown(self.maximum)}."  # type: ignore[arg-type]

    # -- typing --------------------------------------------------------------------------

    def _allow(self, proposed: str, inserted: str, action: str) -> bool:
        if self._busy or action != "1":  # programmatic changes and deletions are always fine
            return True
        if not all(character in self._typable for character in inserted):
            return False
        if self.arithmetic:
            return True
        return proposed.count("-") <= 1 and ("-" not in proposed or proposed.startswith("-"))

    def _paste(self, _event: object = None) -> str:
        entry = self.entry
        if str(entry.cget("state")) in {"readonly", "disabled"}:
            return "break"
        try:
            clip = entry.clipboard_get()
        except tk.TclError:
            return "break"
        if self.extended:
            return self._paste_text(" ".join(str(clip).split()))
        try:
            number = values.parse_number(clip, self.decimals)
        except ValueError:
            entry.bell()
            return "break"
        if number is None:
            return "break"
        pasted = values.format_number(number, self.decimals if "." in str(clip) or "," in str(clip) else 0)
        try:
            first, last = int(entry.index("sel.first")), int(entry.index("sel.last"))
        except tk.TclError:
            first = last = int(entry.index("insert"))
        text = _get(entry)
        merged = text[:first] + pasted + text[last:]
        if not self._plausible(merged):
            entry.bell()
            return "break"
        self._busy = True
        try:
            _set(entry, merged)
            if look.alive(entry):  # a handler of the program may have destroyed it
                entry.icursor(first + len(pasted))
                entry.selection_clear()
        finally:
            self._busy = False
        return "break"

    def _paste_text(self, pasted: str) -> str:
        """Paste a calculation, a number in another base or a measure as it is, when the result can be read."""
        entry = self.entry
        try:
            first, last = int(entry.index("sel.first")), int(entry.index("sel.last"))
        except tk.TclError:
            first = last = int(entry.index("insert"))
        text = _get(entry)
        merged = text[:first] + pasted + text[last:]
        if not pasted or not all(character in self._typable for character in pasted) or not self._plausible(merged):
            entry.bell()
            return "break"
        self._busy = True
        try:
            _set(entry, merged)
            if look.alive(entry):  # a handler of the program may have destroyed it
                entry.icursor(first + len(pasted))
                entry.selection_clear()
        finally:
            self._busy = False
        return "break"

    def _work_out(self, _event: object = None) -> None:
        """Enter: show what the text comes to. The key goes on, to a default button for one."""
        number = self.number()
        if number is None or str(self.entry.cget("state")) in {"readonly", "disabled"}:
            return
        self._busy = True
        try:
            _set(self.entry, self.plain(number))
            if look.alive(self.entry):  # on_change may have destroyed it
                self.entry.selection_range(0, "end")
                self.entry.icursor("end")
        finally:
            self._busy = False

    def _plausible(self, text: str) -> bool:
        try:
            self._parse(text)
        except ValueError:
            return False
        return True

    def _focus_in(self, _event: object = None) -> None:
        self.focused = True
        number = self.number()
        if number is not None and not self.problem():
            self._busy = True
            try:
                _set(self.entry, self.plain(number))
                if look.alive(self.entry):
                    self.entry.selection_range(0, "end")
                    self.entry.icursor("end")
            finally:
                self._busy = False

    def _focus_out(self, _event: object = None) -> None:
        self.focused = False
        number = self.number()
        text = _get(self.entry)
        if number is None or not text.strip():
            return  # empty stays empty, and text that is not a number is left for the user to fix
        self._busy = True
        try:
            _set(self.entry, self.display(number))
        finally:
            self._busy = False


def attach_number(entry: tk.Misc, **options: Any) -> NumberBehaviour:
    made = NumberBehaviour(entry, **options)
    entry._tkrad_number = made  # type: ignore[attr-defined]
    return made


# -- edit menu, select all and the wheel ----------------------------------------------------------------

EDIT_CLASSES = ("Entry", "TEntry", "Text", "Spinbox", "TSpinbox", "TCombobox")
STEPPED_CLASSES = ("Spinbox", "TSpinbox", "TCombobox")
TEXT_LINES_PER_NOTCH = 3


def _windowing(widget: tk.Misc) -> str:
    return str(widget.tk.call("tk", "windowingsystem"))


def select_all(widget: tk.Misc) -> str:
    """Select every character and keep the caret at the end."""
    if widget.winfo_class() == "Text":
        widget.tag_add("sel", "1.0", "end-1c")  # type: ignore[attr-defined]
        widget.mark_set("insert", "end-1c")  # type: ignore[attr-defined]
    else:
        widget.selection_range(0, "end")  # type: ignore[attr-defined]
        widget.icursor("end")  # type: ignore[attr-defined]
    return "break"


def _has_selection(widget: tk.Misc) -> bool:
    try:
        if widget.winfo_class() == "Text":
            return bool(widget.tag_ranges("sel"))  # type: ignore[attr-defined]
        return bool(widget.selection_present())  # type: ignore[attr-defined]
    except tk.TclError:
        return False


def _editable(widget: tk.Misc) -> bool:
    try:
        return str(widget.cget("state")) in {"normal", ""}
    except tk.TclError:
        return True


def _can_paste(widget: tk.Misc) -> bool:
    try:
        return bool(widget.clipboard_get())
    except tk.TclError:
        return False


def _can_undo(widget: tk.Misc) -> bool:
    if widget.winfo_class() != "Text":
        return False
    try:
        return bool(widget.cget("undo"))
    except tk.TclError:
        return False


def edit_menu(widget: tk.Misc) -> tk.Menu:
    """The right-click menu for ``widget``, filled in for what is possible right now."""
    root = widget._root()  # type: ignore[attr-defined]
    menu: tk.Menu | None = getattr(root, "_tkrad_edit_menu", None)
    if menu is None or not menu.winfo_exists():
        menu = tk.Menu(root, tearoff=False)
        root._tkrad_edit_menu = menu  # type: ignore[attr-defined]
    menu.delete(0, "end")
    editable = _editable(widget)
    selected = _has_selection(widget)

    def send(event: str) -> Callable[[], None]:
        return lambda: widget.event_generate(event)

    if _can_undo(widget):
        menu.add_command(label="Undo", command=lambda: _undo(widget), state="normal" if editable else "disabled")
        menu.add_separator()
    menu.add_command(label="Cut", command=send("<<Cut>>"), state="normal" if editable and selected else "disabled")
    menu.add_command(label="Copy", command=send("<<Copy>>"), state="normal" if selected else "disabled")
    menu.add_command(label="Paste", command=send("<<Paste>>"), state="normal" if editable and _can_paste(widget) else "disabled")
    menu.add_separator()
    menu.add_command(label="Select all", command=lambda: select_all(widget))
    return menu


def _undo(widget: tk.Misc) -> None:
    try:
        widget.edit_undo()  # type: ignore[attr-defined]
    except tk.TclError:
        pass  # nothing to undo


def _context(event: tk.Event) -> str | None:
    widget = event.widget
    if not isinstance(widget, tk.Misc) or widget.winfo_class() not in EDIT_CLASSES:
        return None
    widget.focus_set()
    if not _has_selection(widget):
        try:
            if widget.winfo_class() == "Text":
                widget.mark_set("insert", f"@{event.x},{event.y}")  # type: ignore[attr-defined]
            else:
                widget.icursor(f"@{event.x}")  # type: ignore[attr-defined]
        except tk.TclError:
            pass
    edit_menu(widget).tk_popup(event.x_root, event.y_root)
    return "break"


def wheel_units(event: tk.Event, windowing: str) -> int:
    """How many steps a wheel event means: negative is up. X11 sends buttons 4 and 5; Windows sends
    a delta that is a multiple of 120; macOS sends small deltas (the Windows and macOS branches are
    written from the Tk documentation and were not run on those systems)."""
    number = getattr(event, "num", 0)
    if number == 4:
        return -1
    if number == 5:
        return 1
    delta = getattr(event, "delta", 0)
    if not delta:
        return 0
    if windowing == "win32":
        return -max(1, abs(delta) // 120) * (1 if delta > 0 else -1)
    if windowing == "aqua":
        return -delta
    return -1 if delta > 0 else 1


def _step(widget: tk.Misc, units: int) -> None:
    name = widget.winfo_class()
    if name == "Spinbox":
        widget.invoke("buttondown" if units > 0 else "buttonup")  # type: ignore[attr-defined]
    elif name == "TSpinbox":
        widget.event_generate("<<Decrement>>" if units > 0 else "<<Increment>>")
    elif name == "TCombobox":
        choices = list(widget.cget("values") or ())  # type: ignore[attr-defined]
        if not choices or str(widget.cget("state")) == "disabled":
            return
        current = widget.current()  # type: ignore[attr-defined]
        target = max(0, min(len(choices) - 1, (0 if current < 0 else current + units)))
        if target != current:
            widget.current(target)  # type: ignore[attr-defined]
            widget.event_generate("<<ComboboxSelected>>")


def _wheel(event: tk.Event) -> str | None:
    widget = event.widget
    if not isinstance(widget, tk.Misc):
        return None
    units = wheel_units(event, _windowing(widget))
    if not units:
        return None
    name = widget.winfo_class()
    horizontal = bool(getattr(event, "state", 0) & 0x1)
    if name == "Text":
        widget.xview_scroll(units, "units") if horizontal else widget.yview_scroll(  # type: ignore[attr-defined]
            units * TEXT_LINES_PER_NOTCH, "units"
        )
        return "break"
    if name in STEPPED_CLASSES:
        if widget.focus_get() is not widget:
            return None  # the wheel scrolls what is around the field instead of changing its value
        _step(widget, units)
        return "break"
    return None


def _select_all_key(event: tk.Event) -> str | None:
    widget = event.widget
    return select_all(widget) if isinstance(widget, tk.Misc) else None


def install(widget: tk.Misc) -> None:
    """Ctrl+A, the right-click menu and the wheel for every text field of the application (once)."""
    root = widget._root()  # type: ignore[attr-defined]
    if getattr(root, "_tkrad_input_installed", False):
        return
    root._tkrad_input_installed = True  # type: ignore[attr-defined]
    windowing = _windowing(root)
    for name in EDIT_CLASSES:
        for sequence in ("<Control-a>", "<Control-A>"):
            root.bind_class(name, sequence, _select_all_key)
        if windowing == "aqua":
            root.bind_class(name, "<Command-a>", _select_all_key)
            root.bind_class(name, "<Button-2>", _context)
            root.bind_class(name, "<Control-Button-1>", _context)
        else:
            root.bind_class(name, "<Button-3>", _context)
    for name in ("Text", *STEPPED_CLASSES):
        root.bind_class(name, "<MouseWheel>", _wheel)
        root.bind_class(name, "<Shift-MouseWheel>", _wheel)
        if windowing == "x11":
            for number in (4, 5):
                root.bind_class(name, f"<Button-{number}>", _wheel)
                root.bind_class(name, f"<Shift-Button-{number}>", _wheel)


__all__ = [
    "Placeholder", "Mask", "MaskedEntry", "NumberBehaviour", "attach_placeholder", "attach_mask", "attach_number",
    "edit_menu", "install", "select_all", "wheel_units",
]
