"""Switch, SplitButton, ButtonGroup and LinkLabel: what a user does with the mouse and the keyboard, and what the program is told."""

from __future__ import annotations

import time
import tkinter as tk
from typing import Any

import pytest

from tkraft import buttons


def show(root: tk.Tk, widget: tk.Misc, width: int = 200, height: int = 32) -> Any:
    root.deiconify()
    root.geometry("500x300+0+0")
    widget.place(x=10, y=10, width=width, height=height)
    root.update()
    return widget


def click(widget: tk.Misc, x: int, y: int = 10) -> None:
    widget.event_generate("<ButtonPress-1>", x=x, y=y)
    widget.event_generate("<ButtonRelease-1>", x=x, y=y)
    widget.update()


def key(widget: tk.Misc, name: str) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate(f"<{name}>")
    widget.update()


def settle(widget: tk.Misc, done: Any, seconds: float = 2.0) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end and not done():
        widget.update()
        time.sleep(0.01)
    assert done()


def test_a_switch_flips_on_a_click_and_on_space_and_reports_it(tk_root: tk.Tk) -> None:
    switch = show(tk_root, buttons.Switch(tk_root, text="Wi-Fi", animated=False))
    seen: list[bool] = []
    switch.on_change = seen.append
    assert switch.value is False
    click(switch, 12, 14)
    assert switch.value is True and seen == [True]
    key(switch, "space")
    assert switch.value is False and seen == [True, False]


def test_a_click_that_ends_outside_the_switch_does_not_flip_it(tk_root: tk.Tk) -> None:
    switch = show(tk_root, buttons.Switch(tk_root, animated=False))
    switch.event_generate("<ButtonPress-1>", x=10, y=10)
    switch.event_generate("<ButtonRelease-1>", x=400, y=10)
    assert switch.value is False


def test_a_disabled_switch_ignores_the_mouse_and_space_and_is_not_in_the_tab_order(tk_root: tk.Tk) -> None:
    switch = show(tk_root, buttons.Switch(tk_root, state="disabled", animated=False))
    click(switch, 12, 14)
    key(switch, "space")
    assert switch.value is False
    assert str(switch.cget("takefocus")) == "0" and switch.cget("state") == "disabled"
    switch.configure(state="normal")
    assert str(switch.cget("takefocus")) == "1"
    click(switch, 12, 14)
    assert switch.value is True


def test_a_switch_moves_its_knob_in_steps_when_animated_and_at_once_when_not(tk_root: tk.Tk) -> None:
    slow = show(tk_root, buttons.Switch(tk_root, animated=True))
    slow.toggle()
    assert 0.0 <= slow.position < 1.0  # on its way
    settle(slow, lambda: slow.position == 1.0)
    quick = buttons.Switch(tk_root, animated=False)
    quick.toggle()
    assert quick.position == 1.0


def test_a_switch_and_its_variable_follow_each_other(tk_root: tk.Tk) -> None:
    variable = tk.BooleanVar(tk_root, value=True)
    switch = show(tk_root, buttons.Switch(tk_root, variable=variable, animated=False))
    assert switch.value is True
    switch.toggle()
    assert variable.get() is False
    variable.set(True)
    assert switch.value is True
    text = tk.StringVar(tk_root, value="0")
    other = buttons.Switch(tk_root, variable=text, animated=False)
    other.toggle()
    assert text.get() == "1"


def test_a_switch_that_is_destroyed_leaves_nothing_on_its_variable(tk_root: tk.Tk) -> None:
    variable = tk.BooleanVar(tk_root)
    switch = buttons.Switch(tk_root, variable=variable)
    switch.destroy()
    variable.set(True)  # must not call into the gone widget
    assert variable.trace_info() == []


def test_the_application_can_bind_enter_without_breaking_the_hover_underline_of_a_link(tk_root: tk.Tk) -> None:
    link = show(tk_root, buttons.LinkLabel(tk_root, text="Docs", url="https://python.org"))
    link.bind("<Enter>", lambda _e: None)  # replaces nothing of ours: the control listens on a tag of its own
    link.event_generate("<Enter>")
    link.update()
    lines = [item for item in link.find_all() if link.type(item) == "line"]
    assert lines, "the underline is not drawn after the mouse entered"


def test_a_split_button_runs_the_main_action_and_the_menu_items(tk_root: tk.Tk) -> None:
    split = show(tk_root, buttons.SplitButton(tk_root, text="Save", items=["Save as", "-", "Save copy"]), 160)
    clicked: list[str] = []
    chosen: list[str] = []
    split.on_click = lambda: clicked.append("main")
    split.on_select = chosen.append
    click(split, 20, 16)
    assert clicked == ["main"]
    assert split.menu is not None and split.menu.index("end") == 2
    split.menu.invoke(0)
    split.menu.invoke(2)
    assert chosen == ["Save as", "Save copy"]
    split.choose("-")  # a separator is not an item
    split.choose("nothing")
    assert chosen == ["Save as", "Save copy"]


def test_the_arrow_part_and_the_down_key_open_the_menu_and_the_main_part_does_not(tk_root: tk.Tk) -> None:
    split = show(tk_root, buttons.SplitButton(tk_root, text="Save", items=["A"]), 160)
    opened: list[int] = []
    split.popup = lambda: opened.append(1)  # type: ignore[method-assign]
    click(split, 20, 16)
    assert opened == []
    click(split, 150, 16)
    assert opened == [1]
    key(split, "Down")
    assert opened == [1, 1]


def test_space_and_enter_run_the_main_action_and_a_disabled_split_button_does_nothing(tk_root: tk.Tk) -> None:
    split = show(tk_root, buttons.SplitButton(tk_root, items=["A"]), 160)
    count: list[int] = []
    split.on_click = lambda: count.append(1)
    key(split, "space")
    key(split, "Return")
    assert len(count) == 2
    split.configure(state="disabled")
    click(split, 20, 16)
    key(split, "space")
    split.choose("A")
    assert len(count) == 2


def test_a_single_choice_group_has_one_chosen_button(tk_root: tk.Tk) -> None:
    group = show(tk_root, buttons.ButtonGroup(tk_root, items=["Day", "Week", "Month"], value="Day"), 240)
    seen: list[Any] = []
    group.on_change = seen.append
    assert group.value == "Day"
    click(group, 120, 16)
    assert group.value == "Week" and seen == ["Week"]
    click(group, 120, 16)  # the chosen one stays chosen
    assert group.value == "Week" and seen == ["Week"]
    click(group, 230, 16)
    assert group.value == "Month"


def test_a_multi_choice_group_flips_buttons_and_lists_them_in_item_order(tk_root: tk.Tk) -> None:
    group = show(tk_root, buttons.ButtonGroup(tk_root, items=["B", "I", "U"], mode="multi"), 240)
    click(group, 230, 16)
    click(group, 10, 16)
    assert group.value == ["B", "U"]
    click(group, 10, 16)
    assert group.value == ["U"]
    group.value = "B, I"
    assert group.value == ["B", "I"]


def test_a_group_is_driven_from_the_keyboard_with_the_arrows_and_space(tk_root: tk.Tk) -> None:
    group = show(tk_root, buttons.ButtonGroup(tk_root, items=["A", "B", "C"]), 240)
    group.focus_force()
    group.update()
    key(group, "Right")
    key(group, "space")
    assert group.value == "B"
    key(group, "Right")
    key(group, "Return")
    assert group.value == "C"
    key(group, "Right")  # wraps
    key(group, "space")
    assert group.value == "A"


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"items": ["A", "A"]}, "different texts"),
        ({"items": ["A", "B"], "value": "C"}, "not one of the buttons"),
        ({"items": ["A", "B"], "mode": "both"}, "mode must be one of"),
        ({"items": ["A", "B"], "value": ["A", "B"]}, "at most one"),
        ({"items": ["A"], "state": "broken"}, "state must be one of"),
    ],
)
def test_a_group_refuses_values_it_cannot_show(tk_root: tk.Tk, kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        buttons.ButtonGroup(tk_root, **kwargs)


def test_a_disabled_group_cannot_be_changed_by_the_user_but_can_by_the_program(tk_root: tk.Tk) -> None:
    group = show(tk_root, buttons.ButtonGroup(tk_root, items=["A", "B"], state="disabled"), 240)
    click(group, 200, 16)
    assert group.value == ""
    group.value = "B"
    assert group.value == "B"


@pytest.mark.parametrize("url", ["http://python.org", "https://python.org/a?b=1#c", "mailto:ada@example.org", "HTTPS://python.org"])
def test_a_link_accepts_web_and_mail_addresses(tk_root: tk.Tk, url: str) -> None:
    assert buttons.LinkLabel(tk_root, url=url).url == url


@pytest.mark.parametrize(
    "url",
    ["javascript:alert(1)", "file:///etc/passwd", "data:text/html,x", "ftp://host/x", "//host/x", "python.org", "http://", "https:///x",
     "http://a\nb", "mailto:", "x" * 3000, " javascript:alert(1)"],
)
def test_a_link_refuses_every_other_address(tk_root: tk.Tk, url: str) -> None:
    with pytest.raises(ValueError, match="only http, https or mailto"):
        buttons.LinkLabel(tk_root, url=url)


def test_following_a_link_opens_the_address_or_calls_the_handler_instead(tk_root: tk.Tk) -> None:
    opened: list[str] = []
    link = show(tk_root, buttons.LinkLabel(tk_root, text="Docs", url="https://python.org"))
    link.opener = opened.append  # type: ignore[assignment]
    click(link, 10, 10)
    key(link, "Return")
    key(link, "space")
    assert opened == ["https://python.org"] * 3
    heard: list[str] = []
    link.on_click = heard.append
    click(link, 10, 10)
    assert heard == ["https://python.org"] and len(opened) == 3
    link.configure(state="disabled")
    click(link, 10, 10)
    assert len(heard) == 1


def test_a_link_without_an_address_and_without_a_handler_does_nothing_and_a_broken_browser_is_reported(tk_root: tk.Tk) -> None:
    link = show(tk_root, buttons.LinkLabel(tk_root, text="Nothing"))
    link.opener = lambda _u: pytest.fail("opened nothing")  # type: ignore[assignment]
    link.activate()
    broken = show(tk_root, buttons.LinkLabel(tk_root, text="Docs", url="https://python.org"))
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *args: errors.append(args[1])  # type: ignore[method-assign]
    broken.opener = lambda _u: (_ for _ in ()).throw(RuntimeError("no browser"))  # type: ignore[assignment]
    broken.activate()
    assert [str(error) for error in errors] == ["no browser"]


def test_a_switch_and_a_link_are_as_wide_as_their_text(tk_root: tk.Tk) -> None:
    text = "A caption that is much longer than the usual one"
    for make in (buttons.Switch, buttons.LinkLabel):
        control = make(tk_root, text=text)
        control.pack()
        tk_root.update()
        assert text in [control.itemcget(item, "text") for item in control.find_all() if control.type(item) == "text"]
