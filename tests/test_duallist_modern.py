"""DualList: search, counts and keys. PropertyGrid: its editors and what counts as an edit."""

from __future__ import annotations

import datetime
import tkinter as tk
from collections.abc import Iterator
from typing import Any

import pytest

from tkraft import buttons, fields, look, pickers, theme
from tkraft.codeview import CodeEditor
from tkraft.duallist import DualList
from tkraft.markdown import MarkdownView
from tkraft.propgrid import Field, PropertyGrid


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    """A visible window; a test fails when a callback raised."""
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("700x600+0+0")
    tk_root.update()
    yield tk_root
    assert errors == []


def key(widget: tk.Misc, keysym: str, state: int = 0) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    widget.update()


def click(widget: tk.Misc, x: int, y: int, state: int = 0) -> None:
    widget.event_generate("<ButtonPress-1>", x=x, y=y, state=state)
    widget.event_generate("<ButtonRelease-1>", x=x, y=y, state=state)
    widget.update()



def make(screen: tk.Tk, **options: Any) -> DualList:
    dual = DualList(screen, items=["Ann", "Bob", "Anton", "Cy"], **options)
    dual.place(x=0, y=0, width=500, height=300)
    screen.update()
    return dual


def test_the_header_counts_and_the_search_narrows_what_add_all_moves(screen: tk.Tk) -> None:
    dual = make(screen, searchable=True)
    left = dual._left
    assert left.count.cget("text") == "4" and left.search is not None
    left.search.value = "an"
    assert dual.available_box.rows == ["Ann", "Anton"] and left.count.cget("text") == "2 of 4"
    dual.add_all()
    assert dual.value == ["Ann", "Anton"] and dual.available_box.rows == []
    assert str(dual.buttons["add"].cget("state")) == "disabled"
    left.search.value = ""
    assert dual.available_box.rows == ["Bob", "Cy"] and str(dual.buttons["add"].cget("state")) == "normal"


def test_the_arrow_keys_choose_and_move(screen: tk.Tk) -> None:
    dual = make(screen)
    key(dual.available_box, "Down")
    key(dual.available_box, "Down", 0x1)
    key(dual.available_box, "Right")
    assert dual.value == ["Ann", "Bob"]
    key(dual.selected_box, "End")
    key(dual.selected_box, "Left")
    assert dual.value == ["Ann"]


def test_a_dual_list_follows_the_theme_and_refuses_a_bad_state(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    dual = make(screen, searchable=True)
    attached.set_mode("dark")
    screen.update()
    assert str(dual._left.panel.cget("background")) == look.colours(dual)["surface"]
    with pytest.raises(ValueError, match="state"):
        dual.configure(state="asleep")
    dual.set_enabled(False)
    assert dual._left.search is not None and dual._left.search.state == "disabled"
    dual.destroy()


# -- the property grid -------------------------------------------------------------------------------------------------


def grid_of(screen: tk.Tk, target: dict[str, Any], *wanted: Field) -> tuple[PropertyGrid, list[Any]]:
    grid = PropertyGrid(screen, fields=wanted, target=target)
    grid.place(x=0, y=0, width=420, height=400)
    seen: list[Any] = []
    grid.on_change = lambda name, value: seen.append((name, value))
    screen.update()
    return grid, seen


def test_each_type_has_its_editor(screen: tk.Tk) -> None:
    grid, _seen = grid_of(
        screen, {"a": "x", "b": 1, "c": True, "d": "one", "e": "red", "f": "Sans 10", "g": datetime.date(2030, 1, 2)},
        Field("a"), Field("b", "int"), Field("c", "bool"), Field("d", "choice", choices=("one", "two")), Field("e", "colour"), Field("f", "font"), Field("g", "date"),
    )
    kinds = [type(row.editor) for row in grid._rows.values()]
    assert kinds == [fields.LabeledEntry, fields.NumberEntry, buttons.Switch, pickers.AutoCombobox, pickers.ColorField, fields.PickerField, pickers.DateField]


def test_the_user_edits_with_the_mouse_and_the_keyboard(screen: tk.Tk) -> None:
    target = {"name": "x", "on": False, "kind": "one"}
    grid, seen = grid_of(screen, target, Field("name"), Field("on", "bool"), Field("kind", "choice", choices=("one", "two")))
    entry = grid._rows["name"].editor.entry
    entry.insert("end", "y")
    key(entry, "Return")
    click(grid._rows["on"].editor, 10, 15)
    combo = grid._rows["kind"].editor
    key(combo.entry, "Down")
    key(combo.entry, "Down")
    key(combo.entry, "Return")
    assert target == {"name": "xy", "on": True, "kind": "two"}
    assert seen == [("name", "xy"), ("on", True), ("kind", "two")]


def test_a_colour_name_is_no_edit_until_the_colour_changes(screen: tk.Tk) -> None:
    target = {"ink": "red"}
    grid, seen = grid_of(screen, target, Field("ink", "colour"))
    editor = grid._rows["ink"].editor
    key(editor.entry, "Return")
    assert target == {"ink": "red"} and seen == []
    refused: list[Any] = []
    grid.on_invalid = lambda *args: refused.append(args)
    editor.entry.delete(0, "end")
    editor.entry.insert(0, "no colour")
    key(editor.entry, "Return")
    assert target == {"ink": "red"} and len(refused) == 1 and editor.text == "#ff0000"
    editor.open_popup()
    screen.update()
    click(editor._area, 0, 0)
    assert target == {"ink": "#ffffff"} and seen == [("ink", "#ffffff")]


def test_a_grid_may_be_disabled_restyled_and_destroyed_with_an_open_panel(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    grid, _seen = grid_of(screen, {"day": datetime.date(2030, 1, 2)}, Field("day", "date", category="Dates"))
    grid._rows["day"].editor.open_popup()
    screen.update()
    attached.set_mode("dark")
    screen.update()
    assert str(grid.body.cget("background")) == str(grid._rows["day"].editor.palette()["surface"])
    grid.set_enabled(False)
    screen.update()
    assert grid._rows["day"].editor.state == "disabled"
    grid.set_enabled(True)
    grid._rows["day"].editor.open_popup()
    grid.destroy()
    screen.update()


def test_a_grid_asks_for_the_height_of_its_rows(screen: tk.Tk) -> None:
    grid = PropertyGrid(screen, target={"a": 1, "b": "x", "c": True, "d": 2.5})
    grid.pack(fill="x")
    screen.update()

    def all_visible() -> bool:
        bottom = grid.winfo_rooty() + grid.winfo_height()
        return all(row.editor.winfo_viewable() and row.editor.winfo_rooty() + row.editor.winfo_height() <= bottom for row in grid._rows.values())

    four = grid.winfo_height()
    assert all_visible() and four > 4 * 34
    grid.load({"a": 1})
    screen.update()
    assert all_visible() and grid.winfo_height() < four
    grid.load({f"n{number}": number for number in range(60)})
    screen.update()
    assert four < grid.winfo_height() < 500 and not all_visible()
    grid.configure(height=120)
    screen.update()
    assert grid.winfo_height() == 120
    grid.pack(fill="both", expand=True)
    screen.update()
    assert grid.winfo_height() == screen.winfo_height()
    fixed = PropertyGrid(screen, target={"a": 1}, height=200, width=300)
    screen.update()
    assert (fixed.winfo_reqwidth(), fixed.winfo_reqheight()) == (300, 200)


def test_the_other_large_controls_ask_for_a_usable_height(screen: tk.Tk) -> None:
    for widget in (DualList(screen, items=["a"]), MarkdownView(screen, text="x"), CodeEditor(screen, value="x")):
        screen.update()
        assert widget.winfo_reqheight() > 100, type(widget).__name__
        widget.destroy()
    combo = pickers.AutoCombobox(screen, items=["a", "b", "c"])
    combo.pack(fill="x")
    screen.update()
    combo.open_list()
    screen.update()
    assert combo._list is not None and combo._list.winfo_height() == 3 * combo._list.row_height
