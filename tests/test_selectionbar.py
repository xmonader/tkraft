"""SelectionBar: shown only while something is selected, with the program's actions."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from tkraft import press, theme
from tkraft.grid import DataGrid
from tkraft.selectionbar import SelectionBar


def make(root: tk.Tk, **options: Any) -> SelectionBar:
    root.deiconify()
    root.geometry("600x300+0+0")
    bar = SelectionBar(root, **options)
    bar.pack(fill="x")
    root.update()
    return bar


def click(widget: tk.Misc) -> None:
    widget.event_generate("<ButtonPress-1>", x=5, y=5)
    widget.event_generate("<ButtonRelease-1>", x=5, y=5)
    widget.update()


def shown(bar: SelectionBar) -> bool:
    bar.update()
    return bool(bar.clear_button.winfo_ismapped()) and bar.winfo_height() > 20


def make_grid(root: tk.Tk) -> DataGrid:
    grid = DataGrid(root, columns=["name"], rows=[("a",), ("b",), ("c",), ("d",)], selectmode="extended")
    grid.pack(fill="both", expand=True)
    root.update()
    return grid


def test_it_hides_at_zero_and_counts_when_fed(tk_root: tk.Tk) -> None:
    bar = make(tk_root)
    seen: list[int] = []
    bar.on_change = seen.append
    assert not shown(bar) and bar.winfo_height() <= 1
    bar.count = 3
    assert shown(bar) and bar.text == "3 selected"
    bar.count = 0
    assert not shown(bar) and bar.winfo_height() <= 1 and seen == [3, 0]


@pytest.mark.parametrize("bad", [-1, 1.5, "2", True, None])
def test_a_count_that_is_no_count_is_refused(tk_root: tk.Tk, bad: Any) -> None:
    bar = make(tk_root)
    with pytest.raises(ValueError, match="count"):
        bar.count = bad


def test_actions_run_and_can_be_disabled_and_dangerous(tk_root: tk.Tk) -> None:
    ran: list[str] = []
    bar = make(tk_root, actions=[("Export", lambda: ran.append("export"))], count=2)
    delete = bar.add_action("Delete", lambda: ran.append("delete"), danger=True, enabled=False)
    tk_root.update()
    assert bar.actions == ["Export", "Delete"] and delete.kind == "danger"
    click(bar.button("Export"))
    click(delete)
    assert ran == ["export"]
    bar.set_action_enabled("Delete", True)
    delete.focus_force()
    delete.event_generate("<space>")
    assert ran == ["export", "delete"]
    bar.set_action_enabled("Delete", False)
    bar.set_enabled(False)
    assert bar.button("Export").state == "disabled" and bar.clear_button.state == "disabled"
    bar.set_enabled(True)
    assert bar.button("Export").state == "normal" and delete.state == "disabled"
    bar.remove_action("Delete")
    assert bar.actions == ["Export"] and not delete.winfo_exists()


@pytest.mark.parametrize("call", [
    lambda bar: bar.add_action(""), lambda bar: bar.add_action("Export"), lambda bar: bar.add_action("X", "not callable"),
    lambda bar: bar.set_action_enabled("nope", True), lambda bar: bar.remove_action("nope"), lambda bar: bar.attach(object()),
])
def test_bad_arguments(tk_root: tk.Tk, call: Any) -> None:
    bar = make(tk_root, actions=[("Export", None)])
    with pytest.raises(ValueError):
        call(bar)


def test_it_follows_the_selection_of_a_grid_and_clears_it(tk_root: tk.Tk) -> None:
    bar = make(tk_root)
    grid = make_grid(tk_root)
    picked: list[list[int]] = []
    grid.on_select = picked.append
    cleared: list[bool] = []
    bar.on_clear = lambda: cleared.append(True)
    bar.attach(grid)
    grid.select(0)
    grid.select(2, extend=True)
    assert bar.count == 3 and shown(bar) and picked[-1] == [0, 1, 2]  # the program's own handler still runs
    grid.set_filter(lambda record: record["name"] != "b")
    assert bar.count == 2
    click(bar.clear_button)
    assert grid.selection == [] and bar.count == 0 and not shown(bar) and cleared == [True]


def test_new_rows_drop_the_count(tk_root: tk.Tk) -> None:
    bar = make(tk_root)
    grid = make_grid(tk_root)
    bar.attach(grid)
    grid.select(1)
    grid.model.remove(1)
    assert bar.count == 0
    grid.select(1)
    grid.model.remove(0, 3)
    assert bar.count == 0


def test_escape_clears_and_the_keyboard_goes_back_to_the_grid(tk_root: tk.Tk) -> None:
    bar = make(tk_root, actions=[("Export", None)])
    grid = make_grid(tk_root)
    bar.attach(grid)
    grid.select(1)
    tk_root.update()
    bar.button("Export").focus_force()
    tk_root.update()
    bar.button("Export").event_generate("<Escape>")
    tk_root.update()
    assert grid.selection == [] and tk_root.focus_get() is grid.tree


def test_attaching_twice_detaching_and_destroying(tk_root: tk.Tk) -> None:
    bar = make(tk_root)
    grid = make_grid(tk_root)
    other = make_grid(tk_root)
    other.select(0)
    bar.attach(grid)
    grid.select(0)
    bar.attach(other)
    assert bar.count == 1
    grid.clear_selection()
    assert bar.count == 1
    bar.detach()
    assert bar.count == 0
    bar.attach(grid)
    grid.select(0)
    grid.destroy()
    tk_root.update()
    assert bar.count == 0 and not shown(bar)
    bar.attach(other)
    bar.destroy()
    other.select(1)  # nothing is left listening
    assert other.selection == [1]


@pytest.mark.parametrize("style", theme.STYLES)
def test_a_style_change_while_shown_or_hidden(tk_root: tk.Tk, style: str) -> None:
    kit = theme.attach(tk_root, {"mode": "light"})
    bar = make(tk_root, actions=[{"text": "Delete", "danger": True}])
    kit.set_style(style)
    tk_root.update()
    assert not shown(bar)
    bar.count = 1
    kit.set_mode("dark")
    assert shown(bar)
    assert isinstance(bar.button("Delete"), press.Button)


def test_a_new_model_that_drops_the_selection_says_so_once(tk_root: tk.Tk) -> None:
    bar = make(tk_root)
    grid = make_grid(tk_root)
    bar.attach(grid)
    grid.value = [1, 2]
    told: list[tuple[list[int], int]] = []
    grid.on_select = lambda rows: told.append((rows, grid.view.count()))
    grid.model = [{"name": "z"}]
    assert told == [([], 1)] and bar.count == 0
    grid.model = None  # nothing was selected: nothing to say
    assert len(told) == 1


@pytest.mark.parametrize("text", ["{count[0]}", "{count.real.x}", "{0}", "{other}", "{count", None])
def test_a_text_that_cannot_be_filled_in_is_a_value_error(tk_root: tk.Tk, text: Any) -> None:
    with pytest.raises(ValueError, match="text"):
        SelectionBar(tk_root, text=text)


def ratio(widget: tk.Misc, first: str, second: str) -> float:
    def light(colour: str) -> float:
        parts = [value / 65535 for value in widget.winfo_rgb(colour)]
        parts = [part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    low, high = sorted((light(first), light(second)))
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_high_contrast_outlines_the_bar(tk_root: tk.Tk, mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    kit = theme.attach(tk_root, {"mode": mode})
    bar = make(tk_root, count=2)
    painted: list[tuple[str, str]] = []
    real = bar._backing.paint
    monkeypatch.setattr(bar._backing, "paint", lambda fill, border, width=1: (painted.append((fill, border)), real(fill, border, width)))
    bar.restyle()
    assert painted[-1][1] == ""  # normal contrast has no outline
    kit.set_contrast("high")
    tk_root.update()
    fill, border = painted[-1]
    page = str(bar.cget("background"))
    assert border and ratio(bar, border, page) >= 3 and ratio(bar, border, fill) >= 3
