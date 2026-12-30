"""OrgChart: the layout, folding, pan and zoom, the keys, SVG, awkward items and large trees."""

from __future__ import annotations

import base64
import random
import tkinter as tk
import xml.etree.ElementTree as ET
from typing import Any

import pytest

from tkraft import theme
from tkraft.orgchart import MAX_DEPTH, OrgChart, Person, people, tidy

SVG = "{http://www.w3.org/2000/svg}"
TREE = {"title": "Ada", "subtitle": "Director", "children": [
    {"title": "Grace", "children": [{"title": "Alan"}, {"title": "Edsger"}]},
    {"title": "Katherine", "subtitle": "Science"}]}


def show(root: tk.Tk, data: Any = TREE, style: str = "", mode: str = "light", **options: Any) -> OrgChart:
    if style:
        theme.attach(root, {"contrast": "high"} if style == "contrast" else {"style": style, "mode": mode})
    root.deiconify()
    chart = OrgChart(root, data, width=600, height=360, **options)
    chart.pack()
    root.update()
    chart.focus_force()
    root.update()
    return chart


def key(chart: OrgChart, name: str, state: int = 0) -> None:
    chart.event_generate(f"<KeyPress-{name}>", state=state)
    chart.update()


def click(chart: OrgChart, x: int, y: int) -> None:
    chart.event_generate("<Button-1>", x=x, y=y)
    chart.event_generate("<ButtonRelease-1>", x=x, y=y)
    chart.update()


def middle(chart: OrgChart, identity: str) -> tuple[int, int]:
    box = chart.box_of(identity)
    assert box is not None
    return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2


def texts(chart: OrgChart, tag: str) -> list[str]:
    return [chart.itemcget(item, "text") for item in chart.find_withtag(tag) if chart.type(item) == "text"]


def check(shown: list[Person], gap: float) -> None:
    """No two cards of a level overlap, and a parent stands over the middle of its first and last child."""
    levels: dict[int, list[Person]] = {}
    for person in shown:
        levels.setdefault(person.level, []).append(person)
    for level in levels.values():
        for left, right in zip(level, level[1:]):
            assert right.x - right.width / 2 - (left.x + left.width / 2) >= gap - 1e-6, (left.id, right.id)
            assert left.y == right.y
    for person in shown:
        if person.children:
            assert person.x == pytest.approx((person.children[0].x + person.children[-1].x) / 2, abs=1e-6)


def random_tree(count: int, seed: int) -> list[Person]:
    chance = random.Random(seed)
    nodes: list[dict[str, Any]] = [{"title": "0", "children": []}]
    depth = [0]
    for number in range(1, count):
        while True:
            parent = chance.randrange(len(nodes)) if chance.random() < 0.6 else len(nodes) - 1
            if depth[parent] < 30:
                break
        nodes.append({"title": str(number), "children": []})
        depth.append(depth[parent] + 1)
        nodes[parent]["children"].append(nodes[-1])
    roots = people(nodes[0])
    work = list(roots)
    for person in work:
        person.width, person.height = chance.randrange(20, 300), chance.randrange(10, 80)
        work += person.children
    return roots


@pytest.mark.parametrize("seed", range(25))
def test_cards_of_unequal_sizes_never_overlap(seed: int) -> None:
    roots = random_tree(200, seed)
    shown = tidy(roots, gap=10, drop=20)
    assert len(shown) == 200
    check(shown, 10)


def test_the_layout_takes_time_in_proportion_to_the_cards() -> None:
    import sys

    def steps(count: int) -> int:
        """Lines of the layout that run: a measure of work that no clock and no machine changes."""
        flat = {"title": "top", "children": [{"title": f"g{n}", "children": [{"title": f"c{n}-{m}"} for m in range(n % 7)]} for n in range(count)]}
        roots = people(flat)
        ran = 0

        def trace(frame: Any, event: str, _arg: Any) -> Any:
            nonlocal ran
            if frame.f_code.co_filename.endswith("orgchart.py"):
                ran += event == "line"
                return trace
            return None

        sys.settrace(trace)
        try:
            tidy(roots)
        finally:
            sys.settrace(None)
        return ran

    assert steps(1400) < 4.4 * steps(350)


def test_folded_cards_take_no_room() -> None:
    roots = random_tree(100, 4)
    everything = tidy(roots)
    some = tidy(roots, {roots[0].children[0].id})
    assert len(some) < len(everything) and roots[0].children[0] in some and not (set(some) & set(roots[0].children[0].children))
    assert [person.id for person in tidy(roots, {roots[0].id})] == [roots[0].id]


@pytest.mark.parametrize(("data", "said"), [
    ({"title": ""}, "title"), ({"title": 3}, "title"), ({"name": "a"}, "no 'name'"), ({"title": "a", "subtitle": 1}, "subtitle"),
    ({"title": "a", "picture": "face.png"}, "PhotoImage"), ({"title": "a", "id": 4}, "id"), ({"title": "a", "children": "b"}, "children"),
    ({"title": "a", "children": [{"title": "a"}]}, "twice"), (["a"], "mapping"), ("a", "mapping or a list"),
])
def test_bad_items_are_refused(data: Any, said: str) -> None:
    with pytest.raises(ValueError, match=said):
        people(data)


def test_limits_stop_deep_circular_and_huge_input() -> None:
    circle: dict[str, Any] = {"title": "a"}
    circle["children"] = [circle]
    with pytest.raises(ValueError, match="twice"):
        people(circle)

    def chain(length: int) -> dict[str, Any]:
        item: dict[str, Any] = {"title": "0"}
        for number in range(1, length):
            item = {"title": str(number), "children": [item]}
        return item

    assert len(tidy(people(chain(MAX_DEPTH)))) == MAX_DEPTH
    with pytest.raises(ValueError, match="too deep"):
        people(chain(MAX_DEPTH + 1))
    with pytest.raises(ValueError, match="at most"):
        people([{"title": str(number)} for number in range(10_001)])
    assert people(None) == [] and people([]) == []
    assert people({"title": "x" * 1000 + "\n y"})[0].title == "x" * 200


def test_cards_show_title_subtitle_initials_and_a_click_chooses(tk_root: tk.Tk) -> None:
    changes: list[str | None] = []
    chart = show(tk_root, on_change=changes.append)
    assert {"Ada", "Grace", "Katherine"} <= set(texts(chart, "title")) and set(texts(chart, "subtitle")) == {"Director", "Science"}
    assert "A" in texts(chart, "initials")
    click(chart, *middle(chart, "Grace"))
    assert chart.value == "Grace"
    click(chart, 5, 355)
    assert changes == ["Grace", None]
    assert chart.describe("Ada") == "Ada, Director, 4 below"


def test_the_button_folds_and_shows_how_many_are_hidden_without_moving_the_card(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    chart.value = "Alan"
    before = chart.box_of("Grace")
    button = chart.button_of("Grace")
    assert button is not None
    click(chart, *button)
    assert chart.folded == {"Grace"} and chart.value == "Grace" and chart.box_of("Alan") is None
    assert "+2" in texts(chart, "count") and chart.box_of("Grace") == before
    click(chart, *chart.button_of("Grace"))
    assert chart.folded == set() and chart.box_of("Alan") is not None
    chart.fold("Ada")
    chart.value = "Edsger"
    assert chart.folded == set() and chart.box_of("Edsger") is not None


def test_the_keys_move_between_parent_child_and_neighbours(tk_root: tk.Tk) -> None:
    opened: list[str] = []
    chart = show(tk_root, on_open=opened.append)
    seen = []
    for name in ("Down", "Down", "Down", "Right", "Right", "Up", "Right", "Left", "Down", "Home"):
        key(chart, name)
        seen.append(chart.value)
    assert seen == ["Ada", "Grace", "Alan", "Edsger", "Edsger", "Grace", "Katherine", "Grace", "Alan", "Ada"]
    key(chart, "Return")
    key(chart, "space")
    key(chart, "Down")
    assert opened == ["Ada"] and chart.folded == {"Ada"} and chart.value == "Ada"
    key(chart, "space")
    key(chart, "Escape")
    assert chart.folded == set() and chart.value is None


def test_zoom_pan_fit_and_drag(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    start = chart.box_of("Ada")
    assert start is not None
    chart.event_generate("<Button-1>", x=10, y=300)
    chart.event_generate("<B1-Motion>", x=60, y=320, state=256)
    chart.event_generate("<ButtonRelease-1>", x=60, y=320)
    moved = chart.box_of("Ada")
    assert moved is not None and (moved[0] - start[0], moved[1] - start[1]) == (50, 20) and chart.value is None
    at = middle(chart, "Ada")
    chart.event_generate("<Button-4>", x=at[0], y=at[1], state=4)
    assert chart.zoom == pytest.approx(1.25) and middle(chart, "Ada") == pytest.approx(at, abs=1)
    chart.event_generate("<Button-5>", x=at[0], y=at[1])
    assert middle(chart, "Ada")[1] == pytest.approx(at[1] - chart.px(40), abs=1)
    key(chart, "0")
    assert chart.zoom == 1
    key(chart, "minus")
    assert chart.zoom == pytest.approx(0.8)
    chart.pan(100000, 100000)
    box = chart.box_of("Alan")
    assert chart._camera.left < 5000, "the chart does not leave the view for good"
    key(chart, "f")
    for identity in ("Ada", "Alan", "Katherine"):
        box = chart.box_of(identity)
        assert box is not None and 0 <= box[0] and box[2] <= 600 and 0 <= box[1] and box[3] <= 360
    with pytest.raises(ValueError, match="zoom"):
        chart.zoom_to(0)


def test_two_thousand_cards_are_laid_out_and_only_those_in_view_drawn(tk_root: tk.Tk) -> None:
    company = {"title": "boss", "children": [{"title": f"unit {u}", "children": [
        {"title": f"person {u}-{p}", "subtitle": "staff"} for p in range(49)]} for u in range(40)]}
    chart = show(tk_root, company)
    assert len(chart.layout()) == 2001
    assert 0 < len(chart.find_withtag("card")) < 40
    check(chart.layout(), chart.px(20))
    chart.value = "person 39-48"
    box = chart.box_of("person 39-48")
    assert box is not None and 0 <= box[0] and box[2] <= 600 and box[3] <= 360
    chart.fit()
    tk_root.update()
    assert len(chart.find_withtag("card")) == 2001 and not chart.find_withtag("title")


def test_svg_holds_every_card_and_respects_folding(tk_root: tk.Tk, tmp_path: Any) -> None:
    face = tk.PhotoImage(master=tk_root, width=64, height=48)
    face.put("#ff0000", to=(0, 0, 64, 48))
    data = {"title": "Ada <&>", "picture": face, "children": [{"title": "Grace", "children": [{"title": "Alan"}]}]}
    chart = show(tk_root, data)
    chart.value = "Grace"
    path = tmp_path / "org.svg"
    text = chart.to_svg(path)
    assert path.read_text(encoding="utf-8") == text
    root = ET.fromstring(text)
    words = [element.text for element in root.iter(f"{SVG}text")]
    assert {"Ada <&>", "Grace", "Alan"} <= set(words)
    pictures = [element.get("href", "") for element in root.iter(f"{SVG}image")]
    assert len(pictures) == 2 and base64.b64decode(pictures[0].split(",")[1]).startswith(b"\x89PNG")
    assert chart.find_withtag("picture")
    chart.fold("Grace")
    assert "Alan" not in chart.to_svg()


def test_new_items_keep_the_choice_and_empty_says_no_data(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    chart.value = "Grace"
    chart.items = {"title": "Grace"}
    tk_root.update()
    assert chart.value == "Grace" and chart.box_of("Grace") is not None
    chart.items = []
    tk_root.update()
    assert chart.value is None and texts(chart, "empty") == ["No data"]
    for name in ("Down", "f", "plus"):
        key(chart, name)
    assert chart.to_svg().startswith("<svg")
    with pytest.raises(ValueError, match="no card"):
        chart.value = "Grace"


@pytest.mark.parametrize("style", ["modern", "win95", "beos", "contrast"])
@pytest.mark.parametrize("mode", ["light", "dark"])
def test_every_style_draws_cards_focus_and_choice(tk_root: tk.Tk, style: str, mode: str) -> None:
    chart = show(tk_root, style=style, mode=mode)
    plain = len(chart.find_withtag("card"))
    chart.value = "Grace"
    tk_root.update()
    assert plain and chart.find_withtag("ring") and len(chart.find_withtag("card")) == plain


def test_disabled_ignores_everything_and_destroy_leaves_nothing(tk_root: tk.Tk) -> None:
    chart = show(tk_root, state="disabled")
    click(chart, *middle(chart, "Ada"))
    key(chart, "Down")
    assert chart.value is None and int(chart["takefocus"]) == 0
    chart.configure(state="normal")
    click(chart, *middle(chart, "Ada"))
    assert chart.value == "Ada"
    chart.destroy()
    tk_root.update()
    assert not tk_root.tk.splitlist(tk_root.tk.call("after", "info"))


def test_new_items_that_hide_the_chosen_card_under_a_fold_move_the_choice_to_the_folded_one(tk_root):
    errors = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)
    chart = OrgChart(tk_root, {"title": "a", "children": [{"title": "b", "children": [{"title": "d"}]}, {"title": "c"}]})
    chart.pack()
    tk_root.update()
    chart.value = "c"
    chart.fold("b")
    chart.items = {"title": "a", "children": [{"title": "b", "children": [{"title": "c"}]}]}
    assert chart.value == "b"
    chart.focus_force()
    chart.event_generate("<KeyPress-Right>")
    tk_root.update()
    assert not errors


def test_cards_are_measured_again_when_the_font_changes(tk_root):
    chart = OrgChart(tk_root, {"title": "A name of some length"})
    chart.pack()
    tk_root.update()
    font = chart.font(0.9, "bold")
    size = font.actual("size")
    before = chart.layout()[0].width
    font.configure(size=size * 2)
    try:
        chart.invalidate()
        tk_root.update()
        assert chart.layout()[0].width > before
    finally:
        font.configure(size=size)
