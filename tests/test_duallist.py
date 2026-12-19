"""DualList behaviour."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from test_controls_buttons import show
from tkraft import duallist
from tkraft import model as models

# -- DualList -----------------------------------------------------------------------------------------------------


def make_dual(root: tk.Tk, **options: Any) -> duallist.DualList:
    return show(root, duallist.DualList(root, items=["a", "b", "c", "d"], **options), 360, 180)


def test_the_buttons_move_the_chosen_items_and_the_selected_list_keeps_the_order_of_the_items(tk_root: tk.Tk) -> None:
    dual = make_dual(tk_root)
    seen: list[Any] = []
    dual.on_change = seen.append
    dual.move(["c"])
    dual.move(["a"])
    assert dual.value == ["a", "c"] and dual.available == ["b", "d"]
    dual.available_box.selection_set(0)
    dual.buttons["add"].invoke()
    assert dual.value == ["a", "b", "c"]
    dual.buttons["add_all"].invoke()
    assert dual.value == ["a", "b", "c", "d"] and dual.available == []
    dual.selected_box.selection_set(1, 2)
    dual.buttons["remove"].invoke()
    assert dual.value == ["a", "d"]
    dual.buttons["remove_all"].invoke()
    assert dual.value == [] and seen[-1] == []


def test_without_keep_order_the_selected_list_keeps_the_order_of_moving(tk_root: tk.Tk) -> None:
    dual = make_dual(tk_root, keep_order=False)
    dual.move(["c"])
    dual.move(["a"])
    assert dual.value == ["c", "a"]


def test_a_double_click_moves_one_item_and_enter_moves_the_chosen(tk_root: tk.Tk) -> None:
    dual = make_dual(tk_root)
    dual.available_box.update()
    x, y, _w, h = dual.available_box.bbox(1)
    for _ in range(2):  # Tk turns two quick clicks into a double click
        dual.available_box.event_generate("<ButtonPress-1>", x=x + 4, y=y + h // 2)
        dual.available_box.event_generate("<ButtonRelease-1>", x=x + 4, y=y + h // 2)
    assert dual.value == ["b"]
    dual.available_box.selection_clear(0, "end")
    dual.available_box.selection_set(0)
    dual.available_box.focus_force()
    dual.available_box.event_generate("<Return>")
    assert dual.value == ["a", "b"]
    dual.selected_box.selection_set(0)
    dual.selected_box.focus_force()
    dual.selected_box.event_generate("<Delete>")
    assert dual.value == ["b"]


def test_a_move_of_something_that_is_not_there_changes_nothing(tk_root: tk.Tk) -> None:
    dual = make_dual(tk_root)
    seen: list[Any] = []
    dual.on_change = seen.append
    dual.move(["zzz"])
    dual.unmove(["a"])
    assert dual.value == [] and seen == []


@pytest.mark.parametrize(
    ("items", "selected", "message"),
    [(["a", "a"], [], "must all be different"), (["a"], ["b"], "not one of the items"), (["a", "b"], ["a", "a"], "twice")],
)
def test_a_dual_list_refuses_items_it_cannot_show(tk_root: tk.Tk, items: list[str], selected: list[str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        duallist.DualList(tk_root, items=items, selected=selected)


def test_a_disabled_dual_list_ignores_buttons_and_keys_but_still_lists_its_items(tk_root: tk.Tk) -> None:
    dual = make_dual(tk_root, state="disabled")
    assert list(dual.available_box.get(0, "end")) == ["a", "b", "c", "d"]
    assert all(str(button.cget("state")) == "disabled" for button in dual.buttons.values())
    dual.available_box.selection_set(0)
    dual.available_box.event_generate("<Return>")
    assert dual.value == []
    dual.value = ["b"]  # the program may still change it
    assert list(dual.selected_box.get(0, "end")) == ["b"]


def test_a_dual_list_follows_a_table_model(tk_root: tk.Tk) -> None:
    table = models.TableModel(columns=["name"], rows=[{"name": "Ann"}, {"name": "Bob"}])
    dual = show(tk_root, duallist.DualList(tk_root), 360, 180)
    dual.model = table
    assert dual.available == ["Ann", "Bob"]
    table.append({"name": "Cy"})
    tk_root.update()
    assert dual.available == ["Ann", "Bob", "Cy"]
    dual.move(["Bob"])
    table.append({"name": "Di"})
    tk_root.update()
    assert dual.value == ["Bob"] and dual.available == ["Ann", "Cy", "Di"]


