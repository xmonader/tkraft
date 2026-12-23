"""Checkbox and Radio with an optional second line of explanation. Standard library only.

    agree = Checkbox(parent, "Send me updates", checked=True, description="At most one message a week.")
    agree.on_change = print                                   # True or False
    every = Checkbox(parent, "Select all", tristate=True); every.value = None     # some of them: a dash

    plan = tk.StringVar(value="free")                         # radios that share a variable are a group
    Radio(parent, "Free", "free", plan)
    Radio(parent, "Team", "team", plan, description="Up to 20 people.")

``variable`` is kept in step in both directions. A mixed check box writes -1 to an ``IntVar`` and "mixed" to a
``StringVar``; a ``BooleanVar`` has no third value, so it is refused. The user never makes a box mixed: a
click on the dash checks it.

``Radio.option`` is what the radio stands for and ``Radio.value`` whether it is chosen. Tab stops once in a group
(radios of one parent with the same variable); the arrow keys choose the next one.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any

from . import ctl as ctl
from . import look as look
from . import paint as paint
from .press import Option, Pressable, words

BOX = 18


class _Marked(Pressable):
    """A mark with a caption and a muted line under it."""

    text = Option(words)
    description = Option(words)
    MAX_WIDTH = 420  # what a long description asks for before it wraps

    def _left(self) -> int:
        return self.px(3) + self.px(BOX) + self.px(10)

    def natural(self, width: int) -> tuple[int, int]:
        font, small, left = self.font(), self.font(0.9), self._left()
        margin = self.px(3)
        text = font.measure(self.text) if self.text else 0
        first = max(font.metrics("linespace"), self.px(BOX)) + 2 * margin
        if not self.description:
            return left + text + margin if self.text else self.px(BOX) + 2 * margin, max(first, self.px(28))
        wide = left + max(text, min(small.measure(self.description) + 2, self.px(self.MAX_WIDTH))) + margin
        return wide, first + self.text_height(self.description, small, (width or wide) - left - margin)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        font, margin, left, size = self.font(), self.px(3), self._left(), self.px(BOX)
        if self.description:
            line = max(font.metrics("linespace"), size)
            middle = margin + line / 2
            self.create_text(left, margin + line, text=self.description, font=self.font(0.9), fill=self.ink(palette, "text_muted"),
                             anchor="nw", width=max(1, width - left - margin))
        else:
            middle = height / 2
        if self.text:
            self.create_text(left, middle, text=ctl.fit_text(font, self.text, width - left), font=font, fill=self.ink(palette), anchor="w")
        top = round(middle - size / 2)
        self.draw_mark(margin, top, size, palette)

    def draw_mark(self, left: int, top: int, size: int, palette: dict[str, str]) -> None:
        raise NotImplementedError

    def box(self, left: int, top: int, size: int, radius: float, on: bool, palette: dict[str, str]) -> str:
        """Draw the box or circle and its ring; returns the colour of the mark in it."""
        p = palette
        edge = look.blend(self, p["border"], p["text_muted"], 0.45)
        if self.classic:  # a white box that lies in with a dark mark; grey while it is held and when it is disabled
            if self.ringed:
                grow = self.px(3)
                self.ring(left - grow, top - grow, left + size + grow, top + size + grow, p, radius + grow)
            self.round_rect(left, top, left + size, top + size, radius, fill=p["surface_alt"] if not self.enabled else p["window"] if self.held else p["surface"], relief="sunken")
            return (look.style_colour(self, "mark", p["text"]) if self.enabled else p["text_disabled"]) if on else ""
        if not self.enabled:
            fill, edge, ink = (p["text_disabled"], p["text_disabled"], p["surface"]) if on else (p["surface_alt"], p["border"], "")
        elif on:
            fill = p["accent_hover"] if self.hot else p["accent"]
            edge, ink = fill, p["accent_text"]
        else:
            fill, ink = p["surface_alt"] if self.held else p["hover"] if self.hot else p["surface"], ""
            edge = p["accent"] if self.hot or self.ringed else edge
        if self.ringed:
            grow = self.px(3)
            self.ring(left - grow, top - grow, left + size + grow, top + size + grow, p, radius + grow)
        self.round_rect(left, top, left + size, top + size, radius, fill=fill, outline=edge, width=max(1.0, self.px(14) / 10))
        return ink


class Checkbox(_Marked):
    """A check box. ``value`` is True, False or, with ``tristate``, None for mixed."""

    def __init__(self, master: tk.Misc, text: str = "", checked: bool | None = False, variable: tk.Variable | None = None, tristate: bool = False,
                 description: str = "", state: str = "normal", **options: Any) -> None:
        self.text, self.description, self.tristate = text, description, bool(tristate)
        if variable is not None and not isinstance(variable, tk.Variable):
            raise ValueError(f"variable must be a tkinter variable, not {variable!r}")
        if self.tristate and isinstance(variable, tk.BooleanVar):
            raise ValueError("variable must be an IntVar or a StringVar when tristate is set: a BooleanVar has no third value")
        self._value = self._clean(checked)
        self._variable = variable
        super().__init__(master, state=state, **options)
        self.listen("<space>", lambda _event: self._key_press())
        if variable is not None:
            self._value = self._read(self._value)
            look.trace(self, variable, self._from_variable)

    @property
    def variable(self) -> tk.Variable | None:
        return self._variable

    @property
    def value(self) -> bool | None:
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        self._set(self._clean(value))

    checked = value

    def toggle(self) -> None:
        """What a click does."""
        if self.enabled:
            self._set(self._value is not True)

    def press(self, part: str) -> None:
        self.toggle()

    def _clean(self, value: Any) -> bool | None:
        return None if value is None and self.tristate else ctl.truthy(value)

    def _set(self, value: bool | None) -> None:
        if value is self._value:
            return
        self._value = value
        if self._variable is not None:
            number = -1 if value is None else int(value)
            is_number = isinstance(self._variable, (tk.BooleanVar, tk.IntVar, tk.DoubleVar))
            self._variable.set(number if is_number else "mixed" if value is None else str(number))
        self.invalidate()
        self._changed()

    def _read(self, fallback: bool | None) -> bool | None:
        try:
            held = self._variable.get()  # type: ignore[union-attr]
        except tk.TclError:  # text in an IntVar
            return fallback
        return None if self.tristate and held in (-1, "-1", "mixed") else ctl.truthy(held)

    def _from_variable(self) -> None:
        value = self._read(self._value)
        if value is not self._value:
            self._value = value
            self.invalidate()
            self._changed()

    def draw_mark(self, left: int, top: int, size: int, palette: dict[str, str]) -> None:
        ink = self.box(left, top, size, size * 0.28, self._value is not False, palette)
        if not ink:
            return
        shape = [(0.28, 0.5), (0.72, 0.5)] if self._value is None else [(0.27, 0.52), (0.43, 0.68), (0.74, 0.35)]
        lines, thick = [shape], max(1.6, size * 0.11)
        if self._value is not None and paint.shape_of(self).cross:  # Haiku marks a chosen box with a cross
            lines, thick = [[(0.3, 0.3), (0.7, 0.7)], [(0.3, 0.7), (0.7, 0.3)]], max(2.0, size / 5)
        self.stamp(paint.strokes(self, size, size, [([(x * size, y * size) for x, y in line], thick, ink) for line in lines]), left, top)


class Radio(_Marked):
    """One choice of the group that shares ``variable``; choosing it writes ``option`` to the variable."""

    def __init__(self, master: tk.Misc, text: str, option: Any, variable: tk.Variable, description: str = "", state: str = "normal", **options: Any) -> None:
        if not isinstance(variable, tk.Variable):
            raise ValueError(f"variable must be a tkinter variable, which makes the group, not {variable!r}")
        self.text, self.description = text, description
        self._choice, self._variable = option, variable
        self._chosen = self._matches()
        super().__init__(master, state=state, **options)
        self.listen("<space>", lambda _event: self._key_press())
        for keys, way in ((("<Up>", "<Left>"), -1), (("<Down>", "<Right>"), 1)):
            for key in keys:
                self.listen(key, lambda _event, way=way: self._go(way))
        look.trace(self, variable, self._from_variable)

    @property
    def option(self) -> Any:
        return self._choice

    @property
    def variable(self) -> tk.Variable:
        return self._variable

    @property
    def value(self) -> bool:
        return self._chosen

    @value.setter
    def value(self, chosen: Any) -> None:
        """True chooses it. False does nothing: a radio is cleared by choosing another one."""
        if ctl.truthy(chosen) and not self._chosen:
            self._variable.set(self._choice)

    def choose(self) -> None:
        """What a click does."""
        if self.enabled:
            self.value = True

    def press(self, part: str) -> None:
        self.choose()

    def _matches(self) -> bool:
        try:
            held = self._variable.get()
        except tk.TclError:  # text in an IntVar: nothing is chosen
            return False
        return bool(held == self._choice or str(held) == str(self._choice))

    def _group(self) -> list[Radio]:
        """The enabled radios of the same parent and variable, in the order they were made."""
        return [child for child in self.master.winfo_children()
                if isinstance(child, Radio) and str(child._variable) == str(self._variable) and child.enabled]

    def _go(self, way: int) -> str:
        if self.enabled:
            group = self._group()
            other = group[(group.index(self) + way) % len(group)]
            other.focus_set()
            other.choose()
        return "break"

    def _from_variable(self) -> None:
        chosen = self._matches()
        changed, self._chosen = chosen != self._chosen, chosen
        self.invalidate()  # also when it stays off: the stop of the Tab key may move
        if changed:
            self._changed()

    def _apply_enabled(self) -> None:
        super()._apply_enabled()
        for child in self.master.winfo_children():
            if isinstance(child, Radio):
                child.invalidate()

    def redraw(self) -> None:
        super().redraw()
        try:
            group = self._group()
            stop = next((radio for radio in group if radio._matches()), group[0] if group else None)
            tk.Canvas.configure(self, takefocus=1 if stop is self else 0)
        except tk.TclError:
            pass  # destroyed while it waited

    def draw_mark(self, left: int, top: int, size: int, palette: dict[str, str]) -> None:
        ink = self.box(left, top, size, size / 2, self._chosen, palette)
        if ink:
            dot = max(4, round(size * 0.4))
            dot += (size - dot) % 2  # the same number of pixels on every side
            inset = (size - dot) // 2
            self.stamp(paint.disc(self, dot, fill=ink), left + inset, top + inset)


__all__ = ["Checkbox", "Radio"]
