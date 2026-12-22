"""Defects that a review of the modern components found, each with the case that showed it."""

from __future__ import annotations

import contextlib
import gc
import math
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tkraft import buttons, cards, feedback, filedrop, look, navigation, overlay, paint, press, scroll, slider, theme


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    theme.attach(tk_root, {"mode": "light"})
    tk_root.geometry("700x500+0+0")
    tk_root.deiconify()
    tk_root.update()
    return tk_root


def click(widget: tk.Misc, x: int = 5, y: int = 5) -> None:
    at = {"x": x, "y": y, "rootx": widget.winfo_rootx() + x, "rooty": widget.winfo_rooty() + y}
    widget.event_generate("<ButtonPress-1>", **at)
    widget.event_generate("<ButtonRelease-1>", **at)
    widget.update()


# -- drawing ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("make", [press.Button, feedback.Chip, overlay.FlatButton])
def test_a_control_with_a_very_long_text_asks_for_no_more_than_the_screen(window: tk.Tk, make: Callable[..., tk.Canvas]) -> None:
    control = make(window, "long text " * 2000)
    assert int(control.cget("width")) <= window.winfo_screenwidth()


def test_a_picture_is_never_larger_than_x11_can_show(window: tk.Tk) -> None:
    assert paint.box(window, 50_000, 2, 0, "#ff0000").width() < 32768


def test_the_pictures_of_large_controls_are_let_go(window: tk.Tk) -> None:
    for width in range(1000, 1040):
        paint.box(window, width, 600, 8, "#ff0000")
    kept = sum(image.width() * image.height() for image, _pixels in window._tkrad_paint.values())  # type: ignore[attr-defined]
    assert kept <= paint.KEEP_PIXELS


def slow_ring(size: int, thickness: float, start: float, sweep: float) -> list[tuple[int, ...]]:
    """The ring worked out pixel by pixel: the answer that the quick way has to give."""
    middle, half = size / 2, thickness / 2
    radius = middle - half - 0.5
    fill, track, first, angle = (255, 0, 0), (0, 0, 255), math.radians(start), math.radians(sweep)
    ends = [(math.sin(a) * radius, -math.cos(a) * radius) for a in (first, first + angle)]
    pixels = []
    for row in range(size):
        for column in range(size):
            x, y = column + 0.5 - middle, row + 0.5 - middle
            away = abs(math.hypot(x, y) - radius) - half
            shown: tuple[Any, float] = ((0, 0, 0), 0.0)
            if away < 0.5:
                shown = paint._over((track, min(1.0, max(0.0, 0.5 - away))), shown)
                edge = away
                if (math.atan2(x, -y) - first) % (2 * math.pi) > angle:
                    edge = min(math.hypot(x - a, y - b) for a, b in ends) - half
                shown = paint._over((fill, min(1.0, max(0.0, 0.5 - edge))), shown)
            pixels.append(tuple(paint._pixel(*shown)))
    return pixels


@pytest.mark.parametrize(("size", "thickness", "start", "sweep"), [
    (64, 6, 0, 90), (65, 7, 0, 250), (40, 20, 30, 200), (90, 9, 300, 120), (64, 6, 0, 360), (33, 3, 180, 6), (120, 12, 90, 359), (50, 2, 0, 181)])
def test_a_ring_drawn_in_runs_is_the_ring_drawn_pixel_by_pixel(monkeypatch: pytest.MonkeyPatch, window: tk.Tk, size: int, thickness: float,
                                                              start: float, sweep: float) -> None:
    drawn: list[bytes] = []
    real = paint.png
    monkeypatch.setattr(paint, "png", lambda width, height, rows: drawn.append(b"".join(rows)) or real(width, height, rows))
    paint.ring(window, size, thickness, start, sweep, "#ff0000", "#0000ff")
    found = [tuple(drawn[0][at:at + 4]) for at in range(0, len(drawn[0]), 4)]
    assert found == slow_ring(size, thickness, start, sweep)


def test_a_stretched_ring_stays_at_its_largest_size(monkeypatch: pytest.MonkeyPatch, window: tk.Tk) -> None:
    sizes: list[int] = []
    real = paint.ring
    monkeypatch.setattr(paint, "ring", lambda widget, size, *rest: sizes.append(size) or real(widget, size, *rest))
    feedback.ProgressRing(window, 40).pack(fill="both", expand=True)
    window.geometry("700x690")
    window.update()
    assert sizes and max(sizes) <= look.px(window, 400)


# -- two applications, and one that closes -------------------------------------------------------------------------------


def test_a_second_root_works_after_the_first_one_closed(capfd: pytest.CaptureFixture[str]) -> None:
    first, second = tk.Tk(), tk.Tk()
    look.later(first, lambda: None)
    look.later(first, lambda: None, 1)
    first.destroy()
    switch = buttons.Switch(second, text="Wi-Fi")
    switch.pack()
    second.after(30, second.quit)
    second.mainloop()
    second.destroy()
    assert capfd.readouterr().err == ""


@pytest.mark.parametrize("make", [
    lambda root: feedback.Alert(root, "Gone", closable=True), lambda root: feedback.Chip(root, "Gone", closable=True)])
def test_on_close_may_close_the_application(make: Callable[[tk.Tk], Any]) -> None:
    root = tk.Tk()
    control = make(root)
    control.on_close = root.destroy
    control.close()


def test_a_toggle_and_a_stepper_may_close_the_application(monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: errors.append(error))
    root = tk.Tk()
    toggle = press.IconButton(root, "star", toggle=True)
    toggle.on_change = lambda *_value: root.destroy()
    toggle.invoke()
    root = tk.Tk()
    stepper = slider.NumberStepper(root, value=5)
    stepper.pack()
    root.update()
    stepper.on_change = lambda *_value: root.destroy()
    at = {"x": stepper.winfo_width() - 8, "y": stepper.winfo_height() // 2}
    stepper.event_generate("<Motion>", **at)
    stepper.event_generate("<ButtonPress-1>", **at)
    with contextlib.suppress(tk.TclError):  # the press closed it
        stepper.event_generate("<ButtonRelease-1>", **at)
        root.destroy()
    assert errors == []


def test_an_application_with_destroyed_controls_closes_cleanly(capfd: pytest.CaptureFixture[str]) -> None:
    root, other = tk.Tk(), tk.Tk()
    buttons.Switch(root, text="Wi-Fi").destroy()
    root.update()
    frame = scroll.ScrollFrame(root)
    frame.pack()
    frame.bars._schedule()
    root.destroy()
    other.update()
    other.destroy()
    assert capfd.readouterr().err == ""


# -- drawers, palette and cards ---------------------------------------------------------------------------------------------


def test_closing_a_drawer_with_a_click_leaves_the_programs_own_handlers_running(window: tk.Tk) -> None:
    drawer = navigation.Drawer(window, animated=False)
    toggle = press.Button(window, "Details", drawer.toggle)
    toggle.pack(anchor="w")
    drawer.open()
    window.update()
    heard: list[str] = []
    window.bind("<ButtonRelease-1>", lambda _event: heard.append("program"), add="+")
    click(toggle)
    assert not drawer.is_open and heard == ["program"]


def test_escape_and_clicks_reach_only_the_drawer_on_top(window: tk.Tk) -> None:
    field = tk.Entry(window)
    field.pack()
    window.focus_force()
    field.focus_force()
    window.update()
    low, high = navigation.Drawer(window, title="low", animated=False), navigation.Drawer(window, side="left", size=200, title="high", animated=False)
    low.open()
    window.update()  # Tk gives the keyboard to a widget once it shows
    high.open()
    window.update()
    high.close_button.event_generate("<Escape>")
    window.update()
    assert low.is_open and not high.is_open and window.focus_get() is low.close_button
    high.open()
    window.update()
    click(low.body)
    assert low.is_open and not high.is_open
    low.close_button.event_generate("<Escape>")
    window.update()
    assert not low.is_open and window.focus_get() is field


def test_the_keyboard_does_not_go_back_to_a_hidden_widget(window: tk.Tk) -> None:
    field = tk.Entry(window)
    field.pack()
    window.update()
    field.focus_force()
    drawer = navigation.Drawer(window, animated=False)
    drawer.open()
    field.pack_forget()
    window.update()
    drawer.close()
    window.update()
    assert window.focus_get() is window


def test_a_command_chosen_with_the_mouse_leaves_the_drawer_open(window: tk.Tk) -> None:
    ran: list[int] = []
    palette = navigation.CommandPalette(window, [navigation.Command("Save", lambda: ran.append(1))])
    drawer = navigation.Drawer(window, animated=False)
    window.focus_force()
    drawer.open()
    window.update()
    palette.open()
    window.update()
    click(palette.list, 40, palette.list.lines[0][0] + 8)
    assert ran == [1] and not palette.is_open and drawer.is_open and window.focus_get() is drawer.close_button


def test_escape_in_the_palette_leaves_the_drawer_open(window: tk.Tk) -> None:
    palette = navigation.CommandPalette(window, [navigation.Command("Save", lambda: None)])
    drawer = navigation.Drawer(window, animated=False)
    window.focus_force()
    drawer.open()
    window.update()
    palette.open()
    window.update()
    palette.entry.event_generate("<Escape>")
    window.update()
    assert not palette.is_open and drawer.is_open


def test_the_palette_finds_letters_that_fold_into_two() -> None:
    assert navigation.fuzzy("straße", "Straße öffnen")[1] == [0, 1, 2, 3, 4, 5]  # type: ignore[index]
    assert navigation.fuzzy("strasse", "Straße")[1] == [0, 1, 2, 3, 4, 5]  # type: ignore[index]
    assert navigation.fuzzy("sx", "Straße") is None


def test_a_sidebar_may_be_destroyed_by_its_own_change(window: tk.Tk) -> None:
    side = navigation.Sidebar(window, [navigation.NavItem("home", "Home"), navigation.NavItem("out", "Log out")], value="home")
    side.pack(side="left", fill="y")
    window.update()
    chosen: list[str] = []
    side.on_change = lambda *_value: side.destroy()
    side.on_select = chosen.append
    side._select("out")
    assert chosen == ["out"]


def test_a_toolbar_lets_its_destroyed_buttons_go(window: tk.Tk) -> None:
    bar = navigation.Toolbar(window)
    bar.pack(fill="x")
    for _ in range(20):
        bar.add_button("plus", tooltip="Add").destroy()
    window.update()
    gc.collect()
    assert sum(isinstance(item, navigation._ToolButton) for item in gc.get_objects()) == 1  # the three dots


def test_an_open_menu_repaints_what_is_behind_its_corners(window: tk.Tk) -> None:
    menu = navigation.PopupMenu(window, [navigation.MenuItem("Copy")])
    menu.open_at(window.winfo_rootx() + 40, window.winfo_rooty() + 40)
    window.update()
    before = [area[-1] for area in menu._levels[0][1].areas]
    theme.get(window).set_mode("dark")
    window.update()
    after = [area[-1] for area in menu._levels[0][1].areas]
    menu.close()
    assert before and after != before


def test_a_clickable_card_in_another_one_takes_the_click(window: tk.Tk) -> None:
    ran: list[str] = []
    outer = cards.Card(window, "outer", clickable=True)
    outer.pack(fill="both", expand=True)
    inner = cards.Card(outer.body, "inner", clickable=True)
    inner.pack(fill="both", expand=True)
    outer.on_click, inner.on_click = lambda: ran.append("outer"), lambda: ran.append("inner")
    window.update()
    click(inner, 40, 40)
    assert ran == ["inner"]


# -- values ------------------------------------------------------------------------------------------------------------


def test_the_mark_of_a_file_stays_on_that_file(window: tk.Tk, tmp_path: Path) -> None:
    paths = [str(tmp_path / name) for name in ("a", "b", "c")]
    for path in paths:
        Path(path).write_text("x")
    drop = filedrop.FileDrop(window)
    drop.value = [*paths, paths[0]]
    assert drop.value == paths  # each file once
    drop._mark(1), drop._mark(1)
    drop.remove(paths[0])
    drop._remove_marked()
    assert drop.value == [paths[2]]
    with pytest.raises(ValueError, match="paths"):
        drop.add(paths[0])


def test_a_whole_number_variable_is_refused_for_a_step_with_a_fraction(window: tk.Tk) -> None:
    with pytest.raises(ValueError, match="IntVar"):
        slider.Slider(window, 0, 1, step=0.5, variable=tk.IntVar(window))
    slider.Slider(window, 0, 10, variable=tk.IntVar(window))


def test_a_trend_may_be_a_generator(window: tk.Tk) -> None:
    assert list(cards.StatCard(window, "Sales", 5, trend=(n * n for n in range(4))).face.trend) == [0, 1, 4, 9]
