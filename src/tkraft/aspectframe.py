"""AspectFrame: a frame whose content keeps a fixed ratio of width to height. Standard library only.

    screen = AspectFrame(parent, ratio=16 / 9)
    screen.pack(fill="both", expand=True)
    ttk.Label(screen.body, text="Preview").pack(expand=True)     # build inside ``body``

``body`` is as large as the frame allows at that ratio and stands where ``anchor`` says (``center``, or a side or
corner such as ``n`` or ``se``). The frame asks for its own size (``width`` and ``height`` in screen pixels, else 320
design pixels wide at the ratio) and never for the size of what is in ``body``, so changing the size of one cannot
change the other in a loop.
"""

from __future__ import annotations

import math
import tkinter as tk
from typing import Any

from . import ctl as ctl
from . import look as look
from . import overlay as overlay

ANCHORS = {"nw": (0.0, 0.0), "n": (0.5, 0.0), "ne": (1.0, 0.0), "w": (0.0, 0.5), "center": (0.5, 0.5), "e": (1.0, 0.5),
           "sw": (0.0, 1.0), "s": (0.5, 1.0), "se": (1.0, 1.0)}
MOST = 1000.0  # a ratio from 1 to 1000 either way round
WIDTH = 320


def _check_ratio(ratio: Any) -> float:
    value = ctl.number(ratio, "ratio")
    if not 1 / MOST <= value <= MOST:
        raise ValueError(f"ratio must be from 1/{MOST:g} to {MOST:g}, not {ratio!r}")
    return value


def _check_anchor(anchor: Any) -> str:
    if anchor not in ANCHORS:
        raise ValueError(f"anchor must be one of {', '.join(ANCHORS)}, not {anchor!r}")
    return str(anchor)


def fit(width: int, height: int, ratio: float, anchor: str = "center") -> tuple[int, int, int, int]:
    """Left, top, width and height of the largest box of ``ratio`` in a space of ``width`` by ``height``."""
    width, height = max(1, width), max(1, height)
    if width / height >= ratio:  # too wide: the height decides
        inner_height = height
        inner_width = max(1, min(width, math.floor(height * ratio + 0.5)))
    else:
        inner_width = width
        inner_height = max(1, min(height, math.floor(width / ratio + 0.5)))
    across, down = ANCHORS[anchor]
    return int((width - inner_width) * across), int((height - inner_height) * down), inner_width, inner_height


class AspectFrame(tk.Frame):
    """A frame whose ``body`` keeps a ratio of width to height. See the module text."""

    def __init__(self, master: tk.Misc, ratio: float = 16 / 9, anchor: str = "center", **options: Any) -> None:
        self._ratio, self._anchor = _check_ratio(ratio), _check_anchor(anchor)
        options.setdefault("width", look.px(master, WIDTH))
        options.setdefault("height", max(1, round(master.winfo_pixels(options["width"]) / self._ratio)))
        super().__init__(master, **options)
        self.pack_propagate(False)  # the frame keeps the size it asked for, whatever is put in it
        self.grid_propagate(False)
        self.body = tk.Frame(self, borderwidth=0, highlightthickness=0)
        self._box = (0, 0, 1, 1)
        self.bind("<Configure>", lambda _event: self._arrange(), add="+")
        self._ground = overlay.Ground(self, [self.body], "background" in options or "bg" in options)
        look.follow(self, self._ground.paint)
        self._ground.paint()
        self._arrange()

    @property
    def ratio(self) -> float:
        """Width divided by height."""
        return self._ratio

    @ratio.setter
    def ratio(self, ratio: float) -> None:
        self._ratio = _check_ratio(ratio)
        self._arrange()

    @property
    def anchor(self) -> str:
        """Where the body stands in the room that is left over."""
        return self._anchor

    @anchor.setter
    def anchor(self, anchor: str) -> None:
        self._anchor = _check_anchor(anchor)
        self._arrange()

    @property
    def box(self) -> tuple[int, int, int, int]:
        """Left, top, width and height of the body, in screen pixels."""
        return self._box

    def _arrange(self) -> None:
        width, height = self.winfo_width(), self.winfo_height()
        if width <= 1:  # not shown yet
            width, height = int(self.cget("width")), int(self.cget("height"))
        inset = int(str(self.cget("borderwidth"))) + int(str(self.cget("highlightthickness")))  # ``place`` starts inside them
        across, down = (inset + self.winfo_pixels(self.cget(name)) for name in ("padx", "pady"))
        self._box = fit(width - 2 * across, height - 2 * down, self._ratio, self._anchor)
        left, top, inner_width, inner_height = self._box
        self.body.place(x=left, y=top, width=inner_width, height=inner_height)


__all__ = ["AspectFrame", "ANCHORS"]
