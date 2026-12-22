"""Regressions in the data widgets: edits that were lost, rows that were mixed up, files that were damaged."""

from __future__ import annotations

import datetime
import os
import stat
import tkinter as tk
from decimal import Decimal
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk

import pytest

from tkraft.bind import Binder
from tkraft.duallist import DualList
from tkraft.grid import DataGrid
from tkraft.model import Column, EditRefused, TableModel, feed_combobox, feed_listbox
from tkraft.propgrid import Field, PropertyGrid
from tkraft.records import attach, bind_field
from tkraft.table import MemoryTable, TableFileError, infer_type
from tkraft.tiles import TileView, wrap_caption
from tkraft.tree import CheckedList, CheckedTree, DataTree, MultiCombobox


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    """A window that collects the errors of Tk callbacks in ``errors``."""
    tk_root.deiconify()
    tk_root.geometry("700x400+0+0")
    tk_root.errors = []  # type: ignore[attr-defined]
    tk_root.report_callback_exception = lambda _kind, error, _trace: tk_root.errors.append(error)  # type: ignore
    tk_root.update()
    return tk_root


def packed(widget):
    widget.pack(fill="both", expand=True)
    widget.update()
    return widget


def key(widget: tk.Misc, keysym: str, state: int = 0) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    if widget.winfo_exists():
        widget.winfo_toplevel().update()


def letters(text: str = "abcdef") -> TableModel:
    return TableModel(rows=[{"a": letter, "n": n} for n, letter in enumerate(text)])


def typing(grid: DataGrid, row: int, column: str, text: str) -> tk.Entry:
    assert grid.edit(row, column)
    entry = grid.editor.widget
    entry.delete(0, tk.END)
    entry.insert(0, text)
    return entry


# -- records -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["index", "row", "fields"])
def test_a_column_may_have_the_name_of_an_argument(name: str) -> None:
    table = MemoryTable(columns=[name, "b"], rows=[{name: "1", "b": "keep"}])
    table.set_field(name, "9")
    assert table.post() and table.rows == [{name: "9", "b": "keep"}]


def test_update_still_takes_a_row_or_fields() -> None:
    model = letters("ab")
    model.update(0, row={"a": "x", "n": 5})
    model.update(index=1, a="y")
    assert model.rows == [{"a": "x", "n": 5}, {"a": "y", "n": 1}]


def test_deleting_another_row_keeps_the_pending_edit() -> None:
    table = MemoryTable(columns=["a"], rows=[{"a": letter} for letter in "abcd"])
    table.select(3)
    table.set_field("a", "EDIT")
    table.delete(2)
    assert table.modified and table.post()
    assert table.values_of("a") == ["a", "b", "EDIT"]


def test_cancelling_a_new_row_removes_that_row_after_others_moved_it() -> None:
    table = MemoryTable(columns=["a"], rows=[{"a": letter} for letter in "abc"])
    table.append()
    table.model.insert_rows(0, [{"a": "x"}, {"a": "y"}])
    table.model.remove(1)
    table.cancel_edit()
    assert table.values_of("a") == ["x", "a", "b", "c"]


def test_a_batch_leaves_the_current_row_inside_the_table() -> None:
    table = MemoryTable(columns=["a"], rows=[{"a": letter} for letter in "abcd"])
    heard: list[str] = []
    table.select(3)
    table.subscribe(heard.append)
    with table.model.batch():
        table.model.remove(0)
        table.model.remove(0)
    assert table.current == 1 and table.record == {"a": "d"} and heard == ["change"]


def test_saving_posts_the_field_that_is_being_typed_in(screen: tk.Tk, tmp_path: Path) -> None:
    table = MemoryTable(screen, columns=["a"], rows=[{"a": "old"}], source=str(tmp_path / "t.csv"))
    entry = packed(tk.Entry(screen))
    bind_field(entry, table, "a")
    entry.delete(0, tk.END)
    entry.insert(0, "NEW")
    screen.update()
    table.save()
    assert (tmp_path / "t.csv").read_text() == "a\nNEW\n"


# -- files -------------------------------------------------------------------------------------------------------


def test_saving_keeps_the_permissions_and_follows_a_link(tmp_path: Path) -> None:
    real, link = tmp_path / "real.csv", tmp_path / "link.csv"
    real.write_text("a\nx\n")
    real.chmod(0o640)
    link.symlink_to(real)
    table = MemoryTable(source=str(link))
    table.load()
    table.model.append({"a": "y"})
    assert table.save() == str(link)
    assert link.is_symlink() and real.read_text() == "a\nx\ny\n"
    assert stat.S_IMODE(real.stat().st_mode) == 0o640


def test_a_new_file_gets_the_usual_permissions(tmp_path: Path) -> None:
    (tmp_path / "plain").touch()
    MemoryTable(columns=["a"], source=str(tmp_path / "new.csv")).save()
    assert (tmp_path / "new.csv").stat().st_mode == (tmp_path / "plain").stat().st_mode


@pytest.mark.parametrize("encoding", ["latin-1", "no-such-encoding"])
def test_a_save_that_cannot_encode_is_explained_and_leaves_nothing(tmp_path: Path, encoding: str) -> None:
    table = MemoryTable(columns=["a"], rows=[{"a": "\u20ac"}], source=str(tmp_path / "x.csv"), encoding=encoding)
    with pytest.raises(TableFileError, match="Cannot write"):
        table.save()
    assert list(tmp_path.iterdir()) == []


def test_an_interrupted_save_removes_its_temporary_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupt(*_args: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "replace", interrupt)
    with pytest.raises(KeyboardInterrupt):
        MemoryTable(columns=["a"], source=str(tmp_path / "x.csv")).save()
    assert list(tmp_path.iterdir()) == []


def test_a_cell_the_csv_reader_refuses_is_explained(tmp_path: Path) -> None:
    table = MemoryTable(columns=["a"], rows=[{"a": "x" * 140_000}], source=str(tmp_path / "x.csv"))
    table.save()
    with pytest.raises(TableFileError, match="field limit"):
        table.load()


def test_codes_stay_text_when_types_are_worked_out(tmp_path: Path) -> None:
    path = tmp_path / "z.csv"
    text = 'zip,list,part,n,zero,x\n00501,"1,2",1_0,1,0,0.5\n02134,"3,4",2_0,2,7,1.25\n'
    path.write_text(text)
    table = MemoryTable(source=str(path))
    table.load()
    assert [column.type for column in table.model.columns] == ["text", "text", "text", "int", "int", "float"]
    table.save()
    assert path.read_text() == text
    assert infer_type(["1.10"]) == "float" and infer_type(["-007.5"]) == "text"


def test_a_comma_in_a_number_only_separates_thousands() -> None:
    price, count = Column("p", type="float"), Column("n", type="int")
    assert price.parse("-1,234,567.5") == -1234567.5 and count.parse("12,000") == 12000
    for column, text in ((price, "3,50"), (price, "1,2345"), (price, "1.5,000"), (count, "1,2"), (count, ",100")):
        with pytest.raises(ValueError, match="Enter a"):
            column.parse(text)


# -- the grid ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("column, value", [
    ({"key": "p", "type": "float", "format": ",.2f"}, 1.23456),
    ({"key": "p", "type": "float", "format": ".0%"}, 0.5),
    ({"key": "p", "type": "time"}, datetime.time(1, 2, 3)),
    ({"key": "p", "type": "datetime"}, datetime.datetime(2024, 1, 2, 3, 4, 5)),
    ({"key": "p"}, None),
])
def test_enter_without_typing_keeps_the_value(screen: tk.Tk, column: dict, value: object) -> None:
    grid = packed(DataGrid(screen, model=TableModel([column], [{"p": value}]), editable=True))
    edits: list[tuple] = []
    grid.on_edit = lambda *args: edits.append(args)
    grid.edit(0, "p")
    key(grid.editor._focus_target(), "Return")
    assert grid.editor is None and grid.model.value(0, "p") == value and edits == []


def test_an_open_editor_survives_changes_to_other_cells(screen: tk.Tk) -> None:
    grid = packed(DataGrid(screen, model=letters(), editable=True))
    entry = typing(grid, 2, "a", "typed")
    grid.model.update(4, n=99)
    grid.model.update(2, n=7)
    grid.model.append({"a": "z", "n": 9})
    assert grid.editor is not None and entry.get() == "typed"
    key(entry, "Return")
    assert grid.model.values("a") == ["a", "b", "typed", "d", "e", "f", "z"]


def test_an_open_editor_stays_on_its_record_when_rows_come_and_go_above(screen: tk.Tk) -> None:
    grid = packed(DataGrid(screen, model=letters(), editable=True))
    entry = typing(grid, 2, "a", "typed")
    before = entry.winfo_y()
    grid.model.insert_rows(0, [{"a": "x", "n": 0}, {"a": "y", "n": 0}])
    screen.update()
    assert entry.winfo_y() > before and entry.winfo_y() == grid.tree.bbox(grid._iids[4], "a")[1]
    grid.model.remove(0)
    key(entry, "Return")
    assert grid.model.values("a") == ["y", "a", "b", "typed", "d", "e", "f"]


def test_an_editor_pushed_out_of_sight_is_scrolled_back(screen: tk.Tk) -> None:
    grid = packed(DataGrid(screen, model=letters(), editable=True))
    entry = typing(grid, 5, "a", "typed")
    grid.model.insert_rows(0, [{"a": "new", "n": 0}] * 100)
    assert grid.first_visible <= 105 < grid.first_visible + grid.visible_rows
    key(entry, "Return")
    assert grid.model.value(105, "a") == "typed"


def test_an_editor_closes_when_its_record_goes(screen: tk.Tk) -> None:
    grid = packed(DataGrid(screen, model=letters("abc"), editable=True))
    typing(grid, 1, "a", "typed")
    grid.model.remove(1)
    assert grid.editor is None and grid.model.values("a") == ["a", "c"]


def test_a_row_that_a_change_moves_keeps_its_selection_and_editor(screen: tk.Tk) -> None:
    grid = packed(DataGrid(screen, model=letters("abcd"), editable=True))
    grid.sort("n")
    entry = typing(grid, 1, "a", "typed")
    told: list[list[int]] = []
    grid.on_select = told.append
    grid.model.update(1, n=50)
    assert grid.selection == [3] and grid.cursor == 3 and told == [[3]]
    key(entry, "Return")
    assert grid.model.values("a") == ["a", "typed", "c", "d"]


def test_tab_after_an_edit_that_moves_the_row_stays_on_the_record(screen: tk.Tk) -> None:
    grid = packed(DataGrid(screen, model=letters(), editable=True))
    grid.sort("a")
    key(typing(grid, 0, "a", "zz"), "Tab")
    screen.update()
    assert grid.cursor == 5 and grid.editor.widget.get() == "0"  # n of the record that was edited


def test_an_edit_that_moves_the_row_is_told_once_with_the_editor_closed(screen: tk.Tk) -> None:
    grid = packed(DataGrid(screen, model=letters(), editable=True))
    grid.sort("a")
    edits: list[tuple] = []

    def edited(*args: object) -> None:
        edits.append((*args, grid.editor))
        grid.sort("n")

    grid.on_edit = edited
    key(typing(grid, 0, "a", "zz"), "Return")
    assert edits == [(5, "a", "zz", None)]


def test_a_cell_out_of_view_is_scrolled_to_before_it_is_edited(screen: tk.Tk) -> None:
    model = TableModel(rows=[{f"column{n}": str(n) for n in range(25)}])
    grid = packed(DataGrid(screen, model=model, editable=True))
    for name in ("column20", "column1"):
        assert grid.edit(0, name)
        screen.update()
        entry = grid.editor.widget
        assert entry.winfo_x() >= 0 and entry.winfo_x() + entry.winfo_width() <= grid.tree.winfo_width()


def test_a_reset_without_the_sorted_column_shows_the_new_rows(screen: tk.Tk, tmp_path: Path) -> None:
    (tmp_path / "o.csv").write_text("z\nq\nr\n")
    table = MemoryTable(screen, rows=[{"a": letter} for letter in "abcde"], source=str(tmp_path / "o.csv"))
    grid = packed(DataGrid(screen, filter_row=True))
    attach(grid, table)
    grid.set_filter_text("a", "a")
    grid.sort("a")
    table.load()
    screen.update()
    assert screen.errors == [] and grid._keys == ["z"] and grid.row_count == 2 and grid.view.sort_state is None


def test_a_filter_that_stays_after_new_columns_shows_in_its_box(screen: tk.Tk) -> None:
    model = TableModel(["a"], [{"a": letter} for letter in "abc"])
    grid = packed(DataGrid(screen, model=model, filter_row=True))
    grid.set_filter_text("a", "b")
    model.columns = [Column("a"), Column("b")]
    model._index_columns()
    model.reset(model.rows)
    assert grid.row_count == 1 and grid._filter_entries["a"].get() == "b"


def test_space_toggles_a_check_box_cell_without_a_click(screen: tk.Tk) -> None:
    columns = [{"key": "done", "type": "bool"}]
    grid = packed(DataGrid(screen, model=TableModel(["name", *columns], [{"name": "x", "done": False}]), editable=True))
    key(grid.tree, "Down")
    key(grid.tree, "space")
    assert grid.model.value(0, "done") is True
    grid.destroy()
    tree = packed(DataTree(screen, columns=columns, nodes=[{"id": "a", "values": [False]}], editable=True))
    tree.select("a")
    key(tree.tree, "space")
    assert tree.get("a")["values"] == {"done": True}


def test_a_total_of_decimals_and_floats(screen: tk.Tk) -> None:
    model = TableModel(["p"], [{"p": Decimal("1.5")}, {"p": 0.1}])
    grid = packed(DataGrid(screen, model=model, footer=[{"key": "p"}]))
    assert screen.errors == [] and grid.totals_now() == {"p": Decimal("1.6")}


# -- cell editors ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("keysym", ["Return", "KP_Enter"])
def test_enter_accepts_in_every_editor(screen: tk.Tk, keysym: str) -> None:
    columns = [{"key": "size", "choices": "S, M"}, {"key": "due", "type": "date"}, {"key": "name"}]
    model = TableModel(columns, [{"size": "S", "due": None, "name": ""}])
    grid = packed(DataGrid(screen, model=model, editable=True))
    grid.edit(0, "size")
    grid.editor.widget.set("M")
    key(grid.editor.widget, keysym)
    assert grid.editor is None
    grid.edit(0, "due")
    grid.editor.widget.entry.insert(0, "2024-03-01")
    key(grid.editor.widget.entry, keysym)
    assert grid.editor is None
    key(typing(grid, 0, "name", "x"), keysym)
    assert grid.editor is None
    assert model.rows == [{"size": "M", "due": datetime.date(2024, 3, 1), "name": "x"}]


# -- disabled from the start ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", [DataGrid, TileView, DataTree, CheckedList, MultiCombobox])
def test_a_widget_can_start_disabled(screen: tk.Tk, kind: type) -> None:
    widget = packed(kind(screen, state="disabled"))
    assert not widget.enabled
    widget.set_enabled(True)
    assert widget.enabled


def test_a_grid_that_starts_disabled_ignores_keys_and_a_multi_combobox_stays_shut(screen: tk.Tk) -> None:
    grid = packed(DataGrid(screen, model=letters(), state="disabled", filter_row=True))
    key(grid.tree, "Down")
    assert grid.selection == [] and str(grid._filter_entries["a"].cget("state")) == "disabled"
    box = packed(MultiCombobox(screen, items=["a"], state="disabled"))
    box._toggle()
    assert not box.is_open


# -- trees and checked lists ---------------------------------------------------------------------------------------


class Refusing(TableModel):
    def set_value(self, index: int, key: str, value: object) -> None:
        raise EditRefused("The database said no.")


def test_a_tree_shows_why_the_model_refused_an_edit(screen: tk.Tk) -> None:
    tree = packed(DataTree(screen, model=Refusing(rows=[{"id": "1", "name": "a", "v": "x"}]), editable=True))
    tree.edit("1", "v")
    tree.editor.widget.insert(0, "q")
    key(tree.editor.widget, "Return")
    assert screen.errors == [] and tree.editor.error == "The database said no."


@pytest.mark.parametrize("ids", [True, False])
def test_a_tree_editor_stays_on_its_record(screen: tk.Tk, ids: bool) -> None:
    rows = [{"id": f"k{n}", "name": f"n{n}", "v": str(n)} for n in range(5)]
    if not ids:
        rows = [{"name": row["name"], "v": row["v"]} for row in rows]
    model = TableModel(rows=rows)
    tree = packed(DataTree(screen, model=model, editable=True))
    tree.edit(tree.child_ids()[2], "v")
    entry = tree.editor.widget
    entry.delete(0, tk.END)
    entry.insert(0, "typed")
    model.insert(0, {"id": "new", "name": "new", "v": "new"})
    model.remove(1)
    assert tree.editor is not None and entry.winfo_exists()
    key(entry, "Return")
    assert model.values("v") == ["new", "1", "typed", "3", "4"]
    tree.edit(tree.child_ids()[2], "v")
    model.remove(2)
    assert tree.editor is None and model.values("v") == ["new", "1", "3", "4"]


def test_node_ids_may_be_zero_parents_none_and_made_up_ids_never_collide(screen: tk.Tk) -> None:
    tree = DataTree(screen, nodes=[{"id": 0, "parent": None, "text": "r"}, {"id": 1, "parent": 0, "text": "k"}])
    assert tree.child_ids() == ["0"] and tree.child_ids("0") == ["1"]
    mixed = DataTree(screen, nodes=[{"text": "auto"}, {"id": "n1", "text": "named"}])
    assert len(mixed.child_ids()) == 2 and mixed.get("n1")["text"] == "named"


def test_loading_checked_nodes_looks_at_each_node_a_few_times(screen: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    looks = [0]
    original = CheckedTree.state

    def counted(self: CheckedTree, iid: str) -> str:
        looks[0] += 1
        return original(self, iid)

    monkeypatch.setattr(CheckedTree, "state", counted)
    children = [{"id": f"c{n}", "parent": "p", "text": "c", "checked": n > 0} for n in range(300)]
    tree = CheckedTree(screen, nodes=[{"id": "p", "text": "p"}, *children])
    assert looks[0] < 10 * 300 and original(tree, "p") == "mixed"


def test_a_checked_list_with_a_model_takes_its_first_value(screen: tk.Tk) -> None:
    model = TableModel(["a"], [{"a": "x"}, {"a": "y"}])
    assert CheckedList(screen, model=model, value=["y"]).value == ["y"]


def test_a_multi_combobox_takes_a_tuple_font_and_repeated_items(screen: tk.Tk) -> None:
    box = MultiCombobox(screen, items=["a", "a", "b"], value=["a"], font=("Helvetica", 12))
    box.pack()
    screen.update()
    box._toggle()
    screen.update()
    assert screen.errors == [] and box.is_open and box.items == ["a", "b"]
    box.close_list()


# -- tiles ---------------------------------------------------------------------------------------------------------


def test_the_anchor_of_a_tile_selection_follows_its_tile(screen: tk.Tk) -> None:
    model = TableModel(["a"], [{"a": str(n)} for n in range(10)])
    view = packed(TileView(screen, model=model, selectmode="extended"))
    view.select(2)
    model.insert(0, {"a": "new"})
    view.select(4, extend=True)
    assert view.selection == [3, 4]
    view.select(10)
    model.remove(5, 6)
    view.select(1, extend=True)
    assert view.selection == [1] and view.selected_items == [{"text": "0", "image": ""}]


def test_the_tiles_keep_their_font_loaded_between_redraws(screen: tk.Tk) -> None:
    view = packed(TileView(screen, items=["one"]))
    users = [child for child in view.winfo_children() if child.winfo_class() == "Label" and not child.cget("image")]  # the corners are pictures
    assert [str(label.cget("font")) for label in users] == [view._font.name]
    view.apply_palette(None)
    assert [str(label.cget("font")) for label in users] == [view._font.name]


def test_a_long_word_is_wrapped_in_few_measurements(tk_root: tk.Tk) -> None:
    font = tkfont.Font(root=tk_root, family="DejaVu Sans", size=10)
    calls = [0]

    class Counting:
        def measure(self, text: str) -> int:
            calls[0] += 1
            return font.measure(text)

    lines = wrap_caption(Counting(), "iW" * 200, 80).split("\n")  # type: ignore[arg-type]
    assert calls[0] < 100 and len(lines) == 2 and lines[1].endswith("\u2026")
    assert font.measure(lines[0]) <= 80 < font.measure(lines[0] + "iW")


# -- dual list -------------------------------------------------------------------------------------------------------


def test_adding_all_works_out_the_available_items_a_fixed_number_of_times(
    screen: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    dual = DualList(screen, items=[str(n) for n in range(200)], selected=[str(n) for n in range(100)])
    reads = [0]
    original = DualList.available

    def counted(self: DualList) -> list[str]:
        reads[0] += 1
        return original.fget(self)  # type: ignore[misc]

    monkeypatch.setattr(DualList, "available", property(counted))
    dual.add_all()
    assert len(dual.value) == 200 and reads[0] < 10


def test_moving_an_item_keeps_the_place_in_the_list(screen: tk.Tk) -> None:
    dual = packed(DualList(screen, items=[f"item {n}" for n in range(300)]))
    box = dual.available_box
    box.top = 200
    box.chosen = [205]
    box.current = 205
    dual.add_selected()
    assert box.top == 200 and box.current == 205


def test_a_dual_list_takes_a_model_with_repeated_texts_and_lets_it_go(screen: tk.Tk) -> None:
    model = TableModel(["a"], [{"a": "x"}])
    dual = DualList(screen)
    dual.model = model
    model.extend([{"a": "x"}, {"a": "y"}])
    assert screen.errors == [] and dual.items == ["x", "y"]
    dual.model = None
    assert dual.items == []


# -- property grid ----------------------------------------------------------------------------------------------------


def test_an_emptied_whole_number_is_refused(screen: tk.Tk) -> None:
    target = {"n": 5, "m": 5}
    grid = packed(PropertyGrid(screen, target=target, fields=[Field("n", "int"), Field("m", "int", minimum=1)]))
    refused: list[tuple[str, str]] = []
    grid.on_invalid = lambda *args: refused.append(args)
    for name in ("n", "m"):
        editor = grid._rows[name].editor
        editor.focus_force()
        editor.delete(0, tk.END)
        key(editor, "Return")
    grid.set_value("n", float("inf"))
    grid.set_value("n", 2.5)
    assert target == {"n": 5, "m": 5}
    assert refused == [
        ("n", "a whole number is needed"), ("m", "a whole number is needed"),
        ("n", "inf is not a whole number"), ("n", "2.5 is not a whole number"),
    ]


def test_a_whole_number_the_target_does_not_have_yet_is_an_empty_box(screen: tk.Tk) -> None:
    target = {"n": None}
    grid = PropertyGrid(screen, target=target, fields=[Field("n", "int", minimum=1)])
    assert grid.value == {"n": None}
    grid.set_value("n", 3)
    assert target == {"n": 3}


# -- bindings -----------------------------------------------------------------------------------------------------


class Person:
    def __init__(self) -> None:
        self.tags = ["a"]
        self._age = 5

    @property
    def age(self) -> int:
        return self._age

    @age.setter
    def age(self, value: int) -> None:
        if value < 0:
            raise ValueError("The age cannot be negative.")
        self._age = value


def test_a_list_that_changes_in_place_reaches_the_control_and_the_expressions(screen: tk.Tk) -> None:
    person, form = Person(), tk.Frame(screen)
    binder, entry, button = Binder(form), tk.Entry(form), tk.Button(form)
    binder.add(entry, "tags")
    binder.expression(button, "enabled", "'b' in model.tags")
    binder.bind(person)
    assert str(button.cget("state")) == "disabled"
    person.tags.append("b")
    binder.sync()
    assert entry.get() == "a, b" and str(button.cget("state")) == "normal"


def test_a_value_the_object_refuses_marks_the_field(screen: tk.Tk) -> None:
    person, form = Person(), tk.Frame(screen)
    text = tk.StringVar(screen)
    binder = Binder(form)
    entry = binder.add(tk.Entry(form, textvariable=text), "age")
    binder.bind(person)
    text.set("-3")
    assert screen.errors == [] and person.age == 5 and entry.problem == "The age cannot be negative."
    text.set("7")
    assert person.age == 7 and entry.problem == ""


# -- lists fed by a model -------------------------------------------------------------------------------------------


def test_a_feed_may_start_without_rows(screen: tk.Tk) -> None:
    model = TableModel()
    listbox, combobox = tk.Listbox(screen), ttk.Combobox(screen)
    feed_listbox(listbox, model)
    feed_combobox(combobox, model)
    model.append("first")
    assert screen.errors == [] and listbox.get(0, tk.END) == ("first",) and combobox.cget("values") == ("first",)


@pytest.mark.parametrize("keysym", ["Return", "Escape"])
def test_the_arrow_keys_work_after_a_cell_editor_closes(screen: tk.Tk, keysym: str) -> None:
    table = packed(DataGrid(screen, model=TableModel(["a"], [{"a": "x"}, {"a": "y"}]), editable=True))
    table.select(0)
    table.edit(0, "a")
    key(table.editor.widget, keysym)
    assert screen.focus_get() is table.tree


def test_on_edit_can_open_the_next_editor(screen: tk.Tk) -> None:
    rows = TableModel(["a", "b"], [{"a": f"a{n}", "b": f"b{n}"} for n in range(4)])
    table = packed(DataGrid(screen, model=rows, editable=True))
    table.on_edit = lambda row, column, _value: table.edit(row + 1, column) if row == 0 else None
    table.edit(0, "a")
    for text in ("X", "Y"):
        field = table.editor.widget
        field.delete(0, "end")
        field.insert(0, text)
        table.editor.finish(True)
        screen.update()
    assert rows.values("a") == ["X", "Y", "a2", "a3"]


@pytest.mark.parametrize("new_row", [True, False])
def test_autosave_leaves_an_unfinished_edit_alone(screen: tk.Tk, tmp_path: Path, new_row: bool) -> None:
    path = tmp_path / "t.csv"
    path.write_text("a,b\nx,y\nq,r\n")
    rows = MemoryTable(screen, source=str(path), autosave=True)
    if not rows.count:
        rows.load()
    if new_row:
        rows.append()
    else:
        rows.set_field("a", "1")
        rows.next()
    screen.update()
    rows.set_field("a", "half")
    screen.update()
    rows.cancel_edit()
    screen.update()
    first = "x" if new_row else "1"
    assert rows.model.values("a") == [first, "q"]
    assert path.read_text() == f"a,b\n{first},y\nq,r\n"


def test_autosave_that_waited_for_an_edit_runs_after_its_cancel(screen: tk.Tk, tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text("a,b\nx,y\nq,r\n")
    rows = MemoryTable(screen, source=str(path), autosave=True)
    if not rows.count:
        rows.load()
    rows.set_field("a", "1")
    rows.next()
    rows.set_field("a", "half")  # before the save that the post asked for
    screen.update()
    rows.cancel_edit()
    screen.update()
    assert path.read_text() == "a,b\n1,y\nq,r\n"
