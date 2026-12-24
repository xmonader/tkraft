"""ListView: four views of one list of items, choice with the mouse and the keys, headings, renaming and check boxes."""

from __future__ import annotations

import tkinter as tk
from decimal import Decimal
from fractions import Fraction
from tkinter import ttk
from typing import Any

import pytest

from tkraft import look, paint, theme
from tkraft.listview import VIEWS, ListView

_CLOCK = iter(range(1_000, 10**9, 5_000))
SHIFT, CTRL = 0x1, 0x4
COLUMNS = ({"key": "size", "heading": "Size", "width": 90, "anchor": "e"}, {"key": "kind", "heading": "Kind", "width": 120})


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("600x400+0+0")
    tk_root.update()
    return tk_root


def make(screen: tk.Tk, count: int = 20, **options: Any) -> ListView:
    items = options.pop("items", [{"text": f"Item {n:03}", "values": {"size": (n * 7) % 20, "kind": "file"}} for n in range(count)])
    options.setdefault("columns", COLUMNS)
    view = ListView(screen, items=items, **options)
    view.pack(fill="both", expand=True)
    screen.update()
    return view


def key(view: ListView, keysym: str, state: int = 0, time: int | None = None) -> None:
    view.canvas.focus_force()
    view.update()
    view.canvas.event_generate("<KeyPress>", keysym=keysym, state=state, time=next(_CLOCK) if time is None else time)
    view.update()


def centre(view: ListView, index: int) -> tuple[int, int]:
    left, top, right, bottom = view.label_box(index)
    return (left + min(right, left + 40)) // 2, (top + bottom) // 2


def mouse(view: ListView, sequence: str, x: int, y: int, state: int = 0, time: int | None = None) -> None:
    view.canvas.event_generate(sequence, x=x, y=y, state=state, time=next(_CLOCK) if time is None else time)
    view.update()


def click(view: ListView, index: int, state: int = 0, time: int | None = None) -> None:
    x, y = centre(view, index)
    stamp = next(_CLOCK) if time is None else time
    mouse(view, "<ButtonPress-1>", x, y, state, stamp)
    mouse(view, "<ButtonRelease-1>", x, y, state | 0x100, stamp + 20)


def drag(view: ListView, start: tuple[int, int], end: tuple[int, int], state: int = 0) -> None:
    mouse(view, "<ButtonPress-1>", *start, state)
    mouse(view, "<B1-Motion>", *end, state | 0x100)
    mouse(view, "<ButtonRelease-1>", *end, state | 0x100)


def wait(screen: tk.Tk, milliseconds: int) -> None:
    done = tk.BooleanVar(screen)
    screen.after(milliseconds, done.set, True)
    screen.wait_variable(done)
    screen.update()


def texts(view: ListView) -> list[str]:
    return [view.canvas.itemcget(i, "text") for i in view.canvas.find_all() if view.canvas.type(i) == "text"]


def fills(view: ListView, tag: str) -> list[str]:
    return [view.canvas.itemcget(i, "fill") for i in view.canvas.find_withtag(tag) if view.canvas.type(i) == "rectangle"]


def forget_pictures(root: tk.Tk) -> Any:
    """Empty the cache of ``paint``, so that what it holds afterwards is what was asked for since."""
    paint.box(root, 2, 2, 0, "#000000")
    cache = root.__dict__["_tkrad_paint"]
    cache.clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    return cache


# -- defaults, views and drawing ---------------------------------------------------------------------------------------


def test_a_new_view_shows_large_icons_with_nothing_chosen(screen: tk.Tk) -> None:
    view = make(screen, 3)
    assert view.view == "large" and view.value == [] and view.cursor == -1 and view.state == "normal" and view.checked == []
    assert texts(view) == ["Item 000", "Item 001", "Item 002"]
    assert [item["text"] for item in view.items] == texts(view)


def test_each_view_lays_the_items_out_in_its_own_way(screen: tk.Tk) -> None:
    view = make(screen)
    places = {}
    for name in VIEWS:
        view.view = name
        screen.update()
        places[name] = [view.bbox(i)[:2] for i in range(8)]
    for name in ("large", "small"):
        assert places[name][1][1] == places[name][0][1] and places[name][1][0] > places[name][0][0], name
    assert len({y for _x, y in places["large"]}) < len(places["large"])
    for name in ("list", "details"):
        assert len({x for x, _y in places[name]}) == 1 and len({y for _x, y in places[name]}) == 8, name
    assert "Size" in texts(view) and "Kind" in texts(view) and "file" in texts(view)
    view.view = "large"
    screen.update()
    assert "Size" not in texts(view) and "file" not in texts(view)


def test_only_the_items_in_view_are_drawn_however_many_there_are(screen: tk.Tk) -> None:
    view = make(screen, 100_000)
    for name in VIEWS:
        view.view = name
        screen.update()
        for where in (0, 50_000, 99_999):
            view.see(where)
            assert 0 < len(view.canvas.find_all()) < 800, (name, where)
            assert view.canvas.find_withtag(f"item{where}"), (name, where)


def test_choice_focus_and_scroll_position_survive_a_change_of_view(screen: tk.Tk) -> None:
    view = make(screen, 500, view="list")
    view.value = [3, 201]
    view.scroll_to(200)
    first = view.first_visible
    assert first == 200
    for name in ("large", "details", "small", "list"):
        view.view = name
        screen.update()
        assert view.value == [3, 201] and view.cursor == 3, name
        assert view.canvas.find_withtag("item200"), name
    assert view.first_visible == first


def test_the_focus_item_that_was_in_view_stays_in_view(screen: tk.Tk) -> None:
    view = make(screen, 500, view="large")
    view.select(17)
    view.view = "details"
    screen.update()
    left, top, right, bottom = view.bbox(17)
    assert 0 <= top and bottom <= view.canvas.winfo_height()


@pytest.mark.parametrize(("options", "error"), [
    ({"view": "tiles"}, ValueError), ({"selectmode": "multi"}, ValueError), ({"state": "off"}, ValueError), ({"icon_size": 0}, ValueError),
    ({"tile_width": True}, ValueError), ({"items": [3]}, TypeError), ({"items": [{"text": "a", "icon": "no-such-icon"}]}, ValueError),
    ({"items": [{"txt": "a"}]}, ValueError), ({"items": [{"text": "a", "values": {"nope": 1}}]}, ValueError),
    ({"items": [{"text": "a", "values": [1, 2, 3]}]}, ValueError), ({"items": [{"text": "a", "image": 5}]}, TypeError),
    ({"columns": [{"key": "text"}]}, ValueError), ({"columns": ["a", "a"]}, ValueError), ({"columns": [{"key": "a", "width": -1}]}, ValueError),
    ({"columns": [{"key": "a", "anchor": "up"}]}, ValueError), ({"colour": "red"}, TypeError),
])
def test_bad_arguments_are_refused(screen: tk.Tk, options: dict[str, Any], error: type[Exception]) -> None:
    with pytest.raises(error):
        ListView(screen, **options)


def test_bad_values_from_the_program_are_refused(screen: tk.Tk) -> None:
    view = make(screen, 3)
    for bad in ([3], [-1], ["1"], [True]):
        with pytest.raises(ValueError):
            view.value = bad
    with pytest.raises(ValueError):
        view.view = "icons"
    with pytest.raises(ValueError):
        view.sort("colour")
    with pytest.raises(ValueError):
        view.set_checked(9, True)
    assert view.value == [] and view.view == "large"


def test_pictures_icons_and_missing_files(screen: tk.Tk, tmp_path: Any) -> None:
    picture = tk.PhotoImage(master=screen, width=96, height=96)
    picture.put("#ff0000", to=(0, 0, 96, 96))
    view = make(screen, items=[{"text": "a", "image": picture}, {"text": "b", "icon": "check"}, {"text": "c", "image": str(tmp_path / "gone.png")}], icon_size=48)
    shown = [view.canvas.itemcget(i, "image") for i in view.canvas.find_withtag("picture")]
    assert len(shown) == 3 and len(set(shown)) == 3
    assert int(screen.tk.call("image", "width", shown[0])) == 48


# -- the mouse ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", VIEWS)
def test_click_ctrl_click_and_shift_click_choose(screen: tk.Tk, name: str) -> None:
    view = make(screen, view=name)
    events = []
    view.bind("<<Changed>>", lambda _e: events.append(view.value))
    click(view, 1)
    assert view.value == [1] and view.cursor == 1
    click(view, 3, CTRL)
    assert view.value == [1, 3]
    click(view, 3, CTRL)
    assert view.value == [1]
    click(view, 1)
    click(view, 4, SHIFT)
    assert view.value == [1, 2, 3, 4]
    click(view, 6, CTRL)
    click(view, 8, CTRL | SHIFT)
    assert view.value == [1, 2, 3, 4, 6, 7, 8]
    assert events[-1] == view.value and events[0] == [1]


def test_browse_keeps_one_and_none_chooses_nothing(screen: tk.Tk) -> None:
    view = make(screen, selectmode="browse")
    click(view, 1)
    click(view, 3, CTRL)
    assert view.value == [3]
    key(view, "a", CTRL)
    assert view.value == [3]
    view.destroy()
    view = make(screen, selectmode="none")
    click(view, 1)
    assert view.value == [] and view.cursor == 1


def test_a_click_on_nothing_clears_the_choice(screen: tk.Tk) -> None:
    view = make(screen, 3)
    click(view, 1)
    mouse(view, "<ButtonPress-1>", 5, view.canvas.winfo_height() - 5)
    assert view.value == []


@pytest.mark.parametrize("name", ["large", "small"])
def test_a_rubber_band_chooses_what_it_touches_in_the_icon_views(screen: tk.Tk, name: str) -> None:
    view = make(screen, 6, view=name)
    start = (view.canvas.winfo_width() - 3, view.canvas.winfo_height() - 3)
    end = centre(view, 1)
    mouse(view, "<ButtonPress-1>", *start)
    mouse(view, "<B1-Motion>", *end, 0x100)
    assert view.canvas.find_withtag("band")
    mouse(view, "<ButtonRelease-1>", *end, 0x100)
    assert not view.canvas.find_withtag("band")
    assert 1 in view.value and 0 not in view.value
    view.value = [0]
    drag(view, start, end, CTRL)
    assert 0 in view.value and 1 in view.value


def test_there_is_no_rubber_band_in_the_list(screen: tk.Tk) -> None:
    view = make(screen, 3, view="list")
    mouse(view, "<ButtonPress-1>", 30, view.canvas.winfo_height() - 3)
    mouse(view, "<B1-Motion>", 30, 3, 0x100)
    assert not view.canvas.find_withtag("band") and view.value == []


def test_a_band_dragged_past_the_edge_scrolls(screen: tk.Tk) -> None:
    view = make(screen, 400, view="small")
    start = (view.canvas.winfo_width() - 3, 3)
    mouse(view, "<ButtonPress-1>", *start)
    mouse(view, "<B1-Motion>", 3, view.canvas.winfo_height() + 40, 0x100)
    wait(screen, 300)
    mouse(view, "<ButtonRelease-1>", 3, view.canvas.winfo_height() + 40, 0x100)
    assert view.first_visible > 0 and len(view.value) > 30


def test_a_double_click_activates(screen: tk.Tk) -> None:
    view = make(screen)
    got: list[int] = []
    view.on_activate = got.append
    view.bind("<<Activated>>", lambda _e: got.append(-view.cursor))
    click(view, 2, time=10_000_000)
    click(view, 2, time=10_000_100)
    assert got == [2, -2] and view.value == [2]


# -- the keyboard ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["large", "small"])
def test_the_arrows_move_over_a_grid(screen: tk.Tk, name: str) -> None:
    view = make(screen, view=name)
    cols = view.columns_shown
    assert cols > 1
    key(view, "Right")
    assert view.value == [0]
    key(view, "Right")
    key(view, "Down")
    assert view.value == [1 + cols]
    key(view, "Up")
    key(view, "Left")
    assert view.value == [0]
    key(view, "Up")
    key(view, "Left")
    assert view.value == [0]


@pytest.mark.parametrize("name", ["list", "details"])
def test_the_arrows_move_down_a_column(screen: tk.Tk, name: str) -> None:
    view = make(screen, view=name)
    key(view, "Down")
    key(view, "Down")
    assert view.value == [1]
    key(view, "Right")
    assert view.value == [1]
    key(view, "Down", SHIFT)
    key(view, "Down", SHIFT)
    assert view.value == [1, 2, 3]
    key(view, "Down", CTRL)
    assert view.value == [1, 2, 3] and view.cursor == 4
    key(view, "space")
    assert view.value == [1, 2, 3, 4]


def test_home_end_page_and_select_all(screen: tk.Tk) -> None:
    view = make(screen, 200, view="list")
    key(view, "End")
    assert view.value == [199] and view.canvas.find_withtag("item199")
    key(view, "Home")
    assert view.value == [0] and view.first_visible == 0
    key(view, "Next")
    page = view.cursor
    assert 3 < page < 30
    key(view, "Prior")
    assert view.cursor == 0
    key(view, "a", CTRL)
    assert view.value == list(range(200))
    key(view, "Escape")
    assert view.value == []


def test_typing_jumps_to_an_item(screen: tk.Tk) -> None:
    view = make(screen, items=["Apple", "Banana", "Blueberry", "Cherry", "Blue moon"])
    key(view, "b", time=1_000)
    assert view.value == [1]
    key(view, "l", time=1_200)
    assert view.value == [2]
    key(view, "u", time=1_300)
    key(view, "e", time=1_400)
    key(view, "space", time=1_500)
    key(view, "m", time=1_600)
    assert view.value == [4]
    key(view, "b", time=9_000)
    assert view.value == [1], "after a pause a new word starts, after the focus item and round to the top"
    key(view, "b", time=9_100)
    assert view.value == [2], "the same letter again goes to the next one"
    key(view, "z", time=20_000)
    assert view.value == [2]


def test_enter_activates_the_focus_item(screen: tk.Tk) -> None:
    view = make(screen)
    got: list[int] = []
    view.on_activate = got.append
    key(view, "Return")
    assert got == []
    key(view, "Down")
    key(view, "Return")
    assert got == [view.cursor]


# -- details: headings -------------------------------------------------------------------------------------------------


def heading(view: ListView, column: str) -> tuple[int, int]:
    left, right = view.column_span(column)
    return (left + right) // 2, 10


def test_a_click_on_a_heading_sorts_and_a_second_one_turns_it(screen: tk.Tk) -> None:
    view = make(screen, 6, view="details")
    view.value = [2]
    for expected in (False, True):
        x, y = heading(view, "size")
        mouse(view, "<ButtonPress-1>", x, y)
        mouse(view, "<ButtonRelease-1>", x, y, 0x100)
        sizes = [view.items[i]["values"]["size"] for i in view.order]
        assert view.sort_state == ("size", expected) and sizes == sorted(sizes, reverse=expected)
        assert view.value == [2] and view.cursor == 2
    assert view.bbox(view.order[0])[1] < view.bbox(view.order[1])[1]
    view.view = "list"
    screen.update()
    assert view.bbox(view.order[0])[1] < view.bbox(view.order[1])[1], "the order stays in the other views"
    view.sort(None)
    assert view.order == list(range(6))


def test_missing_values_sort_last_both_ways(screen: tk.Tk) -> None:
    view = make(screen, items=[{"text": "b", "values": {"size": None}}, {"text": "c", "values": {"size": 2}}, {"text": "A", "values": {"size": 10}}])
    view.sort("size")
    assert view.order == [1, 2, 0]
    view.sort("size", descending=True)
    assert view.order == [2, 1, 0]
    view.sort("text")
    assert view.order == [2, 0, 1]


def test_shift_click_follows_the_order_on_screen(screen: tk.Tk) -> None:
    view = make(screen, items=["d", "a", "c", "b"], view="list")
    view.sort("text")
    click(view, 1)
    click(view, 2, SHIFT)
    assert view.value == [1, 2, 3]


def test_dragging_a_divider_resizes_the_column(screen: tk.Tk) -> None:
    view = make(screen, 6, view="details")
    before = view.column_widths["size"]
    edge = view.column_span("size")[1]
    drag(view, (edge, 10), (edge + 40, 10))
    assert view.column_widths["size"] == before + 40 and view.sort_state is None
    edge = view.column_span("size")[1]
    drag(view, (edge, 10), (edge - 900, 10))
    assert view.column_widths["size"] == look.px(view, 32)


def test_wide_columns_scroll_sideways(screen: tk.Tk) -> None:
    view = make(screen, 6, view="details", name_width=900)
    assert view.hbar.winfo_ismapped()
    before = view.column_span("text")[0]
    key(view, "Right")
    assert view.column_span("text")[0] < before
    view.view = "list"
    screen.update()
    assert not view.hbar.winfo_ismapped()


def test_the_keyboard_sorts_and_resizes_columns(screen: tk.Tk) -> None:
    view = make(screen, 6, view="details")
    key(view, "Right", CTRL)
    key(view, "Right", CTRL)
    key(view, "Return", CTRL)
    assert view.sort_state == ("size", False)
    before = view.column_widths["size"]
    key(view, "Right", CTRL | SHIFT)
    assert view.column_widths["size"] > before
    key(view, "Left", CTRL | SHIFT)
    key(view, "Left", CTRL | SHIFT)
    assert view.column_widths["size"] < before


# -- renaming ----------------------------------------------------------------------------------------------------------


def enter(view: ListView, text: str, keysym: str = "Return") -> None:
    assert view.editor is not None
    view.editor.delete(0, "end")
    view.editor.insert(0, text)
    view.editor.focus_force()
    view.update()
    view.editor.event_generate(f"<KeyPress-{keysym}>")
    view.update()


@pytest.mark.parametrize("name", VIEWS)
def test_f2_renames_in_place(screen: tk.Tk, name: str) -> None:
    view = make(screen, view=name, renamable=True)
    done = []
    view.bind("<<Renamed>>", lambda _e: done.append(view.renamed))
    click(view, 2)
    key(view, "F2")
    assert view.editor is not None and view.editor.get() == "Item 002"
    enter(view, "Report")
    assert view.editor is None and view.items[2]["text"] == "Report" and done == [(2, "Item 002")] and "Report" in texts(view)


def test_escape_drops_a_rename_and_the_program_may_refuse_one(screen: tk.Tk) -> None:
    asked = []

    def judge(index: int, text: str) -> str | bool:
        asked.append((index, text))
        return "That name is taken" if text == "taken" else text != "no"

    view = make(screen, renamable=True, on_rename=judge)
    click(view, 0)
    key(view, "F2")
    enter(view, "gone", "Escape")
    assert view.editor is None and view.items[0]["text"] == "Item 000" and asked == []
    key(view, "F2")
    for bad, message in (("taken", "That name is taken"), ("no", "That name is not accepted"), ("   ", "A name is needed")):
        enter(view, bad)
        assert view.editor is not None and view.error == message and view.items[0]["text"] == "Item 000"
    enter(view, "fine")
    assert view.editor is None and view.items[0]["text"] == "fine" and view.error == ""
    assert asked == [(0, "taken"), (0, "no"), (0, "fine")]


def test_leaving_the_editor_keeps_a_good_name(screen: tk.Tk) -> None:
    view = make(screen, renamable=True)
    view.begin_rename(1)
    view.update()
    assert view.editor is not None
    view.editor.delete(0, "end")
    view.editor.insert(0, "Left")
    view.canvas.focus_force()
    screen.update()
    assert view.editor is None and view.items[1]["text"] == "Left"


def test_a_slow_second_click_renames_and_a_double_click_does_not(screen: tk.Tk) -> None:
    view = make(screen, renamable=True)
    view.canvas.focus_force()
    screen.update()
    click(view, 1, time=20_000_000)
    wait(screen, 700)
    assert view.editor is None, "the first click only chooses"
    click(view, 1, time=20_003_000)
    assert view.editor is None
    wait(screen, 700)
    assert view.editor is not None
    view.end_rename(False)
    view.canvas.focus_force()
    screen.update()
    click(view, 1, time=20_010_000)
    click(view, 1, time=20_010_100)
    wait(screen, 700)
    assert view.editor is None


def test_nothing_is_renamed_unless_asked_for(screen: tk.Tk) -> None:
    view = make(screen)
    click(view, 0)
    key(view, "F2")
    assert view.editor is None and view.begin_rename(0) is False


# -- check boxes -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", VIEWS)
def test_check_boxes_toggle_by_mouse_and_space(screen: tk.Tk, name: str) -> None:
    view = make(screen, view=name, checkboxes=True)
    got: list[list[int]] = []
    view.bind("<<Checked>>", lambda _e: got.append(view.checked))
    left, top, right, bottom = view.check_box(2)
    mouse(view, "<ButtonPress-1>", (left + right) // 2, (top + bottom) // 2)
    assert view.checked == [2] and view.value == [] and got == [[2]]
    click(view, 4)
    click(view, 5, SHIFT)
    key(view, "space")
    assert view.checked == [2, 4, 5] and view.value == [4, 5]
    key(view, "space")
    assert view.checked == [2]


def test_checked_items_are_given_and_set(screen: tk.Tk) -> None:
    view = make(screen, items=[{"text": "a", "checked": True}, "b"], checkboxes=True)
    assert view.checked == [0] and view.items[0]["checked"] is True
    view.checked = [1]
    assert view.checked == [1]
    plain = ListView(screen, items=["a"])
    with pytest.raises(ValueError):
        plain.set_checked(0, True)


# -- variable, watchers, disabled --------------------------------------------------------------------------------------


def test_the_variable_and_the_view_follow_each_other(screen: tk.Tk) -> None:
    chosen = tk.StringVar(screen, "1 3")
    view = make(screen, variable=chosen)
    seen: list[list[int]] = []
    view.on_change = seen.append
    assert view.value == [1, 3]
    click(view, 5)
    assert chosen.get() == "5" and seen == [[5]]
    chosen.set("2 4")
    screen.update()
    assert view.value == [2, 4]
    chosen.set("nonsense")
    screen.update()
    assert view.value == [2, 4] and chosen.get() == "2 4"
    view.items = ["a"]
    assert chosen.get() == ""


def test_an_int_variable_holds_the_one_chosen_item(screen: tk.Tk) -> None:
    chosen = tk.IntVar(screen, -1)
    view = make(screen, variable=chosen, selectmode="browse")
    click(view, 3)
    assert chosen.get() == 3
    chosen.set(1)
    screen.update()
    assert view.value == [1]
    chosen.set(-1)
    screen.update()
    assert view.value == []
    with pytest.raises(ValueError):
        ListView(screen, items=["a"], variable=tk.IntVar(screen, 0), selectmode="extended")
    with pytest.raises(ValueError):
        ListView(screen, items=["a"], variable=tk.StringVar(screen, "7"))


def test_disabled_ignores_the_mouse_and_the_keys(screen: tk.Tk) -> None:
    view = make(screen, view="details", state="disabled", checkboxes=True, renamable=True)
    click(view, 1)
    key(view, "Down")
    key(view, "F2")
    x, y = heading(view, "size")
    mouse(view, "<ButtonPress-1>", x, y)
    mouse(view, "<ButtonRelease-1>", x, y, 0x100)
    left, top, right, bottom = view.check_box(0)
    mouse(view, "<ButtonPress-1>", (left + right) // 2, (top + bottom) // 2)
    assert view.value == [] and view.cursor == -1 and view.sort_state is None and view.checked == [] and view.editor is None
    assert int(view.canvas.cget("takefocus")) == 0 and view.cget("state") == "disabled"
    ink = view.canvas.itemcget(view.canvas.find_withtag("label")[0], "fill")
    assert ink == look.colours(view)["text_disabled"]
    view.configure(state="normal")
    screen.update()
    click(view, 1)
    assert view.value == [1] and int(view.canvas.cget("takefocus")) == 1


# -- styles ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("style", ["win95", "beos"])
def test_classic_styles_use_a_sunken_white_box_flat_selection_and_no_hover(screen: tk.Tk, style: str) -> None:
    theme.attach(screen, {"style": style})
    palette = look.colours(screen)
    forget_pictures(screen)
    view = make(screen, view="list", checkboxes=True)
    assert view._backing.relief == "sunken" and view.canvas.cget("background") == palette["surface"] == "#ffffff"
    view.canvas.focus_force()
    view.value = [1]
    screen.update()
    fill, ink = look.chosen(view, palette, True)
    assert fills(view, "back") == [fill]
    label = [i for i in view.canvas.find_withtag("item1") if "label" in view.canvas.gettags(i)][0]
    assert view.canvas.itemcget(label, "fill") == ink
    ring = view.canvas.find_withtag("focus")
    assert [view.canvas.itemcget(i, "outline") for i in ring] == [look.style_colour(view, "focus", palette["accent"])]
    before = len(view.canvas.find_all())
    mouse(view, "<Motion>", *centre(view, 3))
    assert len(view.canvas.find_all()) == before and fills(view, "back") == [fill]
    boxes = {(k[4], k[-3]) for k in screen.__dict__["_tkrad_paint"] if k[0] == "box"}
    assert (palette["surface"], "sunken") in boxes and all(f != palette["accent_soft"] for f, _r in boxes)
    other = tk.Entry(screen)
    other.pack()
    other.focus_force()
    screen.update()
    assert fills(view, "back") == [look.chosen(view, palette, False)[0]] and not view.canvas.find_withtag("focus")


@pytest.mark.parametrize("style", ["win95", "beos"])
def test_classic_headings_are_raised_buttons_that_go_down_while_held(screen: tk.Tk, style: str) -> None:
    theme.attach(screen, {"style": style})
    palette = look.colours(screen)
    view = make(screen, view="details")
    cache = forget_pictures(screen)
    view.redraw()
    assert {(k[4], k[-3]) for k in cache if k[0] == "box"} == {(palette["window"], "raised")}
    forget_pictures(screen)
    mouse(view, "<ButtonPress-1>", *heading(view, "size"))
    assert (palette["window"], "pressed") in {(k[4], k[-3]) for k in cache if k[0] == "box"}


def test_the_modern_style_tints_the_choice_and_lights_the_row_under_the_pointer(screen: tk.Tk) -> None:
    theme.attach(screen)
    palette = look.colours(screen)
    view = make(screen, view="list")
    cache = forget_pictures(screen)
    view.value = [1]
    mouse(view, "<Motion>", *centre(view, 3))
    found = {k[4] for k in cache if k[0] == "box"}
    assert palette["accent_soft"] in found and palette["hover"] in found
    assert view.canvas.find_withtag("item3") and view.canvas.find_withtag("back")


def test_a_change_of_style_redraws_the_view(screen: tk.Tk) -> None:
    kit = theme.attach(screen)
    view = make(screen, view="list")
    view.value = [0]
    kit.set_style("win95")
    screen.update()
    screen.update()
    assert fills(view, "back") == [look.chosen(view, kit.palette(), False)[0]] or fills(view, "back") == [look.chosen(view, kit.palette(), True)[0]]


def test_scrolling_away_from_a_refused_name_drops_it(screen: tk.Tk) -> None:
    view = make(screen, 200, view="list", renamable=True, on_rename=lambda _i, _t: False)
    view.begin_rename(0)
    view.update()
    assert view.editor is not None
    view.editor.delete(0, "end")
    view.editor.insert(0, "bad")
    view.scroll_to(100)
    screen.update()
    assert view.editor is None and view.items[0]["text"] == "Item 000" and view.error == ""


# -- reviewed defects --------------------------------------------------------------------------------------------------


@pytest.fixture
def errors(screen: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What Tk callbacks raise: it would only be printed."""
    found: list[str] = []
    monkeypatch.setattr(screen, "report_callback_exception", lambda _kind, error, _trace: found.append(f"{type(error).__name__}: {error}"))
    return found


def press_again(view: ListView, x: int, y: int) -> None:
    """The second press of a double click; the first is at 20_000_000."""
    mouse(view, "<ButtonPress-1>", x, y, time=20_000_100)


def press_once(view: ListView, x: int, y: int) -> None:
    mouse(view, "<ButtonPress-1>", x, y, time=20_000_000)
    mouse(view, "<ButtonRelease-1>", x, y, 0x100, 20_000_020)


def test_the_choice_box_reaches_the_edge_of_a_view_scrolled_sideways(screen: tk.Tk) -> None:
    view = make(screen, 1, view="details", columns=[{"key": "k", "width": 900}], items=["a"])
    view.value = [0]
    view.update()
    room = view.canvas.winfo_width()
    assert view.canvas.bbox("back")[2] == room
    for _ in range(4):
        view.canvas.event_generate("<Button-5>", state=SHIFT, x=10, y=60)
        view.update()
        assert view.column_span("text")[0] < 0 and view.canvas.bbox("back")[2] == room


@pytest.mark.parametrize("by", ["on_change", "value", "rename", "refused", "renamed", "press_while_renaming", "begin_rename", "double", "band"])
def test_a_callback_may_destroy_the_view(screen: tk.Tk, errors: list[str], by: str) -> None:
    view = make(screen, view="small" if by == "band" else "list", renamable=True, count=3)
    activated: list[int] = []
    if by == "on_change":
        view.on_change = lambda _value: view.destroy()
        mouse(view, "<ButtonPress-1>", *centre(view, 1))
    elif by == "value":
        view.on_change = lambda _value: view.destroy()
        view.value = [1]
    elif by == "band":
        view.on_change = lambda _value: view.destroy()
        mouse(view, "<ButtonPress-1>", view.canvas.winfo_width() - 5, view.canvas.winfo_height() - 5)
        mouse(view, "<B1-Motion>", 5, -5, 0x100)
        wait(screen, 120)
    elif by == "double":
        x, y = centre(view, 1)
        press_once(view, x, y)
        view.value = []
        view.on_change = lambda _value: view.destroy()
        view.on_activate = activated.append
        press_again(view, x, y)
    else:
        if by == "refused":
            view.on_rename = lambda _index, _text: view.destroy() or False
        elif by == "renamed":
            view.bind("<<Renamed>>", lambda _e: view.destroy())
        else:
            view.on_rename = lambda _index, _text: view.destroy()
        view.begin_rename(0)
        view.update()
        assert view.editor is not None
        if by == "press_while_renaming":
            view.editor.insert(0, "x")
            mouse(view, "<ButtonPress-1>", *centre(view, 2))
        elif by == "begin_rename":
            view.editor.insert(0, "x")
            assert view.begin_rename(2) is False
        else:
            enter(view, "Report")
    screen.update()
    assert not view.winfo_exists() and errors == [] and activated == []


@pytest.mark.parametrize(("items", "mode"), [([], "browse"), (["a"], "none")])
def test_a_new_int_variable_is_taken_as_no_choice_where_it_cannot_hold(screen: tk.Tk, items: list[str], mode: str) -> None:
    variable = tk.IntVar(screen)
    view = ListView(screen, items=items, selectmode=mode, variable=variable)
    assert view.value == [] and variable.get() == -1


def test_a_refused_construction_leaves_no_widget_behind(screen: tk.Tk) -> None:
    before = screen.winfo_children()
    with pytest.raises(ValueError, match="not in the view"):
        ListView(screen, items=["a"], selectmode="browse", variable=tk.IntVar(screen, value=7))
    assert screen.winfo_children() == before


@pytest.mark.parametrize("name", ["list", "details", "small"])
def test_line_breaks_do_not_draw_over_other_rows(screen: tk.Tk, name: str) -> None:
    view = make(screen, view=name, columns=["k"], items=[{"text": "a\nb\nc\nd", "values": ["e\nf\ng\nh"]}, "second"])
    top, bottom = view.bbox(0)[1], view.bbox(0)[3]
    for item in view.canvas.find_withtag("item0"):
        if view.canvas.type(item) == "text":
            _x0, y0, _x1, y1 = view.canvas.bbox(item)
            assert top <= y0 and y1 <= bottom, view.canvas.itemcget(item, "text")
    assert view.items[0]["text"] == "a\nb\nc\nd"


def test_a_double_click_survives_the_items_being_replaced_by_the_choice(screen: tk.Tk, errors: list[str]) -> None:
    view = make(screen, view="list", items=["a", "b", "c"])
    activated: list[int] = []
    view.on_activate = activated.append
    view.on_change = lambda value: value and setattr(view, "items", ["x", "y", "z"] if view.items[0]["text"] == "a" else ["only"])
    x, y = centre(view, 2)
    press_once(view, x, y)
    press_again(view, x, y)
    assert view.cursor == -1 and activated == []
    key(view, "Down")
    assert errors == []


def test_begin_rename_copes_with_a_list_shortened_by_the_rename_before(screen: tk.Tk) -> None:
    view = make(screen, view="list", renamable=True, items=["a", "b", "c"])
    view.bind("<<Renamed>>", lambda _e: setattr(view, "items", ["only"]))
    view.begin_rename(0)
    view.update()
    assert view.editor is not None
    view.editor.insert(0, "x")
    assert view.begin_rename(2) is False and view.editor is None


def test_decimals_and_fractions_sort_by_size(screen: tk.Tk) -> None:
    given = [Decimal(9), Decimal(10), Decimal("NaN"), Decimal(100), Fraction(5, 2), Decimal("sNaN"), 3.5, Decimal(2)]
    view = make(screen, columns=["price"], items=[{"text": str(x), "values": [x]} for x in given])
    view.sort("price")
    assert [view.items[i]["text"] for i in view.order] == ["2", "5/2", "3.5", "9", "10", "100", "NaN", "sNaN"]


def test_a_rename_keeps_a_list_sorted_by_name_in_order(screen: tk.Tk) -> None:
    view = make(screen, view="details", renamable=True, items=["a", "b", "c"])
    view.sort("text")
    view.begin_rename(0)
    view.update()
    enter(view, "z")
    assert view.order == [1, 2, 0] and view.bbox(0)[1] > view.bbox(2)[1]


def test_a_click_that_ends_a_rename_chooses_the_row_that_was_clicked(screen: tk.Tk) -> None:
    view = make(screen, view="list", renamable=True, items=["a", "b", "c"])
    activated: list[int] = []
    view.on_activate = activated.append
    view.sort("text")
    view.begin_rename(0)
    view.update()
    assert view.editor is not None
    view.editor.delete(0, "end")
    view.editor.insert(0, "z")
    x, y = centre(view, 2)
    press_once(view, x, y)
    assert view.value == [2] and view.order == [1, 2, 0]
    press_again(view, x, y)
    assert view.value == [2] and activated == [2]


def test_a_change_of_style_recolours_an_open_editor(screen: tk.Tk) -> None:
    kit = theme.attach(screen)
    kit.set_mode("dark")
    view = make(screen, view="list", renamable=True, on_rename=lambda _i, _t: False)
    view.begin_rename(0)
    view.update()
    assert view.editor is not None
    enter(view, "bad")
    kit.set_style("win95")
    screen.update()
    screen.update()
    assert view.editor is not None
    palette, styles = view.palette(), ttk.Style(screen)
    style = view.editor.cget("style")
    assert styles.lookup(style, "fieldbackground") == palette["surface"] and styles.lookup(style, "foreground") == palette["text"]
    message = [w for w in view.canvas.winfo_children() if isinstance(w, tk.Label)]
    assert [w.cget("background") for w in message] == [palette["danger"]]


@pytest.mark.parametrize("renaming", [False, True])
def test_a_change_of_style_keeps_the_focus_item_in_view(screen: tk.Tk, renaming: bool) -> None:
    kit = theme.attach(screen)
    view = make(screen, 50, view="list", renamable=True)
    view.canvas.focus_force()
    key(view, "End")
    if renaming:
        view.begin_rename(49)
        view.update()
    assert view.bbox(49)[3] <= view.canvas.winfo_height()
    kit.set_style("win95")
    screen.update()
    screen.update()
    assert view.bbox(49)[3] <= view.canvas.winfo_height()
    assert (view.editor is not None) is renaming


@pytest.mark.parametrize("checkboxes", [False, True])
def test_a_narrow_name_column_draws_nothing_over_the_next(screen: tk.Tk, checkboxes: bool) -> None:
    view = make(screen, view="details", columns=["k"], items=["name"], name_width=32, checkboxes=checkboxes)
    edge = view.column_span("text")[1]
    for item in view.canvas.find_withtag("item0"):
        if {"picture", "label"} & set(view.canvas.gettags(item)):
            assert view.canvas.bbox(item)[2] <= edge + 1, view.canvas.gettags(item)
