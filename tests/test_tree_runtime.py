"""DataTree, CheckedTree, CheckedList and MultiCombobox: check boxes, tri-state parents, editing, models."""

from __future__ import annotations

import datetime
import tkinter as tk

import pytest

from tkraft.model import Column, TableModel
from tkraft.tree import CheckedList, CheckedTree, DataTree, MultiCombobox


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("600x500+0+0")
    tk_root.update()
    return tk_root


def key(widget: tk.Misc, keysym: str, state: int = 0) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    widget.update()


NODES = [
    {"id": "fruit", "parent": "", "text": "Fruit", "open": True},
    {"id": "apple", "parent": "fruit", "text": "Apple", "values": ["1.5", "yes"]},
    {"id": "pear", "parent": "fruit", "text": "Pear", "values": ["2", "no"]},
    {"id": "veg", "parent": "", "text": "Vegetables", "open": True},
    {"id": "kale", "parent": "veg", "text": "Kale", "values": ["3", "no"], "checked": True},
]
COLUMNS = [
    {"key": "price", "heading": "Price", "type": "float"},
    {"key": "stock", "heading": "In stock", "type": "bool"},
]


def tree(screen: tk.Tk, **options) -> DataTree:
    widget = DataTree(screen, columns=COLUMNS, nodes=NODES, heading="Item", checkboxes=True, **options)
    widget.pack(fill="both", expand=True)
    screen.update()
    return widget


_CLOCK = iter(range(1_000, 10**9, 5_000))  # event times far enough apart that two clicks are never a double click


def click_box(widget, iid: str) -> None:
    box = widget.tree.bbox(iid)
    for x in range(box[0], box[0] + 120):
        if "image" in str(widget.tree.identify_element(x, box[1] + box[3] // 2)):
            widget.tree.event_generate("<Button-1>", x=x, y=box[1] + box[3] // 2, time=next(_CLOCK))
            return
    raise AssertionError("no check box in the row")


# -- nodes ---------------------------------------------------------------------------------------------------------


def test_nodes_are_read_with_typed_values_and_shown(screen: tk.Tk) -> None:
    widget = tree(screen)
    assert widget.child_ids() == ["fruit", "veg"] and widget.child_ids("fruit") == ["apple", "pear"]
    assert widget.get("apple") == {"text": "Apple", "values": {"price": 1.5, "stock": True}, "checked": False, "parent": "fruit"}
    assert list(widget.tree.item("apple", "values")) == ["1.5", "\u2611"]
    assert str(widget.tree.heading("#0", "text")) == "Item"
    widget.add("veg", "Leek", {"price": 1.0, "stock": True}, iid="leek")
    assert widget.child_ids("veg") == ["kale", "leek"]
    widget.set_value("leek", "price", 9.0)
    widget.set_text("leek", "Big leek")
    assert widget.get("leek")["values"]["price"] == 9.0 and widget.tree.item("leek", "text") == "Big leek"
    widget.delete("fruit")
    assert widget.child_ids() == ["veg"] and "apple" not in widget._data
    with pytest.raises(KeyError):
        widget.get("apple")
    with pytest.raises(ValueError, match="already a node"):
        widget.add("", "x", iid="veg")
    with pytest.raises(KeyError, match="no node"):
        widget.add("ghost", "x")


def test_bad_node_lists_are_refused(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="unknown parent 'nope'"):
        DataTree(screen, nodes=[{"id": "a", "parent": "nope", "text": "A"}])
    with pytest.raises(ValueError, match="cycle"):
        DataTree(screen, nodes=[{"id": "a", "parent": "b", "text": "A"}, {"id": "b", "parent": "a", "text": "B"}])
    with pytest.raises(ValueError, match="selectmode"):
        DataTree(screen, selectmode="many")
    with pytest.raises(TypeError, match="does not take"):
        DataTree(screen, colour="red")


# -- check boxes ---------------------------------------------------------------------------------------------------


def test_a_parent_is_mixed_until_all_children_are_on_and_checking_it_checks_them_all(screen: tk.Tk) -> None:
    widget = tree(screen)
    assert [widget.state(i) for i in ("fruit", "apple", "veg", "kale")] == ["off", "off", "on", "on"]
    seen: list[object] = []
    widget.on_change = seen.append
    widget.set_checked("apple")
    assert widget.state("fruit") == "mixed" and widget.value == ["apple", "veg", "kale"]
    widget.set_checked("pear")
    assert widget.state("fruit") == "on" and widget.value == ["fruit", "apple", "pear", "veg", "kale"]
    widget.set_checked("fruit", False)
    assert [widget.state(i) for i in ("fruit", "apple", "pear")] == ["off"] * 3
    widget.set_checked("veg", False)
    assert widget.value == [] and len(seen) == 4
    widget.set_checked("veg", False)  # no change, no event
    assert len(seen) == 4
    assert widget.checked_leaves == []
    widget.set_checked("fruit")
    assert widget.checked_leaves == ["apple", "pear"]


def test_the_box_pictures_follow_the_state(screen: tk.Tk) -> None:
    widget = tree(screen)
    images = widget._images
    assert str(widget.tree.item("fruit", "image")[0]) == str(images["off"])
    widget.set_checked("apple")
    assert str(widget.tree.item("fruit", "image")[0]) == str(images["mixed"])
    assert str(widget.tree.item("apple", "image")[0]) == str(images["on"])
    widget.set_checked("apple", False)
    assert str(widget.tree.item("fruit", "image")[0]) == str(images["off"])


def test_a_click_on_the_box_toggles_and_a_click_on_the_text_only_selects(screen: tk.Tk) -> None:
    widget = tree(screen)
    click_box(widget, "apple")
    assert widget.state("apple") == "on" and widget.state("fruit") == "mixed"
    box = widget.tree.bbox("pear")
    widget.tree.event_generate("<Button-1>", x=box[0] + box[2] - 10, y=box[1] + 3)
    assert widget.state("pear") == "off" and widget.selection == ["pear"]
    key(widget.tree, "space")
    assert widget.state("pear") == "on" and widget.state("fruit") == "on"


def test_without_tristate_a_parent_is_its_own_box(screen: tk.Tk) -> None:
    widget = tree(screen, tristate=False)
    widget.set_checked("fruit")
    assert widget.state("fruit") == "on" and widget.state("apple") == "off"
    widget.set_checked("apple")
    assert widget.state("fruit") == "on"
    assert widget.value == ["fruit", "apple", "kale"]  # veg is not on: nothing checks it from its child


def test_the_value_can_be_set_and_is_checked_against_the_nodes(screen: tk.Tk) -> None:
    widget = tree(screen)
    widget.value = ["fruit"]
    assert widget.value == ["fruit", "apple", "pear"] and widget.state("kale") == "off"
    widget.value = None
    assert widget.value == []
    with pytest.raises(ValueError, match="Not nodes of this tree"):
        widget.value = ["nope"]


def test_a_disabled_tree_ignores_clicks(screen: tk.Tk) -> None:
    widget = tree(screen)
    widget.set_enabled(False)
    click_box(widget, "apple")
    assert widget.state("apple") == "off"
    widget.set_enabled(True)
    click_box(widget, "apple")
    assert widget.state("apple") == "on"


def test_a_checked_tree_starts_with_its_boxes_on(screen: tk.Tk) -> None:
    widget = CheckedTree(screen, nodes=[{"id": "a", "text": "A"}, {"id": "b", "parent": "a", "text": "B"}])
    widget.pack()
    assert widget.checkboxes and widget.state("a") == "off"
    widget.set_checked("b")
    assert widget.value == ["a", "b"]
    plain = DataTree(screen, nodes=[{"id": "a", "text": "A"}])
    assert plain.value == [] and plain.state("a") == "off"


# -- editing -------------------------------------------------------------------------------------------------------


def test_f2_edits_the_node_text_and_enter_stores_it(screen: tk.Tk) -> None:
    widget = tree(screen, editable=True)
    seen: list[tuple] = []
    widget.on_edit = lambda *args: seen.append(args)
    widget.select("apple")
    key(widget.tree, "F2")
    editor = widget.editor
    assert editor is not None and editor.widget.get() == "Apple"
    editor.widget.delete(0, tk.END)
    editor.widget.insert(0, "Gala")
    key(editor.widget, "Return")
    assert widget.editor is None and widget.get("apple")["text"] == "Gala" and seen == [("apple", "#text", "Gala")]


def test_a_value_column_is_typed_checked_and_kept_open_while_wrong(screen: tk.Tk) -> None:
    widget = DataTree(
        screen, columns=[{"key": "price", "heading": "Price", "type": "float", "minimum": "0", "maximum": "100", "required": True}],
        nodes=[{"id": "a", "text": "A", "values": ["5"]}], editable=True,
    )
    widget.pack(fill="both", expand=True)
    screen.update()
    assert widget.edit("a", "price")
    editor = widget.editor
    editor.widget.delete(0, tk.END)
    editor.widget.insert(0, "abc")
    key(editor.widget, "Return")
    assert widget.editor is not None and editor.error == "Enter a number." and widget.get("a")["values"]["price"] == 5.0
    editor.widget.delete(0, tk.END)
    editor.widget.insert(0, "500")
    key(editor.widget, "Return")
    assert editor.error == "Enter a value from 0 to 100." and widget.editor is not None
    editor.widget.delete(0, tk.END)
    editor.widget.insert(0, "42.5")
    key(editor.widget, "Return")
    assert widget.editor is None and widget.get("a")["values"]["price"] == 42.5
    assert widget.tree.set("a", "price") == "42.5"


def test_escape_cancels_and_on_validate_can_refuse(screen: tk.Tk) -> None:
    widget = tree(screen, editable=True)
    widget.edit("apple", "#text")
    widget.editor.widget.insert(tk.END, "!!")
    key(widget.editor.widget, "Escape")
    assert widget.editor is None and widget.get("apple")["text"] == "Apple"
    widget.on_validate = lambda iid, name, value: "No exclamation marks." if "!" in str(value) else ""
    widget.edit("apple", "#text")
    editor = widget.editor
    editor.widget.insert(tk.END, "!")
    key(editor.widget, "Return")
    assert editor.error == "No exclamation marks." and widget.get("apple")["text"] == "Apple"
    key(editor.widget, "Escape")
    assert widget.editor is None


def test_a_check_column_toggles_without_an_editor_and_tab_moves_on(screen: tk.Tk) -> None:
    widget = tree(screen, editable=True)
    assert widget.edit("apple", "stock") and widget.editor is None
    assert widget.get("apple")["values"]["stock"] is False
    widget.edit("apple", "#text")
    key(widget.editor.widget, "Tab")
    screen.update()
    assert widget.editor is not None and widget.editor.column.key == "price"
    widget.editor.widget.delete(0, tk.END)
    widget.editor.widget.insert(0, "9")
    key(widget.editor.widget, "Tab")
    screen.update()
    # the stock column is a check box: it has no editor, so Tab goes on to the next row's text
    assert widget.get("apple")["values"]["price"] == 9.0
    widget.tree.event_generate("<Escape>")


def test_a_read_only_tree_and_a_locked_column_do_not_edit(screen: tk.Tk) -> None:
    widget = tree(screen)
    assert widget.edit("apple", "price") is False
    locked = DataTree(screen, columns=[{"key": "n", "editable": False}], nodes=[{"id": "a", "text": "A", "values": ["x"]}], editable=True)
    locked.pack()
    screen.update()
    assert locked.edit("a", "n") is False
    assert locked.edit("a", "zzz") is False


def test_a_drop_down_column_offers_its_choices_and_a_date_column_a_date_field(screen: tk.Tk) -> None:
    widget = DataTree(
        screen,
        columns=[
            {"key": "size", "heading": "Size", "choices": "S, M, L"},
            {"key": "due", "heading": "Due", "type": "date"},
        ],
        nodes=[{"id": "a", "text": "A", "values": ["M", "2024-02-10"]}], editable=True,
    )
    widget.pack(fill="both", expand=True)
    screen.update()
    widget.edit("a", "size")
    combo = widget.editor.widget
    assert list(combo.cget("values")) == ["S", "M", "L"] and combo.get() == "M"
    combo.set("L")
    combo.event_generate("<<ComboboxSelected>>")
    assert widget.editor is None and widget.get("a")["values"]["size"] == "L"
    widget.edit("a", "due")
    field = widget.editor.widget
    assert field.value == datetime.date(2024, 2, 10)
    field.entry.delete(0, tk.END)
    field.entry.insert(0, "2024-03-01")
    key(field.entry, "Return")
    assert widget.get("a")["values"]["due"] == datetime.date(2024, 3, 1)


def test_clicking_elsewhere_closes_the_editor_and_keeps_a_good_value(screen: tk.Tk) -> None:
    widget = tree(screen, editable=True)
    widget.edit("apple", "#text")
    widget.editor.widget.insert(tk.END, "s")
    box = widget.tree.bbox("pear")
    widget.tree.event_generate("<Button-1>", x=box[0] + 5, y=box[1] + 3)
    assert widget.editor is None and widget.get("apple")["text"] == "Apples"


# -- a model with parents --------------------------------------------------------------------------------------------


def test_a_model_with_an_id_and_a_parent_column_makes_the_tree(screen: tk.Tk) -> None:
    model = TableModel(
        [Column("id"), Column("parent"), Column("name"), Column("size", type="int")],
        [
            {"id": "b", "parent": "a", "name": "B", "size": 2},
            {"id": "a", "parent": "", "name": "A", "size": 1},
            {"id": "c", "parent": "gone", "name": "C", "size": 3},
        ],
    )
    widget = DataTree(screen, model=model, editable=True, text_key="name")
    widget.pack(fill="both", expand=True)
    screen.update()
    assert widget.child_ids() == ["a", "c"] and widget.child_ids("a") == ["b"]  # the child came first in the rows
    assert [c.key for c in widget.columns] == ["size"] and widget.get("b")["values"]["size"] == 2
    model.set_value(0, "size", 20)  # a plain update touches only that row
    assert widget.get("b")["values"]["size"] == 20 and widget.tree.set("b", "size") == "20"
    model.set_value(0, "name", "Bee")
    assert widget.tree.item("b", "text") == "Bee"
    model.append({"id": "d", "parent": "b", "name": "D", "size": 4})
    assert widget.child_ids("b") == ["d"]
    widget.edit("d", "size")
    widget.editor.widget.delete(0, tk.END)
    widget.editor.widget.insert(0, "44")
    key(widget.editor.widget, "Return")
    assert model.value(3, "size") == 44 and widget.get("d")["values"]["size"] == 44  # an edit goes back into the model
    assert widget.edit("d", "#text") is False  # the text comes from the model, not from the tree
    model.remove(0)
    assert "b" not in widget._data and widget.child_ids("a") == []


def test_a_model_with_a_loop_of_parents_does_not_hang(screen: tk.Tk) -> None:
    model = TableModel([Column("id"), Column("parent"), Column("name")], [{"id": "a", "parent": "b", "name": "A"}, {"id": "b", "parent": "a", "name": "B"}])
    widget = DataTree(screen, model=model, text_key="name")
    assert sorted(widget._data) == ["a", "b"]
    with pytest.raises(ValueError, match="same id twice"):
        DataTree(screen, model=TableModel([Column("id"), Column("name")], [{"id": "x", "name": "1"}, {"id": "x", "name": "2"}]), text_key="name")


# -- the checked list --------------------------------------------------------------------------------------------------


def test_a_checked_list_holds_the_checked_items(screen: tk.Tk) -> None:
    box = CheckedList(screen, items=["red", "green", "blue"], value=["blue"])
    box.pack(fill="both", expand=True)
    screen.update()
    seen: list[list[str]] = []
    box.on_change = seen.append
    assert box.value == ["blue"] and box.checked_indexes == [2]
    box.set_checked(0)
    assert box.value == ["red", "blue"] and seen == [["red", "blue"]]
    box.value = ["green"]
    assert box.value == ["green"] and seen[-1] == ["green"]
    box.check_all()
    assert box.value == ["red", "green", "blue"]
    box.check_all(False)
    assert box.value == []
    with pytest.raises(ValueError, match="Not items of this list"):
        box.value = ["pink"]
    with pytest.raises(ValueError, match="all be different"):
        box.items = ["a", "a"]
    with pytest.raises(IndexError):
        box.set_checked(7)


def test_clicks_and_keys_toggle_items(screen: tk.Tk) -> None:
    box = CheckedList(screen, items=["red", "green", "blue"])
    box.pack(fill="both", expand=True)
    screen.update()
    first = box.tree.bbox(box._iids[1])
    for x in range(first[0], first[0] + 100):
        if "image" in str(box.tree.identify_element(x, first[1] + first[3] // 2)):
            box.tree.event_generate("<Button-1>", x=x, y=first[1] + first[3] // 2)
            break
    assert box.value == ["green"] and box.selection == [1]
    key(box.tree, "space")
    assert box.value == []
    key(box.tree, "Down")
    key(box.tree, "space")
    assert box.value == ["blue"]
    box.set_enabled(False)
    key(box.tree, "space")
    assert box.value == ["blue"]


def test_changing_the_items_keeps_the_checked_ones_that_remain(screen: tk.Tk) -> None:
    box = CheckedList(screen, items=["a", "b", "c"], value=["a", "c"])
    seen: list[list[str]] = []
    box.on_change = seen.append
    box.items = ["c", "d", "a"]
    assert box.value == ["c", "a"] and seen == []
    box.items = ["d"]
    assert box.value == [] and seen == [[]]


def test_a_checked_list_follows_a_model_and_keeps_its_checks(screen: tk.Tk) -> None:
    model = TableModel(rows=[{"name": "ann"}, {"name": "bo"}, {"name": "cy"}])
    box = CheckedList(screen, model=model, column="name")
    box.pack(fill="both", expand=True)
    box.value = ["bo"]
    model.insert(0, {"name": "zed"})
    assert box.items == ["zed", "ann", "bo", "cy"] and box.value == ["bo"] and box.checked_indexes == [2]
    model.set_value(2, "name", "bob")  # a renamed checked line stays checked
    assert box.items[2] == "bob" and box.checked_indexes == [2]
    seen: list[list[str]] = []
    box.on_change = seen.append
    model.remove(2)
    assert box.value == [] and seen == [[]]
    model.reset([{"name": "ann"}])
    assert box.items == ["ann"]
    box.destroy()
    assert model._subscribers == []


# -- the multi-select combobox -------------------------------------------------------------------------------------------


def test_the_box_shows_the_checked_items_and_the_drop_down_checks_them(screen: tk.Tk) -> None:
    box = MultiCombobox(screen, items=["red", "green", "blue"], value=["blue", "red"], placeholder="Pick colours")
    box.pack(pady=10, fill="x")
    screen.update()
    assert box.value == ["red", "blue"] and box.text == "red, blue"
    seen: list[list[str]] = []
    box.on_change = seen.append
    box.button.event_generate("<Button-1>")
    screen.update()
    assert box.is_open and box.checks.value == ["red", "blue"]
    box.checks.set_checked(1)
    assert box.value == ["red", "green", "blue"] and seen == [["red", "green", "blue"]] and box.text == "red, green, blue"
    key(box.checks.tree, "Escape")
    assert not box.is_open
    box.value = []
    assert box.text == "Pick colours" and seen[-1] == []
    with pytest.raises(ValueError, match="Not items of this box"):
        box.value = ["pink"]


def test_a_long_summary_becomes_a_count(screen: tk.Tk) -> None:
    box = MultiCombobox(screen, items=[f"a long item name {n}" for n in range(8)])
    box.pack()
    screen.update()
    box.value = list(box.items)
    screen.update()
    assert box.text == "8 selected"
    box.value = box.items[:1]
    assert box.text == "a long item name 0"


def test_the_keyboard_opens_the_list_and_space_checks(screen: tk.Tk) -> None:
    box = MultiCombobox(screen, items=["red", "green"])
    box.pack(pady=10)
    screen.update()
    key(box.entry, "Down")
    assert box.is_open
    key(box.checks.tree, "space")
    assert box.value == ["red"]
    key(box.checks.tree, "Return")
    assert not box.is_open and box.text == "red"


def test_items_come_from_a_model_and_a_removed_item_leaves_the_value(screen: tk.Tk) -> None:
    model = TableModel(rows=[{"n": "a"}, {"n": "b"}])
    box = MultiCombobox(screen, model=model, column="n", value=["b"])
    assert box.items == ["a", "b"] and box.value == ["b"]
    seen: list[list[str]] = []
    box.on_change = seen.append
    model.remove(1)
    assert box.value == [] and seen == [[]]
    box.set_enabled(False)
    box._toggle()
    assert not box.is_open


# -- the drawn parts -------------------------------------------------------------------------------------------------


def test_a_row_shows_where_the_pointer_is(screen: tk.Tk) -> None:
    widget = tree(screen)
    x, y, _w, height = widget.tree.bbox("pear")
    widget.tree.event_generate("<Motion>", x=x + 5, y=y + height // 2)
    assert widget.tree.tag_has("hover") == ("pear",)
    widget.delete("pear")
    screen.update()
    assert "pear" not in widget.tree.tag_has("hover")


def test_a_click_on_the_arrow_opens_and_closes_a_node(screen: tk.Tk) -> None:
    widget = tree(screen)
    x, y, _w, height = widget.tree.bbox("fruit")
    spot = next(at for at in range(x, x + 60) if str(widget.tree.identify_element(at, y + height // 2)).endswith("indicator"))
    widget.tree.event_generate("<Button-1>", x=spot + 5, y=y + height // 2, time=next(_CLOCK))
    screen.update()
    assert not widget.tree.item("fruit", "open") and not widget.tree.bbox("apple")


def test_the_box_drawn_in_a_cell_edits_the_node_of_its_row(screen: tk.Tk) -> None:
    widget = tree(screen, editable=True)
    screen.update()
    _x, y, _w, _h = widget.tree.bbox("pear", "stock")
    label = next(label for label in widget._checks._labels if label.winfo_y() == y)
    label.event_generate("<Button-1>", x=4, y=4, time=next(_CLOCK))
    screen.update()
    assert widget.get("pear")["values"]["stock"] is True and widget.get("apple")["values"]["stock"] is True
    assert widget.selection == ["pear"]


def test_a_long_text_ends_in_an_ellipsis_and_keeps_its_value(screen: tk.Tk) -> None:
    text = "a text that is far too long for the column of a tree " * 3
    box = CheckedList(screen, items=[text, "short"])
    box.place(x=0, y=0, width=200, height=120)
    screen.update()
    screen.update()
    assert box.tree.item(box._iids[0], "text").endswith("\u2026") and box.tree.item(box._iids[1], "text") == "short"
    box.set_checked(0)
    assert box.value == [text]
    box.place(width=1700)
    screen.update()
    screen.update()
    assert box.tree.item(box._iids[0], "text") == text


def test_a_click_anywhere_in_a_row_of_the_drop_down_checks_it(screen: tk.Tk) -> None:
    box = MultiCombobox(screen, items=["red", "green"])
    box.pack(pady=10)
    screen.update()
    box._open()
    screen.update()
    rows = box.checks
    x, y, width, height = rows.tree.bbox(rows._iids[1])
    rows.tree.event_generate("<Button-1>", x=x + width - 8, y=y + height // 2, time=next(_CLOCK))
    assert box.value == ["green"] and box.is_open


def test_an_empty_list_says_so(screen: tk.Tk) -> None:
    box = CheckedList(screen)
    box.pack()
    screen.update()
    assert box._empty_label.winfo_ismapped()
    box.items = ["a"]
    screen.update()
    assert not box._empty_label.winfo_ismapped()
