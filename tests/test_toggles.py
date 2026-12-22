"""Checkbox and Radio: the mouse, the keyboard, variables, groups and the mixed state."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from test_controls_buttons import click, key, settle, show
from tkraft import look, theme, toggles


def test_a_check_box_flips_on_a_click_and_on_space(tk_root: tk.Tk) -> None:
    box = show(tk_root, toggles.Checkbox(tk_root, "Updates"), 160, 30)
    seen: list[Any] = []
    box.on_change = seen.append
    click(box, 12, 14)
    key(box, "space")
    assert seen == [True, False] and box.value is False


def test_a_disabled_check_box_ignores_the_user_but_not_the_program(tk_root: tk.Tk) -> None:
    box = show(tk_root, toggles.Checkbox(tk_root, "Updates", state="disabled"), 160, 30)
    click(box, 12, 14)
    key(box, "space")
    assert box.value is False
    box.value = True
    assert box.checked is True


def test_a_click_on_a_mixed_box_checks_it(tk_root: tk.Tk) -> None:
    box = show(tk_root, toggles.Checkbox(tk_root, "All", checked=None, tristate=True), 160, 30)
    assert box.value is None
    click(box, 12, 14)
    assert box.value is True
    click(box, 12, 14)
    assert box.value is False
    box.value = None
    assert box.value is None
    plain = toggles.Checkbox(tk_root, "One", checked=True)
    plain.value = None  # an empty field of a record
    assert plain.value is False


@pytest.mark.parametrize(("kind", "on", "mixed"), [(tk.IntVar, 1, -1), (tk.StringVar, "1", "mixed")])
def test_a_check_box_and_its_variable_follow_each_other(tk_root: tk.Tk, kind: Any, on: Any, mixed: Any) -> None:
    variable = kind(tk_root)
    box = toggles.Checkbox(tk_root, "All", variable=variable, tristate=True)
    seen: list[Any] = []
    box.on_change = seen.append
    box.toggle()
    assert variable.get() == on
    box.value = None
    assert variable.get() == mixed
    variable.set(on)
    assert box.value is True and seen == [True, None, True]


def test_a_boolean_variable_works_and_the_check_box_lets_go_of_it(tk_root: tk.Tk) -> None:
    variable = tk.BooleanVar(tk_root, True)
    box = toggles.Checkbox(tk_root, "Updates", variable=variable)
    assert box.value is True
    box.toggle()
    assert variable.get() is False
    box.destroy()
    tk_root.update()
    assert variable.trace_info() == []
    variable.set(True)


def test_text_in_an_int_variable_is_ignored(tk_root: tk.Tk) -> None:
    variable = tk.IntVar(tk_root, 1)
    box = toggles.Checkbox(tk_root, "Updates", variable=variable)
    tk_root.setvar(str(variable), "half")
    assert box.value is True


def test_bad_arguments_are_refused(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="variable must be a tkinter variable"):
        toggles.Checkbox(tk_root, variable="x")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="variable must be an IntVar"):
        toggles.Checkbox(tk_root, variable=tk.BooleanVar(tk_root), tristate=True)
    with pytest.raises(ValueError, match="variable must be a tkinter variable"):
        toggles.Radio(tk_root, "A", "a", None)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="state must be"):
        toggles.Checkbox(tk_root, state="gone")


def test_a_long_description_wraps_and_makes_the_control_taller(tk_root: tk.Tk) -> None:
    box = toggles.Checkbox(tk_root, "Updates", description="At most one message a week, never on a Sunday, and you can stop it.")
    tk_root.deiconify()
    tk_root.geometry("600x300")
    box.pack()
    tk_root.update()
    before = box.winfo_height()
    box.pack_forget()
    tk_root.geometry("170x300")
    box.pack(fill="x")
    settle(tk_root, lambda: box.winfo_height() > before)
    assert box.bbox("all")[3] <= box.winfo_height() + 1


def group(root: tk.Tk, variable: tk.Variable, options: list[Any]) -> list[toggles.Radio]:
    root.deiconify()
    made = [toggles.Radio(root, str(option), option, variable) for option in options]
    for radio in made:
        radio.pack(anchor="w")
    root.update()
    return made


def test_choosing_a_radio_clears_the_others_and_writes_the_variable(tk_root: tk.Tk) -> None:
    variable = tk.StringVar(tk_root, "a")
    first, second, _third = group(tk_root, variable, ["a", "b", "c"])
    seen: list[Any] = []
    first.on_change = second.on_change = seen.append
    click(second, 12, 14)
    assert variable.get() == "b" and (first.value, second.value) == (False, True) and sorted(seen) == [False, True]
    second.value = False
    assert second.value is True
    variable.set("a")
    assert first.value is True


def test_the_arrow_keys_move_the_choice_past_disabled_radios(tk_root: tk.Tk) -> None:
    variable = tk.IntVar(tk_root, 1)
    first, second, third = group(tk_root, variable, [1, 2, 3])
    second.configure(state="disabled")
    key(first, "Down")
    assert variable.get() == 3 and tk_root.focus_get() is third
    key(third, "Right")
    assert variable.get() == 1
    key(first, "Up")
    assert variable.get() == 3


def test_the_tab_key_stops_once_in_a_group(tk_root: tk.Tk) -> None:
    variable = tk.StringVar(tk_root)
    radios = group(tk_root, variable, ["a", "b", "c"])
    stops = lambda: [str(radio.cget("takefocus")) for radio in radios]  # noqa: E731
    assert stops() == ["1", "0", "0"]
    variable.set("c")
    tk_root.update()
    assert stops() == ["0", "0", "1"]
    radios[2].configure(state="disabled")
    tk_root.update()
    assert stops() == ["1", "0", "0"]


def test_the_colours_follow_the_theme(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    box = show(tk_root, toggles.Checkbox(tk_root, "Updates", description="Weekly"), 200, 50)
    attached.set_mode("dark")
    inks = lambda: {box.itemcget(item, "fill") for item in box.find_all() if box.type(item) == "text"}  # noqa: E731
    settle(tk_root, lambda: inks() == {look.colours(box)["text"], look.colours(box)["text_muted"]})
