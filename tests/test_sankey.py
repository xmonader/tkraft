"""Sankey: columns and order, circles and bad links, hover, keys, the styles and large data."""

from __future__ import annotations

import itertools
import random
import tkinter as tk
from typing import Any

import pytest

from tkraft import theme
from tkraft.sankey import MAX_LINKS, Sankey, crossings, layout, links

FLOWS = [("Coal", "Power", 25), ("Gas", "Power", 40), ("Gas", "Heat", 10), ("Power", "Homes", 30), ("Power", "Industry", 35),
         ("Heat", "Homes", 10)]


def show(root: tk.Tk, data: Any = FLOWS, style: str = "", mode: str = "light", **options: Any) -> Sankey:
    if style:
        theme.attach(root, {"contrast": "high"} if style == "contrast" else {"style": style, "mode": mode})
    root.deiconify()
    view = Sankey(root, data, width=520, height=320, **options)
    view.pack()
    root.update()
    view.focus_force()
    root.update()
    return view


def key(view: Sankey, name: str) -> None:
    view.event_generate(f"<KeyPress-{name}>")
    view.update()


def move(view: Sankey, choice: Any, button: bool = False) -> None:
    place = view.point_of(choice)
    assert place is not None
    view.event_generate("<Motion>", x=place[0], y=place[1])
    if button:
        view.event_generate("<Button-1>", x=place[0], y=place[1])
    view.update()


def test_nodes_stand_after_their_sources_and_ends_in_the_last_column() -> None:
    boxes, bands = layout([("a", "b", 1), ("b", "c", 1), ("a", "c", 2), ("a", "end", 1)], 300, 200)
    columns = {box.name: box.column for box in boxes}
    assert columns == {"a": 0, "b": 1, "c": 2, "end": 2}
    long = next(band for band in bands if (band.link.source, band.link.target) == ("a", "c"))
    assert len(long.points) == 4  # it passes through the middle column


def test_heights_are_amounts_and_bands_do_not_overlap_at_their_ends() -> None:
    boxes, bands = layout(FLOWS, 400, 300)
    named = {box.name: box for box in boxes}
    scale = named["Gas"].height / 50
    assert named["Power"].height == pytest.approx(65 * scale) and named["Coal"].height == pytest.approx(25 * scale)
    for box in boxes:
        assert -1e-6 <= box.y and box.y + box.height <= 300 + 1e-6
    for column in {box.column for box in boxes}:
        stack = sorted((box for box in boxes if box.column == column), key=lambda box: box.y)
        assert all(upper.y + upper.height <= lower.y + 1e-6 for upper, lower in zip(stack, stack[1:]))
    leaving = sorted((band.points[0][1], band.thick) for band in bands if band.link.source == "Power")
    assert leaving[0][0] == pytest.approx(named["Power"].y) and leaving[1][0] == pytest.approx(leaving[0][0] + leaving[0][1])


def test_the_order_in_the_columns_removes_crossings() -> None:
    assert crossings("ab", "xy", [("a", "y"), ("b", "x")]) == 1 and crossings("ab", "xy", [("a", "x"), ("b", "y")]) == 0
    data = [("a", "y", 1), ("b", "x", 1), ("c", "x", 1), ("a", "z", 1)]  # in the order of the names, a -> z crosses two bands
    boxes, _bands = layout(data, 300, 400)
    place = {box.name: box.y for box in boxes}
    wrong = [(a, b) for a, b in itertools.combinations(data, 2) if (place[a[0]] - place[b[0]]) * (place[a[1]] - place[b[1]]) < 0]
    assert not wrong


def test_links_are_added_up_and_zero_is_left_out() -> None:
    made = links([("a", "b", 1), {"source": "a", "target": "b", "value": 2}, ("a", "c", 0)])
    assert [(link.source, link.target, link.value) for link in made] == [("a", "b", 3)]


@pytest.mark.parametrize(("data", "said"), [
    ([("a", "b", 1), ("b", "c", 1), ("c", "a", 1)], "a -> b -> c -> a"), ([("a", "a", 1)], "a -> a"),
    ([("x", "a", 1), ("a", "b", 1), ("b", "a", 1), ("b", "y", 1)], "circle"),
    ([("a", "b", -1)], "value"), ([("a", "b", float("nan"))], "value"), ([("a", "b", float("inf"))], "value"), ([("a", "b", True)], "value"),
    ([("a", "", 1)], "names"), ([("a", None, 1)], "names"), ([("a", "b")], "source, target, value"), ([{"source": "a"}], "needs"),
    ("abc", "list of links"), ([("a", f"b{number}", 1) for number in range(MAX_LINKS + 1)], "at most"),
])
def test_what_cannot_be_drawn_is_refused(data: Any, said: str) -> None:
    with pytest.raises(ValueError, match=said):
        links(data)


def test_the_pointer_lights_the_flows_of_a_node_and_one_flow(tk_root: tk.Tk) -> None:
    view = show(tk_root, format=lambda value: f"{value:g} TWh")
    assert not view.find_withtag("layer:select")
    move(view, "Power")
    assert view.hovered == "Power" and view.status == "Power: in 65 TWh, out 65 TWh"
    assert len([item for item in view.find_withtag("layer:select") if "band" in view.gettags(item)]) == 4
    move(view, ("Gas", "Heat"))
    assert view.hovered == ("Gas", "Heat") and view.status == "Gas \u2192 Heat: 10 TWh (20% of Gas)"
    assert len([item for item in view.find_withtag("layer:select") if "band" in view.gettags(item)]) == 1
    view.tip.show()
    assert view.tip._tip is not None
    view.event_generate("<Leave>")
    assert view.hovered is None and view.tip._tip is None and not view.find_withtag("layer:select")


def test_every_node_and_link_is_found_where_it_is_and_a_click_chooses(tk_root: tk.Tk) -> None:
    changes: list[Any] = []
    view = show(tk_root, on_change=changes.append)
    for choice in [*view.boxes, *view.bands]:
        assert view.at(*view.point_of(choice)) == choice
    move(view, ("Power", "Homes"), button=True)
    view.event_generate("<Button-1>", x=1, y=1)
    assert changes == [("Power", "Homes"), None]


def test_the_keys_reach_every_node_and_flow(tk_root: tk.Tk) -> None:
    view = show(tk_root)
    key(view, "Down")
    first = view.value
    assert isinstance(first, str) and view.boxes[first].column == 0
    seen = []
    for name in ("End", "Right", "Right"):
        key(view, name)
        seen.append(view.value)
    assert isinstance(seen[1], tuple) and seen[1][0] == seen[0] and seen[2] == seen[1][1]
    view.value = "Power"
    key(view, "Right")
    flows = [view.value]
    key(view, "Down")
    flows.append(view.value)
    assert set(flows) == {("Power", "Homes"), ("Power", "Industry")}
    view.value = "Power"
    key(view, "Left")
    into = [view.value]
    key(view, "Down")
    into.append(view.value)
    assert set(into) == {("Coal", "Power"), ("Gas", "Power")}
    key(view, "Left")
    assert view.value in ("Coal", "Gas")
    key(view, "Escape")
    assert view.value is None
    with pytest.raises(ValueError, match="value"):
        view.value = "Nothing"


def test_new_links_drop_a_choice_that_is_gone_and_a_refused_one_changes_nothing(tk_root: tk.Tk) -> None:
    view = show(tk_root)
    view.value = "Coal"
    with pytest.raises(ValueError, match="circle"):
        view.links = [("a", "b", 1), ("b", "a", 1)]
    assert view.value == "Coal" and len(view.links) == 6
    view.links = [("a", "b", 1)]
    tk_root.update()
    assert view.value is None and list(view.boxes) == ["a", "b"]
    view.links = []
    tk_root.update()
    assert [view.itemcget(item, "text") for item in view.find_withtag("empty")] == ["No data"]
    for name in ("Down", "Right"):
        key(view, name)


def test_many_links_are_laid_out_and_drawn(tk_root: tk.Tk) -> None:
    random.seed(1)
    data = [(f"a{random.randrange(30)}", f"b{random.randrange(30)}", random.randrange(1, 9)) for _number in range(500)]
    view = show(tk_root, data)
    assert len(view.bands) == len(links(data)) > 300
    assert not [item for item in view.find_withtag("band") if view.type(item) == "image"]  # plain polygons


@pytest.mark.parametrize("style", ["modern", "win95", "beos", "contrast"])
@pytest.mark.parametrize("mode", ["light", "dark"])
def test_every_style_draws_bands_focus_and_choice(tk_root: tk.Tk, style: str, mode: str) -> None:
    view = show(tk_root, style=style, mode=mode)
    view.value = "Power"
    assert view.find_withtag("chosen") and view.find_withtag("ring") and view.find_withtag("band")


def test_disabled_ignores_everything_and_destroy_leaves_nothing(tk_root: tk.Tk) -> None:
    view = show(tk_root, state="disabled")
    move(view, "Power", button=True)
    key(view, "Down")
    assert view.value is None and view.hovered is None and int(view["takefocus"]) == 0
    view.destroy()
    tk_root.update()
    assert not tk_root.tk.splitlist(tk_root.tk.call("after", "info"))


def test_a_value_too_small_to_draw_is_left_out_like_zero(tk_root):
    errors = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)
    view = Sankey(tk_root, [("a", "b", 5e-324)])
    view.pack()
    tk_root.update()
    assert view.links == () and not errors
