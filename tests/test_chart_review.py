"""Chart: numbers that were drawn in the wrong place, lost or named wrongly, and states that left a chart stuck."""

from __future__ import annotations

import os
import time
import tkinter as tk
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from tkraft.chart import Chart, Series, shown
from tkraft.chart_data import bin_edges, count_in_bins
from tkraft.chart_plot import Spot
from tkraft.chart_scale import time_ticks

BERLIN, NEW_YORK = ZoneInfo("Europe/Berlin"), ZoneInfo("America/New_York")


def make(root: tk.Tk, labels: Any, series: Any, **options: Any) -> Chart:
    chart = Chart(root, **options)
    chart.set_data(labels, series)
    root.deiconify()
    chart.place(x=0, y=0, width=700, height=420)
    root.update()
    return chart


def drawn(chart: Chart) -> dict[tuple[str, int], Any]:
    return {(hit.series, hit.index): hit.value for hit in chart._plot.hits()}


@pytest.fixture
def berlin_clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    before = os.environ.get("TZ")
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    if before is None:
        monkeypatch.delenv("TZ")
    else:
        monkeypatch.setenv("TZ", before)
    time.tzset()


# -- places -------------------------------------------------------------------------------


def test_points_on_a_logarithmic_second_axis_stand_at_its_values(tk_root: tk.Tk) -> None:
    chart = make(tk_root, ["a", "b", "c"], {"Left": [1000, 2000, 3000], "Right": Series([1, 10, 100], kind="point", axis="right")}, kind="combo")
    chart.set_axis("y2", log=True)
    tk_root.update()
    _left, top, _right, base = chart._plot.area
    heights = [hit.geometry[1] for hit in chart._plot.hits() if hit.series == "Right"]
    assert heights == pytest.approx([base, (top + base) / 2, top])


def test_the_highest_point_is_drawn_when_it_is_a_rounding_error_above_the_last_tick(tk_root: tk.Tk) -> None:
    high = 3.4000000000000004
    chart = make(tk_root, [2.4, 2.5, 2.9, high], {"A": [2.5, high, 2.9000000000000004, 2.4000000000000004]}, kind="scatter")
    assert len(chart.hits) == 4
    for low, top in ((1.0, 6.1), (0.3, 8.0), (0.7, 5.3)):
        chart.set_data([1, 2, 3], {"A": [low, (low + top) / 2, top]})
        chart.set_axis("y", minimum=low, maximum=top)
        for height in range(300, 420, 7):
            assert len(chart._compose(700, height)[1].hits()) == 3, (low, top, height)
        chart.set_axis("y", minimum=None, maximum=None)


def test_no_value_falls_out_of_the_bins_of_a_histogram() -> None:
    values = [0.35000000000000003, 0.31]
    assert sum(count_in_bins(values, bin_edges(values, None))) == 2


def test_dense_bars_show_the_highest_and_the_lowest_value_of_a_column(tk_root: tk.Tk) -> None:
    values = [0.0] * 100_000
    values[50_000], values[50_001] = 90.0, -100.0
    chart = make(tk_root, range(100_000), {"A": values}, kind="bar")
    assert {90.0, -100.0} <= set(drawn(chart).values())
    chart.kind = "stacked"
    tk_root.update()
    assert {90.0, -100.0} <= set(drawn(chart).values())


def test_the_tooltip_of_a_dense_bar_names_the_value_that_is_drawn(tk_root: tk.Tk) -> None:
    values = [1.0 + number % 7 for number in range(100_000)]
    values[50_010] = 50.0
    chart = make(tk_root, range(100_000), {"A": values}, kind="bar")
    x0, top, x1, _bottom = next(hit.geometry for hit in chart._plot.hits() if hit.value == 50.0)
    assert chart.tooltip_at((x0 + x1) // 2, top + 40) == "A, 50010: 50"
    assert chart.values_at(x0, top + 40)[0] == "50010"  # type: ignore[index]


def test_a_long_line_on_a_logarithmic_axis_keeps_its_lowest_value(tk_root: tk.Tk) -> None:
    values = [100.0] * 100_000
    values[50_040], values[50_043] = 0.001, -5.0
    chart = make(tk_root, range(100_000), {"A": values})
    chart.set_axis("y", log=True)
    tk_root.update()
    assert min(drawn(chart).values()) == 0.001


def test_the_smallest_bar_on_a_logarithmic_axis_can_be_seen(tk_root: tk.Tk) -> None:
    chart = make(tk_root, ["a", "b"], {"A": [10, 1000]}, kind="bar")
    chart.set_axis("y", log=True)
    tk_root.update()
    assert all(hit.geometry[3] - hit.geometry[1] > 20 for hit in chart._plot.hits())


def test_stacked_parts_beyond_fixed_limits_are_not_drawn(tk_root: tk.Tk) -> None:
    chart = make(tk_root, ["a", "b"], {"A": [-20, -30]}, kind="stacked")
    chart.set_axis("y", minimum=50, maximum=60)
    tk_root.update()
    assert chart.hits == []


def test_the_keyboard_points_at_the_far_end_of_a_negative_part(tk_root: tk.Tk) -> None:
    chart = make(tk_root, ["a"], {"A": [-1], "B": [-4]}, kind="stacked")
    assert chart._plot.place(Spot(0, "B"))[1] == pytest.approx(chart._plot.across(-5))


def test_numbers_of_a_million_and_more_keep_their_digits() -> None:
    assert (shown(1234567), shown(-98765432.5), shown(2.5e20)) == ("1,234,567", "-98,765,432.5", "2.5e+20")


# -- times --------------------------------------------------------------------------------


def test_time_ticks_stay_on_midnight_after_the_clocks_change() -> None:
    def ticks(first: datetime, last: datetime, count: int) -> list[str]:
        return [text for _at, text in time_ticks(first.timestamp(), last.timestamp(), count, BERLIN)]

    assert ticks(datetime(2024, 10, 25, tzinfo=BERLIN), datetime(2024, 10, 30, tzinfo=BERLIN), 6) == ["25 Oct", "26 Oct", "27 Oct", "28 Oct", "29 Oct", "30 Oct"]
    assert ticks(datetime(2024, 9, 1, tzinfo=BERLIN), datetime(2025, 2, 1, tzinfo=BERLIN), 6) == ["Sep", "Oct", "Nov", "Dec", "2025", "Feb"]
    assert ticks(datetime(2024, 3, 30, tzinfo=BERLIN), datetime(2024, 4, 1, 12, tzinfo=BERLIN), 7) == ["30 Mar", "12:00", "31 Mar", "12:00", "1 Apr", "12:00"]


def test_time_ticks_are_an_hour_apart_through_the_change_of_the_clocks() -> None:
    first = datetime(2024, 10, 27, 0, tzinfo=BERLIN).timestamp()
    found = time_ticks(first, first + 6 * 3600, 6, BERLIN)
    assert [at - first for at, _text in found] == sorted({at - first for at, _text in found})
    assert [text for _at, text in found][:3] == ["27 Oct", "01:00", "02:00"] and found[-1][1] == "05:00"
    spring = datetime(2024, 3, 31, 0, tzinfo=BERLIN).timestamp()
    assert [text for _at, text in time_ticks(spring, spring + 4 * 3600, 4, BERLIN)] == ["31 Mar", "01:00", "03:00", "04:00", "05:00"]


def test_dates_without_a_zone_mean_the_zone_of_the_chart(tk_root: tk.Tk) -> None:
    days = [datetime(2024, 1, day, tzinfo=NEW_YORK) for day in range(1, 11)]
    chart = make(tk_root, days, {"A": list(range(10))}, x_scale="time", zoom=True)
    chart.zoom_to(date(2024, 1, 3), datetime(2024, 1, 5))
    assert chart.view_range == (days[2], days[4])
    chart.add_reference(date(2024, 1, 3), axis="x")
    assert chart.references[0].low == days[2].timestamp()


def test_new_data_does_not_inherit_the_zone_of_the_old(tk_root: tk.Tk) -> None:
    chart = make(tk_root, [datetime(2024, 1, 1, tzinfo=NEW_YORK)], {"A": [1]}, x_scale="time")
    chart.set_data([datetime(2024, 1, 1, 9)], {"A": [1]})
    assert chart.labels == ["1 Jan 2024 09:00"]


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="the time zone of the process cannot be changed here")
def test_timestamps_keep_their_distance_when_the_clocks_go_back(tk_root: tk.Tk, berlin_clock: None) -> None:
    first = 1729985400  # 01:30 in Berlin on 27 October 2024, half an hour before the hour that comes twice
    chart = make(tk_root, [first], {"A": [0]}, x_scale="time")
    for step in range(1, 8):
        chart.append(first + 1800 * step, {"A": step})
    tk_root.update()
    places = [hit.geometry[0] for hit in chart._plot.hits()]
    assert [b - a for a, b in zip(places, places[1:])] == pytest.approx([(places[-1] - places[0]) / 7] * 7)
    assert chart.labels[0] == "27 Oct 2024 01:30" and chart.labels[-1] == "27 Oct 2024 04:00"
    assert chart.view_range[0] == datetime(2024, 10, 27, 1, 30), "still a moment without a zone"


# -- data that changes --------------------------------------------------------------------


def test_keep_drops_the_oldest_points_of_a_scatter_chart_and_not_the_leftmost(tk_root: tk.Tk) -> None:
    chart = make(tk_root, [5, 1, 4, 2, 3], {"A": [50, 10, 40, 20, 30], "B": Series([1, 2, 3, 4, 5], x=[9, 8, 7, 6, 5], sizes=[1, 2, 3, 4, 5])}, kind="scatter")
    chart.append(0, {"A": 0, "B": 6}, keep=3)
    tk_root.update()
    assert chart.series == {"A": [20, 30, 0], "B": [4, 5, 6]}
    assert drawn(chart) == {(name, index): value for name, values in chart.series.items() for index, value in enumerate(values)}
    assert chart.tracks[1].sizes == [5, 4, None], "of the points at 5, 6 and 0"


def test_keep_counts_a_point_without_a_position(tk_root: tk.Tk) -> None:
    chart = make(tk_root, [None, None, 3, 4, 5, 6], {"A": [1, 2, 30, 40, 50, 60]}, kind="scatter")
    chart.append(7, {"A": 70}, keep=5)
    tk_root.update()
    assert drawn(chart) == {("A", index): value for index, value in enumerate([30, 40, 50, 60, 70])}
    assert chart.skipped == 0


def test_a_value_that_was_skipped_is_no_longer_counted_once_it_is_dropped(tk_root: tk.Tk) -> None:
    chart = make(tk_root, ["a", "b"], {"A": [1, "x"]})
    chart.append("c", {"A": "y"}, keep=3)
    assert chart.skipped == 2
    chart.append("d", {"A": 1}, keep=2)
    assert chart.skipped == 1
    chart.append("e", {"A": 1}, keep=2)
    assert chart.skipped == 0


@pytest.mark.parametrize("between", ["histogram", "candlestick"])
def test_the_data_comes_back_after_another_kind(tk_root: tk.Tk, between: str) -> None:
    chart = make(tk_root, ["a", "b", "c"], {"A": [1, "x", 3]})
    chart.kind = between
    tk_root.update()
    chart.kind = "bar"
    assert (chart.series, chart.labels, chart.skipped) == ({"A": [1, None, 3]}, ["a", "b", "c"], 1)
    chart.kind = "histogram"
    chart.append("d", {"A": 4}, keep=3)
    chart.kind = "line"
    assert (chart.series, chart.labels) == ({"A": [None, 3, 4]}, ["b", "c", "d"])


def test_a_logarithmic_axis_refuses_a_kind_that_adds_up(tk_root: tk.Tk) -> None:
    chart = make(tk_root, ["a", "b"], {"A": [1, 10], "B": [1, 10]}, kind="bar")
    chart.set_axis("y", log=True)
    with pytest.raises(ValueError, match="log cannot be used with the kind 'stacked'"):
        chart.kind = "stacked"
    assert chart.kind == "bar"
    chart.set_axis("y", log=False)
    chart.kind = "stacked"
    assert chart.kind == "stacked"


def test_a_reference_the_new_data_has_no_place_for_does_not_stop_the_drawing(tk_root: tk.Tk) -> None:
    chart = make(tk_root, ["Jan", "Feb"], {"A": [1, 2]})
    chart.add_reference("Feb", axis="x")
    chart.set_data(None, {"A": Series([1, 5], x=[1, 2])})
    chart.redraw()
    assert len(chart.hits) == 2 and chart.references == []


def test_labels_are_in_the_order_of_the_values(tk_root: tk.Tk) -> None:
    chart = make(tk_root, [date(2024, 1, 3), None, date(2024, 1, 1)], {"A": [3, 2, 1]}, x_scale="time")
    assert chart.labels == ["3 Jan 2024", "", "1 Jan 2024"] and chart.series == {"A": [3, 2, 1]}


def test_a_binding_that_is_refused_leaves_the_old_one(tk_root: tk.Tk) -> None:
    rows = [{"x": "a", "n": 1, "m": 2}]
    chart = make(tk_root, [], {})
    chart.bind_model(rows, "x", "n")
    model = chart._model
    with pytest.raises(ValueError, match="nonsense"):
        chart.bind_model(rows, "x", "m", {"m": {"colour": "nonsense"}})
    assert chart._model is model and chart._columns[1] == ["n"] and chart.series == {"n": [1]}


# -- the view and the keyboard ------------------------------------------------------------


def test_hiding_the_series_in_view_shows_what_is_left(tk_root: tk.Tk) -> None:
    chart = make(tk_root, None, {"A": Series([1, 2, 3], x=[0, 1, 2]), "B": Series([1, 2, 3], x=[100, 101, 102])}, zoom=True)
    chart.zoom_to(100, 102)
    chart.set_visible("B", False)
    tk_root.update()
    assert not chart.zoomed and len(chart.hits) == 3


def test_the_legend_may_go_while_the_keyboard_is_on_it(tk_root: tk.Tk) -> None:
    failed: list[Any] = []
    tk_root.report_callback_exception = lambda *error: failed.append(error[1])  # type: ignore[method-assign,assignment]
    chart = make(tk_root, ["a", "b"], {"A": [1, 2], "B": [2, 1]})
    chart.focus_force()
    chart.event_generate("<KeyPress-l>")
    chart.set_data(["a", "b"], {"A": [1, 2]})
    tk_root.update()
    chart.event_generate("<KeyPress-Right>")
    tk_root.update()
    assert failed == [] and chart._cursor is not None, "the arrows are back at the values"


@pytest.mark.parametrize(("call", "message"), [
    (lambda chart: chart.zoom_to(float("inf"), 1), "start must be a date or time, not inf"),
    (lambda chart: chart.zoom_to("later", 1), "start must be a date or time, not 'later'"),
    (lambda chart: chart.set_axis("x", maximum=float("inf")), "maximum must be a date or time, not inf"),
    (lambda chart: chart.add_reference(1e30, axis="x"), "value must be a date or time, not 1e[+]30"),
    (lambda chart: chart.zoom_to(1, 2, y=(1,)), "y must be a lower and a higher value"),
    (lambda chart: chart.zoom_to(1, 2, y=5), "y must be a lower and a higher value"),
    (lambda chart: chart.zoom_by(float("inf")), "factor must be finite, not inf"),
])
def test_bad_ends_are_named(tk_root: tk.Tk, call: Any, message: str) -> None:
    chart = make(tk_root, [date(2024, 1, 3), date(2024, 1, 9)], {"A": [3, 1]}, x_scale="time")
    with pytest.raises(ValueError, match=message):
        call(chart)
