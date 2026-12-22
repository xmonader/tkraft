"""An ordinary ttk program. TKraft changes its look with one line and nothing else.

    python examples/before_after.py          # with TKraft
    python examples/before_after.py plain    # the same program as Tk draws it
    python examples/before_after.py dark
"""

from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tkraft import theme

ORDERS = (("1001", "Alice Moreau", "Paris", "184.50"), ("1002", "Bob Keller", "Berlin", "72.00"), ("1003", "Carol Duarte", "Lisbon", "310.25"),
          ("1004", "Dina Hassan", "Cairo", "96.80"), ("1005", "Erik Lund", "Oslo", "128.40"))


def build(root: tk.Tk) -> None:
    """Only tkinter and ttk from here on."""
    root.title("Orders")
    page = ttk.Frame(root, padding="18p")
    page.pack(fill="both", expand=True)
    page.columnconfigure((1, 3), weight=1)
    page.rowconfigure(3, weight=1)
    for column, (label, make) in enumerate((("Customer", lambda: ttk.Entry(page)), ("City", lambda: ttk.Combobox(page, values=[row[2] for row in ORDERS])))):
        ttk.Label(page, text=label).grid(row=0, column=2 * column, sticky="w", padx=(f"{18 * column}p", "9p"))
        field = make()
        field.insert(0, ORDERS[0][1 + column])
        field.grid(row=0, column=2 * column + 1, sticky="ew")
    root.express, root.speed = tk.BooleanVar(root, True), tk.StringVar(root, "week")  # type: ignore[attr-defined]
    choices = ttk.Frame(page)
    choices.grid(row=1, column=0, columnspan=4, sticky="w", pady="12p")
    ttk.Checkbutton(choices, text="Send a receipt", variable=root.express).pack(side="left", padx=(0, "18p"))  # type: ignore[attr-defined]
    for text, value in (("This week", "week"), ("Next month", "month")):
        ttk.Radiobutton(choices, text=text, value=value, variable=root.speed).pack(side="left", padx=(0, "12p"))  # type: ignore[attr-defined]
    ttk.Label(page, text="Discount").grid(row=2, column=0, sticky="w", pady=(0, "12p"))
    ttk.Scale(page, from_=0, to=50, value=18).grid(row=2, column=1, columnspan=3, sticky="ew", pady=(0, "12p"))
    table = ttk.Treeview(page, columns=("number", "customer", "city", "total"), show="headings", height=6)
    for key, width, side in (("number", 80, "w"), ("customer", 190, "w"), ("city", 120, "w"), ("total", 90, "e")):
        table.heading(key, text=key.capitalize(), anchor=side)
        table.column(key, width=width, anchor=side)
    for row in ORDERS:
        table.insert("", "end", iid=row[0], values=row)
    table.selection_set("1003")
    table.grid(row=3, column=0, columnspan=4, sticky="nsew")
    ttk.Progressbar(page, value=64).grid(row=4, column=0, columnspan=4, sticky="ew", pady="12p")
    buttons = ttk.Frame(page)
    buttons.grid(row=5, column=0, columnspan=4, sticky="e")
    ttk.Button(buttons, text="Cancel").pack(side="left", padx=(0, "6p"))
    ttk.Button(buttons, text="Save order", style="Accent.TButton").pack(side="left")


def main() -> None:
    root = tk.Tk()
    if "plain" not in sys.argv:
        theme.attach(root, {"mode": "dark" if "dark" in sys.argv else "light"})  # the one line
    build(root)
    root.mainloop()


if __name__ == "__main__":
    main()
