"""DurationField, a field for a length of time. Standard library only.

    DurationField(parent, value=datetime.timedelta(minutes=90))    # .value is a timedelta, or None

It is read like the other pickers (see ``pickers.TimeField``): typed text is read on Enter and when the field is left,
and Up and Down (or the wheel) change the part the cursor is in, carrying into the next one. ``parse_duration`` and
``format_duration`` are the reading and the writing on their own.
"""

from __future__ import annotations

import datetime
import re
import tkinter as tk
from decimal import Decimal
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import look as look
from .pickers import _Limited

LONGEST = datetime.timedelta(days=99999)  # a longer length of time is a typing mistake, not a duration
MAX_TEXT = 40
_ZERO = datetime.timedelta(0)
_SECONDS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
_UNIT = r"(?:days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)(?![a-z])"
_PART = re.compile(rf"\s*(\d+(?:[.,]\d+)?)\s*({_UNIT})")
_CLOCK = re.compile(r"\s*(\d+):([0-5]?\d)(?::([0-5]?\d))?")
_BARE = re.compile(r"\s*(\d+(?:[.,]\d+)?)")
_WRITTEN = re.compile(rf"(\d+(?:[.,]\d+)?)(\s*{_UNIT})?")  # a number and, when it has one, its unit
_SMALLER = {"d": "h", "h": "m", "m": "s", "s": "s"}
_PYTHON = re.compile(r"(-?\d+) days?, (\d+):([0-5]\d):([0-5]\d)(?:\.\d+)?")  # str() of a timedelta of a day or more


def _number(text: str) -> Decimal:
    return Decimal(text.replace(",", "."))


def _seconds_of(text: str) -> Decimal | None:
    """The seconds in ``text`` (without a sign), or None when it is no duration."""
    total, at, rank = Decimal(0), 0, len(_SECONDS)
    units = list(_SECONDS)[::-1]  # s, m, h, d: the rank of a unit is its place here
    while found := _PART.match(text, at):
        unit = found[2][0]
        if units.index(unit) >= rank:
            return None  # the units go from large to small, each once
        rank = units.index(unit)
        total += _number(found[1]) * _SECONDS[unit]
        at = found.end()
    if at == len(text):
        return total if at else None
    if (clock := _CLOCK.match(text, at)) and clock.end() == len(text):
        if at and rank != units.index("d"):
            return None  # only days go before a clock reading
        return total + int(clock[1]) * 3600 + int(clock[2]) * 60 + int(clock[3] or 0)
    if (bare := _BARE.match(text, at)) and bare.end() == len(text):
        if not at:
            return _number(bare[1]) * 60  # a number alone is minutes
        if rank:  # "1h30": the number takes the next smaller unit
            return total + _number(bare[1]) * _SECONDS[units[rank - 1]]
    return None


def _numbers_of(text: str) -> list[tuple[int, str]]:
    """Where each number of a duration ends, its unit included, and which unit it counts: ``d``, ``h``, ``m`` or ``s``."""
    written = text.lower()
    found: list[tuple[int, str]] = []
    for number in _WRITTEN.finditer(written):
        if number[2]:
            unit = number[2].strip()[0]
        elif written[: number.start()].rstrip().endswith(":"):
            unit = _SMALLER[found[-1][1]] if found else "m"
        elif written[number.end() :].lstrip().startswith(":"):
            unit = "h"
        else:  # "1h30" takes the next smaller unit; a number alone is minutes
            unit = _SMALLER[found[-1][1]] if found else "m"
        found.append((number.end(), unit))
    return found


def parse_duration(text: str) -> datetime.timedelta:
    """A length of time from text such as ``1:30``, ``90m``, ``1h 30m``, ``2d 04:30`` or ``-45s``. A number alone is
    minutes, ``1:30`` is hours and minutes, and parts of a second are dropped. ValueError when it is none."""
    written = str(text).strip().lower().replace("\u2212", "-")
    seconds: Decimal | None = None
    if len(written) <= MAX_TEXT:
        if found := _PYTHON.fullmatch(written):
            seconds = Decimal(int(found[1]) * 86400 + int(found[2]) * 3600 + int(found[3]) * 60 + int(found[4]))
        else:
            negative = written.startswith("-")
            seconds = _seconds_of(written[1:] if negative else written)
            if seconds is not None and negative:
                seconds = -seconds
    if seconds is None or abs(seconds) > LONGEST.total_seconds():
        raise ValueError(f"{text!r} is not a duration")
    return datetime.timedelta(seconds=int(seconds))


def format_duration(value: datetime.timedelta, seconds: bool = True, days: bool = False) -> str:
    """``30:05:09``, or with ``days`` ``1d 06:05:09``; without ``seconds`` they are left out. Parts of a second are dropped."""
    whole = abs(value) // datetime.timedelta(seconds=1)
    if not seconds:
        whole -= whole % 60
    sign = "-" if value < _ZERO and whole else ""
    minutes, second = divmod(whole, 60)
    hours, minute = divmod(minutes, 60)
    if days:
        day, hour = divmod(hours, 24)
        clock = f"{day}d {hour:02d}:{minute:02d}"
    else:
        clock = f"{hours}:{minute:02d}"
    return f"{sign}{clock}:{second:02d}" if seconds else f"{sign}{clock}"


class DurationField(_Limited):
    """A length of time, typed or stepped. ``value`` is a ``datetime.timedelta``, or None while the field is empty.

    ``seconds`` shows and keeps seconds, ``days`` shows whole days as a part of their own (without it the hours go
    past 24), ``step`` is how many minutes Up and Down change, and ``negative`` allows lengths below zero."""

    posts_on_exit = True  # bound to a record, what is typed is stored when the field is left, not on every key

    def __init__(self, master: tk.Misc, value: Any = None, seconds: bool = True, days: bool = False, step: int = 1,
                 minimum: Any = None, maximum: Any = None, negative: bool = False, state: str = "normal",
                 placeholder: str | None = None, **options: Any) -> None:
        self.seconds, self.days, self.negative = bool(seconds), bool(days), bool(negative)
        self.step = ctl.whole(step, "step", 1, 720)
        self._set_limits(minimum, maximum)
        if placeholder is None:
            placeholder = ("0d " if self.days else "") + "hh:mm" + (":ss" if self.seconds else "")
        super().__init__(master, value, state, placeholder, **options)
        self.tkrad_problem = self._text_problem  # the validator asks the field
        for key, direction in (("<Up>", 1), ("<Down>", -1), ("<Prior>", 10), ("<Next>", -10)):
            self.entry.bind(key, lambda _event, direction=direction: self._move(direction))
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.entry.bind(sequence, self._wheel)

    # -- reading and writing
    def _clean(self, value: Any) -> datetime.timedelta | None:
        if value is None or value == "":
            return None
        if isinstance(value, str):
            value = parse_duration(value)
        if not isinstance(value, datetime.timedelta):
            raise ValueError(f"The value must be a timedelta or text like 1:30, not {value!r}")
        if abs(value) > LONGEST:
            raise ValueError(f"The value {value} is longer than {LONGEST.days} days")
        unit = datetime.timedelta(seconds=1 if self.seconds else 60)
        whole = abs(value) // unit * unit
        return -whole if value < _ZERO else whole

    def _text_of(self, value: datetime.timedelta) -> str:
        return format_duration(value, self.seconds, self.days)

    def _read_text(self, text: str) -> datetime.timedelta | None:
        try:
            return self._clean(parse_duration(text))
        except ValueError:
            example = self._text_of(datetime.timedelta(hours=1, minutes=30))
            raise ValueError(f"Enter a duration like {example} or 1h 30m.") from None

    # -- limits
    def _set_limits(self, minimum: Any, maximum: Any) -> None:
        low, high = self._clean(minimum), self._clean(maximum)
        if not self.negative and any(limit is not None and limit < _ZERO for limit in (low, high)):
            raise ValueError(f"A negative minimum or maximum needs negative=True, not {minimum!r} and {maximum!r}")
        if low is not None and high is not None and low > high:
            raise ValueError(f"The minimum {minimum!r} is more than the maximum {maximum!r}")
        self._min, self._max = low, high

    def _limit_problem(self, value: Any) -> str:
        if value is None:
            return ""
        if value < _ZERO and not self.negative:
            return "Must not be negative."
        if self._min is not None and value < self._min:
            return f"Must be at least {self._text_of(self._min)}."
        if self._max is not None and value > self._max:
            return f"Must be at most {self._text_of(self._max)}."
        return ""

    def _text_problem(self) -> str:
        """Why the text is not an allowed value, or an empty text."""
        try:
            return self._limit_problem(self._read())
        except ValueError as error:
            return str(error)

    # -- stepping
    def _part(self) -> int:
        """The part of the full form that counts what the caret stands on, in the text as it is now."""
        numbers = _numbers_of(self._text.get())
        if not numbers:
            return 0
        caret = self.entry.index("insert")
        unit = next((unit for end, unit in numbers if caret <= end), numbers[-1][1])
        shown = ["d", "h", "m", "s"][0 if self.days else 1 : 4 if self.seconds else 3]
        if unit not in shown:  # without days the hours hold them, without seconds the minutes are the smallest
            unit = "h" if unit == "d" else "m"
        return shown.index(unit)

    def _select_part(self, part: int) -> None:
        spans = [found.span() for found in re.finditer(r"\d+", self._text.get())]
        if spans:
            start, end = spans[min(part, len(spans) - 1)]
            self.entry.selection_range(start, end)
            self.entry.icursor(end)

    def _move(self, direction: int) -> str:
        if self.state != "normal":
            return "break"
        part = self._part()  # before the text is put in its full form
        if not self._commit(True) and self._text.get().strip():
            return "break"
        if not look.alive(self):  # on_change destroyed the field
            return "break"
        if self._value is None:
            value = _ZERO if not self._limit_problem(_ZERO) else self._min if self._min is not None else self._max
            part = 0
        else:
            units = [86400] if self.days else []
            units += [3600, 60 * self.step, 1] if self.seconds else [3600, 60 * self.step]
            value = self._value + datetime.timedelta(seconds=direction * units[min(part, len(units) - 1)])
        if value is not None and abs(value) <= LONGEST and not self._limit_problem(value):
            self._set(value)
        if look.alive(self):
            self._select_part(part)
        return "break"

    def _wheel(self, event: tk.Event) -> str | None:
        if not self._entry_focus or self.state != "normal":
            return None  # the wheel is for what scrolls around the field
        up = event.num == 4 or (event.num != 5 and event.delta > 0)
        return self._move(1 if up else -1)

    # -- there is no panel
    def open_popup(self) -> None:
        """A duration has no panel to pick from."""

    def _parts(self) -> tuple[list[tk.Widget], list[tk.Widget]]:
        return [], []

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        fieldbox.FieldBox._dress(self, palette, field, ink, muted)
        self._hint.restyle(field, palette["text_muted" if self.state == "normal" else "text_disabled"], self.entry.cget("font"))


__all__ = ["DurationField", "format_duration", "parse_duration"]
