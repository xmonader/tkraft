"""A tree whose rows have columns with cells that can be edited. Standard library only.

    tree = TreeTable(root, columns=[{"key": "name", "heading": "Name", "editable": True},
                                    {"key": "size", "heading": "Size", "kind": "number"}])
    folder = tree.add(values={"name": "src"}, loader=read_folder)   # read_folder(node_id) returns the children
    tree.add(values={"name": "README", "size": 120})
    tree.bind("<<CellEdited>>", lambda _event: save(*tree.last_edit))  # node id, column, old value, new value

``TreeColumn``  one column: ``key``, ``heading``, ``kind`` (text, number, check, choice), ``width`` in design pixels,
                ``align``, ``choices``, ``format`` (a format spec for numbers), ``editable`` and ``sortable``.
``TreeTable``   the view. The first column shows the indent, the open mark, the icon of the node and its value.

A node is given to ``add`` or listed in ``nodes`` as a dict with the keys ``id``, ``parent``, ``values`` (a dict by
column key, or a list in column order), ``icon``, ``open``, ``loader`` and ``children``. A ``parent`` named in a list
must come before the nodes under it.

A ``loader`` is called with the node id the first time the node is opened. It returns the children as such dicts, or
None when it gets them later and hands them to ``finish_load``. Such a loader can note ``load_token(node_id)`` and hand
it in with the answer, so that the answer to a load from before a ``reload`` is refused. While it works the node has a busy row under it; when
it raises, a row with the reason, which a click (or closing and opening, or Right) tries again.

Mouse: a click on the mark opens or closes, a click on a row chooses it (Control and Shift choose more in ``extended``
mode), a double click edits the cell, a click on a heading sorts the children inside their parent (ascending,
descending, as added) and dragging the right edge of a heading resizes its column.

Keyboard: Up, Down, Home, End, PageUp and PageDown move; Left closes or goes to the parent; Right opens or goes to the
first child; ``*`` opens everything below (nodes that are not loaded yet stay closed); Space toggles a check cell or
the choice of the row; F2 or Enter edits the cell of the picked column, and on a column that cannot be edited Enter
activates the node while F2 edits the first column that can. In ``extended`` mode Shift extends the choice and Control with Up or Down
moves without choosing, so that Control and Space can choose rows apart. In the editor Enter takes the value, Escape drops it, Tab and Shift+Tab go to
the next or previous cell that has an editor. Control with Left and Right picks the column; with Control and Shift, Left or Right resizes it and Up or Down sorts
by it (the same way again removes the sort).

Events: ``<<TreeSelect>>``, ``<<TreeOpen>>`` and ``<<TreeClose>>`` (``toggled`` is the node) and ``<<CellEdited>>``
(``last_edit`` is the node id, the column, the old and the new value). The callbacks ``on_select(ids)``,
``on_open(id)``, ``on_close(id)``, ``on_edit(id, column, old, new)`` and ``on_activate(id)`` say the same. ``value`` is
the list of chosen ids. A ``variable`` holds the chosen id, or in ``extended`` mode the list of them.

Only the rows in view are drawn.
"""

from __future__ import annotations

import itertools
import math
import tkinter as tk
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, fields
from functools import partial
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import icons as icons
from . import look as look
from . import paint as paint
from . import press as press
from . import textsearch as textsearch

KINDS = ("text", "number", "check", "choice")
ALIGNS = ("", "left", "center", "right")
SELECT_MODES = ("browse", "extended", "none")
LEAST_WIDTH = 40  # of a column, in design pixels
WIDTH, FIRST_WIDTH = 110, 240  # of a column that names none
INDENT, PAD, GRIP = 20, 8, 4
BUSY = "Loading\u2026"
EMPTY = "No items"
NODE_KEYS = ("id", "parent", "values", "icon", "open", "loader", "children")

Loader = Callable[[str], "Iterable[Mapping[str, Any]] | None"]
Validate = Callable[[str, str, Any], "str | bool | None"]


@dataclass
class TreeColumn:
    """One column of a ``TreeTable``; see the module text."""

    key: str
    heading: str = ""
    kind: str = "text"
    width: int = 0
    align: str = ""
    editable: bool = False
    choices: tuple[str, ...] = ()
    format: str = ""
    sortable: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not self.key:
            raise ValueError(f"a column needs a key, not {self.key!r}")
        if self.kind not in KINDS:
            raise ValueError(f"column {self.key!r}: kind must be one of {', '.join(KINDS)}, not {self.kind!r}")
        if self.align not in ALIGNS:
            raise ValueError(f"column {self.key!r}: align must be left, center or right, not {self.align!r}")
        ctl.whole(self.width, f"column {self.key!r}: width", 0)
        self.heading = str(self.heading or self.key)
        if isinstance(self.choices, str):
            self.choices = tuple(ctl.text_list(self.choices, "choices"))
        self.choices = tuple(str(choice) for choice in self.choices)
        if self.kind == "choice" and not self.choices:
            raise ValueError(f"column {self.key!r}: a choice column needs choices")
        if not isinstance(self.format, str):
            raise ValueError(f"column {self.key!r}: format must be text, not {self.format!r}")
        if self.format:
            if not any(self._formats(sample) for sample in (1, 1.5)):  # a format may be for whole numbers only, or not
                raise ValueError(f"column {self.key!r}: {self.format!r} is not a format for a number")

    @staticmethod
    def of(spec: Any) -> TreeColumn:
        """A column from a ``TreeColumn``, a key, or a dict of its fields."""
        if isinstance(spec, TreeColumn):
            return spec
        if isinstance(spec, str):
            return TreeColumn(spec)
        if isinstance(spec, Mapping):
            unknown = sorted(set(spec) - {field.name for field in fields(TreeColumn)})
            if unknown or "key" not in spec:
                raise ValueError(f"a column needs a key and has no {', '.join(unknown) or 'other fault'}")
            return TreeColumn(**spec)
        raise TypeError(f"a column is a TreeColumn, a key or a dict, not {type(spec).__name__}")

    @property
    def anchor(self) -> str:
        align = self.align or {"number": "right", "check": "center"}.get(self.kind, "left")
        return {"left": "w", "center": "center", "right": "e"}[align]

    def clean(self, value: Any) -> Any:
        """``value`` as the column keeps it; ValueError when it does not fit the kind. None is an empty cell."""
        if value is None:
            return None
        if self.kind == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or (isinstance(value, float) and not math.isfinite(value)):
                raise ValueError(f"column {self.key!r} takes a finite number, not {value!r}")
            try:
                str(value)  # Python refuses to write out a whole number of thousands of digits
            except ValueError:
                raise ValueError(f"column {self.key!r}: the number is too long to show") from None
        elif self.kind == "check":
            if not isinstance(value, bool):
                raise ValueError(f"column {self.key!r} takes True or False, not {value!r}")
        elif not isinstance(value, str):
            raise ValueError(f"column {self.key!r} takes text, not {value!r}")
        elif self.kind == "choice" and value not in self.choices:
            if value == "":
                return None
            raise ValueError(f"column {self.key!r}: {value!r} is not one of {', '.join(self.choices)}")
        return value

    def parse(self, text: str) -> Any:
        """The value of typed text; ValueError with a message for the user."""
        if self.kind != "number":
            return self.clean(text)
        text = text.strip()
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            pass
        try:
            number = float(text)
        except ValueError:
            number = math.nan
        if not math.isfinite(number):
            raise ValueError("Enter a number.")
        return number

    def _formatted(self, value: Any) -> str:
        return self.format.format(value) if "{" in self.format else format(value, self.format)

    def _formats(self, value: float) -> bool:
        try:
            self._formatted(value)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError):
            return False
        return True

    def display(self, value: Any) -> str:
        if value is None:
            return ""
        if self.kind == "number" and self.format:
            try:
                return self._formatted(value)
            except (ValueError, OverflowError):  # a format for whole numbers and a number with a fraction
                return str(value)
        return str(value)

    def order_of(self, value: Any) -> Any:
        """What a value is sorted by."""
        if self.kind == "text":
            return value.casefold()
        return self.choices.index(value) if self.kind == "choice" else value


class _Node:
    __slots__ = ("iid", "parent", "children", "values", "icon", "open", "loader", "loaded", "state", "error", "ticket", "order")

    def __init__(self, iid: str, parent: _Node | None, values: dict[str, Any], icon: str = "", open: bool = False,
                 loader: Loader | None = None) -> None:
        self.iid, self.parent, self.values, self.icon, self.open, self.loader = iid, parent, values, icon, open, loader
        self.children: list[_Node] = []
        self.order: list[_Node] | None = None  # the children as sorted; None until asked for
        self.loaded = False
        self.state = ""  # "", "loading" or "error"
        self.error = ""
        self.ticket = 0  # tells a load from the ones before it

    @property
    def expandable(self) -> bool:
        return bool(self.children) or (self.loader is not None and not self.loaded)


Line = tuple[_Node, int, str]  # a node, its level, and "node", "busy" or "error"


class _View(ctl.Control):
    """The canvas the rows and headings are drawn on."""

    default_size = (480, 300)

    def __init__(self, table: TreeTable, state: str, **options: Any) -> None:
        self.table = table
        super().__init__(table, state=state, **options)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self.table._draw(width, height, palette)

    @property
    def focused(self) -> bool:
        return self._focused


class TreeTable(textsearch.Searchable, look.StateOption, look.Watchable, tk.Frame):
    """A tree with columns and editable cells. See the module text."""

    def __init__(
        self,
        master: tk.Misc,
        columns: Iterable[Any] = (),
        nodes: Iterable[Mapping[str, Any]] = (),
        selectmode: str = "browse",
        variable: tk.Variable | None = None,
        validate: Validate | None = None,
        state: str = "normal",
        outlined: bool = True,
        width: int = 0,
        height: int = 0,
    ) -> None:
        self._columns = [TreeColumn.of(spec) for spec in columns]
        keys = [column.key for column in self._columns]
        if not keys or len(set(keys)) != len(keys):
            raise ValueError(f"columns must be at least one, each with its own key, not {keys!r}")
        if selectmode not in SELECT_MODES:
            raise ValueError(f"selectmode must be one of {', '.join(SELECT_MODES)}, not {selectmode!r}")
        if variable is not None and not isinstance(variable, tk.Variable):
            raise TypeError(f"variable must be a tkinter variable, not {variable!r}")
        self._check_state(state)
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=0)
        self._init_watch()
        self._init_state(state)
        self.selectmode = selectmode
        self.validate = validate
        self.outlined = bool(outlined)
        self.on_select: Callable[[list[str]], Any] | None = None
        self.on_open: Callable[[str], Any] | None = None
        self.on_close: Callable[[str], Any] | None = None
        self.on_edit: Callable[[str, str, Any, Any], Any] | None = None
        self.on_activate: Callable[[str], Any] | None = None
        self.toggled = ""
        self.last_edit: tuple[str, str, Any, Any] | None = None
        self._by_key = {column.key: column for column in self._columns}
        self._root_node = _Node("", None, {}, open=True)
        self._nodes: dict[str, _Node] = {}
        self._counter = 0
        self._tickets = itertools.count(1)  # one series for the tree: a node added again gets no old number
        self._lines: list[Line] | None = None
        self._index: dict[str, int] | None = None
        self._keep: set[str] | None = None  # the nodes shown while only matches are; None for all
        self._kept_open: dict[str, bool] = {}
        self._sort: tuple[str, bool] | None = None
        self._chosen: dict[str, None] = {}
        self._cursor = self._anchor = ""
        self._column = 0
        self._top = self._xoff = 0
        self._hot = -1
        self._hot_heading = ""
        self._held = ""  # the heading under the pressed button
        self._drag: tuple[str, int, int] | None = None  # the column being resized, its width and the x of the press
        self._editor: tk.Widget | None = None
        self._editing: tuple[str, str] | None = None
        self._initial = ""
        self._asking = False
        self._message: tk.Label | None = None
        self._message_at: tuple[str, str] | None = None
        self._override: dict[str, str] | None = None
        self._variable = variable

        size = {name: ctl.whole(value, name, 0) for name, value in (("width", width), ("height", height)) if value}
        self._backing = look.Backing(self, radius=8)
        self.view = _View(self, self.state, **size)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.scroll_y, takefocus=0)
        self.hbar = ttk.Scrollbar(self, orient="horizontal", command=self.scroll_x, takefocus=0)
        edge = look.px(self, look.Backing.INSET)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.view.grid(row=0, column=0, sticky="nsew", padx=(edge, 0), pady=(edge, 0))
        self.vbar.grid(row=0, column=1, sticky="ns", pady=(edge, 0))
        self.hbar.grid(row=1, column=0, sticky="ew", padx=(edge, 0))
        self.columnconfigure(2, minsize=edge)
        self.rowconfigure(2, minsize=edge)
        self.vbar.grid_remove()
        self.hbar.grid_remove()
        self._show_vbar = look.hide_when_not_needed(self.vbar)
        self._show_hbar = look.hide_when_not_needed(self.hbar)
        self._widths = {column.key: look.px(self, column.width or (WIDTH if number else FIRST_WIDTH))
                        for number, column in enumerate(self._columns)}
        self._listen_view()
        look.follow(self, self._restyle)
        self._restyle()
        self._silent += 1
        try:
            self._add_specs(nodes, self._root_node)
            if variable is not None:
                self._from_variable()
                look.trace(self, variable, self._from_variable)
        finally:
            self._silent -= 1

    def _listen_view(self) -> None:
        for sequence, handler in (
            ("<ButtonPress-1>", self._press), ("<B1-Motion>", self._dragged), ("<ButtonRelease-1>", self._release),
            ("<Double-Button-1>", self._double), ("<Motion>", self._motion), ("<Leave>", self._left_view), ("<Key>", self._key),
            *self._wheel_bindings(),
        ):
            self.view.listen(sequence, handler)
        for sequence in ("<FocusIn>", "<FocusOut>"):
            self.view.listen(sequence, lambda _event: self._restyle())

    def _wheel_bindings(self) -> list[tuple[str, Callable[[tk.Event], str | None]]]:
        return [
            ("<MouseWheel>", lambda event: self._wheel(-3 if event.delta > 0 else 3, False)),
            ("<Shift-MouseWheel>", lambda event: self._wheel(-3 if event.delta > 0 else 3, True)),
            ("<Button-4>", lambda event: self._wheel(-3, bool(event.state & 0x1))),
            ("<Button-5>", lambda event: self._wheel(3, bool(event.state & 0x1))),
        ]

    # -- look ---------------------------------------------------------------------------------------

    def apply_palette(self, colours: dict[str, str] | None) -> None:
        """Colours the designer chose for the preview; a running program gets them from its theme."""
        self._override = dict(colours) if colours else None
        self.view.apply_palette(self._override or {})
        self._restyle()

    def _restyle(self) -> None:
        if not look.alive(self):
            return
        palette = look.colours(self, self._override)
        fill = palette["surface" if self.enabled else "surface_alt"]
        self.configure(background=fill)
        focused = self.view.focused and self.enabled and not self.view.classic  # classic: the chosen row says it
        self._backing.paint(fill, *(look.field_edge(self, palette, focused) if self.outlined else ("", 1)))
        for bar in (self.vbar, self.hbar):
            fieldbox.paint_bar(bar, fill)
        if self._editor is not None:
            self._editor.configure(style=self._editor_style("TCombobox" if isinstance(self._editor, ttk.Combobox) else "TEntry"))  # type: ignore[call-arg]
        self.view.invalidate()

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._drop_editor()
            self._hot, self._hot_heading, self._held, self._drag = -1, "", "", None
            self.view.configure(cursor="")
        self.view.configure(state="normal" if self.enabled else "disabled")
        for bar in (self.vbar, self.hbar):
            bar.state(["!disabled"] if self.enabled else ["disabled"])
        self._restyle()

    def focus_set(self) -> None:
        self.view.focus_set()

    # -- nodes --------------------------------------------------------------------------------------

    @property
    def columns(self) -> list[TreeColumn]:
        return list(self._columns)

    def _node(self, iid: str) -> _Node:
        if iid == "":
            return self._root_node
        try:
            return self._nodes[iid]
        except KeyError:
            raise KeyError(f"there is no node {iid!r}") from None

    def _column_of(self, key: str) -> TreeColumn:
        try:
            return self._by_key[key]
        except KeyError:
            raise ValueError(f"there is no column {key!r}") from None

    def _clean_values(self, values: Any) -> dict[str, Any]:
        if values is None:
            return {}
        if not isinstance(values, Mapping):
            if not isinstance(values, (list, tuple)) or len(values) > len(self._columns):
                raise ValueError(f"values must be a dict by column key or a list in column order, not {values!r}")
            values = {column.key: value for column, value in zip(self._columns, values)}
        return {key: self._column_of(key).clean(value) for key, value in values.items()}

    @staticmethod
    def _clean_icon(icon: str) -> str:
        if icon and icon not in icons.ICONS:
            raise ValueError(f"there is no icon {icon!r}")
        return icon or ""

    @staticmethod
    def _place_in(parent: _Node, node: _Node, index: Any) -> None:
        if index == "end":
            parent.children.append(node)
        else:
            parent.children.insert(index, node)
        parent.order = None

    def add(self, parent: str = "", values: Any = None, *, iid: str | None = None, icon: str = "", open: bool = False,
            index: Any = "end", loader: Loader | None = None) -> str:
        """Add a node under ``parent`` ("" for the top) and return its id."""
        above = self._node(parent)
        if index != "end":
            ctl.whole(index, "index", 0)
        if loader is not None and not callable(loader):
            raise TypeError(f"loader must be a function, not {loader!r}")
        if iid is None:
            while True:
                self._counter += 1
                iid = f"n{self._counter}"
                if iid not in self._nodes:
                    break
        iid = str(iid)
        if not iid or iid in self._nodes:
            raise ValueError(f"the id {iid!r} is empty or in use")
        stored = dict.fromkeys(self._by_key)
        stored.update(self._clean_values(values))
        node = _Node(iid, above, stored, self._clean_icon(icon), bool(open), loader)
        self._nodes[iid] = node
        self._place_in(above, node, index)
        if node.open and loader is not None:
            self._start_load(node)
        self._changed_data()
        return iid

    def _add_specs(self, specs: Iterable[Mapping[str, Any]], under: _Node) -> None:
        """Add the nodes of ``specs``, all of them or, when one is faulty, none."""
        added: list[str] = []
        try:
            waiting = [(spec, under.iid) for spec in specs]
            waiting.reverse()
            while waiting:
                spec, parent = waiting.pop()
                if not isinstance(spec, Mapping) or set(spec) - set(NODE_KEYS):
                    raise ValueError(f"a node is a dict with the keys {', '.join(NODE_KEYS)}, not {spec!r}")
                if spec.get("parent") not in (None, ""):
                    parent = str(spec["parent"])
                    if parent not in self._nodes:
                        raise ValueError(f"the node {spec.get('id')!r} has an unknown parent {parent!r}")
                identifier = spec.get("id")
                iid = self.add(parent, spec.get("values"), iid=None if identifier is None else str(identifier), icon=spec.get("icon", ""),
                               open=spec.get("open", False), loader=spec.get("loader"))
                added.append(iid)
                waiting.extend((child, iid) for child in reversed(list(spec.get("children", ()))))
        except Exception:
            self._undo(added, under)
            raise

    def _undo(self, added: list[str], under: _Node) -> None:
        """Take out the nodes just added, all in one pass: one at a time would be slow for a long list."""
        gone = [self._nodes[iid] for iid in added]
        names = set(added)
        for parent in {node.parent.iid: node.parent for node in gone if node.parent is not None}.values():
            parent.children = [child for child in parent.children if child.iid not in names]
            parent.order = None
        self._forget(gone, under.iid)

    def _subtree(self, node: _Node) -> Iterator[_Node]:
        """The node and everything under it, parents before children (without recursion: a tree may be deep)."""
        waiting = [node]
        while waiting:
            found = waiting.pop()
            yield found
            waiting.extend(reversed(found.children))

    @staticmethod
    def _inside(node: _Node, outer: _Node) -> bool:
        while node.parent is not None:
            node = node.parent
            if node is outer:
                return True
        return False

    def remove(self, iid: str) -> None:
        """Remove a node and everything under it."""
        node = self._node(iid)
        if node is self._root_node:
            raise KeyError("the top of the tree cannot be removed; use clear()")
        parent = node.parent
        assert parent is not None
        siblings = self._ordered(parent)
        at = siblings.index(node)
        near = siblings[at + 1] if at + 1 < len(siblings) else siblings[at - 1] if at else parent
        parent.children.remove(node)
        parent.order = None
        self._forget(self._subtree(node), near.iid)

    def _forget(self, gone: Iterable[_Node], stand_in: str) -> None:
        """Take nodes that left the tree off the books; the cursor goes to ``stand_in``."""
        names = {node.iid for node in gone}
        for name in names:
            del self._nodes[name]
            self._kept_open.pop(name, None)  # its id can be used again
        if self._cursor in names:
            self._cursor = stand_in
        if self._anchor in names:
            self._anchor = self._cursor
        self._changed_data()
        if names & self._chosen.keys():
            self._set_chosen([name for name in self._chosen if name not in names])

    def clear(self) -> None:
        self._root_node.children = []
        self._root_node.order = None
        self._top = 0
        self._forget(list(self._nodes.values()), "")

    def move(self, iid: str, parent: str = "", index: Any = "end") -> None:
        """Put a node, with all under it, elsewhere. It stays open or closed and chosen or not."""
        node, above = self._node(iid), self._node(parent)
        if node is self._root_node or above is node or self._inside(above, node):
            raise ValueError(f"the node {iid!r} cannot go under {parent!r}")
        if index != "end":
            ctl.whole(index, "index", 0)
        assert node.parent is not None
        node.parent.children.remove(node)
        node.parent.order = None
        node.parent = above
        self._place_in(above, node, index)
        self._changed_data()

    def update_node(self, iid: str, values: Any = None, icon: str | None = None) -> None:
        """Change the values of some columns, or the icon. Nothing changes when a value does not fit."""
        node = self._node(iid)
        if node is self._root_node:
            raise KeyError("there is no node ''")
        cleaned = self._clean_values(values)
        picture = node.icon if icon is None else self._clean_icon(icon)
        node.values.update(cleaned)
        node.icon = picture
        assert node.parent is not None
        node.parent.order = None
        self._changed_data()

    def set_value(self, iid: str, key: str, value: Any) -> None:
        self.update_node(iid, {key: value})

    def get(self, iid: str) -> dict[str, Any]:
        """A copy of a node: ``values`` by column key, ``icon``, ``parent`` and ``open``."""
        node = self._nodes.get(iid)
        if node is None or node.parent is None:
            raise KeyError(f"there is no node {iid!r}")
        return {"values": dict(node.values), "icon": node.icon, "parent": node.parent.iid, "open": node.open}

    def exists(self, iid: str) -> bool:
        return iid in self._nodes

    def child_ids(self, iid: str = "") -> list[str]:
        """The children in the order they were added or moved to, whatever the sort."""
        return [child.iid for child in self._node(iid).children]

    def parent(self, iid: str) -> str:
        return str(self.get(iid)["parent"])

    # -- sorting and the lines on screen ------------------------------------------------------------

    @property
    def sort_state(self) -> tuple[str, bool] | None:
        """The column sorted by and whether it is descending, or None."""
        return self._sort

    def sort(self, key: str | None, descending: bool = False) -> None:
        """Sort the children of every node by a column; None shows them as added. Empty cells stay last."""
        if key is not None:
            self._column_of(key)
        if not self._close_editor():
            return
        self._sort = None if key is None else (key, bool(descending))
        self._root_node.order = None
        for node in self._nodes.values():
            node.order = None
        self._changed_data()
        if self._cursor:
            self._scroll_to(self._cursor)

    def _ordered(self, node: _Node) -> list[_Node]:
        if self._sort is None:
            return node.children
        if node.order is None:
            key, descending = self._sort
            column = self._by_key[key]
            filled = [child for child in node.children if child.values[key] not in (None, "")]
            filled.sort(key=lambda child: column.order_of(child.values[key]), reverse=descending)
            node.order = filled + [child for child in node.children if child.values[key] in (None, "")]
        return node.order

    def _get_lines(self) -> list[Line]:
        self._search_sync()
        if self._lines is None:
            lines: list[Line] = []
            waiting = [(child, 0) for child in reversed(self._below(self._root_node))]
            while waiting:
                node, level = waiting.pop()
                lines.append((node, level, "node"))
                if node.open:
                    if node.state:
                        lines.append((node, level + 1, "busy" if node.state == "loading" else "error"))
                    waiting.extend((child, level + 1) for child in reversed(self._below(node)))
            self._lines, self._index = lines, None
        return self._lines

    def _line_of(self, iid: str) -> int:
        """The number of the line of a node, or -1 while it is not shown."""
        lines = self._get_lines()
        if self._index is None:
            self._index = {node.iid: number for number, (node, _level, kind) in enumerate(lines) if kind == "node"}
        return self._index.get(iid, -1)

    def visible_ids(self) -> list[str]:
        """The nodes that have a row, top to bottom (in view or scrolled away)."""
        return [node.iid for node, _level, kind in self._get_lines() if kind == "node"]

    def _below(self, node: _Node) -> list[_Node]:
        """The children that have a row, in their order on screen."""
        children = self._ordered(node)
        return children if self._keep is None else [child for child in children if child.iid in self._keep]

    def _expandable(self, node: _Node) -> bool:
        """Whether the node has an open mark: something to show under it, or something to load."""
        if self._keep is None:
            return node.expandable
        return (node.loader is not None and not node.loaded) or any(child.iid in self._keep for child in node.children)

    def _shown(self, node: _Node) -> bool:
        if self._keep is not None and node.iid not in self._keep:
            return False
        while node.parent is not None:
            node = node.parent
            if not node.open:
                return False
        return True

    def _changed_data(self) -> None:
        self._search_changed()
        self._changed_rows()

    # -- search -------------------------------------------------------------------------------------

    def _search_find(self, query: str) -> list[str]:
        columns = [column for column in self._columns if column.kind != "check"]
        found: list[str] = []
        waiting = list(reversed(self._ordered(self._root_node)))
        while waiting:
            node = waiting.pop()
            if any(textsearch.contains(textsearch.one_line(column.display(node.values[column.key])), query) for column in columns):
                found.append(node.iid)
            waiting.extend(reversed(self._ordered(node)))
        return found

    def _search_show(self) -> None:
        if self._query and self._matches_only:
            above = textsearch.ancestors(self._found, self._parent_id)
            # opened as they are: a search loads nothing
            self._open_branches(above, lambda iid: self._nodes[iid].open, self._set_open)
            self._keep = above.union(self._found)
        else:
            self._close_branches(self._set_open)
            self._keep = None
            for name in ("_cursor", "_anchor"):  # from a node in a branch that closed again, to what is in sight
                held = self._nodes.get(getattr(self, name))
                while held is not None and held.parent is not None and held.parent is not self._root_node and not self._shown(held):
                    held = held.parent
                if held is not None:
                    setattr(self, name, held.iid)
        self._changed_rows()

    def _set_open(self, iid: str, open_: bool) -> None:
        self._nodes[iid].open = open_

    def _search_forget(self) -> None:
        self._close_branches(self._set_open)

    def _parent_id(self, iid: str) -> str:
        above = self._nodes[iid].parent
        assert above is not None
        return above.iid

    def _search_goto(self, iid: str) -> None:
        if not self._close_editor() or iid not in self._nodes:
            return
        self._clear_message()
        for above in textsearch.ancestors([iid], self._parent_id):
            self._nodes[above].open = True
        self._changed_rows()
        number = self._line_of(iid)
        if number >= 0:
            self._go(number)

    def _changed_rows(self) -> None:
        self._lines = self._index = None
        self._hot = -1
        if self._editing is not None:
            node = self._nodes.get(self._editing[0])
            if node is None or not self._shown(node):
                self._drop_editor()
        if self._message_at is not None and self._editing is None:
            self._clear_message()
        self.view.invalidate()

    # -- opening and loading ------------------------------------------------------------------------

    def is_open(self, iid: str) -> bool:
        return self._node(iid).open

    def expand(self, iid: str) -> None:
        node = self._node(iid)
        was = node.open
        node.open = True
        if node.loader is not None and not node.loaded and node.state != "loading":
            self._start_load(node)
        self._changed_rows()
        if not was and node.expandable:
            self._told_toggle(node, "<<TreeOpen>>", self.on_open)

    def collapse(self, iid: str) -> None:
        node = self._node(iid)
        if node is self._root_node or not node.open:
            return
        node.open = False
        for name in ("_cursor", "_anchor"):
            held = self._nodes.get(getattr(self, name))
            if held is not None and self._inside(held, node):
                setattr(self, name, iid)
        self._changed_rows()
        self._told_toggle(node, "<<TreeClose>>", self.on_close)

    def _told_toggle(self, node: _Node, event: str, callback: Callable[[str], Any] | None) -> None:
        if self._silent:
            return
        self.toggled = node.iid
        if callback is not None:
            callback(node.iid)
        if look.alive(self):
            self.event_generate(event)

    def expand_all(self, iid: str = "") -> None:
        """Open a node and everything below it. Nodes below that are not loaded yet stay closed."""
        top = self._node(iid)
        for node in self._subtree(top):
            if node is not top and (node.loader is None or node.loaded):
                node.open = True
        if iid:
            self.expand(iid)
        else:
            self._changed_rows()

    def collapse_all(self) -> None:
        for node in self._nodes.values():
            node.open = False
        for name in ("_cursor", "_anchor"):
            held = self._nodes.get(getattr(self, name))
            while held is not None and held.parent is not None and held.parent is not self._root_node:
                held = held.parent
            setattr(self, name, "" if held is None else held.iid)
        self._changed_rows()

    def _start_load(self, node: _Node) -> None:
        node.state, node.error = "loading", ""
        node.ticket = next(self._tickets)
        look.later(self, partial(self._run_loader, node, node.ticket), 10)  # after the busy row is drawn

    def _waiting_for(self, node: _Node, ticket: int) -> bool:
        return self._nodes.get(node.iid) is node and node.ticket == ticket and node.state == "loading"

    def _run_loader(self, node: _Node, ticket: int) -> None:
        if not self._waiting_for(node, ticket):
            return
        self.view.redraw()
        self.view.update_idletasks()
        if not self._waiting_for(node, ticket):
            return
        assert node.loader is not None
        try:
            children = node.loader(node.iid)
        except Exception as error:  # shown in the error row
            if self._waiting_for(node, ticket):
                self.finish_load(node.iid, error=error)
            return
        if children is not None and self._waiting_for(node, ticket):
            self.finish_load(node.iid, children)

    def load_token(self, iid: str) -> int:
        """A number for the load a node is waiting for, to hand to ``finish_load``."""
        return self._node(iid).ticket

    def finish_load(self, iid: str, children: Iterable[Mapping[str, Any]] = (), error: object = None,
                    token: int | None = None) -> bool:
        """Hand in what a loader that returned None was asked for, on the Tk thread. False, and nothing happens, when
        the node is gone, waits for nothing, or ``token`` is that of an earlier load. A faulty child is an error like one of the loader."""
        node = self._nodes.get(iid)
        if node is None or node.state != "loading" or (token is not None and token != node.ticket):
            return False
        if error is None:
            try:
                self._add_specs(children, node)
            except Exception as fault:  # shown in the error row
                error = fault
        if error is None:
            node.loaded, node.state = True, ""
        else:
            node.state, node.error = "error", str(error) or type(error).__name__
        self._changed_rows()
        return True

    def load_error(self, iid: str) -> str:
        """Why the last load of a node failed; "" when it did not."""
        return self._node(iid).error

    def reload(self, iid: str) -> None:
        """Drop the children of a node with a loader, and ask again (now when it is open, else at the next opening)."""
        node = self._node(iid)
        if node.loader is None:
            raise ValueError(f"the node {iid!r} has no loader")
        gone = [found for child in node.children for found in self._subtree(child)]
        node.children, node.order = [], None
        node.loaded, node.state, node.error = False, "", ""
        node.ticket = next(self._tickets)
        self._forget(gone, iid)
        if node.open:
            self._start_load(node)
            self._changed_rows()

    # -- choice -------------------------------------------------------------------------------------

    @property
    def selection(self) -> list[str]:
        return list(self._chosen)

    @property
    def cursor(self) -> str:
        """The node the keys act on; "" for none."""
        return self._cursor

    @property
    def column(self) -> str:
        """The key of the column the keys act on."""
        return self._columns[self._column].key

    @property
    def value(self) -> list[str]:
        return list(self._chosen)

    @value.setter
    def value(self, ids: Iterable[str] | str | None) -> None:
        wanted = [] if ids is None else [ids] if isinstance(ids, str) else [str(item) for item in ids]
        unknown = [item for item in wanted if item not in self._nodes]
        if unknown:
            raise ValueError(f"not nodes of this tree: {', '.join(map(repr, unknown))}")
        if len(wanted) > {"none": 0, "browse": 1}.get(self.selectmode, len(wanted)):
            raise ValueError(f"selectmode {self.selectmode!r} cannot take {len(wanted)} chosen nodes: {wanted!r}")
        if wanted:
            self._cursor = self._anchor = wanted[0]
        self._set_chosen(wanted)
        self.view.invalidate()

    def select(self, *ids: str) -> None:
        """Choose these nodes and no others, and bring the first one into view."""
        if self.selectmode == "none":
            unknown = [item for item in ids if item not in self._nodes]
            if unknown:
                raise ValueError(f"not nodes of this tree: {', '.join(map(repr, unknown))}")
        else:
            self.value = list(ids)
        if ids and ids[0] in self._nodes and look.alive(self):  # a callback may have removed it, or the tree
            self._cursor = self._anchor = ids[0]
            self.see(ids[0])

    def _set_chosen(self, ids: Sequence[str], write: bool = True) -> None:
        chosen = dict.fromkeys(ids)
        if list(chosen) == list(self._chosen):
            return
        self._chosen = chosen
        self.view.invalidate()
        if write and self._variable is not None:
            self._variable.set(tuple(chosen) if self.selectmode == "extended" else next(iter(chosen), ""))  # type: ignore[arg-type]
        if self._silent or not look.alive(self):
            return
        self._changed()
        if look.alive(self) and self.on_select is not None:
            self.on_select(self.selection)
        if look.alive(self):
            self.event_generate("<<TreeSelect>>")

    def _from_variable(self) -> None:
        raw = self.tk.globalgetvar(str(self._variable))
        if isinstance(raw, tuple):
            names = [str(item) for item in raw]
        elif self.selectmode == "extended":
            names = [str(item) for item in self.tk.splitlist(str(raw))]
        else:
            names = [str(raw)]
        names = [name for name in names if name in self._nodes and self.selectmode != "none"]
        if self.selectmode == "browse":
            names = names[:1]
        if names:
            self._cursor = self._anchor = names[0]
        self._set_chosen(names, write=False)

    def _go(self, number: int, extend: bool = False, keep: bool = False) -> None:
        """Make the node on a line the cursor. ``extend`` chooses from the anchor to it, ``keep`` leaves the choice."""
        lines = self._get_lines()
        iid = lines[number][0].iid
        self._cursor = iid
        if self.selectmode == "extended" and extend and self._line_of(self._anchor) >= 0:
            start = self._line_of(self._anchor)
            chosen = [node.iid for node, _level, kind in lines[min(start, number) : max(start, number) + 1] if kind == "node"]
            self._set_chosen(chosen)
        elif not (keep and self.selectmode == "extended"):
            self._anchor = iid
            if self.selectmode != "none":
                self._set_chosen([iid])
        if look.alive(self):
            self._scroll_to(iid)
            self.view.invalidate()

    def _toggle_chosen(self, iid: str) -> None:
        self._cursor = self._anchor = iid
        self._set_chosen([name for name in self._chosen if name != iid] if iid in self._chosen else [*self._chosen, iid])
        self.view.invalidate()

    # -- places -------------------------------------------------------------------------------------

    @property
    def row_height(self) -> int:
        return look.row_height(self)

    def column_width(self, key: str) -> int:
        """The width of a column in screen pixels."""
        self._column_of(key)
        return self._widths[key]

    def set_column_width(self, key: str, width: int) -> None:
        self._column_of(key)
        self._widths[key] = max(look.px(self, LEAST_WIDTH), ctl.whole(width, "width"))
        self.view.invalidate()

    def _size(self) -> tuple[int, int]:
        width, height = self.view.winfo_width(), self.view.winfo_height()
        if width < 4 or height < 4:
            return int(self.view.cget("width")), int(self.view.cget("height"))
        return width, height

    def _page(self) -> int:
        """How many whole rows fit under the headings."""
        return max(1, (self._size()[1] - self.row_height) // self.row_height)

    def _left_of(self, key: str) -> int:
        left = -self._xoff
        for column in self._columns:
            if column.key == key:
                break
            left += self._widths[column.key]
        return left

    def _column_at(self, x: int) -> int:
        """The number of the column at ``x``, or -1."""
        left = -self._xoff
        for number, column in enumerate(self._columns):
            if left <= x < left + self._widths[column.key]:
                return number
            left += self._widths[column.key]
        return -1

    def _grip_at(self, x: int) -> str:
        """The column whose right edge is at ``x``, or ""."""
        right, reach = -self._xoff, look.px(self, GRIP)
        for column in self._columns:
            right += self._widths[column.key]
            if abs(x - right) <= reach:
                return column.key
        return ""

    def _line_at(self, y: int) -> int:
        high = self.row_height
        number = self._top + (y - high) // high
        return number if y >= high and number < len(self._get_lines()) else -1

    def _top_of(self, number: int) -> int | None:
        """Where line ``number`` starts, or None while it is scrolled away."""
        high = self.row_height
        y = high + (number - self._top) * high
        return y if number >= self._top and y < self._size()[1] else None

    def heading_box(self, key: str) -> tuple[int, int, int, int]:
        """Left, top, width and height of a heading, in the view."""
        self._column_of(key)
        return self._left_of(key), 0, self._widths[key], self.row_height

    def cell_box(self, iid: str, key: str) -> tuple[int, int, int, int] | None:
        """Left, top, width and height of a cell in view, or None."""
        self._column_of(key)
        number = self._line_of(iid)
        top = None if number < 0 else self._top_of(number)
        return None if top is None else (self._left_of(key), top, self._widths[key], self.row_height)

    def _mark_left(self, level: int) -> int:
        return look.px(self, PAD // 2) + level * look.px(self, INDENT) - self._xoff

    def mark_box(self, iid: str) -> tuple[int, int, int, int] | None:
        """Where the open mark of a node is, or None when it has none or is not in view."""
        number = self._line_of(iid)
        top = None if number < 0 else self._top_of(number)
        if top is None or not self._expandable(self._nodes[iid]):
            return None
        return self._mark_left(self._get_lines()[number][1]), top, look.px(self, INDENT), self.row_height

    def _value_left(self, node: _Node, level: int) -> int:
        """Where the value of the first column starts, after the mark and the icon."""
        return self._mark_left(level) + look.px(self, INDENT) + (look.px(self, 16 + 6) if node.icon else 0) + look.px(self, 2)

    # -- scrolling ----------------------------------------------------------------------------------

    def _total_width(self) -> int:
        return sum(self._widths.values())

    def _clamp(self) -> None:
        self._top = max(0, min(self._top, len(self._get_lines()) - self._page()))
        self._xoff = max(0, min(self._xoff, self._total_width() - self._size()[0]))

    def scroll_y(self, *how: Any) -> None:
        """What a scrollbar calls: ``moveto fraction`` or ``scroll number units|pages``."""
        if not self._close_editor():
            return
        if how[0] == "moveto":
            self._top = round(float(how[1]) * len(self._get_lines()))
        else:
            self._top += int(how[1]) * (self._page() if str(how[2]).startswith("page") else 1)
        self._hot = -1
        self._clamp()
        self.view.invalidate()

    def scroll_x(self, *how: Any) -> None:
        if not self._close_editor():
            return
        if how[0] == "moveto":
            self._xoff = round(float(how[1]) * self._total_width())
        else:
            self._xoff += int(how[1]) * (self._size()[0] if str(how[2]).startswith("page") else look.px(self, 20))
        self._clamp()
        self.view.invalidate()

    def _wheel(self, steps: int, sideways: bool) -> str | None:
        before = (self._top, self._xoff)
        if sideways:
            self.scroll_x("scroll", steps, "units")
        else:
            self.scroll_y("scroll", steps, "units")
        return "break" if (self._top, self._xoff) != before else None  # at the end an outer frame may scroll

    def _scroll_to(self, iid: str) -> None:
        number = self._line_of(iid)
        if number < 0:
            return
        self._bring(number)
        self.view.invalidate()

    def _bring(self, number: int) -> None:
        """Scroll so that a line is in view, without asking for a draw."""
        if number < self._top:
            self._top = number
        elif number >= self._top + self._page():
            self._top = number - self._page() + 1

    def _show_column(self, key: str) -> None:
        left, width, view = self._left_of(key), self._widths[key], self._size()[0]
        if left < 0:
            self._xoff += left
        elif left + width > view:
            self._xoff += min(left, left + width - view)
        self._clamp()
        self.view.invalidate()

    def see(self, iid: str) -> None:
        """Open the nodes above ``iid`` and scroll to it."""
        node = self._node(iid)
        above = []
        while node.parent is not None and node.parent is not self._root_node:
            node = node.parent
            above.append(node)
        for found in reversed(above):
            if not found.open:
                found.open = True
                if found.loader is not None and not found.loaded and found.state != "loading":
                    self._start_load(found)
                self._changed_rows()
        self._scroll_to(iid)

    # -- mouse --------------------------------------------------------------------------------------

    def _press(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        number = self._line_at(event.y)  # before the edit ends: that may sort another row under the pointer
        line = self._get_lines()[number] if number >= 0 else None
        if not self._close_editor():
            return
        self._clear_message()
        if event.y < self.row_height:
            grip = self._grip_at(event.x)
            if grip:
                self._drag = (grip, self._widths[grip], event.x)
            else:
                number = self._column_at(event.x)
                self._held = self._columns[number].key if number >= 0 else ""
                self.view.invalidate()
            return
        if line is None or self._nodes.get(line[0].iid) is not line[0]:
            return
        node, level, kind = line
        if kind != "node":
            if kind == "error":
                self.expand(node.iid)
            return
        mark = self._mark_left(level)
        if self._expandable(node) and mark <= event.x < mark + look.px(self, INDENT):
            self._flip(node)
            return
        at = self._column_at(event.x)
        if at >= 0:
            self._column = at
        control, shift = bool(event.state & 0x4), bool(event.state & 0x1)
        number = self._line_of(node.iid)
        if number < 0:
            return
        if self.selectmode == "extended" and control:
            self._toggle_chosen(node.iid)
        else:
            self._go(number, extend=shift)
        if not look.alive(self):
            return
        column = self._columns[at] if at >= 0 else None
        if column is None or column.kind != "check" or not column.editable or control or shift or node.iid not in self._nodes:
            return
        if at == 0 and not 0 <= event.x - self._value_left(node, level) <= look.px(self, 20):
            return  # in the first column only the box toggles: the rest of the cell chooses the row
        self._toggle(node.iid, column.key)

    def _flip(self, node: _Node) -> None:
        if node.open:
            self.collapse(node.iid)
        else:
            self.expand(node.iid)

    def _double(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        number, at = self._line_at(event.y), self._column_at(event.x)
        if number >= 0:
            node, level, kind = self._get_lines()[number]
            column = self._columns[at] if at >= 0 else None
            mark = self._mark_left(level)
            on_mark = self._expandable(node) and mark <= event.x < mark + look.px(self, INDENT)
            if kind == "node" and not on_mark and (column is None or column.kind != "check" or not column.editable):
                if not self._close_editor():
                    return
                if column is not None and column.editable:
                    self.edit(node.iid, column.key)
                else:
                    self._activate(node)
                return
        self._press(event)  # anywhere else the second press is a press like the first

    def _activate(self, node: _Node) -> None:
        if node.expandable:
            self._flip(node)
        if self.on_activate is not None:
            self.on_activate(node.iid)

    def _dragged(self, event: tk.Event) -> None:
        if self._drag is not None and self.enabled:
            key, width, x = self._drag
            self.set_column_width(key, width + event.x - x)

    def _release(self, event: tk.Event) -> None:
        held, self._held, self._drag = self._held, "", None
        if not held or not self.enabled:
            return
        number = self._column_at(event.x)
        if 0 <= event.y < self.row_height and number >= 0 and self._columns[number].key == held and self._columns[number].sortable:
            if self._sort is None or self._sort[0] != held:
                self.sort(held)
            else:
                self.sort(None if self._sort[1] else held, not self._sort[1])
        self.view.invalidate()

    def _motion(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        head = event.y < self.row_height
        wanted = "sb_h_double_arrow" if head and self._grip_at(event.x) else ""
        if str(self.view.cget("cursor")) != wanted:
            self.view.configure(cursor=wanted)
        number = self._column_at(event.x)
        heading = self._columns[number].key if head and number >= 0 else ""
        hot = self._line_at(event.y)
        if (hot, heading) != (self._hot, self._hot_heading):
            self._hot, self._hot_heading = hot, heading
            if not self.view.classic:  # nothing lights up in a classic style
                self.view.invalidate()

    def _left_view(self, _event: tk.Event) -> None:
        if self._hot >= 0 or self._hot_heading:
            self._hot, self._hot_heading = -1, ""
            self.view.invalidate()

    # -- keyboard -----------------------------------------------------------------------------------

    _shift = _control = False  # the modifiers of the key being handled

    def _step(self, number: int, way: int) -> None:
        """The first node line at or after ``number`` going ``way``, else the last one before it."""
        lines = self._get_lines()
        number = max(0, min(len(lines) - 1, number))
        for direction in (way, -way):
            found = number
            while 0 <= found < len(lines):
                if lines[found][2] == "node":
                    self._go(found, extend=self._shift, keep=self._control)
                    return
                found += direction

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        key = event.keysym
        self._shift, self._control = bool(event.state & 0x1), bool(event.state & 0x4)
        if key in ("Shift_L", "Shift_R", "Control_L", "Control_R"):
            return None
        self._clear_message()
        if self._control and (key in ("Left", "Right") or (self._shift and key in ("Up", "Down"))):
            self._column_key(key)
            return "break"
        if not self._get_lines():
            return None
        here = self._line_of(self._cursor)
        if key in ("Up", "Down", "Prior", "Next", "Home", "End"):
            moves = {"Up": -1, "Down": 1, "Prior": -self._page(), "Next": self._page()}
            if key in ("Home", "End"):
                self._step(0 if key == "Home" else len(self._get_lines()) - 1, 1 if key == "Home" else -1)
            elif here < 0:
                self._step(0, 1)
            else:
                self._step(here + moves[key], 1 if moves[key] > 0 else -1)
            return "break"
        if self._control and key.lower() == "a":
            if self.selectmode == "extended":
                self._set_chosen(self.visible_ids())
            return "break"
        if here < 0:
            return None
        node = self._nodes[self._cursor]
        if key == "Left":
            if node.open and self._expandable(node):
                self.collapse(node.iid)
            elif node.parent is not None and node.parent is not self._root_node:
                self._go(self._line_of(node.parent.iid))
        elif key == "Right":
            if self._expandable(node) and (not node.open or node.state == "error"):
                self.expand(node.iid)
            elif node.open and self._below(node):
                self._go(self._line_of(self._below(node)[0].iid))
        elif key in ("asterisk", "KP_Multiply"):
            self.expand_all(node.iid)
        elif key == "space":
            self._space(node)
        elif key in ("F2", "Return", "KP_Enter"):
            column = self._columns[self._column]
            if key == "F2" and not column.editable:
                column = next((c for c in self._columns if c.editable and c.kind != "check"), column)
            if column.editable:
                self.edit(node.iid, column.key)
            elif key != "F2":
                self._activate(node)
        else:
            return None
        return "break"

    def _space(self, node: _Node) -> None:
        column = self._columns[self._column]
        if not (column.editable and column.kind == "check"):
            column = next((c for c in self._columns if c.editable and c.kind == "check"), column)
        if column.editable and column.kind == "check" and not self._control:
            self._toggle(node.iid, column.key)
        elif self.selectmode == "extended":
            self._toggle_chosen(node.iid)
        elif self.selectmode == "browse":
            self._set_chosen([node.iid])

    def _column_key(self, key: str) -> None:
        """Control with Left or Right picks the column, or with Shift resizes it; with Shift, Up or Down sorts by it."""
        column = self._columns[self._column]
        if key in ("Left", "Right"):
            way = 1 if key == "Right" else -1
            if self._shift:
                self.set_column_width(column.key, self._widths[column.key] + way * look.px(self, 20))
            else:
                self._column = max(0, min(len(self._columns) - 1, self._column + way))
            self._show_column(self.column)
        elif column.sortable:
            descending = key == "Down"
            self.sort(None if self._sort == (column.key, descending) else column.key, descending)

    # -- editing ------------------------------------------------------------------------------------

    @property
    def editor(self) -> tk.Widget | None:
        """The entry or combo box over the cell being edited, or None."""
        return self._editor

    @property
    def editing(self) -> tuple[str, str] | None:
        """The node id and column of the cell being edited, or None."""
        return self._editing

    @property
    def message(self) -> str:
        """Why the last value was refused, as shown at its cell; "" when nothing is shown."""
        return "" if self._message_at is None or self._message is None else str(self._message.cget("text"))

    def edit(self, iid: str, key: str) -> bool:
        """Open the editor on a cell, or toggle a check cell. False when the cell cannot be edited or the toggle was
        refused."""
        column = self._by_key.get(key)
        if not self.enabled or iid not in self._nodes or column is None or not column.editable:
            return False
        if not self._close_editor():
            return False
        self._clear_message()
        self.see(iid)
        if iid not in self._nodes or self._line_of(iid) < 0:
            return False
        self._cursor = iid
        self._column = self._columns.index(column)
        self._show_column(key)
        if column.kind == "check":
            return self._toggle(iid, key)
        value = self._nodes[iid].values[key]
        shown = "" if value is None else str(value)
        editor: ttk.Entry
        if column.kind == "choice":
            editor = ttk.Combobox(self, values=list(column.choices), state="readonly", style=self._editor_style("TCombobox"))
            editor.set(shown)
            editor.bind("<<ComboboxSelected>>", lambda _event: self._finish(True))
            for sequence, turn in self._wheel_bindings():  # ttk would step the value; the wheel is for the tree
                editor.bind(sequence, lambda event, turn=turn: (turn(event), "break")[1])
        else:
            editor = ttk.Entry(self, style=self._editor_style("TEntry"), font="TkDefaultFont",
                               justify={"e": "right", "center": "center"}.get(column.anchor, "left"))
            editor.insert(0, shown)
            editor.select_range(0, tk.END)
            editor.bind("<FocusOut>", lambda _event: self._focus_left(editor))
        for sequence in ("<Return>", "<KP_Enter>"):
            editor.bind(sequence, lambda _event: (self._finish(True), "break")[1])
        editor.bind("<Escape>", lambda _event: (self._finish(False), "break")[1])
        editor.bind("<Tab>", lambda _event: self._tab(1))
        for sequence in ("<Shift-Tab>", "<ISO_Left_Tab>"):
            editor.bind(sequence, lambda _event: self._tab(-1))
        self._editor, self._editing, self._initial = editor, (iid, key), editor.get()
        self._place_editor()
        editor.focus_force()
        return True

    def _editor_style(self, kind: str) -> str:
        palette = look.colours(self, self._override)
        return look.entry_style(self, palette, kind, look.chosen(self, palette, False)[0])

    def _place_editor(self) -> None:
        if self._editor is None or self._editing is None:
            return
        iid, key = self._editing
        box = self.cell_box(iid, key)
        if box is None:  # no room for the row: what is typed is kept until there is
            self._editor.place_forget()
            return
        x, y, width, height = box
        if key == self._columns[0].key:
            number = self._line_of(iid)
            start = self._value_left(self._nodes[iid], self._get_lines()[number][1]) - look.px(self, 4)
            x, width = start, max(look.px(self, 80), x + width - start)
        view = self._size()[0]
        width = min(width, view)
        x = max(0, min(x, view - width))
        self._editor.place(x=self.view.winfo_x() + x, y=self.view.winfo_y() + y, width=width, height=height - look.px(self, 1))

    def _focus_left(self, editor: tk.Widget) -> None:
        if self._editor is editor and not self._asking:
            self._close_editor()

    def _finish(self, commit: bool) -> bool:
        """Take or drop what is typed. False when the editor stays open."""
        editor, at = self._editor, self._editing
        if editor is None or at is None:
            return True
        if not commit:
            self._drop_editor()
            return True
        if self._asking:
            return False
        iid, key = at
        text = editor.get()  # type: ignore[attr-defined]
        if text == self._initial:  # the cell may hold more digits than it shows: what was not typed is not written
            self._drop_editor()
            return True
        try:
            value = self._by_key[key].parse(text)
        except ValueError as error:
            self._show_message(str(error), at)
            return False
        self._asking = True
        try:
            reason = self._verdict(iid, key, value)
        finally:
            self._asking = False
        if not look.alive(self) or self._editor is not editor:  # the program took the tree, node or editor away when asked
            return True
        if reason:
            self._show_message(reason, at)
            return False
        self._drop_editor()
        self._store(iid, key, value)
        return True

    def _close_editor(self) -> bool:
        """Keep a good value and drop a bad one: the user went elsewhere. False when a callback destroyed the tree."""
        if self._editor is not None and not self._finish(True):
            self._drop_editor()
        return look.alive(self)

    def _drop_editor(self) -> None:
        editor, self._editor, self._editing = self._editor, None, None
        if editor is None:
            return
        self._clear_message()
        if str(self.tk.call("focus")) == str(editor):
            self.view.focus_set()  # Tk would give the keyboard to the window, and the arrow keys would be dead
        editor.destroy()

    def _tab(self, step: int) -> str:
        if self._editing is None:
            return "break"
        iid, key = self._editing
        keys = [column.key for column in self._columns if column.editable and column.kind != "check"]
        rows = self.visible_ids()
        spot = rows.index(iid) * len(keys) + keys.index(key) + step
        if not self._finish(True):
            return "break"
        if 0 <= spot < len(rows) * len(keys):
            look.later(self, partial(self.edit, rows[spot // len(keys)], keys[spot % len(keys)]))
        return "break"

    def _verdict(self, iid: str, key: str, value: Any) -> str:
        """Why the program refuses a value; "" when it takes it."""
        if self.validate is None:
            return ""
        reason = self.validate(iid, key, value)
        if isinstance(reason, str):
            return reason
        return "This value is not accepted." if reason is False else ""

    def _toggle(self, iid: str, key: str) -> bool:
        value = not self._nodes[iid].values[key]
        reason = self._verdict(iid, key, value)
        if not look.alive(self) or iid not in self._nodes:
            return False
        if reason:
            self._show_message(reason, (iid, key))
            return False
        self._store(iid, key, value)
        return True

    def _store(self, iid: str, key: str, value: Any) -> None:
        node = self._nodes[iid]
        old = node.values[key]
        if old == value and type(old) is type(value):
            return
        node.values[key] = value
        assert node.parent is not None
        node.parent.order = None
        self._changed_data()
        self.last_edit = (iid, key, old, value)
        if self.on_edit is not None:
            self.on_edit(iid, key, old, value)
        if look.alive(self):
            self.event_generate("<<CellEdited>>")

    def _show_message(self, text: str, at: tuple[str, str]) -> None:
        if self._message is None:
            self._message = tk.Label(self, borderwidth=0, padx=look.px(self, 8), pady=look.px(self, 3), font=look.font(self))
        palette = look.colours(self, self._override)
        self._message.configure(text=text, background=palette["danger"], foreground=palette["accent_text"])
        self._message_at = at
        self._place_message()

    def _place_message(self) -> None:
        """Under the cell, or above it when there is no room below."""
        if self._message is None or self._message_at is None:
            return
        box = self.cell_box(*self._message_at)
        if box is None:
            self._message.place_forget()
            return
        x, y, _width, height = box
        high, wide = self._message.winfo_reqheight(), self._message.winfo_reqwidth()
        below = y + height + look.px(self, 2)
        if below + high > self._size()[1]:
            below = y - high - look.px(self, 2)
        self._message.place(x=self.view.winfo_x() + max(0, min(x, self._size()[0] - wide)), y=self.view.winfo_y() + below)
        self._message.lift()

    def _clear_message(self) -> None:
        self._message_at = None
        if self._message is not None:
            self._message.place_forget()

    # -- drawing ------------------------------------------------------------------------------------

    def _draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        view, high = self.view, self.row_height
        if self._editing is not None:  # rows loaded above it or a smaller window must not take the editor away
            number = self._line_of(self._editing[0])
            if number >= 0:
                self._bring(number)
        self._clamp()
        lines, total, page = self._get_lines(), self._total_width(), self._page()
        count = len(lines)
        self._show_vbar(str(self._top / count if count else 0.0), str(min(1.0, (self._top + page) / count) if count else 1.0))
        self._show_hbar(str(self._xoff / total), str(min(1.0, (self._xoff + width) / total)))
        for number in range(self._top, min(count, self._top + (height - high) // high + 1)):
            self._draw_line(number, high + (number - self._top) * high, width, palette)
        if not lines:
            view.create_text(width / 2, high * 2, text=textsearch.NO_MATCHES if self._nodes else EMPTY, font=view.font(), fill=palette["text_muted"])
        self._draw_headings(width, palette)
        self._place_editor()
        self._place_message()

    def _draw_headings(self, width: int, palette: dict[str, str]) -> None:
        view, high, pad = self.view, self.row_height, self.view.px(PAD)
        font, left, classic = look.heading_font(view), -self._xoff, view.classic
        for column in self._columns:
            wide = self._widths[column.key]
            right = left + wide
            if right > 0 and left < width:
                if classic:
                    press.classic_button(view, left, 0, right, high, palette, held=self._held == column.key, corners="none")
                    ink = palette["text"] if view.enabled else palette["text_disabled"]
                else:
                    active = column.key in (self._hot_heading, self._held)
                    ink = view.ink(palette, "text" if active else "text_muted")
                sorted_here = self._sort is not None and self._sort[0] == column.key
                arrow = view.px(14) if sorted_here else 0
                text = ctl.fit_text(font, column.heading, wide - 2 * pad - arrow)
                x = {"w": left + pad, "center": (left + right - arrow) / 2, "e": right - pad - arrow}[column.anchor]
                view.create_text(x, high / 2, text=text, anchor=column.anchor, font=font, fill=ink)
                if sorted_here:
                    assert self._sort is not None
                    view.chevron(right - pad - view.px(5), high / 2, ink, "down" if self._sort[1] else "up", 3.5)
                if not classic:
                    view.create_line(right - 1, view.px(8), right - 1, high - view.px(8), fill=palette["border"])
            left = right
        if classic and left < width:
            press.classic_button(view, left, 0, width + view.px(8), high, palette, corners="none")
        elif not classic:
            view.create_line(0, high - 1, width, high - 1, fill=palette["border"])

    def _draw_line(self, number: int, y: int, width: int, palette: dict[str, str]) -> None:
        view, high, pad, font = self.view, self.row_height, self.view.px(PAD), self.view.font()
        node, level, kind = self._get_lines()[number]
        middle = y + high / 2
        chosen = kind == "node" and node.iid in self._chosen
        ink = view.ink(palette)
        if chosen:
            fill, chosen_ink = look.chosen(view, palette, view.focused)
            if not view.enabled:
                fill, chosen_ink = palette["window"], palette["text_disabled"]
            ink = chosen_ink
            if view.classic:
                view.create_rectangle(0, y, width, y + high, fill=fill, width=0)
            else:
                view.round_rect(0, y + view.px(1), width, y + high - view.px(1), view.px(6), fill=fill)
        elif number == self._hot and kind == "node" and view.enabled and not view.classic:
            view.create_rectangle(0, y, width, y + high, fill=look.lit(view, palette), width=0)
        rule = palette["window"] if view.classic else look.blend(view, palette["border"], palette["surface"], 0.4)
        view.create_line(0, y + high - 1, width, y + high - 1, fill=rule)
        first = self._widths[self._columns[0].key] - self._xoff
        if kind != "node":
            x = self._value_left(node, level) if kind == "error" else self._mark_left(level) + view.px(INDENT + 2)
            x = x - (view.px(16 + 6) if kind == "error" and node.icon else 0)
            text = BUSY if kind == "busy" else f"Could not load: {node.error}. Click to retry.".replace("\n", " ")
            colour = view.ink(palette, "text_muted" if kind == "busy" else "danger")
            view.create_text(x, middle, text=ctl.fit_text(font, text, width - x - pad), anchor="w", font=font, fill=colour)
            return
        left = -self._xoff
        for at, column in enumerate(self._columns):
            wide = self._widths[column.key]
            right = left + wide
            if right > 0 and left < width:
                start = left + pad
                if at == 0:
                    start = self._value_left(node, level)
                    mark = self._mark_left(level)
                    if self._expandable(node) and mark + view.px(INDENT) <= right:
                        self._draw_mark(mark + view.px(INDENT) / 2, middle, node.open, palette, ink if chosen else "")
                    if node.icon and start <= right:
                        size = view.px(16)
                        view.stamp(icons.image(view, node.icon, size, ink), start - view.px(6) - size, middle - size / 2)
                value = node.values[column.key]
                if column.kind == "check":
                    if value is not None:
                        size = view.px(16)
                        box_left = start if at == 0 else (left + right - size) / 2
                        if box_left + size <= right:
                            self._draw_check(round(box_left), round(middle - size / 2), size, value, palette)
                else:
                    text = textsearch.one_line(column.display(value))
                    x = {"w": start, "center": (start + right - pad) / 2, "e": right - pad}[column.anchor]
                    fitted = ctl.fit_text(font, text, right - pad - start)
                    view.create_text(x, middle, text=fitted, anchor=column.anchor, font=font, fill=ink)
                    found = textsearch.shown_spans(text, fitted, self._query) if self._query else []
                    if found:
                        wide_text = 0 if column.anchor == "w" else font.measure(fitted)
                        textsearch.draw(view, x - (wide_text if column.anchor == "e" else wide_text / 2), middle, fitted, found, font, *textsearch.colours(palette, fill if chosen else ""))
            left = right
        if node.iid == self._cursor:
            column = self._columns[self._column]
            x = self._left_of(column.key)
            end = first if self._column == 0 else x + self._widths[column.key]
            view.ring(x + 1, y + 1, end - 1, y + high - 1, palette, view.px(4))

    def _draw_mark(self, cx: float, cy: float, open_: bool, palette: dict[str, str], chosen_ink: str) -> None:
        view = self.view
        ink = chosen_ink or view.ink(palette, "text_muted")
        if paint.shape_of(view).name != "win95":
            view.chevron(cx, cy, ink, "down" if open_ else "right", 3.5)
            return
        unit = paint.unit_of(view)  # a box with a plus or a minus
        left, top = round(cx) - 4 * unit, round(cy) - 4 * unit
        line = view.ink(palette)
        view.create_rectangle(left, top, left + 9 * unit, top + 9 * unit, fill=palette["border"], width=0)
        view.create_rectangle(left + unit, top + unit, left + 8 * unit, top + 8 * unit, fill=palette["surface"], width=0)
        view.create_rectangle(left + 2 * unit, top + 4 * unit, left + 7 * unit, top + 5 * unit, fill=line, width=0)
        if not open_:
            view.create_rectangle(left + 4 * unit, top + 2 * unit, left + 5 * unit, top + 7 * unit, fill=line, width=0)

    def _draw_check(self, left: int, top: int, size: int, on: bool, palette: dict[str, str]) -> None:
        view = self.view
        if view.classic:  # a white box that lies in, with a dark mark
            view.round_rect(left, top, left + size, top + size, 0, fill=palette["surface" if view.enabled else "surface_alt"], relief="sunken")
            ink = look.style_colour(view, "mark", palette["text"]) if view.enabled else palette["text_disabled"]
        else:
            if not view.enabled:
                fill = palette["text_disabled" if on else "surface_alt"]
                edge = palette["text_disabled" if on else "border"]
            else:
                fill = palette["accent" if on else "surface"]
                edge = fill if on else look.blend(view, palette["border"], palette["text_muted"], 0.45)
            view.round_rect(left, top, left + size, top + size, size * 0.28, fill=fill, outline=edge, width=max(1.0, view.px(14) / 10))
            ink = palette["accent_text" if view.enabled else "surface"]
        if not on:
            return
        shapes, thick = [[(0.27, 0.52), (0.43, 0.68), (0.74, 0.35)]], max(1.6, size * 0.11)
        if paint.shape_of(view).cross:
            shapes, thick = [[(0.3, 0.3), (0.7, 0.7)], [(0.3, 0.7), (0.7, 0.3)]], max(2.0, size / 5)
        view.stamp(paint.strokes(view, size, size, [([(x * size, y * size) for x, y in shape], thick, ink) for shape in shapes]), left, top)


__all__ = ["BUSY", "KINDS", "LEAST_WIDTH", "TreeColumn", "TreeTable"]
