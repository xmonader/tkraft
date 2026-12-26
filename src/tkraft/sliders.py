"""RangeSlider, Dial and Rating. Standard library only.

    RangeSlider(parent, minimum=0, maximum=100, low=20, high=80, step=5)   # value is (low, high)
    Dial(parent, minimum=0, maximum=10, value=3, step=0.5)                   # a rotary knob
    Rating(parent, maximum=5, value=3.5, allow_half=True)                    # stars

Drawn controls (``ctl.Control``): theme colours, focus ring, ``state="disabled"``, a ``value`` that
is watched, and ``on_change(value)``.

Keys. RangeSlider: Left/Down and Right/Up move the chosen handle by one step, Page Up and Page Down by ten,
Home and End to the end of its reach, Space chooses the other handle. Dial: the same keys move the value.
Rating: Left and Right move by one star (or half), Home clears, End gives all stars, a digit gives that many.
"""

from __future__ import annotations

import math
import tkinter as tk
from typing import Any

from . import ctl as ctl
from . import look as look
from . import paint as paint
from . import press as press
from . import theme as theme_api

ORIENTS = ("horizontal", "vertical")
GOLD = "#e8a600"


class _Scale:
    """A numeric range with a step: snapping and clamping that keep whole numbers whole."""

    def __init__(self, minimum: Any, maximum: Any, step: Any) -> None:
        self.minimum, self.maximum, self.step = ctl.number(minimum, "minimum"), ctl.number(maximum, "maximum"), ctl.number(step, "step")
        if self.maximum <= self.minimum:
            raise ValueError(f"maximum ({maximum}) must be greater than minimum ({minimum})")
        if self.step <= 0 or self.step > self.maximum - self.minimum:
            raise ValueError("step must be above zero and no larger than the range")
        self.whole = all(float(item).is_integer() for item in (self.minimum, self.maximum, self.step))

    def snap(self, value: float) -> Any:
        if value >= self.maximum:  # the end is a stop even when the steps do not land on it
            snapped = self.maximum
        else:
            count = round((max(value, self.minimum) - self.minimum) / self.step)
            snapped = min(self.maximum, self.minimum + count * self.step)
        return int(snapped) if self.whole else round(snapped, 10)

    def check(self, value: Any, name: str) -> Any:
        number = ctl.number(value, name)
        if not self.minimum <= number <= self.maximum:
            raise ValueError(f"{name} must be from {self.minimum:g} to {self.maximum:g}, not {number:g}")
        return self.snap(number)

    def fraction(self, value: float) -> float:
        return (value - self.minimum) / (self.maximum - self.minimum)

    def at(self, fraction: float) -> Any:
        return self.snap(self.minimum + min(1.0, max(0.0, fraction)) * (self.maximum - self.minimum))


class RangeSlider(ctl.Control):
    """A slider with two handles; ``value`` is ``(low, high)`` and low never passes high."""

    default_size = (240, 36)

    def __init__(self, master: tk.Misc, minimum: Any = 0, maximum: Any = 100, low: Any = 25, high: Any = 75,
                 step: Any = 1, orient: str = "horizontal", state: str = "normal", **options: Any) -> None:
        if orient not in ORIENTS:
            raise ValueError(f"orient must be horizontal or vertical, not {orient!r}")
        self.orient = orient
        self.scale = _Scale(minimum, maximum, step)
        self._low, self._high = self.scale.check(low, "low"), self.scale.check(high, "high")
        if self._low > self._high:
            raise ValueError(f"low ({low}) cannot be above high ({high})")
        self._active = "low"
        self._drag = ""
        if orient == "vertical":
            options.setdefault("width", look.px(master, self.default_size[1]))
            options.setdefault("height", look.px(master, self.default_size[0]))
        super().__init__(master, state=state, **options)
        self.listen("<ButtonPress-1>", self._press)
        self.listen("<B1-Motion>", self._motion)
        self.listen("<ButtonRelease-1>", lambda _e: setattr(self, "_drag", ""))
        for keys, direction in ((("<Left>", "<Down>"), -1), (("<Right>", "<Up>"), 1)):
            for key in keys:
                self.listen(key, lambda _e, d=direction: self._nudge(d) or "break")
        self.listen("<Prior>", lambda _e: self._nudge(10) or "break")
        self.listen("<Next>", lambda _e: self._nudge(-10) or "break")
        self.listen("<Home>", lambda _e: self._place(self._active, self.scale.minimum) or "break")
        self.listen("<End>", lambda _e: self._place(self._active, self.scale.maximum) or "break")
        self.listen("<space>", self._switch)

    @property
    def minimum(self) -> Any:
        return self.scale.snap(self.scale.minimum)

    @property
    def maximum(self) -> Any:
        return self.scale.snap(self.scale.maximum)

    @property
    def low(self) -> Any:
        return self._low

    @property
    def high(self) -> Any:
        return self._high

    @property
    def active(self) -> str:
        """The handle the keys move: ``low`` or ``high``."""
        return self._active

    @property
    def value(self) -> tuple[Any, Any]:
        return (self._low, self._high)

    @value.setter
    def value(self, pair: Any) -> None:
        try:
            low, high = pair
        except (TypeError, ValueError):
            raise ValueError(f"value must be a (low, high) pair, not {pair!r}") from None
        low, high = self.scale.check(low, "low"), self.scale.check(high, "high")
        if low > high:
            raise ValueError(f"low ({low}) cannot be above high ({high})")
        if (low, high) != (self._low, self._high):
            self._low, self._high = low, high
            self.invalidate()
            self._changed()

    def _place(self, which: str, target: float) -> None:
        """Move a handle to ``target`` (snapped), stopping at the other handle."""
        if not self.enabled:
            return
        snapped = self.scale.snap(target)
        low, high = (min(snapped, self._high), self._high) if which == "low" else (self._low, max(snapped, self._low))
        if (low, high) != (self._low, self._high):
            self._low, self._high = low, high
            self.invalidate()
            self._changed()

    def _nudge(self, steps: int) -> None:
        if self.enabled:
            current = self._low if self._active == "low" else self._high
            self._place(self._active, current + steps * self.scale.step)

    def _switch(self, _event: tk.Event) -> str:
        if self.enabled:
            self._active = "high" if self._active == "low" else "low"
            self.invalidate()
        return "break"

    # -- geometry and mouse --------------------------------------------------------------------------

    def _extent(self) -> tuple[float, float, float]:
        """(start, end, cross) of the track along its axis, and the cross-axis centre."""
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            width, height = int(self.cget("width")), int(self.cget("height"))
        reach = self.px(9) + self.px(4)
        if self.orient == "horizontal":
            return reach, width - reach, height / 2
        return height - reach, reach, width / 2  # vertical: the minimum is at the bottom

    def _coordinate(self, value: float) -> float:
        start, end, _cross = self._extent()
        return start + (end - start) * self.scale.fraction(value)

    def _fraction_at(self, event: tk.Event) -> float:
        start, end, _cross = self._extent()
        coordinate = event.x if self.orient == "horizontal" else event.y
        return (coordinate - start) / (end - start) if end != start else 0.0

    def _press(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        position = self.scale.minimum + self._fraction_at(event) * (self.scale.maximum - self.scale.minimum)
        if self._low == self._high == self.scale.snap(position):
            self._drag = "either"  # both handles are under the pointer: the first movement says which one is meant
            return
        gap_low, gap_high = abs(position - self._low), abs(position - self._high)
        self._drag = "low" if gap_low < gap_high or (gap_low == gap_high and position < self._low) else "high"
        self._active = self._drag
        self._place(self._drag, position)
        self.invalidate()

    def _motion(self, event: tk.Event) -> None:
        if not self._drag or not self.enabled:
            return
        position = self.scale.minimum + self._fraction_at(event) * (self.scale.maximum - self.scale.minimum)
        if self._drag == "either":
            target = self.scale.snap(position)
            if target == self._low:
                return
            self._drag = self._active = "low" if target < self._low else "high"
        self._place(self._drag, position)

    # -- drawing -----------------------------------------------------------------------------------

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        start, end, cross = self._extent()
        accent = self.faded(palette["accent"], palette)
        a, b = self._coordinate(self._low), self._coordinate(self._high)
        for first, last, colour in ((start, end, look.faint(self, palette, palette["border"])), (a, b, accent)):
            draw_track(self, first, last, cross, self.orient, colour, part=colour is accent)
        for which, along in (("low", a), ("high", b)):
            x, y = (along, cross) if self.orient == "horizontal" else (cross, along)
            draw_handle(self, x, y, accent, palette, focused=self._focused and which == self._active, held=self._drag == which)


def draw_track(control: ctl.Control, first: float, last: float, cross: float, orient: str, colour: str, part: bool = False) -> None:
    """The rounded line of a slider from ``first`` to ``last`` along its axis. ``part`` says that this is the stretch
    that shows the value, not the whole track: in a classic style the track is a groove that lies in, and the stretch
    fills the inside of it."""
    half = control.px(4) / 2
    low, high = min(first, last), max(first, last)
    if high - low < 1:
        return
    if control.classic:
        inset = press.classic_inset(control)
        grow, relief = (0, "") if part else (inset, "sunken")
        fill = colour if part else look.colours(control, control._override)["surface" if control.enabled else "surface_alt"]
        box = (low - grow, cross - half - grow, high + grow, cross + half + grow) if orient == "horizontal" else \
            (cross - half - grow, low - grow, cross + half + grow, high + grow)
        control.round_rect(*box, 0, fill=fill, relief=relief)
        return
    if orient == "horizontal":
        control.round_rect(low, cross - half, high, cross + half, half, fill=colour)
    else:
        control.round_rect(cross - half, low, cross + half, high, half, fill=colour)


def draw_handle(control: ctl.Control, x: float, y: float, accent: str, palette: dict[str, str], focused: bool = False, held: bool = False) -> None:
    """The knob of a slider, with a halo while it is held or has the keyboard."""
    radius = control.px(9)
    if control.classic:  # a raised grey bar across the groove; a dark line around it marks the focus
        along, across = control.px(5), control.px(10)
        wide, high = (along, across) if getattr(control, "orient", "horizontal") == "horizontal" else (across, along)
        marked = focused and control.enabled
        press.classic_button(control, x - wide, y - high, x + wide + 1, y + high, palette, marked=marked, tags="ring" if marked else "")
        return
    if control.enabled and (focused or held):
        control.disc(x, y, radius + control.px(3), fill=look.blend(control, control.backdrop(), palette["accent"], 0.28), tags="ring" if focused else "")
    knob = palette["accent"] if paint.shape_of(control).contrast else "#ffffff"  # white would vanish into a white page
    knob = knob if control.enabled else look.blend(control, "#ffffff", palette["window"], 0.3)
    control.disc(x, y, radius, fill=knob, outline=accent, width=control.px(2), shadow=control.px(2) if control.enabled else 0)


class Dial(ctl.Control):
    """A rotary knob. Drag round it, use the wheel or the keys. ``value`` is between ``minimum`` and ``maximum``."""

    default_size = (96, 96)
    START, SWEEP = 225.0, 270.0  # degrees, Tk style: counter-clockwise from three o'clock; the knob turns clockwise

    def __init__(self, master: tk.Misc, minimum: Any = 0, maximum: Any = 100, value: Any = 0, step: Any = 1,
                 show_value: bool = True, state: str = "normal", **options: Any) -> None:
        self.scale = _Scale(minimum, maximum, step)
        self._value = self.scale.check(value, "value")
        self.show_value = bool(show_value)
        super().__init__(master, state=state, **options)
        self.listen("<ButtonPress-1>", self._turn)
        self.listen("<B1-Motion>", self._turn)
        self.listen("<MouseWheel>", self._wheel)
        self.listen("<Button-4>", lambda e: self._wheel(e, 1))
        self.listen("<Button-5>", lambda e: self._wheel(e, -1))
        for keys, direction in ((("<Left>", "<Down>"), -1), (("<Right>", "<Up>"), 1)):
            for key in keys:
                self.listen(key, lambda _e, d=direction: self._nudge(d) or "break")
        self.listen("<Prior>", lambda _e: self._nudge(10) or "break")
        self.listen("<Next>", lambda _e: self._nudge(-10) or "break")
        self.listen("<Home>", lambda _e: self._choose(self.scale.minimum) or "break")
        self.listen("<End>", lambda _e: self._choose(self.scale.maximum) or "break")

    @property
    def minimum(self) -> Any:
        return self.scale.snap(self.scale.minimum)

    @property
    def maximum(self) -> Any:
        return self.scale.snap(self.scale.maximum)

    @property
    def value(self) -> Any:
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        self._set(self.scale.check(value, "value"))

    def _choose(self, value: float) -> None:
        """What the user does with a key or the mouse; a disabled dial ignores it."""
        if self.enabled:
            self._set(value)

    def _set(self, value: float) -> None:
        snapped = self.scale.snap(value)
        if snapped != self._value:
            self._value = snapped
            self.invalidate()
            self._changed()

    def _nudge(self, steps: int) -> None:
        self._choose(self._value + steps * self.scale.step)

    def _wheel(self, event: tk.Event, direction: int = 0) -> str:
        if not direction:
            direction = 1 if getattr(event, "delta", 0) > 0 else -1
        self._nudge(direction)
        return "break"

    def _turn(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        cx, cy = self.winfo_width() / 2, self.winfo_height() / 2
        if abs(event.x - cx) < 1 and abs(event.y - cy) < 1:
            return
        angle = math.degrees(math.atan2(cy - event.y, event.x - cx)) % 360
        turned = (self.START - angle) % 360  # clockwise from the start
        if turned > self.SWEEP:  # in the gap at the bottom: the nearer end
            turned = self.SWEEP if turned < self.SWEEP + (360 - self.SWEEP) / 2 else 0.0
        self._set(self.scale.minimum + turned / self.SWEEP * (self.scale.maximum - self.scale.minimum))

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        size = min(width, height) - 2 * self.px(3)
        thick = max(self.px(5), round(size / 13))
        if size < 20:
            return
        cx, cy = width / 2, height / 2
        fraction = self.scale.fraction(self._value)
        accent = self.faded(palette["accent"], palette)
        begin = 90 - self.START  # paint counts clockwise from twelve o'clock
        track = palette["border"]
        if paint.shape_of(self).contrast:  # the lines of high contrast are as strong as its accent: a grey between them
            track = look.legible(self, look.faint(self, palette, track), [accent], 3.0)
        self.stamp(paint.ring(self, size, thick, begin, self.SWEEP * fraction, accent if fraction else "", track, begin, self.SWEEP), cx, cy, "center")
        knob = size / 2 - thick - self.px(6)
        if knob > 4:
            if self.classic:  # a raised grey knob with a dark mark
                side = max(1, round(knob * 2))
                left, top = round(cx - side / 2), round(cy - side / 2)
                self.round_rect(left, top, left + side, top + side, side / 2, fill=palette["window"], relief="raised")
                accent = palette["text"] if self.enabled else palette["text_disabled"]
            else:
                self.disc(cx, cy, knob, fill=palette["surface"] if self.enabled else palette["surface_alt"], outline=palette["border"],
                          width=self.px(1), shadow=self.px(5) if self.enabled else 0)
            theta = math.radians(self.START - self.SWEEP * fraction)
            reach = knob - self.px(7)
            self.disc(cx + reach * math.cos(theta), cy - reach * math.sin(theta), self.px(3), fill=accent)
        if self.show_value and knob > 14:
            text = f"{self._value:g}" if isinstance(self._value, float) else str(self._value)
            font = self.font(1.05, "bold")
            self.create_text(cx, cy, text=ctl.fit_text(font, text, int(knob * 1.3)), font=font, fill=self.ink(palette))
        if self._focused and self.enabled:
            self.disc(cx, cy, min(width, height) / 2, outline=palette["accent"], width=self.px(2), tags="ring")


def _star(cx: float, cy: float, outer: float) -> list[tuple[float, float]]:
    inner = outer * 0.42
    return [
        (cx + (outer if i % 2 == 0 else inner) * math.cos(math.radians(-90 + 36 * i)),
         cy + (outer if i % 2 == 0 else inner) * math.sin(math.radians(-90 + 36 * i)))
        for i in range(10)
    ]


def _clip_left(points: list[tuple[float, float]], limit: float) -> list[tuple[float, float]]:
    """The part of a polygon at or left of ``x == limit`` (Sutherland-Hodgman against one edge)."""
    clipped: list[tuple[float, float]] = []
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        inside1, inside2 = x1 <= limit, x2 <= limit
        if inside1:
            clipped.append((x1, y1))
        if inside1 != inside2:
            t = (limit - x1) / (x2 - x1)
            clipped.append((limit, y1 + t * (y2 - y1)))
    return clipped


class Rating(ctl.Control):
    """A row of stars. ``value`` is 0 to ``maximum`` (in halves when ``allow_half``). Clicking the star
    that is already the value clears it."""

    default_size = (140, 30)

    def __init__(self, master: tk.Misc, maximum: int = 5, value: Any = 0, allow_half: bool = False, state: str = "normal", **options: Any) -> None:
        self.maximum = ctl.whole(maximum, "maximum", 1, 20)
        self.allow_half = bool(allow_half)
        self._value = self._check(value)
        self._hover: float | None = None
        super().__init__(master, state=state, **options)
        self.listen("<Motion>", self._motion)
        self.listen("<Leave>", lambda _e: self._preview(None))
        self.listen("<ButtonRelease-1>", self._click)
        self.listen("<Left>", lambda _e: self._nudge(-1) or "break")
        self.listen("<Right>", lambda _e: self._nudge(1) or "break")
        self.listen("<Home>", lambda _e: self._choose(0) or "break")
        self.listen("<End>", lambda _e: self._choose(self.maximum) or "break")
        self.listen("<Key>", self._digit)

    @property
    def _unit(self) -> float:
        return 0.5 if self.allow_half else 1.0

    def _check(self, value: Any) -> Any:
        number = ctl.number(value, "value")
        if not 0 <= number <= self.maximum:
            raise ValueError(f"value must be from 0 to {self.maximum}, not {number:g}")
        if number % self._unit:
            raise ValueError(f"value must be a {'multiple of 0.5' if self.allow_half else 'whole number'}, not {number:g}")
        return int(number) if number == int(number) else number

    @property
    def value(self) -> Any:
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        self._set(self._check(value))

    def _choose(self, value: float) -> None:
        """What the user does with a key or the mouse; a disabled rating ignores it."""
        if self.enabled:
            self._set(value)

    def _set(self, value: float) -> None:
        if value != self._value:
            self._value = int(value) if value == int(value) else value
            self.invalidate()
            self._changed()

    def _nudge(self, direction: int) -> None:
        self._choose(min(self.maximum, max(0, self._value + direction * self._unit)))

    def _digit(self, event: tk.Event) -> None:
        # not isdigit(): it is true for a superscript two, which int() refuses
        if len(event.char) == 1 and event.char in "0123456789" and int(event.char) <= self.maximum:
            self._choose(int(event.char))

    def _cell(self) -> float:
        return min(self.winfo_width() / self.maximum, self.winfo_height() * 1.15)

    def _value_at(self, x: int) -> float:
        cell = self._cell()
        if cell <= 0 or x < 0:
            return 0
        position = min(self.maximum, x / cell)
        whole_part = math.floor(position)
        if self.allow_half:
            return min(self.maximum, whole_part + (0.5 if position - whole_part < 0.5 else 1.0))
        return min(self.maximum, whole_part + 1)

    def _on_stars(self, x: int) -> bool:
        return 0 <= x < self._cell() * self.maximum

    def _motion(self, event: tk.Event) -> None:
        if self.enabled:
            self._preview(self._value_at(event.x) if self._on_stars(event.x) else None)

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._preview(None)

    def _preview(self, value: float | None) -> None:
        if value != self._hover:
            self._hover = value
            self.configure(cursor="hand2" if value is not None else "")
            self.invalidate()

    def _click(self, event: tk.Event) -> None:
        if not self.enabled or not 0 <= event.y < self.winfo_height() or not self._on_stars(event.x):
            return
        chosen = self._value_at(event.x)
        self._set(0 if chosen == self._value else chosen)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        cell = self._cell()
        shown = self._hover if self._hover is not None else self._value
        outer = max(4.0, min(cell, height) / 2 - self.px(3))
        # The built-in warning colour is a brown made for text; a theme's own one is used as it is.
        gold = GOLD if palette["warning"] in theme_api.BUILTIN_COLORS["warning"].values() else palette["warning"]
        fill = gold if self.enabled else look.blend(self, gold, palette["window"], 0.6)
        empty = palette["border"] if self.classic else look.blend(self, palette["border"], palette["surface_alt"], 0.25)  # on grey the pale one is lost
        empty = look.faint(self, palette, empty)
        for index in range(self.maximum):
            left, side = round(cell * index), math.ceil(cell)
            points = tuple(_star(cell / 2, height / 2, outer))
            part = min(1.0, max(0.0, shown - index))
            if part < 1.0:
                self.stamp(paint.polygon(self, side, height, points, empty, empty, self.px(2)), left, 0)
            if part > 0:
                chosen = points if part >= 1.0 else tuple(_clip_left(list(points), cell / 2))
                self.stamp(paint.polygon(self, side, height, chosen, fill, fill if part >= 1.0 else "", self.px(2)), left, 0)
        self.ring(0, 0, min(width, cell * self.maximum), height, palette, self.px(6))
