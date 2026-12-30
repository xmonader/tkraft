"""TreeCombo: the value and the text, the panel, typing, the keys, the mouse, models and bad nodes."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from tkraft import model, theme
from tkraft.treecombo import TreeCombo

NODES = [{"id": "eu", "text": "Europe", "open": True}, {"id": "fr", "parent": "eu", "text": "France"},
         {"id": "de", "parent": "eu", "text": "Germany"}, {"id": "as", "text": "Asia"}, {"id": "jp", "parent": "as", "text": "Japan"}]


def show(root: tk.Tk, nodes: Any = NODES, **options: Any) -> TreeCombo:
    root.deiconify()
    root.geometry("400x300+0+0")
    combo = TreeCombo(root, nodes, **options)
    combo.pack(fill="x", padx=20, pady=20)
    root.update()
    combo.entry.focus_force()
    root.update()
    return combo


def key(combo: TreeCombo, name: str) -> None:
    combo.entry.event_generate(name)
    combo.update()


def typed(combo: TreeCombo, text: str) -> None:
    combo.entry.delete(0, "end")
    combo.entry.insert(0, text)
    combo.update()


def click(combo: TreeCombo, iid: str, indicator: bool = False) -> None:
    assert combo.tree is not None
    tree = combo.tree.tree
    tree.update()
    left, top, width, high = tree.bbox(iid)
    x = left + width // 2
    if indicator:
        x = next(x for x in range(left, left + width) if str(tree.identify_element(x, top + high // 2)).endswith("indicator"))
    for sequence in ("<Button-1>", "<ButtonRelease-1>"):
        tree.event_generate(sequence, x=x, y=top + high // 2)
    combo.update()


def shown(combo: TreeCombo) -> list[str]:
    assert combo.tree is not None
    return combo._walk(combo.tree)


def test_value_is_the_id_and_the_field_shows_text_or_path(tk_root: tk.Tk) -> None:
    combo = show(tk_root, value="fr")
    assert combo.value == "fr" and combo.text == "France" and combo.label == "France"
    path = show(tk_root, value="jp", show_path=True, separator=" > ")
    assert path.text == "Asia > Japan" and path.path("de") == "Europe > Germany"
    path.value = None
    assert path.value is None and path.text == ""


def test_change_is_told_once_and_only_for_a_change(tk_root: tk.Tk) -> None:
    combo = show(tk_root)
    told: list[Any] = []
    combo.on_change = told.append
    combo.value = "de"
    combo.value = "de"
    combo.value = ""
    assert told == ["de", None]


def test_ids_keep_their_type(tk_root: tk.Tk) -> None:
    combo = show(tk_root, [{"id": 0, "text": "Zero"}, {"id": 1, "parent": 0, "text": "One"}], value="1")
    assert combo.value == 1 and isinstance(combo.value, int) and combo.text == "One"
    combo.value = 0
    assert combo.value == 0 and combo.text == "Zero"


def test_down_opens_the_tree_and_enter_chooses(tk_root: tk.Tk) -> None:
    combo = show(tk_root)
    key(combo, "<Down>")
    assert combo.is_open and combo.value is None and shown(combo) == ["eu", "fr", "de", "as"]
    key(combo, "<Down>")
    key(combo, "<Down>")
    key(combo, "<Return>")
    assert combo.value == "fr" and not combo.is_open and combo.text == "France"
    assert combo.tree is None


def test_right_and_left_open_and_close_a_node_after_moving(tk_root: tk.Tk) -> None:
    combo = show(tk_root, value="de")
    key(combo, "<Down>")  # opens with the value chosen
    assert combo.tree is not None and combo.tree.selection == ["de"]
    key(combo, "<Down>")
    key(combo, "<Right>")
    assert shown(combo) == ["eu", "fr", "de", "as", "jp"]
    key(combo, "<Right>")
    assert combo.tree.selection == ["jp"]
    key(combo, "<Left>")
    assert combo.tree.selection == ["as"]
    key(combo, "<Left>")
    assert shown(combo) == ["eu", "fr", "de", "as"]


def test_typing_filters_to_matches_and_their_parents(tk_root: tk.Tk) -> None:
    combo = show(tk_root)
    typed(combo, "jap")
    assert combo.is_open and shown(combo) == ["as", "jp"] and combo.tree is not None and combo.tree.selection == ["jp"]
    key(combo, "<Return>")
    assert combo.value == "jp" and combo.text == "Japan"
    typed(combo, "nothing like it")
    assert not combo.is_open
    key(combo, "<Return>")
    assert combo.value == "jp" and combo.text == "Japan"  # strict: the old value comes back


def test_emptying_the_text_chooses_nothing_and_exact_text_is_accepted_on_leaving(tk_root: tk.Tk) -> None:
    combo = show(tk_root, value="fr")
    other = tk.Entry(tk_root)
    other.pack()
    typed(combo, "germany")
    other.focus_force()
    tk_root.update()
    assert combo.value == "de" and combo.text == "Germany" and not combo.is_open
    combo.entry.focus_force()
    tk_root.update()
    typed(combo, "")
    other.focus_force()
    tk_root.update()
    assert combo.value is None and combo.text == ""


def test_leaves_only(tk_root: tk.Tk) -> None:
    combo = show(tk_root, leaves_only=True)
    with pytest.raises(ValueError, match="'eu'"):
        combo.value = "eu"
    key(combo, "<Down>")
    key(combo, "<Down>")
    assert combo.tree is not None and combo.tree.selection == ["eu"]
    key(combo, "<Return>")  # a branch opens and closes instead
    assert combo.value is None and combo.is_open and shown(combo) == ["eu", "as"]
    typed(combo, "p")  # Europe and Japan: the leaf is offered, not the branch that comes first
    assert combo.tree.selection == ["jp"]
    typed(combo, "asia")
    key(combo, "<Return>")
    assert combo.value is None


def test_click_chooses_and_the_arrow_of_a_branch_only_opens(tk_root: tk.Tk) -> None:
    combo = show(tk_root)
    combo.button.event_generate("<Button-1>")
    tk_root.update()
    click(combo, "as", indicator=True)
    assert combo.is_open and combo.value is None and "jp" in shown(combo)
    click(combo, "jp")
    assert combo.value == "jp" and not combo.is_open


def test_escape_closes_then_restores_and_click_outside_closes(tk_root: tk.Tk) -> None:
    combo = show(tk_root, value="fr")
    typed(combo, "ger")
    key(combo, "<Escape>")
    assert not combo.is_open and combo.text == "ger" and combo.value == "fr"
    key(combo, "<Escape>")
    assert combo.text == "France"
    label = tk.Label(tk_root, text="outside")
    label.pack()
    key(combo, "<F4>")
    assert combo.is_open
    label.event_generate("<Button-1>")
    tk_root.update()
    assert not combo.is_open


def test_panel_opens_above_at_the_bottom_of_the_screen(tk_root: tk.Tk) -> None:
    combo = show(tk_root)
    tk_root.geometry(f"400x80+0+{tk_root.winfo_screenheight() - 80}")
    tk_root.update()
    key(combo, "<Down>")
    assert combo._popup is not None
    assert combo._popup.winfo_rooty() + combo._popup.winfo_height() <= combo.winfo_rooty() + 8


def test_disabled_and_readonly_do_not_open(tk_root: tk.Tk) -> None:
    for state in ("disabled", "readonly"):
        combo = show(tk_root, state=state)
        key(combo, "<Down>")
        combo.button.event_generate("<Button-1>")
        assert not combo.is_open
    combo = show(tk_root)
    key(combo, "<Down>")
    combo.configure(state="disabled")
    assert not combo.is_open and combo.state == "disabled"


def test_a_model_keeps_the_value_while_it_is_there(tk_root: tk.Tk) -> None:
    table = model.TableModel(["id", "parent", "name"], [[1, None, "Root"], [2, 1, "Leaf"]])
    combo = show(tk_root, None, model=table, value=2)
    told: list[tuple[Any, bool]] = []
    combo.on_change = lambda value: told.append((value, combo.reloading))
    assert combo.value == 2 and combo.text == "Leaf"
    table.set_value(1, "name", "Twig")
    assert combo.text == "Twig" and told == []
    key(combo, "<Down>")
    table.remove(1)
    assert combo.value is None and combo.text == "" and not combo.is_open and told == [(None, True)]
    table.append([2, 1, "Back"])
    assert combo.value == 2 and combo.text == "Back"  # the id was remembered


def test_hold_value_for_an_id_that_comes_later(tk_root: tk.Tk) -> None:
    combo = show(tk_root, [])
    combo.hold_value("x")
    assert combo.value is None
    combo.nodes = [{"id": "x", "text": "Late"}]
    assert combo.value == "x" and combo.text == "Late"
    with pytest.raises(ValueError, match="'y'"):
        combo.value = "y"


@pytest.mark.parametrize(("nodes", "message"), [
    ([{"text": "no id"}], "no id"),
    ([{"id": "a"}, {"id": "a"}], "two nodes"),
    ([{"id": "a", "parent": "zz"}], "unknown parent"),
    ([{"id": "a", "parent": "b"}, {"id": "b", "parent": "a"}], "cycle"),
])
def test_bad_nodes_are_refused(tk_root: tk.Tk, nodes: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        TreeCombo(tk_root, nodes)


@pytest.mark.parametrize("rows", [0, 51, True, "8"])
def test_bad_max_rows(tk_root: tk.Tk, rows: Any) -> None:
    with pytest.raises(ValueError, match="max_rows"):
        TreeCombo(tk_root, max_rows=rows)


def test_a_model_with_a_loop_still_lists_every_node_and_empty_data_is_quiet(tk_root: tk.Tk) -> None:
    combo = show(tk_root, None, model=model.TableModel(["id", "parent", "name"], [[1, 2, "a"], [2, 1, "b"], [3, 9, "c"]]))
    assert [node["id"] for node in combo.nodes] and sorted(node["id"] for node in combo.nodes) == [1, 2, 3]
    empty = show(tk_root, [])
    key(empty, "<Down>")
    assert not empty.is_open and empty.value is None


def test_deep_tree(tk_root: tk.Tk) -> None:
    nodes = [{"id": n, "parent": n - 1 if n else None, "text": f"level {n}"} for n in range(1500)]
    combo = show(tk_root, nodes, value=1499, show_path=True)
    assert combo.path(1499).count("/") == 1499
    key(combo, "<Down>")
    assert combo.is_open


@pytest.mark.parametrize("style", ["modern", "win95", "beos"])
def test_follows_styles_and_destroys_cleanly(tk_root: tk.Tk, style: str, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda *args: errors.append(args))
    look = theme.attach(tk_root, {"style": style})
    combo = show(tk_root, value="fr")
    key(combo, "<Down>")
    look.set_mode("dark")
    look.set_contrast("high")
    tk_root.update()
    typed(combo, "ge")
    combo.destroy()
    tk_root.update()
    assert errors == []
