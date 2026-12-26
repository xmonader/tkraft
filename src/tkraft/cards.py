"""Card, StatCard, EmptyState and Timeline: containers and displays for a page. Standard library only.

    card = Card(parent, "Team", "People who can edit this project", footer=True)
    Table(card.body, ...).pack(fill="both", expand=True)          # body is white, or dark, inside the card
    Button(card.actions, "Invite", kind="accent").pack(side="right")
    Card(parent, "Report", clickable=True).on_click = open_report

    StatCard(parent, "Revenue", "$48,200", delta=12.4, trend=[3, 5, 4, 8, 11], icon="chart")
    EmptyState(parent, "folder", "No projects yet", "Create one to get started.", action="New project", command=create)
    Timeline(parent, [
        {"title": "Deployed", "time": "14:02", "text": "Version 2.1 is live.", "status": "success"},
        ("Build started", "13:58"),
    ])

``Card.actions`` is a row for buttons: at the right of the title or, with ``footer``, at the bottom under a line. A
clickable card runs ``on_click()`` for a click on it or on a label in it, and for Space and Enter;
``card.state(["disabled"])`` switches it off, as for any ttk widget.

A ``delta`` that is a number is a percentage. Text such as "-3 users" is shown as it is: a minus in front makes
it red with an arrow down, anything else green with an arrow up. Zero is grey. For numbers that should fall, such
as errors or refunds, ``lower_is_better=True`` swaps the colours; the arrow still shows the direction.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable, Mapping, Sequence
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import look as look
from . import paint as paint
from . import skin as skin
from .feedback import draw_series, series
from .press import Button, Drawn, Option, flag, handler, icon_name, words

STATUSES = ("default", "accent", "success", "warning", "danger")
PASSIVE = {"TFrame", "Frame", "TLabel", "Label", "TSeparator"}  # a click on one of these is a click on the card


def _click_style(theme: Any, name: str) -> str:
    """The style of a clickable card: ``Card`` or ``Panel`` that lights up. Made once, repainted with the theme."""
    style, element = f"Click.{name}.TFrame", f"Click{name}.panel"
    painter, px = theme._skin, theme.px
    if element in painter.style.element_names():
        return style
    shadow = skin.CARD_SHADOW if name == "Card" else 0
    pad = paint.shadow_pad(px(shadow)) if shadow else 0

    def paint_it() -> None:
        p = theme.palette()
        rest = theme.blend(p["border"], p["surface"], 0.35) if shadow else p["border"]
        edges = {"normal": (rest, 1), "hover": (theme.blend(p["border"], p["accent"], 0.6), 1), "pressed": (p["accent"], 1), "focus": (p["accent"], 3 if theme.shape.contrast else 2)}
        made = {key: painter._box(f"click.{name}.{key}", skin.CARD_RADIUS, painter.ground, edge, width, shadow, middle=96, relief="group")
                for key, (edge, width) in edges.items()}
        painter._element(element, made["normal"], ("disabled", made["normal"]), ("pressed", made["pressed"]), ("focus", made["focus"]),
                         ("active", made["hover"]), border=pad + px(skin.CARD_RADIUS), padding=pad or 1)
        painter.style.configure(style, background=p["window"])

    paint_it()
    painter.style.layout(style, [(element, {"sticky": "nsew"})])
    theme.on_change(lambda _appearance: paint_it())
    return style


class Card(ttk.Frame):
    """A raised panel with an optional title. Put the content in ``body``. See the module text."""

    on_click: Callable[[], Any] | None = None

    def __init__(self, master: tk.Misc, title: str = "", subtitle: str = "", footer: bool = False, padding: int = 16, shadow: bool = True,
                 clickable: bool = False, **options: Any) -> None:
        inner = ctl.whole(padding, "padding", 0, 200)
        self.clickable = bool(clickable)
        theme = look.theme_of(master)
        name = "Card" if shadow else "Panel"
        around = paint.shadow_pad(look.px(master, skin.CARD_SHADOW)) if shadow and theme is not None else 1
        options.setdefault("style", _click_style(theme, name) if self.clickable and theme is not None else f"{name}.TFrame")
        if theme is None:
            options.setdefault("relief", "solid")
            options.setdefault("borderwidth", 1)
        super().__init__(master, padding=around + (look.px(master, inner) if inner else 0), **options)
        gap = look.px(self, 12)
        self.header = ttk.Frame(self, style="Surface.TFrame")
        self.header.columnconfigure(0, weight=1)
        self._title = ttk.Label(self.header, style="Title.TLabel", padding=0, borderwidth=0, font=look.font(self, "TkDefaultFont", 1.2, "bold"))
        self._subtitle = ttk.Label(self.header, style="Muted.TLabel", padding=0, borderwidth=0)
        self._subtitle.bind("<Configure>", lambda event: self._subtitle.configure(wraplength=event.width))
        self.body = ttk.Frame(self, style="Surface.TFrame")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.body.grid(row=1, column=0, sticky="nsew")
        if footer:
            ttk.Separator(self).grid(row=2, column=0, sticky="ew", pady=(look.px(self, 16), gap))
            self.actions = ttk.Frame(self, style="Surface.TFrame")
            self.actions.grid(row=3, column=0, sticky="e")
        else:
            self.actions = ttk.Frame(self.header, style="Surface.TFrame")
            self.actions.grid(row=0, column=1, rowspan=2, sticky="ne", padx=(gap, 0))
            self.actions.bind("<Configure>", lambda _event: self._arrange())
        self.title, self.subtitle = title, subtitle
        look.follow(self, self._tint)
        if self.clickable:
            self._make_clickable()

    @property
    def title(self) -> str:
        return str(self._title.cget("text"))

    @title.setter
    def title(self, text: Any) -> None:
        self._title.configure(text=words(text, "title"))
        self._arrange()

    @property
    def subtitle(self) -> str:
        return str(self._subtitle.cget("text"))

    @subtitle.setter
    def subtitle(self, text: Any) -> None:
        self._subtitle.configure(text=words(text, "subtitle"))
        self._arrange()

    def _arrange(self) -> None:
        """Show the parts of the header that have something in them."""
        for row, label in enumerate((self._title, self._subtitle)):
            if label.cget("text"):
                label.grid(row=row, column=0, sticky="ew", pady=(look.px(self, 2) if row and self.title else 0, 0))
            else:
                label.grid_remove()
        in_header = str(self.actions.master) == str(self.header) and bool(self.actions.winfo_children())
        if self.title or self.subtitle or in_header:
            self.header.grid(row=0, column=0, sticky="ew", pady=(0, look.px(self, 12)))
        else:
            self.header.grid_remove()

    # -- a clickable card ---------------------------------------------------------------------------

    def _make_clickable(self) -> None:
        self.configure(takefocus=1, cursor="hand2")
        for key in ("<space>", "<Return>", "<KP_Enter>"):
            self.bind(key, self._key, add="+")
        self.bind("<Enter>", lambda _event: self._light(True), add="+")
        self.bind("<Leave>", self._left, add="+")
        window = self.winfo_toplevel()  # sees the clicks on everything in the card, also what is added later
        bound = [(sequence, window.bind(sequence, call, add="+")) for sequence, call in (
            ("<ButtonPress-1>", self._pressed), ("<ButtonRelease-1>", self._released))]

        def forget(event: tk.Event) -> None:
            if event.widget is self:
                for sequence, identifier in bound:
                    look.unbind(window, sequence, identifier)

        self.bind("<Destroy>", forget, add="+")

    def invoke(self) -> Any:
        """Run ``on_click``, as a click does."""
        return self.on_click() if self.on_click is not None and not self.instate(["disabled"]) else None

    def state(self, statespec: Any = None) -> Any:
        """The ttk states, as usual. A disabled card has grey titles and is left out of the Tab order when it is clickable."""
        result = super().state(statespec)
        if statespec is not None and any("disabled" in str(name) for name in statespec):
            off = self.instate(["disabled"])
            self._tint()
            if self.clickable:
                self.configure(takefocus=0 if off else 1, cursor="" if off else "hand2")
        return result

    def _tint(self) -> None:
        """Grey titles while disabled. The labels keep their own state: a disabled ttk label has the window's background."""
        ink = look.colours(self)["text_disabled"] if self.instate(["disabled"]) else ""  # empty: the colour of the style
        for label in (self._title, self._subtitle):
            label.configure(foreground=ink)

    def _light(self, on: bool) -> None:
        self.state(["active" if on and not self.instate(["disabled"]) else "!active"])

    def _over(self, event: tk.Event) -> bool:
        x, y = event.x_root - self.winfo_rootx(), event.y_root - self.winfo_rooty()
        return 0 <= x < self.winfo_width() and 0 <= y < self.winfo_height()

    def _left(self, event: tk.Event) -> None:
        if not self._over(event):  # not when the pointer went on to a child
            self._light(False)

    def _mine(self, widget: Any) -> bool:
        """Whether a click on ``widget`` is one on the card: not on a button or a field in it."""
        while isinstance(widget, tk.Misc) and widget is not self:
            shows_only = isinstance(widget, ctl.Control) and not widget.focusable
            if isinstance(widget, Card) and widget.clickable:
                return False
            if widget.winfo_class() not in PASSIVE and not shows_only:
                return False
            widget = widget.master
        return widget is self

    def _pressed(self, event: tk.Event) -> None:
        if not self.instate(["disabled"]) and self._mine(event.widget):
            self.state(["pressed"])

    def _released(self, event: tk.Event) -> None:
        if self.instate(["pressed"]):
            self.state(["!pressed"])
            if self._over(event):
                self.invoke()

    def _key(self, event: tk.Event) -> None:
        if event.widget is self:
            self.invoke()


class _StatFace(Drawn):
    """What a StatCard shows."""

    focusable = False
    label = Option(words)
    value_text = Option(words)
    icon = Option(icon_name)
    trend = Option(series)  # type: ignore[arg-type]
    lower_is_better = Option(flag)

    def __init__(self, master: tk.Misc, label: str, value: Any, delta: Any, trend: Sequence[float], icon: str, lower_is_better: bool) -> None:
        self.lower_is_better = lower_is_better
        self.label, self.value_text, self.trend, self.icon = label, value, trend, icon
        self.delta = delta
        super().__init__(master)

    def change(self) -> tuple[str, int]:
        """The text of the delta and its direction: 1, 0 or -1."""
        if self.delta is None or self.delta == "":
            return "", 0
        if isinstance(self.delta, str):
            text = self.delta.strip()
            return text.lstrip("+-\u2212").strip(), -1 if text[:1] in ("-", "\u2212") else 1
        return f"{abs(self.delta):,.10g}%", (self.delta > 0) - (self.delta < 0)

    def _lines(self) -> tuple[int, int, int]:
        label = self.font().metrics("linespace")
        below = self.px(24) if self.change()[0] or self.trend else 0
        return label, self.font(1.9, "bold").metrics("linespace"), below

    def natural(self, width: int) -> tuple[int, int]:
        label, value, below = self._lines()
        first = self.font().measure(self.label) + (self.px(44) if self.icon else 0)
        second = self.font(1.9, "bold").measure(self.value_text) + (self.px(44) if self.icon else 0)
        return max(self.px(190), first, second), label + self.px(4) + value + (self.px(8) + below if below else 0)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        label, value, below = self._lines()
        font, big, small = self.font(), self.font(1.9, "bold"), self.font(0.9, "bold")
        room = width
        if self.icon:
            tile = self.px(32)
            room -= tile + self.px(12)
            self.round_rect(width - tile, 0, width, tile, self.px(8), fill=palette["window" if self.classic else "accent_soft"], relief="sunken")
            self.picture(self.icon, width - tile / 2, tile / 2, self.px(16), palette["text" if self.classic else "accent"])
        self.create_text(0, label / 2, text=ctl.fit_text(font, self.label, room), font=font, fill=palette["text_muted"], anchor="w")
        self.create_text(0, label + self.px(4) + value / 2, text=ctl.fit_text(big, self.value_text, room), font=big, fill=palette["text"], anchor="w")
        text, way = self.change()
        good = -way if self.lower_is_better else way
        colour = palette[{1: "success", 0: "text_muted", -1: "danger"}[good]]
        used, middle = 0, height - below / 2
        if text:
            size, high = self.px(12), self.px(22)
            arrow = size + self.px(4) if way else 0
            used = small.measure(text) + arrow + self.px(16)
            tint = look.blend(self, palette["surface"], colour, 0.18 if self.dark else 0.1)
            if not self.classic:  # the old desktops had no tints: the colour of the text says it
                self.round_rect(0, middle - high / 2, used, middle + high / 2, self.px(6), fill=tint)
            if way:
                self.picture("arrow_up" if way > 0 else "arrow_down", self.px(8) + size / 2, middle, size, colour)
            self.create_text(self.px(8) + arrow, middle, text=text, font=small, fill=colour, anchor="w")
        if self.trend:
            wide = min(self.px(140), width - used - self.px(16)) if used else width
            tall = self.px(32) if used else below
            draw_series(self, self.trend, "area", width - wide, height - tall, wide, tall, colour if way else palette["accent"])


class StatCard(Card):
    """A card with one number: its ``label``, ``value``, ``delta`` (the change) and ``trend`` (a small chart)."""

    def __init__(self, master: tk.Misc, label: str = "", value: Any = "", delta: float | str | None = None, trend: Sequence[float] = (), icon: str = "",
                 lower_is_better: bool = False, **options: Any) -> None:
        delta = self._clean(delta)
        icon_name(icon, "icon")
        trend = series(trend, "trend")
        super().__init__(master, **options)
        self.face = _StatFace(self.body, label, value, delta, trend, icon, lower_is_better)
        self.face.pack(fill="both", expand=True)

    @staticmethod
    def _clean(delta: Any) -> Any:
        return delta if delta is None or isinstance(delta, str) else ctl.number(delta, "delta")

    @property
    def label(self) -> str:
        return self.face.label

    @label.setter
    def label(self, text: Any) -> None:
        self.face.label = text

    @property
    def value(self) -> str:
        """The number as it is shown; any object is turned into text."""
        return self.face.value_text

    @value.setter
    def value(self, value: Any) -> None:
        self.face.value_text = value

    @property
    def delta(self) -> Any:
        return self.face.delta

    @delta.setter
    def delta(self, delta: Any) -> None:
        self.face.delta = self._clean(delta)
        self.face.invalidate()

    @property
    def lower_is_better(self) -> bool:
        return self.face.lower_is_better

    @lower_is_better.setter
    def lower_is_better(self, lower: Any) -> None:
        self.face.lower_is_better = lower

    @property
    def trend(self) -> tuple[float, ...]:
        return self.face.trend

    @trend.setter
    def trend(self, values: Sequence[float]) -> None:
        self.face.trend = values


class EmptyState(Drawn):
    """What a list shows when it has nothing: an icon, a title, a text and an optional button. It centres itself."""

    focusable = False
    icon = Option(icon_name)
    title = Option(words)
    text = Option(words)
    MAX_TEXT = 340

    def __init__(self, master: tk.Misc, icon: str = "", title: str = "", text: str = "", action: str = "", command: Callable[[], Any] | None = None,
                 state: str = "normal", **options: Any) -> None:
        self.icon, self.title, self.text = icon, title, text
        self.button: Button | None = None
        handler(command, "command")
        super().__init__(master, state=state, **options)
        if action:
            self.button = Button(self, str(action), command, kind="accent", state=state)
            self._fit()

    def _apply_enabled(self) -> None:
        if self.button is not None:
            self.button.configure(state=self.state)

    def _parts(self, width: int) -> list[tuple[str, int, int]]:
        """(part, height, space under it) from the top down."""
        room = min(self.px(self.MAX_TEXT), width)
        found = []
        if self.icon:
            found.append(("icon", self.px(56), self.px(14)))
        if self.title:
            found.append(("title", self.text_height(self.title, self.font(1.2, "bold"), room), self.px(4)))
        if self.text:
            found.append(("text", self.text_height(self.text, self.font(), room), self.px(4)))
        if self.button is not None:
            found[-1:] = [(*found[-1][:2], self.px(16))] if found else []
            found.append(("button", int(self.button.cget("height")), 0))
        return found

    def natural(self, width: int) -> tuple[int, int]:
        margin = self.px(16)
        wide = self.px(self.MAX_TEXT) + 2 * margin
        parts = self._parts((width or wide) - 2 * margin)
        return wide, sum(high + gap for _part, high, gap in parts) - (parts[-1][2] if parts else 0) + 2 * margin

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        room = max(1, width - 2 * self.px(16))
        parts = self._parts(room)
        y = max(0, (height - sum(high + gap for _part, high, gap in parts) + (parts[-1][2] if parts else 0)) // 2)
        middle, wrap = width / 2, min(self.px(self.MAX_TEXT), room)
        for part, high, gap in parts:
            if part == "icon":
                if self.classic:  # a round well in the grey of the window
                    self.round_rect(round(middle - high / 2), y, round(middle - high / 2) + high, y + high, high / 2, fill=palette["window"], relief="sunken")
                else:
                    self.disc(middle, y + high / 2, high / 2, fill=look.blend(self, palette["surface_alt"], self.backdrop(), 0.15))
                self.picture(self.icon, middle, y + high / 2, self.px(24), self.ink(palette, "text_muted"))
            elif part == "button" and self.button is not None:
                self.button.place(x=round(middle), y=y, anchor="n")
                self.button.invalidate()  # it stands on this background
            else:
                font = self.font(1.2, "bold") if part == "title" else self.font()
                ink = self.ink(palette, "text" if part == "title" else "text_muted")
                self.create_text(middle, y, text=getattr(self, part), font=font, fill=ink, width=wrap, justify="center", anchor="n")
            y += high + gap


def events(items: Any, name: str = "items") -> tuple[dict[str, str], ...]:
    """Timeline items as dicts with ``title``, ``time``, ``text`` and ``status``."""
    known = ("title", "time", "text", "status")
    if isinstance(items, (str, Mapping)) or not isinstance(items, Iterable):
        raise ValueError(f"{name} must be a list, not {items!r}")
    found = []
    for item in items:
        if isinstance(item, (tuple, list)) and 1 <= len(item) <= len(known):
            item = dict(zip(known, item))
        if not isinstance(item, Mapping) or not item.get("title") or set(item) - set(known):
            raise ValueError(f"{name} must hold dicts with title, time, text and status, or tuples in that order, not {item!r}")
        entry = {key: words(item.get(key), key) for key in known}
        entry["status"] = entry["status"] or "default"
        if entry["status"] not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}, not {entry['status']!r}")
        found.append(entry)
    return tuple(found)


class Timeline(Drawn):
    """Events under each other, joined by a line. Set ``items`` to show others. The times stand at the right, or
    under the titles when one of the titles would not fit beside its time."""

    focusable = False
    items = Option(events)  # type: ignore[arg-type]

    def __init__(self, master: tk.Misc, items: Iterable[Any] = (), state: str = "normal", **options: Any) -> None:
        self.items = items
        super().__init__(master, state=state, **options)

    def _rows(self, width: int) -> list[tuple[int, int]]:
        """(height of the text, height with the space under it) of each item."""
        line, rows = self.font().metrics("linespace"), []
        stacked = self._stacked(width)
        for index, item in enumerate(self.items):
            text = self.text_height(item["text"], self.font(0.95), width - self._left()) + self.px(3) if item["text"] else 0
            text += self._time_height() if stacked and item["time"] else 0
            rows.append((text, line + text + (self.px(18) if index < len(self.items) - 1 else self.px(2))))
        return rows

    def _left(self) -> int:
        return self.px(30)

    def _time_height(self) -> int:
        return self.font(0.9).metrics("linespace") + self.px(1)

    def _stacked(self, width: int) -> bool:
        """Whether the times go under the titles; for all items alike, so that they line up."""
        font, small, room = self.font(1.0, "bold"), self.font(0.9), width - self._left() - self.px(12)
        return any(item["time"] and font.measure(item["title"]) + small.measure(item["time"]) > room for item in self.items)

    def natural(self, width: int) -> tuple[int, int]:
        wide = self.px(320)
        return wide, max(1, sum(high for _text, high in self._rows(width or wide)))

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        font, small, left = self.font(1.0, "bold"), self.font(0.9), self._left()
        line, cx, y = self.font().metrics("linespace"), self.px(9), 0
        rows, stacked = self._rows(width), self._stacked(width)
        for index, (item, (_text, high)) in enumerate(zip(self.items, rows)):
            cy = round(y + line / 2)
            if index < len(rows) - 1:
                half = self.px(2) / 2
                self.create_rectangle(round(cx - half), cy + self.px(11), round(cx + half), y + high + line // 2 - self.px(10), fill=palette["border"], width=0)
            if item["status"] == "default":
                self.disc(cx, cy, self.px(5), fill=self.backdrop(), outline=self.ink(palette, "text_disabled"), width=self.px(2))
            else:
                colour = palette[item["status"]] if self.enabled else palette["text_disabled"]
                if not self.classic:  # no glow around the mark on the old desktops
                    self.disc(cx, cy, self.px(8), fill=look.blend(self, self.backdrop(), colour, 0.2))
                self.disc(cx, cy, self.px(5 if self.classic else 4), fill=colour)
            room, below = width - left, y + line
            if item["time"] and stacked:
                self.create_text(left, below + self.px(1), text=ctl.fit_text(small, item["time"], room), font=small,
                                 fill=self.ink(palette, "text_muted"), anchor="nw")
                below += self._time_height()
            elif item["time"]:
                shown = ctl.fit_text(small, item["time"], room // 2)
                self.create_text(width, cy, text=shown, font=small, fill=self.ink(palette, "text_muted"), anchor="e")
                room -= small.measure(shown) + self.px(12)
            self.create_text(left, cy, text=ctl.fit_text(font, item["title"], room), font=font, fill=self.ink(palette), anchor="w")
            if item["text"]:
                self.create_text(left, below + self.px(3), text=item["text"], font=self.font(0.95), fill=self.ink(palette, "text_muted"),
                                 width=width - left, anchor="nw")
            y += high


__all__ = ["Card", "EmptyState", "StatCard", "Timeline"]
