"""Colours the lines of a ``CodeEditor`` that are in view. Standard library only.

A highlighter (see ``code_language``) reads one line at a time and passes on what is still open at its end. ``Painter``
remembers that state for every line. After an edit it reads on from the changed line until a line starts in the same state
as before, which is nearly always the next one. The rest, such as a document that was just opened, is read in short
slices between events. Tk gets the tags of a line only when the line comes into view.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from typing import Any

from . import look as look
from .code_buffer import Buffer, Change, to_tk
from .code_language import Highlighter, LineSpan

TAGS = ("keyword", "builtin", "string", "comment", "number", "definition", "decorator")
SLICE = 0.006  # seconds of reading between two events
PAUSE = 5  # milliseconds between two slices
AT_ONCE = 400  # lines of a new document that are coloured before it is shown
LONGEST = 5000  # characters of one line that are coloured
_UNKNOWN = object()  # the state of a line that was edited


class Painter:
    """See the module text. ``report()`` is called while an error of the highlighter is handled, ``refresh()`` when
    lines in view may have other colours now."""

    def __init__(self, buffer: Buffer, highlighter: Highlighter | None, report: Callable[[], None], refresh: Callable[[], None]) -> None:
        self.buffer, self.text = buffer, buffer.text
        self.highlighter, self._report, self._refresh = highlighter, report, refresh
        self._job: str | None = None
        self._used = set(TAGS)
        self.load()

    def load(self) -> None:
        """Start again: a new document or another highlighter."""
        for tag in self._used:
            self.text.tag_remove(tag, "1.0", "end")
        count = len(self.buffer.lines)
        self._spans: list[Any] = [None] * count
        self._states: list[Any] = [_UNKNOWN] * (count + 1)  # at the start of each line, and at the end of the text
        self._shown: list[Any] = [()] * count  # the spans Tk has now; None for unknown ones
        # Lines before ``_next`` are right. Those from there to ``_read`` were read from another state and may be right too.
        self._next = self._read = 0
        self._state: Any = ""
        self.scan(AT_ONCE)
        if count <= AT_ONCE:
            self.show(range(1, count + 1))

    # -- reading --------------------------------------------------------------------------------------

    def change(self, change: Change) -> None:
        """The buffer changed: read the lines again, and the ones after them as far as it matters."""
        first, last, fresh = change.start[0] - 1, change.old_end[0], change.new_end[0] - change.start[0] + 1
        self._spans[first:last] = [None] * fresh
        self._shown[first:last] = [None] * fresh
        state = self._states[first]
        self._states[first:last] = [_UNKNOWN] * fresh
        if first < self._next:
            if self._next < self._read:  # two places to read on from: forget what lies behind the second one
                self._states[self._next + change.shift if self._next >= last else first] = self._state
                self._read = self._next
            self._read = self._read + change.shift if self._read >= last else first
            self._next, self._state = first, state
        else:
            self._read = min(self._read, first)
            self._states[first] = state  # what the lines before it lead to
        self.scan(AT_ONCE)

    def scan(self, most: int) -> None:
        """Read up to ``most`` lines now and leave the others for later."""
        self._advance(most)
        if self._next < len(self._spans) and self._job is None and self.highlighter is not None:
            self._job = look.later(self.text, self._slice, PAUSE)

    def _slice(self) -> None:
        self._job = None
        until = time.perf_counter() + SLICE
        while self._next < len(self._spans) and time.perf_counter() < until:
            self._advance(50)
        self._refresh()
        self.scan(0)

    def _advance(self, most: int) -> None:
        spans, states, lines = self._spans, self._states, self.buffer.lines
        if self.highlighter is None:
            return
        at, state = self._next, self._state
        for _ in range(most):
            if at < self._read and states[at] == state:
                at = self._read
                state = states[at]
            if at >= len(spans):
                break
            states[at] = state
            spans[at], state = self._line(lines[at], state)
            at += 1
            if at > self._read:
                self._read = at
            if at == self._read:
                states[at] = state
        self._next, self._state = at, state

    def _line(self, line: str, state: Any) -> tuple[tuple[LineSpan, ...], Any]:
        """What the highlighter says about a line. An error leaves the line without colours."""
        try:
            spans, after = self.highlighter(line[:LONGEST], state)  # type: ignore[misc]
            if after != "" and len(line) > LONGEST:  # what is open at the cut may end in the rest of the line
                after = self.highlighter(line[LONGEST:], after)[1]  # type: ignore[misc]
            return tuple((str(tag), int(start), int(end)) for tag, start, end in spans), after
        except Exception:
            self._report()
            return (), state

    def spans(self, number: int) -> tuple[LineSpan, ...]:
        """The coloured parts of a line, counted from 1. A line that was not reached yet is read as if nothing was open."""
        found = self._spans[number - 1]
        if found is None:
            found = self._spans[number - 1] = self._line(self.buffer.line(number), "")[0] if self.highlighter is not None else ()
        return found

    def quiet_at(self, number: int, column: int) -> bool:
        """Whether a place is inside a string or a comment."""
        return any(tag in ("string", "comment") and start < column <= end for tag, start, end in self.spans(number))

    # -- showing ----------------------------------------------------------------------------------------

    def show(self, numbers: Iterable[int]) -> None:
        """Give Tk the tags of these lines, where they differ from what it has."""
        ranges: dict[str, list[str]] = {}
        for number in numbers:
            wanted, now = self.spans(number), self._shown[number - 1]
            if now == wanted:
                continue
            for tag in self._used if now is None else {tag for tag, _start, _end in now}:
                self.text.tag_remove(tag, f"{number}.0", f"{number}.end")
            line = self.buffer.line(number)
            for tag, start, end in wanted:
                ranges.setdefault(tag, []).extend((f"{number}.{to_tk(line, start)}", f"{number}.{to_tk(line, end)}"))
            self._shown[number - 1] = wanted
        self._used.update(ranges)
        for tag, places in ranges.items():
            self.text.tag_add(tag, *places)


__all__ = ["Painter", "TAGS"]
