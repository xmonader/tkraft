"""Document tabs that become windows of their own: detach, attach, dragging, the main window and the styles."""

import json
import tkinter as tk
from collections.abc import Callable, Iterator
from tkinter import ttk
from typing import Any

import pytest

from tkraft import look, overlay, paint, theme
from tkraft.pages import DocumentTabs
from tkraft.window import AppWindow, MenuItem


@pytest.fixture
def window(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    errors: list[object] = []
    tk_root.report_callback_exception = lambda *error: errors.append(error)  # type: ignore[method-assign]
    tk_root.deiconify()
    tk_root.geometry("900x400+20+20")
    tk_root.update()
    yield tk_root
    assert errors == []


def settle(widget: tk.Misc, rounds: int = 8) -> None:
    for _ in range(rounds):
        widget.update_idletasks()
        widget.update()


def text_page(master: tk.Misc, **options: Any) -> tk.Frame:
    page = tk.Frame(master, **options)
    page.editor = tk.Text(page, undo=True, width=10, height=4)  # type: ignore[attr-defined]
    page.editor.pack(fill="both", expand=True)  # type: ignore[attr-defined]
    return page


def tabs(window: tk.Misc, x: int = 0, count: int = 3, name: str = "Doc", **options: Any) -> tuple[DocumentTabs, list[Any]]:
    docs = DocumentTabs(window, **options)
    docs.place(x=x, y=0, width=400, height=300)
    pages = [docs.open_document(text_page, f"{name} {number}") for number in range(count)]
    settle(window)
    return docs, pages


def middle(widget: tk.Misc) -> tuple[int, int]:
    return widget.winfo_rootx() + widget.winfo_width() // 2, widget.winfo_rooty() + widget.winfo_height() // 2


def send(widget: tk.Misc, kind: str, x: int, y: int) -> None:
    widget.event_generate(kind, x=x - widget.winfo_rootx(), y=y - widget.winfo_rooty(), rootx=x, rooty=y)
    settle(widget)


def pull(widget: tk.Misc, *places: tuple[int, int]) -> None:
    """Press in the middle of a widget and move on, without letting go."""
    send(widget, "<ButtonPress-1>", *middle(widget))
    for place in places:
        send(widget, "<B1-Motion>", *place)


def let_go(widget: tk.Misc) -> None:
    send(widget, "<ButtonRelease-1>", *middle(widget))


def label(docs: DocumentTabs, page: tk.Widget) -> tk.Label:
    return docs._label_of(page)


def bar(docs: DocumentTabs, page: tk.Widget) -> Any:
    return docs._windows[page].bar


def is_window(page: tk.Widget) -> bool:
    return page.winfo_toplevel() is page


def outside(docs: DocumentTabs) -> tuple[int, int]:
    return docs.winfo_rootx() + 150, docs.winfo_rooty() + 250


def press_close(window: tk.Misc) -> None:
    """What the close button of a window does."""
    window.tk.eval(window.tk.call("wm", "protocol", window, "WM_DELETE_WINDOW"))


# -- from code ----------------------------------------------------------------------------------------------------------


def test_nothing_is_torn_off_at_first(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    assert docs.windows == [] and docs.documents == docs.pages == pages and not any(is_window(page) for page in pages)


def test_detach_makes_a_window_of_the_same_widget_and_attach_puts_it_back(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    seen: list[Any] = []
    docs.on_detached = lambda one, page: seen.append(("out", one, page))
    docs.on_attached = lambda one, page: seen.append(("in", one, page))
    editor = pages[1].editor
    editor.insert("1.0", "kept")
    editor.mark_set("insert", "1.2")
    docs.detach(pages[1], (100, 120, 300, 200))
    settle(window)
    assert is_window(pages[1]) and pages[1].winfo_ismapped() and window.tk.call("wm", "title", pages[1]) == "Doc 1"
    assert docs.pages == [pages[0], pages[2]] and docs.documents == [pages[0], pages[2], pages[1]]
    assert [(one.page, one.text, one.modified, one.place) for one in docs.windows] == [(pages[1], "Doc 1", False, (100, 120, 300, 200))]
    assert editor.winfo_rooty() >= bar(docs, pages[1]).winfo_rooty() + bar(docs, pages[1]).winfo_height()
    docs.attach(pages[1])
    settle(window)
    assert docs.pages == pages and docs.current is pages[1] and docs.windows == [] and not is_window(pages[1])
    assert pages[1].winfo_ismapped() and pages[1].winfo_width() == docs.body.winfo_width()
    assert editor.get("1.0", "end-1c") == "kept" and editor.index("insert") == "1.2" and pages[1].winfo_children() == [editor]
    editor.edit_undo()
    assert editor.get("1.0", "end-1c") == ""
    assert seen == [("out", docs, pages[1]), ("in", docs, pages[1])]


def test_attach_takes_an_index_and_a_window_returns_to_its_last_place(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    docs.detach(pages[0], (90, 80, 320, 210))
    docs.attach(pages[0], 2)
    assert docs.pages == [pages[1], pages[2], pages[0]]
    docs.attach(pages[0], 0)
    assert docs.pages == pages and docs.current is pages[0], "one that is in the strip moves"
    docs.detach(pages[0])
    settle(window)
    assert docs.windows[0].place == (90, 80, 320, 210)
    docs.detach(pages[0], (10, 20, 330, 220))
    settle(window)
    assert docs.windows[0].place == (10, 20, 330, 220)


def test_the_selected_neighbour_and_an_empty_strip(window: tk.Tk) -> None:
    docs, pages = tabs(window, count=2)
    seen: list[Any] = []
    docs.on_changed = lambda _docs, page: seen.append(page)
    docs.detach(pages[1])
    assert docs.current is pages[0]
    docs.detach(pages[0])
    assert docs.current is None and docs.pages == [] and seen == [pages[0], None]
    docs.attach(pages[0])
    assert docs.current is pages[0]


def test_the_title_and_the_mark_of_unsaved_work_are_on_the_tab_and_on_the_window(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    docs.set_modified(pages[0], True)
    assert label(docs, pages[0]).cget("text") == "* Doc 0" and docs.text(pages[0]) == "Doc 0" and docs.modified(pages[0])
    docs.detach(pages[0])
    assert window.tk.call("wm", "title", pages[0]) == "* Doc 0" and docs.windows[0].modified
    docs.set_text(pages[0], "Letter")
    docs.set_modified(pages[0], False)
    settle(window)
    drawn = bar(docs, pages[0])
    assert window.tk.call("wm", "title", pages[0]) == "Letter"
    assert "Letter" in [drawn.itemcget(item, "text") for item in drawn.find_all() if drawn.type(item) == "text"]
    docs.set_modified(pages[0], True)
    docs.attach(pages[0])
    assert label(docs, pages[0]).cget("text") == "* Letter"


def grid_page(master: tk.Misc) -> tk.Frame:
    page = tk.Frame(master, pady=3)
    page.inner = tk.Text(page, width=5, height=2)  # type: ignore[attr-defined]
    page.inner.grid(row=0, column=0, sticky="nsew")  # type: ignore[attr-defined]
    page.rowconfigure(0, weight=1)
    page.columnconfigure(0, weight=1)
    return page


def place_page(master: tk.Misc) -> tk.LabelFrame:
    page = tk.LabelFrame(master, text="Label")
    page.inner = tk.Text(page, width=5, height=2)  # type: ignore[attr-defined]
    page.inner.place(x=0, y=0, relwidth=1, relheight=1)  # type: ignore[attr-defined]
    return page


@pytest.mark.parametrize("factory", [grid_page, place_page])
def test_the_bar_does_not_cover_a_document_made_with_grid_or_place(window: tk.Tk, factory: Callable[..., Any]) -> None:
    docs, _ = tabs(window, count=1)
    page = docs.open_document(factory, "Grid")
    settle(window)
    before, pady = page.inner.winfo_geometry(), str(page.cget("pady"))
    docs.detach(page, (50, 60, 300, 200))
    settle(window)
    head = bar(docs, page)
    assert head.winfo_ismapped() and page.inner.winfo_rooty() >= head.winfo_rooty() + head.winfo_height()
    docs.attach(page)
    settle(window)
    assert (page.inner.winfo_geometry(), str(page.cget("pady"))) == (before, pady)


def test_an_empty_document_can_be_filled_with_grid_while_it_is_a_window(window: tk.Tk) -> None:
    docs = DocumentTabs(window)
    docs.place(x=0, y=0, width=400, height=300)
    page = docs.open_document(tk.Frame, "Empty")
    docs.detach(page)
    tk.Label(page, text="late").grid(row=0, column=0)
    docs.attach(page)
    settle(window)
    assert page.winfo_ismapped()


# -- what cannot be done ------------------------------------------------------------------------------------------------


def test_a_document_that_tk_cannot_make_a_window_stays_in_its_strip(window: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    docs, pages = tabs(window)
    modern = ttk.Frame(docs)
    docs.add(modern, "ttk")
    settle(window)
    assert docs.can_detach(pages[0]) and not docs.can_detach(modern)
    with pytest.raises(ValueError, match="not with a Frame"):
        docs.detach(modern)
    pull(label(docs, modern), outside(docs))
    assert docs._drag is not None and docs._drag.chip is None
    let_go(label(docs, modern))
    docs._open_menu(modern, 50, 50)
    assert docs.context.items[0].enabled is False
    docs.context.close()
    monkeypatch.setattr(docs, "can_detach", lambda _page: True)  # a platform that refuses what we thought it can
    with pytest.raises(ValueError, match="not manageable"):
        docs.detach(modern)
    docs._tear(modern)
    settle(window)
    assert modern in docs.pages and docs.windows == [] and modern.winfo_children() == []
    docs.select(modern)
    settle(window)
    assert modern.winfo_ismapped()


def test_bad_values_are_refused_and_change_nothing(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    for place in ((1, 2, 3), (1, 2, 0, 5), (1, 2, "3", 4), (True, 2, 3, 4), 7, "1234"):
        with pytest.raises(ValueError, match="place must be"):
            docs.detach(pages[0], place)  # type: ignore[arg-type]
    for index in ("1", 1.5, True):
        with pytest.raises(TypeError, match="index must be"):
            docs.attach(pages[0], index)  # type: ignore[arg-type]
    stranger = tk.Frame(docs)
    with pytest.raises(ValueError, match="not a document"):
        docs.detach(stranger)
    with pytest.raises(ValueError, match="add it first"):
        docs.attach(stranger)
    with pytest.raises(TypeError, match="group must be"):
        DocumentTabs(window, group=3)  # type: ignore[arg-type]
    assert docs.pages == pages and docs.windows == []


def test_a_huge_place_is_brought_onto_the_screen(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    docs.detach(pages[0], (10 ** 7, -10 ** 7, 10 ** 7, 10 ** 7))
    settle(window)
    left, top, width, height = docs.windows[0].place
    assert left < window.winfo_screenwidth() and top == 0 and (width, height) == (window.winfo_screenwidth(), window.winfo_screenheight())
    docs.detach(pages[1], (5000, 4000, 300, 200))
    settle(window)
    left, top, *size = docs.windows[1].place
    assert left < window.winfo_screenwidth() and top < window.winfo_screenheight() and size == [300, 200]


# -- the mouse ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("way", ["down", "up"])
def test_a_tab_dragged_out_of_the_strip_becomes_a_window_at_the_pointer(window: tk.Tk, way: str) -> None:
    window.geometry("+20+200")
    docs, pages = tabs(window)
    settle(window)
    held = label(docs, pages[1])
    x, y = middle(held)
    y += 150 if way == "down" else -100
    pull(held, (x, y))
    assert docs._drag is not None and docs._drag.chip is not None and docs._drag.chip.winfo_ismapped()
    assert docs.windows == [], "not before the button is released"
    chip = docs._drag.chip
    let_go(held)
    assert is_window(pages[1]) and docs.pages == [pages[0], pages[2]] and not chip.winfo_exists()
    left, top, width, height = docs.windows[0].place
    assert left <= x < left + width and top <= y < top + height


def test_the_pressed_tab_is_not_unmapped_by_the_new_layout(window: tk.Tk) -> None:
    """X11 ends the grab of the button with its window: motion outside the program's windows would not arrive any more."""
    docs, pages = tabs(window)
    gone: list[Any] = []
    docs._tabs[pages[0]].bind("<Unmap>", lambda event: gone.append(event))
    held, last = label(docs, pages[0]), docs._tabs[pages[2]]
    pull(held, (last.winfo_rootx() + last.winfo_width() - 3, middle(last)[1]), outside(docs))
    assert docs.pages == [pages[1], pages[2], pages[0]] and gone == []
    assert [tab.winfo_x() for tab in map(docs._tabs.get, docs.pages)] == sorted(tab.winfo_x() for tab in docs._tabs.values())  # type: ignore[union-attr]
    docs._cancel_drag()


@pytest.mark.parametrize("edge", ["below", "above"])
def test_a_drag_within_the_threshold_still_sorts(window: tk.Tk, edge: str) -> None:
    docs, pages = tabs(window)
    held, last = label(docs, pages[0]), docs._tabs[pages[2]]
    x = last.winfo_rootx() + last.winfo_width() - 3
    top = docs.strip.winfo_rooty()
    pull(held, (x, top + docs.strip.winfo_height() + 10 if edge == "below" else top - 10))
    let_go(held)
    assert docs.pages == [pages[1], pages[2], pages[0]] and docs.windows == []


def test_a_tab_brought_back_into_the_strip_stays_there(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    held = label(docs, pages[1])
    pull(held, outside(docs), middle(held))
    assert not docs._drag.chip.winfo_ismapped()  # type: ignore[union-attr]
    let_go(held)
    assert docs.pages == pages and docs.windows == []


def test_the_bar_of_a_window_dropped_on_the_strip_docks_where_the_line_is(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    docs.detach(pages[2], (300, 350, 300, 200))
    settle(window)
    head, second = bar(docs, pages[2]), docs._tabs[pages[1]]
    spot = second.winfo_rootx() + 5, middle(second)[1]
    pull(head, spot)
    assert docs._mark is not None and docs._mark.winfo_ismapped()
    assert abs(docs._mark.winfo_x() - second.winfo_x()) <= docs._mark.winfo_width()
    assert pages[2].winfo_height() <= look.px(window, 40) and pages[2].winfo_rooty() > spot[1], "folded, clear of the line"
    assert docs.windows[0].place == (300, 350, 300, 200), "a session saved now does not hold the folded window"
    let_go(head)
    assert docs.pages == [pages[0], pages[2], pages[1]] and docs._mark is None and docs.windows == []


def test_a_window_dropped_elsewhere_moves_with_the_pointer(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    docs.detach(pages[2], (300, 200, 300, 200))
    settle(window)
    head = bar(docs, pages[2])
    x, y = middle(head)
    pull(head, middle(docs._tabs[pages[0]]), (x + 40, y + 60))
    assert docs._mark is None
    let_go(head)
    assert docs.windows[0].place == (340, 260, 300, 200)


def test_dock_back_and_a_double_click_on_the_bar(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    docs.detach(pages[1])
    settle(window)
    button = bar(docs, pages[1]).button
    button.focus_force()
    button.event_generate("<Return>")
    settle(window)
    assert docs.pages == pages
    docs.detach(pages[1])
    settle(window)
    head = bar(docs, pages[1])
    pull(head)
    let_go(head)
    assert is_window(pages[1]), "one click does nothing"
    pull(head)
    assert docs.pages == pages


def test_escape_cancels_every_kind_of_drag(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    pages[2].editor.focus_force()
    settle(window)
    tags = pages[2].editor.bindtags()
    held, last = label(docs, pages[0]), docs._tabs[pages[2]]

    def escape() -> None:
        window.focus_get().event_generate("<Escape>")  # type: ignore[union-attr]
        settle(window)

    pull(held, (last.winfo_rootx() + last.winfo_width() - 3, middle(last)[1]))
    assert docs.pages[2] is pages[0]
    escape()
    let_go(held)
    assert docs.pages == pages, "sorting"
    held = label(docs, pages[0])
    pull(held, outside(docs))
    escape()
    send(held, "<B1-Motion>", *outside(docs))
    let_go(held)
    assert docs.pages == pages and docs.windows == [] and docs._drag is None, "tearing off"
    docs.detach(pages[0], (300, 300, 300, 200))
    settle(window)
    head = bar(docs, pages[0])
    pull(head, middle(docs._tabs[pages[1]]))
    escape()
    let_go(head)
    assert docs.windows[0].place == (300, 300, 300, 200) and docs._mark is None, "a window"
    assert pages[0].winfo_height() == 200
    assert pages[2].editor.bindtags() == tags


def test_the_user_cannot_tear_off_when_the_program_says_so(window: tk.Tk) -> None:
    docs, pages = tabs(window, tear_off=False)
    held = label(docs, pages[1])
    pull(held, outside(docs))
    let_go(held)
    held.event_generate("<Button-3>")
    settle(window)
    assert docs.windows == [] and not docs.context.is_open
    docs.detach(pages[1])
    assert len(docs.windows) == 1


# -- the menu and the keyboard ------------------------------------------------------------------------------------------


def test_the_menu_of_a_tab_moves_it_to_a_window(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    label(docs, pages[0]).event_generate("<Button-3>", x=3, y=3)
    settle(window)
    assert docs.context.is_open and [item.text for item in docs.context.items if item] == ["Move to new window", "Close"]
    docs.context.close()
    docs.tabs.focus_force()
    settle(window)
    docs.tabs.event_generate("<Shift-F10>")
    settle(window)
    docs.context._levels[0][1].event_generate("<Return>")
    settle(window)
    assert [one.page for one in docs.windows] == [pages[2]], "the selected one, by the keyboard"


def test_the_keyboard_stays_in_the_document(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    pages[2].editor.focus_force()
    settle(window)
    docs.detach(pages[2])
    settle(window)
    assert window.focus_get() is pages[2].editor
    docs.attach(pages[2])
    settle(window)
    assert window.focus_get() is pages[2].editor
    docs.tabs.focus_force()
    settle(window)
    docs.detach(pages[2])
    settle(window)
    assert window.focus_get() is pages[2].editor, "from the strip into the document"


def test_the_shortcuts_of_the_program_work_in_a_window(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    heard: list[str] = []
    window.bind("<Control-s>", lambda _event: heard.append("save"))
    before = pages[2].editor.bindtags()
    docs.detach(pages[2])
    pages[2].editor.focus_force()
    settle(window)
    pages[2].editor.event_generate("<Control-s>")
    assert heard == ["save"]
    docs.attach(pages[2])
    assert pages[2].editor.bindtags() == before
    pages[2].editor.event_generate("<Control-s>")
    assert heard == ["save"] * 2


def test_the_shortcut_of_a_menu_works_in_a_window(window: tk.Tk) -> None:
    app = AppWindow(window, "Notes")
    heard: list[str] = []
    app.menu_bar.add_menu("&File", [MenuItem("Open", lambda: heard.append("open"), shortcut="Ctrl+O")])
    docs, pages = tabs(app.body)
    docs.detach(pages[2])
    pages[2].editor.focus_force()
    settle(window)
    pages[2].editor.event_generate("<Control-o>")
    settle(window)
    assert heard == ["open"] and pages[2].editor.get("1.0", "end-1c") == ""


# -- groups -------------------------------------------------------------------------------------------------------------


def pair(window: tk.Tk) -> tuple[DocumentTabs, list[Any], DocumentTabs, list[Any]]:
    left, first = tabs(window, group="editors")
    right, second = tabs(window, x=450, name="Other", group="editors")
    return left, first, right, second


def test_a_window_dropped_on_other_tabs_of_the_group_moves_there(window: tk.Tk) -> None:
    left, first, right, second = pair(window)
    seen: list[Any] = []
    left.on_detached = lambda one, page: seen.append(("out", one))
    right.on_attached = lambda one, page: seen.append(("in", one))
    left.set_modified(first[0], True)
    first[0].editor.insert("1.0", "kept")
    left.detach(first[0], (300, 350, 300, 200))
    settle(window)
    head = bar(left, first[0])
    pull(head, (right._tabs[second[2]].winfo_rootx() + right._tabs[second[2]].winfo_width() + 20, middle(right.strip)[1]))
    assert right._mark is not None and left._mark is None
    let_go(head)
    assert right.pages == [*second, first[0]] and left.documents == first[1:] and right._mark is None
    assert first[0].winfo_ismapped() and first[0].winfo_rootx() == right.body.winfo_rootx() and first[0].editor.get("1.0", "end-1c") == "kept"
    assert label(right, first[0]).cget("text") == "* Doc 0" and seen == [("out", left), ("in", right)]
    asked: list[Any] = []
    left.on_close = lambda page: asked.append("left")
    right.on_close = lambda page: asked.append("right")
    right.close(first[0])
    assert asked == ["right"] and not first[0].winfo_exists()


def test_a_tab_dragged_from_strip_to_strip(window: tk.Tk) -> None:
    left, first, right, second = pair(window)
    held = label(left, first[2])
    target = right._tabs[second[0]]
    pull(held, (target.winfo_rootx() + 4, middle(target)[1]))
    assert right._mark is not None
    let_go(held)
    assert right.pages == [first[2], *second] and left.pages == first[:2] and left.current is first[1] and first[1].winfo_ismapped()
    left.destroy()
    settle(window)
    assert first[2].winfo_exists() and not first[0].winfo_exists(), "documents go with the tabs that own them"
    right.select(second[0])
    right.select(first[2])
    settle(window)
    assert first[2].winfo_ismapped()


def test_the_menu_moves_a_tab_to_the_next_strip(window: tk.Tk) -> None:
    left, first, right, _ = pair(window)
    right._open_menu(right.pages[0], 50, 50)
    entry = next(item for item in right.context.items if item and item.text == "Move to next tab strip")
    right.context.close()
    moved = right.pages[0]
    entry.command()  # type: ignore[misc]
    assert left.pages == [*first, moved]


def test_other_groups_and_other_windows_are_refused(window: tk.Tk) -> None:
    left, first, right, _ = pair(window)
    right.group = "lists"
    left.detach(first[0], (300, 350, 300, 200))
    settle(window)
    head = bar(left, first[0])
    pull(head, middle(right.strip))
    assert right._mark is None
    let_go(head)
    assert is_window(first[0])
    with pytest.raises(ValueError, match="another group"):
        right.attach(first[0])
    far = tk.Toplevel(window)
    far.geometry("400x300+450+450")
    there, _ = tabs(far, count=1, group="editors")
    with pytest.raises(ValueError, match="page_master"):
        there.attach(first[0])
    head = bar(left, first[0])
    pull(head, middle(there.strip))
    let_go(head)
    assert is_window(first[0]) and there._mark is None and left.windows[0].page is first[0]
    child = tk.Frame(left)
    left.add(child, "Own child")
    right.group = "editors"
    with pytest.raises(ValueError, match="page_master"):
        right.attach(child)
    assert child in left.pages


# -- closing ------------------------------------------------------------------------------------------------------------


def test_the_close_button_of_a_window_asks_like_the_tab(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    answers = [False, True]
    asked: list[Any] = []
    docs.on_close = lambda page: (asked.append(page), answers.pop(0))[1]
    docs.detach(pages[0])
    press_close(pages[0])
    assert is_window(pages[0]) and asked == [pages[0]]
    press_close(pages[0])
    settle(window)
    assert not pages[0].winfo_exists() and docs.documents == pages[1:]


def test_a_document_that_cannot_be_closed_goes_back_to_its_strip(window: tk.Tk) -> None:
    docs, _ = tabs(window, count=1)
    page = docs.open_document(text_page, "Pinned", closable=False)
    docs.detach(page)
    press_close(page)
    assert page in docs.pages and page.winfo_exists()


def test_closing_the_main_window_asks_each_document_and_a_refusal_keeps_it(window: tk.Tk) -> None:
    main = tk.Toplevel(window)
    main.geometry("500x400+10+10")
    done: list[str] = []
    main.protocol("WM_DELETE_WINDOW", lambda: (done.append("program"), main.destroy()))
    docs, pages = tabs(main)
    asked: list[Any] = []
    refused = {pages[1]}
    docs.on_close = lambda page: (asked.append(page), page not in refused)[1]
    docs.detach(pages[0])
    docs.detach(pages[1])
    docs.attach(pages[0])
    docs.detach(pages[0])
    press_close(main)
    assert asked == [pages[1]] and main.winfo_exists() and is_window(pages[0]) and is_window(pages[1]) and done == []
    refused.clear()
    asked.clear()
    press_close(main)
    settle(window)
    assert asked == [pages[1], pages[0]] and done == ["program"]
    assert not main.winfo_exists() and not any(page.winfo_exists() for page in pages)


def test_a_program_that_asks_itself_does_not_ask_twice(window: tk.Tk) -> None:
    main = tk.Toplevel(window)
    app = AppWindow(main, "Notes")
    docs, pages = tabs(app.body)
    asked: list[Any] = []
    app.on_close = docs.may_close_windows
    docs.on_close = lambda page: (asked.append(page), len(asked) > 1)[1]
    docs.detach(pages[0])
    assert app.close() is False and asked == [pages[0]]
    press_close(main)
    assert asked == [pages[0]] * 2 and not main.winfo_exists()


def test_the_windows_hide_with_the_main_window(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    docs.detach(pages[0])
    settle(window)
    window.withdraw()
    settle(window)
    assert not pages[0].winfo_ismapped()
    docs.detach(pages[1])
    docs.select(pages[1])
    settle(window)
    assert not pages[1].winfo_ismapped(), "a session restored before the main window shows"
    window.deiconify()
    settle(window)
    assert pages[0].winfo_ismapped() and pages[1].winfo_ismapped()


# -- a session ----------------------------------------------------------------------------------------------------------


def test_a_session_can_be_saved_and_restored(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    docs.detach(pages[1], (120, 130, 310, 220))
    settle(window)
    saved = json.loads(json.dumps([(one.text, one.place) for one in docs.windows]))
    docs.destroy()
    settle(window)
    again, pages = tabs(window)
    for text, place in saved:
        again.detach(next(page for page in again.pages if again.text(page) == text), place)
    settle(window)
    assert [(one.page, one.place) for one in again.windows] == [(pages[1], (120, 130, 310, 220))]


# -- things that go away ------------------------------------------------------------------------------------------------


def test_the_tabs_can_go_in_the_middle_of_a_drag(window: tk.Tk) -> None:
    left, first, right, _ = pair(window)
    first[1].editor.focus_force()
    left.detach(first[0], (300, 350, 300, 200))
    settle(window)
    pull(bar(left, first[0]), middle(right.strip))
    right.destroy()
    let_go(bar(left, first[0]))
    assert is_window(first[0]) and left.windows[0].place[2:] == (300, 200)
    pull(label(left, first[1]), outside(left))
    chip = left._drag.chip  # type: ignore[union-attr]
    left.destroy()
    settle(window)
    assert not chip.winfo_exists() and not any(page.winfo_exists() for page in first)  # type: ignore[union-attr]
    assert left not in window.__dict__["_tkraft_document_tabs"]


def test_the_whole_program_can_end_in_the_middle_of_a_drag() -> None:
    root = tk.Tk()
    errors: list[object] = []
    root.report_callback_exception = lambda *error: errors.append(error)  # type: ignore[method-assign]
    root.geometry("900x400+20+20")
    left, first, right, _ = pair(root)
    left.detach(first[0], (300, 350, 300, 200))
    left.detach(first[1])
    right.attach(first[2])
    settle(root)
    pull(bar(left, first[0]), middle(right.strip))
    root.destroy()
    assert errors == []


def test_a_second_click_on_close_is_ignored_while_a_question_is_open(window: tk.Tk) -> None:
    main = tk.Toplevel(window)
    docs, pages = tabs(main)
    asked: list[Any] = []

    def ask(page: tk.Widget) -> bool:
        asked.append(page)
        if len(asked) < 5:
            press_close(main)
        return False

    docs.on_close = ask
    docs.detach(pages[0])
    press_close(main)
    assert asked == [pages[0]] and main.winfo_exists()


def test_a_full_strip_and_a_very_long_title(window: tk.Tk) -> None:
    docs, pages = tabs(window, count=30)
    docs.set_text(pages[29], "a long name " * 2000)
    docs.detach(pages[29], (300, 350, 300, 200))
    settle(window)
    head = bar(docs, pages[29])
    pull(head, (docs.tabs.winfo_rootx() + docs.tabs.winfo_width() - 2, middle(docs.strip)[1]))
    shown = [page for page in docs.pages if page not in docs.hidden_tabs()]
    assert docs._mark is not None and 0 <= docs._mark.winfo_x() < docs.tabs.winfo_width()
    let_go(head)
    assert docs.pages.index(pages[29]) == docs.pages.index(shown[-1]) + 1 and pages[29] not in docs.hidden_tabs()
    docs.set_text(pages[29], "")
    docs.detach(pages[29])
    assert window.tk.call("wm", "title", pages[29]) == "Untitled"


def test_a_document_can_go_in_the_middle_of_a_drag(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    held = label(docs, pages[1])
    pull(held, outside(docs))
    docs.close(pages[1])
    settle(window)
    assert docs._drag is None and docs.pages == [pages[0], pages[2]]
    docs.detach(pages[0], (300, 300, 300, 200))
    settle(window)
    pull(bar(docs, pages[0]), middle(docs._tabs[pages[2]]))
    pages[0].destroy()
    settle(window)
    assert docs._drag is None and docs.windows == [] and docs._mark is None and docs.documents == [pages[2]]
    with pytest.raises(ValueError, match="not a document"):
        docs.detach(pages[0])


def test_moving_to_and_fro_leaves_no_bindings_or_commands_behind(window: tk.Tk) -> None:
    docs, pages = tabs(window)

    def round_trip() -> tuple[int, str, str]:
        docs.detach(pages[1])
        settle(window)
        pull(bar(docs, pages[1]), middle(docs._tabs[pages[0]]))
        let_go(bar(docs, pages[1]))
        settle(window)
        return len(window.tk.splitlist(window.tk.call("info", "commands"))), pages[1].bind("<Map>"), pages[1].bind("<FocusIn>")

    round_trip()
    assert round_trip() == round_trip()


# -- the styles ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("style", ["win95", "beos"])
def test_the_bar_is_a_title_of_the_classic_style(window: tk.Tk, monkeypatch: pytest.MonkeyPatch, style: str) -> None:
    theme.attach(window, {"style": style})
    docs, pages = tabs(window)
    docs.detach(pages[2], (300, 350, 300, 200))
    pages[2].editor.focus_force()
    settle(window)
    head, boxes = bar(docs, pages[2]), []
    real = paint.box
    monkeypatch.setattr(paint, "box", lambda *args, **options: (boxes.append((args, options)), real(*args, **options))[1])
    head.redraw()
    head.button.redraw()
    palette = look.colours(head)
    fill, ink = overlay.title_colours(head, palette, True)
    title = next(item for item in head.find_all() if head.type(item) == "text")
    assert head.itemcget(title, "fill") == ink
    raised = [args[4] for args, options in boxes if "raised" in (*args, *options.values())]
    if style == "win95":
        assert head.cget("background") == fill and raised == [palette["window"]], "a grey button on the navy bar"
    else:
        assert head.cget("background") == palette["window"] and raised == [fill, palette["window"]], "a yellow tab, a grey button"
    docs.tabs.focus_force()
    settle(window)
    assert head.lit is False


@pytest.mark.parametrize("style", ["modern", "win95", "beos"])
def test_the_line_has_the_colour_of_the_focus_and_follows_a_change_of_style(window: tk.Tk, style: str) -> None:
    attached = theme.attach(window, {"style": "modern"})
    docs, pages = tabs(window)
    docs.detach(pages[2], (300, 350, 300, 200))
    settle(window)
    head = bar(docs, pages[2])
    pull(head, middle(docs._tabs[pages[0]]))
    attached.set_style(style)
    settle(window)
    assert docs._mark is not None
    assert docs._mark.cget("background") == look.style_colour(docs, "focus", look.colours(docs)["accent"])
    assert head.cget("background") == head.backdrop()
    let_go(head)
    assert docs.windows == []


# -- defects found in review --------------------------------------------------------------------------------------------


def second_window() -> tuple[tk.Tk, tk.Toplevel, DocumentTabs, list[Any]]:
    """An application of its own, which a test may close, with the tabs in its second window."""
    root = tk.Tk()
    second = tk.Toplevel(root)
    second.geometry("500x400+10+10")
    docs, pages = tabs(second)
    return root, second, docs, pages


def test_closing_the_application_asks_the_torn_off_documents_of_a_second_window() -> None:
    root, _, docs, pages = second_window()
    answers = [False, True]
    asked: list[Any] = []
    docs.on_close = lambda page: (asked.append(page), answers.pop(0))[1]
    pages[0].editor.insert("1.0", "unsaved")
    docs.detach(pages[0])
    settle(root)
    press_close(root)
    assert asked == [pages[0]], "asked before anything goes"
    assert is_window(pages[0]) and pages[0].editor.get("1.0", "end-1c") == "unsaved"
    press_close(root)
    assert asked == [pages[0]] * 2 and not look.alive(root)


def test_a_window_further_down_is_asked_through_every_window_above_it() -> None:
    root, second, docs, pages = second_window()
    third = tk.Toplevel(tk.Frame(second))
    deep, inner = tabs(third)
    asked: list[Any] = []
    docs.on_close = deep.on_close = lambda page: (asked.append(page), page is not inner[0])[1]
    docs.detach(pages[0])
    deep.detach(inner[0])
    for window, expected in ((third, [inner[0]]), (second, [pages[0], inner[0]]), (root, [pages[0], inner[0]])):
        asked.clear()
        press_close(window)
        assert asked == expected and is_window(inner[0]) and is_window(pages[0])
    root.destroy()


def test_a_program_whose_first_window_closes_the_second_does_not_ask_twice() -> None:
    root, second, docs, pages = second_window()
    asked: list[Any] = []
    docs.on_close = lambda page: asked.append(page)

    def leave() -> None:
        press_close(second)
        if docs not in root.__dict__["_tkraft_document_tabs"]:
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", leave)
    docs.detach(pages[0])
    press_close(root)
    assert asked == [pages[0]] and not look.alive(root)


@pytest.mark.parametrize("callback", ["on_detached", "on_changed"])
def test_an_error_in_a_callback_of_the_program_is_reported_when_the_user_tears_off(window: tk.Tk, callback: str) -> None:
    docs, pages = tabs(window)
    errors: list[str] = []
    window.report_callback_exception = lambda _kind, error, _trace: errors.append(str(error))  # type: ignore[method-assign]

    def fail(*_args: Any) -> None:
        raise ValueError("bug in the program")

    held = label(docs, pages[2])
    pull(held, outside(docs))
    setattr(docs, callback, fail)
    let_go(held)
    assert errors == ["bug in the program"] and is_window(pages[2])


@pytest.mark.parametrize(("out", "back"), [((1, 2), (1, 2)), ((1, 2), (2, 1)), ((2, 1), (1, 2)), ((2, 1), (2, 1)),
                                           ((0, 1, 2, 3, 4), (3, 0, 4, 2, 1)), ((3, 4), (3, 4)), ((1, 0, 2), (2, 1, 0))])
def test_neighbours_return_to_their_old_order(window: tk.Tk, out: tuple[int, ...], back: tuple[int, ...]) -> None:
    docs, pages = tabs(window, count=5)
    for number in out:
        docs.detach(pages[number])
    for number in back:
        docs.attach(pages[number])
    assert [pages.index(page) for page in docs.pages] == [0, 1, 2, 3, 4]


def test_a_window_returns_beside_its_neighbours_when_the_strip_has_changed(window: tk.Tk) -> None:
    docs, pages = tabs(window, count=5)
    docs.detach(pages[2])
    docs.move(pages[4], 0)
    docs.close(pages[1])
    docs.attach(pages[2])
    assert docs.pages == [pages[4], pages[0], pages[2], pages[3]]


@pytest.mark.parametrize("where", ["strip", "window"])
def test_a_document_is_not_asked_about_again_while_its_question_is_open(window: tk.Tk, where: str) -> None:
    docs, pages = tabs(window)
    asked: list[Any] = []
    answers = [False, True]

    def ask(page: tk.Widget) -> bool:
        asked.append(page)
        if len(asked) == 1:
            assert docs.close(page) is False
            if where == "window":
                press_close(page)
        return answers.pop(0) if answers else False

    docs.on_close = ask
    if where == "window":
        docs.detach(pages[2])
    assert docs.close(pages[2]) is False
    assert len(asked) == 1 and pages[2].winfo_exists()
    assert docs.close(pages[2]) is True, "the next request asks as ever"
    assert len(asked) == 2 and not pages[2].winfo_exists()


def test_the_close_button_is_ignored_while_the_programs_own_quit_asks(window: tk.Tk) -> None:
    main = tk.Toplevel(window)
    docs, pages = tabs(main)
    asked: list[Any] = []

    def ask(page: tk.Widget) -> bool:
        asked.append(page)
        if page is pages[1] and len(asked) < 5:
            press_close(main)
        return page is pages[0]

    docs.on_close = ask
    docs.detach(pages[0])
    docs.detach(pages[1])
    assert docs.may_close_windows() is False
    assert asked == [pages[0], pages[1]] and main.winfo_exists()


def test_an_error_in_on_close_does_not_block_the_next_question(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    docs.on_close = lambda _page: 1 // 0
    with pytest.raises(ZeroDivisionError):
        docs.close(pages[0])
    docs.on_close = None
    assert docs.close(pages[0]) is True
    docs.on_close = lambda _page: 1 // 0
    with pytest.raises(ZeroDivisionError):
        docs.close(pages[1])
    docs.on_close = lambda _page: True
    assert docs.close(pages[1]) is True


def test_a_document_that_the_program_destroys_in_the_strip_leaves_the_books(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    seen: list[Any] = []
    docs.on_changed = lambda _docs, page: seen.append(page)
    pages[2].destroy()
    assert docs.pages == docs.documents == pages[:2] and list(docs._tabs) == pages[:2]
    settle(window)
    assert docs.current is pages[1] and pages[1].winfo_ismapped() and seen == [pages[1]], "a neighbour, as after close"
    docs.select(pages[0])
    pages[1].destroy()
    settle(window)
    assert docs.current is pages[0] and seen == [pages[1], pages[0]], "one that was not selected changes nothing"
    pages[0].destroy()
    settle(window)
    assert docs.current is None and docs.documents == [] and seen[-1] is None
    assert docs.open_document(text_page, "New") is docs.current


@pytest.mark.parametrize("group", ["", "editors"])
def test_the_end_of_the_tabs_is_no_change_of_document(window: tk.Tk, group: str) -> None:
    docs, _ = tabs(window, group=group)
    seen: list[Any] = []
    docs.on_changed = lambda _docs, page: seen.append(page)
    docs.destroy()
    settle(window)
    main = tk.Toplevel(window)
    docs, _ = tabs(main, group=group)
    docs.on_changed = lambda _docs, page: seen.append(page)
    window.tk.call("destroy", main)
    settle(window)
    assert seen == []


def test_a_window_has_its_least_size_again_after_a_drag(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    docs.detach(pages[2], (300, 350, 300, 200))
    settle(window)
    least = window.tk.call("wm", "minsize", pages[2])
    head = bar(docs, pages[2])
    pull(head, middle(docs._tabs[pages[0]]), outside(docs))
    assert window.tk.call("wm", "minsize", pages[2]) != least
    let_go(head)
    assert is_window(pages[2]) and window.tk.call("wm", "minsize", pages[2]) == least


def test_the_main_window_has_the_keyboard_after_a_window_with_it_closes(window: tk.Tk) -> None:
    docs, pages = tabs(window)
    docs.detach(pages[2])
    pages[2].editor.focus_force()
    settle(window)
    docs.close(pages[2])
    settle(window)
    assert window.focus_get() is window
