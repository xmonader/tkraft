"""High contrast: the palettes, a program's own colours, switching at run time and what the widgets draw."""

import tkinter as tk
from collections.abc import Iterator
from tkinter import ttk

import pytest

from tkraft import buttons, indicators, listview, look, navigation, paint, theme
from tkraft.theme import ThemeError, contrast_ratio

GROUNDS = ("window", "surface", "surface_alt", "hover", "accent_soft")
KINDS = ("accent", "danger", "success", "warning")
APPEARANCES = ("light", "dark")


@pytest.fixture(autouse=True)
def fixed_scale(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("TKRAFT_SCALE", "1")
    probe = tk.Tk()
    original = probe.tk.call("tk", "scaling")
    probe.destroy()
    yield
    probe = tk.Tk()
    probe.tk.call("tk", "scaling", original)
    probe.destroy()


def high(root: tk.Tk, appearance: str = "light", **config: object) -> theme.Theme:
    return theme.attach(root, {"mode": appearance, "contrast": "high", **config})


def check(palette: dict[str, str]) -> None:
    for ground in GROUNDS:
        for name in ("text", "text_muted", *KINDS):
            assert contrast_ratio(palette[name], palette[ground]) >= 7, (name, ground, palette[name], palette[ground])
        assert contrast_ratio(palette["text_disabled"], palette[ground]) >= 3, ground
        assert contrast_ratio(palette["border"], palette[ground]) >= 3, ground
    for fill in ("accent", "accent_hover", "danger"):
        assert contrast_ratio(palette["accent_text"], palette[fill]) >= 7, fill
    for ground in ("window", "surface"):
        assert contrast_ratio(palette["hover"], palette[ground]) >= 1.3, "a hovered row cannot be told apart"
        assert contrast_ratio(palette["accent"], palette[ground]) >= 7, "a chosen row cannot be told apart"
    assert contrast_ratio(palette["accent"], palette["hover"]) >= 3


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_the_built_in_palettes_reach_the_ratios(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    check(app.palette())
    assert app.palette() == theme.HIGH_COLORS[appearance]


@pytest.mark.parametrize("accent", ["#7dd3fc", "#777777", "yellow", "#000000", "#ffffff", "#f0f"])
def test_a_programs_own_accent_is_shifted_until_it_reads(tk_root: tk.Tk, accent: str) -> None:
    app = high(tk_root, colors={"accent": {"light": accent}, "danger": {"light": "#ff9999"}})
    for appearance in APPEARANCES:
        app.set_mode(appearance)
        check(app.palette())


def test_an_accent_that_already_reads_is_kept(tk_root: tk.Tk) -> None:
    app = high(tk_root, colors={"accent": {"light": "#052e16", "dark": "#86efac"}})
    assert app.colour("accent") == "#052e16"
    app.set_mode("dark")
    assert app.colour("accent") == "#86efac"


def test_a_programs_grounds_rest_and_its_own_tokens_stay(tk_root: tk.Tk) -> None:
    colors = {"window": {"light": "#888888"}, "text": {"light": "#999999"}, "brand": {"light": "#abcdef"}}
    app = high(tk_root, colors=colors)
    check(app.palette())
    assert app.colour("brand") == "#abcdef"
    app.set_contrast("normal")
    assert (app.colour("window"), app.colour("text")) == ("#888888", "#999999")


def test_mode_and_appearance_mean_what_they_did(tk_root: tk.Tk) -> None:
    app = high(tk_root, "dark")
    assert (app.mode, app.appearance, app.contrast, app.style) == ("dark", "dark", "high", "modern")
    seen: list[str] = []
    app.on_change(seen.append)
    app.set_contrast("normal")
    app.set_contrast("high")
    app.set_contrast("high")  # no change, no call
    app.toggle()
    assert seen == ["dark", "dark", "light"]
    assert (app.mode, app.contrast) == ("light", "high")


def test_switching_repaints_widgets_and_switching_back_restores_them(tk_root: tk.Tk) -> None:
    app = theme.attach(tk_root, {"mode": "light"})
    label, entry = tk.Label(tk_root, text="a"), tk.Entry(tk_root)
    label.pack()
    entry.pack()
    before = (label.cget("foreground"), entry.cget("background"), entry.cget("highlightbackground"), str(entry.cget("highlightthickness")))
    app.set_contrast("high")
    assert label.cget("foreground") == "#000000"
    assert entry.cget("highlightbackground") == "#000000"
    assert int(str(entry.cget("highlightthickness"))) == 3
    assert str(tk.Entry(tk_root).cget("highlightthickness")) == "3"
    app.set_contrast("normal")
    assert (label.cget("foreground"), entry.cget("background"), entry.cget("highlightbackground"), str(entry.cget("highlightthickness"))) == before


def test_the_classic_styles_have_one_appearance_and_one_contrast(tk_root: tk.Tk) -> None:
    app = high(tk_root, style="win95")
    assert app.palette() == {**theme.WIN95}
    assert app.contrast == "high"
    app.set_style("modern")
    check(app.palette())
    app.set_style("beos")
    assert app.palette() == {**theme.BEOS}


def test_a_bad_contrast_names_the_value(tk_root: tk.Tk) -> None:
    with pytest.raises(ThemeError, match="contrast.*'max'"):
        theme.attach(tk_root, {"contrast": "max"})
    app = theme.attach(tk_root, {"mode": "light"})
    with pytest.raises(ThemeError, match="None"):
        app.set_contrast(None)  # type: ignore[arg-type]


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_focus_has_a_thicker_line_and_a_chosen_row_is_filled(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    palette = look.colours(tk_root)
    colour, width = look.field_edge(tk_root, palette, focused=True)
    assert width == 3 and contrast_ratio(colour, palette["surface"]) >= 3
    assert look.field_edge(tk_root, palette)[1] == 1
    for focused in (True, False):
        fill, ink = look.chosen(tk_root, palette, focused)
        assert contrast_ratio(fill, palette["surface"]) >= 3
        assert contrast_ratio(ink, fill) >= 7
    style = look.tree_style(tk_root, palette)
    mapped = ttk.Style(tk_root)
    chosen = [value for *state, value in mapped.map(style, "background") if [str(part) for part in state] == ["selected"]]
    assert [str(value) for value in chosen] == [palette["accent"]]
    app.set_contrast("normal")
    assert look.field_edge(tk_root, look.colours(tk_root), focused=True)[1] == 2
    assert look.chosen(tk_root, look.colours(tk_root))[0] == app.colour("accent_soft")


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_a_button_draws_a_thicker_focus_ring(tk_root: tk.Tk, appearance: str, monkeypatch: pytest.MonkeyPatch) -> None:
    high(tk_root, appearance)
    seen: list[tuple[str, float]] = []
    real = paint.box

    def box(widget: tk.Misc, width: int, height: int, radius: float = 0, fill: str = "", border: str = "", border_width: float = 1, *rest: object, **named: object) -> tk.PhotoImage:
        seen.append((border, border_width))
        return real(widget, width, height, radius, fill, border, border_width, *rest, **named)

    monkeypatch.setattr(paint, "box", box)
    tk_root.deiconify()
    toggle = buttons.Switch(tk_root, text="Dark")
    toggle.pack()
    tk_root.update()
    toggle.focus_force()
    tk_root.update()
    assert (theme.get(tk_root).colour("accent"), 3) in seen  # type: ignore[union-attr]


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_the_switch_knob_stands_out_from_its_track(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    knob = app.colour("accent_text")
    for track in (app.colour("accent"), look.blend(tk_root, app.colour("border"), app.colour("text_muted"), 0.25)):
        assert contrast_ratio(knob, track) >= 3


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_fixed_colours_are_made_readable(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    surface = app.colour("surface")
    for fixed in ("#8c8c8c", "#2563eb", "#cf8e6d", "#ffd9d9"):
        assert contrast_ratio(look.legible(tk_root, fixed, [surface]), surface) >= 7
    app.set_contrast("normal")
    assert look.legible(tk_root, "#8c8c8c", [surface]) == "#8c8c8c"


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_chosen_entries_of_drawn_lists_are_filled(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    tk_root.deiconify()
    side = navigation.Sidebar(tk_root, [navigation.NavItem("a", "Alpha"), navigation.NavItem("b", "Beta")])
    rows = listview.ListView(tk_root, items=["one", "two"])
    side.pack(side="left", fill="y")
    rows.pack(side="left")
    side.value = "a"
    rows.select(0)
    tk_root.update()
    accent = app.colour("accent")
    assert accent in pixels(side.list), "the chosen page of the sidebar is not filled"
    assert accent in pixels(rows.canvas), "the chosen item of the list is not filled"


def pixels(canvas: tk.Canvas) -> set[str]:
    """The colours of the middle of every picture and rectangle on a canvas."""
    found: set[str] = set()
    for item in canvas.find_all():
        if canvas.type(item) == "image" and canvas.itemcget(item, "image"):
            name = canvas.itemcget(item, "image")
            wide, tall = int(canvas.tk.call("image", "width", name)), int(canvas.tk.call("image", "height", name))
            red, green, blue = canvas.tk.call(name, "get", wide // 2, tall // 2)
            found.add(f"#{red:02x}{green:02x}{blue:02x}")
        elif canvas.type(item) == "rectangle":
            found.add(canvas.itemcget(item, "fill"))
    return found


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_marks_badges_and_refused_values_read(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    tk_root.deiconify()
    badge = indicators.Badge(tk_root, count=5, colour="danger")
    face = indicators.Avatar(tk_root, person="Ada Lovelace")
    badge.pack()
    face.pack()
    tk_root.update()
    for control, ground in ((badge, app.colour("danger")), (face, None)):
        ink = next(control.itemcget(item, "fill") for item in control.find_all() if control.type(item) == "text")
        behind = ground or next(colour for colour in pixels(control) if colour != control.cget("background"))
        assert contrast_ratio(ink, behind) >= 7, (control, ink, behind)


def fills(canvas: tk.Canvas, kind: str) -> list[str]:
    return [canvas.itemcget(item, "fill") for item in canvas.find_all() if canvas.type(item) == kind]


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_the_chosen_segment_of_a_group_is_filled_and_reads(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    tk_root.deiconify()
    group = buttons.ButtonGroup(tk_root, ["Day", "Week"], value="Week")
    group.pack()
    tk_root.update()
    ink = next(group.itemcget(item, "fill") for item in group.find_all() if group.type(item) == "text" and group.itemcget(item, "text") == "Week")
    assert app.colour("accent") in pixels(group) and contrast_ratio(ink, app.colour("accent")) >= 7


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_the_empty_part_of_a_track_and_a_rating_stands_apart_from_the_filled_one(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    empty = look.faint(tk_root, look.colours(tk_root), "#000000")
    for ground in (app.colour("surface"), app.colour("window")):
        assert contrast_ratio(empty, ground) >= 3
    for filled in (app.colour("accent"), app.colour("warning")):
        assert contrast_ratio(empty, filled) >= 2
    app.set_contrast("normal")
    assert look.faint(tk_root, look.colours(tk_root), "#123456") == "#123456"


def test_a_placeholder_reads_as_text(tk_root: tk.Tk) -> None:
    app = high(tk_root, "dark")
    entry = tk.Entry(tk_root)
    hint = look.Hint(entry, tk.StringVar(tk_root), "Search")
    hint.restyle(app.colour("surface"), app.colour("text_disabled"), "TkDefaultFont")
    assert str(hint.label.cget("foreground")) == app.colour("text_muted")


BAD_WHEN_HIGH = {"accent": {"light": "#0044aa", "dark": "no-such-colour"}}  # only high contrast reads both of them


def state(app: theme.Theme) -> tuple[object, ...]:
    return app.mode, app.appearance, app.contrast, app.style, app.shape, app.palette(), app._config.get("contrast"), app._config.get("style")


def test_a_bad_colour_leaves_the_theme_as_it_was_when_the_contrast_is_switched(tk_root: tk.Tk) -> None:
    app = theme.attach(tk_root, {"mode": "light", "colors": BAD_WHEN_HIGH})
    before = state(app)
    for _again in range(2):  # the second call has to say so too, and not do nothing
        with pytest.raises(ThemeError, match="no-such-colour"):
            app.set_contrast("high")
        assert state(app) == before


def test_a_bad_colour_leaves_the_theme_as_it_was_when_the_style_is_switched(tk_root: tk.Tk) -> None:
    app = theme.attach(tk_root, {"mode": "light", "style": "win95", "colors": BAD_WHEN_HIGH})
    app.set_contrast("high")  # kept for the modern style
    before = state(app)
    for _again in range(2):
        with pytest.raises(ThemeError, match="no-such-colour"):
            app.set_style("modern")
        assert state(app) == before


def test_a_detector_that_fails_leaves_the_mode_as_it_was(tk_root: tk.Tk) -> None:
    def broken() -> str:
        raise RuntimeError("no desktop")

    app = theme.Theme(tk_root, {"mode": "light"}, detector=broken)
    with pytest.raises(RuntimeError):
        app.set_mode("system")
    assert (app.mode, app.appearance) == ("light", "light")
