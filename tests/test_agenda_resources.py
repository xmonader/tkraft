"""The Agenda's views by resource: columns and headings, dragging between resources, keys and sideways scrolling."""

from __future__ import annotations

import datetime
import tkinter as tk
from typing import Any

import pytest

from tkraft import agenda as agendas
from tkraft import theme
from tkraft.agenda import Agenda, Event, Occurrence, Resource

D = datetime.datetime
DAY = datetime.date(2026, 12, 22)  # a Tuesday
ROOMS = [Resource("a", "Ada", "accent"), Resource("g", "Grace", "#117733"), Resource("r", "Room 3")]


def at(day: int, hour: int, minute: int = 0) -> D:
    return D(2026, 12, day, hour, minute)


@pytest.fixture(autouse=True)
def noon(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agendas, "present", lambda tz=None: at(22, 12))


def events() -> list[Event]:
    return [Event(1, "Review", at(22, 9), at(22, 10), resource="a"), Event(2, "Call", at(22, 9), at(22, 10), resource="g"),
            Event(3, "Fair", DAY, DAY, all_day=True, resource="r")]


def show(root: tk.Tk, given: list[Event] | None = None, width: int = 900, height: int = 600, **options: Any) -> Agenda:
    options.setdefault("date", DAY)
    options.setdefault("view", "resources")
    options.setdefault("views", ["resources", "resources_week", "day", "week", "month"])
    options.setdefault("resources", ROOMS)
    root.deiconify()
    root.geometry(f"{width}x{height}+0+0")
    made = Agenda(root, events() if given is None else given, **options)
    made.pack(fill="both", expand=True)
    root.update()
    made.board.focus_force()
    root.update()
    return made


def area(agenda: Agenda, key: Any, index: int = 0) -> tuple[float, float, float, float]:
    board = agenda.board
    board.arrange()
    found = [(b.left, b.top + down, b.right, b.bottom + down) for layer, down in ((board.fixed, 0), (board.moving, board.head - board.offset))
             for b in layer.blocks if b.item is not None and b.item.event.id == key]
    return found[index]


def middle(agenda: Agenda, key: Any) -> tuple[float, float]:
    left, top, right, bottom = area(agenda, key)
    return (left + right) / 2, (top + bottom) / 2


def column(agenda: Agenda, index: int) -> float:
    view = agenda.board.view
    return (view.edges[index] + view.edges[index + 1]) / 2  # type: ignore[attr-defined]


def send(agenda: Agenda, sequence: str, x: float = 0, y: float = 0, **more: Any) -> None:
    agenda.board.event_generate(sequence, x=round(x), y=round(y), **more)
    agenda.board.update()


def drag(agenda: Agenda, start: tuple[float, float], end: tuple[float, float], drop: bool = True) -> None:
    send(agenda, "<ButtonPress-1>", *start)
    send(agenda, "<B1-Motion>", start[0] + 6, start[1] + 6)
    send(agenda, "<B1-Motion>", *end)
    if drop:
        send(agenda, "<ButtonRelease-1>", *end)


def keys(agenda: Agenda, *sequences: str) -> None:
    for sequence in sequences:
        send(agenda, sequence)


def words(agenda: Agenda) -> list[str]:
    board = agenda.board
    return [board.itemcget(item, "text") for item in board.find_all() if board.type(item) == "text"]


def test_a_column_for_each_resource_with_its_heading(tk_root: tk.Tk) -> None:
    agenda = show(tk_root)
    assert agenda.title == "Tuesday, 22 December 2026"
    assert [name for name in words(agenda) if name in ("Ada", "Grace", "Room 3", "Unassigned")] == ["Ada", "Grace", "Room 3"]
    ada, grace, fair = area(agenda, 1), area(agenda, 2), area(agenda, 3)
    assert ada[2] < grace[0] and grace[2] < fair[0] and fair[3] < agenda.board.head < ada[1]
    colours = {agenda.board.itemcget(item, "fill") for item in agenda.board.find_all() if agenda.board.type(item) == "rectangle"}
    assert "#117733" in colours
    agenda.add(Event(4, "Loose", at(22, 11), at(22, 12)))
    agenda.add(Event(5, "Gone", at(22, 11), at(22, 12), resource="nobody"))
    tk_root.update()
    assert "Unassigned" in words(agenda) and area(agenda, 4)[0] > area(agenda, 3)[0]
    agenda.resources = []
    tk_root.update()
    assert "Unassigned" in words(agenda) and len(agenda.board.view.keys) == 1  # type: ignore[attr-defined]


def test_drag_to_another_resource(tk_root: tk.Tk) -> None:
    moves: list[Any] = []
    agenda = show(tk_root, on_move=lambda event, start, end: moves.append((event.id, start, agenda.target_resource)))
    hour = agenda.board.view.hour  # type: ignore[attr-defined]
    x, y = middle(agenda, 1)
    drag(agenda, (x, y), (column(agenda, 2), y))
    assert agenda.get(1).resource == "r" and agenda.get(1).start == at(22, 9) and moves == [(1, at(22, 9), "r")]
    assert agenda.target_resource is None
    drag(agenda, middle(agenda, 1), (column(agenda, 1), y + 2 * hour))
    assert agenda.get(1).resource == "g" and agenda.get(1).start == at(22, 11)
    x, y = middle(agenda, 3)  # the all-day one
    drag(agenda, (x, y), (column(agenda, 0), y))
    assert agenda.get(3).resource == "a" and agenda.get(3).all_day


def test_a_refused_move_and_escape_keep_the_resource(tk_root: tk.Tk) -> None:
    moves: list[Any] = []
    agenda = show(tk_root, on_move=lambda *a: moves.append(a) or False)
    before = agenda.events
    x, y = middle(agenda, 1)
    drag(agenda, (x, y), (column(agenda, 2), y))
    assert agenda.events == before and len(moves) == 1
    drag(agenda, (x, y), (column(agenda, 2), y), drop=False)
    assert agenda.board.find_withtag("ghost")
    keys(agenda, "<Escape>")
    send(agenda, "<ButtonRelease-1>", column(agenda, 2), y)
    assert agenda.events == before and len(moves) == 1 and not agenda.board.find_withtag("ghost")


def test_a_resize_stays_in_its_column(tk_root: tk.Tk) -> None:
    agenda = show(tk_root)
    hour = agenda.board.view.hour  # type: ignore[attr-defined]
    _left, _top, _right, bottom = area(agenda, 1)
    drag(agenda, (column(agenda, 0), bottom - 2), (column(agenda, 2), bottom + hour))
    assert agenda.get(1).resource == "a" and agenda.get(1).end == at(22, 11)


def test_create_names_the_resource(tk_root: tk.Tk) -> None:
    made: list[Any] = []
    agenda = show(tk_root, [], on_create=lambda start, end: made.append((start, end, agenda.target_resource)))
    view = agenda.board.view
    y = agenda.board.head - agenda.board.offset + 14 * view.hour + 2  # type: ignore[attr-defined]
    drag(agenda, (column(agenda, 1), y), (column(agenda, 2), y + view.hour - 4))  # type: ignore[attr-defined]
    assert made == [(at(22, 14), at(22, 15), "g")]
    keys(agenda, "<Right>", "<Return>")
    assert made[1][2] == "r"


def test_keys_walk_the_columns_and_move_events(tk_root: tk.Tk) -> None:
    agenda = show(tk_root)
    assert agenda.cursor_resource == "a"
    keys(agenda, "<Right>", "<Right>")
    assert agenda.cursor_resource == "r" and agenda.date == DAY
    keys(agenda, "<Right>")
    assert agenda.cursor_resource == "a" and agenda.date == DAY + datetime.timedelta(days=1)
    keys(agenda, "<Left>")
    assert agenda.cursor_resource == "r" and agenda.date == DAY
    agenda.select(1)
    assert agenda.cursor_resource == "a"
    keys(agenda, "<Alt-Right>")
    assert agenda.get(1).resource == "g" and agenda.selected is agenda.get(1)
    keys(agenda, "<Alt-Right>", "<Alt-Right>", "<Alt-Right>")
    assert agenda.get(1).resource == "r" and agenda.get(1).start == at(22, 9)  # the last one: it stays
    keys(agenda, "<Alt-Down>")
    assert agenda.get(1).start == at(22, 9, 30) and agenda.get(1).resource == "r"


def test_the_week_has_each_resource_under_each_day(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, view="resources_week")
    view = agenda.board.view
    assert len(view.shown) == 21 and view.keys[:4] == ["a", "g", "r", "a"]  # type: ignore[attr-defined]
    assert agenda.title == "21 \u2013 27 December 2026" and "Tue 22 Dec" in words(agenda)
    agenda.board.scroll_across(2 * view.wide)  # type: ignore[attr-defined]
    tk_root.update()
    x, y = middle(agenda, 1)
    drag(agenda, (x, y), (x + view.wide * 3, y))  # type: ignore[attr-defined]
    assert agenda.get(1).start == at(23, 9) and agenda.get(1).resource == "a"
    agenda.select(1)
    keys(agenda, "<Alt-Left>")
    assert agenda.get(1).start == at(22, 9) and agenda.get(1).resource == "r"
    agenda.next()
    assert agenda.date == DAY + datetime.timedelta(days=7)
    agenda.open_day_view(DAY)
    assert agenda.view == "resources"


def test_many_resources_scroll_sideways(tk_root: tk.Tk) -> None:
    many = [Resource(n, f"Room {n}") for n in range(30)]
    agenda = show(tk_root, [Event(1, "Far", at(22, 9), at(22, 10), resource=29)], width=600, resources=many)
    view = agenda.board.view
    assert agenda.board.side_bar.winfo_ismapped() and view.wide >= 140  # type: ignore[attr-defined]
    assert "Room 29" not in words(agenda) and len(agenda.board.find_all()) < 400
    send(agenda, "<Button-5>", 300, 300, state=1)
    assert agenda.board.across > 0
    send(agenda, "<Button-4>", 300, 300, state=1)
    assert agenda.board.across == 0
    agenda.board.across_command("moveto", "1.0")
    tk_root.update()
    assert "Room 29" in words(agenda)
    agenda.board.across_command("moveto", "0")
    agenda.add(Event(2, "Near", at(22, 9), at(22, 10), resource=0))
    agenda.board.scroll_across(view.wide / 2)  # type: ignore[attr-defined]
    tk_root.update()
    x, y = view.gutter - 3, middle(agenda, 2)[1]  # type: ignore[attr-defined]
    assert area(agenda, 2)[0] < x < area(agenda, 2)[2] and agenda.board.at(x, y) is None  # under the column of hours
    assert agenda.board.at(x + 6, y) is not None
    agenda.board.across_command("moveto", "0")
    agenda.select(1)
    tk_root.update()
    left, _top, right, _bottom = area(agenda, 1)
    assert view.gutter <= left and right <= 600  # type: ignore[attr-defined]
    keys(agenda, "<Left>")
    agenda.view = "day"
    tk_root.update()
    assert not agenda.board.side_bar.winfo_ismapped()


def test_a_drag_at_the_side_scrolls(tk_root: tk.Tk) -> None:
    many = [Resource(n, f"Room {n}") for n in range(12)]
    agenda = show(tk_root, [Event(1, "Near", at(22, 9), at(22, 10), resource=0)], width=600, resources=many)
    x, y = middle(agenda, 1)
    drag(agenda, (x, y), (592, y), drop=False)
    for _ in range(500):
        tk_root.update()
        if agenda.board.across > 300:
            break
        tk_root.after(10)
    assert agenda.board.across > 300
    send(agenda, "<ButtonRelease-1>", 500, y)
    assert agenda.get(1).resource > 1


def test_more_lines_list_their_own_column(tk_root: tk.Tk) -> None:
    given = [Event(n, f"All {n}", DAY, DAY, all_day=True, resource="a") for n in range(5)]
    given.append(Event(9, "Other", DAY, DAY, all_day=True, resource="g"))
    agenda = show(tk_root, given)
    block = next(b for b in agenda.board.fixed.blocks if b.kind == "more")
    send(agenda, "<ButtonPress-1>", (block.left + block.right) / 2, (block.top + block.bottom) / 2)
    send(agenda, "<ButtonRelease-1>", (block.left + block.right) / 2, (block.top + block.bottom) / 2)
    assert agenda._popup is not None and sorted(item.event.id for item in agenda._popup.panel.items) == [0, 1, 2, 3, 4]
    agenda.close_day()


def test_a_repeating_event_moves_to_another_resource(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, [Event("s", "Daily", at(21, 9), at(21, 10), resource="a", repeat="FREQ=DAILY")], on_scope=lambda event, action: "following")
    x, y = middle(agenda, Occurrence("s", at(22, 9)))
    drag(agenda, (x, y), (column(agenda, 1), y))
    assert agenda.get("s").resource == "a" and agenda.selected is not None and agenda.selected.resource == "g"
    agenda.next()
    assert [item.event.resource for item in agenda.visible_items()] == ["g"]


def test_bad_values_and_the_views_offered(tk_root: tk.Tk) -> None:
    for bad in (lambda: Resource(None), lambda: Resource([]), lambda: Event(1, "x", DAY, DAY, all_day=True, resource=[]),
                lambda: Agenda(tk_root, resources=["a"]), lambda: Agenda(tk_root, resources=[Resource(1), Resource(1)]),
                lambda: Agenda(tk_root, resources=[Resource(1, colour="nocolour")])):
        with pytest.raises(ValueError):
            bad()
    plain = Agenda(tk_root)
    assert "resources" not in plain.views  # nothing changes for a program that does not ask


@pytest.mark.parametrize("style", ["modern", "win95", "beos"])
def test_styles_and_states(tk_root: tk.Tk, style: str) -> None:
    app = theme.attach(tk_root)
    agenda = show(tk_root)
    app.set_style(style)
    app.set_contrast("high")
    app.set_mode("dark")
    tk_root.update()
    assert "Grace" in words(agenda)
    agenda.configure(state="disabled")
    tk_root.update()
    x, y = middle(agenda, 1)
    drag(agenda, (x, y), (column(agenda, 2), y))
    assert agenda.get(1).resource == "a"
