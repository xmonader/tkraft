"""The base the batch 10 controls share: a Canvas that draws itself in the theme's colours. Standard library only.

A ``Control`` is a ``tk.Canvas`` with what every drawn control needs and nobody should write twice:

* colours from the theme (or the ttk style, or the designer's palette), redrawn when the appearance
  changes or the control is resized;
* a ``state`` of ``normal`` or ``disabled`` (a disabled control ignores the mouse and the keyboard, is
  left out of the Tab order and is drawn in the disabled colours);
* a focus ring that is drawn when the control has the keyboard focus;
* ``value``, ``watch``/``unwatch`` and ``on_change`` (see ``look.Watchable``) so validation and
  data binding can use it like the other TKRad fields.

A subclass sets ``default_size``, in design pixels, and implements ``draw(width, height, palette)``. Everything is
drawn on the Tk thread; ``invalidate()`` asks for a redraw once the Tk event loop is idle.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any
from urllib.parse import urlsplit

from . import look as look
from . import paint as paint

STATES = ("normal", "disabled")
SAFE_SCHEMES = ("http", "https", "mailto")
MAX_URL = 2048


def safe_url(url: str) -> bool:
    """Whether ``url`` may be opened: an http, https or mailto address, and nothing else."""
    if not isinstance(url, str) or not url or len(url) > MAX_URL or any(ord(char) < 32 for char in url):
        return False
    parts = urlsplit(url.strip())
    if parts.scheme.lower() not in SAFE_SCHEMES:
        return False
    return bool(parts.netloc) if parts.scheme.lower() != "mailto" else bool(parts.path)


def check_state(state: str) -> str:
    if state not in STATES:
        raise ValueError(f"state must be one of {', '.join(STATES)}, not {state!r}")
    return state


def whole(value: Any, name: str, low: int | None = None, high: int | None = None) -> int:
    """``value`` as an int within [low, high]; a bool, a float with a fraction or text is refused."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a whole number, not {value!r}")
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f"{name} must be {'at least ' + str(low) if high is None else f'from {low} to {high}'}, not {value}")
    return value


def number(value: Any, name: str) -> float:
    """``value`` as a finite float; a bool, text, nan and infinity are refused."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be a finite number, not {value!r}")
    return float(value)


def text_list(value: Any, name: str) -> list[str]:
    """A list of strings; a string is split at commas and newlines (what a property sheet holds)."""
    if isinstance(value, str):
        value = [part.strip() for part in value.replace("\n", ",").split(",")]
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{name} must be a list of text")
    return [str(item) for item in value if str(item) != ""]


def fit_text(font: Any, text: str, width: int) -> str:
    """``text`` cut with an ellipsis so it is at most ``width`` pixels wide in ``font``."""
    if width <= 0:
        return ""
    if font.measure(text) <= width:
        return text
    low, high = 0, len(text) - 1  # halving: measuring is slow, and a long text would take one call per character
    while low < high:
        middle = (low + high + 1) // 2
        if font.measure(text[:middle] + "\u2026") <= width:
            low = middle
        else:
            high = middle - 1
    return text[:low] + "\u2026" if low else ""


def truthy(value: Any) -> bool:
    """A variable's value as a bool: 0, "", "0", "false", "no" and "off" are false."""
    if isinstance(value, str):
        return value.strip().lower() not in {"", "0", "false", "no", "off"}
    return bool(value)


class Control(look.Watchable, tk.Canvas):
    """A drawn control. See the module text."""

    default_size = (120, 28)
    focusable = True

    def __init__(self, master: tk.Misc, state: str = "normal", **options: Any) -> None:
        self._state = check_state(state)
        options.setdefault("highlightthickness", 0)
        options.setdefault("borderwidth", 0)
        options.setdefault("width", look.px(master, self.default_size[0]))
        options.setdefault("height", look.px(master, self.default_size[1]))
        options["takefocus"] = 1 if self.focusable and self._state == "normal" else 0
        super().__init__(master, **options)
        self._tag = f"TkRadControl{id(self)}"
        self._sequences: list[str] = []
        self._handlers: list[str] = []
        self.bindtags((self._tag, *self.bindtags()))
        self._init_watch()
        self.design_size = False
        self._override: dict[str, str] | None = None
        self._focused = False
        self._pictures: list[tk.PhotoImage] = []  # what is shown now: Tk blanks an image nobody holds
        self._job: str | None = None
        self.listen("<Configure>", lambda _event: self.invalidate())
        self.listen("<FocusIn>", lambda _event: self._focus(True))
        self.listen("<FocusOut>", lambda _event: self._focus(False))
        self.listen("<Button-1>", self._take_focus)
        self.listen("<Destroy>", self._forget)
        look.follow(self, self.invalidate)
        self.invalidate()

    def listen(self, sequence: str, callback: Any) -> None:
        """Bind ``callback`` for the control itself. It sits on a binding tag of its own, so the application
        binding the same event on the widget (``widget.bind("<Enter>", handler)``) does not remove it."""
        if sequence not in self._sequences:
            self._sequences.append(sequence)
        self._handlers.append(self.bind_class(self._tag, sequence, callback, add="+"))

    # -- state, focus and colours ------------------------------------------------------------------

    @property
    def state(self) -> str:
        return self._state

    def configure(self, cnf: Any = None, **options: Any) -> Any:  # type: ignore[override]
        """Canvas options as usual; ``state`` is ``normal`` or ``disabled``."""
        state_entry = ("state", "state", "State", "normal", self._state)
        if isinstance(cnf, str):
            return state_entry if cnf.lstrip("-") == "state" else super().configure(cnf)
        options = {**(cnf or {}), **options}
        if not options:
            return {**super().configure(), "state": state_entry}
        changed_state = "state" in options
        if changed_state:
            self._state = check_state(options.pop("state"))
            super().configure(takefocus=1 if self.focusable and self._state == "normal" else 0)
            self._apply_enabled()
            self.invalidate()
        return super().configure(**options) if options else None

    config = configure  # type: ignore[assignment]

    def cget(self, key: str) -> Any:
        return self._state if key.lstrip("-") == "state" else super().cget(key)

    def __getitem__(self, key: str) -> Any:  # tkinter binds this to its own cget
        return self.cget(key)

    def set_enabled(self, enabled: bool) -> None:
        self.configure(state="normal" if enabled else "disabled")

    @property
    def enabled(self) -> bool:
        return self._state == "normal"

    def _focus(self, focused: bool) -> None:
        self._focused = focused
        self.invalidate()

    def _take_focus(self, _event: tk.Event) -> None:
        if self.enabled:
            self.focus_set()

    def apply_palette(self, colours: dict[str, str]) -> None:
        """The designer gives a control the colours of the preview."""
        self._override = dict(colours)
        self.invalidate()

    def use_design_size(self) -> None:
        """The designer draws at design size, so text keeps its proportion to the box."""
        self.design_size = True
        self.invalidate()

    def px(self, value: float) -> int:
        return max(1, round(value * (1 if self.design_size else look.px(self, 100) / 100)))

    def font(self, factor: float = 1.0, weight: str = "normal", slant: str = "roman") -> Any:
        return look.font(self, "TkDefaultFont", factor, weight, slant)

    def backdrop(self) -> str:
        """The colour behind the control: its parent's background, else the window colour."""
        return look.behind(self, self._override)

    # -- drawing -------------------------------------------------------------------------------------

    def invalidate(self) -> None:
        """Draw again once the event loop is idle (any number of calls make one redraw)."""
        if self._job is None:
            try:
                self._job = look.later(self, self.redraw)
            except tk.TclError:
                self._job = None

    def redraw(self) -> None:
        self._job = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self.delete("all")
        self._pictures = []
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            width, height = int(self.cget("width")), int(self.cget("height"))
        self.configure(background=self.backdrop())
        palette = look.colours(self, self._override)
        self.draw(width, height, palette)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        raise NotImplementedError

    @property
    def dark(self) -> bool:
        """Whether the control stands on a dark background."""
        red, green, blue = paint.rgb(self, look.colours(self, self._override)["window"])
        return 0.299 * red + 0.587 * green + 0.114 * blue < 128

    def stamp(self, image: tk.PhotoImage, x: float, y: float, anchor: str = "nw", tags: str = "") -> int:
        """Show an image and hold on to it until the next redraw."""
        self._pictures.append(image)
        return self.create_image(round(x), round(y), image=image, anchor=anchor, tags=tags)

    def round_rect(self, left: float, top: float, right: float, bottom: float, radius: float, fill: str = "", outline: str = "",
                   width: float = 1, tags: str = "", shadow: int = 0, corners: str = "all", relief: str = "") -> int:
        """A rounded box with smooth edges; the outline lies inside the box, the shadow outside it. ``relief`` says what
        the box is (``raised``, ``sunken`` or ``pressed``) for the styles with edges of two tones; see ``paint``."""
        left, top = round(left), round(top)
        drop = paint.shadow_pad(shadow)
        image = paint.box(self, round(right) - left, round(bottom) - top, radius, fill, outline, width, shadow, 0.5 if self.dark else 0.18, corners,
                          relief)
        return self.stamp(image, left - drop, top - drop, tags=tags)

    @property
    def classic(self) -> bool:
        """Whether the style draws edges of two tones (Windows 95, BeOS): a control then says what its boxes are."""
        return paint.shape_of(self).classic

    def disc(self, cx: float, cy: float, radius: float, fill: str = "", outline: str = "", width: float = 1, tags: str = "", shadow: int = 0) -> int:
        """A smooth circle around a centre."""
        size = max(1, round(radius * 2))
        left, top = round(cx - size / 2), round(cy - size / 2)
        return self.round_rect(left, top, left + size, top + size, size / 2, fill, outline, width, tags, shadow)

    def ring(self, left: float, top: float, right: float, bottom: float, palette: dict[str, str], radius: float = 4) -> None:
        """The focus ring: a line of the accent colour around the given box, when focused (see ``look.focus_width``)."""
        if self._focused and self.enabled and self.focusable:
            self.round_rect(left, top, right, bottom, radius, outline=look.style_colour(self, "focus", palette["accent"]), width=look.focus_width(self), tags="ring")
            if paint.shape_of(self).contrast:  # a line inside, for a ring that lies on the accent colour (a chosen row)
                inset = look.focus_width(self)
                self.round_rect(left + inset, top + inset, right - inset, bottom - inset, max(1, radius - inset),
                                outline=palette["accent_text"], width=self.px(1), tags="ring")

    def chevron(self, cx: float, cy: float, colour: str, way: str = "down", size: float = 4) -> int:
        """A small open arrow pointing ``down``, ``up``, ``left`` or ``right``."""
        reach, flat = self.px(size), self.px(size) / 2
        box = reach * 2 + 4
        middle = box / 2
        points = [(-reach, -flat), (0, flat), (reach, -flat)]
        turned = {"down": points, "up": [(x, -y) for x, y in points], "right": [(y, x) for x, y in points], "left": [(-y, x) for x, y in points]}[way]
        image = paint.strokes(self, box, box, [([(middle + x, middle + y) for x, y in turned], max(1.4, self.px(3) / 2), colour)])
        return self.stamp(image, cx - middle, cy - middle)

    def faded(self, colour: str, palette: dict[str, str]) -> str:
        """``colour``, or its pale version when the control is disabled."""
        return colour if self.enabled else look.blend(self, colour, palette["window"], 0.55)

    def ink(self, palette: dict[str, str], role: str = "text") -> str:
        """``role`` in the palette, or the disabled text colour when the control is disabled."""
        return palette[role] if self.enabled else palette["text_disabled"]

    def _forget(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        if self._job is not None:
            look.cancel_later(self, self._job)
            self._job = None
        for sequence in self._sequences:
            try:
                self.unbind_class(self._tag, sequence)
            except tk.TclError:
                pass
        # The commands hold on to the control. The other <Destroy> handlers still run after this one: delete at idle.
        look.drop_commands(self, self._handlers)


__all__ = ["Control", "SAFE_SCHEMES", "check_state", "fit_text", "truthy", "number", "safe_url", "text_list", "whole"]
