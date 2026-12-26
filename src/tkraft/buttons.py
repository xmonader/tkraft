"""Switch, SplitButton, ButtonGroup and LinkLabel. Standard library only.

    Switch(parent, text="Notifications", checked=True)          # Space or a click flips it
    SplitButton(parent, text="Save", items=["Save as...", "-", "Save a copy"])
    ButtonGroup(parent, items=["Day", "Week", "Month"], mode="single")
    LinkLabel(parent, text="Documentation", url="https://docs.python.org")

All four are drawn controls (see ``ctl.Control``): they follow the theme, show a focus ring,
can be ``state="disabled"`` and call ``on_*`` attributes. ``Switch`` and ``ButtonGroup`` have a
``value`` and are watched like the other TKRad fields.

``LinkLabel`` opens only http, https and mailto addresses. With an ``on_click`` handler it calls the
handler with the address and opens nothing; without one it opens the address in the browser.
"""

from __future__ import annotations

import sys
import tkinter as tk
import webbrowser
from collections.abc import Callable, Iterable
from typing import Any

from . import ctl as ctl
from . import look as look
from . import paint as paint
from . import press as press

ANIMATION_STEPS = 6
ANIMATION_MS = 18
MODES = ("single", "multi")


class Switch(ctl.Control):
    """An on/off switch with an optional caption. ``value`` is a bool; ``variable`` (a BooleanVar, IntVar or
    StringVar) is kept in step with it in both directions."""

    default_size = (150, 30)

    def __init__(self, master: tk.Misc, checked: bool = False, text: str = "", animated: bool = True,
                 variable: tk.Variable | None = None, state: str = "normal", **options: Any) -> None:
        self.text, self.animated = str(text), bool(animated)
        self._on = bool(checked)
        self._position = 1.0 if self._on else 0.0
        self._animation: str | None = None
        self._variable: tk.Variable | None = None
        self._trace: str | None = None
        self._hover = False
        if self.text and "width" not in options:  # the track, the gap and the whole caption
            options["width"] = look.px(master, 60) + look.font(master, "TkDefaultFont").measure(self.text)
        super().__init__(master, state=state, **options)
        self.listen("<space>", self._key)
        self.listen("<ButtonRelease-1>", self._click)
        self.listen("<Enter>", lambda _e: self._set_hover(True))
        self.listen("<Motion>", lambda _e: self._set_hover(True))  # enabled again while the pointer is on it
        self.listen("<Leave>", lambda _e: self._set_hover(False))
        self.listen("<Destroy>", self._release)
        if variable is not None:
            self.variable = variable

    @property
    def value(self) -> bool:
        return self._on

    @value.setter
    def value(self, on: Any) -> None:
        self._set(ctl.truthy(on))

    @property
    def checked(self) -> bool:
        return self._on

    @checked.setter
    def checked(self, on: Any) -> None:
        self.value = on

    @property
    def position(self) -> float:
        """Where the knob is, from 0.0 (off) to 1.0 (on); between the two while it moves."""
        return self._position

    def toggle(self) -> None:
        if self.enabled:
            self._set(not self._on)

    def _key(self, _event: tk.Event) -> str:
        self.toggle()
        return "break"

    def _click(self, event: tk.Event) -> None:
        if 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
            self.toggle()

    def _set_hover(self, hover: bool) -> None:
        wanted = bool(hover) and self.enabled
        if wanted != self._hover:
            self._hover = wanted
            self.configure(cursor="hand2" if wanted else "")
            self.invalidate()

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._set_hover(False)

    def _set(self, on: bool) -> None:
        if on == self._on:
            return
        self._on = on
        self._sync_variable()
        self._move()
        self._changed()

    def _move(self) -> None:
        self._stop_animation()
        target = 1.0 if self._on else 0.0
        if not self.animated:
            self._position = target
            self.invalidate()
            return
        self._step(target)

    def _stop_animation(self) -> None:
        if self._animation is not None:
            look.cancel_later(self, self._animation)
            self._animation = None

    def _step(self, target: float) -> None:
        self._animation = None
        distance = target - self._position
        if abs(distance) <= 1.0 / ANIMATION_STEPS + 1e-9:
            self._position = target
        else:
            self._position += (1.0 / ANIMATION_STEPS) * (1 if distance > 0 else -1)
            self._animation = look.later(self, lambda: self._step(target), ANIMATION_MS)
        self.redraw()

    # -- the bound variable --------------------------------------------------------------------------

    @property
    def variable(self) -> tk.Variable | None:
        return self._variable

    @variable.setter
    def variable(self, variable: tk.Variable | None) -> None:
        self._release_variable()
        self._variable = variable
        if variable is not None:
            self._on = ctl.truthy(variable.get())
            self._position = 1.0 if self._on else 0.0
            self._trace = variable.trace_add("write", lambda *_args: self._from_variable())
            self.invalidate()

    def _from_variable(self) -> None:
        if self._variable is not None and ctl.truthy(self._variable.get()) != self._on:
            self._on = not self._on
            self._move()
            self._changed()

    def _sync_variable(self) -> None:
        if self._variable is None:
            return
        trace, self._trace = self._trace, None  # our own write is not news
        try:
            kind = self._variable.__class__.__name__
            self._variable.set(self._on if kind == "BooleanVar" else int(self._on) if kind == "IntVar" else str(int(self._on)))
        finally:
            self._trace = trace

    def _release_variable(self) -> None:
        if self._variable is not None and self._trace is not None:
            try:
                self._variable.trace_remove("write", self._trace)
            except tk.TclError:
                pass
        self._variable, self._trace = None, None

    def _release(self, event: tk.Event) -> None:
        if event.widget is self:
            self._release_variable()
            self._stop_animation()

    # -- drawing -----------------------------------------------------------------------------------

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        margin = self.px(3)
        track_h = max(8, min(height - 2 * margin, self.px(22)))
        track_w = round(track_h * 1.8)
        top, left, t = (height - track_h) // 2, margin, self._position
        if self.classic:
            self._draw_classic(left, top, track_w, track_h, t, palette)
            self._caption(left + track_w, margin, width, height, palette)
            return
        rest = look.blend(self, palette["border"], palette["text_muted"], 0.45 if self._hover else 0.25)
        track = look.blend(self, rest, palette["accent_hover" if self._hover else "accent"], t) if self.enabled else self.faded(
            look.blend(self, palette["border"], palette["accent"], t), palette)
        self.round_rect(left, top, left + track_w, top + track_h, track_h / 2, fill=track)
        pad = max(2, self.px(2))
        radius = track_h / 2 - pad
        x = left + pad + radius + (track_w - 2 * pad - 2 * radius) * t
        knob = palette["accent_text"] if paint.shape_of(self).contrast else "#ffffff"
        knob = knob if self.enabled else look.blend(self, knob, palette["window"], 0.35)
        self.disc(x, top + track_h / 2, radius, fill=knob, shadow=self.px(2) if self.enabled else 0)
        self._caption(left + track_w, margin, width, height, palette)
        grow = self.px(3)
        self.ring(left - grow, top - grow, left + track_w + grow, top + track_h + grow, palette, radius=track_h / 2 + grow)

    def _caption(self, end: int, margin: int, width: int, height: int, palette: dict[str, str]) -> None:
        if self.text:
            font = self.font()
            gap = self.px(10)
            shown = ctl.fit_text(font, self.text, max(0, width - end - gap - margin))
            self.create_text(end + gap, height / 2, text=shown, anchor="w", font=font, fill=self.ink(palette))

    def _draw_classic(self, left: int, top: int, track_w: int, track_h: int, t: float, palette: dict[str, str]) -> None:
        """What the old desktops would have made a switch of: a track that lies in, white when off and in the accent colour
        when on, and a raised grey handle that sits at the left or at the right."""
        accent = self.faded(palette["accent"], palette)
        track = look.blend(self, palette["surface"] if self.enabled else palette["surface_alt"], accent, t)
        self.round_rect(left, top, left + track_w, top + track_h, self.px(8), fill=track, relief="sunken")
        inset = press.classic_inset(self)
        room, handle = track_w - 2 * inset, round((track_w - 2 * inset) * 0.48)
        x = left + inset + round((room - handle) * t)
        press.classic_button(self, x, top + inset, x + handle, top + track_h - inset, palette)
        grow = self.px(3)
        self.ring(left - grow, top - grow, left + track_w + grow, top + track_h + grow, palette, radius=self.px(8))


class SplitButton(ctl.Control):
    """A button with a main action and a drop-down menu of other actions. Space or Enter runs the main
    action, Down (or Alt+Down, F4) opens the menu. ``on_click()`` and ``on_select(item)`` are the handlers;
    an item of "-" is a separator."""

    default_size = (140, 34)
    on_click: Callable[[], Any] | None = None
    on_select: Callable[[str], Any] | None = None

    def __init__(self, master: tk.Misc, text: str = "Action", items: Iterable[str] = (), state: str = "normal", **options: Any) -> None:
        self.text = str(text)
        self._items = ctl.text_list(list(items), "items")
        self._hover = ""
        self._pressed = ""
        self.menu: tk.Menu | None = None
        super().__init__(master, state=state, **options)
        self._rebuild_menu()
        self.listen("<Motion>", self._motion)
        self.listen("<Leave>", lambda _e: self._set_hover(""))
        self.listen("<ButtonPress-1>", self._press)
        self.listen("<ButtonRelease-1>", self._release)
        for key in ("<space>", "<Return>", "<KP_Enter>"):
            self.listen(key, self._key_run)
        for key in ("<Down>", "<Alt-Down>", "<F4>"):
            self.listen(key, self._key_menu)

    @property
    def items(self) -> list[str]:
        return list(self._items)

    @items.setter
    def items(self, items: Iterable[str]) -> None:
        self._items = ctl.text_list(list(items), "items")
        self._rebuild_menu()
        self.invalidate()

    def _rebuild_menu(self) -> None:
        if self.menu is not None:
            self.menu.destroy()
        self.menu = tk.Menu(self, tearoff=0)
        for item in self._items:
            if item == "-":
                self.menu.add_separator()
            else:
                self.menu.add_command(label=item, command=lambda chosen=item: self.choose(chosen))

    def choose(self, item: str) -> None:
        """Run the menu item ``item`` (what clicking it does)."""
        if self.enabled and item in self._items and item != "-" and self.on_select is not None:
            self.on_select(item)

    def click(self) -> None:
        """Run the main action (what clicking the left part does)."""
        if self.enabled and self.on_click is not None:
            self.on_click()

    def popup(self) -> None:
        """Open the menu under the button."""
        if not self.enabled or not self._items or self.menu is None:
            return
        try:
            self.menu.tk_popup(self.winfo_rootx(), self.winfo_rooty() + self.winfo_height())
        finally:
            self.menu.grab_release()

    def _arrow_width(self) -> int:
        return min(self.px(34), max(self.px(18), self.winfo_width() // 3))

    def _part(self, x: int) -> str:
        return "arrow" if x >= self.winfo_width() - self._arrow_width() else "main"

    def _motion(self, event: tk.Event) -> None:
        self._set_hover(self._part(event.x) if self.enabled else "")

    def _set_hover(self, part: str) -> None:
        if part != self._hover:
            self._hover = part
            self.configure(cursor="hand2" if part else "")
            self.invalidate()

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._pressed = ""
            self._set_hover("")

    def _press(self, event: tk.Event) -> None:
        if self.enabled:
            self._pressed = self._part(event.x)
            self.invalidate()

    def _release(self, event: tk.Event) -> None:
        part, self._pressed = self._pressed, ""
        self.invalidate()
        if not self.enabled or not part or not (0 <= event.y < self.winfo_height() and 0 <= event.x < self.winfo_width()):
            return
        if self._part(event.x) != part:
            return
        self.popup() if part == "arrow" else self.click()

    def _key_run(self, _event: tk.Event) -> str:
        self.click()
        return "break"

    def _key_menu(self, _event: tk.Event) -> str:
        self.popup()
        return "break"

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        radius = self.px(8)
        divider = width - self._arrow_width()
        fill = palette["surface"] if self.enabled else palette["surface_alt"]
        if self.classic:  # two grey buttons side by side, each pressed in while it is held
            marked = self._focused and self.enabled
            press.classic_button(self, 0, 0, divider, height, palette, held=self._pressed == "main", marked=marked, corners="left",
                                 tags="ring" if marked else "")
            press.classic_button(self, divider, 0, width, height, palette, held=self._pressed == "arrow", corners="right")
        else:
            self.round_rect(0, 0, width, height, radius, fill=fill, outline=palette["border"], width=self.px(1))
            edge = self.px(1)
            for part, x0, x1, side in (("main", edge, divider, "left"), ("arrow", divider + edge, width - edge, "right")):
                shade = palette["surface_alt"] if self._pressed == part else palette["hover"] if self._hover == part else ""
                if self.enabled and shade:
                    self.round_rect(x0, edge, x1, height - edge, radius - edge, fill=shade, corners=side)
            self.create_line(divider, edge, divider, height - edge, fill=palette["border"], width=edge)
        font = self.font()
        shown = ctl.fit_text(font, self.text, max(0, divider - 2 * self.px(10)))
        self.create_text(divider / 2, height / 2, text=shown, font=font, fill=self.ink(palette))
        self.chevron((divider + width) / 2, height / 2, self.ink(palette, "text" if self.classic else "text_muted"))
        if not self.classic:
            self.ring(0, 0, width, height, palette, radius)


class ButtonGroup(ctl.Control):
    """Toggle buttons that act as one control. ``mode="single"``: choosing one clears the others and the value
    is its text. ``mode="multi"``: each button flips on its own and the value is the list of chosen texts, in the
    order of ``items``. Left and Right move between buttons, Space or Enter chooses."""

    default_size = (240, 34)

    def __init__(self, master: tk.Misc, items: Iterable[str] = ("One", "Two", "Three"), mode: str = "single",
                 value: Any = None, state: str = "normal", **options: Any) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}, not {mode!r}")
        self.mode = mode
        self._items = ctl.text_list(list(items), "items")
        if len(set(self._items)) != len(self._items):
            raise ValueError("the buttons of a group must have different texts")
        self._chosen: set[str] = set()
        self._cursor = 0
        self._hover = -1
        super().__init__(master, state=state, **options)
        self._chosen = self._parse(value)
        self.listen("<Motion>", self._motion)
        self.listen("<Leave>", lambda _e: self._set_hover(-1))
        self.listen("<ButtonRelease-1>", self._click)
        self.listen("<Left>", lambda _e: self._move(-1) or "break")
        self.listen("<Right>", lambda _e: self._move(1) or "break")
        for key in ("<space>", "<Return>", "<KP_Enter>"):
            self.listen(key, self._key_choose)
        self.listen("<FocusIn>", self._entered)

    @property
    def items(self) -> list[str]:
        return list(self._items)

    def _parse(self, value: Any) -> set[str]:
        if value in (None, ""):
            return set()
        if isinstance(value, str) and value in self._items:
            names = [value]  # a button's own text may hold a comma
        elif isinstance(value, (str, list, tuple, set)):
            names = ctl.text_list(list(value) if isinstance(value, set) else value, "value")
        else:
            raise ValueError(f"value must be text or a list of text, not {value!r}")
        unknown = [name for name in names if name not in self._items]
        if unknown:
            raise ValueError(f"{unknown[0]!r} is not one of the buttons ({', '.join(self._items)})")
        if self.mode == "single" and len(names) > 1:
            raise ValueError("a single-choice group has at most one chosen button")
        return set(names)

    @property
    def value(self) -> Any:
        chosen = [item for item in self._items if item in self._chosen]
        return (chosen[0] if chosen else "") if self.mode == "single" else chosen

    @value.setter
    def value(self, value: Any) -> None:
        chosen = self._parse(value)
        if chosen != self._chosen:
            self._chosen = chosen
            self.invalidate()
            self._changed()

    def choose(self, index: int) -> None:
        """Choose (single) or flip (multi) the button at ``index``."""
        if not self.enabled or not 0 <= index < len(self._items):
            return
        item = self._items[index]
        self._cursor = index
        if self.mode == "single":
            if item in self._chosen:
                self.invalidate()
                return
            self._chosen = {item}
        else:
            self._chosen ^= {item}
        self.invalidate()
        self._changed()

    def _index_at(self, x: int) -> int:
        count = len(self._items)
        return -1 if not count or not 0 <= x < self.winfo_width() else min(count - 1, x * count // max(1, self.winfo_width()))

    def _motion(self, event: tk.Event) -> None:
        self._set_hover(self._index_at(event.x) if self.enabled else -1)

    def _set_hover(self, index: int) -> None:
        if index != self._hover:
            self._hover = index
            self.configure(cursor="hand2" if index >= 0 else "")
            self.invalidate()

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._set_hover(-1)

    def _click(self, event: tk.Event) -> None:
        if 0 <= event.y < self.winfo_height():
            self.choose(self._index_at(event.x))

    def _entered(self, _event: tk.Event) -> None:
        if self.mode == "single" and self._chosen:
            self._cursor = self._items.index(next(iter(self._chosen)))

    def _move(self, step: int) -> None:
        if self.enabled and self._items:
            self._cursor = (self._cursor + step) % len(self._items)
            self.invalidate()

    def _key_choose(self, _event: tk.Event) -> str:
        self.choose(self._cursor)
        return "break"

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        """A trough with the chosen buttons raised out of it (single), or tinted in the accent colour (multi)."""
        count = len(self._items)
        if not count:
            return
        if self.classic:
            self._draw_classic(width, height, palette)
            return
        radius, gap = self.px(8), self.px(3)
        self.round_rect(0, 0, width, height, radius, fill=palette["surface_alt"])
        font, inner = self.font(), radius - self.px(2)
        span = (width - 2 * gap) / count
        raised = palette["border"] if self.dark else palette["surface"]
        for index, item in enumerate(self._items):
            x0, x1 = gap + span * index, gap + span * (index + 1)
            on = item in self._chosen
            colour = self.ink(palette, "text" if on or self._hover == index else "text_muted")
            if on and (self.mode == "multi" or look.solid(self)):
                self.round_rect(x0 + 1, gap, x1 - 1, height - gap, inner, fill=self.faded(palette["accent"], palette))
                colour = palette["accent_text"]
            elif on:
                self.round_rect(x0, gap, x1, height - gap, inner, fill=raised if self.enabled else palette["window"], shadow=self.px(2) if self.enabled else 0)
            elif self._hover == index and self.enabled:
                self.round_rect(x0, gap, x1, height - gap, inner, fill=look.blend(self, palette["surface_alt"], palette["text"], 0.05))
            elif index and self._items[index - 1] not in self._chosen and self._hover not in (index, index - 1):
                self.create_line(x0, height * 0.32, x0, height * 0.68, fill=look.blend(self, palette["border"], palette["text_muted"], 0.2))
            shown = ctl.fit_text(font, item, int(span - 2 * self.px(6)))
            self.create_text((x0 + x1) / 2, height / 2, text=shown, font=font, fill=colour)
        if self._focused and self.enabled:
            x0 = gap + span * self._cursor
            self.ring(x0, gap, x0 + span, height - gap, palette, inner)

    def _draw_classic(self, width: int, height: int, palette: dict[str, str]) -> None:
        """A row of grey buttons: the chosen ones lie in, the others stand out, and nothing lights up under the pointer."""
        font, count = self.font(), len(self._items)
        for index, item in enumerate(self._items):
            x0, x1 = round(width * index / count), round(width * (index + 1) / count)
            marked = self._focused and self.enabled and index == self._cursor
            side = "all" if count == 1 else "left" if index == 0 else "right" if index == count - 1 else "none"
            press.classic_button(self, x0, 0, x1, height, palette, latched=item in self._chosen, marked=marked, corners=side,
                                 tags="ring" if marked else "")
            shown = ctl.fit_text(font, item, int(x1 - x0 - 2 * self.px(6)))
            self.create_text((x0 + x1) / 2, height / 2, text=shown, font=font, fill=self.ink(palette))


class LinkLabel(ctl.Control):
    """Text that looks and works like a link: underlined on hover, a hand cursor, Tab focus and Enter or
    Space to follow it. ``url`` may be empty or an http, https or mailto address."""

    default_size = (160, 24)
    on_click: Callable[[str], Any] | None = None
    opener: Callable[[str], Any] = staticmethod(webbrowser.open)  # type: ignore[assignment]

    def __init__(self, master: tk.Misc, text: str = "Link", url: str = "", state: str = "normal", **options: Any) -> None:
        self.text = str(text)
        options.setdefault("width", look.font(master, "TkDefaultFont").measure(self.text) + 2 * look.px(master, 3))
        self._url = ""
        self._hover = False
        self.url = url
        super().__init__(master, state=state, **options)
        self.listen("<Enter>", lambda _e: self._set_hover(True))
        self.listen("<Leave>", lambda _e: self._set_hover(False))
        self.listen("<ButtonRelease-1>", self._click)
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            self.listen(key, self._key)
        self._set_cursor()

    @property
    def url(self) -> str:
        return self._url

    @url.setter
    def url(self, url: str) -> None:
        if url and not ctl.safe_url(url):
            raise ValueError(f"a link opens only http, https or mailto addresses, not {url!r}")
        self._url = url
        if getattr(self, "_job", 0) != 0:
            self.invalidate()

    def configure(self, cnf: Any = None, **options: Any) -> Any:  # type: ignore[override]
        result = super().configure(cnf, **options)
        if "state" in options or (isinstance(cnf, dict) and "state" in cnf):
            self._set_cursor()
        return result

    config = configure  # type: ignore[assignment]

    def _set_cursor(self) -> None:
        super().configure(cursor="hand2" if self.enabled else "")

    def _set_hover(self, hover: bool) -> None:
        if hover != self._hover:
            self._hover = hover
            self.invalidate()

    def activate(self) -> None:
        """Follow the link: call ``on_click(url)`` when there is a handler, else open the address."""
        if not self.enabled:
            return
        if self.on_click is not None:
            self.on_click(self._url)
        elif self._url:
            try:
                self.opener(self._url)
            except Exception:  # noqa: BLE001 - a browser that cannot start is reported like any handler error
                self._root().report_callback_exception(*sys.exc_info())

    def _click(self, event: tk.Event) -> None:
        if 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
            self.activate()

    def _key(self, _event: tk.Event) -> str:
        self.activate()
        return "break"

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        font = self.font()
        colour = palette["accent"] if self.enabled else palette["text_disabled"]
        pad = self.px(3)
        shown = ctl.fit_text(font, self.text, max(0, width - 2 * pad))
        self.create_text(pad, height / 2, text=shown, anchor="w", font=font, fill=colour)
        measured = font.measure(shown)
        if self._hover and self.enabled:
            base = height / 2 + font.metrics("ascent") / 2 + self.px(1)
            self.create_line(pad, base, pad + measured, base, fill=colour, width=self.px(1))
        self.ring(1, 1, min(width - 1, pad * 2 + measured), height - 1, palette, 3)
