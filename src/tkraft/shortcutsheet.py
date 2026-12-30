"""ShortcutSheet: a window that lists the keyboard shortcuts of a program, in groups, with a search. Standard library only.

    save = actions.Action(root, "&Save", "<Control-s>")
    save.category = "File"                                     # the group it is listed under
    sheet = ShortcutSheet(root, [save, ("Zoom in", "Ctrl++", "View")], bind_keys=True)
    sheet.open()                                               # also F1 and Ctrl+? with bind_keys

An entry is an ``actions.Action`` (its caption, its shortcut and, when the program sets one, its ``category``
attribute), a tuple ``(title, shortcut)`` or ``(title, shortcut, category)``, or a dict with those three names. A
shortcut is a Tk sequence such as ``<Control-s>`` or text such as ``Ctrl+S``; the keys are drawn as key caps with the
names of the platform (``⌘`` on macOS). Entries without a shortcut are left out. Actions are read each time the sheet
opens, so it shows what they are then.

Two different commands with the same shortcut are reported with a ``UserWarning`` and listed in ``duplicates``.
Typing searches titles, groups and keys; Up, Down and the Page keys scroll; Escape empties the search and then closes.
"""

from __future__ import annotations

import tkinter as tk
import warnings
from collections.abc import Iterable
from dataclasses import dataclass
from tkinter import ttk
from typing import Any

from . import actions as actions
from . import choosers as choosers
from . import ctl as ctl
from . import dialogs as dialogs
from . import fieldbox as fieldbox
from . import look as look
from . import search as search

WIDTH, HEIGHT = 520, 416  # design pixels of the list
ORDER = ("Control", "Alt", "Shift", "Super", "Meta", "Command")
MODIFIERS = {"ctrl": "Control", "control": "Control", "alt": "Alt", "option": "Alt", "shift": "Shift", "cmd": "Command",
             "command": "Command", "super": "Super", "win": "Super", "meta": "Meta"}
TYPES = ("Key", "KeyPress", "Button", "ButtonPress")
CLICKS = {"1": "Click", "2": "Middle click", "3": "Right click"}
SYMBOLS = {"minus": "-", "plus": "+", "equal": "=", "comma": ",", "period": ".", "slash": "/", "backslash": "\\",
           "semicolon": ";", "colon": ":", "apostrophe": "'", "quotedbl": '"', "bracketleft": "[", "bracketright": "]",
           "braceleft": "{", "braceright": "}", "grave": "`", "asciitilde": "~", "question": "?", "exclam": "!", "at": "@",
           "numbersign": "#", "dollar": "$", "percent": "%", "asciicircum": "^", "ampersand": "&", "asterisk": "*",
           "parenleft": "(", "parenright": ")", "underscore": "_", "bar": "|", "less": "<", "greater": ">"}
NAMED = {"enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape", "space": "space", "tab": "Tab",
         "pageup": "Prior", "page up": "Prior", "pgup": "Prior", "pagedown": "Next", "page down": "Next", "pgdn": "Next", "del": "Delete", "delete": "Delete",
         "backspace": "BackSpace", "insert": "Insert", "home": "Home", "end": "End", "up": "Up", "down": "Down",
         "left": "Left", "right": "Right"}
SHOWN = {"Return": "Enter", "Escape": "Esc", "space": "Space", "Prior": "Page Up", "Next": "Page Down", "BackSpace": "Backspace",
         "Up": "\u2191", "Down": "\u2193", "Left": "\u2190", "Right": "\u2192", "ISO_Left_Tab": "Tab", "KP_Enter": "Num Enter",
         "KP_Add": "Num +", "KP_Subtract": "Num -", "KP_Multiply": "Num *", "KP_Divide": "Num /"}
MAC_KEYS = {"Return": "Return", "BackSpace": "\u232b", "Delete": "\u2326"}
MAC = {"Control": "\u2303", "Alt": "\u2325", "Shift": "\u21e7", "Command": "\u2318", "Super": "\u2318", "Meta": "\u2318"}
NAMES = {"win32": {"Control": "Ctrl", "Super": "Win", "Meta": "Win", "Command": "Win"}, "x11": {"Control": "Ctrl", "Command": "Cmd"}}

Chord = tuple[tuple[str, ...], str]  # modifiers in ORDER and a keysym, a letter always small


def _chord(modifiers: Iterable[str], key: str) -> Chord:
    found = set(modifiers)
    return tuple(name for name in ORDER if name in found), key


def _from_sequence(part: str, shortcut: str) -> Chord:
    words = part[1:-1].split("-")
    modifiers: list[str] = []
    clicks, kind, key = "", "", words[-1]
    for word in words[:-1]:
        if word in TYPES:
            kind = word
        elif word in ("Double", "Triple"):
            clicks = word + " "
        elif word in ("Mod1", "Mod2", "Mod4"):
            modifiers.append({"Mod1": "Command", "Mod2": "Alt", "Mod4": "Super"}[word])
        elif word.lower() in MODIFIERS:
            modifiers.append(MODIFIERS[word.lower()])
        else:
            raise ValueError(f"{shortcut!r} is not a shortcut: {word!r} is no modifier")
    if not key or key in (*TYPES, "Double", "Triple") or key.lower() in MODIFIERS:
        raise ValueError(f"{shortcut!r} is not a shortcut: it names no key")
    if kind.startswith("Button") or (key.isdigit() and len(key) == 1 and not kind):  # Tk reads <1> as a mouse button
        return _chord(modifiers, clicks + CLICKS.get(key, f"Button {key}"))
    if len(key) == 1 and key.isalpha() and key.isupper():
        modifiers.append("Shift")
        key = key.lower()
    return _chord(modifiers, clicks + key)


def _from_text(shortcut: str) -> Chord:
    if shortcut == "+" or shortcut.endswith("++"):  # the plus key itself
        modifiers, key = shortcut[:-1].rstrip("+").split("+") if len(shortcut) > 1 else [], "+"
    else:
        *modifiers, key = shortcut.split("+")
    modifiers, key = [name.strip().lower() for name in modifiers], key.strip()
    if not key or key.lower() in MODIFIERS or any(name not in MODIFIERS for name in modifiers):
        raise ValueError(f"{shortcut!r} is not a shortcut such as Ctrl+Shift+S")
    keysym = next((name for name, symbol in SYMBOLS.items() if symbol == key), None)
    if keysym is None:
        if len(key) == 1:
            keysym = key.lower()
        elif key[0] in "fF" and key[1:].isdigit():
            keysym = key.upper()  # the function keys, F1 and so on
        else:
            keysym = NAMED.get(key.lower(), key)
    return _chord((MODIFIERS[name] for name in modifiers), keysym)


def parse_shortcut(master: tk.Misc, shortcut: str) -> tuple[Chord, ...]:
    """The key presses of a Tk sequence, a virtual event or text such as ``Ctrl+S``; empty for empty text."""
    if not isinstance(shortcut, str):
        raise ValueError(f"a shortcut must be text, not {shortcut!r}")
    text = shortcut.strip()
    if not text:
        return ()
    if text.startswith("<<"):
        try:
            physical = master.event_info(text)
        except tk.TclError:
            physical = ()
        if not physical:
            raise ValueError(f"{shortcut!r} is not a shortcut: no keys are bound to this virtual event")
        text = str(physical[0])
    if text.startswith("<") and text.endswith(">"):
        parts = text[1:-1].split("><")
        return tuple(_from_sequence(f"<{part}>", shortcut) for part in parts)
    if len(text) > 1 and text.startswith("<"):
        raise ValueError(f"{shortcut!r} is not a shortcut: the sequence is not closed")
    return (_from_text(text),)


def key_caps(chord: Chord, windowing: str) -> list[str]:
    """What is written on the key caps of one key press, for ``x11``, ``win32`` or ``aqua``."""
    modifiers, key = chord
    aqua = windowing == "aqua"
    names = MAC if aqua else NAMES.get(windowing, NAMES["x11"])
    shown = (MAC_KEYS.get(key) if aqua else None) or SHOWN.get(key) or SYMBOLS.get(key) or (key.upper() if len(key) == 1 else key)
    return [*(names.get(name, name) for name in modifiers), shown]


@dataclass(frozen=True)
class _Entry:
    title: str
    chords: tuple[Chord, ...]
    category: str
    source: Any  # what tells two commands apart


class _List(fieldbox.RowList):
    """Group headings and commands with their key caps. The keys scroll; nothing is chosen."""

    def __init__(self, master: tk.Misc, **options: Any) -> None:
        self.entries: list[_Entry | None] = []  # None where the row is a heading
        super().__init__(master, **options)

    def show(self, rows: list[tuple[str, _Entry | None]]) -> None:
        self.entries = [entry for _title, entry in rows]
        self.rows = [title for title, _entry in rows]
        self.top = 0

    def _pointer_pressed(self, _event: tk.Event) -> None:
        pass

    def _pointer_moved(self, _event: tk.Event) -> None:
        pass

    def _key_pressed(self, event: tk.Event) -> str | None:
        moves = {"Up": -1, "Down": 1, "Prior": -self._page(), "Next": self._page(), "Home": -len(self._rows), "End": len(self._rows)}
        if event.keysym not in moves:
            return None
        self.top = self.top + moves[event.keysym]
        return "break"

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if not self._rows:
            super().draw(width, height, palette)
            return
        windowing = str(self.tk.call("tk", "windowingsystem"))
        high, pad = self.row_height, self.px(10)
        font, bold, small = self.font(), self.font(weight="bold"), self.font(factor=0.92)
        classic = self.classic
        for row in range(self._top, min(len(self._rows), self._top + height // high + 1)):
            middle = (row - self._top) * high + high / 2
            entry = self.entries[row]
            if entry is None:
                self.create_text(pad, middle, text=ctl.fit_text(bold, self._rows[row], width - 2 * pad), anchor="w", font=bold,
                                 fill=palette["text_muted"], tags="heading")
                continue
            right, half = width - pad, small.metrics("linespace") // 2 + self.px(3)
            for place, chord in enumerate(reversed(entry.chords)):
                if place:
                    self.create_text(right - self.px(2), middle, text="then", anchor="e", font=small, fill=palette["text_muted"], tags="then")
                    right -= small.measure("then") + self.px(8)
                for label in reversed(key_caps(chord, windowing)):
                    wide = max(2 * half, small.measure(label) + self.px(12))
                    self.round_rect(right - wide, middle - half, right, middle + half, self.px(5),
                                    fill=palette["window"] if classic else palette["surface_alt"],
                                    outline="" if classic else palette["border"], width=self.px(1), tags="cap", relief="raised")
                    self.create_text(right - wide / 2, middle, text=label, font=small, fill=palette["text"], tags="key")
                    right -= wide + self.px(4)
            self.create_text(pad, middle, text=ctl.fit_text(font, self._rows[row], right - 2 * pad), anchor="w", font=font,
                             fill=palette["text"], tags="title")


class _Window(dialogs._Modal):
    def __init__(self, master: tk.Misc, sheet: ShortcutSheet, entries: list[_Entry]) -> None:
        super().__init__(master, sheet.title)
        self.sheet_owner, self.entries = sheet, entries
        self.heading(self.body, sheet.title, WIDTH).pack(anchor="w", pady=(0, self.px(12)))
        self.search = search.SearchBox(self.body, placeholder="Search shortcuts")
        self.search.pack(fill="x")
        high = max(4 * self.px(fieldbox.ROW), min(self.px(HEIGHT), self.winfo_screenheight() - self.px(240)))
        self.panel = choosers._Panel(self.body, _List, self.px(WIDTH), high)
        self.panel.pack(fill="both", expand=True, pady=(self.px(8), 0))
        self.list: _List = self.panel.rows
        row = ttk.Frame(self.body)
        row.pack(fill="x", pady=(self.px(16), 0))
        self.close_button = self.button(row, "Close", sheet.close, "Accent.TButton")
        for key in ("<Return>", "<KP_Enter>"):
            self.close_button.bind(key, lambda _event: sheet.close() or "break")
        entry = self.search.entry
        for key in ("Up", "Down", "Prior", "Next"):
            entry.bind(f"<{key}>", lambda event: self.list._key_pressed(event) or "break")
        entry.bind("<Escape>", lambda _event: (self.search.clear() if self.search.value else sheet.close()) or "break")
        self.bind("<Escape>", lambda _event: sheet.close())
        for sequence in sheet._sequences():
            self.bind(sequence, lambda _event: sheet.close() or "break")
        self.protocol("WM_DELETE_WINDOW", sheet.close)
        self.search.on_change = lambda _text: self.fill()
        self.first_focus = entry
        self.fill()

    def fill(self) -> None:
        words = self.search.value.casefold().split()
        windowing = str(self.tk.call("tk", "windowingsystem"))
        groups: dict[str, list[_Entry]] = {"": []}
        for entry in self.entries:
            found = groups.setdefault(entry.category, [])
            keys = " ".join("+".join(key_caps(chord, windowing)) + " " + "+".join((*chord[0], chord[1])) for chord in entry.chords)
            text = f"{entry.title} {entry.category} {keys}".casefold()
            if all(word in text for word in words):
                found.append(entry)
        rows: list[tuple[str, _Entry | None]] = []
        for category, found in groups.items():
            if category and found:
                rows.append((category, None))
            rows.extend((entry.title, entry) for entry in found)
        self.list.empty_text = "No shortcut matches" if words else "No shortcuts"
        self.list.show(rows)


class ShortcutSheet:
    """The window of a program's keyboard shortcuts. See the module text."""

    def __init__(self, master: tk.Misc, entries: Iterable[Any] = (), title: str = "Keyboard shortcuts", bind_keys: bool = False) -> None:
        self.master = master
        self.title = str(title)
        self._window: _Window | None = None
        self._before: tk.Misc | None = None
        self._warned: set[tuple[tuple[Chord, ...], tuple[str, ...]]] = set()
        self._bindings: list[tuple[str, str]] = []
        self._bound = master.winfo_toplevel()  # kept: the master may be gone when the keys are given back
        self._given: list[Any] = []
        self.set_entries(entries)
        if bind_keys:
            window = self._bound
            for sequence in ("<F1>", "<Control-question>", *(("<Command-question>",) if self._aqua() else ())):
                self._bindings.append((sequence, window.bind(sequence, lambda _event: self.toggle() or "break", add="+")))

    def _aqua(self) -> bool:
        return str(self.master.tk.call("tk", "windowingsystem")) == "aqua"

    def _sequences(self) -> list[str]:
        return [sequence for sequence, _identifier in self._bindings]

    # -- what is listed

    def set_entries(self, entries: Iterable[Any] | None) -> None:
        """What is listed from now on. Raises ValueError for an entry that cannot be read and keeps the old ones."""
        if entries is None:
            entries = ()
        if isinstance(entries, (str, dict)) or not isinstance(entries, Iterable):
            raise ValueError(f"entries must be a list of actions, tuples or dicts, not {entries!r}")
        given = list(entries)
        read = self._read(given)
        self._given = given
        self._warn(read)
        if self._window is not None and self.is_open:
            self._window.entries = read
            self._window.fill()

    def _read(self, given: list[Any]) -> list[_Entry]:
        found: dict[_Entry, None] = {}  # in order, and one of each
        for item in given:
            entry = self._entry(item)
            if entry is not None:
                found[entry] = None
        return list(found)

    def _entry(self, item: Any) -> _Entry | None:
        source: Any = None
        if isinstance(item, actions.Action):
            title = actions.split_caption(str(item.text))[0] or str(item.tooltip)
            shortcut, category, source = item.shortcut, getattr(item, "category", ""), item
            if not title:
                return None  # a key with nothing to say about it
        elif isinstance(item, dict) and {"title", "shortcut"} <= set(item) <= {"title", "shortcut", "category"}:
            title, shortcut, category = item["title"], item["shortcut"], item.get("category", "")
        elif isinstance(item, (tuple, list)) and len(item) in (2, 3):
            title, shortcut, category = (*item, "")[:3]
        else:
            raise ValueError(f"an entry must be an Action, (title, shortcut, category) or a dict of them, not {item!r}")
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"the title of a shortcut must be text, not {title!r}")
        category = "" if category is None else str(category)
        chords = parse_shortcut(self.master, shortcut or "")
        if not chords:
            return None
        title = " ".join(title.split())
        return _Entry(title, chords, " ".join(category.split()), source if source is not None else (title, category))

    def _conflicts(self, entries: list[_Entry]) -> list[tuple[tuple[Chord, ...], list[str]]]:
        used: dict[tuple[Chord, ...], dict[Any, str]] = {}
        for entry in entries:
            used.setdefault(entry.chords, {})[entry.source] = entry.title
        return [(chords, list(titles.values())) for chords, titles in used.items() if len(titles) > 1]

    def _text(self, chords: tuple[Chord, ...]) -> str:
        windowing = str(self.master.tk.call("tk", "windowingsystem"))
        return " ".join("+".join(key_caps(chord, windowing)) for chord in chords)

    def _warn(self, entries: list[_Entry]) -> None:
        for chords, titles in self._conflicts(entries):
            seen = (chords, tuple(titles))
            if seen not in self._warned:
                self._warned.add(seen)
                warnings.warn(f"the shortcut {self._text(chords)} is given to {' and '.join(map(repr, titles))}", UserWarning,
                              stacklevel=3)

    @property
    def duplicates(self) -> list[tuple[str, list[str]]]:
        """Each shortcut that more than one command has, with their titles."""
        return [(self._text(chords), titles) for chords, titles in self._conflicts(self._read(self._given))]

    # -- the window

    @property
    def is_open(self) -> bool:
        return self._window is not None and not self._window._closed

    def open(self) -> None:
        """Show the window; it does not wait. Opening an open sheet puts the keyboard back in its search."""
        if self.is_open and self._window is not None:
            self._window.search.entry.focus_force()
            return
        entries = self._read(self._given)
        self._warn(entries)
        try:
            self._before = self.master.focus_get()
        except KeyError:
            self._before = None  # a window that tkinter does not know, such as the list of a combobox
        self._window = _Window(self.master, self, entries)
        self._window.popup()

    def close(self) -> None:
        window, self._window = self._window, None
        before, self._before = self._before, None
        if window is not None:
            window.dismiss()
            if before is not None and look.alive(before):
                before.focus_force()

    def toggle(self) -> None:
        self.close() if self.is_open else self.open()

    def destroy(self) -> None:
        """Close the window and give back the keys that ``bind_keys`` took."""
        self.close()
        for sequence, identifier in self._bindings:
            look.unbind(self._bound, sequence, identifier)
        self._bindings = []


__all__ = ["ShortcutSheet", "key_caps", "parse_shortcut"]
