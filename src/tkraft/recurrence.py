"""Repeating rules: when something that repeats takes place. No widgets. Standard library only.

    rule = Rule("WEEKLY", by_day=("MO", "WE"), count=10)
    start = datetime(2026, 3, 2, 9, tzinfo=ZoneInfo("Europe/Berlin"))
    for when in rule.occurrences(start, after=datetime(2026, 4, 1, tzinfo=start.tzinfo), before=datetime(2026, 5, 1, tzinfo=start.tzinfo)):
        ...
    Rule.parse("FREQ=MONTHLY;BYDAY=-1FR").text

A ``Rule`` follows the recurrence rules of RFC 5545 for ``FREQ`` of ``DAILY``, ``WEEKLY``, ``MONTHLY`` and ``YEARLY`` with
``INTERVAL``, ``COUNT``, ``UNTIL``, ``BYDAY``, ``BYMONTHDAY``, ``BYMONTH`` and ``WKST``. Everything else in the RFC
(``BYSETPOS``, ``BYHOUR``, ``BYYEARDAY``, ``BYWEEKNO``, a ``FREQ`` shorter than a day and so on) is refused with a
``ValueError``, so that no rule is read and then followed only in part.

The start is the first occurrence, as the RFC says, whether or not it fits the rule, and counts towards ``count``. A date
that does not exist (30 February, 31 April) is passed over and does not count: a rule on the 31st takes place only in the
months that have one, and a yearly rule that starts on 29 February only in leap years. ``exceptions`` are left out after
counting, as ``EXDATE`` is.

Times with a timezone keep their time on the wall of that zone: a meeting at 09:00 stays at 09:00 through a change to
summer time. A time that the clocks skip is read with the offset from before the change (02:30 becomes 03:30), and of a
time that comes twice the first is meant.
"""

from __future__ import annotations

import calendar
import dataclasses
import datetime
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

FREQUENCIES = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")  # 0 is Monday, as in ``date.weekday``
MAX_TEXT = 2000  # characters of RRULE text that are read
MAX_COUNT = 100_000
MAX_INTERVAL = 100_000
MAX_EXCEPTIONS = 100_000
# Periods without a date after which there will never be one: the calendar repeats after 400 years.
_BARREN = {"DAILY": 146_097, "WEEKLY": 20_871, "MONTHLY": 4_800, "YEARLY": 400}
_ONE_DAY = datetime.timedelta(days=1)

When = datetime.date  # a date, or a datetime (which is a date too)


def _whole(value: Any, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} must be a whole number from {low} to {high}, not {value!r}")
    return value


def _weekday(value: Any) -> tuple[int, int]:
    """``(n, weekday)`` from 2, "TU", "-1FR" or (2, 1); n is 0 for every such day."""
    if isinstance(value, str):
        found = re.fullmatch(r"([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)", value.strip().upper())
        if found:
            number = int(found[1]) if found[1] else 0
            if found[1] is None or 1 <= abs(number) <= 53:
                return number, WEEKDAYS.index(found[2])
    elif isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 6:
        return 0, value
    elif isinstance(value, tuple) and len(value) == 2 and all(isinstance(part, int) and not isinstance(part, bool) for part in value):
        number, day = value
        if -53 <= number <= 53 and 0 <= day <= 6:
            return number, day
    raise ValueError(f"by_day must hold days such as 'MO', '2TU', '-1FR', 0 to 6 or (n, weekday), not {value!r}")


def _numbers(values: Any, name: str, low: int, high: int) -> tuple[int, ...]:
    if isinstance(values, int):
        values = (values,)
    if isinstance(values, str) or not isinstance(values, Iterable):
        raise ValueError(f"{name} must be a list of numbers, not {values!r}")
    found = set()
    for value in values:
        if value == 0:
            raise ValueError(f"{name} must not hold 0")
        found.add(_whole(value, name, low, high))
    return tuple(sorted(found))


def _aware(moment: When) -> bool:
    return isinstance(moment, datetime.datetime) and moment.utcoffset() is not None


@dataclass(frozen=True)
class Rule:
    """One repeating rule. It does not change: ``dataclasses.replace``, ``excluding`` and ``ending_before`` make others.

    ``by_day`` holds weekdays such as ``"MO"`` or ``0`` (Monday), and in a monthly or yearly rule also the nth one such
    as ``"2TU"`` or ``"-1FR"``. ``until`` is the last moment at which there may be an occurrence: a date (all of that
    day), a naive datetime (the clock of the start) or a datetime with a timezone. ``exceptions`` are the starts of
    occurrences that are left out; a date leaves out whatever starts on that day."""

    freq: str
    interval: int = 1
    count: int | None = None
    until: When | None = None
    by_day: tuple[Any, ...] = ()
    by_month_day: tuple[int, ...] = ()
    by_month: tuple[int, ...] = ()
    week_start: int = 0
    exceptions: frozenset[When] = frozenset()

    def __post_init__(self) -> None:
        def put(name: str, value: Any) -> None:
            object.__setattr__(self, name, value)

        freq = self.freq.upper() if isinstance(self.freq, str) else self.freq
        if freq not in FREQUENCIES:
            raise ValueError(f"freq must be one of {', '.join(FREQUENCIES)}, not {self.freq!r}")
        put("freq", freq)
        _whole(self.interval, "interval", 1, MAX_INTERVAL)
        if self.count is not None:
            _whole(self.count, "count", 1, MAX_COUNT)
            if self.until is not None:
                raise ValueError("give count or until, not both")
        if self.until is not None and not isinstance(self.until, datetime.date):
            raise ValueError(f"until must be a date or a datetime, not {self.until!r}")
        days = (self.by_day,) if isinstance(self.by_day, (str, int)) else self.by_day
        put("by_day", tuple(sorted({_weekday(day) for day in days}, key=lambda pair: (pair[1], pair[0]))))
        put("by_month_day", _numbers(self.by_month_day, "by_month_day", -31, 31))
        put("by_month", _numbers(self.by_month, "by_month", 1, 12))
        _whole(self.week_start, "week_start", 0, 6)
        exceptions = frozenset(self.exceptions)
        if len(exceptions) > MAX_EXCEPTIONS or not all(isinstance(one, datetime.date) for one in exceptions):
            raise ValueError(f"exceptions must hold at most {MAX_EXCEPTIONS} dates or datetimes")
        put("exceptions", exceptions)
        self._check_parts()

    def _check_parts(self) -> None:
        numbered = [number for number, _day in self.by_day if number]
        if numbered and self.freq in ("DAILY", "WEEKLY"):
            raise ValueError(f"by_day can name the nth weekday only in a MONTHLY or YEARLY rule, not in a {self.freq} one")
        if self.freq == "MONTHLY" or self.freq == "YEARLY" and self.by_month:
            if any(abs(number) > 5 for number in numbered):
                raise ValueError("by_day: a month has at most five of a weekday")
        if self.freq == "WEEKLY" and self.by_month_day:
            raise ValueError("by_month_day does not go with a WEEKLY rule")

    # -- text

    @classmethod
    def parse(cls, text: str, exceptions: Iterable[When] = ()) -> Rule:
        """The rule of RFC 5545 text such as ``FREQ=WEEKLY;BYDAY=MO`` (with or without ``RRULE:`` in front)."""
        if not isinstance(text, str):
            raise ValueError(f"a rule must be text, not {text!r}")
        if len(text) > MAX_TEXT:
            raise ValueError(f"the rule text is {len(text)} characters long; at most {MAX_TEXT} are read")
        body = text.strip()
        if body[:6].upper() == "RRULE:":
            body = body[6:]
        parts: dict[str, str] = {}
        for part in body.upper().rstrip(";").split(";"):
            name, equals, value = part.partition("=")
            if not equals or not name or not value:
                raise ValueError(f"the rule part {part!r} is not of the form NAME=value")
            if name in parts:
                raise ValueError(f"the rule has {name} twice")
            parts[name] = value
        names = {"FREQ": "freq", "INTERVAL": "interval", "COUNT": "count", "UNTIL": "until", "BYDAY": "by_day", "BYMONTHDAY": "by_month_day",
                 "BYMONTH": "by_month", "WKST": "week_start"}
        unknown = [name for name in parts if name not in names]
        if unknown:
            raise ValueError(f"the rule part {unknown[0]} is not supported; supported are {', '.join(names)}")
        if "FREQ" not in parts:
            raise ValueError("the rule has no FREQ")
        if parts["FREQ"] not in FREQUENCIES:
            raise ValueError(f"FREQ={parts['FREQ']} is not supported; supported are {', '.join(FREQUENCIES)}")

        def number(name: str, value: str) -> int:
            if not re.fullmatch(r"[+-]?\d{1,7}", value):
                raise ValueError(f"{name} must hold numbers, not {value!r}")
            return int(value)

        made: dict[str, Any] = {"freq": parts.pop("FREQ"), "exceptions": frozenset(exceptions)}
        for name, value in parts.items():
            if name in ("INTERVAL", "COUNT"):
                made[names[name]] = number(name, value)
            elif name in ("BYMONTHDAY", "BYMONTH"):
                made[names[name]] = tuple(number(name, one) for one in value.split(","))
            elif name == "BYDAY":
                made["by_day"] = tuple(value.split(","))
            elif name == "WKST":
                if value not in WEEKDAYS:
                    raise ValueError(f"WKST must be one of {', '.join(WEEKDAYS)}, not {value!r}")
                made["week_start"] = WEEKDAYS.index(value)
            else:
                made["until"] = _read_until(value)
        return cls(**made)

    @property
    def text(self) -> str:
        """The rule as RFC 5545 text, without ``RRULE:`` in front. ``exceptions`` are not part of it (they are
        ``EXDATE``). A naive datetime ``until`` is written without a zone, one with a zone in UTC."""
        parts = [f"FREQ={self.freq}"]
        if self.interval != 1:
            parts.append(f"INTERVAL={self.interval}")
        if self.count is not None:
            parts.append(f"COUNT={self.count}")
        until = self.until
        if isinstance(until, datetime.datetime):
            if _aware(until):
                until = until.astimezone(datetime.UTC)
            parts.append(f"UNTIL={until.year:04}{until:%m%dT%H%M%S}{'Z' if _aware(until) else ''}")
        elif until is not None:
            parts.append(f"UNTIL={until.year:04}{until:%m%d}")
        if self.by_month:
            parts.append(f"BYMONTH={','.join(map(str, self.by_month))}")
        if self.by_month_day:
            parts.append(f"BYMONTHDAY={','.join(map(str, self.by_month_day))}")
        if self.by_day:
            parts.append("BYDAY=" + ",".join(f"{number or ''}{WEEKDAYS[day]}" for number, day in self.by_day))
        if self.week_start:
            parts.append(f"WKST={WEEKDAYS[self.week_start]}")
        return ";".join(parts)

    # -- changed copies

    def excluding(self, *starts: When) -> Rule:
        """The rule with more exceptions."""
        return dataclasses.replace(self, exceptions=self.exceptions | set(starts))

    def ending_before(self, moment: When) -> Rule:
        """The rule cut off so that no occurrence is at ``moment`` (a date or a datetime) or later. A count is replaced
        by ``until``."""
        if isinstance(moment, datetime.datetime):
            until: When = moment.astimezone(datetime.UTC) if _aware(moment) else moment
            until -= datetime.timedelta(seconds=1)
        else:
            until = moment - _ONE_DAY
        return dataclasses.replace(self, count=None, until=until)

    # -- occurrences

    def check(self, start: When) -> None:
        """ValueError when ``start`` does not go with this rule."""
        if not isinstance(start, datetime.date):
            raise ValueError(f"start must be a date or a datetime, not {start!r}")
        if not isinstance(start, datetime.datetime):
            if isinstance(self.until, datetime.datetime):
                raise ValueError("until must be a date when the start is a date")
        elif _aware(self.until) and not _aware(start):  # type: ignore[arg-type]
            raise ValueError("until has a timezone, so the start needs one too")

    def occurrences(self, start: When, after: When | None = None, before: When | None = None) -> Iterator[When]:
        """The starts of the occurrences from ``after`` on and earlier than ``before``, in order, worked out one at a time.
        They are of the kind of ``start``: a date, or a datetime in the zone of ``start``. ``after`` and ``before`` are
        of that kind too (a date also goes with a datetime start and means its midnight). Without ``count``, ``until``
        and ``before`` there is no end but the year 9999."""
        self.check(start)
        low, high = (self._bound(start, value, name) for value, name in ((after, "after"), (before, "before")))
        return self._found(start, low, high)

    def includes(self, start: When, when: When) -> bool:
        """Whether an occurrence of the series that begins at ``start`` begins at ``when``."""
        self.check(start)
        bound = self._bound(start, when, "when")
        assert bound is not None
        for found in self._found(start, bound, None):
            return _key(found) == _key(bound)
        return False

    def number_before(self, start: When, when: When) -> int:
        """How many occurrences, exceptions among them, come before ``when``; used to split a counted series."""
        bound = self._bound(start, when, "when")
        plain = dataclasses.replace(self, exceptions=frozenset())
        return sum(1 for _found in plain.occurrences(start, before=bound))

    def _bound(self, start: When, value: When | None, name: str) -> When | None:
        if value is None:
            return None
        if not isinstance(value, datetime.date):
            raise ValueError(f"{name} must be a date or a datetime, not {value!r}")
        if not isinstance(start, datetime.datetime):
            return value.date() if isinstance(value, datetime.datetime) else value
        if not isinstance(value, datetime.datetime):
            value = datetime.datetime.combine(value, datetime.time.min, start.tzinfo)
        if _aware(value) != _aware(start):
            raise ValueError(f"{name} and start must both have a timezone or both have none: {value!r} and {start!r}")
        return value

    def _found(self, start: When, low: When | None, high: When | None) -> Iterator[When]:
        timed = isinstance(start, datetime.datetime)
        first = start.date() if isinstance(start, datetime.datetime) else start
        zone = start.tzinfo if isinstance(start, datetime.datetime) else None
        clock = start.time() if isinstance(start, datetime.datetime) else datetime.time.min
        until = self.until
        if until is not None and not isinstance(until, datetime.datetime) and timed:
            until = datetime.datetime.combine(until, datetime.time.max, zone)
        elif isinstance(until, datetime.datetime) and not _aware(until) and _aware(start):
            until = until.replace(tzinfo=zone)
        low_key, high_key = None if low is None else _key(low), None if high is None else _key(high)
        until_key = None if until is None else _key(until)
        left_out_days = {one for one in self.exceptions if not isinstance(one, datetime.datetime)}
        left_out = {_key(one) for one in self.exceptions if isinstance(one, datetime.datetime) and _aware(one) == _aware(start)}
        number = 0
        for day, moment in self._all(first, start, clock, zone, timed, low, high):
            number += 1
            key = _key(moment)
            if until_key is not None and key > until_key or self.count is not None and number > self.count:
                return
            if high_key is not None and key >= high_key:
                return
            if (low_key is None or key >= low_key) and day not in left_out_days and key not in left_out:
                yield moment

    def _all(self, first: datetime.date, start: When, clock: datetime.time, zone: datetime.tzinfo | None, timed: bool,
             low: When | None, high: When | None) -> Iterator[tuple[datetime.date, When]]:
        """The start and then every date of the rule after it, as ``(day, occurrence)``."""
        yield first, start
        period = 0
        if low is not None and self.count is None:  # nothing to count: go straight to the period before the range
            day = low.date() if isinstance(low, datetime.datetime) else low
            period = max(0, self._period_of(first, day) // self.interval - 1)
        end = None  # the last period that can begin before ``high``: a rule without dates need not be tried further
        if high is not None:
            day = high.date() if isinstance(high, datetime.datetime) else high
            end = self._period_of(first, day + min(datetime.date.max - day, 3 * _ONE_DAY))  # zones differ by days
        barren = 0
        while barren <= _BARREN[self.freq] and (end is None or period * self.interval <= end):
            try:
                days = self._dates(first, period * self.interval)
            except (OverflowError, ValueError):
                return  # past the year 9999
            barren = 0 if days else barren + 1
            for day in days:
                if day <= first:
                    continue
                if not timed:
                    yield day, day
                    continue
                moment = datetime.datetime.combine(day, clock, zone)
                if zone is not None:
                    try:  # an hour that the clocks skip becomes the one after it
                        moment = moment.astimezone(datetime.UTC).astimezone(zone)
                    except (OverflowError, ValueError, OSError):
                        return
                yield day, moment
            period += 1

    def _period_of(self, first: datetime.date, day: datetime.date) -> int:
        """How many days, weeks, months or years after the period of ``first`` the period of ``day`` is."""
        if self.freq == "DAILY":
            return (day - first).days
        if self.freq == "WEEKLY":
            return (day.toordinal() - first.toordinal() + (first.weekday() - self.week_start) % 7) // 7
        if self.freq == "MONTHLY":
            return (day.year - first.year) * 12 + day.month - first.month
        return day.year - first.year

    def _dates(self, first: datetime.date, ahead: int) -> list[datetime.date]:
        """The dates of the period ``ahead`` periods after the one of ``first``."""
        if self.freq == "DAILY":
            day = first + datetime.timedelta(days=ahead)
            return [day] if self._month_ok(day) and self._month_day_ok(day) and (not self.by_day or day.weekday() in self._plain_days()) else []
        if self.freq == "WEEKLY":
            begin = first.toordinal() - (first.weekday() - self.week_start) % 7 + 7 * ahead
            wanted = self._plain_days() or [first.weekday()]
            ordinals = sorted(begin + (day - self.week_start) % 7 for day in wanted)
            if ordinals[0] > datetime.date.max.toordinal():
                raise OverflowError("past the last date")
            days = [datetime.date.fromordinal(one) for one in ordinals if 1 <= one <= datetime.date.max.toordinal()]
            return [day for day in days if self._month_ok(day)]
        if self.freq == "MONTHLY":
            year, month = divmod(first.year * 12 + first.month - 1 + ahead, 12)
            if year > datetime.MAXYEAR:
                raise OverflowError("past the last date")
            month += 1
            if self.by_month and month not in self.by_month:
                return []
            return self._in_month(year, month, first.day)
        year = first.year + ahead
        if year > datetime.MAXYEAR:
            raise OverflowError("past the last date")
        if self.by_day and not self.by_month and not self.by_month_day:
            return self._in_year(year)
        months = self.by_month or (tuple(range(1, 13)) if self.by_month_day or self.by_day else (first.month,))
        if self.by_day and self.by_month_day and not self.by_month:  # the nth weekday is that of the year
            named = set(self._in_year(year))
            plain = dataclasses.replace(self, by_day=(), exceptions=frozenset())
            return [day for month in months for day in plain._in_month(year, month, first.day) if day in named]
        return [day for month in months for day in self._in_month(year, month, first.day)]

    def _plain_days(self) -> list[int]:
        return [day for _number, day in self.by_day]

    def _month_ok(self, day: datetime.date) -> bool:
        return not self.by_month or day.month in self.by_month

    def _month_day_ok(self, day: datetime.date) -> bool:
        if not self.by_month_day:
            return True
        return day.day in self.by_month_day or day.day - calendar.monthrange(day.year, day.month)[1] - 1 in self.by_month_day

    def _in_month(self, year: int, month: int, default: int) -> list[datetime.date]:
        first_weekday, length = calendar.monthrange(year, month)
        if self.by_month_day:
            numbers = {number if number > 0 else length + 1 + number for number in self.by_month_day}
        elif self.by_day:
            numbers = set(range(1, length + 1))
        else:
            numbers = {default}
        if self.by_day:
            named = set()
            for nth, weekday in self.by_day:
                same = range(1 + (weekday - first_weekday) % 7, length + 1, 7)
                if not nth:
                    named.update(same)
                elif -len(same) <= nth <= len(same):
                    named.add(same[nth - 1 if nth > 0 else nth])
            numbers &= named
        return [datetime.date(year, month, number) for number in sorted(numbers) if 1 <= number <= length]

    def _in_year(self, year: int) -> list[datetime.date]:
        """``BYDAY`` in a yearly rule without a month: the nth weekday of the year, or every one."""
        start, end = datetime.date(year, 1, 1).toordinal(), datetime.date(year, 12, 31).toordinal()
        found = set()
        for nth, weekday in self.by_day:
            same = range(start + (weekday - datetime.date(year, 1, 1).weekday()) % 7, end + 1, 7)
            if not nth:
                found.update(same)
            elif -len(same) <= nth <= len(same):
                found.add(same[nth - 1 if nth > 0 else nth])
        return [datetime.date.fromordinal(one) for one in sorted(found)]


def _key(moment: When) -> Any:
    """A value that orders moments by the instant: Python compares two times of one zone by the clock on the wall."""
    if isinstance(moment, datetime.datetime) and moment.utcoffset() is not None:
        try:
            return moment.astimezone(datetime.UTC)
        except OverflowError:
            return moment.replace(tzinfo=datetime.UTC)
    return moment


def _read_until(value: str) -> When:
    found = re.fullmatch(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)(Z)?)?", value)
    try:
        if found is None:
            raise ValueError(value)
        date = datetime.date(int(found[1]), int(found[2]), int(found[3]))
        if found[4] is None:
            return date
        time = datetime.time(int(found[4]), int(found[5]), min(int(found[6]), 59))
        return datetime.datetime.combine(date, time, datetime.UTC if found[7] else None)
    except ValueError:
        raise ValueError(f"UNTIL must be a date such as 19971224 or a time such as 19971224T000000Z, not {value!r}") from None


__all__ = ["FREQUENCIES", "Rule", "WEEKDAYS"]
