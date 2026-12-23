"""Fields for a span of days and for a moment. Standard library only.

``DateRangeField``  a field that shows "start to end". F4 (or the icon) opens a panel with two months side by
                    side: the first click sets the start, the second the end (an earlier second click becomes the
                    start). Keys in the panel: arrows move by a day or a week, Page Up and Page Down by a month
                    (Ctrl: a year), Home and End go to the first and last day of the month, Enter or Space
                    chooses, T goes to today, Escape closes. ``value`` is a pair of ``datetime.date`` or None.
                    ``minimum`` and ``maximum`` bound both ends, ``max_days`` bounds the length (both ends
                    counted), ``quick`` names the ready made choices to offer (see ``QUICK``).
``DateTimeField``   a ``pickers.DateField`` and a ``pickers.TimeField`` side by side that hold one
                    ``datetime.datetime``. ``value`` is None until both parts are filled in.

Both have ``value``, ``watch(callback)``, ``unwatch(callback)``, ``on_change``, a ``<<Changed>>`` event, a
``state`` of normal, readonly or disabled, and take a ``tk.StringVar`` as ``variable`` that holds the value as
ISO text ("2030-12-01 to 2030-12-31", "2030-12-31 13:45").
"""

from __future__ import annotations

import calendar
import datetime
import tkinter as tk
from collections.abc import Callable, Iterable
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import look as look
from . import pickers as pickers
from . import press as press

QUICK = ("today", "last_7_days", "this_month", "last_month")
QUICK_LABELS = {"today": "Today", "last_7_days": "Last 7 days", "this_month": "This month", "last_month": "Last month"}
BETWEEN = " to "
EXAMPLE = (datetime.date(2030, 12, 1), datetime.date(2030, 12, 31))
LAST_MONTH_INDEX = datetime.MAXYEAR * 12 - 1  # months are counted from January of year 1

Span = tuple[datetime.date, datetime.date]


def quick_range(name: str, today: datetime.date) -> Span:
    """The first and last day of one of the ``QUICK`` choices, seen from ``today``."""
    if name == "today":
        return today, today
    if name == "last_7_days":
        return today - datetime.timedelta(days=6), today
    first = today.replace(day=1)
    if name == "this_month":
        return first, today.replace(day=calendar.monthrange(today.year, today.month)[1])
    if name == "last_month":
        end = first - datetime.timedelta(days=1)
        return end.replace(day=1), end
    raise ValueError(f"quick must name choices out of {', '.join(QUICK)}, not {name!r}")


def _length(span: Span) -> int:
    return (span[1] - span[0]).days + 1


def _month_index(day: datetime.date) -> int:
    return (day.year - 1) * 12 + day.month - 1


def _month_of(index: int) -> tuple[int, int]:
    return index // 12 + 1, index % 12 + 1


def _check_variable(variable: Any) -> None:
    if variable is not None and not isinstance(variable, tk.StringVar):
        raise ValueError(f"variable must be a tk.StringVar, not {variable!r}")


class _Months(ctl.Control):
    """Two months drawn side by side, on which a range is picked. It belongs to the panel of a ``DateRangeField``,
    which gives the limits and takes the chosen range."""

    CELL = (36, 32)
    TITLE, WEEKDAYS, PAD, BETWEEN_MONTHS = 32, 24, 8, 16

    def __init__(self, master: tk.Misc, field: DateRangeField) -> None:
        self.field = field
        self.pending: datetime.date | None = None  # the start, while the end is still to be chosen
        self.on_turn: Callable[[], Any] | None = None
        self._preview: datetime.date | None = None
        self._hot: datetime.date | None = None
        start = field.value[0] if field.value else datetime.date.today()
        self.cursor = self._clamp(start)
        self._left = min(_month_index(self.cursor), LAST_MONTH_INDEX - 1)
        low, high = field.minimum, field.maximum
        if high is not None and self._left + 1 > _month_index(high) and self._left > (0 if low is None else _month_index(low)):
            self._left -= 1  # a second month with nothing to choose is of no use: show the one before instead
        super().__init__(master)
        cell_wide, cell_high = self.px(self.CELL[0]), self.px(self.CELL[1])
        self.configure(width=2 * self.px(self.PAD) + 14 * cell_wide + self.px(self.BETWEEN_MONTHS),
                       height=self.px(self.TITLE) + self.px(self.WEEKDAYS) + 6 * (cell_high + self.px(1)) + self.px(self.PAD))
        self.listen("<Button-1>", self._click)
        self.listen("<Motion>", self._motion)
        self.listen("<Leave>", lambda _event: self._point_at(None))
        self.listen("<Key>", self._key)
        self.listen("<MouseWheel>", lambda event: self.turn(-1 if event.delta > 0 else 1))
        self.listen("<Button-4>", lambda _event: self.turn(-1))
        self.listen("<Button-5>", lambda _event: self.turn(1))

    @property
    def shown(self) -> tuple[tuple[int, int], tuple[int, int]]:
        """The (year, month) of the left and of the right month."""
        return _month_of(self._left), _month_of(self._left + 1)

    # -- what may be chosen
    def _bounds(self) -> Span:
        low = self.field.minimum or datetime.date.min
        high = self.field.maximum or datetime.date.max
        if self.pending is not None and self.field.max_days is not None:
            reach, anchor = self.field.max_days - 1, self.pending.toordinal()
            low = max(low, datetime.date.fromordinal(max(anchor - reach, 1)))
            high = min(high, datetime.date.fromordinal(min(anchor + reach, datetime.date.max.toordinal())))
        return low, high

    def _clamp(self, day: datetime.date) -> datetime.date:
        low, high = self._bounds()
        return min(max(day, low), high)

    def _allowed(self, day: datetime.date) -> bool:
        low, high = self._bounds()
        return low <= day <= high

    # -- choosing and moving
    def pick(self, day: datetime.date) -> None:
        """Choose ``day``: the first time it is the start, the second time the other end."""
        if not self._allowed(day):
            return
        self.cursor = self._preview = day
        if self.pending is None:
            self.pending = day
            self.invalidate()
            self.field._tell_status()
            return
        first, self.pending = self.pending, None
        self.field._choose((min(first, day), max(first, day)))

    def turn(self, step: int) -> None:
        """Show the month before (-1) or after (1); the day the keys are on goes along."""
        self._left = min(max(self._left + step, 0), LAST_MONTH_INDEX - 1)
        try:
            self.cursor = self._clamp(pickers.add_months(self.cursor, step))
        except OverflowError:
            pass  # the first or last month the calendar knows
        self.invalidate()

    def _move(self, day: datetime.date) -> None:
        self.cursor = self._preview = self._clamp(day)
        index = _month_index(self.cursor)
        if index < self._left:
            self._left = index
        elif index > self._left + 1:
            self._left = index - 1
        self.invalidate()

    def _key(self, event: tk.Event) -> str | None:
        key, cursor = event.keysym, self.cursor
        try:
            if key in ("Left", "Right", "Up", "Down"):
                self._move(cursor + datetime.timedelta(days={"Left": -1, "Right": 1, "Up": -7, "Down": 7}[key]))
            elif key in ("Prior", "Next"):
                months = (-1 if key == "Prior" else 1) * (12 if int(event.state) & 0x4 else 1)
                self._move(pickers.add_months(cursor, months))
            elif key == "Home":
                self._move(cursor.replace(day=1))
            elif key == "End":
                self._move(cursor.replace(day=calendar.monthrange(cursor.year, cursor.month)[1]))
            elif key in ("t", "T"):
                self._move(datetime.date.today())
            elif key in ("Return", "KP_Enter", "space"):
                if 0 <= _month_index(cursor) - self._left <= 1:
                    self.pick(cursor)
                else:
                    self._move(cursor)  # the arrows turned away from it: show the day before choosing it
            else:
                return None
        except OverflowError:
            pass  # the first or last day the calendar knows
        return "break"

    # -- the pointer
    def _origin(self, side: int) -> tuple[int, int]:
        """Where the days of the left (0) or right (1) month start."""
        return (self.px(self.PAD) + side * (7 * self.px(self.CELL[0]) + self.px(self.BETWEEN_MONTHS)),
                self.px(self.TITLE) + self.px(self.WEEKDAYS))

    def _days(self, side: int) -> list[tuple[int, datetime.date]]:
        """The days of one month and their places in its grid of six weeks."""
        year, month = _month_of(self._left + side)
        first = datetime.date(year, month, 1)
        offset = (first.weekday() - self.field.first_weekday) % 7  # empty places before the first of the month
        return [(offset + number, first.replace(day=number + 1)) for number in range(calendar.monthrange(year, month)[1])]

    def centre(self, day: datetime.date) -> tuple[int, int]:
        """The middle of the cell of a day that is shown; ValueError when its month is not."""
        side = _month_index(day) - self._left
        if side not in (0, 1):
            raise ValueError(f"{day.isoformat()} is not shown")
        place = next(place for place, other in self._days(side) if other == day)
        wide, high = self.px(self.CELL[0]), self.px(self.CELL[1])
        left, top = self._origin(side)
        return left + place % 7 * wide + wide // 2, top + place // 7 * (high + self.px(1)) + high // 2

    def _at(self, x: int, y: int) -> datetime.date | None:
        wide, step = self.px(self.CELL[0]), self.px(self.CELL[1]) + self.px(1)
        for side in (0, 1):
            left, top = self._origin(side)
            column, row = (x - left) // wide, (y - top) // step
            if 0 <= column < 7 and 0 <= row < 6:
                return dict(self._days(side)).get(row * 7 + column)
        return None

    def _click(self, event: tk.Event) -> None:
        day = self._at(event.x, event.y)
        if day is not None:
            self.pick(day)

    def _motion(self, event: tk.Event) -> None:
        day = self._at(event.x, event.y)
        usable = day is not None and self._allowed(day)
        self.configure(cursor="hand2" if usable else "")
        self._point_at(day if usable else None)

    def _point_at(self, day: datetime.date | None) -> None:
        if self.classic or day == self._hot:  # a classic style lights nothing up under the pointer
            return
        self._hot = day
        if self.pending is not None:
            self._preview = day or self.cursor
        self.invalidate()

    # -- drawing
    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        wide, high = self.px(self.CELL[0]), self.px(self.CELL[1])
        small, bold = self.font(0.9), self.font(weight="bold")
        for side in (0, 1):
            year, month = _month_of(self._left + side)
            left, top = self._origin(side)
            self.create_text(left + 7 * wide // 2, self.px(self.TITLE) // 2, text=f"{calendar.month_name[month]} {year}",
                             fill=palette["text"], font=bold, tags=f"title{side}")
            for column in range(7):
                name = calendar.day_abbr[(self.field.first_weekday + column) % 7][:2]
                self.create_text(left + column * wide + wide // 2, top - self.px(self.WEEKDAYS) // 2, text=name,
                                 fill=palette["text_muted"], font=small)
            for place, day in self._days(side):
                x, y = left + place % 7 * wide, top + place // 7 * (high + self.px(1))
                self._draw_day(day, place % 7, x, y, palette)

    def _span_shown(self) -> Span | None:
        if self.pending is None:
            return self.field.value
        other = self._preview or self.pending
        return min(self.pending, other), max(self.pending, other)

    def _draw_day(self, day: datetime.date, column: int, x: int, y: int, palette: dict[str, str]) -> None:
        wide, high = self.px(self.CELL[0]), self.px(self.CELL[1])
        classic, usable, today = self.classic, self._allowed(day), day == datetime.date.today()
        span = self._span_shown()
        inside = span is not None and span[0] <= day <= span[1]
        end = inside and day in span
        fill, outline, thick, radius, corners = "", "", 1, 0 if classic else 6, "all"
        ink = palette["text"] if usable else palette["text_disabled"]
        if inside and not usable:
            fill, radius = palette["surface_alt"], 0
        elif inside and classic:
            fill, ink = look.chosen(self, palette, self._focused)
        elif end and (self.pending is None or day == self.pending):
            fill, ink = palette["accent"], palette["accent_text"]
            if span[0] != span[1]:
                corners = "left" if day == span[0] else "right"
        elif end:  # the end that would be chosen
            fill, outline = palette["accent_soft"], palette["accent"]
        elif inside:
            fill = palette["accent_soft"]
            corners, radius = ("left", 6) if column == 0 else ("right", 6) if column == 6 else ("all", 0)
        elif usable and day == self._hot:
            fill = palette["surface_alt"]
        if today and not end:
            outline = palette["text"] if classic else palette["accent"]
        if self._focused and day == self.cursor:
            if fill and (classic and inside or end):  # the focus colour would not show on a filled day
                outline = ink
            else:
                outline = look.style_colour(self, "focus", palette["accent"])
            thick = 2
        if fill or outline:
            self.round_rect(x, y, x + wide, y + high, self.px(radius) if radius else 0, fill, outline, self.px(thick),
                            tags=f"box{day.isoformat()}", corners=corners)
        self.create_text(x + wide // 2, y + high // 2, text=str(day.day), fill=ink, font=self.font(weight="bold" if end or today else "normal"),
                         tags=f"day{day.isoformat()}")


class DateRangeField(pickers._TypedField):
    """A first and a last day, typed as "2030-12-01 to 2030-12-31" or picked from two months."""

    ICON = "calendar"

    def __init__(
        self,
        master: tk.Misc,
        value: Any = None,
        minimum: Any = None,
        maximum: Any = None,
        max_days: int | None = None,
        quick: Iterable[str] = (),
        first_weekday: int = 0,
        format: str = "%Y-%m-%d",
        variable: tk.StringVar | None = None,
        state: str = "normal",
        placeholder: str = "Start to end",
        **options: Any,
    ) -> None:
        _check_variable(variable)
        self.format = format
        pickers.check_date_format("date", format)
        if BETWEEN in format:
            raise ValueError(f"format must not contain {BETWEEN!r}, which separates the two dates: {format!r}")
        self.quick = tuple(quick)
        for name in self.quick:
            if name not in QUICK:
                raise ValueError(f"quick must name choices out of {', '.join(QUICK)}, not {name!r}")
        self.max_days = None if max_days is None else ctl.whole(max_days, "max_days", 1)
        self.first_weekday = pickers._check_weekday(first_weekday)
        self._set_limits(minimum, maximum)
        self._variable: tk.StringVar | None = None
        self._writing = False
        self.months: _Months | None = None
        self.quick_buttons: dict[str, press.Button] = {}
        options.setdefault("width", 26)
        super().__init__(master, value, state, placeholder, **options)
        if variable is not None:
            self._bind_variable(variable)

    # -- the value
    def _day(self, text: Any, typed: bool) -> datetime.date:
        """Typed text is read by ``format`` first. Text from code or from the variable is read as ISO first, since
        a format such as "%Y-%d-%m" would read ISO text with day and month swapped."""
        if isinstance(text, str):
            patterns = (self.format, "%Y-%m-%d") if typed else ("%Y-%m-%d", self.format)
            for pattern in patterns:
                try:
                    return datetime.datetime.strptime(text.strip(), pattern).date()
                except ValueError:
                    pass
        day = pickers.as_date(text)
        if day is None:
            raise ValueError("A range needs two dates")
        return day

    def _clean(self, value: Any, typed: bool = False) -> Span | None:
        if value is None or value == "":
            return None
        parts = value.split(BETWEEN) if isinstance(value, str) else value
        try:
            first, second = parts
        except (TypeError, ValueError):
            raise ValueError(f"A range is a pair of dates or text like 2030-12-01 to 2030-12-31, not {value!r}") from None
        start, end = self._day(first, typed), self._day(second, typed)
        return min(start, end), max(start, end)

    def _read_text(self, text: str) -> Span | None:
        try:
            return self._clean(text, typed=True)
        except ValueError:
            raise ValueError(f"Enter two dates like {self._text_of(EXAMPLE)}.") from None

    def _text_of(self, value: Span) -> str:
        return BETWEEN.join(day.strftime(self.format) for day in value)

    def _limit_problem(self, value: Any) -> str:
        if value is None:
            return ""
        if self.minimum is not None and value[0] < self.minimum:
            return f"Must be on or after {self.minimum.strftime(self.format)}."
        if self.maximum is not None and value[1] > self.maximum:
            return f"Must be on or before {self.maximum.strftime(self.format)}."
        if self.max_days is not None and _length(value) > self.max_days:
            return f"At most {self.max_days} days."
        return ""

    def _set_limits(self, minimum: Any, maximum: Any) -> None:
        low, high = pickers.as_date(minimum, "minimum"), pickers.as_date(maximum, "maximum")
        if low is not None and high is not None and low > high:
            raise ValueError("The minimum date is after the maximum date")
        self.minimum, self.maximum = low, high

    def set_limits(self, minimum: Any = None, maximum: Any = None) -> None:
        """Change the smallest and largest day; an open panel is closed."""
        self._set_limits(minimum, maximum)
        self.close_popup()

    # -- the variable
    def _bind_variable(self, variable: tk.StringVar) -> None:
        held = variable.get()
        self._variable = variable
        look.trace(self, variable, self._from_variable)
        if held.strip():
            self._from_variable()
        if not held.strip() or self.value is not None:
            self._write_variable()

    def _from_variable(self) -> None:
        if self._writing:  # reading the field's own write back would reformat the text in the middle of typing
            return
        assert self._variable is not None
        try:
            span = self._clean(self._variable.get().strip())
        except ValueError:  # half written in an entry with the same variable
            return
        if not self._limit_problem(span):
            self._set(span)

    def _write_variable(self) -> None:
        if self._variable is None:
            return
        text = "" if self.value is None else BETWEEN.join(day.isoformat() for day in self.value)
        if self._variable.get() != text:
            self._writing = True
            try:
                self._variable.set(text)
            finally:
                self._writing = False

    def _changed(self) -> None:
        if self._silent:
            return
        self._write_variable()
        self.event_generate("<<Changed>>")
        super()._changed()

    def _set(self, value: Span | None) -> None:
        super()._set(value)
        if self.months is not None:  # the panel is open and the value came from the program
            self.months.invalidate()
            self._tell_status()

    # -- the panel
    def _fill_popup(self, popup: fieldbox.Drop) -> None:
        body, palette = popup.body, self.palette()
        months = self.months = _Months(body, self)
        if self._override:
            months.apply_palette(self._override)
        months.pack()
        self.previous_button = pickers._Arrow(body, "chevron_left", lambda: months.turn(-1), tooltip="Previous month", size="sm")
        self.next_button = pickers._Arrow(body, "chevron_right", lambda: months.turn(1), tooltip="Next month", size="sm")
        self.previous_button.place(in_=months, x=self.px(4), y=self.px(2))
        self.next_button.place(in_=months, relx=1.0, x=-self.px(4), y=self.px(2), anchor="ne")
        self._foot = tk.Frame(body, borderwidth=0, background=palette["surface"])
        self._foot.pack(fill="x", padx=self.px(8), pady=(0, self.px(4)))
        self.quick_buttons = {}
        for name in self.quick:
            button = press.Button(self._foot, QUICK_LABELS[name], lambda name=name: self._pick_quick(name), kind="ghost", size="sm",
                                  state="normal" if self._quick_span(name) else "disabled")
            button.pack(side="left")
            self.quick_buttons[name] = button
        self.status = tk.Label(body, borderwidth=0, anchor="w", background=palette["surface"], foreground=palette["text_muted"],
                               font=look.font(self, factor=0.9))
        self.status.pack(fill="x", padx=self.px(12), pady=(0, self.px(6)))
        for button in (self.previous_button, self.next_button, *self.quick_buttons.values()):
            button.apply_palette(self._override or {})
        self._tell_status()
        months.focus_set()

    def _tell_status(self) -> None:
        if self.months is None:
            return
        if self.months.pending is not None:
            text = "Pick the end date" + (f" (at most {self.max_days} days)" if self.max_days else "")
        elif self.value is not None:
            days = _length(self.value)
            text = f"{days} day{'' if days == 1 else 's'}"
        else:
            text = "Pick the start date"
        self.status.configure(text=text)

    def _quick_span(self, name: str) -> Span | None:
        """A quick choice cut to the limits, or None when nothing allowed is left of it."""
        start, end = quick_range(name, datetime.date.today())
        start = max(start, self.minimum or start)
        end = min(end, self.maximum or end)
        return None if start > end or self._limit_problem((start, end)) else (start, end)

    def _pick_quick(self, name: str) -> None:
        span = self._quick_span(name)
        if span is not None:
            self._choose(span)

    def _choose(self, span: Span) -> None:
        self.close_popup()
        self._set(span)
        self.entry.icursor("end")

    def _popup_closed(self) -> None:
        self.months = None
        super()._popup_closed()

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        super()._dress(palette, field, ink, muted)
        if self.is_open and self.months is not None and hasattr(self, "status"):  # the theme changed under an open panel
            self._foot.configure(background=palette["surface"])
            self.status.configure(background=palette["surface"], foreground=palette["text_muted"])


class DateTimeField(look.StateOption, look.Watchable, tk.Frame):
    """A day and a time of day in two fields that make one ``datetime.datetime``. ``date`` and ``time`` are the two
    fields; ``error`` says why what they show is not the value."""

    STATES = ("normal", "readonly", "disabled")

    def __init__(
        self,
        master: tk.Misc,
        value: Any = None,
        minimum: Any = None,
        maximum: Any = None,
        first_weekday: int = 0,
        date_format: str = "%Y-%m-%d",
        seconds: bool = False,
        hour12: bool = False,
        step: int = 1,
        variable: tk.StringVar | None = None,
        state: str = "normal",
    ) -> None:
        self._check_state(state)
        _check_variable(variable)
        pickers.check_date_format("date", date_format)
        self.seconds = bool(seconds)
        self.minimum, self.maximum = self._clean(minimum), self._clean(maximum)
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("The minimum is after the maximum")
        first = self._clean(value)
        problem = self._limit_problem(first)
        if problem:
            raise ValueError(problem)
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=0)
        self._init_watch()
        self._init_state(state)
        self._value: datetime.datetime | None = None
        self._problem = ""
        self._loading = self._writing = False
        self._variable: tk.StringVar | None = None
        self.date = pickers.DateField(self, "date", format=date_format, first_weekday=first_weekday, state=state, placeholder="yyyy-mm-dd",
                                      minimum=None if self.minimum is None else self.minimum.date(),
                                      maximum=None if self.maximum is None else self.maximum.date(), width=12)
        self.time = pickers.TimeField(self, seconds=seconds, hour12=hour12, step=step, state=state, width=10)
        self.date.pack(side="left", fill="x", expand=True)
        self.time.pack(side="left", padx=(look.px(self, 8), 0))
        self.value = first
        for part in (self.date, self.time):
            part.on_change = lambda _value: self._parts_changed()
        look.follow(self, self._paint)
        self._paint()
        if variable is not None:
            self._bind_variable(variable)

    def _paint(self) -> None:
        tk.Frame.configure(self, background=look.behind(self))

    def focus_set(self) -> None:
        self.date.focus_set()

    focus = focus_set  # type: ignore[assignment]

    def _apply_enabled(self) -> None:
        for part in (self.date, self.time):
            part.configure(state=self.state)

    # -- the value
    def _clean(self, value: Any) -> datetime.datetime | None:
        moment = pickers._moment("datetime", value)
        if moment is None:
            return None
        if moment.tzinfo is not None:
            raise ValueError(f"The value must not have a time zone, which the fields cannot show: {value!r}")
        return moment if self.seconds else moment.replace(second=0)

    def _iso(self, moment: datetime.datetime) -> str:
        return moment.isoformat(" ", "seconds" if self.seconds else "minutes")

    def _limit_problem(self, moment: datetime.datetime | None) -> str:
        if moment is None:
            return ""
        if self.minimum is not None and moment < self.minimum:
            return f"Must be on or after {self._iso(self.minimum)}."
        if self.maximum is not None and moment > self.maximum:
            return f"Must be on or before {self._iso(self.maximum)}."
        return ""

    @property
    def value(self) -> datetime.datetime | None:
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        moment = self._clean(value)
        problem = self._limit_problem(moment)
        if problem:
            raise ValueError(problem)
        self._loading = True
        try:
            self.date.value = None if moment is None else moment.date()
            self.time.value = None if moment is None else moment.time()
        finally:
            self._loading = False
        self._refuse("")
        self._set(moment)

    @property
    def error(self) -> str:
        """Why the fields do not show the value, or an empty text."""
        problem = self._problem or self.date.error or self.time.error
        if not problem and (self.date.value is None) != (self.time.value is None):
            problem = "Enter both a date and a time."
        return problem

    def _refuse(self, problem: str) -> None:
        self._problem = problem
        self.time.invalid = bool(problem)  # the date field keeps to the days, so what is out of bounds is the time

    def _parts_changed(self) -> None:
        if self._loading:
            return
        day, clock = self.date.value, self.time.value
        moment = None if day is None or clock is None else datetime.datetime.combine(day, clock)
        problem = self._limit_problem(moment)
        self._refuse(problem)
        if not problem:
            self._set(moment)

    def _set(self, moment: datetime.datetime | None) -> None:
        if moment != self._value:
            self._value = moment
            self._changed()

    # -- the variable
    def _bind_variable(self, variable: tk.StringVar) -> None:
        held = variable.get()
        self._variable = variable
        look.trace(self, variable, self._from_variable)
        if held.strip():
            self._from_variable()
        if not held.strip() or self.value is not None:
            self._write_variable()

    def _from_variable(self) -> None:
        if self._writing:
            return
        assert self._variable is not None
        try:
            moment = self._clean(self._variable.get())
        except ValueError:  # half written in an entry with the same variable
            return
        if not self._limit_problem(moment):
            self.value = moment

    def _write_variable(self) -> None:
        if self._variable is None:
            return
        text = "" if self.value is None else self._iso(self.value)
        if self._variable.get() != text:
            self._writing = True
            try:
                self._variable.set(text)
            finally:
                self._writing = False

    def _changed(self) -> None:
        if self._silent:
            return
        self._write_variable()
        self.event_generate("<<Changed>>")
        super()._changed()


__all__ = ["DateRangeField", "DateTimeField", "QUICK", "quick_range"]
