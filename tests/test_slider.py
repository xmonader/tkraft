"""Slider and NumberStepper: the mouse, the keyboard, the wheel, variables, the bubble and holding a button."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from test_controls_buttons import click, key, settle, show
from tkraft import look, slider, theme


def at(control: slider.Slider, value: float) -> int:
    start, end, _cross = control._track()
    return round(start + (end - start) * control._range.fraction(value))


def test_a_click_and_a_drag_move_the_handle_and_show_the_bubble(tk_root: tk.Tk) -> None:
    control = show(tk_root, slider.Slider(tk_root, value=20, step=5), 240, 36)
    seen: list[Any] = []
    control.on_change = seen.append
    control.event_generate("<ButtonPress-1>", x=at(control, 52), y=17)
    tk_root.update()
    bubble = control.bubble
    assert control.value == 50 and bubble is not None and bubble.winfo_ismapped()
    control.event_generate("<Motion>", x=at(control, 90), y=60, state=0x100)
    assert control.value == 90
    control.event_generate("<Motion>", x=900, y=17, state=0x100)
    assert control.value == 100
    control.event_generate("<ButtonRelease-1>", x=900, y=17)
    assert control.bubble is None and not bubble.winfo_exists()
    assert seen == [50, 90, 100]
    control.event_generate("<Motion>", x=20, y=17)
    assert control.value == 100


def test_the_bubble_goes_with_the_slider_and_when_it_is_disabled(tk_root: tk.Tk) -> None:
    for end in (lambda control: control.destroy(), lambda control: control.configure(state="disabled"), lambda control: control.place_forget()):
        control = show(tk_root, slider.Slider(tk_root), 240, 36)
        control.event_generate("<ButtonPress-1>", x=100, y=17)
        bubble = control.bubble
        assert bubble is not None
        end(control)
        tk_root.update()
        assert not bubble.winfo_exists()


def test_the_keys_and_the_wheel_move_the_value(tk_root: tk.Tk) -> None:
    control = show(tk_root, slider.Slider(tk_root, value=50, step=2), 240, 36)
    for name, value in (("Right", 52), ("Down", 50), ("Prior", 70), ("Next", 50), ("End", 100), ("Home", 0), ("Button-4", 2), ("Button-5", 0), ("Left", 0)):
        key(control, name)
        assert control.value == value, name


@pytest.mark.parametrize("kind", [slider.Slider, slider.NumberStepper])
def test_a_disabled_control_ignores_the_user(tk_root: tk.Tk, kind: Any) -> None:
    control = show(tk_root, kind(tk_root, value=50, state="disabled"), 200, 34)
    click(control, 190, 17)
    key(control, "Right")
    key(control, "Button-4")
    assert control.value == 50
    control.value = 60
    assert control.value == 60


@pytest.mark.parametrize(("options", "message"), [
    ({"minimum": 5, "maximum": 5}, "greater than minimum"), ({"value": 101}, "value must be from 0 to 100"), ({"value": "x"}, "value must be a finite number"),
    ({"step": 0}, "step must be above zero"), ({"variable": 3}, "variable must be a tkinter variable")])
def test_bad_arguments_are_refused(tk_root: tk.Tk, options: dict[str, Any], message: str) -> None:
    for kind in (slider.Slider, slider.NumberStepper):
        with pytest.raises(ValueError, match=message):
            kind(tk_root, **options)


def test_a_slider_refuses_a_bad_orient_and_a_single_tick(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="orient must be"):
        slider.Slider(tk_root, orient="round")
    with pytest.raises(ValueError, match="ticks must be 0 or at least 2"):
        slider.Slider(tk_root, ticks=1)
    with pytest.raises(ValueError, match="ticks must be"):
        slider.Slider(tk_root, ticks=-1)


def test_a_variable_and_the_slider_follow_each_other(tk_root: tk.Tk) -> None:
    variable = tk.DoubleVar(tk_root, 0.5)
    control = slider.Slider(tk_root, 0, 1, step=0.1, variable=variable)
    assert control.value == 0.5
    control.value = 0.7
    assert variable.get() == 0.7
    variable.set(0.2)
    assert control.value == 0.2
    variable.set(9)
    assert control.value == 1
    tk_root.setvar(str(variable), "0.")  # being typed
    assert control.value == 0
    tk_root.setvar(str(variable), "")
    assert control.value == 0
    control.destroy()
    tk_root.update()
    assert variable.trace_info() == []


def test_a_vertical_slider_has_its_minimum_at_the_bottom(tk_root: tk.Tk) -> None:
    control = show(tk_root, slider.Slider(tk_root, orient="vertical", show_value=True, ticks=3), 44, 200)
    start, end, cross = control._track()
    assert start > end
    click(control, int(cross), int(end))
    assert control.value == 100


def test_the_stepper_buttons_step_and_stop_at_the_ends(tk_root: tk.Tk) -> None:
    control = show(tk_root, slider.NumberStepper(tk_root, 1, 3, 2), 110, 34)
    seen: list[Any] = []
    control.on_change = seen.append
    click(control, 95)
    click(control, 95)
    assert control.value == 3 and not control.can("plus")
    click(control, 10)
    click(control, 55)  # the number itself
    assert seen == [3, 2]
    for name, value in (("plus", 3), ("minus", 2), ("Up", 3), ("Home", 1)):
        key(control, name)
        assert control.value == value


def test_holding_a_stepper_button_repeats_until_release_and_the_timer_ends(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(slider, "REPEAT_AFTER_MS", 30)
    monkeypatch.setattr(slider, "REPEAT_MS", 10)
    control = show(tk_root, slider.NumberStepper(tk_root, 0, 1000, 0), 120, 34)
    control._repeat._pause = 10
    control.event_generate("<ButtonPress-1>", x=110, y=17)
    settle(control, lambda: control.value >= 3, 4.0)
    control.event_generate("<ButtonRelease-1>", x=110, y=17)
    assert not control._repeat.running
    control.event_generate("<ButtonPress-1>", x=110, y=17)
    job = control._repeat._job
    assert job is not None
    control.destroy()
    assert job not in tk_root.tk.splitlist(tk_root.tk.call("after", "info"))


def test_the_numbers_follow_the_theme(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    control = show(tk_root, slider.Slider(tk_root, value=5, show_value=True), 240, 36)
    attached.set_mode("dark")
    settle(tk_root, lambda: [control.itemcget(item, "fill") for item in control.find_all() if control.type(item) == "text"] == [look.colours(control)["text"]])
