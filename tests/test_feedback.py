"""ProgressBar, ProgressRing, Alert, Chip, Skeleton and Sparkline: movement, clicks, keys and refused arguments."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from test_controls_buttons import click, key, settle, show
from tkraft import feedback, look, theme


def jobs(root: tk.Misc) -> tuple[str, ...]:
    return root.tk.splitlist(root.tk.call("after", "info"))


@pytest.mark.parametrize("kind", [feedback.ProgressBar, feedback.ProgressRing])
def test_the_progress_glides_to_a_new_value_and_the_timer_ends(tk_root: tk.Tk, kind: Any) -> None:
    bar = show(tk_root, kind(tk_root, 10, show_text=True), 200, 64)
    seen: list[Any] = []
    bar.on_change = seen.append
    between: list[float] = []
    original = bar._frame
    bar._ticker.step = lambda: (between.append(bar.shown), original())[1]
    bar.value = 90
    assert bar.value == 90 and bar.shown == 0.1 and seen == [90]
    settle(bar, lambda: bar.shown == 0.9)
    settle(bar, lambda: not bar._ticker.running)
    assert between[0] == 0.1
    bar.value = 500
    assert bar.value == 100


@pytest.mark.parametrize("kind", [feedback.ProgressBar, feedback.ProgressRing])
def test_a_hidden_progress_takes_the_value_at_once(tk_root: tk.Tk, kind: Any) -> None:
    bar = kind(tk_root)
    bar.value = 40
    assert bar.shown == 0.4 and not bar._ticker.running


@pytest.mark.parametrize("make", [
    lambda root: feedback.ProgressBar(root, indeterminate=True), lambda root: feedback.ProgressRing(root, indeterminate=True), lambda root: feedback.Skeleton(root)])
def test_endless_movement_runs_only_while_it_shows_and_ends_with_the_widget(tk_root: tk.Tk, make: Any) -> None:
    widget = make(tk_root)
    tk_root.update()
    assert not widget._ticker.running
    show(tk_root, widget, 200, 40)
    settle(widget, lambda: widget._ticker.running)
    widget.place_forget()
    settle(widget, lambda: not widget._ticker.running)
    show(tk_root, widget, 200, 40)
    settle(widget, lambda: widget._ticker.running)
    widget.configure(state="disabled")
    settle(widget, lambda: not widget._ticker.running)
    widget.configure(state="normal")
    settle(widget, lambda: widget._ticker.running)
    job = widget._ticker._job
    widget.destroy()
    assert job not in jobs(tk_root)


def test_an_alert_runs_its_action_and_closes(tk_root: tk.Tk) -> None:
    alert = show(tk_root, feedback.Alert(tk_root, "No connection", "The server did not answer.", "danger", closable=True, action="Retry"), 400, 70)
    runs: list[str] = []
    alert.on_action, alert.on_close = lambda: runs.append("action"), lambda: runs.append("close")
    click(alert.action_button, 10)
    key(alert.action_button, "space")
    alert.configure(state="disabled")
    click(alert.action_button, 10)
    alert.configure(state="normal")
    alert.close_button.event_generate("<ButtonPress-1>", x=5, y=5)
    alert.close_button.event_generate("<ButtonRelease-1>", x=5, y=5)
    tk_root.update()
    assert runs == ["action", "action", "close"] and not alert.winfo_exists()


def test_an_alert_grows_with_its_text_and_the_buttons_stand_on_its_tint(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    tk_root.deiconify()
    tk_root.geometry("300x400")
    alert = feedback.Alert(tk_root, "Disk", "Short.", "warning", closable=True)
    alert.pack(fill="x")
    tk_root.update()
    before = alert.winfo_height()
    alert.text = "Remove old files, or move them to another disk, before the next backup starts tonight. " * 2
    tk_root.update()
    assert alert.winfo_height() > before and alert.bbox("all")[3] <= alert.winfo_height() + 1
    for mode in ("dark", "light"):
        old = alert.inside
        attached.set_mode(mode)
        settle(tk_root, lambda: alert.inside != old and str(alert.close_button.cget("background")) == alert.inside)  # noqa: B023


def test_a_chip_is_chosen_by_a_click_and_space_and_closed_by_the_cross_and_delete(tk_root: tk.Tk) -> None:
    chip = show(tk_root, feedback.Chip(tk_root, "Mine", closable=True, selectable=True), 90, 26)
    seen: list[Any] = []
    chip.on_change, chip.on_close = seen.append, lambda: seen.append("closed")
    click(chip, 10)
    key(chip, "space")
    assert seen == [True, False]
    chip.event_generate("<ButtonPress-1>", x=80, y=10)
    assert chip.held == "close"
    chip.event_generate("<ButtonRelease-1>", x=80, y=10)
    assert seen[2:] == ["closed"] and not chip.winfo_exists()
    other = show(tk_root, feedback.Chip(tk_root, "Tag", closable=True), 90, 26)
    other.focus_force()
    other.update()
    other.event_generate("<Delete>")
    tk_root.update()
    assert not other.winfo_exists()


def test_a_plain_or_disabled_chip_does_nothing(tk_root: tk.Tk) -> None:
    plain = show(tk_root, feedback.Chip(tk_root, "Tag"), 60, 26)
    click(plain, 10)
    assert str(plain.cget("takefocus")) == "0"
    with pytest.raises(ValueError, match="selectable=True"):
        plain.value = True
    off = show(tk_root, feedback.Chip(tk_root, "Tag", closable=True, selectable=True, state="disabled"), 90, 26)
    click(off, 10)
    click(off, 80)
    key(off, "Delete")
    assert off.winfo_exists() and off.value is False


@pytest.mark.parametrize("make", [
    lambda root: feedback.ProgressBar(root, maximum=0), lambda root: feedback.ProgressBar(root, "x"), lambda root: feedback.ProgressBar(root, kind="loud"),
    lambda root: feedback.ProgressBar(root, height=0), lambda root: feedback.ProgressRing(root, size=3), lambda root: feedback.Alert(root, kind="accent"),
    lambda root: feedback.Chip(root, kind="info"), lambda root: feedback.Chip(root, icon="nope"), lambda root: feedback.Skeleton(root, "star"),
    lambda root: feedback.Skeleton(root, lines=0), lambda root: feedback.Sparkline(root, "123"), lambda root: feedback.Sparkline(root, [1, float("inf")]),
    lambda root: feedback.Sparkline(root, kind="pie"), lambda root: feedback.Sparkline(root, colour="nope")])
def test_bad_arguments_are_refused(tk_root: tk.Tk, make: Any) -> None:
    with pytest.raises(ValueError, match="must be"):
        make(tk_root)


@pytest.mark.parametrize("values", [[], [5], [3, 3, 3], [0, 0], [-4, 2, -1], [-1, -2], [1e308, -1e308], list(range(5000))])
@pytest.mark.parametrize("kind", feedback.GRAPHS)
def test_a_sparkline_draws_any_numbers_inside_its_box(tk_root: tk.Tk, kind: str, values: list[float]) -> None:
    tk_root.report_callback_exception = lambda _type, error, _trace: (_ for _ in ()).throw(error)  # type: ignore[method-assign]
    line = show(tk_root, feedback.Sparkline(tk_root, values, kind), 120, 32)
    line.redraw()
    box = line.bbox("all")
    if values:
        assert box[0] >= -1 and box[1] >= -1 and box[2] <= 121 and box[3] <= 33
    else:
        assert box is None


def test_a_peak_survives_when_there_are_more_values_than_pixels() -> None:
    values = [0.0] * 5000
    values[3210] = 9.0
    assert 9.0 in feedback.condense(values, 50) and len(feedback.condense(values, 50)) == 50


def test_every_skeleton_keeps_its_light_inside_and_follows_the_theme(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    for shape in feedback.SHAPES:
        shape_widget = show(tk_root, feedback.Skeleton(tk_root, shape, 3), 200, 60)
        for _ in range(4):
            shape_widget._shimmer()
            for item in shape_widget._strips:
                left, top, right, bottom = shape_widget.bbox(item)
                assert left >= -11 and right <= 202 and top >= -11 and bottom <= 62
    attached.set_mode("dark")
    settle(tk_root, lambda: str(shape_widget.cget("background")) == look.colours(tk_root)["window"])
