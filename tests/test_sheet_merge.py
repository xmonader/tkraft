"""Sheet: merged cells."""

from __future__ import annotations

import io
import tkinter as tk
from typing import Any

import pytest

from test_sheet import click, clipboard, double_click, drag, drawn, key, make, typed
from tkraft.sheet import Sheet


def merged(root: tk.Tk, data: Any = None, *places: str, **options: Any) -> Sheet:
    sheet = make(root, data, **options)
    for place in places:
        sheet.merge(place)
    sheet.update()
    return sheet


def item(sheet: Sheet, text: str) -> Any:
    return next(entry for entry in sheet.menu.items if entry and entry.text == text)


def menu(sheet: Sheet, text: str) -> None:
    key(sheet, "<Shift-F10>")
    item(sheet, text).command()
    sheet.menu.close()
    sheet.update()


def test_merging_keeps_the_top_left_value_and_empties_the_rest(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": "title", "B1": "1", "A2": "2", "D1": "=B1+A2"})
    assert sheet.merge("A1:B2")
    assert sheet.merges == ["A1:B2"]
    assert sheet.value == {"A1": "title", "D1": "=B1+A2"}
    assert sheet.get("D1") == 0, "a covered cell reads as empty"
    assert sheet.undo()
    assert sheet.merges == [] and sheet.get("D1") == 3 and sheet.source("B1") == "1"
    assert sheet.redo()
    assert sheet.merges == ["A1:B2"] and sheet.get("D1") == 0


def test_the_program_is_told_what_a_merge_would_lose_and_may_refuse(tk_root: tk.Tk) -> None:
    asked: list[tuple[str, list[str], str]] = []
    sheet = make(tk_root, {"A1": "a", "B1": "b", "C1": "c"})
    sheet.on_merge_loss = lambda place, cells: asked.append((place, cells, sheet.source("B1"))) or False
    assert not sheet.merge("A1:C1")
    assert asked == [("A1:C1", ["B1", "C1"], "b")], "asked while the cells still have their values"
    assert sheet.merges == [] and sheet.source("C1") == "c" and not sheet.can_undo
    sheet.on_merge_loss = lambda *_: None
    assert sheet.merge("A1:C1")
    assert sheet.value == {"A1": "a"}
    asked.clear()
    sheet.on_merge_loss = lambda place, cells: asked.append((place, cells, ""))
    assert sheet.merge("A3:B3") and asked == [], "nothing is lost, so nothing is asked"


def test_overlapping_single_and_bad_merges_are_refused(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"C3": "x"})
    assert sheet.merge("B2:C3") is True and sheet.merge("B2:C3") is True
    steps = sheet.undo_count
    for place, words in (("C3:D4", "overlaps"), ("A1:D4", "overlaps"), ("B2", "one cell"), ("A1:ZZ9", "not a cell")):
        with pytest.raises(ValueError, match=words):
            sheet.merge(place)
    assert sheet.merges == ["B2:C3"] and sheet.undo_count == steps


def test_writing_to_a_hidden_cell_is_refused(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, None, "A1:B2")
    for act in (lambda: sheet.set("B2", 1), lambda: sheet.set_many({"C1": 1, "A2": 2})):
        with pytest.raises(ValueError, match="hidden in the merged range A1:B2"):
            act()
    assert sheet.value == {}
    sheet.set("A1", 5)
    sheet.set("B2", "")  # emptying what is empty is nothing
    assert sheet.value == {"A1": "5"}


def test_unmerge_splits_every_range_it_touches(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, None, "A1:A2", "C1:D1", "F1:F2")
    assert sheet.unmerge("A2:C1")
    assert sheet.merges == ["F1:F2"]
    assert not sheet.unmerge("A1:D4")
    sheet.undo()
    assert sheet.merges == ["A1:A2", "C1:D1", "F1:F2"]


def test_the_arrows_step_over_a_merged_cell_and_keep_the_row(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, None, "B2:C4")
    sheet.select("A3")
    key(sheet, "<Right>")
    assert sheet.active == "B2" and sheet.selection == (1, 1, 3, 2)
    key(sheet, "<Right>")
    assert sheet.active == "D3"
    key(sheet, "<Left>", "<Down>")
    assert sheet.active == "C5", "down from inside goes past the range in the column it was entered in"
    key(sheet, "<Up>", "<Up>")
    assert sheet.active == "C1"


def test_enter_and_tab_go_past_a_merged_cell(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, None, "A1:B2")
    key(sheet, "<Tab>")
    assert sheet.active == "C1"
    sheet.select("A1")
    key(sheet, "<Return>")
    assert sheet.active == "A3"


def test_a_selection_takes_in_every_merged_cell_it_touches(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, None, "B2:C3", "C4:D4")
    sheet.select("A1")
    for _ in range(3):
        key(sheet, "<Shift-Down>")
    assert sheet.selection == (0, 0, 3, 0)
    key(sheet, "<Shift-Right>")
    assert sheet.selection == (0, 0, 3, 3), "B2:C3 pulls in column C, which C4:D4 widens to D"
    sheet.select("A1")
    drag(sheet, "A1", "B2")
    assert sheet.selection == (0, 0, 2, 2)


def test_a_click_anywhere_in_a_merged_cell_chooses_it_and_typing_goes_to_its_first_cell(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, None, "B2:D4")
    left, top, right, bottom = sheet.cell_box("B2")
    assert sheet.cell_box("D4") == (left, top, right, bottom)
    assert right - left == 3 * 88 * sheet.view.px(100) // 100
    click(sheet, (right - 5, bottom - 5))
    assert sheet.active == "B2" and sheet.selection == (1, 1, 3, 3)
    typed(sheet, "hi")
    assert sheet.editor is not None
    assert sheet.editor.winfo_width() >= right - left
    key(sheet, "<Return>")
    assert sheet.source("B2") == "hi" and sheet.active == "B5"
    double_click(sheet, (right - 30, bottom - 30))
    assert sheet.editor is not None and sheet.editor.get() == "hi"


def test_a_merged_cell_is_one_block_with_its_text_in_the_middle_of_it(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": "Title", "A3": "7"})
    sheet.set_format("A1", align="center")
    sheet.merge("A1:C1")
    sheet.merge("A3:A5")
    sheet.update()
    blocks = [sheet.view.coords(block) for block in sheet.view.find_withtag("merge")]
    assert len(blocks) == 2
    texts = {sheet.view.itemcget(text, "text"): sheet.view.coords(text) for text in sheet.view.find_withtag("cell")}
    box = sheet.cell_box("A1")
    assert texts["Title"] == [(box[0] + box[2]) // 2, (box[1] + box[3]) // 2]
    box = sheet.cell_box("A3")
    assert texts["7"][1] == (box[1] + box[3]) // 2
    # the line between A1 and B1 lies under the block
    inner = sheet.cell_box("A2")[2] - 1
    assert blocks[0][0] < inner < blocks[0][2]
    above = sheet.view.find_overlapping(inner, box[1] - 40, inner, box[1] - 40)
    assert any(sheet.view.type(found) in ("line", "rectangle") for found in above)


def test_a_merged_cell_behind_frozen_rows_keeps_showing_its_rest(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, {"A2": "tall"}, "A2:A8", frozen_rows=1, rows=60, visible_rows=8)
    sheet.yview("scroll", 4, "units")
    sheet.update()
    box = sheet.cell_box("A2")
    assert box is not None and box[1] == sheet.cell_box("B1")[3], "it starts right under the frozen row"
    assert "tall" in drawn(sheet, "cell")
    sheet.yview("moveto", 1.0)
    sheet.update()
    assert sheet.cell_box("A2") is None and "tall" not in drawn(sheet, "cell")


def test_delete_clears_and_keeps_the_merge(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, {"A1": "x"}, "A1:B2")
    sheet.select("A1")
    key(sheet, "<Delete>")
    assert sheet.value == {} and sheet.merges == ["A1:B2"]


def test_the_menu_merges_and_unmerges_the_selection(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": "a", "B1": "b"})
    refused: list[str] = []
    sheet.bind("<<Refused>>", lambda _event: refused.append(sheet.problem))
    sheet.select("A1")
    key(sheet, "<Shift-F10>")
    assert not item(sheet, "Merge cells").enabled and not item(sheet, "Unmerge cells").enabled
    sheet.menu.close()
    sheet.select("A1:B2")
    menu(sheet, "Merge cells")
    assert sheet.merges == ["A1:B2"] and sheet.value == {"A1": "a"} and sheet.selection == (0, 0, 1, 1)
    key(sheet, "<Shift-F10>")
    assert not item(sheet, "Merge cells").enabled and item(sheet, "Unmerge cells").enabled
    sheet.menu.close()
    menu(sheet, "Unmerge cells")
    assert sheet.merges == [] and sheet.selection == (0, 0, 1, 1)
    key(sheet, "<Control-z>", "<Control-z>")
    assert sheet.value == {"A1": "a", "B1": "b"} and sheet.merges == [] and refused == []
    sheet.read_only = True
    key(sheet, "<Shift-F10>")
    assert not item(sheet, "Merge cells").enabled
    sheet.menu.close()


def test_copy_and_paste_take_the_merge_along(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, {"A1": "x", "C1": "y"}, "A1:B2")
    sheet.select("A1:C2")
    sheet.copy()
    assert sheet.clipboard_get() == "x\t\ty\n\t\t"
    sheet.select("A4")
    assert sheet.paste()
    assert sheet.merges == ["A1:B2", "A4:B5"] and sheet.source("C4") == "y"
    sheet.undo()
    assert sheet.merges == ["A1:B2"] and sheet.source("A4") == ""


def test_cut_and_paste_move_the_merge(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, {"A1": "x", "D1": "=A1"}, "A1:B2")
    sheet.select("A1")
    sheet.cut()
    sheet.select("A4")
    assert sheet.paste()
    assert sheet.merges == ["A4:B5"] and sheet.source("A4") == "x" and sheet.source("D1") == "=A4"
    sheet.undo()
    assert sheet.merges == ["A1:B2"]


def test_a_paste_replaces_covered_ranges_but_does_not_cut_through_one(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, None, "B2:C2")
    clipboard(sheet, "1\t2\t3\n4\t5\t6")
    sheet.select("C2")  # the selection is B2:C2, and the paste starts at its left end
    sheet.select("A1")
    with pytest.raises(ValueError, match="cut the merged range B2:C2"):
        sheet.paste("a\tb\nc\td")
    assert sheet.value == {} and sheet.merges == ["B2:C2"]
    assert sheet.paste()
    assert sheet.merges == [] and sheet.source("C2") == "6"


def test_one_value_pasted_into_a_merged_cell_keeps_it_merged(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, None, "B2:C3")
    sheet.select("C3")
    assert sheet.paste("42")
    assert sheet.merges == ["B2:C3"] and sheet.value == {"B2": "42"}


def test_merged_cells_are_not_filled(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, {"A1": "1"}, "A3:B3")
    with pytest.raises(ValueError, match="unmerge A3:B3"):
        sheet.fill("A1:A1", "A1:A5")
    refused: list[str] = []
    sheet.bind("<<Refused>>", lambda _event: refused.append(sheet.problem))
    sheet.select("A1:A4")
    key(sheet, "<Control-d>")
    assert refused and "merged" in refused[0]
    assert sheet.value == {"A1": "1"}


def test_merged_ranges_follow_inserted_and_deleted_rows_and_columns(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, {"B2": "x", "E2": "=B2"}, "B2:C3")
    sheet.insert_rows(0)
    sheet.insert_columns(0, 2)
    assert sheet.merges == ["D3:E4"] and sheet.source("G3") == "=D3"
    sheet.insert_rows(3)  # inside: it grows
    assert sheet.merges == ["D3:E5"]
    sheet.delete_columns(4)  # one of its columns: it shrinks
    assert sheet.merges == ["D3:D5"]
    sheet.delete_rows(3, 2)
    assert sheet.merges == [], "one cell is not a merged range"
    for _ in range(3):
        sheet.undo()
    assert sheet.merges == ["D3:E4"]
    sheet.delete_rows(2, 2)
    assert sheet.merges == []
    sheet.undo()
    assert sheet.merges == ["D3:E4"] and sheet.source("D3") == "x"


def test_ctrl_plus_on_a_merged_cell_inserts_as_many_rows_as_it_has(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, None, "B2:B4", rows=20)
    sheet.select("B2")
    key(sheet, "<Control-plus>")
    assert sheet.rows == 23 and sheet.merges == ["B5:B7"]


def test_a_sheet_cannot_be_made_smaller_than_a_merged_range(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, None, "A1:C3", rows=10, columns=5)
    with pytest.raises(ValueError, match="A1:C3 is merged"):
        sheet.resize(2, 5)
    assert (sheet.rows, sheet.columns, sheet.merges) == (10, 5, ["A1:C3"])
    sheet.resize(3, 3)
    assert sheet.rows == 3


def test_loading_keeps_merges_that_hide_nothing(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, None, "A1:B1", "A3:B3")
    sheet.read_csv(io.StringIO("title,\r\n\r\nx,y\r\n"))
    assert sheet.merges == ["A1:B1"] and sheet.source("B3") == "y"
    out = io.StringIO()
    sheet.write_csv(out)
    assert out.getvalue() == "title,\r\n,\r\nx,y\r\n"


def test_fit_column_leaves_out_cells_over_several_columns(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": "a very long title that reaches over several columns", "A2": "b"})
    sheet.merge("A1:D1")
    sheet.fit_column(0)
    assert sheet.column_width(0) < 60


def test_a_disabled_sheet_draws_merges_without_a_selection(tk_root: tk.Tk) -> None:
    sheet = merged(tk_root, {"A1": "x"}, "A1:B2")
    sheet.select("A1:C3")
    sheet.configure(state="disabled")
    sheet.update()
    fills = {sheet.view.itemcget(block, "fill") for block in sheet.view.find_withtag("merge")}
    assert fills == {sheet._colours()["surface"]}
