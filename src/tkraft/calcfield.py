"""Calculator, an on-screen calculator, and CalcField, a number field that opens it. Standard library only.

    total = CalcField(form, value="12.50")
    total.on_change = lambda value: print(value)    # a decimal.Decimal, or None

The arithmetic is that of the number fields of ``input`` (``+ - * / ^`` and brackets, worked out with ``Decimal``, so
0.1 + 0.2 is 0.3; nothing is run as code). Results are rounded to 16 significant digits.

``Calculator``: type or click; Enter or = works it out, Backspace takes back, Escape or Delete clears. ``value`` is the
last result. ``CalcField``: type a number or a calculation and press Enter, or open the panel with the arrow, F4 or
Alt+Down; = in the panel puts the result in the field and closes it, Escape closes it without a change.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from decimal import Context, Decimal, InvalidOperation
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import input as inputs
from . import look as look
from . import pickers as pickers
from . import press as press
from . import value as values

PRECISION = Context(prec=16)  # of a result
CARRIED = Context(prec=28)  # of the number a calculation goes on with
# (what is typed, what the key shows, its kind) in rows of four
KEYS = (
    (("clear", "C", "soft"), ("(", "(", "soft"), (")", ")", "soft"), ("back", "\u232b", "soft")),
    (("7", "7", ""), ("8", "8", ""), ("9", "9", ""), ("/", "\u00f7", "soft")),
    (("4", "4", ""), ("5", "5", ""), ("6", "6", ""), ("*", "\u00d7", "soft")),
    (("1", "1", ""), ("2", "2", ""), ("3", "3", ""), ("-", "\u2212", "soft")),
    (("0", "0", ""), (".", ".", ""), ("=", "=", "main"), ("+", "+", "soft")),
)
WIDE, DISPLAY, KEY_HIGH, GAP, PAD = 248, 64, 36, 6, 3  # design pixels
_SHOWN = str.maketrans({"*": "\u00d7", "/": "\u00f7", "-": "\u2212"})


def _work(text: str) -> Decimal:
    """``text`` worked out with every digit the parser keeps."""
    def number(token: str) -> Decimal:
        try:
            found = values.parse_number(token, None)
        except ValueError:
            found = None
        if found is None:
            raise ValueError(inputs.NOT_A_NUMBER_MESSAGE)
        return found

    result = inputs._Calculation(text, number, {}, Decimal(1), 10, True).result()
    return Decimal(0) if not result or result.adjusted() < -values.MAX_DIGITS else result


def _rounded(number: Decimal) -> Decimal:
    return Decimal(plain(PRECISION.plus(number)))


def calculate(text: str) -> Decimal:
    """What ``text`` works out to. Raises ValueError with words for the user."""
    return _rounded(_work(text))


def plain(number: Decimal) -> str:
    """A number without an exponent and without zeros that say nothing."""
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def as_number(value: Any) -> Decimal | None:
    """A value from code as a Decimal; None and "" are no value."""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
            raise ValueError
        number = Decimal(str(value))
        if not number.is_finite() or number and not -values.MAX_DIGITS <= number.adjusted() < values.MAX_DIGITS:
            raise ValueError
    except (ValueError, InvalidOperation):
        raise ValueError(f"value must be a number of at most {values.MAX_DIGITS} digits, not {value!r}") from None
    return number


class Calculator(ctl.Control):
    """A display over five rows of keys."""

    default_size = (WIDE + 2 * PAD, DISPLAY + 5 * (KEY_HIGH + GAP) + 2 * PAD)

    def __init__(self, master: tk.Misc, value: Any = None, state: str = "normal", **options: Any) -> None:
        self._value: Decimal | None = None
        self._expression = ""
        self._history = ""
        self._carried = ("", "")  # the result as carried on with, and as shown
        self._fresh = False  # the expression is a result: a digit starts over
        self.error = ""
        self.on_result: Callable[[Decimal], Any] | None = None
        self._hot = self._down = ""
        super().__init__(master, state=state, **options)
        self.listen("<Key>", self._key)
        self.listen("<<Paste>>", self._paste)
        self.listen("<<Copy>>", self._copy)
        self.listen("<Motion>", lambda event: self._light(self.key_at(event.x, event.y), self._down))
        self.listen("<Leave>", lambda _event: self._light("", ""))
        self.listen("<Button-1>", lambda event: self._light(self._hot, self.key_at(event.x, event.y)))
        self.listen("<ButtonRelease-1>", self._released)
        self.value = value

    # -- the value -----------------------------------------------------------------------------------
    @property
    def value(self) -> Decimal | None:
        """The last result, or None."""
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        number = as_number(value)
        self._history = self.error = ""
        self._expression = ""
        if number is not None:
            self._carry(number)
        self.invalidate()
        self._store(number)

    @property
    def expression(self) -> str:
        """What the display shows of the calculation being typed."""
        shown = self._expression
        exact, short = self._carried
        if exact and shown.startswith(exact):
            shown = short + shown[len(exact):]
        return shown.translate(_SHOWN)

    def _store(self, number: Decimal | None) -> None:
        if number != self._value:
            self._value = number
            self._changed()

    def _carry(self, number: Decimal) -> None:
        exact, short = plain(CARRIED.plus(number)), plain(PRECISION.plus(number))
        if number < 0:
            exact, short = f"({exact})", f"({short})"  # so that -5 squared is 25
        self._carried = (exact, short)
        self._expression, self._fresh = exact, True

    # -- typing --------------------------------------------------------------------------------------
    def press(self, key: str) -> None:
        """Do what a key does: a digit, ".", an operator, a bracket, "=", "back" or "clear"."""
        if not self.enabled:
            return
        if key not in {what for row in KEYS for what, _shown, _kind in row} | {"^"}:
            raise ValueError(f"key must be one of the keys of the calculator, not {key!r}")
        self.error = ""
        if key == "clear":
            self._expression = self._history = ""
            self._carried, self._fresh = ("", ""), False
        elif key == "back":
            exact = self._carried[0]
            if self._fresh or exact and self._expression == exact:
                self._expression = ""
            else:
                self._expression = self._expression[:-1]
            self._fresh = False
        elif key == "=":
            self.evaluate()
            return
        else:
            if self._fresh and (key.isdigit() or key in ".("):
                self._expression = ""  # a number after a result starts over
            self._fresh = False
            if len(self._expression) < inputs.MAX_EXPRESSION:
                self._expression += key
        self.invalidate()

    def evaluate(self) -> bool:
        """Work out what is typed. False, with ``error`` set, when it cannot be."""
        if not self.enabled or not self._expression:
            return False
        typed = self.expression
        try:
            exact = _work(self._expression)
        except ValueError as error:
            self.error = str(error)
            self.invalidate()
            return False
        result = _rounded(exact)
        if not -values.MAX_DIGITS <= result.adjusted() < values.MAX_DIGITS:
            self.error = "The result is too large."
            self.invalidate()
            return False
        self._history, self.error = f"{typed} =", ""
        self._carry(exact)
        self.invalidate()
        self._store(result)
        if look.alive(self) and self.on_result is not None:
            self.on_result(result)
        return True

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled or event.state & 0x4:
            return None
        key, char = event.keysym, event.char
        if key in ("Return", "KP_Enter") or char == "=":
            if not self._expression:
                return None
            self.press("=")
        elif key == "BackSpace":
            self.press("back")
        elif key in ("Escape", "Delete"):
            if key == "Escape" and not (self._expression or self._history):  # nothing to clear: the window may close
                return None
            self.press("clear")
        elif char and (char.isascii() and char.isdigit() or char in "+-*/^()."):
            self.press(char)
        elif char == ",":
            self.press(".")
        else:
            return None
        return "break"

    def _paste(self, _event: tk.Event) -> str:
        try:
            text = self.clipboard_get().strip()
        except tk.TclError:
            return "break"
        if self.enabled and 0 < len(text) <= inputs.MAX_EXPRESSION:
            try:
                number = calculate(text)
                as_number(number)
            except ValueError:
                self.bell()
                return "break"
            self.error = ""
            if self._fresh:
                self._expression, self._fresh = "", False
            shown = plain(number)
            self._expression = (self._expression + (f"({shown})" if number < 0 else shown))[: inputs.MAX_EXPRESSION]
            self.invalidate()
        return "break"

    def _copy(self, _event: tk.Event) -> str:
        if self.enabled and self._value is not None:
            self.clipboard_clear()
            self.clipboard_append(plain(self._value))
        return "break"

    # -- mouse ---------------------------------------------------------------------------------------
    def box_of(self, key: str) -> tuple[int, int, int, int]:
        """Left, top, right and bottom of a key on the widget."""
        width = self.winfo_width() if self.winfo_width() > 3 else int(self.cget("width"))
        height = self.winfo_height() if self.winfo_height() > 3 else int(self.cget("height"))
        pad, gap, display = self.px(PAD), self.px(GAP), self.px(DISPLAY)
        wide = (width - 2 * pad - 3 * gap) / 4
        high = max(4.0, (height - 2 * pad - display - 5 * gap) / 5)
        for row, keys in enumerate(KEYS):
            for column, (what, _shown, _kind) in enumerate(keys):
                if what == key:
                    left, top = pad + column * (wide + gap), pad + display + gap + row * (high + gap)
                    return round(left), round(top), round(left + wide), round(top + high)
        raise ValueError(f"key must be one of the keys of the calculator, not {key!r}")

    def key_at(self, x: int, y: int) -> str:
        """The key at a point of the widget, "" between keys."""
        for row in KEYS:
            for what, _shown, _kind in row:
                left, top, right, bottom = self.box_of(what)
                if left <= x < right and top <= y < bottom:
                    return what
        return ""

    def _light(self, hot: str, down: str) -> None:
        if self.enabled and (hot, down) != (self._hot, self._down):
            self._hot, self._down = hot, down
            self.invalidate()

    def _released(self, event: tk.Event) -> None:
        key, down = self.key_at(event.x, event.y), self._down
        self._light(key, "")
        if key and key == down:
            self.press(key)

    # -- drawing -------------------------------------------------------------------------------------
    def _tail(self, font: Any, text: str, width: int) -> str:
        """The end of ``text``: what was typed last is what matters."""
        if font.measure(text) <= width:
            return text
        while text and font.measure("\u2026" + text) > width:
            text = text[1:]
        return "\u2026" + text

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        pad, display = self.px(PAD), self.px(DISPLAY)
        edge = look.field_edge(self, palette)[0]
        self.round_rect(pad, pad, width - pad, pad + display, self.px(8), fill=palette["surface" if self.enabled else "surface_alt"],
                        outline="" if self.classic else edge, width=self.px(1), relief="sunken", tags="display")
        room, right = width - 2 * pad - self.px(20), width - pad - self.px(10)
        small, line = self.font(), self.expression or "0"
        large = next((font for font in (self.font(1.7), self.font(1.3)) if font.measure(line) <= room), small)  # a long number is set smaller
        note, colour = (self.error, palette["danger"]) if self.error else (self._history, palette["text_muted"])
        self.create_text(right, pad + self.px(16), text=self._tail(small, note, room), anchor="e", font=small,
                         fill=colour if self.enabled else palette["text_disabled"], tags="note")
        self.create_text(right, pad + self.px(44), text=self._tail(large, line, room), anchor="e", font=large,
                         fill=self.ink(palette), tags="line")
        for row in KEYS:
            for what, shown, kind in row:
                self._draw_key(what, shown, kind, palette)
        self.ring(0, 0, width, height, palette, self.px(10))

    def _draw_key(self, what: str, shown: str, kind: str, palette: dict[str, str]) -> None:
        left, top, right, bottom = self.box_of(what)
        hot, held = self._hot == what, self._down == what
        ink = self.ink(palette)
        if self.classic:
            press.classic_button(self, left, top, right, bottom, palette, held=held, tags="key")
            if kind == "main" and self.enabled:
                ink = palette["accent"]
        else:
            fill = palette["accent"] if kind == "main" else palette["accent_soft"] if kind == "soft" else palette["surface"]
            if not self.enabled:
                fill = palette["surface_alt"]
            elif kind == "main":
                ink = palette["accent_text"]
                fill = look.blend(self, fill, palette["text"], 0.12) if held or hot else fill
            elif held or hot:
                fill = look.blend(self, fill, palette["text"], 0.14 if held else 0.07)
            self.round_rect(left, top, right, bottom, self.px(8), fill=fill, outline="" if kind else palette["border"], width=self.px(1), tags="key")
        shift = self.px(1) if held and self.classic else 0
        self.create_text((left + right) / 2 + shift, (top + bottom) / 2 + shift, text=shown, font=self.font(1.15), fill=ink, tags="label")


class CalcField(pickers._TypedField):
    """A number field with a calculator under it; ``value`` is a Decimal or None."""

    def __init__(self, master: tk.Misc, value: Any = None, state: str = "normal", placeholder: str = "0", **options: Any) -> None:
        self.calculator: Calculator | None = None
        options.setdefault("justify", "right")
        super().__init__(master, value, state, placeholder, **options)

    def _clean(self, value: Any) -> Decimal | None:
        return as_number(value)

    def _read_text(self, text: str) -> Decimal | None:
        result = calculate(text)
        return as_number(result)

    def _text_of(self, value: Decimal) -> str:
        return plain(value)

    def _fill_popup(self, popup: fieldbox.Drop) -> None:
        calculator = Calculator(popup.body, value=self._value)
        if self._override:
            calculator.apply_palette(self.palette())
        calculator.pack(padx=look.px(self, 6), pady=look.px(self, 6))
        calculator.on_result = self._result
        calculator.listen("<Escape>", lambda _event: self.close_popup())
        calculator.listen("<Tab>", lambda _event: self.close_popup())
        self.calculator = calculator

    def _show_popup(self, popup: fieldbox.Drop) -> None:
        super()._show_popup(popup)
        if self.calculator is not None:
            self.calculator.focus_force()

    def _result(self, result: Decimal) -> None:
        self._set(result)
        if look.alive(self):
            self.close_popup()

    def _popup_closed(self) -> None:
        self.calculator = None
        super()._popup_closed()


__all__ = ["CalcField", "Calculator", "calculate"]
