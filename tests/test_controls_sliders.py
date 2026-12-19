"""RangeSlider, Dial and Rating: the mouse, the keyboard, snapping, limits and what the program is told."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from test_controls_buttons import click, key, show
from tkraft import sliders


def drag(widget: tk.Misc, start: tuple[int, int], end: tuple[int, int]) -> None:
    widget.event_generate("<ButtonPress-1>", x=start[0], y=start[1])
    widget.event_generate("<B1-Motion>", x=end[0], y=end[1])
    widget.event_generate("<ButtonRelease-1>", x=end[0], y=end[1])
    widget.update()


def test_the_range_slider_moves_the_nearer_handle_to_a_click(tk_root: tk.Tk) -> None:
    slider = show(tk_root, sliders.RangeSlider(tk_root, minimum=0, maximum=100, low=20, high=80, step=5), 240, 36)
    seen: list[Any] = []
    slider.on_change = seen.append
    start, end, _ = slider._extent()
    at = lambda v: int(start + (end - start) * v / 100)  # noqa: E731
    click(slider, at(30), 18)
    assert slider.value == (30, 80) and seen == [(30, 80)]
    click(slider, at(95), 18)
    assert slider.value == (30, 95)
    click(slider, at(52), 18)  # snaps to the step
    assert slider.value[0] in (30, 50, 55)


def test_dragging_a_handle_follows_the_mouse_and_never_passes_the_other_one(tk_root: tk.Tk) -> None:
    slider = show(tk_root, sliders.RangeSlider(tk_root, low=20, high=60), 240, 36)
    start, end, _ = slider._extent()
    at = lambda v: int(start + (end - start) * v / 100)  # noqa: E731
    drag(slider, (at(20), 18), (at(90), 18))
    assert slider.value == (60, 60)
    assert slider.low <= slider.high


def test_the_keys_move_the_chosen_handle_and_space_chooses_the_other(tk_root: tk.Tk) -> None:
    slider = show(tk_root, sliders.RangeSlider(tk_root, minimum=0, maximum=100, low=20, high=80, step=2), 240, 36)
    key(slider, "Right")
    key(slider, "Up")
    assert slider.value == (24, 80)
    key(slider, "Left")
    key(slider, "Prior")
    assert slider.value == (42, 80)
    key(slider, "space")
    assert slider.active == "high"
    key(slider, "Next")
    key(slider, "Home")  # the high handle stops at the low one
    assert slider.value == (42, 42)
    key(slider, "End")
    assert slider.value == (42, 100)


def test_a_disabled_range_slider_ignores_the_user(tk_root: tk.Tk) -> None:
    slider = show(tk_root, sliders.RangeSlider(tk_root, state="disabled"), 240, 36)
    click(slider, 100, 18)
    key(slider, "Right")
    assert slider.value == (25, 75)
    slider.value = (10, 20)
    assert slider.value == (10, 20)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"minimum": 5, "maximum": 5}, "greater than minimum"),
        ({"low": 80, "high": 20}, "cannot be above high"),
        ({"low": -1}, "low must be from"),
        ({"high": 101}, "high must be from"),
        ({"step": 0}, "step must be above zero"),
        ({"step": 500}, "step must be above zero"),
        ({"low": float("nan")}, "finite number"),
        ({"low": "7"}, "finite number"),
        ({"orient": "diagonal"}, "horizontal or vertical"),
    ],
)
def test_a_range_slider_refuses_a_range_it_cannot_draw(tk_root: tk.Tk, kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        sliders.RangeSlider(tk_root, **kwargs)


def test_a_vertical_range_slider_has_its_minimum_at_the_bottom(tk_root: tk.Tk) -> None:
    slider = show(tk_root, sliders.RangeSlider(tk_root, orient="vertical", low=10, high=90), 36, 240)
    assert slider._coordinate(10) > slider._coordinate(90)


def test_the_range_slider_keeps_whole_numbers_whole_and_reports_decimals_exactly(tk_root: tk.Tk) -> None:
    whole = sliders.RangeSlider(tk_root, minimum=0, maximum=10, low=2, high=8, step=1)
    assert all(isinstance(number, int) for number in whole.value)
    decimal = sliders.RangeSlider(tk_root, minimum=0, maximum=1, low=0.1, high=0.7, step=0.1)
    assert decimal.value == (0.1, 0.7)


def test_the_dial_follows_the_wheel_the_keys_and_the_mouse(tk_root: tk.Tk) -> None:
    dial = show(tk_root, sliders.Dial(tk_root, minimum=0, maximum=100, value=50, step=5), 96, 96)
    seen: list[Any] = []
    dial.on_change = seen.append
    key(dial, "Up")
    key(dial, "Right")
    assert dial.value == 60
    key(dial, "Down")
    key(dial, "Prior")
    assert dial.value == 100  # a page is ten steps (55 + 50) and stops at the end
    key(dial, "Home")
    assert dial.value == 0
    key(dial, "End")
    assert dial.value == 100
    dial.value = 50
    # straight up from the centre is the middle of the sweep
    cx, cy = dial.winfo_width() // 2, dial.winfo_height() // 2
    dial.value = 0
    click(dial, cx, cy - 30)
    assert dial.value == 50
    click(dial, cx - 30, cy + 30)  # lower left: the start of the sweep
    assert dial.value == 0
    click(dial, cx + 30, cy + 30)  # lower right: the end
    assert dial.value == 100
    dial.event_generate("<Button-4>")
    dial.event_generate("<Button-5>")
    assert seen


def test_the_dial_refuses_what_it_cannot_show_and_a_disabled_dial_ignores_the_user(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="greater than minimum"):
        sliders.Dial(tk_root, minimum=3, maximum=3)
    with pytest.raises(ValueError, match="value must be from"):
        sliders.Dial(tk_root, value=101)
    dial = show(tk_root, sliders.Dial(tk_root, value=10, state="disabled"), 96, 96)
    click(dial, 48, 20)
    key(dial, "Up")
    assert dial.value == 10


def test_a_rating_takes_a_click_on_a_star_and_clears_on_a_second_click(tk_root: tk.Tk) -> None:
    rating = show(tk_root, sliders.Rating(tk_root, maximum=5), 130, 28)
    seen: list[Any] = []
    rating.on_change = seen.append
    cell = rating._cell()
    click(rating, int(cell * 2.5), 14)
    assert rating.value == 3 and seen == [3]
    click(rating, int(cell * 2.5), 14)
    assert rating.value == 0 and seen == [3, 0]


def test_a_rating_with_halves_reads_the_half_of_the_star_that_was_clicked(tk_root: tk.Tk) -> None:
    rating = show(tk_root, sliders.Rating(tk_root, maximum=5, allow_half=True), 130, 28)
    cell = rating._cell()
    click(rating, int(cell * 1.25), 14)
    assert rating.value == 1.5
    click(rating, int(cell * 1.75), 14)
    assert rating.value == 2


def test_a_rating_is_set_with_the_keys_and_digits(tk_root: tk.Tk) -> None:
    rating = show(tk_root, sliders.Rating(tk_root, maximum=5), 130, 28)
    key(rating, "Right")
    key(rating, "Right")
    assert rating.value == 2
    key(rating, "Left")
    assert rating.value == 1
    key(rating, "End")
    assert rating.value == 5
    key(rating, "Home")
    assert rating.value == 0
    key(rating, "Key-4")
    assert rating.value == 4
    key(rating, "Key-9")  # more stars than there are
    assert rating.value == 4


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [({"maximum": 0}, "maximum must be"), ({"maximum": 21}, "maximum must be"), ({"value": 6}, "value must be from 0 to 5"),
     ({"value": 2.5}, "whole number"), ({"value": -1}, "value must be from"), ({"maximum": 2.5}, "whole number")],
)
def test_a_rating_refuses_a_value_that_is_not_a_star_count(tk_root: tk.Tk, kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        sliders.Rating(tk_root, **kwargs)


def test_a_disabled_rating_ignores_the_user(tk_root: tk.Tk) -> None:
    rating = show(tk_root, sliders.Rating(tk_root, value=2, state="disabled"), 130, 28)
    click(rating, 100, 14)
    key(rating, "Right")
    assert rating.value == 2
