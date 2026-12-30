"""Workbook: sheets with tabs, references between them, undo, and the keys and mouse of the tab bar."""

from __future__ import annotations

import gc
import random
import tkinter as tk
import weakref
from typing import Any

import pytest

from tkraft import look, sheet_formula, theme
from tkraft.sheet import Sheet
from tkraft.workbook import Workbook


def make(root: tk.Tk, sheets: Any = None, **options: Any) -> Workbook:
    root.deiconify()
    root.geometry("700x420")
    book = Workbook(root, sheets, **options)
    book.pack(fill="both", expand=True)
    root.update()
    book.focus_force()
    root.update()
    return book


def three(root: tk.Tk, **options: Any) -> Workbook:
    return make(root, {"Data": [["1"], ["2"], ["3"]], "Sums": [["=SUM(Data!A1:A3)", "=Data!A2*10"]], "My sheet": [["=Sums!A1+1"]]}, **options)


def get(book: Workbook, sheet: str, cell: str) -> Any:
    return book.sheet(sheet).get(cell)


def source(book: Workbook, sheet: str, cell: str) -> str:
    return book.sheet(sheet).source(cell)


def key(widget: tk.Misc, *sequences: str) -> None:
    for sequence in sequences:
        focus = widget.focus_get()
        assert focus is not None
        focus.event_generate(sequence, when="now")
        widget.update()


def tab(book: Workbook, name: str) -> tuple[int, int]:
    """The middle of the tab of a sheet."""
    book.update()
    number = book.names.index(name)
    _kind, _number, left, right = next(spot for spot in book.tabs._spots if spot[:2] == ("tab", number))
    return (left + right) // 2, book.tabs.winfo_height() // 2


def mouse(book: Workbook, kind: str, where: tuple[int, int], state: int = 0) -> None:
    book.tabs.event_generate(kind, x=where[0], y=where[1], state=state, when="now")
    book.update()


def click(book: Workbook, where: tuple[int, int]) -> None:
    mouse(book, "<ButtonPress-1>", where)
    mouse(book, "<ButtonRelease-1>", where)


def texts(book: Workbook) -> list[str]:
    book.update()
    return [book.tabs.itemcget(item, "text") for item in book.tabs.find_withtag("name")]


# -- what it is --------------------------------------------------------------------------------------


def test_a_new_workbook_has_one_empty_sheet_with_a_tab(tk_root: tk.Tk) -> None:
    book = make(tk_root)
    assert book.names == ["Sheet1"] and book.current == "Sheet1" and book.value == {"Sheet1": {}}
    assert isinstance(book.sheet(), Sheet)
    assert texts(book) == ["Sheet1"]


def test_formulas_read_other_sheets(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    assert (get(book, "Sums", "A1"), get(book, "Sums", "B1"), get(book, "My sheet", "A1")) == (6, 20, 7)
    book.sheet("Data").set("A2", 20)
    assert (get(book, "Sums", "A1"), get(book, "My sheet", "A1")) == (24, 25)
    book.sheet("Data").set("B1", "='My sheet'!A1*2")
    assert get(book, "Data", "B1") == 50
    book.sheet("Sums").set("C1", "=sum(data!a1:B1)")  # names and cells without regard to case
    assert get(book, "Sums", "C1") == 51


def test_a_change_reports_the_cells_of_every_sheet_it_reaches(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    heard: list[tuple[str, list[str]]] = []
    book.on_change = lambda name, cells: heard.append((name, cells))
    book.sheet("Data").set("A3", 4)
    assert sorted(heard) == [("Data", ["A3"]), ("My sheet", ["A1"]), ("Sums", ["A1"])]


def test_an_unknown_sheet_is_ref_until_it_appears(tk_root: tk.Tk) -> None:
    book = make(tk_root, {"One": [["=Two!A1+1", "=One!Z999"]]})
    assert get(book, "One", "A1") == sheet_formula.CellError("#REF!")
    assert get(book, "One", "B1") == sheet_formula.CellError("#REF!")
    book.add("Two", [["5"]])
    assert get(book, "One", "A1") == 6
    book.undo()
    assert get(book, "One", "A1") == sheet_formula.CellError("#REF!")
    book.redo()
    assert get(book, "One", "A1") == 6


def test_a_plain_sheet_says_ref_for_another_sheet(tk_root: tk.Tk) -> None:
    sheet = Sheet(tk_root, [["=Sheet2!A1"]])
    assert sheet.get("A1") == sheet_formula.CellError("#REF!")


def test_circles_across_sheets_are_found_and_recover(tk_root: tk.Tk) -> None:
    book = make(tk_root, {"A": [["=B!A1"]], "B": [["=C!A1", "=A!A1+1"]], "C": [["7"]]})
    assert get(book, "A", "A1") == 7 and get(book, "B", "B1") == 8
    book.sheet("C").set("A1", "=SUM(A!A1:A2)")
    for place in (("A", "A1"), ("B", "A1"), ("C", "A1"), ("B", "B1")):
        assert get(book, *place) == sheet_formula.CellError("#CYCLE!"), place
    book.sheet("B").set("A1", "3")
    assert (get(book, "A", "A1"), get(book, "B", "B1"), get(book, "C", "A1")) == (3, 4, 3)


def test_a_reference_to_the_own_cell_by_name_is_a_circle(tk_root: tk.Tk) -> None:
    book = make(tk_root, {"A": [["=A!A1"]]})
    assert get(book, "A", "A1") == sheet_formula.CellError("#CYCLE!")


def test_random_edits_across_sheets_give_what_a_new_workbook_gives(tk_root: tk.Tk) -> None:
    book = make(tk_root, {"A": None, "B": None, "C": None})
    chance = random.Random(3)

    def formula() -> str:
        sheet = chance.choice(["", "A!", "B!", "C!"])
        cell = f"{chance.choice('AB')}{chance.randint(1, 4)}"
        return chance.choice([str(chance.randint(0, 9)), f"={sheet}{cell}+1", f"=SUM({sheet}A1:{cell})", ""])

    for step in range(250):
        book.sheet(chance.choice("ABC")).set(f"{chance.choice('AB')}{chance.randint(1, 4)}", formula())
        if step % 10 == 9:
            fresh = Workbook(tk_root, book.value)
            for name in "ABC":
                assert dict(book.sheet(name)._engine.values()) == dict(fresh.sheet(name)._engine.values()), (step, name, book.value)
            fresh.destroy()


def test_copied_formulas_move_and_keep_the_name_of_the_sheet(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    sums = book.sheet("Sums")
    sums.fill("B1", "B1:B2")
    assert sums.source("B2") == "=Data!A3*10" and sums.get("B2") == 30


def test_inserted_and_deleted_rows_move_the_references_from_other_sheets(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    data = book.sheet("Data")
    data.insert_rows(0)
    assert source(book, "Sums", "A1") == "=SUM(Data!A2:A4)" and source(book, "Sums", "B1") == "=Data!A3*10"
    assert get(book, "Sums", "A1") == 6
    data.delete_rows(2)  # the row that held 2
    assert source(book, "Sums", "B1") == "=#REF!*10" and source(book, "Sums", "A1") == "=SUM(Data!A2:A3)"
    assert get(book, "Sums", "A1") == 4 and get(book, "My sheet", "A1") == 5
    assert book.undo()
    assert source(book, "Sums", "B1") == "=Data!A3*10" and get(book, "My sheet", "A1") == 7
    assert book.undo()
    assert source(book, "Sums", "B1") == "=Data!A2*10" and data.source("A1") == "1"
    assert book.redo() and book.redo()
    assert get(book, "My sheet", "A1") == 5


def test_rows_of_another_sheet_leave_references_alone(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    book.sheet("Sums").insert_rows(0, 3)
    assert source(book, "Sums", "A4") == "=SUM(Data!A1:A3)" and source(book, "My sheet", "A1") == "=Sums!A4+1"
    assert get(book, "My sheet", "A1") == 7


def test_cut_and_paste_takes_the_references_of_other_sheets_along(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    data = book.sheet("Data")
    data.select("A1:A3")
    data.cut()
    data.select("C5")
    assert data.paste()
    assert source(book, "Sums", "A1") == "=SUM(Data!C5:C7)" and get(book, "Sums", "A1") == 6
    assert book.undo()  # the paste
    assert source(book, "Sums", "A1") == "=SUM(Data!A1:A3)"


def test_a_smaller_sheet_makes_references_from_others_ref(tk_root: tk.Tk) -> None:
    book = make(tk_root, {"A": [["=B!E5"]], "B": None})
    assert get(book, "A", "A1") == 0
    book.sheet("B").resize(3, 3)
    assert get(book, "A", "A1") == sheet_formula.CellError("#REF!")
    book.undo()
    assert get(book, "A", "A1") == 0


# -- changing the sheets -----------------------------------------------------------------------------


def test_references_follow_a_new_name(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    book.rename("Data", "The data")
    assert source(book, "Sums", "A1") == "=SUM('The data'!A1:A3)" and source(book, "Sums", "B1") == "='The data'!A2*10"
    assert get(book, "My sheet", "A1") == 7
    book.rename("The data", "Bob's")
    assert source(book, "Sums", "B1") == "='Bob''s'!A2*10" and get(book, "Sums", "B1") == 20
    book.sheet("Bob's").set("A2", 4)
    assert get(book, "Sums", "B1") == 40
    book.undo()
    book.undo()
    book.undo()
    assert book.names[0] == "Data" and source(book, "Sums", "A1") == "=SUM(Data!A1:A3)" and get(book, "Sums", "B1") == 20
    book.redo()
    assert book.names[0] == "The data" and get(book, "Sums", "A1") == 6


@pytest.mark.parametrize("bad", ["", "   ", "x" * 32, "a[1]", "a:b", "what?", "a/b", "a\\b", "'a", "a'", "a\nb", "sums", 5, None])
def test_bad_names_are_refused(tk_root: tk.Tk, bad: Any) -> None:
    book = three(tk_root)
    with pytest.raises(ValueError):
        book.rename("Data", bad)
    assert book.names == ["Data", "Sums", "My sheet"] and not book.can_undo


def test_a_name_may_change_its_case(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    book.rename("Data", "DATA")
    assert book.names[0] == "DATA" and source(book, "Sums", "B1") == "=DATA!A2*10" and get(book, "Sums", "B1") == 20


def test_a_deleted_sheet_leaves_ref_and_comes_back_with_undo(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    data = book.sheet("Data")
    book.delete("Data")
    assert book.names == ["Sums", "My sheet"]
    assert source(book, "Sums", "A1") == "=SUM(#REF!)" and source(book, "Sums", "B1") == "=#REF!*10"
    assert get(book, "My sheet", "A1") == sheet_formula.CellError("#REF!")
    assert book.undo()
    assert book.names == ["Data", "Sums", "My sheet"] and book.current == "Data" and book.sheet("Data") is data
    assert source(book, "Sums", "A1") == "=SUM(Data!A1:A3)" and get(book, "My sheet", "A1") == 7
    data.set("A1", 100)
    assert get(book, "My sheet", "A1") == 106
    book.undo()
    book.redo()
    assert book.redo() is False
    book.undo()
    assert get(book, "My sheet", "A1") == 7


def test_the_last_sheet_stays(tk_root: tk.Tk) -> None:
    book = make(tk_root)
    with pytest.raises(ValueError, match="must have a sheet"):
        book.delete("Sheet1")


def test_add_and_move_and_their_undo(tk_root: tk.Tk) -> None:
    book = make(tk_root)
    book.add()
    book.add("First", at=0)
    assert book.names == ["First", "Sheet1", "Sheet2"] and book.current == "First"
    book.move("First", 2)
    assert book.names == ["Sheet1", "Sheet2", "First"] and texts(book) == book.names
    book.undo()
    book.undo()
    assert book.names == ["Sheet1", "Sheet2"]
    book.undo()
    assert book.names == ["Sheet1"] and not book.can_undo
    book.redo()
    book.redo()
    book.redo()
    assert book.names == ["Sheet1", "Sheet2", "First"]
    with pytest.raises(ValueError):
        book.move("First", 3)


def test_a_copy_has_the_cells_looks_and_colour_and_names_itself(tk_root: tk.Tk) -> None:
    book = make(tk_root, {"A": [["1", "=A!A1+1", "=B!A1"]], "B": [["9"]]})
    original = book.sheet("A")
    original.set_format("A1", number="0.00")
    original.merge("A3:B3")
    book.set_color("A", "danger")
    copy = book.copy("A")
    assert book.names == ["A", "A (2)", "B"] and book.current == "A (2)"
    assert copy.source("B1") == "='A (2)'!A1+1" and copy.source("C1") == "=B!A1"
    assert copy.text("A1") == "1.00" and copy.merges == ["A3:B3"] and book.color("A (2)") == "danger"
    copy.set("A1", 5)
    assert copy.get("B1") == 6 and original.get("B1") == 2
    assert book.copy("A").source("A1") == "1" and "A (3)" in book.names


def test_one_history_for_all_sheets_shows_where_the_step_was(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    book.sheet("Data").set("A1", 10)
    book.sheet("Sums").set("C1", "x")
    book.select("My sheet")
    assert book.sheet("My sheet").undo()
    assert book.current == "Sums" and source(book, "Sums", "C1") == ""
    assert book.sheet().undo()
    assert book.current == "Data" and source(book, "Data", "A1") == "1" and get(book, "Sums", "A1") == 6
    assert not book.can_undo and book.sheet("Sums").can_redo


def test_a_refused_change_leaves_no_step(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    with pytest.raises(ValueError):
        book.sheet("Data").delete_rows(0, 1000)
    with pytest.raises(ValueError):
        book.delete("No such")
    with pytest.raises(ValueError):
        book.set_color("Data", "not a colour")
    assert not book.can_undo and get(book, "Sums", "A1") == 6


def test_deleted_sheets_beyond_the_history_are_destroyed(tk_root: tk.Tk) -> None:
    book = make(tk_root, undo_limit=2)
    gone = []
    for number in range(5):
        gone.append(book.add(f"S{number}"))
        book.delete(f"S{number}")
    alive = [look.alive(sheet) for sheet in gone]
    assert alive == [False, False, False, True, True]
    book.undo()
    assert book.names == ["Sheet1", "S4"]
    orphan = book.add("Orphan")
    book.undo()
    book.sheet("Sheet1").set("A1", 1)  # the add cannot be redone any more
    assert not look.alive(orphan)


def test_value_replaces_the_sheets_and_the_history(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    saved = book.value
    book.delete("Sums")
    book.value = saved
    assert book.value == saved and book.names == list(saved) and not book.can_undo
    assert get(book, "My sheet", "A1") == 7 and book.current == "Data"
    for bad in ({}, {"a": None, "A": None}, {"a?": None}, {"a": 5}, []):
        with pytest.raises((ValueError, TypeError)):
            book.value = bad
    assert book.value == saved and get(book, "My sheet", "A1") == 7
    big = make(tk_root, {"Big": [[str(row)] for row in range(150)]})
    assert big.sheet().rows == 150


def test_loading_a_file_into_a_sheet_keeps_the_references(tk_root: tk.Tk, tmp_path: Any) -> None:
    book = three(tk_root)
    path = tmp_path / "data.csv"
    path.write_text("5\n6\n7\n")
    book.sheet("Data").read_csv(path)
    assert get(book, "Sums", "A1") == 18 and get(book, "My sheet", "A1") == 19 and not book.can_undo
    book.sheet("Data").set("A1", 0)
    assert get(book, "Sums", "A1") == 13


def test_too_much_work_across_sheets_ends_with_an_error(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    book = make(tk_root, {"A": [["1"]] * 50, "B": [[f"=SUM(A!A1:A{row + 1})"] for row in range(50)]})
    monkeypatch.setattr(sheet_formula, "MAX_READS", 200)
    book.sheet("A").set("A1", 2)
    assert any(str(get(book, "B", f"A{row}")) == "#VALUE!" for row in range(1, 51))
    monkeypatch.setattr(sheet_formula, "MAX_READS", 4_000_000)
    book.sheet("A").set("A1", 3)
    assert get(book, "B", "A50") == 52


# -- the keyboard and the mouse ----------------------------------------------------------------------


def test_control_page_keys_change_the_sheet_and_stop_at_the_ends(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    key(book, "<Control-Next>")
    assert book.current == "Sums" and book.focus_get() is book.sheet().view
    key(book, "<Control-Next>", "<Control-Next>")
    assert book.current == "My sheet"
    key(book, "<Control-Prior>")
    assert book.current == "Sums"
    key(book, "<Next>")
    assert book.current == "Sums" and book.sheet().active != "A1", "without Ctrl it moves a page"


def test_control_page_keys_take_what_is_typed_first(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    key(book, "<KeyPress-5>")
    key(book, "<Control-Next>")
    assert book.current == "Sums" and source(book, "Data", "A1") == "5" and get(book, "Sums", "A1") == 10


def test_each_sheet_keeps_its_selection(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    book.sheet().select("B3")
    key(book, "<Control-Next>")
    assert book.sheet().active == "A1"
    key(book, "<Control-Prior>")
    assert book.sheet().active == "B3"


def test_shift_f11_adds_a_sheet(tk_root: tk.Tk) -> None:
    book = make(tk_root)
    key(book, "<Shift-F11>")
    assert book.names == ["Sheet1", "Sheet2"] and book.current == "Sheet2"


def test_the_tab_bar_takes_the_keyboard_and_chooses_sheets(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    assert str(book.tabs.cget("takefocus")) == "1"
    book.tabs.focus_force()
    book.update()
    assert book.tabs.find_withtag("ring"), "the focus shows"
    key(book, "<End>")
    assert book.current == "My sheet" and book.focus_get() is book.tabs
    key(book, "<Left>", "<Left>", "<Left>")
    assert book.current == "Data"
    key(book, "<Right>")
    assert book.current == "Sums"
    key(book, "<Control-Right>")
    assert book.names == ["Data", "My sheet", "Sums"] and book.current == "Sums"
    key(book, "<Delete>")
    assert book.names == ["Data", "My sheet"]
    key(book, "<Control-z>")
    assert book.names == ["Data", "My sheet", "Sums"]


def test_f2_renames_in_the_tab(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    refused: list[str] = []
    book.bind("<<Refused>>", lambda _event: refused.append(book.problem))
    book.tabs.focus_force()
    book.update()
    key(book, "<F2>")
    entry = book.tabs.editor
    assert entry is not None and entry.get() == "Data" and book.focus_get() is entry
    entry.delete(0, "end")
    entry.insert(0, "sums")
    key(book, "<Return>")
    assert book.tabs.editor is entry and refused and "already" in refused[0]
    entry.delete(0, "end")
    entry.insert(0, "Input")
    key(book, "<Return>")
    assert book.tabs.editor is None and book.names[0] == "Input" and book.focus_get() is book.tabs
    key(book, "<F2>")
    assert book.tabs.editor is not None
    book.tabs.editor.insert(0, "zzz")
    key(book, "<Escape>")
    assert book.tabs.editor is None and book.names[0] == "Input"


def test_clicks_choose_add_rename_and_drag(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    click(book, tab(book, "Sums"))
    assert book.current == "Sums"
    _kind, _number, left, right = next(spot for spot in book.tabs._spots if spot[0] == "add")
    click(book, ((left + right) // 2, 10))
    assert book.names[-1] == "Sheet1" and book.current == "Sheet1"
    start, end = tab(book, "Data"), tab(book, "My sheet")
    mouse(book, "<ButtonPress-1>", start)
    mouse(book, "<B1-Motion>", end, 0x100)
    assert book.tabs.find_withtag("mark")
    mouse(book, "<ButtonRelease-1>", end, 0x100)
    assert book.names == ["Sums", "My sheet", "Data", "Sheet1"] and not book.tabs.find_withtag("mark")
    where = tab(book, "Sums")
    for kind in ("<ButtonPress-1>", "<ButtonRelease-1>") * 2:
        mouse(book, kind, where)
    assert book.tabs.editor is not None and book.tabs.editor.get() == "Sums"


def test_the_menu_of_a_tab(tk_root: tk.Tk) -> None:
    book = three(tk_root)
    mouse(book, "<Button-3>", tab(book, "Sums"))
    assert book.current == "Sums" and book.tabs.menu.is_open
    items = {entry.text: entry for entry in book.tabs.menu.items if entry}
    assert items["Move left"].enabled and items["Delete"].enabled
    colours = {entry.text: entry for entry in items["Colour"].items}
    colours["Red"].command()
    book.update()
    assert book.color("Sums") == "danger" and book.tabs.find_withtag("colour")
    items["Copy"].command()
    assert "Sums (2)" in book.names
    book.tabs.menu.close()


def test_read_only_and_disabled_refuse_changes(tk_root: tk.Tk) -> None:
    book = three(tk_root, read_only=True)
    refused: list[str] = []
    book.bind("<<Refused>>", lambda _event: refused.append(book.problem))
    assert all(book.sheet(name).read_only for name in book.names)
    book.tabs.focus_force()
    book.update()
    key(book, "<Delete>", "<F2>", "<Shift-F11>")
    assert book.names == ["Data", "Sums", "My sheet"] and book.tabs.editor is None and len(refused) == 3
    key(book, "<Right>")
    assert book.current == "Sums"
    book.read_only = False
    book.configure(state="disabled")
    book.update()
    assert str(book.tabs.cget("takefocus")) == "0" and not book.sheet().enabled
    click(book, tab(book, "Data"))
    key(book, "<Delete>", "<Right>")
    assert book.current == "Sums" and len(book.names) == 3
    book.configure(state="normal")
    click(book, tab(book, "Data"))
    assert book.current == "Data" and book.sheet().enabled


def test_many_tabs_scroll_and_the_current_one_stays_in_view(tk_root: tk.Tk) -> None:
    book = make(tk_root, {f"Sheet number {number}": None for number in range(30)})
    assert "Sheet number 29" not in texts(book)
    book.select("Sheet number 29")
    assert "Sheet number 29" in texts(book) and "Sheet number 0" not in texts(book)
    for _ in range(40):
        click(book, (5, 10))  # the arrow back
    assert texts(book)[0] == "Sheet number 0"


# -- looks and ends ----------------------------------------------------------------------------------


@pytest.mark.parametrize("options", [{"mode": "dark"}, {"style": "win95"}, {"style": "beos"}, {"contrast": "high"}])
def test_the_tabs_draw_in_every_look(tk_root: tk.Tk, options: dict[str, str]) -> None:
    handle = theme.attach(tk_root, options)
    book = three(tk_root)
    book.set_color("Sums", "#ffee00")
    book.tabs.focus_force()
    book.update()
    assert texts(book) == ["Data", "Sums", "My sheet"] and book.tabs.find_withtag("ring") and book.tabs.find_withtag("colour")
    before = book.tabs.itemcget(book.tabs.find_withtag("name")[1], "fill")
    handle.set_mode("light")
    book.update()
    assert before


def test_a_destroyed_workbook_leaves_nothing_behind(tk_root: tk.Tk) -> None:
    before = set(tk_root.tk.splitlist(tk_root.tk.call("after", "info")))
    book = three(tk_root)
    book.delete("Data")
    book.tabs.focus_force()
    book.tabs.start_rename()
    reference = weakref.ref(book)
    book.destroy()
    tk_root.update()
    assert set(tk_root.tk.splitlist(tk_root.tk.call("after", "info"))) <= before
    del book
    gc.collect()
    assert reference() is None


def test_a_reference_to_an_empty_sheet_reads_nothing_and_not_the_own_cells(tk_root: tk.Tk) -> None:
    book = make(tk_root, {"A": [["5", "=Empty!A1", "=SUM(Empty!A1:A1)", "=SUM(Empty!A1:A3)+COUNT(Empty!A1:A3)"]], "Empty": None})
    assert [get(book, "A", cell) for cell in ("B1", "C1", "D1")] == [0, 0, 0]


def test_a_moved_formula_that_names_its_own_sheet_follows(tk_root: tk.Tk) -> None:
    book = make(tk_root, {"Data": [[5, "=Data!A1*2", "=A1*3"]], "Else": []})
    sheet = book.sheet("Data")
    sheet.select("A1:C1")
    sheet.cut()
    sheet.select("A3")
    assert sheet.paste()
    assert [sheet.source(cell) for cell in ("B3", "C3")] == ["=Data!A3*2", "=A3*3"]
    assert [sheet.get(cell) for cell in ("B3", "C3")] == [10, 15]


@pytest.mark.parametrize("gone", ["undone add", "deleted"])
def test_writing_to_a_sheet_that_left_the_workbook_is_not_a_step(tk_root: tk.Tk, gone: str) -> None:
    book = make(tk_root, {"Data": [[1]]})
    told: list[str] = []
    sheet = book.add("New")
    if gone == "deleted":
        book.delete("New")
    else:
        assert book.undo()
    history = len(book._undo), book.can_redo
    book.on_change = lambda name, cells: told.append(name)
    sheet.set("A1", 3)
    sheet.insert_rows(0)
    assert sheet.get("A2") == 3
    assert (len(book._undo), book.can_redo, told) == (*history, [])
