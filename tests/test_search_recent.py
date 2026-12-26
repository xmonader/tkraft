"""SearchBox: the recent searches."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Iterator

import pytest

from tkraft import theme
from tkraft.search import SearchBox

CLEAR = "Clear recent searches"


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("500x500+0+0")
    tk_root.update()
    yield tk_root
    assert errors == []


def make(screen: tk.Tk, **options: object) -> tuple[SearchBox, list[str]]:
    box = SearchBox(screen, **options)  # type: ignore[arg-type]
    box.pack(fill="x", padx=10, pady=10)
    searched: list[str] = []
    box.on_search = searched.append
    screen.update()
    return box, searched


def key(box: SearchBox, keysym: str) -> None:
    box.entry.focus_force()
    box.update()
    box.entry.event_generate("<KeyPress>", keysym=keysym)
    box.update()


def search(box: SearchBox, text: str) -> None:
    box.value = text
    key(box, "Return")


def rows(box: SearchBox) -> list[str]:
    return box._list.rows if box.is_open else []


def test_the_newest_is_first_without_duplicates_and_within_the_length(screen: tk.Tk) -> None:
    box, _ = make(screen, max_recent=3)
    for text in ("oslo", "lyon", "  Oslo ", "", "leeds", "porto"):
        search(box, text)
    assert box.recent == ["porto", "leeds", "Oslo"]


def test_down_shows_the_list_and_enter_searches_the_chosen_one(screen: tk.Tk) -> None:
    box, searched = make(screen, max_recent=5, recent=["oslo", "lyon"])
    key(box, "Down")
    assert rows(box) == ["oslo", "lyon", CLEAR]
    key(box, "Down")
    key(box, "Down")
    key(box, "Up")
    key(box, "Down")
    key(box, "Return")
    assert not box.is_open and box.value == "lyon" and searched == ["lyon"] and box.recent == ["lyon", "oslo"]


def test_the_magnifier_shows_and_hides_the_list_and_a_click_chooses(screen: tk.Tk) -> None:
    box, searched = make(screen, max_recent=5, recent=["oslo", "lyon"])
    box.icon.event_generate("<Button-1>")
    screen.update()
    assert box.is_open
    listed = box._list
    listed.event_generate("<ButtonPress-1>", x=20, y=listed.row_height + listed.row_height // 2)
    listed.event_generate("<ButtonRelease-1>", x=20, y=listed.row_height + listed.row_height // 2)
    screen.update()
    assert searched == ["lyon"] and not box.is_open
    box.icon.event_generate("<Button-1>")
    screen.update()
    box.icon.event_generate("<Button-1>")
    screen.update()
    assert not box.is_open


def test_the_user_can_clear_the_list_with_the_keyboard(screen: tk.Tk) -> None:
    box, searched = make(screen, max_recent=5, recent=["oslo"])
    key(box, "Down")
    key(box, "Down")
    key(box, "Down")
    key(box, "Return")
    assert box.recent == [] and not box.is_open and searched == []
    key(box, "Down")
    assert not box.is_open  # nothing to show


def test_escape_closes_the_list_and_keeps_the_text_and_typing_closes_it(screen: tk.Tk) -> None:
    box, searched = make(screen, max_recent=5, recent=["oslo"], value="ly")
    key(box, "Down")
    key(box, "Escape")
    assert not box.is_open and box.value == "ly" and searched == []
    key(box, "Down")
    box.value = "lyo"
    screen.update()
    assert not box.is_open


def test_choosing_searches_once_when_searching_on_change(screen: tk.Tk) -> None:
    box, searched = make(screen, max_recent=5, recent=["oslo"], search_on="change", delay=20)
    key(box, "Down")
    key(box, "Down")
    key(box, "Return")
    screen.after(120)
    screen.update()
    assert searched == ["oslo"]


def test_partial_words_of_change_mode_are_not_remembered(screen: tk.Tk) -> None:
    box, searched = make(screen, max_recent=5, search_on="change", delay=0)
    box.value = "os"
    screen.after(30)
    screen.update()
    assert searched == ["os"] and box.recent == []


def test_a_program_reads_and_sets_the_list(screen: tk.Tk) -> None:
    box, _ = make(screen, max_recent=2)
    box.recent = ["a", " A ", "", "b", "c"]
    assert box.recent == ["a", "b"]
    box.recent.append("x")
    assert box.recent == ["a", "b"]
    box.clear_recent()
    assert box.recent == []


def test_it_is_off_by_default(screen: tk.Tk) -> None:
    box, searched = make(screen)
    search(box, "oslo")
    key(box, "Down")
    box.icon.event_generate("<Button-1>")
    screen.update()
    assert box.recent == [] and not box.is_open and searched == ["oslo"]
    with pytest.raises(ValueError, match="max_recent"):
        box.recent = ["a"]


@pytest.mark.parametrize(("options", "message"), [
    ({"max_recent": -1}, "max_recent"), ({"max_recent": 101}, "101"), ({"recent": ["a"]}, "max_recent"),
    ({"max_recent": 3, "recent": "a,b"}, "a,b"), ({"max_recent": 3, "recent": [1]}, "1"),
])
def test_bad_arguments(screen: tk.Tk, options: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        SearchBox(screen, **options)  # type: ignore[arg-type]


def test_disabled_closes_the_list_and_keeps_it_shut(screen: tk.Tk) -> None:
    box, _ = make(screen, max_recent=5, recent=["oslo"])
    key(box, "Down")
    box.configure(state="disabled")
    screen.update()
    assert not box.is_open
    box.icon.event_generate("<Button-1>")
    screen.update()
    assert not box.is_open


def test_it_survives_a_style_change_and_being_destroyed_while_open(screen: tk.Tk) -> None:
    kit = theme.attach(screen)
    box, _ = make(screen, max_recent=20, recent=[f"search {i}" for i in range(20)])
    key(box, "Down")
    for style in theme.STYLES:
        kit.set_style(style)
        screen.update()
    assert box.is_open and len(rows(box)) == 21
    box.destroy()
    screen.update()


@pytest.mark.parametrize("bad", [None, 5])
def test_recent_that_is_no_list_is_a_bad_value(screen: tk.Tk, bad: object) -> None:
    box, _ = make(screen, max_recent=3)
    with pytest.raises(ValueError, match="recent"):
        box.recent = bad  # type: ignore[assignment]


def test_losing_the_focus_closes_the_list(screen: tk.Tk) -> None:
    box, _ = make(screen, max_recent=5, recent=["oslo"])
    other = tk.Entry(screen)
    other.pack(side="bottom")
    key(box, "Down")
    assert box.is_open
    other.focus_force()
    closed = tk.BooleanVar(screen, False)
    screen.after(400, closed.set, True)
    screen.wait_variable(closed)
    assert not box.is_open


@pytest.mark.parametrize("handler", ["on_search", "on_change"])
@pytest.mark.parametrize("how", ["pick", "enter", "clear"])
def test_a_handler_may_destroy_the_box(screen: tk.Tk, handler: str, how: str) -> None:
    box, _ = make(screen, max_recent=5, recent=["oslo"], value="x", search_on="change", delay=5000)
    if how == "enter" and handler == "on_change":
        pytest.skip("Enter changes no text")
    setattr(box, handler, lambda _text: box.destroy())
    if how == "pick":
        key(box, "Down")
        key(box, "Down")
        box.entry.event_generate("<KeyPress>", keysym="Return")
    elif how == "enter":
        box.entry.focus_force()
        box.update()
        box.entry.event_generate("<KeyPress>", keysym="Return")
    else:
        box.clear()
    screen.update()
    assert not box.winfo_exists()
