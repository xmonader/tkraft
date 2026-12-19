"""DataGrid: a window of tree items over a model, sorting, filtering, selection, editing, big tables."""

from __future__ import annotations

import datetime
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

import pytest

from tkraft.grid import DOWN, UP, DataGrid
from tkraft.model import Column, Model, TableModel

COLUMNS = [
    {"key": "name", "heading": "Name"},
    {"key": "age", "heading": "Age", "type": "int", "minimum": "0", "maximum": "130", "required": True},
    {"key": "joined", "heading": "Joined", "type": "date"},
    {"key": "active", "heading": "Active", "type": "bool"},
    {"key": "team", "heading": "Team", "choices": "red, green, blue"},
]
PEOPLE = [
    ("Cara", 31, datetime.date(2020, 5, 17), True, "red"),
    ("adam", 25, datetime.date(2019, 1, 2), False, "green"),
    ("Bob", 31, None, True, "blue"),
    ("Dee", None, datetime.date(2021, 7, 30), False, "red"),
]
_CLOCK = iter(range(1_000, 10**9, 5_000))


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("700x400+0+0")
    tk_root.update()
    return tk_root


def grid_of(screen: tk.Tk, rows=PEOPLE, **options) -> DataGrid:
    grid = DataGrid(screen, model=TableModel(COLUMNS, rows), **options)
    grid.pack(fill="both", expand=True)
    screen.update()
    return grid


def names(grid: DataGrid) -> list[str]:
    return [grid.view.value(i, "name") for i in range(grid.view.count())]


def shown(grid: DataGrid) -> list[str]:
    """The names of the rows that are on screen, top to bottom."""
    return [grid.tree.set(iid, "name") for iid in grid.tree.get_children("")]


def key(widget: tk.Misc, keysym: str, state: int = 0) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    widget.update()


def click_row(grid: DataGrid, row: int, column: int = 0, state: int = 0) -> None:
    iid = grid._iids[row - grid.first_visible]
    box = grid.tree.bbox(iid, grid._keys[column])
    grid.tree.event_generate("<Button-1>", x=box[0] + 5, y=box[1] + box[3] // 2, state=state, time=next(_CLOCK))


def double_click(grid: DataGrid, x: int, y: int) -> None:
    """Two presses a few milliseconds apart: Tk reads them as a double click."""
    start = next(_CLOCK)
    grid.tree.event_generate("<Button-1>", x=x, y=y, time=start)
    grid.tree.event_generate("<Button-1>", x=x, y=y, time=start + 50)


def click_heading(grid: DataGrid, key_name: str) -> None:
    column = grid._keys.index(key_name)
    x = sum(int(grid.tree.column(k, "width")) for k in grid._keys[:column]) + 10
    grid.tree.event_generate("<Button-1>", x=x, y=5, time=next(_CLOCK))
    grid.tree.event_generate("<ButtonRelease-1>", x=x, y=5, time=next(_CLOCK))
    grid.update()


# -- showing rows ---------------------------------------------------------------------------------------------------


def test_the_grid_shows_the_columns_typed_and_formatted(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    assert grid._keys == ["name", "age", "joined", "active", "team"]
    first = grid.tree.get_children("")[0]
    assert list(grid.tree.item(first, "values")) == ["Cara", "31", "2020-05-17", "\u2611", "red"]
    assert grid.tree.heading("age", "text") == "Age"
    assert str(grid.tree.column("age", "anchor")) == "e" and str(grid.tree.column("active", "anchor")) == "center"
    assert grid.row_count == 4 and shown(grid) == ["Cara", "adam", "Bob", "Dee"]


def test_only_the_rows_that_fit_are_tree_items_and_scrolling_reuses_them(screen: tk.Tk) -> None:
    rows = [(f"row {n}", n, None, False, "red") for n in range(10_000)]
    grid = grid_of(screen, rows)
    fit = grid.visible_rows
    assert 5 < fit < 40 and len(grid.tree.get_children("")) == fit
    items_before = set(grid.tree.get_children(""))
    assert shown(grid)[0] == "row 0"
    grid.scroll_to(5000)
    assert shown(grid)[0] == "row 5000" and shown(grid)[-1] == f"row {5000 + fit - 1}"
    assert set(grid.tree.get_children("")) == items_before  # the same items, new text
    grid.scroll_to(10**9)
    assert grid.first_visible == 10_000 - fit and shown(grid)[-1] == "row 9999"
    grid.scroll_to(-5)
    assert grid.first_visible == 0
    first, last = grid.vbar.get()
    assert first == 0.0 and 0 < last < 0.01


def test_the_scroll_bar_drives_the_window_and_follows_it(screen: tk.Tk) -> None:
    grid = grid_of(screen, [(f"row {n}", n, None, False, "red") for n in range(1000)])
    grid._yview("moveto", "0.5")
    assert grid.first_visible == 500 and shown(grid)[0] == "row 500"
    first, _last = grid.vbar.get()
    assert abs(first - 0.5) < 0.01
    grid._yview("scroll", "2", "units")
    assert grid.first_visible == 502
    grid._yview("scroll", "1", "pages")
    assert grid.first_visible == 502 + grid.visible_rows - 1
    grid._yview("scroll", "-1", "pages")
    assert grid.first_visible == 502


def test_the_wheel_moves_three_rows(screen: tk.Tk) -> None:
    grid = grid_of(screen, [(f"row {n}", n, None, False, "red") for n in range(100)])
    grid.tree.event_generate("<Button-5>")
    assert grid.first_visible == 3
    grid.tree.event_generate("<Button-4>")
    assert grid.first_visible == 0
    grid.tree.event_generate("<MouseWheel>", delta=-120)
    assert grid.first_visible == 3


def test_a_table_of_200000_rows_scrolls_without_creating_items(screen: tk.Tk) -> None:
    rows = [(f"row {n}", n, None, False, "red") for n in range(200_000)]
    grid = grid_of(screen, rows)
    start = time.perf_counter()
    for first in range(0, 200_000, 7_919):
        grid.scroll_to(first)
    elapsed = time.perf_counter() - start
    assert len(grid.tree.get_children("")) == grid.visible_rows
    assert elapsed < 3.0, f"26 jumps took {elapsed:.2f} s"
    assert len(grid.tree.tk.call(grid.tree._w, "children", "")) == grid.visible_rows


class Computed(Model):
    """Rows made up when asked for: nothing is stored."""

    def __init__(self, count: int) -> None:
        super().__init__()
        self.columns = [Column("n", type="int"), Column("square", type="int", format=",")]
        self._count = count

    def count(self) -> int:
        return self._count

    def value(self, index: int, key: str) -> int:
        return index if key == "n" else index * index


def test_a_million_computed_rows_show_at_once(screen: tk.Tk) -> None:
    grid = DataGrid(screen, model=Computed(1_000_000))
    grid.pack(fill="both", expand=True)
    screen.update()
    assert grid.row_count == 1_000_000 and len(grid.tree.get_children("")) == grid.visible_rows
    grid.scroll_to(999_999)
    assert grid.tree.set(grid.tree.get_children("")[-1], "square") == f"{999_999 ** 2:,}"


# -- sorting ---------------------------------------------------------------------------------------------------------


def test_clicking_a_heading_sorts_marks_it_and_a_third_click_restores(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    calls: list[tuple] = []
    grid.on_sort = lambda key_name, desc: calls.append((key_name, desc))
    click_heading(grid, "age")
    assert shown(grid) == ["adam", "Cara", "Bob", "Dee"]  # 25, 31, 31 (source order), blank last
    assert grid.tree.heading("age", "text") == f"Age {UP}"
    click_heading(grid, "age")
    assert shown(grid) == ["Cara", "Bob", "adam", "Dee"] and grid.tree.heading("age", "text") == f"Age {DOWN}"
    click_heading(grid, "age")
    assert shown(grid) == ["Cara", "adam", "Bob", "Dee"] and grid.tree.heading("age", "text") == "Age"
    click_heading(grid, "name")
    assert shown(grid) == ["adam", "Bob", "Cara", "Dee"] and grid.tree.heading("age", "text") == "Age"
    assert calls == [("age", False), ("age", True), (None, False), ("name", False)]
    click_heading(grid, "joined")
    assert shown(grid) == ["adam", "Cara", "Dee", "Bob"]  # by date, the blank one last


def test_the_model_is_not_reordered_and_a_view_change_follows_sort(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.sort("name")
    assert [row[0] for row in grid.model.rows] == ["Cara", "adam", "Bob", "Dee"]
    grid.model.append(("Abe", 1, None, False, "red"))
    assert shown(grid)[:2] == ["Abe", "adam"]  # inserted in its sorted place
    grid.model.set_value(0, "name", "Zed")  # the row moves
    assert shown(grid)[-1] == "Zed"


def test_columns_that_cannot_sort_and_grids_that_cannot_do_nothing(screen: tk.Tk) -> None:
    locked = DataGrid(screen, columns=[{"key": "a", "sortable": False}, {"key": "b"}], rows=[{"a": "2", "b": "2"}, {"a": "1", "b": "1"}])
    locked.pack(fill="both", expand=True)
    screen.update()
    assert locked.tree.heading("a", "command") == "" and locked.tree.heading("b", "command") != ""
    fixed = DataGrid(screen, columns=[{"key": "a"}], rows=[{"a": "2"}, {"a": "1"}], sortable=False)
    assert fixed.tree.heading("a", "command") == ""


def test_headings_are_wide_enough_for_the_text_and_the_arrow(screen: tk.Tk) -> None:
    grid = DataGrid(screen, columns=[{"key": "a", "heading": "A very long heading indeed"}, {"key": "b", "heading": "Qty", "width": 10}], rows=[{"a": "x", "b": "1"}])
    grid.pack()
    screen.update()
    font = tkfont.nametofont("TkHeadingFont")
    for key_name, text in (("a", "A very long heading indeed"), ("b", "Qty")):
        assert int(grid.tree.column(key_name, "width")) >= font.measure(f"{text} {DOWN}")
        assert int(grid.tree.column(key_name, "minwidth")) >= font.measure(f"{text} {DOWN}")


# -- filtering -------------------------------------------------------------------------------------------------------


def test_the_filter_row_keeps_matching_rows_and_clears(screen: tk.Tk) -> None:
    grid = grid_of(screen, filter_row=True)
    assert set(grid._filter_entries) == set(grid._keys)
    entry = grid._filter_entries["name"]
    entry.insert(0, "A")
    entry.focus_force()
    screen.update()
    entry.event_generate("<KeyRelease>", keysym="A")
    deadline = time.time() + 2
    while shown(grid) != ["Cara", "adam"] and time.time() < deadline:
        grid.update()
        time.sleep(0.02)
    assert shown(grid) == ["Cara", "adam"]
    grid.set_filter_text("team", "red")
    assert shown(grid) == ["Cara"]
    grid.clear_filters()
    assert shown(grid) == names(grid) == ["Cara", "adam", "Bob", "Dee"] and entry.get() == ""
    grid.set_filter(lambda record: record["active"])
    assert shown(grid) == ["Cara", "Bob"]
    with pytest.raises(KeyError):
        grid.set_filter_text("zip", "x")


def test_filter_boxes_sit_over_their_columns(screen: tk.Tk) -> None:
    grid = grid_of(screen, filter_row=True)
    screen.update()
    left = 0
    for name in grid._keys:
        entry = grid._filter_entries[name]
        assert entry.winfo_x() == left and entry.winfo_width() == int(grid.tree.column(name, "width"))
        left += entry.winfo_width()


def test_filtering_keeps_the_selected_rows_that_still_show(screen: tk.Tk) -> None:
    grid = grid_of(screen, selectmode="extended")
    grid.select(0)
    grid.select(2, toggle=True)
    assert grid.selection == [0, 2]
    seen: list[list[int]] = []
    grid.on_select = seen.append
    grid.set_filter_text("name", "o")  # Bob stays, Cara goes
    assert grid.selection == [0] and names(grid) == ["Bob"] and seen == [[0]]
    grid.clear_filters()
    assert grid.selection == [2]


# -- selection -------------------------------------------------------------------------------------------------------


def test_click_ctrl_click_and_shift_click_select(screen: tk.Tk) -> None:
    grid = grid_of(screen, selectmode="extended")
    seen: list[list[int]] = []
    grid.on_select = seen.append
    click_row(grid, 1)
    assert grid.selection == [1] and seen == [[1]] and grid.selected_rows == [PEOPLE[1]]
    click_row(grid, 3, state=0x4)
    assert grid.selection == [1, 3]
    click_row(grid, 0, state=0x1)
    assert grid.selection == [0, 1, 2, 3]  # from the anchor, the row last clicked, to row 0
    click_row(grid, 3, state=0x4)
    assert grid.selection == [0, 1, 2]
    assert len(grid.tree.selection()) == 3


def test_browse_selects_one_and_none_selects_nothing(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    click_row(grid, 1)
    click_row(grid, 2, state=0x4)
    assert grid.selection == [2]
    inert = grid_of(screen, selectmode="none")
    click_row(inert, 1)
    assert inert.selection == []
    inert.select(1)
    assert inert.selection == []


def test_the_selection_is_by_row_and_survives_scrolling_and_sorting(screen: tk.Tk) -> None:
    grid = grid_of(screen, [(f"row {n}", n, None, False, "red") for n in range(500)], selectmode="extended")
    grid.select(10)
    grid.scroll_to(300)
    assert grid.tree.selection() == ()  # row 10 is out of view
    assert grid.selection == [10]
    grid.scroll_to(0)
    assert grid.tree.selection() == (grid._iids[10 - grid.first_visible],)
    grid.sort("age", descending=True)  # row 10 (age 10) is now at 489
    assert grid.selection == [489] and grid.selected_rows[0][0] == "row 10" and grid.first_visible > 400
    grid.sort(None)
    assert grid.selection == [10]


def test_keys_move_select_and_scroll(screen: tk.Tk) -> None:
    grid = grid_of(screen, [(f"row {n}", n, None, False, "red") for n in range(200)], selectmode="extended")
    key(grid.tree, "Down")
    assert grid.selection == [0]
    key(grid.tree, "Down")
    key(grid.tree, "Down", 0x1)
    assert grid.selection == [1, 2]
    key(grid.tree, "Next")
    assert grid.cursor == 2 + grid.visible_rows - 1
    key(grid.tree, "End")
    assert grid.selection == [199] and grid.first_visible == 200 - grid.visible_rows
    key(grid.tree, "Home")
    assert grid.selection == [0] and grid.first_visible == 0
    key(grid.tree, "Up")
    assert grid.selection == [0]
    key(grid.tree, "a", 0x4)
    assert len(grid.selection) == 200
    key(grid.tree, "Escape")
    assert grid.selection == []


def test_select_all_is_refused_for_a_table_too_big_to_hold_its_selection(screen: tk.Tk) -> None:
    grid = DataGrid(screen, model=Computed(500_000), selectmode="extended")
    grid.pack(fill="both", expand=True)
    screen.update()
    grid.select_all()
    assert grid.selection == []


def test_the_value_is_the_selection_and_is_checked(screen: tk.Tk) -> None:
    grid = grid_of(screen, selectmode="extended")
    grid.value = [1, 3]
    assert grid.value == [1, 3] and len(grid.tree.selection()) == 2
    with pytest.raises(ValueError, match="not in the grid"):
        grid.value = [9]
    grid.value = None
    assert grid.value == []


# -- following the model --------------------------------------------------------------------------------------------


def test_changes_to_the_model_redraw_only_what_they_touch(screen: tk.Tk) -> None:
    grid = grid_of(screen, [(f"row {n}", n, None, False, "red") for n in range(100)])
    grid.scroll_to(50)
    drawn: list[int] = []
    original = grid._draw_row
    grid._draw_row = lambda position, iid: (drawn.append(position), original(position, iid))[1]
    grid.model.set_value(2, "name", "changed far above")  # not in view
    grid.model.set_value(55, "name", "changed in view")
    assert drawn == [5] and shown(grid)[5] == "changed in view"
    drawn.clear()
    grid.model.append(("last", 1, None, False, "red"))  # beyond the window: nothing to draw
    assert drawn == [] and grid.row_count == 101
    grid.model.insert(52, ("inserted", 1, None, False, "red"))
    assert shown(grid)[2] == "inserted" and shown(grid)[3] == "row 52"
    grid.model.remove(52)
    assert shown(grid)[2] == "row 52"
    grid.model.reset([("only", 1, None, False, "red")])
    assert shown(grid) == ["only"] and grid.first_visible == 0


def test_selection_follows_rows_when_the_model_inserts_and_removes(screen: tk.Tk) -> None:
    grid = grid_of(screen, selectmode="extended")
    grid.select(1)
    grid.select(3, toggle=True)
    grid.model.insert(0, ("new", 1, None, False, "red"))
    assert grid.selection == [2, 4]
    grid.model.remove(3)  # the row at 3 is the one before the selected 4... removing it shifts 4 to 3
    assert grid.selection == [2, 3]
    grid.model.remove(2)  # a selected row is removed: it leaves the selection
    assert grid.selection == [2]
    assert grid.cursor == 2  # the cursor row went down with the rows above it


def test_a_new_model_replaces_the_columns_and_the_old_one_is_let_go(screen: tk.Tk) -> None:
    old = TableModel(COLUMNS, PEOPLE)
    grid = DataGrid(screen, model=old)
    grid.pack(fill="both", expand=True)
    screen.update()
    grid.model = TableModel([Column("only")], [{"only": "x"}])
    assert grid._keys == ["only"] and old._subscribers == []
    assert [grid.tree.set(iid, "only") for iid in grid.tree.get_children("")] == ["x"]
    assert grid.tree.heading("only", "text") == "only"
    grid.destroy()


def test_destroying_the_grid_releases_the_model(screen: tk.Tk) -> None:
    model = TableModel(COLUMNS, PEOPLE)
    grid = DataGrid(screen, model=model)
    assert len(model._subscribers) == 1
    grid.destroy()
    assert model._subscribers == []
    model.append(("late", 1, None, False, "red"))


# -- editing ---------------------------------------------------------------------------------------------------------


def edit_cell(grid: DataGrid, row: int, column: str, text: str) -> None:
    assert grid.edit(row, column)
    editor = grid.editor
    editor.widget.delete(0, tk.END)
    editor.widget.insert(0, text)


def test_a_read_only_grid_does_not_edit(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    assert grid.edit(0, "name") is False
    box = grid.tree.bbox(grid._iids[0], "name")
    double_click(grid, box[0] + 4, box[1] + 4)
    assert grid.editor is None


def test_double_click_opens_an_editor_that_enter_commits_to_the_model(screen: tk.Tk) -> None:
    grid = grid_of(screen, editable=True)
    seen: list[tuple] = []
    grid.on_edit = lambda *args: seen.append(args)
    iid = grid._iids[1]
    box = grid.tree.bbox(iid, "name")
    double_click(grid, box[0] + 4, box[1] + 4)
    assert grid.editor is not None and grid.editor.widget.get() == "adam"
    grid.editor.widget.delete(0, tk.END)
    grid.editor.widget.insert(0, "Adam B")
    key(grid.editor.widget, "Return")
    assert grid.editor is None and grid.model.value(1, "name") == "Adam B" and shown(grid)[1] == "Adam B"
    assert seen == [(1, "name", "Adam B")]


def test_a_number_cell_is_read_as_a_number_and_kept_open_while_wrong(screen: tk.Tk) -> None:
    grid = grid_of(screen, editable=True)
    edit_cell(grid, 0, "age", "abc")
    key(grid.editor.widget, "Return")
    assert grid.editor is not None and grid.editor.error == "Enter a whole number." and grid.model.value(0, "age") == 31
    grid.editor.widget.delete(0, tk.END)
    grid.editor.widget.insert(0, "200")
    key(grid.editor.widget, "Return")
    assert grid.editor.error == "Enter a value from 0 to 130."
    grid.editor.widget.delete(0, tk.END)
    key(grid.editor.widget, "Return")
    assert grid.editor.error == "This field is required."  # the batch 6 rules
    grid.editor.widget.insert(0, "32")
    key(grid.editor.widget, "Return")
    assert grid.editor is None and grid.model.value(0, "age") == 32 and shown(grid)[0] == "Cara"
    assert grid.tree.set(grid._iids[0], "age") == "32"


def test_on_validate_can_refuse_a_value_and_escape_cancels(screen: tk.Tk) -> None:
    grid = grid_of(screen, editable=True)
    grid.on_validate = lambda row, name, value: "Names start with a capital." if name == "name" and not str(value)[:1].isupper() else ""
    edit_cell(grid, 1, "name", "lower")
    key(grid.editor.widget, "Return")
    assert grid.editor.error == "Names start with a capital." and grid.model.value(1, "name") == "adam"
    key(grid.editor.widget, "Escape")
    assert grid.editor is None and grid.model.value(1, "name") == "adam"
    edit_cell(grid, 1, "name", "Upper")
    key(grid.editor.widget, "Return")
    assert grid.model.value(1, "name") == "Upper"


def test_f2_and_enter_start_editing_and_tab_moves_to_the_next_cell(screen: tk.Tk) -> None:
    grid = grid_of(screen, editable=True)
    click_row(grid, 0)
    key(grid.tree, "F2")
    assert grid.editor is not None and grid.editor.column.key == "name"
    key(grid.editor.widget, "Tab")
    screen.update()
    assert grid.editor is not None and grid.editor.column.key == "age" and grid.cursor == 0
    key(grid.editor.widget, "Tab")  # age -> joined (a date field)
    screen.update()
    assert grid.editor.column.key == "joined"
    key(grid.editor.widget.entry, "Escape")
    assert grid.editor is None
    grid.edit(0, "team")
    key(grid.editor.widget, "Tab")  # the last editable cell goes to the first one of the next row
    screen.update()
    assert grid.editor is not None and grid.cursor == 1 and grid.editor.column.key == "name"
    key(grid.editor.widget, "Tab", 0x1)  # Shift+Tab
    screen.update()
    assert grid.cursor == 0 and grid.editor.column.key == "team"
    key(grid.editor.widget, "Escape")
    click_row(grid, 0)
    key(grid.tree, "Return")
    assert grid.editor is not None
    key(grid.editor.widget, "Escape")


def test_check_cells_toggle_on_a_click_and_with_space(screen: tk.Tk) -> None:
    grid = grid_of(screen, editable=True)
    seen: list[tuple] = []
    grid.on_edit = lambda *args: seen.append(args)
    click_row(grid, 1, column=3)
    assert grid.model.value(1, "active") is True and grid.tree.set(grid._iids[1], "active") == "\u2611"
    key(grid.tree, "space")
    assert grid.model.value(1, "active") is False and seen == [(1, "active", True), (1, "active", False)]
    with pytest.raises(ValueError, match="not a check box"):
        grid.toggle_cell(0, "name")


def test_a_choice_cell_and_a_date_cell_use_their_own_editors(screen: tk.Tk) -> None:
    grid = grid_of(screen, editable=True)
    grid.edit(0, "team")
    combo = grid.editor.widget
    assert list(combo.cget("values")) == ["red", "green", "blue"] and combo.get() == "red"
    combo.set("blue")
    combo.event_generate("<<ComboboxSelected>>")
    assert grid.editor is None and grid.model.value(0, "team") == "blue"
    grid.edit(0, "joined")
    field = grid.editor.widget
    assert field.value == datetime.date(2020, 5, 17)
    field.entry.delete(0, tk.END)
    field.entry.insert(0, "2022-02-02")
    key(field.entry, "Return")
    assert grid.model.value(0, "joined") == datetime.date(2022, 2, 2) and grid.tree.set(grid._iids[0], "joined") == "2022-02-02"
    grid.edit(2, "joined")  # a blank date
    assert grid.editor.widget.value is None
    key(grid.editor.widget.entry, "Escape")


def test_editing_the_sorted_column_moves_the_row_and_the_selection_goes_with_it(screen: tk.Tk) -> None:
    grid = grid_of(screen, editable=True)
    grid.sort("name")
    assert shown(grid) == ["adam", "Bob", "Cara", "Dee"]
    edit_cell(grid, 0, "name", "Zoe")
    key(grid.editor.widget, "Return")
    assert shown(grid) == ["Bob", "Cara", "Dee", "Zoe"] and grid.selection == [3]


def test_a_model_that_cannot_be_written_is_not_editable(screen: tk.Tk) -> None:
    grid = DataGrid(screen, model=Computed(10), editable=True)
    grid.pack(fill="both", expand=True)
    screen.update()
    assert grid.edit(0, "n") is False


def test_scrolling_or_resizing_closes_the_editor(screen: tk.Tk) -> None:
    grid = grid_of(screen, [(f"row {n}", n, None, False, "red") for n in range(100)], editable=True)
    edit_cell(grid, 0, "name", "kept")
    grid.scroll_to(10)
    assert grid.editor is None and grid.model.value(0, "name") == "kept"  # a good value is not lost
    edit_cell(grid, 12, "age", "x")
    grid.scroll_to(0)
    assert grid.editor is None and grid.model.value(12, "age") == 12  # a bad one is dropped


# -- looks right -----------------------------------------------------------------------------------------------------


def test_the_grid_takes_the_palette_it_is_given(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    dark = {"surface": "#1f232b", "surface_alt": "#2b303b", "text": "#e7eaf0", "accent": "#5b9bff", "accent_text": "#07101f", "border": "#3a4150"}
    grid.apply_palette(dark)
    style = ttk.Style(screen)
    name = str(grid.tree.cget("style"))
    assert style.lookup(name, "background") == "#1f232b" and style.lookup(name, "foreground") == "#e7eaf0"
    assert style.lookup(name, "background", ["selected"]) == "#5b9bff" and style.lookup(name, "foreground", ["selected"]) == "#07101f"
    assert style.lookup(f"{name}.Heading", "background") == "#2b303b"
    grid.apply_palette(None)
    assert style.lookup(str(grid.tree.cget("style")), "background") != "#1f232b"


def test_rows_are_tall_enough_for_a_bigger_font(screen: tk.Tk) -> None:
    default = tkfont.nametofont("TkDefaultFont")
    original = default.cget("size")
    default.configure(size=original * 2)
    try:
        grid = grid_of(screen)
        assert grid._row_h >= default.metrics("linespace") + 4
        box = grid.tree.bbox(grid._iids[0], "name")
        assert box[3] >= default.metrics("linespace")
    finally:
        default.configure(size=original)


def test_a_disabled_grid_ignores_the_mouse_and_keys(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.set_enabled(False)
    click_row(grid, 1)
    key(grid.tree, "Down")
    assert grid.selection == []
    grid.set_enabled(True)
    click_row(grid, 1)
    assert grid.selection == [1]


def test_bad_options_are_refused(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="selectmode"):
        DataGrid(screen, selectmode="many")
    with pytest.raises(TypeError, match="does not take"):
        DataGrid(screen, colour="red")
