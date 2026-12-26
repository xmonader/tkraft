"""Agenda: arranging, periods, the store, drawing, mouse, keys, timezones and the ends of the calendar."""

from __future__ import annotations

import calendar
import datetime
import time
import tkinter as tk
from collections.abc import Callable
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from tkraft import agenda as agendas
from tkraft import theme
from tkraft.agenda import Agenda, Event, arrange

D = datetime.datetime
DAY = datetime.date(2026, 12, 22)  # a Tuesday
BERLIN = ZoneInfo("Europe/Berlin")


def at(day: int, hour: int, minute: int = 0) -> D:
    return D(2026, 12, day, hour, minute)


@pytest.fixture(autouse=True)
def noon(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agendas, "present", lambda tz=None: at(22, 12))


def show(root: tk.Tk, *events: Event, width: int = 1000, height: int = 700, **options: Any) -> Agenda:
    options.setdefault("date", DAY)
    root.deiconify()
    root.geometry(f"{width}x{height}+0+0")
    made = Agenda(root, events, **options)
    made.pack(fill="both", expand=True)
    root.update()
    made.board.focus_force()
    root.update()
    return made


def block(agenda: Agenda, key: Any, index: int = 0) -> tuple[float, float, float, float]:
    """Where an event is on the screen: left, top, right, bottom."""
    agenda.board.arrange()
    board = agenda.board
    found = [(b.left, b.top + down, b.right, b.bottom + down) for layer, down in ((board.fixed, 0), (board.moving, board.head - board.offset))
             for b in layer.blocks if b.item is not None and b.item.event.id == key]
    return found[index]


def spot(agenda: Agenda, column: int, hour: float) -> tuple[int, int]:
    """A free place in a time view, near the right edge of the column."""
    view = agenda.board.view
    return view.edges[column + 1] - 3, round(agenda.board.head - agenda.board.offset + hour * view.hour) + 2  # type: ignore[attr-defined]


def cell(agenda: Agenda, day: datetime.date) -> tuple[int, int]:
    view = agenda.board.view
    row, column = divmod(view.cells.index(day), 7)  # type: ignore[attr-defined]
    return view.columns[column + 1] - 6, view.rows[row + 1] - 4  # type: ignore[attr-defined]


def send(agenda: Agenda, sequence: str, x: float = 0, y: float = 0) -> None:
    agenda.board.event_generate(sequence, x=round(x), y=round(y))
    agenda.board.update()


def double_click(agenda: Agenda, x: float, y: float) -> None:
    for sequence in ("<ButtonPress-1>", "<ButtonRelease-1>") * 2:
        send(agenda, sequence, x, y)


def drag(agenda: Agenda, start: tuple[float, float], end: tuple[float, float], drop: bool = True) -> None:
    send(agenda, "<Motion>", *start)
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


# -- arranging ----------------------------------------------------------------------------------------


def test_overlapping_spans_get_as_few_columns_as_needed_and_stretch_into_free_ones() -> None:
    assert arrange([]) == []
    assert arrange([(0, 10), (10, 20)]) == [(0, 1, 1, 0), (0, 1, 1, 1)]  # they touch and do not overlap
    long, first, second = arrange([(0, 60), (0, 20), (30, 60)])
    assert (long[:3], first[:3], second[:3]) == ((0, 2, 1), (1, 2, 1), (1, 2, 1))  # the freed column is used again
    spans = [(0, 60), (0, 20), (10, 30), (40, 60)]
    assert [found[:3] for found in arrange(spans)] == [(0, 3, 1), (1, 3, 1), (2, 3, 1), (1, 3, 2)]


def test_spans_never_share_a_place_whatever_their_order() -> None:
    spans = [(start * 7 % 100, start * 7 % 100 + 3 + start * 13 % 40) for start in range(80)]
    found = arrange(spans)
    for a, (start, end) in enumerate(spans):
        for b in range(a):
            if start < spans[b][1] and spans[b][0] < end:
                one, other = (set(range(found[i][0], found[i][0] + found[i][2])) for i in (a, b))
                assert not one & other and found[a][3] == found[b][3]


# -- events ---------------------------------------------------------------------------------------------


def test_bad_events_name_the_argument() -> None:
    with pytest.raises(ValueError, match="end must not be before start"):
        Event(1, "x", at(22, 10), at(22, 9))
    with pytest.raises(ValueError, match="end must not be before start"):
        Event(1, "x", datetime.date(2026, 1, 2), datetime.date(2026, 1, 1), all_day=True)
    with pytest.raises(ValueError, match="start must be a datetime"):
        Event(1, "x", DAY, at(22, 9))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="both have a timezone"):
        Event(1, "x", at(22, 9), at(22, 10).replace(tzinfo=BERLIN))
    with pytest.raises(ValueError, match="id must"):
        Event([], "x", at(22, 9), at(22, 10))
    assert Event(1, None, at(22, 9), at(22, 9)).title == ""  # type: ignore[arg-type]


def test_an_all_day_event_takes_dates_with_the_last_day_included() -> None:
    event = Event(1, "x", datetime.date(2026, 12, 22), datetime.date(2026, 12, 24), all_day=True)
    assert (event.start, event.end) == (at(22, 0), at(25, 0))
    assert Event(1, "x", event.start, event.end, all_day=True) == event
    one = Event(1, "x", at(22, 9), at(22, 9), all_day=True)
    assert (one.start, one.end) == (at(22, 0), at(23, 0))
    assert Event(1, "x", datetime.date.max, datetime.date.max, all_day=True).end == D.max


@pytest.mark.parametrize(("options", "name"), [
    ({"view": "year"}, "view"), ({"first_weekday": 7}, "first_weekday"), ({"day_start": 18, "day_end": 8}, "day_end"), ({"slot_minutes": 7}, "slot_minutes"),
    ({"date": "soon"}, "date"), ({"tz": "Mars/Base"}, "tz"), ({"state": "off"}, "state"), ({"texts": {"tody": "x"}}, "texts"), ({"on_move": 3}, "on_move"),
    ({"work_days": ()}, "work_days"), ({"views": ("day", "day")}, "views"), ({"events": [3]}, "events")])
def test_bad_options_name_the_argument(tk_root: tk.Tk, options: dict[str, Any], name: str) -> None:
    with pytest.raises(ValueError, match=name):
        Agenda(tk_root, **options)


def test_events_are_added_changed_and_removed(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, Event(1, "Old", at(22, 9), at(22, 10)))
    agenda.add(Event(2, "Second", at(22, 8), at(22, 9)))
    assert [event.id for event in agenda.events] == [2, 1]
    agenda.update(1, title="New", end=at(22, 11))
    tk_root.update()
    assert "New" in words(agenda) and "Old" not in words(agenda)
    for bad in (lambda: agenda.add(Event(1, "x", at(1, 1), at(1, 2))), lambda: agenda.update(9, title="x"), lambda: agenda.remove(9),
                lambda: agenda.update(1, colour="nocolour"), lambda: agenda.update(1, size=3), lambda: agenda.update(1, start=at(23, 1))):
        with pytest.raises(ValueError):
            bad()
    with pytest.raises(ValueError, match="twice"):
        agenda.events = [Event(5, "a", at(1, 1), at(1, 2)), Event(5, "b", at(1, 1), at(1, 2))]
    assert len(agenda.events) == 2  # a list that is refused changes nothing
    assert agenda.remove(1).title == "New" and agenda.get(1) is None
    agenda.update()  # the method that every Tk widget has
    assert "New" not in words(agenda)
    agenda.events = []
    assert agenda.events == []


# -- periods --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("view", "first", "last", "title"), [
    ("day", at(22, 0), at(23, 0), "Tuesday, 22 December 2026"), ("work_week", at(21, 0), at(26, 0), "21 \u2013 25 December 2026"),
    ("week", at(21, 0), at(28, 0), "21 \u2013 27 December 2026"), ("month", D(2026, 11, 30), D(2027, 1, 4), "December 2026"),
    ("agenda", at(1, 0), D(2027, 1, 1), "December 2026")])
def test_each_view_has_its_range_title_and_step(tk_root: tk.Tk, view: str, first: D, last: D, title: str) -> None:
    agenda = show(tk_root, view=view)
    assert agenda.visible_range == (first, last) and agenda.title == title
    assert agenda.header.title.cget("text") == title
    seen: list[tuple[D, D]] = []
    agenda.on_range = lambda start, end: seen.append((start, end))
    agenda.next()
    assert len(seen) == 1 and agenda.date > DAY
    agenda.previous()
    assert agenda.date == DAY and agenda.visible_range == (first, last)
    agenda.go_to("2031-05-05")
    agenda.header.today.invoke()
    assert agenda.date == DAY


def test_first_weekday_and_the_header(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, first_weekday=6)
    assert agenda.visible_range[0] == at(20, 0)
    agenda.first_weekday = 0
    assert agenda.visible_range[0] == at(21, 0)
    agenda.header.choice.choose(3)
    assert agenda.view == "month"
    agenda.show_header = False
    tk_root.update()
    assert not agenda.header.winfo_ismapped()
    agenda.show_header = True
    tk_root.geometry("420x400")
    tk_root.update()
    assert agenda.header.short.winfo_ismapped() and not agenda.header.choice.winfo_ismapped()
    agenda.header.short.invoke()
    agenda.header.menu.items[0].command()  # type: ignore[union-attr,misc]
    assert agenda.view == "day" and agenda.header.short.text == "Day"


def test_words_and_names_can_be_translated(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(calendar, "month_name", ["", *[f"Monat{number}" for number in range(1, 13)]])
    monkeypatch.setattr(calendar, "day_abbr", ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"])
    agenda = show(tk_root, texts={"week": "Woche"})
    assert "Monat12" in agenda.title and "Di" in words(agenda) and "Woche" in agenda.header.choice.items
    agenda.texts = {"today": "Heute", "all_day": "Ganztags"}
    tk_root.update()
    assert agenda.header.today.text == "Heute" and "Ganztags" in words(agenda) and agenda.texts["week"] == "Woche"


@pytest.mark.parametrize("view", agendas.VIEWS)
@pytest.mark.parametrize("day", [datetime.date.min, datetime.date.max])
@pytest.mark.parametrize("first", [0, 6])
def test_the_ends_of_the_calendar(tk_root: tk.Tk, view: str, day: datetime.date, first: int) -> None:
    start = D.combine(day, datetime.time(10))
    agenda = show(tk_root, Event(1, "Edge", start, start), Event(2, "Whole", day, day, all_day=True), view=view, date=day, first_weekday=first)
    assert {item.event.id for item in agenda.visible_items()} == {1, 2}
    for _ in range(3):
        agenda.next()
        agenda.previous()
        agenda.previous()
        tk_root.update()
    agenda.go_to(day)
    agenda.select(1)
    keys(agenda, "<Alt-Left>", "<Alt-Right>", "<Alt-Up>", "<Alt-Shift-Down>", "<Left>", "<Right>", "<Up>", "<Down>", "<Shift-Right>", "<Home>", "<End>")
    assert len(agenda.events) == 2 and len(agenda.selection) == 2


# -- drawing --------------------------------------------------------------------------------------------


def test_events_over_midnight_are_in_both_days_and_long_ones_are_bars(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, Event(1, "Night", at(22, 23), at(23, 2)), Event(2, "Until midnight", at(24, 22), at(25, 0)), Event(3, "Long", at(22, 12), at(24, 12)))
    parts = [(b.day.day, b.flat) for b in agenda.board.moving.blocks if b.item is not None and b.item.event.id == 1]
    assert parts == [(22, "b"), (23, "t")]
    assert [b.day.day for b in agenda.board.moving.blocks if b.item is not None and b.item.event.id == 2] == [24]
    left, _top, right, _bottom = block(agenda, 3)
    edges = agenda.board.view.edges  # type: ignore[attr-defined]
    assert left < edges[2] and edges[3] < right <= edges[4]


def test_a_zero_length_event_is_shown_and_can_be_opened(tk_root: tk.Tk) -> None:
    opened: list[Event] = []
    agenda = show(tk_root, Event(1, "Ping", at(21, 0), at(21, 0)), Event(2, "Pong", at(22, 10), at(22, 10)), on_open=opened.append)
    assert {item.event.id for item in agenda.visible_items()} == {1, 2}
    left, top, right, bottom = block(agenda, 2)
    assert bottom - top >= 16
    double_click(agenda, (left + right) / 2, (top + bottom) / 2)
    assert [event.id for event in opened] == [2]


def test_the_hours_scroll_under_the_headings_and_begin_at_day_start(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, day_start=9, height=500)
    board = agenda.board
    assert abs(board.offset - 9 * board.view.hour) < 12  # type: ignore[attr-defined]
    assert "09:00" in words(agenda) and "03:00" not in words(agenda)
    before = board.offset
    send(agenda, "<Button-4>", 300, 300)
    assert board.offset < before and "22" in words(agenda)
    for _ in range(20):
        send(agenda, "<Button-4>", 300, 300)
    assert board.offset == 0
    board.scroll_command("moveto", "1.0")
    assert board.offset == board.content - (board.winfo_height() - board.head)


def test_the_all_day_row_grows_to_its_limit_and_then_says_how_many_more(tk_root: tk.Tk) -> None:
    def whole(count: int) -> list[Event]:
        return [Event(n, f"All {n}", DAY, DAY, all_day=True) for n in range(count)]

    agenda = show(tk_root, all_day_limit=3)
    small = agenda.board.head
    agenda.events = whole(3)
    tk_root.update()
    grown = agenda.board.head
    assert grown > small and "All 2" in words(agenda)
    agenda.events = whole(40)
    tk_root.update()
    assert agenda.board.head == grown and "38 more" in words(agenda)


def test_too_many_events_at_one_time_leave_a_line_for_the_rest(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, *[Event(n, f"E{n}", at(22, 9), at(22, 10)) for n in range(300)])
    blocks = agenda.board.moving.blocks
    more = [b for b in blocks if b.kind == "more"]
    assert len(blocks) < 20 and more[0].count + len(blocks) - 1 == 300
    assert all(b.right - b.left >= 8 for b in blocks)


def test_the_line_of_the_present_time_moves(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    agenda = show(tk_root)
    board = agenda.board
    red = board.palette["danger"]

    def height() -> float:
        return next(board.coords(item)[1] for item in board.find_all() if board.type(item) == "rectangle" and board.itemcget(item, "fill") == red)

    before = height()
    monkeypatch.setattr(agendas, "present", lambda tz=None: at(22, 13))
    board._tick()
    tk_root.update()
    assert height() - before == pytest.approx(board.view.hour, abs=1)  # type: ignore[attr-defined]


@pytest.mark.parametrize("view", agendas.VIEWS)
def test_every_view_survives_a_theme_change_small_windows_and_long_texts(tk_root: tk.Tk, view: str) -> None:
    attached = theme.attach(tk_root)
    agenda = show(tk_root, Event(1, "word " * 20000, at(22, 9), at(22, 12), location="L" * 20000), Event(2, "", at(22, 9), at(22, 9, 5), colour="#ffffff"),
                  Event(3, "All\nday", DAY, DAY, all_day=True, colour="black"), view=view)
    for size in ("30x30", "160x120", "300x700", "900x200"):
        tk_root.geometry(size)
        tk_root.update()
    before = agenda.board.palette["surface"]
    attached.set_mode("dark")
    tk_root.update()
    assert agenda.board.palette["surface"] != before
    for colour in ("", "#ffffff", "#000000", "#ffff00", "danger"):
        fill, _warm, _strip, quiet = agenda.board.tone(colour)
        assert theme.contrast_ratio(agenda.board.palette["text"], fill) >= 4.5 and theme.contrast_ratio(quiet, fill) >= 4.5
    assert max(map(len, words(agenda))) < 320
    agenda.configure(state="disabled")
    tk_root.update()


# -- the month and its pop-up -----------------------------------------------------------------------------


def test_a_month_bar_goes_over_the_weeks(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, Event(1, "Fair", datetime.date(2026, 12, 18), datetime.date(2026, 12, 22), all_day=True), view="month")
    flats = [b.flat for b in agenda.board.fixed.blocks if b.item is not None]
    assert flats == ["r", "l"]
    view = agenda.board.view
    assert block(agenda, 1, 1)[0] < 5 and view.columns[1] < block(agenda, 1, 1)[2] <= view.columns[2]  # type: ignore[attr-defined]


def test_more_opens_the_day_and_the_keyboard_works_in_it(tk_root: tk.Tk) -> None:
    opened: list[Any] = []
    agenda = show(tk_root, *[Event(n, f"E{n}", at(22, 8 + n), at(22, 9 + n)) for n in range(10)], view="month", on_open=lambda event: opened.append(event.id))
    more = next(b for b in agenda.board.fixed.blocks if b.kind == "more")
    shown = sum(b.item is not None for b in agenda.board.fixed.blocks)
    assert f"{10 - shown} more" in words(agenda)
    send(agenda, "<ButtonPress-1>", more.left + 5, more.top + 5)
    send(agenda, "<ButtonRelease-1>", more.left + 5, more.top + 5)
    popup = agenda._popup
    assert popup is not None and popup.is_open and len(popup.panel.items) == 10
    popup.panel.event_generate("<Down>")
    popup.panel.event_generate("<Return>")
    tk_root.update()
    assert opened == [1] and not popup.is_open
    agenda._open_day(DAY)
    tk_root.update()  # the keyboard arrives with the next events
    agenda._popup.panel.event_generate("<Escape>")  # type: ignore[union-attr]
    tk_root.update()
    assert agenda._popup is not None and not agenda._popup.is_open
    agenda._open_day(DAY)
    agenda._popup.panel.choose(0)  # type: ignore[union-attr]
    assert agenda.view == "day" and agenda.date == DAY
    agenda.view = "month"
    tk_root.update()
    agenda._open_day(DAY)
    tk_root.destroy()  # with the pop-up open


# -- the mouse ------------------------------------------------------------------------------------------


def test_dragging_over_free_time_creates(tk_root: tk.Tk) -> None:
    made: list[tuple[D, D]] = []
    agenda = show(tk_root, on_create=lambda start, end: made.append((start, end)))
    drag(agenda, spot(agenda, 1, 9), spot(agenda, 1, 10.5))
    drag(agenda, spot(agenda, 1, 11), spot(agenda, 1, 10))  # upwards
    drag(agenda, spot(agenda, 1, 9), spot(agenda, 2, 10))
    assert made == [(at(22, 9), at(22, 11)), (at(22, 10), at(22, 11, 30)), (at(22, 9), at(23, 10, 30))]
    double_click(agenda, *spot(agenda, 0, 14))
    assert made[-1] == (at(21, 14), at(21, 14, 30))
    x, y = agenda.board.view.edges[1] + 9, agenda.board.view.bar_top + 6  # type: ignore[attr-defined]
    drag(agenda, (x, y), (agenda.board.view.edges[3] + 9, y))  # type: ignore[attr-defined]
    assert made[-1] == (at(22, 0), at(25, 0))


def test_dragging_moves_an_event_and_false_refuses(tk_root: tk.Tk) -> None:
    asked: list[tuple[Any, D, D]] = []
    agenda = show(tk_root, Event(1, "Move me", at(22, 10), at(22, 11)))
    hour, across = agenda.board.view.hour, agenda.board.view.edges[2] - agenda.board.view.edges[1]  # type: ignore[attr-defined]

    def go(down: float, right: float, drop: bool = True) -> None:
        left, top, stop, bottom = block(agenda, 1)
        x, y = (left + stop) / 2, (top + bottom) / 2
        drag(agenda, (x, y), (x + right, y + down), drop)

    go(hour * 1.4, across)
    assert (agenda.get(1).start, agenda.get(1).end) == (at(23, 11, 30), at(23, 12, 30))  # type: ignore[union-attr]
    agenda.on_move = lambda event, start, end: asked.append((event.id, start, end)) or False
    go(-hour, 0)
    assert asked == [(1, at(23, 10, 30), at(23, 11, 30))] and agenda.get(1).start == at(23, 11, 30)  # type: ignore[union-attr]
    go(-hour, 0, drop=False)
    assert agenda.board.find_withtag("ghost")
    send(agenda, "<Escape>")
    assert agenda.board.drag is None and not agenda.board.find_withtag("ghost")
    send(agenda, "<ButtonRelease-1>", 300, 300)
    assert len(asked) == 1


def test_dragging_an_edge_resizes(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, Event(1, "x", at(22, 10), at(22, 12)), Event(2, "Fair", DAY, DAY, all_day=True))
    hour = agenda.board.view.hour  # type: ignore[attr-defined]
    left, top, right, bottom = block(agenda, 1)
    middle = (left + right) / 2
    drag(agenda, (middle, bottom - 2), (middle, bottom - 2 + hour))
    assert agenda.get(1).end == at(22, 13)  # type: ignore[union-attr]
    drag(agenda, (middle, top + 1), (middle, top + 1 + 9 * hour))  # past the end: one slot is left
    assert (agenda.get(1).start, agenda.get(1).end) == (at(22, 12, 30), at(22, 13))  # type: ignore[union-attr]
    left, top, right, bottom = block(agenda, 2)
    drag(agenda, (right - 2, top + 9), (right + 2 * (right - left), top + 9))
    assert agenda.get(2).end == at(25, 0)  # type: ignore[union-attr]


def test_the_month_moves_by_days_and_keeps_the_time(tk_root: tk.Tk) -> None:
    made: list[tuple[D, D]] = []
    agenda = show(tk_root, Event(1, "x", at(22, 10), at(22, 12)), view="month", on_create=lambda start, end: made.append((start, end)))
    left, top, right, bottom = block(agenda, 1)
    drag(agenda, ((left + right) / 2, (top + bottom) / 2), cell(agenda, datetime.date(2026, 12, 10)))
    assert (agenda.get(1).start, agenda.get(1).end) == (at(10, 10), at(10, 12))  # type: ignore[union-attr]
    drag(agenda, cell(agenda, datetime.date(2026, 12, 16)), cell(agenda, datetime.date(2026, 12, 14)))
    assert made == [(at(14, 0), at(17, 0))]


def test_readonly_locked_and_disabled(tk_root: tk.Tk) -> None:
    calls: list[str] = []
    agenda = show(tk_root, Event(1, "x", at(22, 10), at(22, 12), editable=False), Event(2, "y", at(23, 10), at(23, 12)), on_open=lambda event: calls.append("open"),
                  on_create=lambda start, end: calls.append("create"), on_delete=lambda event: calls.append("delete"), on_move=lambda *_args: calls.append("move"))

    def try_all(key: int) -> None:
        left, top, right, bottom = block(agenda, key)
        middle = (left + right) / 2, (top + bottom) / 2
        drag(agenda, middle, (middle[0], middle[1] + 100))
        double_click(agenda, *middle)
        keys(agenda, "<Delete>", "<Alt-Down>")

    try_all(1)
    assert calls == ["open"]
    agenda.configure(state="readonly")
    try_all(2)
    drag(agenda, spot(agenda, 4, 9), spot(agenda, 4, 11))
    assert calls == ["open", "open"] and agenda.cget("state") == "readonly"
    agenda.configure(state="disabled")
    try_all(2)
    keys(agenda, "<Next>", "<Return>")
    assert calls == ["open", "open"] and agenda.date == DAY
    agenda.set_enabled(True)
    assert agenda.state == "readonly"


def test_an_event_that_changes_during_a_drag_ends_it(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, Event(1, "x", at(22, 10), at(22, 12)))
    left, top, right, bottom = block(agenda, 1)
    middle = (left + right) / 2, (top + bottom) / 2
    drag(agenda, middle, (middle[0], middle[1] + 90), drop=False)
    agenda.remove(1)
    send(agenda, "<ButtonRelease-1>", middle[0], middle[1] + 90)
    assert agenda.events == [] and agenda.board.drag is None


def test_callbacks_may_close_the_window_or_change_the_event(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, Event(1, "x", at(22, 10), at(22, 12)))
    agenda.on_move = lambda event, start, end: agenda.update(1, title="Mine")
    agenda.select(1)
    keys(agenda, "<Alt-Down>")
    assert agenda.get(1).title == "Mine" and agenda.get(1).start == at(22, 10)  # type: ignore[union-attr]
    agenda.on_move = lambda event, start, end: agenda.destroy()
    agenda.board.event_generate("<Alt-Down>")
    tk_root.update()
    assert not agenda.winfo_exists()


# -- the keyboard ----------------------------------------------------------------------------------------


def test_the_cursor_moves_extends_and_creates(tk_root: tk.Tk) -> None:
    made: list[tuple[D, D]] = []
    agenda = show(tk_root, on_create=lambda start, end: made.append((start, end)))
    keys(agenda, "<Down>", "<Right>", "<Shift-Down>", "<Shift-Down>", "<Return>")
    assert made == [(at(23, 8, 30), at(23, 10))]
    keys(agenda, "<Left>", "<Left>", "<Left>")
    assert agenda.date == datetime.date(2026, 12, 20)  # the week before
    keys(agenda, "<Home>", *["<Up>"] * 17, "<Shift-Left>", "<Return>")
    assert made[-1] == (at(19, 0), at(21, 0))  # in the all-day row
    keys(agenda, "<Key-t>", "<Next>")
    assert agenda.date == datetime.date(2026, 12, 29)
    agenda.view = "month"
    keys(agenda, "<Home>", "<Shift-End>", "<Down>", "<Shift-Up>", "<Return>")
    assert made[-1][1] - made[-1][0] == datetime.timedelta(days=8)
    agenda.view = "work_week"
    agenda.go_to("2026-12-25")
    keys(agenda, "<Right>")
    assert agenda.date == datetime.date(2026, 12, 28)


def test_tab_goes_through_the_events_and_then_leaves(tk_root: tk.Tk) -> None:
    seen: list[Any] = []
    opened: list[Any] = []
    agenda = show(tk_root, Event("b", "x", at(23, 20), at(23, 21)), Event("a", "x", at(21, 10), at(21, 12)), on_open=lambda event: opened.append(event.id),
                  on_select=lambda event: seen.append(event.id if event else None))
    keys(agenda, "<Tab>", "<Tab>", "<Return>")
    assert seen == ["a", "b"] and opened == ["b"]
    _left, top, _right, bottom = block(agenda, "b")
    assert top >= agenda.board.head and bottom <= agenda.board.winfo_height()  # it scrolled into view
    assert agenda._tab(1) is None
    keys(agenda, "<Shift-Tab>")
    assert agenda.selected is not None and agenda.selected.id == "a"
    keys(agenda, "<Escape>")
    assert agenda.selected is None and seen[-1] is None


def test_keys_move_resize_and_delete_the_selected_event(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, Event(1, "x", at(27, 10, 10), at(27, 11, 10)))
    agenda.on_delete = agenda.remove
    agenda.select(1)
    keys(agenda, "<Alt-Down>")
    assert agenda.get(1).start == at(27, 10, 30)  # type: ignore[union-attr]
    keys(agenda, "<Alt-Shift-Down>")
    assert agenda.get(1).end == at(27, 12)  # type: ignore[union-attr]
    keys(agenda, "<Alt-Right>")
    assert agenda.date == datetime.date(2026, 12, 28) and agenda.selected is agenda.get(1)  # the agenda goes with it
    keys(agenda, "<Delete>")
    assert agenda.events == [] and agenda.selected is None


def test_the_list_is_walked_with_the_arrows(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, *[Event(n, f"E{n}", at(1 + n, 9), at(1 + n, 10)) for n in range(28)], view="agenda", height=400)
    keys(agenda, "<Home>", "<Down>")
    assert agenda.selected.id == 1  # type: ignore[union-attr]
    keys(agenda, "<End>")
    assert agenda.selected.id == 27 and "E27" in words(agenda) and "E1" not in words(agenda)  # type: ignore[union-attr]
    agenda.events = []
    tk_root.update()
    assert "No events" in words(agenda)


# -- many events and a source ----------------------------------------------------------------------------


def test_only_events_on_show_cost_anything(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    start = D(2020, 1, 1)
    agenda = show(tk_root, *[Event(n, f"E{n}", start + datetime.timedelta(hours=7 * n), start + datetime.timedelta(hours=7 * n + 1)) for n in range(10000)],
                  date=datetime.date(2023, 5, 10))
    assert len(agenda.visible_items()) < 30
    drawn, looked = [], []
    draw, between = agenda.board.draw_event, agenda.store.between
    monkeypatch.setattr(agenda.board, "draw_event", lambda *args, **more: drawn.append(1) or draw(*args, **more))
    monkeypatch.setattr(agenda.store, "between", lambda *args: looked.append(1) or between(*args))
    left, top, right, bottom = block(agenda, agenda.board.moving.near(agenda.board.offset + 60, agenda.board.offset + 400)[0].item.event.id)  # type: ignore[union-attr]
    middle = (left + right) / 2, (top + bottom) / 2
    drag(agenda, middle, (middle[0] + 200, middle[1]), drop=False)
    drawn.clear()
    for step in range(10):
        send(agenda, "<B1-Motion>", middle[0] + 200, middle[1] + 30 * step)
    assert len(drawn) <= 20 and not looked  # only the preview is drawn again
    send(agenda, "<Escape>")
    agenda.view = "agenda"
    tk_root.update()
    drawn.clear()
    send(agenda, "<Button-5>", 300, 300)
    assert len(agenda.board.find_all()) < 200


def test_a_range_finds_long_events_that_began_before_it(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, Event("long", "x", D(2020, 1, 1), D(2030, 1, 1)), *[Event(n, "x", at(1 + n % 20, 1), at(1 + n % 20, 2)) for n in range(50)])
    assert [item.event.id for item in agenda.visible_items()] == ["long"]


def test_a_source_is_asked_once_for_each_range(tk_root: tk.Tk) -> None:
    asked: list[tuple[D, D]] = []

    def source(start: D, end: D) -> list[Event]:
        asked.append((start, end))
        return [Event(start.day, "Loaded", start + datetime.timedelta(hours=9), start + datetime.timedelta(hours=10))]

    agenda = show(tk_root, source=source)
    assert asked == [(at(21, 0), at(28, 0))] and "Loaded" in words(agenda)
    keys(agenda, "<Right>", "<Down>")
    agenda.go_to("2026-12-26")
    assert len(asked) == 1
    agenda.next()
    assert asked[-1] == (at(28, 0), D(2027, 1, 4)) and [event.id for event in agenda.events] == [28]
    agenda.refresh()
    assert len(asked) == 3
    with pytest.raises(ValueError, match="source"):
        agenda.events = []

    def fails(start: D, end: D) -> list[Event]:
        raise OSError("server away")

    agenda._source = fails
    with pytest.raises(OSError, match="server away"):
        agenda.next()
    tk_root.update()
    assert agenda.events == [] and agenda.header.title.cget("text") == agenda.title  # the new period, empty


# -- timezones --------------------------------------------------------------------------------------------


def zoned(*parts: int, fold: int = 0) -> D:
    return D(*parts, tzinfo=BERLIN, fold=fold)  # type: ignore[arg-type]


def test_times_with_and_without_a_timezone_do_not_mix(tk_root: tk.Tk) -> None:
    naive, aware = Event(1, "x", at(22, 9), at(22, 10)), Event(2, "y", zoned(2026, 12, 22, 9), zoned(2026, 12, 22, 10))
    with pytest.raises(ValueError, match="event 2 must not have a timezone"):
        Agenda(tk_root, [naive, aware])
    with pytest.raises(ValueError, match="event 1 must have a timezone"):
        Agenda(tk_root, [naive], tz=BERLIN)
    agenda = show(tk_root, naive, Event(3, "whole", DAY, DAY, all_day=True))
    with pytest.raises(ValueError, match="timezone"):
        agenda.add(aware)
    agenda.remove(1)
    agenda.add(aware)  # only the all-day event is left, which goes with both
    assert agenda.selection[0].utcoffset() is not None


def test_events_are_shown_in_the_zone_and_keep_their_own(tk_root: tk.Tk) -> None:
    utc = datetime.UTC
    agenda = show(tk_root, Event(1, "x", D(2026, 12, 22, 23, 30, tzinfo=utc), D(2026, 12, 23, 0, 30, tzinfo=utc)), tz="Europe/Berlin")
    item = agenda.visible_items()[0]
    assert (item.start, item.finish) == (at(23, 0, 30), at(23, 1, 30))
    agenda.select(1)
    keys(agenda, "<Alt-Down>")
    moved = agenda.get(1)
    assert moved is not None and moved.start == D(2026, 12, 23, 0, 0, tzinfo=utc) and moved.start.tzinfo is utc
    assert agenda.visible_range[0] == zoned(2026, 12, 21)


def test_the_clock_changes_lose_nothing(tk_root: tk.Tk) -> None:
    twice = Event(1, "back", zoned(2026, 10, 25, 2, 30), zoned(2026, 10, 25, 2, 15, fold=1))  # 45 minutes, "earlier" on the wall
    agenda = show(tk_root, twice, tz=BERLIN, date=datetime.date(2026, 10, 25))
    item = agenda.visible_items()[0]
    assert item.end - item.start == datetime.timedelta(minutes=45) and "2:15" in agenda.details(item)
    agenda.select(1)
    keys(agenda, "<Alt-Shift-Up>", "<Alt-Shift-Down>", "<Alt-Up>", "<Alt-Down>", "<Alt-Left>")
    changed = agenda.get(1)
    assert changed is not None and changed.end.astimezone(datetime.UTC) >= changed.start.astimezone(datetime.UTC)
    agenda.events = [Event(2, "spring", zoned(2026, 3, 28, 2, 30), zoned(2026, 3, 28, 3, 30))]
    agenda.go_to("2026-03-28")
    agenda.select(2)
    keys(agenda, "<Alt-Right>")  # 02:30 does not exist on the 29th
    moved = agenda.get(2)
    assert moved is not None and moved.start == zoned(2026, 3, 29, 3, 30)
    assert moved.end.astimezone(datetime.UTC) - moved.start.astimezone(datetime.UTC) == datetime.timedelta(hours=1)
    assert agenda.selected is moved


@pytest.mark.parametrize("day", [D.min, D.max])
def test_aware_times_at_the_ends_of_the_calendar(tk_root: tk.Tk, day: D) -> None:
    for zone in (datetime.timezone(datetime.timedelta(hours=14)), datetime.timezone(datetime.timedelta(hours=-12))):
        moment = day.replace(tzinfo=zone)
        for tz in (BERLIN, None):
            agenda = Agenda(tk_root, [Event(1, "x", moment, moment)], tz=tz, date=day.date())
            agenda.pack()
            tk_root.update()
            agenda.select(1)
            assert agenda.selected is not None and len(agenda.visible_range) == 2
            agenda.destroy()


def test_the_tooltip_has_all_the_details(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, Event(1, "A title that is far too long for its box in a week", at(22, 22), at(23, 2), location="Room 4"))
    left, top, right, bottom = block(agenda, 1)
    agenda.see(1)
    left, top, right, bottom = block(agenda, 1)
    send(agenda, "<Motion>", (left + right) / 2, (top + bottom) / 2)
    text = agenda.board.tip.text()
    assert text == "A title that is far too long for its box in a week\nTue 22 Dec 2026, 22:00 \u2013 Wed 23 Dec 2026, 02:00\nRoom 4"


def test_closing_during_a_drag_leaves_nothing_behind(tk_root: tk.Tk) -> None:
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *error: errors.append(error)  # type: ignore[method-assign]
    agenda = show(tk_root, Event(1, "x", at(22, 10), at(22, 12)))
    left, top, right, bottom = block(agenda, 1)
    middle: tuple[float, float] = ((left + right) / 2, (top + bottom) / 2)
    drag(agenda, middle, (middle[0], agenda.board.winfo_height() - 2), drop=False)  # it is scrolling
    close: Callable[[], None] = tk_root.destroy
    close()
    assert errors == []


def test_a_drag_at_the_edge_of_a_slow_display_leaves_time_for_other_work(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    agenda = show(tk_root, height=500)
    board, draw, drawn = agenda.board, agenda.board.draw, []

    def slow(*arguments: Any) -> None:
        time.sleep(0.06)  # longer than the time between two steps
        drawn.append(1)
        if len(drawn) >= 25:
            board.drag = None  # ends an update that would never return
        draw(*arguments)

    board.scroll_command("moveto", "0.0")
    tk_root.update()
    start = spot(agenda, 0, 1)
    monkeypatch.setattr(board, "draw", slow)
    drag(agenda, start, (start[0], board.winfo_height() - 3), drop=False)
    assert board.drag is not None and len(drawn) < 25
    send(agenda, "<ButtonRelease-1>", start[0], board.winfo_height() - 3)
