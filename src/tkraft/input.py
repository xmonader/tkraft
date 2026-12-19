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

import sys
import tkinter as tk
from collections.abc import Callable
from decimal import Decimal
from typing import Any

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
        theme = _theme(entry)
        if theme is not None:
            theme.on_change(lambda _appearance: self.refresh() if self.entry.winfo_exists() else None)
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
        background = str(self.entry.cget("background"))
        try:
            if str(self.entry.cget("state")) == "readonly":
                background = str(self.entry.cget("readonlybackground")) or background
            elif str(self.entry.cget("state")) == "disabled":
                background = str(self.entry.cget("disabledbackground")) or background
        except tk.TclError:
            pass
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


class NumberBehaviour:
    """Turns an Entry into a number field.

    While typing, only characters a number can contain are accepted and the text is never rewritten,
    so the caret stays where the user put it. When the field loses focus the text is parsed and shown
    with fixed decimals (and a currency sign or grouping when asked); when it gains focus the plain
    number is shown and selected. Pasted text is cleaned (``$1,234.50`` becomes ``1234.50``) and refused
    when the result is not a number.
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
        self._busy = False
        self.focused = False
        _text_variable(entry)
        command = entry.register(self._allow)
        entry.configure(validate="key", validatecommand=(command, "%P", "%S", "%d"))
        entry.bind("<FocusIn>", self._focus_in, add="+")
        entry.bind("<FocusOut>", self._focus_out, add="+")
        entry.bind("<<Paste>>", self._paste)
        entry.tkrad_problem = self.problem  # type: ignore[attr-defined]

    # -- the value -----------------------------------------------------------------------

    def number(self) -> Decimal | None:
        """The number in the text, or None when the field is empty or does not hold a number."""
        try:
            return values.parse_number(_get(self.entry), self.decimals)
        except ValueError:
            return None

    @property
    def value(self) -> int | Decimal | None:
        number = self.number()
        if number is None:
            return None
        rounded = values.round_number(number, self.decimals)
        return int(rounded) if self.mode == "integer" else rounded

    def display(self, number: Decimal | None) -> str:
        if number is None:
            return ""
        text = values.format_number(number, self.decimals, self.thousands)
        if self.mode == "percent":
            return f"{text}%"
        if self.symbol:
            return f"-{self.symbol}{text[1:]}" if text.startswith("-") else f"{self.symbol}{text}"
        return text

    def plain(self, number: Decimal | None) -> str:
        return "" if number is None else values.format_number(number, self.decimals)

    def set(self, value: Any) -> None:
        """Show a number (or text a person could have typed, or None to empty the field)."""
        if value is None or value == "":
            number = None
        elif isinstance(value, bool):
            raise ValueError("a yes or no is not a number")
        elif isinstance(value, str):
            number = values.parse_number(value, self.decimals)
        else:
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
            number = values.parse_number(text, self.decimals)
        except ValueError:
            return NOT_A_NUMBER_MESSAGE
        if number is None:
            return ""
        if self.minimum is not None and number < self.minimum:
            return self._range_message()
        if self.maximum is not None and number > self.maximum:
            return self._range_message()
        return ""

    def _range_message(self) -> str:
        def shown(limit: Decimal) -> str:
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
        if not all(character in _ALLOWED_TYPING for character in inserted):
            return False
        return proposed.count("-") <= 1 and ("-" not in proposed or proposed.startswith("-"))

    def _paste(self, _event: object = None) -> str:
        entry = self.entry
        if str(entry.cget("state")) in {"readonly", "disabled"}:
            return "break"
        try:
            clip = entry.clipboard_get()
        except tk.TclError:
            return "break"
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
            entry.icursor(first + len(pasted))
            entry.selection_clear()
        finally:
            self._busy = False
        return "break"

    def _plausible(self, text: str) -> bool:
        try:
            values.parse_number(text, self.decimals)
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
