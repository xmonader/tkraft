"""Containers that place their children, and anchors (standard library only). They draw nothing of their own.

``FlowPanel``    children in a row that wraps to the next line, or in a column that wraps to the next column.
``UniformGrid``  every child in a cell of the same size, in a fixed number of columns or as many as fit.
``FormLayout``   rows of label and field with the labels in one column, help and error text under a field, a mark
                 for required fields and section headings. Narrower than ``narrow`` it puts each label above its field.
``anchor``       keeps a widget at given distances from the edges of its parent, as anchors do in WinForms.

Make each child with the container as its master, then ``add`` it. ``hide`` takes a child out of the layout and
``show`` brings it back to the same position, ``remove`` forgets it, and a destroyed child leaves by itself.
``items()`` lists the children in order, which is also the order that Tab takes. A container sends
``<<Reflowed>>`` when the arrangement changes. Gaps and thresholds are design pixels and follow the display
scale; ``width`` and ``height`` are screen pixels.

    bar = layouts.FlowPanel(window, gap=8, align="end")
    for text in ("Cancel", "Save"):
        bar.add(press.Button(bar, text))
    bar.pack(fill="x")
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk
from typing import Any, TypeVar

from . import look as look
from . import overlay as overlay

__all__ = ["FlowPanel", "UniformGrid", "FormLayout", "FormRow", "Anchor", "anchor"]

ALIGNMENTS = ("start", "center", "end")
DIRECTIONS = ("row", "column")
PREFERRED = 480  # design pixels: the longest line a FlowPanel asks for when it is given no size
W = TypeVar("W", bound=tk.Widget)


def _whole(name: str, value: Any, least: int = 0) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < least:
        raise ValueError(f"{name} must be a whole number of at least {least}, not {value!r}")
    return value


def _one_of(name: str, value: Any, choices: tuple[str, ...]) -> str:
    if value not in choices:
        raise ValueError(f"{name} must be one of {', '.join(choices)}, not {value!r}")
    return str(value)


def _lines(sizes: list[tuple[int, int]], room: int, gap: int) -> list[list[int]]:
    """Which items go on which line: ``sizes`` are (along, across). A line holds at least one item."""
    lines: list[list[int]] = []
    used = 0
    for index, (along, _) in enumerate(sizes):
        if lines and used + gap + along <= room:
            lines[-1].append(index)
            used += gap + along
        else:
            lines.append([index])
            used = along
    return lines


def _flow(sizes: list[tuple[int, int]], room: int, gap: int, line_gap: int, align: str) -> tuple[list[tuple[int, int]], int]:
    """The (along, across) position of every item and the space all lines take across."""
    spots = [(0, 0)] * len(sizes)
    across = 0
    for number, line in enumerate(_lines(sizes, room, gap)):
        across += line_gap if number else 0
        thick = max(sizes[index][1] for index in line)
        spare = max(0, room - sum(sizes[index][0] for index in line) - gap * (len(line) - 1))
        along = {"start": 0, "center": spare // 2, "end": spare}[align]
        for index in line:
            spots[index] = (along, across + (thick - sizes[index][1]) // 2)
            along += sizes[index][0] + gap
        across += thick
    return spots, across


class _Layout(tk.Frame):
    """What the containers share: the list of children, what is hidden, the colour and the delayed arranging."""

    def __init__(self, master: tk.Misc, **options: Any) -> None:
        options.setdefault("borderwidth", 0)
        options.setdefault("highlightthickness", 0)
        super().__init__(master, **options)
        self._items: list[tk.Widget] = []
        self._hidden: set[tk.Widget] = set()
        self._bindings: dict[tk.Widget, list[tuple[str, str]]] = {}
        self._pending = False
        self._size = (0, 0)
        self._shape: Any = None  # the arrangement last reported
        self._ground = overlay.Ground(self, chosen="background" in options or "bg" in options, repaint=self._restyle)
        look.follow(self, self._restyle)
        self.bind("<Configure>", self._resized, add="+")
        self._restyle()

    # -- children ------------------------------------------------------------------------------------

    def items(self) -> list[tk.Widget]:
        """The children in the layout, hidden ones too, in their order."""
        return list(self._items)

    def _check_new(self, widget: Any, before: tk.Widget | None) -> None:
        if not isinstance(widget, tk.Widget):
            raise TypeError(f"a layout takes a widget, not {widget!r}")
        if widget.master is not self or isinstance(widget, tk.Toplevel):
            raise ValueError(f"the widget {widget} must be a child of {self}")
        if widget in self._items:
            raise ValueError(f"the widget {widget} is already in the layout")
        if before is not None:
            self._check_held(before)

    def _check_held(self, widget: Any) -> None:
        if widget not in self._items:
            raise ValueError(f"the widget {widget} is not in the layout")

    def _insert(self, widget: tk.Widget, before: tk.Widget | None) -> None:
        self._items.insert(len(self._items) if before is None else self._items.index(before), widget)
        self._bindings[widget] = [
            (sequence, widget.bind(sequence, handler, add="+"))
            for sequence, handler in (("<Destroy>", self._child_gone), ("<Configure>", self._child_sized))
        ]
        self._spread(widget, {str(tk.Misc.configure(self, "background")[3]), str(self.cget("background"))})
        for item in self._items:  # Tab follows the stacking order
            tk.Misc.tkraise(item)
        self._schedule()

    def remove(self, widget: tk.Widget) -> None:
        """Take a child out of the layout. The widget itself stays alive."""
        self._check_held(widget)
        for sequence, identifier in self._bindings.pop(widget):
            look.unbind(widget, sequence, identifier)
        self._unplace(widget)
        self._drop(widget)

    def hide(self, widget: tk.Widget) -> None:
        self._check_held(widget)
        if widget not in self._hidden:
            self._hidden.add(widget)
            self._unplace(widget)
            self._schedule()

    def show(self, widget: tk.Widget) -> None:
        self._check_held(widget)
        if widget in self._hidden:
            self._hidden.discard(widget)
            self._schedule()

    def _visible(self) -> list[tk.Widget]:
        return [item for item in self._items if item not in self._hidden]

    def _drop(self, widget: tk.Widget) -> None:
        self._items.remove(widget)
        self._hidden.discard(widget)
        self._schedule()

    def _child_gone(self, event: tk.Event) -> None:
        if event.widget in self._items:
            self._bindings.pop(event.widget, None)  # type: ignore[call-overload]
            self._drop(event.widget)  # type: ignore[arg-type]

    def _child_sized(self, event: tk.Event) -> None:
        if event.widget in self._items:
            self._schedule()

    # -- arranging -----------------------------------------------------------------------------------

    def _schedule(self) -> None:
        if not self._pending and look.alive(self):
            self._pending = True
            look.later(self, self.refresh)

    def refresh(self) -> None:
        """Arrange now. Needed only to read positions before Tk is idle, or after a change no event reports."""
        self._pending = False
        self.update_idletasks()
        if look.alive(self):  # a callback run just now may have destroyed the container
            self._arrange()

    def _resized(self, event: tk.Event) -> None:
        if event.widget is self and (event.width, event.height) != self._size:
            self._size = (event.width, event.height)
            self._arrange()  # at once, so that nothing is drawn at the old positions first

    def _report(self, shape: Any) -> None:
        if shape != self._shape:
            self._shape = shape
            self.event_generate("<<Reflowed>>")

    def _restyle(self) -> None:
        before = {str(tk.Misc.configure(self, "background")[3]), self._ground._last, str(self.cget("background"))}
        self._ground.paint()
        for item in self._items:
            self._spread(item, before)

    def _spread(self, widget: tk.Widget, before: set[str]) -> None:
        self._ground._spread(widget, str(self.cget("background")), before)

    def _arrange(self) -> None:
        raise NotImplementedError

    def _unplace(self, widget: tk.Widget) -> None:
        raise NotImplementedError


class FlowPanel(_Layout):
    """Children side by side that wrap when the room runs out. In ``direction="column"`` they run downwards and wrap
    into further columns. ``align`` moves each line to the start, the centre or the end."""

    def __init__(
        self,
        master: tk.Misc,
        direction: str = "row",
        align: str = "start",
        gap: int = 8,
        line_gap: int | None = None,
        width: int | None = None,
        height: int | None = None,
        **options: Any,
    ) -> None:
        self._direction = _one_of("direction", direction, DIRECTIONS)
        self._align = _one_of("align", align, ALIGNMENTS)
        self._gap = _whole("gap", gap)
        self._line_gap = None if line_gap is None else _whole("line_gap", line_gap)
        self._fixed = {
            "width": None if width is None else _whole("width", width, 1),
            "height": None if height is None else _whole("height", height, 1),
        }
        super().__init__(master, **options)

    def add(self, widget: W, before: tk.Widget | None = None) -> W:
        self._check_new(widget, before)
        self._insert(widget, before)
        return widget

    @property
    def direction(self) -> str:
        return self._direction

    @direction.setter
    def direction(self, direction: str) -> None:
        self._direction = _one_of("direction", direction, DIRECTIONS)
        self._schedule()

    @property
    def align(self) -> str:
        return self._align

    @align.setter
    def align(self, align: str) -> None:
        self._align = _one_of("align", align, ALIGNMENTS)
        self._schedule()

    @property
    def gap(self) -> int:
        return self._gap

    @gap.setter
    def gap(self, gap: int) -> None:
        self._gap = _whole("gap", gap)
        self._schedule()

    def _sizes(self) -> list[tuple[int, int]]:
        sizes = [(item.winfo_reqwidth(), item.winfo_reqheight()) for item in self._visible()]
        return sizes if self._direction == "row" else [(high, wide) for wide, high in sizes]

    def _gaps(self) -> tuple[int, int]:
        gap = look.px(self, self._gap)
        return gap, gap if self._line_gap is None else look.px(self, self._line_gap)

    def _across(self, room: int) -> int:
        return _flow(self._sizes(), room, *self._gaps(), self._align)[1]

    def height_for_width(self, width: int) -> int:
        """The height the children need in a row panel ``width`` pixels wide."""
        if self._direction != "row":
            raise ValueError("height_for_width is for direction 'row'")
        self.update_idletasks()
        return self._across(width)

    def width_for_height(self, height: int) -> int:
        """The width the children need in a column panel ``height`` pixels high."""
        if self._direction != "column":
            raise ValueError("width_for_height is for direction 'column'")
        self.update_idletasks()
        return self._across(height)

    def _arrange(self) -> None:
        row = self._direction == "row"
        sizes, (gap, line_gap) = self._sizes(), self._gaps()
        main, cross = ("width", "height") if row else ("height", "width")
        line = sum(along for along, _ in sizes) + gap * max(0, len(sizes) - 1)
        longest = max((along for along, _ in sizes), default=0)
        wanted = self._fixed[main] or min(line, max(look.px(self, PREFERRED), longest))
        actual = self.winfo_width() if row else self.winfo_height()
        room = actual if self.winfo_ismapped() and actual > 1 else wanted
        spots, across = _flow(sizes, room, gap, line_gap, self._align)
        for item, (along, side) in zip(self._visible(), spots):
            x, y = (along, side) if row else (side, along)
            placed = item.place_info() if item.winfo_manager() == "place" else {}
            if (str(placed.get("x")), str(placed.get("y"))) != (str(x), str(y)):
                item.place(x=x, y=y)
        self.configure(**{main: max(1, wanted), cross: max(1, self._fixed[cross] or across)})
        self._report((row, tuple(spots)))

    def _unplace(self, widget: tk.Widget) -> None:
        widget.place_forget()


class _Gridded(_Layout):
    """A container that lays its children out with grid inside an inner frame. The inner frame has the width of the
    container and its own natural height, so a child that grows is noticed through the frame's ``<Configure>``."""

    def __init__(self, master: tk.Misc, **options: Any) -> None:
        super().__init__(master, **options)
        self._trim = 0  # pixels of the inner height that are only spacing
        self._inner = tk.Frame(self, borderwidth=0, highlightthickness=0)
        self._inner.place(x=0, y=0, relwidth=1)
        self._inner.bind("<Configure>", lambda _event: self._fit_height(), add="+")
        self._restyle()

    def _restyle(self) -> None:
        super()._restyle()
        if hasattr(self, "_inner"):
            self._inner.configure(background=str(self.cget("background")))

    def _fit_height(self) -> None:
        self.configure(height=max(1, self._inner.winfo_reqheight() - self._trim))

    def refresh(self) -> None:
        super().refresh()
        if not look.alive(self):
            return
        self.update_idletasks()
        if look.alive(self):
            self._fit_height()

    def destroy(self) -> None:
        # a child's <Map> can destroy the container while grid is still placing the children, and Tk may then crash.
        # Taking the children out of grid first stops that.
        if look.alive(self._inner):
            for child in self._inner.grid_slaves():
                child.grid_forget()
        super().destroy()

    def _width_now(self, wanted: int) -> int:
        return self.winfo_width() if self.winfo_ismapped() and self.winfo_width() > 1 else wanted

    def _unplace(self, widget: tk.Widget) -> None:
        widget.grid_forget()


class UniformGrid(_Gridded):
    """Cells of one size, filled row by row. Give ``columns``, or ``min_width`` (design pixels, 160 when neither is
    given) to get as many columns as fit. A cell is never narrower than the widest child."""

    def __init__(
        self,
        master: tk.Misc,
        columns: int | None = None,
        min_width: int | None = None,
        gap: int = 8,
        width: int | None = None,
        **options: Any,
    ) -> None:
        if columns is not None and min_width is not None:
            raise ValueError(f"give columns or min_width, not both (columns={columns!r}, min_width={min_width!r})")
        self._columns = None if columns is None else _whole("columns", columns, 1)
        self._min_width = _whole("min_width", 160 if min_width is None else min_width, 1)
        self._gap = _whole("gap", gap)
        self._width = None if width is None else _whole("width", width, 1)
        self.column_count = self._columns or 1  # the columns in use now
        self._used = (0, 0)  # columns and rows that carry grid settings
        super().__init__(master, **options)

    def add(self, widget: W, before: tk.Widget | None = None) -> W:
        self._check_new(widget, before)
        self._insert(widget, before)
        return widget

    @property
    def columns(self) -> int | None:
        return self._columns

    @columns.setter
    def columns(self, columns: int | None) -> None:
        self._columns = None if columns is None else _whole("columns", columns, 1)
        self._schedule()

    def _arrange(self) -> None:
        items = self._visible()
        gap = look.px(self, self._gap)
        left, top = gap // 2, gap // 2
        widest = max((item.winfo_reqwidth() for item in items), default=0)
        cell = widest if self._columns else max(look.px(self, self._min_width), widest)
        shown = self._columns or max(1, min(3, len(items)))
        wanted = self._width or max(1, shown * cell + (shown - 1) * gap)
        count = self._columns or max(1, (self._width_now(wanted) + gap) // (cell + gap))
        rows = (len(items) + count - 1) // count
        self.column_count = count
        self._trim = gap
        # half the gap on every side of every cell keeps the cells equal; the inner frame hangs out by those halves
        self._inner.place_configure(x=-left, y=-top, width=gap)
        for column in range(max(count, self._used[0])):
            used = column < count
            self._inner.columnconfigure(column, weight=int(used), uniform="cell" if used else "")
        for row in range(max(rows, self._used[1])):
            used = row < rows
            self._inner.rowconfigure(row, weight=int(used), uniform="cell" if used else "")
        self._used = (count, rows)
        for index, item in enumerate(items):
            item.grid(in_=self._inner, row=index // count, column=index % count, sticky="nsew",
                      padx=(left, gap - left), pady=(top, gap - top))
        if not items:
            self._inner.configure(width=1, height=1)
        self.configure(width=wanted)
        if not items:
            self.configure(height=1)
        self._report((count, len(items)))


@dataclass(eq=False)
class FormRow:
    """The widgets FormLayout made for one field or section heading. ``label`` is the caption."""

    label: tk.Label
    field: tk.Widget | None = None  # None for a section heading
    mark: tk.Label | None = None
    help: tk.Label | None = None
    error: tk.Label | None = None
    rule: ttk.Separator | None = None
    stretch: bool = True
    required: bool = False
    lit: bool = False  # the layout turned on the field's ``invalid`` outline

    def made(self) -> list[tk.Widget]:
        return [widget for widget in (self.label, self.mark, self.help, self.error, self.rule) if widget is not None]


class FormLayout(look.StateOption, _Gridded):
    """Labels in one column and fields beside them. ``narrow`` is the width in design pixels below which each label
    goes above its field (0 never does). ``state="disabled"`` greys the labels and disables the fields; fields that
    were disabled before stay disabled when the form is enabled again."""

    def __init__(
        self,
        master: tk.Misc,
        narrow: int = 360,
        gap: int = 8,
        label_gap: int = 12,
        width: int | None = None,
        state: str = "normal",
        **options: Any,
    ) -> None:
        self._narrow_below = _whole("narrow", narrow)
        self._gap, self._label_gap = _whole("gap", gap), _whole("label_gap", label_gap)
        self._width = None if width is None else _whole("width", width, 1)
        self._check_state(state)
        self._rows: dict[tk.Widget, FormRow] = {}
        self._was: dict[tk.Widget, Any] = {}  # the fields the form disabled
        self.narrow = False
        super().__init__(master, **options)
        self._init_state(state)

    # -- rows ----------------------------------------------------------------------------------------

    def add(
        self,
        label: str,
        field: W,
        help: str = "",
        error: str = "",
        required: bool = False,
        stretch: bool = True,
        before: tk.Widget | None = None,
    ) -> W:
        """A row of ``label`` and ``field``. ``stretch=False`` leaves the field at its own width."""
        if not isinstance(label, str):
            raise TypeError(f"label must be a string, not {label!r}")
        self._check_new(field, before)
        row = FormRow(
            label=self._text(label), field=field, mark=self._text("*"), help=self._text(str(help)),
            error=self._text(str(error)), stretch=bool(stretch), required=bool(required),
        )
        row.label.bind("<Button-1>", lambda _event: field.focus_set() if self.enabled else None)
        self._rows[field] = row
        self._insert(field, before)
        self._light(row)
        self._apply_enabled()
        return field

    def section(self, title: str, before: tk.Widget | None = None) -> tk.Label:
        """A heading over the rows that follow. The label returned stands for it in ``hide`` and ``remove``."""
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"title must be a string that is not empty, not {title!r}")
        if before is not None:
            self._check_held(before)
        heading = tk.Label(self, text=title, anchor="w", borderwidth=0, padx=0, pady=0, font=look.font(self, weight="bold"))
        self._rows[heading] = FormRow(label=heading, rule=ttk.Separator(self, orient="horizontal"))
        self._insert(heading, before)
        self._apply_enabled()
        return heading

    def _text(self, text: str) -> tk.Label:
        return tk.Label(self, text=text, anchor="w", justify="left", borderwidth=0, padx=0, pady=0)

    def row_of(self, field: tk.Widget) -> FormRow:
        self._check_held(field)
        return self._rows[field]

    def _field_row(self, field: tk.Widget) -> FormRow:
        row = self.row_of(field)
        if row.field is None:
            raise ValueError(f"the widget {field} is a section heading, not a field")
        return row

    def set_error(self, field: tk.Widget, text: str) -> None:
        """Show ``text`` under the field in the danger colour; an empty text takes it away."""
        row = self._field_row(field)
        row.error.configure(text=str(text))  # type: ignore[union-attr]
        self._light(row)
        self._schedule()

    def set_help(self, field: tk.Widget, text: str) -> None:
        self._field_row(field).help.configure(text=str(text))  # type: ignore[union-attr]
        self._schedule()

    def set_required(self, field: tk.Widget, required: bool) -> None:
        self._field_row(field).required = bool(required)
        self._schedule()

    def _light(self, row: FormRow) -> None:
        """Turn the red outline of a field that has one on and off with its error text."""
        wrong = bool(row.error.cget("text"))  # type: ignore[union-attr]
        if isinstance(getattr(type(row.field), "invalid", None), property) and (wrong or row.lit):
            row.field.invalid = wrong  # type: ignore[union-attr]
            row.lit = wrong

    def _drop(self, widget: tk.Widget) -> None:
        row = self._rows.pop(widget)
        self._was.pop(widget, None)
        for made in row.made():
            if made is not widget and look.alive(made):
                made.destroy()
        if row.field is None and look.alive(widget):
            widget.destroy()
        super()._drop(widget)

    def remove(self, widget: tk.Widget) -> None:
        self._check_held(widget)
        if widget in self._was:
            self._enable(widget)
        super().remove(widget)

    def _unplace(self, widget: tk.Widget) -> None:
        widget.grid_forget()
        for made in self._rows[widget].made():
            made.place_forget() if made is self._rows[widget].mark else made.grid_forget()

    # -- state and colour ----------------------------------------------------------------------------

    def _apply_enabled(self) -> None:
        for field, row in self._rows.items():
            if row.field is None:
                continue
            if not self.enabled and field not in self._was:
                if callable(getattr(field, "set_enabled", None)):
                    if getattr(field, "enabled", True):
                        self._was[field] = True
                        field.set_enabled(False)  # type: ignore[attr-defined]
                elif "state" in field.keys() and str(field.cget("state")) != "disabled":
                    self._was[field] = str(field.cget("state"))
                    field.configure(state="disabled")  # type: ignore[call-arg]
            elif self.enabled and field in self._was:
                self._enable(field)
        self._colour()

    def _enable(self, field: tk.Widget) -> None:
        was = self._was.pop(field)
        if was is True:
            field.set_enabled(True)  # type: ignore[attr-defined]
        else:
            field.configure(state=was)  # type: ignore[call-arg]

    def _restyle(self) -> None:
        super()._restyle()
        if hasattr(self, "_rows"):
            self._colour()

    def _colour(self) -> None:
        palette = look.colours(self)
        back = str(self.cget("background"))
        for row in self._rows.values():
            inks = ((row.label, "text"), (row.mark, "danger"), (row.help, "text_muted"), (row.error, "danger"))
            for made, ink in inks:
                if made is not None:
                    made.configure(background=back, foreground=palette[ink if self.enabled else "text_disabled"])

    # -- arranging -----------------------------------------------------------------------------------

    def _arrange(self) -> None:
        rows = [self._rows[item] for item in self._visible()]
        fields = [row for row in rows if row.field is not None]
        gap = look.px(self, self._gap)
        mark = max((row.mark.winfo_reqwidth() for row in fields if row.required), default=0)  # type: ignore[union-attr]
        space = look.px(self, self._label_gap) + (mark + 2 if mark else 0)
        for row in fields:
            row.label.configure(wraplength=0)  # measure each label on one line
        names = max((row.label.winfo_reqwidth() for row in fields), default=0)
        wide = max((row.field.winfo_reqwidth() for row in fields), default=0)  # type: ignore[union-attr]
        wanted = self._width or max(1, names + space + wide)
        width = self._width_now(wanted)
        self.narrow = width < look.px(self, self._narrow_below)
        column = 0 if self.narrow else 1
        # long labels wrap: beside a field they get half the width, or more when the widest field leaves it free
        cap = max(1, width if self.narrow else (width - space) // 2, 0 if self.narrow else width - space - wide)
        for row in fields:
            row.label.configure(wraplength=cap)
        names = min(names, cap)
        room = max(1, width if self.narrow else width - names - space)
        self._inner.columnconfigure(0, weight=int(self.narrow))
        self._inner.columnconfigure(1, weight=int(not self.narrow))
        line = 0
        for number, row in enumerate(rows):
            above = gap if number else 0
            if row.field is None:
                above *= 2
                row.label.grid(in_=self._inner, row=line, column=0, columnspan=2, sticky="w", padx=0, pady=(above, 0))
                row.rule.grid(in_=self._inner, row=line + 1, column=0, columnspan=2, sticky="ew",  # type: ignore[union-attr]
                              pady=(look.px(self, 4), 0))
                line += 2
                continue
            field = row.field
            high = min(field.winfo_reqheight(), look.px(self, 34))
            drop = 0 if self.narrow else max(0, (high - row.label.winfo_reqheight()) // 2)
            row.label.grid(in_=self._inner, row=line, column=0, columnspan=1, sticky="nw",
                           padx=(0, 0 if self.narrow else space), pady=(above + drop, 0))
            if row.required:
                row.mark.place(in_=row.label, relx=1.0, x=2, y=0)  # type: ignore[union-attr]
                tk.Misc.tkraise(row.mark)  # type: ignore[arg-type]
            else:
                row.mark.place_forget()  # type: ignore[union-attr]
            line += int(self.narrow)
            field.grid(in_=self._inner, row=line, column=column, columnspan=1, sticky="ew" if row.stretch else "w",
                       pady=(look.px(self, 4) if self.narrow else above, 0))
            for made in (row.help, row.error):
                if made.cget("text"):  # type: ignore[union-attr]
                    line += 1
                    made.configure(wraplength=room)  # type: ignore[union-attr]
                    made.grid(in_=self._inner, row=line, column=column, sticky="w",  # type: ignore[union-attr]
                              pady=(look.px(self, 2), 0))
                else:
                    made.grid_forget()  # type: ignore[union-attr]
            line += 1
        if not rows:
            self._inner.configure(width=1, height=1)
            self.configure(height=1)
        self.configure(width=wanted)
        self._report((self.narrow, len(rows), tuple(bool(row.error and row.error.cget("text")) for row in rows)))


class Anchor:
    """A widget held at fixed distances from the edges of its parent. Made by ``anchor``. It uses ``place``, so Tk
    keeps the distances when the parent is resized; the parent does not grow to fit what is placed in it."""

    SIDES = ("left", "top", "right", "bottom")

    def __init__(self, widget: tk.Widget, distances: dict[str, int | None]) -> None:
        if not isinstance(widget, tk.Widget) or isinstance(widget, tk.Toplevel):
            raise ValueError(f"anchor takes a widget inside a window, not the window {widget!r}")
        self.widget = widget
        self.distances: dict[str, int | None] = dict.fromkeys(self.SIDES)
        self.hidden = False
        self.set(**distances)

    def set(self, **distances: int | None) -> None:
        """Replace all four distances; a side that is not given is no longer held."""
        unknown = [side for side in distances if side not in self.SIDES]
        if unknown:
            raise TypeError(f"anchor has no side {', '.join(unknown)}")
        for side, value in distances.items():
            if value is not None:
                _whole(side, value)
        if all(value is None for value in distances.values()):
            raise ValueError("give at least one of left, top, right and bottom")
        self.distances = {side: distances.get(side) for side in self.SIDES}
        if not self.hidden:
            self._place()

    def _axis(self, low: str, high: str, place: str, size: str, ends: tuple[str, str]) -> tuple[dict[str, Any], str]:
        before, after = self.distances[low], self.distances[high]
        first = None if before is None else look.px(self.widget, before)
        last = None if after is None else look.px(self.widget, after)
        if first is not None and last is not None:
            return {place: first, f"rel{size}": 1.0, size: -(first + last)}, ends[0]
        if first is not None:
            return {place: first}, ends[0]
        if last is not None:
            return {f"rel{place}": 1.0, place: -last}, ends[1]
        return {f"rel{place}": 0.5}, ""  # held on neither side: it stays in the middle

    def _place(self) -> None:
        across, east = self._axis("left", "right", "x", "width", ("w", "e"))
        down, north = self._axis("top", "bottom", "y", "height", ("n", "s"))
        self.widget.place_forget()  # place keeps the options it had
        self.widget.place(anchor=(north + east) or "center", **across, **down)

    def hide(self) -> None:
        self.hidden = True
        self.widget.place_forget()

    def show(self) -> None:
        self.hidden = False
        self._place()


def anchor(
    widget: tk.Widget,
    left: int | None = None,
    top: int | None = None,
    right: int | None = None,
    bottom: int | None = None,
) -> Anchor:
    """Keep ``widget`` the given design pixels away from the edges of its parent. Both sides of an axis stretch it,
    one side holds it at its own size, none centres it on that axis."""
    return Anchor(widget, {"left": left, "top": top, "right": right, "bottom": bottom})
