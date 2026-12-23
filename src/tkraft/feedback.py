"""ProgressBar, ProgressRing, Alert, Chip, Skeleton and Sparkline. Standard library only.

    bar = ProgressBar(parent, value=30, show_text=True); bar.value = 80        # glides to 80
    ProgressBar(parent, indeterminate=True)                                    # how long is not known
    ProgressRing(parent, value=72, kind="success", size=64)
    Alert(parent, "Saved", "All changes are on disk.", kind="success", closable=True)
    Alert(parent, "No connection", kind="danger", action="Retry").on_action = connect
    Chip(parent, "design", closable=True).on_close = remove_tag
    Chip(parent, "Only mine", selectable=True).on_change = refilter            # value is a bool
    Skeleton(parent, "line", lines=3)                                          # stands in for text that is loading
    Sparkline(parent, [3, 5, 4, 8, 7, 11], kind="area", colour="success")

Kinds are the status colours of the theme: ``accent`` (``info`` for an alert), ``success``, ``warning`` and
``danger``. Movement stops while a widget is hidden.

``Alert.close()`` and ``Chip.close()``, which the cross calls, run ``on_close()`` and destroy the widget. A chip that
can be chosen or closed takes the focus: Space chooses it, Delete closes it.
"""

from __future__ import annotations

import math
import time
import tkinter as tk
from collections.abc import Callable, Sequence
from typing import Any

from . import ctl as ctl
from . import look as look
from . import paint as paint
from .press import Button, Drawn, IconButton, Option, Pressable, Ticker, flag, icon_name, one_of, words

STATUS = ("accent", "success", "warning", "danger")
ALERTS = ("info", "success", "warning", "danger")
CHIPS = ("default", *STATUS)
SHAPES = ("line", "circle", "box")
GRAPHS = ("line", "area", "bar")
FRAME_MS = 20
GLIDE_S = 0.28
SHIMMER_MS = 50
SHIMMER_S = 1.8  # one pass of the light and the pause after it
CLASSIC_BAR = 14  # the least thickness of a progress bar with an edge of two tones, in design pixels


def pill(control: ctl.Control, left: float, top: float, right: float, bottom: float, colour: str) -> None:
    """A bar with round ends. Only the ends are pictures, so a changing length makes no new ones."""
    left, top, right, bottom = round(left), round(top), round(right), round(bottom)
    size = bottom - top
    right = max(right, left + size)
    control.round_rect(left, top, left + size, bottom, size / 2, fill=colour)
    if right - left > size:
        control.round_rect(right - size, top, right, bottom, size / 2, fill=colour)
        control.create_rectangle(left + size / 2, top, right - size / 2, bottom, fill=colour, width=0)


def series(values: Any, name: str = "values") -> tuple[float, ...]:
    if isinstance(values, str) or not hasattr(values, "__iter__"):
        raise ValueError(f"{name} must be a list of numbers, not {values!r}")
    return tuple(ctl.number(value, name) for value in values)


class _Progress(Drawn):
    """A value from 0 to ``maximum`` that is shown gliding to where it is set."""

    focusable = False
    kind = Option(one_of(*STATUS))
    show_text = Option(flag)
    indeterminate = Option(flag)

    def __init__(self, master: tk.Misc, value: Any, maximum: Any, kind: str, show_text: bool, indeterminate: bool, state: str, **options: Any) -> None:
        self.maximum = ctl.number(maximum, "maximum")
        if self.maximum <= 0:
            raise ValueError(f"maximum must be above 0, not {maximum!r}")
        self.kind, self.show_text, self.indeterminate = kind, show_text, indeterminate
        self._value = self._clamp(value)
        self._shown = self._from = self._value / self.maximum
        self._began = 0.0
        super().__init__(master, state=state, **options)
        self._ticker = Ticker(self, FRAME_MS, self._frame)
        if self.indeterminate:
            self._ticker.start()

    def _clamp(self, value: Any) -> float:
        return max(0.0, min(self.maximum, ctl.number(value, "value")))

    @property
    def value(self) -> float:
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        number = self._clamp(value)
        if number == self._value:
            return
        self._value = number
        self._from, self._began = self._shown, time.monotonic()
        if self.winfo_viewable():
            self._ticker.start()
        else:
            self._shown = number / self.maximum
        self.invalidate()
        self._changed()

    @property
    def shown(self) -> float:
        """The part that is drawn, from 0.0 to 1.0; behind the value while it glides."""
        return self._shown

    def _frame(self) -> bool:
        part = min(1.0, (time.monotonic() - self._began) / GLIDE_S)
        self._shown = self._from + (self._value / self.maximum - self._from) * (1 - (1 - part) ** 3)
        self.redraw()
        return part < 1 or (self.indeterminate and self.enabled)

    def _option_changed(self, name: str) -> None:
        super()._option_changed(name)
        if name == "indeterminate" and self.indeterminate:
            self._ticker.start()

    def _apply_enabled(self) -> None:
        if self.indeterminate and self.enabled:
            self._ticker.start()

    def percent(self) -> str:
        return f"{round(self._shown * 100)}%"

    def shades(self, palette: dict[str, str]) -> tuple[str, str]:
        """The colours of the track and of the part that is done."""
        track = look.blend(self, palette["surface_alt"], palette["border"], 0.45)
        return track, palette[self.kind] if self.enabled else palette["text_disabled"]


class ProgressBar(_Progress):
    """A bar ``height`` design pixels thick, with the percentage beside it when ``show_text`` is set."""

    PASS_S = 1.5

    def __init__(self, master: tk.Misc, value: Any = 0, maximum: Any = 100, kind: str = "accent", show_text: bool = False,
                 indeterminate: bool = False, height: int = 8, state: str = "normal", **options: Any) -> None:
        self.thickness = ctl.whole(height, "height", 2, 64)
        super().__init__(master, value, maximum, kind, show_text, indeterminate, state, **options)

    def natural(self, width: int) -> tuple[int, int]:
        text = self.font(0.9).metrics("linespace") if self.show_text else 0
        return self.px(240), max(self._thick(), text)

    def _thick(self) -> int:
        """How thick the bar is drawn. A classic one lies in a trough, whose edge needs room around the blocks."""
        return max(self.px(self.thickness), self.px(CLASSIC_BAR)) if self.classic else self.px(self.thickness)

    def _classic_bar(self, top: int, end: int, thick: int, left: float, right: float, fill: str, palette: dict[str, str]) -> None:
        """The bar of the old desktops between ``left`` and ``right``: a trough that lies in, filled with separate
        blocks in Windows 95 and with one bar on white in BeOS."""
        blocks = paint.shape_of(self).name == "win95"
        self.round_rect(0, top, end, top + thick, 0, fill=palette["window" if blocks else "surface"], relief="sunken")
        inset = len(paint.shape_of(self).sunken) * paint.unit_of(self) + (self.px(1) if blocks else 0)
        low, high, first, last = top + inset, top + thick - inset, inset, end - inset
        left, right = max(first, round(left)), min(last, round(right))
        if high <= low or right <= left:
            return
        if not blocks:
            self.create_rectangle(left, low, right, high, fill=fill, width=0, tags="done")
            return
        wide, gap = max(self.px(4), round((high - low) * 0.75)), self.px(2)
        x = first + (left - first) // (wide + gap) * (wide + gap)
        while x < right:
            self.create_rectangle(max(x, first), low, min(x + wide, last), high, fill=fill, width=0, tags="done")
            x += wide + gap

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        track, fill = self.shades(palette)
        thick = min(height, self._thick())
        top = math.ceil((height - thick) / 2)
        end = width
        if self.show_text and not self.indeterminate:
            font = self.font(0.9)
            end -= font.measure("100%") + self.px(10)
            self.create_text(width, height / 2, text=self.percent(), font=font, fill=self.ink(palette, "text_muted"), anchor="e")
        if end < thick:
            return
        if self.classic:
            done = (0.0, end * self._shown)
            if self.indeterminate:
                part = time.monotonic() / self.PASS_S % 1.0 if self.enabled else 0.0
                done = (end * 1.3 * part - end * 0.3, end * 1.3 * part) if self.enabled else (0.0, 0.0)
            self._classic_bar(top, end, thick, *done, look.style_colour(self, "bar", fill) if self.enabled else fill, palette)
            return
        pill(self, 0, top, end, top + thick, track)
        if self.indeterminate:
            if self.enabled:
                part = time.monotonic() / self.PASS_S % 1.0
                eased = part * part * (3 - 2 * part)
                long = end * 0.35
                left = -long + (end + long) * eased
                right = min(end, left + long)
                left = max(0.0, left)
                if right - left >= thick:
                    pill(self, left, top, right, top + thick, fill)
        elif self._shown > 0:
            pill(self, 0, top, end * self._shown, top + thick, fill)


class ProgressRing(_Progress):
    """A ring ``size`` design pixels across with the percentage in it. ``thickness`` 0 picks one that suits the size."""

    TURN_S = 1.1

    def __init__(self, master: tk.Misc, value: Any = 0, maximum: Any = 100, kind: str = "accent", show_text: bool = True,
                 indeterminate: bool = False, size: int = 64, thickness: int = 0, state: str = "normal", **options: Any) -> None:
        self.diameter = ctl.whole(size, "size", 12, 400)
        self.thickness = ctl.whole(thickness, "thickness", 0, self.diameter // 2)
        super().__init__(master, value, maximum, kind, show_text, indeterminate, state, **options)

    def natural(self, width: int) -> tuple[int, int]:
        return self.px(self.diameter), self.px(self.diameter)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        track, fill = self.shades(palette)
        size = min(width, height, self.px(400))  # a larger one would take too long to draw
        thick = self.px(self.thickness) if self.thickness else max(2, round(size / 10))
        if self.indeterminate:
            start, sweep = (round(time.monotonic() / self.TURN_S * 36) % 36 * 10 if self.enabled else 0), 90.0
        else:
            start, sweep = 0, 360 * self._shown
            if self._ticker.wanted and 6 < sweep < 354:  # few pictures on the way, the exact one at the end
                step = 6 if size <= self.px(120) else 20
                sweep = max(step, round(sweep / step) * step)
        self.stamp(paint.ring(self, size, thick, start, sweep, fill if sweep else "", track), width / 2, height / 2, "center")
        room = size - 2 * thick - self.px(4)
        if self.show_text and not self.indeterminate:
            font = self.font(max(0.7, size / self.px(64)), "bold")
            text = self.percent()
            if font.measure(text) <= room:
                self.create_text(width / 2, height / 2, text=text, font=font, fill=self.ink(palette))


class Alert(Drawn):
    """A tinted box with an icon, a title, a text that wraps, an ``action`` button and a cross. Set ``on_action`` and ``on_close``."""

    focusable = False
    title = Option(words)
    text = Option(words)
    kind = Option(one_of(*ALERTS))
    on_action: Callable[[], Any] | None = None
    on_close: Callable[[], Any] | None = None

    def __init__(self, master: tk.Misc, title: str = "", text: str = "", kind: str = "info", closable: bool = False, action: str = "",
                 state: str = "normal", **options: Any) -> None:
        self.title, self.text, self.kind = title, text, kind
        self.action_button: Button | None = None
        self.close_button: IconButton | None = None
        super().__init__(master, state=state, **options)
        if action:
            self.action_button = Button(self, str(action), self._act, size="sm", state=state)
        if closable:
            self.close_button = IconButton(self, "close", self.close, size="sm", state=state)
        self._fit()

    def _act(self) -> None:
        if self.on_action is not None:
            self.on_action()

    def close(self) -> None:
        """Run ``on_close()`` and destroy the alert."""
        if self.on_close is not None:
            self.on_close()
        if look.alive(self):
            self.destroy()

    def _children(self) -> list[Any]:
        return [child for child in (self.action_button, self.close_button) if child is not None]

    def _apply_enabled(self) -> None:
        for child in self._children():
            child.configure(state=self.state)

    def _layout(self, width: int) -> tuple[int, int, int, int]:
        """Where the text starts, how wide it may be, and the heights of the title and the text."""
        left = self.px(14) + self.px(18) + self.px(10)
        right = self.px(14)
        if self.close_button is not None:
            right = self.px(8) + int(self.close_button.cget("width")) + self.px(4)
        if self.action_button is not None:
            right += int(self.action_button.cget("width")) + self.px(12)
        room = max(self.px(40), width - left - right)
        title = self.text_height(self.title, self.font(1.0, "bold"), room) if self.title else 0
        text = self.text_height(self.text, self.font(), room) if self.text else 0
        return left, room, title, text

    def natural(self, width: int) -> tuple[int, int]:
        wide = self.px(420)
        _left, _room, title, text = self._layout(width or wide)
        gap = self.px(2) if title and text else 0
        return wide, max(self.px(44), title + gap + text + 2 * self.px(12))

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        colour = palette["accent" if self.kind == "info" else self.kind] if self.enabled else palette["text_disabled"]
        fill = look.blend(self, palette["surface"], colour, 0.13 if self.dark else 0.07)
        if self.classic:  # a raised grey panel; the kind shows in the colour of the mark
            fill = palette["window"]
        self.inside = fill
        self.round_rect(0, 0, width, height, self.px(8), fill=fill, outline="" if self.classic else look.blend(self, palette["surface"], colour, 0.32),
                        width=self.px(1), relief="raised")
        left, room, title, text = self._layout(width)
        gap = self.px(2) if title and text else 0
        top = round((height - title - gap - text) / 2)
        line = self.font(1.0, "bold" if title else "normal").metrics("linespace")
        self._mark(self.px(14) + self.px(9), top + line / 2, colour)
        if title:
            self.create_text(left, top, text=self.title, font=self.font(1.0, "bold"), fill=self.ink(palette), width=room, anchor="nw")
        if text:
            role = "text_muted" if title else "text"
            self.create_text(left, top + title + gap, text=self.text, font=self.font(), fill=self.ink(palette, role), width=room, anchor="nw")
        right = width - self.px(14)
        if self.close_button is not None:
            size = int(self.close_button.cget("height"))
            right = width - self.px(8)
            self.close_button.place(x=right, y=round(max(self.px(4), top + line / 2 - size / 2)), anchor="ne")
            right -= size + self.px(4)
        if self.action_button is not None:
            self.action_button.place(x=right, y=round((height - int(self.action_button.cget("height"))) / 2), anchor="ne")
        for child in self._children():
            child.invalidate()  # they stand on the new tint

    def _mark(self, cx: float, cy: float, colour: str) -> None:
        size = self.px(18)
        if self.kind != "success":
            self.picture({"info": "info", "warning": "warning", "danger": "error"}[self.kind], cx, cy, size, colour)
            return
        middle, radius, thick = size / 2, size * 0.375, size * 0.073  # as heavy as the icons
        circle = [(middle + radius * math.cos(math.radians(a)), middle + radius * math.sin(math.radians(a))) for a in range(0, 361, 12)]
        tick = [(size * 0.35, size * 0.52), (size * 0.46, size * 0.63), (size * 0.66, size * 0.4)]
        self.stamp(paint.strokes(self, size, size, [(circle, max(1.2, thick), colour), (tick, max(1.2, thick), colour)]), cx - middle, cy - middle)


class Chip(Pressable):
    """A small label. ``selectable`` makes it a filter with a bool ``value``, ``closable`` gives it a cross."""

    text = Option(words)
    icon = Option(icon_name)
    kind = Option(one_of(*CHIPS))
    on_close: Callable[[], Any] | None = None

    def __init__(self, master: tk.Misc, text: str = "", icon: str = "", kind: str = "default", closable: bool = False, selectable: bool = False,
                 state: str = "normal", **options: Any) -> None:
        self.text, self.icon, self.kind = text, icon, kind
        self.closable, self.selectable = bool(closable), bool(selectable)
        self.focusable = self.closable or self.selectable
        self._chosen = False
        super().__init__(master, state=state, **options)
        if self.selectable:
            self.listen("<space>", lambda _event: self._key_press())
        if self.closable:
            for key in ("<Delete>", "<BackSpace>"):
                self.listen(key, lambda _event: self._key_press("close"))

    @property
    def value(self) -> bool:
        return self._chosen

    @value.setter
    def value(self, chosen: Any) -> None:
        if not self.selectable:
            raise ValueError("value belongs to a Chip made with selectable=True")
        chosen = ctl.truthy(chosen)
        if chosen != self._chosen:
            self._chosen = chosen
            self.invalidate()
            self._changed()

    def close(self) -> None:
        """Run ``on_close()`` and destroy the chip."""
        if self.on_close is not None:
            self.on_close()
        if look.alive(self):
            self.destroy()

    def part_at(self, x: int, y: int) -> str:
        if not super().part_at(x, y):
            return ""
        if self.closable and x >= self.winfo_width() - self.px(24):
            return "close"
        return "main" if self.selectable else ""

    def press(self, part: str) -> None:
        if part == "close":
            self.close()
        else:
            self.value = not self._chosen

    def natural(self, width: int) -> tuple[int, int]:
        font = self.font(0.9)
        wide = self.px(10) * 2 + (font.measure(self.text) if self.text else 0)
        if self.icon:
            wide += self.px(14) + (self.px(6) if self.text else 0)
        if self.closable:
            wide += self.px(16)
        return wide, max(self.px(26), font.metrics("linespace") + self.px(6))

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        p, colour = palette, "accent" if self._chosen else self.kind
        if not self.enabled:
            fill, edge, ink = p["surface_alt"], "", p["text_disabled"]
        elif colour == "default":
            fill, edge, ink = (p["surface"], p["border"], p["text"]) if self.selectable else (p["surface_alt"], "", p["text"])
            if self.hot == "main":
                fill = p["surface_alt"] if self.held else p["hover"]
        else:
            strength = 0.22 if self.dark else 0.11
            fill = look.blend(self, p["surface"], p[colour], strength + (0.08 if self.hot == "main" else 0))
            edge, ink = look.blend(self, p["surface"], p[colour], 0.55) if self._chosen else "", p[colour]
        ring, relief = self.ringed, ""
        if self.classic:  # a small grey button: it lies in while chosen, the kind shows in its text
            down = self.held == "main" and self.hot == "main"
            fill, edge, relief = p["surface_alt" if self._chosen else "window"], "", "pressed" if down else "sunken" if self._chosen else "raised"
            ink = p["text" if self.enabled else "text_disabled"]
        self.round_rect(0, 0, width, height, self.px(6), fill=fill, outline=p["text" if self.classic else "accent"] if ring else edge,
                        width=self.px(2 if ring else 1), tags="ring" if ring else "", relief=relief)
        mark = ink
        if self.classic and self.enabled and self.kind != "default":  # the text stays black on the grey; a stripe and the icon have the colour
            mark, inset = p[self.kind], self.px(2 if ring else 0) + len(paint.shape_of(self).raised) * paint.unit_of(self) + self.px(1)
            self.create_rectangle(inset, inset, inset + self.px(3), height - inset, fill=mark, width=0, tags="kind")
        left = self.px(10)
        if self.icon:
            size = self.px(14)
            self.picture(self.icon, left + size / 2, height / 2, size, mark)
            left += size + self.px(6)
        right = width - (self.px(26) if self.closable else self.px(8))
        font = self.font(0.9)
        self.create_text(left, height / 2, text=ctl.fit_text(font, self.text, right - left), font=font, fill=ink, anchor="w")
        if self.closable:
            cx = width - self.px(14)
            if self.hot == "close":
                half = self.px(9)
                if self.classic:
                    self.round_rect(cx - half, height / 2 - half, cx + half, height / 2 + half, 0, fill=p["window"], relief="pressed" if self.held else "raised")
                else:
                    self.round_rect(cx - half, height / 2 - half, cx + half, height / 2 + half, self.px(4), fill=look.blend(self, fill, ink, 0.28 if self.held else 0.16))
            self.picture("close", cx, height / 2, self.px(12), ink if self.hot == "close" else look.blend(self, ink, fill, 0.3))


class Skeleton(Drawn):
    """Grey shapes in place of content that is loading, with a light that passes over them."""

    focusable = False
    STRIPS = 14

    def __init__(self, master: tk.Misc, shape: str = "line", lines: int = 1, state: str = "normal", **options: Any) -> None:
        self.shape = one_of(*SHAPES)(shape, "shape")
        self.lines = ctl.whole(lines, "lines", 1, 50)
        self._parts: list[tuple[int, int, int, int, float]] = []
        self._strips: list[int] = []
        super().__init__(master, state=state, **options)
        self._ticker = Ticker(self, SHIMMER_MS, self._shimmer)
        self._ticker.start()

    def natural(self, width: int) -> tuple[int, int]:
        if self.shape == "circle":
            return self.px(40), self.px(40)
        return self.px(240), self.px(120) if self.shape == "box" else self.lines * self.px(12) + (self.lines - 1) * self.px(10)

    def _apply_enabled(self) -> None:
        if self.enabled:
            self._ticker.start()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self.shape == "circle":
            size = min(width, height)
            left, top = (width - size) // 2, (height - size) // 2
            self._parts = [(left, top, left + size, top + size, size / 2)]
        elif self.shape == "box":
            self._parts = [(0, 0, width, height, self.px(8))]
        else:
            high, step = self.px(12), self.px(22)
            self._parts = [(0, row * step, round(width * 0.62) if row and row == self.lines - 1 else width, row * step + high, self.px(4))
                           for row in range(self.lines)]
        corner = paint.shape_of(self).corner
        if corner is not None and self.shape != "circle":  # the light follows the corners that the style cuts back
            self._parts = [(*part[:4], min(part[4], corner * paint.unit_of(self))) for part in self._parts]
        base = look.blend(self, palette["surface_alt"], palette["border"], 0.35)
        for part in self._parts:
            self.round_rect(*part, fill=base)
        light = look.blend(self, base, palette["surface"] if not self.dark else palette["text_muted"], 0.4 if not self.dark else 0.16)
        shades = [look.blend(self, base, light, math.sin(math.pi * (index + 0.5) / self.STRIPS)) for index in range(self.STRIPS)]
        self._strips = [self.create_polygon(-9, -9, -9, -9, -9, -9, width=0, fill=shade) for _part in self._parts for shade in shades]
        self._place_light()

    def _shimmer(self) -> bool:
        self._place_light()
        return self.enabled

    def _place_light(self) -> None:
        """Move the strips of light; each is cut to the outline of its shape."""
        width = self.winfo_width()
        wide = max(2, min(self.px(10), width // 20 + 2))
        band = wide * self.STRIPS
        begin = -band + (width + band) * (time.monotonic() / SHIMMER_S % 1.0) * 1.3 if self.enabled else -band
        items = iter(self._strips)
        for left, top, right, bottom, radius in self._parts:
            for index in range(self.STRIPS):
                x0 = max(left + 1, round(begin) + index * wide)
                x1 = min(right - 1, round(begin) + (index + 1) * wide)
                if x1 <= x0:
                    self.coords(next(items), -9, -9, -9, -9, -9, -9)
                    continue
                round_part = x0 < left + radius or x1 > right - radius
                edge = []
                for x in range(x0, x1 + 1) if round_part else (x0, x1):
                    deep = min(radius, max(left + radius - x, x - right + radius, 0.0))  # how far into a round corner
                    edge.append((x, math.ceil(radius - math.sqrt(radius * radius - deep * deep) + (0.5 if deep else 0))))
                outline = [(x, top + cut) for x, cut in edge] + [(x, bottom - cut) for x, cut in reversed(edge)]
                self.coords(next(items), *(number for point in outline for number in point))


class Sparkline(Drawn):
    """A small chart without axes: a ``line``, an ``area`` or ``bar`` columns. ``colour`` is a colour of the theme or of Tk."""

    focusable = False
    values = Option(series)  # type: ignore[arg-type]
    kind = Option(one_of(*GRAPHS))

    def __init__(self, master: tk.Misc, values: Sequence[float] = (), kind: str = "line", colour: str = "accent", state: str = "normal", **options: Any) -> None:
        self.values, self.kind = values, kind
        self.colour = str(colour)
        try:
            master.winfo_rgb(look.colours(master).get(self.colour, self.colour))
        except tk.TclError:
            raise ValueError(f"colour must be a colour of the theme or one Tk knows, not {colour!r}") from None
        super().__init__(master, state=state, **options)

    def natural(self, width: int) -> tuple[int, int]:
        return self.px(120), self.px(32)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        colour = palette.get(self.colour, self.colour) if self.enabled else palette["text_disabled"]
        draw_series(self, self.values, self.kind, 0, 0, width, height, colour)


def condense(values: Sequence[float], count: int) -> list[float]:
    """At most ``count`` values: of each run the one farthest from the run's mean, so that peaks stay."""
    if len(values) <= count:
        return list(values)
    kept = []
    for index in range(count):
        run = values[index * len(values) // count:(index + 1) * len(values) // count]
        mean = math.fsum(value / len(run) for value in run)
        kept.append(max(run, key=lambda value: abs(value - mean)))
    return kept


def draw_series(control: ctl.Control, values: Sequence[float], kind: str, left: int, top: int, width: int, height: int, colour: str) -> None:
    """A small chart in the given box of ``control``."""
    if not values or width < 8 or height < 8:
        return
    thick, dot = max(1.5, control.px(7) / 4), control.px(3)
    if kind == "bar":
        gap = control.px(2)
        values = condense(values, max(1, width // (gap + 2)))
        low, high = min(0.0, *values), max(0.0, *values)
        half = high / 2 - low / 2 or 1.0  # half the span: that of two huge numbers can be infinite
        step = min(float(control.px(14)), (width + gap) / len(values))
        zero = round(top + height * (high / 2 / half))
        for index, value in enumerate(values):
            x0, x1 = round(left + index * step), round(left + (index + 1) * step) - gap
            y = round(top + height * ((high / 2 - value / 2) / half))
            first, last = (min(y, zero - 1), zero) if value >= 0 else (zero, max(y, zero + 1))
            radius = min(control.px(2), (x1 - x0) / 2, last - first)
            control.round_rect(x0, first, max(x1, x0 + 1), last, radius, fill=colour, corners="top" if value >= 0 else "bottom")
        return
    values = condense(values, max(2, width // 2))
    low, high = min(values), max(values)
    half = high / 2 - low / 2
    inner_w, inner_h = width - 2 * dot - 2, height - 2 * dot - 2
    points = [(round(dot + 1 + (inner_w * index / (len(values) - 1) if len(values) > 1 else inner_w), 1),
               round(dot + 1 + inner_h * (1 - ((value / 2 - low / 2) / half if half else 0.5)), 1)) for index, value in enumerate(values)]
    if kind == "area" and len(points) > 1:
        shape = [*points, (points[-1][0], height), (points[0][0], height)]
        if control.classic:  # a plain grey under the line: the old desktops had no see-through colours
            control.stamp(paint.polygon(control, width, height, shape, fill=look.colours(control, control._override)["surface_alt"]), left, top)
        else:
            control.stamp(paint.polygon(control, width, height, shape, fill=colour, opacity=0.16), left, top)
    if len(points) > 1:
        control.stamp(paint.strokes(control, width, height, [(points, thick, colour)]), left, top)
    control.disc(left + points[-1][0], top + points[-1][1], dot, fill=colour)


__all__ = ["Alert", "Chip", "ProgressBar", "ProgressRing", "Skeleton", "Sparkline"]
