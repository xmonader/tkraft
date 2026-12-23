"""A small dark label that explains a widget once the pointer has rested on it (standard library only)."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from . import look as look
from . import overlay as overlay

DELAY_MS = 500
WRAP = 320  # the widest a tip gets, in design pixels
SIDES = ("bottom", "right")


def keep_on_screen(window: tk.Misc, x: int, y: int) -> tuple[int, int]:
    """The nearest position to (x, y) at which all of ``window`` is on the (virtual) screen."""
    left, top = window.winfo_vrootx(), window.winfo_vrooty()
    right = left + window.winfo_vrootwidth() - window.winfo_reqwidth()
    bottom = top + window.winfo_vrootheight() - window.winfo_reqheight()
    return max(left, min(x, right)), max(top, min(y, bottom))


def bubble(owner: tk.Misc, text: str, wrap: int = WRAP) -> tk.Toplevel:
    """A hidden borderless window with ``text`` in the tooltip look. ``put`` shows it."""
    window = tk.Toplevel(owner)
    window.withdraw()
    window.wm_overrideredirect(True)
    palette = look.colours(owner)
    dark = overlay.is_dark(owner, palette["window"])
    back, ink = (palette["surface"], palette["text"]) if dark else (palette["text"], palette["surface"])
    label = tk.Label(window, text=text, relief="flat", borderwidth=0, highlightthickness=0, padx=0, pady=0, background=back, foreground=ink,
                     justify="left", wraplength=look.px(owner, wrap), font=look.font(owner, factor=0.92))
    label.pack(padx=look.px(owner, 10), pady=look.px(owner, 6))
    sheet = overlay.Sheet(window, radius=6)
    if overlay.classic(owner):  # pale yellow with a dark line around it, and square
        back, ink = look.TIP, "#000000"
        label.configure(background=back, foreground=ink)
        sheet.radius = 0
        sheet.paint(back, ink)
    else:
        sheet.paint(back, palette["border"] if dark else back)
    window._sheet = sheet  # type: ignore[attr-defined]
    return window


def put(window: tk.Toplevel, owner: tk.Misc, x: int, y: int) -> None:
    """Show a ``bubble`` at a place on the screen."""
    sheet = window._sheet  # type: ignore[attr-defined]
    sheet.cover(overlay.behind(owner.winfo_toplevel(), x, y, window.winfo_reqwidth(), window.winfo_reqheight()))
    window.wm_geometry(f"+{x}+{y}")
    window.deiconify()


class Tooltip:
    """Show ``text`` in a small window after the pointer rests on ``widget``.

    ``text`` is a string or a function returning one, so a changed caption shows without
    rebuilding the tooltip. An empty text shows nothing. The tip hides on leave, click or key. It goes below the
    widget, or beside it with ``side="right"``; ``area`` returns the part of the widget that it is about as
    ``(x, y, width, height)``, for a widget that draws several things.
    """

    def __init__(self, widget: tk.Misc, text: str | Callable[[], str], side: str = "bottom",
                 area: Callable[[], tuple[int, int, int, int]] | None = None) -> None:
        if side not in SIDES:
            raise ValueError(f"side must be one of {', '.join(SIDES)}, not {side!r}")
        self.widget, self.side, self.area = widget, side, area
        widget._tkrad_tooltip = self  # type: ignore[attr-defined]  # a Translator finds the text here
        self._text = text
        self._job: str | None = None
        self._tip: tk.Toplevel | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        for sequence in ("<Leave>", "<ButtonPress>", "<KeyPress>", "<Unmap>", "<Destroy>"):
            widget.bind(sequence, self.hide, add="+")

    def text(self) -> str:
        return self._text() if callable(self._text) else self._text

    def set_text(self, text: str | Callable[[], str]) -> None:
        self._text = text

    def restart(self) -> None:
        """Hide the tip and wait again: the pointer moved on to another part of the widget."""
        self._schedule()

    def _schedule(self, _event: object = None) -> None:
        self.hide()
        if self.text():
            self._job = self.widget.after(DELAY_MS, self.show)

    def show(self) -> None:
        if self._job is not None:
            self.widget.after_cancel(self._job)  # shown by the program before the delay was over
            self._job = None
        text = self.text()
        if not text or self._tip is not None or not self.widget.winfo_exists():
            return
        tip = bubble(self.widget, text)
        self._tip = tip
        tip.update_idletasks()
        if self._tip is not tip:
            return  # an idle callback hid it
        put(tip, self.widget, *self._position(tip))

    def _position(self, tip: tk.Toplevel) -> tuple[int, int]:
        left, top, width, height = self.area() if self.area is not None else (0, 0, self.widget.winfo_width(), self.widget.winfo_height())
        left, top = left + self.widget.winfo_rootx(), top + self.widget.winfo_rooty()
        gap, wide, high = look.px(self.widget, 6), tip.winfo_reqwidth(), tip.winfo_reqheight()
        if self.side == "right":
            x, y = left + width + gap, top + (height - high) // 2
            if x > keep_on_screen(tip, x, y)[0]:
                x = left - wide - gap
        else:
            x, y = left + (width - wide) // 2, top + height + gap
            if y > keep_on_screen(tip, x, y)[1]:
                y = top - high - gap  # over the widget it would take the pointer and flicker
        return keep_on_screen(tip, x, y)

    def hide(self, _event: object = None) -> None:
        if self._job is not None:
            self.widget.after_cancel(self._job)
            self._job = None
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None
