"""Split panes, collapsible panels and accordions (standard library only).

``Panes`` is a ``tk.PanedWindow`` whose panes have an initial size, a minimum size and a weight.
Add each pane with ``add_pane``; the sizes are applied once the window has a real size, and a
resize shares the change between the panes by weight (all of it to the last pane when no pane has
a weight). Dragging a splitter keeps every pane above its minimum. A splitter is a thin line with room around
it to grab, and it takes the accent colour under the pointer.

``Collapsible`` is a panel with a clickable header and a ``body`` frame for the children.
Collapsing shrinks the panel to its header, so the siblings of a row, column or grid layout move
up; in a ``place`` layout only the panel itself changes height. An ``Accordion`` holds
collapsibles and, when ``exclusive``, keeps one of them open at a time; its headers are flat rows with a line
between them, where a panel on its own has a filled header.
"""

from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import look as look
from . import overlay as overlay
from . import paint as paint

ORIENTS = ("horizontal", "vertical")
TURN_STEPS, TURN_MS = 5, 16  # the chevron of a header turns in so many steps


def distribute(sizes: list[int], minimums: list[int], weights: list[float], available: int) -> list[int]:
    """Pane sizes that add up to ``available``: the difference goes to the panes by weight.

    Growing: panes with a weight share the extra room by weight, the last pane takes it all when
    none has one. Shrinking: panes with a weight and room above their minimum give it up by weight,
    then the others in proportion to their room. No pane goes below its minimum unless the room
    is too small for all of them.
    """
    result = [max(size, low) for size, low in zip(sizes, minimums)]
    difference = available - sum(result)
    weighted = [index for index, weight in enumerate(weights) if weight > 0]
    if difference > 0:
        targets = weighted or [len(result) - 1]
        total = sum(weights[index] for index in targets) if weighted else 1.0
        given = 0
        for index in targets[:-1]:
            share = int(difference * (weights[index] if weighted else 1.0) / total)
            result[index] += share
            given += share
        result[targets[-1]] += difference - given
    elif difference < 0:
        need = -difference
        for group in (weighted, list(range(len(result) - 1, -1, -1))):
            room = {index: result[index] - minimums[index] for index in group if result[index] > minimums[index]}
            if not room or need <= 0:
                continue
            by_weight = group is weighted
            total = sum(weights[index] for index in room) if by_weight else float(sum(room.values()))
            taken = 0
            for index in room:
                share = int(need * (weights[index] if by_weight else room[index]) / total)
                share = min(share, room[index])
                result[index] -= share
                taken += share
            need -= taken
            for index in room:  # rounding left a few pixels over
                if need <= 0:
                    break
                step = min(need, result[index] - minimums[index])
                result[index] -= step
                need -= step
    return result


class Panes(tk.PanedWindow):
    """A split container: draggable splitters, minimum sizes, weights and initial sizes."""

    def __init__(
        self, master: tk.Misc, orient: str = "horizontal", sashwidth: int = 9, theme: Any = None, **options: Any
    ) -> None:
        if orient not in ORIENTS:
            raise ValueError(f"orient must be one of {', '.join(ORIENTS)}, not {orient!r}")
        options.setdefault("sashrelief", "flat")
        options.setdefault("borderwidth", 0)
        options.setdefault("opaqueresize", True)
        super().__init__(master, orient=orient, sashwidth=sashwidth, **options)
        self.horizontal = orient == "horizontal"
        self._own_background = "background" in options or "bg" in options
        self._lines: list[tk.Frame] = []  # one in the middle of every splitter
        self._lit = -1
        self._theme = theme
        if theme is not None and look.theme_of(self) is not theme:  # one that is not attached does not reach look.follow
            theme.on_change(lambda _appearance: self._restyle() if self.winfo_exists() else None)
        self._rows: list[dict[str, Any]] = []
        self._settled = False
        self._busy = False
        self._queued = False
        self.bind("<Configure>", self._resized, add="+")
        self.bind("<ButtonRelease-1>", self._released, add="+")
        self.bind("<Motion>", lambda event: self._light(self._sash_at(event.x, event.y)), add="+")
        self.bind("<Leave>", lambda _event: self._light(-1), add="+")
        look.follow(self, self._restyle)
        self._restyle()

    # -- the splitters ---------------------------------------------------------------------

    def _restyle(self) -> None:
        colour = look.behind(self)
        if not self._own_background and str(self.cget("background")) != colour:
            self.configure(background=colour)  # makes Tk place the splitters anew: only when it is needed
        self._paint_lines()

    def _paint_lines(self) -> None:
        palette = self._theme.palette() if self._theme is not None else look.colours(self)
        for index, line in enumerate(self._lines):
            lit = "text_muted" if paint.shape_of(self).classic else "accent"  # a splitter of the old desktops is plain grey
            line.configure(background=palette[lit if index == self._lit else "border"])

    def _sash_at(self, x: int, y: int) -> int:
        found = self.identify(x, y)
        return int(found[0]) if found and str(found[1]) == "sash" else -1  # type: ignore[index]

    def _light(self, index: int) -> None:
        if index != self._lit:
            self._lit = index
            self._place_lines()
            self._paint_lines()

    def _place_lines(self) -> None:
        """Put a line in the middle of every splitter."""
        while len(self._lines) > max(0, len(self._rows) - 1):
            self._lines.pop().destroy()
        while len(self._lines) < len(self._rows) - 1:
            line = tk.Frame(self, borderwidth=0, cursor="sb_h_double_arrow" if self.horizontal else "sb_v_double_arrow")
            for sequence in ("<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>"):  # a click on the line is one on the splitter
                line.bind(sequence, lambda event, sequence=sequence: self._forward(event, sequence))
            line.bind("<Enter>", lambda _event, line=line: self._light(self._lines.index(line)))
            self._lines.append(line)
            self._paint_lines()
        room, pad = int(self.cget("sashwidth")), int(self.cget("sashpad"))
        for index, line in enumerate(self._lines):
            thick = look.px(self, 3 if index == self._lit else 1)
            thick += (room - thick) % 2 if room > thick else 0  # an even rest puts it in the middle
            try:
                position = self.sash_coord(index)[0 if self.horizontal else 1] + pad + (room - thick) // 2
            except tk.TclError:
                continue  # Tk has not laid the panes out yet
            if self.horizontal:
                line.place(x=position, y=0, width=thick, relheight=1)
            else:
                line.place(x=0, y=position, height=thick, relwidth=1)
            line.lift()

    def _forward(self, event: tk.Event, sequence: str) -> None:
        self.event_generate(sequence, x=event.x_root - self.winfo_rootx(), y=event.y_root - self.winfo_rooty())

    def add_pane(self, pane: tk.Widget, size: int = 0, minsize: int = 0, weight: float = 0) -> None:
        if size < 0 or minsize < 0 or weight < 0:
            raise ValueError("a pane's size, minimum size and weight cannot be negative")
        if self._settled:  # already on show: the panes there keep their proportions and make room
            size = max(size or pane.winfo_reqwidth() if self.horizontal else size or pane.winfo_reqheight(), minsize)
            gap = int(self.cget("sashwidth")) + 2 * int(self.cget("sashpad"))
            room = max(0, self._extent() - self._gaps() - gap - size)
            shared = distribute(
                self.sizes(), [row["minsize"] for row in self._rows], [row["weight"] for row in self._rows], room,
            ) if self._rows else []
            for row, now in zip(self._rows, shared):
                row["size"] = now
        self.add(pane, minsize=minsize, stretch="always")
        self._rows.append({"pane": pane, "size": size, "minsize": minsize, "weight": float(weight)})
        pane.bind("<Destroy>", lambda event: self._forget(pane) if event.widget is pane else None, add="+")
        pane.bind("<Configure>", lambda event: self._place_lines() if event.widget is pane else None, add="+")
        self._settled = False
        self._arrange_later()

    def _forget(self, pane: tk.Widget) -> None:
        self._rows = [row for row in self._rows if row["pane"] is not pane]
        look.later(self, self._place_lines)

    # -- sizes -----------------------------------------------------------------------------

    def _extent(self) -> int:
        return self.winfo_width() if self.horizontal else self.winfo_height()

    def _gaps(self) -> int:
        return (int(self.cget("sashwidth")) + 2 * int(self.cget("sashpad"))) * max(0, len(self._rows) - 1)

    def sizes(self) -> list[int]:
        """The panes' sizes now, along the splitting direction."""
        return [row["pane"].winfo_width() if self.horizontal else row["pane"].winfo_height() for row in self._rows]

    def set_sizes(self, sizes: list[int]) -> None:
        """Place the splitters so the panes have these sizes."""
        if len(sizes) != len(self._rows):
            raise ValueError(f"{len(self._rows)} panes need {len(self._rows)} sizes, not {len(sizes)}")
        position = 0
        step = int(self.cget("sashwidth")) + 2 * int(self.cget("sashpad"))
        for index, size in enumerate(sizes[:-1]):
            position += size
            self.sash_place(index, *((position, 0) if self.horizontal else (0, position)))
            position += step

    def _wanted(self) -> list[int]:
        return [row["size"] for row in self._rows]

    def _apply(self, current: list[int]) -> None:
        available = self._extent() - self._gaps()
        if available <= 0 or len(self._rows) < 2:
            return
        sizes = distribute(
            current,
            [row["minsize"] for row in self._rows],
            [row["weight"] for row in self._rows],
            available,
        )
        if sizes != self.sizes():
            self._busy = True
            try:
                self.set_sizes(sizes)
            finally:
                self._busy = False

    def _resized(self, _event: tk.Event) -> None:
        self._arrange_later()

    def _arrange_later(self) -> None:
        if self._busy or self._extent() <= 1 or len(self._rows) < 2 or self._queued:
            return
        self._queued = True
        look.later(self, self._arrange)  # Tk lays the panes out at idle: the splitters exist only then

    def _arrange(self) -> None:
        self._queued = False
        if not self.winfo_exists():
            return
        self.update_idletasks()
        if self._settled:
            self._apply(self.sizes())
        else:
            self._settled = True
            self._apply(self._wanted())

    def _released(self, _event: tk.Event) -> None:
        """Remember where the user left the splitters, so a resize shares from there."""
        if self._settled:
            for row, size in zip(self._rows, self.sizes()):
                row["size"] = size


class Accordion(tk.Frame):
    """A column of collapsible panels; with ``exclusive`` opening one closes the others."""

    def __init__(self, master: tk.Misc, exclusive: bool = True, **options: Any) -> None:
        super().__init__(master, **options)
        self.exclusive = exclusive
        self._ground = overlay.Ground(self, chosen="background" in options or "bg" in options)
        look.follow(self, self._ground.paint)
        self._ground.paint()
        self.sections: list[Collapsible] = []

    def _opened(self, section: Collapsible) -> None:
        if self.exclusive:
            for other in self.sections:
                if other is not section and other.expanded:
                    other.collapse()


class Collapsible(tk.Frame):
    """A panel with a header that collapses it. Put the children in ``body``. The body has the colour of what the panel
    stands on, and plain labels and frames in it take that colour when the panel is shown; give one that is added
    later ``background=look.behind(label)``.

    The panel starts expanded at ``height`` (its own height when 0); call ``collapse()`` after the
    layout manager has sized it to start it collapsed. ``header_height`` is in design pixels.
    """

    def __init__(
        self,
        master: tk.Misc,
        caption: str = "",
        height: int = 0,
        header_height: int = 40,
        interactive: bool = True,
        theme: Any = None,
        **options: Any,
    ) -> None:
        super().__init__(master, **options)
        if height:
            self.configure(height=height)
            self.pack_propagate(False)  # the panel keeps the height it was given
        self.caption = caption
        self.expanded = True
        self.header_height = look.px(self, header_height)
        self.full_height = height
        self.on_toggle: Callable[[Collapsible, bool], None] | None = None
        self._place_height: dict[str, Any] | None = None
        self._before: tuple[bool, int, int] | None = None  # what collapse() has to give back
        self.flat = isinstance(master, Accordion)
        self._ground = overlay.Ground(self, chosen="background" in options or "bg" in options, repaint=self._restyle)
        self.header = tk.Frame(self, height=self.header_height, cursor="hand2" if interactive else "", highlightthickness=1 if interactive else 0)
        self.backing = look.Backing(self.header)
        self.header.pack_propagate(False)
        self.header.pack(side="top", fill="x")
        self.arrow = tk.Label(self.header, borderwidth=0, padx=0, pady=0)
        self.arrow.pack(side="left", padx=(look.px(self, 10), look.px(self, 8)))
        self.title = tk.Label(self.header, text=caption, anchor="w", borderwidth=0, padx=0, pady=0, font=look.font(self, weight="bold"))
        self.title.pack(side="left", fill="x", expand=True, padx=(0, look.px(self, 10)))
        self.body = tk.Frame(self)
        self.body.pack(side="top", fill="both", expand=True)
        self._ground.add(self.body)
        self._hover = self._focused = False
        self._angle = 90.0  # of the chevron: 0 points right, 90 down
        self._turning: str | None = None
        self.rule = tk.Frame(self, borderwidth=0)
        if self.flat:
            self.rule.place(x=0, rely=1, anchor="sw", relwidth=1, height=look.px(self, 1))
        self.bind("<Destroy>", self._stop_turning, add="+")
        if theme is not None:
            theme.bind(self.title, foreground="text")
        self._restyle()
        look.follow(self, self._restyle)
        if interactive:
            self.header.configure(takefocus=1)
            for part in (self.header, self.backing, self.arrow, self.title):
                part.bind("<Button-1>", lambda _event: self.toggle(), add="+")
            self.header.bind("<Return>", lambda _event: self.toggle())
            self.header.bind("<space>", lambda _event: self.toggle())
            self.header.bind("<FocusIn>", lambda _event: self._set_focused(True))
            self.header.bind("<FocusOut>", lambda _event: self._set_focused(False))
            self.header.bind("<Enter>", lambda _event: self._set_hover(True))
            self.header.bind("<Leave>", self._left_header)
        if isinstance(master, Accordion):
            master.sections.append(self)
            self.bind("<Destroy>", self._leave_accordion, add="+")

    def _leave_accordion(self, event: tk.Event) -> None:
        if event.widget is self and self in self.master.sections:
            # a new list: the program may be destroying the sections in a loop over this one
            self.master.sections = [section for section in self.master.sections if section is not self]

    def set_caption(self, caption: str) -> None:
        self.caption = caption
        self.title.configure(text=caption)

    def _height_now(self) -> int:
        return self.full_height or int(self.cget("height")) or self.winfo_reqheight()

    def _resize(self, height: int) -> None:
        self.configure(height=height)
        if self.winfo_manager() == "place":
            self.place_configure(height=height, relheight=0)

    def collapse(self) -> None:
        if not self.expanded:
            return
        self._before = (bool(self.pack_propagate()), self.cget("height"), self.full_height)
        self.full_height = self._height_now()
        placed = self.place_info() if self.winfo_manager() == "place" else None
        self._place_height = None if placed is None else {key: placed.get(key, "") for key in ("height", "relheight")}
        self.expanded = False
        self._turn()
        self.body.pack_forget()
        self.pack_propagate(False)
        self._resize(self.header_height)
        self._fire()

    def expand(self) -> None:
        if self.expanded:
            return
        self.expanded = True
        self._turn()
        self.body.pack(side="top", fill="both", expand=True)
        self._resize(self.full_height)
        if self._before is not None:
            propagate, height, self.full_height = self._before
            if propagate:  # sized by its content: keep following it
                self.configure(height=height)
                self.pack_propagate(True)
        if self.winfo_manager() == "place" and self._place_height is not None:
            self.place_configure(**self._place_height)
        if isinstance(self.master, Accordion):
            self.master._opened(self)
        self._fire()

    def toggle(self) -> None:
        self.collapse() if self.expanded else self.expand()

    def _left_header(self, event: tk.Event) -> None:
        """Moving onto the arrow or the title also leaves the frame, but the pointer is still over the header."""
        if not (0 <= event.x < self.header.winfo_width() and 0 <= event.y < self.header.winfo_height()):
            self._set_hover(False)

    def _set_hover(self, hover: bool) -> None:
        if hover != self._hover:
            self._hover = hover
            self._paint_header()

    def _set_focused(self, focused: bool) -> None:
        self._focused = focused
        self._paint_header()

    # -- the chevron -----------------------------------------------------------------------

    def _turn(self) -> None:
        """Turn the chevron towards the new state in a few steps; at once while the panel is not on show."""
        self._stop_turning()
        target = 90.0 if self.expanded else 0.0
        distance = target - self._angle
        step = 90.0 / TURN_STEPS
        self._angle = target if abs(distance) <= step or not self.winfo_viewable() else self._angle + (step if distance > 0 else -step)
        self._paint_arrow()
        if self._angle != target:
            self._turning = look.later(self, self._turn, TURN_MS)

    def _stop_turning(self, event: tk.Event | None = None) -> None:
        if self._turning is not None and (event is None or event.widget is self):
            look.cancel_later(self, self._turning)
            self._turning = None

    def _paint_arrow(self) -> None:
        size, angle = look.px(self, 16), math.radians(self._angle)
        points = []
        for x, y in ((-0.12, -0.25), (0.13, 0.0), (-0.12, 0.25)):
            points.append((size * (0.5 + x * math.cos(angle) - y * math.sin(angle)), size * (0.5 + x * math.sin(angle) + y * math.cos(angle))))
        self._arrow_picture = paint.strokes(self, size, size, [(points, max(1.4, look.px(self, 15) / 10), look.colours(self)["text_muted"])])
        self.arrow.configure(image=self._arrow_picture)

    def _restyle(self) -> None:
        self._ground.paint()
        self._paint_header()

    def _paint_header(self) -> None:
        palette = look.colours(self)
        outside = overlay.fill_of(self)
        plain = outside if self.flat else palette["surface_alt"]
        background = look.blend(self, plain, palette["text"], 0.06) if self._hover else plain
        if paint.shape_of(self).classic:  # a bar that stands out like a button; nothing lights up under the pointer
            background = plain = outside if self.flat else palette["window"]
            self.backing.relief = "" if self.flat else "raised"
        self.header.configure(background=background, highlightbackground=outside, highlightcolor=outside)
        for part in (self.arrow, self.title):
            part.configure(background=background)
        self.rule.configure(background=palette["border"])
        if self._focused:
            self.backing.paint(background, palette["accent"], look.px(self, 2))
        else:
            self.backing.paint(background, background)
        self._paint_arrow()

    def _fire(self) -> None:
        if self.on_toggle is not None:
            self.on_toggle(self, self.expanded)
