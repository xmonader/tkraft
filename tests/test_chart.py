"""Chart: ticks, drawing of each kind, model binding and redraw, hover text, bad data and the dark theme."""

from __future__ import annotations

import tkinter as tk

import pytest

from tkraft import look
from tkraft.chart import SERIES_DARK, SERIES_LIGHT, Chart, nice_ticks, shown
from tkraft.model import TableModel


def _show(root: tk.Tk, chart: Chart, width: int = 400, height: int = 300) -> None:
    root.deiconify()
    chart.place(x=0, y=0, width=width, height=height)
    root.update()


def _count(chart: Chart, kind: str) -> int:
    return sum(1 for item in chart.find_all() if chart.type(item) == kind)


def test_nice_ticks_are_round_cover_the_data_and_cope_with_flat_data() -> None:
    assert nice_ticks(0, 97) == [0, 20, 40, 60, 80, 100]
    assert nice_ticks(-3, 12)[0] <= -3 and nice_ticks(-3, 12)[-1] >= 12
    flat = nice_ticks(5, 5)
    assert flat[0] <= 5 <= flat[-1] and len(flat) >= 2
    assert nice_ticks(9, 1) == nice_ticks(1, 9)
    with pytest.raises(ValueError, match="finite"):
        nice_ticks(0, float("inf"))


def test_numbers_are_shown_without_trailing_zeros() -> None:
    assert (shown(3.0), shown(2.5), shown(1234.5), shown(0.125)) == ("3", "2.5", "1,234.5", "0.12")


def test_a_line_chart_draws_one_line_per_series_with_a_point_per_value(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="line", title="Sales", x_label="Month", y_label="Units")
    chart.set_data(["Jan", "Feb", "Mar", "Apr"], {"North": [4, 6, 5, 8], "South": [3, 2, 7, 1]})
    _show(tk_root, chart)
    assert _count(chart, "line") >= 2 and _count(chart, "oval") == 8
    texts = [chart.itemcget(item, "text") for item in chart.find_all() if chart.type(item) == "text"]
    for wanted in ("Sales", "Month", "Units", "Jan", "Apr", "North", "South", "0", "8"):
        assert wanted in texts, wanted


def test_a_bar_chart_has_one_bar_per_value_and_bars_grow_with_the_value(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="bar")
    chart.set_data(["a", "b", "c"], {"x": [2, 4, 8]})
    _show(tk_root, chart)
    boxes = [geometry for shape, geometry, _ in chart.hits if shape == "box"]
    heights = [bottom - top for _, top, _, bottom in boxes]
    assert len(boxes) == 3 and heights[0] < heights[1] < heights[2]
    assert abs(heights[2] / heights[0] - 4) < 0.2


def test_a_pie_chart_wedges_add_up_to_the_whole_circle_and_name_their_share(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="pie")
    chart.set_data(["a", "b", "c"], {"s": [1, 1, 2]})
    _show(tk_root, chart)
    wedges = [geometry for shape, geometry, _ in chart.hits if shape == "wedge"]
    assert [round(extent) for *_, extent in wedges] == [-90, -90, -180]
    assert chart.tooltip_at(*self_point(wedges[2], 0.5)) == "c: 2 (50%)"


def self_point(wedge: tuple[float, ...], fraction: float) -> tuple[float, float]:
    import math

    cx, cy, radius, start, extent = wedge
    angle = math.radians(start + extent / 2)
    return cx + radius * fraction * math.cos(angle), cy - radius * fraction * math.sin(angle)


def test_hovering_a_point_or_a_bar_shows_its_value_and_leaving_hides_it(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="line")
    chart.set_data(["a", "b"], {"One": [5, 10]})
    _show(tk_root, chart)
    x, y = [geometry for shape, geometry, _ in chart.hits if shape == "point"][1]
    assert chart.tooltip_at(x, y) == "One, b: 10" and chart.tooltip_at(x, y + 80) is None
    chart.event_generate("<Motion>", x=int(x), y=int(y))
    tk_root.update()
    assert chart.find_withtag("tip")
    chart.event_generate("<Leave>")
    tk_root.update()
    assert not chart.find_withtag("tip")


def test_a_model_feeds_the_chart_and_a_change_redraws_it(tk_root: tk.Tk) -> None:
    model = TableModel(rows=[{"m": "Jan", "v": 1}, {"m": "Feb", "v": 2}])
    chart = Chart(tk_root, kind="bar")
    chart.bind_model(model, x="m", y="v")
    _show(tk_root, chart)
    assert len([1 for shape, *_ in chart.hits if shape == "box"]) == 2
    model.append({"m": "Mar", "v": 9})
    tk_root.update()
    assert len([1 for shape, *_ in chart.hits if shape == "box"]) == 3 and chart.labels == ["Jan", "Feb", "Mar"]
    model.update(0, v=20)
    tk_root.update()
    assert chart.series["v"][0] == 20
    chart.set_data(["x"], {"v": [1]})
    model.append({"m": "Apr", "v": 3})
    assert chart.labels == ["x"], "setting data by hand lets go of the model"


def test_a_list_of_dicts_works_and_a_missing_column_is_named(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root)
    chart.bind_model([{"a": "x", "n": 1}, {"a": "y", "n": 2}], x="a", y=["n"])
    assert chart.labels == ["x", "y"] and chart.series == {"n": [1.0, 2.0]}
    model = TableModel(rows=[{"m": "Jan", "v": 1}])
    with pytest.raises(ValueError, match="no column 'zzz'"):
        Chart(tk_root).bind_model(model, x="m", y="zzz")


def test_bad_values_leave_gaps_and_are_counted_not_raised(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="line")
    chart.set_data(["a", "b", "c", "d", "e", "f"], {"s": [1, None, "", "oops", 3, float("nan")]})
    _show(tk_root, chart)
    assert chart.series["s"] == [1.0, None, None, None, 3.0, None] and chart.skipped == 2
    texts = [chart.itemcget(item, "text") for item in chart.find_all() if chart.type(item) == "text"]
    assert "2 value(s) skipped" in texts
    pie = Chart(tk_root, kind="pie")
    pie.set_data(["a", "b"], {"s": [3, -1]})
    assert pie.skipped == 1


def test_no_data_says_so_and_a_series_of_the_wrong_length_is_refused(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root)
    _show(tk_root, chart)
    texts = [chart.itemcget(item, "text") for item in chart.find_all() if chart.type(item) == "text"]
    assert texts == ["No data"]
    with pytest.raises(ValueError, match="series 's' has 1 values for 2 labels"):
        chart.set_data(["a", "b"], {"s": [1]})
    with pytest.raises(ValueError, match="unknown chart kind 'radar'"):
        Chart(tk_root, kind="radar")


def test_the_chart_is_redrawn_to_the_new_size(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="bar")
    chart.set_data(["a", "b"], {"s": [1, 2]})
    _show(tk_root, chart, 400, 300)
    wide = max(g[2] for s, g, _ in chart.hits if s == "box")
    _show(tk_root, chart, 200, 300)
    tk_root.update()
    assert max(g[2] for s, g, _ in chart.hits if s == "box") < wide


def test_series_colours_differ_and_follow_a_dark_background(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="bar")
    chart.set_data(["a"], {"x": [1], "y": [2]})
    _show(tk_root, chart)
    assert {chart.itemcget(i, "fill") for i in chart.find_all() if chart.type(i) == "rectangle"} >= set(SERIES_LIGHT[:2])
    chart._palette = lambda: ({**look.colours(chart), "window": "#101010", "text": "#eeeeee"}, SERIES_DARK)  # type: ignore[method-assign]
    chart.redraw()
    assert {chart.itemcget(i, "fill") for i in chart.find_all() if chart.type(i) == "rectangle"} >= set(SERIES_DARK[:2])
    assert chart.cget("background") == "#101010"


def test_a_tiny_chart_draws_nothing_and_does_not_fail(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="line")
    chart.set_data(["a"], {"s": [1]})
    _show(tk_root, chart, 30, 30)
    assert not chart.hits
