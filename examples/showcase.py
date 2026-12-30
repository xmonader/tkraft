"""The TKraft gallery: every component on one page per topic, in the light or the dark theme.

    python examples/showcase.py              # follows the system's appearance
    python examples/showcase.py dark buttons # an appearance and the page to open
"""

from __future__ import annotations

import datetime
import math
import random
import shutil
import sqlite3
import struct
import sys
import tempfile
import tkinter as tk
import zlib
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from tkinter import ttk
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tkraft import (  # noqa: E402
    agenda,
    barcode,
    busyoverlay,
    buttons,
    calcfield,
    cards,
    carousel,
    chart,
    chat,
    choosers,
    codeinput,
    codeview,
    columnbrowser,
    dbfields,
    dialogs,
    docking,
    duallist,
    duration,
    emojipicker,
    feedback,
    fields,
    filedrop,
    filterbuilder,
    fontcombo,
    grid,
    gridcombo,
    growingtext,
    imageview,
    indicators,
    kanban,
    lineargauge,
    look,
    markdown,
    navigation,
    notifications,
    orgchart,
    pages,
    panes,
    phonefield,
    pickers,
    pivot,
    popover,
    press,
    printing,
    progressbutton,
    propgrid,
    repeater,
    rich_format,
    richtext,
    runtime,
    sankey,
    scroll,
    search,
    selectionbar,
    shortcutsheet,
    signaturepad,
    slider,
    sliders,
    sunburst,
    svgview,
    theme,
    tiles,
    toast,
    toggles,
    tree,
    treecombo,
    window,
    workbook,
    yearheatmap,
)
from tkraft.model import TableModel  # noqa: E402
from tkraft.print_layout import Document  # noqa: E402

CITIES = ("Paris", "Berlin", "Lisbon", "Cairo", "Oslo", "Madrid", "Vienna")
NAMES = ("Alice Moreau", "Bob Keller", "Carol Duarte", "Dina Hassan", "Erik Lund", "Fatima Rahal", "George Ellis", "Hana Sato", "Ivan Petrov", "Julia Weiss")
STATES = ("Active", "Invited", "Paused")
STYLE_NAMES = {"modern": "Modern", "win95": "Win 95", "beos": "BeOS"}


CUSTOMER_COLUMNS = ({"key": "name", "heading": "Name"}, {"key": "city", "heading": "City"}, {"key": "orders", "heading": "Orders", "type": "int"},
                    {"key": "revenue", "heading": "Revenue", "type": "float", "format": ",.2f"}, {"key": "status", "heading": "Status"})


def people(count: int) -> list[dict[str, Any]]:
    return [{"name": NAMES[i % len(NAMES)], "city": CITIES[i * 3 % len(CITIES)], "orders": (i * 37) % 210 + 3,
             "revenue": round(((i * 7919) % 90000) / 10 + 120, 2), "status": STATES[(i * 5) % 7 % 3]} for i in range(count)]


def landscape(root: tk.Misc, sky: tuple[int, int, int], hills: tuple[int, int, int], phase: float, width: int = 640, height: int = 400) -> tk.PhotoImage:
    """A picture to show: three ranges of hills under a sky."""
    ridges = [[height * (0.45 + 0.17 * layer) + math.sin(x / (70 - 14 * layer) + phase * (layer + 1)) * 26 + math.sin(x / 23 + phase) * 7 for x in range(width)] for layer in range(3)]
    tones = [bytes(round(part * (1.25 - 0.3 * layer)) for part in hills) for layer in range(3)]
    rows = bytearray()
    for y in range(height):
        light = bytes(min(255, round(part + (255 - part) * 0.8 * y / height)) for part in sky)
        rows.append(0)
        for x in range(width):
            rows += next((tones[layer] for layer in (2, 1, 0) if y > ridges[layer][x]), light)
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    parts = [struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body)) for kind, body in ((b"IHDR", head), (b"IDAT", zlib.compress(bytes(rows))), (b"IEND", b""))]
    return tk.PhotoImage(master=root, data=b"\x89PNG\r\n\x1a\n" + b"".join(parts), format="png")


SCENES = (((92, 160, 235), (70, 128, 96), 0.4), ((250, 170, 120), (120, 74, 104), 2.1), ((120, 130, 220), (52, 74, 120), 4.0))
LETTER = """# Release plan

The **modern look** ships in _March_. Read the [design rules](https://docs.python.org/3/library/tkinter.html) first.

## Steps

1. Freeze the branch
2. Test on every system
   - Windows 11
   - macOS

- [x] Icons drawn
- [ ] Screenshots taken again

> A release is a promise.
"""


def week_of_events() -> list[agenda.Event]:
    monday = datetime.date.today() - datetime.timedelta(days=datetime.date.today().weekday())

    def at(day: int, hour: float) -> datetime.datetime:
        return datetime.datetime.combine(monday, datetime.time()) + datetime.timedelta(days=day, hours=hour)

    timed = ((0, 9, 9.5, "Stand-up", "success", ""), (0, 11, 12.5, "Design review", "#7c3aed", "Room 4"), (1, 9, 9.5, "Stand-up", "success", ""), (1, 10, 12, "Workshop", "accent", "Second floor"),
             (1, 11, 13, "Interview", "#db2777", ""), (2, 9, 9.5, "Stand-up", "success", ""), (2, 14, 15.5, "Planning", "accent", "Room 1"), (3, 10, 11, "Call with Lisbon", "warning", ""), (3, 13, 16, "Focus time", "#0f766e", ""), (4, 12, 13, "Team lunch", "warning", "Canteen"))
    events = [agenda.Event(number, title, at(day, start), at(day, end), colour=colour, location=place) for number, (day, start, end, title, colour, place) in enumerate(timed)]
    return [*events, agenda.Event("fair", "Trade fair Berlin", monday, monday + datetime.timedelta(days=2), all_day=True, colour="#0f766e"), agenda.Event("free", "Holiday", monday + datetime.timedelta(days=4), monday + datetime.timedelta(days=4), all_day=True, colour="danger")]


FLOWS = (("Shop", "Paid", 520), ("Web", "Paid", 760), ("Web", "Returned", 90), ("Phone", "Paid", 140), ("Paid", "Shipped", 1180), ("Paid", "Waiting", 240))
SPENDING = ({"name": "People", "children": [{"name": "Salaries", "value": 620}, {"name": "Training", "value": 45}]},
            {"name": "Office", "children": [{"name": "Rent", "value": 180}, {"name": "Power", "value": 38}, {"name": "Cleaning", "value": 22}]}, {"name": "Travel", "value": 74})
COMPANY = {"title": "Alice Moreau", "subtitle": "Director", "children": [
    {"title": "Bob Keller", "subtitle": "Engineering", "children": [{"title": "Dina Hassan", "subtitle": "Backend"}, {"title": "Erik Lund", "subtitle": "Interface"}]},
    {"title": "Carol Duarte", "subtitle": "Sales", "children": [{"title": "Hana Sato", "subtitle": "Partners"}]}]}
CATEGORIES = ({"id": "kitchen", "text": "Kitchen", "open": True}, {"id": "pans", "parent": "kitchen", "text": "Pans"}, {"id": "knives", "parent": "kitchen", "text": "Knives"},
              {"id": "garden", "text": "Garden"}, {"id": "tools", "parent": "garden", "text": "Tools"}, {"id": "seeds", "parent": "garden", "text": "Seeds"})
AIRPORTS = ({"code": "CAI", "name": "Cairo International", "city": "Cairo"}, {"code": "LIS", "name": "Humberto Delgado", "city": "Lisbon"},
            {"code": "OSL", "name": "Gardermoen", "city": "Oslo"}, {"code": "VIE", "name": "Schwechat", "city": "Vienna"})
BADGE = """<svg viewBox="0 0 120 120"><circle cx="60" cy="60" r="54" fill="#2563eb"/><path d="M34 62 L54 82 L88 42" fill="none" stroke="#fff" stroke-width="12"
stroke-linecap="round" stroke-linejoin="round"/></svg>"""


def shop_database(folder: Path) -> str:
    """A small shop in a SQLite file, for the page of database controls. Returns the name of the file."""
    with closing(sqlite3.connect(folder / "shop.db")) as connection, connection:
        connection.executescript("""
            create table customers (id integer primary key, name text not null, city text, since date, active boolean not null default 1);
            create table orders (id integer primary key, customer_id integer not null references customers(id) on delete restrict, item text not null, amount real, placed date);""")
        connection.executemany("insert into customers values (?, ?, ?, ?, ?)",
                               [(n, name, CITIES[n % len(CITIES)], f"{2018 + n % 7}-0{n % 9 + 1}-1{n % 9}", n % 4 != 0) for n, name in enumerate(NAMES, 1)])
        connection.executemany("insert into orders (customer_id, item, amount, placed) values (?, ?, ?, ?)",
                               [(n % len(NAMES) + 1, ("Lamp", "Chair", "Desk", "Shelf")[n % 4], 40 + n * 37 % 400, f"2026-0{n % 9 + 1}-2{n % 9}") for n in range(40)])
    return "shop.db"


class Gallery:
    """The window: a sidebar, a bar with the page's title, and the page."""

    def __init__(self, root: tk.Tk, mode: str = "system", first: str = "overview", style: str = "modern") -> None:
        self.root = root
        root.title("TKraft gallery")
        self.theme = theme.attach(root, {"mode": mode, "style": style})
        root.geometry(self.theme.size(1240, 820))
        root.minsize(self.theme.px(820), self.theme.px(560))
        self.px = self.theme.px
        self.toast = toast.Toast(root)
        self.pages: dict[str, tuple[str, str, str, str, Callable[[ttk.Frame], None]]] = {
            "overview": ("Overview", "home", "Start", "A dashboard made of cards, charts and lists", self.overview),
            "buttons": ("Buttons", "bolt", "Inputs", "Actions, from the main one to a quiet icon", self.buttons),
            "fields": ("Text fields", "edit", "Inputs", "Typing, searching, tagging and choosing files", self.fields),
            "selection": ("Selection", "check", "Inputs", "Switches, check boxes, sliders and ratings", self.selection),
            "pickers": ("Pickers", "calendar", "Inputs", "Dates, times, colours and long lists", self.pickers),
            "entry": ("Special fields", "star", "Inputs", "Trees and tables in a drop-down, codes, phone numbers, sums and signatures", self.entry),
            "grid": ("Data grid", "database", "Data", "Sort by a heading, filter below it, double-click to edit", self.grid),
            "records": ("Database", "database", "Data", "A SQLite file: customers, and the orders of the chosen one", self.records),
            "analysis": ("Analysis", "chart", "Data", "A pivot table, a workbook, and flows and shares as pictures", self.analysis),
            "lists": ("Trees and lists", "folder", "Data", "Hierarchies, tiles and moving items between lists", self.lists),
            "charts": ("Charts", "chart", "Data", "Seventeen kinds, with zoom, a second axis and pictures as SVG", self.charts),
            "calendar": ("Calendar", "calendar", "Data", "Drag to make, move or stretch an event", self.calendar),
            "planning": ("Boards", "user", "Data", "Cards on a board, an organisation, and lists whose rows are widgets", self.planning),
            "pictures": ("Pictures", "image", "Data", "Zoom, turn and slide through pictures", self.pictures),
            "feedback": ("Feedback", "bell", "Status", "Messages, progress and placeholders", self.feedback),
            "messages": ("Messages", "bell", "Status", "A chat and a history of notifications", self.messages),
            "indicators": ("Indicators", "clock", "Status", "Gauges, lights, badges and people", self.indicators),
            "navigation": ("Navigation", "menu", "Structure", "Steps, tabs, pages of results, drawers and panels", self.navigation),
            "docking": ("Docking", "pin", "Structure", "Drag a panel by its title to another side, or out of the window", self.docking),
            "windows": ("Windows", "home", "Structure", "Menus, status bars, pop-ups, dialogs and printing", self.windows),
            "editors": ("Code", "terminal", "Editors", "Suggestions, folding and marked problems", self.editors),
            "writing": ("Rich text", "edit", "Editors", "Formatted text with Markdown and HTML behind it", self.writing),
        }
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)
        self.sidebar = navigation.Sidebar(root, self._entries(), title="TKraft", width=220)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.on_select = self.show
        main = ttk.Frame(root)
        main.grid(row=0, column=1, sticky="nsew")
        self._bar(main)
        self.stack = ttk.Frame(main)
        self.stack.pack(fill="both", expand=True)
        self.palette = navigation.CommandPalette(root, self._commands())
        self.built: dict[str, scroll.ScrollFrame] = {}
        self.current = ""
        self.show(first)

    # -- the frame around the pages ----------------------------------------------------------------------

    def _entries(self) -> list[Any]:
        entries: list[Any] = []
        group = ""
        for key, (title, icon, section, _text, _build) in self.pages.items():
            if section != group:
                group = section
                entries.append(section)
            entries.append(navigation.NavItem(key, title, icon))
        return entries

    def _commands(self) -> list[navigation.Command]:
        go = [navigation.Command(title, lambda k=key: self.show(k), icon=icon, group="Go to") for key, (title, icon, _s, _t, _b) in self.pages.items()]
        return [*go, navigation.Command("Switch between light and dark", self.toggle_theme, icon="eye", shortcut="Ctrl+T", group="Appearance"),
                navigation.Command("Switch high contrast on or off", self.toggle_contrast, icon="eye", group="Appearance")]

    def _bar(self, main: ttk.Frame) -> None:
        bar = ttk.Frame(main, padding=(self.px(28), self.px(20), self.px(28), self.px(12)))
        bar.pack(fill="x")
        words = ttk.Frame(bar)
        words.pack(side="left", fill="x", expand=True)
        self.title = ttk.Label(words, font=look.font(self.root, factor=1.7, weight="bold"))
        self.title.pack(anchor="w")
        self.subtitle = ttk.Label(words)
        self.subtitle.pack(anchor="w", pady=(self.px(2), 0))
        look.follow(self.subtitle, self._mute)
        self._mute()
        self.dark = buttons.Switch(bar, checked=self.theme.appearance == "dark", text="Dark")
        self.dark.pack(side="right", padx=(self.px(12), 0))
        self.dark.on_change = lambda on: self.theme.set_mode("dark" if on else "light")
        self.style = buttons.ButtonGroup(bar, list(STYLE_NAMES.values()), value=STYLE_NAMES[self.theme.style])
        self.style.pack(side="right", padx=(0, self.px(12)))
        self.style.on_change = self.choose_style
        press.Button(bar, "Search", lambda: self.palette.open(), icon="search").pack(side="right", padx=(0, self.px(12)))
        self.root.bind("<Control-t>", lambda _event: self.toggle_theme())

    def _mute(self) -> None:
        self.subtitle.configure(foreground=look.colours(self.root)["text_muted"])

    def toggle_theme(self) -> None:
        self.dark.value = not self.dark.value

    def toggle_contrast(self) -> None:
        self.theme.set_contrast("normal" if self.theme.contrast == "high" else "high")

    def choose_style(self, name: str) -> None:
        """Windows 95 and BeOS have one appearance, so the switch for dark rests while one of them is shown."""
        style = next((key for key, text in STYLE_NAMES.items() if text == name), "")
        if style:
            self.theme.set_style(style)
            self.dark.configure(state="normal" if style == "modern" else "disabled")

    def show(self, key: str) -> None:
        if key not in self.pages or key == self.current:
            return
        title, _icon, _section, text, build = self.pages[key]
        if key not in self.built:
            frame = self.built[key] = scroll.ScrollFrame(self.stack, fit_width=True)
            holder = ttk.Frame(frame.body, padding=(self.px(20), 0, self.px(20), self.px(24)))
            holder.pack(fill="both", expand=True)
            build(holder)
        if self.current:
            self.built[self.current].pack_forget()
        self.current = key
        self.built[key].pack(fill="both", expand=True)
        self.title.configure(text=title)
        self.subtitle.configure(text=text)
        self.sidebar.value = key

    # -- helpers for the pages ---------------------------------------------------------------------------

    def card(self, page: tk.Misc, title: str, text: str = "", row: int | None = None, column: int = 0, span: int = 1) -> tk.Misc:
        card = cards.Card(page, title=title, subtitle=text)
        if row is None:
            card.pack(fill="x", pady=(0, self.px(4)))
        else:
            card.grid(row=row, column=column, columnspan=span, sticky="nsew")
            page.columnconfigure(tuple(range(column, column + span)), weight=1, uniform="cards")
        return card.body

    def fixed(self, body: tk.Misc, height: int) -> tk.Misc:
        """A place of a set height for a control that takes the room it gets."""
        holder = ttk.Frame(body, style="Surface.TFrame", height=self.px(height))
        holder.pack_propagate(False)
        holder.pack(fill="both", expand=True)
        return holder

    def row(self, body: tk.Misc, *makers: Callable[[tk.Misc], tk.Misc], label: str = "", gap: int = 10) -> None:
        line = ttk.Frame(body, style="Surface.TFrame")
        line.pack(fill="x", pady=self.px(6), anchor="w")
        if label:
            ttk.Label(line, text=label, style="Muted.TLabel", width=14).pack(side="left")
        for make in makers:
            make(line).pack(side="left", padx=(0, self.px(gap)))

    def notify(self, text: str, kind: str = "success") -> None:
        self.toast.show(text, kind=kind)

    def upload_button(self, parent: tk.Misc) -> tk.Misc:
        """A button that fills in about three seconds."""
        button = progressbutton.ProgressButton(parent, "Upload", kind="accent", icon="upload", working_text="Uploading {percent}%", done_text="Uploaded")

        def step() -> None:
            if button.phase == "working":
                button.progress = min(1.0, button.progress + 0.04)
                if button.progress >= 1.0:
                    button.done()
                else:
                    look.later(button, step, 120)

        def start() -> None:
            button.start()
            look.later(button, step, 120)

        button.command = start
        button.cancel = button.reset
        return button

    def load(self, area: tk.Widget) -> None:
        cover = busyoverlay.BusyOverlay(area, message="Loading people")
        cover.show()
        look.later(cover, cover.destroy, 3000)

    # -- pages -------------------------------------------------------------------------------------------

    def overview(self, page: ttk.Frame) -> None:
        for column in range(4):
            page.columnconfigure(column, weight=1, uniform="stats")
        figures = [("Revenue", "$48,290", 12.4, (12, 14, 13, 17, 16, 19, 22, 24), "chart"), ("Orders", "1,284", 4.1, (30, 28, 33, 31, 36, 35, 38, 40), "file"),
                   ("Refunds", "23", -8.2, (9, 8, 9, 7, 6, 7, 5, 4), "refresh"), ("Visitors", "18.2k", 2.7, (50, 54, 49, 58, 61, 60, 66, 70), "user")]
        for column, (label, value, delta, trend, icon) in enumerate(figures):
            cards.StatCard(page, label, value, delta=delta, trend=trend, icon=icon, lower_is_better=label == "Refunds").grid(row=0, column=column, sticky="nsew")
        plot = chart.Chart(self.card(page, "Revenue", "This year against the last one, thousands of dollars", 1, 0, 2), height=self.px(280))
        plot.pack(fill="both", expand=True)
        months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
        rows = [{"month": m, "2026": round(30 + 2.2 * i + 6 * math.sin(i / 1.6), 1), "2025": round(24 + 1.5 * i + 5 * math.sin(i / 2 + 1), 1)} for i, m in enumerate(months)]
        plot.bind_model(TableModel(columns=[{"key": "month"}, {"key": "2026", "type": "float"}, {"key": "2025", "type": "float"}], rows=rows), x="month", y=["2026", "2025"])
        cards.Timeline(self.card(page, "Activity", "", 1, 2, 2), [
            {"title": "Order 1284 paid", "time": "2 min ago", "text": "Alice Moreau, $129.00", "status": "success"},
            {"title": "New customer", "time": "18 min ago", "text": "Erik Lund from Oslo", "status": "accent"},
            {"title": "Refund asked for", "time": "1 h ago", "text": "Order 1261, wrong size", "status": "warning"},
            {"title": "Card refused", "time": "3 h ago", "text": "Order 1259", "status": "danger"},
        ]).pack(fill="both", expand=True)
        table = grid.DataGrid(self.card(page, "Best customers", "", 2, 0, 4), columns=CUSTOMER_COLUMNS, rows=people(6), sortable=True)
        table.pack_propagate(False)
        table.configure(height=self.px(240))
        table.pack(fill="both", expand=True)

    def buttons(self, page: ttk.Frame) -> None:
        body = self.card(page, "Kinds", "One accent button for the main action; the others step back")
        kinds = ("accent", "default", "soft", "ghost", "danger")
        self.row(body, *[lambda p, k=k: press.Button(p, k.capitalize(), lambda: self.notify(f"{k.capitalize()} pressed"), kind=k) for k in kinds], label="Normal")
        self.row(body, *[lambda p, k=k: press.Button(p, k.capitalize(), kind=k, icon="plus") for k in kinds], label="With an icon")
        self.row(body, *[lambda p, k=k: press.Button(p, k.capitalize(), kind=k, state="disabled") for k in kinds], label="Disabled")
        self.row(body, *[lambda p, k=k: press.Button(p, "Saving", kind=k, loading=True) for k in kinds[:3]], label="Loading")
        self.row(body, *[lambda p, s=size, t=text: press.Button(p, t, kind="accent", size=s) for size, text in (("sm", "Small"), ("md", "Medium"), ("lg", "Large"))], label="Sizes")
        body = self.card(page, "Icon buttons and groups")
        self.row(body, *[lambda p, i=icon, t=tip: press.IconButton(p, i, tooltip=t) for icon, tip in (("edit", "Edit"), ("copy", "Copy"), ("trash", "Delete"))],
                 lambda p: press.IconButton(p, "star", tooltip="Favourite", kind="soft", toggle=True), lambda p: press.IconButton(p, "plus", tooltip="New", kind="accent", round=True), label="Icons")
        self.row(body, lambda p: buttons.ButtonGroup(p, ["Day", "Week", "Month"], value="Week"), lambda p: buttons.ButtonGroup(p, ["Bold", "Italic", "Underline"], mode="multi", value=["Bold"]), label="Groups")
        self.row(body, lambda p: buttons.SplitButton(p, "Save", ["Save as...", "Save a copy", "-", "Export"]), lambda p: buttons.LinkLabel(p, "Read the documentation"), label="More")
        body = self.card(page, "A button that shows its progress", "Click to start it, click again to stop it")
        self.row(body, self.upload_button)

    def fields(self, page: ttk.Frame) -> None:
        body = self.card(page, "Fields", "", 0, 0)
        for make in (lambda p: fields.LabeledEntry(p, placeholder="Full name", clear_button=True), lambda p: fields.NumberEntry(p, placeholder="Amount", justify="left"), lambda p: search.SearchBox(p, placeholder="Search products"),
                     lambda p: search.TagInput(p, ["python", "tkinter"], suggestions=["sqlite", "design"]), lambda p: fields.ShortcutEntry(p)):
            make(body).pack(fill="x", pady=self.px(6))
        body = self.card(page, "Standard ttk widgets", "They follow the same look without any change", 0, 1)
        entry = ttk.Entry(body)
        entry.insert(0, "ttk.Entry")
        box = ttk.Combobox(body, values=CITIES)
        box.set("Paris")
        number = ttk.Spinbox(body, from_=0, to=100)
        number.set(42)
        off = ttk.Entry(body)
        off.insert(0, "Disabled")
        off.state(["disabled"])
        for widget in (entry, box, number, off):
            widget.pack(fill="x", pady=self.px(6))
        filedrop.FileDrop(self.card(page, "Files", "", 1, 0, 2), text="Click to choose files, or paste copied paths", multiple=True).pack(fill="x")
        body = self.card(page, "Numbers that work things out", "Type 12*3 or 2 cm and press Enter", 2, 0)
        for text, make in (("Arithmetic", lambda p: fields.NumberEntry(p, value=40, arithmetic=True, justify="left")),
                           ("Hexadecimal", lambda p: fields.NumberEntry(p, "integer", 255, base=16, justify="left")),
                           ("Millimetres", lambda p: fields.NumberEntry(p, value=20, units={"mm": 1, "cm": 10, "m": 1000}, unit="mm", justify="left")),
                           ("Length of time", lambda p: duration.DurationField(p, value=datetime.timedelta(minutes=90)))):
            ttk.Label(body, text=text, style="Muted.TLabel").pack(anchor="w", pady=(self.px(8), self.px(4)))
            make(body).pack(fill="x")
        body = self.card(page, "Messages and searches", "Enter sends, Shift+Enter starts a new line", 2, 1)
        message = growingtext.GrowingText(body, placeholder="Write a message", submit_on_enter=True)
        message.pack(fill="x", pady=self.px(6))
        message.on_submit = lambda text: (self.notify(f"Sent: {text}"), message.clear())
        search.SearchBox(body, placeholder="Press Down for recent searches", max_recent=5, recent=["Lisbon", "Late orders"]).pack(fill="x", pady=self.px(6))

    def selection(self, page: ttk.Frame) -> None:
        body = self.card(page, "Switches and check boxes", "", 0, 0)
        for text, on, state in (("Wi-Fi", True, "normal"), ("Bluetooth", False, "normal"), ("Managed by your company", True, "disabled")):
            buttons.Switch(body, on, text, state=state).pack(anchor="w", pady=self.px(4))
        toggles.Checkbox(body, "Send me the newsletter", True, description="Once a month, no more").pack(anchor="w", pady=self.px(4))
        toggles.Checkbox(body, "Some of the files", None, tristate=True).pack(anchor="w", pady=self.px(4))
        body = self.card(page, "One of several", "", 0, 1)
        self.plan = tk.StringVar(self.root, "team")
        for key, name, text in (("free", "Free", "One project"), ("team", "Team", "Ten people and shared projects"), ("firm", "Company", "Single sign-on and an audit log")):
            toggles.Radio(body, name, key, self.plan, description=text).pack(anchor="w", pady=self.px(4))
        body = self.card(page, "Sliders", "", 1, 0)
        for make in (lambda p: slider.Slider(p, value=40, show_value=True), lambda p: slider.Slider(p, value=60, step=20, ticks=6), lambda p: sliders.RangeSlider(p, low=20, high=70), lambda p: slider.Slider(p, value=30, state="disabled")):
            make(body).pack(fill="x", pady=self.px(4))
        body = self.card(page, "Numbers and ratings", "", 1, 1)
        self.row(body, lambda p: slider.NumberStepper(p, 0, 20, 3), lambda p: sliders.Rating(p, value=3.5, allow_half=True))
        self.row(body, lambda p: sliders.Dial(p, value=42, width=self.px(110), height=self.px(110)), lambda p: sliders.Dial(p, value=70, state="disabled", width=self.px(110), height=self.px(110)))

    def pickers(self, page: ttk.Frame) -> None:
        month = pickers.MonthCalendar(self.card(page, "Calendar", "Dots mark days that have something on", 0, 0))
        month.pack(anchor="w")
        first = datetime.date.today().replace(day=1)
        for day, colour, text in ((4, "accent", "Team meeting"), (11, "danger", "Invoices are due"), (11, "success", "Release"), (19, "warning", "Holiday")):
            month.add_marker(first + datetime.timedelta(days=day), colour, text)
        body = self.card(page, "Fields that open a panel", "", 0, 1)
        for text, make in (("Date", lambda p: pickers.DateField(p)), ("Time", lambda p: pickers.TimeField(p)), ("Colour", lambda p: pickers.ColorField(p, value="#2563eb")),
                           ("City", lambda p: pickers.AutoCombobox(p, items=list(CITIES)))):
            ttk.Label(body, text=text, style="Muted.TLabel").pack(anchor="w", pady=(self.px(8), self.px(4)))
            make(body).pack(fill="x")

    def grid(self, page: ttk.Frame) -> None:
        body = self.card(page, "Customers", "240 rows")
        table = grid.DataGrid(body, columns=CUSTOMER_COLUMNS, rows=people(240), sortable=True, filter_row=True, editable=True, frozen=1)
        table.pack_propagate(False)
        table.configure(height=self.px(430))
        table.pack(fill="both", expand=True)
        navigation.Pagination(body, total=240, page_size=20).pack(fill="x", pady=(self.px(12), 0))
        body = self.card(page, "Groups with subtotals", "Right-click a heading to group by it, hide it or freeze it")
        groups = grid.DataGrid(body, columns=CUSTOMER_COLUMNS, rows=people(60), footer=[{"key": "orders", "function": "sum"}, {"key": "revenue", "function": "sum"}])
        groups.pack_propagate(False)
        groups.configure(height=self.px(420))
        groups.pack(fill="both", expand=True)
        groups.group_by(["status"])
        body = self.card(page, "Conditions and selected rows", "Shift+click a second heading to sort by it too. Select rows to see what can be done with them")
        builder = filterbuilder.FilterBuilder(body, [filterbuilder.Field("city", "City", "choice", choices=CITIES), filterbuilder.Field("orders", "Orders", "number", decimals=0),
                                                     filterbuilder.Field("status", "Status", "choice", choices=STATES), filterbuilder.Field("name", "Name")])
        builder.pack(fill="x", pady=(0, self.px(8)))
        bar = selectionbar.SelectionBar(body)
        bar.pack(fill="x")
        found = grid.DataGrid(body, columns=CUSTOMER_COLUMNS, rows=people(120), sortable=True, selectmode="extended")
        found.pack_propagate(False)
        found.configure(height=self.px(340))
        found.pack(fill="both", expand=True)
        found.sort_columns = [("city", False), ("revenue", True)]
        builder.on_change = lambda _value: found.set_filter(builder.predicate())
        builder.value = {"match": "all", "rules": [{"field": "orders", "op": "greater", "value": 20}]}
        found.set_filter(builder.predicate())
        bar.add_action("Copy", lambda: self.notify(f"{found.copy()} rows copied"), icon="copy")
        bar.attach(found)

    def lists(self, page: ttk.Frame) -> None:
        entries = (("src", "", "src", "Folder", ""), ("a", "src", "paint.py", "Python", "18 kB"), ("b", "src", "skin.py", "Python", "17 kB"),
                   ("docs", "", "docs", "Folder", ""), ("c", "docs", "design.md", "Markdown", "4 kB"), ("d", "", "README.md", "Markdown", "6 kB"))
        nodes = [{"id": key, "parent": parent, "text": name, "values": {"kind": kind, "size": size}} for key, parent, name, kind, size in entries]
        body = self.card(page, "Tree", "", 0, 0)
        box = search.SearchBox(body, placeholder="Find in the tree", search_on="change")
        box.pack(fill="x", pady=(0, self.px(8)))
        files = tree.DataTree(body, columns=["kind", "size"], nodes=nodes, heading="Name")
        box.on_search = files.set_search
        files.pack(fill="both", expand=True)
        for folder in ("src", "docs"):
            files.expand(folder)
        tree.CheckedList(self.card(page, "Checked list", "", 0, 1), items=list(CITIES), value=["Paris", "Oslo"]).pack(fill="both", expand=True)
        duallist.DualList(self.card(page, "Two lists", "", 1, 0, 2), items=list(CITIES), selected=["Oslo", "Cairo"]).pack(fill="both", expand=True)
        body = self.card(page, "Tiles", "", 2, 0, 2)
        tiles.TileView(body, items=list(NAMES[:8]), tile_width=self.px(120)).pack(fill="both", expand=True)

    def charts(self, page: ttk.Frame) -> None:
        sales = TableModel(columns=[{"key": "city"}, {"key": "online", "type": "int"}, {"key": "shop", "type": "int"}],
                           rows=[{"city": c, "online": (i * 31) % 60 + 25, "shop": (i * 47) % 50 + 15} for i, c in enumerate(CITIES)])
        for (kind, title), (row, column) in zip((("line", "Lines"), ("bar", "Bars"), ("pie", "Shares")), ((0, 0), (0, 1), (1, 0))):
            plot = chart.Chart(self.card(page, title, "", row, column), kind=kind, height=self.px(250))
            plot.pack(fill="both", expand=True)
            plot.bind_model(sales, x="city", y=["online"] if kind == "pie" else ["online", "shop"])
        def more(title: str, row: int, column: int, kind: str, span: int = 1, **options: Any) -> chart.Chart:
            plot = chart.Chart(self.card(page, title, "", row, column, span), kind=kind, height=self.px(250), **options)
            plot.pack(fill="both", expand=True)
            return plot

        cities, months = CITIES[:5], ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug")
        more("Stacked bars", 1, 1, "stacked").set_data(months, {name: [(i * step) % 40 + 12 for i in range(8)] for name, step in (("Online", 31), ("Shop", 47), ("Phone", 13))})
        days = [datetime.date(2026, 1, 1) + datetime.timedelta(days=n) for n in range(300)]
        level = [120 + 40 * math.sin(n / 38) + 9 * math.sin(n / 5) + n / 6 for n in range(300)]
        long = more("Zoom with the wheel, drag to select a range", 2, 0, "area", 2, zoom=True, overview=True, x_scale="time")
        long.configure(height=self.px(330))
        long.set_data(days, {"Visitors": level})
        long.add_reference(190, "Goal")
        both = more("Bars and a line, two axes", 3, 0, "combo", y2_label="Percent")
        both.set_data(months, {"Orders": [310, 420, 380, 510, 470, 610, 590, 640], "Returned": chart.Series([4.1, 3.8, 4.4, 3.2, 3.0, 2.7, 2.9, 2.4], kind="line", axis="right")})
        more("Horizontal bars", 3, 1, "hbar").set_data(cities, {"Revenue": [84, 71, 66, 52, 38]})
        spots, dice = more("Scatter", 4, 0, "scatter"), random.Random(4)
        places = [dice.uniform(4, 78) for _ in range(60)]
        spots.set_data([], {name: chart.Series([slope * x + dice.gauss(shift, 7) for x in places], x=places) for name, shift, slope in (("North", 12, 0.5), ("South", 48, 0.4))})
        prices = [(100 + 12 * math.sin(n / 4), 106 + 12 * math.sin(n / 4) + n % 3, 95 + 12 * math.sin(n / 4) - n % 4, 101 + 12 * math.sin((n + 1) / 4)) for n in range(28)]
        more("Candlesticks", 4, 1, "candlestick").set_data(days[:28], {"Price": prices})
        more("Radar", 5, 0, "radar").set_data(("Speed", "Range", "Comfort", "Price", "Safety"), {"Model A": [8, 6, 7, 5, 9], "Model B": [6, 9, 5, 8, 7]})
        more("Heat map", 5, 1, "heatmap").set_data([f"{hour}:00" for hour in range(8, 20)], {day: [round(50 + 40 * math.sin(hour / 2 + index)) for hour in range(12)] for index, day in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri"))})
        year, dice = datetime.date(2026, 1, 1), random.Random(7)
        runs = {year + datetime.timedelta(days=n): max(0, round(dice.gauss(5 if n % 7 < 5 else 9, 4))) for n in range(290)}
        yearheatmap.YearHeatmap(self.card(page, "A year of days", "", 6, 0, 2), runs, year=2026, colour="success").pack(anchor="w")

    def feedback(self, page: ttk.Frame) -> None:
        body = self.card(page, "Alerts")
        for kind, title, text in (("info", "A new version is ready", "It is installed the next time you start."), ("success", "Backup finished", "1,204 files were copied."),
                                  ("warning", "Storage is almost full", "Two gigabytes are left."), ("danger", "The connection was lost", "Changes are kept on this computer.")):
            feedback.Alert(body, title, text, kind, closable=True).pack(fill="x", pady=self.px(4))
        body = self.card(page, "Toasts and dialogs")
        self.row(body, *[lambda p, k=k: press.Button(p, k.capitalize(), lambda: self.notify(f"This is a message of the kind {k}", k)) for k in ("info", "success", "warning", "error")], label="Toast")
        self.row(body, lambda p: press.Button(p, "Ask", lambda: self.notify("Deleted" if dialogs.confirm(self.root, "Delete this project?", "Its 14 files are removed for everyone.", ok="Delete", danger=True) else "Kept", "info")),
                 lambda p: press.Button(p, "Ask for a name", lambda: dialogs.InputDialog(self.root, title="Rename", prompt="New name", initial="Report").execute()), label="Dialog")
        body = self.card(page, "Progress")
        feedback.ProgressBar(body, 64, show_text=True).pack(fill="x", pady=self.px(6))
        feedback.ProgressBar(body, indeterminate=True).pack(fill="x", pady=self.px(6))
        self.row(body, lambda p: feedback.ProgressRing(p, 72), lambda p: feedback.ProgressRing(p, 35, kind="warning"), lambda p: indicators.BusySpinner(p))
        body = self.card(page, "Covered while it loads", "The rest of the window keeps working")
        area = ttk.Frame(body, style="Surface.TFrame", padding=self.px(16))
        for name in NAMES[:3]:
            toggles.Checkbox(area, name, True).pack(anchor="w", pady=self.px(4))
        press.Button(body, "Load for three seconds", lambda: self.load(area)).pack(anchor="w", pady=(0, self.px(8)))
        area.pack(fill="x")
        body = self.card(page, "Chips and placeholders")
        self.row(body, lambda p: feedback.Chip(p, "Draft"), lambda p: feedback.Chip(p, "Paid", "check", "success"), lambda p: feedback.Chip(p, "Late", kind="danger"), lambda p: feedback.Chip(p, "Filter", closable=True), lambda p: feedback.Chip(p, "Choose me", selectable=True))
        feedback.Skeleton(body, lines=3).pack(fill="x", pady=self.px(8))
        cards.EmptyState(self.card(page, "Nothing here"), "folder", "No projects yet", "A project keeps files and people together.", "New project", lambda: self.notify("Created")).pack(fill="x")

    def indicators(self, page: ttk.Frame) -> None:
        body = self.card(page, "Gauges")
        self.row(body, lambda p: indicators.RadialGauge(p, 42, label="Processor", unit="%"), lambda p: indicators.RadialGauge(p, 76, label="Memory", unit="%"), lambda p: indicators.RadialGauge(p, 94, label="Disk", unit="%"),
                 lambda p: indicators.SevenSegment(p, "12.34", 5, width=self.px(180), height=self.px(60)), gap=20)
        lineargauge.LinearGauge(body, value=62, label="Disk", unit="%", target=80).pack(fill="x", pady=self.px(8))
        body = self.card(page, "Lights and people")
        self.row(body, lambda p: indicators.Led(p, True, text="Online"), lambda p: indicators.Led(p, True, "warning", "Slow"), lambda p: indicators.Led(p, True, "danger", "Failed"), lambda p: indicators.Led(p, False, text="Off"))
        self.row(body, *[lambda p, n=n: indicators.Avatar(p, n) for n in NAMES[:6]], lambda p: indicators.Badge(p, 7), lambda p: indicators.Badge(p, 128, width=self.px(40)), lambda p: indicators.Badge(p, 3, colour="accent"))
        body = self.card(page, "Trends in a line")
        self.row(body, *[lambda p, k=k, c=c: feedback.Sparkline(p, (3, 5, 4, 7, 6, 9, 8, 12), k, c, width=self.px(180), height=self.px(44)) for k, c in (("line", "accent"), ("area", "success"), ("bar", "warning"))], gap=24)

    def navigation(self, page: ttk.Frame) -> None:
        body = self.card(page, "Steps and paths")
        navigation.Stepper(body, ["Cart", "Address", "Payment", "Done"], 2, interactive=True).pack(fill="x", pady=self.px(8))
        search.Breadcrumb(body, ["Home", "Projects", "TKraft", "Design"], width=self.px(400)).pack(anchor="w", pady=self.px(8))
        body = self.card(page, "Toolbar and documents")
        bar = navigation.Toolbar(body)
        bar.pack(fill="x")
        for icon, text in (("save", "Save"), ("print", "Print")):
            bar.add_button(icon, text, lambda t=text: self.notify(t))
        bar.add_separator()
        bar.add_toggle("bookmark", "Bookmark")
        bar.add_spacer()
        bar.add_button("settings", "Settings", lambda: self.drawer.open())
        documents = pages.DocumentTabs(body, height=self.px(120))
        documents.pack(fill="both", expand=True, pady=(self.px(12), 0))
        for name in ("Notes", "Budget", "Travel plan"):
            sheet = ttk.Frame(documents, padding=self.px(16))
            ttk.Label(sheet, text=f"The contents of {name}.").pack(anchor="w")
            documents.add(sheet, name)
        self.drawer = navigation.Drawer(self.root, title="Settings")
        for text in ("Show hints", "Check spelling", "Save while typing"):
            buttons.Switch(self.drawer.body, True, text).pack(anchor="w", pady=self.px(6))
        body = self.card(page, "Panels that fold")
        stack = panes.Accordion(body)
        stack.pack(fill="x")
        for index, (name, text) in enumerate((("How do I change the colours?", "Give theme.attach your own values for accent, surface and the others."),
                                              ("Does it need other packages?", "No. Python's standard library is enough."), ("Does it run on Windows?", "It is written for it, and tested on Linux."))):
            part = panes.Collapsible(stack, name)
            part.pack(fill="x")
            ttk.Label(part.body, text=text).pack(anchor="w", padx=self.px(12), pady=self.px(10))
            if index:
                part.collapse()

    def calendar(self, page: ttk.Frame) -> None:
        plan = agenda.Agenda(page, week_of_events(), height=self.px(660))
        plan.pack(fill="both", expand=True, padx=self.px(8))
        plan.on_create = lambda start, end: plan.add(agenda.Event(f"new {start} {end}", "New event", start, end, all_day=not isinstance(start, datetime.datetime)))
        plan.on_open = lambda event: self.notify(f"{event.title}, {event.location or 'no place'}", "info")
        plan.on_delete = lambda event: plan.remove(event.id)

    def pictures(self, page: ttk.Frame) -> None:
        self.scenes = [landscape(self.root, *scene) for scene in SCENES]
        view = imageview.ImageView(self.card(page, "Image viewer", "The wheel zooms at the pointer, a drag moves the picture", 0, 0, 2), self.scenes[0], height=self.px(360))
        view.pack(fill="both", expand=True)
        slides = carousel.Carousel(self.card(page, "Carousel", "", 1, 0), self.scenes, wrap=True, fit="cover", height=self.px(260))
        slides.pack(fill="both", expand=True)
        body = self.card(page, "Codes and drawings", "", 2, 0, 2)
        self.row(body, lambda p: barcode.Barcode(p, "https://xmonader.github.io/tkraft/", symbology="qr"), lambda p: barcode.Barcode(p, "TKRAFT-2026", show_text=True),
                 lambda p: svgview.SvgView(p, BADGE, width=self.px(120), height=self.px(120)), gap=24)
        cards.EmptyState(self.card(page, "Slides of anything", "", 1, 1), "camera", "Pictures or widgets", "A slide is a picture or a function that fills a frame.").pack(fill="both", expand=True)

    def entry(self, page: ttk.Frame) -> None:
        body = self.card(page, "A tree or a table in a drop-down", "", 0, 0)
        self.row(body, lambda p: treecombo.TreeCombo(p, CATEGORIES, value="knives", show_path=True), label="Category")
        self.row(body, lambda p: gridcombo.GridCombo(p, AIRPORTS, columns=["code", "name", "city"], key="code", text="name", value="CAI"), label="Airport")
        self.row(body, lambda p: fontcombo.FontCombo(p), label="Font")
        body = self.card(page, "Codes, numbers and sums", "", 0, 1)
        self.row(body, lambda p: codeinput.CodeInput(p, length=6), label="Code")
        self.row(body, lambda p: phonefield.PhoneField(p, country="EG"), label="Phone")
        self.row(body, lambda p: calcfield.CalcField(p, value="12.50"), label="Amount")
        signaturepad.SignaturePad(self.card(page, "Signature", "Draw with the mouse or a pen", 1, 0), height=self.px(220)).pack(fill="both", expand=True)
        emojipicker.EmojiPicker(self.card(page, "Emoji", "", 1, 1), height=self.px(260)).pack(fill="both", expand=True)

    def records(self, page: ttk.Frame) -> None:
        folder = Path(tempfile.mkdtemp(prefix="tkraft-gallery-"))
        page.bind("<Destroy>", lambda event: shutil.rmtree(folder, ignore_errors=True) if event.widget is page else None)
        name = shop_database(folder)
        customers = runtime.DataSource(page, name, "customers", base_dir=folder, active=True)
        orders = runtime.DataSource(page, name, "orders", base_dir=folder, active=True, follows=customers, link="customer_id")
        body = self.card(page, "Customers", "Move with the buttons or the grid; Post writes the record", 0, 0)
        bar = runtime.DBNavigator(body)
        bar.pack(anchor="w", pady=(0, self.px(8)))
        bar.attach(customers)
        table = runtime.DBGrid(body, height=10)
        table.pack(fill="both", expand=True)
        table.attach(customers)
        dbfields.DbForm(self.card(page, "The chosen customer", "The form is made from the columns of the table", 0, 1), customers).pack(fill="x")
        body = self.card(page, "Orders of this customer", "A new order belongs to the chosen customer by itself", 1, 0, 2)
        bar = runtime.DBNavigator(body)
        bar.pack(anchor="w", pady=(0, self.px(8)))
        bar.attach(orders)
        table = runtime.DBGrid(body, height=6)
        table.pack(fill="both", expand=True)
        table.attach(orders)

    def analysis(self, page: ttk.Frame) -> None:
        sales = [{"city": CITIES[n % 4], "year": 2024 + n % 3, "product": ("Lamp", "Chair")[n // 3 % 2], "total": 50 + n * 7919 % 900} for n in range(400)]
        pivot.PivotTable(self.fixed(self.card(page, "Pivot table", "Drag the fields; double-click a number for the rows behind it", 0, 0, 2), 380), sales, rows=["city", "product"],
                         columns=["year"], values=[("total", "sum")]).pack(fill="both", expand=True)
        sankey.Sankey(self.card(page, "Flows", "", 1, 0), FLOWS, height=self.px(280)).pack(fill="both", expand=True)
        sunburst.Sunburst(self.card(page, "Shares of shares", "Click a segment, double-click to go into it", 1, 1), SPENDING, title="Spending", height=self.px(280)).pack(fill="both", expand=True)
        prices = [["Item", "Price"], ["Tea", 2.5], ["Coffee", 4]]
        workbook.Workbook(self.card(page, "Workbook", "The second sheet reads the first one", 2, 0, 2), {"Prices": prices, "Order": [["Tea", 4, "=Prices!B2*B1"], ["Coffee", 2, "=Prices!B3*B2"], ["Sum", "", "=SUM(C1:C2)"]]},
                          visible_rows=6).pack(fill="both", expand=True)

    def planning(self, page: ttk.Frame) -> None:
        columns = ["To do", kanban.Column("doing", "Doing", limit=2), "Done"]
        plans = [kanban.Card(1, "To do", "Write the release notes", labels=(("docs", "accent"),)), kanban.Card(2, "To do", "Order new chairs", avatar="Carol Duarte"),
                 kanban.Card(3, "doing", "Fix the login page", "It forgets the name", labels=(("bug", "danger"),), progress=0.6, avatar="Dina Hassan"), kanban.Card(4, "Done", "Draw the icons")]
        kanban.KanbanBoard(self.card(page, "Board", "Drag a card, or move it with Ctrl and the arrows", 0, 0, 2), columns, plans, height=self.px(360)).pack(fill="both", expand=True)
        orgchart.OrgChart(self.card(page, "Organisation", "", 1, 0, 2), COMPANY, height=self.px(330)).pack(fill="both", expand=True)

        def make(frame: tk.Frame) -> tuple[Any, Any, Any]:
            person, name, call = indicators.Avatar(frame, "?"), ttk.Label(frame), press.Button(frame, "Call")
            person.pack(side="left", padx=self.px(8), pady=self.px(6))
            name.pack(side="left")
            call.pack(side="right", padx=self.px(8))
            return person, name, call

        def fill(made: tuple[Any, Any, Any], record: dict[str, Any]) -> None:
            person, name, call = made
            person.person = record["name"]
            person.invalidate()
            name.configure(text=f"{record['name']}, {record['city']}")
            call.command = lambda: self.notify(f"Calling {record['name']}", "info")

        repeater.Repeater(self.fixed(self.card(page, "Rows made of widgets", "1,000 records, and only the rows in view exist", 2, 0), 300), people(1000), make, fill).pack(fill="both", expand=True)
        folders = [{"text": "Documents", "children": [{"text": "Letters", "children": [{"text": "bank.txt"}]}, {"text": "plan.md"}]}, {"text": "Pictures", "children": [{"text": "sea.png"}]}]
        columnbrowser.ColumnBrowser(self.fixed(self.card(page, "Folders side by side", "", 2, 1), 300), folders).pack(fill="both", expand=True)

    def messages(self, page: ttk.Frame) -> None:
        start = datetime.datetime(2026, 3, 2, 9, 30)
        talk = chat.ChatView(self.card(page, "Chat", "Enter sends", 0, 0), height=self.px(460))
        talk.pack(fill="both", expand=True)
        for minutes, text, author, own in ((0, "Is the new build ready?", "Alice Moreau", False), (2, "Yes, it is on the server.", "", True), (3, "Notes: https://docs.python.org/3/library/tkinter.html", "", True), (9, "Thanks, I will test it now.", "Alice Moreau", False)):
            talk.add(text, author=author, own=own, time=start + datetime.timedelta(minutes=minutes))
        talk.on_send = lambda text: talk.add(text, own=True) and None
        centre = notifications.NotificationCentre(self.card(page, "Notifications", "", 0, 1), toast=self.toast, height=self.px(460))
        centre.pack(fill="both", expand=True)
        centre.post("Backup finished", "12 files were copied", kind="success", toast=False)
        centre.post("Disk nearly full", "4 GB are left", kind="warning", toast=False)

    def docking(self, page: ttk.Frame) -> None:
        area = docking.DockArea(page, height=self.px(640))
        area.pack_propagate(False)
        area.pack(fill="both", expand=True, padx=self.px(8))
        editor = codeview.CodeEditor(area.central, value="def area(width, height):\n    return width * height\n\n\nprint(area(3, 4))\n")
        editor.pack(fill="both", expand=True)
        files = [{"id": name, "text": name, "parent": ""} for name in ("area.py", "notes.md", "tests")]
        area.add("files", "Files", lambda body: tree.DataTree(body, nodes=files, outlined=False).pack(fill="both", expand=True), side="left", icon="folder", size=200)
        area.add("object", "Properties", lambda body: propgrid.PropertyGrid(body, target={"name": "area.py", "lines": 5, "saved": True}).pack(fill="both", expand=True), side="right", icon="settings", size=260)
        for key, title, icon, text in (("output", "Output", "terminal", "12"), ("problems", "Problems", "warning", "No problems found")):
            area.add(key, title, lambda body, words=text: ttk.Label(body, text=words, style="Muted.TLabel", padding=self.px(12)).pack(anchor="nw"), side="bottom" if key == "output" else "tabs",
                     beside=None if key == "output" else "output", icon=icon, size=130)

    def windows(self, page: ttk.Frame) -> None:
        body = self.card(page, "Menu bar and status bar", "They belong at the edges of a window; window.AppWindow puts them there")
        bar = window.MenuBar(body)
        bar.pack(fill="x")
        self.wrap = tk.BooleanVar(self.root, True)
        item = navigation.MenuItem
        bar.add_menu("&File", [item("New", lambda: self.notify("New"), icon="plus"), item("Open recent", items=[item("letter.txt", lambda: self.notify("letter.txt")), item("budget.csv", lambda: self.notify("budget.csv"))]), "-", item("Print", self.print_report, icon="print")])
        bar.add_menu("&View", [item("Word wrap", checked=self.wrap)])
        bar.add_menu("&Help", [item("Take the tour", self.tour, icon="help")])
        status = window.StatusBar(body)
        status.pack(fill="x", pady=(self.px(70), 0))
        status.add_panel("Ready", width="stretch")
        status.add_panel("UTF-8", icon="globe", command=lambda: status.show_message("The encoding of this file", 2500))
        status.add_widget(feedback.ProgressBar(status, 60), width=self.px(120))
        body = self.card(page, "Pop-ups")
        keys = [("Search", "Ctrl+K", "General"), ("Switch light and dark", "Ctrl+T", "General")]
        self.row(body, lambda p: press.Button(p, "Shortcuts", lambda: shortcutsheet.ShortcutSheet(self.root, keys)))
        self.row(body, self.share_button, lambda p: self.keep("tour_button", press.Button(p, "Take the tour", self.tour, icon="help")), lambda p: press.Button(p, "Splash screen", self.splash), label="Over the page")
        self.row(body, lambda p: press.Button(p, "Choose a colour", self.choose_colour, icon="pipette"), lambda p: press.Button(p, "Choose a font", self.choose_font, icon="text_color"), label="Dialogs")
        self.row(self.card(page, "Printing", "PDF files, a preview and the printers of this computer"), lambda p: self.keep("print_button", press.Button(p, "Preview a report", self.print_report, kind="accent", icon="print")))

    def keep(self, name: str, widget: tk.Misc) -> tk.Misc:
        """Remember a widget that the tour points at."""
        self.__dict__[name] = widget
        return widget

    def share_button(self, parent: tk.Misc) -> tk.Misc:
        button = press.Button(parent, "Share", icon="user", kind="soft")
        panel = self.share = popover.Popover(button)
        ttk.Label(panel.body, text="Share this file", style="Title.TLabel").pack(anchor="w")
        ttk.Label(panel.body, text="People with the link can read it.", style="Muted.TLabel").pack(anchor="w", pady=(self.px(2), self.px(10)))
        pickers.AutoCombobox(panel.body, items=list(NAMES)).pack(fill="x")
        press.Button(panel.body, "Send", lambda: (panel.close(), self.notify("Sent")), kind="accent").pack(anchor="e", pady=(self.px(10), 0))
        button.command = panel.toggle
        return button

    def tour(self) -> None:
        popover.Tour(self.root, [popover.Coachmark(self.sidebar, "Pages", "Every page shows one kind of component.", "right"), popover.Coachmark(self.dark, "Appearance", "All of them follow the theme at once."),
                                 popover.Coachmark(self.print_button, "Printing", "The preview and the PDF file come from one layout.", "top")]).start()

    def splash(self) -> None:
        screen = window.SplashScreen(self.root, "TKraft", "Reading the settings", min_ms=1500)
        screen.update("Opening the window", 0.7)
        screen.close()

    def choose_colour(self) -> None:
        chosen = choosers.ColorDialog(self.root, "Choose a colour", "#2563eb").execute()
        if chosen:
            self.notify(f"You chose {chosen}")

    def choose_font(self) -> None:
        chosen = choosers.FontDialog(self.root, "Choose a font").execute()
        if chosen:
            self.notify(f"You chose {chosen[0]}, {chosen[1]} points")

    def report(self) -> Document:
        paper = Document(title="Customers", header="{title}", footer="{page} of {pages}")
        paper.heading("Customers").paragraph("Orders and revenue of this year, by customer.")
        return paper.table(["Name", "City", {"title": "Orders", "align": "right"}, {"title": "Revenue", "align": "right"}, "Status"], [[p["name"], p["city"], p["orders"], f"{p['revenue']:,.2f}", p["status"]] for p in people(70)])

    def print_report(self) -> None:
        self.preview = printing.PrintPreview(self.root, self.report())

    def writing(self, page: ttk.Frame) -> None:
        editor = richtext.RichTextEditor(page, rich_format.from_markdown(LETTER), height=26)
        editor.pack(fill="both", expand=True, padx=self.px(8))

    def editors(self, page: ttk.Frame) -> None:
        editor = codeview.CodeEditor(self.card(page, "Python", "", 0, 0))
        editor.pack(fill="both", expand=True)
        editor.text.configure(height=14, width=40)
        editor.text.insert("1.0", 'from tkraft import press, theme\n\n\ndef main(root):\n    """Open the window."""\n    theme.attach(root, {"mode": "dark"})\n    save = press.Button(root, "Save", kind="accent")\n    save.pack(padx=20, pady=20)  # 34 pixels high\n')
        editor.set_markers([codeview.Marker(5, 4, 9, "warning", "main is never called")])
        query = codeview.CodeEditor(self.card(page, "SQL", "", 1, 1), value="-- Orders of this year\nselect c.name, count(*) as orders\nfrom customers c\n  left join orders o on o.customer = c.id\nwhere o.placed >= '2026-01-01'\ngroup by c.name\norder by 2 desc;\n", highlighter=codeview.SQL)
        query.pack(fill="both", expand=True)
        query.text.configure(height=9, width=40)
        view = markdown.MarkdownView(self.card(page, "Markdown", "", 0, 1))
        view.pack(fill="both", expand=True)
        view.set_markdown("## Release notes\n\nThe whole library has a **new look**, drawn with smooth edges.\n\n- Rounded fields and buttons\n- Cards with a soft shadow\n\n> Every widget follows the theme.\n\n```\nmake test\n```\n\nRead the [guide](https://docs.python.org/3/library/tkinter.html).")
        propgrid.PropertyGrid(self.card(page, "Properties", "", 1, 0), target={"name": "Ada", "active": True, "score": 10, "city": "London"}).pack(fill="x")


def main() -> None:
    arguments = [word.lower() for word in sys.argv[1:]]
    mode = next((word for word in arguments if word in theme.MODES), "system")
    style = next((word for word in arguments if word in theme.STYLES), "modern")
    root = tk.Tk()
    gallery = Gallery(root, mode, style=style)
    for word in arguments:
        if word in gallery.pages:
            gallery.show(word)
    root.gallery = gallery  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
