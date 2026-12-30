"""SignaturePad: a box to sign in with the mouse or a pen. Standard library only.

    pad = SignaturePad(form)
    pad.on_change = lambda strokes: save_button.configure(state="normal" if strokes else "disabled")
    Path("signature.svg").write_text(pad.to_svg(), encoding="utf-8")
    Path("signature.png").write_bytes(pad.to_png(scale=3))

``value`` (the same as ``strokes``) is a list of strokes, each a list of ``(x, y)`` points in design pixels from the
top left corner, so it can be stored as JSON and given back. ``undo`` takes away the last stroke and ``clear`` all of
them. The export holds the strokes only, black on a clear ground whatever the theme.

A pen or a finger counts as the mouse; Tk reports no pressure, so the line has one width. Without a pointer: the arrow
keys move a cross (with Shift in small steps), Space puts the pen down and lifts it, Backspace or Ctrl+Z undoes and
Delete clears.
"""

from __future__ import annotations

import math
import re
import tkinter as tk
from collections.abc import Iterable, Sequence
from typing import Any
from xml.sax.saxutils import quoteattr

from . import ctl as ctl
from . import look as look
from . import paint as paint

WIDE, HIGH = 360, 140  # design pixels
PEN = 2.5  # the width of the line
MAX_STROKES, MAX_POINTS = 2000, 20_000  # far more than a signature, and still quick to draw
FARTHEST = 10_000.0
MAX_PIXELS = 16_000_000  # of an exported picture

Stroke = list[tuple[float, float]]


def checked_strokes(strokes: Any) -> list[Stroke]:
    """A copy of ``strokes`` as lists of points, or ValueError. Empty strokes are dropped."""
    if strokes is None:
        return []
    if not isinstance(strokes, (list, tuple)) or len(strokes) > MAX_STROKES:
        raise ValueError(f"strokes must be a list of at most {MAX_STROKES} strokes, not {type(strokes).__name__}")
    found: list[Stroke] = []
    total = 0
    for stroke in strokes:
        if not isinstance(stroke, (list, tuple)):
            raise ValueError(f"strokes must hold lists of points, not {stroke!r:.60}")
        total += len(stroke)
        if total > MAX_POINTS:
            raise ValueError(f"strokes must have at most {MAX_POINTS} points")
        points: Stroke = []
        for point in stroke:
            if not (isinstance(point, (list, tuple)) and len(point) == 2
                    and all(isinstance(part, (int, float)) and not isinstance(part, bool) and -FARTHEST <= part <= FARTHEST for part in point)):
                raise ValueError(f"strokes must hold points of two numbers, not {point!r:.60}")
            points.append((float(point[0]), float(point[1])))
        if points:
            found.append(points)
    return found


class SignaturePad(ctl.Control):
    """A box to sign in; ``value`` is the list of strokes."""

    default_size = (WIDE, HIGH)

    def __init__(self, master: tk.Misc, value: Iterable[Sequence[tuple[float, float]]] | None = None, placeholder: str = "Sign here",
                 state: str = "normal", **options: Any) -> None:
        self.placeholder = placeholder
        self._lines: list[Stroke] = []
        self._current: Stroke | None = None  # the stroke being drawn
        self._by_keys = False  # it is drawn with the keys
        self._cross: tuple[float, float] | None = None
        self._shown: tuple[Any, ...] = ()
        self._picture: tk.PhotoImage | None = None
        options.setdefault("cursor", "crosshair")
        super().__init__(master, state=state, **options)
        self.listen("<ButtonPress-1>", self._pressed)
        self.listen("<B1-Motion>", self._dragged)
        self.listen("<ButtonRelease-1>", self._released)
        self.listen("<Key>", self._key)
        self.listen("<<Undo>>", lambda _event: self.undo() or "break")
        self.listen("<FocusOut>", lambda _event: self._finish() if self._by_keys else None)
        self.value = value

    # -- the strokes ---------------------------------------------------------------------------------
    @property
    def value(self) -> list[Stroke]:
        return [list(stroke) for stroke in self._lines]

    @value.setter
    def value(self, strokes: Any) -> None:
        clean = checked_strokes(strokes)
        self._current, self._by_keys = None, False
        self.invalidate()
        if clean != self._lines:
            self._lines = clean
            self._changed()

    @property
    def strokes(self) -> list[Stroke]:
        """The same as ``value``."""
        return self.value

    @strokes.setter
    def strokes(self, strokes: Any) -> None:
        self.value = strokes

    @property
    def is_empty(self) -> bool:
        """Whether nothing is signed."""
        return not self._lines

    def undo(self) -> None:
        """Take away the last stroke."""
        if not self.enabled:
            return
        if self._current is not None:
            self._current, self._by_keys = None, False
            self.invalidate()
        elif self._lines:
            self._lines.pop()
            self.invalidate()
            self._changed()

    def clear(self) -> None:
        """Take away every stroke."""
        if self.enabled:
            self.value = []

    def _room(self) -> bool:
        return len(self._lines) < MAX_STROKES and sum(map(len, self._lines)) + len(self._current or ()) < MAX_POINTS

    def _finish(self) -> None:
        stroke, self._current, self._by_keys = self._current, None, False
        if stroke:
            self._lines.append(stroke)
            self.invalidate()
            self._changed()

    # -- the pointer ---------------------------------------------------------------------------------
    def _scale(self) -> float:
        return 1.0 if self.design_size else look.px(self, 1000) / 1000

    def _size(self) -> tuple[int, int]:
        width = self.winfo_width() if self.winfo_width() > 3 else int(self.cget("width"))
        height = self.winfo_height() if self.winfo_height() > 3 else int(self.cget("height"))
        return width, height

    def _point(self, x: float, y: float) -> tuple[float, float]:
        width, height = self._size()
        scale = self._scale()
        return round(max(0.0, min(width - 1, x)) / scale, 1), round(max(0.0, min(height - 1, y)) / scale, 1)

    def _pressed(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        self._finish()
        self._cross = None
        if self._room():
            self._current = [self._point(event.x, event.y)]
            self.delete("hint")
            self.invalidate()

    def _dragged(self, event: tk.Event) -> None:
        if self.enabled and self._current is not None and not self._by_keys:
            self._extend(self._point(event.x, event.y))

    def _extend(self, point: tuple[float, float]) -> None:
        stroke = self._current
        assert stroke is not None
        if math.dist(stroke[-1], point) < 1 or not self._room():
            return
        stroke.append(point)
        scale = self._scale()  # a plain line while the pen moves; the smooth picture comes when it lifts
        self.create_line(*(part * scale for part in (*stroke[-2], *point)), width=PEN * scale, capstyle="round",
                         fill=self.ink(look.colours(self, self._override)), tags="live")

    def _released(self, _event: tk.Event) -> None:
        if not self._by_keys:
            self._finish()

    # -- the keys ------------------------------------------------------------------------------------
    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        key = event.keysym
        if key == "BackSpace":
            self.undo()
        elif key == "Delete":
            self.clear()
        elif key == "space":
            if self._current is not None:
                self._finish()
            elif self._room():
                if self._cross is None:
                    self._cross = self._middle()
                self._current, self._by_keys = [self._cross], True
                self.invalidate()
        elif key == "Escape" and self._current is not None:
            self.undo()
        elif key in ("Left", "Right", "Up", "Down"):
            step = 1 if event.state & 0x1 else 6
            x, y = self._cross or self._middle()
            scale = self._scale()
            x += {"Left": -step, "Right": step}.get(key, 0)
            y += {"Up": -step, "Down": step}.get(key, 0)
            self._cross = self._point(x * scale, y * scale)
            if self._current is not None and self._by_keys and self._room():
                self._current.append(self._cross)
            self.invalidate()
        else:
            return None
        return "break"

    def _middle(self) -> tuple[float, float]:
        width, height = self._size()
        return self._point(width / 2, height / 2)

    # -- export --------------------------------------------------------------------------------------
    def _design_size(self) -> tuple[int, int]:
        width, height = self._size()
        return max(1, round(width / self._scale())), max(1, round(height / self._scale()))

    def to_svg(self, colour: str = "#000000") -> str:
        """The strokes as an SVG drawing of the size of the pad, with a clear ground."""
        if not isinstance(colour, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}|[a-zA-Z]{1,30}", colour):
            raise ValueError(f"colour must be a name or #rrggbb, not {colour!r}")
        width, height = self._design_size()
        ink = quoteattr(colour)
        lines = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">']
        for stroke in self._lines:
            (x, y), rest = stroke[0], stroke[1:]
            if not rest:
                lines.append(f'<circle cx="{x:g}" cy="{y:g}" r="{PEN / 2:g}" fill={ink}/>')
                continue
            path = f"M{x:g} {y:g}" + "".join(f"L{a:g} {b:g}" for a, b in rest)
            lines.append(f'<path d="{path}" fill="none" stroke={ink} stroke-width="{PEN:g}" stroke-linecap="round" stroke-linejoin="round"/>')
        return "\n".join([*lines, "</svg>"]) + "\n"

    def _png(self, width: int, height: int, scale: float, colour: str, strokes: list[Stroke]) -> bytes:
        return paint.strokes_png(self, width, height, [([(x * scale, y * scale) for x, y in stroke], PEN * scale, colour) for stroke in strokes])

    def to_png(self, scale: float = 1, colour: str = "#000000") -> bytes:
        """The strokes as a PNG with a clear ground, ``scale`` pixels to each design pixel of the pad."""
        if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not 0.25 <= scale <= 10:
            raise ValueError(f"scale must be a number from 0.25 to 10, not {scale!r}")
        width, height = (max(1, round(part * scale)) for part in self._design_size())
        if width * height > MAX_PIXELS:
            raise ValueError(f"scale {scale!r} would make a picture of {width} by {height} pixels, too large")
        try:
            return self._png(width, height, scale, colour, self._lines)
        except tk.TclError:
            raise ValueError(f"colour must be a colour that Tk knows, not {colour!r}") from None

    # -- drawing -------------------------------------------------------------------------------------
    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        edge, thick = look.field_edge(self, palette, self._focused and self.enabled)
        if self.classic and not (self._focused and self.enabled):
            edge = ""
        self.round_rect(0, 0, width, height, self.px(8), fill=palette["surface" if self.enabled else "surface_alt"], outline=edge,
                        width=thick, relief="sunken", tags="box")
        margin, base = self.px(16), round(height * 0.75)
        self.create_line(margin, base, width - margin, base, fill=palette["border"], width=self.px(1), tags="base")
        ink = self.ink(palette)
        if not self._lines and self._current is None:
            self.create_text(width / 2, base - self.px(14), text=self.placeholder, font=self.font(), tags="hint",
                             fill=palette["text_muted" if self.enabled else "text_disabled"])
        scale = self._scale()
        strokes = self._lines + ([self._current] if self._current is not None else [])
        if strokes:
            state = (width, height, scale, ink, tuple(map(tuple, strokes)))
            if state != self._shown or self._picture is None:  # a change of focus does not draw the strokes again
                self._shown = state
                self._picture = tk.PhotoImage(master=self, data=self._png(width, height, scale, ink, strokes), format="png")
            self.stamp(self._picture, 0, 0, tags="ink")
        else:
            self._picture = None
        if self._cross is not None and self._focused and self.enabled:
            x, y, arm = self._cross[0] * scale, self._cross[1] * scale, self.px(7)
            colour = look.style_colour(self, "focus", palette["accent"])
            self.create_line(x - arm, y, x + arm, y, fill=colour, width=self.px(1), tags="cross")
            self.create_line(x, y - arm, x, y + arm, fill=colour, width=self.px(1), tags="cross")


__all__ = ["SignaturePad", "checked_strokes"]
