"""Popover and Tour: where they stand, what closes them, the keyboard, lists opened inside, steps that cannot be seen."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Iterator
from tkinter import ttk

import pytest

from tkraft import navigation, pickers, press, theme
from tkraft.popover import Coachmark, Popover, Tour


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    """A visible window; a test fails when a callback raised."""
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("500x400+60+60")
    tk_root.update()
    yield tk_root
    assert errors == []


def button(screen: tk.Tk, x: int = 200, y: int = 150, text: str = "Open") -> press.Button:
    made = press.Button(screen, text)
    made.place(x=x, y=y)
    screen.update()
    return made


def panel(owner: tk.Misc, **options: object) -> tuple[Popover, tk.Entry]:
    popover = Popover(owner, **options)  # type: ignore[arg-type]
    entry = tk.Entry(popover.body)
    entry.pack()
    return popover, entry


def show(popover: Popover) -> Popover:
    popover.open()
    popover.update()
    return popover


def click(widget: tk.Misc, x: int = 3, y: int = 3) -> None:
    widget.event_generate("<ButtonPress-1>", x=x, y=y)
    widget.event_generate("<ButtonRelease-1>", x=x, y=y)
    widget.update()


def key(widget: tk.Misc, name: str) -> None:
    widget.event_generate(f"<{name}>")
    widget.update()


def box(widget: tk.Misc) -> tuple[int, int, int, int]:
    left, top = widget.winfo_rootx(), widget.winfo_rooty()
    return left, top, left + widget.winfo_width(), top + widget.winfo_height()


@pytest.mark.parametrize("side", ["bottom", "top", "left", "right"])
def test_it_opens_on_the_asked_side_with_the_arrow_at_the_middle_of_the_owner(screen: tk.Tk, side: str) -> None:
    screen.geometry("500x400+300+200")
    owner = button(screen)
    popover = show(panel(owner, side=side)[0])
    own, shown = box(owner), box(popover)
    assert popover.shown_side == side
    assert {"bottom": shown[1] >= own[3], "top": shown[3] <= own[1], "right": shown[0] >= own[2], "left": shown[2] <= own[0]}[side]
    along = 0 if side in ("top", "bottom") else 1
    assert abs(shown[along] + popover.sheet.at - (own[along] + own[along + 2]) / 2) <= 1


def test_it_turns_to_the_other_side_when_the_screen_has_no_room(screen: tk.Tk) -> None:
    screen.geometry(f"300x120+0+{screen.winfo_screenheight() - 120}")
    screen.update()
    owner = button(screen, 0, 80)
    popover = show(panel(owner)[0])
    assert popover.shown_side == "top" and box(popover)[3] <= box(owner)[1]
    assert box(popover)[0] >= 0
    assert box(popover)[0] + popover.sheet.at < box(owner)[2], "the arrow still points at an owner in the corner"
    popover.close()
    popover = show(panel(owner, side="left")[0])
    assert popover.shown_side == "right"


def test_a_panel_larger_than_the_screen_is_cut_to_it(screen: tk.Tk) -> None:
    popover = Popover(button(screen))
    tk.Frame(popover.body, width=5000, height=4000).pack()
    show(popover)
    left, top, right, bottom = box(popover)
    assert left >= 0 and top >= 0 and right <= screen.winfo_screenwidth() and bottom <= screen.winfo_screenheight()


def test_it_points_at_a_place_in_a_widget_and_closes_when_the_rest_of_it_is_clicked(screen: tk.Tk) -> None:
    canvas = tk.Canvas(screen, width=400, height=300)
    canvas.pack()
    screen.update()
    popover = panel(canvas, at=(120, 40))[0]
    show(popover)
    assert box(popover)[0] + popover.sheet.at == canvas.winfo_rootx() + 120
    popover.open(at=(200, 90))
    popover.update()
    assert box(popover)[0] + popover.sheet.at == canvas.winfo_rootx() + 200
    click(canvas, 300, 200)
    assert not popover.is_open


def test_escape_closes_it_and_gives_the_keyboard_back(screen: tk.Tk) -> None:
    before = tk.Entry(screen)
    before.pack()
    before.focus_force()
    popover, entry = panel(button(screen))
    closed: list[bool] = []
    popover.on_close = lambda: closed.append(popover.is_open)
    show(popover)
    assert screen.focus_get() is entry
    entry.insert(0, "kept")
    key(entry, "Escape")
    assert not popover.is_open and not popover.winfo_viewable() and closed == [False]
    assert screen.focus_get() is before
    show(popover)
    assert entry.get() == "kept" and entry.winfo_viewable(), "the content outlives the closing"


def test_a_click_elsewhere_closes_it_and_leaves_the_keyboard_where_the_click_put_it(screen: tk.Tk) -> None:
    owner, other = button(screen), tk.Entry(screen)
    other.pack()
    popover = show(panel(owner)[0])
    click(popover.body)
    assert popover.is_open
    click(other)
    assert not popover.is_open and screen.focus_get() is other


def test_the_owner_toggles_it(screen: tk.Tk) -> None:
    owner = button(screen)
    popover = panel(owner)[0]
    owner.command = popover.toggle
    click(owner)
    assert popover.is_open
    click(owner)
    assert not popover.is_open
    click(owner)
    assert popover.is_open


def test_moving_the_window_closes_it_but_a_layout_change_only_moves_it(screen: tk.Tk) -> None:
    owner = button(screen)
    popover = show(panel(owner)[0])
    before = box(popover)
    owner.place(x=230, y=170)
    screen.update()
    assert popover.is_open and box(popover)[:2] == (before[0] + 30, before[1] + 20)
    screen.geometry("+90+90")
    screen.update()
    assert not popover.is_open


def test_it_grows_with_its_content(screen: tk.Tk) -> None:
    owner = button(screen)
    popover = show(panel(owner, side="top")[0])
    high = popover.winfo_height()
    tk.Frame(popover.body, height=60, width=10).pack()
    screen.update()
    screen.update()
    assert popover.winfo_height() == high + 60 and box(popover)[3] <= box(owner)[1]


def test_a_list_opened_inside_does_not_close_it(screen: tk.Tk) -> None:
    popover = Popover(button(screen))
    field = pickers.DateField(popover.body)
    field.pack()
    show(popover)
    field.open_popup()
    screen.update()
    assert field.is_open and popover.is_open
    click(field._popup)  # type: ignore[arg-type]
    assert field.is_open and popover.is_open
    key(field.entry, "Escape")
    assert not field.is_open and popover.is_open, "the first Escape closes the list"
    key(field.entry, "Escape")
    assert not popover.is_open


def test_the_keyboard_comes_back_when_the_window_manager_gives_it_to_the_main_window(screen: tk.Tk) -> None:
    outside = tk.Entry(screen)
    outside.pack()
    popover = Popover(button(screen))
    field = pickers.DateField(popover.body)
    field.pack()
    show(popover)
    field.open_popup()
    screen.update()
    key(field.entry, "Escape")
    outside.focus_force()  # what a window manager does a moment after the list has gone
    done = tk.BooleanVar(screen)
    screen.after(400, done.set, True)
    screen.wait_variable(done)
    assert popover.is_open and str(screen.tk.call("focus")) == str(field.entry)


def test_the_list_of_a_ttk_combobox_does_not_close_it(screen: tk.Tk) -> None:
    popover = Popover(button(screen))
    combo = ttk.Combobox(popover.body, values=("One", "Two"))
    combo.pack()
    show(popover)
    for _again in range(2):
        key(combo, "Down")
        listbox = f"{combo}.popdown.f.l"
        assert int(screen.tk.call("winfo", "ismapped", f"{combo}.popdown")) and popover.is_open
        screen.tk.call("event", "generate", listbox, "<Down>")
        screen.tk.call("event", "generate", listbox, "<Return>")
        screen.update()
        assert popover.is_open and combo.get() and str(screen.tk.call("focus")) == str(combo)
    key(combo, "Escape")
    assert not popover.is_open


def test_what_was_opened_inside_closes_with_it(screen: tk.Tk) -> None:
    other = tk.Entry(screen)
    other.pack()
    popover = Popover(button(screen))
    field = pickers.DateField(popover.body)
    field.pack()
    inner = Popover(field)
    show(popover)
    show(inner)
    assert inner.is_open and popover.is_open
    inner.close()
    field.open_popup()
    screen.update()
    click(other)
    assert not field.is_open and not popover.is_open and screen.focus_get() is other


def test_only_the_popover_answers_escape_above_an_open_drawer(screen: tk.Tk) -> None:
    drawer = navigation.Drawer(screen, animated=False)
    inside = tk.Entry(drawer.body)
    inside.pack()
    drawer.open()
    screen.update()
    popover = show(panel(inside)[0])
    inside.focus_force()
    key(inside, "Escape")
    assert not popover.is_open and drawer.is_open
    show(popover)
    click(drawer.caption)
    assert not popover.is_open and drawer.is_open
    inside.focus_force()
    key(inside, "Escape")
    assert not drawer.is_open


def test_it_follows_the_theme_while_open(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    popover = Popover(button(screen))
    label = tk.Label(popover.body, text="Text")
    label.pack()
    show(popover)
    attached.set_mode("dark")
    screen.update()
    surface = attached.palette()["surface"]
    assert popover.is_open and {str(part.cget("background")) for part in (popover.body, label)} == {surface}


def test_a_hidden_owner_opens_nothing_and_a_destroyed_one_takes_it_along(screen: tk.Tk) -> None:
    owner = button(screen)
    popover = panel(owner)[0]
    owner.place_forget()
    screen.update()
    popover.open()
    assert not popover.is_open
    owner.place(x=10, y=10)
    screen.update()
    show(popover)
    owner.destroy()
    screen.update()
    assert not popover.is_open and navigation._floats(screen) == []
    popover.close()
    click(screen)


def test_the_window_can_close_with_a_popover_open(screen: tk.Tk) -> None:
    show(panel(button(screen))[0])  # the fixture destroys the window and fails when that raises


def test_bad_arguments_are_named(screen: tk.Tk) -> None:
    for options, message in (({"side": "under"}, "side must be one of .*'under'"), ({"at": 5}, "at must be a place"), ({"at": ("a", 1)}, "at must be a finite"),
                             ({"padding": -1}, "padding must be")):
        with pytest.raises(ValueError, match=message):
            Popover(screen, **options)  # type: ignore[arg-type]


# -- tour ------------------------------------------------------------------------------------------------


def tour(screen: tk.Tk) -> tuple[Tour, list[press.Button], list[bool]]:
    buttons = [button(screen, 30 + 120 * index, 100, f"B{index}") for index in range(3)]
    made = Tour(screen, [Coachmark(owner, f"Title {index}", "What it does.") for index, owner in enumerate(buttons)])
    ends: list[bool] = []
    made.on_end = ends.append
    return made, buttons, ends


def test_the_tour_goes_forth_and_back_and_ends_with_done(screen: tk.Tk) -> None:
    before = tk.Entry(screen)
    before.pack()
    before.focus_force()
    made, buttons, ends = tour(screen)
    assert made.start()
    screen.update()
    assert made.popover is not None and made.popover.owner is buttons[0]
    assert made.popover.counter.cget("text") == "1 of 3" and not made.popover.back_button.winfo_ismapped()
    assert screen.focus_get() is made.popover.next_button
    key(made.popover.next_button, "Return")
    assert made.popover.owner is buttons[1] and made.popover.counter.cget("text") == "2 of 3"
    click(made.popover.back_button)
    assert made.popover.owner is buttons[0]
    key(made.popover, "Right")
    key(made.popover, "Right")
    assert made.popover.next_button.text == "Done"
    click(made.popover.next_button)
    assert ends == [True] and not made.running and made.popover is None and screen.focus_get() is before


def test_escape_ends_the_tour_early_and_a_click_elsewhere_does_not(screen: tk.Tk) -> None:
    made, buttons, ends = tour(screen)
    made.start()
    screen.update()
    click(buttons[2])
    screen.geometry("+80+80")
    screen.update()
    assert made.running and made.popover is not None and made.popover.is_open
    key(made.popover, "Escape")
    assert ends == [False] and not made.running


def test_steps_that_cannot_be_seen_are_left_out(screen: tk.Tk) -> None:
    made, buttons, ends = tour(screen)
    clip = tk.Frame(screen, width=50, height=50)
    clip.place(x=0, y=200)
    outside = tk.Label(clip, text="out of view")
    outside.place(x=80, y=0)
    made.steps.insert(1, Coachmark(outside, "Scrolled away"))
    buttons[1].place_forget()
    screen.update()
    made.start()
    assert made.popover is not None and made.popover.counter.cget("text") == "1 of 2"
    made.next()
    assert made.popover is not None and made.popover.owner is buttons[2]
    made.next()
    assert ends == [True]
    for owner in buttons:
        owner.place_forget()
    screen.update()
    assert not made.start() and not made.running and not Tour(screen).start()


def test_the_tour_goes_on_when_the_widget_of_a_step_is_destroyed(screen: tk.Tk) -> None:
    made, buttons, _ends = tour(screen)
    made.start()
    screen.update()
    buttons[0].destroy()
    screen.update()
    assert made.popover is not None and made.popover.owner is buttons[1]


def test_a_step_needs_a_widget(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="widget must be a widget, not 'search'"):
        Tour(screen, [("search", "Search")])
