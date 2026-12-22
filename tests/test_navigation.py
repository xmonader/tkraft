"""Sidebar, toolbar, stepper, pagination, drawer, command palette and pop-up menu, driven with real Tk events."""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable
from typing import Any

import pytest

from tkraft import look, navigation, overlay, theme, tooltip
from tkraft.navigation import (
    Command,
    CommandPalette,
    Drawer,
    MenuItem,
    NavItem,
    Pagination,
    PopupMenu,
    Sidebar,
    Stepper,
    Toolbar,
    fuzzy,
    page_numbers,
)


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("700x500+0+0")
    tk_root.update()
    tk_root.focus_force()
    tk_root.update()
    return tk_root


def pump(root: tk.Misc, until: Callable[[], Any] = lambda: False, seconds: float = 3.0) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        root.update()
        time.sleep(0.005)


def click(widget: tk.Misc, x: float, y: float) -> None:
    widget.event_generate("<Motion>", x=round(x), y=round(y))
    widget.event_generate("<ButtonPress-1>", x=round(x), y=round(y))
    widget.event_generate("<ButtonRelease-1>", x=round(x), y=round(y))


# -- sidebar -----------------------------------------------------------------------------------------


def entries() -> list[Any]:
    return ["Work", NavItem("home", "Home", icon="home"), NavItem("mail", "Inbox", icon="mail", badge="12"),
            NavItem("reports", "Reports", icon="chart", items=[NavItem("sales", "Sales"), NavItem("costs", "Costs")]),
            NavItem("off", "Off", enabled=False), NavItem("team", "Team")]


def sidebar(window: tk.Tk, **options: Any) -> tuple[Sidebar, list[str]]:
    side = Sidebar(window, entries(), title="Acme", **options)
    side.pack(side="left", fill="y")
    window.update()
    chosen: list[str] = []
    side.on_select = chosen.append
    return side, chosen


def click_entry(side: Sidebar, value: str) -> None:
    row = side.list.row_of(value)
    assert row is not None
    click(side.list, side.list.winfo_width() / 2, (row.top + row.bottom) / 2 - side.list.scrolled)


def test_a_click_selects_an_entry_and_a_group_opens(window: tk.Tk) -> None:
    side, chosen = sidebar(window)
    click_entry(side, "mail")
    assert (side.value, chosen) == ("mail", ["mail"])
    assert side.list.row_of("sales") is None
    click_entry(side, "reports")
    assert side.value == "mail" and side.list.row_of("sales") is not None
    click_entry(side, "sales")
    assert chosen == ["mail", "sales"]
    click_entry(side, "off")
    assert side.value == "sales", "a disabled entry cannot be chosen"


def test_the_program_selects_without_on_select_and_opens_the_group(window: tk.Tk) -> None:
    side, chosen = sidebar(window)
    seen: list[str] = []
    side.on_change = seen.append
    side.value = "costs"
    assert seen == ["costs"] and chosen == [] and side.list.row_of("costs") is not None
    side.toggle("reports")
    assert side._shown_as("costs") == "reports", "the closed group is lit for its entry"


def test_the_sidebar_works_from_the_keyboard(window: tk.Tk) -> None:
    side, chosen = sidebar(window, value="home")
    side.list.focus_force()
    window.update()
    for key in ("Down", "Down", "Right", "Down", "Return"):
        side.list.event_generate(f"<{key}>")
    assert chosen == ["sales"]
    side.list.event_generate("<Left>")
    assert side.list.row_of("sales") is None and side.list.cursor_at == "reports"
    side.list.event_generate("<Down>")
    assert side.list.cursor_at == "team", "the disabled entry is skipped"
    side.list.event_generate("<Home>")
    side.list.event_generate("<space>")
    assert chosen == ["sales", "home"]


def test_a_collapsed_sidebar_shows_icons_tips_and_a_menu_for_a_group(window: tk.Tk) -> None:
    side, chosen = sidebar(window)
    folded: list[bool] = []
    side.on_collapse = folded.append
    wide = side.winfo_width()
    click(side.fold_button, 5, 5)
    window.update()
    assert side.collapsed and folded == [True] and side.winfo_width() < wide / 2
    row = side.list.row_of("mail")
    side.list.event_generate("<Motion>", x=20, y=row.top + 5)
    assert side.list.tip.text() == "Inbox"
    side.list.tip.show()
    assert side.list.tip._tip.winfo_rootx() >= side.winfo_rootx() + side.winfo_width() - 5
    click_entry(side, "reports")
    window.update()
    assert side.list.flyout.is_open and side.list.tip._tip is None
    side.list.flyout.move(1)
    side.list.flyout._levels[0][1].event_generate("<Return>")
    assert chosen == ["sales"] and side._shown_as("sales") == "reports"
    side.collapsed = False
    window.update()
    assert side.winfo_width() == wide and side.list.tip.text() == ""


def test_a_long_sidebar_scrolls_to_what_is_chosen(window: tk.Tk) -> None:
    side = Sidebar(window, [NavItem(f"n{n}", f"Entry {n}") for n in range(40)])
    side.pack(side="left", fill="y")
    window.update()
    side.value = "n39"
    row = side.list.row_of("n39")
    assert row.bottom - side.list.scrolled <= side.list.winfo_height()
    before = side.list.scrolled
    side.list._wheel(type("Event", (), {"num": 4, "delta": 0})())
    assert side.list.scrolled < before
    side.items = [NavItem("only")]
    assert side.list.scrolled == 0 and side.value == ""


def test_a_disabled_sidebar_ignores_the_user(window: tk.Tk) -> None:
    side, chosen = sidebar(window, state="disabled")
    click_entry(side, "home")
    side.list.event_generate("<Return>")
    assert chosen == [] and side.cget("state") == "disabled" and int(side.list.cget("takefocus")) == 0
    side.configure(state="normal")
    click_entry(side, "home")
    assert chosen == ["home"]


def test_the_footer_and_the_badges(window: tk.Tk) -> None:
    side, _ = sidebar(window)
    assert not side.rule.winfo_manager()
    tk.Label(side.footer, text="v1.0").pack()
    window.update()
    window.update()
    assert side.rule.winfo_manager() and side.footer.winfo_y() + side.footer.winfo_height() < side.winfo_height()
    side.set_badge("mail", "3")
    side.set_badge("sales", "new")
    assert side.items[2].badge == "3" and side.items[3].items[0].badge == "new"
    with pytest.raises(ValueError, match="'nobody'"):
        side.set_badge("nobody", "1")


@pytest.mark.parametrize(("items", "word"), [
    ([NavItem("a"), NavItem("a")], "twice"), ([NavItem("a", icon="nonsense")], "icon"), ([3], "items must hold"),
    ([NavItem("a", items=[NavItem("b", items=[NavItem("c")])])], "one level"),
])
def test_bad_sidebar_entries_are_named(window: tk.Tk, items: list, word: str) -> None:
    with pytest.raises(ValueError, match=word):
        Sidebar(window, items)


def test_bad_sidebar_settings_are_named(window: tk.Tk) -> None:
    for options, word in (({"value": "x"}, "value"), ({"width": 5}, "width"), ({"state": "sleepy"}, "state")):
        with pytest.raises(ValueError, match=word):
            Sidebar(window, entries(), **options)


# -- toolbar -----------------------------------------------------------------------------------------


def toolbar(window: tk.Tk, width: int) -> tuple[Toolbar, list[Any], list[str]]:
    bar, ran = Toolbar(window), []
    names = ["Copy", "Paste", "Print", "Share"]
    buttons = [bar.add_button("copy", name, lambda name=name: ran.append(name)) for name in names]
    bar.place(x=0, y=0, width=width)
    window.update()
    window.update()
    return bar, buttons, ran


def test_buttons_that_do_not_fit_move_to_the_menu_and_come_back(window: tk.Tk) -> None:
    bar, buttons, ran = toolbar(window, 600)
    assert bar.hidden == [] and not bar.more.winfo_ismapped()
    buttons[2].configure(state="disabled")
    bar.place_configure(width=200)
    pump(window, lambda: bar.more.winfo_ismapped())
    assert bar.hidden and [button.winfo_ismapped() for button in buttons] == [button not in bar.hidden for button in buttons]
    for button in buttons:
        if button not in bar.hidden:
            assert button.winfo_x() + button.winfo_width() <= bar.more.winfo_x()
    click(bar.more, 5, 5)
    window.update()
    assert [item.text for item in bar.menu.items] == [button.text for button in bar.hidden]
    assert [item.enabled for item in bar.menu.items] == [button.enabled for button in bar.hidden]
    bar.menu._choose(bar.menu._levels[0][1], len(bar.hidden) - 1)
    assert ran == ["Share"]
    bar.place_configure(width=600)
    pump(window, lambda: not bar.more.winfo_ismapped())
    assert bar.hidden == [] and all(button.winfo_ismapped() for button in buttons)


def test_a_toggle_reports_its_state_from_the_bar_and_from_the_menu(window: tk.Tk) -> None:
    bar, seen = Toolbar(window), []
    toggle = bar.add_toggle("star", "Starred", seen.append, value=True)
    bar.place(x=0, y=0, width=400)
    window.update()
    click(toggle, 5, 5)
    assert seen == [False] and not toggle.checked
    bar.place_configure(width=60)
    pump(window, lambda: bar.more.winfo_ismapped())
    bar._show_more()
    assert bar.menu.items[0].checked is False
    bar.menu._choose(bar.menu._levels[0][1], 0)
    assert seen == [False, True] and toggle.checked


def test_a_toggle_that_is_off_keeps_its_icon_in_the_menu(window: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    drawn: list[str] = []
    real = navigation.icons.image
    monkeypatch.setattr(navigation.icons, "image", lambda widget, name, *rest: drawn.append(name) or real(widget, name, *rest))
    bar = Toolbar(window)
    star = bar.add_toggle("star", "Starred")
    bar.place(x=0, y=0, width=60)
    pump(window, lambda: bar.more.winfo_ismapped())
    for on, expected in ((False, "star"), (True, "check")):
        star.checked = on
        window.update()
        drawn.clear()
        bar._show_more()
        window.update()
        assert expected in drawn
        bar.menu.close()


def test_the_dots_of_a_toolbar_are_disabled_with_everything_behind_them(window: tk.Tk) -> None:
    bar, buttons, _ = toolbar(window, 60)
    pump(window, lambda: len(bar.hidden) == len(buttons))
    for button in buttons:
        button.configure(state="disabled")
    pump(window, lambda: not bar.more.enabled)
    assert not bar.more.enabled
    buttons[1].configure(state="normal")
    pump(window, lambda: bar.more.enabled)
    assert bar.more.enabled


def test_the_toolbar_has_one_tab_stop_and_arrow_keys(window: tk.Tk) -> None:
    bar, buttons, ran = toolbar(window, 600)
    buttons[1].configure(state="disabled")
    window.update()

    def stops() -> list[Any]:
        return [button for button in buttons if int(button.cget("takefocus"))]

    assert stops() == [buttons[0]]
    buttons[0].focus_force()
    window.update()
    buttons[0].event_generate("<Right>")
    window.update()
    assert window.focus_get() is buttons[2] and stops() == [buttons[2]]
    buttons[2].event_generate("<space>")
    assert ran == ["Print"]
    buttons[1].invoke()
    assert ran == ["Print"]


def test_a_spacer_pushes_to_the_right_and_a_widget_stays(window: tk.Tk) -> None:
    bar = Toolbar(window)
    bar.add_button("copy", "Copy")
    line = bar.add_separator()
    bar.add_button("edit", "Edit")
    bar.add_spacer()
    entry = bar.add_widget(tk.Entry(bar, width=10))
    bar.place(x=0, y=0, width=500)
    window.update()
    window.update()
    assert entry.winfo_x() + entry.winfo_width() == pytest.approx(500 - 6, abs=2) and line.winfo_ismapped()
    bar.place_configure(width=entry.winfo_reqwidth() + 70)
    pump(window, lambda: len(bar.hidden) == 2)
    assert entry.winfo_ismapped() and not line.winfo_ismapped(), "a line that separates nothing goes"
    with pytest.raises(ValueError, match="toolbar as its master"):
        bar.add_widget(tk.Entry(window))
    with pytest.raises(ValueError, match="icon or a text"):
        bar.add_button()
    with pytest.raises(ValueError, match="'nonsense'"):
        bar.add_button("nonsense")


def test_a_destroyed_button_leaves_the_toolbar(window: tk.Tk) -> None:
    bar, buttons, _ = toolbar(window, 600)
    buttons[0].destroy()
    window.update()
    assert len(bar._parts) == 3 and buttons[1].winfo_x() < 10


# -- stepper -----------------------------------------------------------------------------------------


def test_the_stepper_shows_names_as_far_as_they_fit(window: tk.Tk) -> None:
    steps = Stepper(window, ["Account", "Address", "Payment"], current=1)

    def texts() -> list[str]:
        return [steps.itemcget(item, "text") for item in steps.find_all() if steps.type(item) == "text"]

    for width, expected in ((600, ["Account", "2", "Address", "3", "Payment"]), (260, ["2", "Address", "3"]), (110, ["2", "3"])):
        steps.place(x=0, y=0, width=width, height=40)
        window.update()
        window.update()
        assert texts() == expected, width
        assert steps._spots[-1][1] <= width
        for item in steps.find_all():
            assert steps.bbox(item)[2] <= width


def test_only_an_interactive_stepper_goes_back(window: tk.Tk) -> None:
    for interactive, expected in ((False, []), (True, [0])):
        steps, chosen = Stepper(window, ["A", "B", "C"], current=2, interactive=interactive), []
        steps.on_select = chosen.append
        steps.pack()
        window.update()
        click(steps, steps._spots[0][0] + 4, 20)
        assert chosen == expected and steps.value == (0 if interactive else 2)
        assert int(steps.cget("takefocus")) == interactive


def test_the_stepper_works_from_the_keyboard_and_checks_its_arguments(window: tk.Tk) -> None:
    steps, chosen = Stepper(window, ["A", "B", "C"], current=2, interactive=True), []
    steps.on_select = chosen.append
    steps.pack()
    steps.focus_force()
    window.update()
    steps.event_generate("<Left>")
    steps.event_generate("<Return>")
    assert chosen == [1] and steps.value == 1
    steps.value = 3
    steps.configure(state="disabled")
    steps._choose(0)
    assert steps.value == 3
    for bad in (-1, 4, True, "1"):
        with pytest.raises(ValueError, match="value must be"):
            steps.value = bad
    with pytest.raises(ValueError, match="steps must hold"):
        Stepper(window, [])
    with pytest.raises(ValueError, match="list of names"):
        Stepper(window, "abc")


# -- pagination --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("pages", "page", "slots", "expected"), [
    (5, 3, 7, [1, 2, 3, 4, 5]), (17, 1, 7, [1, 2, 3, 4, 5, None, 17]), (17, 4, 7, [1, 2, 3, 4, 5, None, 17]),
    (17, 5, 7, [1, None, 4, 5, 6, None, 17]), (17, 14, 7, [1, None, 13, 14, 15, 16, 17]), (17, 17, 7, [1, None, 13, 14, 15, 16, 17]),
    (17, 9, 5, [1, None, 9, None, 17]), (17, 9, 3, [9]),
])
def test_the_page_buttons(pages: int, page: int, slots: int, expected: list) -> None:
    assert page_numbers(pages, page, slots) == expected


def test_every_page_is_always_among_its_buttons() -> None:
    for pages in range(1, 30):
        for page in range(1, pages + 1):
            for slots in range(1, 10):
                found = page_numbers(pages, page, slots)
                numbers = [number for number in found if number]
                assert page in numbers and numbers == sorted(set(numbers)) and len(found) <= max(1, slots)


def spot(pager: Pagination, what: Any) -> float:
    return next((left + right) / 2 for left, right, name in pager._spots if name == what)


def test_paging_with_the_mouse_and_the_keyboard(window: tk.Tk) -> None:
    pager, seen = Pagination(window, total=340, page_size=20), []
    pager.on_change = seen.append
    pager.pack(fill="x")
    window.update()
    assert pager.summary == "1 to 20 of 340" and pager.pages == 17
    click(pager, spot(pager, "previous"), 15)
    assert seen == [], "there is nothing before the first page"
    click(pager, spot(pager, "next"), 15)
    window.update()
    click(pager, spot(pager, 17), 15)
    assert seen == [2, 17] and pager.summary == "321 to 340 of 340"
    pager.focus_force()
    window.update()
    for key in ("Left", "Home", "Left", "End", "Right"):
        pager.event_generate(f"<{key}>")
    assert seen == [2, 17, 16, 1, 17]
    pager.configure(state="disabled")
    pager.event_generate("<Home>")
    click(pager, spot(pager, "previous"), 15)
    assert pager.value == 17


def test_the_page_stays_valid_when_the_numbers_change(window: tk.Tk) -> None:
    pager, seen = Pagination(window, total=340, page_size=20, page=10), []
    pager.on_change = seen.append
    pager.page_size = 50
    assert pager.value == 4 and seen == [4], "item 181 is on page 4 of 50"
    pager.total = 60
    assert pager.value == 2 and seen == [4, 2]
    pager.total = 0
    assert (pager.value, pager.pages, pager.summary) == (1, 1, "No items")
    for options, word in (({"total": -1}, "total"), ({"page_size": 0}, "page_size"), ({"total": 10, "page": 2}, "page"), ({"total": "9"}, "total")):
        with pytest.raises(ValueError, match=word):
            Pagination(window, **options)


def test_a_narrow_pagination_keeps_its_buttons_inside(window: tk.Tk) -> None:
    pager = Pagination(window, total=100000, page_size=10, page=5000)
    for width in (700, 420, 300, 160):
        pager.place(x=0, y=0, width=width, height=34)
        window.update()
        window.update()
        assert pager._spots[0][0] >= 0 and pager._spots[-1][1] <= width, width


# -- drawer ------------------------------------------------------------------------------------------


def test_the_drawer_slides_in_and_out_and_gives_the_keyboard_back(window: tk.Tk) -> None:
    entry = tk.Entry(window)
    entry.pack()
    entry.focus_force()
    window.update()
    drawer, closed = Drawer(window, size=200, title="Filters"), []
    drawer.on_close = lambda: closed.append(1)
    drawer.open()
    pump(window, lambda: drawer._job is None)
    assert drawer.panel.winfo_x() == 500 and drawer.panel.winfo_width() == 200 and drawer.panel.winfo_height() == 500
    assert window.focus_get() is drawer.close_button
    window.geometry("600x400")
    pump(window, lambda: drawer.panel.winfo_height() == 400)
    assert drawer.panel.winfo_x() == 400
    drawer.close_button.event_generate("<Escape>")
    assert not drawer.is_open and closed == [1] and drawer._bindings == []
    pump(window, lambda: not drawer.panel.winfo_ismapped())
    assert not drawer.panel.winfo_ismapped() and window.focus_get() is entry


@pytest.mark.parametrize("side", ["left", "right", "top", "bottom"])
def test_the_drawer_rests_at_its_side(window: tk.Tk, side: str) -> None:
    drawer = Drawer(window, side=side, size=150, animated=False)
    drawer.open()
    window.update()
    panel = drawer.panel
    box = (panel.winfo_x(), panel.winfo_y(), panel.winfo_width(), panel.winfo_height())
    assert box == {"left": (0, 0, 150, 500), "right": (550, 0, 150, 500), "top": (0, 0, 700, 150), "bottom": (0, 350, 700, 150)}[side]


def test_a_click_outside_closes_and_the_button_that_opens_toggles(window: tk.Tk) -> None:
    drawer = Drawer(window, size=200, animated=False)
    button = tk.Button(window, text="Filters", command=drawer.toggle)
    button.place(x=0, y=0)
    window.update()

    def press(widget: tk.Misc) -> None:
        widget.event_generate("<Enter>")
        widget.event_generate("<ButtonPress-1>", x=5, y=5)
        widget.event_generate("<ButtonRelease-1>", x=5, y=5)
        window.update()

    press(button)
    assert drawer.is_open, "the click that opens it does not close it"
    press(drawer.body)
    assert drawer.is_open
    press(button)
    assert not drawer.is_open
    drawer.open()
    press(window)
    assert not drawer.is_open


def test_the_drawer_checks_its_arguments_and_may_be_destroyed_while_it_moves(window: tk.Tk) -> None:
    for options, word in (({"side": "middle"}, "side"), ({"size": 3}, "size")):
        with pytest.raises(ValueError, match=word):
            Drawer(window, **options)
    drawer = Drawer(window)
    drawer.open()
    assert drawer._job is not None
    drawer.destroy()
    assert drawer._job is None and not drawer.is_open and drawer._bindings == []
    drawer.open()
    drawer.close()
    window.update()


# -- command palette --------------------------------------------------------------------------------


def commands(ran: list[str]) -> list[Command]:
    rows = [("Open file", "folder", "Ctrl+O", "File"), ("Save all", "save", "", "File"), ("Toggle sidebar", "menu", "Ctrl+B", "View")]
    return [Command(name, lambda name=name: ran.append(name), icon, keys, group) for name, icon, keys, group in rows]


def test_fuzzy_prefers_word_starts_and_runs() -> None:
    assert fuzzy("xyz", "Open file") is None and fuzzy("", "Open") == (0.0, [])
    assert fuzzy("of", "Open file")[1] == [0, 5]
    assert fuzzy("fi", "Open file")[1] == [5, 6]
    assert fuzzy("to", "Toggle")[0] > fuzzy("to", "Switch to dark")[0] > fuzzy("to", "Restart now")[0] if fuzzy("to", "Restart now") else True
    assert fuzzy("sa", "Save all")[0] > fuzzy("sa", "Discard all")[0]


def test_the_palette_opens_with_its_key_finds_and_runs(window: tk.Tk) -> None:
    ran: list[str] = []
    palette = CommandPalette(window, commands(ran))
    text = tk.Text(window)
    text.insert("1.0", "keep this line")
    text.mark_set("insert", "1.4")
    text.pack()
    text.focus_force()
    window.update()
    text.event_generate("<Control-k>")
    window.update()
    assert palette.is_open and text.get("1.0", "end-1c") == "keep this line", "Tk's own Ctrl+K did not run"
    assert window.focus_get() is palette.entry and palette.panel.winfo_ismapped()
    assert [line[2] if isinstance(line[2], str) else line[2].name for line in palette.list.lines] == [
        "File", "Open file", "Save all", "View", "Toggle sidebar"]
    palette.variable.set("sa")
    assert palette.list.commands[0].name == "Save all"
    palette.entry.event_generate("<Return>")
    window.update()
    assert ran == ["Save all"] and not palette.is_open and window.focus_get() is text
    assert palette._bindings == []


def test_the_palette_moves_with_the_arrows_and_the_mouse(window: tk.Tk) -> None:
    ran: list[str] = []
    palette = CommandPalette(window, commands(ran))
    palette.open()
    window.update()
    for key in ("Down", "Down", "Down", "Up"):
        palette.entry.event_generate(f"<{key}>")
    palette.entry.event_generate("<Return>")
    assert ran == ["Toggle sidebar"], "Down goes round to the first, Up back to the last"
    palette.open()
    window.update()
    top, bottom = palette.list.lines[1][:2]
    click(palette.list, 40, (top + bottom) / 2)
    assert ran[-1] == "Open file"
    palette.open()
    window.update()
    palette.variable.set("qqq")
    palette.entry.event_generate("<Return>")
    assert palette.is_open and palette.list.commands == []
    palette.entry.event_generate("<Escape>")
    assert not palette.is_open


def test_the_palette_keeps_a_long_list_in_sight_and_closes_on_a_click_outside(window: tk.Tk) -> None:
    palette = CommandPalette(window, [Command(f"Command {n}", lambda: None) for n in range(50)])
    palette.open()
    window.update()
    assert palette.panel.winfo_y() + palette.panel.winfo_height() <= 500
    palette.entry.event_generate("<Up>")
    window.update()
    assert palette.list.active == 49 and palette.list.lines[49][1] - palette.list.scrolled <= palette.list.winfo_height()
    window.event_generate("<ButtonPress-1>", x=2, y=2)
    assert not palette.is_open


def test_the_palette_follows_the_mode_and_goes_with_its_window(window: tk.Tk) -> None:
    attached = theme.attach(window, {"mode": "light"})
    host = tk.Toplevel(window)
    host.geometry("500x400")
    palette = CommandPalette(host, commands([]))
    host.update()
    palette.open()
    attached.set_mode("dark")
    pump(window, seconds=0.1)
    assert palette.entry.cget("background") == attached.colour("surface")
    host.destroy()
    window.update()
    assert not palette.is_open
    for bad, word in (([Command("x", None)], "callback"), (["x"], "commands"), ([Command("x", print, icon="nonsense")], "icon")):  # type: ignore[arg-type]
        with pytest.raises(ValueError, match=word):
            CommandPalette(window, bad)


# -- pop-up menu --------------------------------------------------------------------------------------


def popup(window: tk.Tk, ran: list[Any]) -> tuple[PopupMenu, tk.Button, tk.BooleanVar]:
    button = tk.Button(window, text="Actions")
    button.place(x=20, y=20)
    flag = tk.BooleanVar(window, value=True)
    menu = PopupMenu(button, [
        MenuItem("Rename", lambda: ran.append("rename"), icon="edit", shortcut="F2"),
        MenuItem("Locked", lambda: ran.append("locked"), enabled=False),
        "-",
        ("Grid", lambda: ran.append(flag.get())),
        MenuItem("Share", items=[MenuItem("Mail", lambda: ran.append("mail")), MenuItem("Link", lambda: ran.append("link"))]),
        {"text": "Delete", "command": lambda: ran.append("delete"), "danger": True},
    ])
    menu.items[3].checked = flag
    button.configure(command=menu.open)
    window.update()
    return menu, button, flag


def send(menu: PopupMenu, *keys: str) -> None:
    for key in keys:
        menu._levels[0][1].event_generate(f"<{key}>")


def test_the_menu_opens_below_its_owner_and_a_second_press_closes_it(window: tk.Tk) -> None:
    menu, button, _ = popup(window, [])
    menu.open()
    window.update()
    shown = menu._levels[0][0]
    assert menu.is_open and shown.winfo_rootx() == button.winfo_rootx() and shown.winfo_rooty() > button.winfo_rooty() + button.winfo_height() - 1
    button.event_generate("<ButtonPress-1>", x=3, y=3)
    assert menu.is_open, "the owner decides"
    button.event_generate("<ButtonRelease-1>", x=3, y=3)
    button.invoke() if menu.is_open else None
    assert not menu.is_open
    menu.open()
    window.update()
    window.event_generate("<ButtonPress-1>", x=300, y=300)
    assert not menu.is_open and not menu._levels


def test_the_menu_works_from_the_keyboard(window: tk.Tk) -> None:
    ran: list[Any] = []
    menu, button, flag = popup(window, ran)
    button.focus_force()
    window.update()
    menu.open()
    window.update()
    send(menu, "Down", "Down", "Return")
    window.update()
    assert ran == [False] and flag.get() is False, "the disabled item is skipped and the variable is flipped first"
    assert window.focus_get() is button
    menu.open()
    window.update()
    send(menu, "Up", "Up", "Right", "Down", "Return")
    assert ran == [False, "link"] and not menu.is_open
    menu.open()
    window.update()
    send(menu, "s", "Right")
    assert len(menu._levels) == 2
    send(menu, "Left")
    assert len(menu._levels) == 1 and menu.is_open
    send(menu, "End", "space")
    assert ran[-1] == "delete"
    menu.open()
    window.update()
    send(menu, "Escape")
    assert not menu.is_open


def test_the_menu_works_with_the_mouse_and_opens_a_submenu_under_the_pointer(window: tk.Tk) -> None:
    ran: list[Any] = []
    menu, _, _ = popup(window, ran)
    menu.open()
    window.update()
    panel = menu._levels[0][1]
    tops = panel.tops()
    click(panel, 30, tops[1] + 5)
    click(panel, 30, tops[2] + 3)
    assert ran == [] and menu.is_open, "neither a disabled item nor a line does anything"
    panel.event_generate("<Motion>", x=30, y=tops[4] + 5)
    pump(window, lambda: len(menu._levels) == 2)
    below = menu._levels[1][1]
    assert below.winfo_rootx() >= panel.winfo_rootx() + panel.winfo_width()
    click(below, 30, below.tops()[0] + 5)
    assert ran == ["mail"] and not menu.is_open


def test_a_context_menu_stays_on_the_screen(window: tk.Tk) -> None:
    menu = PopupMenu(window, [(f"Item {n}", None) for n in range(100)])
    menu.attach(window)
    wide, high = window.winfo_screenwidth(), window.winfo_screenheight()
    window.event_generate("<Button-3>", x=5, y=5, rootx=wide - 3, rooty=high - 3)
    window.update()
    shown, panel = menu._levels[0]
    assert shown.winfo_rootx() + shown.winfo_width() <= wide and shown.winfo_rooty() + shown.winfo_height() <= high
    send(menu, "End")
    assert panel.active == 99 and panel.tops()[100] - panel.scrolled <= panel.winfo_height()
    window.event_generate("<ButtonPress-1>", x=5, y=5)
    assert not menu.is_open


def test_the_menu_goes_with_its_owner_and_stops_its_timer(window: tk.Tk) -> None:
    menu, button, _ = popup(window, [])
    menu.open()
    window.update()
    panel = menu._levels[0][1]
    panel.event_generate("<Motion>", x=30, y=panel.tops()[4] + 5)
    assert menu._timer is not None
    button.destroy()
    window.update()
    assert menu._timer is None and not menu.is_open
    menu.open_at(5, 5) if button.winfo_exists() else None


def test_bad_menu_items_are_named(window: tk.Tk) -> None:
    deep = MenuItem("a", items=[MenuItem("b", items=[MenuItem("c")])])
    for items, word in (([5], "items must hold"), ([MenuItem("a", icon="nonsense")], "icon"), ([deep], "one level")):
        with pytest.raises(ValueError, match=word):
            PopupMenu(window, items)
    with pytest.raises(ValueError, match="align"):
        PopupMenu(window, ["-"]).open(align="up")


# -- all of them ----------------------------------------------------------------------------------------


def test_everything_changes_with_the_appearance(window: tk.Tk) -> None:
    attached = theme.attach(window, {"mode": "light"})
    side, bar, drawer = Sidebar(window, entries(), value="home"), Toolbar(window), Drawer(window, animated=False)
    bar.add_button("copy", "Copy")
    steps, pager = Stepper(window), Pagination(window, 100)
    for widget in (side, bar, steps, pager):
        widget.pack()
    drawer.open()
    window.update()
    attached.set_mode("dark")
    pump(window, seconds=0.2)
    dark = attached.colour("surface")
    assert side.cget("background") == side.list.cget("background") == drawer.body.cget("background") == dark
    assert bar.cget("background") == steps.cget("background") == pager.cget("background") == attached.colour("window")


def test_the_colours_behind_a_panel_are_those_of_the_widgets_there(window: tk.Tk) -> None:
    window.configure(background="#111111")
    box = tk.Frame(window, background="#222222")
    box.place(x=100, y=100, width=100, height=100)
    tk.Label(box, background="#333333").place(x=50, y=0, width=100, height=100)
    window.update()
    areas = overlay.behind(window, window.winfo_rootx() + 90, window.winfo_rooty() + 90, 100, 50)
    assert areas[-2:] == [(10, 10, 100, 50, "#222222"), (60, 10, 100, 50, "#333333")]
    assert overlay.behind(window, window.winfo_rootx() + 90, window.winfo_rooty() + 90, 100, 50, [box])[-1][-1] == "#111111"


def test_a_tooltip_stands_beside_or_below_and_checks_its_side(window: tk.Tk) -> None:
    label = tk.Label(window, text="here")
    label.place(x=100, y=100)
    window.update()
    tip = tooltip.Tooltip(label, "help", side="right")
    tip.show()
    window.update()
    assert tip._tip.winfo_rootx() > label.winfo_rootx() + label.winfo_width()
    tip.hide()
    tip.side = "bottom"
    tip.show()
    window.update()
    assert tip._tip.winfo_rooty() > label.winfo_rooty() + label.winfo_height()
    label.destroy()
    assert tip._tip is None and tip._job is None
    with pytest.raises(ValueError, match="side"):
        tooltip.Tooltip(window, "x", side="over")
    assert look.colours(window)["text"]


def test_a_menu_closes_when_a_window_with_a_similar_name_takes_the_keyboard(window: tk.Tk) -> None:
    menu = PopupMenu(window, [("One", None)])
    menu.open_at(100, 100)
    top = menu._levels[0][0]
    other = tk.Toplevel(window, name=f"{top.winfo_name()}2")
    other.wait_visibility()
    other.focus_force()
    window.update()
    menu._focus_left()
    window.update()
    assert not menu.is_open
