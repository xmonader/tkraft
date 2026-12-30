"""Sunburst: the segments, going into a group and back, the keys, the tip, the styles and awkward items."""

from __future__ import annotations

import math
import tkinter as tk
from typing import Any

import pytest

from tkraft import theme, treemap
from tkraft.sunburst import Sunburst, arcs

DISK = [{"name": "src", "children": [{"name": "ctl", "value": 1}, {"name": "look", "value": 3}]}, {"name": "docs", "value": 4}]


def show(root: tk.Tk, data: Any = DISK, style: str = "", mode: str = "light", **options: Any) -> Sunburst:
    if style:
        theme.attach(root, {"contrast": "high"} if style == "contrast" else {"style": style, "mode": mode})
    root.deiconify()
    view = Sunburst(root, data, title="Project", width=360, height=380, **options)
    view.pack()
    root.update()
    view.focus_force()
    root.update()
    return view


def key(view: Sunburst, name: str) -> None:
    view.event_generate(f"<KeyPress-{name}>")
    view.update()


def click(view: Sunburst, place: tuple[int, int]) -> None:
    view.event_generate("<Motion>", x=place[0], y=place[1])
    view.event_generate("<Button-1>", x=place[0], y=place[1])
    view.update()


def at(view: Sunburst, *path: str) -> tuple[int, int]:
    place = view.point_of(path)
    assert place is not None
    return place


def centre(view: Sunburst) -> tuple[int, int]:
    return view.winfo_width() // 2, round(view.px(32) + (view.winfo_height() - view.px(32)) / 2)


def test_the_angle_of_a_segment_is_its_share_and_children_lie_within_their_group() -> None:
    found = {arc.path: arc for arc in arcs(treemap.items(DISK))}
    assert found[("src",)].end - found[("src",)].start == pytest.approx(math.pi)
    assert found[("docs",)].start == pytest.approx(math.pi) and found[("docs",)].end == pytest.approx(2 * math.pi)
    look, ctl = found[("src", "look")], found[("src", "ctl")]
    assert (ctl.level, ctl.start, ctl.end) == (2, 0, pytest.approx(math.pi / 4)) and look.end == pytest.approx(math.pi)
    assert [arc.path for arc in arcs(treemap.items(DISK), depth=1)] == [("src",), ("docs",)]
    thin = treemap.items([{"name": "a", "value": 1000}, {"name": "b", "value": 1}, {"name": "c", "value": 0}])
    assert [arc.path for arc in arcs(thin, least=0.1)] == [("a",)]


def test_every_segment_is_found_under_its_middle(tk_root: tk.Tk) -> None:
    view = show(tk_root)
    assert view.shown_paths == [("src",), ("docs",), ("src", "ctl"), ("src", "look")]
    for path in view.shown_paths:
        assert view.path_at(*at(view, *path)) == path
    assert view.path_at(*centre(view)) is None and view.path_at(2, 370) is None
    assert {view.itemcget(item, "text") for item in view.find_withtag("centre-text")} == {"Project", "8"}


def test_a_click_goes_into_a_group_and_the_centre_and_the_trail_lead_back(tk_root: tk.Tk) -> None:
    zooms: list[tuple[str, ...]] = []
    changes: list[tuple[str, ...]] = []
    view = show(tk_root, on_zoom=zooms.append, on_change=changes.append)
    click(view, at(view, "src"))
    assert view.zoom == ("src",) and view.shown_paths == [("src", "ctl"), ("src", "look")] and view.trail.path == ["Project", "src"]
    click(view, at(view, "src", "look"))
    assert view.value == ("src", "look") and view.zoom == ("src",)
    click(view, centre(view))
    assert view.zoom == () and view.value == ("src",)
    view.zoom_to(("src",))
    tk_root.update()
    view.trail.select(0)
    tk_root.update()
    assert view.zoom == () and zooms == [("src",), (), ("src",), ()]
    assert changes == [("src", "look"), ("src",), (), ("src",)]
    click(view, at(view, "docs"))
    assert view.value == ("docs",) and view.zoom == ()


def test_the_keys_move_round_in_and_out(tk_root: tk.Tk) -> None:
    view = show(tk_root)
    seen = []
    for name in ("Right", "Right", "Right", "Left", "End", "Home", "Down", "Right", "Up"):
        key(view, name)
        seen.append(view.value)
    assert seen == [("src",), ("docs",), ("src",), ("docs",), ("docs",), ("src",), ("src", "ctl"), ("src", "look"), ("src",)]
    key(view, "Return")
    assert view.zoom == ("src",) and view.value == ("src", "ctl")
    key(view, "BackSpace")
    assert view.zoom == () and view.value == ("src",)
    key(view, "Escape")
    assert view.value == ()


def test_choosing_from_code_zooms_to_what_is_beyond_the_rings_or_too_thin(tk_root: tk.Tk) -> None:
    deep = [{"name": "a", "children": [{"name": "b", "children": [{"name": "c", "value": 1}]}]},
            {"name": "big", "children": [{"name": "x", "value": 10000}, {"name": "tiny", "value": 1}]}]
    view = show(tk_root, deep, depth=1)
    view.value = ("a", "b", "c")
    assert view.zoom == ("a", "b") and view.value == ("a", "b", "c")
    view.depth = 3
    view.value = ("big", "tiny")
    assert view.zoom == ("big",)
    with pytest.raises(ValueError, match="names nothing"):
        view.value = ("nothing",)
    with pytest.raises(ValueError, match="sequence of names"):
        view.value = "a"
    with pytest.raises(ValueError, match="group"):
        view.zoom_to(("big", "x"))
    with pytest.raises(ValueError, match="depth"):
        view.depth = 0


def test_tip_and_description(tk_root: tk.Tk) -> None:
    view = show(tk_root, format=lambda value: f"{value:g} kB")
    x, y = at(view, "src", "ctl")
    view.event_generate("<Motion>", x=x, y=y)
    assert view.hovered == ("src", "ctl") and view.status == "src \u203a ctl: 1 kB (25.0% of src)"
    view.tip.show()
    assert view.tip._tip is not None
    view.event_generate("<Leave>")
    assert view.hovered is None and view.tip._tip is None
    assert view.describe(("docs",)) == "docs: 4 kB (50.0% of Project)" and view.describe(("no",)) == ""


def test_new_items_keep_what_they_still_have_and_nothing_says_no_data(tk_root: tk.Tk) -> None:
    view = show(tk_root)
    view.zoom_to(("src",))
    view.value = ("src", "look")
    view.items = [{"name": "src", "children": [{"name": "look", "value": 2}]}]
    assert view.zoom == ("src",) and view.value == ("src", "look")
    view.items = []
    tk_root.update()
    assert view.zoom == () and view.value == () and view.shown_paths == []
    assert [view.itemcget(item, "text") for item in view.find_withtag("empty")] == ["No data"]
    for name in ("Right", "Return", "BackSpace"):
        key(view, name)
    view.items = [{"name": "z", "value": 0}]
    tk_root.update()
    assert view.shown_paths == []
    with pytest.raises(ValueError, match="twice"):
        view.items = [{"name": "a", "value": 1}, {"name": "a", "value": 2}]
    with pytest.raises(TypeError):
        view.items = None


def test_thousands_of_items_are_drawn_and_names_stay_inside_their_segments(tk_root: tk.Tk) -> None:
    many = [{"name": f"group {number}", "children": [{"name": f"leaf {leaf}", "value": 1} for leaf in range(50)]} for number in range(40)]
    view = show(tk_root, many)
    assert len(view.shown_paths) == 40  # the leaves are thinner than a pixel and a half
    view.zoom_to(("group 0",))
    assert len(view.shown_paths) == 50
    view.zoom_to(())
    view.items = many[:8]
    tk_root.update()
    assert len(view.shown_paths) == 8 + 8 * 50
    for item in view.find_withtag("name"):
        x, y = view.coords(item)
        assert view.path_at(x, y) is not None


@pytest.mark.parametrize("style", ["modern", "win95", "beos", "contrast"])
@pytest.mark.parametrize("mode", ["light", "dark"])
def test_every_style_draws_the_rings_focus_and_choice(tk_root: tk.Tk, style: str, mode: str) -> None:
    view = show(tk_root, style=style, mode=mode)
    view.value = ("docs",)
    tk_root.update()
    assert view.find_withtag("chosen") and view.find_withtag("ring") and view.find_withtag("wheel")


def test_disabled_ignores_everything_and_destroy_leaves_nothing(tk_root: tk.Tk) -> None:
    view = show(tk_root, state="disabled")
    click(view, at(view, "src"))
    key(view, "Right")
    assert view.zoom == () and view.value == () and view.cget("state") == "disabled" and int(view["takefocus"]) == 0
    view.configure(state="normal")
    click(view, at(view, "src"))
    assert view.zoom == ("src",)
    view.destroy()
    tk_root.update()
    assert not tk_root.tk.splitlist(tk_root.tk.call("after", "info"))


def test_a_handler_may_close_the_widget(tk_root: tk.Tk) -> None:
    view = show(tk_root)
    view.on_zoom = lambda _path: view.destroy()
    click(view, at(view, "src"))
    assert not view.winfo_exists()
