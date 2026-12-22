"""Card, StatCard, EmptyState and Timeline: clicks, colours, sizes and refused arguments."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

import pytest

from test_controls_buttons import click, key, settle
from tkraft import cards, look, press, theme


def pack(root: tk.Tk, widget: Any, **options: Any) -> Any:
    root.deiconify()
    root.geometry("600x500+0+0")
    widget.pack(**options)
    root.update()
    return widget


def texts(canvas: tk.Canvas) -> list[str]:
    return [canvas.itemcget(item, "text") for item in canvas.find_all() if canvas.type(item) == "text"]


def test_the_body_and_what_stands_in_it_have_the_card_colour_in_both_modes(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    card = pack(tk_root, cards.Card(tk_root, "Team", "People", footer=True), fill="x")
    button = press.Button(card.body, "Save", kind="ghost")
    button.pack()
    for mode in ("light", "dark"):
        attached.set_mode(mode)
        settle(tk_root, lambda: str(button.cget("background")) == attached.colour("surface"))


def test_the_header_shows_only_when_it_has_something(tk_root: tk.Tk) -> None:
    card = pack(tk_root, cards.Card(tk_root))
    assert not card.header.winfo_ismapped()
    card.title = "Team"
    tk_root.update()
    assert card.header.winfo_ismapped() and card.title == "Team"
    card.title = ""
    tk_root.update()
    assert not card.header.winfo_ismapped()
    press.Button(card.actions, "New").pack()
    tk_root.update()
    assert card.header.winfo_ismapped()


def test_a_click_on_the_card_or_a_label_in_it_runs_on_click_and_one_on_a_button_does_not(tk_root: tk.Tk) -> None:
    theme.attach(tk_root)
    card = pack(tk_root, cards.Card(tk_root, "Report", clickable=True))
    runs: list[str] = []
    card.on_click = lambda: runs.append("card")
    inner = press.Button(card.body, "Share", lambda: runs.append("button"))
    inner.pack()
    tk_root.update()
    click(card._title, 5, 5)
    assert runs == ["card"]
    click(inner, 5, 5)
    assert runs == ["card", "button"]
    key(card, "space")
    key(card, "Return")
    assert runs == ["card", "button", "card", "card"]
    key(inner, "space")
    assert runs[4:] == ["button"]


def test_a_disabled_card_ignores_the_user_and_leaves_the_tab_order(tk_root: tk.Tk) -> None:
    card = pack(tk_root, cards.Card(tk_root, "Report", clickable=True))
    runs: list[int] = []
    card.on_click = lambda: runs.append(1)
    card.state(["disabled"])
    click(card._title, 5, 5)
    key(card, "space")
    assert runs == [] and str(card.cget("takefocus")) == "0"
    card.state(["!disabled"])
    click(card._title, 5, 5)
    assert runs == [1]


def test_a_destroyed_card_leaves_no_binding_on_the_window(tk_root: tk.Tk) -> None:
    before = tk_root.bind("<ButtonRelease-1>")
    card = cards.Card(tk_root, clickable=True)
    assert tk_root.bind("<ButtonRelease-1>") != before
    card.destroy()
    assert tk_root.bind("<ButtonRelease-1>").strip() == before.strip()


def test_a_card_refuses_a_bad_padding(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="padding must be"):
        cards.Card(tk_root, padding=-1)


@pytest.mark.parametrize(("delta", "text", "colour"), [
    (12.4, "12.4%", "success"), (-3, "3%", "danger"), (0, "0%", "text_muted"), ("-38 users", "38 users", "danger"), ("+2 today", "2 today", "success")])
def test_the_delta_has_the_colour_of_its_direction(tk_root: tk.Tk, delta: Any, text: str, colour: str) -> None:
    theme.attach(tk_root)
    card = pack(tk_root, cards.StatCard(tk_root, "Revenue", 48200, delta, [1, 2, 3], "chart"))
    face = card.face
    item = next(item for item in face.find_all() if face.type(item) == "text" and face.itemcget(item, "text") == text)
    assert face.itemcget(item, "fill") == look.colours(face)[colour]


def test_a_stat_card_changes_what_it_shows(tk_root: tk.Tk) -> None:
    card = pack(tk_root, cards.StatCard(tk_root, "Orders", 1))
    assert texts(card.face) == ["Orders", "1"]
    card.label, card.value, card.delta, card.trend = "Sales", "20", 5, [1, 2]
    tk_root.update()
    assert texts(card.face) == ["Sales", "20", "5%"] and card.trend == (1.0, 2.0)
    for options, message in (({"delta": float("nan")}, "delta must be"), ({"trend": "12"}, "trend must be"), ({"trend": [1, None]}, "trend must be"), ({"icon": "nope"}, "icon must be")):
        with pytest.raises(ValueError, match=message):
            cards.StatCard(tk_root, "Orders", 1, **options)


def test_the_button_of_an_empty_state_runs_the_command_and_nothing_is_cut_off(tk_root: tk.Tk) -> None:
    runs: list[int] = []
    empty = pack(tk_root, cards.EmptyState(tk_root, "folder", "No projects", "Create one to get started, it takes a minute. " * 3, "New", lambda: runs.append(1)))
    click(empty.button, 10)
    assert runs == [1]
    assert empty.button.winfo_y() + empty.button.winfo_height() <= empty.winfo_height()
    assert empty.bbox("all")[3] <= empty.button.winfo_y()
    empty.configure(state="disabled")
    click(empty.button, 10)
    assert runs == [1]
    with pytest.raises(ValueError, match="command must be"):
        cards.EmptyState(tk_root, command="x")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="icon must be"):
        cards.EmptyState(tk_root, "nope")


def test_a_timeline_takes_dicts_and_tuples_and_grows_with_its_items(tk_root: tk.Tk) -> None:
    line = pack(tk_root, cards.Timeline(tk_root, [{"title": "Deployed", "time": "14:02", "text": "Live.", "status": "success"}, ("Built", "13:58")]), fill="x")
    assert {"Deployed", "14:02", "Live.", "Built", "13:58"} == set(texts(line))
    before = line.winfo_height()
    line.items = [*line.items, ("Asked",)]
    tk_root.update()
    assert line.winfo_height() > before and line.bbox("all")[3] <= line.winfo_height() + 2
    line.items = []
    tk_root.update()
    assert texts(line) == []


@pytest.mark.parametrize("items", ["text", {"title": "x"}, [{"time": "1"}], [{"title": "x", "colour": "red"}], [()], [("x", "", "", "loud")], 3])
def test_a_timeline_refuses_items_it_cannot_show(tk_root: tk.Tk, items: Any) -> None:
    with pytest.raises(ValueError, match="items must|status must"):
        cards.Timeline(tk_root, items)


@pytest.mark.parametrize(("delta", "colour", "arrow"), [(-12, "success", "arrow_down"), (12, "danger", "arrow_up"), (0, "text_muted", "")])
def test_lower_is_better_swaps_the_colours_and_keeps_the_arrow(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch, delta: int, colour: str, arrow: str) -> None:
    attached = theme.attach(tk_root)
    icons: list[tuple[str, str]] = []
    trends: list[str] = []
    monkeypatch.setattr(cards._StatFace, "picture", lambda _self, name, _x, _y, _size, ink: icons.append((name, ink)))
    monkeypatch.setattr(cards, "draw_series", lambda *arguments: trends.append(arguments[-1]))
    card = pack(tk_root, cards.StatCard(tk_root, "Refunds", 9, delta, [3, 2, 1], lower_is_better=True))
    wanted = attached.colour(colour)
    assert icons[-1:] == ([(arrow, wanted)] if arrow else [])
    assert trends[-1] == (wanted if delta else attached.colour("accent"))
    if delta:
        card.lower_is_better = False
        tk_root.update()
        assert icons[-1] == (arrow, attached.colour("danger" if delta < 0 else "success"))


def test_a_narrow_timeline_puts_the_times_under_the_titles(tk_root: tk.Tk) -> None:
    line = cards.Timeline(tk_root, [("Order 1284 was paid", "2 minutes ago", "By card."), ("Built", "13:58")])
    tk_root.deiconify()
    tk_root.geometry("210x300")
    line.pack(fill="x")
    tk_root.update()
    place = {line.itemcget(item, "text"): line.bbox(item) for item in line.find_all() if line.type(item) == "text"}
    assert set(place) == {"Order 1284 was paid", "2 minutes ago", "By card.", "Built", "13:58"}
    order = [place[text] for text in ("Order 1284 was paid", "2 minutes ago", "By card.", "Built", "13:58")]
    assert all(above[3] <= below[1] + 2 for above, below in zip(order, order[1:]))
    assert order[-1][3] <= line.winfo_height() + 2
    tk_root.geometry("500x300")
    settle(tk_root, lambda: line.winfo_width() == 500 and line._stacked(500) is False)


def test_the_titles_of_a_disabled_card_are_grey_on_the_card_colour_in_both_modes(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    card = pack(tk_root, cards.Card(tk_root, "Report", clickable=True))
    card.state(["disabled"])
    for mode in ("light", "dark"):
        attached.set_mode(mode)
        settle(tk_root, lambda: str(card._title.cget("foreground")) == attached.colour("text_disabled"))
        style = ttk.Style(tk_root)
        assert style.lookup("Title.TLabel", "background", card._title.state()) == attached.colour("surface")
    card.state(["!disabled"])
    assert str(card._title.cget("foreground")) == ""
