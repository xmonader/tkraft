"""Showcase: every kind of TKraft component on one window."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import buttons, chart, codeview, indicators, look, markdown, search, sliders, toast

rows = [
    {"name": "Alice", "score": 92, "city": "Paris"},
    {"name": "Bob", "score": 74, "city": "Berlin"},
    {"name": "Carol", "score": 88, "city": "Lisbon"},
]


def main() -> None:
    root = tk.Tk()
    root.title("TKraft showcase")
    root.geometry("900x620")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)

    notebook = ttk.Notebook(root)
    notebook.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)

    # -- controls ---------------------------------------------------------------
    controls = ttk.Frame(notebook, padding=12)
    notebook.add(controls, text="Controls")
    r = 0
    buttons.Switch(controls, text="Wi-Fi", checked=True).grid(row=r, column=0, sticky="w", pady=4); r += 1
    buttons.SplitButton(controls, text="Save", items=["Save as...", "Save a copy", "-", "Export"]).grid(row=r, column=0, sticky="w", pady=4); r += 1
    buttons.ButtonGroup(controls, items=["Day", "Week", "Month"]).grid(row=r, column=0, sticky="w", pady=4); r += 1
    buttons.LinkLabel(controls, text="Documentation", url="https://example.com").grid(row=r, column=0, sticky="w", pady=4); r += 1
    sliders.RangeSlider(controls, minimum=0, maximum=100, low=20, high=70).grid(row=r, column=0, sticky="w", pady=4); r += 1
    sliders.Dial(controls, value=42).grid(row=r, column=0, sticky="w", pady=4); r += 1
    sliders.Rating(controls, value=3.5, allow_half=True).grid(row=r, column=0, sticky="w", pady=4); r += 1
    search.SearchBox(controls, placeholder="Search").grid(row=r, column=0, sticky="w", pady=4); r += 1
    search.TagInput(controls, tags=["python", "tkinter"]).grid(row=r, column=0, sticky="w", pady=4); r += 1
    search.Breadcrumb(controls, path=["Home", "Projects", "TKraft"]).grid(row=r, column=0, sticky="w", pady=4); r += 1

    # -- indicators -------------------------------------------------------------
    indicators_tab = ttk.Frame(notebook, padding=12)
    notebook.add(indicators_tab, text="Indicators")
    indicators.RadialGauge(indicators_tab, value=62, label="Load", unit="%").grid(row=0, column=0, padx=8, pady=8)
    indicators.Led(indicators_tab, on=True, text="Link").grid(row=0, column=1, padx=8, pady=8)
    indicators.SevenSegment(indicators_tab, value="12.34", digits=5).grid(row=1, column=0, padx=8, pady=8)
    indicators.Avatar(indicators_tab, person="Ada Lovelace").grid(row=1, column=1, padx=8, pady=8)
    badge_target = tk.Button(indicators_tab, text="Inbox")
    badge_target.grid(row=2, column=0, padx=8, pady=8)
    badge = indicators.Badge(indicators_tab, count=7)
    badge.grid(row=2, column=0, padx=8, pady=8)
    badge.attach(badge_target)
    indicators.BusySpinner(indicators_tab, active=True).grid(row=2, column=1, padx=8, pady=8)

    # -- data -------------------------------------------------------------------
    data_tab = ttk.Frame(notebook, padding=12)
    notebook.add(data_tab, text="Data")
    from tkraft import grid as datagrid

    grid = datagrid.DataGrid(data_tab, columns=["name", "score", "city"], rows=rows, sortable=True, filter_row=True)
    grid.pack(fill="both", expand=True)

    # -- text -------------------------------------------------------------------
    text_tab = ttk.Frame(notebook, padding=12)
    notebook.add(text_tab, text="Text")
    markdown.MarkdownView(text_tab).pack(fill="both", expand=True)
    mv = text_tab.winfo_children()[-1]
    mv.insert("1.0", "# Hello TKraft\n\nThis is **markdown** with a [link](https://example.com).")

    code_tab = ttk.Frame(notebook, padding=12)
    notebook.add(code_tab, text="Code")
    ce = codeview.CodeEditor(code_tab)
    ce.pack(fill="both", expand=True)
    ce.text.insert("1.0", "def greet(name):\n    return f'hello {name}'\n")

    # -- toast ------------------------------------------------------------------
    toast_tab = ttk.Frame(notebook, padding=12)
    notebook.add(toast_tab, text="Toast")
    t = toast.Toast(root)

    def show_toast() -> None:
        t.show("Saved successfully", kind="success")

    tk.Button(toast_tab, text="Show toast", command=show_toast).pack(pady=20)

    # -- chart ------------------------------------------------------------------
    chart_tab = ttk.Frame(notebook, padding=12)
    notebook.add(chart_tab, text="Chart")
    from tkraft.model import TableModel

    model = TableModel(columns=[{"key": "x", "type": "int"}, {"key": "y", "type": "int"}], rows=[{"x": 1, "y": 3}, {"x": 2, "y": 7}, {"x": 3, "y": 5}, {"x": 4, "y": 9}])
    c = chart.Chart(chart_tab, width=400, height=260)
    c.pack(fill="both", expand=True)
    c.bind_model(model, x="x", y="y")

    root.mainloop()


if __name__ == "__main__":
    main()