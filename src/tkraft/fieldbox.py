"""What the fields and pickers are built from. Standard library only.

``FieldBox``    a rounded box around a flat entry, with icons or labels at its sides. It draws the normal, hover,
                focused, invalid, read-only and disabled looks and passes the entry's methods on.
``FieldIcon``   an icon inside such a box; with a command it is a small button.
``Drop``        the rounded panel that opens under a field.
``RowList``     a drawn list with 32 pixel rows that holds any number of lines.
``ListPanel``   a ``RowList`` and its scrollbar, in a rounded box of their own or inside a ``Drop``.

A binding on a ``FieldBox`` (``field.bind("<Return>", ...)``) also hears the events of the entry in it.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import icons as icons
from . import look as look
from . import overlay as overlay
from . import paint as paint
from . import press as press

HEIGHT = 34  # of a field
ROW = 32  # of a line in a list
EDGE = 10  # free space at the sides of a field
ALIASES = {"bg": "background", "fg": "foreground"}
CHOSEN = ("background", "foreground", "font")


def alive(widget: tk.Misc) -> bool:
    try:
        return bool(widget.winfo_exists())
    except tk.TclError:
        return False


def outside(widget: tk.Misc) -> str:
    """The colour around ``widget``: what its parent shows, also inside a ttk card."""
    return look.behind(widget)


def hover_border(widget: tk.Misc, palette: dict[str, str]) -> str:
    return look.blend(widget, palette["border"], palette["text_muted"], 0.45)


def style_on(widget: tk.Misc, base: str, background: str, **options: Any) -> str:
    """The name of the ttk style ``base`` for a widget that stands on ``background``, with more ``options``."""
    root = widget._root()
    names: dict[tuple[Any, ...], str] = root.__dict__.setdefault("_tkraft_styles_on", {})
    key = (base, background, *sorted((name, str(value)) for name, value in options.items()))
    name = names.setdefault(key, f"On{len(names)}.{base}")
    ttk.Style(widget).configure(name, background=background, **options)
    return name


def paint_bar(bar: ttk.Scrollbar, colour: str) -> None:
    """Put a scrollbar on ``colour``: the theme's own style has the window colour behind the handle."""
    if look.theme_of(bar) is None:
        return
    style, way = ttk.Style(bar), "Vertical" if str(bar.cget("orient")) == "vertical" else "Horizontal"
    name = style_on(bar, "TScrollbar", colour)
    base, full = f"{way}.TScrollbar", f"{way}.{name}"
    style.layout(full, style.layout(base))
    style.configure(full, **{**(style.configure(base) or {}), **dict.fromkeys(
        ("troughcolor", "background", "bordercolor", "lightcolor", "darkcolor"), colour)})
    bar.configure(style=name)


class Edge(look.Backing):
    """A ``Backing`` whose corners also match a ttk parent."""

    def paint(self, fill: str, border: str, width: float = 1) -> None:
        self._look = (fill, border, width, outside(self.master))
        self._draw()


# -- the field --------------------------------------------------------------------------------------


class FieldIcon(tk.Label):
    """An icon in a field. ``command`` runs when it is pressed; it is not in the Tab order, the field has a key for it.
    With ``raised`` it is the button that opens the panel of the field: a classic style draws it as a small grey button
    at the end of the field, pressed in while the mouse button is down."""

    def __init__(self, owner: FieldBox, icon: str, command: Callable[[], Any] | None = None, raised: bool = False) -> None:
        super().__init__(owner, borderwidth=0, highlightthickness=0, padx=0, pady=0, takefocus=0)
        self.icon, self.command, self.raised = icon, command, bool(raised and command is not None)
        self._colours = ("", "", "")
        self._hot = self._held = False
        self._face: tk.PhotoImage | None = None
        if self.raised:
            self.bind("<ButtonRelease-1>", lambda _event: self._hold(False), add="+")
        if command is None:
            self.bind("<Button-1>", lambda _event: owner.entry.focus_set())
        else:
            self.bind("<Button-1>", self._pressed)
            self.bind("<Enter>", lambda _event: self._light(True))
            self.bind("<Leave>", lambda _event: self._light(False))

    def _pressed(self, _event: tk.Event) -> str:
        self._hold(True)
        if self.command is not None:
            self.command()
        return "break"

    def _hold(self, held: bool) -> None:
        if held != self._held and alive(self):
            self._held = held
            self._show()

    def _light(self, hot: bool) -> None:
        self._hot = hot
        self._held = self._held and hot  # the release may go to the panel that opened
        self._show()

    @property
    def is_button(self) -> bool:
        """Whether it is drawn as a grey button now: asked for with ``raised``, in a classic style."""
        return self.raised and paint.shape_of(self).classic

    def paint(self, background: str, colour: str, hot_colour: str) -> None:
        self._colours = (background, colour, hot_colour)
        self._show()

    def _show(self) -> None:
        background, colour, hot_colour = self._colours
        if background:
            size = self.master.px(16)  # type: ignore[union-attr]
            if self.is_button:
                self._face = self._button(size, hot_colour)
                self.configure(background=background, image=self._face)
                return
            self._face = None
            self.configure(background=background, image=icons.image(self, self.icon, size, hot_colour if self._hot else colour))

    def _button(self, size: int, colour: str) -> tk.PhotoImage:
        """The picture of the grey button with the icon on it; the icon moves one pixel while the button is pressed in."""
        side, shift = size + 2 * self.master.px(4), int(self._held)  # type: ignore[union-attr]
        face = paint.box(self, side, side, self.master.px(8), self.master.palette()["window"], relief="pressed" if self._held else "raised")  # type: ignore[union-attr]
        picture = tk.PhotoImage(master=self, width=side, height=side)
        self.tk.call(picture, "copy", face)
        at = (side - size) // 2 + shift
        self.tk.call(picture, "copy", icons.image(self, self.icon, size, colour), "-to", at, at, "-compositingrule", "overlay")
        return picture


class FieldBox(look.StateOption, look.Watchable, tk.Frame):
    """The rounded box. A subclass calls ``_make_entry`` and then ``_finish``, says in ``_parts`` which pieces stand
    before and after the entry now, and colours its own pieces in ``_dress``."""

    STATES = ("normal", "readonly", "disabled")
    PAINTED = ("cursor", "insertbackground", "selectbackground", "selectforeground", "disabledbackground", "disabledforeground", "readonlybackground")
    ENTRY_OPTIONS = ("width", "justify", "show", "takefocus", "exportselection", "insertwidth", "insertborderwidth", "insertofftime", "insertontime",
                     "selectborderwidth", "validate", "validatecommand", "vcmd", "invalidcommand", "invcmd", "xscrollcommand", *PAINTED)
    entry: tk.Entry

    def __init__(self, master: tk.Misc, state: str = "normal", **options: Any) -> None:
        self._check_state(state)
        options = {ALIASES.get(name, name): value for name, value in options.items()}
        self._chosen = {name: options.pop(name) for name in CHOSEN if options.get(name) not in ("", None)}
        self._entry_options = {name: options.pop(name) for name in self.ENTRY_OPTIONS if name in options}
        own = {name: options.pop(name) for name in ("name", "class_") if name in options}
        unknown = set(options) - {"relief", "borderwidth", "bd", "highlightthickness", "highlightcolor", "highlightbackground", *CHOSEN}  # the box draws its own border
        if unknown:
            raise TypeError(f"{type(self).__name__} does not take {', '.join(sorted(unknown))}")
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=0, **own)
        self._init_watch()
        self._init_state(state)
        self._override: dict[str, str] | None = None
        self.design_size = False
        self._invalid = self._hovered = self._entry_focus = False
        self._packed: tuple[Any, ...] = ()
        self.backing = Edge(self)
        self.backing.bind("<Button-1>", lambda _event: self.entry.focus_set())

    def _make_entry(self, variable: tk.StringVar, **options: Any) -> tk.Entry:
        self.entry = tk.Entry(self, textvariable=variable, relief="flat", borderwidth=0, highlightthickness=0,
                              **{**options, **self._entry_options})
        tags = self.entry.bindtags()
        self.entry.bindtags((tags[0], str(self), *tags[1:]))
        self.entry.bind("<FocusIn>", lambda _event: self._focus_changed(True), add="+")
        self.entry.bind("<FocusOut>", lambda _event: self._focus_changed(False), add="+")
        return self.entry

    def _finish(self) -> None:
        """Lay the pieces out and show the state; called once they all exist."""
        self.bind("<Enter>", self._pointer, add="+")
        self.bind("<Leave>", self._pointer, add="+")
        look.follow(self, self.restyle)
        self._apply_enabled()

    # -- the entry's own methods ---------------------------------------------------------------------

    def get(self) -> str:
        return self.entry.get()

    def insert(self, index: Any, text: str) -> None:
        self.entry.insert(index, text)

    def delete(self, first: Any, last: Any = None) -> None:
        self.entry.delete(first, last)

    def index(self, index: Any) -> int:
        return self.entry.index(index)

    def icursor(self, index: Any) -> None:
        self.entry.icursor(index)

    def selection_range(self, start: Any, end: Any) -> None:
        self.entry.selection_range(start, end)

    select_range = selection_range

    def selection_clear(self, **_options: Any) -> None:
        self.entry.selection_clear()

    def focus_set(self) -> None:
        self.entry.focus_set()

    focus = focus_set  # type: ignore[assignment]

    def focus_force(self) -> None:
        self.entry.focus_force()

    # -- options -------------------------------------------------------------------------------------

    def configure(self, cnf: Any = None, **options: Any) -> Any:
        if isinstance(cnf, str):
            name = ALIASES.get(cnf.lstrip("-"), cnf.lstrip("-"))
            return self.entry.configure(name) if name in (*self.ENTRY_OPTIONS, "font", "foreground") else super().configure(name)
        options = {ALIASES.get(name, name): value for name, value in {**(cnf or {}), **options}.items()}
        if not options:
            return super().configure()
        inner = {name: options.pop(name) for name in self.ENTRY_OPTIONS if name in options}
        if inner:
            self.entry.configure(**inner)
        themed = self.palette().values()  # the theme repaints widgets through configure too: that is no choice
        self._entry_options.update({name: value for name, value in inner.items() if value not in themed})
        chosen = {name: options.pop(name) for name in CHOSEN if name in options}
        self._chosen.update({name: value for name, value in chosen.items() if value not in themed and value != ""})
        for name in [name for name, value in chosen.items() if value == ""]:
            self._chosen.pop(name, None)
        result = super().configure(**options) if options else None
        if chosen:
            self.restyle()
        return result

    config = configure

    def cget(self, key: str) -> Any:
        name = ALIASES.get(key.lstrip("-"), key.lstrip("-"))
        return self.entry.cget(name) if name in (*self.ENTRY_OPTIONS, "font", "foreground") else super().cget(name)

    def apply_palette(self, colours: dict[str, str] | None) -> None:
        """Colours handed in by a designer or by the control this field edits for; None goes back to the theme's."""
        self._override = dict(colours) if colours else None
        self.restyle()

    def use_design_size(self) -> None:
        self.design_size = True
        self.restyle()

    @property
    def invalid(self) -> bool:
        """Whether the field has the red outline. A field that checks its own text sets it by itself."""
        return self._invalid

    @invalid.setter
    def invalid(self, wrong: bool) -> None:
        if bool(wrong) != self._invalid:
            self._invalid = bool(wrong)
            self.restyle()

    def _is_invalid(self) -> bool:
        return self._invalid

    def _is_lit(self) -> bool:
        """Whether the box has the outline of the focus."""
        return self._entry_focus

    # -- events --------------------------------------------------------------------------------------

    def _focus_changed(self, focused: bool) -> None:
        self._entry_focus = focused
        self.restyle()

    def _pointer(self, event: tk.Event) -> None:
        if event.widget is not self:
            return  # the same event of the entry, whose bindings include the ones of the box
        inside = event.type == tk.EventType.Enter or (0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height())
        if inside != self._hovered:
            self._hovered = inside
            self.restyle()

    # -- layout and look -----------------------------------------------------------------------------

    def px(self, value: float) -> int:
        return max(1, round(value * (1 if self.design_size else look.px(self, 100) / 100)))

    def palette(self) -> dict[str, str]:
        return look.colours(self, self._override)

    def _parts(self) -> tuple[list[tk.Widget], list[tk.Widget]]:
        """The pieces before and after the entry that show now, from left to right."""
        return [], []

    def _margin(self, piece: tk.Widget) -> int:
        """The space between a piece and the side of the field it stands at."""
        return 5 if isinstance(piece, FieldIcon) and piece.is_button else EDGE

    def _arrange(self) -> None:
        before, after = self._parts()
        spare = max(self.px(8), self.px(HEIGHT) - self.entry.winfo_reqheight())
        plan = (tuple(before), tuple(after), spare, tuple(self._margin(piece) for piece in (*before, *after)))  # a style may move a piece
        if plan == self._packed:
            return
        self._packed = plan
        for child in self.pack_slaves():
            if child is not self.entry:
                child.pack_forget()
        edge, gap = self.px(EDGE), self.px(8)
        self.entry.pack(side="left", fill="both", expand=True, pady=(spare // 2, spare - spare // 2),
                        padx=(0 if before else edge, 0 if after else edge))
        for index, piece in enumerate(reversed(after)):  # all before the entry, so that a narrow field squeezes the entry
            piece.pack(side="right", padx=(gap, 0 if index else self.px(self._margin(piece))), before=self.entry)
        for index, piece in enumerate(before):
            piece.pack(side="left", padx=(0 if index else self.px(self._margin(piece)), gap), before=self.entry)

    def _apply_enabled(self) -> None:
        self.entry.configure(state=self.state)
        self.restyle()

    def restyle(self) -> None:
        """Colour everything for the present state and theme."""
        if not alive(self):
            return
        palette, state = self.palette(), self.state
        plain = palette["surface"] if state == "normal" else palette["surface_alt"]
        field = str(self._chosen.get("background", plain)) if state == "normal" else plain
        ink = palette["text_disabled"] if state == "disabled" else str(self._chosen.get("foreground", palette["text"]))
        muted = palette["text_disabled"] if state == "disabled" else palette["text_muted"]
        lit = self._is_lit() and state != "disabled"
        edge = look.field_edge(self, palette, lit, self._is_invalid() and state != "disabled")
        if self._hovered and state == "normal" and edge[0] == palette["border"]:
            edge = (hover_border(self, palette), edge[1])
        tk.Frame.configure(self, background=field)
        self.backing.paint(field, *edge)
        self.entry.configure(
            background=field, disabledbackground=field, readonlybackground=field, foreground=ink, disabledforeground=ink,
            insertbackground=ink, selectbackground=palette["accent"], selectforeground=palette["accent_text"],
            font=self._chosen.get("font") or look.font(self), cursor="xterm" if state != "disabled" else "arrow")
        kept = {name: value for name, value in self._entry_options.items() if name in self.PAINTED}
        if kept:
            self.entry.configure(**kept)
        self._dress(palette, field, ink, muted)
        self._arrange()

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        """Colour the pieces a subclass added."""
        placeholder = getattr(self.entry, "_tkrad_placeholder", None)
        if placeholder is not None:
            placeholder.refresh()


# -- the panel under a field --------------------------------------------------------------------------


class Drop(look.Popup):
    """A rounded panel under its owner. Put the contents in ``body``, which has the ``surface`` colour."""

    SHADOW = 3  # its room is also the gap to the field

    def __init__(self, owner: tk.Misc, on_close: Callable[[], None] | None = None, radius: int = 8,
                 palette: dict[str, str] | None = None) -> None:
        super().__init__(owner, on_close)
        self._handed = palette
        self.sheet = overlay.Sheet(self, radius=radius, shadow=self.SHADOW)
        self.body = tk.Frame(self, borderwidth=0, highlightthickness=0)
        self.body.pack(fill="both", expand=True, padx=self.sheet.inset, pady=self.sheet.inset)
        look.follow(self, self.restyle)
        self.restyle()

    def restyle(self) -> None:
        palette = look.colours(self.owner, self._handed)
        self.body.configure(background=palette["surface"])
        self.sheet.paint(palette["surface"], palette["border"])
        if self.winfo_viewable():
            look.later(self, self._cover)  # once the widgets behind it have their new colours

    def _cover(self) -> None:
        """Paint what lies behind the corners and the shadow: a window has no transparent pixels on X11."""
        self.sheet.cover(overlay.behind(self.owner.winfo_toplevel(), self.winfo_x(), self.winfo_y(), self.winfo_width(), self.winfo_height()))

    def show(self, width: int | None = None, align: str = "left") -> None:
        """Open under the owner, or above it when the screen has no room below. ``width`` is that of the panel."""
        self.update_idletasks()  # may run a callback that closes this very window
        if not self.is_open:
            return
        owner, pad = self.owner, self.sheet.pad
        screen_wide, screen_high = owner.winfo_screenwidth(), owner.winfo_screenheight()
        wide = min(max((width or owner.winfo_width()) + 2 * pad, self.winfo_reqwidth()), screen_wide)
        high = min(self.winfo_reqheight(), screen_high)
        x = owner.winfo_rootx() + (owner.winfo_width() - wide + pad if align == "right" else -pad)
        y = owner.winfo_rooty() + owner.winfo_height()
        if y + high > screen_high and owner.winfo_rooty() - high >= 0:
            y = owner.winfo_rooty() - high
        x, y = max(0, min(x, screen_wide - wide)), max(0, min(y, screen_high - high))
        self.geometry(f"{wide}x{high}+{x}+{y}")
        self.sheet.cover(overlay.behind(owner.winfo_toplevel(), x, y, wide, high))
        self.deiconify()
        self.lift()


# -- lists --------------------------------------------------------------------------------------------


class RowList(ctl.Control):
    """Lines of text, drawn. ``rows`` are the texts, ``chosen`` the numbers of the selected ones and ``current`` the row
    the keys act on (-1 for none). ``mode`` is ``browse`` (one row) or ``extended`` (Shift and Ctrl choose more).

    ``on_pick(row)`` runs when a row is clicked, ``on_scroll(first, last)`` tells a scrollbar where the view is.
    ``marked`` is a row that gets a tick at its right side."""

    MODES = ("browse", "extended")
    default_size = (180, 4 * ROW)

    def __init__(self, master: tk.Misc, rows: Iterable[str] = (), mode: str = "browse", empty_text: str = "", focusable: bool = True,
                 state: str = "normal", **options: Any) -> None:
        if mode not in self.MODES:
            raise ValueError(f"mode must be one of {', '.join(self.MODES)}, not {mode!r}")
        self.mode, self.empty_text, self.focusable = mode, str(empty_text), bool(focusable)
        self._rows = [str(row) for row in rows]
        self._chosen_rows: set[int] = set()
        self._current = self._anchor = -1
        self._top = 0
        self._hot = -1
        self._marked = -1
        self._shown_range: tuple[float, float] | None = None
        self.on_pick: Callable[[int], Any] | None = None
        self.on_scroll: Callable[[str, str], Any] | None = None
        super().__init__(master, state=state, **options)
        self.listen("<Motion>", self._pointer_moved)
        self.listen("<Leave>", lambda _event: self._heat(-1))
        self.listen("<ButtonPress-1>", self._pointer_pressed)
        self.listen("<B1-Motion>", self._pointer_dragged)
        self.listen("<ButtonRelease-1>", self._pointer_released)
        self.listen("<MouseWheel>", lambda event: self._wheel(-3 if event.delta > 0 else 3))
        self.listen("<Button-4>", lambda _event: self._wheel(-3))
        self.listen("<Button-5>", lambda _event: self._wheel(3))
        self.listen("<Configure>", lambda _event: self._scrolled())
        self.listen("<Key>", self._key_pressed)

    # -- contents -----------------------------------------------------------------------------------

    @property
    def rows(self) -> list[str]:
        return list(self._rows)

    @rows.setter
    def rows(self, rows: Iterable[str]) -> None:
        """New contents: nothing is chosen, and the view and the current row stay where they were if they can."""
        self._rows = [str(row) for row in rows]
        self._chosen_rows = set()
        self._hot = self._marked = self._anchor = -1
        self._current = min(self._current, len(self._rows) - 1)
        self._scrolled()

    @property
    def chosen(self) -> list[int]:
        return sorted(self._chosen_rows)

    @chosen.setter
    def chosen(self, rows: Iterable[int]) -> None:
        wanted = {ctl.whole(row, "chosen", 0, max(0, len(self._rows) - 1)) for row in rows}
        self._chosen_rows = wanted if self._rows else set()
        self.invalidate()

    @property
    def current(self) -> int:
        return self._current

    @current.setter
    def current(self, row: int) -> None:
        self._current = ctl.whole(row, "current", -1, len(self._rows) - 1)
        self.invalidate()

    @property
    def marked(self) -> int:
        return self._marked

    @marked.setter
    def marked(self, row: int) -> None:
        self._marked = row
        self.invalidate()

    # -- places -------------------------------------------------------------------------------------

    @property
    def row_height(self) -> int:
        return max(self.px(ROW), self.font().metrics("linespace") + self.px(8))

    @property
    def top(self) -> int:
        """The first row in view."""
        return self._top

    @top.setter
    def top(self, row: int) -> None:
        self._top = row
        self._scrolled()

    def _page(self) -> int:
        """How many whole rows fit."""
        high = self.winfo_height() if self.winfo_height() > 3 else int(self.cget("height"))
        return max(1, high // self.row_height)

    def row_at(self, y: int) -> int:
        """The number of the row at a height, or -1."""
        row = self._top + y // self.row_height
        return row if y >= 0 and row < len(self._rows) else -1

    def row_box(self, row: int) -> tuple[int, int, int, int] | None:
        """Left, top, width and height of a row in view, or None."""
        if not self._top <= row < min(len(self._rows), self._top + self._page() + 1):
            return None
        return 0, (row - self._top) * self.row_height, self.winfo_width(), self.row_height

    def see(self, row: int) -> None:
        """Scroll as little as needed to show a row."""
        if row < self._top:
            self.top = row
        elif row >= self._top + self._page():
            self.top = row - self._page() + 1

    def scroll_to(self, *how: str) -> None:
        """What a scrollbar calls: ``moveto fraction`` or ``scroll number units|pages``."""
        if how[0] == "moveto":
            self.top = round(float(how[1]) * len(self._rows))
        else:
            self.top = self._top + int(how[1]) * (self._page() if how[2].startswith("page") else 1)

    def _scrolled(self) -> None:
        count, page = len(self._rows), self._page()
        self._top = max(0, min(self._top, count - page))
        place = (self._top / count, min(1.0, (self._top + page) / count)) if count else (0.0, 1.0)
        if self.on_scroll is not None and place != self._shown_range:
            self._shown_range = place
            self.on_scroll(str(place[0]), str(place[1]))
        self.invalidate()

    def _wheel(self, rows: int) -> str | None:
        before = self._top
        self.top = before + rows
        return "break" if self._top != before else None  # at the end an outer frame may scroll

    # -- pointer ------------------------------------------------------------------------------------

    def _heat(self, row: int) -> None:
        if row != self._hot:
            self._hot = row
            self.invalidate()

    def _pointer_moved(self, event: tk.Event) -> None:
        self._heat(self.row_at(event.y) if self.enabled else -1)

    def _pointer_pressed(self, event: tk.Event) -> None:
        row = self.row_at(event.y)
        if not self.enabled or row < 0:
            return
        if self.mode == "extended" and event.state & 0x4:
            self._chosen_rows ^= {row}
            self._current = self._anchor = row
            self.invalidate()
        else:
            self._go(row, extend=bool(event.state & 0x1))

    def _pointer_dragged(self, event: tk.Event) -> None:
        if self.enabled and self.mode == "extended" and self._anchor >= 0 and self._rows:
            row = max(0, min(len(self._rows) - 1, self._top + event.y // self.row_height))
            if row != self._current:
                self._go(row, extend=True)

    def _pointer_released(self, event: tk.Event) -> None:
        row = self.row_at(event.y)
        if self.enabled and row >= 0 and 0 <= event.x < self.winfo_width() and self.on_pick is not None:
            self.on_pick(row)

    # -- keys ---------------------------------------------------------------------------------------

    def _go(self, row: int, extend: bool = False) -> None:
        """Make a row the current and the chosen one; ``extend`` chooses everything from the anchor to it."""
        if not self._rows:
            return
        row = max(0, min(len(self._rows) - 1, row))
        if extend and self.mode == "extended" and self._anchor >= 0:
            self._chosen_rows = set(range(min(self._anchor, row), max(self._anchor, row) + 1))
        else:
            self._chosen_rows, self._anchor = {row}, row
        self._current = row
        self.see(row)
        self.invalidate()

    def step(self, rows: int, extend: bool = False) -> None:
        """Move the current row; the first step in a list without one goes to the first row."""
        self._go(self._current + rows if self._current >= 0 else 0, extend)

    def _key_pressed(self, event: tk.Event) -> str | None:
        if not self.enabled or not self._rows:
            return None
        key, shift, control = event.keysym, bool(event.state & 0x1), bool(event.state & 0x4)
        moves = {"Up": -1, "Down": 1, "Prior": -self._page(), "Next": self._page()}
        if key in moves:
            self.step(moves[key], shift)
        elif key in {"Home", "End"}:
            self._go(0 if key == "Home" else len(self._rows) - 1, shift)
        elif key == "space" and self.mode == "extended" and self._current >= 0:
            self._chosen_rows ^= {self._current}
            self._anchor = self._current
            self.invalidate()
        elif control and key.lower() == "a" and self.mode == "extended":
            self._chosen_rows = set(range(len(self._rows)))
            self.invalidate()
        elif event.char and event.char.isprintable() and not control:  # a letter goes to the next row that starts with it
            letter, start = event.char.casefold(), self._current + 1
            order = [*range(start, len(self._rows)), *range(start)]
            found = next((row for row in order if self._rows[row].casefold().startswith(letter)), None)
            if found is None:
                return None
            self._go(found)
        else:
            return None
        return "break"

    # -- drawing ------------------------------------------------------------------------------------

    def _apply_enabled(self) -> None:
        self._hot = -1

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        font, high, pad = self.font(), self.row_height, self.px(10)
        if not self._rows and self.empty_text:
            self.create_text(width / 2, min(height / 2, high * 2), text=self.empty_text, font=font, fill=palette["text_disabled"],
                             width=max(1, width - 2 * pad), justify="center")
            return
        tick, inset = self.px(16), self.px(1)
        for row in range(self._top, min(len(self._rows), self._top + height // high + 1)):
            y = (row - self._top) * high
            fill = palette["accent_soft"] if row in self._chosen_rows and self.enabled else palette["surface_alt"] if row in self._chosen_rows \
                else palette["hover"] if row == self._hot else ""
            lit = look.solid(self) and row in self._chosen_rows and self.enabled  # the chosen row in the selection colour, its text light
            if lit:
                fill = palette["accent"]
            if fill:
                self.round_rect(0, y + inset, width, y + high - inset, self.px(6), fill=fill)
            if self.mode == "extended" and row == self._current:
                self.ring(0, y + inset, width, y + high - inset, palette, self.px(6))
            room = width - 2 * pad - (tick + pad if self._marked >= 0 else 0)
            self.create_text(pad, y + high / 2, text=ctl.fit_text(font, self._rows[row].replace("\n", " "), room), anchor="w", font=font,
                             fill=palette["accent_text"] if lit else self.ink(palette))
            if row == self._marked:
                self.stamp(icons.image(self, "check", tick, palette["accent_text" if lit else "accent"]), width - pad - tick, y + (high - tick) / 2)


class ListPanel(tk.Frame):
    """A ``RowList`` (``rows``) beside a scrollbar that hides when everything fits. ``boxed`` draws the rounded box of a
    field around them, with its focus and disabled looks."""

    def __init__(self, master: tk.Misc, boxed: bool = True, **list_options: Any) -> None:
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=0)
        self._override: dict[str, str] | None = None
        self.backing = Edge(self) if boxed else None
        pad = look.px(self, 4) if boxed else 0
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.rows = RowList(self, **list_options)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.rows.scroll_to, takefocus=0)
        self.rows.on_scroll = look.hide_when_not_needed(self.bar)
        self.rows.grid(row=0, column=0, sticky="nsew", padx=pad, pady=pad)
        self.bar.grid(row=0, column=1, sticky="ns", padx=(0, pad), pady=pad)
        self.bar.grid_remove()
        if boxed:
            for sequence in ("<FocusIn>", "<FocusOut>"):
                self.rows.listen(sequence, lambda event: self._edge(event.type == tk.EventType.FocusIn))
        look.follow(self, self.restyle)
        self.restyle()

    def apply_palette(self, colours: dict[str, str] | None) -> None:
        self._override = dict(colours) if colours else None
        self.rows.apply_palette(self._override or {})
        self.restyle()

    def _edge(self, focused: bool) -> None:
        if self.backing is not None and alive(self):
            palette = look.colours(self, self._override)
            self.backing.paint(palette["surface" if self.rows.enabled else "surface_alt"], *look.field_edge(self, palette, focused and self.rows.enabled))

    def restyle(self) -> None:
        if not alive(self):
            return
        fill = look.colours(self, self._override)["surface" if self.rows.enabled else "surface_alt"]
        self.configure(background=fill)
        paint_bar(self.bar, fill)
        self._edge(self.rows._focused)
        self.rows.invalidate()


__all__ = ["Drop", "Edge", "FieldBox", "FieldIcon", "ListPanel", "RowList", "alive", "outside", "paint_bar", "style_on"]
