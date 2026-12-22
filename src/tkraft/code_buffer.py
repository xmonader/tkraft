"""The lines of a ``tk.Text`` kept in Python, and word of every change to them. Standard library only.

    buffer = Buffer(text, changed=lambda change: ..., moved=lambda: ..., seen=lambda: ...)
    buffer.lines                       # what the widget holds, one string for each line

Tk says that a text was modified, but not where. Work that should cost only the lines that changed needs the place, so
the widget's Tcl command is replaced by one that passes everything on to it and reports insert, delete and replace, undo and redo, a
moved cursor, and scrolling. A line end of two characters, as in a file from Windows, becomes one on the way. Typing reaches Tk through that same command, so nothing is missed.

Lines are counted from 1 and columns from 0. Columns count Python characters; ``to_tk`` and ``from_tk`` convert them.
"""

from __future__ import annotations

import contextlib
import tkinter as tk
from collections.abc import Callable, Iterator
from dataclasses import dataclass

Place = tuple[int, int]  # line, column

PIECES = 400  # an undo that touches more lines than this is reported as one change

_COMMAND = """
proc {%(name)s} {command args} {
    set text {%(inner)s}
    set written [lsearch -exact {- insert replace} $command]
    if {$written > 0 && $written < [llength $args]} {
        lset args $written [string map {"\\r\\n" "\\n"} [lindex $args $written]]
    }
    switch -- $command {
        insert - delete - replace {
            if {[$text cget -state] ne "normal" || [llength $args] == 0
                || [catch {
                    set start [$text index [lindex $args 0]]
                    if {[$text compare $start > end-1c]} { set start [$text index end-1c] }
                    set stop $start
                    if {$command eq "delete" && [llength $args] == 1} {
                        set stop [$text index "$start +1 indices"]
                    } elseif {$command ne "insert"} {
                        set stop [$text index [lindex $args 1]]
                    }
                    set whole [expr {[$text compare $stop > end-1c] || ($command eq "delete" && [llength $args] > 2)}]
                    set before [lindex [split [$text index end] .] 0]
                }]} {
                tailcall $text $command {*}$args
            }
            set result [$text $command {*}$args]
            if {$whole} {
                %(call)s whole
            } else {
                %(call)s edit $start $stop [expr {[lindex [split [$text index end] .] 0] - $before}]
            }
            return $result
        }
        edit {
            set result [$text edit {*}$args]
            if {[lindex $args 0] in {undo redo}} { %(call)s whole }
            return $result
        }
        mark {
            set result [$text mark {*}$args]
            if {[lindex $args 0] eq "set" && [lindex $args 1] eq "insert"} { %(call)s moved }
            return $result
        }
        see {
            catch { %(call)s see [$text index [lindex $args 0]] }
            tailcall $text see {*}$args
        }
        xview - yview - scan {
            set result [$text $command {*}$args]
            if {[llength $args]} { %(call)s seen }
            return $result
        }
    }
    tailcall $text $command {*}$args
}
"""


def to_tk(line: str, column: int) -> int:
    """Tk counts a character outside the Basic Multilingual Plane (an emoji) as two columns; Python counts one."""
    if line.isascii():
        return column
    return column + sum(1 for character in line[:column] if ord(character) > 0xFFFF)


def from_tk(line: str, column: int) -> int:
    if line.isascii():
        return min(column, len(line))
    seen = 0
    for number, character in enumerate(line):
        if seen >= column:
            return number
        seen += 2 if ord(character) > 0xFFFF else 1
    return len(line)


@dataclass(frozen=True, slots=True)
class Change:
    """The text from ``start`` to ``old_end`` was replaced; the new text ends at ``new_end``."""

    start: Place
    old_end: Place
    new_end: Place

    @property
    def shift(self) -> int:
        """How many lines the text below moved down."""
        return self.new_end[0] - self.old_end[0]

    def carry(self, place: Place, after: bool = False) -> Place:
        """Where a place in the old text is now. ``after`` decides for text inserted at the place itself: whether the
        place ends up behind it."""
        if place < self.start or (place == self.start and not (after and self.start == self.old_end)):
            return place
        if place >= self.old_end:
            line, column = place
            if line == self.old_end[0]:
                column += self.new_end[1] - self.old_end[1]
            return line + self.shift, column
        return min(place, self.new_end)


def _same_start(old: str, new: str) -> int:
    most = min(len(old), len(new))
    return next((place for place in range(most) if old[place] != new[place]), most)


def _same_end(old: str, new: str, old_low: int, new_low: int) -> int:
    """How many characters two lines share at the end, not counting the first ones, which are known to be alike."""
    most = min(len(old) - old_low, len(new) - new_low)
    return next((place for place in range(most) if old[-1 - place] != new[-1 - place]), most)


class Buffer:
    """See the module text. ``changed(change)`` runs after ``lines`` is up to date, ``moved()`` when the cursor was
    placed, ``see(line)`` before a line is scrolled into view, and ``seen()`` after scrolling."""

    def __init__(self, text: tk.Text, changed: Callable[[Change], None], moved: Callable[[], None], see: Callable[[int], None],
                 seen: Callable[[], None]) -> None:
        self.text, self._changed, self._moved, self._see, self._seen = text, changed, moved, see, seen
        self._name = str(text)
        self._inner = f"{self._name}_buffer"
        self._quiet = False
        self.lines: list[str] = [""]
        call = text.register(self._told)
        text.tk.call("rename", self._name, self._inner)
        text.tk.eval(_COMMAND % {"name": self._name, "inner": self._inner, "call": call})
        text.bind("<Destroy>", self._destroyed, add="+")
        self.reload()

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self.text:
            with contextlib.suppress(tk.TclError):  # Tk removes only the command it made itself
                self.text.tk.call("rename", self._name, "")

    # -- positions ----------------------------------------------------------------------------------

    def line(self, number: int) -> str:
        return self.lines[number - 1]

    def index(self, place: Place) -> str:
        """The Tk index of a place."""
        return f"{place[0]}.{to_tk(self.lines[place[0] - 1], place[1])}"

    def place(self, index: str) -> Place:
        """The place of a Tk index or mark."""
        line, column = str(self.text.tk.call(self._inner, "index", index)).split(".")
        number = min(int(line), len(self.lines))
        return number, from_tk(self.lines[number - 1], int(column))

    @property
    def cursor(self) -> Place:
        return self.place("insert")

    # -- changes --------------------------------------------------------------------------------------

    @contextlib.contextmanager
    def quiet(self) -> Iterator[None]:
        """Change the text without a report; the lines are read again at the end."""
        self._quiet = True
        try:
            yield
        finally:
            self._quiet = False
            self.reload()

    def reload(self) -> None:
        self.lines = self._read("1.0", "end-1c")

    def _read(self, first: str, last: str) -> list[str]:
        return str(self.text.tk.call(self._inner, "get", first, last)).split("\n")

    def _told(self, what: str, *details: str) -> None:
        if self._quiet:
            return
        if what == "edit":
            self._edited(details[0], details[1], int(details[2]))
        elif what == "whole":
            self._compare()  # after an undo there is nothing left to find where Tk undoes with the commands above, as 8.6.17 does
        elif what == "moved":
            self._moved()
        elif what == "see":
            self._see(int(str(details[0]).split(".")[0]))
        else:
            self._seen()

    def _edited(self, start: str, stop: str, shift: int) -> None:
        (first, from_column), (last, to_column) = ([int(part) for part in str(index).split(".")] for index in (start, stop))
        if (last, to_column) < (first, from_column):
            return  # Tk deletes nothing then
        fresh = self._read(f"{first}.0", f"{last + shift}.end")
        if last > len(self.lines) or len(fresh) != last + shift - first + 1:
            self._compare()
            return
        old_last = self.lines[last - 1]
        begin, old_end = (first, from_tk(self.lines[first - 1], from_column)), (last, from_tk(old_last, to_column))
        if shift == 0 and first == last and fresh[0] == old_last:
            return
        self._replace(begin, old_end, fresh)

    def _replace(self, start: Place, old_end: Place, fresh: list[str]) -> None:
        """Put ``fresh`` in the place of the lines from ``start`` to ``old_end`` and report it."""
        rest = len(self.lines[old_end[0] - 1]) - old_end[1]
        self.lines[start[0] - 1:old_end[0]] = fresh
        self._changed(Change(start, old_end, (start[0] + len(fresh) - 1, max(0, len(fresh[-1]) - rest))))

    def _compare(self) -> None:
        """Find out what changed when Tk did not tell."""
        old, new = self.lines, self._read("1.0", "end-1c")
        if old == new:
            return
        most = min(len(old), len(new))
        head = next((number for number in range(most) if old[number] != new[number]), most)
        tail = next((number for number in range(most - head) if old[-1 - number] != new[-1 - number]), most - head)
        if len(old) == len(new):
            different = [number for number in range(head, len(new) - tail) if old[number] != new[number]]
            if len(different) <= PIECES:  # each line by itself: folds and markers between them stay as they are
                for number in different:
                    first = _same_start(old[number], new[number])
                    last = _same_end(old[number], new[number], first, first)
                    self._replace((number + 1, first), (number + 1, len(old[number]) - last), [new[number]])
                return
        if head + tail == most:  # whole lines came or went: they do so at the end of the line before them
            if head:
                head -= 1
            else:
                tail -= 1
        before, after = old[head:len(old) - tail], new[head:len(new) - tail]
        first = _same_start(before[0], after[0])
        same = _same_end(before[-1], after[-1], first if len(before) == 1 else 0, first if len(after) == 1 else 0)
        self._replace((head + 1, first), (head + len(before), len(before[-1]) - same), after)


__all__ = ["Buffer", "Change", "Place", "from_tk", "to_tk"]
