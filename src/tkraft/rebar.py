"""CoolBar: toolbars, a menu bar and search boxes on bands that the user moves, resizes and hides. Standard library only.

    bar = CoolBar(window)
    bar.pack(fill="x")
    menus = bar.add("menu", MenuBar, title="Menu").content         # a widget class or a function, called with the parent
    tools = bar.add("tools", Toolbar, title="Standard", new_row=True).content
    tools.add_button("save", "Save", save)
    bar.add("find", build_search, title="Search", min_width=120, ideal_width=240)
    bar.on_layout = lambda: store.set("bands", bar.layout())       # store is a settings.Settings with a json key
    bar.restore(store["bands"])

    +--------------------------------------------+
    | :: File  Edit  View                        |      one row with one band
    +------------------------------+-------------+
    | :: Save  Copy  Paste       > | :: Search   |      :: is a gripper, > the chevron of a band that is cut off
    +------------------------------+-------------+

The parts. ``CoolBar`` owns the arrangement: the rows, which bands are hidden, the lock and the drag. A ``Band`` owns its
gripper, its title, its content, its chevron and the width the user gave it. The bands of a row fill it exactly: the last
one takes the room that is left, and when there is too little the last ones give way first, down to their minimum. The
widths the user chose are kept while the window is too narrow for them.

The mouse. Dragging a gripper moves the edge between two bands and pushes the bands beyond it once the nearest one has its
minimum width. Past the neighbour the band changes places with it, over another row it joins that row, and between two rows or
outside the bar it gets a row of its own. Escape puts everything back. A double click switches the band between the
largest width the row allows and its minimum. A right click lists the bands with a check mark on the visible ones.

The keyboard. Tab reaches one gripper and the arrow keys, Home and End go to the others. Shift with an arrow moves the band
along its row or to the next row, Ctrl+Left and Ctrl+Right move its edge, Enter or Space is the double click, and
Shift+F10 opens the list of bands. Tab also reaches a chevron, and Enter, Space or Down opens its menu.

What is cut off. A ``navigation.Toolbar`` hides the buttons that do not fit and lists them in its own menu; its button for
that is the chevron of the band. A ``window.MenuBar`` folds its titles behind its own dots, so its band has no chevron. For
any other widget pass ``overflow``: the content then keeps its full width, the band shows as much as fits, and the chevron
opens a menu of what ``overflow(width)`` returns, where ``width`` is how many pixels of the content still show. It returns
what ``navigation.PopupMenu`` takes. Without ``overflow`` the content is made as narrow as the band.

Events. After the user or the program changed the arrangement, ``on_layout()`` runs and the bar sends ``<<LayoutChanged>>``,
once for any number of changes in a row, when the event loop is idle. A new window size is no change of the arrangement.

``layout()`` is a plain dictionary for ``json`` or ``settings``. ``restore`` ignores bands it does not know and
keeps the ones the dictionary does not name. Widths in it are pixels; the widths given to ``add`` are design pixels.
A bar stands at the top or the bottom of a window. There are no vertical bars.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import ctl as ctl
from . import look as look
from . import overlay as overlay
from . import paint as paint
from .navigation import SEPARATOR, MenuItem, PopupMenu, Toolbar
from .overlay import FlatButton
from .tooltip import Tooltip
from .window import MenuBar

LAYOUT_VERSION = 1
SIDES = ("top", "bottom")
DRAG_DISTANCE = 4
CHECK_MS = 15  # after a change inside a band: a toolbar arranges itself first
WIDEST = 20000  # a saved width beyond this is damaged
INSET, GRIP, STEP = 4, 12, 24  # design pixels: the edge of a band, its gripper, one press of Ctrl+arrow
LEAST = 120  # design pixels: the minimum of a content that says nothing about it
TITLE = 160  # design pixels: a longer title on a band is cut short
FOLDED = 48  # design pixels: a toolbar or a menu bar that is only its dots
_PLAIN = ("Frame", "TFrame", "Label", "TLabel")


# -- the sizes of a row ------------------------------------------------------------------------------------------


def fit_row(wanted: Sequence[int], least: Sequence[int], room: int) -> list[int]:
    """Sizes that fill ``room``: the last one takes what is left, and the last ones give way first. Where not even the
    minimums fit, all are made smaller in proportion, so that none is out of reach."""
    if not wanted:
        return []
    room, sizes = max(0, room), [max(*pair) for pair in zip(wanted, least)]
    over = sum(sizes) - room
    if over <= 0:
        sizes[-1] -= over
        return sizes
    for index in range(len(sizes) - 1, -1, -1):
        given = min(over, sizes[index] - least[index])
        sizes[index] -= given
        over -= given
    if over > 0:
        total, ends, reached = sum(least), [0], 0
        for size in least:
            reached += size
            ends.append(reached * room // total)
        sizes = [end - start for start, end in zip(ends, ends[1:])]
    return sizes


def slide(sizes: Sequence[int], least: Sequence[int], index: int, left: int) -> list[int]:
    """The sizes after the left edge of ``index`` was moved to ``left``: the nearest neighbours give way first, down to
    their minimum, and the edge stops when none can."""
    found = list(sizes)
    if index == 0:
        return found
    change = left - sum(found[:index])
    givers = range(index, len(found)) if change > 0 else range(index - 1, -1, -1)
    taken = 0
    for giver in givers:
        given = max(0, min(abs(change) - taken, found[giver] - least[giver]))
        found[giver] -= given
        taken += given
    found[index - 1 if change > 0 else index] += taken
    return found


# -- the parts of a band --------------------------------------------------------------------------------------


class _Grip(ctl.Control):
    """The handle of a band."""

    default_size = (GRIP, 24)

    def __init__(self, band: Band) -> None:
        self.band, self.hot = band, False
        super().__init__(band, cursor="fleur")
        bar = band.bar
        for sequence in ("<ButtonPress-1>", "<Triple-ButtonPress-1>"):  # the third press of a row begins again
            self.listen(sequence, lambda event: bar._press(band, event))
        self.listen("<Double-ButtonPress-1>", lambda _event: bar._toggled(band))
        self.listen("<B1-Motion>", bar._motion)
        self.listen("<ButtonRelease-1>", lambda _event: bar._release())
        self.listen("<Enter>", lambda _event: self._light(True))
        self.listen("<Leave>", lambda _event: self._light(False))
        self.listen("<FocusIn>", lambda _event: bar._stop_at(band))
        for key, step in (("Left", -1), ("Up", -1), ("Right", 1), ("Down", 1), ("Home", -WIDEST), ("End", WIDEST)):
            self.listen(f"<{key}>", lambda _event, step=step: bar._walk(band, step))
        for key, across, down in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            self.listen(f"<Shift-{key}>", lambda _event, across=across, down=down: bar._carry(band, across, down))
        for key, step in (("Left", -1), ("Right", 1)):
            self.listen(f"<Control-{key}>", lambda _event, step=step: bar._nudge(band, step))
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            self.listen(key, lambda _event: bar._toggled(band))

    def _take_focus(self, _event: tk.Event) -> None:
        """A click leaves the keyboard where it is, as with the buttons of a toolbar."""

    def _light(self, hot: bool) -> None:
        self.hot = hot
        if not self.classic:
            self.invalidate()

    def _apply_enabled(self) -> None:
        tk.Canvas.configure(self, cursor="fleur" if self.enabled else "")

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        shape, unit = paint.shape_of(self), paint.unit_of(self)
        if shape.name == "win95":
            self._draw_lines(width, height, palette, unit)
        elif shape.classic:
            self._draw_dots(width, height, palette, unit)
        else:
            size, step = self.px(3), self.px(5)
            ink = self.faded(palette["text" if self.hot and self.enabled else "text_muted"], palette)
            for row in (-1, 0, 1):
                for side in (-1, 1):
                    self.disc(width / 2 + side * step / 2, height / 2 + row * step, size / 2, fill=ink)
        self.ring(0, 0, width, height, palette)

    def _draw_lines(self, width: int, height: int, palette: dict[str, str], unit: int) -> None:
        """Windows 95: two raised lines, light at the left and the top, dark at the right and the bottom."""
        rings = paint.shape_of(self).raised
        light, dark = look.hex_of(rings[0][0]), look.hex_of(rings[1][1])  # type: ignore[arg-type]
        top, bottom = 2 * unit, height - 2 * unit
        left = (width - 7 * unit) // 2
        for x in (left, left + 4 * unit):
            self.create_rectangle(x, top, x + 3 * unit, bottom, fill=dark, width=0)
            self.create_rectangle(x, top, x + 2 * unit, bottom - unit, fill=light, width=0)
            self.create_rectangle(x + unit, top + unit, x + 2 * unit, bottom - unit, fill=palette["window"], width=0)

    def _draw_dots(self, width: int, height: int, palette: dict[str, str], unit: int) -> None:
        """BeOS: the dots of a splitter, each a dark pixel with a light one below it to the right. The tints are those of
        Haiku's DrawSplitter."""
        base = paint.rgb(self, palette["window"])
        dark, light = look.hex_of(paint.tint(base, 1.21)), look.hex_of(paint.tint(base, 0.6))
        left = width // 2 - unit
        for y in range(3 * unit, height - 4 * unit, 3 * unit):
            self.create_rectangle(left, y, left + unit, y + unit, fill=dark, width=0)
            self.create_rectangle(left + unit, y + unit, left + 2 * unit, y + 2 * unit, fill=light, width=0)


def _controls(widget: tk.Misc) -> Iterator[Any]:
    """What can be switched off in ``widget``: controls, the dots of a toolbar too, and the menus of a menu bar."""
    if isinstance(widget, MenuBar):
        yield from widget.menus
    elif callable(getattr(widget, "set_enabled", None)) or (not isinstance(widget, Toolbar) and "state" in widget.keys()):  # type: ignore[attr-defined]
        yield widget
    else:
        for child in widget.winfo_children():
            if not isinstance(child, tk.Toplevel):
                yield from _controls(child)


def _switch_off(control: Any) -> Callable[[], None]:
    """Disable a control and return what gives it back. Until then it stays disabled: what the program sets in the
    meantime, with ``set_enabled``, ``configure`` or the ``enabled`` of a menu, is noted and applied when it is given back."""
    if callable(getattr(control, "set_enabled", None)):
        return _hold_control(control)
    return _hold_widget(control) if isinstance(control, tk.Misc) else _hold_menu(control)


def _names_state(cnf: Any, options: dict[str, Any]) -> dict[str, Any] | None:
    """The options of a ``configure`` call as one dictionary, when a state is among them."""
    found = {**(cnf or {}), **options} if cnf is None or isinstance(cnf, dict) else {}
    return found if "state" in found else None


def _hold_control(control: Any) -> Callable[[], None]:
    """A control with ``set_enabled``. A change is noted and not carried out: a toolbar that is told again and again
    that its dots are disabled would arrange itself without end."""
    switch = control.set_enabled
    enabled, mode = bool(getattr(control, "enabled", True)), ""  # mode: a state given with ``configure``, as readonly
    replaced: dict[str, Callable[..., Any]] = {}

    def set_enabled(value: bool) -> None:
        nonlocal enabled
        enabled = bool(value)

    def configured(original: Callable[..., Any]) -> Callable[..., Any]:
        def configure(cnf: Any = None, **options: Any) -> Any:
            nonlocal enabled, mode
            found = _names_state(cnf, options)
            if found is None:
                return original(cnf, **options)
            state = getattr(control, "_check_state", ctl.check_state)(found.pop("state"))
            enabled = state != "disabled"
            if enabled:
                mode = state
            return original(**found) if found else None

        return configure

    switch(False)
    replaced["set_enabled"] = set_enabled
    for name in ("configure", "config"):
        if isinstance(control, tk.Misc):
            replaced[name] = configured(getattr(control, name))
    for name, held in replaced.items():
        setattr(control, name, held)

    def release() -> None:
        for name in replaced:
            delattr(control, name)
        if isinstance(control, tk.Misc) and not look.alive(control):
            return
        if mode:
            control.configure(state=mode)
        if enabled or mode:
            switch(enabled)

    return release


def _hold_widget(widget: Any) -> Callable[[], None]:
    """A Tk widget with a ``state``. A change is carried out, so that Tk refuses a wrong one at once, and taken back."""
    own = str(widget.cget("state"))
    configure = widget.configure

    def configured(original: Callable[..., Any]) -> Callable[..., Any]:
        def held(cnf: Any = None, **options: Any) -> Any:
            nonlocal own
            result = original(cnf, **options)
            if _names_state(cnf, options) is not None:
                own = str(widget.cget("state"))
                configure(state="disabled")
            return result

        return held

    configure(state="disabled")
    widget.configure, widget.config = configured(configure), configured(widget.config)

    def release() -> None:
        del widget.configure, widget.config
        if look.alive(widget):
            widget.configure(state=own)

    return release


def _hold_menu(menu: Any) -> Callable[[], None]:
    """A menu of a menu bar. Its ``enabled`` is a property, which cannot be replaced on one object, but it tells the
    title of the menu about every change."""
    title, own = menu._title, menu.enabled
    switch = title.set_enabled

    def set_enabled(value: bool) -> None:
        nonlocal own
        own = menu.enabled
        menu._enabled = False
        switch(False)

    menu.enabled = False
    title.set_enabled = set_enabled

    def release() -> None:
        del title.set_enabled
        if look.alive(title):
            menu.enabled = own

    return release


class Band(tk.Frame):
    """One band. ``content`` is the widget on it, ``chevron`` the button for what is cut off, ``grip`` the gripper and
    ``menu`` the menu of its own chevron. ``title`` can be changed at any time."""

    def __init__(self, bar: CoolBar, key: str) -> None:
        super().__init__(bar, borderwidth=0, highlightthickness=0)
        self.bar, self.key = bar, key
        self.shown = True
        self.show_title = False
        self.content: tk.Widget = None  # type: ignore[assignment]  # ``CoolBar.add`` sets it before anyone gets the band
        self.overflow: Callable[[int], Iterable[Any]] | None = None
        self.min_width: int | None = None
        self.ideal_width: int | None = None
        self.wanted: int | None = None  # the room for the content that the user chose, in pixels
        self._title = key
        self._offset = 0  # how far the content is moved to the left to show the part that has the keyboard
        self._room = 0
        self._seen: set[str] = set()  # children of the content that report their size
        self._off: dict[Any, Callable[[], None]] = {}  # what a disabled bar switched off, and what gives it back
        self.backing = look.Backing(self)
        self.backing.relief = "raised"
        self.grip = _Grip(self)
        self.label = tk.Label(self, text=key, borderwidth=0, padx=0, pady=0)
        self.body = tk.Frame(self, borderwidth=0, highlightthickness=0)
        self.chevron: FlatButton = FlatButton(self, icon="chevron_right", command=self.open_overflow)
        Tooltip(self.chevron, "More")
        self.menu = PopupMenu(self.chevron)
        self._ground = overlay.Ground(self, [self.body], chosen=True)

    @property
    def title(self) -> str:
        return self._title

    @title.setter
    def title(self, title: str) -> None:
        self._title = str(title)
        self._write_title()
        self.bar._arrange_later()

    def _write_title(self) -> None:
        self.label.configure(text=ctl.fit_text(look.font(self), self._title, look.px(self, TITLE)))

    def _hold(self, content: tk.Widget) -> None:
        """Take the content. The button of a toolbar for what it hides becomes the chevron."""
        self.content = content
        if isinstance(content, Toolbar) and self.overflow is None:
            self.chevron.destroy()
            self.chevron = content.more
            self.chevron.icon = "chevron_right"
            self.chevron.invalidate()
        self.chevron.listen("<Down>", self._open_by_key)

    # -- sizes, in pixels ----------------------------------------------------------------------------------

    def _label_width(self) -> int:
        return self.label.winfo_reqwidth() + look.px(self, 8) if self.show_title and self._title else 0

    def _chrome(self) -> int:
        """The width of all that is not content, with the gap to the next band."""
        grip = 0 if self.bar.locked else look.px(self, GRIP)
        return 2 * look.px(self, INSET) + grip + self._label_width() + self.bar._gap()

    def _ideal(self) -> int:
        return look.px(self, self.ideal_width) if self.ideal_width is not None else max(1, self.content.winfo_reqwidth())

    def _least_content(self) -> int:
        if self.min_width is not None:
            return look.px(self, self.min_width)
        if self.overflow is not None:
            least = self.chevron.winfo_reqwidth() + look.px(self, 24)
        elif isinstance(self.content, Toolbar):  # its buttons go to the menu, the widgets between them stay
            fixed = [child for child in self.content.winfo_children() if not isinstance(child, (FlatButton, tk.Toplevel))]
            least = look.px(self, FOLDED) + sum(child.winfo_reqwidth() + look.px(self, 4) for child in fixed)
        else:
            least = look.px(self, FOLDED if isinstance(self.content, MenuBar) else LEAST)
        return min(least, self._ideal())

    def _least(self) -> int:
        return self._chrome() + self._least_content()

    def _natural(self) -> int:
        """The width the band has when there is room for it."""
        return self._chrome() + (self.wanted if self.wanted is not None else max(self._ideal(), self._least_content()))

    def _keep_width(self, width: int) -> None:
        if width != self._natural():
            self.wanted = max(1, width - self._chrome())

    def _tall(self) -> int:
        inner = [self.content.winfo_reqheight()]
        if self.overflow is not None:
            inner.append(self.chevron.winfo_reqheight())
        if self.show_title:
            inner.append(self.label.winfo_reqheight())
        return max(*inner, look.px(self, 16)) + 2 * look.px(self, INSET)

    # -- placing -------------------------------------------------------------------------------------------

    def _lay(self, width: int, height: int) -> None:
        """Place the parts in a band of this size."""
        inset = look.px(self, INSET)
        left, high = inset, max(1, height - 2 * inset)
        if self.bar.locked:
            self.grip.place_forget()
        else:
            self.grip.place(x=left, y=inset, width=look.px(self, GRIP), height=high)
            left += look.px(self, GRIP)
        if self._label_width():
            self.label.place(x=left + look.px(self, 4), rely=0.5, anchor="w")
            left += self._label_width()
        else:
            self.label.place_forget()
        room = width - left - inset
        natural = self.content.winfo_reqwidth()
        if self.overflow is not None:
            if natural > room:
                room -= self.chevron.winfo_reqwidth()
                self.chevron.place(x=width - inset, rely=0.5, anchor="e")
            else:
                self.menu.close()
                self.chevron.place_forget()
        self._room = max(0, room)
        if room <= 0:
            self.body.place_forget()
            return
        self.body.place(x=left, y=inset, width=room, height=high)
        if self.overflow is None or natural <= room:
            self._offset = 0
        self._place_content()

    def _place_content(self) -> None:
        wide = self._room if self.overflow is None else max(self._room, self.content.winfo_reqwidth())
        self.content.place(in_=self.body, x=-self._offset, rely=0.5, anchor="w", width=max(1, wide))

    def _show_part(self, widget: tk.Misc | None) -> None:
        """Move the content so that ``widget``, a part of it, is in view; None moves it back."""
        offset = 0
        if widget is not None:
            start = widget.winfo_rootx() - self.content.winfo_rootx()
            offset = max(0, min(start, start + widget.winfo_width() - self._room))
        if offset != self._offset:
            self._offset = offset
            self._place_content()

    # -- the chevron ------------------------------------------------------------------------------------------

    def open_overflow(self) -> bool:
        """Open the menu of what is cut off, or close it when it is open. Returns whether it is open now."""
        if not self.shown or not self.chevron.winfo_ismapped() or not self.bar.enabled:
            return False
        if self.overflow is None:
            menu = self.content.menu  # type: ignore[attr-defined]
            self.chevron.invoke()
        else:
            menu = self.menu
            if menu.is_open:
                menu.close()
            else:
                self._show_part(None)
                menu.items = self.overflow(self._room)
                menu.open(align="right")
        return bool(menu.is_open)

    def _open_by_key(self, _event: tk.Event) -> str:
        """Down on the chevron: the menu opens on its first entry."""
        if self.open_overflow():
            (self.menu if self.overflow is not None else self.content.menu).move(1)  # type: ignore[attr-defined]
        return "break"

    # -- state and colour --------------------------------------------------------------------------------------

    def _apply_enabled(self) -> None:
        enabled = self.bar.enabled
        self.grip.set_enabled(enabled)
        if self.overflow is not None:
            self.chevron.set_enabled(enabled)
        if enabled:
            held, self._off = self._off, {}
            for release in held.values():
                release()
        else:
            self._switch_off_content()
        self._restyle()

    def _switch_off_content(self) -> None:
        """Disable what is on the band and is not held yet."""
        for control in list(_controls(self.content)):
            if control not in self._off:
                self._off[control] = _switch_off(control)

    def _restyle(self) -> None:
        palette = look.colours(self)
        classic = paint.shape_of(self).classic
        fill = palette["window" if classic else "surface"]
        for part in (self, self.body):
            part.configure(background=fill)
        self.backing.paint(fill, "" if classic else palette["border"], look.px(self, 1))
        self.label.configure(background=fill, foreground=palette["text" if self.bar.enabled else "text_disabled"], font=look.font(self))
        self._write_title()
        self.grip.invalidate()
        self.chevron.invalidate()
        self._ground.paint()


# -- the bar -----------------------------------------------------------------------------------------------------


@dataclass
class _Drag:
    """A press on a gripper, and the arrangement it began with."""

    band: Band
    start: tuple[int, int]
    rows: list[list[str]]
    wanted: dict[str, int | None]
    before: dict[str, Any]
    lines: list[tuple[list[Band], list[int], int, int]] = field(default_factory=list)  # bands, sizes, top and bottom of a row
    going: bool = False
    keys: str = ""  # the path of the widget with the keyboard, which has the binding tag of the drag


class CoolBar(look.StateOption, tk.Frame):
    """A bar of movable bands. See the module text. ``side`` says at which edge of the window it stands: the line that
    parts it from the page is at the other side. ``state="disabled"`` also disables what is on the bands."""

    on_layout: Callable[[], Any] | None = None

    def __init__(self, master: tk.Misc, side: str = "top", orient: str = "horizontal", locked: bool = False, state: str = "normal",
                 **options: Any) -> None:
        if orient != "horizontal" or side in ("left", "right"):
            asked = f"orient={orient!r}" if orient != "horizontal" else f"side={side!r}"
            raise ValueError(f"a CoolBar is horizontal, at the top or the bottom of a window; a vertical one is not supported ({asked})")
        if side not in SIDES:
            raise ValueError(f"side must be one of {', '.join(SIDES)}, not {side!r}")
        self._init_state(self._check_state(state))
        options.setdefault("width", look.px(master, 400))
        options.setdefault("height", look.px(master, 16))
        super().__init__(master, borderwidth=0, highlightthickness=0, **options)
        self.side = side
        self._locked = bool(locked)
        self._bands: dict[str, Band] = {}
        self._prepared: dict[str, Band] = {}  # made by ``body`` and not added yet
        self._rows: list[list[str]] = []  # hidden bands too
        self._lines: list[tuple[list[Band], list[int], int, int]] = []  # what is on the screen, as in ``_Drag``
        self._stop = ""  # the band whose gripper Tab reaches
        self._drag: _Drag | None = None
        self._queued = self._told = self._checking = False
        self._sizes: dict[str, tuple[int, int]] = {}  # what the contents asked for when the bands were placed
        self._width = 0
        self._ground = overlay.Ground(self, chosen="background" in options or "bg" in options, repaint=self._restyle)
        self.line = tk.Frame(self, borderwidth=0)
        self.menu = PopupMenu(self)
        self._top = self.winfo_toplevel()
        aqua, x11 = (self.tk.call("tk", "windowingsystem") == name for name in ("aqua", "x11"))
        self._menu_button = 2 if aqua else 3
        # <ButtonPress> without a number: a binding for one button would hide the one that closes open menus.
        self._bindings = [(sequence, self._top.bind(sequence, handler, add="+")) for sequence, handler in (
            ("<ButtonPress>", self._pressed_anywhere), ("<Map>", self._part_shown), ("<FocusIn>", self._focus_came),
            *((key, self._menu_by_key) for key in ("<Shift-F10>", *(("<Menu>",) if x11 else ()))))]
        self.bind("<Configure>", self._resized, add="+")
        self.bind("<Destroy>", self._gone, add="+")
        look.follow(self, self._restyle)
        self._restyle()

    # -- the bands -------------------------------------------------------------------------------------------

    def body(self, name: str) -> tk.Frame:
        """The frame that holds the content of a band. For a name that is not added yet it is made, so that a widget can be
        created in it and passed to ``add``."""
        if name in self._bands:
            return self._bands[name].body
        if name not in self._prepared:
            self._check_new(name)
            self._prepared[name] = Band(self, name)
        return self._prepared[name].body

    def _check_new(self, name: Any) -> None:
        if not isinstance(name, str) or not name or name in self._bands:
            raise ValueError(f"name must be a new, non-empty text, not {name!r}")

    def add(self, name: str, build_or_widget: Callable[[tk.Frame], tk.Widget] | tk.Widget, title: str = "", show_title: bool = False,
            min_width: int | None = None, ideal_width: int | None = None, overflow: Callable[[int], Iterable[Any]] | None = None,
            new_row: bool = False, visible: bool = True) -> Band:
        """Add a band at the end of the last row, or on a new one, and return it.

        ``build_or_widget`` is a widget class or a function that is called with the parent and returns the content, or a widget
        that was created in ``bar.body(name)``. ``title`` is its name in the list of bands; ``show_title`` also writes it on the
        band. ``min_width`` and ``ideal_width`` are the room for the content; without them the content says what it needs.
        ``overflow`` is explained in the module text."""
        self._check_new(name)
        for option, value in (("min_width", min_width), ("ideal_width", ideal_width)):
            if value is not None:
                ctl.whole(value, option, 1, WIDEST)
        if min_width is not None and ideal_width is not None and ideal_width < min_width:
            raise ValueError(f"ideal_width must be at least min_width ({min_width}), not {ideal_width}")
        if overflow is not None and not callable(overflow):
            raise ValueError(f"overflow must be a function or None, not {overflow!r}")
        if isinstance(build_or_widget, tk.Misc):
            if name not in self._prepared or build_or_widget.master is not self._prepared[name].body:
                raise ValueError(f"build_or_widget must be created in bar.body({name!r}), or be a function that gets it: {build_or_widget} has another parent")
        elif not callable(build_or_widget):
            raise ValueError(f"build_or_widget must be a function, a widget class or a widget, not {build_or_widget!r}")
        body = self.body(name)
        band = self._prepared[name]
        try:
            content = build_or_widget if isinstance(build_or_widget, tk.Misc) else build_or_widget(body)
            if not isinstance(content, tk.Widget) or content.master is not body:
                raise ValueError(f"build_or_widget must return a widget created in the parent it gets, not {content!r}")
        except Exception:
            del self._prepared[name]
            band.destroy()
            raise
        self._cancel_drag()
        del self._prepared[name]
        band.overflow, band.min_width, band.ideal_width = overflow, min_width, ideal_width
        band.show_title, band.shown = bool(show_title), bool(visible)
        band._hold(content)
        self._bands[name] = band
        band.title = title or name
        if new_row or not self._rows:
            self._rows.append([name])
        else:
            self._rows[-1].append(name)
        content.bind("<Configure>", lambda _event: self._check_later(), add="+")
        content.bind("<Destroy>", lambda event: self._content_gone(band) if event.widget is content else None, add="+")
        band._apply_enabled()
        return band

    def band(self, name: str) -> Band:
        found = self._bands.get(name) if isinstance(name, str) else None
        if found is None:
            raise ValueError(f"name must be the name of a band, not {name!r}")
        return found

    def names(self) -> list[str]:
        """The names of all bands, hidden ones too, in the order of the layout."""
        return [name for row in self._rows for name in row]

    def rows(self) -> list[list[str]]:
        """The names in each row, hidden ones too."""
        return [list(row) for row in self._rows]

    def remove(self, name: str) -> None:
        """Take a band away for good and destroy its content."""
        band = self.band(name)
        self._forget(band)
        band.destroy()

    def _content_gone(self, band: Band) -> None:
        if self._bands.get(band.key) is band:
            self._forget(band)
            if look.alive(self):
                look.later(band, band.destroy)

    def _forget(self, band: Band) -> None:
        self._cancel_drag()
        self._release_focus(band)
        del self._bands[band.key]
        self._sizes.pop(band.key, None)
        self._set_rows([[name for name in row if name != band.key] for row in self._rows])
        self._changed_layout()

    # -- showing, hiding and locking ---------------------------------------------------------------------------

    def is_visible(self, name: str) -> bool:
        return self.band(name).shown

    def show(self, name: str) -> None:
        self._set_shown(self.band(name), True)

    def hide(self, name: str) -> None:
        """Take a band off the bar. It keeps its place for ``show``."""
        self._set_shown(self.band(name), False)

    def _set_shown(self, band: Band, shown: bool) -> None:
        if band.shown != shown:
            self._cancel_drag()
            if not shown:
                self._release_focus(band)
            band.shown = shown
            self._changed_layout()

    @property
    def locked(self) -> bool:
        """Whether the bands have no grippers and stay where they are."""
        return self._locked

    @locked.setter
    def locked(self, locked: Any) -> None:
        if bool(locked) != self._locked:
            self._cancel_drag()
            for band in self._bands.values():
                self._release_focus(band.grip)
            self._locked = bool(locked)
            self._changed_layout()

    def _release_focus(self, part: tk.Misc) -> None:
        """The keyboard does not stay in something that is about to disappear."""
        try:
            path = str(self.tk.call("focus"))
        except tk.TclError:
            return
        if look.alive(self) and _inside(path, part):
            self._top.focus_set()

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._cancel_drag()
            self.menu.close()
        for band in self._bands.values():
            band._apply_enabled()
        self._rove()

    # -- moving from code -----------------------------------------------------------------------------------------

    def move(self, name: str, row: int, index: int | None = None, new_row: bool = False) -> None:
        """Put a band into a row, before the band that is at ``index`` without it, or at the end. ``row`` counts the rows as
        they are now; one past the last makes a new row, and so does ``new_row``, before the one that is there."""
        self.band(name)
        ctl.whole(row, "row", 0, len(self._rows))
        target = None if new_row or row == len(self._rows) else row
        others = [] if target is None else [other for other in self._rows[target] if other != name]
        if index is not None:
            ctl.whole(index, "index", 0, len(others))
        self._cancel_drag()
        rows = [[other for other in line if other != name] for line in self._rows]
        if target is None:
            rows.insert(row, [name])
        else:
            rows[target].insert(len(others) if index is None else index, name)
        self._set_rows(rows)
        self._changed_layout()

    def toggle_width(self, name: str) -> None:
        """Give a band the largest width its row allows, or its minimum when it has that already."""
        band = self.band(name)
        self._flush()
        line = next((line for line in self._lines if band in line[0]), None)
        if line is None:
            return
        bands, sizes = line[0], line[1]
        least, room, index = [each._least() for each in bands], sum(sizes), bands.index(band)
        if len(bands) == 1 or sum(least) >= room:
            return
        largest = room - sum(least) + least[index]
        if sizes[index] < largest:
            sizes = [*least[:index], largest, *least[index + 1:]]
        else:
            others = [each for each in bands if each is not band]
            sizes = fit_row([each._natural() if each.wanted is None else each._chrome() + each._ideal() for each in others],
                            [each._least() for each in others], room - least[index])
            sizes.insert(index, least[index])
        self._keep_widths(bands, sizes)
        self._changed_layout()

    def open_overflow(self, name: str) -> bool:
        """Open the menu of what is cut off on a band, as its chevron does. False when nothing is cut off."""
        return self.band(name).open_overflow()

    def _set_rows(self, rows: list[list[str]]) -> None:
        self._rows = [row for row in rows if row]

    @staticmethod
    def _keep_widths(bands: list[Band], sizes: list[int]) -> None:
        """Remember the widths as chosen. The last band has the rest of the row: that is no choice of the user."""
        for band, size in zip(bands, sizes):
            band._keep_width(min(size, band._natural()) if band is bands[-1] else size)

    # -- arranging --------------------------------------------------------------------------------------------------

    def _gap(self) -> int:
        """The room between two bands and around them."""
        return look.px(self, 2 if paint.shape_of(self).classic else 4)

    def _arrange_later(self) -> None:
        if not self._queued and look.alive(self):
            self._queued = True
            look.later(self, self._flush)

    def _flush(self) -> None:
        if self._queued:
            self._arrange()

    def _arrange(self) -> None:
        self._queued = False
        if self._width <= 1:
            self._width = self.winfo_width() if self.winfo_width() > 1 else self.winfo_reqwidth()
        gap, rule = self._gap(), 0 if paint.shape_of(self).classic else look.px(self, 1)
        y = gap + (rule if self.side == "bottom" else 0)
        self._lines, order = [], []
        for row in self._rows:
            bands = [self._bands[name] for name in row if self._bands[name].shown]
            if not bands:
                continue
            sizes = fit_row([band._natural() for band in bands], [band._least() for band in bands], self._width - gap)  # each with a gap after it
            high, x = max(band._tall() for band in bands), gap
            for band, size in zip(bands, sizes):
                band.place(x=x, y=y, width=max(1, size - gap), height=high)
                band._lay(size - gap, high)
                x += size
            self._lines.append((bands, sizes, y, y + high))
            order += bands
            y += high + gap
        for band in self._bands.values():
            if not band.shown:
                band.menu.close()
                band.place_forget()
        if not order:
            y += look.px(self, 8)  # room for the right click that brings a band back
        if rule:
            self.line.place(x=0, y=y if self.side == "top" else 0, relwidth=1, height=rule)
            y += rule if self.side == "top" else 0
        else:
            self.line.place_forget()
        for band in order:  # Tab follows the stacking order
            tk.Misc.lift(band)
        if int(self.cget("height")) != y:
            self.configure(height=y)
        self._sizes = {name: self._asked(band) for name, band in self._bands.items()}
        self._rove()

    def _resized(self, event: tk.Event) -> None:
        if event.widget is self and event.width != self._width:
            self._width = event.width
            self._arrange()  # at once, so that nothing is drawn at the old places first

    @staticmethod
    def _asked(band: Band) -> tuple[int, int]:
        return band.content.winfo_reqwidth(), band.content.winfo_reqheight()

    def _check_later(self) -> None:
        """Look a moment later whether a content asks for another size. Tk reports only the size a widget has, not the one
        it asks for, so everything that moves or appears in a content leads here."""
        if not self._checking and look.alive(self):
            self._checking = True
            look.later(self, self._check, CHECK_MS)

    def _check(self) -> None:
        self._checking = False
        if any(self._sizes.get(name) != self._asked(band) for name, band in self._bands.items()):
            self._arrange()

    def _band_of(self, widget: Any) -> Band | None:
        """The band whose content is or holds ``widget``."""
        path = str(widget)
        if not path.startswith(f"{self}."):
            return None
        return next((band for band in self._bands.values() if _inside(path, band.content)), None)

    def _part_shown(self, event: tk.Event) -> None:
        band = self._band_of(event.widget)
        if band is None:
            return
        path = str(event.widget)[len(str(band.content)) + 1:].partition(".")[0]
        if path and path not in band._seen:
            band._seen.add(path)
            child = self.nametowidget(f"{band.content}.{path}")

            def gone(event: tk.Event) -> None:
                if event.widget is child:
                    band._seen.discard(path)
                    self._check_later()

            child.bind("<Configure>", lambda _event: self._check_later(), add="+")
            child.bind("<Destroy>", gone, add="+")
        if not self.enabled:
            band._switch_off_content()  # what appears on a disabled bar is disabled too
        self._check_later()

    def _focus_came(self, event: tk.Event) -> None:
        """Bring a part that is cut off into view while it has the keyboard."""
        for band in self._bands.values():
            if band.overflow is not None and band.shown:
                inside = isinstance(event.widget, tk.Misc) and event.widget is not band.content and _inside(str(event.widget), band.content)
                band._show_part(event.widget if inside else None)

    def _restyle(self) -> None:
        self._ground.paint()
        self.line.configure(background=look.colours(self)["border"])
        for band in self._bands.values():
            band._restyle()
        self._arrange_later()

    # -- the keyboard ---------------------------------------------------------------------------------------------------

    def _grips(self) -> list[Band]:
        return [] if self._locked else [band for line in self._lines for band in line[0]]

    def _rove(self) -> None:
        """Give one gripper the Tab stop."""
        able = self._grips() if self.enabled else []
        if self._stop not in [band.key for band in able]:
            self._stop = able[0].key if able else ""
        for band in self._bands.values():
            tk.Canvas.configure(band.grip, takefocus=1 if band.key == self._stop else 0)

    def _stop_at(self, band: Band) -> None:
        self._stop = band.key
        self._rove()

    def _movable(self) -> bool:
        return self.enabled and not self._locked

    def _walk(self, band: Band, step: int) -> str:
        grips = self._grips()
        if self.enabled and band in grips:
            grips[max(0, min(grips.index(band) + step, len(grips) - 1))].grip.focus_set()
        return "break"

    def _nudge(self, band: Band, step: int) -> str:
        """Ctrl and an arrow: move the left edge of a band."""
        self._flush()
        line = next((line for line in self._lines if band in line[0]), None)
        if self._movable() and line is not None:
            bands, sizes = line[0], line[1]
            index = bands.index(band)
            moved = slide(sizes, [each._least() for each in bands], index, sum(sizes[:index]) + step * look.px(self, STEP))
            if moved != sizes:
                self._keep_widths(bands, moved)
                self._changed_layout()
        return "break"

    def _carry(self, band: Band, across: int, down: int) -> str:
        """Shift and an arrow: move a band one place along its row, or to the next row and at the end to a new one."""
        self._flush()
        number = next((number for number, line in enumerate(self._lines) if band in line[0]), -1)
        if not self._movable() or number < 0:
            return "break"
        bands = self._lines[number][0]
        others = [each for each in bands if each is not band]
        rows = None
        if across:
            index = bands.index(band) + across
            if 0 <= index < len(bands):
                rows = self._rows_with(band, others, index)
        elif 0 <= number + down < len(self._lines):
            target = self._lines[number + down][0]
            rows = self._rows_with(band, target, len(target))
        elif others:
            rows = self._rows_with(band, others, -1, below=down > 0)
        if rows is not None:
            self._set_rows(rows)
            self._changed_layout()
        return "break"

    def _rows_with(self, band: Band, others: list[Band], index: int, below: bool = False) -> list[list[str]]:
        """The rows with ``band`` at ``index`` among ``others``, the visible bands of one row; -1 makes a new row above or
        below theirs. Hidden bands keep their places."""
        rows = [[name for name in row if name != band.key] for row in self._rows]
        number = next(number for number, row in enumerate(rows) if others[0].key in row)
        if index < 0:
            rows.insert(number + below, [band.key])
        else:
            row = rows[number]
            row.insert(row.index(others[index].key) if index < len(others) else row.index(others[-1].key) + 1, band.key)
        return rows

    # -- the list of bands ---------------------------------------------------------------------------------------------

    def menu_entries(self) -> list[Any]:
        """The entries of the context menu: every band with a check mark while it is visible, and the lock."""
        def flip(band: Band) -> None:
            if self._bands.get(band.key) is band:
                self._set_shown(band, not band.shown)

        def lock() -> None:
            self.locked = not self._locked

        found: list[Any] = [MenuItem(self._bands[name].title, lambda band=self._bands[name]: flip(band), checked=self._bands[name].shown)
                            for name in self.names()]
        return [*found, *([SEPARATOR] if found else []), MenuItem("Lock the bands", lock, checked=self._locked)]

    def open_menu(self, x: int | None = None, y: int | None = None) -> None:
        """Open the list of bands at a place on the screen, or at the corner of the bar."""
        if self.enabled:
            self._cancel_drag()
            self.menu.items = self.menu_entries()  # type: ignore[assignment]
            self.menu.open_at(self.winfo_rootx() + look.px(self, 12) if x is None else x, self.winfo_rooty() + look.px(self, 12) if y is None else y)

    def _wants_menu(self, widget: Any) -> bool:
        """Whether a right click on ``widget`` is for the bar: on the bar, a band or a toolbar, and not on a field or on
        something with a context menu of its own."""
        if not isinstance(widget, tk.Misc) or not _inside(str(widget), self) or widget.bind(f"<Button-{self._menu_button}>"):
            return False
        band = self._band_of(widget)
        if band is None:
            return True
        tool = widget.master is band.content and isinstance(widget, ctl.Control) and isinstance(band.content, (Toolbar, MenuBar))
        return tool or widget is band.content and widget.winfo_class() in _PLAIN

    def _pressed_anywhere(self, event: tk.Event) -> None:
        if event.num == self._menu_button and self._wants_menu(event.widget):
            self.open_menu(event.x_root, event.y_root)

    def _menu_by_key(self, event: tk.Event) -> str | None:
        if not self.enabled or not self._wants_menu(event.widget):
            return None
        self.open_menu(event.widget.winfo_rootx() + look.px(self, 12), event.widget.winfo_rooty() + look.px(self, 12))
        self.menu.move(1)
        return "break"

    # -- dragging ----------------------------------------------------------------------------------------------------------

    def _toggled(self, band: Band) -> str:
        if self._movable():
            self._cancel_drag()
            self.toggle_width(band.key)
        return "break"

    def _press(self, band: Band, event: tk.Event) -> None:
        self._cancel_drag()
        self._flush()
        if self._movable() and any(band in line[0] for line in self._lines):
            self._drag = _Drag(band, (event.x_root, event.y_root), self.rows(), {name: each.wanted for name, each in self._bands.items()},
                               self.layout(), list(self._lines))

    def _motion(self, event: tk.Event) -> None:
        drag = self._drag
        if drag is None:
            return
        dx, dy = event.x_root - drag.start[0], event.y_root - drag.start[1]
        if not drag.going:
            if max(abs(dx), abs(dy)) < DRAG_DISTANCE:
                return
            self._begin(drag)
        self._drop_at(drag, dx, dy)
        self._arrange()

    def _begin(self, drag: _Drag) -> None:
        drag.going = True
        path = str(self.tk.call("focus"))
        if not path:
            drag.band.grip.focus_force()
            path = str(drag.band.grip)
        # The keys go to this tag first: the keyboard stays where it is and Escape still reaches the drag.
        drag.keys, tag = path, f"TkRadBands{id(self)}"
        self._escape = self.bind_class(tag, "<Escape>", lambda _event: (self._cancel_drag(), "break")[1])
        self.tk.call("bindtags", path, (tag, *self.tk.splitlist(self.tk.call("bindtags", path))))

    def _drop_at(self, drag: _Drag, dx: int, dy: int) -> None:
        """Arrange the bands as if the drag ended here. It always starts from the arrangement at the press, so the way the
        pointer took does not matter and nothing jumps back and forth when the rows change under it."""
        self._rows = [list(row) for row in drag.rows]
        for name, wanted in drag.wanted.items():
            self._bands[name].wanted = wanted
        band, lines = drag.band, drag.lines
        origin = next(number for number, line in enumerate(lines) if band in line[0])
        bands, sizes, top, bottom = lines[origin]
        left, middle = sum(sizes[:bands.index(band)]) + dx, (top + bottom) / 2 + dy
        edge = look.px(self, 4)
        number = next((number for number, line in enumerate(lines) if middle < line[3] + edge), len(lines))
        above = number < len(lines) and middle < lines[number][2] + (edge if number else 0)
        if number == len(lines) or above:  # a row of its own: below the last one, above the first or between two
            target = [each for each in lines[min(number, len(lines) - 1)][0] if each is not band]
            below = number == len(lines)
            if target:  # else it is alone in that row, and the row is its own already
                self._set_rows(self._rows_with(band, target, -1, below=below))
            return
        old, old_sizes = lines[number][0], lines[number][1]
        others = [each for each in old if each is not band]
        if not others:
            return
        room = sum(old_sizes)
        starts = {each: sum(old_sizes[:place]) for place, each in enumerate(old)}
        halves = {each: starts[each] + min(size, each._natural()) / 2 for each, size in zip(old, old_sizes)}
        if number == origin:
            index = here = old.index(band)
            while index > 0 and left < starts[others[index - 1]] + others[index - 1]._least() / 2:
                index -= 1
            while index < len(others) and left > halves[others[index]]:
                index += 1
            known = dict(zip(old, old_sizes))
            order = [*others[:index], band, *others[index:]]
            moved = [known[each] for each in order]
            if index != here:
                moved = fit_row([min(known[each], each._natural()) for each in order], [each._least() for each in order], room)
        else:
            index = sum(1 for each in others if halves[each] <= left)
            order = [*others[:index], band, *others[index:]]
            moved = fit_row([each._natural() for each in order], [each._least() for each in order], room)
        least = [each._least() for each in order]
        if sum(least) <= room:
            self._keep_widths(order, slide(moved, least, index, left))
        self._set_rows(self._rows_with(band, others, index))

    def _release(self) -> None:
        drag = self._drag
        self._end_drag()
        if drag is not None and drag.going and self.layout() != drag.before:
            self._tell()

    def _cancel_drag(self) -> None:
        """Everything as it was before the drag."""
        drag = self._drag
        self._end_drag()
        if drag is not None and drag.going:
            self._set_rows(drag.rows)
            for name, wanted in drag.wanted.items():
                self._bands[name].wanted = wanted
            self._arrange_later()

    def _end_drag(self) -> None:
        drag, self._drag = self._drag, None
        if drag is None or not drag.keys:
            return
        tag = f"TkRadBands{id(self)}"
        try:
            if self.tk.getboolean(self.tk.call("winfo", "exists", drag.keys)):
                tags = self.tk.splitlist(self.tk.call("bindtags", drag.keys))
                self.tk.call("bindtags", drag.keys, tuple(str(part) for part in tags if str(part) != tag))
            self.unbind_class(tag, "<Escape>")
        except tk.TclError:
            return  # the application is going away
        look.drop_commands(self, [self._escape])

    # -- saving ----------------------------------------------------------------------------------------------------------------

    def layout(self) -> dict[str, Any]:
        """The arrangement as a dictionary that ``json`` can store: the rows, the widths the user chose (None where the content
        decides), the hidden bands and the lock."""
        return {"version": LAYOUT_VERSION, "rows": self.rows(), "widths": {name: self._bands[name].wanted for name in self.names()},
                "hidden": [name for name in self.names() if not self._bands[name].shown], "locked": self._locked}

    def restore(self, layout: Any) -> None:
        """Arrange the bands as ``layout()`` recorded. Bands that no longer exist are ignored, bands the record does not name
        go below the others, and what is damaged is left out. Data that is no layout at all is a ``ValueError`` and
        changes nothing."""
        if not isinstance(layout, dict) or not isinstance(layout.get("rows"), (list, tuple)):
            raise ValueError(f"layout must be a dictionary made by CoolBar.layout(), not {str(layout)[:80]!r}")
        if layout.get("version") != LAYOUT_VERSION:
            raise ValueError(f"layout must have version {LAYOUT_VERSION}, not {layout.get('version')!r}")
        self._cancel_drag()
        placed: set[str] = set()
        rows: list[list[str]] = []
        for saved in layout["rows"]:
            rows.append([])
            for name in saved if isinstance(saved, (list, tuple)) else ():
                if isinstance(name, str) and name in self._bands and name not in placed:
                    placed.add(name)
                    rows[-1].append(name)
        self._set_rows([*rows, *([name for name in row if name not in placed] for row in self._rows)])
        widths, hidden = layout.get("widths"), layout.get("hidden")
        for name in placed:
            band = self._bands[name]
            width = widths.get(name) if isinstance(widths, dict) else None
            band.wanted = width if isinstance(width, int) and not isinstance(width, bool) and 0 < width <= WIDEST else None
            if isinstance(hidden, (list, tuple)):
                band.shown = name not in hidden
                if not band.shown:
                    self._release_focus(band)
        if isinstance(layout.get("locked"), bool):
            self.locked = layout["locked"]
        self._changed_layout()

    # -- telling ------------------------------------------------------------------------------------------------------------------

    def _changed_layout(self) -> None:
        self._arrange_later()
        self._tell()

    def _tell(self) -> None:
        """Report a changed arrangement, once for any number of changes in a row."""
        if not self._told and look.alive(self):
            self._told = True
            look.later(self, self._report)

    def _report(self) -> None:
        self._told = False
        self._flush()
        self.event_generate("<<LayoutChanged>>")
        if self.on_layout is not None and look.alive(self):
            self.on_layout()

    def _gone(self, event: tk.Event) -> None:
        if event.widget is self:
            self._end_drag()
            for sequence, identifier in self._bindings:
                look.unbind(self._top, sequence, identifier)
            self._bindings = []


def _inside(path: str, widget: tk.Misc) -> bool:
    return path == str(widget) or path.startswith(f"{widget}.")


__all__ = ["Band", "CoolBar", "fit_row", "slide"]
