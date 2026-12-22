"""DualList: move items between an "available" list and a "selected" list. Standard library only.

    dual = DualList(parent, items=["Red", "Green", "Blue"], selected=["Green"])
    dual.on_change = lambda chosen: print(chosen)      # the selected items
    dual.model = TableModel(rows=[...])                 # or feed the items from a model table

Choose items and press a button between the lists, double-click an item, or press Enter or the Right and
Left keys in a list. In a list the arrow keys move, Shift and Ctrl choose more than one item, and a letter
goes to the next item that starts with it. ``keep_order`` (the default) keeps both lists in the order of
``items``; without it the selected list is in the order the items were added. ``searchable`` puts a search
field over each list; "add all" and "remove all" then move the items that the search left. ``value`` is the
list of selected items.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Iterable
from typing import Any

from . import fieldbox as fieldbox
from . import fields as fields
from . import look as look
from . import model as models
from . import press as press


class _Side:
    """One of the two lists with its title, its count and its search field."""

    def __init__(self, dual: DualList, column: int, title: str, searchable: bool, empty_text: str) -> None:
        self.dual, self.names, self.shown = dual, [], []  # type: ignore[var-annotated]
        gap = look.px(dual, 8)
        self.head = tk.Frame(dual, borderwidth=0)
        self.head.grid(row=0, column=column, sticky="ew", pady=(0, gap))
        self.title = tk.Label(self.head, text=title, anchor="w", borderwidth=0, padx=0, pady=0)
        self.count = tk.Label(self.head, anchor="e", borderwidth=0, padx=0, pady=0)
        self.count.pack(side="right", padx=(gap, 0))
        self.title.pack(side="left", fill="x", expand=True)
        self.search: fields.LabeledEntry | None = None
        if searchable:
            self.search = fields.LabeledEntry(dual, icon="search", placeholder="Search", width=8)
            self.search.grid(row=1, column=column, sticky="ew", pady=(0, gap))
            self.search.watch(self.filter)
        self.panel = fieldbox.ListPanel(dual, mode="extended", empty_text=empty_text, width=look.px(dual, 170), height=look.px(dual, 6 * fieldbox.ROW))
        self.panel.grid(row=2, column=column, sticky="nsew")
        self.rows = self.panel.rows

    def fill(self, names: list[str]) -> None:
        self.names = names
        self.filter()

    def filter(self) -> None:
        wanted = self.search.value.strip().casefold() if self.search is not None else ""
        self.shown = [name for name in self.names if wanted in name.casefold()] if wanted else list(self.names)
        self.rows.rows = self.shown
        total = len(self.names)
        self.count.configure(text=str(total) if len(self.shown) == total else f"{len(self.shown)} of {total}")
        self.dual._update_buttons()

    def chosen(self) -> list[str]:
        return [self.shown[row] for row in self.rows.chosen]


class DualList(look.StateOption, look.Watchable, models.ModelClient, tk.Frame):
    """Two lists and the buttons that move items between them."""

    def __init__(self, master: tk.Misc, items: Iterable[str] = (), selected: Iterable[str] = (), available_title: str = "Available",
                 selected_title: str = "Selected", keep_order: bool = True, column: str = "", state: str = "normal",
                 searchable: bool = False, **options: Any) -> None:
        self._check_state(state)
        super().__init__(master, borderwidth=0, takefocus=0, **options)
        self._init_watch()
        self._init_state(state)
        self.keep_order = bool(keep_order)
        self.column = str(column)
        self._items: list[str] = []
        self._selected: list[str] = []
        self._override: dict[str, str] | None = None
        self.design_size = False
        self.buttons: dict[str, press.IconButton] = {}
        self.columnconfigure(0, weight=1, uniform="lists")
        self.columnconfigure(2, weight=1, uniform="lists")
        self.rowconfigure(2, weight=1)
        self._left = _Side(self, 0, available_title, searchable, "Nothing left")
        middle = self._middle = tk.Frame(self, borderwidth=0)
        middle.grid(row=2, column=1, padx=look.px(self, 12))
        self._right = _Side(self, 2, selected_title, searchable, "Nothing selected")
        self.left_title, self.right_title = self._left.title, self._right.title
        self.available_box, self.selected_box = self._left.rows, self._right.rows
        for name, icon, command, tip in (
            ("add", "chevron_right", self.add_selected, "Add the chosen items"),
            ("add_all", "arrow_right", self.add_all, "Add all items"),
            ("remove", "chevron_left", self.remove_selected, "Remove the chosen items"),
            ("remove_all", "arrow_left", self.remove_all, "Remove all items"),
        ):
            button = self.buttons[name] = press.IconButton(middle, icon, command, tip, kind="default")
            button.pack(pady=(look.px(self, 12 if name == "remove" else 4 if name != "add" else 0), 0))
        for side, move, keys in ((self._left, self.add_selected, ("Right",)), (self._right, self.remove_selected, ("Left", "Delete"))):
            side.rows.listen("<Double-Button-1>", lambda event, side=side: self._double(side, event))
            for key in ("Return", "KP_Enter", *keys):
                side.rows.listen(f"<{key}>", lambda _event, move=move: move() or "break")
        self.bind("<Destroy>", self._model_widget_destroyed, add="+")
        self.set_items(items, selected)
        look.follow(self, self.restyle)
        self._apply_enabled()

    def _model_host(self) -> tk.Misc:
        return self

    def _model_changed(self, change: models.Change) -> None:
        source = self._model
        if source is None:
            self.set_items([])
            return
        key = models.first_key(source, self.column)
        names = [source.text(index, key) for index in range(source.count())] if key else []
        names = list(dict.fromkeys(names))  # the same text twice is one choice, as in a MultiCombobox
        known = set(names)
        self.set_items(names, [item for item in self._selected if item in known])

    # -- the lists -----------------------------------------------------------------------------------

    @property
    def items(self) -> list[str]:
        return list(self._items)

    @property
    def available(self) -> list[str]:
        taken = set(self._selected)
        return [item for item in self._items if item not in taken]

    @property
    def value(self) -> list[str]:
        return list(self._selected)

    @value.setter
    def value(self, chosen: Iterable[str]) -> None:
        self.set_items(self._items, chosen)

    def set_items(self, items: Iterable[str], selected: Iterable[str] = ()) -> None:
        """Replace the items and the selected ones. Raises ValueError for a repeated item or a selected one that is not an item."""
        names = [str(item) for item in items]
        known = set(names)
        if len(known) != len(names):
            raise ValueError("the items must all be different")
        chosen = [str(item) for item in selected]
        unknown = next((item for item in chosen if item not in known), None)
        if unknown is not None:
            raise ValueError(f"{unknown!r} is selected but is not one of the items")
        picked = set(chosen)
        if len(picked) != len(chosen):
            raise ValueError("an item cannot be selected twice")
        before = list(self._selected)
        self._items = names
        self._selected = [item for item in names if item in picked] if self.keep_order else chosen
        self._fill()
        if self._selected != before:
            self._changed()

    def _fill(self) -> None:
        self._left.fill(self.available)
        self._right.fill(list(self._selected))

    def _update_buttons(self) -> None:
        for name, button in self.buttons.items():
            side = self._left if name.startswith("add") else self._right
            button.configure(state="normal" if self.enabled and side.shown else "disabled")

    def move(self, names: Iterable[str]) -> None:
        """Select the given available items."""
        if not self.enabled:
            return
        free = set(self.available)
        wanted = [name for name in names if name in free]
        if not wanted:
            return
        if self.keep_order:
            joined = set(self._selected) | set(wanted)
            self._selected = [item for item in self._items if item in joined]
        else:
            self._selected = self._selected + wanted
        self._fill()
        self._changed()

    def unmove(self, names: Iterable[str]) -> None:
        """Take the given items out of the selected list."""
        if not self.enabled:
            return
        gone = set(names) & set(self._selected)
        if gone:
            self._selected = [item for item in self._selected if item not in gone]
            self._fill()
            self._changed()

    def add_selected(self) -> None:
        self.move(self._left.chosen())

    def add_all(self) -> None:
        self.move(self._left.shown)

    def remove_selected(self) -> None:
        self.unmove(self._right.chosen())

    def remove_all(self) -> None:
        self.unmove(self._right.shown)

    def _double(self, side: _Side, event: tk.Event) -> None:
        row = side.rows.row_at(event.y)
        if row >= 0:
            self.move([side.shown[row]]) if side is self._left else self.unmove([side.shown[row]])

    # -- state and look --------------------------------------------------------------------------------

    def _apply_enabled(self) -> None:
        for side in (self._left, self._right):
            side.rows.configure(state=self.state)
            if side.search is not None:
                side.search.configure(state=self.state)
        self._update_buttons()
        self.restyle()

    def apply_palette(self, colours: dict[str, str]) -> None:
        self._override = dict(colours)
        self.restyle()

    def use_design_size(self) -> None:
        self.design_size = True
        self.restyle()

    def restyle(self) -> None:
        if not fieldbox.alive(self):
            return
        palette = look.colours(self, self._override)
        back = palette["window"] if self._override else fieldbox.outside(self)
        tk.Frame.configure(self, background=back)
        self._middle.configure(background=back)
        for side in (self._left, self._right):
            side.head.configure(background=back)
            side.title.configure(background=back, foreground=palette["text" if self.enabled else "text_disabled"], font=look.font(self, weight="bold"))
            side.count.configure(background=back, foreground=palette["text_muted" if self.enabled else "text_disabled"], font=look.font(self))
            side.panel.apply_palette(self._override)
            if side.search is not None:
                side.search.apply_palette(self._override)
        for button in self.buttons.values():
            button.apply_palette(self._override or {})
