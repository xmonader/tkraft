"""Drive the library the way an application does: import, theme, build widgets, tear down."""

from __future__ import annotations

import importlib
import pkgutil
import sys
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkraft
from tkraft import (
    buttons,
    chart,
    codeview,
    dialogs,
    duallist,
    fields,
    indicators,
    look,
    markdown,
    pages,
    pickers,
    propgrid,
    search,
    sliders,
    theme,
    toast,
    tooltip,
)


def import_every_module() -> None:
    package = importlib.import_module("tkraft")
    for item in pkgutil.iter_modules(package.__path__):
        importlib.import_module(f"tkraft.{item.name}")


def exercise_widgets(root: tk.Tk) -> None:
    theme.attach(root, {"mode": "dark"})
    root.geometry("900x640")
    notebook = pages.DocumentTabs(root)
    notebook.pack(fill="both", expand=True)

    controls = tk.Frame(notebook)
    notebook.add(controls, "Controls")
    buttons.Switch(controls, text="Wi-Fi", checked=True).pack(anchor="w", pady=4)
    buttons.SplitButton(controls, text="Save", items=["Save as...", "Export"]).pack(anchor="w", pady=4)
    sliders.Rating(controls, value=3.5, allow_half=True).pack(anchor="w", pady=4)
    search.SearchBox(controls, placeholder="Search").pack(anchor="w", pady=4)
    fields.LabeledEntry(controls, placeholder="Name", clear_button=True).pack(anchor="w", pady=4)
    pickers.DateField(controls).pack(anchor="w", pady=4)
    tip_target = buttons.Switch(controls, text="Tips")
    tip_target.pack(anchor="w", pady=4)
    tooltip.Tooltip(tip_target, "A themed tip")

    data = tk.Frame(notebook)
    notebook.add(data, "Data")
    duallist.DualList(data, items=["Red", "Green", "Blue"], selected=["Green"]).pack(fill="both", expand=True)
    propgrid.PropertyGrid(data, target={"name": "Ada", "active": True}).pack(fill="both", expand=True)

    text = tk.Frame(notebook)
    notebook.add(text, "Text")
    view = markdown.MarkdownView(text)
    view.pack(fill="both", expand=True)
    view.set_markdown("# Hello TKraft\n\nA **themed** view.")
    editor = codeview.CodeEditor(text)
    editor.pack(fill="both", expand=True)

    more = tk.Frame(notebook)
    notebook.add(more, "More")
    indicators.Led(more, on=True, text="Link").pack(anchor="w")
    chart.Chart(more, width=320, height=180).pack()
    pages.Wizard(more).pack(fill="both", expand=True)

    root.update()
    colours = look.colours(root)
    assert colours["surface"].startswith("#")
    notice = toast.Toast(root)
    notice.show("Ready", kind="success")
    root.update()
    dialog = dialogs.InputDialog(root, title="Name", prompt="Name:")
    assert dialog.prompt == "Name:"
    notebook.close(more)
    root.update()


def main() -> None:
    import_every_module()
    assert tkraft.__version__
    root = tk.Tk()
    root.withdraw()
    try:
        exercise_widgets(root)
    finally:
        root.destroy()
    print("verify: imported every module and exercised the polished widgets")


if __name__ == "__main__":
    main()
