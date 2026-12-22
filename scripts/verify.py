"""Drive the library the way an application does: import, theme, build widgets, tear down."""

from __future__ import annotations

import importlib
import pkgutil
import sys
import tempfile
import tkinter as tk
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkraft
from tkraft import (
    agenda,
    buttons,
    cards,
    carousel,
    chart,
    codeview,
    dialogs,
    docking,
    duallist,
    feedback,
    fields,
    grid,
    imageview,
    indicators,
    look,
    markdown,
    navigation,
    pages,
    pickers,
    popover,
    press,
    propgrid,
    rich_format,
    richtext,
    search,
    slider,
    sliders,
    theme,
    toast,
    toggles,
    tooltip,
    window,
)
from tkraft.print_layout import Document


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

    exercise_modern_components(root, notebook)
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


def exercise_modern_components(root: tk.Tk, notebook: pages.DocumentTabs) -> None:
    """Use the cards, inputs and navigation by their public calls and check what comes back."""
    page = tk.Frame(notebook)
    notebook.add(page, "Modern")
    card = cards.Card(page, title="Report")
    card.pack(fill="both", expand=True)
    pressed: list[str] = []
    press.Button(card.body, "Save", lambda: pressed.append("save"), kind="accent", icon="check").pack()
    card.body.winfo_children()[-1].invoke()
    agree = toggles.Checkbox(card.body, "I agree")
    agree.pack()
    agree.toggle()
    volume = slider.Slider(card.body, 0, 100, 40)
    volume.pack()
    volume.value = 75
    try:
        volume.value = 250
    except ValueError:
        pass
    else:
        raise AssertionError("a slider took a value outside its range")
    progress = feedback.ProgressBar(card.body, 30)
    progress.pack(fill="x")
    pager = navigation.Pagination(card.body, total=95, page_size=10)
    pager.pack()
    drawer = navigation.Drawer(root, title="Details", animated=False)
    drawer.open()
    root.update()
    assert pressed == ["save"] and agree.checked and volume.value == 75 and progress.value == 30
    assert drawer.is_open
    drawer.close()
    root.update()
    assert not drawer.is_open


def exercise_desktop_components(root: tk.Tk, folder: Path) -> None:
    """Build a main window with docked panels, put a component in each and check the files they write."""
    top = tk.Toplevel(root)
    ran: list[str] = []
    app = window.AppWindow(top, "Verify")
    app.menu_bar.add_menu("&File", [navigation.MenuItem("Save", lambda: ran.append("save"), shortcut="Ctrl+S")])
    status = app.status_bar.add_panel("Ready", width="stretch")
    area = docking.DockArea(top)
    area.pack(fill="both", expand=True)
    made: dict[str, tk.Misc] = {}

    def keep(name: str, widget: tk.Widget) -> None:
        made[name] = widget
        widget.pack(fill="both", expand=True)

    rows = [{"city": city, "orders": orders} for city, orders in (("Paris", 3), ("Cairo", 40), ("Paris", 7))]
    columns = [{"key": "city", "heading": "City"}, {"key": "orders", "heading": "Orders", "type": "int"}]
    area.add("grid", "Orders", lambda body: keep("grid", grid.DataGrid(body, columns=columns, rows=rows, frozen=1)), side="left")
    area.add("plan", "Plan", lambda body: keep("plan", agenda.Agenda(body, [agenda.Event(1, "Review", datetime(2026, 3, 2, 11), datetime(2026, 3, 2, 12))])), side="right")
    area.add("text", "Text", lambda body: keep("text", richtext.RichTextEditor(body, rich_format.from_markdown("# Plan\n\nA **bold** word"))), side="bottom")
    picture = tk.PhotoImage(master=root, width=60, height=40)
    keep("view", imageview.ImageView(area.central, picture))
    keep("slides", carousel.Carousel(area.central, [picture, picture]))
    root.update()
    table, plan, text, slides = made["grid"], made["plan"], made["text"], made["slides"]
    table.group_by(["city"])  # type: ignore[attr-defined]
    table.to_csv(folder / "orders.csv")  # type: ignore[attr-defined]
    assert (folder / "orders.csv").read_text(encoding="utf-8-sig").splitlines()[0] == "City,Orders"
    plan.add(agenda.Event(2, "Lunch", datetime(2026, 3, 2, 12), datetime(2026, 3, 2, 13)))  # type: ignore[attr-defined]
    assert "**bold**" in text.to_markdown()  # type: ignore[attr-defined]
    slides.next()  # type: ignore[attr-defined]
    area.float("plan")
    root.update()
    area.dock("plan", "left")
    bubble = popover.Popover(made["view"])
    bubble.open()
    root.update()
    assert bubble.is_open
    bubble.close()
    status.text = "Done"
    plot = chart.Chart(top, kind="stacked", width=400, height=240)
    plot.set_data(["Jan", "Feb"], {"Online": [3, 4], "Shop": [5, 2]})
    plot.pack()
    root.update()
    plot.to_svg(folder / "orders.svg")
    assert "<svg" in (folder / "orders.svg").read_text(encoding="utf-8")
    report = Document(title="Orders")
    report.heading("Orders")
    report.table(["City", "Orders"], [[row["city"], row["orders"]] for row in rows])
    report.save(folder / "orders.pdf")
    assert (folder / "orders.pdf").read_bytes().startswith(b"%PDF-")
    top.destroy()
    root.update()


def main() -> None:
    import_every_module()
    assert tkraft.__version__
    root = tk.Tk()
    root.withdraw()
    try:
        exercise_widgets(root)
        with tempfile.TemporaryDirectory() as folder:
            exercise_desktop_components(root, Path(folder))
    finally:
        root.destroy()
    print("verify: imported every module and exercised the polished widgets")


if __name__ == "__main__":
    main()
