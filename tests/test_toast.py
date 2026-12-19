"""Toasts stack, expire, queue past the limit, follow the theme and can be raised from a worker thread."""

from __future__ import annotations

import threading
import time
import tkinter as tk

import pytest

from tkraft import look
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
    toast = Toast(window, duration=120)
    toast.info("hold on")
    window.update()
    _frames(toast)[0].event_generate("<Enter>")
    _pump(window, 400)
    assert len(toast.visible) == 1, "the timer is paused while the pointer rests on the toast"
    _frames(toast)[0].event_generate("<Leave>")
    _pump(window, 500)
    assert toast.visible == []


def test_each_kind_has_its_own_stripe_and_the_theme_decides_the_rest(window: tk.Tk) -> None:
    toast = Toast(window, duration=0, max_visible=4)
    for kind in ("info", "success", "warning", "error"):
        toast.show(kind, kind)
    window.update()
    stripes = []
    for item in toast._shown:
        inner = item.frame.winfo_children()[0]
        stripes.append(inner.winfo_children()[0].cget("background"))
    assert len(set(stripes)) == 4
    assert stripes[0] == look.colours(window)["accent"] and stripes[3] == look.colours(window)["danger"]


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
