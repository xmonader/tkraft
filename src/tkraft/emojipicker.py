"""EmojiPicker: a searchable panel of emoji by category, with the recent ones. Standard library only.

    picker = EmojiPicker(form, recent=saved)
    picker.on_pick = lambda emoji: editor.insert("insert", emoji)

``value`` is the emoji picked last ("" before the first pick) and ``recent`` the latest picks, newest first; keep that
list to have it next time. The names, which the search looks in, are those of ``unicodedata``. Emoji made of several
code points (flags, skin tones, families) are not offered: Tk draws their parts one by one.

Before version 2.3.5 the X11 library that Tk draws text with, libXft, could end the program with an X error when it drew
from a colour emoji font, which Python cannot catch. So on X11 with such a font and a libXft that is older than 2.3.6 or
whose version is not known, each sign is first looked up: if Tk would take it from that font it is not drawn and cannot
be picked. An empty box stands for it. Where Tk has a monochrome font for the sign, it is drawn with that.
"""

from __future__ import annotations

import ctypes
import os
import tkinter as tk
import unicodedata
from collections.abc import Callable, Iterable
from functools import cache
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import look as look
from . import search as search

MAX_RECENT = 32
CELL, COLUMNS, ROWS = 36, 8, 6  # design pixels of a square, and how many show at the natural size
RECENT = "Recent"
# Blocks of code points (hex, first-last) by category; a sign belongs to the first category that lists it.
_BLOCKS = {
    "Smileys": "1F600-1F644 1F910-1F917 1F920-1F925 1F927-1F92F 1F970-1F976 1F978-1F97A 1F9D0 1FAE0-1FAE8 1F479-1F480 "
               "1F47D-1F47F 1F4A9 1F48B-1F48F 1F493-1F49F 2764 1F90D-1F90E 1F9E1 1FA75-1FA77 1F4A2 1F4A4-1F4AD",
    "People": "1F440-1F450 1F464-1F478 1F47C 1F481-1F483 1F486-1F487 1F491 1F4AA 1F574-1F575 1F57A 1F590 1F595-1F596 "
              "1F645-1F64F 1F6A3 1F6B4-1F6B6 1F90C 1F90F 1F918-1F91F 1F926 1F930-1F93A 1F93C-1F93E 1F9B0-1F9BB 1F9CD-1F9CF "
              "1F9D1-1F9DF 1FAC0-1FAC5 1FAF0-1FAF8 261D 270A-270D",
    "Nature": "1F400-1F43F 1F980-1F9AE 1FAB0-1FABD 1FACE-1FACF 1F330-1F335 1F337-1F344 1F490 1F4AE 2618 1F308 1F30A "
              "2600-2604 2614 26A1 26C4-26C5 2744 1F324-1F32C 1F311-1F31F",
    "Food": "1F32D-1F32F 1F345-1F37F 1F950-1F96F 1F9C0-1F9CB 1FAD0-1FADB 2615",
    "Travel": "1F300-1F307 1F309 1F30B-1F310 1F3D4-1F3F0 1F680-1F6A2 1F6A4-1F6A8 1F6EB-1F6EC 1F6F0-1F6FC 26EA 26F0-26F2 "
              "26F4-26F5 26FA 26FD 2693 2708 231A-231B 23F0-23F3 1F550-1F567",
    "Activities": "1F380-1F393 1F396-1F3D3 1F3F8-1F3F9 1F93F 1F945-1F94F 1F9E7-1F9E9 1FA80-1FA88 26BD-26BE 26F3 1F004 1F0CF",
    "Objects": "1F451-1F463 1F484-1F485 1F488-1F48A 1F48C-1F48E 1F4A1 1F4A3 1F4B0-1F4FF 1F50A-1F517 1F526-1F52F 1F56F-1F573 "
               "1F576-1F579 1F587-1F58D 1F5A5-1F5FA 1F6AA-1F6AE 1F6BD-1F6C5 1F9F0-1F9FF 1FA70-1FA74 1FA78-1FA7C 1FA90-1FAAF "
               "2702 2709 270F 2712 260E",
    "Symbols": "203C 2049 2139 2194-2199 23E9-23EC 25B6 25C0 2611 262E-262F 2638-263A 2648-2653 267B 267F 26A0 26D4 2705 "
               "2714 2716 274C 274E 2753-2755 2757 2795-2797 27A1 27B0 27BF 2B05-2B07 2B50 2B55 1F170-1F171 1F17E-1F17F "
               "1F18E 1F191-1F19A 1F500-1F509 1F518-1F525 1F530-1F53D 1F6AF-1F6BC 1F7E0-1F7EB",
}


@cache
def catalogue() -> dict[str, tuple[str, ...]]:
    """The emoji of each category, those that this Python has a name for."""
    seen: set[int] = set()
    found: dict[str, tuple[str, ...]] = {}
    for category, blocks in _BLOCKS.items():
        signs = []
        for block in blocks.split():
            first, _, last = block.partition("-")
            for number in range(int(first, 16), int(last or first, 16) + 1):
                if number not in seen and unicodedata.name(chr(number), ""):
                    seen.add(number)
                    signs.append(chr(number))
        found[category] = tuple(signs)
    return found


def name_of(emoji: str) -> str:
    """The Unicode name of an emoji in small letters."""
    return unicodedata.name(emoji, "").lower()


def find(text: str) -> list[str]:
    """The emoji whose name has every word of ``text`` (as the start of a word of the name first)."""
    words = str(text).lower().split()
    if not words:
        return []
    starts, inside = [], []
    for signs in catalogue().values():
        for sign in signs:
            name = name_of(sign)
            if all(word in name for word in words):
                pieces = name.split()
                (starts if all(any(piece.startswith(word) for piece in pieces) for word in words) else inside).append(sign)
    return starts + inside


SAFE_XFT = 20306  # libXft 2.3.6


def family_of(widget: tk.Misc, font: str, sign: str) -> str:
    """The family Tk takes ``sign`` from. Looking it up draws nothing."""
    return str(widget.tk.call("font", "actual", font, "-displayof", widget._w, "-family", "--", sign))  # type: ignore[attr-defined]


def _colour_family(family: str) -> bool:
    name = family.lower()
    return any(word in name for word in ("color", "colour", "joypixels", "twemoji", "emojione"))


def xft_version() -> int:
    """The version of the libXft that this process has loaded, 20306 for 2.3.6; 0 when that is not known."""
    try:
        return int(ctypes.CDLL("libXft.so.2", mode=os.RTLD_NOLOAD).XftGetVersion())  # never load another copy than Tk's
    except (AttributeError, OSError):  # no such flag on this system, or Tk has the library built in
        return 0


def drawable(widget: tk.Misc, font: str, sign: str) -> bool:
    """Whether ``sign`` can be drawn without risk (see the module text). Remembered for the application."""
    root = widget._root()
    known: dict[str, bool] = root.__dict__.setdefault("_tkraft_emoji", {})
    if sign not in known:
        risky = root.__dict__.get("_tkraft_colour_fonts")
        if risky is None:
            risky = root.__dict__["_tkraft_colour_fonts"] = str(root.tk.call("tk", "windowingsystem")) == "x11" and xft_version() < SAFE_XFT and any(
                _colour_family(str(family)) for family in root.tk.splitlist(root.tk.call("font", "families")))
        if not risky:
            return True
        try:
            known[sign] = not _colour_family(family_of(widget, font, sign))
        except tk.TclError:
            known[sign] = False
    return known[sign]


class _Categories(fieldbox.RowList):
    """The list of categories: choosing one with the mouse or the keys calls ``on_category``."""

    on_category: Callable[[int], Any] | None = None

    def _go(self, row: int, extend: bool = False) -> None:
        super()._go(row, extend)
        if self.on_category is not None and self.current >= 0:
            self.on_category(self.current)


class _Signs(ctl.Control):
    """The squares. Only those in view are drawn."""

    default_size = (COLUMNS * CELL, ROWS * CELL)

    def __init__(self, master: tk.Misc, **options: Any) -> None:
        self.signs: list[str] = []
        self.at = 0  # the square the keys act on
        self.top = 0  # the first row in view
        self._hot = -1
        self.on_pick: Callable[[str], Any] | None = None
        self.on_point: Callable[[str], Any] | None = None
        self.on_scroll: Callable[[str, str], Any] | None = None
        self.empty_text = ""
        super().__init__(master, **options)
        self.listen("<Motion>", lambda event: self._heat(self.index_at(event.x, event.y)))
        self.listen("<Leave>", lambda _event: self._heat(-1))
        self.listen("<ButtonRelease-1>", self._released)
        self.listen("<MouseWheel>", lambda event: self._wheel(-1 if event.delta > 0 else 1))
        self.listen("<Button-4>", lambda _event: self._wheel(-1))
        self.listen("<Button-5>", lambda _event: self._wheel(1))
        self.listen("<Configure>", lambda _event: self._scrolled())
        self.listen("<Key>", self._key)

    @property
    def side(self) -> int:
        return self.px(CELL)

    def _size(self) -> tuple[int, int]:
        width = self.winfo_width() if self.winfo_width() > 3 else int(self.cget("width"))
        height = self.winfo_height() if self.winfo_height() > 3 else int(self.cget("height"))
        return max(1, width // self.side), max(1, height // self.side)

    @property
    def columns(self) -> int:
        return self._size()[0]

    def _rows(self) -> int:
        return -(-len(self.signs) // self.columns)

    def show(self, signs: Iterable[str], empty_text: str = "") -> None:
        self.signs, self.empty_text = list(signs), empty_text
        self.at = self.top = 0
        self._hot = -1
        self._scrolled()

    def box_of(self, index: int) -> tuple[int, int, int, int]:
        row, column = divmod(index, self.columns)
        left, top = column * self.side, (row - self.top) * self.side
        return left, top, left + self.side, top + self.side

    def index_at(self, x: int, y: int) -> int:
        column, row = x // self.side, self.top + y // self.side
        index = row * self.columns + column
        return index if x >= 0 and y >= 0 and column < self.columns and index < len(self.signs) else -1

    def scroll_to(self, *how: str) -> None:
        if how[0] == "moveto":
            self.top = round(float(how[1]) * self._rows())
        else:
            self.top += int(how[1]) * (self._size()[1] if how[2].startswith("page") else 1)
        self._scrolled()

    def _wheel(self, rows: int) -> str:
        self.top += rows
        self._scrolled()
        return "break"

    def _scrolled(self) -> None:
        rows, page = self._rows(), self._size()[1]
        self.top = max(0, min(self.top, rows - page))
        if self.on_scroll is not None:
            self.on_scroll(str(self.top / rows if rows else 0.0), str(min(1.0, (self.top + page) / rows) if rows else 1.0))
        self.invalidate()

    def move(self, index: int) -> None:
        """Put the keys on a square and bring it into view."""
        if not self.signs:
            return
        self.at = max(0, min(len(self.signs) - 1, index))
        row, page = self.at // self.columns, self._size()[1]
        self.top = min(row, max(self.top, row - page + 1))
        self._scrolled()
        self._point(self.at)

    def _point(self, index: int) -> None:
        if self.on_point is not None:
            self.on_point(self.signs[index] if 0 <= index < len(self.signs) else "")

    def _heat(self, index: int) -> None:
        if index != self._hot:
            self._hot = index
            self._point(index)
            self.invalidate()

    def _released(self, event: tk.Event) -> None:
        index = self.index_at(event.x, event.y)
        if index >= 0 and self.enabled:
            self.at = index
            self.invalidate()
            self.pick(index)

    def pick(self, index: int) -> None:
        if self.enabled and 0 <= index < len(self.signs) and drawable(self, str(self.font(1.5)), self.signs[index]) and self.on_pick:
            self.on_pick(self.signs[index])

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        across, page = self._size()
        steps = {"Left": -1, "Right": 1, "Up": -across, "Down": across, "Prior": -across * page, "Next": across * page}
        if event.keysym in steps:
            self.move(self.at + steps[event.keysym])
        elif event.keysym in ("Home", "End"):
            self.move(0 if event.keysym == "Home" else len(self.signs) - 1)
        elif event.keysym in ("Return", "KP_Enter", "space"):
            self.pick(self.at)
        else:
            return None
        return "break"

    def _focus(self, focused: bool) -> None:
        super()._focus(focused)
        if focused:
            self._point(self.at)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        side, across, font = self.side, self.columns, self.font(1.5)
        if not self.signs:
            self.create_text(width / 2, min(height / 2, side * 2), text=self.empty_text, font=self.font(), fill=palette["text_muted"],
                             width=max(1, width - self.px(16)), justify="center", tags="empty")
            return
        for index in range(self.top * across, min(len(self.signs), (self.top + height // side + 1) * across)):
            left, top, right, bottom = self.box_of(index)
            if index == self._hot and self.enabled:
                self.round_rect(left, top, right, bottom, self.px(6), fill=look.lit(self, palette), tags="hot")
            if index == self.at:
                self.ring(left, top, right, bottom, palette, self.px(6))
            x, y, sign = (left + right) / 2, (top + bottom) / 2, self.signs[index]
            if drawable(self, str(font), sign):
                try:
                    self.create_text(x, y, text=sign, font=font, fill=self.ink(palette), tags="sign")
                    continue
                except tk.TclError:
                    pass  # an old Tk that cannot hold a code point above U+FFFF
            self.create_rectangle(x - self.px(8), y - self.px(8), x + self.px(8), y + self.px(8), outline=palette["border"],
                                  dash=(2, 2), tags="missing")


class EmojiPicker(look.StateOption, look.Watchable, tk.Frame):
    """A search box over categories and a grid of emoji."""

    def __init__(
        self,
        master: tk.Misc,
        recent: Iterable[str] = (),
        state: str = "normal",
        outlined: bool = True,
        **options: Any,
    ) -> None:
        self._check_state(state)
        super().__init__(master, **options)
        self._init_watch()
        self._init_state(state)
        self.on_pick: Callable[[str], Any] | None = None
        self._outlined = bool(outlined)
        self._value = ""
        self._recent = self._checked(recent)
        self.names = [RECENT, *catalogue()]
        self._backing = look.Backing(self, radius=12)
        self.search_box = search.SearchBox(self, placeholder="Search emoji", search_on="change", state=state)
        self.categories = _Categories(self, rows=self.names, state=state, width=look.px(self, 100),
                                      height=look.px(self, len(self.names) * fieldbox.ROW))
        self.signs = _Signs(self, state=state)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.signs.scroll_to, takefocus=0)
        self.status = tk.Label(self, anchor="w", borderwidth=0, padx=0, pady=0)
        pad = look.px(self, 10)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)
        self.search_box.grid(row=0, column=0, columnspan=3, sticky="ew", padx=pad, pady=(pad, 8))
        self.categories.grid(row=1, column=0, sticky="nsew", padx=(pad, 8))
        self.signs.grid(row=1, column=1, sticky="nsew")
        self.bar.grid(row=1, column=2, sticky="ns", padx=(0, look.px(self, 4)))
        self.status.grid(row=2, column=0, columnspan=3, sticky="ew", padx=pad, pady=(4, pad))
        self.signs.on_scroll = self.bar.set
        self.signs.on_pick = self._picked
        self.signs.on_point = self._pointed
        self.search_box.watch(self._show)
        self.categories.on_category = self._category_chosen
        self.categories.on_pick = self._category_chosen
        self.search_box.entry.bind("<Down>", lambda _e: self.signs.focus_set() or "break")
        self.search_box.entry.bind("<Return>", lambda _e: self.signs.pick(0) or "break" if self.search_box.value else "break")
        self._category = 0 if self._recent else 1
        look.follow(self, self.restyle)
        self.categories.current = self._category
        self.categories.chosen = [self._category]
        self._show()
        self.restyle()

    # -- what it holds -------------------------------------------------------------------------------
    @staticmethod
    def _checked(recent: Iterable[str]) -> list[str]:
        items = None if isinstance(recent, str) or not isinstance(recent, Iterable) else list(recent)
        if items is None or not all(isinstance(item, str) for item in items):
            raise ValueError(f"recent must be a list of emoji, not {recent!r}")
        known = {sign for signs in catalogue().values() for sign in signs}
        return list(dict.fromkeys(item for item in items if item in known))[:MAX_RECENT]  # a saved list may be old or damaged

    @property
    def value(self) -> str:
        """The emoji picked last, "" before the first pick."""
        return self._value

    @value.setter
    def value(self, emoji: str | None) -> None:
        text = "" if emoji is None else emoji
        if text and not (isinstance(text, str) and any(text in signs for signs in catalogue().values()) and len(text) == 1):
            raise ValueError(f"value must be one emoji or empty, not {emoji!r}")
        if text != self._value:
            self._value = text
            self._changed()

    @property
    def recent(self) -> list[str]:
        """The latest picks, newest first."""
        return list(self._recent)

    @recent.setter
    def recent(self, recent: Iterable[str]) -> None:
        self._recent = self._checked(recent)
        self._show()

    @property
    def category(self) -> str:
        """The category shown, one of ``names``."""
        return self.names[self._category]

    @category.setter
    def category(self, name: str) -> None:
        if name not in self.names:
            raise ValueError(f"category must be one of {', '.join(self.names)}, not {name!r}")
        row = self.names.index(name)
        self.categories.current = row
        self.categories.chosen = [row]
        self._open(row)

    def focus_set(self) -> None:
        self.search_box.focus_set()

    focus = focus_set  # type: ignore[assignment]

    # -- inside --------------------------------------------------------------------------------------
    def _category_chosen(self, row: int) -> None:
        """A click or a key in the list of categories."""
        if self.enabled and (row != self._category or self.search_box.value):
            self._open(row)

    def _open(self, row: int) -> None:
        self._category = row
        if self.search_box.value:
            self.search_box.variable.set("")  # shows the category, also in a disabled picker
        else:
            self._show()

    def _show(self) -> None:
        query = self.search_box.value.strip()
        if query:
            self.signs.show(find(query), "Nothing matches")
        elif self._category == 0:
            self.signs.show(self._recent, "Nothing picked yet")
        else:
            self.signs.show(catalogue()[self.names[self._category]])
        self.status.configure(text="")

    def _pointed(self, sign: str) -> None:
        if not sign:
            text = ""
        elif drawable(self.signs, str(self.signs.font(1.5)), sign):
            text = name_of(sign)
        else:
            text = f"{name_of(sign)}: no safe font"
        self.status.configure(text=ctl.fit_text(look.font(self), text, max(1, self.status.winfo_width() - 4)))

    def _picked(self, sign: str) -> None:
        self._recent = [sign, *(other for other in self._recent if other != sign)][:MAX_RECENT]
        self.value = sign
        if look.alive(self) and self.on_pick is not None:
            self.on_pick(sign)  # the Recent squares are not reordered under the pointer: they are when opened again

    def _apply_enabled(self) -> None:
        for part in (self.search_box, self.categories, self.signs):
            part.configure(state=self.state)
        self.restyle()

    def restyle(self) -> None:
        palette = look.colours(self)
        fill = look.ground(self, palette)
        tk.Frame.configure(self, background=fill)
        self._backing.paint(fill, palette["border"] if self._outlined else "", look.px(self, 1))
        self.status.configure(background=fill, foreground=palette["text_muted"], font=look.font(self))
        fieldbox.paint_bar(self.bar, fill)
        for part in (self.search_box, self.categories, self.signs):
            if part is self.search_box:
                part.restyle()
            else:
                part.invalidate()


__all__ = ["EmojiPicker", "catalogue", "find", "name_of"]
