"""Chart: every kind and what it draws, axes, references, large data, live data, SVG and the colours."""

from __future__ import annotations

import math
import random
import tkinter as tk
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from tkraft import chart_plot, look, paint, theme
from tkraft.chart import KINDS, SERIES_DARK, SERIES_LIGHT, Chart, Series
from tkraft.chart_data import Nearest, bin_edges, count_in_bins, thin_runs
from tkraft.chart_paint import Painter, cloud_png, ribbon_png, shape_png
from tkraft.chart_scale import log_ticks, time_ticks, to_seconds

SVG = "{http://www.w3.org/2000/svg}"


def show(root: tk.Tk, chart: Chart, width: int = 420, height: int = 300) -> Chart:
    root.deiconify()
    chart.place(x=0, y=0, width=width, height=height)
    root.update()
    return chart


def texts(chart: Chart) -> list[str]:
    return [chart.itemcget(item, "text") for item in chart.find_all() if chart.type(item) == "text"]


def boxes(chart: Chart, series: str) -> list[tuple[float, ...]]:
    return [place for shape, place, text in chart.hits if shape == "box" and text.startswith(f"{series},")]


def sample(root: tk.Tk, kind: str, **options: Any) -> Chart:
    chart = Chart(root, kind=kind, **options)
    chart.show_sample()
    return show(root, chart)


# -- colours -----------------------------------------------------------------------------------------


def luminance(colour: str) -> float:
    parts = [int(colour[at:at + 2], 16) / 255 for at in (1, 3, 5)]
    red, green, blue = (part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    low, high = sorted((luminance(first), luminance(second)))
    return (high + 0.05) / (low + 0.05)


def seen(colour: str, kind: str) -> tuple[float, float, float]:
    """A colour in the OKLab space as somebody without red (protan) or green (deutan) cones sees it (Machado et al. 2009)."""
    linear = [part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in (int(colour[at:at + 2], 16) / 255 for at in (1, 3, 5))]
    matrix = {"protan": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
              "deutan": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
              "all": ((1, 0, 0), (0, 1, 0), (0, 0, 1))}[kind]
    red, green, blue = (min(1.0, max(0.0, sum(a * b for a, b in zip(row, linear)))) for row in matrix)
    long = (0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue) ** (1 / 3)
    middle = (0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue) ** (1 / 3)
    short = (0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue) ** (1 / 3)
    return (0.2104542553 * long + 0.7936177850 * middle - 0.0040720468 * short, 1.9779984951 * long - 2.4285922050 * middle + 0.4505937099 * short,
            0.0259040371 * long + 0.7827717662 * middle - 0.8086757660 * short)


@pytest.mark.parametrize(("shades", "mode"), [(SERIES_LIGHT, theme.LIGHT), (SERIES_DARK, theme.DARK)])
def test_every_series_colour_has_a_contrast_of_three_to_one_with_what_is_behind_it(shades: tuple[str, ...], mode: dict[str, str]) -> None:
    for behind in ("surface", "window"):
        assert min(contrast(shade, mode[behind]) for shade in shades) >= 3


@pytest.mark.parametrize("shades", [SERIES_LIGHT, SERIES_DARK])
def test_colours_that_follow_each_other_stay_apart_without_red_or_green_cones(shades: tuple[str, ...]) -> None:
    for kind, least in (("protan", 0.08), ("deutan", 0.08), ("all", 0.15)):
        assert min(math.dist(seen(a, kind), seen(b, kind)) for a, b in zip(shades, shades[1:])) >= least, kind


# -- kinds -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_draws_quickly_and_smoothly_and_answers_the_pointer(tk_root: tk.Tk, kind: str) -> None:
    chart = sample(tk_root, kind)
    assert chart.hits
    chart.redraw(quick=True)
    quick = [chart.type(item) for item in chart.find_withtag("layer:marks")]
    chart.redraw()
    smooth = [chart.type(item) for item in chart.find_withtag("layer:marks")]
    assert quick and smooth
    if kind not in ("candlestick", "heatmap", "scatter"):  # straight lines, and dots that are kept as pictures
        assert quick != smooth
    shape, place, text = chart.hits[-1]
    if shape == "wedge":
        angle = math.radians(place[3] + place[4] / 2)
        x, y = place[0] + place[2] * 0.8 * math.cos(angle), place[1] - place[2] * 0.8 * math.sin(angle)
    else:
        x, y = (place[0], place[1]) if shape == "point" else ((place[0] + place[2]) / 2, (place[1] + place[3]) / 2)
    assert chart.tooltip_at(x, y) == text
    chart.event_generate("<Motion>", x=round(x), y=round(y))
    assert chart.find_withtag("tip")
    chart.event_generate("<Leave>")
    assert not chart.find_withtag("tip")


@pytest.mark.parametrize("kind", KINDS)
def test_quick_drawing_computes_no_picture_of_the_marks(tk_root: tk.Tk, kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    chart = sample(tk_root, kind)
    made: list[str] = []
    monkeypatch.setattr(Painter, "_photo", lambda self, data: made.append("picture") or tk.PhotoImage(master=self.canvas, data=data))
    chart.place(width=390, height=280)
    chart._resized()
    chart.update_idletasks()
    chart.redraw(quick=True)
    assert made == []


@pytest.mark.parametrize("kind", ["scatter", "heatmap", "line", "area"])
def test_quick_drawing_of_large_data_computes_no_picture_either(tk_root: tk.Tk, kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    chart = Chart(tk_root, kind=kind)
    chart.set_data(range(4000), {"s": [number % 97 for number in range(4000)]})
    show(tk_root, chart)
    made: list[str] = []
    monkeypatch.setattr(Painter, "_photo", lambda self, data: made.append("picture") or tk.PhotoImage(master=self.canvas, data=data))
    chart.set_data(range(4000), {"s": [number % 89 for number in range(4000)]})
    chart.redraw(quick=True)
    assert made == [] and chart.find_withtag("layer:marks")
    chart.redraw()
    assert made or kind == "line"


def test_stacked_bars_pile_up_from_zero_with_negative_values_below_it(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="stacked")
    chart.set_data(["a", "b"], {"One": [4, -2], "Two": [2, -1], "Three": [-3, 5]})
    show(tk_root, chart)
    one, two, three = (boxes(chart, name) for name in ("One", "Two", "Three"))
    assert one[0][0] == two[0][0] == three[0][0]
    assert two[0][3] <= one[0][1] <= two[0][3] + 4, "the second part stands on the first"
    assert three[0][1] == one[0][3], "the negative part hangs from zero"
    assert two[1][1] >= one[1][3] and three[1][3] == one[1][1]
    assert (two[0][3] - two[0][1] + 2) / (one[0][3] - one[0][1]) == pytest.approx(0.5, abs=0.05)


def test_shares_fill_the_height_whatever_the_sum_and_tell_the_percentage(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="stacked100")
    chart.set_data(["a", "b", "c"], {"One": [1, 300, 0], "Two": [3, 100, 0]})
    show(tk_root, chart)
    tops = [min(boxes(chart, name)[index][1] for name in ("One", "Two")) for index in (0, 1)]
    assert tops[0] == tops[1] and "100%" in texts(chart)
    x, y = [((box[0] + box[2]) / 2, (box[1] + box[3]) / 2) for box in boxes(chart, "One")][0]
    chart.event_generate("<Motion>", x=round(x), y=round(y))
    assert "1 (25%)" in texts(chart) and "3 (75%)" in texts(chart)


def test_the_pointer_marks_the_whole_room_of_a_label_behind_its_bars(tk_root: tk.Tk) -> None:
    chart = sample(tk_root, "bar")
    left, top, right, base = chart._plot.area
    chart.event_generate("<Motion>", x=round(left + (right - left) * 0.5), y=round(top + 5))
    band = chart.coords(chart.find_withtag("layer:mark")[0])
    assert band == pytest.approx([left + (right - left) * 0.4, top, left + (right - left) * 0.6, base], abs=1)
    assert chart.find_all()[0] == chart.find_withtag("layer:mark")[0], "it is behind everything"


def test_horizontal_bars_grow_to_the_right_and_long_names_are_cut(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="hbar")
    chart.set_data(["Department of Transportation and Public Works of the City", "b"], {"One": [2, 4]})
    show(tk_root, chart)
    first, second = boxes(chart, "One")
    assert first[0] == second[0] and first[3] < second[1]
    assert (second[2] - second[0]) / (first[2] - first[0]) == pytest.approx(2, abs=0.05)
    name = next(item for item in chart.find_all() if chart.type(item) == "text" and chart.itemcget(item, "text").startswith("Depart"))
    assert chart.itemcget(name, "text").endswith("\u2026")
    assert chart.bbox(name)[0] >= 0 and chart.bbox(name)[2] <= first[0]
    assert chart.values_at(first[0] + 2, first[1] + 2)[0].startswith("Department")
    piled = Chart(tk_root, kind="hbar", stacked=True)
    piled.set_data(["a"], {"One": [2], "Two": [3], "Less": [-1]})
    show(tk_root, piled)
    one, two, less = (boxes(piled, name)[0] for name in ("One", "Two", "Less"))
    assert one[1] == two[1] == less[1] and less[2] == one[0] and one[2] <= two[0]


def test_areas_stand_on_each_other_and_a_click_between_the_lines_finds_the_series(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="area")
    chart.set_data(["a", "b", "c"], {"One": [4, 4, 4], "Two": [4, 4, 4]})
    show(tk_root, chart)
    points = {text.split(",")[0]: place for _shape, place, text in chart.hits if ", b:" in text}
    base = chart._plot.across(0)
    assert (base - points["Two"][1]) == pytest.approx(2 * (base - points["One"][1]), abs=1)
    middle = (points["One"][1] + points["Two"][1]) / 2
    assert chart.tooltip_at(points["One"][0], middle) == "Two, b: 4"


def test_a_scatter_chart_has_numbers_on_both_axes_and_sizes_make_bubbles(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="scatter")
    chart.set_data(None, {"One": Series([1, 2, 3], x=[10, 30, 20], sizes=[1, 4, 16]), "Two": Series([5], x=[15])})
    show(tk_root, chart)
    places = {text: place for _shape, place, text in chart.hits}
    assert places["One, 10: 1"][0] < places["Two, 15: 5"][0] < places["One, 20: 3"][0] < places["One, 30: 2"][0]
    widths = sorted(chart.bbox(item)[2] - chart.bbox(item)[0] for item in chart.find_withtag("bubble"))
    assert widths[2] == pytest.approx(2 * widths[1], abs=1) and widths[1] == pytest.approx(2 * widths[0], abs=1), "the area, not the width, shows the size"
    x, y = places["One, 20: 3"]
    assert chart.values_at(x, y) == ("20", [("One", 3.0, SERIES_LIGHT[0])])
    assert chart.values_at(x, y + 60) is None


def test_a_combo_has_bars_and_lines_and_a_second_axis_of_its_own(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="combo", y2_label="Percent")
    chart.set_data(["a", "b"], {"Orders": [500, 1000], "Rate": Series([1, 2], kind="line", axis="right", colour="danger")})
    show(tk_root, chart)
    shapes = {text: shape for shape, _place, text in chart.hits}
    assert shapes == {"Orders, a: 500": "box", "Orders, b: 1,000": "box", "Rate, a: 1": "point", "Rate, b: 2": "point"}
    assert {"1,000", "2", "Percent", "Rate (right)"} <= set(texts(chart))
    bar, point = boxes(chart, "Orders")[1], next(place for _s, place, text in chart.hits if text == "Rate, b: 2")
    assert abs(bar[1] - point[1]) <= 1, "both are at the top of their own axis"
    assert chart.values_at(*point)[1][1] == ("Rate", 2.0, look.colours(chart)["danger"])


def test_without_kinds_the_last_series_of_a_combo_is_the_line(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="combo")
    chart.set_data(["a"], {"x": [1], "y": [2], "z": [3]})
    assert [track.mark for track in chart._all] == ["bar", "bar", "line"]


def test_candles_show_the_range_and_are_hollow_when_the_price_rose(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="candlestick")
    chart.set_data(["mon", "tue", "wed", "thu"], {"ACME": [(10, 14, 8, 12), (12, 13, 9, 10), (5, 4, 6, 5), None]})
    show(tk_root, chart)
    assert chart.skipped == 1, "a high below the low is not a price"
    ink = look.colours(chart)
    bodies = [(chart.itemcget(item, "fill"), chart.itemcget(item, "outline")) for item in chart.find_withtag("candle")]
    assert bodies == [(chart.cget("background"), ink["success"]), (ink["danger"], "")]
    wick = chart.coords(chart.find_withtag("wick")[0])
    assert wick[1] == round(chart._plot.across(14)) and wick[3] == round(chart._plot.across(8))
    assert "0" not in texts(chart), "prices do not start at zero"
    x, y = chart._plot.place(chart_plot.Spot(0))
    chart.event_generate("<Motion>", x=round(x), y=round(y))
    assert texts(chart)[-9:] == ["mon", "Open", "10", "High", "14", "Low", "8", "Close", "12"]


def test_a_histogram_counts_raw_values_in_bins(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="histogram", bins=[0, 10, 20, 40])
    chart.set_data(None, {"ms": [1, 2, 10, 19, 20, 40, 99, None, "x"]})
    show(tk_root, chart)
    assert [text for *_x, text in chart.hits] == ["ms, 0 to 10: 2", "ms, 10 to 20: 2", "ms, 20 to 40: 2"] and chart.skipped == 1
    narrow, _middle, wide = boxes(chart, "ms")
    assert (wide[2] - wide[0]) == pytest.approx(2 * (narrow[2] - narrow[0]), abs=4)
    assert chart.values_at(wide[2] - 3, wide[1] + 3)[0] == "20 to 40"


def test_bins_are_round_without_a_wish_and_equal_with_a_number() -> None:
    values = [random.Random(1).gauss(100, 15) for _ in range(400)]
    edges = bin_edges(values, None)
    assert all(edge == round(edge, 1) for edge in edges) and 6 <= len(edges) <= 40
    assert sum(count_in_bins(values, edges)) == 400
    assert bin_edges([3, 3, 3], 2) == [2.5, 3.0, 3.5] and bin_edges([0, 10], 4) == [0, 2.5, 5, 7.5, 10]


def test_a_radar_has_a_spoke_for_each_label_and_needs_three(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="radar")
    chart.set_data(["up", "right", "down", "left"], {"One": [10, 5, 10, None]})
    show(tk_root, chart)
    places = {text: place for _shape, place, text in chart.hits}
    x, y = chart._plot.centre
    assert places["One, up: 10"] == pytest.approx((x, y - chart._plot.radius)) and places["One, right: 5"] == pytest.approx((x + chart._plot.radius / 2, y))
    assert chart.values_at(x + 5, y - 40)[0] == "up" and chart.values_at(x - 40, y) is None
    chart.set_data(["a", "b"], {"One": [1, 2]})
    tk_root.update()
    assert "A radar chart needs three labels or more" in texts(chart) and chart.hits == []


def test_a_heat_map_colours_cells_by_value_and_has_a_scale(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="heatmap")
    chart.set_data(["a", "b", "c"], {"Mon": [0, 50, 100], "Tue": [100, None, 0]})
    show(tk_root, chart)
    fills = [chart.itemcget(item, "fill") for item in chart.find_withtag("cell")]
    assert len(fills) == 5 and fills[0] == fills[4] and fills[2] == fills[3] and len(set(fills)) == 3
    assert luminance(fills[0]) > luminance(fills[1]) > luminance(fills[2])
    assert {"Mon", "Tue", "100", "0"} <= set(texts(chart)) and chart.find_withtag("scale")
    box = boxes(chart, "Tue")[0]
    assert chart.tooltip_at(box[0] + 3, box[1] + 3) == "Tue, a: 100"


def test_a_heat_map_of_values_on_both_sides_of_zero_is_neutral_at_zero(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="heatmap")
    chart.set_data(["a", "b", "c"], {"r": [-1, 0, 4]})
    show(tk_root, chart)
    red, green, blue = chart._plot.heat(0)
    assert max(red, green, blue) - min(red, green, blue) < 12
    assert chart._plot.heat(4)[0] > chart._plot.heat(4)[2] and chart._plot.heat(-4)[2] > chart._plot.heat(-4)[0]


def test_a_large_heat_map_is_one_picture(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="heatmap")
    chart.set_data(range(900), {f"r{row}": [row * column for column in range(900)] for row in range(100)})
    show(tk_root, chart)
    assert len(chart.find_withtag("cells")) == 1 and len(chart.find_all()) < 60


def test_the_kind_can_be_changed_and_a_bad_change_leaves_the_chart_alone(tk_root: tk.Tk) -> None:
    chart = sample(tk_root, "line")
    chart.kind = "bar"
    tk_root.update()
    assert {shape for shape, *_x in chart.hits} == {"box"}
    with pytest.raises(ValueError, match="unknown chart kind 'cube'"):
        chart.kind = "cube"
    chart.set_data(["a"], {"x": Series([1], kind="line")})
    with pytest.raises(ValueError, match="kind 'line' cannot be used in a chart of the kind 'radar'"):
        chart.kind = "radar"
    assert chart.kind == "bar"


@pytest.mark.parametrize(("make", "message"), [
    (lambda root: Chart(root, stacked="maybe"), "stacked must be .*'maybe'"),
    (lambda root: Chart(root, kind="pie", stacked=True), "stacked is for bars and areas, not for the kind 'pie'"),
    (lambda root: Chart(root, x_scale="log"), "x_scale must be one of .*'log'"),
    (lambda root: Chart(root, kind="histogram", bins=0), "bins must be .*0"),
    (lambda root: Chart(root, kind="histogram", bins=[3, 1]), r"bins must be .*\[3, 1\]"),
    (lambda root: Chart(root, kind="pie", overview=True), "overview .*'pie'"),
    (lambda root: Series([1], kind="cube"), "kind of a series .*'cube'"),
    (lambda root: Series([1], axis="top"), "axis of a series .*'top'"),
    (lambda root: Series([1, 2], x=[1]), "x of a series has 1 entries for 2 values"),
    (lambda root: Chart(root).set_data(["a"], {"s": Series([1], colour="nocolour")}), "colour must be .*'nocolour'"),
    (lambda root: Chart(root, kind="hbar").set_data(["a"], {"s": Series([1], axis="right")}), "axis 'right' cannot"),
    (lambda root: Chart(root, kind="stacked").set_data(["a"], {"s": Series([1], axis="right")}), "parts that are stacked"),
    (lambda root: Chart(root, kind="bar").set_data(None, {"s": [1]}), "labels are needed for the kind 'bar'"),
    (lambda root: Chart(root).bind_model([{"a": 1}], x=None, y="a"), "x must name a column"),
    (lambda root: Chart(root, kind="candlestick").bind_model([{"a": 1}], x="a", y=["a"]), "open, high, low and close"),
])
def test_bad_arguments_name_the_argument_and_the_value(tk_root: tk.Tk, make: Callable[[tk.Tk], Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        make(tk_root)


def test_wrong_data_leaves_the_chart_as_it_was(tk_root: tk.Tk) -> None:
    chart = sample(tk_root, "bar")
    before = dict(chart.series)
    with pytest.raises(ValueError):
        chart.set_data(["a", "b"], {"fine": [1, 2], "short": [1]})
    assert chart.series == before and chart.labels == ["A", "B", "C", "D", "E"]


def test_a_model_feeds_candles_and_series_with_options(tk_root: tk.Tk) -> None:
    rows = [{"d": "mon", "o": 1, "h": 4, "l": 0, "c": 2}, {"d": "tue", "o": 2, "h": 3, "l": 1, "c": 1}]
    chart = Chart(tk_root, kind="candlestick", y_label="ACME")
    chart.bind_model(rows, x="d", y=["o", "h", "l", "c"])
    assert chart.series == {"ACME": [(1, 4, 0, 2), (2, 3, 1, 1)]} and chart.labels == ["mon", "tue"]
    combo = Chart(tk_root, kind="combo")
    combo.bind_model(rows, x="d", y=["o", "h"], options={"h": {"kind": "line", "axis": "right"}})
    assert [(track.mark, track.axis) for track in combo._all] == [("bar", "left"), ("line", "right")]
    with pytest.raises(ValueError, match="options name 'zz'"):
        combo.bind_model(rows, x="d", y=["o"], options={"zz": {}})


# -- axes --------------------------------------------------------------------------------------------


def test_lines_over_numbers_and_dates_are_placed_by_value_not_by_order(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, x_scale="number")
    chart.set_data([0, 90, 10], {"s": [1, 3, 2]})
    show(tk_root, chart)
    x = [place[0] for _shape, place, _text in chart.hits]
    assert (x[1] - x[0]) / (x[2] - x[0]) == pytest.approx(1 / 9, abs=0.01)
    days = Chart(tk_root, x_scale="time")
    days.set_data([date(2026, 1, 1), "2026-01-11", datetime(2026, 1, 3), "never"], {"s": [1, 2, 3, 4]})
    show(tk_root, days)
    assert days.skipped == 1 and [text for *_x, text in days.hits] == ["s, 1 Jan 2026: 1", "s, 3 Jan 2026: 3", "s, 11 Jan 2026: 2"]


def ticks(first: datetime, last: datetime, count: int = 6) -> list[str]:
    zone = first.tzinfo
    return [text for _at, text in time_ticks(to_seconds(first)[0], to_seconds(last)[0], count, zone)]


def test_time_ticks_fall_on_full_minutes_midnights_and_first_days() -> None:
    day = datetime(2026, 3, 1)
    assert ticks(day.replace(hour=9, minute=3), day.replace(hour=9, minute=31)) == ["09:05", "09:10", "09:15", "09:20", "09:25", "09:30"]
    assert ticks(day.replace(hour=15), day + timedelta(days=1, hours=9)) == ["15:00", "18:00", "21:00", "2 Mar", "03:00", "06:00", "09:00"]
    assert ticks(day, day + timedelta(days=5)) == ["1 Mar", "2 Mar", "3 Mar", "4 Mar", "5 Mar", "6 Mar"]
    assert ticks(datetime(2025, 11, 5), datetime(2026, 4, 5)) == ["Dec", "2026", "Feb", "Mar", "Apr"]
    assert ticks(datetime(1990, 5, 1), datetime(2026, 1, 1)) == ["2000", "2010", "2020"]
    assert ticks(day, day + timedelta(seconds=0.5)) == ["1 Mar", "00:00:00.100", "00:00:00.200", "00:00:00.300", "00:00:00.400", "00:00:00.500"]


def test_times_with_a_zone_have_their_midnights_in_that_zone() -> None:
    zone = timezone(timedelta(hours=5, minutes=30))
    assert ticks(datetime(2026, 3, 1, 20, tzinfo=zone), datetime(2026, 3, 2, 4, tzinfo=zone), 4) == ["20:00", "22:00", "2 Mar", "02:00", "04:00"]


def test_a_logarithmic_axis_places_powers_evenly_and_counts_what_it_cannot_show(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root)
    chart.set_axis("y", log=True)
    chart.set_data(["a", "b", "c", "d", "e"], {"s": [1, 10, 100, 0, -5]})
    show(tk_root, chart)
    y = [place[1] for _shape, place, _text in chart.hits]
    assert len(y) == 3 and y[0] - y[1] == pytest.approx(y[1] - y[2]) and chart.skipped == 2
    chart.set_axis("y", log=False)
    assert chart.skipped == 0
    assert log_ticks(1, 1000) == [1, 10, 100, 1000] and log_ticks(1, 1e12) == [1, 1e3, 1e6, 1e9, 1e12]
    with pytest.raises(ValueError, match="log cannot be used with the kind 'stacked'"):
        Chart(tk_root, kind="stacked").set_axis("y", log=True)


def test_fixed_ends_hold_and_marks_outside_are_cut_off(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root)
    chart.set_axis("y", minimum=0, maximum=50, format=lambda value: f"${value:.0f}")
    chart.set_data(["a", "b", "c"], {"s": [10, 500, 20]})
    show(tk_root, chart)
    _left, top, _right, base = chart._plot.area
    assert {"$0", "$50"} <= set(texts(chart)) and "$60" not in texts(chart)
    for item in chart.find_withtag("line"):
        assert chart.bbox(item)[1] >= top - 5 and chart.bbox(item)[3] <= base + 5
    assert [text for *_x, text in chart.hits] == ["s, a: $10", "s, c: $20"]
    for options, message in (({"minimum": 60}, "minimum must be below maximum, not 60.0 and 50.0"), ({"maximum": "x"}, "maximum must be a finite number, not 'x'"),
                             ({"format": 3}, "format must be a function of one value, not 3"), ({"log": True}, "must be above zero")):
        with pytest.raises(ValueError, match=message):
            chart.set_axis("y", **options)
    with pytest.raises(ValueError, match="axis must be x, y or y2, not 'z'"):
        chart.set_axis("z")
    with pytest.raises(ValueError, match="minimum of the x axis"):
        chart.set_axis("x", minimum=1)
    assert (chart.axes["y"].minimum, chart.axes["y"].maximum) == (0, 50)


def test_references_make_room_for_themselves_and_their_labels_do_not_overlap(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root)
    chart.set_data(["a", "b", "c"], {"s": [1, 2, 3]})
    goal = chart.add_reference(9, "Goal")
    chart.add_reference(9.05, "Almost the goal", colour="danger")
    chart.add_reference("b", "Repair", axis="x")
    band = chart.add_band(4, 6, "Normal")
    show(tk_root, chart)
    assert "10" in texts(chart) and len(chart.find_withtag("reference")) == 3 and len(chart.find_withtag("band")) == 1
    places = [chart.bbox(item) for item in chart.find_withtag("note")]
    assert len(places) == 4
    for number, first in enumerate(places):
        for second in places[number + 1:]:
            assert first[2] <= second[0] or second[2] <= first[0] or first[3] <= second[1] or second[3] <= first[1]
    chart.remove_reference(goal)
    tk_root.update()
    assert len(chart.find_withtag("reference")) == 2 and "Goal" not in texts(chart)
    with pytest.raises(ValueError, match="mark is not on this chart"):
        chart.remove_reference(goal)
    with pytest.raises(ValueError, match="value must be a finite number, not 'x'"):
        chart.add_reference("x")
    chart.clear_references()
    tk_root.update()
    assert not chart.find_withtag("band") and band not in chart._references


@pytest.mark.parametrize("width", [150, 260, 420, 800])
@pytest.mark.parametrize("scale", ["category", "number", "time"])
def test_labels_along_the_bottom_never_touch(tk_root: tk.Tk, width: int, scale: str) -> None:
    chart = Chart(tk_root, x_scale=scale)
    labels: list[Any] = [f"Item {'x' * (n % 7)}{n}" for n in range(40)] if scale == "category" else [n * 12345 for n in range(40)] if scale == "number" else [date(2026, 1, 1) + timedelta(days=n * 9) for n in range(40)]
    chart.set_data(labels, {"s": list(range(40))})
    show(tk_root, chart, width, 240)
    base = chart._plot.area[3]
    row = sorted(chart.bbox(item) for item in chart.find_withtag("layer:axis") if chart.coords(item)[1] > base)
    assert row and all(a[2] < b[0] for a, b in zip(row, row[1:]))
    assert row[0][0] >= 0 and row[-1][2] <= width


# -- large and live data -----------------------------------------------------------------------------


def test_a_long_line_keeps_its_peaks_and_its_gaps_when_it_is_thinned() -> None:
    values: list[Any] = [0.0] * 100_000
    values[54_321] = 9.0
    values[54_330] = -9.0
    values[70_000:71_000] = [None] * 1000
    runs = thin_runs(range(100_000), values, 0, 100_000, False, -0.5, 250.0, 400)
    points = [point for run in runs for point in run]
    assert len(runs) == 2 and len(points) <= 1600
    assert (54_321, 54_321, 9.0) in points and (54_330, 54_330, -9.0) in points
    assert points[0][0] == 0 and points[-1][0] == 99_999
    solid = [0.0] * 1000
    solid[501], solid[502] = 5.0, -5.0
    kept = thin_runs(range(1000), solid, 0, 1000, True, -0.5, 100.0, 10)[0]
    assert (501, 501, 5.0) in kept and (502, 502, -5.0) in kept


@pytest.mark.parametrize("kind", ["line", "area", "bar", "stacked", "candlestick", "scatter", "combo"])
def test_a_hundred_thousand_values_become_as_many_items_as_there_are_pixels(tk_root: tk.Tk, kind: str) -> None:
    draw = random.Random(3)
    values: list[Any] = [draw.gauss(5, 1) for _ in range(100_000)]
    if kind == "candlestick":
        values = [(value, value + 1, value - 1, value) for value in values]
    chart = Chart(tk_root, kind=kind)
    chart.set_data(range(100_000), {"s": values})
    show(tk_root, chart)
    assert len(chart.find_all()) < 1000
    lines = [item for item in chart.find_withtag("line") if chart.type(item) == "line"]
    assert all(len(chart.coords(item)) < 4 * 2 * 420 for item in lines)


def test_hovering_a_large_scatter_chart_looks_at_a_few_points_only(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    draw = random.Random(5)
    chart = Chart(tk_root, kind="scatter")
    xs, ys = [draw.random() for _ in range(50_000)], [draw.random() for _ in range(50_000)]
    chart.set_data(xs, {"s": ys})
    show(tk_root, chart)
    looked: list[int] = []
    real = Nearest.near
    monkeypatch.setattr(Nearest, "near", lambda self, *where: iter([looked.append(1) or point for point in real(self, *where)]))
    x, y = chart._plot.along(xs[7]), chart._plot.across(ys[7])
    label, found = chart.values_at(x, y)
    assert len(looked) < 5000 and math.dist((x, y), chart._plot.place(chart._plot.find(x, y))) < 2
    assert found[0][0] == "s" and label


def test_the_nearest_point_is_found_across_the_border_of_a_cell() -> None:
    points = Nearest([(15.9, 15.9, "a"), (40.0, 16.0, "b")])
    assert points.find(16.2, 16.2, 5) == "a" and points.find(30, 16, 5) is None and points.find(33, 16, 9) == "b"


def test_appending_keeps_the_newest_and_leaves_alone_what_did_not_change(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    chart = Chart(tk_root, title="Load")
    chart.set_data(["1", "2", "3"], {"a": [5, 6, 7], "b": [1, 2, 3]})
    show(tk_root, chart)
    kept = {name: chart.find_withtag(f"layer:{name}") for name in ("grid", "legend", "frame")}
    draws: list[bool] = []
    real = chart._painter.show
    monkeypatch.setattr(chart._painter, "show", lambda layers, quick: draws.append(quick) or real(layers, quick))
    for number in range(4, 9):
        chart.append(str(number), {"a": 7, "b": None}, keep=4)
    chart.update_idletasks()
    assert len(draws) == 1, "five values, one drawing"
    assert chart.labels == ["5", "6", "7", "8"] and chart.series == {"a": [7, 7, 7, 7], "b": [None] * 4}
    assert kept == {name: chart.find_withtag(f"layer:{name}") for name in kept}
    assert "8" in texts(chart)


def test_a_stream_of_data_is_drawn_quickly_and_smoothly_when_it_stops(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [100.0]
    monkeypatch.setattr("tkraft.chart.time.monotonic", lambda: clock[0])
    chart = sample(tk_root, "line")
    drawn: list[bool] = []
    real = chart.redraw
    monkeypatch.setattr(chart, "redraw", lambda quick=False: drawn.append(quick) or real(quick))
    for label in "FGH":
        clock[0] += 0.05
        chart.append(label, [1, 2])
        chart.update_idletasks()
    assert drawn == [False, True, True]
    tk_root.after(400, tk_root.quit)
    tk_root.mainloop()
    assert drawn == [False, True, True, False]


def test_append_takes_lists_single_values_and_a_first_value_and_refuses_the_rest(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root)
    chart.append("a", {"s": 1})
    chart.append("b", 2)
    assert chart.series == {"s": [1, 2]} and chart.labels == ["a", "b"]
    with pytest.raises(ValueError, match="values name the series 'zz'"):
        chart.append("c", {"zz": 1})
    with pytest.raises(ValueError, match="keep must be .*0"):
        chart.append("c", 1, keep=0)
    chart.set_data(["a"], {"x": [1], "y": [2]})
    chart.append("b", [3, 4])
    assert chart.series == {"x": [1, 3], "y": [2, 4]}
    with pytest.raises(ValueError, match="one value for each of the 2 series"):
        chart.append("c", [1])
    assert chart.labels == ["a", "b"]


def test_append_follows_time_candles_bins_and_own_positions(tk_root: tk.Tk) -> None:
    clock = Chart(tk_root, x_scale="time")
    start = datetime(2026, 1, 1)
    clock.set_data([start, start + timedelta(minutes=1)], {"s": [1, 2]})
    clock.append(start + timedelta(minutes=2), 3, keep=2)
    assert clock.view_range == (start + timedelta(minutes=1), start + timedelta(minutes=2))
    with pytest.raises(ValueError, match="label must not lie before the last one"):
        clock.append(start, 3)
    with pytest.raises(ValueError, match="label must be a date or time, not 'soon'"):
        clock.append("soon", 3)
    candles = Chart(tk_root, kind="candlestick")
    candles.set_data(["a"], {"p": [(1, 2, 0, 1)]})
    candles.append("b", (1, 3, 1, 2))
    show(tk_root, candles)
    assert candles.series["p"][-1] == (1, 3, 1, 2) and len(candles.hits) == 2
    raw = Chart(tk_root, kind="histogram", bins=[0, 1, 2])
    raw.set_data(None, {"v": [0.5]})
    raw.append(None, 1.5)
    show(tk_root, raw)
    assert [text for *_x, text in raw.hits] == ["v, 0 to 1: 1", "v, 1 to 2: 1"]
    cloud = Chart(tk_root, kind="scatter")
    cloud.set_data(None, {"a": Series([1], x=[5]), "b": Series([2], x=[6])})
    cloud.append(3, {"b": 9})
    show(tk_root, cloud)
    assert sorted(text for *_x, text in cloud.hits) == ["a, 5: 1", "b, 3: 9", "b, 6: 2"]


# -- SVG ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_is_written_as_svg_without_a_window(tk_root: tk.Tk, kind: str, tmp_path: Path) -> None:
    chart = Chart(tk_root, kind=kind, title='Up & <down> "now"\x00')
    chart.show_sample()
    path = tmp_path / "chart.svg"
    text = chart.to_svg(path, 640, 400)
    assert path.read_text(encoding="utf-8") == text and not chart.winfo_ismapped()
    root = ET.fromstring(text)
    assert root.get("width") == "640" and root.find(f"{SVG}title").text == 'Up & <down> "now"\ufffd'
    shape, least = {"line": ("polyline", 2), "area": ("polygon", 2), "scatter": ("circle", 10), "radar": ("polygon", 4), "combo": ("polyline", 1),
                    "candlestick": ("rect", 5), "heatmap": ("rect", 10), "histogram": ("path", 3), "funnel": ("rect", 4), "waterfall": ("path", 3), "boxplot": ("circle", 2)}.get(kind, ("path", 5))
    assert len(root.findall(f".//{SVG}{shape}")) >= least
    chart.set_data(None if kind == "histogram" else [], {})
    assert "No data" in chart.to_svg()


def test_svg_escapes_names_and_holds_all_the_axis_texts(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="bar")
    chart.set_data(["<script>", "b & c"], {"x": [1, 2], "'y'": [2, 1]})
    show(tk_root, chart)
    before = chart.find_all()
    written = {item.text for item in ET.fromstring(chart.to_svg()).iter(f"{SVG}text")}
    assert {"<script>", "b & c", "x", "'y'"} <= written and written == set(texts(chart))
    assert chart.find_all() == before, "writing a file leaves the screen alone"
    with pytest.raises(ValueError, match="width must be a whole number from 40 to 32000, not 3"):
        chart.to_svg(width=3)


def test_a_wedge_of_the_whole_circle_is_written_as_a_circle(tk_root: tk.Tk) -> None:
    for kind in ("pie", "donut"):
        chart = Chart(tk_root, kind=kind, legend=False)
        chart.set_data(["a"], {"s": [5]})
        assert ET.fromstring(chart.to_svg(width=300, height=300)).find(f"{SVG}circle") is not None


# -- pictures ----------------------------------------------------------------------------------------


def opacity(root: tk.Tk, data: bytes) -> Callable[[int, int], bool]:
    image = tk.PhotoImage(master=root, data=data, format="png")
    return lambda x, y: not image.transparency_get(x, y)


def test_ribbons_shapes_and_clouds_cover_the_right_pixels(tk_root: tk.Tk) -> None:
    blue = (0, 0, 255)
    ribbon = opacity(tk_root, ribbon_png(40, 40, [[(5, 10, 20), (35, 20, 30)]], blue, 1.0))
    assert (ribbon(20, 20), ribbon(20, 10), ribbon(20, 28), ribbon(2, 15), ribbon(38, 25)) == (True, False, False, False, False)
    shape = opacity(tk_root, shape_png(40, 40, [(0, 0), (40, 0), (0, 40)], blue, 1.0))
    assert shape(5, 5) and not shape(35, 35)
    cloud = opacity(tk_root, cloud_png(20, 20, [(0, 0), (10, 10), (19, 19)], blue))
    assert cloud(1, 1) and cloud(9, 11) and cloud(18, 18) and not cloud(5, 5) and not cloud(19, 0) and not cloud(0, 19)


# -- theme and life ----------------------------------------------------------------------------------


def test_a_theme_change_repaints_every_kind_with_the_tooltip_open(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    charts = [Chart(tk_root, kind=kind) for kind in KINDS]
    for chart in charts:
        chart.show_sample()
        show(tk_root, chart)
        chart._step(1)
    attached.set_mode("dark")
    tk_root.update()
    assert {chart.cget("background") for chart in charts} == {attached.colour("window")}


def test_the_program_can_end_while_a_chart_waits_to_draw(tk_root: tk.Tk) -> None:
    errors: list[object] = []
    tk_root.report_callback_exception = lambda *error: errors.append(error)
    chart = sample(tk_root, "line", zoom=True)
    chart.append("F", [1, 2])
    chart.append("G", [1, 2])
    chart.destroy()
    tk_root.update()
    other = sample(tk_root, "bar")
    other.zoom_to(0, 1)
    tk_root.destroy()
    assert errors == []


def test_paint_is_not_asked_again_for_a_drawing_that_is_the_same(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    chart = sample(tk_root, "line")
    before = chart.find_all()
    monkeypatch.setattr(paint, "strokes_png", lambda *_arguments: pytest.fail("drawn again"))
    chart.redraw()
    assert chart.find_all() == before
