"""The smooth shapes: edges, corners, shadows, and that a repeated shape costs nothing."""

from __future__ import annotations

import struct
import tkinter as tk
import zlib
from tkinter import ttk

import pytest

from tkraft import buttons, paint, theme


class Pixels:
    """A PNG of ``paint`` read back; Tk 8.6 cannot tell how transparent a pixel is."""

    def __init__(self, data: bytes) -> None:
        self.wide, self.high = struct.unpack(">II", data[16:24])
        length = struct.unpack(">I", data[33:37])[0]
        self.raw = zlib.decompress(data[41:41 + length])

    def width(self) -> int:
        return self.wide

    def height(self) -> int:
        return self.high

    def rgba(self, x: int, y: int) -> tuple[int, ...]:
        at = y * (self.wide * 4 + 1) + 1 + x * 4
        return tuple(self.raw[at:at + 4])


def alpha(image: Pixels, x: int, y: int) -> int:
    return image.rgba(x, y)[3]


@pytest.fixture
def pixels(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shapes come back as pixels instead of Tk images."""
    monkeypatch.setattr(paint, "_cached", lambda _widget, _key, build: Pixels(build()))


def test_a_box_is_solid_inside_clear_in_the_corner_and_soft_on_the_curve(tk_root: tk.Tk, pixels: None) -> None:
    image = paint.box(tk_root, 60, 40, 10, "#2563eb")
    assert (image.width(), image.height()) == (60, 40)
    assert image.rgba(30, 20) == (0x25, 0x63, 0xEB, 255)
    assert [alpha(image, x, y) for x, y in ((0, 0), (59, 0), (0, 39), (59, 39))] == [0, 0, 0, 0]
    assert any(0 < alpha(image, x, 0) < 255 for x in range(12))


def test_a_box_of_any_size_is_drawn_to_its_edges(tk_root: tk.Tk, pixels: None) -> None:
    for width, height in ((1, 1), (2, 3), (5, 40), (41, 7), (300, 2)):
        image = paint.box(tk_root, width, height, 8, "#ff0000", "#0000ff", 1)
        assert (image.width(), image.height()) == (width, height)
        assert alpha(image, width // 2, height // 2) > 0


def test_only_the_chosen_corners_are_round(tk_root: tk.Tk, pixels: None) -> None:
    expected = {"left": (0, 255, 0, 255), "right": (255, 0, 255, 0), "top": (0, 0, 255, 255), "bottom": (255, 255, 0, 0)}
    for corners, shown in expected.items():
        image = paint.box(tk_root, 40, 30, 8, "#ff0000", corners=corners)
        assert tuple(alpha(image, x, y) for x, y in ((0, 0), (39, 0), (0, 29), (39, 29))) == shown, corners


def test_a_shadow_falls_downwards_and_fades_out(tk_root: tk.Tk, pixels: None) -> None:
    image, pad = paint.box(tk_root, 80, 60, 8, "#ffffff", shadow=12), paint.shadow_pad(12)
    assert image.width() == 80 + 2 * pad and image.height() == 60 + 2 * pad
    middle = image.width() // 2
    below, above = alpha(image, middle, pad + 62), alpha(image, middle, pad - 3)
    assert below > above > 0
    assert alpha(image, middle, image.height() - 1) <= 3


def test_an_arc_covers_its_sweep_only(tk_root: tk.Tk, pixels: None) -> None:
    image = paint.ring(tk_root, 60, 8, start=0, sweep=90, fill="#ff0000")
    assert alpha(image, 48, 12) == 255  # up and to the right
    assert alpha(image, 12, 48) == 0 and alpha(image, 30, 30) == 0


def test_the_same_shape_is_the_same_image_and_the_store_is_limited(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    assert paint.box(tk_root, 33, 21, 5, "#123456") is paint.box(tk_root, 33, 21, 5, "#123456")
    monkeypatch.setattr(paint, "KEEP", 20)
    for width in range(1, 60):
        paint.box(tk_root, width, 9, 2, "#123456")
    paint_store = tk_root._tkrad_paint
    for width in range(1, 60):
        paint.box(tk_root, width, 8, 2, "#123456")
    assert ("box", 59, 8, 2, "#123456", "", 1, 0, 0.16, "all", "", "modern", 1) in paint_store


@pytest.mark.parametrize("name", ["TButton", "Accent.TButton", "TEntry", "TCombobox", "TCheckbutton", "Horizontal.TScale", "TNotebook.Tab"])
def test_a_theme_switch_repaints_the_ttk_pictures_in_place(tk_root: tk.Tk, name: str) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    pictures = dict(attached._skin.pictures)
    before = {key: image.tk.call(image, "data") for key, image in pictures.items() if key in ("field.normal", "Plain.normal", "card")}
    attached.set_mode("dark")
    assert attached._skin.pictures == pictures
    assert all(pictures[key].tk.call(pictures[key], "data") != data for key, data in before.items())
    assert attached._skin.style.layout(name)


@pytest.mark.parametrize(("style", "token"), [("TFrame", "window"), ("Surface.TFrame", "surface"), ("Card.TFrame", "surface"), ("Panel.TFrame", "surface")])
def test_a_control_shows_the_colour_of_the_ttk_frame_it_stands_on(tk_root: tk.Tk, style: str, token: str) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    switch = buttons.Switch(ttk.Frame(tk_root, style=style), text="on")
    for mode in ("light", "dark"):
        attached.set_mode(mode)
        switch.redraw()
        assert switch.cget("background") == attached.colour(token)


def test_disabled_labels_of_a_card_keep_the_colour_of_the_card(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    for name in ("Title", "Muted", "Surface", "Caption"):
        assert attached._skin.style.lookup(f"{name}.TLabel", "background", ["disabled"]) == attached.colour("surface")


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("kind", ["Accent", "Danger"])
def test_the_text_of_a_filled_button_is_readable(tk_root: tk.Tk, mode: str, kind: str) -> None:
    attached = theme.attach(tk_root, {"mode": mode})
    text = attached._skin.style.lookup(f"{kind}.TButton", "foreground")
    assert theme.contrast_ratio(text, attached.colour(kind.lower())) >= 4.5


def test_closing_the_application_leaves_no_job_of_a_control_behind(capfd: pytest.CaptureFixture[str]) -> None:
    root = tk.Tk()
    other = tk.Tk()
    buttons.Switch(root, text="x").pack()
    root.update()
    root.destroy()
    other.update()  # runs what the closed application left in the queue
    other.destroy()
    assert capfd.readouterr().err == ""
