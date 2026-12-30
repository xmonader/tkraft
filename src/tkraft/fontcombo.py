"""FontCombo: a drop-down list of font families, each name written in its own font. Standard library only.

    font = FontCombo(toolbar, value="DejaVu Sans", recent=saved)
    font.on_change = lambda family: text.configure(font=(family, 11))
    saved = font.recent                      # the families the user chose, the newest first

Typing in the field keeps the families that contain the text. Down, F4 or the arrow button open the list, Up, Down and
the Page keys move in it, Enter chooses and Escape closes. The families the user chose lately stand on top, above a
line. ``fixed_only`` offers the families whose letters all have the same width.

A computer may have hundreds of families and Tk needs about 10 ms to open one. Only the rows in view get their font,
one at a time between events, and at most ``choosers.FACES`` fonts stay open. A symbol font cannot spell its own name,
so its name is in the font of the program with a sample beside it. Emoji fonts are never opened: drawing with colour
glyphs can end a program on X11. Both are told apart by their names, the only thing Tk says about a font.
"""

from __future__ import annotations

import re
import tkinter as tk
from collections.abc import Iterable
from typing import Any

from . import choosers as choosers
from . import ctl as ctl
from . import fieldbox as fieldbox
from . import look as look
from . import overlay as overlay
from . import pickers as pickers

RECENT = 5  # families offered on top
WIDTH = 280  # design pixels: the narrowest list
EMOJI = re.compile(r"emoji|joypixels", re.IGNORECASE)
SYMBOLS = re.compile(r"symbol|dingbat|d050000l|wingding|webding|marlett|awesome|icons?\b|mdl2|mt extra|cursor|barcode", re.IGNORECASE)


class _Rows(choosers._FamilyList):
    """The families, each name in its own font once that is open. The first ``recent`` rows are the recent ones."""

    def __init__(self, master: tk.Misc, faces: choosers._Faces, **options: Any) -> None:
        self.recent = 0
        super().__init__(master, **options)
        self.faces = faces  # one store for every time the list opens

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self._waiting = []
        if not self._rows:
            fieldbox.RowList.draw(self, width, height, palette)
            return
        font, high, inset = self.font(), self.row_height, self.px(1)
        for row in range(self._top, min(len(self._rows), self._top + height // high + 1)):
            y = (row - self._top) * high
            fill = palette["accent_soft"] if row in self._chosen_rows else palette["hover"] if row == self._hot else ""
            ink = self.ink(palette)
            if look.solid(self):
                fill = "" if fill == palette["hover"] == palette["window"] else fill
                if self._lit(row):
                    fill, ink = overlay.chosen(self, palette)
            if fill:
                self.round_rect(0, y + inset, width, y + high - inset, self.px(6), fill=fill)
            name = self._rows[row]
            self.create_text(self.px(10), y + high / 2, anchor="w", font=font, fill=ink, tags=(f"name{row}", "name"),
                             text=ctl.fit_text(font, name, self._room(name, width)))
            if row == self._marked:
                self.create_text(width - self.px(10), y + high / 2, text="\u2713", anchor="e", font=font, fill=ink, tags="tick")
            if row == self.recent - 1:
                self.create_line(self.px(8), y + high - 1, width - self.px(8), y + high - 1, fill=palette["border"], tags="split")
            if not EMOJI.search(name):
                face = self.faces.get(name)
                if face is None:
                    self._waiting.append(row)
                else:
                    self._sample(row, face, palette)
        if self._waiting and self._loader is None:
            self._loader = look.later(self, self._load_one, 1)

    def _room(self, name: str, width: int) -> int:
        """The pixels for a name: less where a tick or a sample stands at the right."""
        return width - self.px(20) - self.px(24) - (self.px(40) if SYMBOLS.search(name) else 0)

    def _sample(self, row: int, face: Any, palette: dict[str, str]) -> None:
        """Show what the font of a row looks like: the name itself, or letters beside the name of a symbol font."""
        name, item = self._rows[row], f"name{row}"
        width = self.winfo_width() if self.winfo_width() > 3 else int(self.cget("width"))
        if SYMBOLS.search(name):
            ink = overlay.chosen(self, palette)[1] if self._lit(row) else palette["text_muted"]
            self.create_text(width - self.px(34), (row - self._top + 0.5) * self.row_height, text="Aa", anchor="e", font=face,
                             fill=ink, tags="face")
        else:
            self.itemconfigure(item, font=face, text=ctl.fit_text(face, name, self._room(name, width)))


class FontCombo(pickers.AutoCombobox):
    """A field with a drop-down list of font families. See the module text."""

    def __init__(
        self,
        master: tk.Misc,
        value: str = "",
        recent: Iterable[str] = (),
        fixed_only: bool = False,
        placeholder: str = "Search fonts",
        max_rows: int = 8,
        state: str = "normal",
        **options: Any,
    ) -> None:
        self._recent: list[str] = []
        self._by_program = True  # a value that the program sets is not a choice of the user
        self._fixed_only = False
        self._fixed: choosers._FixedFonts | None = None
        self._panel: choosers._Panel | None = None
        super().__init__(master, items=choosers.font_families(master), strict=True, max_rows=max_rows, placeholder=placeholder,
                         state=state, **options)
        self._faces = choosers._Faces(self)
        self._fixed_only = bool(fixed_only)
        self.recent = recent
        self.value = value
        self._by_program = False
        self.entry.bind("<FocusIn>", lambda _event: self.entry.selection_range(0, "end"), add="+")
        self.entry.bind("<Button-1>", self._clicked_entry, add="+")

    # -- what is offered

    @property
    def value(self) -> str:
        return self._value

    @value.setter
    def value(self, value: str | None) -> None:
        before, self._by_program = self._by_program, True
        try:
            pickers.AutoCombobox.value.fset(self, value)  # type: ignore[attr-defined]
        finally:
            self._by_program = before

    @property
    def recent(self) -> list[str]:
        """The families chosen lately, the newest first."""
        return list(self._recent)

    @recent.setter
    def recent(self, families: Iterable[str]) -> None:
        if isinstance(families, str) or not isinstance(families, Iterable):
            raise ValueError(f"recent must be a list of family names, not {families!r}")
        names = list(families)
        if not all(isinstance(name, str) for name in names):
            raise ValueError(f"recent must be a list of family names, not {names!r}")
        # a list saved on another computer may name fonts that this one does not have: they are left out
        known = {name.casefold(): name for name in reversed(self._items)}
        found = (known.get(name.casefold()) for name in names)
        self._recent = list(dict.fromkeys(name for name in found if name is not None))[:RECENT]
        if self.is_open:
            self._refresh_list()

    @property
    def fixed_only(self) -> bool:
        return self._fixed_only

    @fixed_only.setter
    def fixed_only(self, on: bool) -> None:
        self._fixed_only = bool(on)
        if not self._fixed_only:
            self._stop_looking()
        if self._value and self._canonical(self._value) is None:
            self.value = ""  # the chosen family is not one of those offered now
        if self.is_open:
            self._look_for_fixed()
            self._refresh_list()

    def _finder(self) -> choosers._FixedFonts:
        if self._fixed is None:
            families = [name for name in self._items if not EMOJI.search(name)]  # those are never opened
            self._fixed = choosers._FixedFonts(self, families, self._found_more)
        return self._fixed

    def _look_for_fixed(self) -> None:
        if self._fixed_only:
            finder = self._finder()
            if not finder.left:
                finder.start()

    def _stop_looking(self) -> None:
        if self._fixed is not None:
            self._fixed.stop()
            self._fixed = None

    def _found_more(self) -> None:
        rows = self._list
        if not self.is_open or rows is None:
            return
        top = rows.top
        first = self._shown[top] if 0 < top < len(self._shown) else None
        self._refresh_list()
        if first in self._shown:  # the lines that came in above must not move what the user scrolled to
            rows.top = self._shown.index(first)

    def _is_fixed(self, family: str) -> bool:
        if EMOJI.search(family):
            return False
        finder = self._finder()
        if family not in finder.known:
            finder.known[family] = finder.is_fixed(family)
        return finder.known[family]

    def _canonical(self, text: str) -> str | None:
        found = super()._canonical(text)
        return None if found is None or (self._fixed_only and not self._is_fixed(found)) else found

    @property
    def items(self) -> list[str]:
        return list(self._items)

    @items.setter
    def items(self, items: Iterable[str]) -> None:
        self._stop_looking()
        self._items = [str(item) for item in items]
        if self._popup is not None and self._popup.is_open:
            self._look_for_fixed()
            self._refresh_list()

    # -- the list

    def open_list(self) -> None:
        if self.state != "normal":
            return
        if self._popup is None or not self._popup.is_open:
            self._popup = fieldbox.Drop(self, self._popup_closed, palette=self._override)
            panel = choosers._Panel(self._popup.body, _Rows, self.px(WIDTH), self.px(fieldbox.ROW), faces=self._faces, focusable=False)
            panel.backing.destroy()  # the drop-down is the box already
            panel.backing = None
            panel.restyle()
            panel.pack(fill="both", expand=True)
            self._panel, self._list = panel, panel.rows
            self._list.on_pick = self._clicked
            self._list.listen("<Motion>", self._hover)
            self._look_for_fixed()
        self._refresh_list()

    def _refresh_list(self) -> None:
        rows = self._list
        if not isinstance(rows, _Rows) or self._panel is None or self._popup is None:
            return
        typed = self._text.get().strip() if self._dirty else ""
        kept = self.active if self._navigated else None
        below = self._active >= rows.recent  # a recent family has a second line, further down
        names, searching = self._items, False
        if self._fixed_only:
            finder = self._finder()
            names = [name for name in names if finder.known.get(name)]
            searching = bool(finder.left)
        if typed:
            self._shown, rows.recent = pickers.matches(names, typed), 0
        else:
            offered = set(names)
            top = [name for name in self._recent if name in offered]
            self._shown, rows.recent = top + names, len(top)
        rows.empty_text = "Looking for fixed-width fonts\u2026" if searching else "No font has this name"
        if rows.rows != self._shown:
            rows.rows = self._shown
        high = max(1, min(self.max_rows, len(self._shown))) * rows.row_height
        rows.configure(height=high)
        self._panel.configure(height=high + 2 * look.px(self, 4))
        rows.marked = self._shown.index(self._value) if self._value in self._shown else -1
        if kept in self._shown:
            start = rows.recent if below and kept in self._shown[rows.recent :] else 0
            self._active = self._shown.index(kept, start)
        elif typed:
            exact = self._canonical(typed)
            self._active = self._shown.index(exact) if exact in self._shown else 0 if self._shown else -1
        else:  # the list opens at the chosen family, unless recent ones are to be seen at the top
            self._active = rows.marked if rows.marked < rows.recent or not rows.recent else -1
        self._popup.show(width=max(self.winfo_width(), self.px(WIDTH)))
        self._highlight()
        if rows.recent and not typed and not self._navigated:
            rows.top = 0
        self.restyle()

    def _popup_closed(self) -> None:
        self._panel = None
        super()._popup_closed()

    # -- choosing

    def _accept(self, text: str) -> None:
        chosen = bool(text) and not self._by_program
        if chosen:  # before the change is announced, so that a handler reads the new list
            self._recent = [text, *(name for name in self._recent if name != text)][:RECENT]
        super()._accept(text)
        if chosen and look.alive(self):
            self.entry.selection_range(0, "end")  # the next letters start a new search

    def _clicked_entry(self, _event: tk.Event) -> None:
        if self.state == "normal" and self.entry.focus_get() is not self.entry:
            look.later(self, lambda: self.entry.selection_range(0, "end"))


__all__ = ["FontCombo"]
