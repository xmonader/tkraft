"""InfoBar, HeaderBar, Revealer and Flyout: what they show, the mouse and the keyboard, and the three styles."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Iterator
from tkinter import ttk
from typing import Any

import pytest

from driving import wait_for
from tkraft import icons, look, press, theme
from tkraft.bars import Flyout, HeaderBar, InfoBar, Revealer

CLASSIC = ("win95", "beos")


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    """A visible window; a test fails when a callback raised."""
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("600x400+60+60")
    tk_root.update()
    yield tk_root
    assert errors == []


def attach(root: tk.Tk, style: str) -> dict[str, str]:
    theme.attach(root, {"style": style})
    root.update()
    return look.colours(root)


def show(widget: Any, **pack: Any) -> Any:
    widget.pack(**pack)
    widget.update()
    return widget


def click(widget: tk.Misc) -> None:
    widget.event_generate("<Enter>", x=5, y=5)
    widget.event_generate("<ButtonPress-1>", x=5, y=5)
    widget.event_generate("<ButtonRelease-1>", x=5, y=5)
    widget.update()


def key(widget: tk.Misc, name: str) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate(f"<{name}>")
    widget.update()


def drawn(root: tk.Tk, control: Any) -> set[tuple[str, str, str]]:
    """The fill, outline and relief of the boxes the control draws now."""
    root.update()
    root.__dict__.setdefault("_tkrad_paint", {}).clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    control.redraw()
    return {(k[4], k[5], k[-3]) for k in root.__dict__["_tkrad_paint"] if k[0] == "box"}


def texts(canvas: tk.Canvas) -> list[str]:
    return [canvas.itemcget(item, "text") for item in canvas.find_all() if canvas.type(item) == "text"]


# -- InfoBar ------------------------------------------------------------------------------------------


def test_info_bar_shows_its_message_and_a_close_button(screen: tk.Tk) -> None:
    bar = show(InfoBar(screen, "Disk almost full"), fill="x")
    assert bar.kind == "info" and bar.shown and "Disk almost full" in texts(bar)
    assert bar.close_button is not None and bar.action_buttons == {}
    assert bar.close_button.winfo_rootx() > bar.winfo_rootx() + bar.winfo_width() / 2
    assert str(bar.cget("takefocus")) == "0"


def test_info_bar_action_delivers_its_response_and_stays(screen: tk.Tk) -> None:
    got: list[str] = []
    events: list[str] = []
    bar = show(InfoBar(screen, "Offline", actions=["Retry", ("later", "Not now")], on_response=got.append), fill="x")
    bar.bind("<<Response>>", lambda _event: events.append(bar.response), add="+")
    click(bar.action_buttons["Retry"])
    key(bar.action_buttons["later"], "space")
    assert got == ["Retry", "later"] and events == got and bar.shown
    assert bar.action_buttons["later"].text == "Not now"


def test_info_bar_close_button_and_escape_hide_it_and_say_close(screen: tk.Tk) -> None:
    got: list[str] = []
    bar = show(InfoBar(screen, "Saved", on_response=got.append, actions=["Undo"]), fill="x")
    click(bar.close_button)
    assert got == ["close"] and not bar.shown and not bar.winfo_ismapped()
    bar.show()
    bar.update()
    key(bar.action_buttons["Undo"], "Escape")
    assert got == ["close", "close"] and not bar.shown


def test_info_bar_that_cannot_be_closed_ignores_escape(screen: tk.Tk) -> None:
    got: list[str] = []
    bar = show(InfoBar(screen, "Read only", closable=False, actions=["Edit"], on_response=got.append), fill="x")
    key(bar.action_buttons["Edit"], "Escape")
    assert bar.close_button is None and got == [] and bar.shown


def test_info_bar_comes_back_where_it_was(screen: tk.Tk) -> None:
    top, bar, bottom = tk.Label(screen, text="a"), InfoBar(screen, "x"), tk.Label(screen, text="b")
    for part in (top, bar, bottom):
        part.pack(fill="x")
    screen.update()
    bar.hide()
    bar.hide()
    bar.show()
    bar.show()
    assert screen.pack_slaves() == [top, bar, bottom] and bar.pack_info()["fill"] == "x"
    bar.hide()
    bottom.destroy()
    bar.show()
    assert screen.pack_slaves() == [top, bar]


def test_info_bar_shown_for_the_first_time_goes_to_the_top(screen: tk.Tk) -> None:
    page = show(tk.Label(screen, text="page"))
    bar = InfoBar(screen, "Hello")
    assert not bar.shown
    bar.show()
    bar.update()
    assert screen.pack_slaves() == [bar, page] and bar.winfo_width() == screen.winfo_width()


def test_info_bar_keeps_its_grid_and_place_options(screen: tk.Tk) -> None:
    grid = tk.Frame(screen, width=300, height=100)
    grid.pack()
    celled = InfoBar(grid, "g")
    celled.grid(row=2, column=1, sticky="ew")
    placed = InfoBar(screen, "p")
    placed.place(x=7, y=200, width=300)
    screen.update()
    for bar in (celled, placed):
        bar.hide()
        assert not bar.shown
        bar.show()
    screen.update()
    assert (celled.grid_info()["row"], celled.grid_info()["column"]) == (2, 1)
    assert (placed.winfo_x(), placed.winfo_y(), placed.winfo_width()) == (7, 200, 300)


def test_disabled_info_bar_does_not_respond(screen: tk.Tk) -> None:
    got: list[str] = []
    bar = show(InfoBar(screen, "Offline", actions=["Retry"], on_response=got.append, state="disabled"), fill="x")
    click(bar.action_buttons["Retry"])
    click(bar.close_button)
    bar.respond("Retry")
    assert got == [] and bar.shown and bar.action_buttons["Retry"].state == "disabled"
    bar.configure(state="normal")
    click(bar.action_buttons["Retry"])
    assert got == ["Retry"]


def test_info_bar_options_change_and_long_text_grows_it(screen: tk.Tk) -> None:
    bar = show(InfoBar(screen, "short"), fill="x")
    low = bar.winfo_height()
    bar.configure(message="a long message " * 30, kind="danger")
    bar.update()
    assert bar.winfo_height() > low and bar.cget("kind") == "danger"


def test_info_bar_refuses_bad_values(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="kind"):
        InfoBar(screen, "x", kind="loud")
    with pytest.raises(ValueError, match="actions"):
        InfoBar(screen, "x", actions=[("close", "Shut")])
    with pytest.raises(ValueError, match="actions"):
        InfoBar(screen, "x", actions=["Retry", "Retry"])
    with pytest.raises(ValueError, match="actions"):
        InfoBar(screen, "x", actions="Retry")
    with pytest.raises(ValueError, match="actions"):
        InfoBar(screen, "x", actions=[("id",)])  # type: ignore[list-item]
    with pytest.raises(ValueError, match="on_response"):
        InfoBar(screen, "x", on_response=3)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="response"):
        InfoBar(screen, "x").respond("nope")


def test_info_bar_takes_the_keyboard_with_it_when_it_hides(screen: tk.Tk) -> None:
    got: list[str] = []
    bar = show(InfoBar(screen, "m", actions=["Retry"], on_response=got.append), fill="x")
    for button, hide, said in ((bar.close_button, lambda: key(bar.close_button, "Escape"), ["close"]),
                               (bar.action_buttons["Retry"], bar.hide, [])):
        bar.show()
        button.focus_force()
        button.update()
        got.clear()
        hide()
        screen.update()
        focus = screen.focus_get()
        assert not bar.shown and focus is screen
        focus.event_generate("<KeyPress-space>")
        focus.event_generate("<KeyRelease-space>")
        screen.update()
        assert got == said


def test_info_bar_on_a_grid_page_asks_to_be_gridded_first(screen: tk.Tk) -> None:
    tk.Label(screen, text="page").grid(row=1)
    bar = InfoBar(screen, "m")
    with pytest.raises(ValueError, match="grid the bar first"):
        bar.show()
    assert not bar.shown
    bar.grid(row=0, sticky="ew")
    bar.hide()
    bar.show()
    assert bar.shown and bar.grid_info()["row"] == 0


@pytest.mark.parametrize("manager", ["pack", "place"])
def test_info_bar_goes_to_the_top_when_the_frame_it_was_in_is_gone(screen: tk.Tk, manager: str) -> None:
    page = show(tk.Label(screen, text="page"))
    frame = show(tk.Frame(screen, width=300, height=100))
    bar = InfoBar(screen, "m")
    getattr(bar, manager)(in_=frame)
    screen.update()
    bar.hide()
    frame.destroy()
    bar.show()
    screen.update()
    assert screen.pack_slaves() == [bar, page] and bar.winfo_ismapped()


def test_modern_info_bar_is_tinted_by_its_kind(screen: tk.Tk) -> None:
    p = attach(screen, "modern")
    bar = show(InfoBar(screen, "x", kind="danger"), fill="x")
    face = bar.itemcget(bar.find_withtag("face")[0], "fill")
    assert face not in (p["surface"], p["window"]) and bar.inside == face


@pytest.mark.parametrize("style", CLASSIC)
def test_classic_info_bar_is_a_raised_grey_panel_with_the_kind_in_the_mark(screen: tk.Tk, style: str, monkeypatch: pytest.MonkeyPatch) -> None:
    p = attach(screen, style)
    inked: list[tuple[str, str]] = []
    real = icons.image

    def image(master: tk.Misc, name: str, size: int = 16, colour: str = "#000000", opacity: float = 1.0) -> tk.PhotoImage:
        inked.append((name, colour))
        return real(master, name, size, colour, opacity)

    monkeypatch.setattr(icons, "image", image)
    for kind, name in (("info", "info"), ("warning", "warning"), ("danger", "error"), ("success", "check")):
        bar = show(InfoBar(screen, "x", kind=kind, closable=False), fill="x")
        inked.clear()
        assert drawn(screen, bar) == {(p["window"], "", "raised")}
        assert inked == [(name, p["accent" if kind == "info" else kind])]
        assert [bar.itemcget(i, "fill") for i in bar.find_all() if bar.type(i) == "text"] == [p["text"]]
        bar.destroy()


# -- HeaderBar ----------------------------------------------------------------------------------------


def header(screen: tk.Tk, **options: Any) -> HeaderBar:
    return show(HeaderBar(screen, **options), fill="x")


def title_item(bar: HeaderBar, tag: str = "title") -> tuple[str, float]:
    item = bar.find_withtag(tag)[0]
    return bar.itemcget(item, "text"), bar.coords(item)[0]


def test_header_bar_centres_title_and_subtitle(screen: tk.Tk) -> None:
    bar = header(screen, title="Photos", subtitle="12 albums")
    assert title_item(bar) == ("Photos", bar.winfo_width() / 2)
    assert title_item(bar, "subtitle") == ("12 albums", bar.winfo_width() / 2)
    assert str(bar.cget("takefocus")) == "0"


def test_header_bar_places_the_slots_and_keeps_the_title_in_the_middle(screen: tk.Tk) -> None:
    bar = header(screen, title="Photos")
    back, find, menu = press.Button(bar, "Back"), press.Button(bar, "Find"), press.Button(bar, "Menu")
    bar.pack_start(back)
    bar.pack_end(menu)
    bar.pack_end(find)
    screen.update()
    assert back.winfo_x() < bar.winfo_width() / 4
    assert bar.winfo_width() / 2 < find.winfo_x() < menu.winfo_x()
    assert menu.winfo_x() + menu.winfo_width() <= bar.winfo_width()
    assert title_item(bar) == ("Photos", bar.winfo_width() / 2)
    assert bar.winfo_height() >= back.winfo_height()


def test_header_bar_tab_order_follows_what_is_seen(screen: tk.Tk) -> None:
    bar = header(screen)
    menu, find, back = press.Button(bar, "Menu"), press.Button(bar, "Find"), press.Button(bar, "Back")
    bar.pack_end(menu)
    bar.pack_end(find)
    bar.pack_start(back)
    screen.update()
    assert back.tk_focusNext() is find and find.tk_focusNext() is menu


def test_header_bar_moves_the_title_off_centre_and_then_cuts_it(screen: tk.Tk) -> None:
    bar = header(screen, title="A rather long title here")
    wide = press.Button(bar, "x" * 30)
    bar.pack_start(wide)
    screen.update()
    edge = wide.winfo_x() + wide.winfo_width()
    title = bar.font(1.0, "bold").measure(bar.title)  # how wide it is depends on the font
    screen.geometry(f"{edge + title + 40}x400")  # room for all of it beside the button, but not in the middle
    screen.update()
    text, centre = title_item(bar)
    assert text == "A rather long title here" and centre > bar.winfo_width() / 2
    screen.geometry(f"{edge + 80}x400")
    screen.update()
    text, _centre = title_item(bar)
    left, _top, right, _bottom = bar.bbox("title")
    assert text.endswith("\u2026") and left >= edge and right <= bar.winfo_width()


def test_header_bar_follows_a_child_that_grows_or_goes(screen: tk.Tk) -> None:
    bar = header(screen, title="T" * 60)
    button = press.Button(bar, "a")
    bar.pack_start(button)
    screen.update()
    screen.geometry("300x400")
    screen.update()
    before = bar.bbox("title")[0]
    button.text = "a much wider button"
    screen.update()
    assert bar.bbox("title")[0] > before
    button.destroy()
    screen.update()
    assert bar.bbox("title")[0] < before


def test_header_bar_remove(screen: tk.Tk) -> None:
    bar = header(screen, title="T")
    button = press.Button(bar, "a")
    bar.pack_start(button)
    screen.update()
    bar.remove(button)
    screen.update()
    assert not button.winfo_ismapped() and bar.start == [] and button.winfo_exists()
    with pytest.raises(ValueError, match="widget"):
        bar.remove(button)


def test_header_bar_options_and_disabled(screen: tk.Tk) -> None:
    p = attach(screen, "modern")
    bar = header(screen, title="Old")
    bar.configure(title="New", state="disabled")
    screen.update()
    assert title_item(bar)[0] == "New" and bar.itemcget(bar.find_withtag("title")[0], "fill") == p["text_disabled"]


def test_header_bar_refuses_bad_values(screen: tk.Tk) -> None:
    bar = header(screen)
    with pytest.raises(ValueError, match="widget"):
        bar.pack_start(tk.Label(screen))
    with pytest.raises(ValueError, match="widget"):
        bar.pack_end("nope")  # type: ignore[arg-type]
    button = press.Button(bar, "a")
    bar.pack_start(button)
    with pytest.raises(ValueError, match="widget"):
        bar.pack_end(button)


@pytest.mark.parametrize("style", CLASSIC)
def test_classic_header_bar_is_a_raised_grey_panel(screen: tk.Tk, style: str) -> None:
    p = attach(screen, style)
    bar = header(screen, title="Photos")
    assert drawn(screen, bar) == {(p["window"], "", "raised")}
    assert bar.itemcget(bar.find_withtag("title")[0], "fill") == p["text"]


# -- Revealer -----------------------------------------------------------------------------------------


def revealer(screen: tk.Tk, **options: Any) -> tuple[Revealer, tk.Frame]:
    made = Revealer(screen, **options)
    content = tk.Frame(made.body, width=120, height=80)
    content.pack()
    made.pack(anchor="nw")
    screen.update()
    return made, content


def test_revealer_starts_hidden_and_takes_no_room(screen: tk.Tk) -> None:
    made, content = revealer(screen)
    assert not made.revealed and made.winfo_height() == 1 and not content.winfo_viewable()


def test_revealer_can_start_shown_and_follows_its_content(screen: tk.Tk) -> None:
    made, content = revealer(screen, revealed=True)
    assert (made.winfo_width(), made.winfo_height()) == (120, 80) and content.winfo_viewable()
    content.configure(width=200, height=90)
    screen.update()
    assert (made.winfo_width(), made.winfo_height()) == (200, 90)


@pytest.mark.parametrize("direction", ["down", "up", "left", "right"])
def test_revealer_slides_in_its_direction_and_tells_when_done(screen: tk.Tk, direction: str) -> None:
    done: list[bool] = []
    events: list[bool] = []
    made, content = revealer(screen, direction=direction, duration=300, on_done=done.append)
    made.bind("<<Done>>", lambda _event: events.append(made.revealed))
    seen: list[tuple[int, int, int]] = []
    made.reveal()
    assert made.revealed and made.animating and done == []
    upright = direction in ("down", "up")

    def sample() -> bool:
        if made.animating and made.body.winfo_ismapped():
            size = made.winfo_height() if upright else made.winfo_width()
            seen.append((size, made.body.winfo_y() if upright else made.body.winfo_x(), 80 if upright else 120))
        return bool(done)

    wait_for(screen, sample)
    screen.update()
    middle = [row for row in seen if 4 < row[0] < row[2] - 4]
    assert middle, "it went through sizes on the way"
    for size, offset, full in middle:
        assert abs(offset - (size - full if direction in ("down", "right") else 0)) <= 6
    assert done == [True] and events == [True] and not made.animating
    assert (made.winfo_width(), made.winfo_height()) == (120, 80) and content.winfo_viewable()
    made.conceal()
    wait_for(screen, lambda: len(done) == 2)
    screen.update()
    assert done == [True, False] and not content.winfo_viewable()
    assert (made.winfo_height() if upright else made.winfo_width()) == 1


def test_revealer_without_time_or_window_finishes_at_once(screen: tk.Tk) -> None:
    done: list[bool] = []
    made, content = revealer(screen, duration=0, on_done=done.append)
    made.toggle()
    assert done == [True] and not made.animating
    screen.update()
    assert content.winfo_viewable()
    made.toggle()
    made.toggle()
    made.reveal()
    assert done == [True, False, True]
    unseen = Revealer(screen, duration=5000, on_done=done.append)
    unseen.reveal()
    assert done[-1] is True and len(done) == 4 and not unseen.animating


def test_revealer_can_turn_back_half_way(screen: tk.Tk) -> None:
    done: list[bool] = []
    made, content = revealer(screen, duration=400, on_done=done.append)
    made.reveal()
    wait_for(screen, lambda: made.winfo_height() > 20)
    made.conceal()
    turned = made.winfo_height()
    screen.update()
    heights = [turned]

    def sample() -> bool:
        heights.append(made.winfo_height())
        return bool(done)

    wait_for(screen, sample)
    assert max(heights) <= made.winfo_height() + max(turned, 40), "it went on from where it was, not from the far end"
    assert max(heights) < 80
    screen.update()
    assert done == [False] and made.winfo_height() == 1 and not content.winfo_viewable()


def test_revealer_and_its_variable(screen: tk.Tk) -> None:
    wanted = tk.BooleanVar(screen, value=True)
    made, content = revealer(screen, duration=0, variable=wanted)
    assert made.revealed and content.winfo_viewable()
    wanted.set(False)
    screen.update()
    assert not made.revealed and not content.winfo_viewable()
    made.revealed = True
    assert wanted.get() is True


def test_revealer_takes_the_keyboard_out_of_what_it_hides(screen: tk.Tk) -> None:
    made = Revealer(screen, revealed=True, duration=0)
    entry = tk.Entry(made.body)
    entry.pack()
    made.pack()
    screen.update()
    entry.focus_force()
    screen.update()
    made.conceal()
    screen.update()
    assert screen.focus_get() is screen


def test_revealer_can_be_destroyed_while_it_moves(screen: tk.Tk) -> None:
    done: list[bool] = []
    made, _content = revealer(screen, duration=200, on_done=done.append)
    made.reveal()
    made.destroy()
    screen.after(300, lambda: done.append(False))
    wait_for(screen, lambda: bool(done))
    assert done == [False]


def test_revealer_refuses_bad_values(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="direction"):
        Revealer(screen, direction="in")
    for duration in (-1, 1.5, 99999):
        with pytest.raises(ValueError, match="duration"):
            Revealer(screen, duration=duration)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="on_done"):
        Revealer(screen, on_done=1)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="variable"):
        Revealer(screen, variable="no")  # type: ignore[arg-type]


@pytest.mark.parametrize("style", CLASSIC)
def test_classic_revealer_takes_the_colour_of_what_it_stands_on_and_follows_the_style(screen: tk.Tk, style: str) -> None:
    attach(screen, "modern")
    made, _content = revealer(screen, revealed=True)
    card = ttk.Frame(screen, style="Card.TFrame", padding=4)
    card.pack(anchor="nw")
    inner = Revealer(card, revealed=True)
    tk.Frame(inner.body, width=10, height=10).pack()
    inner.pack()
    theme.get(screen).set_style(style)
    screen.update()
    p = look.colours(screen)
    assert made.cget("background") == p["window"] == made.body.cget("background")
    assert inner.cget("background") == inner.body.cget("background") == p["surface" if style == "win95" else "window"], "a card of BeOS is grey"


# -- Flyout -------------------------------------------------------------------------------------------


def flyout(screen: tk.Tk, y: int = 100, **options: Any) -> tuple[press.Button, Flyout, tk.Entry]:
    owner = press.Button(screen, "Open")
    owner.place(x=200, y=y)
    screen.update()
    made = Flyout(owner, **options)
    owner.command = made.toggle
    entry = tk.Entry(made.body)
    entry.pack()
    return owner, made, entry


def test_flyout_opens_below_its_control_and_takes_the_keyboard(screen: tk.Tk) -> None:
    owner, made, entry = flyout(screen)
    assert not made.is_open
    key(owner, "space")
    assert made.is_open and made.shown_side == "bottom"
    assert made.winfo_rooty() >= owner.winfo_rooty() + owner.winfo_height()
    assert made.focus_get() is entry


def test_flyout_opens_above_at_the_foot_of_the_screen(screen: tk.Tk) -> None:
    screen.geometry(f"600x400+60+{screen.winfo_screenheight() - 400}")
    screen.update()
    owner, made, _entry = flyout(screen, y=360)
    made.open()
    made.update()
    assert made.shown_side == "top" and made.winfo_rooty() + made.winfo_height() <= owner.winfo_rooty()


def test_flyout_closes_on_escape_and_tells(screen: tk.Tk) -> None:
    told: list[str] = []
    owner, made, entry = flyout(screen, on_close=lambda: told.append("callback"))
    made.bind("<<Closed>>", lambda _event: told.append("event"))
    key(owner, "space")
    key(entry, "Escape")
    made.close()
    assert not made.is_open and sorted(told) == ["callback", "event"]
    assert screen.focus_get() is owner


def test_flyout_closes_on_a_click_outside_but_not_inside(screen: tk.Tk) -> None:
    owner, made, entry = flyout(screen)
    other = tk.Label(screen, text="elsewhere")
    other.place(x=10, y=10)
    click(owner)
    click(entry)
    assert made.is_open
    click(other)
    assert not made.is_open
    click(owner)
    click(owner)
    assert not made.is_open


def test_flyout_goes_with_its_control(screen: tk.Tk) -> None:
    owner, made, _entry = flyout(screen)
    made.open()
    owner.place_forget()
    screen.update()
    assert not made.is_open
    owner.place(x=1, y=1)
    screen.update()
    made.open()
    owner.destroy()
    screen.update()
    assert not made.winfo_exists()


def test_open_flyout_tells_when_its_control_is_destroyed(screen: tk.Tk) -> None:
    told: list[str] = []
    owner, made, _entry = flyout(screen, on_close=lambda: told.append("callback"))
    made.bind("<<Closed>>", lambda _event: told.append("event"))
    made.open()
    made.update()
    owner.destroy()
    screen.update()
    assert sorted(told) == ["callback", "event"] and not made.winfo_exists()
    told.clear()
    failed: list[BaseException] = []
    report = screen.report_callback_exception
    screen.report_callback_exception = lambda _kind, error, _trace: failed.append(error)  # type: ignore[method-assign,assignment]
    owner, made, _entry = flyout(screen, on_close=lambda: int("no"))
    made.open()
    made.update()
    owner.destroy()
    screen.report_callback_exception = report  # type: ignore[method-assign]
    assert [type(error) for error in failed] == [ValueError] and not owner.winfo_exists()
    owner, made, _entry = flyout(screen, on_close=lambda: told.append("callback"))
    owner.destroy()  # it was never open: nothing to tell
    screen.update()
    assert told == []


def test_disabled_flyout_stays_shut(screen: tk.Tk) -> None:
    owner, made, _entry = flyout(screen, state="disabled")
    click(owner)
    assert not made.is_open and made.cget("state") == "disabled" and not made.enabled
    made.configure(state="normal")
    click(owner)
    assert made.is_open
    made.set_enabled(False)
    assert not made.is_open


def test_flyout_refuses_bad_values(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="side"):
        Flyout(screen, side="left")
    with pytest.raises(ValueError, match="state"):
        Flyout(screen, state="off")
    with pytest.raises(ValueError, match="padding"):
        Flyout(screen, padding=-1)
    with pytest.raises(ValueError, match="on_close"):
        Flyout(screen, on_close=5)  # type: ignore[arg-type]


@pytest.mark.parametrize("style", CLASSIC)
def test_classic_flyout_is_a_note_with_a_dark_line_and_no_arrow(screen: tk.Tk, style: str) -> None:
    p = attach(screen, style)
    _owner, made, _entry = flyout(screen)
    made.open()
    made.update()
    back = p["surface" if style == "win95" else "window"]
    assert made.sheet._skin == (back, p["text"], "") and made.body.cget("background") == back
    assert made.sheet.edge == ""


def test_a_background_given_to_a_revealer_stays(screen: tk.Tk) -> None:
    attach(screen, "modern")
    made = Revealer(screen, background="#123456")
    theme.get(screen).set_style("win95")
    screen.update()
    assert made.cget("background") == "#123456"


def test_flyout_state_can_be_asked_like_an_option(screen: tk.Tk) -> None:
    _owner, made, _entry = flyout(screen, state="disabled")
    assert made.configure("state")[-1] == "disabled" and made["state"] == "disabled"


def test_revealer_on_a_card_follows_dark_mode(screen: tk.Tk) -> None:
    attach(screen, "modern")
    card = ttk.Frame(screen, style="Card.TFrame", padding=4)
    card.pack()
    inner = Revealer(card, revealed=True)
    inner.pack()
    screen.update()
    light = look.colours(screen)["surface"]
    theme.get(screen).set_mode("dark")
    screen.update()
    dark = look.colours(screen)["surface"]
    assert dark != light and inner.cget("background") == dark == inner.body.cget("background")
