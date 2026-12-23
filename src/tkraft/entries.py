"""Fields for two kinds of text that need their own behaviour. Standard library only.

``PasswordEntry``  hidden text, an eye button (F4 or Alt+Down) that shows it, an optional strength meter and a
                   warning while Caps Lock is on. Nothing can be copied while the text is hidden.
``IpEntry``        an IPv4 address in four parts; ``value`` is the text, ``address`` the ``IPv4Address``.
``strength``       how hard a password is to guess, from 0 to 4.

Both have ``value``, ``variable``, ``watch``/``unwatch``, ``on_change``, ``state`` and ``set_enabled`` like the other
fields. A binding on the widget (``field.bind("<Return>", ...)``) also hears the events of the entries in it.
"""

from __future__ import annotations

import ipaddress
import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import icons as icons
from . import look as look
from . import press as press
from . import tooltip as tooltips

LOCK_MASK = 0x2  # the Caps Lock bit of an event's state
CONTROL_MASK = 0x4
SHIFT_MASK = 0x1
DIGITS = "0123456789"
WORDS = ("Very weak", "Weak", "Fair", "Good", "Strong")
COMMON = frozenset({
    "password", "passw0rd", "p@ssword", "p@ssw0rd", "qwerty", "qwertyui", "qwertyuiop", "letmein", "welcome", "admin",
    "iloveyou", "sunshine", "princess", "football", "baseball", "monkey", "dragon", "master", "trustno1", "abc123",
    "abcd1234", "1q2w3e4r", "1qaz2wsx", "12345678", "123456789", "1234567890", "11111111", "87654321",
})


def strength(text: str) -> int:
    """How hard ``text`` is to guess, from 0 (very weak) to 4 (strong). This is a rule of thumb, not a proof.

    The score is 0 for fewer than 8 characters, for fewer than 4 different characters, and for a common password,
    also one with digits or punctuation added at its end (``Password123!``). Otherwise it starts at 1 and adds one
    point for each of: two kinds of character, three kinds, 12 characters or more, 16 characters or more. The kinds
    are lower case letters, upper case letters, digits and everything else. The highest score is 4.
    """
    if not isinstance(text, str):
        raise TypeError(f"text must be a str, not {type(text).__name__}")
    folded = text.casefold()
    stem = folded.rstrip(DIGITS + "!@#$%^&*()-_=+.?")
    # the listed password may itself end in digits, so try each cut between the stem and the whole text
    common = any(folded[:end] in COMMON for end in range(len(stem), len(folded) + 1))
    if len(text) < 8 or len(set(text)) < 4 or common:
        return 0
    kinds = len({"lower" if c.islower() else "upper" if c.isupper() else "digit" if c.isdigit() else "other" for c in text})
    return min(4, 1 + (kinds >= 2) + (kinds >= 3) + (len(text) >= 12) + (len(text) >= 16))


def _string_variable(master: tk.Misc, variable: Any) -> tk.StringVar:
    if variable is None:
        return tk.StringVar(master)
    if not isinstance(variable, tk.StringVar):
        raise TypeError(f"variable must be a tkinter.StringVar, not {type(variable).__name__}")
    return variable


def _frame_options(owner: object, options: dict[str, Any]) -> dict[str, Any]:
    unknown = set(options) - {"name", "class_"}
    if unknown:
        raise TypeError(f"{type(owner).__name__} does not take {', '.join(sorted(unknown))}")
    return options


def _join_tags(entry: tk.Entry, *names: str) -> None:
    """Let bindings on the widgets ``names`` hear the events of ``entry``."""
    tags = entry.bindtags()
    entry.bindtags((tags[0], *names, *(tag for tag in tags[1:] if tag not in names)))


# -- password ------------------------------------------------------------------------------------------


class _Eye(fieldbox.FieldIcon):
    """The button that shows the hidden text. It stays pressed in, in a classic style, while the text shows."""

    def __init__(self, owner: fieldbox.FieldBox, command: Callable[[], None]) -> None:
        self.latched = False
        super().__init__(owner, "eye", command, raised=True)

    def _pressed(self, event: tk.Event) -> str:
        if self.master.state == "disabled":  # type: ignore[union-attr]
            return "break"
        return super()._pressed(event)

    def _show(self) -> None:
        held = self._held
        self._held = held or self.latched
        try:
            super()._show()
        finally:
            self._held = held


class _SecretBox(fieldbox.FieldBox):
    """The box of a password field: the entry and the eye."""

    def __init__(self, master: tk.Misc, variable: tk.StringVar, mask: str, state: str, toggle: Callable[[], None],
                 **options: Any) -> None:
        super().__init__(master, state=state, **options)
        self._make_entry(variable, show=mask, exportselection=False)
        self.eye = _Eye(self, toggle)
        self._finish()

    def _parts(self) -> tuple[list[tk.Widget], list[tk.Widget]]:
        return [], [self.eye]

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        super()._dress(palette, field, ink, muted)
        shown = palette["accent"] if self.eye.latched else muted
        self.eye.paint(field, shown, ink)


class _Meter(ctl.Control):
    """Four segments and a word that say how strong the password is."""

    default_size = (160, 18)
    focusable = False

    def __init__(self, master: tk.Misc, state: str = "normal") -> None:
        self.score = 0
        self.word = ""
        super().__init__(master, state=state)

    def show_text(self, text: str) -> None:
        self.score = strength(text)
        self.word = WORDS[self.score] if text else ""
        self.invalidate()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        font = self.font(0.9)
        room = max(font.measure(word) for word in WORDS) + self.px(8)
        bar, gap = max(self.px(40), width - room), self.px(3)
        colour = palette["danger" if self.score <= 1 else "warning" if self.score == 2 else "success"]
        ink = colour
        if not self.enabled:
            colour = ink = palette["text_disabled"]
        thick = self.px(10 if self.classic else 6)
        top = (height - thick) // 2
        inset = press.classic_inset(self) if self.classic else 0
        if self.classic:
            self.round_rect(0, top, bar, top + thick, 0, fill=palette["surface"], relief="sunken")
        span = (bar - 2 * inset - 3 * gap) / 4
        for number in range(4):
            left = inset + number * (span + gap)
            filled = number < self.score
            if not self.classic:
                self.round_rect(left, top, left + span, top + thick, thick / 2, fill=colour if filled else palette["border"], tags="segment")
            elif filled:
                self.create_rectangle(round(left), top + inset, round(left + span), top + thick - inset, fill=colour, width=0, tags="segment")
        if self.word:
            self.create_text(width, height / 2, text=self.word, anchor="e", fill=ink, font=font)


class PasswordEntry(look.StateOption, look.Watchable, tk.Frame):
    """A field for a password. ``revealed`` says whether the text shows; the eye, F4 and Alt+Down change it.

    While the text is hidden nothing can be copied or cut out of the field, neither to the clipboard nor to the
    selection that a middle click pastes. With ``meter=True`` a bar under the field shows ``strength(value)``.
    ``value`` and ``get()`` give the program the real text.
    """

    STATES = ("normal", "readonly", "disabled")
    FIXED = ("show", "exportselection", "mask")  # options the field decides itself
    posts_on_exit = True  # bound to a record, what is typed is stored when the field is left, not on every key

    def __init__(self, master: tk.Misc, text: str = "", variable: tk.StringVar | None = None, meter: bool = False,
                 mask: str = "\u2022", state: str = "normal", **options: Any) -> None:
        self._check_state(state)
        if not isinstance(text, str):
            raise TypeError(f"text must be a str, not {type(text).__name__}")
        if not isinstance(mask, str) or len(mask) != 1:
            raise ValueError(f"mask must be one character, not {mask!r}")
        holder = _string_variable(master, variable)
        inner = {"width": options.pop("width")} if "width" in options else {}
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=0, **_frame_options(self, options))
        self._init_watch()
        self._init_state(state)
        self.variable = holder
        self.mask = mask
        self._revealed = False
        self._caps = False
        if text:
            self.variable.set(text)
        self.field = _SecretBox(self, self.variable, mask, state, self.toggle, **inner)
        self.entry, self.eye = self.field.entry, self.field.eye
        self.field.pack(fill="x")
        self.meter = _Meter(self, "disabled" if state == "disabled" else "normal") if meter else None
        if self.meter is not None:
            self.meter.show_text(self.variable.get())
            self.meter.pack(fill="x", pady=(look.px(self, 8), 0))
        self.warning = tk.Label(self, text=" Caps Lock is on", compound="left", borderwidth=0, padx=0, pady=0)
        self._tip = tooltips.Tooltip(self.eye, lambda: ("Hide" if self._revealed else "Show") + " password (F4)")
        _join_tags(self.entry, str(self.field), str(self))
        for event in ("<<Copy>>", "<<Cut>>"):
            self.entry.bind(event, self._guard)
        for key in ("<F4>", "<Alt-Down>"):
            self.entry.bind(key, self._key_toggle)
        self.entry.bind("<KeyPress>", self._watch_caps, add="+")
        self.entry.bind("<FocusOut>", lambda _event: self._set_caps(False), add="+")
        look.trace(self, self.variable, self._text_changed)
        look.follow(self, self.restyle)
        self.restyle()

    # -- the text ----------------------------------------------------------------------------------

    @property
    def value(self) -> str:
        return str(self.variable.get())

    @value.setter
    def value(self, text: Any) -> None:
        if text is not None and not isinstance(text, str):
            raise TypeError(f"value must be a str or None, not {type(text).__name__}")
        self.variable.set(text or "")

    def get(self) -> str:
        return self.entry.get()

    def insert(self, index: Any, text: str) -> None:
        self.entry.insert(index, text)

    def delete(self, first: Any, last: Any = None) -> None:
        self.entry.delete(first, last)

    def _text_changed(self) -> None:
        if self.meter is not None:
            self.meter.show_text(self.value)
        self._changed()

    # -- showing and hiding --------------------------------------------------------------------------

    @property
    def revealed(self) -> bool:
        return self._revealed

    @revealed.setter
    def revealed(self, shown: Any) -> None:
        shown = bool(shown) and self.state != "disabled"  # a disabled field never shows its text
        if shown == self._revealed:
            return
        self._revealed = shown
        if not shown:
            self.entry.selection_clear()  # what was chosen while it showed must not stay for a middle click
        self.entry.configure(show="" if shown else self.mask, exportselection=shown)
        self.eye.latched = shown
        self.field.restyle()

    def toggle(self) -> None:
        """Show the text, or hide it again; a disabled field stays hidden."""
        self._tip.hide()
        self.revealed = not self._revealed

    def _key_toggle(self, _event: tk.Event) -> str:
        self.toggle()
        return "break"

    def _guard(self, _event: tk.Event) -> str | None:
        return None if self._revealed else "break"

    # -- Caps Lock -----------------------------------------------------------------------------------

    @property
    def caps_lock(self) -> bool:
        """Whether the warning shows: the last key typed here came with Caps Lock on."""
        return self._caps

    def _watch_caps(self, event: tk.Event) -> None:
        if self.state != "normal":
            return
        on = bool(int(event.state) & LOCK_MASK)
        if event.keysym == "Caps_Lock":
            self._set_caps(not on)  # the state of the event is the one before the key
        elif event.char and event.char.isprintable():
            self._set_caps(on)

    def _set_caps(self, on: bool) -> None:
        if on == self._caps:
            return
        self._caps = on
        if on:
            self.warning.pack(anchor="w", pady=(look.px(self, 8), 0))
        else:
            self.warning.pack_forget()

    # -- state, focus and look -------------------------------------------------------------------------

    @property
    def invalid(self) -> bool:
        return self.field.invalid

    @invalid.setter
    def invalid(self, wrong: bool) -> None:
        self.field.invalid = wrong

    def focus_set(self) -> None:
        self.entry.focus_set()

    focus = focus_set  # type: ignore[assignment]

    def focus_force(self) -> None:
        self.entry.focus_force()

    def configure(self, cnf: Any = None, **options: Any) -> Any:
        if not isinstance(cnf, str):
            fixed = set(self.FIXED) & {*(cnf or {}), *options}
            if fixed:
                raise TypeError(f"{', '.join(sorted(fixed))} cannot be changed on a PasswordEntry; use revealed")
        return super().configure(cnf, **options)

    config = configure

    def _apply_enabled(self) -> None:
        if self.state == "disabled":
            self.revealed = False
        if self.state != "normal":
            self._set_caps(False)
        self.field.configure(state=self.state)
        if self.meter is not None:
            self.meter.configure(state="disabled" if self.state == "disabled" else "normal")

    def restyle(self) -> None:
        if not fieldbox.alive(self):
            return
        back = look.behind(self)
        tk.Frame.configure(self, background=back)
        palette = look.colours(self)
        self._warning_icon = icons.image(self, "warning", look.px(self, 16), palette["warning"])
        self.warning.configure(background=back, foreground=palette["warning"], image=self._warning_icon, font=look.font(self))
        self.field.restyle()
        if self.meter is not None:
            self.meter.invalidate()


# -- IPv4 ----------------------------------------------------------------------------------------------


def _part_fits(text: str) -> bool:
    return text == "" or (len(text) <= 3 and text.isascii() and text.isdigit() and int(text) <= 255)


def _address_parts(value: Any) -> list[str]:
    """The four parts of ``value``: None, an ``IPv4Address``, or text such as ``value`` gives (``10.0..``)."""
    if isinstance(value, ipaddress.IPv4Address):
        value = str(value)
    if value is None or value == "":
        return ["", "", "", ""]
    if not isinstance(value, str):
        raise TypeError(f"an address must be a str, an IPv4Address or None, not {type(value).__name__}")
    parts = value.split(".")
    if len(parts) != 4 or not all(_part_fits(part) for part in parts):
        raise ValueError(f"{value!r} is not an IPv4 address")
    return parts


class IpEntry(look.StateOption, look.Watchable, tk.Frame):
    """An IPv4 address typed into four parts.

    ``.`` or a third digit moves to the next part, a number over 255 is refused, Backspace and the arrow keys cross
    from part to part, and a whole address can be pasted into any of them. ``value`` is ``""`` while empty, the
    address (``10.0.0.1``) when all parts are filled, and otherwise the parts as they are (``10.0..``), which is not
    an address. A partly filled field has the red outline once it is left. ``address`` is an ``IPv4Address`` or None.
    Leading zeros count as decimal: ``010`` is ten.

    A variable that holds or is set to text that is no address empties the parts and shows the red outline.

    The parts count as one control: ``<FocusOut>`` reaches the field's bindings only when the keyboard leaves all four.
    """

    STATES = ("normal", "readonly", "disabled")
    posts_on_exit = True

    def __init__(self, master: tk.Misc, text: Any = "", variable: tk.StringVar | None = None, state: str = "normal",
                 **options: Any) -> None:
        self._check_state(state)
        holder = _string_variable(master, variable)
        given = text is not None and text != ""
        junk = False
        try:
            first = _address_parts(text if given else holder.get())
        except ValueError:
            if given:
                raise
            first, junk = ["", "", "", ""], True  # as when the variable is set to such text later
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=0, **_frame_options(self, options))
        self._init_watch()
        self._init_state(state)
        self.variable = holder
        self._at = 0  # the part that Tab goes to
        self._skip_dot = -1  # the part reached by typing a third digit: a dot typed there is the one already meant
        self._busy = self._invalid = self._focused = self._hovered = False
        self._junk = junk
        self.backing = look.Backing(self)
        self.backing.bind("<Button-1>", lambda _event: self._go(self._first_empty(), "end"))
        check = self.register(_part_fits)
        self._texts = [tk.StringVar(self, value=part) for part in first]
        self.parts: list[tk.Entry] = []
        self.dots: list[tk.Label] = []
        for index, part in enumerate(self._texts):
            if index:
                dot = tk.Label(self, text=".", borderwidth=0, padx=0, pady=0)
                dot.bind("<Button-1>", lambda _event, index=index: self._go(index, "end"))
                dot.pack(side="left")
                self.dots.append(dot)
            entry = tk.Entry(self, textvariable=part, width=3, justify="center", relief="flat", borderwidth=0,
                             highlightthickness=0, validate="key", validatecommand=(check, "%P"))
            entry.pack(side="left")
            self.parts.append(entry)
            self._bind_part(entry, index)
            look.trace(self, part, self._part_written)
        spare = max(look.px(self, 8), look.px(self, fieldbox.HEIGHT) - self.parts[0].winfo_reqheight())
        for index, entry in enumerate(self.parts):
            edge = look.px(self, fieldbox.EDGE)
            entry.pack_configure(padx=(edge if index == 0 else 0, edge if index == 3 else 0), pady=(spare // 2, spare - spare // 2))
        self._told = self.value
        if not junk and self.variable.get() != self._told:
            self.variable.set(self._told)
        look.trace(self, self.variable, self._variable_written)
        self.bind("<Enter>", lambda event: self._hover(event, True), add="+")
        self.bind("<Leave>", lambda event: self._hover(event, False), add="+")
        look.follow(self, self.restyle)
        self._apply_enabled()

    def _bind_part(self, entry: tk.Entry, index: int) -> None:
        _join_tags(entry, str(self))
        entry.bind("<KeyPress>", lambda event: self._key(event, index))
        entry.bind("<<Paste>>", lambda _event: self._paste(index, "CLIPBOARD"))
        entry.bind("<<PasteSelection>>", lambda _event: self._paste(index, "PRIMARY"))
        entry.bind("<Button-1>", lambda _event: setattr(self, "_skip_dot", -1), add="+")
        entry.bind("<FocusIn>", lambda _event: self._focus_changed(True, index), add="+")
        entry.bind("<FocusOut>", lambda _event: self._part_left(index), add="+")

    # -- the value ---------------------------------------------------------------------------------

    @property
    def value(self) -> str:
        texts = [part.get() for part in self._texts]
        if not any(texts):
            return ""
        return ".".join(str(int(text)) for text in texts) if all(texts) else ".".join(texts)

    @value.setter
    def value(self, address: Any) -> None:
        parts = _address_parts(address)
        self._junk = False
        self._write(parts)
        if not any(parts):
            self._start_again()
        self._sync()

    @property
    def address(self) -> ipaddress.IPv4Address | None:
        """The address, or None while the field is empty or only partly filled."""
        return ipaddress.IPv4Address(self.value) if self.complete else None

    @address.setter
    def address(self, address: Any) -> None:
        self.value = address

    @property
    def is_empty(self) -> bool:
        return not any(part.get() for part in self._texts)

    @property
    def complete(self) -> bool:
        return all(part.get() for part in self._texts)

    def tkrad_incomplete(self) -> bool:
        """For the validator: something is there and it is not an address."""
        return self._junk or not (self.is_empty or self.complete)

    def _write(self, texts: list[str]) -> None:
        self._busy = True
        try:
            for variable, text in zip(self._texts, texts):
                variable.set(text)
        finally:
            self._busy = False

    def _part_written(self) -> None:
        if not self._busy:
            self._junk = False
            self._sync()

    def _variable_written(self) -> None:
        if self._busy:
            return
        text = self.variable.get()
        if text == self.value and not self._junk:
            return
        try:
            parts = _address_parts(text)
        except ValueError:
            self._junk = True
            self._write(["", "", "", ""])
            self._notify()
            self.restyle()
            return
        self._junk = False
        self._write(parts)
        if not any(parts):
            self._start_again()
        self._sync()

    def _sync(self) -> None:
        """Give the variable and the listeners what the parts hold now."""
        if self.variable.get() != self.value:
            self._busy = True
            try:
                self.variable.set(self.value)
            finally:
                self._busy = False
        self.restyle()
        self._notify()

    def _notify(self) -> None:
        if self.value != self._told:
            self._told = self.value
            self._changed()

    # -- moving and typing ---------------------------------------------------------------------------

    def _first_empty(self) -> int:
        return next((index for index, part in enumerate(self._texts) if not part.get()), 3)

    def _go(self, index: int, cursor: int | str) -> None:
        """Put the keyboard in a part; ``cursor`` is a position, ``end``, or ``all`` to choose its text."""
        if self.state == "disabled":
            return
        for other in self.parts:
            other.selection_clear()
        entry = self.parts[index]
        self._at = index
        self._tab_stop()
        entry.focus_set()
        if cursor == "all":
            entry.selection_range(0, "end")
            entry.icursor("end")
        else:
            entry.icursor(cursor)

    def _has_keyboard(self) -> bool:
        focused = str(self.tk.call("focus", "-displayof", str(self)))  # focus_get fails on some Tk popups
        return any(focused == str(part) for part in self.parts)

    def _start_again(self) -> None:
        """After the address is cleared, typing and Tab begin at the first part."""
        self._at = 0
        self._tab_stop()
        if self._has_keyboard():
            self._go(0, 0)

    def _tab_stop(self) -> None:
        for index, entry in enumerate(self.parts):
            entry.configure(takefocus=1 if index == self._at and self.state != "disabled" else 0)

    def _span(self, index: int) -> tuple[int, int]:
        """The chosen text of a part, or the cursor twice."""
        entry = self.parts[index]
        if entry.selection_present():
            return entry.index("sel.first"), entry.index("sel.last")
        return entry.index("insert"), entry.index("insert")

    def _replace(self, index: int, first: int, last: int, text: str) -> bool:
        """Put ``text`` in place of a stretch of a part; False, with a bell, when the part would not fit."""
        old = self._texts[index].get()
        new = old[:first] + text + old[last:]
        if not _part_fits(new):
            self.bell()
            return False
        self.parts[index].selection_clear()
        self._texts[index].set(new)
        self.parts[index].icursor(first + len(text))
        return True

    def _key(self, event: tk.Event, index: int) -> str | None:
        key, state, char = str(event.keysym), int(event.state), str(event.char)
        if state & CONTROL_MASK or key in ("Tab", "ISO_Left_Tab"):
            return None
        skip, self._skip_dot = self._skip_dot, -1
        key = key.removeprefix("KP_") if key[3:] in ("Left", "Right", "Home", "End", "Delete") else key
        if key in ("Left", "Right", "Home", "End"):
            return None if state & SHIFT_MASK else self._move(key, index)
        if key in ("BackSpace", "Delete"):
            if self.state == "normal":
                self._erase(key, index)
            return "break"
        if not char or not char.isprintable():
            return None  # Return, Escape, function keys
        if self.state == "normal":
            if char == ".":
                if skip != index and index < 3 and self._texts[index].get():
                    self._go(index + 1, "all")
            elif char in DIGITS:
                self._type(index, char)
            else:
                self.bell()
        return "break"

    def _type(self, index: int, digit: str) -> None:
        first, last = self._span(index)
        if self._replace(index, first, last, digit) and first + 1 == 3 and index < 3:
            self._go(index + 1, "all")
            self._skip_dot = index + 1

    def _move(self, key: str, index: int) -> str:
        entry = self.parts[index]
        first, last = self._span(index)
        if key == "Home":
            self._go(0, 0)
        elif key == "End":
            self._go(3, "end")
        elif first != last:
            entry.selection_clear()
            entry.icursor(first if key == "Left" else last)
        elif key == "Left" and first > 0:
            entry.icursor(first - 1)
        elif key == "Left" and index > 0:
            self._go(index - 1, "end")
        elif key == "Right" and first < len(entry.get()):
            entry.icursor(first + 1)
        elif key == "Right" and index < 3:
            self._go(index + 1, 0)
        return "break"

    def _erase(self, key: str, index: int) -> None:
        first, last = self._span(index)
        if first != last:
            self._replace(index, first, last, "")
        elif key == "Delete":
            if first < len(self._texts[index].get()):
                self._replace(index, first, first + 1, "")
        elif first > 0:
            self._replace(index, first - 1, first, "")
        elif index > 0:
            self._go(index - 1, "end")
            length = len(self._texts[index - 1].get())
            if length:
                self._replace(index - 1, length - 1, length, "")

    def _paste(self, index: int, selection: str) -> str:
        if self.state != "normal":
            return "break"
        try:
            text = str(self.selection_get(selection=selection)).strip()
        except tk.TclError:
            return "break"  # nothing to paste
        if text.isascii() and text.isdigit():
            self._replace(index, *self._span(index), text)
            return "break"
        try:
            parts = _address_parts(text)
        except ValueError:
            parts = []
        if not all(parts) or not parts:
            self.bell()
            return "break"
        self._junk = False
        self._write(parts)
        self._go(3, "end")
        self._sync()
        return "break"

    # -- state, focus and look -------------------------------------------------------------------------

    @property
    def invalid(self) -> bool:
        """Whether the field has the red outline."""
        return self._invalid or self._junk or (not self._focused and not (self.is_empty or self.complete))

    @invalid.setter
    def invalid(self, wrong: bool) -> None:
        self._invalid = bool(wrong)
        self.restyle()

    def focus_set(self) -> None:
        self.parts[self._at].focus_set()

    focus = focus_set  # type: ignore[assignment]

    def focus_force(self) -> None:
        self.parts[self._at].focus_force()

    def _focus_changed(self, focused: bool, index: int) -> None:
        self._focused = focused
        if focused:
            self._at = index
            self._tab_stop()
        self.restyle()

    def _part_left(self, index: int) -> str | None:
        self._focus_changed(False, index)
        # "break" keeps a move to another part from the field's bindings, which would take it for leaving the field
        return "break" if self._has_keyboard() else None

    def _hover(self, event: tk.Event, inside: bool) -> None:
        if event.widget is self:  # the same events of the entries also come here
            self._hovered = inside
            self.restyle()

    def _apply_enabled(self) -> None:
        for entry in self.parts:
            entry.configure(state=self.state)
        self._tab_stop()
        self.restyle()

    def restyle(self) -> None:
        if not fieldbox.alive(self):
            return
        palette, state = look.colours(self), self.state
        off = state == "disabled"
        field = palette["surface"] if state == "normal" else palette["surface_alt"]
        ink = palette["text_disabled"] if off else palette["text"]
        edge = look.field_edge(self, palette, self._focused and not off, self.invalid and not off)
        if self._hovered and state == "normal" and edge[0] == palette["border"]:
            edge = (fieldbox.hover_border(self, palette), edge[1])
        tk.Frame.configure(self, background=field)
        self.backing.paint(field, *edge)
        for entry in self.parts:
            entry.configure(background=field, disabledbackground=field, readonlybackground=field, foreground=ink,
                            disabledforeground=ink, insertbackground=ink, selectbackground=palette["accent"],
                            selectforeground=palette["accent_text"], font=look.font(self), cursor="arrow" if off else "xterm")
        for dot in self.dots:
            dot.configure(background=field, foreground=palette["text_disabled" if off else "text_muted"], font=look.font(self))


__all__ = ["IpEntry", "PasswordEntry", "strength"]
