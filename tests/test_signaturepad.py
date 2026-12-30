"""SignaturePad: drawing, undo and clear, the strokes as data, the keys, SVG and PNG."""

from __future__ import annotations

import json
import tkinter as tk
import xml.etree.ElementTree as ET
from typing import Any

import pytest

from tkraft import theme
from tkraft.signaturepad import SignaturePad

SVG = "{http://www.w3.org/2000/svg}"


def show(root: tk.Tk, **options: Any) -> SignaturePad:
    root.deiconify()
    pad = SignaturePad(root, **options)
    pad.pack()
    root.update()
    pad.focus_force()
    root.update()
    return pad


def sign(pad: SignaturePad, *points: tuple[int, int]) -> None:
    pad.event_generate("<ButtonPress-1>", x=points[0][0], y=points[0][1])
    for x, y in points[1:]:
        pad.event_generate("<B1-Motion>", x=x, y=y, state=0x100)
    pad.event_generate("<ButtonRelease-1>", x=points[-1][0], y=points[-1][1])
    pad.update()


def key(pad: SignaturePad, *names: str) -> None:
    for name in names:
        pad.event_generate(name)
    pad.update()


def pixels(pad: SignaturePad, data: bytes) -> tk.PhotoImage:
    return tk.PhotoImage(master=pad, data=data, format="png")


def test_dragging_makes_a_stroke_and_tells(tk_root: tk.Tk) -> None:
    pad = show(tk_root)
    told: list[Any] = []
    pad.on_change = told.append
    assert pad.is_empty and pad.find_withtag("hint") and pad.value == []
    sign(pad, (10, 10), (40, 30), (80, 20))
    scale = pad._scale()
    assert pad.value == [[(round(x / scale, 1), round(y / scale, 1)) for x, y in ((10, 10), (40, 30), (80, 20))]]
    assert told == [pad.value] and not pad.find_withtag("hint") and pad.find_withtag("ink") and not pad.find_withtag("live")


def test_a_line_shows_while_the_pen_is_down(tk_root: tk.Tk) -> None:
    pad = show(tk_root)
    pad.event_generate("<ButtonPress-1>", x=10, y=10)
    pad.update()
    pad.event_generate("<B1-Motion>", x=50, y=50, state=0x100)
    assert pad.find_withtag("live") and pad.value == []
    pad.event_generate("<ButtonRelease-1>", x=50, y=50)
    assert len(pad.value) == 1


def test_points_stay_inside_the_pad_and_a_dot_is_a_stroke(tk_root: tk.Tk) -> None:
    pad = show(tk_root)
    sign(pad, (20, 20), (5000, -50))
    sign(pad, (30, 30))
    (start, end), dot = pad.value
    assert start and end[0] <= pad.winfo_width() and end[1] == 0 and len(dot) == 1


def test_undo_and_clear(tk_root: tk.Tk) -> None:
    pad = show(tk_root)
    sign(pad, (10, 10), (50, 50))
    sign(pad, (60, 10), (90, 50))
    first = pad.value[:1]
    told: list[Any] = []
    pad.on_change = told.append
    pad.undo()
    assert pad.value == first
    pad.undo()
    pad.undo()
    assert pad.value == [] and told == [first, []]
    sign(pad, (10, 10), (50, 50))
    pad.clear()
    pad.update()
    assert pad.is_empty and pad.find_withtag("hint") and not pad.find_withtag("ink")


def test_keys_undo_clear_and_draw(tk_root: tk.Tk) -> None:
    pad = show(tk_root)
    sign(pad, (10, 10), (50, 50))
    sign(pad, (60, 10), (90, 50))
    key(pad, "<BackSpace>")
    assert len(pad.value) == 1
    key(pad, "<<Undo>>")
    assert pad.value == []
    key(pad, "<Right>")
    assert pad.find_withtag("cross") and pad.value == []
    key(pad, "<space>", "<Right>", "<Right>", "<Down>")
    assert pad.value == []
    key(pad, "<space>")
    (stroke,) = pad.value
    assert len(stroke) == 4 and stroke[2][0] > stroke[0][0] and stroke[3][1] > stroke[2][1]
    key(pad, "<space>", "<Left>", "<Escape>")  # given up
    assert len(pad.value) == 1
    key(pad, "<Delete>")
    assert pad.value == []


def test_strokes_go_through_json_and_back(tk_root: tk.Tk) -> None:
    pad = show(tk_root)
    sign(pad, (10, 10), (50, 50))
    saved = json.dumps(pad.strokes)
    other = SignaturePad(tk_root)
    other.strokes = json.loads(saved)
    assert other.value == pad.value
    other.value[0].clear()  # a copy
    assert other.value == pad.value
    other.value = [[], [(1, 2)]]
    assert other.value == [[(1.0, 2.0)]]
    other.value = None
    assert other.is_empty


@pytest.mark.parametrize("bad", [
    5, "abc", [5], [[1, 2]], [[(1,)]], [[(1, "2")]], [[(True, 2)]], [[(float("nan"), 1)]], [[(1e9, 1)]],
    [[(1, 1)] * 20_001], [[]] * 2001,
])
def test_bad_strokes(tk_root: tk.Tk, bad: Any) -> None:
    pad = show(tk_root, value=[[(1, 1)]])
    with pytest.raises(ValueError, match="strokes"):
        pad.value = bad
    assert pad.value == [[(1.0, 1.0)]]


def test_svg(tk_root: tk.Tk) -> None:
    pad = show(tk_root, value=[[(10, 10), (50.5, 40)], [(70, 70)]])
    root = ET.fromstring(pad.to_svg())
    path, dot = root.findall(f"{SVG}path"), root.findall(f"{SVG}circle")
    assert path[0].get("d") == "M10 10L50.5 40" and path[0].get("stroke") == "#000000" and dot[0].get("cx") == "70"
    assert int(root.get("width", "0")) == round(pad.winfo_width() / pad._scale())
    assert 'stroke="red"' in pad.to_svg("red")
    assert ET.fromstring(SignaturePad(tk_root).to_svg()).findall(f"{SVG}path") == []
    with pytest.raises(ValueError, match="colour"):
        pad.to_svg('"/><script>')


def test_png_has_the_ink_on_a_clear_ground(tk_root: tk.Tk) -> None:
    pad = show(tk_root, value=[[(10, 20), (100, 20)]])
    data = pad.to_png(scale=2, colour="#ff0000")
    assert data.startswith(b"\x89PNG")
    picture = pixels(pad, data)
    assert picture.width() == 2 * round(pad.winfo_width() / pad._scale())
    assert picture.get(100, 40) == (255, 0, 0) and picture.transparency_get(100, 40) is False
    assert picture.transparency_get(100, 100) is True
    assert pixels(pad, SignaturePad(tk_root).to_png()).transparency_get(5, 5) is True
    for bad in (0, 11, "2", True):
        with pytest.raises(ValueError, match="scale"):
            pad.to_png(scale=bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="colour"):
        pad.to_png(colour="nothing like a colour")


def test_disabled_takes_no_ink(tk_root: tk.Tk) -> None:
    pad = show(tk_root, value=[[(1, 1), (9, 9)]], state="disabled")
    sign(pad, (20, 20), (60, 60))
    key(pad, "<Delete>", "<BackSpace>", "<space>")
    pad.clear()
    pad.undo()
    assert pad.value == [[(1.0, 1.0), (9.0, 9.0)]]


@pytest.mark.parametrize("style", ["modern", "win95", "beos"])
def test_the_ink_follows_the_theme_and_destroy_is_clean(tk_root: tk.Tk, style: str, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda *args: errors.append(args))
    look = theme.attach(tk_root, {"style": style})
    pad = show(tk_root, value=[[(10, 20), (100, 20)]])
    before = pad._shown
    look.set_mode("dark")
    look.set_contrast("high")
    tk_root.update()
    tk_root.update()
    assert style != "modern" or pad._shown != before
    pad.destroy()
    tk_root.update()
    assert errors == []
