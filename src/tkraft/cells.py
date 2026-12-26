"""What the grid, the trees and the lists share: the panel around the rows, the row under the pointer, check
boxes in cells and the editor that is put over one cell. Standard library only.

``CellEditor`` reads what was typed or picked, turns it into the column's type, checks the column's
rules (``Column.check``, the rules of batch 6) and asks the owner to accept it. A value that is not
accepted keeps the editor open with the reason under it. Enter accepts, Escape cancels, Tab accepts and
asks the owner to move to the next cell, Shift+Tab to the previous one. Leaving the cell accepts a value
that is good and cancels one that is not. Text that was not changed is never written back: the cell shows
the value as formatted, which may have fewer digits than the value.

The editor is a text entry, a drop-down list of the column's choices, or a date field, by the column's
``editor_kind``. A check box has no editor: the grid toggles it.
"""

from __future__ import annotations

import numbers as numbers_api
import tkinter as tk
from collections.abc import Callable, Iterable
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import look as look
from . import model as models
from . import paint as paint
from . import pickers as pickers

EDGE, CAP = 2, 6  # how far the rows stay from the sides and from the round corners of their panel, in design pixels
WHEEL = ("<MouseWheel>", "<Button-4>", "<Button-5>")


def anchor_for(column: models.Column, values: Iterable[Any]) -> str:
    """The side a column's text stands at. A column without a type or alignment whose first ``values`` are all
    numbers is lined up at the right like a number column."""
    if column.type != "text" or column.align:
        return column.anchor
    known = [value for value in values if value is not None]
    numbers = bool(known) and all(isinstance(value, numbers_api.Number) and not isinstance(value, bool) for value in known)
    return "e" if numbers else column.anchor


def rows_in_view(tree: ttk.Treeview, height: int) -> list[str]:
    """The rows that show in the top ``height`` pixels of a tree, top to bottom. Tk counts rows from the start of the
    tree to say where one is, so only the first is asked for; the others follow it."""
    call, path = tree.tk.call, tree._w  # type: ignore[attr-defined]
    first, box = "", None
    for y in range(0, height, 8):
        found = str(call(path, "identify", "row", 1, y))
        if found and found != first:  # at the headings Tk names a row that is scrolled away: it has no box
            first, box = found, call(path, "bbox", found)
            if box:
                break
    if not box:
        return []
    rows, y, step = [first], int(box[1]) + int(box[3]), int(box[3])
    while y < height:
        row = _row_below(tree, rows[-1])
        if not row:
            break
        rows.append(row)
        y += step
    return rows


def _row_below(tree: ttk.Treeview, iid: str) -> str:
    call, path = tree.tk.call, tree._w  # type: ignore[attr-defined]
    if tree.tk.getboolean(call(path, "item", iid, "-open")):
        children = tree.tk.splitlist(call(path, "children", iid))
        if children:
            return str(children[0])
    while iid:
        below = str(call(path, "next", iid))
        if below:
            return below
        iid = str(call(path, "parent", iid))
    return ""


def cap(widget: tk.Misc) -> int:
    """The room above and below the rows of a panel, in pixels: a classic style has no round corners to stay clear of."""
    return look.px(widget, EDGE if paint.shape_of(widget).classic else CAP)


class Cuts:
    """Cuts texts with an ellipsis to a width. Most texts are so short that there is nothing to measure, and what
    was measured is remembered."""

    def __init__(self, widget: tk.Misc) -> None:
        self._font = tkfont.nametofont("TkDefaultFont", root=widget._root())
        self._cuts: dict[tuple[str, int], str] = {}
        self._widest = 1
        self.reset()

    def reset(self) -> None:
        """The font may have changed."""
        self._cuts.clear()
        self._widest = max(self._font.measure("W"), self._font.measure("\u2014"), 1)

    def cut(self, text: str, room: int) -> str:
        if room <= 0 or len(text) * self._widest <= room:
            return text
        found = self._cuts.get((text, room))
        if found is None:
            if len(self._cuts) > 5000:
                self._cuts.clear()
            found = self._cuts[text, room] = ctl.fit_text(self._font, text.partition("\n")[0], room)
        return found


class Panel(tk.Frame):
    """The rounded surface behind a table, tree or list. It gets the focus outline while the
    rows have the keyboard, and shows a line of text in the middle while there are no rows."""

    body: tk.Misc  # the widget with the rows
    empty_text = "No rows"

    def _init_panel(self, background: str = "", radius: int = 12, outlined: bool = True) -> None:
        self._override: dict[str, str] | None = None
        self._outlined = outlined
        self._own_background = background
        self._backing = look.Backing(self, radius=radius)
        self._radius = radius
        self._corners: list[tk.Label] = []
        self._corner_look: tuple[str, ...] = ()
        self._empty_label: tk.Label | None = None

    def palette(self) -> dict[str, str]:
        """The colours in use: those handed in, else the theme's."""
        palette = look.colours(self, self._override)
        if self._own_background:
            palette["surface"] = self._own_background
        given = self._override
        if given is not None or self._own_background:  # a few colours were chosen: make the soft ones match them
            for name, other, amount in (("accent_soft", "accent", 0.16), ("hover", "text", 0.05)):
                if name not in (given or {}):
                    palette[name] = look.blend(self, palette["surface"], palette[other], amount)
        return palette

    _row_look: tuple[int, str, int] | None = None  # what the style of the rows was made with
    _rows_focused = False

    def _row_style(self, palette: dict[str, str], height: int, rows: str = "ruled", below: int = 0) -> str:
        """The Treeview style of the rows. A classic style has one more for the view without the keyboard, where a
        chosen row is grey: ``_paint_panel`` changes between the two."""
        self._row_look = (height, rows, below)
        return look.tree_style(self, palette, height, rows, below, self._rows_focused)

    def _row_trees(self) -> list[tk.Misc]:
        """The Treeviews that show the rows."""
        return [self.body]

    def chosen(self, palette: dict[str, str]) -> tuple[str, str]:
        """The background and text colour of a chosen row now; see ``look.chosen``."""
        return look.chosen(self, palette, self._rows_focused)

    def _paint_panel(self, focused: bool = False) -> None:
        palette = self.palette()
        if bool(focused) != self._rows_focused:
            self._rows_focused = bool(focused)
            if self._row_look is not None and paint.shape_of(self).classic:
                name = look.tree_style(self, palette, *self._row_look, self._rows_focused)
                for tree in self._row_trees():
                    tree.configure(style=name)  # type: ignore[call-arg]
                self._rows_recoloured()
        tk.Frame.configure(self, background=palette["surface"], highlightthickness=0)
        # In a classic style the colour of the chosen row says that the view has the keyboard, and the edge stays as it is.
        edge = look.field_edge(self, palette, focused and not paint.shape_of(self).classic) if self._outlined else ("", 1)
        self._backing.paint(palette["surface"], *edge)
        if self._outlined:
            self._paint_corners(palette["surface"], *edge)
        if self._empty_label is not None:
            self._empty_label.configure(background=palette["surface"], foreground=palette["text_muted"])

    def _rows_recoloured(self) -> None:
        """The chosen rows changed their colour with the keyboard focus: what is drawn over them follows."""

    def _paint_corners(self, fill: str, border: str, width: float) -> None:
        """The rows reach so close to the edge that they would cover part of the round corners: those go on top."""
        if paint.shape_of(self).classic:  # the corners are square, and the edge of two tones is not covered
            for label in self._corners:
                label.place_forget()
            self._corner_look = ()
            return
        outside = look.behind(self)
        if self._corner_look == (fill, border, str(width), outside):
            return
        self._corner_look = (fill, border, str(width), outside)
        radius = look.px(self, self._radius)
        full, part = 2 * radius + 4, max(1, radius - look.px(self, 2))
        box = paint.box(self, full, full, radius, fill, border, width)
        for number, (right, down) in enumerate(((0, 0), (1, 0), (0, 1), (1, 1))):
            if number == len(self._corners):
                self._corners.append(tk.Label(self, borderwidth=0, highlightthickness=0, padx=0, pady=0, takefocus=0))
            label, x, y = self._corners[number], right * (full - part), down * (full - part)
            picture = tk.PhotoImage(master=self, width=part, height=part)
            self.tk.call(picture, "copy", box, "-from", x, y, x + part, y + part)
            label.configure(image=picture, background=outside)
            label.picture = picture  # type: ignore[attr-defined]  # Tk does not keep it
            label.place(relx=right, rely=down, anchor=("nw", "ne", "sw", "se")[number])
            label.lift()

    def _watch_focus(self, widget: tk.Misc) -> None:
        widget.bind("<FocusIn>", lambda _e: self._paint_panel(True), add="+")
        widget.bind("<FocusOut>", lambda _e: self._paint_panel(False), add="+")

    def _show_empty(self, text: str, rely: float = 0.5) -> None:
        """Show ``text`` over the rows; an empty text removes it."""
        if not text:
            if self._empty_label is not None:
                self._empty_label.place_forget()
            return
        if self._empty_label is None:
            self._empty_label = tk.Label(self, borderwidth=0, font=look.font(self))
        palette = self.palette()
        self._empty_label.configure(text=text, background=palette["surface"], foreground=palette["text_muted"])
        self._empty_label.place(in_=self.body, relx=0.5, rely=rely, anchor="center")
        self._empty_label.lift()


class Hover:
    """Keeps the tag ``hover`` on the row under the pointer of a Treeview. More ``trees`` that show other columns of the
    same items side by side are marked along with it."""

    def __init__(self, tree: ttk.Treeview, enabled: Callable[[], bool], moved: Callable[[], None] | None = None) -> None:
        self.tree, self.enabled, self.moved = tree, enabled, moved
        self.trees = [tree]
        self.row = ""
        self._y: int | None = None
        self.listen(tree)

    def listen(self, tree: ttk.Treeview) -> None:
        """Follow the pointer over a tree."""
        tree.bind("<Motion>", lambda event: self.at(event.y), add="+")
        tree.bind("<Leave>", lambda _event: self.at(None), add="+")

    def at(self, y: int | None) -> None:
        self._y = y
        row = str(self.tree.identify_row(y)) if y is not None and self.enabled() else ""
        if row == self.row:
            return
        there = self.row and self.tree.exists(self.row)
        for tree in self.trees:
            call, path = tree.tk.call, tree._w  # type: ignore[attr-defined]
            if there:
                call(path, "tag", "remove", "hover", self.row)
            if row:
                call(path, "tag", "add", "hover", row)
        self.row = row
        if self.moved is not None:
            self.moved()

    def refresh(self) -> None:
        """Look again after the rows moved under a pointer that stayed where it was."""
        self.at(self._y)


class CheckCells:
    """Drawn check boxes over the cells of the yes-or-no columns: a Treeview cell can only hold text. The
    labels pass the mouse on to ``handlers`` with the coordinates of the tree."""

    def __init__(self, tree: ttk.Treeview, state: Callable[[str, str], str], background: Callable[[str], str],
                 handlers: dict[str, Callable[[tk.Event], Any]]) -> None:
        self.tree, self.state, self.background, self.handlers = tree, state, background, handlers
        self.keys: list[str] = []
        self._images: dict[str, tk.PhotoImage] = {}
        self._labels: list[tk.Label] = []
        self._shown: dict[tk.Label, tuple[Any, ...] | None] = {}
        self._job = False

    def restyle(self, palette: dict[str, str], enabled: bool) -> None:
        self._images = look.check_images(self.tree, palette, enabled=enabled) if self.keys else {}
        self._shown = dict.fromkeys(self._shown)  # draw each again; a box without a cell is still known, and hidden
        self.soon()

    def soon(self) -> None:
        """Bring the boxes up to date once Tk is idle (any number of calls make one update)."""
        if not self._job and (self.keys or self._labels):
            self._job = True
            look.later(self.tree, self.refresh)

    def tint(self) -> None:
        """Only the colour of a row changed."""
        for label, shown in list(self._shown.items()):
            if shown is not None and self.tree.exists(shown[0]):
                self._put(label, *shown[:3], self.background(shown[0]))

    def refresh(self) -> None:
        self._job = False
        used = 0
        if self._images:
            call, path, height = self.tree.tk.call, self.tree._w, self.tree.winfo_height()  # type: ignore[attr-defined]
            for iid in rows_in_view(self.tree, height):
                back = self.background(iid)
                for key in self.keys:
                    box = call(path, "bbox", iid, key)
                    state = self.state(iid, key)
                    if not box or not state:
                        continue
                    if used == len(self._labels):
                        self._labels.append(self._make())
                    label = self._labels[used]
                    used += 1
                    self._put(label, iid, tuple(int(part) for part in box), state, back)
        for label in self._labels[used:]:
            if self._shown.pop(label, False) is not False:
                label.place_forget()

    def _put(self, label: tk.Label, iid: str, box: tuple[int, ...], state: str, back: str) -> None:
        look_now = (iid, box, state, back)
        before = self._shown.get(label)
        if before == look_now:
            return
        self._shown[label] = look_now
        if before is None or before[2:] != look_now[2:]:
            label.tk.call(label._w, "configure", "-image", self._images[state], "-background", back)  # type: ignore[attr-defined]
        if before is None or before[1] != box:
            x, y, width, height = box
            label.place(x=x, y=y, width=width, height=height - look.px(self.tree, 1))  # the rule below stays in sight

    def _make(self) -> tk.Label:
        label = tk.Label(self.tree, borderwidth=0, highlightthickness=0, padx=0, pady=0, takefocus=0)

        def passed(handler: Callable[[tk.Event], Any]) -> Callable[[tk.Event], Any]:
            def run(event: tk.Event) -> Any:
                event.x = label.winfo_x() + label.winfo_width() // 2  # near its edge Tk takes a cell for the one before it
                event.y += label.winfo_y()
                return handler(event)

            return run

        for sequence, handler in self.handlers.items():
            label.bind(sequence, passed(handler))

        def forward(sequence: str) -> Callable[[tk.Event], None]:
            def run(event: tk.Event) -> None:
                self.tree.event_generate(sequence.replace("?", str(event.num)), x=label.winfo_x() + label.winfo_width() // 2, y=event.y + label.winfo_y(),
                                         rootx=event.x_root, rooty=event.y_root, state=int(event.state))

            return run

        # The program may listen for these on the rows. Tk picks the closest binding: those above keep their own events.
        for sequence, sent in (("<ButtonPress>", "<ButtonPress-?>"), ("<ButtonRelease>", "<ButtonRelease-?>"), ("<B1-Motion>", "<B1-Motion>"),
                               ("<B3-Motion>", "<B3-Motion>")):
            label.bind(sequence, forward(sent))
        return label


def cell_box(tree: ttk.Treeview, iid: str, key: str) -> tuple[int, int, int, int] | None:
    """Where a cell is, after scrolling sideways when its column is not all in view; None when it is not shown."""
    box = tree.bbox(iid, key)
    if not box:
        return None
    if box[0] < 0 or (box[0] > 0 and box[0] + box[2] > tree.winfo_width()):
        shown = [*(["#0"] if "tree" in str(tree.cget("show")) else []), *tree.tk.splitlist(tree.cget("displaycolumns"))]
        total = sum(int(tree.column(column, "width")) for column in shown)
        tree.xview_moveto((box[0] + tree.xview()[0] * total) / total)
        tree.update_idletasks()
        box = tree.bbox(iid, key)
    return box or None


class CellEditor:
    """One open editor. ``accept(value)`` returns "" to take the value or a message to show. ``host`` is what the editor
    is put on when the tree is too small for it, a parent of the tree."""

    def __init__(
        self,
        tree: ttk.Treeview,
        box: tuple[int, int, int, int],
        column: models.Column,
        value: Any,
        accept: Callable[[Any], str],
        cancelled: Callable[[], None],
        move: Callable[[int], None],
        palette: dict[str, str] | None = None,
        first_weekday: int = 0,
        host: tk.Misc | None = None,
    ) -> None:
        self.tree = tree
        self.host: tk.Misc = tree if host is None else host
        self.column = column
        self._accept = accept
        self._cancelled = cancelled
        self._move = move
        self.error = ""
        self._closed = False
        self._asking = False  # the owner is looking at the value, maybe with a question to the user
        self._message: tk.Label | None = None
        self.palette = look.colours(tree, palette)
        kind = column.editor_kind
        row = look.chosen(tree, self.palette, False)[0]  # the row of the cell is the selected one, and the keyboard is in the editor
        shown = column.display(value) if value is not None else ""
        if column.type == "text" and value is not None:
            shown = str(value)
        if kind == "choice":
            self.widget: tk.Widget = ttk.Combobox(self.host, values=list(column.choices), state="readonly",
                                                    style=look.entry_style(tree, self.palette, "TCombobox", row))
            self.widget.set(shown)
            self.widget.bind("<<ComboboxSelected>>", lambda _e: self.finish(True))
        elif kind == "date" and column.type in {"date", "datetime"}:
            fmt = column.format if isinstance(column.format, str) else ""
            try:
                if fmt:
                    pickers.check_date_format(column.type, fmt)
            except ValueError:  # a display format that cannot be typed back (no year): edit in the standard one
                fmt = ""
            try:
                pickers._moment(column.type, value)
            except ValueError:  # the model holds something that is no date (a "n/a", a number): the editor starts empty
                value = None
            field = pickers.DateField(self.host, mode=column.type, value=value, format=fmt, first_weekday=first_weekday)
            field.apply_palette(palette or look.colours(tree))
            self.widget = field
        else:
            justify = {"e": "right", "center": "center"}.get(self._anchor(), "left")
            self.widget = ttk.Entry(self.host, style=look.entry_style(tree, self.palette, "TEntry", row), justify=justify, font="TkDefaultFont")
            self.widget.insert(0, shown)
            self.widget.select_range(0, tk.END)
        # A date needs room for its button: over a narrow column the editor is wider than the cell.
        self._least = look.px(tree, 136 if column.type == "date" else 190) if isinstance(self.widget, pickers.DateField) else 0
        self._place(box)
        target = self._focus_target()
        self._initial = target.get()  # type: ignore[attr-defined]
        for sequence in ("<Return>", "<KP_Enter>"):
            target.bind(sequence, lambda _e: self.finish(True), add="+")
        for widget in {self.widget, target}:
            widget.bind("<Escape>", self._escape)
            widget.bind("<Tab>", lambda _e: self._tab(1))
            widget.bind("<ISO_Left_Tab>", lambda _e: self._tab(-1))
            widget.bind("<Shift-Tab>", lambda _e: self._tab(-1))
        if kind != "choice":
            target.bind("<FocusOut>", self._left)
        target.focus_force()

    def _focus_target(self) -> tk.Widget:
        return self.widget.entry if isinstance(self.widget, pickers.DateField) else self.widget  # type: ignore[attr-defined]

    def move_to(self, box: tuple[int, int, int, int]) -> None:
        """Put the editor (and its message) over the cell's new place."""
        self._place(box)
        if self._message is not None:
            self._place_message()

    def _anchor(self) -> str:
        """The side the text of the cell stands at."""
        shown = self.column.key in self.tree.tk.splitlist(self.tree.cget("columns"))
        return str(self.tree.column(self.column.key, "anchor")) if shown else self.column.anchor

    def _place(self, box: tuple[int, int, int, int]) -> None:
        """Lay the editor over the cell; the thin line under the row stays in sight."""
        x, y, width, height = box
        if self.host is not self.tree:
            x, y = x + self.tree.winfo_rootx() - self.host.winfo_rootx(), y + self.tree.winfo_rooty() - self.host.winfo_rooty()
        room = self.host.winfo_width()
        wide = min(max(width, self._least), max(width, room))
        x = max(0, min(x, room - wide)) if wide > width else x
        self.widget.place(x=x, y=y, width=wide, height=max(1, height - look.px(self.tree, 1)))

    # -- reading
    def read(self) -> Any:
        """The typed value; ValueError with a message when the text is not one."""
        if isinstance(self.widget, pickers.DateField):
            self.widget._commit(False)
            if self.widget.error:
                raise ValueError(self.widget.error)
            return self.widget.value
        text = self.widget.get()  # type: ignore[attr-defined]
        return self.column.parse(text)

    def finish(self, commit: bool) -> bool:
        """Accept (or drop) what is in the editor. Returns True when the editor is closed."""
        if self._closed:
            return True
        if commit and self._asking:
            return False
        if not commit:
            self.close()
            self._cancelled()
            return True
        if self._focus_target().get() == self._initial:  # type: ignore[attr-defined]
            self.close()
            return True
        try:
            value = self.read()
        except ValueError as error:
            return self._show_error(str(error))
        self._asking = True
        try:
            message = self.column.check(value) or self._accept(value)
        finally:
            self._asking = False
        if message and not self._closed:  # the owner may have closed it meanwhile
            return self._show_error(message)
        self.close()
        return True

    def _show_error(self, message: str) -> bool:
        self.error = message
        if self._message is None:
            self._message = tk.Label(self.host, compound="center", foreground="#ffffff", borderwidth=0, padx=0, pady=0, font=look.font(self.tree))
        font = look.font(self.tree)
        self._bubble = paint.box(self.tree, font.measure(message) + look.px(self.tree, 20), font.metrics("linespace") + look.px(self.tree, 10),
                                 look.px(self.tree, 6), self.palette["danger"])
        if paint.shape_of(self.tree).contrast:  # the danger colour of a dark ground is pale: white would not read on it
            self._message.configure(foreground=self.palette["accent_text"])
        self._message.configure(text=message, image=self._bubble, background=self.palette["surface"])
        self._place_message()
        return False

    def _place_message(self) -> None:
        """Under the cell, or above it when there is no room below, and never past the right side."""
        assert self._message is not None
        info, gap = self.widget.place_info(), look.px(self.tree, 3)
        x, y, height = int(info["x"]), int(info["y"]), int(info["height"])
        wide, high = self._bubble.width(), self._bubble.height()
        below = y + height + gap
        if below + high > self.host.winfo_height() and y - gap - high >= 0:
            below = y - gap - high
        self._message.place(x=max(0, min(x, self.host.winfo_width() - wide)), y=below)
        self._message.lift()

    def _escape(self, _event: tk.Event) -> str:
        self.finish(False)
        return "break"

    def _tab(self, step: int) -> str:
        if self.finish(True):
            self._move(step)
        return "break"

    def _left(self, _event: tk.Event) -> None:
        if self._closed or self._asking:  # a question took the keyboard: its answer decides
            return
        picker = isinstance(self.widget, pickers.DateField) and self.widget._popup is not None and self.widget._popup.is_open
        if picker:
            return
        if not self.finish(True):  # a value that is not good is dropped, not left half typed
            self.finish(False)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if str(self.tree.tk.call("focus")).startswith(str(self.widget)):
            self.tree.focus_set()  # Tk would give the keyboard to the window, and the arrow keys would be dead
        for part in (self._message, self.widget):
            if part is not None:
                try:
                    part.destroy()
                except tk.TclError:
                    pass
        self._message = None

    @property
    def closed(self) -> bool:
        return self._closed
