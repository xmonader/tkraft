"""Hides lines of a ``CodeEditor``. Standard library only.

``Folds`` keeps what the folder found (``regions``) and which of it is folded, and moves both along while the text
is edited. Hidden lines get the elided tag ``folded`` in the text and in the line numbers. An edit that goes across the
edge of a fold opens it; an edit inside or outside leaves it folded.
"""

from __future__ import annotations

import bisect
import time
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from . import look as look
from .code_buffer import Buffer, Change
from .code_language import Folder

TAG = "folded"
WAIT = 300  # milliseconds without an edit before the folder runs again
SLICE = 0.006  # seconds of its work between two events
PAUSE = 5  # milliseconds between two slices


class Folds:
    """See the module text. ``gutter`` is the text with the line numbers. ``report()`` is called while an error of the
    folder is handled, ``refresh()`` when other lines are in view or other lines can be folded."""

    def __init__(self, buffer: Buffer, gutter: Any, folder: Folder | None, report: Callable[[], None], refresh: Callable[[], None]) -> None:
        self.buffer, self.text, self.gutter = buffer, buffer.text, gutter
        self.folder, self._report, self._refresh = folder, report, refresh
        self.regions: dict[int, int] = {}  # first line: last line
        self.folded: dict[int, int] = {}
        self._hidden: list[tuple[int, int]] = []  # the hidden lines, without overlaps, in order
        self._job: str | None = None
        self._work: Iterator[Any] | None = None
        self._found: dict[int, int] = {}
        self._stale = True
        for widget in (self.text, gutter):
            widget.tag_configure(TAG, elide=True)

    # -- asking -----------------------------------------------------------------------------------------

    def hidden_by(self, line: int) -> tuple[int, int] | None:
        """The first and the last of the hidden lines around ``line``, or None when it is in view."""
        place = bisect.bisect_right(self._hidden, (line, len(self.buffer.lines) + 1)) - 1
        return self._hidden[place] if place >= 0 and self._hidden[place][1] >= line else None

    def next_visible(self, line: int) -> int:
        """The first line after ``line`` that is not hidden."""
        hidden = self.hidden_by(line + 1)
        return hidden[1] + 1 if hidden else line + 1

    def header(self, line: int) -> int:
        """``line``, or the line in view that stands for it when it is hidden."""
        hidden = self.hidden_by(line)
        return hidden[0] - 1 if hidden else line

    def block_end(self, line: int) -> int:
        """The last line that goes with a line in view: that of its fold, or itself."""
        return self.next_visible(line) - 1

    def around(self, line: int) -> list[int]:
        """The first lines of the regions that hold ``line``, the outermost first."""
        self.ready()
        return sorted(first for first, last in self.regions.items() if first <= line <= last)

    # -- folding ------------------------------------------------------------------------------------------

    def fold(self, first: Iterable[int]) -> None:
        self.folded.update((line, self.regions[line]) for line in first)
        self._apply()

    def unfold(self, first: Iterable[int]) -> None:
        for line in list(first):
            self.folded.pop(line, None)
        self._apply()

    def reveal(self, line: int) -> bool:
        """Open every fold that hides ``line``; whether there was one."""
        if self.hidden_by(line) is None:
            return False
        self.unfold([first for first, last in self.folded.items() if first < line <= last])
        return True

    def _apply(self, text: bool = True) -> None:
        """Hide what is folded. The tags in ``text`` move with it, so they need no work when lines only moved."""
        self._hidden = []
        for first, last in sorted(self.folded.items()):
            if not self._hidden or first > self._hidden[-1][1]:
                self._hidden.append((first + 1, last))
        places = [f"{line}.0" for first, last in self._hidden for line in (first, last + 1)]
        for widget in (self.text, self.gutter) if text else (self.gutter,):
            widget.tag_remove(TAG, "1.0", "end")
            if places:
                widget.tag_add(TAG, *places)
        self._refresh()

    # -- following the text ---------------------------------------------------------------------------------

    def _carry(self, change: Change, first: int, last: int) -> tuple[int, int] | None:
        """Where a region is after an edit; None when the edit went across one of its edges."""
        begin, old, shift = change.start[0], change.old_end[0], change.shift
        if begin > last:
            return first, last
        if old < first:
            return first + shift, last + shift
        if begin > first and old <= last:
            return (first, last + shift) if last + shift > first else None
        if old == first:
            if begin == first and shift == 0:
                return first, last
            # Lines came or went in front of the first line: it moved. Behind its text they would separate it from the rest.
            if begin < first or not self.buffer.line(begin)[:change.start[1]].strip():
                return first + shift, last + shift
        return None

    def change(self, change: Change) -> None:
        self._stale = True
        self._work = None
        if change.shift:
            carried = (self._carry(change, *region) for region in self.regions.items())
            self.regions = dict(region for region in carried if region)
        if self.folded:
            begin, old = change.start[0], change.old_end[0]
            touched = any(begin <= last and old >= first - 1 and not (begin == old == first - 1 and not change.shift)
                          for first, last in self._hidden)
            if touched or change.shift:
                self.folded = dict(region for region in (self._carry(change, *item) for item in self.folded.items()) if region)
                self._apply(touched)
        self._later(WAIT)

    def rearrange(self, folded: dict[int, int], where: Callable[[int], int]) -> None:
        """Lines were moved around: line n is now line ``where(n)``. ``folded`` is what was folded before."""
        self.regions = {where(first): where(last) for first, last in self.regions.items() if where(last) > where(first)}
        self.folded = {where(first): where(last) for first, last in folded.items()}
        self._stale = True
        self._apply()
        self._later(WAIT)

    def clear(self) -> None:
        """A new document or another folder: nothing is folded."""
        self.regions, self._work, self._stale = {}, None, True
        if self.folded:
            self.folded = {}
            self._apply()
        self._later(0)

    # -- finding what can be folded ----------------------------------------------------------------------------

    def _later(self, delay: int) -> None:
        if self._job is not None:
            look.cancel_later(self.text, self._job)
        self._job = look.later(self.text, self._slice, delay or PAUSE)

    def _slice(self) -> None:
        self._job = None
        if self._stale and not self._run(SLICE):
            self._later(PAUSE)

    def ready(self) -> None:
        """Make sure that ``regions`` fits the text as it is now."""
        if self._stale:
            self._run(None)

    def _run(self, seconds: float | None) -> bool:
        """Let the folder work for a while (or to the end); whether it is done."""
        until = None if seconds is None else time.perf_counter() + seconds
        lines = len(self.buffer.lines)
        try:
            if self._work is None:
                self._found = {}
                self._work = iter(self.folder(list(self.buffer.lines)) if self.folder is not None else ())
            for region in self._work:
                if region is not None:
                    first, last = region
                    if not (isinstance(first, int) and isinstance(last, int) and 1 <= first < last <= lines):
                        raise ValueError(f"folder must return pairs of lines from 1 to {lines}, the first line before the last, not {region!r}")
                    self._found[first] = max(last, self._found.get(first, 0))
                if until is not None and time.perf_counter() > until:
                    return False
        except Exception:
            self._work, self._stale = None, False
            self._report()
            return True
        self._work, self._stale = None, False
        self.regions = self._found
        self._settle()
        return True

    def _settle(self) -> None:
        """Bring the folds in line with what the folder found. A fold never closes over the cursor."""
        cursor = self.buffer.cursor[0]
        folded = {first: self.regions[first] for first, last in self.folded.items()
                  if first in self.regions and not last < cursor <= self.regions[first]}
        if folded != self.folded:
            self.folded = folded
            self._apply()
        else:
            self._refresh()


__all__ = ["Folds", "TAG"]
