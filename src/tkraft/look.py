"""What the TKRad views share: colours that follow the theme, check box pictures and drop-down windows.

Standard library only. A project with a theme gets its colours from the theme (and they change when
the appearance does); a project without one gets them from the ttk style in use. The designer gives a
widget the colours of the preview with ``widget.apply_palette(colours)``.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from . import theme as theme_api

TOKENS = (
    "window", "surface", "surface_alt", "text", "text_muted", "text_disabled", "border", "accent", "accent_text",
    "danger", "success", "warning",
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
    named = tkfont.nametofont(base)
    family, points = named.actual("family"), abs(named.actual("size")) or 10
    size = -round(points * factor * 96 / 72) if design else max(1, round(points * factor))
    made = tkfont.Font(root=root, family=family, size=size, weight=weight, slant=slant)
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
        "success": "#1b7f3b", "warning": "#a15c00",
    }


def later(widget: tk.Misc, callback: Callable[[], Any], delay: int | str = "idle") -> str:
    """Call ``callback()`` after ``delay`` milliseconds (or when idle) unless ``widget`` is gone by then.
    The job belongs to the root: Tk still runs a job of a destroyed widget, whose command no longer exists."""

    def run() -> None:
        if widget.winfo_exists():
            callback()

    return widget._root().after(delay, run)  # type: ignore[arg-type]


def cancel_later(widget: tk.Misc, job: str) -> None:
    """Cancel what ``later`` scheduled."""
    try:
        widget._root().after_cancel(job)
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


def follow(widget: tk.Misc, callback: Callable[[], None]) -> None:
    """Call ``callback`` when the theme's appearance changes, for as long as ``widget`` exists."""
    theme = theme_of(widget)
    if theme is None:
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


def tree_style(widget: tk.Misc, palette: dict[str, str] | None, name: str, row_height: int = 0) -> str:
    """A Treeview style of its own: in ``palette``'s colours, with ``row_height`` rows. With neither it is
    the stock ``Treeview`` style. A style with a palette only has the colours the project's theme owns."""
    if palette is None and not row_height:
        return "Treeview"
    style = ttk.Style(widget)
    base = f"{name}.Treeview"
    style.configure(base, **({"rowheight": row_height} if row_height else {}))
    if palette is not None:
        background = palette["surface"]
        style.configure(
            base, background=background, fieldbackground=background, foreground=palette["text"],
            bordercolor=palette["border"], lightcolor=background, darkcolor=background, relief="flat",
        )
        style.map(
            base, background=[("selected", palette["accent"])], foreground=[("selected", palette["accent_text"])],
        )
        style.configure(
            f"{base}.Heading", background=palette["surface_alt"], foreground=palette["text"], relief="flat",
            bordercolor=palette["border"], lightcolor=palette["surface_alt"], darkcolor=palette["surface_alt"],
        )
        style.map(f"{base}.Heading", background=[("active", palette["border"])])
    return base


def row_height(widget: tk.Misc, extra: int = 0) -> int:
    """A row tall enough for the default font (and an ``extra`` picture), scaled with the theme."""
    from tkinter import font as tkfont

    line = tkfont.nametofont("TkDefaultFont").metrics("linespace")
    base = ttk.Style(widget).lookup("Treeview", "rowheight")
    stock = int(base) if str(base).isdigit() else 20
    return max(stock, line + px(widget, 8), extra + 4)


def hide_when_not_needed(bar: ttk.Scrollbar) -> Callable[[str, str], None]:
    """A ``yscrollcommand`` for a gridded scrollbar that only shows while there is something to scroll."""

    def update(first: str, last: str) -> None:
        if float(first) <= 0.0 and float(last) >= 1.0:
            bar.grid_remove()
        else:
            bar.grid()
        bar.set(first, last)

    return update


def entry_style(widget: tk.Misc, palette: dict[str, str], name: str) -> str:
    """A ttk Entry style in ``palette``."""
    if palette is None:
        return "TEntry"
    style = ttk.Style(widget)
    base = f"{name}.TEntry"
    style.configure(
        base, fieldbackground=palette["surface"], foreground=palette["text"], insertcolor=palette["text"],
        bordercolor=palette["border"], lightcolor=palette["surface"], darkcolor=palette["surface"],
    )
    style.map(
        base, bordercolor=[("focus", palette["accent"])], fieldbackground=[("readonly", palette["surface_alt"])],
        foreground=[("disabled", palette["text_disabled"])],
    )
    return base


# -- check boxes -----------------------------------------------------------------------------------------------


def _box_pixels(size: int, state: str, palette: dict[str, str]) -> list[list[str]]:
    """Rows of colours for a check box: ``off``, ``on`` or ``mixed``."""
    import math

    on = state != "off"
    border = max(1.0, size / 14)
    radius = size * 0.2
    inner = size / 2 - radius
    mark = [(0.24 * size, 0.54 * size), (0.43 * size, 0.72 * size), (0.76 * size, 0.30 * size)]
    rows: list[list[str]] = []
    for row in range(size):
        pixels: list[str] = []
        for column in range(size):
            x, y = column + 0.5, row + 0.5
            edge = math.hypot(max(abs(x - size / 2) - inner, 0), max(abs(y - size / 2) - inner, 0)) - radius
            if edge > 0.5:
                pixels.append("")
            elif edge > -border:
                pixels.append(palette["accent"] if on else palette["border"])
            elif state == "on" and _near(x, y, mark, size * 0.07):
                pixels.append(palette["accent_text"])
            elif state == "mixed" and abs(y - size / 2) < size * 0.07 and size * 0.26 < x < size * 0.74:
                pixels.append(palette["accent"])
            else:
                pixels.append(palette["accent"] if state == "on" else palette["surface"])
        rows.append(pixels)
    return rows


def _near(x: float, y: float, points: list[tuple[float, float]], width: float) -> bool:
    import math

    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
        if math.hypot(x - (x1 + t * dx), y - (y1 + t * dy)) < width:
            return True
    return False


def check_images(widget: tk.Misc, palette: dict[str, str]) -> dict[str, tk.PhotoImage]:
    """Pictures of a check box in the three states, as big as the text needs (and scaled with the theme)."""
    from tkinter import font as tkfont

    size = max(13, px(widget, 16), int(tkfont.nametofont("TkDefaultFont").metrics("linespace") * 0.85))
    images: dict[str, tk.PhotoImage] = {}
    for state in ("off", "on", "mixed"):
        image = tk.PhotoImage(master=widget, width=size, height=size)
        rows = _box_pixels(size, state, palette)
        image.put(" ".join("{" + " ".join(pixel or "#000000" for pixel in row) + "}" for row in rows))
        for y, row in enumerate(rows):
            for x, pixel in enumerate(row):
                if not pixel:
                    image.transparency_set(x, y, True)
        images[state] = image
    return images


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
        self.label.configure(background=background, foreground=foreground, font=font)


def unbind(widget: tk.Misc, sequence: str, identifier: str) -> None:
    """Remove one binding and leave the widget's other bindings of the sequence alone (Python before 3.13
    removes every binding of the sequence when asked to remove one)."""
    try:
        script = str(widget.tk.call("bind", widget._w, sequence))  # type: ignore[attr-defined]
        kept = "\n".join(line for line in script.split("\n") if identifier not in line)
        widget.tk.call("bind", widget._w, sequence, kept)  # type: ignore[attr-defined]
        widget.deletecommand(identifier)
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
