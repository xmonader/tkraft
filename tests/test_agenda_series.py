"""Events that repeat in the Agenda: every view, the scopes of a move, a resize, an edit and a deletion, and what they store."""

from __future__ import annotations

import datetime
import itertools
import tkinter as tk
from dataclasses import replace
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from tkraft import agenda as agendas
from tkraft import agenda_series as series
from tkraft.agenda import Agenda, Event, Occurrence
from tkraft.recurrence import Rule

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


def daily(rule: str = "FREQ=DAILY", **fields: Any) -> Event:
    values: dict[str, Any] = {"id": "s", "title": "Stand-up", "start": at(21, 9), "end": at(21, 10), "repeat": rule}
    values.update(fields)
    return Event(**values)


def shown(agenda: Agenda) -> list[tuple[int, int, str]]:
    """The day, hour and title of everything in the week on show."""
    return [(item.start.day, item.start.hour, item.event.title) for item in agenda.visible_items()]


def occurrence(agenda: Agenda, day: int, key: Any = "s", hour: int = 9) -> Event:
    found = agenda.get(Occurrence(key, at(day, hour)))
    assert found is not None, day
    return found


def send(agenda: Agenda, sequence: str, x: float = 0, y: float = 0) -> None:
    agenda.board.event_generate(sequence, x=round(x), y=round(y))
    agenda.board.update()


def middle(agenda: Agenda, key: Any) -> tuple[float, float]:
    board = agenda.board
    board.arrange()
    for layer, down in ((board.fixed, 0), (board.moving, board.head - board.offset)):
        for block in layer.blocks:
            if block.item is not None and block.item.event.id == key:
                return (block.left + block.right) / 2, (block.top + block.bottom) / 2 + down
    raise AssertionError(f"{key} is not on show")


def drag(agenda: Agenda, key: Any, dx: float = 0, dy: float = 0) -> None:
    x, y = middle(agenda, key)
    send(agenda, "<ButtonPress-1>", x, y)
    send(agenda, "<B1-Motion>", x + 6, y + 6)
    send(agenda, "<B1-Motion>", x + dx, y + dy)
    send(agenda, "<ButtonRelease-1>", x + dx, y + dy)


def day_wide(agenda: Agenda) -> float:
    view = agenda.board.view
    return view.edges[1] - view.edges[0]  # type: ignore[attr-defined]


def hour_high(agenda: Agenda) -> float:
    return agenda.board.view.hour  # type: ignore[attr-defined]


def test_the_occurrences_are_in_every_view(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, daily("FREQ=WEEKLY;BYDAY=MO,WE;COUNT=20"))
    assert shown(agenda) == [(21, 9, "Stand-up"), (23, 9, "Stand-up")]
    assert [event.id for event in agenda.events] == ["s"]  # one is stored
    assert "Repeats" in agenda.details(agenda.visible_items()[0])
    for view, count in (("day", 0), ("work_week", 2), ("month", 4), ("agenda", 4)):
        agenda.view = view
        tk_root.update()
        assert len(agenda.visible_items()) >= count, view
    agenda.view = "week"
    agenda.next()
    assert [item.start.day for item in agenda.visible_items()] == [28, 30]


def test_an_all_day_series_and_one_that_runs_over_midnight(tk_root: tk.Tk) -> None:
    holiday = Event("h", "Rota", datetime.date(2026, 12, 21), datetime.date(2026, 12, 22), all_day=True, repeat=Rule("DAILY", interval=3))
    night = Event("n", "Night", at(14, 22), at(15, 2), repeat="FREQ=DAILY")
    agenda = show(tk_root, holiday, night)
    found = [(item.event.id.series, item.start.day, item.end.day) for item in agenda.visible_items()]
    assert ("h", 21, 23) in found and ("h", 24, 26) in found and ("h", 27, 29) in found
    assert ("n", 20, 21) in found  # the one that began the day before the week


def test_nine_stays_nine_in_the_zone_of_the_event(tk_root: tk.Tk) -> None:
    start = D(2026, 3, 27, 9, tzinfo=BERLIN)
    agenda = show(tk_root, Event(1, "x", start, start.replace(hour=10), repeat="FREQ=DAILY"), date="2026-03-27", tz="Europe/Berlin")
    assert [item.start.hour for item in agenda.visible_items()][:4] == [9, 9, 9]
    agenda.tz_events = None
    other = show(tk_root, Event(1, "x", start, start.replace(hour=10), repeat="FREQ=DAILY"), date="2026-03-30", tz="UTC")
    assert {item.start.hour for item in other.visible_items()} == {7}  # summer time began on the 29th


def test_a_drag_moves_one_occurrence_by_default(tk_root: tk.Tk) -> None:
    moves, stored = [], []
    agenda = show(tk_root, daily(), on_move=lambda event, start, end: moves.append((event.id, start, agenda.scope)),
                  on_series=lambda put, removed: stored.append((put, removed)))
    key = Occurrence("s", at(23, 9))
    drag(agenda, key, dy=2 * hour_high(agenda))
    assert moves == [(key, at(23, 11), "this")] and agenda.scope is None
    assert (23, 11, "Stand-up") in shown(agenda) and (23, 9, "Stand-up") not in shown(agenda) and (24, 9, "Stand-up") in shown(agenda)
    assert agenda.get("s").repeat.exceptions == {at(23, 9)}
    detached = agenda.get(key)
    assert detached.repeat is None and detached.start == at(23, 11) and agenda.series_of(key) is None and agenda.selected is detached
    assert [event.id for event in stored[0][0]] == ["s", key] and stored[0][1] == []
    drag(agenda, key, dy=hour_high(agenda))  # it is an event of its own now
    assert agenda.get(key).start == at(23, 12) and len(stored) == 1


@pytest.mark.parametrize(("scope", "starts"), [
    ("this", [(21, 9), (22, 9), (23, 11), (24, 9), (25, 9), (26, 9), (27, 9)]),
    ("following", [(21, 9), (22, 9), (23, 11), (24, 11), (25, 11), (26, 11), (27, 11)]),
    ("all", [(21, 11), (22, 11), (23, 11), (24, 11), (25, 11), (26, 11), (27, 11)]),
])
def test_on_scope_decides_what_a_move_means(tk_root: tk.Tk, scope: str, starts: list[tuple[int, int]]) -> None:
    asked = []
    agenda = show(tk_root, daily(), on_scope=lambda event, action: asked.append((event.id.start, action)) or scope)
    drag(agenda, Occurrence("s", at(23, 9)), dy=2 * hour_high(agenda))
    assert [(day, hour) for day, hour, _title in shown(agenda)] == starts and asked == [(at(23, 9), "move")]
    assert agenda.selected is not None and agenda.selected.start == at(23, 11)


def test_a_resize_and_a_refusal(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, daily(), on_scope=lambda event, action: "all" if action == "resize" else None)
    key = Occurrence("s", at(23, 9))
    agenda.select(key)
    agenda.board.event_generate("<Alt-Shift-Down>")
    tk_root.update()
    assert {item.finish.minute for item in agenda.visible_items()} == {30}
    drag(agenda, key, dy=2 * hour_high(agenda))  # on_scope gives up the move
    assert {item.start.hour for item in agenda.visible_items()} == {9} and agenda.get("s").repeat.exceptions == frozenset()


def test_on_move_can_refuse_an_occurrence(tk_root: tk.Tk) -> None:
    before = daily()
    agenda = show(tk_root, before, on_move=lambda *a: False)
    drag(agenda, Occurrence("s", at(23, 9)), dy=2 * hour_high(agenda))
    assert agenda.events == [before] and agenda.scope is None


def test_alt_arrows_move_all_to_another_day(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, daily("FREQ=WEEKLY;BYDAY=MO,WE"), on_scope=lambda event, action: "all")
    agenda.select(Occurrence("s", at(21, 9)))
    agenda.board.event_generate("<Alt-Right>")
    tk_root.update()
    assert [day for day, _hour, _title in shown(agenda)] == [22, 24]
    assert agenda.get("s").repeat.text == "FREQ=WEEKLY;BYDAY=TU,TH;WKST=TU"
    assert agenda.selected is not None and agenda.selected.start == at(22, 9)
    agenda.board.event_generate("<Alt-Right>")  # the selection went along, so this moves them again
    tk_root.update()
    assert [day for day, _hour, _title in shown(agenda)] == [23, 25]


def test_an_edit_for_each_scope(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, daily(location="Room 1"))
    one = agenda.update(Occurrence("s", at(22, 9)), title="Only this")
    assert one.id == Occurrence("s", at(22, 9)) and agenda.get("s").title == "Stand-up"
    agenda.update(Occurrence("s", at(24, 9)), scope="following", title="From here", location="Room 2")
    assert [title for _day, _hour, title in shown(agenda)] == ["Stand-up", "Only this", "Stand-up", "From here", "From here", "From here", "From here"]
    assert agenda.get("s").location == "Room 1" and agenda.get("s").repeat.until == at(24, 8, 59).replace(second=59)
    tail = Occurrence("s", at(24, 9))
    agenda.update(Occurrence(tail, at(26, 9)), scope="all", title="Renamed")
    assert [title for _day, _hour, title in shown(agenda)][3:] == ["Renamed"] * 4
    agenda.update("s", title="Old part")  # the series itself is updated as before
    assert shown(agenda)[0][2] == "Old part"


def test_following_keeps_the_count(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, daily("FREQ=DAILY;COUNT=5"))
    agenda.update(Occurrence("s", at(23, 9)), scope="following", start=at(23, 14), end=at(23, 15))
    assert [(day, hour) for day, hour, _title in shown(agenda)] == [(21, 9), (22, 9), (23, 14), (24, 14), (25, 14)]


def test_moving_all_keeps_skipped_and_changed_occurrences(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, daily())
    agenda.remove(Occurrence("s", at(22, 9)))
    agenda.update(Occurrence("s", at(23, 9)), title="Changed")
    agenda.update(Occurrence("s", at(24, 9)), scope="all", start=at(25, 9), end=at(25, 10))  # a day later
    assert shown(agenda) == [(22, 9, "Stand-up"), (23, 9, "Changed"), (25, 9, "Stand-up"), (26, 9, "Stand-up"), (27, 9, "Stand-up")]
    assert len({item.event.id for item in agenda.visible_items()}) == 5


def test_a_changed_occurrence_does_not_meet_another_when_all_move(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, daily())
    agenda.update(Occurrence("s", at(23, 9)), title="Changed")
    agenda.update(Occurrence("s", at(24, 9)), scope="all", start=at(25, 9), end=at(25, 10))
    found = shown(agenda)
    assert (23, 9, "Changed") in found and (23, 9, "Stand-up") in found
    assert len({item.event.id for item in agenda.visible_items()}) == len(found)


def test_a_rule_that_cannot_say_the_day_refuses(tk_root: tk.Tk) -> None:
    before = daily("FREQ=MONTHLY;BYMONTHDAY=21,28")
    agenda = show(tk_root, before)
    with pytest.raises(ValueError, match="cannot say"):
        agenda.update(Occurrence("s", at(21, 9)), scope="all", start=at(22, 9), end=at(22, 10))
    agenda.board.event_generate("<Escape>")
    agenda.on_scope = lambda event, action: "all"
    agenda.select(Occurrence("s", at(21, 9)))
    agenda.board.event_generate("<Alt-Right>")
    tk_root.update()
    assert agenda.events == [before]


@pytest.mark.parametrize(("scope", "days"), [("this", [21, 23, 24, 25, 26, 27]), ("following", [21]), ("all", [])])
def test_the_delete_key_and_its_scope(tk_root: tk.Tk, scope: str, days: list[int]) -> None:
    heard: list[Any] = []

    def delete(event: Event) -> None:
        heard.append(agenda.scope)
        agenda.remove(event)

    agenda = show(tk_root, daily(), on_delete=delete, on_scope=lambda event, action: scope,
                  on_series=lambda put, removed: heard.append((len(put), removed)))
    agenda.select(Occurrence("s", at(22, 9)))
    agenda.board.event_generate("<Delete>")
    tk_root.update()
    assert [day for day, _hour, _title in shown(agenda)] == days and heard[0] == scope and len(heard) == 2 and agenda.scope is None
    assert agenda.selected is None


def test_delete_all_takes_the_changed_ones_too_and_the_last_one_takes_the_series(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, daily("FREQ=DAILY;COUNT=2"), Event("other", "o", at(22, 12), at(22, 13)))
    agenda.update(Occurrence("s", at(22, 9)), title="Changed")
    agenda.remove(Occurrence("s", at(21, 9)), scope="all")
    assert [event.id for event in agenda.events] == ["other"]
    agenda.add(daily("FREQ=DAILY;COUNT=2"))
    agenda.remove(Occurrence("s", at(21, 9)))
    agenda.remove(Occurrence("s", at(22, 9)))
    assert [event.id for event in agenda.events] == ["other"]


def test_giving_up_a_deletion(tk_root: tk.Tk) -> None:
    deleted: list[Any] = []
    agenda = show(tk_root, daily(), on_delete=deleted.append, on_scope=lambda event, action: None)
    agenda.select(Occurrence("s", at(22, 9)))
    agenda.board.event_generate("<Delete>")
    tk_root.update()
    assert not deleted


def test_ids_select_and_see(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, daily())
    agenda.select("s")
    assert agenda.selected == occurrence(agenda, 21)
    assert agenda.get(Occurrence("s", at(21, 8))) is None and agenda.get(Occurrence("s", at(1, 9))) is None
    assert agenda.get(Occurrence("x", at(21, 9))) is None and agenda.get(Occurrence("s", DAY)) is None
    agenda.go_to(datetime.date(2027, 3, 1))
    agenda.select(Occurrence("s", at(23, 9)))
    assert agenda.date == datetime.date(2026, 12, 23)
    agenda.see("s")


def test_a_source_gives_series(tk_root: tk.Tk) -> None:
    calls: list[Any] = []
    agenda = show(tk_root, source=lambda low, high: calls.append(low) or [daily()])
    assert len(shown(agenda)) == 7
    agenda.next()
    assert len(shown(agenda)) == 7 and len(calls) == 2


@pytest.mark.parametrize("change", ["remove", "update", "scope"])
def test_a_series_changed_during_a_drag_or_a_question(tk_root: tk.Tk, change: str) -> None:
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *a: errors.append(a)

    def ask(event: Event, action: str) -> str:
        agenda.remove("s")
        return "all"

    agenda = show(tk_root, daily())
    key = Occurrence("s", at(23, 9))
    x, y = middle(agenda, key)
    send(agenda, "<ButtonPress-1>", x, y)
    send(agenda, "<B1-Motion>", x + 6, y + 6)
    send(agenda, "<B1-Motion>", x, y + 2 * hour_high(agenda))
    if change == "remove":
        agenda.remove("s")
    elif change == "update":
        agenda.update("s", title="other")
    else:
        agenda.on_scope = ask
    send(agenda, "<ButtonRelease-1>", x, y + 2 * hour_high(agenda))
    assert not errors and [event.start for event in agenda.events] == ([at(21, 9)] if change == "update" else [])


def test_a_change_to_another_event_keeps_the_drag(tk_root: tk.Tk) -> None:
    agenda = show(tk_root, daily())
    key = Occurrence("s", at(23, 9))
    x, y = middle(agenda, key)
    send(agenda, "<ButtonPress-1>", x, y)
    send(agenda, "<B1-Motion>", x + 6, y + 6)
    send(agenda, "<B1-Motion>", x, y + 2 * hour_high(agenda))
    agenda.add(Event(9, "other", at(22, 15), at(22, 16)))
    tk_root.update()  # drawn again with the new event
    send(agenda, "<ButtonRelease-1>", x, y + 2 * hour_high(agenda))
    assert agenda.get(key).start == at(23, 11)


def test_bad_values_are_refused(tk_root: tk.Tk) -> None:
    for bad in (lambda: daily("FREQ=HOURLY"), lambda: daily(repeat=3), lambda: daily("FREQ=DAILY;UNTIL=20270101T000000Z"),
                lambda: Event(1, "x", DAY, DAY, all_day=True, repeat="FREQ=DAILY;UNTIL=20270101T000000")):
        with pytest.raises(ValueError):
            bad()
    agenda = show(tk_root, daily(), Event(9, "plain", at(22, 15), at(22, 16)))
    key = Occurrence("s", at(23, 9))
    for bad in (lambda: agenda.remove(9, scope="all"), lambda: agenda.remove("s", scope="this"), lambda: agenda.update(key, scope="every", title="x"),
                lambda: agenda.update(key, repeat="FREQ=WEEKLY"), lambda: agenda.add(Event(key, "x", at(1, 1), at(1, 2)))):
        with pytest.raises(ValueError):
            bad()
    assert len(agenda.events) == 2
    agenda.on_scope = lambda event, action: "everything"
    with pytest.raises(ValueError, match="on_scope"):
        agenda.apply(agenda.store.item(key), "move", at(23, 11), at(23, 12))
    drag(agenda, 9, dy=hour_high(agenda))  # an event that does not repeat is not asked about
    assert agenda.get(9).start == at(22, 16)


def _moved_all(text, start, index, delta, exceptions=()):
    """The starts before and after the occurrence number ``index`` of a series, and all with it, moved by ``delta``."""
    whole = Event(1, "a", start, start + datetime.timedelta(hours=1), repeat=Rule.parse(text, exceptions=exceptions))
    found = list(itertools.islice(whole.repeat.occurrences(start), index + 1))[index]
    old = series.instance(whole, found)
    new = replace(old, start=old.start + delta, end=old.end + delta)
    made = series.change(whole, old, new, "all", [whole]).put[0]
    return [list(itertools.islice(one.repeat.occurrences(one.start), 8)) for one in (whole, made)]


@pytest.mark.parametrize("delta", [datetime.timedelta(hours=2), datetime.timedelta(days=1, hours=1), datetime.timedelta(hours=-3)])
@pytest.mark.parametrize("text", ["FREQ=DAILY;UNTIL=20260305T090000", "FREQ=WEEKLY;UNTIL=20260316T090000"])
def test_moving_all_takes_until_along(text, delta):
    before, after = _moved_all(text, datetime.datetime(2026, 3, 2, 9), 0, delta)
    assert after == [one + delta for one in before]


@pytest.mark.parametrize("text, start, delta, left_out", [
    ("FREQ=MONTHLY;BYDAY=2TU;COUNT=6", datetime.datetime(2026, 3, 10, 9), datetime.timedelta(days=1), datetime.datetime(2026, 4, 14, 9)),
    ("FREQ=MONTHLY;COUNT=5", datetime.datetime(2026, 1, 15, 9), datetime.timedelta(days=18), datetime.datetime(2026, 2, 15, 9)),
    ("FREQ=YEARLY;COUNT=5", datetime.datetime(2027, 1, 15, 9), datetime.timedelta(days=60), datetime.datetime(2028, 1, 15, 9)),
])
def test_moving_all_keeps_a_deleted_occurrence_deleted(text, start, delta, left_out):
    _before, plain = _moved_all(text, start, 0, delta)
    _before, after = _moved_all(text, start, 0, delta, [left_out])
    index = list(Rule.parse(text).occurrences(start)).index(left_out)
    assert after == plain[:index] + plain[index + 1:]


def test_moving_all_of_a_monthly_series_puts_the_dragged_one_where_it_was_dropped():
    start = datetime.datetime(2026, 2, 27, 9)
    before, after = _moved_all("FREQ=MONTHLY;COUNT=4", start, 1, datetime.timedelta(days=3))
    assert before[1] + datetime.timedelta(days=3) in after
