"""Sorting by several columns: the view of a model, a source that only knows one column, and the grid."""

from __future__ import annotations

import datetime
import json
import random
import tkinter as tk

import pytest

from tkraft.grid import DataGrid
from tkraft.model import Change, Column, Model, ModelView, TableModel
from tkraft.navigation import MenuItem

COLUMNS = [{"key": "team", "heading": "Team"}, {"key": "qty", "heading": "Quantity"}, {"key": "city", "heading": "City"}, {"key": "id", "heading": "Id", "type": "int"}]
MIXED = [None, 3, 1.5, "b", "B", "a", "", True, float("nan"), datetime.date(2024, 5, 1), datetime.datetime(2024, 5, 1, 9)]


def rows_of(count: int, seed: int = 1) -> list[tuple]:
    pick = random.Random(seed)
    return [(pick.choice(["red", "Red", "green", None]), pick.choice(MIXED), pick.choice(["Oslo", "Rome", None]), n) for n in range(count)]


def ids(view: ModelView) -> list[int]:
    return [view.value(row, "id") for row in range(view.count())]


def by_single_sorts(rows: list[tuple], sorts: list[tuple[str, bool]]) -> list[int]:
    """The wanted order, by the sort of one column that was there before: a sort for each column, the last column first."""
    for key, descending in reversed(sorts):
        model = TableModel(COLUMNS, rows)
        rows = [model.row(index) for index in model.order((key, descending), {}, None)]
    return [row[3] for row in rows]


# -- the view ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("sorts", [
    [("team", False), ("qty", True)], [("team", True), ("qty", False)], [("qty", False), ("city", True), ("team", False)],
    [("city", True), ("team", True), ("qty", True), ("id", True)],
])
def test_several_columns_order_mixed_values_like_stable_single_sorts(sorts: list[tuple[str, bool]]) -> None:
    rows = rows_of(300)
    view = ModelView(TableModel(COLUMNS, rows))
    view.sort_columns = sorts
    assert ids(view) == by_single_sorts(rows, sorts) and view.sort_columns == sorts and view.sort_state == sorts[0]


def test_the_list_and_the_single_sort_are_one_state() -> None:
    view = ModelView(TableModel(COLUMNS, rows_of(20)))
    assert view.sort_columns == [] and view.sort_state is None and view.identity
    view.sort("team", True)
    assert view.sort_columns == [("team", True)]
    view.sort_columns = [["team", False], ("qty", True)]  # a list as JSON gives it
    assert view.sort_columns == [("team", False), ("qty", True)] and not view.identity
    view.sort_columns.clear()  # a copy
    assert len(view.sort_columns) == 2
    view.sort("city")
    assert view.sort_columns == [("city", False)]
    view.sort_columns = []
    assert view.sort_state is None and view.identity and ids(view) == list(range(20))


@pytest.mark.parametrize("wrong", [None, 5, "team", {"team": True}, ["team"], [("team",)], [("team", "desc")], [(3, True)],
                                   [("gone", True)], [("team", True), ("team", False)], [("fixed", False)]])
def test_a_wrong_list_is_refused_and_changes_nothing(wrong: object) -> None:
    view = ModelView(TableModel([*COLUMNS, {"key": "fixed", "sortable": False}], rows_of(20)))
    view.sort("team")
    with pytest.raises(ValueError, match="sort_columns|fixed"):
        view.sort_columns = wrong
    assert view.sort_columns == [("team", False)]


def test_cycling_with_add_appends_reverses_and_removes() -> None:
    view = ModelView(TableModel(COLUMNS, rows_of(20)))
    view.cycle_sort("team")
    seen = []
    for key in ("qty", "city", "qty", "qty", "team", "team"):
        view.cycle_sort(key, add=True)
        seen.append(view.sort_columns)
    team, qty, city = ("team", False), ("qty", False), ("city", False)
    assert seen == [[team, qty], [team, qty, city], [team, ("qty", True), city], [team, city], [("team", True), city], [city]]
    view.sort_columns = [team, qty]
    assert view.cycle_sort("qty") == qty and view.sort_columns == [qty], "without add the column sorts alone"


@pytest.mark.parametrize("groups", [(), ("city",), ("qty", "team")])
def test_live_changes_land_where_a_new_sort_would_put_them(groups: tuple[str, ...]) -> None:
    pick = random.Random(7)
    model = TableModel(COLUMNS, [list(row) for row in rows_of(60)])
    view = ModelView(model)
    view.sort_columns = [("team", True), ("qty", False), ("city", True)]
    view.set_text_filter("city", "o")
    view.group(groups)
    for step in range(150):
        what = pick.randrange(4)
        if what == 0:
            model.insert(pick.randrange(model.count() + 1), list(rows_of(1, seed=step)[0][:3]) + [1000 + step])
        elif what == 1:
            model.remove(pick.randrange(model.count()))
        else:
            key = pick.choice(["team", "qty", "city"])
            model.set_value(pick.randrange(model.count()), key, pick.choice(MIXED if key == "qty" else ["red", "Oslo", "Rome", None]))
        fresh = ModelView(model)
        fresh.sort_columns = view.sort_columns
        fresh.set_text_filter("city", "o")
        fresh.group(groups)
        assert ids(view) == ids(fresh), f"step {step}"
        fresh.close()


def test_a_change_in_a_later_column_moves_the_row() -> None:
    model = TableModel(COLUMNS, [["a", n, None, n] for n in range(4)])
    view = ModelView(model)
    view.sort_columns = [("team", False), ("qty", False)]
    told: list[str] = []
    view.subscribe(lambda change: told.append(change.kind))
    model.set_value(0, "qty", 9)
    assert ids(view) == [1, 2, 3, 0] and told == ["remove", "insert"]


def test_a_group_takes_its_direction_from_any_of_the_sorts() -> None:
    view = ModelView(TableModel(COLUMNS, [("a", 1, None, 0), ("b", 1, None, 1), ("a", 2, None, 2), ("b", 2, None, 3)]))
    view.group(["team"])
    view.sort_columns = [("qty", True), ("team", True)]
    assert ids(view) == [3, 1, 2, 0]


def test_a_column_that_goes_leaves_the_other_sorts() -> None:
    model = TableModel(COLUMNS, rows_of(30))
    view = ModelView(model)
    view.sort_columns = [("team", False), ("qty", True), ("id", True)]
    model.columns = [Column("qty"), Column("id", type="int")]
    model._index_columns()
    model.reset([(1, 0), (2, 1), (2, 2)])
    assert view.sort_columns == [("qty", True), ("id", True)] and ids(view) == [2, 1, 0]


# -- sources ----------------------------------------------------------------------------------------------------------


class OneColumn(Model):
    """A source of a program written before there was more than one sort: ``order`` takes a pair apart. Its order of the
    sizes is its own, as that of a database can be."""

    SIZES = ("small", "medium", "large")

    def __init__(self, rows: list[tuple]) -> None:
        super().__init__()
        self.columns = [Column("size"), Column("n", type="int")]
        self.rows = rows
        self.asked: list[tuple[str, bool] | None] = []

    def count(self) -> int:
        return len(self.rows)

    def value(self, index: int, key: str) -> object:
        return self.rows[index][("size", "n").index(key)]

    def order(self, sort, texts, predicate):
        self.asked.append(sort)
        rows = [i for i in range(len(self.rows)) if all(needle in str(self.value(i, key)) for key, needle in texts.items())]
        if sort is not None:
            key, descending = sort
            rows.sort(key=lambda i: self.SIZES.index(self.rows[i][0]) if key == "size" else self.rows[i][1], reverse=descending)
        return rows


def test_a_source_that_knows_one_column_is_asked_as_before_and_the_view_does_the_rest() -> None:
    model = OneColumn([("large", 1), ("small", 5), ("medium", 2), ("small", 7), ("large", 3), ("small", 5)])
    view = ModelView(model)
    view.sort("size")
    view.sort(None)
    view.sort_columns = [("size", False), ("n", True)]
    assert model.asked == [("size", False), None, ("size", False)], "one question for each change, always one column or None"
    assert [view.source_index(row) for row in range(6)] == [3, 1, 5, 2, 4, 0]
    view.set_text_filter("size", "l")
    assert [view.source_index(row) for row in range(5)] == [3, 1, 5, 4, 0]
    model.rows[0] = ("large", 9)
    model.notify(Change("reset"))
    assert [view.source_index(row) for row in range(5)] == [3, 1, 5, 0, 4]


def test_a_source_can_take_all_the_columns_itself() -> None:
    class Database(OneColumn):
        def order_many(self, sorts, texts, predicate):
            self.asked.append(tuple(sorts))
            return [2, 0, 1]

    model = Database([("large", 1), ("small", 5), ("medium", 2)])
    view = ModelView(model)
    view.sort_columns = [("size", False), ("n", True)]
    assert model.asked == [(("size", False), ("n", True))] and [view.source_index(row) for row in range(3)] == [2, 0, 1]


def test_order_many_takes_none_one_or_several() -> None:
    model = TableModel(COLUMNS, rows_of(50))
    assert list(model.order_many([], {}, None)) == list(range(50))
    assert model.order_many([("qty", True)], {"city": "o"}, None) == model.order(("qty", True), {"city": "o"}, None)


def test_a_view_of_a_sorted_view_sorts_by_several_columns() -> None:
    rows = rows_of(40)
    inner = ModelView(TableModel(COLUMNS, rows))
    inner.sort("id", True)
    outer = ModelView(inner)
    outer.sort_columns = [("team", False), ("city", False)]
    assert ids(outer) == by_single_sorts(rows[::-1], [("team", False), ("city", False)])


# -- the grid -----------------------------------------------------------------------------------------------------------

SHIFT, CONTROL = 0x1, 0x4
_CLOCK = iter(range(1_000, 10**9, 5_000))


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("640x400+0+0")
    tk_root.errors = []
    tk_root.report_callback_exception = lambda *error: tk_root.errors.append(error[1])
    tk_root.update()
    yield tk_root
    assert tk_root.errors == []


def grid_of(screen: tk.Tk, **options) -> DataGrid:
    options.setdefault("model", TableModel(COLUMNS, rows_of(60)))
    grid = DataGrid(screen, **options)
    grid.pack(fill="both", expand=True)
    screen.update()
    return grid


def click(grid: DataGrid, key: str, state: int = 0, after: int = 0) -> int:
    """A click in the middle of a heading; returns its time. ``after`` makes it follow at once on a click at that time."""
    for tree, spans in ((grid.frozen_tree, grid._frozen_spans()), (grid.tree, grid._spans())):
        for name, left, width in spans:
            if name == key:
                x, moment = left + width // 2, after + 60 if after else next(_CLOCK)
                place = {"x": x, "y": 8, "rootx": tree.winfo_rootx() + x, "rooty": tree.winfo_rooty() + 8}
                tree.event_generate("<Button-1>", state=state, time=moment, **place)
                tree.event_generate("<ButtonRelease-1>", state=state | 0x100, time=moment + 10, **place)
                grid.update()
                return moment
    raise AssertionError(f"{key} does not show")


def press_key(grid: DataGrid, keysym: str, state: int = 0) -> None:
    grid.tree.focus_force()
    grid.update()
    grid.tree.event_generate("<KeyPress>", keysym=keysym, state=state)
    grid.update()


def picture(grid: DataGrid, key: str) -> str:
    found = grid._tree_of(key).heading(key, "image")
    return str(found[0] if isinstance(found, tuple) and found else found or "")


@pytest.mark.parametrize("frozen", [0, 1, 2])
def test_shift_click_adds_reverses_and_removes_a_column(screen: tk.Tk, frozen: int) -> None:
    grid = grid_of(screen, frozen=frozen)
    told: list[tuple] = []
    grid.on_sort = lambda key, descending: told.append((key, descending, len(grid.sort_columns)))
    seen = []
    for key, state in (("team", 0), ("qty", SHIFT), ("city", SHIFT), ("qty", SHIFT), ("qty", SHIFT), ("city", 0)):
        click(grid, key, state)
        seen.append(grid.sort_columns)
    team, qty, city = ("team", False), ("qty", False), ("city", False)
    assert seen == [[team], [team, qty], [team, qty, city], [team, ("qty", True), city], [team, city], [city]]
    assert told == [("team", False, 1), ("team", False, 2), ("team", False, 3), ("team", False, 3), ("team", False, 2), ("city", False, 1)]
    click(grid, "city", SHIFT)
    click(grid, "city", SHIFT)
    assert grid.sort_columns == [] and told[-1] == (None, False, 0)


@pytest.mark.parametrize("frozen", [0, 1])
def test_quick_shift_clicks_count_one_by_one(screen: tk.Tk, frozen: int) -> None:
    grid = grid_of(screen, frozen=frozen)
    click(grid, "qty")
    moment = click(grid, "team", SHIFT)
    moment = click(grid, "team", SHIFT, after=moment)
    assert grid.sort_columns == [("qty", False), ("team", True)]
    click(grid, "team", SHIFT, after=moment)
    assert grid.sort_columns == [("qty", False)]


def test_shift_click_respects_a_fixed_column_a_disabled_grid_and_sortable(screen: tk.Tk) -> None:
    grid = grid_of(screen, model=TableModel([*COLUMNS[:2], {"key": "city", "sortable": False}, COLUMNS[3]], rows_of(9)))
    click(grid, "team")
    click(grid, "city", SHIFT)
    assert grid.sort_columns == [("team", False)]
    grid.set_enabled(False)
    click(grid, "qty", SHIFT)
    assert grid.sort_columns == [("team", False)]
    grid.destroy()
    fixed = grid_of(screen, sortable=False)
    click(fixed, "qty", SHIFT)
    assert fixed.sort_columns == []


def test_the_headings_show_the_direction_and_the_place_of_each_sort(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.sort("team")
    alone = picture(grid, "team")
    grid.sort_columns = [("team", False), ("qty", False), ("city", True)]
    marks = [picture(grid, key) for key in ("team", "qty", "city")]
    assert alone and len({alone, *marks}) == 4 and "" not in marks and picture(grid, "id") == ""
    grid.sort_columns = [("team", False), ("qty", True), ("city", True)]
    assert picture(grid, "team") == marks[0] and picture(grid, "qty") != marks[1] and picture(grid, "city") == marks[2]
    grid.sort_columns = [("team", False)]
    assert picture(grid, "team") == alone and picture(grid, "qty") == "", "one sort looks as before, without a number"
    assert grid.tree.heading("team", "text") == "Team"


def test_f3_on_the_chosen_column_is_a_click_and_with_shift_a_shift_click(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    heard: list[str] = []
    screen.bind("<F3>", lambda _event: heard.append("F3"))
    press_key(grid, "F3")
    assert grid.sort_columns == [] and heard == ["F3"], "without a chosen column the key is the program's"
    press_key(grid, "Right", CONTROL)
    press_key(grid, "F3")
    press_key(grid, "Right", CONTROL)
    press_key(grid, "F3", SHIFT)
    press_key(grid, "F3", SHIFT)
    assert grid.sort_columns == [("team", False), ("qty", True)] and heard == ["F3"]
    assert grid._column_mark.winfo_ismapped()
    press_key(grid, "F3")
    assert grid.sort_columns == [("qty", False)], "a click makes it the only one"


def test_the_menu_adds_turns_and_removes_one_of_several_sorts(screen: tk.Tk) -> None:
    grid = grid_of(screen)

    def texts(key: str) -> dict[str, MenuItem]:
        return {item.text: item for item in grid._menu_items(key) if not isinstance(item, str)}

    assert "Sort ascending too" not in texts("qty") and "Stop sorting by this column" not in texts("qty")
    texts("team")["Sort ascending"].command()
    assert "Sort ascending too" not in texts("team") and texts("team")["Sort ascending"].checked
    texts("qty")["Sort descending too"].command()
    assert grid.sort_columns == [("team", False), ("qty", True)]
    assert texts("qty")["Sort descending too"].checked and not texts("team")["Sort ascending"].checked
    texts("team")["Sort descending too"].command()
    assert grid.sort_columns == [("team", True), ("qty", True)], "it keeps its place"
    texts("team")["Stop sorting by this column"].command()
    assert grid.sort_columns == [("qty", True)]
    texts("city")["Sort ascending too"].command()
    texts("city")["Remove the sort"].command()
    assert grid.sort_columns == []


def test_the_selection_and_the_groups_stay_with_their_rows(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.group_by("city")
    grid.select(grid.view_index_of(7))
    sorts = [("city", True), ("team", False), ("id", True)]
    grid.sort_columns = sorts
    assert [row[3] for row in grid.selected_rows] == [7] and grid.groups == ("city",)
    assert ids(grid.view) == by_single_sorts(rows_of(60), sorts)
    with pytest.raises(ValueError, match="gone"):
        grid.sort_columns = [("gone", False)]
    assert grid.sort_columns == sorts and [row[3] for row in grid.selected_rows] == [7]


# -- the saved layout ---------------------------------------------------------------------------------------------------


def test_a_layout_keeps_several_sorts_and_that_of_one_is_as_before(screen: tk.Tk) -> None:
    first, second = grid_of(screen), grid_of(screen)
    first.sort("team", True)
    assert first.column_layout()["sort"] == ["team", True] and "sort_then" not in first.column_layout()
    first.sort_columns = [("team", True), ("qty", False), ("id", True)]
    saved = json.loads(json.dumps(first.column_layout()))
    assert saved["sort"] == ["team", True] and saved["sort_then"] == [["qty", False], ["id", True]]
    told: list[tuple] = []
    second.on_sort = lambda *sort: told.append(sort)
    second.apply_column_layout(saved)
    second.apply_column_layout(saved)
    assert second.sort_columns == first.sort_columns and second.column_layout() == saved and told == [("team", True)]


def test_an_older_or_a_damaged_layout_loads(screen: tk.Tk) -> None:
    grid = grid_of(screen)
    grid.sort_columns = [("team", True), ("qty", False)]
    grid.apply_column_layout({"order": ["qty"]})
    assert len(grid.sort_columns) == 2, "a layout without a sort leaves it"
    grid.apply_column_layout({"sort": ["team", True]})
    assert grid.sort_columns == [("team", True)], "an old layout has one sort"
    grid.apply_column_layout({"sort": ["gone", True], "sort_then": [["qty", True], 4, ["qty", False], ["team"], [[], True], ["id", False]]})
    assert grid.sort_columns == [("qty", True), ("id", False)]
    grid.apply_column_layout({"sort": ["gone", True], "sort_then": 7})
    assert len(grid.sort_columns) == 2
    grid.apply_column_layout({"sort": None, "sort_then": [["qty", True]]})
    assert grid.sort_columns == []
