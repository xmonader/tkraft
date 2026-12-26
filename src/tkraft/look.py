"""What the TKRad views share: colours that follow the theme, check box pictures and drop-down windows.

Standard library only. A project with a theme gets its colours from the theme (and they change when
the appearance does); a project without one gets them from the ttk style in use. The designer gives a
widget the colours of the preview with ``widget.apply_palette(colours)``.
"""

from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from . import paint
from . import theme as theme_api

TIP = "#ffffe1"  # the pale yellow of a tool tip on the old desktops
TOKENS = (
    "window", "surface", "surface_alt", "text", "text_muted", "text_disabled", "border", "accent", "accent_text",
    "danger", "success", "warning", "hover", "accent_hover", "accent_soft",
)


Callback = Callable[[], None]


class Watchable:
    """``value``, ``watch(callback)``, ``unwatch(callback)`` and an ``on_change(value)`` attribute: what
    ``value``, ``validate`` and ``bind`` need from a control. Call ``_changed()``."""

    on_change: Callable[[Any], Any] | None = None

    def _init_watch(self) -> None:
        self._watchers: list[Callback] = []
        self.on_change = None
        self._silent = 0

    def watch(self, callback: Callback) -> None:
        if callback not in self._watchers:
            self._watchers.append(callback)

    def unwatch(self, callback: Callback) -> None:
        if callback in self._watchers:
            self._watchers.remove(callback)

    def _changed(self) -> None:
        if self._silent:
            return
        for callback in list(self._watchers):
            callback()
        if self.on_change is not None:
            self.on_change(self.value)  # type: ignore[attr-defined]

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._apply_enabled()

    @property
    def enabled(self) -> bool:
        return getattr(self, "_enabled", True)

    def _apply_enabled(self) -> None:
        pass


class StateOption:
    """A ``state`` option for a Frame based control: ``configure``, ``cget``, ``keys`` and ``set_enabled`` agree on
    it. Disabling keeps the mode (normal or readonly) that enabling returns to. Calls ``_apply_enabled()``."""

    STATES: tuple[str, ...] = ("normal", "disabled")
    _mode = "normal"
    _enabled = True

    def _init_state(self, state: str) -> None:
        self._enabled = state != "disabled"
        if self._enabled:
            self._mode = state

    def _check_state(self, state: Any) -> str:
        if state not in self.STATES:
            raise ValueError(f"state must be one of {', '.join(self.STATES)}, not {state!r}")
        return str(state)

    @property
    def state(self) -> str:
        return self._mode if self._enabled else "disabled"

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._apply_enabled()

    def _apply_enabled(self) -> None:
        raise NotImplementedError

    def configure(self, cnf: Any = None, **options: Any) -> Any:
        if isinstance(cnf, str):
            return self._state_entry() if cnf.lstrip("-") == "state" else super().configure(cnf)  # type: ignore[misc]
        options = {**(cnf or {}), **options}
        if not options:
            return {**super().configure(), "state": self._state_entry()}  # type: ignore[misc]
        if "state" in options:
            self._init_state(self._check_state(options.pop("state")))
            self._apply_enabled()
        return super().configure(**options) if options else None  # type: ignore[misc]

    config = configure

    def _state_entry(self) -> tuple[str, str, str, str, str]:
        return ("state", "state", "State", "normal", self.state)

    def keys(self) -> list[str]:
        return [*super().keys(), "state"]  # type: ignore[misc]

    def cget(self, key: str) -> Any:
        return self.state if key.lstrip("-") == "state" else super().cget(key)  # type: ignore[misc]

    def __getitem__(self, key: str) -> Any:  # tkinter binds this to its own cget
        return self.cget(key)


def theme_of(widget: tk.Misc) -> Any:
    return theme_api.get(widget) if theme_api is not None else None


def px(widget: tk.Misc, value: int) -> int:
    theme = theme_of(widget)
    return theme.px(value) if theme is not None else value


def _hex(widget: tk.Misc, colour: str, fallback: str) -> str:
    try:
        red, green, blue = (part >> 8 for part in widget.winfo_rgb(colour))
    except tk.TclError:
        return fallback
    return f"#{red:02x}{green:02x}{blue:02x}"


def font(widget: tk.Misc, base: str = "TkDefaultFont", factor: float = 1.0, weight: str = "normal", slant: str = "roman") -> Any:
    """The named font ``base`` at ``factor`` times its size, with the given weight and slant (cached).
    A widget whose ``design_size`` is true (the IDE's designer sets it) gets pixel sizes that ignore the
    display's scaling, so its text keeps the proportion to the box it is drawn in."""
    import tkinter.font as tkfont

    root = widget._root()
    design = bool(getattr(widget, "design_size", False))
    cache = root.__dict__.setdefault("_tkrad_look_fonts", {})
    key = (base, round(factor, 3), weight, slant, design)
    found = cache.get(key)
    if found is not None:
        try:
            found.actual()
            return found
        except tk.TclError:
            pass
    named = tkfont.nametofont(base, root=root)
    family, points = named.actual("family"), abs(named.actual("size")) or 10
    size = -round(points * factor * 96 / 72) if design else max(1, round(points * factor))
    made = tkfont.Font(root=root, family=family, size=size, weight=weight, slant=slant)
    theme_api.hold_font(root, made)
    cache[key] = made
    return made


def blend(widget: tk.Misc, first: str, second: str, amount: float) -> str:
    """``first`` mixed with ``second``: amount 0 is all first, 1 is all second."""
    a = [part >> 8 for part in widget.winfo_rgb(first)]
    b = [part >> 8 for part in widget.winfo_rgb(second)]
    mixed = [round(x + (y - x) * amount) for x, y in zip(a, b)]
    return "#{:02x}{:02x}{:02x}".format(*mixed)


def colours(widget: tk.Misc, override: dict[str, str] | None = None) -> dict[str, str]:
    """The colours of the ``TOKENS`` for ``widget``: ``override``, else the theme, else the ttk style."""
    if override:
        return {**_from_style(widget), **{name: value for name, value in override.items() if name in TOKENS}}
    theme = theme_of(widget)
    if theme is not None:
        palette = theme.palette()
        return {name: palette.get(name) or _from_style(widget)[name] for name in TOKENS}
    return _from_style(widget)


def _from_style(widget: tk.Misc) -> dict[str, str]:
    style = ttk.Style(widget)
    surface = _hex(widget, style.lookup("Treeview", "fieldbackground") or style.lookup("TEntry", "fieldbackground") or "white", "#ffffff")
    window = _hex(widget, style.lookup("TFrame", "background") or "#d9d9d9", "#d9d9d9")
    text = _hex(widget, style.lookup("TLabel", "foreground") or "black", "#000000")
    accent = _hex(widget, style.lookup("Treeview", "background", ["selected"]) or "#3584e4", "#3584e4")
    accent_text = _hex(widget, style.lookup("Treeview", "foreground", ["selected"]) or "white", "#ffffff")
    return {
        "window": window, "surface": surface, "surface_alt": blend(widget, window, surface, 0.5), "text": text,
        "text_muted": blend(widget, text, surface, 0.45), "text_disabled": blend(widget, text, surface, 0.65),
        "border": blend(widget, window, text, 0.35), "accent": accent, "accent_text": accent_text, "danger": "#c62828",
        "success": "#1b7f3b", "warning": "#a15c00", "hover": blend(widget, surface, window, 0.5),
        "accent_hover": blend(widget, accent, text, 0.2), "accent_soft": blend(widget, surface, accent, 0.12),
    }


def later(widget: tk.Misc, callback: Callable[[], Any], delay: int | str = "idle") -> str:
    """Call ``callback()`` after ``delay`` milliseconds (or when idle) unless ``widget`` is gone by then.
    The job belongs to the root: Tk still runs a job of a destroyed widget, whose command no longer exists."""

    def run() -> None:
        if alive(widget):
            callback()

    return _on_root(widget._root(), run, delay)


def _on_root(root: tk.Misc, call: Callable[[], Any], delay: int | str = "idle") -> str:
    """Schedule a job that ends with the application: a job left behind would fail in the loop of another root."""
    jobs: set[str] | None = root.__dict__.get("_tkrad_jobs")
    if jobs is None:
        jobs = root.__dict__["_tkrad_jobs"] = set()

        def ended(event: tk.Event) -> None:
            if event.widget is root:
                for left in list(jobs):
                    root.after_cancel(left)
                jobs.clear()

        root.bind("<Destroy>", ended, add="+")

    def run() -> None:
        jobs.discard(job)
        call()

    job = root.after(delay, run)  # type: ignore[arg-type]
    jobs.add(job)
    return job


def alive(widget: tk.Misc) -> bool:
    """Whether ``widget`` still exists; also answers when its whole application is gone."""
    try:
        return bool(widget.winfo_exists())
    except tk.TclError:
        return False


def drop_commands(widget: tk.Misc, names: list[str]) -> None:
    """Delete Tcl commands of handlers at idle: Tk may be running the scripts of an event that still names them, and
    a missing command would end that event for every handler after it."""
    root = widget._root()
    waiting: list[str] = root.__dict__.setdefault("_tkrad_commands", [])

    def delete() -> None:
        found, waiting[:] = list(waiting), []
        for name in found:
            try:
                root.deletecommand(name)  # also takes it off the root's own list, which is deleted when it closes
            except tk.TclError:  # it went with its widget
                if name in (root._tclCommands or ()):  # type: ignore[attr-defined]
                    root._tclCommands.remove(name)  # type: ignore[attr-defined]

    if not waiting:
        _on_root(root, delete)
    waiting.extend(names)


def cancel_later(widget: tk.Misc, job: str) -> None:
    """Cancel what ``later`` scheduled."""
    root = widget._root()
    root.__dict__.get("_tkrad_jobs", set()).discard(job)
    try:
        root.after_cancel(job)
    except tk.TclError:
        pass  # the application is already gone


def trace(widget: tk.Misc, variable: tk.Variable, callback: Callable[[], Any]) -> None:
    """Call ``callback()`` when ``variable`` is written, for as long as ``widget`` exists. A trace that is left
    behind keeps the callback, and so the widget, alive."""
    name = variable.trace_add("write", lambda *_args: callback())

    def forget(event: tk.Event) -> None:
        if event.widget is widget:
            try:
                variable.trace_remove("write", name)
            except tk.TclError:
                pass  # the variable went first

    widget.bind("<Destroy>", forget, add="+")


def _wait_for_theme(widget: tk.Misc, callback: Callable[[], None]) -> None:
    root = widget._root()
    waiting: list[Callable[[], None]] = root.__dict__.setdefault("_tkrad_waiting", [])

    def attached() -> None:
        if alive(widget):
            follow(widget, callback)
            later(widget, callback)

    def forget(event: tk.Event) -> None:
        if event.widget is widget and attached in waiting:
            waiting.remove(attached)

    waiting.append(attached)
    widget.bind("<Destroy>", forget, add="+")


def follow(widget: tk.Misc, callback: Callable[[], None]) -> None:
    """Call ``callback`` when the theme's appearance changes, for as long as ``widget`` exists. Without a theme the widget
    waits for one: ``theme.attach`` calls everything that waits."""
    theme = theme_of(widget)
    if theme is None:
        _wait_for_theme(widget, callback)
        return

    def changed(_appearance: str) -> None:
        if widget.winfo_exists():
            later(widget, callback)

    theme.on_change(changed)

    def forget(event: tk.Event) -> None:
        if event.widget is widget:  # the theme outlives its widgets: stop it holding on to this one
            listeners = getattr(theme, "_listeners", None)
            if listeners is not None and changed in listeners:
                listeners.remove(changed)

    widget.bind("<Destroy>", forget, add="+")


def themed(widget: tk.Misc, override: dict[str, str] | None) -> bool:
    """Whether the colours are the project's (a theme, or colours handed in) and not the stock look."""
    return bool(override) or theme_of(widget) is not None


# -- ttk styles -------------------------------------------------------------------------------------------------


def chosen(widget: tk.Misc, palette: dict[str, str], focused: bool = True) -> tuple[str, str]:
    """The background and the text colour of a chosen row or cell. The modern style tints the row and keeps the text.
    A classic style fills it with the accent colour while the view has the keyboard, and with grey while it has not."""
    shape = paint.shape_of(widget)
    if shape.contrast:
        return palette["accent"], palette["accent_text"]
    if not shape.classic:
        return palette["accent_soft"], palette["text"]
    if shape.chosen is not None:  # one grey whether the view has the keyboard or not
        return hex_of(shape.chosen), palette["text"]
    if focused:
        return palette["accent"], palette["accent_text"]
    grey = min(palette["window"], palette["surface_alt"], key=lambda colour: sum(paint.rgb(widget, colour)))
    return grey, palette["text"]


def solid(widget: tk.Misc) -> bool:
    """Whether a chosen row is filled with a strong colour and takes the text colour that goes with it (``chosen``):
    in the classic styles and in high contrast."""
    shape = paint.shape_of(widget)
    return shape.classic or shape.contrast


def focus_width(widget: tk.Misc) -> int:
    """The thickness of the line around what has the keyboard: two design pixels, three in high contrast."""
    return px(widget, 3 if paint.shape_of(widget).contrast else 2)


def faint(widget: tk.Misc, palette: dict[str, str], normal: str) -> str:
    """The colour of the part of a track or a rating that is not filled: ``normal``, or in high contrast a grey that
    stands apart from both the page and the filled part."""
    if not paint.shape_of(widget).contrast:
        return normal
    return blend(widget, palette["border"], palette["surface"], 0.55)


def legible(widget: tk.Misc, colour: str, grounds: list[str], ratio: float = 7.0) -> str:
    """A fixed colour as it is, or in high contrast shifted until it reads at ``ratio`` to 1 on every one of ``grounds``."""
    if not paint.shape_of(widget).contrast:
        return colour
    return theme_api.readable(_hex(widget, colour, colour), [_hex(widget, ground, ground) for ground in grounds], ratio)


def lit(widget: tk.Misc, palette: dict[str, str]) -> str:
    """The background of a row under the pointer. Where the style lights nothing up (the hover colour is the one of the
    window), a row on a surface stays as it is."""
    plain = paint.shape_of(widget).classic and palette["hover"] == palette["window"]
    return palette["surface"] if plain else palette["hover"]


def _latch_png(size: int, unit: int, open_: bool, edge: paint.RGB, ink: paint.RGB, inside: paint.RGB) -> bytes:
    """The small box with a plus or a minus that opens a row of a tree on Windows 95."""
    box, clear = 9 * unit, b"\x00\x00\x00\x00"
    start = (size - box) // 2
    lines = []
    for y in range(size):
        line = []
        for x in range(size):
            column, row = (x - start) // unit, (y - start) // unit
            if not (0 <= x - start < box and 0 <= y - start < box):
                line.append(clear)
            elif column in (0, 8) or row in (0, 8):
                line.append(bytes((*edge, 255)))
            elif (row == 4 and 2 <= column <= 6) or (not open_ and column == 4 and 2 <= row <= 6):
                line.append(bytes((*ink, 255)))
            else:
                line.append(bytes((*inside, 255)))
        lines.append(b"".join(line))
    return paint.png(size, size, lines)


def tree_style(widget: tk.Misc, palette: dict[str, str] | None = None, height: int = 0, rows: str = "ruled", below: int = 0,
               focused: bool = True) -> str:
    """The name of a Treeview style in ``palette`` (the colours of ``widget`` without one).

    ``rows`` is ``ruled`` (a thin line under each row) or ``rounded`` (the selected row and the one under the
    pointer are rounded boxes) or ``list`` (the same without room for the arrow that opens a row). ``below`` leaves room for more under the text of the headings. For the name
    ``Rows1.Treeview`` there are scroll bars on the same background: ``Rows1.Vertical.TScrollbar`` and
    ``Rows1.Horizontal.TScrollbar``. Widgets with the same colours and sizes share one style.

    A classic style has rows without round ends, headings that are raised buttons, and a chosen row in the colours of
    ``chosen``: ``focused`` says whether the view has the keyboard. The modern style ignores it."""
    if rows not in ("ruled", "rounded", "list"):
        raise ValueError(f"rows must be ruled, rounded or list, not {rows!r}")
    palette = palette or colours(widget)
    height = height or row_height(widget)
    root = widget._root()
    made: dict[Any, tuple[str, list[tk.PhotoImage]]] = root.__dict__.setdefault("_tkrad_tree_styles", {})
    scale = px(widget, 100)
    shape = paint.shape_of(widget)
    classic = shape.classic
    key = (tuple(palette[name] for name in TOKENS), height, rows, below, scale, *((shape.name, bool(focused)) if classic else ()))
    if key in made:
        return made[key][0]
    prefix = f"TkRadRows{len(made) + 1}"
    base, style = f"{prefix}.Treeview", ttk.Style(widget)
    surface, thin, side = palette["surface"], max(1, px(widget, 1)), px(widget, 12)
    pictures: list[tk.PhotoImage] = []

    def element(name: str, data: bytes, *states: tuple[Any, ...], **options: Any) -> None:
        pictures.append(tk.PhotoImage(master=root, data=data, format="png"))
        style.element_create(f"{prefix}.{name}", "image", pictures[-1], *states, **options)

    # Tk repeats a picture to fill a row, and every copy costs time in each redraw: wide ones need one or two.
    long = 1600
    line = paint.box_png(long, thin, 0, paint.rgb(root, palette["window"] if classic else blend(widget, palette["border"], surface, 0.4)))
    element("rule", line, border=0, height=thin, sticky="ew")
    element("headrule", paint.box_png(long, thin, 0, paint.rgb(root, palette["border"])), border=0, height=thin, sticky="ew")

    box, middle = px(widget, 20), px(widget, 20) / 2
    reach = px(widget, 100) / 100 * 4

    def chevron(open_: bool, colour: str = "") -> bytes:
        points = [(-reach / 2, -reach), (reach / 2, 0.0), (-reach / 2, reach)]
        turned = [(middle + (y if open_ else x), middle + (x if open_ else y)) for x, y in points]
        return paint.strokes_png(root, box, box, [(turned, max(1.4, 1.5 * scale / 100), colour or palette["text_muted"])])

    def picture(data: bytes) -> tk.PhotoImage:
        pictures.append(tk.PhotoImage(master=root, data=data, format="png"))
        return pictures[-1]

    shut, wide, more = chevron(False), chevron(True), []
    if shape.name == "win95":  # a box with a plus or a minus
        unit, tones = paint.unit_of(widget), (paint.rgb(root, palette["border"]), paint.rgb(root, palette["text"]), paint.rgb(root, surface))
        shut, wide = _latch_png(box, unit, False, *tones), _latch_png(box, unit, True, *tones)
    elif solid(widget):  # on a chosen row the arrow has the colour of its text
        ink = chosen(widget, palette, focused)[1]
        more = [("user1", "selected", picture(chevron(True, ink))), ("selected", picture(chevron(False, ink)))]
    opened = picture(wide)
    leaf = tk.PhotoImage(master=root, width=box, height=box)
    pictures.append(leaf)
    # Tk calls an open row user1 and a row without children user2.
    element("indicator", shut, ("user2", leaf), *more, ("user1", opened), border=0, width=box, height=box, sticky="")

    row: list[Any] = [("Treeitem.row", {"sticky": "nsew"})]
    if rows == "ruled":
        row.append((f"{prefix}.rule", {"side": "bottom", "sticky": "ew"}))
    elif not classic:  # the background fills the row; its ends and edges are painted over so that a rounded box is left
        radius, inset = px(widget, 6), px(widget, 4)
        colour, lines = paint.rgb(root, surface), []
        for y in range(height):
            line = []
            for x in range(radius + inset):  # the left end; the right one is its mirror image
                dx, dy = max(inset + radius - x - 0.5, 0), max(abs(y + 0.5 - height / 2) - (height / 2 - thin - radius), 0)
                line.append(bytes((*colour, round(255 * max(0.0, min(1.0, math.hypot(dx, dy) - radius + 0.5))))))
            lines.append(line)
        for side_name, step in (("left", 1), ("right", -1)):  # two small pictures: a wide one with clear parts is slow
            data = paint.png(radius + inset, height, [b"".join(line[::step]) for line in lines])
            element(f"{side_name}end", data, border=0, width=radius + inset, height=height, sticky="ns")
            row.append((f"{prefix}.{side_name}end", {"side": side_name, "sticky": "ns"}))
        element("gap", paint.box_png(long, thin, 0, colour), border=0, height=thin, sticky="ew")
        row += [(f"{prefix}.gap", {"side": way, "sticky": "ew"}) for way in ("top", "bottom")]
    style.layout(base, [("Treeview.treearea", {"sticky": "nsew"})])
    style.layout(f"{base}.Row", row)
    arrow = [] if rows == "list" else [(f"{prefix}.indicator", {"side": "left", "sticky": ""})]
    style.layout(f"{base}.Item", [("Treeitem.padding", {"sticky": "nsew", "children": [
        *arrow, ("Treeitem.image", {"side": "left", "sticky": ""}),
        ("Treeitem.text", {"sticky": "nsew"})]})])
    head: list[Any] = [("Treeheading.cell", {"sticky": "nsew"}), (f"{prefix}.headrule", {"side": "bottom", "sticky": "ew"})]
    if classic:  # a grey button that stands out and goes in while it is held
        unit, face, part = paint.unit_of(widget), paint.rgb(root, palette["window"]), px(widget, 24)
        down = tk.PhotoImage(master=root, data=paint.box_png(part, part, 0, face, relief="pressed", shape=shape, unit=unit), format="png")
        pictures.append(down)
        element("headface", paint.box_png(part, part, 0, face, relief="raised", shape=shape, unit=unit), ("pressed", down),
                border=len(shape.raised) * unit + 1, sticky="nsew")
        head = [(f"{prefix}.headface", {"sticky": "nsew"})]
    style.layout(f"{base}.Heading", [
        *head,
        ("Treeheading.padding", {"sticky": "nsew", "children": [
            ("Treeheading.image", {"side": "right", "sticky": ""}), ("Treeheading.text", {"sticky": "ew"})]})])
    style.configure(base, background=surface, fieldbackground=surface, foreground=palette["text"], rowheight=height, borderwidth=0,
                    relief="flat", indent=box, font="TkDefaultFont")
    # Tk marks the row with the keyboard focus as focus: it shows where the keys are when that row is not selected.
    style.map(base, background=[("selected", palette["accent_soft"]), ("focus", palette["hover"])],
              foreground=[("disabled", palette["text_disabled"]), ("selected", palette["text"])], fieldbackground=[])
    if solid(widget):
        (fill, ink), grey = chosen(widget, palette, focused), chosen(widget, palette, False)[0]
        style.map(base, background=[("disabled", "selected", grey), ("selected", fill)],
                  foreground=[("disabled", palette["text_disabled"]), ("selected", ink)], fieldbackground=[])
    style.configure(f"{base}.Item", padding=(px(widget, 12 if rows == "list" else 8), 0, 0, 0))
    style.configure(f"{base}.Cell", padding=(side - 4, 0))  # Tk adds four pixels of its own at both sides
    style.configure(f"{base}.Heading", background=surface, foreground=palette["text_muted"], font=heading_font(widget),
                    relief="flat", borderwidth=0, padding=(side, px(widget, 6), side, px(widget, 9) + below))
    style.map(f"{base}.Heading", background=[], foreground=[("disabled", palette["text_disabled"]), ("active", palette["text"])])
    if classic:
        style.configure(f"{base}.Heading", background=palette["window"], foreground=palette["text"])
    for way in ("Vertical", "Horizontal"):
        style.configure(f"{prefix}.{way}.TScrollbar", troughcolor=surface, background=surface, bordercolor=surface, lightcolor=surface,
                        darkcolor=surface, borderwidth=0, relief="flat", troughrelief="flat")
    made[key] = (base, pictures)
    return base


def heading_font(widget: tk.Misc) -> Any:
    """The font of the headings of tables and trees."""
    return font(widget, factor=0.95, weight="bold")


def line_height(widget: tk.Misc) -> int:
    """The height of a line in the default font. It is remembered until the font or the scale changes: while no widget
    holds the font, Tk opens it for every question, which can take milliseconds, and a list asks for every row it draws."""
    from tkinter import font as tkfont

    root = widget._root()
    settings = (root.tk.call("font", "configure", "TkDefaultFont"), root.tk.call("tk", "scaling"))
    known = root.__dict__.get("_tkraft_line_height")
    if known is None or known[0] != settings:
        known = root.__dict__["_tkraft_line_height"] = (settings, tkfont.nametofont("TkDefaultFont", root=root).metrics("linespace"))
    return known[1]


def row_height(widget: tk.Misc, extra: int = 0) -> int:
    """The height of a row in a list or table: 32 design pixels, more when the default font or an ``extra``
    picture needs it."""
    return max(px(widget, 32), line_height(widget) + px(widget, 12), extra + px(widget, 8))


def hide_when_not_needed(bar: ttk.Scrollbar) -> Callable[[str, str], None]:
    """A ``yscrollcommand`` for a gridded scrollbar that only shows while there is something to scroll."""

    def update(first: str, last: str) -> None:
        if float(first) <= 0.0 and float(last) >= 1.0:
            bar.grid_remove()
        else:
            bar.grid()
        bar.set(first, last)

    return update


def entry_style(widget: tk.Misc, palette: dict[str, str], kind: str = "TEntry", behind: str = "") -> str:
    """The style of an entry or combo box (``kind``) that is laid over a table cell: as flat as the row, with
    ``behind`` (the colour of the row) around its round corners."""
    style = ttk.Style(widget)
    name = f"TkRadCell{(behind or palette['surface']).lstrip('#')}.{kind}"
    style.configure(name, background=behind or palette["surface"], fieldbackground=palette["surface"], foreground=palette["text"],
                    insertcolor=palette["text"], selectbackground=palette["accent"], selectforeground=palette["accent_text"],
                    padding=(px(widget, 12), 0, px(widget, 12 if kind == "TEntry" else 2), 0))
    style.map(name, selectbackground=[], selectforeground=[], fieldbackground=[], foreground=[])
    return name


# -- check boxes -----------------------------------------------------------------------------------------------


def check_images(widget: tk.Misc, palette: dict[str, str], gap: int = 0, enabled: bool = True) -> dict[str, tk.PhotoImage]:
    """Pictures of a check box, ``off``, ``on`` and ``mixed``, as big as the text needs and scaled with the
    theme, with ``gap`` clear pixels at the right."""
    size = max(px(widget, 16), int(line_height(widget) * 0.95))
    line = 1.4 * px(widget, 100) / 100
    accent, mark = (palette["accent"], palette["accent_text"]) if enabled else (palette["text_disabled"], palette["surface"])
    edge = blend(widget, palette["border"], palette["text_muted"], 0.45) if enabled else palette["border"]
    looks = {"off": (palette["surface"] if enabled else palette["surface_alt"], edge, ""), "on": (accent, accent, mark), "mixed": (accent, accent, f"-{mark}")}
    return {
        state: tk.PhotoImage(master=widget, data=paint.toggle_png(widget, size, gap, "check", fill, border, line, tick), format="png")
        for state, (fill, border, tick) in looks.items()
    }


def shown_background(entry: tk.Misc) -> str:
    """The background a Tk entry draws in its present state."""
    option = {"readonly": "readonlybackground", "disabled": "disabledbackground"}.get(str(entry.cget("state")), "")
    return (str(entry.cget(option)) if option else "") or str(entry.cget("background"))


class Hint:
    """Grey text inside an empty entry (a label laid over it that lets the click through to the entry)."""

    def __init__(self, entry: tk.Entry, variable: tk.StringVar, text: str) -> None:
        self.entry, self.variable, self.text = entry, variable, text
        self.label = tk.Label(entry, text=text, anchor="w", borderwidth=0, padx=0, pady=0, cursor="xterm")
        self.label.bind("<Button-1>", lambda _e: entry.focus_set())
        trace(entry, variable, self.refresh)
        self.refresh()

    def refresh(self) -> None:
        if not self.text or self.variable.get():
            self.label.place_forget()
        else:
            self.label.place(x=0, y=0, relheight=1.0)

    def restyle(self, background: str, foreground: str, font: Any) -> None:
        if paint.shape_of(self.entry).contrast and str(self.entry.cget("state")) != "disabled":
            foreground = colours(self.entry)["text_muted"]  # the placeholder of a live field is text to read
        self.label.configure(background=background, foreground=foreground, font=font)


PANEL_STYLES = ("Card.TFrame", "Panel.TFrame")  # drawn from a picture: the style's own background is what is around them


def ground(widget: tk.Misc, palette: dict[str, str]) -> str:
    """The colour of a panel that holds controls, such as a card: the surface colour, or the grey of the window in a style
    where only fields, lists and pages are white."""
    return palette["window" if paint.shape_of(widget).grey else "surface"]


def behind(widget: tk.Misc, override: dict[str, str] | None = None) -> str:
    """The colour that shows behind ``widget``: the background of its parent, a classic or a ttk one."""
    parent = widget.master
    if isinstance(parent, ttk.Widget):
        style = str(parent.cget("style")) or parent.winfo_class()
        if style.endswith(PANEL_STYLES):
            return ground(widget, colours(widget, override))
        found = str(ttk.Style(widget).lookup(style, "background"))
        return found or colours(widget, override)["window"]
    try:
        return str(parent.cget("background"))  # type: ignore[union-attr]
    except (tk.TclError, AttributeError):
        return colours(widget, override)["window"]


class Backing(tk.Canvas):
    """The rounded box behind the contents of a compound control, such as the entry and icons of a search box.

    It fills ``owner`` (a frame) from behind; the owner's other children go on top with at least
    ``INSET`` design pixels around them, or they cover the rounded corners. Call ``paint`` with the colours
    whenever the control restyles itself; a new size is drawn by itself.
    """

    INSET = 3

    def __init__(self, owner: tk.Misc, radius: int = 8) -> None:
        super().__init__(owner, highlightthickness=0, borderwidth=0, takefocus=0)
        self.radius = radius
        self.relief = "sunken"  # what the box is for a classic style: see ``paint``. Empty for a box without an edge
        self._look: tuple[str, str, float, str] | None = None
        self._pictures: list[tk.PhotoImage] = []
        self.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.lower(self)
        self.bind("<Configure>", lambda _event: self._draw())

    def paint(self, fill: str, border: str, width: float = 1) -> None:
        """Colours of the box; the corners show what is behind the owner."""
        self._look = (fill, border, width, behind(self.master))
        self._draw()

    def _draw(self) -> None:
        if self._look is None or self.winfo_width() < 4 or self.winfo_height() < 4:
            return
        fill, border, thick, outside = self._look
        width, height, radius = self.winfo_width(), self.winfo_height(), px(self, self.radius)
        self.configure(background=outside)
        self.delete("all")
        shape = paint.shape_of(self)
        if shape.classic and fill:  # the box lies in: a plain line only when it says something (focus, a wrong value)
            self._pictures = []
            line = (round(thick) if thick > px(self, 1) else 0) if border else 0
            self.create_rectangle(0, 0, width, height, fill=border if line else fill, width=0)
            unit = paint.unit_of(self)
            rings = getattr(shape, self.relief) if self.relief else ()
            for ring, (lit, dim) in enumerate(rings):
                inset = line + ring * unit
                for tone, box in ((dim, (inset, inset, width - inset, height - inset)), (lit, (inset, inset, width - inset - unit, height - inset - unit))):
                    self.create_rectangle(*box, fill="#{:02x}{:02x}{:02x}".format(*tone) if tone else fill, width=0)
            inset = line + len(rings) * unit
            self.create_rectangle(inset, inset, width - inset, height - inset, fill=fill, width=0)
            return
        part, pictures = paint.corners(self, radius, fill, border, thick)
        if width < 2 * part or height < 2 * part or not fill:
            self._pictures = [paint.box(self, width, height, radius, fill, border, thick)]
            self.create_image(0, 0, image=self._pictures[0], anchor="nw")
            return
        self._pictures = pictures
        self.create_rectangle(part, 0, width - part, height, fill=fill, width=0)
        self.create_rectangle(0, part, width, height - part, fill=fill, width=0)
        for line in range(math.ceil(thick) if border else 0):  # the last one of a line of 1.5 pixels is half as strong
            colour = blend(self, fill, border, min(1.0, thick - line))
            for x, y, right, bottom in ((part, line, width - part, line + 1), (part, height - line - 1, width - part, height - line),
                                        (line, part, line + 1, height - part), (width - line - 1, part, width - line, height - part)):
                self.create_rectangle(x, y, right, bottom, fill=colour, width=0)
        for picture, x, y in zip(pictures, (0, width - part, 0, width - part), (0, 0, height - part, height - part)):
            self.create_image(x, y, image=picture, anchor="nw")


def field_edge(widget: tk.Misc, palette: dict[str, str], focused: bool = False, invalid: bool = False) -> tuple[str, float]:
    """The colour and thickness of a field's outline, the same for every entry-like control."""
    if invalid:
        return palette["danger"], max(1.5, px(widget, 3) / 2)
    return (style_colour(widget, "focus", palette["accent"]), focus_width(widget)) if focused else (palette["border"], px(widget, 1))


def hex_of(colour: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*colour)


def style_colour(widget: tk.Misc, role: str, fallback: str) -> str:
    """The colour a style gives to ``role`` (``focus``, ``main``, ``mark``, ``bar``, ``chosen``, ``chosen_menu``; see
    ``paint.Shape``), or ``fallback`` where the style leaves it to the palette."""
    colour = getattr(paint.shape_of(widget), role)
    return hex_of(colour) if colour is not None else fallback


def unbind(widget: tk.Misc, sequence: str, identifier: str) -> None:
    """Remove one binding and leave the widget's other bindings of the sequence alone (Python before 3.13
    removes every binding of the sequence when asked to remove one)."""
    try:
        script = str(widget.tk.call("bind", widget._w, sequence))  # type: ignore[attr-defined]
        kept = "\n".join(line for line in script.split("\n") if identifier not in line)
        widget.tk.call("bind", widget._w, sequence, kept)  # type: ignore[attr-defined]
        if identifier in (widget._tclCommands or ()):  # type: ignore[attr-defined]
            widget._tclCommands.remove(identifier)  # type: ignore[attr-defined]
        drop_commands(widget, [identifier])
    except tk.TclError:
        pass  # the widget is already gone


# -- drop-down windows -----------------------------------------------------------------------------------------


class Popup(tk.Toplevel):
    """A borderless window under a widget that closes on Escape, on a click anywhere else, and when
    the window it belongs to moves or goes away."""

    def __init__(self, owner: tk.Misc, on_close: Callable[[], None] | None = None) -> None:
        super().__init__(owner)
        self.owner = owner
        self._on_close = on_close
        self._closed = False
        self._bindings: list[tuple[tk.Misc, str, str]] = []
        self.withdraw()
        self.overrideredirect(True)
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            pass  # a window manager without the attribute
        top = owner.winfo_toplevel()
        self._watch(top, "<ButtonPress>", self._pressed)
        self._watch(top, "<Configure>", self._moved)
        self._watch(top, "<Unmap>", lambda event: self.close() if event.widget is top else None)  # not a child hiding
        self.bind("<Escape>", lambda _event: self.close())
        self.bind("<Destroy>", lambda event: self._gone() if event.widget is self else None, add="+")

    def _watch(self, widget: tk.Misc, sequence: str, handler: Callable[[tk.Event], Any]) -> None:
        self._bindings.append((widget, sequence, widget.bind(sequence, handler, add="+")))

    def _pressed(self, event: tk.Event) -> None:
        widget = event.widget
        if isinstance(widget, str):
            return
        if widget is self.owner or str(widget).startswith(str(self)) or str(widget).startswith(str(self.owner) + "."):
            return
        self.close()

    def _moved(self, event: tk.Event) -> None:
        if event.widget is self.owner.winfo_toplevel() and self.winfo_viewable():
            self.close()

    def show(self, width: int | None = None, align: str = "left") -> None:
        """Map the window under the owner (above it when the screen has no room below)."""
        self.update_idletasks()  # may run a callback that closes this very window
        if self._closed or not self.winfo_exists():
            return
        owner = self.owner
        screen_wide, screen_high = owner.winfo_screenwidth(), owner.winfo_screenheight()
        wide = max(width or owner.winfo_width(), self.winfo_reqwidth())  # never narrower than the content
        wide = min(wide, screen_wide)
        high = min(self.winfo_reqheight(), screen_high)
        x = owner.winfo_rootx() + (owner.winfo_width() - wide if align == "right" else 0)
        y = owner.winfo_rooty() + owner.winfo_height()
        if y + high > screen_high and owner.winfo_rooty() - high >= 0:
            y = owner.winfo_rooty() - high
        x = max(0, min(x, screen_wide - wide))
        y = max(0, min(y, screen_high - high))
        self.geometry(f"{wide}x{high}+{x}+{y}")
        self.deiconify()
        self.lift()

    @property
    def is_open(self) -> bool:
        return not self._closed and self.winfo_exists() == 1

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        callback = self._on_close
        self._release()
        try:
            self.destroy()
        except tk.TclError:
            pass
        if callback is not None:
            callback()

    def _release(self) -> None:
        for widget, sequence, identifier in self._bindings:
            unbind(widget, sequence, identifier)
        self._bindings = []

    def _gone(self) -> None:
        self._closed = True
        self._release()
