"""Self-attaching scrollbars and the scrollable frame, driven with real Tk events."""

import tkinter as tk

import pytest

from tkraft import scroll as tkrad_scroll
from tkraft.scroll import ScrollFrame, ScrollHost


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("320x240+0+0")
    tk_root.update()
    return tk_root


def settle(root: tk.Misc, rounds: int = 6) -> None:
    for _ in range(rounds):
        root.update_idletasks()
        root.update()


def host_with_listbox(window: tk.Tk, count: int, scrollbars: str = "both", mode: str = "automatic"):
    host = ScrollHost(window, scrollbars, mode)
    listbox = tk.Listbox(host)
    host.attach(listbox)
    for number in range(count):
        listbox.insert("end", f"item {number}")
    host.place(x=0, y=0, width=200, height=120)
    settle(window)
    return host, listbox


def test_bars_stay_hidden_while_the_content_fits_and_appear_when_it_does_not(window: tk.Tk) -> None:
    host, listbox = host_with_listbox(window, 3)
    assert host.bars is not None and host.bars.shown == {"y": False, "x": False}
    assert not host.bars.bars["y"].winfo_ismapped()
    for number in range(100):
        listbox.insert("end", f"another item {number}")
    settle(window)
    assert host.bars.shown["y"] and host.bars.bars["y"].winfo_ismapped()
    listbox.delete(0, "end")
    settle(window)
    assert not host.bars.shown["y"] and not host.bars.bars["y"].winfo_ismapped()


def test_the_horizontal_bar_appears_for_wide_content_only(window: tk.Tk) -> None:
    host, listbox = host_with_listbox(window, 3)
    listbox.insert("end", "w" * 200)
    settle(window)
    assert host.bars.shown == {"y": False, "x": True}


def test_a_choice_of_one_direction_makes_only_that_bar(window: tk.Tk) -> None:
    host, _ = host_with_listbox(window, 100, "vertical")
    assert set(host.bars.bars) == {"y"}
    host_none = ScrollHost(window, "none")
    host_none.attach(tk.Listbox(host_none))
    assert host_none.bars.bars == {}


def test_always_keeps_the_bars_even_when_nothing_needs_them(window: tk.Tk) -> None:
    host, _ = host_with_listbox(window, 2, "both", "always")
    assert host.bars.shown == {"y": True, "x": True}
    assert host.bars.bars["y"].winfo_ismapped() and host.bars.bars["x"].winfo_ismapped()


def test_a_bad_choice_is_refused_with_a_message() -> None:
    with pytest.raises(ValueError, match="scrollbars must be one of none, vertical, horizontal, both"):
        tkrad_scroll.check_options("diagonal", "automatic")
    with pytest.raises(ValueError, match="scrollbar mode must be one of automatic, always"):
        tkrad_scroll.check_options("both", "sometimes")


class Unsteady(tk.Frame):
    """A view that needs a vertical bar only while it is wide: the bar itself makes it narrow."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, width=10, height=10)
        self.commands: dict[str, object] = {}
        self.bind("<Configure>", self._report, add="+")

    def configure(self, cnf=None, **options):  # type: ignore[override]
        for key in ("xscrollcommand", "yscrollcommand"):
            if key in options:
                self.commands[key] = options.pop(key)
        return super().configure(cnf, **options) if (cnf or options) else None

    def yview(self, *_args):
        return (0.0, 1.0)

    xview = yview

    def _report(self, _event: tk.Event) -> None:
        command = self.commands.get("yscrollcommand")
        if command:
            command("0.0", "0.5" if self.winfo_width() > 190 else "1.0")  # type: ignore[operator]


def test_showing_one_bar_that_changes_the_need_settles_without_flicker(window: tk.Tk) -> None:
    host = ScrollHost(window, "both", "automatic")
    view = Unsteady(host)
    host.attach(view)
    host.place(x=0, y=0, width=200, height=100)
    settle(window, 60)
    flips = host.bars.changes
    settle(window, 60)
    assert host.bars.changes == flips, "the bars kept changing after the layout settled"
    assert flips <= 8
    assert host.bars.shown["y"]  # it chose to keep the bar rather than flicker


def test_a_bar_that_is_not_needed_is_removed_from_the_layout_not_just_hidden(window: tk.Tk) -> None:
    host, _ = host_with_listbox(window, 2)
    assert host.bars.bars["y"].grid_info() == {}


def frame_with_buttons(window: tk.Tk, count: int, **options):
    frame = ScrollFrame(window, **options)
    frame.place(x=0, y=0, width=200, height=150)
    buttons = []
    for number in range(count):
        button = tk.Button(frame.body, text=f"Button {number}")
        button.place(x=10, y=10 + number * 40, width=120, height=30)
        buttons.append(button)
    frame.refresh()
    settle(window)
    return frame, buttons


def test_children_below_the_visible_area_make_the_frame_scrollable(window: tk.Tk) -> None:
    frame, buttons = frame_with_buttons(window, 10)
    assert frame.canvas.cget("scrollregion").split()[3] == str(10 + 9 * 40 + 30)
    assert frame.canvas.yview()[1] < 1.0
    assert frame.bars.shown["y"] and frame.bars.bars["y"].winfo_ismapped()
    assert not frame.bars.shown.get("x", False)


def test_a_frame_whose_content_fits_has_no_bar(window: tk.Tk) -> None:
    frame, _ = frame_with_buttons(window, 2)
    assert frame.canvas.yview() == (0.0, 1.0) and not frame.bars.shown["y"]


def wheel(widget: tk.Widget, number: int) -> None:
    widget.event_generate(f"<Button-{number}>", x=5, y=5)
    settle(widget)


def test_the_wheel_scrolls_over_any_child_on_linux_buttons_4_and_5(window: tk.Tk) -> None:
    frame, buttons = frame_with_buttons(window, 10)
    wheel(buttons[0], 5)
    assert frame.canvas.canvasy(0) == tkrad_scroll.WHEEL_STEP
    wheel(buttons[1], 5)
    wheel(frame.body, 5)
    assert frame.canvas.canvasy(0) == 3 * tkrad_scroll.WHEEL_STEP
    wheel(buttons[0], 4)
    assert frame.canvas.canvasy(0) == 2 * tkrad_scroll.WHEEL_STEP


def test_the_mouse_wheel_event_of_windows_and_macos_also_scrolls(window: tk.Tk) -> None:
    frame, buttons = frame_with_buttons(window, 10)
    buttons[0].event_generate("<MouseWheel>", delta=-120, x=5, y=5)
    settle(window)
    assert frame.canvas.canvasy(0) >= tkrad_scroll.WHEEL_STEP


def test_the_wheel_does_not_scroll_the_frame_over_a_text_that_can_scroll_itself(window: tk.Tk) -> None:
    frame = ScrollFrame(window)
    frame.place(x=0, y=0, width=200, height=150)
    text = tk.Text(frame.body, wrap="none")
    text.place(x=0, y=0, width=150, height=100)
    text.insert("1.0", "\n".join(f"line {n}" for n in range(200)))
    pad = tk.Frame(frame.body)
    pad.place(x=0, y=300, width=10, height=10)
    frame.refresh()
    settle(window)
    wheel(text, 5)
    assert text.yview()[0] > 0.0 and frame.canvas.canvasy(0) == 0


def test_the_wheel_over_a_text_that_fits_scrolls_the_frame(window: tk.Tk) -> None:
    frame = ScrollFrame(window)
    frame.place(x=0, y=0, width=200, height=150)
    text = tk.Text(frame.body)
    text.insert("1.0", "short")
    text.place(x=0, y=0, width=150, height=100)
    tk.Frame(frame.body).place(x=0, y=400, width=10, height=10)
    frame.refresh()
    settle(window)
    wheel(text, 5)
    assert frame.canvas.canvasy(0) > 0


def test_focusing_a_child_scrolls_it_into_view(window: tk.Tk) -> None:
    frame, buttons = frame_with_buttons(window, 10)
    assert not 0 <= buttons[9].winfo_rooty() - frame.winfo_rooty() < 150
    buttons[9].focus_force()
    settle(window)
    top = buttons[9].winfo_rooty() - frame.winfo_rooty()
    assert 0 <= top and top + buttons[9].winfo_height() <= frame.canvas.winfo_height()
    buttons[0].focus_force()
    settle(window)
    assert frame.canvas.canvasy(0) <= buttons[0].winfo_y()


def test_fit_width_stretches_the_body_to_the_visible_width(window: tk.Tk) -> None:
    frame, _ = frame_with_buttons(window, 10, fit_width=True)
    assert frame.body.winfo_width() == frame.canvas.winfo_width()
    plain, _ = frame_with_buttons(window, 10)
    assert plain.canvas.cget("scrollregion").split()[2] == "130"


def test_pack_row_and_grid_children_size_the_scrollable_area_by_themselves(window: tk.Tk) -> None:
    packed = ScrollFrame(window)
    packed.place(x=0, y=0, width=200, height=100)
    for number in range(20):
        tk.Label(packed.body, text=f"row {number}").pack(anchor="w")
    packed.refresh()
    settle(window)
    assert packed.canvas.yview()[1] < 1.0
    packed.place_forget()
    gridded = ScrollFrame(window, fit_width=True)
    gridded.place(x=0, y=0, width=200, height=100)
    gridded.body.grid_columnconfigure(0, weight=1)
    for number in range(20):
        tk.Entry(gridded.body).grid(row=number, column=0, sticky="ew")
    gridded.refresh()
    settle(window)
    assert gridded.canvas.yview()[1] < 1.0
    assert gridded.body.winfo_width() == gridded.canvas.winfo_width()


def test_nested_frames_scroll_the_inner_one_first_and_the_outer_when_it_has_nothing_left(window: tk.Tk) -> None:
    outer = ScrollFrame(window)
    outer.place(x=0, y=0, width=300, height=200)
    inner = ScrollFrame(outer.body)
    inner.place(x=0, y=0, width=200, height=100)
    tk.Frame(inner.body, height=1).place(x=0, y=400, width=10, height=10)
    tk.Frame(outer.body).place(x=0, y=600, width=10, height=10)
    inner.refresh()
    outer.refresh()
    settle(window)
    child = inner.body.winfo_children()[0]
    wheel(child, 5)
    assert inner.canvas.canvasy(0) > 0 and outer.canvas.canvasy(0) == 0
    for _ in range(40):
        wheel(child, 5)
    assert inner.canvas.yview()[1] == 1.0 and outer.canvas.canvasy(0) > 0


def test_a_background_set_later_reaches_the_canvas_and_the_body(window: tk.Tk) -> None:
    frame = ScrollFrame(window)
    frame.configure(background="#123456")
    assert frame.canvas.cget("background") == frame.body.cget("background") == "#123456"
