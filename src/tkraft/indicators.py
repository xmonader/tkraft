"""RadialGauge, Led, SevenSegment, Avatar, Badge and BusySpinner. Standard library only.

    RadialGauge(parent, value=42, label="CPU", unit="%", warn_at=70, danger_at=90)
    Led(parent, on=True, colour="success", text="Connected")
    SevenSegment(parent, value="12.5", digits=5)
    Avatar(parent, person="Ada Lovelace")          # initials on a coloured circle; picture="photo.png" shows a picture
    Badge(parent, count=3)                         # a small pill; badge.attach(button) pins it to a corner
    BusySpinner(parent)                            # turns while ``active``

These only show something, so they take no keyboard focus. They follow the theme (and its light and
dark appearance) and can be ``state="disabled"``. ``RadialGauge`` keeps the arc, the thresholds and the
``set``/``get`` methods of the Gauge in ``examples/custom_widgets`` (a plugin that stays as it is so projects
that use it generate the same code) and adds the theme, a value text and a disabled look.
"""

from __future__ import annotations

import math
import os
import tkinter as tk
from typing import Any

from . import ctl as ctl
from . import look as look

LIGHT_STATUS = {"success": "#1b7f3b", "warning": "#a15c00", "danger": "#c62828"}
DARK_STATUS = {"success": "#4cc57a", "warning": "#f0b429", "danger": "#ff6b6b"}
LED_COLOURS = ("success", "warning", "danger", "accent")
SEGMENTS = {
    "0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg", "5": "acdfg", "6": "acdefg", "7": "abc",
    "8": "abcdefg", "9": "abcdfg", "-": "g", "_": "d", " ": "", "A": "abcefg", "B": "cdefg", "C": "adef", "D": "bcdeg",
    "E": "adefg", "F": "aefg", "H": "bcefg", "L": "def", "P": "abefg", "U": "bcdef", "O": "abcdef",
}
AVATAR_COLOURS = ("#2563eb", "#7c3aed", "#c2410c", "#0f766e", "#be185d", "#4d7c0f")


def _dark(widget: tk.Misc, palette: dict[str, str]) -> bool:
    red, green, blue = (part >> 8 for part in widget.winfo_rgb(palette["window"]))
    return (0.299 * red + 0.587 * green + 0.114 * blue) < 128


def status_colour(widget: tk.Misc, palette: dict[str, str], name: str) -> str:
    """The colour called ``name`` (success, warning, danger or any palette token): the theme's own, else a default
    that reads on both the light and the dark window colour."""
    theme = look.theme_of(widget)
    if theme is not None:
        found = theme.palette().get(name)
        if found:
            return str(found)
    if name in LIGHT_STATUS:
        return (DARK_STATUS if _dark(widget, palette) else LIGHT_STATUS)[name]
    return palette.get(name, name)


class RadialGauge(ctl.Control):
    """A half-circle dial. The arc turns amber at ``warn_at`` and red at ``danger_at``. ``value`` is clamped to the range."""

    default_size = (160, 110)
    focusable = False

    def __init__(self, master: tk.Misc, value: Any = 0, minimum: Any = 0, maximum: Any = 100, label: str = "", unit: str = "",
                 warn_at: Any = 70, danger_at: Any = 90, state: str = "normal", **options: Any) -> None:
        self.minimum, self.maximum = ctl.number(minimum, "minimum"), ctl.number(maximum, "maximum")
        if self.maximum <= self.minimum:
            raise ValueError(f"maximum ({maximum}) must be greater than minimum ({minimum})")
        self.warn_at, self.danger_at = ctl.number(warn_at, "warn_at"), ctl.number(danger_at, "danger_at")
        if self.warn_at > self.danger_at:
            raise ValueError(f"warn_at ({warn_at}) cannot be above danger_at ({danger_at})")
        self.label, self.unit = str(label), str(unit)
        self._value = self._clamp(ctl.number(value, "value"))
        super().__init__(master, state=state, **options)

    def _clamp(self, value: float) -> float:
        return max(self.minimum, min(self.maximum, value))

    @property
    def value(self) -> float:
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        number = self._clamp(ctl.number(value, "value"))
        if number != self._value:
            self._value = number
            self.invalidate()
            self._changed()

    def get(self) -> float:
        return self._value

    def set(self, value: Any) -> None:
        self.value = value

    def level(self) -> str:
        """``ok``, ``warn`` or ``danger`` for the current value."""
        return "danger" if self._value >= self.danger_at else "warn" if self._value >= self.warn_at else "ok"

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        thick = max(self.px(8), min(width, height) // 9)
        font = self.font(1.0, "bold")
        small = self.font(0.85)
        text_h = font.metrics("linespace") + (small.metrics("linespace") if self.label else 0)
        radius = min(width / 2 - thick, height - thick - text_h - self.px(4))
        if radius < 8:
            return
        cx, cy = width / 2, radius + thick / 2 + self.px(3)
        box = (cx - radius, cy - radius, cx + radius, cy + radius)
        name = {"ok": "success", "warn": "warning", "danger": "danger"}[self.level()]
        colour = status_colour(self, palette, name) if self.enabled else palette["text_disabled"]
        self.create_arc(*box, start=180, extent=-180, style="arc", width=thick, outline=palette["surface_alt"])
        fraction = (self._value - self.minimum) / (self.maximum - self.minimum)
        if fraction > 0:
            self.create_arc(*box, start=180, extent=-180 * fraction, style="arc", width=thick, outline=colour)
        shown = f"{self._value:g}{self.unit}"
        self.create_text(cx, cy - self.px(2), text=ctl.fit_text(font, shown, int(radius * 1.6)), font=font, fill=self.ink(palette), anchor="s")
        if self.label:
            self.create_text(cx, cy + self.px(1), text=ctl.fit_text(small, self.label, width - 2 * self.px(4)), font=small,
                             fill=palette["text_muted"] if self.enabled else palette["text_disabled"], anchor="n")


class Led(ctl.Control):
    """A round indicator light with an optional caption. ``value`` is on or off."""

    default_size = (120, 24)
    focusable = False

    def __init__(self, master: tk.Misc, on: bool = False, colour: str = "success", text: str = "", state: str = "normal", **options: Any) -> None:
        if colour not in LED_COLOURS:
            raise ValueError(f"colour must be one of {', '.join(LED_COLOURS)}, not {colour!r}")
        self.colour, self.text = colour, str(text)
        self._on = bool(on)
        super().__init__(master, state=state, **options)

    @property
    def value(self) -> bool:
        return self._on

    @value.setter
    def value(self, on: Any) -> None:
        on = ctl.truthy(on)
        if on != self._on:
            self._on = on
            self.invalidate()
            self._changed()

    @property
    def on(self) -> bool:
        return self._on

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        size = min(height - 2 * self.px(3), self.px(16))
        cx, cy = self.px(3) + size / 2, height / 2
        lit = status_colour(self, palette, self.colour)
        if self._on and self.enabled:
            glow = look.blend(self, palette["window"], lit, 0.3)
            self.create_oval(cx - size / 2 - self.px(3), cy - size / 2 - self.px(3), cx + size / 2 + self.px(3), cy + size / 2 + self.px(3), fill=glow, outline="")
            fill, edge = lit, look.blend(self, lit, palette["text"], 0.25)
        else:
            fill = look.blend(self, palette["surface_alt"], lit, 0.12 if self.enabled else 0.0)
            edge = palette["border"]
        self.create_oval(cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2, fill=fill, outline=edge, width=self.px(1))
        if self._on and self.enabled:
            self.create_oval(cx - size / 4, cy - size / 3, cx - size / 12, cy - size / 8, fill=look.blend(self, lit, "#ffffff", 0.6), outline="")
        if self.text:
            font = self.font()
            left = cx + size / 2 + self.px(8)
            self.create_text(left, cy, text=ctl.fit_text(font, self.text, int(width - left - self.px(2))), anchor="w", font=font, fill=self.ink(palette))


class SevenSegment(ctl.Control):
    """A seven-segment display of ``digits`` cells. ``value`` is text or a number made of 0 to 9, a minus,
    a space, the letters A B C D E F H L O P U and decimal points; it is right aligned."""

    default_size = (140, 48)
    focusable = False

    def __init__(self, master: tk.Misc, value: Any = "0", digits: int = 4, colour: str = "accent", state: str = "normal", **options: Any) -> None:
        self.digits = ctl.whole(digits, "digits", 1, 16)
        if colour not in LED_COLOURS:
            raise ValueError(f"colour must be one of {', '.join(LED_COLOURS)}, not {colour!r}")
        self.colour = colour
        self._value = self._parse(value)
        super().__init__(master, state=state, **options)

    def _parse(self, value: Any) -> str:
        text = str(value).upper()
        cells = [char for char in text if char != "."]
        bad = next((char for char in cells if char not in SEGMENTS), None)
        if bad is not None:
            raise ValueError(f"a seven-segment display cannot show {bad!r}")
        if text.startswith(".") or ".." in text:
            raise ValueError(f"a decimal point must follow a digit: {value!r}")
        if len(cells) > self.digits:
            raise ValueError(f"{value!r} needs {len(cells)} digits and the display has {self.digits}")
        return text

    @property
    def value(self) -> str:
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        text = self._parse(value)
        if text != self._value:
            self._value = text
            self.invalidate()
            self._changed()

    def _cells(self) -> list[tuple[str, bool]]:
        cells: list[list[Any]] = []
        for char in self._value:
            if char == "." and cells:
                cells[-1][1] = True
            else:
                cells.append([char, False])
        padded = [[" ", False]] * (self.digits - len(cells)) + cells
        return [(char, dot) for char, dot in padded]

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        pad = self.px(4)
        self.create_rectangle(0, 0, width, height, fill=palette["surface_alt"] if self.enabled else palette["window"], outline=palette["border"])
        cell_w = (width - 2 * pad) / self.digits
        cell_h = height - 2 * pad
        digit_w = min(cell_w * 0.78, cell_h * 0.6)
        thick = max(2.0, digit_w / 6)
        lit = status_colour(self, palette, self.colour) if self.enabled else palette["text_disabled"]
        ghost = look.blend(self, palette["surface_alt"] if self.enabled else palette["window"], palette["border"], 0.6)
        for index, (char, dot) in enumerate(self._cells()):
            x0 = pad + cell_w * index + (cell_w - digit_w) / 2
            y0 = pad
            on = SEGMENTS.get(char, "")
            half = cell_h / 2
            t = thick / 2
            shapes = {
                "a": [(x0 + t, y0 + t), (x0 + digit_w - t, y0 + t)],
                "b": [(x0 + digit_w - t, y0 + t), (x0 + digit_w - t, y0 + half)],
                "c": [(x0 + digit_w - t, y0 + half), (x0 + digit_w - t, y0 + cell_h - t)],
                "d": [(x0 + t, y0 + cell_h - t), (x0 + digit_w - t, y0 + cell_h - t)],
                "e": [(x0 + t, y0 + half), (x0 + t, y0 + cell_h - t)],
                "f": [(x0 + t, y0 + t), (x0 + t, y0 + half)],
                "g": [(x0 + t, y0 + half), (x0 + digit_w - t, y0 + half)],
            }
            for name, (start, end) in shapes.items():
                shortened = self._shorten(start, end, thick * 0.7)
                self.create_line(*shortened, width=thick, fill=lit if name in on else ghost, capstyle="round")
            self.create_oval(x0 + digit_w + thick * 0.4, y0 + cell_h - thick * 0.9, x0 + digit_w + thick * 0.4 + thick * 0.9,
                             y0 + cell_h, fill=lit if dot else ghost, outline="")

    @staticmethod
    def _shorten(start: tuple[float, float], end: tuple[float, float], by: float) -> tuple[float, float, float, float]:
        dx, dy = end[0] - start[0], end[1] - start[1]
        length = math.hypot(dx, dy) or 1.0
        ux, uy = dx / length * by, dy / length * by
        return start[0] + ux, start[1] + uy, end[0] - ux, end[1] - uy


def initials(name: str) -> str:
    """The first letters of the first and last word of ``name`` in capitals ("Ada Lovelace" is "AL"; "" is "?")."""
    words = [word for word in str(name).replace("_", " ").split() if word]
    if not words:
        return "?"
    letters = words[0][0] + (words[-1][0] if len(words) > 1 else "")
    return letters.upper()


class Avatar(ctl.Control):
    """A round picture of a person: the image file ``picture`` (below ``base_dir``) or, without one, the initials
    of ``person`` on a colour taken from the name. ``colour`` overrides the colour."""

    default_size = (48, 48)
    focusable = False

    def __init__(self, master: tk.Misc, person: str = "", picture: str = "", colour: str = "", base_dir: str = "", state: str = "normal", **options: Any) -> None:
        self.person, self.picture, self.colour, self.base_dir = str(person), str(picture), str(colour), str(base_dir)
        self.error = ""
        self._photo: tk.PhotoImage | None = None
        super().__init__(master, state=state, **options)

    def _background(self, palette: dict[str, str]) -> str:
        if self.colour:
            chosen = palette.get(self.colour, self.colour)
            try:
                self.winfo_rgb(chosen)
                return chosen
            except tk.TclError:
                pass  # not a colour Tk knows: use the one worked out from the name
        return AVATAR_COLOURS[sum(map(ord, self.person)) % len(AVATAR_COLOURS)]

    def _load(self, size: int) -> tk.PhotoImage | None:
        self.error = ""
        if not self.picture:
            return None
        from . import imaging as imaging
        path = self.picture if os.path.isabs(self.picture) else os.path.join(self.base_dir, self.picture)
        try:
            return imaging.open_picture(self, path).render("cover", size, size)
        except imaging.ImagingError as error:
            self.error = imaging.describe_failure(error)
            return None

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        size = min(width, height) - self.px(2)
        if size < 6:
            return
        left, top = (width - size) / 2, (height - size) / 2
        photo = self._load(size)
        if photo is not None:
            self._photo = photo
            self.create_image(left, top, image=photo, anchor="nw")
            back = self.backdrop()
            cx, cy = width / 2, height / 2
            ring = [(cx + size / 2 * math.cos(math.radians(a)), cy + size / 2 * math.sin(math.radians(a))) for a in range(0, 361, 6)]
            hole = [(left - 1, cy)] + [(x, y) for x, y in ring[30:]] + ring[:30] + [(left - 1, cy)]
            corners = [(left - 1, top - 1), (left + size + 1, top - 1), (left + size + 1, top + size + 1), (left - 1, top + size + 1), (left - 1, cy)]
            self.create_polygon([c for p in corners + hole + [(left - 1, top - 1)] for c in p], fill=back, outline=back)
            self.create_oval(left, top, left + size, top + size, outline=palette["border"], width=self.px(1))
            return
        fill = self._background(palette) if self.enabled else palette["surface_alt"]
        self.create_oval(left, top, left + size, top + size, fill=fill, outline="")
        font = self.font(max(0.6, size / (self.px(16) * 2.4)), "bold")
        text = initials(self.person)
        self.create_text(width / 2, height / 2, text=text, font=font, fill="#ffffff" if self.enabled else palette["text_disabled"])


class Badge(ctl.Control):
    """A small pill with a count, or a dot. ``count`` above ``max_count`` shows "99+"; ``text`` replaces the number.
    With ``hide_zero`` a count of 0 hides the badge. ``attach(widget)`` pins it to the top right corner of another
    control (or ``corner`` ``nw``, ``ne``, ``sw``, ``se``) and keeps it there."""

    default_size = (28, 20)
    focusable = False
    CORNERS = {"nw": (0.0, 0.0), "ne": (1.0, 0.0), "sw": (0.0, 1.0), "se": (1.0, 1.0)}

    def __init__(self, master: tk.Misc, count: int = 0, max_count: int = 99, text: str = "", dot: bool = False, hide_zero: bool = True,
                 colour: str = "danger", corner: str = "ne", state: str = "normal", **options: Any) -> None:
        if corner not in self.CORNERS:
            raise ValueError(f"corner must be one of {', '.join(self.CORNERS)}, not {corner!r}")
        if colour:
            try:
                master.winfo_rgb(status_colour(master, look.colours(master), str(colour)))
            except tk.TclError:
                raise ValueError(f"colour must be a colour of the theme or one Tk knows, not {colour!r}") from None
        self._count = ctl.whole(count, "count", 0)
        self.max_count = ctl.whole(max_count, "max_count", 1)
        self.text, self.dot, self.hide_zero, self.colour = str(text), bool(dot), bool(hide_zero), str(colour)
        self._target: tk.Misc | None = None
        self._corner = corner
        super().__init__(master, state=state, **options)
        self.listen("<Destroy>", self._forget_target)

    @property
    def count(self) -> int:
        return self._count

    @count.setter
    def count(self, count: Any) -> None:
        count = ctl.whole(count, "count", 0)
        if count != self._count:
            self._count = count
            self._refresh()
            self._changed()

    value = count  # type: ignore[assignment]

    def shown_text(self) -> str:
        if self.dot:
            return ""
        return self.text or (f"{self.max_count}+" if self._count > self.max_count else str(self._count))

    def hidden(self) -> bool:
        return self.hide_zero and self._count == 0 and not self.text and not self.dot

    def attach(self, target: tk.Misc, corner: str = "") -> None:
        """Pin the badge to a corner of ``target`` (a widget with the same parent); ``corner`` defaults to the badge's own."""
        corner = corner or self._corner
        if corner not in self.CORNERS:
            raise ValueError(f"corner must be one of {', '.join(self.CORNERS)}, not {corner!r}")
        self._target, self._corner = target, corner
        self._refresh()

    def _refresh(self) -> None:
        if self._target is not None:
            try:
                if self.hidden():
                    self.place_forget()
                else:
                    font = self.font(0.85, "bold")
                    width = max(self.px(18), font.measure(self.shown_text()) + self.px(12)) if not self.dot else self.px(10)
                    height = self.px(18) if not self.dot else self.px(10)
                    relx, rely = self.CORNERS[self._corner]
                    self.place(in_=self._target, x=0, y=0, relx=relx, rely=rely, anchor="center", width=width, height=height)
                    self.lift()
            except tk.TclError:
                pass  # the target is gone
        self.invalidate()

    def _forget_target(self, event: tk.Event) -> None:
        if event.widget is self:
            self._target = None

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self.hidden():
            return
        colour = status_colour(self, palette, self.colour) if self.enabled else palette["text_disabled"]
        text = self.shown_text()
        if self.dot:
            size = min(width, height) - self.px(2)
            self.create_oval((width - size) / 2, (height - size) / 2, (width + size) / 2, (height + size) / 2, fill=colour, outline=self.backdrop(), width=self.px(1))
            return
        font = self.font(0.85, "bold")
        pill_h = min(height - self.px(2), self.px(18))
        pill_w = min(width - self.px(2), max(pill_h, font.measure(text) + self.px(12)))
        left, top = (width - pill_w) / 2, (height - pill_h) / 2
        self.round_rect(left, top, left + pill_w, top + pill_h, pill_h / 2, fill=colour, outline=self.backdrop(), width=self.px(1))
        self.create_text(width / 2, height / 2, text=ctl.fit_text(font, text, int(pill_w - self.px(4))), font=font, fill="#ffffff" if self.enabled else palette["surface"])


class BusySpinner(ctl.Control):
    """A ring with a moving arc. It turns while ``active`` (``start()`` and ``stop()``) and only while it is shown."""

    default_size = (32, 32)
    focusable = False
    STEP_DEGREES = 30
    INTERVAL_MS = 80

    def __init__(self, master: tk.Misc, active: bool = True, state: str = "normal", **options: Any) -> None:
        self._active = bool(active)
        self._angle = 0
        self._tick: str | None = None
        super().__init__(master, state=state, **options)
        self.listen("<Map>", lambda _e: self._schedule())
        self.listen("<Destroy>", self._stop_timer)
        if self._active:
            self._schedule()

    @property
    def active(self) -> bool:
        return self._active

    @property
    def value(self) -> bool:
        return self._active

    @value.setter
    def value(self, active: Any) -> None:
        self.start() if ctl.truthy(active) else self.stop()

    def start(self) -> None:
        if not self._active:
            self._active = True
            self._changed()
        self._schedule()
        self.invalidate()

    def stop(self) -> None:
        if self._active:
            self._active = False
            self._changed()
        self._stop_timer()
        self.invalidate()

    def step(self) -> None:
        """Turn one step (the timer calls this)."""
        self._angle = (self._angle - self.STEP_DEGREES) % 360
        self.invalidate()

    def _schedule(self) -> None:
        if self._active and self._tick is None:
            self._tick = self.after(self.INTERVAL_MS, self._run)

    def _run(self) -> None:
        self._tick = None
        if not self._active:
            return
        try:
            if self.winfo_viewable() and self.enabled:
                self.step()
        except tk.TclError:
            return
        self._schedule()

    def _stop_timer(self, event: tk.Event | None = None) -> None:
        if event is not None and event.widget is not self:
            return
        if self._tick is not None:
            try:
                self.after_cancel(self._tick)
            except tk.TclError:
                pass
            self._tick = None

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        size = min(width, height) - 2 * self.px(3)
        thick = max(self.px(3), size // 8)
        if size < 8:
            return
        cx, cy = width / 2, height / 2
        box = (cx - size / 2 + thick / 2, cy - size / 2 + thick / 2, cx + size / 2 - thick / 2, cy + size / 2 - thick / 2)
        self.create_oval(*box, outline=palette["surface_alt"] if self.enabled else palette["border"], width=thick)
        if self._active:
            colour = palette["accent"] if self.enabled else palette["text_disabled"]
            self.create_arc(*box, start=self._angle, extent=100, style="arc", outline=colour, width=thick)
