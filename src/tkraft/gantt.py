"""Gantt: a chart of tasks over time. Standard library only.

    gantt = Gantt(parent, zoom="day")
    gantt.pack(fill="both", expand=True)
    gantt.set_tasks([Task("p", "Build", date(2026, 12, 7)),
                     Task("a", "Foundations", date(2026, 12, 7), date(2026, 12, 9), progress=0.5, parent="p"),
                     Task("m", "Roof on", date(2026, 12, 17), milestone=True, depends=("a",))])
    gantt.on_change = lambda change: change.start >= date.today()            # False refuses

The names stand in a column at the left; drag the divider to make it wider. A task that is the ``parent`` of others is a
group: it is drawn as a summary bar over the span of its children, with their progress weighted by their length, and it
folds. A group's own dates and progress are not used. ``depends`` lists the tasks that must finish first; each is drawn as
an arrow, in the danger colour when the later task starts too early. ``end`` is the last day of a task.

Mouse: click to choose, drag a bar to move a task, drag one of its ends to change its length (whole days), double click to
open it (``on_open(task)``) or to fold a group, click the arrow before a group to fold it. Escape cancels a drag. The wheel
scrolls, with Shift sideways, and with Control it zooms.

Keys: Up and Down choose, Home and End go to the first and last row, Page Up and Page Down move by a screen. Left and Right
move the chosen task by a day, Shift+Left and Shift+Right change its length. On a group Left folds and Right unfolds, and
Space does both. Where nothing can be moved, Left and Right scroll; Control+Left and Control+Right always do. Enter opens,
plus and minus zoom, F fits the time axis
to all tasks, T goes to today.

``on_change(change)`` runs before a task is moved or resized by the mouse or the keys; False refuses. After a change the
widget generates ``<<TaskChanged>>`` and ``last_change`` holds the ``Change``. ``<<TaskSelected>>`` and ``on_select(task)``
follow the chosen task, and ``variable`` holds its id as text. Changes made by the program with ``add``, ``replace``,
``remove`` and ``set_tasks`` run no callback for a change. ``state`` is ``normal``, ``readonly`` or ``disabled``.
"""

from __future__ import annotations

import calendar
import dataclasses
import datetime
import math
import tkinter as tk
from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import look as look
from . import navigation as navigation
from . import paint as paint
from . import pickers as pickers
from . import press as press

ZOOMS = ("day", "week", "month")
DAY_WIDTHS = {"day": 30, "week": 14, "month": 4}  # design pixels
MARGINS = {"day": 7, "week": 14, "month": 31}  # days that can be scrolled to before and after the tasks
UPPER = {"day": "month", "week": "month", "month": "year"}  # the unit of the first row of the heading
FIRST_DAY, LAST_DAY = datetime.date.min.toordinal(), datetime.date.max.toordinal()
TICK_MS = 60_000


def today() -> datetime.date:
    """The present day."""
    return datetime.date.today()


# -- pure helpers ------------------------------------------------------------------------------------


def date_to_x(day: datetime.date, first: datetime.date, day_width: float) -> float:
    """The left edge of ``day`` when ``first`` begins at 0 and every day is ``day_width`` wide."""
    return (day - first).days * day_width


def x_to_date(x: float, first: datetime.date, day_width: float) -> datetime.date:
    """The day at ``x``, the reverse of ``date_to_x``; it stays within the calendar."""
    if not day_width > 0:
        raise ValueError(f"day_width must be more than 0, not {day_width!r}")
    return _day(first.toordinal() + math.floor(x / day_width))


def summary_span(spans: Iterable[tuple[datetime.date, datetime.date]]) -> tuple[datetime.date, datetime.date] | None:
    """From the earliest start to the latest end of ``(start, end)`` pairs; None when there are none."""
    found = list(spans)
    return (min(start for start, _end in found), max(end for _start, end in found)) if found else None


def find_cycle(after: Mapping[Any, Iterable[Any]]) -> list[Any]:
    """A cycle in a graph given as ``node -> the nodes after it``, its first node repeated at the end; [] when there is none."""
    done: set[Any] = set()
    for root in after:
        if root in done:
            continue
        path: list[Any] = [root]
        places: dict[Any, int] = {root: 0}
        walk = [iter(after[root])]
        while walk:  # without recursion: a long chain of tasks would run out of it
            node = next(walk[-1], _NOTHING)
            if node is _NOTHING:
                walk.pop()
                done.add(path[-1])
                del places[path.pop()]
            elif node in places:
                return [*path[places[node]:], node]
            elif node not in done:
                places[node] = len(path)
                path.append(node)
                walk.append(iter(after.get(node, ())))
    return []


_NOTHING = object()


def _day(ordinal: int) -> datetime.date:
    return datetime.date.fromordinal(max(FIRST_DAY, min(LAST_DAY, ordinal)))


def _periods(unit: str, first: int, last: int, first_weekday: int) -> Iterator[tuple[int, int]]:
    """The days, weeks, months or years that touch the ordinals ``first`` to ``last``, as ``(start, stop)`` ordinals.
    ``stop`` is the first day after; the first week of the calendar may start before day 1."""
    at = first
    while at <= last:
        if unit == "day":
            start, stop = at, at + 1
        elif unit == "week":
            start = at - ((at - 1) % 7 - first_weekday) % 7  # ordinal 1 is a Monday
            stop = start + 7
        else:
            day = _day(at)
            if unit == "month":
                start = day.replace(day=1).toordinal()
                stop = start + calendar.monthrange(day.year, day.month)[1]
            else:
                start = day.replace(month=1, day=1).toordinal()
                stop = start + (366 if calendar.isleap(day.year) else 365)
        yield start, stop
        at = stop


# -- tasks --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Task:
    """One task. It does not change: ``Gantt.replace`` puts another one in its place.

    ``start`` and ``end`` are dates and ``end`` is the last day (``start`` when not given). ``progress`` goes from 0 to 1.
    ``parent`` is the id of the group the task is in, ``depends`` the ids of the tasks that must finish before it starts.
    A ``milestone`` is one day, drawn as a diamond. ``data`` is for the program. A task with ``editable=False`` can be
    chosen and opened but not moved."""

    id: Any
    name: str
    start: datetime.date
    end: datetime.date | None = None
    progress: float = 0.0
    parent: Any = None
    milestone: bool = False
    depends: tuple[Any, ...] = ()
    data: Any = dataclasses.field(default=None, compare=False)
    editable: bool = True

    def __post_init__(self) -> None:
        def put(name: str, value: Any) -> None:
            object.__setattr__(self, name, value)

        if self.id is None or not isinstance(self.id, Hashable):
            raise ValueError(f"id must be a value that can be a dictionary key and not None, not {self.id!r}")
        put("name", "" if self.name is None else str(self.name))
        if self.end is None:
            put("end", self.start)
        for name in ("start", "end"):
            value = getattr(self, name)
            if not isinstance(value, datetime.date) or isinstance(value, datetime.datetime):
                raise TypeError(f"{name} must be a date, not {value!r}")
        assert self.end is not None
        if self.end < self.start:
            raise ValueError(f"end must not be before start: {self.end} is before {self.start}")
        progress = ctl.number(self.progress, "progress")
        if not 0 <= progress <= 1:
            raise ValueError(f"progress must be from 0 to 1, not {self.progress!r}")
        put("progress", progress)
        put("milestone", bool(self.milestone))
        put("editable", bool(self.editable))
        if self.milestone and self.end != self.start:
            raise ValueError(f"a milestone is one day: end must be {self.start}, not {self.end}")
        if isinstance(self.depends, (str, bytes)) or not isinstance(self.depends, Iterable):
            raise TypeError(f"depends must be a list of task ids, not {self.depends!r}")
        depends = tuple(self.depends)
        if any(not isinstance(key, Hashable) for key in (*depends, self.parent)):
            raise ValueError(f"parent and depends must hold task ids, not {self.parent!r} and {depends!r}")
        put("depends", tuple(dict.fromkeys(depends)))


@dataclass(frozen=True)
class Change:
    """A move or a resize: ``kind`` is ``move``, ``start`` or ``end`` (the end that was dragged)."""

    id: Any
    kind: str
    old_start: datetime.date
    old_end: datetime.date
    start: datetime.date
    end: datetime.date


def check_tasks(tasks: Iterable[Task]) -> dict[Any, Task]:
    """The tasks by id, in their order. ValueError for an id used twice, an unknown parent or dependency, a milestone
    with children, and for dependencies or parents that go round in a circle."""
    found: dict[Any, Task] = {}
    for task in tasks:
        if not isinstance(task, Task):
            raise ValueError(f"tasks must hold Task objects, not {task!r}")
        if task.id in found:
            raise ValueError(f"tasks must have different ids: {task.id!r} is there twice")
        found[task.id] = task
    # Every task has a node for its start and one for its finish. A group starts before its children and finishes after
    # them, so a child that waits for its own group is a cycle too.
    after: dict[tuple[Any, int], list[tuple[Any, int]]] = {(key, side): [] for key in found for side in (0, 1)}
    for key, task in found.items():
        after[key, 0].append((key, 1))
        if task.parent is not None:
            if task.parent not in found:
                raise ValueError(f"task {key!r} has the unknown parent {task.parent!r}")
            if found[task.parent].milestone:
                raise ValueError(f"milestone {task.parent!r} cannot be a group, but {key!r} is in it")
            after[task.parent, 0].append((key, 0))
            after[key, 1].append((task.parent, 1))
        for other in task.depends:
            if other not in found:
                raise ValueError(f"task {key!r} depends on the unknown task {other!r}")
            after[other, 1].append((key, 0))
    cycle = find_cycle(after)
    if cycle:
        names = " -> ".join(repr(key) for key in dict.fromkeys(key for key, _side in cycle))
        raise ValueError(f"parents and dependencies go round in a cycle: {names}")
    return found


class _Rows:
    """What follows from the tasks and the folded groups: the rows on show, the spans and the arrows."""

    def __init__(self, tasks: dict[Any, Task], folded: set[Any]) -> None:
        children: dict[Any, list[Any]] = {}
        for key, task in tasks.items():
            children.setdefault(task.parent, []).append(key)
        self.groups = {key for key in children if key is not None}
        everything: list[Any] = []
        self.rows: list[tuple[Any, int]] = []  # id and depth
        anchor: dict[Any, Any] = {}  # the row that stands for a task: itself, or the folded group that hides it
        stack = [(key, 0, None) for key in reversed(children.get(None, []))]
        while stack:
            key, depth, hidden = stack.pop()
            everything.append(key)
            anchor[key] = key if hidden is None else hidden
            if hidden is None:
                self.rows.append((key, depth))
                hidden = key if key in folded else None
            stack.extend((child, depth + 1, hidden) for child in reversed(children.get(key, [])))
        self.row_of = {key: index for index, (key, _depth) in enumerate(self.rows)}
        self.spans: dict[Any, tuple[datetime.date, datetime.date]] = {}
        self.progress: dict[Any, float] = {}
        weights: dict[Any, tuple[float, int]] = {}  # days done and days, of the tasks under a group
        for key in reversed(everything):  # children before their group
            task = tasks[key]
            if key in self.groups:
                span = summary_span(self.spans[child] for child in children[key])
                assert span is not None and task.end is not None
                done = sum(weights[child][0] for child in children[key])
                days = sum(weights[child][1] for child in children[key])
                self.spans[key], self.progress[key], weights[key] = span, done / days, (done, days)
            else:
                assert task.end is not None
                days = (task.end - task.start).days + 1
                self.spans[key], self.progress[key], weights[key] = (task.start, task.end), task.progress, (task.progress * days, days)
        self.links: list[tuple[int, int, Any, Any]] = []  # from row, to row, from task, to task
        for key, task in tasks.items():
            for other in task.depends:
                first, second = anchor[other], anchor[key]
                if first != second:
                    self.links.append((self.row_of[first], self.row_of[second], other, key))


@dataclass
class _Grab:
    """A press on a bar, which becomes a drag when the pointer moves."""

    id: Any
    part: str  # "move", "start" or "end"
    x: int  # where the pointer was pressed
    first: float  # the day at the left edge of the view at the press
    at: int = 0  # where the pointer was last
    dates: tuple[datetime.date, datetime.date] | None = None  # where the bar would go; None until the pointer has moved


# -- the drawn part ------------------------------------------------------------------------------------


class _Board(ctl.Control):
    """Draws the names, the heading and the bars that are on show, and turns the mouse and the keys into changes."""

    default_size = (760, 360)

    def __init__(self, chart: Gantt, state: str) -> None:
        self.chart = chart
        self.top = 0  # pixels of rows above the view
        self.left: float | None = None  # the day (as an ordinal) at the left edge of the time area; None: not scrolled yet
        self.grab: _Grab | None = None
        self.divider = False  # the divider is being dragged
        self.fit_pending = False  # a fit was asked for before the chart was shown
        self.hot: int | None = None  # the row under the pointer
        self._bar_look = ("", "")  # the style and the colour the scroll bars were made for
        super().__init__(chart, state=state)
        self.vbar = ttk.Scrollbar(chart, orient="vertical", command=self._scrolled_y, takefocus=0)
        self.hbar = ttk.Scrollbar(chart, orient="horizontal", command=self._scrolled_x, takefocus=0)
        self._today = today()
        self._job_tick = look.later(self, self._tick, TICK_MS)
        for sequence, call in (("<Motion>", self._motion), ("<Leave>", self._leave), ("<ButtonPress-1>", self._press),
                               ("<B1-Motion>", self._dragged), ("<ButtonRelease-1>", self._release), ("<Double-Button-1>", self._double)):
            self.listen(sequence, call)
        for modifier, call in (("", self._wheel), ("Shift-", self._wheel_across), ("Control-", self._wheel_zoom)):
            for event in ("MouseWheel", "Button-4", "Button-5"):
                self.listen(f"<{modifier}{event}>", call)
        keys: dict[str, Callable[[], Any]] = {
            "Up": lambda: self._step(-1), "Down": lambda: self._step(1), "Home": lambda: self._step(-len(chart._data.rows)),
            "End": lambda: self._step(len(chart._data.rows)), "Prior": lambda: self._step(-self._page()), "Next": lambda: self._step(self._page()),
            "Left": lambda: self._arrow(-1, False), "Right": lambda: self._arrow(1, False), "Shift-Left": lambda: self._arrow(-1, True),
            "Shift-Right": lambda: self._arrow(1, True), "Control-Left": lambda: self.scroll_days(-1), "Control-Right": lambda: self.scroll_days(1),
            "Return": self._open, "KP_Enter": self._open, "space": self._fold_current, "plus": lambda: chart._zoom_by(-1),
            "KP_Add": lambda: chart._zoom_by(-1), "minus": lambda: chart._zoom_by(1), "KP_Subtract": lambda: chart._zoom_by(1),
        }
        for keysym, action in keys.items():
            self.listen(f"<{keysym}>", lambda _event, action=action: self._key(action))
        for keysyms, letter in ((("t", "T"), lambda: chart.go_to(today())), (("f", "F"), chart.zoom_to_fit)):
            for keysym in keysyms:  # the capital is what comes with Shift or Caps Lock
                self.listen(f"<{keysym}>", lambda event, letter=letter: self._letter(event, letter))
        self.listen("<Escape>", lambda _event: "break" if self.cancel() else None)

    # -- where things are

    def size(self) -> tuple[int, int]:
        width, height = self.winfo_width(), self.winfo_height()
        return (width, height) if width >= 4 and height >= 4 else (int(self.cget("width")), int(self.cget("height")))

    @property
    def names(self) -> int:
        """The width of the column of names, which leaves some room for time."""
        wanted = self.chart._names if self.chart._names is not None else self.px(220)
        return max(self.px(80), min(wanted, self.size()[0] - self.px(120)))

    @property
    def day_width(self) -> int:
        return self.px(DAY_WIDTHS[self.chart.zoom])

    @property
    def line(self) -> int:
        """The height of one row of the heading."""
        return max(self.px(24), self.font().metrics("linespace") + self.px(6))

    @property
    def head(self) -> int:
        return 2 * self.line

    @property
    def row(self) -> int:
        return max(self.px(32), self.font().metrics("linespace") + self.px(10))

    @property
    def bar_size(self) -> int:
        """How wide a scrollbar is."""
        return min(self.hbar.winfo_reqheight(), self.px(14))

    def view_height(self) -> int:
        return max(1, self.size()[1] - self.head - self.bar_size)

    def right(self) -> int:
        """Where the time area ends."""
        tall = len(self.chart._data.rows) * self.row > self.view_height()
        return self.size()[0] - (self.bar_size if tall else 0)

    def view_days(self) -> float:
        return max(1, self.right() - self.names) / self.day_width

    def home(self) -> int:
        """Where the view starts when nobody has scrolled: two days before the first task."""
        starts = [start.toordinal() for start, _end in self.chart._data.spans.values()]
        return (min(starts) if starts else today().toordinal()) - 2

    def first(self) -> float:
        left = self.home() if self.left is None else self.left
        return max(FIRST_DAY, min(left, LAST_DAY + 1 - self.view_days()))  # the view ends with the calendar

    def x_of(self, ordinal: float) -> int:
        return round(self.names + (ordinal - self.first()) * self.day_width)

    def row_top(self, index: int) -> int:
        return self.head + index * self.row - self.top

    def visible_rows(self) -> range:
        self.top = max(0, min(self.top, len(self.chart._data.rows) * self.row - self.view_height()))
        first = self.top // self.row
        last = (self.top + self.size()[1] - self.head) // self.row
        return range(first, min(len(self.chart._data.rows), last + 1))

    def bar_box(self, index: int) -> tuple[int, int, int, int]:
        """Left, top, right and bottom of the bar (or the diamond) in a row."""
        data, chart = self.chart._data, self.chart
        key = data.rows[index][0]
        start, end = data.spans[key]
        middle = self.row_top(index) + self.row // 2
        if chart._tasks[key].milestone and key not in data.groups:
            size = min(self.px(16), self.row - self.px(8))
            left = self.x_of(start.toordinal() + 0.5) - size // 2
            return left, middle - size // 2, left + size, middle - size // 2 + size
        left, high = self.x_of(start.toordinal()), self.px(18)
        return left, middle - high // 2, max(left + self.px(4), self.x_of(end.toordinal() + 1)), middle - high // 2 + high

    def on_show(self, index: int) -> bool:
        return self.row_top(index) + self.row > self.head and self.row_top(index) < self.size()[1] - self.bar_size

    def indent(self, depth: int) -> int:
        return self.px(8) + depth * self.px(16)

    def hit(self, x: int, y: int) -> tuple[str, int]:
        """What is at a place: ``divider``, ``head``, ``fold``, ``name``, ``start``, ``end``, ``move``, ``bar`` (of a
        group or a task that does not move), ``row`` or nothing, and the row."""
        if abs(x - self.names) <= self.px(4):
            return "divider", -1
        if y < self.head:
            return "head", -1
        index = (y - self.head + self.top) // self.row
        data = self.chart._data
        if not 0 <= index < len(data.rows):
            return "", -1
        key, depth = data.rows[index]
        if x < self.names:
            if key in data.groups and self.indent(depth) <= x < self.indent(depth) + self.px(20):
                return "fold", index
            return "name", index
        left, top, right, bottom = self.bar_box(index)
        slack = max(0, (self.px(8) - (right - left)) // 2)
        if not (left - slack <= x < right + slack and top - self.px(3) <= y < bottom + self.px(3)):
            return "row", index
        if key in data.groups or not self.chart._movable(key):
            return "bar", index
        if not self.chart._tasks[key].milestone:
            reach = min(self.px(6), (right - left) / 4)
            if x >= right - reach:
                return "end", index
            if x < left + reach:
                return "start", index
        return "move", index

    # -- scrolling

    def bounds(self) -> tuple[float, float]:
        """The first and the last day (ordinals) that the horizontal bar runs over: from a margin before the tasks and the
        present day until the last of them stands near the left edge."""
        spans = self.chart._data.spans.values()
        now = today().toordinal()
        low = min([now, *(start.toordinal() for start, _end in spans)]) - MARGINS[self.chart.zoom]
        high = max([now, *(end.toordinal() for _start, end in spans)]) + self.view_days()
        first = self.first()
        return max(FIRST_DAY, min(low, first)), min(LAST_DAY + 1, max(high, first + self.view_days()))

    def fit_all(self) -> None:
        """The most detailed zoom that shows every task, scrolled to the first; the widest one when none does."""
        spans = self.chart._data.spans.values()
        if not spans:
            self.fit_pending = False  # there is nothing to fit, now or when tasks come later
            return
        low = min(start.toordinal() for start, _end in spans)
        high = max(end.toordinal() for _start, end in spans) + 1
        room = max(1, self.right() - self.names)
        for zoom in ZOOMS:
            width = self.px(DAY_WIDTHS[zoom])
            pad = math.ceil(self.px(10) / width)  # room for half a milestone at either end
            if (high - low + 2 * pad) * width <= room:
                break
        self.chart._zoom = zoom
        self.scroll_to_day(low - pad)

    def scroll_to_day(self, ordinal: float) -> None:
        self.fit_pending = False  # the latest wish counts
        self.left = max(FIRST_DAY, min(LAST_DAY + 1 - self.view_days(), ordinal))
        if self.grab is not None and self.grab.dates is not None:  # the days moved under the pointer
            self._follow(self.grab)
        self.invalidate()

    def scroll_days(self, days: float) -> bool:
        low, high = self.bounds()
        now = self.first()
        wanted = max(min(low, now), min(now + days, max(now, high - self.view_days())))
        if wanted == now:
            return False
        self.scroll_to_day(wanted)
        return True

    def scroll_rows(self, pixels: int) -> bool:
        wanted = max(0, min(self.top + pixels, len(self.chart._data.rows) * self.row - self.view_height()))
        if wanted == self.top:
            return False
        self.top = wanted
        self.invalidate()
        return True

    def xview(self, *args: Any) -> Any:
        """As for a canvas: without arguments the part on show, else ``moveto`` or ``scroll``."""
        low, high = self.bounds()
        total = max(high - low, 1e-9)
        if not args:
            return (self.first() - low) / total, min(1.0, (self.first() + self.view_days() - low) / total)
        if args[0] == "moveto":
            self.scroll_to_day(round(max(low, min(low + float(args[1]) * total, high - self.view_days()))))
        else:
            self.scroll_days(int(float(args[1])) * (1 if args[2] == "units" else max(1, int(self.view_days()) - 1)))
        return None

    def yview(self, *args: Any) -> Any:
        total = max(1, len(self.chart._data.rows) * self.row)
        if not args:
            return self.top / total, min(1.0, (self.top + self.view_height()) / total)
        if args[0] == "moveto":
            self.scroll_rows(round(float(args[1]) * total) - self.top)
        else:
            self.scroll_rows(int(float(args[1])) * (self.row if args[2] == "units" else max(self.row, self.view_height() - self.row)))
        return None

    def _scrolled_x(self, *args: Any) -> None:
        if self.enabled:
            self.xview(*args)

    def _scrolled_y(self, *args: Any) -> None:
        if self.enabled:
            self.yview(*args)

    def reveal_row(self, index: int) -> None:
        above = index * self.row
        if above < self.top:
            self.scroll_rows(above - self.top)
        elif above + self.row > self.top + self.view_height():
            self.scroll_rows(above + self.row - self.view_height() - self.top)

    def reveal_days(self, start: datetime.date, end: datetime.date) -> None:
        """Scroll sideways as little as needed to show ``start`` to ``end``; the start when both do not fit."""
        first, days = self.first(), self.view_days()
        if start.toordinal() < first:
            self.scroll_to_day(start.toordinal() - 1)
        elif end.toordinal() + 1 > first + days:
            self.scroll_to_day(min(start.toordinal(), math.ceil(end.toordinal() + 2 - days)))

    def _wheel(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        return "break" if self.scroll_rows(navigation._wheel_step(event) * self.px(48)) else None

    def _wheel_across(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        return "break" if self.scroll_days(navigation._wheel_step(event) * max(1, round(self.px(48) / self.day_width))) else None

    def _wheel_zoom(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        self.chart._zoom_by(navigation._wheel_step(event))
        return "break"

    # -- the pointer

    def _point(self, x: int, y: int) -> None:
        """The cursor and the row under the pointer."""
        part, index = self.hit(x, y) if self.enabled else ("", -1)
        shape = "sb_h_double_arrow" if part in ("divider", "start", "end") else "fleur" if part == "move" else "hand2" if part == "fold" else ""
        if str(self.cget("cursor")) != shape:
            tk.Canvas.configure(self, cursor=shape)
        hot = index if index >= 0 else None
        if hot != self.hot:
            self.hot = hot
            if not self.classic:  # the old desktops light nothing up
                self.invalidate()

    def _motion(self, event: tk.Event) -> None:
        self._point(event.x, event.y)

    def _leave(self, _event: tk.Event) -> None:
        if self.grab is None and not self.divider:
            self._point(-self.px(100), -1)

    def _press(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        self.cancel()
        part, index = self.hit(event.x, event.y)
        if part == "divider":
            self.divider = True
        elif index >= 0:
            key = self.chart._data.rows[index][0]
            if part == "fold":
                self.chart.toggle(key)
                return
            self.chart._select(key)
            # on_select may have removed the task or destroyed the chart
            if part in ("move", "start", "end") and look.alive(self) and key in self.chart._tasks and self.chart._movable(key):
                self.grab = _Grab(key, part, event.x, self.first())
                self.invalidate()

    def _dragged(self, event: tk.Event) -> None:
        if self.divider:
            self.chart._names = max(self.px(80), min(event.x, self.size()[0] - self.px(120)))
            self.invalidate()
            return
        grab = self.grab
        if grab is None or (grab.dates is None and abs(event.x - grab.x) < self.px(4)):
            return
        grab.at = event.x
        self._follow(grab)
        self.invalidate()

    def _follow(self, grab: _Grab) -> None:
        """The dates of a drag, from the days between the press and the pointer, the scrolling since then included."""
        task = self.chart._tasks[grab.id]
        assert task.end is not None
        days = self.first() - grab.first + (grab.at - grab.x) / self.day_width
        grab.dates = _shifted(task.start, task.end, grab.part, round(days))

    def _release(self, event: tk.Event) -> None:
        grab, self.grab, self.divider = self.grab, None, False
        if grab is not None:
            self.invalidate()
            if grab.dates is not None:
                self.chart._apply(grab.id, grab.dates, grab.part)
        if look.alive(self):
            self._point(event.x, event.y)

    def _double(self, event: tk.Event) -> str:
        if not self.enabled:
            return "break"
        part, index = self.hit(event.x, event.y)
        if index >= 0:
            key = self.chart._data.rows[index][0]
            if part == "fold" or key in self.chart._data.groups:
                self.chart.toggle(key)
            else:
                self.chart._select(key)
                self._open()
        return "break"

    def cancel(self) -> bool:
        """Give up a drag; True when there was one."""
        dragging = self.grab is not None or self.divider
        self.grab, self.divider = None, False
        if dragging:
            self.invalidate()
        return dragging

    # -- the keys

    def _key(self, action: Callable[[], Any]) -> str | None:
        if not self.enabled:
            return None
        self.cancel()
        action()
        return "break"

    def _letter(self, event: tk.Event, action: Callable[[], Any]) -> str | None:
        # a letter with Control or Alt belongs to the application
        other = 0x4 | 0x20000 | (0 if self.tk.call("tk", "windowingsystem") == "win32" else 0x8)
        if isinstance(event.state, int) and event.state & other:
            return None
        return self._key(action)

    def _page(self) -> int:
        return max(1, self.view_height() // self.row - 1)

    def _step(self, by: int) -> None:
        rows = self.chart._data.rows
        if not rows:
            return
        now = self.chart._data.row_of.get(self.chart.current)
        index = (0 if by > 0 else len(rows) - 1) if now is None else max(0, min(len(rows) - 1, now + by))
        self.chart.current = rows[index][0]

    def _arrow(self, by: int, resize: bool) -> None:
        chart, key = self.chart, self.chart.current
        if key is not None and key in chart._data.groups and not resize:
            (chart.collapse if by < 0 else chart.expand)(key)
        elif key is None or not chart._movable(key) or (resize and chart._tasks[key].milestone):
            self.scroll_days(by)
        else:
            task = chart._tasks[key]
            assert task.end is not None
            part = "end" if resize else "move"
            start, end = _shifted(task.start, task.end, part, by)
            chart._apply(key, (start, end), part)
            if look.alive(self) and key in chart._tasks:  # the callback may remove it
                now = chart._tasks[key]
                assert now.end is not None
                self.reveal_days(now.end if resize else now.start, now.end)

    def _fold_current(self) -> None:
        if self.chart.current is not None:
            self.chart.toggle(self.chart.current)

    def _open(self) -> None:
        if self.chart.current is not None and self.chart.on_open is not None:
            self.chart.on_open(self.chart._tasks[self.chart.current])

    # -- drawing

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self.fit_pending and self.winfo_ismapped():
            self.fit_all()
        if self.left is None and self.chart._tasks:  # from now on the view stays where it is
            self.left = self.home()
        rows, names, right = self.visible_rows(), self.names, self.right()
        bottom = height - self.bar_size
        surface = palette["surface"] if self.enabled else palette["surface_alt"]
        line = look.blend(self, surface, palette["border"], 0.5)
        self._rect(0, 0, width, height, surface)
        self._draw_weekends(right, bottom, palette)
        self._draw_marked_rows(rows, width, palette, names)
        self._draw_grid(right, bottom, line)
        for index in rows:
            self._rect(names, self.row_top(index) + self.row - 1, right, self.row_top(index) + self.row, line)
        now = today().toordinal()
        x = self.x_of(now + 0.5)
        if names <= x < right:
            colour = self.faded(palette["danger"], palette)
            self.create_line(x, self.head, x, bottom, fill=colour, width=self.px(2), tags="today")
        self._draw_arrows(rows, names, right, palette)
        for index in rows:
            self._draw_bar(index, names, right, palette)
        self._draw_ghost(palette)
        self._draw_names(rows, names, surface, line, palette)
        self._draw_heading(names, width, palette)
        self._draw_frame(width, height, palette)
        self._place_bars(width, height, palette)

    def _rect(self, left: float, top: float, right: float, bottom: float, fill: str, tags: str = "") -> None:
        if right > left and bottom > top:
            self.create_rectangle(round(left), round(top), round(right), round(bottom), fill=fill, width=0, tags=tags)

    def _draw_weekends(self, right: int, bottom: int, palette: dict[str, str]) -> None:
        shade = palette["surface_alt"] if self.classic else look.blend(self, palette["surface"], palette["window"], 0.8)
        if not self.enabled:
            shade = look.blend(self, palette["surface_alt"], palette["border"], 0.2)
        for ordinal in range(math.floor(self.first()), min(LAST_DAY, math.ceil(self.first() + self.view_days())) + 1):
            if (ordinal - 1) % 7 not in self.chart.work_days:
                self._rect(max(self.names, self.x_of(ordinal)), self.head, min(right, self.x_of(ordinal + 1)), bottom, shade, "weekend")

    def _draw_marked_rows(self, rows: range, width: int, palette: dict[str, str], names: int) -> None:
        """The fill under the chosen row and, in the modern style, under the row of the pointer. Where a chosen row is
        filled with a strong colour (a classic style, high contrast) only the name is, so that the bar and the links stay
        as readable as the others."""
        current = self.chart.current
        for index in rows:
            top = self.row_top(index)
            if self.chart._data.rows[index][0] == current:
                if self.enabled:
                    fill = look.chosen(self, palette, self._focused)[0]
                    if not look.solid(self):
                        self._rect(names, top, width, top + self.row, fill, "chosen")
            elif index == self.hot and self.enabled and not self.classic:
                self._rect(names, top, width, top + self.row, look.lit(self, palette), "hover")

    def _draw_grid(self, right: int, bottom: int, line: str) -> None:
        first, last = math.floor(self.first()), min(LAST_DAY, math.ceil(self.first() + self.view_days()))
        for start, _stop in _periods(self.chart.zoom, first, last, self.chart.first_weekday):
            x = self.x_of(start)
            if self.names < x < right:
                self._rect(x, self.head, x + 1, bottom, line, "grid")

    def _draw_names(self, rows: range, names: int, surface: str, line: str, palette: dict[str, str]) -> None:
        self._rect(0, self.head, names, self.size()[1], surface)
        data, current = self.chart._data, self.chart.current
        for index in rows:
            key, depth = data.rows[index]
            top, middle = self.row_top(index), self.row_top(index) + self.row // 2
            ink = self.ink(palette)
            if key == current and self.enabled:
                fill, ink = look.chosen(self, palette, self._focused)
                self._rect(0, top, names, top + self.row, fill, "chosen")
            elif index == self.hot and self.enabled and not self.classic:
                self._rect(0, top, names, top + self.row, look.lit(self, palette), "hover")
            self._rect(0, top + self.row - 1, names, top + self.row, line)
            left = self.indent(depth)
            if key in data.groups:
                self.chevron(left + self.px(8), middle, ink, "right" if key in self.chart._folded else "down")
            font = self.font(weight="bold" if key in data.groups else "normal")
            shown = ctl.fit_text(font, self.chart._tasks[key].name, names - left - self.px(26))
            self.create_text(left + self.px(20), middle, text=shown, font=font, fill=ink, anchor="w", tags="name")

    def _draw_bar(self, index: int, names: int, right: int, palette: dict[str, str]) -> None:
        data, chart = self.chart._data, self.chart
        key = data.rows[index][0]
        task = chart._tasks[key]
        left, top, far, bottom = self.bar_box(index)
        if far < names or left > right:
            return
        held = self.grab is not None and self.grab.id == key
        tag = f"row{index}"
        # a very long bar is cut just outside the view: a picture of its full length would be slow, or too wide for Tk
        cut_left, cut_far = max(left, names - self.px(12)), min(far, right + self.px(12))
        if key in data.groups:
            self._draw_summary(left, top, far, cut_left, cut_far, data.progress[key], palette)
        elif task.milestone:
            size = far - left
            fill = self.ink(palette) if self.classic else self.faded(palette["accent"], palette)
            points = [(size / 2, 0), (size, size / 2), (size / 2, size), (0, size / 2)]
            self.stamp(paint.polygon(self, size, size, points, fill=fill), left, top, tags=f"diamond {tag}")
        elif self.classic:
            self.round_rect(cut_left, top, cut_far, bottom, 4, fill=palette["window"], tags=f"bar {tag}", relief="pressed" if held else "raised")
            inset = 3 * paint.unit_of(self)
            done = left + round((far - left) * task.progress)
            colour = look.style_colour(self, "bar", palette["accent"]) if self.enabled else palette["text_disabled"]
            self._rect(max(left + inset, cut_left), top + inset, min(done, far - inset, cut_far), bottom - inset, colour, "progress")
        else:
            base = look.blend(self, palette["surface"], palette["accent"], 0.45 if held else 0.3) if self.enabled else palette["border"]
            edge = palette["accent" if self.enabled else "text_disabled"] if look.solid(self) else ""  # high contrast: the pale part needs a line
            self.round_rect(cut_left, top, cut_far, bottom, self.px(4), fill=base, outline=edge, tags=f"bar {tag}")
            done = left + round((far - left) * task.progress)
            if min(done, cut_far) - cut_left >= 1:
                colour = palette["accent"] if self.enabled else palette["text_disabled"]
                corners = "all" if done >= far else "left"
                image = paint.box(self, min(done, cut_far) - cut_left, bottom - top, self.px(4), colour, corners=corners)
                self.stamp(image, cut_left, top, tags=f"progressfill {tag}")
        if key == chart.current:
            gap = self.px(3)
            self.ring(cut_left - gap, top - gap, cut_far + gap, bottom + gap, palette, self.px(6))

    def _draw_summary(self, left: int, top: int, far: int, cut_left: int, cut_far: int, progress: float, palette: dict[str, str]) -> None:
        base = self.ink(palette, "text_muted")
        thick, cap = top + self.px(8), self.px(6)
        self._rect(cut_left, top + self.px(2), cut_far, thick, base, "summary")
        self._rect(cut_left, top + self.px(2), min(cut_far, left + round((far - left) * progress)), thick, self.ink(palette), "summary")
        for x, points in ((left, [(0, 0), (cap, 0), (0, cap)]), (far - cap, [(0, 0), (cap, 0), (cap, cap)])):
            if cut_left <= x + cap and x <= cut_far:
                self.stamp(paint.polygon(self, cap, cap, points, fill=base), x, thick, tags="summary")

    def _draw_arrows(self, rows: range, names: int, right: int, palette: dict[str, str]) -> None:
        data, tasks = self.chart._data, self.chart._tasks
        gap, head = self.px(8), self.px(8)
        for first, second, before, after in data.links:
            if max(first, second) < rows.start or min(first, second) >= rows.stop:
                continue
            start_x, start_y = self.bar_box(first)[2], self.row_top(first) + self.row // 2
            end_x, end_y = self.bar_box(second)[0], self.row_top(second) + self.row // 2
            if max(start_x + gap, end_x) < names or min(start_x, end_x - gap) > right:
                continue
            early, later = data.spans[before][1], data.spans[after][0]
            # a task may start on the day of a milestone, and a milestone may stand on the last day of a task
            late = later < early or (later == early and not (tasks[before].milestone or tasks[after].milestone))
            colour = self.faded(palette["danger"] if late else palette["text_muted"], palette)
            if end_x >= start_x + 2 * gap:
                points = [(start_x, start_y), (start_x + gap, start_y), (start_x + gap, end_y), (end_x, end_y)]
            else:  # back to the left: between the rows
                between = start_y + (self.row // 2 if end_y > start_y else -(self.row // 2))
                points = [(start_x, start_y), (start_x + gap, start_y), (start_x + gap, between), (end_x - gap, between), (end_x - gap, end_y), (end_x, end_y)]
            low, high = names - 4 * gap, right + 4 * gap  # X11 wraps far coordinates round
            flat = [value for x, y in points for value in (max(low, min(high, x)), y)]
            self.create_line(*flat, fill=colour, width=1, tags="arrow")
            if names <= end_x <= right:
                image = paint.polygon(self, head, head, [(0, 0), (head, head / 2), (0, head)], fill=colour)
                self.stamp(image, end_x - head, end_y - head / 2, tags="arrowhead")

    def _draw_ghost(self, palette: dict[str, str]) -> None:
        grab = self.grab
        if grab is None or grab.dates is None:
            return
        index = self.chart._data.row_of[grab.id]
        start, end = grab.dates
        _left, top, _right, bottom = self.bar_box(index)
        left, far = self.x_of(start.toordinal()), self.x_of(end.toordinal() + 1)
        if self.chart._tasks[grab.id].milestone:
            left = self.x_of(start.toordinal() + 0.5) - (bottom - top) // 2
            far = left + bottom - top
        line = palette["text"] if self.classic else palette["accent"]
        cut_left, cut_far = max(left, self.names - self.px(12)), min(far, self.right() + self.px(12))
        self.create_rectangle(cut_left, top, max(cut_left + 1, cut_far), bottom, outline=line, width=self.px(2), tags="ghost")
        words = f"{start.day} {calendar.month_abbr[start.month]}"
        if end != start:
            words += f" \u2013 {end.day} {calendar.month_abbr[end.month]}"
        self.create_text(cut_far + self.px(6), (top + bottom) // 2, text=words, font=self.font(0.9), fill=palette["text"], anchor="w", tags="ghost")

    def _draw_heading(self, names: int, width: int, palette: dict[str, str]) -> None:
        line, head, edge = self.line, self.head, palette["border"]
        if self.classic:  # column headings are raised, as in a list
            for left, right in ((0, names), (names, width)):
                self.round_rect(left, 0, right, head, 0, fill=palette["window"], tags="head", relief="raised")
        else:
            self._rect(0, 0, width, head, palette["surface"] if self.enabled else palette["surface_alt"], "head")
        font, small = self.font(weight="bold"), self.font(0.9)
        first, last = math.floor(self.first()), min(LAST_DAY, math.ceil(self.first() + self.view_days()))
        zoom = self.chart.zoom
        for unit, top, tag, used, ink in ((UPPER[zoom], 0, "upper", font, self.ink(palette)), (zoom, line, "lower", small, self.ink(palette, "text_muted"))):
            for start, stop in _periods(unit, first, last, self.chart.first_weekday):
                left, right = self.x_of(start), self.x_of(stop)
                low, high = max(left, names), min(right, width)
                if high <= low:
                    continue
                if left > names:
                    self._rect(left, top + self.px(3), left + 1, top + line - self.px(3), edge, "head")
                day = _day(start)
                if unit == "day":
                    words = str(day.day)
                elif unit == "week":
                    words = f"W{_day(start + 3).isocalendar().week}"
                elif unit == "month":
                    words = calendar.month_abbr[day.month] if tag == "lower" else f"{calendar.month_name[day.month]} {day.year}"
                else:
                    words = str(day.year)
                if tag == "upper":  # it stays at the left edge while its month goes on
                    shown, x, anchor = ctl.fit_text(used, words, high - low - self.px(8)), low + self.px(6), "w"
                else:
                    shown, x, anchor = ctl.fit_text(used, words, high - low), (low + high) // 2, "center"
                if shown:
                    self.create_text(x, top + line // 2, text=shown, font=used, fill=ink, anchor=anchor, tags=tag)
        heading = ctl.fit_text(font, self.chart.heading, names - self.px(16))
        self.create_text(self.px(10), head // 2, text=heading, font=font, fill=self.ink(palette), anchor="w", tags="head")
        self._rect(names, line, width, line + 1, edge, "head")
        self._rect(0, head - 1, width, head, edge, "head")

    def _draw_frame(self, width: int, height: int, palette: dict[str, str]) -> None:
        names = self.names
        if self.classic:
            self.round_rect(names - self.px(2), 0, names + self.px(2), height, 0, fill=palette["window"], tags="divider", relief="raised")
            unit = paint.unit_of(self)
            for ring, tones in enumerate(paint.shape_of(self).sunken):  # the whole chart lies in
                near, far = ("#{:02x}{:02x}{:02x}".format(*tone) if tone else "" for tone in tones)
                inset, end = ring * unit, (ring + 1) * unit
                for colour, box in ((far, (inset, height - end, width - inset, height - inset)), (far, (width - end, inset, width - inset, height - inset)),
                                    (near, (inset, inset, width - end, end)), (near, (inset, inset, end, height - end))):
                    if colour:
                        self._rect(*box, colour, "frame")
            return
        self._rect(names, 0, names + 1, height, palette["border"], "divider")
        self.create_rectangle(0, 0, width - 1, height - 1, outline=palette["border"], width=1, tags="frame")

    def _place_bars(self, width: int, height: int, palette: dict[str, str]) -> None:
        wanted = (paint.shape_of(self).name, palette["surface"])
        if self._bar_look != wanted:
            self._bar_look = wanted
            for bar in (self.vbar, self.hbar):
                fieldbox.paint_bar(bar, wanted[1])
        size, names, right = self.bar_size, self.names, self.right()
        edge = 2 * paint.unit_of(self) if self.classic else 1
        self.hbar.set(*self.xview())
        self.hbar.place(in_=self, x=names + edge, y=height - size - edge, width=max(1, right - names - 2 * edge), height=size)
        self.hbar.lift()
        if right < width:
            self.vbar.set(*self.yview())
            self.vbar.place(in_=self, x=width - size - edge, y=self.head, width=size, height=max(1, height - self.head - size - edge))
            self.vbar.lift()
        else:
            self.vbar.place_forget()

    # -- life

    def _tick(self) -> None:
        self._job_tick = look.later(self, self._tick, TICK_MS)
        if today() != self._today:
            self._today = today()
            self.invalidate()

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self.cancel()
            tk.Canvas.configure(self, cursor="")

    def _forget(self, event: tk.Event) -> None:
        if event.widget is self:
            look.cancel_later(self, self._job_tick)
        super()._forget(event)


def _shifted(start: datetime.date, end: datetime.date, part: str, days: int) -> tuple[datetime.date, datetime.date]:
    """``start`` and ``end`` after ``part`` (``move``, ``start`` or ``end``) goes ``days`` on; a task keeps at least one day."""
    first, last = start.toordinal(), end.toordinal()
    if part == "move":
        days = max(FIRST_DAY - first, min(LAST_DAY - last, days))
        return _day(first + days), _day(last + days)
    if part == "start":
        return _day(min(last, first + days)), end
    return start, _day(max(first, last + days))


# -- the widget ----------------------------------------------------------------------------------------


class Gantt(look.StateOption, tk.Frame):
    """A chart of tasks over time. See the module text."""

    STATES = ("normal", "readonly", "disabled")

    def __init__(self, master: tk.Misc, tasks: Iterable[Task] = (), zoom: str = "day", date: Any = None, first_weekday: int = 0,
                 work_days: Iterable[int] = (0, 1, 2, 3, 4), names_width: int | None = None, heading: str = "Task",
                 variable: tk.Variable | None = None, on_change: Callable[[Change], Any] | None = None,
                 on_select: Callable[[Task | None], Any] | None = None, on_open: Callable[[Task], Any] | None = None,
                 state: str = "normal", **options: Any) -> None:
        self._check_state(state)
        self._zoom = self._check_zoom(zoom)
        self.first_weekday = pickers._check_weekday(first_weekday)
        self.work_days = frozenset(ctl.whole(day, "work_days", 0, 6) for day in work_days)
        self._names = None if names_width is None else ctl.whole(names_width, "names_width", 1)
        self.heading = str(heading)
        if variable is not None and not isinstance(variable, tk.Variable):
            raise ValueError(f"variable must be a tk.Variable or None, not {variable!r}")
        for name, call in (("on_change", on_change), ("on_select", on_select), ("on_open", on_open)):
            press.handler(call, name)
        self.on_change, self.on_select, self.on_open = on_change, on_select, on_open
        start = self._date_of(date) if date is not None else None
        self._tasks = check_tasks(tasks)
        self._folded: set[Any] = set()
        self._rows: _Rows | None = None
        self._current: Any = None
        self.last_change: Change | None = None
        self.variable = variable
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=0, **options)
        self._init_state(state)
        self.board = _Board(self, "disabled" if state == "disabled" else "normal")
        self.board.pack(fill="both", expand=True)
        if start is not None:
            self.board.left = start.toordinal()
        if variable is not None:
            self._current = self._key_named(str(variable.get()))
            look.trace(self, variable, self._from_variable)
        look.follow(self, self._restyle)
        self._restyle()

    # -- checks

    @staticmethod
    def _check_zoom(zoom: Any) -> str:
        if zoom not in ZOOMS:
            raise ValueError(f"zoom must be one of {', '.join(ZOOMS)}, not {zoom!r}")
        return str(zoom)

    @staticmethod
    def _date_of(value: Any) -> datetime.date:
        day = pickers.as_date(value)
        if day is None:
            raise ValueError(f"date must be a date or text like 2030-12-31, not {value!r}")
        return day

    def _known(self, key: Any) -> Task:
        try:
            return self._tasks[key]
        except (KeyError, TypeError):
            raise ValueError(f"unknown task id {key!r}") from None

    # -- tasks

    @property
    def tasks(self) -> list[Task]:
        return list(self._tasks.values())

    def get(self, key: Any) -> Task:
        """The task with this id; ValueError when there is none."""
        return self._known(key)

    def set_tasks(self, tasks: Iterable[Task]) -> None:
        """Show these tasks in place of the present ones. Nothing changes when one of them is refused."""
        self._commit(check_tasks(tasks))

    def add(self, task: Task) -> None:
        self._commit(check_tasks([*self._tasks.values(), task]))

    def replace(self, task: Task) -> None:
        """Put ``task`` in the place of the task with its id."""
        if not isinstance(task, Task):
            raise ValueError(f"task must be a Task, not {task!r}")
        self._known(task.id)
        self._commit(check_tasks({**self._tasks, task.id: task}.values()))

    def remove(self, key: Any) -> None:
        """Take a task out, with the tasks in it; others no longer depend on what went."""
        self._known(key)
        gone, found = {key}, True
        while found:
            found = {task.id for task in self._tasks.values() if task.parent in gone and task.id not in gone}
            gone |= found
        self._commit(check_tasks(dataclasses.replace(task, depends=tuple(other for other in task.depends if other not in gone))
                                 for task in self._tasks.values() if task.id not in gone))

    def _commit(self, tasks: dict[Any, Task]) -> None:
        self.board.cancel()
        self._tasks = tasks
        self._folded &= {task.parent for task in tasks.values()}
        self._changed_rows()
        if self._current is not None:
            if self._current not in tasks:
                self._select(None)
            elif self._current not in self._data.row_of:
                self._unfold(self._current)
        if self._current is None and self.variable is not None and str(self.variable.get()):
            self._from_variable()  # it may name a task that has only now arrived

    @property
    def _data(self) -> _Rows:
        if self._rows is None:
            self._rows = _Rows(self._tasks, self._folded)
        return self._rows

    def _changed_rows(self) -> None:
        self._rows = None
        self.board.hot = None
        self.board.invalidate()

    def span(self, key: Any) -> tuple[datetime.date, datetime.date]:
        """First and last day of a task; of a group, of all that is in it."""
        self._known(key)
        return self._data.spans[key]

    def progress(self, key: Any) -> float:
        """From 0 to 1; of a group, the progress of its tasks weighted by their days."""
        self._known(key)
        return self._data.progress[key]

    def _movable(self, key: Any) -> bool:
        return self.state == "normal" and self._tasks[key].editable and key not in self._data.groups

    def _apply(self, key: Any, dates: tuple[datetime.date, datetime.date], kind: str) -> None:
        """A change by the user: ask ``on_change``, store it and tell."""
        task = self._tasks[key]
        assert task.end is not None
        if dates == (task.start, task.end):
            return
        change = Change(key, kind, task.start, task.end, *dates)
        if self.on_change is not None and self.on_change(change) is False:
            return
        if not look.alive(self) or self._tasks.get(key) is not task:  # the callback changed the task itself
            return
        self._tasks[key] = dataclasses.replace(task, start=dates[0], end=dates[1])
        self._changed_rows()
        self.last_change = change
        self.event_generate("<<TaskChanged>>")

    # -- folding

    def visible_ids(self) -> list[Any]:
        """The ids of the rows from top to bottom, without what is folded away."""
        return [key for key, _depth in self._data.rows]

    def is_collapsed(self, key: Any) -> bool:
        self._known(key)
        return key in self._folded

    def collapse(self, key: Any) -> None:
        """Fold a group; nothing happens for a task that is not one."""
        self._known(key)
        if key not in self._data.groups or key in self._folded:
            return
        self.board.cancel()
        self._folded.add(key)
        self._changed_rows()
        if self._current is not None and self._current not in self._data.row_of:
            self._select(key)

    def expand(self, key: Any) -> None:
        self._known(key)
        if key in self._folded:
            self.board.cancel()
            self._folded.discard(key)
            self._changed_rows()

    def toggle(self, key: Any) -> None:
        if self.is_collapsed(key):
            self.expand(key)
        else:
            self.collapse(key)

    def _unfold(self, key: Any) -> None:
        parent = self._tasks[key].parent
        while parent is not None:
            if parent in self._folded:
                self._folded.discard(parent)
                self._changed_rows()
            parent = self._tasks[parent].parent

    # -- the chosen task

    @property
    def current(self) -> Any:
        """The id of the chosen task, or None. Setting it unfolds what hides the task and scrolls to it."""
        return self._current

    @current.setter
    def current(self, key: Any) -> None:
        if key is not None:
            self.see(key)
        self._select(key)

    def _select(self, key: Any, write: bool = True) -> None:
        if key == self._current:
            return
        self._current = key
        self.board.invalidate()
        if write and self.variable is not None:
            self.variable.set("" if key is None else str(key))
        if self._current != key:  # a trace of the program chose another one
            return
        if self.on_select is not None:
            self.on_select(None if key is None else self._tasks[key])
        if look.alive(self):
            self.event_generate("<<TaskSelected>>")

    def _key_named(self, text: str) -> Any:
        return next((key for key in self._tasks if str(key) == text), None)

    def _from_variable(self) -> None:
        assert self.variable is not None
        text = str(self.variable.get())
        if self._current is not None and str(self._current) == text:
            return
        key = self._key_named(text)
        if key is not None:
            self.see(key)
        self._select(key, write=False)

    # -- what is on show

    @property
    def zoom(self) -> str:
        """``day``, ``week`` or ``month``: the units of the heading and the width of a day."""
        return self._zoom

    @zoom.setter
    def zoom(self, zoom: str) -> None:
        self._check_zoom(zoom)
        self.board.fit_pending = False  # the latest wish counts, also when it is the present zoom
        if zoom != self._zoom:
            self.board.cancel()
            self.board.left = self.board.first()  # the same day stays at the left edge
            self._zoom = zoom
            self.board.invalidate()

    def _zoom_by(self, step: int) -> None:
        self.zoom = ZOOMS[max(0, min(len(ZOOMS) - 1, ZOOMS.index(self._zoom) + step))]

    @property
    def day_width(self) -> int:
        """Screen pixels of one day."""
        return self.board.day_width

    @property
    def names_width(self) -> int:
        """Screen pixels of the column of names."""
        return self.board.names

    @names_width.setter
    def names_width(self, width: int) -> None:
        self._names = ctl.whole(width, "names_width", 1)
        self.board.invalidate()

    @property
    def first_day(self) -> datetime.date:
        """The day at the left edge of the time area."""
        return _day(math.floor(self.board.first()))

    def go_to(self, date: Any) -> None:
        """Scroll so that ``date`` (a date or text like 2030-12-31) is at the left edge."""
        self.board.scroll_to_day(self._date_of(date).toordinal())

    def zoom_to_fit(self) -> None:
        """Choose the most detailed zoom at which every task is on show, folded ones included, and scroll to the
        first. When even ``month`` cannot show them all, the start is shown. Without tasks nothing changes. Asked for
        before the chart is shown, it is done again with the size the chart then has."""
        self.board.cancel()
        self.board.fit_all()
        self.board.fit_pending = bool(self._tasks) and not self.board.winfo_ismapped()
        self.board.invalidate()

    def pan(self, days: int) -> bool:
        """Scroll the time axis by whole days, later for a positive number. It stops where the scroll bar ends; False
        when nothing moved."""
        days = max(-LAST_DAY, min(LAST_DAY, ctl.whole(days, "days")))
        self.board.fit_pending = False
        return self.board.scroll_days(days)

    def see(self, key: Any) -> None:
        """Unfold and scroll as little as needed to show a task."""
        self._known(key)
        self._unfold(key)
        self.board.reveal_row(self._data.row_of[key])
        self.board.reveal_days(*self._data.spans[key])

    def name_area(self, key: Any) -> tuple[int, int, int, int] | None:
        """Left, top, right, bottom of a task's name on ``board``; None when its row is not on show."""
        self._known(key)
        index = self._data.row_of.get(key)
        if index is None or not self.board.on_show(index):
            return None
        top = self.board.row_top(index)
        return 0, top, self.board.names, top + self.board.row

    def bar_area(self, key: Any) -> tuple[int, int, int, int] | None:
        """Left, top, right, bottom of a task's bar on ``board``, which may lie outside the view sideways; None when its
        row is not on show."""
        self._known(key)
        index = self._data.row_of.get(key)
        return None if index is None or not self.board.on_show(index) else self.board.bar_box(index)

    # -- appearance

    def _restyle(self) -> None:
        tk.Frame.configure(self, background=look.behind(self))
        self.board.invalidate()

    def _apply_enabled(self) -> None:
        self.board.cancel()
        self.board.set_enabled(self.enabled)
        self.board.invalidate()


__all__ = ["Change", "Gantt", "Task", "ZOOMS", "check_tasks", "date_to_x", "find_cycle", "summary_span", "today", "x_to_date"]
