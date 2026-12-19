"""RecordSet: the current row, pending edits, bound controls and a grid that follows."""

from __future__ import annotations

import datetime
import tkinter as tk

import pytest

from tkraft import records
from tkraft.fields import RadioGroup
from tkraft.grid import DataGrid
from tkraft.model import EditRefused
from tkraft.pickers import DateField
from tkraft.table import MemoryTable

COLUMNS = [
    {"key": "name", "heading": "Name"},
    {"key": "qty", "type": "int"},
    {"key": "fresh", "type": "bool"},
    {"key": "due", "type": "date"},
    {"key": "size"},
    {"key": "total", "type": "int", "formula": "qty * 2"},
]
ROWS = [
    {"name": "pear", "qty": 3, "fresh": True, "due": datetime.date(2030, 1, 2), "size": "S"},
    {"name": "fig", "qty": 5, "fresh": False, "due": None, "size": "L"},
    {"name": "plum", "qty": 7, "fresh": True, "due": datetime.date(2030, 3, 4), "size": "M"},
]


@pytest.fixture
def table(tk_root: tk.Tk) -> MemoryTable:
    tk_root.deiconify()
    tk_root.geometry("600x400+0+0")
    errors: list[Exception] = []
    made = MemoryTable(tk_root, "t", columns=COLUMNS, rows=[dict(r) for r in ROWS])
    made.on_error = lambda _source, error: errors.append(error)
    made.errors = errors  # type: ignore[attr-defined]
    return made


def test_moving_changes_the_current_row_and_tells_listeners(table: MemoryTable) -> None:
    heard: list[str] = []
    table.subscribe(heard.append)
    assert table.current == 0 and table.record["name"] == "pear"
    assert table.next() and table.record["name"] == "fig"
    assert table.last() and table.current == 2
    assert table.next()  # stays on the last row, no error
    assert table.prior() and table.first() and table.current == 0
    assert heard.count("move") >= 3


def test_an_edit_waits_for_post_and_cancel_drops_it(table: MemoryTable) -> None:
    table.set_field("name", "pear 2")
    assert table.modified and table.field("name") == "pear 2" and table.row["name"] == "pear 2"
    assert table.model.value(0, "name") == "pear"  # not stored yet
    table.cancel_edit()
    assert not table.modified and table.field("name") == "pear"
    table.row["qty"] = 9
    assert table.post()
    assert table.model.value(0, "qty") == 9 and table.model.value(0, "total") == 18


def test_moving_away_posts_the_pending_edit(table: MemoryTable) -> None:
    table.set_field("name", "pear 2")
    assert table.next()
    assert table.model.value(0, "name") == "pear 2"


def test_a_calculated_field_cannot_be_set(table: MemoryTable) -> None:
    with pytest.raises(records.RecordError, match="calculated"):
        table.set_field("total", 1)
    assert table.readonly("total") and not table.readonly("name")


def test_append_post_cancel_and_delete(table: MemoryTable) -> None:
    assert table.append(name="kiwi") and table.current == 3 and table.inserting
    table.set_field("qty", 1)
    assert table.post() and table.model.count() == 4 and not table.inserting
    assert table.model.record_dict(3)["name"] == "kiwi"
    assert table.append() and table.model.count() == 5
    table.cancel_edit()
    assert table.model.count() == 4
    table.first()
    assert table.delete() and table.model.count() == 3 and table.record["name"] == "fig"
    assert not table.delete(99)


def test_a_refused_post_keeps_the_edit_stays_on_the_row_and_reports(table: MemoryTable) -> None:
    def refuse() -> None:
        raise EditRefused("The database said no.")

    table._write = refuse  # type: ignore[method-assign]
    table.set_field("name", "kept")
    assert not table.post() and table.modified and table.field("name") == "kept"
    assert not table.next() and table.current == 0  # the move is refused so the edit is not lost
    assert [str(e) for e in table.errors] == ["The database said no.", "The database said no."]  # type: ignore[attr-defined]
    assert table.error == "The database said no."


def test_a_bound_entry_shows_the_field_and_posts_when_it_loses_focus(tk_root: tk.Tk, table: MemoryTable) -> None:
    entry = tk.Entry(tk_root)
    entry.pack()
    records.bind_field(entry, table, "name")
    other = tk.Entry(tk_root)
    other.pack()
    tk_root.update()
    assert entry.get() == "pear"
    table.next()
    assert entry.get() == "fig"
    entry.focus_force()
    tk_root.update()
    entry.delete(0, "end")
    entry.insert(0, "figs")
    assert table.modified and table.model.value(1, "name") == "fig"  # typing waits
    other.focus_force()
    tk_root.update()
    assert not table.modified and table.model.value(1, "name") == "figs"


def test_a_bound_entry_keeps_its_text_and_takes_focus_back_when_the_post_fails(tk_root: tk.Tk, table: MemoryTable) -> None:
    table._write = lambda: (_ for _ in ()).throw(EditRefused("nope"))  # type: ignore[method-assign]
    entry, other = tk.Entry(tk_root), tk.Entry(tk_root)
    entry.pack()
    other.pack()
    records.bind_field(entry, table, "name")
    entry.focus_force()
    tk_root.update()
    entry.delete(0, "end")
    entry.insert(0, "typed")
    other.focus_force()
    tk_root.update()
    tk_root.update()
    assert entry.get() == "typed" and table.modified
    assert tk_root.focus_get() is entry


def test_typed_columns_convert_and_a_bad_number_is_not_written(tk_root: tk.Tk, table: MemoryTable) -> None:
    entry = tk.Entry(tk_root)
    entry.pack()
    records.bind_field(entry, table, "qty")
    entry.focus_force()
    entry.delete(0, "end")
    entry.insert(0, "12")
    tk_root.update()
    entry.event_generate("<FocusOut>")
    tk_root.update()
    assert table.model.value(0, "qty") == 12
    entry.delete(0, "end")
    entry.insert(0, "twelve")
    tk_root.update()
    assert not table.modified and "whole number" in table.error and table.model.value(0, "qty") == 12
    entry.event_generate("<FocusOut>")
    tk_root.update()
    assert table.errors and "whole number" in str(table.errors[-1]) and entry.get() == "twelve"  # type: ignore[attr-defined]


def test_discrete_controls_post_at_once(tk_root: tk.Tk, table: MemoryTable) -> None:
    flag = tk.IntVar(tk_root)
    check = tk.Checkbutton(tk_root, variable=flag)
    check.pack()
    records.bind_field(check, table, "fresh")
    group = RadioGroup(tk_root, items=["S", "M", "L"])
    group.pack()
    records.bind_field(group, table, "size")
    day = DateField(tk_root)
    day.pack()
    records.bind_field(day, table, "due")
    tk_root.update()
    assert flag.get() == 1 and group.value == "S" and day.value == datetime.date(2030, 1, 2)
    flag.set(0)
    group.value = "L"
    day.value = datetime.date(2031, 5, 6)
    tk_root.update()
    assert table.model.record_dict(0)["fresh"] is False
    assert table.model.value(0, "size") == "L" and table.model.value(0, "due") == datetime.date(2031, 5, 6)
    table.next()
    assert flag.get() == 0 and group.value == "L" and day.value is None


def test_a_bound_listbox_selects_the_item_and_writes_the_choice(tk_root: tk.Tk, table: MemoryTable) -> None:
    box = tk.Listbox(tk_root, exportselection=False)
    box.pack()
    for item in ("S", "M", "L"):
        box.insert("end", item)
    records.bind_field(box, table, "size")
    tk_root.update()
    assert box.curselection() == (0,)
    box.selection_clear(0, "end")
    box.selection_set(1)
    box.event_generate("<<ListboxSelect>>")
    tk_root.update()
    assert table.model.value(0, "size") == "M"
    table.last()
    assert box.curselection() == (1,)  # plum is M


def test_controls_are_off_when_there_is_no_row_or_the_field_is_calculated(tk_root: tk.Tk) -> None:
    empty = MemoryTable(tk_root, "e", columns=COLUMNS)
    entry, total = tk.Entry(tk_root), tk.Entry(tk_root)
    entry.pack()
    total.pack()
    records.bind_field(entry, empty, "name")
    records.bind_field(total, empty, "total")
    tk_root.update()
    assert str(entry.cget("state")) == "disabled"
    empty.append(name="x", qty=2)
    tk_root.update()
    assert str(entry.cget("state")) == "normal" and str(total.cget("state")) == "disabled" and total.get() == "4"


def test_a_wrong_column_is_named(tk_root: tk.Tk, table: MemoryTable) -> None:
    with pytest.raises(KeyError, match="nope"):
        records.bind_field(tk.Entry(tk_root), table, "nope")


def test_a_grid_and_the_current_row_follow_each_other(tk_root: tk.Tk, table: MemoryTable) -> None:
    grid = DataGrid(tk_root)
    grid.pack(fill="both", expand=True)
    seen: list[list[int]] = []
    grid.on_select = seen.append
    detach = records.attach(grid, table)
    tk_root.update()
    assert grid.selection == [0]
    table.last()
    tk_root.update()
    assert grid.selection == [2]
    grid.select(1)
    tk_root.update()
    assert table.current == 1 and seen
    table.set_field("name", "edited")
    grid.sort_by("name")  # the order changes: the grid row index differs from the source row
    grid.select(grid.view_index_of(2))
    tk_root.update()
    assert table.current == 2 and table.model.value(1, "name") == "edited"
    detach()


def test_the_grid_returns_to_the_row_when_the_move_is_refused(tk_root: tk.Tk, table: MemoryTable) -> None:
    grid = DataGrid(tk_root)
    grid.pack(fill="both", expand=True)
    records.attach(grid, table)
    tk_root.update()
    table._write = lambda: (_ for _ in ()).throw(EditRefused("nope"))  # type: ignore[method-assign]
    table.set_field("name", "kept")
    grid.select(2)
    tk_root.update()
    assert table.current == 0 and grid.selection == [0]


def test_a_failing_listener_does_not_stop_the_others(table: MemoryTable) -> None:
    heard: list[str] = []
    table.subscribe(lambda _e: 1 / 0)
    table.subscribe(heard.append)
    table.next()
    assert "move" in heard


def test_typing_a_number_is_not_rewritten_under_the_cursor(tk_root: tk.Tk, table: MemoryTable) -> None:
    entry = tk.Entry(tk_root)
    entry.pack()
    records.bind_field(entry, table, "qty")
    tk_root.update()
    entry.delete(0, "end")
    for letter in "12":
        entry.insert("end", letter)
        tk_root.update()
        assert entry.get() == "12"[: len(entry.get())]
    table2 = MemoryTable(tk_root, "f", columns=[{"key": "x", "type": "float"}], rows=[{"x": 1.0}])
    other = tk.Entry(tk_root)
    other.pack()
    records.bind_field(other, table2, "x")
    other.delete(0, "end")
    for letter in "2.50":
        other.insert("end", letter)
        tk_root.update()
    assert other.get() == "2.50"  # not "2.5" or "2.0" half way through


def test_a_field_of_a_query_that_has_not_answered_yet_binds_and_a_missing_column_is_reported_once(tk_root: tk.Tk) -> None:

    table = MemoryTable(tk_root, "late")
    errors: list[Exception] = []
    table.on_error = lambda _t, error: errors.append(error)
    entry = tk.Entry(tk_root)
    entry.pack()
    records.bind_field(entry, table, "name")  # no columns yet: nothing to check against
    assert errors == []
    table.model.columns = [__import__("tkraft.model", fromlist=["Column"]).Column("other")]
    table.model._index_columns()
    table.model.reset([{"other": 1}, {"other": 2}])
    table.first()
    table.next()
    assert len(errors) == 1 and "no column 'name'" in str(errors[0])


def test_an_image_box_shows_the_picture_whose_path_is_in_the_field(tk_root: tk.Tk, tmp_path) -> None:
    from tkraft.lookup import ImageBox

    picture = tk.PhotoImage(master=tk_root, width=8, height=8)
    picture.put("red", to=(0, 0, 8, 8))
    picture.write(str(tmp_path / "a.png"), format="png")
    table = MemoryTable(tk_root, "p", columns=[{"key": "name"}, {"key": "photo"}], rows=[{"name": "a", "photo": "a.png"}, {"name": "b", "photo": ""}])
    box = ImageBox(tk_root, base_dir=str(tmp_path))
    box.pack()
    records.bind_field(box, table, "photo")
    tk_root.update()
    assert box.value == "a.png" and box._image is not None
    table.next()
    assert box.value == "" and box._image is None and box.cget("text") == "(no image)"


def test_a_checked_list_and_a_multi_combobox_show_and_write_a_comma_separated_field(tk_root: tk.Tk) -> None:
    from tkraft.tree import CheckedList

    table = MemoryTable(tk_root, "t", columns=[{"key": "tags"}], rows=[{"tags": "a,c"}, {"tags": ""}])
    table.on_error = lambda _s, error: None
    checks = CheckedList(tk_root, items=["a", "b", "c"])
    checks.pack()
    records.bind_field(checks, table, "tags")
    tk_root.update()
    assert checks.value == ["a", "c"]
    checks.value = ["b"]
    tk_root.update()
    assert table.field("tags") == "b"
    table.next()
    assert checks.value == []


def test_a_multi_combobox_binds_the_same_way(tk_root: tk.Tk) -> None:
    from tkraft.tree import MultiCombobox

    table = MemoryTable(tk_root, "t", columns=[{"key": "tags"}], rows=[{"tags": "b"}])
    combo = MultiCombobox(tk_root, items=["a", "b", "c"])
    combo.pack()
    records.bind_field(combo, table, "tags")
    tk_root.update()
    assert combo.value == ["b"]
    combo.value = ["a", "c"]
    tk_root.update()
    assert table.field("tags") == "a,c"
