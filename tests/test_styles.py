"""The styles of the theme: the modern one, Windows 95 and BeOS. Boxes get edges of two tones, and the colours go with them."""

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

import pytest

from tkraft import fields, look, paint, press, theme

GREY, FACE = (192, 192, 192), (255, 255, 255)
WHITE, BLACK, LIGHT, DARK = (255, 255, 255), (0, 0, 0), (223, 223, 223), (128, 128, 128)


def pixels(root: tk.Tk, data: bytes) -> Any:
    """``at(x, y)`` gives the colour of a pixel of the PNG, or None where it is clear."""
    image = tk.PhotoImage(master=root, data=data, format="png")

    def at(x: int, y: int) -> tuple[int, int, int] | None:
        x, y = x % image.width(), y % image.height()
        return None if image.transparency_get(x, y) else tuple(image.get(x, y))

    return at


def test_the_modern_style_draws_what_it_drew_before_whatever_a_box_says_it_is() -> None:
    plain = paint.box_png(40, 20, 8, (255, 0, 0), (0, 0, 255), 1, 6)
    assert all(paint.box_png(40, 20, 8, (255, 0, 0), (0, 0, 255), 1, 6, relief=relief) == plain for relief in paint.RELIEFS)


def test_a_raised_box_of_windows_95_is_lit_from_the_upper_left_with_square_corners(tk_root: tk.Tk) -> None:
    at = pixels(tk_root, paint.box_png(30, 20, 8, GREY, relief="raised", shape=paint.WIN95))
    assert at(0, 0) == WHITE and at(15, 0) == WHITE and at(0, 10) == WHITE, "the corner is square and the outer line is white"
    assert at(1, 1) == LIGHT and at(15, 1) == LIGHT
    assert at(-1, -1) == BLACK and at(15, -1) == BLACK and at(-1, 10) == BLACK
    assert at(-2, -2) == DARK and at(15, -2) == DARK
    assert at(-1, 0) == BLACK and at(0, -1) == BLACK, "where the two sides meet the dark one runs to the end"
    assert at(15, 10) == GREY


def test_a_sunken_and_a_pressed_box_turn_the_tones_round(tk_root: tk.Tk) -> None:
    sunken = pixels(tk_root, paint.box_png(30, 20, 8, FACE, relief="sunken", shape=paint.WIN95))
    assert (sunken(0, 0), sunken(1, 1), sunken(-2, -2), sunken(-1, -1)) == (DARK, BLACK, LIGHT, WHITE)
    pressed = pixels(tk_root, paint.box_png(30, 20, 8, GREY, relief="pressed", shape=paint.WIN95))
    assert (pressed(0, 0), pressed(1, 1), pressed(-2, -2), pressed(-1, -1)) == (BLACK, DARK, DARK, BLACK)


def test_a_border_goes_around_the_two_tones_and_a_wider_display_gets_wider_lines(tk_root: tk.Tk) -> None:
    at = pixels(tk_root, paint.box_png(30, 20, 8, GREY, (10, 20, 30), 2, relief="raised", shape=paint.WIN95))
    assert at(0, 0) == at(1, 1) == at(-1, -1) == (10, 20, 30) and at(2, 2) == WHITE and at(3, 3) == LIGHT
    wide = pixels(tk_root, paint.box_png(30, 20, 8, GREY, relief="raised", shape=paint.WIN95, unit=2))
    assert (wide(0, 0), wide(1, 1), wide(2, 2), wide(3, 3), wide(4, 4)) == (WHITE, WHITE, LIGHT, LIGHT, GREY)


def test_a_classic_box_keeps_the_room_of_its_shadow_and_draws_none(tk_root: tk.Tk) -> None:
    modern, classic = paint.box_png(30, 20, 8, GREY, shadow=8), paint.box_png(30, 20, 8, GREY, shadow=8, shape=paint.WIN95)
    old, new = tk.PhotoImage(master=tk_root, data=modern), tk.PhotoImage(master=tk_root, data=classic)
    assert (old.width(), old.height()) == (new.width(), new.height()) == (30 + 2 * paint.shadow_pad(8), 20 + 2 * paint.shadow_pad(8))
    pad = paint.shadow_pad(8)
    assert pixels(tk_root, classic)(pad + 15, pad + 22) is None and pixels(tk_root, modern)(pad + 15, pad + 22) is not None
    assert pixels(tk_root, classic)(pad, pad) == GREY, "and the corner is square"


def test_a_circle_stays_a_circle_and_beos_keeps_a_small_round_corner(tk_root: tk.Tk) -> None:
    disc = pixels(tk_root, paint.box_png(20, 20, 10, GREY, relief="raised", shape=paint.WIN95))
    assert disc(0, 0) is None and disc(10, 0) == WHITE and disc(10, -1) == BLACK and disc(10, 10) == GREY
    beos = pixels(tk_root, paint.box_png(30, 20, 8, GREY, relief="raised", shape=paint.BEOS))
    assert beos(0, 0) is None and beos(15, 0) == (200, 200, 200) and beos(15, 1) == (140, 140, 140) and beos(15, 2) == (247, 247, 247)
    assert beos(15, -1) == (231, 231, 231) and beos(15, -2) == (111, 111, 111) and beos(15, -3) == (193, 193, 193)


def test_the_face_of_a_beos_button_is_lighter_at_the_top_and_a_pressed_one_is_darker(tk_root: tk.Tk) -> None:
    panel = (216, 216, 216)
    assert paint.tint(panel, 1.147) == (184, 184, 184) and paint.tint(panel, 0.385) == (239, 239, 239) and paint.tint(panel, 1) == panel
    up = pixels(tk_root, paint.box_png(60, 24, 8, panel, relief="raised", shape=paint.BEOS))
    rows = [up(30, row)[0] for row in range(3, 21)]
    assert rows == sorted(rows, reverse=True) and panel[0] < rows[0] <= paint.tint(panel, 0.6)[0] and panel[0] <= rows[-1] < rows[0] - 8
    down = pixels(tk_root, paint.box_png(60, 24, 8, panel, relief="pressed", shape=paint.BEOS))
    assert all(down(30, row)[0] < panel[0] for row in range(3, 21)), "a held button is darker than the panel all the way"
    flat = pixels(tk_root, paint.box_png(60, 24, 8, panel, relief="raised", shape=paint.WIN95))
    assert {flat(30, row) for row in range(3, 21)} == {panel}, "Windows 95 has one grey from top to bottom"
    well = pixels(tk_root, paint.box_png(60, 24, 8, (255, 255, 255), relief="sunken", shape=paint.BEOS))
    assert {well(30, row) for row in range(3, 21)} == {(255, 255, 255)}, "a field stays white"
    assert pixels(tk_root, paint.box_png(30, 20, 8, GREY, shape=paint.BEOS))(8, 0) == GREY, "the corner is cut back to three pixels"


def test_a_check_box_of_a_classic_style_is_a_white_box_that_lies_in(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "win95"})
    at = pixels(tk_root, paint.toggle_png(tk_root, 18, 6, "check", "#ffffff", "#808080", 1, "#000000"))
    assert (at(0, 0), at(1, 1), at(17, 17), at(16, 16)) == (DARK, BLACK, WHITE, LIGHT)
    assert max(at(8, 12)) < 40 and at(3, 3) == WHITE and at(20, 9) is None, "the tick, the inside, and the room at the right"
    radio = pixels(tk_root, paint.toggle_png(tk_root, 18, 6, "radio", "#ffffff", "#808080", 1, "#000000"))
    assert radio(0, 0) is None and radio(9, 0) == DARK and radio(9, 17) == WHITE and radio(9, 9) == BLACK


def test_an_unknown_style_is_refused_by_name(tk_root: tk.Tk) -> None:
    with pytest.raises(theme.ThemeError, match="style must be one of modern, win95, beos, not 'aqua'"):
        theme.attach(tk_root, {"style": "aqua"})
    kit = theme.attach(tk_root)
    with pytest.raises(theme.ThemeError, match="not 'os2'"):
        kit.set_style("os2")
    assert kit.style == "modern"


@pytest.mark.parametrize(("style", "window", "accent"), [("win95", "#c0c0c0", "#000080"), ("beos", "#d8d8d8", "#1b528c")])
def test_a_classic_style_has_its_colours_and_one_appearance(tk_root: tk.Tk, style: str, window: str, accent: str) -> None:
    kit = theme.attach(tk_root, {"style": style, "mode": "dark", "colors": {"danger": {"light": "#123456"}}})
    assert (kit.style, kit.appearance, kit.mode) == (style, "light", "dark")
    palette = kit.palette()
    assert (palette["window"], palette["accent"], palette["danger"]) == (window, accent, "#123456"), "a colour of the program still counts"
    assert paint.shape_of(tk_root) is paint.SHAPES[style] and look.colours(tk_root)["surface"] == "#ffffff"
    assert theme.contrast_ratio(palette["accent_text"], palette["accent"]) >= 4.5 and theme.contrast_ratio(palette["text_muted"], palette["window"]) >= 4.5
    kit.colors["danger"] = theme.merged_tokens({"style": style})["colors"]["danger"]
    assert all(theme.contrast_ratio(kit.palette()[name], window) >= 4.5 for name in ("danger", "success", "warning", "text_muted")), "they are text on grey too"
    kit.set_mode("dark")
    assert kit.appearance == "light" and kit._poll_job is None


def test_a_change_of_style_repaints_what_is_open_and_comes_back_the_same(tk_root: tk.Tk) -> None:
    kit = theme.attach(tk_root, {"mode": "dark"})
    label, frame = ttk.Label(tk_root, text="Name"), tk.Frame(tk_root)
    button = press.Button(tk_root, "Save")
    for widget in (label, frame, button):
        widget.pack()
    tk_root.deiconify()
    tk_root.update()
    seen: list[str] = []
    kit.on_change(seen.append)

    def pictures() -> dict[str, Any]:
        return {name: tk_root.tk.call(kit._skin.pictures[name], "data", "-format", "png") for name in ("Plain.normal", "field.normal", "card", "check.on")}

    def reliefs() -> set[tuple[str, str]]:
        return {(key[-3], key[-2]) for key in tk_root._tkrad_paint if key[0] == "box"}

    modern = pictures()
    kit.set_style("win95")
    tk_root.update()
    assert seen == ["light"] and str(frame.cget("background")) == "#c0c0c0" and ttk.Style(tk_root).lookup("TLabel", "background") == "#c0c0c0"
    assert all(pictures()[name] != modern[name] for name in modern) and ("raised", "win95") in reliefs()
    win95 = pictures()
    kit.set_style("beos")
    tk_root.update()
    assert str(frame.cget("background")) == "#d8d8d8" and all(pictures()[name] != win95[name] for name in modern) and ("raised", "beos") in reliefs()
    kit.set_style("modern")
    tk_root.update()
    assert seen == ["light", "light", "dark"] and kit.appearance == "dark" and pictures() == modern, "the mode that was chosen counts again"


def test_a_button_is_raised_pressed_in_while_held_and_grey_whatever_its_kind(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "win95"})
    plain, main = press.Button(tk_root, "Cancel"), press.Button(tk_root, "Save", kind="accent")
    plain.pack()
    main.pack()
    tk_root.deiconify()
    tk_root.update()

    def faces() -> set[tuple[str, str, str]]:
        return {(key[4], key[5], key[-3]) for key in tk_root._tkrad_paint if key[0] == "box"}

    assert ("#c0c0c0", "", "raised") in faces() and ("#c0c0c0", "#000000", "raised") in faces(), "the main button has a dark line around it"
    assert main.face(look.colours(tk_root), "accent")[2] == "#000000"
    plain.event_generate("<Enter>")
    plain.event_generate("<ButtonPress-1>", x=5, y=5)
    tk_root.update()
    assert ("#c0c0c0", "", "pressed") in faces()
    plain.event_generate("<ButtonRelease-1>", x=5, y=5)


def test_a_field_lies_in_and_shows_a_line_only_with_the_keyboard_in_it(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "win95"})
    entry = fields.LabeledEntry(tk_root)
    entry.pack(padx=20, pady=20)
    tk_root.deiconify()
    tk_root.update()
    backing = next(child for child in entry.winfo_children() if isinstance(child, look.Backing))

    def fills() -> list[str]:
        return [str(backing.itemcget(item, "fill")) for item in backing.find_all()]

    assert fills() == ["#ffffff", "#ffffff", "#808080", "#dfdfdf", "#000000", "#ffffff"], "the tones of the edge from the outside in, then the inside"
    assert backing.find_withtag("all") and not backing.type(backing.find_all()[0]) == "image"
    entry.focus_force()
    tk_root.update()
    assert fills()[0] == "#000080", "a line in the accent colour around the edge"


def test_a_chosen_row_of_a_ttk_tree_has_the_selection_colours_of_the_style(tk_root: tk.Tk) -> None:
    kit = theme.attach(tk_root, {"mode": "light"})
    style = ttk.Style(tk_root)

    def chosen() -> tuple[str, str]:
        return str(style.lookup("Treeview", "background", ["selected"])), str(style.lookup("Treeview", "foreground", ["selected"]))

    assert chosen() == ("#e5edfd", "#161b26")
    kit.set_style("win95")
    assert chosen() == ("#000080", "#ffffff")
    kit.set_style("beos")
    assert chosen() == ("#bebebe", "#000000"), "Haiku: a grey row with black text"


def test_the_height_of_a_row_follows_the_font_and_asks_tk_for_it_once(tk_root: tk.Tk) -> None:
    font = tkfont.nametofont("TkDefaultFont", root=tk_root)
    size, asked = font.cget("size"), []
    measure = tkfont.Font.metrics

    def metrics(self: tkfont.Font, *names: Any, **options: Any) -> Any:
        asked.append(names)
        return measure(self, *names, **options)

    tkfont.Font.metrics = metrics  # type: ignore[method-assign]
    try:
        font.configure(size=30)
        tall = [look.row_height(tk_root) for _ in range(20)]
        assert len(asked) == 1, "Tk may open the font from the disk for every question"
        font.configure(size=60)
        assert look.row_height(tk_root) > tall[0] == tall[-1] and len(asked) == 2, "another size is another height"
    finally:
        tkfont.Font.metrics = measure  # type: ignore[method-assign]
        font.configure(size=size)
