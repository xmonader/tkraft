"""TreeCombo: a field whose drop-down is a tree. Standard library only.

    combo = TreeCombo(form, [{"id": "eu", "text": "Europe"}, {"id": "eg", "parent": "eu", "text": "Egypt"}], show_path=True)
    combo.value = "eg"              # shows "Europe / Egypt"
    combo.on_change = lambda node: print(node)

``value`` is the id of the chosen node, or None. The field shows the node's text, or its path with ``show_path``.
Typing filters the tree to the nodes whose text holds what was typed, with the nodes above them. With
``leaves_only`` a node that has children only opens and closes. ``nodes`` are dicts with ``id``, ``parent``, ``text``
and ``open``, as ``tree.DataTree`` takes them; ``model`` is a model with an id and a parent column.

Keys, from the text box: Down, Up, Page Down and Page Up open the list and move in it, Left and Right close and open
a node once you have moved in the list, Enter chooses, Escape closes, F4 and Alt+Down open and close.

``DropCombo`` is the field both ``TreeCombo`` and ``gridcombo.GridCombo`` are built on: the entry, the arrow, the
panel under it and the rules for the value. It behaves as ``pickers.AutoCombobox`` does.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Iterable
from typing import Any

from . import fieldbox as fieldbox
from . import look as look
from . import model as models
from . import textsearch as textsearch
from . import tree as trees

MISSING: Any = object()  # no row for what was asked
_QUIET_KEYS = ("<Left>", "<Right>")


class DropCombo(fieldbox.FieldBox):
    """A field that shows the label of a chosen id and lets one be picked from a panel under it, by typing or with
    the keys. A subclass keeps the data and says how the panel looks."""

    def __init__(self, master: tk.Misc, state: str = "normal", placeholder: str = "", max_rows: int = 8, **options: Any) -> None:
        if not isinstance(max_rows, int) or isinstance(max_rows, bool) or not 1 <= max_rows <= 50:
            raise ValueError(f"max_rows must be a whole number from 1 to 50, not {max_rows!r}")
        super().__init__(master, state=state, **options)
        self.max_rows = max_rows
        self.reloading = False  # True while the value follows new data, which is no choice of the user's
        self._value: Any = None
        self._wanted: Any = None  # the id to show, also while the data does not hold it
        self._popup: fieldbox.Drop | None = None
        self._dirty = False  # the text was typed, so the panel shows only what matches it
        self._navigated = False
        self._writing = False
        self._typed_job = False
        self._text = tk.StringVar(self)
        self._make_entry(self._text)
        self._hint = look.Hint(self.entry, self._text, placeholder)
        self.button = fieldbox.FieldIcon(self, "chevron_down", self._toggle, raised=True)
        look.trace(self, self._text, self._written)
        self.entry.bind("<FocusOut>", self._lost_focus, add="+")
        for key, step in (("<Down>", "Down"), ("<Up>", "Up"), ("<Next>", "Next"), ("<Prior>", "Prior")):
            self.entry.bind(key, lambda _e, step=step: self._arrow(step))
        for key in _QUIET_KEYS:
            self.entry.bind(key, lambda event: self._side(event.keysym))
        for key in ("<Return>", "<KP_Enter>"):
            self.entry.bind(key, self._enter)
        self.entry.bind("<Escape>", self._escape)
        for key in ("<F4>", "<Alt-Down>"):
            self.entry.bind(key, lambda _e: self._toggle() or "break")

    # -- what a subclass says ------------------------------------------------------------------------
    def _canonical(self, identifier: Any) -> Any:
        """The id as the data has it, or ``MISSING``."""
        raise NotImplementedError

    def _has_data(self) -> bool:
        raise NotImplementedError

    def _label(self, identifier: Any) -> str:
        """What the field shows for an id of the data."""
        raise NotImplementedError

    def _find_typed(self, text: str) -> Any:
        """The id that ``text`` names on its own, or ``MISSING``."""
        raise NotImplementedError

    def _build_panel(self, popup: fieldbox.Drop) -> None:
        raise NotImplementedError

    def _show_query(self, query: str) -> bool:
        """Show what matches ``query`` (everything when empty). False when there is nothing to show."""
        raise NotImplementedError

    def _panel_width(self) -> int:
        return self.winfo_width()

    def _move(self, key: str) -> None:
        raise NotImplementedError

    def _active_id(self) -> Any:
        """The id that Enter would choose in the open panel, or ``MISSING``."""
        raise NotImplementedError

    def _side_key(self, _key: str) -> str | None:
        return None

    def _enter_active(self) -> bool:
        """Do what Enter does to a line that cannot be chosen (open a branch). True when it did."""
        return False

    def _forget_panel(self) -> None:
        """The panel is gone: drop the references to its widgets."""

    # -- the value -----------------------------------------------------------------------------------
    @property
    def value(self) -> Any:
        """The chosen id, or None. Setting one that is not in the list raises ValueError."""
        return self._value

    @value.setter
    def value(self, identifier: Any) -> None:
        if identifier is None or identifier == "":
            self._accept(None)
            return
        found = self._canonical(identifier)
        if found is MISSING:
            if self._has_data():
                raise ValueError(f"{identifier!r} cannot be chosen: it is not in the list")
            self._wanted = identifier
            return
        self._accept(found)

    def hold_value(self, identifier: Any) -> None:
        """Show ``identifier``. One that the data does not have leaves the field empty, without an error, and
        appears once the data holds it."""
        identifier = None if identifier == "" else identifier
        found = MISSING if identifier is None else self._canonical(identifier)
        self._accept(None if found is MISSING else found)
        self._wanted = identifier

    @property
    def label(self) -> str:
        """The text of the chosen id, "" when none is chosen."""
        return "" if self._value is None else self._label(self._value)

    @property
    def text(self) -> str:
        """What the entry shows (what was typed until it is accepted)."""
        return self._text.get()

    def _write(self, text: str) -> None:
        self._writing = True
        try:
            self._text.set(text)
        finally:
            self._writing = False

    def _accept(self, identifier: Any) -> None:
        changed = identifier != self._value or type(identifier) is not type(self._value)
        self._value = self._wanted = identifier
        self._dirty = False
        self._write(self.label)
        if changed:
            self._changed()

    def _data_changed(self) -> None:
        """The data was replaced: keep the chosen id if it is still there."""
        found = MISSING if self._wanted is None else self._canonical(self._wanted)
        new = None if found is MISSING else found
        changed = new != self._value
        self._value = new
        self._dirty = False
        self._write(self.label)
        if self.is_open:
            self._refresh()
        if changed:
            before, self.reloading = self.reloading, True
            try:
                self._changed()
            finally:
                self.reloading = before

    # -- the panel -----------------------------------------------------------------------------------
    @property
    def is_open(self) -> bool:
        """Whether the panel is open."""
        return self._popup is not None and self._popup.is_open

    def open_list(self) -> None:
        """Open the panel."""
        if self.state != "normal":
            return
        if not self.is_open:
            self._popup = fieldbox.Drop(self, self._popup_closed, palette=self._override)
            self._build_panel(self._popup)
        self._refresh()

    def close_list(self) -> None:
        """Close the panel."""
        if self._popup is not None:
            self._popup.close()

    def _refresh(self) -> None:
        if not self.is_open:
            return
        if not self._show_query(self._text.get().strip() if self._dirty else ""):
            self.close_list()
            return
        assert self._popup is not None
        self._popup.show(width=self._panel_width())
        self.restyle()

    def _popup_closed(self) -> None:
        self._popup = None
        self._forget_panel()
        if look.alive(self):
            self.restyle()

    def _toggle(self) -> None:
        if self.state != "normal":
            return
        if self.is_open:
            self.close_list()
        else:
            self.entry.focus_set()
            self._navigated = False
            self.open_list()

    def _choose(self, identifier: Any) -> None:
        """A click or Enter on a line of the panel."""
        self._accept(identifier)
        if not look.alive(self):  # on_change destroyed the field
            return
        self.close_list()
        self.entry.focus_set()
        self.entry.icursor(tk.END)

    # -- typing and keys -----------------------------------------------------------------------------
    def _written(self) -> None:
        if self._writing or self.state != "normal":
            return
        self._dirty = True
        self._navigated = False
        if not self._typed_job:
            self._typed_job = True
            look.later(self, self._filter_typed)

    def _filter_typed(self) -> None:
        self._typed_job = False
        if self._dirty and self.state == "normal" and self._has_focus():
            self.open_list()

    def _has_focus(self) -> bool:
        try:
            return self.focus_get() is self.entry
        except KeyError:  # a window Tk made itself has the focus
            return False

    def _arrow(self, key: str) -> str:
        if self.state != "normal":
            return "break"
        if not self.is_open:
            self._navigated = False
            self.open_list()
        else:
            self._navigated = True
            self._move(key)
        return "break"

    def _side(self, key: str) -> str | None:
        """Left and Right edit the text, unless the user has moved in the panel."""
        if self.is_open and self._navigated:
            return self._side_key(key)
        return None

    def _enter(self, _event: tk.Event | None = None) -> str:
        if self.state != "normal":
            return "break"
        if self._typed_job:
            self._filter_typed()
        if self.is_open and (self._navigated or self._text.get().strip()):
            found = self._active_id()
            if found is not MISSING:
                self._choose(found)
                return "break"
            if self._enter_active():
                return "break"
        self._resolve()
        if look.alive(self):
            self.close_list()
            self.entry.icursor(tk.END)
        return "break"

    def _escape(self, _event: tk.Event | None = None) -> str | None:
        if self.is_open:
            self.close_list()
            return "break"
        self._dirty = False
        self._write(self.label)
        return None

    def _resolve(self) -> None:
        """Turn typed text into a value: the id it names, nothing when it is empty, else the old value."""
        if not self._dirty or self._text.get() == self.label:
            self._dirty = False
            self._write(self.label)
            return
        typed = self._text.get().strip()
        found = self._find_typed(typed) if typed else None
        if found is MISSING:
            self._dirty = False
            self._write(self.label)
        else:
            self._accept(found)

    def _lost_focus(self, _event: tk.Event) -> None:
        if self._popup is not None:
            try:
                now = self.focus_get()
            except KeyError:
                now = None
            if now is self.entry or now is not None and str(now).startswith(str(self._popup)):
                return  # a click in the panel, or the focus is back already
        self._resolve()
        if look.alive(self):
            look.later(self, self.close_list)

    # -- looking right -------------------------------------------------------------------------------
    def _parts(self) -> tuple[list[tk.Widget], list[tk.Widget]]:
        return [], [self.button]

    def _is_lit(self) -> bool:
        return self._entry_focus or self.is_open

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        usable = self.state == "normal"
        self.button.paint(field, muted, palette["text"] if usable else muted)
        self.button.configure(cursor="hand2" if usable else "")
        self._hint.restyle(field, palette["text_muted" if usable else "text_disabled"], self.entry.cget("font"))

    def _apply_enabled(self) -> None:
        super()._apply_enabled()
        if self.state != "normal":
            self.close_list()


class TreeCombo(models.ModelClient, DropCombo):
    """A field whose drop-down is a tree; ``value`` is the id of a node."""

    def __init__(
        self,
        master: tk.Misc,
        nodes: Iterable[dict[str, Any]] | None = None,
        value: Any = None,
        leaves_only: bool = False,
        show_path: bool = False,
        separator: str = " / ",
        max_rows: int = 8,
        placeholder: str = "",
        state: str = "normal",
        model: Any = None,
        id_key: str = "id",
        parent_key: str = "parent",
        text_key: str = "",
        **options: Any,
    ) -> None:
        if not isinstance(separator, str):
            raise ValueError(f"separator must be text, not {separator!r}")
        if model is not None and nodes is not None:
            raise ValueError("give nodes or model, not both")
        super().__init__(master, state=state, placeholder=placeholder, max_rows=max_rows, **options)
        self.leaves_only = bool(leaves_only)
        self.show_path = bool(show_path)
        self.separator = separator
        self.id_key, self.parent_key, self.text_key = id_key, parent_key, text_key
        self._nodes: dict[str, tuple[Any, str, str, bool]] = {}  # id as text: (id, parent, text, open)
        self._children: dict[str, list[str]] = {}
        self.tree: trees.DataTree | None = None  # the tree of the open panel
        if model is not None:
            self.model = model
        else:
            self._load(list(nodes or ()), strict=True)
        self.value = value
        self._finish()

    # -- the data ------------------------------------------------------------------------------------
    @property
    def nodes(self) -> list[dict[str, Any]]:
        """Every node, a node before the ones under it. Setting it replaces them all."""
        return [{"id": raw, "parent": self._nodes[parent][0] if parent else None, "text": text, "open": opened}
                for raw, parent, text, opened in (self._nodes[iid] for iid in self._walk())]

    @nodes.setter
    def nodes(self, nodes: Iterable[dict[str, Any]]) -> None:
        if self.model is not None:
            raise ValueError("the nodes come from the model")
        self.close_list()
        self._load(list(nodes), strict=True)
        self._data_changed()

    def _load(self, nodes: list[dict[str, Any]], strict: bool) -> None:
        """Keep ``nodes``. ``strict`` refuses a parent that is missing or a loop; else the node goes to the top."""
        found: dict[str, tuple[Any, str, str, bool]] = {}
        for node in nodes:
            raw = node.get("id")
            iid = "" if raw is None else str(raw)
            if not iid:
                raise ValueError(f"A node has no id: {node.get('text')!r}")
            if iid in found:
                raise ValueError(f"There are two nodes with the id {raw!r}")
            parent = node.get("parent")
            found[iid] = (raw, "" if parent is None else str(parent), textsearch.one_line(str(node.get("text", ""))),
                          bool(node.get("open", False)))
        children: dict[str, list[str]] = {"": []}
        for iid, (raw, parent, text, opened) in found.items():
            if parent and parent not in found:
                if strict:
                    raise ValueError(f"The node {raw!r} has an unknown parent {parent!r}")
                found[iid] = (raw, "", text, opened)
                parent = ""
            children.setdefault(parent, []).append(iid)
        reached = set()
        waiting = list(children[""])
        while waiting:
            iid = waiting.pop()
            reached.add(iid)
            waiting.extend(children.get(iid, ()))
        if len(reached) < len(found):  # nodes whose parents make a loop are never reached from the top
            if strict:
                raise ValueError(f"The nodes {', '.join(repr(found[i][0]) for i in found if i not in reached)} are in a cycle of parents")
            for iid in [i for i in found if i not in reached]:
                if iid in reached:
                    continue
                raw, parent, text, opened = found[iid]
                children[parent].remove(iid)
                found[iid] = (raw, "", text, opened)
                children[""].append(iid)
                waiting = [iid]
                while waiting:
                    below = waiting.pop()
                    reached.add(below)
                    waiting.extend(children.get(below, ()))
        self._nodes, self._children = found, children

    def _walk(self, shown: trees.DataTree | None = None) -> list[str]:
        """Ids in the order of the tree; with ``shown``, only the rows that tree shows now."""
        order: list[str] = []
        top = list(shown.tree.get_children("")) if shown is not None else self._children.get("", [])
        waiting = list(reversed(top))
        while waiting:
            iid = waiting.pop()
            order.append(iid)
            if shown is None:
                waiting.extend(reversed(self._children.get(iid, [])))
            elif shown.tree.item(iid, "open"):
                waiting.extend(reversed(shown.tree.get_children(iid)))
        return order

    def _model_changed(self, change: models.Change) -> None:
        source = self.model
        nodes: list[dict[str, Any]] = []
        if source is not None and source.keys:
            if self.id_key not in source.keys:
                raise ValueError(f"The model needs an id column {self.id_key!r}")
            text = self.text_key or next((key for key in source.keys if key not in {self.id_key, self.parent_key}), self.id_key)
            nodes = [{"id": source.value(row, self.id_key), "text": source.text(row, text),
                      "parent": source.value(row, self.parent_key) if self.parent_key in source.keys else None}
                     for row in range(source.count())]
            for node in nodes:
                if node["parent"] == "":
                    node["parent"] = None
        self.close_list()  # its tree shows the old nodes
        self._load(nodes, strict=False)
        self._data_changed()

    def path(self, identifier: Any) -> str:
        """The texts from the top down to the node, joined with ``separator``."""
        iid = str(identifier)
        if iid not in self._nodes:
            raise KeyError(f"There is no node {identifier!r}")
        parts: list[str] = []
        while iid:
            parts.append(self._nodes[iid][2])
            iid = self._nodes[iid][1]
        return self.separator.join(reversed(parts))

    def _choosable(self, iid: str) -> bool:
        return not (self.leaves_only and self._children.get(iid))

    def _has_data(self) -> bool:
        return bool(self._nodes)

    def _canonical(self, identifier: Any) -> Any:
        iid = str(identifier)
        return self._nodes[iid][0] if iid in self._nodes and self._choosable(iid) else MISSING

    def _label(self, identifier: Any) -> str:
        iid = str(identifier)
        if iid not in self._nodes:
            return ""
        return self.path(iid) if self.show_path else self._nodes[iid][2]

    def _find_typed(self, text: str) -> Any:
        wanted = text.casefold()
        choosable = [iid for iid in self._nodes if self._choosable(iid)]
        for shown in (self.path, lambda iid: self._nodes[iid][2]):
            found = [iid for iid in choosable if shown(iid).casefold() == wanted]
            if len(found) == 1:
                return self._nodes[found[0]][0]
        return MISSING

    # -- the panel -----------------------------------------------------------------------------------
    def _build_panel(self, popup: fieldbox.Drop) -> None:
        nodes = [{"id": iid, "parent": self._nodes[iid][1], "text": self._nodes[iid][2], "open": self._nodes[iid][3]}
                 for iid in self._walk()]
        tree = trees.DataTree(popup.body, nodes=nodes, outlined=False)
        tree.apply_palette(self._override)
        tree.matches_only = True
        tree.tree.configure(height=min(self.max_rows, max(1, len(nodes))), takefocus=0)
        tree.tree.bind("<ButtonRelease-1>", self._released, add="+")
        tree.tree.bind("<Escape>", lambda _e: self.close_list() or self.entry.focus_set())
        tree.tree.bind("<FocusOut>", lambda _e: look.later(self, self._focus_left), add="+")
        tree.pack(fill="both", expand=True)
        self.tree = tree

    def _show_query(self, query: str) -> bool:
        tree = self.tree
        if tree is None or not self._nodes:
            return False
        tree.set_search(query)
        if query:
            needle = query.casefold()
            found = [iid for iid in self._walk() if textsearch.contains(self._nodes[iid][2], needle)]
            if not found:
                return False
            self._activate(next((iid for iid in found if self._choosable(iid)), found[0]))
        elif self._value is not None:
            self._activate(str(self._value))
        else:
            tree.tree.selection_set(())
            tree.tree.focus("")
        return True

    def _panel_width(self) -> int:
        return max(self.winfo_width(), look.px(self, 260))

    def _activate(self, iid: str) -> None:
        assert self.tree is not None
        self.tree.select(iid)

    def _current(self) -> str:
        if self.tree is None:
            return ""
        chosen = self.tree.selection
        return chosen[0] if chosen else ""

    def _move(self, key: str) -> None:
        if self.tree is None:
            return
        order = self._walk(self.tree)
        if not order:
            return
        step = {"Up": -1, "Down": 1, "Prior": -self.max_rows, "Next": self.max_rows}[key]
        current = self._current()
        if current in order:
            at = order.index(current) + step
        else:
            at = 0 if step > 0 else len(order) - 1
        self._activate(order[max(0, min(len(order) - 1, at))])

    def _side_key(self, key: str) -> str | None:
        tree, iid = self.tree, self._current()
        if tree is None or not iid:
            return None
        children = tree.tree.get_children(iid)
        opened = bool(tree.tree.tk.getboolean(tree.tree.item(iid, "open")))
        if key == "Right":
            if children and not opened:
                tree.expand(iid)
            elif children:
                self._activate(children[0])
        elif children and opened:
            tree.expand(iid, False)
        elif self._nodes[iid][1]:
            self._activate(self._nodes[iid][1])
        return "break"

    def _active_id(self) -> Any:
        iid = self._current()
        return self._nodes[iid][0] if iid and self._choosable(iid) else MISSING

    def _enter_active(self) -> bool:
        iid = self._current()
        if not iid or self.tree is None:
            return False
        self.tree.expand(iid, not self.tree.tree.tk.getboolean(self.tree.tree.item(iid, "open")))
        return True

    def _released(self, event: tk.Event) -> None:
        tree = self.tree
        if tree is None:
            return
        iid = str(tree.tree.identify_row(event.y))
        if iid and not str(tree.tree.identify_element(event.x, event.y)).endswith("indicator"):
            if self._choosable(iid):
                self._choose(self._nodes[iid][0])
                return
            tree.expand(iid, not tree.tree.tk.getboolean(tree.tree.item(iid, "open")))
        self.entry.focus_set()

    def _focus_left(self) -> None:
        """The focus left the tree of the panel for somewhere outside the field."""
        if not self.is_open:
            return
        try:
            now = self.focus_get()
        except KeyError:
            now = None
        if now is not self.entry and (now is None or not str(now).startswith(str(self._popup))):
            self.close_list()

    def _forget_panel(self) -> None:
        self.tree = None


__all__ = ["TreeCombo"]
