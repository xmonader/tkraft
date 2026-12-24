"""Child windows in a workspace: activation, the mouse, the keyboard, states, arranging, closing, tabs, menus and styles."""

import gc
import itertools
import tkinter as tk
import weakref
from collections.abc import Iterator
from typing import Any

import pytest

from tkraft import look, mdi, navigation, overlay, theme, window
from tkraft.mdi import MdiArea, MdiButtons, MdiChild

CLASSIC = ("win95", "beos")
CLOCK = itertools.count(10_000, 5_000)  # presses this far apart are never a double click


@pytest.fixture
def root(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    errors: list[object] = []
    tk_root.report_callback_exception = lambda *error: errors.append(error)  # type: ignore[method-assign]
    tk_root.deiconify()
    tk_root.geometry("900x640+10+10")
    tk_root.update()
    yield tk_root
    assert errors == []


def settle(widget: tk.Misc) -> None:
    for _ in range(5):
        widget.update_idletasks()
        widget.update()


def make(root: tk.Tk, count: int = 3, style: str = "", **options: Any) -> MdiArea:
    if style:
        theme.attach(root, {"style": style})
    area = MdiArea(root, **options)
    area.pack(fill="both", expand=True)
    for number in range(count):
        area.add(f"Letter {number + 1}", tk.Text, size=(300, 200), position=(40 + 60 * number, 30 + 50 * number))
    settle(root)
    return area


def text_of(child: MdiChild) -> tk.Text:
    return child.body.winfo_children()[0]  # type: ignore[return-value]


def box(widget: tk.Misc, area: MdiArea) -> tuple[int, int, int, int]:
    return (widget.winfo_rootx() - area.winfo_rootx(), widget.winfo_rooty() - area.winfo_rooty(), widget.winfo_width(), widget.winfo_height())


def send(widget: tk.Misc, area: MdiArea, kind: str, x: int, y: int, when: int) -> None:
    """A pointer event at a place in the area."""
    left, top, _width, _height = box(widget, area)
    widget.event_generate(kind, x=x - left, y=y - top, time=when)


def drag(widget: tk.Misc, area: MdiArea, start: tuple[int, int], end: tuple[int, int], release: bool = True) -> None:
    when = next(CLOCK)
    send(widget, area, "<ButtonPress-1>", *start, when)
    for part in (1, 2):
        send(widget, area, "<B1-Motion>", start[0] + (end[0] - start[0]) * part // 2, start[1] + (end[1] - start[1]) * part // 2, when + part)
        settle(area)
    if release:
        send(widget, area, "<ButtonRelease-1>", *end, when + 3)
        settle(area)


def grip(child: MdiChild) -> tuple[int, int]:
    """A place on the title that is no button, in the area."""
    left, top, _width, high = box(child.titlebar, child.area)
    spots = child.titlebar.spots
    x = next(x for x in range(30, 400) if not any(part[0] - 2 <= x <= part[2] + 2 for part in spots.values()))
    return left + x, top + high // 2


def press_button(child: MdiChild, part: str) -> None:
    left, top, right, bottom = child.titlebar.spots[part]
    x, y, when = (left + right) // 2, (top + bottom) // 2, next(CLOCK)
    child.titlebar.event_generate("<ButtonPress-1>", x=x, y=y, time=when)
    child.titlebar.event_generate("<ButtonRelease-1>", x=x, y=y, time=when + 1)
    settle(child.area)


def double_click(child: MdiChild) -> None:
    title, when, (x, y) = child.titlebar, next(CLOCK), grip(child)
    for step, kind in enumerate(("<ButtonPress-1>", "<ButtonRelease-1>") * 2):
        send(title, child.area, kind, x, y, when + step)
    settle(child.area)


def key(widget: tk.Misc, sequence: str) -> None:
    window = widget.winfo_toplevel()
    widget.focus_force()
    widget.update()
    widget.event_generate(sequence)
    settle(window)


def topmost(area: MdiArea, x: int, y: int) -> str:
    return f"{area.winfo_containing(area.winfo_rootx() + x, area.winfo_rooty() + y)}."


# -- children and the active one -----------------------------------------------------------------------------------


def test_the_last_child_added_is_active_and_holds_what_was_built(root: tk.Tk) -> None:
    area = make(root)
    one, two, three = area.windows
    assert [child.title for child in area.windows] == ["Letter 1", "Letter 2", "Letter 3"]
    assert area.active is three and one.state == two.state == three.state == "normal"
    assert one.bounds == (40, 30, 300, 200) == box(one, area)
    assert text_of(one).winfo_width() > 250 and text_of(one).winfo_height() > 120, "the content fills the window"
    assert root.focus_get() is text_of(three) or root.tk.call("focus", "-lastfor", root) == str(text_of(three))


def test_an_empty_area_takes_every_command(root: tk.Tk) -> None:
    area = make(root, 0)
    area.cascade()
    area.tile_horizontally()
    area.tile_vertically()
    area.arrange_minimised()
    area.next()
    area.previous()
    assert area.active is None and area.windows == [] and area.window_items() == []
    assert area.close_active() is False and area.close_all() is True
    area.view = "tabs"
    settle(root)
    area.view = "windows"


def test_a_click_anywhere_in_a_child_raises_and_activates_it(root: tk.Tk) -> None:
    area = make(root)
    one, two, three = area.windows
    inside = (45 + 200, 30 + 150)  # where the first and the second overlap
    assert not topmost(area, *inside).startswith(f"{one}.")
    text_of(one).event_generate("<ButtonPress-1>", x=5, y=5, time=next(CLOCK))
    settle(root)
    assert area.active is one and topmost(area, *inside).startswith(f"{one}.")
    drag(two.titlebar, area, grip(two), grip(two))
    assert area.active is two
    label = tk.Label(three.body, text="no keyboard here")
    label.place(x=0, y=0)
    settle(root)
    label.event_generate("<ButtonPress-1>", x=1, y=1, time=next(CLOCK))
    settle(root)
    assert area.active is three


def test_the_keyboard_entering_a_child_activates_it_and_activation_moves_the_keyboard(root: tk.Tk) -> None:
    area = make(root)
    one, two, _three = area.windows
    text_of(one).focus_force()
    settle(root)
    assert area.active is one
    entry = tk.Entry(two.body)
    entry.place(x=0, y=0)
    settle(root)
    entry.focus_force()
    settle(root)
    area.activate(one)
    settle(root)
    assert root.focus_get() is text_of(one)
    area.activate(two)
    settle(root)
    assert root.focus_get() is entry, "back to the widget that had it"


def test_children_made_before_the_window_shows_get_the_keyboard_when_it_does(root: tk.Tk) -> None:
    root.withdraw()
    root.update()
    area = make(root, 2)
    root.deiconify()
    settle(root)
    assert str(root.tk.call("focus", "-lastfor", root)) == str(text_of(area.windows[1])), "the text, not the empty frame around it"


# -- the mouse ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("style", ("modern", *CLASSIC))
def test_the_title_moves_a_child_and_can_never_leave_the_area(root: tk.Tk, style: str) -> None:
    area = make(root, 1, style)
    child = area.windows[0]
    x, y = grip(child)
    drag(child.titlebar, area, (x, y), (x + 70, y + 40))
    assert child.bounds == (110, 70, 300, 200)
    for far in ((-3000, -3000), (3000, 3000), (-3000, 3000), (3000, -3000)):
        x, y = grip(child)
        drag(child.titlebar, area, (x, y), (x + far[0], y + far[1]))
        left, top, wide, high = box(child.titlebar, area)
        assert min(left + wide, area.winfo_width()) - max(left, 0) >= 40, "enough of the title to take hold of"
        assert top >= 0 and top + high <= area.winfo_height()
        spots = child.titlebar.spots.values()
        free = [x for x in range(max(0, -left), min(wide, area.winfo_width() - left)) if not any(a <= x < c for a, _b, c, _d in spots)]
        assert len(free) >= 20, "and it is not all buttons"
        child.move(200, 200)
        settle(root)
        assert all(200 <= place <= 205 for place in box(child.titlebar, area)[:2]), "the program moves it too"


def test_a_press_that_shakes_a_little_does_not_move_the_child(root: tk.Tk) -> None:
    area = make(root, 1)
    child = area.windows[0]
    x, y = grip(child)
    drag(child.titlebar, area, (x, y), (x + 2, y + 1))
    assert child.bounds == (40, 30, 300, 200)


@pytest.mark.parametrize(("way", "start", "move", "result"), [
    ("e", (299, 100), (50, 9), (40, 30, 350, 200)), ("s", (150, 199), (9, 60), (40, 30, 300, 260)),
    ("w", (0, 100), (-30, 9), (10, 30, 330, 200)), ("se", (299, 199), (20, 30), (40, 30, 320, 230)),
    ("sw", (0, 199), (20, 30), (60, 30, 280, 230)), ("n", (150, 0), (9, -20), (40, 10, 300, 220)), ("nw", (0, 0), (10, 10), (50, 40, 290, 190)),
    ("ne", (299, 0), (10, 10), (40, 40, 310, 190))])
def test_edges_and_corners_resize(root: tk.Tk, way: str, start: tuple[int, int], move: tuple[int, int], result: tuple[int, ...]) -> None:
    area = make(root, 1)
    child = area.windows[0]
    at = (40 + start[0], 30 + start[1])
    under = area.winfo_containing(area.winfo_rootx() + at[0], area.winfo_rooty() + at[1])
    assert under is not None
    send(under, area, "<Motion>", *at, next(CLOCK))
    assert str(under.cget("cursor")) == mdi.CURSORS[way]
    drag(under, area, at, (at[0] + move[0], at[1] + move[1]))
    assert child.bounds == result == box(child, area)


def test_a_child_is_not_made_smaller_than_its_minimum(root: tk.Tk) -> None:
    area = make(root, 0)
    child = area.add("Small", size=(400, 300), position=(100, 100), min_size=(250, 180))
    settle(root)
    drag(child.backing, area, (499, 399), (0, 0))
    assert child.bounds == (100, 100, 250, 180)
    drag(child.backing, area, (100, 200), (880, 200))
    assert child.bounds == (100, 100, 250, 180), "the other side stays where it is"
    child.resize(10, 10)
    assert child.bounds[2:] == (250, 180)


def test_escape_puts_a_dragged_child_back(root: tk.Tk) -> None:
    area = make(root, 1)
    child = area.windows[0]
    text_of(child).focus_force()
    settle(root)
    x, y = grip(child)
    drag(child.titlebar, area, (x, y), (x + 80, y + 80), release=False)
    assert child.bounds[:2] == (120, 110)
    text_of(child).event_generate("<Escape>")
    settle(root)
    assert child.bounds == (40, 30, 300, 200)
    send(child.titlebar, area, "<B1-Motion>", 300, 300, next(CLOCK))
    settle(root)
    assert child.bounds == (40, 30, 300, 200), "the drag is over"


# -- states ------------------------------------------------------------------------------------------------------------


def test_the_buttons_minimise_maximise_and_restore(root: tk.Tk) -> None:
    area = make(root, 1)
    child = area.windows[0]
    press_button(child, "maximise")
    assert child.state == "maximised" and child.bounds == (0, 0, area.winfo_width(), area.winfo_height())
    left, top, wide, high = box(child, area)
    assert (left, wide, top + high) == (0, area.winfo_width(), area.winfo_height())
    press_button(child, "maximise")
    assert child.state == "normal" and box(child, area) == (40, 30, 300, 200)
    press_button(child, "minimise")
    assert child.state == "minimised" and not child.winfo_ismapped() and child.titlebar.winfo_ismapped()
    left, top, wide, high = box(child.titlebar, area)
    assert wide < 250 and high < 50 and top + high >= area.winfo_height() - 10, "a short strip at the bottom"
    double_click(child)
    assert child.state == "normal" and box(child, area) == (40, 30, 300, 200)
    double_click(child)
    assert child.state == "maximised"
    double_click(child)
    assert child.state == "normal"


def test_a_minimised_child_that_was_maximised_comes_back_maximised(root: tk.Tk) -> None:
    child = make(root, 1).windows[0]
    child.maximise()
    child.minimise()
    child.restore()
    assert child.state == "maximised"
    child.restore()
    assert child.state == "normal" and child.bounds == (40, 30, 300, 200)


def test_a_maximised_child_hands_its_state_to_the_next_active_one(root: tk.Tk) -> None:
    area = make(root)
    one, two, three = area.windows
    three.maximise()
    area.next()
    assert (one.state, three.state, area.active) == ("maximised", "normal", one)
    one.close()
    assert area.active is three and three.state == "maximised"
    three.minimise()
    assert area.active is two and two.state == "normal"


def test_minimised_children_stand_side_by_side_and_can_be_arranged_again(root: tk.Tk) -> None:
    area = make(root, 7)
    for child in area.windows:
        child.minimise()
    settle(root)
    boxes = [box(child.titlebar, area) for child in area.windows]
    for (a, b), (c, d) in itertools.combinations([(one[0], one[1]) for one in boxes], 2):
        assert abs(a - c) >= boxes[0][2] or abs(b - d) >= boxes[0][3], "no strip covers another"
    assert boxes[0][1] > boxes[-1][1], "a second row above the first"
    first = area.windows[0]
    x, y = grip(first)
    drag(first.titlebar, area, (x, y), (x + 100, y - 300))
    assert box(first.titlebar, area)[:2] == (boxes[0][0] + 100, boxes[0][1] - 300) and first.state == "minimised"
    area.arrange_minimised()
    settle(root)
    assert box(first.titlebar, area) == boxes[0]


def test_the_area_keeps_children_filling_and_reachable_when_it_changes_size(root: tk.Tk) -> None:
    area = make(root, 2)
    one, two = area.windows
    one.move(560, 380)
    two.maximise()
    settle(root)
    root.geometry("400x300")
    settle(root)
    assert two.bounds == (0, 0, 400, 300) and box(two, area)[2] == 400
    two.restore()
    settle(root)
    left, top, wide, high = box(one.titlebar, area)
    assert left <= 400 - 40 and top + high <= 300
    root.geometry("900x640")
    settle(root)
    assert one.bounds == (560, 380, 300, 200), "it goes back when there is room again"


# -- the keyboard ------------------------------------------------------------------------------------------------------


def test_the_keys_go_round_and_close(root: tk.Tk) -> None:
    area = make(root)
    one, two, three = area.windows
    text_of(three).focus_force()
    for sequence, wanted in (("<Control-Tab>", one), ("<Control-Tab>", two), ("<Control-Shift-Tab>", one), ("<Control-Shift-Tab>", three),
                             ("<Control-F6>", one), ("<Control-Shift-F6>", three)):
        root.focus_get().event_generate(sequence)  # type: ignore[union-attr]
        settle(root)
        assert area.active is wanted and root.focus_get() is text_of(wanted), sequence
    key(text_of(three), "<Control-F4>")
    assert area.windows == [one, two] and root.focus_get() in (text_of(one), text_of(two))


def test_the_keys_change_the_state_and_move_and_size(root: tk.Tk) -> None:
    area = make(root, 1)
    child = area.windows[0]
    key(text_of(child), "<Control-F10>")
    assert child.state == "maximised"
    key(text_of(child), "<Control-F5>")
    assert child.state == "normal"
    key(text_of(child), "<Control-F7>")
    for sequence in ("<Right>", "<Right>", "<Down>", "<Control-Left>"):
        root.focus_get().event_generate(sequence)  # type: ignore[union-attr]
    settle(root)
    assert child.bounds == (40 + 2 * mdi.STEP - 1, 30 + mdi.STEP, 300, 200)
    root.focus_get().event_generate("<Escape>")  # type: ignore[union-attr]
    settle(root)
    assert child.bounds == (40, 30, 300, 200) and root.focus_get() is text_of(child)
    key(text_of(child), "<Control-F8>")
    root.focus_get().event_generate("<Down>")  # type: ignore[union-attr]
    root.focus_get().event_generate("<Return>")  # type: ignore[union-attr]
    settle(root)
    assert child.bounds == (40, 30, 300, 200 + mdi.STEP) and root.focus_get() is text_of(child)
    key(text_of(child), "<Control-F9>")
    assert child.state == "minimised"


def test_two_areas_in_one_window_keep_their_keys_apart(root: tk.Tk) -> None:
    left, right = make(root, 2), make(root, 2)
    settle(root)
    before = left.active
    key(text_of(right.windows[1]), "<Control-Tab>")
    assert right.active is right.windows[0] and left.active is before


# -- arranging ----------------------------------------------------------------------------------------------------------


def test_cascade_steps_down_with_the_active_one_on_top(root: tk.Tk) -> None:
    area = make(root, 4)
    area.windows[1].activate()
    area.windows[0].minimise()
    area.cascade()
    boxes = [child.bounds for child in (area.windows[2], area.windows[3], area.windows[1])]
    assert boxes[0][:2] == (0, 0) and len({one[2:] for one in boxes}) == 1
    steps = {(b[0] - a[0], b[1] - a[1]) for a, b in itertools.pairwise(boxes)}
    assert len(steps) == 1 and min(steps.pop()) >= 20, "every title shows"
    assert area.windows[0].state == "minimised"


@pytest.mark.parametrize("flat", (True, False))
def test_tiles_fill_the_area_without_overlap(root: tk.Tk, flat: bool) -> None:
    area = make(root, 3)
    area.windows[0].maximise()
    (area.tile_horizontally if flat else area.tile_vertically)()
    settle(root)
    boxes = [child.bounds for child in area.windows]
    wide, high = area.winfo_width(), area.winfo_height()
    assert sum(w * h for _x, _y, w, h in boxes) == wide * high
    assert all(w == wide for _x, _y, w, _h in boxes) if flat else all(h == high for _x, _y, _w, h in boxes)
    area.windows[0].minimise()
    (area.tile_horizontally if flat else area.tile_vertically)()
    settle(root)
    strip = box(area.windows[0].titlebar, area)
    assert max(child.bounds[1] + child.bounds[3] for child in area.windows[1:]) <= strip[1], "the strips stay in sight"


def test_many_tiles_use_more_columns(root: tk.Tk) -> None:
    area = make(root, 14)
    area.tile_horizontally()
    settle(root)
    boxes = [child.bounds for child in area.windows]
    assert len({one[0] for one in boxes}) > 1 and sum(w * h for _x, _y, w, h in boxes) == area.winfo_width() * area.winfo_height()


def test_an_arrangement_asked_for_before_the_area_shows_uses_its_real_size(root: tk.Tk) -> None:
    area = MdiArea(root)
    for name in "ab":
        area.add(name)
    area.tile_vertically()
    area.pack(fill="both", expand=True)
    settle(root)
    assert [child.bounds for child in area.windows] == [(0, 0, 450, 640), (450, 0, 450, 640)]


# -- closing and events -------------------------------------------------------------------------------------------------


def test_a_child_may_refuse_to_close_and_close_all_stops_there(root: tk.Tk) -> None:
    area = make(root)
    one, two, three = area.windows
    asked: list[str] = []
    one.can_close = lambda: asked.append("one")
    two.can_close = lambda: asked.append("two") or False
    three.can_close = lambda: asked.append("three")
    press_button(two, "close")
    assert two in area.windows and asked == ["two"]
    asked.clear()
    assert area.close_all() is False
    assert asked == ["one", "two"] and area.windows == [two, three] and area.active is two, "the one that refused is shown"
    two.can_close = None
    assert area.close_all() is True and area.windows == [] and area.active is None


def test_a_question_that_is_still_open_is_not_asked_twice(root: tk.Tk) -> None:
    area = make(root, 1)
    child = area.windows[0]
    answers: list[bool] = []

    def ask() -> None:
        answers.append(child.close())
        child.destroy()  # and the program closes it itself meanwhile

    child.can_close = ask
    assert child.close() is True and answers == [False] and area.windows == []


def test_the_events_tell_what_changed_once(root: tk.Tk) -> None:
    told: list[Any] = []
    area = make(root, 2, on_activated=lambda child: told.append(("active", child and child.title)), on_closed=lambda child: told.append(("closed", child.title)),
                on_state_changed=lambda child: told.append((child.state, child.title)))
    one, two = area.windows
    assert told == [("active", "Letter 1"), ("active", "Letter 2")]
    told.clear()
    two.activate()
    settle(root)
    assert told == []
    two.maximise()
    one.activate()
    assert told[0] == ("maximised", "Letter 2") and set(told[1:]) == {("normal", "Letter 2"), ("maximised", "Letter 1"), ("active", "Letter 1")}
    told.clear()
    one.destroy()
    settle(root)
    assert told == [("closed", "Letter 1"), ("maximised", "Letter 2"), ("active", "Letter 2")]
    told.clear()
    two.close()
    assert told == [("closed", "Letter 2"), ("active", None)]


def test_an_error_in_a_callback_does_not_stop_the_others(root: tk.Tk) -> None:
    area = make(root, 1)
    told: list[Any] = []
    area.on_closed = lambda child: 1 / 0
    area.on_activated = told.append
    with pytest.raises(ZeroDivisionError):
        area.windows[0].close()
    assert told == [None] and area.windows == []


# -- menus ---------------------------------------------------------------------------------------------------------------


def test_a_menu_follows_the_windows(root: tk.Tk) -> None:
    bar = window.MenuBar(root)
    bar.pack(fill="x")
    area = make(root, 2)
    menu = bar.add_menu("&Window")
    area.keep_menu(menu, [navigation.MenuItem("Cascade", area.cascade)])

    def shown() -> list[tuple[str, bool]]:
        return [(item.text, item.on) if item is not None else ("-", False) for item in menu.items]

    assert shown() == [("Cascade", False), ("-", False), ("Letter 1", False), ("Letter 2", True)]
    area.windows[0].activate()
    area.windows[1].title = "Report"
    settle(root)
    assert shown()[2:] == [("Letter 1", True), ("Report", False)]
    area.windows[1].minimise()
    settle(root)
    menu.items[3].command()
    assert area.active is area.windows[1] and area.active.state == "normal", "choosing a strip opens it"
    area.close_all()
    settle(root)
    assert shown() == [("Cascade", False)]
    bar.destroy()
    area.add("After the menu went")
    settle(root)


def test_a_long_list_of_windows_goes_on_in_a_submenu(root: tk.Tk) -> None:
    area = make(root, 12)
    items = area.window_items()
    assert [item.text for item in items[:9]] == [f"Letter {n}" for n in range(1, 10)] and items[9].text == "More windows"
    assert [item.text for item in items[9].items] == ["Letter 10", "Letter 11", "Letter 12"] and items[9].items[2].on


@pytest.mark.parametrize("style", ("modern", *CLASSIC))
def test_the_program_can_show_the_buttons_of_a_maximised_child_in_its_menu_bar(root: tk.Tk, style: str) -> None:
    theme.attach(root, {"style": style})
    top = tk.Frame(root, height=36)
    top.pack(fill="x")
    area = make(root, 2)
    buttons = MdiButtons(top, area)
    buttons.pack(side="right")
    settle(root)
    assert buttons.winfo_width() <= 1 and buttons.spots == {}
    child = area.active
    assert child is not None
    child.maximise()
    settle(root)
    assert set(buttons.spots) == {"minimise", "maximise", "close"} and not child.titlebar.winfo_ismapped()
    assert box(child.body, area) == (0, 0, area.winfo_width(), area.winfo_height())

    def click(part: str) -> None:
        left, top_, right, bottom = buttons.spots[part]
        for kind in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            buttons.event_generate(kind, x=(left + right) // 2, y=(top_ + bottom) // 2, time=next(CLOCK))
        settle(root)

    click("maximise")
    assert child.state == "normal" and child.titlebar.winfo_ismapped() and buttons.spots == {}
    child.maximise()
    settle(root)
    click("close")
    assert child not in area.windows
    top.pack_forget()
    buttons.pack_forget()
    settle(root)
    assert area.windows[0].state == "maximised" and area.windows[0].titlebar.winfo_ismapped(), "without them the title is back"
    top.pack(fill="x", before=area)
    buttons.pack(side="right")
    settle(root)
    assert buttons.spots and not area.windows[0].titlebar.winfo_ismapped()
    area.destroy()
    settle(root)
    assert buttons.spots == {}, "and they go with the area"


def test_the_menu_of_a_title_offers_what_the_state_allows(root: tk.Tk) -> None:
    area = make(root, 1)
    child = area.windows[0]
    child.titlebar.event_generate("<ButtonPress-3>", x=60, y=8)
    settle(root)
    assert area.menu.is_open
    assert {item.text: item.enabled for item in area.menu.items if item is not None} == {
        "Restore": False, "Move": True, "Size": True, "Minimise": True, "Maximise": True, "Close": True}
    area.menu.close()
    settle(root)
    child.maximise()
    key(text_of(child), "<Alt-minus>")
    assert area.menu.is_open and area.menu.items[0].enabled and not area.menu.items[1].enabled
    root.focus_get().event_generate("<Return>")  # type: ignore[union-attr]
    settle(root)
    assert not area.menu.is_open and child.state == "normal", "the keys choose the first entry, Restore"


# -- tabs ----------------------------------------------------------------------------------------------------------------


def test_tabs_show_the_same_children_with_their_content(root: tk.Tk) -> None:
    area = make(root)
    one, two, three = area.windows
    text_of(one).insert("end", "draft")
    two.minimise()
    states, contents, bounds = [child.state for child in area.windows], [text_of(child) for child in area.windows], one.bounds
    area.view = "tabs"
    settle(root)
    tabs = area.tabs
    assert tabs is not None and [tabs.text(page) for page in tabs.pages] == ["Letter 1", "Letter 2", "Letter 3"]
    assert three.winfo_ismapped() and not one.winfo_ismapped() and not three.titlebar.winfo_ismapped()
    assert box(three.body, area)[2] == area.winfo_width() and box(three.body, area)[1] == tabs.strip.winfo_height()
    tabs.select(0)
    settle(root)
    assert area.active is one and one.winfo_ismapped() and not three.winfo_ismapped()
    key(text_of(one), "<Control-Tab>")
    assert area.active is two and tabs.current is tabs.pages[1]
    two.title = "Second"
    assert tabs.text(tabs.pages[1]) == "Second"
    tabs.move(tabs.pages[2], 0)
    area.view = "windows"
    settle(root)
    assert area.tabs is None and area.windows == [three, one, two], "in the order of the tabs"
    assert [one.state, two.state, three.state] == states and one.bounds == bounds == box(one, area)
    assert [text_of(child) for child in (one, two, three)] == contents and text_of(one).get("1.0", "end-1c") == "draft"


def test_tabs_ask_before_they_close_and_take_new_children(root: tk.Tk) -> None:
    area = make(root, 2, view="tabs")
    tabs = area.tabs
    assert tabs is not None and len(tabs.pages) == 2
    area.windows[0].can_close = lambda: False
    assert tabs.close(tabs.pages[0]) is False and len(tabs.pages) == len(area.windows) == 2
    tabs.close(tabs.pages[1])
    settle(root)
    assert [child.title for child in area.windows] == ["Letter 1"] and len(tabs.pages) == 1 and area.active is area.windows[0]
    new = area.add("New")
    settle(root)
    assert area.active is new and tabs.current is tabs.pages[1] and new.winfo_ismapped()


def tab_label(area: MdiArea, title: str) -> tk.Label:
    """The label on the tab of a child in the tabbed view."""
    assert area.tabs is not None
    found: list[tk.Misc] = [area.tabs.tabs]
    for widget in found:
        found.extend(widget.winfo_children())
    return next(widget for widget in found if isinstance(widget, tk.Label) and str(widget.cget("text")) == title)


def pull_tab(label: tk.Label, across: int, down: int, release: bool = True) -> None:
    """Press on a tab, move the pointer that far in two steps and let go."""
    x, y, when = label.winfo_rootx() + 5, label.winfo_rooty() + 5, next(CLOCK)

    def at(kind: str, part: int) -> None:
        left, top = x + across * part // 2, y + down * part // 2
        label.event_generate(kind, x=left - label.winfo_rootx(), y=top - label.winfo_rooty(), rootx=left, rooty=top, time=when + part)
        settle(label)

    at("<ButtonPress-1>", 0)
    at("<B1-Motion>", 1)
    at("<B1-Motion>", 2)
    if release:
        at("<ButtonRelease-1>", 2)


def test_a_tab_of_the_area_cannot_be_torn_off(root: tk.Tk) -> None:
    area = make(root, view="tabs")
    tabs = area.tabs
    assert tabs is not None
    last = area.windows[2]
    pull_tab(tab_label(area, "Letter 3"), 0, 250)
    assert tabs.windows == [] and len(tabs.pages) == 3, "the content would stay behind"
    assert area.active is last and tabs.current is tabs.pages[2] and text_of(last).winfo_viewable()


def test_a_menu_entry_follows_a_child_that_took_the_place_of_one_with_its_title(root: tk.Tk) -> None:
    area = make(root, 0)
    menu = navigation.PopupMenu(root)
    area.keep_menu(menu)
    old = area.add("Untitled")
    settle(root)
    old.close()
    new = area.add("Untitled")
    settle(root)
    new.minimise()
    settle(root)
    menu.items[0].command()
    assert new.state == "normal" and area.active is new


def test_a_menu_is_left_alone_while_its_list_stays_the_same(root: tk.Tk) -> None:
    area = make(root, 2)
    menu = navigation.PopupMenu(root)
    area.keep_menu(menu)
    area.cascade()
    settle(root)
    before = menu.items
    area.tile_vertically()
    settle(root)
    assert menu.items[0] is before[0], "a new list would close an open menu"


@pytest.mark.parametrize("way", ("key", "program"))
def test_activating_another_child_ends_a_move_by_the_keys(root: tk.Tk, way: str) -> None:
    area = make(root)
    _one, _two, three = area.windows
    key(text_of(three), "<Control-F7>")
    if way == "key":
        root.focus_get().event_generate("<Control-Tab>")  # type: ignore[union-attr]
    else:
        area.windows[0].activate()
    settle(root)
    assert area.active is area.windows[0]
    assert root.focus_get() is text_of(area.windows[0])
    before = [child.bounds for child in area.windows]
    root.focus_get().event_generate("<Right>")  # type: ignore[union-attr]
    settle(root)
    assert [child.bounds for child in area.windows] == before


@pytest.mark.parametrize("command", ("cascade", "tile_horizontally", "tile_vertically"))
def test_arranging_during_a_move_by_the_keys_gives_the_keyboard_back(root: tk.Tk, command: str) -> None:
    area = make(root, 2)
    child = area.windows[1]
    key(text_of(child), "<Control-F7>")
    getattr(area, command)()
    settle(root)
    assert root.focus_get() is text_of(child) and not child.titlebar.find_withtag("ring")


def test_buttons_made_for_a_disabled_area_do_nothing(root: tk.Tk) -> None:
    row = tk.Frame(root)
    row.pack(fill="x")
    area = make(root, 1, state="disabled")
    buttons = MdiButtons(row, area)
    buttons.pack(side="right")
    area.windows[0].maximise()
    settle(root)
    left, top, right, bottom = buttons.spots["close"]
    for kind in ("<Motion>", "<ButtonPress-1>", "<ButtonRelease-1>"):
        buttons.event_generate(kind, x=(left + right) // 2, y=(top + bottom) // 2)
    settle(root)
    assert len(area.windows) == 1 and not buttons.enabled
    area.configure(state="normal")
    assert buttons.enabled


def test_the_tabs_of_a_disabled_area_cannot_be_sorted(root: tk.Tk) -> None:
    area = make(root, view="tabs", state="disabled")
    order = area.windows
    pull_tab(tab_label(area, "Letter 1"), 400, 0)
    assert area.windows == order
    area.configure(state="normal")
    pull_tab(tab_label(area, "Letter 1"), 400, 0)
    assert area.windows == [*order[1:], order[0]]


def test_disabling_the_area_in_the_middle_of_a_tab_drag_puts_the_tabs_back(root: tk.Tk) -> None:
    area = make(root, view="tabs")
    order = area.windows
    label = tab_label(area, "Letter 1")
    pull_tab(label, 400, 0, release=False)
    assert area.windows != order
    area.configure(state="disabled")
    settle(root)
    assert area.windows == order
    label.event_generate("<B1-Motion>", x=500, y=5, rootx=label.winfo_rootx() + 500, rooty=label.winfo_rooty() + 5)
    settle(root)
    assert area.windows == order


@pytest.mark.parametrize("sequence", ("<Control-F5>", "<Control-F9>", "<Control-F10>"))
def test_the_state_keys_do_nothing_in_the_tabbed_view(root: tk.Tk, sequence: str) -> None:
    area = make(root)
    three = area.windows[2]
    if sequence == "<Control-F5>":
        three.maximise()
    area.view = "tabs"
    settle(root)
    state = three.state
    key(text_of(three), sequence)
    assert area.active is three and three.state == state


def test_a_new_child_leaves_the_keyboard_in_a_dialog_until_that_closes(root: tk.Tk) -> None:
    area = make(root, 1)
    first = area.windows[0]
    dialog = tk.Toplevel(root)
    entry = tk.Entry(dialog)
    entry.pack()
    settle(root)
    dialog.grab_set()
    entry.focus_force()
    settle(root)
    new = area.add("Loaded", tk.Text)
    settle(root)
    assert root.focus_get() is entry and area.active is new
    dialog.destroy()
    text_of(first).focus_force()  # the window manager gives the keyboard back to where it was
    settle(root)
    assert area.active is new and root.focus_get() is text_of(new)


def test_the_keyboard_stays_outside_the_area_when_a_dialog_returns_it_there(root: tk.Tk) -> None:
    search = tk.Entry(root)
    search.pack()
    area = make(root, 1)
    dialog = tk.Toplevel(root)
    entry = tk.Entry(dialog)
    entry.pack()
    settle(root)
    entry.focus_force()
    settle(root)
    new = area.add("Loaded", tk.Text)
    settle(root)
    dialog.destroy()
    search.focus_force()
    settle(root)
    assert area.active is new and root.focus_get() is search


def test_disabling_the_area_puts_a_dragged_child_back(root: tk.Tk) -> None:
    area = make(root, 1)
    child = area.windows[0]
    x, y = grip(child)
    drag(child.titlebar, area, (x, y), (x + 80, y + 80), release=False)
    area.configure(state="disabled")
    settle(root)
    assert child.bounds == (40, 30, 300, 200)


# -- disabled and bad input -------------------------------------------------------------------------------------------------


def test_a_disabled_area_ignores_the_mouse_and_the_keys(root: tk.Tk) -> None:
    area = make(root, 2)
    one, two = area.windows
    area.configure(state="disabled")
    settle(root)
    assert area.cget("state") == "disabled"
    x, y = grip(two)
    drag(two.titlebar, area, (x, y), (x + 50, y + 50))
    press_button(two, "close")
    double_click(two)
    text_of(one).event_generate("<ButtonPress-1>", x=5, y=5, time=next(CLOCK))
    key(text_of(two), "<Control-Tab>")
    key(text_of(two), "<Control-F4>")
    assert area.windows == [one, two] and area.active is two and two.bounds == (100, 80, 300, 200)
    area.view = "tabs"
    settle(root)
    assert area.tabs is not None
    area.tabs.select(0)
    settle(root)
    assert area.active is two and area.tabs.current is area.tabs.pages[1]
    area.view = "windows"
    area.configure(state="normal")
    settle(root)
    press_button(two, "minimise")
    assert two.state == "minimised"


def test_a_child_that_cannot_be_closed_by_the_user(root: tk.Tk) -> None:
    area = make(root, 0)
    child = area.add("Fixed", tk.Text, closable=False)
    settle(root)
    assert "close" not in child.titlebar.spots
    key(text_of(child), "<Control-F4>")
    assert area.windows == [child] and child.close() is True


@pytest.mark.parametrize(("options", "error"), [
    ({"icon": "no such icon"}, "icon"), ({"size": (0, 10)}, "size"), ({"size": 5}, "size"), ({"position": ("a", 1)}, "position"), ({"min_size": (-1, 5)}, "min_size"),
    ({"can_close": 3}, "can_close"), ({"build": 3}, "build")])
def test_bad_values_are_refused_and_leave_nothing_behind(root: tk.Tk, options: dict[str, Any], error: str) -> None:
    area = make(root, 1)
    before = area.winfo_children()
    with pytest.raises(ValueError, match=error):
        area.add("Bad", **options)
    assert len(area.windows) == 1 and area.winfo_children() == before


def test_other_bad_values(root: tk.Tk) -> None:
    area = make(root, 1)
    with pytest.raises(ValueError, match="view"):
        area.view = "pages"
    with pytest.raises(ValueError, match="view"):
        MdiArea(root, view="x")
    with pytest.raises(ValueError, match="state"):
        area.configure(state="off")
    with pytest.raises(ValueError, match="child"):
        area.activate("Letter 1")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="area"):
        MdiButtons(root, root)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="on_closed"):
        MdiArea(root, on_closed=3)  # type: ignore[arg-type]
    before = area.winfo_children()

    def broken(_body: tk.Misc) -> None:
        raise RuntimeError("no document")

    with pytest.raises(RuntimeError):
        area.add("Broken", broken)
    assert area.winfo_children() == before and len(area.windows) == 1


def test_a_huge_title_stays_one_line_and_leaves_the_buttons(root: tk.Tk) -> None:
    area = make(root, 0)
    child = area.add("line one\nline two " + "x" * 200_000, size=(300, 200))
    empty = area.add("")
    settle(root)
    texts = [child.titlebar.itemcget(item, "text") for item in child.titlebar.find_all() if child.titlebar.type(item) == "text"]
    assert len(texts) == 1 and texts[0].startswith("line one line two") and texts[0].endswith("\u2026")
    assert child.titlebar.bbox(child.titlebar.find_withtag("title"))[2] <= child.titlebar.spots["minimise"][0]
    assert empty.title == "" and [item.text for item in area.window_items()][1] == "Untitled" and len(area.window_items()[0].text) <= 60


# -- the end of things ---------------------------------------------------------------------------------------------------------


def test_a_child_destroyed_in_the_middle_of_a_drag(root: tk.Tk) -> None:
    area = make(root, 2)
    child = area.windows[1]
    x, y = grip(child)
    drag(child.titlebar, area, (x, y), (x + 40, y + 40), release=False)
    title = child.titlebar
    child.destroy()
    settle(root)
    assert not look.alive(title) and area.windows == [area.active]
    other = area.windows[0]
    send(other.titlebar, area, "<B1-Motion>", 400, 400, next(CLOCK))
    settle(root)
    assert other.bounds == (40, 30, 300, 200)
    x, y = grip(other)
    drag(other.titlebar, area, (x, y), (x + 40, y + 40), release=False)
    area.destroy()
    settle(root)


def test_nothing_of_the_area_outlives_it(root: tk.Tk) -> None:
    def bound() -> dict[str, str]:
        return {sequence: str(root.tk.call("bind", root, sequence)) for sequence in root.tk.splitlist(root.tk.call("bind", root))}

    theme.attach(root, {"style": "modern"})
    look.later(root, lambda: None)  # the window's own list of jobs, which stays
    settle(root)
    before = {sequence: script for sequence, script in bound().items() if script.strip()}
    jobs = set(root.tk.splitlist(root.tk.call("after", "info")))
    area = make(root, 3, on_closed=lambda child: pytest.fail("the area went, no child was closed"))
    area.view = "tabs"
    held = weakref.ref(area), weakref.ref(area.windows[0])
    area.windows[1].activate()
    area.destroy()
    del area
    assert {sequence: script for sequence, script in bound().items() if script.strip()} == before
    settle(root)
    assert set(root.tk.splitlist(root.tk.call("after", "info"))) <= jobs
    gc.collect()
    assert [ref() for ref in held] == [None, None]


def test_the_style_may_change_in_the_middle_of_a_drag(root: tk.Tk) -> None:
    area = make(root, 2, "modern")
    child = area.windows[1]
    x, y = grip(child)
    drag(child.titlebar, area, (x, y), (x + 40, y + 40), release=False)
    for style in ("beos", "win95", "modern"):
        theme.attach(root).set_style(style)
        settle(root)
        assert child.bounds == (140, 120, 300, 200)
        left, top, wide, high = box(child.titlebar, area)
        assert 140 <= left and 120 <= top and left + wide <= 440 and top + high < 320
        assert (left - 140, wide < 270) == {"beos": (0, True), "win95": (mdi.EDGE, False), "modern": (1, False)}[style], "laid out anew"
    send(child.titlebar, area, "<ButtonRelease-1>", x + 40, y + 40, next(CLOCK))


# -- the styles -----------------------------------------------------------------------------------------------------------


def fills(control: tk.Canvas, tag: str) -> set[str]:
    return {str(control.itemcget(item, "fill")) for item in control.find_withtag(tag) if control.type(item) != "image"}


def boxes(root: tk.Tk, control: Any) -> set[tuple[str, str, str]]:
    """The fill, the outline and the relief of every box a control draws now."""
    root.update()
    root.__dict__.setdefault("_tkrad_paint", {}).clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    control.redraw()
    return {(made[4], made[5], made[-3]) for made in root.__dict__["_tkrad_paint"] if made[0] == "box"}


@pytest.mark.parametrize("style", CLASSIC)
def test_titles_have_the_colours_of_the_old_desktops(root: tk.Tk, style: str) -> None:
    area = make(root, 2, style)
    palette = look.colours(root)
    for child, active in zip(area.windows, (False, True)):
        fill, ink = overlay.title_colours(root, palette, active)
        assert fills(child.titlebar, "title") == {ink}
        painted = fills(child.titlebar, "bar") if style == "win95" else {one[0] for one in boxes(root, child.titlebar) if one[2] == "raised"}
        assert fill in painted
        assert child.backing.relief == "raised" and str(child.body.cget("background")) == palette["window"]
    left, top, wide, _high = box(area.windows[1].titlebar, area)
    x, y, w, _h = area.windows[1].bounds
    if style == "beos":
        assert (left, top) == (x, y) and wide < w - 30, "a tab at the top left"
        beside = topmost(area, x + w - 10, y + 5)
        assert not beside.startswith(f"{area.windows[1]}."), "what is behind shows beside the tab"
    else:
        assert left - x == x + w - left - wide > 0 and wide > w - 20, "a bar from edge to edge"


@pytest.mark.parametrize("style", CLASSIC)
def test_the_buttons_of_a_title_are_raised_grey_and_go_in(root: tk.Tk, style: str) -> None:
    area = make(root, 1, style)
    title, grey = area.windows[0].titlebar, look.colours(root)["window"]
    calm = boxes(root, title)
    assert (grey, "", "raised") in calm
    left, top, right, bottom = title.spots["maximise"]
    title.event_generate("<Motion>", x=left + 3, y=top + 3)
    assert boxes(root, title) == calm, "nothing lights up under the pointer"
    title.event_generate("<ButtonPress-1>", x=left + 3, y=top + 3, time=next(CLOCK))
    assert (grey, "", "pressed") in boxes(root, title)
    title.event_generate("<ButtonRelease-1>", x=-50, y=-50, time=next(CLOCK))
    settle(root)
    assert area.windows[0].state == "normal", "let go somewhere else"


def test_the_modern_title_tints_the_active_one_and_lights_its_buttons(root: tk.Tk) -> None:
    area = make(root, 2, "modern")
    palette, (one, two) = look.colours(root), area.windows
    assert palette["accent_soft"] in fills(two.titlebar, "bar") and palette["accent_soft"] not in fills(one.titlebar, "bar")
    left, top, _right, _bottom = two.titlebar.spots["close"]
    assert not any(fill == palette["danger"] for fill, _line, _relief in boxes(root, two.titlebar))
    two.titlebar.event_generate("<Motion>", x=left + 3, y=top + 3)
    assert any(fill == palette["danger"] for fill, _line, _relief in boxes(root, two.titlebar))
