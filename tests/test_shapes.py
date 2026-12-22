"""Shape and Separator draw the right things, at the right size, in the theme's colours."""

from __future__ import annotations

import tkinter as tk

import pytest

from tkraft import look
from tkraft.shapes import Separator, Shape, ellipse_png


def _shown(root: tk.Tk, widget: tk.Misc, width: int, height: int) -> None:
    root.deiconify()
    widget.place(x=0, y=0, width=width, height=height)
    root.update()


def _kinds(shape: tk.Canvas) -> list[str]:
    return [shape.type(item) for item in shape.find_withtag("shape")]


@pytest.mark.parametrize(("name", "item"), [("rectangle", "rectangle"), ("ellipse", "image"), ("rounded", "image"), ("line", "image")])
def test_each_shape_draws_its_item_inside_the_box(tk_root: tk.Tk, name: str, item: str) -> None:
    shape = Shape(tk_root, shape=name, fill="#336699", outline="#112233", outline_width=2)
    _shown(tk_root, shape, 100, 60)
    assert _kinds(shape) == [item]
    left, top, right, bottom = shape.bbox("shape")
    slack = 2  # Tk's bounding box adds the stroke width
    assert -slack <= left and -slack <= top and right <= 100 + slack and bottom <= 60 + slack, "nothing is drawn outside the control"
    assert right - left >= 90 and bottom - top >= 50


def test_the_drawing_follows_the_size_of_the_control(tk_root: tk.Tk) -> None:
    shape = Shape(tk_root, shape="ellipse", fill="red")
    _shown(tk_root, shape, 100, 60)
    _shown(tk_root, shape, 40, 40)
    left, top, right, bottom = shape.bbox("shape")
    assert right <= 41 and bottom <= 41 and right - left >= 30


def test_an_arrow_puts_a_head_on_the_line(tk_root: tk.Tk) -> None:
    shape = Shape(tk_root, shape="line", arrow="last", outline_width=3)
    _shown(tk_root, shape, 80, 50)

    def heads() -> list[tuple[float, float]]:
        return [points[1] for points, _thick, _colour in shape._line(80, 50, "#000000")[1:]]

    assert [x > 70 for x, _y in heads()] == [True]
    shape.configure_shape(arrow="both")
    assert [x > 70 for x, _y in heads()] == [False, True]
    shape.configure_shape(arrow="")
    assert heads() == []


def test_a_theme_token_is_replaced_by_its_colour_and_other_colours_pass_through(tk_root: tk.Tk) -> None:
    shape = Shape(tk_root, shape="rectangle", fill="accent", outline="#010203")
    _shown(tk_root, shape, 50, 50)
    item = shape.find_withtag("shape")[0]
    assert shape.itemcget(item, "fill") == look.colours(shape)["accent"]
    assert shape.itemcget(item, "outline") == "#010203"


def test_no_fill_and_no_outline_leave_nothing_to_see_but_still_exist(tk_root: tk.Tk) -> None:
    shape = Shape(tk_root, shape="rectangle", fill="", outline="", outline_width=0)
    _shown(tk_root, shape, 50, 50)
    item = shape.find_withtag("shape")[0]
    assert shape.itemcget(item, "fill") == "" and shape.itemcget(item, "outline") == ""


def test_bad_arguments_are_named(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="unknown shape 'star'"):
        Shape(tk_root, shape="star")
    with pytest.raises(ValueError, match="unknown arrow"):
        Shape(tk_root, arrow="sideways")
    with pytest.raises(ValueError, match="cannot be negative"):
        Shape(tk_root, radius=-1)
    with pytest.raises(ValueError, match="cannot change 'colour'"):
        Shape(tk_root).configure_shape(colour="red")


def test_an_ellipse_is_filled_to_its_edge_and_clear_in_the_corners(tk_root: tk.Tk) -> None:
    image = tk.PhotoImage(master=tk_root, data=ellipse_png(61, 40, (255, 0, 0), (0, 0, 255), 3), format="png")
    assert image.width() == 61 and image.height() == 40
    assert image.get(30, 20) == (255, 0, 0) and image.get(1, 20) == (0, 0, 255) and image.get(30, 1) == (0, 0, 255)
    assert image.transparency_get(0, 0) and image.transparency_get(60, 39)
    hollow = tk.PhotoImage(master=tk_root, data=ellipse_png(61, 40, None, (0, 0, 255), 3), format="png")
    assert hollow.transparency_get(30, 20) and not hollow.transparency_get(1, 20)


def test_a_horizontal_and_a_vertical_separator_are_one_line_across_the_whole_control(tk_root: tk.Tk) -> None:
    horizontal = Separator(tk_root, colour="#ff0000", thickness=2)
    _shown(tk_root, horizontal, 120, 9)
    left, top, right, bottom = horizontal.bbox("rule")
    assert left <= 0 and right >= 120 and bottom - top <= 4
    vertical = Separator(tk_root, orient="vertical", colour="#ff0000")
    _shown(tk_root, vertical, 9, 80)
    left, top, right, bottom = vertical.bbox("rule")
    assert top <= 0 and bottom >= 80 and right - left <= 3


def test_a_separator_refuses_a_bad_orientation_and_thickness(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="unknown orient 'diagonal'"):
        Separator(tk_root, orient="diagonal")
    with pytest.raises(ValueError, match="at least 1"):
        Separator(tk_root, thickness=0)


def test_a_theme_binding_can_set_the_colours_with_configure(tk_root: tk.Tk) -> None:
    shape = Shape(tk_root, shape="rectangle", fill="#111111", outline="#222222")
    _shown(tk_root, shape, 50, 50)
    shape.configure(fill="#abcdef", outline="#fedcba")
    item = shape.find_withtag("shape")[0]
    assert shape.itemcget(item, "fill") == "#abcdef" and shape.itemcget(item, "outline") == "#fedcba"
    shape.configure(width=77)
    assert int(shape.cget("width")) == 77, "ordinary Canvas options still work"
    rule = Separator(tk_root, colour="#111111")
    _shown(tk_root, rule, 80, 8)
    rule.configure(colour="#123456")
    assert rule.itemcget(rule.find_withtag("rule")[0], "fill") == "#123456"
