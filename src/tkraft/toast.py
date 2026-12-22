"""Toast notifications: short messages that appear over a corner of the window, stack, and go away on their own.

    self.toast = Toast(self, position="bottom_right", duration=4000, max_visible=4)
    self.toast.success("Saved")
    self.toast.error("The upload failed", title="Upload", duration=0)    # 0 stays until clicked
    self.toast.info("Working...", on_click=open_log)

Nothing blocks and nothing grabs focus: a toast is a small frame placed over the window, so it moves
and hides with it. ``show`` and the four kind shortcuts may be called from a worker thread; the
toast is then made on the Tk thread by ``thread.Dispatcher``. Toasts past ``max_visible`` wait
and appear as earlier ones go. A click dismisses a toast; the pointer resting on one pauses its timer.
Colours come from the project's theme (``look``) and flip with light and dark.
"""

from __future__ import annotations

import itertools
import threading
import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import look as look
from . import thread as threads

KINDS = ("info", "success", "warning", "error")
HISTORY_LIMIT = 200
POSITIONS = ("top_left", "top_right", "bottom_left", "bottom_right", "top_center", "bottom_center")
MARK = {"info": "i", "success": "\u2713", "warning": "!", "error": "\u00d7"}
LIGHT = {"success": "#2e7d32", "warning": "#b45309"}
DARK = {"success": "#66bb6a", "warning": "#ffa726"}
RESUME_MS = 1500  # how long a toast stays after the pointer leaves it


def _is_dark(widget: tk.Misc, colour: str) -> bool:
    red, green, blue = (part >> 8 for part in widget.winfo_rgb(colour))
    return (0.299 * red + 0.587 * green + 0.114 * blue) < 128


class _Item:
    def __init__(self, number: int, text: str, kind: str, title: str, duration: int, on_click: Callable[[], None] | None) -> None:
        self.number, self.text, self.kind, self.title = number, text, kind, title
        self.duration, self.on_click = duration, on_click
        self.frame: tk.Frame | None = None
        self.job: str | None = None


class Toast:
    def __init__(self, master: tk.Misc, name: str = "toast", position: str = "bottom_right", duration: int = 4000,
                 max_visible: int = 4, width: int = 320, spacing: int = 8, margin: int = 16) -> None:
        if position not in POSITIONS:
            raise ValueError(f"unknown position {position!r}: choose one of {', '.join(POSITIONS)}")
        if duration < 0 or width < 80 or spacing < 0 or margin < 0:
            raise ValueError("duration, spacing and margin cannot be negative and width must be at least 80")
        if max_visible < 1:
            raise ValueError("max_visible must be at least 1")
        self.master, self.name, self.position = master, name, position
        self.duration, self.max_visible, self.width, self.spacing, self.margin = duration, max_visible, width, spacing, margin
        self._host = master.winfo_toplevel()
        self._root = master._root()  # owns the timers: one of a destroyed window is an error in Tk
        self._dispatcher = threads.Dispatcher.of(master)
        self._numbers = itertools.count(1)
        self._lock = threading.Lock()
        self._shown: list[_Item] = []
        self._waiting: list[_Item] = []
        self.history: list[tuple[int, str, str]] = []  # (number, kind, text) of every toast shown, newest last
        self._host.bind("<Configure>", lambda event: self._layout() if event.widget is self._host else None, add="+")
        look.follow(self._host, self._restyle)

    # -- the public calls ---------------------------------------------------------------

    def show(self, text: str, kind: str = "info", title: str = "", duration: int | None = None,
             on_click: Callable[[], None] | None = None) -> int:
        """Show a message and return its number. Safe from any thread."""
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind!r}: choose one of {', '.join(KINDS)}")
        seconds = self.duration if duration is None else duration
        if seconds < 0:
            raise ValueError("duration cannot be negative")
        with self._lock:
            number = next(self._numbers)
        item = _Item(number, str(text), kind, str(title), seconds, on_click)
        if self._dispatcher.on_ui_thread():
            self._add(item)
        else:
            self._dispatcher.post(self._add, item)
        return number

    def info(self, text: str, **options: Any) -> int:
        return self.show(text, "info", **options)

    def success(self, text: str, **options: Any) -> int:
        return self.show(text, "success", **options)

    def warning(self, text: str, **options: Any) -> int:
        return self.show(text, "warning", **options)

    def error(self, text: str, **options: Any) -> int:
        return self.show(text, "error", **options)

    def dismiss(self, number: int) -> None:
        """Remove one toast (shown or still waiting). Safe from any thread."""
        if self._dispatcher.on_ui_thread():
            self._remove(number)
        else:
            self._dispatcher.post(self._remove, number)

    def clear(self) -> None:
        """Remove every toast, shown and waiting."""
        if self._dispatcher.on_ui_thread():
            self._clear()
        else:
            self._dispatcher.post(self._clear)

    @property
    def visible(self) -> list[int]:
        return [item.number for item in self._shown]

    @property
    def queued(self) -> list[int]:
        return [item.number for item in self._waiting]

    # -- on the Tk thread ---------------------------------------------------------------

    def _add(self, item: _Item) -> None:
        try:
            alive = self._host.winfo_exists()
        except tk.TclError:  # the application is gone
            return
        if not alive:
            return
        self.history.append((item.number, item.kind, item.text))
        del self.history[:-HISTORY_LIMIT]
        self._waiting.append(item)
        self._fill()

    def _fill(self) -> None:
        while self._waiting and len(self._shown) < self.max_visible:
            item = self._waiting.pop(0)
            self._build(item)
            self._shown.append(item)
        self._layout()

    def _colours(self, item: _Item) -> dict[str, str]:
        palette = look.colours(self._host)
        dark = _is_dark(self._host, palette["window"])
        stripe = {
            "info": palette["accent"], "error": palette["danger"],
            "success": palette.get("success") or (DARK if dark else LIGHT)["success"],
            "warning": palette.get("warning") or (DARK if dark else LIGHT)["warning"],
        }[item.kind]
        return {"back": palette["surface"], "text": palette["text"], "muted": palette["text_muted"], "stripe": stripe, "border": palette["border"]}

    def _build(self, item: _Item) -> None:
        colours = self._colours(item)
        scale_width = look.px(self._host, self.width)
        frame = tk.Frame(self._host, background=colours["border"], padx=1, pady=1, cursor="hand2")
        inner = tk.Frame(frame, background=colours["back"])
        inner.pack(fill="both", expand=True)
        stripe = tk.Frame(inner, background=colours["stripe"], width=look.px(self._host, 5))
        stripe.pack(side="left", fill="y")
        badge = tk.Label(inner, text=MARK[item.kind], foreground=colours["stripe"], background=colours["back"], font=look.font(self._host, factor=1.4, weight="bold"), width=2)
        badge.pack(side="left", padx=(6, 0))
        body = tk.Frame(inner, background=colours["back"])
        body.pack(side="left", fill="both", expand=True, padx=(2, 10), pady=8)
        wrap = scale_width - look.px(self._host, 70)
        if item.title:
            tk.Label(body, text=item.title, foreground=colours["text"], background=colours["back"], font=look.font(self._host, weight="bold"),
                     anchor="w", justify="left", wraplength=wrap).pack(fill="x")
        tk.Label(body, text=item.text, foreground=colours["text"] if not item.title else colours["muted"], background=colours["back"],
                 anchor="w", justify="left", wraplength=wrap).pack(fill="x")
        item.frame = frame
        frame.configure(width=scale_width)
        for part in (frame, inner, stripe, badge, body, *body.winfo_children()):
            part.bind("<Button-1>", lambda _event, item=item: self._clicked(item), add="+")
            part.bind("<Enter>", lambda _event, item=item: self._pause(item), add="+")
            part.bind("<Leave>", lambda _event, item=item: self._resume(item), add="+")
        self._arm(item, item.duration)

    def _arm(self, item: _Item, milliseconds: int) -> None:
        if item.job is not None:
            self._root.after_cancel(item.job)
            item.job = None
        if milliseconds > 0 and item.frame is not None:
            item.job = self._root.after(milliseconds, lambda: self._remove(item.number))

    def _pause(self, item: _Item) -> None:
        if item.job is not None:
            self._root.after_cancel(item.job)
            item.job = None

    def _resume(self, item: _Item) -> None:
        if item.duration > 0 and item in self._shown:
            self._arm(item, min(item.duration, RESUME_MS))

    def _clicked(self, item: _Item) -> None:
        callback = item.on_click
        self._remove(item.number)
        if callback is not None:
            callback()

    def _remove(self, number: int) -> None:
        self._waiting = [item for item in self._waiting if item.number != number]
        for item in list(self._shown):
            if item.number == number:
                self._shown.remove(item)
                if item.job is not None:
                    self._root.after_cancel(item.job)
                if item.frame is not None and item.frame.winfo_exists():
                    item.frame.destroy()
                item.frame = None
        if self._host.winfo_exists():
            self._fill()

    def _clear(self) -> None:
        self._waiting.clear()
        for item in list(self._shown):
            self._remove(item.number)

    def _layout(self) -> None:
        """Stack the toasts from the chosen corner; the newest is furthest from it."""
        if not self._host.winfo_exists():
            return
        margin, gap = look.px(self._host, self.margin), look.px(self._host, self.spacing)
        top = self.position.startswith("top")
        offset = margin
        for item in self._shown:
            frame = item.frame
            if frame is None or not frame.winfo_exists():
                continue
            frame.update_idletasks()
            height = frame.winfo_reqheight()
            horizontal = {"left": {"x": margin, "relx": 0.0, "anchor_x": "w"}, "right": {"x": -margin, "relx": 1.0, "anchor_x": "e"},
                          "center": {"x": 0, "relx": 0.5, "anchor_x": ""}}[self.position.split("_")[1]]
            anchor = ("n" if top else "s") + horizontal["anchor_x"]
            frame.place(relx=horizontal["relx"], x=horizontal["x"], rely=0.0 if top else 1.0, y=offset if top else -offset,
                        anchor=anchor, width=look.px(self._host, self.width))
            frame.lift()
            offset += height + gap

    def _restyle(self) -> None:
        for item in self._shown:
            if item.frame is not None and item.frame.winfo_exists():
                item.frame.destroy()
                self._build(item)
        self._layout()
