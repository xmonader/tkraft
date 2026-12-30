"""PivotTable: the table and the panel driven by the mouse and the keys."""

from __future__ import annotations

import gc
import io
import tkinter as tk
import weakref
from pathlib import Path
from typing import Any

import pytest

from tkraft import model, theme, xlsx
from tkraft.pivot import PivotTable

SALES: list[dict[str, Any]] = [
    {"city": "Oslo", "item": "tea", "year": 2029, "total": 10.0, "who": "ana"},
    {"city": "Oslo", "item": "tea", "year": 2030, "total": 20.0, "who": "ana"},
    {"city": "Oslo", "item": "tea", "year": 2030, "total": 60.0, "who": "bo"},
    {"city": "Oslo", "item": "milk", "year": 2030, "total": 2.0, "who": "cy"},
    {"city": "Rome", "item": "tea", "year": 2029, "total": 8.0, "who": "ana"},
]


def show(root: tk.Tk, data: Any = None, style: str | None = None, mode: str = "light", **options: Any) -> PivotTable:
    if style:
        kit = theme.attach(root, {"style": style, "mode": mode})
        root.__dict__["kit"] = kit
    root.deiconify()
    root.geometry("900x640")
    options.setdefault("rows", ["city", "item"])
    options.setdefault("values", [("total", "sum")])
    table = PivotTable(root, SALES if data is None else data, **options)
    table.pack(fill="both", expand=True)
    root.update()
    table.view.focus_force()
    root.update()
    return table


def middle(table: PivotTable, line: int, column: int) -> tuple[int, int]:
    box = table.cell_box(line, column)
    assert box is not None
    return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2


def click(table: PivotTable, line: int, column: int = -1, x: int | None = None, **more: Any) -> None:
    middle_x, y = middle(table, line, column)
    table.view.event_generate("<ButtonPress-1>", x=middle_x if x is None else x, y=y, **more)
    table.update()


def key(widget: tk.Misc, sequence: str) -> None:
    widget.event_generate(sequence)
    widget.update()


def texts(table: PivotTable, tag: str) -> list[str]:
    canvas = table.view
    return [canvas.itemcget(item, "text") for item in canvas.find_withtag(tag) if canvas.type(item) == "text"]


def names(table: PivotTable) -> list[str]:
    return [table.label(line) for line in range(table.line_count)]


def test_groups_subtotals_and_the_grand_total_are_drawn(tk_root: tk.Tk) -> None:
    table = show(tk_root, columns=["year"])
    assert names(table) == ["Oslo", "milk", "tea", "Rome", "tea", "Total"]
    assert texts(table, "name") == names(table)
    assert [table.text(5, column) for column in range(3)] == ["18.00", "82.00", "100.00"]
    assert "92.00" in texts(table, "cell") and texts(table, "column-heading") == ["2029", "2030", "Total"]
    assert texts(table, "corner") == ["city / item"]


def test_a_click_on_the_arrow_folds_a_group(tk_root: tk.Tk) -> None:
    table = show(tk_root)
    click(table, 0, x=16)
    assert names(table) == ["Oslo", "Rome", "tea", "Total"] and table.cell(0, 0) == 92.0
    click(table, 0, x=16)
    assert len(names(table)) == 6
    click(table, 0, x=80)  # on the name, not the arrow
    assert len(names(table)) == 6 and table.cursor == (0, -1)


def test_folding_by_keys_and_what_survives_another_arrangement(tk_root: tk.Tk) -> None:
    table = show(tk_root)
    table.select(2, -1)
    key(table.view, "<Left>")  # on a leaf: to its group
    assert table.cursor == (0, -1)
    key(table.view, "<Left>")
    assert names(table) == ["Oslo", "Rome", "tea", "Total"]
    table.set_filter("who", ["cy"])
    assert names(table) == ["Oslo", "Rome", "tea", "Total"]  # still folded
    key(table.view, "<Right>")
    assert names(table) == ["Oslo", "tea", "Rome", "tea", "Total"]
    key(table.view, "<space>")
    key(table.view, "<Return>")
    assert len(names(table)) == 5
    table.collapse_all()
    assert names(table) == ["Oslo", "Rome", "Total"]
    table.expand_all()
    assert len(names(table)) == 5


def test_the_cursor_and_the_selection_move_with_the_keys(tk_root: tk.Tk) -> None:
    table = show(tk_root, columns=["year"])
    for sequence, place in (("<Down>", (1, -1)), ("<Right>", (1, -1)), ("<Up>", (0, -1)), ("<Up>", (-1, -1)), ("<Right>", (-1, 0)),
                            ("<Down>", (0, 0)), ("<End>", (0, 2)), ("<Home>", (0, -1)), ("<Control-End>", (5, 2)), ("<Control-Home>", (0, -1)),
                            ("<Next>", (5, -1)), ("<Prior>", (0, -1))):
        if sequence == "<Right>" and place == (1, -1):
            table.select(1, -1)
            continue
        key(table.view, sequence)
        assert table.cursor == place, sequence
    table.select(0, 0)
    key(table.view, "<Shift-Down>")
    key(table.view, "<Shift-Right>")
    assert table.selection == (0, 0, 1, 1) and table.view.find_withtag("selection")
    key(table.view, "<Control-a>")
    assert table.selection == (0, -1, 5, 2)


def test_copy_gives_a_cell_or_a_block_with_names(tk_root: tk.Tk) -> None:
    table = show(tk_root, columns=["year"])
    table.select(0, 1)
    key(table.view, "<Control-c>")
    assert table.clipboard_get() == "82.00"
    table.select(2, -1)
    assert table.copy() == "tea"
    table.select(0, 0)
    table.select(1, 1, extend=True)
    assert table.copy() == "2029\t2030\n10.00\t82.00\n\t2.00"
    table.select(0, -1)
    table.select(1, 0, extend=True)
    assert table.copy() == "city / item\t2029\nOslo\t10.00\n  milk\t"
    assert table.to_text().splitlines()[-1] == "Total\t18.00\t82.00\t100.00"


def test_sorting_by_a_click_and_by_the_keys(tk_root: tk.Tk) -> None:
    table = show(tk_root)
    click(table, -1, 0)
    assert table.sorted_by == (0, False) and names(table)[:2] == ["Rome", "tea"] and table.view.find_withtag("column-heading")
    click(table, -1, 0)
    assert table.sorted_by == (0, True) and names(table)[0] == "Oslo" and names(table)[1] == "tea"
    click(table, -1, 0)
    assert table.sorted_by == (None, False) and names(table)[1] == "milk"
    click(table, -1, -1)
    assert table.sorted_by == (None, True) and names(table)[0] == "Rome"
    table.select(-1, 0)
    key(table.view, "<Return>")
    assert table.sorted_by == (0, False)
    table.select(1, 0)
    row = table.label(1)
    table.sort(0, True)
    assert table.label(table.cursor[0]) == row  # the cursor stays on its group


def test_double_click_and_enter_give_the_rows_behind_a_number(tk_root: tk.Tk) -> None:
    table = show(tk_root, columns=["year"])
    got: list[list[Any]] = []
    table.on_drill = got.append
    x, y = middle(table, 0, 1)
    table.view.event_generate("<ButtonPress-1>", x=x, y=y, time=1000)
    table.view.event_generate("<ButtonPress-1>", x=x, y=y, time=1100)
    table.update()
    assert got == [[SALES[1], SALES[2], SALES[3]]]
    table.select(5, 0)
    key(table.view, "<Return>")
    assert got[-1] == [SALES[0], SALES[4]]
    assert table.source_rows(0) == SALES[:4]
    table.select(3, 1)  # Rome has nothing in 2030
    key(table.view, "<Return>")
    assert len(got) == 2


def test_the_panel_moves_fields_with_the_keys(tk_root: tk.Tk) -> None:
    table = show(tk_root)
    panel = table.panel
    assert panel is not None
    seen: list[dict[str, Any]] = []
    table.on_change = seen.append
    panel.focus_force()
    table.update()
    assert panel.chosen == ("fields", 0)
    key(panel, "<Down>")
    key(panel, "<Down>")
    assert panel.chosen == ("fields", 2)  # year
    key(panel, "<c>")
    assert table.value["columns"] == ["year"] and panel.chosen == ("columns", 0) and seen[-1]["columns"] == ["year"]
    key(panel, "<r>")
    assert table.value["rows"] == ["city", "item", "year"] and table.value["columns"] == [] and panel.chosen == ("rows", 2)
    key(panel, "<Alt-Up>")
    assert table.value["rows"] == ["city", "year", "item"] and panel.chosen == ("rows", 1)
    key(panel, "<Alt-Down>")
    assert table.value["rows"] == ["city", "item", "year"]
    key(panel, "<v>")
    assert table.value["values"] == [("total", "sum"), ("year", "sum")]
    key(panel, "<Delete>")
    assert table.value["values"] == [("total", "sum")]
    key(panel, "<f>")
    assert table.value["filters"] == {"total": []} and table.value["values"] == []
    assert "Add a field to Values" in texts(table, "empty")


def test_the_menu_of_a_value_changes_its_function(tk_root: tk.Tk) -> None:
    table = show(tk_root)
    panel = table.panel
    assert panel is not None
    panel.focus_force()
    panel.choose("values", 0)
    key(panel, "<Return>")
    assert panel.menu.is_open
    listed = [item.text for item in panel.menu.items if item]
    assert listed[:6] == ["Sum", "Count", "Average", "Min", "Max", "Distinct count"] and "Move to Rows" in listed
    next(item for item in panel.menu.items if item and item.text == "Average").command()
    table.update()
    assert table.value["values"] == [("total", "avg")] and table.cell(0, 0) == 23.0
    panel.menu.close()


def drag(table: PivotTable, start: tuple[str, int], area: str) -> None:
    panel = table.panel
    assert panel is not None
    box = panel.box(*start)
    assert box is not None
    heading = next(line for line in panel.layout() if line[0] == "head" and line[1] == area)
    x, y = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    end = heading[4] - panel.top + 4
    panel.event_generate("<ButtonPress-1>", x=x, y=y)
    panel.event_generate("<B1-Motion>", x=x, y=end, state=0x100)
    panel.update()
    assert panel.find_withtag("ghost") and panel.find_withtag("drop")
    panel.event_generate("<ButtonRelease-1>", x=x, y=end, state=0x100)
    panel.update()


def test_the_mouse_drags_fields_between_the_areas(tk_root: tk.Tk) -> None:
    table = show(tk_root)
    drag(table, ("fields", 2), "columns")
    assert table.value["columns"] == ["year"] and table.column_count == 3
    drag(table, ("rows", 1), "columns")
    assert table.value["columns"] == ["item", "year"] and table.value["rows"] == ["city"]
    drag(table, ("columns", 0), "fields")
    assert table.value["columns"] == ["year"]


def test_a_click_on_a_field_without_dragging_moves_nothing(tk_root: tk.Tk) -> None:
    table = show(tk_root)
    panel = table.panel
    assert panel is not None
    box = panel.box("rows", 0)
    assert box is not None
    panel.event_generate("<ButtonPress-1>", x=box[0] + 20, y=box[1] + 8)
    panel.event_generate("<ButtonRelease-1>", x=box[0] + 20, y=box[1] + 8)
    table.update()
    assert not panel.menu.is_open and panel.chosen == ("rows", 0) and table.value["rows"] == ["city", "item"]
    panel.event_generate("<ButtonPress-1>", x=box[2] - 8, y=box[1] + 8)
    panel.event_generate("<ButtonRelease-1>", x=box[2] - 8, y=box[1] + 8)
    table.update()
    assert panel.menu.is_open  # the arrow at the end
    panel.menu.close()


def ticks(popup: Any) -> list[bool]:
    return popup.checks.model.values("shown")


def test_the_values_of_a_filter_are_chosen_from_a_list(tk_root: tk.Tk) -> None:
    table = show(tk_root, filters=["who"])
    table.choose_values("who")
    table.update()
    popup = table._chooser
    assert popup is not None and popup.is_open and popup.checks.model.values("value") == ["ana", "bo", "cy"]
    popup.checks.tree.focus_force()
    table.update()
    popup.checks.select(2)
    key(popup.checks.tree, "<space>")
    assert ticks(popup) == [True, True, False]
    key(popup.checks.tree, "<Return>")
    assert not popup.is_open and table.value["filters"] == {"who": ["cy"]} and table.cell(table.line_count - 1, 0) == 98.0
    assert table.panel is not None and "who (1 out)" in table.panel.entries("filters")
    table.choose_values("who")
    table.update()
    popup = table._chooser
    assert ticks(popup) == [True, True, False]
    popup.buttons[1].invoke()  # None
    popup.buttons[3].focus_force()
    table.update()
    key(popup.buttons[3], "<Return>")  # on Cancel: nothing changes
    assert not popup.is_open and table.value["filters"] == {"who": ["cy"]}
    table.choose_values("who")
    table.update()
    popup = table._chooser
    popup.buttons[0].invoke()  # All
    popup.buttons[2].invoke()  # OK
    assert table.value["filters"] == {"who": []} and table.cell(table.line_count - 1, 0) == 100.0


def test_a_field_with_very_many_values_can_be_filtered(tk_root: tk.Tk) -> None:
    table = show(tk_root, [{"a": f"v{n:05}", "n": 1} for n in range(5000)], rows=[], values=["n"], filters=["a"])
    table.choose_values("a")
    table.update()
    popup = table._chooser
    assert len(popup.checks.tree.get_children()) < 30  # only the rows in view
    popup.checks.toggle_cell(0, "shown")
    popup.done()
    assert table.cell(0, 0) == 4999


def test_the_value_property_takes_the_arrangement_back(tk_root: tk.Tk) -> None:
    table = show(tk_root, columns=["year"], filters={"who": ["CY"]}, values=[{"field": "total", "label": "Taken", "format": ",.1f"}])
    layout = table.value
    assert layout == {"rows": ["city", "item"], "columns": ["year"], "values": [("total", "sum")], "filters": {"who": ["CY"]}}
    seen: list[Any] = []
    table.on_change = seen.append
    table.value = layout
    assert seen == []
    table.value = {"rows": ["item"], "columns": []}
    assert table.value["filters"] == {"who": ["CY"]} and table.result.heading(0) == "Taken" and table.text(table.line_count - 1, 0) == "98.0"
    table.value = {"filters": {}}
    assert table.cell(table.line_count - 1, 0) == 100.0 and len(seen) == 2


@pytest.mark.parametrize(("options", "word"), [
    ({"rows": "city"}, "list"), ({"rows": ["nope"]}, "nope"), ({"rows": ["city", "city"]}, "twice"), ({"rows": ["city"], "columns": ["city"]}, "not two"),
    ({"values": [("total", "median")]}, "median"), ({"values": [3]}, "value"), ({"values": "total"}, "list"), ({"values": [{"function": "sum"}]}, "field"),
    ({"filters": {"who": "cy"}}, "list"), ({"filters": "who"}, "list"), ({"state": "off"}, "state"),
])
def test_bad_arguments(tk_root: tk.Tk, options: dict[str, Any], word: str) -> None:
    with pytest.raises(ValueError, match=word):
        PivotTable(tk_root, SALES, **options)


def test_a_change_of_the_model_is_followed(tk_root: tk.Tk) -> None:
    rows = model.TableModel(rows=[dict(row) for row in SALES])
    table = show(tk_root, rows)
    rows.append({"city": "Bern", "item": "tea", "year": 2030, "total": 1.0, "who": "ana"})
    rows.set_value(0, "total", 11.0)
    table.update()
    assert names(table)[0] == "Bern" and table.cell(table.line_count - 1, 0) == 102.0
    table.data = [{"city": "Kyiv", "total": 7}]
    table.update()
    assert names(table) == ["Kyiv", "Total"] and table.value["rows"] == ["city"]  # item is gone
    rows.append(dict(SALES[0]))  # the old model is not followed any more
    table.update()
    assert table.line_count == 2


def test_no_data(tk_root: tk.Tk) -> None:
    table = show(tk_root, [], rows=[], values=[])
    assert names(table) == ["Total"] and table.column_count == 0 and "No rows" in texts(table, "empty")
    table.select(5, 5)
    for sequence in ("<Down>", "<Right>", "<Return>", "<Control-a>", "<Control-c>"):
        key(table.view, sequence)
    assert table.table() == [[""], ["Total"]]


def test_only_the_cells_in_view_are_drawn(tk_root: tk.Tk) -> None:
    rows = [{"a": f"r{n:05}", "b": n % 300, "v": 1} for n in range(3000)]
    table = show(tk_root, rows, rows=["a"], columns=["b"], values=["v"])
    assert table.line_count == 3001 and table.column_count == 301
    assert len(table.view.find_all()) < 600 and len(table.result._results) < 1500
    table.select(3000, 300)
    table.update()
    assert "Total" in texts(table, "name") and "3,000" in texts(table, "cell") and len(table.view.find_all()) < 600
    assert table.vbar.winfo_ismapped() and table.hbar.winfo_ismapped()
    table.yview("moveto", "0")
    table.update()
    assert "r00000" in texts(table, "name")


def test_the_wheel_scrolls_the_table_and_the_panel(tk_root: tk.Tk) -> None:
    rows = [{f"f{n}": m for n in range(30)} for m in range(100)]
    table = show(tk_root, rows, rows=["f0"], values=["f1"])
    table.view.event_generate("<Button-5>", x=300, y=200)
    table.update()
    assert texts(table, "name")[0] == "3"
    panel = table.panel
    assert panel is not None and table._pbar is not None and table._pbar.winfo_ismapped()
    panel.event_generate("<Button-5>", x=20, y=100)
    table.update()
    assert panel.top > 0
    panel.focus_force()
    key(panel, "<End>")
    box = panel.box(*panel.chosen)
    assert panel.chosen == ("values", 0) and box is not None and 0 <= box[1] and box[3] <= panel.winfo_height()


def test_disabled_ignores_the_mouse_and_the_keys(tk_root: tk.Tk) -> None:
    table = show(tk_root, state="disabled")
    before = table.value
    table.select(0, -1)
    click(table, 0, x=16)
    key(table.view, "<Down>")
    panel = table.panel
    assert panel is not None
    panel.focus_force()
    key(panel, "<c>")
    assert table.cursor == (0, -1) and len(names(table)) == 6 and table.value == before
    assert str(table.view.cget("takefocus")) == "0" and str(panel.cget("takefocus")) == "0"
    table.configure(state="normal")
    table.update()
    click(table, 0, x=16)
    assert len(names(table)) == 4 and str(panel.cget("takefocus")) == "1"


@pytest.mark.parametrize(("style", "mode"), [("modern", "light"), ("modern", "dark"), ("win95", "light"), ("beos", "light")])
def test_every_style_draws_and_follows_a_change(tk_root: tk.Tk, style: str, mode: str) -> None:
    table = show(tk_root, style=style, mode=mode, columns=["year"])
    table.select(0, 1)
    table.update()
    assert table.view.find_withtag("cursor") and table.view.find_withtag("heading")
    before = table.view.itemcget(table.view.find_withtag("ground")[0], "fill")
    kit = tk_root.__dict__["kit"]
    if style == "modern":
        kit.set_contrast("high")
    else:
        kit.set_style("modern")
    table.update()
    assert table.view.find_withtag("cursor")
    assert table.view.itemcget(table.view.find_withtag("ground")[0], "fill") != before or (style, mode) != ("modern", "dark")


def test_files_hold_the_table_as_shown(tk_root: tk.Tk, tmp_path: Path) -> None:
    table = show(tk_root, columns=["year"], values=[("total", "sum"), ("who", "count")])
    table.fold(0)
    path = tmp_path / "p.csv"
    assert table.to_csv(path, delimiter=";") == 4
    assert path.read_text().splitlines()[:3] == [";;2029;;2030;;Total;", "city;item;Sum of total;Count of who;Sum of total;Count of who;Sum of total;Count of who",
                                                 "Oslo;;10.0;1;82.0;3;92.0;4"]
    assert table.to_xlsx(tmp_path / "p.xlsx") == 4
    sheet = xlsx.read(tmp_path / "p.xlsx")["Pivot"]
    assert sheet.rows()[2] == ["Oslo", None, 10, 1, 82, 3, 92, 4] and sheet.get(5, 0) == "Total"
    handle = io.StringIO()
    table.to_csv(handle)
    assert handle.getvalue().startswith(",,2029")
    with pytest.raises(ValueError, match="target"):
        table.to_csv(None)
    with pytest.raises(ValueError, match="delimiter"):
        table.to_csv(path, delimiter=";;")


def test_a_text_that_would_run_as_a_formula_is_made_safe(tk_root: tk.Tk) -> None:
    table = show(tk_root, [{"a": "=cmd()", "v": -1}], rows=["a"], values=["v"])
    handle = io.StringIO()
    table.to_csv(handle)
    assert "'=cmd(),-1" in handle.getvalue() and "'=cmd()\t-1" in table.to_text()


def test_nothing_is_left_behind_after_destroy(tk_root: tk.Tk) -> None:
    rows = model.TableModel(rows=[dict(row) for row in SALES])
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *args: errors.append(args)  # type: ignore[method-assign]
    kit = theme.attach(tk_root, {})
    table = show(tk_root, rows, filters=["who"])
    table.choose_values("who")
    rows.append(dict(SALES[0]))  # a refresh is waiting
    seen = weakref.ref(table)
    table.destroy()
    tk_root.update()
    rows.append(dict(SALES[0]))
    kit.set_mode("dark")
    tk_root.update()
    del table
    gc.collect()
    assert errors == [] and seen() is None


def test_a_sort_by_a_value_that_the_new_data_does_not_have(tk_root: tk.Tk) -> None:
    table = show(tk_root, rows=["city"], values=[("total", "sum"), ("year", "max")])
    table.sort(1)
    table.data = [{"city": "Oslo", "total": 1.0}]
    tk_root.update()
    assert table.sorted_by == (None, False) and table.cell(0, 0) == 1.0


def test_negative_totals_are_copied_without_an_apostrophe(tk_root: tk.Tk) -> None:
    table = show(tk_root, [{"city": "-x", "total": -5000.0}], rows=["city"])
    table.select(0, 0)
    assert table.copy() == "-5,000.00"
    assert table.to_text().splitlines()[1] == "'-x\t-5,000.00"


def test_the_values_of_a_filter_change_while_its_list_is_open(tk_root: tk.Tk) -> None:
    table = show(tk_root, rows=["item"], filters=["city"])
    table.choose_values("city")
    tk_root.update()
    popup = table._chooser
    popup.checks.model.update(1, shown=False)
    table.data = [row for row in SALES if row["city"] != "Rome"]
    popup.done()
    tk_root.update()
    assert not popup.is_open and table.value["filters"] == {"city": ["Rome"]}


def test_the_arrangement_changes_in_the_middle_of_a_drag(tk_root: tk.Tk) -> None:
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *found: errors.append(found[1])
    table = show(tk_root, rows=["city", "item"])
    panel = table.panel
    assert panel is not None
    left, top, _right, bottom = panel.box("rows", 1)
    panel.event_generate("<ButtonPress-1>", x=left + 5, y=(top + bottom) // 2)
    panel.event_generate("<B1-Motion>", x=left + 40, y=(top + bottom) // 2 + 30, state=0x100)
    table.value = {"rows": []}
    tk_root.update()
    panel.event_generate("<ButtonRelease-1>", x=left + 40, y=(top + bottom) // 2 + 30)
    tk_root.update()
    assert not errors and table.value["rows"] == []


def test_a_filter_takes_a_date_as_text(tk_root: tk.Tk) -> None:
    columns = [{"key": "day", "type": "date"}, {"key": "total", "type": "float"}]
    data = model.TableModel(columns, [{"day": "2030-01-01", "total": 1.0}, {"day": "2030-01-02", "total": 2.0}])
    table = show(tk_root, data, rows=[], filters={"day": ["2030-01-01"]})
    assert table.cell(0, 0) == 2.0
