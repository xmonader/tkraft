"""The planner of the examples, driven the way a person uses it."""

import datetime
import json
import runpy
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from driving import button, wait_for, widgets
from tkraft import agenda, buttons, dialogs, feedback

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "planner.py"
MONDAY = datetime.date.today() - datetime.timedelta(days=datetime.date.today().weekday())


def at(day: int, hour: int, minute: int = 0) -> datetime.datetime:
    return datetime.datetime.combine(MONDAY + datetime.timedelta(days=day), datetime.time(hour, minute))


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


@pytest.fixture
def answers(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What the user answers to a question (``confirm``), and the questions that were ``asked``."""
    given: dict[str, Any] = {"confirm": True, "asked": []}
    monkeypatch.setattr(dialogs, "confirm", lambda _root, title, detail="", **_options: bool(given["asked"].append((title, detail))) or given["confirm"])
    return given


def start(root: tk.Tk, path: Path) -> Any:
    program = runpy.run_path(str(EXAMPLE), run_name="example")
    program["theme"].attach(root, {"mode": "light"})
    app = program["Planner"](root, path)
    root.geometry("1180x780")
    root.deiconify()
    root.update()
    return app


def stored(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))["events"]


def messages(root: tk.Tk) -> list[str]:
    return [str(w.cget("text")) for w in widgets(root) if type(w) is tk.Label and w.winfo_ismapped() and str(w.cget("text")).endswith(".")]


def press_keys(app: Any, *sequences: str) -> None:
    app.calendar.board.focus_force()
    app.calendar.board.update()
    for sequence in sequences:
        app.calendar.board.event_generate(sequence)
        app.calendar.board.update()


def test_a_new_event_goes_from_the_form_into_the_calendar_and_the_file(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "plans" / "planner.json"
    app = start(tk_root, path)
    assert len(app.calendar.events) == 7 and app.calendar.view == "week" and not path.exists()
    button(tk_root, "New event").invoke()
    tk_root.update()
    assert app.drawer.is_open and app.drawer.title == "New event" and app.remove.cget("state") == "disabled"
    app.title.value = "  Piano lesson "
    app.place.value = "Music school"
    app.days[0].value = app.days[1].value = MONDAY + datetime.timedelta(days=9)
    app.times[0].value, app.times[1].value = datetime.time(17), datetime.time(17, 45)
    app.kind.choose(1)
    button(tk_root, "Save event").invoke()
    tk_root.update()
    made = app.calendar.get(8)
    assert (made.title, made.start, made.end, made.all_day, made.colour, made.location) == ("Piano lesson", at(9, 17), at(9, 17, 45), False, "success", "Music school")
    assert not app.drawer.is_open and app.calendar.selected is made and app.calendar.date == MONDAY + datetime.timedelta(days=9), "the calendar goes to its week"
    assert stored(path)[-1] == {"id": 8, "title": "Piano lesson", "start": at(9, 17).isoformat(), "end": at(9, 17, 45).isoformat(), "all_day": False,
                                "colour": "success", "location": "Music school"}
    assert load_again(path) == (app.calendar.events, "") and len(app.calendar.events) == 8
    assert errors == []


def load_again(path: Path) -> tuple[list[Any], str]:
    """What the program reads from the file when it starts the next time."""
    return runpy.run_path(str(EXAMPLE), run_name="example")["load"](path)


def test_a_range_chosen_in_the_calendar_fills_the_form(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    app = start(tk_root, tmp_path / "planner.json")
    app.create(at(1, 10), at(1, 11, 30))
    assert (app.days[0].value, app.times[0].value, app.days[1].value, app.times[1].value) == (at(1, 0).date(), datetime.time(10), at(1, 0).date(), datetime.time(11, 30))
    assert app.all_day.value is False and app.times[0].cget("state") == "normal"
    app.drawer.close()
    app.create(at(2, 0), at(5, 0))  # three whole days, as the month view gives them
    assert app.all_day.value is True and (app.days[0].value, app.days[1].value) == (at(2, 0).date(), at(4, 0).date())
    assert app.times[0].cget("state") == "disabled" and app.times[1].cget("state") == "disabled"
    app.title.value = "Hiking"
    button(tk_root, "Save event").invoke()
    made = app.calendar.get(8)
    assert made.all_day and (made.start, made.end) == (at(2, 0), at(5, 0))
    assert [(event["all_day"], event["end"]) for event in stored(tmp_path / "planner.json") if event["id"] == 8] == [(True, at(5, 0).isoformat())]
    assert errors == []


def test_an_event_is_opened_changed_and_saved_under_its_number(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "planner.json"
    app = start(tk_root, path)
    app.calendar.select(2)
    press_keys(app, "<Return>")  # Enter opens the selected event, as a double click does
    assert app.drawer.is_open and app.drawer.title == "Change the event" and app.remove.cget("state") == "normal"
    assert (app.title.value, app.place.value, app.kind.value, app.all_day.value) == ("Lunch with Noor", "Cafe Lumen", "Home", False)
    assert (app.times[0].value, app.times[1].value) == (datetime.time(13), datetime.time(14, 30))
    app.title.value = "Lunch with Noor and Sam"
    app.times[1].value = datetime.time(15)
    app.kind.choose(0)
    button(tk_root, "Save event").invoke()
    changed = app.calendar.get(2)
    assert (changed.title, changed.end, changed.colour) == ("Lunch with Noor and Sam", at(1, 15), "accent") and len(app.calendar.events) == 7
    assert [event["title"] for event in stored(path) if event["id"] == 2] == ["Lunch with Noor and Sam"]
    app.open(app.calendar.get(7))
    assert app.all_day.value is True and (app.days[0].value, app.days[1].value) == (at(2, 0).date(), at(3, 0).date()), "the last day of the conference, not the day after"
    assert errors == []


def test_an_event_moved_in_the_calendar_is_saved(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "planner.json"
    app = start(tk_root, path)
    app.calendar.select(1)
    press_keys(app, "<Alt-Down>")  # half an hour later
    assert app.calendar.get(1).start == at(0, 9, 30)
    wait_for(tk_root, path.exists)
    assert stored(path)[0]["start"] == at(0, 9, 30).isoformat() and stored(path)[0]["end"] == at(0, 10, 30).isoformat()
    press_keys(app, "<Alt-Right>")  # a day later
    wait_for(tk_root, lambda: stored(path)[0]["start"] == at(1, 9, 30).isoformat())
    assert errors == []


def test_the_views_show_the_same_events(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    app = start(tk_root, tmp_path / "planner.json")
    switch = next(w for w in widgets(tk_root) if isinstance(w, buttons.ButtonGroup) and "Month" in w.items)
    for index, view in enumerate(("day", "work_week", "week", "month", "agenda")):
        switch.choose(index)
        tk_root.update()
        assert app.calendar.view == view
        if view == "week":
            assert len(app.calendar.visible_items()) == 7
    today = datetime.date.today()  # the list shows one month, and the week may run into the next or the last one
    in_month = [event for event in app.calendar.events if (today.year, today.month) in {(day.year, day.month) for day in (event.start, event.end)}]
    assert len(app.calendar.visible_items()) == len(in_month)
    button(tk_root, "Today").invoke()
    assert app.calendar.date == datetime.date.today()
    assert errors == []


@pytest.mark.parametrize("wrong, message", [
    ({"title": "   "}, "This is needed."),
    ({"last_day": None}, "This is needed."),
    ({"last_time": None}, "Give both times, or switch on All day."),
    ({"last_time": datetime.time(9)}, "An event ends after it starts."),
    ({"last_time": datetime.time(8)}, "An event ends after it starts."),
    ({"last_day": MONDAY - datetime.timedelta(days=1), "whole": True}, "An event ends after it starts."),
])
def test_an_event_that_cannot_be_is_refused_with_a_message(wrong: dict[str, Any], message: str, tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "planner.json"
    app = start(tk_root, path)
    app.open(app.calendar.get(1))  # Monday from 9 to 10
    if "title" in wrong:
        app.title.value = wrong["title"]
    if "last_day" in wrong:
        app.days[1].value = wrong["last_day"]
    if "last_time" in wrong:
        app.times[1].value = wrong["last_time"]
    app.all_day.value = wrong.get("whole", False)
    before = app.calendar.events
    button(tk_root, "Save event").invoke()
    tk_root.update()
    assert app.calendar.events == before and app.drawer.is_open and not path.exists()
    assert messages(tk_root) == [message]
    app.drawer.close()
    tk_root.update()  # the field loses the keyboard now, not after the form has opened again
    button(tk_root, "New event").invoke()
    tk_root.update()
    assert app.title.value == "" and messages(tk_root) == [], "the form opens without the messages of the last time"
    assert errors == []


def test_whole_days_need_no_times_and_may_be_one_day(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    app = start(tk_root, tmp_path / "planner.json")
    app.open(app.calendar.get(1))
    app.all_day.toggle()
    app.times[0].value = app.times[1].value = None
    button(tk_root, "Save event").invoke()
    assert app.calendar.get(1).all_day and (app.calendar.get(1).start, app.calendar.get(1).end) == (at(0, 0), at(1, 0)) and not app.drawer.is_open
    assert errors == []


def test_an_event_is_deleted_only_after_a_yes(tk_root: tk.Tk, tmp_path: Path, errors: list[Any], answers: dict[str, Any]) -> None:
    path = tmp_path / "planner.json"
    app = start(tk_root, path)
    answers["confirm"] = False
    app.calendar.select(3)
    press_keys(app, "<Delete>")
    assert answers["asked"] == [("Delete Design review?", f"{agenda.long_date(at(2, 0).date())}, 10:00 – 12:00")]
    assert len(app.calendar.events) == 7 and not path.exists()
    answers["confirm"] = True
    press_keys(app, "<Delete>")
    assert app.calendar.get(3) is None and sorted(event["id"] for event in stored(path)) == [1, 2, 4, 5, 6, 7]
    app.open(app.calendar.get(7))
    button(tk_root, "Delete").invoke()
    assert answers["asked"][-1] == ("Delete Conference in Lisbon?", f"{agenda.long_date(at(2, 0).date())} to {agenda.long_date(at(3, 0).date())}") and app.calendar.get(7) is None and not app.drawer.is_open
    assert sorted(event["id"] for event in stored(path)) == [1, 2, 4, 5, 6]
    assert errors == []


GOOD = {"id": 4, "title": "Launch", "start": "2026-11-02T09:00:00", "end": "2026-11-02T10:00:00", "all_day": False, "colour": "danger", "location": "Pad 39A"}


@pytest.mark.parametrize("content", [
    "[",
    '{"plans": []}',
    json.dumps({"events": [{**GOOD, "start": "after breakfast"}]}),
    json.dumps({"events": [{**GOOD, "end": "2026-11-01T10:00:00"}]}),
    json.dumps({"events": [{**GOOD, "colour": "no such colour"}]}),
    json.dumps({"events": [{**GOOD, "start": "2026-11-02T09:00:00+01:00", "end": "2026-11-02T10:00:00+01:00"}]}),
    json.dumps({"events": [GOOD, GOOD]}),
    json.dumps({"events": [{"id": 4}]}),
])
def test_a_file_that_cannot_be_read_is_set_aside_and_said(content: str, tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "planner.json"
    path.write_text(content, encoding="utf-8")
    app = start(tk_root, path)
    alert = next(w for w in widgets(tk_root) if isinstance(w, feedback.Alert))
    assert "planner.json could not be read" in alert.text and "kept as planner.json.broken" in alert.text
    assert len(app.calendar.events) == 7, "the sample events"
    assert (tmp_path / "planner.json.broken").read_text(encoding="utf-8") == content and not path.exists()
    app.open(app.calendar.get(1))
    button(tk_root, "Save event").invoke()
    assert len(stored(path)) == 7, "from here on the program saves as usual"
    assert errors == []


def test_a_file_from_an_earlier_session_is_shown(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "planner.json"
    path.write_text(json.dumps({"events": [GOOD]}), encoding="utf-8")
    app = start(tk_root, path)
    assert [(event.id, event.title, event.start) for event in app.calendar.events] == [(4, "Launch", datetime.datetime(2026, 11, 2, 9))]
    assert not [w for w in widgets(tk_root) if isinstance(w, feedback.Alert)]
    assert errors == []


def test_a_broken_file_that_cannot_be_moved_is_never_written_over(tk_root: tk.Tk, tmp_path: Path, errors: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "planner.json"
    path.write_text("{half", encoding="utf-8")

    def refuse(_path: Path, _target: Path) -> None:
        raise PermissionError("the folder is read only")

    monkeypatch.setattr(Path, "replace", refuse)
    app = start(tk_root, path)
    assert "Nothing is saved in this session" in next(w for w in widgets(tk_root) if isinstance(w, feedback.Alert)).text
    app.open(app.calendar.get(1))
    app.title.value = "Changed"
    button(tk_root, "Save event").invoke()
    assert app.calendar.get(1).title == "Changed" and path.read_text(encoding="utf-8") == "{half"
    assert errors == []
