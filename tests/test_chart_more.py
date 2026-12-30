"""Chart: the funnel, the waterfall and the box plot."""

from __future__ import annotations

import statistics
import tkinter as tk
import xml.etree.ElementTree as ET
from typing import Any

import pytest

from tkraft.chart import Chart
from tkraft.chart_data import quantile, summarize

SVG = "{http://www.w3.org/2000/svg}"


def show(root: tk.Tk, chart: Chart, width: int = 460, height: int = 320) -> Chart:
    root.deiconify()
    chart.place(x=0, y=0, width=width, height=height)
    root.update()
    return chart


def texts(chart: Chart) -> list[str]:
    return [chart.itemcget(item, "text") for item in chart.find_all() if chart.type(item) == "text"]


def key(chart: Chart, name: str) -> None:
    chart.focus_force()
    chart.update()
    chart.event_generate(f"<KeyPress-{name}>")
    chart.update()


def middle(box: tuple[float, ...]) -> tuple[int, int]:
    return round((box[0] + box[2]) / 2), round((box[1] + box[3]) / 2)


def click(chart: Chart, x: int, y: int) -> None:
    chart.event_generate("<Motion>", x=x, y=y)
    chart.event_generate("<ButtonPress-1>", x=x, y=y)
    chart.event_generate("<ButtonRelease-1>", x=x, y=y)
    chart.update()


def funnel(root: tk.Tk, **options: Any) -> Chart:
    chart = Chart(root, kind="funnel", **options)
    chart.set_data(["Visits", "Carts", "Paid"], {"Shop": [1000, 500, 250]})
    return show(root, chart)


# -- funnel ------------------------------------------------------------------------------------------


def test_funnel_stages_are_centred_below_each_other_as_wide_as_their_values(tk_root: tk.Tk) -> None:
    chart = funnel(tk_root)
    first, second, third = (place for _shape, place, _text in chart.hits)
    assert first[3] < second[1] and second[3] < third[1]
    assert first[0] + first[2] == pytest.approx(second[0] + second[2], abs=2) and second[0] + second[2] == pytest.approx(third[0] + third[2], abs=2)
    assert (second[2] - second[0]) / (first[2] - first[0]) == pytest.approx(0.5, abs=0.02)
    assert (third[2] - third[0]) / (first[2] - first[0]) == pytest.approx(0.25, abs=0.02)
    assert {"Visits", "Carts", "Paid", "1,000 (100%)", "250 (25%)"} <= set(texts(chart))
    assert len([item for item in chart.find_withtag("join") if chart.type(item) == "image"]) == 4  # a shape and a picture of its sides between each pair of stages


def test_funnel_tells_the_share_of_the_first_and_of_the_previous_stage(tk_root: tk.Tk) -> None:
    clicked: list[tuple[str, int, float]] = []
    chart = funnel(tk_root, on_click=lambda *what: clicked.append(what))
    x, y = middle(chart.hits[2][1])
    assert chart.tooltip_at(x, y) == "Paid: 250 (25%)"
    click(chart, x, y)
    assert {"Paid", "25%", "50%", "Of first", "Of previous"} <= set(texts(chart))
    assert clicked == [("Shop", 2, 250)]
    assert chart.values_at(x, y) == ("Paid", [("Shop", 250, chart.values_at(x, y)[1][0][2])])


def test_funnel_keys_go_down_the_stages_and_return_clicks(tk_root: tk.Tk) -> None:
    clicked: list[int] = []
    chart = funnel(tk_root, on_click=lambda _name, index, _value: clicked.append(index))
    for name in ("Down", "Down", "Return", "Up", "Return"):
        key(chart, name)
    assert clicked == [1, 0]


def test_funnel_legend_leaves_a_stage_out_and_bad_values_are_counted(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="funnel")
    chart.set_data(["a", "b", "c", "d", "e"], {"One": [10, -3, "x", None, 5]})
    show(tk_root, chart)
    assert [text for _shape, _place, text in chart.hits] == ["a: 10 (100%)", "e: 5 (50%)"]
    assert chart.skipped == 2
    chart.toggle("a")
    tk_root.update()
    assert [text for _shape, _place, text in chart.hits] == ["e: 5 (100%)"]


def test_funnel_without_anything_to_show_says_so_and_zero_keeps_its_row(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="funnel")
    chart.set_data(["a", "b"], {"One": [0, None]})
    show(tk_root, chart)
    assert "No data" in texts(chart) and chart.hits == []
    chart.set_data(["a", "b"], {"One": [4, 0]})
    tk_root.update()
    assert len(chart.hits) == 2 and chart.hits[1][1][2] - chart.hits[1][1][0] <= 4
    chart.set_data([], {"One": []})
    tk_root.update()
    assert "No data" in texts(chart)


def test_funnel_of_very_many_stages_says_why_it_cannot_be_drawn(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="funnel", legend=False)
    chart.set_data(range(5000), {"One": [1] * 5000})
    show(tk_root, chart)
    assert "Too many stages for this height" in texts(chart) and chart.hits == []


def test_funnel_from_a_model_and_as_svg(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="funnel", title="Sales")
    chart.bind_model([{"stage": "Lead", "n": 8}, {"stage": "Won", "n": 2}], x="stage", y="n")
    show(tk_root, chart)
    assert [text for _shape, _place, text in chart.hits] == ["Lead: 8 (100%)", "Won: 2 (25%)"]
    picture = ET.fromstring(chart.to_svg())
    words = [element.text for element in picture.iter(f"{SVG}text")]
    assert "Lead" in words and "2 (25%)" in words and picture.find(f"{SVG}polygon") is not None
    with pytest.raises(ValueError, match="overview"):
        Chart(tk_root, kind="funnel", overview=True)
    with pytest.raises(ValueError, match="no axis to zoom"):
        chart.zoom_to(0, 1)
    with pytest.raises(ValueError, match="log cannot be used"):
        chart.set_axis("y", log=True)


# -- waterfall ---------------------------------------------------------------------------------------


def waterfall(root: tk.Tk, **options: Any) -> Chart:
    chart = Chart(root, kind="waterfall", **options)
    chart.set_data(["Start", "Sales", "Fees", "Net"], {"Cash": [("total", 100), 50, -30, "total"]})
    return show(root, chart)


def bars(chart: Chart) -> list[tuple[float, ...]]:
    return [place for _shape, place, _text in chart.hits]


def test_waterfall_bars_start_where_the_one_before_ended_and_totals_stand_on_zero(tk_root: tk.Tk) -> None:
    chart = waterfall(tk_root)
    start, sales, fees, net = bars(chart)
    zero = chart._plot.across(0)
    assert start[3] == pytest.approx(zero, abs=1) and net[3] == pytest.approx(zero, abs=1)
    assert sales[3] == pytest.approx(start[1], abs=1) and fees[1] == pytest.approx(sales[1], abs=1)
    assert net[1] == pytest.approx(fees[3], abs=1)
    assert [text for _s, _p, text in chart.hits] == ["Cash, Start: total 100", "Cash, Sales: +50", "Cash, Fees: -30", "Cash, Net: total 120"]
    assert {"+50", "-30", "120", "Increase", "Decrease", "Total"} <= set(texts(chart))


def test_waterfall_rising_and_falling_bars_differ_in_more_than_colour(tk_root: tk.Tk) -> None:
    chart = waterfall(tk_root)
    picture = ET.fromstring(chart.to_svg())
    outlined = [element for element in picture.iter(f"{SVG}rect") if element.get("stroke") and element.get("stroke-width") == "2"]
    fees = bars(chart)[2]
    assert any(float(element.get("x")) == pytest.approx(fees[0], abs=1) for element in outlined)
    sales = bars(chart)[1]
    assert not any(float(element.get("x")) == pytest.approx(sales[0], abs=1) for element in outlined)


def test_waterfall_tip_keys_and_click(tk_root: tk.Tk) -> None:
    clicked: list[tuple[str, int, float]] = []
    chart = waterfall(tk_root, on_click=lambda *what: clicked.append(what))
    x, y = middle(bars(chart)[2])
    click(chart, x, y)
    assert {"Fees", "-30", "Total so far", "120"} <= set(texts(chart))
    for name in ("Right", "Right", "Return"):
        key(chart, name)
    assert clicked == [("Cash", 2, -30), ("Cash", 1, 50)]
    assert chart.values_at(x, y)[1][0][:2] == ("Cash", -30)


def test_waterfall_goes_below_zero_skips_what_is_not_a_number_and_reads_a_model(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="waterfall")
    chart.bind_model([{"m": "a", "d": 5}, {"m": "b", "d": "oops"}, {"m": "c", "d": None}, {"m": "d", "d": -20}, {"m": "e", "d": "total"}], x="m", y="d")
    show(tk_root, chart)
    assert chart.skipped == 1
    assert [text for _s, _p, text in chart.hits] == ["d, a: +5", "d, d: -20", "d, e: total -15"]
    zero = chart._plot.across(0)
    assert bars(chart)[2][1] == pytest.approx(zero, abs=1) and bars(chart)[2][3] > zero + 5


def test_waterfall_append_with_keep_and_a_total_as_the_new_value(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="waterfall")
    chart.set_data(["a", "b"], {"One": [5, 3]})
    show(tk_root, chart)
    chart.append("c", "total")
    tk_root.update()
    assert chart.hits[-1][2] == "One, c: total 8"
    chart.append("d", -1, keep=3)
    tk_root.update()
    assert [text for _s, _p, text in chart.hits] == ["One, b: +3", "One, c: total 3", "One, d: -1"]


def test_waterfall_of_many_steps_draws_no_more_bars_than_there_are_pixels(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="waterfall")
    chart.set_data(range(20000), {"One": [1, -1] * 10000})
    show(tk_root, chart)
    assert 0 < len(chart.hits) <= 2 * 460


def test_waterfall_has_no_log_axis_and_no_overview_and_says_when_it_is_empty(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="overview"):
        Chart(tk_root, kind="waterfall", overview=True)
    chart = Chart(tk_root, kind="waterfall")
    with pytest.raises(ValueError, match="log cannot be used"):
        chart.set_axis("y", log=True)
    chart.set_data([], {"One": []})
    show(tk_root, chart)
    assert "No data" in texts(chart)
    chart.set_data(["a"], {"One": [1]})
    chart.set_visible("One", False)
    tk_root.update()
    assert "Everything is hidden" in texts(chart)


# -- box plot ----------------------------------------------------------------------------------------

ONE = [12, 14, 15, 17, 18, 21, 22, 24, 41]


def boxplot(root: tk.Tk, **options: Any) -> Chart:
    chart = Chart(root, kind="boxplot", **options)
    chart.set_data(None, {"One": ONE, "Two": [2, 18, 20, 21, 22, 23, 25]})
    return show(root, chart)


def test_quartiles_are_those_of_the_inclusive_method_and_whiskers_stop_at_values() -> None:
    values = [7, 1, 9, 3, 4, 100, 8]
    ordered = sorted(values)
    assert [quantile(ordered, part) for part in (0.25, 0.5, 0.75)] == statistics.quantiles(values, n=4, method="inclusive")
    summary = summarize(values)
    assert summary is not None and (summary.low, summary.high, summary.count) == (1, 9, 7) and summary.outliers == ((5, 100),)
    low = summarize([0, 100, 100, 100])
    assert low is not None and low.low == low.q1 == 75 and low.outliers == ((0, 0),)
    single = summarize([None, 5])
    assert single is not None and (single.low, single.q1, single.median, single.q3, single.high) == (5, 5, 5, 5, 5)
    assert summarize([None]) is None and summarize([]) is None and summarize([-1, 0], positive=True) is None


def test_box_plot_draws_boxes_whiskers_median_and_outliers_where_the_axis_says(tk_root: tk.Tk) -> None:
    chart = boxplot(tk_root)
    across = chart._plot.across
    boxes = [place for shape, place, _text in chart.hits if shape == "box"]
    assert len(boxes) == 2 and boxes[0][2] < boxes[1][0]
    assert boxes[0][1] == pytest.approx(across(24), abs=1) and boxes[0][3] == pytest.approx(across(12), abs=1)
    outliers = [(place, text) for shape, place, text in chart.hits if shape == "point"]
    assert [text for _place, text in outliers] == ["One, outlier: 41", "Two, outlier: 2"]
    assert outliers[0][0][1] == pytest.approx(across(41), abs=0.5)
    medians = [chart.coords(item) for item in chart.find_withtag("median")]
    assert medians[0][1] == pytest.approx(across(18), abs=1)
    assert {"One", "Two"} <= set(texts(chart))


def test_box_plot_tip_and_click(tk_root: tk.Tk) -> None:
    clicked: list[tuple[str, int, float]] = []
    chart = boxplot(tk_root, on_click=lambda *what: clicked.append(what))
    box = next(place for shape, place, _text in chart.hits if shape == "box")
    x, y = middle(box)
    y = round(chart._plot.across(16))
    click(chart, x, y)
    assert {"Upper quartile", "Median", "Lower whisker", "Values", "Outliers", "22", "15", "12"} <= set(texts(chart))
    outlier = next(place for shape, place, _text in chart.hits if shape == "point")
    click(chart, round(outlier[0]), round(outlier[1]))
    assert clicked == [("One", -1, 18), ("One", 8, 41)]


def test_box_plot_keys_go_between_boxes_and_up_to_the_outliers(tk_root: tk.Tk) -> None:
    clicked: list[tuple[str, float]] = []
    chart = boxplot(tk_root, on_click=lambda name, _index, value: clicked.append((name, value)))
    for name in ("Right", "Return", "Up", "Return", "Down", "Return", "Right", "Down", "Return", "Left", "Return"):
        key(chart, name)
    assert clicked == [("One", 18), ("One", 41), ("One", 18), ("Two", 2), ("One", 18)]


def test_box_plot_legend_hides_a_box_and_model_append_and_log(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="boxplot")
    chart.bind_model([{"a": 1, "b": 5}, {"a": "x", "b": 6}, {"a": 3, "b": None}], x=None, y=["a", "b"])
    show(tk_root, chart)
    assert chart.skipped == 1 and [text.split(",")[0] for _s, _p, text in chart.hits] == ["a", "b"]
    chart.toggle("a")
    tk_root.update()
    assert [text.split(",")[0] for _s, _p, text in chart.hits] == ["b"]
    chart.set_data(None, {"a": [-5, 10, 100, 1000], "b": [1]})
    chart.set_axis("y", log=True)
    chart.set_visible("a")
    tk_root.update()
    assert chart.skipped == 1 and chart.summaries["a"].low == 10
    chart.append(None, {"a": 10000, "b": 2})
    tk_root.update()
    assert chart.summaries["a"].count == 4 and chart.summaries["b"].count == 2


def test_box_plot_with_nothing_or_a_great_deal(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="boxplot")
    chart.set_data(None, {"a": [], "b": [None]})
    show(tk_root, chart)
    assert "No data" in texts(chart) and chart.hits == []
    chart.set_data(None, {"a": [], "b": [0] * 100000 + list(range(1, 20000))})
    tk_root.update()
    assert 0 < len(chart.hits) < 700  # outliers on the same pixel are drawn once
    with pytest.raises(ValueError, match="x_scale"):
        Chart(tk_root, kind="boxplot", x_scale="number").set_data(None, {"a": [1]})
    with pytest.raises(ValueError, match="no axis to zoom"):
        chart.zoom_to(0, 1)
