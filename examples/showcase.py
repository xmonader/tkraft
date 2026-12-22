"""The TKraft gallery: every component on one page per topic, in the light or the dark theme.

    python examples/showcase.py              # follows the system's appearance
    python examples/showcase.py dark buttons # an appearance and the page to open
"""

from __future__ import annotations

import math
import sys
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tkraft import (  # noqa: E402
    buttons,
    cards,
    chart,
    codeview,
    dialogs,
    duallist,
    feedback,
    fields,
    filedrop,
    grid,
    indicators,
    look,
    markdown,
    navigation,
    pages,
    panes,
    pickers,
    press,
    propgrid,
    scroll,
    search,
    slider,
    sliders,
    theme,
    tiles,
    toast,
    toggles,
    tree,
)
from tkraft.model import TableModel  # noqa: E402

CITIES = ("Paris", "Berlin", "Lisbon", "Cairo", "Oslo", "Madrid", "Vienna")
NAMES = ("Alice Moreau", "Bob Keller", "Carol Duarte", "Dina Hassan", "Erik Lund", "Fatima Rahal", "George Ellis", "Hana Sato", "Ivan Petrov", "Julia Weiss")
STATES = ("Active", "Invited", "Paused")


CUSTOMER_COLUMNS = ({"key": "name", "heading": "Name"}, {"key": "city", "heading": "City"}, {"key": "orders", "heading": "Orders", "type": "int"},
                    {"key": "revenue", "heading": "Revenue", "type": "float"}, {"key": "status", "heading": "Status"})


def people(count: int) -> list[dict[str, Any]]:
    return [{"name": NAMES[i % len(NAMES)], "city": CITIES[i * 3 % len(CITIES)], "orders": (i * 37) % 210 + 3,
             "revenue": round(((i * 7919) % 90000) / 10 + 120, 2), "status": STATES[(i * 5) % 7 % 3]} for i in range(count)]


class Gallery:
    """The window: a sidebar, a bar with the page's title, and the page."""

    def __init__(self, root: tk.Tk, mode: str = "system", first: str = "overview") -> None:
        self.root = root
        root.title("TKraft gallery")
        self.theme = theme.attach(root, {"mode": mode})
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
            "grid": ("Data grid", "database", "Data", "Sort by a heading, filter below it, double-click to edit", self.grid),
            "lists": ("Trees and lists", "folder", "Data", "Hierarchies, tiles and moving items between lists", self.lists),
            "charts": ("Charts", "chart", "Data", "Lines, bars and shares, redrawn at any size", self.charts),
            "feedback": ("Feedback", "bell", "Status", "Messages, progress and placeholders", self.feedback),
            "indicators": ("Indicators", "clock", "Status", "Gauges, lights, badges and people", self.indicators),
            "navigation": ("Navigation", "menu", "Structure", "Steps, tabs, pages of results, drawers and panels", self.navigation),
            "editors": ("Editors", "terminal", "Structure", "Code, Markdown and object properties", self.editors),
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
        return [*go, navigation.Command("Switch between light and dark", self.toggle_theme, icon="eye", shortcut="Ctrl+T", group="Appearance")]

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
        press.Button(bar, "Search", lambda: self.palette.open(), icon="search").pack(side="right")
        self.root.bind("<Control-t>", lambda _event: self.toggle_theme())

    def _mute(self) -> None:
        self.subtitle.configure(foreground=look.colours(self.root)["text_muted"])

    def toggle_theme(self) -> None:
        self.dark.value = not self.dark.value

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

    def row(self, body: tk.Misc, *makers: Callable[[tk.Misc], tk.Misc], label: str = "", gap: int = 10) -> None:
        line = ttk.Frame(body, style="Surface.TFrame")
        line.pack(fill="x", pady=self.px(6), anchor="w")
        if label:
            ttk.Label(line, text=label, style="Muted.TLabel", width=14).pack(side="left")
        for make in makers:
            make(line).pack(side="left", padx=(0, self.px(gap)))

    def notify(self, text: str, kind: str = "success") -> None:
        self.toast.show(text, kind=kind)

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
        pickers.MonthCalendar(self.card(page, "Calendar", "", 0, 0)).pack(anchor="w")
        body = self.card(page, "Fields that open a panel", "", 0, 1)
        for text, make in (("Date", lambda p: pickers.DateField(p)), ("Time", lambda p: pickers.TimeField(p)), ("Colour", lambda p: pickers.ColorField(p, value="#2563eb")),
                           ("City", lambda p: pickers.AutoCombobox(p, items=list(CITIES)))):
            ttk.Label(body, text=text, style="Muted.TLabel").pack(anchor="w", pady=(self.px(8), self.px(4)))
            make(body).pack(fill="x")

    def grid(self, page: ttk.Frame) -> None:
        body = self.card(page, "Customers", "240 rows")
        table = grid.DataGrid(body, columns=CUSTOMER_COLUMNS, rows=people(240), sortable=True, filter_row=True, editable=True)
        table.pack_propagate(False)
        table.configure(height=self.px(520))
        table.pack(fill="both", expand=True)
        navigation.Pagination(body, total=240, page_size=20).pack(fill="x", pady=(self.px(12), 0))

    def lists(self, page: ttk.Frame) -> None:
        entries = (("src", "", "src", "Folder", ""), ("a", "src", "paint.py", "Python", "18 kB"), ("b", "src", "skin.py", "Python", "17 kB"),
                   ("docs", "", "docs", "Folder", ""), ("c", "docs", "design.md", "Markdown", "4 kB"), ("d", "", "README.md", "Markdown", "6 kB"))
        nodes = [{"id": key, "parent": parent, "text": name, "values": {"kind": kind, "size": size}} for key, parent, name, kind, size in entries]
        files = tree.DataTree(self.card(page, "Tree", "", 0, 0), columns=["kind", "size"], nodes=nodes, heading="Name")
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
        body = self.card(page, "Chips and placeholders")
        self.row(body, lambda p: feedback.Chip(p, "Draft"), lambda p: feedback.Chip(p, "Paid", "check", "success"), lambda p: feedback.Chip(p, "Late", kind="danger"), lambda p: feedback.Chip(p, "Filter", closable=True), lambda p: feedback.Chip(p, "Choose me", selectable=True))
        feedback.Skeleton(body, lines=3).pack(fill="x", pady=self.px(8))
        cards.EmptyState(self.card(page, "Nothing here"), "folder", "No projects yet", "A project keeps files and people together.", "New project", lambda: self.notify("Created")).pack(fill="x")

    def indicators(self, page: ttk.Frame) -> None:
        body = self.card(page, "Gauges")
        self.row(body, lambda p: indicators.RadialGauge(p, 42, label="Processor", unit="%"), lambda p: indicators.RadialGauge(p, 76, label="Memory", unit="%"), lambda p: indicators.RadialGauge(p, 94, label="Disk", unit="%"),
                 lambda p: indicators.SevenSegment(p, "12.34", 5, width=self.px(180), height=self.px(60)), gap=20)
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

    def editors(self, page: ttk.Frame) -> None:
        editor = codeview.CodeEditor(self.card(page, "Code", "", 0, 0))
        editor.pack(fill="both", expand=True)
        editor.text.configure(height=14, width=40)
        editor.text.insert("1.0", 'from tkraft import press, theme\n\n\ndef main(root):\n    """Open the window."""\n    theme.attach(root, {"mode": "dark"})\n    save = press.Button(root, "Save", kind="accent")\n    save.pack(padx=20, pady=20)  # 34 pixels high\n')
        view = markdown.MarkdownView(self.card(page, "Markdown", "", 0, 1))
        view.pack(fill="both", expand=True)
        view.set_markdown("## Release notes\n\nThe whole library has a **new look**, drawn with smooth edges.\n\n- Rounded fields and buttons\n- Cards with a soft shadow\n\n> Every widget follows the theme.\n\n```\nmake test\n```\n\nRead the [guide](https://docs.python.org/3/library/tkinter.html).")
        propgrid.PropertyGrid(self.card(page, "Properties", "", 1, 0, 2), target={"name": "Ada", "active": True, "score": 10, "city": "London"}).pack(fill="x")


def main() -> None:
    arguments = [word.lower() for word in sys.argv[1:]]
    mode = next((word for word in arguments if word in theme.MODES), "system")
    root = tk.Tk()
    gallery = Gallery(root, mode)
    for word in arguments:
        if word in gallery.pages:
            gallery.show(word)
    root.gallery = gallery  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
