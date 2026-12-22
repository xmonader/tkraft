"""A small contact manager: table, editable grid, search, validation and toasts."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import messagebox, ttk

from tkraft import dialogs, model, search, theme, toast
from tkraft import grid as datagrid

COLUMNS = [
    {"key": "name", "type": "text"},
    {"key": "email", "type": "text"},
    {"key": "phone", "type": "text"},
]
SEED = [
    {"name": "Ada Lovelace", "email": "ada@example.com", "phone": "+1 555 0101"},
    {"name": "Alan Turing", "email": "alan@example.com", "phone": "+44 555 0102"},
    {"name": "Grace Hopper", "email": "grace@example.com", "phone": "+1 555 0103"},
]


def main() -> None:
    root = tk.Tk()
    root.title("TKraft contacts")
    root.geometry("760x460")
    theme.attach(root, {"mode": "system"})
    root.columnconfigure(0, weight=1)
    root.rowconfigure(1, weight=1)

    table = model.TableModel(COLUMNS, SEED)
    notifier = toast.Toast(root)

    bar = ttk.Frame(root, padding=8)
    bar.grid(row=0, column=0, sticky="ew")
    finder = search.SearchBox(bar, placeholder="Search contacts", search_on="change")
    finder.pack(side="left", padx=(0, 8))

    def add_contact() -> None:
        name = dialogs.InputDialog(root, title="New contact", prompt="Name:", required=True).execute()
        if name is None:
            return
        email = dialogs.InputDialog(root, title="New contact", prompt="Email:").execute()
        if email is None:
            return
        phone = dialogs.InputDialog(root, title="New contact", prompt="Phone:").execute()
        if phone is None:
            return
        table.append({"name": name, "email": email, "phone": phone})
        notifier.show("Contact added", kind="success")

    def delete_contact() -> None:
        selected = list(g.selection)
        if not selected:
            notifier.show("Select a row first", kind="warning")
            return
        index = g.view.source_index(selected[0])  # the grid may be sorted or filtered, the table is not
        row = table.row(index)
        if messagebox.askyesno("Delete", f"Delete {row['name']}?"):
            table.remove(index)
            notifier.show("Contact deleted", kind="info")

    ttk.Button(bar, text="Add", command=add_contact).pack(side="left", padx=4)
    ttk.Button(bar, text="Delete", command=delete_contact).pack(side="left", padx=4)

    g = datagrid.DataGrid(root, model=table, editable=True, filter_row=True)
    g.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))

    status = ttk.Label(root, text="Double-click a cell to edit. Enter commits, Escape cancels.", padding=8)
    status.grid(row=2, column=0, sticky="ew")

    def on_select(indices) -> None:
        if indices:
            row = g.view.row(indices[0])
            status.config(text=f"Selected: {row['name']} <{row['email']}>")

    def on_search(text: str) -> None:
        needle = text.casefold()
        g.set_filter(None if not needle else lambda record: needle in " ".join(str(record[key]) for key in ("name", "email", "phone")).casefold())

    g.on_select = on_select
    finder.on_search = on_search

    root.mainloop()


if __name__ == "__main__":
    main()
