"""ChatView: a conversation in bubbles with a box to write in. Standard library only.

    view = ChatView(parent, on_send=send, on_load_older=fetch)
    view.add("Hello", author="Ada")
    number = view.add("Hi Ada", own=True, status="sending")
    view.set_status(number, "sent")

Messages of others stand at the left with an avatar and the name, one's own at the right with their state of delivery.
A new day starts with its own line. The view stays at the end only while the reader is there; otherwise a button says how
many messages arrived. ``prepend`` adds older messages above without moving what is being read, and ``on_load_older``
is called when the reader reaches the top. Only the messages near the view are drawn.

Mouse: drag over text to select it, also over several messages, double click takes a word and three clicks a message,
click a link to open it, right click for Copy. Keys: Up and Down move from message to message, Page Up, Page Down, Home
and End scroll, Left and Right choose a link of the message and Enter opens it, Ctrl+A selects all, Ctrl+C copies the
selection or else the message, Escape selects nothing. In the box Enter sends and Shift+Enter starts a new line.
"""

from __future__ import annotations

import bisect
import datetime
import itertools
import os
import re
import tkinter as tk
import webbrowser
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import growingtext as growingtext
from . import indicators as indicators
from . import look as look
from . import navigation as navigation
from . import notifications as notifications
from . import paint as paint
from . import press as press

STATUSES = ("", "sending", "sent", "delivered", "read", "failed")
_STATUS_TEXT = {"sending": "Sending\u2026", "sent": "Sent", "delivered": "Delivered", "read": "Read", "failed": "Not sent"}
GROUP_SECONDS = 300  # messages of one person closer than this stand together
SHOWN_CHARACTERS = 10_000  # of a message that are drawn; Copy has them all
MOST_TYPING_NAMES = 2
DOTS_MS = 400
WHEEL_PIXELS = 48
_LINK = re.compile(r"(?:https?://|mailto:)[^\s<>\"']+")
_WORD = re.compile(r"\w+|\s+|[^\w\s]+")


@dataclass(frozen=True)
class Message:
    """One message. ``own`` is true for what the reader wrote; ``status`` says how far an own message got."""

    id: int
    text: str
    time: datetime.datetime
    author: str = ""
    own: bool = False
    status: str = ""
    picture: str = ""


def links_in(text: str) -> list[tuple[int, int]]:
    """Where the web and mail addresses of a text start and end, without the punctuation after them."""
    found = []
    for match in _LINK.finditer(text):
        address = match.group().rstrip(".,;:!?")
        for opener, closer in (("(", ")"), ("[", "]")):
            while address.endswith(closer) and address.count(closer) > address.count(opener):
                address = address[:-1].rstrip(".,;:!?")
        try:
            safe = ctl.safe_url(address)
        except ValueError:  # urlsplit refuses a broken host, such as "http://["
            safe = False
        if safe:
            found.append((match.start(), match.start() + len(address)))
    return found


def wrap_offsets(text: str, width: float, measure: Callable[[str], float]) -> list[tuple[int, int]]:
    """Where each line of a text starts and ends when it is at most ``width`` wide. Lines break at spaces and line ends;
    a word wider than a line is cut."""
    lines: list[tuple[int, int]] = []
    start = 0
    for paragraph in text.split("\n"):
        line_start = start
        used = 0.0
        end = start
        for match in re.finditer(r" *[^ ]*", paragraph):
            word = match.group()
            if not word:
                continue
            at = start + match.start()
            wide = measure(word)
            if used + wide <= width:
                used += wide
                end = at + len(word)
                continue
            bare = word.lstrip(" ")
            if used and measure(bare) <= width:
                lines.append((line_start, end))
                line_start, used, end = at + len(word) - len(bare), measure(bare), at + len(word)
                continue
            if used:
                lines.append((line_start, end))
                line_start = at + len(word) - len(bare)
            while measure(bare) > width and len(bare) > 1:
                low, high = 1, 2
                while high < len(bare) and measure(bare[:high]) <= width:
                    low, high = high, high * 2
                high = min(high, len(bare))
                while low < high:
                    middle = (low + high + 1) // 2
                    if measure(bare[:middle]) <= width:
                        low = middle
                    else:
                        high = middle - 1
                lines.append((line_start, line_start + low))
                line_start += low
                bare = bare[low:]
            used, end = measure(bare), line_start + len(bare)
        lines.append((line_start, end))
        start += len(paragraph) + 1
    return lines


def _display(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    text = text.replace("\0", "\ufffd")  # Python 3.11 hands Tk only what is before a NUL when the text has an emoji
    return text if len(text) <= SHOWN_CHARACTERS else text[:SHOWN_CHARACTERS] + "\u2026"


def _shown_links(text: str) -> list[tuple[int, int]]:
    """The links of a text made by ``_display``, without one that the cut of a long message has shortened."""
    return [(start, end) for start, end in links_in(text) if end <= SHOWN_CHARACTERS]


@dataclass
class _Shape:
    """Where the parts of a message are, from the top of its row."""

    lines: list[tuple[int, int]]
    text_width: int
    bubble_width: int
    bubble_height: int
    day: str = ""
    named: bool = False
    first: bool = True
    bubble_y: int = 0
    height: int = 0


class _Messages(ctl.Control):
    """The drawn conversation."""

    default_size = (420, 420)

    def __init__(self, view: ChatView) -> None:
        self.view = view
        self.top = 0
        self.stick = True
        self.missed = 0
        self.current = 0
        self.link = -1
        self.selection: tuple[tuple[int, int], tuple[int, int]] | None = None  # (message, offset): where it began and where it ends
        self.loading = False
        self.armed = True  # the next look at the top may ask for older messages
        self.typing: list[str] = []
        self._phase = 0
        self._dots: str | None = None
        self._tops: list[int] = []
        self._ids: list[int] = []
        self._shapes: dict[int, _Shape] = {}
        self._wraps: dict[int, tuple[int, list[tuple[int, int]], int]] = {}
        self._widths: dict[str, float] = {}
        self._metas: dict[str, int] = {}
        self._links: dict[int, list[tuple[int, int]]] = {}
        self._made_for: tuple[Any, ...] = ()
        self._stale = True
        self._total = 0
        self._text_hits: list[tuple[int, int, int, int, int, int]] = []  # top, bottom, left, message, start, end
        self._hits: list[tuple[int, int, int, int, str, int, int]] = []
        self._photos: dict[tuple[str, int], tk.PhotoImage | None] = {}
        self._clicks = (0, 0, 0)  # time, x, count
        self._pressed_link: tuple[int, int] | None = None
        self.on_scroll: Callable[[str, str], Any] | None = None
        super().__init__(view)
        self.menu = navigation.PopupMenu(self, [navigation.MenuItem("Copy", self.copy)])
        self.listen("<ButtonPress-3>", self._right_press)
        self.menu.attach(self)
        self.listen("<ButtonPress-1>", self._press)
        self.listen("<B1-Motion>", self._drag)
        self.listen("<ButtonRelease-1>", self._release)
        self.listen("<Motion>", self._motion)
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.listen(sequence, self._wheel)
        for sequence, step in (("<Up>", -1), ("<Down>", 1)):
            self.listen(sequence, lambda _event, step=step: self._step(step))
        self.listen("<Prior>", lambda _event: self._page(-1))
        self.listen("<Next>", lambda _event: self._page(1))
        self.listen("<Home>", lambda _event: self._move_to(-10**12))
        self.listen("<End>", lambda _event: self.to_end() or "break")
        self.listen("<Left>", lambda _event: self._choose_link(-1))
        self.listen("<Right>", lambda _event: self._choose_link(1))
        for sequence in ("<Return>", "<KP_Enter>", "<space>"):
            self.listen(sequence, lambda _event: self._open_current())
        self.listen("<Escape>", lambda _event: self._drop_selection())
        self.listen("<Control-c>", lambda _event: self.copy() or "break")
        self.listen("<Control-C>", lambda _event: self.copy() or "break")
        self.listen("<<Copy>>", lambda _event: self.copy() or "break")
        self.listen("<Control-a>", lambda _event: self.select_all() or "break")
        self.listen("<Destroy>", self._end)

    # -- places ----------------------------------------------------------------------------------------------

    def _wide(self) -> int:
        width = self.winfo_width()
        return width if width > 4 else int(self.cget("width"))

    def _high(self) -> int:
        height = self.winfo_height()
        return height if height > 4 else int(self.cget("height"))

    def _fonts(self) -> tuple[Any, Any, Any]:
        return self.font(), self.font(0.9, "bold"), self.font(0.85)

    def _measure(self, text: str) -> float:
        found = self._widths.get(text)
        if found is None:
            found = self.font().measure(text)
            if len(text) < 40:
                self._widths[text] = found
        return found

    def _room(self) -> int:
        """The widest a line of a message may be."""
        return max(self.px(80), min(self.px(440), int(self._wide() * 0.72) - self.px(44)))

    def changed(self) -> None:
        self._stale = True
        self.invalidate()

    def forget(self, number: int) -> None:
        self._wraps.pop(number, None)
        self._links.pop(number, None)

    def _place(self) -> None:
        room = self._room()
        fonts = self._fonts()
        made_for = (room, str(fonts[0].actual()), self.px(100), self.view.clock().date())
        if made_for != self._made_for:
            if made_for[:3] != self._made_for[:3]:
                self._wraps.clear()
                self._widths.clear()
                self._metas.clear()
            self._made_for, self._stale = made_for, True
        if not self._stale:
            return
        anchor = self._anchor()
        plain, bold, small = fonts
        line, small_line, name = plain.metrics("linespace"), small.metrics("linespace"), bold.metrics("linespace")
        metas = self._metas
        today = made_for[3]
        px = self.px  # each call asks the theme: thousands of messages use these few lengths
        p2, p10, p16, p24, p34 = px(2), px(10), px(16), px(24), px(34)
        tops, ids, shapes = [], [], {}
        y, before = self.px(8) + (self.px(28) if self.view.has_older else 0), None
        for message in self.view._messages:
            wrapped = self._wraps.get(message.id)
            if wrapped is None:
                text = _display(message.text)
                lines = wrap_offsets(text, room, self._measure)
                widest = max((int(plain.measure(text[start:end])) for start, end in lines), default=0)
                wrapped = self._wraps[message.id] = (room, lines, widest)
            _room, lines, widest = wrapped
            day = notifications.day_label(message.time.date(), today) if before is None or message.time.date() != before.time.date() else ""
            first = bool(day) or before is None or (before.own, before.author) != (message.own, message.author) \
                or abs((message.time - before.time).total_seconds()) > GROUP_SECONDS
            named = first and not message.own and bool(message.author)
            meta = self._meta(message)
            meta_wide = metas.get(meta)
            if meta_wide is None:  # few different ones: asking Tk for every message would take a tenth of a second
                meta_wide = metas[meta] = int(small.measure(meta))
            shape = _Shape(lines, widest, max(widest, meta_wide) + p24, len(lines) * line + small_line + p16, day, named, first)
            shape.bubble_y = (p34 if day else 0) + (p10 if first else p2) + (name + p2 if named else 0)
            shape.height = shape.bubble_y + shape.bubble_height
            tops.append(y)
            ids.append(message.id)
            shapes[message.id] = shape
            y += shape.height
            before = message
        if self.typing:
            y += self.px(10) + line + self.px(16)
        self._tops, self._ids, self._shapes, self._total, self._stale = tops, ids, shapes, y + self.px(8), False
        if not self.stick and anchor is not None:
            number, offset = anchor
            if number in shapes:
                self.top = tops[ids.index(number)] + shapes[number].bubble_y - offset

    def _anchor(self) -> tuple[int, int] | None:
        """The first message in view that will still be there, and where its bubble is on the screen."""
        if not self._tops:
            return None
        at = max(0, bisect.bisect_right(self._tops, self.top) - 1)
        alive = self.view._by_id
        for number, top in zip(self._ids[at:], self._tops[at:]):
            shape = self._shapes[number]
            if number in alive and top + shape.height > self.top:
                return number, top + shape.bubble_y - self.top
        return None

    def _meta(self, message: Message) -> str:
        status = _STATUS_TEXT.get(message.status, "") if message.own else ""
        return f"{message.time:%H:%M}" + (f" \u00b7 {status}" if status else "")

    def _limits(self) -> tuple[int, int]:
        last = self._total - self._high()
        return min(0, last), last

    # -- scrolling --------------------------------------------------------------------------------------------

    def _move_to(self, top: int) -> str:
        """The reader scrolled."""
        self._place()
        low, high = self._limits()
        self.top = max(low, min(top, high))
        self.stick = self.top >= high - 1
        if self.stick:
            self.missed = 0
        self.armed = True
        self.invalidate()
        return "break"

    def to_end(self) -> None:
        self.stick, self.missed = True, 0
        self.invalidate()

    def scroll(self, *how: str) -> None:
        """What a scrollbar calls."""
        if how[0] == "moveto":
            self._move_to(round(float(how[1]) * self._total))
        else:
            self._move_to(self.top + int(how[1]) * (self._high() - self.px(30) if how[2].startswith("page") else WHEEL_PIXELS))

    def _page(self, step: int) -> str:
        return self._move_to(self.top + step * (self._high() - self.px(30)))

    def _wheel(self, event: tk.Event) -> str:
        up = event.num == 4 or getattr(event, "delta", 0) > 0
        return self._move_to(self.top + (-WHEEL_PIXELS if up else WHEEL_PIXELS))

    def see(self, number: int) -> None:
        self._place()
        if number not in self._shapes:
            return
        start = self._tops[self._ids.index(number)]
        end = start + self._shapes[number].height
        if start < self.top:
            self._move_to(start - self.px(4))
        elif end > self.top + self._high():
            self._move_to(min(start, end - self._high() + self.px(4)))

    # -- drawing ----------------------------------------------------------------------------------------------

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self._place()
        low, high = self._limits()
        self.top = high if self.stick else max(low, min(self.top, high))
        self._text_hits, self._hits = [], []
        if not self.view._messages and not self.typing:
            self.create_text(width / 2, height / 2, text="No messages yet", fill=self.ink(palette, "text_muted"), font=self.font(), tags="empty")
        fonts = self._fonts()
        at = max(0, bisect.bisect_right(self._tops, self.top) - 1)
        for index in range(at, len(self._ids)):
            y = self._tops[index] - self.top
            if y >= height:
                break
            self._message(self.view._by_id[self._ids[index]], self._shapes[self._ids[index]], y, width, height, palette, fonts)
        if self.view.has_older and self.loading:
            self.create_text(width / 2, self.px(20) - self.top, text="Loading older messages\u2026", font=fonts[2],
                             fill=self.ink(palette, "text_muted"), tags="loading")
        if self.typing:
            self._typing_bubble(palette, fonts)
        if self.missed and not self.stick:
            self._missed_button(width, height, palette, fonts)
        if self.on_scroll is not None:
            total = max(1, self._total)
            self.on_scroll(str(max(0.0, self.top / total)), str(min(1.0, (self.top + height) / total)))
        if self.view.has_older and self.armed and not self.loading and self.top < self.px(80) and self.enabled:
            self.loading = True
            look.later(self, self.view._load_older)
            self.invalidate()

    def _bubble(self, x: int, y: int, wide: int, high: int, fill: str, border: str, tags: tuple[str, ...]) -> None:
        radius = self.px(12)
        if self.classic:
            self.create_rectangle(x, y, x + wide, y + high, fill=fill, outline=border or fill, tags=tags)
            return
        part, pictures = paint.corners(self, radius, fill, border, self.px(1))
        if wide < 2 * part or high < 2 * part:
            self.round_rect(x, y, x + wide, y + high, radius, fill=fill, outline=border, width=self.px(1), tags=tags)
            return
        self.create_rectangle(x + part, y, x + wide - part, y + high, fill=fill, width=0, tags=tags)
        self.create_rectangle(x, y + part, x + wide, y + high - part, fill=fill, width=0, tags=tags)
        if border:
            line = self.px(1)
            for box in ((x + part, y, x + wide - part, y + line), (x + part, y + high - line, x + wide - part, y + high),
                        (x, y + part, x + line, y + high - part), (x + wide - line, y + part, x + wide, y + high - part)):
                self.create_rectangle(*box, fill=border, width=0, tags=tags)
        for picture, px_, py in zip(pictures, (x, x + wide - part, x, x + wide - part), (y, y, y + high - part, y + high - part)):
            self._pictures.append(picture)
            self.create_image(px_, py, image=picture, anchor="nw", tags=tags)

    def _colours(self, palette: dict[str, str], own: bool) -> tuple[str, str]:
        """The fill and outline of a bubble."""
        if own:
            fill = palette["accent_soft"]
            return fill, palette["accent"] if paint.shape_of(self).contrast else ""
        return palette["surface"], palette["border"]

    def _photo(self, message: Message, size: int) -> tk.PhotoImage | None:
        key = (message.picture, size)
        if key not in self._photos:
            from . import imaging

            photo = None
            if message.picture and os.path.isfile(message.picture):
                try:
                    photo = imaging.open_picture(self, message.picture).render("cover", size, size)
                except imaging.ImagingError:
                    pass  # the initials are shown
            self._photos[key] = photo
        return self._photos[key]

    def _avatar(self, message: Message, x: int, y: int, palette: dict[str, str]) -> None:
        size = self.px(32)
        photo = self._photo(message, size)
        if photo is not None:
            self.create_image(x, y, image=photo, anchor="nw", tags="avatar")
            self.stamp(paint.outside_disc(self, size, palette["window"]), x, y)
            return
        colour = indicators.AVATAR_COLOURS[sum(map(ord, message.author)) % len(indicators.AVATAR_COLOURS)]
        self.disc(x + size / 2, y + size / 2, size / 2, fill=look.legible(self, colour, ["#ffffff"]), tags="avatar")
        self.create_text(x + size / 2, y + size / 2, text=indicators.initials(message.author), fill="#ffffff", font=self.font(0.85, "bold"), tags="avatar")

    def _message(self, message: Message, shape: _Shape, y: int, width: int, height: int, palette: dict[str, str], fonts: tuple[Any, Any, Any]) -> None:
        plain, bold, small = fonts
        number = message.id
        tags = ("message", f"m{number}")
        if shape.day:
            self.create_text(width / 2, y + self.px(20), text=shape.day, font=bold, fill=self.ink(palette, "text_muted"), tags="day")
            wide = bold.measure(shape.day) / 2 + self.px(10)
            for left, right in ((self.px(12), width / 2 - wide), (width / 2 + wide, width - self.px(12))):
                self.create_line(left, y + self.px(20), right, y + self.px(20), fill=palette["border"], tags="rule")
        top = y + shape.bubble_y
        x = width - self.px(12) - shape.bubble_width if message.own else self.px(52)
        if shape.named:
            self.create_text(x + self.px(2), top - self.px(2), text=ctl.fit_text(bold, message.author, width - x), anchor="sw", font=bold,
                             fill=self.ink(palette, "text_muted"), tags=("name", f"m{number}"))
        if shape.first and not message.own:
            self._avatar(message, self.px(12), top, palette)
        fill, border = self._colours(palette, message.own)
        self._bubble(x, top, shape.bubble_width, shape.bubble_height, fill, border, ("bubble", f"m{number}"))
        self._hits.append((x, top, x + shape.bubble_width, top + shape.bubble_height, "bubble", number, -1))
        text = _display(message.text)
        line = plain.metrics("linespace")
        links = self._links.get(number)
        if links is None:
            links = self._links[number] = _shown_links(text)
        chosen = self._selected_range(number)
        start_x, at = x + self.px(12), top + self.px(8)
        for start, end in shape.lines:
            if at + line > 0 and at < height:
                self._line(text, start, end, start_x, at, plain, palette, links, chosen, number, tags)
                self._text_hits.append((at, at + line, start_x, number, start, end))
            at += line
        status = self._meta(message)
        ink = palette["danger"] if message.status == "failed" and message.own else self.ink(palette, "text_muted")
        self.create_text(x + shape.bubble_width - self.px(12), at + small.metrics("linespace") / 2, text=status, anchor="e", font=small,
                         fill=ink, tags=("meta", f"m{number}"))
        if number == self.current and self._focused:
            self.ring(x - self.px(2), top - self.px(2), x + shape.bubble_width + self.px(2), top + shape.bubble_height + self.px(2), palette, self.px(14))

    def _line(self, text: str, start: int, end: int, x: int, y: int, font: Any, palette: dict[str, str], links: list[tuple[int, int]],
              chosen: tuple[int, int] | None, number: int, tags: tuple[str, ...]) -> None:
        """One line, cut where a link or the selection starts or ends."""
        cuts = {start, end}
        for low, high in [*links, *([chosen] if chosen else [])]:
            cuts.update(point for point in (low, high) if start < point < end)
        points = sorted(cuts)
        high_line = font.metrics("linespace")
        for low, high in zip(points, points[1:]):
            left = x + font.measure(text[start:low])
            piece = text[low:high]
            selected = chosen is not None and chosen[0] <= low and high <= chosen[1]
            which = next((index for index, (first, last) in enumerate(links) if first <= low < last), -1)
            colour = self.ink(palette)
            if which >= 0 and self.enabled:
                colour = look.legible(self, palette["accent"], [palette["surface"], palette["accent_soft"]])
            if selected:
                self.create_rectangle(left, y, left + font.measure(piece), y + high_line, fill=palette["accent"], width=0, tags="selected")
                colour = palette["accent_text"]
            self.create_text(left, y, text=piece, anchor="nw", font=font, fill=colour, tags=(*tags, "text", *(("link",) if which >= 0 else ())))
            if which >= 0:
                wide = font.measure(piece)
                self.create_line(left, y + high_line - self.px(2), left + wide, y + high_line - self.px(2), fill=colour, tags="underline")
                self._hits.append((left, y, left + wide, y + high_line, "link", number, which))
                if number == self.current and which == self.link and self._focused:
                    self.ring(left - self.px(1), y, left + wide + self.px(1), y + high_line, palette, self.px(3))

    def _typing_text(self) -> str:
        if len(self.typing) == 1:
            return f"{self.typing[0]} is typing"
        if len(self.typing) <= MOST_TYPING_NAMES:
            return f"{self.typing[0]} and {self.typing[1]} are typing"
        return "Several people are typing"

    def _typing_bubble(self, palette: dict[str, str], fonts: tuple[Any, Any, Any]) -> None:
        plain = fonts[0]
        line = plain.metrics("linespace")
        y = self._total - self.px(8) - line - self.px(16) - self.top
        text = self._typing_text()
        wide = plain.measure(text) + self.px(24) + self.px(30)
        fill, border = self._colours(palette, False)
        self._bubble(self.px(52), y, wide, line + self.px(16), fill, border, ("typing",))
        self.create_text(self.px(64), y + self.px(8), text=text, anchor="nw", font=plain, fill=self.ink(palette, "text_muted"), tags=("typing", "typing_text"))
        for dot in range(3):
            raised = self.px(3) if dot == self._phase else 0
            self.disc(self.px(52) + wide - self.px(30) + dot * self.px(8), y + self.px(8) + line / 2 - raised, self.px(2.5),
                      fill=palette["text_muted"], tags=("typing", "dot"))

    def _missed_button(self, width: int, height: int, palette: dict[str, str], fonts: tuple[Any, Any, Any]) -> None:
        text = f"{self.missed} new message{'' if self.missed == 1 else 's'} \u2193"
        plain = fonts[0]
        wide, high = plain.measure(text) + self.px(28), self.px(30)
        x, y = (width - wide) // 2, height - high - self.px(10)
        self.round_rect(x, y, x + wide, y + high, high / 2, fill=palette["accent"], shadow=self.px(3), tags="missed", relief="raised")
        self.create_text(x + wide / 2, y + high / 2, text=text, font=plain, fill=palette["accent_text"], tags="missed")
        self._hits.append((x, y, x + wide, y + high, "missed", 0, -1))

    # -- typing dots -------------------------------------------------------------------------------------------

    def set_typing(self, names: list[str]) -> None:
        self.typing = names
        if names and self._dots is None:
            self._dots = look.later(self, self._turn, DOTS_MS)
        elif not names:
            self._stop_dots()
        self.changed()

    def _turn(self) -> None:
        self._phase = (self._phase + 1) % 3
        self._dots = look.later(self, self._turn, DOTS_MS)
        self.invalidate()

    def _stop_dots(self) -> None:
        if self._dots is not None:
            look.cancel_later(self, self._dots)
            self._dots = None

    def _end(self, event: tk.Event) -> None:
        if event.widget is self:
            self._stop_dots()

    # -- selection -----------------------------------------------------------------------------------------------

    def _ordered(self) -> tuple[tuple[int, int, int], tuple[int, int, int]] | None:
        """The two ends of the selection as (position of the message, offset, message), the earlier first."""
        if self.selection is None:
            return None
        order = {message.id: index for index, message in enumerate(self.view._messages)}
        ends = sorted((order[number], offset, number) for number, offset in self.selection if number in order)
        if len(ends) != 2 or ends[0][:2] == ends[1][:2]:
            return None
        return ends[0], ends[1]

    def _selected_range(self, number: int) -> tuple[int, int] | None:
        ends = self._ordered()
        if ends is None:
            return None
        (first, start, first_id), (last, end, last_id) = ends
        index = next(i for i, message in enumerate(self.view._messages) if message.id == number)
        if not first <= index <= last:
            return None
        low = start if number == first_id else 0
        high = end if number == last_id else len(_display(self.view._by_id[number].text))
        return (low, high) if low < high else None

    def selected_text(self) -> str:
        ends = self._ordered()
        if ends is None:
            return ""
        (first, start, _a), (last, end, _b) = ends
        parts = []
        for index in range(first, last + 1):
            message = self.view._messages[index]
            text = _display(message.text)
            low, high = start if index == first else 0, end if index == last else len(text)
            part = message.text if (low, high) == (0, len(text)) else text[low:high]
            name = message.author or ("Me" if message.own else "")
            parts.append(f"{name}: {part}" if name and first != last else part)
        return "\n".join(parts)

    def select_all(self) -> None:
        messages = self.view._messages
        if messages and self.enabled:
            self.selection = ((messages[0].id, 0), (messages[-1].id, len(_display(messages[-1].text))))
            self.invalidate()

    def _drop_selection(self) -> str:
        self.selection = None
        self.invalidate()
        return "break"

    def copy(self) -> None:
        """Put the selection, or else the current message, on the clipboard."""
        text = self.selected_text()
        if not text and self.current in self.view._by_id:
            text = self.view._by_id[self.current].text
        if text and self.enabled:
            self.clipboard_clear()
            self.clipboard_append(text)

    def _offset_at(self, x: int, y: int) -> tuple[int, int] | None:
        """The message and the place in its text nearest to a point of the screen."""
        if not self._text_hits:
            return None
        top, _bottom, left, number, start, end = min(self._text_hits, key=lambda hit: max(hit[0] - y, y - hit[1] + 1, 0))
        if number not in self.view._by_id:  # removed since it was drawn
            return None
        if y < top:
            return number, start
        text = _display(self.view._by_id[number].text)[start:end]
        font = self.font()
        low, high = 0, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            if left + font.measure(text[:middle]) - font.measure(text[middle - 1:middle]) / 2 <= x:
                low = middle
            else:
                high = middle - 1
        return number, start + low

    # -- pointer ------------------------------------------------------------------------------------------------

    def _hit(self, x: int, y: int) -> tuple[str, int, int] | None:
        for left, top, right, bottom, what, number, index in reversed(self._hits):
            if left <= x < right and top <= y < bottom:
                return what, number, index
        return None

    def _press(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        hit = self._hit(event.x, event.y)
        self._pressed_link = None
        if hit is not None and hit[0] == "missed":
            self.to_end()
            return
        then, at, count = self._clicks
        count = count % 3 + 1 if event.time - then < 500 and abs(event.x - at) < self.px(6) else 1
        self._clicks = (event.time, event.x, count)
        found = self._offset_at(event.x, event.y) if hit is not None else None
        self.selection = None
        if hit is not None:
            self.current, self.link = hit[1], -1
            if hit[0] == "link":
                self._pressed_link = (hit[1], hit[2])
        if found is not None and count == 1:
            self.selection = (found, found)
        elif found is not None:
            number, offset = found
            text = _display(self.view._by_id[number].text)
            span = (0, len(text))
            if count == 2:
                span = next(((m.start(), m.end()) for m in _WORD.finditer(text) if m.start() <= offset < m.end()), span)
            self.selection = ((number, span[0]), (number, span[1]))
        self.invalidate()

    def _drag(self, event: tk.Event) -> None:
        if not self.enabled or self.selection is None or self._clicks[2] != 1:
            return
        if event.y < 0 or event.y > self._high():
            self._move_to(self.top + (-WHEEL_PIXELS if event.y < 0 else WHEEL_PIXELS) // 2)
            self.redraw()
        found = self._offset_at(event.x, event.y)
        if found is not None and found != self.selection[1]:
            self.selection = (self.selection[0], found)
            self._pressed_link = None
            self.invalidate()

    def _release(self, event: tk.Event) -> None:
        hit = self._hit(event.x, event.y)
        if self.enabled and self._pressed_link is not None and hit == ("link", *self._pressed_link) and not self.selected_text():
            self._open(*self._pressed_link)
        self._pressed_link = None

    def _motion(self, event: tk.Event) -> None:
        hit = self._hit(event.x, event.y)
        cursor = "" if not self.enabled or hit is None else "hand2" if hit[0] in ("link", "missed") else "xterm"
        if str(self.cget("cursor")) != cursor:
            self.configure(cursor=cursor)

    def _right_press(self, event: tk.Event) -> None:
        hit = self._hit(event.x, event.y)
        if hit is not None and self.enabled:
            self.current = hit[1]
            self.invalidate()

    # -- keys ----------------------------------------------------------------------------------------------------

    def _step(self, step: int) -> str:
        ids = [message.id for message in self.view._messages]
        if self.enabled and ids:
            if self.current in ids:
                self.current = ids[max(0, min(len(ids) - 1, ids.index(self.current) + step))]
            else:
                self.current = ids[-1]
            self.link = -1
            self.see(self.current)
            self.invalidate()
        return "break"

    def _links_of(self, number: int) -> list[tuple[int, int]]:
        message = self.view._by_id.get(number)
        return [] if message is None else _shown_links(_display(message.text))

    def _choose_link(self, step: int) -> str:
        links = self._links_of(self.current)
        if self.enabled and links:
            self.link = max(0, min(len(links) - 1, self.link + step))
            self.invalidate()
        return "break"

    def _open_current(self) -> str:
        if self.enabled and self._links_of(self.current):
            self._open(self.current, max(0, self.link))
        return "break"

    def _open(self, number: int, index: int) -> None:
        links = self._links_of(number)
        if index < len(links):
            text = _display(self.view._by_id[number].text)
            self.view._follow(text[links[index][0]:links[index][1]])


class ChatView(look.StateOption, look.Watchable, tk.Frame):
    """A conversation and the box to write in. ``on_send(text)`` gets what the user sends; it should ``add`` the message,
    and may return False to leave the text in the box. ``on_load_older()`` is called when the reader reaches the top; it
    should ``prepend`` what it found, at once or later. ``on_link(url)`` opens a link; without it the web browser does.
    ``composer=False`` leaves the box out."""

    def __init__(self, master: tk.Misc, messages: Iterable[Any] = (), on_send: Callable[[str], Any] | None = None,
                 on_load_older: Callable[[], Any] | None = None, on_link: Callable[[str], Any] | None = None, composer: bool = True,
                 placeholder: str = "Write a message", clock: Callable[[], datetime.datetime] | None = None, state: str = "normal",
                 **options: Any) -> None:
        for name, value in (("on_send", on_send), ("on_load_older", on_load_older), ("on_link", on_link), ("clock", clock)):
            if value is not None and not callable(value):
                raise ValueError(f"{name} must be a function, not {value!r}")
        self.on_send, self.on_load_older, self.on_link = on_send, on_load_older, on_link
        self.clock = clock or datetime.datetime.now
        self._numbers = itertools.count(1)
        self._messages: list[Message] = [self._make(item) for item in messages]
        self._by_id = {message.id: message for message in self._messages}
        self.has_older = on_load_older is not None
        self._init_state(self._check_state(state))
        super().__init__(master, borderwidth=0, highlightthickness=0, **options)
        self._init_watch()
        px = lambda value: look.px(self, value)  # noqa: E731
        self.view = _Messages(self)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.view.scroll)
        self.view.on_scroll = self.bar.set
        self.composer: growingtext.GrowingText | None = None
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.view.grid(row=0, column=0, sticky="nsew")
        self.bar.grid(row=0, column=1, sticky="ns")
        if composer:
            self.foot = tk.Frame(self, borderwidth=0)
            self.foot.grid(row=1, column=0, columnspan=2, sticky="ew")
            self.composer = growingtext.GrowingText(self.foot, placeholder=placeholder, max_lines=6, submit_on_enter=True, width=10)
            self.composer.on_submit = lambda _text: self.send()
            self.send_button = press.Button(self.foot, "Send", command=self.send, kind="accent")
            self.send_button.pack(side="right", anchor="s", padx=(0, px(12)), pady=px(10))
            self.composer.pack(side="left", fill="x", expand=True, padx=(px(12), px(8)), pady=px(10))
            self.composer.text.bind("<KeyRelease>", lambda _event: self._ready(), add="+")
            self.composer.watch(self._ready)
        look.follow(self, self.restyle)
        self.restyle()
        self._apply_enabled()

    # -- messages ------------------------------------------------------------------------------------------------

    def _make(self, spec: Any) -> Message:
        """A Message with a number of this view, from a Message, a dictionary or a text."""
        if isinstance(spec, Message):
            spec = {name: getattr(spec, name) for name in Message.__dataclass_fields__ if name != "id"}
        elif isinstance(spec, str):
            spec = {"text": spec}
        elif not isinstance(spec, dict):
            raise ValueError(f"a message is a Message, a dictionary or a text, not {spec!r}")
        unknown = sorted(set(spec) - (set(Message.__dataclass_fields__) - {"id"}), key=str)
        if unknown:
            raise ValueError(f"a message has no {unknown[0]!r}")
        text = spec.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"a message needs a text, not {text!r}")
        time = spec.get("time")
        if time is None:
            time = self.clock()
        status = spec.get("status") or ""
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(name or 'empty' for name in STATUSES)}, not {status!r}")
        author = notifications._clean(str(spec.get("author") or ""))
        return Message(next(self._numbers), notifications._clean(text), notifications._local(time), author, bool(spec.get("own")),
                       status, str(spec.get("picture") or ""))

    def add(self, text: str, author: str = "", own: bool = False, time: datetime.datetime | None = None, status: str = "", picture: str = "") -> int:
        """Add a message at the end and return its number. The reader's own message brings the view to the end."""
        message = self._make({"text": text, "author": author, "own": own, "time": time, "status": status, "picture": picture})
        self._messages.append(message)
        self._by_id[message.id] = message
        if message.own:
            self.view.stick, self.view.missed = True, 0
        elif not self.view.stick:
            self.view.missed += 1
        self.view.changed()
        return message.id

    def prepend(self, messages: Iterable[Any] = (), more: bool = True) -> list[int]:
        """Put older messages, the oldest first, above what is there, and return their numbers. What is being read stays
        where it is. ``more=False`` says there is nothing older."""
        found = [self._make(spec) for spec in messages]
        self._messages[:0] = found
        self._by_id.update({message.id: message for message in found})
        self.view.loading = False
        self.view.armed = bool(found)
        self.has_older = bool(more) and self.on_load_older is not None
        self.view.changed()
        return [message.id for message in found]

    def _load_older(self) -> None:
        if self.on_load_older is None:
            return
        try:
            self.on_load_older()
        except Exception:
            self.view.loading, self.view.armed = False, False
            self.view.invalidate()
            raise

    def get(self, number: int) -> Message | None:
        """The message with this number, or None."""
        return self._by_id.get(number)

    @property
    def messages(self) -> list[Message]:
        """The messages, the oldest first."""
        return list(self._messages)

    def set_status(self, number: int, status: str) -> None:
        """Say how far an own message got: ``sending``, ``sent``, ``delivered``, ``read`` or ``failed``."""
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(name or 'empty' for name in STATUSES)}, not {status!r}")
        message = self._by_id.get(number)
        if message is not None:
            self._swap(message, replace(message, status=status))

    def _swap(self, old: Message, new: Message) -> None:
        self._messages[self._messages.index(old)] = new
        self._by_id[new.id] = new
        self.view.changed()

    def remove(self, number: int) -> None:
        """Take a message out. A number that is gone is ignored."""
        message = self._by_id.pop(number, None)
        if message is not None:
            # The messages counted as new are the last ones: one of them that goes is not new any more.
            if self.view.missed and message in self._messages[-self.view.missed:]:
                self.view.missed -= 1
            self._messages.remove(message)
            self.view.forget(number)
            self.view.selection = None
            self.view.changed()

    def clear(self) -> None:
        """Take every message out."""
        self._messages, self._by_id = [], {}
        self.view._wraps.clear()
        self.view._links.clear()
        self.view.selection, self.view.missed, self.view.stick = None, 0, True
        self.view.changed()

    # -- the view ----------------------------------------------------------------------------------------------

    @property
    def typing(self) -> list[str]:
        """The names of those who are writing; set it to show or hide the line that says so."""
        return list(self.view.typing)

    @typing.setter
    def typing(self, names: Iterable[str] | str) -> None:
        found = [names] if isinstance(names, str) else list(names or ())
        self.view.set_typing([notifications._clean(str(name)) for name in found if str(name).strip()])

    @property
    def at_end(self) -> bool:
        """Whether the newest message is in view and new ones will be followed."""
        return self.view.stick

    def scroll_to_end(self) -> None:
        """Show the newest message."""
        self.view.to_end()

    def selected_text(self) -> str:
        """The selected text; with several messages each line starts with the name."""
        return self.view.selected_text()

    def copy(self) -> None:
        """Put the selection, or else the current message, on the clipboard."""
        self.view.copy()

    def select_all(self) -> None:
        """Select every message that is loaded."""
        self.view.select_all()

    def _follow(self, url: str) -> None:
        if self.on_link is not None:
            self.on_link(url)
        else:
            webbrowser.open(url)

    # -- writing -------------------------------------------------------------------------------------------------

    def send(self) -> None:
        """Hand what is in the box to ``on_send`` and empty it, as Enter and the Send button do."""
        if self.composer is None or not self.enabled:
            return
        text = self.composer.value
        if not text.strip() or self.on_send is None:
            return
        if self.on_send(text) is not False and look.alive(self.composer):
            self.composer.clear()
            self._ready()

    def _ready(self) -> None:
        if self.composer is not None:
            ready = self.enabled and bool(self.composer.value.strip())
            self.send_button.configure(state="normal" if ready else "disabled")

    def _apply_enabled(self) -> None:
        self.view.configure(state="normal" if self.enabled else "disabled")
        if self.composer is not None:
            self.composer.set_enabled(self.enabled)
            self._ready()

    def focus_set(self) -> None:
        if self.composer is not None:
            self.composer.focus_set()
        else:
            self.view.focus_set()

    def restyle(self) -> None:
        palette = look.colours(self)
        tk.Frame.configure(self, background=palette["window"])
        if self.composer is not None:
            self.foot.configure(background=palette["window"])
        self.view.changed()


__all__ = ["ChatView", "Message", "STATUSES", "links_in", "wrap_offsets"]
