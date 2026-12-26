"""A bar gauge, lying or standing, with zones, a target mark and a scale. Standard library only.

    LinearGauge(parent, value=62, label="Disk", unit="%")
    LinearGauge(parent, value=3.1, maximum=5, orientation="vertical", target=4, warn_at=None, danger_at=None,
                zones=[(0, 1, "danger"), (1, 2, "warning")], format=lambda v: f"{v:.1f}", unit=" bar")

It follows ``indicators.RadialGauge``: the bar turns amber at ``warn_at`` and red at ``danger_at``, ``level()`` names
the state, and ``get``/``set`` mirror ``value``. A value outside the range stays what it is and the text shows it; the
bar stops at the end of the scale. It only shows something, so it takes no keyboard focus.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable
from typing import Any

from . import ctl as ctl
from . import indicators as indicators
from . import look as look

ORIENTATIONS = ("horizontal", "vertical")
MOST_TICKS = 100


def _plain(value: float) -> str:
    return f"{value:.10g}"


class LinearGauge(ctl.Control):
    """A bar gauge. See the module text."""

    focusable = False

    def __init__(self, master: tk.Misc, value: Any = 0, minimum: Any = 0, maximum: Any = 100, label: str = "", unit: str = "",
                 warn_at: Any = 70, danger_at: Any = 90, zones: Iterable[Any] = (), target: Any = None, ticks: int = 5,
                 format: Callable[[float], str] | None = None, orientation: str = "horizontal", state: str = "normal", **options: Any) -> None:
        if orientation not in ORIENTATIONS:
            raise ValueError(f"orientation must be one of {', '.join(ORIENTATIONS)}, not {orientation!r}")
        self.orientation = orientation
        self.minimum, self.maximum = ctl.number(minimum, "minimum"), ctl.number(maximum, "maximum")
        span = self.maximum - self.minimum
        if not 0 < span < float("inf"):
            raise ValueError(f"maximum ({maximum}) must be greater than minimum ({minimum}), by a finite amount")
        self.warn_at = None if warn_at is None else ctl.number(warn_at, "warn_at")
        self.danger_at = None if danger_at is None else ctl.number(danger_at, "danger_at")
        if self.warn_at is not None and self.danger_at is not None and self.warn_at > self.danger_at:
            raise ValueError(f"warn_at ({warn_at}) cannot be above danger_at ({danger_at})")
        self.label, self.unit = str(label), str(unit)
        self.ticks = ctl.whole(ticks, "ticks", 0, MOST_TICKS)
        if format is not None and not callable(format):
            raise ValueError(f"format must be a function or None, not {format!r}")
        self.format = format or _plain
        self.zones = self._check_zones(master, zones)
        self._target = None if target is None else ctl.number(target, "target")
        self._value = ctl.number(value, "value")
        self.default_size = (220, 76) if orientation == "horizontal" else (96, 220)
        super().__init__(master, state=state, **options)

    @staticmethod
    def _check_zones(master: tk.Misc, zones: Iterable[Any]) -> list[tuple[float, float, str]]:
        checked = []
        for zone in zones or ():
            try:
                start, end, colour = zone
                start, end = ctl.number(start, "start"), ctl.number(end, "end")
                master.winfo_rgb(indicators.status_colour(master, look.colours(master), str(colour)))
            except (TypeError, ValueError, tk.TclError):
                raise ValueError(f"zones must be (start, end, colour) with numbers and a colour of the theme or of Tk, not {zone!r}") from None
            if end <= start:
                raise ValueError(f"zones must end above their start, not {zone!r}")
            checked.append((start, end, str(colour)))
        return checked

    # -- the value ----------------------------------------------------------------------------------------

    @property
    def value(self) -> float:
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        number = ctl.number(value, "value")
        if number != self._value:
            self._value = number
            self.invalidate()
            self._changed()

    def get(self) -> float:
        return self._value

    def set(self, value: Any) -> None:
        self.value = value

    @property
    def target(self) -> float | None:
        """Where the target mark stands; None for no mark."""
        return self._target

    @target.setter
    def target(self, target: Any) -> None:
        number = None if target is None else ctl.number(target, "target")
        if number != self._target:
            self._target = number
            self.invalidate()

    def level(self) -> str:
        """``ok``, ``warn`` or ``danger`` for the current value."""
        if self.danger_at is not None and self._value >= self.danger_at:
            return "danger"
        return "warn" if self.warn_at is not None and self._value >= self.warn_at else "ok"

    def _fraction(self, value: float) -> float:
        """Where ``value`` lies on the scale, from 0 to 1; outside the range it is at an end."""
        return (max(self.minimum, min(self.maximum, value)) - self.minimum) / (self.maximum - self.minimum)

    # -- drawing --------------------------------------------------------------------------------------------

    def _text(self, value: float) -> str:
        return str(self.format(value))

    def _scale(self) -> list[tuple[float, str]]:
        """The ticks as (place from 0 to 1, text)."""
        if not self.ticks:
            return []
        step = (self.maximum - self.minimum) / self.ticks
        return [(number / self.ticks, self._text(self.maximum if number == self.ticks else self.minimum + step * number))
                for number in range(self.ticks + 1)]

    def _colour(self, palette: dict[str, str]) -> str:
        if not self.enabled:
            return palette["text_disabled"]
        name = {"ok": "success", "warn": "warning", "danger": "danger"}[self.level()]
        return indicators.status_colour(self, palette, name)

    def _zone_colour(self, palette: dict[str, str], name: str) -> str:
        if not self.enabled:
            return palette["border"]
        return look.legible(self, indicators.status_colour(self, palette, name), [self.backdrop()], 3.0)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self.orientation == "horizontal":
            self._lying(width, height, palette)
        else:
            self._standing(width, height, palette)

    def _track(self, left: int, top: int, right: int, bottom: int, palette: dict[str, str]) -> None:
        radius = min(right - left, bottom - top) / 2
        self.round_rect(left, top, right, bottom, radius, fill=look.faint(self, palette, palette["surface_alt"]), relief="sunken")

    def _bar(self, left: int, top: int, right: int, bottom: int, palette: dict[str, str]) -> None:
        if right > left and bottom > top:
            radius = min(right - left, bottom - top) / 2
            self.round_rect(left, top, right, bottom, radius, fill=self._colour(palette), tags="bar")

    def _head(self, width: int, palette: dict[str, str], font: Any, small: Any) -> int:
        """The label at the left and the value at the right; returns the height they take."""
        shown = f"{self._text(self._value)}{self.unit}"
        high = font.metrics("linespace")
        room = width - 2 * self.px(2)
        shown = ctl.fit_text(font, shown, room)
        self.create_text(width - self.px(2), 0, text=shown, font=font, anchor="ne", fill=self.ink(palette), tags="valuetext")
        if self.label:
            left = ctl.fit_text(small, self.label, room - font.measure(shown) - self.px(8))
            if left:
                self.create_text(self.px(2), high / 2, text=left, font=small, anchor="w", fill=self.ink(palette, "text_muted"))
        return high

    def _lying(self, width: int, height: int, palette: dict[str, str]) -> None:
        font, small = self.font(1.15, "bold"), self.font(0.85)
        thick, strip, gap = self.px(10), self.px(4), self.px(3)
        side = self.px(4)
        left, right = side, width - side
        if right - left < thick:
            return
        top = self._head(width, palette, font, small) + self.px(5)
        span = right - left
        self._track(left, top, right, top + thick, palette)
        self._bar(left, top, left + round(span * self._fraction(self._value)), top + thick, palette)
        below = top + thick + gap
        for start, end, name in self.zones:
            from_x, to_x = left + round(span * self._fraction(start)), left + round(span * self._fraction(end))
            if to_x > from_x:
                self.create_rectangle(from_x, below, to_x, below + strip, fill=self._zone_colour(palette, name), width=0, tags="zone")
        if self.zones:
            below += strip + gap
        self._ticks_below(left, right, below, width, palette, small)
        if self._target is not None:
            x = left + round(span * self._fraction(self._target))
            thickness = max(2, self.px(2))
            x = min(max(x - thickness // 2, left), right - thickness)
            self.create_rectangle(x, top - self.px(3), x + thickness, top + thick + self.px(3), fill=self.ink(palette), width=0, tags="target")

    def _ticks_below(self, left: int, right: int, top: int, width: int, palette: dict[str, str], font: Any) -> None:
        scale = self._scale()
        if not scale:
            return
        widest = max(font.measure(text) for _place, text in scale)
        every = max(1, -(-(widest + self.px(8)) * self.ticks // max(1, right - left)))
        edge = -self.px(4)  # where the label before ends
        for number, (place, text) in enumerate(scale):
            x = left + round((right - left) * place)
            self.create_line(x, top, x, top + self.px(3), fill=palette["border"])
            if number % every:
                continue
            wide = font.measure(text)
            start = min(max(0, x - wide // 2), width - wide)
            if start >= edge + self.px(4):
                self.create_text(start, top + self.px(4), text=text, font=font, anchor="nw", fill=self.ink(palette, "text_muted"), tags="ticklabel")
                edge = start + wide

    def _standing(self, width: int, height: int, palette: dict[str, str]) -> None:
        font, small = self.font(1.15, "bold"), self.font(0.85)
        thick, strip, gap = self.px(10), self.px(4), self.px(3)
        line = small.metrics("linespace")
        value_h = font.metrics("linespace")
        top = value_h + self.px(8) + line // 2
        bottom = height - (line + self.px(6) if self.label else 0) - line // 2 - self.px(2)
        self.create_text(width / 2, 0, text=ctl.fit_text(font, f"{self._text(self._value)}{self.unit}", width), font=font, anchor="n",
                         fill=self.ink(palette), tags="valuetext")
        if self.label:
            self.create_text(width / 2, height, text=ctl.fit_text(small, self.label, width), font=small, anchor="s",
                             fill=self.ink(palette, "text_muted"))
        if bottom - top < thick:
            return
        scale = self._scale()
        widest = max((small.measure(text) for _place, text in scale), default=0)
        extra = (gap + strip if self.zones else 0) + (self.px(8) + widest if scale else 0)
        left = max(self.px(4), (width - thick - extra) // 2)
        span = bottom - top
        self._track(left, top, left + thick, bottom, palette)
        self._bar(left, bottom - round(span * self._fraction(self._value)), left + thick, bottom, palette)
        beside = left + thick + gap
        for start, end, name in self.zones:
            from_y, to_y = bottom - round(span * self._fraction(start)), bottom - round(span * self._fraction(end))
            if from_y > to_y:
                self.create_rectangle(beside, to_y, beside + strip, from_y, fill=self._zone_colour(palette, name), width=0, tags="zone")
        if self.zones:
            beside += strip + gap
        every = max(1, -(-line * self.ticks // max(1, span)))
        for number, (place, text) in enumerate(scale):
            y = bottom - round(span * place)
            self.create_line(beside, y, beside + self.px(3), y, fill=palette["border"])
            if not number % every:
                self.create_text(beside + self.px(6), y, text=text, font=small, anchor="w", fill=self.ink(palette, "text_muted"), tags="ticklabel")
        if self._target is not None:
            thickness = max(2, self.px(2))
            y = bottom - round(span * self._fraction(self._target))
            y = min(max(y - thickness // 2, top), bottom - thickness)
            self.create_rectangle(left - self.px(3), y, left + thick + self.px(3), y + thickness, fill=self.ink(palette), width=0, tags="target")


__all__ = ["LinearGauge", "ORIENTATIONS"]
