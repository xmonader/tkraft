"""DateRangeField and DateTimeField: values, the two month panel, limits, keyboard, variables and the three styles."""

from __future__ import annotations

import datetime
import tkinter as tk
from typing import Any

import pytest

from tkraft import look, theme
from tkraft.daterange import QUICK, DateRangeField, DateTimeField

D = datetime.date
DT = datetime.datetime
STYLES = ("win95", "beos")


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("700x500+0+0")
    tk_root.update()
    return tk_root


def show(widget: Any) -> Any:
    widget.pack(padx=20, pady=20, anchor="w")
    widget.update()
    return widget


def opened(field: DateRangeField) -> Any:
    field.open_popup()
    field.update()
    months = field.months
    months.focus_force()
    months.update()
    return months


def key(widget: tk.Misc, keysym: str, state: int = 0) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    widget.update()


def type_in(entry: tk.Misc, text: str) -> None:
    """Send one real key press for each character to the widget that has the keyboard."""
    entry.focus_force()
    entry.update()
    for char in text:
        entry.event_generate("<KeyPress>", keysym={" ": "space", "-": "minus"}.get(char, char))
        entry.update()


def point(months: Any, day: datetime.date, event: str = "<Button-1>") -> None:
    x, y = months.centre(day)
    months.event_generate(event, x=x, y=y)
    months.update()


def drawn(root: tk.Tk, months: Any, day: datetime.date) -> tuple[str, str, str] | None:
    """The fill, outline and relief of the box drawn for a day, or None when the day has no box."""
    months.redraw()
    pictures = {str(image): (k[4], k[5], k[-3]) for k, (image, _size) in root.__dict__["_tkrad_paint"].items() if k[0] == "box"}
    items = months.find_withtag(f"box{day.isoformat()}")
    return pictures[months.itemcget(items[0], "image")] if items else None


def ink(months: Any, day: datetime.date) -> str:
    months.redraw()
    return str(months.itemcget(months.find_withtag(f"day{day.isoformat()}")[0], "fill"))


# -- values --------------------------------------------------------------------------------------------------


def test_an_empty_field_has_no_value_and_no_text(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen))
    assert field.value is None and field.text == "" and not field.is_open


def test_a_value_is_a_pair_of_dates_in_order_shown_as_start_to_end(screen: tk.Tk) -> None:
    seen: list[Any] = []
    events: list[int] = []
    field = show(DateRangeField(screen))
    field.on_change = seen.append
    field.bind("<<Changed>>", lambda _e: events.append(1))
    field.value = (D(2024, 3, 9), "2024-03-02")
    screen.update()
    assert field.value == (D(2024, 3, 2), D(2024, 3, 9)) and field.text == "2024-03-02 to 2024-03-09"
    assert seen == [field.value] and events == [1]
    field.value = (DT(2024, 3, 2, 8), D(2024, 3, 9))
    assert seen == [field.value], "the same dates are no change"
    field.value = None
    assert field.value is None and field.text == "" and seen[-1] is None


@pytest.mark.parametrize("bad", [5, "soon", (D(2024, 1, 1),), (D(2024, 1, 1), None), ("2024-01-01", "2024-13-01")])
def test_a_bad_value_is_refused(screen: tk.Tk, bad: Any) -> None:
    field = show(DateRangeField(screen))
    with pytest.raises(ValueError):
        field.value = bad


@pytest.mark.parametrize(("options", "match"), [
    ({"minimum": D(2024, 2, 1), "maximum": D(2024, 1, 1)}, "after"),
    ({"max_days": 0}, "max_days"),
    ({"max_days": 2.5}, "max_days"),
    ({"quick": ["yesterday"]}, "quick"),
    ({"first_weekday": 9}, "first_weekday"),
    ({"format": "%m"}, "format"),
    ({"variable": "x"}, "variable"),
    ({"state": "off"}, "state"),
])
def test_bad_options_are_refused(screen: tk.Tk, options: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        DateRangeField(screen, **options)


def test_limits_and_the_longest_length_apply_to_values_from_code(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen, minimum=D(2024, 1, 10), maximum=D(2024, 1, 31), max_days=7))
    for bad in ((D(2024, 1, 9), D(2024, 1, 12)), (D(2024, 1, 30), D(2024, 2, 1)), (D(2024, 1, 10), D(2024, 1, 17))):
        with pytest.raises(ValueError):
            field.value = bad
    field.value = (D(2024, 1, 10), D(2024, 1, 16))
    assert field.value == (D(2024, 1, 10), D(2024, 1, 16))


def test_typed_text_is_read_on_enter_and_a_wrong_one_is_explained(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen))
    field.insert(0, "2024-05-07 to 2024-05-01")
    key(field.entry, "Return")
    assert field.value == (D(2024, 5, 1), D(2024, 5, 7)) and field.text == "2024-05-01 to 2024-05-07"
    field.delete(0, "end")
    field.insert(0, "2024-05-07")
    key(field.entry, "Return")
    assert "2030" in field.error and field.value == (D(2024, 5, 1), D(2024, 5, 7))


def test_a_variable_holds_the_text_both_ways(screen: tk.Tk) -> None:
    variable = tk.StringVar(screen, "2024-05-01 to 2024-05-03")
    field = show(DateRangeField(screen, variable=variable))
    assert field.value == (D(2024, 5, 1), D(2024, 5, 3))
    field.value = (D(2024, 6, 1), D(2024, 6, 2))
    assert variable.get() == "2024-06-01 to 2024-06-02"
    variable.set("2024-07-01 to 2024-07-04")
    assert field.value == (D(2024, 7, 1), D(2024, 7, 4)) and field.text == "2024-07-01 to 2024-07-04"
    variable.set("2024-07-0")
    assert field.value == (D(2024, 7, 1), D(2024, 7, 4)), "half written text is left alone"
    variable.set("")
    assert field.value is None
    other = tk.StringVar(screen)
    DateRangeField(screen, value=(D(2024, 1, 1), D(2024, 1, 2)), variable=other)
    assert other.get() == "2024-01-01 to 2024-01-02"


def test_typing_into_a_field_with_a_variable_keeps_the_typed_text(screen: tk.Tk) -> None:
    variable = tk.StringVar(screen)
    field = show(DateRangeField(screen, variable=variable))
    type_in(field.entry, "2030-12-01 to 2030-12-31")
    assert field.text == "2030-12-01 to 2030-12-31"
    key(field.entry, "Return")
    assert field.value == (D(2030, 12, 1), D(2030, 12, 31)) and field.error == ""
    assert variable.get() == "2030-12-01 to 2030-12-31"


def test_a_variable_and_values_from_code_are_iso_whatever_the_format(screen: tk.Tk) -> None:
    span = (D(2030, 3, 4), D(2030, 3, 6))
    variable = tk.StringVar(screen, "2030-03-04 to 2030-03-06")
    field = show(DateRangeField(screen, format="%Y-%d-%m", variable=variable))
    assert field.value == span and field.text == "2030-04-03 to 2030-06-03"
    variable.set("2030-05-07 to 2030-05-08")
    assert field.value == (D(2030, 5, 7), D(2030, 5, 8))
    field.value = "2030-03-04 to 2030-03-06"
    assert field.value == span and variable.get() == "2030-03-04 to 2030-03-06"
    field.value = None
    type_in(field.entry, "2030-04-03 to 2030-06-03")
    key(field.entry, "Return")
    assert field.value == span, "typed text is read by the format"
    assert variable.get() == "2030-03-04 to 2030-03-06"


# -- the panel with the mouse --------------------------------------------------------------------------------


def test_the_panel_shows_two_months_and_the_arrows_turn_them(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen, value=(D(2024, 12, 5), D(2024, 12, 9))))
    months = opened(field)
    assert field.is_open and months.shown == ((2024, 12), (2025, 1))
    field.next_button.invoke()
    assert months.shown == ((2025, 1), (2025, 2))
    field.previous_button.invoke()
    field.previous_button.invoke()
    assert months.shown == ((2024, 11), (2024, 12))


def test_two_clicks_choose_a_range_and_close_the_panel(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen, value=(D(2024, 3, 1), D(2024, 3, 1))))
    months = opened(field)
    point(months, D(2024, 4, 3))
    assert field.value == (D(2024, 3, 1), D(2024, 3, 1)) and months.pending == D(2024, 4, 3) and field.is_open
    point(months, D(2024, 3, 28))
    assert field.value == (D(2024, 3, 28), D(2024, 4, 3)) and not field.is_open, "the earlier click is the start"


def test_the_same_day_twice_is_a_range_of_one_day(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen, value=(D(2024, 3, 1), D(2024, 3, 2))))
    months = opened(field)
    point(months, D(2024, 3, 9))
    point(months, D(2024, 3, 9))
    assert field.value == (D(2024, 3, 9), D(2024, 3, 9))


def test_days_between_are_marked_and_the_pointer_previews_them(screen: tk.Tk) -> None:
    theme.attach(screen, {"style": "modern"})
    field = show(DateRangeField(screen, value=(D(2024, 3, 5), D(2024, 3, 8))))
    months = opened(field)
    p = look.colours(months)
    assert drawn(screen, months, D(2024, 3, 5))[0] == p["accent"] == drawn(screen, months, D(2024, 3, 8))[0]
    assert drawn(screen, months, D(2024, 3, 6))[0] == p["accent_soft"] and drawn(screen, months, D(2024, 3, 12)) is None
    point(months, D(2024, 3, 11))
    point(months, D(2024, 3, 14), "<Motion>")
    assert drawn(screen, months, D(2024, 3, 12))[0] == p["accent_soft"] == drawn(screen, months, D(2024, 3, 14))[0]
    assert field.value == (D(2024, 3, 5), D(2024, 3, 8)), "a preview is no value"


def test_days_that_cannot_be_chosen_are_grey_and_ignore_the_click(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen, value=(D(2024, 3, 12), D(2024, 3, 12)), minimum=D(2024, 3, 10), maximum=D(2024, 3, 25), max_days=5))
    months = opened(field)
    p = look.colours(months)
    assert ink(months, D(2024, 3, 9)) == p["text_disabled"] == ink(months, D(2024, 3, 26))
    point(months, D(2024, 3, 9))
    assert months.pending is None
    point(months, D(2024, 3, 15))
    assert ink(months, D(2024, 3, 20)) == p["text_disabled"] and ink(months, D(2024, 3, 19)) != p["text_disabled"]
    point(months, D(2024, 3, 20))
    assert months.pending == D(2024, 3, 15) and field.is_open, "six days are too many"
    point(months, D(2024, 3, 11))
    assert field.value == (D(2024, 3, 11), D(2024, 3, 15))


def test_the_quick_choices_set_the_range(screen: tk.Tk) -> None:
    today = D.today()
    month_start = today.replace(day=1)
    before = month_start - datetime.timedelta(days=1)
    expected = {
        "today": (today, today),
        "last_7_days": (today - datetime.timedelta(days=6), today),
        "this_month": (month_start, (month_start + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)),
        "last_month": (before.replace(day=1), before),
    }
    assert set(expected) == set(QUICK)
    field = show(DateRangeField(screen, quick=QUICK))
    for name, span in expected.items():
        opened(field)
        field.quick_buttons[name].invoke()
        assert field.value == span and not field.is_open, name


def test_a_quick_choice_is_cut_to_the_limits_or_greyed(screen: tk.Tk) -> None:
    today = D.today()
    field = show(DateRangeField(screen, quick=["this_month", "last_month"], minimum=today.replace(day=1), maximum=today))
    opened(field)
    assert field.quick_buttons["last_month"].state == "disabled"
    field.quick_buttons["this_month"].invoke()
    assert field.value == (today.replace(day=1), today)
    short = show(DateRangeField(screen, quick=["last_7_days"], max_days=3))
    opened(short)
    assert short.quick_buttons["last_7_days"].state == "disabled"


# -- the keyboard --------------------------------------------------------------------------------------------


def test_keys_move_and_enter_chooses(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen, value=(D(2024, 1, 31), D(2024, 1, 31))))
    key(field.entry, "F4")
    assert field.is_open
    months = field.months
    for keysym, state, expected in (("Right", 0, D(2024, 2, 1)), ("Left", 0, D(2024, 1, 31)), ("Down", 0, D(2024, 2, 7)),
                                    ("Up", 0, D(2024, 1, 31)), ("Next", 0, D(2024, 2, 29)), ("Prior", 0, D(2024, 1, 29)),
                                    ("Home", 0, D(2024, 1, 1)), ("End", 0, D(2024, 1, 31)), ("Next", 4, D(2025, 1, 31))):
        key(months, keysym, state)
        assert months.cursor == expected, keysym
        assert any((months.cursor.year, months.cursor.month) == shown for shown in months.shown)
    key(months, "Return")
    assert months.pending == D(2025, 1, 31)
    key(months, "Right")
    key(months, "space")
    assert field.value == (D(2025, 1, 31), D(2025, 2, 1)) and not field.is_open


def test_keys_stay_inside_the_limits(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen, value=(D(2024, 3, 12), D(2024, 3, 12)), minimum=D(2024, 3, 10), maximum=D(2024, 3, 25), max_days=5))
    months = opened(field)
    key(months, "Prior")
    assert months.cursor == D(2024, 3, 10)
    key(months, "Return")
    key(months, "Next")
    assert months.cursor == D(2024, 3, 14), "no further than the longest range"


def test_escape_closes_and_keeps_the_value(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen, value=(D(2024, 3, 5), D(2024, 3, 8))))
    months = opened(field)
    key(months, "Return")
    key(months, "Right")
    key(months, "Escape")
    assert not field.is_open and field.value == (D(2024, 3, 5), D(2024, 3, 8))
    assert opened(field).pending is None


def test_a_disabled_or_read_only_field_does_not_open(screen: tk.Tk) -> None:
    for state in ("disabled", "readonly"):
        field = show(DateRangeField(screen, value=(D(2024, 3, 5), D(2024, 3, 8)), state=state))
        field.open_popup()
        field.button.event_generate("<Button-1>")
        assert not field.is_open and str(field.entry.cget("state")) == state
    field = show(DateRangeField(screen))
    opened(field)
    field.configure(state="disabled")
    assert not field.is_open


# -- the styles ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("style", STYLES)
def test_in_a_classic_style_the_range_has_the_selection_colour_and_nothing_lights_up(screen: tk.Tk, style: str) -> None:
    theme.attach(screen, {"style": style})
    field = show(DateRangeField(screen, value=(D(2024, 3, 5), D(2024, 3, 8))))
    assert field.backing.relief == "sunken"
    months = opened(field)
    p = look.colours(months)
    fill, text = look.chosen(months, p, True)
    for day in (D(2024, 3, 5), D(2024, 3, 6), D(2024, 3, 8)):
        assert drawn(screen, months, day)[0] == fill and ink(months, day) == text
    assert not any(k[0] == "box" and p["accent_soft"] == k[4] != fill for k in screen.__dict__["_tkrad_paint"]), "no tint"
    assert drawn(screen, months, D(2024, 3, 20)) is None
    point(months, D(2024, 3, 20), "<Motion>")
    assert drawn(screen, months, D(2024, 3, 20)) is None, "nothing lights up under the pointer"
    point(months, D(2024, 3, 11))
    point(months, D(2024, 3, 14), "<Motion>")
    assert drawn(screen, months, D(2024, 3, 12)) is None, "no preview under the pointer"
    for _ in range(2):
        key(months, "Right")
    assert drawn(screen, months, D(2024, 3, 12))[0] == fill, "the keyboard does show the range it would choose"
    key(months, "Down")
    focus = look.style_colour(months, "focus", p["accent"])
    key(months, "Escape")
    months = opened(field)
    key(months, "Down")
    assert drawn(screen, months, D(2024, 3, 12)) == ("", focus, ""), "a line marks the day the keys are on"


# -- DateTimeField -------------------------------------------------------------------------------------------


def test_a_date_time_field_holds_one_datetime(screen: tk.Tk) -> None:
    seen: list[Any] = []
    events: list[int] = []
    field = show(DateTimeField(screen))
    assert field.value is None and field.date.text == "" and field.time.text == "" and field.error == ""
    field.on_change = seen.append
    field.bind("<<Changed>>", lambda _e: events.append(1))
    field.value = DT(2024, 3, 5, 14, 30, 59, 7)
    screen.update()
    assert field.value == DT(2024, 3, 5, 14, 30) and field.date.text == "2024-03-05" and field.time.text == "14:30"
    assert seen == [field.value] and events == [1]
    field.value = "2024-03-06 09:15"
    assert seen == [DT(2024, 3, 5, 14, 30), DT(2024, 3, 6, 9, 15)]
    field.value = None
    assert field.value is None and field.date.text == "" and field.time.text == ""
    assert seen[2:] == [None]


@pytest.mark.parametrize("bad", [5, "later", D(2024, 1, 1).strftime, DT(2024, 1, 1, tzinfo=datetime.UTC)])
def test_a_date_time_field_refuses_a_bad_value(screen: tk.Tk, bad: Any) -> None:
    with pytest.raises(ValueError):
        DateTimeField(screen, value=bad)


def test_typing_both_parts_makes_the_value_and_one_part_alone_does_not(screen: tk.Tk) -> None:
    seen: list[Any] = []
    field = show(DateTimeField(screen))
    field.on_change = seen.append
    field.date.insert(0, "2024-03-05")
    key(field.date.entry, "Return")
    assert field.value is None and seen == [] and "both" in field.error
    field.time.insert(0, "9:45")
    key(field.time.entry, "Return")
    assert field.value == DT(2024, 3, 5, 9, 45) and seen == [field.value] and field.error == ""
    key(field.time.entry, "Up")
    assert field.value is not None and field.value != DT(2024, 3, 5, 9, 45), "the arrows of the time field count"
    field.time.value = None
    assert field.value is None and seen[-1] is None


def test_a_date_time_field_keeps_to_its_limits(screen: tk.Tk) -> None:
    field = show(DateTimeField(screen, value=DT(2024, 3, 5, 12), minimum=DT(2024, 3, 5, 9), maximum=DT(2024, 3, 9, 17)))
    with pytest.raises(ValueError, match="on or after"):
        field.value = DT(2024, 3, 5, 8)
    with pytest.raises(ValueError, match="on or before"):
        field.value = DT(2024, 3, 9, 18)
    field.time.value = "08:00"
    assert field.value == DT(2024, 3, 5, 12) and "on or after" in field.error and field.time.invalid
    field.time.value = "10:00"
    assert field.value == DT(2024, 3, 5, 10) and field.error == "" and not field.time.invalid
    with pytest.raises(ValueError, match="after"):
        DateTimeField(screen, minimum=DT(2025, 1, 1), maximum=DT(2024, 1, 1))


def test_a_date_time_variable_goes_both_ways(screen: tk.Tk) -> None:
    variable = tk.StringVar(screen, "2024-05-01 08:30")
    field = show(DateTimeField(screen, variable=variable))
    assert field.value == DT(2024, 5, 1, 8, 30)
    field.time.value = "09:00"
    assert variable.get() == "2024-05-01 09:00"
    variable.set("2024-06-02 10:00")
    assert field.value == DT(2024, 6, 2, 10) and field.time.text == "10:00"
    variable.set("2024-06-")
    assert field.value == DT(2024, 6, 2, 10)
    variable.set("")
    assert field.value is None and field.date.text == ""
    seconds = tk.StringVar(screen)
    DateTimeField(screen, value=DT(2024, 1, 1, 1, 2, 3), seconds=True, variable=seconds)
    assert seconds.get() == "2024-01-01 01:02:03"
    with pytest.raises(ValueError, match="variable"):
        DateTimeField(screen, variable=tk.IntVar(screen))


def test_the_state_of_a_date_time_field_is_the_state_of_both_parts(screen: tk.Tk) -> None:
    field = show(DateTimeField(screen, state="disabled"))
    assert str(field.date.entry.cget("state")) == "disabled" == str(field.time.entry.cget("state"))
    field.configure(state="readonly")
    assert field.cget("state") == "readonly" == field.date.state == field.time.state
    field.set_enabled(False)
    assert field.state == "disabled" == field.date.state == field.time.state
    field.set_enabled(True)
    assert field.state == "readonly" == field.date.state, "enabling goes back to the mode before"
    with pytest.raises(ValueError, match="state"):
        field.configure(state="off")


@pytest.mark.parametrize("style", STYLES)
def test_in_a_classic_style_both_parts_lie_in_on_the_grey_of_the_window(screen: tk.Tk, style: str) -> None:
    theme.attach(screen, {"style": style})
    field = show(DateTimeField(screen, value=DT(2024, 3, 5, 12)))
    p = look.colours(screen)
    assert str(field.cget("background")) == look.behind(field)
    for part in (field.date, field.time):
        assert part.backing.relief == "sunken" and str(part.entry.cget("background")) == p["surface"] and part.button.is_button


def test_an_open_panel_follows_a_value_set_from_code(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen, value=(D(2024, 3, 5), D(2024, 3, 6))))
    months = opened(field)
    field.value = (D(2024, 3, 19), D(2024, 3, 21))
    screen.update()
    assert months.find_withtag("box2024-03-20") and not months.find_withtag("box2024-03-06")
    assert field.status.cget("text") == "3 days"


def test_the_last_month_of_the_calendar_draws_each_day_once(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen, value=(D(9999, 12, 31), D(9999, 12, 31))))
    months = opened(field)
    assert months.shown == ((9999, 11), (9999, 12)) and len(months.find_withtag("day9999-12-31")) == 1
    key(months, "Right")
    field.next_button.invoke()
    assert months.cursor == D(9999, 12, 31) and months.shown[1] == (9999, 12)


def test_enter_does_not_choose_a_day_that_is_not_shown(screen: tk.Tk) -> None:
    field = show(DateRangeField(screen, value=(D(2024, 3, 12), D(2024, 3, 12)), maximum=D(2024, 3, 25)))
    months = opened(field)
    for _ in range(3):
        field.next_button.invoke()
    key(months, "Return")
    assert months.pending is None and any(shown == (2024, 3) for shown in months.shown), "it shows the day first"
