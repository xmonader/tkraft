"""TreeMap: the squarified layout as a pure function, and the control driven by events under a real display."""

import itertools
import math
import random
import tkinter as tk
from typing import Any

import pytest

from tkraft import look, theme, treemap

STYLES = ("win95", "beos")
DATA = [
    {"name": "src", "children": [
        {"name": "core", "children": [{"name": "ctl.py", "value": 30}, {"name": "look.py", "value": 20}]},
        {"name": "paint.py", "value": 40},
    ]},
    {"name": "tests", "children": [{"name": "a.py", "value": 25}, {"name": "b.py", "value": 15}]},
    {"name": "README", "value": 20},
    {"name": "empty", "value": 0},
]


# -- the layout -------------------------------------------------------------------------------------------------


def leaves(*values: float) -> list[treemap.Item]:
    return [treemap.Item(f"n{number}", value) for number, value in enumerate(values)]


def check_layout(values: list[float], width: float, height: float) -> list[treemap.Rect]:
    rects = treemap.layout(leaves(*values), width, height)
    positive = [value for value in values if value > 0]
    assert len(rects) == len(positive)
    for rect in rects:
        assert rect.x >= -1e-9 and rect.y >= -1e-9 and rect.x + rect.width <= width + 1e-6 and rect.y + rect.height <= height + 1e-6
        assert rect.width * rect.height == pytest.approx(rect.item.value / sum(positive) * width * height, rel=1e-6)
    for one, two in itertools.combinations(rects, 2):
        across = min(one.x + one.width, two.x + two.width) - max(one.x, two.x)
        down = min(one.y + one.height, two.y + two.height) - max(one.y, two.y)
        assert across <= 1e-6 or down <= 1e-6, (one, two)
    return rects


def test_areas_are_proportional_and_tiles_neither_overlap_nor_leave_the_bounds() -> None:
    source = random.Random(7)
    for _ in range(60):
        values = [source.choice((0, source.uniform(0.1, 5), source.uniform(10, 1000))) for _ in range(source.randint(1, 30))]
        check_layout(values, source.uniform(20, 900), source.uniform(20, 900))


def test_the_tiles_are_near_squares() -> None:
    rects = check_layout([6, 6, 4, 3, 2, 2, 1], 600, 400)  # the example of the paper on squarified tree maps
    assert max(max(r.width / r.height, r.height / r.width) for r in rects) < 3


def test_the_order_is_largest_first_and_equal_values_keep_the_order_given() -> None:
    items = leaves(1, 5, 0, 5, 9)
    first = treemap.layout(items, 400, 300)
    assert [r.index for r in first] == [4, 1, 3, 0] and first == treemap.layout(items, 400, 300)
    assert (first[0].x, first[0].y) == (0, 0)


def test_zero_values_and_empty_groups_are_left_out_and_extremes_do_not_fail() -> None:
    assert treemap.layout([], 100, 100) == []
    assert treemap.layout(leaves(0, 0), 100, 100) == []
    assert treemap.layout([treemap.Item("g", children=()), treemap.Item("x", 1)], 10, 10)[0].index == 1
    assert treemap.layout(leaves(3), 0, 100) == []
    assert [r.index for r in treemap.layout(leaves(1e300, 1e-300), 100, 100)][0] == 0
    assert len(treemap.layout(leaves(*[1.0] * 3000), 800, 600)) == 3000


def test_a_group_is_worth_the_sum_of_its_children() -> None:
    src = treemap.items(DATA)[0]
    assert src.value == 90 and src.children[0].value == 50
    assert treemap.layout(DATA, 100, 100)[0].item.name == "src"


@pytest.mark.parametrize(("data", "error", "words"), [
    ([{"name": "a", "value": -1}], ValueError, "value"),
    ([{"name": "a", "value": math.nan}], ValueError, "value"),
    ([{"name": "a", "value": math.inf}], ValueError, "value"),
    ([{"name": "a", "value": "3"}], TypeError, "value"),
    ([{"name": "a", "value": True}], TypeError, "value"),
    ([{"name": "a"}], ValueError, "value"),
    ([{"value": 1}], ValueError, "name"),
    ([{"name": "", "value": 1}], ValueError, "name"),
    ([{"name": 3, "value": 1}], TypeError, "name"),
    ([{"name": "a", "value": 1}, {"name": "a", "value": 2}], ValueError, "twice"),
    ([{"name": "a", "value": 5, "children": [{"name": "b", "value": 1}]}], ValueError, "sum"),
    ([{"name": "a", "value": 1, "size": 2}], ValueError, "size"),
    ([{"name": "a", "value": 1e308}, {"name": "b", "value": 1e308}], ValueError, "large"),
    ([{"name": "g", "children": 4}], TypeError, "children"),
    ("abc", TypeError, "items"),
    ([7], TypeError, "item"),
])
def test_bad_items_are_refused(data: Any, error: type[Exception], words: str) -> None:
    with pytest.raises(error, match=words):
        treemap.items(data)


def test_items_nested_too_deep_and_bad_sizes_are_refused() -> None:
    loop: dict[str, Any] = {"name": "a", "children": []}
    loop["children"].append(loop)
    with pytest.raises(ValueError, match="deep"):
        treemap.items([loop])
    for width in (-1, math.nan, "3"):
        with pytest.raises((ValueError, TypeError), match="width"):
            treemap.layout(leaves(1), width, 10)  # type: ignore[arg-type]


# -- the control ------------------------------------------------------------------------------------------------


def make(root: tk.Tk, **options: Any) -> Any:
    root.deiconify()
    options.setdefault("width", 600)
    options.setdefault("height", 400)
    options.setdefault("items", DATA)
    view = treemap.TreeMap(root, **options)
    view.pack()
    view.update()
    view.focus_force()
    view.update()
    return view


def centre(view: Any, path: tuple[str, ...]) -> tuple[int, int]:
    x, y, width, height = view.area_of(path)
    return x + width // 2, y + height // 2


def click(view: Any, path: tuple[str, ...], time: int = 1000) -> None:
    x, y = centre(view, path)
    view.event_generate("<ButtonPress-1>", x=x, y=y, time=time)
    view.event_generate("<ButtonRelease-1>", x=x, y=y, time=time + 10)
    view.update()


def double(view: Any, path: tuple[str, ...]) -> None:
    """Two presses close in time and place, which Tk reads as a double click."""
    x, y = centre(view, path)
    for time in (20000, 20100):
        view.event_generate("<ButtonPress-1>", x=x, y=y, time=time)
        view.event_generate("<ButtonRelease-1>", x=x, y=y, time=time + 10)
    view.update()


def key(view: Any, name: str) -> None:
    view.event_generate(f"<KeyPress-{name}>")
    view.update()


def heard(view: Any) -> list[str]:
    events: list[str] = []
    view.bind("<<Changed>>", lambda _e: events.append("changed"), add="+")
    view.bind("<<Zoomed>>", lambda _e: events.append("zoomed"), add="+")
    return events


def texts(view: Any) -> list[str]:
    return [view.itemcget(item, "text") for item in view.find_withtag("label")]


def test_it_starts_at_the_top_with_nothing_chosen_and_draws_labels(tk_root: tk.Tk) -> None:
    view = make(tk_root)
    assert view.value == () and view.zoom == () and view.trail.path == ["All"]
    assert {"paint.py", "README", "a.py"} <= set(texts(view)) and any(t.startswith("src") for t in texts(view))
    assert view.area_of(("empty",)) is None and view.area_of(("nothing",)) is None
    x, y, width, height = view.area_of(("src",), whole=True)
    ix, iy, iw, ih = view.area_of(("src", "core"), whole=True)
    assert x <= ix and y < iy and ix + iw <= x + width and iy + ih <= y + height


def test_depth_says_how_many_levels_are_shown(tk_root: tk.Tk) -> None:
    view = make(tk_root, depth=1)
    assert view.area_of(("src",)) and view.area_of(("src", "paint.py")) is None
    view.depth = 3
    view.update()
    assert view.area_of(("src", "core", "ctl.py"))


def test_labels_that_do_not_fit_are_cut_or_left_out(tk_root: tk.Tk) -> None:
    data = [{"name": "a very long name " * 5, "value": 50}, {"name": "big", "value": 50}, {"name": "speck", "value": 0.05}]
    view = make(tk_root, items=data, width=300, height=200)
    drawn = texts(view)
    assert any(t.endswith("\u2026") and t.startswith("a very") for t in drawn)
    assert not any(t.startswith("speck") or t.startswith("sp\u2026") for t in drawn)
    for item in view.find_withtag("label"):
        left, top, right, bottom = view.bbox(item)
        cell = next(c for c in view.find_withtag("cell") if set(view.gettags(c)) & set(view.gettags(item)) - {"cell", "label", "current"})
        x0, y0, x1, y1 = view.coords(cell)
        assert left >= x0 and right <= x1 + 1 and top >= y0 and bottom <= y1 + 1


def test_a_click_chooses_and_says_so_once(tk_root: tk.Tk) -> None:
    seen: list[Any] = []
    view = make(tk_root, on_change=seen.append)
    events = heard(view)
    click(view, ("src", "paint.py"))
    click(view, ("src", "paint.py"), time=9000)  # a second click, too late to be a double one
    assert view.value == ("src", "paint.py") and seen == [("src", "paint.py")] and events == ["changed"]
    x, y, width, _height = view.area_of(("tests",))
    view.event_generate("<Button-1>", x=x + width // 2, y=y + 5)  # the heading strip
    view.update()
    assert view.value == ("tests",)


def test_double_click_zooms_one_group_and_the_trail_goes_back(tk_root: tk.Tk) -> None:
    zooms: list[Any] = []
    view = make(tk_root, on_zoom=zooms.append)
    events = heard(view)
    double(view, ("src", "paint.py"))
    assert view.zoom == ("src",) and view.trail.path == ["All", "src"] and "zoomed" in events
    assert view.area_of(("tests",)) is None and view.area_of(("src", "core", "ctl.py"))
    view.trail.select(0)
    view.update()
    assert view.zoom == () and zooms == [("src",), ()]


def test_a_click_on_the_trail_with_the_mouse_goes_up(tk_root: tk.Tk) -> None:
    view = make(tk_root)
    view.zoom_to(("src", "core"))
    view.update()
    left, right, _index = view.trail._boxes[0]
    view.trail.event_generate("<ButtonRelease-1>", x=int((left + right) / 2), y=view.trail.winfo_height() // 2)
    view.update()
    assert view.zoom == () and view.focus_get() is view


def test_a_click_beside_the_trail_leaves_the_keyboard_with_the_map(tk_root: tk.Tk) -> None:
    view = make(tk_root)
    for sequence in ("<Button-1>", "<ButtonRelease-1>"):
        view.trail.event_generate(sequence, x=view.trail.winfo_width() - 5, y=view.trail.winfo_height() // 2)
    view.update()
    assert view.focus_get() is view


def test_arrows_move_to_neighbours_and_reach_every_tile(tk_root: tk.Tk) -> None:
    view = make(tk_root)
    key(view, "Right")
    assert view.value != ()
    seen, queue = {view.value}, [view.value]
    while queue:
        start = queue.pop()
        for name, axis, sign in (("Left", 0, -1), ("Right", 0, 1), ("Up", 1, -1), ("Down", 1, 1)):
            view.value = start
            view.update()
            key(view, name)
            if view.value != start:
                assert (centre(view, view.value)[axis] - centre(view, start)[axis]) * sign > 0, (start, name, view.value)
            if view.value not in seen:
                seen.add(view.value)
                queue.append(view.value)
    assert {("src",), ("tests",), ("README",), ("src", "paint.py"), ("tests", "a.py"), ("tests", "b.py")} <= seen


def test_home_and_end_go_to_the_first_and_last_tile(tk_root: tk.Tk) -> None:
    view = make(tk_root)
    key(view, "End")
    last = view.value
    key(view, "Home")
    assert view.value == ("src",) and last != view.value


def test_enter_zooms_in_and_backspace_goes_up_to_where_it_came_from(tk_root: tk.Tk) -> None:
    view = make(tk_root)
    view.value = ("src",)
    key(view, "Return")
    assert view.zoom == ("src",) and view.value == ()
    key(view, "BackSpace")
    assert view.zoom == () and view.value == ("src",)
    view.value = ("README",)
    key(view, "Return")  # not a group, and at the top
    assert view.zoom == ()
    key(view, "BackSpace")
    assert view.zoom == ()
    view.value = ("tests", "a.py")
    key(view, "KP_Enter")
    assert view.zoom == ("tests",) and view.value == ("tests", "a.py")


def test_setting_the_value_shows_it_and_bad_values_are_refused(tk_root: tk.Tk) -> None:
    view = make(tk_root)
    events = heard(view)
    view.zoom_to(("tests",))
    view.value = ["src", "core", "look.py"]
    view.update()
    assert view.value == ("src", "core", "look.py") and view.area_of(view.value) and events == ["zoomed", "zoomed", "changed"]
    view.value = ()
    assert view.value == ()
    with pytest.raises(ValueError, match="nothing"):
        view.value = ("nothing",)
    with pytest.raises(ValueError, match="empty"):
        view.value = ("empty",)
    with pytest.raises(TypeError, match="value"):
        view.value = "src"
    with pytest.raises(ValueError, match="group"):
        view.zoom_to(("README",))


def test_the_variable_is_kept_in_step_both_ways(tk_root: tk.Tk) -> None:
    chosen = tk.StringVar(tk_root, value="src/paint.py")
    view = make(tk_root, variable=chosen)
    assert view.value == ("src", "paint.py")
    click(view, ("README",))
    assert chosen.get() == "README"
    chosen.set("tests/b.py")
    assert view.value == ("tests", "b.py")
    chosen.set("no/such")
    assert view.value == ("tests", "b.py")
    chosen.set("")
    assert view.value == ()
    odd = treemap.TreeMap(tk_root, items=[{"name": "TCP/IP", "value": 1}], variable=chosen)
    odd.value = ("TCP/IP",)
    assert chosen.get() == "TCP\\/IP"
    odd.value = ()
    chosen.set("TCP\\/IP")
    assert odd.value == ("TCP/IP",)


def test_a_variable_read_at_the_start_calls_nobody_and_waits_for_its_item(tk_root: tk.Tk) -> None:
    seen: list[Any] = []
    deep = tk.StringVar(tk_root, value="src/core/ctl.py")
    view = make(tk_root, variable=deep, on_change=seen.append, on_zoom=seen.append)
    assert view.value == ("src", "core", "ctl.py") and view.zoom == ("src",) and seen == []
    late = tk.StringVar(tk_root, value="README")
    other = treemap.TreeMap(tk_root, variable=late)
    assert other.value == ()
    other.items = DATA
    assert other.value == ("README",)


def test_new_items_keep_what_still_exists(tk_root: tk.Tk) -> None:
    view = make(tk_root)
    view.zoom_to(("src", "core"))
    view.value = ("src", "core", "ctl.py")
    view.items = [{"name": "src", "children": [{"name": "paint.py", "value": 1}]}]
    view.update()
    assert view.zoom == ("src",) and view.value == () and view.area_of(("src", "paint.py"))
    view.items = []
    view.update()
    assert view.zoom == () and view.find_withtag("cell") == ()


def test_it_lays_out_again_when_it_is_resized(tk_root: tk.Tk) -> None:
    view = make(tk_root)
    before = view.area_of(("src",), whole=True)
    view.configure(width=900, height=500)
    view.update()
    after = view.area_of(("src",), whole=True)
    assert after[2] > before[2] and after[3] > before[3] and view.trail.winfo_width() > 800


def test_the_item_under_the_pointer_is_told_in_a_tool_tip(tk_root: tk.Tk) -> None:
    view = make(tk_root)
    events: list[str] = []
    view.bind("<<Hover>>", lambda _e: events.append(view.status), add="+")
    x, y = centre(view, ("src", "paint.py"))
    view.event_generate("<Motion>", x=x, y=y)
    assert view.hovered == ("src", "paint.py")
    assert view.tip.text() == view.status == "src \u203a paint.py: 40 (44.4% of src)"
    assert view.tip.area() == view.area_of(("src", "paint.py")) and events == [view.status]
    view.tip.show()
    assert view.tip._tip is not None
    view.event_generate("<Leave>")
    assert view.hovered is None and view.tip.text() == "" and view.tip._tip is None


def test_disabled_takes_no_input_and_is_drawn_pale(tk_root: tk.Tk) -> None:
    view = make(tk_root, state="disabled")
    events = heard(view)
    click(view, ("README",))
    double(view, ("src",))
    for name in ("Right", "Return", "BackSpace", "Home"):
        key(view, name)
    view.event_generate("<Motion>", x=centre(view, ("README",))[0], y=centre(view, ("README",))[1])
    assert view.value == () and view.zoom == () and events == [] and view.hovered is None
    assert str(view.cget("takefocus")) == "0" and str(view.trail.cget("state")) == "disabled"
    palette = look.colours(view)
    assert {view.itemcget(c, "fill") for c in view.find_withtag("cell")} == {palette["surface_alt"]}
    assert {view.itemcget(c, "fill") for c in view.find_withtag("label")} == {palette["text_disabled"]}
    view.configure(state="normal")
    view.update()
    click(view, ("README",))
    assert view.value == ("README",) and str(view.trail.cget("state")) == "normal"


@pytest.mark.parametrize(("options", "error", "words"), [
    ({"depth": 0}, ValueError, "depth"),
    ({"title": ""}, ValueError, "title"),
    ({"state": "off"}, ValueError, "state"),
    ({"variable": "x"}, ValueError, "variable"),
    ({"variable": "int"}, ValueError, "StringVar"),
    ({"items": [{"name": "a", "value": -2}]}, ValueError, "value"),
    ({"format": 3}, TypeError, "format"),
])
def test_bad_options_are_refused(tk_root: tk.Tk, options: dict[str, Any], error: type[Exception], words: str) -> None:
    if options.get("variable") == "int":
        options = {"variable": tk.IntVar(tk_root)}
    with pytest.raises(error, match=words):
        treemap.TreeMap(tk_root, **options)


def test_a_colour_key_gives_one_colour_wherever_it_is(tk_root: tk.Tk) -> None:
    data = [{"name": "a", "children": [{"name": "x", "value": 3, "colour_key": "py"}, {"name": "y", "value": 2, "colour_key": "md"}]},
            {"name": "b", "children": [{"name": "z", "value": 4, "colour_key": "py"}, {"name": "w", "value": 1}]}]
    view = make(tk_root, items=data)

    def fill(*path: str) -> str:
        return view.fill_of(path)

    assert fill("a", "x") == fill("b", "z") != fill("a", "y")
    before = fill("b", "z")
    view.zoom_to(("b",))
    view.update()
    assert fill("b", "z") == before


@pytest.mark.parametrize("appearance", [{"style": "modern", "mode": "light"}, {"style": "modern", "mode": "dark"},
                                        {"style": "win95"}, {"style": "beos"}])
def test_every_label_reads_on_its_tile(tk_root: tk.Tk, appearance: dict[str, str]) -> None:
    theme.attach(tk_root, appearance)
    data = [{"name": f"group{n}", "children": [{"name": f"item{n}", "value": 10}]} for n in range(12)]
    view = make(tk_root, items=data, width=900, height=600)
    palette = look.colours(view)
    for fill, ink in treemap.tile_colours(view, palette):
        assert theme.contrast_ratio(fill, ink) >= 4.5, (fill, ink)
    view.value = ("group0", "item0")
    view.update()
    labels = view.find_withtag("label")
    assert len(labels) >= 24
    for label in labels:
        behind = view.label_back(label)
        assert theme.contrast_ratio(behind, view.itemcget(label, "fill")) >= 4.5, (view.itemcget(label, "text"), behind)


def boxes(root: tk.Tk, view: Any) -> set[tuple[Any, ...]]:
    """The radius, fill, outline and relief of every box the map draws now."""
    root.update()
    root.__dict__.setdefault("_tkrad_paint", {}).clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    view.redraw()
    return {(k[3], k[4], k[5], k[-3]) for k in root.__dict__["_tkrad_paint"] if k[0] == "box"}


@pytest.mark.parametrize("style", STYLES)
def test_in_a_classic_style_the_map_lies_in_and_the_headings_stand_out(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    view = make(tk_root)
    tk_root.focus_force()
    p = look.colours(view)
    view.value = ()
    drawn = boxes(tk_root, view)
    assert (0, p["surface"], "", "sunken") in drawn, "a white box that lies in, with no outline"
    assert (0, p["window"], "", "raised") in drawn, "a heading is the grey of the window and stands out"
    assert {radius for radius, *_rest in drawn} == {0}
    fills = {view.itemcget(c, "fill") for c in view.find_withtag("cell")}
    assert fills <= set(p.values()), "solid colours of the palette, no tints"
    before = [(view.itemcget(c, "fill"), view.itemcget(c, "outline")) for c in view.find_withtag("cell")]
    view.event_generate("<Motion>", x=centre(view, ("README",))[0], y=centre(view, ("README",))[1])
    view.update()
    view.redraw()
    assert [(view.itemcget(c, "fill"), view.itemcget(c, "outline")) for c in view.find_withtag("cell")] == before
    assert not view.find_withtag("hover")


@pytest.mark.parametrize("style", STYLES)
def test_in_a_classic_style_the_chosen_tile_and_the_focus_use_the_shared_colours(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    view = make(tk_root)
    p = look.colours(view)
    view.value = ("README",)
    view.update()
    assert view.focus_get() is view
    fill, ink = look.chosen(view, p, True)
    assert view.fill_of(("README",)) == fill
    label = next(item for item in view.find_withtag("label") if view.itemcget(item, "text") == "README")
    assert view.itemcget(label, "fill") == ink
    assert all(view.fill_of(path) != fill for path in (("src", "paint.py"), ("tests", "a.py"), ("tests", "b.py")))
    ring = look.style_colour(view, "focus", p["accent"])
    assert any(outline == ring for _r, _f, outline, _relief in boxes(tk_root, view))
    view.value = ("tests",)
    assert (0, look.chosen(view, p, True)[0], "", "raised") in boxes(tk_root, view), "a chosen heading"


def test_the_modern_style_rings_the_chosen_tile_and_follows_the_theme(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"mode": "light"})
    view = make(tk_root)
    before = view.fill_of(("README",))
    view.value = ("README",)
    view.update()
    accent = look.colours(view)["accent"]
    assert view.fill_of(("README",)) == before
    assert [view.itemcget(i, "outline") for i in view.find_withtag("chosen")] == [accent]
    theme.get(tk_root).set_style("win95")
    view.update()
    assert view.fill_of(("README",)) == look.chosen(view, look.colours(view), True)[0]


def test_destroying_it_leaves_nothing_behind(tk_root: tk.Tk) -> None:
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *args: errors.append(args)  # type: ignore[method-assign]
    chosen = tk.StringVar(tk_root)
    view = make(tk_root, variable=chosen)
    x, y = centre(view, ("README",))
    view.event_generate("<Motion>", x=x, y=y)
    view.destroy()
    chosen.set("README")
    tk_root.update()
    assert errors == [] and chosen.trace_info() == []


# -- callbacks that change the map while it works ---------------------------------------------------------------

SMALL = [{"name": "g", "children": [{"name": "x", "value": 1}, {"name": "y", "value": 2}]}, {"name": "h", "value": 3}]


@pytest.mark.parametrize("case", ["on_zoom enter", "on_zoom back", "on_zoom trail", "zoomed", "hover", "double on_change",
                                  "double variable", "value setter", "zoom_to", "items setter"])
def test_a_callback_may_destroy_the_map_while_it_zooms(tk_root: tk.Tk, case: str) -> None:
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *args: errors.append(args[1])  # type: ignore[method-assign]
    chosen = tk.StringVar(tk_root)
    view = make(tk_root, items=SMALL, variable=chosen)

    def destroy(*_args: Any) -> None:
        view.destroy()

    if case in ("on_zoom enter", "zoomed"):
        view.value = ("g",)
        if case == "zoomed":
            view.bind("<<Zoomed>>", destroy)
        else:
            view.on_zoom = destroy
        key(view, "Return")
    elif case == "on_zoom back":
        view.zoom_to(("g",))
        view.on_zoom = destroy
        key(view, "BackSpace")
    elif case == "on_zoom trail":
        view.zoom_to(("g",))
        view.update()
        view.on_zoom = destroy
        left, right, _index = view.trail._boxes[0]
        view.trail.event_generate("<ButtonRelease-1>", x=int((left + right) / 2), y=view.trail.winfo_height() // 2)
    elif case == "hover":
        view.value = ("g",)
        x, y = centre(view, ("h",))
        view.event_generate("<Motion>", x=x, y=y)
        view.bind("<<Hover>>", destroy)
        key(view, "Return")
    elif case in ("double on_change", "double variable"):
        x, y = centre(view, ("g",))
        view.event_generate("<ButtonPress-1>", x=x, y=y, time=20000)
        view.value = ()  # so that the second press chooses again, and tells
        if case == "double variable":
            chosen.trace_add("write", destroy)
        else:
            view.on_change = destroy
        view.event_generate("<ButtonPress-1>", x=x, y=y, time=20100)
    elif case == "value setter":
        view.zoom_to(("g",))
        view.on_zoom = destroy
        view.value = ("h",)
    elif case == "zoom_to":
        view.value = ("h",)
        view.bind("<<Zoomed>>", destroy)
        view.zoom_to(("g",))
    else:
        view.value = ("g", "x")
        view.zoom_to(("g",))
        view.on_zoom = destroy
        view.items = [{"name": "h", "value": 3}]
    tk_root.update()
    assert not look.alive(view) and errors == []


@pytest.mark.parametrize("new", [[{"name": "new", "value": 1}], [{"name": "g", "value": 0}, {"name": "h", "value": 1}]])
def test_going_up_chooses_nothing_that_on_zoom_took_away(tk_root: tk.Tk, new: list[Any]) -> None:
    view = make(tk_root, items=SMALL)
    view.zoom_to(("g",))

    def reload(_path: Any) -> None:
        view.items = new

    view.on_zoom = reload
    key(view, "BackSpace")
    assert view.value == ()


def test_going_up_chooses_nothing_when_on_zoom_goes_elsewhere(tk_root: tk.Tk) -> None:
    view = make(tk_root, items=SMALL)
    view.zoom_to(("g",))

    def back_in(path: Any) -> None:
        if not path:
            view.zoom_to(("g",))

    view.on_zoom = back_in
    key(view, "BackSpace")
    assert view.zoom == ("g",) and view.value == ()


# -- a chosen item is in view -----------------------------------------------------------------------------------

TINY = [{"name": "big", "value": 1000}, {"name": "g", "children": [{"name": "x", "value": 1}, {"name": "y", "value": 2}]}]


@pytest.mark.parametrize("through", ["value", "variable"])
def test_an_item_in_a_group_too_small_to_open_is_zoomed_to(tk_root: tk.Tk, through: str) -> None:
    chosen = tk.StringVar(tk_root)
    view = make(tk_root, items=TINY, variable=chosen)
    events = heard(view)
    if through == "value":
        view.value = ("g", "x")
    else:
        chosen.set("g/x")
    assert view.value == ("g", "x") and view.zoom == ("g",) and view.area_of(("g", "x"))
    view.update()
    assert len(view.find_withtag("chosen")) == 1 and events == ["changed", "zoomed"]


def test_an_item_chosen_before_the_map_has_a_size_is_in_view_once_it_has(tk_root: tk.Tk) -> None:
    zooms: list[Any] = []
    view = make(tk_root, items=TINY, variable=tk.StringVar(tk_root, value="g/x"), on_zoom=zooms.append)
    assert view.zoom == ("g",) and view.area_of(("g", "x")) and zooms == []
    view.destroy()
    other = treemap.TreeMap(tk_root, items=TINY, on_zoom=zooms.append, width=600, height=400)
    other.value = ("g", "y")
    other.pack()
    other.update()
    assert other.zoom == ("g",) and other.area_of(("g", "y")) and zooms == [("g",)]


def test_lowering_the_depth_keeps_the_chosen_item_in_view(tk_root: tk.Tk) -> None:
    view = make(tk_root, items=SMALL)
    view.value = ("g", "x")
    view.update()
    assert view.zoom == ()
    view.depth = 1
    view.update()
    assert view.value == ("g", "x") and view.zoom == ("g",) and view.area_of(("g", "x"))


# -- limits of the items ----------------------------------------------------------------------------------------


def test_a_huge_integer_is_refused_by_name() -> None:
    with pytest.raises(ValueError, match="value of 'a'"):
        treemap.items([{"name": "a", "value": 10**400}])
    with pytest.raises(ValueError, match="value of 'a'"):
        treemap.Item("a", 10**400)


def nested(levels: int) -> treemap.Item:
    item = treemap.Item("leaf", 1)
    for _ in range(levels - 1):
        item = treemap.Item("n", None, (item,))
    return item


def test_ready_made_items_nested_too_deep_are_refused(tk_root: tk.Tk) -> None:
    assert treemap.items([nested(treemap.MAX_DEPTH)])
    for data in ([nested(treemap.MAX_DEPTH + 1)], [nested(1500)], [{"name": "top", "children": [nested(treemap.MAX_DEPTH)]}]):
        with pytest.raises(ValueError, match="deep"):
            treemap.items(data)
        with pytest.raises(ValueError, match="deep"):
            treemap.TreeMap(tk_root, items=data)


def test_the_trail_follows_the_background_of_the_map(tk_root: tk.Tk) -> None:
    frame = tk.Frame(tk_root, background="#ff0000")
    frame.pack()
    view = treemap.TreeMap(frame, items=DATA)
    view.pack()
    tk_root.deiconify()
    view.update()
    frame.configure(background="#0000ff")
    view.invalidate()
    view.update()
    assert str(view.cget("background")) == str(view.trail.cget("background")) == "#0000ff"
