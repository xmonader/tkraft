"""A small contact manager: table, editable grid, search, validation and toasts."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import dialogs, grid as datagrid, model, toast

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
    root.columnconfigure(0, weight=1)
    root.rowconfigure(1, weight=1)

    table = model.TableModel(COLUMNS, SEED)
    notifier = toast.Toast(root)

    # toolbar
    bar = ttk.Frame(root, padding=8)
    bar.grid(row=0, column=0, sticky="ew")
    search_var = tk.StringVar()
    ttk.Entry(bar, textvariable=search_var, width=24).pack(side="left", padx=(0, 8))
    ttk.Label(bar, text="search").pack(side="left", padx=(0, 16))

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
        index = selected[0]
        row = table.row(index)
        if tk.messagebox.askyesno("Delete", f"Delete {row['name']}?"):
            table.remove(index)
            notifier.show("Contact deleted", kind="info")

    ttk.Button(bar, text="Add", command=add_contact).pack(side="left", padx=4)
    ttk.Button(bar, text="Delete", command=delete_contact).pack(side="left", padx=4)

    # grid
    g = datagrid.DataGrid(root, model=table, editable=True, filter_row=True)
    g.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))

    status = ttk.Label(root, text="Double-click a cell to edit. Enter commits, Escape cancels.", padding=8)
    status.grid(row=2, column=0, sticky="ew")

    # live search filters the model view through the grid's filter row already;
    # also keep the status updated
    def on_select(indices) -> None:
        if indices:
            row = table.row(indices[0])
            status.config(text=f"Selected: {row['name']} <{row['email']}>")

    g.on_select = on_select

    root.mainloop()


if __name__ == "__main__":
    main()