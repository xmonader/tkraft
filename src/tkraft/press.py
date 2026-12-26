"""Button and IconButton, drawn and sized to their content. Standard library only.

    Button(parent, "Save", save, kind="accent", icon="save").pack()
    Button(parent, "Delete", remove, kind="danger", size="sm")
    busy = Button(parent, "Upload", upload); busy.loading = True      # a spinner; clicks are ignored
    IconButton(parent, "refresh", reload, tooltip="Reload")
    IconButton(parent, "star", toggle=True).on_change = print          # stays down; value is a bool

Kinds: ``default``, ``accent``, ``soft``, ``ghost`` and ``danger``. Sizes: ``sm``, ``md`` and ``lg``. Space, Enter
or a click runs ``command``; ``invoke()`` does the same from code.

The options are attributes (``button.text = "Stop"``) and also work through ``configure`` and ``cget``. A button
asks for the room its content needs; give ``width`` to fix it. The focus ring shows when the keyboard
brought the focus, not after a click.

``Drawn``, ``Pressable``, ``Option`` and ``Ticker`` are what the other drawn components are built from.
"""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import ctl as ctl
from . import icons as icons
from . import look as look
from . import paint as paint
from . import theme as theme_api
from . import tooltip as tooltips

KINDS = ("default", "accent", "soft", "ghost", "danger")
SIZES = {  # height, space at the sides, text size, icon, radius
    "sm": (28, 10, 0.9, 14, 6),
    "md": (34, 14, 1.0, 16, 8),
    "lg": (42, 18, 1.1, 18, 8),
}
SPIN_MS = 40
SPIN_DEGREES = 15


# -- options ----------------------------------------------------------------------------------------


def words(value: Any, _name: str) -> str:
    return "" if value is None else str(value)


def flag(value: Any, _name: str) -> bool:
    return bool(value)


def one_of(*allowed: str) -> Callable[[Any, str], str]:
    def check(value: Any, name: str) -> str:
        if value not in allowed:
            raise ValueError(f"{name} must be one of {', '.join(allowed)}, not {value!r}")
        return str(value)

    return check


def icon_name(value: Any, name: str) -> str:
    """An icon of ``icons``, or empty for none."""
    if value and value not in icons.ICONS:
        raise ValueError(f"{name} must be a name from icons.names(), not {value!r}")
    return value or ""


def handler(value: Any, name: str) -> Any:
    if value is not None and not callable(value):
        raise ValueError(f"{name} must be a function or None, not {value!r}")
    return value


class Option:
    """An option of a drawn control: an attribute that is checked when set and draws the control again.
    ``name`` is what ``configure`` calls it when the attribute needs another name."""

    def __init__(self, check: Callable[[Any, str], Any], name: str = "") -> None:
        self.check, self.name = check, name

    def __set_name__(self, owner: type, attribute: str) -> None:
        self.name = self.name or attribute
        self.slot = f"_option_{attribute}"
        owner.OPTIONS = {**getattr(owner, "OPTIONS", {}), self.name: self}  # type: ignore[attr-defined]

    def __get__(self, widget: Any, owner: type | None = None) -> Any:
        return self if widget is None else widget.__dict__[self.slot]

    def __set__(self, widget: Any, value: Any) -> None:
        self.store(widget, self.check(value, self.name))

    def store(self, widget: Any, value: Any) -> None:
        widget.__dict__[self.slot] = value
        if widget.__dict__.get("_ready"):
            widget._option_changed(self.name)


# -- bases ------------------------------------------------------------------------------------------


class Drawn(ctl.Control):
    """A control that asks for the room its content needs.

    A subclass implements ``natural(width)``: the size it wants, given the width it has now (0 before it is shown).
    ``inside`` is the colour that controls placed on this one stand on.
    """

    OPTIONS: dict[str, Option] = {}
    inside = ""
    _ready = False

    def __init__(self, master: tk.Misc, state: str = "normal", **options: Any) -> None:
        self._fixed = {name for name in ("width", "height") if name in options}
        super().__init__(master, state=state, **options)
        self._ready = True
        self._fit()

    def natural(self, width: int) -> tuple[int, int]:
        raise NotImplementedError

    def _fit(self) -> None:
        shown = self.winfo_width()
        wide, high = self.natural(shown if shown > 3 else int(self.cget("width")) if "width" in self._fixed else 0)
        wide = min(wide, self.winfo_screenwidth())  # the text is cut to what fits
        wanted = {name: size for name, size in (("width", wide), ("height", high))
                  if name not in self._fixed and int(self.cget(name)) != size}
        if wanted:
            tk.Canvas.configure(self, **wanted)  # type: ignore[arg-type]

    def redraw(self) -> None:
        try:
            if self.winfo_exists():
                self._fit()
        except tk.TclError:
            return
        super().redraw()

    def backdrop(self) -> str:
        if isinstance(self.master, Drawn) and self.master.inside:
            return self.master.inside
        return super().backdrop()

    def text_height(self, text: str, font: Any, width: int) -> int:
        """How tall ``text`` is when it wraps at ``width``."""
        item = self.create_text(0, 0, text=text, font=font, width=max(1, width), anchor="nw")
        left, top, right, bottom = self.bbox(item)
        self.delete(item)
        return bottom - top

    def picture(self, name: str, cx: float, cy: float, size: int, colour: str) -> None:
        """An icon around a centre."""
        self.stamp(icons.image(self, name, size, colour), cx - size / 2, cy - size / 2)

    # -- options ------------------------------------------------------------------------------------

    def _option_changed(self, _name: str) -> None:
        self._fit()
        self.invalidate()

    def _entry(self, name: str) -> tuple[str, str, str, str, Any]:
        return (name, name, name.capitalize(), "", self.__dict__[self.OPTIONS[name].slot])

    def configure(self, cnf: Any = None, **options: Any) -> Any:  # type: ignore[override]
        if isinstance(cnf, str):
            name = cnf.lstrip("-")
            return self._entry(name) if name in self.OPTIONS else super().configure(cnf)
        options = {**(cnf or {}), **options}
        if not options:
            return {**super().configure(), **{name: self._entry(name) for name in self.OPTIONS}}
        own = [(self.OPTIONS[name], value) for name, value in options.items() if name in self.OPTIONS]
        checked = [(option, option.check(value, option.name)) for option, value in own]  # all of them before any is set
        rest = {name: value for name, value in options.items() if name not in self.OPTIONS}
        self._fixed |= {"width", "height"} & set(rest)
        result = super().configure(**rest) if rest else None
        for option, value in checked:
            option.store(self, value)
        return result

    config = configure  # type: ignore[assignment]

    def cget(self, key: str) -> Any:
        name = key.lstrip("-")
        return self.__dict__[self.OPTIONS[name].slot] if name in self.OPTIONS else super().cget(key)

    def keys(self) -> list[str]:
        return [*super().keys(), "state", *self.OPTIONS]


class Pressable(Drawn):
    """A control, or one with several parts, that is clicked. ``part_at(x, y)`` names the part under the pointer
    ("" for none) and ``press(part)`` is what a click on it does. ``hot`` and ``held`` are the parts
    under the pointer and under the pressed button."""

    def __init__(self, master: tk.Misc, state: str = "normal", **options: Any) -> None:
        self.hot = self.held = ""
        self._by_pointer = False  # the focus came with a click
        super().__init__(master, state=state, **options)
        for sequence in ("<Enter>", "<Motion>"):
            self.listen(sequence, self._pointer_moved)
        self.listen("<Leave>", lambda _event: self._set_hot(""))
        self.listen("<ButtonPress-1>", self._pointer_pressed)
        self.listen("<ButtonRelease-1>", self._pointer_released)

    def part_at(self, x: int, y: int) -> str:
        return "main" if 0 <= x < self.winfo_width() and 0 <= y < self.winfo_height() else ""

    def press(self, part: str) -> None:
        raise NotImplementedError

    @property
    def ringed(self) -> bool:
        """Whether the focus ring shows."""
        return self._focused and self.enabled and self.focusable and not self._by_pointer

    def _take_focus(self, event: tk.Event) -> None:
        if self.focusable:
            self._by_pointer = self._by_pointer or not self._focused
            super()._take_focus(event)

    def _focus(self, focused: bool) -> None:
        if not focused:
            self._by_pointer = False
        super()._focus(focused)

    def _key_press(self, part: str = "main") -> str:
        """What a key does to a part; the ring shows from now on."""
        self._by_pointer = False
        self.invalidate()
        if self.enabled:
            self.press(part)
        return "break"

    def _set_hot(self, part: str) -> None:
        if part != self.hot:
            self.hot = part
            tk.Canvas.configure(self, cursor="hand2" if part else "")
            self.invalidate()

    def _pointer_moved(self, event: tk.Event) -> None:
        self._set_hot(self.part_at(event.x, event.y) if self.enabled else "")

    def _pointer_pressed(self, event: tk.Event) -> None:
        if self.enabled:
            self.held = self.part_at(event.x, event.y)
            self._set_hot(self.held)
            self.invalidate()

    def _pointer_released(self, event: tk.Event) -> None:
        held, self.held = self.held, ""
        self.invalidate()
        if held and self.enabled and self.part_at(event.x, event.y) == held:
            self.press(held)  # last: it may destroy the control

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self.held = ""
            self._set_hot("")


class Ticker:
    """Calls ``step()`` every ``interval`` milliseconds while the control can be seen. It ends when ``step`` returns
    False, waits while the control is hidden and goes on when it shows again. When the application cannot keep up
    the calls come less often: timers that are always due would keep ``root.update()`` from ever returning."""

    SLOWEST_MS = 640

    def __init__(self, control: ctl.Control, interval: int, step: Callable[[], Any]) -> None:
        self.control, self.interval, self.step = control, interval, step
        self.wanted = False
        self._job: str | None = None
        self._pause, self._due = float(interval), 0.0
        for sequence in ("<Map>", "<Visibility>", "<Expose>"):  # a hidden parent sends its children no <Map>
            control.listen(sequence, lambda _event: self._schedule())
        control.listen("<Destroy>", lambda _event: self.stop())

    @property
    def running(self) -> bool:
        return self._job is not None

    def start(self) -> None:
        self.wanted = True
        self._schedule()

    def stop(self) -> None:
        self.wanted = False
        if self._job is not None:
            look.cancel_later(self.control, self._job)
            self._job = None

    def _schedule(self) -> None:
        if self.wanted and self._job is None and self.control.winfo_viewable():
            self._pause = max(self._pause, self.interval)
            self._due = time.monotonic() + self._pause / 1000
            self._job = look.later(self.control, self._run, round(self._pause))

    def _run(self) -> None:
        self._job = None
        if not self.wanted or not self.control.winfo_viewable():
            return
        late = (time.monotonic() - self._due) * 1000 > self.interval
        self._pause = min(self.SLOWEST_MS, self._pause * 2) if late else self._pause * 0.7
        if self.step() is False:
            self.wanted = False
        self._schedule()


# -- buttons ----------------------------------------------------------------------------------------


def classic_button(control: ctl.Control, left: float, top: float, right: float, bottom: float, palette: dict[str, str], held: bool = False,
                   latched: bool = False, marked: bool = False, corners: str = "all", tags: str = "") -> int:
    """A part of a drawn control that is a button in a classic style: grey and raised, pressed in while ``held``, lying in
    on a paler grey while ``latched`` (a chosen segment, a toggle that is down). ``marked`` puts a dark line around it,
    which is how those desktops show the keyboard focus on a small button. ``corners`` is as in ``round_rect``, or
    ``none`` for a part in the middle of a row."""
    relief = "pressed" if held else "sunken" if latched else "raised"
    fill = palette["surface_alt"] if latched and not held else palette["window"]
    radius, corners = (0, "all") if corners == "none" else (control.px(8), corners)
    return control.round_rect(left, top, right, bottom, radius, fill=fill, outline=palette["text"] if marked else "", width=control.px(1),
                              tags=tags, corners=corners, relief=relief)


def classic_inset(control: tk.Misc) -> int:
    """How many pixels the edge of two tones takes on each side of a box in a classic style."""
    return len(paint.shape_of(control).sunken) * paint.unit_of(control)


def classic_line(control: tk.Misc, edge: str, thick: float) -> str:
    """The outline of a drawn field in a classic style: the edge of two tones is enough at rest, so a line comes only
    when it says something (the focus, a wrong value), which is when ``look.field_edge`` makes it thicker than one pixel."""
    return edge if thick > look.px(control, 1) else ""


def on_colour(control: ctl.Control, fill: str, palette: dict[str, str]) -> str:
    """White, or the dark window colour where white is too faint on ``fill``."""
    solid = "#{:02x}{:02x}{:02x}".format(*paint.rgb(control, fill))
    window = "#{:02x}{:02x}{:02x}".format(*paint.rgb(control, palette["window"]))
    return "#ffffff" if not control.dark or theme_api.contrast_ratio("#ffffff", solid) >= 4.5 else window


class _Push(Pressable):
    """The face, the keys and the command that both buttons share."""

    kind = Option(one_of(*KINDS))
    size_name = Option(one_of(*SIZES), "size")
    command = Option(handler)

    def __init__(self, master: tk.Misc, command: Callable[[], Any] | None, kind: str, size: str, state: str, **options: Any) -> None:
        self.command, self.kind, self.size_name = command, kind, size
        super().__init__(master, state=state, **options)
        for key in ("<space>", "<Return>", "<KP_Enter>"):
            self.listen(key, lambda _event: self._key_press())

    def press(self, part: str) -> None:
        self.invoke()

    def invoke(self) -> Any:
        """Run the command, as a click does. A disabled button does nothing."""
        return self.command() if self.enabled and self.command is not None else None

    def tall(self) -> int:
        height, _side, factor, _icon, _radius = SIZES[self.size_name]
        return max(self.px(height), self.font(factor).metrics("linespace") + self.px(8))

    def face(self, palette: dict[str, str], kind: str) -> tuple[str, str, str]:
        """Fill, outline and text colour for the present state."""
        p, down = palette, self.held != "" and self.held == self.hot
        if self.classic:  # every button is a grey one; the kind shows in the text and in the line around the main one
            ink = {"danger": p["danger"], "soft": p["accent"]}.get(kind, p["text"]) if self.enabled else p["text_disabled"]
            main = look.style_colour(self, "main", p["text"]) if kind == "accent" and self.enabled else ""
            return "" if kind == "ghost" and not self.hot else p["window"], main, ink
        if not self.enabled:
            fill = "" if kind == "ghost" else look.blend(self, p["surface_alt"], self.backdrop(), 0.4)
            return fill, p["border"] if kind == "default" else "", p["text_disabled"]
        shade = 0.24 if down else 0.12 if self.hot else 0.0
        if kind == "accent":
            fill = p["accent_hover"] if self.hot else p["accent"]
            return look.blend(self, fill, "#000000", 0.12) if down else fill, "", p["accent_text"]
        if kind == "danger":
            return look.blend(self, p["danger"], "#000000", shade), "", on_colour(self, p["danger"], p)
        if kind == "soft":
            return look.blend(self, p["accent_soft"], p["accent"], shade), "", p["accent"]
        if kind == "ghost":
            amount = shade / 2
            if paint.shape_of(self).contrast:  # as clear as the hover of a normal button
                amount = 0.28 if down else 0.16
            return look.blend(self, self.backdrop(), p["text"], amount) if self.hot else "", "", p["text"]
        return p["surface_alt"] if down else p["hover"] if self.hot else p["surface"], p["border"], p["text"]

    def draw_face(self, width: int, height: int, palette: dict[str, str], kind: str, radius: float, latched: bool = False) -> str:
        """Draw the box and its focus ring; returns the text colour. ``latched`` is a toggle that stays down: a classic
        style shows it lying in instead of tinted."""
        fill, outline, ink = self.face(palette, kind)
        if latched and self.classic:
            classic_button(self, 0, 0, width, height, palette, held=self.held != "" and self.held == self.hot, latched=True, marked=self.ringed,
                           tags="ring" if self.ringed else "")
            return ink
        solid = kind in ("accent", "danger") and not self.classic
        if self.ringed and not solid:
            outline = look.style_colour(self, "focus", palette["text"]) if self.classic else palette["accent"]
        if fill or outline:
            relief = "pressed" if self.held != "" and self.held == self.hot else "raised"
            self.round_rect(0, 0, width, height, radius, fill=fill, outline=outline, width=look.focus_width(self) if self.ringed else self.px(1),
                            tags="ring" if self.ringed and not solid else "", relief=relief if fill else "")
        if self.ringed and solid:  # an accent ring would not show on the accent colour: a line inside the edge
            inset = self.px(2)
            self.round_rect(inset, inset, width - inset, height - inset, max(1, radius - inset), outline=ink, width=max(1.5, look.focus_width(self) * 0.75), tags="ring")
        return ink


class Button(_Push):
    """A push button with text, an icon or both. See the module text."""

    text = Option(words)
    icon = Option(icon_name)
    icon_side = Option(one_of("left", "right"))
    loading = Option(flag)

    def __init__(self, master: tk.Misc, text: str = "", command: Callable[[], Any] | None = None, kind: str = "default", icon: str = "",
                 icon_side: str = "left", size: str = "md", loading: bool = False, state: str = "normal", **options: Any) -> None:
        self.text, self.icon, self.icon_side, self.loading = text, icon, icon_side, loading
        self._angle = 0
        self._arc: tuple[int, str, str] | None = None  # the turning picture and its colours
        self._spinner: Ticker | None = None
        super().__init__(master, command, kind, size, state, **options)
        self._spinner = Ticker(self, SPIN_MS, self._spin)
        if self.loading:
            self._spinner.start()

    def invoke(self) -> Any:
        """Run the command, as a click does. A disabled or loading button does nothing."""
        return None if self.loading else super().invoke()

    def _spin(self) -> None:
        self._angle = (self._angle + SPIN_DEGREES) % 360
        if self._arc is not None:
            item, ink, track = self._arc
            self._pictures[-1] = image = self._ring(ink, track)
            self.itemconfigure(item, image=image)

    def _ring(self, ink: str, track: str) -> tk.PhotoImage:
        size = self.px(SIZES[self.size_name][3])
        return paint.ring(self, size, max(2, self.px(2)), self._angle, 100, ink, track)

    def _option_changed(self, name: str) -> None:
        super()._option_changed(name)
        if name == "loading" and self._spinner is not None:
            self._spinner.start() if self.loading else self._spinner.stop()

    def part_at(self, x: int, y: int) -> str:
        return "" if self.loading else super().part_at(x, y)

    def natural(self, width: int) -> tuple[int, int]:
        _height, side, factor, picture, _radius = SIZES[self.size_name]
        text = self.font(factor).measure(self.text) if self.text else 0
        extra = self.px(picture) if self.icon or self.loading else 0
        gap = self.px(8) if text and extra else 0
        return max(self.tall(), text + extra + gap + 2 * self.px(side)), self.tall()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        _height, side, factor, picture, radius = SIZES[self.size_name]
        ink = self.draw_face(width, height, palette, self.kind, self.px(radius))
        font, size = self.font(factor), self.px(picture)
        self._arc = None
        extra = size if self.icon or self.loading else 0
        gap = self.px(8) if self.text and extra else 0
        shown = ctl.fit_text(font, self.text, width - extra - gap - 2 * self.px(min(side, 8)))
        wide = font.measure(shown) if shown else 0
        left = (width - wide - extra - (gap if shown else 0)) / 2
        picture_x, text_x = (left, left + extra + (gap if shown else 0)) if self.icon_side == "left" else (left + wide + (gap if shown else 0), left)
        if shown:
            self.create_text(round(text_x), height / 2, text=shown, font=font, fill=ink, anchor="w")
        if self.loading:
            fill, _outline, _ink = self.face(palette, self.kind)
            track = look.blend(self, fill or self.backdrop(), ink, 0.25)
            self._arc = (self.stamp(self._ring(ink, track), picture_x, (height - size) / 2), ink, track)
        elif self.icon:
            self.picture(self.icon, picture_x + size / 2, height / 2, size, ink)


class IconButton(_Push):
    """A square (or ``round``) button with an icon. With ``toggle`` it stays down: ``value`` is a bool."""

    icon = Option(icon_name)
    tooltip = Option(words)
    circular = Option(flag, "round")

    def __init__(self, master: tk.Misc, icon: str, command: Callable[[], Any] | None = None, tooltip: str = "", kind: str = "ghost",
                 size: str = "md", round: bool = False, toggle: bool = False, state: str = "normal", **options: Any) -> None:
        if not icon:
            raise ValueError("icon must be a name from icons.names(), not empty")
        self.icon, self.tooltip, self.circular = icon, tooltip, round
        self.toggle = bool(toggle)
        self._down = False
        super().__init__(master, command, kind, size, state, **options)
        self._tip = tooltips.Tooltip(self, lambda: self.tooltip)

    @property
    def value(self) -> bool:
        return self._down

    @value.setter
    def value(self, down: Any) -> None:
        if not self.toggle:
            raise ValueError("value belongs to an IconButton made with toggle=True")
        down = ctl.truthy(down)
        if down != self._down:
            self._down = down
            self.invalidate()
            self._changed()

    def invoke(self) -> Any:
        if self.enabled and self.toggle:
            self.value = not self._down
        return super().invoke() if look.alive(self) else None

    def natural(self, width: int) -> tuple[int, int]:
        return self.tall(), self.tall()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        _height, _side, _factor, picture, radius = SIZES[self.size_name]
        side = min(width, height)
        # The old desktops had no round buttons, and half of a round one would be lit and half dark: a classic style squares it.
        round_one = self.circular and not self.classic
        ink = self.draw_face(width, height, palette, "soft" if self._down and not self.classic else self.kind, side / 2 if round_one else self.px(radius), latched=self._down)
        self.picture(self.icon, width / 2, height / 2, self.px(picture), ink)


__all__ = ["Button", "Drawn", "IconButton", "KINDS", "Option", "Pressable", "SIZES", "Ticker"]
