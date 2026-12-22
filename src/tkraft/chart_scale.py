"""Axis arithmetic for ``chart``: round ticks, logarithmic ticks, date ticks and the text of numbers and dates.
Standard library only, and nothing here needs a display.

    nice_ticks(0, 97)                         # [0, 20, 40, 60, 80, 100]
    log_ticks(1, 1000)                        # [1, 10, 100, 1000]
    time_ticks(first, last, 6, None)          # [(seconds, "14:00"), (seconds, "14:05"), ...]
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

EPOCH = datetime(1970, 1, 1)
MINUTE, HOUR, DAY = 60.0, 3600.0, 86400.0
STEPS = (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, MINUTE, 2 * MINUTE, 5 * MINUTE, 10 * MINUTE,
         15 * MINUTE, 30 * MINUTE, HOUR, 2 * HOUR, 3 * HOUR, 6 * HOUR, 12 * HOUR, DAY, 2 * DAY, 7 * DAY, 14 * DAY)
MONTHS = (1, 2, 3, 6)
MONDAY = 4 * DAY  # 5 January 1970, so that ticks a week apart fall on Mondays


class _Local(tzinfo):
    """Stands for the clock of this computer: timestamps are placed by it and shown without a zone."""


LOCAL = _Local()


@dataclass
class Axis:
    """The settings of one axis. See ``Chart.set_axis``."""

    minimum: float | None = None
    maximum: float | None = None
    log: bool = False
    zero: bool | None = None
    format: Callable[[Any], str] | None = None


def nice_ticks(low: float, high: float, target: int = 5) -> list[float]:
    """Round tick values from at or below ``low`` to at or above ``high`` (about ``target`` of them)."""
    if not (math.isfinite(low) and math.isfinite(high)):
        raise ValueError("axis limits must be finite numbers")
    if high < low:
        low, high = high, low
    if high - low <= max(abs(low), abs(high)) * 1e-12:
        high = low + (abs(low) * 0.1 or 1.0)
    raw = (high - low) / max(1, target)
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    first = math.floor(low / step) * step
    count = max(1, math.ceil((high - first) / step - 1e-9))
    digits = max(0, 2 - math.floor(math.log10(step)))
    return [round(first + number * step, digits) + 0.0 for number in range(count + 1)]  # + 0.0: no minus zero


def ticks_inside(low: float, high: float, target: int = 5) -> list[float]:
    """The round values between ``low`` and ``high``, for an axis that ends exactly there."""
    slack = (high - low) * 1e-9
    return [tick for tick in nice_ticks(low, high, target) if low - slack <= tick <= high + slack]


def log_floor(value: float) -> float:
    """The largest 1, 2 or 5 times a power of ten that is not above ``value``."""
    power = 10.0 ** math.floor(math.log10(value))
    return next((m * power for m in (5, 2) if m * power <= value * (1 + 1e-9)), power)


def log_ceil(value: float) -> float:
    """The smallest 1, 2 or 5 times a power of ten that is not below ``value``."""
    power = 10.0 ** math.floor(math.log10(value))
    return next((m * power for m in (1, 2, 5) if m * power >= value * (1 - 1e-9)), 10 * power)


def log_ticks(low: float, high: float, target: int = 5) -> list[float]:
    """Powers of ten between two positive limits, with 2 and 5 times them on a short axis."""
    first, last = math.floor(math.log10(low) - 1e-9), math.ceil(math.log10(high) + 1e-9)
    step = max(1, math.ceil((last - first) / max(1, target)))
    factors = (1, 2, 5) if last - first <= 2 else (1,)
    ticks = [m * 10.0 ** power for power in range(first, last + 1) if power % step == 0 for m in factors]
    inside = [tick for tick in ticks if low * (1 - 1e-9) <= tick <= high * (1 + 1e-9)]
    return inside if len(inside) > 1 else ticks_inside(low, high, target)


def shown(value: float) -> str:
    """A number for people: thousands separated, at most two decimals, no trailing zeros."""
    if value and (abs(value) < 0.1 or abs(value) >= 1e15):
        return f"{value:.3g}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def tick_labels(ticks: Sequence[float]) -> list[str]:
    """Labels for evenly spaced ``ticks``, with as many digits as it takes to tell them apart."""
    step = min((abs(b - a) for a, b in zip(ticks, ticks[1:])), default=0.0) or 1.0
    if step < 1e-4 or max(map(abs, ticks), default=0.0) >= 1e6:
        for digits in range(3, 18):
            labels = [f"{tick:.{digits}g}" for tick in ticks]
            if len(set(labels)) == len(ticks):
                break
        return labels
    decimals = next(d for d in range(8) if d == 7 or all(abs(round(t, d) - t) < step * 1e-3 for t in ticks))
    labels = [f"{tick:,.{decimals}f}" for tick in ticks]
    return [label.rstrip("0").rstrip(".") if "." in label else label for label in labels]


# -- dates and times -----------------------------------------------------------------------


def to_seconds(value: Any) -> tuple[float, tzinfo | None]:
    """A date, a datetime, ISO 8601 text or a POSIX timestamp as seconds, with the time zone it names. That of a
    timestamp is ``LOCAL``."""
    if isinstance(value, bool):
        raise ValueError(f"not a date or time: {value!r}")
    if isinstance(value, str):
        value = datetime.fromisoformat(value.strip())
    elif isinstance(value, (int, float)):
        datetime.fromtimestamp(value)  # raises when it is no time
        return float(value), LOCAL
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.timestamp(), value.tzinfo
        return (value - EPOCH).total_seconds(), None
    if isinstance(value, date):
        return (datetime(value.year, value.month, value.day) - EPOCH).total_seconds(), None
    raise ValueError(f"not a date or time: {value!r}")


def from_seconds(seconds: float, zone: tzinfo | None) -> datetime:
    """The moment that ``to_seconds`` turned into a number."""
    if zone is LOCAL:
        return datetime.fromtimestamp(seconds)
    if zone is not None:
        return datetime.fromtimestamp(seconds, zone)
    return EPOCH + timedelta(seconds=seconds)


def seconds_in(value: Any, zone: tzinfo | None) -> float:
    """Where a date or time lies on an axis in ``zone``. One without a zone is taken as the time on the clocks there, and an
    axis without a zone (None) shows one with a zone at the time on its own clocks."""
    seconds, own = to_seconds(value)
    if own is None and zone is not None:
        return _from_wall(seconds, zone)
    if own is not None and zone is None:
        return (from_seconds(seconds, own).replace(tzinfo=None) - EPOCH).total_seconds()
    return seconds


def _from_wall(wall: float, zone: tzinfo | None) -> float:
    """The seconds at which the clocks in ``zone`` show ``wall``."""
    if zone is None:
        return wall
    moment = EPOCH + timedelta(seconds=wall)
    return (moment if zone is LOCAL else moment.replace(tzinfo=zone)).timestamp()


def _offset(seconds: float, zone: tzinfo | None) -> float:
    """How far the clocks in ``zone`` are ahead at that moment."""
    if zone is None:
        return 0.0
    if zone is LOCAL:
        return float(time.localtime(seconds).tm_gmtoff)
    shift = from_seconds(seconds, zone).utcoffset()
    return shift.total_seconds() if shift else 0.0


def time_text(seconds: float, zone: tzinfo | None) -> str:
    """A date, with the time of day unless that is midnight."""
    moment = from_seconds(seconds, zone)
    day = f"{moment.day} {moment:%b} {moment.year}"
    if not (moment.hour or moment.minute or moment.second or moment.microsecond):
        return day
    if moment.microsecond:
        return f"{day} {moment:%H:%M:%S}.{moment.microsecond // 1000:03d}"
    return f"{day} {moment:%H:%M:%S}" if moment.second else f"{day} {moment:%H:%M}"


def time_ticks(low: float, high: float, target: int, zone: tzinfo | None) -> list[tuple[float, str]]:
    """Moments between two times that people would choose, with short labels: full minutes, midnights, first days of a month."""
    begin, end = low, high
    raw = (high - low) / max(1, target)
    step = next((step for step in STEPS if step >= raw), None)
    offset = _offset(low, zone)
    even = step is not None and step <= HOUR  # full hours stay full hours when the clocks change, midnights do not
    low, high = low + offset, high + (offset if even else _offset(high, zone))  # wall time, where midnights are whole days
    if step is not None:
        start = MONDAY if step >= 7 * DAY else 0.0
        first = math.ceil((low - start) / step - 1e-9)
        last = math.floor((high - start) / step + 1e-9)
        walls = [start + number * step for number in range(first, last + 1)]
    else:
        walls = _calendar(low, high, raw)
        step = 31 * DAY
    places = [wall - offset for wall in walls] if even else sorted({_from_wall(wall, zone) for wall in walls})
    slack = (end - begin) * 1e-9
    return [(place, _tick_text(from_seconds(place, zone), step)) for place in places if begin - slack <= place <= end + slack]


def _calendar(low: float, high: float, raw: float) -> list[float]:
    """The first days of months or years between two wall times."""
    first, last = EPOCH + timedelta(seconds=low), EPOCH + timedelta(seconds=high)
    months = next((count for count in MONTHS if count * 30.4 * DAY >= raw), 0)
    if not months:
        years = max(1.0, raw / (365.25 * DAY))
        power = 10 ** math.floor(math.log10(years))
        months = 12 * next(m * power for m in (1, 2, 5, 10) if m * power >= years * (1 - 1e-9))
    walls = []
    at = (first.year * 12 + first.month - 1) // months * months
    while at <= last.year * 12 + last.month - 1:
        if 12 <= at < 120_000:  # the years a datetime can hold
            wall = (datetime(at // 12, at % 12 + 1, 1) - EPOCH).total_seconds()
            if low - 1e-6 <= wall <= high + 1e-6:
                walls.append(wall)
        at += months
    return walls


def _tick_text(moment: datetime, step: float) -> str:
    if step > 14 * DAY:
        return str(moment.year) if moment.month == 1 else f"{moment:%b}"
    if step >= DAY or not (moment.hour or moment.minute or moment.second or moment.microsecond):
        return f"{moment.day} {moment:%b}"
    if step < 1:
        return f"{moment:%H:%M:%S}.{moment.microsecond // 1000:03d}"
    return f"{moment:%H:%M:%S}" if step < MINUTE else f"{moment:%H:%M}"


__all__ = ["LOCAL", "Axis", "from_seconds", "log_ceil", "log_floor", "log_ticks", "nice_ticks", "seconds_in", "shown", "tick_labels", "ticks_inside", "time_text",
           "time_ticks", "to_seconds"]
