"""Agenda: a calendar with events, seen by day, work week, week, month or as a list. Standard library only.

    agenda = Agenda(parent, view="week", first_weekday=0)
    agenda.pack(fill="both", expand=True)
    agenda.add(Event(1, "Stand-up", datetime(2026, 12, 22, 9), datetime(2026, 12, 22, 9, 30), colour="success"))
    agenda.add(Event(2, "Trade fair", date(2026, 12, 22), date(2026, 12, 24), all_day=True))    # three whole days
    agenda.on_create = lambda start, end: agenda.add(Event(new_id(), "New", start, end))
    agenda.on_move = lambda event, start, end: start >= datetime.now()                         # False refuses

Mouse: drag over free time to choose a range (``on_create(start, end)``), drag an event to move it, drag its edges to
change its length, double click to open an event (``on_open(event)``) or to create one. Escape cancels a drag. A range
of whole days, chosen in the month or in the all-day row, goes from midnight to midnight.

Keys: the arrows move the cursor and Shift extends the range (Up from midnight goes to the all-day row). Tab goes through
the events. Enter opens the selected event or creates one in the range. Delete calls ``on_delete(event)``, which removes
the event with ``remove`` when that is wanted. Alt and the arrows move the selected event, Alt+Shift and the arrows move
its end. Page Up and Page Down change the period, Home and End go to the start and the end of the day (or week), T goes to
today.

An event with a ``repeat`` rule (a ``recurrence.Rule`` or RFC 5545 text such as ``FREQ=WEEKLY``) shows each of its
occurrences. When the user moves, resizes or deletes one, ``on_scope(event, action)`` says whether that means ``this``
one, this and the ``following`` ones or ``all`` of them (without it: ``this``); ``on_series`` then hears what was stored.

The views ``resources`` and ``resources_week``, which ``views`` must name, put the ``resources`` (people or rooms) side by
side for a day or for each day of a week. An event names its column with ``resource``. Dragging it to another column, or
Alt and Left or Right, gives it to that resource: ``on_move`` is called and ``target_resource`` says which.

``source`` takes the place of ``events`` for a large store: ``source(start, end)`` returns the events of the range on
show and is called again for every other range, and by ``refresh()``.

Times are either all without a timezone or all with one. Events with one are shown in ``tz`` (a ``tzinfo`` or a name such
as "Europe/Berlin"), or in the zone of the computer when ``tz`` is not given. All-day events name days, not moments, so
they fit in with both. Day and month names come from ``calendar`` and follow ``locale.setlocale``; the other words are in
``TEXTS`` and are replaced with ``texts``.
"""

from __future__ import annotations

import calendar
import dataclasses
import datetime
import heapq
import math
import time
import tkinter as tk
import zoneinfo
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from tkinter import ttk
from typing import Any

from . import agenda_series as series
from . import buttons as buttons
from . import ctl as ctl
from . import fieldbox as fieldbox
from . import icons as icons
from . import look as look
from . import navigation as navigation
from . import overlay as overlay
from . import paint as paint
from . import pickers as pickers
from . import press as press
from . import theme as theme_api
from . import tooltip as tooltips
from .agenda_series import SCOPES, Occurrence
from .recurrence import Rule

VIEWS = ("day", "work_week", "week", "month", "agenda")
RESOURCE_VIEWS = ("resources", "resources_week")  # offered when ``views`` names them
_KEEP: Any = object()  # the resource stays as it is
TEXTS = {
    "today": "Today", "day": "Day", "work_week": "Work week", "week": "Week", "month": "Month", "agenda": "List",
    "previous": "Previous", "next": "Next", "all_day": "All day", "more": "{count} more", "untitled": "(No title)", "none": "No events", "repeats": "Repeats",
    "resources": "Resources", "resources_week": "Resource week", "unassigned": "Unassigned",
}
ROLES = ("accent", "success", "warning", "danger")  # event colours that follow the theme
ONE_DAY = datetime.timedelta(days=1)
DAY_MINUTES = 1440
UTC = datetime.UTC
CREEP_MS = 40  # between two steps of scrolling while a drag is at the edge
SLOWEST_CREEP_MS = 1000  # the same on a display that takes long to draw
LONGEST = 300  # letters of a title that are looked at: measuring more is slow and no line holds them
FAR = 1 << 30

Moment = datetime.datetime
Stop = tuple[str, Any]  # what Tab goes to: ("event", id) or ("more", day)


# -- times ------------------------------------------------------------------------------------------


def present(tz: datetime.tzinfo | None = None) -> Moment:
    """The time now on the clock of ``tz`` (default: of the computer), without a timezone."""
    return datetime.datetime.now(tz).replace(tzinfo=None)


def is_aware(moment: Moment) -> bool:
    return moment.utcoffset() is not None


def _instant(moment: Moment) -> Moment:
    """A value that orders and subtracts correctly: Python compares two times of one zone by the clock on the wall, which
    is wrong in the hour that a change to winter time repeats."""
    if not is_aware(moment):
        return moment
    try:
        return moment.astimezone(UTC)
    except OverflowError:  # within a day of year 1 or 9999
        return moment.replace(tzinfo=UTC)


def _midnight(day: datetime.date) -> Moment:
    return datetime.datetime.combine(day, datetime.time.min)


def _after(day: datetime.date) -> Moment:
    """The end of ``day``: the next midnight, or the last moment there is."""
    return datetime.datetime.max if day == datetime.date.max else _midnight(day + ONE_DAY)


def _days(first: int, count: int) -> list[datetime.date | None]:
    """``count`` days from an ordinal number, with None for days before year 1 and after 9999. ``pickers.month_grid``
    fails or repeats the last day there."""
    last = datetime.date.max.toordinal()
    return [datetime.date.fromordinal(number) if 1 <= number <= last else None for number in range(first, first + count)]


@dataclass(frozen=True)
class Resource:
    """A person, a room or a thing that has a column of its own in the views by resource. ``colour`` as for an event."""

    id: Any
    name: str = ""
    colour: str = ""

    def __post_init__(self) -> None:
        try:
            hash(self.id)
        except TypeError:
            raise ValueError(f"id must be a value that can be a dictionary key, not {self.id!r}") from None
        if self.id is None:
            raise ValueError("id must not be None")
        object.__setattr__(self, "name", str(self.id) if self.name in (None, "") else str(self.name))
        object.__setattr__(self, "colour", "" if self.colour is None else str(self.colour))


@dataclass(frozen=True)
class Event:
    """One event. It does not change: ``Agenda.update`` puts another one in its place.

    ``start`` and ``end`` are datetimes. An all-day event also takes dates, and then ``end`` is its last day. It is kept
    as the midnight before its first day and the midnight after its last one. ``colour`` is a colour, or ``accent``,
    ``success``, ``warning`` or ``danger``, which follow the theme. ``data`` is for the program. An event with
    ``editable=False`` can be opened but not moved or deleted. ``repeat`` makes it the first of a series: a
    ``recurrence.Rule`` or its RFC 5545 text. ``resource`` is the id of its ``Resource``."""

    id: Any
    title: str
    start: Moment
    end: Moment
    all_day: bool = False
    colour: str = ""
    location: str = ""
    data: Any = dataclasses.field(default=None, compare=False)
    editable: bool = True
    repeat: Rule | None = None
    resource: Any = None

    def __post_init__(self) -> None:
        def put(name: str, value: Any) -> None:
            object.__setattr__(self, name, value)

        try:
            hash(self.id)
        except TypeError:
            raise ValueError(f"id must be a value that can be a dictionary key, not {self.id!r}") from None
        if self.id is None:
            raise ValueError("id must not be None")
        try:
            hash(self.resource)
        except TypeError:
            raise ValueError(f"resource must be the id of a resource or None, not {self.resource!r}") from None
        for name in ("title", "colour", "location"):
            value = getattr(self, name)
            put(name, "" if value is None else str(value))
        put("all_day", bool(self.all_day))
        put("editable", bool(self.editable))
        for name in ("start", "end"):
            value = getattr(self, name)
            if not isinstance(value, datetime.datetime) and not (self.all_day and isinstance(value, datetime.date)):
                raise ValueError(f"{name} must be a datetime{' or a date' if self.all_day else ''}, not {value!r}")
        if self.all_day:
            self._whole_days(put)
            self._check_repeat(put)
            return
        if is_aware(self.start) != is_aware(self.end):
            raise ValueError(f"start and end must both have a timezone or both have none, not {self.start!r} and {self.end!r}")
        if _instant(self.end) < _instant(self.start):
            raise ValueError(f"end must not be before start: {self.end!r} is before {self.start!r}")
        self._check_repeat(put)

    def _check_repeat(self, put: Callable[[str, Any], None]) -> None:
        if isinstance(self.repeat, str):
            put("repeat", Rule.parse(self.repeat) if self.repeat.strip() else None)
        if self.repeat is not None:
            if not isinstance(self.repeat, Rule):
                raise ValueError(f"repeat must be a recurrence.Rule, its text or None, not {self.repeat!r}")
            self.repeat.check(series.first_start(self))

    def _whole_days(self, put: Callable[[str, Any], None]) -> None:
        zones = [value.tzinfo for value in (self.start, self.end) if isinstance(value, datetime.datetime) and value.tzinfo is not None]
        first = self.start.date() if isinstance(self.start, datetime.datetime) else self.start
        if isinstance(self.end, datetime.datetime):
            last = self.end.date()
            if self.end.time() == datetime.time.min and last > first:
                last -= ONE_DAY
        else:
            last = self.end
        if last < first:
            raise ValueError(f"end must not be before start: {self.end!r} is before {self.start!r}")
        zone = zones[0] if zones else None
        put("start", _midnight(first).replace(tzinfo=zone))
        put("end", _after(last).replace(tzinfo=zone))


class _Item:
    """An event as it is on the wall clock of the agenda. ``finish`` is what the clock says at the end; ``end`` is where it
    is drawn to, which is later when the clock went back during the event."""

    __slots__ = ("event", "start", "end", "finish", "first", "last", "wide")

    def __init__(self, event: Event, clock: _Clock) -> None:
        self.event = event
        if event.all_day:
            self.start, self.finish = event.start.replace(tzinfo=None), event.end.replace(tzinfo=None)
            self.end = self.finish
        else:
            self.start, self.finish = clock.wall(event.start), clock.wall(event.end)
            self.end = self.finish
            if self.end <= self.start:
                try:
                    self.end = self.start.replace(fold=0) + (_instant(event.end) - _instant(event.start))
                except OverflowError:
                    self.end = datetime.datetime.max
        self.first = self.start.toordinal()
        self.last = self.end.toordinal()
        if self.end > self.start and self.end.time() == datetime.time.min:
            self.last -= 1  # it ends with the day before
        self.wide = event.all_day or self.end - self.start >= ONE_DAY


class _Clock:
    """Turns the times of events into the time on the wall and back."""

    def __init__(self, tz: datetime.tzinfo | None) -> None:
        self.tz = tz
        self.aware = tz is not None

    def wall(self, moment: Moment) -> Moment:
        if not is_aware(moment):
            return moment
        try:
            return moment.astimezone(self.tz).replace(tzinfo=None)
        except (OverflowError, ValueError, OSError):  # at the ends of the calendar, or before the computer knows a zone
            return moment.replace(tzinfo=None)

    def moment(self, wall: Moment) -> Moment:
        """The moment at which the clock shows ``wall``; an hour that is left out in spring becomes the one after it."""
        if not self.aware:
            return wall.replace(fold=0)
        try:
            if self.tz is None:
                return wall.astimezone()
            return wall.replace(tzinfo=self.tz).astimezone(UTC).astimezone(self.tz)
        except (OverflowError, ValueError, OSError):
            return wall.replace(tzinfo=self.tz or UTC)

    def now(self) -> Moment:
        return present(self.tz)


class _Store:
    """The events by id, and those of a range without looking at all of them."""

    def __init__(self, tz: datetime.tzinfo | None) -> None:
        self.clock = _Clock(tz)
        self.items: dict[Any, _Item] = {}
        self.version = 0
        self._timed = 0  # events that have a time of day: they settle whether times have a timezone
        self._order: list[_Item] | None = None
        self._starts: list[Moment] = []
        self._ends: list[Moment] = []
        self._single: list[_Item] = []  # those that do not repeat, in order
        self._series: list[_Item] = []
        self._made: dict[Occurrence, tuple[Event, _Item]] = {}  # occurrences by id, with the series each was made from

    def _check(self, event: Event, others: int, aware: bool) -> bool:
        """Whether times are aware once ``event`` is in; ValueError when it does not go with the ``others``."""
        if event.all_day:
            return aware
        mine = is_aware(event.start)
        if self.clock.tz is not None and not mine:
            raise ValueError(f"start of event {event.id!r} must have a timezone, because the agenda has the option tz: {event.start!r}")
        if others and mine != aware:
            raise ValueError(f"start of event {event.id!r} must {'' if aware else 'not '}have a timezone, like the other events: {event.start!r}")
        return mine

    def replace(self, events: Iterable[Event]) -> None:
        found: dict[Any, Event] = {}
        timed, aware = 0, self.clock.aware
        for event in events:
            if not isinstance(event, Event):
                raise ValueError(f"events must hold Event objects, not {event!r}")
            if event.id in found:
                raise ValueError(f"events must have different ids: {event.id!r} is there twice")
            aware = self._check(event, timed, aware)
            timed += not event.all_day
            found[event.id] = event
        self.clock.aware, self._timed = aware, timed
        self.items = {key: _Item(event, self.clock) for key, event in found.items()}
        self._made = {}
        self._dirty()

    def put(self, event: Event) -> None:
        old = self.items.get(event.id)
        others = self._timed - (old is not None and not old.event.all_day)
        self.clock.aware = self._check(event, others, self.clock.aware)
        self._timed = others + (not event.all_day)
        self.items[event.id] = _Item(event, self.clock)
        self._dirty()

    def remove(self, key: Any) -> Event:
        event = self.items.pop(key).event
        self._timed -= not event.all_day
        self._dirty()
        return event

    def _dirty(self) -> None:
        self.version += 1
        self._order = None

    def ordered(self) -> list[_Item]:
        if self._order is None:
            self._order = sorted(self.items.values(), key=self._place)
            self._single = [item for item in self._order if item.event.repeat is None]
            self._series = [item for item in self._order if item.event.repeat is not None]
            self._starts = [item.start for item in self._single]
            self._ends, latest = [], datetime.datetime.min
            for item in self._single:  # the latest end so far never falls, so it can be searched by halving
                latest = max(latest, item.end)
                self._ends.append(latest)
        return self._order

    def between(self, low: Moment, high: Moment) -> list[_Item]:
        """The events that have a part in ``low`` to ``high``, in order of their start."""
        self.ordered()
        first = min(bisect_right(self._ends, low), bisect_left(self._starts, low))
        last = len(self._single) if high == datetime.datetime.max else bisect_left(self._starts, high)
        found = [item for item in self._single[first:last] if item.end > low or item.start >= low]
        if not self._series:
            return found
        for whole in self._series:
            for event in series.occurrences(whole.event, low, high):
                if event.id not in self.items:
                    item = self._occurrence(whole.event, event.id, event)
                    if item.start < high and (item.end > low or item.start >= low):
                        found.append(item)
        return sorted(found, key=self._place)

    @staticmethod
    def _place(item: _Item) -> tuple[Moment, datetime.timedelta]:
        return item.start, item.start - item.end

    def _occurrence(self, whole: Event, key: Occurrence, event: Event) -> _Item:
        """The item of an occurrence; the same one as long as its series is the same."""
        made = self._made.get(key)
        if made is None or made[0] is not whole:
            if len(self._made) > 20000:
                self._made.clear()
            made = self._made[key] = whole, _Item(event, self.clock)
        return made[1]

    def item(self, key: Any) -> _Item | None:
        """The stored event or the occurrence with this id."""
        found = self.items.get(key)
        if found is not None or not isinstance(key, Occurrence):
            return found
        whole = self.items.get(key.series)
        if whole is None or whole.event.repeat is None:
            return None
        made = self._made.get(key)
        if made is not None and made[0] is whole.event:
            return made[1]
        if not series.includes(whole.event, key.start):
            return None
        event = series.instance(whole.event, key.start)
        return None if event is None else self._occurrence(whole.event, key, event)

    def series_of(self, key: Any) -> Event | None:
        """The series that the occurrence with this id belongs to; None for a stored event."""
        if key in self.items or self.item(key) is None:
            return None
        return self.items[key.series].event


# -- arranging --------------------------------------------------------------------------------------


def arrange(spans: Sequence[tuple[float, float]]) -> list[tuple[int, int, int, int]]:
    """Put ``(start, end)`` spans side by side where they overlap.

    For every span: its column, the number of columns of its group, how many columns it can stretch over to the right, and
    the number of its group. A group is a chain of spans that overlap, and it gets as few columns as it needs."""
    found: list[tuple[int, int, int, int]] = [(0, 1, 1, 0)] * len(spans)
    group: list[tuple[int, int]] = []  # a span and its column
    number = 0

    def finish(columns: int) -> None:
        starts: list[list[float]] = [[] for _ in range(columns)]
        ends: list[list[float]] = [[] for _ in range(columns)]
        for index, column in group:
            starts[column].append(spans[index][0])
            ends[column].append(spans[index][1])
        for index, column in group:
            start, end = spans[index]
            reach = 1
            while column + reach < columns:  # in one column only the last span that begins before the end can be in the way
                before = bisect_left(starts[column + reach], end) - 1
                if before >= 0 and ends[column + reach][before] > start:
                    break
                reach += 1
            found[index] = column, columns, reach, number

    busy: list[tuple[float, int]] = []
    free: list[int] = []
    columns, until = 0, -math.inf
    for index in sorted(range(len(spans)), key=lambda index: (spans[index][0], -spans[index][1])):
        start, end = spans[index]
        if start >= until and group:
            finish(columns)
            number += 1
            group, busy, free, columns = [], [], [], 0
        while busy and busy[0][0] <= start:
            heapq.heappush(free, heapq.heappop(busy)[1])
        if free:
            column = heapq.heappop(free)
        else:
            column, columns = columns, columns + 1
        heapq.heappush(busy, (end, column))
        group.append((index, column))
        until = max(until, end)
    if group:
        finish(columns)
    return found


def stack(items: Iterable[_Item], days: Sequence[int], lanes: int) -> tuple[list[tuple[_Item, int, int, int]], list[int]]:
    """Put events as bars over ``days`` (ordinal numbers, rising) in at most ``lanes`` lanes.

    Returns ``(item, lane, first column, last column)`` for each bar and how many events are left out on each day. A day
    that leaves some out keeps its last lane free for the line that says so."""
    spans = []
    for item in items:
        left, right = bisect_left(days, item.first), bisect_right(days, item.last) - 1
        if left <= right:
            spans.append((left, left - right, not item.wide, item.start, right, item))
    spans.sort(key=lambda span: span[:4])
    hidden = [0] * len(days)
    taken = [-1] * lanes
    bars: list[tuple[_Item, int, int, int]] = []
    for left, _length, _timed, _start, right, item in spans:
        lane = next((lane for lane, until in enumerate(taken) if until < left), -1)
        if lane < 0:
            for column in range(left, right + 1):
                hidden[column] += 1
        else:
            taken[lane] = right
            bars.append((item, lane, left, right))
    full = [count > 0 for count in hidden]
    shown = []
    for bar in bars:
        _item, lane, left, right = bar
        if lane == lanes - 1 and any(full[left:right + 1]):
            for column in range(left, right + 1):
                hidden[column] += 1
        else:
            shown.append(bar)
    return shown, hidden


@dataclass(slots=True)
class _Block:
    """Something that is drawn and can be pointed at: an ``event``, a ``more`` line or the ``day`` in a heading."""

    kind: str
    left: float
    top: float
    right: float
    bottom: float
    day: datetime.date
    item: _Item | None = None
    count: int = 0
    flat: str = ""  # the sides at which the event goes on: "l", "r", "t", "b"
    order: int = 0
    column: tuple[datetime.date, Any] | None = None  # the day and the resource, in the views by resource

    @property
    def stop(self) -> Stop:
        if self.item is not None:
            return "event", self.item.event.id
        return self.kind, self.column if self.kind == "more" and self.column is not None else self.day


class _Layer:
    """Blocks by height, so that finding those on show does not go through all of them."""

    STEP = 128

    def __init__(self) -> None:
        self.blocks: list[_Block] = []
        self._bands: dict[int, list[_Block]] = {}

    def add(self, block: _Block) -> None:
        block.order = len(self.blocks)
        self.blocks.append(block)
        for band in range(int(block.top // self.STEP), int(block.bottom // self.STEP) + 1):
            self._bands.setdefault(band, []).append(block)

    def near(self, top: float, bottom: float) -> list[_Block]:
        found = {block.order: block for band in range(int(top // self.STEP), int(bottom // self.STEP) + 1)
                 for block in self._bands.get(band, ()) if block.top < bottom and block.bottom > top}
        return [found[order] for order in sorted(found)]


@dataclass(frozen=True)
class _Spot:
    """A place in the calendar: a day, and the minute of it unless the ``whole`` day is meant."""

    day: datetime.date
    minute: float
    whole: bool
    resource: Any = None


# -- the views --------------------------------------------------------------------------------------


class _View:
    """What differs between the views: the days on show, where things are, and the drawing."""

    whole = False  # events move by days
    draggable = True

    def __init__(self, board: _Board) -> None:
        self.board, self.agenda = board, board.agenda

    def days(self, day: datetime.date) -> list[datetime.date | None]:
        raise NotImplementedError

    def step(self, day: datetime.date, by: int) -> datetime.date:
        """The date one period on (or back); OverflowError past the ends of the calendar."""
        raise NotImplementedError

    def title(self, day: datetime.date) -> str:
        raise NotImplementedError

    def holds(self, day: datetime.date, shown: datetime.date) -> bool:
        """Whether the cursor can be on ``day`` while the period of ``shown`` is on show."""
        return day in self.days(shown)

    def arrange(self, width: int, height: int) -> None:
        raise NotImplementedError

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        raise NotImplementedError

    def where(self, x: float, y: float, whole: bool | None = None) -> _Spot:
        raise NotImplementedError

    def draw_range(self, start: Moment, end: Moment, whole: bool, fill: str, outline: str) -> None:
        """Mark a range of time."""

    def draw_ghost(self, item: _Item, start: Moment, end: Moment, label: str, palette: dict[str, str]) -> None:
        """Show where a dragged event would go."""

    def covered(self, x: float) -> bool:
        """Whether a place lies under something that stays when the columns scroll sideways."""
        return False


class _Times(_View):
    """Days side by side with the hours from top to bottom."""

    def __init__(self, board: _Board, kind: str) -> None:
        super().__init__(board)
        self.kind = kind
        self.shown: list[datetime.date] = []
        self.edges: list[int] = [0]
        self.hour = 48.0
        self.gutter = self.bar_top = self.pitch = self.bar = 0

    def days(self, day: datetime.date) -> list[datetime.date | None]:
        if self.kind == "day":
            return [day]
        start = day.toordinal() - (day.weekday() - self.agenda.first_weekday) % 7
        week = [one for one in _days(start, 7) if one is not None]
        if self.kind == "work_week":  # the first or last week of the calendar may hold no working day
            return [one for one in week if one.weekday() in self.agenda.work_days] or [day]
        return list(week)

    def step(self, day: datetime.date, by: int) -> datetime.date:
        return day + datetime.timedelta(days=by * (1 if self.kind == "day" else 7))

    def title(self, day: datetime.date) -> str:
        days = [one for one in self.days(day) if one is not None]
        first, last = days[0], days[-1]
        if self.kind == "day":
            return long_date(day)
        month = calendar.month_name
        if first.year != last.year:
            return f"{first.day} {month[first.month]} {first.year} \u2013 {last.day} {month[last.month]} {last.year}"
        if first.month != last.month:
            return f"{first.day} {month[first.month]} \u2013 {last.day} {month[last.month]} {last.year}"
        return f"{first.day} \u2013 {last.day} {month[last.month]} {last.year}"

    # -- where things are

    def arrange(self, width: int, height: int) -> None:
        board, agenda = self.board, self.agenda
        small = board.small
        self.shown = [day for day in self.days(agenda.date) if day is not None]
        ordinals = [day.toordinal() for day in self.shown]
        items = agenda.visible_items()
        wide = [item for item in items if item.wide]
        heading = max(board.px(42), board.font(1.25).metrics("linespace") + board.px(12))
        self.bar = max(board.px(20), small.metrics("linespace") + board.px(4))
        self.pitch = self.bar + board.px(2)
        bars, hidden = stack(wide, ordinals, agenda.all_day_limit)
        lanes = max([1, *(lane + 1 for _item, lane, _left, _right in bars), *(agenda.all_day_limit for count in hidden if count)])
        self.bar_top = heading + board.px(3)
        board.head = min(self.bar_top + lanes * self.pitch + board.px(4), max(heading, height - board.px(48)))
        view = max(1, height - board.head)
        self.hour = max(agenda.hour_height(board), view / 24)
        board.content = round(self.hour * 24)
        right = width - (board.px(14) if board.content > view else 0)
        words = [agenda.clock_text(datetime.time(hour)) for hour in (0, 10, 12, 22)] + [agenda.texts["all_day"]]
        self.gutter = min(max(small.measure(word) for word in words) + board.px(18), max(board.px(12), right // 3), board.px(96))
        count = len(self.shown)
        self.edges = [round(self.gutter + (right - self.gutter) * index / count) for index in range(count + 1)]
        for index, day in enumerate(self.shown):
            board.fixed.add(_Block("day", self.edges[index], 0, self.edges[index + 1], heading, day))
        for item, lane, first, last in bars:
            top = self.bar_top + lane * self.pitch
            flat = ("l" if item.first < ordinals[first] else "") + ("r" if item.last > ordinals[last] else "")
            board.fixed.add(_Block("event", self.edges[first] + (0 if "l" in flat else board.px(2)), top, self.edges[last + 1] - (0 if "r" in flat else board.px(4)),
                                   top + self.bar, self.shown[first], item, flat=flat))
        for index, count in enumerate(hidden):
            if count:
                top = self.bar_top + (agenda.all_day_limit - 1) * self.pitch
                board.fixed.add(_Block("more", self.edges[index] + board.px(2), top, self.edges[index + 1] - board.px(4), top + self.bar, self.shown[index], count=count))
        by_day: dict[int, list[_Item]] = {}
        for item in items:
            if not item.wide:
                for ordinal in range(item.first, item.last + 1):
                    by_day.setdefault(ordinal, []).append(item)
        for index, ordinal in enumerate(ordinals):
            self._place_day(index, by_day.get(ordinal, []))

    def _place_day(self, index: int, items: list[_Item]) -> None:
        board, day = self.board, self.shown[index]
        midnight, least = _midnight(day), board.px(20) * 60 / self.hour  # minutes that a line of text takes
        spans = []
        for item in items:
            start = max(0.0, (item.start - midnight).total_seconds() / 60)
            end = min(float(DAY_MINUTES), (item.end - midnight).total_seconds() / 60)
            if end - start < least:
                end = min(float(DAY_MINUTES), start + least)
                start = max(0.0, end - least)
            spans.append((start, end))
        left, right = self.edges[index] + board.px(2), self.edges[index + 1] - board.px(7)  # a free strip to click on
        right = max(right, left + 4)
        narrow, chip = board.px(26), board.px(32)
        left_out: dict[int, tuple[int, float]] = {}
        for item, (start, end), (column, columns, reach, group) in zip(items, spans, arrange(spans)):
            room, fits = right - left, columns
            if columns > 1 and room / columns < narrow:
                fits = min(columns, max(1, int((room - chip) // narrow)))
                if fits < columns:
                    room = max(8, room - chip)
            if column >= fits:
                count, top = left_out.get(group, (0, math.inf))
                left_out[group] = count + 1, min(top, start)
                continue
            x0 = left + room * column / fits
            x1 = left + room * min(fits, column + reach) / fits - (board.px(2) if column + reach < fits else 0)
            flat = ("t" if item.start < midnight else "") + ("b" if item.last > day.toordinal() else "")
            board.moving.add(_Block("event", round(x0), round(start * self.hour / 60) + 1, round(x1), round(end * self.hour / 60) - 1, day, item, flat=flat))
        for count, start in left_out.values():
            top = round(start * self.hour / 60) + 1
            board.moving.add(_Block("more", max(left, right - chip + board.px(2)), top, right, top + board.px(20), day, count=count))

    def where(self, x: float, y: float, whole: bool | None = None) -> _Spot:
        index = max(0, min(len(self.shown) - 1, bisect_right(self.edges, x) - 1))
        if whole is None:
            whole = y < self.board.head
        minute = max(0.0, min(DAY_MINUTES - 0.01, (y - self.board.head + self.board.offset) * 60 / self.hour))
        return _Spot(self.shown[index], 0 if whole else minute, whole)

    # -- drawing

    def parts(self, start: Moment, end: Moment) -> list[tuple[int, float, float, str]]:
        """A range of time as ``(column, top, bottom, flat sides)`` on the screen."""
        found = []
        for index, day in enumerate(self.shown):
            midnight, after = _midnight(day), _after(day)
            if start < after and (end > midnight or start == end >= midnight):
                top = max(0.0, (start - midnight).total_seconds() / 60)
                bottom = min(float(DAY_MINUTES), (end - midnight).total_seconds() / 60)
                base = self.board.head - self.board.offset
                found.append((index, base + round(top * self.hour / 60), base + round(bottom * self.hour / 60),
                              ("t" if start < midnight else "") + ("b" if end > after else "")))
        return found

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        board, agenda, p = self.board, self.agenda, palette
        top, offset = board.head, board.offset
        shade = look.blend(board, p["surface"], p["window"], 0.85) if board.enabled else p["surface_alt"]
        light, faint = look.blend(board, p["surface"], p["border"], 0.75), look.blend(board, p["surface"], p["border"], 0.35)
        board.rect(0, 0, width, height, p["surface"])
        board.rect(self.gutter, top, width, height, shade)
        works = [round(hour * self.hour) + top - offset for hour in (agenda.day_start, agenda.day_end)]
        for index, day in enumerate(self.shown):
            if day.weekday() in agenda.work_days and board.enabled:
                board.rect(self.edges[index], max(top, works[0]), self.edges[index + 1], min(height, works[1]), p["surface"])
        per_hour = 60 // agenda.slot_minutes
        slot = self.hour / per_hour
        for number in range(max(0, int(offset / slot)), min(24 * per_hour, int((offset + height - top) / slot) + 1) + 1):
            y = round(number * slot) + top - offset
            on_hour = number % per_hour == 0
            if number:
                board.rect(self.gutter - (board.px(6) if on_hour else 0), y, width, y + 1, light if on_hour else faint)
            if on_hour and 0 < number < 24 * per_hour:
                board.text(self.gutter - board.px(10), y, agenda.clock_text(datetime.time(number // per_hour)), board.small, board.ink(p, "text_muted"), "e",
                           self.gutter - board.px(12))
        for edge in self.edges[:-1]:
            board.rect(edge, top, edge + 1, height, light)
        board.draw_choice(whole=False)
        now = self._draw_now_line()  # under the events, or it would strike out their text
        for block in board.moving.near(offset, offset + height - top):
            if block.right > 0 and block.left < width:
                board.draw_block(block, top - offset)
        if now is not None:
            board.disc(*now, board.px(5), fill=p["danger"])
        with board.layer("head"):
            board.rect(0, 0, width, top, p["surface"])
            self._draw_head(top, light)
            board.draw_choice(whole=True)
            for block in board.fixed.blocks:
                if block.kind != "day" and block.bottom <= top and block.right > 0 and block.left < width:
                    board.draw_block(block, 0)
            board.rect(0, top - 1, width, top, p["border"])

    def _draw_head(self, top: int, line: str) -> None:
        board, p = self.board, self.board.palette
        today = self.agenda.now().date()
        names, big = calendar.day_abbr if len(self.shown) > 1 else calendar.day_name, board.font(1.25)
        for block in board.fixed.blocks:
            if block.kind != "day":
                continue
            middle, marked = (block.top + block.bottom) / 2, block.day == today
            number, name = str(block.day.day), names[block.day.weekday()]
            disc, font = max(board.px(28), big.measure("88") + board.px(8)), big
            if disc > block.right - block.left:
                disc, font = max(1, block.right - block.left), self.board.font(0.75)
            room = block.right - block.left - disc - board.px(14)
            name = ctl.fit_text(board.small, name, int(room)) if room > board.px(14) else ""
            wide = disc + (board.small.measure(name) + board.px(5) if name else 0)
            left = (block.left + block.right - wide) / 2 if len(self.shown) > 1 else block.left + board.px(8)
            if name:
                board.text(left, middle, name, board.small, board.ink(p, "accent" if marked else "text_muted"), "w")
            self.board.day_number(left + wide - disc / 2, middle, disc, block, number, font, marked, board.ink(p))
        if self.gutter > board.px(20) and self.bar_top + self.bar <= top:
            board.text(self.gutter - board.px(10), self.bar_top + self.bar / 2, self.agenda.texts["all_day"], board.small, board.ink(p, "text_muted"), "e",
                       self.gutter - board.px(12))
        for edge in self.edges[:-1]:
            board.rect(edge, self.bar_top - board.px(3), edge + 1, top, line)

    def _draw_now_line(self) -> tuple[int, int] | None:
        """The line at the present time; returns the place of the dot at its start."""
        board, now = self.board, self.agenda.now()
        if now.date() not in self.shown or not board.enabled:
            return None
        index = self.shown.index(now.date())
        y = board.head - board.offset + round((now.hour * 60 + now.minute) * self.hour / 60)
        colour = board.palette["danger"]
        board.rect(self.gutter, y, self.edges[-1], y + 1, look.blend(board, board.palette["surface"], colour, 0.35))
        board.rect(self.edges[index], y - board.px(1), self.edges[index + 1], y + board.px(1), colour)
        return self.edges[index] + 1, y

    def draw_range(self, start: Moment, end: Moment, whole: bool, fill: str, outline: str) -> None:
        board = self.board
        if whole:
            for index, day in enumerate(self.shown):
                if start <= _midnight(day) < end:
                    board.panel(self.edges[index] + 1, self.bar_top - board.px(2), self.edges[index + 1], board.head - 1, board.px(4), fill, outline)
            return
        for index, top, bottom, flat in self.parts(start, end):
            if bottom > board.head and top < board.winfo_height():
                board.panel(self.edges[index] + 1, top, self.edges[index + 1], bottom, board.px(4), fill, outline, flat)

    def draw_ghost(self, item: _Item, start: Moment, end: Moment, label: str, palette: dict[str, str]) -> None:
        board = self.board
        if item.wide:
            lane = next((block.top for block in board.fixed.blocks if block.item is item), self.bar_top)
            columns = [index for index, day in enumerate(self.shown) if start < _after(day) and end > _midnight(day)]
            if columns:
                flat = ("l" if start < _midnight(self.shown[columns[0]]) else "") + ("r" if end > _after(self.shown[columns[-1]]) else "")
                with board.layer("ghost_head"):
                    board.draw_event(self.edges[columns[0]] + board.px(2), lane, self.edges[columns[-1] + 1] - board.px(4), lane + self.bar, item, flat, "drag", label)
            return
        for index, top, bottom, flat in self.parts(start, end):
            least = max(bottom, top + board.px(20))
            if least > board.head and top < board.winfo_height():
                board.draw_event(self.edges[index] + board.px(2), top + 1, self.edges[index + 1] - board.px(7), least - 1, item, flat, "drag", label)


class _Month(_View):
    """Weeks from top to bottom with the events as bars over their days."""

    whole = True

    def __init__(self, board: _Board) -> None:
        super().__init__(board)
        self.cells: list[datetime.date | None] = []
        self.columns: list[int] = [0]
        self.rows: list[int] = [0]
        self.bar = self.pitch = self.number = 0

    def days(self, day: datetime.date) -> list[datetime.date | None]:
        first = day.replace(day=1)
        before = (first.weekday() - self.agenda.first_weekday) % 7
        weeks = math.ceil((before + calendar.monthrange(day.year, day.month)[1]) / 7)
        return _days(first.toordinal() - before, weeks * 7)

    def step(self, day: datetime.date, by: int) -> datetime.date:
        return pickers.add_months(day, by)

    def title(self, day: datetime.date) -> str:
        return f"{calendar.month_name[day.month]} {day.year}"

    def holds(self, day: datetime.date, shown: datetime.date) -> bool:
        return (day.year, day.month) == (shown.year, shown.month)

    def arrange(self, width: int, height: int) -> None:
        board, agenda = self.board, self.agenda
        self.cells = self.days(agenda.date)
        weeks = len(self.cells) // 7
        board.head = min(max(board.px(30), board.small.metrics("linespace") + board.px(10)), height // 3)
        board.content = height - board.head
        self.columns = [round(width * index / 7) for index in range(8)]
        self.rows = [round(board.head + (height - board.head) * index / weeks) for index in range(weeks + 1)]
        self.number = max(board.px(30), board.font().metrics("linespace") + board.px(10))
        self.bar = max(board.px(20), board.small.metrics("linespace") + board.px(4))
        self.pitch = self.bar + board.px(2)
        lanes = max(0, min(self.rows[index + 1] - self.rows[index] for index in range(weeks)) - self.number - board.px(2)) // self.pitch
        items = agenda.visible_items()
        by_week: list[list[_Item]] = [[] for _ in range(weeks)]
        origin = next(day.toordinal() - index for index, day in enumerate(self.cells) if day is not None)
        for item in items:
            for week in range(max(0, (item.first - origin) // 7), min(weeks - 1, (item.last - origin) // 7) + 1):
                by_week[week].append(item)
        for week, top in enumerate(self.rows[:-1]):
            self._place_week(week, top, origin + week * 7, by_week[week], lanes)

    def _place_week(self, week: int, top: int, first: int, items: list[_Item], lanes: int) -> None:
        board = self.board
        ordinals = list(range(first, first + 7))
        bars, hidden = stack(items, ordinals, lanes)
        for column in range(7):
            day = self.cells[week * 7 + column]
            if day is not None:
                left, size = self.columns[column] + board.px(4), self.number - board.px(2)
                board.fixed.add(_Block("day", left, top + board.px(4), min(left + size - board.px(2), self.columns[column + 1]), top + board.px(2) + size, day))
        for item, lane, left, right in bars:
            y = top + self.number + lane * self.pitch
            flat = ("l" if item.first < ordinals[left] else "") + ("r" if item.last > ordinals[right] else "")
            day = self.cells[week * 7 + left]
            assert day is not None  # events are only on days that exist
            board.fixed.add(_Block("event", self.columns[left] + (1 if "l" in flat else board.px(4)), y, self.columns[right + 1] - (0 if "r" in flat else board.px(4)),
                                   y + self.bar, day, item, flat=flat))
        for column, count in enumerate(hidden):
            day = self.cells[week * 7 + column]
            if count and day is not None:
                left, right, y = self.columns[column] + board.px(4), self.columns[column + 1] - board.px(4), top + self.number + (lanes - 1) * self.pitch
                if not lanes:  # no room below the number: beside it
                    left, y = min(right - 4, left + self.number), top + board.px(3)
                board.fixed.add(_Block("more", left, y, right, y + self.bar, day, count=count))

    def where(self, x: float, y: float, whole: bool | None = None) -> _Spot:
        column = max(0, min(6, bisect_right(self.columns, x) - 1))
        row = max(0, min(len(self.rows) - 2, bisect_right(self.rows, y) - 1))
        index = row * 7 + column
        known = [number for number, day in enumerate(self.cells) if day is not None]
        day = self.cells[index] or self.cells[min(known, key=lambda number: abs(number - index))]
        assert day is not None
        return _Spot(day, 0, True)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        board, p, agenda = self.board, palette, self.agenda
        shade = look.blend(board, p["surface"], p["window"], 0.85)
        line = look.blend(board, p["surface"], p["border"], 0.75)
        board.rect(0, 0, width, height, p["surface"] if board.enabled else p["surface_alt"])
        shown, today = agenda.date, agenda.now().date()
        for index, day in enumerate(self.cells):
            row, column = divmod(index, 7)
            if day is None or not self.holds(day, shown):
                board.rect(self.columns[column], self.rows[row], self.columns[column + 1], self.rows[row + 1], shade)
        for edge in self.columns[1:-1]:
            board.rect(edge, board.head, edge + 1, height, line)
        for edge in self.rows[1:-1]:
            board.rect(0, edge, width, edge + 1, line)
        board.rect(0, board.head - 1, width, board.head, p["border"])
        for column in range(7):
            name = calendar.day_abbr[(agenda.first_weekday + column) % 7]
            board.text(self.columns[column] + board.px(10), board.head / 2, name, board.small, board.ink(p, "text_muted"), "w", self.columns[column + 1] - self.columns[column] - board.px(12))
        board.draw_choice(whole=True)
        for block in board.fixed.blocks:
            if block.kind == "day":
                size = min(block.bottom - block.top, self.rows[1] - self.rows[0], self.columns[1] - self.columns[0])
                ink = board.ink(p) if self.holds(block.day, shown) else board.ink(p, "text_muted")
                if board.on_chosen_day(block.day):
                    ink = board.chosen_look()[1]
                board.day_number(block.left + size / 2, block.top + size / 2, size, block, str(block.day.day), board.font(), block.day == today, ink)
            else:
                board.draw_block(block, 0)

    def bands(self, start: Moment, end: Moment) -> list[tuple[int, int, int, str]]:
        """The days of a range as ``(week, first column, last column, flat sides)``."""
        found: list[tuple[int, int, int, str]] = []
        first, last = start.toordinal(), max(start.toordinal(), end.toordinal() - (end.time() == datetime.time.min))
        for week in range(len(self.rows) - 1):
            columns = [column for column, day in enumerate(self.cells[week * 7:week * 7 + 7]) if day is not None and first <= day.toordinal() <= last]
            if columns:
                begin, stop = (self.cells[week * 7 + column] for column in (columns[0], columns[-1]))
                assert begin is not None and stop is not None
                found.append((week, columns[0], columns[-1], ("l" if begin.toordinal() > first else "") + ("r" if stop.toordinal() < last else "")))
        return found

    def draw_range(self, start: Moment, end: Moment, whole: bool, fill: str, outline: str) -> None:
        for week, left, right, flat in self.bands(start, end):
            self.board.panel(self.columns[left] + (1 if left else 0), self.rows[week] + 1, self.columns[right + 1], self.rows[week + 1], self.board.px(4), fill, outline, flat)

    def draw_ghost(self, item: _Item, start: Moment, end: Moment, label: str, palette: dict[str, str]) -> None:
        board = self.board
        self.draw_range(start, end, True, "", palette["accent"])
        for week, left, right, flat in self.bands(start, end):
            room = self.rows[week + 1] - self.rows[week]
            top = self.rows[week] + (self.number if room >= self.number + self.bar else max(0, room - self.bar) // 2)
            board.draw_event(self.columns[left] + board.px(4), top, self.columns[right + 1] - board.px(4), top + self.bar, item, flat, "drag", label)


class _List(_Month):
    """The events of a month in lines, day by day."""

    whole = False
    draggable = False

    def days(self, day: datetime.date) -> list[datetime.date | None]:
        return _days(day.replace(day=1).toordinal(), calendar.monthrange(day.year, day.month)[1])

    def arrange(self, width: int, height: int) -> None:
        board, agenda = self.board, self.agenda
        self.shown = [day for day in self.days(agenda.date) if day is not None]
        first = self.shown[0].toordinal()
        by_day: list[list[_Item]] = [[] for _ in self.shown]
        for item in agenda.visible_items():
            for index in range(max(0, item.first - first), min(len(by_day) - 1, item.last - first) + 1):
                by_day[index].append(item)
        board.head = 0
        heading, line = board.px(40), max(board.px(32), board.font().metrics("linespace") + board.px(10))
        y = board.px(4)
        for day, items in zip(self.shown, by_day):
            if not items:
                continue
            board.moving.add(_Block("day", 0, y, FAR, y + heading, day))
            y += heading
            for item in sorted(items, key=lambda item: (not (item.first < day.toordinal() < item.last or item.event.all_day), max(item.start, _midnight(day)))):
                board.moving.add(_Block("event", 0, y, FAR, y + line, day, item))
                y += line + board.px(2)
            y += board.px(8)
        board.content = y if board.moving.blocks else 0

    def where(self, x: float, y: float, whole: bool | None = None) -> _Spot:
        place = y + self.board.offset
        found = self.board.moving.near(place, place + 1)
        return _Spot(found[0].day if found else self.agenda.date, 0, True)

    def when(self, item: _Item, day: datetime.date) -> str:
        """The part of the event's time that falls on ``day``."""
        agenda, here = self.agenda, day.toordinal()
        if item.event.all_day or item.first < here < item.last:
            return agenda.texts["all_day"]
        if item.first == item.last:
            return agenda.span_text(item.start, item.finish)
        if here == item.first:
            return f"{agenda.clock_text(item.start)} \u2013"
        return f"\u2013 {agenda.clock_text(item.finish)}"

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        board, p, agenda = self.board, palette, self.agenda
        board.rect(0, 0, width, height, p["surface"] if board.enabled else p["surface_alt"])
        if not board.moving.blocks:
            size = board.px(28)
            board.stamp(icons.image(board, "calendar", size, p["text_disabled"]), (width - size) / 2, height / 2 - size)
            board.text(width / 2, height / 2 + board.px(16), agenda.texts["none"], board.font(), board.ink(p, "text_muted"), "center", width - board.px(16))
            return
        today, side = agenda.now().date(), board.px(16)
        right = width - (board.px(16) if board.content > height else board.px(8))
        clock = board.small.measure(agenda.span_text(datetime.time(20), datetime.time(22))) + board.px(16)
        roomy = width > clock + board.px(200)
        for block in board.moving.near(board.offset, board.offset + height):
            top, bottom = block.top - board.offset, block.bottom - board.offset
            middle = (top + bottom) / 2
            if block.item is None:
                name = f"{calendar.day_name[block.day.weekday()]} {block.day.day} {calendar.month_name[block.day.month]}"
                ink = board.ink(p, "accent" if block.day == today or board.hot == block.stop else "text")
                board.text(side, middle + board.px(3), name, board.font(weight="bold"), ink, "w", right - side)
                board.rect(side, bottom - 1, right, bottom, look.blend(board, p["surface"], p["border"], 0.75))
                continue
            item, tone = block.item, board.tone(block.item.event.colour)
            ink, quiet = board.ink(p), board.ink(p, "text_muted")
            if agenda.current == block.stop and board.classic:
                fill, picked = board.chosen_look()
                board.panel(board.px(8), top + 1, right, bottom, board.px(6), fill)
                ink, quiet = (picked, picked) if board.enabled else (ink, quiet)
            elif agenda.current == block.stop:
                board.panel(board.px(8), top + 1, right, bottom, board.px(6), p["accent_soft"], p["accent"] if board.focused else "")
            elif board.hot is not None and board.hot == block.stop and board.enabled:
                board.panel(board.px(8), top + 1, right, bottom, board.px(6), look.lit(board, p) if board.classic else p["hover"])
            board.rect(side, top + board.px(7), side + board.px(3), bottom - board.px(6), tone[2] if board.enabled else p["border"])
            left = side + board.px(12)
            if roomy:
                board.text(left, middle, self.when(item, block.day), board.small, quiet, "w", clock - board.px(8))
                left += clock
            title = board.fit(board.font(), item.event.title or agenda.texts["untitled"], right - left - board.px(8))
            board.text(left, middle, title, board.font(), ink, "w")
            used = left + board.font().measure(title) + board.px(12)
            if item.event.location and right - used > board.px(50):
                board.text(used, middle, item.event.location, board.small, quiet, "w", right - used - board.px(8))


# -- the drawn part --------------------------------------------------------------------------------


class _Drag:
    """What the pointer is doing: ``create`` a range, ``move`` an event or one of its ends (``start``, ``end``)."""

    def __init__(self, kind: str, spot: _Spot, item: _Item | None) -> None:
        self.kind, self.origin, self.item = kind, spot, item
        self.start: Moment | None = None
        self.end: Moment | None = None
        self.resource: Any = None  # the column it is dragged to, in the views by resource


class _Layered:
    def __init__(self, board: _Board, name: str) -> None:
        self.board, self.name = board, name

    def __enter__(self) -> None:
        self.before, self.board.tag = self.board.tag, self.name

    def __exit__(self, *_error: object) -> None:
        self.board.tag = self.before


class _Board(ctl.Control):
    """Draws the period and turns the mouse and the keys into changes. It draws only what is on show: ``offset`` is how
    many pixels of the content are above the visible part, which begins below the ``head``."""

    default_size = (760, 520)

    def __init__(self, agenda: Agenda, state: str) -> None:
        self.agenda = agenda
        self.head = self.content = self.offset = 0
        self.across = 0  # pixels the columns of the views by resource are scrolled sideways
        self.fixed, self.moving = _Layer(), _Layer()  # above the scrolled part, and in it
        self.hot: Stop | None = None
        self.edge = ""
        self.tag = ""
        self.palette: dict[str, str] = {}
        self.pending: Any = "work"  # where to scroll at the next drawing: "work", a day or a minute
        self.drag: _Drag | None = None
        self._pressed: tuple[int, int, str, _Item | None, _Spot] | None = None
        self._held: Stop | None = None
        self._pointer = (0, 0)
        self._creeping = False
        self._creep_due = 0.0  # when the next step should run
        self._just_dragged = False
        self._key: Any = None
        self._fits: dict[tuple[Any, ...], str] = {}
        self._tones: dict[tuple[str, str], tuple[str, str, str, str]] = {}
        self._ghosts: list[tk.PhotoImage] = []
        self._tip_block: _Block | None = None
        self._bar_look = ("", "")  # the style and the colour the scroll bars were made for
        from . import agenda_resources  # it builds on the classes of this module

        self.views: dict[str, _View] = {"month": _Month(self), "agenda": _List(self), **{name: _Times(self, name) for name in ("day", "work_week", "week")},
                                        **{name: agenda_resources.ResourceView(self, name) for name in RESOURCE_VIEWS}}
        super().__init__(agenda, state=state)
        self.side_bar = ttk.Scrollbar(agenda, orient="horizontal", command=self.across_command, takefocus=0)
        self.bar = ttk.Scrollbar(agenda, orient="vertical", command=self.scroll_command, takefocus=0)
        self._today = agenda.now().date()
        self._tick_job = look.later(self, self._tick, (60 - agenda.now().second) * 1000 + 50)
        self.listen("<Motion>", self._hover)
        self.listen("<Leave>", lambda _event: self._set_hot(None, None))
        self.listen("<ButtonPress-1>", self._press)
        self.listen("<B1-Motion>", self._dragged)
        self.listen("<ButtonRelease-1>", self._release)
        self.listen("<Double-Button-1>", self._double)
        self.listen("<Triple-Button-1>", lambda _event: "break")  # or it would count as another double click
        for sequence in navigation.WHEEL:
            self.listen(sequence, self._wheel)
        for name, dx, dy in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            for prefix, call in (("", agenda._arrow), ("Shift-", agenda._extend), ("Alt-", agenda._shift), ("Alt-Shift-", agenda._stretch)):
                self.listen(f"<{prefix}{name}>", lambda _event, call=call, dx=dx, dy=dy: self._run(lambda: call(dx, dy)))
        for key, action in (("Return", agenda._enter), ("KP_Enter", agenda._enter), ("Delete", agenda._delete), ("Prior", agenda.previous), ("Next", agenda.next),
                            ("Home", lambda: agenda._jump(-1)), ("End", lambda: agenda._jump(1)), ("t", agenda.today), ("T", agenda.today)):
            self.listen(f"<{key}>" if len(key) > 1 else f"<Key-{key}>", lambda _event, action=action: self._run(action))
        self.listen("<Tab>", lambda _event: agenda._tab(1))
        self.listen("<Shift-Tab>", lambda _event: agenda._tab(-1))
        if self.tk.call("tk", "windowingsystem") == "x11":
            self.listen("<ISO_Left_Tab>", lambda _event: agenda._tab(-1))
        self.listen("<Escape>", self._escape)
        self.tip = tooltips.Tooltip(self, self._tip_text, area=self._tip_area)

    # -- helpers

    @property
    def view(self) -> _View:
        return self.views[self.agenda.view]

    @property
    def focused(self) -> bool:
        return self._focused and self.enabled

    @property
    def small(self) -> Any:
        return self.font(0.9)

    def _run(self, action: Callable[[], Any]) -> str:
        if self.enabled:
            action()
        return "break"

    def layer(self, name: str) -> _Layered:
        """Everything drawn in this block gets the tag ``name``."""
        return _Layered(self, name)

    def rect(self, left: float, top: float, right: float, bottom: float, fill: str) -> None:
        if right > left and bottom > top:
            self.create_rectangle(round(left), round(top), round(right), round(bottom), fill=fill, width=0, tags=self.tag)

    def fit(self, font: Any, text: str, width: float) -> str:
        """The first line of ``text`` cut to ``width``; what was cut before is remembered, measuring is slow."""
        key = (str(font), text, int(width))
        found = self._fits.get(key)
        if found is None:
            if len(self._fits) > 4000:
                self._fits.clear()
            found = self._fits[key] = ctl.fit_text(font, " ".join(text[:LONGEST].split()), int(width))
        return found

    def text(self, x: float, y: float, text: str, font: Any, fill: str, anchor: str = "w", width: float | None = None) -> None:
        shown = text if width is None else self.fit(font, text, width)
        if shown:
            self.create_text(round(x), round(y), text=shown, font=font, fill=fill, anchor=anchor, tags=self.tag)

    def panel(self, left: float, top: float, right: float, bottom: float, radius: int, fill: str, outline: str = "", flat: str = "", thick: int = 2) -> None:
        """A rounded box of any size made of plain rectangles and four small pictures, so that a new size needs no new
        picture. ``flat`` names the sides whose corners stay square: the box goes on there."""
        left, top, right, bottom = (round(value) for value in (left, top, right, bottom))
        if right <= left or bottom <= top:
            return
        if outline and fill:
            self.panel(left, top, right, bottom, radius, outline, "", flat)
            line = self.px(thick)
            self.panel(left + line, top + line, right - line, bottom - line, max(1, radius - line), fill, "", flat)
            return
        part, pictures = paint.corners(self, radius, fill, outline, self.px(thick))
        if right - left < 2 * part or bottom - top < 2 * part:
            corners = {"": "all", "l": "right", "r": "left", "t": "bottom", "b": "top"}.get(flat, "")
            self.stamp(paint.box(self, right - left, bottom - top, radius if corners else 0, fill, outline, self.px(thick), corners=corners or "all"), left, top, tags=self.tag)
            return
        if fill:
            self.rect(left + part, top, right - part, bottom, fill)
            self.rect(left, top + part, left + part, bottom - part, fill)
            self.rect(right - part, top + part, right, bottom - part, fill)
        else:
            line = self.px(thick)
            for x0, y0, x1, y1 in ((left + part, top, right - part, top + line), (left + part, bottom - line, right - part, bottom),
                                   (left, top + part, left + line, bottom - part), (right - line, top + part, right, bottom - part)):
                self.rect(x0, y0, x1, y1, outline)
        for picture, x, y, sides in zip(pictures, (left, right - part, left, right - part), (top, top, bottom - part, bottom - part), ("lt", "rt", "lb", "rb")):
            if fill and (sides[0] in flat or sides[1] in flat):
                self.rect(x, y, x + part, y + part, fill)
            else:
                self.stamp(picture, x, y, tags=self.tag)

    def tone(self, colour: str) -> tuple[str, str, str, str]:
        """For an event's colour: the soft fill, the same under the pointer, the strip and the quiet text on it."""
        p = self.palette
        base = p[colour or "accent"] if colour in ("", *ROLES) else self.agenda.plain_colour(colour)
        needed = 7.0 if paint.shape_of(self).contrast else 4.5  # what the text on the fill has to reach
        key = (base, p["surface"] + p["text"], needed)
        if key not in self._tones:
            if len(self._tones) > 500:
                self._tones.clear()
            if theme_api.contrast_ratio(base, p["surface"]) < 1.6:  # white on white, or black on a dark surface
                base = look.blend(self, base, p["text"], 0.35)
            strength = 0.28 if self.dark else 0.15
            while needed > 4.5 and theme_api.contrast_ratio(p["text"], look.blend(self, p["surface"], base, strength + 0.09)) < needed:
                strength -= 0.02  # high contrast: a paler fill, until the text reads on it under the pointer too
            fill = look.blend(self, p["surface"], base, strength)
            quiet = next(shade for shade in (look.blend(self, p["text"], fill, amount) for amount in (0.3, 0.2, 0.1, 0.0))
                         if theme_api.contrast_ratio(shade, fill) >= needed or shade == p["text"])
            self._tones[key] = fill, look.blend(self, p["surface"], base, strength + 0.09), base, quiet
        return self._tones[key]

    # -- layout and drawing

    def size(self) -> tuple[int, int]:
        width, height = self.winfo_width(), self.winfo_height()
        return (width, height) if width >= 4 and height >= 4 else (int(self.cget("width")), int(self.cget("height")))

    def arrange(self) -> None:
        """Work out where everything is, unless nothing changed since the last time."""
        agenda, (width, height) = self.agenda, self.size()
        key = (agenda.view, agenda.date, agenda.version, width, height, self.px(100), self.font().metrics("linespace"), self.across)
        if key == self._key:
            return
        content = self.content
        self.fixed, self.moving = _Layer(), _Layer()
        self.view.arrange(width, height)
        if self._key is not None and self._key[0] == key[0] and isinstance(self.view, _Times) and content and content != self.content:
            self.offset = round(self.offset * self.content / content)  # the same hour stays at the top
        self._key = key
        if self.pending is not None:
            self._scroll_to(self.pending)
            if self.winfo_ismapped():
                self.pending = None
        self.offset = self._limited(self.offset)

    def _scroll_to(self, target: Any) -> None:
        if isinstance(self.view, _Times):
            minute = target if isinstance(target, (int, float)) else self.agenda.day_start * 60
            self.offset = self._limited(round(minute * self.view.hour / 60) - self.px(8))
        elif isinstance(target, datetime.date) and self.moving.blocks:
            later = next((block for block in self.moving.blocks if block.day >= target), None)
            self.offset = self._limited(later.top - self.px(4) if later is not None else self.content)
        else:
            self.offset = 0

    def _limited(self, offset: float) -> int:
        return max(0, min(round(offset), self.content - (self.size()[1] - self.head)))

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self.palette = palette
        self.arrange()
        self.view.draw(width, height, palette)
        self._draw_ghost()
        with self.layer("frame"):
            self._draw_frame(width, height)
        self._place_bar(width, height)
        self._place_side_bar(width, height)

    def _resource_view(self) -> Any:
        return self.view if self.agenda.view in RESOURCE_VIEWS else None

    def scroll_across(self, pixels: float) -> bool:
        """Scroll the columns of the resources sideways."""
        self.arrange()
        view = self._resource_view()
        across = 0 if view is None else view.limit_across(self.across + pixels)
        if view is None or across == self.across:
            return False
        self.across = across
        self.invalidate()
        return True

    def across_command(self, action: str, amount: str, unit: str = "") -> None:
        view = self._resource_view()
        if view is None:
            return
        if action == "moveto":
            self.scroll_across(float(amount) * view.wide * len(view.shown) - self.across)
        else:
            self.scroll_across(int(float(amount)) * (view.wide if unit == "units" else max(view.wide, view.right - view.gutter)))

    def _place_side_bar(self, width: int, height: int) -> None:
        view = self._resource_view()
        if view is None or not view.scrolls():
            self.side_bar.place_forget()
            return
        fieldbox.paint_bar(self.side_bar, self.palette["surface"])
        total = view.wide * len(view.shown)
        self.side_bar.set(self.across / total, (self.across + view.right - view.gutter) / total)
        high = min(self.side_bar.winfo_reqheight(), self.px(14))
        self.side_bar.place(in_=self, x=view.gutter, y=height - high - self.px(1), width=view.right - view.gutter, height=high)
        self.side_bar.lift()

    def _draw_frame(self, width: int, height: int) -> None:
        """The rounded outline: the corners of the content are covered with what is behind the agenda."""
        if self.classic:  # the grid lies in: an edge of two tones and square corners
            unit = paint.unit_of(self)
            for ring, tones in enumerate(paint.shape_of(self).sunken):
                near, far = ("#{:02x}{:02x}{:02x}".format(*tone) if tone else "" for tone in tones)
                inset, end = ring * unit, (ring + 1) * unit
                for colour, box in ((far, (inset, height - end, width - inset, height - inset)), (far, (width - end, inset, width - inset, height - inset)),
                                    (near, (inset, inset, width - end, end)), (near, (inset, inset, end, height - end))):
                    if colour:
                        self.create_rectangle(*box, fill=colour, width=0, tags="frame")
            return
        radius, border, around = self.px(8), self.palette["border"], self.backdrop()
        cover = paint.outside_disc(self, 2 * radius, around)
        for x, y, sx, sy in ((0, 0, 0, 0), (width - radius, 0, radius, 0), (0, height - radius, 0, radius), (width - radius, height - radius, radius, radius)):
            quarter = tk.PhotoImage(master=self, width=radius, height=radius)
            self.tk.call(quarter, "copy", cover, "-from", sx, sy, sx + radius, sy + radius)
            self.stamp(quarter, x, y, tags="frame")
        self.panel(0, 0, width, height, radius, "", border, thick=1)

    def _place_bar(self, width: int, height: int) -> None:
        view = height - self.head
        if self.content <= view or view < self.px(40):
            self.bar.place_forget()
            return
        wanted = (paint.shape_of(self).name, self.palette["surface"])
        if self._bar_look != wanted:
            self._bar_look = wanted
            fieldbox.paint_bar(self.bar, wanted[1])
        self.bar.set(self.offset / self.content, (self.offset + view) / self.content)
        wide = min(self.bar.winfo_reqwidth(), self.px(14))
        top = max(self.head + self.px(2), self.px(8))  # clear of the rounded corners
        self.bar.place(in_=self, x=width - wide - self.px(1), y=top, width=wide, height=height - self.px(8) - top)
        self.bar.lift()

    def day_number(self, cx: float, cy: float, size: float, block: _Block, number: str, font: Any, today: bool, ink: str) -> None:
        """The number of a day: on a disc for today, on a pale one under the pointer. Nothing when there is no room."""
        number = number if font.measure(number) <= size + 1 else ""
        if self.classic:  # today has a dark frame, and nothing is filled: the number may stand on a chosen day
            lit = look.lit(self, self.palette)
            if self.hot == block.stop and self.enabled and lit != self.palette["surface"] and not self.on_chosen_day(block.day):
                self.round_rect(cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2, 0, fill=lit, tags=self.tag)
            if today and self.enabled:
                inset = max(0, round(size / 2) - max(self.px(12), font.measure(number) // 2 + self.px(5)))
                self.round_rect(cx - size / 2 + inset, cy - size / 2 + inset, cx + size / 2 - inset, cy + size / 2 - inset, 0, outline=ink,
                                width=self.px(2), tags=self.tag)
            self.text(cx, cy, number, font, ink, "center")
            return
        if today and self.enabled:
            self.disc(cx, cy, size / 2, fill=self.palette["accent_hover" if self.hot == block.stop else "accent"], tags=self.tag)
            ink = self.palette["accent_text"]
        elif self.hot == block.stop and self.enabled:
            self.disc(cx, cy, size / 2, fill=self.palette["surface_alt"], tags=self.tag)
        self.text(cx, cy, number, font, ink, "center")

    def draw_choice(self, whole: bool) -> None:
        """The cursor or the chosen range, if it is of this kind."""
        chosen = self.agenda.chosen_range()
        if chosen is None or chosen[2] != whole or not self.enabled:
            return
        start, end, _whole = chosen
        if self.classic:
            self.view.draw_range(start, end, whole, self.chosen_look()[0], "")
            return
        self.view.draw_range(start, end, whole, self.palette["accent_soft"], self.palette["accent"] if self._focused else "")

    def chosen_look(self) -> tuple[str, str]:
        """The fill and the text colour of what is chosen where it is filled: a classic style and high contrast."""
        return look.chosen(self, self.palette, self._focused)

    def on_chosen_day(self, day: datetime.date | None) -> bool:
        """Whether ``day`` is a filled cell of the month: what is written there takes the text colour of the choice."""
        if not self.classic or day is None or not self.enabled or type(self.view) is not _Month:
            return False
        chosen = self.agenda.chosen_range()
        return chosen is not None and chosen[2] and any(
            self.view.cells[week * 7 + column] == day for week, left, right, _flat in self.view.bands(chosen[0], chosen[1]) for column in range(left, right + 1))

    def draw_block(self, block: _Block, down: float) -> None:
        if block.item is None:
            self._draw_more(block, down)
            return
        busy = self.drag is not None and self.drag.item is block.item and self.drag.start is not None
        state = "moved" if busy else "chosen" if self.agenda.current == block.stop else "hot" if self.hot == block.stop else ""
        self.draw_event(block.left, block.top + down, block.right, block.bottom + down, block.item, block.flat, state)

    def _draw_more(self, block: _Block, down: float) -> None:
        p, chosen, hot = self.palette, self.agenda.current == block.stop, self.hot == block.stop
        narrow = block.right - block.left < self.px(52)
        text = f"+{block.count}" if narrow else self.agenda.texts["more"].replace("{count}", str(block.count))
        in_grid = isinstance(self.view, _Times) and block in self.moving.near(block.top, block.bottom)
        fill = p["accent_soft"] if chosen else p["surface_alt"] if hot or in_grid else ""
        solid = chosen and look.solid(self)
        if solid:
            fill = self.chosen_look()[0]
        if self.enabled and fill:
            self.panel(block.left, block.top + down, block.right, block.bottom + down, self.px(5), fill,
                       p["accent"] if chosen and self._focused and not solid else "")
            if solid and self._focused and not self.classic:  # an accent line would not show: one inside, in the ink
                inset = self.px(2)
                self.panel(block.left + inset, block.top + down + inset, block.right - inset, block.bottom + down - inset,
                           self.px(3), fill, self.chosen_look()[1], thick=1)
        middle = (block.top + block.bottom) / 2 + down
        ink = self.ink(p, "text" if hot or chosen else "text_muted")
        if self.enabled and (solid or self.classic and not fill and self.on_chosen_day(block.day)):
            ink = self.chosen_look()[1]
        if narrow:
            self.text((block.left + block.right) / 2, middle, text, self.small, ink, "center", block.right - block.left)
        else:
            self.text(block.left + self.px(8), middle, text, self.small, ink, "w", block.right - block.left - self.px(10))

    def draw_event(self, left: float, top: float, right: float, bottom: float, item: _Item, flat: str, state: str, label: str = "") -> None:
        """One event as a tinted box. ``state`` is "", ``hot``, ``chosen``, ``drag`` (the preview) or ``moved`` (where it
        was)."""
        p, agenda = self.palette, self.agenda
        fill, warm, strip, quiet = self.tone(item.event.colour)
        ink = p["text"]
        if not self.enabled:
            fill, strip, ink, quiet = look.blend(self, p["surface_alt"], p["border"], 0.3), p["border"], p["text_disabled"], p["text_disabled"]
        elif state == "moved":
            fill, strip = look.blend(self, fill, p["surface"], 0.5), look.blend(self, strip, p["surface"], 0.5)
            ink = quiet = p["text_disabled"]
        elif state in ("hot", "chosen", "drag"):
            fill = warm
        edge, thick = strip if state in ("chosen", "drag") and self.enabled else "", 2
        if self.classic and self.enabled:  # a white box with a line around it; the chosen one is filled like a chosen row
            fill, edge, thick = p["surface"], p["border"], 1
            quiet = p["text_muted"] if state != "moved" else quiet
            if state in ("chosen", "drag"):
                (fill, ink), edge = self.chosen_look(), ""
                quiet = ink
            elif state == "hot":
                fill = look.lit(self, p)
        if right - left <= self.px(14) and state != "moved":
            fill = strip  # too narrow for a strip and a tint
        radius = min(self.px(5), max(1, int(bottom - top) // 3), max(1, int(right - left) // 3))
        self.panel(left, top, right, bottom, radius, fill, edge, flat, thick)
        high, wide = bottom - top, right - left
        gap = self.px(4)
        if "l" not in flat and wide > self.px(14):
            self.rect(left + gap, top + min(gap, high / 4), left + gap + self.px(3), bottom - min(gap, high / 4), strip)
        x = left + (self.px(8) if "l" in flat else self.px(11))
        room = right - x - self.px(4)
        if room < self.px(8):
            return
        title = item.event.title or agenda.texts["untitled"]
        clock = label or ("" if item.event.all_day else agenda.clock_text(item.start))
        line = self.small.metrics("linespace")
        if high < 2 * line + self.px(8):
            self._one_line(x, (top + bottom) / 2, room, title, clock, ink, quiet, first=item.wide or self.view.whole)
            return
        lead = max(top, self.head if "head" not in self.tag else top)  # the text of a tall event stays in sight
        lead = min(lead, bottom - 2 * line - self.px(8)) + self.px(4)
        lines = int((bottom - self.px(2) - lead) // line)
        for text in self._wrapped(title, room, min(3, lines - 1)):
            self.text(x, lead, text, self.small, ink, "nw")
            lead += line
            lines -= 1
        times = label or agenda.span_text(item.start, item.finish)
        if self.small.measure(times) > room:  # half a time says nothing
            times = clock if not label and self.small.measure(clock) <= room else ""
        for text in (times, item.event.location):
            if text and lines > 0:
                self.text(x, lead, text, self.small, quiet, "nw", room)
                lead += line
                lines -= 1

    def _one_line(self, x: float, y: float, room: float, title: str, clock: str, ink: str, quiet: str, first: bool) -> None:
        """Title and time on one line, the time before the title in bars; the time goes first when room is short."""
        font, wide = self.small, self.small.measure(clock) + self.px(6) if clock else 0
        if first:
            if clock and room > wide + self.px(36):
                self.text(x, y, clock, font, quiet, "w")
                x, room = x + wide, room - wide
            self.text(x, y, title, font, ink, "w", room)
            return
        shown = self.fit(font, title, room)
        self.text(x, y, shown, font, ink, "w")
        used = font.measure(shown) + self.px(6)
        if clock and room - used >= wide - self.px(6):
            self.text(x + used, y, clock, font, quiet, "w")

    def _wrapped(self, text: str, width: float, most: int) -> list[str]:
        """``text`` in at most ``most`` lines, broken between words. The last one is cut, and so is one with a word that is
        wider than the line."""
        words, lines = text[:LONGEST].split(), []
        while words and len(lines) < most - 1 and self.small.measure(words[0]) <= width:
            count = 1
            while count < len(words) and self.small.measure(" ".join(words[:count + 1])) <= width:
                count += 1
            lines.append(self.fit(self.small, " ".join(words[:count]), width))
            words = words[count:]
        return [*lines, self.fit(self.small, " ".join(words), width)] if words else lines

    def _draw_ghost(self) -> None:
        """What a drag would do. Only this is drawn again while the pointer moves."""
        self.delete("ghost", "ghost_head")
        drag = self.drag
        if drag is None or drag.item is None or drag.start is None or drag.end is None or not self.palette:
            self._ghosts = []
            return
        kept, self._pictures = self._pictures, []
        item = drag.item
        label = "" if item.event.all_day else self.agenda.span_text(drag.start, drag.end) if not (item.wide or self.view.whole) else self.agenda.clock_text(drag.start)
        with self.layer("ghost"):
            self.view.draw_ghost(item, drag.start, drag.end, label, self.palette)
        self._ghosts, self._pictures = self._pictures, kept
        if self.find_withtag("ghost") and self.find_withtag("head"):
            self.tag_lower("ghost", "head")

    def _tick(self) -> None:
        """Move the line at the present time every minute, and mark the new day at midnight."""
        now = self.agenda.now()
        self._tick_job = look.later(self, self._tick, (60 - now.second) * 1000 + 50)
        if now.date() != self._today or isinstance(self.view, _Times):
            self._today = now.date()
            self.invalidate()

    def _forget(self, event: tk.Event) -> None:
        if event.widget is self:
            look.cancel_later(self, self._tick_job)
        super()._forget(event)

    # -- scrolling

    def scroll_by(self, pixels: float) -> bool:
        self.arrange()
        offset = self._limited(self.offset + pixels)
        if offset == self.offset:
            return False
        self.offset = offset
        self.invalidate()
        return True

    def scroll_command(self, action: str, amount: str, unit: str = "") -> None:
        if action == "moveto":
            self.scroll_by(float(amount) * self.content - self.offset)
        else:
            self.scroll_by(int(float(amount)) * (self.px(40) if unit == "units" else max(self.px(40), self.size()[1] - self.head - self.px(40))))

    def _wheel(self, event: tk.Event) -> str | None:
        step = navigation._wheel_step(event)
        if event.state & 0x1 and self._resource_view() is not None:  # Shift
            if not self.scroll_across(step * self.px(48)):
                return None
            self.tip.hide()
            if self.drag is not None:
                self._follow_pointer()
            return "break"
        if isinstance(self.view, _Month) and self.view.whole:
            return self._run(self.agenda.next if step > 0 else self.agenda.previous) if self.drag is None else "break"
        if not self.scroll_by(step * self.px(48)):
            return None  # at its end: what is around the agenda may scroll
        self.tip.hide()
        if self.drag is not None:
            self._follow_pointer()
        return "break"

    def reveal(self, top: float, bottom: float) -> None:
        """Scroll as little as needed to show a part of the content."""
        view = self.size()[1] - self.head
        if top < self.offset or bottom - top > view:
            self.scroll_by(top - self.offset)
        elif bottom > self.offset + view:
            self.scroll_by(bottom - view - self.offset)

    # -- the pointer

    def at(self, x: float, y: float) -> _Block | None:
        self.arrange()
        if not (0 <= x < self.winfo_width() and 0 <= y < self.winfo_height()) or self.view.covered(x):
            return None
        layer, place = (self.fixed, y) if y < self.head or self.view.whole else (self.moving, y - self.head + self.offset)
        return next((block for block in reversed(layer.near(place, place + 1)) if block.left <= x < block.right), None)

    def _edge(self, block: _Block, x: float, y: float) -> str:
        """``start`` or ``end`` when the pointer is on an edge that can be dragged."""
        if block.item is None or not self.view.draggable or not self.agenda.can_change(block.item.event):
            return ""
        across = block.item.wide or self.view.whole
        low, high, place = (block.left, block.right, x) if across else (block.top, block.bottom, y - self.head + self.offset)
        reach = min(self.px(6), (high - low) / 4)
        before, after = ("l", "r") if across else ("t", "b")
        if place >= high - reach and after not in block.flat:
            return "end"
        return "start" if place < low + reach and before not in block.flat else ""

    def _hover(self, event: tk.Event) -> None:
        block = self.at(event.x, event.y) if self.enabled else None
        self._set_hot(block, self._edge(block, event.x, event.y) if block is not None else "")

    def _set_hot(self, block: _Block | None, edge: str | None) -> None:
        stop = block.stop if block is not None else None
        self.edge = edge or ""
        across = block is not None and block.item is not None and (block.item.wide or self.view.whole)
        shape = ("sb_h_double_arrow" if across else "sb_v_double_arrow") if self.edge else "hand2" if block is not None else ""
        if str(self.cget("cursor")) != shape:
            tk.Canvas.configure(self, cursor=shape)
        moved = block is not self._tip_block
        self._tip_block = block
        if stop != self.hot:
            self.hot = stop
            self.invalidate()
        if moved:
            self.tip.restart()

    def _tip_text(self) -> str:
        block = self._tip_block
        return self.agenda.details(block.item) if block is not None and block.item is not None and self._pressed is None and self.drag is None else ""

    def _tip_area(self) -> tuple[int, int, int, int]:
        block, (width, height) = self._tip_block, self.size()
        if block is None:
            return 0, 0, width, height
        down = self.head - self.offset if self.moving.blocks and block in self.moving.near(block.top, block.bottom) else 0
        left, right = max(0, block.left), min(width, block.right)
        top, bottom = max(self.head if down else 0, block.top + down), min(height, block.bottom + down)
        return round(left), round(top), round(right - left), max(1, round(bottom - top))

    def _press(self, event: tk.Event) -> None:
        self.agenda.close_day()
        self._held = self._pressed = None
        self._just_dragged = False
        if not self.enabled:
            return
        block, spot = self.at(event.x, event.y), self.view.where(event.x, event.y)
        if block is not None and block.item is None:
            self._held = block.stop
            return
        edge = self._edge(block, event.x, event.y) if block is not None else ""
        self._pressed = event.x, event.y, edge, block.item if block is not None else None, spot
        if block is not None and block.item is not None:
            self.agenda.choose_stop(block.stop, block.day)
        elif self.view.draggable:
            self.agenda.put_cursor(spot, extend=bool(event.state & 0x1))

    def _dragged(self, event: tk.Event) -> None:
        self._pointer = event.x, event.y
        if self.drag is None:
            if self._pressed is None or not self.enabled or not self.view.draggable:
                return
            x, y, edge, item, spot = self._pressed
            if max(abs(event.x - x), abs(event.y - y)) < self.px(4):
                return
            if not (self.agenda.can_change(item.event) if item is not None else self.agenda.state == "normal"):
                return
            whole = self.view.whole or (item.wide if item is not None else spot.whole)
            self.drag = _Drag((edge or "move") if item is not None else "create", self.view.where(x, y, whole), item)
            if item is not None and self._resource_view() is not None:
                self.drag.resource = self.agenda.column_of(item.event)
            self.tip.hide()
        self._follow_pointer()
        self._creep()

    def _follow_pointer(self) -> None:
        """The drag follows the pointer to where it is now."""
        drag = self.drag
        if drag is None:
            return
        spot = self.view.where(*self._pointer, drag.origin.whole)
        if drag.item is None:
            self.agenda.put_range(drag.origin, dataclasses.replace(spot, resource=drag.origin.resource))
            return
        days, slot = (spot.day - drag.origin.day).days, self.agenda.slot_minutes
        minutes = 0 if spot.whole else math.floor((spot.minute - drag.origin.minute) / slot + 0.5) * slot
        found = self.agenda.shifted(drag.item, drag.kind, days, minutes)
        resource = spot.resource if drag.kind == "move" and self._resource_view() is not None else drag.resource
        if found is not None and (found, resource) != ((drag.start, drag.end), drag.resource):
            began = drag.start is None
            (drag.start, drag.end), drag.resource = found, resource
            if began:
                self.invalidate()  # the event itself becomes pale
            else:
                self._draw_ghost()

    def _creep(self, delay: int = CREEP_MS) -> None:
        """Scroll while a drag of times is held at the upper or the lower edge."""
        if self._creeping or self.drag is None:
            return
        x, y = self._pointer
        width, height = self.size()
        near = self.px(12)
        step = 0 if self.drag.origin.whole else -1 if y < self.head + near else 1 if y > height - near else 0
        view = self._resource_view()
        side = 0 if view is None else -1 if x < view.gutter + near else 1 if x > view.right - near else 0
        moved = bool(side) and self.scroll_across(side * self.px(16))
        if step and self.scroll_by(step * self.px(12)) or moved:
            self._follow_pointer()
            self._creeping = True
            self._creep_due = time.monotonic() + delay / 1000
            look.later(self, self._creep_on, delay)

    def _creep_on(self) -> None:
        self._creeping = False
        late = max(0.0, time.monotonic() - self._creep_due)  # drawing takes longer than a step: leave time for everything else
        self._creep(min(SLOWEST_CREEP_MS, CREEP_MS + round(2000 * late)))

    def _release(self, event: tk.Event) -> None:
        held, self._held, self._pressed = self._held, None, None
        drag, self.drag = self.drag, None
        if drag is not None:
            self._just_dragged = True
            self.invalidate()
            if drag.item is None:
                self.agenda.create()
            elif drag.start is not None and drag.end is not None:
                resource = drag.resource if drag.kind == "move" and self._resource_view() is not None else _KEEP
                self.agenda.apply(drag.item, drag.kind, drag.start, drag.end, resource)
            return
        block = self.at(event.x, event.y)
        if held is not None and self.enabled and block is not None and block.stop == held:
            self.agenda.act(held)

    def _double(self, event: tk.Event) -> str:
        if self._just_dragged:  # the press before this one was not a click
            self._press(event)
            return "break"
        self._pressed = self._held = None
        if not self.enabled:
            return "break"
        block = self.at(event.x, event.y)
        if block is None:
            self.agenda.put_cursor(self.view.where(event.x, event.y))
            self.agenda.create()
        elif block.item is not None:
            self.agenda.act(block.stop)
        return "break"

    def cancel(self) -> bool:
        """Give up what the pointer is doing."""
        busy = self.drag is not None
        if busy and self.drag is not None and self.drag.item is None:
            self.agenda.put_cursor(self.drag.origin)
        self.drag = self._pressed = self._held = None
        if busy:
            self._just_dragged = True
            self.invalidate()
        return busy

    def _escape(self, _event: tk.Event) -> str | None:
        return "break" if self.cancel() or self.agenda.clear_choice() else None  # a dialog closes on the next one

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self.cancel()
            self._set_hot(None, None)


# -- the events of one day -------------------------------------------------------------------------


class _DayWindow(look.Popup):
    """The borderless window that lists all events of a day."""

    def __init__(self, agenda: Agenda, day: datetime.date, resource: Any = _KEEP) -> None:
        self.agenda = agenda
        super().__init__(agenda.board)
        self.panel = _DayPanel(self, agenda, day, resource)
        self.panel.pack(fill="both", expand=True)

    def open(self, left: int, top: int, width: int) -> None:
        """Show it over a place on the screen, moved so that all of it is on the screen."""
        wide, high = max(width, self.panel.px(240)), min(self.panel.wanted(), self.panel.px(360), self.winfo_screenheight())
        self.panel.configure(width=wide, height=high)
        self.update_idletasks()
        x, y = tooltips.keep_on_screen(self, left, top)
        self.panel.cover(x, y, wide, high)
        self.geometry(f"{wide}x{high}+{x}+{y}")
        self.deiconify()
        self.lift()
        self.panel.focus_force()

    def _pressed(self, event: tk.Event) -> None:
        if not str(event.widget).startswith(str(self)):
            self.close()

    def close(self) -> None:
        if self._closed:
            return
        had_keyboard = str(self.tk.call("focus")).startswith(str(self))
        super().close()
        if had_keyboard and look.alive(self.agenda.board):  # by force: the keyboard left with the window
            self.agenda.board.focus_force()


class _DayPanel(ctl.Control):
    """The heading (line 0), which leads to the day view, and one line for each event."""

    def __init__(self, window: _DayWindow, agenda: Agenda, day: datetime.date, resource: Any = _KEEP) -> None:
        self.window, self.agenda, self.day = window, agenda, day
        self.items = agenda.store.between(_midnight(day), _after(day))
        if resource is not _KEEP:  # the "more" line of one column
            self.items = [item for item in self.items if agenda.column_of(item.event) == resource]
        self.active, self.scrolled = 1 if self.items else 0, 0
        self.areas: list[overlay.Area] = []
        super().__init__(window)
        for key, step in (("Up", -1), ("Down", 1), ("Shift-Tab", -1), ("Tab", 1), ("Home", -FAR), ("End", FAR)):
            self.listen(f"<{key}>", lambda _event, step=step: self.move(step))
        for key in ("Return", "KP_Enter", "space"):
            self.listen(f"<{key}>", lambda _event: self.choose(self.active))
        self.listen("<Delete>", lambda _event: self.delete_event())
        self.listen("<Motion>", lambda event: self.point(self.row_at(event.y)))
        self.listen("<ButtonRelease-1>", lambda event: self.choose(self.row_at(event.y)))
        self.listen("<FocusOut>", lambda _event: look.later(self, self._left))
        for sequence in navigation.WHEEL:
            self.listen(sequence, self._wheel)

    @property
    def line(self) -> int:
        return max(self.px(28), self.font(0.9).metrics("linespace") + self.px(10))

    @property
    def top(self) -> int:
        return self.px(42)

    def wanted(self) -> int:
        return self.top + len(self.items) * self.line + self.px(8)

    def cover(self, x: int, y: int, width: int, height: int) -> None:
        self.areas = overlay.behind(self.agenda.winfo_toplevel(), x, y, width, height)
        self.invalidate()

    def _left(self) -> None:
        """Another window took the keyboard."""
        if not str(self.tk.call("focus")).startswith(str(self.window)):
            self.window.close()

    def _wheel(self, event: tk.Event) -> str:
        self.scroll(navigation._wheel_step(event) * self.line)
        return "break"

    def scroll(self, pixels: int) -> None:
        most = max(0, self.wanted() - self.winfo_height())
        self.scrolled = max(0, min(most, self.scrolled + pixels))
        self.invalidate()

    def row_at(self, y: int) -> int:
        """0 for the heading, the number of a line from 1, or -1."""
        if y < self.top:
            return 0
        row = (y - self.top + self.scrolled) // self.line + 1
        return row if row <= len(self.items) and y < self.winfo_height() else -1

    def point(self, row: int) -> None:
        if row >= 0 and row != self.active:
            self.active = row
            self.invalidate()

    def move(self, step: int) -> str:
        self.point(max(0, min(len(self.items), self.active + step)))
        if self.active:
            top = (self.active - 1) * self.line
            room = self.winfo_height() - self.top - self.px(8)
            self.scroll(min(0, top - self.scrolled) or max(0, top + self.line - self.scrolled - room))
        return "break"

    def choose(self, row: int) -> str:
        if row >= 0:
            agenda, day = self.agenda, self.day
            item = self.items[row - 1] if row else None
            self.window.close()
            if item is None:
                agenda.open_day_view(day)
            else:
                agenda.act(("event", item.event.id))
        return "break"

    def delete_event(self) -> str:
        if self.active:
            agenda, event = self.agenda, self.items[self.active - 1].event
            self.window.close()
            agenda.ask_delete(event)
        return "break"

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        p, agenda, side, small = palette, self.agenda, self.px(12), self.font(0.9)
        overlay.paint_behind(self, self.areas)
        self.round_rect(0, 0, width, height, self.px(8), fill=p["surface"], outline=p["border"], relief="raised" if self.classic else "")
        first = self.scrolled // self.line
        clock = max((small.measure(agenda.short_time(item, self.day)) for item in self.items), default=0) + self.px(10)
        for row in range(first, min(len(self.items), first + height // self.line + 2)):
            item, top = self.items[row], self.top + row * self.line - self.scrolled
            if top + self.line > height - self.px(4):
                break
            if top < self.top:
                continue
            if self.active == row + 1:
                self.round_rect(self.px(5), top, width - self.px(5), top + self.line, self.px(6), fill=p["surface_alt"])
            strip, middle = agenda.board.tone(item.event.colour)[2], top + self.line / 2
            self.create_rectangle(side, top + self.px(6), side + self.px(3), top + self.line - self.px(6), fill=strip, width=0)
            left = side + self.px(10)
            self.create_text(left, middle, text=agenda.short_time(item, self.day), font=small, fill=p["text_muted"], anchor="w")
            title = agenda.board.fit(small, item.event.title or agenda.texts["untitled"], width - left - clock - self.px(12))
            self.create_text(left + clock, middle, text=title, font=small, fill=p["text"], anchor="w")
        if self.active == 0:
            self.round_rect(self.px(5), self.px(5), width - self.px(5), self.top - self.px(5), self.px(6), fill=p["surface_alt"])
        name = f"{calendar.day_name[self.day.weekday()]} {self.day.day} {calendar.month_name[self.day.month]}"
        self.create_text(side, self.top / 2, text=ctl.fit_text(self.font(weight="bold"), name, width - 2 * side - self.px(20)), font=self.font(weight="bold"), fill=p["text"], anchor="w")
        self.chevron(width - side - self.px(4), self.top / 2, p["text_muted"], "right")
        if self.scrolled < self.wanted() - height:
            self.chevron(width / 2, height - self.px(6), p["text_muted"], "down", 3)


# -- the bar above ----------------------------------------------------------------------------------


class _Arrow(press.IconButton):
    """Not in the Tab order: Page Up and Page Down do the same."""

    focusable = False


class _Header(tk.Frame):
    """Today, previous, next, the title of the period and the choice of the view."""

    def __init__(self, agenda: Agenda) -> None:
        super().__init__(agenda, borderwidth=0, highlightthickness=0)
        self.agenda = agenda
        texts, gap = agenda.texts, look.px(self, 8)
        self.today = press.Button(self, texts["today"], agenda.today)
        self.back = _Arrow(self, "chevron_left", agenda.previous, tooltip=texts["previous"])
        self.on = _Arrow(self, "chevron_right", agenda.next, tooltip=texts["next"])
        self.title = tk.Label(self, anchor="w", borderwidth=0, width=1)  # it takes the room that is left, not what its text wants
        self.choice = buttons.ButtonGroup(self, [texts[name] for name in agenda.views], value=texts[agenda.view])
        self.choice.on_change = lambda text: self._picked(text)
        self.short = press.Button(self, texts[agenda.view], self._open_menu, icon="chevron_down", icon_side="right")
        self.menu = navigation.PopupMenu(self.short)
        self.today.pack(side="left")
        self.back.pack(side="left", padx=(gap, 0))
        self.on.pack(side="left")
        self.title.pack(side="left", fill="x", expand=True, padx=(gap, gap))
        self._text, self._compact = "", None
        self.bind("<Configure>", lambda _event: self.fit())
        self.title.bind("<Configure>", lambda _event: self._show_title())

    def _picked(self, text: str) -> None:
        name = next((name for name in self.agenda.views if self.agenda.texts[name] == text), "")
        if name:
            self.agenda.view = name

    def _open_menu(self) -> None:
        agenda = self.agenda
        self.menu.items = [navigation.MenuItem(agenda.texts[name], lambda name=name: setattr(agenda, "view", name), checked=name == agenda.view) for name in agenda.views]
        self.menu.open("right")

    def relabel(self) -> None:
        texts = self.agenda.texts
        self.today.text, self.back.tooltip, self.on.tooltip = texts["today"], texts["previous"], texts["next"]
        place = self.choice.pack_info() if self.choice.winfo_manager() else None
        self.choice.destroy()  # its texts cannot change
        self.choice = buttons.ButtonGroup(self, [texts[name] for name in self.agenda.views], value=texts[self.agenda.view], state=self._state())
        self.choice.on_change = lambda text: self._picked(text)
        if place is not None:
            self.choice.pack(side="right", before=self.title)
        self.refresh()

    def _state(self) -> str:
        return "disabled" if not self.agenda.enabled else "normal"

    def refresh(self) -> None:
        agenda, background = self.agenda, look.behind(self.agenda)
        tk.Frame.configure(self, background=background)
        palette = look.colours(self)
        self.title.configure(background=background, foreground=palette["text" if agenda.enabled else "text_disabled"], font=look.font(self, factor=1.2, weight="bold"))
        for part in (self.today, self.back, self.on, self.choice, self.short):
            part.configure(state=self._state())
            part.invalidate()
        self.short.text = agenda.texts[agenda.view]
        self.choice.value = agenda.texts[agenda.view]
        self._text = agenda.title
        self.fit()
        self._show_title()

    def fit(self) -> None:
        """Show all views when there is room for them, else a button with a menu."""
        font = look.font(self)
        views = len(self.agenda.views)
        wide = views * (max(font.measure(self.agenda.texts[name]) for name in self.agenda.views) + look.px(self, 20)) + look.px(self, 6)
        if int(self.choice.cget("width")) != wide or int(self.choice.cget("height")) != look.px(self, 34):
            self.choice.configure(width=wide, height=look.px(self, 34))
        rest = sum(part.winfo_reqwidth() for part in (self.today, self.back, self.on)) + look.px(self, 24)
        compact = self.winfo_width() > 1 and self.winfo_width() < rest + wide + look.px(self, 190)
        if compact == self._compact:
            return
        self._compact = compact
        for part in (self.choice, self.short):
            part.pack_forget()
        if views > 1:
            (self.short if compact else self.choice).pack(side="right", before=self.title)

    def _show_title(self) -> None:
        shown = ctl.fit_text(look.font(self, factor=1.2, weight="bold"), self._text, self.title.winfo_width() - 2) if self.title.winfo_width() > 1 else self._text
        if str(self.title.cget("text")) != shown:
            self.title.configure(text=shown)


# -- the widget --------------------------------------------------------------------------------------


def long_date(day: datetime.date) -> str:
    return f"{calendar.day_name[day.weekday()]}, {day.day} {calendar.month_name[day.month]} {day.year}"


def _zone(tz: Any) -> datetime.tzinfo | None:
    if tz is None or isinstance(tz, datetime.tzinfo):
        return tz
    try:
        return zoneinfo.ZoneInfo(tz)
    except (TypeError, ValueError, OSError, zoneinfo.ZoneInfoNotFoundError):
        raise ValueError(f"tz must be a tzinfo or the name of a timezone that this computer knows, not {tz!r}") from None


class Agenda(look.StateOption, tk.Frame):
    """A calendar with events. See the module text.

    ``state`` is ``normal``, ``readonly`` (events can be looked at and opened, not created, moved or deleted) or
    ``disabled``. The callbacks are attributes that can be set at any time:

    ``on_create(start, end)`` asks for a new event, ``on_open(event)`` for the details of one, ``on_delete(event)`` for
    its removal. ``on_move(event, start, end)`` runs before an event is moved or resized; False refuses, else the
    agenda stores the new times. ``on_select(event)`` gets the selected event or None, ``on_range(start, end)`` the
    new range on show. ``on_scope(event, action)`` is asked before the user moves, resizes or deletes an occurrence of a
    series and answers ``this``, ``following``, ``all`` or None to give up; ``on_series(put, removed)`` then gets the
    events that were stored and the ids that were taken out."""

    STATES = ("normal", "readonly", "disabled")

    def __init__(self, master: tk.Misc, events: Iterable[Event] = (), view: str = "week", date: Any = None, first_weekday: int = 0,
                 day_start: int = 8, day_end: int = 18, slot_minutes: int = 30, work_days: Iterable[int] = (0, 1, 2, 3, 4),
                 views: Iterable[str] = VIEWS, show_header: bool = True, all_day_limit: int = 3, time_format: str = "%H:%M", tz: Any = None,
                 source: Callable[[Moment, Moment], Iterable[Event]] | None = None, texts: dict[str, str] | None = None,
                 on_create: Callable[[Moment, Moment], Any] | None = None, on_open: Callable[[Event], Any] | None = None,
                 on_move: Callable[[Event, Moment, Moment], Any] | None = None, on_delete: Callable[[Event], Any] | None = None,
                 on_select: Callable[[Event | None], Any] | None = None, on_range: Callable[[Moment, Moment], Any] | None = None,
                 state: str = "normal", on_scope: Callable[[Event, str], Any] | None = None,
                 on_series: Callable[[list[Event], list[Any]], Any] | None = None, resources: Iterable[Resource] = (), **options: Any) -> None:
        self._check_state(state)
        self.views = tuple(views)
        offered = VIEWS + RESOURCE_VIEWS
        if not self.views or len(set(self.views)) != len(self.views) or any(name not in offered for name in self.views):
            raise ValueError(f"views must be different names out of {', '.join(offered)}, not {self.views!r}")
        self._view = self._check_view(view)
        self._first = pickers._check_weekday(first_weekday)
        self.day_start, self.day_end = ctl.whole(day_start, "day_start", 0, 23), ctl.whole(day_end, "day_end", 1, 24)
        if self.day_start >= self.day_end:
            raise ValueError(f"day_end must be after day_start ({self.day_start}), not {day_end!r}")
        self.slot_minutes = ctl.whole(slot_minutes, "slot_minutes", 5, 60)
        if 60 % self.slot_minutes:
            raise ValueError(f"slot_minutes must divide an hour evenly, not {slot_minutes!r}")
        self.work_days = frozenset(ctl.whole(day, "work_days", 0, 6) for day in work_days)
        if not self.work_days:
            raise ValueError("work_days must hold at least one day from 0 (Monday) to 6 (Sunday)")
        self.all_day_limit = ctl.whole(all_day_limit, "all_day_limit", 1, 20)
        pickers.check_date_format("time", time_format)
        self.time_format = time_format
        self._texts = self._check_texts(texts)
        self.store = _Store(_zone(tz))
        for name, call in (("source", source), ("on_create", on_create), ("on_open", on_open), ("on_move", on_move), ("on_delete", on_delete),
                           ("on_select", on_select), ("on_range", on_range), ("on_scope", on_scope), ("on_series", on_series)):
            press.handler(call, name)
        self.on_create, self.on_open, self.on_move, self.on_delete = on_create, on_open, on_move, on_delete
        self.on_select, self.on_range = on_select, on_range
        self.on_scope: Callable[[Event, str], Any] | None = on_scope
        self.on_series: Callable[[list[Event], list[Any]], Any] | None = on_series
        self._resources: tuple[Resource, ...] = ()
        self._target: Any = None  # the resource a callback is about
        self._scope: str | None = None  # while a callback hears of a change to an occurrence
        self._moved_to: Any = None
        self._source = source
        now = self.store.clock.now()
        self._date = self._day_of(date) if date is not None else now.date()
        self.current: Stop | None = None
        self._cursor = _Spot(self._date, self.day_start * 60, self._view in ("month", "agenda"))
        self._anchor = self._cursor
        self._explicit = False  # the user chose a range: it shows without the keyboard focus too
        self._changes = 0
        self._visible: tuple[Any, list[_Item]] = (None, [])
        self._plain: dict[str, str] = {}
        self._popup: _DayWindow | None = None
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=0, **options)
        self._init_state(state)
        self._resources = self._check_resources(resources)
        events = list(events)
        if source is not None and events:
            raise ValueError("events must be empty when there is a source")
        self._check_colours(events)
        self.store.replace(events)
        self.board = _Board(self, "disabled" if state == "disabled" else "normal")
        self.header = _Header(self)
        self.board.pack(side="bottom", fill="both", expand=True)
        self._show_header = False
        self.show_header = show_header
        look.follow(self, self._restyle)
        self._settle_cursor()
        if source is not None:
            self._load()
        self._restyle()

    # -- checks

    def _check_view(self, view: Any) -> str:
        if view not in self.views:
            raise ValueError(f"view must be one of {', '.join(self.views)}, not {view!r}")
        return str(view)

    @staticmethod
    def _check_texts(texts: dict[str, str] | None) -> dict[str, str]:
        unknown = [name for name in texts or {} if name not in TEXTS]
        if unknown:
            raise ValueError(f"texts has the unknown name {unknown[0]!r}; the names are {', '.join(TEXTS)}")
        found = {**TEXTS, **{name: str(text) for name, text in (texts or {}).items()}}
        if len({found[name] for name in VIEWS + RESOURCE_VIEWS}) != len(VIEWS + RESOURCE_VIEWS):
            raise ValueError("texts must give every view a different name")
        return found

    def _day_of(self, value: Any) -> datetime.date:
        if isinstance(value, datetime.datetime):
            value = self.store.clock.wall(value)
        day = pickers.as_date(value)
        if day is None:
            raise ValueError(f"date must be a date, a datetime or text like 2030-12-31, not {value!r}")
        return day

    def plain_colour(self, colour: str) -> str:
        """An event's colour as ``#rrggbb``."""
        if colour not in self._plain:
            self._plain[colour] = pickers.as_colour(self, colour)
        return self._plain[colour]

    def _check_colours(self, events: Iterable[Any]) -> None:
        for event in events:
            if isinstance(event, Event) and event.colour not in ("", *ROLES):
                self.plain_colour(event.colour)

    # -- resources

    def _check_resources(self, resources: Iterable[Any]) -> tuple[Resource, ...]:
        found = tuple(resources or ())
        for resource in found:
            if not isinstance(resource, Resource):
                raise ValueError(f"resources must hold Resource objects, not {resource!r}")
            if resource.colour not in ("", *ROLES):
                self.plain_colour(resource.colour)
        if len({resource.id for resource in found}) != len(found):
            raise ValueError("resources must have different ids")
        return found

    @property
    def resources(self) -> list[Resource]:
        """The resources from left to right in the views by resource. Set a list to replace them."""
        return list(self._resources)

    @resources.setter
    def resources(self, resources: Iterable[Resource]) -> None:
        self._resources = self._check_resources(resources)
        self.board.cancel()
        self.close_day()
        self._settle_cursor()
        self._options_changed()

    def column_of(self, event: Event) -> Any:
        """The id of the resource whose column an event is in; None without one, or with one that is not listed."""
        return event.resource if any(resource.id == event.resource for resource in self._resources) else None

    @property
    def cursor_resource(self) -> Any:
        """The resource of the column with the cursor, in the views by resource."""
        return self._cursor.resource

    @property
    def target_resource(self) -> Any:
        """While ``on_create`` or ``on_move`` is called from a view by resource: the resource of the column (None for the
        one without). Else None."""
        return self._target

    # -- texts

    @property
    def texts(self) -> dict[str, str]:
        """The words of the agenda by name. Set a dict with the ones to replace, for another language."""
        return dict(self._texts)

    @texts.setter
    def texts(self, texts: dict[str, str]) -> None:
        self._texts = self._check_texts({**self._texts, **texts})
        self.header.relabel()
        self._options_changed()

    def clock_text(self, time: Moment | datetime.time) -> str:
        if isinstance(time, datetime.datetime):
            time = time.time()  # strftime of a date before year 1000 differs between systems
        return time.strftime(self.time_format)

    def span_text(self, start: Moment | datetime.time, end: Moment | datetime.time) -> str:
        first, last = self.clock_text(start), self.clock_text(end)
        return first if start == end else f"{first} \u2013 {last}"

    def short_time(self, item: _Item, day: datetime.date) -> str:
        """The start on its first day, else that it goes on."""
        if item.event.all_day or item.first < day.toordinal() < item.last:
            return self._texts["all_day"]
        return self.clock_text(item.start) if item.first == day.toordinal() else f"\u2013 {self.clock_text(item.finish)}"

    def details(self, item: _Item) -> str:
        """The text of the tooltip."""
        event = item.event
        first, last = (f"{calendar.day_abbr[day.weekday()]} {day.day} {calendar.month_abbr[day.month]} {day.year}"
                       for day in (datetime.date.fromordinal(item.first), datetime.date.fromordinal(item.last)))
        if event.all_day:
            days = first if first == last else f"{first} \u2013 {last}"
            when = f"{days}, {self._texts['all_day']}"
        elif item.first == item.last:
            when = f"{first}, {self.span_text(item.start, item.finish)}"
        else:
            finish = item.finish.date()
            when = (f"{first}, {self.clock_text(item.start)} \u2013 {calendar.day_abbr[finish.weekday()]} {finish.day} {calendar.month_abbr[finish.month]} {finish.year}, "
                    f"{self.clock_text(item.finish)}")
        repeats = self._texts["repeats"] if self.store.series_of(event.id) is not None else ""
        parts = [event.title or self._texts["untitled"], when, event.location, repeats]
        return "\n".join(part if len(part) <= 1000 else part[:1000] + "\u2026" for part in parts if part)

    @property
    def title(self) -> str:
        """The period on show in words, as in the header."""
        return self.board.view.title(self._date)

    # -- the period

    def now(self) -> Moment:
        return self.store.clock.now()

    @property
    def view(self) -> str:
        """``day``, ``work_week``, ``week``, ``month`` or ``agenda`` (the list)."""
        return self._view

    @view.setter
    def view(self, view: str) -> None:
        self._check_view(view)
        if view == self._view:
            return
        self.board.cancel()
        timed = isinstance(self.board.view, _Times)
        self._view = view
        whole = view in ("month", "agenda")
        self._cursor = self._anchor = _Spot(self._cursor.day, self.day_start * 60 if self._cursor.whole else self._cursor.minute, whole, self._cursor.resource)
        if not timed or whole:
            self.board.pending = "work"
        self._show_period(self._cursor.day)

    @property
    def date(self) -> datetime.date:
        """The day that decides which period is on show."""
        return self._date

    @date.setter
    def date(self, day: Any) -> None:
        self.go_to(day)

    @property
    def first_weekday(self) -> int:
        """0 for Monday to 6 for Sunday."""
        return self._first

    @first_weekday.setter
    def first_weekday(self, value: int) -> None:
        self._first = pickers._check_weekday(value)
        self._show_period(self._date)

    @property
    def show_header(self) -> bool:
        return self._show_header

    @show_header.setter
    def show_header(self, show: bool) -> None:
        if bool(show) != self._show_header:
            self._show_header = bool(show)
            if show:
                self.header.pack(side="top", fill="x", pady=(0, look.px(self, 12)), before=self.board)  # first: it keeps its room in a small window
            else:
                self.header.pack_forget()

    @property
    def visible_range(self) -> tuple[Moment, Moment]:
        """The midnight before the first day on show and the midnight after the last one."""
        low, high = self._range()
        return self.store.clock.moment(low), self.store.clock.moment(high)

    def _range(self) -> tuple[Moment, Moment]:
        days = [day for day in self.board.view.days(self._date) if day is not None]
        return _midnight(days[0]), _after(days[-1])

    def go_to(self, date: Any) -> None:
        """Show the period with ``date``: a date, text like 2030-12-31, or a datetime, which is also scrolled to."""
        day = self._day_of(date)
        minute = self._cursor.minute
        if isinstance(date, datetime.datetime):
            wall = self.store.clock.wall(date)
            minute = wall.hour * 60 + wall.minute
            self.board.pending = minute
        self._cursor = self._anchor = _Spot(day, minute // self.slot_minutes * self.slot_minutes, self._cursor.whole, self._cursor.resource)
        self._explicit = False
        self._show_period(day)

    def today(self) -> None:
        """Show the period with the present day."""
        self.go_to(self.now().date())

    def next(self) -> None:
        """Show the next day, week or month."""
        self._turn(1)

    def previous(self) -> None:
        """Show the day, week or month before."""
        self._turn(-1)

    def _turn(self, by: int) -> None:
        try:
            day = self.board.view.step(self._date, by)
        except OverflowError:
            return  # the first or the last period there is
        self.go_to(day)

    def _show_period(self, day: datetime.date) -> None:
        self.board.cancel()
        self.close_day()
        before = self._visible_key()
        self._date = day
        self._settle_cursor()
        if self._view == "agenda":
            self.board.pending = day
        changed = self._visible_key()[:3] != before[:3]
        try:
            if self._source is not None and changed:
                self._load()
        finally:  # a source that fails leaves the new period empty, and the header right
            self._keep_current()
            self.header.refresh()
            self.board.invalidate()
        if self.on_range is not None and changed:
            self.on_range(*self.visible_range)

    def _settle_cursor(self) -> None:
        """Put the cursor on a day of the period (a Saturday is not in the work week)."""
        days = [day for day in self.board.view.days(self._date) if day is not None]
        if self._cursor.day not in days:
            day = next((day for day in reversed(days) if day <= self._cursor.day), days[0])
            self._cursor = self._anchor = dataclasses.replace(self._cursor, day=day)
        if self._view in RESOURCE_VIEWS:
            listed = [resource.id for resource in self._resources]
            if self._cursor.resource not in listed and listed:
                self._cursor = self._anchor = dataclasses.replace(self._cursor, resource=listed[0])

    # -- the events

    @property
    def version(self) -> tuple[int, int, int]:
        return self.store.version, self._changes, self._first

    def _options_changed(self) -> None:
        self._changes += 1
        self.board.invalidate()

    def _visible_key(self) -> tuple[Any, ...]:
        return (*self._range(), self._view, self.store.version)

    def visible_items(self) -> list[_Item]:
        """The events of the period, looked up once for each period and change."""
        key = self._visible_key()
        if self._visible[0] != key:
            self._visible = key, self.store.between(*self._range())
        return self._visible[1]

    @property
    def events(self) -> list[Event]:
        """All events in order of their start (with a ``source``: those it gave last). Set a list to replace them."""
        return [item.event for item in self.store.ordered()]

    @events.setter
    def events(self, events: Iterable[Event]) -> None:
        if self._source is not None:
            raise ValueError("events cannot be set while there is a source: use refresh()")
        events = list(events)
        self._check_colours(events)
        self.store.replace(events)
        self._events_changed()

    @property
    def source(self) -> Callable[[Moment, Moment], Iterable[Event]] | None:
        """``source(start, end)`` returns the events of a range. Setting it takes the place of all events; None empties
        the agenda."""
        return self._source

    @source.setter
    def source(self, source: Callable[[Moment, Moment], Iterable[Event]] | None) -> None:
        self._source = press.handler(source, "source")
        self.store.replace(())
        self.refresh()

    def refresh(self) -> None:
        """Ask the source again and draw."""
        try:
            if self._source is not None:
                self._load()
        finally:
            self._events_changed()

    def _load(self) -> None:
        assert self._source is not None
        low, high = self.visible_range
        self.store.replace(())
        events = list(self._source(low, high))
        self._check_colours(events)
        self.store.replace(events)

    def get(self, key: Any) -> Event | None:
        """The event or the occurrence with this id, or None."""
        item = self.store.item(key)
        return item.event if item is not None else None

    def series_of(self, event: Any) -> Event | None:
        """The series that an occurrence (or its id) belongs to; None for an event that is not one."""
        return self.store.series_of(self._known(event).id)

    @property
    def scope(self) -> str | None:
        """While ``on_move`` or ``on_delete`` is called for an occurrence: ``this``, ``following`` or ``all``. Else None."""
        return self._scope

    def _known(self, key: Any) -> Event:
        key = key.id if isinstance(key, Event) else key
        found = self.get(key)
        if found is None:
            raise ValueError(f"id must belong to an event of the agenda, not {key!r}")
        return found

    def add(self, event: Event) -> Event:
        """Add an event with a new id."""
        if not isinstance(event, Event):
            raise ValueError(f"event must be an Event, not {event!r}")
        if self.get(event.id) is not None:
            raise ValueError(f"id must be new, {event.id!r} belongs to an event of the agenda")
        self._put(event)
        return event

    def update(self, event: Any = None, scope: str | None = None, **changes: Any) -> Event | None:  # type: ignore[override]
        """Put ``event`` in the place of the one with its id, or change fields: ``update(id, title="New")``. Without
        arguments it is the method of every Tk widget and handles the waiting events. For an occurrence of a series,
        ``scope`` is ``this`` (the default), ``following`` or ``all``, and the new times are those of the occurrence."""
        if event is None and scope is None and not changes:
            super().update()
            return None
        known = self._known(event)
        made = event if isinstance(event, Event) else known
        if changes:
            unknown = [name for name in changes if name not in Event.__dataclass_fields__ or name == "id"]
            if unknown:
                raise ValueError(f"changes has the name {unknown[0]!r}, which is not a field that can change")
            made = dataclasses.replace(made, **changes)
        scope = self._check_scope(known.id, scope)
        if scope is None:
            self._put(made)
            return made
        whole = self.store.series_of(known.id)
        assert whole is not None
        found = series.change(whole, known, made, scope, self.events)
        if found is None:
            raise ValueError(f"the rule {whole.repeat.text} of event {whole.id!r} cannot say the new day for more than one occurrence")
        self._store(found)
        return self.get(found.key)

    def _check_scope(self, key: Any, scope: str | None) -> str | None:
        """The scope of a change to ``key``: None for a plain change of a stored event."""
        if scope is not None and scope not in SCOPES:
            raise ValueError(f"scope must be one of {', '.join(SCOPES)}, not {scope!r}")
        if self.store.series_of(key) is not None:
            return scope or self._scope or "this"
        stored = self.store.items[key].event
        if scope is not None and not (scope == "all" and stored.repeat is not None):
            raise ValueError(f"scope goes with an occurrence of a series, and event {key!r} is not one")
        return None

    def _store(self, outcome: series.Outcome) -> None:
        """Put in what a change to a series made, all of it or nothing."""
        self._check_colours(outcome.put)
        events = {item.event.id: item.event for item in self.store.items.values()}
        for key in outcome.removed:
            events.pop(key, None)
        events.update((event.id, event) for event in outcome.put)
        chosen = self.current
        self.store.replace(events.values())
        if chosen is not None and chosen[0] == "event" and self.store.item(chosen[1]) is None and outcome.key is not None:
            self.current = ("event", outcome.key)  # the same occurrence under its new id
        self._events_changed()

    def _put(self, event: Event) -> None:
        self._check_colours([event])
        self.store.put(event)
        self._events_changed()

    def remove(self, event: Any, scope: str | None = None) -> Event:
        """Take out an event, given as an ``Event`` or its id, and return it. For an occurrence of a series, ``scope``
        is ``this``, ``following`` or ``all``; left out, it is the one the user's deletion was asked for, else ``this``."""
        known = self._known(event)
        scope = self._check_scope(known.id, scope)
        if scope is None:
            self.store.remove(known.id)
            self._events_changed()
            return known
        whole = self.store.series_of(known.id)
        assert whole is not None
        found = series.delete(whole, known, scope, self.events)
        by_user = self._scope is not None
        self._store(found)
        if by_user and self.on_series is not None:
            self.on_series(found.put, found.removed)
        return known

    def _events_changed(self) -> None:
        drag = self.board.drag
        if drag is not None and drag.item is not None and self.store.item(drag.item.event.id) is not drag.item:
            self.board.cancel()  # what is dragged is not what it was
        self.close_day()
        self._keep_current()
        self.board.invalidate()

    def _keep_current(self) -> None:
        """An event that is gone or in another period is no longer selected."""
        if self.current is None:
            return
        kind, key = self.current
        low, high = self._range()
        item = self.store.item(key) if kind == "event" else None
        if item is None or item.start >= high or not (item.end > low or item.start >= low):
            self._set_current(None)

    # -- the selection

    @property
    def selected(self) -> Event | None:
        """The selected event."""
        return self.get(self.current[1]) if self.current is not None and self.current[0] == "event" else None

    @property
    def selection(self) -> tuple[Moment, Moment]:
        """The start and the end of the range at the cursor, which Enter gives to ``on_create``."""
        start, end, _whole = self._span()
        return self.store.clock.moment(start), self.store.clock.moment(end)

    def select(self, event: Any) -> None:
        """Select an event (an ``Event`` or its id) and show it, or None for no event."""
        if event is None:
            self._set_current(None)
            return
        item = self._shown_item(event)
        low, high = self._range()
        if item.start >= high or not (item.end > low or item.start >= low):
            self.go_to(item.start.date())
        self.choose_stop(("event", item.event.id))

    def _shown_item(self, event: Any) -> _Item:
        """The item to show for an event: for a series, its first occurrence on show, else its first one."""
        event = self._known(event)
        if event.repeat is None:
            item = self.store.item(event.id)
            assert item is not None
            return item
        mine = [item for item in self.visible_items() if isinstance(item.event.id, Occurrence) and item.event.id.series == event.id]
        if mine:
            return mine[0]
        first = next(iter(event.repeat.occurrences(series.first_start(event))), None)
        item = None if first is None else self.store.item(Occurrence(event.id, first))
        if item is None:
            raise ValueError(f"the series {event.id!r} has no occurrence")
        return item

    def _set_current(self, stop: Stop | None) -> None:
        if stop == self.current:
            return
        before, self.current = self.selected, stop
        self.board.invalidate()
        if self.on_select is not None and self.selected is not before:
            self.on_select(self.selected)

    def choose_stop(self, stop: Stop, day: datetime.date | None = None) -> None:
        """Select an event or a "more" line; the cursor goes there too and it scrolls into view."""
        board = self.board
        board.arrange()
        blocks = [block for layer in (board.fixed, board.moving) for block in layer.blocks if block.stop == stop]
        block = next((block for block in blocks if block.day == day), blocks[0] if blocks else None)
        if block is not None:
            minute = self._cursor.minute
            if block.item is not None and not block.item.wide:
                minute = 0 if block.item.first < block.day.toordinal() else block.item.start.hour * 60 + block.item.start.minute
            resource = block.column[1] if block.column is not None else self._cursor.resource
            self._cursor = self._anchor = _Spot(block.day, minute // self.slot_minutes * self.slot_minutes, board.view.whole or block.item is not None and block.item.wide, resource)
            if day is None and block in board.moving.near(block.top, block.bottom):
                board.reveal(block.top, block.bottom)
            if block.column is not None and day is None:
                board.view.show_column(*block.column)  # type: ignore[attr-defined]
        self._explicit = False
        self._set_current(stop)
        board.invalidate()

    def clear_choice(self) -> bool:
        """Forget the selected event and the range; whether there was one."""
        had = self.current is not None or self._explicit and self._anchor != self._cursor
        self._anchor, self._explicit = self._cursor, False
        self._set_current(None)
        self.board.invalidate()
        return had

    def put_cursor(self, spot: _Spot, extend: bool = False) -> None:
        spot = dataclasses.replace(spot, minute=int(spot.minute) // self.slot_minutes * self.slot_minutes)
        self.put_range(self._anchor if extend and self._anchor.whole == spot.whole else spot, spot)

    def put_range(self, anchor: _Spot, cursor: _Spot) -> None:
        self._anchor, self._cursor = (dataclasses.replace(spot, minute=int(spot.minute) // self.slot_minutes * self.slot_minutes) for spot in (anchor, cursor))
        self._explicit = True
        self._set_current(None)
        self.board.invalidate()

    def _span(self) -> tuple[Moment, Moment, bool]:
        first, last = sorted((self._anchor, self._cursor), key=lambda spot: (spot.day, spot.minute))
        if self._cursor.whole:
            return _midnight(first.day), _after(last.day), True
        ends = last.minute + self.slot_minutes
        return (_midnight(first.day) + datetime.timedelta(minutes=first.minute),
                _after(last.day) if ends >= DAY_MINUTES else _midnight(last.day) + datetime.timedelta(minutes=ends), False)

    def chosen_range(self) -> tuple[Moment, Moment, bool] | None:
        """What to mark: nothing while an event is selected or the user is somewhere else."""
        return self._span() if self.current is None and (self._explicit or self.board.focused) else None

    # -- changing events

    def can_change(self, event: Event) -> bool:
        return self.state == "normal" and event.editable

    def shifted(self, item: _Item, kind: str, days: int, minutes: float) -> tuple[Moment, Moment] | None:
        """The start and the end on the wall after moving the event (``move``) or one end (``start``, ``end``). Minutes
        go to the next slot. None past the ends of the calendar."""
        slot = datetime.timedelta(minutes=self.slot_minutes)

        clock = self.store.clock

        def shown(moment: Moment) -> Moment:
            return clock.wall(clock.moment(moment))

        def move(moment: Moment) -> Moment:
            moved = moment + datetime.timedelta(days=days)
            if minutes:
                moved += datetime.timedelta(minutes=minutes)
                midnight = _midnight(moved.date())
                moved = midnight + math.floor((moved - midnight) / slot + 0.5) * slot
            moved = moved.replace(fold=moment.fold)
            while minutes < 0 and shown(moved) != moved:  # an hour left out in spring counts as the one after it: go on to the one before
                moved -= slot
            return moved

        step = slot if minutes else ONE_DAY
        try:
            if kind == "move":
                start = move(item.start)
                return start, start.replace(fold=0) + (item.end - item.start)
            start, end = item.start, item.end
            if kind == "end":
                end = move(end)
                if end <= start and end != item.end:
                    end = shown(start + slot) if minutes else end + ((start - end) // step + 1) * step
            else:
                start = move(start)
                if start >= end and start != item.start:
                    start = end - slot if minutes else start - ((start - end) // step + 1) * step
            return start, end
        except OverflowError:
            return None

    def _new_times(self, item: _Item, kind: str, start: Moment, end: Moment) -> tuple[Moment, Moment] | None:
        """Wall times as times for the event, in its own timezone. A moved event keeps its real length when the clocks
        change in between."""
        event, clock = item.event, self.store.clock
        if event.all_day:
            return start.replace(tzinfo=event.start.tzinfo), end.replace(tzinfo=event.end.tzinfo)
        if not clock.aware:
            return start, end
        try:
            if kind == "move":
                first = clock.moment(start)
                return (first.astimezone(event.start.tzinfo),
                        (_instant(first) + (_instant(event.end) - _instant(event.start))).astimezone(event.end.tzinfo))
            if kind == "start":
                first = clock.moment(start).astimezone(event.start.tzinfo)
                return (first, event.end) if _instant(first) <= _instant(event.end) else None
            last = clock.moment(end)
            if _instant(last) < _instant(event.start):  # the hour that comes twice: the second one is meant
                last = clock.moment(end.replace(fold=1))
            return (event.start, last.astimezone(event.end.tzinfo)) if _instant(last) >= _instant(event.start) else None
        except OverflowError:
            return None

    def apply(self, item: _Item, kind: str, start: Moment, end: Moment, resource: Any = _KEEP) -> bool:
        """Ask ``on_move`` and store the new times, and the resource when one is given; whether the event changed."""
        event = item.event
        if resource is _KEEP or resource == self.column_of(event):
            resource = event.resource
        if (start, end) == (item.start, item.end):
            if resource == event.resource:
                return False
            times: tuple[Moment, Moment] | None = (event.start, event.end)
        else:
            times = self._new_times(item, kind, start, end)
        if times is None:
            return False
        if self.store.series_of(event.id) is not None:
            return self._apply_series(event, "move" if kind == "move" else "resize", times, resource)
        if not self._ask_move(event, times, resource):
            return False
        if not look.alive(self) or self.get(event.id) is not event:
            return False  # the program closed the window, or has put another version there itself
        self.store.put(dataclasses.replace(event, start=times[0], end=times[1], resource=resource))
        self._moved_to = event.id
        self._events_changed()
        return True

    def _ask_scope(self, event: Event, action: str) -> str | None:
        """What the user's change to an occurrence means; None when the program gives up, or changed it meanwhile."""
        scope = "this" if self.on_scope is None else self.on_scope(event, action)
        if scope is None or not look.alive(self) or self.get(event.id) is not event:
            return None
        if scope not in SCOPES:
            raise ValueError(f"on_scope must return one of {', '.join(SCOPES)} or None, not {scope!r}")
        return str(scope)

    def _ask_move(self, event: Event, times: tuple[Moment, Moment], resource: Any) -> bool:
        """Whether ``on_move`` lets the change through."""
        if self.on_move is None:
            return True
        self._target = resource if self._view in RESOURCE_VIEWS else None
        try:
            return self.on_move(event, *times) is not False
        finally:
            self._target = None

    def _apply_series(self, event: Event, action: str, times: tuple[Moment, Moment], resource: Any) -> bool:
        scope = self._ask_scope(event, action)
        whole = None if scope is None else self.store.series_of(event.id)
        if scope is None or whole is None:
            return False
        found = series.change(whole, event, dataclasses.replace(event, start=times[0], end=times[1], resource=resource), scope, self.events)
        if found is None:
            return False  # the rule of the series cannot say that day for more than one
        self._scope = scope
        try:
            if not self._ask_move(event, times, resource):
                return False
        finally:
            self._scope = None
        if not look.alive(self) or self.get(event.id) is not event:
            return False
        self._moved_to = found.key
        self._store(found)
        if self.on_series is not None:
            self.on_series(found.put, found.removed)
        return True

    def create(self) -> None:
        if self.state == "normal" and self.on_create is not None:
            self._target = self._cursor.resource if self._view in RESOURCE_VIEWS else None
            try:
                self.on_create(*self.selection)
            finally:
                self._target = None

    def act(self, stop: Stop) -> None:
        """What a click on a day or a "more" line does, or a double click on an event."""
        kind, key = stop
        if kind == "day":
            self.open_day_view(key)
        elif kind == "more":
            self._open_day(*key) if isinstance(key, tuple) else self._open_day(key)
        elif self.on_open is not None and (event := self.get(key)) is not None:
            self.on_open(event)

    def open_day_view(self, day: datetime.date) -> None:
        self.go_to(day)
        if self._view == "resources_week" and "resources" in self.views:
            self.view = "resources"
        elif "day" in self.views:
            self.view = "day"

    def ask_delete(self, event: Event) -> None:
        if self.on_delete is None or not self.can_change(event):
            return
        if self.get(event.id) is not event or self.store.series_of(event.id) is None:
            self.on_delete(event)
            return
        scope = self._ask_scope(event, "delete")
        if scope is None:
            return
        self._scope = scope
        try:
            self.on_delete(event)
        finally:
            self._scope = None

    # -- the pop-up with all events of a day

    def _open_day(self, day: datetime.date, resource: Any = _KEEP) -> None:
        self.close_day()
        board = self.board
        board.arrange()
        block = next((block for layer in (board.fixed, board.moving) for block in layer.blocks
                      if block.kind == "more" and block.day == day and (resource is _KEEP or block.column == (day, resource))), None)
        if block is None:
            return
        down = 0 if block in board.fixed.blocks else board.head - board.offset
        self._popup = _DayWindow(self, day, resource)
        self._popup.open(board.winfo_rootx() + round(block.left) - board.px(4), board.winfo_rooty() + round(block.top + down) - board.px(24), round(block.right - block.left) + board.px(8))

    def close_day(self) -> None:
        """Close the pop-up with the events of a day."""
        popup, self._popup = self._popup, None
        if popup is not None and popup.is_open:
            popup.close()

    # -- the keys

    def _arrow(self, dx: int, dy: int, extend: bool = False) -> None:
        if self._view == "agenda":
            self._step_stop(dx or dy, wrap=False)
            return
        self.board.cancel()
        spot, slot = self._cursor, self.slot_minutes
        whole, minute = spot.whole, spot.minute
        days, resource = dx, spot.resource
        if dx and self._view in RESOURCE_VIEWS:
            days, resource = self._next_column(spot.day, resource, dx)
        if self._view == "month":
            days += 7 * dy
        elif dy and whole:
            if not extend and dy > 0:
                whole, minute = False, 0
        elif dy:
            minute += dy * slot
            if minute < 0:
                whole, minute = (whole, 0) if extend else (True, 0)
            minute = min(minute, DAY_MINUTES - slot)
        self._move_cursor(self._day_from(spot.day, days), minute, whole, extend, resource)

    def _next_column(self, day: datetime.date, resource: Any, step: int) -> tuple[int, Any]:
        """The column one to the side: how many days on it is, and its resource."""
        keys = self.board.view.resources()  # type: ignore[attr-defined]
        at = (keys.index(resource) if resource in keys else 0) + step
        return at // len(keys), keys[at % len(keys)]

    def _extend(self, dx: int, dy: int) -> None:
        self._arrow(dx, dy, extend=True)

    def _day_from(self, day: datetime.date, days: int) -> datetime.date:
        """The day so many days on, past the days that the work week leaves out."""
        try:
            target = day + datetime.timedelta(days=days)
            while days and self._view == "work_week" and target.weekday() not in self.work_days:
                target += datetime.timedelta(days=1 if days > 0 else -1)
        except OverflowError:
            return day
        return target

    def _move_cursor(self, day: datetime.date, minute: float, whole: bool, extend: bool, resource: Any = _KEEP) -> None:
        anchor = self._anchor if extend and self._anchor.whole == whole else None
        if resource is _KEEP:
            resource = self._cursor.resource
        elif anchor is not None and anchor.resource != resource:
            anchor = None  # a range stays in one column
        spot = _Spot(day, minute, whole, resource)
        if not self.board.view.holds(day, self._date):
            self._cursor = spot
            self._show_period(day)
        self.put_range(anchor or spot, spot)
        view = self.board.view
        if isinstance(view, _Times) and not whole:
            self.board.arrange()
            self.board.reveal(minute * view.hour / 60, (minute + self.slot_minutes) * view.hour / 60)
        if self._view in RESOURCE_VIEWS:
            self.board.arrange()
            view.show_column(day, resource)  # type: ignore[attr-defined]

    def _jump(self, way: int) -> None:
        """Home and End: the start and the end of the working day, or the first and the last day of the week."""
        if self._view == "agenda":
            stops = self._stops()
            if stops:
                self.choose_stop(stops[0 if way < 0 else -1])
        elif self._view == "month":
            place = (self._cursor.day.weekday() - self._first) % 7
            self._move_cursor(self._day_from(self._cursor.day, -place if way < 0 else 6 - place), 0, True, False)
        else:
            self._move_cursor(self._cursor.day, self.day_start * 60 if way < 0 else self.day_end * 60 - self.slot_minutes, False, False)

    def _stops(self) -> list[Stop]:
        """The events and "more" lines on show, in the order of time; an event over several weeks counts once."""
        self.board.arrange()
        found: dict[Stop, tuple[Any, ...]] = {}
        for layer in (self.board.fixed, self.board.moving):
            for block in layer.blocks:
                if block.kind != "day":
                    place = (block.day, 0, block.item.start, block.order) if block.item is not None else (block.day, 1, datetime.datetime.min, block.order)
                    found[block.stop] = min(place, found.get(block.stop, place))
        return sorted(found, key=lambda stop: found[stop])

    def _step_stop(self, step: int, wrap: bool) -> bool:
        stops = self._stops()
        if self.current in stops:
            index = stops.index(self.current) + step
        else:
            index = 0 if step > 0 else len(stops) - 1
        if not 0 <= index < len(stops):
            return False
        self.choose_stop(stops[index])
        return True

    def _tab(self, step: int) -> str | None:
        """The next event; past the last one the keyboard leaves the agenda."""
        return "break" if self.board.enabled and self._step_stop(step, wrap=False) else None

    def _enter(self) -> None:
        if self.current is not None:
            self.act(self.current)
        else:
            self.create()

    def _delete(self) -> None:
        if self.selected is not None:
            self.ask_delete(self.selected)

    def _shift(self, dx: int, dy: int) -> None:
        self._change("move", dx, dy)

    def _stretch(self, dx: int, dy: int) -> None:
        self._change("end", dx, dy)

    def _change(self, kind: str, dx: int, dy: int) -> None:
        event = self.selected
        if event is None or not self.can_change(event):
            return
        self.board.cancel()
        item = self.store.item(event.id)
        assert item is not None
        days, minutes = dx, dy * self.slot_minutes
        if self._view == "month":
            days, minutes = dx + 7 * dy, 0
        elif event.all_day:
            minutes = 0
        if kind == "move" and self._view == "work_week" and dx:
            days = (self._day_from(item.start.date(), dx) - item.start.date()).days
        resource = _KEEP
        if dx and self._view in RESOURCE_VIEWS:
            if kind != "move":
                return
            shown = self._cursor.day if self._cursor.day.toordinal() >= item.first else item.start.date()
            turned, resource = self._next_column(shown, self.column_of(event), dx)
            days = turned
            if self._view == "resources" and turned:
                return  # past the first or the last resource
        found = self.shifted(item, kind, days, minutes)
        if found is None or not self.apply(item, kind, *found, resource):
            return
        key = self._moved_to
        moved = self.store.item(key)
        if moved is None:
            return
        if kind == "move" and not self.board.view.holds(moved.start.date(), self._date):
            self.current = None  # it is not announced as lost: it stays selected in the other period
            self._cursor = self._anchor = dataclasses.replace(self._cursor, day=moved.start.date())
            self._show_period(moved.start.date())
            if self.store.item(key) is None:
                return  # a source that does not know the change yet
        self.choose_stop(("event", key))

    # -- state and look

    def focus_set(self) -> None:
        """The keyboard goes to the calendar itself."""
        self.board.focus_set()

    focus = focus_set  # type: ignore[assignment]

    def see(self, event: Any) -> None:
        """Show the period of an event and scroll to it, without selecting it."""
        item = self._shown_item(event)
        if not self.board.view.holds(item.start.date(), self._date):
            self.go_to(item.start.date())
        self.board.arrange()
        block = next((block for block in self.board.moving.blocks if block.item is item), None)
        if block is not None:
            self.board.pending = None
            self.board.reveal(block.top, block.bottom)

    def hour_height(self, board: _Board) -> int:
        """The least height of an hour: a slot must be tall enough to point at."""
        slots = 60 // self.slot_minutes
        return max(board.px(48), slots * board.px(24 if slots <= 2 else 18 if slots <= 4 else 14))

    def _apply_enabled(self) -> None:
        if self.enabled is False:
            self.close_day()
        if self.state != "normal":
            self.board.cancel()
        self.board.configure(state="normal" if self.enabled else "disabled")
        self.board.invalidate()
        self.header.refresh()

    def _restyle(self) -> None:
        tk.Frame.configure(self, background=look.behind(self))
        self.header.refresh()
        self.board.invalidate()


__all__ = ["Agenda", "Event", "Occurrence", "RESOURCE_VIEWS", "Resource", "SCOPES", "TEXTS", "VIEWS", "arrange"]
