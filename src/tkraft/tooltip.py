"""A small hover tooltip for generated forms (standard library only)."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

DELAY_MS = 500


class Tooltip:
    """Show ``text`` in a small window after the pointer rests on ``widget``.

    ``text`` is a string or a function returning one, so a changed caption shows without
    rebuilding the tooltip. An empty text shows nothing. The tip hides on leave, click or key.
    """

    def __init__(self, widget: tk.Misc, text: str | Callable[[], str]) -> None:
        self.widget = widget
        widget._tkrad_tooltip = self  # type: ignore[attr-defined]  # a Translator finds the text here
        self._text = text
        self._job: str | None = None
        self._tip: tk.Toplevel | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        for sequence in ("<Leave>", "<ButtonPress>", "<KeyPress>", "<Destroy>"):
            widget.bind(sequence, self.hide, add="+")

    def text(self) -> str:
        return self._text() if callable(self._text) else self._text

    def set_text(self, text: str | Callable[[], str]) -> None:
        self._text = text

    def _schedule(self, _event: object = None) -> None:
        self.hide()
        if self.text():
            self._job = self.widget.after(DELAY_MS, self.show)

    def show(self) -> None:
        self._job = None
        text = self.text()
        if not text or self._tip is not None or not self.widget.winfo_exists():
            return
        tip = tk.Toplevel(self.widget)
        tip.wm_overrideredirect(True)
        tk.Label(tip, text=text, relief="solid", borderwidth=1, padx=6, pady=2).pack()
        tip.wm_geometry(f"+{self.widget.winfo_rootx() + 12}+{self.widget.winfo_rooty() + self.widget.winfo_height() + 4}")
        self._tip = tip

    def hide(self, _event: object = None) -> None:
        if self._job is not None:
            self.widget.after_cancel(self._job)
            self._job = None
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None
