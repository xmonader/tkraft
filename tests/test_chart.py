"""Chart: ticks, drawing of each kind, model binding and redraw, hover text, bad data and the dark theme."""

from __future__ import annotations

import tkinter as tk

import pytest

from tkraft import look
from tkraft.chart import SERIES_DARK, SERIES_LIGHT, Chart, area_png, nice_ticks, shown, wheel_png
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
    assert len(chart.find_withtag("line")) == 1 and len(chart.find_withtag("dot")) == 8  # both lines are in one picture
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
    assert [round(wedge[4]) for wedge in wedges] == [-90, -90, -180]
    assert chart.tooltip_at(*self_point(wedges[2], 0.5)) == "c: 2 (50%)"


def self_point(wedge: tuple[float, ...], fraction: float) -> tuple[float, float]:
    import math

    cx, cy, radius, start, extent, _hole = wedge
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
    with pytest.raises(ValueError, match="unknown chart kind 'spiral'"):
        Chart(tk_root, kind="spiral")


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
    tk_root.configure(background="#101010")
    chart._palette = lambda: ({**look.colours(chart), "window": "#101010", "text": "#eeeeee"}, SERIES_DARK)  # type: ignore[method-assign]
    chart.redraw()
    assert {chart.itemcget(i, "fill") for i in chart.find_all() if chart.type(i) == "rectangle"} >= set(SERIES_DARK[:2])
    assert chart.cget("background") == "#101010"


def test_a_tiny_chart_draws_nothing_and_does_not_fail(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="line")
    chart.set_data(["a"], {"s": [1]})
    _show(tk_root, chart, 30, 30)
    assert not chart.hits


def _pixel(root: tk.Tk, data: bytes, x: int, y: int) -> tuple[tuple[int, int, int], bool]:
    image = tk.PhotoImage(master=root, data=data, format="png")
    return image.get(x, y), image.transparency_get(x, y)


def test_a_wheel_has_its_colours_clockwise_from_the_top_and_a_clear_hole(tk_root: tk.Tk) -> None:
    import math

    red, green, blue = (255, 0, 0), (0, 255, 0), (0, 0, 255)
    wedges = [(0.0, math.pi / 2, red), (math.pi / 2, math.pi, green), (math.pi, 2 * math.pi, blue)]
    pie = wheel_png(100, 0, wedges, 2)
    assert [_pixel(tk_root, pie, *spot)[0] for spot in ((70, 30), (70, 70), (30, 70), (30, 30))] == [red, green, blue, blue]
    assert _pixel(tk_root, pie, 1, 1)[1] and not _pixel(tk_root, pie, 48, 30)[1]
    ring = wheel_png(100, 30, wedges, 2)
    assert _pixel(tk_root, ring, 55, 55)[1] and _pixel(tk_root, ring, 78, 22)[0] == red
    whole = wheel_png(60, 0, [(0.0, 2 * math.pi, green)], 2)
    assert _pixel(tk_root, whole, 30, 30)[0] == green and _pixel(tk_root, whole, 30, 5)[0] == green


def test_the_area_lies_between_the_line_and_the_base(tk_root: tk.Tk) -> None:
    data = area_png(100, 80, [[(10, 20), (90, 20)]], 60, (0, 0, 255), 1.0)
    clear = {spot: _pixel(tk_root, data, *spot)[1] for spot in ((50, 10), (50, 30), (5, 30), (95, 30), (50, 70))}
    assert clear == {(50, 10): True, (50, 30): False, (5, 30): True, (95, 30): True, (50, 70): True}
    below = area_png(100, 80, [[(10, 70), (90, 70)]], 40, (0, 0, 255), 1.0)  # values under zero
    assert not _pixel(tk_root, below, 50, 60)[1] and _pixel(tk_root, below, 50, 30)[1]


def test_the_tooltip_lists_every_series_at_the_label_under_the_pointer(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="line")
    chart.set_data(["a", "b", "c"], {"One": [5, 10, 2], "Two": [1, None, 4]})
    _show(tk_root, chart)
    x, y = next(hit[1] for hit in chart.hits if hit[2] == "One, b: 10")
    assert chart.values_at(x, y + 60) == ("b", [("One", 10.0, SERIES_LIGHT[0])])
    first = next(hit[1] for hit in chart.hits if hit[2] == "Two, a: 1")
    assert [name for name, *_ in chart.values_at(*first)[1]] == ["One", "Two"]
    assert chart.values_at(1, 1) is None
    chart.event_generate("<Motion>", x=int(first[0]), y=int(first[1]))
    texts = [chart.itemcget(item, "text") for item in chart.find_withtag("tiptext")]
    assert texts == ["a", "One", "5", "Two", "1"]
    left, top, right, bottom = chart.bbox("tip")
    assert left >= -12 and top >= -12 and right <= 412 and bottom <= 312  # the shadow may be cut, the card is not


def test_a_wedge_of_a_donut_is_named_past_an_empty_value_and_the_hole_is_not_one(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="donut")
    chart.set_data(["a", "none", "c"], {"Share": [1, 0, 3]})
    _show(tk_root, chart)
    wedges = [hit[1] for hit in chart.hits]
    assert len(wedges) == 2 and chart.values_at(*self_point(wedges[1], 0.8))[0] == "c"
    assert chart.values_at(wedges[0][0], wedges[0][1]) is None
    assert chart.itemcget(chart.find_withtag("total")[0], "text") == "4"


def test_resizing_draws_quickly_and_smoothly_once_it_stops(tk_root: tk.Tk) -> None:
    import time

    chart = Chart(tk_root, kind="line")
    chart.set_data(["a", "b"], {"One": [5, 10]})
    _show(tk_root, chart)
    assert chart.type(chart.find_withtag("line")[0]) == "image"
    chart._drawn = (300, 200)  # as if it had another size a moment ago
    chart._resized()
    chart._run()
    assert chart.type(chart.find_withtag("line")[0]) == "line"
    deadline = time.time() + 3
    while chart.type(chart.find_withtag("line")[0]) == "line" and time.time() < deadline:
        tk_root.update()
        time.sleep(0.01)
    assert chart.type(chart.find_withtag("line")[0]) == "image"


def test_only_a_single_series_is_shaded_unless_asked(tk_root: tk.Tk) -> None:
    def shaded(series: dict[str, list[int]], **options: bool) -> int:
        chart = Chart(tk_root, kind="line", **options)
        chart.set_data(["a", "b"], series)
        _show(tk_root, chart)
        return len(chart.find_withtag("area"))

    one, two = {"x": [1, 2]}, {"x": [1, 2], "y": [2, 3]}
    assert [shaded(one), shaded(two), shaded(two, area=True), shaded(one, area=False)] == [1, 0, 2, 0]


@pytest.mark.parametrize("kind", ["pie", "donut"])
def test_wheels_of_every_size_and_split_draw_without_an_error(tk_root: tk.Tk, kind: str) -> None:
    errors: list[str] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(str(error))
    chart = Chart(tk_root, kind=kind)
    for values in ([5], [5, 3], [52, 31, 17], [9, 8, 7, 6, 5, 4, 3], [1000, 1, 1], [1, 1, 1, 1]):
        chart.set_data([f"n{number}" for number in range(len(values))], {"s": values})
        for width, height in ((300, 240), (383, 331)):
            _show(tk_root, chart, width, height)
            chart.redraw()
            assert len(chart.find_withtag("wheel")) == 1 and len(chart.hits) == len(values)
    assert errors == []


def test_every_row_of_a_wheel_is_as_wide_as_the_picture(tk_root: tk.Tk) -> None:
    import math

    for size in (40, 97):
        for tenth in range(1, 360, 7):  # rays at all slopes, also nearly flat ones
            split = math.radians(tenth)
            data = wheel_png(size, 0, [(0.0, split, (255, 0, 0)), (split, 2 * math.pi, (0, 0, 255))], 2)
            assert tk.PhotoImage(master=tk_root, data=data, format="png").width() == size


def test_a_chart_in_a_card_has_the_colour_of_the_card(tk_root: tk.Tk) -> None:
    from tkraft import theme
    from tkraft.cards import Card

    attached = theme.attach(tk_root, {"mode": "light"})
    card = Card(tk_root, "Sales")
    card.pack()
    chart = Chart(card.body, kind="bar", width=300, height=200)
    chart.set_data(["a"], {"x": [1]})
    chart.pack()
    tk_root.update()
    assert chart.cget("background") == attached.colour("surface")
    attached.set_mode("dark")
    tk_root.update()
    assert chart.cget("background") == attached.colour("surface")
