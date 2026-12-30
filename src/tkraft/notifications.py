"""NotificationCentre: a panel with the history of what a program had to say. Standard library only.

    centre = NotificationCentre(panel, toast=toast.Toast(root))
    centre.on_change = lambda unread: setattr(badge, "count", unread)        # an indicators.Badge
    centre.post("Backup finished", "1 204 files", kind="success", actions=[("Open folder", show_folder)])

Entries stand under the day they were posted on, the newest first. An entry that was not read has a dot and a bold
title. ``post`` may be called from a worker thread; everything else belongs to the Tk thread. ``limit`` is how many are
kept: the oldest go first. With a ``toast.Toast`` each new entry is also shown as a toast, with its first action. The
time of an entry is the one given to ``post``, else what ``clock()`` says.

Mouse: a click on an entry marks it read and opens it (``on_open``), a button runs its action, the cross removes it.
Keys: Up, Down, Page Up, Page Down, Home and End move between entries, Left and Right between the buttons of one,
Enter or Space presses the chosen button or opens the entry, M marks it read or unread, Delete removes it.
"""

from __future__ import annotations

import calendar
import datetime
import itertools
import threading
import tkinter as tk
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import icons as icons
from . import look as look
from . import overlay as overlay
from . import thread as threads
from . import toast as toasts

KINDS = toasts.KINDS
MAX_LIMIT = 10_000
MAX_ACTIONS = 3
SHOWN_TITLE, SHOWN_TEXT = 200, 600  # characters of an entry that are drawn
WHEEL_PIXELS = 48
_ICONS = {"info": "info", "success": "check", "warning": "warning", "error": "error"}
_TONES = {"info": "accent", "success": "success", "warning": "warning", "error": "danger"}
Action = tuple[str, Callable[[], Any]]


@dataclass(frozen=True)
class Notification:
    """One entry of the history. ``actions`` are pairs of the text of a button and its function."""

    id: int
    title: str
    text: str
    kind: str
    time: datetime.datetime
    actions: tuple[Action, ...] = ()
    read: bool = False


def day_label(day: datetime.date, today: datetime.date) -> str:
    """The heading of a day: Today, Yesterday, or the weekday and the date (with the year when it is another one)."""
    if day == today:
        return "Today"
    if day == today - datetime.timedelta(days=1):
        return "Yesterday"
    text = f"{calendar.day_name[day.weekday()]} {day.day} {calendar.month_name[day.month]}"
    return text if day.year == today.year else f"{text} {day.year}"


def _local(time: Any) -> datetime.datetime:
    """A time without a zone, in local time: entries with and without one can then be put in order."""
    if not isinstance(time, datetime.datetime):
        raise ValueError(f"time must be a datetime, not {time!r}")
    return time.astimezone().replace(tzinfo=None) if time.tzinfo is not None else time


def _clean(text: str) -> str:
    """Text that Tk takes: half of a surrogate pair, as broken JSON can give, is replaced."""
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def _shown(text: str, most: int) -> str:
    return text if len(text) <= most else text[:most].rstrip() + "\u2026"


class _History(ctl.Control):
    """The drawn entries. Only those in view are drawn."""

    default_size = (360, 420)

    def __init__(self, centre: NotificationCentre) -> None:
        self.centre = centre
        self.top = 0
        self.current = 0  # the id of the entry that the keys act on
        self.button = -1  # which of its buttons is chosen
        self._rows: list[tuple[int, int, str, Any]] = []  # top, bottom, the heading of a day or "", the entry
        self._places: dict[int, tuple[int, int]] = {}
        self._heights: dict[int, int] = {}
        self._measured_for: tuple[Any, ...] = ()
        self._stale = True
        self._hits: list[tuple[int, int, int, int, str, int, int]] = []
        self.on_scroll: Callable[[str, str], Any] | None = None
        super().__init__(centre)
        self.listen("<ButtonRelease-1>", self._click)
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.listen(sequence, self._wheel)
        for sequence, step in (("<Up>", -1), ("<Down>", 1), ("<Home>", -MAX_LIMIT), ("<End>", MAX_LIMIT)):
            self.listen(sequence, lambda _event, step=step: self._step(step))
        self.listen("<Prior>", lambda _event: self._step(-5))
        self.listen("<Next>", lambda _event: self._step(5))
        self.listen("<Left>", lambda _event: self._choose(-1))
        self.listen("<Right>", lambda _event: self._choose(1))
        for sequence in ("<Return>", "<KP_Enter>", "<space>"):
            self.listen(sequence, lambda _event: self._press())
        self.listen("<Delete>", lambda _event: self._on_current(centre.remove))
        for sequence in ("<m>", "<M>"):
            self.listen(sequence, lambda _event: self._on_current(centre._toggle_read))
        self.listen("<FocusIn>", lambda _event: self._start())

    # -- places ----------------------------------------------------------------------------------------------

    def changed(self) -> None:
        """The entries are not what they were: place them again, keeping what is at the top in view."""
        anchor = None
        if self.top > 0 and not self._stale:
            anchor = next(((entry.id, start - self.top) for start, end, _day, entry in self._rows if entry is not None and end > self.top), None)
        self._stale = True
        if anchor is not None:
            self._place()
            if anchor[0] in self._places:
                self.top = self._places[anchor[0]][0] - anchor[1]
        self.invalidate()

    def _wide(self) -> int:
        width = self.winfo_width()
        return width if width > 4 else int(self.cget("width"))

    def _high(self) -> int:
        height = self.winfo_height()
        return height if height > 4 else int(self.cget("height"))

    def _fonts(self) -> tuple[Any, Any, Any]:
        return self.font(), self.font(weight="bold"), self.font(0.9)

    def _measure(self, text: str, font: Any, width: int) -> int:
        """The height that a text takes when it is wrapped to ``width``."""
        item = self.create_text(0, -10_000, text=text, font=font, width=width, anchor="nw")
        box = self.bbox(item)
        self.delete(item)
        return box[3] - box[1] if box else 0

    def _text_width(self) -> int:
        return max(self.px(80), self._wide() - self.px(44) - self.px(40))

    def _height_of(self, entry: Notification, fonts: tuple[Any, Any, Any]) -> int:
        plain, bold, small = fonts
        width = self._text_width()
        height = self.px(10) + self._measure(_shown(entry.title or entry.text, SHOWN_TITLE), bold, width)
        if entry.title and entry.text:
            height += self.px(2) + self._measure(_shown(entry.text, SHOWN_TEXT), plain, width)
        height += self.px(2) + small.metrics("linespace")
        if entry.actions:
            height += self.px(6) + self.px(28)
        return height + self.px(10)

    def _place(self) -> None:
        fonts = self._fonts()
        made_for = (self._wide(), str(fonts[0].actual()), self.px(100))
        if made_for != self._measured_for:
            self._heights.clear()
            self._measured_for = made_for
            self._stale = True
        if not self._stale:
            return
        today = self.centre.clock().date()
        rows: list[tuple[int, int, str, Any]] = []
        places, heights = {}, {}
        y, day = 0, None
        for entry in self.centre.entries:
            if entry.time.date() != day:
                day = entry.time.date()
                rows.append((y, y + self.px(30), day_label(day, today), None))
                y += self.px(30)
            tall = self._heights.get(entry.id) or self._height_of(entry, fonts)
            heights[entry.id] = tall
            places[entry.id] = (y, y + tall)
            rows.append((y, y + tall, "", entry))
            y += tall
        self._rows, self._places, self._heights, self._stale = rows, places, heights, False

    @property
    def total(self) -> int:
        self._place()
        return self._rows[-1][1] if self._rows else 0

    def scroll(self, *how: str) -> None:
        """What a scrollbar calls."""
        if how[0] == "moveto":
            self.top = round(float(how[1]) * self.total)
        else:
            self.top += int(how[1]) * (self._high() - self.px(30) if how[2].startswith("page") else WHEEL_PIXELS)
        self.invalidate()

    def _wheel(self, event: tk.Event) -> str:
        up = event.num == 4 or getattr(event, "delta", 0) > 0
        self.scroll("scroll", "-1" if up else "1", "units")
        return "break"

    def see(self, number: int) -> None:
        self._place()
        if number not in self._places:
            return
        start, end = self._places[number]
        if start - self.px(30) < self.top:
            self.top = start - self.px(30)
        elif end > self.top + self._high():
            self.top = min(start, end - self._high())
        self.invalidate()

    # -- drawing -----------------------------------------------------------------------------------------------

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self._place()
        self.top = max(0, min(self.top, self.total - height))
        self._hits = []
        if not self._rows:
            self.create_text(width / 2, height / 3, text="No notifications", fill=self.ink(palette, "text_muted"), font=self.font())
        fonts = self._fonts()
        for start, end, day, entry in self._rows:
            y, bottom = start - self.top, end - self.top
            if bottom <= 0:
                continue
            if y >= height:
                break
            if entry is None:
                self.create_text(self.px(12), y + self.px(18), text=day, anchor="w", font=self.font(0.9, "bold"),
                                 fill=self.ink(palette, "text_muted"), tags="day")
            else:
                self._entry(entry, y, bottom, width, palette, fonts)
        if self.on_scroll is not None:
            total = max(1, self.total)
            self.on_scroll(str(self.top / total), str(min(1.0, (self.top + height) / total)))

    def _entry(self, entry: Notification, y: int, bottom: int, width: int, palette: dict[str, str], fonts: tuple[Any, Any, Any]) -> None:
        plain, bold, small = fonts
        px, tags = self.px, ("entry", f"e{entry.id}")
        left, wide = px(44), self._text_width()
        if not entry.read:
            self.round_rect(px(4), y + px(2), width - px(4), bottom - px(2), px(8), fill=look.blend(self, palette["window"], palette["accent"], 0.07),
                            tags="unread")
            self.disc(px(10), y + px(19), px(3), fill=self.ink(palette, "accent"), tags=("dot"))
        tone = palette[_TONES[entry.kind]]
        picture = icons.image(self, _ICONS[entry.kind], px(18), tone if self.enabled else palette["text_disabled"])
        self.create_image(px(27), y + px(19), image=picture, tags=("icon",))
        self._pictures.append(picture)
        item = self.create_text(left, y + px(10), text=_shown(entry.title or entry.text, SHOWN_TITLE), anchor="nw", width=wide,
                                font=plain if entry.read else bold, fill=self.ink(palette), tags=(*tags, "title"))
        at = self.bbox(item)[3] + px(2)
        if entry.title and entry.text:
            item = self.create_text(left, at, text=_shown(entry.text, SHOWN_TEXT), anchor="nw", width=wide, font=plain,
                                    fill=self.ink(palette, "text_muted"), tags=(*tags, "text"))
            at = self.bbox(item)[3] + px(2)
        self.create_text(left, at, text=f"{entry.time:%H:%M}", anchor="nw", font=small, fill=self.ink(palette, "text_muted"), tags=(*tags, "time"))
        at += small.metrics("linespace") + px(6)
        self._hits.append((0, y, width, bottom, "entry", entry.id, -1))
        chosen = entry.id == self.current and self._focused
        x = left
        for number, (label, _run) in enumerate(entry.actions):
            text = ctl.fit_text(plain, label, max(px(20), wide // len(entry.actions) - px(24)))
            high, long = px(28), plain.measure(text) + px(24)
            self.round_rect(x, at, x + long, at + high, px(8), fill=palette["surface"], outline=palette["border"], width=px(1), relief="raised", tags="action")
            self.create_text(x + long / 2, at + high / 2, text=text, font=plain, fill=self.ink(palette, "accent"), tags=(*tags, "action"))
            if chosen and number == self.button:
                self.ring(x - px(2), at - px(2), x + long + px(2), at + high + px(2), palette, px(10))
            self._hits.append((x, at, x + long, at + high, "action", entry.id, number))
            x += long + px(8)
        cross = icons.image(self, "close", px(12), palette["text_muted" if self.enabled else "text_disabled"])
        self.create_image(width - px(20), y + px(18), image=cross, tags=("remove", f"x{entry.id}"))
        self._pictures.append(cross)
        self._hits.append((width - px(32), y + px(6), width - px(8), y + px(30), "remove", entry.id, -1))
        if chosen and self.button < 0:
            self.ring(px(3), y + px(1), width - px(3), bottom - px(1), palette, px(8))

    # -- pointer and keys ---------------------------------------------------------------------------------------

    def _click(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        for left, top, right, bottom, what, number, index in reversed(self._hits):
            if left <= event.x < right and top <= event.y < bottom:
                self.current, self.button = number, -1
                if what == "remove":
                    self.centre.remove(number)
                else:
                    self.centre.activate(number, index if what == "action" else None)
                return

    def _start(self) -> None:
        entries = self.centre.entries
        if entries and self.current not in {entry.id for entry in entries}:
            self.current, self.button = entries[0].id, -1
        self.invalidate()

    def _step(self, step: int) -> str:
        ids = [entry.id for entry in self.centre.entries]
        if self.enabled and ids:
            at = ids.index(self.current) if self.current in ids else 0
            self.current, self.button = ids[max(0, min(len(ids) - 1, at + step))], -1
            self.see(self.current)
        return "break"

    def _choose(self, step: int) -> str:
        entry = self.centre.get(self.current)
        if self.enabled and entry is not None:
            self.button = max(-1, min(len(entry.actions) - 1, self.button + step))
            self.invalidate()
        return "break"

    def _press(self) -> str:
        if self.enabled and self.centre.get(self.current) is not None:
            self.centre.activate(self.current, self.button if self.button >= 0 else None)
        return "break"

    def _on_current(self, call: Callable[[int], Any]) -> str:
        if not self.enabled or self.centre.get(self.current) is None:
            return "break"
        ids = [entry.id for entry in self.centre.entries]
        at = ids.index(self.current)
        number = self.current
        call(number)
        if self.centre.get(number) is None:  # it went: the next one takes the keys
            left = [entry.id for entry in self.centre.entries]
            self.current, self.button = left[min(at, len(left) - 1)] if left else 0, -1
            self.see(self.current)
        return "break"


class NotificationCentre(look.StateOption, look.Watchable, tk.Frame):
    """The history of notifications with its buttons. ``value`` and ``unread`` are the number of entries not read;
    ``on_change`` and ``watch`` tell when it changes. ``on_open(entry)`` runs when the user opens an entry."""

    on_open: Callable[[Notification], Any] | None = None

    def __init__(self, master: tk.Misc, limit: int = 200, clock: Callable[[], datetime.datetime] | None = None,
                 toast: toasts.Toast | None = None, state: str = "normal", **options: Any) -> None:
        self.limit = ctl.whole(limit, "limit", 1, MAX_LIMIT)
        if clock is not None and not callable(clock):
            raise ValueError(f"clock must be a function, not {clock!r}")
        if toast is not None and not isinstance(toast, toasts.Toast):
            raise ValueError(f"toast must be a toast.Toast, not {toast!r}")
        self.clock = clock or datetime.datetime.now
        self.toast = toast
        self._init_state(self._check_state(state))
        super().__init__(master, borderwidth=0, highlightthickness=0, **options)
        self._init_watch()
        self._entries: list[Notification] = []  # the newest first
        self._numbers = itertools.count(1)
        self._lock = threading.Lock()
        self._told = 0
        self._dispatcher = threads.Dispatcher.of(self)
        px = lambda value: look.px(self, value)  # noqa: E731
        self.header = tk.Frame(self, borderwidth=0)
        self.caption = tk.Label(self.header, text="Notifications", borderwidth=0, padx=px(4), anchor="w")
        self.caption.pack(side="left")
        self.clear_button = overlay.FlatButton(self.header, text="Clear", size=28, command=self.clear)
        self.clear_button.pack(side="right")
        self.read_button = overlay.FlatButton(self.header, text="Mark all read", size=28, command=self.mark_read)
        self.read_button.pack(side="right", padx=(0, px(4)))
        self.history = _History(self)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.history.scroll)
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.header.grid(row=0, column=0, columnspan=2, sticky="ew", padx=px(8), pady=(px(8), 0))
        self.history.grid(row=1, column=0, sticky="nsew", pady=(px(4), 0))
        self.bar.grid(row=1, column=1, sticky="ns", pady=(px(4), 0))
        self.history.on_scroll = look.hide_when_not_needed(self.bar)
        look.follow(self, self.restyle)
        self.restyle()
        self._apply_enabled()

    # -- entries ----------------------------------------------------------------------------------------------

    def post(self, title: str, text: str = "", kind: str = "info", actions: Iterable[Action] = (), time: datetime.datetime | None = None,
             toast: bool = True) -> int:
        """Add an entry and return its number. ``toast=False`` adds it without a toast. Safe from any thread."""
        if not isinstance(title, str) or not isinstance(text, str) or not (title.strip() or text.strip()):
            raise ValueError(f"a notification needs a title or a text, not {title!r} and {text!r}")
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}, not {kind!r}")
        buttons = tuple(actions or ())
        if len(buttons) > MAX_ACTIONS or not all(isinstance(one, tuple) and len(one) == 2 and isinstance(one[0], str) and one[0] and callable(one[1])
                                                 for one in buttons):
            raise ValueError(f"actions must be at most {MAX_ACTIONS} pairs of a text and a function, not {actions!r}")
        title, text = _clean(title), _clean(text)
        buttons = tuple((_clean(label), run) for label, run in buttons)
        when = None if time is None else _local(time)
        with self._lock:
            number = next(self._numbers)
        if self._dispatcher.on_ui_thread():
            self._add(number, title, text, kind, buttons, when, toast)
        else:
            self._dispatcher.post(self._add, number, title, text, kind, buttons, when, toast)
        return number

    def _add(self, number: int, title: str, text: str, kind: str, actions: tuple[Action, ...], time: datetime.datetime | None, toast: bool) -> None:
        if not look.alive(self):
            return
        entry = Notification(number, title, text, kind, time or _local(self.clock()), actions)
        at = next((index for index, other in enumerate(self._entries) if (other.time, other.id) < (entry.time, entry.id)), len(self._entries))
        self._entries.insert(at, entry)
        del self._entries[self.limit:]
        self._updated()
        if toast and self.toast is not None and self.get(number) is not None:
            first = None if not actions else (actions[0][0], lambda: self.activate(number, 0))
            self.toast.show(entry.text or entry.title, kind, title=entry.title if entry.text else "", action=first,
                            on_click=lambda: self.activate(number))

    @property
    def entries(self) -> list[Notification]:
        """The entries, the newest first."""
        return list(self._entries)

    def get(self, number: int) -> Notification | None:
        """The entry with this number, or None when it is gone."""
        return next((entry for entry in self._entries if entry.id == number), None)

    @property
    def unread(self) -> int:
        """How many entries were not read."""
        return sum(not entry.read for entry in self._entries)

    value = unread

    def mark_read(self, number: int | None = None, read: bool = True) -> None:
        """Mark one entry, or all of them without a number. A number that is gone is ignored."""
        self._entries = [replace(entry, read=bool(read)) if number is None or entry.id == number else entry for entry in self._entries]
        self._updated()

    def _toggle_read(self, number: int) -> None:
        entry = self.get(number)
        if entry is not None:
            self.mark_read(number, not entry.read)

    def remove(self, number: int) -> None:
        """Take one entry out. A number that is gone is ignored."""
        self._entries = [entry for entry in self._entries if entry.id != number]
        self._updated()

    def clear(self) -> None:
        """Take every entry out."""
        self._entries = []
        self._updated()

    def activate(self, number: int, action: int | None = None) -> None:
        """What a click does: mark the entry read, then run the action with that position, or ``on_open``."""
        entry = self.get(number)
        if entry is None or not look.alive(self):
            return
        if action is not None and not 0 <= action < len(entry.actions):
            raise ValueError(f"the entry has no action {action!r}")
        self.mark_read(number)
        if action is not None:
            entry.actions[action][1]()
        elif self.on_open is not None:
            self.on_open(replace(entry, read=True))

    # -- the panel ---------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        """Draw again. Call it when the day has changed, so that Today and Yesterday are right."""
        self.history._stale = True
        self.history.invalidate()

    def _updated(self) -> None:
        if not look.alive(self):
            return
        self.history.changed()
        self._buttons()
        unread = self.unread
        if unread != self._told:
            self._told = unread
            self._changed()

    def _buttons(self) -> None:
        self.read_button.configure(state="normal" if self.enabled and self.unread else "disabled")
        self.clear_button.configure(state="normal" if self.enabled and self._entries else "disabled")

    def _apply_enabled(self) -> None:
        self.history.configure(state="normal" if self.enabled else "disabled")
        self._buttons()

    def focus_set(self) -> None:
        self.history.focus_set()

    def restyle(self) -> None:
        palette = look.colours(self)
        for part in (self, self.header):
            tk.Frame.configure(part, background=palette["window"])
        self.caption.configure(background=palette["window"], foreground=palette["text"], font=look.font(self, factor=1.1, weight="bold"))
        self.history.changed()


__all__ = ["KINDS", "Notification", "NotificationCentre", "day_label"]
