"""DataGrid columns: frozen, hidden, moved by mouse and menu, fitted, saved as a layout; and the export of the rows."""

from __future__ import annotations

import csv
import datetime
import io
import json
import os
import tkinter as tk
from tkinter import font as tkfont

import pytest

from tkraft import grid_export, theme
from tkraft.grid import DataGrid
from tkraft.model import Column, Model, TableModel

KEYS = ["id", "name", "team", "paid", "qty", "note", "city", "land"]
COLUMNS = [
    {"key": "id", "heading": "Id", "type": "int"},
    {"key": "name", "heading": "Name"},
    {"key": "team", "heading": "Team"},
    {"key": "paid", "heading": "Paid", "type": "bool"},
    {"key": "qty", "heading": "Quantity", "type": "int"},
    {"key": "note", "heading": "Note", "width": 220},
    {"key": "city", "heading": "City of delivery"},
    {"key": "land", "heading": "Country of delivery"},
]
_CLOCK = iter(range(1_000, 10**9, 5_000))


def rows_of(count: int) -> list[tuple]:
    return [(n, f"name {n}", ("red", "green")[n % 2], n % 2 == 0, n * 2, f"note {n}", "Oslo", "Norway") for n in range(count)]


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("600x400+0+0")
    tk_root.errors = []
    tk_root.report_callback_exception = lambda *error: tk_root.errors.append(error[1])
    tk_root.update()
    yield tk_root
    assert tk_root.errors == []


def grid_of(screen: tk.Tk, count: int = 100, **options) -> DataGrid:
    grid = DataGrid(screen, model=TableModel(COLUMNS, rows_of(count)), **options)
    grid.pack(fill="both", expand=True)
    screen.update()
    return grid


def heading_x(grid: DataGrid, key: str) -> tuple[tk.Misc, int, int]:
    """The tree with a column, and the sides of the column in it."""
    for tree, spans in ((grid.frozen_tree, grid._frozen_spans()), (grid.tree, grid._spans())):
        for name, left, width in spans:
            if name == key:
                return tree, left, left + width
    raise AssertionError(f"{key} does not show")


def send(tree: tk.Misc, sequence: str, x: int, y: int = 8, **more) -> None:
    more.setdefault("time", next(_CLOCK))
    tree.event_generate(sequence, x=x, y=y, rootx=tree.winfo_rootx() + x, rooty=tree.winfo_rooty() + y, **more)


def drag(tree: tk.Misc, start: int, end: int, release: bool = True) -> None:
    send(tree, "<Button-1>", start)
    for step in range(1, 5):
        send(tree, "<B1-Motion>", start + (end - start) * step // 4, state=0x100)
    if release:
        send(tree, "<ButtonRelease-1>", end, state=0x100)
    tree.update()


def double(tree: tk.Misc, x: int, y: int = 8) -> None:
    start = next(_CLOCK)
    for moment in (start, start + 50):
        send(tree, "<Button-1>", x, y, time=moment)
        send(tree, "<ButtonRelease-1>", x, y, time=moment + 10, state=0x100)
    tree.update()


def press_key(grid: DataGrid, keysym: str, state: int = 0) -> None:
    grid.tree.focus_force()
    grid.update()
    grid.tree.event_generate("<KeyPress>", keysym=keysym, state=state)
    grid.update()


def shown(tree: tk.Misc) -> list[str]:
    return [str(key) for key in tree.tk.splitlist(tree.cget("displaycolumns"))]


def menu_texts(grid: DataGrid) -> dict[str, object]:
    return {item.text: item for item in grid._popup.items if item is not None}


# -- frozen columns -------------------------------------------------------------------------------------------------


def test_a_plain_grid_has_no_second_tree(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    assert grid.frozen_tree is None and grid.frozen == 0 and shown(grid.tree) == KEYS


def test_frozen_columns_stay_while_the_others_scroll(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=2)
    assert shown(grid.frozen_tree) == ["id", "name"] and shown(grid.tree) == KEYS[2:]
    before = grid.frozen_tree.winfo_rootx(), grid._frozen_spans()
    left = grid._spans()[0][1]
    grid.tree.xview_moveto(0.4)
    screen.update()
    assert grid._spans()[0][1] < left and (grid.frozen_tree.winfo_rootx(), grid._frozen_spans()) == before
    assert grid.frozen_tree.winfo_rootx() + grid.frozen_tree.winfo_width() == grid.tree.winfo_rootx()
    assert grid._frozen_edge.winfo_ismapped() and grid.hbar.winfo_rootx() >= grid.tree.winfo_rootx()


def test_both_trees_show_the_same_rows_at_the_same_height(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=1, filter_row=True, zebra=True)
    for first in (0, 37, 10**6):
        grid.scroll_to(first)
        screen.update()
        assert grid.tree.get_children("") == grid.frozen_tree.get_children("")
        for iid in grid.tree.get_children(""):
            assert grid.tree.item(iid, "values") == grid.frozen_tree.item(iid, "values")
            assert grid.tree.bbox(iid)[1::2] == grid.frozen_tree.bbox(iid)[1::2]
        assert set(grid.tree.tag_has("odd")) == set(grid.frozen_tree.tag_has("odd")) != set()
    grid.set_filter_text("name", "name 1")
    screen.update()
    assert grid.tree.get_children("") == grid.frozen_tree.get_children("")


def test_hover_selection_and_focus_are_the_same_in_both_trees(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=1, selectmode="extended")
    y = grid.tree.bbox("g3")[1] + 5
    for tree in (grid.frozen_tree, grid.tree):
        send(tree, "<Motion>", 5, y)
        assert grid.tree.tag_has("hover") == grid.frozen_tree.tag_has("hover") == ("g3",)
        send(tree, "<Leave>", 5, y)
        assert grid.tree.tag_has("hover") == grid.frozen_tree.tag_has("hover") == ()
    send(grid.frozen_tree, "<Button-1>", 5, y)
    send(grid.tree, "<Button-1>", 5, grid.tree.bbox("g5")[1] + 5, state=0x4)
    screen.update()
    assert grid.selection == [3, 5]
    assert set(grid.tree.selection()) == set(grid.frozen_tree.selection()) == {"g3", "g5"}
    assert grid.tree.focus() == grid.frozen_tree.focus() == "g5"
    press_key(grid, "Down")
    assert grid.selection == [6] and grid.frozen_tree.selection() == ("g6",) and "focus" in grid.frozen_tree.state()


def test_the_wheel_over_a_frozen_column_scrolls_the_grid(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=1)
    grid.frozen_tree.event_generate("<Button-5>", x=5, y=80)
    assert grid.first_visible == 3


def test_a_click_on_a_frozen_heading_sorts(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=2)
    tree, left, right = heading_x(grid, "id")
    for wanted in (("id", False), ("id", True), None):
        send(tree, "<Button-1>", (left + right) // 2)
        send(tree, "<ButtonRelease-1>", (left + right) // 2, state=0x100)
        screen.update()
        assert grid.view.sort_state == wanted
    assert screen.focus_get() is grid.tree or screen.focus_get() is None


def test_a_cell_in_a_frozen_column_is_edited_there_and_its_message_is_not_cut(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=2, editable=True)
    grid.on_validate = lambda row, key, value: "A name that is far too long to fit into this column" if value == "x" else ""
    box = grid.frozen_tree.bbox("g2", "name")
    double(grid.frozen_tree, box[0] + 10, box[1] + 5)
    editor = grid.editor
    assert editor is not None and editor.column.key == "name"
    assert editor.widget.winfo_rootx() == grid.frozen_tree.winfo_rootx() + box[0]
    assert editor.widget.winfo_rooty() == grid.frozen_tree.winfo_rooty() + box[1]
    editor.widget.delete(0, "end")
    editor.widget.insert(0, "x")
    editor.widget.event_generate("<Return>")
    screen.update()
    message = editor._message
    assert message.winfo_width() > grid.frozen_tree.winfo_width() - box[0] and message.winfo_viewable()
    assert message.winfo_rootx() + message.winfo_width() <= grid.winfo_rootx() + grid.winfo_width()
    editor.widget.insert(0, "good ")
    editor.widget.event_generate("<Tab>")
    screen.update()
    assert grid.model.value(2, "name") == "good x" and grid.editor.column.key == "team"  # Tab goes on in the other tree


def test_check_boxes_work_in_a_frozen_column(screen: tk.Tk) -> None:
    grid = grid_of(screen, 4, editable=True)
    grid.move_column("paid", 0)
    grid.frozen = 1
    screen.update()
    labels = [label for label in grid._frozen_checks._labels if label.winfo_ismapped()]
    assert len(labels) == 4 and not [label for label in grid._checks._labels if label.winfo_ismapped()]
    labels[1].event_generate("<Button-1>", x=5, y=5, time=next(_CLOCK))
    screen.update()
    assert grid.model.value(1, "paid") is True and grid.selection == [1]


def test_the_filter_boxes_and_totals_go_with_their_column(screen: tk.Tk) -> None:
    grid = grid_of(screen, filter_row=True, footer=[{"key": "id", "function": "count"}, {"key": "qty", "function": "sum"}])
    entry = grid._filter_entries["id"]
    entry.focus_force()
    entry.insert(0, "12")
    grid._apply_filters()
    grid.frozen = 2
    screen.update()
    for key in ("id", "name"):
        assert str(grid._filter_boxes[key]).startswith(str(grid.frozen_tree)) and grid._filter_boxes[key].winfo_viewable()
    assert grid._filter_entries["id"].get() == "12" and screen.focus_get() is grid._filter_entries["id"]
    assert grid.row_count == 1 and grid._total_labels["id"].cget("text") == "1"
    assert grid._total_labels["id"].winfo_rootx() == grid.frozen_tree.winfo_rootx()
    grid.tree.xview_moveto(0.2)
    screen.update()
    tree, left, _right = heading_x(grid, "qty")
    assert grid._total_labels["qty"].winfo_rootx() == tree.winfo_rootx() + left
    assert grid._total_labels["id"].winfo_rootx() == grid.frozen_tree.winfo_rootx()


def test_frozen_takes_a_number_a_key_or_a_list_and_refuses_the_rest(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.frozen = "team"
    assert grid.frozen == 3
    grid.frozen = ["qty", "id"]
    assert grid.frozen == 2 and grid.visible_columns[:3] == ["qty", "id", "name"]
    grid.frozen = 0
    screen.update()
    assert not grid.frozen_tree.winfo_ismapped() and shown(grid.tree) == grid.visible_columns
    for wrong in (-1, 9, "nothing", ["id", "id"], ["nothing"], 1.5, True):
        with pytest.raises(ValueError, match="frozen"):
            grid.frozen = wrong
    grid.hide_column("id")
    with pytest.raises(ValueError, match="'id', which is hidden"):
        grid.frozen = "id"
    with pytest.raises(ValueError, match="frozen"):
        DataGrid(screen, model=TableModel(COLUMNS, []), frozen=20)


def test_one_column_always_scrolls_and_a_narrow_grid_freezes_fewer(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=8)
    screen.geometry("1600x400")
    screen.update()
    assert grid._frozen_keys == KEYS[:7] and shown(grid.tree) == ["land"]
    screen.geometry("260x400")
    screen.update()
    assert 0 < len(grid._frozen_keys) < 4 and grid.tree.winfo_width() >= 60 and grid.frozen == 8
    screen.geometry("60x400")
    screen.update()
    assert grid._frozen_keys == []
    screen.geometry("1600x400")
    screen.update()
    assert grid._frozen_keys == KEYS[:7]


def test_the_frozen_tree_follows_the_model_the_theme_and_the_state(screen: tk.Tk) -> None:
    look = theme.attach(screen, {"mode": "light"})
    grid = grid_of(screen, 3, frozen=1)
    grid.model.append((9, "new", "red", True, 1, "", "", ""))
    screen.update()
    assert grid.frozen_tree.set("g3", "id") == "9"
    grid.model.remove(0, 2)
    screen.update()
    assert len(grid.frozen_tree.get_children("")) == 2
    look.set_mode("dark") if hasattr(look, "set_mode") else setattr(look, "mode", "dark")
    screen.update()
    assert str(grid.frozen_tree.cget("style")) == str(grid.tree.cget("style"))
    grid.set_enabled(False)
    assert "disabled" in grid.frozen_tree.state()
    grid.model = TableModel(["a", "b", "c"], [(1, 2, 3)])
    screen.update()
    assert grid.frozen == 0 and shown(grid.tree) == ["a", "b", "c"]
    grid.frozen = 1
    screen.update()
    assert grid.frozen_tree.set("g0", "a") == "1"


def test_a_frozen_column_is_made_wider_by_its_border(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=2)
    tree, _left, right = heading_x(grid, "name")
    before = grid._width_of("name")
    drag(tree, right - 1, right + 39)
    screen.update()
    assert grid._width_of("name") == before + 40 and grid.view.sort_state is None and grid.column_order == KEYS
    assert tree.winfo_width() == grid._frozen_width() and tree.winfo_rootx() + tree.winfo_width() == grid.tree.winfo_rootx()


# -- hiding and showing -----------------------------------------------------------------------------------------------


def test_a_hidden_column_comes_back_to_its_place(screen: tk.Tk) -> None:
    grid = grid_of(screen, filter_row=True, footer=[{"key": "qty", "function": "sum"}])
    grid.hide_column("qty")
    grid.hide_column("qty")
    screen.update()
    assert grid.visible_columns == shown(grid.tree) == [key for key in KEYS if key != "qty"] and grid.column_order == KEYS
    assert "qty" not in grid._filter_boxes and "qty" not in grid._total_labels
    assert not grid.edit(0, "qty")
    grid.show_column("qty")
    screen.update()
    assert grid.visible_columns == KEYS and grid._total_labels["qty"].cget("text") == "9900" and grid.tree.set("g1", "qty") == "2"


def test_hiding_a_column_removes_the_filter_typed_in_it(screen: tk.Tk) -> None:
    grid = grid_of(screen, filter_row=True)
    grid.set_filter_text("team", "red")
    assert grid.row_count == 50
    grid.hide_column("team")
    assert grid.row_count == 100 and grid.view.text_filters == {}


def test_the_last_visible_column_cannot_be_hidden(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    for key in KEYS[1:]:
        grid.hide_column(key)
    with pytest.raises(ValueError, match="'id', the last visible column"):
        grid.hide_column("id")
    grid.open_column_menu("id")
    assert not menu_texts(grid)["Hide this column"].enabled
    for call in (grid.hide_column, grid.show_column, grid.fit_column):
        with pytest.raises(ValueError, match="'nothing'"):
            call("nothing")


def test_a_double_click_in_a_grid_with_hidden_columns_edits_what_is_under_it(screen: tk.Tk) -> None:
    grid = grid_of(screen, editable=True)
    grid.hide_column("id")
    grid.move_column("team", 0)
    screen.update()
    box = grid.tree.bbox("g1", "name")
    double(grid.tree, box[0] + 20, box[1] + 5)
    assert grid.editor.column.key == "name"


# -- the menu -----------------------------------------------------------------------------------------------------------


def test_the_menu_of_a_heading_acts_on_its_column(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    tree, left, right = heading_x(grid, "team")

    def choose(text: str) -> None:
        send(tree, "<Button-3>", (left + right) // 2)
        screen.update()
        assert grid._popup.is_open
        grid._popup.close()
        menu_texts(grid)[text].command()
        screen.update()

    choose("Sort descending")
    assert grid.view.sort_state == ("team", True) and menu_texts(grid)["Sort descending"].checked is False
    choose("Freeze up to here")
    assert grid.frozen == 3
    grid.frozen = 0
    screen.update()
    choose("Group by this column")
    assert grid.groups == ("team",)
    choose("Stop grouping by this column")
    assert grid.groups == ()
    choose("Move left")
    assert grid.visible_columns[:3] == ["id", "team", "name"]
    grid.move_column("team", 2)
    screen.update()
    choose("Hide this column")
    assert "team" not in grid.visible_columns
    grid.open_column_menu("id")
    columns = {item.text: item for item in menu_texts(grid)["Columns"].items}
    assert columns["Team"].checked is False and columns["Name"].checked is True
    columns["Team"].command()
    assert grid.visible_columns == KEYS


def test_the_menu_can_be_turned_off_and_leaves_the_rows_to_the_program(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    heard = []
    grid.tree.bind("<Button-3>", lambda event: heard.append(event.y), add="+")
    send(grid.tree, "<Button-3>", 20, 8)
    assert heard == [] and grid._popup.is_open
    grid._popup.close()
    send(grid.tree, "<Button-3>", 20, 90)
    assert heard == [90] and not grid._popup.is_open
    grid.column_menu = False
    send(grid.tree, "<Button-3>", 20, 8)
    press_key(grid, "Menu")
    assert heard == [90, 8] and not grid._popup.is_open


def test_the_keyboard_chooses_a_column_and_opens_its_menu(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=1)
    for _ in range(3):
        press_key(grid, "Right", 0x4)
    assert grid._column_hint == "team" and grid._column_mark.winfo_ismapped()
    left = heading_x(grid, "team")[1]
    assert grid._column_mark.winfo_rootx() == grid.tree.winfo_rootx() + left
    for _ in range(10):
        press_key(grid, "Right", 0x4)
    assert grid._column_hint == "land" and grid._spans()[-1][1] + grid._spans()[-1][2] <= grid.tree.winfo_width()  # it scrolled into sight
    press_key(grid, "Down", 0x8)
    assert grid._popup.is_open and grid.selection == []
    menu_texts(grid)["Move left"].command()
    screen.update()
    assert grid.visible_columns[-2:] == ["land", "city"]
    grid._popup.close()
    send(grid.tree, "<Button-1>", 10, 90)
    assert not grid._column_mark.winfo_manager()


# -- moving -----------------------------------------------------------------------------------------------------------------


def test_dragging_a_heading_moves_the_column_and_does_not_sort(screen: tk.Tk) -> None:
    screen.geometry("1100x400")
    grid = grid_of(screen)
    tree, left, right = heading_x(grid, "name")
    _tree, start, end = heading_x(grid, "qty")
    drag(tree, (left + right) // 2, end - 4, release=False)
    mark = grid._drag.mark
    assert mark.winfo_ismapped() and abs(mark.winfo_x() + mark.winfo_width() // 2 - tree.winfo_x() - end) <= 2
    assert mark.winfo_height() == tree.winfo_height() and grid._drag.ghost.cget("text") == "Name"
    send(tree, "<ButtonRelease-1>", end - 4, state=0x100)
    screen.update()
    assert grid.visible_columns == ["id", "team", "paid", "qty", "name", "note", "city", "land"] == shown(tree)
    assert grid.view.sort_state is None and not mark.winfo_exists() and grid._drag is None
    tree, left, right = heading_x(grid, "name")
    drag(tree, (left + right) // 2, (left + right) // 2 + 3)  # a hand that trembles still clicks
    assert grid.view.sort_state == ("name", False)


def test_a_drag_that_ends_where_it_began_or_is_cancelled_changes_nothing(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    told = []
    grid.on_columns_changed = told.append
    tree, left, right = heading_x(grid, "name")
    middle = (left + right) // 2
    drag(tree, middle, right + 5)
    assert grid.visible_columns == KEYS and grid.view.sort_state is None
    drag(tree, middle, 5, release=False)
    assert grid._drag.slot == 0
    press_key(grid, "Escape")
    assert grid._drag is None
    send(tree, "<ButtonRelease-1>", 5, state=0x100)
    screen.update()
    grid.movable_columns = False
    drag(tree, middle, 600)
    assert grid.visible_columns == KEYS and told == [] and grid.view.sort_state is None


def test_a_heading_dragged_to_the_side_scrolls_the_grid(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=1)
    tree, left, right = heading_x(grid, "id")
    edge = grid.tree.winfo_rootx() + grid.tree.winfo_width() - tree.winfo_rootx() - 3
    drag(tree, (left + right) // 2, edge, release=False)
    first = grid.tree.xview()[0]
    for _ in range(60):
        screen.after(35)
        screen.update()
        if grid.tree.xview()[1] >= 1.0:
            break
    assert grid.tree.xview()[0] > first and grid.tree.xview()[1] >= 1.0
    send(tree, "<ButtonRelease-1>", edge, state=0x100)
    screen.update()
    assert grid.visible_columns == [*KEYS[1:], "id"] and grid.frozen == 1 and shown(grid.frozen_tree) == ["name"]


def test_a_grid_that_is_destroyed_in_the_middle_of_a_drag_leaves_nothing_behind(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=1)
    drag(grid.tree, 30, grid.tree.winfo_width() - 5, release=False)
    grid.destroy()
    screen.after(80)
    screen.update()


def test_a_disabled_grid_neither_sorts_nor_moves_nor_opens_its_menu(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=1)
    grid.set_enabled(False)
    for key in ("id", "team"):
        tree, left, right = heading_x(grid, key)
        drag(tree, (left + right) // 2, (left + right) // 2)
        drag(tree, (left + right) // 2, right + 60)
        send(tree, "<Button-3>", (left + right) // 2)
    screen.update()
    assert grid.view.sort_state is None and grid.column_order == KEYS and grid._popup is None


def test_the_mark_of_the_chosen_column_goes_with_the_keyboard(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    entry = tk.Entry(screen)
    entry.pack()
    press_key(grid, "Right", 0x4)
    assert grid._column_mark.winfo_ismapped()
    entry.focus_force()
    screen.update()
    assert not grid._column_mark.winfo_ismapped()


def test_move_column_and_column_order(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.hide_column("name")
    grid.move_column("land", 1)
    assert grid.visible_columns == ["id", "land", "team", "paid", "qty", "note", "city"]
    grid.show_column("name")
    assert sorted(grid.column_order) == sorted(KEYS)
    grid.column_order = KEYS[::-1]
    assert grid.visible_columns == shown(grid.tree) == KEYS[::-1]
    for wrong in (-1, 8, "1", None):
        with pytest.raises(ValueError, match="index"):
            grid.move_column("id", wrong)
    with pytest.raises(ValueError, match="column_order"):
        grid.column_order = ["id"]


# -- widths ------------------------------------------------------------------------------------------------------------------


def test_a_double_click_on_a_border_fits_the_column_to_the_rows_in_view(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.model.set_value(80, "name", "a very long name that is far below the rows on screen")
    tree, _left, right = heading_x(grid, "name")
    double(tree, right - 1)
    narrow = grid._width_of("name")
    assert grid.view.sort_state is None and tree.identify_region(right - 1, 8) != ""
    grid.scroll_to(78)
    screen.update()
    double(tree, heading_x(grid, "name")[2] - 1)
    font = tkfont.nametofont("TkDefaultFont", root=screen)
    assert grid._width_of("name") >= font.measure("a very long name that is far below the rows on screen") > narrow
    line = grid._line_of(80) - grid.first_visible
    assert tree.set(f"g{line}", "name").endswith("on screen")


def test_a_width_that_was_chosen_survives_a_theme_change_and_another_window_size(screen: tk.Tk) -> None:
    theme.attach(screen, {"mode": "light"})
    grid = grid_of(screen)
    tree, _left, right = heading_x(grid, "team")
    before = grid._width_of("team")
    drag(tree, right - 1, right + 59)
    screen.update()
    width = grid._width_of("team")
    assert abs(width - before - 60) <= 2 and grid.view.sort_state is None and grid.column_order == KEYS
    grid._restyle()
    screen.geometry("900x400")
    screen.update()
    assert grid._width_of("team") == width and grid.column_layout()["widths"]["team"] > 60


# -- the layout ----------------------------------------------------------------------------------------------------------------


def test_a_layout_goes_through_json_to_another_grid(screen: tk.Tk) -> None:
    first = grid_of(screen)
    first.move_column("city", 0)
    first.hide_column("note")
    first.frozen = 2
    first.fit_column("name")
    first.sort("qty", True)
    first.group_by(["team", "paid"])
    saved = json.loads(json.dumps(first.column_layout()))
    first.pack_forget()
    second = grid_of(screen)
    second.apply_column_layout(saved)
    screen.update()
    assert second.column_layout() == saved
    assert second.visible_columns == first.visible_columns and second.frozen == 2 and second.groups == ("team", "paid")
    assert second.view.sort_state == ("qty", True)


def test_a_layout_of_another_version_does_no_harm(screen: tk.Tk) -> None:
    grid = grid_of(screen, frozen=1)
    before = grid.column_layout()
    for layout in ({}, {"colour": 3}, {"order": 5, "widths": [1], "hidden": "id", "frozen": "x", "sort": 7, "groups": None},
                   {"order": ["gone"], "widths": {"gone": 3, "id": "wide", "name": -4, "team": float("nan")}, "hidden": ["gone", 4],
                    "sort": ["gone", True], "groups": ["gone"]}):
        grid.apply_column_layout(layout)
        assert grid.column_layout() == before
    grid.apply_column_layout({"order": ["team", "id"], "frozen": 99, "hidden": KEYS})
    assert grid.column_order == ["team", "paid", "qty", "note", "city", "land", "id", "name"]
    assert grid.visible_columns == ["team"] and grid.frozen == 1
    with pytest.raises(ValueError, match="layout"):
        grid.apply_column_layout(["id"])


def test_a_layout_waits_for_the_columns_of_a_query(screen: tk.Tk) -> None:
    model = TableModel([], [])
    grid = DataGrid(screen, model=model)
    grid.pack(fill="both", expand=True)
    grid.apply_column_layout({"order": ["b", "a"], "hidden": ["c"], "frozen": 1})
    screen.update()
    model.columns = [Column("a"), Column("b"), Column("c")]
    model._index_columns()
    model.reset([(1, 2, 3)])
    screen.update()
    assert grid.visible_columns == ["b", "a"] and grid.frozen == 1


def test_on_columns_changed_tells_once_per_change(screen: tk.Tk) -> None:
    grid, other = grid_of(screen), DataGrid(screen, model=TableModel(COLUMNS, rows_of(3)))
    told = []
    grid.on_columns_changed = lambda layout: (told.append(layout), other.apply_column_layout(layout))
    other.on_columns_changed = grid.apply_column_layout  # two grids that follow each other come to rest
    grid.move_column("name", 0)
    assert len(told) <= 2 and told[0]["order"][:2] == ["name", "id"] and other.column_order == grid.column_order
    told.clear()
    grid.move_column("name", 0)
    grid.show_column("id")
    assert told == []


# -- export ----------------------------------------------------------------------------------------------------------------------


def nasty_grid(screen: tk.Tk) -> DataGrid:
    columns = [{"key": "text", "heading": "Text"}, {"key": "amount", "type": "float", "heading": "Amount", "format": ",.2f"},
               {"key": "day", "type": "date"}, {"key": "ok", "type": "bool"}]
    rows = [("=1+1", -1234.5, datetime.date(2026, 1, 2), True), ('say "hi", then\nleave', None, None, False),
            ("na\u00efve \u4f60", 2.0, None, None), ("-5", 1.0, None, None), ("@SUM(A1)", 1.0, None, None), ("\tx", 1.0, None, None), ("+44 (0)1", 1.0, None, None)]
    grid = DataGrid(screen, model=TableModel(columns, rows), selectmode="extended")
    grid.pack(fill="both", expand=True)
    screen.update()
    return grid


def test_csv_reads_back_and_formulas_are_made_harmless(screen: tk.Tk, tmp_path) -> None:
    grid = nasty_grid(screen)
    path = tmp_path / "out.csv"
    assert grid.to_csv(path) == 7
    with open(path, encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == ["Text", "Amount", "day", "ok"] and rows[1] == ["'=1+1", "-1234.5", "2026-01-02", "true"]
    assert rows[2] == ['say "hi", then\nleave', "", "", "false"] and rows[3][0] == "na\u00efve \u4f60"
    assert [row[0] for row in rows[4:]] == ["-5", "'@SUM(A1)", "'\tx", "'+44 (0)1"]
    out = io.StringIO()
    grid.to_csv(out, safe=False, formatted=True, headings=False)
    assert next(csv.reader(io.StringIO(out.getvalue()))) == ["=1+1", "-1,234.50", "2026-01-02", "Yes"]


def test_export_follows_the_columns_the_filter_the_sort_and_the_selection(screen: tk.Tk) -> None:
    grid = grid_of(screen, 6, selectmode="extended")
    for key in ("note", "city", "land", "paid"):
        grid.hide_column(key)
    grid.move_column("qty", 0)
    grid.set_filter_text("team", "red")
    grid.sort("id", True)
    assert grid.to_text(headings=True) == "Quantity\tId\tName\tTeam\n8\t4\tname 4\tred\n4\t2\tname 2\tred\n0\t0\tname 0\tred"
    grid.select(1)
    out = io.BytesIO()
    assert grid.to_csv(out, visible_only=False, delimiter=";", selected_only=True) == 1
    lines = out.getvalue().decode().split("\r\n")
    assert lines[0].startswith("Quantity;Id;") and lines[0].count(";") == 7 and lines[1].startswith("4;2;") and lines[2] == ""


def test_a_write_that_fails_half_way_keeps_the_old_file(screen: tk.Tk, tmp_path) -> None:
    grid = grid_of(screen, 50)
    path = tmp_path / "out.csv"
    path.write_text("precious")
    os.chmod(path, 0o640)
    honest = grid.view.value
    grid.view.value = lambda row, key: honest(row, key) if row < 30 else 1 / 0
    with pytest.raises(ZeroDivisionError):
        grid.to_csv(path)
    assert path.read_text() == "precious" and os.listdir(tmp_path) == ["out.csv"]
    del grid.view.value
    grid.to_csv(str(path))
    assert path.read_text(encoding="utf-8").count("\n") == 51 and path.stat().st_mode & 0o777 == 0o640
    for wrong in ("", ";;", '"', "\n", None):
        with pytest.raises(ValueError, match="delimiter"):
            grid.to_csv(path, delimiter=wrong)
    with pytest.raises(ValueError, match="target"):
        grid.to_csv(None)


def test_ctrl_c_copies_the_selected_rows(screen: tk.Tk) -> None:
    grid = nasty_grid(screen)
    screen.clipboard_clear()
    screen.clipboard_append("before")
    press_key(grid, "c", 0x4)
    assert screen.clipboard_get() == "before"  # nothing is selected
    grid.value = [0, 1]
    press_key(grid, "c", 0x4)
    assert screen.clipboard_get() == "'=1+1\t-1,234.50\t2026-01-02\tYes\n\"say \"\"hi\"\", then\nleave\"\t\t\tNo"


def test_a_row_with_one_empty_cell_is_not_lost() -> None:
    assert grid_export.line_of([""], ",") == '""' and grid_export.line_of(["", ""], ",") == ","
    assert [grid_export.safe_text(text) for text in ("-1e5", "+.5", "-", "=1", "a=1", "")] == ["-1e5", "+.5", "'-", "'=1", "a=1", ""]


def test_a_model_that_only_reads_can_be_exported(screen: tk.Tk) -> None:
    class Squares(Model):
        def __init__(self) -> None:
            super().__init__()
            self.columns = [Column("n", type="int"), Column("square", type="int")]

        def count(self) -> int:
            return 3

        def value(self, index: int, key: str) -> int:
            return index if key == "n" else index * index

    grid = DataGrid(screen, model=Squares())
    assert grid.to_text() == "0\t0\n1\t1\n2\t4"
