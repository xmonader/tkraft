"""InfoBar, HeaderBar, Revealer and Flyout. Standard library only.

    bar = InfoBar(page, "No connection", kind="danger", actions=["Retry"], on_response=answer)
    bar.show()                                    # at the top of the page; answer("Retry") or answer("close")
    head = HeaderBar(window, "Photos", "12 albums"); head.pack(fill="x")
    head.pack_start(IconButton(head, "arrow_left", back)); head.pack_end(Button(head, "Share", share))
    more = Revealer(page, direction="down", duration=200); Label(more.body, text="Details").pack(); more.reveal()
    panel = Flyout(button); Label(panel.body, text="Zoom").pack(); button.command = panel.toggle

``InfoBar`` is a strip that says one thing about the page. Its action buttons and its cross deliver a response: it is
kept in ``response``, ``<<Response>>`` is raised and ``on_response(response)`` runs. An action leaves the bar where it
is; the cross, and Escape while the keyboard is in the bar, hide it and respond ``close``. ``hide()`` and ``show()``
work with pack, grid and place. ``show()`` puts a bar that was never placed, or whose frame has been destroyed, at the
top of its page with pack; on a page that uses grid it raises ``ValueError``, so grid the bar there first.

``HeaderBar`` keeps its title in the middle. When the controls leave no room there it moves the title aside, and when
that is not enough either it cuts it with an ellipsis. Make the controls with the bar as their master.

``Revealer`` slides ``body`` in and out. ``direction`` is the way the content moves as it comes in. It finishes at once
when ``duration`` is 0 or the widget cannot be seen. Each finished change raises ``<<Done>>`` and runs
``on_done(revealed)``. A hidden revealer keeps one pixel along the way it slides: Tk gives a frame no size of zero.

``Flyout`` is a ``Popover`` without an arrow that opens below its control, or above where the screen has no room below.
Escape, a click elsewhere and the control going away (hidden or destroyed) close it, which raises ``<<Closed>>`` and runs
``on_close``.
"""

from __future__ import annotations

import sys
import time
import tkinter as tk
from collections.abc import Callable, Sequence
from typing import Any

from . import ctl as ctl
from . import look as look
from .popover import Popover
from .press import Button, Drawn, IconButton, Option, handler, one_of, words

KINDS = ("info", "success", "warning", "danger")
MARKS = {"info": "info", "success": "check", "warning": "warning", "danger": "error"}
DIRECTIONS = ("down", "up", "left", "right")
FLYOUT_SIDES = ("bottom", "top")
CLOSE = "close"
FRAME_MS = 16
MAX_MS = 10000
TITLE_WIDTH = 320  # the most of a long title that a header bar asks room for, in design pixels


def _actions(actions: Any) -> list[tuple[str, str]]:
    """Actions as (response, label): each is a text that serves as both, or such a pair."""
    if isinstance(actions, str) or not isinstance(actions, Sequence):
        raise ValueError(f"actions must be a list of labels or (response, label) pairs, not {actions!r}")
    found: list[tuple[str, str]] = []
    for action in actions:
        pair = (action, action) if isinstance(action, str) else action
        if not (isinstance(pair, (tuple, list)) and len(pair) == 2 and all(isinstance(part, str) and part for part in pair)):
            raise ValueError(f"actions must hold labels or (response, label) pairs, not {action!r}")
        if pair[0] == CLOSE or pair[0] in [response for response, _label in found]:
            raise ValueError(f"actions must have different responses, none of them {CLOSE!r}: {pair[0]!r}")
        found.append((pair[0], pair[1]))
    return found


class InfoBar(Drawn):
    """A strip across the top of a page with an icon, a message, buttons and a cross. See the module text."""

    focusable = False
    message = Option(words)
    kind = Option(one_of(*KINDS))
    on_response = Option(handler)

    def __init__(self, master: tk.Misc, message: str = "", kind: str = "info", actions: Sequence[str | tuple[str, str]] = (),
                 closable: bool = True, on_response: Callable[[str], Any] | None = None, state: str = "normal", **options: Any) -> None:
        self.message, self.kind, self.on_response = message, kind, on_response
        wanted = _actions(actions)
        self.response = ""
        self.action_buttons: dict[str, Button] = {}
        self.close_button: IconButton | None = None
        self._kept: tuple[str, dict[str, Any], list[tk.Misc]] | None = None  # where it was when it was hidden
        super().__init__(master, state=state, **options)
        for response, label in wanted:
            self.action_buttons[response] = Button(self, label, lambda response=response: self.respond(response), size="sm", state=state)
        if closable:
            self.close_button = IconButton(self, CLOSE, lambda: self.respond(CLOSE), size="sm", state=state)
        for part in (self, *self._children()):
            part.bind("<Escape>", self._escape, add="+")
        self._fit()

    def _children(self) -> list[Button | IconButton]:
        return [*self.action_buttons.values(), *([self.close_button] if self.close_button is not None else [])]

    def _apply_enabled(self) -> None:
        for child in self._children():
            child.configure(state=self.state)

    def _escape(self, _event: tk.Event) -> str | None:
        if self.close_button is None or not self.enabled:
            return None
        self.respond(CLOSE)
        return "break"

    def respond(self, response: str) -> None:
        """Deliver ``response``, as its button does: the response of an action, or ``close``, which also hides the bar."""
        if response != CLOSE and response not in self.action_buttons:
            raise ValueError(f"response must be {CLOSE!r} or one of the actions, not {response!r}")
        if not self.enabled:
            return
        self.response = response
        if response == CLOSE:
            self.hide()
        self.event_generate("<<Response>>")
        if self.on_response is not None and look.alive(self):
            self.on_response(response)  # last: it may destroy the bar

    # -- showing and hiding ----------------------------------------------------------------------------

    @property
    def shown(self) -> bool:
        """Whether a geometry manager holds the bar."""
        return bool(self.winfo_manager())

    def hide(self) -> None:
        manager = self.winfo_manager()
        if manager and f"{self.tk.call('focus')}.".startswith(f"{self}."):
            self.winfo_toplevel().focus_set()  # a hidden button would still answer Space
        if manager == "pack":
            info = dict(self.pack_info())
            slaves = info["in"].pack_slaves()
            self._kept = manager, info, slaves[slaves.index(self) + 1:]
            self.pack_forget()
        elif manager == "grid":
            self._kept = manager, {}, []
            self.grid_remove()
        elif manager == "place":
            self._kept = manager, {name: value for name, value in self.place_info().items() if value != ""}, []
            self.place_forget()

    def show(self) -> None:
        if self.shown:
            return
        if self._kept is not None and "in" in self._kept[1] and not look.alive(self._kept[1]["in"]):
            self._kept = None  # the frame it was in is gone
        if self._kept is None:
            if self.master.grid_slaves():
                raise ValueError("InfoBar cannot choose a row on a page that uses grid: grid the bar first")
            packed = self.master.pack_slaves()
            self.pack(side="top", fill="x", **({"before": packed[0]} if packed else {}))
            return
        manager, info, after = self._kept
        if manager == "grid":
            self.grid()
        elif manager == "place":
            self.place(**info)
        else:
            follower = next((w for w in after if look.alive(w) and w.winfo_manager() == "pack" and w.pack_info()["in"] is info["in"]), None)
            self.pack(**info, **({"before": follower} if follower is not None else {}))

    # -- drawing ---------------------------------------------------------------------------------------

    def _layout(self, width: int) -> tuple[int, int, int]:
        """Where the message starts, how wide it may be and how tall it is."""
        left = self.px(14) + self.px(18) + self.px(10)
        right = self.px(14) + sum(int(child.cget("width")) + self.px(8) for child in self._children())
        room = max(self.px(40), width - left - right)
        return left, room, self.text_height(self.message, self.font(), room) if self.message else 0

    def natural(self, width: int) -> tuple[int, int]:
        wide = self.px(420)
        _left, _room, text = self._layout(width or wide)
        tallest = max((int(child.cget("height")) for child in self._children()), default=0)
        return wide, max(self.px(44), text + 2 * self.px(12), tallest + 2 * self.px(8))

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        colour = palette["accent" if self.kind == "info" else self.kind] if self.enabled else palette["text_disabled"]
        if self.classic:  # a raised grey panel; the kind shows in the colour of the mark
            self.inside = palette["window"]
            self.round_rect(0, 0, width, height, 0, fill=self.inside, relief="raised", tags="face")
        else:
            self.inside = look.blend(self, palette["surface"], colour, 0.13 if self.dark else 0.07)
            self.create_rectangle(0, 0, width, height, fill=self.inside, width=0, tags="face")
            line = look.blend(self, palette["surface"], colour, 0.32)
            self.create_rectangle(0, height - self.px(1), width, height, fill=line, width=0)
        left, room, _text = self._layout(width)
        self.picture(MARKS[self.kind], self.px(14) + self.px(9), height / 2, self.px(18), colour)
        if self.message:
            self.create_text(left, height / 2, text=self.message, font=self.font(), fill=self.ink(palette), width=room, anchor="w")
        right = width - self.px(8)
        for child in reversed(self._children()):
            child.place(x=right, y=height / 2, anchor="e")
            child.invalidate()  # it stands on the new colour
            right -= int(child.cget("width")) + self.px(8)


class HeaderBar(Drawn):
    """A title with a subtitle in the middle and controls at both ends. See the module text."""

    focusable = False
    title = Option(words)
    subtitle = Option(words)

    def __init__(self, master: tk.Misc, title: str = "", subtitle: str = "", state: str = "normal", **options: Any) -> None:
        self.title, self.subtitle = title, subtitle
        self.start: list[tk.Widget] = []
        self.end: list[tk.Widget] = []  # the first one is at the far end
        self._bound: dict[tk.Widget, tuple[str, str]] = {}
        super().__init__(master, state=state, **options)

    def pack_start(self, widget: tk.Widget) -> None:
        """Put a control after those at the start."""
        self._add(widget, self.start)

    def pack_end(self, widget: tk.Widget) -> None:
        """Put a control before those at the end: the first one added is the last one seen."""
        self._add(widget, self.end)

    def _add(self, widget: tk.Widget, side: list[tk.Widget]) -> None:
        if not isinstance(widget, tk.Widget) or widget.master is not self or widget in (*self.start, *self.end):
            raise ValueError(f"widget must be a widget made with this header bar as its master and not yet in it, not {widget!r}")
        side.append(widget)
        self._bound[widget] = (widget.bind("<Configure>", lambda _event: self.invalidate(), add="+"),
                               widget.bind("<Destroy>", lambda event, gone=widget: self._drop(gone) if event.widget is gone else None, add="+"))
        for part in (*self.start, *reversed(self.end)):
            tk.Misc.tkraise(part)  # Tab goes the way the eye does
        self.invalidate()

    def _drop(self, widget: tk.Widget) -> None:
        self.start = [part for part in self.start if part is not widget]
        self.end = [part for part in self.end if part is not widget]
        self._bound.pop(widget, None)
        self.invalidate()

    def remove(self, widget: tk.Widget) -> None:
        """Take a control out of the bar; it is not destroyed."""
        if widget not in self._bound:
            raise ValueError(f"widget must be one that is in the header bar, not {widget!r}")
        configured, destroyed = self._bound[widget]
        look.unbind(widget, "<Configure>", configured)
        look.unbind(widget, "<Destroy>", destroyed)
        widget.place_forget()
        self._drop(widget)

    def _taken(self, side: list[tk.Widget]) -> int:
        return sum(part.winfo_reqwidth() + self.px(6) for part in side)

    def _fonts(self) -> list[tuple[str, str, Any]]:
        lines = (("title", self.title, self.font(1.0, "bold")), ("subtitle", self.subtitle, self.font(0.85)))
        return [line for line in lines if line[1]]

    def natural(self, width: int) -> tuple[int, int]:
        lines = self._fonts()
        text = min(self.px(TITLE_WIDTH), max((font.measure(words_) for _tag, words_, font in lines), default=0))
        wide = text + 2 * max(self._taken(self.start), self._taken(self.end)) + 4 * self.px(8)
        tallest = max((part.winfo_reqheight() for part in (*self.start, *self.end)), default=0)
        high = sum(font.metrics("linespace") for _tag, _words, font in lines)
        return wide, max(self.px(46), tallest + 2 * self.px(6), high + 2 * self.px(4))

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        gap, edge = self.px(8), self.px(8)
        if self.classic:
            self.inside = palette["window"]
            self.round_rect(0, 0, width, height, 0, fill=self.inside, relief="raised")
        else:
            self.inside = palette["surface"]
            self.create_rectangle(0, 0, width, height, fill=self.inside, width=0)
            self.create_rectangle(0, height - self.px(1), width, height, fill=palette["border"], width=0)
        left = edge
        for part in self.start:
            part.place(x=left, y=height / 2, anchor="w")
            left += part.winfo_reqwidth() + self.px(6)
        right = width - edge
        for part in self.end:
            part.place(x=right, y=height / 2, anchor="e")
            right -= part.winfo_reqwidth() + self.px(6)
        for part in (*self.start, *self.end):
            if isinstance(part, ctl.Control):
                part.invalidate()  # it stands on the colour of the bar
        lines = self._fonts()
        low, high = left + (gap if self.start else 0), right - (gap if self.end else 0)
        shown = [(tag, ctl.fit_text(font, words_, high - low), font) for tag, words_, font in lines]
        wide = max((font.measure(text) for _tag, text, font in shown), default=0)
        centre = max(low + wide / 2, min(width / 2, high - wide / 2))
        top = (height - sum(font.metrics("linespace") for _tag, _text, font in shown)) / 2
        for tag, text, font in shown:
            if text:
                role = "text" if tag == "title" else "text_muted"
                self.create_text(centre, top, text=text, font=font, fill=self.ink(palette, role), anchor="n", tags=tag)
            top += font.metrics("linespace")


class Revealer(tk.Frame):
    """Slides ``body``, which holds the content, in and out of sight. See the module text."""

    on_done: Callable[[bool], Any] | None = None

    def __init__(self, master: tk.Misc, direction: str = "down", duration: int = 200, revealed: bool = False,
                 variable: tk.Variable | None = None, on_done: Callable[[bool], Any] | None = None, **options: Any) -> None:
        if direction not in DIRECTIONS:
            raise ValueError(f"direction must be one of {', '.join(DIRECTIONS)}, not {direction!r}")
        self.direction = direction
        self.duration = ctl.whole(duration, "duration", 0, MAX_MS)
        self.on_done = handler(on_done, "on_done")
        if variable is not None and not isinstance(variable, tk.Variable):
            raise ValueError(f"variable must be a tkinter variable or None, not {variable!r}")
        options.setdefault("borderwidth", 0)
        options.setdefault("highlightthickness", 0)
        self._own_background = "background" in options or "bg" in options
        super().__init__(master, **options)
        self.body = tk.Frame(self, borderwidth=0, highlightthickness=0)
        self.variable = variable
        self._revealed = bool(revealed) if variable is None else ctl.truthy(self.getvar(str(variable)))
        self._fraction = 1.0 if self._revealed else 0.0
        self._job: str | None = None
        self._from = self._began = self._lasts = 0.0
        self._settle()
        self.bind("<Destroy>", lambda event: self._stop() if event.widget is self else None, add="+")
        if variable is None:
            self.variable = None
        else:
            variable.set(self._revealed)
            look.trace(self, variable, lambda: self.reveal(ctl.truthy(self.getvar(str(variable)))))
        look.follow(self, self._restyle)
        self._restyle()

    def _restyle(self) -> None:
        colour = look.behind(self)
        for part in (self.body,) if self._own_background else (self, self.body):
            part.configure(background=str(self.cget("background")) if self._own_background else colour)

    @property
    def revealed(self) -> bool:
        """Whether the content is shown, or on its way in."""
        return self._revealed

    @revealed.setter
    def revealed(self, revealed: Any) -> None:
        self.reveal(ctl.truthy(revealed))

    @property
    def animating(self) -> bool:
        return self._job is not None

    def toggle(self) -> None:
        self.reveal(not self._revealed)

    def conceal(self) -> None:
        self.reveal(False)

    def reveal(self, revealed: bool = True) -> None:
        """Slide the content in, or out with False. A change that is under way turns back from where it is."""
        revealed = bool(revealed)
        if revealed == self._revealed:
            return
        self._revealed = revealed
        if self.variable is not None and ctl.truthy(self.getvar(str(self.variable))) != revealed:
            self.variable.set(revealed)
        self._stop()
        if not revealed:
            self._let_go_of_focus()
        if not self.duration or not self.winfo_viewable():
            self._finish()
            return
        self._from, self._began = self._fraction, time.monotonic()
        self._lasts = self.duration / 1000 * abs((1.0 if revealed else 0.0) - self._fraction)
        self.pack_propagate(False)
        self.body.pack_forget()
        self._slide()
        self._job = look.later(self, self._tick, FRAME_MS)

    def _let_go_of_focus(self) -> None:
        focus = str(self.tk.call("focus"))
        if f"{focus}.".startswith(f"{self.body}."):
            self.winfo_toplevel().focus_set()

    def _stop(self) -> None:
        if self._job is not None:
            look.cancel_later(self, self._job)
            self._job = None

    def _tick(self) -> None:
        self._job = None
        part = min(1.0, (time.monotonic() - self._began) / self._lasts) if self._lasts > 0 else 1.0
        target = 1.0 if self._revealed else 0.0
        self._fraction = self._from + (target - self._from) * (1 - (1 - part) ** 3)  # fast at first, gentle at the end
        if part >= 1.0:
            self._finish()
            return
        self._slide()
        self._job = look.later(self, self._tick, FRAME_MS)

    def _slide(self) -> None:
        """Size the frame for the present fraction and put the content where it has got to."""
        wide, high = self.body.winfo_reqwidth(), self.body.winfo_reqheight()
        if self.direction in ("down", "up"):
            now = max(1, round(high * self._fraction))
            self.configure(width=wide, height=now)
            self.body.place(x=0, y=now - high if self.direction == "down" else 0, relwidth=1, relheight=0, width=0, height=high)
        else:
            now = max(1, round(wide * self._fraction))
            self.configure(width=now, height=high)
            self.body.place(x=now - wide if self.direction == "right" else 0, y=0, relwidth=0, relheight=1, width=wide, height=0)

    def _settle(self) -> None:
        """The state at rest. Shown, the content is packed so that the frame follows its size."""
        if self._revealed:
            self.body.place_forget()
            self.pack_propagate(True)
            self.body.pack(fill="both", expand=True)
            return
        upright = self.direction in ("down", "up")
        wide, high = (max(1, self.body.winfo_reqwidth()), 1) if upright else (1, max(1, self.body.winfo_reqheight()))
        self.pack_propagate(False)
        self.body.pack_forget()
        self.body.place_forget()
        self.configure(width=wide, height=high)

    def _finish(self) -> None:
        self._stop()
        self._fraction = 1.0 if self._revealed else 0.0
        self._settle()
        self.event_generate("<<Done>>")
        if self.on_done is not None and look.alive(self):
            self.on_done(self._revealed)


class Flyout(Popover):
    """A small panel below or above ``owner``. Put widgets in ``body``. See the module text."""

    def __init__(self, owner: tk.Misc, side: str = "bottom", padding: int = 8, state: str = "normal",
                 on_close: Callable[[], Any] | None = None) -> None:
        if side not in FLYOUT_SIDES:
            raise ValueError(f"side must be one of {', '.join(FLYOUT_SIDES)}, not {side!r}")
        ctl.check_state(state)
        handler(on_close, "on_close")
        super().__init__(owner, side=side, arrow=False, padding=padding)
        self._enabled = state == "normal"
        self.on_close = on_close

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self.close()

    def configure(self, cnf: Any = None, **options: Any) -> Any:  # type: ignore[override]
        if isinstance(cnf, dict):
            options, cnf = {**cnf, **options}, None
        if "state" in options:
            self.set_enabled(ctl.check_state(options.pop("state")) == "normal")
            if not options:
                return None
        if isinstance(cnf, str) and cnf.lstrip("-") == "state":
            return ("state", "state", "State", "normal", self.cget("state"))
        return super().configure(cnf, **options)

    config = configure  # type: ignore[assignment]

    def cget(self, key: str) -> Any:
        if key.lstrip("-") == "state":
            return "normal" if self._enabled else "disabled"
        return super().cget(key)

    def __getitem__(self, key: str) -> Any:  # tkinter binds this to its own cget
        return self.cget(key)

    def open(self, at: tuple[int, int] | None = None) -> None:
        if self._enabled:
            super().open(at)

    def close(self) -> None:
        was = self.is_open
        super().close()
        if was and look.alive(self):
            self.event_generate("<<Closed>>")

    def destroy(self) -> None:
        """Close first when open. tkinter destroys a child through this method before its master, while the window can
        still raise ``<<Closed>>``; Tk drops an event sent from ``<Destroy>``."""
        if self.is_open:
            try:
                self.close()
            except Exception:  # raised by on_close: report it, or the control would be left half destroyed
                self._root().report_callback_exception(*sys.exc_info())  # type: ignore[union-attr]
        super().destroy()


__all__ = ["Flyout", "HeaderBar", "InfoBar", "Revealer"]
