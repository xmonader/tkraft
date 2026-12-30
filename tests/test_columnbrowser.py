"""ColumnBrowser: opening folders, the keys, slow and failing functions, widths, sideways scrolling and the preview."""

from __future__ import annotations

import gc
import threading
import time
import tkinter as tk
import weakref
from tkinter import ttk
from typing import Any

import pytest

from driving import wait_for
from tkraft import theme
from tkraft.columnbrowser import MAX_DEPTH, ColumnBrowser

TREE = [
    {"text": "Documents", "children": [
        {"text": "Taxes", "children": [{"text": "2030.pdf"}, {"text": "2031.pdf"}]},
        {"text": "letter.txt"},
    ]},
    {"text": "Music", "children": []},
    {"text": "Pictures", "children": [{"text": "cat.jpg"}]},
    {"text": "todo.txt"},
]


def show(root: tk.Tk, items: Any = TREE, size: tuple[int, int] = (700, 300), **options: Any) -> ColumnBrowser:
    root.deiconify()
    root.geometry("900x500")
    browser = ColumnBrowser(root, items, **options)
    browser.place(x=0, y=0, width=size[0], height=size[1])
    root.update()
    browser.focus_force()
    root.update()
    return browser


def key(root: tk.Tk, browser: ColumnBrowser, sequence: str, **more: Any) -> None:
    browser.event_generate(sequence, **more)
    root.update()


def click(root: tk.Tk, browser: ColumnBrowser, depth: int, index: int, sequence: str = "<Button-1>", **more: Any) -> None:
    left, top, right, bottom = browser.row_area(depth, index)
    browser.column_widget(depth).event_generate(sequence, x=(left + right) // 2, y=(top + bottom) // 2, **more)
    root.update()


def texts(browser: ColumnBrowser, depth: int) -> list[str]:
    canvas = browser.column_widget(depth)
    return [canvas.itemcget(item, "text") for item in canvas.find_withtag("text")]


def note(browser: ColumnBrowser, depth: int) -> str:
    canvas = browser.column_widget(depth)
    return " ".join(canvas.itemcget(item, "text") for item in canvas.find_withtag("note"))


def test_choosing_a_folder_opens_it_beside_and_a_leaf_closes_what_was_open(tk_root: tk.Tk) -> None:
    changes: list[list[Any]] = []
    browser = show(tk_root)
    browser.on_change = changes.append
    assert browser.column_count == 1 and texts(browser, 0) == ["Documents", "Music", "Pictures", "todo.txt"]
    click(tk_root, browser, 0, 0)
    click(tk_root, browser, 1, 0)
    assert browser.column_count == 3 and texts(browser, 2) == ["2030.pdf", "2031.pdf"]
    click(tk_root, browser, 2, 1)
    assert browser.value == ["Documents", "Taxes", "2031.pdf"] and browser.selected == {"text": "2031.pdf"}
    click(tk_root, browser, 0, 1)
    assert browser.column_count == 2 and note(browser, 1) == "Empty folder"
    click(tk_root, browser, 0, 3)
    assert browser.column_count == 1 and browser.value == ["todo.txt"]
    assert changes[-2:] == [["Music"], ["todo.txt"]]


def test_choosing_the_same_folder_again_drops_the_columns_beyond_the_next(tk_root: tk.Tk) -> None:
    browser = show(tk_root)
    browser.value = ["Documents", "Taxes", "2030.pdf"]
    tk_root.update()
    click(tk_root, browser, 0, 0)
    assert browser.value == ["Documents"] and browser.column_count == 2 and browser.active == 0


def test_the_arrows_go_in_and_out_and_typing_finds(tk_root: tk.Tk) -> None:
    opened: list[str] = []
    browser = show(tk_root)
    browser.on_activate = lambda node: opened.append(node["text"])
    key(tk_root, browser, "<Down>")
    assert browser.value == ["Documents"] and browser.column_count == 2 and browser.active == 0
    key(tk_root, browser, "<Right>")
    assert browser.value == ["Documents", "Taxes"] and browser.active == 1
    key(tk_root, browser, "<Down>")
    assert browser.value == ["Documents", "letter.txt"]
    key(tk_root, browser, "<Return>")
    assert opened == ["letter.txt"]
    key(tk_root, browser, "<Up>")
    key(tk_root, browser, "<Return>")
    assert browser.value == ["Documents", "Taxes", "2030.pdf"] and browser.active == 2
    key(tk_root, browser, "<End>")
    assert browser.value[-1] == "2031.pdf"
    key(tk_root, browser, "<Left>")
    assert browser.value == ["Documents", "Taxes"] and browser.active == 1 and browser.column_count == 3
    key(tk_root, browser, "<Left>")
    assert browser.value == ["Documents"] and browser.active == 0 and browser.column_count == 2
    key(tk_root, browser, "<Left>")
    assert browser.value == ["Documents"]
    key(tk_root, browser, "<KeyPress>", keysym="p", time=9000)
    assert browser.value == ["Pictures"]
    key(tk_root, browser, "<KeyPress>", keysym="t", time=20000)
    key(tk_root, browser, "<KeyPress>", keysym="o", time=20100)
    assert browser.value == ["todo.txt"]
    key(tk_root, browser, "<Home>")
    assert browser.value == ["Documents"]


def test_a_double_click_activates_a_leaf_and_not_a_folder(tk_root: tk.Tk) -> None:
    opened: list[str] = []
    browser = show(tk_root)
    browser.on_activate = lambda node: opened.append(node["text"])
    for index, when in ((0, 1000), (3, 5000)):
        click(tk_root, browser, 0, index, time=when)
        click(tk_root, browser, 0, index, time=when + 60)
    assert opened == ["todo.txt"]


def test_the_function_runs_off_the_tk_thread_and_its_answer_is_shown(tk_root: tk.Tk) -> None:
    threads: list[threading.Thread] = []

    def children(node: Any) -> list[dict[str, Any]]:
        threads.append(threading.current_thread())
        if node is None:
            return [{"text": "usr", "id": "/usr", "folder": True}, {"text": "etc", "id": "/etc", "folder": True}]
        return [{"text": f"file in {node['id']}"}]

    browser = show(tk_root, None, children=children)
    wait_for(tk_root, lambda: not browser.loading)
    click(tk_root, browser, 0, 0)
    wait_for(tk_root, lambda: not browser.loading)
    assert texts(browser, 1) == ["file in /usr"] and browser.value == ["/usr"]
    assert threads and threading.main_thread() not in threads


def test_an_answer_that_comes_after_the_choice_moved_on_is_dropped(tk_root: tk.Tk) -> None:
    gate = threading.Event()
    answered: list[str] = []

    def children(node: Any) -> list[dict[str, Any]]:
        if node is None:
            return [{"text": "slow", "folder": True}, {"text": "fast", "folder": True}]
        if node["text"] == "slow":
            gate.wait(10)
        answered.append(node["text"])
        return [{"text": f"in {node['text']}"}]

    browser = show(tk_root, None, children=children)
    wait_for(tk_root, lambda: not browser.loading)
    click(tk_root, browser, 0, 0)
    wait_for(tk_root, lambda: note(browser, 1) == "Loading\u2026")
    click(tk_root, browser, 0, 1)
    wait_for(tk_root, lambda: texts(browser, 1) == ["in fast"])
    gate.set()
    wait_for(tk_root, lambda: not any(task.running for task in browser._tasks))
    assert answered == ["fast", "slow"] and texts(browser, 1) == ["in fast"] and browser.value == ["fast"]


def test_calls_that_hang_leave_room_for_the_next_and_the_newest_wins(tk_root: tk.Tk) -> None:
    gate = threading.Event()
    asked: list[str] = []

    def children(node: Any) -> list[dict[str, Any]]:
        if node is None:
            return [{"text": f"f{n}", "folder": True} for n in range(8)]
        asked.append(node["text"])
        gate.wait(10)
        return [{"text": f"in {node['text']}"}]

    browser = show(tk_root, None, children=children)
    wait_for(tk_root, lambda: not browser.loading)
    for index in range(8):
        click(tk_root, browser, 0, index, time=1000 * index + 1000)
    assert len(browser._tasks) == 4
    gate.set()
    wait_for(tk_root, lambda: texts(browser, 1) == ["in f7"])
    wait_for(tk_root, lambda: not any(task.running for task in browser._tasks))
    assert len(asked) == 5 and asked[-1] == "f7"  # the ones in between were never asked


def test_right_while_loading_goes_in_when_the_answer_is_there(tk_root: tk.Tk) -> None:
    gate = threading.Event()

    def children(node: Any) -> list[dict[str, Any]]:
        if node is None:
            return [{"text": "a", "folder": True}]
        gate.wait(10)
        return [{"text": "b"}]

    browser = show(tk_root, None, children=children)
    wait_for(tk_root, lambda: not browser.loading)
    key(tk_root, browser, "<Down>")
    key(tk_root, browser, "<Right>")
    assert browser.active == 1 and browser.value == ["a"]
    gate.set()
    wait_for(tk_root, lambda: browser.value == ["a", "b"])


def test_an_error_is_shown_in_the_column_and_asking_again_works(tk_root: tk.Tk) -> None:
    fails = [True]

    def children(node: Any) -> list[dict[str, Any]]:
        if node is None:
            return [{"text": "locked", "folder": True}, {"text": "odd", "folder": True}]
        if node["text"] == "odd":
            return [{"name": "no text"}]
        if fails[0]:
            raise PermissionError("not allowed")
        return [{"text": "key"}]

    browser = show(tk_root, None, children=children)
    wait_for(tk_root, lambda: not browser.loading)
    click(tk_root, browser, 0, 0)
    wait_for(tk_root, lambda: not browser.loading)
    assert browser.status_of(1) == "error" and "not allowed" in note(browser, 1) and "not allowed" in browser.error
    fails[0] = False
    click(tk_root, browser, 0, 0, time=5000)  # choosing it again asks again
    wait_for(tk_root, lambda: texts(browser, 1) == ["key"])
    click(tk_root, browser, 0, 1)
    wait_for(tk_root, lambda: not browser.loading)
    assert browser.status_of(1) == "error" and "A node is a dict with a text" in note(browser, 1)


def test_setting_the_value_opens_the_path_as_it_loads(tk_root: tk.Tk) -> None:
    def children(node: Any) -> list[dict[str, Any]]:
        depth = 0 if node is None else node["id"] + 1
        return [{"text": f"level {depth}", "id": depth, "folder": depth < 3}]

    browser = show(tk_root, None, children=children)
    browser.value = [0, 1, 2, 3]
    wait_for(tk_root, lambda: browser.value == [0, 1, 2, 3])
    browser.value = [0, 1]
    assert browser.value == [0, 1]
    browser.value = [0, "nothing", 2]
    assert browser.value == [0]
    browser.value = None
    assert browser.value == [] and browser.column_count == 1


def test_reload_keeps_the_choice_in_the_column(tk_root: tk.Tk) -> None:
    entries = [{"text": "a"}, {"text": "b"}]
    browser = show(tk_root, None, children=lambda node: list(entries))
    wait_for(tk_root, lambda: not browser.loading)
    click(tk_root, browser, 0, 1)
    entries.insert(0, {"text": "new"})
    browser.reload()
    wait_for(tk_root, lambda: browser.value == ["b"] and texts(browser, 0) == ["new", "a", "b"])


def test_flat_nodes_with_parents_and_the_refused_data(tk_root: tk.Tk) -> None:
    flat = [{"id": "f", "text": "Fruit"}, {"id": "a", "parent": "f", "text": "Apple"}, {"id": "v", "parent": "", "text": "Veg", "folder": True}]
    browser = show(tk_root, flat)
    assert texts(browser, 0) == ["Fruit", "Veg"]
    click(tk_root, browser, 0, 0)
    assert texts(browser, 1) == ["Apple"] and browser.value == ["f"]
    assert "children" not in flat[0]  # the program's dicts are left alone
    for bad, message in (([{"id": "a", "parent": "nope", "text": "A"}], "unknown parent"),
                         ([{"id": "a", "parent": "b", "text": "A"}, {"id": "b", "parent": "a", "text": "B"}], "cycle"),
                         ([{"id": 1, "text": "A"}, {"id": 1, "text": "B"}], "Two nodes"),
                         ([{"name": "A"}], "a dict with a text"), ([{"text": "A", "icon": "nope"}], "icon"), ("abc", "list of nodes")):
        with pytest.raises(ValueError, match=message):
            browser.items = bad
    assert texts(browser, 0) == ["Fruit", "Veg"]  # refused items change nothing
    browser.items = []
    tk_root.update()
    assert note(browser, 0) == "Empty folder" and browser.value == []
    key(tk_root, browser, "<Down>")
    key(tk_root, browser, "<Right>")
    assert browser.value == []


def test_refused_arguments(tk_root: tk.Tk) -> None:
    for options in ({"column_width": 10}, {"column_width": 2.5}, {"state": "off"}, {"children": 3}, {"preview": "no"}):
        with pytest.raises(ValueError):
            ColumnBrowser(tk_root, **options)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="colour"):
        ColumnBrowser(tk_root, colour="red")
    browser = ColumnBrowser(tk_root, TREE)
    with pytest.raises(ValueError):
        browser.value = "Documents"
    with pytest.raises(ValueError):
        browser.value = ["x"] * (MAX_DEPTH + 1)
    with pytest.raises(ValueError):
        browser.items_of(1)


def test_a_folder_that_holds_itself_stops_at_the_deepest_column(tk_root: tk.Tk) -> None:
    loop: dict[str, Any] = {"text": "again"}
    loop["children"] = [loop]
    browser = show(tk_root, [loop])
    browser.value = ["again"] * MAX_DEPTH
    tk_root.update()
    assert len(browser.value) == MAX_DEPTH
    assert browser.column_count == MAX_DEPTH + 1 and browser.status_of(MAX_DEPTH) == "error"


def test_a_folder_of_a_hundred_thousand_draws_only_what_shows(tk_root: tk.Tk) -> None:
    browser = show(tk_root, [{"text": f"file {n}"} for n in range(100_000)])
    key(tk_root, browser, "<End>")
    canvas = browser.column_widget(0)
    assert browser.value == ["file 99999"] and "file 99999" in texts(browser, 0) and len(canvas.find_all()) < 100
    for _ in range(3):
        canvas.event_generate("<Button-4>")
    tk_root.update()
    assert "file 99999" not in texts(browser, 0)


def test_columns_are_resized_by_the_line_beside_them_and_by_keys(tk_root: tk.Tk) -> None:
    browser = show(tk_root, column_width=200)
    click(tk_root, browser, 0, 0)
    grip = browser.column_widget(0).master.winfo_children()[0]
    grip.event_generate("<ButtonPress-1>", rootx=500, x=1)
    grip.event_generate("<B1-Motion>", rootx=560, x=1)
    tk_root.update()
    assert browser.column_widths == [260, 200]
    assert browser.column_widget(1).master.winfo_x() == 260
    grip.event_generate("<B1-Motion>", rootx=-5000, x=1)
    tk_root.update()
    assert browser.column_widths[0] == 80
    key(tk_root, browser, "<Control-Shift-Right>")
    assert browser.column_widths[0] == 96


def test_the_active_column_is_kept_in_view_sideways(tk_root: tk.Tk) -> None:
    node: dict[str, Any] = {"text": "d5", "children": [{"text": "leaf"}]}
    for level in range(4, -1, -1):
        node = {"text": f"d{level}", "children": [node]}
    browser = show(tk_root, [node], size=(450, 300), column_width=200)

    def seen(depth: int) -> bool:
        frame = browser.column_widget(depth).master
        return bool(frame.winfo_ismapped()) and frame.winfo_x() >= 0 and frame.winfo_x() + frame.winfo_width() <= browser.viewport.winfo_width()

    key(tk_root, browser, "<Down>")
    for depth in range(1, 6):
        key(tk_root, browser, "<Right>")
        assert browser.active == depth and seen(depth) and seen(depth + 1), depth
    assert browser.hbar.winfo_ismapped() and not browser.column_widget(0).master.winfo_ismapped()
    for depth in range(4, -1, -1):
        key(tk_root, browser, "<Left>")
        assert browser.active == depth and seen(depth), depth
    browser.value = ["d0", "d1", "d2", "d3"]
    tk_root.update()
    frame = browser.column_widget(3).master
    before = frame.winfo_x()
    browser.column_widget(3).event_generate("<Button-4>", state=0x1)
    tk_root.update()
    assert frame.winfo_x() > before
    browser.hbar.tk.call(browser.hbar.cget("command"), "moveto", "0")
    tk_root.update()
    assert browser.column_widget(0).master.winfo_x() == 0


def test_the_preview_is_built_for_a_leaf_and_removed_for_a_folder(tk_root: tk.Tk) -> None:
    shown: list[str] = []

    def preview(frame: tk.Frame, node: Any) -> None:
        shown.append(node["text"])
        ttk.Entry(frame).pack()

    browser = show(tk_root, preview=preview)
    click(tk_root, browser, 0, 3)
    assert shown == ["todo.txt"] and browser.preview_frame.winfo_ismapped()
    assert browser.preview_frame.winfo_x() == browser.column_widths[0]
    assert browser.preview_frame.winfo_width() == browser.viewport.winfo_width() - browser.column_widths[0]
    entry = browser._preview_body.winfo_children()[0]  # type: ignore[union-attr]
    entry.focus_force()
    tk_root.update()
    click(tk_root, browser, 0, 0)
    assert not browser.preview_frame.winfo_ismapped() and not entry.winfo_exists() and tk_root.focus_get() is browser


def test_an_error_in_the_preview_is_reported(tk_root: tk.Tk) -> None:
    reported: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: reported.append(error)  # type: ignore[method-assign]

    def preview(_frame: tk.Frame, _node: Any) -> None:
        raise OSError("unreadable")

    browser = show(tk_root, preview=preview)
    click(tk_root, browser, 0, 3)
    assert [str(error) for error in reported] == ["unreadable"]
    assert browser._preview_body.winfo_children()[0].cget("text") == "No preview"  # type: ignore[union-attr]


def test_disabled_ignores_the_mouse_and_the_keys_and_greys_the_preview(tk_root: tk.Tk) -> None:
    browser = show(tk_root, preview=lambda frame, node: ttk.Button(frame, text="Open").pack())
    click(tk_root, browser, 0, 3)
    browser.configure(state="disabled")
    tk_root.update()
    button = lambda: browser._preview_body.winfo_children()[0]  # type: ignore[union-attr]  # noqa: E731
    assert button().instate(["disabled"]) and str(browser.cget("takefocus")) == "0"
    click(tk_root, browser, 0, 0)
    key(tk_root, browser, "<Down>")
    assert browser.value == ["todo.txt"]
    browser.configure(state="normal")
    tk_root.update()
    assert not button().instate(["disabled"])


def test_the_chosen_row_and_the_theme(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    browser = show(tk_root)
    click(tk_root, browser, 0, 0)
    canvas = browser.column_widget(0)
    assert len(canvas.find_withtag("chosen")) == 1 and len(canvas.find_withtag("ring")) == 1
    assert len(browser.column_widget(1).find_withtag("ring")) == 0
    light = canvas.cget("background")
    attached.set_mode("dark")
    tk_root.update()
    assert canvas.cget("background") != light
    for style in ("win95", "beos"):
        attached.set_style(style)
        tk_root.update()
        assert len(canvas.find_withtag("chosen")) == 1
    tk_root.focus_force()
    tk_root.update()
    assert len(canvas.find_withtag("ring")) == 0


def test_destroying_it_while_it_loads_leaves_nothing_behind(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root)
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign]
    gate, done = threading.Event(), threading.Event()

    def children(node: Any) -> list[dict[str, Any]]:
        gate.wait(10)
        done.set()
        return [{"text": "late"}]

    tk_root.update()
    listeners = len(attached._listeners)
    browser = show(tk_root, None, children=children)
    browser.destroy()
    gate.set()
    assert done.wait(10)
    deadline = time.monotonic() + 0.3
    while time.monotonic() < deadline:
        tk_root.update()
    assert errors == [] and len(attached._listeners) == listeners and not tk_root.__dict__.get("_tkrad_jobs")
    gone = weakref.ref(browser)
    del browser
    gc.collect()
    assert gone() is None


@pytest.mark.parametrize("by", ["preview", "changed"])
def test_a_callback_of_the_program_may_close_the_browser(tk_root: tk.Tk, by: str) -> None:
    browser = show(tk_root, preview=(lambda _frame, _node: browser.destroy()) if by == "preview" else None)
    if by == "changed":
        browser.bind("<<Changed>>", lambda _event: browser.destroy(), add="+")
    browser.value = ["Documents", "letter.txt"]
    tk_root.update()
    assert not browser.winfo_exists()


@pytest.mark.parametrize("style", ["modern", "beos", "win95"])
def test_the_labels_of_the_preview_have_the_ground_of_the_preview(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    made: list[ttk.Label] = []

    def preview(frame: tk.Frame, node: Any) -> None:
        for name in ("TLabel", "Title.TLabel"):
            made.append(ttk.Label(frame, text=node["text"], style=name))
            made[-1].pack()

    browser = show(tk_root, preview=preview)
    browser.value = ["todo.txt"]
    tk_root.update()
    for label in made:
        ground = ttk.Style(tk_root).lookup(str(label.cget("style")) or "TLabel", "background")
        assert ground == browser.preview_frame.cget("background") == label.master.cget("background")
