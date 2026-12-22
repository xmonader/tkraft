"""ColorField: text, the panel with its area, hue bar and palette, looks."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Iterator

import pytest

from tkraft import theme
from tkraft.pickers import ColorField, as_colour


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    """A visible window; a test fails when a callback raised."""
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("700x600+0+0")
    tk_root.update()
    yield tk_root
    assert errors == []


def key(widget: tk.Misc, keysym: str, state: int = 0) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    widget.update()


def click(widget: tk.Misc, x: int, y: int, state: int = 0) -> None:
    widget.event_generate("<ButtonPress-1>", x=x, y=y, state=state)
    widget.event_generate("<ButtonRelease-1>", x=x, y=y, state=state)
    widget.update()



def make(screen: tk.Tk, **options: object) -> ColorField:
    field = ColorField(screen, **options)  # type: ignore[arg-type]
    field.pack(pady=10)
    screen.update()
    return field


def test_every_way_to_write_a_colour_becomes_rrggbb(screen: tk.Tk) -> None:
    for given, value in (("#2563EB", "#2563eb"), ("abc", "#aabbcc"), ("#abc", "#aabbcc"), ("red", "#ff0000"), ("", ""), (None, "")):
        assert as_colour(screen, given) == value
        assert make(screen, value=given).value == value
    for bad in ("reddish", "#12", "#gggggg", 7.5):
        with pytest.raises(ValueError, match="must be a colour like"):
            ColorField(screen, value=bad)


def test_typed_text_is_read_and_bad_text_is_marked(screen: tk.Tk) -> None:
    field = make(screen, value="#000000")
    seen: list[object] = []
    field.on_change = seen.append
    field.entry.delete(0, "end")
    field.entry.insert(0, "red")
    key(field.entry, "Return")
    assert field.value == "#ff0000" == field.text and seen == ["#ff0000"]
    picture = field._swatch_image
    assert picture is not None and tuple(picture.get(picture.width() // 2, picture.height() // 2)[:3]) == (255, 0, 0)
    field.entry.insert("end", "zz")
    key(field.entry, "Return")
    assert field.value == "#ff0000" and "Enter a colour" in field.error
    assert field.backing._look[1] == field.palette()["danger"]


def test_the_area_and_the_hue_bar_change_the_colour_with_the_mouse(screen: tk.Tk) -> None:
    field = make(screen, value="#ff0000")
    click(field.button, 4, 4)
    assert field.is_open and field._area is not None
    area, bar = field._area, field._hue
    assert area.at == (1.0, 1.0)
    click(area, 0, 0)
    assert field.value == "#ffffff" == field.text
    click(area, area.winfo_width() - 1, area.winfo_height() - 1)
    assert field.value == "#000000"
    click(area, area.winfo_width() - 1, 0)
    assert field.value == "#ff0000"
    click(bar, bar.winfo_width() // 2, 5)
    red, green, blue = (int(field.value[at:at + 2], 16) for at in (1, 3, 5))
    assert red < 10 and green > 245 and blue > 245
    assert field.is_open


def test_the_keys_work_in_every_part_of_the_panel(screen: tk.Tk) -> None:
    field = make(screen, value="#ff0000", colors=["#ff0000", "#00ff00", "#0000ff"])
    key(field.entry, "F4")
    assert field._area is not None and field._palette_grid is not None
    key(field._area, "Down", 0x1)
    assert field.value == "#e60000"
    key(field._hue, "Right", 0x1)
    assert int(field.value[3:5], 16) > 0
    key(field._palette_grid, "Right")
    key(field._palette_grid, "Return")
    assert field.value == "#00ff00" and not field.is_open


def test_a_click_in_the_palette_picks_and_the_panel_follows_the_value(screen: tk.Tk) -> None:
    field = make(screen, colors=["#ff0000", "#00ff00"])
    field.open_popup()
    screen.update()
    grid = field._palette_grid
    assert grid is not None and field._area is not None
    left, top = grid.box_of(1)
    click(grid, left + 5, top + 5)
    assert field.value == "#00ff00" == grid.selected
    assert round(field._area.hue * 360) == 120
    field.value = "#808080"  # a grey has no hue: the bar stays
    assert round(field._area.hue * 360) == 120 and field._area.at[0] == 0


def test_bad_arguments_are_refused(screen: tk.Tk) -> None:
    for colors in (["nope"], [""]):
        with pytest.raises(ValueError, match="palette entry|colors must be"):
            ColorField(screen, colors=colors)
    with pytest.raises(ValueError, match="state"):
        ColorField(screen, state="asleep")
    bare = make(screen, colors=[])
    bare.open_popup()
    assert bare._palette_grid is None


def test_a_disabled_field_does_not_open_and_disabling_closes_it(screen: tk.Tk) -> None:
    field = make(screen, value="#ff0000", state="disabled")
    click(field.swatch, 3, 3)
    click(field.button, 3, 3)
    key(field.entry, "F4")
    assert not field.is_open
    field.set_enabled(True)
    click(field.swatch, 3, 3)
    assert field.is_open
    field.set_enabled(False)
    assert not field.is_open


def test_the_theme_may_change_and_the_field_go_while_the_panel_is_open(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    field = make(screen, value="#ff0000")
    field.open_popup()
    screen.update()
    popup = field._popup
    assert popup is not None
    attached.set_mode("dark")
    screen.update()
    assert str(popup.body.cget("background")) == str(field._inside.cget("background")) == field.palette()["surface"]
    field.destroy()
    screen.update()
    assert not popup.is_open
