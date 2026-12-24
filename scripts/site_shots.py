"""Take the pictures of the website: real windows of the examples, in light and dark, at double density. Components that
the gallery does not show get a small window of their own here. ``win95`` and ``beos`` have one appearance, so one picture.

    python scripts/site_shots.py              # all of them, into site/shots (needs xvfb-run and Pillow)
    python scripts/site_shots.py charts grid  # some of them
"""

from __future__ import annotations

import datetime
import os
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "site" / "shots"
PAGES = ("overview", "buttons", "fields", "selection", "pickers", "grid", "lists", "charts", "calendar", "pictures", "feedback", "indicators", "navigation", "docking", "windows", "editors", "writing")
OTHERS = ("workbench", "orders", "preview")
SCENES = ("launcher", "gantt", "treemap", "hexview", "diffview", "listview", "treetable", "daterange", "mdi", "coolbar")
DIALOGS = ("savedialog", "aboutdialog", "pagesetup")
STYLES = ("style-modern", "style-win95", "style-beos")  # the same gallery page in each style
STYLE_PAGE = "selection"
SCALE = 2
JOBS = 4

ORDERS_PY = '''"""Orders and what they add up to."""

from dataclasses import dataclass, field


@dataclass
class Line:
    name: str
    price: int  # in cents
    count: int = 1


@dataclass
class Order:
    """One customer's order."""

    number: int
    lines: list[Line] = field(default_factory=list)

    def total(self, discount: float = 0.0) -> int:
        """The sum in cents, less a discount."""
        if discount > 1:
            raise ValueError(f"discount is a fraction, not {discount!r}")
        amount = sum(line.price * line.count for line in self.lines)
        return round(amount * (1 - discount))


def report(orders: list[Order]) -> None:
    for order in orders:
        print(f"Order {order.number}: {order.total() / 100:8.2f}")
    print(f"{len(orders)} orders")


if __name__ == "__main__":
    tea, milk = Line("Tea", 420, 2), Line("Milk", 135)
    report([Order(1001, [tea, milk]), Order(1002, [tea]), Order(1003, [milk])])
'''


def settle(root: tk.Tk, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        time.sleep(0.01)


def save(root: tk.Misc, name: str) -> None:
    from PIL import ImageGrab

    box = root.winfo_rootx(), root.winfo_rooty(), root.winfo_rootx() + root.winfo_width(), root.winfo_rooty() + root.winfo_height()
    ImageGrab.grab(bbox=box, xdisplay="").save(SHOTS / f"{name}.webp", quality=88, method=6)


def example(name: str) -> dict[str, Any]:
    return runpy.run_path(str(ROOT / "examples" / f"{name}.py"), run_name="shot")


def gallery(root: tk.Tk, page: str, mode: str) -> None:
    example("showcase")["Gallery"](root, mode, page)
    root.geometry(f"{1180 * SCALE}x{780 * SCALE}+0+0")


def orders(root: tk.Tk, mode: str) -> None:
    program = example("before_after")
    if mode != "plain":
        program["theme"].attach(root, {"mode": mode})
    program["build"](root)
    scale = 1 if mode == "plain" else SCALE
    root.geometry(f"{760 * scale}x{500 * scale}+0+0")


def preview(root: tk.Tk, mode: str) -> None:
    window = example("showcase")["Gallery"](root, mode, "windows")
    window.print_report()
    root.withdraw()
    window.preview.geometry(f"{1180 * SCALE}x{780 * SCALE}+0+0")
    root.shown = window.preview  # type: ignore[attr-defined]


def workbench(root: tk.Tk, mode: str, folder: Path) -> None:
    project = folder / "orders"
    (project / "tests").mkdir(parents=True)
    (project / "orders.py").write_text(ORDERS_PY, encoding="utf-8")
    (project / "tests" / "test_orders.py").write_text('from orders import Line, Order\n\n\ndef test_total():\n    assert Order(1, [Line("Tea", 420)]).total() == 420\n', encoding="utf-8")
    (project / "package.json").write_text('{"name": "orders", "version": "1.2.0"}\n', encoding="utf-8")
    bench = example("workbench")["Workbench"](root, project, mode)
    root.geometry(f"{1240 * SCALE}x{800 * SCALE}+0+0")
    bench.open(project / "tests" / "test_orders.py")
    bench.open(project / "orders.py")
    settle(root, 0.5)
    bench.run()
    settle(root, 5.5)  # until the message has gone
    text = bench.page.editor.text
    text.insert("25.0", "        limit = = 3\n")
    text.focus_force()
    text.mark_set("insert", "24.0 lineend")
    text.see("30.0")
    bench.show_place()


def styled(root: tk.Tk, style: str, mode: str) -> None:
    example("showcase")["Gallery"](root, mode or "light", STYLE_PAGE, style)
    root.geometry(f"{1100 * SCALE}x{700 * SCALE}+0+0")


def window(root: tk.Tk, mode: str, title: str, width: int, height: int) -> Any:
    """A themed window of a given size in design pixels; returns the frame to fill."""
    from tkinter import ttk

    from tkraft import theme

    theme.attach(root, {"mode": mode})
    root.title(title)
    root.geometry(f"{width * SCALE}x{height * SCALE}+0+0")
    body = ttk.Frame(root, padding=14 * SCALE)
    body.pack(fill="both", expand=True)
    return body


def launcher(root: tk.Tk, mode: str, _folder: Path) -> None:
    from tkraft import theme

    program = example("launcher")
    program["Launcher"](root, theme.attach(root, {"mode": mode}))
    root.geometry(f"{1040 * SCALE}x{680 * SCALE}+0+0")


def gantt(root: tk.Tk, mode: str, _folder: Path) -> None:
    from tkraft.gantt import Gantt, Task

    body = window(root, mode, "House plan", 1000, 440)
    today = datetime.date.today()
    monday = today - datetime.timedelta(days=today.weekday())

    def day(offset: int) -> datetime.date:
        return monday + datetime.timedelta(days=offset - 7)

    chart = Gantt(body, names_width=180 * SCALE)
    chart.pack(fill="both", expand=True)
    chart.set_tasks([
        Task("prep", "Preparation", day(0)),
        Task("permit", "Building permit", day(0), day(3), progress=1, parent="prep"),
        Task("survey", "Survey the plot", day(2), day(4), progress=1, parent="prep"),
        Task("shell", "Shell", day(7)),
        Task("found", "Foundations", day(7), day(10), progress=0.8, parent="shell", depends=("permit", "survey")),
        Task("walls", "Walls", day(11), day(17), progress=0.2, parent="shell", depends=("found",)),
        Task("roof", "Roof", day(16), day(21), parent="shell", depends=("walls",)),
        Task("dry", "Roof on", day(22), milestone=True, parent="shell", depends=("roof",)),
        Task("inside", "Inside", day(21)),
        Task("wires", "Wiring", day(21), day(24), parent="inside", depends=("walls",)),
        Task("floor", "Floors", day(25), day(29), parent="inside", depends=("wires",)),
    ])
    chart.current = "walls"
    settle(root, 0.5)
    chart.go_to(day(0))


def treemap(root: tk.Tk, mode: str, _folder: Path) -> None:
    """The sizes of this repository's own files, in KiB."""
    from tkraft.treemap import TreeMap

    def files(folder: str) -> list[dict[str, Any]]:
        found = (path for path in (ROOT / folder).iterdir() if path.is_file() and path.suffix in {".py", ".md", ".png", ".webp"})
        sizes = sorted(((path.stat().st_size / 1024, path.name) for path in found), reverse=True)
        return [{"name": name, "value": size} for size, name in sizes[:14]]

    body = window(root, mode, "Disk use", 900, 520)
    items = [{"name": name, "colour_key": name, "children": files(name)} for name in ("src/tkraft", "tests", "examples", "docs")]
    for item in items:
        item["name"] = item["name"].replace("src/", "")
    view = TreeMap(body, items, title="Largest files of the repository", format=lambda value: f"{value:,.0f} KiB")
    view.pack(fill="both", expand=True)


def hexview(root: tk.Tk, mode: str, folder: Path) -> None:
    from tkraft.hexview import HexEditor

    path = folder / "customers.db"
    with sqlite3.connect(path) as database:
        database.execute("PRAGMA page_size = 512")
        database.execute("CREATE TABLE customers (name TEXT, city TEXT, orders INTEGER)")
        rows = [("Alice Moreau", "Paris", 3), ("Bob Keller", "Cairo", 40), ("Carol Duarte", "Vienna", 77), ("Dina Hassan", "Lisbon", 114),
                ("Erik Lund", "Madrid", 151), ("Fatima Rahal", "Berlin", 188), ("George Ellis", "Oslo", 15), ("Hana Sato", "Paris", 52),
                ("Ivan Petrov", "Cairo", 89), ("Julia Weiss", "Vienna", 126)]
        database.executemany("INSERT INTO customers VALUES (?, ?, ?)", rows)
    database.close()
    data = path.read_bytes()
    body = window(root, mode, "customers.db", 700, 390)
    editor = HexEditor(body, data)
    editor.pack(fill="both", expand=True)
    start = data.index(b"Alice")
    editor.write_bytes(start, b"Alicia")
    settle(root, 0.3)
    editor.goto(len(data) - 1)
    settle(root, 0.3)
    editor.select(start, start + 12)
    editor.focus_force()


def diffview(root: tk.Tk, mode: str, _folder: Path) -> None:
    from tkraft.diffview import DiffViewer

    new = ORDERS_PY.replace('count: int = 1', 'count: int = 1\n    note: str = ""').replace("if discount > 1:", "if not 0 <= discount <= 1:")
    new = new.replace('print(f"{len(orders)} orders")', 'print(f"{len(orders)} orders, {sum(o.total() for o in orders) / 100:.2f} in all")')
    body = window(root, mode, "orders.py", 960, 520)
    DiffViewer(body, ORDERS_PY, new, mode="side", context=2).pack(fill="both", expand=True)


def listview(root: tk.Tk, mode: str, _folder: Path) -> None:
    from tkinter import ttk

    from tkraft.listview import ListView

    body = window(root, mode, "Project files", 940, 400)
    files = [
        ("drawings", "folder", "", "2 Dec"), ("photos", "folder", "", "18 Dec"), ("budget.csv", "database", "14 KB", "21 Dec"),
        ("contract.pdf", "file", "230 KB", "4 Nov"), ("floor plan.png", "image", "1.8 MB", "12 Dec"), ("minutes.md", "edit", "6 KB", "22 Dec"),
        ("permit.pdf", "file", "410 KB", "9 Dec"), ("tasks.json", "code", "3 KB", "23 Dec"),
    ]
    items = [{"text": name, "icon": icon, "values": {"size": size, "date": date}} for name, icon, size, date in files]
    body.columnconfigure(0, weight=2, uniform="views")
    body.columnconfigure(1, weight=3, uniform="views")
    body.rowconfigure(1, weight=1)
    columns = [{"key": "size", "heading": "Size", "width": 100, "anchor": "e"}, {"key": "date", "heading": "Changed", "width": 100}]
    for column, (title, view) in enumerate((("view=\"large\"", "large"), ("view=\"details\"", "details"))):
        ttk.Label(body, text=title).grid(row=0, column=column, sticky="w", pady=(0, 6 * SCALE))
        shown = ListView(body, items, columns=columns, view=view, name_width=180)
        shown.grid(row=1, column=column, sticky="nsew", padx=(0, 0) if column else (0, 14 * SCALE))
        shown.value = 4


def treetable(root: tk.Tk, mode: str, _folder: Path) -> None:
    from tkraft.treetable import TreeTable

    body = window(root, mode, "Budget", 760, 430)
    columns = [
        {"key": "item", "heading": "Item", "width": 260, "editable": True},
        {"key": "cost", "heading": "Cost", "kind": "number", "width": 110, "format": ",.0f", "editable": True},
        {"key": "who", "heading": "Who", "kind": "choice", "choices": ["Alice", "Bob", "Carol"], "width": 130, "editable": True},
        {"key": "paid", "heading": "Paid", "kind": "check", "width": 80, "editable": True},
    ]
    table = TreeTable(body, columns)
    table.pack(fill="both", expand=True)
    for name, rows in (("Kitchen", [("Cabinets", 4200, "Alice", True), ("Worktop", 1350, "Bob", False), ("Oven", 890, "Carol", True)]),
                       ("Bathroom", [("Tiles", 760, "Bob", True), ("Shower", 1180, "Alice", False)]),
                       ("Garden", [("Fence", 940, "Carol", False), ("Lawn", 310, "Carol", False)])):
        group = table.add(values={"item": name, "cost": sum(row[1] for row in rows)}, icon="folder", open=name != "Garden")
        for item, cost, who, paid in rows:
            table.add(group, {"item": item, "cost": cost, "who": who, "paid": paid})
    table.select(table.child_ids(table.child_ids()[0])[1])


def daterange(root: tk.Tk, mode: str, _folder: Path) -> None:
    from tkinter import ttk

    from tkraft.daterange import DateRangeField

    body = window(root, mode, "Time off", 580, 420)
    ttk.Label(body, text="Days away").pack(anchor="w", pady=(0, 6 * SCALE))
    monday = datetime.date.today().replace(day=7)
    field = DateRangeField(body, (monday, monday + datetime.timedelta(days=11)), quick=("today", "this_month"))
    field.pack(anchor="w")
    settle(root, 0.5)
    field.open_popup()


def mdi(root: tk.Tk, mode: str, _folder: Path) -> None:
    from tkraft.mdi import MdiArea

    body = window(root, mode, "Documents", 900, 520)
    area = MdiArea(body)
    area.pack(fill="both", expand=True)
    written = {
        "orders.py": "\n".join(ORDERS_PY.splitlines()[:17]),
        "Minutes": "Monday meeting\n\nThe roof is ordered for the first week of January.\nAlice asks the electrician for a date.\n",
        "Shopping list": "tiles for the bathroom\nwood screws\nwhite paint, two tins\n",
    }
    places = {"orders.py": ((20, 20), (520, 360)), "Minutes": ((330, 130), (470, 260)), "Shopping list": ((560, 24), (290, 200))}
    children = {}
    for title, content in written.items():
        def build(frame: tk.Frame, content: str = content) -> None:
            text = tk.Text(frame, wrap="none", borderwidth=0, highlightthickness=0, padx=8 * SCALE, pady=6 * SCALE)
            text.insert("1.0", content)
            text.pack(fill="both", expand=True)

        (x, y), (width, height) = places[title]
        children[title] = area.add(title, build, icon="file", position=(x * SCALE, y * SCALE), size=(width * SCALE, height * SCALE))
    area.activate(children["Minutes"])


def coolbar(root: tk.Tk, mode: str, _folder: Path) -> None:
    from tkraft import navigation, search
    from tkraft import window as windows
    from tkraft.rebar import CoolBar

    body = window(root, mode, "Editor", 760, 138)
    bar = CoolBar(body)
    bar.pack(fill="x")
    menus = bar.add("menu", windows.MenuBar, title="Menu").content
    for title in ("&File", "&Edit", "&View", "&Help"):
        menus.add_menu(title, [("New", lambda: None)])
    tools = bar.add("tools", navigation.Toolbar, title="Standard", new_row=True, ideal_width=470).content
    for icon, label in (("save", "Save"), ("copy", "Copy"), ("undo", "Undo"), ("redo", "Redo"), ("print", "Print")):
        tools.add_button(icon, label, lambda: None)
    bar.add("find", lambda parent: search.SearchBox(parent, placeholder="Search"), title="Search", min_width=120, ideal_width=240)


def dialog(root: tk.Tk, name: str, mode: str, folder: Path) -> None:
    """Open one of the dialogs and save its picture while ``execute`` waits."""
    from tkraft import sysdialogs, theme

    theme.attach(root, {"mode": mode})
    root.geometry("200x100+0+0")
    project = folder / "House"
    (project / "drawings").mkdir(parents=True)
    (project / "photos").mkdir()
    for file in ("budget.txt", "minutes.txt", "phone numbers.txt", "to do.txt"):
        (project / file).write_text(file, encoding="utf-8")

    def picture() -> None:
        shown = next(child for child in root.winfo_children() if isinstance(child, tk.Toplevel))
        root.lower()  # without a window manager the small main window would cover a corner of the dialog
        shown.lift()
        settle(root, 1.5)
        save(shown, f"{name}-{mode}")
        shown.destroy()

    root.after(800, picture)
    if name == "savedialog":
        sysdialogs.SaveDialog(root, filetypes=(("Text", "*.txt"), ("All files", "*.*")), initialdir=project, initialfile="shopping list").execute()
    elif name == "aboutdialog":
        sysdialogs.AboutDialog(root, "Ledger", "2.1", description="Draws invoices and keeps track of who has paid.", copyright="The Ledger authors",
                               credits=["Alice Moreau", "Bob Keller"], licence="MIT License", icon="file").execute()
    else:
        sysdialogs.PageSetupDialog(root, sysdialogs.PageSetup("A4")).execute()


def take(name: str, mode: str) -> None:
    """In a process and on a display of its own: open one window and save its picture."""
    sys.path.insert(0, str(ROOT / "src"))
    failed: list[str] = []
    tk.Tk.report_callback_exception = lambda _root, _kind, error, _trace: failed.append(repr(error))  # type: ignore[assignment,method-assign,misc]
    root = tk.Tk()
    root.shown = root  # type: ignore[attr-defined]
    openers: dict[str, Callable[[], None]] = {"orders": lambda: orders(root, mode), "preview": lambda: preview(root, mode)}
    with tempfile.TemporaryDirectory() as folder:
        if name in DIALOGS:
            dialog(root, name, mode, Path(folder))
        else:
            if name == "workbench":
                workbench(root, mode, Path(folder))
            elif name in SCENES:
                globals()[name](root, mode, Path(folder))
            elif name in STYLES:
                styled(root, name.removeprefix("style-"), mode)
            else:
                openers.get(name, lambda: gallery(root, name, mode))()
            settle(root, 3)  # a chart draws its smooth edges once its size has stopped changing
            save(root.shown, f"{name}-{mode}" if mode else name)  # type: ignore[attr-defined]
        root.destroy()
    if failed:
        sys.exit(f"{name} {mode}: {failed}")


def modes(name: str) -> tuple[str, ...]:
    """The appearances to take; "" is the one picture of a style that has no light and dark."""
    if name in ("style-win95", "style-beos"):
        return ("",)
    return ("light", "dark", "plain") if name == "orders" else ("light", "dark")


def main() -> int:
    if sys.argv[1:2] == ["--take"]:
        take(*sys.argv[2:4])
        return 0
    SHOTS.mkdir(parents=True, exist_ok=True)
    names = (*OTHERS, *PAGES, *SCENES, *DIALOGS, *STYLES)
    wanted = sys.argv[1:] or list(names)
    unknown = set(wanted) - set(names)
    if unknown:
        sys.exit(f"no such picture: {', '.join(sorted(unknown))}")
    shots = [(name, mode) for name in wanted for mode in modes(name)]

    def one(shot: tuple[str, str]) -> int:
        scale = {} if shot[1] == "plain" else {"TKRAFT_SCALE": str(SCALE)}
        command = ["xvfb-run", "-a", "-s", "-screen 0 2560x1680x24", sys.executable, __file__, "--take", *shot]
        return subprocess.run(command, env={**os.environ, **scale}, timeout=120).returncode

    with ThreadPoolExecutor(JOBS) as pool:
        codes = list(pool.map(one, shots))
    print(f"{codes.count(0)} of {len(shots)} pictures in {SHOTS}")
    return int(any(codes))


if __name__ == "__main__":
    sys.exit(main())
