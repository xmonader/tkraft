"""Panels, bars and tabs in the classic styles: what stands on a grey panel agrees with it, also after the style changed."""

from __future__ import annotations

import datetime
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import pytest

from tkraft import agenda, cards, docking, gantt, panes, theme, window

GREY = "#d8d8d8"
STYLES = ("beos", "win95", "modern")


def errors_of(root: tk.Tk) -> list[str]:
    found: list[str] = []
    root.report_callback_exception = lambda _kind, error, _trace: found.append(repr(error))  # type: ignore[method-assign]
    return found


def every(widget: tk.Misc) -> list[tk.Misc]:
    return [widget, *(inner for child in widget.winfo_children() for inner in every(child))]


def shown(picture: tk.PhotoImage, x: int, y: int) -> int:
    return int(picture.get(x, y)[0])


@pytest.mark.parametrize("kind", ["TCheckbutton", "TRadiobutton", "TLabel", "TFrame"])
def test_every_surface_style_has_the_colour_of_the_panel(tk_root: tk.Tk, kind: str) -> None:
    kit = theme.attach(tk_root, {"mode": "light"})
    for style in STYLES:
        kit.set_style(style)
        assert str(ttk.Style(tk_root).lookup(f"Surface.{kind}", "background")) == kit.colour("ground"), style


def test_ground_is_a_colour_token_that_follows_the_style(tk_root: tk.Tk) -> None:
    kit = theme.attach(tk_root, {"mode": "light"})
    label = tk.Label(tk_root)
    kit.bind(label, background="ground")
    for style in STYLES:
        kit.set_style(style)
        tk_root.update()
        assert str(label.cget("background")) == (GREY if style == "beos" else kit.colour("surface")), style


def test_what_follows_a_menu_bar_in_a_panel_is_repainted_after_beos(tk_root: tk.Tk) -> None:
    kit = theme.attach(tk_root, {"mode": "light"})
    failed = errors_of(tk_root)
    fold = panes.Collapsible(tk_root, "Files")
    fold.pack()
    bar = window.MenuBar(fold.body)
    bar.add_menu("&File")
    bar.pack(fill="x")
    after = tk.Label(fold.body, text="after the bar")
    after.pack()
    tk_root.update()
    for style in STYLES:
        kit.set_style(style)
        tk_root.update()
        assert str(after.cget("background")) == str(fold.body.cget("background")), style
    assert failed == []


@pytest.mark.parametrize("style", STYLES)
def test_a_program_hears_a_press_on_the_empty_part_of_a_menu_bar(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    tk_root.deiconify()
    tk_root.geometry("400x100+0+0")
    bar = window.MenuBar(tk_root)
    bar.add_menu("&File")
    bar.pack(fill="x")
    tk_root.update()
    heard: list[int] = []
    bar.bind("<Button-3>", lambda event: heard.append(event.x), add="+")
    there = tk_root.winfo_containing(bar.winfo_rootx() + 300, bar.winfo_rooty() + 5)
    assert there is not None
    there.event_generate("<Button-3>", x=300, y=5)
    assert heard == [300]


@pytest.mark.parametrize("kind", ["agenda", "gantt"])  # one at a time: bars on one colour share a ttk style
def test_the_scroll_bars_of_agenda_and_gantt_follow_the_style(tk_root: tk.Tk, kind: str) -> None:
    kit = theme.attach(tk_root, {"mode": "light"})
    tk_root.geometry("400x300")
    tk_root.deiconify()
    day = datetime.date(2026, 12, 1)
    tasks = [gantt.Task(str(n), f"Task {n}", day, day + datetime.timedelta(days=200)) for n in range(40)]
    view = agenda.Agenda(tk_root) if kind == "agenda" else gantt.Gantt(tk_root, tasks)
    view.place(x=0, y=0, width=340, height=280)
    tk_root.update()
    bars = [bar for bar in every(view) if isinstance(bar, ttk.Scrollbar) and bar.winfo_ismapped()]
    assert len(bars) == (1 if kind == "agenda" else 2)
    for style in ("beos", "modern", "win95"):
        kit.set_style(style)
        tk_root.update()
        for bar in bars:
            layout = str(ttk.Style(tk_root).layout(f"{'Vertical' if str(bar.cget('orient')) == 'vertical' else 'Horizontal'}.{bar.cget('style')}"))
            assert ("arrow" in layout) == (style != "modern"), (style, str(bar))


@pytest.mark.parametrize("style", ["win95", "beos"])
def test_a_classic_scroll_bar_keeps_both_arrows_when_it_is_short(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    tk_root.deiconify()
    bar = ttk.Scrollbar(tk_root)
    assert bar.winfo_reqheight() <= 40, "no more than two lines of text"
    bar.place(x=0, y=0, height=44)
    bar.set(0, 0.1)
    tk_root.update()
    parts = [str(bar.identify(5, y)).rpartition(".")[2] for y in range(44)]
    assert parts.count("uparrow") >= 14 and parts.count("downarrow") >= 14 and "thumb" in parts


def test_the_faces_of_beos_are_shaded_the_way_haiku_does_it(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "beos"})
    pictures = theme.get(tk_root)._skin.pictures
    upright, lying = pictures["classic.Vertical.thumb"], pictures["classic.Horizontal.thumb"]
    middle = upright.height() // 2
    assert shown(upright, 3, middle) > shown(upright, upright.width() - 4, middle), "an upright bar is shaded across"
    assert shown(lying, lying.width() // 2, 3) > shown(lying, lying.width() // 2, lying.height() - 4), "a lying one from the top"
    back, chosen = pictures["tab.normal"], pictures["tab.selected"]
    assert shown(back, 24, back.height() // 2) < shown(chosen, 24, chosen.height() // 2) - 10, "the tabs behind are darker"


@pytest.mark.parametrize(("name", "wide_end"), [("uparrow", "low"), ("downarrow", "high")])
def test_the_arrows_point_away_from_the_middle(tk_root: tk.Tk, name: str, wide_end: str) -> None:
    theme.attach(tk_root, {"style": "win95"})
    picture = theme.get(tk_root)._skin.pictures[f"classic.Vertical.{name}"]
    dark = [sum(shown(picture, x, y) == 0 for x in range(3, picture.width() - 3)) for y in range(3, picture.height() - 3)]
    lines = [count for count in dark if count]
    assert lines == sorted(lines, reverse=wide_end == "high") and lines[0] != lines[-1]


def test_a_docked_panel_and_a_card_to_press_are_grey_in_beos(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "beos"})
    area = docking.DockArea(tk_root)
    area.pack(fill="both", expand=True)
    panel = area.add("output", "Output", side="bottom")
    card = cards.Card(tk_root, title="Order", clickable=True)
    card.pack()
    tk_root.update()
    assert str(panel.body.cget("background")) == GREY
    picture = theme.get(tk_root)._skin.pictures["click.Card.normal"]
    assert picture.get(picture.width() // 2, picture.height() // 2) == (0xD8, 0xD8, 0xD8)


def test_no_example_paints_a_panel_with_the_colour_of_a_field() -> None:
    text = (Path(__file__).resolve().parents[1] / "examples" / "todo.py").read_text(encoding="utf-8")
    assert 'colours["surface"]' not in text and "look.ground(" in text
