"""YearHeatmap: the days in weeks, the shades, choosing, the tip, the styles and the awkward values."""

from __future__ import annotations

import datetime
import math
import tkinter as tk
from typing import Any

import pytest

from tkraft import look, paint, theme
from tkraft.yearheatmap import YearHeatmap, shade_of

D = datetime.date


def show(root: tk.Tk, data: Any = None, style: str | None = None, mode: str = "light", **options: Any) -> YearHeatmap:
    if style:
        theme.attach(root, {"style": style, "mode": mode})
    root.deiconify()
    options.setdefault("year", 2024)
    heat = YearHeatmap(root, data, **options)
    heat.pack()
    root.update()
    heat.focus_force()
    root.update()
    return heat


def middle(heat: YearHeatmap, day: D) -> tuple[int, int]:
    area = heat.day_area(day)
    assert area is not None
    return (area[0] + area[2]) // 2, (area[1] + area[3]) // 2


def send(heat: YearHeatmap, sequence: str, day: D | None = None, **more: Any) -> None:
    if day is not None:
        more["x"], more["y"] = middle(heat, day)
    heat.event_generate(sequence, **more)
    heat.update()


def squares(heat: YearHeatmap, tag: str) -> list[int]:
    return [item for item in heat.find_withtag(tag) if heat.type(item) == "rectangle"]


def texts(heat: YearHeatmap, tag: str) -> list[str]:
    return [heat.itemcget(item, "text") for item in heat.find_withtag(tag) if heat.type(item) == "text"]


@pytest.mark.parametrize(("year", "days"), [(2024, 366), (2025, 365), (1, 365), (9999, 365), (2000, 366), (1900, 365)])
def test_every_day_of_a_year_has_one_square(tk_root: tk.Tk, year: int, days: int) -> None:
    heat = show(tk_root, year=year)
    assert len(squares(heat, "day")) == days
    assert heat.start == D(year, 1, 1) and heat.end == D(year, 12, 31)


def test_days_stand_in_week_columns_from_the_first_weekday(tk_root: tk.Tk) -> None:
    heat = show(tk_root)  # 1 January 2024 is a Monday
    monday, tuesday, next_monday = (heat.day_area(D(2024, 1, number)) for number in (1, 2, 8))
    assert monday is not None and tuesday is not None and next_monday is not None
    assert tuesday[0] == monday[0] and tuesday[1] > monday[3]
    assert next_monday[1] == monday[1] and next_monday[0] > monday[2]
    assert texts(heat, "weekday") == ["Mon", "Wed", "Fri"]
    heat.first_weekday = 6
    tk_root.update()
    sunday_first = heat.day_area(D(2024, 1, 1))
    assert sunday_first is not None and sunday_first[1] > monday[1]
    assert texts(heat, "weekday") == ["Sun", "Tue", "Thu"]
    assert heat.day_at(*middle(heat, D(2024, 2, 29))) == D(2024, 2, 29)
    assert heat.day_at(0, 0) is None and heat.day_at(10000, 10000) is None


def test_months_are_named_and_a_range_over_two_years_says_which(tk_root: tk.Tk) -> None:
    heat = show(tk_root)
    assert texts(heat, "month") == ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    heat.set_range("2024-11-28", "2025-03-05")
    tk_root.update()
    assert texts(heat, "month") == ["Dec 2024", "Jan 2025", "Feb", "Mar"] or texts(heat, "month") == ["Dec", "Jan 2025", "Feb", "Mar"]
    assert len(squares(heat, "day")) == 98


def test_missing_zero_and_values_look_different(tk_root: tk.Tk) -> None:
    data = {D(2024, 3, 1): 0, D(2024, 3, 2): 1, D(2024, 3, 3): 8, D(2024, 3, 4): math.nan, D(2024, 3, 5): None}
    heat = show(tk_root, data)
    missing, zero, low, high = (fill_at_or_outline(heat, D(2024, 3, number)) for number in (10, 1, 2, 3))
    assert missing[0] == "" and missing[1] != ""  # an outline, not only another colour
    assert len({zero[0], low[0], high[0]}) == 3 and all((zero[0], low[0], high[0]))
    assert [heat.shade(D(2024, 3, number)) for number in (1, 2, 3, 4, 5)] == [0, 1, 4, None, None]
    assert heat.get("2024-03-04") is None and heat.get("2024-03-03") == 8.0
    assert "No data" in texts(heat, "legend") and {"Less", "More"} <= set(texts(heat, "legend"))
    assert len(squares(heat, "legend")) == 6  # grey, four shades and the empty one


def fill_at_or_outline(heat: YearHeatmap, day: D) -> tuple[str, str]:
    area = heat.day_area(day)
    assert area is not None
    x, y = middle(heat, day)
    for item in heat.find_enclosed(area[0] - 1, area[1] - 1, area[2] + 1, area[3] + 1):
        if "day" in heat.gettags(item):
            fill = str(heat.itemcget(item, "fill"))
            return fill, "" if fill else str(heat.itemcget(item, "outline"))
    raise AssertionError(f"no square at {day} ({x}, {y})")


def test_the_shades_of_awkward_values(tk_root: tk.Tk) -> None:
    assert [shade_of(value, 4, 0, 100) for value in (0, 1, 25, 26, 100)] == [0, 1, 1, 2, 4]
    assert [shade_of(value, 4, 7, 7) for value in (7,)] == [4]  # all equal
    assert shade_of(0, 4, 0, 0) == 0
    assert [shade_of(value, 4, -10, 10) for value in (-10, 0, 10)] == [1, 3, 4]
    assert shade_of(-3, 4, -3, -3) == 4
    assert [shade_of(value, 2, -1e308, 1e308) for value in (-1e308, 1e308)] == [1, 2]
    assert [shade_of(value, (-5, 0, 5), 0, 0) for value in (-6, -5, 4, 9)] == [0, 1, 2, 3]
    assert shade_of(5e-324, 4, 0, 1e308) == 1
    heat = show(tk_root, {D(2024, 1, 1): 3, D(2024, 1, 2): 3, D(2023, 1, 1): 900})
    assert heat.shade(D(2024, 1, 1)) == 4  # a value outside the year does not set the scale
    heat.levels = [2, 4]
    tk_root.update()
    assert heat.shade(D(2024, 1, 1)) == 1 and heat.shades == 2 and len(squares(heat, "legend")) == 4


def test_bad_arguments_name_what_is_wrong(tk_root: tk.Tk) -> None:
    bad: list[tuple[dict[str, Any], str]] = [
        ({"data": {D(2024, 1, 1): math.inf}}, "inf"), ({"data": {D(2024, 1, 1): "3"}}, "'3'"), ({"data": {D(2024, 1, 1): 10**400}}, "data"),
        ({"data": {D(2024, 1, 1): True}}, "True"), ({"data": {None: 1}}, "data"), ({"data": [1]}, "data"),
        ({"data": {"2024-01-01": 1, D(2024, 1, 1): 2}}, "twice"), ({"year": 0}, "year"), ({"year": 2024, "start": D(2024, 1, 1)}, "year"),
        ({"start": D(2024, 1, 1)}, "start"), ({"start": "2024-02-01", "end": "2024-01-01"}, "end"), ({"start": "2000-01-01", "end": "2024-01-01"}, "days"),
        ({"levels": 0}, "levels"), ({"levels": [3, 3]}, "levels"), ({"levels": [math.nan]}, "levels"), ({"levels": "4"}, "levels"),
        ({"colour": "nonsense"}, "nonsense"), ({"first_weekday": 7}, "first_weekday"), ({"tip": 3}, "tip"), ({"state": "off"}, "off"),
    ]
    for options, word in bad:
        with pytest.raises(ValueError, match=word):
            YearHeatmap(tk_root, **options)
    heat = show(tk_root)
    with pytest.raises(ValueError, match="2030"):
        heat.value = "2030-01-01"
    with pytest.raises(ValueError, match="inf"):
        heat.set_day("2024-01-01", -math.inf)
    assert heat.data == {}


def test_values_change_through_the_data_and_set_day(tk_root: tk.Tk) -> None:
    heat = show(tk_root)
    grey = fill_at_or_outline(heat, D(2024, 5, 1))[0]
    heat.set_day("2024-05-01", 5)
    tk_root.update()
    assert grey == "" and fill_at_or_outline(heat, D(2024, 5, 1))[0] != ""
    heat.set_day("2024-05-01", None)
    assert heat.data == {}
    heat.data = {"2024-05-02": 1}
    assert heat.data == {D(2024, 5, 2): 1.0}


def test_a_click_chooses_a_day_and_a_double_click_opens_it(tk_root: tk.Tk) -> None:
    heat = show(tk_root)
    seen: list[Any] = []
    opened: list[D] = []
    heat.on_change, heat.on_activate = seen.append, opened.append
    send(heat, "<ButtonPress-1>", D(2024, 7, 4), time=1000)
    assert heat.value == D(2024, 7, 4) and seen == [D(2024, 7, 4)] and squares(heat, "chosen") and opened == []
    send(heat, "<ButtonPress-1>", D(2024, 7, 4), time=1100)  # the second press soon after makes a double click
    assert opened == [D(2024, 7, 4)] and seen == [D(2024, 7, 4)]
    heat.set_year(2025)
    assert heat.value is None and seen[-1] is None


def test_the_keys_choose_days_as_they_lie_on_the_grid(tk_root: tk.Tk) -> None:
    heat = show(tk_root)
    opened: list[D] = []
    heat.on_activate = opened.append
    heat.value = D(2024, 3, 13)
    for keysym, day in (("Down", D(2024, 3, 14)), ("Right", D(2024, 3, 21)), ("Up", D(2024, 3, 20)), ("Left", D(2024, 3, 13)),
                        ("Next", D(2024, 4, 13)), ("Prior", D(2024, 3, 13)), ("End", D(2024, 12, 31)), ("Right", D(2024, 12, 31)),
                        ("Down", D(2024, 12, 31)), ("Home", D(2024, 1, 1)), ("Up", D(2024, 1, 1))):
        send(heat, f"<Key-{keysym}>")
        assert heat.value == day, keysym
    send(heat, "<Key-Return>")
    assert opened == [D(2024, 1, 1)]
    send(heat, "<Key-Escape>")
    assert heat.value is None
    heat.set_range("9999-12-01", "9999-12-31")
    heat.value = "9999-12-31"
    send(heat, "<Key-Down>")
    send(heat, "<Key-Next>")
    assert heat.value == D(9999, 12, 31)


def test_the_tip_gives_the_day_and_its_value(tk_root: tk.Tk) -> None:
    heat = show(tk_root, {"2024-03-05": 7, "2024-03-06": 2.5})
    send(heat, "<Motion>", D(2024, 3, 5))
    assert heat._tip.text() == "Tuesday 5 March 2024: 7"
    heat._tip.show()
    assert heat._tip._tip is not None
    send(heat, "<Leave>")
    assert heat._tip._tip is None
    send(heat, "<Motion>", D(2024, 3, 7))
    assert heat._tip.text() == "Thursday 7 March 2024: no data"
    send(heat, "<Leave>")
    heat.value = "2024-03-05"
    send(heat, "<Key-Down>")
    assert heat._tip.text() == "Wednesday 6 March 2024: 2.5" and heat._tip._job is not None
    heat.tip = lambda day, value: f"{day.day}={value}"
    assert heat._tip.text() == "6=2.5"


def test_a_disabled_heatmap_takes_no_input_and_is_pale(tk_root: tk.Tk) -> None:
    heat = show(tk_root, {"2024-03-05": 7})
    lively = fill_at_or_outline(heat, D(2024, 3, 5))[0]
    heat.configure(state="disabled")
    tk_root.update()
    send(heat, "<ButtonPress-1>", D(2024, 3, 5))
    send(heat, "<Motion>", D(2024, 3, 5))
    send(heat, "<Key-Right>")
    assert heat.value is None and heat._tip.text() == "" and fill_at_or_outline(heat, D(2024, 3, 5))[0] != lively


def test_a_narrow_heatmap_shrinks_then_scrolls_to_the_chosen_day(tk_root: tk.Tk) -> None:
    heat = show(tk_root, width=300, height=150)
    heat.value = "2024-12-31"
    tk_root.update()
    area = heat.day_area("2024-12-31")
    assert area is not None and area[2] <= heat.winfo_width() and area[2] - area[0] < 13
    heat.value = "2024-01-01"
    tk_root.update()
    first = heat.day_area("2024-01-01")
    assert first is not None and first[0] >= 0 and heat.day_at(*middle(heat, D(2024, 1, 1))) == D(2024, 1, 1)
    send(heat, "<Button-5>")
    moved = heat.day_area("2024-01-01")
    assert moved is not None and moved[0] < first[0]


@pytest.mark.parametrize(("style", "mode"), [("modern", "light"), ("modern", "dark"), ("win95", "light"), ("beos", "light")])
def test_it_draws_in_every_style_and_follows_a_change(tk_root: tk.Tk, style: str, mode: str) -> None:
    heat = show(tk_root, {"2024-03-05": 7, "2024-03-06": 0}, style, mode)
    colour = fill_at_or_outline(heat, D(2024, 3, 5))[0]
    assert colour == look.blend(heat, heat.backdrop(), look.colours(heat)["accent"], 1)
    other = "win95" if style != "win95" else "modern"
    theme.attach(tk_root).set_style(other)
    tk_root.update()
    assert fill_at_or_outline(heat, D(2024, 3, 5))[0] == look.blend(heat, heat.backdrop(), look.colours(heat)["accent"], 1)


def test_a_destroyed_heatmap_with_a_tip_waiting_is_quiet(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: errors.append(error))
    heat = show(tk_root)
    heat.value = "2024-03-05"
    send(heat, "<Key-Down>")
    heat.invalidate()
    heat.destroy()
    tk_root.after(700, tk_root.quit)
    tk_root.mainloop()
    assert errors == []


def ratio(widget: tk.Misc, first: str, second: str) -> float:
    return theme.contrast_ratio(*(look.hex_of(paint.rgb(widget, colour)) for colour in (first, second)))


@pytest.mark.parametrize("colour", ["accent", "yellow"])
@pytest.mark.parametrize("mode", ["light", "dark"])
def test_every_square_is_seen_in_high_contrast(tk_root: tk.Tk, mode: str, colour: str) -> None:
    theme.attach(tk_root, {"contrast": "high", "mode": mode})
    values = {D(2024, 1, day): day - 1 for day in range(1, 6)}  # zero and each of the four shades
    heat = show(tk_root, values, colour=colour)
    page = heat.backdrop()
    fills, line = heat._fills(look.colours(heat))
    drawn = {str(heat.itemcget(item, "fill")) for item in squares(heat, "day")} - {""}
    assert drawn == set(fills) and len(drawn) == 5
    strengths = [ratio(heat, fill, page) for fill in fills]
    assert min(strengths) >= 3, strengths
    assert strengths[1:] == sorted(strengths[1:]) and strengths[1] >= 1.2 * strengths[0], strengths
    missing = squares(heat, "missing")[0]
    assert str(heat.itemcget(missing, "outline")) == line and ratio(heat, line, page) >= 3


def test_values_next_to_zero_have_a_shade() -> None:
    assert shade_of(0.0, 4, -5e-324, 0.0) == 4
    assert shade_of(-5e-324, 4, -5e-324, 0.0) == 1
