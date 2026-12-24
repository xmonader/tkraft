"""CoolBar: the layout of its bands, dragging, the chevron menus, the keyboard, locking, saved layouts and the styles."""

import gc
import json
import tkinter as tk
import weakref
from collections.abc import Iterator
from typing import Any

import pytest

from tkraft import look, rebar, settings, theme
from tkraft.navigation import MenuItem, Toolbar
from tkraft.rebar import CoolBar, fit_row, slide
from tkraft.window import MenuBar

CLASSIC = ("win95", "beos")


@pytest.fixture
def window(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    errors: list[object] = []
    tk_root.report_callback_exception = lambda *error: errors.append(error)  # type: ignore[method-assign]
    tk_root.deiconify()
    tk_root.geometry("900x400+20+20")
    tk_root.update()
    yield tk_root
    assert errors == []


def settle(widget: tk.Misc) -> None:
    """Let the idle work and the short delay after which the bar looks at the sizes of its contents pass."""
    for _ in range(4):
        done = tk.BooleanVar(widget, False)
        widget.after(rebar.CHECK_MS + 5, done.set, True)
        widget.wait_variable(done)
        widget.update()


def tools(count: int, ran: list[str] | None = None) -> Any:
    def build(parent: tk.Misc) -> Toolbar:
        made = Toolbar(parent)
        for number in range(count):
            made.add_button("copy", f"Tool {number}", lambda number=number: ran.append(f"Tool {number}") if ran is not None else None)
        return made

    return build


def frame(width: int, height: int = 30) -> Any:
    return lambda parent: tk.Frame(parent, width=width, height=height)


def make(window: tk.Tk, **options: Any) -> CoolBar:
    """Two rows: a and b share the first one, c has the second."""
    bar = CoolBar(window, **options)
    bar.add("a", frame(200), title="Alpha", min_width=50)
    bar.add("b", frame(200), title="Beta", min_width=50)
    bar.add("c", frame(200), title="Gamma", min_width=50, new_row=True)
    bar.pack(fill="x")
    settle(window)
    return bar


def left(bar: CoolBar, name: str) -> int:
    return bar.band(name).winfo_x()


def wide(bar: CoolBar, name: str) -> int:
    return bar.band(name).winfo_width()


def drag(bar: CoolBar, name: str, dx: int, dy: int = 0, release: bool = True) -> None:
    grip = bar.band(name).grip
    x, y = grip.winfo_rootx() + 4, grip.winfo_rooty() + 8

    def send(sequence: str, to_x: int, to_y: int, **more: Any) -> None:
        grip.event_generate(sequence, x=to_x - grip.winfo_rootx(), y=to_y - grip.winfo_rooty(), rootx=to_x, rooty=to_y, **more)
        bar.update()

    send("<ButtonPress-1>", x, y)
    for part in (1, 2, 3):
        send("<B1-Motion>", x + dx * part // 3, y + dy * part // 3)
    if release:
        send("<ButtonRelease-1>", x + dx, y + dy)
        settle(bar)


def key(widget: tk.Misc, sequence: str) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate(sequence)
    settle(widget)


# -- the sizes of a row ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("wanted", "least", "room", "sizes"), [
    ([100, 100], [40, 40], 500, [100, 400]),  # the last band takes what is left
    ([100, 100, 100], [40, 40, 40], 250, [100, 100, 50]),  # the last band gives way first
    ([100, 100, 100], [40, 40, 40], 150, [70, 40, 40]),
    ([10, 100], [40, 40], 140, [40, 100]),  # never less than the minimum
    ([300], [40], 200, [200]),
    ([], [], 200, []),
])
def test_a_row_is_filled_exactly(wanted: list[int], least: list[int], room: int, sizes: list[int]) -> None:
    assert fit_row(wanted, least, room) == sizes


def test_a_row_narrower_than_its_minimums_keeps_every_band_in_reach() -> None:
    sizes = fit_row([100, 200, 100], [100, 200, 100], 41)
    assert sum(sizes) == 41 and min(sizes) >= 10
    assert fit_row([100, 100], [50, 50], 0) == [0, 0]
    assert fit_row([100, 100], [50, 50], -5) == [0, 0]


@pytest.mark.parametrize(("index", "to", "sizes"), [
    (1, 60, [60, 140, 100]),
    (1, 0, [40, 160, 100]),  # as far as the minimum of the band before it
    (2, 90, [50, 40, 210]),  # pushes the band before it, and that one the first
    (1, 150, [150, 50, 100]),
    (1, 999, [220, 40, 40]),  # pushes the band after it
    (0, 50, [100, 100, 100]),  # the first band has nothing before it
])
def test_moving_an_edge_pushes_the_neighbours(index: int, to: int, sizes: list[int]) -> None:
    assert slide([100, 100, 100], [40, 40, 40], index, to) == sizes


# -- the default state ----------------------------------------------------------------------------------


def test_bands_fill_their_rows(window: tk.Tk) -> None:
    bar = make(window)
    assert bar.rows() == [["a", "b"], ["c"]] and bar.names() == ["a", "b", "c"]
    assert bar.band("a").winfo_y() == bar.band("b").winfo_y() < bar.band("c").winfo_y()
    assert left(bar, "a") + wide(bar, "a") < left(bar, "b")
    assert left(bar, "b") + wide(bar, "b") == left(bar, "c") + wide(bar, "c") > 880
    assert bar.band("a").content.winfo_width() == 200
    assert bar.winfo_height() >= bar.band("c").winfo_y() + bar.band("c").winfo_height()
    assert not bar.locked and bar.state == "normal"


def test_a_narrow_window_and_back_keeps_the_widths(window: tk.Tk) -> None:
    bar = make(window)
    before = wide(bar, "a")
    window.geometry("200x400")
    settle(window)
    assert wide(bar, "a") < before
    assert left(bar, "b") + wide(bar, "b") <= 200
    window.geometry("900x400")
    settle(window)
    assert wide(bar, "a") == before


def test_a_band_follows_the_size_its_content_asks_for(window: tk.Tk) -> None:
    bar = CoolBar(window)
    bar.add("tools", tools(2))
    bar.add("other", frame(50))
    bar.pack(fill="x")
    settle(window)
    before = wide(bar, "tools")
    more = bar.band("tools").content.add_button("copy", "One more tool")
    settle(window)
    grown = wide(bar, "tools")
    assert grown > before
    more.destroy()
    settle(window)
    assert wide(bar, "tools") == before


def test_a_title_can_show_and_change(window: tk.Tk) -> None:
    bar = CoolBar(window)
    bar.add("a", frame(100), title="Address", show_title=True)
    bar.add("b", frame(100), title="Beta")
    bar.pack(fill="x")
    settle(window)
    band, before = bar.band("a"), wide(bar, "a")
    assert band.label.winfo_ismapped() and band.label.cget("text") == "Address"
    assert not bar.band("b").label.winfo_ismapped()
    band.title = "A much longer address"
    settle(window)
    assert wide(bar, "a") > before
    assert [item.text for item in bar.menu_entries()[:2]] == ["A much longer address", "Beta"]


# -- the mouse ------------------------------------------------------------------------------------------------


def test_dragging_a_gripper_moves_the_edge(window: tk.Tk) -> None:
    bar = make(window)
    first, start = wide(bar, "a"), left(bar, "b")
    drag(bar, "b", 90)
    assert (left(bar, "b"), wide(bar, "a")) == (start + 90, first + 90)
    drag(bar, "b", -120)
    assert left(bar, "b") == start - 30
    assert bar.rows() == [["a", "b"], ["c"]]


def test_a_small_movement_is_a_click(window: tk.Tk) -> None:
    bar = make(window)
    before = bar.layout()
    drag(bar, "b", 2)
    assert bar.layout() == before


def test_dragging_past_a_neighbour_changes_the_order(window: tk.Tk) -> None:
    bar = make(window)
    drag(bar, "b", -left(bar, "b"))
    assert bar.rows() == [["b", "a"], ["c"]] and left(bar, "b") < left(bar, "a")
    drag(bar, "b", 700)
    assert bar.rows() == [["a", "b"], ["c"]]


def test_dragging_to_another_row_and_to_new_rows(window: tk.Tk) -> None:
    bar = make(window)
    high = bar.band("a").winfo_height()
    tall = bar.winfo_height()
    drag(bar, "c", 600, -high)
    assert bar.rows() == [["a", "b", "c"]]
    assert abs(left(bar, "c") - 600) < 30 and bar.winfo_height() < tall
    drag(bar, "a", 0, 2 * high)
    assert bar.rows() == [["b", "c"], ["a"]]
    drag(bar, "c", 0, -2 * high)
    assert bar.rows() == [["c"], ["b"], ["a"]]


def test_escape_puts_everything_back(window: tk.Tk) -> None:
    bar, told = make(window), []
    before = bar.layout()
    bar.on_layout = lambda: told.append(1)
    entry = tk.Entry(window)
    entry.pack()
    entry.focus_force()
    window.update()
    tags = entry.bindtags()
    drag(bar, "b", 0, 200, release=False)
    assert bar.rows() == [["a"], ["c"], ["b"]]
    entry.event_generate("<Escape>")
    settle(window)
    assert bar.layout() == before and entry.bindtags() == tags and told == []
    bar.band("b").grip.event_generate("<ButtonRelease-1>")
    settle(window)
    assert bar.layout() == before


def test_a_double_click_switches_between_largest_and_smallest(window: tk.Tk) -> None:
    bar = make(window)
    grip = bar.band("a").grip

    def double(when: int) -> None:
        for part, sequence in enumerate(("<ButtonPress-1>", "<ButtonRelease-1>") * 2):
            grip.event_generate(sequence, x=3, y=9, time=when + 20 * part)
        settle(window)

    double(10_000)
    assert bar.band("b").content.winfo_width() == 50
    double(20_000)
    assert bar.band("a").content.winfo_width() == 50


def test_the_layout_is_reported_once_and_only_when_it_changed(window: tk.Tk) -> None:
    bar, told, heard = make(window), [], []
    bar.on_layout = lambda: told.append(bar.rows())
    bar.bind("<<LayoutChanged>>", lambda _event: heard.append(1))
    window.geometry("700x400")
    settle(window)
    assert told == [] and heard == []
    drag(bar, "c", 600, -40)
    assert told == [[["a", "b", "c"]]] and heard == [1]
    bar.hide("a")
    bar.move("b", 0, 1)
    bar.locked = True
    settle(window)
    assert told[1:] == [[["a", "b", "c"]]] and heard == [1, 1]


# -- the chevron -------------------------------------------------------------------------------------------------


def toolbar_bar(window: tk.Tk, ran: list[str]) -> CoolBar:
    bar = CoolBar(window)
    bar.add("tools", tools(5, ran))
    bar.pack(fill="x")
    settle(window)
    return bar


def test_the_chevron_of_a_toolbar_lists_the_buttons_that_are_cut_off(window: tk.Tk) -> None:
    ran: list[str] = []
    bar = toolbar_bar(window, ran)
    band = bar.band("tools")
    assert not band.chevron.winfo_ismapped() and not bar.open_overflow("tools")
    window.geometry("300x400")
    settle(window)
    assert band.chevron.winfo_ismapped() and band.chevron.icon == "chevron_right"
    assert band.chevron.winfo_rootx() + band.chevron.winfo_width() <= window.winfo_rootx() + 300
    names = [button.text for button in band.content.hidden]
    assert names and len(names) < 5
    band.chevron.event_generate("<ButtonPress-1>", x=5, y=5)
    band.chevron.event_generate("<ButtonRelease-1>", x=5, y=5)
    settle(window)
    menu = band.content.menu
    assert menu.is_open and [item.text for item in menu.items] == names
    menu.close()


def test_the_chevron_works_from_the_keyboard(window: tk.Tk) -> None:
    ran: list[str] = []
    bar = toolbar_bar(window, ran)
    window.geometry("300x400")
    settle(window)
    band = bar.band("tools")
    key(band.chevron, "<Down>")
    menu = band.content.menu
    assert menu.is_open
    menu._levels[0][1].event_generate("<Return>")
    settle(window)
    assert ran == [band.content.hidden[0].text] and not menu.is_open


def strip(parent: tk.Misc) -> tk.Frame:
    made = tk.Frame(parent)
    for number in range(6):
        tk.Button(made, text=f"Entry {number}", width=10).pack(side="left")
    return made


def test_another_widget_gives_its_own_entries(window: tk.Tk) -> None:
    ran: list[str] = []
    bar = CoolBar(window)

    def cut(width: int) -> list[MenuItem]:
        return [MenuItem(str(b.cget("text")), lambda b=b: ran.append(b.cget("text"))) for b in bar.band("strip").content.winfo_children()
                if b.winfo_x() + b.winfo_width() > width]

    bar.add("strip", strip, overflow=cut)
    bar.pack(fill="x")
    settle(window)
    band = bar.band("strip")
    assert not band.chevron.winfo_ismapped()
    window.geometry("300x400")
    settle(window)
    assert band.chevron.winfo_ismapped()
    assert band.content.winfo_width() == band.content.winfo_reqwidth() > band.body.winfo_width()
    key(band.chevron, "<Return>")
    texts = [item.text for item in band.menu.items]
    assert band.menu.is_open and texts[-1] == "Entry 5" and "Entry 0" not in texts
    band.menu._levels[0][1].event_generate("<End>")
    band.menu._levels[0][1].event_generate("<Return>")
    settle(window)
    assert ran == ["Entry 5"]


def test_a_part_that_is_cut_off_comes_into_view_with_the_keyboard(window: tk.Tk) -> None:
    bar = CoolBar(window)
    bar.add("strip", strip, overflow=lambda _width: [])
    bar.pack(fill="x")
    window.geometry("300x400")
    settle(window)
    band = bar.band("strip")
    last = band.content.winfo_children()[-1]
    last.focus_force()
    settle(window)
    assert last.winfo_rootx() + last.winfo_width() <= band.body.winfo_rootx() + band.body.winfo_width()
    window.focus_force()
    settle(window)
    assert band.content.winfo_x() == 0


def test_a_menu_bar_folds_its_own_titles(window: tk.Tk) -> None:
    bar = CoolBar(window)
    menus = bar.add("menu", MenuBar).content
    for name in ("&File", "&Edit", "&View", "&Tools", "&Window", "&Help"):
        menus.add_menu(name, [MenuItem("Entry")])
    bar.pack(fill="x")
    settle(window)
    assert menus.hidden == []
    window.geometry("200x400")
    settle(window)
    assert menus.hidden and not bar.band("menu").chevron.winfo_ismapped()
    window.geometry("900x400")
    bar.add("other", frame(100))
    settle(window)
    bar.toggle_width("other")
    settle(window)
    assert menus.winfo_width() == rebar.FOLDED and len(menus.hidden) == 6  # its minimum is the room for its dots


# -- the keyboard -------------------------------------------------------------------------------------------


def test_the_grippers_have_one_tab_stop_and_arrow_keys(window: tk.Tk) -> None:
    bar = make(window)
    grips = [bar.band(name).grip for name in "abc"]
    assert [int(grip.cget("takefocus")) for grip in grips] == [1, 0, 0]
    key(grips[0], "<Right>")
    assert window.focus_get() is grips[1]
    assert [int(grip.cget("takefocus")) for grip in grips] == [0, 1, 0]
    key(grips[1], "<End>")
    assert window.focus_get() is grips[2]


def test_a_band_moves_and_resizes_from_the_keyboard(window: tk.Tk) -> None:
    bar = make(window)
    grip = bar.band("b").grip
    start = left(bar, "b")
    key(grip, "<Control-Right>")
    assert left(bar, "b") > start
    key(grip, "<Control-Left>")
    assert left(bar, "b") == start
    key(grip, "<Shift-Left>")
    assert bar.rows() == [["b", "a"], ["c"]]
    key(grip, "<Shift-Right>")
    assert bar.rows() == [["a", "b"], ["c"]]
    key(grip, "<Shift-Down>")
    assert bar.rows() == [["a"], ["c", "b"]]
    key(grip, "<Shift-Down>")
    assert bar.rows() == [["a"], ["c"], ["b"]]
    key(grip, "<Shift-Down>")
    assert bar.rows() == [["a"], ["c"], ["b"]]
    key(grip, "<Shift-Up>")
    key(grip, "<Shift-Up>")
    key(grip, "<Shift-Up>")
    assert bar.rows() == [["b"], ["a"], ["c"]]


def test_enter_toggles_the_width(window: tk.Tk) -> None:
    bar = make(window)
    key(bar.band("a").grip, "<Return>")
    assert bar.band("b").content.winfo_width() == 50


# -- showing, hiding and locking ----------------------------------------------------------------------------


def test_hide_and_show_keep_the_place(window: tk.Tk) -> None:
    bar = make(window)
    bar.hide("a")
    settle(window)
    assert not bar.is_visible("a") and not bar.band("a").winfo_ismapped()
    assert wide(bar, "b") == wide(bar, "c") and bar.rows() == [["a", "b"], ["c"]]
    bar.show("a")
    settle(window)
    assert bar.is_visible("a") and left(bar, "a") < left(bar, "b")


def test_hiding_every_band_leaves_a_place_for_the_menu(window: tk.Tk) -> None:
    bar = make(window)
    for name in bar.names():
        bar.hide(name)
    settle(window)
    assert 12 < bar.winfo_height() < 20
    bar.event_generate("<ButtonPress-3>", x=3, y=3)
    settle(window)
    assert bar.menu.is_open
    bar.menu.close()


def test_the_context_menu_lists_the_bands(window: tk.Tk) -> None:
    bar = make(window)
    bar.hide("b")
    settle(window)
    content = bar.band("a").grip
    content.event_generate("<ButtonPress-3>", x=3, y=3)
    settle(window)
    assert bar.menu.is_open
    items = [item for item in bar.menu.items if item is not None]
    assert [(item.text, item.on) for item in items] == [("Alpha", True), ("Beta", False), ("Gamma", True), ("Lock the bands", False)]
    bar.menu._choose(bar.menu._levels[0][1], 1)
    settle(window)
    assert bar.is_visible("b")
    key(bar.band("a").grip, "<Shift-F10>")
    assert bar.menu.is_open
    bar.menu._choose(bar.menu._levels[0][1], 4)
    assert bar.locked


def test_the_menu_of_a_widget_in_a_band_is_left_alone(window: tk.Tk) -> None:
    bar = CoolBar(window)
    bar.add("find", lambda parent: tk.Entry(parent))
    bar.pack(fill="x")
    settle(window)
    bar.band("find").content.event_generate("<ButtonPress-3>", x=3, y=3)
    settle(window)
    assert not bar.menu.is_open


def test_a_locked_bar_has_no_grippers_and_does_not_move(window: tk.Tk) -> None:
    bar = make(window)
    content = bar.band("a").content.winfo_width()
    bar.locked = True
    settle(window)
    assert not any(bar.band(name).grip.winfo_ismapped() for name in "abc")
    assert bar.band("a").content.winfo_width() == content
    before = bar.layout()
    drag(bar, "b", 0, 200)
    key(bar.band("b").grip, "<Shift-Left>")
    assert bar.layout() == before
    bar.locked = False
    settle(window)
    assert bar.band("a").grip.winfo_ismapped()


def test_disabled_stops_the_bar_and_what_is_in_it(window: tk.Tk) -> None:
    ran: list[str] = []
    bar = make(window)
    tool = bar.add("t", tools(2, ran)).content
    menus = bar.add("m", MenuBar).content
    menu = menus.add_menu("File", [MenuItem("Entry")])
    first, second = tool.winfo_children()[1:3]
    second.configure(state="disabled")
    settle(window)
    bar.configure(state="disabled")
    settle(window)
    assert bar.cget("state") == "disabled" and not bar.enabled
    before = bar.layout()
    drag(bar, "b", 0, 200)
    key(bar.band("b").grip, "<Shift-Left>")
    bar.open_menu()
    first.invoke()
    assert bar.layout() == before and not bar.menu.is_open and ran == [] and not menu.enabled
    bar.configure(state="normal")
    settle(window)
    assert first.enabled and not second.enabled and menu.enabled
    drag(bar, "b", 90)
    assert bar.layout() != before


def click(button: tk.Misc) -> None:
    for sequence in ("<Enter>", "<ButtonPress-1>", "<ButtonRelease-1>"):
        button.event_generate(sequence, **({} if sequence == "<Enter>" else {"x": 5, "y": 5}))
    button.update()


def test_enabling_the_bar_keeps_what_the_program_disabled_meanwhile(window: tk.Tk) -> None:
    bar = CoolBar(window)
    bar.pack(fill="x")
    tool = bar.add("t", tools(3)).content
    entry = bar.add("e", tk.Entry).content
    other = bar.add("f", tk.Entry).content
    menu = bar.add("m", MenuBar).content.add_menu("File", [MenuItem("Entry")])
    first, second, third = tool.winfo_children()[1:4]
    third.set_enabled(False)
    settle(window)
    bar.configure(state="disabled")
    first.set_enabled(False)  # already disabled by the bar: still the wish of the program
    third.set_enabled(True)
    entry.configure(state="readonly")
    other["state"] = "disabled"
    menu.enabled = False
    assert not third.enabled and str(entry.cget("state")) == "disabled" and not menu.enabled
    bar.configure(state="normal")
    settle(window)
    assert (first.enabled, second.enabled, third.enabled, menu.enabled) == (False, True, True, False)
    assert (str(entry.cget("state")), str(other.cget("state"))) == ("readonly", "disabled")
    first.set_enabled(True)  # the controls are their own again
    entry.config(state="normal")
    menu.enabled = True
    assert first.enabled and str(entry.cget("state")) == "normal" and menu.enabled


def test_a_disabled_bar_holds_what_is_enabled_or_added_later(window: tk.Tk) -> None:
    ran: list[str] = []
    bar = CoolBar(window)
    bar.pack(fill="x")
    tool = bar.add("t", tools(2, ran)).content
    box = bar.add("box", frame(200)).content
    box.pack_propagate(False)
    settle(window)
    bar.configure(state="disabled")
    first = tool.winfo_children()[1]
    first.set_enabled(True)
    settle(window)
    click(first)
    assert ran == [] and not first.enabled
    late = tool.add_button("save", "Save", lambda: ran.append("Save"))
    entry = tk.Entry(box)
    entry.pack()
    settle(window)
    click(late)
    assert ran == [] and not late.enabled and str(entry.cget("state")) == "disabled"
    bar.configure(state="normal")
    settle(window)
    click(late)
    assert ran == ["Save"] and first.enabled and str(entry.cget("state")) == "normal"


def test_a_disabled_bar_keeps_the_dots_of_a_toolbar_off(window: tk.Tk) -> None:
    window.geometry("220x400")
    bar = CoolBar(window)
    bar.pack(fill="x")
    tool = bar.add("t", tools(12)).content
    settle(window)
    assert tool.more.winfo_ismapped()
    bar.configure(state="disabled")
    tool.add_button("save", "Save")  # it does not fit, so it is never shown on the bar
    settle(window)
    click(tool.more)
    assert not tool.menu.is_open and not tool.more.enabled
    bar.configure(state="normal")
    settle(window)
    assert tool.more.enabled


def test_a_very_long_title_leaves_room_for_the_bands(window: tk.Tk) -> None:
    bar = CoolBar(window)
    bar.pack(fill="x")
    bar.add("a", frame(100), title="x" * 400, show_title=True)
    bar.add("b", frame(100))
    settle(window)
    band = bar.band("a")
    assert band.body.winfo_ismapped() and bar.band("b").body.winfo_ismapped()
    assert band.content.winfo_width() == 100
    assert band.label.cget("text").endswith("\u2026") and band.title == "x" * 400
    assert bar.menu_entries()[0].text == "x" * 400


def test_hiding_a_band_takes_the_keyboard_out_of_it(window: tk.Tk) -> None:
    bar = make(window)
    entry = tk.Entry(bar.band("a").content)
    entry.pack()
    entry.focus_force()
    window.update()
    bar.hide("a")
    settle(window)
    assert window.focus_get() is window


def test_the_overflow_menu_is_asked_with_the_content_at_its_start(window: tk.Tk) -> None:
    offsets: list[int] = []

    def build(parent: tk.Misc) -> tk.Frame:
        made = tk.Frame(parent, width=600, height=30)
        tk.Entry(made).place(x=500, y=0, width=80)
        return made

    window.geometry("250x400")
    bar = CoolBar(window)
    bar.pack(fill="x")

    def cut_off(width: int) -> list[Any]:
        offsets.append(int(band.content.place_info()["x"]))  # the place is set before Tk moves anything
        return [MenuItem("More")]

    band = bar.add("a", build, overflow=cut_off)
    settle(window)
    band.content.winfo_children()[0].focus_force()
    settle(window)
    assert band.content.winfo_rootx() < band.body.winfo_rootx()
    assert bar.open_overflow("a")
    settle(window)
    assert offsets == [0]
    band.menu.close()


def test_a_saved_width_beyond_the_limit_is_left_out(window: tk.Tk) -> None:
    bar = make(window)
    bar.restore({"version": 1, "rows": [["a", "b"]], "widths": {"a": rebar.WIDEST, "b": rebar.WIDEST + 1}})
    assert bar.layout()["widths"] == {"a": rebar.WIDEST, "b": None, "c": None}


# -- saving -------------------------------------------------------------------------------------------------------


def test_a_layout_survives_json_and_a_new_bar(window: tk.Tk) -> None:
    bar = make(window)
    drag(bar, "b", 90)
    drag(bar, "c", 600, -40)
    bar.move("a", 1)
    bar.hide("a")
    settle(window)
    saved = json.loads(json.dumps(bar.layout()))
    widths = {name: wide(bar, name) for name in "bc"}
    bar.destroy()
    other = make(window)
    other.restore(saved)
    settle(window)
    assert other.layout() == saved and other.rows() == [["b", "c"], ["a"]]
    assert {name: wide(other, name) for name in "bc"} == widths and not other.is_visible("a")


def test_a_layout_fits_the_settings(window: tk.Tk, tmp_path: Any) -> None:
    bar = make(window)
    keys = [{"name": "bands", "type": "json", "default": None}]
    store = settings.Settings(window, app_name="t", keys=keys, folder=str(tmp_path), remember_window=False)
    store["bands"] = bar.layout()
    store.save()
    again = settings.Settings(window, app_name="t", keys=keys, folder=str(tmp_path), remember_window=False)
    bar.restore(again["bands"])
    assert bar.layout() == store["bands"]


def test_unknown_missing_and_damaged_parts_are_tolerated(window: tk.Tk) -> None:
    bar = make(window)
    bar.restore({"version": 1, "rows": [["ghost"], ["c", "c", 7, None], "x", ["ghost", "b"]], "widths": {"c": "wide", "b": True, "ghost": 9, "a": -4},
                 "hidden": ["ghost", "b", 3, []], "locked": "yes"})
    settle(window)
    assert bar.rows() == [["c"], ["b"], ["a"]]
    assert not bar.is_visible("b") and bar.is_visible("a") and not bar.locked
    assert bar.layout()["widths"] == {"a": None, "b": None, "c": None}
    bar.restore({"version": 1, "rows": [["a", "b"]], "widths": {"a": 10**9}})
    settle(window)
    assert bar.rows() == [["a", "b"], ["c"]]
    assert left(bar, "b") + wide(bar, "b") <= 900


@pytest.mark.parametrize("bad", [None, [], "x", {}, {"version": 1}, {"version": 2, "rows": []}, {"version": 1, "rows": "ab"}])
def test_what_is_no_layout_is_refused_and_changes_nothing(window: tk.Tk, bad: Any) -> None:
    bar = make(window)
    before = bar.layout()
    with pytest.raises(ValueError, match="layout"):
        bar.restore(bad)
    assert bar.layout() == before


# -- bad input -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("options", [{"orient": "vertical"}, {"side": "left"}, {"side": "right"}])
def test_a_vertical_bar_is_refused(window: tk.Tk, options: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="vertical"):
        CoolBar(window, **options)
    with pytest.raises(ValueError, match="side must be"):
        CoolBar(window, side="middle")
    assert window.winfo_children() == []


def test_bad_bands_are_refused_and_leave_nothing_behind(window: tk.Tk) -> None:
    bar = make(window)
    count = len(bar.winfo_children())
    for name in ("", None, "a", 3):
        with pytest.raises(ValueError, match="name"):
            bar.add(name, frame(10))  # type: ignore[arg-type]
    for options in ({"min_width": 0}, {"min_width": "5"}, {"ideal_width": -1}, {"min_width": 90, "ideal_width": 50}, {"overflow": 5}):
        with pytest.raises(ValueError, match="min_width|ideal_width|overflow"):
            bar.add("n", frame(10), **options)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="build_or_widget"):
        bar.add("n", tk.Frame(window))
    with pytest.raises(ValueError, match="build_or_widget"):
        bar.add("n", lambda _parent: None)
    with pytest.raises(ZeroDivisionError):
        bar.add("n", lambda _parent: 1 / 0)  # type: ignore[arg-type,return-value]
    assert len(bar.winfo_children()) == count and bar.names() == ["a", "b", "c"]
    for call in (bar.band, bar.hide, bar.show, bar.remove, bar.toggle_width, bar.open_overflow):
        with pytest.raises(ValueError, match="nothing"):
            call("nothing")
    with pytest.raises(ValueError, match="row"):
        bar.move("a", 9)
    with pytest.raises(ValueError, match="index"):
        bar.move("a", 1, 5)
    with pytest.raises(ValueError, match="state"):
        bar.configure(state="readonly")


def test_a_widget_made_in_the_body_is_accepted(window: tk.Tk) -> None:
    bar = CoolBar(window)
    label = tk.Label(bar.body("note"), text="Hello")
    band = bar.add("note", label)
    bar.pack(fill="x")
    settle(window)
    assert band.content is label and label.winfo_ismapped()


# -- when things go away ------------------------------------------------------------------------------------------


def test_a_band_goes_with_its_content(window: tk.Tk) -> None:
    bar = make(window)
    bar.band("a").content.destroy()
    settle(window)
    assert bar.names() == ["b", "c"] and len(bar.winfo_children()) == 3  # the line and two bands
    bar.remove("c")
    settle(window)
    assert bar.rows() == [["b"]]


@pytest.mark.parametrize("victim", ["a", "b"])
def test_a_band_destroyed_during_a_drag_ends_it(window: tk.Tk, victim: str) -> None:
    bar = make(window)
    entry = tk.Entry(window)
    entry.pack()
    entry.focus_force()
    window.update()
    tags = entry.bindtags()
    drag(bar, "b", 0, 200, release=False)
    bar.remove(victim)
    settle(window)
    assert victim not in bar.names() and entry.bindtags() == tags and bar._drag is None


def test_the_style_can_change_during_a_drag_and_with_the_menu_open(window: tk.Tk) -> None:
    theme.attach(window, {"style": "modern"})
    bar = make(window)
    bar.open_menu()
    settle(window)
    look.theme_of(window).set_style("win95")
    settle(window)
    bar.menu.close()
    drag(bar, "b", 0, 200, release=False)
    look.theme_of(window).set_style("beos")
    settle(window)
    bar.band("b").grip.event_generate("<ButtonRelease-1>")
    settle(window)
    assert bar.rows() == [["a"], ["c"], ["b"]]


def test_nothing_outlives_the_bar(window: tk.Tk) -> None:
    window.bind("<FocusIn>", lambda _event: None)
    sequences = ("<ButtonPress>", "<FocusIn>", "<Map>", "<Shift-F10>")
    before = [str(window.tk.call("bind", ".", sequence)).strip() for sequence in sequences]
    entry = tk.Entry(window)
    entry.pack()
    entry.focus_force()
    window.update()
    tags = entry.bindtags()
    bar = make(window)
    gone = weakref.ref(bar)
    drag(bar, "b", 0, 200, release=False)
    bar.destroy()
    del bar
    settle(window)
    assert [str(window.tk.call("bind", ".", sequence)).strip() for sequence in sequences] == before
    assert entry.bindtags() == tags
    gc.collect()
    assert gone() is None


def test_many_bands_stay_usable(window: tk.Tk) -> None:
    bar = CoolBar(window)
    for number in range(40):
        bar.add(f"band {number}", frame(100, 20))
    bar.pack(fill="x")
    settle(window)
    grips = [bar.band(name).grip for name in bar.names()]
    assert all(bar.band(name).winfo_ismapped() for name in bar.names())
    assert max(grip.winfo_rootx() for grip in grips) < window.winfo_rootx() + 900


# -- how it looks ---------------------------------------------------------------------------------------------------


def pixels(bar: CoolBar, widget: tk.Canvas) -> set[str]:
    return {str(widget.itemcget(item, "fill")) for item in widget.find_all() if widget.type(item) == "rectangle"}


@pytest.mark.parametrize("style", CLASSIC)
def test_a_classic_band_is_a_raised_grey_panel(window: tk.Tk, style: str) -> None:
    theme.attach(window, {"style": style})
    bar = make(window)
    band, palette = bar.band("a"), look.colours(window)
    assert band.backing.relief == "raised" and band.backing._look[0] == palette["window"]
    assert str(band.body.cget("background")) == palette["window"]
    assert str(band.content.cget("background")) == palette["window"]
    lines = len([item for item in band.grip.find_all() if band.grip.type(item) == "rectangle"])
    colours = pixels(bar, band.grip)
    if style == "win95":  # two lines, each light at the left and the top and dark at the right and the bottom
        assert colours == {"#ffffff", "#808080", palette["window"]} and lines == 6
    else:  # dots of a light and a dark pixel all the way down
        assert len(colours) == 2 and lines > 12
    drawn = band.grip.find_all()
    band.grip.event_generate("<Enter>")
    band.grip.redraw()
    assert pixels(bar, band.grip) == colours and len(band.grip.find_all()) == len(drawn)  # nothing lights up


def test_the_modern_band_follows_light_and_dark(window: tk.Tk) -> None:
    attached = theme.attach(window, {"style": "modern", "mode": "light"})
    bar = make(window)
    band = bar.band("a")
    light = look.colours(window)["surface"]
    assert band.backing._look[0] == light == str(band.content.cget("background"))
    attached.set_mode("dark")
    settle(window)
    dark = look.colours(window)["surface"]
    assert dark != light and band.backing._look[0] == dark == str(band.content.cget("background"))


@pytest.mark.parametrize("style", ("modern", *CLASSIC))
def test_the_gripper_shows_the_keyboard(window: tk.Tk, style: str) -> None:
    theme.attach(window, {"style": style})
    bar = make(window)
    grip = bar.band("a").grip
    assert not grip.find_withtag("ring")
    grip.focus_force()
    settle(window)
    assert grip.find_withtag("ring")
