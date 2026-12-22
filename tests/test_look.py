"""Shared view helpers: colours, check box pictures and the drop-down window."""

from __future__ import annotations

import tkinter as tk

import pytest

from tkraft import look


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("400x300+0+0")
    tk_root.update()
    return tk_root


def test_colours_come_from_the_override_then_the_style(screen: tk.Tk) -> None:
    stock = look.colours(screen)
    assert set(stock) == set(look.TOKENS) and all(value.startswith("#") for value in stock.values())
    chosen = look.colours(screen, {"surface": "#101010", "accent": "#ff0000", "bogus": "#000000"})
    assert chosen["surface"] == "#101010" and chosen["accent"] == "#ff0000" and "bogus" not in chosen
    assert chosen["text"] == stock["text"]


def test_check_pictures_have_three_distinct_states(screen: tk.Tk) -> None:
    palette = look.colours(screen, {"surface": "#ffffff", "accent": "#0050ff", "border": "#888888", "accent_text": "#ffffff"})
    images = look.check_images(screen, palette)
    assert set(images) == {"off", "on", "mixed"}
    size = images["off"].width()
    assert size >= 13 and images["on"].width() == size
    centre = size // 2
    assert images["off"].get(centre, centre)[:3] == (255, 255, 255)
    assert images["on"].get(2, centre)[:3] == (0, 80, 255)  # a filled box
    assert images["off"].get(2, centre)[:3] == (255, 255, 255)
    assert min(images["mixed"].get(centre, centre)[:3]) > 230  # the bar of a mixed box; its edge is smoothed when the size is even
    assert images["mixed"].get(centre, 3)[:3] == (0, 80, 255)


def test_a_popup_leaves_other_bindings_on_the_window_alone(screen: tk.Tk) -> None:
    seen: list[str] = []
    screen.bind("<ButtonPress>", lambda _e: seen.append("app"), add="+")
    button = tk.Button(screen, text="owner")
    button.pack()
    other = tk.Button(screen, text="other")
    other.pack()
    screen.update()
    for _ in range(3):
        popup = look.Popup(button)
        tk.Label(popup, text="inside").pack()
        popup.show()
        screen.update()
        assert popup.is_open
        other.event_generate("<ButtonPress-1>")
        assert not popup.is_open
    seen.clear()
    other.event_generate("<ButtonPress-1>")
    assert seen == ["app"]  # still bound, and bound once


def test_a_popup_stays_open_for_clicks_inside_and_closes_on_escape_and_on_the_window_moving(screen: tk.Tk) -> None:
    button = tk.Button(screen, text="owner")
    button.pack()
    screen.update()
    closed: list[int] = []
    popup = look.Popup(button, on_close=lambda: closed.append(1))
    inner = tk.Label(popup, text="inside")
    inner.pack()
    popup.show()
    screen.update()
    inner.event_generate("<ButtonPress-1>")
    button.event_generate("<ButtonPress-1>")
    assert popup.is_open and closed == []
    inner.focus_force()
    screen.update()
    inner.event_generate("<KeyPress>", keysym="Escape")
    assert not popup.is_open and closed == [1]
    again = look.Popup(button)
    tk.Label(again, text="x").pack()
    again.show()
    screen.update()
    screen.geometry("420x300+10+10")
    screen.update()
    assert not again.is_open
    again.close()  # closing twice is harmless


def test_a_popup_is_placed_under_its_owner_and_above_when_the_screen_ends(screen: tk.Tk) -> None:
    button = tk.Button(screen, text="owner")
    button.pack()
    screen.update()
    popup = look.Popup(button)
    tk.Frame(popup, width=50, height=40).pack()
    popup.show(width=120)
    screen.update()
    assert popup.winfo_rooty() == button.winfo_rooty() + button.winfo_height() and popup.winfo_width() == 120
    popup.close()
    button.place(x=0, y=screen.winfo_screenheight() - 30)
    screen.update()
    up = look.Popup(button)
    tk.Frame(up, width=50, height=100).pack()
    up.show()
    screen.update()
    assert up.winfo_rooty() + 100 <= button.winfo_rooty() + 1
    up.close()
