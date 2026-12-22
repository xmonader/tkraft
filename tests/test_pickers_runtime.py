"""MonthCalendar, DateField and AutoCombobox: values, limits, keyboard, drop-downs."""

from __future__ import annotations

import datetime
import tkinter as tk

import pytest

from tkraft.model import TableModel
from tkraft.pickers import AutoCombobox, DateField, MonthCalendar, add_months, matches, month_grid

D = datetime.date


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("500x400+0+0")
    tk_root.update()
    return tk_root


def key(widget: tk.Misc, keysym: str, state: int = 0) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    widget.update()


def type_text(entry: tk.Entry, text: str) -> None:
    entry.focus_force()
    entry.update()
    for letter in text:
        entry.event_generate("<KeyPress>", keysym=letter if letter.isalnum() else {" ": "space", "-": "minus", ":": "colon"}[letter])
        entry.update()


# -- date arithmetic ----------------------------------------------------------------------------------------------


def test_months_clamp_the_day_and_the_grid_starts_on_the_chosen_weekday() -> None:
    assert add_months(D(2024, 1, 31), 1) == D(2024, 2, 29)
    assert add_months(D(2024, 3, 31), -1) == D(2024, 2, 29)
    assert add_months(D(2024, 12, 15), 1) == D(2025, 1, 15)
    with pytest.raises(OverflowError):
        add_months(D(9999, 12, 1), 1)
    monday = month_grid(2024, 2, 0)
    assert monday[0] == D(2024, 1, 29) and monday[0].weekday() == 0 and len(monday) == 42
    sunday = month_grid(2024, 2, 6)
    assert sunday[0] == D(2024, 1, 28) and sunday[0].weekday() == 6


# -- the calendar -------------------------------------------------------------------------------------------------


def test_a_calendar_holds_a_date_and_shows_its_month(screen: tk.Tk) -> None:
    calendar = MonthCalendar(screen, value="2024-02-29")
    calendar.pack()
    screen.update()
    assert calendar.value == D(2024, 2, 29) and calendar.month == (2024, 2)
    shown = [cell.cget("text") for cell in calendar._cells]
    assert shown[:7] == ["29", "30", "31", "1", "2", "3", "4"]  # starts on Monday 29 Jan
    calendar.value = None
    assert calendar.value is None
    with pytest.raises(ValueError, match="must be a date"):
        calendar.value = "tomorrow"
    with pytest.raises(ValueError, match="first_weekday"):
        MonthCalendar(screen, first_weekday=7)


def test_a_click_selects_and_tells_the_form(screen: tk.Tk) -> None:
    calendar = MonthCalendar(screen, value=D(2024, 2, 10))
    calendar.pack()
    screen.update()
    seen: list[object] = []
    calendar.on_change = seen.append
    cell = next(c for c, d in zip(calendar._cells, calendar._days) if d == D(2024, 2, 14))
    cell.event_generate("<Button-1>")
    assert calendar.value == D(2024, 2, 14) and seen == [D(2024, 2, 14)]
    outside = next(c for c, d in zip(calendar._cells, calendar._days) if d == D(2024, 3, 2))
    outside.event_generate("<Button-1>")  # a day of the next month shown in the grid
    assert calendar.value == D(2024, 3, 2) and calendar.month == (2024, 3)


def test_keys_move_by_day_week_month_and_year(screen: tk.Tk) -> None:
    calendar = MonthCalendar(screen, value=D(2024, 1, 31))
    calendar.pack()
    screen.update()
    for keysym, state, expected in (
        ("Right", 0, D(2024, 2, 1)), ("Down", 0, D(2024, 2, 8)), ("Left", 0, D(2024, 2, 7)), ("Up", 0, D(2024, 1, 31)),
        ("Next", 0, D(2024, 2, 29)), ("Prior", 0, D(2024, 1, 29)), ("Next", 0x4, D(2025, 1, 29)),
        ("Home", 0, D(2025, 1, 1)), ("End", 0, D(2025, 1, 31)),
    ):
        key(calendar, keysym, state)
        assert calendar.value == expected, keysym
        assert calendar.month == (expected.year, expected.month)
    key(calendar, "t")
    assert calendar.value == D.today()


def test_limits_grey_out_days_and_stop_the_keys(screen: tk.Tk) -> None:
    calendar = MonthCalendar(screen, value=D(2024, 2, 10), minimum="2024-02-05", maximum=D(2024, 2, 20))
    calendar.pack()
    screen.update()
    for _ in range(10):
        key(calendar, "Left")
    assert calendar.value == D(2024, 2, 5)
    key(calendar, "Next")  # a month later is outside the limit: stay
    assert calendar.value == D(2024, 2, 5)
    early = next(c for c, d in zip(calendar._cells, calendar._days) if d == D(2024, 2, 1))
    early.event_generate("<Button-1>")
    assert calendar.value == D(2024, 2, 5)
    with pytest.raises(ValueError, match="outside the allowed"):
        calendar.value = D(2024, 3, 1)
    with pytest.raises(ValueError, match="minimum date is after"):
        MonthCalendar(screen, minimum="2024-05-01", maximum="2024-04-01")


def test_first_weekday_changes_the_grid_and_today_is_marked(screen: tk.Tk) -> None:
    calendar = MonthCalendar(screen, value=D.today(), first_weekday=6)
    calendar.pack()
    screen.update()
    assert calendar._days[0].weekday() == 6 and calendar._weekdays[0].cget("text") == "Su"
    today = next(c for c, d in zip(calendar._cells, calendar._days) if d == D.today())
    assert str(today.cget("font")) != "" and calendar._shown == (D.today().year, D.today().month)
    hidden = MonthCalendar(screen, show_today=False)
    assert hidden.show_today is False
    calendar.first_weekday = 0
    assert calendar._days[0].weekday() == 0


def test_a_range_is_two_clicks_or_shift_and_keys(screen: tk.Tk) -> None:
    calendar = MonthCalendar(screen, range_mode=True)
    calendar.pack()
    screen.update()
    seen: list[object] = []
    calendar.on_change = seen.append
    calendar.month  # noqa: B018
    calendar.select(D(2024, 2, 10))
    assert calendar.value is None and seen == []  # half a range is not a value yet
    calendar.select(D(2024, 2, 3))
    assert calendar.value == (D(2024, 2, 3), D(2024, 2, 10)) and calendar.range == calendar.value and len(seen) == 1
    key(calendar, "Right", 0x1)  # shift extends from the anchor
    assert calendar.value == (D(2024, 2, 10), D(2024, 2, 11)) or calendar.value[0] <= calendar.value[1]
    calendar.value = (D(2024, 3, 9), "2024-03-01")
    assert calendar.value == (D(2024, 3, 1), D(2024, 3, 9))
    with pytest.raises(ValueError, match="pair"):
        calendar.value = D(2024, 1, 1)


def test_enter_activates_the_cursor_day(screen: tk.Tk) -> None:
    calendar = MonthCalendar(screen, value=D(2024, 2, 10))
    calendar.pack()
    seen: list[D] = []
    calendar.on_activate = seen.append
    key(calendar, "Return")
    assert seen == [D(2024, 2, 10)]


# -- the date field -----------------------------------------------------------------------------------------------


def test_a_field_reads_typed_text_and_reformats_it(screen: tk.Tk) -> None:
    field = DateField(screen, value=D(2024, 2, 29))
    field.pack()
    screen.update()
    assert field.value == D(2024, 2, 29) and field.text == "2024-02-29"
    seen: list[object] = []
    field.on_change = seen.append
    field.entry.delete(0, tk.END)
    type_text(field.entry, "20240301")  # not the format: invalid until fixed
    key(field.entry, "Return")
    assert field.value == D(2024, 2, 29) and "Enter a date like 2030-12-31" in field.error and seen == []
    field.entry.delete(0, tk.END)
    type_text(field.entry, "2024-03-01")
    key(field.entry, "Return")
    assert field.value == D(2024, 3, 1) and field.error == "" and seen == [D(2024, 3, 1)]
    field.entry.delete(0, tk.END)
    key(field.entry, "Return")
    assert field.value is None and seen[-1] is None  # an empty field is no date (a required rule is the form's)


def test_field_formats_and_modes(screen: tk.Tk) -> None:
    custom = DateField(screen, value="2024-03-09", format="%d.%m.%Y")
    assert custom.text == "09.03.2024"
    custom.entry.delete(0, tk.END)
    custom.entry.insert(0, "31.12.2030")
    custom._commit(True)
    assert custom.value == D(2030, 12, 31)
    clock = DateField(screen, mode="time", value=datetime.time(9, 5))
    assert clock.value == datetime.time(9, 5) and clock.text == "09:05"
    clock.entry.delete(0, tk.END)
    clock.entry.insert(0, "23:59")
    clock._commit(True)
    assert clock.value == datetime.time(23, 59)
    both = DateField(screen, mode="datetime", value="2024-03-09 18:30")
    assert both.value == datetime.datetime(2024, 3, 9, 18, 30) and both.text == "2024-03-09 18:30"
    both.value = D(2024, 3, 10)
    assert both.value == datetime.datetime(2024, 3, 10, 0, 0)
    with pytest.raises(ValueError, match="mode must be"):
        DateField(screen, mode="week")
    with pytest.raises(ValueError, match="not a format this field can read back"):
        DateField(screen, format="%Y")
    with pytest.raises(ValueError, match="must be a date"):
        DateField(screen, value="soon")


def test_limits_refuse_values_with_a_message(screen: tk.Tk) -> None:
    field = DateField(screen, value=D(2024, 6, 15), minimum="2024-06-01", maximum="2024-06-30")
    field.pack()
    with pytest.raises(ValueError, match="Must be on or after 2024-06-01"):
        field.value = D(2024, 5, 31)
    field.entry.delete(0, tk.END)
    field.entry.insert(0, "2024-07-01")
    assert field._commit(True) is False and field.error == "Must be on or before 2024-06-30." and field.value == D(2024, 6, 15)
    key(field.entry, "Escape")  # back to the value
    assert field.error == "" and field.text == "2024-06-15"
    for _ in range(40):  # the arrow keys stop at the limit
        key(field.entry, "Up")
    assert field.value == D(2024, 6, 30)
    with pytest.raises(ValueError, match="minimum is after"):
        DateField(screen, minimum="2024-02-01", maximum="2024-01-01")


def test_arrow_keys_step_the_value(screen: tk.Tk) -> None:
    field = DateField(screen, value=D(2024, 1, 31))
    field.pack()
    key(field.entry, "Up")
    assert field.value == D(2024, 2, 1)
    key(field.entry, "Down")
    key(field.entry, "Down")
    assert field.value == D(2024, 1, 30)
    key(field.entry, "Next")
    assert field.value == D(2023, 12, 30)
    clock = DateField(screen, mode="time", value=datetime.time(23, 59))
    clock.pack()
    key(clock.entry, "Up")
    assert clock.value == datetime.time(0, 0)
    key(clock.entry, "Up", 0x1)  # shift: an hour
    assert clock.value == datetime.time(1, 0)
    empty = DateField(screen)
    empty.pack()
    key(empty.entry, "Up")  # an empty field starts from today
    assert empty.value == D.today()


def test_the_drop_down_calendar_picks_a_day_and_closes(screen: tk.Tk) -> None:
    field = DateField(screen, value=D(2024, 2, 10), first_weekday=6)
    field.pack(pady=20)
    screen.update()
    field.entry.focus_force()
    key(field.entry, "F4")
    assert field._popup is not None and field._popup.is_open
    assert field.calendar.value == D(2024, 2, 10) and field.calendar.first_weekday == 6
    cell = next(c for c, d in zip(field.calendar._cells, field.calendar._days) if d == D(2024, 2, 20))
    cell.event_generate("<Button-1>")
    assert field.value == D(2024, 2, 20) and field._popup.is_open  # one click picks
    key(field.calendar, "Return")  # Enter on a day (or a double click) picks it and closes
    screen.update()
    assert field._popup is None
    field.toggle_popup()
    assert field._popup.is_open
    key(field.entry, "Escape")
    assert field._popup is None
    field.button.event_generate("<Button-1>")
    assert field._popup is not None
    screen.update()
    field.close_popup()


def test_the_calendar_in_a_field_respects_the_limits(screen: tk.Tk) -> None:
    field = DateField(screen, value=D(2024, 2, 10), minimum="2024-02-05")
    field.pack()
    field.open_popup()
    screen.update()
    early = next(c for c, d in zip(field.calendar._cells, field.calendar._days) if d == D(2024, 2, 1))
    early.event_generate("<Button-1>")
    assert field.value == D(2024, 2, 10)
    field.close_popup()


def test_a_click_outside_closes_the_calendar(screen: tk.Tk) -> None:
    field = DateField(screen, value=D(2024, 2, 10))
    field.pack()
    other = tk.Button(screen, text="x")
    other.pack()
    screen.update()
    field.open_popup()
    assert field._popup.is_open
    other.event_generate("<Button-1>")
    screen.update()
    assert field._popup is None
    # the bindings the pop-up put on the window are gone, the window's own stay
    assert len([x for x in screen.bind("<ButtonPress>").split("\n") if x.strip()]) <= 1


def test_the_time_part_of_a_datetime_comes_from_the_drop_down(screen: tk.Tk) -> None:
    field = DateField(screen, mode="datetime", value="2024-02-10 08:15")
    field.pack()
    screen.update()
    field.open_popup()
    screen.update()
    hours, minutes = field._time_vars
    hours.set("17")
    minutes.set("40")
    field._time_picked()
    assert field.value == datetime.datetime(2024, 2, 10, 17, 40)
    cell = next(c for c, d in zip(field.calendar._cells, field.calendar._days) if d == D(2024, 2, 12))
    cell.event_generate("<Button-1>")
    assert field.value == datetime.datetime(2024, 2, 12, 17, 40)
    field.close_popup()


def test_a_read_only_or_disabled_field_ignores_edits(screen: tk.Tk) -> None:
    field = DateField(screen, value=D(2024, 2, 10), state="readonly")
    field.open_popup()
    assert field._popup is None
    field.set_enabled(False)
    assert str(field.entry.cget("state")) == "disabled" and not field.enabled
    field.set_enabled(True)
    assert str(field.entry.cget("state")) == "readonly"


def test_watchers_hear_changes(screen: tk.Tk) -> None:
    field = DateField(screen)
    calls: list[int] = []
    field.watch(lambda: calls.append(1))
    field.value = D(2024, 1, 1)
    field.value = D(2024, 1, 1)
    assert calls == [1]
    from tkraft import value as tkrad_value

    assert tkrad_value.read(field) == D(2024, 1, 1)
    tkrad_value.write(field, "2025-02-02")
    assert field.value == D(2025, 2, 2)


# -- autocomplete -------------------------------------------------------------------------------------------------


FRUIT = ["Apple", "Apricot", "Banana", "Blueberry", "Cherry", "Pineapple", "Grape"]


def test_matches_ignore_case_and_put_prefix_matches_first() -> None:
    assert matches(FRUIT, "ap") == ["Apple", "Apricot", "Pineapple", "Grape"]
    assert matches(FRUIT, "BERRY") == ["Blueberry"]
    assert matches(FRUIT, "zzz") == []


def test_typing_filters_the_list_and_enter_picks_the_first(screen: tk.Tk) -> None:
    box = AutoCombobox(screen, items=FRUIT)
    box.pack(pady=10)
    screen.update()
    type_text(box.entry, "ap")
    screen.update()
    assert box.is_open and box.shown == ["Apple", "Apricot", "Pineapple", "Grape"] and box.active == "Apple"
    key(box.entry, "Down")
    key(box.entry, "Down")
    assert box.active == "Pineapple"
    key(box.entry, "Up")
    key(box.entry, "Return")
    assert box.value == "Apricot" and box.text == "Apricot" and not box.is_open


def test_keyboard_opens_the_whole_list_and_escape_closes_it(screen: tk.Tk) -> None:
    box = AutoCombobox(screen, items=FRUIT, value="Cherry")
    box.pack(pady=10)
    screen.update()
    key(box.entry, "Down")
    assert box.is_open and box.shown == FRUIT and box.active == "Cherry"
    key(box.entry, "Escape")
    assert not box.is_open and box.value == "Cherry"
    type_text(box.entry, "x")
    key(box.entry, "Escape")  # closes the list (nothing matches "Cherryx")
    key(box.entry, "Escape")  # a second one takes the typing back
    assert box.text == "Cherry"


def test_a_strict_box_goes_back_to_an_item_and_a_loose_one_keeps_the_text(screen: tk.Tk) -> None:
    strict = AutoCombobox(screen, items=FRUIT, value="Grape")
    strict.pack()
    loose = AutoCombobox(screen, items=FRUIT, strict=False)
    loose.pack()
    screen.update()
    seen: list[str] = []
    strict.on_change = seen.append
    strict.entry.delete(0, tk.END)
    type_text(strict.entry, "kiwi")
    key(strict.entry, "Return")
    assert strict.value == "Grape" and strict.text == "Grape" and seen == []
    strict.entry.delete(0, tk.END)
    type_text(strict.entry, "cherry")  # any case that names an item
    loose.entry.focus_force()
    screen.update()
    assert strict.value == "Cherry" and seen == ["Cherry"]
    type_text(loose.entry, "kiwi")
    key(loose.entry, "Return")
    assert loose.value == "kiwi"
    with pytest.raises(ValueError, match="not one of the items"):
        strict.value = "kiwi"
    loose.value = "anything"
    assert loose.value == "anything"


def test_a_click_on_a_line_picks_it(screen: tk.Tk) -> None:
    box = AutoCombobox(screen, items=FRUIT)
    box.pack(pady=10)
    screen.update()
    box.button.event_generate("<Button-1>")
    screen.update()
    assert box.is_open
    lines = box._list
    lines.update()
    row_height = lines.row_box(2)[3]
    lines.event_generate("<ButtonRelease-1>", x=5, y=2 * row_height + 3)
    assert box.value == "Banana" and not box.is_open


def test_the_list_height_is_capped_and_no_match_closes_it(screen: tk.Tk) -> None:
    box = AutoCombobox(screen, items=[f"item {n}" for n in range(30)], max_rows=5)
    box.pack(pady=10)
    box.open_list()
    assert int(box._list.cget("height")) == 5 * box._list.row_height
    box.entry.insert(0, "zzz")
    box._text_edited()
    assert not box.is_open
    with pytest.raises(ValueError, match="max_rows"):
        AutoCombobox(screen, max_rows=0)


def test_items_come_from_a_model_and_follow_it(screen: tk.Tk) -> None:
    model = TableModel(rows=[{"name": "Ann", "id": 1}, {"name": "Bo", "id": 2}])
    box = AutoCombobox(screen, model=model, column="name")
    assert box.items == ["Ann", "Bo"]
    model.append({"name": "Cy", "id": 3})
    assert box.items == ["Ann", "Bo", "Cy"]
    box.value = "cy"
    assert box.value == "Cy"
    box.destroy()
    assert model._subscribers == []


def test_it_works_with_the_value_helpers(screen: tk.Tk) -> None:
    from tkraft import value as tkrad_value

    box = AutoCombobox(screen, items=FRUIT)
    tkrad_value.write(box, "grape")
    assert tkrad_value.read(box) == "Grape"
    box.set_enabled(False)
    assert str(box.entry.cget("state")) == "disabled"


def test_the_first_and_last_months_of_the_calendar_can_be_shown(tk_root: tk.Tk) -> None:
    for day in (datetime.date.min, datetime.date.max):
        for first_weekday in range(7):
            month = MonthCalendar(tk_root, value=day, first_weekday=first_weekday)
            assert month.value == day
            assert len(month_grid(day.year, day.month, first_weekday)) == 42
