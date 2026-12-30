"""Events that repeat: their occurrences, and what a change to one of them does to the series. No widgets.

An event with a ``repeat`` rule is a series. ``occurrences`` makes the events that it stands for in a range, each with an
``Occurrence`` as its id. ``change`` and ``delete`` work out what to store when one of them is changed or deleted for
``this`` one, this and the ``following`` ones, or ``all`` of them. An occurrence changed alone becomes an event of its
own with the id it had, and the series gets an exception for it. Standard library only.
"""

from __future__ import annotations

import calendar
import collections
import dataclasses
import datetime
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple

from .recurrence import Rule

SCOPES = ("this", "following", "all")
_ONE_DAY = datetime.timedelta(days=1)
_OWN = ("title", "colour", "location", "editable", "resource")  # fields that a change hands on to the series


class Occurrence(NamedTuple):
    """The id of one occurrence: the id of the series and the start that the rule gives it (a date for an all-day series)."""

    series: Any
    start: datetime.date


class Outcome(NamedTuple):
    """What to store: events to put (new ones and changed ones), ids to remove, and the id that the changed occurrence
    has afterwards."""

    put: list[Any]
    removed: list[Any]
    key: Any


def first_start(series: Any) -> datetime.date:
    """What the rule counts from: the date of an all-day series, the start of any other."""
    return series.start.date() if series.all_day else series.start


def _aware(moment: datetime.datetime) -> bool:
    return moment.utcoffset() is not None


def _utc(moment: datetime.datetime) -> datetime.datetime:
    return moment.astimezone(datetime.UTC) if _aware(moment) else moment


def _local(day: datetime.date, time: datetime.time, zone: datetime.tzinfo | None) -> datetime.datetime:
    """A time on the wall of ``zone``; one that the clocks skip becomes the one after it."""
    moment = datetime.datetime.combine(day, time, zone)
    return moment if zone is None else moment.astimezone(datetime.UTC).astimezone(zone)


def _length(event: Any) -> datetime.timedelta:
    """How long an event lasts in real time; for an all-day one, its number of days."""
    if event.all_day:
        return event.end.date() - event.start.date()
    return _utc(event.end) - _utc(event.start)


def instance(series: Any, start: datetime.date) -> Any:
    """The event that stands for the occurrence of ``series`` at ``start``; None past the ends of the calendar."""
    try:
        if series.all_day:
            zone = series.start.tzinfo
            first = datetime.datetime.combine(start, datetime.time.min, zone)
            last: Any = datetime.datetime.combine(start + _length(series), datetime.time.min, zone)
        else:
            assert isinstance(start, datetime.datetime)
            first = start
            zone = series.end.tzinfo
            last = (_utc(start) + _length(series)).astimezone(zone) if _aware(start) else start + _length(series)
    except OverflowError:
        return None
    return dataclasses.replace(series, id=Occurrence(series.id, start), start=first, end=last, repeat=None)


def occurrences(series: Any, low: datetime.datetime, high: datetime.datetime) -> Iterable[Any]:
    """The events of a series that can have a part between ``low`` and ``high``, which are wall times without a zone: the
    ones a day or two around them as well, which the caller sorts out."""
    start, length = first_start(series), _length(series)
    margin = length + 2 * _ONE_DAY
    try:
        after = low - margin
    except OverflowError:
        after = datetime.datetime.min
    try:
        before = high + 2 * _ONE_DAY
    except OverflowError:
        before = datetime.datetime.max
    if series.all_day:
        found = series.repeat.occurrences(start, after.date(), before.date())
    elif _aware(start):
        found = series.repeat.occurrences(start, after.replace(tzinfo=start.tzinfo), before.replace(tzinfo=start.tzinfo))
    else:
        found = series.repeat.occurrences(start, after, before)
    for one in found:
        made = instance(series, one)
        if made is not None:
            yield made


def includes(series: Any, start: Any) -> bool:
    """Whether ``series`` has an occurrence at ``start``."""
    try:
        return series.repeat.includes(first_start(series), start) and isinstance(start, datetime.datetime) != series.all_day
    except (ValueError, TypeError, OverflowError):
        return False


def _key(start: datetime.date) -> Any:
    return _utc(start) if isinstance(start, datetime.datetime) else start


def _detached(series: Any, events: Iterable[Any]) -> list[Any]:
    """The events that were taken out of a series one by one."""
    return [event for event in events if isinstance(event.id, Occurrence) and event.id.series == series.id and event.repeat is None
            and isinstance(event.id.start, datetime.datetime) != series.all_day]


def _split(series: Any, old: Any, events: Iterable[Any]) -> tuple[Any, Any, list[Any], list[Any]]:
    """The series before the occurrence ``old``, the series from it on (with its id), and the events taken out one by one
    that now belong to the second, as ``(as they were, as they are)``."""
    start = old.id.start
    rule: Rule = series.repeat
    before = rule.number_before(first_start(series), start)
    early = frozenset(one for one in rule.exceptions if _key_like(one, start) < _key_like(start, start))
    head = dataclasses.replace(series, repeat=dataclasses.replace(rule.ending_before(start), exceptions=early))
    rest = dataclasses.replace(rule, count=None if rule.count is None else rule.count - before, exceptions=rule.exceptions - early)
    tail = dataclasses.replace(series, id=old.id, start=old.start, end=old.end, repeat=rest)
    moved = [event for event in _detached(series, events) if _key(event.id.start) >= _key(start)]
    return head, tail, moved, [dataclasses.replace(event, id=Occurrence(old.id, event.id.start)) for event in moved]


def _key_like(value: datetime.date, like: datetime.date) -> Any:
    """``value`` (an exception, which may be a date) made comparable with the occurrence starts such as ``like``."""
    if not isinstance(like, datetime.datetime):
        return value.date() if isinstance(value, datetime.datetime) else value
    if not isinstance(value, datetime.datetime):
        value = datetime.datetime.combine(value, datetime.time.min, like.tzinfo)
    return _utc(value)


def _turned(rule: Rule, old: datetime.date, new: datetime.date) -> Rule | None:
    """The rule of a series whose occurrence on ``old`` now is on ``new``; None when no rule says that."""
    shift = (new - old).days
    if not shift:
        return rule
    days, month_days, months = rule.by_day, rule.by_month_day, rule.by_month
    week_start = rule.week_start
    if rule.freq in ("DAILY", "WEEKLY"):
        if month_days or months:
            return None
        days = tuple((0, (day + shift) % 7) for _number, day in days)
        if rule.freq == "WEEKLY":
            week_start = (week_start + shift) % 7  # the weeks move along, so that the pattern stays the same
    else:
        if months and new.month != old.month:
            if len(months) > 1:
                return None
            months = (new.month,)
        length = calendar.monthrange(new.year, new.month)[1]
        if month_days:
            if len(month_days) > 1 or days:
                return None
            month_days = (new.day if month_days[0] > 0 else new.day - length - 1,)
        elif days:
            if len(days) > 1 or not days[0][0] or rule.freq == "YEARLY" and not months:
                return None
            number = (new.day - 1) // 7 + 1 if days[0][0] > 0 else -((length - new.day) // 7 + 1)
            days = ((number, new.weekday()),)
    until = rule.until
    if until is not None:
        until += datetime.timedelta(days=shift)
    return dataclasses.replace(rule, by_day=days, by_month_day=month_days, by_month=months, week_start=week_start, until=until)


def _day_mover(series: Any, rule: Rule, old: datetime.date, new: datetime.date) -> Callable[[datetime.date], datetime.date]:
    """Where a day of the series goes when the occurrence on ``old`` goes to ``new`` and the rule becomes ``rule``. In a
    monthly or yearly series the months do not all have one length, so the day is that of the new rule in the month as
    many months on; a day that the old rule does not give moves by the number of days, as in a daily or weekly series."""
    shift = new - old
    past = series.repeat
    if not shift or past.freq not in ("MONTHLY", "YEARLY"):
        return lambda day: day + shift
    usual = first_start(series).day

    def in_month(one: Rule, month: int, default: int) -> datetime.date | None:
        year, index = divmod(month, 12)
        first_weekday, length = calendar.monthrange(year, index + 1)
        if one.by_month_day:
            day = one.by_month_day[0] if one.by_month_day[0] > 0 else length + 1 + one.by_month_day[0]
        elif one.by_day:
            number, weekday = one.by_day[0]
            same = range(1 + (weekday - first_weekday) % 7, length + 1, 7)
            if not number or abs(number) > len(same):
                return None
            day = same[number - 1 if number > 0 else number]
        else:
            day = default
        return datetime.date(year, index + 1, day) if 1 <= day <= length else None

    months = (new.year - old.year) * 12 + new.month - old.month
    first = first_start(series)
    first = first.date() if isinstance(first, datetime.datetime) else first
    step = past.interval * (12 if past.freq == "YEARLY" else 1)

    def moved(day: datetime.date) -> datetime.date:
        month = day.year * 12 + day.month - 1
        if in_month(past, month, usual) == day:
            # The series begins with the first of its months that has the day: 30 February is not one of them.
            ahead = 1
            found = in_month(rule, month + months, new.day)
            while found is None and day == first and ahead < 100 and (month + months + ahead * step) // 12 <= datetime.MAXYEAR:
                found = in_month(rule, month + months + ahead * step, new.day)
                ahead += 1
            if found is not None:
                return found
        return day + shift

    return moved


def _last_start(series: Any) -> datetime.date | None:
    """The last occurrence of a series that ends at a date or a time, exceptions among them."""
    plain = dataclasses.replace(series.repeat, exceptions=frozenset())
    start = first_start(series)
    until = plain.until
    day = until.date() if isinstance(until, datetime.datetime) else until
    for back in (62, 800, 4000, None):  # look near the end first: a series may be very long
        after = None if back is None or (day - start.date() if isinstance(start, datetime.datetime) else day - start).days <= back else day - datetime.timedelta(days=back)
        last = collections.deque(plain.occurrences(start, after=after), maxlen=1)
        if last or after is None:
            return last[0] if last else None
    return None


def _change_all(series: Any, old: Any, new: Any, events: Iterable[Any]) -> Outcome | None:
    """Every occurrence changed as ``old`` was changed into ``new``."""
    changes: dict[str, Any] = {name: getattr(new, name) for name in _OWN if getattr(new, name) != getattr(old, name)}
    if new.data is not old.data:
        changes["data"] = new.data
    rule = series.repeat if new.repeat is None else new.repeat
    if (new.start, new.end, new.all_day) == (old.start, old.end, old.all_day):
        return Outcome([dataclasses.replace(series, repeat=rule, **changes)], [], old.id)
    zone = series.start.tzinfo
    start = old.id.start
    old_day = start if series.all_day else start.date()
    new_start = new.start if new.all_day or zone is None or not _aware(new.start) else new.start.astimezone(zone)
    shift = new_start.date() - old_day
    try:
        clock = datetime.time.min if new.all_day else new_start.time()
        given = new.repeat is None
        if given:
            turned = _turned(rule, old_day, old_day + shift)
            if turned is None:
                return None
            rule = turned
        move_day = _day_mover(series, rule, old_day, old_day + shift) if given else lambda day: day + shift

        def moved(value: datetime.date) -> datetime.date:
            """An occurrence start, or an exception, after the change."""
            if isinstance(value, datetime.datetime):
                day = (value.astimezone(zone) if _aware(value) and zone is not None else value).date()
                return move_day(day) if new.all_day else _local(move_day(day), clock, zone)
            return move_day(value)

        first_day = move_day(series.start.date())
        if new.all_day:
            first = datetime.datetime.combine(first_day, datetime.time.min, zone)
            last: Any = first + _length(new)
        else:
            first = _local(first_day, clock, zone)
            end_zone = new.end.tzinfo if new.end.tzinfo is not None else zone
            last = (_utc(first) + _length(new)).astimezone(end_zone) if _aware(first) else first + _length(new)
        if given and rule.until is not None:  # the end moves with the last occurrence, or that one would be lost
            last_start = _last_start(series)
            if last_start is not None:
                rule = dataclasses.replace(rule, until=moved(last_start))
        if rule.until is not None and new.all_day and isinstance(rule.until, datetime.datetime):
            rule = dataclasses.replace(rule, until=rule.until.date())
        rule = dataclasses.replace(rule, exceptions=frozenset(moved(one) for one in series.repeat.exceptions))
        made = dataclasses.replace(series, start=first, end=last, all_day=new.all_day, repeat=rule, **changes)
        # The events taken out one by one keep their own times; their ids move with the rule, or one could meet another.
        gone = _detached(series, events)
        renamed = [dataclasses.replace(event, id=Occurrence(series.id, moved(event.id.start))) for event in gone]
        return Outcome([made, *renamed], [event.id for event in gone if event.id not in {one.id for one in renamed}], Occurrence(series.id, moved(start)))
    except OverflowError:
        return None


def change(series: Any, old: Any, new: Any, scope: str, events: Iterable[Any]) -> Outcome | None:
    """What it takes to make the occurrence ``old`` of ``series`` into ``new`` for the scope. ``events`` are those stored.
    None when the rule of the series cannot say the new days."""
    start = old.id.start
    if scope == "this":
        if new.repeat is not None:
            raise ValueError("repeat cannot be changed for one occurrence: use the scope following or all")
        made = dataclasses.replace(new, id=old.id)
        return Outcome([dataclasses.replace(series, repeat=series.repeat.excluding(start)), made], [], old.id)
    if scope == "all" or _key(start) == _key(first_start(series)):
        return _change_all(series, old, new, events)
    head, tail, gone, taken = _split(series, old, events)
    others = [event for event in events if event.id not in {one.id for one in gone}]
    found = _change_all(tail, instance(tail, start), dataclasses.replace(new, id=Occurrence(tail.id, start)), [*others, *taken])
    if found is None:
        return None
    put = {event.id: event for event in [head, *taken, *found.put]}
    removed = [one.id for one in gone if one.id not in put] + [key for key in found.removed if key not in [one.id for one in taken]]
    for key in found.removed:
        put.pop(key, None)
    return Outcome(list(put.values()), removed, found.key)


def delete(series: Any, old: Any, scope: str, events: Iterable[Any]) -> Outcome:
    """What it takes to delete the occurrence ``old`` of ``series`` for the scope."""
    start = old.id.start
    if scope == "this":
        made = dataclasses.replace(series, repeat=series.repeat.excluding(start))
        if made.repeat.count is not None or made.repeat.until is not None:
            if next(iter(made.repeat.occurrences(first_start(made))), None) is None:
                return Outcome([], [series.id], None)  # nothing is left of it
        return Outcome([made], [], None)
    if scope == "all" or _key(start) == _key(first_start(series)):
        return Outcome([], [series.id, *(event.id for event in _detached(series, events))], None)
    head = _split(series, old, events)[0]
    return Outcome([head], [event.id for event in _detached(series, events) if _key(event.id.start) >= _key(start)], None)
