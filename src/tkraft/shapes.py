"""Shape and Separator: plain drawing controls on a Canvas. Standard library only.

    Shape(parent, shape="rounded", fill="#e8f0fe", outline="#1a73e8", outline_width=2, radius=12)
    Shape(parent, shape="line", arrow="last", outline_width=3)         # corner to corner, arrowhead at the end
    Separator(parent, orient="horizontal")                              # a thin rule: stretch it with fill="x"

``shape`` is rectangle, ellipse, rounded or line. Leave ``fill`` or ``outline`` empty for none; the
word ``text`` or ``border`` (any ``look`` token) takes that colour from the theme, so the shape
changes with light and dark. The drawing is redone when the control is resized and when the theme
changes.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any

from . import look as look

SHAPES = ("rectangle", "ellipse", "rounded", "line")
ARROWS = ("", "none", "first", "last", "both")
ORIENTS = ("horizontal", "vertical")


def _colour(widget: tk.Misc, value: str) -> str:
    """``value`` as a Tk colour: a theme token (text, border, accent, ...) or any colour Tk knows."""
    if not value:
        return ""
    palette = look.colours(widget)
    return palette.get(value, value)


def _backdrop(widget: tk.Misc) -> str:
    """The colour behind the control: its parent's background, else the theme's window colour."""
    try:
        return str(widget.master.cget("background"))  # type: ignore[union-attr]
    except (tk.TclError, AttributeError):
        return look.colours(widget)["window"]


def rounded_points(left: float, top: float, right: float, bottom: float, radius: float) -> list[float]:
    """Corner points for a smoothed polygon that draws a rounded rectangle."""
    radius = max(0.0, min(radius, (right - left) / 2, (bottom - top) / 2))
    return [
        left + radius, top, right - radius, top, right, top, right, top + radius,
        right, bottom - radius, right, bottom, right - radius, bottom, left + radius, bottom,
        left, bottom, left, bottom - radius, left, top + radius, left, top,
    ]


class Shape(tk.Canvas):
    def __init__(self, master: tk.Misc, shape: str = "rectangle", fill: str = "", outline: str = "border",
                 outline_width: int = 1, radius: int = 10, arrow: str = "", **options: Any) -> None:
        if shape not in SHAPES:
            raise ValueError(f"unknown shape {shape!r}: choose {', '.join(SHAPES)}")
        if arrow not in ARROWS:
            raise ValueError(f"unknown arrow {arrow!r}: choose none, first, last or both")
        if outline_width < 0 or radius < 0:
            raise ValueError("outline_width and radius cannot be negative")
        options.setdefault("highlightthickness", 0)
        options.setdefault("borderwidth", 0)
        super().__init__(master, **options)
        self.shape, self.fill, self.outline = shape, fill, outline
        self.outline_width, self.radius, self.arrow = outline_width, radius, arrow
        self.bind("<Configure>", lambda _event: self.redraw(), add="+")
        look.follow(self, self.redraw)

    def configure(self, cnf: Any = None, **options: Any) -> Any:  # type: ignore[override]
        """Canvas options as usual; ``fill`` and ``outline`` set the drawing's colours (a theme binding uses them)."""
        if isinstance(cnf, dict):  # shape["fill"] = ... arrives as a dictionary
            cnf, options = None, {**cnf, **options}
        mine = {name: options.pop(name) for name in ("fill", "outline") if name in options}
        result = super().configure(cnf, **options) if (cnf is not None or options) else super().configure()
        if mine:
            self.configure_shape(**mine)
        return result

    config = configure  # type: ignore[assignment]

    def configure_shape(self, **changes: Any) -> None:
        """Change shape, fill, outline, outline_width, radius or arrow and draw again."""
        for name, value in changes.items():
            if name not in {"shape", "fill", "outline", "outline_width", "radius", "arrow"}:
                raise ValueError(f"cannot change {name!r}")
            setattr(self, name, value)
        self.redraw()

    def redraw(self) -> None:
        self.delete("shape")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 2 or height < 2:
            return
        self.configure(background=_backdrop(self))
        half = self.outline_width / 2
        left, top, right, bottom = half, half, width - half - 1, height - half - 1
        fill, outline = _colour(self, self.fill), _colour(self, self.outline)
        style: dict[str, Any] = {"fill": fill, "outline": outline if self.outline_width else "", "width": self.outline_width, "tags": "shape"}
        if self.shape == "rectangle":
            self.create_rectangle(left, top, right, bottom, **style)
        elif self.shape == "ellipse":
            self.create_oval(left, top, right, bottom, **style)
        elif self.shape == "rounded":
            self.create_polygon(rounded_points(left, top, right, bottom, self.radius), smooth=True, splinesteps=12, **style)
        else:
            arrows = {"first": "first", "last": "last", "both": "both"}.get(self.arrow, "none")
            margin = max(half, 4 * self.outline_width if arrows != "none" else half)
            self.create_line(margin, margin, width - margin - 1, height - margin - 1, fill=outline or fill, width=max(1, self.outline_width),
                             arrow=arrows, capstyle="round", tags="shape")


class Separator(tk.Canvas):
    def __init__(self, master: tk.Misc, orient: str = "horizontal", thickness: int = 1, colour: str = "border", **options: Any) -> None:
        if orient not in ORIENTS:
            raise ValueError(f"unknown orient {orient!r}: choose horizontal or vertical")
        if thickness < 1:
            raise ValueError("thickness must be at least 1")
        options.setdefault("highlightthickness", 0)
        options.setdefault("borderwidth", 0)
        # A Canvas asks for 10 by 7 cm; a rule only asks for its thickness and is stretched by its layout.
        thick = look.px(master, thickness)
        options.setdefault("width", 1 if orient == "horizontal" else thick)
        options.setdefault("height", thick if orient == "horizontal" else 1)
        super().__init__(master, **options)
        self.orient, self.thickness, self.colour = orient, thickness, colour
        self.bind("<Configure>", lambda _event: self.redraw(), add="+")
        look.follow(self, self.redraw)

    def configure(self, cnf: Any = None, **options: Any) -> Any:  # type: ignore[override]
        """Canvas options as usual; ``colour`` sets the rule's colour."""
        if isinstance(cnf, dict):
            cnf, options = None, {**cnf, **options}
        mine = options.pop("colour", None)
        result = super().configure(cnf, **options) if (cnf is not None or options) else super().configure()
        if mine is not None:
            self.colour = mine
            self.redraw()
        return result

    config = configure  # type: ignore[assignment]

    def redraw(self) -> None:
        self.delete("rule")
        width, height = self.winfo_width(), self.winfo_height()
        self.configure(background=_backdrop(self))
        colour = _colour(self, self.colour)
        thick = look.px(self, self.thickness)
        if self.orient == "horizontal":
            middle = height // 2
            self.create_rectangle(0, middle - thick // 2, width, middle - thick // 2 + thick - 1, fill=colour, outline=colour, tags="rule")
        else:
            middle = width // 2
            self.create_rectangle(middle - thick // 2, 0, middle - thick // 2 + thick - 1, height, fill=colour, outline=colour, tags="rule")
