"""Slider and NumberStepper: one number in a range. Standard library only.

    Slider(parent, minimum=0, maximum=100, value=30, step=5, show_value=True, ticks=5)
    Slider(parent, minimum=0, maximum=1, value=0.5, step=0.05, orient="vertical")
    NumberStepper(parent, minimum=1, maximum=20, value=2)            # a minus and a plus button

``value`` is an int while the range and the step are whole numbers. ``variable`` (an IntVar, DoubleVar or
StringVar) is kept in step in both directions; a number outside the range shows as the nearest end. ``ticks`` is
the number of marks along the track, with one at each end. While the handle is dragged a bubble shows the value.

Keys: arrows move by one step, Page Up and Page Down by ten, Home and End to the ends; the wheel moves by one.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any

from . import ctl as ctl
from . import look as look
from . import paint as paint
from . import press as press
from .press import Drawn, Pressable, Ticker
from .sliders import ORIENTS, _Scale, draw_handle, draw_track

REPEAT_AFTER_MS = 400
REPEAT_MS = 70


class _Number(Pressable):
    """A number in a range that the keys and the wheel change."""

    def __init__(self, master: tk.Misc, minimum: Any, maximum: Any, value: Any, step: Any, variable: tk.Variable | None, state: str, **options: Any) -> None:
        if variable is not None and not isinstance(variable, tk.Variable):
            raise ValueError(f"variable must be a tkinter variable, not {variable!r}")
        self._range = _Scale(minimum, maximum, step)
        if isinstance(variable, tk.IntVar) and not self._range.whole:
            raise ValueError("variable must be a DoubleVar when the range or the step has a fraction: an IntVar cuts it off")
        self._value = self._range.check(self._range.minimum if value is None else value, "value")
        self._variable = variable
        super().__init__(master, state=state, **options)
        for keys, steps in ((("<Left>", "<Down>"), -1), (("<Right>", "<Up>"), 1), (("<Next>",), -10), (("<Prior>",), 10)):
            for key in keys:
                self.listen(key, lambda _event, steps=steps: self._nudge(steps))
        self.listen("<Home>", lambda _event: self._choose(self._range.minimum))
        self.listen("<End>", lambda _event: self._choose(self._range.maximum))
        self.listen("<MouseWheel>", lambda event: self._nudge(1 if event.delta > 0 else -1))
        self.listen("<Button-4>", lambda _event: self._nudge(1))
        self.listen("<Button-5>", lambda _event: self._nudge(-1))
        if variable is not None:
            self._value = self._read()
            look.trace(self, variable, self._from_variable)

    @property
    def minimum(self) -> Any:
        return self._range.snap(self._range.minimum)

    @property
    def maximum(self) -> Any:
        return self._range.snap(self._range.maximum)

    @property
    def step(self) -> Any:
        return int(self._range.step) if self._range.whole else self._range.step

    @property
    def variable(self) -> tk.Variable | None:
        return self._variable

    @property
    def value(self) -> Any:
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        self._set(self._range.check(value, "value"))

    def _set(self, value: Any) -> None:
        if value == self._value:
            return
        self._value = value
        if self._variable is not None:
            self._variable.set(value)
        self.invalidate()
        self._changed()

    def _choose(self, value: float) -> str | None:
        """What the user does with a key, the wheel or the mouse."""
        if not self.enabled:
            return None  # the wheel may scroll what is behind it
        self._set(self._range.snap(value))
        return "break"

    def _nudge(self, steps: int) -> str | None:
        return self._choose(self._value + steps * self._range.step)

    def _read(self) -> Any:
        try:
            return self._range.snap(ctl.number(float(self._variable.get()), "value"))  # type: ignore[union-attr]
        except (tk.TclError, ValueError):  # half typed text in an entry with the same variable
            return self._value

    def _from_variable(self) -> None:
        value = self._read()
        if value != self._value:
            self._value = value
            self.invalidate()
            self._changed()

    def _widest(self, font: Any) -> int:
        """Room for any value: that of the ends and of the first and last step."""
        scale = self._range
        samples = (scale.minimum, scale.minimum + scale.step, scale.maximum - scale.step, scale.maximum)
        return max(font.measure(str(scale.snap(number))) for number in samples)


class _Bubble(Drawn):
    """The value over the handle while it is dragged: a child of the window, so no frame cuts it off."""

    focusable = False
    ARROW = 5

    def __init__(self, slider: Slider) -> None:
        self.slider = slider
        super().__init__(slider.winfo_toplevel())

    def natural(self, width: int) -> tuple[int, int]:
        font = self.font(0.9)
        return max(self.px(28), font.measure(str(self.slider.value)) + self.px(14)), font.metrics("linespace") + self.px(6) + self.px(self.ARROW)

    def backdrop(self) -> str:
        return self.slider.backdrop()

    def follow(self) -> None:
        """Move over the handle; under it when the window has no room above."""
        slider, top = self.slider, self.master
        self._fit()
        wide, high = int(self.cget("width")), int(self.cget("height"))
        along, (_start, _end, cross) = slider._coordinate(), slider._track()
        x, y = (along, cross) if slider.orient == "horizontal" else (cross, along)
        x += slider.winfo_rootx() - top.winfo_rootx() - wide / 2
        y += slider.winfo_rooty() - top.winfo_rooty()
        reach = self.px(13)
        self.below = y - reach - high < 0
        self.place(x=round(max(0, min(x, top.winfo_width() - wide))), y=round(y + reach if self.below else y - reach - high), width=wide, height=high)
        tk.Misc.lift(self)
        self.redraw()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        arrow, fill = self.px(self.ARROW), palette["text"]
        top = arrow if self.below else 0
        box = height - arrow
        self.round_rect(0, top, width, top + box, self.px(6), fill=fill)
        points = [(0, arrow), (arrow, 0), (arrow * 2, arrow)] if self.below else [(0, 0), (arrow * 2, 0), (arrow, arrow)]
        self.stamp(paint.polygon(self, arrow * 2, arrow, points, fill=fill), width / 2 - arrow, 0 if self.below else box)
        self.create_text(width / 2, top + box / 2, text=str(self.slider.value), font=self.font(0.9), fill=palette["window"])


class Slider(_Number):
    """A track with one handle. See the module text."""

    def __init__(self, master: tk.Misc, minimum: Any = 0, maximum: Any = 100, value: Any = None, step: Any = 1, orient: str = "horizontal",
                 show_value: bool = False, ticks: int = 0, variable: tk.Variable | None = None, state: str = "normal", **options: Any) -> None:
        if orient not in ORIENTS:
            raise ValueError(f"orient must be horizontal or vertical, not {orient!r}")
        self.orient, self.show_value = orient, bool(show_value)
        self.ticks = ctl.whole(ticks, "ticks", 0, 101)
        if self.ticks == 1:
            raise ValueError("ticks must be 0 or at least 2, one for each end, not 1")
        self.bubble: _Bubble | None = None
        super().__init__(master, minimum, maximum, value, step, variable, state, **options)
        self.listen("<Destroy>", lambda _event: self._drop())
        self.listen("<Unmap>", lambda _event: self._drop())

    def natural(self, width: int) -> tuple[int, int]:
        across = self.px(44 if self.ticks else 34)
        if self.orient == "horizontal":
            return self.px(240), across
        room = self._widest(self.font()) + self.px(6) if self.show_value else 0
        return max(across, room), self.px(200)

    # -- geometry and mouse -------------------------------------------------------------------------

    def _track(self) -> tuple[float, float, float]:
        """Where the minimum and the maximum are along the axis, and the middle across it."""
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            width, height = int(self.cget("width")), int(self.cget("height"))
        reach, shift = self.px(13), self.px(5) if self.ticks else 0
        if self.orient == "horizontal":
            room = self._widest(self.font()) + self.px(8) if self.show_value else 0
            return reach, width - reach - room, height / 2 - shift
        room = self.font().metrics("linespace") + self.px(2) if self.show_value else 0
        return height - reach - room, reach, width / 2 - shift  # the minimum is at the bottom

    def _coordinate(self) -> float:
        start, end, _cross = self._track()
        return start + (end - start) * self._range.fraction(self._value)

    def _follow_pointer(self, event: tk.Event) -> None:
        start, end, _cross = self._track()
        along = event.x if self.orient == "horizontal" else event.y
        self._choose(self._range.at((along - start) / (end - start) if end != start else 0.0))
        if self.bubble is not None:
            self.bubble.follow()

    def _pointer_pressed(self, event: tk.Event) -> None:
        super()._pointer_pressed(event)
        if self.held:
            self.bubble = self.bubble or _Bubble(self)
            self._follow_pointer(event)

    def _pointer_moved(self, event: tk.Event) -> None:
        if self.held:
            self._follow_pointer(event)
        else:
            super()._pointer_moved(event)

    def _pointer_released(self, event: tk.Event) -> None:
        self._drop()
        super()._pointer_released(event)

    def press(self, part: str) -> None:
        """The value followed the pointer already."""

    def _apply_enabled(self) -> None:
        super()._apply_enabled()
        if not self.enabled:
            self._drop()

    def _drop(self) -> None:
        bubble, self.bubble = self.bubble, None
        if bubble is not None:
            try:
                bubble.destroy()
            except tk.TclError:
                pass  # the window went first

    # -- drawing ------------------------------------------------------------------------------------

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        start, end, cross = self._track()
        flat, accent, along = self.orient == "horizontal", self.faded(palette["accent"], palette), self._coordinate()
        for index in range(self.ticks):
            at = round(start + (end - start) * index / (self.ticks - 1))
            near, thick = round(cross + self.px(13)), self.px(1)
            box = (at, near, at + thick, near + self.px(5)) if flat else (near, at, near + self.px(5), at + thick)
            passed = (at <= along) if flat else (at >= along)
            colour = accent if passed else look.blend(self, palette["border"], palette["text_muted"], 0.4 if self.enabled else 0.0)
            self.create_rectangle(*box, fill=colour, width=0)
        draw_track(self, start, end, cross, self.orient, look.faint(self, palette, look.blend(self, palette["border"], palette["surface_alt"], 0.3)))
        draw_track(self, start, along, cross, self.orient, accent, part=True)
        x, y = (along, cross) if flat else (cross, along)
        draw_handle(self, x, y, accent, palette, focused=self._focused, held=self.held != "")
        if self.show_value:
            place = (width - self.px(2), cross, "e") if flat else (cross, height, "s")
            self.create_text(place[0], place[1], anchor=place[2], text=str(self._value), font=self.font(), fill=self.ink(palette))


class NumberStepper(_Number):
    """A number between a minus and a plus button in one rounded control. Holding a button repeats it."""

    def __init__(self, master: tk.Misc, minimum: Any = 0, maximum: Any = 100, value: Any = None, step: Any = 1, variable: tk.Variable | None = None,
                 state: str = "normal", **options: Any) -> None:
        super().__init__(master, minimum, maximum, value, step, variable, state, **options)
        for key, steps in (("<minus>", -1), ("<KP_Subtract>", -1), ("<plus>", 1), ("<KP_Add>", 1), ("<equal>", 1)):
            self.listen(key, lambda _event, steps=steps: self._nudge(steps))
        self._repeat = Ticker(self, REPEAT_AFTER_MS, self._again)

    def natural(self, width: int) -> tuple[int, int]:
        font = self.font()
        high = max(self.px(34), font.metrics("linespace") + self.px(8))
        return 2 * high + max(self.px(40), self._widest(font) + self.px(16)), high

    def can(self, part: str) -> bool:
        """Whether the ``minus`` or ``plus`` button has somewhere to go."""
        return self.enabled and (self._value > self._range.minimum if part == "minus" else self._value < self._range.maximum)

    def part_at(self, x: int, y: int) -> str:
        width, height = self.winfo_width(), self.winfo_height()
        if not (0 <= x < width and 0 <= y < height):
            return ""
        part = "minus" if x < height else "plus" if x >= width - height else ""
        return part if part and self.can(part) else ""

    def press(self, part: str) -> None:
        """The pressed button did its step already."""

    def _step(self) -> None:
        self._nudge(-1 if self.held == "minus" else 1)

    def _again(self) -> bool:
        if not self.held or not self.can(self.held):
            return False
        if self.hot == self.held:
            self._step()
        self._repeat.interval = REPEAT_MS
        return True

    def _pointer_pressed(self, event: tk.Event) -> None:
        super()._pointer_pressed(event)
        if self.held:
            self._repeat.interval = REPEAT_AFTER_MS
            self._repeat.start()
            self._step()

    def _pointer_released(self, event: tk.Event) -> None:
        self._repeat.stop()
        super()._pointer_released(event)
        if look.alive(self):
            self._pointer_moved(event)  # the button may have reached its end

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        fill = palette["surface"] if self.enabled else palette["surface_alt"]
        edge, thick = look.field_edge(self, palette, self._focused and self.enabled)
        if self.classic:  # a white field that lies in, with a small grey button at each end
            edge = press.classic_line(self, edge, thick)
        self.round_rect(0, 0, width, height, self.px(8), fill=fill, outline=edge, width=thick, tags="ring" if self._focused else "", relief="sunken")
        inset = self.px(4)
        for part, left in (("minus", 0), ("plus", width - height)):
            if self.classic:
                gap = press.classic_inset(self) + (round(thick) if edge else 0)
                press.classic_button(self, left + gap, gap, left + height - gap, height - gap, palette, held=self.held == part and self.hot == part and self.can(part),
                                     corners="none")
            elif self.hot == part and self.can(part):
                colour = palette["border"] if self.held == part else palette["surface_alt"]
                self.round_rect(left + inset, inset, left + height - inset, height - inset, self.px(5), fill=colour)
            self.picture(part, left + height / 2, height / 2, self.px(14), palette["text"] if self.can(part) else palette["text_disabled"])
        font = self.font()
        shown = ctl.fit_text(font, str(self._value), width - 2 * height)
        self.create_text(width / 2, height / 2, text=shown, font=font, fill=self.ink(palette))


__all__ = ["NumberStepper", "Slider"]
