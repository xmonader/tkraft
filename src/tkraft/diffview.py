"""DiffViewer: two texts compared, side by side or in one column. Standard library only.

    viewer = DiffViewer(parent, old_text, new_text, mode="side", context=3)
    viewer.pack(fill="both", expand=True)
    viewer.mode = "unified"                   # or "side"
    viewer.next_change(); viewer.previous_change()
    viewer.counts                             # (lines added, lines removed)
    viewer.ignore_whitespace = True

In ``side`` mode two panes scroll together, each with its line numbers. In ``unified`` mode one column shows removed lines
with ``-`` and added lines with ``+`` under ``@@`` headings. A changed line also has the characters that differ marked
more strongly. Unchanged runs longer than ``context`` lines are folded to a row that opens on a click (``context=None``
folds nothing). The strip beside the scroll bar shows where the changes are and jumps there on a click.

Keys on the view: Up, Down, Page Up, Page Down, Home and End move the line cursor; Left and Right scroll sideways; Enter
or Space opens the fold under the cursor; F8 or Alt+Down goes to the next change and Shift+F8 or Alt+Up to the previous
one; Ctrl+Left and Ctrl+Right choose a side and Ctrl+C copies all of it.

``ignore_whitespace`` disregards all white space in a line and ``ignore_case`` compares without case. Line endings are
never compared. Only the rows in view are drawn, and large texts are compared on a ``BackgroundTask``: ``busy`` is True
until the result is in. Where comparing the characters of the lines in view takes long, their strong marks appear one line
after another. Events: ``<<DiffReady>>``, ``<<ModeChanged>>`` and ``<<CurrentChanged>>``.
"""

from __future__ import annotations

import bisect
import difflib
import heapq
import time
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any, NamedTuple

from . import buttons, ctl, fieldbox, press, toggles
from . import look as look
from .tasks import BackgroundTask, Run

MODES = ("side", "unified")
MODE_NAMES = {"side": "Side by side", "unified": "Unified"}
SIDES = ("left", "right")
SYNC_LINES = 1000  # lines of both texts together that are compared at once, without a worker thread
SYNC_CHARS = 100_000
SMALL = 1000  # lines of one side that difflib gets whole; more is first cut at lines that occur once on each side
WINDOW = 200  # lines looked at around a difference in a long range that has no such lines
CHAR_LIMIT = 1000  # characters between the common start and end of a changed line that are compared one by one
SIMILAR = 0.4  # below this share of common characters the whole line is marked, not scattered letters
HUNK_CONTEXT = 3  # lines around a change in the unified headings when nothing is folded
MIN_FOLD = 2
SIDEWAYS = 4  # columns that Left and Right scroll
WHEEL = 3  # rows per notch of the wheel
SETTLE = 0.1  # seconds the worker waits before it starts
MARK_TIME = 0.05  # seconds a redraw may spend comparing characters; other lines get their marks one by one afterwards
MARK_DELAY = 10  # milliseconds between those, so that keys and the pointer are served
WIDE_LINES = 8  # lines with characters outside ASCII that are measured to find how far sideways to scroll
_CONTROLS = {code: "\u00b7" for code in (*range(32), 127)}

Opcode = tuple[str, int, int, int, int]
Spans = list[tuple[int, int]]


def split_lines(text: str) -> list[str]:
    """The lines of ``text``; ``\\r\\n``, ``\\r`` and ``\\n`` end a line and nothing else does."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def _key(line: str, ignore_whitespace: bool, ignore_case: bool) -> str:
    if ignore_whitespace:
        line = "".join(line.split())
    return line.casefold() if ignore_case else line


# -- comparing lines ------------------------------------------------------------------------------


def _anchors(a: list[str], b: list[str], alo: int, ahi: int, blo: int, bhi: int) -> list[tuple[int, int]]:
    """The longest rising chain of lines that occur exactly once in each of the two ranges."""
    seen_a: dict[str, int] = {}
    for i in range(alo, ahi):
        seen_a[a[i]] = -1 if a[i] in seen_a else i
    seen_b: dict[str, int] = {}
    for j in range(blo, bhi):
        seen_b[b[j]] = -1 if b[j] in seen_b else j
    pairs = [(i, seen_b[line]) for line, i in seen_a.items() if i >= 0 and seen_b.get(line, -1) >= 0]
    pairs.sort()
    tails: list[int] = []  # the smallest right line that ends a chain of each length
    ends: list[int] = []  # and which pair that is
    before: list[int] = []
    for number, (_i, j) in enumerate(pairs):
        place = bisect.bisect_left(tails, j)
        before.append(ends[place - 1] if place else -1)
        if place == len(tails):
            tails.append(j)
            ends.append(number)
        else:
            tails[place], ends[place] = j, number
    chain = []
    at = ends[-1] if ends else -1
    while at >= 0:
        chain.append(pairs[at])
        at = before[at]
    return chain[::-1]


def _walk(a: list[str], b: list[str], alo: int, ahi: int, blo: int, bhi: int, check: Callable[[], None]) -> list[tuple[int, int, int]]:
    """Matching blocks of two long ranges of repeated lines: equal lines are passed one by one, and at a difference the
    next ``WINDOW`` lines of each side are compared."""
    blocks: list[tuple[int, int, int]] = []
    i, j = alo, blo
    while i < ahi and j < bhi:
        check()
        size = 0
        while i + size < ahi and j + size < bhi and a[i + size] == b[j + size]:
            size += 1
        if size:
            blocks.append((i, j, size))
            i, j = i + size, j + size
            continue
        matcher = difflib.SequenceMatcher(None, a[i : min(ahi, i + WINDOW)], b[j : min(bhi, j + WINDOW)], autojunk=False)
        found = [block for block in matcher.get_matching_blocks() if block.size]
        if not found:
            i, j = i + WINDOW, j + WINDOW
            continue
        # What matches far down the window may match better once more lines are in sight.
        near = [block for block in found if block.a < WINDOW // 2 and block.b < WINDOW // 2] or found[:1]
        blocks.extend((i + x, j + y, length) for x, y, length in near)
        i, j = i + near[-1].a + near[-1].size, j + near[-1].b + near[-1].size
    return blocks


def opcodes(a: list[str], b: list[str], check: Callable[[], None] = lambda: None) -> list[Opcode]:
    """What turns ``a`` into ``b``, as ``difflib.SequenceMatcher.get_opcodes`` gives it. Long ranges are cut at lines that
    occur once on each side, so that two texts of tens of thousands of lines take seconds at most. ``check`` is called
    between the pieces and may raise to stop."""
    blocks: list[tuple[int, int, int]] = []
    waiting = [(0, len(a), 0, len(b))]
    while waiting:
        check()
        alo, ahi, blo, bhi = waiting.pop()
        start = 0
        while alo + start < ahi and blo + start < bhi and a[alo + start] == b[blo + start]:
            start += 1
        if start:
            blocks.append((alo, blo, start))
            alo, blo = alo + start, blo + start
        end = 0
        while ahi - end > alo and bhi - end > blo and a[ahi - end - 1] == b[bhi - end - 1]:
            end += 1
        if end:
            ahi, bhi = ahi - end, bhi - end
            blocks.append((ahi, bhi, end))
        if alo == ahi or blo == bhi:
            continue
        large = max(ahi - alo, bhi - blo) > SMALL
        anchors = _anchors(a, b, alo, ahi, blo, bhi) if large else []
        if anchors:
            for i, j in anchors:
                blocks.append((i, j, 1))
                waiting.append((alo, i, blo, j))
                alo, blo = i + 1, j + 1
            waiting.append((alo, ahi, blo, bhi))
            continue
        if large:
            blocks.extend(_walk(a, b, alo, ahi, blo, bhi, check))
            continue
        matcher = difflib.SequenceMatcher(None, a[alo:ahi], b[blo:bhi], autojunk=False)
        blocks.extend((alo + i, blo + j, size) for i, j, size in matcher.get_matching_blocks() if size)
    merged: list[list[int]] = []
    for i, j, size in sorted(blocks):
        if merged and merged[-1][0] + merged[-1][2] == i and merged[-1][1] + merged[-1][2] == j:
            merged[-1][2] += size
        else:
            merged.append([i, j, size])
    codes: list[Opcode] = []
    i = j = 0
    for x, y, size in [*merged, [len(a), len(b), 0]]:
        if x > i or y > j:
            tag = "replace" if x > i and y > j else "delete" if x > i else "insert"
            codes.append((tag, i, x, j, y))
        if size:
            codes.append(("equal", x, x + size, y, y + size))
        i, j = x + size, y + size
    return codes


# -- comparing characters -------------------------------------------------------------------------


def _characters(line: str, ignore_whitespace: bool, ignore_case: bool) -> tuple[str, list[int]]:
    """The characters of ``line`` that count, and where each of them is in the line."""
    kept: list[str] = []
    places: list[int] = []
    for place, char in enumerate(line):
        if ignore_whitespace and char.isspace():
            continue
        for folded in char.casefold() if ignore_case else char:  # one letter may fold to two
            kept.append(folded)
            places.append(place)
    return "".join(kept), places


def _spans(ranges: list[tuple[int, int]], places: list[int]) -> Spans:
    spans: Spans = []
    for first, last in ranges:
        if last <= first:
            continue
        start, end = places[first], places[last - 1] + 1
        if spans and start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(end, spans[-1][1]))
        else:
            spans.append((start, end))
    return spans


def _display(line: str, tab_width: int) -> str:
    """``line`` as it is drawn: tabs expanded and control characters shown as a dot."""
    return line.expandtabs(tab_width).translate(_CONTROLS)


def _columns_of(line: str, spans: Spans, tab_width: int) -> Spans:
    """``spans`` of characters of ``line`` as ranges of columns of the drawn line."""
    if "\t" not in line:
        return spans
    places: dict[int, int] = {}
    done = column = 0
    for place in sorted({place for span in spans for place in span}):
        lead = column % tab_width  # the piece has to start at the same place between two tab stops
        column += len((" " * lead + line[done:place]).expandtabs(tab_width)) - lead
        done, places[place] = place, column
    return [(places[start], places[end]) for start, end in spans]


def changed_spans(a: str, b: str, ignore_whitespace: bool = False, ignore_case: bool = False) -> tuple[Spans, Spans]:
    """The ranges of characters of two versions of a line that differ, for each of the two."""
    key_a, places_a = _characters(a, ignore_whitespace, ignore_case)
    key_b, places_b = _characters(b, ignore_whitespace, ignore_case)
    most = min(len(key_a), len(key_b))
    start = 0
    while start < most and key_a[start] == key_b[start]:
        start += 1
    end = 0
    while end < most - start and key_a[-end - 1] == key_b[-end - 1]:
        end += 1
    middle_a, middle_b = key_a[start : len(key_a) - end], key_b[start : len(key_b) - end]
    ranges_a = [(start, len(key_a) - end)]
    ranges_b = [(start, len(key_b) - end)]
    if middle_a and middle_b and max(len(middle_a), len(middle_b)) <= CHAR_LIMIT:
        matcher = difflib.SequenceMatcher(None, middle_a, middle_b, autojunk=False)
        common = start + end + sum(block.size for block in matcher.get_matching_blocks())
        if 2 * common < SIMILAR * (len(key_a) + len(key_b)):
            ranges_a, ranges_b = [(0, len(key_a))], [(0, len(key_b))]
        else:
            codes = [code for code in matcher.get_opcodes() if code[0] != "equal"]
            ranges_a = [(start + i1, start + i2) for _tag, i1, i2, _j1, _j2 in codes]
            ranges_b = [(start + j1, start + j2) for _tag, _i1, _i2, j1, j2 in codes]
    return _spans(ranges_a, places_a), _spans(ranges_b, places_b)


# -- the result and its rows ----------------------------------------------------------------------


class Comparison(NamedTuple):
    generation: int
    left: list[str]
    right: list[str]
    codes: list[Opcode]
    added: int
    removed: int
    columns: int  # of the longest line, with tabs expanded
    wide: tuple[str, ...] = ()  # drawn lines whose characters may be wider than a column


class Row(NamedTuple):
    kind: str  # same, changed, removed, added, fold or hunk
    left: int = -1  # the line of the left text, or -1
    right: int = -1
    change: int = -1
    pair: tuple[int, int] | None = None  # the two lines whose characters are compared
    key: int = -1  # of a fold: what ``opened`` remembers
    label: str = ""


def compare(generation: int, left: list[str], right: list[str], ignore_whitespace: bool, ignore_case: bool, tab_width: int,
            check: Callable[[], None] = lambda: None) -> Comparison:
    if ignore_whitespace or ignore_case:
        a = [_key(line, ignore_whitespace, ignore_case) for line in left]
        check()
        b = [_key(line, ignore_whitespace, ignore_case) for line in right]
    else:
        a, b = left, right
    codes = opcodes(a, b, check)
    added = sum(j2 - j1 for tag, _i1, _i2, j1, j2 in codes if tag != "equal")
    removed = sum(i2 - i1 for tag, i1, i2, _j1, _j2 in codes if tag != "equal")
    columns = max((len(line.expandtabs(tab_width)) for side in (left, right) for line in side), default=0)
    check()
    # The bytes of UTF-8 are a cheap guess at the width: more for CJK and emoji than for accented letters.
    wide = heapq.nlargest(WIDE_LINES, (line for side in (left, right) for line in side if not line.isascii()),
                          key=lambda line: len(line) + len(line.encode("utf-8", "surrogatepass")))
    return Comparison(generation, left, right, codes, added, removed, columns, tuple(_display(line, tab_width) for line in wide))


def _range(first: int, count: int) -> str:
    return f"{first + 1 if count else first},{count}"


def _headings(codes: list[Opcode], context: int) -> dict[tuple[int, int], str]:
    """The ``@@`` heading of each hunk, by the lines (left, right) it starts before."""
    hunks: list[list[int]] = []  # [i1, i2, j1, j2]
    for number, (tag, i1, i2, j1, j2) in enumerate(codes):
        if tag == "equal":
            continue
        before = min(context, codes[number - 1][2] - codes[number - 1][1]) if number else 0
        after = min(context, codes[number + 1][2] - codes[number + 1][1]) if number + 1 < len(codes) else 0
        if hunks and i1 - before - hunks[-1][1] < MIN_FOLD:
            hunks[-1][1], hunks[-1][3] = i2 + after, j2 + after
        else:
            hunks.append([i1 - before, i2 + after, j1 - before, j2 + after])
    return {(i1, j1): f"@@ -{_range(i1, i2 - i1)} +{_range(j1, j2 - j1)} @@" for i1, i2, j1, j2 in hunks}


def layout(codes: list[Opcode], unified: bool, context: int | None, opened: set[int]) -> tuple[list[Row], list[tuple[int, int, str]]]:
    """The rows to show, and for every change its first row, the row after it and its kind."""
    rows: list[Row] = []
    changes: list[tuple[int, int, str]] = []
    headings = _headings(codes, HUNK_CONTEXT if context is None else context) if unified else {}

    def heading(i: int, j: int) -> None:
        if (i, j) in headings:
            rows.append(Row("hunk", label=headings[i, j]))

    for number, (tag, i1, i2, j1, j2) in enumerate(codes):
        if tag == "equal":
            head = context if context is not None and number else 0
            tail = context if context is not None and number + 1 < len(codes) else 0
            hidden = i2 - i1 - head - tail
            fold = context is not None and hidden >= MIN_FOLD and i1 not in opened
            offset = 0
            while offset < i2 - i1:
                heading(i1 + offset, j1 + offset)
                if fold and offset == head:
                    rows.append(Row("fold", i1 + offset, j1 + offset, key=i1, label=f"{hidden} unchanged lines"))
                    offset += hidden
                    continue
                rows.append(Row("same", i1 + offset, j1 + offset))
                offset += 1
            continue
        heading(i1, j1)
        first, change = len(rows), len(changes)
        paired = min(i2 - i1, j2 - j1)
        if unified:
            rows.extend(Row("removed", i1 + n, -1, change, (i1 + n, j1 + n) if n < paired else None) for n in range(i2 - i1))
            rows.extend(Row("added", -1, j1 + n, change, (i1 + n, j1 + n) if n < paired else None) for n in range(j2 - j1))
        else:
            rows.extend(Row("changed", i1 + n, j1 + n, change, (i1 + n, j1 + n)) for n in range(paired))
            rows.extend(Row("removed", i1 + n, -1, change) for n in range(paired, i2 - i1))
            rows.extend(Row("added", -1, j1 + n, change) for n in range(paired, j2 - j1))
        changes.append((first, len(rows), tag))
    return rows, changes


# -- the two canvases -----------------------------------------------------------------------------


class _View(ctl.Control):
    """The rows in view. The viewer draws them; this is the focus target and takes the events."""

    default_size = (520, 260)

    def __init__(self, owner: DiffViewer, master: tk.Misc) -> None:
        self.owner = owner
        super().__init__(master)

    def backdrop(self) -> str:
        return look.colours(self)["surface"]

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self.owner._draw_view(width, height, palette)


class _Strip(ctl.Control):
    """The map of the changes beside the scroll bar."""

    default_size = (12, 260)
    focusable = False

    def __init__(self, owner: DiffViewer, master: tk.Misc) -> None:
        self.owner = owner
        super().__init__(master)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self.owner._draw_strip(width, height, palette)


# -- the viewer -----------------------------------------------------------------------------------


class DiffViewer(look.StateOption, tk.Frame):
    """Two texts compared. See the module text."""

    def __init__(self, master: tk.Misc, left: str = "", right: str = "", mode: str = "side", context: int | None = 3,
                 ignore_whitespace: bool = False, ignore_case: bool = False, tab_width: int = 4, toolbar: bool = True,
                 mode_variable: tk.Variable | None = None, state: str = "normal", **options: Any) -> None:
        self._check_texts(left, right)
        self._check_mode(mode)
        self._check_state(state)
        self._context = None if context is None else ctl.whole(context, "context", 0)
        self.tab_width = ctl.whole(tab_width, "tab_width", 1, 16)
        if mode_variable is not None and not isinstance(mode_variable, tk.Variable):
            raise ValueError(f"mode_variable must be a tkinter variable, not {mode_variable!r}")
        super().__init__(master, **options)
        self._mode_name = mode
        self._variable = mode_variable
        if mode_variable is not None:
            held = str(mode_variable.get())
            if held in MODES:
                self._mode_name = held
            else:
                mode_variable.set(mode)
        self._ignore_whitespace, self._ignore_case = bool(ignore_whitespace), bool(ignore_case)
        self._left, self._right = "", ""
        self._lines: tuple[list[str], list[str]] = ([], [])
        self._generation = 0
        self._pending = False
        self._failure = ""
        self._result = Comparison(0, [], [], [], 0, 0, 0)
        self._rows: list[Row] = []
        self._changes: list[tuple[int, int, str]] = []
        self._opened: set[int] = set()
        self._current = -1
        self._top = self._column = self._cursor = 0
        self._side = "right"
        self._hot = self._held = -1
        self._shown: dict[tuple[int, int], str] = {}
        self._marked: dict[tuple[int, int], tuple[Spans, Spans]] = {}
        self._late: list[tuple[int, int]] = []  # pairs in view that still wait for their marks
        self._mark_job: str | None = None
        self._mark_until = 0.0
        self._tails: dict[int, int] = {}  # by width of a pane: the columns the wide lines need

        self.toolbar = tk.Frame(self)
        self._make_toolbar()
        self.box = tk.Frame(self)
        self.backing = fieldbox.Edge(self.box, radius=6)
        self.view = _View(self, self.box)
        self.box.grid_rowconfigure(0, weight=1)
        self.box.grid_columnconfigure(0, weight=1)
        self.view.grid(row=0, column=0, sticky="nsew")
        self.strip = _Strip(self, self)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.yview)
        self.across = ttk.Scrollbar(self, orient="horizontal", command=self.xview)
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)
        if toolbar:
            self.toolbar.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, look.px(self, 8)))
        self.box.grid(row=1, column=0, sticky="nsew")
        self.strip.grid(row=1, column=1, sticky="ns", padx=look.px(self, 4))
        self.bar.grid(row=1, column=2, sticky="ns")
        self.across.grid(row=2, column=0, sticky="ew")

        self.task = BackgroundTask(self, "diff", when_started_again="restart")
        self.task.work = self._work
        self.task.done = self._done
        self.task.error = self._failed
        self._bind_view()
        if mode_variable is not None:
            look.trace(self, mode_variable, self._from_variable)
        look.follow(self, self._restyle)
        self._restyle()
        self._init_state(state)
        self._apply_enabled()
        self.set_texts(left, right)

    def _make_toolbar(self) -> None:
        first, second = tk.Frame(self.toolbar), tk.Frame(self.toolbar)
        first.pack(fill="x")
        second.pack(fill="x", pady=(look.px(self, 8), 0))
        gap = (0, look.px(self, 8))
        self.mode_buttons = buttons.ButtonGroup(first, list(MODE_NAMES.values()), value=MODE_NAMES[self._mode_name])
        self.mode_buttons.on_change = lambda name: setattr(self, "mode", next(m for m in MODES if MODE_NAMES[m] == name))
        self.mode_buttons.pack(side="left", padx=gap)
        self.previous_button = press.IconButton(first, "arrow_up", self.previous_change, tooltip="Previous change (Shift+F8)")
        self.next_button = press.IconButton(first, "arrow_down", self.next_change, tooltip="Next change (F8)")
        self.previous_button.pack(side="left")
        self.next_button.pack(side="left", padx=gap)
        self.label = ttk.Label(first)
        self.label.pack(side="left")
        self.checks: dict[str, toggles.Checkbox] = {}
        for name, text in (("ignore_whitespace", "Ignore white space"), ("ignore_case", "Ignore case")):
            box = toggles.Checkbox(second, text, checked=getattr(self, f"_{name}"))
            box.on_change = lambda value, name=name: setattr(self, name, value)
            box.pack(side="left", padx=gap)
            self.checks[name] = box
        self.copy_buttons: dict[str, press.Button] = {}
        for side in reversed(SIDES):
            button = press.Button(second, f"Copy {side}", lambda side=side: self.copy(side), icon="copy", size="sm")
            button.pack(side="right", padx=(look.px(self, 8), 0))
            self.copy_buttons[side] = button

    def _bind_view(self) -> None:
        listen = self.view.listen
        keys: dict[str, Callable[[], Any]] = {
            "<Up>": lambda: self._move(-1), "<Down>": lambda: self._move(1),
            "<Prior>": lambda: self._page(-1), "<Next>": lambda: self._page(1),
            "<Home>": lambda: self._move_to(0), "<End>": lambda: self._move_to(len(self._rows) - 1),
            "<Left>": lambda: self._scroll_across(-SIDEWAYS), "<Right>": lambda: self._scroll_across(SIDEWAYS),
            "<Return>": lambda: self._open(self._cursor), "<KP_Enter>": lambda: self._open(self._cursor),
            "<space>": lambda: self._open(self._cursor),
            "<F8>": self.next_change, "<Shift-F8>": self.previous_change,
            "<Alt-Down>": self.next_change, "<Alt-Up>": self.previous_change,
            "<Control-Left>": lambda: self._choose("left"), "<Control-Right>": lambda: self._choose("right"),
            "<Control-c>": lambda: self.copy(self._side), "<Control-C>": lambda: self.copy(self._side),
        }
        for sequence, action in keys.items():
            listen(sequence, lambda _event, action=action: self._act(action))
        for sequence, sign in (("<Button-4>", -1), ("<Button-5>", 1)):
            listen(sequence, lambda _event, sign=sign: self._act(lambda: self._scroll_to(self._top + sign * WHEEL)))
            listen(sequence.replace("<", "<Shift-"), lambda _event, sign=sign: self._act(lambda: self._scroll_across(sign * SIDEWAYS)))
        listen("<MouseWheel>", lambda event: self._act(lambda: self._scroll_to(self._top - WHEEL * ((event.delta > 0) - (event.delta < 0)))))
        listen("<Shift-MouseWheel>", lambda event: self._act(lambda: self._scroll_across(-SIDEWAYS * ((event.delta > 0) - (event.delta < 0)))))
        listen("<ButtonPress-1>", self._pressed)
        listen("<ButtonRelease-1>", self._released)
        listen("<Motion>", lambda event: self._light(self._row_at(event.y)))
        listen("<Leave>", lambda _event: self._light(-1))
        listen("<Configure>", lambda _event: self._scrolled())
        listen("<FocusIn>", lambda _event: self._restyle())
        listen("<FocusOut>", lambda _event: self._restyle())
        self.strip.listen("<ButtonPress-1>", self._jump)
        self.strip.listen("<B1-Motion>", self._jump)

    # -- the texts and options -------------------------------------------------------------------

    @staticmethod
    def _check_texts(left: Any, right: Any) -> None:
        for name, text in (("left", left), ("right", right)):
            if not isinstance(text, str):
                raise TypeError(f"{name} must be text, not {type(text).__name__}")

    @staticmethod
    def _check_mode(mode: Any) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}, not {mode!r}")

    def set_texts(self, left: str, right: str) -> None:
        """Compare two other texts. Folds, the current change and the scroll position start again."""
        self._check_texts(left, right)
        self._left, self._right = left, right
        self._lines = (split_lines(left), split_lines(right))
        self._opened.clear()
        self._current, self._top, self._column, self._cursor = -1, 0, 0, 0
        self._show(Comparison(self._generation, [], [], [], 0, 0, 0))
        self._compare()

    @property
    def left(self) -> str:
        return self._left

    @property
    def right(self) -> str:
        return self._right

    @property
    def mode(self) -> str:
        return self._mode_name

    @mode.setter
    def mode(self, mode: str) -> None:
        self._check_mode(mode)
        if mode == self._mode_name:
            return
        anchor, cursor = self._anchor(), self._anchor(self._cursor)
        seen = self._top <= self._cursor < self._top + self._page_size()
        self._mode_name = mode
        self.mode_buttons.value = MODE_NAMES[mode]
        if self._variable is not None and str(self._variable.get()) != mode:
            self._variable.set(mode)
        self._relayout()
        self._return_to(anchor)
        if cursor != (-1, -1):
            self._cursor = self._row_of(cursor)
            if seen:  # the other mode may need more rows between the top and the cursor
                self._move_to(self._cursor)
        self.event_generate("<<ModeChanged>>")

    def _from_variable(self) -> None:
        held = str(self._variable.get())  # type: ignore[union-attr]
        if held in MODES:
            self.mode = held

    @property
    def context(self) -> int | None:
        return self._context

    @context.setter
    def context(self, context: int | None) -> None:
        context = None if context is None else ctl.whole(context, "context", 0)
        if context != self._context:
            anchor = self._anchor()
            self._context = context
            self._opened.clear()
            self._relayout()
            self._return_to(anchor)

    @property
    def ignore_whitespace(self) -> bool:
        return self._ignore_whitespace

    @ignore_whitespace.setter
    def ignore_whitespace(self, value: Any) -> None:
        self._set_ignore("ignore_whitespace", value)

    @property
    def ignore_case(self) -> bool:
        return self._ignore_case

    @ignore_case.setter
    def ignore_case(self, value: Any) -> None:
        self._set_ignore("ignore_case", value)

    def _set_ignore(self, name: str, value: Any) -> None:
        value = ctl.truthy(value)
        if value == getattr(self, f"_{name}"):
            return
        setattr(self, f"_{name}", value)
        self.checks[name].value = value
        self._opened.clear()
        self._current = -1
        self._compare()

    # -- comparing -----------------------------------------------------------------------------

    def _compare(self) -> None:
        self._generation += 1
        self._failure = ""
        left, right = self._lines
        arguments = (self._generation, left, right, self._ignore_whitespace, self._ignore_case, self.tab_width)
        if len(left) + len(right) <= SYNC_LINES and len(self._left) + len(self._right) <= SYNC_CHARS:
            self.task.cancel()
            self._pending = False
            self._show(compare(*arguments))
            self.event_generate("<<DiffReady>>")
        else:
            self._pending = True
            self.task.start(*arguments)
            self._say()
            self.view.invalidate()

    @staticmethod
    def _work(run: Run, *arguments: Any) -> Comparison:
        # Let the window draw first: while this thread computes, every call into Tk waits for the interpreter lock.
        run.sleep(SETTLE)
        return compare(*arguments, check=run.check)

    def _done(self, _run: Run, result: Comparison) -> None:
        if result.generation != self._generation:
            return  # a newer request is on its way
        self._pending = False
        self._replace(result)
        self.event_generate("<<DiffReady>>")

    def _replace(self, result: Comparison) -> None:
        """Show ``result`` in place of one that was on the screen and could be moved in, keeping the lines in view."""
        top, cursor = self._anchor(), self._anchor(self._cursor)
        current = self._anchor(self._changes[self._current][0]) if self._current >= 0 else None
        self._current = -1
        self._show(result)
        if current is not None:
            left, right = current
            starts = [(i1, j1) for tag, i1, _i2, j1, _j2 in result.codes if tag != "equal"]
            self._current = sum(i1 <= left if left >= 0 else j1 <= right for i1, j1 in starts) - 1
        if top != (-1, -1):
            self._cursor = self._row_of(cursor)
            self._scroll_to(self._row_of(top))

    def _failed(self, _run: Run, error: BaseException) -> None:
        self._pending = False
        self._failure = f"Comparison failed: {type(error).__name__}"
        self._say()
        self.view.invalidate()
        self._root().report_callback_exception(type(error), error, error.__traceback__)  # type: ignore[attr-defined]

    @property
    def busy(self) -> bool:
        return self._pending

    @property
    def counts(self) -> tuple[int, int]:
        """Lines added and lines removed."""
        return self._result.added, self._result.removed

    @property
    def change_count(self) -> int:
        return len(self._changes)

    @property
    def current_change(self) -> int:
        """The change that was gone to last, counted from 0; -1 before the first."""
        return self._current

    @property
    def status(self) -> str:
        if self._pending:
            return "Comparing..."
        if self._failure:
            return self._failure
        if not self._changes:
            endings_only = self._left != self._right and self._lines[0] == self._lines[1]
            return "Only line endings differ" if endings_only else "No differences"
        added, removed = self.counts
        return f"{len(self._changes)} change{'s' if len(self._changes) != 1 else ''}, {added} added, {removed} removed"

    def _say(self) -> None:
        self.label.configure(text=self.status)

    def _show(self, result: Comparison) -> None:
        self._result = result
        self._shown.clear()
        self._marked.clear()
        self._late.clear()
        self._tails.clear()
        self._relayout()

    def _relayout(self) -> None:
        self._rows, self._changes = layout(self._result.codes, self._mode_name == "unified", self._context, self._opened)
        if self._current >= len(self._changes):
            self._current = -1
        self._hot = self._held = -1
        self._cursor = min(self._cursor, max(0, len(self._rows) - 1))
        self._say()
        self._scrolled()

    def _anchor(self, number: int | None = None) -> tuple[int, int]:
        """The lines at row ``number`` (the top of the view if None), to find the same place after the rows are made again."""
        for row in self._rows[self._top if number is None else number :]:
            if row.left >= 0 or row.right >= 0:
                return row.left, row.right
        return -1, -1

    def _return_to(self, anchor: tuple[int, int]) -> None:
        left, right = anchor
        for number, row in enumerate(self._rows):
            if (left >= 0 and row.left >= left) or (right >= 0 and row.right >= right):
                self._cursor = number
                self._scroll_to(number)
                return

    def _row_of(self, lines: tuple[int, int]) -> int:
        """The row that shows the lines (left, right) of an anchor, or the fold that hides them."""
        side = 0 if lines[0] >= 0 else 1
        fold = 0
        for number, row in enumerate(self._rows):
            found = (row.left, row.right)[side]
            if found == lines[side]:
                return number
            if row.kind == "fold" and found < lines[side]:
                fold = number
        return fold

    # -- moving ----------------------------------------------------------------------------------

    def next_change(self) -> bool:
        """Go to the next change; False when there is none after the current one."""
        return self._go(self._current + 1)

    def previous_change(self) -> bool:
        return self._go(self._current - 1)

    def _go(self, number: int) -> bool:
        if not 0 <= number < len(self._changes):
            return False
        self._current = number
        self._cursor = self._changes[number][0]
        self._scroll_to(self._cursor - self._page_size() // 3)
        self.event_generate("<<CurrentChanged>>")
        return True

    def copy(self, side: str = "right") -> str:
        """Put the whole ``left`` or ``right`` text on the clipboard and return it."""
        if side not in SIDES:
            raise ValueError(f"side must be one of {', '.join(SIDES)}, not {side!r}")
        text = self._left if side == "left" else self._right
        self.clipboard_clear()
        self.clipboard_append(text)
        return text

    def fold_all(self) -> None:
        """Fold again every run that was opened."""
        self._opened.clear()
        self._relayout()

    def unfold_all(self) -> None:
        self._opened.update(i1 for tag, i1, _i2, _j1, _j2 in self._result.codes if tag == "equal")
        self._relayout()

    def _act(self, action: Callable[[], Any]) -> str | None:
        if not self.enabled:
            return None
        action()
        return "break"

    def _choose(self, side: str) -> None:
        self._side = side

    def _open(self, number: int) -> None:
        if 0 <= number < len(self._rows) and self._rows[number].kind == "fold":
            self._opened.add(self._rows[number].key)
            self._relayout()

    def _move(self, step: int) -> None:
        self._move_to(self._cursor + step)

    def _move_to(self, number: int) -> None:
        self._cursor = max(0, min(number, len(self._rows) - 1))
        page = self._page_size()
        self._scroll_to(min(max(self._top, self._cursor - page + 1), self._cursor))

    def _page(self, sign: int) -> None:
        step = sign * max(1, self._page_size() - 1)
        self._cursor = max(0, min(self._cursor + step, len(self._rows) - 1))
        self._scroll_to(self._top + step)

    # -- scrolling -------------------------------------------------------------------------------

    def _row_height(self) -> int:
        return self.code_font.metrics("linespace") + self.view.px(3)

    def _extent(self, side: str) -> int:
        size = self.view.winfo_height() if side == "height" else self.view.winfo_width()
        return size if size > 3 else int(self.view.cget(side))

    def _page_size(self) -> int:
        return max(1, self._extent("height") // self._row_height())

    def _gutters(self) -> tuple[int, int]:
        """The width of one column of line numbers and of the column of signs."""
        cell = self.code_font.measure("0")
        digits = max(3, len(str(max(len(self._result.left), len(self._result.right)))))
        return digits * cell + self.view.px(10), cell + self.view.px(8)

    def _columns(self) -> int:
        """How many characters fit in a pane."""
        number, sign = self._gutters()
        width = self._extent("width")
        pane = width - 2 * number - sign if self._mode_name == "unified" else width // 2 - number - sign
        return max(1, pane // max(1, self.code_font.measure("0")))

    def _span(self) -> int:
        """The columns that sideways scrolling covers: those of the longest line, and more where wide characters need it."""
        columns = self._columns()
        pane = columns * max(1, self.code_font.measure("0"))
        span = self._tails.get(pane)
        if span is None:
            span = self._result.columns
            for line in self._result.wide:
                low, high = 0, min(len(line), 4 * columns)  # the most characters at the end of the line that fit
                while low < high:
                    middle = (low + high + 1) // 2
                    if self.code_font.measure(line[-middle:]) <= pane:
                        low = middle
                    else:
                        high = middle - 1
                span = max(span, len(line) - low + columns)
            self._tails[pane] = span
        return span

    def _scroll_to(self, top: int) -> None:
        self._top = max(0, min(top, len(self._rows) - self._page_size()))
        self._scrolled()

    def _scroll_across(self, step: int) -> None:
        self._column += step
        self._scrolled()

    def _scrolled(self) -> None:
        """Keep the position inside the content, tell the scroll bars and draw again."""
        page, columns = self._page_size(), self._columns()
        count, widest = len(self._rows), self._span()
        self._top = max(0, min(self._top, count - page))
        self._column = max(0, min(self._column, widest - columns + 1))
        self.bar.set(*((self._top / count, min(1.0, (self._top + page) / count)) if count else (0.0, 1.0)))
        self.across.set(*((self._column / widest, min(1.0, (self._column + columns) / widest)) if widest else (0.0, 1.0)))
        self.view.invalidate()
        self.strip.invalidate()

    def yview(self, *args: str) -> None:
        """What the vertical scroll bar calls."""
        if not self.enabled or not args:
            return
        if args[0] == "moveto":
            self._scroll_to(round(float(args[1]) * len(self._rows)))
        else:
            self._scroll_to(self._top + int(args[1]) * (self._page_size() if args[2] == "pages" else 1))

    def xview(self, *args: str) -> None:
        if not self.enabled or not args:
            return
        if args[0] == "moveto":
            self._column = round(float(args[1]) * self._span())
            self._scrolled()
        else:
            self._scroll_across(int(args[1]) * (self._columns() if args[2] == "pages" else 1))

    # -- the mouse -------------------------------------------------------------------------------

    def _row_at(self, y: int) -> int:
        number = self._top + y // self._row_height()
        return number if y >= 0 and number < len(self._rows) else -1

    def _pressed(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        if self._mode_name == "side":
            self._side = "left" if event.x < self.view.winfo_width() // 2 else "right"
        number = self._row_at(event.y)
        if number >= 0:
            self._cursor = number
            self._held = number if self._rows[number].kind == "fold" else -1
        self.view.invalidate()

    def _released(self, event: tk.Event) -> None:
        held, self._held = self._held, -1
        if self.enabled and held >= 0 and self._row_at(event.y) == held and 0 <= event.x < self.view.winfo_width():
            self._open(held)
        self.view.invalidate()

    def _light(self, number: int) -> None:
        hot = number if self.enabled and number >= 0 and self._rows[number].kind == "fold" else -1
        if hot != self._hot:
            self._hot = hot
            self.view.configure(cursor="hand2" if hot >= 0 else "")
            if not self.view.classic:
                self.view.invalidate()

    def _jump(self, event: tk.Event) -> None:
        height = max(1, self.strip.winfo_height())
        if self.enabled:
            self._scroll_to(int(event.y / height * len(self._rows)) - self._page_size() // 2)

    # -- appearance ------------------------------------------------------------------------------

    @property
    def code_font(self) -> Any:
        return look.font(self, "TkFixedFont")

    def mark_colours(self) -> dict[str, str]:
        """The fills of the marks, of the empty side of a row and of the line numbers."""
        palette = look.colours(self)
        surface = palette["surface"]
        colours = {"gutter": palette["window"] if self.view.classic else palette["surface_alt"], "empty": palette["surface_alt"]}
        for kind, role, weak, strong in (("added", "success", 0.14, 0.32), ("removed", "danger", 0.12, 0.28), ("changed", "warning", 0.14, 0.32)):
            colours[kind] = look.blend(self, surface, palette[role], weak)
            colours[f"{kind}_strong"] = look.blend(self, surface, palette[role], strong)
        return colours

    def _restyle(self) -> None:
        self._tails.clear()  # the font may be another one
        palette = look.colours(self)
        focused = self.view._focused and self.enabled
        self.backing.paint(palette["surface"], *look.field_edge(self, palette, focused))
        inset = look.px(self, fieldbox.Edge.INSET)
        if self.view.classic:
            inset = max(inset, look.px(self, 2) + press.classic_inset(self))
        self.view.grid_configure(padx=inset, pady=inset)
        self._scrolled()

    def _apply_enabled(self) -> None:
        state = "normal" if self.enabled else "disabled"
        for control in (self.view, self.strip, self.mode_buttons, self.previous_button, self.next_button,
                        *self.checks.values(), *self.copy_buttons.values()):
            control.configure(state=state)
        self.label.state(["!disabled" if self.enabled else "disabled"])
        self._hot = self._held = -1
        self._restyle()

    # -- drawing ---------------------------------------------------------------------------------

    def _text_of(self, side: int, line: int) -> str:
        found = self._shown.get((side, line))
        if found is None:
            source = self._result.left if side == 0 else self._result.right
            found = self._shown[side, line] = _display(source[line], self.tab_width)
        return found

    def _marks_of(self, pair: tuple[int, int]) -> tuple[Spans, Spans]:
        found = self._marked.get(pair)
        if found is None:
            if time.monotonic() > self._mark_until:
                self._late.append(pair)
                return [], []
            found = self._compare_pair(pair)
        return found

    def _compare_pair(self, pair: tuple[int, int]) -> tuple[Spans, Spans]:
        a, b = self._result.left[pair[0]], self._result.right[pair[1]]
        spans_a, spans_b = changed_spans(a, b, self._ignore_whitespace, self._ignore_case)
        found = self._marked[pair] = _columns_of(a, spans_a, self.tab_width), _columns_of(b, spans_b, self.tab_width)
        return found

    def _mark_later(self) -> None:
        """Compare one pair that waits and draw again, which asks for the next one."""
        self._mark_job = None
        if self._late:
            self._compare_pair(self._late[0])
            self.view.invalidate()

    def _draw_view(self, width: int, height: int, palette: dict[str, str]) -> None:
        view, font = self.view, self.code_font
        if not self._rows:
            if self._pending:
                view.create_text(width / 2, height / 2, text="Comparing...", fill=palette["text_muted"], font=view.font(), tags="message")
            return
        row_height, colours = self._row_height(), self.mark_colours()
        self._late.clear()  # only what is in view now is worth comparing
        self._mark_until = time.monotonic() + MARK_TIME
        last = min(len(self._rows), self._top + height // row_height + 1)
        for number in range(self._top, last):
            row, y = self._rows[number], (number - self._top) * row_height
            tags = (f"row{number}",)
            if row.kind == "fold":
                self._draw_fold(number, row, y, width, row_height, palette)
            elif row.kind == "hunk":
                view.create_rectangle(0, y, width, y + row_height, fill=colours["gutter"], width=0, tags=(*tags, "hunk"))
                view.create_text(view.px(8), y + row_height / 2, text=row.label, anchor="w", font=font, fill=view.ink(palette, "text_muted"),
                                 tags=(*tags, "text"))
            elif self._mode_name == "unified":
                self._draw_unified(number, row, y, width, row_height, palette, colours)
            else:
                half = width // 2
                for side, start, end in ((0, 0, half), (1, half, width)):
                    self._draw_pane(number, row, side, start, y, end, row_height, palette, colours)
            if self._changes and row.change == self._current and self._current >= 0:
                view.create_rectangle(0, y, view.px(3), y + row_height, fill=look.style_colour(self, "focus", palette["accent"]), width=0,
                                      tags=(*tags, "current"))
        if self._late and self._mark_job is None:
            self._mark_job = look.later(self, self._mark_later, MARK_DELAY)

    def _draw_fold(self, number: int, row: Row, y: int, width: int, row_height: int, palette: dict[str, str]) -> None:
        view = self.view
        tags = (f"row{number}", "fold")
        ink = view.ink(palette, "text" if view.classic else "text_muted")
        if view.classic:
            held = self._held == number
            press.classic_button(view, 0, y, width, y + row_height, palette, held=held, tags=" ".join((*tags, "pressed" if held else "raised")))
        else:
            fill = palette["surface_alt"]
            if self._hot == number:
                fill = look.blend(self, fill, palette["text"], 0.1)
            view.create_rectangle(0, y, width, y + row_height, fill=fill, width=0, tags=tags)
        if number == self._cursor and view._focused and self.enabled:
            back, ink = look.chosen(self, palette, True)
            inset = view.px(2)
            view.create_rectangle(inset, y + inset, width - inset, y + row_height - inset, fill=back, width=0, tags=(*tags, "cursor"))
        view.create_text(width / 2, y + row_height / 2, text=row.label, font=view.font(), fill=ink, tags=(*tags, "text"))

    def _number(self, tags: tuple[str, ...], number: int, line: int, left: int, y: int, wide: int, row_height: int, ink: str,
                palette: dict[str, str]) -> None:
        """A cell of line numbers; the one of the cursor row is drawn as a chosen row."""
        view = self.view
        if number == self._cursor and view._focused and self.enabled:
            back, ink = look.chosen(self, palette, True)
            view.create_rectangle(left, y, left + wide, y + row_height, fill=back, width=0, tags=(*tags, "cursor"))
        if line >= 0:
            view.create_text(left + wide - view.px(5), y + row_height / 2, text=str(line + 1), anchor="e", font=self.code_font, fill=ink,
                             tags=(*tags, "number"))

    def _line(self, tags: tuple[str, ...], side: int, line: int, spans: Spans, strong: str, x: int, y: int, row_height: int, ink: str) -> None:
        view, font = self.view, self.code_font
        shown = self._text_of(side, line)[self._column : self._column + self._columns() + 2]
        for start, end in spans:
            start, end = max(0, start - self._column), min(len(shown), end - self._column)
            if end > start:
                view.create_rectangle(x + font.measure(shown[:start]), y, x + font.measure(shown[:end]), y + row_height, fill=strong, width=0,
                                      tags=(*tags, "strong"))
        view.create_text(x, y + row_height / 2, text=shown, anchor="w", font=font, fill=ink, tags=(*tags, "text"))

    def _draw_pane(self, number: int, row: Row, side: int, start: int, y: int, end: int, row_height: int, palette: dict[str, str],
                   colours: dict[str, str]) -> None:
        view = self.view
        tags = (f"row{number}", SIDES[side])
        line = row.left if side == 0 else row.right
        wide, sign = self._gutters()
        if side:  # covers what is left of the other pane's text
            view.create_rectangle(start, y, end, y + row_height, fill=palette["surface"], width=0, tags=(*tags, "pane"))
        marked = row.kind != "same"
        if marked:
            fill = colours["empty"] if line < 0 else colours[row.kind]
            view.create_rectangle(start, y, end, y + row_height, fill=fill, width=0, tags=(*tags, "line"))
        else:
            view.create_rectangle(start, y, start + wide, y + row_height, fill=colours["gutter"], width=0, tags=(*tags, "gutter"))
        if side:  # per row, so that it does not cross a fold or a heading
            view.create_line(start, y, start, y + row_height, fill=palette["border"], tags=(*tags, "divider"))
        ink = view.ink(palette)
        self._number(tags, number, line, start, y, wide, row_height, ink if marked else view.ink(palette, "text_muted"), palette)
        if line < 0:
            return
        if marked:
            symbol = {"changed": "~", "removed": "-", "added": "+"}[row.kind]
            view.create_text(start + wide + sign / 2, y + row_height / 2, text=symbol, font=self.code_font, fill=ink, tags=(*tags, "symbol"))
        spans = self._marks_of(row.pair)[side] if row.pair else []
        self._line(tags, side, line, spans, colours["changed_strong"], start + wide + sign, y, row_height, ink)

    def _draw_unified(self, number: int, row: Row, y: int, width: int, row_height: int, palette: dict[str, str],
                      colours: dict[str, str]) -> None:
        view = self.view
        tags = (f"row{number}",)
        wide, sign = self._gutters()
        marked = row.kind != "same"
        if marked:
            view.create_rectangle(0, y, width, y + row_height, fill=colours[row.kind], width=0, tags=(*tags, "line"))
        else:
            view.create_rectangle(0, y, 2 * wide, y + row_height, fill=colours["gutter"], width=0, tags=(*tags, "gutter"))
        ink = view.ink(palette)
        for cell, line in enumerate((row.left, row.right)):
            self._number(tags, number, line, cell * wide, y, wide, row_height, ink if marked else view.ink(palette, "text_muted"), palette)
        if marked:
            symbol = "-" if row.kind == "removed" else "+"
            view.create_text(2 * wide + sign / 2, y + row_height / 2, text=symbol, font=self.code_font, fill=ink, tags=(*tags, "symbol"))
        side, line = (0, row.left) if row.kind == "removed" else (1, row.right)
        spans = self._marks_of(row.pair)[side] if row.pair else []
        strong = colours[f"{row.kind}_strong"] if marked else ""
        self._line(tags, side, line, spans, strong, 2 * wide + sign, y, row_height, ink)

    def _draw_strip(self, width: int, height: int, palette: dict[str, str]) -> None:
        strip = self.strip
        if strip.classic:
            strip.round_rect(0, 0, width, height, 0, fill=palette["surface"], relief="sunken")
        else:
            strip.round_rect(0, 0, width, height, strip.px(4), fill=palette["surface_alt"])
        count = len(self._rows)
        if not count:
            return
        roles = {"replace": "warning", "delete": "danger", "insert": "success"}
        runs: list[list[Any]] = []  # [top, bottom, colour]: changes that share pixels are one mark
        for first, end, tag in self._changes:
            top = min(first * height // count, height - 2)
            bottom = max(top + 2, end * height // count)
            colour = strip.faded(palette[roles[tag]], palette)
            if runs and runs[-1][2] == colour and top <= runs[-1][1]:
                runs[-1][1] = max(runs[-1][1], bottom)
            else:
                runs.append([top, bottom, colour])
        inset = strip.px(2)
        for top, bottom, colour in runs:
            strip.create_rectangle(inset, top, width - inset, bottom, fill=colour, width=0, tags="mark")
        page = self._page_size()
        if page < count:
            strip.create_rectangle(0, self._top * height // count, width - 1, (self._top + page) * height // count, outline=palette["text_muted"],
                                   tags="window")


__all__ = ["DiffViewer", "MODES", "changed_spans", "opcodes"]
