"""Split panes, collapsible panels and accordions (standard library only).

``Panes`` is a ``tk.PanedWindow`` whose panes have an initial size, a minimum size and a weight.
Add each pane with ``add_pane``; the sizes are applied once the window has a real size, and a
resize shares the change between the panes by weight (all of it to the last pane when no pane has
a weight). Dragging a splitter keeps every pane above its minimum. A splitter is a thin line with room around
it to grab, and it takes the accent colour under the pointer.

A pane added with ``collapsible=True`` folds away and comes back at its former size: by the small button on its
splitter (a click, Space or Return), by a double click on the splitter, or by ``collapse``, ``expand`` and ``toggle``.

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

from . import ctl as ctl
from . import look as look
from . import overlay as overlay
from . import paint as paint

ORIENTS = ("horizontal", "vertical")
TURN_STEPS, TURN_MS = 5, 16  # the chevron of a header turns in so many steps
DOUBLE_MS = 400
REOPEN = 24  # design pixels: a folded pane dragged this far (or to half its minimum) is open again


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


class _Fold(ctl.Control):
    """The small button on a splitter that folds the pane beside it away and brings it back."""

    default_size = (9, 40)

    def __init__(self, master: tk.Misc, command: Callable[[], Any]) -> None:
        self.way = "left"  # where the arrow points: where the splitter goes when the button is used
        self._command, self._over = command, False
        super().__init__(master, cursor="hand2")
        self.listen("<Enter>", lambda _event: self._point(True))
        self.listen("<Leave>", lambda _event: self._point(False))
        self.listen("<ButtonRelease-1>", self._clicked)
        for key in ("<space>", "<Return>", "<KP_Enter>"):
            self.listen(key, lambda _event: self._command())

    def _point(self, over: bool) -> None:
        self._over = over
        self.invalidate()

    def _clicked(self, event: tk.Event) -> None:
        if 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
            self._command()

    def turn(self, way: str) -> None:
        if way != self.way:
            self.way = way
            self.invalidate()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        strong = self._over or self._focused
        edge = look.style_colour(self, "focus", palette["accent"]) if self._focused else "" if self.classic else palette["border"]
        fill = palette["window"] if self.classic else palette["hover" if self._over else "surface"]
        self.round_rect(0, 0, width, height, self.px(4), fill=fill, outline=edge, width=self.px(2 if self._focused else 1), relief="raised")
        ink = palette["text"] if strong or self.classic else palette["text_muted"]
        self.chevron(width / 2, height / 2, ink, self.way, size=max(2.0, min(width, height) / self.px(1) / 4))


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
        self.on_toggle: Callable[[tk.Widget, bool], Any] | None = None
        self._clicked: tuple[Any, int] = (None, 0)  # the last press on the line of a splitter
        self.bind("<Double-Button-1>", lambda event: self._double(self._sash_at(event.x, event.y)), add="+")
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
        if self._theme is not None and look.theme_of(self) is not self._theme:
            for row in self._rows:
                if row["button"] is not None:
                    row["button"].apply_palette(palette)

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
        self._place_folds()

    def _forward(self, event: tk.Event, sequence: str) -> None:
        if sequence == "<ButtonPress-1>":
            # Tk does not count clicks across the events made here, so a double click on a line is told by its time
            clicked, self._clicked = self._clicked, (event.widget, event.time)
            if clicked[0] is event.widget and 0 < event.time - clicked[1] <= DOUBLE_MS and self._double(self._lines.index(event.widget)):
                self._clicked = (None, 0)
                return
        self.event_generate(sequence, x=event.x_root - self.winfo_rootx(), y=event.y_root - self.winfo_rooty())

    def add_pane(self, pane: tk.Widget, size: int = 0, minsize: int = 0, weight: float = 0, collapsible: bool = False) -> None:
        if size < 0 or minsize < 0 or weight < 0:
            raise ValueError("a pane's size, minimum size and weight cannot be negative")
        if self._settled:  # already on show: the panes there keep their proportions and make room
            size = max(size or pane.winfo_reqwidth() if self.horizontal else size or pane.winfo_reqheight(), minsize)
            gap = int(self.cget("sashwidth")) + 2 * int(self.cget("sashpad"))
            room = max(0, self._extent() - self._gaps() - gap - size)
            for row, now in zip(self._rows, self._share(self.sizes(), room)):
                row["size"] = now
        self.add(pane, minsize=minsize, stretch="always")
        row = {"pane": pane, "size": size, "minsize": minsize, "weight": float(weight), "collapsed": False, "open": 0, "button": None}
        self._rows.append(row)
        if collapsible:
            row["button"] = _Fold(self, lambda: self.toggle(pane))
            look.later(self, self._paint_lines)
        pane.bind("<Destroy>", lambda event: self._forget(pane) if event.widget is pane else None, add="+")
        pane.bind("<Configure>", lambda event: self._place_lines() if event.widget is pane else None, add="+")
        self._settled = False
        self._arrange_later()

    def _forget(self, pane: tk.Widget) -> None:
        for row in self._rows:
            if row["pane"] is pane and row["button"] is not None:
                look.later(self, row["button"].destroy)
        self._rows = [row for row in self._rows if row["pane"] is not pane]
        look.later(self, self._reopen_one)
        look.later(self, self._place_lines)

    def _reopen_one(self) -> None:
        """The last open pane went away: a folded one takes its room."""
        if self._rows and all(row["collapsed"] for row in self._rows):
            self.expand(len(self._rows) - 1)

    # -- folding ---------------------------------------------------------------------------

    def _index(self, pane: tk.Widget | int) -> int:
        if isinstance(pane, int) and not isinstance(pane, bool) and 0 <= pane < len(self._rows):
            return pane
        for index, row in enumerate(self._rows):
            if row["pane"] is pane:
                return index
        raise ValueError(f"pane must be one of the {len(self._rows)} panes or its number, not {pane!r}")

    def _foldable(self, pane: tk.Widget | int) -> int:
        index = self._index(pane)
        if self._rows[index]["button"] is None:
            raise ValueError(f"pane {index} is not collapsible: add it with collapsible=True")
        return index

    def is_collapsed(self, pane: tk.Widget | int) -> bool:
        """Whether the pane, given as the widget or its number, is folded away."""
        return self._rows[self._index(pane)]["collapsed"]

    def collapse(self, pane: tk.Widget | int) -> bool:
        """Fold a collapsible pane away; the pane across its splitter takes the room. The last open pane stays:
        the answer says whether the pane is folded now."""
        index = self._foldable(pane)
        row = self._rows[index]
        if row["collapsed"]:
            return True
        if not any(not other["collapsed"] for other in self._rows if other is not row):
            return False
        self.update_idletasks()  # Tk has to lay out what was asked before, or the sizes are old
        live = self._live()
        now = self.sizes() if live else self._wanted()
        inside = self._holds_focus(row["pane"])
        row["open"] = now[index] or self._asked(row)
        self._mark(row, True)
        freed, now[index] = now[index], 0
        now[self._lenders(index)[0]] += freed
        self._settle(now, live)
        if inside and row["button"].winfo_ismapped():
            row["button"].focus_set()
        self._toggled(row)
        return True

    def expand(self, pane: tk.Widget | int) -> None:
        """Bring a folded pane back at the size it had, as far as the minimum sizes of the others allow."""
        index = self._foldable(pane)
        row = self._rows[index]
        if not row["collapsed"]:
            return
        self.update_idletasks()
        live = self._live()
        now = self.sizes() if live else self._wanted()
        wanted = max(row["open"] or self._asked(row), row["minsize"])
        lenders = self._lenders(index)
        self._mark(row, False)
        if live:
            short = wanted
            for other in lenders:
                given = min(short, max(0, now[other] - self._rows[other]["minsize"]))
                now[other] -= given
                short -= given
            now[index] = wanted - short
        else:
            now[index] = wanted
        self._settle(now, live)
        self._toggled(row)

    def toggle(self, pane: tk.Widget | int) -> None:
        """Fold an open pane away, or bring a folded one back."""
        self.expand(pane) if self.is_collapsed(self._foldable(pane)) else self.collapse(pane)

    def _asked(self, row: dict[str, Any]) -> int:
        """The size of a pane that has none yet."""
        pane = row["pane"]
        return row["size"] or (pane.winfo_reqwidth() if self.horizontal else pane.winfo_reqheight())

    def _mark(self, row: dict[str, Any], collapsed: bool) -> None:
        row["collapsed"] = collapsed
        self.paneconfigure(row["pane"], minsize=0 if collapsed else row["minsize"], stretch="never" if collapsed else "always")

    def _toggled(self, row: dict[str, Any]) -> None:
        look.later(self, self._place_lines)
        if self.on_toggle is not None:
            self.on_toggle(row["pane"], not row["collapsed"])

    def _sash_of(self, index: int) -> int:
        """The splitter that carries the button of a pane: the one after it, and before it for the last pane."""
        return index - 1 if index == len(self._rows) - 1 else index

    def _lenders(self, index: int) -> list[int]:
        """The open panes that take or give the room of a pane: first the one across its splitter, then outwards."""
        after = self._sash_of(index) == index
        ahead, behind = list(range(index + 1, len(self._rows))), list(range(index - 1, -1, -1))
        return [other for other in (ahead + behind if after else behind + ahead) if not self._rows[other]["collapsed"]]

    def _holds_focus(self, pane: tk.Widget) -> bool:
        focus = str(self.tk.call("focus", "-lastfor", str(self.winfo_toplevel())))
        return focus == str(pane) or focus.startswith(f"{pane}.")

    def _double(self, sash: int) -> str | None:
        """A double click on a splitter folds or unfolds its pane; a folded one comes first."""
        found = [index for index, row in enumerate(self._rows) if row["button"] is not None and self._sash_of(index) == sash]
        if sash < 0 or not found:
            return None
        self.toggle(next((index for index in found if self._rows[index]["collapsed"]), found[0]))
        return "break"  # Tk would start to drag the splitter from where it was

    def _place_folds(self) -> None:
        if len(self._rows) < 2:
            for row in self._rows:
                if row["button"] is not None:
                    row["button"].place_forget()
            return
        room, pad = int(self.cget("sashwidth")), int(self.cget("sashpad"))
        thick, long = max(room, look.px(self, 9)), look.px(self, 40)
        on_sash: dict[int, list[int]] = {}
        for index, row in enumerate(self._rows):
            if row["button"] is not None:
                on_sash.setdefault(self._sash_of(index), []).append(index)
        for sash, found in on_sash.items():
            try:
                middle = self.sash_coord(sash)[0 if self.horizontal else 1] + pad + room // 2
            except tk.TclError:
                continue
            for number, index in enumerate(found):
                row = self._rows[index]
                along = round((number - len(found) / 2) * (long + look.px(self, 4))) + look.px(self, 2)
                before = index == sash  # the pane lies before the splitter: folding moves the splitter towards the start
                towards_start = before != row["collapsed"]
                ways = ("left", "right") if self.horizontal else ("up", "down")
                button = row["button"]
                button.turn(ways[0 if towards_start else 1])
                if self.horizontal:
                    button.place(x=middle - thick // 2, rely=0.5, y=along, width=thick, height=long)
                else:
                    button.place(y=middle - thick // 2, relx=0.5, x=along, width=long, height=thick)
                tk.Misc.lift(button)

    # -- the saved layout ------------------------------------------------------------------

    def save_state(self) -> dict[str, list[int]]:
        """What to keep to lay the panes out again: ``sizes`` (the former size for a folded pane) and the numbers
        of the folded panes in ``collapsed``."""
        now = self.sizes() if self._live() else self._wanted()
        return {"sizes": [row["open"] if row["collapsed"] else size for row, size in zip(self._rows, now)],
                "collapsed": [index for index, row in enumerate(self._rows) if row["collapsed"]]}

    def restore_state(self, state: dict[str, list[int]] | list[int]) -> None:
        """Lay the panes out as ``save_state`` recorded them. A plain list, as ``sizes()`` returns it, loads too."""
        recorded = isinstance(state, dict)  # a plain list says nothing about folding: a size of 0 does
        sizes, folded = (state.get("sizes"), state.get("collapsed", [])) if recorded else (state, None)
        if not isinstance(sizes, (list, tuple)) or len(sizes) != len(self._rows):
            raise ValueError(f"a layout of {len(self._rows)} panes needs {len(self._rows)} sizes, not {state!r}")
        sizes = [ctl.whole(size, "each of the sizes", 0) for size in sizes]
        if not recorded:
            folded = [index for index, size in enumerate(sizes) if size == 0 and self._rows[index]["button"] is not None]
            folded = folded if len(folded) < len(sizes) else []
        foldable = [index for index, row in enumerate(self._rows) if row["button"] is not None]
        numbers = isinstance(folded, (list, tuple)) and all(isinstance(index, int) and not isinstance(index, bool) and index in foldable for index in folded)
        if not numbers or (sizes and len(set(folded)) >= len(sizes)):
            raise ValueError(f"collapsed must name collapsible panes and leave one open, not {folded!r}")
        self.update_idletasks()
        live = self._live()
        changed = []
        for index, (row, size) in enumerate(zip(self._rows, sizes)):
            fold = index in folded
            if fold and size:
                row["open"] = size
            elif fold and not row["collapsed"]:
                row["open"] = (self.sizes()[index] if live else 0) or self._asked(row)
            if fold != row["collapsed"]:
                self._mark(row, fold)
                changed.append(row)
        self._settle([0 if index in folded else size for index, size in enumerate(sizes)], live)
        for row in changed:
            self._toggled(row)

    # -- sizes -----------------------------------------------------------------------------

    def _extent(self) -> int:
        return self.winfo_width() if self.horizontal else self.winfo_height()

    def _gaps(self) -> int:
        return (int(self.cget("sashwidth")) + 2 * int(self.cget("sashpad"))) * max(0, len(self._rows) - 1)

    def sizes(self) -> list[int]:
        """The panes' sizes now, along the splitting direction. A folded pane has 0."""
        return [0 if row["collapsed"] and not row["pane"].winfo_ismapped()
                else row["pane"].winfo_width() if self.horizontal else row["pane"].winfo_height() for row in self._rows]

    def set_sizes(self, sizes: list[int]) -> None:
        """Place the splitters so the panes have these sizes. 0 folds a collapsible pane, and more unfolds it."""
        if len(sizes) != len(self._rows):
            raise ValueError(f"{len(self._rows)} panes need {len(self._rows)} sizes, not {len(sizes)}")
        changed = []
        for index, (row, size) in enumerate(zip(self._rows, sizes)):
            fold = size <= 0
            if row["button"] is None or fold == row["collapsed"]:
                continue
            if fold:
                if not any(not other["collapsed"] for other in self._rows if other is not row):
                    continue
                row["open"] = self.sizes()[index] or self._asked(row)
            self._mark(row, fold)
            row["size"] = max(0, size)
            changed.append(row)
        if changed:
            self.update_idletasks()
        self._place(sizes)
        for row in changed:
            self._toggled(row)

    def _place(self, sizes: list[int]) -> None:
        position = 0
        step = int(self.cget("sashwidth")) + 2 * int(self.cget("sashpad"))
        for index, size in enumerate(sizes[:-1]):
            position += size
            self.sash_place(index, *((position, 0) if self.horizontal else (0, position)))
            self.update_idletasks()  # Tk places the next splitter from the sizes on screen: they have to be the new ones
            position += step

    def _wanted(self) -> list[int]:
        return [row["size"] for row in self._rows]

    def _share(self, current: list[int], available: int) -> list[int]:
        """``distribute`` among the open panes; a folded one has 0."""
        opened = [index for index, row in enumerate(self._rows) if not row["collapsed"]]
        result = [0] * len(self._rows)
        if opened:
            shared = distribute([current[index] for index in opened], [self._rows[index]["minsize"] for index in opened],
                                [self._rows[index]["weight"] for index in opened], available)
            for index, size in zip(opened, shared):
                result[index] = size
        return result

    def _live(self) -> bool:
        """Whether the panes are laid out, so that their sizes mean something."""
        return self._settled and self._extent() > 1

    def _settle(self, sizes: list[int], live: bool) -> None:
        """Take ``sizes`` as the panes' sizes, now or once the window is shown."""
        for row, size in zip(self._rows, sizes):
            row["size"] = size
        if live:
            self.update_idletasks()  # a pane that folded or unfolded makes Tk place the splitters anew: let it first
            self._apply(sizes)
            self.update_idletasks()
        else:
            self._settled = False
            self._arrange_later()

    def _apply(self, current: list[int]) -> None:
        available = self._extent() - self._gaps()
        if available <= 0 or len(self._rows) < 2:
            return
        sizes = self._share(current, available)
        if sizes != self.sizes():
            self._busy = True
            try:
                self._place(sizes)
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
                if not row["collapsed"]:
                    row["size"] = size
            if any(row["collapsed"] for row in self._rows):
                look.later(self, self._dragged)  # Tk may move the splitter only after this handler

    def _dragged(self) -> None:
        """A folded pane that was dragged far enough is open again; one that was dragged a little folds back."""
        self.update_idletasks()
        opened = []
        now = self.sizes()
        for row, size in zip(self._rows, now):
            if row["collapsed"] and size >= max(look.px(self, REOPEN), row["minsize"] // 2):
                self._mark(row, False)
                opened.append(row)
        self._settle(now, True)
        for row in opened:
            self._toggled(row)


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
