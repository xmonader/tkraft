"""Child windows in a workspace, as in VB6, Delphi, WinForms, Qt (QMdiArea) and Swing (JDesktopPane). Standard library only.

    area = MdiArea(window, on_activated=lambda child: show_name(child.title if child else ""))
    area.pack(fill="both", expand=True)
    letter = area.add("Letter", tk.Text, icon="file", size=(420, 300))       # tk.Text(letter.body), packed to fill it
    letter.can_close = lambda: saved(letter) or ask_to_discard(letter)       # False keeps it open
    area.add("Empty")                                                        # fill child.body later

    menu = menu_bar.add_menu("&Window")                                      # a menu that lists the children
    area.keep_menu(menu, [MenuItem("Cascade", area.cascade), MenuItem("Tile", area.tile_horizontally)])
    MdiButtons(top_row, area).pack(side="right")                             # the buttons of a maximised child, beside the menus
    area.view = "tabs"                                                       # the same children as tabs; "windows" goes back

The mouse: a title moves its child, the edges and the corners resize it, a double click on the title maximises it or
puts it back, and a right click opens its menu. A press anywhere in a child raises and activates it. A title can never be
dragged out of reach. Escape puts back a child that is being dragged.

The keys, while the keyboard is in the window of the area: Ctrl+Tab or Ctrl+F6 goes to the next child and with Shift to the
previous one, in the order they were added. For the active child Ctrl+F4 closes, Ctrl+F5 restores, Ctrl+F9 minimises,
Ctrl+F10 maximises, Alt+minus opens the menu, and Ctrl+F7 (move) and Ctrl+F8 (size) hand it to the arrow keys until Enter
or Escape; with Ctrl an arrow goes one pixel.

The parts, and who owns what. ``MdiArea`` owns everything that can change: the children and their order, how they lie on each
other, which one is active, the drag that is going on and the view. ``MdiChild`` is the frame of one child; it keeps
its own place as a window, its state (``normal``, ``minimised`` or ``maximised``) and what it was before it was minimised, but
only the area changes them. The title is a widget of its own beside the frame, not in it: on BeOS it is a tab that is
shorter than the window, and what lies behind has to show next to it. A minimised child is its title alone. Every change
goes through ``MdiArea._changing``, which afterwards puts all widgets where they belong and then tells the program.

At most one child is maximised, and it is the active one: when another child becomes active it takes that state over,
as in classic MDI. ``MdiButtons`` is how a program shows the buttons of a maximised child in its own menu bar. While
one of them is on the screen a maximised child has no title, so its content fills the whole area. The control is empty while no
child is maximised.

In the tabbed view ``pages.DocumentTabs`` draws the tabs. Its pages are empty frames: the children stay children of the
area and are laid over the page, so nothing is built again. States and places are kept for when the windows come back, and
cascading and tiling do nothing until then, nor do Ctrl+F5, Ctrl+F9 and
Ctrl+F10. A tab cannot be torn off.

Events, each a function or None: ``on_activated(child or None)``, ``on_closed(child)`` and ``on_state_changed(child)``. They run
after the change is complete, and may change the area themselves.

Sizes and places are in screen pixels, for the whole child with its title.
"""

from __future__ import annotations

import contextlib
import tkinter as tk
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from . import ctl as ctl
from . import look as look
from . import overlay as overlay
from . import paint as paint
from . import press as press
from . import tooltip as tooltip
from .navigation import MenuItem, PopupMenu
from .pages import DocumentTabs

VIEWS = ("windows", "tabs")
EDGE, CORNER = 4, 14  # design pixels: the band that resizes, and how far a corner reaches along it
GRASP = 40  # how much of a title stays in the area beside its buttons
STRIP, STRIP_GAP = 180, 4  # the width of a minimised child
LEAST = (120, 60)
TILE_LEAST = (180, 100)  # tiles smaller than this go into another column or row
DRAG_DISTANCE = 3
STEP = 10  # how far an arrow key moves
LISTED = 9  # children in the window list before the submenu
LONGEST = 200  # characters of a title that are ever drawn
CURSORS = {"n": "sb_v_double_arrow", "s": "sb_v_double_arrow", "e": "sb_h_double_arrow", "w": "sb_h_double_arrow", "nw": "top_left_corner",
           "ne": "top_right_corner", "sw": "bottom_left_corner", "se": "bottom_right_corner"}
ARROWS = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}

Box = tuple[int, int, int, int]  # left, top, width, height


# -- values --------------------------------------------------------------------------------------------------------------


def _pair(value: Any, name: str, low: int) -> tuple[int, int]:
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError(f"{name} must be a pair of whole numbers, not {value!r}")
    return ctl.whole(value[0], name, low, 30000), ctl.whole(value[1], name, low, 30000)


def _inside(path: str, widget: tk.Misc) -> bool:
    return f"{path}.".startswith(f"{widget}.")


def _shares(room: int, count: int) -> list[tuple[int, int]]:
    """Start and size of ``count`` parts that fill ``room`` exactly."""
    cuts = [room * index // count for index in range(count + 1)]
    return [(low, high - low) for low, high in zip(cuts, cuts[1:])]


# -- the buttons of a child ------------------------------------------------------------------------------------------------


def _button_size(control: press.Pressable, tall: int) -> tuple[int, int]:
    """Width and height of a button in a title that is ``tall`` pixels high."""
    if not control.classic:
        return control.px(30), tall - control.px(8)
    high = tall - control.px(6)
    return (high, high) if paint.shape_of(control).name == "beos" else (high + control.px(2), high)


def _draw_button(control: press.Pressable, part: str, spot: Box, palette: dict[str, str], ink: str, back: str, restores: str) -> None:
    """One of the three buttons in the box ``spot`` (left, top, right, bottom). ``restores`` is the one that puts the child back."""
    left, top, right, bottom = spot
    hot = control.enabled and control.hot == part
    held = hot and control.held == part
    middle_x, middle_y, line = (left + right) // 2, (top + bottom) // 2, control.px(1)
    if control.classic:
        press.classic_button(control, left, top, right, bottom, palette, held=held, corners="none", tags="button")
        back, ink = palette["window"], palette["text"] if control.enabled else palette["text_disabled"]
        middle_x, middle_y = middle_x + line * held, middle_y + line * held
    elif hot:
        back = palette["danger"] if part == "close" else look.blend(control, back, palette["text"], 0.18 if held else 0.09)
        control.round_rect(left, top, right, bottom, control.px(6), fill=back, tags="button")
        # an ink that is not one of the text colours is that of a title filled with the accent (high contrast): it stays
        quiet = ink in (palette["text"], palette["text_muted"])
        ink = press.on_colour(control, back, palette) if part == "close" else palette["text"] if quiet else ink
    reach = control.px(4)
    west, north, east, south = middle_x - reach, middle_y - reach, middle_x + reach + 1, middle_y + reach + 1

    def bar(x: int, y: int, x2: int, y2: int, colour: str = ink) -> None:
        control.create_rectangle(x, y, x2, y2, fill=colour, width=0, tags="glyph")

    def frame(x: int, y: int, x2: int, y2: int) -> None:
        bar(x, y, x2, y2)
        bar(x + line, y + line * (2 if control.classic else 1), x2 - line, y2 - line, back)

    if part == "close":
        size, thick = 2 * reach + 3, 1.4 * control.px(100) / 100
        cross = [([(1.5, 1.5), (size - 1.5, size - 1.5)], thick, ink), ([(1.5, size - 1.5), (size - 1.5, 1.5)], thick, ink)]
        control.stamp(paint.strokes(control, size, size, cross), west - 1, north - 1, tags="glyph")
    elif part == restores:
        shift = control.px(2)
        frame(west + shift, north, east, south - shift)
        frame(west, north + shift, east - shift, south)
    elif part == "minimise":
        low = south if control.classic else middle_y + line
        bar(west, low - line * (2 if control.classic else 1), east - (line * 2 if control.classic else 0), low)
    else:
        frame(west, north, east, south)


class _Title(press.Pressable):
    """The title of a child: a bar, a tab in BeOS, or the strip that a minimised child is. ``spots`` are its buttons."""

    focusable = False

    def __init__(self, child: MdiChild) -> None:
        self.child, self.area = child, child.area
        self.spots: dict[str, Box] = {}
        self._cut = False  # the title did not fit
        super().__init__(child.area)
        self.tip = tooltip.Tooltip(self, self._tip_text)
        self.listen("<ButtonPress-1>", self._grab)
        self.listen("<Double-ButtonPress-1>", self._double)
        self.listen("<Triple-ButtonPress-1>", self._single)  # Tk would take it for another double click
        self.listen("<B1-Motion>", self._pull)
        self.listen("<ButtonRelease-1>", lambda _event: self.area._release())
        right = 2 if self.tk.call("tk", "windowingsystem") == "aqua" else 3
        self.listen(f"<ButtonPress-{right}>", lambda event: self.area._open_menu(child, event.x_root, event.y_root))
        self.listen("<FocusOut>", lambda _event: self.area._keys_left(child))
        for name in ARROWS:
            self.listen(f"<{name}>", lambda _event, name=name: self.area._arrow(child, name, STEP))
            self.listen(f"<Control-{name}>", lambda _event, name=name: self.area._arrow(child, name, 1))
        for name in ("<Return>", "<KP_Enter>", "<space>"):
            self.listen(name, lambda _event: self.area._enter(child))

    # -- sizes

    @property
    def tall(self) -> int:
        line = self._font().metrics("linespace")
        return max(self.px(20), line + self.px(4)) if self.classic else max(self.px(32), line + self.px(12))

    def _font(self) -> Any:
        return self.font(0.95, "bold")

    @property
    def text(self) -> str:
        """The title on one line."""
        return " ".join(self.child.title[:LONGEST].split())

    @property
    def tab(self) -> bool:
        """Whether the title is a tab, as wide as it needs."""
        return paint.shape_of(self).name == "beos"

    @property
    def rim(self) -> int:
        """The edge around a strip, which the title of a window leaves to its frame."""
        if self.child.state != "minimised" or self.area.tabs is not None:
            return 0
        return press.classic_inset(self) if self.classic and not self.tab else 0

    def _parts(self) -> list[str]:
        return ["minimise", "maximise", *(["close"] if self.child.closable else [])]

    def _buttons_width(self) -> int:
        return len(self._parts()) * _button_size(self, self.tall)[0] + self.px(8)

    def grasp(self) -> int:
        """How much of the title has to stay in the area."""
        return self._buttons_width() + self.px(GRASP)

    def span(self, room: int) -> int:
        """How wide the title is above a window of ``room`` pixels."""
        if not self.tab:
            return room
        icon = self.px(16) + self.px(6) if self.child.icon else 0
        return min(room, self._buttons_width() + icon + max(self.px(GRASP), self._font().measure(self.text)) + 4 * self.px(6))

    def natural(self, width: int) -> tuple[int, int]:
        return self.px(STRIP), self.tall

    # -- the pointer

    def part_at(self, x: int, y: int) -> str:
        return next((part for part, (left, top, right, bottom) in self.spots.items() if left <= x < right and top <= y < bottom), "")

    def press(self, part: str) -> None:
        self.child._press_button(part)

    def _set_hot(self, part: str) -> None:
        if part != self.hot:
            self.hot = part
            self.invalidate()
            self.tip.restart()  # hides it when there is nothing to say

    def _pointer_moved(self, event: tk.Event) -> None:
        super()._pointer_moved(event)
        way = "" if self.hot or not self.enabled else self.area._way(self.child, event)
        self._show_cursor(CURSORS.get(way, ""))

    def _show_cursor(self, cursor: str) -> None:
        if str(self.cget("cursor")) != cursor:
            tk.Canvas.configure(self, cursor=cursor)

    def _grab(self, event: tk.Event) -> None:
        if self.enabled and not self.held:
            self.area._press(self.child, event)

    def _single(self, event: tk.Event) -> None:
        self._pointer_pressed(event)
        self._grab(event)

    def _double(self, event: tk.Event) -> None:
        self._pointer_pressed(event)
        if self.enabled and not self.held:
            self.area._cancel_drag()
            self.child.maximise() if self.child.state == "normal" else self.child.restore()

    def _pull(self, event: tk.Event) -> None:
        if self.held:
            super()._pointer_moved(event)  # off the button it comes up again
        else:
            self.area._motion(self.child, event)

    def _restores(self) -> str:
        """The button that puts the child back where it was."""
        return {"minimised": "minimise", "maximised": "maximise"}.get(self.child.state, "")

    def _tip_text(self) -> str:
        if self.hot:
            return "Restore" if self.hot == self._restores() else self.hot.capitalize()
        return self.text if self._cut else ""

    # -- drawing

    def _lay(self, width: int, height: int) -> tuple[int, int]:
        """Put the buttons and return the two ends of the room that is left. BeOS closes at the left."""
        wide, high = _button_size(self, self.tall)
        left, right = self.rim + self.px(4), width - self.rim - self.px(3)
        top = (height - high) // 2
        self.spots = {}
        for part in reversed(self._parts()):
            if part == "close" and self.tab:
                self.spots[part] = (left, top, left + wide, top + high)
                left += wide + self.px(6)
                continue
            self.spots[part] = (right - wide, top, right, top + high)
            right -= wide + (self.px(2) if part == "close" and self.classic else 0)
        return left, right - self.px(6)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        child, active, strip = self.child, self.child is self.area.active, self.child.state == "minimised"
        solid = active and look.solid(self) and not self.classic
        if self.classic:
            fill, ink = overlay.title_colours(self, palette, active)
        elif solid:
            fill, ink = look.chosen(self, palette)
        else:
            fill, ink = (palette["accent_soft"], palette["text"]) if active else (palette["surface_alt"], palette["text_muted"])
        if not self.enabled:
            ink = look.blend(self, ink, fill, 0.45)
        if self.tab:  # the lower edge of a tab is out of sight: its window begins there
            deep = 0 if strip else 3 * paint.unit_of(self)
            self.round_rect(0, 0, width, height + deep, 0, fill=fill, tags="bar", relief="raised")
        elif strip and self.classic:
            self.round_rect(0, 0, width, height, 0, fill=palette["window"], relief="raised")
            self.create_rectangle(self.rim, self.rim, width - self.rim, height - self.rim, fill=fill, width=0, tags="bar")
        else:
            self.create_rectangle(0, 0, width, height, fill=fill, width=0, tags="bar")
            if not self.classic:
                line, edge = self.px(1), palette["border"]
                self.create_rectangle(0, height - line, width, height, fill=edge, width=0)
                if strip:
                    for side in ((0, 0, width, line), (0, 0, line, height), (width - line, 0, width, height)):
                        self.create_rectangle(*side, fill=edge, width=0)
        left, right = self._lay(width, height)
        for part, spot in self.spots.items():
            _draw_button(self, part, spot, palette, ink, fill, self._restores())
        if not self.classic:
            left += self.px(6)
        if child.icon and left + self.px(16) <= right:
            size = self.px(16)
            self.picture(child.icon, left + size / 2, height / 2, size, ink)
            left += size + self.px(6)
        font = self._font()
        shown = ctl.fit_text(font, self.text, right - left)
        self._cut = shown != self.text
        self.create_text(left, height / 2, text=shown, font=font, fill=ink, anchor="w", tags="title")
        if self.area._by_keys(child):
            thick = look.focus_width(self)
            self.round_rect(0, 0, width, height, 0, outline=look.style_colour(self, "focus", palette["accent"]), width=thick, tags="ring")
            if solid:  # the ring does not show on the accent colour: a line inside it
                self.round_rect(thick, thick, width - thick, height - thick, 0, outline=palette["accent_text"], width=self.px(1), tags="ring")


class MdiButtons(press.Pressable):
    """The buttons of the maximised child of ``area``, for the row of the program's menu bar:

        MdiButtons(row, area).pack(side="right")      # row is a frame that also holds the menu bar

    While it is on the screen a maximised child has no title of its own. It is empty, and one pixel wide, while no child is
    maximised."""

    focusable = False

    def __init__(self, master: tk.Misc, area: MdiArea, **options: Any) -> None:
        if not isinstance(area, MdiArea):
            raise ValueError(f"area must be an MdiArea, not {area!r}")
        self.area = area
        self.spots: dict[str, Box] = {}
        super().__init__(master, **options)
        self._tip = tooltip.Tooltip(self, lambda: "Restore" if self.hot == "maximise" else self.hot.capitalize())
        area._merged.append(self)
        if not area.enabled:
            self.set_enabled(False)
        for sequence in ("<Map>", "<Unmap>"):
            self.listen(sequence, lambda _event: area._show_later())
        self.listen("<Destroy>", lambda _event: self._leave())
        area._show_later()

    @property
    def child(self) -> MdiChild | None:
        """The child that the buttons are for now."""
        return self.area.maximised if self.area._usable() else None

    def _leave(self) -> None:
        if self in self.area._merged:
            self.area._merged.remove(self)
            self.area._show_later()

    def refresh(self) -> None:
        """The area says that a child was maximised or is no longer."""
        self._fit()
        self.invalidate()

    def _tall(self) -> int:
        return self.px(22 if self.classic else 32)

    def _parts(self) -> list[str]:
        child = self.child
        return [] if child is None else ["minimise", "maximise", *(["close"] if child.closable else [])]

    def natural(self, width: int) -> tuple[int, int]:
        parts = self._parts()
        return (len(parts) * _button_size(self, self._tall())[0] + self.px(6) if parts else 1), self._tall()

    def part_at(self, x: int, y: int) -> str:
        return next((part for part, (left, top, right, bottom) in self.spots.items() if left <= x < right and top <= y < bottom), "")

    def press(self, part: str) -> None:
        if self.child is not None:
            self.child._press_button(part)

    def _set_hot(self, part: str) -> None:
        if part != self.hot:
            super()._set_hot(part)
            tk.Canvas.configure(self, cursor="")
            self._tip.restart()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        wide, high = _button_size(self, self._tall())
        right, top, ink = width - self.px(2), (height - high) // 2, self.ink(palette)
        self.spots = {}
        for part in reversed(self._parts()):
            self.spots[part] = (right - wide, top, right, top + high)
            right -= wide + (self.px(2) if part == "close" and self.classic else 0)
            _draw_button(self, part, self.spots[part], palette, ink, self.backdrop(), "maximise")


# -- a child -----------------------------------------------------------------------------------------------------------------


class MdiChild(tk.Frame):
    """One child of an ``MdiArea``, made by ``area.add``. Its content goes into ``body``. ``can_close`` is asked before it
    closes: a function that returns False to stay open, or None."""

    def __init__(self, area: MdiArea, title: str, icon: str, least: tuple[int, int], closable: bool) -> None:
        super().__init__(area, borderwidth=0, highlightthickness=0)
        self.area = area
        self.can_close: Callable[[], Any] | None = None
        self._title, self._icon, self._closable, self._least_wanted = title, icon, closable, least
        self._state = self._told = "normal"
        self._before = "normal"  # what restoring a minimised child returns to
        self._size: tuple[int, int] | None = None  # what the program asked for
        self._at: tuple[int, int] | None = None
        self._number = 0  # its step in the first cascade
        self._box: Box | None = None  # the place it wants as a window; None until the area knows its own size
        self._strip: tuple[int, int] | None = None  # where the user put it minimised; None: in the row at the bottom
        self._asking = False
        self._seen: tuple[Any, ...] = ()  # what its title shows
        self._places: dict[tk.Misc, tuple[Any, ...]] = {}
        self.backing = look.Backing(self, radius=0)
        self.backing.relief = "raised"
        self.backing.bind("<Motion>", self._over_edge)
        self.backing.bind("<ButtonPress-1>", lambda event: area._press(self, event))
        self.backing.bind("<B1-Motion>", lambda event: area._motion(self, event))
        self.backing.bind("<ButtonRelease-1>", lambda _event: area._release())
        self.body = tk.Frame(self, borderwidth=0)
        self.titlebar = _Title(self)
        self._ground = overlay.Ground(self, parts=(self.body,), chosen=True, repaint=self.restyle)
        self.restyle()  # now: the content that is built next takes its colours from the body

    def __repr__(self) -> str:
        return f"<MdiChild {self._title[:40]!r} {self._state}>"

    @property
    def title(self) -> str:
        return self._title

    @title.setter
    def title(self, title: str) -> None:
        self._title = str(title)
        self.area._renamed(self)

    @property
    def icon(self) -> str:
        """The name of an icon, or empty."""
        return self._icon

    @icon.setter
    def icon(self, icon: str) -> None:
        self._icon = press.icon_name(icon, "icon")
        self.area._renamed(self)

    @property
    def state(self) -> str:
        """``normal``, ``minimised`` or ``maximised``."""
        return self._state

    @property
    def closable(self) -> bool:
        """Whether the user can close it; ``close`` can in any case."""
        return self._closable

    @property
    def bounds(self) -> Box:
        """Left, top, width and height in the area as it is now: of the window, of the strip or of the whole area."""
        return self.area._bounds(self)

    def move(self, x: int, y: int) -> None:
        """Put the top left corner of the window somewhere. A child that is minimised or maximised goes there when it is restored."""
        x, y = _pair((x, y), "position", -30000)
        self.area._set_box(self, (x, y, *self.area._window_box(self)[2:]))

    def resize(self, width: int, height: int) -> None:
        """Change the size of the window, down to its minimum."""
        width, height = _pair((width, height), "size", 1)
        self.area._set_box(self, (*self.area._window_box(self)[:2], width, height))

    def activate(self) -> None:
        self.area.activate(self)

    def minimise(self) -> None:
        self.area._minimise(self)

    def maximise(self) -> None:
        self.area._maximise(self)

    def restore(self) -> None:
        """Back from the strip or from filling the area, to the old place and size."""
        self.area._restore(self)

    def close(self) -> bool:
        """Close the child unless ``can_close`` returns False. Tells whether it is closed. A second request while
        ``can_close`` still asks the user is ignored."""
        if self._asking or not look.alive(self):
            return False
        if self.can_close is not None:
            self._asking = True
            try:
                if self.can_close() is False:
                    return False
            finally:
                self._asking = False
        if look.alive(self):  # can_close may have closed it itself
            self.destroy()
        return True

    def destroy(self) -> None:
        """Take the child away without asking."""
        with self.area._removing(self):
            if look.alive(self.titlebar):
                self.titlebar.destroy()
            super().destroy()

    def restyle(self) -> None:
        palette = look.colours(self)
        tk.Misc.configure(self, background=palette["window"])
        self._ground.paint()
        lit = self.area.active is self and not paint.shape_of(self).classic
        edge = look.blend(self, palette["border"], palette["accent"], 0.6) if lit else palette["border"]
        self.backing.paint(palette["window"], edge, look.px(self, 1))

    def _press_button(self, part: str) -> None:
        if part == "close":
            self.close()
        elif part == "minimise":
            self.restore() if self._state == "minimised" else self.minimise()
        else:
            self.restore() if self._state == "maximised" else self.maximise()

    def _over_edge(self, event: tk.Event) -> None:
        cursor = CURSORS.get(self.area._way(self, event), "") if self.area.enabled else ""
        if str(self.backing.cget("cursor")) != cursor:
            self.backing.configure(cursor=cursor)

    def _put(self, widget: tk.Misc, place: tuple[Any, ...] | None, **options: Any) -> None:
        """Place one of its widgets when that changes something."""
        if self._places.get(widget) == place:
            return
        if place is None:
            del self._places[widget]
            widget.place_forget()  # type: ignore[attr-defined]
            return
        self._places[widget] = place
        if not options:
            x, y, width, height = place
            options = {"x": x, "y": y, "width": max(1, width), "height": max(1, height), "relwidth": "", "relheight": ""}
        widget.place(**options)  # type: ignore[attr-defined]


@dataclass
class _Drag:
    """A child on its way with the pointer, or with the arrow keys."""

    child: MdiChild
    way: str  # the sides that move; empty: the whole child
    start: tuple[int, int]  # the pointer on the screen
    box: Box  # where it was
    before: tuple[Box | None, tuple[int, int] | None]  # what to put back
    keys: bool = False
    going: bool = False
    moved: tuple[int, int] = (0, 0)  # by the keys


class _AreaTabs(DocumentTabs):
    """The tabs of the tabbed view. A page is an empty frame under a child, so a tab cannot leave the strip: the content
    would stay behind. While the area is disabled a press on a tab does nothing, which keeps the tabs in their order."""

    def __init__(self, area: MdiArea, **options: Any) -> None:
        super().__init__(area, tear_off=False, **options)
        self.area = area

    def _press(self, event: tk.Event, page: tk.Widget) -> None:
        if self.area.enabled:
            super()._press(event, page)


# -- the area ------------------------------------------------------------------------------------------------------------------


class MdiArea(look.StateOption, tk.Frame):
    """The workspace. See the module text. ``state="disabled"`` makes it ignore the mouse and the keys; the program can
    still change it."""

    def __init__(self, master: tk.Misc, view: str = "windows", on_activated: Callable[[MdiChild | None], Any] | None = None,
                 on_closed: Callable[[MdiChild], Any] | None = None, on_state_changed: Callable[[MdiChild], Any] | None = None,
                 state: str = "normal", **options: Any) -> None:
        self._check_view(view)
        self.on_activated = press.handler(on_activated, "on_activated")
        self.on_closed = press.handler(on_closed, "on_closed")
        self.on_state_changed = press.handler(on_state_changed, "on_state_changed")
        self._init_state(self._check_state(state))
        options.setdefault("width", look.px(master, 640))
        options.setdefault("height", look.px(master, 420))
        super().__init__(master, **options)
        self._own_colour = "" if "background" in options or "bg" in options else str(self.cget("background"))
        self._view = "windows"
        self._windows: list[MdiChild] = []  # in the order of the keys, the menus and the tabs
        self._stack: list[MdiChild] = []  # the lowest first
        self._raised: list[MdiChild] = []  # the stack as Tk has it
        self._strips: list[MdiChild] = []  # the minimised ones, in the order of the row
        self._active: MdiChild | None = None
        self._told: MdiChild | None = None
        self._gone: list[MdiChild] = []  # closed, but the program was not told yet
        self._last: dict[MdiChild, str] = {}  # the widget that had the keyboard in each child
        self._drag: _Drag | None = None
        self._depth = self._count = 0
        self._ready = self._closing = self._looking = self._refocus = self._showing = self._listing = False
        self._held = False  # the keyboard is due, but another window of the program has it
        self._waiting: Callable[[], None] | None = None  # an arrangement that needs the real size
        self._merged: list[MdiButtons] = []
        self._menus: list[tuple[Any, list[Any]]] = []
        self._listed: list[tuple[MdiChild, str, bool]] | None = None  # what those menus show
        self.menu = PopupMenu(self)
        self.tabs: DocumentTabs | None = None
        self._pages: dict[MdiChild, tk.Frame] = {}
        self._syncing = False
        self._top = self.winfo_toplevel()
        keys: dict[str, Callable[[], Any]] = {
            "<Control-Tab>": self.next, "<Control-F6>": self.next, "<Control-Shift-Tab>": self.previous, "<Control-Shift-F6>": self.previous,
            "<Control-F4>": self._close_by_key, "<Control-F5>": lambda: self._state_by_key(MdiChild.restore),
            "<Control-F7>": lambda: self._start_keys(""), "<Control-F8>": lambda: self._start_keys("se"),
            "<Control-F9>": lambda: self._state_by_key(MdiChild.minimise), "<Control-F10>": lambda: self._state_by_key(MdiChild.maximise),
            "<Alt-minus>": self._menu_by_key}
        if self.tk.call("tk", "windowingsystem") == "x11":
            keys["<Control-ISO_Left_Tab>"] = self.previous  # what X11 calls Tab with Shift
        self._bindings = [(sequence, self._top.bind(sequence, lambda event, act=act: self._key(event, act), add="+")) for sequence, act in keys.items()]
        self._bindings += [(sequence, self._top.bind(sequence, handler, add="+")) for sequence, handler in (
            ("<ButtonPress>", self._pressed), ("<FocusIn>", lambda _event: self._look_later()), ("<Escape>", self._escape))]
        self.bind("<Configure>", self._resized, add="+")
        for sequence in ("<Map>", "<Visibility>"):  # a hidden parent sends its children no <Map>
            self.bind(sequence, self._seen_first, add="+")
        self.bind("<Destroy>", self._ended, add="+")
        look.follow(self, self.restyle)
        self.restyle()
        self.view = view

    # -- the children --------------------------------------------------------------------------------------------------------

    def add(self, title: str, build: Callable[[tk.Frame], Any] | None = None, icon: str = "", size: tuple[int, int] | None = None,
            position: tuple[int, int] | None = None, min_size: tuple[int, int] = (0, 0), closable: bool = True,
            can_close: Callable[[], Any] | None = None) -> MdiChild:
        """Open a child and activate it. ``build`` is a function or a widget class that is called with the ``body`` of the
        child; a widget that it returns fills the body, unless it was placed already. Without a ``position`` children
        step down from the top left. The user cannot close a child that is not ``closable``."""
        if build is not None and not callable(build):
            raise ValueError(f"build must be a function, a widget class or None, not {build!r}")
        press.icon_name(icon, "icon")
        press.handler(can_close, "can_close")
        least = _pair(min_size, "min_size", 0)
        size = None if size is None else _pair(size, "size", 1)
        position = None if position is None else _pair(position, "position", -30000)
        child = MdiChild(self, str(title), icon or "", least, bool(closable))
        child._size, child._at, child._number, child.can_close = size, position, self._count, can_close
        child.titlebar.set_enabled(self.enabled)
        try:
            made = build(child.body) if build is not None else None
        except Exception:
            child.destroy()
            raise
        if isinstance(made, tk.Widget) and made is not child.body and not made.winfo_manager():
            made.pack(fill="both", expand=True)
        if position is None:
            self._count += 1
        with self._changing():
            self._windows.append(child)
            self._stack.append(child)
            if self.tabs is not None:
                self._add_page(child)
            self.activate(child)
        return child

    @property
    def windows(self) -> list[MdiChild]:
        """The children in the order they were added, or in that of the tabs."""
        if self.tabs is not None:
            places = {page: at for at, page in enumerate(self.tabs.pages)}
            self._windows.sort(key=lambda child: places.get(self._pages.get(child), len(places)))  # type: ignore[arg-type]
        return list(self._windows)

    @property
    def active(self) -> MdiChild | None:
        """The child whose title is lit; None when there is none."""
        return self._active

    @property
    def maximised(self) -> MdiChild | None:
        """The child that fills the area now."""
        child = self._active
        return child if child is not None and child._state == "maximised" and self.tabs is None else None

    def activate(self, child: MdiChild) -> None:
        """Raise a child, light its title and give it the keyboard. When the one before was maximised this one is now."""
        self._check(child)
        with self._changing():
            if self._drag is not None and self._drag.keys and self._drag.child is not child:
                self._end_drag()  # the arrow keys would go on to move the one before
            before = self._active
            if before is not None and before is not child and before._state == "maximised":
                before._state = "normal"
                self._set_state(child, "maximised")
            self._active = child
            self._raise(child)
            self._refocus = True
            self._look_later()

    def next(self) -> None:
        """Activate the next child, in the order of ``windows``."""
        self._step(1)

    def previous(self) -> None:
        self._step(-1)

    def close_active(self) -> bool:
        """Close the active child, unless it refuses. Tells whether it closed."""
        return self._active.close() if self._active is not None else False

    def close_all(self) -> bool:
        """Close the children one after another. A child that is asked is shown first; the first refusal ends it."""
        for child in self.windows:
            if child not in self._windows:
                continue  # an earlier one took it along
            if child.can_close is not None:
                self.activate(child)
            if not child.close():
                return False
        return True

    def _step(self, step: int) -> None:
        ring = self.windows
        if self._active is not None and len(ring) > 1:
            self.activate(ring[(ring.index(self._active) + step) % len(ring)])

    def _check(self, child: Any) -> None:
        if not any(child is one for one in self._windows):
            raise ValueError(f"child must be one of this area, not {child!r}")

    def _raise(self, child: MdiChild) -> None:
        self._stack.remove(child)
        self._stack.append(child)

    def _set_state(self, child: MdiChild, state: str) -> None:
        if self._drag is not None and self._drag.child is child:
            self._drag = None
        if state == "minimised":
            child._before, child._strip = child._state, None
            self._strips.append(child)
        elif child in self._strips:
            self._strips.remove(child)
        child._state = state

    def _minimise(self, child: MdiChild) -> None:
        self._check(child)
        if child._state == "minimised":
            return
        with self._changing():
            self._set_state(child, "minimised")
            if child is self._active:
                self._active = self._follower() or child
                self._raise(self._active)
                self._refocus = True
                self._look_later()

    def _maximise(self, child: MdiChild) -> None:
        self._check(child)
        with self._changing():
            self.activate(child)
            if child._state != "maximised":
                self._set_state(child, "maximised")

    def _restore(self, child: MdiChild) -> None:
        self._check(child)
        with self._changing():
            before = child._state
            self.activate(child)
            if before == "maximised":
                self._set_state(child, "normal")
            elif before == "minimised" and child._state == "minimised":
                self._set_state(child, child._before)

    def _follower(self) -> MdiChild | None:
        """The highest child that is not minimised."""
        return next((child for child in reversed(self._stack) if child._state != "minimised"), None)

    @contextlib.contextmanager
    def _removing(self, child: MdiChild) -> Iterator[None]:
        """Take a child out of the books while its widgets go."""
        if self._closing or child not in self._windows:
            yield
            return
        with self._changing():
            if self._drag is not None and self._drag.child is child:
                self._drag = None
            here = self._owner(self._focus_path("-lastfor")) is not None
            for books in (self._windows, self._stack, self._raised, self._strips):
                if child in books:
                    books.remove(child)
            self._last.pop(child, None)
            if child is self._active:
                self._active = self._follower() or (self._stack[-1] if self._stack else None)
                if child._state == "maximised" and self._active is not None and self._active._state == "normal":
                    self._active._state = "maximised"
                self._refocus = here or self._refocus
                self._look_later()
            self._gone.append(child)
            page = self._pages.pop(child, None)
            try:
                yield
            finally:
                if page is not None and self.tabs is not None and page in self.tabs.pages:
                    # Not tabs.close: that refuses while the close of this tab is what brought us here.
                    with self._quiet_tabs():
                        page.destroy()

    # -- a change, from the books to the screen to the program ------------------------------------------------------------------

    @contextlib.contextmanager
    def _changing(self) -> Iterator[None]:
        """Around everything that changes the books. The outermost one shows the result and tells the program."""
        self._depth += 1
        try:
            yield
        finally:
            self._depth -= 1
            if not self._depth and self._usable():
                self._show()
        if not self._depth and self._usable():
            self._tell()

    def _usable(self) -> bool:
        return not self._closing and look.alive(self)

    def _tell(self) -> None:
        """Call the program's functions for what differs from what they were told. All are called, then the first error counts."""
        failed: Exception | None = None

        def call(function: Callable[[Any], Any] | None, child: MdiChild | None) -> None:
            nonlocal failed
            if function is not None and self._usable():
                try:
                    function(child)
                except Exception as error:
                    failed = failed or error

        while self._gone:
            call(self.on_closed, self._gone.pop(0))
        for child in list(self._windows):
            if child._told != child._state:
                child._told = child._state
                call(self.on_state_changed, child)
        if self._told is not self._active:
            self._told = self._active
            call(self.on_activated, self._active)
        if failed is not None:
            raise failed

    def _show_later(self) -> None:
        if not self._showing and self._usable():
            self._showing = True
            look.later(self, self._show)

    def _show(self) -> None:
        """Put every widget where the books say it is."""
        self._showing = False
        if self._closing:
            return
        if self.tabs is not None and self._active is not None:
            page = self._pages[self._active]
            if self.tabs.current is not page:
                with self._quiet_tabs():
                    self.tabs.select(page)
        for child in self._windows:
            self._place(child)
        if self._raised != self._stack:
            same = 0
            while same < min(len(self._raised), len(self._stack)) and self._raised[same] is self._stack[same]:
                same += 1
            for child in self._stack[same:]:
                tk.Misc.tkraise(child)
                tk.Misc.tkraise(child.titlebar)  # a canvas has a tkraise of its own, for its items
            self._raised = list(self._stack)
        for child in self._windows:
            seen = (child is self._active, child._state, child._title, child._icon)
            if seen != child._seen:
                child._seen = seen
                child.titlebar.invalidate()
                child.restyle()
        for buttons in list(self._merged):
            buttons.refresh()
        self._list_later()

    # -- places --------------------------------------------------------------------------------------------------------------

    def _room(self) -> tuple[int, int]:
        width, height = self.winfo_width(), self.winfo_height()
        return (width, height) if width > 1 and height > 1 else (int(self.cget("width")), int(self.cget("height")))

    def _resized(self, event: tk.Event) -> None:
        if event.widget is not self or event.width < 2 or event.height < 2:
            return
        if not self._ready:
            self._ready = True
            for child in self._windows:
                if child._box is None:
                    child._box = self._first_box(child)
            waiting, self._waiting = self._waiting, None
            if waiting is not None:
                waiting()
                return
        self._show()

    def _least(self, child: MdiChild) -> tuple[int, int]:
        """The smallest size of a window: what the program said, and room for the buttons and the title."""
        title = child.titlebar
        return (max(child._least_wanted[0], look.px(self, LEAST[0]), title.grasp()),
                max(child._least_wanted[1], look.px(self, LEAST[1]), title.tall + 3 * look.px(self, EDGE)))

    def _first_box(self, child: MdiChild) -> Box:
        """Where a child opens: where the program said, or one step below the one before."""
        room, least = self._room(), self._least(child)
        wide, high = (max(low, size) for low, size in zip(least, child._size or (room[0] * 3 // 5, room[1] * 3 // 5)))
        if child._at is not None:
            return (*child._at, wide, high)
        x, y = self._cascade_place(child._number, room, (wide, high), child)
        return x, y, wide, high

    def _cascade_place(self, number: int, room: tuple[int, int], size: tuple[int, int], child: MdiChild) -> tuple[int, int]:
        """The place of one step of a cascade, which begins again at the top when it reaches the end of the room."""
        step = child.titlebar.tall + look.px(self, EDGE)
        fits = max(1, min((room[0] - size[0]) // step, (room[1] - size[1]) // step) + 1)
        return number % fits * step, number % fits * step

    def _window_box(self, child: MdiChild) -> Box:
        """The place of a child as a window, moved as far as it takes to keep its title in reach. What it wants is kept, so
        that it goes back when the area grows again."""
        return self._in_reach(child, child._box or self._first_box(child))

    def _in_reach(self, child: MdiChild, box: Box) -> Box:
        room, least, title = self._room(), self._least(child), child.titlebar
        x, y, width, height = box
        width, height = max(least[0], width), max(least[1], height)
        span = title.span(width)
        keep = min(title.grasp(), span)
        x = max(keep - span, min(x, room[0] - keep))
        return x, max(0, min(y, room[1] - title.tall - look.px(self, EDGE))), width, height

    def _strip_size(self, child: MdiChild) -> tuple[int, int]:
        title = child.titlebar
        rim = press.classic_inset(title) if title.classic and not title.tab else 0
        return max(look.px(self, STRIP), title.grasp()), title.tall + 2 * rim

    def _strip_box(self, child: MdiChild) -> Box:
        """The place of a minimised child: where the user put it, or in the row at the bottom, and rows above it."""
        room, (wide, high), gap = self._room(), self._strip_size(child), look.px(self, STRIP_GAP)
        if child._strip is not None:
            x, y = child._strip
        else:
            each = max(1, room[0] // (wide + gap))
            row, column = divmod(self._strips.index(child), each)
            x, y = column * (wide + gap), room[1] - (row + 1) * (high + gap)
        return max(0, min(x, room[0] - wide)), max(0, min(y, room[1] - high)), wide, high

    def _bounds(self, child: MdiChild) -> Box:
        if child._state == "normal":
            return self._window_box(child)
        return (0, 0, *self._room()) if child._state == "maximised" else self._strip_box(child)

    def _set_box(self, child: MdiChild, box: Box) -> None:
        self._check(child)
        child._box = self._in_reach(child, box) if self._ready else box
        self._place(child)

    def _place(self, child: MdiChild) -> None:
        """Put the title, the frame and the body of a child on the screen."""
        title, frame, body = child.titlebar, child, child.body
        if self.tabs is not None:
            child._put(title, None)
            if child is self._active:
                child._put(frame, ("tabs",), in_=self.tabs.body, x=0, y=0, relwidth=1, relheight=1, width="", height="")
                child._put(body, ("all",), x=0, y=0, relwidth=1, relheight=1, width="", height="")
            else:
                child._put(frame, None)
            return
        x, y, width, height = self._bounds(child)
        tall, edge, line = title.tall, look.px(self, EDGE), look.px(self, 1)
        if child._state == "minimised":
            child._put(frame, None)
            child._put(title, (x, y, width, height))
            return
        if child._state == "maximised":
            merged = any(look.alive(buttons) and buttons.winfo_ismapped() for buttons in self._merged)
            top = 0 if merged else tall
            child._put(title, None if merged else (0, 0, title.span(width), tall))
            self._put_frame(child, (0, top, width, height - top))
            child._put(body, (0, 0, width, height - top))
        elif title.tab:
            child._put(title, (x, y, title.span(width), tall))
            self._put_frame(child, (x, y + tall, width, height - tall))
            child._put(body, (edge, edge, width - 2 * edge, height - tall - 2 * edge))
        else:
            rim = edge if title.classic else line
            child._put(title, (x + rim, y + rim, width - 2 * rim, tall))
            self._put_frame(child, (x, y, width, height))
            child._put(body, (edge, rim + tall, width - 2 * edge, height - rim - tall - edge))

    def _put_frame(self, child: MdiChild, box: Box) -> None:
        x, y, width, height = box
        child._put(child, box, in_=self, x=x, y=y, width=max(1, width), height=max(1, height), relwidth="", relheight="")

    # -- arranging -------------------------------------------------------------------------------------------------------------

    def _to_arrange(self, again: Callable[[], None]) -> list[MdiChild]:
        """The children that take part, as windows again. None in the tabbed view, nor before the area has its size: the
        arrangement is made then."""
        if not self._ready:
            self._waiting = again
            return []
        if self.tabs is not None:
            return []
        self._end_drag()
        shown = [child for child in self._windows if child._state != "minimised"]
        for child in shown:
            child._state = "normal"
        return shown

    def _free_room(self) -> tuple[int, int]:
        """The room above the row of minimised children."""
        width, height = self._room()
        row = [child for child in self._strips if child._strip is None]
        return width, max(1, min([height, *(self._strip_box(child)[1] for child in row)]))

    def cascade(self) -> None:
        """Put the windows on each other, each one step further down and to the right, with the active one on top."""
        with self._changing():
            shown = self._to_arrange(self.cascade)
            room = self._free_room()
            for number, child in enumerate(sorted(shown, key=self._stack.index)):
                size = tuple(max(low, part * 2 // 3) for low, part in zip(self._least(child), room))
                child._box = (*self._cascade_place(number, room, size, child), *size)  # type: ignore[arg-type,assignment]

    def tile_horizontally(self) -> None:
        """Wide windows, one above the other, which fill the area. When they would get too low they use more columns."""
        self._tile(self.tile_horizontally, 1)

    def tile_vertically(self) -> None:
        """High windows side by side, which fill the area. When they would get too narrow they use more rows."""
        self._tile(self.tile_vertically, 0)

    def _tile(self, again: Callable[[], None], axis: int) -> None:
        with self._changing():
            shown, room = self._to_arrange(again), self._free_room()
            if not shown:
                return
            fits = max(1, room[axis] // look.px(self, TILE_LEAST[axis]))
            lines = -(-len(shown) // fits)
            waiting = iter(shown)
            for (across, thick), (_first, count) in zip(_shares(room[1 - axis], lines), _shares(len(shown), lines)):
                for (along, long), child in zip(_shares(room[axis], count), waiting):
                    child._box = (across, along, thick, long) if axis else (along, across, long, thick)

    def arrange_minimised(self) -> None:
        """Put the minimised children back in their row at the bottom."""
        with self._changing():
            for child in self._strips:
                child._strip = None

    # -- the pointer -------------------------------------------------------------------------------------------------------------

    def _way(self, child: MdiChild, event: tk.Event) -> str:
        """The sides that a press at this place of a window would move, such as ``se``; empty for its title."""
        if child._state != "normal" or self.tabs is not None:
            return ""
        left, top, width, height = self._window_box(child)
        x, y = event.x_root - self.winfo_rootx() - left, event.y_root - self.winfo_rooty() - top
        edge, corner, title = look.px(self, EDGE), look.px(self, CORNER), child.titlebar
        upper = y < edge or title.tab and title.tall <= y < title.tall + edge
        lower, west, east = y >= height - edge, x < edge, x >= width - edge
        if not (upper or lower or west or east):
            return ""
        rows = "n" if upper or not lower and y < corner else "s" if lower or y >= height - corner else ""
        return rows + ("w" if west or not east and x < corner else "e" if east or x >= width - corner else "")

    def _press(self, child: MdiChild, event: tk.Event) -> None:
        if not self.enabled or child not in self._windows:
            return
        way = self._way(child, event)
        self._drag = None
        self.activate(child)
        if child in self._windows and child._state != "maximised":
            self._drag = _Drag(child, way, (event.x_root, event.y_root), self._bounds(child), (child._box, child._strip))

    def _motion(self, child: MdiChild, event: tk.Event) -> None:
        drag = self._drag
        if drag is None or drag.keys or drag.child is not child:
            return
        across, down = event.x_root - drag.start[0], event.y_root - drag.start[1]
        if drag.going or max(abs(across), abs(down)) >= look.px(self, DRAG_DISTANCE):
            drag.going = True
            self._carry(drag, across, down)

    def _carry(self, drag: _Drag, across: int, down: int) -> None:
        """Move or resize to a distance from where the drag began."""
        child, (x, y, width, height) = drag.child, drag.box
        if child._state == "minimised":
            child._strip = (x + across, y + down)
            child._strip = self._strip_box(child)[:2]
        elif drag.way:
            child._box = self._in_reach(child, self._pulled(child, drag, across, down))
        else:
            child._box = self._in_reach(child, (x + across, y + down, width, height))
        self._place(child)

    def _pulled(self, child: MdiChild, drag: _Drag, across: int, down: int) -> Box:
        """The box with some sides moved. The other sides stay, at the minimum size and at the end of the title's reach too."""
        room, least, title = self._room(), self._least(child), child.titlebar
        left, top, right, bottom = drag.box[0], drag.box[1], drag.box[0] + drag.box[2], drag.box[1] + drag.box[3]
        if "e" in drag.way:
            right = max(left + least[0], title.grasp(), min(right + across, max(right, room[0])))
        if "w" in drag.way:
            left = min(right - least[0], room[0] - title.grasp(), max(left + across, min(left, 0)))
        if "s" in drag.way:
            bottom = max(top + least[1], min(bottom + down, max(bottom, room[1])))
        if "n" in drag.way:
            top = max(0, min(top + down, bottom - least[1], room[1] - title.tall - look.px(self, EDGE)))
        return left, top, right - left, bottom - top

    def _end_drag(self) -> None:
        """End a drag. The child stays where it is now."""
        drag, self._drag = self._drag, None
        if drag is not None:
            self._drag_ended(drag)

    def _release(self) -> None:
        if self._drag is not None and not self._drag.keys:
            self._drag = None

    def _cancel_drag(self) -> None:
        """Everything as it was before the drag."""
        drag, self._drag = self._drag, None
        if drag is not None:
            drag.child._box, drag.child._strip = drag.before
            self._place(drag.child)
            self._drag_ended(drag)

    def _drag_ended(self, drag: _Drag) -> None:
        drag.child.titlebar.invalidate()
        if drag.keys:
            self._refocus = True
            self._look_later()

    def _pressed(self, event: tk.Event) -> None:
        """A press somewhere in the window of the area."""
        child = self._owner(str(event.widget)) if self.enabled else None
        if child is not None and child is not self._active:
            self.activate(child)

    # -- the keyboard ------------------------------------------------------------------------------------------------------------

    def _key(self, event: tk.Event, act: Callable[[], Any]) -> str | None:
        """A key of the area, unless the keyboard is in another area of the same window."""
        widget = event.widget if isinstance(event.widget, tk.Misc) else None
        while widget is not None and not isinstance(widget, MdiArea):
            widget = widget.master
        if widget is not None and widget is not self or not self.enabled or self._active is None:
            return None
        act()
        return "break"

    def _close_by_key(self) -> None:
        if self._active is not None and self._active.closable:
            self._active.close()

    def _state_by_key(self, change: Callable[[MdiChild], None]) -> None:
        """Change the state of the active child. A tab shows no state, so the keys leave it alone there."""
        if self._active is not None and self.tabs is None:
            change(self._active)

    def _start_keys(self, way: str) -> None:
        """Hand the active child to the arrow keys: its place, or with ``se`` its size."""
        child = self._active
        if child is None or child._state != "normal" or self.tabs is not None:
            return
        self._drag = _Drag(child, way, (0, 0), self._window_box(child), (child._box, child._strip), keys=True, going=True)
        child.titlebar.focus_set()
        child.titlebar.invalidate()

    def _by_keys(self, child: MdiChild) -> bool:
        return self._drag is not None and self._drag.keys and self._drag.child is child

    def _arrow(self, child: MdiChild, name: str, step: int) -> str | None:
        drag = self._drag
        if drag is None or not self._by_keys(child):
            return None
        distance = step if step == 1 else look.px(self, step)
        drag.moved = drag.moved[0] + ARROWS[name][0] * distance, drag.moved[1] + ARROWS[name][1] * distance
        self._carry(drag, *drag.moved)
        now = self._window_box(child)  # at the end of the way the distance does not grow on
        across = now[2] - drag.box[2] if drag.way else now[0] - drag.box[0]
        drag.moved = across, now[3] - drag.box[3] if drag.way else now[1] - drag.box[1]
        return "break"

    def _enter(self, child: MdiChild) -> str | None:
        """Enter ends a move by the keys, and opens a strip."""
        drag = self._drag
        if drag is not None and self._by_keys(child):
            self._end_drag()
        elif child._state == "minimised" and self.enabled:
            child.restore()
        else:
            return None
        return "break"

    def _keys_left(self, child: MdiChild) -> None:
        """The keyboard went somewhere else during a move by the keys: the child stays where it is."""
        if self._by_keys(child):
            self._drag = None
            child.titlebar.invalidate()

    def _escape(self, _event: tk.Event) -> str | None:
        if self._drag is None:
            return None
        self._cancel_drag()
        return "break"

    def _focus_path(self, how: str) -> str:
        """The widget with the keyboard (``-displayof``), or that has it whenever the window has (``-lastfor``)."""
        return str(self.tk.call("focus", how, self))

    def _owner(self, path: str) -> MdiChild | None:
        """The child that a widget belongs to."""
        return next((child for child in self._windows if _inside(path, child) or path == str(child.titlebar)), None) if path else None

    def _look_later(self) -> None:
        if not self._looking and self._usable():
            self._looking = True
            look.later(self, self._look_at_focus)

    def _look_at_focus(self) -> None:
        """Give the keyboard to the active child when it is due, else activate the child that the keyboard went to."""
        self._looking = False
        if self._closing or self._drag is not None and self._drag.keys:
            return
        if self._refocus and not self.winfo_viewable():
            return  # no widget takes the keyboard before it is on the screen: see _seen_first
        if self._refocus and self._focus_elsewhere():
            return
        active, due, self._refocus = self._active, self._refocus, False
        if due and active is not None:
            hidden = active._state == "minimised" and self.tabs is None
            if hidden:
                active.titlebar.focus_set()
            elif not _inside(self._focus_path("-lastfor"), active.body):
                self._focus_into(active)
        path = self._focus_path("-displayof")
        owner = self._owner(path)
        if owner is not None and _inside(path, owner.body):
            self._last[owner] = path
        if not due and owner is not None and owner is not active and self.enabled:
            self.activate(owner)

    def _focus_elsewhere(self) -> bool:
        """Whether a dialog or another window of the program has the keyboard that is due here. It is not taken from there:
        it is given when it comes back to the area, and left alone when it comes back to something beside the area."""
        path = self._focus_path("-displayof")
        if not path:
            return False
        if str(self.tk.call("winfo", "toplevel", path)) != str(self._top):
            self._held = True
            return True
        if self._held and path != str(self._top) and self._owner(path) is None and not _inside(path, self):
            self._refocus = False
        self._held = False
        return False

    def _seen_first(self, _event: tk.Event) -> None:
        """The area came on the screen: what waited for that is done now."""
        if self._refocus:
            self._look_later()

    def _focus_into(self, child: MdiChild) -> None:
        """The keyboard goes to the widget of a child that had it last, or to the first one that takes it."""
        target = self._last.get(child, "")
        if not target or not self.tk.getboolean(self.tk.call("winfo", "exists", target)):
            self.update_idletasks()  # what is not on the screen yet is no candidate
            if not look.alive(self) or child not in self._windows:
                return
            target = str(self.tk.call("tk_focusNext", child.body))
            if not _inside(target, child.body):
                target = str(child.body)
        self.tk.call("focus", target)

    # -- menus ----------------------------------------------------------------------------------------------------------------------

    def window_items(self) -> list[MenuItem]:
        """The children as items of a menu, the active one with a mark. Choosing one activates it, and opens it when it is
        minimised. After the first nine the others are in a submenu."""
        items = [MenuItem((child.titlebar.text or "Untitled")[:60], lambda child=child: self._choose(child), checked=child is self._active)
                 for child in self.windows]
        return items if len(items) <= LISTED + 1 else [*items[:LISTED], MenuItem("More windows", items=items[LISTED:])]

    def keep_menu(self, menu: Any, items: Iterable[Any] = ()) -> None:
        """Fill a menu (a ``BarMenu`` or a ``PopupMenu``) with ``items``, a line and the list of the children, and keep the
        list right for as long as both exist."""
        if not hasattr(menu, "items"):
            raise ValueError(f"menu must be a BarMenu or a PopupMenu, not {menu!r}")
        head = list(items)
        self._fill(menu, head)
        self._menus = [(one, first) for one, first in self._menus if one is not menu] + [(menu, head)]

    def _fill(self, menu: Any, head: list[Any]) -> None:
        listed = self.window_items()
        menu.items = [*head, *(["-"] if head and listed else []), *listed]

    def _list_later(self) -> None:
        if self._menus and not self._listing:
            self._listing = True
            look.later(self, self._list)

    def _list(self) -> None:
        self._listing = False
        shown = [(child, child._title, child is self._active) for child in self.windows]
        if shown == self._listed:
            return  # a new list would close a menu that is open
        self._listed = shown
        self._menus = [(menu, head) for menu, head in self._menus if look.alive(getattr(menu, "_bar", None) or menu.owner)]
        for menu, head in self._menus:
            self._fill(menu, head)

    def _choose(self, child: MdiChild) -> None:
        if child in self._windows:  # it may have closed while the menu was open
            child.restore() if child._state == "minimised" and self.tabs is None else self.activate(child)

    def _open_menu(self, child: MdiChild, x: int, y: int) -> None:
        """The menu of a title."""
        if not self.enabled or child not in self._windows:
            return
        self.activate(child)
        state = child._state
        self.menu.items = [
            MenuItem("Restore", child.restore, shortcut="Ctrl+F5", enabled=state != "normal"),
            MenuItem("Move", lambda: self._start_keys(""), shortcut="Ctrl+F7", enabled=state == "normal"),
            MenuItem("Size", lambda: self._start_keys("se"), shortcut="Ctrl+F8", enabled=state == "normal"),
            MenuItem("Minimise", child.minimise, shortcut="Ctrl+F9", enabled=state != "minimised"),
            MenuItem("Maximise", child.maximise, shortcut="Ctrl+F10", enabled=state != "maximised"),
            "-", MenuItem("Close", child.close, icon="close", shortcut="Ctrl+F4", enabled=child.closable)]
        self.menu.open_at(x, y)

    def _menu_by_key(self) -> None:
        child = self._active
        if child is not None and self.tabs is None:
            shown = child.titlebar if child.titlebar.winfo_ismapped() else child
            below = shown.winfo_height() if shown is child.titlebar else 0
            self._open_menu(child, shown.winfo_rootx(), shown.winfo_rooty() + below)
            self.menu.move(1)

    # -- tabs ----------------------------------------------------------------------------------------------------------------------

    @staticmethod
    def _check_view(view: Any) -> None:
        if view not in VIEWS:
            raise ValueError(f"view must be one of {', '.join(VIEWS)}, not {view!r}")

    @property
    def view(self) -> str:
        """``windows`` or ``tabs``. Every child stays as it is when it changes, with all that is in it."""
        return self._view

    @view.setter
    def view(self, view: str) -> None:
        self._check_view(view)
        if view == self._view:
            return
        self._cancel_drag()
        with self._changing():
            if view == "tabs":
                palette = look.colours(self)
                self.tabs = _AreaTabs(self, background=palette["window"])
                self.tabs.on_changed, self.tabs.on_close = self._tab_chosen, self._tab_closes
                self.tabs.place(x=0, y=0, relwidth=1, relheight=1)
                tk.Misc.lower(self.tabs)
                for child in self._windows:
                    self._add_page(child)
            else:
                self._windows = self.windows  # the order the user gave the tabs
                tabs, self.tabs, self._pages = self.tabs, None, {}
                for child in self._windows:
                    child._put(child, None)
                if tabs is not None:
                    tabs.destroy()
            self._view = view
            self._refocus = True
            self._look_later()

    @contextlib.contextmanager
    def _quiet_tabs(self) -> Iterator[None]:
        """The area changes the tabs itself: what they report is no news."""
        before, self._syncing = self._syncing, True
        try:
            yield
        finally:
            self._syncing = before

    def _add_page(self, child: MdiChild) -> None:
        if self.tabs is not None:
            self._pages[child] = page = tk.Frame(self.tabs, background=look.colours(self)["window"])
            with self._quiet_tabs():
                self.tabs.add(page, child.titlebar.text or "Untitled", child.closable)

    def _child_of(self, page: tk.Widget | None) -> MdiChild | None:
        return next((child for child, one in self._pages.items() if one is page), None)

    def _tab_chosen(self, _tabs: DocumentTabs, page: tk.Widget | None) -> None:
        child = self._child_of(page)
        if self._syncing or child is None:
            return
        if self.enabled:
            self.activate(child)
        else:
            self._show()  # back to the tab of the active child

    def _tab_closes(self, page: tk.Widget) -> bool:
        """The cross of a tab. The child takes its tab along when it closes, so the tabs have nothing left to do."""
        child = self._child_of(page)
        if child is None:
            return True
        if self.enabled:
            child.close()
        return False

    # -- looks and the end -----------------------------------------------------------------------------------------------------------

    def _renamed(self, child: MdiChild) -> None:
        if child in self._windows:
            if self.tabs is not None:
                self.tabs.set_text(self._pages[child], child.titlebar.text or "Untitled")
            self._show()

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._cancel_drag()
            if self.tabs is not None:
                self.tabs._cancel_drag()
        for child in self._windows:
            child.titlebar.set_enabled(self.enabled)
            child.backing.configure(cursor="")
        for buttons in self._merged:
            buttons.set_enabled(self.enabled)

    def restyle(self) -> None:
        """Take the colours and the sizes of the present style."""
        palette = look.colours(self)
        if self._own_colour and str(self.cget("background")) == self._own_colour:  # else the program chose one
            ground = look.blend(self, palette["window"], palette["border"], 1.0 if paint.shape_of(self).classic else 0.45)
            super().configure(background=ground)
            self._own_colour = str(self.cget("background"))
        if self.tabs is not None:
            self.tabs.configure(background=palette["window"])
            for page in self._pages.values():
                page.configure(background=palette["window"])
            self.tabs._ground.repaint()
        for child in self._windows:
            child.restyle()
            child.titlebar.invalidate()
        self._show()

    def destroy(self) -> None:
        self._closing = True  # the children go with it: nothing is closed one by one
        super().destroy()

    def _ended(self, event: tk.Event) -> None:
        if event.widget is self:
            self._closing = True
            for sequence, identifier in self._bindings:
                look.unbind(self._top, sequence, identifier)
            self._bindings = []
            for buttons in self._merged:
                buttons.invalidate()  # there is no child left that they could be for


__all__ = ["CURSORS", "MdiArea", "MdiButtons", "MdiChild", "VIEWS"]
