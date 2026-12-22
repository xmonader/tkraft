"""Button and IconButton: the mouse, the keyboard, loading, options, colours inside ttk parents, and timers."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

import pytest

from test_controls_buttons import click, key, settle, show
from tkraft import look, press, theme


def jobs(root: tk.Misc) -> tuple[str, ...]:
    return root.tk.splitlist(root.tk.call("after", "info"))


def test_a_click_space_enter_and_invoke_run_the_command(tk_root: tk.Tk) -> None:
    runs: list[int] = []
    button = show(tk_root, press.Button(tk_root, "Save", lambda: runs.append(1) or len(runs)), 100, 34)
    click(button, 20)
    key(button, "space")
    key(button, "Return")
    assert len(runs) == 3
    assert button.invoke() == 4


def test_a_click_that_ends_outside_does_nothing(tk_root: tk.Tk) -> None:
    runs: list[int] = []
    button = show(tk_root, press.Button(tk_root, "Save", lambda: runs.append(1)), 100, 34)
    button.event_generate("<ButtonPress-1>", x=10, y=10)
    assert button.held == "main"
    button.event_generate("<ButtonRelease-1>", x=300, y=10)
    assert runs == [] and button.held == ""


def test_a_disabled_or_loading_button_ignores_the_user(tk_root: tk.Tk) -> None:
    runs: list[int] = []
    button = show(tk_root, press.Button(tk_root, "Save", lambda: runs.append(1), state="disabled"), 100, 34)
    click(button, 20)
    key(button, "space")
    assert button.invoke() is None and str(button.cget("takefocus")) == "0"
    button.configure(state="normal", loading=True)
    click(button, 20)
    key(button, "Return")
    assert button.invoke() is None and runs == []
    button.loading = False
    click(button, 20)
    assert runs == [1]


def test_the_spinner_turns_while_it_shows_and_ends_with_the_button(tk_root: tk.Tk) -> None:
    button = show(tk_root, press.Button(tk_root, "Save", loading=True), 120, 34)
    settle(button, lambda: button._angle > 0)
    button.place_forget()
    settle(button, lambda: not button._spinner.running)
    button.place(x=0, y=0)
    settle(button, lambda: button._spinner.running)
    button.loading = False
    assert not button._spinner.running
    button.loading = True
    tk_root.update()
    assert button._spinner.running
    job = button._spinner._job
    button.destroy()
    assert job not in jobs(tk_root)


def test_the_spinner_goes_on_when_a_hidden_parent_shows_again(tk_root: tk.Tk) -> None:
    frame = tk.Frame(tk_root)
    show(tk_root, frame, 200, 50)
    button = press.Button(frame, "Save", loading=True)
    button.pack()
    settle(button, lambda: button._spinner.running)
    frame.place_forget()
    settle(button, lambda: not button._spinner.running)
    frame.place(x=0, y=0)
    settle(button, lambda: button._spinner.running)


def test_a_slow_program_gets_fewer_ticks_so_that_update_returns(tk_root: tk.Tk) -> None:
    import time

    button = show(tk_root, press.Button(tk_root, "Save"), 120, 34)
    ticker = press.Ticker(button, 10, lambda: time.sleep(0.03))
    other = press.Ticker(button, 10, lambda: time.sleep(0.03))
    ticker.start()
    other.start()
    end = time.monotonic() + 0.5
    while time.monotonic() < end:
        tk_root.update()
    assert ticker._pause > 10 or other._pause > 10
    ticker.stop()
    other.stop()


def test_a_button_is_as_wide_as_its_content_and_keeps_a_given_width(tk_root: tk.Tk) -> None:
    short, long = press.Button(tk_root, "Go"), press.Button(tk_root, "Go to the next page", icon="arrow_right", icon_side="right")
    assert int(long.cget("width")) > int(short.cget("width")) > 0
    before = int(short.cget("width"))
    short.text = "Go to the next page"
    assert int(short.cget("width")) > before
    fixed = press.Button(tk_root, "Go to the next page", width=60)
    fixed.text = "Even longer than it was before"
    assert int(fixed.cget("width")) == 60
    show(tk_root, fixed, 60, 34)
    texts = [fixed.itemcget(item, "text") for item in fixed.find_all() if fixed.type(item) == "text"]
    assert texts and texts[0].endswith("\u2026")


def test_options_work_through_configure_and_cget_and_a_bad_one_changes_nothing(tk_root: tk.Tk) -> None:
    button = press.Button(tk_root, "Save")
    button.configure(text="Send", kind="accent", size="lg")
    assert (button.cget("text"), button["kind"], button.cget("size")) == ("Send", "accent", "lg")
    assert button.configure("text")[4] == "Send" and "kind" in button.configure() and "text" in button.keys()
    with pytest.raises(ValueError, match="kind must be one of"):
        button.configure(text="Changed", kind="loud")
    assert button.text == "Send"


@pytest.mark.parametrize(("options", "message"), [
    ({"kind": "loud"}, "kind must be one of .*'loud'"), ({"size": "xl"}, "size must be one of"), ({"icon": "nope"}, "icon must be a name"),
    ({"icon_side": "top"}, "icon_side must be one of"), ({"command": 3}, "command must be a function"), ({"state": "off"}, "state must be one of")])
def test_a_button_refuses_bad_arguments(tk_root: tk.Tk, options: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        press.Button(tk_root, "Save", **options)


def test_the_focus_ring_shows_for_the_keyboard_and_not_after_a_click(tk_root: tk.Tk) -> None:
    button = show(tk_root, press.Button(tk_root, "Save"), 100, 34)
    tk_root.focus_force()
    tk_root.update()
    click(button, 20)
    settle(button, lambda: button._focused)
    assert not button.ringed
    key(button, "space")
    assert button.ringed and button.find_withtag("ring")


def test_a_command_may_destroy_its_button(tk_root: tk.Tk) -> None:
    button = show(tk_root, press.Button(tk_root, "Close", lambda: button.destroy()), 100, 34)
    click_target = button
    click_target.event_generate("<ButtonPress-1>", x=5, y=5)
    click_target.event_generate("<ButtonRelease-1>", x=5, y=5)
    tk_root.update()
    assert not button.winfo_exists()
    toggle = show(tk_root, press.IconButton(tk_root, "star", toggle=True), 34, 34)
    toggle.on_change = lambda _down: toggle.destroy()
    toggle.invoke()
    assert not toggle.winfo_exists()


def test_a_toggle_button_stays_down_and_reports_it(tk_root: tk.Tk) -> None:
    runs: list[Any] = []
    button = show(tk_root, press.IconButton(tk_root, "star", lambda: runs.append("run"), toggle=True, round=True), 34, 34)
    button.on_change = runs.append
    click(button, 10)
    assert button.value is True and runs == [True, "run"]
    button.value = False
    assert runs == [True, "run", False]
    plain = press.IconButton(tk_root, "star")
    with pytest.raises(ValueError, match="toggle=True"):
        plain.value = True
    with pytest.raises(ValueError, match="icon must be"):
        press.IconButton(tk_root, "")


def test_the_tooltip_follows_the_option(tk_root: tk.Tk) -> None:
    button = press.IconButton(tk_root, "star", tooltip="Favourite")
    button.tooltip = "Remove"
    assert button._tip.text() == "Remove"


def test_the_background_is_that_of_the_ttk_parent_and_follows_the_theme(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    parents = {style: ttk.Frame(tk_root, style=style, padding=20) for style in ("TFrame", "Surface.TFrame", "Card.TFrame", "Panel.TFrame")}
    buttons = {}
    tk_root.deiconify()
    for style, parent in parents.items():
        parent.pack()
        buttons[style] = press.Button(parent, "Save", kind="ghost")
        buttons[style].pack()
    for mode in ("light", "dark"):
        attached.set_mode(mode)
        palette = look.colours(tk_root)
        for style, button in buttons.items():
            wanted = palette["window" if style == "TFrame" else "surface"]
            settle(tk_root, lambda: str(button.cget("background")) == wanted)  # noqa: B023


def test_a_button_works_without_a_theme_in_every_kind_and_size(tk_root: tk.Tk) -> None:
    for kind in press.KINDS:
        for size in press.SIZES:
            for button in (press.Button(tk_root, "Save", kind=kind, size=size, icon="save"), press.IconButton(tk_root, "save", kind=kind, size=size)):
                button.pack()
    tk_root.deiconify()
    tk_root.update()
    assert all(child.find_all() for child in tk_root.winfo_children())
