"""Pickers for dates, times and colours, and a combobox that filters as you type. Standard library only.

``MonthCalendar``  a month shown in a grid. ``value`` is a ``datetime.date`` (or None), or a pair of dates
                   when ``range_mode`` is on. Keys: arrows move by a day or a week, Page Up and Page Down
                   by a month (Ctrl: a year), Home and End go to the first and last day of the month,
                   Enter or Space picks, T goes to today. ``minimum`` and ``maximum`` grey out the days
                   outside them, ``first_weekday`` is 0 for Monday to 6 for Sunday. A day can carry markers
                   (``add_marker``), shown as dots under its number, with a tip.
``DateField``      a field for a date, a time or both (``mode``). Type the value or press F4 (or the
                   icon) for a calendar. ``value`` is a ``datetime.date``, ``datetime.time`` or
                   ``datetime.datetime`` (or None when the field is empty); ``error`` says why the text is
                   not a valid value.
``TimeField``      a field for a time of day. Up and Down change the part the cursor is in, F4 (or the
                   icon) opens a list of times. ``value`` is a ``datetime.time`` or None.
``ColorField``     a field for a colour with a swatch. F4 (or the arrow) opens a panel with a colour area, a
                   hue bar and a palette. ``value`` is ``#rrggbb``, or "" when the field is empty.
``AutoCombobox``   an entry with a drop-down list that keeps only the items that match what was typed
                   (not caring about case; items that start with it come first). Up and Down move in the
                   list, Enter picks, Escape closes it.

Each has ``value``, ``watch(callback)``, ``unwatch(callback)``, a ``state`` option, ``set_enabled(flag)`` and an
``on_change`` attribute called with the new value, like the field widgets of ``fields``.
"""

from __future__ import annotations

import calendar
import colorsys
import datetime
import re
import tkinter as tk
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import look as look
from . import model as models
from . import paint as paint
from . import press as press
from . import tooltip as tooltips

MODES = ("date", "time", "datetime")
DEFAULT_FORMATS = {"date": "%Y-%m-%d", "time": "%H:%M", "datetime": "%Y-%m-%d %H:%M"}
ISO_FORMATS = {"date": ("%Y-%m-%d",), "time": ("%H:%M", "%H:%M:%S"), "datetime": ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S")}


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
    start = first.toordinal() - (first.weekday() - first_weekday) % 7
    lowest, highest = datetime.date.min.toordinal(), datetime.date.max.toordinal()
    return [datetime.date.fromordinal(min(max(start + offset, lowest), highest)) for offset in range(42)]  # no days outside the calendar


def _check_weekday(value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 6:
        raise ValueError("first_weekday must be a number from 0 (Monday) to 6 (Sunday)")
    return value


def _check_colour(widget: tk.Misc, value: Any, name: str = "colour") -> str:
    """``value`` when it is a colour role of the theme (such as ``accent`` or ``danger``) or a colour Tk knows."""
    if isinstance(value, str) and value:
        if value in look.TOKENS:
            return value
        try:
            widget.winfo_rgb(value)
        except tk.TclError:
            pass
        else:
            return value
    raise ValueError(f"{name} must be a colour or one of {', '.join(look.TOKENS)}, not {value!r}")


@dataclass(frozen=True)
class DayMarker:
    """A mark on a day of a ``MonthCalendar``: a dot in ``colour`` (a role of the theme or a Tk colour) and the text
    ``tip`` shown when the pointer or the keyboard rests on the day."""

    colour: str = "accent"
    tip: str = ""


class _Arrow(press.IconButton):
    """A button that leaves the keyboard focus where it is."""

    focusable = False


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
        bordered: bool = True,
        **options: Any,
    ) -> None:
        self._check_state(state)
        super().__init__(master, takefocus=True, highlightthickness=0, borderwidth=0, **options)
        self._init_watch()
        self.bordered = bool(bordered)  # False inside a panel that has a border already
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
        self._markers: dict[datetime.date, list[DayMarker]] = {}
        self._build()
        self.value = value
        if value in (None, ""):
            self._cursor = self._clamp(self._cursor)
        self._show(self._cursor)
        self.bind("<Key>", self._key)
        self.bind("<FocusIn>", lambda _e: self._focus_changed(True))
        self.bind("<FocusOut>", lambda _e: self._focus_changed(False))
        self.bind("<FocusOut>", lambda _e: self._hide_tips(), add="+")
        self.bind("<MouseWheel>", lambda e: self._step_month(-1 if e.delta > 0 else 1))
        self.bind("<Button-4>", lambda _e: self._step_month(-1))
        self.bind("<Button-5>", lambda _e: self._step_month(1))
        look.follow(self, self._paint)
        if state == "disabled":
            self.set_enabled(False)

    # -- construction
    CELL = (36, 32)

    def _build(self) -> None:
        self._lit = False
        self._hot = -1
        self._pictures: dict[tuple[Any, ...], tk.PhotoImage] = {}  # what the cells show: Tk blanks an image nobody holds
        self._dotted: dict[int, tk.PhotoImage] = {}  # the same for the cells with markers, by their number
        self._tips: list[tooltips.Tooltip] = []
        pad = look.px(self, 12 if self.bordered else 8)
        self.backing = fieldbox.Edge(self, radius=12) if self.bordered else None
        self._head = tk.Frame(self, borderwidth=0, highlightthickness=0)
        self._head.pack(fill="x", padx=pad, pady=(pad, look.px(self, 4)))
        self._prev = _Arrow(self._head, "chevron_left", lambda: self._turn(-1), tooltip="Previous month", size="sm")
        self._title = tk.Label(self._head, anchor="center", borderwidth=0)
        self._next = _Arrow(self._head, "chevron_right", lambda: self._turn(1), tooltip="Next month", size="sm")
        self._prev.pack(side="left")
        self._next.pack(side="right")
        self._title.pack(side="left", fill="x", expand=True)
        self._body = tk.Frame(self, borderwidth=0, highlightthickness=0)
        self._body.pack(padx=pad, pady=(0, pad))
        self._weekdays = [tk.Label(self._body, anchor="center", borderwidth=0) for _ in range(7)]
        for column, label in enumerate(self._weekdays):
            label.grid(row=0, column=column, sticky="nsew", pady=look.px(self, 6))
        self._cells: list[tk.Label] = []
        for number in range(42):
            cell = tk.Label(self._body, compound="center", borderwidth=0, highlightthickness=0, padx=0, pady=0)
            cell.grid(row=1 + number // 7, column=number % 7, pady=look.px(self, 1))
            cell.bind("<Button-1>", lambda _e, n=number: self._click(n))
            cell.bind("<Double-Button-1>", lambda _e, n=number: self._double(n))
            cell.bind("<Enter>", lambda _e, n=number: self._heat(n))
            cell.bind("<Leave>", lambda _e: self._heat(-1))
            self._cells.append(cell)
            self._tips.append(tooltips.Tooltip(cell, lambda n=number: self._tip_text(n)))
        for part in (self._head, self._title, self._body, *self._weekdays, *self._cells):  # the wheel works over all of it
            tags = part.bindtags()
            part.bindtags((tags[0], str(self), *tags[1:]))
        self._days: list[datetime.date] = []
        self._shown = (self._cursor.year, self._cursor.month)

    def _turn(self, step: int) -> None:
        self.focus_set()
        self._step_month(step)

    def _focus_changed(self, focused: bool) -> None:
        self._lit = focused
        self._paint()

    def _heat(self, number: int) -> None:
        """The pointer is over a day, or over none (-1)."""
        before, self._hot = self._hot, number
        for index in {before, number} - {-1}:
            self._paint_day(index)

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

    # -- markers
    def add_marker(self, day: Any, colour: str = "accent", tip: str = "") -> DayMarker:
        """Mark a day with a dot in ``colour``, a role of the theme or a Tk colour, with the text ``tip``. The day
        may be outside the month on show and outside the limits. Returns the marker, to remove it later."""
        when = self._marked_day(day)
        marker = self._checked_marker(DayMarker(colour, tip))
        self._markers.setdefault(when, []).append(marker)
        self._paint()
        return marker

    def set_markers(self, markers: Mapping[Any, Any]) -> None:
        """Replace all markers. ``markers`` maps a day to a ``DayMarker``, a colour, or a list of either. Nothing
        changes when one of them is refused."""
        if not isinstance(markers, Mapping):
            raise ValueError(f"markers must map days to markers, not {markers!r}")
        found: dict[datetime.date, list[DayMarker]] = {}
        for day, given in markers.items():
            items = [given] if isinstance(given, (str, DayMarker)) else given
            if not isinstance(items, Iterable):
                raise ValueError(f"the markers of a day must be a list, not {given!r}")
            listed = [self._checked_marker(item if isinstance(item, DayMarker) else DayMarker(item)) for item in items]
            if listed:
                found.setdefault(self._marked_day(day), []).extend(listed)
        self._markers = found
        self._paint()

    def remove_marker(self, day: Any, marker: DayMarker | None = None) -> bool:
        """Take ``marker`` off a day, or all its markers when none is named. True when something was removed."""
        when = self._marked_day(day)
        listed = self._markers.get(when, [])
        if not listed or (marker is not None and marker not in listed):
            return False
        if marker is not None:
            listed.remove(marker)
        if marker is None or not listed:
            del self._markers[when]
        self._paint()
        return True

    def clear_markers(self) -> None:
        """Take all markers off all days."""
        self._markers = {}
        self._paint()

    def markers(self, day: Any) -> tuple[DayMarker, ...]:
        """The markers of a day, in the order they were added."""
        return tuple(self._markers.get(self._marked_day(day), ()))

    def marked(self) -> dict[datetime.date, tuple[DayMarker, ...]]:
        """Every marked day with its markers, in the order of the days."""
        return {day: tuple(self._markers[day]) for day in sorted(self._markers)}

    @staticmethod
    def _marked_day(day: Any) -> datetime.date:
        found = as_date(day)
        if found is None:
            raise ValueError(f"The date must be a date or text like 2030-12-31, not {day!r}")
        return found

    def _checked_marker(self, marker: DayMarker) -> DayMarker:
        _check_colour(self, marker.colour)
        if not isinstance(marker.tip, str):
            raise ValueError(f"tip must be text, not {marker.tip!r}")
        return marker

    def _tip_text(self, number: int) -> str:
        if number >= len(self._days):
            return ""
        return "\n".join(marker.tip for marker in self._markers.get(self._days[number], ()) if marker.tip)

    def _hide_tips(self) -> None:
        for tip in self._tips:
            tip.hide()

    def _ask_for_tip(self) -> None:
        """The keys moved: show the tip of the day they are on, as the pointer would."""
        if not look.alive(self):  # on_change or on_activate closed the panel the calendar is in
            return
        self._hide_tips()
        if self._cursor in self._days:
            self._tips[self._days.index(self._cursor)].restart()

    def apply_palette(self, palette: dict[str, str] | None) -> None:
        """Colours chosen by the designer for the preview (the theme gives them to a running program)."""
        self._override = palette
        self._paint()

    def _apply_enabled(self) -> None:
        self.configure(takefocus=1 if self.enabled else 0)
        for arrow in (self._prev, self._next):
            arrow.configure(state="normal" if self.enabled else "disabled")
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
        self._hide_tips()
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
        if not self._cells or not fieldbox.alive(self):
            return
        palette = look.colours(self, self._override)
        surface = palette["surface"]
        ink = palette["text"] if self.enabled else palette["text_disabled"]
        tk.Frame.configure(self, background=surface)
        if self.backing is not None:
            self.backing.paint(surface, *look.field_edge(self, palette, self._lit and self.enabled))
        for frame in (self._head, self._body):
            frame.configure(background=surface)
        small = look.font(self, factor=0.9)
        for column, label in enumerate(self._weekdays):
            name = calendar.day_abbr[(self._first + column) % 7][:2]
            label.configure(text=name, background=surface, foreground=palette["text_muted" if self.enabled else "text_disabled"], font=small)
        year, month = self._shown
        self._title.configure(text=f"{calendar.month_name[month]} {year}", background=surface, foreground=ink, font=look.font(self, weight="bold"))
        for arrow in (self._prev, self._next):
            arrow.apply_palette(self._override or {})
        for number in range(len(self._days)):
            self._paint_day(number)

    def _paint_day(self, number: int) -> None:
        cell, day = self._cells[number], self._days[number]
        palette = look.colours(self, self._override)
        surface = palette["surface"]
        low, high = self._range_bounds()
        chosen = low is not None and high is not None and low <= day <= high
        end = chosen and day in (low, high)
        usable = self.enabled and self._allowed(day)
        fill, outline, corners, radius = surface, "", "all", 6
        ink = palette["text_disabled"] if not usable else palette["text_muted"] if day.month != self._shown[1] else palette["text"]
        if end:
            fill, ink = (palette["accent"], palette["accent_text"]) if usable else (palette["surface_alt"], ink)
            if low != high:
                corners = "left" if day == low else "right"
        elif chosen:
            fill = palette["accent_soft"] if usable else palette["surface_alt"]
            if usable and paint.shape_of(self).contrast:  # the tint is too faint: fill as the ends are filled
                fill, ink = look.chosen(self, palette)
            column = number % 7
            corners, radius = ("left", 6) if column == 0 else ("right", 6) if column == 6 else ("all", 0)
        elif usable and number == self._hot:
            fill = palette["surface_alt"]
        if self.show_today and day == datetime.date.today() and not end:
            outline, radius, corners = palette["accent"] if usable else palette["border"], 6, "all" if not chosen else corners
        ring = 1
        if self._lit and self.enabled and day == self._cursor and not end:
            outline, ring = palette["accent"], 2
        strong = end or (chosen and usable and paint.shape_of(self).contrast)
        if outline == fill == palette["accent"] and not end:
            outline = palette["accent_text"]  # today or the cursor on a strongly filled day
        wide, high_px = (look.px(self, size) for size in self.CELL)
        key = (wide, high_px, radius, fill, outline, ring, corners)
        picture = self._pictures.get(key)
        if picture is None:
            if len(self._pictures) > 40:  # colours of a theme that is gone
                self._pictures = {}
            picture = self._pictures[key] = paint.box(self, wide, high_px, look.px(self, radius) if radius else 0, fill, outline, look.px(self, ring), corners=corners)
        markers = self._markers.get(day)
        if markers:
            picture = self._dotted[number] = self._with_dots(picture, markers, palette, palette["accent_text"] if strong and usable else "", "" if usable else fill,
                                                             fill or surface)
        else:
            self._dotted.pop(number, None)
        bold = end or (self.show_today and day == datetime.date.today())
        cell.configure(text=str(day.day), image=picture, foreground=ink, background=surface, activebackground=surface,
                       font=look.font(self, weight="bold" if bold else "normal"), cursor="hand2" if usable else "")

    def _with_dots(self, base: tk.PhotoImage, markers: list[DayMarker], palette: dict[str, str], rim: str, fade: str,
                   ground: str) -> tk.PhotoImage:
        """A copy of the cell's picture with the dots near its lower edge. ``rim`` is a line around each dot, for a
        dot on the fill of a chosen day; ``fade`` is the fill a dot of an unusable day is mixed into. ``ground`` is the
        fill of the cell: in high contrast a dot reads on it, or on its rim."""
        picture = tk.PhotoImage(master=self)
        picture.tk.call(picture, "copy", base)
        dot, gap, edge = look.px(self, 4), look.px(self, 2), look.px(self, 1) if rim else 0
        more = len(markers) > 3
        plus = look.px(self, 5) | 1  # odd, so that the two strokes cross in the middle
        shown = markers[:3]
        wide = len(shown) * (dot + 2 * edge) + (len(shown) - 1) * gap + (gap + plus if more else 0)
        x = (base.width() - wide) // 2
        middle = base.height() - look.px(self, 6)
        for marker in shown:
            colour = palette.get(marker.colour) or marker.colour
            if fade:
                colour = look.blend(self, colour, fade, 0.55)
            colour = look.legible(self, colour, [rim or ground], 3.0)
            disc = paint.disc(self, dot + 2 * edge, colour, rim, edge or 1)
            picture.tk.call(picture, "copy", disc, "-to", x, middle - disc.height() // 2)
            x += dot + 2 * edge + gap
        if more:
            colour = rim or palette["text_disabled" if fade else "text_muted"]
            stroke = look.px(self, 1)
            top, half = middle - plus // 2, (plus - stroke) // 2
            picture.put(colour, to=(x, top + half, x + plus, top + half + stroke))
            picture.put(colour, to=(x + half, top, x + half + stroke, top + plus))
        return picture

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
        self._ask_for_tip()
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


class _TypedField(fieldbox.FieldBox):
    """A field whose text stands for a value: typed text is read on Enter and when the field is left, and ``error``
    says why it was refused. A panel opens under the field. A subclass has ``_clean`` (a value from code),
    ``_read_text`` (typed text), ``_text_of`` and ``_fill_popup``."""

    ICON = "chevron_down"
    POPUP_RADIUS = 12

    def __init__(self, master: tk.Misc, value: Any, state: str, placeholder: str, **options: Any) -> None:
        super().__init__(master, state=state, **options)
        self._value: Any = self._empty
        self.error = ""
        self._popup: fieldbox.Drop | None = None
        self._text = tk.StringVar(self)
        self._make_entry(self._text)
        self._hint = look.Hint(self.entry, self._text, placeholder)
        self.button = fieldbox.FieldIcon(self, self.ICON, self.toggle_popup, raised=True)
        for key in ("<Return>", "<KP_Enter>"):
            self.entry.bind(key, self._enter)
        self.entry.bind("<FocusOut>", self._lost_focus, add="+")
        for key in ("<F4>", "<Alt-Down>"):
            self.entry.bind(key, lambda _event: self.toggle_popup() or "break")
        self.entry.bind("<Escape>", self._escape)
        self.entry.bind("<Key>", self._typing, add="+")
        self.value = value
        self._finish()

    _empty: Any = None  # the value of an empty field

    def _clean(self, value: Any) -> Any:
        raise NotImplementedError

    def _read_text(self, text: str) -> Any:
        raise NotImplementedError

    def _text_of(self, value: Any) -> str:
        raise NotImplementedError

    def _fill_popup(self, popup: fieldbox.Drop) -> None:
        raise NotImplementedError

    def _limit_problem(self, _value: Any) -> str:
        """Why a good value is not allowed here, or an empty text."""
        return ""

    # -- the value
    @property
    def value(self) -> Any:
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        clean = self._clean(value)
        problem = self._limit_problem(clean)
        if problem:
            raise ValueError(problem)
        self._set(clean)

    def _set(self, value: Any) -> None:
        changed = value != self._value
        self._value = value
        self.error = ""
        self._show_text()
        self.restyle()
        if changed:
            self._changed()

    def _show_text(self) -> None:
        text = "" if self._value == self._empty else self._text_of(self._value)
        if text != self._text.get():
            self._text.set(text)

    @property
    def text(self) -> str:
        """What the entry shows right now."""
        return self._text.get()

    def _read(self) -> Any:
        """The value of the text. Text nobody changed is the value itself: it may not show all of it, such as seconds."""
        text = self._text.get()
        if self._value != self._empty and text == self._text_of(self._value):
            return self._value
        return self._read_text(text.strip()) if text.strip() else self._empty

    def _commit(self, reformat: bool) -> bool:
        """Read the text. Returns True when it is a valid value (and is now the value)."""
        if self.state != "normal":
            return True
        try:
            value = self._read()
            self.error = self._limit_problem(value)
        except ValueError as error:
            self.error = str(error)
        if self.error:
            self.restyle()
            return False
        changed = value != self._value
        self._value = value
        if reformat:
            self._show_text()
        self.restyle()
        if changed:
            self._changed()
        return True

    # -- typing
    def _typing(self, event: tk.Event) -> None:
        if event.keysym not in {"Return", "Tab", "Escape", "Up", "Down", "Prior", "Next", "F4"}:
            look.later(self, self._recheck)

    def _recheck(self) -> None:
        if self.state != "normal":
            return
        try:
            value = self._read()
            problem = self._limit_problem(value)
        except ValueError as error:
            problem, value = str(error), self._value
        self.error = problem if self.error else ""  # shown on the first commit, not while typing
        if not problem and value != self._value:
            self._value = value
            self._changed()
        self.restyle()

    def _enter(self, _event: tk.Event) -> str | None:
        self._commit(True)
        return None

    def _escape(self, _event: tk.Event) -> str | None:
        if self.is_open:
            self.close_popup()
            return "break"
        self._show_text()  # put back the value, dropping what was typed
        self.error = ""
        self.restyle()
        return None

    def _lost_focus(self, _event: tk.Event) -> None:
        if not self.is_open:
            self._commit(True)

    # -- the panel
    @property
    def is_open(self) -> bool:
        return self._popup is not None and self._popup.is_open

    def toggle_popup(self) -> None:
        if self.is_open:
            self.close_popup()
        else:
            self.open_popup()

    def open_popup(self) -> None:
        if self.state != "normal" or self.is_open:
            return
        if not self._commit(True) and self._text.get().strip():
            self._show_text()  # the panel starts from the last good value
            self.error = ""
        self._popup = fieldbox.Drop(self, self._popup_closed, self.POPUP_RADIUS, self._override)
        self._fill_popup(self._popup)
        self._show_popup(self._popup)
        self.restyle()

    def _show_popup(self, popup: fieldbox.Drop) -> None:
        popup.show(width=popup.body.winfo_reqwidth())

    def close_popup(self) -> None:
        if self._popup is not None:
            self._popup.close()

    def _popup_closed(self) -> None:
        self._popup = None
        if fieldbox.alive(self) and self.enabled:
            self.entry.focus_set()
            self.restyle()

    # -- looks
    def _parts(self) -> tuple[list[tk.Widget], list[tk.Widget]]:
        return [], [self.button]

    def _is_lit(self) -> bool:
        return self._entry_focus or self.is_open

    def _is_invalid(self) -> bool:
        return bool(self.error) or super()._is_invalid()

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        usable = self.state == "normal"
        self.button.paint(field, muted, palette["text"] if usable else muted)
        self.button.configure(cursor="hand2" if usable else "")
        self._hint.restyle(field, palette["text_muted" if usable else "text_disabled"], self.entry.cget("font"))

    def _apply_enabled(self) -> None:
        super()._apply_enabled()
        if self.state != "normal":
            self.close_popup()


class _Limited(_TypedField):
    """What the fields for a moment share: the smallest and the largest value."""

    mode = "date"

    def _set_limits(self, minimum: Any, maximum: Any) -> None:
        low, high = self._clean(minimum), self._clean(maximum)
        if low is not None and high is not None and low > high:
            raise ValueError("The minimum is after the maximum")
        self._min, self._max = low, high

    def set_limits(self, minimum: Any = None, maximum: Any = None) -> None:
        self._set_limits(minimum, maximum)

    @property
    def minimum(self) -> Any:
        return self._min

    @property
    def maximum(self) -> Any:
        return self._max

    def _limit_problem(self, moment: Any) -> str:
        if moment is None:
            return ""
        if self._min is not None and moment < self._min:
            return f"Must be on or after {self._text_of(self._min)}."
        if self._max is not None and moment > self._max:
            return f"Must be on or before {self._text_of(self._max)}."
        return ""


class DateField(_Limited):
    """A date, a time or both, typed or picked from a calendar."""

    _rules: list[tk.Frame] = []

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
        self.mode = mode
        self.format = format or DEFAULT_FORMATS[mode]
        check_date_format(mode, self.format)
        self._first = _check_weekday(first_weekday)
        self._set_limits(minimum, maximum)
        self.calendar: MonthCalendar | None = None
        self._time_vars: tuple[tk.StringVar, tk.StringVar] | None = None
        self.ICON = "clock" if mode == "time" else "calendar"
        super().__init__(master, value, state, placeholder, **options)
        for key, direction, month in (("<Up>", 1, False), ("<Down>", -1, False), ("<Prior>", 1, True), ("<Next>", -1, True)):
            self.entry.bind(key, lambda event, direction=direction, month=month: self._step(direction, event, month))

    def _clean(self, value: Any) -> Any:
        return _moment(self.mode, value)

    def _text_of(self, value: Any) -> str:
        return str(value.strftime(self.format))

    @property
    def first_weekday(self) -> int:
        return self._first

    @first_weekday.setter
    def first_weekday(self, value: int) -> None:
        self._first = _check_weekday(value)

    def _read_text(self, text: str) -> Any:
        for pattern in (self.format, *ISO_FORMATS[self.mode]):
            try:
                parsed = datetime.datetime.strptime(text, pattern)
            except ValueError:
                continue
            return {"date": parsed.date(), "time": parsed.time(), "datetime": parsed}[self.mode]
        example = {"date": datetime.date(2030, 12, 31), "time": datetime.time(13, 45), "datetime": datetime.datetime(2030, 12, 31, 13, 45)}[self.mode]
        raise ValueError(f"Enter a {self.mode.replace('datetime', 'date and time')} like {example.strftime(self.format)}.")

    def _now(self) -> Any:
        now = datetime.datetime.now().replace(second=0, microsecond=0)
        return {"date": now.date(), "time": now.time(), "datetime": now}[self.mode]

    def _step(self, direction: int, event: tk.Event, month: bool = False) -> str:
        if self.state != "normal" or self.is_open or (not self._commit(True) and self._text.get().strip()):
            return "break"
        base = self._value
        if base is None:  # an empty field starts from now
            if not self._limit_problem(self._now()):
                self._set(self._now())
            return "break"
        shift = bool(event.state & 0x1)
        try:
            if self.mode == "time":
                moment = _later_time(base, datetime.timedelta(hours=direction) if shift or month else datetime.timedelta(minutes=direction))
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

    # -- the panel
    def _fill_popup(self, popup: fieldbox.Drop) -> None:
        body, palette = popup.body, self.palette()
        self.calendar = self._time_vars = None
        self._rules = []
        if self.mode != "time":
            day = datetime.datetime.date if self.mode == "datetime" else lambda moment: moment
            current, low, high = (None if moment is None else day(moment) for moment in (self._value, self._min, self._max))
            self.calendar = MonthCalendar(body, value=current, minimum=low, maximum=high, first_weekday=self._first, bordered=False)
            self.calendar.apply_palette(self._override)
            self.calendar.pack()
            self.calendar.on_change = self._calendar_picked
            self.calendar.on_activate = lambda _day: self.close_popup()
            self.calendar.focus_set()
        space = self.px(8)
        if self.mode != "date":
            self._time_row(body)
        rule = tk.Frame(body, height=self.px(1), borderwidth=0, background=palette["border"])
        rule.pack(fill="x", padx=space)
        self._rules.append(rule)
        self._foot = tk.Frame(body, borderwidth=0, background=palette["surface"])
        self._foot.pack(fill="x", padx=space, pady=(space, self.px(4)))
        self.now_button = press.Button(self._foot, "Today" if self.mode == "date" else "Now", self._pick_now, kind="ghost", size="sm")
        self.now_button.pack(side="left")
        done = press.Button(self._foot, "Done", self.close_popup, kind="soft", size="sm")
        done.pack(side="right")
        for button in (self.now_button, done):
            button.apply_palette(self._override or {})
        popup.bind("<Return>", lambda _event: self.close_popup())

    def _time_row(self, body: tk.Frame) -> None:
        palette = self.palette()
        row = self._times = tk.Frame(body, borderwidth=0, background=palette["surface"])
        row.pack(padx=self.px(12), pady=(self.px(4), self.px(12)))
        current = self._value if self._value is not None else datetime.datetime.now()
        hours, minutes = tk.StringVar(row, f"{current.hour:02d}"), tk.StringVar(row, f"{current.minute:02d}")
        self._time_vars = (hours, minutes)
        style = fieldbox.style_on(self, "TSpinbox", palette["surface"])
        for text, variable, upper in (("Time", hours, 23), (":", minutes, 59)):
            tk.Label(row, text=text, borderwidth=0, background=palette["surface"], foreground=palette["text_muted"], font=look.font(self)).pack(
                side="left", padx=self.px(6))
            box = ttk.Spinbox(row, from_=0, to=upper, width=3, textvariable=variable, format="%02.0f", wrap=True, command=self._time_picked,
                              justify="center", style=style)
            box.pack(side="left")
            box.bind("<KeyRelease>", lambda _event: self._time_picked())
            box.bind("<Return>", lambda _event: self.close_popup() or "break")

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        super()._dress(palette, field, ink, muted)
        if not self.is_open or not self._rules:  # closed, or not filled yet
            return
        for rule in self._rules:  # the theme changed while the panel is open
            rule.configure(background=palette["border"])
        self._foot.configure(background=palette["surface"])
        if self._time_vars is not None:
            self._times.configure(background=palette["surface"])
            style = fieldbox.style_on(self, "TSpinbox", palette["surface"])
            for part in self._times.winfo_children():
                if isinstance(part, tk.Label):
                    part.configure(background=palette["surface"], foreground=palette["text_muted"])
                else:
                    part.configure(style=style)  # type: ignore[call-arg]

    def _picked_time(self) -> datetime.time | None:
        """The time in the boxes of the panel, or None while it is not one."""
        try:
            hours, minutes = self._time_vars or ()
            return datetime.time(int(hours.get()), int(minutes.get()))
        except ValueError:
            return None

    def _time_picked(self) -> None:
        stamp = self._picked_time()
        if stamp is None:
            return
        moment: Any = stamp
        if self.mode == "datetime":
            day = self._value.date() if self._value is not None else (self.calendar.value if self.calendar is not None else None) or datetime.date.today()
            moment = datetime.datetime.combine(day, stamp)
        if not self._limit_problem(moment):
            self._set(moment)

    def _calendar_picked(self, day: Any) -> None:
        if day is None:
            return
        moment: Any = day
        if self.mode == "datetime":
            stamp = self._picked_time() or (self._value.time() if self._value is not None else datetime.time())
            moment = datetime.datetime.combine(day, stamp)
        if not self._limit_problem(moment):
            self._set(moment)

    def _pick_now(self) -> None:
        moment = self._now()
        if not self._limit_problem(moment):
            self._set(moment)
            self.close_popup()

    def configure_state(self, state: str) -> None:
        self.configure(state=state)


# -- the time field ----------------------------------------------------------------------------------------------------


def _later_time(time: datetime.time, change: datetime.timedelta) -> datetime.time:
    """A time of day some time later or earlier, going round at midnight."""
    return (datetime.datetime.combine(datetime.date(2000, 1, 2), time) + change).time()


TIME = re.compile(r"(\d{1,2})(?:[:.](\d{1,2})|(\d{2}))?(?:[:.](\d{1,2})|(\d{2}))?\s*(?:([ap])\.?m?\.?)?", re.IGNORECASE)


def parse_time(text: str) -> datetime.time:
    """The time a person typed: ``9``, ``930``, ``9:30``, ``21.05``, ``9:30 pm`` or ``9:30:15``. ValueError when it is none."""
    match = TIME.fullmatch(text.strip())
    if match:
        hour, minute, second = int(match[1]), int(match[2] or match[3] or 0), int(match[4] or match[5] or 0)
        half = (match[6] or "").lower()
        if half and 1 <= hour <= 12:
            hour = hour % 12 + (12 if half == "p" else 0)
        elif half:
            hour = 24  # 15 pm
        if hour < 24 and minute < 60 and second < 60:
            return datetime.time(hour, minute, second)
    raise ValueError(f"{text!r} is not a time such as 9:30")


class TimeField(_Limited):
    """A time of day. Type it, change the part the cursor is in with Up and Down, or pick it from a list.

    ``seconds`` shows seconds, ``hour12`` writes 9:30 PM instead of 21:30, ``step`` is how many minutes Up and Down
    change and ``list_step`` how many lie between the times in the list (0 for ``step``, or 30 when that is
    under 5)."""

    ICON = "clock"
    POPUP_RADIUS = 8
    ROWS = 7

    def __init__(self, master: tk.Misc, value: Any = None, seconds: bool = False, hour12: bool = False, step: int = 1, list_step: int = 0,
                 minimum: Any = None, maximum: Any = None, state: str = "normal", placeholder: str | None = None, **options: Any) -> None:
        self.seconds, self.hour12 = bool(seconds), bool(hour12)
        self.step = ctl.whole(step, "step", 1, 720)
        self.list_step = ctl.whole(list_step, "list_step", 0, 720) or (self.step if self.step >= 5 else 30)
        self._set_limits(minimum, maximum)
        self._list: fieldbox.RowList | None = None
        self._times: list[datetime.time] = []
        if placeholder is None:
            placeholder = "hh:mm" + (":ss" if self.seconds else "") + (" AM" if self.hour12 else "")
        super().__init__(master, value, state, placeholder, **options)
        for key, direction in (("<Up>", 1), ("<Down>", -1), ("<Prior>", 10), ("<Next>", -10)):
            self.entry.bind(key, lambda _event, direction=direction: self._move(direction))

    def _clean(self, value: Any) -> datetime.time | None:
        moment = _moment("time", value)
        return moment if moment is None else moment.replace(microsecond=0, second=moment.second if self.seconds else 0)

    def _text_of(self, value: datetime.time) -> str:
        tail = f":{value.minute:02d}" + (f":{value.second:02d}" if self.seconds else "")
        return f"{value.hour % 12 or 12}{tail} {'PM' if value.hour >= 12 else 'AM'}" if self.hour12 else f"{value.hour:02d}{tail}"

    def _read_text(self, text: str) -> datetime.time | None:
        try:
            return self._clean(parse_time(text))
        except ValueError:
            raise ValueError(f"Enter a time like {self._text_of(datetime.time(13, 45))}.") from None

    # -- the keys
    def _part(self) -> int:
        """The part of the text the cursor is in: 0 hours, 1 minutes, 2 seconds or 3 AM/PM."""
        before = self._text.get()[: self.entry.index("insert")]
        return 3 if self.hour12 and " " in before else min(before.count(":"), 2)

    def _select_part(self, part: int) -> None:
        text = self._text.get()
        clock, _, _half = text.partition(" ")
        if part == 3:
            start, end = len(clock) + 1, len(text)
        else:
            pieces = clock.split(":")
            start = sum(len(piece) + 1 for piece in pieces[:part])
            end = start + len(pieces[part])
        self.entry.selection_range(start, end)
        self.entry.icursor(end)

    def _move(self, direction: int) -> str:
        if self.state != "normal":
            return "break"
        if self.is_open and self._list is not None:
            self._list.step(-direction)
            return "break"
        part = self._part()
        if not self._commit(True) and self._text.get().strip():
            return "break"
        if self._value is None:
            now = self._clean(datetime.datetime.now())
            moment = now if not self._limit_problem(now) else self._min or self._max
            part = 0
        elif part == 3:
            moment = _later_time(self._value, datetime.timedelta(hours=12))
        else:
            unit = ("hours", "minutes", "seconds")[part]
            moment = _later_time(self._value, datetime.timedelta(**{unit: direction * (self.step if part == 1 else 1)}))
        if not self._limit_problem(moment):
            self._set(moment)
        self._select_part(part)
        return "break"

    def _enter(self, event: tk.Event) -> str | None:
        if self.is_open and self._list is not None and self._list.current >= 0:
            self._pick(self._list.current)
            return "break"
        return super()._enter(event)

    # -- the list
    def _typing(self, event: tk.Event) -> None:
        super()._typing(event)
        if self.is_open and event.char and event.char.isprintable():
            self.close_popup()  # typing goes on in the field

    def _fill_popup(self, popup: fieldbox.Drop) -> None:
        self._times = [time for minutes in range(0, 24 * 60, self.list_step)
                       if not self._limit_problem(time := datetime.time(minutes // 60, minutes % 60))]
        rows = max(1, min(self.ROWS, len(self._times)))
        self._panel = fieldbox.ListPanel(popup.body, boxed=False, rows=[self._text_of(time) for time in self._times], focusable=False,
                                         empty_text="No times", width=self.px(120))
        self._panel.apply_palette(self._override)
        self._list = self._panel.rows
        self._list.configure(height=rows * self._list.row_height)
        self._list.on_pick = self._pick
        self._panel.pack(fill="both", expand=True)
        if self._times:
            wanted = self._value or self._clean(datetime.datetime.now())
            near = min(range(len(self._times)), key=lambda index: abs(_minutes(self._times[index]) - _minutes(wanted)))
            self._list.current = near
            self._list.chosen = [near]
            if self._times[near] == self._value:
                self._list.marked = near
            self._list.top = near - rows // 2
        self.entry.focus_set()

    def _show_popup(self, popup: fieldbox.Drop) -> None:
        popup.show()

    def _pick(self, row: int) -> None:
        time = self._times[row]
        self.close_popup()
        self._set(time)
        self.entry.icursor("end")

    def _lost_focus(self, event: tk.Event) -> None:
        super()._lost_focus(event)
        look.later(self, lambda: None if self._entry_focus else self.close_popup())


def _minutes(time: datetime.time) -> int:
    return time.hour * 60 + time.minute


# -- the colour field --------------------------------------------------------------------------------------------------

PALETTE = (
    "#111827", "#374151", "#6b7280", "#9ca3af", "#d1d5db", "#e5e7eb", "#f3f4f6", "#ffffff",
    "#b91c1c", "#c2410c", "#a16207", "#15803d", "#0f766e", "#1d4ed8", "#6d28d9", "#be185d",
    "#ef4444", "#f97316", "#eab308", "#22c55e", "#14b8a6", "#3b82f6", "#8b5cf6", "#ec4899",
    "#fecaca", "#fed7aa", "#fef08a", "#bbf7d0", "#99f6e4", "#bfdbfe", "#ddd6fe", "#fbcfe8",
)
COLUMNS = 8


def as_colour(widget: tk.Misc, value: Any, name: str = "colour") -> str:
    """``#rrggbb`` from a hex colour (the # may be missing), a Tk colour name or nothing (""). ValueError otherwise."""
    text = "" if value is None else str(value).strip()
    if not text:
        return ""
    if re.fullmatch(r"[0-9a-fA-F]{3}|[0-9a-fA-F]{6}", text):
        text = f"#{text}"
    try:
        return "#{:02x}{:02x}{:02x}".format(*(part >> 8 for part in widget.winfo_rgb(text)))
    except tk.TclError:
        raise ValueError(f"The {name} must be a colour like #2563eb, not {value!r}") from None


@lru_cache(maxsize=8)
def _shade_png(width: int, height: int, radius: int, around: tuple[int, int, int]) -> bytes:
    """What turns a plain hue into the colour area: white to the left, black to the bottom, ``around`` in the corners."""
    rows = []
    for row in range(height):
        bright = 1 - row / max(1, height - 1)
        line = bytearray()
        for column in range(width):
            full = column / max(1, width - 1)
            cover = 1 - full * bright
            grey = (1 - full) * bright / cover if cover else 0.0
            shown = (255 * grey,) * 3
            across, down = max(radius - column - 0.5, column + 0.5 - width + radius), max(radius - row - 0.5, row + 0.5 - height + radius)
            if across > 0 and down > 0:
                corner = min(1.0, max(0.0, (across * across + down * down) ** 0.5 - radius + 0.5))
                total = corner + cover * (1 - corner)
                if total:
                    shown = tuple((a * corner + b * cover * (1 - corner)) / total for a, b in zip(around, shown))  # type: ignore[assignment]
                cover = total
            line += bytes((*(round(part) for part in shown), round(cover * 255)))
        rows.append(bytes(line))
    return paint.png(width, height, rows)


@lru_cache(maxsize=8)
def _hue_png(width: int, height: int, inset: int, square: bool = False) -> bytes:
    """All hues from left to right, with round ends (``square``: with straight ones). The first and the last ``inset``
    pixels keep the end hues."""
    rows, half = [], height / 2
    hues = [colorsys.hsv_to_rgb(min(1.0, max(0.0, (column - inset) / max(1, width - 1 - 2 * inset))), 1, 1) for column in range(width)]
    for row in range(height):
        line = bytearray()
        for column, hue in enumerate(hues):
            away = 0.0 if square else max(half - column - 0.5, column + 0.5 - width + half, 0.0)
            edge = (away * away + (row + 0.5 - half) ** 2) ** 0.5 - half
            line += bytes((*(round(part * 255) for part in hue), round(255 * min(1.0, max(0.0, 0.5 - edge)))))
        rows.append(bytes(line))
    return paint.png(width, height, rows)


class _ColourArea(ctl.Control):
    """Saturation from left to right and brightness from bottom to top. ``place`` is both, from 0 to 1."""

    def __init__(self, master: tk.Misc, width: int, height: int, moved: Callable[[], Any]) -> None:
        self.hue, self.at, self.moved = 0.0, (0.0, 0.0), moved
        self._shade: tuple[tuple[Any, ...], tk.PhotoImage] | None = None
        super().__init__(master, width=width, height=height, cursor="crosshair")
        for sequence in ("<ButtonPress-1>", "<B1-Motion>"):
            self.listen(sequence, self._point)
        for key, across, up in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, 1), ("Down", 0, -1)):
            self.listen(f"<{key}>", lambda _event, across=across, up=up: self._nudge(across * 0.01, up * 0.01))
            self.listen(f"<Shift-{key}>", lambda _event, across=across, up=up: self._nudge(across * 0.1, up * 0.1))

    def show_colour(self, hue: float, at: tuple[float, float]) -> None:
        self.hue, self.at = hue, at
        self.invalidate()

    def _nudge(self, across: float, up: float) -> str:
        self._go(self.at[0] + across, self.at[1] + up)
        return "break"

    def _point(self, event: tk.Event) -> None:
        self._go(event.x / max(1, self.winfo_width() - 1), 1 - event.y / max(1, self.winfo_height() - 1))

    def _go(self, full: float, bright: float) -> None:
        self.show_colour(self.hue, (min(1.0, max(0.0, full)), min(1.0, max(0.0, bright))))
        self.moved()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        shape = paint.shape_of(self)
        corner = min(self.px(8), round((shape.corner or 0) * paint.unit_of(self))) if shape.classic else self.px(8)
        key = (width, height, corner, paint.rgb(self, self.backdrop()))
        if self._shade is None or self._shade[0] != key:
            self._shade = key, tk.PhotoImage(master=self, data=_shade_png(*key), format="png")
        self.create_rectangle(0, 0, width, height, width=0, fill=_hex(self.hue, 1, 1))
        self.stamp(self._shade[1], 0, 0)
        if self.classic:  # the colours lie in a well
            self.round_rect(0, 0, width, height, corner, relief="sunken")
        self.ring(0, 0, width, height, palette, self.px(8))
        radius = self.px(8)
        x = min(width - radius, max(radius, self.at[0] * (width - 1)))
        y = min(height - radius, max(radius, (1 - self.at[1]) * (height - 1)))
        self.disc(x, y, radius, fill=_hex(self.hue, *self.at), outline="#ffffff", width=self.px(2), shadow=self.px(2))


class _HueBar(ctl.Control):
    """All hues in a row. ``hue`` is from 0 to 1."""

    def __init__(self, master: tk.Misc, width: int, height: int, moved: Callable[[], Any]) -> None:
        self.hue, self.moved = 0.0, moved
        self._strip: tuple[tuple[int, int, int], tk.PhotoImage] | None = None
        super().__init__(master, width=width, height=height, cursor="hand2")
        for sequence in ("<ButtonPress-1>", "<B1-Motion>"):
            self.listen(sequence, lambda event: self._go((event.x - self._inset()) / max(1, self.winfo_width() - 1 - 2 * self._inset())))
        for key, step in (("Left", -1), ("Down", -1), ("Right", 1), ("Up", 1)):
            self.listen(f"<{key}>", lambda _event, step=step: self._go(self.hue + step / 360) or "break")
            self.listen(f"<Shift-{key}>", lambda _event, step=step: self._go(self.hue + step / 36) or "break")

    def _inset(self) -> int:
        return self.px(8)

    def show_hue(self, hue: float) -> None:
        self.hue = hue
        self.invalidate()

    def _go(self, hue: float) -> None:
        self.show_hue(min(1.0, max(0.0, hue)))
        self.moved()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        thick, inset = self.px(10), self._inset()
        key = (width, thick, inset, self.classic)
        if self._strip is None or self._strip[0] != key:
            self._strip = key, tk.PhotoImage(master=self, data=_hue_png(*key), format="png")
        self.stamp(self._strip[1], 0, (height - thick) / 2)
        x = inset + self.hue * (width - 1 - 2 * inset)
        if self.classic:  # a raised grey bar across the strip, as on a slider; a dark line around it marks the focus
            press.classic_button(self, x - self.px(4), 0, x + self.px(4) + 1, height, palette, marked=self._focused, tags="ring" if self._focused else "")
            return
        self.disc(x, height / 2, self.px(8), fill=_hex(self.hue, 1, 1), outline=palette["accent"] if self._focused else "#ffffff",
                  width=self.px(2), shadow=self.px(2))


class _Swatches(ctl.Control):
    """Colours to choose from, in rows. The arrow keys move, Enter and Space pick."""

    def __init__(self, master: tk.Misc, colours: list[str], width: int, picked: Callable[[str, bool], Any]) -> None:
        self.colours, self.picked = colours, picked
        self.selected = ""
        self._at, self._hot = 0, -1
        self._side = look.px(master, 24)
        self._pitch = (width - self._side) / (COLUMNS - 1)
        rows = -(-len(colours) // COLUMNS)
        super().__init__(master, width=width, height=round((rows - 1) * self._pitch) + self._side)
        self.listen("<Motion>", lambda event: self._heat(self.at_point(event.x, event.y)))
        self.listen("<Leave>", lambda _event: self._heat(-1))
        self.listen("<ButtonRelease-1>", self._clicked)
        for key, step in (("Left", -1), ("Right", 1), ("Up", -COLUMNS), ("Down", COLUMNS)):
            self.listen(f"<{key}>", lambda _event, step=step: self._move(step))
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            self.listen(key, lambda _event: self.picked(self.colours[self._at], True) or "break")

    def box_of(self, index: int) -> tuple[int, int]:
        return round(index % COLUMNS * self._pitch), round(index // COLUMNS * self._pitch)

    def at_point(self, x: int, y: int) -> int:
        for index in range(len(self.colours)):
            left, top = self.box_of(index)
            if left <= x < left + self._side and top <= y < top + self._side:
                return index
        return -1

    def _heat(self, index: int) -> None:
        if index != self._hot:
            self._hot = index
            tk.Canvas.configure(self, cursor="hand2" if index >= 0 else "")
            self.invalidate()

    def _clicked(self, event: tk.Event) -> None:
        index = self.at_point(event.x, event.y)
        if index >= 0:
            self._at = index
            self.picked(self.colours[index], False)

    def _move(self, step: int) -> str:
        if 0 <= self._at + step < len(self.colours):
            self._at += step
            self.invalidate()
        return "break"

    def show_colour(self, colour: str) -> None:
        self.selected = colour
        if colour in self.colours:
            self._at = self.colours.index(colour)
        self.invalidate()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        for index, colour in enumerate(self.colours):
            left, top = self.box_of(index)
            edge = look.blend(self, colour, palette["text"], 0.45 if index == self._hot else 0.14)
            self.round_rect(left, top, left + self._side, top + self._side, self.px(6), fill=colour, outline="" if self.classic else edge,
                            width=self.px(1), relief="sunken")
            if colour == self.selected:
                red, green, blue = paint.rgb(self, colour)
                ink = "#ffffff" if 0.299 * red + 0.587 * green + 0.114 * blue < 160 else "#000000"
                size = self._side
                points = [(size * 0.28, size * 0.52), (size * 0.44, size * 0.68), (size * 0.73, size * 0.35)]
                self.stamp(paint.strokes(self, size, size, [(points, max(1.6, self.px(2)), ink)]), left, top)
            if index == self._at:
                self.ring(left, top, left + self._side, top + self._side, palette, self.px(6))


def _hex(hue: float, full: float, bright: float) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(round(part * 255) for part in colorsys.hsv_to_rgb(hue, full, bright)))


class ColorField(_TypedField):
    """A colour: a swatch, the hex text and a panel to choose from. ``colors`` replaces the colours of the palette (an
    empty list leaves it out). The value changes while the user drags in the panel."""

    WIDTH = 248

    def __init__(self, master: tk.Misc, value: Any = "", colors: Iterable[str] | None = None, state: str = "normal", placeholder: str = "#rrggbb",
                 **options: Any) -> None:
        self.colors = [as_colour(master, colour, "palette entry") for colour in (PALETTE if colors is None else colors)]
        if "" in self.colors:
            raise ValueError("colors must be a list of colours without empty entries")
        self._area: _ColourArea | None = None
        self._swatch_image: tk.PhotoImage | None = None
        super().__init__(master, value, state, placeholder, **options)

    _empty = ""

    def _make_entry(self, variable: tk.StringVar, **options: Any) -> tk.Entry:
        entry = super()._make_entry(variable, **options)
        self.swatch = tk.Label(self, borderwidth=0, padx=0, pady=0)
        self.swatch.bind("<Button-1>", lambda _event: self.toggle_popup())
        return entry

    def _clean(self, value: Any) -> str:
        return as_colour(self, value)

    def _text_of(self, value: str) -> str:
        return value

    def _read_text(self, text: str) -> str:
        try:
            return as_colour(self, text)
        except ValueError:
            raise ValueError("Enter a colour like #2563eb.") from None

    def _parts(self) -> tuple[list[tk.Widget], list[tk.Widget]]:
        return [self.swatch], [self.button]

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        super()._dress(palette, field, ink, muted)
        edge = look.blend(self, self._value, palette["text"], 0.14) if self._value else palette["border"]
        self._swatch_image = paint.box(self, self.px(18), self.px(18), self.px(5), self._value or field, edge, self.px(1))
        self.swatch.configure(image=self._swatch_image, background=field, cursor=self.button.cget("cursor"))
        if self.is_open and self._popup is not None:
            self._inside.configure(background=palette["surface"])

    # -- the panel
    def _fill_popup(self, popup: fieldbox.Drop) -> None:
        wide, space = self.px(self.WIDTH), self.px(12)
        self._inside = tk.Frame(popup.body, borderwidth=0, background=self.palette()["surface"])
        self._inside.pack(padx=self.px(8), pady=self.px(8))
        self._area = _ColourArea(self._inside, wide, self.px(140), self._dragged)
        self._hue = _HueBar(self._inside, wide, self.px(20), self._dragged)
        self._area.pack()
        self._hue.pack(pady=(space, 0))
        parts: list[ctl.Control] = [self._area, self._hue]
        self._palette_grid = None
        if self.colors:
            self._palette_grid = _Swatches(self._inside, self.colors, wide, self._picked)
            self._palette_grid.pack(pady=(space, 0))
            parts.append(self._palette_grid)
        for part in parts:
            part.apply_palette(self._override or {})
        self._show_in_panel()
        parts[-1].focus_set()
        popup.bind("<Return>", lambda _event: self.close_popup())

    def _changed(self) -> None:
        if self.is_open:
            self._show_in_panel()
        super()._changed()

    def _show_in_panel(self) -> None:
        """Move the handles to the value. A grey has no hue: the bar stays where it is."""
        if self._area is None or not self._area.winfo_exists():
            return
        if self._palette_grid is not None:
            self._palette_grid.show_colour(self._value)
        if self._value and _hex(self._area.hue, *self._area.at) != self._value:
            hue, full, bright = colorsys.rgb_to_hsv(*(part / 255 for part in paint.rgb(self, self._value)))
            if not full or not bright:
                hue = self._area.hue
            self._area.show_colour(hue, (full, bright))
            self._hue.show_hue(hue)

    def _dragged(self) -> None:
        assert self._area is not None
        if self._area.hue != self._hue.hue:
            self._area.show_colour(self._hue.hue, self._area.at)
        self._set(_hex(self._area.hue, *self._area.at))

    def _picked(self, colour: str, close: bool) -> None:
        self._set(colour)
        if close:
            self.close_popup()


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


class AutoCombobox(models.ModelClient, fieldbox.FieldBox):
    """An entry whose drop-down list keeps only the items that match what has been typed."""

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
        if not isinstance(max_rows, int) or isinstance(max_rows, bool) or not 1 <= max_rows <= 50:
            raise ValueError(f"max_rows must be a whole number from 1 to 50, not {max_rows!r}")
        super().__init__(master, state=state, **options)
        self.strict = bool(strict)
        self.max_rows = max_rows
        self.column = column
        self._items: list[str] = []
        self._value = ""
        self._popup: fieldbox.Drop | None = None
        self._list: fieldbox.RowList | None = None
        self._shown: list[str] = []
        self._active = -1
        self._navigated = False
        self._dirty = False  # the text was typed, so the list shows only what matches it
        self._text = tk.StringVar(self)
        self._make_entry(self._text)
        self._hint = look.Hint(self.entry, self._text, placeholder)
        self.button = fieldbox.FieldIcon(self, "chevron_down", self._toggle, raised=True)
        self.entry.bind("<FocusOut>", self._lost_focus, add="+")
        self.entry.bind("<Down>", lambda _e: self._arrow(1))
        self.entry.bind("<Up>", lambda _e: self._arrow(-1))
        self.entry.bind("<Next>", lambda _e: self._arrow(self.max_rows))
        self.entry.bind("<Prior>", lambda _e: self._arrow(-self.max_rows))
        self.entry.bind("<Return>", self._enter)
        self.entry.bind("<KP_Enter>", self._enter)
        self.entry.bind("<Escape>", self._escape)
        for key in ("<F4>", "<Alt-Down>"):
            self.entry.bind(key, lambda _e: self._toggle() or "break")
        self.entry.bind("<Key>", self._typing, add="+")
        self.items = list(items)
        if model is not None:
            self.model = model
        self.value = value
        self._finish()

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
            self._popup = fieldbox.Drop(self, self._popup_closed, palette=self._override)
            panel = fieldbox.ListPanel(self._popup.body, boxed=False, focusable=False, width=1)
            panel.apply_palette(self._override)
            panel.pack(fill="both", expand=True)
            self._list = panel.rows
            self._list.on_pick = self._clicked
            self._list.listen("<Motion>", self._hover)
        self._refresh_list()

    def _refresh_list(self) -> None:
        rows = self._list
        if rows is None or self._popup is None:
            return
        typed = self._text.get() if self._dirty else ""
        self._shown = matches(self._items, typed) if typed else list(self._items)
        if not self._shown:
            self._popup.close()
            return
        rows.rows = self._shown
        rows.configure(height=min(self.max_rows, len(self._shown)) * rows.row_height)
        exact = self._canonical(typed.strip()) if typed else None
        self._active = self._shown.index(exact) if exact in self._shown else 0 if typed else -1
        if self._value in self._shown:
            rows.marked = self._shown.index(self._value)
            if not typed:
                self._active = rows.marked
        self._popup.show(width=self.winfo_width())
        self._highlight()
        self.restyle()

    def _highlight(self) -> None:
        if self._list is not None:
            self._list.chosen = [self._active] if self._active >= 0 else []
            if self._active >= 0:
                self._list.see(self._active)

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
        row = self._list.row_at(event.y) if self._list is not None else -1
        if row >= 0 and row != self._active:
            self._active = row
            self._navigated = True
            self._highlight()

    def _clicked(self, row: int) -> None:
        self._accept(self._shown[row])
        if not look.alive(self):  # on_change destroyed the field
            return
        self.close_list()
        self.entry.icursor(tk.END)

    def _enter(self, _event: tk.Event) -> str:
        if self.state != "normal":
            return "break"
        if self.is_open and 0 <= self._active < len(self._shown) and (self._navigated or self._text.get().strip()):
            self._accept(self._shown[self._active])
        else:
            self._resolve()
        if look.alive(self):  # on_change may have destroyed the field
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
        self.restyle()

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
        self._resolve()
        look.later(self, self.close_list)

    # -- looking right
    def _parts(self) -> tuple[list[tk.Widget], list[tk.Widget]]:
        return [], [self.button]

    def _is_lit(self) -> bool:
        return self._entry_focus or self.is_open

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        usable = self.state == "normal"
        self.button.paint(field, muted, palette["text"] if usable else muted)
        self.button.configure(cursor="hand2" if usable else "")
        self._hint.restyle(field, palette["text_muted" if usable else "text_disabled"], self.entry.cget("font"))

    def _apply_enabled(self) -> None:
        super()._apply_enabled()
        if self.state != "normal":
            self.close_list()


__all__ = ["AutoCombobox", "ColorField", "DateField", "DayMarker", "MonthCalendar", "TimeField", "add_months", "as_colour", "as_date", "matches",
           "month_grid", "parse_time"]
