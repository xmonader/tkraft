"""YearHeatmap: one square for each day of a year, shaded by a value. Standard library only.

    heat = YearHeatmap(parent, {"2026-03-02": 4, "2026-03-03": 0}, year=2026)
    heat.on_change = lambda day: print(day, heat.get(day))

The days stand in columns of one week each, with the names of the months above and of the weekdays at the left. A day
with a value is filled: grey for zero, and darker shades of one colour from less to more. A day without a value (not in
the data, None or NaN) is an empty outline, so it differs from a zero in shape and not only in colour. The legend under
the grid names the shades, and the tip of a day gives its value.

``value`` is the selected day, a ``datetime.date`` or None. Mouse: click to choose, double click to open
(``on_activate(day)``). Keys: Up and Down move by a day, Left and Right by a week, Page Up and Page Down by a month,
Home and End go to the first and last day, Enter or Space opens, Escape chooses nothing. When the widget is narrower
than its smallest squares need, the wheel scrolls sideways and the chosen day stays in view.
"""

from __future__ import annotations

import calendar
import datetime
import math
import tkinter as tk
from collections.abc import Callable, Mapping
from typing import Any

from . import ctl as ctl
from . import look as look
from . import paint as paint
from . import pickers as pickers
from . import theme as theme_api
from . import tooltip as tooltips

MAX_DAYS = 3660  # ten years: a longer range would be too wide to read
MAX_LEVELS = 9
CELL, SMALLEST, GAP = 13, 6, 3  # design pixels: a square at its best and at its smallest, and the space between two


def _describe(day: datetime.date, value: float | None) -> str:
    amount = "no data" if value is None else str(int(value)) if value == int(value) and abs(value) < 1e15 else f"{value:g}"
    return f"{calendar.day_name[day.weekday()]} {day.day} {calendar.month_name[day.month]} {day.year}: {amount}"


def _check_value(value: Any, day: datetime.date) -> float | None:
    """A finite number as a float; None for no data (None or NaN)."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if not isinstance(value, bool) and isinstance(value, (int, float)):
        try:
            number = float(value)
        except OverflowError:
            number = math.inf
        if math.isfinite(number):
            return number
    raise ValueError(f"data must hold finite numbers or None: {day.isoformat()} has {value!r}")


def _check_data(data: Any) -> dict[datetime.date, float]:
    if data is None:
        return {}
    if not isinstance(data, Mapping):
        raise ValueError(f"data must map days to numbers, not {data!r}")
    found: dict[datetime.date, float] = {}
    seen: set[datetime.date] = set()
    for key, value in data.items():
        day = pickers.as_date(key, "day in data")
        if day is None:
            raise ValueError(f"data must have dates as keys, not {key!r}")
        if day in seen:
            raise ValueError(f"data names a day twice: {day.isoformat()}")
        seen.add(day)
        number = _check_value(value, day)
        if number is not None:
            found[day] = number
    return found


def _check_levels(levels: Any) -> int | tuple[float, ...]:
    if isinstance(levels, int) and not isinstance(levels, bool):
        return ctl.whole(levels, "levels", 1, MAX_LEVELS)
    if isinstance(levels, (list, tuple)) and 1 <= len(levels) <= MAX_LEVELS:
        found = tuple(ctl.number(level, "levels") for level in levels)
        if all(low < high for low, high in zip(found, found[1:])):
            return found
    raise ValueError(f"levels must be a number of shades from 1 to {MAX_LEVELS} or up to {MAX_LEVELS} rising limits, not {levels!r}")


def shade_of(value: float, levels: int | tuple[float, ...], low: float, high: float) -> int:
    """The shade of a value, from 0 (grey) to the number of shades. With limits, it is how many of them the value has
    reached. With a number of shades, ``low`` and ``high`` are the smallest and the largest value on show: when none is
    negative, zero is grey and the shades divide the way from zero to ``high``; else they divide ``low`` to ``high``."""
    if not isinstance(levels, int):
        return sum(value >= limit for limit in levels)
    if low >= 0:
        if value <= 0:
            return 0
        return max(1, min(levels, math.ceil(value / high * levels)))
    if high <= low:
        return levels
    span, above = high - low, value - low
    if not math.isfinite(span):  # halved: the difference of two huge numbers is not finite, and half of a tiny one is zero
        span, above = high / 2 - low / 2, value / 2 - low / 2
    part = above / span
    return 1 + min(levels - 1, int(part * levels))


class YearHeatmap(ctl.Control):
    """The days of a year or of a range as squares shaded by value. See the module text."""

    def __init__(
        self,
        master: tk.Misc,
        data: Mapping[Any, Any] | None = None,
        year: int | None = None,
        start: Any = None,
        end: Any = None,
        first_weekday: int = 0,
        colour: str = "accent",
        levels: Any = 4,
        legend: bool = True,
        tip: Callable[[datetime.date, float | None], str] | None = None,
        state: str = "normal",
        **options: Any,
    ) -> None:
        self._start, self._end = self._check_range(year, start, end)
        self._data = _check_data(data)
        self._first = pickers._check_weekday(first_weekday)
        self._levels = _check_levels(levels)
        self.legend = bool(legend)
        if tip is not None and not callable(tip):
            raise ValueError(f"tip must be a function or None, not {tip!r}")
        self.tip = tip
        self.on_activate: Callable[[datetime.date], Any] | None = None
        self._day: datetime.date | None = None
        self._hover: datetime.date | None = None
        self._about: datetime.date | None = None  # the day the tip is about
        self._scroll: int | None = None  # pixels the grid is moved left; None: keep the chosen day in view
        self._own_size = ("width" not in options, "height" not in options)
        super().__init__(master, state=state, **options)
        self._colour = pickers._check_colour(self, colour)
        self._tip = tooltips.Tooltip(self, self._tip_text, area=self._tip_area)
        for sequence, call in (("<Motion>", self._motion), ("<Enter>", self._motion), ("<Leave>", self._leave), ("<ButtonPress-1>", self._press),
                               ("<Double-Button-1>", self._double), ("<MouseWheel>", self._wheel), ("<Button-4>", self._wheel),
                               ("<Button-5>", self._wheel), ("<Key>", self._key)):
            self.listen(sequence, call)
        self.listen("<FocusOut>", lambda _event: self._tip.hide())
        self._resize()

    # -- what is shown

    @staticmethod
    def _check_range(year: Any, start: Any, end: Any) -> tuple[datetime.date, datetime.date]:
        if start is None and end is None:
            year = datetime.date.today().year if year is None else ctl.whole(year, "year", datetime.MINYEAR, datetime.MAXYEAR)
            return datetime.date(year, 1, 1), datetime.date(year, 12, 31)
        if year is not None:
            raise ValueError(f"give year or start and end, not year={year!r} with start={start!r} and end={end!r}")
        first, last = pickers.as_date(start, "start"), pickers.as_date(end, "end")
        if first is None or last is None:
            raise ValueError(f"start and end go together: start={start!r}, end={end!r}")
        if last < first:
            raise ValueError(f"end must not be before start: {last} is before {first}")
        if (last - first).days >= MAX_DAYS:
            raise ValueError(f"end must be within {MAX_DAYS} days of start, not {last} from {first}")
        return first, last

    @property
    def start(self) -> datetime.date:
        """The first day shown."""
        return self._start

    @property
    def end(self) -> datetime.date:
        """The last day shown."""
        return self._end

    def set_year(self, year: int) -> None:
        """Show the days of one year."""
        self._set_shown(*self._check_range(ctl.whole(year, "year", datetime.MINYEAR, datetime.MAXYEAR), None, None))

    def set_range(self, start: Any, end: Any) -> None:
        """Show the days from ``start`` to ``end``."""
        if start is None and end is None:
            raise ValueError("start and end must be dates, not None")
        self._set_shown(*self._check_range(None, start, end))

    def _set_shown(self, start: datetime.date, end: datetime.date) -> None:
        self._start, self._end = start, end
        self._hover = self._about = self._scroll = None
        self._tip.hide()
        self._resize()
        self.invalidate()
        if self._day is not None and not start <= self._day <= end:  # a chosen day that is gone
            self._day = None
            self._changed()

    @property
    def data(self) -> dict[datetime.date, float]:
        """A copy of the values by day. Setting it replaces them all."""
        return dict(self._data)

    @data.setter
    def data(self, data: Mapping[Any, Any] | None) -> None:
        self._data = _check_data(data)
        self.invalidate()

    def get(self, day: Any) -> float | None:
        """The value of a day, or None when it has none."""
        return self._data.get(self._dated(day))

    def set_day(self, day: Any, value: float | None) -> None:
        """Give one day a value; None takes its value away."""
        when = self._dated(day)
        number = _check_value(value, when)
        if number is None:
            self._data.pop(when, None)
        else:
            self._data[when] = number
        self.invalidate()

    @staticmethod
    def _dated(day: Any) -> datetime.date:
        found = pickers.as_date(day, "day")
        if found is None:
            raise ValueError(f"day must be a date or text like 2030-12-31, not {day!r}")
        return found

    def shade(self, day: Any) -> int | None:
        """The shade a day is drawn in, from 0 (grey) up to the number of shades; None without a value."""
        value = self.get(day)
        return None if value is None else shade_of(value, self._levels, *self._bounds())

    def _bounds(self) -> tuple[float, float]:
        shown = [value for day, value in self._data.items() if self._start <= day <= self._end]
        return (min(shown), max(shown)) if shown else (0.0, 0.0)

    @property
    def shades(self) -> int:
        """How many shades of the colour there are, without the grey."""
        return self._levels if isinstance(self._levels, int) else len(self._levels)

    @property
    def levels(self) -> int | tuple[float, ...]:
        return self._levels

    @levels.setter
    def levels(self, levels: Any) -> None:
        self._levels = _check_levels(levels)
        self.invalidate()

    @property
    def colour(self) -> str:
        return self._colour

    @colour.setter
    def colour(self, colour: str) -> None:
        self._colour = pickers._check_colour(self, colour)
        self.invalidate()

    @property
    def first_weekday(self) -> int:
        return self._first

    @first_weekday.setter
    def first_weekday(self, value: int) -> None:
        self._first = pickers._check_weekday(value)
        self._scroll = None
        self._resize()
        self.invalidate()

    # -- the chosen day

    @property
    def value(self) -> datetime.date | None:
        """The chosen day."""
        return self._day

    @value.setter
    def value(self, value: Any) -> None:
        day = pickers.as_date(value, "value")
        if day is not None and not self._start <= day <= self._end:
            raise ValueError(f"value must be from {self._start} to {self._end}, not {day}")
        self._select(day)

    def _select(self, day: datetime.date | None) -> None:
        self._scroll = None
        self.invalidate()
        if day != self._day:
            self._day = day
            self._changed()

    # -- where things are

    def _origin(self) -> int:
        """The ordinal of the first square of the first column, which may lie before day 1."""
        return self._start.toordinal() - (self._start.weekday() - self._first) % 7

    def _columns(self) -> int:
        return (self._end.toordinal() - self._origin()) // 7 + 1

    def _small(self) -> Any:
        return self.font(0.85)

    def _left(self) -> int:
        """The width of the column of weekday names."""
        return max(self._small().measure(name) for name in calendar.day_abbr) + self.px(8)

    def _head(self) -> int:
        return self._small().metrics("linespace") + self.px(4)

    def _foot(self) -> int:
        return max(self._small().metrics("linespace"), self.px(CELL)) + self.px(10) if self.legend else 0

    def _resize(self) -> None:
        """Ask for the room the squares need at their best, unless the program gave a size."""
        step = self.px(CELL) + self.px(GAP)
        sizes = (self._left() + self._columns() * step + self.px(2), self._head() + 7 * step + self._foot())
        wanted = {name: size for name, size, own in zip(("width", "height"), sizes, self._own_size) if own}
        if wanted:
            tk.Canvas.configure(self, **wanted)

    def _layout(self) -> tuple[int, int, int]:
        """The side of a square, the distance from one to the next, and the pixels the grid is moved left."""
        width = self.winfo_width() if self.winfo_width() >= 4 else int(self.cget("width"))
        height = self.winfo_height() if self.winfo_height() >= 4 else int(self.cget("height"))
        columns, gap, left = self._columns(), self.px(GAP), self._left()
        room = max(1, width - left - self.px(2))
        fit = min(room // columns, (height - self._head() - self._foot()) // 7) - gap
        side = max(self.px(SMALLEST), min(self.px(CELL), fit))
        step = side + gap
        beyond = max(0, columns * step - room)
        if self._scroll is not None:
            return side, step, max(0, min(beyond, self._scroll))
        day = self._day or min(max(datetime.date.today(), self._start), self._end)
        column = (day.toordinal() - self._origin()) // 7
        return side, step, max(0, min(beyond, (column + 3) * step - room))

    def day_area(self, day: Any) -> tuple[int, int, int, int] | None:
        """Left, top, right and bottom of the square of a day on the widget, which may lie outside the view sideways;
        None for a day that is not shown."""
        when = self._dated(day)
        if not self._start <= when <= self._end:
            return None
        side, step, moved = self._layout()
        column, row = divmod(when.toordinal() - self._origin(), 7)
        left, top = self._left() + column * step - moved, self._head() + row * step
        return left, top, left + side, top + side

    def day_at(self, x: int, y: int) -> datetime.date | None:
        """The day whose square is at a place on the widget, or None."""
        _side, step, moved = self._layout()
        if x < self._left() or y < self._head():
            return None
        column, row = (x - self._left() + moved) // step, (y - self._head()) // step
        if row > 6:
            return None
        ordinal = self._origin() + column * 7 + row
        if not self._start.toordinal() <= ordinal <= self._end.toordinal():
            return None
        return datetime.date.fromordinal(ordinal)

    # -- drawing

    def _fills(self, palette: dict[str, str]) -> tuple[list[str], str]:
        """The fill of each shade, grey first, and the line of a day without a value. In high contrast every one of them
        reads at 3 to 1 on the page."""
        back = self.backdrop()
        hue = palette.get(self._colour) or self._colour
        if not self.enabled:
            hue = palette["text_disabled"]
        zero = look.faint(self, palette, look.blend(self, back, palette["text"], 0.12))
        line = look.legible(self, look.blend(self, back, palette["text"], 0.22), [back], 3.0)
        faintest = 0.3  # how far the first shade goes from the page towards the colour
        if paint.shape_of(self).contrast:
            if self.enabled:
                hue = look.legible(self, hue, [back])
            # Far enough from the page, and a step stronger than the grey of zero.
            need = max(3.0, 1.3 * self._ratio(zero, back))
            while faintest < 1 and self._ratio(look.blend(self, back, hue, faintest), back) < need:
                faintest = min(1.0, faintest + 0.05)
        count = self.shades
        fills = [look.blend(self, back, hue, faintest + (1 - faintest) * (number / (count - 1) if count > 1 else 1))
                 for number in range(count)]
        return [zero, *fills], line

    def _ratio(self, first: str, second: str) -> float:
        hexes = (look.hex_of(paint.rgb(self, colour)) for colour in (first, second))
        return theme_api.contrast_ratio(*hexes)

    def _square(self, left: int, top: int, side: int, fill: str, line: str, tags: str) -> None:
        if fill:
            self.create_rectangle(left, top, left + side, top + side, fill=fill, width=0, tags=tags)
        else:  # an outline: its line lies inside the square
            self.create_rectangle(left, top, left + side - 1, top + side - 1, outline=line, width=1, tags=tags)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        side, step, moved = self._layout()
        fills, line = self._fills(palette)
        left, head, origin = self._left(), self._head(), self._origin()
        muted, small = self.ink(palette, "text_muted"), self._small()
        bounds = self._bounds()
        missing = False
        for ordinal in range(self._start.toordinal(), self._end.toordinal() + 1):
            column, row = divmod(ordinal - origin, 7)
            x = left + column * step - moved
            day = datetime.date.fromordinal(ordinal)
            value = self._data.get(day)
            missing = missing or value is None
            if x + side <= left or x >= width:
                continue
            fill = "" if value is None else fills[shade_of(value, self._levels, *bounds)]
            self._square(x, head + row * step, side, fill, line, "day missing" if value is None else "day")
        self._draw_months(width, left, step, moved, origin, muted)
        self.create_rectangle(0, head, left - 1, head + 7 * step, fill=self.backdrop(), width=0)  # over what scrolled under
        for row in (0, 2, 4):
            name = calendar.day_abbr[(self._first + row) % 7]
            self.create_text(0, head + row * step + side // 2, text=name, anchor="w", font=small, fill=muted, tags="weekday")
        for day, colour, thick in ((self._hover, muted, 1), (self._day, self.ink(palette), 2 if self._focused else 1)):
            area = None if day is None or not self.enabled else self.day_area(day)
            if area is not None and area[2] > left:
                self.create_rectangle(area[0] - 1, area[1] - 1, area[2], area[3], outline=colour, width=self.px(thick),
                                      tags="chosen" if day == self._day else "hover")
        if self._day is None:
            self.ring(0, 0, width, height, palette, self.px(8))
        if self.legend:
            self._draw_legend(min(width, left + self._columns() * step), head + 7 * step + self.px(6), side, fills, line, muted, missing)

    def _draw_months(self, width: int, left: int, step: int, moved: int, origin: int, ink: str) -> None:
        starts = [self._start]
        month = self._start.replace(day=1)
        while (month.year, month.month) < (self._end.year, self._end.month):
            month = pickers.add_months(month, 1)
            starts.append(month)
        several, small, free = self._start.year != self._end.year, self._small(), 0
        for number, day in enumerate(starts):
            x = left + (day.toordinal() - origin) // 7 * step - moved
            words = calendar.month_abbr[day.month]
            if several and (number == 0 or day.month == 1):
                words += f" {day.year}"
            need = small.measure(words) + self.px(4)
            after = math.inf if number + 1 == len(starts) else left + (starts[number + 1].toordinal() - origin) // 7 * step - moved
            if number == 0 and after - x < need:
                continue  # a range that starts at the end of a month: the next name is the one that matters
            if x < left and after - need >= left:
                x = left  # the month began left of the view and still goes on
            if x < max(free, left) or x + need > width + self.px(4):
                continue
            self.create_text(x, 0, text=words, anchor="nw", font=small, fill=ink, tags="month")
            free = x + need

    def _draw_legend(self, right: int, top: int, side: int, fills: list[str], line: str, ink: str, missing: bool) -> None:
        small, middle, gap = self._small(), top + side // 2, self.px(GAP)
        x = right - small.measure("More")
        self.create_text(x, middle, text="More", anchor="w", font=small, fill=ink, tags="legend")
        x -= self.px(6)
        for fill in reversed(fills):
            x -= side
            self._square(x, top, side, fill, line, "legend")
            x -= gap
        x -= self.px(3)
        self.create_text(x, middle, text="Less", anchor="e", font=small, fill=ink, tags="legend")
        if missing:
            x -= small.measure("Less") + self.px(14)
            self.create_text(x, middle, text="No data", anchor="e", font=small, fill=ink, tags="legend")
            self._square(x - small.measure("No data") - self.px(6) - side, top, side, "", line, "legend nodata")

    # -- the pointer and the tip

    def _tip_text(self) -> str:
        if self._about is None:
            return ""
        return str((self.tip or _describe)(self._about, self._data.get(self._about)))

    def _tip_area(self) -> tuple[int, int, int, int]:
        area = None if self._about is None else self.day_area(self._about)
        return (0, 0, 1, 1) if area is None else (area[0], area[1], area[2] - area[0], area[3] - area[1])

    def _point(self, day: datetime.date | None) -> None:
        if day != self._hover:
            self._hover = self._about = day
            self._tip.restart()
            self.invalidate()

    def _motion(self, event: tk.Event) -> None:
        self._point(self.day_at(event.x, event.y) if self.enabled else None)

    def _leave(self, _event: tk.Event) -> None:
        self._point(None)

    def _press(self, event: tk.Event) -> None:
        day = self.day_at(event.x, event.y)
        if self.enabled and day is not None:
            self._select(day)

    def _double(self, event: tk.Event) -> None:
        day = self.day_at(event.x, event.y)
        if self.enabled and day is not None and self.on_activate is not None:
            self.on_activate(day)

    def _wheel(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        way = -1 if event.num == 4 or event.delta > 0 else 1
        _side, step, moved = self._layout()
        self._scroll = moved + way * step * 3
        if self._layout()[2] == moved:
            self._scroll = moved
            return None  # nothing to scroll: a page around the widget may
        self._tip.hide()
        self.invalidate()
        return "break"

    # -- the keys

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled or (isinstance(event.state, int) and event.state & 0x4):
            return None
        key, day = event.keysym, self._day
        if key in ("Return", "KP_Enter", "space"):
            if day is not None and self.on_activate is not None:
                self.on_activate(day)
            return "break"
        if key == "Escape":
            if day is None:
                return None
            self._about = None
            self._tip.hide()
            self._select(None)
            return "break"
        steps = {"Up": -1, "Down": 1, "Left": -7, "Right": 7}
        if key not in (*steps, "Home", "End", "Prior", "Next"):
            return None
        today = min(max(datetime.date.today(), self._start), self._end)
        try:
            if key == "Home":
                target = self._start
            elif key == "End":
                target = self._end
            elif day is None:
                target = today
            elif key in steps:
                target = day + datetime.timedelta(days=steps[key])
            else:
                target = pickers.add_months(day, -1 if key == "Prior" else 1)
                target = min(max(target, self._start), self._end)
        except OverflowError:
            return "break"  # the first or last day the calendar knows
        if self._start <= target <= self._end:
            self._about = target
            self._select(target)
            if look.alive(self):
                self._tip.restart()
        return "break"  # also keeps the tip's own binding from hiding what was just asked for


__all__ = ["YearHeatmap", "shade_of"]
