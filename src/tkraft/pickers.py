"""Pickers for dates and times and a combobox that filters as you type. Standard library only.

``MonthCalendar``  a month shown in a grid. ``value`` is a ``datetime.date`` (or None), or a pair of dates
                   when ``range_mode`` is on. Keys: arrows move by a day or a week, Page Up and Page Down
                   by a month (Ctrl: a year), Home and End go to the first and last day of the month,
                   Enter or Space picks, T goes to today. ``minimum`` and ``maximum`` grey out the days
                   outside them, ``first_weekday`` is 0 for Monday to 6 for Sunday.
``DateField``      a field for a date, a time or both (``mode``). Type the value or press F4 (or the
                   arrow button) for a calendar. ``value`` is a ``datetime.date``, ``datetime.time`` or
                   ``datetime.datetime`` (or None when the field is empty); ``error`` says why the text is
                   not a valid value.
``AutoCombobox``   an entry with a drop-down list that keeps only the items that match what was typed
                   (not caring about case; items that start with it come first). Up and Down move in the
                   list, Enter picks, Escape closes it.

Each has ``value``, ``watch(callback)``, ``unwatch(callback)``, ``set_enabled(flag)`` and an ``on_change``
attribute called with the new value, like the field widgets of ``fields``.
"""

from __future__ import annotations

import calendar
import datetime
import tkinter as tk
from collections.abc import Callable, Iterable
from tkinter import font as tkfont
from typing import Any

try:  # inside the TKRad package (the designer and the tests)
    from . import look as look
    from . import model as models
except ImportError:  # next to the generated forms
    import look as look  # type: ignore[no-redef]
    import model as models  # type: ignore[no-redef]

MODES = ("date", "time", "datetime")
DEFAULT_FORMATS = {"date": "%Y-%m-%d", "time": "%H:%M", "datetime": "%Y-%m-%d %H:%M"}
ISO_FORMATS = {"date": ("%Y-%m-%d",), "time": ("%H:%M", "%H:%M:%S"), "datetime": ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S")}
ARROW = "\u25be"


# -- dates --------------------------------------------------------------------------------------------------------


def as_date(value: Any, name: str = "date") -> datetime.date | None:
    """A ``date`` from a date, a datetime, an ISO ``YYYY-MM-DD`` text or None; ValueError otherwise."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str):
        try:
            return datetime.datetime.strptime(value.strip(), "%Y-%m-%d").date()
        except ValueError:
            pass
    raise ValueError(f"The {name} must be a date or text like 2030-12-31, not {value!r}")


def add_months(day: datetime.date, months: int) -> datetime.date:
    """The same day number ``months`` later, or the last day of that month when it has no such day."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    month += 1
    if not datetime.MINYEAR <= year <= datetime.MAXYEAR:
        raise OverflowError("date out of range")
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


def month_grid(year: int, month: int, first_weekday: int) -> list[datetime.date]:
    """The 42 days (six weeks) shown for a month, starting on ``first_weekday`` (0 is Monday)."""
    first = datetime.date(year, month, 1)
    start = first - datetime.timedelta(days=(first.weekday() - first_weekday) % 7)
    days: list[datetime.date] = []
    for offset in range(42):
        try:
            days.append(start + datetime.timedelta(days=offset))
        except OverflowError:
            days.append(days[-1])
    return days


def _check_weekday(value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 6:
        raise ValueError("first_weekday must be a number from 0 (Monday) to 6 (Sunday)")
    return value


class MonthCalendar(look.StateOption, look.Watchable, tk.Frame):
    """One month in a grid, with a selected day (or a range of days) and today marked."""

    def __init__(
        self,
        master: tk.Misc,
        value: Any = None,
        minimum: Any = None,
        maximum: Any = None,
        first_weekday: int = 0,
        range_mode: bool = False,
        show_today: bool = True,
        state: str = "normal",
        **options: Any,
    ) -> None:
        super().__init__(master, takefocus=True, highlightthickness=1, borderwidth=0, **options)
        self._init_watch()
        self._check_state(state)
        self.range_mode = bool(range_mode)
        self.show_today = bool(show_today)
        self._first = _check_weekday(first_weekday)
        self._min = as_date(minimum, "minimum")
        self._max = as_date(maximum, "maximum")
        if self._min and self._max and self._min > self._max:
            raise ValueError("The minimum date is after the maximum date")
        self._override: dict[str, str] | None = None
        self._start: datetime.date | None = None
        self._end: datetime.date | None = None
        self._pending = False
        self._anchor: datetime.date | None = None
        self.on_activate: Callable[[datetime.date], Any] | None = None
        self._cursor = datetime.date.today()
        self._build()
        self.value = value
        if value in (None, ""):
            self._cursor = self._clamp(self._cursor)
        self._show(self._cursor)
        self.bind("<Key>", self._key)
        self.bind("<FocusIn>", lambda _e: self._paint())
        self.bind("<FocusOut>", lambda _e: self._paint())
        self.bind("<MouseWheel>", lambda e: self._step_month(-1 if e.delta > 0 else 1))
        self.bind("<Button-4>", lambda _e: self._step_month(-1))
        self.bind("<Button-5>", lambda _e: self._step_month(1))
        look.follow(self, self._paint)
        if state == "disabled":
            self.set_enabled(False)

    # -- construction
    def _build(self) -> None:
        pad = look.px(self, 4)
        self._head = tk.Frame(self, borderwidth=0, highlightthickness=0)
        self._head.pack(fill="x", padx=pad, pady=(pad, 0))
        self._prev = tk.Label(self._head, text="\u2039", padx=pad * 2, cursor="hand2")
        self._title = tk.Label(self._head, anchor="center")
        self._next = tk.Label(self._head, text="\u203a", padx=pad * 2, cursor="hand2")
        self._prev.pack(side="left")
        self._next.pack(side="right")
        self._title.pack(side="left", fill="x", expand=True)
        for label, step in ((self._prev, -1), (self._next, 1)):
            label.bind("<Button-1>", lambda _e, step=step: self._step_month(step))
        self._body = tk.Frame(self, borderwidth=0, highlightthickness=0)
        self._body.pack(padx=pad, pady=pad)
        self._weekdays = [tk.Label(self._body, width=3, anchor="center") for _ in range(7)]
        for column, label in enumerate(self._weekdays):
            label.grid(row=0, column=column, sticky="nsew")
        self._cells: list[tk.Label] = []
        for number in range(42):
            cell = tk.Label(self._body, width=3, anchor="center", borderwidth=0, highlightthickness=1, pady=look.px(self, 2))
            cell.grid(row=1 + number // 7, column=number % 7, sticky="nsew", padx=1, pady=1)
            cell.bind("<Button-1>", lambda _e, n=number: self._click(n))
            cell.bind("<Double-Button-1>", lambda _e, n=number: self._double(n))
            self._cells.append(cell)
        self._days: list[datetime.date] = []
        self._shown = (self._cursor.year, self._cursor.month)

    # -- properties
    @property
    def value(self) -> Any:
        if self.range_mode:
            return (self._start, self._end) if self._start and self._end else None
        return self._start

    @value.setter
    def value(self, value: Any) -> None:
        if self.range_mode:
            if value in (None, ""):
                start = end = None
            else:
                try:
                    first, second = value
                except (TypeError, ValueError):
                    raise ValueError("A range is a pair of dates") from None
                start, end = as_date(first), as_date(second)
                if start is None or end is None:
                    raise ValueError("A range needs two dates")
                start, end = min(start, end), max(start, end)
            self._check_in_limits(start, end)
            self._start, self._end, self._pending, self._anchor = start, end, False, start
        else:
            day = as_date(value)
            self._check_in_limits(day)
            self._start, self._end, self._anchor = day, day, day
        if self._start is not None:
            self._cursor = self._start
            self._show(self._start)
        else:
            self._paint()
        self._changed()

    def _check_in_limits(self, *days: datetime.date | None) -> None:
        for day in days:
            if day is not None and not self._allowed(day):
                raise ValueError(f"{day.isoformat()} is outside the allowed dates")

    @property
    def range(self) -> tuple[datetime.date, datetime.date] | None:
        return (self._start, self._end) if self._start and self._end else None

    @property
    def month(self) -> tuple[int, int]:
        """The (year, month) on display."""
        return self._shown

    @property
    def cursor(self) -> datetime.date:
        """The day the keys move: it is the selected day in single mode."""
        return self._cursor

    @property
    def first_weekday(self) -> int:
        return self._first

    @first_weekday.setter
    def first_weekday(self, value: int) -> None:
        self._first = _check_weekday(value)
        self._show(self._cursor)

    def set_limits(self, minimum: Any = None, maximum: Any = None) -> None:
        low, high = as_date(minimum, "minimum"), as_date(maximum, "maximum")
        if low and high and low > high:
            raise ValueError("The minimum date is after the maximum date")
        self._min, self._max = low, high
        cursor = self._clamp(self._cursor)
        if cursor == self._cursor:
            self._paint()
        else:  # the keys move from the cursor, and from a day outside the limits every step is refused
            self._cursor = cursor
            self._show(cursor)

    def apply_palette(self, palette: dict[str, str] | None) -> None:
        """Colours chosen by the designer for the preview (the theme gives them to a running program)."""
        self._override = palette
        self._paint()

    def _apply_enabled(self) -> None:
        self.configure(takefocus=1 if self.enabled else 0)
        self._paint()

    # -- showing
    def _allowed(self, day: datetime.date) -> bool:
        return (self._min is None or day >= self._min) and (self._max is None or day <= self._max)

    def _clamp(self, day: datetime.date) -> datetime.date:
        if self._min and day < self._min:
            return self._min
        if self._max and day > self._max:
            return self._max
        return day

    def _show(self, day: datetime.date) -> None:
        self._shown = (day.year, day.month)
        self._days = month_grid(day.year, day.month, self._first)
        self._paint()

    def _step_month(self, step: int) -> None:
        if not self.enabled:
            return
        year, month = self._shown
        try:
            target = add_months(datetime.date(year, month, 1), step)
        except OverflowError:
            return
        self._show(target)

    def _paint(self) -> None:
        if not self._cells:
            return
        palette = look.colours(self, self._override)
        disabled = not self.enabled
        try:
            focused = self.focus_get() is self
        except KeyError:  # focus is in a pop-down Tk has no widget name for
            focused = False
        self.configure(background=palette["surface"], highlightbackground=palette["border"], highlightcolor=palette["accent"])
        self.configure(highlightthickness=1)
        for frame in (self._head, self._body):
            frame.configure(background=palette["surface"])
        names = [calendar.day_abbr[(self._first + n) % 7][:2] for n in range(7)]
        small = tkfont.nametofont("TkDefaultFont")
        for label, name in zip(self._weekdays, names):
            label.configure(text=name, background=palette["surface"], foreground=palette["text_muted"], font=small)
        year, month = self._shown
        self._title.configure(text=f"{calendar.month_name[month]} {year}", background=palette["surface"], foreground=palette["text"])
        for arrow in (self._prev, self._next):
            arrow.configure(background=palette["surface"], foreground=palette["text"])
        today = datetime.date.today()
        low, high = self._range_bounds()
        for cell, day in zip(self._cells, self._days):
            outside = day.month != month
            selected = low is not None and low <= day <= high
            ends = day in (low, high) if low is not None else False
            if not self._allowed(day) or disabled:
                foreground, background = palette["text_disabled"], palette["surface"]
            elif ends or (selected and not self.range_mode):
                foreground, background = palette["accent_text"], palette["accent"]
            elif selected:
                foreground, background = palette["text"], look.blend(self, palette["surface"], palette["accent"], 0.35)
            else:
                foreground = palette["text_muted"] if outside else palette["text"]
                background = palette["surface"]
            ring = background
            if self.show_today and day == today:
                ring = palette["accent"] if not (ends or (selected and not self.range_mode)) else palette["accent_text"]
            elif focused and day == self._cursor and not (selected and not self.range_mode):
                ring = palette["accent"]
            weight = "bold" if self.show_today and day == today else "normal"
            font = tkfont.Font(font=small)
            font.configure(weight=weight)
            cell.configure(
                text=str(day.day), foreground=foreground, background=background, highlightbackground=ring,
                highlightcolor=ring, font=font,
            )
            cell._font_keep = font  # type: ignore[attr-defined]

    def _range_bounds(self) -> tuple[datetime.date | None, datetime.date | None]:
        if self._start is None:
            return None, None
        if self.range_mode and self._pending:
            return self._start, self._start
        return (self._start, self._end) if self._end else (self._start, self._start)

    # -- choosing
    def _click(self, number: int) -> None:
        if not self.enabled:
            return
        day = self._days[number]
        self.focus_set()
        if not self._allowed(day):
            return
        self._pick(day)

    def _double(self, number: int) -> None:
        day = self._days[number]
        if self.enabled and self._allowed(day) and self.on_activate is not None:
            self.on_activate(day)

    def _pick(self, day: datetime.date) -> None:
        self._cursor = day
        if self.range_mode:
            if not self._pending:
                self._start, self._end, self._pending, self._anchor = day, None, True, day
                self._show(day)
                return
            self._start, self._end = sorted((self._anchor or day, day))
            self._pending = False
            self._show(day)
            self._changed()
            return
        changed = self._start != day
        self._start = self._end = self._anchor = day
        self._show(day)
        if changed:
            self._changed()

    def select(self, day: Any) -> None:
        """Pick a day as a click would (the second call picks the end of a range)."""
        picked = as_date(day)
        if picked is None or not self._allowed(picked):
            raise ValueError("That day cannot be picked")
        self._pick(picked)

    def _move_to(self, target: datetime.date, extend: bool = False) -> None:
        if not self._allowed(target):
            return
        self._cursor = target
        if self.range_mode:
            if extend and self._anchor is not None:
                self._start, self._end = sorted((self._anchor, target))
                self._pending = False
                self._show(target)
                self._changed()
            else:
                self._show(target)
            return
        changed = self._start != target
        self._start = self._end = self._anchor = target
        self._show(target)
        if changed:
            self._changed()

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        key = event.keysym
        control = bool(event.state & 0x4)
        shift = bool(event.state & 0x1)
        cursor = self._cursor
        try:
            if key in {"Left", "Right", "Up", "Down"}:
                days = {"Left": -1, "Right": 1, "Up": -7, "Down": 7}[key]
                self._move_to(cursor + datetime.timedelta(days=days), shift)
            elif key in {"Prior", "Next"}:
                months = (-1 if key == "Prior" else 1) * (12 if control else 1)
                self._move_to(add_months(cursor, months), shift)
            elif key == "Home":
                self._move_to(cursor.replace(day=1), shift)
            elif key == "End":
                self._move_to(cursor.replace(day=calendar.monthrange(cursor.year, cursor.month)[1]), shift)
            elif key in {"t", "T"}:
                self._move_to(self._clamp(datetime.date.today()), shift)
            elif key in {"Return", "KP_Enter", "space"}:
                if self._allowed(cursor):
                    if self.range_mode or self._start != cursor:
                        self._pick(cursor)
                    if self.on_activate is not None and (not self.range_mode or not self._pending):
                        self.on_activate(cursor)
            else:
                return None
        except (OverflowError, ValueError):
            pass  # the first or last day the calendar knows
        return "break"


# -- the date and time field ---------------------------------------------------------------------------------------


def _moment(mode: str, value: Any) -> Any:
    """``value`` as the type of ``mode`` (date, time or datetime), or None; ValueError when it cannot be."""
    if value is None or value == "":
        return None
    if mode == "date":
        return as_date(value)
    if mode == "time":
        if isinstance(value, datetime.datetime):
            return value.time().replace(microsecond=0)
        if isinstance(value, datetime.time):
            return value
        if isinstance(value, str):
            for pattern in ISO_FORMATS["time"]:
                try:
                    return datetime.datetime.strptime(value.strip(), pattern).time()
                except ValueError:
                    continue
        raise ValueError(f"The time must be a time or text like 13:45, not {value!r}")
    if isinstance(value, datetime.datetime):
        return value.replace(microsecond=0)
    if isinstance(value, datetime.date):
        return datetime.datetime.combine(value, datetime.time())
    if isinstance(value, str):
        for pattern in ISO_FORMATS["datetime"] + ISO_FORMATS["date"]:
            try:
                return datetime.datetime.strptime(value.strip(), pattern)
            except ValueError:
                continue
    raise ValueError(f"The value must be a date and time or text like 2030-12-31 13:45, not {value!r}")


def check_date_format(mode: str, pattern: str) -> None:
    """ValueError unless ``pattern`` writes a ``mode`` value in a way that reads back to the same value."""
    try:
        sample = {"date": datetime.date(2030, 12, 31), "time": datetime.time(13, 45), "datetime": datetime.datetime(2030, 12, 31, 13, 45)}[mode]
        text = sample.strftime(pattern)
        parsed = datetime.datetime.strptime(text, pattern)
        if {"date": parsed.date(), "time": parsed.time(), "datetime": parsed}[mode] != sample:
            raise ValueError
    except ValueError:
        raise ValueError(f"{pattern!r} is not a format this field can read back") from None


class DateField(look.StateOption, look.Watchable, tk.Frame):
    """A date, a time or both, typed or picked from a calendar."""

    STATES = ("normal", "readonly", "disabled")

    def __init__(
        self,
        master: tk.Misc,
        mode: str = "date",
        value: Any = None,
        format: str = "",
        minimum: Any = None,
        maximum: Any = None,
        first_weekday: int = 0,
        state: str = "normal",
        placeholder: str = "",
        **options: Any,
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}, not {mode!r}")
        font = options.pop("font", "")
        foreground = options.pop("foreground", "")
        background = options.pop("background", "")
        super().__init__(master, highlightthickness=1, borderwidth=0, **({"background": background} if background else {}))
        if options:
            raise TypeError(f"DateField does not take {', '.join(sorted(options))}")
        self._init_watch()
        self.mode = mode
        self.format = format or DEFAULT_FORMATS[mode]
        self._check_format()
        self._first = _check_weekday(first_weekday)
        self._min = _moment(mode, minimum)
        self._max = _moment(mode, maximum)
        if self._min is not None and self._max is not None and self._min > self._max:
            raise ValueError("The minimum is after the maximum")
        self._value: Any = None
        self.error = ""
        self._focused = False
        self._popup: look.Popup | None = None
        self._init_state(state if state in self.STATES else "normal")
        self._placeholder = placeholder
        self._text = tk.StringVar(self)
        entry_options: dict[str, Any] = {"textvariable": self._text, "relief": "flat", "borderwidth": 0, "highlightthickness": 0}
        if font:
            entry_options["font"] = font
        if foreground:
            entry_options["foreground"] = foreground
        self.entry = tk.Entry(self, **entry_options)
        self._hint = look.Hint(self.entry, self._text, placeholder)
        self.button = tk.Label(self, text=ARROW, padx=look.px(self, 6), cursor="hand2")
        self.button.pack(side="right", fill="y")
        self.entry.pack(side="left", fill="both", expand=True, padx=(look.px(self, 4), 0), pady=look.px(self, 2))
        self.button.bind("<Button-1>", lambda _e: self.toggle_popup())
        self.entry.bind("<Return>", lambda _e: self._commit(True))
        self.entry.bind("<KP_Enter>", lambda _e: self._commit(True))
        self.entry.bind("<FocusIn>", lambda _e: self._focus(True))
        self.entry.bind("<FocusOut>", self._lost_focus)
        self.entry.bind("<F4>", lambda _e: self.toggle_popup())
        self.entry.bind("<Alt-Down>", lambda _e: self.toggle_popup())
        self.entry.bind("<Escape>", self._escape)
        self.entry.bind("<Up>", lambda e: self._step(1, e))
        self.entry.bind("<Down>", lambda e: self._step(-1, e))
        self.entry.bind("<Prior>", lambda e: self._step(1, e, month=True))
        self.entry.bind("<Next>", lambda e: self._step(-1, e, month=True))
        self.entry.bind("<Key>", self._typing, add="+")
        self._override: dict[str, str] | None = None
        self.calendar: MonthCalendar | None = None
        self.value = value
        self._apply_enabled()
        look.follow(self, self._style)
        self._style()

    def _check_format(self) -> None:
        check_date_format(self.mode, self.format)

    # -- the value
    @property
    def value(self) -> Any:
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        moment = _moment(self.mode, value)
        problem = self._limit_problem(moment)
        if problem:
            raise ValueError(problem)
        self._set(moment)

    def _set(self, moment: Any) -> None:
        changed = moment != self._value
        self._value = moment
        self.error = ""
        self._show_text()
        self._style()
        if changed:
            self._changed()

    def _show_text(self) -> None:
        self._text.set("" if self._value is None else self._value.strftime(self.format))

    def _limit_problem(self, moment: Any) -> str:
        if moment is None:
            return ""
        if self._min is not None and moment < self._min:
            return f"Must be on or after {self._min.strftime(self.format)}."
        if self._max is not None and moment > self._max:
            return f"Must be on or before {self._max.strftime(self.format)}."
        return ""

    def set_limits(self, minimum: Any = None, maximum: Any = None) -> None:
        low, high = _moment(self.mode, minimum), _moment(self.mode, maximum)
        if low is not None and high is not None and low > high:
            raise ValueError("The minimum is after the maximum")
        self._min, self._max = low, high

    @property
    def minimum(self) -> Any:
        return self._min

    @property
    def maximum(self) -> Any:
        return self._max

    @property
    def first_weekday(self) -> int:
        return self._first

    @first_weekday.setter
    def first_weekday(self, value: int) -> None:
        self._first = _check_weekday(value)

    @property
    def text(self) -> str:
        """What the entry shows right now."""
        return self._text.get()

    def _parse(self, text: str) -> Any:
        text = text.strip()
        if not text:
            return None
        for pattern in (self.format, *ISO_FORMATS[self.mode]):
            try:
                parsed = datetime.datetime.strptime(text, pattern)
            except ValueError:
                continue
            return {"date": parsed.date(), "time": parsed.time(), "datetime": parsed}[self.mode]
        example = {"date": datetime.date(2030, 12, 31), "time": datetime.time(13, 45), "datetime": datetime.datetime(2030, 12, 31, 13, 45)}[self.mode]
        raise ValueError(f"Enter a {self.mode.replace('datetime', 'date and time')} like {example.strftime(self.format)}.")

    def _read(self) -> Any:
        """The value of the text. Text nobody changed is the value itself: the format may not show its seconds."""
        text = self._text.get()
        if self._value is not None and text == self._value.strftime(self.format):
            return self._value
        return self._parse(text)

    def _commit(self, reformat: bool) -> bool:
        """Read the text. Returns True when it is a valid value (and is now the value)."""
        if self.state != "normal":
            return True
        try:
            moment = self._read()
        except ValueError as error:
            self.error = str(error)
            self._style()
            return False
        problem = self._limit_problem(moment)
        if problem:
            self.error = problem
            self._style()
            return False
        self.error = ""
        changed = moment != self._value
        self._value = moment
        if reformat:
            self._show_text()
        self._style()
        if changed:
            self._changed()
        return True

    def _typing(self, event: tk.Event) -> None:
        if event.keysym in {"Return", "Tab", "Escape", "Up", "Down", "Prior", "Next", "F4"}:
            return
        look.later(self, self._recheck)

    def _recheck(self) -> None:
        if self.state != "normal":
            return
        try:
            moment = self._read()
            problem = self._limit_problem(moment)
        except ValueError as error:
            problem = str(error)
            moment = None
        if not problem:
            self.error = ""
            if moment != self._value:
                self._value = moment
                self._changed()
        else:
            self.error = problem if self.error else ""  # shown on the first commit, not while typing
        self._style()

    def _step(self, direction: int, event: tk.Event, month: bool = False) -> str:
        if self.state != "normal":
            return "break"
        if self._popup is not None and self._popup.is_open:
            return "break"
        if not self._commit(True) and self._text.get().strip():
            return "break"
        base = self._value
        if base is None:  # an empty field starts from now
            now = datetime.datetime.now().replace(second=0, microsecond=0)
            start = {"date": now.date(), "time": now.time(), "datetime": now}[self.mode]
            if not self._limit_problem(start):
                self._set(start)
            return "break"
        shift = bool(event.state & 0x1)
        try:
            if self.mode == "time":
                moment = (datetime.datetime.combine(datetime.date.today(), base) + datetime.timedelta(hours=direction) if shift or month else datetime.datetime.combine(datetime.date.today(), base) + datetime.timedelta(minutes=direction)).time()
            elif month:
                moment = add_months(base, direction) if self.mode == "date" else datetime.datetime.combine(add_months(base.date(), direction), base.time())
            elif self.mode == "date":
                moment = base + datetime.timedelta(days=direction)
            else:
                moment = base + (datetime.timedelta(hours=direction) if shift else datetime.timedelta(days=direction))
        except OverflowError:
            return "break"
        if not self._limit_problem(moment):
            self._set(moment)
        return "break"

    def _escape(self, _event: tk.Event) -> str | None:
        if self._popup is not None and self._popup.is_open:
            self.close_popup()
            return "break"
        self._show_text()  # put back the value, dropping what was typed
        self.error = ""
        self._style()
        return None

    def _lost_focus(self, _event: tk.Event) -> None:
        self._focus(False)
        if self._popup is not None and self._popup.is_open:
            return
        self._commit(True)

    def _focus(self, focused: bool) -> None:
        self._focused = focused
        self._style()

    # -- the drop-down calendar
    def toggle_popup(self) -> None:
        if self._popup is not None and self._popup.is_open:
            self.close_popup()
        else:
            self.open_popup()

    def open_popup(self) -> None:
        if self.state != "normal" or (self._popup is not None and self._popup.is_open):
            return
        if not self._commit(True) and self._text.get().strip():
            self._show_text()  # the calendar starts from the last good value
        popup = look.Popup(self, on_close=self._popup_closed)
        self._popup = popup
        body = tk.Frame(popup, borderwidth=1, relief="solid")
        body.pack(fill="both", expand=True)
        today = datetime.date.today()
        self.calendar: MonthCalendar | None = None
        if self.mode != "time":
            current = self._value.date() if isinstance(self._value, datetime.datetime) else self._value
            low = self._min.date() if isinstance(self._min, datetime.datetime) else self._min if self.mode == "date" else None
            high = self._max.date() if isinstance(self._max, datetime.datetime) else self._max if self.mode == "date" else None
            calendar_widget = MonthCalendar(body, value=current, minimum=low, maximum=high, first_weekday=self._first)
            calendar_widget.apply_palette(look.colours(self, self._override))
            calendar_widget.pack()
            calendar_widget.on_change = self._calendar_picked
            calendar_widget.on_activate = lambda _day: self.close_popup()
            self.calendar = calendar_widget
            calendar_widget.focus_set()
        self._time_vars: tuple[tk.StringVar, tk.StringVar] | None = None
        if self.mode != "date":
            self._time_row(body)
        footer = tk.Frame(body, borderwidth=0)
        footer.pack(fill="x")
        now = tk.Label(footer, text="Today" if self.mode == "date" else "Now" if self.mode == "time" else "Now", cursor="hand2", padx=look.px(self, 8), pady=look.px(self, 3))
        now.pack(side="left")
        now.bind("<Button-1>", lambda _e: self._pick_now())
        self._decorate_popup(popup, body, footer, today)
        popup.update_idletasks()  # the calendar's own width is only known now
        popup.show(width=max(self.winfo_width(), popup.winfo_reqwidth()))
        popup.bind("<Return>", lambda _e: self.close_popup())

    def _decorate_popup(self, popup: tk.Misc, body: tk.Frame, footer: tk.Frame, today: datetime.date) -> None:
        palette = look.colours(self, self._override)
        for frame in (body, footer):
            frame.configure(background=palette["surface"])
        body.configure(highlightthickness=0)
        for child in footer.winfo_children():
            child.configure(background=palette["surface"], foreground=palette["accent"])
        popup.configure(background=palette["border"])
        for child in body.winfo_children():
            if isinstance(child, tk.Frame) and child is not footer and not isinstance(child, MonthCalendar):
                child.configure(background=palette["surface"])
                for part in child.winfo_children():
                    if isinstance(part, tk.Label):
                        part.configure(background=palette["surface"], foreground=palette["text"])
                    elif isinstance(part, tk.Spinbox):
                        part.configure(background=palette["surface"], foreground=palette["text"], buttonbackground=palette["surface_alt"])

    def _time_row(self, body: tk.Frame) -> None:
        row = tk.Frame(body, borderwidth=0)
        row.pack(fill="x", padx=look.px(self, 6), pady=look.px(self, 4))
        current = self._value if self._value is not None else datetime.datetime.now()
        stamp = current.time() if isinstance(current, datetime.datetime) else current
        hours, minutes = tk.StringVar(row, f"{stamp.hour:02d}"), tk.StringVar(row, f"{stamp.minute:02d}")
        self._time_vars = (hours, minutes)
        tk.Label(row, text="Time").pack(side="left")
        for variable, upper in ((hours, 23), (minutes, 59)):
            box = tk.Spinbox(row, from_=0, to=upper, width=3, textvariable=variable, format="%02.0f", wrap=True, command=self._time_picked, justify="center")
            box.pack(side="left", padx=look.px(self, 4))
            box.bind("<KeyRelease>", lambda _e: self._time_picked())
            box.bind("<Return>", lambda _e: self.close_popup())

    def _time_picked(self) -> None:
        if self._time_vars is None:
            return
        try:
            hour, minute = int(self._time_vars[0].get()), int(self._time_vars[1].get())
            stamp = datetime.time(hour, minute)
        except ValueError:
            return
        if self.mode == "time":
            moment: Any = stamp
        else:
            day = (self._value.date() if isinstance(self._value, datetime.datetime) else None) or (
                self.calendar.value if self.calendar is not None and self.calendar.value else datetime.date.today()
            )
            moment = datetime.datetime.combine(day, stamp)
        if not self._limit_problem(moment):
            self._set(moment)

    def _calendar_picked(self, day: Any) -> None:
        if day is None:
            return
        if self.mode == "date":
            moment: Any = day
        else:
            stamp = self._value.time() if isinstance(self._value, datetime.datetime) else datetime.time()
            if self._time_vars is not None:
                try:
                    stamp = datetime.time(int(self._time_vars[0].get()), int(self._time_vars[1].get()))
                except ValueError:
                    pass
            moment = datetime.datetime.combine(day, stamp)
        if not self._limit_problem(moment):
            self._set(moment)

    def _pick_now(self) -> None:
        now = datetime.datetime.now().replace(microsecond=0, second=0)
        moment = {"date": now.date(), "time": now.time(), "datetime": now}[self.mode]
        if self._limit_problem(moment):
            return
        self._set(moment)
        if self.calendar is not None:
            self.calendar.value = moment.date() if isinstance(moment, datetime.datetime) else moment
        self.close_popup()

    def close_popup(self) -> None:
        if self._popup is not None:
            self._popup.close()

    def _popup_closed(self) -> None:
        self._popup = None
        if self.winfo_exists() and self.enabled:
            self.entry.focus_set()

    # -- looking right
    def apply_palette(self, palette: dict[str, str] | None) -> None:
        self._override = palette
        self._style()

    def _style(self) -> None:
        if not self.winfo_exists():
            return
        palette = look.colours(self, self._override)
        themed = look.themed(self, self._override)
        background = palette["surface"] if themed else str(self.entry.cget("background"))
        ring = palette["danger"] if self.error else palette["accent"] if self._focused else palette["border"]
        self.configure(background=background, highlightbackground=ring, highlightcolor=ring, highlightthickness=1)
        if themed:
            self.entry.configure(
                background=background, foreground=palette["text"], insertbackground=palette["text"],
                disabledbackground=palette["surface_alt"], disabledforeground=palette["text_disabled"],
                readonlybackground=palette["surface_alt"], selectbackground=palette["accent"], selectforeground=palette["accent_text"],
            )
        self.button.configure(background=background, foreground=palette["text_muted"])
        self._hint.restyle(look.shown_background(self.entry), palette["text_muted"], self.entry.cget("font"))

    def _apply_enabled(self) -> None:
        self.entry.configure(state=self.state)
        self.button.configure(cursor="hand2" if self.state == "normal" else "")
        self._style()
        if self.state != "normal":
            self.close_popup()

    def configure_state(self, state: str) -> None:
        self.configure(state=state)


# -- autocomplete ------------------------------------------------------------------------------------------------------


def matches(items: Iterable[str], text: str) -> list[str]:
    """The items that contain ``text`` (case blind), the ones that start with it first."""
    needle = text.casefold()
    start: list[str] = []
    inside: list[str] = []
    for item in items:
        folded = item.casefold()
        if folded.startswith(needle):
            start.append(item)
        elif needle in folded:
            inside.append(item)
    return start + inside


class AutoCombobox(look.StateOption, look.Watchable, models.ModelClient, tk.Frame):
    """An entry whose drop-down list keeps only the items that match what has been typed."""

    STATES = ("normal", "readonly", "disabled")

    def __init__(
        self,
        master: tk.Misc,
        items: Iterable[str] = (),
        value: str = "",
        strict: bool = True,
        max_rows: int = 8,
        placeholder: str = "",
        state: str = "normal",
        model: Any = None,
        column: str = "",
        **options: Any,
    ) -> None:
        font = options.pop("font", "")
        foreground = options.pop("foreground", "")
        background = options.pop("background", "")
        super().__init__(master, highlightthickness=1, borderwidth=0, **({"background": background} if background else {}))
        if options:
            raise TypeError(f"AutoCombobox does not take {', '.join(sorted(options))}")
        if not isinstance(max_rows, int) or isinstance(max_rows, bool) or not 1 <= max_rows <= 50:
            raise ValueError("max_rows must be a whole number from 1 to 50")
        self._init_watch()
        self.strict = bool(strict)
        self.max_rows = max_rows
        self.column = column
        self._items: list[str] = []
        self._value = ""
        self._focused = False
        self._popup: look.Popup | None = None
        self._list: tk.Listbox | None = None
        self._shown: list[str] = []
        self._active = -1
        self._navigated = False
        self._dirty = False  # the text was typed, so the list shows only what matches it
        self._init_state(state if state in self.STATES else "normal")
        self._override: dict[str, str] | None = None
        self._text = tk.StringVar(self)
        entry_options: dict[str, Any] = {"textvariable": self._text, "relief": "flat", "borderwidth": 0, "highlightthickness": 0}
        if font:
            entry_options["font"] = font
        if foreground:
            entry_options["foreground"] = foreground
        self.entry = tk.Entry(self, **entry_options)
        self._hint = look.Hint(self.entry, self._text, placeholder)
        self.button = tk.Label(self, text=ARROW, padx=look.px(self, 6), cursor="hand2")
        self.button.pack(side="right", fill="y")
        self.entry.pack(side="left", fill="both", expand=True, padx=(look.px(self, 4), 0), pady=look.px(self, 2))
        self.button.bind("<Button-1>", lambda _e: self._toggle())
        self.entry.bind("<FocusIn>", lambda _e: self._focus(True))
        self.entry.bind("<FocusOut>", self._lost_focus)
        self.entry.bind("<Down>", lambda _e: self._arrow(1))
        self.entry.bind("<Up>", lambda _e: self._arrow(-1))
        self.entry.bind("<Next>", lambda _e: self._arrow(self.max_rows))
        self.entry.bind("<Prior>", lambda _e: self._arrow(-self.max_rows))
        self.entry.bind("<Return>", self._enter)
        self.entry.bind("<KP_Enter>", self._enter)
        self.entry.bind("<Escape>", self._escape)
        self.entry.bind("<F4>", lambda _e: self._toggle())
        self.entry.bind("<Key>", self._typing, add="+")
        self._placeholder_text = placeholder
        self.items = list(items)
        if model is not None:
            self.model = model
        self.value = value
        self._apply_enabled()
        look.follow(self, self._style)
        self._style()

    # -- items and value
    @property
    def items(self) -> list[str]:
        return list(self._items)

    @items.setter
    def items(self, items: Iterable[str]) -> None:
        self._items = [str(item) for item in items]
        if self._popup is not None and self._popup.is_open:
            self._refresh_list()

    def _model_changed(self, change: models.Change) -> None:
        source = self.model
        if source is None:
            self.items = []
            return
        key = models.first_key(source, self.column)
        self.items = [source.text(index, key) for index in range(source.count())] if key else []

    @property
    def value(self) -> str:
        return self._value

    @value.setter
    def value(self, value: str | None) -> None:
        text = "" if value is None else str(value)
        if text and self.strict:
            found = self._canonical(text)
            if found is None:
                raise ValueError(f"{text!r} is not one of the items")
            text = found
        self._accept(text)

    def _canonical(self, text: str) -> str | None:
        if text in self._items:  # two items may differ only in case
            return text
        return next((item for item in self._items if item.casefold() == text.casefold()), None)

    def _accept(self, text: str) -> None:
        changed = text != self._value
        self._value = text
        self._dirty = False
        self._text.set(text)
        if changed:
            self._changed()

    @property
    def text(self) -> str:
        """What the entry shows (what was typed until it is accepted)."""
        return self._text.get()

    @property
    def shown(self) -> list[str]:
        """The items the drop-down list shows right now."""
        return list(self._shown)

    @property
    def active(self) -> str | None:
        """The highlighted item of the list."""
        return self._shown[self._active] if 0 <= self._active < len(self._shown) else None

    @property
    def is_open(self) -> bool:
        return self._popup is not None and self._popup.is_open

    # -- the drop-down list
    def _typing(self, event: tk.Event) -> None:
        if self.state != "normal" or event.keysym in {"Return", "KP_Enter", "Escape", "Tab", "Up", "Down", "Next", "Prior", "F4", "Left", "Right", "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R"}:
            return
        before = self._text.get()  # Home, a copy or a function key edits nothing and must not filter the list
        look.later(self, lambda: self._text_edited() if self._text.get() != before else None)

    def _text_edited(self) -> None:
        self._navigated = False
        self._dirty = True
        self.open_list()

    def open_list(self) -> None:
        if self.state != "normal":
            return
        if self._popup is None or not self._popup.is_open:
            self._popup = look.Popup(self, on_close=self._popup_closed)
            frame = tk.Frame(self._popup, borderwidth=1, relief="solid")
            frame.pack(fill="both", expand=True)
            self._list = tk.Listbox(frame, activestyle="none", exportselection=False, borderwidth=0, highlightthickness=0, takefocus=False)
            self._list.pack(side="left", fill="both", expand=True)
            self._list.bind("<ButtonRelease-1>", self._clicked)
            self._list.bind("<Motion>", self._hover)
            self._list.bind("<MouseWheel>", lambda e: self._list.yview_scroll(-1 if e.delta > 0 else 1, "units"))  # type: ignore[union-attr]
            self._list.bind("<Button-4>", lambda _e: self._list.yview_scroll(-1, "units"))  # type: ignore[union-attr]
            self._list.bind("<Button-5>", lambda _e: self._list.yview_scroll(1, "units"))  # type: ignore[union-attr]
        self._refresh_list()

    def _refresh_list(self) -> None:
        listbox = self._list
        if listbox is None or self._popup is None:
            return
        typed = self._text.get() if self._dirty else ""
        self._shown = matches(self._items, typed) if typed else list(self._items)
        listbox.delete(0, tk.END)
        for item in self._shown:
            listbox.insert(tk.END, item)
        palette = look.colours(self, self._override)
        listbox.configure(
            background=palette["surface"], foreground=palette["text"], selectbackground=palette["accent"],
            selectforeground=palette["accent_text"], height=max(1, min(self.max_rows, len(self._shown))),
        )
        self._popup.configure(background=palette["border"])
        if not self._shown:
            self._popup.close()
            return
        exact = self._canonical(typed.strip()) if typed else None
        self._active = self._shown.index(exact) if exact in self._shown else 0 if typed else -1
        if self._value in self._shown and not typed:
            self._active = self._shown.index(self._value)
        self._highlight()
        self._popup.show(width=self.winfo_width())

    def _highlight(self) -> None:
        listbox = self._list
        if listbox is None:
            return
        listbox.selection_clear(0, tk.END)
        if 0 <= self._active < len(self._shown):
            listbox.selection_set(self._active)
            listbox.see(self._active)

    def _arrow(self, step: int) -> str:
        if self.state != "normal":
            return "break"
        if not self.is_open:
            self.open_list()
            return "break"
        self._navigated = True
        count = len(self._shown)
        if count:
            self._active = max(0, min(count - 1, self._active + step)) if self._active >= 0 or step < 0 else 0
            self._highlight()
        return "break"

    def _hover(self, event: tk.Event) -> None:
        if self._list is None:
            return
        index = self._list.nearest(event.y)
        if 0 <= index < len(self._shown) and index != self._active:
            self._active = index
            self._navigated = True
            self._highlight()

    def _clicked(self, event: tk.Event) -> None:
        if self._list is None:
            return
        index = self._list.nearest(event.y)
        if 0 <= index < len(self._shown):
            self._accept(self._shown[index])
            self.close_list()
            self.entry.icursor(tk.END)

    def _enter(self, _event: tk.Event) -> str:
        if self.state != "normal":
            return "break"
        if self.is_open and 0 <= self._active < len(self._shown) and (self._navigated or self._text.get().strip()):
            self._accept(self._shown[self._active])
            self.close_list()
        else:
            self._resolve()
            self.close_list()
        self.entry.icursor(tk.END)
        return "break"

    def _escape(self, _event: tk.Event) -> str | None:
        if self.is_open:
            self.close_list()
            return "break"
        self._text.set(self._value)
        self._dirty = False
        return None

    def _toggle(self) -> None:
        if self.state != "normal":
            return
        if self.is_open:
            self.close_list()
        else:
            self.entry.focus_set()
            self._navigated = False
            self.open_list()

    def close_list(self) -> None:
        if self._popup is not None:
            self._popup.close()

    def _popup_closed(self) -> None:
        self._popup = None
        self._list = None
        self._shown = []

    def _resolve(self) -> None:
        """Turn the typed text into a value: an item with that text, else the old value (or the text itself)."""
        if self._text.get() == self._value:
            self._dirty = False
            return
        typed = self._text.get().strip()
        found = self._canonical(typed) if typed else None
        if found is not None:
            self._accept(found)
        elif not typed:
            self._accept("")
        elif self.strict:
            self._text.set(self._value)
            self._dirty = False
        else:
            self._accept(typed)

    def _lost_focus(self, _event: tk.Event) -> None:
        self._focus(False)
        self._resolve()
        look.later(self, self.close_list)

    def _focus(self, focused: bool) -> None:
        self._focused = focused
        self._style()

    # -- looking right
    def apply_palette(self, palette: dict[str, str] | None) -> None:
        self._override = palette
        self._style()

    def _style(self) -> None:
        if not self.winfo_exists():
            return
        palette = look.colours(self, self._override)
        themed = look.themed(self, self._override)
        background = palette["surface"] if themed else str(self.entry.cget("background"))
        ring = palette["accent"] if self._focused else palette["border"]
        self.configure(background=background, highlightbackground=ring, highlightcolor=ring, highlightthickness=1)
        if themed:
            self.entry.configure(
                background=background, foreground=palette["text"], insertbackground=palette["text"],
                disabledbackground=palette["surface_alt"], disabledforeground=palette["text_disabled"],
                readonlybackground=palette["surface_alt"], selectbackground=palette["accent"], selectforeground=palette["accent_text"],
            )
        self.button.configure(background=background, foreground=palette["text_muted"])
        self._hint.restyle(look.shown_background(self.entry), palette["text_muted"], self.entry.cget("font"))

    def _apply_enabled(self) -> None:
        self.entry.configure(state=self.state)
        self.button.configure(cursor="hand2" if self.state == "normal" else "")
        self._style()
        if self.state != "normal":
            self.close_list()


__all__ = ["AutoCombobox", "DateField", "MonthCalendar", "add_months", "as_date", "matches", "month_grid"]
