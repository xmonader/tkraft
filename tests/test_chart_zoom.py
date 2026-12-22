"""Chart: zooming, panning, the strip, the legend, clicks and the keyboard."""

from __future__ import annotations

import tkinter as tk
from datetime import date, datetime, timedelta
from typing import Any

import pytest

from tkraft.chart import SERIES_LIGHT, Chart, Series

SHIFT = 0x1


def make(root: tk.Tk, count: int = 20, width: int = 460, height: int = 320, **options: Any) -> Chart:
    options.setdefault("zoom", True)
    chart = Chart(root, **options)
    chart.set_data([f"n{number}" for number in range(count)] if chart.x_scale is None else range(count),
                   {"One": [number % 7 + 1 for number in range(count)], "Two": [number % 5 + 2 for number in range(count)]})
    return show(root, chart, width, height)


def show(root: tk.Tk, chart: Chart, width: int = 460, height: int = 320) -> Chart:
    root.deiconify()
    chart.place(x=0, y=0, width=width, height=height)
    root.update()
    return chart


def drag(chart: Chart, start: tuple[float, float], end: tuple[float, float], button: int = 1, state: int = 0) -> None:
    held = state | (0x100 << (button - 1))
    chart.event_generate(f"<ButtonPress-{button}>", x=round(start[0]), y=round(start[1]), state=state)
    for part in (0.3, 0.7, 1):
        chart.event_generate("<Motion>", x=round(start[0] + (end[0] - start[0]) * part), y=round(start[1] + (end[1] - start[1]) * part), state=held)
    chart.event_generate(f"<ButtonRelease-{button}>", x=round(end[0]), y=round(end[1]), state=held)
    chart.update()


def click(chart: Chart, x: float, y: float) -> None:
    chart.event_generate("<ButtonPress-1>", x=round(x), y=round(y))
    chart.event_generate("<ButtonRelease-1>", x=round(x), y=round(y), state=0x100)
    chart.update()


def key(chart: Chart, name: str, state: int = 0) -> None:
    chart.focus_force()
    chart.event_generate(f"<KeyPress-{name}>", state=state)
    chart.update()


def at(chart: Chart, index: float, down: float = 0.5) -> tuple[float, float]:
    _left, top, _right, base = chart._plot.area
    return chart._plot.along(index), top + (base - top) * down


def middle(box: tuple[float, float, float, float]) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def test_dragging_over_the_chart_zooms_to_whole_labels_and_fills_the_height(tk_root: tk.Tk) -> None:
    calls: list[tuple[Any, Any]] = []
    chart = make(tk_root, on_zoom=lambda *view: calls.append(view))
    assert chart.view_range == (0, 19) and not chart.zoomed
    drag(chart, at(chart, 4.6), at(chart, 9.4))
    assert chart.view_range == (5, 9) and chart.zoomed and calls == [(5, 9)]
    names = [text for *_x, text in chart.hits]
    assert names[0].startswith("One, n5") and names[-1].startswith("Two, n9")
    assert not chart.find_withtag("layer:select")


def test_the_selection_is_shown_while_dragging_and_a_short_drag_does_nothing(tk_root: tk.Tk) -> None:
    chart = make(tk_root)
    x, y = at(chart, 5)
    chart.event_generate("<ButtonPress-1>", x=round(x), y=round(y))
    chart.event_generate("<Motion>", x=round(x) + 60, y=round(y), state=0x100)
    assert chart.find_withtag("layer:select") and not chart.find_withtag("tip")
    chart.event_generate("<Motion>", x=round(x) + 2, y=round(y), state=0x100)
    chart.event_generate("<ButtonRelease-1>", x=round(x) + 2, y=round(y), state=0x100)
    assert not chart.zoomed and not chart.find_withtag("layer:select")


def test_without_zoom_the_mouse_changes_nothing_but_the_program_can(tk_root: tk.Tk) -> None:
    chart = make(tk_root, zoom=False)
    drag(chart, at(chart, 2), at(chart, 9))
    chart.event_generate("<Button-4>", x=200, y=150)
    key(chart, "plus")
    assert not chart.zoomed
    chart.zoom_to(3, 6)
    tk_root.update()
    assert chart.view_range == (3, 6)


def test_the_wheel_keeps_the_place_under_the_pointer(tk_root: tk.Tk) -> None:
    chart = make(tk_root, count=200, x_scale="number")
    x, y = at(chart, 50)
    before = chart._plot.unit(round(x), y)
    for _turn in range(3):
        chart.event_generate("<Button-4>", x=round(x), y=round(y))
        tk_root.update()
    assert chart._plot.unit(round(x), y) == pytest.approx(before, abs=0.01)
    start, end = chart.view_range
    assert end - start == pytest.approx(199 * 0.8 ** 3)
    for _turn in range(6):
        chart.event_generate("<Button-5>", x=round(x), y=round(y))
    assert not chart.zoomed


def test_a_wheel_the_chart_has_no_use_for_goes_on_to_the_page(tk_root: tk.Tk) -> None:
    chart = make(tk_root)
    turns: list[int] = []
    tk_root.bind("<Button-5>", lambda _event: turns.append(1))
    x, y = (round(place) for place in at(chart, 5))
    chart.event_generate("<Button-5>", x=x, y=y)
    assert turns == [1], "nothing to zoom out of"
    chart.event_generate("<Button-4>", x=x, y=y)
    chart.event_generate("<Button-5>", x=x, y=y)
    assert turns == [1] and not chart.zoomed


@pytest.mark.parametrize(("button", "state"), [(1, SHIFT), (1, 0x4), (2, 0)])
def test_dragging_with_a_modifier_or_the_middle_button_pans(tk_root: tk.Tk, button: int, state: int) -> None:
    chart = make(tk_root)
    chart.zoom_to(5, 9)
    tk_root.update()
    drag(chart, at(chart, 7), at(chart, 5), button, state)
    assert chart.view_range == (7, 11)
    drag(chart, at(chart, 7), at(chart, 11), button, state)
    drag(chart, at(chart, 3), at(chart, 7), button, state)
    assert chart.view_range == (0, 4), "it stops at the first label"


def test_a_double_click_and_the_button_show_everything_again(tk_root: tk.Tk) -> None:
    calls: list[tuple[Any, Any]] = []
    chart = make(tk_root, on_zoom=lambda *view: calls.append(view))
    assert not chart.find_withtag("reset")
    chart.zoom_to(5, 9)
    tk_root.update()
    assert chart.find_withtag("reset")
    click(chart, *middle(chart._reset_box))
    assert not chart.zoomed and not chart.find_withtag("reset") and calls == [(5, 9), (0, 19)]
    chart.zoom_to(5, 9)
    tk_root.update()
    for _press in range(2):
        click(chart, *at(chart, 7))
    assert not chart.zoomed


def test_the_keyboard_zooms_pans_and_resets(tk_root: tk.Tk) -> None:
    chart = make(tk_root)
    key(chart, "plus")
    start, end = chart.view_range
    assert end - start == 15 and start > 0
    key(chart, "Right")
    assert chart.view_range == (start + 2, end + 2)
    key(chart, "Left")
    assert chart.view_range == (start, end)
    key(chart, "minus")
    assert not chart.zoomed
    chart.zoom_to(3, 4)
    key(chart, "0")
    assert not chart.zoomed


def test_zooming_in_ends_at_one_label_and_every_step_changes_something(tk_root: tk.Tk) -> None:
    chart = make(tk_root, count=4)
    widths = []
    for _step in range(5):
        chart.zoom_by(0.8)
        first, last = chart.view_range
        widths.append(last - first + 1)
    assert widths == [3, 2, 1, 1, 1]
    tk_root.update()
    assert len(chart.hits) == 2
    with pytest.raises(ValueError, match="factor must be above zero, not 0"):
        chart.zoom_by(0)


def test_zoom_to_takes_numbers_and_dates_and_refuses_nonsense(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, x_scale="time")
    first = date(2026, 1, 1)
    chart.set_data([first + timedelta(days=number) for number in range(100)], {"s": list(range(100))})
    show(tk_root, chart)
    chart.zoom_to(date(2026, 2, 1), datetime(2026, 2, 11))
    assert chart.view_range == (datetime(2026, 2, 1), datetime(2026, 2, 11))
    tk_root.update()
    assert "2 Feb" in [chart.itemcget(item, "text") for item in chart.find_withtag("layer:axis")] or "1 Feb" in [
        chart.itemcget(item, "text") for item in chart.find_withtag("layer:axis")]
    chart.zoom_to(date(2020, 1, 1), date(2030, 1, 1))
    assert not chart.zoomed
    with pytest.raises(ValueError, match="start must not lie after end"):
        chart.zoom_to(date(2026, 3, 1), date(2026, 2, 1))
    labels = make(tk_root)
    with pytest.raises(ValueError, match="start must be a finite number, not 'a'"):
        labels.zoom_to("a", 3)
    with pytest.raises(ValueError, match="y must be a lower and a higher value"):
        labels.zoom_to(1, 3, y=(5, 5))
    with pytest.raises(ValueError, match="the kind 'pie' has no axis to zoom along"):
        Chart(tk_root, kind="pie").zoom_to(0, 1)


def test_a_scatter_chart_is_zoomed_to_the_rectangle(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="scatter", zoom=True)
    chart.set_data(range(101), {"s": list(range(101))})
    show(tk_root, chart)
    plot = chart._plot
    drag(chart, (plot.along(20), plot.across(60)), (plot.along(60), plot.across(20)))
    assert chart.view_range == pytest.approx((20, 60), abs=0.6) and chart.view_y == pytest.approx((20, 60), abs=0.6)
    assert all(19 <= float(text.split(": ")[1]) <= 61 for *_x, text in chart.hits)
    before = chart.view_y
    key(chart, "Up", state=0x4)
    assert chart.view_y[0] > before[0]


def test_horizontal_bars_are_zoomed_along_their_names(tk_root: tk.Tk) -> None:
    chart = make(tk_root, kind="hbar", height=500)
    left, _top, right, _base = chart._plot.area
    drag(chart, ((left + right) / 2, chart._plot.along(2.6)), ((left + right) / 2, chart._plot.along(6.4)))
    assert chart.view_range == (3, 6)


def test_the_strip_moves_and_resizes_the_view(tk_root: tk.Tk) -> None:
    chart = make(tk_root, count=100, overview=True, zoom=False)
    left, top, right, bottom = chart._strip
    assert right > left and chart.find_withtag("small")
    y = (top + bottom) / 2
    each = (right - left) / 100
    drag(chart, (left, y), (left + 40 * each, y))
    assert chart.view_range[0] == pytest.approx(40, abs=1) and chart.view_range[1] == 99
    drag(chart, (right, y), (right - 40 * each, y))
    assert chart.view_range[1] == pytest.approx(59, abs=1)
    first, last = chart.view_range
    drag(chart, (left + 50 * each, y), (left + 30 * each, y))
    assert chart.view_range == pytest.approx((first - 20, last - 20), abs=1)
    click(chart, left + 90 * each, y)
    assert sum(chart.view_range) / 2 == pytest.approx(90, abs=1)
    drag(chart, (left + 90 * each, y), (left - 200, y))
    assert chart.view_range[0] == 0 and chart.view_range[1] - chart.view_range[0] == last - first


def test_zooming_draws_the_strip_once(tk_root: tk.Tk) -> None:
    chart = make(tk_root, count=100, overview=True)
    small = chart.find_withtag("small")
    chart.zoom_to(10, 40)
    tk_root.update()
    chart.redraw()
    assert chart.find_withtag("small") == small


def test_a_click_on_the_legend_hides_a_series_and_the_others_keep_their_colour(tk_root: tk.Tk) -> None:
    chart = make(tk_root, kind="bar", count=4)
    name, box = chart._entries[0]
    assert name == "One"
    click(chart, *middle(box))
    assert chart.hidden == {"One"} and {text.split(",")[0] for *_x, text in chart.hits} == {"Two"}
    assert chart.values_at(*at(chart, 1))[1] == [("Two", 3.0, SERIES_LIGHT[1])]
    click(chart, *middle(chart._entries[1][1]))
    assert chart.hits == [] and "Everything is hidden" in [chart.itemcget(item, "text") for item in chart.find_all() if chart.type(item) == "text"]
    click(chart, *middle(chart._entries[0][1]))
    assert chart.hidden == {"Two"} and len(chart.hits) == 4


def test_the_keyboard_shows_a_series_again_when_all_are_hidden(tk_root: tk.Tk) -> None:
    chart = make(tk_root, count=4)
    chart.set_visible("One", False)
    chart.set_visible("Two", False)
    tk_root.update()
    key(chart, "Right")
    key(chart, "l")
    key(chart, "space")
    assert chart.hidden == {"Two"} and chart.hits


def test_dragging_twice_from_the_same_place_is_not_a_double_click(tk_root: tk.Tk) -> None:
    chart = make(tk_root)
    chart.zoom_to(5, 9)
    tk_root.update()
    start, end = at(chart, 5), at(chart, 7)
    drag(chart, start, end, state=SHIFT)
    drag(chart, start, end, state=SHIFT)
    assert chart.view_range == (1, 5)
    drag(chart, start, end, state=SHIFT)
    click(chart, *start)
    assert chart.view_range == (0, 4)


def test_two_quick_clicks_on_the_legend_hide_and_show(tk_root: tk.Tk) -> None:
    chart = make(tk_root, count=4)
    x, y = (round(place) for place in middle(chart._entries[0][1]))
    click(chart, x, y)
    assert chart.hidden == {"One"}
    click(chart, x, y)
    assert chart.hidden == set()


def test_the_keyboard_reaches_the_legend(tk_root: tk.Tk) -> None:
    chart = make(tk_root, count=4)
    for name in ("l", "Right", "space"):
        key(chart, name)
    assert chart.hidden == {"Two"} and chart.find_withtag("ring")
    key(chart, "Return")
    key(chart, "Escape")
    assert chart.hidden == set() and chart._entry is None


def test_hiding_a_wedge_gives_its_share_to_the_others(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, kind="donut")
    chart.set_data(["a", "b", "c"], {"s": [2, 1, 1]})
    show(tk_root, chart)
    click(chart, *middle(chart._entries[0][1]))
    assert [text for *_x, text in chart.hits] == ["b: 1 (50%)", "c: 1 (50%)"]
    chart.set_visible("a")
    tk_root.update()
    assert len(chart.hits) == 3
    with pytest.raises(ValueError, match="name must be one of a, b, c, not 'zz'"):
        chart.set_visible("zz")


def test_hidden_parts_leave_the_pile(tk_root: tk.Tk) -> None:
    chart = make(tk_root, kind="stacked", count=3)
    chart.set_visible("One", False)
    tk_root.update()
    assert all(place[3] == round(chart._plot.across(0)) for _shape, place, _text in chart.hits)


def test_clicking_a_mark_tells_its_series_index_and_value(tk_root: tk.Tk) -> None:
    calls: list[tuple[str, int, Any]] = []
    chart = make(tk_root, kind="bar", count=5, on_click=lambda *hit: calls.append(hit))
    box = next(place for _shape, place, text in chart.hits if text.startswith("Two, n3"))
    click(chart, *middle(box))
    assert calls == [("Two", 3, 5.0)]
    click(chart, box[0] + 2, chart._plot.area[1] + 1)
    assert len(calls) == 1, "above the bar there is nothing"
    drag(chart, at(chart, 0), at(chart, 2))
    assert len(calls) == 1, "a drag is not a click"


def test_the_index_is_the_one_the_value_was_given_at(tk_root: tk.Tk) -> None:
    calls: list[tuple[str, int, Any]] = []
    chart = Chart(tk_root, x_scale="number", on_click=lambda *hit: calls.append(hit))
    chart.set_data([30, 10, 20], {"s": [3, 1, 2]})
    show(tk_root, chart)
    click(chart, *next(place for _shape, place, text in chart.hits if text == "s, 10: 1"))
    assert calls == [("s", 1, 1.0)]


def test_the_keyboard_walks_over_the_values_and_clicks_them(tk_root: tk.Tk) -> None:
    calls: list[tuple[str, int, Any]] = []
    chart = make(tk_root, count=5, on_click=lambda *hit: calls.append(hit))
    key(chart, "Right")
    key(chart, "Right")
    tip = [chart.itemcget(item, "text") for item in chart.find_withtag("tiptext")]
    assert tip[0] == "n1"
    key(chart, "Return")
    key(chart, "Down")
    key(chart, "Return")
    assert calls == [("One", 1, 2.0), ("Two", 1, 3.0)]
    chart.zoom_to(2, 3)
    key(chart, "Right", state=SHIFT)
    assert chart.view_range == (2, 3) and chart.itemcget(chart.find_withtag("tiptext")[0], "text") == "n2"
    key(chart, "Escape")
    assert not chart.find_withtag("tip")


@pytest.mark.parametrize("kind", ["scatter", "heatmap", "pie", "radar", "candlestick", "histogram", "hbar"])
def test_the_keyboard_walks_over_every_kind(tk_root: tk.Tk, kind: str) -> None:
    calls: list[Any] = []
    chart = Chart(tk_root, kind=kind, on_click=lambda *hit: calls.append(hit))
    chart.show_sample()
    show(tk_root, chart)
    forward = "Down" if kind == "hbar" else "Right"
    seen = set()
    for _step in range(3):
        key(chart, forward)
        assert chart.find_withtag("tip")
        seen.add(chart._cursor)
        key(chart, "Return")
    assert len(seen) == 3 and len({hit[1] for hit in calls}) == 3


def test_a_disabled_chart_shows_values_but_takes_no_orders(tk_root: tk.Tk) -> None:
    calls: list[Any] = []
    chart = make(tk_root, count=5, on_click=lambda *hit: calls.append(hit), overview=True)
    chart.configure(state="disabled")
    tk_root.update()
    point = chart.hits[0][1]
    click(chart, *point)
    click(chart, *middle(chart._entries[0][1]))
    drag(chart, at(chart, 1), at(chart, 3))
    key(chart, "plus")
    chart.event_generate("<Button-4>", x=200, y=100)
    assert calls == [] and not chart.zoomed and chart.hidden == set() and str(chart.cget("takefocus")) == "0"
    chart.event_generate("<Motion>", x=round(point[0]), y=round(point[1]))
    assert chart.find_withtag("tip")


def test_new_data_shows_everything_and_a_live_chart_stays_at_its_end(tk_root: tk.Tk) -> None:
    chart = make(tk_root, count=10)
    chart.zoom_to(7, 9)
    chart.append("n10", [1, 1])
    assert chart.view_range == (8, 10)
    chart.zoom_to(2, 4)
    chart.append("n11", [1, 1], keep=11)
    assert chart.view_range == (1, 3) and chart.labels[1] == "n2", "the same labels stay in view"
    chart.set_data(["a", "b"], {"s": [1, 2]})
    assert chart.view_range == (0, 1) and not chart.zoomed


def test_the_tooltip_stays_while_data_arrives_under_the_pointer(tk_root: tk.Tk) -> None:
    chart = make(tk_root, count=5)
    x, y = (round(place) for place in at(chart, 2))
    chart.event_generate("<Motion>", x=x, y=y)
    chart.append("n5", [6, 1], keep=5)
    tk_root.update()
    assert chart.itemcget(chart.find_withtag("tiptext")[0], "text") == "n3"


def test_zooming_a_line_between_points_draws_it_to_the_edges(tk_root: tk.Tk) -> None:
    chart = Chart(tk_root, x_scale="number")
    chart.set_data([0, 100], {"s": Series([0, 100])})
    show(tk_root, chart)
    chart.zoom_to(40, 60)
    chart.redraw()
    left, _top, right, _base = chart._plot.area
    box = chart.bbox(chart.find_withtag("line")[0])
    assert abs(box[0] - left) < 6 and abs(box[2] - right) < 6
