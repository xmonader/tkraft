"""Sheet: moving, selecting, editing, filling, the clipboard, rows and columns, formats, files, undo and the three styles."""

from __future__ import annotations

import gc
import io
import random
import sys
import tkinter as tk
import weakref
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tkraft import look, sheet_formula, theme
from tkraft import sheet as sheets
from tkraft.sheet import Sheet

STYLES = ("win95", "beos")
SHIFT, CONTROL = 0x1, 0x4
DATA = {"A1": "Item", "B1": "Price", "A2": "Tea", "B2": "2", "A3": "Milk", "B3": "3", "B4": "=SUM(B2:B3)"}


def make(root: tk.Tk, data: Any = None, **options: Any) -> Sheet:
    root.deiconify()
    sheet = Sheet(root, data, **options)
    sheet.pack(fill="both", expand=True)
    root.update()
    sheet.focus_force()
    root.update()
    return sheet


def key(sheet: Sheet, *sequences: str) -> None:
    """Press keys where the keyboard is: in the editor while a cell is edited."""
    for sequence in sequences:
        (sheet.editor or sheet.view).event_generate(sequence, when="now")
        sheet.update()


def typed(sheet: Sheet, text: str) -> None:
    names = {" ": "space", "=": "equal", "+": "plus", "(": "parenleft", ")": "parenright", ":": "colon", ".": "period", "%": "percent"}
    for char in text:
        key(sheet, f"<KeyPress-{names.get(char, char)}>")


def centre(sheet: Sheet, cell: str) -> tuple[int, int]:
    box = sheet.cell_box(cell)
    assert box is not None, f"{cell} is not in view"
    return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2


def mouse(sheet: Sheet, kind: str, where: Any, state: int = 0) -> None:
    x, y = centre(sheet, where) if isinstance(where, str) else where
    sheet.view.event_generate(kind, x=x, y=y, state=state, when="now")
    sheet.update()


def click(sheet: Sheet, where: Any, state: int = 0) -> None:
    mouse(sheet, "<ButtonPress-1>", where, state)
    mouse(sheet, "<ButtonRelease-1>", where, state)


def double_click(sheet: Sheet, where: Any) -> None:
    """Tk makes a double click out of two presses."""
    place = centre(sheet, where) if isinstance(where, str) else where
    for kind in ("<ButtonPress-1>", "<ButtonRelease-1>") * 2:
        mouse(sheet, kind, place)


def drag(sheet: Sheet, start: Any, *stops: Any) -> None:
    mouse(sheet, "<ButtonPress-1>", start)
    for stop in stops:
        mouse(sheet, "<B1-Motion>", stop, 0x100)
    mouse(sheet, "<ButtonRelease-1>", stops[-1], 0x100)


def heading(sheet: Sheet, column: str = "", row: int = 0, border: bool = False) -> tuple[int, int]:
    """The middle (or the far border) of the heading of a column or a row."""
    if column:
        left, _top, right, _bottom = sheet.cell_box(f"{column}{sheet.first_row + 1}")
        return right - 1 if border else (left + right) // 2, 6
    _left, top, _right, bottom = sheet.cell_box((row - 1, sheet.first_column))
    return 6, bottom - 1 if border else (top + bottom) // 2


def handle(sheet: Sheet) -> tuple[int, int]:
    left, top, right, bottom = sheet.view.bbox("handle")
    return (left + right) // 2, (top + bottom) // 2


def drawn(sheet: Sheet, tag: str) -> list[str]:
    sheet.update()
    view = sheet.view
    items = sorted(view.find_withtag(tag), key=lambda item: (view.coords(item)[1], view.coords(item)[0]))
    return [view.itemcget(item, "text") for item in items]


def fills(sheet: Sheet, tag: str, option: str = "fill") -> set[str]:
    sheet.update()
    return {sheet.view.itemcget(item, option) for item in sheet.view.find_withtag(tag)}


def shown(sheet: Sheet, *names: str) -> list[str]:
    return [sheet.text(name) for name in names]


def clipboard(sheet: Sheet, text: str) -> None:
    sheet.clipboard_clear()
    sheet.clipboard_append(text)


# -- what it holds and shows -------------------------------------------------------------------------


def test_a_new_sheet_is_empty_with_letters_and_numbers_on_the_headings(tk_root: tk.Tk) -> None:
    sheet = make(tk_root)
    assert (sheet.rows, sheet.columns) == (100, 26) and sheet.value == {} and sheet.active == "A1" and sheet.selection == (0, 0, 0, 0)
    assert drawn(sheet, "column-heading")[:3] == ["A", "B", "C"] and drawn(sheet, "row-heading")[:3] == ["1", "2", "3"]
    assert drawn(sheet, "cell") == [] and not sheet.can_undo and not sheet.can_redo


def test_the_cells_show_values_and_formulas_show_results(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, DATA)
    assert drawn(sheet, "cell") == ["Item", "Price", "Tea", "2", "Milk", "3", "5"]
    assert sheet.get("B4") == 5 and sheet.source("B4") == "=SUM(B2:B3)" and sheet.get((3, 1)) == 5
    sheet.set("B2", 10)
    assert drawn(sheet, "cell")[-1] == "13" and sheet.can_undo


def test_data_can_be_rows_of_values(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, [["Name", "Age"], ["Ada", 36], ["Bob", None], [True, 0.1 + 0.2]])
    assert sheet.value == {"A1": "Name", "B1": "Age", "A2": "Ada", "B2": "36", "A3": "Bob", "A4": "TRUE", "B4": "0.30000000000000004"}
    assert sheet.get("A4") is True and sheet.text("B4") == "0.3"
    sheet.value = {"C1": "=1+1"}
    assert sheet.value == {"C1": "=1+1"} and not sheet.can_undo


@pytest.mark.parametrize(("act", "error"), [
    (lambda root: Sheet(root, rows=0), ValueError), (lambda root: Sheet(root, columns="3"), ValueError), (lambda root: Sheet(root, state="off"), ValueError),
    (lambda root: Sheet(root, frozen_rows=-1), ValueError), (lambda root: Sheet(root, frozen_columns=26), ValueError), (lambda root: Sheet(root, 5), TypeError),
    (lambda root: Sheet(root, {"A1": object()}), TypeError), (lambda root: Sheet(root, {"A1": float("nan")}), ValueError),
    (lambda root: Sheet(root, {"A101": 1}), ValueError), (lambda root: Sheet(root, {"1A": 1}), ValueError), (lambda root: Sheet(root).set("A1", "x" * 40000), ValueError),
    (lambda root: Sheet(root).set_format("A1", number="abc"), ValueError), (lambda root: Sheet(root).set_format("A1", align="up"), ValueError),
    (lambda root: Sheet(root).set_format("A1"), ValueError), (lambda root: Sheet(root).select("A1:A101"), ValueError), (lambda root: Sheet(root).get(3), ValueError),
    (lambda root: Sheet(root).set_column_width(0, 0), ValueError), (lambda root: Sheet(root).set_column_width(26, 50), ValueError),
    (lambda root: Sheet(root).insert_rows(101), ValueError), (lambda root: Sheet(root).delete_columns(0, 26), ValueError), (lambda root: Sheet(root, undo_limit=0), ValueError),
    (lambda root: Sheet(root).fill("A1:B2", "C3:D4"), ValueError), (lambda root: Sheet(root).select((3, 3, 1, 1, 1)), ValueError),
])
def test_bad_arguments_are_refused(tk_root: tk.Tk, act: Callable[[tk.Tk], Any], error: type[Exception]) -> None:
    with pytest.raises(error):
        act(tk_root)


def test_only_the_cells_in_view_are_drawn(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, rows=sheet_formula.MAX_ROWS, columns=sheet_formula.MAX_COLUMNS)
    sheet.set_many({(row, column): 1 for row in range(300) for column in range(30)})
    sheet.update()
    assert 0 < len(sheet.view.find_withtag("cell")) < 400 and len(sheet.view.find_all()) < 1500
    sheet.see("XFD1048576")
    sheet.set("XFD1048576", "end")
    assert drawn(sheet, "cell") == ["end"] and drawn(sheet, "row-heading")[-1] == "1048576" and drawn(sheet, "column-heading")[-1] == "XFD"
    assert sheet.cell_box("A1") is None


def test_a_number_that_does_not_fit_is_never_cut(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": "123456789", "A2": "=1/3", "A3": "a long line of text that does not fit", "A4": "two\nlines"})
    sheet.set_column_width(0, 40)
    sheet.set_format("A1", number="0.00")
    first, second, third, fourth = drawn(sheet, "cell")
    assert set(first) == {"#"} and second.startswith("0.3") and len(second) < 8 and third.endswith("\u2026") and "\n" not in fourth


def test_a_number_shows_as_many_digits_as_fit(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 1234567.5})
    font = look.font(sheet.view)
    room = font.measure("1234568")
    shorter = [f"{1234567.5:.{digits}g}".upper() for digits in range(1, 16)]
    for wide in range(room, room + 30):
        sheet.set_column_width(0, (wide + 2 * sheet.view.px(6)) * 100 / sheet.view.px(100))
        left, _top, right, _bottom = sheet.cell_box("A1")
        fitting = [text for text in shorter if font.measure(text) <= right - left - 2 * sheet.view.px(6)]
        assert drawn(sheet, "cell") == [fitting[-1]]


# -- moving and selecting ----------------------------------------------------------------------------


def test_the_arrows_move_and_stop_at_the_edges(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, rows=5, columns=3)
    key(sheet, "<Up>", "<Left>")
    assert sheet.active == "A1"
    key(sheet, "<Right>", "<Down>", "<Down>")
    assert sheet.active == "B3"
    key(sheet, *["<Down>"] * 5, *["<Right>"] * 5)
    assert sheet.active == "C5"
    key(sheet, "<Home>")
    assert sheet.active == "A5"
    key(sheet, "<Control-Home>")
    assert sheet.active == "A1"
    key(sheet, "<Tab>", "<Tab>", "<Shift-Tab>", "<Return>", "<Return>", "<Shift-Return>")
    assert sheet.active == "A2", "Enter goes back to the column where Tab started"


def test_shift_and_the_arrows_select_a_range(tk_root: tk.Tk) -> None:
    sheet = make(tk_root)
    told: list[tuple[int, ...]] = []
    sheet.bind("<<SelectionChanged>>", lambda _event: told.append(sheet.selection))
    sheet.select("C3")
    key(sheet, "<Shift-Right>", "<Shift-Down>", "<Shift-Down>")
    assert sheet.selection == (2, 2, 4, 3) and sheet.active == "C3"
    key(sheet, *["<Shift-Left>"] * 3)
    assert sheet.selection == (2, 0, 4, 2) and sheet.active == "C3", "the range turns around the active cell"
    assert told[0] == (2, 2, 2, 2) and told[-1] == (2, 0, 4, 2) and len(told) == 7
    key(sheet, "<Down>")
    assert sheet.selection == (3, 2, 3, 2)
    key(sheet, *["<Shift-Right>"] * 9)
    assert sheet.first_column > 0 and sheet.first_row == 0 and sheet.cell_box((3, 11)) is not None, "the view follows the far corner"


def test_control_and_the_arrows_jump_to_the_edges_of_the_data(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 1, "A2": 1, "A3": 1, "A7": 1, "A8": 1, "D1": 1})
    stops = []
    for _ in range(4):
        key(sheet, "<Control-Down>")
        stops.append(sheet.active)
    assert stops == ["A3", "A7", "A8", "A100"]
    key(sheet, "<Control-Up>", "<Control-Up>", "<Control-Up>", "<Control-Up>", "<Control-Right>")
    assert sheet.active == "D1"
    key(sheet, "<Control-Left>", "<Control-Shift-Down>")
    assert sheet.selection == (0, 0, 2, 0)
    key(sheet, "<Control-End>")
    assert sheet.active == "D8", "the last row and column that hold something"


def test_the_page_keys_and_the_view_follow(tk_root: tk.Tk) -> None:
    sheet = make(tk_root)
    key(sheet, "<Next>", "<Next>")
    row = sheet_formula.parse_cell(sheet.active)[0]
    assert row > 10 and sheet.cell_box(sheet.active) is not None and sheet.first_row > 0
    key(sheet, "<Prior>", "<Prior>")
    assert sheet.active == "A1" and sheet.first_row == 0


def test_whole_rows_columns_and_everything(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, rows=50, columns=8)
    click(sheet, heading(sheet, "C"))
    assert sheet.selection == (0, 2, 49, 2) and sheet.first_row == 0
    click(sheet, heading(sheet, "D"), SHIFT)
    assert sheet.selection == (0, 2, 49, 3)
    drag(sheet, heading(sheet, row=2), heading(sheet, row=4))
    assert sheet.selection == (1, 0, 3, 7)
    click(sheet, (6, 6))
    assert sheet.selection == (0, 0, 49, 7)
    sheet.select("B2")
    key(sheet, "<Shift-space>")
    assert sheet.selection == (1, 0, 1, 7) and sheet.active == "B2"
    sheet.select("B2")
    key(sheet, "<Control-space>")
    assert sheet.selection == (0, 1, 49, 1)
    key(sheet, "<Control-a>")
    assert sheet.selection == (0, 0, 49, 7)


def test_the_mouse_selects_and_drags(tk_root: tk.Tk) -> None:
    sheet = make(tk_root)
    click(sheet, "B2")
    assert sheet.active == "B2" and sheet.selection == (1, 1, 1, 1)
    click(sheet, "C4", SHIFT)
    assert sheet.selection == (1, 1, 3, 2) and sheet.active == "B2"
    drag(sheet, "C3", "B2", "A2")
    assert sheet.selection == (1, 0, 2, 2) and sheet.active == "C3"
    mouse(sheet, "<Motion>", "A5")
    assert sheet.selection == (1, 0, 2, 2), "the drag is over"


def test_a_drag_past_the_edge_scrolls_until_the_button_is_released(tk_root: tk.Tk) -> None:
    sheet = make(tk_root)
    height = sheet.view.winfo_height()
    mouse(sheet, "<ButtonPress-1>", "A1")
    mouse(sheet, "<B1-Motion>", (60, height + 30), 0x100)
    waited = tk.IntVar(tk_root)
    for _ in range(40):
        tk_root.after(50, lambda: waited.set(1))
        tk_root.wait_variable(waited)
        if sheet.first_row > 2:
            break
    assert sheet.first_row > 2 and sheet.selection[2] > 10
    mouse(sheet, "<ButtonRelease-1>", (60, height + 30), 0x100)
    before = sheet.selection
    tk_root.after(200, lambda: waited.set(1))
    tk_root.wait_variable(waited)
    assert sheet.selection == before


# -- editing -----------------------------------------------------------------------------------------


def test_typing_replaces_and_enter_goes_down(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": "old"})
    typed(sheet, "42")
    assert sheet.editing and sheet.editor.get() == "42" and sheet.get("A1") == "old"
    key(sheet, "<Return>")
    assert sheet.get("A1") == 42 and sheet.active == "A2" and not sheet.editing
    assert str(tk_root.focus_get()) == str(sheet.view), "the keyboard is back in the cells"
    typed(sheet, "=A1+1")
    key(sheet, "<Tab>")
    assert sheet.get("A2") == 43 and sheet.active == "B2"
    typed(sheet, "x")
    key(sheet, "<Return>")
    assert sheet.active == "A3"
    typed(sheet, "7")
    key(sheet, "<Up>")
    assert sheet.get("A3") == 7 and sheet.active == "A2", "an arrow ends what was begun by typing"


def test_f2_edits_the_source_and_escape_leaves_it(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": "=1+1"})
    key(sheet, "<F2>")
    assert sheet.editor.get() == "=1+1" and sheet.editor.index("insert") == 4
    key(sheet, "<Left>")
    assert sheet.editing and sheet.editor.index("insert") == 3, "the arrows move in the text"
    typed(sheet, "9")
    key(sheet, "<Escape>")
    assert not sheet.editing and sheet.source("A1") == "=1+1" and not sheet.can_undo
    double_click(sheet, "A1")
    assert sheet.editing
    typed(sheet, "0")
    click(sheet, "C3")
    assert sheet.source("A1") == "=1+10" and sheet.active == "C3", "a click elsewhere takes the text"
    key(sheet, "<F2>", "<Return>")
    assert sheet.source("C3") == "" and len(sheet.changed_cells) == 1, "nothing was typed, so nothing changed"


def test_delete_clears_the_range(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, DATA)
    sheet.select("A1:B3")
    key(sheet, "<Delete>")
    assert sheet.value == {"B4": "=SUM(B2:B3)"} and sheet.get("B4") == 0
    sheet.undo()
    assert sheet.value == DATA


def test_a_percent_keeps_its_look(tk_root: tk.Tk) -> None:
    sheet = make(tk_root)
    typed(sheet, "12%")
    key(sheet, "<Return>")
    assert sheet.get("A1") == 0.12 and sheet.text("A1") == "12%"
    sheet.undo()
    assert sheet.value == {} and sheet.format_of("A1") == ("general", "auto")


def test_the_editor_follows_its_cell_and_the_style(tk_root: tk.Tk) -> None:
    theme.attach(tk_root)
    sheet = make(tk_root)
    sheet.select("B3")
    key(sheet, "<F2>")
    before = sheet.editor.winfo_y()
    sheet.yview("scroll", 1, "units")
    sheet.update()
    assert sheet.editor.winfo_y() < before
    theme.get(tk_root).set_mode("dark")
    tk_root.update()
    assert sheet.editing and sheet.editor.cget("background") == look.colours(tk_root)["surface"]
    theme.get(tk_root).set_style("win95")
    tk_root.update()
    theme.get(tk_root).set_style("beos")
    tk_root.update()
    assert str(sheet.editor.cget("highlightcolor")) == look.style_colour(tk_root, "focus", "") != ""
    typed(sheet, "5")
    key(sheet, "<Return>")
    assert sheet.get("B3") == 5


def test_a_text_that_is_too_long_stays_in_the_editor(tk_root: tk.Tk) -> None:
    sheet = make(tk_root)
    key(sheet, "<F2>")
    sheet.editor.insert(0, "x" * 40000)
    key(sheet, "<Return>")
    assert sheet.editing and "32767" in sheet.problem and sheet.value == {}
    key(sheet, "<Escape>")
    assert not sheet.editing


# -- events ------------------------------------------------------------------------------------------


def test_the_event_names_every_cell_that_changed(tk_root: tk.Tk) -> None:
    told: list[Any] = []
    sheet = make(tk_root, DATA, on_change=lambda cells: told.append(cells))
    events: list[Any] = []
    sheet.bind("<<Changed>>", lambda _event: events.append(sheet.changed_cells))
    sheet.watch(lambda: events.append("watched"))
    sheet.set("B2", 4)
    assert told == [["B2", "B4"]] and events == [["B2", "B4"], "watched"]
    sheet.set("B2", 4)
    assert len(told) == 1, "the same text is no change"
    sheet.undo()
    assert told[-1] == ["B2", "B4"] and sheet.get("B4") == 5
    sheet.set("Z9", "x")
    assert told[-1] == ["Z9"]


def test_a_handler_may_write_to_the_sheet_or_destroy_it(tk_root: tk.Tk) -> None:
    sheet = make(tk_root)
    sheet.on_change = lambda cells: sheet.set("C1", len(sheet.value)) if cells == ["A1"] else None
    typed(sheet, "1")
    key(sheet, "<Return>")
    assert sheet.get("C1") == 1
    sheet.on_change = None
    sheet.undo()
    sheet.undo()
    assert sheet.value == {}
    sheet.on_change = lambda _cells: sheet.destroy()
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *details: errors.append(details)  # type: ignore[method-assign]
    sheet.view.event_generate("<KeyPress-5>", when="now")
    tk_root.update()
    sheet.editor.event_generate("<Return>", when="now")
    tk_root.update()
    assert errors == [] and not look.alive(sheet)
    told: list[Any] = []
    other = make(tk_root, on_change=told.append)
    other.bind("<<Changed>>", lambda _event: other.destroy())
    other.set("A1", 1)
    assert told == [], "a sheet that is gone tells nothing more"


# -- fill --------------------------------------------------------------------------------------------


def test_the_fill_handle_continues_a_series_and_copies_formulas(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 1, "A2": 3, "B1": "=A1*2", "B2": "=A2*2", "C1": "Week 1", "C2": "Week 2"})
    sheet.select("A1:C2")
    sheet.update()
    drag(sheet, handle(sheet), "C3", "C5")
    assert [sheet.get(f"A{row}") for row in range(1, 6)] == [1, 3, 5, 7, 9]
    assert sheet.source("B5") == "=A5*2" and sheet.get("B5") == 18 and sheet.text("C5") == "Week 5" and sheet.selection == (0, 0, 4, 2)
    sheet.undo()
    assert sheet.get("A3") is None and sheet.selection == (0, 0, 1, 2)


def test_fill_goes_every_way(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"C5": 5, "D5": 6, "H6": "=H5"})
    sheet.fill("C5:D5", "A5:F5")
    assert [sheet.get(f"{column}5") for column in "ABCDEF"] == [3, 4, 5, 6, 7, 8]
    sheet.fill("H6", "H4:H6")
    assert sheet.source("H4") == "=H3"
    sheet.fill("C5", "C5:C8")
    assert sheet.source("C8") == "5", "one number is repeated"
    sheet.fill("A9", "A9:C9")
    assert sheet.source("C9") == ""


def test_the_keyboard_fills_too(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 1, "A2": 2, "C1": 7, "C2": 8, "C3": 9})
    sheet.select("A1:A5")
    key(sheet, "<Control-d>")
    assert [sheet.get(f"A{row}") for row in range(1, 6)] == [1, 2, 3, 4, 5]
    sheet.select("C1:C3")
    key(sheet, "<Control-d>")
    assert [sheet.get(f"C{row}") for row in range(1, 4)] == [7, 7, 7], "a full range repeats its first row"
    sheet.select("A2:B2")
    key(sheet, "<Control-r>")
    assert sheet.get("B2") == 2


# -- the clipboard -----------------------------------------------------------------------------------


@pytest.mark.parametrize("table", [
    [["a", "b"], ["c", "d"]], [["tab\there", 'say "hi"'], ["two\nlines", '"quoted"']], [["", ""], ["", "x"]], [["x", ""]], [['"'], ['""'], ['"a"b']], [["a\rb"]],
    [["'", '"\t"']],
])
def test_tables_of_text_go_out_and_come_back(table: list[list[str]]) -> None:
    assert sheets.read_table(sheets.write_table(table)) == table


def test_text_from_excel_is_read() -> None:
    assert sheets.read_table('a\t"two\nlines"\r\n5\t"say ""hi"""\r\n') == [["a", "two\nlines"], ["5", 'say "hi"']]
    assert sheets.read_table('"open\tb\nc') == [['"open', "b"], ["c"]], "a quote that is never closed is text"
    assert sheets.read_table("") == [] and sheets.read_table("\n") == [[""]]


def test_random_tables_survive_the_clipboard() -> None:
    chance = random.Random(2)
    for _ in range(2000):
        width = chance.randint(1, 3)
        table = [["".join(chance.choices('a"\t\n\r ', k=chance.randint(0, 4))) for _ in range(width)] for _ in range(chance.randint(1, 3))]
        assert table == [[""]] or sheets.read_table(sheets.write_table(table)) == table, "only one empty cell leaves no trace in the text"


def test_copy_and_paste_move_the_references(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 1, "A2": 2, "B1": "=A1*$A$2"})
    sheet.set_format("B1", number="0.00")
    sheet.select("B1")
    key(sheet, "<Control-c>")
    assert sheet.clipboard_get() == "2.00"
    sheet.select("B2:B3")
    key(sheet, "<Control-v>")
    assert sheet.source("B2") == "=A2*$A$2" and sheet.source("B3") == "=A3*$A$2" and sheet.text("B2") == "4.00", "one cell fills the range"
    key(sheet, "<Control-z>")
    assert sheet.source("B2") == "" and sheet.format_of("B2") == ("general", "auto")


def test_cut_and_paste_take_the_references_along(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 5, "B1": "=A1+1", "C1": "=SUM(A1:B1)"})
    sheet.select("A1:B1")
    key(sheet, "<Control-x>")
    assert "A1" not in sheet.value
    sheet.select("A3")
    key(sheet, "<Control-v>")
    assert sheet.value == {"A3": "5", "B3": "=A3+1", "C1": "=SUM(A3:B3)"} and sheet.get("C1") == 11
    sheet.undo()
    sheet.undo()
    assert sheet.value == {"A1": "5", "B1": "=A1+1", "C1": "=SUM(A1:B1)"}


def test_text_from_another_program_is_pasted_as_typed(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"B2": "gone"})
    clipboard(sheet, '1\t2\r\n=A1+B1\t\r\n"two\nlines"\t1,234.5\r\n')
    key(sheet, "<Control-v>")
    assert sheet.get("A2") == 3 and sheet.get("B2") is None and sheet.get("A3") == "two\nlines" and sheet.get("B3") == 1234.5
    assert sheet.selection == (0, 0, 2, 1)


def test_a_paste_that_does_not_fit_changes_nothing_and_says_why(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, rows=3, columns=2)
    refused: list[str] = []
    sheet.bind("<<Refused>>", lambda _event: refused.append(sheet.problem))
    clipboard(sheet, "1\n2\n3")
    sheet.select("A2")
    key(sheet, "<Control-v>")
    assert sheet.value == {} and len(refused) == 1 and "fit" in refused[0]
    with pytest.raises(ValueError, match="fit"):
        sheet.paste("1\t2\t3")
    assert sheet.paste("") is False


def test_a_copied_empty_cell_empties_the_target(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"B1": 1})
    sheet.copy()
    sheet.select("B1")
    assert sheet.paste() and sheet.value == {}


def test_copying_a_whole_column_stops_at_the_data(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 1, "A3": 3}, rows=sheet_formula.MAX_ROWS)
    click(sheet, heading(sheet, "A"))
    key(sheet, "<Control-c>")
    assert sheet.clipboard_get() == "1\n\n3"
    sheet.set("XFD1048576" if sheet.columns > 26 else "Z1048576", 1)
    sheet.select_all()
    with pytest.raises(ValueError, match="cells"):
        sheet.copy()


def test_a_whole_column_or_row_is_pasted_once(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {**{f"A{row}": row for row in range(1, 6)}, "B8": "kept"})
    click(sheet, heading(sheet, "A"))
    key(sheet, "<Control-c>")
    click(sheet, heading(sheet, "B"))
    key(sheet, "<Control-v>")
    assert {name: text for name, text in sheet.value.items() if name[0] == "B"} == {**{f"B{row}": str(row) for row in range(1, 6)}, "B8": "kept"}
    click(sheet, heading(sheet, "C"))
    click(sheet, heading(sheet, "D"), SHIFT)
    key(sheet, "<Control-v>")
    assert [sheet.get(name) for name in ("C5", "D5", "C6", "D6", "E5")] == [5, 5, None, None, None], "but once in each column"
    sheet.value = {"A1": 1, "B1": 2}
    click(sheet, heading(sheet, row=1))
    key(sheet, "<Control-c>")
    click(sheet, heading(sheet, row=2))
    click(sheet, heading(sheet, row=3), SHIFT)
    key(sheet, "<Control-v>")
    assert sheet.value == {"A1": "1", "B1": "2", "A2": "1", "B2": "2", "A3": "1", "B3": "2"}


def test_a_refused_delete_between_cut_and_paste_changes_nothing(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 5, "C1": "=A1"})
    sheet.cut()
    with pytest.raises(ValueError, match="one must stay"):
        sheet.delete_rows(0, 100)
    sheet.select("B3")
    sheet.paste()
    assert sheet.source("C1") == "=B3" and sheet.get("C1") == 5


def test_many_formats_are_copied_and_pasted_in_step_with_their_number(tk_root: tk.Tk) -> None:
    def calls(count: int, act: Callable[[Sheet], Any]) -> int:
        sheet = Sheet(tk_root, [[row] for row in range(count)], rows=2 * count)
        for start in range(0, count, 2):
            sheet.set_format((start, 0), number="0.00")
        sheet.select((0, 0, count - 1, 0))
        found = 0

        def count_calls(_frame: Any, event: str, _argument: Any) -> None:
            nonlocal found
            found += event in ("call", "c_call")

        if act is not Sheet.copy:
            sheet.copy()
            sheet.select((0, 2))
        sys.setprofile(count_calls)
        try:
            act(sheet)
        finally:
            sys.setprofile(None)
        assert len(sheet.formats) == (count // 2 if act is Sheet.copy else count) and sheet.clipboard_get().startswith("0.00\n1\n2.00\n3")
        if act is Sheet.paste:
            assert shown(sheet, "C1", "C2", "C3") == ["0.00", "1", "2.00"]
        elif act is fill:
            assert shown(sheet, f"A{count + 1}", f"A{count + 2}") == [f"{count}.00", str(count + 1)]
        sheet.destroy()
        return found

    def fill(sheet: Sheet) -> None:
        sheet.fill((0, 0, sheet.rows // 2 - 1, 0), (0, 0, sheet.rows - 1, 0))

    for act in (Sheet.copy, Sheet.paste, fill):
        assert calls(400, act) < 7 * calls(100, act), "four times the formats, not sixteen times the work"


def test_formats_added_together_are_as_those_added_one_by_one() -> None:
    chance = random.Random(8)

    def one_by_one(formats: dict[Any, str], rect: Any, kind: str, value: str) -> dict[Any, str]:
        """The rule: what the new one covers goes, and a plain one is only kept where it hides another."""
        def over(one: Any) -> bool:
            return one[0] <= rect[2] and rect[0] <= one[2] and one[1] <= rect[3] and rect[1] <= one[3]

        def covered(one: Any) -> bool:
            return rect[0] <= one[0] and rect[1] <= one[1] and one[2] <= rect[2] and one[3] <= rect[3]

        kept = {(one, name): given for (one, name), given in formats.items() if name != kind or not covered(one)}
        if value != sheets.PLAIN[kind] or any(name == kind and over(one) for one, name in kept):
            kept[rect, kind] = value
        return kept

    def some() -> tuple[Any, str, str]:
        rows, columns = sorted(chance.choices(range(6), k=2)), sorted(chance.choices(range(5), k=2))
        kind = chance.choice(["number", "align"])
        return (rows[0], columns[0], rows[1], columns[1]), kind, chance.choice(["general", "0", "0.0"] if kind == "number" else ["auto", "left"])

    for _ in range(400):
        expected: dict[Any, str] = {}
        for one in (first := [some() for _ in range(chance.randint(0, 6))]):
            expected = one_by_one(expected, *one)
        found = sheets.with_formats({}, first)
        assert list(found.items()) == list(expected.items())
        for one in (more := [some() for _ in range(chance.randint(1, 8))]):
            expected = one_by_one(expected, *one)
        assert list(sheets.with_formats(found, more).items()) == list(expected.items())


def test_two_sheets_share_what_was_copied(tk_root: tk.Tk) -> None:
    first, second = make(tk_root, {"A1": "=1+1"}), make(tk_root, {"A1": 4})
    first.copy()
    second.select("B1")
    second.paste()
    assert second.source("B1") == "=1+1"
    first.cut()
    second.select("B2")
    second.paste()
    assert second.source("B2") == "=1+1" and second.get("A1") == 4


def test_a_cut_from_before_a_new_row_does_not_move_other_references(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 1, "A2": 2, "C1": "=A1", "C2": "=A2"})
    sheet.cut()
    sheet.insert_rows(0)
    sheet.set("D1", "=A1")
    sheet.select("E5")
    sheet.paste()
    assert sheet.source("D1") == "=A1", "the new A1 has nothing to do with the cell that was cut"
    assert sheet.get("E5") == 1 and sheet.source("C2") == "=A2" and sheet.source("C3") == "=A3"


def test_a_cut_that_was_undone_is_pasted_as_a_copy(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 1, "B1": "=A1"})
    sheet.cut()
    sheet.undo()
    sheet.select("C1")
    sheet.paste()
    assert sheet.value == {"A1": "1", "B1": "=A1", "C1": "1"}


# -- rows and columns --------------------------------------------------------------------------------


def test_rows_and_columns_come_and_go_with_their_look(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, DATA)
    sheet.set_format("B2:B4", number="0.00")
    sheet.set_row_height(2, 50)
    sheet.set_column_width(1, 120)
    sheet.insert_rows(1, 2)
    assert sheet.rows == 102 and sheet.source("B6") == "=SUM(B4:B5)" and sheet.text("B6") == "5.00" and sheet.text("B4") == "2.00"
    assert sheet.row_height(4) == 50 and sheet.row_height(2) != 50
    sheet.insert_columns(0)
    assert sheet.column_width(2) == 120 and sheet.text("C6") == "5.00"
    sheet.delete_rows(3)  # the row of Tea
    assert sheet.get("C5") == 3 and sheet.row_height(3) == 50
    for _ in range(3):
        sheet.undo()
    assert sheet.value == DATA and sheet.rows == 100 and sheet.columns == 26 and sheet.row_height(2) == 50 and sheet.column_width(1) == 120
    assert sheet.text("B4") == "5.00" and sheet.format_of("B5") == ("general", "auto")
    for _ in range(3):
        sheet.redo()
    assert sheet.get("C5") == 3 and sheet.rows == 101


def test_undoing_an_insert_restores_a_range_to_the_last_row(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": "=SUM(B5:B1048576)"})
    for _ in range(2):
        sheet.insert_rows(10)
        sheet.undo()
        assert sheet.source("A1") == "=SUM(B5:B1048576)"
    sheet.redo()
    sheet.undo()
    assert sheet.source("A1") == "=SUM(B5:B1048576)"


def test_undo_brings_back_the_values_lost_to_too_much_work(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    sheet = make(tk_root, rows=400, columns=4)
    sheet.set_many({(row, 0): 1 for row in range(350)})
    for start in range(0, 300, 100):
        sheet.set_many({(row, 1): f"=SUM(A{row + 1}:A{row + 50})" for row in range(start, start + 100)})
    before = {cell: sheet.get(cell) for cell in sheet.value}
    monkeypatch.setattr(sheet_formula, "MAX_READS", 8000)

    def errors() -> int:
        return sum(isinstance(sheet.get((row, 1)), sheet_formula.CellError) for row in range(sheet.rows))

    sheet.insert_rows(0)
    assert errors() == 0, "nothing but the places changed"
    sheet.undo()
    assert {cell: sheet.get(cell) for cell in sheet.value} == before
    for act in (lambda: sheet.set_many({(row, 0): 2 for row in range(350)}), lambda: sheet.delete_rows(20, 1), lambda: sheet.resize(500, 4)):
        monkeypatch.setattr(sheet_formula, "MAX_READS", 500)
        act()
        assert errors() or sheet.rows == 500
        sheet.undo()
        assert {cell: sheet.get(cell) for cell in sheet.value} == before
    sheet.set_many({(row, 0): 2 for row in range(350)})
    assert errors()
    sheet.set_column_width(0, 50)
    sheet.undo()
    assert errors(), "a step that computes nothing has no values to put back"
    sheet.undo()
    assert {cell: sheet.get(cell) for cell in sheet.value} == before
    sheet.redo()
    sheet.undo()
    assert {cell: sheet.get(cell) for cell in sheet.value} == before


def test_the_keyboard_inserts_and_deletes(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, DATA)
    sheet.select("A2:A3")
    key(sheet, "<Control-plus>")
    assert sheet.rows == 102 and sheet.text("A4") == "Tea"
    key(sheet, "<Control-minus>")
    assert sheet.value == DATA
    click(sheet, heading(sheet, "A"))
    key(sheet, "<Control-minus>")
    assert sheet.columns == 25 and sheet.text("A1") == "Price"


def test_the_border_of_a_heading_changes_the_size(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"B1": "a rather long text in the cell"})
    width, height = sheet.column_width(1), sheet.row_height(0)
    x, y = heading(sheet, "B", border=True)
    mouse(sheet, "<Motion>", (x, y))
    assert "double_arrow" in str(sheet.view.cget("cursor"))
    drag(sheet, (x, y), (x + 20, y), (x + 40, y))
    assert sheet.column_width(1) == width + 40 and sheet.selection == (0, 0, 0, 0)
    x, y = heading(sheet, row=1, border=True)
    drag(sheet, (x, y), (x, y + 15), (x, y + 10))
    assert sheet.row_height(0) == height + 10
    sheet.undo()
    sheet.undo()
    assert sheet.column_width(1) == width and sheet.row_height(0) == height and not sheet.can_undo
    x, y = heading(sheet, "B", border=True)
    drag(sheet, (x, y), (x - 500, y))
    assert sheet.column_width(1) == sheets.LEAST
    double_click(sheet, heading(sheet, "B", border=True))
    assert sheet.column_width(1) > width and drawn(sheet, "cell") == ["a rather long text in the cell"]


def test_what_a_program_does_while_a_border_is_dragged_stays(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 5, "B1": 6})
    width = sheet.column_width(0)
    x, y = heading(sheet, "A", border=True)
    mouse(sheet, "<ButtonPress-1>", (x, y))
    mouse(sheet, "<B1-Motion>", (x + 30, y), 0x100)
    assert sheet.column_width(0) == width + 30 and sheet.cell_box("B1")[0] == sheet.cell_box("A1")[0] + round(width + 30)
    sheet.set_format("A1", number="0.00")
    mouse(sheet, "<B1-Motion>", (x + 40, y), 0x100)
    assert sheet.text("A1") == "5.00"
    mouse(sheet, "<ButtonRelease-1>", (x + 40, y), 0x100)
    assert sheet.text("A1") == "5.00" and sheet.column_width(0) == width + 40 and sheet.undo_count == 2
    sheet.undo()
    assert sheet.text("A1") == "5.00" and sheet.column_width(0) == width
    sheet.undo()
    assert sheet.text("A1") == "5" and sheet.column_width(0) == width, "the step of the format knows nothing of the drag"


def test_disabling_a_sheet_ends_the_drag_of_a_border(tk_root: tk.Tk) -> None:
    sheet = make(tk_root)
    width, x, y = sheet.column_width(0), *heading(sheet, "A", border=True)
    mouse(sheet, "<ButtonPress-1>", (x, y))
    mouse(sheet, "<B1-Motion>", (x + 30, y), 0x100)
    sheet.configure(state="disabled")
    mouse(sheet, "<ButtonRelease-1>", (x + 30, y), 0x100)
    sheet.configure(state="normal")
    assert sheet.column_width(0) == width and not sheet.can_undo and heading(sheet, "A", border=True) == (x, y)


def test_a_border_of_a_column_that_moved_away_is_let_go(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, columns=3)
    width, x, y = sheet.column_width(0), *heading(sheet, "C", border=True)
    mouse(sheet, "<ButtonPress-1>", (x, y))
    mouse(sheet, "<B1-Motion>", (x + 30, y), 0x100)
    sheet.delete_columns(0)
    mouse(sheet, "<B1-Motion>", (x + 40, y), 0x100)
    mouse(sheet, "<ButtonRelease-1>", (x + 40, y), 0x100)
    assert [sheet.column_width(column) for column in range(2)] == [width] * 2 and sheet.undo_count == 1


def test_the_keyboard_changes_the_size(tk_root: tk.Tk) -> None:
    sheet = make(tk_root)
    width, height = sheet.column_width(0), sheet.row_height(0)
    key(sheet, "<Alt-Shift-Right>", "<Alt-Shift-Right>", "<Alt-Shift-Left>", "<Alt-Shift-Down>")
    assert sheet.column_width(0) == width + sheets.STEP and sheet.row_height(0) == height + sheets.STEP and sheet.active == "A1"


def test_frozen_rows_and_columns_stay_in_view(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {(row, column): f"{sheet_formula.cell_name(row, column)}" for row in range(60) for column in range(20)}, frozen_rows=1, frozen_columns=1)
    sheet.see("N50")
    sheet.update()
    texts = drawn(sheet, "cell")
    assert "A1" in texts and "N50" in texts and "N1" in texts and "A50" in texts and "B2" not in texts
    assert sheet.cell_box("A1") is not None and sheet.cell_box("B2") is None
    click(sheet, "A50")
    assert sheet.active == "A50"
    before = sheet.first_row
    click(sheet, "A1")
    assert sheet.first_row == before, "a frozen cell is in view already"
    sheet.select("A1")
    key(sheet, "<Right>")
    assert sheet.active == "B1" and sheet.cell_box("B1") is not None, "the view comes back"
    sheet.frozen_rows = 0
    sheet.update()
    assert sheet.frozen_rows == 0 and "A1" not in drawn(sheet, "cell")


def test_more_frozen_than_fits_leaves_room_to_scroll(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, frozen_rows=90)
    sheet.see("A95")
    assert sheet.cell_box("A95") is not None and sheet.frozen_rows == 90


def test_a_sheet_without_room_for_a_cell_still_draws(tk_root: tk.Tk) -> None:
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *details: errors.append(details)  # type: ignore[method-assign]
    sheet = make(tk_root, DATA, frozen_rows=2, frozen_columns=1)
    sheet.edit("5")
    for size in ("60x40", "40x60", "600x400"):
        tk_root.geometry(size)
        tk_root.update()
        assert sheet.yview() is not None and sheet.first_row >= 0
    assert errors == [] and "Tea" in drawn(sheet, "cell") and sheet.editing


# -- formats -----------------------------------------------------------------------------------------


def test_formats_belong_to_ranges(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 1234.5, "A2": "text", "B1": 0.5})
    sheet.set_format("A1:A100", number="#,##0.00")
    sheet.set_format("B1", number="0%", align="center")
    assert shown(sheet, "A1", "A2", "B1") == ["1,234.50", "text", "50%"] and sheet.get("A1") == 1234.5
    sheet.set_format("A1", align="left")
    assert sheet.format_of("A1") == ("#,##0.00", "left") and sheet.format_of("A2") == ("#,##0.00", "auto")
    sheet.undo()
    assert sheet.format_of("A1") == ("#,##0.00", "auto")
    sheet.undo()
    sheet.undo()
    assert shown(sheet, "A1", "B1") == ["1234.5", "0.5"]
    sheet.redo()
    assert sheet.text("A1") == "1,234.50"


def test_numbers_stand_at_the_right_and_text_at_the_left(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 5, "A2": "text", "A3": True})
    sheet.update()

    def anchors() -> list[str]:
        view = sheet.view
        return [view.itemcget(item, "anchor") for item in sorted(view.find_withtag("cell"), key=lambda item: view.coords(item)[1])]

    assert anchors() == ["e", "w", "center"]
    sheet.set_format("A1:A3", align="center")
    sheet.update()
    assert anchors() == ["center"] * 3


def test_formatting_the_same_cells_again_and_again_does_not_pile_up(tk_root: tk.Tk) -> None:
    sheet = make(tk_root)
    for turn in range(50):
        sheet.set_format("A1:B9", number="0" if turn % 2 else "0.0")
        sheet.set_format("A2", number="0.00")
    assert len(sheet.formats) <= 2
    sheet.set_format("A1:C9", number="0%")
    assert list(sheet.formats) == [((0, 0, 8, 2), "number")] and sheet.format_of("A2") == ("0%", "auto"), "the later one counts"


# -- undo --------------------------------------------------------------------------------------------


def test_random_work_can_be_undone_and_done_again(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, DATA, rows=12, columns=6, undo_limit=500)
    chance = random.Random(8)

    def state() -> Any:
        return (sheet.value, sheet.rows, sheet.columns, {name: sheet.text(name) for name in sheet.value}, dict(sheet.formats),
                [sheet.column_width(column) for column in range(sheet.columns)], [sheet.row_height(row) for row in range(sheet.rows)])

    def cell() -> str:
        return sheet_formula.cell_name(chance.randrange(sheet.rows), chance.randrange(sheet.columns))

    def two() -> tuple[str, str]:
        row, column = chance.randrange(sheet.rows - 1), chance.randrange(sheet.columns - 1)
        return sheet_formula.cell_name(row, column), sheet_formula.cell_name(row + 1, column + 1)

    def paste() -> None:
        sheet.select(":".join(two()))
        chance.choice([sheet.copy, sheet.cut])()
        sheet.select(two()[0])
        sheet.paste()

    def fill() -> None:
        first, last = two()
        sheet.fill(first, f"{first}:{first[0]}{last[1:]}")

    acts = [lambda: sheet.set(cell(), chance.choice(["", 5, "x", f"={cell()}+1", f"=SUM({cell()}:{cell()})"])), paste, fill,
            lambda: sheet.set_format(":".join(two()), number=chance.choice(["0", "0.00", "general"])), lambda: sheet.clear(":".join(two())),
            lambda: sheet.insert_rows(chance.randrange(sheet.rows)), lambda: sheet.insert_columns(chance.randrange(sheet.columns)),
            lambda: sheet.delete_rows(chance.randrange(sheet.rows)) if sheet.rows > 5 else None,
            lambda: sheet.delete_columns(chance.randrange(sheet.columns)) if sheet.columns > 4 else None,
            lambda: sheet.set_column_width(chance.randrange(sheet.columns), chance.randint(20, 90))]
    sheet.clear_undo()
    states = [state()]
    for _ in range(150):
        chance.choice(acts)()
        while len(states) <= sheet.undo_count:
            states.append(state())  # one step for each act; a cut and a paste are two
        states[sheet.undo_count] = state()
    final, steps = state(), sheet.undo_count
    assert steps > 80
    for place in range(steps - 1, -1, -1):
        assert sheet.undo()
        if place == 0:
            assert state() == states[0]
    assert not sheet.can_undo and not sheet.undo()
    while sheet.can_redo:
        sheet.redo()
    assert state() == final


def test_the_undo_keys(tk_root: tk.Tk) -> None:
    sheet = make(tk_root)
    typed(sheet, "1")
    key(sheet, "<Return>", "<Control-z>")
    assert sheet.value == {} and sheet.active == "A1"
    key(sheet, "<Control-y>", "<Control-z>", "<Control-Shift-Z>")
    assert sheet.value == {"A1": "1"}


# -- read only and disabled --------------------------------------------------------------------------


def test_a_read_only_sheet_can_be_read_and_copied(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, DATA, read_only=True)
    typed(sheet, "5")
    key(sheet, "<F2>", "<Delete>", "<Control-d>", "<Control-plus>", "<Control-minus>", "<Control-c>", "<Control-v>", "<Control-x>")
    x, y = heading(sheet, "B", border=True)
    drag(sheet, (x, y), (x + 40, y))
    double_click(sheet, "A1")
    assert sheet.value == DATA and not sheet.editing and not sheet.can_undo and sheet.rows == 100
    assert sheet.clipboard_get() == "Item" and not sheet.view.find_withtag("handle")
    key(sheet, "<Down>")
    assert sheet.active == "A2"
    sheet.set("A1", "by the program")
    assert sheet.get("A1") == "by the program"
    key(sheet, "<Control-z>")
    assert sheet.get("A1") == "by the program"


def test_a_disabled_sheet_takes_nothing(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, DATA)
    key(sheet, "<F2>")
    sheet.configure(state="disabled")
    sheet.update()
    assert not sheet.editing and sheet.cget("state") == "disabled" and fills(sheet, "cell") == {look.colours(tk_root)["text_disabled"]}
    click(sheet, "B3")
    typed(sheet, "5")
    key(sheet, "<Down>")
    assert sheet.active == "A1" and sheet.value == DATA and not sheet.view.find_withtag("active") and str(sheet.view.cget("takefocus")) == "0"
    sheet.configure(state="normal")
    key(sheet, "<Down>")
    assert sheet.active == "A2"


def test_disabling_a_sheet_closes_its_menu(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, {"A1": 5})
    key(sheet, "<Shift-F10>")
    assert sheet.menu.is_open
    clear = {item.text: item for item in sheet.menu.items if item}["Clear"]
    sheet.configure(state="disabled")
    sheet.update()
    assert not sheet.menu.is_open
    clear.command()
    assert sheet.value == {"A1": "5"}, "an entry that was chosen before does nothing either"


# -- files -------------------------------------------------------------------------------------------


def test_csv_goes_out_and_comes_back(tk_root: tk.Tk, tmp_path: Path) -> None:
    sheet = make(tk_root, {"A1": "a, b", "B1": 'say "hi"', "A2": "two\nlines", "B2": "=1/4", "D4": "'=1+1", "A3": "007", "B3": "'12", "C1": "TRUE"})
    path = tmp_path / "table.csv"
    assert sheet.write_csv(path) == 4
    assert path.read_bytes().decode() == '"a, b","say ""hi""",TRUE,\r\n"two\nlines",0.25,,\r\n007,12,,\r\n,,,\'=1+1\r\n'
    sheet.write_csv(path, formulas_too=True)
    other = make(tk_root, rows=2, columns=2)
    assert other.read_csv(path) == 4 and other.value == sheet.value and (other.rows, other.columns) == (4, 4) and not other.can_undo
    other.read_csv(io.StringIO("=1+1;2"), delimiter=";", formulas_too=False)
    assert other.get("A1") == "=1+1" and other.get("B1") == 2 and other.rows == 4


def test_a_csv_that_cannot_be_read_leaves_the_sheet_alone(tk_root: tk.Tk, tmp_path: Path) -> None:
    sheet = make(tk_root, DATA)
    path = tmp_path / "bad.csv"
    path.write_bytes(b"a,b\r\n\xff\xfe,c")
    with pytest.raises(ValueError):
        sheet.read_csv(path)
    with pytest.raises(ValueError, match="A2"):
        sheet.read_csv(io.StringIO("ok\r\n" + "x" * 40000))
    with pytest.raises(ValueError):
        sheet.read_csv(io.StringIO("x" * 200000))
    with pytest.raises(ValueError, match="columns"):
        sheet.read_csv(io.StringIO("," * 20000))
    with pytest.raises(FileNotFoundError):
        sheet.read_csv(tmp_path / "nothing.csv")
    with pytest.raises(ValueError, match="delimiter"):
        sheet.write_csv(path, delimiter=";;")
    assert sheet.value == DATA
    sheet.set("A1", "'=cmd")
    out = io.StringIO()
    sheet.write_csv(out, formatted=True)
    assert out.getvalue().startswith("'=cmd,Price")
    sheet.read_csv(io.StringIO(""))
    assert sheet.value == {} and sheet.rows == 100


# -- menu --------------------------------------------------------------------------------------------


def test_the_menu_works_on_the_selection(tk_root: tk.Tk) -> None:
    sheet = make(tk_root, DATA)
    sheet.select("A1:B2")
    mouse(sheet, "<Button-3>", "B2")
    assert sheet.menu.is_open and sheet.selection == (0, 0, 1, 1)
    items = {item.text: item for item in sheet.menu.items if item}
    assert items["Delete rows"].enabled and items["Paste"].enabled
    items["Clear"].command()
    assert "A1" not in sheet.value
    sheet.menu.close()
    mouse(sheet, "<Button-3>", "C5")
    assert sheet.active == "C5"
    sheet.menu.close()
    sheet.read_only = True
    key(sheet, "<Shift-F10>")
    assert sheet.menu.is_open and not {item.text: item for item in sheet.menu.items if item}["Clear"].enabled
    sheet.menu.close()


# -- styles ------------------------------------------------------------------------------------------


def reliefs(root: tk.Tk, sheet: Sheet) -> set[tuple[str, str, str]]:
    """The fill, the outline and the relief of every box that the view draws."""
    root.update()
    root.__dict__.setdefault("_tkrad_paint", {}).clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    sheet.view.redraw()
    return {(entry[4], entry[5], entry[-3]) for entry in root.__dict__["_tkrad_paint"] if entry[0] == "box"}


@pytest.mark.parametrize("style", STYLES)
def test_a_classic_sheet_has_raised_headings_and_the_selection_colour(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    sheet = make(tk_root, DATA)
    p = look.colours(tk_root)
    sheet.select("A1:B3")
    assert (p["window"], "", "raised") in reliefs(tk_root, sheet) and (p["surface_alt"], "", "sunken") in reliefs(tk_root, sheet)
    fill, ink = look.chosen(sheet, p, True)
    assert fills(sheet, "selection") == {fill} and p["accent_soft"] not in fills(sheet, "selection")
    assert fills(sheet, "outline") == {look.style_colour(tk_root, "focus", p["accent"])}
    assert theme.contrast_ratio(ink, fill) >= 4.5 and ink in fills(sheet, "cell")
    before = reliefs(tk_root, sheet)
    mouse(sheet, "<Motion>", heading(sheet, "D"))
    assert reliefs(tk_root, sheet) == before, "nothing lights up under the pointer"
    mouse(sheet, "<ButtonPress-1>", heading(sheet, "D"))
    assert (p["window"], "", "pressed") in reliefs(tk_root, sheet)
    mouse(sheet, "<ButtonRelease-1>", heading(sheet, "D"))
    assert (p["window"], "", "pressed") not in reliefs(tk_root, sheet)
    other = tk.Entry(tk_root)
    other.pack()
    other.focus_force()
    tk_root.update()
    assert fills(sheet, "selection") == {look.chosen(sheet, p, False)[0]}, "grey while the keyboard is elsewhere"


@pytest.mark.parametrize("style", STYLES)
def test_the_box_of_a_classic_sheet_lies_in(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    sheet = make(tk_root)
    p = look.colours(tk_root)
    assert sheet.backing.relief == "sunken" and str(sheet.view.itemcget("ground", "fill")) == p["surface"]
    key(sheet, "<F2>")
    assert sheet.editor.cget("background") == p["surface"] and str(sheet.editor.cget("highlightcolor")) == look.style_colour(tk_root, "focus", p["accent"])


def test_the_modern_sheet_tints_the_selection_and_lights_a_heading(tk_root: tk.Tk) -> None:
    theme.attach(tk_root)
    sheet = make(tk_root, DATA)
    p = look.colours(tk_root)
    sheet.select("A1:B3")
    assert fills(sheet, "selection") == {p["accent_soft"]} and fills(sheet, "outline") == {p["accent"]}
    assert p["hover"] not in fills(sheet, "heading")
    mouse(sheet, "<Motion>", heading(sheet, "D"))
    assert p["hover"] in fills(sheet, "heading")
    mouse(sheet, "<Motion>", "D5")
    assert p["hover"] not in fills(sheet, "heading")
    theme.get(tk_root).set_style("win95")
    tk_root.update()
    assert fills(sheet, "selection") == {look.chosen(sheet, look.colours(tk_root), True)[0]}


# -- the end of the widget ----------------------------------------------------------------------------


def test_nothing_is_left_when_it_goes_in_the_middle_of_something(tk_root: tk.Tk) -> None:
    theme.attach(tk_root)
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *details: errors.append(details)  # type: ignore[method-assign]
    gone = []
    for kind in ("drag", "edit", "menu", "resize", "fill"):
        sheet = make(tk_root, DATA)
        gone.append(weakref.ref(sheet))
        if kind == "drag":
            mouse(sheet, "<ButtonPress-1>", "A1")
            mouse(sheet, "<B1-Motion>", (60, sheet.view.winfo_height() + 40), 0x100)
        elif kind == "edit":
            typed(sheet, "12")
        elif kind == "menu":
            mouse(sheet, "<Button-3>", "A1")
        elif kind == "resize":
            mouse(sheet, "<ButtonPress-1>", heading(sheet, "B", border=True))
        else:
            mouse(sheet, "<ButtonPress-1>", handle(sheet))
        sheet.copy()
        sheet.destroy()
        del sheet
        waited = tk.IntVar(tk_root)
        tk_root.after(120, lambda variable=waited: variable.set(1))  # type: ignore[misc]
        tk_root.wait_variable(waited)
        theme.get(tk_root).set_mode("dark")
        theme.get(tk_root).set_mode("light")
        tk_root.update()
    gc.collect()
    assert errors == [] and [ref() for ref in gone] == [None] * 5
