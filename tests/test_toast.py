"""Toasts stack, expire, queue past the limit, follow the theme and can be raised from a worker thread."""

from __future__ import annotations

import threading
import time
import tkinter as tk

import pytest

from tkraft import look, theme
from tkraft.overlay import FlatButton
from tkraft.toast import Toast


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("600x400")
    tk_root.update()
    return tk_root


def _pump(root: tk.Tk, milliseconds: int) -> None:
    end = time.monotonic() + milliseconds / 1000
    while time.monotonic() < end:
        root.update()
        time.sleep(0.01)


def _rest(root: tk.Tk, toast: Toast) -> None:
    """Wait until the toasts have come to rest, which is when their time starts."""
    end = time.monotonic() + 5
    while time.monotonic() < end and not all(item.deadline for item in toast._shown):
        root.update()


def _frames(toast: Toast) -> list[tk.Frame]:
    return [item.frame for item in toast._shown if item.frame is not None]


def test_a_toast_appears_in_the_corner_and_goes_away_on_its_own(window: tk.Tk) -> None:
    toast = Toast(window, duration=150)
    number = toast.success("Saved")
    window.update()
    assert toast.visible == [number]
    frame = _frames(toast)[0]
    assert frame.winfo_ismapped() and frame.winfo_x() + frame.winfo_width() <= 600 and frame.winfo_y() + frame.winfo_height() <= 400
    assert frame.winfo_x() + frame.winfo_width() > 550 and frame.winfo_y() > 200, "bottom right is the default corner"
    _pump(window, 500)
    assert toast.visible == [] and not frame.winfo_exists()


def test_toasts_stack_without_overlapping_and_the_newest_is_furthest_from_the_corner(window: tk.Tk) -> None:
    toast = Toast(window, duration=0, position="top_left")
    for text in ("one", "two", "three"):
        toast.info(text)
    window.update()
    frames = _frames(toast)
    tops = [frame.winfo_y() for frame in frames]
    assert tops == sorted(tops) and len(set(tops)) == 3
    for first, second in zip(frames, frames[1:]):
        assert first.winfo_y() + first.winfo_height() <= second.winfo_y(), "no two toasts overlap"


def test_toasts_past_the_limit_wait_and_appear_when_room_is_made(window: tk.Tk) -> None:
    toast = Toast(window, duration=0, max_visible=2)
    numbers = [toast.info(str(i)) for i in range(4)]
    window.update()
    assert toast.visible == numbers[:2] and toast.queued == numbers[2:]
    toast.dismiss(numbers[0])
    assert toast.visible == [numbers[1], numbers[2]] and toast.queued == [numbers[3]]
    toast.clear()
    assert toast.visible == [] and toast.queued == []


def test_a_click_dismisses_and_runs_the_callback(window: tk.Tk) -> None:
    toast = Toast(window, duration=0)
    seen: list[str] = []
    number = toast.warning("careful", on_click=lambda: seen.append("clicked"))
    window.update()
    _frames(toast)[0].event_generate("<Button-1>", x=3, y=3)
    window.update()
    assert seen == ["clicked"] and number not in toast.visible


def test_a_toast_stays_while_the_pointer_is_on_it(window: tk.Tk) -> None:
    toast = Toast(window, duration=600)
    toast.info("hold on")
    window.update()
    _frames(toast)[0].event_generate("<Enter>")
    _pump(window, 900)
    assert len(toast.visible) == 1, "the timer is paused while the pointer rests on the toast"
    _frames(toast)[0].event_generate("<Leave>")
    _pump(window, 1500)
    assert toast.visible == []


def test_each_kind_has_its_own_colour_and_the_theme_decides_the_rest(window: tk.Tk) -> None:
    toast = Toast(window, duration=0, max_visible=4)
    for kind in ("info", "success", "warning", "error"):
        toast.show(kind, kind)
    window.update()
    colours = [item.icon.colour for item in toast._shown]
    assert len(set(colours)) == 4
    assert colours[0] == look.colours(window)["accent"] and colours[3] == look.colours(window)["danger"]
    size = toast._shown[0].icon.across
    assert {item.icon.winfo_width() for item in toast._shown} == {size}


def test_a_worker_thread_can_raise_a_toast(window: tk.Tk) -> None:
    toast = Toast(window, duration=0)
    numbers: list[int] = []
    worker = threading.Thread(target=lambda: numbers.append(toast.error("from a thread", title="Worker")))
    worker.start()
    worker.join()
    assert toast.visible == []  # nothing was touched off the Tk thread
    _pump(window, 300)
    assert toast.visible == numbers and toast.history == [(numbers[0], "error", "from a thread")]


def test_bad_arguments_are_named(window: tk.Tk) -> None:
    with pytest.raises(ValueError, match="unknown position 'middle'"):
        Toast(window, position="middle")
    with pytest.raises(ValueError, match="max_visible"):
        Toast(window, max_visible=0)
    toast = Toast(window)
    with pytest.raises(ValueError, match="unknown kind 'loud'"):
        toast.show("x", "loud")
    with pytest.raises(ValueError, match="cannot be negative"):
        toast.show("x", duration=-1)


def test_a_toast_after_the_window_is_gone_does_nothing(tk_root: tk.Tk) -> None:
    host = tk.Toplevel(tk_root)
    toast = Toast(host)
    host.destroy()
    toast.info("late")
    tk_root.update()
    assert toast.visible == []


def _buttons(widget: tk.Misc) -> list[FlatButton]:
    found = [widget] if isinstance(widget, FlatButton) else []
    for child in widget.winfo_children():
        found += _buttons(child)
    return found


def _press(button: tk.Misc) -> None:
    button.event_generate("<ButtonPress-1>", x=5, y=5)
    button.event_generate("<ButtonRelease-1>", x=5, y=5)


def test_the_cross_dismisses_without_the_callback(window: tk.Tk) -> None:
    toast, seen = Toast(window, duration=0), []
    toast.info("hello", on_click=lambda: seen.append(1))
    window.update()
    _press(_buttons(_frames(toast)[0])[0])
    assert toast.visible == [] and seen == []


def test_the_action_runs_once_and_closes_the_toast(window: tk.Tk) -> None:
    toast, seen = Toast(window, duration=0), []
    toast.show("Archived", action=("Undo", lambda: seen.append("undo")), on_click=lambda: seen.append("body"))
    window.update()
    _press(next(button for button in _buttons(_frames(toast)[0]) if button.text == "Undo"))
    window.update()
    assert toast.visible == [] and seen == ["undo"]
    with pytest.raises(ValueError, match="action must be"):
        toast.show("x", action="Undo")


def test_toasts_come_to_rest_at_their_margin(window: tk.Tk) -> None:
    toast = Toast(window, duration=0, position="top_right", margin=20)
    toast.info("one")
    _pump(window, 400)
    item = toast._shown[0]
    assert item.offset == item.target and toast._sliding is None
    assert item.frame.winfo_y() + item.sheet.pad == 20
    assert item.frame.winfo_x() + item.frame.winfo_width() - item.sheet.pad == 600 - 20


def test_the_line_of_the_remaining_time_shrinks_and_waits_with_the_timer(window: tk.Tk) -> None:
    toast = Toast(window, duration=9000, progress=True)
    toast.info("one")
    _rest(window, toast)
    window.update()
    line = toast._shown[0].line
    first = line.winfo_width()
    _pump(window, 500)
    assert line.winfo_width() < first
    _frames(toast)[0].event_generate("<Enter>")
    window.update()
    paused = line.winfo_width()
    _pump(window, 200)
    assert line.winfo_width() == paused


def test_a_change_of_the_appearance_keeps_the_toasts_and_their_time(window: tk.Tk) -> None:
    attached = theme.attach(window, {"mode": "light"})
    toast = Toast(window, duration=20000)
    number = toast.info("one")
    _rest(window, toast)
    toast._shown[0].deadline -= 10  # ten of its twenty seconds have passed; a toast that starts again has all of them
    deadline = toast._shown[0].deadline
    attached.set_mode("dark")
    _pump(window, 150)
    assert toast.visible == [number] and _frames(toast)[0].cget("background") == attached.colour("surface")
    assert toast._shown[0].deadline == pytest.approx(deadline, abs=5) and toast._shown[0].job is not None


def test_the_timers_stop_with_the_window(tk_root: tk.Tk) -> None:
    host = tk.Toplevel(tk_root)
    host.geometry("400x300")
    toast = Toast(host, duration=5000, progress=True)
    toast.info("one")
    _rest(tk_root, toast)
    item = toast._shown[0]
    assert item.job is not None and item.tick is not None
    host.destroy()
    assert item.job is None and item.tick is None and toast._sliding is None and toast.visible == []
