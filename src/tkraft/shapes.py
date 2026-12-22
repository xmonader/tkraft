"""Shape and Separator: plain drawing controls on a Canvas. Standard library only.

    Shape(parent, shape="rounded", fill="#e8f0fe", outline="#1a73e8", outline_width=2, radius=12)
    Shape(parent, shape="line", arrow="last", outline_width=3)         # corner to corner, arrowhead at the end
    Separator(parent, orient="horizontal")                              # a thin rule: stretch it with fill="x"

``shape`` is rectangle, ellipse, rounded or line. Leave ``fill`` or ``outline`` empty for none; the
word ``text`` or ``border`` (any ``look`` token) takes that colour from the theme, so the shape
changes with light and dark. Curves and slanted lines have smooth edges. The drawing is redone when the control is resized and when the theme
changes.
"""

from __future__ import annotations

import math
import tkinter as tk
from typing import Any

from . import look as look
from . import paint as paint

SHAPES = ("rectangle", "ellipse", "rounded", "line")
ARROWS = ("", "none", "first", "last", "both")
ORIENTS = ("horizontal", "vertical")


def _colour(widget: tk.Misc, value: str) -> str:
    """``value`` as a Tk colour: a theme token (text, border, accent, ...) or any colour Tk knows."""
    if not value:
        return ""
    palette = look.colours(widget)
    return palette.get(value, value)


def ellipse_png(width: int, height: int, fill: paint.RGB | None, border: paint.RGB | None, thickness: float) -> bytes:
    """An ellipse that fills the picture, with its outline inside it."""
    half_w, half_h = width / 2, height / 2
    band = thickness if border is not None else 0.0
    base = fill or border or (0, 0, 0)

    def edge(x: float, y: float) -> float:
        """About how far a point is outside the ellipse; exact enough near its edge."""
        near, slope = math.hypot(x / half_w, y / half_h), math.hypot(x / half_w ** 2, y / half_h ** 2)
        return near * (near - 1) / slope if slope else -min(half_w, half_h)

    def at(x: float, y: float) -> bytes:
        far = edge(x, y)
        outer, inner = max(0.0, min(1.0, 0.5 - far)), max(0.0, min(1.0, 0.5 - far - band))
        if fill is None:
            alpha, colour = outer - inner, base
        else:
            mix = inner / outer if outer else 0.0
            alpha, colour = outer, tuple(round(a + (b - a) * mix) for a, b in zip(border or fill, fill))
        return bytes((*colour, round(alpha * 255))) if alpha > 0.002 else paint.CLEAR

    rows = []
    for row in range(math.ceil(height / 2)):
        y = row + 0.5 - half_h
        left, column = [], 0
        while column < width // 2 and edge(column + 0.5 - half_w, y) > -band - 1:
            left.append(at(column + 0.5 - half_w, y))
            column += 1
        rows.append(b"".join(left) + at(0.0 if column < width // 2 else 0.5, y) * (width - 2 * column) + b"".join(reversed(left)))
    return paint.png(width, height, rows + rows[:height // 2][::-1])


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
        self._image: tk.PhotoImage | None = None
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
        self.configure(background=look.behind(self))
        fill, outline = _colour(self, self.fill), _colour(self, self.outline) if self.outline_width else ""
        self._image = None
        if self.shape == "rectangle":
            half = self.outline_width / 2
            self.create_rectangle(half, half, width - half - 1, height - half - 1, fill=fill, outline=outline, width=self.outline_width, tags="shape")
        elif self.shape == "ellipse":
            inside, edge = paint.rgb(self, fill) if fill else None, paint.rgb(self, outline) if outline else None
            self._image = tk.PhotoImage(master=self, data=ellipse_png(width, height, inside, edge, self.outline_width), format="png")
        elif self.shape == "rounded":
            self._image = paint.box(self, width, height, min(self.radius, width / 2, height / 2), fill, outline, self.outline_width)
        elif outline or fill:
            data = paint.strokes_png(self, width, height, self._line(width, height, outline or fill))
            self._image = tk.PhotoImage(master=self, data=data, format="png")
        if self._image is not None:
            self.create_image(0, 0, image=self._image, anchor="nw", tags="shape")

    def _line(self, width: int, height: int, colour: str) -> list[paint.Stroke]:
        """The line from corner to corner, and two short strokes for each arrowhead."""
        thick = max(1, self.outline_width)
        inset = thick / 2 + 0.5
        first, last = (inset, inset), (width - inset, height - inset)
        lines: list[paint.Stroke] = [([first, last], thick, colour)]
        way, head = math.atan2(last[1] - first[1], last[0] - first[0]), min(4 + 3 * thick, math.dist(first, last) / 2)
        for tip, turn, names in ((first, 0.0, ("first", "both")), (last, math.pi, ("last", "both"))):
            if self.arrow in names:
                sides = [(tip[0] + head * math.cos(way + turn + bend), tip[1] + head * math.sin(way + turn + bend)) for bend in (-0.5, 0.5)]
                # The strokes may not leave the picture: a flat line has its arrowhead across a low box.
                sides = [(min(max(x, inset), width - inset), min(max(y, inset), height - inset)) for x, y in sides]
                lines.append(([sides[0], tip, sides[1]], thick, colour))
        return lines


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
        self.configure(background=look.behind(self))
        colour = _colour(self, self.colour)
        thick = look.px(self, self.thickness)
        if self.orient == "horizontal":
            middle = height // 2
            self.create_rectangle(0, middle - thick // 2, width, middle - thick // 2 + thick - 1, fill=colour, outline=colour, tags="rule")
        else:
            middle = width // 2
            self.create_rectangle(middle - thick // 2, 0, middle - thick // 2 + thick - 1, height, fill=colour, outline=colour, tags="rule")
