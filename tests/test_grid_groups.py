"""DataGrid groups: headings with counts and totals, opening and closing, row numbers, live changes, large tables."""

from __future__ import annotations

import random
import tkinter as tk

import pytest

from tkraft import theme
from tkraft.grid import DataGrid
from tkraft.model import ModelView, TableModel

COLUMNS = [
    {"key": "name", "heading": "Name"},
    {"key": "team", "heading": "Team"},
    {"key": "status", "heading": "Status"},
    {"key": "paid", "heading": "Paid", "type": "bool"},
    {"key": "price", "heading": "Price", "type": "float", "format": ",.2f"},
]
ORDERS = [
    ("a", "red", "open", True, 10.0),
    ("b", "blue", "open", False, 1.0),
    ("c", "red", "late", True, 5.0),
    ("d", None, "open", True, 100.0),
    ("e", "blue", "late", False, 2.0),
    ("f", "red", "open", False, 7.0),
]
TOTAL = [{"key": "price", "function": "sum"}]
_CLOCK = iter(range(1_000, 10**9, 5_000))


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("800x600+0+0")
    tk_root.errors = []
    tk_root.report_callback_exception = lambda *error: tk_root.errors.append(error[1])
    tk_root.update()
    yield tk_root
    assert tk_root.errors == []


def grid_of(screen: tk.Tk, rows=ORDERS, **options) -> DataGrid:
    grid = DataGrid(screen, model=TableModel(COLUMNS, rows), **{"footer": TOTAL, **options})
    grid.pack(fill="both", expand=True)
    screen.update()
    return grid


def headings(grid: DataGrid) -> list[tk.Canvas]:
    return sorted((h for h in grid._headings_drawn if h.winfo_ismapped()), key=lambda h: h.winfo_y())


def lines(grid: DataGrid) -> list[str]:
    """What the user reads from top to bottom: a heading as "Team: red 3 22.00", a row by its name."""
    grid.update()
    found = [(h.winfo_y() - grid.tree.winfo_y(), " ".join(h.itemcget(i, "text") for i in h.find_all() if h.type(i) == "text"))
             for h in headings(grid)]
    covered = {y for y, _text in found}
    for iid in grid.tree.get_children(""):
        y = grid.tree.bbox(iid)[1]
        if y not in covered:
            found.append((y, grid.tree.set(iid, "name")))
    return [text for _y, text in sorted(found)]


def press_key(grid: DataGrid, keysym: str, state: int = 0) -> None:
    grid.tree.focus_force()
    grid.update()
    grid.tree.event_generate("<KeyPress>", keysym=keysym, state=state)
    grid.update()


def press_in_editor(grid: DataGrid, sequence: str) -> None:
    grid.editor.widget.focus_force()
    grid.update()
    grid.editor.widget.event_generate(sequence)
    grid.update()


def click(heading: tk.Misc, times: int = 1) -> None:
    start = next(_CLOCK)
    for n in range(times):
        heading.event_generate("<Button-1>", x=20, y=8, time=start + 50 * n)
    heading.update()


# -- what shows -------------------------------------------------------------------------------------------------------


def test_the_rows_stand_under_headings_with_count_and_total(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.group_by("team")
    assert lines(grid) == ["Team: blue 2 3.00", "b", "e", "Team: red 3 22.00", "a", "c", "f", "Team: (blank) 1 100.00", "d"]
    assert grid.groups == ("team",)
    grid.group_by(["team", "status"])
    assert lines(grid) == [
        "Team: blue 2 3.00", "Status: late 1 2.00", "e", "Status: open 1 1.00", "b",
        "Team: red 3 22.00", "Status: late 1 5.00", "c", "Status: open 2 17.00", "a", "f",
        "Team: (blank) 1 100.00", "Status: open 1 100.00", "d"]
    grid.group_by(None)
    assert lines(grid) == list("abcdef") and grid.groups == ()


def test_the_headings_use_the_functions_of_the_footer(screen: tk.Tk) -> None:
    grid = grid_of(screen, footer=[{"key": "price", "function": "max"}, {"key": "name", "function": "count", "label": "Orders"}])
    grid.group_by("team")
    assert lines(grid)[0] == "Team: blue 2   Orders 2 2.00"  # the total of the first column has no room of its own
    grid.footer = [{"key": "price", "function": "avg"}]
    assert lines(grid)[3] == "Team: red 3 7.33"
    grid.footer = []
    assert lines(grid)[3] == "Team: red 3"


def test_a_yes_or_no_column_makes_groups_with_words(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.group_by("paid", expanded=False)
    assert lines(grid) == ["Paid: No 3 10.00", "Paid: Yes 3 115.00"]
    assert not [label for label in grid._checks._labels if label.winfo_ismapped()]


def test_bad_keys_are_refused_and_an_empty_grid_can_be_grouped(screen: tk.Tk) -> None:
    grid = grid_of(screen, [])
    for wrong in ("nothing", ["team", "nothing"], ["team", "team"]):
        with pytest.raises(ValueError, match="keys"):
            grid.group_by(wrong)
    grid.group_by("team")
    assert lines(grid) == [] and grid._empty_label.winfo_ismapped()
    press_key(grid, "Down")
    grid.scroll_to(3)
    grid.collapse_all()
    grid.model.append(ORDERS[0])
    assert lines(grid) == ["Team: red 1 10.00"] and not grid._empty_label.winfo_ismapped()  # a later group is closed as well
    with pytest.raises(ValueError, match="values"):
        grid.set_expanded(("green",))


def test_a_long_name_is_cut_and_does_not_run_into_the_total(screen: tk.Tk) -> None:
    grid = grid_of(screen, [("a", "a team with a very long name " * 20, "open", True, 1.0)])
    grid.group_by("team")
    grid.update()
    heading = headings(grid)[0]
    texts = [i for i in heading.find_all() if heading.type(i) == "text"]
    assert heading.itemcget(texts[1], "text").endswith("\u2026")
    boxes = [heading.bbox(i) for i in texts]
    assert all(one[2] <= other[0] for one, other in zip(boxes, boxes[1:]))


# -- opening and closing --------------------------------------------------------------------------------------------------


def test_a_click_opens_and_closes_and_a_double_click_does_it_once(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.group_by("team")
    grid.update()
    click(headings(grid)[1])
    assert lines(grid) == ["Team: blue 2 3.00", "b", "e", "Team: red 3 22.00", "Team: (blank) 1 100.00", "d"]
    assert not grid.is_expanded(["red"]) and grid.is_expanded("BLUE")
    click(headings(grid)[1], times=2)
    assert grid.is_expanded(["red"]) and lines(grid)[4] == "a"
    grid.set_enabled(False)
    click(headings(grid)[1])
    assert grid.is_expanded(["red"])


def test_the_keyboard_walks_over_headings_and_opens_them(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    told = []
    grid.on_select = told.append
    grid.group_by(["team", "status"])
    grid.select(0)  # e
    told.clear()
    press_key(grid, "Up")  # on "Status: late"
    assert grid.cursor == -1 and grid.selection == [0] and told == []
    press_key(grid, "Left")
    assert not grid.is_expanded(("blue", "late")) and lines(grid)[:3] == ["Team: blue 2 3.00", "Status: late 1 2.00", "Status: open 1 1.00"]
    press_key(grid, "Left")  # to "Team: blue"
    press_key(grid, "space")
    assert not grid.is_expanded(["blue"]) and lines(grid)[1] == "Team: red 3 22.00"
    press_key(grid, "Return")
    press_key(grid, "Down")
    press_key(grid, "Right")
    assert grid.is_expanded(("blue", "late"))
    press_key(grid, "Down")
    assert grid.cursor == 0 and grid.selection == [0]
    press_key(grid, "End")
    assert grid.selection == [5] and grid.view.value(5, "name") == "d"
    press_key(grid, "Home")
    assert grid.cursor == -1 and grid.first_visible == 0 and grid._cursor_line() == 0


def test_closing_a_group_moves_the_keyboard_from_its_rows_to_its_heading(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.group_by(["team", "status"])
    grid.select(3)
    grid.collapse_all()
    assert grid.cursor == -1 and grid.selection == [3] and grid._cursor_line() == 1
    press_key(grid, "Right")
    assert lines(grid)[1:4] == ["Team: red 3 22.00", "Status: late 1 5.00", "Status: open 2 17.00"]
    grid.expand_all()
    assert grid._line_count() == 14 and lines(grid)[2] == "e"


# -- row numbers ------------------------------------------------------------------------------------------------------------


def test_a_row_number_is_the_position_in_the_view_also_in_closed_groups(screen: tk.Tk) -> None:
    grid = grid_of(screen, selectmode="extended")
    grid.group_by("team")
    order = [grid.view.value(row, "name") for row in range(grid.row_count)]
    assert order == ["b", "e", "a", "c", "f", "d"] and list(grid.group_rows(["red"])) == [2, 3, 4]
    grid.collapse_all()
    assert grid.row_count == 6 and [grid.view.value(row, "name") for row in range(6)] == order
    grid.select_all()
    assert grid.selection == [0, 1, 2, 3, 4, 5]
    grid.select(3)
    assert grid.is_expanded(["red"]) and not grid.is_expanded(["blue"]) and grid.selected_rows[0][0] == "c"
    y = grid.tree.bbox(grid._iids[grid._line_of(4)])[1] + 5
    grid.tree.event_generate("<Button-1>", x=20, y=y, time=next(_CLOCK))
    assert grid.selection == [4] and grid.selected_rows[0][0] == "f"
    grid.see(0)
    assert grid.is_expanded(["blue"])


def test_the_selection_stays_with_its_rows_through_grouping_sorting_and_filtering(screen: tk.Tk) -> None:
    grid = grid_of(screen, selectmode="extended")
    grid.value = [0, 4]  # a and e
    grid.group_by("team")
    assert [row[0] for row in grid.selected_rows] == ["e", "a"]
    grid.sort("price", True)
    assert lines(grid) == ["Team: blue 2 3.00", "e", "b", "Team: red 3 22.00", "a", "f", "c", "Team: (blank) 1 100.00", "d"]
    assert [row[0] for row in grid.selected_rows] == ["e", "a"]
    grid.sort("team", True)
    assert lines(grid)[0] == "Team: red 3 22.00" and lines(grid)[-2] == "Team: (blank) 1 100.00"  # the blank group stays last
    grid.set_filter_text("status", "open")
    assert lines(grid)[:3] == ["Team: red 2 17.00", "a", "f"] and [row[0] for row in grid.selected_rows] == ["a"]
    grid.clear_filters()
    grid.group_by(())
    assert grid.row_count == 6 and [row[0] for row in grid.selected_rows] == ["a"]


def test_scroll_to_and_first_visible_speak_of_rows(screen: tk.Tk) -> None:
    grid = grid_of(screen, [(f"n{n}", f"team {n // 50}", "open", True, 1.0) for n in range(500)])
    grid.group_by("team")
    grid.scroll_to(120)
    assert grid.first_visible == 120 and lines(grid)[0] == "n120"
    grid.scroll_to(100)
    assert grid.first_visible == 100 and lines(grid)[:2] == ["Team: team 2 50 50.00", "n100"]
    grid.set_expanded(["team 2"], False)
    grid.scroll_to(120)
    assert grid.first_visible == 100 and lines(grid)[1] == "Team: team 3 50 50.00"


# -- live changes --------------------------------------------------------------------------------------------------------------


def test_changes_of_the_model_move_rows_between_groups(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.group_by("team")
    grid.select(3)  # c
    grid.model.set_value(0, "team", "blue")
    assert lines(grid) == ["Team: blue 3 13.00", "a", "b", "e", "Team: red 2 12.00", "c", "f", "Team: (blank) 1 100.00", "d"]
    assert [row[0] for row in grid.selected_rows] == ["c"]
    grid.model.set_value(3, "price", 50.0)
    grid.model.append(("g", "green", "open", True, 4.0))
    assert lines(grid)[-2:] == ["Team: (blank) 1 50.00", "d"] and "Team: green 1 4.00" in lines(grid)
    grid.model.remove(6)
    grid.model.set_value(2, "team", "a new team")  # it stays the first row of its kind, in a group of its own
    assert lines(grid)[:2] == ["Team: a new team 1 5.00", "c"] and "Team: green 1 4.00" not in lines(grid)
    grid.model.reset([("z", "red", "open", True, 1.0)])
    assert lines(grid) == ["Team: red 1 1.00", "z"] and grid.selection == []


def test_a_group_of_which_a_row_changes_its_value_in_place_is_split(screen: tk.Tk) -> None:
    grid = grid_of(screen, [("a", "m", "open", True, 1.0), ("b", "m", "open", True, 1.0)])
    grid.group_by("team")
    grid.model.set_value(1, "team", "n")  # the order is the same as before
    assert lines(grid) == ["Team: m 1 1.00", "a", "Team: n 1 1.00", "b"]


def test_many_changes_are_drawn_once(screen: tk.Tk, monkeypatch) -> None:
    grid = grid_of(screen)
    grid.group_by("team")
    screen.update()
    drawn = []
    honest = grid._render
    monkeypatch.setattr(grid, "_render", lambda force=False: (drawn.append(1), honest(force)))
    for n in range(200):
        grid.model.append((f"n{n}", "red", "open", True, 1.0))
        grid.model.set_value(0, "price", float(n))
    screen.update()
    assert len(drawn) <= 2 and grid.row_count == 206
    grid.model.append(("last", "red", "open", True, 1.0))
    grid.destroy()  # with a drawing on its way
    screen.update()


def test_the_pointer_may_move_before_new_rows_are_drawn(screen: tk.Tk) -> None:
    grid = grid_of(screen, ORDERS[:1])
    grid.group_by("team")
    screen.update()
    grid.model.extend([(f"n{n}", f"t{n}", "open", True, 1.0) for n in range(9)])
    grid.tree.event_generate("<Motion>", x=5, y=60)
    grid.tree.event_generate("<Button-1>", x=20, y=grid.tree.bbox("g0")[1] + 5 if grid.tree.bbox("g0") else 60, time=next(_CLOCK))
    assert not grid.is_expanded(["red"]) and lines(grid)[:3] == ["Team: red 1 10.00", "Team: t0 1 1.00", "n0"]


def test_the_view_keeps_the_groups_together_whatever_happens() -> None:
    """Every change by itself must give the order that sorting everything again would."""
    chance = random.Random(4)
    teams = ["red", "Red", "blue", "", None, "green"]
    model = TableModel(COLUMNS, [(str(n), chance.choice(teams), chance.choice("xyz"), True, chance.randrange(5)) for n in range(30)])
    for keys, sort in ((("team",), None), (("team", "status"), ("price", True)), (("status", "team"), ("team", True))):
        view = ModelView(model)
        view.group(keys)
        view.sort(*sort) if sort else None
        view.set_filter(lambda record: record.price != 3)
        shown = [view.row(row) for row in range(view.count())]

        def follow(change, view=view, shown=shown) -> None:
            if change.kind == "insert":
                shown[change.index:change.index] = [None] * change.count
            elif change.kind == "remove":
                del shown[change.index:change.index + change.count]

        view.subscribe(follow)
        for step in range(150):
            what = chance.randrange(4)
            if what == 0:
                model.insert(chance.randrange(model.count() + 1), (f"new {step}", chance.choice(teams), chance.choice("xyz"), True, chance.randrange(5)))
            elif what == 1 and model.count() > 5:
                model.remove(chance.randrange(model.count()))
            else:
                key, value = chance.choice([("team", chance.choice(teams)), ("status", chance.choice("xyz")), ("price", chance.randrange(5))])
                model.set_value(chance.randrange(model.count()), key, value)
            assert list(view._order) == list(view._compute()) and len(shown) == view.count()
            assert all(view.view_index(view.source_index(row)) == row for row in range(view.count()))
        view.close()


def test_the_outline_agrees_with_the_rows_one_by_one(screen: tk.Tk) -> None:
    chance = random.Random(2)
    grid = grid_of(screen, [(str(n), chance.choice("abc"), chance.choice("xyz"), True, 1.0) for n in range(60)])
    grid.group_by(["team", "status"])
    outline = grid._outline
    for _ in range(30):
        group = chance.choice(outline.groups_of(chance.randrange(60)))
        outline.set_open([group.path], chance.random() < 0.5)
        wanted: list[object] = []
        before: list[tuple] = []
        for row in range(60):
            around = outline.groups_of(row)
            for level, one in enumerate(around):
                if one.path not in before and all(outline.is_open(path.path) for path in around[:level]):
                    wanted.append(one.path)
            before = [one.path for one in around]
            if all(outline.is_open(one.path) for one in around):
                wanted.append(row)
            assert (outline.line_of(row) is not None) == (wanted[-1] == row)
        found = [outline.at(line) for line in range(outline.count)]
        assert [one if isinstance(one, int) else one.path for one in found] == wanted
        for line, one in enumerate(found):
            assert (outline.line_of(one) if isinstance(one, int) else outline.line_of_group(one.path)) == line


def test_a_reset_with_other_columns_ends_the_groups(screen: tk.Tk) -> None:
    grid = grid_of(screen, footer=[])
    grid.group_by("team")
    other = TableModel(["x", "y"], [(1, 2)])
    grid.model.columns = other.columns
    grid.model._index_columns()
    grid.model.reset([(1, 2)])
    screen.update()
    assert grid.groups == () and headings(grid) == [] and grid.tree.set("g0", "x") == "1"


# -- editing -------------------------------------------------------------------------------------------------------------------


def test_an_edit_of_the_grouped_column_takes_the_row_and_the_selection_along(screen: tk.Tk) -> None:
    grid = grid_of(screen, editable=True)
    edited = []
    grid.on_edit = lambda row, key, value: edited.append((row, key, value))
    grid.group_by("team")
    grid.set_expanded(["red"], False)
    assert grid.edit(0, "team")  # b, in blue
    grid.editor.widget.delete(0, "end")
    grid.editor.widget.insert(0, "red")
    press_in_editor(grid, "<Return>")
    assert lines(grid)[:7] == ["Team: blue 1 2.00", "e", "Team: red 4 23.00", "a", "b", "c", "f"]
    assert grid.selection == [2] and grid.selected_rows[0][0] == "b" and edited == [(2, "team", "red")]


def test_tab_passes_over_closed_groups(screen: tk.Tk) -> None:
    grid = grid_of(screen, editable=True)
    grid.group_by("team")
    grid.set_expanded(["red"], False)
    grid.edit(1, "price")
    press_in_editor(grid, "<Tab>")
    assert grid._edit_row == 5 and grid._edit_key == "name" and not grid.is_expanded(["red"])
    press_in_editor(grid, "<Shift-Tab>")
    assert grid._edit_row == 1 and grid._edit_key == "price"


def test_an_open_editor_stays_on_its_cell_when_other_rows_change(screen: tk.Tk) -> None:
    grid = grid_of(screen, editable=True)
    grid.group_by("team")
    grid.edit(5, "name")
    grid.model.append(("g", "azure", "open", True, 4.0))
    screen.update()
    line = grid._line_of(6)
    assert grid.view.value(6, "name") == "d" and grid._edit_row == 6
    assert grid.editor.widget.winfo_rooty() == grid.tree.winfo_rooty() + grid.tree.bbox(grid._iids[line])[1]
    grid.model.set_value(1, "price", 9.0)
    screen.update()
    assert grid.editor is not None and "Team: blue 2 11.00" in lines(grid)


# -- with other features, and size ---------------------------------------------------------------------------------------------


def test_a_heading_lies_over_frozen_and_scrolling_columns(screen: tk.Tk) -> None:
    theme.attach(screen, {"mode": "light"})
    screen.geometry("300x400")
    grid = grid_of(screen, frozen=1)
    grid.group_by("team")
    grid.update()
    heading = headings(grid)[0]
    assert heading.winfo_rootx() == grid.frozen_tree.winfo_rootx()
    assert heading.winfo_width() == grid.frozen_tree.winfo_width() + grid.tree.winfo_width()
    total = [i for i in heading.find_all() if heading.type(i) == "text"][-1]
    before = heading.bbox(total)[0]
    grid._scroll_sideways(20)
    grid.update()
    assert heading.bbox([i for i in heading.find_all() if heading.type(i) == "text"][-1])[0] == before - 20
    back = heading.cget("background")
    theme.attach(screen).set_mode("dark")
    screen.update()
    assert heading.cget("background") != back
    heading.event_generate("<Motion>", x=5, y=5)
    assert heading.cget("background") == grid._colours["hover"]


def test_scrolling_and_folding_a_large_table_reads_only_what_shows(screen: tk.Tk, monkeypatch) -> None:
    grid = grid_of(screen, [(f"n{n}", f"t{n % 20}", ("open", "late")[n % 2], True, 1.0) for n in range(100_000)])
    grid.group_by(["team", "status"])
    screen.update()
    read = []
    model = grid.model
    for name in ("value", "text"):
        honest = getattr(model, name)
        monkeypatch.setattr(model, name, lambda row, key, honest=honest: (read.append(row), honest(row, key))[1])
    monkeypatch.setattr(model, "values", lambda key: pytest.fail("a whole column was read"))
    grid.scroll_to(50_000)
    screen.update()
    assert 0 < len(read) <= (grid.visible_rows + 2) * 5 * 3
    read.clear()
    grid.collapse_all()
    grid.expand_all()
    grid.set_expanded(["t3"], False)
    screen.update()
    assert len(read) <= (grid.visible_rows + 2) * 5 * 6
    assert len(grid.tree.get_children("")) <= grid.visible_rows + 1 and len(grid._headings_drawn) <= grid.visible_rows + 1


def test_export_writes_the_rows_of_closed_groups_and_no_headings(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.group_by("team", expanded=False)
    assert [line.split("\t")[0] for line in grid.to_text().split("\n")] == ["b", "e", "a", "c", "f", "d"]
