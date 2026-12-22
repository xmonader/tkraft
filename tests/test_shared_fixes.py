"""Defects of shared parts that showed when they were used together."""

from __future__ import annotations

import tkinter as tk

import pytest

from tkraft import look, navigation, search, theme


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
