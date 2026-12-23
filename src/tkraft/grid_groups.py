"""Rows of a grid under a heading for every value of a column. Standard library only.

    grid = DataGrid(root, model=orders, footer=[{"key": "price", "function": "sum"}])
    grid.group_by(["team", "status"])           # a heading per team, and in it one per status
    grid.collapse_all()
    grid.set_expanded(("red",), True)           # open one group, named by its values

A heading shows the value, how many rows are under it and the footer's totals of those rows. A click, Enter or Space
opens and closes it; Left closes it (or goes to the heading above) and Right opens it.

Row numbers. Grouping puts the rows of ``grid.view`` in another order, like a sort does, and a row number stays what it
is without groups: the position in ``grid.view``. The rows in a closed group keep their numbers, stay selected and
count in ``row_count``; the headings have no number. ``cursor`` is -1 while the keyboard is on a heading. A call that
shows a row (``select``, ``see``, ``edit``) opens the groups around it.

What is on screen are *lines*: headings and the rows of open groups. ``Outline`` tells which line is which. It holds one
object per group and none per row, so opening, closing and scrolling do not depend on the number of rows.
"""

from __future__ import annotations

import bisect
import tkinter as tk
from collections.abc import Callable, Iterable, Sequence
from tkinter import font as tkfont
from typing import TYPE_CHECKING, Any

from . import ctl as ctl
from . import icons as icons
from . import look as look
from . import model as models
from . import paint as paint

BLANK = "(blank)"
LABEL_ROOM = 170  # a total whose column starts further to the left stands beside the name of the group, in design pixels


class Group:
    """The rows ``start`` to ``stop`` of the view, which have the same value in the column ``key``."""

    __slots__ = ("path", "key", "value", "level", "start", "stop", "children", "totals")

    def __init__(self, path: tuple[Any, ...], key: str, value: Any, start: int, stop: int) -> None:
        self.path, self.key, self.value, self.level = path, key, value, len(path) - 1
        self.start, self.stop = start, stop
        self.children: list[Group] = []
        self.totals: dict[str, Any] | None = None

    @property
    def count(self) -> int:
        return self.stop - self.start


class Outline:
    """The groups of a view and which of them are open. It reads the view again only when it is asked after a change."""

    def __init__(self, view: models.ModelView) -> None:
        self.view = view
        self.stale = True
        self._open = True  # what a group is that was not opened or closed by itself
        self._flipped: set[tuple[Any, ...]] = set()
        self._roots: list[Group] = []
        self._heads: list[Group] = []  # the groups whose heading can be scrolled to, top to bottom
        self._head_lines: list[int] = []
        self._starts: list[int] = []
        self._count = 0
        self._values: dict[str, list[Any]] = {}
        self._by_path: dict[tuple[Any, ...], Group] = {}  # filled when a group is first looked for

    # -- following the view
    def changed(self, change: models.Change) -> None:
        """Note what a change of the view makes out of date."""
        if self.stale:
            return
        if change.kind != "update" or change.keys is None or not set(change.keys).isdisjoint(self.view.group_keys):
            self.stale = True
            return
        for key in change.keys:
            if key in self._values:
                self._values[key][change.index] = self.view.value(change.index, key)
        for group in self.groups_of(change.index):
            group.totals = None

    def _fresh(self) -> None:
        if not self.stale:
            return
        view, self.stale = self.view, False
        self._values, self._by_path = {}, {}
        shared = []
        for key in view.group_keys:
            column, values = view.column(key), view.values(key)
            shared.append((key, values, models.group_keys_of(column, values)))

        def split(level: int, start: int, stop: int, above: tuple[Any, ...]) -> list[Group]:
            key, values, keys = shared[level]
            found, first = [], start
            while first < stop:
                same, last = keys[first], first + 1
                while last < stop and keys[last] == same:
                    last += 1
                group = Group((*above, same), key, values[first], first, last)
                if level + 1 < len(shared):
                    group.children = split(level + 1, first, last, group.path)
                found.append(group)
                first = last
            return found

        self._roots = split(0, 0, view.count(), ()) if shared else []
        self._flatten()

    def _flatten(self) -> None:
        heads, lines, line = [], [], 0
        waiting = self._roots[::-1]
        while waiting:
            group = waiting.pop()
            heads.append(group)
            lines.append(line)
            line += 1
            if self.is_open(group.path):
                if group.children:
                    waiting.extend(reversed(group.children))
                else:
                    line += group.count
        self._heads, self._head_lines, self._count = heads, lines, line
        self._starts = [group.start for group in heads]

    # -- lines
    @property
    def count(self) -> int:
        """How many lines there are: headings, and the rows of open groups."""
        self._fresh()
        return self._count

    def at(self, line: int) -> Group | int:
        """The group whose heading is on a line, or the row that is."""
        self._fresh()
        position = bisect.bisect_right(self._head_lines, line) - 1
        group, first = self._heads[position], self._head_lines[position]
        return group if first == line else group.start + line - first - 1

    def start_at(self, line: int) -> int:
        """The row on a line, or the first row of the group whose heading is there."""
        found = self.at(line)
        return found if isinstance(found, int) else found.start

    def _head_over(self, row: int) -> int:
        self._fresh()
        return bisect.bisect_right(self._starts, row) - 1

    def line_of(self, row: int) -> int | None:
        """The line of a row, or None while a group around it is closed."""
        position = self._head_over(row)
        group = self._heads[position]
        if group.children or not self.is_open(group.path):
            return None
        return self._head_lines[position] + 1 + row - group.start

    def line_over(self, row: int) -> int:
        """The line of the closest heading over a row that can be seen."""
        return self._head_lines[self._head_over(row)]

    def line_of_group(self, path: tuple[Any, ...]) -> int | None:
        """The line of a heading, or None when there is no such group or a group around it is closed."""
        group = self.find(path)
        if group is None:
            return None
        position = self._head_over(group.start)
        while position >= 0 and self._heads[position].start == group.start:
            if self._heads[position] is group:
                return self._head_lines[position]
            position -= 1
        return None

    # -- groups
    def find(self, path: tuple[Any, ...]) -> Group | None:
        self._fresh()
        if not self._by_path:
            waiting = list(self._roots)
            while waiting:
                group = waiting.pop()
                self._by_path[group.path] = group
                waiting.extend(group.children)
        return self._by_path.get(path)

    def groups_of(self, row: int) -> list[Group]:
        """The groups around a row, the outer one first."""
        self._fresh()
        found, among = [], self._roots
        while among:
            group = among[bisect.bisect_right(among, row, key=lambda item: item.start) - 1]
            found.append(group)
            among = group.children
        return found

    def is_open(self, path: tuple[Any, ...]) -> bool:
        return self._open != (path in self._flipped)

    def set_open(self, paths: Iterable[tuple[Any, ...]], opened: bool) -> None:
        for path in paths:
            if self.is_open(path) != opened:
                self._flipped ^= {path}
        if not self.stale:
            self._flatten()

    def set_all(self, opened: bool) -> None:
        """Open or close every group, also those that come later."""
        self._open = opened
        self._flipped.clear()
        if not self.stale:
            self._flatten()

    def totals(self, group: Group, footer: Sequence[dict[str, str]]) -> dict[str, Any]:
        """The footer's functions over the rows of one group, by column."""
        if group.totals is None:
            group.totals = {}
            for item in footer:
                key = item["key"]
                if key not in self._values:
                    self._values[key] = self.view.values(key)
                group.totals[key] = models.summarize(item["function"], self._values[key][group.start:group.stop])
        return group.totals

    def forget_totals(self) -> None:
        """The footer has other functions."""
        self.stale = True


class _Heading(tk.Canvas):
    """The heading of one group, drawn over an empty line of the grid."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=0)
        self.line = -1
        self._look: tuple[Any, ...] = ()
        self._place: tuple[int, ...] = ()
        self._pictures: list[tk.PhotoImage] = []

    def put(self, x: int, y: int, width: int, height: int) -> None:
        if self._place != (x, y, width, height):
            self._place = (x, y, width, height)
            self.place(x=x, y=y, width=width, height=height)

    def hide(self) -> None:
        if self._place:
            self._place = ()
            self.place_forget()

    def show(self, look_now: tuple[Any, ...], draw: Callable[[_Heading], list[tk.PhotoImage]]) -> None:
        if look_now != self._look:
            self._look = look_now
            self.delete("all")
            self._pictures = draw(self)  # Tk does not keep them


class GroupTools:
    """The part of ``DataGrid`` that shows groups."""

    view: models.ModelView
    _colours: dict[str, str]

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...  # the other parts of DataGrid

    def _init_groups(self) -> None:
        self._outline: Outline | None = None
        self._group_at: tuple[Any, ...] | None = None  # the heading that has the keyboard
        self._headings_drawn: list[_Heading] = []
        self._late_render: str | None = None

    # -- what a program calls
    @property
    def groups(self) -> tuple[str, ...]:
        """The columns whose values the rows are grouped by."""
        return self.view.group_keys

    def group_by(self, keys: str | Iterable[str] | None, expanded: bool = True) -> None:
        """Group the rows by the values of one column or of several, one level each. None or no keys: no groups. A
        model that is set later starts without groups, as it starts without a sort."""
        wanted = () if keys is None else (keys,) if isinstance(keys, str) else tuple(keys)
        known = {column.key for column in self.view.columns}
        for key in wanted:
            if key not in known:
                raise ValueError(f"keys names {key!r}, which is not a column of the grid")
        if len(set(wanted)) != len(wanted):
            raise ValueError(f"keys names a column twice: {', '.join(wanted)}")
        self._group_at = None

        def change() -> None:
            self.view.group(wanted)
            self._outline = Outline(self.view) if wanted else None
            if self._outline is not None and not expanded:
                self._outline.set_all(False)

        self._preserving(change, to_top=True)
        self._columns_changed()

    def expand_all(self) -> None:
        """Open every group."""
        self._fold_all(True)

    def collapse_all(self) -> None:
        """Close every group."""
        self._fold_all(False)

    def _fold_all(self, opened: bool) -> None:
        if self._outline is not None:
            self._close_editor(True)
            self._outline.set_all(opened)
            self._folded()

    def set_expanded(self, values: Iterable[Any], expanded: bool = True) -> None:
        """Open or close one group. ``values`` are its values, the outer level first: ``("red", "open")``."""
        self._close_editor(True)
        group = self._group_named(values)
        assert self._outline is not None
        self._outline.set_open([group.path], bool(expanded))
        self._folded()

    def is_expanded(self, values: Iterable[Any]) -> bool:
        """Whether a group is open. It can be open inside a group that is closed."""
        group = self._group_named(values)
        assert self._outline is not None
        return self._outline.is_open(group.path)

    def group_rows(self, values: Iterable[Any]) -> range:
        """The row numbers of a group."""
        group = self._group_named(values)
        return range(group.start, group.stop)

    def _group_named(self, values: Iterable[Any]) -> Group:
        given = (values,) if isinstance(values, str) else tuple(values)
        keys = self.view.group_keys
        path = tuple(models.group_key(self.view.column(key), value) for key, value in zip(keys, given))
        group = self._outline.find(path) if self._outline is not None and 0 < len(given) <= len(keys) else None
        if group is None:
            raise ValueError(f"values names no group of the grid: {given!r}")
        return group

    # -- lines and rows (without groups they are the same)
    def _line_count(self) -> int:
        return self.view.count() if self._outline is None else self._outline.count

    def _row_on(self, line: int) -> int | None:
        """The row on a line; None for the heading of a group."""
        if self._outline is None:
            return line
        found = self._outline.at(line)
        return found if isinstance(found, int) else None

    def _line_of(self, row: int) -> int | None:
        return row if self._outline is None else self._outline.line_of(row)

    def _line_near(self, row: int) -> int:
        """The line of a row, or of the closed group that hides it."""
        line = self._line_of(row)
        if line is None:
            assert self._outline is not None
            line = self._outline.line_over(row)
        return line

    def _cursor_line(self) -> int | None:
        """The line that has the keyboard."""
        if self._outline is not None and self._group_at is not None:
            return self._outline.line_of_group(self._group_at)
        cursor: int = self._cursor
        return self._line_of(cursor) if 0 <= cursor < self.view.count() else None

    def _open_to(self, row: int) -> None:
        """Open the groups around a row."""
        if self._outline is not None and self._outline.line_of(row) is None:
            self._outline.set_open([group.path for group in self._outline.groups_of(row)], True)

    def _row_beside(self, row: int, step: int) -> int | None:
        """The next row (1) or the previous one (-1) that is not in a closed group."""
        if self._outline is None:
            return row + step if 0 <= row + step < self.view.count() else None
        line = self._line_near(row) + step
        while 0 <= line < self._outline.count:
            found = self._row_on(line)
            if found is not None:
                return found
            line += step
        return None

    # -- opening and closing
    def _fold(self, group: Group, opened: bool | None = None) -> None:
        assert self._outline is not None
        self._close_editor(True)
        self._outline.set_open([group.path], not self._outline.is_open(group.path) if opened is None else opened)
        self._folded()

    def _folded(self) -> None:
        """Groups were opened or closed: the keyboard goes to the heading of a group that hides it."""
        assert self._outline is not None
        if self._group_at is not None:
            while len(self._group_at) > 1 and self._outline.line_of_group(self._group_at) is None:
                self._group_at = self._group_at[:-1]
        elif self._cursor >= 0 and self._line_of(self._cursor) is None:
            found = self._outline.at(self._line_near(self._cursor))
            assert isinstance(found, Group)
            self._group_at, self._cursor = found.path, -1
        self._render()

    def _go_to_group(self, group: Group) -> None:
        """Give a heading the keyboard. What is selected stays selected."""
        assert self._outline is not None
        self._group_at, self._cursor = group.path, -1
        line = self._outline.line_of_group(group.path)
        if line is not None:
            self._reveal_line(line)
        self._render()

    def _press_group(self, group: Group) -> None:
        self._go_to_group(group)
        self._fold(group)

    def _group_key(self, keysym: str) -> bool:
        """Enter, Space, Left and Right on a heading. Returns False for a key that means nothing there."""
        group = self._outline.find(self._group_at) if self._outline is not None and self._group_at is not None else None
        if group is None or self._outline is None:
            return False
        opened = self._outline.is_open(group.path)
        if keysym in {"Return", "KP_Enter", "space"}:
            self._fold(group)
        elif keysym == "Right":
            if not opened:
                self._fold(group, True)
        elif keysym == "Left":
            above = self._outline.find(group.path[:-1]) if len(group.path) > 1 else None
            if opened:
                self._fold(group, False)
            elif above is not None:
                self._go_to_group(above)
        else:
            return False
        return True

    def _render_soon(self) -> None:
        """Draw once for all the changes of one moment: each may move every group."""
        if self._late_render is None:
            self._late_render = look.later(self, self._render_late)

    def _render_late(self) -> None:
        self._late_render = None
        self._render()

    # -- drawing the headings
    def _draw_group_headings(self) -> None:
        """Lay a heading over every line on screen that is one."""
        used = 0
        grid: Any = self
        if self._outline is not None and grid._row_h and grid._head_h and grid.tree.winfo_height() > 1:
            frozen = grid._frozen_width()
            left, top = grid.tree.winfo_x() - frozen, grid.tree.winfo_y()
            width, bottom = grid.tree.winfo_width() + frozen, top + grid.tree.winfo_height()
            inline, columns, room = self._places_of_totals(frozen)
            current = self._cursor_line() if grid.focus_displayof() is grid.tree else None
            for position in range(min(grid._fit + grid._partial, self._outline.count - grid._first, len(grid._iids))):
                line = grid._first + position
                group = self._outline.at(line)
                y = top + grid._head_h + position * grid._row_h
                if not isinstance(group, Group) or y >= bottom:
                    continue
                if used == len(self._headings_drawn):
                    self._headings_drawn.append(self._make_heading())
                heading = self._headings_drawn[used]
                used += 1
                heading.line = line
                active = grid.enabled and (line == current or grid._iids[position] == grid._hover.row)
                self._draw_heading(heading, group, active, line == current, width, inline, columns, room, frozen)
                heading.put(left, y, width, min(grid._row_h, bottom - y))
        for heading in self._headings_drawn[used:]:
            heading.hide()

    def _places_of_totals(self, frozen: int) -> tuple[list[dict[str, str]], list[tuple[dict[str, str], int, int, bool]], int]:
        """Which totals stand beside the name, which under their column (left, width, whether it is frozen) and how much
        room that leaves for the name."""
        grid: Any = self
        spans = {key: (left, width, True) for key, left, width in grid._frozen_spans()}
        spans.update({key: (left + frozen, width, False) for key, left, width in grid._spans()})
        scrolled = -min((left for left, _width, fixed in spans.values() if not fixed), default=frozen) + frozen
        inline, columns, room = [], [], 0
        for item in grid._footer:
            if item["key"] not in spans:
                continue
            left, width, fixed = spans[item["key"]]
            at_rest = left if fixed else left + scrolled
            if at_rest < look.px(grid, LABEL_ROOM):
                inline.append(item)
            else:
                columns.append((item, left, width, fixed))
                room = min(room or at_rest, at_rest)
        return inline, columns, room

    def _group_text(self, group: Group) -> str:
        """The value of a group as its heading shows it."""
        if group.path[-1] is None:
            return BLANK
        text = self.view.column(group.key).display(group.value).partition("\n")[0]
        return {models.CHECKED: "Yes", models.UNCHECKED: "No"}.get(text, text)

    def _draw_heading(self, heading: _Heading, group: Group, active: bool, current: bool, width: int, inline: list[dict[str, str]],
                      columns: list[tuple[dict[str, str], int, int, bool]], room: int, frozen: int) -> None:
        grid: Any = self
        assert self._outline is not None
        palette, px = self._colours, lambda value: look.px(grid, value)
        opened, totals = self._outline.is_open(group.path), self._outline.totals(group, grid._footer)
        beside = [f"{item['label'] or self.view.column(item['key']).heading} {grid._total_text(item, totals[item['key']])}" for item in inline]
        under = tuple((grid._total_text(item, totals[item["key"]]), left, wide, fixed) for item, left, wide, fixed in columns)
        name, title = self._group_text(group), self.view.column(group.key).heading
        height = grid._row_h
        colours = tuple(palette[token] for token in ("surface", "surface_alt", "hover", "border", "text", "text_muted", "text_disabled", "accent"))
        look_now = (name, title, group.count, group.level, opened, active, current, width, height, tuple(beside), under, room, frozen, colours, grid.enabled)

        def draw(canvas: _Heading) -> list[tk.PhotoImage]:
            lit = active and look.lit(grid, palette) != palette["surface"]  # false where the style lights no row up
            back = palette["hover"] if lit else palette["surface_alt"] if group.level == 0 else look.blend(grid, palette["surface"], palette["surface_alt"], 0.5)
            ink, quiet = (palette["text"], palette["text_muted"]) if grid.enabled else (palette["text_disabled"],) * 2
            canvas.configure(background=back)
            middle, x = (height - px(1)) / 2, px(10) + group.level * px(20)
            picture = icons.image(grid, "chevron_down" if opened else "chevron_right", px(14), quiet)
            canvas.create_image(x, middle, image=picture, anchor="w")
            x += px(22)
            normal = tkfont.nametofont("TkDefaultFont", root=grid._root())
            bold = look.font(grid, weight="bold")
            count = f"{group.count:,}"
            most = (min(room, width) if room else width) - px(12)
            tail = "".join(f"   {text}" for text in beside)
            rest = most - x - normal.measure(count) - px(10)
            if normal.measure(tail) > rest / 2:
                tail = ctl.fit_text(normal, tail, max(1, rest // 2))
            rest -= normal.measure(tail)
            lead = f"{title}:"
            if normal.measure(lead) + px(6) + min(bold.measure(name), px(90)) <= rest:  # else the value alone
                canvas.create_text(x, middle, text=lead, anchor="w", font=normal, fill=quiet)
                x += normal.measure(lead) + px(6)
                rest -= normal.measure(lead) + px(6)
            shown = ctl.fit_text(bold, name, max(1, rest))
            canvas.create_text(x, middle, text=shown, anchor="w", font=bold, fill=ink)
            x += bold.measure(shown) + px(10)
            canvas.create_text(x, middle, text=count + tail, anchor="w", font=normal, fill=quiet)
            x += normal.measure(count + tail) + px(10)
            for (text, left, wide, fixed), (item, *_rest) in zip(under, columns):
                side = grid._anchor_of(item["key"])
                length = bold.measure(text)
                start = left + (wide - length - px(12) if side == "e" else px(12) if side == "w" else (wide - length) // 2)
                if start >= max(x, 0 if fixed else frozen):  # a total that is scrolled under the name is not drawn half
                    canvas.create_text(start, middle, text=text, anchor="w", font=bold, fill=ink)
            rule = palette["window"] if paint.shape_of(grid).classic else look.blend(grid, palette["border"], palette["surface"], 0.4)
            canvas.create_rectangle(0, height - px(1), width, height, width=0, fill=rule)
            if current:
                canvas.create_rectangle(0, 0, px(3), height, width=0, fill=palette["accent"])
            return [picture]

        heading.show(look_now, draw)

    def _make_heading(self) -> _Heading:
        grid: Any = self
        heading = _Heading(grid)
        tk.Misc.lift(heading, grid._frozen_edge or grid.tree)  # under the round corners; a canvas has its own lift
        look_up: Callable[[], Group | int | None] = lambda: (  # noqa: E731
            self._outline.at(heading.line) if self._outline is not None and 0 <= heading.line < self._outline.count else None)

        def pressed(_event: tk.Event) -> str:
            grid._close_editor(True)
            grid.tree.focus_set()
            group = look_up()
            if grid.enabled and isinstance(group, Group):
                self._press_group(group)
            return "break"

        heading.bind("<Button-1>", pressed)
        heading.bind("<Double-1>", lambda _event: "break")  # the first press has opened or closed it
        heading.bind("<Motion>", lambda event: grid._hover.at(event.y + heading.winfo_y() - grid.tree.winfo_y()))
        heading.bind("<Leave>", lambda _event: grid._hover.at(None))
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            heading.bind(sequence, grid._wheel)
        heading.bind("<Shift-MouseWheel>", grid._hwheel)
        return heading


__all__ = ["Group", "GroupTools", "Outline"]
