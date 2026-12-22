"""ColorDialog and FontDialog: every part follows the others, keys alone are enough, few fonts are opened."""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable, Iterator
from tkinter import font as tkfont
from typing import Any

import pytest

from tkraft import choosers, theme
from tkraft.choosers import ColorDialog, FontDialog

GIVE_UP = 20.0


@pytest.fixture
def screen(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> Iterator[tk.Tk]:
    """A visible window; a test fails when a callback raised."""
    monkeypatch.setattr(choosers, "can_read_screen", lambda _widget: False)
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("700x600+0+0")
    tk_root.update()
    yield tk_root
    assert errors == []


def ask(screen: tk.Tk, dialog: Any, act: Callable[[Any], Any]) -> Any:
    """Open the dialog and run ``act(window)`` once it is on the screen; what fails there fails the test."""
    failed: list[BaseException] = []
    ends = time.monotonic() + GIVE_UP

    def drive() -> None:
        window = next((child for child in screen.winfo_children() if isinstance(child, choosers._Window) and child.winfo_viewable()), None)
        if window is None:
            screen.after(10, drive)
            return
        try:
            window.update()
            act(window)
            while look_alive(window) and time.monotonic() < ends:  # what the keys started may need the event loop
                window.update()
        except BaseException as error:  # raised again below: here it would end up in Tk's own handler
            failed.append(error)
        if look_alive(window):
            failed.append(AssertionError("the dialog is still open"))
            window.cancel()

    screen.after(10, drive)
    result = dialog.execute()
    if failed:
        raise failed[0]
    return result


def look_alive(window: tk.Misc) -> bool:
    try:
        return bool(window.winfo_exists())
    except tk.TclError:
        return False


def key(widget: tk.Misc, name: str) -> None:
    widget.focus_force()
    widget.event_generate(f"<{name}>")
    screen = widget._root()
    screen.update()


def write(field: Any, text: str) -> None:
    entry = getattr(field, "entry", field)
    entry.focus_force()
    entry.delete(0, "end")
    entry.insert(0, text)
    entry._root().update()


def texts(window: Any) -> dict[str, str]:
    return {name: field.variable.get() for name, field in window.numbers.items()}


# -- colour ----------------------------------------------------------------------------------------------


def test_the_entries_the_area_and_the_strip_follow_each_other(screen: tk.Tk) -> None:
    def act(window: Any) -> None:
        assert texts(window) == {"R": "255", "G": "0", "B": "0", "H": "0", "S": "100", "V": "100"}
        write(window.hex, "#00ff00")
        assert texts(window) == {"R": "0", "G": "255", "B": "0", "H": "120", "S": "100", "V": "100"}
        assert window.hue.hue == pytest.approx(1 / 3) and window.area.at == (1, 1)
        write(window.numbers["B"], "255")
        assert window.hex.variable.get() == "#00ffff" and window.numbers["H"].variable.get() == "180"
        write(window.numbers["V"], "50")
        assert window.hex.variable.get() == "#008080" and window.area.at[1] == 0.5
        window.area.event_generate("<ButtonPress-1>", x=0, y=0)
        assert window.hex.variable.get() == "#ffffff" and window.numbers["H"].variable.get() == "180", "white keeps the hue"
        window.area.event_generate("<B1-Motion>", x=window.area.winfo_width() - 1, y=0)
        assert window.colour == "#00ffff"
        for grey in ("#808080", "#000000"):
            write(window.hex, grey)
            assert window.numbers["H"].variable.get() == "180", "so does a grey that is typed"
        write(window.hex, "#00ffff")
        window.hue.event_generate("<ButtonPress-1>", x=window.hue._inset(), y=5)
        assert window.colour == "#ff0000"
        assert window.compare.new == ("#ff0000", 1.0)
        window.accept()

    assert ask(screen, ColorDialog(screen, initialcolor="red"), act) == "#ff0000"


def test_keys_alone_choose_a_colour(screen: tk.Tk) -> None:
    def act(window: Any) -> None:
        assert window.focus_get() is window.hex.entry
        key(window.area, "Shift-Left")
        assert window.area.at == pytest.approx((0.9, 1))
        key(window.hue, "Right")
        assert window.hue.hue == pytest.approx(1 / 360)
        key(window.numbers["G"].entry, "Shift-Up")
        green = int(window.numbers["G"].variable.get())
        key(window.numbers["G"].entry, "Down")
        assert int(window.numbers["G"].variable.get()) == green - 1
        key(window.palette_grid, "Right")
        key(window.palette_grid, "space")
        assert window.colour == window.palette_grid.colours[1]
        key(window.compare, "Return")
        assert window.colour == "#ff0000", "the old colour is taken back and the dialog stays"
        key(window.palette_grid, "space")
        key(window.hex.entry, "Return")

    assert ask(screen, ColorDialog(screen, initialcolor="#ff0000"), act) == choosers.pickers.PALETTE[1]


def test_escape_the_close_button_and_cancel_give_none(screen: tk.Tk) -> None:
    for leave in (lambda window: key(window.hex.entry, "Escape"), lambda window: window.tk.call(window.protocol("WM_DELETE_WINDOW")),
                  lambda window: window.cancel_button.invoke(), lambda window: key(window.cancel_button, "Return"), lambda window: window.destroy()):
        assert ask(screen, ColorDialog(screen, initialcolor="#ff0000"), leave) is None
    assert choosers.recent_colours(screen) == [], "a colour that was not taken is not remembered"


def test_text_that_is_no_colour_keeps_the_dialog_open(screen: tk.Tk) -> None:
    def act(window: Any) -> None:
        write(window.hex, "#12")
        assert window.colour == "#ff0000" and not window.hex.invalid, "no scolding while typing"
        key(window.hex.entry, "Return")
        assert look_alive(window) and window.hex.invalid
        window.area.focus_force()
        window.update()
        assert window.hex.variable.get() == "#ff0000" and not window.hex.invalid
        write(window.numbers["R"], "256")
        assert window.colour == "#ff0000" and window.numbers["R"].wrong
        write(window.numbers["R"], "")
        window.area.focus_force()
        window.update()
        window.accept()

    assert ask(screen, ColorDialog(screen, initialcolor="#ff0000"), act) == "#ff0000"


def test_opacity_is_part_of_the_colour_when_asked_for(screen: tk.Tk) -> None:
    def act(window: Any) -> None:
        assert window.percent.variable.get() == "50"
        key(window.bar, "Left")
        assert window.percent.variable.get() == "49"
        write(window.percent, "25")
        assert window.bar.amount == 0.25
        write(window.hex, "#11223380")
        assert window.opacity == pytest.approx(128 / 255) and window.colour == "#112233"
        write(window.hex, "#445566")
        assert window.opacity == pytest.approx(128 / 255), "a colour without opacity leaves it alone"
        window.accept()

    assert ask(screen, ColorDialog(screen, initialcolor="#ff000080", alpha=True), act) == "#44556680"
    with pytest.raises(ValueError, match="initialcolor must be a colour .*#ff000080"):
        ColorDialog(screen, initialcolor="#ff000080")


def test_recent_colours_come_first_and_once(screen: tk.Tk) -> None:
    assert choosers.recent_colours(screen) == []
    for colour in ("#111111", "#222222", "#111111"):
        ask(screen, ColorDialog(screen, initialcolor=colour), lambda window: window.accept())
    assert choosers.recent_colours(screen) == ["#111111", "#222222"]

    def act(window: Any) -> None:
        assert window.recent_grid.colours == ["#111111", "#222222"]
        left, top = window.recent_grid.box_of(1)
        window.recent_grid.event_generate("<ButtonRelease-1>", x=left + 5, y=top + 5)
        window.accept()

    assert ask(screen, ColorDialog(screen), act) == "#222222"
    for number in range(30):
        choosers._remember(screen, f"#0000{number:02x}")
    assert len(choosers.recent_colours(screen)) == choosers.RECENT


def test_the_theme_swatches_change_with_the_theme(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})

    def act(window: Any) -> None:
        assert window.theme_grid.colours[0] == attached.palette()["accent"]
        attached.set_mode("dark")
        window.update()
        window.update()
        assert window.theme_grid.colours[0] == attached.palette("dark")["accent"]
        window.accept()

    ask(screen, ColorDialog(screen), act)


def test_a_colour_is_taken_from_the_screen(screen: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    module = pytest.importorskip("PIL.Image")
    monkeypatch.setattr(choosers, "can_read_screen", lambda _widget: True)
    image = module.new("RGB", (screen.winfo_screenwidth(), screen.winfo_screenheight()), "#336699")
    image.putpixel((101, 100), (1, 2, 3))
    monkeypatch.setattr(choosers, "read_screen", lambda _widget: image)

    def picker(window: Any) -> choosers._ScreenPicker:
        ends = time.monotonic() + GIVE_UP
        while time.monotonic() < ends:
            window.update()
            found = [child for child in window.winfo_children() if isinstance(child, choosers._ScreenPicker)]
            if found:
                return found[0]
        raise AssertionError("the screen never came")

    def act(window: Any) -> None:
        window.pipette.invoke()
        window.update()
        assert not window.winfo_viewable(), "the dialog must not hide what the user points at"
        lens = picker(window)
        lens.look_at(100, 100)
        assert lens.colour == "#336699"
        key(lens, "Right")
        assert lens.colour == "#010203" and lens.canvas.itemcget("code", "text") == "#010203"
        frame, code = lens.canvas.bbox("lens"), lens.canvas.bbox("code")
        assert code[2] < lens.canvas.coords(lens.canvas.find_withtag("lens")[0])[2] <= frame[2], "the text stays inside the magnifier"
        lens.look_at(99999, 99999)
        assert lens.colour == "#336699"
        key(lens, "Escape")
        assert window.winfo_viewable() and window.colour == "#ff0000"
        window.pipette.invoke()
        lens = picker(window)
        lens.look_at(101, 100)
        lens.event_generate("<ButtonRelease-1>")
        window.update()
        assert window.colour == "#010203"

        def refuse(_widget: tk.Misc) -> None:
            raise OSError("not allowed")

        monkeypatch.setattr(choosers, "read_screen", refuse)
        window.pipette.invoke()
        ends = time.monotonic() + GIVE_UP
        while not window.notice.cget("text") and time.monotonic() < ends:
            window.update()
        assert "not allowed" in window.notice.cget("text") and window.winfo_viewable()
        window.accept()

    assert ask(screen, ColorDialog(screen, initialcolor="#ff0000"), act) == "#010203"


def test_without_pillow_or_on_wayland_there_is_no_pipette(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("PIL")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    if tk_root.tk.call("tk", "windowingsystem") == "x11":
        assert not choosers.can_read_screen(tk_root)
    monkeypatch.delenv("WAYLAND_DISPLAY")

    def missing() -> Any:
        raise choosers.imaging.MissingPillow("no Pillow")

    monkeypatch.setattr(choosers.imaging, "pillow", missing)
    assert not choosers.can_read_screen(tk_root)


def test_bad_colours_are_named(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="initialcolor must be a colour .*'reddish'"):
        ColorDialog(screen, initialcolor="reddish")
    for swatches in ([], [""]):
        with pytest.raises(ValueError, match="swatches must be one or more colours"):
            ColorDialog(screen, swatches=swatches)


# -- font -----------------------------------------------------------------------------------------------


@pytest.fixture
def many(screen: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Two thousand families, of which every hundredth has one width; returns the families that were opened."""
    names = [f"Face {number:04}" + (" Mono" if number % 100 == 0 else "") for number in range(2000)]
    monkeypatch.setattr(choosers, "font_families", lambda _master: names)
    opened: list[str] = []
    load = choosers._Faces.load
    monkeypatch.setattr(choosers._Faces, "load", lambda faces, family: opened.append(family) or load(faces, family))
    monkeypatch.setattr(choosers._FixedFonts, "is_fixed", lambda _self, family: opened.append(family) or family.endswith("Mono"))
    return opened


def settle(window: Any, until: Callable[[], bool]) -> None:
    ends = time.monotonic() + GIVE_UP
    window.update()
    while not until():
        assert time.monotonic() < ends, "it never came to rest"
        window.update()


def test_only_the_fonts_in_view_are_opened(screen: tk.Tk, many: list[str]) -> None:
    def act(window: Any) -> None:
        rows = window.list.rows
        in_view = rows.winfo_height() // rows.row_height + 1
        settle(window, lambda: not rows._waiting and rows._loader is None)
        assert 0 < len(many) <= in_view
        assert len(rows.find_withtag("face")) == len(many)
        before = len(many)
        rows.event_generate("<Motion>", x=5, y=40)
        window.update()
        assert len(many) == before, "a row under the pointer opens nothing"
        rows.top = 1500
        settle(window, lambda: not rows._waiting and rows._loader is None)
        assert before < len(many) <= 2 * in_view
        for top in range(0, 120, 9):
            rows.top = top
            settle(window, lambda: not rows._waiting and rows._loader is None)
        assert len(rows.faces._fonts) <= choosers.FACES and len(rows.faces.holder.find_all()) <= choosers.FACES
        window.accept()

    ask(screen, FontDialog(screen), act)


def test_search_and_the_arrow_keys_choose_a_family(screen: tk.Tk, many: list[str]) -> None:
    def act(window: Any) -> None:
        entry = window.search.entry
        assert window.focus_get() is entry
        write(entry, "123")
        assert window.list.rows.rows == ["Face 0123", "Face 1123", *(f"Face 123{digit}" for digit in range(10))]
        assert window.family == "Face 0123"
        key(entry, "Down")
        key(entry, "Down")
        assert window.family == "Face 1230"
        write(entry, "nothing like it")
        assert window.list.rows.rows == [] and window.family == "Face 1230"
        key(entry, "Escape")
        assert window.search.value == "" and look_alive(window), "the first Escape empties the search"
        assert window.list.rows.rows[window.list.rows.current] == "Face 1230"
        assert window.list.rows.row_box(window.list.rows.current) is not None
        key(entry, "Return")

    assert ask(screen, FontDialog(screen, initialfont=("Helvetica", 9)), act) == ("Face 1230", 9)


def test_monospace_only_fills_in_portions_and_remembers(screen: tk.Tk, many: list[str]) -> None:
    def act(window: Any) -> None:
        window.monospace.toggle()
        window.fixed._portion()
        assert window.list.rows.rows[:1] == ["Face 0000 Mono"], "the likely names come first"
        settle(window, lambda: not window.fixed.left)
        assert window.list.rows.rows == [f"Face {number:04} Mono" for number in range(0, 2000, 100)]
        assert window.status.cget("text") == "20 fonts"
        window.monospace.toggle()
        assert len(window.list.rows.rows) == 2000
        many.clear()
        window.monospace.toggle()
        window.update()
        assert len(window.list.rows.rows) == 20 and window.fixed.left == 0
        window.accept()

    ask(screen, FontDialog(screen), act)


def test_leaving_while_the_fonts_are_checked_is_quiet(screen: tk.Tk, many: list[str]) -> None:
    assert ask(screen, FontDialog(screen), lambda window: (window.monospace.toggle(), window.cancel())) is None
    count = len(many)
    screen.update()
    assert len(many) == count


def test_style_size_and_effects_make_the_tuple(screen: tk.Tk) -> None:
    def act(window: Any) -> None:
        assert window.value()[1:] == (13, "bold", "underline")
        key(window.styles.rows, "End")
        key(window.strikeout, "space")
        key(window.sizes.rows, "End")
        assert window.size_field.variable.get() == "72"
        write(window.size_field, "0")
        window.accept()
        assert look_alive(window) and window.size_field.invalid
        write(window.size_field, "24")
        assert window.sizes.rows.chosen == [choosers.SIZES.index(24)]
        key(window.size_field.entry, "Up")
        assert window.sizes.rows.chosen == []
        settle(window, lambda: window._drawing is None)
        drawn = tkfont.Font(window, font=window.sample.cget("font")).actual()
        assert (drawn["size"], drawn["weight"], drawn["slant"], drawn["overstrike"], drawn["underline"]) == (25, "bold", "italic", 1, 1)
        window.accept()

    found = ask(screen, FontDialog(screen, initialfont=("Helvetica", 13, "bold", "underline")), act)
    assert found[1:] == (25, "bold", "italic", "overstrike", "underline")
    tk.Label(screen, font=found).pack()


def test_a_size_in_pixels_becomes_points(screen: tk.Tk) -> None:
    screen.tk.call("tk", "scaling", 2.0)
    assert ask(screen, FontDialog(screen, initialfont=("Helvetica", -32)), lambda window: window.accept())[1] == 16


def test_a_double_click_accepts_a_family(screen: tk.Tk, many: list[str]) -> None:
    def act(window: Any) -> None:
        rows = window.list.rows
        for _click in range(2):
            rows.event_generate("<ButtonPress-1>", x=20, y=rows.row_height * 2 + 5)
            if look_alive(rows):
                rows.event_generate("<ButtonRelease-1>", x=20, y=rows.row_height * 2 + 5)

    assert ask(screen, FontDialog(screen), act)[0] == "Face 0002"  # type: ignore[index]


def test_the_font_dialog_follows_the_theme(screen: tk.Tk, many: list[str]) -> None:
    attached = theme.attach(screen, {"mode": "light"})

    def act(window: Any) -> None:
        attached.set_mode("dark")
        window.update()
        window.update()
        assert str(window.sample.cget("background")) == attached.palette("dark")["surface"]
        assert str(window.sample.cget("foreground")) == attached.palette("dark")["text"]
        window.cancel()

    assert ask(screen, FontDialog(screen), act) is None


@pytest.mark.parametrize(("height", "count"), [(1000, 8), (500, 3)])
def test_the_font_dialog_fits_a_low_screen(screen: tk.Tk, many: list[str], monkeypatch: pytest.MonkeyPatch, height: int, count: int) -> None:
    monkeypatch.setattr(choosers._FontWindow, "winfo_screenheight", lambda _self: height)

    def act(window: Any) -> None:
        assert window.winfo_reqheight() <= height - 30, "the buttons have to be on the screen"
        assert count <= window.list.rows.winfo_height() // window.list.rows.row_height <= max(count, 6)
        assert window.list.winfo_y() - window.search.winfo_y() - window.search.winfo_height() < 12
        window.cancel()

    ask(screen, FontDialog(screen), act)
