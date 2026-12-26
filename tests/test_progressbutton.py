"""ProgressButton: the face fills with the work, the end states come and go, and a press while working cancels."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from test_controls_buttons import click, key, settle, show
from tkraft import look, paint, theme
from tkraft.progressbutton import ProgressButton


def make(root: tk.Tk, **options: Any) -> ProgressButton:
    return show(root, ProgressButton(root, "Upload", **options), 160, 34)


def texts(button: ProgressButton) -> list[str]:
    button.update()
    return [button.itemcget(item, "text") for item in button.find_withtag("all") if button.type(item) == "text"]


def filled(button: ProgressButton) -> int:
    """The width of the filled part that is drawn."""
    button.update()
    return sum(button.bbox(item)[2] - button.bbox(item)[0] for item in button.find_withtag("progress") if button.type(item) == "image")


def test_the_face_fills_with_the_progress_and_the_text_follows(tk_root: tk.Tk) -> None:
    seen: list[float] = []
    button = make(tk_root, working_text="Sending {percent} %")
    button.on_change = seen.append
    assert button.phase == "idle" and texts(button) == ["Upload"] and filled(button) == 0
    button.start()
    assert button.phase == "working" and texts(button) == ["Sending 0 %"]
    button.progress = 0.5
    half = filled(button)
    assert texts(button) == ["Sending 50 %"] and 70 <= half <= 90
    button.progress = 7
    assert button.progress == button.value == 1.0 and filled(button) > half
    assert seen == [0.5, 1.0]


def test_the_working_text_may_be_a_function_and_the_width_stays(tk_root: tk.Tk) -> None:
    button = ProgressButton(tk_root, "Go", working_text=lambda done: f"{round(done * 300)} of 300 files")
    button.pack()
    tk_root.update()
    wide = button.winfo_reqwidth()
    button.start()
    button.progress = 1
    tk_root.update()
    assert button.winfo_reqwidth() == wide and texts(button) == ["300 of 300 files"]


def test_progress_reported_while_not_working_is_ignored(tk_root: tk.Tk) -> None:
    button = make(tk_root)
    button.progress = 0.4
    assert button.phase == "idle" and button.progress == 0.0
    button.start()
    button.reset()
    button.progress = 0.9  # a late report of work that was cancelled
    assert button.phase == "idle" and filled(button) == 0


def test_a_press_while_working_does_nothing_without_a_cancel_handler(tk_root: tk.Tk) -> None:
    runs: list[str] = []
    button = make(tk_root, command=lambda: runs.append("run"))
    click(button, 20)
    button.start()
    click(button, 20)
    key(button, "space")
    key(button, "Return")
    assert runs == ["run"] and button.invoke() is None and runs == ["run"]
    assert button.phase == "working"


def test_a_press_while_working_calls_the_cancel_handler(tk_root: tk.Tk) -> None:
    runs: list[str] = []
    button = make(tk_root, command=lambda: runs.append("run"))
    button.cancel = lambda: (runs.append("cancel"), button.reset())
    button.start()
    click(button, 20)
    assert runs == ["cancel"] and button.phase == "idle"
    button.start()
    key(button, "space")
    assert runs == ["cancel", "cancel"]
    button.start()
    button.configure(state="disabled")
    click(button, 20)
    assert runs == ["cancel", "cancel"] and button.phase == "working"


@pytest.mark.parametrize(("finish", "phase", "words"), [("done", "done", "Sent"), ("fail", "failed", "No luck")])
def test_an_end_state_goes_back_after_a_while(tk_root: tk.Tk, finish: str, phase: str, words: str) -> None:
    button = make(tk_root, done_text="Sent", failed_text="No luck", reset_after=1500)  # long enough to be seen on a busy machine
    button.start()
    getattr(button, finish)()
    assert button.phase == phase and texts(button) == [words]
    settle(button, lambda: button.phase == "idle", seconds=15)
    assert texts(button) == ["Upload"] and button.progress == 0.0


def test_an_end_state_stays_until_reset_or_a_press_when_reset_after_is_zero(tk_root: tk.Tk) -> None:
    runs: list[int] = []
    button = make(tk_root, command=lambda: runs.append(1), reset_after=0)
    button.done()
    tk_root.after(80)
    tk_root.update()
    assert button.phase == "done"
    button.reset()
    assert button.phase == "idle"
    button.fail()
    click(button, 20)
    assert button.phase == "idle" and runs == [1]


def test_work_started_again_is_not_ended_by_the_old_timer(tk_root: tk.Tk) -> None:
    button = make(tk_root, reset_after=40)
    button.done()
    button.start()
    tk_root.after(100)
    tk_root.update()
    assert button.phase == "working"


@pytest.mark.parametrize("style", ["modern-light", "modern-dark", "win95", "beos"])
def test_the_text_reads_on_the_filled_and_the_empty_part(tk_root: tk.Tk, style: str) -> None:
    name, _, mode = style.partition("-")
    theme.attach(tk_root, {"style": name, "mode": mode or "light"})
    for kind in ("default", "accent", "soft", "ghost", "danger"):
        button = make(tk_root, kind=kind)
        for act in (button.start, button.done, button.fail):
            act()
            empty, full, ink = button._shades(look.colours(button))
            for face in (empty, full):
                assert theme.contrast_ratio(look.hex_of(tuple(button.winfo_rgb(ink)[i] >> 8 for i in range(3))),
                                            look.hex_of(tuple(button.winfo_rgb(face)[i] >> 8 for i in range(3)))) >= 4.5, (kind, button.phase)
            assert empty != full
        button.destroy()


def test_it_ends_cleanly_while_waiting_to_reset(tk_root: tk.Tk) -> None:
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *args: errors.append(args)  # type: ignore[method-assign]
    button = make(tk_root, reset_after=20)
    button.done()
    button.destroy()
    tk_root.after(60)
    tk_root.update()
    assert errors == []


def test_bad_arguments_name_themselves(tk_root: tk.Tk) -> None:
    for options, word in (({"reset_after": -1}, "reset_after"), ({"working_text": 5}, "working_text"), ({"cancel": "no"}, "cancel")):
        with pytest.raises(ValueError, match=word):
            ProgressButton(tk_root, "x", **options)
    button = ProgressButton(tk_root, "x")
    button.start()
    for wrong in (float("nan"), float("inf"), "half", None):
        with pytest.raises(ValueError, match="progress"):
            button.progress = wrong
    button.configure(done_text="Ok", reset_after=5)
    assert button.cget("done_text") == "Ok" and button.cget("reset_after") == 5


def test_a_loading_button_that_works_keeps_its_pictures(tk_root: tk.Tk) -> None:
    button = make(tk_root, loading=True)
    button.start()
    button.progress = 0.5
    turned = button._angle
    settle(button, lambda: button._angle != turned)
    shown = [button.itemcget(item, "image") for item in button.find_all() if button.type(item) == "image"]
    assert shown and set(shown) <= set(tk_root.image_names())  # an image nobody holds is gone, and its item blank
    assert filled(button) > 0


def ratio(widget: tk.Misc, first: str, second: str) -> float:
    return theme.contrast_ratio(*(look.hex_of(paint.rgb(widget, colour)) for colour in (first, second)))


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_the_text_reads_at_seven_to_one_and_the_failed_mark_at_three_in_high_contrast(tk_root: tk.Tk, mode: str) -> None:
    yellow = {"light": "#ffff00", "dark": "#ffff00"}  # its tint behind white text reads at only 6.4 when made to the full
    theme.attach(tk_root, {"contrast": "high", "mode": mode, "colors": {"success": yellow}})
    button = make(tk_root)
    for enter in (button.start, button.done, button.fail):
        enter()
        button.update()
        empty, full, ink = button._shades(look.colours(button))
        for ground in (empty, full):
            assert ratio(button, ink, ground) >= 7, (button.phase, ink, ground)
    mark = button._tone(look.colours(button), ink)
    assert all(ratio(button, mark, ground) >= 3 for ground in (empty, full))


def test_the_focus_ring_is_as_wide_as_the_others_in_high_contrast(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"contrast": "high"})
    button = make(tk_root)
    button.start()
    button.focus_force()
    settle(button, lambda: button.ringed)
    drawn: list[float] = []
    original = button.round_rect
    button.round_rect = lambda *args, **options: (drawn.append(options.get("width", 0)), original(*args, **options))[1]  # type: ignore[method-assign]
    button.progress = 0.5
    button.update()
    assert drawn and drawn[0] == look.focus_width(button) == 3 * look.px(button, 1)


def test_the_percent_is_the_one_reached_and_100_only_when_done(tk_root: tk.Tk) -> None:
    button = make(tk_root, working_text="{percent}%")
    button.start()
    for step in range(101):
        button.progress = step / 100
        assert texts(button) == [f"{step}%"]
    button.progress = 0.9999999999999999
    assert texts(button) == ["99%"]
