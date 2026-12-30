"""CodeInput: a one-time code typed into separate boxes. Standard library only.

    code = CodeInput(form, length=6)
    code.on_complete = lambda text: print("check", text)

``value`` is the text typed so far, "" at first. One Tab stop: typing fills the boxes and moves on, Backspace takes
back, Delete empties the box, Left, Right, Home and End move, and a click picks a box. Pasting a code fills every box;
a message such as "Your code is 493021." gives the code when it holds exactly one run of the right length. Spaces and
hyphens in pasted text are skipped. ``on_complete(code)`` runs when the user's typing or pasting fills the last box
(not when a program sets ``value``). With ``mask`` the boxes show dots and the code cannot be copied.
"""

from __future__ import annotations

import re
import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import ctl as ctl
from . import look as look

BOX, HIGH, GAP, PAD = 36, 40, 8, 3  # design pixels: a box, the space between two, and room for the focus line
MAX_LENGTH = 12
MAX_PASTE = 500  # a longer clipboard is not a code
DIGITS = "0123456789"
LETTERS = DIGITS + "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"


class CodeInput(ctl.Control):
    """A code of ``length`` characters, one box each."""

    def __init__(
        self,
        master: tk.Misc,
        length: int = 6,
        value: str = "",
        letters: bool = False,
        mask: bool = False,
        state: str = "normal",
        **options: Any,
    ) -> None:
        self.length = ctl.whole(length, "length", 1, MAX_LENGTH)
        self.letters = bool(letters)
        self._mask = bool(mask)
        self._code = ""
        self._at = 0
        self.on_complete: Callable[[str], Any] | None = None
        options.setdefault("width", look.px(master, self.length * (BOX + GAP) - GAP + 2 * PAD))
        options.setdefault("height", look.px(master, HIGH + 2 * PAD))
        super().__init__(master, state=state, **options)
        self.listen("<Button-1>", self._clicked)
        self.listen("<Key>", self._key)
        self.listen("<<Paste>>", lambda _event: self._paste("CLIPBOARD"))
        self.listen("<<PasteSelection>>", lambda _event: self._paste("PRIMARY"))
        self.listen("<<Copy>>", self._copy)
        self.value = value

    # -- the value -----------------------------------------------------------------------------------
    @property
    def value(self) -> str:
        return self._code

    @value.setter
    def value(self, value: str | None) -> None:
        text = "" if value is None else value
        if not isinstance(text, str) or len(text) > self.length or not self._allowed(text):
            kind = "letters and digits" if self.letters else "digits"
            raise ValueError(f"value must be at most {self.length} {kind}, not {value!r}")
        self._at = min(len(text), self.length - 1)
        self._store(text)

    @property
    def complete(self) -> bool:
        """Whether every box is filled."""
        return len(self._code) == self.length

    @property
    def mask(self) -> bool:
        """Whether the boxes show dots."""
        return self._mask

    @mask.setter
    def mask(self, mask: bool) -> None:
        self._mask = bool(mask)
        self.invalidate()

    def clear(self) -> None:
        """Empty every box, for another try."""
        self.value = ""

    def _allowed(self, text: str) -> bool:
        return all(char in (LETTERS if self.letters else DIGITS) for char in text)

    def _store(self, text: str) -> bool:
        self.invalidate()
        if text == self._code:
            return False
        self._code = text
        self._changed()
        return True

    def _typed(self, text: str, at: int) -> None:
        """A change the user made: ``on_complete`` follows ``on_change``."""
        self._at = max(0, min(at, len(text), self.length - 1))
        if self._store(text) and look.alive(self) and len(self._code) == self.length and self.on_complete is not None:
            self.on_complete(self._code)

    # -- keys, mouse and clipboard -------------------------------------------------------------------
    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        key, code, at = event.keysym, self._code, self._at
        if key in ("Left", "Right", "Home", "End"):
            self._at = max(0, min({"Left": at - 1, "Right": at + 1, "Home": 0, "End": len(code)}[key], len(code), self.length - 1))
            self.invalidate()
        elif key == "BackSpace":
            if at < len(code) and at == len(code) - 1:  # the last one typed: empty its box and stay
                self._typed(code[:at], at)
            elif at > 0:
                self._typed(code[: at - 1] + code[at:], at - 1)
        elif key in ("Delete", "KP_Delete") and not (event.char and event.char in DIGITS):
            self._typed(code[:at] + code[at + 1:], at)
        elif event.char and event.char.isprintable() and not event.state & 0x4:
            if self._allowed(event.char):
                self._typed(code[:at] + event.char + code[at + 1:], at + 1)
        else:
            return None
        return "break"

    def box_of(self, index: int) -> tuple[int, int, int, int]:
        """Left, top, right and bottom of a box on the widget."""
        width = self.winfo_width() if self.winfo_width() > 3 else int(self.cget("width"))
        height = self.winfo_height() if self.winfo_height() > 3 else int(self.cget("height"))
        pad, gap = self.px(PAD), self.px(GAP)
        wide = max(4, min(self.px(BOX), (width - 2 * pad - (self.length - 1) * gap) // self.length))
        high = max(4, min(self.px(HIGH), height - 2 * pad))
        left = pad + index * (wide + gap)
        return left, pad, left + wide, pad + high

    def _clicked(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        index = next((n for n in range(self.length) if event.x < self.box_of(n)[2] + self.px(GAP) // 2), self.length - 1)
        self._at = min(index, len(self._code))
        self.invalidate()

    def paste(self, text: str) -> bool:
        """Put ``text`` in as if the user had pasted it. A whole code replaces what is there, a shorter one goes in
        from the box with the cursor. False when the text holds no code that fits."""
        if not self.enabled or not isinstance(text, str) or len(text) > MAX_PASTE:
            return False
        squeezed = re.sub(r"[\s\-\u2010-\u2015]", "", text)
        if not squeezed or len(squeezed) > self.length or not self._allowed(squeezed):
            runs = [run for run in re.findall(r"[0-9A-Za-z]+" if self.letters else r"[0-9]+", text)
                    if len(run) == self.length and (not self.letters or any(char in DIGITS for char in run))]
            if len(runs) != 1:
                return False
            squeezed = runs[0]
        at = 0 if len(squeezed) == self.length else self._at
        new = (self._code[:at] + squeezed + self._code[at + len(squeezed):])[: self.length]
        self._typed(new, at + len(squeezed))
        return True

    def _paste(self, selection: str) -> str:
        try:
            text = self.selection_get(selection=selection)
        except tk.TclError:
            return "break"  # nothing to paste, or something that is not text
        if not self.paste(text) and self.enabled:
            self.bell()
        return "break"

    def _copy(self, _event: tk.Event) -> str:
        if self.enabled and self._code and not self._mask:
            self.clipboard_clear()
            self.clipboard_append(self._code)
        return "break"

    # -- drawing -------------------------------------------------------------------------------------
    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        font = self.font(1.4)
        focused = self._focused and self.enabled
        for index in range(self.length):
            left, top, right, bottom = self.box_of(index)
            here = focused and index == self._at
            edge, thick = look.field_edge(self, palette, here)
            if self.classic and not here:
                edge = ""
            fill = palette["surface" if self.enabled else "surface_alt"]
            self.round_rect(left, top, right, bottom, self.px(8), fill=fill, outline=edge, width=thick, relief="sunken",
                            tags=("box", "current") if here else "box")
            x, y = (left + right) / 2, (top + bottom) / 2
            ink = self.ink(palette)
            if index < len(self._code):
                if self._mask:
                    self.disc(x, y, self.px(5), fill=ink, tags="dot")
                else:
                    self.create_text(x, y, text=self._code[index], font=font, fill=ink, tags="char")


__all__ = ["CodeInput"]
