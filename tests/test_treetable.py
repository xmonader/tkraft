"""TreeTable: a tree with columns and editable cells, driven with real events under a display."""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Iterator
from tkinter import ttk
from typing import Any

import pytest

from tkraft import look, paint, theme, treetable

STYLES = ("win95", "beos")

COLUMNS = [
    {"key": "name", "heading": "Name", "width": 220, "editable": True},
    {"key": "size", "heading": "Size", "kind": "number", "width": 90, "editable": True},
    {"key": "done", "heading": "Done", "kind": "check", "width": 60, "editable": True},
    {"key": "level", "heading": "Level", "kind": "choice", "choices": ["low", "mid", "high"], "width": 100, "editable": True},
    {"key": "note", "heading": "Note", "width": 100},
]
NODES = [
    {"id": "src", "values": {"name": "src", "size": 3, "done": False, "level": "low"}, "children": [
        {"id": "b", "values": {"name": "beta.py", "size": 20, "done": True, "level": "high", "note": "n"}},
        {"id": "a", "values": {"name": "Alpha.py", "size": 100, "level": "mid"}},
    ]},
    {"id": "doc", "values": {"name": "doc", "size": 1}, "icon": "folder", "children": [
        {"id": "r", "values": {"name": "readme", "size": 2}},
    ]},
    {"id": "z", "values": {"name": "zed", "size": None}},
]


@pytest.fixture
def root(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[assignment]
    tk_root.createcommand("bgerror", lambda message: errors.append(RuntimeError(message)))  # errors of after() jobs
    tk_root.deiconify()
    tk_root.geometry("700x420")
    yield tk_root
    tk_root.deletecommand("bgerror")
    assert errors == [], "a callback raised"


def make(root: tk.Tk, **options: Any) -> treetable.TreeTable:
    options.setdefault("columns", COLUMNS)
    options.setdefault("nodes", NODES)
    tree = treetable.TreeTable(root, **options)
    tree.pack(fill="both", expand=True, padx=10, pady=10)
    settle(root)
    return tree


def settle(root: tk.Tk, ms: int = 40) -> None:
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        root.update()
        time.sleep(0.002)


def centre(box: tuple[int, int, int, int] | None) -> tuple[int, int]:
    assert box is not None
    return box[0] + box[2] // 2, box[1] + box[3] // 2


def click(tree: treetable.TreeTable, at: tuple[int, int], state: int = 0) -> None:
    x, y = at
    tree.view.event_generate("<Motion>", x=x, y=y)
    tree.view.event_generate("<ButtonPress-1>", x=x, y=y, state=state)
    tree.view.event_generate("<ButtonRelease-1>", x=x, y=y, state=state)
    settle(tree.view._root())


def double(tree: treetable.TreeTable, at: tuple[int, int]) -> None:
    click(tree, at)
    click(tree, at)  # Tk sees a second press at once and in the same place as a double click


def key(tree: treetable.TreeTable, sequence: str) -> None:
    tree.view.focus_force()
    tree.view.update()
    tree.view.event_generate(sequence)
    settle(tree.view._root())


def texts(tree: treetable.TreeTable) -> list[str]:
    view = tree.view
    view.redraw()
    return [view.itemcget(item, "text") for item in view.find_all() if view.type(item) == "text"]


def type_in(tree: treetable.TreeTable, text: str, then: str = "<Return>") -> None:
    editor = tree.editor
    assert editor is not None
    if isinstance(editor, ttk.Combobox):
        editor.set(text)
    else:
        editor.delete(0, "end")
        editor.insert(0, text)
    editor.focus_force()
    editor.update()
    editor.event_generate(then)
    settle(tree.view._root())


def message(tree: treetable.TreeTable) -> str:
    return tree.message


# -- what shows at first ----------------------------------------------------------------------------


def test_only_the_top_rows_show_at_first_with_headings(root: tk.Tk) -> None:
    tree = make(root)
    assert tree.visible_ids() == ["src", "doc", "z"]
    drawn = texts(tree)
    assert {"Name", "Size", "src", "doc", "zed", "3"} <= set(drawn)
    assert "beta.py" not in drawn
    assert tree.selection == [] and tree.value == [] and tree.cursor == ""


def test_an_empty_tree_says_so(root: tk.Tk) -> None:
    tree = make(root, nodes=())
    assert "No items" in texts(tree)
    key(tree, "<Down>")
    assert tree.cursor == ""


def test_an_open_node_of_the_list_shows_its_children_indented(root: tk.Tk) -> None:
    tree = make(root, nodes=[{**NODES[0], "open": True}])
    assert tree.visible_ids() == ["src", "b", "a"]
    view = tree.view
    view.redraw()
    places = {view.itemcget(i, "text"): view.coords(i)[0] for i in view.find_all() if view.type(i) == "text"}
    assert places["beta.py"] > places["src"]


# -- mouse ------------------------------------------------------------------------------------------


def test_the_mark_opens_and_closes_and_tells(root: tk.Tk) -> None:
    tree = make(root)
    told: list[tuple[str, str]] = []
    tree.on_open = lambda iid: told.append(("open", iid))
    tree.on_close = lambda iid: told.append(("close", iid))
    events: list[str] = []
    tree.bind("<<TreeOpen>>", lambda _e: events.append(f"open {tree.toggled}"))
    tree.bind("<<TreeClose>>", lambda _e: events.append(f"close {tree.toggled}"))
    click(tree, centre(tree.mark_box("src")))
    assert tree.is_open("src") and tree.visible_ids() == ["src", "b", "a", "doc", "z"]
    assert tree.selection == [], "the mark does not choose the row"
    click(tree, centre(tree.mark_box("src")))
    assert not tree.is_open("src")
    assert told == [("open", "src"), ("close", "src")] and events == ["open src", "close src"]
    assert tree.mark_box("z") is None


def test_a_click_chooses_a_row_and_tells(root: tk.Tk) -> None:
    tree = make(root)
    changes: list[list[str]] = []
    tree.on_select = changes.append
    events: list[list[str]] = []
    tree.bind("<<TreeSelect>>", lambda _e: events.append(tree.selection))
    watched: list[int] = []
    tree.watch(lambda: watched.append(1))
    click(tree, centre(tree.cell_box("doc", "note")))
    assert tree.selection == ["doc"] == tree.value and tree.cursor == "doc"
    click(tree, centre(tree.cell_box("doc", "note")))
    assert changes == [["doc"]] and events == [["doc"]] and watched == [1]


def test_extended_choice_with_control_and_shift(root: tk.Tk) -> None:
    tree = make(root, selectmode="extended")
    tree.expand("src")
    settle(root)
    click(tree, centre(tree.cell_box("src", "note")))
    click(tree, centre(tree.cell_box("doc", "note")), state=0x1)
    assert tree.selection == ["src", "b", "a", "doc"]
    click(tree, centre(tree.cell_box("b", "note")), state=0x4)
    assert tree.selection == ["src", "a", "doc"]
    click(tree, centre(tree.cell_box("z", "note")))
    assert tree.selection == ["z"]


def test_browse_and_none_modes(root: tk.Tk) -> None:
    tree = make(root)
    click(tree, centre(tree.cell_box("src", "note")))
    click(tree, centre(tree.cell_box("z", "note")), state=0x4)
    assert tree.selection == ["z"]
    tree.destroy()
    tree = make(root, selectmode="none")
    click(tree, centre(tree.cell_box("src", "note")))
    assert tree.selection == [] and tree.cursor == "src"


def test_a_heading_sorts_children_inside_their_parent(root: tk.Tk) -> None:
    tree = make(root)
    tree.expand("src")
    settle(root)
    click(tree, centre(tree.heading_box("name")))
    assert tree.sort_state == ("name", False)
    assert tree.visible_ids() == ["doc", "src", "a", "b", "z"], "without regard to case"
    click(tree, centre(tree.heading_box("name")))
    assert tree.sort_state == ("name", True) and tree.visible_ids() == ["z", "src", "b", "a", "doc"]
    click(tree, centre(tree.heading_box("name")))
    assert tree.sort_state is None and tree.visible_ids() == ["src", "b", "a", "doc", "z"]
    assert tree.child_ids("src") == ["b", "a"]


def test_numbers_sort_as_numbers_and_empty_ones_stay_last(root: tk.Tk) -> None:
    tree = make(root)
    tree.sort("size")
    assert tree.visible_ids() == ["doc", "src", "z"]
    tree.sort("size", descending=True)
    assert tree.visible_ids() == ["src", "doc", "z"]
    tree.add(values={"name": "big", "size": 1000}, iid="big")
    assert tree.visible_ids() == ["big", "src", "doc", "z"]


def test_dragging_the_edge_of_a_heading_resizes(root: tk.Tk) -> None:
    tree = make(root)
    box = tree.heading_box("name")
    assert box is not None
    edge, y = box[0] + box[2], box[1] + box[3] // 2
    before = tree.column_width("name")
    tree.view.event_generate("<Motion>", x=edge, y=y)
    assert str(tree.view.cget("cursor")) == "sb_h_double_arrow"
    tree.view.event_generate("<ButtonPress-1>", x=edge, y=y)
    tree.view.event_generate("<B1-Motion>", x=edge + 50, y=y, state=0x100)
    tree.view.event_generate("<ButtonRelease-1>", x=edge + 50, y=y)
    assert tree.column_width("name") == before + 50
    assert tree.sort_state is None, "a resize does not sort"
    tree.view.event_generate("<ButtonPress-1>", x=edge + 50, y=y)
    tree.view.event_generate("<B1-Motion>", x=-500, y=y, state=0x100)
    tree.view.event_generate("<ButtonRelease-1>", x=-500, y=y)
    assert tree.column_width("name") == look.px(tree, treetable.LEAST_WIDTH)


# -- keyboard ---------------------------------------------------------------------------------------


def test_arrows_move_open_and_close(root: tk.Tk) -> None:
    tree = make(root)
    key(tree, "<Down>")
    assert tree.cursor == "src" and tree.selection == ["src"]
    key(tree, "<Right>")
    assert tree.is_open("src") and tree.cursor == "src"
    key(tree, "<Right>")
    assert tree.cursor == "b"
    key(tree, "<Down>")
    assert tree.cursor == "a"
    key(tree, "<Left>")
    assert tree.cursor == "src"
    key(tree, "<Left>")
    assert not tree.is_open("src")
    key(tree, "<End>")
    assert tree.cursor == "z"
    key(tree, "<Home>")
    assert tree.cursor == "src"
    key(tree, "<Up>")
    assert tree.cursor == "src"


def test_star_opens_everything_below(root: tk.Tk) -> None:
    tree = make(root, nodes=[{"id": "1", "children": [{"id": "2", "children": [{"id": "3", "children": [{"id": "4"}]}]}]}, {"id": "o", "children": [{"id": "p"}]}])
    key(tree, "<Down>")
    key(tree, "<asterisk>")
    assert tree.visible_ids() == ["1", "2", "3", "4", "o"]


def test_shift_and_control_arrows_in_extended_mode(root: tk.Tk) -> None:
    tree = make(root, selectmode="extended")
    key(tree, "<Down>")
    key(tree, "<Shift-Down>")
    assert tree.selection == ["src", "doc"]
    key(tree, "<Control-a>")
    assert tree.selection == ["src", "doc", "z"]


def test_space_chooses_and_unchooses_a_row_without_a_check_column(root: tk.Tk) -> None:
    tree = make(root, columns=["name"], nodes=[{"id": "x"}, {"id": "y"}], selectmode="extended")
    key(tree, "<Down>")
    key(tree, "<space>")
    assert tree.selection == []
    key(tree, "<space>")
    assert tree.selection == ["x"]


def test_page_keys_move_by_the_rows_in_view(root: tk.Tk) -> None:
    tree = make(root, nodes=[{"id": str(n), "values": {"name": f"row {n}"}} for n in range(200)])
    key(tree, "<Down>")
    key(tree, "<Next>")
    page = int(tree.cursor)
    assert 5 < page < 20
    key(tree, "<Next>")
    assert int(tree.cursor) == 2 * page and tree.cell_box(tree.cursor, "name") is not None
    key(tree, "<Prior>")
    assert int(tree.cursor) == page


def test_control_keys_pick_a_column_and_sort_and_resize_it(root: tk.Tk) -> None:
    tree = make(root)
    key(tree, "<Down>")
    key(tree, "<Control-Right>")
    assert tree.column == "size"
    key(tree, "<Control-Shift-Up>")
    assert tree.sort_state == ("size", False)
    key(tree, "<Control-Shift-Down>")
    assert tree.sort_state == ("size", True)
    key(tree, "<Control-Shift-Down>")
    assert tree.sort_state is None
    before = tree.column_width("size")
    key(tree, "<Control-Shift-Right>")
    assert tree.column_width("size") > before and tree.column == "size"
    key(tree, "<Control-Left>")
    assert tree.column == "name"


# -- editing ----------------------------------------------------------------------------------------


def edited(tree: treetable.TreeTable) -> list[tuple[str, str, Any, Any]]:
    found: list[tuple[str, str, Any, Any]] = []
    tree.on_edit = lambda *change: found.append(change)
    return found


def test_f2_edits_the_cell_and_enter_commits(root: tk.Tk) -> None:
    tree = make(root)
    changes = edited(tree)
    events: list[Any] = []
    tree.bind("<<CellEdited>>", lambda _e: events.append(tree.last_edit))
    key(tree, "<Down>")
    key(tree, "<F2>")
    assert isinstance(tree.editor, ttk.Entry) and tree.editor.get() == "src"
    type_in(tree, "source")
    assert tree.editor is None and tree.get("src")["values"]["name"] == "source"
    assert changes == [("src", "name", "src", "source")] == events
    assert "source" in texts(tree)


def test_enter_and_double_click_open_the_editor_and_escape_cancels(root: tk.Tk) -> None:
    tree = make(root)
    changes = edited(tree)
    key(tree, "<Down>")
    key(tree, "<Return>")
    assert tree.editor is not None
    type_in(tree, "other", then="<Escape>")
    assert tree.editor is None and tree.get("src")["values"]["name"] == "src" and changes == []
    double(tree, centre(tree.cell_box("doc", "size")))
    assert tree.editor is not None and tree.editor.get() == "1"
    type_in(tree, "7.5")
    assert tree.get("doc")["values"]["size"] == 7.5 and changes == [("doc", "size", 1, 7.5)]


def test_a_double_click_on_a_cell_that_cannot_be_edited_opens_the_node(root: tk.Tk) -> None:
    tree = make(root)
    activated: list[str] = []
    tree.on_activate = activated.append
    double(tree, centre(tree.cell_box("src", "note")))
    assert tree.editor is None and tree.is_open("src") and activated == ["src"]
    assert tree.edit("src", "note") is False


def test_text_that_is_not_a_number_is_refused_at_the_cell(root: tk.Tk) -> None:
    tree = make(root)
    assert tree.edit("doc", "size")
    type_in(tree, "plenty")
    assert tree.editor is not None and "number" in message(tree)
    assert tree.get("doc")["values"]["size"] == 1
    type_in(tree, "nan")
    assert tree.editor is not None and "number" in message(tree)
    type_in(tree, "")
    assert tree.editor is None and tree.get("doc")["values"]["size"] is None and message(tree) == ""


def test_the_program_can_refuse_a_value_with_a_message(root: tk.Tk) -> None:
    def check(iid: str, column: str, value: Any) -> Any:
        return "Too big." if column == "size" and value > 10 else value != 0

    tree = make(root, validate=check)
    changes = edited(tree)
    tree.edit("doc", "size")
    type_in(tree, "11")
    assert tree.editor is not None and message(tree) == "Too big." and changes == []
    type_in(tree, "0")
    assert message(tree) == "This value is not accepted."
    type_in(tree, "9")
    assert tree.editor is None and message(tree) == "" and changes == [("doc", "size", 1, 9)]


def test_an_unchanged_value_is_not_written_back(root: tk.Tk) -> None:
    asked: list[Any] = []
    tree = make(root, columns=[{"key": "n", "kind": "number", "format": ",.1f", "editable": True}], nodes=[{"id": "x", "values": [1234.5678]}],
                validate=lambda *change: asked.append(change))
    changes = edited(tree)
    tree.edit("x", "n")
    assert tree.editor is not None and tree.editor.get() == "1234.5678"
    type_in(tree, "1234.5678")
    assert changes == [] and asked == [] and tree.editor is None, "nothing was typed, so nothing is asked or written"
    assert tree.get("x")["values"]["n"] == 1234.5678 and "1,234.6" in texts(tree)


def test_a_choice_cell_has_a_list(root: tk.Tk) -> None:
    tree = make(root)
    changes = edited(tree)
    tree.edit("src", "level")
    assert isinstance(tree.editor, ttk.Combobox) and list(tree.editor["values"]) == ["low", "mid", "high"]
    type_in(tree, "high", then="<<ComboboxSelected>>")
    assert tree.editor is None and changes == [("src", "level", "low", "high")]


def test_a_check_cell_toggles_by_click_and_space(root: tk.Tk) -> None:
    tree = make(root)
    changes = edited(tree)
    click(tree, centre(tree.cell_box("src", "done")))
    assert tree.get("src")["values"]["done"] is True and tree.editor is None
    key(tree, "<space>")
    assert tree.get("src")["values"]["done"] is False
    assert changes == [("src", "done", False, True), ("src", "done", True, False)]
    double(tree, centre(tree.cell_box("src", "done")))
    assert tree.get("src")["values"]["done"] is False, "two clicks, two toggles"


def test_a_refused_check_stays_and_says_why(root: tk.Tk) -> None:
    tree = make(root, validate=lambda *_: "Locked.")
    click(tree, centre(tree.cell_box("src", "done")))
    assert tree.get("src")["values"]["done"] is False and message(tree) == "Locked."
    key(tree, "<Down>")
    assert message(tree) == ""


def test_tab_goes_to_the_next_editable_cell(root: tk.Tk) -> None:
    tree = make(root)
    tree.edit("src", "name")
    type_in(tree, "s", then="<Tab>")
    assert tree.editing == ("src", "size")
    type_in(tree, "4", then="<Tab>")
    assert tree.editing == ("src", "level"), "a check box has no editor"
    type_in(tree, "mid", then="<Tab>")
    assert tree.editing == ("doc", "name")
    type_in(tree, "doc", then="<Shift-Tab>")
    assert tree.editing == ("src", "level")
    assert tree.get("src")["values"] == {"name": "s", "size": 4, "done": False, "level": "mid", "note": None}


def test_a_click_elsewhere_commits_a_good_value_and_drops_a_bad_one(root: tk.Tk) -> None:
    tree = make(root)
    tree.edit("doc", "size")
    tree.editor.delete(0, "end")  # type: ignore[union-attr]
    tree.editor.insert(0, "8")  # type: ignore[union-attr]
    click(tree, centre(tree.cell_box("z", "note")))
    assert tree.editor is None and tree.get("doc")["values"]["size"] == 8
    tree.edit("doc", "size")
    tree.editor.delete(0, "end")  # type: ignore[union-attr]
    tree.editor.insert(0, "many")  # type: ignore[union-attr]
    click(tree, centre(tree.cell_box("z", "note")))
    assert tree.editor is None and tree.get("doc")["values"]["size"] == 8 and message(tree) == ""


def test_removing_the_node_being_edited_drops_the_editor(root: tk.Tk) -> None:
    tree = make(root)
    changes = edited(tree)
    tree.edit("doc", "name")
    tree.remove("doc")
    assert tree.editor is None and changes == []


def test_closing_the_parent_of_the_cell_being_edited_drops_the_editor(root: tk.Tk) -> None:
    tree = make(root)
    tree.edit("b", "name")
    assert tree.editor is not None and tree.is_open("src"), "edit opens the way to the node"
    tree.collapse("src")
    assert tree.editor is None, "at once, not only at the next drawing"


# -- lazy loading -----------------------------------------------------------------------------------


def test_a_loader_runs_once_with_a_busy_row_meanwhile(root: tk.Tk) -> None:
    calls: list[str] = []
    seen: list[list[str]] = []
    tree = make(root, nodes=())

    def load(iid: str) -> list[dict[str, Any]]:
        calls.append(iid)
        seen.append(texts(tree))
        return [{"id": "kid", "values": {"name": "kid"}}]

    tree.add(values={"name": "lazy"}, iid="lazy", loader=load)
    settle(root)
    assert calls == [] and tree.mark_box("lazy") is not None
    click(tree, centre(tree.mark_box("lazy")))
    assert calls == ["lazy"] and treetable.BUSY in seen[0]
    assert tree.visible_ids() == ["lazy", "kid"] and treetable.BUSY not in texts(tree)
    tree.collapse("lazy")
    tree.expand("lazy")
    settle(root)
    assert calls == ["lazy"]


def test_a_loader_that_raises_leaves_an_error_row_that_retries(root: tk.Tk) -> None:
    calls: list[int] = []

    def load(_iid: str) -> list[dict[str, Any]]:
        calls.append(1)
        if len(calls) < 3:
            raise OSError("disk gone")
        return [{"id": "kid"}]

    tree = make(root, nodes=[{"id": "lazy", "loader": load}])
    tree.expand("lazy")
    settle(root)
    assert tree.load_error("lazy") == "disk gone" and any("disk gone" in t for t in texts(tree))
    key(tree, "<Down>")
    key(tree, "<Down>")
    assert tree.cursor == "lazy", "the error row is not a row of the tree"
    key(tree, "<Right>")
    assert len(calls) == 2
    click(tree, (60, centre(tree.cell_box("lazy", "name"))[1] + tree.row_height))
    assert len(calls) == 3 and tree.load_error("lazy") == "" and tree.visible_ids() == ["lazy", "kid"]


def test_bad_rows_from_a_loader_are_an_error_and_leave_nothing_behind(root: tk.Tk) -> None:
    tree = make(root, nodes=[{"id": "lazy", "loader": lambda _iid: [{"id": "one"}, {"id": "one"}]}])
    tree.expand("lazy")
    settle(root)
    assert "one" in tree.load_error("lazy") and not tree.exists("one") and tree.child_ids("lazy") == []


def test_a_loader_may_answer_later(root: tk.Tk) -> None:
    tree = make(root, nodes=[{"id": "lazy", "loader": lambda _iid: None}])
    tree.expand("lazy")
    settle(root)
    assert treetable.BUSY in texts(tree)
    assert tree.finish_load("lazy", [{"id": "kid"}]) is True
    assert tree.visible_ids() == ["lazy", "kid"]
    assert tree.finish_load("lazy", [{"id": "late"}]) is False and not tree.exists("late")
    tree.reload("lazy")
    settle(root)
    assert not tree.exists("kid") and treetable.BUSY in texts(tree)
    tree.finish_load("lazy", error="no answer")
    assert tree.load_error("lazy") == "no answer"
    tree.remove("lazy")
    assert tree.finish_load("lazy", []) is False


# -- changes at run time ----------------------------------------------------------------------------


def test_insert_move_update_and_remove_keep_choice_and_open_state(root: tk.Tk) -> None:
    tree = make(root)
    tree.expand("src")
    tree.select("a")
    tree.add("src", {"name": "new"}, iid="new", index=0)
    assert tree.child_ids("src") == ["new", "b", "a"] and tree.selection == ["a"] and tree.is_open("src")
    tree.move("src", "doc")
    assert tree.parent("src") == "doc" and tree.is_open("src") and tree.selection == ["a"]
    assert tree.visible_ids() == ["doc", "z"]
    tree.expand("doc")
    assert tree.visible_ids() == ["doc", "r", "src", "new", "b", "a", "z"]
    tree.update_node("a", {"size": 5}, icon="file")
    tree.set_value("a", "name", "renamed")
    assert tree.get("a")["values"]["size"] == 5 and tree.get("a")["icon"] == "file" and "renamed" in texts(tree)
    tree.remove("src")
    assert not tree.exists("a") and tree.selection == [] and tree.cursor in ("r", "z")
    with pytest.raises(KeyError):
        tree.get("new")
    tree.clear()
    assert tree.visible_ids() == []


def test_closing_over_the_cursor_moves_it_to_the_closed_node(root: tk.Tk) -> None:
    tree = make(root)
    tree.select("a")
    assert tree.is_open("src") and tree.visible_ids()[:3] == ["src", "b", "a"]
    tree.collapse("src")
    assert tree.cursor == "src" and tree.selection == ["a"]


# -- the variable and the value ---------------------------------------------------------------------


def test_the_variable_follows_the_choice_and_the_choice_the_variable(root: tk.Tk) -> None:
    chosen = tk.StringVar(root, value="doc")
    tree = make(root, variable=chosen)
    assert tree.selection == ["doc"]
    click(tree, centre(tree.cell_box("z", "note")))
    assert chosen.get() == "z"
    chosen.set("src")
    assert tree.value == ["src"]
    chosen.set("nobody")
    assert tree.value == []
    tree.value = ["doc"]
    tree.remove("doc")
    assert chosen.get() == ""


def test_the_variable_of_extended_mode_holds_a_list(root: tk.Tk) -> None:
    chosen = tk.StringVar(root)
    tree = make(root, selectmode="extended", variable=chosen, nodes=[{"id": "one two"}, {"id": "3"}])
    tree.value = ["one two", "3"]
    assert list(root.tk.splitlist(root.getvar(str(chosen)))) == ["one two", "3"]
    chosen.set("3")
    assert tree.value == ["3"]


# -- disabled ---------------------------------------------------------------------------------------


def test_disabled_ignores_mouse_and_keys_but_not_the_program(root: tk.Tk) -> None:
    tree = make(root, state="disabled")
    changes = edited(tree)
    click(tree, centre(tree.mark_box("src")))
    click(tree, centre(tree.cell_box("src", "done")))
    click(tree, centre(tree.heading_box("name")))
    tree.view.event_generate("<Key-Down>")
    assert not tree.is_open("src") and tree.selection == [] and tree.sort_state is None and changes == []
    assert tree.edit("src", "name") is False and int(tree.view.cget("takefocus")) == 0
    tree.select("z")
    assert tree.selection == ["z"]
    tree.configure(state="normal")
    click(tree, centre(tree.mark_box("src")))
    assert tree.is_open("src") and tree.cget("state") == "normal"


def test_disabling_drops_the_editor(root: tk.Tk) -> None:
    tree = make(root)
    tree.edit("src", "name")
    tree.set_enabled(False)
    assert tree.editor is None


# -- bad input --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "options",
    [
        {"columns": []},
        {"columns": ["a", "a"]},
        {"columns": [{"key": ""}]},
        {"columns": [{"key": "a", "kind": "date"}]},
        {"columns": [{"key": "a", "kind": "choice"}]},
        {"columns": [{"key": "a", "width": -1}]},
        {"columns": [{"key": "a", "align": "top"}]},
        {"columns": [{"key": "a", "colour": "red"}]},
        {"columns": [{"key": "a", "kind": "number", "format": "{:zz}"}]},
        {"selectmode": "many"},
        {"state": "readonly"},
        {"nodes": [{"id": "x", "parent": "nope"}]},
        {"nodes": [{"id": "x"}, {"id": "x"}]},
        {"nodes": [{"id": "x", "values": {"nope": 1}}]},
        {"nodes": [{"id": "x", "values": {"size": "big"}}]},
        {"nodes": [{"id": "x", "values": {"size": float("inf")}}]},
        {"nodes": [{"id": "x", "values": {"done": "yes"}}]},
        {"nodes": [{"id": "x", "values": {"level": "huge"}}]},
        {"nodes": [{"id": "x", "icon": "no-such-picture"}]},
        {"nodes": [{"id": "x", "colour": "red"}]},
    ],
)
def test_bad_input_is_refused(root: tk.Tk, options: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        make(root, **{"nodes": (), **options})  # no rows that could be refused for another reason


def test_bad_calls_are_refused_and_change_nothing(root: tk.Tk) -> None:
    tree = make(root)
    with pytest.raises(ValueError):
        tree.move("src", "a")
    with pytest.raises(ValueError):
        tree.move("src", "src")
    with pytest.raises(TypeError):
        tree.add(loader="not callable")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        tree.value = ["src", "doc"]
    with pytest.raises(ValueError):
        tree.select("nope")
    with pytest.raises(ValueError):
        tree.sort("nope")
    with pytest.raises(ValueError):
        tree.set_value("src", "size", True)
    with pytest.raises(ValueError):
        tree.update_node("src", {"name": "changed", "size": "x"})
    with pytest.raises(ValueError):
        tree.add(values={"name": "n", "size": "x"}, iid="n")
    with pytest.raises(KeyError):
        tree.remove("nope")
    assert tree.get("src")["values"]["name"] == "src" and not tree.exists("n") and tree.visible_ids() == ["src", "doc", "z"]
    with pytest.raises(TypeError):
        treetable.TreeTable(root, COLUMNS, variable="x")  # type: ignore[arg-type]


# -- size -------------------------------------------------------------------------------------------


def test_a_hundred_thousand_rows_draw_only_what_is_seen(root: tk.Tk) -> None:
    nodes = [{"id": "top", "open": True, "children": [{"id": str(n), "values": {"name": f"row {n}", "size": n}} for n in range(100_000)]}]
    tree = make(root, nodes=nodes)
    few = len(tree.view.find_all())
    assert few < 600
    key(tree, "<Down>")
    key(tree, "<End>")
    assert "row 99999" in texts(tree) and len(tree.view.find_all()) < 600
    steps = []
    for _ in range(30):
        started = time.process_time()
        tree.view.event_generate("<Button-4>")
        tree.view.redraw()
        steps.append(time.process_time() - started)
    assert min(steps) < 0.05, "the fastest step in processor time: a pause of the machine does not count, work for every row does"
    assert "row 99999" not in texts(tree)
    tree.scroll_y("moveto", "0")
    assert "row 0" in texts(tree)


def test_a_very_deep_tree_does_not_overflow(root: tk.Tk) -> None:
    tree = make(root, nodes=())
    parent = ""
    for n in range(3000):
        parent = tree.add(parent, {"name": str(n)})
    tree.expand_all()
    assert len(tree.visible_ids()) == 3000
    tree.remove(tree.child_ids()[0])
    assert tree.visible_ids() == []


def test_wide_columns_scroll_sideways_and_the_editor_is_brought_into_view(root: tk.Tk) -> None:
    tree = make(root, columns=[{"key": f"c{n}", "width": 300, "editable": True} for n in range(5)], nodes=[{"id": "x"}])
    assert tree.hbar.winfo_ismapped()
    assert tree.edit("x", "c4")
    box = tree.cell_box("x", "c4")
    assert box is not None and box[0] >= 0 and box[0] + box[2] <= tree.view.winfo_width() + 1


# -- styles -----------------------------------------------------------------------------------------


def attach(root: tk.Tk, style: str) -> dict[str, str]:
    theme.attach(root, {"style": style})
    return look.colours(root)


def boxes(root: tk.Tk, tree: treetable.TreeTable) -> set[tuple[str, str, str]]:
    """The fill, the outline and the relief of every box the view draws now."""
    root.update()
    root.__dict__.setdefault("_tkrad_paint", {}).clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    tree.view.redraw()
    return {(k[4], k[5], k[-3]) for k in root.__dict__["_tkrad_paint"] if k[0] == "box"}


def fills(tree: treetable.TreeTable) -> set[str]:
    view = tree.view
    view.redraw()
    return {str(view.itemcget(i, "fill")) for i in view.find_all() if view.type(i) == "rectangle"}


@pytest.mark.parametrize("style", STYLES)
def test_classic_headings_are_grey_buttons_that_go_in(root: tk.Tk, style: str) -> None:
    p = attach(root, style)
    tree = make(root)
    assert (p["window"], "", "raised") in boxes(root, tree)
    x, y = centre(tree.heading_box("name"))
    tree.view.event_generate("<ButtonPress-1>", x=x, y=y)
    assert (p["window"], "", "pressed") in boxes(root, tree)
    tree.view.event_generate("<ButtonRelease-1>", x=x, y=y)


@pytest.mark.parametrize("style", STYLES)
def test_classic_rows_are_white_with_the_chosen_colour_and_no_hover(root: tk.Tk, style: str) -> None:
    p = attach(root, style)
    tree = make(root)
    assert tree._backing.relief == "sunken" and str(tree.cget("background")) == p["surface"]
    assert tree._backing._look is not None and tree._backing._look[1] == p["border"] and tree._backing._look[2] <= look.px(root, 1)
    x, y = centre(tree.cell_box("doc", "note"))
    before = fills(tree)
    tree.view.event_generate("<Motion>", x=x, y=y)
    assert fills(tree) == before, "nothing lights up under the pointer"
    key(tree, "<Down>")
    fill, _ink = look.chosen(tree, p, True)
    assert fill in {b[0] for b in boxes(root, tree)} | fills(tree)
    assert p["accent_soft"] == fill or p["accent_soft"] not in fills(tree)
    ring = look.style_colour(tree, "focus", p["accent"])
    assert ("", ring, "") in boxes(root, tree), "the focus line"


@pytest.mark.parametrize("style", STYLES)
def test_classic_check_cells_are_white_boxes_that_lie_in(root: tk.Tk, style: str) -> None:
    p = attach(root, style)
    tree = make(root)
    assert (p["surface"], "", "sunken") in boxes(root, tree)
    assert not any(b[0] == p["accent"] for b in boxes(root, tree))


@pytest.mark.parametrize("style", STYLES)
def test_classic_editing_works(root: tk.Tk, style: str) -> None:
    attach(root, style)
    tree = make(root)
    assert tree.edit("doc", "name")
    type_in(tree, "papers")
    assert tree.get("doc")["values"]["name"] == "papers"


def test_modern_tints_the_chosen_row_and_lights_the_one_under_the_pointer(root: tk.Tk) -> None:
    p = attach(root, "modern")
    tree = make(root)
    x, y = centre(tree.cell_box("doc", "note"))
    tree.view.event_generate("<Motion>", x=x, y=y)
    assert p["hover"] in fills(tree)
    tree.select("z")
    assert p["accent_soft"] in {b[0] for b in boxes(root, tree)}
    assert not any(b[2] in ("raised", "sunken") and b[0] == p["window"] for b in boxes(root, tree))
    assert paint.shape_of(tree).classic is False


def test_a_change_of_style_redraws(root: tk.Tk) -> None:
    theme.attach(root, {"style": "modern", "mode": "dark"})
    tree = make(root)
    assert str(tree.cget("background")) != "#ffffff"
    theme.get(root).set_style("win95")
    settle(root, 80)
    p = look.colours(root)
    assert str(tree.cget("background")) == p["surface"] and (p["window"], "", "raised") in boxes(root, tree)


def test_destroying_with_work_pending_is_quiet(root: tk.Tk) -> None:
    tree = make(root, nodes=[{"id": "lazy", "loader": lambda _iid: []}])
    tree.expand("lazy")
    tree.destroy()
    settle(root)


def test_a_format_for_whole_numbers_is_taken(root: tk.Tk) -> None:
    tree = make(root, columns=[{"key": "n", "kind": "number", "format": "{:,d}"}], nodes=[{"id": "x", "values": [1234]}, {"id": "y", "values": [1.5]}])
    assert {"1,234", "1.5"} <= set(texts(tree))


def test_a_long_faulty_list_is_undone_quickly(root: tk.Tk) -> None:
    tree = make(root)
    bad = [{"id": f"k{n}"} for n in range(30_000)] + [{"id": "src"}]
    tree.add(iid="lazy", loader=lambda _iid: bad)
    started = time.perf_counter()
    tree.expand("lazy")
    settle(root)
    assert time.perf_counter() - started < 3
    assert "src" in tree.load_error("lazy") and tree.child_ids("lazy") == [] and not tree.exists("k0") and tree.exists("a")


def test_disabling_puts_the_pointer_back(root: tk.Tk) -> None:
    tree = make(root)
    box = tree.heading_box("name")
    tree.view.event_generate("<Motion>", x=box[0] + box[2], y=box[3] // 2)
    tree.set_enabled(False)
    assert str(tree.view.cget("cursor")) == ""


def test_control_arrows_move_without_choosing_so_rows_apart_can_be_chosen(root: tk.Tk) -> None:
    tree = make(root, columns=["name"], selectmode="extended", nodes=[{"id": "src"}, {"id": "doc"}, {"id": "z"}])
    key(tree, "<Down>")
    key(tree, "<Control-Down>")
    key(tree, "<Control-Down>")
    assert tree.cursor == "z" and tree.selection == ["src"] and tree.sort_state is None
    key(tree, "<Control-space>")
    assert tree.selection == ["src", "z"]


def test_a_callback_may_remove_the_node_it_is_told_about(root: tk.Tk) -> None:
    tree = make(root)
    tree.on_select = lambda ids: tree.remove(ids[0]) if ids else None
    tree.select("z")
    assert not tree.exists("z") and tree.selection == []


# -- the editor and the rows under it ---------------------------------------------------------------


def lazy_above(root: tk.Tk) -> treetable.TreeTable:
    tree = make(root, nodes=[{"id": "top", "open": True, "loader": lambda _iid: None}, {"id": "b", "values": {"name": "b"}}])
    assert tree.edit("b", "name")
    editor = tree.editor
    assert editor is not None
    editor.delete(0, "end")  # type: ignore[attr-defined]
    editor.insert(0, "typed text")  # type: ignore[attr-defined]
    return tree


def test_rows_loaded_above_the_cell_keep_the_editor_and_its_text(root: tk.Tk) -> None:
    tree = lazy_above(root)
    tree.finish_load("top", [{"values": {"name": str(n)}} for n in range(30)])
    settle(root)
    assert tree.editing == ("b", "name") and tree.editor is not None
    assert tree.editor.winfo_ismapped() and tree.editor.get() == "typed text"  # type: ignore[attr-defined]
    assert tree.cell_box("b", "name") is not None and tree.get("b")["values"]["name"] == "b"


def test_a_window_too_small_for_the_cell_hides_the_editor_and_keeps_its_text(root: tk.Tk) -> None:
    tree = make(root, nodes=[{"id": str(n), "values": {"name": str(n)}} for n in range(10)])
    assert tree.edit("8", "name")
    editor = tree.editor
    assert editor is not None
    editor.delete(0, "end")  # type: ignore[attr-defined]
    editor.insert(0, "typed text")  # type: ignore[attr-defined]
    root.geometry("700x120")
    settle(root, 120)
    assert tree.editor is editor and editor.winfo_ismapped() and tree.cell_box("8", "name") is not None
    root.geometry("700x50")  # not even one row under the headings
    settle(root, 120)
    assert tree.editor is editor and editor.get() == "typed text"  # type: ignore[attr-defined]
    assert not editor.winfo_ismapped() and tree.get("8")["values"]["name"] == "8"
    root.geometry("700x420")
    settle(root, 120)
    assert editor.winfo_ismapped()
    type_in(tree, "typed text")
    assert tree.get("8")["values"]["name"] == "typed text"


@pytest.mark.parametrize("wheel", ["<Button-4>", "<Button-5>", "<MouseWheel>"])
def test_the_wheel_over_a_choice_editor_scrolls_and_leaves_the_value(root: tk.Tk, wheel: str) -> None:
    tree = make(root, nodes=[{"id": str(n), "values": {"level": "mid"}} for n in range(40)])
    edits: list[tuple[Any, ...]] = []
    tree.on_edit = lambda *told: edits.append(told)
    tree.scroll_y("scroll", 3, "units")
    settle(root)
    assert tree.edit("5", "level")
    editor = tree.editor
    assert editor is not None
    where = tree.cell_box("20", "name")
    assert where is None  # row 20 is out of view, so a scroll has somewhere to go
    top = tree.cell_box("5", "level")
    editor.update()
    editor.event_generate(wheel, x=20, y=9, **({"delta": -120} if wheel == "<MouseWheel>" else {}))
    settle(root)
    assert edits == [] and tree.get("5")["values"]["level"] == "mid"
    assert tree.cell_box("5", "level") != top


def test_a_click_that_ends_an_edit_in_a_sorted_tree_takes_the_row_clicked(root: tk.Tk) -> None:
    tree = make(root, nodes=[{"id": n, "values": {"name": n, "done": False}} for n in "abcd"])
    tree.sort("name")
    settle(root)
    assert tree.edit("a", "name")
    editor = tree.editor
    assert editor is not None
    editor.delete(0, "end")  # type: ignore[attr-defined]
    editor.insert(0, "zz")  # type: ignore[attr-defined]
    click(tree, centre(tree.cell_box("b", "done")))
    assert tree.visible_ids() == ["b", "c", "d", "a"]
    assert tree.selection == ["b"] and tree.cursor == "b"
    assert [tree.get(n)["values"]["done"] for n in "abcd"] == [False, True, False, False]


# -- a callback that destroys the tree --------------------------------------------------------------


def press_row(tree: treetable.TreeTable) -> None:
    x, y = centre(tree.cell_box("doc", "note"))
    tree.view.event_generate("<ButtonPress-1>", x=x, y=y)


def press_check(tree: treetable.TreeTable) -> None:
    x, y = centre(tree.cell_box("doc", "done"))
    tree.view.event_generate("<ButtonPress-1>", x=x, y=y)


def press_mark(tree: treetable.TreeTable) -> None:
    x, y = centre(tree.mark_box("doc"))
    tree.view.event_generate("<ButtonPress-1>", x=x, y=y)


def press_return(tree: treetable.TreeTable) -> None:
    editor = tree.editor
    assert editor is not None
    editor.delete(0, "end")  # type: ignore[attr-defined]
    editor.insert(0, "papers")  # type: ignore[attr-defined]
    editor.focus_force()
    editor.update()
    editor.event_generate("<Return>")


def press_elsewhere(tree: treetable.TreeTable) -> None:
    editor = tree.editor
    assert editor is not None
    editor.delete(0, "end")  # type: ignore[attr-defined]
    editor.insert(0, "papers")  # type: ignore[attr-defined]
    press_row(tree)


def sort_by_size(tree: treetable.TreeTable) -> None:
    press_elsewhere_text(tree)
    tree.sort("size")


def scroll_down(tree: treetable.TreeTable) -> None:
    press_elsewhere_text(tree)
    tree.scroll_y("scroll", 1, "units")


def edit_another(tree: treetable.TreeTable) -> None:
    press_elsewhere_text(tree)
    assert tree.edit("z", "name") is False


def press_elsewhere_text(tree: treetable.TreeTable) -> None:
    editor = tree.editor
    assert editor is not None
    editor.delete(0, "end")  # type: ignore[attr-defined]
    editor.insert(0, "papers")  # type: ignore[attr-defined]


@pytest.mark.parametrize(("callback", "editing", "act"), [
    ("on_select", False, press_row),
    ("on_select", False, press_check),
    ("on_select", False, lambda tree: tree.select("doc")),
    ("on_select", False, lambda tree: setattr(tree, "value", ["doc"])),
    ("on_change", False, press_row),
    ("on_open", False, press_mark),
    ("on_open", False, lambda tree: tree.see("doc") or tree.expand("doc")),
    ("on_edit", False, press_check),
    ("on_edit", True, press_return),
    ("on_edit", True, press_elsewhere),
    ("on_edit", True, sort_by_size),
    ("on_edit", True, scroll_down),
    ("on_edit", True, edit_another),
    ("validate", False, press_check),
    ("validate", True, press_return),
])
def test_a_callback_may_destroy_the_tree(root: tk.Tk, callback: str, editing: bool, act: Any) -> None:
    tree = make(root)
    if editing:
        assert tree.edit("doc", "name")
        settle(root)
    told: list[bool] = []
    setattr(tree, callback, lambda *_: (told.append(True), tree.destroy()))
    act(tree)
    settle(root)
    assert told and not look.alive(tree)


# -- loads, keys, numbers and style -----------------------------------------------------------------


def test_the_answer_to_a_load_from_before_a_reload_is_refused(root: tk.Tk) -> None:
    tokens: list[int] = []
    tree = make(root, nodes=[{"id": "lazy", "loader": lambda iid: tokens.append(tree.load_token(iid))}])
    tree.expand("lazy")
    settle(root)
    tree.reload("lazy")
    settle(root)
    old, new = tokens
    assert tree.finish_load("lazy", [{"id": "OLD"}], token=old) is False and not tree.exists("OLD")
    assert tree.finish_load("lazy", [{"id": "NEW"}], token=new) is True and tree.child_ids("lazy") == ["NEW"]


def test_a_token_stays_stale_when_the_node_is_added_again(root: tk.Tk) -> None:
    tree = make(root, nodes=())
    tree.add(iid="lazy", loader=lambda _iid: None)
    tree.expand("lazy")
    old = tree.load_token("lazy")
    tree.remove("lazy")
    tree.add(iid="lazy", loader=lambda _iid: None)
    tree.expand("lazy")
    assert tree.finish_load("lazy", [{"id": "OLD"}], token=old) is False


def test_enter_activates_from_a_column_that_cannot_be_edited(root: tk.Tk) -> None:
    tree = make(root)
    activated: list[str] = []
    tree.on_activate = activated.append
    tree.select("z")
    for _ in range(4):
        key(tree, "<Control-Right>")
    assert tree.column == "note"
    key(tree, "<Return>")
    assert activated == ["z"] and tree.editing is None
    key(tree, "<F2>")
    assert tree.editing == ("z", "name")


def test_a_number_too_long_to_show_is_refused(root: tk.Tk) -> None:
    tree = make(root)
    with pytest.raises(ValueError, match="too long"):
        tree.set_value("doc", "size", 10**5000)
    with pytest.raises(ValueError, match="too long"):
        tree.add(iid="huge", values={"size": -(10**5000)})
    assert tree.get("doc")["values"]["size"] == 1 and not tree.exists("huge")
    tree.set_value("doc", "size", 10**100)
    assert str(10**100)[:3] in " ".join(texts(tree))


@pytest.mark.parametrize("column", ["name", "level"])
def test_an_open_editor_takes_the_colours_of_a_new_style(root: tk.Tk, column: str) -> None:
    theme.attach(root, {"style": "modern", "mode": "dark"})
    tree = make(root)
    assert tree.edit("doc", column)
    theme.get(root).set_style("win95")
    settle(root, 80)
    editor = tree.editor
    assert editor is not None
    p = look.colours(root)
    style = str(editor.cget("style"))
    assert ttk.Style(root).lookup(style, "fieldbackground") == p["surface"]
    assert ttk.Style(root).lookup(style, "foreground") == p["text"]
