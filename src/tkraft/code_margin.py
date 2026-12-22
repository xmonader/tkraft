"""What a ``CodeEditor`` draws beside and over its text, for the lines in view only. Standard library only.

``Strip``     a narrow canvas beside the text with one picture on some of the lines.
``Overlays``  small widgets laid over the text: the wavy lines under markers and the dots after a folded line.

Tk 8.6 cannot draw a wavy underline, and a text cannot be drawn on. An overlay is a label as low as the free space under
the letters of a line, with the wave as its picture. It is placed again after each scroll and edit, and passes the
mouse on to the text.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import icons as icons
from . import look as look
from . import paint as paint

Row = tuple[int, int, int, Any, str]  # line, top, height, picture, colour of a box behind it
Piece = tuple[int, int, int, int, Any, str, int]  # left, top, width, height, picture, background, line that a click opens (0: none)
WAVE = 1200  # width of the picture of a wave; a longer line gets another one after it


class Strip(tk.Canvas):
    """Pictures beside the lines of a text. ``on_click(line)`` runs for a line with a picture, and ``on_hover(line)`` when
    the pointer comes to one or leaves it (0)."""

    def __init__(self, master: tk.Misc, width: int, on_click: Callable[[int], None], on_hover: Callable[[int], None], on_empty: Callable[[], None]) -> None:
        super().__init__(master, width=width, height=1, highlightthickness=0, borderwidth=0, takefocus=0)
        self.across = width
        self.rows: list[Row] = []
        self.hot = 0
        self._on_click, self._on_hover, self._on_empty = on_click, on_hover, on_empty
        self._pictures: list[Any] = []
        self.bind("<Motion>", lambda event: self._point(self.line_at(event.y)))
        self.bind("<Leave>", lambda _event: self._point(0))
        self.bind("<Button-1>", self._pressed)

    def line_at(self, y: int) -> int:
        """The line with a picture at a height, or 0."""
        return next((line for line, top, height, _picture, _box in self.rows if top <= y < top + height), 0)

    def area(self, line: int) -> tuple[int, int, int, int]:
        """Left, top, width and height of the place of a line."""
        return next(((0, top, self.across, height) for number, top, height, _picture, _box in self.rows if number == line), (0, 0, 1, 1))

    def _point(self, line: int) -> None:
        if line != self.hot:
            self.hot = line
            self.configure(cursor="hand2" if line else "")
            self._on_hover(line)

    def _pressed(self, event: tk.Event) -> str:
        line = self.line_at(event.y)
        if line:
            self._on_click(line)
        else:
            self._on_empty()
        return "break"

    def show(self, rows: list[Row]) -> None:
        """Draw the pictures, unless they are there already."""
        if rows == self.rows:
            return
        self.rows = rows
        self.delete("all")
        self._pictures = [picture for _line, _top, _height, picture, _box in rows]
        for _line, top, height, picture, box in rows:
            if box:
                size = min(self.across, picture.width() + look.px(self, 4))
                back = paint.box(self, size, size, look.px(self, 4), box)
                self._pictures.append(back)
                self.create_image((self.across - size) // 2, top + (height - size) // 2, image=back, anchor="nw")
            self.create_image((self.across - picture.width()) // 2, top + (height - picture.height()) // 2, image=picture, anchor="nw")


def wave(widget: tk.Misc, height: int, colour: str) -> tk.PhotoImage:
    """A wavy line as high as ``height``."""
    thick = height * 0.36
    reach, step = (height - thick) / 2, max(2, round(height * 0.8))
    points = [(place * step, height / 2 + (reach if place % 2 else -reach)) for place in range(WAVE // step + 2)]
    return paint.strokes(widget, WAVE, height, [(points, thick, colour)])


def dots(widget: tk.Misc, height: int, fill: str, behind: str, colour: str) -> tk.PhotoImage:
    """The picture that stands for hidden lines: three dots on a rounded box."""
    root = widget._root()
    kept: dict[Any, tk.PhotoImage] = root.__dict__.setdefault("_tkraft_dots", {})
    key = (height, fill, behind, colour)
    if key not in kept:
        width = round(height * 1.7)
        box = paint.box(widget, width, height, look.px(widget, 4), fill)
        size = min(height, look.px(widget, 14))
        mark = icons.image(widget, "more", size, colour)
        made = tk.PhotoImage(master=root, width=width, height=height)
        made.put(behind, to=(0, 0, width, height))
        for picture, left, top in ((box, 0, 0), (mark, (width - size) // 2, (height - size) // 2)):
            root.tk.call(made, "copy", picture, "-to", left, top)
        kept[key] = made
    return kept[key]


class Overlays:
    """A set of labels over ``text`` that is reused: there are never more than can be seen at once. ``on_open(line)`` runs
    when the picture of a folded line is pressed."""

    def __init__(self, text: tk.Text, on_open: Callable[[int], None]) -> None:
        self.text, self._on_open = text, on_open
        self.pieces: list[Piece] = []
        self._labels: list[tk.Label] = []
        self._held = False  # the mouse button is down on one: Tk forgets the drag when that label goes away
        self._waiting: list[Piece] | None = None

    def show(self, pieces: list[Piece]) -> None:
        if self._held:
            self._waiting = pieces
            return
        if pieces == self.pieces:
            return
        self.pieces = pieces
        while len(self._labels) < len(pieces):
            self._labels.append(self._make(len(self._labels)))
        for label, (left, top, width, height, picture, back, opens) in zip(self._labels, pieces):
            label.configure(image=picture, background=back, cursor="hand2" if opens else "xterm")
            label.picture = picture  # type: ignore[attr-defined]  # Tk blanks an image nobody holds
            label.place(x=left, y=top, width=width, height=height, bordermode="outside")  # not counted from inside the padding
        for label in self._labels[len(pieces):]:
            label.place_forget()

    def _make(self, number: int) -> tk.Label:
        label = tk.Label(self.text, borderwidth=0, highlightthickness=0, padx=0, pady=0, anchor="nw", takefocus=0)
        for sequence in ("<ButtonPress>", "<ButtonRelease>", "<Motion>", "<MouseWheel>", "<Leave>"):
            label.bind(sequence, lambda event, number=number: self._pass_on(event, number))
        return label

    def _pass_on(self, event: tk.Event, number: int) -> str:
        """The text gets the event as if the label was not there."""
        kind, name = event.type, ""
        options: dict[str, Any] = {"x": event.x_root - self.text.winfo_rootx(), "y": event.y_root - self.text.winfo_rooty()}
        opens = self.pieces[number][-1] if number < len(self.pieces) else 0
        if kind == tk.EventType.ButtonPress and event.num == 1 and opens:
            self._on_open(opens)
            return "break"
        if kind == tk.EventType.ButtonPress:
            name, self._held = f"<ButtonPress-{event.num}>", event.num in (1, 2)
        elif kind == tk.EventType.ButtonRelease:
            name, self._held = f"<ButtonRelease-{event.num}>", False
        elif kind == tk.EventType.MouseWheel:
            name, options["delta"] = "<MouseWheel>", event.delta
        else:
            name = "<Leave>" if kind == tk.EventType.Leave else "<Motion>"
        if isinstance(event.state, int):
            options["state"] = event.state
        self.text.event_generate(name, time=event.time, **options)
        if self._waiting is not None and not self._held:
            waiting, self._waiting = self._waiting, None
            self.show(waiting)
        return "break"


__all__ = ["Overlays", "Strip", "dots", "wave"]
