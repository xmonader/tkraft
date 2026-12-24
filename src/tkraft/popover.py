"""A small panel with an arrow that points at a widget, and a guided tour made of them. Standard library only.

    panel = Popover(button, side="bottom")
    ttk.Label(panel.body, text="Share this file with").pack()
    ttk.Combobox(panel.body, values=people).pack()
    button.command = panel.toggle                 # opens and closes it
    panel.on_close = remember_choice

    Popover(canvas, side="right", at=(120, 40)).open()        # points at a place in the canvas

    tour = Tour(window, [Coachmark(search, "Search", "Find any file by its name."),
                         Coachmark(new_button, "New file", "Start from an empty page.", side="right")])
    tour.on_end = lambda finished: settings.set("tour_seen", True)
    tour.start()

A popover is made once and can be opened many times: ``body`` keeps its widgets while it is closed. It turns to another
side when the screen has no room, takes the keyboard, and gives it back when it closes. Escape, a click elsewhere,
moving the window, going to another program and hiding its owner close it. A list, menu or dialog that is opened from
inside the panel does not.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from . import ctl as ctl
from . import look as look
from . import navigation as navigation
from . import overlay as overlay
from . import paint as paint
from . import press as press

SIDES = ("bottom", "top", "right", "left")
OPPOSITE = {"bottom": "top", "top": "bottom", "right": "left", "left": "right"}
RADIUS = 12
SHADOW = 3
ARROW = 8  # how far the arrow stands out; its foot is twice as wide
GAP = 2  # between the arrow and what it points at
FETCH_MS = (0, 60, 200)  # a window manager hands the keyboard to the main window a moment after a list has closed
AWAY_MS = 300  # how long no window of the program has the keyboard before a popover takes it that the user went elsewhere
TEXT_WIDTH = 280  # of a step of a tour


def _inside(path: str, widget: tk.Misc) -> bool:
    return f"{path}.".startswith(f"{widget}.")


def _in_sight(widget: tk.Misc) -> bool:
    """Whether some of the widget can be seen: it is mapped and not scrolled out of view."""
    if not look.alive(widget) or not widget.winfo_viewable():
        return False
    left, top = widget.winfo_rootx(), widget.winfo_rooty()
    right, bottom, parent = left + widget.winfo_width(), top + widget.winfo_height(), widget
    while parent is not parent.winfo_toplevel():
        parent = parent.nametowidget(parent.winfo_parent())
        left, top = max(left, parent.winfo_rootx()), max(top, parent.winfo_rooty())
        right, bottom = min(right, parent.winfo_rootx() + parent.winfo_width()), min(bottom, parent.winfo_rooty() + parent.winfo_height())
    return right > left and bottom > top


def _side(value: Any) -> str:
    if value not in SIDES:
        raise ValueError(f"side must be one of {', '.join(SIDES)}, not {value!r}")
    return str(value)


class _ArrowSheet(overlay.Sheet):
    """The panel with an arrow at ``at`` pixels along one of its sides. ``edge`` is that side ("" for no arrow)."""

    edge = ""
    at = 0

    @property
    def arrow(self) -> int:
        return look.px(self, ARROW)

    def margins(self, edge: str) -> dict[str, int]:
        """The room around the panel itself, for the shadow and the arrow."""
        return {side: max(self.pad, self.arrow) if side == edge else self.pad for side in SIDES}

    def point(self, edge: str, at: int) -> None:
        if (edge, at) != (self.edge, self.at):
            self.edge, self.at = edge, at
            self._draw()

    def _draw(self) -> None:
        width, height, room = self.winfo_width(), self.winfo_height(), self.margins(self.edge)
        wide, high = width - room["left"] - room["right"], height - room["top"] - room["bottom"]
        if self._skin is None or wide < 4 or high < 4:
            return
        fill, border, relief = self._skin
        line, classic = look.px(self, 1), overlay.classic(self)
        self._picture = paint.box(self, wide, high, look.px(self, self.radius), fill, "" if classic and relief else border, line, self.shadow,
                                  0.5 if overlay.is_dark(self, fill) else 0.2, relief=relief)
        self.delete("all")
        self.configure(background=look.colours(self)["window"])
        overlay.paint_behind(self, self._areas)
        self.create_image(room["left"] - self.pad, room["top"] - self.pad, image=self._picture, anchor="nw")
        if self.edge and not classic:  # a raised panel of the old desktops has no arrow; its room stays
            self._draw_arrow(room[self.edge], width, height, fill, border, line)

    def _draw_arrow(self, room: int, width: int, height: int, fill: str, border: str, line: int) -> None:
        """A triangle over the outline of the panel, so that the two become one shape."""
        long, across, deep = self.arrow, self.arrow * 2, self.arrow + line
        shape, sides = [(0.0, deep), (long, line * 0.7), (across, deep)], [(0.0, long + line / 2), (long, line * 0.7), (across, long + line / 2)]
        turn = {"top": lambda x, y: (x, y), "bottom": lambda x, y: (x, deep - y), "left": lambda x, y: (y, x), "right": lambda x, y: (deep - y, x)}[self.edge]
        size = (across, deep) if self.edge in ("top", "bottom") else (deep, across)
        self._arrow = [paint.polygon(self, *size, [turn(x, y) for x, y in shape], fill=fill),
                       paint.strokes(self, *size, [([turn(x, y) for x, y in sides], line, border)])]
        x = {"left": room - long, "right": width - room - line}.get(self.edge, self.at - long)
        y = {"top": room - long, "bottom": height - room - line}.get(self.edge, self.at - long)
        for picture in self._arrow:
            self.create_image(x, y, image=picture, anchor="nw")


class Popover(look.Popup):
    """A panel that points at ``owner``, or at the place ``at`` = (x, y) inside it. Put widgets in ``body``.

    ``side`` is where it opens when there is room. ``padding`` is the space around the content in design pixels.
    ``on_close`` runs each time it closes. It opens only while its owner can be seen: ``is_open`` tells."""

    on_close: Callable[[], Any] | None = None

    def __init__(self, owner: tk.Misc, side: str = "bottom", arrow: bool = True, at: tuple[int, int] | None = None, padding: int = 12) -> None:
        self.side, self.arrow = _side(side), bool(arrow)
        self.at = self._check_place(at)
        padding = ctl.whole(padding, "padding", 0, 200)
        self._open = False
        self._before: tk.Misc | None = None
        self._home: tk.Misc = owner.winfo_toplevel()  # the window of the owner when this one opened
        self._where: tuple[int, ...] = ()  # and its place
        self._checking = False
        self._fetching = 0  # how often the keyboard will still be fetched back from the main window
        self._placing: str | None = None
        self._size = (0, 0)
        self._inner: set[str] = set()  # windows opened from inside that had the keyboard
        self._ended_command = ""
        super().__init__(owner)
        self._release()  # a closed popover listens to nothing
        self.configure(takefocus=0)
        self.sheet = _ArrowSheet(self, radius=RADIUS, shadow=SHADOW)
        self.body = tk.Frame(self, borderwidth=0, highlightthickness=0, padx=look.px(owner, padding), pady=look.px(owner, padding))
        self.body.pack(fill="both", expand=True)
        self._ground = overlay.Ground(self, [self.body], chosen=True)
        self.bind("<Escape>", self._escape)
        self.bind("<Configure>", self._resized, add="+")
        self.bind("<FocusOut>", self._focus_left, add="+")
        look.follow(self, self.restyle)
        self.restyle()

    @staticmethod
    def _check_place(at: Any) -> tuple[int, int] | None:
        if at is None:
            return None
        if not isinstance(at, (tuple, list)) or len(at) != 2:
            raise ValueError(f"at must be a place (x, y) in the owner or None, not {at!r}")
        return round(ctl.number(at[0], "at")), round(ctl.number(at[1], "at"))

    @property
    def is_open(self) -> bool:
        return self._open

    def restyle(self) -> None:
        palette = look.colours(self.owner)
        for part in (self, self.body):
            part.configure(background=look.ground(self.owner, palette))
        self._ground.paint()
        # It holds content of the program, so it is a panel as a card is; a classic style draws it as a note with a dark line around it.
        self.sheet.paint(look.ground(self.owner, palette), palette["text" if overlay.classic(self.owner) else "border"])
        if self._open:
            look.later(self, self._cover)  # once the widgets behind it have their new colours

    # -- opening and closing ------------------------------------------------------------------------

    def open(self, at: tuple[int, int] | None = None) -> None:
        """Show the panel and give it the keyboard. ``at`` is a new place in the owner to point at."""
        if at is not None:
            self.at = self._check_place(at)
        if self._open:
            self._place()
            return
        self.update_idletasks()  # may run a callback that destroys or opens this very window
        if self._open or not look.alive(self) or not self.owner.winfo_viewable():
            return
        self._open = True
        try:
            self._before = self.owner.focus_get()
        except KeyError:
            self._before = None  # a widget that tkinter does not know
        top = self._home = self.owner.winfo_toplevel()
        self._where = self._window_place()
        for press_event in ("<ButtonPress>", *(f"<ButtonPress-{number}>" for number in (1, 2, 3))):
            if press_event == "<ButtonPress>" or top.bind(press_event):  # Tk runs only the most exact binding: an open drawer has one
                self._watch(top, press_event, self._pressed)
        self._watch(top, "<Configure>", self._moved)
        self._watch(top, "<Unmap>", lambda event: self.close() if event.widget is top else None)
        self._watch(top, "<Escape>", lambda _event: self.close() if navigation._floats(top)[-1:] == [self] else None)
        part: tk.Misc = self.owner
        while part is not top:  # the owner moves with a page that scrolls, and hides with what it is in
            self._watch(part, "<Configure>", lambda _event: self._owner_moved())
            self._watch(part, "<Unmap>", lambda _event: self._owner_moved())
            part = part.nametowidget(part.winfo_parent())
        navigation._floats(top).append(self)  # an open drawer below waits for its turn
        self._ground.paint()
        self._place()
        self.deiconify()
        self.lift()
        self.focus_force()
        self.update_idletasks()  # maps the content: a widget that is not mapped cannot take the keyboard
        if self._open and look.alive(self):
            self._first().focus_set()

    def _first(self) -> tk.Misc:
        return self.tk_focusNext() or self

    def close(self) -> None:
        """Hide the panel and what was opened from it. The keyboard goes back to where it was."""
        if not self._open:
            return
        self._open = False
        focus = str(self.tk.call("focus"))
        inside = _inside(focus, self)
        for popup in self._popups(self):
            popup.close()
        self._stop_listening()
        self.withdraw()
        before, self._before = self._before, None
        if inside:  # by force: the keyboard left with the window, for the desktop
            top = self.owner.winfo_toplevel()
            (before if before is not None and look.alive(before) and before.winfo_viewable() else top).focus_force()
        elif focus and str(self.tk.call("focus")) != focus:  # a list that closed took the keyboard from what was clicked
            self.tk.call("focus", focus)
        if self.on_close is not None:
            self.on_close()

    def toggle(self) -> None:
        self.close() if self._open else self.open()

    def _popups(self, widget: tk.Misc) -> list[look.Popup]:
        """The lists, menus and panels opened from inside."""
        found: list[look.Popup] = []
        for child in widget.winfo_children():
            if isinstance(child, look.Popup) and child.is_open:
                found.append(child)
            found += self._popups(child)
        return found

    def _stop_listening(self) -> None:
        floats = navigation._floats(self._home)
        if self in floats:
            floats.remove(self)
        self._release()

    def _gone(self) -> None:  # destroyed, alone or with its owner
        self._open = False
        self._stop_listening()

    # -- what closes it ------------------------------------------------------------------------------

    def _escape(self, _event: tk.Event) -> str:
        inner = self._popups(self)
        inner[-1].close() if inner else self.close()
        return "break"

    def _pressed(self, event: tk.Event) -> None:
        """A click on the owner is left to the owner, whose command may be ``toggle``."""
        if self.at is None and _inside(str(event.widget), self.owner):
            return
        self.close()

    def _window_place(self) -> tuple[int, ...]:
        top = self.owner.winfo_toplevel()
        return top.winfo_rootx(), top.winfo_rooty(), top.winfo_width(), top.winfo_height()

    def _moved(self, event: tk.Event) -> None:
        if event.widget is self.owner.winfo_toplevel() and self._window_place() != self._where:
            self.close()

    def _owner_moved(self) -> None:
        """Follow the owner, or close when it is out of view or in another window. A layout that hides it for a moment does no harm."""
        def look_again() -> None:
            self._checking = False
            if self._open:
                self._place() if self._owner_shown() else self.close()

        if not self._checking:
            self._checking = True
            look.later(self, look_again)

    def _owner_shown(self) -> bool:
        return self.owner.winfo_toplevel() is self._home and _in_sight(self.owner)

    def _focus_left(self, _event: tk.Event) -> None:
        """Close when the user goes on in another window or program, but not for a dialog that this panel asked for."""
        if self._open:
            look.later(self, self._look_at_focus)

    def _look_at_focus(self) -> None:
        focus = str(self.tk.call("focus"))
        if not self._open or self._fetching:
            return
        if not focus:
            look.later(self, self._close_if_away, AWAY_MS)
        elif _inside(focus, self):
            self._take_back_from(str(self.tk.call("winfo", "toplevel", focus)))
        elif not self._grabbed() and str(self.tk.call("winfo", "toplevel", focus)) != str(self.owner.winfo_toplevel()):
            self.close()

    def _close_if_away(self) -> None:
        """No window of the program had the keyboard a moment ago. A list that opens or closes is quicker than that."""
        if self._open and not self._fetching and not str(self.tk.call("focus")) and not self._grabbed():
            self.close()

    def _grabbed(self) -> bool:
        return bool(str(self.tk.call("grab", "current")))

    def _take_back_from(self, window: str) -> None:
        """When a list opened inside goes away the desktop gets the keyboard, not the window below: fetch it."""
        if window == str(self) or window in self._inner:
            return
        self._inner.add(window)

        if not self._ended_command:
            self._ended_command = self.register(self._inner_ended)
        for sequence in ("<Unmap>", "<Destroy>"):  # through Tcl: tkinter does not know the list of a ttk combobox
            self.tk.call("bind", window, sequence, f'+if {{"%W" eq "{window}"}} {{{self._ended_command} %W %T}}')

    def _inner_ended(self, window: str, kind: str) -> None:
        if tk.EventType(kind) is tk.EventType.Destroy:
            self._inner.discard(window)

        if not self._open:
            return
        # The keyboard goes to the window of the owner, or to the one that this window belongs to when it is a floating one.
        home = str(self._home)
        takers = "", str(self), home, str(self.tk.call("wm", "transient", home))

        def fetch() -> None:
            self._fetching -= 1
            focus = str(self.tk.call("focus"))
            window = str(self.tk.call("winfo", "toplevel", focus)) if focus else ""
            if self._open and window in takers:
                self.tk.call("focus", "-force", self.tk.call("focus", "-lastfor", str(self)))
            self._look_at_focus()

        self._fetching += len(FETCH_MS)
        for delay in FETCH_MS:
            look.later(self, fetch, delay)

    # -- where it stands ------------------------------------------------------------------------------

    def _anchor(self) -> tuple[int, int, int, int]:
        """What it points at, in screen coordinates: left, top, right, bottom."""
        owner = self.owner
        left, top = owner.winfo_rootx(), owner.winfo_rooty()
        if self.at is not None:
            return left + self.at[0], top + self.at[1], left + self.at[0] + 1, top + self.at[1] + 1
        return left, top, left + owner.winfo_width(), top + owner.winfo_height()

    def _place_soon(self) -> None:
        if self._open and self._placing is None:
            def place() -> None:
                self._placing = None
                if self._open:
                    self._place()

            self._placing = look.later(self, place)

    def _resized(self, event: tk.Event) -> None:
        """The content grew or shrank while it was open."""
        if event.widget is self and self._open and (event.width, event.height) != self._size:
            self._place_soon()

    def _place(self) -> None:
        """Choose the side, move the window there and let the arrow point at the anchor."""
        left, top, right, bottom = self._anchor()
        first_x, first_y = self.winfo_vrootx(), self.winfo_vrooty()
        last_x, last_y = first_x + self.winfo_vrootwidth(), first_y + self.winfo_vrootheight()
        inset, gap = look.px(self, 4), look.px(self, GAP)
        content = self.body.winfo_reqwidth() + 2 * inset, self.body.winfo_reqheight() + 2 * inset
        room = {"bottom": last_y - bottom - gap, "top": top - gap - first_y, "right": last_x - right - gap, "left": left - gap - first_x}

        def size(side: str) -> tuple[int, int]:
            margins = self.sheet.margins(OPPOSITE[side] if self.arrow else "")
            return content[0] + margins["left"] + margins["right"], content[1] + margins["top"] + margins["bottom"]

        def spare(side: str) -> int:
            return room[side] - size(side)[side in ("top", "bottom")]

        across = [side for side in SIDES if side not in (self.side, OPPOSITE[self.side])]
        order = [self.side, OPPOSITE[self.side], *across]
        side = next((side for side in order if spare(side) >= 0), None) or max(order, key=spare)
        wide, high = size(side)
        fits = wide <= last_x - first_x and high <= last_y - first_y
        wide, high = min(wide, last_x - first_x), min(high, last_y - first_y)
        x = {"right": right + gap, "left": left - gap - wide}.get(side, (left + right - wide) // 2)
        y = {"bottom": bottom + gap, "top": top - gap - high}.get(side, (top + bottom - high) // 2)
        x, y = max(first_x, min(x, last_x - wide)), max(first_y, min(y, last_y - high))
        self._size = wide, high
        self.shown_side = side
        margins = self.sheet.margins(OPPOSITE[side] if self.arrow else "")
        self.body.pack_configure(padx=(margins["left"] + inset, margins["right"] + inset), pady=(margins["top"] + inset, margins["bottom"] + inset))
        self.geometry("" if fits else f"{wide}x{high}")  # without a size of its own the window follows its content
        self.geometry(f"+{x}+{y}")
        self._spot = x, y
        if self.arrow:
            along, start, long = ((left + right) // 2, x, wide) if side in ("top", "bottom") else ((top + bottom) // 2, y, high)
            keep = self.sheet.pad + look.px(self, RADIUS) + self.sheet.arrow
            self.sheet.point(OPPOSITE[side], max(min(keep, long // 2), min(along - start, max(long - keep, long // 2))))
        self._cover()

    def _cover(self) -> None:
        """Paint what lies behind the corners and the shadow: a window has no transparent pixels on X11."""
        if self._open:
            self.sheet.cover(overlay.behind(self.owner.winfo_toplevel(), *self._spot, *self._size))


# -- guided tour ---------------------------------------------------------------------------------------


@dataclass
class Coachmark:
    """One step of a tour: the widget it points at, a title, a text and the side it opens at."""

    widget: tk.Misc
    title: str
    text: str = ""
    side: str = "bottom"

    def __post_init__(self) -> None:
        if not isinstance(self.widget, tk.Misc):
            raise ValueError(f"widget must be a widget, not {self.widget!r}")
        _side(self.side)

    @property
    def visible(self) -> bool:
        """Whether some of the widget can be seen: it is mapped and not scrolled out of view."""
        return _in_sight(self.widget)


class _Step(Popover):
    """The popover of one step. The window may move and be used while it is open."""

    def __init__(self, tour: Tour, step: Coachmark) -> None:
        super().__init__(step.widget, step.side)
        self.tour = tour
        wrap = look.px(self, TEXT_WIDTH)
        self.title_label = tk.Label(self.body, text=step.title, anchor="w", justify="left", wraplength=wrap, borderwidth=0, padx=0, pady=0)
        self.text_label = tk.Label(self.body, text=step.text, anchor="w", justify="left", wraplength=wrap, borderwidth=0, padx=0, pady=0)
        self.row = tk.Frame(self.body, borderwidth=0)
        self.ruler = tk.Frame(self.body, width=wrap, height=1, borderwidth=0)  # short texts get a panel of the same width
        self.counter = tk.Label(self.row, borderwidth=0, padx=0, pady=0)
        self.next_button = press.Button(self.row, "Next", tour.next, kind="accent", size="sm")
        self.back_button = press.Button(self.row, "Back", tour.back, kind="ghost", size="sm")
        if step.title:
            self.title_label.pack(fill="x")
        if step.text:
            self.text_label.pack(fill="x", pady=(look.px(self, 4), 0))
        self.ruler.pack()
        self.row.pack(fill="x", pady=(look.px(self, 12), 0))
        self.counter.pack(side="left")
        self.next_button.pack(side="right")
        self.bind("<Right>", lambda _event: tour.next())
        self.bind("<Left>", lambda _event: tour.back())
        self.restyle()

    def restyle(self) -> None:
        super().restyle()
        if hasattr(self, "row"):
            palette = look.colours(self.owner)
            self.title_label.configure(foreground=palette["text"], font=look.font(self, factor=1.1, weight="bold"))
            self.text_label.configure(foreground=palette["text_muted"], font=look.font(self))
            self.counter.configure(foreground=palette["text_muted"], font=look.font(self, factor=0.9))
            for part in (self.title_label, self.text_label, self.ruler, self.row, self.counter):
                part.configure(background=look.ground(self.owner, palette))

    def number(self, place: int, count: int) -> None:
        self.counter.configure(text=f"{place} of {count}")
        self.next_button.text = "Done" if place == count else "Next"
        if place > 1:
            self.back_button.pack(side="right", padx=(0, look.px(self, 4)))

    def _first(self) -> tk.Misc:
        return self.next_button

    def _pressed(self, _event: tk.Event) -> None:
        """The user may try what the step is about."""

    def _moved(self, event: tk.Event) -> None:
        if event.widget is self.owner.winfo_toplevel():
            self._place_soon()

    def _owner_shown(self) -> bool:
        """The tour stays: what the user tries may scroll the widget away."""
        return True

    def _focus_left(self, _event: tk.Event) -> None:
        """The tour stays until it is ended."""

    def _gone(self) -> None:
        super()._gone()
        self.tour._lost(self)


class Tour:
    """Shows ``steps`` one after the other, with Back, Next, Done and a counter. Right and Left do the same as the
    buttons and Escape ends the tour. A step whose widget cannot be seen is left out.

    ``on_step(coachmark)`` runs when a step shows; ``on_end(finished)`` once at the end, with False when the user left early."""

    def __init__(self, master: tk.Misc, steps: Iterable[Coachmark | tuple[Any, ...]] = ()) -> None:
        self.master = master
        self.steps = [step if isinstance(step, Coachmark) else Coachmark(*step) for step in steps]
        self.on_step: Callable[[Coachmark], Any] | None = None
        self.on_end: Callable[[bool], Any] | None = None
        self.popover: _Step | None = None
        self._at = -1

    @property
    def running(self) -> bool:
        return self._at >= 0

    @property
    def current(self) -> Coachmark | None:
        """The step on show."""
        return self.steps[self._at] if self.running else None

    def start(self) -> bool:
        """Show the first step whose widget can be seen. Returns False when there is none. A running tour starts again."""
        self._drop()
        self._at = -1
        return self._go(1)

    def next(self) -> None:
        """Show the next step; after the last one the tour is finished."""
        if self.running and not self._go(1):
            self._end(True)

    def back(self) -> None:
        if self.running:
            self._go(-1)

    def stop(self) -> None:
        """End the tour before it is finished."""
        if self.running:
            self._end(False)

    def _go(self, way: int) -> bool:
        self.master.update_idletasks()  # what the step before showed gets its place
        seen = [index for index, step in enumerate(self.steps) if step.visible]
        ahead = [index for index in seen if index > self._at] if way > 0 else [index for index in reversed(seen) if index < self._at]
        if not ahead:
            return False
        self._drop()
        self._at = ahead[0]
        step = self.steps[self._at]
        popover = self.popover = _Step(self, step)
        popover.number(seen.index(self._at) + 1, len(seen))
        popover.on_close = self.stop
        popover.open()
        if self.on_step is not None:
            self.on_step(step)
        return True

    def _drop(self) -> None:
        popover, self.popover = self.popover, None
        if popover is not None and look.alive(popover):
            popover.on_close = None
            popover.close()
            popover.destroy()

    def _lost(self, popover: _Step) -> None:
        """The widget of the step was destroyed: go on with the next one."""
        if popover is self.popover:
            self.popover = None
            if look.alive(self.master):
                look.later(self.master, self.next)

    def _end(self, finished: bool) -> None:
        self._at = -1
        self._drop()
        if self.on_end is not None:
            self.on_end(finished)


__all__ = ["Coachmark", "Popover", "SIDES", "Tour"]
