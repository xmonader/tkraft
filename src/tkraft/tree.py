"""Trees and lists with check boxes and editable cells. Standard library only.

``DataTree``        a tree with columns. Each node has a text, a value for each column and an optional check
                    box; a parent's box shows ``on``, ``off`` or ``mixed`` from its children (``tristate``),
                    and checking a parent checks all its children. With ``editable`` the cells are edited
                    in place (F2, double click or Enter; Tab goes to the next cell, Escape cancels).
                    Rows may come from a model with an id column and a parent column.
``CheckedTree``     a ``DataTree`` that starts with its check boxes on.
``CheckedList``     a list of items with a check box each; ``value`` is the list of checked items.
``MultiCombobox``   a box that lists the checked items of a ``CheckedList`` in a drop-down; ``value`` is a list.

Each has ``value``, ``watch``, ``unwatch``, ``set_enabled`` and an ``on_change`` attribute, like the
widgets of ``fields``.
"""

from __future__ import annotations

import itertools
import tkinter as tk
from collections.abc import Callable, Collection, Iterable, Iterator
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from . import cells as cells
from . import look as look
from . import model as models

SELECT_MODES = ("browse", "extended", "none")
_STYLES = itertools.count(1)


def _node_id(value: Any) -> str:
    """The id of a node as the tree keeps it; "" for none (0 is an id)."""
    return "" if value is None else str(value)


class DataTree(look.Watchable, models.ModelClient, tk.Frame):
    """A tree with columns, check boxes and editable cells."""

    def __init__(
        self,
        master: tk.Misc,
        columns: Iterable[Any] = (),
        nodes: Iterable[dict[str, Any]] = (),
        checkboxes: bool = False,
        tristate: bool = True,
        editable: bool = False,
        selectmode: str = "browse",
        heading: str = "",
        model: Any = None,
        id_key: str = "id",
        parent_key: str = "parent",
        text_key: str = "",
        state: str = "normal",
        **options: Any,
    ) -> None:
        super().__init__(master, borderwidth=0, highlightthickness=0, **{k: v for k, v in options.items() if k in {"background"} and v})
        for name in ("background", "foreground", "font"):
            options.pop(name, None)
        if options:
            raise TypeError(f"{type(self).__name__} does not take {', '.join(sorted(options))}")
        if selectmode not in SELECT_MODES:
            raise ValueError(f"selectmode must be one of {', '.join(SELECT_MODES)}, not {selectmode!r}")
        self._init_watch()
        self.checkboxes = bool(checkboxes)
        self.tristate = bool(tristate)
        self.editable = bool(editable)
        self.heading = heading
        self.id_key, self.parent_key, self.text_key = id_key, parent_key, text_key
        self.first_weekday = 0
        self._columns = [models.Column.of(spec) for spec in columns]
        self._state = state if state in {"normal", "disabled"} else "normal"
        self._override: dict[str, str] | None = None
        self._data: dict[str, dict[str, Any]] = {}
        self._counter = itertools.count(1)
        self._images: dict[str, tk.PhotoImage] = {}
        self._editor: cells.CellEditor | None = None
        self._edit_at = ("", "")  # the node and column of the editor
        self._source_iids: list[str] = []
        self._style_name = f"TkRadTree{next(_STYLES)}"
        self.on_check: Callable[[str, str], Any] | None = None
        self.on_select: Callable[[list[str]], Any] | None = None
        self.on_edit: Callable[[str, str, Any], Any] | None = None
        self.on_validate: Callable[[str, str, Any], Any] | None = None
        self.on_activate: Callable[[str], Any] | None = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(self, show="tree headings" if self._columns or heading else "tree", selectmode=selectmode)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.hbar = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=look.hide_when_not_needed(self.vbar), xscrollcommand=look.hide_when_not_needed(self.hbar))
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.vbar.grid_remove()
        self.hbar.grid(row=1, column=0, sticky="ew")
        self.hbar.grid_remove()
        self._configure_columns()
        self.tree.bind("<Button-1>", self._click, add="+")
        self.tree.bind("<space>", self._space)
        self.tree.bind("<F2>", self._begin_edit_key)
        self.tree.bind("<Return>", self._return)
        self.tree.bind("<Double-1>", self._double, add="+")
        self.tree.bind("<<TreeviewSelect>>", self._selected, add="+")
        self.tree.bind("<Configure>", lambda _e: self._close_editor(), add="+")
        self.tree.bind("<MouseWheel>", lambda _e: self._close_editor(), add="+")
        self._restyle()
        look.follow(self, self._restyle)
        self._silent += 1
        try:
            if model is not None:
                self.model = model
            else:
                self._load_nodes(nodes)
        finally:
            self._silent -= 1
        if self._state == "disabled":
            self.set_enabled(False)

    # -- look
    def apply_palette(self, palette: dict[str, str] | None) -> None:
        """Colours the designer chose for the preview; a running program gets them from its theme."""
        self._override = palette
        self._restyle()

    def _restyle(self) -> None:
        if not self.winfo_exists():
            return
        palette = look.colours(self, self._override)
        themed = look.themed(self, self._override)
        self._images = look.check_images(self, palette) if self.checkboxes else {}
        picture = next(iter(self._images.values())).height() if self._images else 0
        name = look.tree_style(self, palette if themed else None, self._style_name + ("c" if themed else "r"), look.row_height(self, picture))
        self.tree.configure(style=name)
        self._measure_columns()
        for iid in self._data:
            self._show_check(iid)

    def _configure_columns(self) -> None:
        ids = [column.key for column in self._columns]
        self.tree.configure(columns=ids, displaycolumns=ids)
        self.tree.heading("#0", text=self.heading, anchor="w")
        for column in self._columns:
            self.tree.heading(column.key, text=column.heading, anchor=column.anchor)
            self.tree.column(column.key, anchor=column.anchor, stretch=True)
        self._measure_columns()

    def _measure_columns(self) -> None:
        font = tkfont.nametofont("TkHeadingFont")
        pad = look.px(self, 24)
        self.tree.column("#0", minwidth=font.measure(self.heading) + pad, width=max(look.px(self, 160), font.measure(self.heading) + pad + 40))
        for column in self._columns:
            wanted = font.measure(column.heading) + pad
            self.tree.column(column.key, minwidth=wanted, width=max(wanted, look.px(self, column.width) if column.width else wanted + look.px(self, 40)))

    @property
    def columns(self) -> list[models.Column]:
        return list(self._columns)

    # -- nodes
    def _load_nodes(self, nodes: Iterable[dict[str, Any]]) -> None:
        pending = [dict(node) for node in nodes]
        ids = {_node_id(node.get("id")) for node in pending} - {""}
        done: set[str] = set()
        for node in pending:
            parent = _node_id(node.get("parent"))
            if parent and parent not in ids:
                raise ValueError(f"The node {node.get('id')!r} has an unknown parent {parent!r}")
        while pending:
            before = len(pending)
            rest = []
            for node in pending:
                parent = _node_id(node.get("parent"))
                if parent and parent not in done:
                    rest.append(node)
                    continue
                values = node.get("values", ())
                if isinstance(values, (list, tuple)):
                    values = {column.key: value for column, value in zip(self._columns, values)}
                if self._columns:
                    values = {
                        column.key: column.coerce(values.get(column.key)) if values.get(column.key) not in (None, "") or column.type == "text" else None
                        for column in self._columns
                    }
                iid = self._insert_node(
                    parent, str(node.get("text", "")), values, bool(node.get("checked", False)),
                    _node_id(node.get("id")) or self._free_id(ids), bool(node.get("open", False)), "end",
                )
                done.add(iid)
            pending = rest
            if len(pending) == before:
                raise ValueError(f"The nodes {', '.join(repr(n.get('id')) for n in pending)} are in a cycle of parents")
        for iid in done:
            if self.tree.get_children(iid):
                self._show_check(iid)  # once all its children are there, not at each of them

    def add(
        self, parent: str = "", text: str = "", values: Any = None, checked: bool = False, iid: str | None = None,
        open: bool = False, index: Any = "end",
    ) -> str:
        """Add a node under ``parent`` ("" for the top) and return its id."""
        if parent and parent not in self._data:
            raise KeyError(f"There is no node {parent!r}")
        iid = self._insert_node(parent, text, values, checked, iid or self._free_id(), open, index)
        if parent:
            self._show_check_chain(parent)
        return iid

    def _free_id(self, taken: Collection[str] = ()) -> str:
        return next(iid for iid in (f"n{n}" for n in self._counter) if iid not in self._data and iid not in taken)

    def _insert_node(self, parent: str, text: str, values: Any, checked: bool, iid: str, open: bool, index: Any) -> str:
        if iid in self._data:
            raise ValueError(f"There is already a node {iid!r}")
        if isinstance(values, (list, tuple)):
            values = {column.key: value for column, value in zip(self._columns, values)}
        stored = {column.key: (values or {}).get(column.key) for column in self._columns}
        self._data[iid] = {"text": str(text), "values": stored, "checked": bool(checked)}
        self.tree.insert(parent, index, iid=iid, text=str(text), open=open)
        self._show(iid)
        return iid

    def delete(self, iid: str) -> None:
        """Remove a node and everything under it."""
        if iid not in self._data:
            raise KeyError(f"There is no node {iid!r}")
        self._close_editor()  # an editor on a node that goes away has nothing to write to
        parent = self.tree.parent(iid)
        for gone in [iid, *self._descendants(iid)]:
            self._data.pop(gone, None)
        self.tree.delete(iid)
        if parent:
            self._show_check_chain(parent)
        self._changed()

    def clear(self) -> None:
        self._close_editor()
        self._empty()

    def _empty(self) -> None:
        self.tree.delete(*self.tree.get_children(""))
        self._data.clear()

    def child_ids(self, iid: str = "") -> list[str]:
        return list(self.tree.get_children(iid))

    def parent(self, iid: str) -> str:
        return str(self.tree.parent(iid))

    def get(self, iid: str) -> dict[str, Any]:
        """A copy of a node: ``text``, ``values`` (typed, by column key), ``checked`` and ``parent``."""
        node = self._data[iid]
        return {"text": node["text"], "values": dict(node["values"]), "checked": self.state(iid) == "on", "parent": self.parent(iid)}

    def set_text(self, iid: str, text: str) -> None:
        self._data[iid]["text"] = str(text)
        self._show(iid)

    def set_value(self, iid: str, key: str, value: Any) -> None:
        if key not in self._data[iid]["values"]:
            raise KeyError(f"There is no column {key!r}")
        self._data[iid]["values"][key] = value
        self._show(iid)

    def expand(self, iid: str, open: bool = True) -> None:
        self.tree.item(iid, open=open)

    def _descendants(self, iid: str) -> Iterator[str]:
        for child in self.tree.get_children(iid):
            yield child
            yield from self._descendants(child)

    def _walk(self, iid: str = "") -> Iterator[str]:
        for child in self.tree.get_children(iid):
            yield child
            yield from self._walk(child)

    def _visible(self, iid: str = "") -> Iterator[str]:
        for child in self.tree.get_children(iid):
            yield child
            if self.tree.item(child, "open"):
                yield from self._visible(child)

    def _show(self, iid: str) -> None:
        node = self._data[iid]
        shown = [column.display(node["values"].get(column.key)) for column in self._columns]
        self.tree.item(iid, text=node["text"], values=shown)
        self._show_check(iid)

    # -- check boxes
    def state(self, iid: str) -> str:
        """``on``, ``off`` or ``mixed``."""
        if not self.checkboxes:
            return "off"
        if self.tristate:
            kids = self.tree.get_children(iid)
            if kids:
                states = {self.state(kid) for kid in kids}
                if states == {"on"}:
                    return "on"
                return "off" if states == {"off"} else "mixed"
        return "on" if self._data[iid]["checked"] else "off"

    def _show_check(self, iid: str) -> None:
        if self.checkboxes and self._images and self.tree.exists(iid):
            self.tree.item(iid, image=self._images[self.state(iid)])

    def _show_check_chain(self, iid: str) -> None:
        """Refresh a node's picture and its ancestors' (their state follows their children)."""
        while iid:
            self._show_check(iid)
            iid = self.parent(iid)

    def set_checked(self, iid: str, checked: bool = True) -> None:
        """Check or uncheck a node (and, with ``tristate``, everything under it)."""
        if iid not in self._data:
            raise KeyError(f"There is no node {iid!r}")
        before = self.state(iid)
        self._set_flag(iid, bool(checked))
        for gone in [iid, *self._descendants(iid)]:
            self._show_check(gone)
        self._show_check_chain(self.parent(iid))
        if self.state(iid) != before:
            if self.on_check is not None:
                self.on_check(iid, self.state(iid))
            self._changed()

    def _set_flag(self, iid: str, flag: bool) -> None:
        self._data[iid]["checked"] = flag
        if self.tristate:
            for kid in self.tree.get_children(iid):
                self._set_flag(kid, flag)

    def toggle(self, iid: str) -> None:
        self.set_checked(iid, self.state(iid) != "on")

    @property
    def value(self) -> list[str]:
        """The ids of the nodes whose box is on, in tree order."""
        if not self.checkboxes:
            return []
        return [iid for iid in self._walk() if self.state(iid) == "on"]

    @value.setter
    def value(self, ids: Iterable[str] | None) -> None:
        wanted = [] if ids is None else [str(item) for item in ids]
        unknown = [item for item in wanted if item not in self._data]
        if unknown:
            raise ValueError(f"Not nodes of this tree: {', '.join(map(repr, unknown))}")
        self._silent += 1
        try:
            for iid in self._data:
                self._data[iid]["checked"] = False
            for iid in wanted:
                self._set_flag(iid, True)
            for iid in self._data:
                self._show_check(iid)
        finally:
            self._silent -= 1
        self._changed()

    @property
    def checked_leaves(self) -> list[str]:
        """The checked nodes that have no children."""
        return [iid for iid in self._walk() if not self.tree.get_children(iid) and self.state(iid) == "on"]

    @property
    def selection(self) -> list[str]:
        return list(self.tree.selection())

    def select(self, iid: str) -> None:
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.see(iid)

    def _apply_enabled(self) -> None:
        self._state = "normal" if self.enabled else "disabled"
        self.tree.state(["!disabled"] if self.enabled else ["disabled"])

    def _selected(self, _event: tk.Event) -> None:
        if self.on_select is not None:
            self.on_select(self.selection)

    # -- mouse and keys
    def _click(self, event: tk.Event) -> str | None:
        self._close_editor()
        if not self.enabled or not self.checkboxes:
            return None
        iid = self.tree.identify_row(event.y)
        if iid and self._on_box(iid, event.x):
            self.select(iid)
            self.toggle(iid)
            return "break"
        return None

    def _on_box(self, iid: str, x: int) -> bool:
        """Whether a click at ``x`` in the row of ``iid`` is on its check box (judged at mid height: the
        top and bottom edge of a row belong to no element)."""
        box = self.tree.bbox(iid)
        return bool(box) and "image" in str(self.tree.identify_element(x, box[1] + box[3] // 2))

    def _space(self, _event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        if not self.checkboxes:
            return self._space_cell()
        for iid in self.selection or [self.tree.focus()]:
            if iid:
                self.toggle(iid)
        return "break"

    def _space_cell(self) -> str | None:
        """Without boxes on the nodes, Space toggles the first check box column of the row with the focus."""
        iid = self.tree.focus()
        column = next((c for c in self._columns if c.editable and c.editor_kind == "check"), None)
        if not self.editable or not iid or column is None:
            return None
        self.edit(iid, column.key)
        return "break"

    def _double(self, event: tk.Event) -> str | None:
        iid = self.tree.identify_row(event.y)
        if not iid or not self.enabled:
            return None
        column = self.tree.identify_column(event.x)
        if self.editable and column != "#0":
            key = self._columns[int(column[1:]) - 1].key
            self.edit(iid, key)
            return "break"
        if self.on_activate is not None and self.tree.identify_element(event.x, event.y) != "Treeitem.indicator":
            self.on_activate(iid)
        return None

    def _return(self, _event: tk.Event) -> str | None:
        iid = self.tree.focus()
        if not iid or not self.enabled:
            return None
        if self.editable:
            return self._begin_edit_key(_event)
        if self.on_activate is not None:
            self.on_activate(iid)
        return "break"

    def _begin_edit_key(self, _event: tk.Event) -> str:
        iid = self.tree.focus() or (self.selection[0] if self.selection else "")
        if iid and self.enabled and self.editable:
            cells_here = self._editable_keys()
            if cells_here:
                self.edit(iid, cells_here[0])
        return "break"

    # -- editing
    def _editable_keys(self) -> list[str]:
        keys = ["#text"] if self._has_text_editor() else []
        return keys + [column.key for column in self._columns if column.editable and column.editor_kind != "check"]

    def _has_text_editor(self) -> bool:
        return self.model is None

    def edit(self, iid: str, key: str) -> bool:
        """Open an editor on one cell (key ``#text`` is the node's text). Returns False when it cannot."""
        if not self.editable or not self.enabled or iid not in self._data:
            return False
        if self.model is not None and not self.model.editable:
            return False
        self._close_editor()
        if key == "#text":
            if not self._has_text_editor():
                return False
            column, value, identifier = models.Column("text", heading=self.heading), self._data[iid]["text"], "#0"
        else:
            column = next((c for c in self._columns if c.key == key), None)
            if column is None or not column.editable:
                return False
            value, identifier = self._data[iid]["values"].get(key), key
            if column.editor_kind == "check":
                self._store(iid, key, not bool(value))
                return True
        self.tree.see(iid)
        self.tree.update_idletasks()
        box = cells.cell_box(self.tree, iid, identifier)
        if box is None:
            return False
        self._edit_at = (iid, key)
        self._editor = cells.CellEditor(
            self.tree, box, column, value, self._accept_edit, lambda: None,
            lambda step: self._move_edit(*self._edit_at, step), self._override, self.first_weekday,
        )
        return True

    def _accept_edit(self, value: Any) -> str:
        try:
            return self._store(*self._edit_at, value)
        except models.EditRefused as refusal:
            return str(refusal)  # the editor stays open with what was typed, and shows why

    def _store(self, iid: str, key: str, value: Any) -> str:
        """Take an edited value: ask ``on_validate``, write it (to the model when there is one), tell ``on_edit``."""
        if self.on_validate is not None:
            reason = self.on_validate(iid, key, value)
            if isinstance(reason, str) and reason:
                return reason
            if reason is False:
                return "This value is not accepted."
        if self.model is not None and key != "#text":
            index = self._source_iids.index(iid)
            self.model.set_value(index, key, value)  # the model's change event redraws the row
        elif key == "#text":
            self._data[iid]["text"] = str(value)
            self._show(iid)
        else:
            self._data[iid]["values"][key] = value
            self._show(iid)
        if self.on_edit is not None:
            self.on_edit(iid, key, value)
        return ""

    def _move_edit(self, iid: str, key: str, step: int) -> None:
        keys = self._editable_keys()
        rows = list(self._visible())
        if not keys or iid not in rows:
            return
        spot = rows.index(iid) * len(keys) + (keys.index(key) if key in keys else 0) + step
        if not 0 <= spot < len(rows) * len(keys):
            return
        self.after_idle(lambda: self.edit(rows[spot // len(keys)], keys[spot % len(keys)]) if self.winfo_exists() else None)

    def _close_editor(self) -> None:
        if self._editor is not None and not self._editor.closed:
            if not self._editor.finish(True):
                self._editor.finish(False)
        self._editor = None

    @property
    def editor(self) -> cells.CellEditor | None:
        return self._editor if self._editor is not None and not self._editor.closed else None

    # -- a model with parents
    def _model_changed(self, change: models.Change) -> None:
        source = self.model
        if source is None:
            self.clear()
            self._source_iids = []
            return
        if change.kind == "update" and len(self._source_iids) == source.count() and change.index < len(self._source_iids):
            iid = self._source_iids[change.index]
            if iid in self._data and change.keys is not None and self.parent_key not in change.keys and self.id_key not in change.keys:
                self._refresh_row(source, change.index, iid)
                return
        self._rebuild_under_editor(source, change)

    def _rebuild_under_editor(self, source: models.Model, change: models.Change) -> None:
        """Rebuild, and keep an open editor on its record. A model without ids names its nodes by position, so the
        record is found by where the change put it."""
        editor, (iid, key) = self.editor, self._edit_at
        row = self._source_iids.index(iid) if editor is not None and iid in self._source_iids else None
        if row is not None and change.kind == "insert" and row >= change.index:
            row += change.count
        elif row is not None and change.kind == "remove" and row >= change.index:
            row = row - change.count if row >= change.index + change.count else None
        try:
            self._rebuild(source)
        except ValueError:
            self._drop_editor()  # the nodes no longer match the model: there is no safe place to write to
            raise
        if editor is None or editor.closed:
            return
        if change.kind == "reset":
            iid = iid if self._model_layout(source)[1] else ""
        else:
            iid = self._source_iids[row] if row is not None and row < len(self._source_iids) else ""
        self._edit_at = (iid, key)
        box = None
        if iid in self._data and key in [column.key for column in self._columns]:
            self.tree.see(iid)
            self.tree.update_idletasks()
            box = cells.cell_box(self.tree, iid, key)
        if box is None:
            self._drop_editor()
        elif not editor.closed:
            editor.move_to(box)

    def _drop_editor(self) -> None:
        if self._editor is not None:
            self._editor.finish(False)
            self._editor = None

    def _model_layout(self, source: models.Model) -> tuple[str, str]:
        keys = source.keys
        text = self.text_key or next((key for key in keys if key not in {self.id_key, self.parent_key}), "")
        return text, self.id_key if self.id_key in keys else ""

    def _rebuild(self, source: models.Model) -> None:
        text_key, id_key = self._model_layout(source)
        if not source.keys and not source.count():  # a model with no columns yet (an empty list) has no nodes
            self._empty()
            self._columns, self._source_iids = [], []
            self._configure_columns()
            return
        if text_key not in source.keys:
            raise ValueError("The model needs a column for the text of a node")
        skip = {text_key, id_key, self.parent_key if self.parent_key in source.keys else ""}
        self._columns = [column for column in source.columns if column.key not in skip]
        count = source.count()
        names = [str(source.value(i, id_key)) if id_key else f"r{i}" for i in range(count)]
        if len(set(names)) != len(names):
            raise ValueError("The id column of the model has the same id twice")
        if "" in names:
            raise ValueError("The id column of the model has an empty id")
        self.tree.configure(show="tree headings" if self._columns or self.heading else "tree")
        kept = {
            iid: (node["checked"], bool(self.tree.item(iid, "open"))) for iid, node in self._data.items() if self.tree.exists(iid)
        }
        selected, focused = [i for i in self.tree.selection()], self.tree.focus()
        self._empty()
        self._configure_columns()
        parents = {
            names[i]: ("" if self.parent_key not in source.keys or (cell := source.value(i, self.parent_key)) is None else str(cell))
            for i in range(count)
        }
        order = {name: i for i, name in enumerate(names)}
        built: set[str] = set()

        def make(name: str, trail: set[str]) -> None:
            if name in built:
                return
            parent = parents[name]
            if parent and (parent not in order or parent in trail):
                parent = ""  # a parent that is not there, or a loop: the node goes to the top
            if parent:
                make(parent, trail | {name})
            index = order[name]
            self._create_from_row(source, index, name, parent, text_key)
            built.add(name)

        for name in names:
            make(name, set())
        self._source_iids = names
        for iid, (checked, opened) in kept.items():  # a change to the model keeps what the person did to the tree
            if iid in self._data:
                self._data[iid]["checked"] = checked
                self.tree.item(iid, open=opened)
        for iid in self._data:
            self._show_check(iid)
        still = [iid for iid in selected if iid in self._data]
        if still:
            self.tree.selection_set(still)
        if focused in self._data:
            self.tree.focus(focused)

    def _create_from_row(self, source: models.Model, index: int, iid: str, parent: str, text_key: str) -> None:
        values = {column.key: source.value(index, column.key) for column in self._columns}
        self._data[iid] = {"text": source.text(index, text_key), "values": values, "checked": False}
        self.tree.insert(parent, "end", iid=iid, text=self._data[iid]["text"], open=True)
        self._show(iid)

    def _refresh_row(self, source: models.Model, index: int, iid: str) -> None:
        text_key, _ = self._model_layout(source)
        self._data[iid]["text"] = source.text(index, text_key)
        for column in self._columns:
            self._data[iid]["values"][column.key] = source.value(index, column.key)
        self._show(iid)


class CheckedTree(DataTree):
    """A ``DataTree`` whose check boxes are on."""

    def __init__(self, master: tk.Misc, checkboxes: bool = True, **options: Any) -> None:
        super().__init__(master, checkboxes=checkboxes, **options)


class CheckedList(look.Watchable, models.ModelClient, tk.Frame):
    """Items with a check box each. ``value`` is the list of the checked items, in list order."""

    def __init__(
        self,
        master: tk.Misc,
        items: Iterable[str] = (),
        value: Iterable[str] = (),
        model: Any = None,
        column: str = "",
        state: str = "normal",
        height: int = 0,
        **options: Any,
    ) -> None:
        super().__init__(master, borderwidth=0, highlightthickness=0, **{k: v for k, v in options.items() if k == "background" and v})
        for name in ("background", "foreground", "font"):
            options.pop(name, None)
        if options:
            raise TypeError(f"CheckedList does not take {', '.join(sorted(options))}")
        self._init_watch()
        self.column = column
        self._items: list[str] = []
        self._flags: list[bool] = []
        self._iids: list[str] = []
        self._counter = itertools.count(1)
        self._images: dict[str, tk.PhotoImage] = {}
        self._override: dict[str, str] | None = None
        self._state = state if state in {"normal", "disabled"} else "normal"
        self._style_name = f"TkRadList{next(_STYLES)}"
        self.on_check: Callable[[int, bool], Any] | None = None
        self.on_select: Callable[[list[int]], Any] | None = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(self, show="tree", selectmode="browse", **({"height": height} if height else {}))
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=look.hide_when_not_needed(self.vbar))
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.vbar.grid_remove()
        self.tree.column("#0", stretch=True, width=look.px(self, 160))
        self.tree.bind("<Button-1>", self._click, add="+")
        self.tree.bind("<space>", self._space)
        self.tree.bind("<<TreeviewSelect>>", self._selected, add="+")
        self._restyle()
        look.follow(self, self._restyle)
        self._silent += 1
        try:
            if model is not None:
                self.model = model
            else:
                self.items = list(items)
        finally:
            self._silent -= 1
        if value:
            self.value = value
        if self._state == "disabled":
            self.set_enabled(False)

    # -- look
    def apply_palette(self, palette: dict[str, str] | None) -> None:
        self._override = palette
        self._restyle()

    def _restyle(self) -> None:
        if not self.winfo_exists():
            return
        palette = look.colours(self, self._override)
        themed = look.themed(self, self._override)
        self._images = look.check_images(self, palette)
        picture = next(iter(self._images.values())).height()
        name = look.tree_style(self, palette if themed else None, self._style_name + ("c" if themed else "r"), look.row_height(self, picture))
        self.tree.configure(style=name)
        for index in range(len(self._iids)):
            self._show_flag(index)

    # -- items
    @property
    def items(self) -> list[str]:
        return list(self._items)

    @items.setter
    def items(self, items: Iterable[str]) -> None:
        texts = [str(item) for item in items]
        if self.model is None and len(set(texts)) != len(texts):
            raise ValueError("The items of a list must all be different")
        before = self.value
        keep = set(before)
        self.tree.delete(*self.tree.get_children(""))
        self._items = texts
        self._flags = [text in keep for text in texts]
        self._iids = []
        for index, text in enumerate(texts):
            self._iids.append(self._insert_line(index, text))
        for index in range(len(texts)):
            self._show_flag(index)
        if set(before) != set(self.value):
            self._changed()  # a checked item went away

    def _insert_line(self, index: int, text: str) -> str:
        iid = f"i{next(self._counter)}"
        self.tree.insert("", index, iid=iid, text=text, image=self._images["on" if index < len(self._flags) and self._flags[index] else "off"] if self._images else "")
        return iid

    def _show_flag(self, index: int) -> None:
        if self._images and index < len(self._iids):
            self.tree.item(self._iids[index], image=self._images["on" if self._flags[index] else "off"])

    @property
    def value(self) -> list[str]:
        return [text for text, flag in zip(self._items, self._flags) if flag]

    @value.setter
    def value(self, chosen: Iterable[str] | None) -> None:
        wanted = [] if chosen is None else [str(item) for item in chosen]
        known, picked = set(self._items), set(wanted)
        unknown = [item for item in wanted if item not in known]
        if unknown:
            raise ValueError(f"Not items of this list: {', '.join(map(repr, unknown))}")
        before = self._flags[:]
        self._flags = [text in picked for text in self._items]
        for index in range(len(self._flags)):
            self._show_flag(index)
        if before != self._flags:
            self._changed()

    @property
    def checked_indexes(self) -> list[int]:
        return [index for index, flag in enumerate(self._flags) if flag]

    def set_checked(self, index: int, checked: bool = True) -> None:
        if not 0 <= index < len(self._flags):
            raise IndexError(f"There is no item {index}")
        if self._flags[index] != bool(checked):
            self._flags[index] = bool(checked)
            self._show_flag(index)
            if self.on_check is not None:
                self.on_check(index, bool(checked))
            self._changed()

    def toggle(self, index: int) -> None:
        self.set_checked(index, not self._flags[index])

    def check_all(self, checked: bool = True) -> None:
        before = self._flags[:]
        self._flags = [bool(checked)] * len(self._flags)
        for index in range(len(self._flags)):
            self._show_flag(index)
        if before != self._flags:
            self._changed()

    @property
    def selection(self) -> list[int]:
        return [self._iids.index(iid) for iid in self.tree.selection() if iid in self._iids]

    def select(self, index: int) -> None:
        iid = self._iids[index]
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.see(iid)

    def _apply_enabled(self) -> None:
        self._state = "normal" if self.enabled else "disabled"
        self.tree.state(["!disabled"] if self.enabled else ["disabled"])

    def _selected(self, _event: tk.Event) -> None:
        if self.on_select is not None:
            self.on_select(self.selection)

    # -- mouse and keys
    def _index_at(self, y: int) -> int | None:
        iid = self.tree.identify_row(y)
        return self._iids.index(iid) if iid in self._iids else None

    def _click(self, event: tk.Event) -> str | None:
        index = self._index_at(event.y)
        if index is None or not self.enabled:
            return None
        if self._on_box(self._iids[index], event.x):
            self.select(index)
            self.toggle(index)
            return "break"
        return None

    def _on_box(self, iid: str, x: int) -> bool:
        box = self.tree.bbox(iid)
        return bool(box) and "image" in str(self.tree.identify_element(x, box[1] + box[3] // 2))

    def _space(self, _event: tk.Event) -> str | None:
        if not self.enabled:
            return "break"
        focus = self.tree.focus()
        if focus in self._iids:
            self.toggle(self._iids.index(focus))
        return "break"

    # -- a model
    def _model_changed(self, change: models.Change) -> None:
        source = self.model
        if source is None:
            self.items = []
            return
        key = models.first_key(source, self.column)
        if not key:  # a model without columns has no items
            self.items = []
            return
        expected = len(self._items) + (change.count if change.kind == "insert" else -change.count if change.kind == "remove" else 0)
        if change.kind == "reset" or expected != source.count():
            self._reset_from(source, key)
        elif change.kind == "insert":
            for offset in range(change.count):
                index = change.index + offset
                text = source.text(index, key)
                self._items.insert(index, text)
                self._flags.insert(index, False)
                self._iids.insert(index, self._insert_line(index, text))
        elif change.kind == "remove":
            doomed = self._iids[change.index:change.index + change.count]
            lost = any(self._flags[change.index:change.index + change.count])
            del self._items[change.index:change.index + change.count]
            del self._flags[change.index:change.index + change.count]
            del self._iids[change.index:change.index + change.count]
            self.tree.delete(*doomed)
            if lost:
                self._changed()
        elif change.keys is None or key in change.keys:
            text = source.text(change.index, key)
            self._items[change.index] = text
            self.tree.item(self._iids[change.index], text=text)
            if self._flags[change.index]:
                self._changed()

    def _reset_from(self, source: models.Model, key: str) -> None:
        keep = set(self.value)
        self.tree.delete(*self.tree.get_children(""))
        self._items = [source.text(i, key) for i in range(source.count())]
        self._flags = [text in keep for text in self._items]
        self._iids = [self._insert_line(i, text) for i, text in enumerate(self._items)]
        for index in range(len(self._iids)):
            self._show_flag(index)
        if keep and set(self.value) != keep:
            self._changed()


class MultiCombobox(look.Watchable, models.ModelClient, tk.Frame):
    """A box with a drop-down of check boxes. ``value`` is the list of checked items."""

    def __init__(
        self,
        master: tk.Misc,
        items: Iterable[str] = (),
        value: Iterable[str] = (),
        placeholder: str = "",
        max_rows: int = 8,
        separator: str = ", ",
        model: Any = None,
        column: str = "",
        state: str = "normal",
        **options: Any,
    ) -> None:
        font = options.pop("font", "")
        foreground = options.pop("foreground", "")
        background = options.pop("background", "")
        super().__init__(master, highlightthickness=1, borderwidth=0, **({"background": background} if background else {}))
        if options:
            raise TypeError(f"MultiCombobox does not take {', '.join(sorted(options))}")
        if not isinstance(max_rows, int) or isinstance(max_rows, bool) or not 1 <= max_rows <= 50:
            raise ValueError("max_rows must be a whole number from 1 to 50")
        self._init_watch()
        self.max_rows = max_rows
        self.separator = separator
        self.placeholder = placeholder
        self.column = column
        self._items: list[str] = []
        self._value: list[str] = []
        self._focused = False
        self._popup: look.Popup | None = None
        self.checks: CheckedList | None = None
        self._state = state if state in {"normal", "disabled"} else "normal"
        self._override: dict[str, str] | None = None
        entry_options: dict[str, Any] = {"relief": "flat", "borderwidth": 0, "highlightthickness": 0, "state": "readonly", "cursor": "arrow"}
        if font:
            entry_options["font"] = font
        if foreground:
            entry_options["foreground"] = foreground
        self._text = tk.StringVar(self)
        self.entry = tk.Entry(self, textvariable=self._text, **entry_options)
        self.button = tk.Label(self, text="\u25be", padx=look.px(self, 6), cursor="hand2")
        self.button.pack(side="right", fill="y")
        self.entry.pack(side="left", fill="both", expand=True, padx=(look.px(self, 4), 0), pady=look.px(self, 2))
        for widget in (self.button, self.entry):
            widget.bind("<Button-1>", lambda _e: self._toggle())
        self.entry.bind("<FocusIn>", lambda _e: self._focus(True))
        self.entry.bind("<FocusOut>", lambda _e: self._focus(False))
        for sequence in ("<Down>", "<F4>", "<Alt-Down>", "<space>", "<Return>"):
            self.entry.bind(sequence, lambda _e: self._open() or "break")
        self.entry.bind("<Configure>", lambda _e: self._summarize(), add="+")
        self.items = list(items)
        if model is not None:
            self.model = model
        self.value = value
        self.set_enabled(self._state == "normal")
        look.follow(self, self._style)
        self._style()

    @property
    def items(self) -> list[str]:
        return list(self._items)

    @items.setter
    def items(self, items: Iterable[str]) -> None:
        self._items = list(dict.fromkeys(str(item) for item in items))  # the same text twice is one choice
        kept = [item for item in self._value if item in self._items]
        changed = kept != self._value
        self._value = kept
        if self.checks is not None:
            self.checks.items = self._items
            self.checks.value = kept
        self._summarize()
        if changed:
            self._changed()

    def _model_changed(self, change: models.Change) -> None:
        source = self.model
        key = models.first_key(source, self.column) if source is not None else ""
        texts = [] if not key else [source.text(i, key) for i in range(source.count())]
        self.items = texts

    @property
    def value(self) -> list[str]:
        return [item for item in self._items if item in self._value]

    @value.setter
    def value(self, chosen: Iterable[str] | None) -> None:
        wanted = [] if chosen is None else [str(item) for item in chosen]
        unknown = [item for item in wanted if item not in self._items]
        if unknown:
            raise ValueError(f"Not items of this box: {', '.join(map(repr, unknown))}")
        ordered = [item for item in self._items if item in wanted]
        changed = ordered != self._value
        self._value = ordered
        if self.checks is not None and self.checks.value != ordered:
            self.checks.value = ordered
        self._summarize()
        if changed:
            self._changed()

    @property
    def text(self) -> str:
        """What the box shows: the checked items, or how many when they do not fit."""
        return self._text.get()

    def _summarize(self) -> None:
        if not self.winfo_exists():
            return
        if not self._value:
            shown = self.placeholder
        else:
            shown = self.separator.join(self.value)
            width = self.entry.winfo_width()
            font = tkfont.Font(root=self, font=self.entry.cget("font"))  # the option may be a tuple or a name
            if width > 1 and font.measure(shown) > width - look.px(self, 8):
                shown = f"{len(self._value)} selected"
        self._text.set(shown)

    @property
    def is_open(self) -> bool:
        return self._popup is not None and self._popup.is_open

    def _toggle(self) -> None:
        if self._state != "normal":
            return
        if self.is_open:
            self.close_list()
        else:
            self._open()

    def _open(self) -> None:
        if self._state != "normal" or self.is_open:
            return
        popup = look.Popup(self, on_close=self._closed)
        self._popup = popup
        frame = tk.Frame(popup, borderwidth=1, relief="solid")
        frame.pack(fill="both", expand=True)
        rows = max(1, min(self.max_rows, len(self._items)))
        self.checks = CheckedList(frame, items=self._items, value=self._value, height=rows)
        if look.themed(self, self._override):
            self.checks.apply_palette(look.colours(self, self._override))
        palette = look.colours(self, self._override)
        popup.configure(background=palette["border"])
        frame.configure(background=palette["surface"])
        self.checks.pack(fill="both", expand=True)
        self.checks.on_check = lambda _index, _flag: self._from_list()
        self.checks.tree.bind("<Escape>", lambda _e: self.close_list())
        self.checks.tree.bind("<Return>", lambda _e: self.close_list(), add="+")
        self.checks.tree.bind("<Tab>", lambda _e: self.close_list())
        popup.show(width=self.winfo_width())
        if self._items:
            self.checks.select(0)
        self.checks.tree.focus_force()

    def _from_list(self) -> None:
        if self.checks is None:
            return
        ordered = self.checks.value
        if ordered != self._value:
            self._value = ordered
            self._summarize()
            self._changed()

    def close_list(self) -> None:
        if self._popup is not None:
            self._popup.close()

    def _closed(self) -> None:
        self._popup = None
        self.checks = None
        if self.winfo_exists():
            self.entry.focus_set()

    def _focus(self, focused: bool) -> None:
        self._focused = focused
        self._style()

    def apply_palette(self, palette: dict[str, str] | None) -> None:
        self._override = palette
        self._style()

    def _style(self) -> None:
        if not self.winfo_exists():
            return
        palette = look.colours(self, self._override)
        themed = look.themed(self, self._override)
        background = palette["surface"] if themed else str(self.entry.cget("readonlybackground"))
        ring = palette["accent"] if self._focused else palette["border"]
        self.configure(background=background, highlightbackground=ring, highlightcolor=ring, highlightthickness=1)
        if themed:
            self.entry.configure(
                readonlybackground=background, disabledbackground=palette["surface_alt"], foreground=palette["text"],
                disabledforeground=palette["text_disabled"], selectbackground=background, selectforeground=palette["text"],
            )
        self.button.configure(background=background, foreground=palette["text_muted"])

    def _apply_enabled(self) -> None:
        self._state = "normal" if self.enabled else "disabled"
        self.entry.configure(state="readonly" if self.enabled else "disabled")
        self.button.configure(cursor="hand2" if self.enabled else "")


__all__ = ["CheckedList", "CheckedTree", "DataTree", "MultiCombobox"]
