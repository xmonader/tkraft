"""Scenes and their views: geometry, the index, items, files, the mouse, the keyboard, history, two views, drawing and styles."""

from __future__ import annotations

import gc
import itertools
import json
import math
import random
import tkinter as tk
import weakref
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from driving import wait_for
from tkraft import imageview, look, scene, theme, undo
from tkraft.scene import (
    Camera,
    EllipseItem,
    GroupItem,
    Item,
    LineItem,
    PictureItem,
    PolygonItem,
    RectItem,
    Scene,
    SceneView,
    SpatialIndex,
    TextItem,
    item_from_dict,
)

CLASSIC = ("win95", "beos")
SHIFT, CONTROL = 0x1, 0x4
CLOCK = itertools.count(10_000, 5_000)  # presses this far apart are never a double click


@pytest.fixture
def root(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *error: errors.append(error[1])  # type: ignore[method-assign]
    tk_root.errors = errors  # type: ignore[attr-defined]
    tk_root.deiconify()
    tk_root.geometry("+10+10")
    yield tk_root
    assert errors == []


def settle(widget: tk.Misc) -> None:
    for _ in range(4):
        widget.update_idletasks()
        widget.update()


def show(root: tk.Tk, *items: Item, style: str = "", **options: Any) -> SceneView:
    """A view of 400 x 300 pixels without an outline, so that a place in the scene is the same place in the view."""
    if style:
        theme.attach(root, {"style": style})
    options = {"outlined": False, "width": 400, "height": 300, **options}
    view = SceneView(root, Scene(items), **options)
    view.pack()
    root.focus_force()
    settle(root)
    assert (view.winfo_width(), view.winfo_height()) == (400, 300)
    return view


def drag(view: SceneView, *places: tuple[float, float], state: int = 0, button: int = 1, release: bool = True) -> None:
    when = next(CLOCK)
    (x, y), *others = places
    view.stage.event_generate(f"<ButtonPress-{button}>", x=x, y=y, state=state, time=when)
    for x, y in others:
        view.stage.event_generate("<Motion>", x=x, y=y, state=state | 0x100 << (button - 1), time=when + 1)
    if release:
        view.stage.event_generate(f"<ButtonRelease-{button}>", x=x, y=y, state=state | 0x100 << (button - 1), time=when + 2)
    settle(view)


def click(view: SceneView, x: float, y: float, state: int = 0) -> None:
    drag(view, (x, y), state=state)


def key(view: SceneView, name: str, state: int = 0) -> None:
    view.focus_set()
    view.stage.focus_force()
    view.update()
    view.stage.event_generate("<KeyPress>", keysym=name, state=state)
    settle(view)


def wheel(view: SceneView, x: int, y: int, up: bool = True, state: int = 0) -> None:
    if view.tk.call("tk", "windowingsystem") == "x11" and tk.TkVersion < 8.7:
        view.stage.event_generate("<Button-4>" if up else "<Button-5>", x=x, y=y, state=state)
    else:
        view.stage.event_generate("<MouseWheel>", x=x, y=y, state=state, delta=120 if up else -120)
    settle(view)


def drawn(view: SceneView) -> set[Item]:
    return set(view.stage._shown)


def colours(view: SceneView, tag: str, option: str) -> set[str]:
    return {str(view.stage.itemcget(number, option)) for number in view.stage.find_withtag(tag) if view.stage.type(number) != "image"}


def places(*items: Item) -> list[tuple[float, float]]:
    return [(item.x, item.y) for item in items]


# -- geometry without a window ----------------------------------------------------------------------------------------


def test_a_camera_turns_view_places_into_scene_places_and_back() -> None:
    camera = Camera(2.0, 100, -50)
    assert camera.to_scene(0, 0) == (100, -50) and camera.to_scene(40, 10) == (120, -45)
    assert camera.to_view(120, -45) == (40, 10)
    assert camera.box_to_scene((0, 0, 40, 10)) == (100, -50, 120, -45) and camera.box_to_view((100, -50, 120, -45)) == (0, 0, 40, 10)
    chance = random.Random(4)
    for _ in range(200):
        camera = Camera(chance.uniform(0.01, 64), chance.uniform(-1e4, 1e4), chance.uniform(-1e4, 1e4))
        x, y = chance.uniform(-900, 900), chance.uniform(-900, 900)
        assert camera.to_view(*camera.to_scene(x, y)) == pytest.approx((x, y), abs=1e-6)


def test_zooming_a_camera_keeps_the_place_under_the_pointer() -> None:
    camera = Camera(1.5, 10, 20)
    for zoom in (0.01, 0.5, 3, 64):
        assert camera.zoomed(zoom, 130, 70).to_scene(130, 70) == pytest.approx(camera.to_scene(130, 70))
        assert camera.zoomed(zoom, 130, 70).zoom == zoom
    assert camera.panned(30, -15) == Camera(1.5, 30, 10)


def test_a_box_is_fitted_in_the_middle() -> None:
    camera = Camera.fitting((0, 0, 1000, 100), 520, 300, margin=10)
    assert camera.zoom == 0.5 and camera.box_to_view((0, 0, 1000, 100)) == (10, 125, 510, 175)
    assert Camera.fitting((5, 5, 5, 5), 100, 100, largest=1) == Camera(1, -45, -45), "a dot is not enlarged for ever"
    assert Camera.fitting((0, 0, 1e9, 1), 100, 100).zoom == scene.SMALLEST


def test_values_go_to_the_nearest_line_of_the_grid() -> None:
    assert [scene.snapped(value, 10) for value in (0, 4.9, 5, 14, -4, -6)] == [0, 0, 10, 10, 0, -10]
    assert scene.snapped(7.3, 0) == 7.3


@pytest.mark.parametrize(("handle", "keep", "expected"), [
    ("se", False, (0, 0, 110, 70)), ("nw", False, (10, 20, 100, 50)), ("e", False, (0, 0, 110, 50)), ("n", False, (0, 20, 100, 50)),
    ("se", True, (0, 0, 140, 70)), ("nw", True, (10, 5, 100, 50)), ("e", True, (0, 0, 110, 50))])
def test_a_handle_stretches_a_box(handle: str, keep: bool, expected: Any) -> None:
    assert scene.stretched((0, 0, 100, 50), handle, 10, 20, keep) == pytest.approx(expected)


def test_a_box_never_turns_inside_out() -> None:
    assert scene.stretched((0, 0, 100, 50), "se", -500, -500) == (0, 0, 1, 1)
    assert scene.stretched((0, 0, 100, 50), "nw", 500, 500) == (99, 49, 100, 50)
    assert scene.stretched((0, 0, 0.5, 0), "se", -9, -9) == (0, 0, 0.5, 0), "one that is smaller stays as it is"
    left, top, right, bottom = scene.stretched((0, 0, 100, 50), "se", -500, 0, keep=True)
    assert (right - left) / (bottom - top) == 2


# -- the index ----------------------------------------------------------------------------------------------------------


def test_the_index_finds_what_looking_at_everything_finds() -> None:
    chance, index, boxes = random.Random(7), SpatialIndex(), {}

    def some_box() -> tuple[float, float, float, float]:
        x, y, size = chance.uniform(-5000, 5000), chance.uniform(-5000, 5000), chance.choice((0, 3, 90, 4000))
        return x, y, x + size * chance.random(), y + size * chance.random()

    for step in range(1500):
        name = chance.randrange(400)
        if chance.random() < 0.25:
            index.remove(name)
            boxes.pop(name, None)
        else:
            boxes[name] = some_box()
            index.put(name, boxes[name])
        if step % 30 == 0:
            wanted = some_box()
            assert sorted(index.query(wanted)) == sorted(name for name, box in boxes.items() if scene.meets(box, wanted))
            assert index.bounds == scene.around(boxes.values()) and len(index) == len(boxes)
    for name in list(boxes):
        index.remove(name)
    assert index.bounds is None and index.query((-9e9, -9e9, 9e9, 9e9)) == [] and not index._levels, "nothing is left behind"


def test_the_index_looks_only_at_what_is_near() -> None:
    index, asked = SpatialIndex(), 0

    class Counted(tuple):  # type: ignore[type-arg]
        def __getitem__(self, place: Any) -> Any:
            nonlocal asked
            asked += 1
            return super().__getitem__(place)

    for number in range(10_000):
        x, y = number % 100 * 50, number // 100 * 50
        index.put(number, Counted((x, y, x + 40, y + 40)))
    asked = 0
    assert len(index.query((1000, 1000, 1190, 1190))) == 16
    assert 0 < asked < 1000, "each box that is compared is asked for at most four sides"
    asked = 0
    assert len(index.query((-1e9, -1e9, 1e9, 1e9))) == 10_000, "a huge box does not walk over empty cells"


def test_touching_edges_meet() -> None:
    index = SpatialIndex()
    index.put("a", (0, 0, 10, 10))
    assert index.query((10, 10, 20, 20)) == ["a"] and index.query((10.01, 0, 20, 20)) == []


# -- items --------------------------------------------------------------------------------------------------------------


def test_each_kind_answers_where_it_is_drawn() -> None:
    filled, hollow = RectItem(0, 0, 100, 50), RectItem(0, 0, 100, 50, fill="", thickness=2)
    assert filled.hit(50, 25, 0) and not filled.hit(102, 25, 0)
    assert hollow.hit(0, 25, 0) and hollow.hit(3, 25, 4) and not hollow.hit(50, 25, 4), "only its outline"
    round_ = EllipseItem(0, 0, 100, 50)
    assert round_.hit(50, 25, 0) and round_.hit(1, 25, 0) and not round_.hit(4, 4, 0)
    ring = EllipseItem(0, 0, 100, 50, fill="")
    assert ring.hit(1, 25, 3) and not ring.hit(50, 25, 3)
    line = LineItem([(0, 0), (100, 100)], thickness=4)
    assert line.hit(50, 51, 0) and line.hit(50, 55, 3) and not line.hit(20, 80, 3)
    star = PolygonItem([(0, 0), (100, 0), (0, 100)])
    assert star.hit(20, 20, 0) and not star.hit(80, 80, 0)
    assert not PolygonItem([(0, 0), (100, 0), (0, 100)], fill="").hit(20, 20, 0)
    dot = RectItem(0, 0, 1, 1)
    assert dot.hit(3, 3, 4), "what is tiny on the screen has room around it"


def test_a_band_touches_what_has_a_part_in_it() -> None:
    found = Scene([LineItem([(0, 0), (100, 100)]), EllipseItem(0, 0, 100, 100, fill=""), RectItem(0, 0, 100, 100, fill="", data="frame"),
                   PolygonItem([(0, 0), (100, 0), (0, 100)])])
    assert found.items_in(60, 30, 68, 38) == [found.items[3]], "inside the box of the line and the ring, but on none of their strokes"
    assert set(found.items_in(40, 40, 60, 60)) == {found.items[0], found.items[3]}
    assert found.items[1] not in found.items_in(-5, -5, 5, 5) and found.items[2] in found.items_in(-5, -5, 5, 5)
    assert len(found.items_in(-10, -10, 110, 110, whole=True)) == 4 and found.items_in(0, 0, 100, 100, whole=True) == []
    assert found.items_in(60, 60, 40, 40) == found.items_in(40, 40, 60, 60), "from any corner to the other"


def test_the_order_says_what_is_on_top() -> None:
    low, high, last = RectItem(order=0), RectItem(order=5), RectItem(order=0)
    made = Scene([low, high, last])
    assert made.items == (low, last, high) and made.items_at(5, 5) == [high, last, low] and made.item_at(5, 5) is high
    high.order = -1
    assert made.item_at(5, 5) is last and made.items == (high, low, last)
    last.visible = False
    assert made.items_at(5, 5) == [low, high]


def test_values_are_checked_when_they_are_set() -> None:
    box = RectItem()
    for name, value in (("x", "1"), ("x", math.nan), ("x", 1e10), ("y", True), ("width", -1), ("fill", 5), ("fill", "#12"), ("fill", "no;colour"),
                        ("visible", 1), ("order", None), ("thickness", -2)):
        before = getattr(box, name)
        with pytest.raises(ValueError, match=name):
            setattr(box, name, value)
        assert getattr(box, name) == before
    for make in (lambda: LineItem([(0, 0)]), lambda: LineItem([(0, 0), (1, 2, 3)]), lambda: LineItem(5), lambda: PolygonItem([(0, 0), (1, 1)]),  # type: ignore[arg-type]
                 lambda: TextItem("a", size=0), lambda: TextItem(5), lambda: PictureItem(""), lambda: PictureItem(b"a")):  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            make()
    with pytest.raises(TypeError):
        Scene().add("box")  # type: ignore[arg-type]


def test_text_with_half_a_character_is_refused() -> None:
    text = TextItem("before")
    with pytest.raises(ValueError, match="text holds half a character"):
        text.text = "\ud83d"
    assert text.text == "before"
    with pytest.raises(ValueError, match=r"items\[0\]: text holds half a character"):
        Scene.from_dict(json.loads('{"version": 1, "items": [{"kind": "text", "text": "\\ud83d"}]}'))
    assert TextItem("\U0001f600").text == "\U0001f600", "a whole one is text"


def test_a_number_too_large_for_a_fraction_is_a_wrong_value() -> None:
    huge = 10 ** 400
    for wrong in ({"kind": "rect", "x": huge}, {"kind": "rect", "order": -huge}, {"kind": "line", "points": [[0, 0], [huge, 1]]}):
        with pytest.raises(ValueError, match="must be from"):
            Scene.from_dict({"version": 1, "items": [wrong]})


def test_an_item_is_in_one_place_only() -> None:
    box, group = RectItem(), GroupItem()
    made = Scene([box])
    for add in (made.add, group.add, Scene().add):
        with pytest.raises(ValueError, match="already"):
            add(box)
    with pytest.raises(ValueError, match="itself"):
        group.add(group)
    outer = GroupItem([group])
    with pytest.raises(ValueError):
        group.add(outer)
    made.remove(box)
    group.add(box)
    assert len(made) == 0 and box not in made and box.group is group and made.bounds is None
    with pytest.raises(ValueError, match="not in this scene"):
        made.remove(box)


def test_a_group_is_one_item_with_places_of_its_own() -> None:
    left, right = RectItem(0, 0, 10, 10, outline=""), RectItem(40, 20, 10, 10, outline="")
    group = GroupItem([left, right], x=100, y=100)
    made = Scene([group])
    assert made.items == (group,) and made.bounds == (100, 100, 150, 130) and right.scene_position == (140, 120)
    assert made.item_at(105, 105) is group and made.item_at(125, 115) is None, "nothing is between the two"
    right.x = 90
    assert made.item_at(195, 125) is group and made.bounds == (100, 100, 200, 130), "a part that moves takes the group along"
    right.visible = False
    assert made.bounds == (100, 100, 110, 110)


def test_a_group_is_resized_with_its_parts() -> None:
    parts = [RectItem(0, 0, 10, 10), LineItem([(0, 0), (20, 20)], x=20, y=20), TextItem("a", 0, 30, size=10), GroupItem([RectItem(0, 0, 4, 4)], x=36, y=0)]
    group = GroupItem(parts, x=100, y=100)
    made = Scene([group])
    before, (left, top, right, bottom) = group.to_dict(), group.scene_box
    made.resize(group, left, top, left + 2 * (right - left), top + 3 * (bottom - top))
    assert (parts[0].width, parts[0].height) == (20, 30) and parts[1].points[1] == pytest.approx((40, 60)) and places(parts[1]) == [(40, 60)]
    assert parts[1].scene_box[:2] == pytest.approx((140, 160)), "the place of a line moves with its points"
    assert parts[2].size == 30 and parts[3].items[0].width == 8
    assert group.scene_box == pytest.approx((left, top, left + 2 * (right - left), top + 3 * (bottom - top)))
    made.undo()
    assert group.to_dict() == before


def test_a_group_as_wide_as_its_text_can_be_made_wider() -> None:
    text, box = TextItem("hello world", 5, 0, size=20), RectItem(0, 40, 10, 10)
    inner = GroupItem([text, box])
    group = GroupItem([inner], 10, 10)
    made = Scene([group])
    before, (left, top, right, bottom) = group.to_dict(), group.scene_box
    made.resize(group, left, top, left + 400, bottom)
    assert group.scene_box == pytest.approx((left, top, left + 400, bottom)) and text.layout()[0] == ["hello world"]
    made.resize(group, left, top, right, bottom)
    assert group.scene_box == pytest.approx((left, top, right, bottom)) and text.layout()[0] == ["hello world"], "back again it still fits in one line"
    made.undo()
    made.undo()
    assert group.to_dict() == before
    made.resize(group, left, top, left + 2 * (right - left), top + 2 * (bottom - top))
    assert text.width == 0 and text.size == 40, "in proportion the letters fill the room"


def test_text_of_a_group_that_was_wider_does_not_break_because_of_a_rounding() -> None:
    for size, place in itertools.product(range(8, 41), (0, 7, 15)):
        text = TextItem("one two three", place, 0, size=size)
        group = GroupItem([RectItem(0, 0, 5, 5), text])
        made = Scene([group])
        left, top, right, bottom = group.scene_box
        for more in (20, 40, 20, 0):
            made.resize(group, left, top, right + more, bottom)
        assert text.layout()[0] == ["one two three"], (size, place)


def test_text_inside_a_wider_box_of_its_group_stays_without_a_width() -> None:
    text = TextItem("Label", 10, 10)
    group = GroupItem([RectItem(0, 0, 200, 60), text])
    Scene([group]).resize(group, 0, 0, 400, 60)
    assert group.scene_box == (0, 0, 400, 60) and text.width == 0


def test_a_resize_that_takes_a_part_too_far_changes_nothing() -> None:
    near, far = RectItem(0, 0, 1, 1), RectItem(5e8, 0, 5, 5, visible=False)
    for hidden in (far, LineItem([(0, 0), (9, 9)], x=5e8, visible=False), TextItem("a", 5e8, visible=False), PictureItem("no.png", 5e8, visible=False),
                   GroupItem([RectItem(5e8, 0)], visible=False)):
        if near.group is not None:
            near.group.remove(near)
        group = GroupItem([near, hidden])
        made = Scene([group])
        before = group.to_dict()
        with pytest.raises(ValueError, match="must be from"):
            made.resize(group, 0, 0, 1000, 1000)
        assert group.to_dict() == before and not made.history.can_undo
        assert Scene.from_dict(made.to_dict()).to_dict() == made.to_dict()
        made.resize(group, 0, 0, 2, 2)
        assert near.width == 2, "a smaller step is still possible"


def test_a_box_can_be_resized_up_to_the_last_place() -> None:
    chance = random.Random(7)
    for _ in range(500):
        box = RectItem(chance.uniform(-1e9, 1e9), 0, 1, 1)
        made = Scene([box])
        made.resize(box, 1e9, 0, 1e9, 5)
        assert box.x == pytest.approx(1e9) and Scene.from_dict(made.to_dict()).items[0].x == box.x


def test_text_is_broken_at_its_width_and_measured_by_the_window(root: tk.Tk) -> None:
    text = TextItem("one two three four", width=60, size=14)
    lines = text.layout()[0]
    assert len(lines) > 1 and " ".join(lines) == "one two three four"
    assert "".join(TextItem("x" * 50, width=60).layout()[0]) == "x" * 50 and len(TextItem("x" * 50, width=60).layout()[0]) > 3
    assert TextItem("", width=9).layout()[0] == [""] and TextItem("a  b", width=900).layout()[0] == ["a  b"]
    assert len(TextItem("x" * 20_000, width=0.5).layout()[0]) == 20_000, "a long text in no room is slow when every rest is measured again"
    free = TextItem("Hello there\nyou", size=20)
    guessed = free.box()
    view = show(root, free)
    assert free.box() != guessed and len(free.layout()[0]) == 2
    measured = free.box()
    assert view.scene.bounds == pytest.approx(measured), "the index has the new size"
    drawn_ = view.stage.bbox("item")
    assert drawn_[2] - drawn_[0] == pytest.approx(measured[2], rel=0.12), "what is measured is what is drawn"
    long = TextItem("line\n" * 5000, 5, 50)
    view.scene.add(long)
    settle(root)
    assert 5 < len(view.stage._shown[long].ids) < 40, "only the lines in view are drawn"
    view.pan(0, 300)
    settle(root)
    assert view.stage.bbox(max(view.stage._shown[long].ids))[1] > 250, "and the next ones when they come into view"
    view.destroy()
    assert free.box() == measured


def test_text_is_measured_with_the_font_of_a_new_theme(root: tk.Tk) -> None:
    text = TextItem("The quick brown fox jumps over WWWW", 10, 10, size=20)
    part = TextItem(text.text, 0, 0, size=20, width=150)
    view = show(root, text, GroupItem([part], 10, 100))
    second = SceneView(root, view.scene)
    before = text.box()
    theme.attach(root, {"style": "modern", "fonts": {"body": {"family": "DejaVu Sans Mono", "size": 10}}})
    settle(root)
    settle(root)
    fresh = TextItem(text.text, 10, 10, size=20), TextItem(text.text, 0, 0, size=20, width=150)
    third = SceneView(root, Scene(fresh))
    assert fresh[0].box() != before, "the two fonts differ"
    assert text.box() == fresh[0].box() and part.layout() == fresh[1].layout()
    assert view.scene.items_in(*text.scene_box, whole=True) == [text], "the index has the new size"
    drawn_ = view.stage.bbox(*view.stage._shown[text].ids)
    assert drawn_[2] - drawn_[0] == pytest.approx(text.box()[2], rel=0.12)
    ruler = view.scene._ruler
    view.restyle()
    second.restyle()
    assert view.scene._ruler is ruler, "the same font is not measured again"
    third.destroy()


def test_text_with_tabs_is_measured_as_it_is_drawn(root: tk.Tk) -> None:
    text = TextItem("a\tb\tc", 10, 10)
    view = show(root, text)
    for size in (14, 20, 40):
        text.size = size
        settle(root)
        drawn_ = view.stage.bbox("item")
        assert drawn_[2] - drawn_[0] == pytest.approx(text.box()[2], rel=0.12)
        assert view.item_at(drawn_[2] - 4, 18) is text, "the last letter can be clicked"
    assert text.text == "a\tb\tc" and text.to_dict()["text"] == "a\tb\tc", "the text itself keeps its tabs"


def test_a_scene_goes_through_json_and_comes_back() -> None:
    first = Scene([
        RectItem(1, 2, 30, 40, fill="#ff0000", radius=4, order=2, data={"id": [1, 2]}), EllipseItem(5, 6, 7, 8, outline=""),
        LineItem([(0, 0), (5, 9)], x=3, thickness=2.5), PolygonItem([(0, 0), (5, 9), (3, 1)], movable=False),
        TextItem("Grüße\n2", 9, 9, bold=True, width=50), PictureItem("no/such.png", 1, 1, 20, 20),
        GroupItem([RectItem(1, 1), GroupItem([EllipseItem()])], x=70, selectable=False, visible=False)])
    written = json.loads(json.dumps(first.to_dict()))
    second = Scene.from_dict(written)
    assert second.to_dict() == first.to_dict() and [type(item) for item in second] == [type(item) for item in first]
    assert second.items[-1].data == {"id": [1, 2]} and second.items[-1].fill == "#ff0000"
    written["items"][-1]["data"]["id"].append(3)
    assert second.items[-1].data == {"id": [1, 2]}, "the scene does not share what it was made from"


@pytest.mark.parametrize(("data", "problem"), [
    (None, "version 1"), ({"version": 2, "items": []}, "version 1"), ({"version": 1}, "items must be a list"), ({"version": 1, "items": [5]}, r"items\[0\]: .*dict"),
    ({"version": 1, "items": [{"kind": "cube"}]}, "cube"), ({"version": 1, "items": [{"kind": "rect", "colour": "red"}]}, "no colour"),
    ({"version": 1, "items": [{"kind": "line"}]}, "needs points"), ({"version": 1, "items": [{"kind": "rect", "x": "5"}]}, "x must be"),
    ({"version": 1, "items": [{"kind": "group", "items": [{"kind": "rect", "width": -5}]}]}, r"items\[0\]: items\[0\]: width")])
def test_a_wrong_file_says_what_is_wrong(data: Any, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        Scene.from_dict(data)


def test_what_cannot_be_written_says_so() -> None:
    with pytest.raises(ValueError, match="JSON"):
        RectItem(data=object()).to_dict()
    with pytest.raises(ValueError, match="no kind"):
        Item().to_dict()
    deep: dict[str, Any] = {"kind": "rect"}
    for _ in range(300):
        deep = {"kind": "group", "items": [deep]}
    with pytest.raises(ValueError, match="deep"):
        item_from_dict(deep)


def test_groups_lie_no_deeper_in_each_other_than_a_file_may_hold() -> None:
    item: Item = RectItem()
    for _ in range(scene.DEEPEST):
        item = GroupItem([item])
    written = json.loads(json.dumps(Scene([item]).to_dict()))
    assert Scene.from_dict(written).to_dict() == written, "the deepest that is allowed"
    deepest = item
    while isinstance(deepest, GroupItem) and deepest.items:
        deepest = deepest.items[0]
    lowest = deepest.group
    assert lowest is not None
    lowest.add(GroupItem())
    refused = GroupItem([RectItem()])
    with pytest.raises(ValueError, match="50 deep"):
        lowest.add(refused)
    assert refused.group is None and len(lowest.items) == 2
    item.scene.remove(item)  # type: ignore[union-attr]
    with pytest.raises(ValueError, match="50 deep"):
        GroupItem([item])
    assert item.group is None


class Pin(Item):
    kind = "pin"

    def box(self) -> scene.Box:
        return -8, -20, 8, 0

    def paint(self, painter: scene.Painter) -> None:
        painter.polygon([(-8, -20), (8, -20), (0, 0)], fill="danger")

    def hit(self, x: float, y: float, slack: float) -> bool:
        return abs(x) <= -y * 0.4 + slack and -20 <= y <= 0


def test_an_item_of_the_program_is_drawn_hit_moved_and_written(root: tk.Tk) -> None:
    pin = Pin(100, 100, data=7)
    view = show(root, pin)
    assert colours(view, "item", "fill") >= {look.colours(root)["danger"]}
    click(view, 93, 99)
    assert view.scene.selection == ()
    drag(view, (100, 90), (130, 95))
    assert view.scene.selection == (pin,) and places(pin) == [(130, 105)] and view.grips() == {}, "a plain item has no handles"
    again = Scene.from_dict(view.scene.to_dict(), kinds={"pin": Pin})
    assert isinstance(again.items[0], Pin) and again.items[0].data == 7
    with pytest.raises(ValueError, match="pin"):
        Scene.from_dict(view.scene.to_dict())
    with pytest.raises(ValueError, match="cannot be resized"):
        view.scene.resize(pin, 0, 0, 5, 5)


def test_an_item_that_fails_to_draw_does_not_take_the_others_with_it(root: tk.Tk) -> None:
    class Broken(Pin):
        def paint(self, painter: scene.Painter) -> None:
            painter.rect(0, 0, 5, 5, fill="text")
            raise RuntimeError("no ink")

    good = RectItem(10, 10, 20, 20, fill="#123456")
    view = show(root, Broken(100, 100), good)
    good.x = 50
    view.stage.start_over()
    settle(root)
    assert "#123456" in colours(view, "item", "fill") and [str(error) for error in root.errors] == ["no ink"], "and it is told once"  # type: ignore[attr-defined]
    root.errors.clear()  # type: ignore[attr-defined]


# -- the view: what shows --------------------------------------------------------------------------------------------------


def test_a_new_view_shows_its_scene_at_the_actual_size(root: tk.Tk) -> None:
    box = RectItem(20, 30, 100, 50, fill="#123456", outline="")
    view = show(root, box)
    assert view.zoom == 1 and view.camera == Camera() and view.scene.selection == () and view.state == "normal"
    assert [round(edge) for edge in view.stage.bbox("item")] == pytest.approx([20, 30, 120, 80], abs=1)
    assert not view.bars[0].winfo_ismapped() and not view.bars[1].winfo_ismapped()
    assert view.item_at(25, 35) is box and view.item_at(5, 5) is None
    empty = SceneView(root)
    empty.pack()
    settle(root)
    empty.fit()
    empty.zoom_by(3)
    empty.pan(500, 500)
    assert len(empty.scene) == 0 and empty.stage.find_withtag("item") == ()


def test_bad_options_are_refused(root: tk.Tk) -> None:
    for options in ({"zoom": 0}, {"zoom": "2"}, {"zoom": 65}, {"grid_step": -1}, {"snap": 1}, {"state": "off"}, {"variable": "zoom"},
                    {"variable": tk.IntVar(root)}, {"width": 0}):
        with pytest.raises(ValueError, match=next(iter(options))):
            SceneView(root, **options)
    with pytest.raises(TypeError, match="scene"):
        SceneView(root, scene=[])  # type: ignore[arg-type]
    view = show(root)
    for name, value in (("zoom", 1000), ("zoom", math.inf), ("grid_step", "5"), ("show_grid", None)):
        with pytest.raises(ValueError, match=name):
            setattr(view, name, value)
    with pytest.raises(TypeError):
        view.camera = (1, 0, 0)  # type: ignore[assignment]
    assert view.zoom == 1 and view.grid_step == 0


def test_only_what_is_in_view_is_drawn(root: tk.Tk) -> None:
    items = [RectItem(number % 100 * 50, number // 100 * 50, 40, 40) for number in range(10_000)]
    view = show(root, *items)
    width, height = view.stage.room
    assert (width, height) != (400, 300), "the scroll bars show"
    assert drawn(view) == {item for item in items if item.x <= width and item.y <= height}
    assert len(view.stage.find_withtag("item")) == len(drawn(view)) == 8 * 6
    view.pan(95, 95)
    settle(root)
    assert drawn(view) == {item for item in items if 95 <= item.x + 40 and item.x <= 95 + width and 95 <= item.y + 40 and item.y <= 95 + height}
    first = items[0]
    first.x = 3000
    settle(root)
    assert first not in drawn(view)


def test_moving_one_of_ten_thousand_draws_none_of_the_others_again(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    items = [RectItem(number % 100 * 50, number // 100 * 50, 40, 40) for number in range(10_000)]
    view = show(root, *items)
    view.fit()
    settle(root)
    assert len(drawn(view)) == 10_000
    painted: list[Item] = []
    monkeypatch.setattr(RectItem, "paint", lambda self, painter: painted.append(self))
    asked: list[Item] = []
    hit = RectItem.hit
    monkeypatch.setattr(RectItem, "hit", lambda self, x, y, slack: asked.append(self) or hit(self, x, y, slack))
    at = view.camera.to_view(*(edge + 20 for edge in places(items[5050])[0]))
    before = places(*items)
    drag(view, at, (at[0] + 10, at[1]), (at[0] + 20, at[1] + 5))
    assert places(*items) != before and len(asked) < 60, "few are asked whether they are under the pointer"
    view.pan(5, 5)
    settle(root)
    assert painted == [], "what moves is shifted on the canvas"


def test_what_is_on_the_canvas_after_many_changes_is_what_a_new_view_draws(root: tk.Tk) -> None:
    chance = random.Random(11)

    def some_item() -> Item:
        x, y, order = chance.uniform(-200, 600), chance.uniform(-200, 500), chance.randrange(4)
        box = RectItem(x, y, chance.uniform(1, 200), chance.uniform(1, 200), fill=f"#{chance.randrange(16 ** 6):06x}", order=order)
        line = LineItem([(0, 0), (chance.uniform(1, 90), 0)], x=x, y=y, thickness=3, order=order)
        return chance.choice((box, line, GroupItem([RectItem(3, 3, 30, 30), RectItem(400, 5, 30, 30)], x=x, y=y, order=order)))

    view = show(root, *(some_item() for _ in range(40)))

    def picture() -> list[Any]:
        stage = view.stage
        width, height = stage.room  # what is far outside may be cut off or not
        ends = itertools.cycle((width + 5, height + 5))
        return [(stage.type(number), [max(-5, min(next(ends), edge)) for edge in stage.coords(number)], stage.itemcget(number, "fill")) for number in stage.find_withtag("item")
                if scene.meets(stage.bbox(number), (0, 0, *stage.room))]

    for step in range(120):
        items = view.scene.items
        item = chance.choice(items)
        match chance.randrange(8):
            case 0:
                view.scene.remove(item)
                view.scene.add(some_item())
            case 1:
                item.order = chance.randrange(4)
            case 2:
                item.visible = not item.visible
            case 3:
                view.pan(chance.randrange(-90, 90), chance.randrange(-90, 90))
            case 4 if isinstance(item, GroupItem):
                item.items[0].x += 7
            case 5 if step % 3 == 0:
                view.zoom_by(chance.choice((-1, 1)), (chance.randrange(400), chance.randrange(300)))
            case _:
                item.move_to(item.x + chance.uniform(-50, 50), item.y + chance.uniform(-50, 50))
        settle(root)
        shown = picture()
        for one in items:
            assert one not in view.scene or one not in drawn(view) or view.stage._shown[one].x == view.stage._pixels(one)[0]
        view.stage.start_over()
        settle(root)
        assert shown == picture(), step


def test_edges_are_coarse_while_the_zoom_changes_and_smooth_afterwards(root: tk.Tk) -> None:
    view = show(root, EllipseItem(20, 20, 100, 70), LineItem([(0, 0), (90, 50)], x=150, y=20))
    wait_for(root, lambda: view.stage._rough() == [] and view.stage._rest_job is None)

    def kinds() -> list[str]:
        return [view.stage.type(number) for number in view.stage.find_withtag("item")]

    assert kinds() == ["polygon", "image", "image"]
    view.zoom_by(1)
    settle(root)
    assert "image" not in kinds() and kinds()[-1] == "line"
    wait_for(root, lambda: kinds() == ["polygon", "image", "image"])


def test_extreme_zooms_and_sizes_are_drawn(root: tk.Tk) -> None:
    view = show(root, RectItem(-5e8, -5e8, 1e9, 1e9), EllipseItem(0, 0, 1e6, 1e6), LineItem([(-1e9, 0), (1e9, 1)]), TextItem("Wide", size=900),
                TextItem("x", size=0.01), RectItem(5, 5, 0, 0, radius=50), PolygonItem([(0, 0), (0, 0), (0, 0)]), GroupItem())
    for zoom in (scene.SMALLEST, 1, scene.LARGEST):
        view.zoom = zoom
        for place in ((0, 0), (1e9, 1e9), (-1e9, -1e9)):
            view.center_on(*place)
            settle(root)
    view.center_on(-10, -10)
    settle(root)
    left, top, right, bottom = view.stage.bbox(view.stage.find_withtag("item")[0])
    assert left <= 0 and top <= 0 and right >= 400 and bottom >= 300, "a sheet over the whole view"
    view.configure(width=900, height=700)
    settle(root)
    right, bottom = view.stage.bbox(view.stage.find_withtag("item")[0])[2:]
    assert right >= view.stage.room[0] > 800 and bottom >= view.stage.room[1] > 600, "and it grows with the view"


# -- zoom and pan ------------------------------------------------------------------------------------------------------------


def test_the_wheel_with_ctrl_zooms_at_the_pointer(root: tk.Tk) -> None:
    view, told = show(root, RectItem(0, 0, 3000, 3000)), []
    view.on_zoom = told.append
    under = view.camera.to_scene(130, 70)
    wheel(view, 130, 70, state=CONTROL)
    assert view.zoom == 1.25 and view.camera.to_scene(130, 70) == pytest.approx(under) and told == [1.25]
    wheel(view, 130, 70, up=False, state=CONTROL)
    wheel(view, 130, 70, up=False, state=CONTROL)
    assert view.zoom == pytest.approx(0.8) and view.camera.to_scene(130, 70) == pytest.approx(under)
    for _ in range(30):
        wheel(view, 130, 70, up=False, state=CONTROL)
    assert view.zoom == scene.SMALLEST


def test_the_wheel_scrolls_and_with_shift_sideways(root: tk.Tk) -> None:
    view = show(root, RectItem(0, 0, 3000, 3000))
    wheel(view, 50, 50, up=False)
    assert view.camera.left == 0 and view.camera.top > 0 and view.zoom == 1
    down = view.camera.top
    wheel(view, 50, 50, up=False, state=SHIFT)
    assert view.camera.left > 0 and view.camera.top == down


def test_the_keys_zoom_and_fit(root: tk.Tk) -> None:
    view = show(root, RectItem(1000, 1000, 1500, 600, outline=""))
    at = view.stage.room[0] / 2, view.stage.room[1] / 2
    middle = view.camera.to_scene(*at)
    key(view, "plus")
    assert view.zoom == 1.25 and view.camera.to_scene(*at) == pytest.approx(middle)
    key(view, "minus")
    key(view, "minus")
    assert view.zoom == pytest.approx(0.8)
    key(view, "0")
    assert view.zoom == 1
    key(view, "f")
    left, top, right, bottom = view.camera.box_to_view((1000, 1000, 2500, 1600))
    assert 0 < left < 40 and right == pytest.approx(400 - left) and top == pytest.approx(300 - bottom)


def test_fit_before_the_window_has_a_size_waits_for_it(root: tk.Tk) -> None:
    root.geometry("800x700")
    view = SceneView(root, Scene([RectItem(0, 0, 4000, 4000)]), outlined=False, width=200, height=200)
    view.pack(fill="both", expand=True)
    view.fit(margin=0)
    settle(root)
    assert view.zoom == pytest.approx(700 / 4001, rel=0.01)


def test_the_middle_button_and_space_move_the_view(root: tk.Tk) -> None:
    box = RectItem(0, 0, 3000, 3000)
    view = show(root, box)
    drag(view, (200, 200), (150, 170), button=2)
    assert view.camera == Camera(1, 50, 30) and view.scene.selection == ()
    key(view, "space")
    assert str(view.stage.cget("cursor")) == "fleur"
    drag(view, (200, 200), (190, 190))
    assert view.camera == Camera(1, 60, 40) and places(box) == [(0, 0)] and view.scene.selection == ()
    view.stage.event_generate("<KeyRelease-space>")
    wait_for(root, lambda: not view._space)
    drag(view, (200, 200), (190, 190))
    assert places(box) == [(-10, -10)] and view.camera == Camera(1, 60, 40)


def test_the_content_cannot_be_pushed_out_of_view(root: tk.Tk) -> None:
    view = show(root, RectItem(0, 0, 100, 100, outline=""))
    view.pan(1e7, 1e7)
    assert view.camera.box_to_view((0, 0, 100, 100))[2:] == (40, 40)
    view.pan(-1e7, -1e7)
    assert view.camera.box_to_view((0, 0, 100, 100))[:2] == (360, 260)
    view.center_on(5000, 5000)
    view.pan(10, 0)
    assert view.camera.left == 4800, "it goes no further"
    view.pan(-10, 0)
    assert view.camera.left == 4790, "but it does not jump back"


def test_scroll_bars_show_when_there_is_more(root: tk.Tk) -> None:
    box = RectItem(0, 0, 800, 100, outline="")
    view = show(root, box)
    assert view.bars[0].winfo_ismapped() and not view.bars[1].winfo_ismapped()
    assert view.bars[0].get() == pytest.approx((0, 0.5))
    view._scroll(0, ("moveto", "0.25"))
    settle(root)
    assert view.camera.left == 200 and view.bars[0].get() == pytest.approx((0.25, 0.75))
    view._scroll(0, ("scroll", "-1", "units"))
    assert view.camera.left == 160
    view.center_on(400, 50)
    box.width = 100
    view.center_on(50, 50)
    settle(root)
    assert not view.bars[0].winfo_ismapped()


def test_the_variable_holds_the_zoom(root: tk.Tk) -> None:
    variable, told = tk.DoubleVar(root), []
    view = show(root, variable=variable)
    assert variable.get() == 1, "a new variable gets the zoom"
    view.on_zoom = told.append
    view.zoom = 2
    assert variable.get() == 2
    variable.set(0.5)
    assert view.zoom == 0.5 and told == [2, 0.5]
    root.setvar(str(variable), "half")
    variable.set(-4)
    assert view.zoom == 0.5 and told == [2, 0.5], "what is no zoom changes nothing"
    assert show(root, variable=tk.StringVar(root, "3")).zoom == 3
    view.destroy()
    variable.set(1.5)
    assert told == [2, 0.5] and variable.trace_info() == []


def test_see_moves_the_view_only_when_it_has_to(root: tk.Tk) -> None:
    near, far = RectItem(50, 50, 40, 40), RectItem(1000, 20, 40, 40)
    view = show(root, near, far)
    view.see(near)
    assert view.camera == Camera()
    view.see(far)
    assert view.camera.top == 0 and 0 < view.camera.to_view(1000, 0)[0] < 360


# -- choosing ------------------------------------------------------------------------------------------------------------------


def row(count: int = 3) -> list[Item]:
    return [RectItem(20 + 100 * number, 20, 60, 60, outline="") for number in range(count)]


def test_a_click_chooses_and_ctrl_and_shift_add(root: tk.Tk) -> None:
    a, b, c = row()
    view, told, heard = show(root, a, b, c), [], []
    view.on_select = told.append
    view.bind("<<SelectionChanged>>", lambda _event: heard.append(view.scene.selection))
    click(view, 40, 40)
    assert view.scene.selection == (a,) and view.stage.focus_get() is view.stage
    click(view, 40, 40)
    assert told == [(a,)], "the same again is no news"
    click(view, 140, 40, CONTROL)
    click(view, 240, 40, SHIFT)
    assert view.scene.selection == (a, b, c)
    click(view, 140, 40, SHIFT)
    assert view.scene.selection == (a, b, c), "Shift only adds"
    click(view, 140, 40, CONTROL)
    assert view.scene.selection == (a, c)
    click(view, 240, 40)
    assert view.scene.selection == (c,), "a click on one of several leaves that one"
    click(view, 200, 200)
    assert view.scene.selection == () and told == heard == [(a,), (a, b), (a, b, c), (a, c), (c,), ()]


def test_a_band_chooses_what_it_touches(root: tk.Tk) -> None:
    a, b, c = row()
    view = show(root, a, b, c)
    drag(view, (10, 200), (100, 50), (130, 60), release=False)
    assert view.scene.selection == (a, b) and view.stage.coords("band") == [10, 60, 130, 200]
    view.stage.event_generate("<ButtonRelease-1>", x=130, y=60, state=0x100)
    settle(root)
    assert view.scene.selection == (a, b) and view.stage.find_withtag("band") == ()
    drag(view, (130, 200), (250, 50), state=CONTROL)
    assert view.scene.selection == (a, c), "Ctrl turns around what the band touches"
    drag(view, (130, 200), (150, 50), state=SHIFT)
    assert set(view.scene.selection) == {a, b, c}
    drag(view, (10, 200), (100, 50), release=False)
    key(view, "Escape")
    assert view.scene.selection == () and view._gesture is None
    drag(view, (10, 200), (100, 50), state=SHIFT, release=False)
    key(view, "Escape")
    assert view.scene.selection == ()


def test_what_is_not_selectable_is_left_alone(root: tk.Tk) -> None:
    back = RectItem(0, 0, 400, 300, selectable=False, movable=False, outline="")
    loose = RectItem(20, 20, 60, 60, selectable=False)
    a = RectItem(120, 20, 60, 60)
    view = show(root, back, loose, a)
    drag(view, (110, 200), (150, 50))
    assert view.scene.selection == (a,), "a band begins on a backdrop"
    drag(view, (40, 40), (50, 60))
    assert places(loose, back) == [(30, 40), (0, 0)] and view.scene.selection == (a,)
    with pytest.raises(ValueError, match="not selectable"):
        view.scene.select(back)
    view.scene.select_all()
    assert view.scene.selection == (a,)
    a.selectable = False
    assert view.scene.selection == ()
    a.selectable = True
    view.scene.select(a)
    a.visible = False
    assert view.scene.selection == ()


def test_removing_a_chosen_item_tells(root: tk.Tk) -> None:
    a, b, c = row()
    view, told = show(root, a, b, c), []
    view.scene.select([a, b])
    view.on_select = told.append
    view.scene.remove(a)
    view.scene.remove(c)
    view.scene.clear()
    settle(root)
    assert told == [(b,), ()] and view.stage.find_withtag("item") == () and view.stage.find_withtag("mark") == ()


def test_the_keyboard_chooses_and_opens(root: tk.Tk) -> None:
    a, b, c = row()
    view, opened = show(root, a, b, c), []
    view.on_open = opened.append
    key(view, "Next")
    assert view.scene.selection == (a,)
    key(view, "Next")
    key(view, "Next", SHIFT)
    assert view.scene.selection == (b, c)
    key(view, "Return")
    assert opened == [], "which of the two?"
    key(view, "Next")
    key(view, "Prior")
    assert view.scene.selection == (c,), "it goes round at the ends"
    key(view, "Home")
    key(view, "Return")
    assert opened == [a]
    key(view, "a", CONTROL)
    assert set(view.scene.selection) == {a, b, c}
    key(view, "Escape")
    assert view.scene.selection == ()


def test_a_double_click_opens_once(root: tk.Tk) -> None:
    a, b, _c = row()
    view, opened, heard = show(root, a, b), [], []
    view.on_open = opened.append
    view.bind("<<ItemOpened>>", lambda _event: heard.append(1))
    when = next(CLOCK)
    for number in range(3):
        view.stage.event_generate("<ButtonPress-1>", x=140, y=40, time=when + 50 * number)
        view.stage.event_generate("<ButtonRelease-1>", x=140, y=40, state=0x100, time=when + 50 * number + 10)
    settle(root)
    assert opened == [b] and heard == [1] and view.scene.selection == (b,), "a third click is no second double click"


# -- moving --------------------------------------------------------------------------------------------------------------------


def test_dragging_moves_everything_chosen_as_one_step(root: tk.Tk) -> None:
    a, b, c = row()
    view, moved, heard = show(root, a, b, c), [], []
    view.on_move = moved.append
    view.bind("<<ItemsMoved>>", lambda _event: heard.append(1))
    view.scene.select([a, b])
    drag(view, (40, 40), (60, 50), (70, 45), release=False)
    assert places(a, b, c) == [(50, 25), (150, 25), (220, 20)] and moved == [], "it shows at once and is told at the end"
    assert view.stage.bbox("item")[0] == pytest.approx(50, abs=1)
    view.stage.event_generate("<ButtonRelease-1>", x=70, y=45, state=0x100)
    settle(root)
    assert moved == [(a, b)] and heard == [1] and view.scene.selection == (a, b)
    assert view.scene.undo() and places(a, b) == [(20, 20), (120, 20)]
    assert view.scene.redo() and places(a, b) == [(50, 25), (150, 25)] and moved == [(a, b)] * 3
    assert len(view.scene.history) == 1


def test_a_drag_at_another_zoom_follows_the_pointer(root: tk.Tk) -> None:
    a = RectItem(20, 20, 60, 60)
    view = show(root, a, zoom=2.0)
    drag(view, (100, 100), (140, 120))
    assert places(a) == [(40, 30)]


def test_a_shaky_click_and_an_escaped_drag_move_nothing(root: tk.Tk) -> None:
    a, b, _c = row()
    view, moved = show(root, a, b), []
    view.on_move = moved.append
    drag(view, (40, 40), (42, 41))
    assert places(a) == [(20, 20)]
    drag(view, (40, 40), (90, 90), release=False)
    key(view, "Right")
    key(view, "Escape")
    assert places(a) == [(20, 20)] and view.scene.selection == (a,)
    view.stage.event_generate("<Motion>", x=120, y=120, state=0x100)
    view.stage.event_generate("<ButtonRelease-1>", x=120, y=120, state=0x100)
    drag(view, (40, 40), (90, 90), (40, 40))
    assert places(a) == [(20, 20)] and moved == [] and not view.scene.history.can_undo


def test_what_is_not_movable_stays(root: tk.Tk) -> None:
    fixed, loose = RectItem(20, 20, 60, 60, movable=False), RectItem(120, 20, 60, 60)
    view = show(root, fixed, loose)
    drag(view, (40, 40), (90, 90))
    view.scene.select([fixed, loose])
    drag(view, (140, 40), (150, 40))
    key(view, "Down")
    assert places(fixed, loose) == [(20, 20), (130, 21)]


def test_the_grid_holds_the_item_under_the_pointer(root: tk.Tk) -> None:
    a, b = RectItem(23, 20, 60, 60), RectItem(130, 27, 60, 60)
    view = show(root, a, b, grid_step=10)
    view.scene.select([a, b])
    drag(view, (40, 40), (58, 53))
    assert places(a, b) == [(40, 30), (147, 37)], "the other one keeps its distance"
    assert len(view.stage.find_withtag("grid")) > 20
    view.snap = False
    drag(view, (60, 60), (63, 64))
    assert places(a) == [(43, 34)]
    view.show_grid = False
    settle(root)
    assert view.stage.find_withtag("grid") == ()


def test_arrows_move_what_is_chosen_and_are_one_step(root: tk.Tk) -> None:
    a, b, _c = row()
    view = show(root, a, b)
    view.scene.select(a)
    for name, state in (("Right", 0), ("Right", 0), ("Down", SHIFT), ("Up", 0), ("Left", 0)):
        key(view, name, state)
    assert places(a, b) == [(21, 29), (120, 20)] and len(view.scene.history) == 1
    key(view, "z", CONTROL)
    assert places(a) == [(20, 20)]
    key(view, "y", CONTROL)
    assert places(a) == [(21, 29)]
    key(view, "Z", CONTROL)
    key(view, "z", CONTROL)
    key(view, "Z", CONTROL | SHIFT)
    assert places(a) == [(21, 29)]
    view.scene.select()
    key(view, "Left")
    assert view.camera.left == -40 and places(a) == [(21, 29)], "with nothing chosen they move the view"
    view.scene.select(a)
    key(view, "Right", CONTROL)
    assert view.camera.left == 0 and places(a) == [(21, 29)]


def test_arrows_go_from_line_to_line_of_the_grid(root: tk.Tk) -> None:
    a = RectItem(27, 20, 60, 60)
    view = show(root, a, grid_step=10)
    view.scene.select(a)
    seen = []
    for name in ("Right", "Right", "Left", "Down", "Up"):
        key(view, name)
        seen += places(a)
    assert seen == [(30, 20), (40, 20), (30, 20), (30, 30), (30, 20)]


def test_a_drag_over_the_edge_takes_the_view_along(root: tk.Tk) -> None:
    a = RectItem(300, 100, 60, 60, outline="")
    view = show(root, a, RectItem(0, 0, 3000, 200, selectable=False, movable=False, order=-1))
    drag(view, (320, 120), (420, 120), release=False)
    wait_for(root, lambda: view.camera.left > 100)
    assert a.x == pytest.approx(300 + 100 + view.camera.left), "the item stays under the pointer"
    view.stage.event_generate("<ButtonRelease-1>", x=420, y=120, state=0x100)
    still = view.camera
    root.after(120)
    settle(root)
    assert view.camera == still and view._scroll_job is None


def test_a_display_that_draws_slowly_still_gets_to_other_work(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    view = show(root, RectItem(300, 100, 60, 60), RectItem(0, 0, 30_000, 200, selectable=False, movable=False, order=-1))
    paint, steps = RectItem.paint, []

    def slow(self: RectItem, painter: scene.Painter) -> None:
        steps.append(1)
        assert len(steps) < 60, "update() never comes back"
        root.after(25)
        paint(self, painter)

    view.stage.start_over()
    monkeypatch.setattr(RectItem, "paint", slow)
    monkeypatch.setattr(scene.Painter, "start", lambda self, x, y, start=scene.Painter.start: (start(self, x, y), setattr(self, "_cut", True))[0])
    drag(view, (320, 120), (420, 120), release=False)
    root.update()
    assert view._gesture is not None
    view.cancel()


def test_a_button_let_go_out_of_sight_ends_the_drag(root: tk.Tk) -> None:
    a, _b, _c = row()
    view, moved = show(root, a), []
    view.on_move = moved.append
    drag(view, (40, 40), (60, 60), release=False)
    view.stage.event_generate("<Motion>", x=200, y=200)
    settle(root)
    assert places(a) == [(40, 40)] and moved == [(a,)] and view._gesture is None


def test_a_view_that_is_hidden_during_a_drag_puts_everything_back(root: tk.Tk) -> None:
    a, _b, _c = row()
    view = show(root, a)
    drag(view, (40, 40), (90, 80), release=False)
    assert places(a) == [(70, 60)] and view._gesture is not None
    view.pack_forget()
    settle(root)
    assert places(a) == [(20, 20)] and view._gesture is None and not view.scene.history.can_undo


def test_the_history_of_the_program_can_be_shared(root: tk.Tk) -> None:
    history = undo.UndoManager(root, bind_keys=False)
    made = Scene(history=history)
    box = made.add(RectItem())
    history.record("Add box", undo=lambda: made.remove(box), redo=lambda: made.add(box))
    made.move(box, 5, 5)
    made.move([], 5, 5)
    made.move(box, 0, 0)
    assert len(history) == 2, "what moves nothing is no step"
    history.undo()
    history.undo()
    assert len(made) == 0
    history.redo()
    history.redo()
    assert made.items == (box,) and places(box) == [(5, 5)]
    made.move(box, 1e9, 0)
    assert box.x == 1e9, "as far as places reach"
    with pytest.raises(ValueError):
        made.move(box, math.nan, 0)
    with pytest.raises(ValueError, match="not in this scene"):
        made.move(RectItem(), 1, 1)


# -- resizing ------------------------------------------------------------------------------------------------------------------


def grip(view: SceneView, name: str) -> tuple[int, int]:
    x, y = view.grips()[name]
    return round(x), round(y)


def pull(view: SceneView, name: str, across: int, down: int, state: int = 0, **options: Any) -> None:
    x, y = grip(view, name)
    drag(view, (x, y), (x + across // 2, y + down // 2), (x + across, y + down), state=state, **options)


def test_a_single_chosen_item_has_handles_that_resize_it(root: tk.Tk) -> None:
    a, b = RectItem(100, 100, 100, 50, outline=""), RectItem(300, 100, 50, 50)
    view, told, heard = show(root, a, b), [], []
    view.on_resize = told.append
    view.bind("<<ItemResized>>", lambda _event: heard.append(1))
    assert view.grips() == {}
    view.scene.select(a)
    settle(root)
    assert set(view.grips()) == set(scene.BOX_HANDLES) and len(view.stage.find_withtag("handle")) == 8
    pull(view, "se", 20, 10)
    assert a.scene_box == (100, 100, 220, 160) and told == [a] and heard == [1]
    pull(view, "nw", 10, 20)
    assert a.scene_box == (110, 120, 220, 160)
    pull(view, "w", -20, 50)
    assert a.scene_box == (90, 120, 220, 160)
    view.scene.undo()
    view.scene.undo()
    view.scene.undo()
    assert a.scene_box == (100, 100, 200, 150) and told == [a] * 6
    pull(view, "se", 100, 0, state=SHIFT)
    assert a.scene_box == (100, 100, 300, 200), "in proportion"
    view.scene.select([a, b])
    settle(root)
    assert view.grips() == {} and view.stage.find_withtag("handle") == ()


def test_a_resize_can_be_escaped_and_goes_to_the_grid(root: tk.Tk) -> None:
    a = RectItem(100, 100, 100, 50, outline="")
    view = show(root, a, grid_step=20)
    view.scene.select(a)
    pull(view, "se", 33, 28, release=False)
    assert a.scene_box == (100, 100, 240, 180)
    key(view, "Escape")
    assert a.scene_box == (100, 100, 200, 150) and not view.scene.history.can_undo
    key(view, "Right", CONTROL | SHIFT)
    key(view, "Down", CONTROL | SHIFT)
    assert a.scene_box == (100, 100, 220, 180) and len(view.scene.history) == 1, "from 150 the nearest line to 170 is 180"
    view.scene.undo()
    assert a.scene_box == (100, 100, 200, 150)


def test_a_key_that_resizes_leaves_the_other_direction_alone(root: tk.Tk) -> None:
    box, line = RectItem(0, 0, 100, 50), LineItem([(0, 0), (30, 33)], x=0, y=100)
    view = show(root, box, line, grid_step=20)
    view.scene.select(box)
    key(view, "Right", CONTROL | SHIFT)
    assert (box.width, box.height) == (120, 50)
    box.width = 90
    key(view, "Down", CONTROL | SHIFT)
    assert box.width == 90 and box.height in (60, 80)
    view.scene.select(line)
    key(view, "Right", CONTROL | SHIFT)
    assert line.points[1][0] in (40, 60) and line.points[1][1] == 33


def test_undoing_a_resize_leaves_an_item_alone_that_went_to_another_scene() -> None:
    box = RectItem(0, 0, 100, 50)
    first, second = Scene([box]), Scene()
    first.resize(box, 0, 0, 200, 80)
    first.remove(box)
    first.undo()
    assert (box.width, box.height) == (200, 80), "it is in no scene"
    second.add(box)
    first.redo()
    first.undo()
    assert (box.width, box.height) == (200, 80)


def test_a_line_has_a_handle_on_each_point_and_text_only_at_its_sides(root: tk.Tk) -> None:
    line, text = LineItem([(0, 0), (100, 0)], x=50, y=50), TextItem("one two three", 50, 150)
    view = show(root, line, text)
    view.scene.select(line)
    pull(view, "1", 10, 40)
    assert line.points == ((0, 0), (110, 40)) and places(line) == [(50, 50)]
    key(view, "Up", CONTROL | SHIFT)
    assert line.points[1] == (110, 39)
    view.scene.select(text)
    assert set(view.grips()) == {"w", "e"}
    pull(view, "e", -(round(text.box()[2]) - 45), 30)
    assert text.width == pytest.approx(45, abs=3) and len(text.layout()[0]) == 3
    many = LineItem([(number, number % 7) for number in range(200)], x=100, y=100)
    view.scene.add(many)
    view.scene.select(many)
    pull(view, "se", 199, 0)
    assert many.box()[2] == pytest.approx(398)


# -- two views, other scenes and the state -----------------------------------------------------------------------------------


def test_two_views_show_one_scene(root: tk.Tk) -> None:
    a, b, _c = row()
    first = show(root, a, b)
    second = SceneView(root, first.scene, outlined=False, width=300, height=200, zoom=0.5)
    second.pack()
    settle(root)
    told: list[str] = []
    for name, view in (("first", first), ("second", second)):
        view.on_select = lambda _items, name=name: told.append(f"{name} select")
        view.on_move = lambda _items, name=name: told.append(f"{name} move")
        view.on_open = lambda _item, name=name: told.append(f"{name} open")
    drag(first, (40, 40), (60, 60))
    assert told == ["first select", "second select", "first move", "second move"]
    assert second.stage.bbox("item")[0] == pytest.approx(20, abs=1) and len(second.stage.find_withtag("mark")) == 1
    key(second, "Return")
    assert told[-1] == "second open" and told.count("first open") == 0
    first.zoom = 3
    assert second.zoom == 0.5
    first.destroy()
    drag(second, (25, 25), (35, 25))
    assert places(a) == [(60, 40)] and first.scene._views == [second]


def test_a_callback_that_fails_does_not_keep_the_news_from_the_other_view(root: tk.Tk) -> None:
    a, _b, _c = row()
    first = show(root, a)
    second = SceneView(root, first.scene)
    told: list[Any] = []
    first.on_select = lambda items: items[5]
    second.on_select = told.append
    first.scene.select(a)
    assert told == [(a,)] and [type(error) for error in root.errors] == [IndexError]  # type: ignore[attr-defined]
    root.errors.clear()  # type: ignore[attr-defined]


def test_a_callback_that_chooses_something_else_leaves_every_view_with_the_last_news(root: tk.Tk) -> None:
    a, b, _c = row()
    first = show(root, a, b)
    second = SceneView(root, first.scene)
    told: list[Any] = []
    first.on_select = lambda items: first.scene.select(b) if items == (a,) else None
    second.on_select = told.append
    first.scene.select(a)
    assert first.scene.selection == (b,) and told == [(b,)]
    first.on_select = None
    first.scene.select([a, b])
    assert told[1:] == [(a, b)]


def test_another_scene_can_be_shown(root: tk.Tk) -> None:
    a, b = RectItem(20, 20, 60, 60), RectItem(20, 20, 60, 60)
    view = show(root, a)
    old = view.scene
    drag(view, (40, 40), (60, 60), release=False)
    view.scene = Scene([b])
    settle(root)
    assert places(a) == [(20, 20)] and drawn(view) == {b} and old._views == []
    a.x = 200
    settle(root)
    assert drawn(view) == {b}
    with pytest.raises(TypeError):
        view.scene = None  # type: ignore[assignment]


def test_a_disabled_view_ignores_the_person(root: tk.Tk) -> None:
    a = RectItem(20, 20, 60, 60, fill="#000000", outline="")
    view, told = show(root, a, state="disabled"), []
    view.on_select = view.on_open = view.on_zoom = told.append  # type: ignore[assignment]
    drag(view, (40, 40), (90, 90))
    wheel(view, 40, 40, state=CONTROL)
    view.stage.event_generate("<KeyPress-plus>")
    drag(view, (40, 40), (90, 90), button=2)
    assert places(a) == [(20, 20)] and view.camera == Camera() and told == [] and str(view.stage.cget("takefocus")) == "0"
    assert "#000000" not in colours(view, "item", "fill"), "and is pale"
    a.x = 25
    view.scene.select(a)
    settle(root)
    assert view.stage.find_withtag("handle") == () and view.cget("state") == "disabled"
    view.configure(state="normal")
    settle(root)
    assert colours(view, "item", "fill") == {"#000000"}
    drag(view, (40, 40), (90, 90), release=False)
    view.configure(state="disabled")
    assert places(a) == [(25, 20)] and view._gesture is None, "disabling puts back what is being dragged"
    with pytest.raises(ValueError, match="state"):
        view.configure(state="off")


def test_keys_of_the_program_are_left_to_it(root: tk.Tk) -> None:
    view, heard = show(root, *row()), []
    for sequence in ("<Alt-f>", "<Control-s>", "<Escape>", "<F5>"):
        root.bind(sequence, lambda _event, sequence=sequence: heard.append(sequence))
    view.pan(5, 0)
    before = view.camera
    key(view, "f", 0x8)
    key(view, "s", CONTROL)
    key(view, "Escape")
    key(view, "F5")
    assert heard == ["<Alt-f>", "<Control-s>", "<Escape>", "<F5>"] and view.camera == before


# -- pictures ------------------------------------------------------------------------------------------------------------------


def test_a_photo_has_its_size_and_is_scaled(root: tk.Tk) -> None:
    photo = tk.PhotoImage(master=root, width=40, height=20)
    photo.put("#ff0000", to=(0, 0, 20, 20))
    photo.put("#0000ff", to=(20, 0, 40, 20))
    item = PictureItem(photo, 10, 10)
    view = show(root, item, PictureItem(photo, 10, 100, width=80))
    assert item.box() == (0, 0, 40, 20) and view.scene.items[1].box() == (0, 0, 80, 40)
    view.zoom_to(3, at=(0, 0))
    settle(root)
    shown = view.stage._shown[item].held[0]
    assert (shown.width(), shown.height()) == (120, 60) and shown.get(50, 30) == (255, 0, 0) and shown.get(70, 30) == (0, 0, 255)
    view.zoom_to(60, at=(0, 0))
    view.camera = Camera(60, 27, 18)  # the colours meet at 30
    settle(root)
    shown = view.stage._shown[item].held[0]
    assert shown.width() <= 400 and shown.height() <= 300 and shown.get(178, 100) == (255, 0, 0) and shown.get(182, 100) == (0, 0, 255), "only the part in view"
    with pytest.raises(ValueError, match="PhotoImage"):
        view.scene.to_dict()


@pytest.mark.parametrize("engine", ["pillow", "tk"])
def test_a_file_is_read_in_the_background_and_shared(root: tk.Tk, engine: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if engine == "pillow":
        pytest.importorskip("PIL")
    else:
        monkeypatch.setattr(imageview, "has_pillow", lambda: False)
    photo = tk.PhotoImage(master=root, width=60, height=30)
    photo.put("#00ff00", to=(0, 0, 60, 30))
    path = tmp_path / "green.png"
    photo.write(str(path), format="png")
    first, second = PictureItem(str(path), 10, 10), PictureItem(path, 10, 100, height=60)
    bad = PictureItem(str(tmp_path / "none.png"), 200, 10)
    view = show(root, first, second, bad)
    wait_for(root, lambda: first.box()[2] == 60 and bad.error != "")
    settle(root)
    assert second.box() == (0, 0, 120, 60) and first.file() is second.file() and "none.png" in bad.error
    wait_for(root, lambda: view.stage._rough() == [])
    assert view.stage._shown[second].held[0].get(60, 30) == (0, 255, 0) and view.scene.item_at(120, 150) is second
    assert colours(view, "item", "fill") >= {look.colours(root)["surface_alt"]}, "a box in place of the one that is missing"
    assert view.scene.to_dict()["items"][0]["source"] == str(path)


# -- the end of things -------------------------------------------------------------------------------------------------------


def test_nothing_outlives_the_view(root: tk.Tk) -> None:
    theme.attach(root, {"style": "modern"})
    look.later(root, lambda: None)
    settle(root)
    jobs = set(root.tk.splitlist(root.tk.call("after", "info")))
    made = Scene([RectItem(20, 20, 60, 60), EllipseItem(100, 100, 50, 50)])
    view = SceneView(root, made, grid_step=10, variable=tk.DoubleVar(root))
    view.pack()
    settle(root)
    view.zoom = 1.5
    drag(view, (50, 50), (600, 60), release=False)
    key(view, "space")
    view.stage.event_generate("<KeyRelease-space>")
    held = weakref.ref(view), weakref.ref(view.stage)
    view.destroy()
    del view
    settle(root)
    assert set(root.tk.splitlist(root.tk.call("after", "info"))) <= jobs and made._views == []
    gc.collect()
    assert [ref() for ref in held] == [None, None]
    made.items[0].x = 5
    made.move(made.items[0], 5, 5)


@pytest.mark.parametrize("when", ["select", "move", "band", "open", "zoom"])
def test_a_callback_may_close_the_view(root: tk.Tk, when: str) -> None:
    a, b, _c = row()
    view = show(root, a, b)

    def close(_what: Any) -> None:
        view.destroy()

    if when in ("select", "band"):
        view.on_select = close
    else:
        setattr(view, f"on_{when}", close)
    with pytest.raises(tk.TclError):  # the helper goes on with a window that is gone; the view itself reports no error
        if when == "band":
            drag(view, (10, 200), (100, 50), (500, 50))
        elif when == "zoom":
            view.stage.event_generate("<Button-4>", x=5, y=5, state=CONTROL)
        elif when == "open":
            view.scene.select(a)
            key(view, "Return")
        else:
            drag(view, (40, 40), (90, 90))
        view.stage.winfo_width()
    root.update()
    assert not look.alive(view)


def test_items_may_go_and_styles_change_in_the_middle_of_a_drag(root: tk.Tk) -> None:
    a, b, c = row()
    view, moved = show(root, a, b, c, style="modern"), []
    view.on_move = moved.append
    view.scene.select([a, b])
    drag(view, (40, 40), (60, 60), release=False)
    view.scene.remove(a)
    for style in (*CLASSIC, "modern"):
        theme.attach(root).set_style(style)
        settle(root)
    view.stage.event_generate("<Motion>", x=70, y=60, state=0x100)
    view.stage.event_generate("<ButtonRelease-1>", x=70, y=60, state=0x100)
    settle(root)
    assert places(a, b) == [(40, 40), (150, 40)] and moved == [(b,)]
    view.scene.select(c)
    settle(root)
    drag(view, (240, 40), (260, 60), release=False)
    view.scene.clear()
    view.stage.event_generate("<ButtonRelease-1>", x=260, y=60, state=0x100)
    settle(root)
    assert moved == [(b,)] and view._gesture is None


# -- the styles ----------------------------------------------------------------------------------------------------------------


def boxes(root: tk.Tk, view: SceneView) -> set[tuple[str, str, str]]:
    """The fill, the outline and the relief of every box the view draws anew."""
    root.update()
    root.__dict__.setdefault("_tkrad_paint", {}).clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    view.stage.start_over()
    settle(root)
    return {(name[4], name[5], name[-3]) for name in root.__dict__["_tkrad_paint"] if name[0] == "box"}


@pytest.mark.parametrize("style", CLASSIC)
def test_a_classic_view_is_a_white_field_that_lies_in_with_raised_handles(root: tk.Tk, style: str) -> None:
    view = show(root, RectItem(20, 20, 80, 80), style=style, outlined=True)
    other = tk.Entry(root)
    other.pack()
    other.focus_force()
    settle(root)
    p = look.colours(root)
    assert view.backing is not None and view.backing.relief == "sunken" and str(view.stage.cget("background")) == p["surface"] == "#ffffff"
    assert view.backing._look is not None and view.backing._look[2] <= look.px(root, 1), "no line around it at rest"
    view.scene.select(view.scene.items)
    settle(root)
    assert boxes(root, view) == {(p["window"], "", "raised")}, "the handles"
    assert colours(view, "mark", "outline") == {p["text_muted"]}
    view.stage.focus_force()
    settle(root)
    focus = look.style_colour(root, "focus", p["accent"])
    assert colours(view, "mark", "outline") == {focus} and view.backing._look[1:3] == (focus, look.px(root, 2))
    drag(view, (200, 200), (250, 250), release=False)
    assert colours(view, "band", "outline") == {p["text"]} and view.stage.itemcget("band", "dash") != "" and view.stage.itemcget("band", "fill") == ""


def test_the_modern_view_has_white_handles_with_an_accent_line_and_follows_the_mode(root: tk.Tk) -> None:
    theme.attach(root, {"style": "modern", "mode": "light"})
    view = show(root, RectItem(20, 20, 80, 80, fill="surface_alt", outline=""), outlined=True)
    view.scene.select(view.scene.items)
    view.stage.focus_force()
    settle(root)
    p = look.colours(root)
    assert boxes(root, view) == {(p["surface"], p["accent"], "")} and colours(view, "item", "fill") == {p["surface_alt"]}
    theme.attach(root).set_mode("dark")
    settle(root)
    dark = look.colours(root)
    assert dark != p and colours(view, "item", "fill") == {dark["surface_alt"]} and str(view.stage.cget("background")) == dark["surface"]
