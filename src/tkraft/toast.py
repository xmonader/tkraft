"""Toast notifications: short messages that appear over a corner of the window, stack, and go away on their own.

    self.toast = Toast(self, position="bottom_right", duration=4000, max_visible=4)
    self.toast.success("Saved")
    self.toast.error("The upload failed", title="Upload", duration=0)    # 0 stays until clicked
    self.toast.info("Working...", on_click=open_log)
    self.toast.show("Message archived", action=("Undo", restore))    # a button in the toast

Nothing blocks and nothing grabs focus: a toast is a small frame placed over the window, so it moves
and hides with it. ``show`` and the four kind shortcuts may be called from a worker thread; the
toast is then made on the Tk thread by ``thread.Dispatcher``. Toasts past ``max_visible`` wait
and appear as earlier ones go. A click dismisses a toast and runs its ``on_click``; the cross only dismisses it. The
pointer resting on a toast pauses its timer, and ``progress=True`` draws the time that is left as a thin line.
Colours come from the project's theme (``look``) and flip with light and dark.
"""

from __future__ import annotations

import itertools
import threading
import time
import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import look as look
from . import overlay as overlay
from . import thread as threads

KINDS = ("info", "success", "warning", "error")
HISTORY_LIMIT = 200
POSITIONS = ("top_left", "top_right", "bottom_left", "bottom_right", "top_center", "bottom_center")
RESUME_MS = 1500  # how long a toast stays after the pointer leaves it


RADIUS, SHADOW = 12, 6
SLIDE_MS, SLIDE_PIXELS = 15, 10
TICK_MS = 50  # how often the line of the remaining time moves


class _Item:
    def __init__(self, number: int, text: str, kind: str, title: str, duration: int, on_click: Callable[[], None] | None,
                 action: tuple[str, Callable[[], Any]] | None = None) -> None:
        self.number, self.text, self.kind, self.title = number, text, kind, title
        self.duration, self.on_click, self.action = duration, on_click, action
        self.frame: tk.Frame | None = None
        self.sheet: overlay.Sheet | None = None
        self.icon: overlay.StatusIcon | None = None
        self.line: tk.Frame | None = None
        self.job: str | None = None
        self.tick: str | None = None
        self.deadline = 0.0  # 0 until the toast has come to rest: its time does not run while it slides in
        self.held = False  # the pointer is on it
        self.offset: int | None = None  # pixels from the window's edge, now and at rest
        self.target = 0


class Toast:
    def __init__(self, master: tk.Misc, name: str = "toast", position: str = "bottom_right", duration: int = 4000,
                 max_visible: int = 4, width: int = 340, spacing: int = 12, margin: int = 16, animated: bool = True,
                 progress: bool = False) -> None:
        if position not in POSITIONS:
            raise ValueError(f"unknown position {position!r}: choose one of {', '.join(POSITIONS)}")
        if duration < 0 or width < 80 or spacing < 0 or margin < 0:
            raise ValueError("duration, spacing and margin cannot be negative and width must be at least 80")
        if max_visible < 1:
            raise ValueError("max_visible must be at least 1")
        self.master, self.name, self.position = master, name, position
        self.duration, self.max_visible, self.width, self.spacing, self.margin = duration, max_visible, width, spacing, margin
        self.animated, self.progress = bool(animated), bool(progress)
        self._sliding: str | None = None
        self._host = master.winfo_toplevel()
        self._root = master._root()  # owns the timers: one of a destroyed window is an error in Tk
        self._dispatcher = threads.Dispatcher.of(master)
        self._numbers = itertools.count(1)
        self._lock = threading.Lock()
        self._shown: list[_Item] = []
        self._waiting: list[_Item] = []
        self.history: list[tuple[int, str, str]] = []  # (number, kind, text) of every toast shown, newest last
        self._host.bind("<Configure>", lambda event: self._layout() if event.widget is self._host else None, add="+")
        self._host.bind("<Destroy>", self._host_gone, add="+")
        look.follow(self._host, self._restyle)

    # -- the public calls ---------------------------------------------------------------

    def show(self, text: str, kind: str = "info", title: str = "", duration: int | None = None,
             on_click: Callable[[], None] | None = None, action: tuple[str, Callable[[], Any]] | None = None) -> int:
        """Show a message and return its number. ``action`` is the text and the function of a button in the toast.
        Safe from any thread."""
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind!r}: choose one of {', '.join(KINDS)}")
        seconds = self.duration if duration is None else duration
        if seconds < 0:
            raise ValueError("duration cannot be negative")
        if action is not None and not (isinstance(action, tuple) and len(action) == 2 and callable(action[1])):
            raise ValueError(f"action must be a text and a function, not {action!r}")
        with self._lock:
            number = next(self._numbers)
        item = _Item(number, str(text), kind, str(title), seconds, on_click, action)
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

    def _build(self, item: _Item) -> None:
        host, palette = self._host, look.colours(self._host)
        back, wide = overlay.panel(host, palette), look.px(host, self.width)

        def px(value: int) -> int:
            return look.px(host, value)

        frame = item.frame = tk.Frame(host, background=back, borderwidth=0, highlightthickness=0, cursor="hand2")
        sheet = item.sheet = overlay.Sheet(frame, RADIUS, SHADOW)
        edge = palette["border"] if overlay.is_dark(host, back) else look.blend(host, palette["border"], back, 0.35)
        sheet.paint(back, edge, "raised")
        inner = tk.Frame(frame, background=back)
        inner.pack(fill="both", expand=True, padx=sheet.pad + px(12), pady=sheet.pad + px(12))
        inner.columnconfigure(1, weight=1)
        lines = 1 + bool(item.title)
        item.icon = overlay.StatusIcon(inner, item.kind, 32)
        item.icon.grid(row=0, column=0, rowspan=lines, sticky="n", padx=(0, px(12)))
        close = overlay.FlatButton(inner, icon="close", size=24, icon_size=14, command=lambda: self._remove(item.number))
        close.grid(row=0, column=2, sticky="ne", padx=(px(8), 0))
        wrap = wide - 2 * px(12) - 2 * px(12) - px(32) - px(8) - px(24)
        parts: list[tk.Misc] = [frame, sheet, inner, item.icon]
        if item.title:
            title = tk.Label(inner, text=item.title, foreground=palette["text"], background=back, font=look.font(host, weight="bold"),
                             anchor="w", justify="left", wraplength=wrap, padx=0, pady=0, borderwidth=0)
            title.grid(row=0, column=1, sticky="ew")
            parts.append(title)
        text = tk.Label(inner, text=item.text, foreground=palette["text_muted" if item.title else "text"], background=back, anchor="w",
                        justify="left", wraplength=wrap, padx=0, pady=0, borderwidth=0)
        if item.title:
            text.grid(row=1, column=1, sticky="ew", pady=(px(2), 0))
        else:
            inner.rowconfigure(0, minsize=px(32))
            text.grid(row=0, column=1, sticky="ew")
            close.grid_configure(pady=(px(4), 0))
        parts.append(text)
        if item.action is not None:
            label, run = item.action
            button = overlay.FlatButton(inner, text=label, kind="soft", size=28, command=lambda: self._clicked(item, run))
            button.grid(row=2, column=1, sticky="w", pady=(px(10), 0))
        if self.progress and item.duration > 0:
            item.line = tk.Frame(frame, background=item.icon.colour, height=px(2))
        for part in parts:
            part.bind("<Button-1>", lambda _event: self._clicked(item, item.on_click), add="+")
        for part in (*parts, *inner.winfo_children()):
            part.bind("<Enter>", lambda _event: self._hold(item), add="+")
            part.bind("<Leave>", lambda _event: self._resume(item), add="+")

    # -- the timer --------------------------------------------------------------------------------

    def _arm(self, item: _Item, milliseconds: int) -> None:
        self._pause(item)
        if milliseconds > 0 and item.frame is not None and not item.held:
            item.deadline = time.monotonic() + milliseconds / 1000
            item.job = self._root.after(milliseconds, lambda: self._remove(item.number))
            if item.line is not None:
                self._draw_line(item)

    def _draw_line(self, item: _Item) -> None:
        item.tick = None
        if item.line is None or item.sheet is None or not item.line.winfo_exists():
            return
        left = max(0.0, item.deadline - time.monotonic()) * 1000 / item.duration
        side = item.sheet.pad + look.px(self._host, RADIUS)
        width = round((look.px(self._host, self.width) - 2 * look.px(self._host, RADIUS)) * min(1.0, left))
        item.line.place(x=side, rely=1.0, y=-item.sheet.pad - look.px(self._host, 1), anchor="sw", width=max(1, width))
        item.tick = self._root.after(TICK_MS, lambda: self._draw_line(item))

    def _hold(self, item: _Item) -> None:
        item.held = True
        self._pause(item)

    def _pause(self, item: _Item) -> None:
        for name in ("job", "tick"):
            job = getattr(item, name)
            if job is not None:
                self._root.after_cancel(job)
                setattr(item, name, None)

    def _resume(self, item: _Item) -> None:
        item.held = False
        if item.duration > 0 and item in self._shown:
            self._arm(item, min(item.duration, RESUME_MS))

    def _clicked(self, item: _Item, callback: Callable[[], Any] | None) -> None:
        self._remove(item.number)
        if callback is not None:
            callback()

    def _host_gone(self, event: tk.Event) -> None:
        if event.widget is not self._host:
            return
        self._waiting.clear()
        shown, self._shown = self._shown, []
        try:
            for item in shown:
                self._pause(item)
            if self._sliding is not None:
                self._root.after_cancel(self._sliding)
        except tk.TclError:
            pass  # the application goes with it, and its timers too
        self._sliding = None

    def _remove(self, number: int) -> None:
        self._waiting = [item for item in self._waiting if item.number != number]
        for item in list(self._shown):
            if item.number == number:
                self._shown.remove(item)
                self._pause(item)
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
        """Stack the toasts from the chosen corner; the newest is furthest from it and slides in from beyond the stack."""
        if not self._host.winfo_exists():
            return
        gap, offset = look.px(self._host, self.spacing), None
        for item in list(self._shown):
            frame, sheet = item.frame, item.sheet
            if frame is None or sheet is None or not frame.winfo_exists():
                continue
            frame.update_idletasks()
            if not frame.winfo_exists():
                continue  # an idle callback dismissed it
            pad = sheet.pad  # margin and spacing are measured from the card, not from its shadow
            offset = max(0, look.px(self._host, self.margin) - pad) if offset is None else offset
            item.target = offset
            if item.offset is None or not self.animated:
                item.offset = offset + (look.px(self._host, SLIDE_PIXELS) if self.animated else 0)
            self._put(item)
            frame.lift()
            self._cover(item)
            offset += frame.winfo_reqheight() + max(0, gap - 2 * pad)
        if self._sliding is None:
            self._slide()

    def _put(self, item: _Item) -> None:
        assert item.frame is not None and item.sheet is not None
        pad, margin = item.sheet.pad, look.px(self._host, self.margin)
        top, side = self.position.startswith("top"), self.position.split("_")[1]
        relx, x, anchor = {"left": (0.0, margin - pad, "w"), "right": (1.0, pad - margin, "e"), "center": (0.5, 0, "")}[side]
        away = item.offset or 0
        item.frame.place(relx=relx, x=x, rely=0.0 if top else 1.0, y=away if top else -away, anchor=("n" if top else "s") + anchor,
                         width=look.px(self._host, self.width) + 2 * pad)

    def _cover(self, item: _Item) -> None:
        """Paint what is behind the toast around its corners and under its shadow."""
        frame, sheet = item.frame, item.sheet
        assert frame is not None and sheet is not None
        wide, high = look.px(self._host, self.width) + 2 * sheet.pad, frame.winfo_reqheight()
        room = self._host.winfo_width() - wide
        away = max(0, look.px(self._host, self.margin) - sheet.pad)
        left = {"left": away, "right": room - away, "center": room // 2}[self.position.split("_")[1]]
        above = item.target if self.position.startswith("top") else self._host.winfo_height() - item.target - high
        sheet.cover(overlay.behind(self._host, self._host.winfo_rootx() + left, self._host.winfo_rooty() + above, wide, high,
                                   [other.frame for other in self._shown if other.frame is not None]))

    def _slide(self) -> None:
        """Move every toast part of the way to its place, until all have arrived."""
        self._sliding = None
        if not self._host.winfo_exists():
            return
        moving = False
        for item in self._shown:
            if item.frame is None or item.offset is None or not item.frame.winfo_exists():
                continue
            if item.offset == item.target:
                if item.deadline == 0:
                    self._arm(item, item.duration)
                continue
            distance = item.target - item.offset
            item.offset = item.target if not self.animated or abs(distance) < 2 else item.offset + round(distance * 0.4)
            moving = True
            self._put(item)
        if moving:
            self._sliding = self._root.after(SLIDE_MS, self._slide)

    def _restyle(self) -> None:
        for item in self._shown:
            if item.frame is not None and item.frame.winfo_exists():
                running = item.job is not None and item.deadline > 0
                left = max(1, round((item.deadline - time.monotonic()) * 1000)) if running else 0
                self._pause(item)
                item.frame.destroy()
                self._build(item)
                if left:
                    self._arm(item, left)
        self._layout()
