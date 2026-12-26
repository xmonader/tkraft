"""The list of suggestions of a ``CodeEditor``. Standard library only.

    def names(context):
        return [Completion("total", "variable", "float"), "table"]

    editor.completer = names

A completer gets a ``CompletionContext`` and returns strings or ``Completion`` objects. The editor filters them by what
was typed, so it may return more than fits. One that needs time returns nothing (or what it knows already), keeps the context
and calls ``context.offer(items)`` later, from any thread. The offer is ignored when the cursor has left the word by then.

The list is a window that never takes the keyboard focus: the text keeps it and passes the keys of the list on.
"""

from __future__ import annotations

import builtins
import keyword
import re
import threading
import tkinter as tk
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import look as look
from . import overlay as overlay
from . import thread as thread
from .code_buffer import Buffer, Change, Place
from .code_language import BUILTINS

WAIT = 120  # milliseconds without a key before the list opens by itself
ROWS = 8  # the most lines in view
NARROWEST, WIDEST = 220, 520  # of the list, in design pixels
MEASURED = 200  # suggestions that the width is made for
WORD = re.compile(r"[^\W\d]\w*")
# The colour of a kind is that of a syntax tag; other kinds are grey.
KIND_TAGS = {"keyword": "keyword", "builtin": "builtin", "function": "definition", "method": "definition", "class": "decorator", "type": "decorator",
             "module": "string", "variable": "number", "field": "number", "property": "number", "constant": "number"}


@dataclass(frozen=True)
class Completion:
    """A suggestion: ``text`` is shown and compared with what was typed, ``kind`` (such as ``function``, ``class``, ``variable``,
    ``keyword``) gives the mark in front, ``detail`` is shown at the right, and ``insert`` is put into the text (``text`` when it
    is None)."""

    text: str
    kind: str = ""
    detail: str = ""
    insert: str | None = None

    def __post_init__(self) -> None:
        for name in ("text", "kind", "detail"):
            if not isinstance(getattr(self, name), str):
                raise ValueError(f"{name} must be text, not {getattr(self, name)!r}")
        if not self.text:
            raise ValueError("text must not be empty, not ''")
        if self.insert is not None and not isinstance(self.insert, str):
            raise ValueError(f"insert must be text or None, not {self.insert!r}")

    @property
    def inserted(self) -> str:
        return self.text if self.insert is None else self.insert


Completer = Callable[["CompletionContext"], Iterable["str | Completion"] | None]


def as_completions(items: Iterable[str | Completion] | None) -> list[Completion]:
    """Strings and completions as completions. ``ValueError`` for anything else."""
    if items is None:
        return []
    if isinstance(items, str):
        raise ValueError(f"items must be a list of texts or Completion objects, not {items!r}")
    found = []
    for item in items:
        if not isinstance(item, (str, Completion)):
            raise ValueError(f"items must hold texts or Completion objects, not {item!r}")
        if item != "":
            found.append(Completion(item) if isinstance(item, str) else item)
    return found


class CompletionContext:
    """What a completer knows: ``line`` (from 1), ``column`` (from 0), ``prefix`` (the part of the word before the cursor),
    ``explicit`` (asked for with Ctrl+Space), and the ``source`` as it was when the completer was called."""

    def __init__(self, line: int, column: int, prefix: str, explicit: bool, lines: list[str], words: Callable[[], list[str]],
                 offer: Callable[[CompletionContext, list[Completion]], None]) -> None:
        self.line, self.column, self.prefix, self.explicit = line, column, prefix, explicit
        self._lines, self._words, self._offer = lines, words, offer

    @property
    def source(self) -> str:
        """The whole text."""
        return "\n".join(self._lines)

    @property
    def line_text(self) -> str:
        """The line with the cursor."""
        return self._lines[self.line - 1]

    def words(self) -> list[str]:
        """The names in the document, in alphabetical order, without the one being typed. For the Tk thread only."""
        return self._words()

    def offer(self, items: Iterable[str | Completion]) -> None:
        """Add suggestions that came later. Any thread may call this; nothing happens when the cursor has moved on."""
        self._offer(self, as_completions(items))


def word_completer(context: CompletionContext) -> list[Completion]:
    """The words of the document, for a language the library does not know."""
    return [Completion(word, "word") for word in context.words()]


def python_completer(context: CompletionContext) -> list[Completion]:
    """Python's keywords and built-in names and the words of the document."""
    words = context.words()
    known = {*keyword.kwlist, *BUILTINS}
    found = [Completion(word, "word") for word in words if word not in known]
    found += [Completion(word, "keyword", "keyword") for word in keyword.kwlist]
    for word in BUILTINS:
        if not word.startswith("_"):
            found.append(Completion(word, "class" if isinstance(getattr(builtins, word), type) else "builtin", "built-in"))
    return sorted(found, key=lambda item: (item.text.casefold(), item.text))


def ranked(items: list[Completion], prefix: str) -> list[Completion]:
    """The items that fit ``prefix``: first those that start with it, then those that do in other letters (upper or lower case),
    then those that hold it anywhere. Items of one group keep their order."""
    if not prefix:
        return list(items)
    folded = prefix.casefold()
    same, start, inside = [], [], []
    for item in items:
        if item.text.startswith(prefix):
            same.append(item)
        else:
            place = item.text.casefold().find(folded)
            if place == 0:
                start.append(item)
            elif place > 0:
                inside.append(item)
    exact = [item for item in same if item.text == prefix]
    return exact + [item for item in same if item.text != prefix] + start + inside


class Words:
    """The names in a buffer and how often each occurs, kept up to date line by line once they were asked for."""

    def __init__(self, buffer: Buffer) -> None:
        self.buffer = buffer
        self._counts: Counter[str] | None = None
        self._before: list[str] = []

    def forget(self) -> None:
        self._counts, self._before = None, []

    def change(self, change: Change) -> None:
        if self._counts is None:
            return
        first, last = change.start[0] - 1, change.old_end[0]
        fresh = self.buffer.lines[first:change.new_end[0]]
        for line in self._before[first:last]:
            for word in WORD.findall(line):
                self._counts[word] -= 1
                if self._counts[word] <= 0:
                    del self._counts[word]
        for line in fresh:
            self._counts.update(WORD.findall(line))
        self._before[first:last] = fresh

    def all(self, typed: str = "") -> list[str]:
        """Every word in alphabetical order. ``typed`` is left out when it occurs only once: where it is being typed."""
        if self._counts is None:
            self._before = list(self.buffer.lines)
            self._counts = Counter(WORD.findall("\n".join(self._before)))
        return sorted(word for word, count in self._counts.items() if count > 1 or word != typed)


# -- the window ------------------------------------------------------------------------------------------------


class SuggestionList(fieldbox.RowList):
    """The rows of the pop-up: a mark for the kind, the text with the typed part standing out, and the detail."""

    def __init__(self, master: tk.Misc, text: tk.Text) -> None:
        self.items: list[Completion] = []
        self.typed = ""
        self._text = text
        super().__init__(master, focusable=False)

    def _take_focus(self, _event: tk.Event) -> None:
        """The text keeps the focus."""

    def fill(self, items: list[Completion], typed: str) -> None:
        self.items, self.typed = items, typed
        self.rows = [item.text for item in items]
        self.top = 0
        self._go(0)

    def wanted_width(self) -> int:
        """How wide the first suggestions are."""
        font, small = look.font(self, "TkFixedFont"), self.font(0.92)
        some = self.items[:MEASURED]
        name = max((item.text for item in some), key=len, default="")
        detail = max((item.detail for item in some), key=len, default="")
        return font.measure(name[:200]) + (small.measure(detail[:200]) + self.px(24) if detail else 0) + self.px(18 + 3 * 10)

    def _colour(self, kind: str, palette: dict[str, str]) -> str:
        tag = KIND_TAGS.get(kind, "")
        return str(self._text.tag_cget(tag, "foreground")) if tag else palette["text_muted"]

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        font, small, letter = look.font(self, "TkFixedFont"), self.font(0.92), self.font(0.82, "bold")
        strong = look.font(self, "TkFixedFont", weight="bold")
        high, pad, box = self.row_height, self.px(8), self.px(18)
        folded = self.typed.casefold()
        for row in range(self.top, min(len(self.items), self.top + height // high + 1)):
            item, y = self.items[row], (row - self.top) * high
            middle = y + high / 2
            fill = palette["accent_soft"] if row == self.current else palette["hover"] if row == self._hot else ""
            ink, quiet, match = palette["text"], palette["text_muted"], palette["accent"]
            if look.solid(self):  # the chosen row is filled from side to side, and its text takes the colour that reads on it
                lit = look.lit(self, palette)
                fill = "" if row != self.current and lit == palette["surface"] else fill
                if row == self.current:
                    fill, ink = look.chosen(self, palette)
                    quiet = match = ink
            if fill:
                edge = 0 if self.classic else 1
                self.round_rect(0, y + edge, width, y + high - edge, self.px(6), fill=fill)
            if item.kind:
                colour = self._colour(item.kind, palette)
                badge = palette["surface"] if self.classic else look.blend(self, palette["surface"], colour, 0.2)
                self.round_rect(pad, middle - box / 2, pad + box, middle + box / 2, self.px(4), fill=badge, outline=colour if self.classic else "")
                self.create_text(pad + box / 2, middle, text=item.kind[0].upper(), font=letter, fill=colour)
            left = 2 * pad + box
            text = ctl.fit_text(font, item.text.replace("\n", " "), width - left - pad)
            place = text.casefold().find(folded) if folded else -1
            parts = [(text, font)] if place < 0 else [(text[:place], font), (text[place:place + len(folded)], strong), (text[place + len(folded):], font)]
            x = left
            for part, face in parts:
                if part:
                    self.create_text(x, middle, text=part, anchor="w", font=face, fill=match if face is strong else ink)
                    x += face.measure(part)
            detail = ctl.fit_text(small, item.detail.replace("\n", " "), round(width - pad - x - self.px(16)))
            if len(detail) > 1:
                self.create_text(width - pad, middle, text=detail, anchor="e", font=small, fill=quiet)


class SuggestionWindow(fieldbox.Drop):
    """The pop-up at the cursor."""

    def __init__(self, text: tk.Text, on_pick: Callable[[int], None], on_close: Callable[[], None], palette: dict[str, str] | None) -> None:
        super().__init__(text, on_close, palette=palette)
        self.list = SuggestionList(self.body, text)
        self.list.on_pick = on_pick
        self.bar = ttk.Scrollbar(self.body, orient="vertical", command=self.list.scroll_to, takefocus=0)
        self.list.on_scroll = look.hide_when_not_needed(self.bar)
        self.body.columnconfigure(0, weight=1)
        self.body.rowconfigure(0, weight=1)
        self.list.grid(row=0, column=0, sticky="nsew")
        self.bar.grid(row=0, column=1, sticky="ns")
        self.bar.grid_remove()
        if palette:
            self.list.apply_palette(palette)
        self.restyle()
        self._place: tuple[int, int, int, int] | None = None

    def restyle(self) -> None:
        super().restyle()
        if hasattr(self, "bar"):  # the base class calls this before the list is made
            fieldbox.paint_bar(self.bar, look.colours(self.owner, self._handed)["surface"])

    def stand(self, x: int, top: int, bottom: int) -> None:
        """Open or move to a line of text whose word starts at ``x`` on the screen: under it, or above it when only there is room."""
        inset, screen_wide, screen_high = self.sheet.inset, self.winfo_screenwidth(), self.winfo_screenheight()
        most = min(ROWS, max(1, (max(top, screen_high - bottom) - 2 * inset) // self.list.row_height))
        rows = min(most, len(self.list.items))
        bar = self.bar.winfo_reqwidth() if rows < len(self.list.items) else 0
        wide = max(look.px(self, NARROWEST), min(self.list.wanted_width() + bar, look.px(self, WIDEST))) + 2 * inset
        high = rows * self.list.row_height + 2 * inset
        wide = min(wide, screen_wide)
        y = top - high if bottom + high > screen_high and top >= high else bottom
        x = max(0, min(x - inset - look.px(self, 8 + 18 + 8), screen_wide - wide))  # the words stand in line with the text
        y = max(0, min(y, screen_high - high))
        place = (x, y, wide, high)
        if place != self._place:
            self._place = place
            self.geometry(f"{wide}x{high}+{x}+{y}")
            self.sheet.cover(overlay.behind(self.owner.winfo_toplevel(), x, y, wide, high))
        if not self.winfo_viewable():
            self.deiconify()
            self.lift()


# -- the behaviour -------------------------------------------------------------------------------------------------


class Suggestions:
    """Asks the completer, keeps the list in step with the text and puts the chosen item in. ``report(again)`` is called while an
    error of the completer is handled; ``again`` is true when the user asked for the list. ``insert(start, end, text)`` changes the text."""

    KEYS = {"Up": -1, "Down": 1, "KP_Up": -1, "KP_Down": 1}

    def __init__(self, buffer: Buffer, completer: Completer | None, report: Callable[[bool], None], insert: Callable[[Place, Place, str], None],
                 palette: Callable[[], dict[str, str] | None]) -> None:
        self.buffer, self.text, self.completer = buffer, buffer.text, completer
        self._report, self._insert, self._palette = report, insert, palette
        self.words = Words(buffer)
        self.window: SuggestionWindow | None = None
        self._items: list[Completion] = []
        self._fitting: list[Completion] = []  # those that fit the prefix, and what a longer one is looked for in
        self._context: CompletionContext | None = None  # of the last call; None when nothing is wanted any more
        self._start: Place | None = None  # of the word the list is for
        self._place: Any = None  # of that word in the window
        self._cursor: Place | None = None  # where it was when the list was made or a key was typed
        self._job: str | None = None
        self._thread = threading.get_ident()
        self._other = 0x5 | (0x8 if self.text.tk.call("tk", "windowingsystem") == "x11" else 0x20000)
        self._dispatcher: thread.Dispatcher | None = None

    @property
    def is_open(self) -> bool:
        return self.window is not None and self.window.is_open

    @property
    def shown(self) -> list[Completion]:
        """The suggestions in the list, the best first."""
        return list(self._fitting) if self.is_open else []

    def _word(self) -> tuple[Place, str]:
        """Where the word before the cursor starts, and that part of it."""
        line, column = self.buffer.cursor
        text, start = self.buffer.line(line), column
        while start and (text[start - 1].isalnum() or text[start - 1] == "_"):
            start -= 1
        return (line, start), text[start:column]

    def _focused(self) -> bool:
        return str(self.text.tk.call("focus")) == str(self.text)

    # -- asking ------------------------------------------------------------------------------------------

    def ask_later(self) -> None:
        self._cancel_job()
        self._cursor = self.buffer.cursor
        self._job = look.later(self.text, self._waited, WAIT)

    def _waited(self) -> None:
        self._job = None
        if self.buffer.cursor == self._cursor and self._focused():
            self.ask()

    def _cancel_job(self) -> None:
        if self._job is not None:
            look.cancel_later(self.text, self._job)
            self._job = None

    def ask(self, explicit: bool = False) -> None:
        """Call the completer for the word at the cursor and show what it returns."""
        self._cancel_job()
        if self.completer is None:
            return
        start, prefix = self._word()
        line, column = start[0], start[1] + len(prefix)
        if self._dispatcher is None and self.completer not in (python_completer, word_completer) and self._thread == threading.main_thread().ident:
            self._dispatcher = thread.Dispatcher.of(self.text)  # made on the Tk thread: an offer may come from another one
        context = CompletionContext(line, column, prefix, explicit, list(self.buffer.lines), lambda: self.words.all(prefix), self._offered)
        self._context, self._start, self._items, self._fitting = context, start, [], []
        self._cursor = (line, column)
        try:
            items = as_completions(self.completer(context))
        except Exception:
            self._report(explicit)
            items = []
        if self._context is context and look.alive(self.text):  # the completer may have changed or closed the editor
            self._add(items)

    def _offered(self, context: CompletionContext, items: list[Completion]) -> None:
        if threading.get_ident() != self._thread:
            (self._dispatcher or thread.Dispatcher.of(self.text)).post(self._offered, context, items)  # ``of`` says what is wrong
        elif look.alive(self.text) and self._context is not None and self._focused():
            start, prefix = self._word()
            if start == self._start and context.line == start[0] and context.column - len(context.prefix) == start[1] and prefix.startswith(context.prefix):
                self._add(items)

    def _add(self, items: list[Completion]) -> None:
        known = {item.text for item in self._items}
        self._items += [item for item in items if item.text not in known]
        self._filter(self._items)

    def _filter(self, among: list[Completion]) -> None:
        prefix = self._word()[1]
        self._fitting = ranked(among, prefix)
        only_typed = len(self._fitting) == 1 and self._fitting[0].inserted == prefix
        if not self._fitting or only_typed:
            self._hide()
            return
        box = self._where()
        if box is None:
            self._hide()
            return
        if self.window is None or not self.window.is_open:
            self.window = SuggestionWindow(self.text, lambda _row: self.accept(), self._closed, self._palette())
        self._place = box
        self.window.list.fill(self._fitting, prefix)
        x, y, high = box
        left, top = self.text.winfo_rootx(), self.text.winfo_rooty()
        self.window.stand(left + x, top + y, top + y + high)

    def _where(self) -> tuple[int, int, int] | None:
        """Left, top and height of the start of the word in the text widget, or None when its line is not in view."""
        if self._start is None or not self.text.winfo_viewable():
            return None
        index = self.buffer.index(self._start)
        line = self.text.dlineinfo(index)
        if line is None:
            return None
        begin = self.text.index(f"{index} display linestart")
        # The word may start left of the view; bbox knows only what can be seen.
        return line[0] + int(self.text.tk.call(str(self.text), "count", "-xpixels", begin, index) or 0), line[1], line[3]

    # -- following the text --------------------------------------------------------------------------------

    def typed(self, character: str, least: int, triggers: str) -> None:
        """A character was typed: open the list a little later when the word is long enough."""
        start, prefix = self._word()
        if character in triggers or (least and len(prefix) >= least and not prefix[0].isdigit() and (character.isalnum() or character == "_")):
            if not self.is_open or self._start != start:
                self.ask_later()
        else:
            self._cancel_job()

    def follow(self, edited: bool) -> None:
        """The text changed, or the cursor moved, or the view did."""
        if self._context is None:
            return
        cursor = self.buffer.cursor
        start, prefix = self._word()
        if start != self._start or (cursor != self._cursor and not edited):
            self.close()
        elif edited:
            self._cursor = cursor
            if prefix.startswith(self._context.prefix):
                longer = self.window is not None and self.is_open and prefix.startswith(self.window.list.typed)
                self._filter(self._fitting if longer else self._items)
            elif prefix or self._context.explicit:
                self.ask(self._context.explicit)
            else:
                self.close()
        elif self.is_open and self._where() != self._place:
            self.close()  # it was scrolled away from under the list

    def _closed(self) -> None:
        """The window went away by itself: a click elsewhere, or the window under it moved."""
        self.window = None
        self._context = self._start = None

    def _hide(self) -> None:
        """Take the list away; a longer or shorter word can bring it back."""
        window, self.window = self.window, None
        if window is not None:
            window._on_close = None
            window.close()

    def close(self) -> None:
        """Take the list away and forget what was asked."""
        if self._context is None and self._job is None:
            return
        self._cancel_job()
        self._hide()
        self._context = self._start = None
        self._items, self._fitting = [], []

    # -- keys ------------------------------------------------------------------------------------------------

    def key(self, event: tk.Event) -> str | None:
        """A key was pressed in the text: ``break`` when it was for the list."""
        if not self.is_open or (isinstance(event.state, int) and event.state & self._other):  # with Shift, Ctrl or Alt it is not
            return None
        rows, name = self.window.list, event.keysym  # type: ignore[union-attr]
        if name in self.KEYS:
            count = len(rows.items)
            rows.current = (rows.current + self.KEYS[name]) % count  # around the ends
            rows.see(rows.current)
        elif name in ("Prior", "Next", "KP_Prior", "KP_Next"):
            rows.step(rows._page() if name.endswith("Next") else -rows._page())
        elif name in ("Return", "KP_Enter", "Tab"):
            return self.accept(by_key=True)
        elif name == "Escape":
            self.close()
        else:
            return None
        return "break"

    def accept(self, by_key: bool = False) -> str | None:
        """Put the current suggestion in the place of the word. A key that would change nothing keeps its own meaning."""
        if not self.is_open:
            return None
        item = self._fitting[self.window.list.current]  # type: ignore[union-attr]
        start, prefix = self._word()
        self.close()
        if item.inserted == prefix:
            return None if by_key else "break"
        self._insert(start, (start[0], start[1] + len(prefix)), item.inserted)
        return "break"


__all__ = ["Completer", "Completion", "CompletionContext", "Suggestions", "as_completions", "python_completer", "ranked", "word_completer"]
