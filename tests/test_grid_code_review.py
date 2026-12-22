"""Faults that a review of the grid and the code editor found: each test failed before its fix."""

from __future__ import annotations

import csv
import io
import os
import tempfile
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from tkraft.codeview import SQL, CodeEditor, Marker
from tkraft.grid import DataGrid
from tkraft.model import TableModel


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("600x400+0+0")
    tk_root.errors = []
    tk_root.report_callback_exception = lambda *error: tk_root.errors.append(error[1])
    tk_root.update()
    yield tk_root
    assert tk_root.errors == []


def grid_of(screen: tk.Tk, columns: list[dict[str, Any]], rows: list[dict[str, Any]], **options: Any) -> DataGrid:
    grid = DataGrid(screen, model=TableModel(columns, rows), **{"editable": True, **options})
    grid.pack(fill="both", expand=True)
    screen.update()
    return grid


def names(count: int = 5) -> list[dict[str, Any]]:
    return [{"name": f"row {n}", "read": False, "star": False} for n in range(count)]


NAMES = [{"key": "name"}, {"key": "read", "type": "bool"}, {"key": "star", "type": "bool"}]


def type_in(grid: DataGrid, text: str, key: str = "Return") -> None:
    entry = grid.editor._focus_target()
    entry.focus_force()
    grid.update()
    entry.delete(0, "end")
    entry.insert(0, text)
    entry.event_generate(f"<{key}>")
    grid.update()


def click(grid: DataGrid, position: int, key: str) -> None:
    x, y, width, height = grid.tree.bbox(grid._iids[position], key)
    grid.tree.event_generate("<Button-1>", x=x + width // 2, y=y + height // 2)
    grid.update()


def starred(grid: DataGrid) -> list[str]:
    return [row["name"] for row in grid.model.rows if row["star"]]


# -- the grid: which record is meant while handlers of the program run ------------------------------------------------


def test_a_value_goes_to_its_record_when_rows_come_in_during_validation(screen: tk.Tk) -> None:
    grid = grid_of(screen, NAMES, names())
    grid.on_validate = lambda row, key, value: grid.model.insert(0, {"name": "new"})
    grid.edit(3, "name")
    type_in(grid, "changed")
    assert [row["name"] for row in grid.model.rows] == ["new", "row 0", "row 1", "row 2", "changed", "row 4"]


def test_a_value_is_dropped_when_its_record_goes_during_validation(screen: tk.Tk) -> None:
    grid = grid_of(screen, NAMES, names())
    grid.on_validate = lambda row, key, value: grid.model.remove(3)
    grid.edit(3, "name")
    type_in(grid, "changed")
    assert [row["name"] for row in grid.model.rows] == ["row 0", "row 1", "row 2", "row 4"] and grid.editor is None


def test_tab_goes_on_in_the_same_record_when_on_edit_adds_a_row(screen: tk.Tk) -> None:
    grid = grid_of(screen, [{"key": "name"}, {"key": "note"}], [{"name": f"row {n}", "note": ""} for n in range(5)])
    grid.on_edit = lambda row, key, value: grid.model.insert(0, {"name": "log", "note": ""})
    grid.edit(2, "name")
    type_in(grid, "changed", "Tab")
    assert grid.editor is not None and grid._edit_key == "note" and grid.view.value(grid._edit_row, "name") == "changed"


def test_a_click_on_a_check_box_changes_the_record_that_was_clicked(screen: tk.Tk) -> None:
    """on_select marks the row as read, and the sort on that column moves it away from under the pointer."""
    grid = grid_of(screen, NAMES, names())
    grid.sort("read")
    grid.on_select = lambda rows: [grid.model.update(grid.view.source_index(row), read=True) for row in rows if not grid.view.value(row, "read")]
    click(grid, 1, "star")
    assert starred(grid) == ["row 1"]


def test_a_click_that_ends_an_edit_means_the_row_that_was_under_the_pointer(screen: tk.Tk) -> None:
    grid = grid_of(screen, NAMES, names())
    grid.sort("name")
    grid.edit(0, "name")
    entry = grid.editor._focus_target()
    entry.delete(0, "end")
    entry.insert(0, "zebra")  # goes to the end: the rows under it move up
    click(grid, 2, "star")
    assert starred(grid) == ["row 2"] and [row["name"] for row in grid.selected_rows] == ["row 2"]


def test_edit_opens_on_the_record_that_was_asked_for(screen: tk.Tk) -> None:
    grid = grid_of(screen, NAMES, names())
    grid.sort("read")
    grid.on_select = lambda rows: [grid.model.update(grid.view.source_index(row), read=True) for row in rows if not grid.view.value(row, "read")]
    assert grid.edit(1, "name")
    assert grid.editor.widget.get() == "row 1" and grid.view.value(grid._edit_row, "name") == "row 1"


def test_a_program_that_reads_its_rows_again_on_each_selection_can_still_be_edited(screen: tk.Tk) -> None:
    grid = grid_of(screen, NAMES, names())
    grid.on_select = lambda rows: grid.model.reset(names()) if rows else None
    click(grid, 1, "star")
    assert starred(grid) == ["row 1"]
    assert grid.edit(2, "name") and grid.editor.widget.get() == "row 2"


def test_a_double_click_activates_the_record_that_was_clicked(screen: tk.Tk) -> None:
    grid = grid_of(screen, NAMES, names(), editable=False)
    grid.sort("read")
    grid.on_select = lambda rows: [grid.model.update(grid.view.source_index(row), read=True) for row in rows if not grid.view.value(row, "read")]
    activated = []
    grid.on_activate = lambda row: activated.append(grid.view.value(row, "name"))
    x, y, _width, height = grid.tree.bbox(grid._iids[1], "name")
    for _ in range(2):  # two presses at one place and time are a double click to Tk
        grid.tree.event_generate("<ButtonPress-1>", x=x + 5, y=y + height // 2, time=5_000)
        grid.tree.event_generate("<ButtonRelease-1>", x=x + 5, y=y + height // 2, time=5_000)
    assert activated == ["row 1"]


def test_a_refused_value_stays_open_when_rows_come_in_meanwhile(screen: tk.Tk) -> None:
    grid = grid_of(screen, NAMES, names())

    def refuse(row: int, key: str, value: Any) -> str:
        grid.model.insert(0, {"name": "new"})
        return "Taken"

    grid.on_validate = refuse
    grid.edit(1, "name")
    type_in(grid, "changed")
    assert screen.errors == []
    assert grid.editor is not None and grid.editor.error == "Taken" and grid._edit_row == 2


def test_a_reset_during_a_refused_validation_is_no_error(screen: tk.Tk) -> None:
    grid = grid_of(screen, NAMES, names())

    def refuse(row: int, key: str, value: Any) -> str:
        grid.model.reset(names(2))
        return "Taken"

    grid.on_validate = refuse
    grid.edit(1, "name")
    type_in(grid, "changed")
    assert screen.errors == [] and grid.editor is None


def test_a_question_in_on_validate_is_asked_once(screen: tk.Tk) -> None:
    grid = grid_of(screen, NAMES, names())
    asked = []

    def ask(row: int, key: str, value: Any) -> None:
        asked.append(value)
        if len(asked) > 3:
            return
        window = tk.Toplevel(screen)
        answer = tk.Entry(window)
        answer.pack()
        window.update()
        answer.focus_force()  # the cell loses the keyboard
        window.update()
        window.destroy()

    grid.on_validate = ask
    grid.edit(1, "name")
    type_in(grid, "changed")
    assert asked == ["changed"] and grid.model.rows[1]["name"] == "changed" and grid.editor is None


# -- the grid: sideways, layouts and exports --------------------------------------------------------------------------


@pytest.mark.parametrize("frozen", [0, 1])
def test_the_editor_goes_along_when_the_columns_scroll(screen: tk.Tk, frozen: int) -> None:
    columns = [{"key": f"c{n}", "width": 150} for n in range(10)]
    grid = grid_of(screen, columns, [{f"c{n}": f"{row} {n}" for n in range(10)} for row in range(5)], frozen=frozen)
    grid.edit(2, "c2")
    screen.update()

    def beside() -> int:
        return grid.editor.widget.winfo_rootx() - grid.tree.winfo_rootx() - grid.tree.bbox("g2", "c2")[0]

    assert abs(beside()) <= 2
    grid._hwheel(type("Wheel", (), {"delta": -120})())
    screen.update()
    assert grid.editor is not None and abs(beside()) <= 2
    entry = grid.editor._focus_target()
    entry.delete(0, "end")
    entry.insert(0, "typed")
    grid.tk.call(*grid.tk.splitlist(grid.hbar.cget("command")), "moveto", "1.0")  # as the scroll bar does
    screen.update()
    assert grid.editor is None and grid.model.rows[2]["c2"] == "typed", "the cell is out of view: the value is taken, as when scrolling down"


def test_a_layout_does_not_fix_the_widths_that_nobody_chose(screen: tk.Tk) -> None:
    grid = grid_of(screen, [{"key": "a"}, {"key": "b"}, {"key": "c"}], [{"a": 1, "b": 2, "c": 3}])
    screen.geometry("900x400")
    screen.update()
    grid.apply_column_layout(grid.column_layout())
    screen.geometry("400x400")
    screen.update()
    assert not grid.hbar_needed, "the columns fitted before the layout was saved and read"


@pytest.mark.parametrize("text", ["=1+1", " =1", "\n=1", "\t=1", "\u00a0=1", "\ufeff=1", "\uff1d1+1", "\uff0b1", "\uff20x", " -1+cmd"])
def test_exported_formulas_are_made_harmless(screen: tk.Tk, text: str) -> None:
    grid = grid_of(screen, [{"key": "v"}, {"key": "n"}], [{"v": text, "n": 1}])
    out = io.StringIO()
    grid.to_csv(out)
    assert list(csv.reader(io.StringIO(out.getvalue(), newline="")))[1] == ["'" + text, "1"]


@pytest.mark.parametrize("text", ["-5", " -5", "+3.25", "a=b", " plain", "1-2", ""])
def test_other_texts_are_exported_as_they_are(screen: tk.Tk, text: str) -> None:
    grid = grid_of(screen, [{"key": "v"}, {"key": "n"}], [{"v": text, "n": 1}])
    out = io.StringIO()
    grid.to_csv(out)
    assert list(csv.reader(io.StringIO(out.getvalue(), newline="")))[1] == [text, "1"]


def test_csv_goes_into_a_temporary_file(screen: tk.Tk) -> None:
    grid = grid_of(screen, [{"key": "v"}], [{"v": "\u00e9"}])
    with tempfile.NamedTemporaryFile() as handle:
        assert grid.to_csv(handle) == 1
        handle.seek(0)
        assert handle.read() == "v\r\n\u00e9\r\n".encode()


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root may write every file")
def test_a_file_that_may_not_be_written_is_not_replaced(screen: tk.Tk, tmp_path: Path) -> None:
    grid = grid_of(screen, [{"key": "v"}], [{"v": "a"}])
    path = tmp_path / "kept.csv"
    path.write_text("kept")
    path.chmod(0o444)
    with pytest.raises(PermissionError):
        grid.to_csv(path)
    assert path.read_text() == "kept" and os.listdir(tmp_path) == ["kept.csv"]


# -- the code editor --------------------------------------------------------------------------------------------------


def editor_of(screen: tk.Tk, value: str = "", **options: Any) -> CodeEditor:
    editor = CodeEditor(screen, value=value, width=10, height=5, **options)
    editor.pack(fill="both", expand=True)
    screen.update()
    return editor


def test_a_folded_line_that_shows_in_part_is_drawn_without_an_error(screen: tk.Tk) -> None:
    editor = editor_of(screen, "def f():\n    pass\n" * 60)
    editor.fold_all()
    heights = set()
    for height in range(400, 370, -1):  # the last line gets every height from none to all of it
        screen.geometry(f"600x{height}")
        screen.update()
        heights.add([info[3] for _line, info in editor._rows() if info][-1])
    assert min(heights) < 6, heights
    assert screen.errors == []


def test_a_marker_goes_with_its_text_when_a_line_end_takes_its_place(screen: tk.Tk) -> None:
    editor = editor_of(screen, "abcdef\nsecond\nthird")
    editor.set_markers([Marker(1, 3, 5, "error", "gone"), Marker(3, 1, 3, "error", "kept")])
    editor.text.replace("1.1", "2.2", "\n")
    assert editor.value == "a\ncond\nthird"
    assert [(marker.line, marker.column, marker.end_column, marker.message) for marker in editor.markers] == [(3, 1, 3, "kept")]


@pytest.mark.parametrize(("highlighter", "source"), [
    ("python", "x = '''" + "a" * 6000 + "'''\ny = 2"), ("sql", "insert into t values ('" + "a" * 6000 + "');\nselect 2")])
def test_a_string_that_ends_far_out_on_a_line_does_not_colour_the_next_one(screen: tk.Tk, highlighter: str, source: str) -> None:
    editor = editor_of(screen, source, **({"highlighter": SQL} if highlighter == "sql" else {}))
    assert "string" not in {tag for tag, _start, _end in editor._painter.spans(2)}
    assert not editor.text.tag_nextrange("string", "2.0")


def test_a_string_that_is_still_open_after_a_long_line_goes_on(screen: tk.Tk) -> None:
    editor = editor_of(screen, "x = '''" + "a" * 6000 + "\ny = 2'''\nz = 3")
    assert editor._painter.spans(2) == (("string", 0, 8),) and editor._painter.spans(3) == (("number", 4, 5),)


def test_pasted_line_ends_of_windows_become_plain_ones(screen: tk.Tk) -> None:
    editor = editor_of(screen, "end")
    screen.clipboard_clear()
    screen.clipboard_append("one\r\ntwo\r\n")
    editor.text.event_generate("<<Paste>>")
    assert editor.value == "one\ntwo\nend" and editor.buffer.lines == ["one", "two", "end"]
    editor.text.replace("1.0", "1.3", "a\r\nb", "tag")
    assert editor.value == "a\nb\ntwo\nend" and editor.text.tag_ranges("tag")
    editor.text.edit_undo()
    assert "\r" not in editor.value
