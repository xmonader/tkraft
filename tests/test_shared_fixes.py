"""Defects of shared parts that showed when they were used together."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from tkraft import buttons, grid, indicators, look, navigation, panes, search, sliders, theme, tree


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    theme.attach(tk_root, {"mode": "light"})
    tk_root.geometry("700x500+0+0")
    tk_root.deiconify()
    tk_root.update()
    tk_root.focus_force()
    return tk_root


def test_a_drop_down_closes_on_a_click_elsewhere_while_a_drawer_is_open(window: tk.Tk) -> None:
    owner = tk.Label(window, text="owner")
    owner.pack()
    drawer = navigation.Drawer(window, title="Details", animated=False)
    drawer.open()
    popup = look.Popup(owner)
    popup.show()
    window.update()
    drawer.panel.event_generate("<ButtonPress-1>", x=5, y=5)
    window.update()
    assert popup._closed and drawer.is_open


def test_only_the_main_button_closes_a_drawer(window: tk.Tk) -> None:
    drawer = navigation.Drawer(window, title="Details", animated=False)
    drawer.open()
    window.update()
    for button, open_after in ((3, True), (1, False)):
        window.event_generate(f"<ButtonPress-{button}>", x=5, y=5)
        window.event_generate(f"<ButtonRelease-{button}>", x=5, y=5)
        window.update()
        assert drawer.is_open is open_after


def test_escape_in_an_empty_search_box_reaches_the_window(window: tk.Tk) -> None:
    box = search.SearchBox(window)
    box.pack()
    heard: list[str] = []
    window.bind("<Escape>", lambda _event: heard.append(box.value))
    window.update()
    box.value = "ada"
    box.entry.focus_force()
    box.entry.event_generate("<Escape>")
    assert box.value == "" and heard == []
    box.entry.event_generate("<Escape>")
    assert heard == [""]


@pytest.mark.parametrize("make", [grid.DataGrid, tree.DataTree, tree.CheckedList])
def test_rows_inside_a_panel_can_go_without_an_outline_of_their_own(window: tk.Tk, make: Any) -> None:
    border = look.colours(window)["border"]
    for outlined in (True, False):
        view = make(window, outlined=outlined)
        view.pack(fill="both", expand=True)
        window.update()
        drawn = {str(view._backing.itemcget(item, "fill")) for item in view._backing.find_all() if view._backing.type(item) == "rectangle"}
        assert (border in drawn) is outlined
        view.destroy()


@pytest.mark.parametrize("make", [buttons.Switch, buttons.LinkLabel, indicators.Led, indicators.BusySpinner, sliders.RangeSlider, sliders.Rating, sliders.Dial])
def test_a_drawn_control_is_twice_as_high_at_double_density(window: tk.Tk, make: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    before = int(make(window).cget("height"))
    monkeypatch.setattr(theme.get(window), "scale", 2 * theme.get(window).scale)
    assert abs(int(make(window).cget("height")) - 2 * before) <= 1


def test_a_vertical_slider_is_twice_as_wide_at_double_density(window: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    before = int(sliders.RangeSlider(window, orient="vertical").cget("width"))
    monkeypatch.setattr(theme.get(window), "scale", 2 * theme.get(window).scale)
    assert abs(int(sliders.RangeSlider(window, orient="vertical").cget("width")) - 2 * before) <= 1


def test_components_made_before_the_theme_follow_it(tk_root: tk.Tk) -> None:
    switch, field, gone = buttons.Switch(tk_root, text="Wi-Fi"), search.SearchBox(tk_root), buttons.Switch(tk_root)
    drawn: list[str] = []
    look.follow(switch, lambda: drawn.append(look.colours(switch)["surface"]))
    waiting = list(getattr(tk_root, "_tkrad_waiting", []))
    gone.destroy()
    left = list(getattr(tk_root, "_tkrad_waiting", []))
    shades = []
    for mode in ("dark", "light"):
        theme.attach(tk_root, {"mode": mode}).set_mode(mode)
        tk_root.update()
        shades.append(look.colours(tk_root)["surface"])
        assert drawn and drawn[-1] == shades[-1] and field.entry.cget("background") == shades[-1]
    assert shades[0] != shades[1] and len(left) < len(waiting), "a destroyed widget does not wait"
    assert not hasattr(tk_root, "_tkrad_waiting")


@pytest.mark.parametrize("measure", [
    lambda window: search.TagInput(window).winfo_reqheight(),
    lambda window: search.TagInput(window).winfo_reqwidth(),
    lambda window: panes.Collapsible(window, "Details").header.winfo_reqheight(),
], ids=["tags, height", "tags, width", "fold-out title"])
def test_a_container_grows_with_the_density_of_the_display(window: tk.Tk, measure: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    before = measure(window)
    monkeypatch.setattr(theme.get(window), "scale", 2 * theme.get(window).scale)
    assert abs(measure(window) - 2 * before) <= 2
