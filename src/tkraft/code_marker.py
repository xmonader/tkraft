"""Errors, warnings and remarks at places of a ``CodeEditor``. Standard library only.

``Marker`` is what a program hands in and gets back. ``Markers`` keeps them in the order of the text and moves them along
while it is edited.
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from . import ctl as ctl
from .code_buffer import Buffer, Change, Place

KINDS = {"error": "danger", "warning": "warning", "info": "accent"}  # the worst first, with their colours
_WORD = re.compile(r"\w+|\S")


@dataclass(frozen=True)
class Marker:
    """A remark about a part of a line. ``line`` counts from 1, ``column`` from 0, and ``end_column`` is the column after the
    last marked character. Without an ``end_column`` the word at ``column`` is marked. ``kind`` is ``error``, ``warning`` or
    ``info``."""

    line: int
    column: int = 0
    end_column: int | None = None
    kind: str = "error"
    message: str = ""

    def __post_init__(self) -> None:
        ctl.whole(self.line, "line", 1)
        ctl.whole(self.column, "column", 0)
        if self.end_column is not None:
            ctl.whole(self.end_column, "end_column", self.column)
        if self.kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}, not {self.kind!r}")


class Markers:
    """See the module text."""

    def __init__(self, buffer: Buffer) -> None:
        self.buffer = buffer
        self.items: list[Marker] = []  # in the order of the text
        self._lines: list[int] = []  # their lines

    def set(self, markers: Iterable[Marker]) -> None:
        """Take new markers. Places outside the text move to the nearest line and column that exist."""
        items = []
        for marker in markers:
            if not isinstance(marker, Marker):
                raise ValueError(f"markers must hold Marker objects, not {marker!r}")
            number = min(marker.line, len(self.buffer.lines))
            line = self.buffer.line(number)
            start = min(marker.column, len(line))
            if marker.end_column is None:
                word = _WORD.match(line, start)
                end = word.end() if word else start
            else:
                end = min(marker.end_column, len(line))
            items.append(Marker(number, start, end, marker.kind, marker.message))
        self._keep(items)

    def _keep(self, items: list[Marker]) -> None:
        self.items = sorted(items, key=lambda marker: (marker.line, marker.column))
        self._lines = [marker.line for marker in self.items]

    def within(self, first: int, last: int) -> list[Marker]:
        """The markers on the lines from ``first`` to ``last``."""
        return self.items[bisect.bisect_left(self._lines, first):bisect.bisect_right(self._lines, last)]

    def at(self, line: int, column: int) -> list[Marker]:
        """The markers that cover a character. One without a width counts for the character after it."""
        return [marker for marker in self.within(line, line) if marker.column <= column < max(marker.end_column or 0, marker.column + 1)]

    def change(self, change: Change) -> None:
        """Follow an edit. A marker whose text was deleted is gone; one that is cut in two keeps its first line."""
        low = bisect.bisect_left(self._lines, change.start[0])
        high = len(self.items) if change.shift else bisect.bisect_right(self._lines, change.old_end[0])
        if low >= high:
            return
        moved = []
        for marker in self.items[low:high]:
            end_column = marker.end_column or 0
            start = self._existing(change.carry((marker.line, marker.column), after=True))
            end = max(start, self._existing(change.carry((marker.line, end_column))))
            if end == start and end_column > marker.column:
                continue
            last = end[1] if end[0] == start[0] else len(self.buffer.line(start[0]))
            moved.append(Marker(start[0], start[1], max(start[1], last), marker.kind, marker.message))
        self._keep(self.items[:low] + moved + self.items[high:])

    def _existing(self, place: Place) -> Place:
        """The place, or the end of its line when the new text made that line shorter."""
        return place[0], min(place[1], len(self.buffer.line(place[0])))

    def rearrange(self, items: list[Marker], where: Callable[[int], int]) -> None:
        """Lines were moved around: line n is now line ``where(n)``. ``items`` are the markers from before."""
        self._keep([Marker(where(marker.line), marker.column, marker.end_column, marker.kind, marker.message) for marker in items])

    def beside(self, place: Place, forward: bool) -> Marker | None:
        """The next or the previous marker from a place, around the end of the text."""
        if not self.items:
            return None
        places = [(marker.line, marker.column) for marker in self.items]
        if forward:
            return self.items[bisect.bisect_right(places, place) % len(places)]
        return self.items[bisect.bisect_left(places, place) - 1]


__all__ = ["KINDS", "Marker", "Markers"]
