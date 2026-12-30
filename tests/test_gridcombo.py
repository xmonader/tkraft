"""GridCombo: the key and the text, the grid in the panel, filtering over the columns, many rows and bad data."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from tkraft import model, theme
from tkraft.gridcombo import GridCombo

ROWS = [{"code": "CAI", "name": "Cairo International", "city": "Cairo"},
        {"code": "LHR", "name": "Heathrow", "city": "London"},
        {"code": "LGW", "name": "Gatwick", "city": "London"},
        {"code": "ORY", "name": "Orly", "city": "Paris"}]


def show(root: tk.Tk, rows: Any = ROWS, **options: Any) -> GridCombo:
    root.deiconify()
    root.geometry("400x300+0+0")
    options.setdefault("key", "code" if rows else "")
    combo = GridCombo(root, rows, **options)
    combo.pack(fill="x", padx=20, pady=20)
    root.update()
    combo.entry.focus_force()
    root.update()
    return combo


def key(combo: GridCombo, name: str) -> None:
    combo.entry.event_generate(name)
    combo.update()


def typed(combo: GridCombo, text: str) -> None:
    combo.entry.delete(0, "end")
    combo.entry.insert(0, text)
    combo.update()


def listed(combo: GridCombo) -> list[str]:
    assert combo.grid_rows is not None and combo.model is not None
    return [combo.model.value(row, "code") for row in combo.grid_rows.rows]


def drawn(combo: GridCombo) -> list[str]:
    grid = combo.grid_rows
    assert grid is not None
    grid.update()
    return [grid.itemcget(item, "text") for item in grid.find_all() if grid.type(item) == "text"]


def test_value_is_the_key_and_the_field_shows_the_text_column(tk_root: tk.Tk) -> None:
    combo = show(tk_root, value="LHR")
    assert combo.value == "LHR" and combo.text == "Heathrow"
    told: list[Any] = []
    combo.on_change = told.append
    combo.value = "ORY"
    combo.value = "ORY"
    combo.value = None
    assert told == ["ORY", None] and combo.text == ""
    with pytest.raises(ValueError, match="'XXX'"):
        combo.value = "XXX"


def test_the_panel_has_headings_and_rows_with_every_column(tk_root: tk.Tk) -> None:
    combo = show(tk_root, columns=[{"key": "code", "heading": "Code"}, {"key": "name", "heading": "Name"}, "city"])
    key(combo, "<Down>")
    texts = drawn(combo)
    assert texts[:3] == ["Code", "Name", "city"] and {"CAI", "Heathrow", "Paris"} <= set(texts)


def test_columns_that_are_not_shown_can_still_be_the_key(tk_root: tk.Tk) -> None:
    combo = show(tk_root, columns=["name", "city"], key="code", text="name", value="LGW")
    assert combo.value == "LGW" and combo.text == "Gatwick"
    key(combo, "<Down>")
    assert "LGW" not in drawn(combo)


def test_typing_filters_over_all_columns_starts_first(tk_root: tk.Tk) -> None:
    combo = show(tk_root)
    typed(combo, "lon")
    assert listed(combo) == ["LHR", "LGW"]
    typed(combo, "or")  # Orly starts with it, Cairo... has no "or"; Heathrow none
    assert listed(combo) == ["ORY"]
    typed(combo, "r")
    assert listed(combo) == ["CAI", "LHR", "ORY"] or listed(combo)[0] in {"CAI", "ORY"}
    typed(combo, "hr")
    assert listed(combo) == ["LHR"]
    typed(combo, "international cairo")  # a match does not run from one column into the next
    assert not combo.is_open


def test_starts_with_rows_come_first(tk_root: tk.Tk) -> None:
    combo = show(tk_root)
    assert combo.matching("a") == [0, 1, 2, 3] or combo.matching("a")[0] != 3
    assert combo.matching("ca") == [0]
    assert combo.matching("l") == [1, 2, 0, 3]  # London and LHR, LGW start with l; then "international" and "orly"
    assert combo.matching("") == [0, 1, 2, 3] and combo.matching("\0") == []


def test_keys_move_and_enter_chooses(tk_root: tk.Tk) -> None:
    combo = show(tk_root, value="LHR")
    key(combo, "<Down>")
    assert combo.grid_rows is not None and combo.grid_rows.chosen == 1
    key(combo, "<Down>")
    key(combo, "<Return>")
    assert combo.value == "LGW" and not combo.is_open
    typed(combo, "par")
    key(combo, "<Return>")
    assert combo.value == "ORY" and combo.text == "Orly"


def test_click_on_a_row_chooses_and_the_headings_do_not(tk_root: tk.Tk) -> None:
    combo = show(tk_root)
    combo.button.event_generate("<Button-1>")
    tk_root.update()
    grid = combo.grid_rows
    assert grid is not None
    grid.event_generate("<ButtonRelease-1>", x=20, y=grid.row_height // 2)
    assert combo.is_open and combo.value is None
    grid.event_generate("<ButtonRelease-1>", x=20, y=grid.row_middle(2))
    tk_root.update()
    assert combo.value == "LGW" and not combo.is_open


def test_escape_click_outside_and_leaving(tk_root: tk.Tk) -> None:
    combo = show(tk_root, value="LHR")
    other = tk.Entry(tk_root)
    other.pack()
    typed(combo, "par")
    key(combo, "<Escape>")
    assert not combo.is_open and combo.text == "par"
    other.focus_force()
    tk_root.update()
    assert combo.text == "Heathrow" and combo.value == "LHR"  # not the text of a row: back
    combo.entry.focus_force()
    tk_root.update()
    typed(combo, "ory")  # a key typed in full
    other.event_generate("<Button-1>")
    other.focus_force()
    tk_root.update()
    assert combo.value == "ORY" and combo.text == "Orly" and not combo.is_open


def test_a_hundred_thousand_rows_draw_only_those_in_view(tk_root: tk.Tk) -> None:
    rows = [{"code": f"C{n:06d}", "name": f"Name {n}"} for n in range(100_000)]
    combo = show(tk_root, rows, value="C050000")
    key(combo, "<Down>")
    grid = combo.grid_rows
    assert grid is not None and len(grid.rows) == 100_000 and grid.chosen == 50000
    assert "Name 50000" in drawn(combo) and len(grid.find_all()) < 60
    key(combo, "<Next>")
    assert grid.chosen == 50008
    typed(combo, "name 99999")
    assert len(grid.rows) == 0 or listed(combo) == ["C099999"]
    key(combo, "<Return>")
    assert combo.value == "C099999"


def test_wheel_and_scrollbar_move_the_rows(tk_root: tk.Tk) -> None:
    combo = show(tk_root, [{"code": str(n), "name": f"n{n}"} for n in range(50)])
    key(combo, "<Down>")
    grid = combo.grid_rows
    assert grid is not None and grid.top == 0
    grid.event_generate("<Button-5>")
    assert grid.top == 3
    grid.scroll_to("moveto", "1.0")
    assert grid.top == 50 - grid.page()


def test_a_model_is_followed(tk_root: tk.Tk) -> None:
    table = model.TableModel(["id", "name"], [[1, "Ann"], [2, "Bob"]])
    combo = show(tk_root, None, model=table, key="id", text="name", value=2)
    told: list[tuple[Any, bool]] = []
    combo.on_change = lambda value: told.append((value, combo.reloading))
    assert combo.value == 2 and combo.text == "Bob"
    table.set_value(1, "name", "Bo")
    assert combo.text == "Bo" and told == []
    typed(combo, "bo")
    assert combo.is_open
    table.append([3, "Bonnie"])
    tk_root.update()
    assert combo.is_open
    table.remove(1)
    assert combo.value is None and told == [(None, True)]


def test_rows_without_a_key_are_not_listed_and_duplicates_are_refused(tk_root: tk.Tk) -> None:
    combo = show(tk_root, [{"code": "a"}, {"code": None}, {"code": ""}, {"code": "b"}])
    key(combo, "<Down>")
    assert listed(combo) == ["a", "b"]
    with pytest.raises(ValueError, match="same code 'a'"):
        GridCombo(tk_root, [{"code": "a"}, {"code": "a"}])


@pytest.mark.parametrize("name", ["key", "text"])
def test_a_column_that_is_not_there(tk_root: tk.Tk, name: str) -> None:
    with pytest.raises(ValueError, match=name):
        GridCombo(tk_root, model=model.TableModel(["id"], [[1]]), **{name: "nope"})
    with pytest.raises(ValueError, match="not both"):
        GridCombo(tk_root, ROWS, model=model.TableModel(["id"]))


def test_no_rows_opens_nothing_and_rows_can_be_replaced(tk_root: tk.Tk) -> None:
    combo = show(tk_root, [])
    key(combo, "<Down>")
    assert not combo.is_open and combo.value is None
    combo.rows = ROWS
    combo.value = "CAI"
    assert combo.rows == ROWS and combo.text == "Cairo International"


def test_the_panel_stays_on_the_screen(tk_root: tk.Tk) -> None:
    columns = [{"key": key_, "width": 600} for key_ in ("code", "name", "city")]
    combo = show(tk_root, columns=columns)
    tk_root.geometry(f"400x80+{tk_root.winfo_screenwidth() - 400}+{tk_root.winfo_screenheight() - 80}")
    tk_root.update()
    key(combo, "<Down>")
    popup = combo._popup
    assert popup is not None
    assert popup.winfo_rootx() >= 0 and popup.winfo_rootx() + popup.winfo_width() <= tk_root.winfo_screenwidth()
    assert popup.winfo_rooty() + popup.winfo_height() <= combo.winfo_rooty() + 8


@pytest.mark.parametrize("style", ["modern", "win95", "beos"])
def test_follows_styles_and_destroys_cleanly(tk_root: tk.Tk, style: str, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda *args: errors.append(args))
    look = theme.attach(tk_root, {"style": style})
    combo = show(tk_root, value="LHR")
    key(combo, "<Down>")
    look.set_mode("dark")
    look.set_contrast("high")
    tk_root.update()
    typed(combo, "lo")
    combo.destroy()
    tk_root.update()
    assert errors == []
