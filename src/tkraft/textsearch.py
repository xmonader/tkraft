"""Text search with highlighted matches, shared by ``tree.DataTree``, ``treetable.TreeTable`` and
``listview.ListView``. Standard library only.

    box = SearchBox(root, search_on="change")
    box.on_search = view.set_search       # and view.find_next(), view.find_previous()

Matching ignores case. A match is a row or an item with the search text in one of the texts it shows. The matches
follow changes to the data. Children that a lazy node has not loaded yet are not searched, and a search does not
load them.

A view built on ``Searchable`` finds its own matches (``_search_find``), shows them (``_search_show``) and goes to
one (``_search_goto``). It calls ``_search_changed`` when its data change.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Hashable, Iterable
from typing import Any

from . import look as look

NO_MATCHES = "No matches"
ELLIPSIS = "\u2026"


def contains(text: str, query: str) -> bool:
    """Whether ``query``, already case folded and not empty, is in ``text``."""
    return query in text.casefold()


def spans(text: str, query: str) -> list[tuple[int, int]]:
    """Where ``query`` stands in ``text`` without regard to case, as start and end in ``text`` itself."""
    wanted = query.casefold()
    if not wanted:
        return []
    folded = text.casefold()
    places: list[int] | None = None
    if len(folded) != len(text):  # a letter such as the German sharp s folds to two
        places = [at for at, char in enumerate(text) for _ in char.casefold()]
    found: list[tuple[int, int]] = []
    start = folded.find(wanted)
    while start >= 0:
        end = start + len(wanted)
        found.append((start, end) if places is None else (places[start], places[end - 1] + 1))
        start = folded.find(wanted, end)
    return found


def shown_spans(full: str, shown: str, query: str, offset: int = 0) -> list[tuple[int, int]]:
    """The parts of ``shown`` to highlight. ``shown`` is ``full`` from ``offset`` on, perhaps cut with an ellipsis;
    a match that was cut away is marked on the ellipsis."""
    cut = shown.endswith(ELLIPSIS) and not full.startswith(shown, offset)
    length = len(shown) - 1 if cut else len(shown)
    found: list[tuple[int, int]] = []
    for start, end in spans(full, query):
        start, end = start - offset, end - offset
        if end > 0 and start < length:
            found.append((max(start, 0), min(end, length)))
        elif cut and start >= length:
            found.append((length, len(shown)))
    return list(dict.fromkeys(found))


def colours(palette: dict[str, str], row: str = "") -> tuple[str, str]:
    """The background and text colour of a highlight on a row filled with ``row``. It has both of its own; on a row
    that is filled with the accent they are the pair of that fill, turned round."""
    if row == palette["accent"]:
        return palette["accent_text"], palette["accent"]
    return palette["warning"], palette["surface"]


def one_line(text: str) -> str:
    """``text`` as a row shows it, which has room for one line."""
    return " ".join(text.splitlines())


def draw(canvas: tk.Canvas, left: float, middle: float, shown: str, found: Iterable[tuple[int, int]], font: Any,
         back: str, ink: str, tags: tuple[str, ...] = ()) -> None:
    """Draw the highlights of a text that starts at ``left`` and is centred on ``middle``, over the text."""
    half = font.metrics("linespace") / 2
    for start, end in found:
        x = left + font.measure(shown[:start])
        part = shown[start:end]
        canvas.create_rectangle(x, middle - half, x + font.measure(part), middle + half, fill=back, width=0, tags=(*tags, "match"))
        canvas.create_text(x, middle, text=part, anchor="w", font=font, fill=ink, tags=(*tags, "match"))


def ancestors(keys: Iterable[str], parent_of: Callable[[str], str]) -> set[str]:
    """Every node above one of ``keys``; a parent of "" is the top."""
    found: set[str] = set()
    for key in keys:
        above = parent_of(key)
        while above and above not in found:
            found.add(above)
            above = parent_of(above)
    return found


class Searchable:
    """The search of a view: its methods are the same on every view that has one."""

    on_matches: Callable[[int, int], Any] | None = None
    _query = ""
    _matches_only = False
    _found: list[Any] = []  # the matches in the order of the view
    _found_at: dict[Any, int] = {}
    _now: Any = None  # the current match
    _stale = False
    _search_job = False
    _told = (0, 0)
    _kept_open: dict[Any, bool] = {}  # the branches a search of a tree has opened, and whether they were open before

    @property
    def search_text(self) -> str:
        """The text searched for; "" while there is no search. Read only."""
        return self._query

    @property
    def match_count(self) -> int:
        """How many rows or items match. Read only."""
        self._search_sync()
        return len(self._found)

    @property
    def current_match(self) -> int:
        """The number of the match gone to, from 1; 0 while there is none. Read only."""
        self._search_sync()
        at = self._found_at.get(self._now)
        return 0 if at is None else at + 1

    @property
    def matches_only(self) -> bool:
        """Whether a search shows only the matches, in a tree together with the nodes above them."""
        return self._matches_only

    @matches_only.setter
    def matches_only(self, only: bool) -> None:
        self._matches_only = bool(only)
        self._search_forget()
        if self._query:
            self._search_refresh()
            self._search_tell()

    def set_search(self, text: str | None) -> int:
        """Search for ``text`` without regard to case and return the number of matches. An empty text ends the search."""
        text = "" if text is None else text
        if not isinstance(text, str):
            raise ValueError(f"text must be a string, not {text!r}")
        self._query = text
        if not text:
            self._now = None
        self._search_forget()
        self._search_refresh()
        count = len(self._found)
        self._search_tell()
        return count

    def find_next(self) -> int:
        """Go to the next match, after the last to the first. Returns its number, 0 when nothing matches."""
        return self._search_step(1)

    def find_previous(self) -> int:
        """Go to the match before, before the first to the last. Returns its number, 0 when nothing matches."""
        return self._search_step(-1)

    def _search_step(self, way: int) -> int:
        self._search_sync()
        if not self._found:
            return 0
        at = self._found_at.get(self._now)
        at = (0 if way > 0 else len(self._found) - 1) if at is None else (at + way) % len(self._found)
        self._now = self._found[at]
        self._search_goto(self._now)  # may run callbacks of the program
        if look.alive(self):  # type: ignore[arg-type]
            self._search_tell()
        return at + 1

    def _search_refresh(self) -> None:
        self._stale = False
        self._found = self._search_find(self._query.casefold()) if self._query else []
        self._found_at = {key: at for at, key in enumerate(self._found)}
        if self._now not in self._found_at:
            self._now = None
        self._search_show()

    def _search_sync(self) -> None:
        if self._stale:
            self._search_refresh()

    def _search_changed(self) -> None:
        """The data changed: search again once Tk is idle, however much changes until then."""
        if not self._query:
            return
        self._stale = True
        if not self._search_job:
            self._search_job = True
            look.later(self, self._search_due)  # type: ignore[arg-type]

    def _search_due(self) -> None:
        self._search_job = False
        self._search_sync()
        self._search_tell()

    def _search_tell(self) -> None:
        state = (len(self._found), self.current_match)
        if state != self._told:
            self._told = state
            if self.on_matches is not None:
                self.on_matches(*state)

    # -- branches of a tree -----------------------------------------------------------------------------
    def _open_branches(self, above: set[Any], is_open: Callable[[Any], bool], set_open: Callable[[Any, bool], Any]) -> None:
        """Open the branches that are new above the matches. One that was opened before is left as the user has it."""
        for key in [key for key in self._kept_open if key not in above]:
            set_open(key, self._kept_open.pop(key))
        for key in above:
            if key not in self._kept_open:
                self._kept_open[key] = is_open(key)
                set_open(key, True)

    def _close_branches(self, set_open: Callable[[Any, bool], Any]) -> None:
        """Put every branch the search opened back as it was before."""
        for key, was in self._kept_open.items():
            set_open(key, was)
        self._kept_open = {}

    def _search_forget(self) -> None:
        """A new search begins: a view with branches may open them again."""

    # -- what a view adds -----------------------------------------------------------------------------
    def _search_find(self, query: str) -> list[Hashable]:
        raise NotImplementedError

    def _search_show(self) -> None:
        raise NotImplementedError

    def _search_goto(self, key: Any) -> None:
        raise NotImplementedError


__all__ = ["NO_MATCHES", "Searchable"]
