"""KanbanBoard: what is drawn, dragging, the keys, refusals, limits, folding, lanes, the filter and many cards."""

from __future__ import annotations

import dataclasses
import datetime
import tkinter as tk
from typing import Any

import pytest

from tkraft import kanban, theme
from tkraft.kanban import Card, Column, KanbanBoard, Label, Lane

TODAY = datetime.date(2030, 3, 10)


@pytest.fixture(autouse=True)
def day(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kanban, "today", lambda: TODAY)


def columns() -> list[Column]:
    return [Column("todo", "To do"), Column("doing", "Doing", limit=2), Column("done", "Done")]


def cards() -> list[Card]:
    return [Card(1, "todo", "one"), Card(2, "todo", "two", labels=[("bug", "danger")]), Card(3, "todo", "three"),
            Card(4, "doing", "four", avatar="Ada Lovelace"), Card(5, "done", "five")]


def show(root: tk.Tk, given: Any = None, width: int = 900, height: int = 500, style: str | None = None, mode: str = "light", **options: Any) -> KanbanBoard:
    if style:
        theme.attach(root, {"style": style, "mode": mode})
    root.deiconify()
    root.geometry(f"{width}x{height}+0+0")
    options.setdefault("columns", columns())
    board = KanbanBoard(root, cards=cards() if given is None else given, width=width, height=height, **options)
    board.pack(fill="both", expand=True)
    root.update()
    board.focus_force()
    root.update()
    return board


def send(board: KanbanBoard, sequence: str, x: float = 0, y: float = 0, **more: Any) -> None:
    board.event_generate(sequence, x=round(x), y=round(y), **more)
    board.update()


def middle(board: KanbanBoard, key: Any) -> tuple[int, int]:
    area = board.card_area(key)
    assert area is not None
    return (area[0] + area[2]) // 2, (area[1] + area[3]) // 2


def drag(board: KanbanBoard, key: Any, to: tuple[float, float], drop: bool = True) -> None:
    start = middle(board, key)
    send(board, "<ButtonPress-1>", *start)
    send(board, "<B1-Motion>", start[0] + 9, start[1] + 9)
    send(board, "<B1-Motion>", *to)
    if drop:
        send(board, "<ButtonRelease-1>", *to)


def click(board: KanbanBoard, x: float, y: float) -> None:
    send(board, "<ButtonPress-1>", x, y)
    send(board, "<ButtonRelease-1>", x, y)


def keys(board: KanbanBoard, *sequences: str) -> None:
    for sequence in sequences:
        send(board, sequence)


def ids(board: KanbanBoard, column: str, lane: Any = None) -> list[Any]:
    return [card.id for card in board.cards_in(column, lane)]


def words(board: KanbanBoard, tag: str = "all") -> list[str]:
    return [board.itemcget(item, "text") for item in board.find_withtag(tag) if board.type(item) == "text"]


def above(board: KanbanBoard, key: Any) -> tuple[float, float]:
    area = board.card_area(key)
    assert area is not None
    return (area[0] + area[2]) / 2, area[1] + 4


def test_cards_and_their_parts_are_drawn(tk_root: tk.Tk) -> None:
    board = show(tk_root, [Card(1, "todo", "Title", "Some text", [Label("bug", "danger")], "2030-03-09", "Ada Lovelace", 0.5),
                           Card(2, "todo", "Later", due="2031-01-02", progress=1)])
    found = words(board)
    for expected in ("Title", "Some text", "bug", "Due 9 Mar", "AL", "Due 2 Jan 2031", "To do", "Doing", "0 / 2", "2"):
        assert expected in found, expected
    assert board.find_withtag("danger")  # overdue
    assert len(board.find_withtag("progress")) == 2
    board.update_card(1, progress=1)  # finished work is not overdue
    tk_root.update()
    assert not board.find_withtag("danger")


def test_drag_within_a_column_and_to_another(tk_root: tk.Tk) -> None:
    moved: list[Any] = []
    board = show(tk_root, on_moved=lambda card, column, lane, index: moved.append((card.id, column, index)))
    drag(board, 3, above(board, 1))
    assert ids(board, "todo") == [3, 1, 2]
    drag(board, 3, (middle(board, 2)[0], middle(board, 2)[1] + 40))
    assert ids(board, "todo") == [1, 2, 3]
    drag(board, 2, above(board, 4))
    assert ids(board, "doing") == [2, 4] and board.get_card(2).column == "doing"
    drag(board, 1, (middle(board, 5)[0], 400))  # free room under the last card
    assert ids(board, "done") == [5, 1]
    assert moved == [(3, "todo", 0), (3, "todo", 2), (2, "doing", 0), (1, "done", 1)]
    drag(board, 5, above(board, 5))  # where it is: nothing to report
    assert len(moved) == 4


def test_the_line_shows_where_the_card_lands(tk_root: tk.Tk) -> None:
    board = show(tk_root)
    drag(board, 3, above(board, 2), drop=False)
    line = next(item for item in board.find_withtag("drop") if board.type(item) == "rectangle")
    y = (board.coords(line)[1] + board.coords(line)[3]) / 2
    one, two = board.card_area(1), board.card_area(2)
    assert one[3] <= y <= two[1] and board.find_withtag("drag")
    send(board, "<ButtonRelease-1>", *above(board, 2))
    assert ids(board, "todo") == [1, 3, 2] and not board.find_withtag("drag") and not board.find_withtag("drop")


def test_escape_puts_the_card_back(tk_root: tk.Tk) -> None:
    moved: list[Any] = []
    board = show(tk_root, on_move=lambda *a: moved.append(a))
    drag(board, 1, above(board, 5), drop=False)
    keys(board, "<Escape>")
    send(board, "<ButtonRelease-1>", *above(board, 5))
    assert ids(board, "todo") == [1, 2, 3] and not moved and not board.find_withtag("drag")


def test_on_move_can_refuse(tk_root: tk.Tk) -> None:
    asked, after = [], []
    board = show(tk_root, on_move=lambda card, column, lane, index: asked.append((card.id, column, index)) or column != "done",
                 on_moved=lambda *a: after.append(a))
    drag(board, 1, above(board, 5))
    assert ids(board, "done") == [5] and asked == [(1, "done", 0)] and not after
    drag(board, 1, above(board, 4))
    assert ids(board, "doing") == [1, 4] and len(after) == 1


@pytest.mark.parametrize("change", ["remove", "update", "replace", "columns", "disable"])
def test_a_change_during_a_drag_is_safe(tk_root: tk.Tk, change: str) -> None:
    board = show(tk_root)
    target = above(board, 4)
    drag(board, 1, target, drop=False)
    if change == "remove":
        board.remove_card(1)
    elif change == "update":
        board.update_card(1, title="changed")
    elif change == "replace":
        board.cards = [Card(9, "done", "nine")]
    elif change == "columns":
        with pytest.raises(ValueError):
            board.columns = ["todo"]  # cards in other columns
        board.cards = []
        board.columns = ["todo"]
    else:
        board.configure(state="disabled")
    tk_root.update()
    assert not board.find_withtag("drag")
    send(board, "<B1-Motion>", *target)
    send(board, "<ButtonRelease-1>", *target)
    assert 1 not in [card.id for card in board.cards if card.column == "doing"]


def test_a_change_to_another_card_keeps_the_drag(tk_root: tk.Tk) -> None:
    board = show(tk_root)
    drag(board, 1, above(board, 4), drop=False)
    board.remove_card(5)
    tk_root.update()
    send(board, "<ButtonRelease-1>", *above(board, 4))
    assert ids(board, "doing") == [1, 4]


@pytest.mark.parametrize("what", ["destroy", "remove", "columns"])
def test_on_move_may_destroy_or_change_the_board(tk_root: tk.Tk, what: str) -> None:
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *a: errors.append(a)

    def act(card: Card, column: str, lane: Any, index: int) -> None:
        if what == "destroy":
            board.destroy()
        elif what == "remove":
            board.remove_card(card)
        else:
            board.cards = []
            board.columns = ["todo"]

    board = show(tk_root, on_move=act)
    start, end = middle(board, 1), above(board, 4)
    send(board, "<ButtonPress-1>", *start)
    send(board, "<B1-Motion>", start[0] + 9, start[1])
    send(board, "<B1-Motion>", *end)
    board.event_generate("<ButtonRelease-1>", x=round(end[0]), y=round(end[1]))
    tk_root.update()
    assert not errors


def test_destroy_during_a_drag_that_scrolls_leaves_no_jobs(tk_root: tk.Tk) -> None:
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *a: errors.append(a)
    board = show(tk_root, [Card(n, "todo", f"c{n}") for n in range(50)])
    drag(board, 0, (100, 495), drop=False)
    assert board._creep_job is not None
    board.destroy()
    for _ in range(5):
        tk_root.after(50)
        tk_root.update()
    assert not errors and not tk_root.tk.call("after", "info")


def test_a_drag_at_the_edges_scrolls(tk_root: tk.Tk) -> None:
    many = [Card(n, "todo", f"c{n}") for n in range(60)]
    board = show(tk_root, many, width=420, height=400, columns=["todo", "doing", "done", "more"])
    drag(board, 0, (100, 395), drop=False)
    wait(tk_root, lambda: board._offsets.get("todo", 0) > 200)
    send(board, "<B1-Motion>", 418, 200)
    wait(tk_root, lambda: board._across > 100)
    keys(board, "<Escape>")
    across = board._across
    for _ in range(5):
        tk_root.after(50)
        tk_root.update()
    assert board._across == across  # the scrolling ended with the drag


def wait(root: tk.Tk, ready: Any) -> None:
    for _ in range(600):
        root.update()
        if ready():
            return
        root.after(10)
    raise AssertionError("never got there")


def test_wheel_and_scroll_bars(tk_root: tk.Tk) -> None:
    board = show(tk_root, [Card(n, "todo", f"c{n}") for n in range(40)], width=420, height=300)
    first = board.card_area(0)[1]
    send(board, "<Button-5>", 100, 150)
    assert board.card_area(0)[1] < first
    send(board, "<Button-4>", 100, 150)
    assert board.card_area(0)[1] == first
    send(board, "<Button-5>", 100, 150, state=1)  # Shift: sideways
    assert board._across > 0
    board._across = 0
    send(board, "<ButtonPress-1>", 100, 295)
    send(board, "<B1-Motion>", 200, 295)
    send(board, "<ButtonRelease-1>", 200, 295)
    assert board._across > 100
    board._across = 0
    board.redraw()
    send(board, "<ButtonPress-1>", 257, 60)
    send(board, "<B1-Motion>", 257, 120)
    send(board, "<ButtonRelease-1>", 257, 120)
    assert board._offsets["todo"] > 200


def test_keyboard_walks_and_moves(tk_root: tk.Tk) -> None:
    opened, added, chosen = [], [], []
    board = show(tk_root, on_open=lambda card: opened.append(card.id), on_add=lambda *a: added.append(a))
    board.on_change = chosen.append
    keys(board, "<Down>")
    assert board.value == 1
    keys(board, "<Down>", "<Down>", "<Down>")
    assert board.value == 3
    keys(board, "<Return>", "<Right>")
    assert opened == [3] and board.value == 4
    keys(board, "<Up>")
    assert board.value is None and board._chosen == ("column", "doing") and board.find_withtag("ring")
    keys(board, "<Return>", "<Insert>", "<Key-n>")
    assert added == [("doing", None)] * 3
    keys(board, "<Left>", "<Down>", "<Alt-Down>")
    assert ids(board, "todo") == [2, 1, 3]
    keys(board, "<Alt-Right>")
    assert ids(board, "doing") == [4, 1] and board.value == 1
    keys(board, "<Alt-Up>", "<Alt-Left>")
    assert ids(board, "todo") == [1, 2, 3]
    keys(board, "<End>")
    assert board.value == 3
    keys(board, "<Home>")
    assert board.value == 1
    keys(board, "<Escape>")
    assert board.value is None and chosen[-1] is None
    keys(board, "<Down>")
    assert board.value == 1


def test_the_keyboard_scrolls_to_the_cursor(tk_root: tk.Tk) -> None:
    board = show(tk_root, [Card(n, "todo", f"c{n}") for n in range(60)], height=300)
    keys(board, "<Down>", "<End>")
    area = board.card_area(59)
    assert board.value == 59 and 40 <= area[1] and area[3] <= 300


def test_limits_warn(tk_root: tk.Tk) -> None:
    board = show(tk_root)
    assert not board.find_withtag("warning") and "1 / 2" in words(board) and not board.over_limit("doing")
    board.move_card(1, "doing")
    tk_root.update()
    assert not board.find_withtag("warning")  # at the limit is not over it
    board.move_card(2, "doing")
    tk_root.update()
    assert board.find_withtag("warning") and "3 / 2" in words(board) and board.over_limit("doing")
    board.fold("doing")
    tk_root.update()
    assert board.find_withtag("warning")


def test_columns_fold_by_mouse_and_keyboard(tk_root: tk.Tk) -> None:
    board = show(tk_root)
    click(board, 16, 20)
    assert board.columns[0].folded and board.card_area(1) is None and "one" not in words(board)
    click(board, 20, 200)
    assert not board.columns[0].folded and "one" in words(board)
    keys(board, "<space>")
    assert board.columns[0].folded
    keys(board, "<Return>")
    assert not board.columns[0].folded
    board.fold("doing")
    tk_root.update()
    drag(board, 1, (300, 200))  # onto the folded strip: to its end
    assert ids(board, "doing") == [4, 1]
    board.see(1)
    assert not board.columns[1].folded


def test_swimlanes(tk_root: tk.Tk) -> None:
    given = [Card(1, "todo", "one", lane="a"), Card(2, "todo", "two", lane="b"), Card(3, "doing", "three", lane="b")]
    moved: list[Any] = []
    board = show(tk_root, given, lanes=[Lane("a", "Team A"), "b"], on_moved=lambda card, column, lane, index: moved.append((column, lane, index)))
    assert board.card_area(1)[1] < board.card_area(2)[1] and "Team A (1)" in words(board)
    drag(board, 1, above(board, 3))
    assert ids(board, "doing", "b") == [1, 3] and moved == [("doing", "b", 0)]
    keys(board, "<Down>", "<Down>")
    board.value = 1
    keys(board, "<Alt-Up>")
    assert board.get_card(1).lane == "a"
    keys(board, "<Alt-Down>")
    assert board.get_card(1).lane == "b" and ids(board, "doing", "b") == [1, 3]
    board.value = 1
    keys(board, "<Up>")
    assert board._chosen == ("lane", "doing", "b")
    keys(board, "<space>")
    assert board.lanes[1].folded and board.card_area(2) is None
    keys(board, "<space>")
    heading = board.card_area(2)
    assert heading is not None
    click(board, 30, board._head + 10)  # the heading of the first lane
    assert board.lanes[0].folded
    board.lanes = []
    assert len(board.cards) == 3 and board.card_area(2) is not None


def test_filter(tk_root: tk.Tk) -> None:
    board = show(tk_root)
    board.filter = "T"
    tk_root.update()
    assert board.card_area(1) is None and board.card_area(2) is not None and "2 of 3" in words(board)
    board.filter = "bug"
    tk_root.update()
    assert board.card_area(2) is not None and board.card_area(3) is None
    board.filter = lambda card: card.avatar != ""
    tk_root.update()
    assert board.card_area(4) is not None and board.card_area(2) is None
    board.filter = None
    assert board.card_area(1) is not None


def test_a_drop_in_a_filtered_column_goes_after_what_is_shown(tk_root: tk.Tk) -> None:
    board = show(tk_root, [Card(1, "todo", "x"), Card(2, "todo", "y hidden"), Card(3, "doing", "x too")])
    board.filter = "x"
    tk_root.update()
    drag(board, 3, (100, 400))
    assert ids(board, "todo") == [1, 3, 2]


def test_clicks_open_and_add(tk_root: tk.Tk) -> None:
    opened, added = [], []
    board = show(tk_root, on_open=lambda card: opened.append(card.id), on_add=lambda column, lane: added.append(column))
    click(board, *middle(board, 2))
    assert board.value == 2
    click(board, *middle(board, 2))  # a second click at once: a double click
    assert opened == [2]
    area = board.card_area(4)
    click(board, area[0] + 40, area[3] + 22)
    assert added == ["doing"]


def test_a_disabled_board_takes_no_input(tk_root: tk.Tk) -> None:
    moved: list[Any] = []
    board = show(tk_root, state="disabled", on_move=lambda *a: moved.append(a), on_open=moved.append)
    drag(board, 1, above(board, 4))
    click(board, *middle(board, 1))
    click(board, *middle(board, 1))
    keys(board, "<Down>")
    click(board, 16, 20)
    assert not moved and board.value is None and not board.columns[0].folded and int(board.cget("takefocus")) == 0


def test_only_what_is_in_view_is_drawn(tk_root: tk.Tk) -> None:
    many = [Card(n, ("todo", "doing", "done")[n % 3], f"Card number {n} with a title", labels=["a"]) for n in range(1000)]
    board = show(tk_root, many)
    few = len(board.find_all())
    assert few < 250
    keys(board, "<Down>", "<End>")
    assert board.value == 999 and len(board.find_all()) < 250 and "Card number 999 with a title" in words(board)
    drag(board, 999, (500, 200))
    assert board.get_card(999).column == "doing"


@pytest.mark.parametrize("make", [
    lambda: Card(None, "a"), lambda: Card([], "a"), lambda: Card(1, None), lambda: Card(1, "a", progress=2), lambda: Card(1, "a", progress="x"),
    lambda: Card(1, "a", due="soon"), lambda: Card(1, "a", labels="bug"), lambda: Card(1, "a", labels=[3]), lambda: Card(1, "a", labels=["x"] * 99),
    lambda: Column("a", limit=-1), lambda: Lane(None),
])
def test_bad_values_are_refused(make: Any) -> None:
    with pytest.raises(ValueError):
        make()


def test_bad_boards_are_refused_and_nothing_changes(tk_root: tk.Tk) -> None:
    board = show(tk_root)
    for bad in (lambda: board.add_card(Card(1, "todo")), lambda: board.add_card(Card(9, "nowhere")), lambda: board.add_card("x"),
                lambda: board.add_card(Card(9, "todo", labels=[("x", "nocolour")])), lambda: setattr(board, "cards", [Card(9, "todo"), Card(9, "done")]),
                lambda: board.update_card(99, title="x"), lambda: board.update_card(1, id=7), lambda: board.move_card(1, "nowhere"),
                lambda: board.remove_card(99), lambda: setattr(board, "value", 99), lambda: setattr(board, "filter", 3), lambda: board.fold("x"),
                lambda: setattr(board, "columns", ["todo", "todo"]), lambda: setattr(board, "lanes", ["a"]), lambda: KanbanBoard(tk_root, texts={"x": "y"}),
                lambda: KanbanBoard(tk_root, on_move=3)):
        with pytest.raises(ValueError):
            bad()
    assert [card.id for card in board.cards] == [1, 2, 3, 4, 5] and board.lanes == []


def test_empty_and_huge(tk_root: tk.Tk) -> None:
    board = show(tk_root, [], columns=[])
    keys(board, "<Down>", "<Return>", "<Alt-Left>")
    click(board, 10, 10)
    assert words(board) == ["No columns"]
    board.columns = ["a"]
    board.add_card(Card("x", "a", "word " * 100000, "y" * 100000, [("z" * 1000, "#123456")], avatar="n" * 1000))
    tk_root.update()
    area = board.card_area("x")
    assert area[3] - area[1] < 250


@pytest.mark.parametrize("style", ["modern", "win95", "beos"])
def test_styles_and_theme_changes(tk_root: tk.Tk, style: str) -> None:
    app = theme.attach(tk_root)
    board = show(tk_root)
    app.set_style(style)
    app.set_contrast("high")
    board.value = 2
    tk_root.update()
    assert "two" in words(board)
    app.set_mode("dark")
    tk_root.update()
    drag(board, 1, above(board, 4))
    assert ids(board, "doing") == [1, 4]
    assert dataclasses.replace(board.get_card(1), title="z").title == "z"


def test_a_move_callback_that_takes_the_card_away_leaves_the_keys_working(tk_root):
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)
    board = show(tk_root, on_moved=lambda card, *_where: board.remove_card(card))
    board.focus_force()
    board.value = 1
    keys(board, "<Alt-Right>", "<Down>")
    assert not errors and board.get_card(1) is None


def test_a_drop_in_place_does_not_pass_a_card_that_the_filter_hides(tk_root):
    moves: list[Any] = []
    board = show(tk_root, [Card(1, "todo", "x"), Card(2, "todo", "hidden"), Card(3, "todo", "x too")], filter="x", on_moved=lambda *move: moves.append(move))
    start = middle(board, 1)
    drag(board, 1, (start[0], start[1] + 12))
    assert not moves and ids(board, "todo") == [1, 2, 3]
