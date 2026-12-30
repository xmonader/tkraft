"""AspectFrame: the ratio at every size, the anchors, no resize loop and the refused values."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from tkraft import theme
from tkraft.aspectframe import AspectFrame, fit


def show(root: tk.Tk, size: tuple[int, int] = (400, 300), **options: Any) -> AspectFrame:
    root.deiconify()
    frame = AspectFrame(root, **options)
    frame.place(x=0, y=0, width=size[0], height=size[1])
    root.update()
    return frame


def placed(frame: AspectFrame) -> tuple[int, int, int, int]:
    body = frame.body
    return body.winfo_x(), body.winfo_y(), body.winfo_width(), body.winfo_height()


@pytest.mark.parametrize(("space", "ratio", "expected"), [
    ((400, 300), 2.0, (0, 50, 400, 200)),  # the width decides
    ((400, 100), 2.0, (100, 0, 200, 100)),  # the height decides
    ((300, 300), 1.0, (0, 0, 300, 300)),
    ((1, 1), 1000.0, (0, 0, 1, 1)),
    ((0, 0), 2.0, (0, 0, 1, 1)),
])
def test_the_largest_box_of_the_ratio(space: tuple[int, int], ratio: float, expected: tuple[int, int, int, int]) -> None:
    assert fit(*space, ratio) == expected


def test_the_body_keeps_the_ratio_when_the_frame_and_the_ratio_change(tk_root: tk.Tk) -> None:
    frame = show(tk_root, ratio=2.0)
    assert placed(frame) == frame.box == (0, 50, 400, 200)
    frame.place_configure(width=200, height=300)
    tk_root.update()
    assert placed(frame) == (0, 100, 200, 100)
    frame.ratio = 0.5
    tk_root.update()
    assert placed(frame) == (25, 0, 150, 300)


@pytest.mark.parametrize(("anchor", "corner"), [("nw", (0, 0)), ("n", (100, 0)), ("ne", (200, 0)), ("w", (0, 0)), ("e", (200, 0)),
                                                 ("sw", (0, 0)), ("s", (100, 0)), ("se", (200, 0)), ("center", (100, 0))])
def test_the_anchor_says_where_the_body_stands(tk_root: tk.Tk, anchor: str, corner: tuple[int, int]) -> None:
    frame = show(tk_root, (300, 100), ratio=1.0, anchor=anchor)
    assert placed(frame) == (*corner, 100, 100)
    frame.place_configure(width=100, height=300)
    tk_root.update()
    down = {"n": 0, "s": 200}.get(anchor[0], 100)
    assert placed(frame) == (0, down, 100, 100)


def test_what_is_in_the_body_does_not_resize_the_frame_and_nothing_loops(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    frame = AspectFrame(tk_root, ratio=2.0, width=200)
    frame.pack()
    tk_root.update()
    assert (frame.winfo_width(), frame.winfo_height()) == (200, 100)
    tk_root.update()
    events: list[tk.Event] = []
    frame.body.bind("<Configure>", events.append, add="+")
    big = tk.Frame(frame.body, width=900, height=900)
    big.pack()
    for _ in range(5):
        tk_root.update()
    assert (frame.winfo_width(), frame.winfo_height()) == (200, 100)
    assert len(events) <= 1 and all((event.width, event.height) == (200, 100) for event in events)
    assert placed(frame) == (0, 0, 200, 100)
    tk.Frame(frame, width=600, height=600).pack()  # put beside the body by mistake: the frame keeps its size
    tk_root.update()
    assert (frame.winfo_width(), frame.winfo_height()) == (200, 100)


def test_the_border_is_left_out_of_the_room(tk_root: tk.Tk) -> None:
    frame = show(tk_root, (220, 120), ratio=2.0, borderwidth=10, relief="solid")
    assert frame.box == (0, 0, 200, 100) and frame.body.winfo_width() == 200


@pytest.mark.parametrize("ratio", [0, -1, None, "16:9", True, float("nan"), float("inf"), 1e9, 1e-9])
def test_refused_ratios(tk_root: tk.Tk, ratio: Any) -> None:
    with pytest.raises(ValueError, match="ratio"):
        AspectFrame(tk_root, ratio=ratio)


def test_refused_anchor_and_a_failed_change_keeps_the_old_value(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="anchor"):
        AspectFrame(tk_root, anchor="middle")
    frame = show(tk_root, ratio=2.0)
    with pytest.raises(ValueError, match="ratio"):
        frame.ratio = 0
    with pytest.raises(ValueError, match="anchor"):
        frame.anchor = None  # type: ignore[assignment]
    assert frame.ratio == 2.0 and frame.anchor == "center"


def test_it_follows_the_theme_and_goes_away_cleanly(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    frame = show(tk_root)
    light = frame.body.cget("background")
    attached.set_mode("dark")
    tk_root.update()
    assert frame.body.cget("background") != light
    before = len(attached._listeners)
    frame.destroy()
    tk_root.update()
    assert len(attached._listeners) == before - 1


def test_the_padding_is_left_out_of_the_room(tk_root: tk.Tk) -> None:
    frame = show(tk_root, ratio=1, padx=20, pady=5, borderwidth=3)
    left, top, width, height = placed(frame)
    assert width == height == min(400 - 2 * 23, 300 - 2 * 8)
    assert left >= 23 and left + width <= 400 - 23 and top >= 8 and top + height <= 300 - 8
