"""Panes that collapse: real geometry, real clicks on the splitter and its button, keys, resize and saved layouts."""

import shutil
import subprocess
import time
import tkinter as tk

import pytest

from tkraft import theme
from tkraft.panes import Panes

GAP = 9


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("700x400+0+0")
    tk_root.update()
    return tk_root


def settle(root: tk.Misc, seconds: float = 0.05) -> None:
    deadline = time.monotonic() + seconds
    while True:
        root.update_idletasks()
        root.update()
        if time.monotonic() >= deadline:
            return
        time.sleep(0.005)


def three(window: tk.Tk, orient: str = "horizontal", weights: tuple[float, ...] = (0, 0, 0), collapsible: tuple[bool, ...] = (True, False, True)) -> Panes:
    panes = Panes(window, orient=orient)
    for size, weight, folds in zip((150, 200, 0), weights, collapsible):
        panes.add_pane(tk.Frame(panes, background="#cccccc"), size=size if orient == "horizontal" else size // 2, minsize=60, weight=weight, collapsible=folds)
    panes.place(x=0, y=0, width=600, height=300)
    settle(window)
    return panes


def pane(panes: Panes, number: int) -> tk.Widget:
    return panes.nametowidget(panes.panes()[number])


def fold(panes: Panes, number: int):
    return panes._rows[number]["button"]


def mouse(window: tk.Tk, *arguments: object) -> None:
    if shutil.which("xdotool") is None:
        pytest.skip("needs xdotool for real pointer events")
    subprocess.run(["xdotool", *map(str, arguments)], check=True)
    settle(window, 0.15)


def on_sash(panes: Panes, index: int, offset: int = GAP // 2, along: int = 40) -> tuple[int, int]:
    """A screen point on a splitter, away from its button."""
    position = panes.sash_coord(index)[0 if panes.horizontal else 1] + offset
    x, y = (position, along) if panes.horizontal else (along, position)
    return panes.winfo_rootx() + x, panes.winfo_rooty() + y


def test_collapsing_gives_the_room_to_the_neighbour_and_expanding_takes_it_back(window: tk.Tk) -> None:
    panes = three(window)
    before = panes.sizes()
    assert before == [150, 200, 600 - 350 - 2 * GAP]
    assert panes.collapse(0) is True
    settle(window)
    assert panes.sizes() == [0, 350, before[2]] and panes.is_collapsed(0) and not pane(panes, 0).winfo_ismapped()
    panes.expand(0)
    settle(window)
    assert panes.sizes() == before and not panes.is_collapsed(0)
    panes.toggle(pane(panes, 2))
    settle(window)
    assert panes.sizes() == [150, 200 + before[2], 0]
    panes.toggle(2)
    settle(window)
    assert panes.sizes() == before


def test_vertical_panes_collapse_too(window: tk.Tk) -> None:
    panes = three(window, "vertical")
    before = panes.sizes()
    panes.collapse(2)
    settle(window)
    assert panes.sizes() == [before[0], before[1] + before[2], 0]
    panes.expand(2)
    settle(window)
    assert panes.sizes() == before


def test_a_collapsed_pane_stays_collapsed_through_resizes_and_weights_share_among_the_others(window: tk.Tk) -> None:
    panes = three(window, weights=(1, 1, 3))
    before = panes.sizes()
    panes.collapse(0)
    for width in (690, 300, 600):
        panes.place_configure(width=width)
        settle(window)
        sizes = panes.sizes()
        assert sizes[0] == 0 and sum(sizes) + 2 * GAP == width and min(sizes[1:]) >= 60, sizes
    panes.expand(0)
    settle(window)
    assert panes.sizes()[0] == before[0] and sum(panes.sizes()) + 2 * GAP == 600


def test_expanding_in_a_window_that_got_small_keeps_the_minimums(window: tk.Tk) -> None:
    panes = three(window)
    panes.collapse(0)
    panes.place_configure(width=220)
    settle(window)
    panes.expand(0)
    settle(window)
    sizes = panes.sizes()
    assert min(sizes) >= 60 and sum(sizes) + 2 * GAP == 220, sizes


def test_a_click_on_the_button_folds_and_unfolds_and_the_event_fires(window: tk.Tk) -> None:
    panes = three(window)
    seen: list[tuple[tk.Widget, bool]] = []
    panes.on_toggle = lambda widget, expanded: seen.append((widget, expanded))
    first = fold(panes, 0)
    assert first.winfo_ismapped() and fold(panes, 2).winfo_ismapped() and fold(panes, 1) is None
    for _ in range(2):
        mouse(window, "mousemove", first.winfo_rootx() + first.winfo_width() // 2, first.winfo_rooty() + first.winfo_height() // 2, "click", 1)
    assert seen == [(pane(panes, 0), False), (pane(panes, 0), True)] and panes.sizes()[0] == 150


def test_a_double_click_on_the_splitter_folds_and_unfolds(window: tk.Tk) -> None:
    panes = three(window)
    mouse(window, "mousemove", *on_sash(panes, 0), "click", "--repeat", 2, "--delay", 40, 1)
    assert panes.is_collapsed(0) and panes.sizes()[0] == 0
    time.sleep(0.6)
    mouse(window, "mousemove", *on_sash(panes, 0, offset=1), "click", "--repeat", 2, "--delay", 40, 1)
    assert not panes.is_collapsed(0) and panes.sizes()[0] == 150
    time.sleep(0.6)
    mouse(window, "mousemove", *on_sash(panes, 1), "click", "--repeat", 2, "--delay", 40, 1)
    assert panes.is_collapsed(2)


def test_a_single_click_on_the_splitter_of_a_collapsed_pane_changes_nothing_and_a_drag_opens_it(window: tk.Tk) -> None:
    panes = three(window)
    seen: list[bool] = []
    panes.on_toggle = lambda _widget, expanded: seen.append(expanded)
    panes.collapse(0)
    settle(window)
    x, y = on_sash(panes, 0)
    mouse(window, "mousemove", x, y, "click", 1)
    time.sleep(0.6)  # or the two would be a double click
    mouse(window, "mousemove", x, y, "mousedown", 1, "mousemove", x + 8, y, "mouseup", 1)
    assert panes.is_collapsed(0) and panes.sizes()[0] == 0 and seen == [False]
    time.sleep(0.6)
    mouse(window, "mousemove", x, y, "mousedown", 1)
    mouse(window, "mousemove", x + 120, y)
    mouse(window, "mouseup", 1)
    assert not panes.is_collapsed(0) and 100 <= panes.sizes()[0] <= 130 and seen == [False, True]
    panes.place_configure(width=690)
    settle(window)
    assert panes.sizes()[0] >= 100


def test_the_button_works_from_the_keyboard_and_focus_leaves_a_folding_pane(window: tk.Tk) -> None:
    panes = three(window)
    entry = tk.Entry(pane(panes, 0))
    entry.pack()
    settle(window)
    entry.focus_force()
    settle(window)
    panes.collapse(0)
    settle(window)
    assert window.focus_get() is fold(panes, 0)
    window.focus_get().event_generate("<space>")
    settle(window)
    assert not panes.is_collapsed(0)
    window.focus_get().event_generate("<Return>")
    settle(window)
    assert panes.is_collapsed(0) and str(fold(panes, 0).cget("takefocus")) == "1"


def test_the_last_open_pane_cannot_be_folded(window: tk.Tk) -> None:
    panes = three(window, collapsible=(True, True, True))
    assert panes.collapse(0) and panes.collapse(1)
    assert panes.collapse(2) is False and not panes.is_collapsed(2)
    settle(window)
    assert panes.sizes() == [0, 0, 600 - 2 * GAP]
    pane(panes, 2).destroy()
    settle(window)
    assert any(size > 0 for size in panes.sizes())


def test_two_panes_on_one_splitter_have_a_button_each(window: tk.Tk) -> None:
    panes = Panes(window)
    for _ in range(2):
        panes.add_pane(tk.Frame(panes), size=200, collapsible=True)
    panes.place(x=0, y=0, width=600, height=300)
    settle(window)
    first, second = fold(panes, 0), fold(panes, 1)
    assert abs(first.winfo_y() - second.winfo_y()) >= first.winfo_height()


def test_folding_before_the_window_is_shown_and_adding_a_pane_afterwards(window: tk.Tk) -> None:
    panes = Panes(window)
    panes.add_pane(tk.Frame(panes), size=150, collapsible=True)
    panes.add_pane(tk.Frame(panes), size=200)
    panes.collapse(0)
    panes.place(x=0, y=0, width=600, height=300)
    settle(window)
    assert panes.sizes() == [0, 600 - GAP]
    panes.add_pane(tk.Frame(panes), size=100)
    settle(window)
    assert panes.sizes()[0] == 0 and panes.sizes()[2] == 100
    panes.expand(0)
    settle(window)
    assert panes.sizes()[0] == 150


def test_the_layout_is_saved_and_restored_and_an_old_list_of_sizes_still_loads(window: tk.Tk) -> None:
    panes = three(window)
    panes.collapse(0)
    settle(window)
    saved = panes.save_state()
    assert saved == {"sizes": [150, 350, 232], "collapsed": [0]}
    other = three(window)
    other.restore_state(saved)
    settle(window)
    assert other.sizes() == [0, 350, 232]
    other.expand(0)
    settle(window)
    assert other.sizes() == [150, 200, 232]
    other.restore_state([100, 250, 232])  # what an earlier program kept: the result of sizes()
    settle(window)
    assert other.sizes() == [100, 250, 232] and not other.is_collapsed(0)
    other.collapse(0)
    settle(window)
    old = other.sizes()
    other.expand(0)
    other.set_sizes(old)  # a size of 0 folds a pane that can
    settle(window)
    assert other.is_collapsed(0) and other.sizes() == old


@pytest.mark.parametrize("state", [{"sizes": [1, 2]}, {"sizes": "wide"}, [100, -1, 3], {"sizes": [1, 2, 3], "collapsed": [7]}, None])
def test_a_bad_saved_layout_is_refused(window: tk.Tk, state: object) -> None:
    panes = three(window)
    with pytest.raises(ValueError, match="layout|sizes|collapsed"):
        panes.restore_state(state)


def test_only_a_collapsible_pane_can_be_folded(window: tk.Tk) -> None:
    panes = three(window)
    with pytest.raises(ValueError, match="pane 1 is not collapsible"):
        panes.collapse(1)
    with pytest.raises(ValueError, match="pane must be"):
        panes.toggle(5)
    with pytest.raises(ValueError, match="pane must be"):
        panes.is_collapsed(tk.Frame(window))


def test_panes_without_a_collapsible_one_are_as_before(window: tk.Tk) -> None:
    panes = three(window, collapsible=(False, False, False))
    assert all(fold(panes, number) is None for number in range(3)) and len(panes.winfo_children()) == 3 + 2  # the panes and the two splitter lines
    mouse(window, "mousemove", *on_sash(panes, 0), "click", "--repeat", 2, "--delay", 40, 1)
    assert panes.sizes()[:2] == [150, 200]


def test_the_button_follows_the_styles(window: tk.Tk) -> None:
    look_after = theme.attach(window, {"mode": "light"})
    panes = three(window)
    button = fold(panes, 0)
    for change in (lambda: look_after.set_mode("dark"), lambda: look_after.set_style("win95"), lambda: look_after.set_style("beos")):
        before = [button.itemcget(item, "image") for item in button.find_all()]
        change()
        settle(window)
        assert button.find_all() and [button.itemcget(item, "image") for item in button.find_all()] != before


@pytest.mark.parametrize("orient", ["horizontal", "vertical"])
@pytest.mark.parametrize("number", [0, 1, 2])
def test_folding_and_unfolding_any_pane_many_times_keeps_the_sizes(window: tk.Tk, orient: str, number: int) -> None:
    window.geometry("700x700+0+0")
    panes = Panes(window, orient=orient)
    for size, weight in ((150, 0), (300, 1), (150, 0)):
        panes.add_pane(tk.Frame(panes), size=size, minsize=80, weight=weight, collapsible=True)
    panes.pack(fill="both", expand=True)
    settle(window, 0.2)
    before = panes.sizes()
    for _again in range(6):
        panes.collapse(number)
        settle(window, 0)
        assert panes.sizes()[number] == 0 and sum(panes.sizes()) == sum(before)
        panes.expand(number)
        settle(window, 0)
        assert panes.sizes() == before


@pytest.mark.parametrize("number", [True, 1.0, "0", [0]])
def test_a_saved_layout_with_a_wrong_pane_number_is_refused_before_anything_changes(window: tk.Tk, number: object) -> None:
    panes = three(window, collapsible=(True, True, True))
    before = panes.save_state()
    for state in ({"sizes": [100, 100, 100], "collapsed": [number]}, {"sizes": [100, 100, 100], "collapsed": None}):
        with pytest.raises(ValueError):
            panes.restore_state(state)
        settle(window, 0)
        assert panes.save_state() == before
