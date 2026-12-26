"""Text search in DataTree, TreeTable and ListView."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from tkraft import look, model, textsearch, theme
from tkraft.listview import ListView
from tkraft.tree import DataTree
from tkraft.treetable import TreeTable


def shown(root: tk.Tk, widget: Any) -> Any:
    root.deiconify()
    root.geometry("560x420")
    widget.pack(fill="both", expand=True)
    root.update()
    return widget


NODES = [
    {"id": "docs", "text": "Documents", "values": ["folder"]},
    {"id": "work", "parent": "docs", "text": "Work", "values": ["folder"]},
    {"id": "plan", "parent": "work", "text": "Plan REPORT.txt", "values": ["text"]},
    {"id": "cv", "parent": "docs", "text": "cv.pdf", "values": ["a report"]},
    {"id": "music", "text": "Music", "values": ["folder"], "open": True},
    {"id": "song", "parent": "music", "text": "song.mp3", "values": ["audio"]},
]


def data_tree(root: tk.Tk, **options: Any) -> DataTree:
    return shown(root, DataTree(root, columns=["kind"], nodes=NODES, heading="Name", **options))


def tree_table(root: tk.Tk, **options: Any) -> TreeTable:
    view = TreeTable(root, columns=["name", "kind"], **options)
    for node in NODES:
        view.add(node.get("parent", ""), [node["text"], node["values"][0]], iid=node["id"], open=node.get("open", False))
    return shown(root, view)


def opened(view: Any) -> set[str]:
    if isinstance(view, TreeTable):
        return {node["id"] for node in NODES if view.exists(node["id"]) and view.is_open(node["id"])}
    return {node["id"] for node in NODES if view.tree.exists(node["id"]) and view.tree.getboolean(view.tree.item(node["id"], "open"))}


def rows(view: Any) -> list[str]:
    if isinstance(view, TreeTable):
        return view.visible_ids()
    return list(view._visible())


TREES = [data_tree, tree_table]


@pytest.mark.parametrize("make", TREES)
def test_a_search_counts_matches_without_regard_to_case_and_goes_round_them(tk_root: tk.Tk, make: Any) -> None:
    view = make(tk_root)
    told: list[tuple[int, int]] = []
    view.on_matches = lambda count, current: told.append((count, current))
    assert view.set_search("report") == 2  # one in the text of a node, one in a value
    assert (view.match_count, view.current_match, view.search_text) == (2, 0, "report")
    assert [view.find_next(), view.find_next(), view.find_next()] == [1, 2, 1]
    assert view.selection == ["plan"] and {"docs", "work"} <= opened(view) and "plan" in rows(view)
    assert view.find_previous() == 2 and view.selection == ["cv"]
    assert told[0] == (2, 0) and told[-1] == (2, 2)
    assert view.set_search("") == 0 and view.current_match == 0 and told[-1] == (0, 0)
    assert view.find_next() == 0
    assert {"docs", "work"} <= opened(view)  # nodes opened by going to a match stay open without the option


@pytest.mark.parametrize("make", TREES)
def test_matches_only_shows_matches_and_ancestors_and_restores_what_was_open(tk_root: tk.Tk, make: Any) -> None:
    view = make(tk_root)
    everything = rows(view)
    view.matches_only = True
    view.set_search("report")
    tk_root.update()
    assert rows(view) == ["docs", "work", "plan", "cv"]
    assert opened(view) >= {"docs", "work"}
    view.set_search("song")
    assert rows(view) == ["music", "song"]
    view.set_search("nothing at all")
    assert rows(view) == [] and view.find_next() == 0
    view.set_search("")
    tk_root.update()
    assert rows(view) == everything and opened(view) == {"music"}
    view.set_search("report")
    view.matches_only = False
    assert rows(view) == everything and opened(view) == {"music"}


@pytest.mark.parametrize("make", TREES)
def test_a_search_follows_changes_to_the_data(tk_root: tk.Tk, make: Any) -> None:
    view = make(tk_root)
    told: list[tuple[int, int]] = []
    view.matches_only = True
    view.set_search("report")
    view.on_matches = lambda count, current: told.append((count, current))
    if isinstance(view, TreeTable):
        view.add("music", ["report.wav", "audio"], iid="new")
    else:
        view.add("music", "report.wav", ["audio"], iid="new")
    tk_root.update()
    assert told == [(3, 0)]
    view.set_value("cv", "kind", "plain")
    tk_root.update()
    assert told[-1] == (2, 0) and rows(view) == ["docs", "work", "plan", "music", "new"]
    if isinstance(view, TreeTable):
        view.remove("work")
    else:
        view.delete("work")
    assert view.match_count == 1
    tk_root.update()
    assert rows(view) == ["music", "new"]
    view.set_search("")
    tk_root.update()
    assert rows(view) == ["docs", "music", "song", "new"] and view.child_ids("docs") == ["cv"]


def test_a_filtered_data_tree_keeps_its_shape_and_checks(tk_root: tk.Tk) -> None:
    view = data_tree(tk_root, checkboxes=True)
    view.set_checked("docs")
    before = view.value
    view.matches_only = True
    view.set_search("song")
    assert view.value == before and view.child_ids("docs") == ["work", "cv"] and view.parent("plan") == "work"
    assert view.get("work")["checked"] and view.child_ids() == ["docs", "music"]
    view.set_checked("work", False)
    assert view.state("docs") == "mixed"
    view.clear()
    view.set_search("")
    assert view.child_ids() == [] and view.match_count == 0


def test_a_model_rebuild_under_a_filter_keeps_the_open_nodes(tk_root: tk.Tk) -> None:
    source = model.TableModel(["id", "parent", "name"], [{"id": "a", "parent": "", "name": "top"}, {"id": "b", "parent": "a", "name": "leaf"}])
    view = shown(tk_root, DataTree(tk_root, model=source))
    view.expand("a", False)
    view.matches_only = True
    view.set_search("leaf")
    source.append({"id": "c", "parent": "a", "name": "other leaf"})
    tk_root.update()
    assert view.match_count == 2 and rows(view) == ["a", "b", "c"]
    view.set_search("")
    assert rows(view) == ["a"]


def test_a_search_does_not_load_children_that_are_not_loaded(tk_root: tk.Tk) -> None:
    calls: list[str] = []
    view = shown(tk_root, TreeTable(tk_root, columns=["name"]))
    lazy = view.add(values=["lazy folder"], loader=lambda iid: calls.append(iid) or [{"values": ["lazy child"]}])
    view.matches_only = True
    assert view.set_search("lazy") == 1
    view.find_next()
    tk_root.update()
    assert calls == [] and view.visible_ids() == [lazy] and view.mark_box(lazy)
    view.expand(lazy)
    tk_root.after(60, tk_root.quit)
    tk_root.mainloop()
    tk_root.update()
    assert calls == [lazy] and view.match_count == 2 and len(view.visible_ids()) == 2


def test_right_on_a_match_without_shown_children_stays(tk_root: tk.Tk) -> None:
    view = tree_table(tk_root)
    view.matches_only = True
    view.set_search("work")
    view.select("work")
    view.expand("work")
    view.view.focus_force()
    view.view.event_generate("<Key>", keysym="Right")
    assert view.cursor == "work" and view.mark_box("work") is None


def test_an_editor_follows_its_row_when_the_matches_change(tk_root: tk.Tk) -> None:
    view = data_tree(tk_root, editable=True)
    view.matches_only = True
    view.set_search("report")
    tk_root.update()
    assert view.edit("cv", "kind") and view.editor is not None
    before = view.editor.widget.winfo_y()
    view.add("work", "report 2", ["x"], iid="more")
    tk_root.update()
    assert view.editor is not None and view.editor.widget.winfo_y() == view.tree.bbox("cv", "kind")[1] > before
    view.set_text("cv", "gone")
    view.set_value("cv", "kind", "gone")
    tk_root.update()
    assert view.editor is None and "cv" not in rows(view)


def files(root: tk.Tk, **options: Any) -> ListView:
    items = [{"text": "alpha.txt", "values": ["text"]}, {"text": "Report.pdf", "values": ["paper"]},
             {"text": "beta.doc", "values": ["a report"]}, {"text": "gamma.report", "values": ["x"]}]
    return shown(root, ListView(root, items=items, columns=["kind"], **options))


def test_a_list_searches_the_texts_its_view_shows(tk_root: tk.Tk) -> None:
    view = files(tk_root)
    assert view.set_search("REPORT") == 2
    assert [view.find_next(), view.value] == [1, [1]]
    assert [view.find_next(), view.value] == [2, [3]]
    assert view.find_next() == 1 and view.find_previous() == 2
    view.view = "details"
    assert view.match_count == 3  # the value columns show now
    view.sort("text", descending=True)
    assert view.set_search("report") == 3 and view.find_next() >= 1


def test_a_list_can_show_only_the_matches(tk_root: tk.Tk) -> None:
    view = files(tk_root, view="details", checkboxes=True)
    view.select(0)
    view.matches_only = True
    view.set_search("report")
    assert view.order == [1, 2, 3] and view.cursor == 1 and view.value == [0]
    assert view.canvas.find_withtag("item0") == () and view.index_at(60, view.bbox(3)[1] + 3) == 3
    view.canvas.focus_force()
    view.canvas.event_generate("<Key>", keysym="End")
    assert view.value == [3]
    view.canvas.event_generate("<Control-Key>", keysym="a")
    assert view.value == [1, 2, 3]
    view.items = [{"text": "report 2"}, {"text": "other"}]
    assert view.order == [0] and view.match_count == 1 and view.current_match == 0
    view.set_search("zzz")
    assert view.order == [] and view._empty_label is not None and view._empty_label.cget("text") == textsearch.NO_MATCHES
    view.set_search("")
    assert view.order == [0, 1]


def test_typing_in_a_list_still_jumps_to_an_item_while_searching(tk_root: tk.Tk) -> None:
    view = files(tk_root, view="list")
    view.set_search("report")
    view.canvas.focus_force()
    view.canvas.event_generate("<Key>", keysym="b")
    assert view.value == [2]
    view.matches_only = True
    view.canvas.event_generate("<Key>", keysym="g", time=5000)
    assert view.value == [3]


@pytest.mark.parametrize("style", theme.STYLES)
def test_the_matching_part_is_highlighted_on_every_view(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"mode": "light", "style": style})
    tables = [data_tree(tk_root), tree_table(tk_root), files(tk_root, view="details")]
    for view in tables:
        view.pack_forget()
    for view in tables:
        view.pack(fill="both", expand=True)
        view.set_search("por")
        view.find_next()
        tk_root.update()
        back, ink = textsearch.colours(view.palette() if hasattr(view, "palette") else look.colours(view))
        assert back != ink
        if isinstance(view, DataTree):
            marks = [label for label in view.tree.winfo_children() if isinstance(label, tk.Label) and label.winfo_ismapped()]
            assert sorted(label.cget("text") for label in marks) == ["POR", "por"] or sorted(label.cget("text") for label in marks) == ["por"]
            assert all(label.cget("background") == back for label in marks)
        else:
            canvas = view.view if isinstance(view, TreeTable) else view.canvas
            texts = [canvas.itemcget(item, "text") for item in canvas.find_withtag("match") if canvas.type(item) == "text"]
            assert texts and all(text.lower() == "por" for text in texts)
        view.set_search("")
        tk_root.update()
        if isinstance(view, DataTree):
            assert not [label for label in view.tree.winfo_children() if isinstance(label, tk.Label) and label.winfo_ismapped()]
        view.pack_forget()


def test_the_highlight_of_a_tree_lies_on_its_text_and_passes_clicks_on(tk_root: tk.Tk) -> None:
    view = data_tree(tk_root, checkboxes=True)
    activated: list[str] = []
    view.on_activate = activated.append
    view.set_search("mus")
    tk_root.update()
    (label,) = [w for w in view.tree.winfo_children() if isinstance(w, tk.Label) and w.winfo_ismapped()]
    x, y, _width, height = view.tree.bbox("music", "#0")
    start = next(px for px in range(x, x + 200) if "text" in view.tree.identify_element(px, y + height // 2))
    assert abs(label.winfo_x() - start) <= 1 and label.cget("text") == "Mus"
    for time in (1000, 1100):
        label.event_generate("<ButtonPress-1>", x=3, y=3, time=time)
        label.event_generate("<ButtonRelease-1>", x=3, y=3, time=time + 10)
    tk_root.update()
    assert view.selection == ["music"] and activated == ["music"]


def test_a_search_text_must_be_text(tk_root: tk.Tk) -> None:
    view = files(tk_root)
    with pytest.raises(ValueError, match="text must be a string, not 5"):
        view.set_search(5)  # type: ignore[arg-type]
    assert view.set_search(None) == 0


def test_folding_keeps_the_places_of_the_original_text() -> None:
    assert textsearch.spans("Straße STRASSE", "strasse") == [(0, 6), (7, 14)]
    assert textsearch.spans("abc", "") == [] and textsearch.spans("", "a") == []
    assert textsearch.shown_spans("abcdefgh", "abc\u2026", "fg") == [(3, 4)]


def test_space_does_not_check_a_row_that_a_search_hides(tk_root: tk.Tk) -> None:
    view = data_tree(tk_root, checkboxes=True)
    view.select("song")
    view.matches_only = True
    view.set_search("report")
    view.tree.focus_force()
    view.tree.event_generate("<Key>", keysym="space")
    assert view.value == ["work", "plan"]  # the match with the focus, and its folder; not the hidden song
    view.set_search("")
    assert view.selection == ["song"]


def test_keys_do_not_act_on_an_item_that_a_search_hides(tk_root: tk.Tk) -> None:
    view = files(tk_root)
    activated: list[int] = []
    view.on_activate = activated.append
    view.select(0)
    view.matches_only = True
    view.set_search("zzz")
    view.canvas.focus_force()
    view.canvas.event_generate("<Key>", keysym="Return")
    assert activated == [] and view.cursor == -1


def test_the_wheel_over_a_highlight_scrolls_one_step_at_a_time(tk_root: tk.Tk) -> None:
    view = shown(tk_root, DataTree(tk_root, nodes=[{"text": f"row {n}"} for n in range(200)]))
    view.set_search("row")
    tk_root.update()
    view.tree.event_generate("<Button-5>", x=40, y=40)
    tk_root.update()
    step = view.tree.yview()[0]
    view.tree.yview_moveto(0)
    tk_root.update()
    label = next(w for w in view.tree.winfo_children() if isinstance(w, tk.Label) and w.winfo_ismapped())
    for time in (100, 150):
        label.event_generate("<Button-5>", x=2, y=2, time=time)
        tk_root.update()
    assert step > 0 and view.tree.yview()[0] == pytest.approx(2 * step)


# -- the highlight on a chosen row


def ratio(widget: tk.Misc, first: str, second: str) -> float:
    def light(colour: str) -> float:
        parts = [value / 65535 for value in widget.winfo_rgb(colour)]
        parts = [part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    low, high = sorted((light(first), light(second)))
    return (high + 0.05) / (low + 0.05)


def highlight(view: Any) -> tuple[str, str]:
    """The background and text colour of the first highlight."""
    if isinstance(view, DataTree):
        label = next(label for label in view._highlights.labels if label.winfo_manager())
        return str(label.cget("background")), str(label.cget("foreground"))
    canvas = view.view if isinstance(view, TreeTable) else view.canvas
    fills = {canvas.type(item): canvas.itemcget(item, "fill") for item in canvas.find_withtag("match")}
    return fills["rectangle"], fills["text"]


def one_row(root: tk.Tk, kind: str) -> Any:
    if kind == "list":
        return shown(root, ListView(root, items=["my report"]))
    if kind == "data":
        view = DataTree(root, columns=["k"])
        view.add("", "my report")
    else:
        view = TreeTable(root, columns=["k"])
        view.add("", ["my report"])
    return shown(root, view)


@pytest.mark.parametrize("kind", ["list", "data", "table"])
@pytest.mark.parametrize("appearance", [
    {"mode": "light", "contrast": "high"}, {"mode": "dark", "contrast": "high"}, {"style": "win95"},
])
def test_the_highlight_stands_out_on_a_chosen_row_filled_with_the_accent(tk_root: tk.Tk, kind: str, appearance: dict) -> None:
    theme.attach(tk_root, appearance)
    view = one_row(tk_root, kind)
    keys = view.view if kind == "table" else view.canvas if kind == "list" else view.tree
    keys.focus_force()
    tk_root.update()
    view.set_search("rep")
    view.find_next()
    tk_root.update()
    accent = look.colours(view)["accent"]
    back, ink = highlight(view)
    assert ratio(view, back, accent) >= 3, (back, accent)
    assert ratio(view, back, ink) >= (7 if appearance.get("contrast") else 4.5)


def test_the_highlight_on_other_rows_and_in_normal_contrast_is_as_before() -> None:
    palette = {"warning": "#a15c00", "surface": "#ffffff", "accent": "#000080", "accent_text": "#ffffff"}
    assert textsearch.colours(palette) == textsearch.colours(palette, "#eeeeff") == ("#a15c00", "#ffffff")
    assert textsearch.colours(palette, "#000080") == ("#ffffff", "#000080")


# -- what a user collapsed stays collapsed


def only_matches(view: Any) -> Any:
    view.matches_only = True
    view.set_search("report")
    view.update()
    return view


def collapse(view: Any, iid: str) -> None:
    view.collapse(iid) if isinstance(view, TreeTable) else view.expand(iid, False)


def rename(view: Any, iid: str, text: str) -> None:
    view.update_node(iid, [text]) if isinstance(view, TreeTable) else view.set_text(iid, text)


def add(view: Any, parent: str, text: str, iid: str, **options: Any) -> None:
    view.add(parent, [text] if isinstance(view, TreeTable) else text, iid=iid, **options)


@pytest.mark.parametrize("make", TREES)
def test_a_collapsed_branch_stays_collapsed_when_the_data_change(tk_root: tk.Tk, make: Any) -> None:
    view = only_matches(make(tk_root))
    assert {"docs", "work"} <= opened(view)
    collapse(view, "docs")
    rename(view, "song", "other.mp3")
    view.update()
    assert "docs" not in opened(view)
    add(view, "", "Box", "box")  # a branch that is new among the matches opens
    add(view, "box", "report 2", "r2")
    view.update()
    box_open = view.is_open("box") if isinstance(view, TreeTable) else bool(view.tree.getboolean(view.tree.item("box", "open")))
    assert "docs" not in opened(view) and box_open and view.match_count == 3
    view.set_search("")
    assert opened(view) == {"music"}  # what was open before the search


@pytest.mark.parametrize("make", TREES)
def test_a_new_search_opens_a_collapsed_branch_again(tk_root: tk.Tk, make: Any) -> None:
    view = only_matches(make(tk_root))
    collapse(view, "docs")
    view.set_search("repor")
    assert "docs" in opened(view)
    collapse(view, "docs")
    view.matches_only = True
    assert "docs" in opened(view)
    view.matches_only = False
    assert opened(view) == {"music"}


@pytest.mark.parametrize("make", TREES)
def test_new_nodes_with_old_ids_do_not_get_the_old_open_state(tk_root: tk.Tk, make: Any) -> None:
    view = only_matches(make(tk_root))
    view.clear()
    add(view, "", "Documents", "docs", open=True)
    add(view, "docs", "report", "cv")
    view.update()
    view.set_search("")
    assert opened(view) == {"docs"}
    view.set_search("report")
    view.update()
    view.remove("docs") if isinstance(view, TreeTable) else view.delete("docs")
    add(view, "", "Documents", "docs", open=True)
    add(view, "docs", "report", "cv")
    view.update()
    view.set_search("")
    assert opened(view) == {"docs"}


def test_a_model_change_keeps_what_was_open_before_the_search(tk_root: tk.Tk) -> None:
    source = model.TableModel(
        [{"key": "id"}, {"key": "parent"}, {"key": "name"}],
        [("a", None, "Documents"), ("b", "a", "Work"), ("c", "b", "report")],
    )
    view = shown(tk_root, DataTree(tk_root, model=source))
    for iid in ("a", "b"):
        view.expand(iid, False)
    only_matches(view)
    view.expand("b", False)
    source.set_value(2, "name", "report 2")
    view.update()
    assert bool(view.tree.getboolean(view.tree.item("a", "open"))) and not view.tree.getboolean(view.tree.item("b", "open"))
    view.set_search("")
    assert not view.tree.getboolean(view.tree.item("a", "open")) and not view.tree.getboolean(view.tree.item("b", "open"))


# -- the search reads what is drawn


@pytest.mark.parametrize("kind", ["list", "data", "table"])
def test_text_on_two_lines_is_found_as_it_is_drawn(tk_root: tk.Tk, kind: str) -> None:
    if kind == "list":
        view = shown(tk_root, ListView(tk_root, items=["red\nblue"]))
    elif kind == "data":
        view = DataTree(tk_root, columns=["k"])
        view.add("", "red\nblue", {"k": "green\r\ngrey"})
        shown(tk_root, view)
    else:
        view = TreeTable(tk_root, columns=["k", "v"])
        view.add("", ["red\nblue", "green\r\ngrey"])
        shown(tk_root, view)
    assert view.set_search("red blue") == 1
    tk_root.update()
    assert highlight(view)
    if kind != "list":
        assert view.set_search("green grey") == 1
    if kind == "data":
        iid = view.tree.get_children()[0]
        assert view.tree.item(iid, "text") == "red blue" and view.get(iid)["text"] == "red\nblue"


# -- depth


def test_a_search_in_a_very_deep_tree(tk_root: tk.Tk) -> None:
    view = DataTree(tk_root, columns=["k"])
    above = ""
    for level in range(1200):
        above = view.add(above, f"n{level}")
    assert view.set_search("n119") == 11
    view.matches_only = True
    assert view.find_next() == 1
    view.delete(view.child_ids()[0])
    assert view.match_count == 0
