"""A small contact manager: table, editable grid, search, validation and toasts."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import cards, dialogs, fields, look, model, navigation, press, search, theme, toast
from tkraft import grid as datagrid

COLUMNS = [
    {"key": "name", "heading": "Name", "type": "text"},
    {"key": "email", "heading": "Email", "type": "text"},
    {"key": "phone", "heading": "Phone", "type": "text"},
]
SEED = [
    {"name": "Ada Lovelace", "email": "ada@example.com", "phone": "+1 555 0101"},
    {"name": "Alan Turing", "email": "alan@example.com", "phone": "+44 555 0102"},
    {"name": "Grace Hopper", "email": "grace@example.com", "phone": "+1 555 0103"},
]


class ContactForm:
    """A panel that slides in from the right with one field per column."""

    def __init__(self, root: tk.Tk, table: model.TableModel, notifier: toast.Toast) -> None:
        self.table, self.notifier = table, notifier
        self.drawer = navigation.Drawer(root, title="New contact", size=340)
        gap = look.px(root, 6)
        self.inputs: dict[str, fields.LabeledEntry] = {}
        for column in COLUMNS:
            ttk.Label(self.drawer.body, text=column["heading"], style="Muted.TLabel").pack(anchor="w", pady=(2 * gap, gap))
            entry = self.inputs[column["key"]] = fields.LabeledEntry(self.drawer.body)
            entry.pack(fill="x")
        self.problem = ttk.Label(self.drawer.body, style="Muted.TLabel")
        self.problem.pack(anchor="w", pady=(gap, 0))
        press.Button(self.drawer.body, "Save contact", self.save, kind="accent", icon="check").pack(anchor="e", pady=2 * gap)

    def open(self) -> None:
        for entry in self.inputs.values():
            entry.value = ""
        self.problem.configure(text="")
        self.drawer.open()
        self.inputs["name"].focus_set()

    def save(self) -> None:
        contact = {key: entry.value.strip() for key, entry in self.inputs.items()}
        if not contact["name"]:
            self.problem.configure(text="A contact needs a name.")
            self.inputs["name"].focus_set()
            return
        self.table.append(contact)
        self.drawer.close()
        self.notifier.show(f"{contact['name']} was added", kind="success")


def main() -> None:
    root = tk.Tk()
    root.title("TKraft contacts")
    kit = theme.attach(root, {"mode": "system"})
    root.geometry(kit.size(900, 560))
    px = kit.px

    table = model.TableModel(COLUMNS, SEED)
    notifier = toast.Toast(root)
    form = ContactForm(root, table, notifier)

    card = cards.Card(root, title="Contacts", subtitle="Double-click a cell to edit it")
    card.pack(fill="both", expand=True, padx=px(8), pady=px(8))
    bar = ttk.Frame(card.body, style="Surface.TFrame")
    bar.pack(fill="x", pady=(0, px(12)))
    finder = search.SearchBox(bar, placeholder="Search contacts", search_on="change")
    finder.pack(side="left")
    g = datagrid.DataGrid(card.body, model=table, editable=True)
    status = ttk.Label(card.body, text="No contact is selected", style="Muted.TLabel")
    status.pack(side="bottom", anchor="w", pady=(px(10), 0))
    g.pack(fill="both", expand=True)

    def delete_contact() -> None:
        selected = list(g.selection)
        if not selected:
            notifier.show("Select a row first", kind="warning")
            return
        index = g.view.source_index(selected[0])  # the grid may be sorted or filtered, the table is not
        name = table.row(index)["name"]
        if dialogs.confirm(root, f"Delete {name}?", "The contact is removed from this list.", ok="Delete", danger=True):
            table.remove(index)
            notifier.show(f"{name} was deleted", kind="info")

    press.Button(bar, "Add contact", form.open, kind="accent", icon="plus").pack(side="right", padx=(px(8), 0))
    press.Button(bar, "Delete", delete_contact, icon="trash").pack(side="right")

    def on_select(indices: list[int]) -> None:
        row = g.view.row(indices[0]) if indices else None
        status.configure(text=f"{row['name']}, {row['email']}" if row else "No contact is selected")

    def on_search(text: str) -> None:
        needle = text.casefold()
        g.set_filter(None if not needle else lambda record: needle in " ".join(str(record[column["key"]]) for column in COLUMNS).casefold())

    g.on_select = on_select
    finder.on_search = on_search
    root.contacts = form  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
