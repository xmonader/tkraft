"""DomainSpinner and ScrollBar, driven with real events, and their drawing in the three styles."""

import time
import tkinter as tk
from typing import Any

import pytest

from tkraft import look, spin, theme

STYLES = ("win95", "beos")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def attach(root: tk.Tk, style: str) -> dict[str, str]:
    theme.attach(root, {"style": style})
    root.deiconify()
    return look.colours(root)


def show(control: Any, **pack: Any) -> Any:
    control.pack(padx=20, pady=10, **pack)
    control.update()
    return control


def focus(control: Any) -> Any:
    control.focus_force()
    control.update()
    return control


def key(control: Any, *names: str) -> None:
    for name in names:
        control.event_generate(f"<KeyPress-{name}>", when="now")
    control.update()


def press(control: Any, x: int, y: int) -> None:
    control.event_generate("<ButtonPress-1>", x=x, y=y)


def release(control: Any, x: int, y: int) -> None:
    control.event_generate("<ButtonRelease-1>", x=x, y=y)


def click(control: Any, x: int, y: int) -> None:
    press(control, x, y)
    release(control, x, y)
    control.update()


def wait(root: tk.Tk, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        time.sleep(0.005)


def pictures(root: tk.Tk, control: Any) -> list[tuple[Any, ...]]:
    root.update()
    root.__dict__.setdefault("_tkrad_paint", {}).clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    control.redraw()
    root.update()
    return list(root.__dict__["_tkrad_paint"])


def boxes(root: tk.Tk, control: Any) -> set[tuple[str, str, str]]:
    return {(k[4], k[5], k[-3]) for k in pictures(root, control) if k[0] == "box"}


def texts(control: Any) -> list[str]:
    control.redraw()
    return [control.itemcget(i, "text") for i in control.find_all() if control.type(i) == "text"]


def up(s: Any) -> tuple[int, int]:
    return s.winfo_width() - 5, s.winfo_height() // 4


def down(s: Any) -> tuple[int, int]:
    return s.winfo_width() - 5, s.winfo_height() * 3 // 4


# -- DomainSpinner -----------------------------------------------------------------------------------


def test_spinner_defaults_to_the_first_value_and_draws_its_text(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    s = show(spin.DomainSpinner(tk_root, DAYS))
    assert s.value == "Monday" and s.values == DAYS and s.wrap is False and texts(s) == ["Monday"]


def test_spinner_shows_values_through_show(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    s = show(spin.DomainSpinner(tk_root, [(1, "one"), (2, "two")], value=(2, "two"), show=lambda v: v[1].upper()))
    assert s.value == (2, "two") and texts(s) == ["TWO"]


def test_spinner_buttons_step_and_stop_at_the_ends(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    seen: list[Any] = []
    s = show(spin.DomainSpinner(tk_root, DAYS))
    s.on_change = seen.append
    assert s.part_at(*down(s)) == "" and s.part_at(*up(s)) == "up", "a button at its end is dead"
    click(s, *down(s))
    assert s.value == "Monday" and seen == []
    click(s, *up(s))
    click(s, *up(s))
    click(s, *down(s))
    assert s.value == "Tuesday" and seen == ["Tuesday", "Wednesday", "Tuesday"]
    s.value = "Sunday"
    click(s, *up(s))
    assert s.value == "Sunday"


def test_spinner_wraps_when_asked(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    s = show(spin.DomainSpinner(tk_root, DAYS, wrap=True))
    click(s, *down(s))
    assert s.value == "Sunday"
    click(s, *up(s))
    assert s.value == "Monday"
    s.configure(wrap=False)
    click(s, *down(s))
    assert s.value == "Monday" and s.cget("wrap") is False


def test_spinner_keys_and_wheel(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    s = focus(show(spin.DomainSpinner(tk_root, list(range(30)))))
    key(s, "Up", "Up", "Up", "Down")
    assert s.value == 2
    key(s, "Prior")
    assert s.value == 12
    key(s, "Next")
    assert s.value == 2
    key(s, "End")
    assert s.value == 29
    key(s, "Home")
    assert s.value == 0
    s.event_generate("<Button-4>")
    s.event_generate("<Button-4>")
    s.event_generate("<Button-5>")
    assert s.value == 1
    s.event_generate("<MouseWheel>", delta=120)
    assert s.value == 2


def test_spinner_typing_jumps_to_the_first_match(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    s = focus(show(spin.DomainSpinner(tk_root, DAYS)))
    key(s, "t")
    assert s.value == "Tuesday"
    key(s, "h")
    assert s.value == "Thursday"
    key(s, "BackSpace")
    assert s.value == "Tuesday"
    key(s, "Escape", "S", "u")
    assert s.value == "Sunday"
    key(s, "Home", "f")
    assert s.value == "Friday", "a navigation key forgets what was typed"
    key(s, "z")
    assert s.value == "Friday"


def test_spinner_typed_text_is_forgotten_after_a_pause(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    tk_root.deiconify()
    s = focus(show(spin.DomainSpinner(tk_root, DAYS)))
    key(s, "t")
    monkeypatch.setattr(spin, "TYPE_PAUSE", 0.0)
    time.sleep(0.01)
    key(s, "w")
    assert s.value == "Wednesday"


def test_spinner_holding_a_button_repeats(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spin, "REPEAT_AFTER_MS", 20)
    monkeypatch.setattr(spin, "REPEAT_MS", 10)
    tk_root.deiconify()
    s = show(spin.DomainSpinner(tk_root, list(range(1000))))
    press(s, *up(s))
    wait(tk_root, 0.25)
    release(s, *up(s))
    reached = s.value
    assert reached > 3
    wait(tk_root, 0.1)
    assert s.value == reached


def modal(root: tk.Tk, seconds: float, inside: list[int]) -> None:
    """A dialog with a grab, closed by itself. It takes the button release, as a real one does."""
    box = tk.Toplevel(root)
    box.wait_visibility()
    box.grab_set()
    inside.append(1)
    box.after(int(seconds * 1000), box.destroy)
    root.wait_window(box)


@pytest.mark.parametrize("opens_at", (1, 4))
def test_spinner_stops_repeating_when_a_dialog_takes_the_grab(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch, opens_at: int) -> None:
    monkeypatch.setattr(spin, "REPEAT_AFTER_MS", 100)
    monkeypatch.setattr(spin, "REPEAT_MS", 20)
    tk_root.deiconify()
    s = show(spin.DomainSpinner(tk_root, list(range(1000))))
    opened: list[int] = []
    s.on_change = lambda value: modal(tk_root, 0.4, opened) if value == opens_at else None
    press(s, *up(s))
    wait(tk_root, 0.8)
    assert opened and s.value == opens_at, "nothing repeats during the dialog or after it"


def test_spinner_repeats_inside_a_dialog_that_has_the_grab(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spin, "REPEAT_AFTER_MS", 20)
    monkeypatch.setattr(spin, "REPEAT_MS", 10)
    tk_root.deiconify()
    box = tk.Toplevel(tk_root)
    s = show(spin.DomainSpinner(box, list(range(1000))))
    box.grab_set()  # ``show`` has mapped it
    press(s, *up(s))
    wait(tk_root, 0.25)
    release(s, *up(s))
    assert s.value > 3
    box.destroy()


def test_spinner_stops_repeating_when_the_pointer_moves_with_the_button_up(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spin, "REPEAT_AFTER_MS", 20)
    monkeypatch.setattr(spin, "REPEAT_MS", 10)
    tk_root.deiconify()
    s = show(spin.DomainSpinner(tk_root, list(range(1000))))
    press(s, *up(s))
    s.event_generate("<Motion>", x=up(s)[0], y=up(s)[1])  # no button in the state: its release was lost
    wait(tk_root, 0.2)
    assert s.value == 1


def test_spinner_repeats_only_while_the_pointer_is_on_the_button(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spin, "REPEAT_AFTER_MS", 20)
    monkeypatch.setattr(spin, "REPEAT_MS", 10)
    tk_root.deiconify()
    s = show(spin.DomainSpinner(tk_root, list(range(1000))))
    press(s, *up(s))
    s.event_generate("<Motion>", x=5, y=5, state=0x100)
    wait(tk_root, 0.2)
    assert s.value == 1
    s.event_generate("<Motion>", x=up(s)[0], y=up(s)[1], state=0x100)
    wait(tk_root, 0.2)
    release(s, *up(s))
    assert s.value > 3, "back on the button it goes on"


def test_spinner_disabled_leaves_the_wheel_to_the_parent(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    heard: list[int] = []
    for sequence in ("<Button-4>", "<Button-5>", "<MouseWheel>"):
        tk_root.bind(sequence, lambda _event: heard.append(1), add="+")
    s = show(spin.DomainSpinner(tk_root, DAYS, value="Friday"))
    s.event_generate("<Button-4>")
    assert heard == [], "an enabled spinner keeps the wheel"
    s.configure(state="disabled")
    s.event_generate("<Button-4>")
    s.event_generate("<Button-5>")
    s.event_generate("<MouseWheel>", delta=120)
    assert len(heard) == 3


@pytest.mark.parametrize("kind", ("spinner", "bar"))
def test_destroy_removes_the_variable_trace(tk_root: tk.Tk, kind: str) -> None:
    var = tk.StringVar(tk_root)
    control = spin.DomainSpinner(tk_root, DAYS, variable=var) if kind == "spinner" else spin.ScrollBar(tk_root, variable=var)
    assert len(var.trace_info()) == 1
    control.destroy()
    assert var.trace_info() == []


def test_spinner_forgets_typed_text_when_the_focus_leaves(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    entry = show(tk.Entry(tk_root))
    s = focus(show(spin.DomainSpinner(tk_root, DAYS)))
    key(s, "t")
    focus(entry)
    focus(s)
    key(s, "h")
    assert s.value == "Tuesday", "h starts over, and no day begins with it"


def test_spinner_reports_a_value_corrected_by_another_trace_once(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    var = tk.StringVar(tk_root)
    s = show(spin.DomainSpinner(tk_root, ["a", "b", "c"], variable=var))
    var.trace_add("write", lambda *_args: var.set("c") if var.get() == "b" else None)
    seen: list[Any] = []
    s.on_change = seen.append
    click(s, *up(s))
    assert s.value == "c" and var.get() == "c" and seen == ["c"]


def test_spinner_variable_goes_both_ways(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    var = tk.StringVar(tk_root, "Friday")
    s = show(spin.DomainSpinner(tk_root, DAYS, variable=var))
    seen: list[Any] = []
    s.on_change = seen.append
    assert s.value == "Friday" and s.variable is var
    click(s, *up(s))
    assert var.get() == "Saturday"
    var.set("Tuesday")
    assert s.value == "Tuesday" and seen == ["Saturday", "Tuesday"]
    var.set("Tues")
    assert s.value == "Tuesday"
    empty = tk.StringVar(tk_root)
    spin.DomainSpinner(tk_root, DAYS, value="Sunday", variable=empty)
    assert empty.get() == "Sunday"


def test_spinner_replacing_values_keeps_the_current_one(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    var = tk.StringVar(tk_root)
    s = show(spin.DomainSpinner(tk_root, DAYS, value="Friday", variable=var))
    seen: list[Any] = []
    s.on_change = seen.append
    s.values = ["Saturday", "Friday"]
    assert s.value == "Friday" and seen == []
    s.values = ["Friday", "Saturday"]
    click(s, *up(s))
    assert s.value == "Saturday"
    s.configure(values=["May", "June"])
    assert s.value == "May" and var.get() == "May" and seen == ["Saturday", "May"]
    s.values = []
    assert s.value is None and var.get() == "" and texts(s) == [""]
    click(s, *up(s))
    key(focus(s), "Up", "End", "a")
    assert s.value is None
    s.values = ["June"]
    assert s.value == "June"


def test_spinner_disabled_ignores_the_user(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    s = focus(show(spin.DomainSpinner(tk_root, DAYS, value="Friday", state="disabled")))
    click(s, *up(s))
    key(s, "Up", "End", "m")
    s.event_generate("<Button-4>")
    assert s.value == "Friday" and int(s.cget("takefocus")) == 0
    s.configure(state="normal")
    click(s, *up(s))
    assert s.value == "Saturday"


def test_spinner_refuses_bad_input(tk_root: tk.Tk) -> None:
    with pytest.raises(TypeError, match="values"):
        spin.DomainSpinner(tk_root, "abc")
    with pytest.raises(TypeError, match="values"):
        spin.DomainSpinner(tk_root, 3)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="value"):
        spin.DomainSpinner(tk_root, DAYS, value="Someday")
    with pytest.raises(TypeError, match="show"):
        spin.DomainSpinner(tk_root, DAYS, show=3)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="show"):
        spin.DomainSpinner(tk_root, DAYS, show=len)
    with pytest.raises(TypeError, match="variable"):
        spin.DomainSpinner(tk_root, DAYS, variable=tk.IntVar(tk_root))
    with pytest.raises(ValueError, match="state"):
        spin.DomainSpinner(tk_root, DAYS, state="off")
    s = spin.DomainSpinner(tk_root, DAYS)
    with pytest.raises(ValueError, match="value"):
        s.value = "Someday"
    with pytest.raises(TypeError, match="values"):
        s.values = "abc"
    assert s.values == DAYS and s.value == "Monday"


@pytest.mark.parametrize("style", STYLES)
def test_spinner_in_a_classic_style(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    s = show(spin.DomainSpinner(tk_root, DAYS, value="Friday"))
    field, raised = (p["surface"], "", "sunken"), (p["window"], "", "raised")
    assert boxes(tk_root, s) == {field, raised}
    s.event_generate("<Motion>", x=up(s)[0], y=up(s)[1])
    assert boxes(tk_root, s) == {field, raised}, "nothing lights up under the pointer"
    press(s, *up(s))
    held = boxes(tk_root, s)  # the click also brought the focus, so the field now has its line
    assert {raised, (p["window"], "", "pressed")} <= held
    release(s, *up(s))
    focus(s)
    line = look.style_colour(tk_root, "focus", p["accent"])
    assert (p["surface"], line, "sunken") in boxes(tk_root, s)


def test_spinner_in_the_modern_style_lights_the_button(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "modern"})
    tk_root.deiconify()
    p = look.colours(tk_root)
    s = show(spin.DomainSpinner(tk_root, DAYS, value="Friday"))
    rest = boxes(tk_root, s)
    s.event_generate("<Motion>", x=up(s)[0], y=up(s)[1])
    assert boxes(tk_root, s) - rest == {(p["surface_alt"], "", "")}


# -- ScrollBar ---------------------------------------------------------------------------------------


def bar(root: tk.Tk, style: str = "modern", length: int = 200, **options: Any) -> Any:
    theme.attach(root, {"style": style})
    root.deiconify()
    options.setdefault("height" if options.get("orient", "vertical") == "vertical" else "width", length)
    return show(spin.ScrollBar(root, **options))


def middle(b: Any, along: int) -> tuple[int, int]:
    return (b.winfo_width() // 2, along) if b.orient == "vertical" else (along, b.winfo_height() // 2)


def at(b: Any, along: int) -> str:
    return b.part_at(*middle(b, along))


def thumb(b: Any) -> tuple[int, int]:
    length = b.winfo_height() if b.orient == "vertical" else b.winfo_width()
    found = [a for a in range(length) if at(b, a) == "thumb"]
    return (found[0], found[-1] + 1) if found else (0, 0)


def recorded(b: Any) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []
    b.command = lambda *args: calls.append(args)
    return calls


def test_scroll_bar_defaults_and_set(tk_root: tk.Tk) -> None:
    b = bar(tk_root)
    assert b.value == 0.0 and b.get() == (0.0, pytest.approx(0.1)) and b.orient == "vertical"
    b.set("0.25", "0.75")
    assert b.get() == (0.25, 0.75) and b.value == 0.25 and b.page == 0.5
    b.update()
    start, end = thumb(b)
    assert abs(start - 50) <= 2 and abs(end - 150) <= 2


@pytest.mark.parametrize("orient", ("vertical", "horizontal"))
def test_scroll_bar_thumb_keeps_a_minimum_size(tk_root: tk.Tk, orient: str) -> None:
    b = bar(tk_root, orient=orient)
    b.set(0.999, 1.0)
    start, end = thumb(b)
    assert end - start >= 16 and end == 200


def test_scroll_bar_trough_clicks_page(tk_root: tk.Tk) -> None:
    b = bar(tk_root, value=0.4)
    calls = recorded(b)
    click(b, *middle(b, 195))
    click(b, *middle(b, 3))
    assert calls == [("scroll", 1, "pages"), ("scroll", -1, "pages")] and b.value == 0.4


def test_scroll_bar_drag_sends_moveto(tk_root: tk.Tk) -> None:
    b = bar(tk_root, page=0.5)
    calls = recorded(b)
    press(b, *middle(b, 10))
    b.event_generate("<Motion>", x=middle(b, 60)[0], y=60, state=0x100)
    release(b, *middle(b, 60))
    assert calls == [("moveto", pytest.approx(0.25))]


def test_scroll_bar_without_a_command_moves_itself(tk_root: tk.Tk) -> None:
    b = bar(tk_root, page=0.5)
    seen: list[float] = []
    b.on_change = seen.append
    press(b, *middle(b, 10))
    b.event_generate("<Motion>", x=middle(b, 500)[0], y=500, state=0x100)
    release(b, *middle(b, 500))
    assert b.value == 0.5 and seen == [0.5]
    b.value = 0.9
    assert b.value == 0.5, "the view ends where the content ends"


def test_scroll_bar_keys_and_wheel(tk_root: tk.Tk) -> None:
    b = focus(bar(tk_root, page=0.2, step=0.05))
    key(b, "Down", "Down", "Right", "Up")
    assert b.value == pytest.approx(0.1)
    key(b, "Next")
    assert b.value == pytest.approx(0.3)
    key(b, "Prior", "Left")
    assert b.value == pytest.approx(0.05)
    key(b, "End")
    assert b.value == pytest.approx(0.8)
    key(b, "Home")
    assert b.value == 0.0
    b.event_generate("<Button-5>")
    assert b.value == pytest.approx(0.15)
    b.event_generate("<Button-4>")
    b.event_generate("<MouseWheel>", delta=-120)
    assert b.value == pytest.approx(0.15)
    calls = recorded(b)
    key(b, "Down", "Next", "Home", "End")
    assert calls == [("scroll", 1, "units"), ("scroll", 1, "pages"), ("moveto", 0.0), ("moveto", 1.0)]


def test_scroll_bar_drives_a_listbox(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    listbox = tk.Listbox(tk_root, height=5)
    listbox.insert("end", *range(100))
    listbox.pack(side="left")
    b = bar(tk_root, command=listbox.yview)
    listbox.configure(yscrollcommand=b.set)
    b.update()
    assert b.page == pytest.approx(0.05)
    click(b, *middle(b, 195))
    assert listbox.nearest(0) == 4 or listbox.nearest(0) == 3
    assert b.value == pytest.approx(listbox.yview()[0])
    b.value = 0.5
    b.update()
    assert listbox.nearest(0) == 50 and b.value == pytest.approx(0.5)


def test_scroll_bar_takes_focus_by_tab_and_not_by_click(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    entry = focus(show(tk.Entry(tk_root)))
    b = bar(tk_root)
    click(b, *middle(b, 100))
    assert tk_root.focus_get() is entry and int(b.cget("takefocus")) == 1


def test_scroll_bar_stops_repeating_when_a_dialog_takes_the_grab(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spin, "REPEAT_AFTER_MS", 100)
    monkeypatch.setattr(spin, "REPEAT_MS", 20)
    b = bar(tk_root, "win95", page=0.2)
    opened: list[int] = []
    seen: list[float] = []

    def changed(value: float) -> None:
        seen.append(value)
        if len(seen) < 3:  # a bar that goes on repeating would open dialog upon dialog
            modal(tk_root, 0.4, opened)

    b.on_change = changed
    press(b, *middle(b, 196))
    wait(tk_root, 0.8)
    assert len(opened) == 1 and len(seen) == 1 and b.value == pytest.approx(0.02)


@pytest.mark.parametrize("make", (tk.DoubleVar, tk.StringVar))
def test_scroll_bar_with_command_and_variable_does_not_send_set_back(tk_root: tk.Tk, make: type) -> None:
    tk_root.deiconify()
    listbox = tk.Listbox(tk_root, height=7)
    listbox.insert("end", *range(37))
    listbox.pack(side="left")
    calls: list[tuple[Any, ...]] = []
    seen: list[float] = []

    def command(*args: Any) -> None:
        calls.append(args)
        listbox.yview(*args)

    b = bar(tk_root, command=command, variable=make(tk_root))
    listbox.configure(yscrollcommand=b.set)
    tk_root.update()
    calls.clear()
    b.on_change = seen.append
    for _ in range(6):
        listbox.yview("scroll", 1, "units")
        tk_root.update()
    assert calls == [] and len(seen) == 6 and b.value == listbox.yview()[0]


def test_scroll_bar_variable_goes_both_ways(tk_root: tk.Tk) -> None:
    var = tk.DoubleVar(tk_root, 0.3)
    b = focus(bar(tk_root, variable=var, page=0.5))
    assert b.value == 0.3 and b.variable is var
    key(b, "End")
    assert var.get() == 0.5
    var.set(0.2)
    assert b.value == 0.2
    var.set(7)
    assert b.value == 0.5
    far = tk.DoubleVar(tk_root, 7)
    assert spin.ScrollBar(tk_root, variable=far, page=0.5).value == 0.5 and far.get() == 7
    text = tk.StringVar(tk_root, "half")
    other = spin.ScrollBar(tk_root, variable=text, value=0.25)
    text.set("x")
    assert other.value == 0.25


def test_scroll_bar_with_nothing_to_scroll_has_no_thumb(tk_root: tk.Tk) -> None:
    b = focus(bar(tk_root, "win95"))
    b.set(0, 1)
    calls = recorded(b)
    click(b, *middle(b, 100))
    click(b, *middle(b, 195))
    key(b, "Down", "End")
    assert thumb(b) == (0, 0) and calls == [] and at(b, 3) == "" and at(b, 196) == "", "the arrows rest too"


def test_scroll_bar_disabled_ignores_the_user_and_still_follows_set(tk_root: tk.Tk) -> None:
    b = focus(bar(tk_root, "win95", state="disabled"))
    calls = recorded(b)
    click(b, *middle(b, 195))
    click(b, *middle(b, 100))
    key(b, "Down", "End")
    b.event_generate("<Button-5>")
    assert calls == [] and int(b.cget("takefocus")) == 0
    b.set(0.5, 0.6)
    assert b.value == 0.5


def test_scroll_bar_refuses_bad_input(tk_root: tk.Tk) -> None:
    for options, name in (({"orient": "up"}, "orient"), ({"page": 0}, "page"), ({"page": 2}, "page"), ({"step": 0}, "step"),
                          ({"value": -1}, "value"), ({"value": "a"}, "value"), ({"command": 3}, "command")):
        with pytest.raises(ValueError, match=name):
            spin.ScrollBar(tk_root, **options)
    with pytest.raises(TypeError, match="variable"):
        spin.ScrollBar(tk_root, variable=tk.IntVar(tk_root))
    b = spin.ScrollBar(tk_root)
    for first, last in (("a", "1"), (0.6, 0.4), (float("nan"), 1)):
        with pytest.raises(ValueError):
            b.set(first, last)
    with pytest.raises(ValueError, match="value"):
        b.value = 2


@pytest.mark.parametrize("style", STYLES)
def test_scroll_bar_in_a_classic_style_has_buttons_that_press_and_repeat(tk_root: tk.Tk, style: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spin, "REPEAT_AFTER_MS", 20)
    monkeypatch.setattr(spin, "REPEAT_MS", 10)
    b = bar(tk_root, style, page=0.2)
    p = look.colours(tk_root)
    calls = recorded(b)
    assert at(b, 3) == "back_arrow" and at(b, 196) == "forward_arrow" and thumb(b)[0] == b.winfo_width()
    trough, raised = (p["surface_alt"], "", "sunken"), (p["window"], "", "raised")
    assert boxes(tk_root, b) == {trough, raised}
    assert {k[3] for k in pictures(tk_root, b) if k[0] == "box"} == {0}, "square buttons: a small round one reads as a radio button"
    b.event_generate("<Motion>", x=middle(b, 196)[0], y=196)
    assert boxes(tk_root, b) == {trough, raised}, "nothing lights up under the pointer"
    press(b, *middle(b, 196))
    assert (p["window"], "", "pressed") in boxes(tk_root, b)
    wait(tk_root, 0.2)
    release(b, *middle(b, 196))
    count = len(calls)
    assert count > 3 and set(calls) == {("scroll", 1, "units")}
    wait(tk_root, 0.1)
    assert len(calls) == count and boxes(tk_root, b) == {trough, raised}
    click(b, *middle(b, 3))
    assert calls[-1] == ("scroll", -1, "units")
    focus(b)
    line = look.style_colour(tk_root, "focus", p["accent"])
    assert ("", line, "") in boxes(tk_root, b)


def test_scroll_bar_holding_the_trough_repeats_until_the_thumb_arrives(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spin, "REPEAT_AFTER_MS", 20)
    monkeypatch.setattr(spin, "REPEAT_MS", 10)
    b = bar(tk_root, page=0.1)
    press(b, *middle(b, 100))
    wait(tk_root, 0.5)
    release(b, *middle(b, 100))
    start, end = thumb(b)
    assert start <= 100 < end and 0.4 <= b.value <= 0.51


def test_scroll_bar_in_the_modern_style_has_no_buttons(tk_root: tk.Tk) -> None:
    b = bar(tk_root, "modern")
    assert at(b, 3) == "thumb" and at(b, 196) == "forward"
    assert {k[-3] for k in pictures(tk_root, b) if k[0] == "box"} == {""}
    assert not [k for k in pictures(tk_root, b) if k[0] == "polygon"]
    b.configure(state="disabled")
    theme.get(tk_root).set_style("win95")
    b.update()
    assert at(b, 3) == ""
    b.configure(state="normal")
    assert at(b, 3) == "back_arrow" and b.winfo_reqwidth() == look.px(tk_root, spin.THICK_CLASSIC)
