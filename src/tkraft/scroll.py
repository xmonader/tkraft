"""Scrollbars that attach themselves, and a scrollable frame (standard library only).

``ScrollHost`` wraps one scrollable widget (Listbox, Text, Treeview, Canvas, DBGrid) and gives it
scrollbars that show only when the content does not fit:

    host = scroll.ScrollHost(parent, "both", "automatic")
    listbox = tk.Listbox(host)
    host.attach(listbox)          # grid the widget and its bars inside the host
    host.place(x=10, y=10, width=200, height=120)

``ScrollFrame`` is a frame whose children (put them in ``.body``) may extend beyond the visible
area. The mouse wheel scrolls it over any child, except over a Text, Listbox, tree or canvas that
can scroll by itself, and focusing a child with Tab scrolls the child into view.

Showing one bar narrows the view, which can make the other bar necessary, and hiding one can do
the reverse. ``AutoBars`` therefore decides on both bars together after the layout has settled, and
keeps a bar shown when it would otherwise flip more than ``FLIP_LIMIT`` times in
``FLIP_WINDOW_MS``, so the bars never flicker in a loop.
"""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk
from typing import Any

from . import fieldbox as fieldbox
from . import look as look
from . import overlay as overlay

SCROLLBARS = ("none", "vertical", "horizontal", "both")
MODES = ("automatic", "always")
FLIP_LIMIT = 3
FLIP_WINDOW_MS = 400
WHEEL_STEP = 20  # pixels a ScrollFrame moves for one notch of the wheel
SELF_SCROLLING = ("Text", "Listbox", "Treeview", "Canvas")


def check_options(scrollbars: str, mode: str) -> None:
    if scrollbars not in SCROLLBARS:
        raise ValueError(f"scrollbars must be one of {', '.join(SCROLLBARS)}, not {scrollbars!r}")
    if mode not in MODES:
        raise ValueError(f"scrollbar mode must be one of {', '.join(MODES)}, not {mode!r}")


class AutoBars:
    """Vertical and horizontal ttk scrollbars around ``view``, laid out with grid inside ``host``."""

    def __init__(self, host: tk.Misc, view: tk.Widget, scrollbars: str = "both", mode: str = "automatic") -> None:
        check_options(scrollbars, mode)
        self.host, self.view, self.mode = host, view, mode
        self.bars: dict[str, ttk.Scrollbar] = {}
        self.shown: dict[str, bool] = {}
        self._range = {"x": (0.0, 1.0), "y": (0.0, 1.0)}
        self._flips: dict[str, list[float]] = {"x": [], "y": []}
        self._latched: set[str] = set()
        self._pending: str | None = None
        self.changes = 0  # how many times a bar was shown or hidden (tests read it)
        host.grid_rowconfigure(0, weight=1)
        host.grid_columnconfigure(0, weight=1)
        view.grid(row=0, column=0, sticky="nsew")
        if scrollbars in ("vertical", "both"):
            self._add("y", "vertical", view.yview, row=0, column=1, sticky="ns")  # type: ignore[attr-defined]
        if scrollbars in ("horizontal", "both"):
            self._add("x", "horizontal", view.xview, row=1, column=0, sticky="ew")  # type: ignore[attr-defined]
        self.view.bind("<Unmap>", self._unmapped, add="+")

    def _add(self, axis: str, orient: str, command: Any, row: int, column: int, sticky: str) -> None:
        bar = ttk.Scrollbar(self.host, orient=orient, command=command)
        bar.grid(row=row, column=column, sticky=sticky)
        self.bars[axis] = bar
        self.shown[axis] = True
        self.view.configure(**{f"{axis}scrollcommand": lambda first, last, axis=axis: self._set(axis, first, last)})
        if self.mode == "automatic":
            self._schedule()

    def stand_on(self, colour: str) -> None:
        """Draw the bars on ``colour``, the background of their host."""
        for bar in self.bars.values():
            fieldbox.paint_bar(bar, colour)

    def _set(self, axis: str, first: str, last: str) -> None:
        self.bars[axis].set(first, last)
        self._range[axis] = (float(first), float(last))
        if self.mode == "automatic":
            self._schedule()

    def needed(self, axis: str) -> bool:
        first, last = self._range[axis]
        return last - first < 0.9999

    def _schedule(self) -> None:
        if self._pending is None:
            self._pending = look.later(self.host, self._evaluate)

    def _unmapped(self, _event: tk.Event) -> None:
        self._latched.clear()

    def refresh(self) -> None:
        """Decide now which bars the content needs."""
        if self.mode == "automatic":
            self._evaluate()

    def _evaluate(self) -> None:
        self._pending = None
        try:
            if not self.host.winfo_exists():
                return
        except tk.TclError:
            return
        now = time.monotonic() * 1000
        for axis, bar in self.bars.items():
            want = self.needed(axis) or axis in self._latched
            if want == self.shown[axis]:
                continue
            flips = [stamp for stamp in self._flips[axis] if now - stamp < FLIP_WINDOW_MS]
            if len(flips) >= FLIP_LIMIT:
                self._latched.add(axis)  # it keeps flipping: leave it shown until the widget is hidden
                want = True
                if self.shown[axis]:
                    continue
            flips.append(now)
            self._flips[axis] = flips
            self.shown[axis] = want
            self.changes += 1
            if want:
                bar.grid()
            else:
                bar.grid_remove()


class ScrollHost(tk.Frame):
    """A frame that holds one scrollable widget and its self-attaching scrollbars."""

    def __init__(self, master: tk.Misc, scrollbars: str = "both", mode: str = "automatic", **options: Any) -> None:
        check_options(scrollbars, mode)
        super().__init__(master, **options)
        self._choice = (scrollbars, mode)
        self.bars: AutoBars | None = None
        self._ground = overlay.Ground(self, chosen="background" in options or "bg" in options, repaint=self._restyle)
        look.follow(self, self._restyle)
        self._restyle()

    def _restyle(self) -> None:
        self._ground.paint()
        if self.bars is not None:
            self.bars.stand_on(str(self.cget("background")))

    def attach(self, widget: tk.Widget) -> tk.Widget:
        if self.bars is not None:
            raise ValueError("a scroll host holds one widget")
        self.bars = AutoBars(self, widget, *self._choice)
        self._restyle()
        return widget


def _pixels(value: Any) -> int:
    return int(float(value))


class ScrollFrame(tk.Frame):
    """A frame with a scrollable area. Create the children with ``.body`` as their master."""

    def __init__(
        self,
        master: tk.Misc,
        scrollbars: str = "vertical",
        mode: str = "automatic",
        fit_width: bool = False,
        content_width: int = 0,
        content_height: int = 0,
        **options: Any,
    ) -> None:
        check_options(scrollbars, mode)
        super().__init__(master, **options)
        self.pack_propagate(False)  # the frame keeps the size it was given, not its canvas
        self.grid_propagate(False)
        self.fit_width = fit_width
        self.content_width, self.content_height = content_width, content_height
        colour = self.cget("background")
        self.canvas = tk.Canvas(
            self, highlightthickness=0, borderwidth=0, background=colour, yscrollincrement=WHEEL_STEP,
            xscrollincrement=WHEEL_STEP,
        )
        self.body = tk.Frame(self.canvas, background=colour)
        self._item = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.bars = AutoBars(self, self.canvas, scrollbars, mode)
        self._ground = overlay.Ground(self, [self.canvas], "background" in options or "bg" in options, self._restyle)
        look.follow(self, self._restyle)
        self._restyle()
        self._pending: str | None = None
        self.canvas.bind("<Configure>", lambda _event: self._schedule(), add="+")
        self.bind("<Map>", lambda _event: self._schedule(), add="+")
        install(self)

    def configure(self, cnf: Any = None, **options: Any) -> Any:  # type: ignore[override]
        if isinstance(cnf, dict):
            options = {**cnf, **options}
            cnf = None
        if "bg" in options:
            options["background"] = options.pop("bg")
        if cnf is None and "background" in options:
            for part in (self.canvas, self.body):
                part.configure(background=options["background"])
        return super().configure(cnf, **options) if (cnf is not None or options) else super().configure()

    config = configure  # type: ignore[assignment]

    def _restyle(self) -> None:
        self._ground.paint()
        self.bars.stand_on(str(self.cget("background")))

    def _schedule(self) -> None:
        if self._pending is None:
            self._pending = look.later(self, self.refresh)

    def refresh(self) -> None:
        """Size the scrollable area to its content (call after adding or moving children)."""
        self._pending = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self.update_idletasks()
        packed = bool(self.body.pack_slaves() or self.body.grid_slaves())
        if packed:
            width, height = self.body.winfo_reqwidth(), self.body.winfo_reqheight()
        else:
            width = height = 0
            for child in self.body.winfo_children():
                if not child.winfo_manager():
                    continue
                width = max(width, child.winfo_x() + max(child.winfo_width(), 1))
                height = max(height, child.winfo_y() + max(child.winfo_height(), 1))
        width, height = max(width, self.content_width), max(height, self.content_height)
        view_width, view_height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if self.fit_width:
            # a body wider than the view could only be reached with a horizontal bar: without one, fit it
            wanted = width if packed and "x" in self.bars.bars else self.content_width
            width = max(wanted, view_width) if view_width > 1 else width
        height = max(height, view_height)
        self.canvas.itemconfigure(self._item, width=width, height=height)
        self.canvas.configure(scrollregion=(0, 0, width, height))
        self.bars.refresh()

    def see(self, widget: tk.Widget) -> None:
        """Scroll so that ``widget`` (a descendant of the body) is inside the visible area."""
        self.update_idletasks()
        region = [_pixels(value) for value in str(self.canvas.cget("scrollregion")).split()]
        if len(region) != 4:
            return
        for axis, low, size, start in (
            ("x", widget.winfo_rootx() - self.body.winfo_rootx(), widget.winfo_width(), self.canvas.canvasx(0)),
            ("y", widget.winfo_rooty() - self.body.winfo_rooty(), widget.winfo_height(), self.canvas.canvasy(0)),
        ):
            visible = self.canvas.winfo_width() if axis == "x" else self.canvas.winfo_height()
            total = region[2] if axis == "x" else region[3]
            if total <= visible:
                continue
            if low < start:
                target = low // WHEEL_STEP * WHEEL_STEP  # the view moves in whole steps: round toward the child
            elif low + size > start + visible:
                target = -(-(low + size - visible) // WHEEL_STEP) * WHEEL_STEP if size <= visible else low
            else:
                continue
            getattr(self.canvas, f"{axis}view_moveto")(max(0, target) / total)

    def scroll_by(self, units: int, horizontal: bool = False) -> bool:
        """Scroll by wheel notches; False when the content cannot move that way (it is at that end or fits)."""
        axis = "x" if horizontal else "y"
        first, last = getattr(self.canvas, f"{axis}view")()
        if last - first >= 0.9999 or (units > 0 and last >= 0.9999) or (units < 0 and first <= 0.0):
            return False  # nothing to scroll that way: an outer frame may take it
        getattr(self.canvas, f"{axis}view_scroll")(units, "units")
        return True


# -- the wheel and the focus --------------------------------------------------------------------


def _scrolls_itself(widget: tk.Misc, horizontal: bool) -> bool:
    """Whether a Text, Listbox, tree or canvas has content to scroll in that direction."""
    if widget.winfo_class() not in SELF_SCROLLING:
        return False
    try:
        first, last = (widget.xview() if horizontal else widget.yview())  # type: ignore[attr-defined]
    except tk.TclError:
        return False
    return last - first < 0.9999


def _is_own_canvas(widget: tk.Misc) -> bool:
    return isinstance(widget.master, ScrollFrame) and widget is widget.master.canvas


def _outer(widget: tk.Misc) -> tk.Misc | None:
    """The widget around this one in the same window: a dialog is not inside the widget that owns it."""
    return None if widget.winfo_toplevel() is widget else widget.master


def _wheel_units(event: tk.Event, windowing: str) -> int:
    number = getattr(event, "num", 0)
    if number == 4:
        return -1
    if number == 5:
        return 1
    delta = getattr(event, "delta", 0)
    if not delta:
        return 0
    if windowing == "win32":
        return -max(1, abs(delta) // 120) * (1 if delta > 0 else -1)
    if windowing == "aqua":
        return -delta
    return -1 if delta > 0 else 1


def _wheel(event: tk.Event) -> str | None:
    widget = event.widget
    if not isinstance(widget, tk.Misc):
        return None
    horizontal = bool(getattr(event, "state", 0) & 0x1)
    units = _wheel_units(event, widget.tk.call("tk", "windowingsystem"))
    if not units:
        return None
    node: tk.Misc | None = widget
    while node is not None:
        if isinstance(node, ScrollFrame):
            if node.scroll_by(units, horizontal):
                return "break"
        elif not _is_own_canvas(node) and _scrolls_itself(node, horizontal):
            return None  # the widget scrolls itself
        node = _outer(node)
    return None


def _focused(event: tk.Event) -> None:
    widget = event.widget
    if not isinstance(widget, tk.Misc):
        return
    node = _outer(widget)
    while node is not None:
        if isinstance(node, ScrollFrame) and node.body.winfo_ismapped():
            node.see(widget)  # type: ignore[arg-type]
        node = _outer(node)


def install(widget: tk.Misc) -> None:
    """Bind the wheel and Tab focus for the whole application, once."""
    root = widget._root()  # type: ignore[attr-defined]
    if getattr(root, "_tkrad_scroll_installed", False):
        return
    root._tkrad_scroll_installed = True
    root.bind_all("<MouseWheel>", _wheel, add="+")
    root.bind_all("<Shift-MouseWheel>", _wheel, add="+")
    if root.tk.call("tk", "windowingsystem") == "x11":
        for number in (4, 5):
            root.bind_all(f"<Button-{number}>", _wheel, add="+")
            root.bind_all(f"<Shift-Button-{number}>", _wheel, add="+")
    root.bind_all("<FocusIn>", _focused, add="+")
