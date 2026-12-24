"""DomainSpinner and ScrollBar, drawn controls that step through values and positions. Standard library only.

    DomainSpinner(parent, ["Low", "Medium", "High"], value="Medium", wrap=True)
    DomainSpinner(parent, months, show=lambda month: month.name)     # any objects, shown as text
    bar = ScrollBar(parent, command=text.yview)                      # the scroll bar of a Tk widget
    text.configure(yscrollcommand=bar.set)
    ScrollBar(parent, orient="horizontal", page=0.25, variable=position)     # a value control

A ``DomainSpinner`` is a field with an up and a down button. Up goes to the next value in the list, as in
``tkinter.Spinbox``. Keys: Up and Down by one, Page Up and Page Down by ten, Home and End to the first and last
value; the wheel moves by one, and a held button repeats. Typing jumps to the first value that starts with what
was typed (case is ignored); after a pause, or a move by key, typing starts over. ``value`` is one of ``values``,
or None while there are none. ``variable`` (a StringVar) holds the shown text and is kept in step both ways.
``show`` is called when the values are given: assign ``values`` again after an object changes its name.

A ``ScrollBar`` speaks the protocol of Tk scroll bars: ``set(first, last)`` shows the visible part, and
``command`` receives ``("moveto", fraction)`` or ``("scroll", n, "units" or "pages")``. With a command the thumb
moves when the widget reports back through ``set``. Without one the bar moves itself: ``value`` is where the
visible part starts, from 0 to ``1 - page``, one unit is ``step`` and one page is ``page``. ``variable`` (a
DoubleVar or StringVar) is kept in step with ``value``. The classic styles have an arrow button at each end; the
modern style has none. A click in the trough moves by a page. The bar takes the keyboard with Tab and leaves the
focus where it is when clicked: arrows move by one unit, Page Up and Page Down by a page, Home and End to the ends.

Both report changes of ``value`` through ``on_change(value)`` and ``watch(callback)``.
"""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable, Iterable
from typing import Any

from . import ctl as ctl
from . import look as look
from . import paint as paint
from . import press as press
from .press import Option, Pressable, Ticker
from .sliders import ORIENTS

REPEAT_AFTER_MS = 400
REPEAT_MS = 70
TYPE_PAUSE = 1.0  # seconds without a key after which typing starts over
PAGE_VALUES = 10
THICK_CLASSIC, THICK_MODERN = 16, 12  # design pixels across a scroll bar
THUMB_MIN = 16
WHEEL_UNITS = 3
FULL = 0.9999  # a visible part this large leaves nothing to scroll
_UNSET: Any = object()


def _triangle(control: ctl.Control, way: str, cx: float, cy: float, colour: str) -> None:
    """An arrow head: filled in the classic styles, an open chevron in the modern one."""
    if not control.classic:
        control.chevron(cx, cy, colour, way, 3.5)
        return
    reach, deep = control.px(4), control.px(4)
    wide, high = (reach * 2, deep) if way in ("up", "down") else (deep, reach * 2)
    points = {
        "up": [(0, deep), (reach, 0), (reach * 2, deep)], "down": [(0, 0), (reach * 2, 0), (reach, deep)],
        "left": [(deep, 0), (0, reach), (deep, reach * 2)], "right": [(0, 0), (deep, reach), (0, reach * 2)],
    }[way]
    control.stamp(paint.polygon(control, wide, high, points, fill=colour), cx - wide / 2, cy - high / 2)


class _Repeating(Pressable):
    """A control whose held part acts again and again. A subclass says ``_repeat_part()``."""

    def __init__(self, master: tk.Misc, state: str = "normal", **options: Any) -> None:
        super().__init__(master, state=state, **options)
        self._repeat = Ticker(self, REPEAT_AFTER_MS, self._again)
        self._watch = Ticker(self, REPEAT_MS, self._watch_grab)  # also runs while a step is busy in a dialog

    def press(self, part: str) -> None:
        """A part acts when the button goes down, not when it comes up."""

    def _repeat_part(self) -> None:
        raise NotImplementedError

    def _again(self) -> bool:
        if not self.held:
            return False
        self._repeat.interval = REPEAT_MS
        self._repeat_part()
        return True

    def _start_repeating(self) -> None:
        self._repeat.interval = REPEAT_AFTER_MS
        self._repeat.start()
        self._watch.interval = REPEAT_MS
        self._watch.start()

    def _stop_repeating(self) -> None:
        self._repeat.stop()
        self._watch.stop()

    def _watch_grab(self) -> bool:
        """Let go when another window takes the grab: the button release goes there and never comes here."""
        if not self.held:
            return False
        grab = str(self.tk.call("grab", "current", self))
        if not grab or f"{self}.".startswith(f"{grab.rstrip('.')}."):  # none, or this control or a parent of it
            return True
        self._let_go()
        return False

    def _let_go(self) -> None:
        self.held = ""
        self._stop_repeating()
        self.invalidate()

    def _pointer_moved(self, event: tk.Event) -> None:
        if self.held and not int(event.state) & 0x100:  # button 1 is up: the release was lost
            self._let_go()
        super()._pointer_moved(event)

    def _pointer_released(self, event: tk.Event) -> None:
        self._stop_repeating()
        super()._pointer_released(event)

    def _apply_enabled(self) -> None:
        super()._apply_enabled()
        if not self.enabled:
            self._stop_repeating()


# -- domain spinner ---------------------------------------------------------------------------------


def _as_values(value: Any, name: str) -> tuple[Any, ...]:
    if isinstance(value, (str, bytes)):
        raise TypeError(f"{name} must be a list of values, not the text {value!r}")
    try:
        return tuple(value)
    except TypeError:
        raise TypeError(f"{name} must be a list of values, not {value!r}") from None


class _Values(Option):
    """``values``: replacing them keeps the chosen value when it is still there."""

    def __set__(self, widget: Any, value: Any) -> None:
        widget._replace(self.check(value, self.name))

    def store(self, widget: Any, value: Any) -> None:
        widget._replace(value)


class DomainSpinner(_Repeating):
    """A field that steps through a list of values. See the module text."""

    values = _Values(_as_values)
    wrap = Option(press.flag)

    def __init__(self, master: tk.Misc, values: Iterable[Any] = (), value: Any = _UNSET, show: Callable[[Any], str] = str,
                 wrap: bool = False, variable: tk.Variable | None = None, state: str = "normal", **options: Any) -> None:
        if not callable(show):
            raise TypeError(f"show must be a function, not {show!r}")
        if variable is not None and not isinstance(variable, tk.StringVar):
            raise TypeError(f"variable must be a StringVar, not {variable!r}")
        self._show, self._variable = show, variable
        chosen = _as_values(values, "values")
        self._texts = self._texts_of(chosen)
        self.__dict__["_option_values"] = chosen
        self._version = 0
        self._widths: tuple[Any, int] = (None, 0)
        self._typed, self._typed_at = "", 0.0
        self.wrap = wrap
        self._index = 0 if chosen else -1
        if value is not _UNSET:
            self._index = self._require(value)
        if variable is not None:
            text = variable.get()
            if text in self._texts:
                if self._index < 0 or self._texts[self._index] != text:
                    self._index = self._texts.index(text)
            elif not text and self._index >= 0:
                variable.set(self._texts[self._index])
        super().__init__(master, state=state, **options)
        for sequence, steps in (("<Up>", 1), ("<Down>", -1), ("<Prior>", PAGE_VALUES), ("<Next>", -PAGE_VALUES)):
            self.listen(sequence, lambda _event, steps=steps: self._key_move(steps))
        self.listen("<Home>", lambda _event: self._key_end(first=True))
        self.listen("<End>", lambda _event: self._key_end(first=False))
        self.listen("<KeyPress>", self._key_typed)
        self.listen("<BackSpace>", self._key_erase)
        self.listen("<Escape>", self._key_forget)
        self.listen("<FocusOut>", lambda _event: self._forget_typing())
        self.listen("<MouseWheel>", lambda event: self._key_move(1 if event.delta > 0 else -1))
        self.listen("<Button-4>", lambda _event: self._key_move(1))
        self.listen("<Button-5>", lambda _event: self._key_move(-1))
        if variable is not None:
            look.trace(self, variable, self._from_variable)

    # -- value --------------------------------------------------------------------------------------

    @property
    def value(self) -> Any:
        return self.values[self._index] if self._index >= 0 else None

    @value.setter
    def value(self, value: Any) -> None:
        self._go(self._require(value))

    @property
    def variable(self) -> tk.Variable | None:
        return self._variable

    def _texts_of(self, values: tuple[Any, ...]) -> list[str]:
        texts = [self._show(value) for value in values]
        for text in texts:
            if not isinstance(text, str):
                raise TypeError(f"show must return text, not {text!r}")
        return texts

    def _find(self, value: Any) -> int:
        return next((index for index, item in enumerate(self.values) if item is value or item == value), -1)

    def _require(self, value: Any) -> int:
        index = self._find(value)
        if index < 0:
            raise ValueError(f"value {value!r} is not one of the values")
        return index

    def _go(self, index: int) -> None:
        """Choose the value at ``index`` and tell whoever listens."""
        old = self.value
        self._index = index
        self._announce(old)

    def _announce(self, old: Any) -> None:
        index = self._index
        text = self._texts[index] if index >= 0 else ""
        if self._variable is not None and self._variable.get() != text:
            self._variable.set(text)
        self.invalidate()
        if self._index != index:
            return  # another trace corrected the variable, and ``_from_variable`` has reported that
        new = self.value
        if new is not old and new != old:
            self._changed()

    def _replace(self, values: tuple[Any, ...]) -> None:
        texts = self._texts_of(values)  # before anything changes: ``show`` may refuse one
        old, had = self.value, self._index >= 0
        self.__dict__["_option_values"], self._texts = values, texts
        self._version += 1
        self._forget_typing()
        index = self._find(old) if had else -1
        if index < 0:
            wanted = self._variable.get() if self._variable is not None and not had else None
            index = texts.index(wanted) if wanted in texts else 0 if values else -1
        self._index = index
        self._option_changed("values")
        self._announce(old)

    def _from_variable(self) -> None:
        text = self._variable.get()  # type: ignore[union-attr]
        if (self._index >= 0 and self._texts[self._index] == text) or text not in self._texts:
            return
        old = self.value
        self._index = self._texts.index(text)
        self.invalidate()
        if self.value is not old and self.value != old:
            self._changed()

    # -- moving -------------------------------------------------------------------------------------

    def can(self, part: str) -> bool:
        """Whether the ``up`` or ``down`` button has somewhere to go."""
        count = len(self.values)
        if not self.enabled or count < 2:
            return False
        return self.wrap or (self._index < count - 1 if part == "up" else self._index > 0)

    def _move(self, steps: int) -> None:
        count = len(self.values)
        if count:
            target = self._index + steps
            self._go(target % count if self.wrap else max(0, min(count - 1, target)))

    def _key_move(self, steps: int) -> str | None:
        if not self.enabled:
            return None  # the wheel may scroll what is behind it
        self._forget_typing()
        self._move(steps)
        return "break"

    def _key_end(self, first: bool) -> str | None:
        if not self.enabled:
            return None
        self._forget_typing()
        if self.values:
            self._go(0 if first else len(self.values) - 1)
        return "break"

    # -- typing -------------------------------------------------------------------------------------

    def _forget_typing(self) -> None:
        self._typed = ""

    def _key_typed(self, event: tk.Event) -> str | None:
        char = event.char
        if not self.enabled or len(char) != 1 or not char.isprintable() or int(event.state) & 0x0C:  # Control, Alt
            return None
        now = time.monotonic()
        if now - self._typed_at > TYPE_PAUSE:
            self._typed = ""
        if not self._typed and char == " ":
            return None
        self._typed, self._typed_at = self._typed + char, now
        self._jump()
        return "break"

    def _key_erase(self, _event: tk.Event) -> str | None:
        if not self.enabled or not self._typed:
            return None
        self._typed, self._typed_at = self._typed[:-1], time.monotonic()
        self._jump()
        return "break"

    def _key_forget(self, _event: tk.Event) -> str | None:
        if not self._typed:
            return None  # a dialog may close on Escape
        self._forget_typing()
        return "break"

    def _jump(self) -> None:
        wanted = self._typed.casefold()
        if not wanted:
            return
        found = next((index for index, text in enumerate(self._texts) if text.casefold().startswith(wanted)), -1)
        if found >= 0:
            self._go(found)

    # -- pointer ------------------------------------------------------------------------------------

    def _column(self) -> int:
        """How wide the two buttons are."""
        return self.px(22)

    def part_at(self, x: int, y: int) -> str:
        width, height = self.winfo_width(), self.winfo_height()
        if not (width - self._column() <= x < width and 0 <= y < height):
            return ""
        part = "up" if y < height / 2 else "down"
        return part if self.can(part) else ""

    def _step_held(self) -> None:
        self._forget_typing()
        self._move(1 if self.held == "up" else -1)

    def _repeat_part(self) -> None:
        if self.hot == self.held and self.can(self.held):
            self._step_held()

    def _pointer_pressed(self, event: tk.Event) -> None:
        super()._pointer_pressed(event)
        if self.held:
            self._start_repeating()
            self._step_held()

    def _pointer_released(self, event: tk.Event) -> None:
        super()._pointer_released(event)
        if look.alive(self):
            self._pointer_moved(event)  # the button may have reached its end

    # -- drawing ------------------------------------------------------------------------------------

    def natural(self, width: int) -> tuple[int, int]:
        font = self.font()
        key = (str(font), font.metrics("linespace"), self._version)
        if key != self._widths[0]:
            longest = sorted(self._texts, key=len, reverse=True)[:50]  # measuring thousands on each redraw is slow
            self._widths = (key, max((font.measure(text) for text in longest), default=0))
        high = max(self.px(34), font.metrics("linespace") + self.px(8))
        return max(self.px(120), self._widths[1] + self.px(22) + self._column()), high

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        fill = palette["surface"] if self.enabled else palette["surface_alt"]
        edge, thick = look.field_edge(self, palette, self._focused and self.enabled)
        if self.classic:
            edge = press.classic_line(self, edge, thick)
        self.round_rect(0, 0, width, height, self.px(8), fill=fill, outline=edge, width=thick, tags="ring" if self._focused else "",
                        relief="sunken")
        column, middle, inset = self._column(), height // 2, self.px(3)
        left = width - column
        for part, top, bottom in (("up", 0, middle), ("down", middle, height)):
            lit = self.hot == part and self.can(part)
            if self.classic:
                gap = press.classic_inset(self) + (round(thick) if edge else 0)
                high, low = max(top, gap), min(bottom, height - gap)
                press.classic_button(self, left, high, width - gap, low, palette, held=lit and self.held == part, corners="none")
                centre = (left + width - gap) / 2, (high + low) / 2
            else:
                if lit:
                    colour = palette["border"] if self.held == part else palette["surface_alt"]
                    self.round_rect(left, top + inset, width - inset, bottom - (inset if part == "down" else 0), self.px(5), fill=colour)
                centre = left + (column - inset) / 2, (top + bottom) / 2 + (1 if part == "up" else -1)
            _triangle(self, part, *centre, palette["text"] if self.can(part) else palette["text_disabled"])
        font = self.font()
        shown = ctl.fit_text(font, self._texts[self._index] if self._index >= 0 else "", left - self.px(14))
        self.create_text(self.px(10), height / 2, text=shown, font=font, fill=self.ink(palette), anchor="w")


# -- scroll bar -------------------------------------------------------------------------------------


def _fraction(value: Any, name: str, zero: bool = True) -> float:
    """``value`` as a float from 0 (or above 0) to 1."""
    found = ctl.number(value, name)
    if not (0 <= found <= 1) or (not zero and found == 0):
        raise ValueError(f"{name} must be {'from' if zero else 'above'} 0 {'to' if zero else 'and at most'} 1, not {value!r}")
    return found


class ScrollBar(_Repeating):
    """A horizontal or vertical scroll bar. See the module text."""

    command = Option(press.handler)

    def __init__(self, master: tk.Misc, orient: str = "vertical", command: Callable[..., Any] | None = None, value: float = 0.0,
                 page: float = 0.1, step: float | None = None, variable: tk.Variable | None = None, state: str = "normal",
                 **options: Any) -> None:
        if orient not in ORIENTS:
            raise ValueError(f"orient must be horizontal or vertical, not {orient!r}")
        if variable is not None and not isinstance(variable, (tk.DoubleVar, tk.StringVar)):
            raise TypeError(f"variable must be a DoubleVar or a StringVar, not {variable!r}")
        self.orient, self._variable, self.command = orient, variable, command
        self._size = _fraction(page, "page", zero=False)
        self._step = None if step is None else _fraction(step, "step", zero=False)
        self._first = self._fit_in(_fraction(value, "value"))
        if variable is not None:
            self._first = self._read(self._first)
        self._pointer = (0, 0)
        self._grab = (0, 0.0)  # where a drag began: the pointer and the value
        super().__init__(master, state=state, **options)
        for sequence, args in (
            ("<Up>", ("scroll", -1, "units")), ("<Left>", ("scroll", -1, "units")), ("<Down>", ("scroll", 1, "units")),
            ("<Right>", ("scroll", 1, "units")), ("<Prior>", ("scroll", -1, "pages")), ("<Next>", ("scroll", 1, "pages")),
            ("<Home>", ("moveto", 0.0)), ("<End>", ("moveto", 1.0)), ("<Button-4>", ("scroll", -WHEEL_UNITS, "units")),
            ("<Button-5>", ("scroll", WHEEL_UNITS, "units")),
        ):
            self.listen(sequence, lambda _event, args=args: self._user(*args))
        self.listen("<MouseWheel>", lambda event: self._user("scroll", -WHEEL_UNITS if event.delta > 0 else WHEEL_UNITS, "units"))
        if variable is not None:
            look.trace(self, variable, self._from_variable)

    # -- value --------------------------------------------------------------------------------------

    @property
    def value(self) -> float:
        return self._first

    @value.setter
    def value(self, value: float) -> None:
        first = self._fit_in(_fraction(value, "value"))
        if first != self._first:
            self._store(first, self._size)
            self._tell(first)

    @property
    def page(self) -> float:
        """The part of the content that shows, above 0 and at most 1."""
        return self._size

    @page.setter
    def page(self, page: float) -> None:
        size = _fraction(page, "page", zero=False)
        self._store(min(self._first, 1.0 - size), size)

    @property
    def variable(self) -> tk.Variable | None:
        return self._variable

    def set(self, first: float | str, last: float | str) -> None:
        """What a Tk widget calls as its ``xscrollcommand`` or ``yscrollcommand``."""
        ends = []
        for name, value in (("first", first), ("last", last)):
            try:
                ends.append(max(0.0, min(1.0, ctl.number(float(value), name))))
            except (TypeError, ValueError):
                raise ValueError(f"{name} must be a number, not {value!r}") from None
        if ends[0] > ends[1]:
            raise ValueError(f"first must not be past last: {first!r}, {last!r}")
        self._store(ends[0], ends[1] - ends[0])

    def get(self) -> tuple[float, float]:
        return self._first, min(1.0, self._first + self._size)

    def _fit_in(self, first: float) -> float:
        return round(max(0.0, min(first, 1.0 - self._size)), 12)

    def _store(self, first: float, size: float) -> None:
        moved, resized = first != self._first, size != self._size
        if not (moved or resized):
            return
        self._first, self._size = first, size
        self.invalidate()
        if moved:
            if self._variable is not None:
                self._variable.set(first)
            self._changed()

    def _tell(self, first: float) -> None:
        if self.command is not None:
            self.command("moveto", first)

    def _read(self, fallback: float) -> float:
        try:
            return self._fit_in(ctl.number(float(self._variable.get()), "value"))  # type: ignore[union-attr]
        except (tk.TclError, ValueError):  # half typed text in an entry with the same variable
            return fallback

    def _from_variable(self) -> None:
        try:
            if float(self._variable.get()) == self._first:  # type: ignore[union-attr]
                return  # what ``_store`` wrote; rounding it would make it look new
        except (tk.TclError, ValueError):
            return  # half typed text
        first = self._read(self._first)
        if first != self._first:
            self._first = first
            self.invalidate()
            self._changed()
            self._tell(first)

    def _user(self, *args: Any) -> str | None:
        """What the user does with a key, the wheel or the mouse."""
        if not self.enabled or self._size >= FULL:
            return None
        if self.command is not None:
            self.command(*args)
        elif args[0] == "moveto":
            self._store(self._fit_in(args[1]), self._size)
        else:
            unit = self._size if args[2] == "pages" else self._step or self._size / 10
            self._store(self._fit_in(self._first + args[1] * unit), self._size)
        return "break"

    # -- geometry -----------------------------------------------------------------------------------

    def _extent(self) -> tuple[int, int]:
        """Length along the bar and thickness across it."""
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            width, height = int(self.cget("width")), int(self.cget("height"))
        return (height, width) if self.orient == "vertical" else (width, height)

    def _layout(self) -> tuple[int, int, int]:
        """How long each arrow button is (0 without them), and where the thumb starts and ends (equal: no thumb)."""
        length, thick = self._extent()
        arrow = min(thick, length // 2) if self.classic else 0
        span = length - 2 * arrow
        if self._size >= FULL or span <= 0:
            return arrow, arrow, arrow
        thumb = min(span, max(self.px(THUMB_MIN), round(span * self._size)))
        start = arrow + round((span - thumb) * min(1.0, self._first / (1.0 - self._size)))
        return arrow, start, start + thumb

    def part_at(self, x: int, y: int) -> str:
        """``back_arrow``, ``back`` (the trough), ``thumb``, ``forward`` or ``forward_arrow``; empty for nothing."""
        if not self.enabled or not (0 <= x < self.winfo_width() and 0 <= y < self.winfo_height()):
            return ""
        along, (length, _thick) = y if self.orient == "vertical" else x, self._extent()
        arrow, start, end = self._layout()
        if start == end:
            return ""  # nothing to scroll: the arrows rest too
        if along < arrow:
            return "back_arrow"
        if along >= length - arrow:
            return "forward_arrow"
        return "back" if along < start else "thumb" if along < end else "forward"

    # -- pointer ------------------------------------------------------------------------------------

    def _take_focus(self, _event: tk.Event) -> None:
        """A click leaves the focus in the view that is being scrolled."""

    def _set_hot(self, part: str) -> None:
        if part != self.hot:
            self.hot = part
            self.invalidate()

    def _act(self) -> None:
        way = -1 if self.held.startswith("back") else 1
        self._user("scroll", way, "units" if self.held.endswith("arrow") else "pages")

    def _repeat_part(self) -> None:
        if self.part_at(*self._pointer) == self.held:  # in the trough: until the thumb gets to the pointer
            self._act()

    def _pointer_pressed(self, event: tk.Event) -> None:
        self._pointer = (event.x, event.y)
        super()._pointer_pressed(event)
        if self.held == "thumb":
            self._grab = (event.y if self.orient == "vertical" else event.x, self._first)
        elif self.held:
            self._start_repeating()
            self._act()

    def _pointer_moved(self, event: tk.Event) -> None:
        self._pointer = (event.x, event.y)
        if self.held != "thumb":
            super()._pointer_moved(event)
            return
        arrow, start, end = self._layout()
        travel = self._extent()[0] - 2 * arrow - (end - start)
        if travel > 0:
            along = event.y if self.orient == "vertical" else event.x
            first = self._fit_in(self._grab[1] + (along - self._grab[0]) / travel * (1.0 - self._size))
            if first != self._first:
                self._user("moveto", first)

    def _pointer_released(self, event: tk.Event) -> None:
        super()._pointer_released(event)
        if look.alive(self):
            self._pointer_moved(event)

    # -- drawing ------------------------------------------------------------------------------------

    def natural(self, width: int) -> tuple[int, int]:
        thick, length = self.px(THICK_CLASSIC if self.classic else THICK_MODERN), self.px(60)
        return (thick, length) if self.orient == "vertical" else (length, thick)

    def _box(self, begin: int, stop: int, thick: int, inset: int = 0) -> tuple[int, int, int, int]:
        if self.orient == "vertical":
            return inset, begin, thick - inset, stop
        return begin, inset, stop, thick - inset

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        length, thick = self._extent()
        arrow, start, end = self._layout()
        if self.classic:
            self.round_rect(*self._box(arrow, length - arrow, thick), 0, fill=palette["surface_alt"], relief="sunken")
            if end > start:
                press.classic_button(self, *self._box(start, end, thick), palette, corners="none")
            ways = ("up", "down") if self.orient == "vertical" else ("left", "right")
            ink = palette["text"] if self.enabled and self._size < FULL else palette["text_disabled"]
            for part, way, begin in (("back_arrow", ways[0], 0), ("forward_arrow", ways[1], length - arrow)):
                box = self._box(begin, begin + arrow, thick)
                press.classic_button(self, *box, palette, held=self.held == part and self.hot == part, corners="none")
                _triangle(self, way, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, ink)
        else:
            self.round_rect(*self._box(0, length, thick), thick / 2, fill=palette["surface_alt"])
            if end > start:
                strength = 0.7 if self.held == "thumb" else 0.45 if self.hot == "thumb" else 0.15
                colour = self.faded(look.blend(self, palette["border"], palette["text_muted"], strength), palette)
                inset = self.px(2)
                self.round_rect(*self._box(start, end, thick, inset), (thick - 2 * inset) / 2, fill=colour)
        self.ring(0, 0, width, height, palette, radius=0 if self.classic else thick / 2)


__all__ = ["DomainSpinner", "ScrollBar"]
