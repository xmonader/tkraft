"""A calendar: the agenda by day, week and month, events that are added, changed, moved and deleted, and a JSON file."""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import (
    agenda,
    buttons,
    dialogs,
    feedback,
    fields,
    grid_export,
    look,
    navigation,
    pickers,
    press,
    settings,
    theme,
    toast,
    validate,
    value,
)

KINDS = {"Work": "accent", "Home": "success", "Travel": "warning", "Deadline": "danger"}  # what the form calls the colours of the theme
ONE_DAY = datetime.timedelta(days=1)


def seed() -> list[agenda.Event]:
    """A week with something in it, for a first start without a file."""
    monday = datetime.date.today() - datetime.timedelta(days=datetime.date.today().weekday())

    def at(day: int, hour: float) -> datetime.datetime:
        return datetime.datetime.combine(monday, datetime.time()) + datetime.timedelta(days=day, hours=hour)

    timed = [(0, 9, 10, "Week planning", "accent", "Room 2"), (1, 13, 14.5, "Lunch with Noor", "success", "Cafe Lumen"), (2, 10, 12, "Design review", "accent", "Room 4"),
             (3, 16, 17, "Tax return is due", "danger", ""), (4, 8.5, 9.5, "Dentist", "success", "Riverside Practice"), (5, 11, 13, "Football with the kids", "success", "")]
    events = [agenda.Event(number, title, at(day, start), at(day, end), colour=colour, location=place) for number, (day, start, end, title, colour, place) in enumerate(timed, 1)]
    return [*events, agenda.Event(7, "Conference in Lisbon", monday + 2 * ONE_DAY, monday + 3 * ONE_DAY, all_day=True, colour="warning", location="Lisbon")]


def event_of(record: Any) -> agenda.Event:
    """One record of the file as an event. Anything that is not an event raises an error."""
    start, end = datetime.datetime.fromisoformat(record["start"]), datetime.datetime.fromisoformat(record["end"])
    if start.tzinfo or end.tzinfo or record["colour"] not in KINDS.values() or not isinstance(record["all_day"], bool):
        raise ValueError(f"event {record['id']!r} is not one that this program wrote")
    return agenda.Event(int(record["id"]), str(record["title"]), start, end, all_day=record["all_day"], colour=record["colour"], location=str(record["location"]))


def load(path: Path) -> tuple[list[agenda.Event], str]:
    """The events in the file and nothing to say, or the first events and what went wrong with the file."""
    if not path.exists():
        return seed(), ""
    try:
        events = [event_of(record) for record in json.loads(path.read_text(encoding="utf-8"))["events"]]
        if len({event.id for event in events}) < len(events):
            raise ValueError("two events have one number")
        return events, ""
    except (OSError, ValueError, KeyError, TypeError) as error:
        kept = path.with_name(path.name + ".broken")
        try:
            path.replace(kept)  # the next save must not destroy what somebody may want to repair
        except OSError:
            return seed(), f"{path.name} could not be read ({error}) and could not be moved out of the way. Nothing is saved in this session."
        return seed(), f"{path.name} could not be read ({error}). It is kept as {kept.name}, and these are sample events."


class Planner:
    def __init__(self, root: tk.Tk, path: Path) -> None:
        self.root, self.path = root, path
        events, problem = load(path)
        self.saving = not (problem and path.exists())  # a broken file that is still in its place is not written over
        self.editing: agenda.Event | None = None  # the event in the form, or None while the form makes a new one
        root.title("Planner")
        root.geometry(f"{look.px(root, 1180)}x{look.px(root, 780)}")
        self.toast = toast.Toast(root)
        gap = look.px(root, 12)
        if problem:
            feedback.Alert(root, "The file was not used", problem, "warning", closable=True).pack(fill="x", padx=gap, pady=(gap, 0))
        bar = ttk.Frame(root)
        bar.pack(fill="x", padx=gap, pady=gap)
        ttk.Label(bar, text="Drag over free time to add an event. Double-click an event to change it, drag it to move it.").pack(side="left")
        press.Button(bar, "New event", lambda: self.calendar.create(), kind="accent", icon="plus").pack(side="right")
        self.calendar = agenda.Agenda(root, events, view="week", on_create=self.create, on_open=self.open, on_move=self.moved, on_delete=self.delete)
        self.calendar.pack(fill="both", expand=True, padx=gap, pady=(0, gap))
        self.build_form()

    def build_form(self) -> None:
        self.drawer = navigation.Drawer(self.root, title="Event", size=400)
        body, gap = self.drawer.body, look.px(self.root, 6)
        body.columnconfigure((0, 1), weight=1, uniform="half")

        def label(text: str, row: int) -> None:
            ttk.Label(body, text=text, style="Muted.TLabel").grid(row=row, column=0, columnspan=2, sticky="w", pady=(3 * gap, gap))

        self.title = fields.LabeledEntry(body, placeholder="What it is")
        self.place = fields.LabeledEntry(body, placeholder="Where it is", icon="pin")
        self.all_day = buttons.Switch(body, text="All day")
        self.days = pickers.DateField(body), pickers.DateField(body)  # the first and the last day
        self.times = pickers.TimeField(body, list_step=30), pickers.TimeField(body, list_step=30)
        self.kind = buttons.ButtonGroup(body, list(KINDS))
        label("Title", 0)
        self.title.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.all_day.grid(row=2, column=0, columnspan=2, sticky="w", pady=(4 * gap, 0))
        for row, name, day, time in zip((3, 5), ("Starts", "Ends"), self.days, self.times):
            label(name, row)
            day.grid(row=row + 1, column=0, sticky="ew", padx=(0, gap))
            time.grid(row=row + 1, column=1, sticky="ew", padx=(gap, 0))
        label("Place", 7)
        self.place.grid(row=8, column=0, columnspan=2, sticky="ew")
        label("Kind", 9)
        self.kind.grid(row=10, column=0, columnspan=2, sticky="ew")
        self.remove = press.Button(body, "Delete", lambda: self.delete(self.editing), icon="trash")
        self.remove.grid(row=11, column=0, sticky="w", pady=5 * gap)
        press.Button(body, "Save event", self.save_event, kind="accent", icon="check").grid(row=11, column=1, sticky="e", pady=5 * gap)
        self.rules = validate.attach(body)
        self.days[1].on_validate = lambda _day: self.span_problem()  # a rule of our own: the validator shows what it returns under the field
        # An event of whole days has no times: the two fields are switched off, and the calendar counts the last day in.
        self.all_day.on_change = lambda whole: [value.set_enabled(time, not whole) for time in self.times]

    # -- what the calendar asks for

    def create(self, start: datetime.datetime, end: datetime.datetime) -> None:
        """Open the form for a new event. The calendar gives a range of whole days from midnight to midnight."""
        whole = start.time() == end.time() == datetime.time.min and end > start
        self.show_form(None, start, end - ONE_DAY if whole else end, whole)

    def open(self, event: agenda.Event) -> None:
        self.show_form(event, event.start, event.end - ONE_DAY if event.all_day else event.end, event.all_day)

    def moved(self, _event: agenda.Event, _start: datetime.datetime, _end: datetime.datetime) -> None:
        look.later(self.root, self.save)  # the calendar stores the new times when this returns, so the file is written after that

    def delete(self, event: agenda.Event | None) -> None:
        if event is not None and dialogs.confirm(self.root, f"Delete {event.title}?", self.when(event), ok="Delete", danger=True):
            self.calendar.remove(event.id)
            self.save()
            self.drawer.close()
            self.toast.info(f"{event.title} was deleted")

    def when(self, event: agenda.Event) -> str:
        """The days and the times of an event in words, for the question before it is deleted."""
        last = event.end - ONE_DAY if event.all_day else event.end
        days = agenda.long_date(event.start.date()) + ("" if last.date() == event.start.date() else f" to {agenda.long_date(last.date())}")
        return days if event.all_day else f"{days}, {self.calendar.span_text(event.start, event.end)}"

    # -- the form

    def show_form(self, event: agenda.Event | None, start: datetime.datetime, end: datetime.datetime, whole: bool) -> None:
        self.editing = event
        self.drawer.title = "Change the event" if event else "New event"
        self.title.value, self.place.value = (event.title, event.location) if event else ("", "")
        self.kind.value = next(name for name, colour in KINDS.items() if colour == (event.colour if event else "accent"))
        for day, time, moment in zip(self.days, self.times, (start, end)):
            day.value, time.value = moment.date(), moment.time()
        self.all_day.value = whole
        for field in (self.title, *self.days):
            self.rules.add(field, required=True, message="This is needed.")  # adding a rule again takes away the message of the last time
        value.set_enabled(self.remove, event is not None)
        self.drawer.open()
        self.title.focus_set()

    def span(self) -> tuple[Any, Any]:
        """The start and the end that the form holds: two days for an event of whole days, else two moments."""
        if self.all_day.value:
            return self.days[0].value, self.days[1].value
        return datetime.datetime.combine(self.days[0].value, self.times[0].value), datetime.datetime.combine(self.days[1].value, self.times[1].value)

    def span_problem(self) -> str:
        """What is wrong with the days and times together, or an empty text. A field that is empty has its own message."""
        whole = self.all_day.value
        if self.days[0].value is None:
            return ""
        if not whole and None in (self.times[0].value, self.times[1].value):
            return "Give both times, or switch on All day."
        start, end = self.span()
        return "An event ends after it starts." if end < start or (end == start and not whole) else ""

    def save_event(self) -> None:
        if not self.rules.validate_all():
            return
        whole, (start, end) = self.all_day.value, self.span()
        number = self.editing.id if self.editing else max((event.id for event in self.calendar.events), default=0) + 1
        made = agenda.Event(number, self.title.value.strip(), start, end, all_day=whole, colour=KINDS[self.kind.value], location=self.place.value.strip())
        if self.editing:
            self.calendar.update(made)
        else:
            self.calendar.add(made)
        self.save()
        self.drawer.close()
        self.calendar.select(made.id)  # this also shows the week or month the event is in
        self.toast.success(f"{made.title} was saved")

    def save(self) -> None:
        if not self.saving:
            return
        events = [{"id": event.id, "title": event.title, "start": event.start.isoformat(), "end": event.end.isoformat(), "all_day": event.all_day,
                   "colour": event.colour, "location": event.location} for event in self.calendar.events]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            grid_export.write_file(self.path, lambda file: json.dump({"events": events}, file, indent=2), "utf-8")
        except OSError as error:
            self.toast.error(f"{self.path.name} was not saved: {error}")


def main() -> None:
    root = tk.Tk()
    theme.attach(root, {"mode": "system"})
    Planner(root, Path(settings.config_root()) / "tkraft-examples" / "planner.json")
    root.mainloop()


if __name__ == "__main__":
    main()
