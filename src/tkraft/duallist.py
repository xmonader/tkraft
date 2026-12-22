"""DualList: move items between an "available" list and a "selected" list. Standard library only.

    dual = DualList(parent, items=["Red", "Green", "Blue"], selected=["Green"])
    dual.on_change = lambda chosen: print(chosen)      # the selected items
    dual.model = TableModel(rows=[...])                 # or feed the items from a model table

Choose items and press the arrow buttons, double-click an item, or press Enter or the Right and Left
keys in a list. ``keep_order`` (the default) keeps both lists in the order of ``items``; without it
the selected list is in the order the items were added. ``value`` is the list of selected items.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import look as look
from . import model as models
from . import tooltip as tooltip


class DualList(look.Watchable, models.ModelClient, tk.Frame):
    """Two lists and the buttons that move items between them."""

    def __init__(self, master: tk.Misc, items: Iterable[str] = (), selected: Iterable[str] = (), available_title: str = "Available",
                 selected_title: str = "Selected", keep_order: bool = True, column: str = "", state: str = "normal", **options: Any) -> None:
        super().__init__(master, borderwidth=0, takefocus=0, **options)
        self._init_watch()
        self._state = ctl.check_state(state)
        self.keep_order = bool(keep_order)
        self.column = str(column)
        self._items: list[str] = []
        self._selected: list[str] = []
        self._override: dict[str, str] | None = None
        self.design_size = False
        self.columnconfigure(0, weight=1, uniform="lists")
        self.columnconfigure(2, weight=1, uniform="lists")
        self.rowconfigure(1, weight=1)
        self.left_title = tk.Label(self, text=available_title, anchor="w")
        self.right_title = tk.Label(self, text=selected_title, anchor="w")
        self.left_title.grid(row=0, column=0, sticky="ew")
        self.right_title.grid(row=0, column=2, sticky="ew")
        self.available_box = self._make_box(0)
        self.selected_box = self._make_box(2)
        middle = tk.Frame(self, borderwidth=0)
        middle.grid(row=1, column=1, padx=look.px(self, 6))
        self.buttons = {
            "add": self._button(middle, "\u203a", self.add_selected, "Add the chosen items"),
            "add_all": self._button(middle, "\u00bb", self.add_all, "Add all items"),
            "remove": self._button(middle, "\u2039", self.remove_selected, "Remove the chosen items"),
            "remove_all": self._button(middle, "\u00ab", self.remove_all, "Remove all items"),
        }
        for button in self.buttons.values():
            button.pack(fill="x", pady=look.px(self, 2))
        self.bind("<Destroy>", self._model_widget_destroyed, add="+")
        self.set_items(items, selected)
        look.follow(self, self.restyle)
        self.restyle()

    # -- construction ------------------------------------------------------------------------------

    def _make_box(self, column: int) -> tk.Listbox:
        frame = tk.Frame(self, borderwidth=0)
        frame.grid(row=1, column=column, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        box = tk.Listbox(frame, selectmode="extended", exportselection=False, activestyle="none", borderwidth=1, relief="flat",
                         highlightthickness=look.px(self, 2))
        bar = ttk.Scrollbar(frame, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=look.hide_when_not_needed(bar))
        box.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        bar.grid_remove()
        side = "available" if column == 0 else "selected"
        box.bind("<Double-Button-1>", lambda event, s=side: self._double(s, event))
        for key in ("<Return>", "<KP_Enter>"):
            box.bind(key, lambda _e, s=side: self._key_move(s))
        box.bind("<Right>" if column == 0 else "<Left>", lambda _e, s=side: self._key_move(s))
        if column:
            box.bind("<Delete>", lambda _e: self._key_move("selected"))
        return box

    def _button(self, parent: tk.Misc, text: str, command: Callable[[], None], tip: str) -> tk.Button:
        button = tk.Button(parent, text=text, command=command, width=3, takefocus=1)
        # Tk lights a button under the pointer on X11 only
        button.bind("<Enter>", lambda _e: button.configure(background=button.cget("activebackground")) if button.cget("state") != "disabled" else None)
        button.bind("<Leave>", lambda _e: button.configure(background=self._button_colour))
        tooltip.Tooltip(button, tip)
        return button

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
        for box, contents in ((self.available_box, self.available), (self.selected_box, self._selected)):
            top, active = box.nearest(0), box.index("active")
            box.configure(state="normal")  # a disabled list cannot be filled
            box.delete(0, "end")
            for item in contents:
                box.insert("end", item)
            if contents:
                box.yview(max(0, top))
                box.activate(max(0, min(active, len(contents) - 1)))
            box.configure(state=self._state)
        self._update_buttons()

    def _update_buttons(self) -> None:
        on = self._state == "normal"
        for name, button in self.buttons.items():
            empty = not (self.available if name.startswith("add") else self._selected)
            button.configure(state="normal" if on and not empty else "disabled")

    def _chosen(self, box: tk.Listbox) -> list[str]:
        return [box.get(index) for index in box.curselection()]

    def move(self, names: Iterable[str]) -> None:
        """Select the given available items."""
        if self._state != "normal":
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
        if self._state != "normal":
            return
        gone = set(names) & set(self._selected)
        if gone:
            self._selected = [item for item in self._selected if item not in gone]
            self._fill()
            self._changed()

    def add_selected(self) -> None:
        self.move(self._chosen(self.available_box))

    def add_all(self) -> None:
        self.move(self.available)

    def remove_selected(self) -> None:
        self.unmove(self._chosen(self.selected_box))

    def remove_all(self) -> None:
        self.unmove(self._selected)

    def _double(self, side: str, event: tk.Event) -> None:
        box = self.available_box if side == "available" else self.selected_box
        index = box.nearest(event.y)
        if index < 0 or index >= box.size() or not box.bbox(index):
            return
        name = box.get(index)
        self.move([name]) if side == "available" else self.unmove([name])

    def _key_move(self, side: str) -> str:
        self.add_selected() if side == "available" else self.remove_selected()
        return "break"

    # -- state and look --------------------------------------------------------------------------------

    @property
    def state(self) -> str:
        return self._state

    @property
    def enabled(self) -> bool:
        return self._state == "normal"

    def set_enabled(self, enabled: bool) -> None:
        self.configure(state="normal" if enabled else "disabled")

    def configure(self, cnf: Any = None, **options: Any) -> Any:  # type: ignore[override]
        if isinstance(cnf, dict):
            options, cnf = {**cnf, **options}, None
        changed = "state" in options
        if changed:
            self._state = ctl.check_state(options.pop("state"))
        result = super().configure(**options) if options else (None if changed else super().configure())
        if changed and hasattr(self, "buttons"):
            self.restyle()
        return result

    config = configure  # type: ignore[assignment]

    def cget(self, key: str) -> Any:
        return self._state if key == "state" else super().cget(key)

    def apply_palette(self, colours: dict[str, str]) -> None:
        self._override = dict(colours)
        self.restyle()

    def use_design_size(self) -> None:
        self.design_size = True
        self.restyle()

    def restyle(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        palette = look.colours(self, self._override)
        on = self._state == "normal"
        font = look.font(self, "TkDefaultFont")
        super().configure(background=palette["window"])
        for title in (self.left_title, self.right_title):
            title.configure(background=palette["window"], foreground=palette["text"] if on else palette["text_disabled"], font=look.font(self, "TkDefaultFont", 1.0, "bold"))
        for box in (self.available_box, self.selected_box):
            box.configure(
                background=palette["surface"] if on else palette["surface_alt"], foreground=palette["text"] if on else palette["text_disabled"],
                selectbackground=palette["accent"], selectforeground=palette["accent_text"], font=font,
                highlightbackground=palette["border"], highlightcolor=palette["accent"], disabledforeground=palette["text_disabled"],
                state="normal" if on else "disabled",
            )
            box.master.configure(background=palette["window"])
        for child in self.grid_slaves(row=1, column=1):
            child.configure(background=palette["window"])
        hover = look.blend(self, palette["surface_alt"], palette["accent"], 0.18)
        self._button_colour = palette["surface_alt"]
        for button in self.buttons.values():
            button.configure(background=palette["surface_alt"], foreground=palette["text"], activebackground=hover,
                             activeforeground=palette["text"], disabledforeground=palette["text_disabled"], highlightbackground=palette["border"],
                             highlightcolor=palette["accent"], font=font, relief="flat", borderwidth=1, cursor="hand2")
        self._update_buttons()
