"""The input controls in the two classic styles: what stands out is a grey button, what holds a value lies in, and a
chosen thing is told by a dark mark or by the selection colour, not by a tint."""

import tkinter as tk
from typing import Any

import pytest

from tkraft import (
    buttons,
    fieldbox,
    fields,
    filedrop,
    look,
    paint,
    pickers,
    press,
    search,
    slider,
    sliders,
    theme,
    toggles,
)

STYLES = ("win95", "beos")
Box = tuple[str, str, str]


def attach(root: tk.Tk, style: str) -> dict[str, str]:
    """The style on a window that shows, and its colours."""
    theme.attach(root, {"style": style})
    root.deiconify()
    return look.colours(root)


def show(control: Any, **pack: Any) -> Any:
    control.pack(padx=20, pady=10, **pack)
    control.update()
    return control


def keys(root: tk.Tk, draw: Any) -> list[tuple[Any, ...]]:
    """The pictures that ``draw()`` asks ``paint`` for."""
    root.update()
    root.__dict__.setdefault("_tkrad_paint", {}).clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    draw()
    root.update()
    return list(root.__dict__["_tkrad_paint"])


def boxes(root: tk.Tk, control: Any) -> set[Box]:
    """The fill, the outline and the relief of every box a control draws now."""
    return {(key[4], key[5], key[-3]) for key in keys(root, control.redraw) if key[0] == "box"}


def inks(root: tk.Tk, control: Any) -> set[str]:
    """The colours of the lines (a tick, a dash) a control draws now."""
    return {line[2] for key in keys(root, control.redraw) if key[0] == "strokes" for line in key[3]}


def readable(ink: str, back: str) -> bool:
    return theme.contrast_ratio(ink, back) >= 4.5


@pytest.mark.parametrize("style", STYLES)
def test_a_check_box_is_a_white_box_that_lies_in_with_a_dark_tick(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    box, off = show(toggles.Checkbox(tk_root, "Newsletter", checked=True)), show(toggles.Checkbox(tk_root, "Off", checked=True, state="disabled"))
    assert boxes(tk_root, box) == {(p["surface"], "", "sunken")}, "no fill in the accent colour"
    mark = look.style_colour(tk_root, "mark", p["text"])
    assert mark == {"win95": "#000000", "beos": "#1b528c"}[style] and inks(tk_root, box) == {mark} and readable(mark, p["surface"])
    box.event_generate("<Enter>")
    assert boxes(tk_root, box) == {(p["surface"], "", "sunken")}, "nothing lights up under the pointer"
    box.event_generate("<ButtonPress-1>", x=8, y=8)
    assert boxes(tk_root, box) == {(p["window"], "", "sunken")}, "grey while it is held"
    box.event_generate("<ButtonRelease-1>", x=8, y=8)
    assert box.value is False and inks(tk_root, box) == set(), "the click took the tick away"
    assert boxes(tk_root, off) == {(p["surface_alt"], "", "sunken")} and inks(tk_root, off) == {p["text_disabled"]}


@pytest.mark.parametrize("style", STYLES)
def test_a_radio_button_is_a_circle_that_lies_in_with_a_dark_dot(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    plan = tk.StringVar(tk_root, value="team")
    free, team = show(toggles.Radio(tk_root, "Free", "free", plan)), show(toggles.Radio(tk_root, "Team", "team", plan))
    side = team.px(toggles.BOX)
    drawn = [key for key in keys(tk_root, team.redraw) if key[0] == "box"]
    well = next(key for key in drawn if key[-3] == "sunken")
    assert (well[1], well[2], well[3], well[4]) == (side, side, side / 2, p["surface"]), "a circle stays a circle"
    assert any(key[4] == look.style_colour(tk_root, "mark", p["text"]) and key[1] < side for key in drawn), "the dot"
    assert not any(key[4] == p["text"] for key in keys(tk_root, free.redraw) if key[0] == "box")
    assert style == "beos" or p["accent"] not in {key[4] for key in drawn}, "the dark blue of BeOS is the mark itself"


@pytest.mark.parametrize("style", STYLES)
def test_a_switch_is_a_track_that_lies_in_with_a_raised_handle_at_one_end(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    switch = show(buttons.Switch(tk_root, False, "Wi-Fi", animated=False))

    def handle() -> float:
        switch.redraw()
        return float(switch.coords(switch.find_all()[1])[0])

    assert boxes(tk_root, switch) == {(p["surface"], "", "sunken"), (p["window"], "", "raised")}
    left = handle()
    switch.value = True
    assert boxes(tk_root, switch) == {(p["accent"], "", "sunken"), (p["window"], "", "raised")}, "on: the track takes the selection colour"
    assert handle() > left + switch.px(10), "and the handle sits at the right"
    switch.configure(state="disabled")
    assert (p["window"], "", "raised") in boxes(tk_root, switch) and p["accent"] not in {fill for fill, _line, _relief in boxes(tk_root, switch)}


@pytest.mark.parametrize("style", STYLES)
def test_the_chosen_button_of_a_group_lies_in_and_the_others_stand_out(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    group = show(buttons.ButtonGroup(tk_root, ["Day", "Week", "Month"], value="Week"))

    def reliefs() -> list[str]:
        group.redraw()
        pictures = {str(image): key[-3] for key, (image, _pixels) in tk_root.__dict__["_tkrad_paint"].items() if key[0] == "box"}
        return [pictures[group.itemcget(item, "image")] for item in group.find_all() if group.type(item) == "image"]

    assert reliefs() == ["raised", "sunken", "raised"]
    assert boxes(tk_root, group) == {(p["window"], "", "raised"), (p["surface_alt"], "", "sunken")}, "no trough and no tint"
    group.event_generate("<Motion>", x=5, y=5)
    assert boxes(tk_root, group) == {(p["window"], "", "raised"), (p["surface_alt"], "", "sunken")}, "nothing lights up under the pointer"
    group.value = "Month"
    assert reliefs() == ["raised", "raised", "sunken"]
    texts = {group.itemcget(item, "fill") for item in group.find_all() if group.type(item) == "text"}
    assert texts == {p["text"]} and readable(p["text"], p["surface_alt"]) and readable(p["text"], p["window"])
    several = show(buttons.ButtonGroup(tk_root, ["Bold", "Italic"], mode="multi"))
    several.value = ["Bold", "Italic"]
    assert boxes(tk_root, several) == {(p["surface_alt"], "", "sunken")}, "in a group of several the chosen ones lie in too"


@pytest.mark.parametrize("style", STYLES)
def test_a_split_button_is_two_grey_buttons_and_the_held_one_is_pressed_in(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    split = show(buttons.SplitButton(tk_root, "Save", ["Save as"]))
    assert boxes(tk_root, split) == {(p["window"], "", "raised")}
    assert [split.type(item) for item in split.find_all()].count("line") == 0, "the two edges part them, not a line"
    split.event_generate("<ButtonPress-1>", x=10, y=10)
    assert boxes(tk_root, split) == {(p["window"], "", "pressed"), (p["window"], "", "raised")}
    split.event_generate("<ButtonRelease-1>", x=10, y=10)
    assert boxes(tk_root, split) == {(p["window"], "", "raised")}
    split.focus_force()
    tk_root.update()
    assert (p["window"], p["text"], "raised") in boxes(tk_root, split), "a dark line marks the focus"


@pytest.mark.parametrize("style", STYLES)
def test_a_slider_is_a_groove_that_lies_in_with_a_raised_handle(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    bar = show(slider.Slider(tk_root, value=40))
    assert boxes(tk_root, bar) == {(p["surface"], "", "sunken"), (p["accent"], "", ""), (p["window"], "", "raised")}
    handle = next(key for key in keys(tk_root, bar.redraw) if key[0] == "box" and key[-3] == "raised")
    assert handle[1] < handle[2], "a bar across the groove, not a disc"
    bar.focus_force()
    tk_root.update()
    assert (p["window"], p["text"], "raised") in boxes(tk_root, bar), "a dark line marks the focus"
    upright = show(slider.Slider(tk_root, value=40, orient="vertical"))
    handle = next(key for key in keys(tk_root, upright.redraw) if key[0] == "box" and key[-3] == "raised")
    assert handle[1] > handle[2]
    pair = show(sliders.RangeSlider(tk_root, low=20, high=60))
    assert boxes(tk_root, pair) == {(p["surface"], "", "sunken"), (p["accent"], "", ""), (p["window"], "", "raised")}
    pair.configure(state="disabled")
    assert (p["surface_alt"], "", "sunken") in boxes(tk_root, pair)


@pytest.mark.parametrize("style", STYLES)
def test_a_number_stepper_is_a_field_that_lies_in_with_two_small_raised_buttons(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    stepper = show(slider.NumberStepper(tk_root, value=5))
    assert boxes(tk_root, stepper) == {(p["surface"], "", "sunken"), (p["window"], "", "raised")}, "no line around a field at rest"
    x = stepper.winfo_width() - 8
    stepper.event_generate("<Enter>")
    stepper.event_generate("<Motion>", x=x, y=10)
    stepper.event_generate("<ButtonPress-1>", x=x, y=10)
    assert (p["window"], "", "pressed") in boxes(tk_root, stepper) and stepper.value == 6
    stepper.event_generate("<ButtonRelease-1>", x=x, y=10)
    assert (p["window"], "", "pressed") not in boxes(tk_root, stepper)
    stepper.focus_force()
    tk_root.update()
    focus = {"win95": p["accent"], "beos": "#0000e5"}[style]
    assert (p["surface"], focus, "sunken") in boxes(tk_root, stepper), "the line of the focus goes around the edge"


@pytest.mark.parametrize("style", STYLES)
def test_the_knob_of_a_dial_is_a_raised_grey_disc_with_a_dark_mark(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    dial = show(sliders.Dial(tk_root, value=30))
    drawn = boxes(tk_root, dial)
    assert (p["window"], "", "raised") in drawn and (p["text"], "", "") in drawn and (p["accent"], "", "") not in drawn


@pytest.mark.parametrize("style", STYLES)
def test_an_icon_button_that_stays_down_lies_in_and_a_round_one_is_squared(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    star = show(press.IconButton(tk_root, "star", toggle=True, kind="default"))
    assert boxes(tk_root, star) == {(p["window"], "", "raised")}
    star.invoke()
    assert star.value is True and boxes(tk_root, star) == {(p["surface_alt"], "", "sunken")}
    assert readable(p["text"], p["surface_alt"])
    star.invoke()
    assert boxes(tk_root, star) == {(p["window"], "", "raised")}
    plus = show(press.IconButton(tk_root, "plus", round=True, kind="default"))
    face = next(key for key in keys(tk_root, plus.redraw) if key[0] == "box")
    assert face[1] == face[2] and face[3] < face[1] / 2 - 1, "or half of its edge would be lit and half dark"


@pytest.mark.parametrize("style", STYLES)
def test_a_file_drop_is_a_well_with_a_grey_button_and_its_files_lie_in(tk_root: tk.Tk, style: str, tmp_path: Any) -> None:
    p = attach(tk_root, style)
    drop = show(filedrop.FileDrop(tk_root), fill="x")
    assert boxes(tk_root, drop) == {(p["surface"], "", "sunken"), (p["window"], "", "raised")}
    count = len(drop.find_all())
    drop.event_generate("<Enter>")
    drop.event_generate("<Motion>", x=30, y=30)
    assert boxes(tk_root, drop) == {(p["surface"], "", "sunken"), (p["window"], "", "raised")}, "nothing lights up under the pointer"
    assert len(drop.find_all()) == count == 5, "the well, the button, its icon and two lines of text: no dashes"
    drop.event_generate("<ButtonPress-1>", x=30, y=30)
    assert (p["window"], "", "pressed") in boxes(tk_root, drop)
    drop.held = ""
    note = tmp_path / "note.txt"
    note.write_text("hello")
    drop.add([str(note)])
    assert boxes(tk_root, drop) == {(p["surface"], "", "sunken"), (p["window"], "", "raised")}, "the row of a file has no line around it"
    drop.configure(state="disabled")
    assert (p["surface_alt"], "", "sunken") in boxes(tk_root, drop)


@pytest.mark.parametrize("style", STYLES)
def test_a_tag_is_a_small_grey_button_with_dark_text(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    tags = show(search.TagInput(tk_root, ["python"]), fill="x")
    drawn = {(key[4], key[5], key[-3]) for key in keys(tk_root, tags._rebuild) if key[0] == "box"}
    assert (p["window"], "", "raised") in drawn
    chip = tags._chips[0]
    labels = [part for part in chip.winfo_children() if isinstance(part, tk.Label)]
    assert {str(label.cget("foreground")) for label in labels} == {p["text"]} and {str(label.cget("background")) for label in labels} == {p["window"]}
    assert readable(p["text"], p["window"])
    cross = labels[1]
    cross.event_generate("<Enter>")
    cross.event_generate("<Leave>")
    assert str(cross.cget("foreground")) == p["text"], "the cross goes back to the colour of the text"


@pytest.mark.parametrize("style", STYLES)
def test_the_chosen_row_of_a_list_has_the_selection_colour_and_light_text(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    rows = show(fieldbox.RowList(tk_root), fill="x")
    rows.rows = ["Paris", "Berlin", "Rome"]
    rows.chosen = [1]
    assert boxes(tk_root, rows) == {(p["accent"], "", "")}
    texts = [rows.itemcget(item, "fill") for item in rows.find_all() if rows.type(item) == "text"]
    assert texts == [p["text"], p["accent_text"], p["text"]] and readable(p["accent_text"], p["accent"])
    rows.configure(state="disabled")
    assert boxes(tk_root, rows) == {(p["surface_alt"], "", "")}


@pytest.mark.parametrize("style", STYLES)
def test_the_button_that_opens_the_panel_of_a_field_is_a_grey_one_at_its_end(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    date = show(pickers.DateField(tk_root), fill="x")
    button = date.button
    side = date.px(16) + 2 * date.px(4)
    assert button.is_button and (button.winfo_width(), button.winfo_height()) == (side, side)
    assert date.winfo_width() - (button.winfo_x() + button.winfo_width()) == date.px(5), "it stands at the end of the field"
    face = fieldbox.FieldIcon(date, "chevron_down", lambda: None, raised=True)
    face.place(x=0, y=0)
    drawn = keys(tk_root, lambda: face.paint(p["surface"], p["text"], p["text"]))
    assert [(key[1], key[4], key[-3]) for key in drawn if key[0] == "box"] == [(side, p["window"], "raised")]
    assert [key[-3] for key in keys(tk_root, lambda: face.event_generate("<Button-1>")) if key[0] == "box"] == ["pressed"]
    assert [key[-3] for key in keys(tk_root, lambda: face.event_generate("<ButtonRelease-1>")) if key[0] == "box"] == ["raised"]
    plain = fields.LabeledEntry(tk_root)
    assert not plain.clear_button.is_button, "the cross that clears a field stays an icon"


def test_the_button_of_a_field_is_an_icon_in_the_modern_style_and_moves_when_the_style_changes(tk_root: tk.Tk) -> None:
    kit = theme.attach(tk_root)
    tk_root.deiconify()
    date = show(pickers.DateField(tk_root), fill="x")
    button = date.button

    def gap() -> int:
        tk_root.update()
        return int(date.winfo_width() - (button.winfo_x() + button.winfo_width()))

    assert not button.is_button and button.winfo_width() == date.px(16) and gap() == date.px(fieldbox.EDGE)
    kit.set_style("win95")
    assert button.is_button and gap() == date.px(5)
    kit.set_style("modern")
    assert gap() == date.px(fieldbox.EDGE) and not button.is_button and button.winfo_width() == date.px(16)


@pytest.mark.parametrize("style", STYLES)
def test_the_parts_of_the_colour_panel_lie_in_and_the_hue_has_a_raised_handle(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    swatches = show(pickers._Swatches(tk_root, ["#ff0000", "#00ff00"], 200, lambda _colour, _close: None))
    assert boxes(tk_root, swatches) == {("#ff0000", "", "sunken"), ("#00ff00", "", "sunken")}
    hue = show(pickers._HueBar(tk_root, 200, 20, lambda: None))
    assert boxes(tk_root, hue) == {(p["window"], "", "raised")}
    area = show(pickers._ColourArea(tk_root, 200, 100, lambda: None))
    assert ("", "", "sunken") in boxes(tk_root, area)
    corner = paint.shape_of(tk_root).corner
    assert area._shade is not None and area._shade[0][2] == corner, "the corners of the area are cut back as those of a box"


@pytest.mark.parametrize("style", STYLES)
def test_an_empty_star_is_dark_enough_to_be_seen_on_grey(tk_root: tk.Tk, style: str) -> None:
    p = attach(tk_root, style)
    stars = show(sliders.Rating(tk_root, value=1, maximum=2))
    fills = {key[4] for key in keys(tk_root, stars.redraw) if key[0] == "polygon"}
    assert p["border"] in fills, f"the fills were {fills}"
