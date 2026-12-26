"""BusyOverlay covering real widgets: real pointer clicks, real Tab traversal, real geometry."""

import shutil
import subprocess
import time
import tkinter as tk

import pytest

from tkraft import look, theme
from tkraft.busyoverlay import BusyOverlay


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("600x400+0+0")
    tk_root.update()
    return tk_root


def settle(root: tk.Misc, seconds: float = 0.05) -> None:
    deadline = time.monotonic() + seconds
    while True:
        root.update()
        if time.monotonic() >= deadline:
            return
        time.sleep(0.005)


def form(window: tk.Tk):
    """An entry before the covered panel, two widgets in it, an entry after it."""
    before = tk.Entry(window)
    before.place(x=10, y=10, width=200)
    panel = tk.Frame(window)
    panel.place(x=10, y=60, width=300, height=260)
    clicks: list[int] = []
    button = tk.Button(panel, text="Inside", command=lambda: clicks.append(1))
    button.place(x=10, y=10, width=100, height=30)
    entry = tk.Entry(panel)
    entry.place(x=10, y=60, width=100)
    after = tk.Entry(window)
    after.place(x=10, y=340, width=200)
    settle(window)
    before.focus_force()
    settle(window)
    return before, panel, button, entry, after, clicks


def click(widget: tk.Misc, x: int = 0, y: int = 0) -> None:
    """A real click of the X pointer on the middle of ``widget``: it goes to whatever window is on top there."""
    if shutil.which("xdotool") is None:
        pytest.skip("needs xdotool for real pointer events")
    widget.update()
    x, y = x or widget.winfo_rootx() + widget.winfo_width() // 2, y or widget.winfo_rooty() + widget.winfo_height() // 2
    subprocess.run(["xdotool", "mousemove", str(x), str(y), "click", "1"], check=True)
    settle(widget, 0.15)


def tab(window: tk.Tk, sequence: str = "<Tab>") -> str:
    window.focus_get().event_generate(sequence)
    settle(window, 0.02)
    return str(window.focus_get())


def test_a_real_click_cannot_reach_the_covered_widget_before_or_after_the_cover_appears(window: tk.Tk) -> None:
    _, panel, button, _, _, clicks = form(window)
    click(button)
    assert clicks == [1]
    overlay = BusyOverlay(panel, delay=2000)
    overlay.show()
    settle(window)
    click(button)
    assert clicks == [1] and overlay.shown and not overlay.winfo_ismapped()
    overlay.hide()
    click(button)
    assert clicks == [1, 1]
    overlay = BusyOverlay(panel, delay=0)
    overlay.show()
    click(button)
    assert clicks == [1, 1] and overlay.winfo_ismapped()
    overlay.hide()
    click(button)
    assert clicks == [1, 1, 1]


def test_the_rest_of_the_window_keeps_working(window: tk.Tk) -> None:
    _, panel, _, _, _, _ = form(window)
    seen: list[int] = []
    outside = tk.Button(window, text="Outside", command=lambda: seen.append(1))
    outside.place(x=420, y=20, width=100, height=30)
    BusyOverlay(panel, delay=0).show()
    click(outside)
    assert seen == [1]


def test_tab_and_shift_tab_pass_over_the_covered_widgets(window: tk.Tk) -> None:
    before, panel, button, entry, after, _ = form(window)
    assert tab(window) == str(button)
    before.focus_set()
    overlay = BusyOverlay(panel, delay=0)
    overlay.show()
    settle(window)
    reached: list[tk.Misc] = []  # Tab does not even pass through: a covered field would react to that
    for covered in (button, entry):
        covered.bind("<FocusIn>", lambda event: reached.append(event.widget))
    assert tab(window) == str(after) and reached == []
    assert tab(window, "<<PrevWindow>>") == str(before)
    late = tk.Entry(panel)  # the program fills the panel while it works
    late.place(x=10, y=100)
    settle(window)
    assert tab(window) == str(after)
    overlay.hide()
    before.focus_set()
    assert tab(window) == str(button)


def test_focus_given_to_a_covered_widget_by_code_is_taken_away_and_keys_do_not_reach_it(window: tk.Tk) -> None:
    before, panel, _, entry, _, _ = form(window)
    BusyOverlay(panel, delay=0).show()
    entry.focus_set()
    settle(window)
    assert window.focus_get() is not entry
    window.focus_get().event_generate("<KeyPress-a>")
    settle(window)
    assert entry.get() == ""


def test_focus_leaves_the_covered_widget_at_once_and_comes_back(window: tk.Tk) -> None:
    _, panel, _, entry, _, _ = form(window)
    entry.focus_set()
    settle(window)
    overlay = BusyOverlay(panel, delay=2000)
    overlay.show()
    assert window.focus_get() is not entry  # before any event is handled
    overlay.hide()
    settle(window)
    assert window.focus_get() is entry
    overlay = BusyOverlay(panel, delay=0)
    overlay.show()
    settle(window)
    assert window.focus_get() is overlay
    overlay.hide()
    settle(window)
    assert window.focus_get() is entry


def test_focus_is_not_stolen_from_where_the_user_went_and_a_destroyed_widget_is_skipped(window: tk.Tk) -> None:
    _, panel, _, entry, after, _ = form(window)
    entry.focus_set()
    overlay = BusyOverlay(panel, delay=0)
    overlay.show()
    settle(window)
    after.focus_set()
    overlay.hide()
    settle(window)
    assert window.focus_get() is after
    entry.focus_set()
    overlay.show()
    entry.destroy()
    overlay.hide()
    settle(window)
    assert window.focus_get() is not None


def test_nested_use_keeps_the_cover_until_the_last_user_ends(window: tk.Tk) -> None:
    _, panel, _, _, _, _ = form(window)
    overlay = BusyOverlay(panel, message="Working", delay=0)
    overlay.show()
    overlay.show("Still working")
    overlay.hide()
    settle(window)
    assert overlay.shown and overlay.winfo_ismapped() and overlay.message == "Still working"
    overlay.hide()
    settle(window)
    assert not overlay.shown and not overlay.winfo_ismapped() and overlay.message == "Working"
    overlay.hide()  # one too many does nothing
    overlay.show()
    assert overlay.shown


def test_the_context_manager_ends_the_cover_also_when_the_work_fails(window: tk.Tk) -> None:
    _, panel, _, _, _, _ = form(window)
    overlay = BusyOverlay(panel, delay=0)
    with pytest.raises(RuntimeError), overlay:
        with overlay:
            assert overlay.shown
        assert overlay.shown
        raise RuntimeError("the work failed")
    assert not overlay.shown


def test_the_cover_appears_after_the_delay_and_never_for_quick_work(window: tk.Tk) -> None:
    _, panel, _, _, _, _ = form(window)
    overlay = BusyOverlay(panel, delay=150)
    overlay.show()
    settle(window, 0.03)
    assert not overlay.winfo_ismapped()
    settle(window, 0.3)
    assert overlay.winfo_ismapped()
    overlay.hide()
    overlay.show()
    overlay.hide()
    settle(window, 0.3)
    assert not overlay.winfo_ismapped()
    assert window.tk.call("tk", "busy", "status", str(panel)) == 0


def test_the_cover_follows_the_size_of_the_widget_and_can_cover_the_whole_window(window: tk.Tk) -> None:
    _, panel, _, _, _, _ = form(window)
    overlay = BusyOverlay(panel, delay=0)
    overlay.show()
    settle(window)
    assert (overlay.winfo_x(), overlay.winfo_y(), overlay.winfo_width(), overlay.winfo_height()) == (10, 60, 300, 260)
    panel.place_configure(x=200, width=350, height=200)
    settle(window)
    assert (overlay.winfo_x(), overlay.winfo_width(), overlay.winfo_height()) == (200, 350, 200)
    overlay.hide()
    whole = BusyOverlay(window, delay=0)
    whole.show()
    settle(window)
    assert (whole.winfo_width(), whole.winfo_height()) == (600, 400)
    whole.hide()


def test_a_covered_window_takes_no_focus_but_its_cancel_button_does(window: tk.Tk) -> None:
    before, _, _, _, _, _ = form(window)
    overlay = BusyOverlay(window, delay=0, on_cancel=lambda _overlay: None)
    overlay.show()
    settle(window)
    assert window.focus_get() is overlay
    assert tab(window) == str(overlay.button)
    assert tab(window) == str(overlay.button)
    before.focus_set()
    settle(window)
    assert window.focus_get() is not before


def test_cancel_by_click_and_by_escape_calls_once_and_leaves_the_cover(window: tk.Tk) -> None:
    _, panel, _, entry, _, _ = form(window)
    seen: list[BusyOverlay] = []
    overlay = BusyOverlay(panel, delay=0, on_cancel=seen.append)
    overlay.show()
    settle(window)
    assert overlay.button.winfo_ismapped() and not overlay.cancelled
    click(overlay.button)
    assert seen == [overlay] and overlay.cancelled and overlay.shown and overlay.button.state == "disabled"
    click(overlay.button)
    assert seen == [overlay]
    overlay.hide()
    overlay.show()
    settle(window)
    assert not overlay.cancelled and overlay.button.state == "normal"
    overlay.focus_set()
    overlay.event_generate("<Escape>")
    assert seen == [overlay, overlay]


def test_without_a_handler_there_is_no_cancel_button_and_the_message_and_progress_show(window: tk.Tk) -> None:
    _, panel, _, _, _, _ = form(window)
    overlay = BusyOverlay(panel, message="Reading rows", delay=0)
    overlay.show()
    settle(window)
    assert not overlay.button.winfo_ismapped() and overlay.label.winfo_ismapped() and overlay.spinner.winfo_ismapped()
    assert overlay.spinner.active and not overlay.bar.winfo_ismapped()
    overlay.progress = 40
    settle(window)
    assert overlay.bar.winfo_ismapped() and overlay.bar.value == 40
    overlay.progress = None
    overlay.on_cancel = lambda _overlay: None
    settle(window)
    assert not overlay.bar.winfo_ismapped() and overlay.button.winfo_ismapped()
    overlay.hide()
    assert not overlay.spinner.active


def test_a_small_widget_keeps_the_cancel_button_and_drops_the_spinner(window: tk.Tk) -> None:
    panel = tk.Frame(window)
    panel.place(x=0, y=0, width=200, height=70)
    overlay = BusyOverlay(panel, message="Working", delay=0, on_cancel=lambda _overlay: None)
    overlay.show()
    settle(window)
    button = overlay.button
    assert button.winfo_ismapped() and not overlay.spinner.winfo_ismapped()
    assert button.winfo_rooty() + button.winfo_height() <= overlay.winfo_rooty() + overlay.winfo_height()


@pytest.mark.parametrize("delay", [0, 100])
def test_the_covered_widget_can_be_destroyed_while_work_is_pending(window: tk.Tk, delay: int, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[object] = []
    monkeypatch.setattr(window, "report_callback_exception", lambda *args: errors.append(args))
    _, panel, _, entry, after, _ = form(window)
    entry.focus_set()
    overlay = BusyOverlay(panel, delay=delay)
    with overlay:
        settle(window)
        panel.destroy()
        settle(window, 0.2)
        overlay.message = "late"
        overlay.progress = 10
    overlay.show()
    overlay.hide()
    settle(window)
    assert errors == [] and not overlay.shown and not overlay.winfo_exists()
    assert not window.bind("<<NextWindow>>").strip() and not window.bind("<FocusIn>").strip()


def test_closing_the_application_while_shown_raises_nothing(window: tk.Tk) -> None:
    _, panel, _, _, _, _ = form(window)
    overlay = BusyOverlay(panel, delay=500)
    overlay.show()
    window.destroy()
    overlay.hide()


def test_the_cover_follows_the_theme_and_every_style(window: tk.Tk) -> None:
    _, panel, _, _, _, _ = form(window)
    look_after = theme.attach(window, {"mode": "light"})
    overlay = BusyOverlay(panel, message="Working", delay=0)
    overlay.show()
    settle(window)
    for change in (lambda: look_after.set_mode("dark"), lambda: look_after.set_style("win95"), lambda: look_after.set_style("beos")):
        change()
        settle(window)
        expected = look.ground(overlay, look.colours(overlay))
        assert overlay.cget("background") == expected == overlay.label.cget("background")


def test_bad_arguments_name_themselves(window: tk.Tk) -> None:
    panel = tk.Frame(window)
    with pytest.raises(ValueError, match="delay must be at least 0, not -1"):
        BusyOverlay(panel, delay=-1)
    with pytest.raises(ValueError, match="progress must be a finite number, not 'half'"):
        BusyOverlay(panel, progress="half")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="on_cancel must be"):
        BusyOverlay(panel, on_cancel=3)  # type: ignore[arg-type]


def real_focus(window: tk.Tk) -> str:
    """The widget that has the keyboard of the whole application now."""
    return str(window.tk.call("focus"))


def dialog_of(window: tk.Tk) -> tuple[tk.Toplevel, tk.Entry]:
    dialog = tk.Toplevel(window)
    dialog.geometry("200x80+650+0")
    entry = tk.Entry(dialog)
    entry.pack()
    settle(window)
    return dialog, entry


def come_back(window: tk.Tk) -> None:
    """Give the window the keyboard as a window manager does, to the frame around it: Tk then puts it where it
    remembers it for that window."""
    if shutil.which("xdotool") is None or shutil.which("xwininfo") is None:
        pytest.skip("needs xdotool and xwininfo to give a window the keyboard")
    tree = subprocess.run(["xwininfo", "-children", "-id", str(window.winfo_id())], check=True, capture_output=True, text=True).stdout
    frame = next(line for line in tree.splitlines() if "Parent window id" in line).split()[3]
    subprocess.run(["xdotool", "windowfocus", str(int(frame, 16))], check=True)
    settle(window, 0.2)


@pytest.mark.parametrize("delay", [0, 4000])
def test_showing_and_hiding_leave_the_keyboard_in_another_window(window: tk.Tk, delay: int) -> None:
    _, panel, _, entry, _, _ = form(window)
    _dialog, typed = dialog_of(window)
    entry.focus_force()
    settle(window)
    typed.focus_force()
    settle(window)
    overlay = BusyOverlay(panel, delay=delay)
    overlay.show()
    settle(window)
    assert real_focus(window) == str(typed)
    overlay.hide()
    settle(window)
    assert real_focus(window) == str(typed)
    come_back(window)
    assert real_focus(window) == str(entry)


@pytest.mark.parametrize("delay", [0, 4000])
def test_a_window_that_comes_back_while_covered_keeps_the_keys_from_the_covered_widget(window: tk.Tk, delay: int) -> None:
    _, panel, _, entry, after, _ = form(window)
    _dialog, typed = dialog_of(window)
    entry.focus_force()
    settle(window)
    typed.focus_force()
    settle(window)
    overlay = BusyOverlay(panel, delay=delay)
    overlay.show()
    settle(window)
    come_back(window)
    assert real_focus(window) in (str(window), str(overlay)) and str(after) != real_focus(window)
    overlay.hide()
    settle(window)
    assert real_focus(window) == str(entry)


@pytest.mark.parametrize("delay", [0, 4000])
def test_hiding_while_another_window_has_the_keyboard_gives_it_back_later(window: tk.Tk, delay: int) -> None:
    _, panel, _, entry, _, _ = form(window)
    _dialog, typed = dialog_of(window)
    entry.focus_force()
    settle(window)
    overlay = BusyOverlay(panel, delay=delay)
    overlay.show()
    settle(window)
    typed.focus_force()
    settle(window)
    overlay.hide()
    settle(window)
    assert real_focus(window) == str(typed)
    come_back(window)
    assert real_focus(window) == str(entry)


@pytest.mark.parametrize("delay", [0, 50])
@pytest.mark.parametrize("second", ["child", "same", "parent"])
def test_two_covers_hidden_in_the_order_they_were_shown_give_the_keyboard_back(window: tk.Tk, second: str, delay: int) -> None:
    _, panel, _, _, _, _ = form(window)
    inner = tk.Frame(panel)
    inner.place(x=0, y=100, width=280, height=100)
    entry = tk.Entry(inner)
    entry.place(x=5, y=5)
    settle(window)
    entry.focus_force()
    settle(window)
    outer = BusyOverlay(inner if second == "parent" else panel, delay=delay)
    other = BusyOverlay(inner if second == "child" else panel, delay=delay)
    outer.show()
    settle(window, 0.15)
    other.show()
    settle(window, 0.15)
    outer.hide()
    settle(window)
    assert real_focus(window) != str(outer), "the focus stayed on a hidden cover"
    other.hide()
    settle(window)
    assert real_focus(window) == str(entry)


def test_raising_the_covered_widget_leaves_the_cover_on_top(window: tk.Tk) -> None:
    _, panel, button, _, _, clicks = form(window)
    above = tk.Frame(window, background="red")
    above.place(x=280, y=60, width=40, height=40)
    overlay = BusyOverlay(panel, delay=0)
    overlay.show()
    settle(window)
    panel.lift()
    settle(window, 0.3)
    click(button)
    order = window.tk.splitlist(window.tk.call("winfo", "children", str(window)))
    assert clicks == [] and order.index(str(overlay)) > order.index(str(panel))
    overlay.hide()
