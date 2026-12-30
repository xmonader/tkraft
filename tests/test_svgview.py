"""SvgView: the shapes, paths, paints and text it draws, what it names as not drawn, and hostile files."""

from __future__ import annotations

import tkinter as tk
import zlib
from pathlib import Path
from typing import Any

import pytest

from tkraft import svgview, theme
from tkraft.svgview import Builder, Drawing, Renderer, SvgError, SvgView, TextItem, colour, path, transform

XMLNS = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'


def svg(body: str, size: tuple[int, int] = (40, 40), extra: str = "") -> str:
    return f'<svg {XMLNS} width="{size[0]}" height="{size[1]}" {extra}>{body}</svg>'


class Picture:
    """The layers of a rendering put together on white, so that pixels can be asked for."""

    def __init__(self, source: str, width: int = 40, height: int = 40) -> None:
        renderer = Renderer(Drawing(source.encode()), width, height, lambda _font, text: (len(text) * 6, 3))
        layers = renderer.render()
        self.unsupported = renderer.unsupported
        self.texts = [layer for layer in layers if isinstance(layer, TextItem)]
        self.order = ["text" if isinstance(layer, TextItem) else "shapes" for layer in layers]
        self.pixels = [[(255, 255, 255)] * width for _ in range(height)]
        for layer in layers:
            if isinstance(layer, TextItem):
                continue
            left, top, _wide, _tall, data = layer
            wide, tall, length = (int.from_bytes(data[i:i + 4], "big") for i in (16, 20, 33))
            raw = zlib.decompress(data[41:41 + length])  # rows of RGBA, each after a byte for "no filter"
            for y in range(tall):
                for x in range(wide):
                    red, green, blue, alpha = raw[y * (wide * 4 + 1) + 1 + x * 4:][:4]
                    under = self.pixels[top + y][left + x]
                    mixed = tuple(round((own * alpha + back * (255 - alpha)) / 255) for own, back in zip((red, green, blue), under))
                    self.pixels[top + y][left + x] = mixed  # type: ignore[assignment]

    def __call__(self, x: int, y: int) -> tuple[int, int, int]:
        return self.pixels[y][x]

    def dark(self) -> int:
        return sum(1 for row in self.pixels for pixel in row if sum(pixel) < 384)


BLACK, WHITE, RED, BLUE = (0, 0, 0), (255, 255, 255), (255, 0, 0), (0, 0, 255)


def test_basic_shapes() -> None:
    shown = Picture(svg('<rect x="2" y="2" width="10" height="10" fill="red"/><circle cx="30" cy="8" r="6"/>'
                                 '<ellipse cx="10" cy="30" rx="8" ry="4" fill="#00f"/><polygon points="22,22 38,22 38,38"/>'))
    assert shown(2, 2) == RED and shown(11, 11) == RED and shown(12, 12) == WHITE
    assert shown(30, 8) == BLACK and shown(23, 3) == WHITE
    assert shown(10, 30) == BLUE and shown(10, 24) == WHITE
    assert shown(36, 25) == BLACK and shown(24, 36) == WHITE
    assert not shown.unsupported


def test_edges_are_smooth_and_exact() -> None:
    half = Picture(svg('<rect x="0.5" y="0" width="10" height="10"/>'))
    assert half(0, 5)[0] in (127, 128) and half(10, 5)[0] in (127, 128) and half(5, 5) == BLACK
    round_ = Picture(svg('<circle cx="20" cy="20" r="15"/>'))
    greys = {pixel[0] for row in round_.pixels for pixel in row}
    assert len(greys) > 20  # not only black and white
    covered = sum(255 - pixel[0] for row in round_.pixels for pixel in row) / 255
    assert covered == pytest.approx(3.14159 * 225, rel=0.01)


def test_rounded_corners() -> None:
    shown = Picture(svg('<rect x="0" y="0" width="30" height="20" rx="8"/>'))
    assert shown(0, 0) == WHITE and shown(29, 19) == WHITE and shown(15, 0) == BLACK and shown(0, 10) == BLACK


def test_fill_rules() -> None:
    twice = "M0 0H30V30H0Z M10 10H20V20H10Z"  # the inner square turns the same way
    assert Picture(svg(f'<path d="{twice}"/>'))(15, 15) == BLACK
    assert Picture(svg(f'<path d="{twice}" fill-rule="evenodd"/>'))(15, 15) == WHITE
    assert Picture(svg(f'<path style="fill-rule:evenodd" d="{twice}"/>'))(5, 5) == BLACK


def run_path(data: str) -> tuple[bool, list[tuple[list[tuple[float, float]], bool]]]:
    builder = Builder(0.001, [100_000])
    good = path(data, builder)
    return good, builder.finish()


def ends(data: str) -> tuple[float, float]:
    good, subpaths = run_path(data)
    assert good
    x, y = subpaths[-1][0][-1]
    return round(x, 3), round(y, 3)


def test_every_path_command() -> None:
    assert ends("M1 2 3 4") == (3, 4) and ends("m1 2 3 4") == (4, 6)
    assert ends("M1 1L5 5l1 0H9h1V7v-2") == (10, 5)
    assert ends("M0 0C1 2 3 4 5 6c1 1 2 2 3 3S10 10 12 12s1 1 2 2") == (14, 14)
    assert ends("M0 0Q1 2 3 4q1 1 2 2T9 9t1 1") == (10, 10)
    assert ends("M0 0A5 5 0 0 1 10 0a5 5 0 1010 0") == (20, 0)  # flags run together with what follows
    assert ends("M5 5h5v5zl1 1") == (6, 6)  # after closing, a line starts where the subpath started
    assert ends("M1.5.5-2-3e1") == (-2, -30)
    good, parts = run_path("M0 0H10V10Z")
    assert good and parts == [([(0, 0), (10, 0), (10, 10)], True)]


def test_curves_and_arcs_pass_where_they_should() -> None:
    def passes(data: str, x: float, y: float) -> bool:
        _good, parts = run_path(data)
        return any(abs(px - x) < 0.3 and abs(py - y) < 0.3 for px, py in parts[0][0])

    assert passes("M0 0C0 10 10 10 10 0", 5, 7.5)
    assert passes("M0 0Q5 10 10 0", 5, 5)
    assert passes("M0 0Q5 10 10 0T20 0", 15, -5)  # the control point is mirrored
    assert passes("M0 0C0 10 10 10 10 0S20-10 20 0", 15, -7.5)
    assert passes("M0 0A5 5 0 0 1 10 0", 5, -5) and passes("M0 0A5 5 0 0 0 10 0", 5, 5)
    assert passes("M0 0A1 1 0 0 1 10 0", 5, -5)  # radii too small are grown
    assert passes("M0 0A10 5 90 0 1 0 20", 5, 10)
    assert ends("M0 0A0 5 0 0 1 10 0") == (10, 0)


@pytest.mark.parametrize("data", ["L1", "M1", "L1 1 x", "A1 1 0 2 0 1 1", "L1e999 0", "1 1", ",,L,q"])
def test_a_path_with_an_error_is_named_and_drawn_up_to_it(data: str) -> None:
    assert not run_path("M0 0Z " + data)[0] and not run_path("L1 1")[0]
    shown = Picture(svg(f'<path d="M0 0H10V10H0Z {data}"/>'))
    assert shown(5, 5) == BLACK
    assert any("path data" in item for item in shown.unsupported)


def test_strokes_caps_joins_and_dashes() -> None:
    def line(extra: str) -> Picture:
        return Picture(svg(f'<path d="M10 30V10H30" fill="none" stroke="black" stroke-width="8" {extra}/>'))

    plain = line("")
    assert plain(6, 25) == BLACK and plain(5, 25) == WHITE and plain(13, 25) == BLACK and plain(14, 25) == WHITE
    assert plain(6, 6) == BLACK  # the mitre
    assert plain(31, 10) == WHITE
    assert line('stroke-linejoin="bevel"')(6, 6) == WHITE
    assert line('stroke-linejoin="round"')(6, 6) == WHITE and line('stroke-linejoin="round"')(8, 8) == BLACK
    assert line('stroke-miterlimit="1"')(6, 6) == WHITE
    assert line('stroke-linecap="square"')(33, 10) == BLACK and line('stroke-linecap="square"')(33, 7) == BLACK
    assert line('stroke-linecap="round"')(32, 10) == BLACK and line('stroke-linecap="round"')(33, 6) == WHITE
    dashes = Picture(svg('<line x1="0" y1="20" x2="40" y2="20" stroke="black" stroke-width="4" stroke-dasharray="10 5"/>'))
    assert [dashes(x, 20) == BLACK for x in (2, 12, 17, 27, 32)] == [True, False, True, False, True]
    moved = Picture(svg('<line x1="0" y1="20" x2="40" y2="20" stroke="black" stroke-width="4" stroke-dasharray="10 5" stroke-dashoffset="10"/>'))
    assert moved(2, 20) == WHITE and moved(7, 20) == BLACK


def test_transforms_and_view_box() -> None:
    shown = Picture(svg('<g transform="translate(20 20) scale(2) rotate(90)"><rect width="5" height="5" fill="red"/></g>'))
    assert shown(15, 25) == RED and shown(25, 25) == WHITE
    assert transform("matrix(1 2 3 4 5 6)") == (1, 2, 3, 4, 5, 6)
    assert transform("rotate(90, 10, 10)") == pytest.approx((0, 1, -1, 0, 20, 0))
    assert transform("skewX(45)") == pytest.approx((1, 0, 1, 1, 0, 0))
    half = '<rect width="10" height="10" fill="red"/>'
    wide = f'<svg {XMLNS} viewBox="0 0 10 10">{half}</svg>'
    meet = Picture(wide, 40, 20)
    assert meet(5, 10) == WHITE and meet(20, 10) == RED and meet(35, 10) == WHITE
    left = Picture(wide.replace("viewBox", 'preserveAspectRatio="xMinYMin meet" viewBox'), 40, 20)
    assert left(5, 10) == RED and left(25, 10) == WHITE
    none = Picture(wide.replace("viewBox", 'preserveAspectRatio="none" viewBox'), 40, 20)
    assert none(2, 2) == RED and none(38, 18) == RED
    assert Picture(wide.replace("viewBox", 'preserveAspectRatio="xMidYMid slice" viewBox'), 40, 20)(2, 2) == RED


def test_colours_and_the_cascade() -> None:
    assert colour("#f00") == colour("red") == colour("rgb(100%, 0%, 0%)") == colour("hsl(0, 100%, 50%)") == (255, 0, 0, 1.0)
    assert colour("green")[:3] == (0, 128, 0) and colour("rgba(1,2,3,.5)") == (1, 2, 3, 0.5) and colour("#0000")[3] == 0
    shown = Picture(svg(
        '<style>rect{fill:red} .b{fill:blue} #c{fill:black} rect.d, circle{fill:rgb(0,128,0)}</style>'
        '<rect width="8" height="8"/><rect class="b" x="10" width="8" height="8" fill="yellow"/>'
        '<rect id="c" class="b" x="20" width="8" height="8"/><rect class="d b" x="30" width="8" height="8"/>'
        '<rect class="b" y="10" width="8" height="8" style="fill: red"/>'
        '<g fill="blue" color="red"><rect x="10" y="20" width="8" height="8" style="fill:inherit"/>'
        '<circle cx="24" cy="24" r="4" style="fill:currentColor"/></g>'))
    assert [shown(x, 4) for x in (4, 14, 24)] == [RED, BLUE, BLACK]
    assert shown(34, 4) == (0, 128, 0) and shown(4, 14) == RED and shown(24, 24) == RED
    assert shown(14, 24) == BLUE  # inherit takes the group's value over the rect rule
    assert not shown.unsupported


def test_opacity() -> None:
    shown = Picture(svg('<rect width="20" height="20" fill-opacity="0.5"/><rect x="20" width="20" height="20" opacity="50%"/>'
                                 '<g opacity=".5"><rect y="20" width="20" height="20" fill-opacity=".5"/></g>'))
    assert shown(5, 5)[0] in range(126, 130) and shown(25, 5)[0] in range(126, 130) and shown(5, 25)[0] in range(190, 193)


def test_gradients() -> None:
    stops = '<stop offset="0" stop-color="black"/><stop offset="1" stop-color="white"/>'
    across = Picture(svg(f'<defs><linearGradient id="g">{stops}</linearGradient></defs><rect width="40" height="40" fill="url(#g)"/>'))
    assert across(0, 5)[0] < 10 and 120 < across(20, 5)[0] < 140 and across(39, 5)[0] > 245 and across(20, 35) == across(20, 5)
    down = Picture(svg(f'<linearGradient id="a">{stops}</linearGradient>'
                                '<linearGradient id="g" xlink:href="#a" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="20"/>'
                                '<rect width="40" height="40" fill="url(#g)"/>'))
    assert down(5, 0)[0] < 15 and down(5, 30) == WHITE and down(35, 10) == down(5, 10)
    repeated = Picture(svg(f'<linearGradient id="g" x2="0.5" spreadMethod="repeat">{stops}</linearGradient>'
                                    '<rect width="40" height="40" fill="url(#g)"/>'))
    assert repeated(1, 5)[0] < 30 and repeated(21, 5)[0] < 30
    round_ = Picture(svg(f'<radialGradient id="g">{stops}</radialGradient><rect width="40" height="40" fill="url(#g)"/>'))
    assert round_(20, 20)[0] < 15 and 120 < round_(30, 20)[0] < 145 and round_(0, 0) == WHITE and round_(10, 20)[0] == pytest.approx(round_(20, 10)[0], abs=8)


def test_use_and_symbol() -> None:
    shown = Picture(svg('<defs><rect id="r" width="5" height="5"/><symbol id="s" viewBox="0 0 2 2"><rect width="2" height="2" fill="red"/></symbol></defs>'
                                 '<use href="#r" x="10" y="10"/><use xlink:href="#s" x="20" y="20" width="10" height="10"/>'
                                 '<use href="#r" fill="blue" transform="translate(30 0)"/>'))
    assert shown(12, 12) == BLACK and shown(2, 2) == WHITE and shown(25, 25) == RED and shown(32, 2) == BLUE


def test_text_is_placed_and_keeps_its_order() -> None:
    shown = Picture(svg('<rect width="4" height="4"/><text x="20" y="10" text-anchor="middle" fill="red">ab  <tspan font-weight="bold">cd</tspan></text>'
                                 '<rect width="4" height="4"/><text transform="translate(5 5) rotate(90)">e</text>'))
    assert shown.order == ["shapes", "text", "text", "shapes", "text"]
    first, second, third = shown.texts
    assert (first.text, second.text) == ("ab ", "cd") and first.fill == (255, 0, 0, 1.0)
    assert (first.x, first.y, second.x) == (5, 10, 23)  # six pixels a letter in this measure, centred on 20
    assert second.font[2] == "bold" and third.angle == -90 and (third.x, third.y) == (5, 5)


@pytest.mark.parametrize(("body", "named"), [
    ('<image href="x.png"/>', "element <image>"), ('<foreignObject/>', "element <foreignObject>"),
    ('<rect width="9" height="9" clip-path="url(#c)"/>', "clip-path"), ('<rect width="9" height="9" style="filter:blur(2px)"/>', "filter"),
    ('<path marker-end="url(#m)" d="M0 0H9"/>', "marker-end"), ('<circle r="5"><animate/></circle><animate/>', "animation"),
    ('<style>g rect{fill:red}</style>', "CSS selector 'g rect'"), ('<style>@import url(http://x.test/a.css);</style>', "CSS at-rules"),
    ('<use href="http://x.test/a.svg#b"/>', "external reference"), ('<rect width="9" height="9" fill="url(http://x.test/#a)"/>', "external reference"),
    ('<use href="#no"/>', "missing reference '#no'"), ('<rect width="9" height="9" fill="bogus"/>', "colour 'bogus'"),
    ('<rect width="9" height="9" transform="spin(2)"/>', "transform 'spin(2)'"), ('<rect width="9q9" height="9"/>', "width '9q9'"),
    ('<text><textPath href="#a">x</textPath></text>', "element <textPath> in a text"),
    ('<g transform="skewX(30)"><text>x</text></g>', "text with skew or uneven scale"),
    ('<g opacity=".5"><rect width="9" height="9"/><rect width="9" height="9"/></g>', "group opacity (applied to each shape)"),
])
def test_what_is_not_drawn_is_named(body: str, named: str) -> None:
    assert named in Picture(svg(body)).unsupported


def test_hostile_files_are_refused_or_cut_short(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svgview, "MAX_SECONDS", 1e9)  # the limits on work are under test, on any machine
    bomb = ('<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
            f'<svg {XMLNS}><text>&b;</text></svg>')
    with pytest.raises(SvgError, match="entities"):
        Drawing(bomb.encode())
    with pytest.raises(SvgError, match="entities"):
        Drawing(f'<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]><svg {XMLNS}>&x;</svg>'.encode())
    for bad, match in ((b"<svg>", "well-formed"), (b"<html/>", "not an SVG"), (svg("<g>" * 100 + "</g>" * 100).encode(), "nested"),
                       (svg("<g/>" * 30_000).encode(), "elements"), (b" " * (svgview.MAX_BYTES + 1), "larger"),
                       (b'<?xml version="1.0" encoding="no-such"?><svg/>', "encoding|well-formed")):
        with pytest.raises(SvgError, match=match):
            Drawing(bad)
    selfish = Picture(svg('<g id="a"><use href="#a"/><rect width="9" height="9"/></g><use id="b" href="#c"/><use id="c" href="#b"/>'))
    assert selfish(4, 4) == BLACK and "use that refers to itself" in selfish.unsupported
    levels = '<rect id="l0" width="1" height="1"/>' + "".join(
        f'<g id="l{n}">' + f'<use href="#l{n - 1}"/>' * 10 + "</g>" for n in range(1, 10))
    many = Picture(svg(f'<defs>{levels}</defs><use href="#l9"/>'))  # a thousand million rectangles
    assert any("elements to draw" in item for item in many.unsupported)
    huge = Picture(svg('<rect x="-1e8" y="-1e8" width="3e8" height="3e8"/>'))
    assert huge(20, 20) == BLACK
    far = Picture(svg('<g transform="translate(1e8)">' * 40 + '<g transform="scale(1e8)">' * 20 + '<rect width="9" height="9"/><text>a</text>' + "</g>" * 60))
    assert "transform out of range" in far.unsupported
    monkeypatch.setattr(svgview, "MAX_WORK", 2000)
    heavy = Picture(svg('<rect width="40" height="40"/>' * 500))
    assert any("too much to paint" in item for item in heavy.unsupported)
    monkeypatch.setattr(svgview, "MAX_SEGMENTS", 100)
    curly = Picture(svg('<circle cx="20" cy="20" r="19"/>' * 20))
    assert any("too many curves" in item for item in curly.unsupported)


def show(root: tk.Tk, source: Any = None, **options: Any) -> SvgView:
    root.deiconify()
    view = SvgView(root, source, **options)
    view.pack(fill="both", expand=True)
    root.update()
    return view


def shapes(view: SvgView) -> tk.PhotoImage:
    assert view.find_withtag("shapes")
    return view._pictures[0]


SQUARE = svg('<rect width="20" height="20" fill="red"/>', (20, 20), 'viewBox="0 0 20 20"')


def test_it_takes_the_size_of_the_drawing_and_scales_with_the_widget(tk_root: tk.Tk, tmp_path: Path) -> None:
    (tmp_path / "a.svg").write_text(SQUARE, encoding="utf-8")
    view = show(tk_root, tmp_path / "a.svg")
    assert int(view.cget("width")) == 20 and shapes(view).width() == 20
    tk_root.geometry("100x60")
    tk_root.update()
    assert shapes(view).width() == 60 and view.coords(view.find_withtag("shapes")[0]) == [20, 0]
    view.load(SQUARE.replace("red", "blue"))
    tk_root.update()
    assert shapes(view).get(1, 1) == BLUE
    view.load(SQUARE.encode())
    tk_root.update()
    assert shapes(view).get(1, 1) == RED


def test_text_goes_on_the_canvas(tk_root: tk.Tk) -> None:
    view = show(tk_root, svg('<text x="50" y="30" font-size="20" text-anchor="middle">Hello</text>', (100, 40)))
    item = view.find_withtag("text")[0]
    left, top, right, bottom = view.bbox(item)
    assert view.itemcget(item, "text") == "Hello"
    assert abs((left + right) / 2 - 50) <= 2 and top < 22 and 28 < bottom <= 40


def test_the_theme_gives_current_colour_and_disabled_fades(tk_root: tk.Tk) -> None:
    applied = theme.attach(tk_root, {"mode": "light"})
    view = show(tk_root, svg('<rect width="40" height="40" fill="currentColor"/>'))
    light = shapes(view).get(5, 5)
    applied.set_mode("dark")
    tk_root.update()
    tk_root.update()
    dark = shapes(view).get(5, 5)
    assert sum(light) < 200 < 500 < sum(dark)  # type: ignore[arg-type]
    view.load(SQUARE)
    view.configure(state="disabled")
    tk_root.update()
    assert shapes(view).get(5, 5) != RED
    view.configure(state="normal")
    tk_root.update()
    assert shapes(view).get(5, 5) == RED


@pytest.mark.parametrize(("style", "contrast"), [("win95", "normal"), ("beos", "normal"), ("modern", "high")])
def test_every_style(tk_root: tk.Tk, style: str, contrast: str) -> None:
    theme.attach(tk_root, {"style": style}).set_contrast(contrast)
    view = show(tk_root, svg('<rect width="9" height="9" fill="red"/><text y="30">a</text>'))
    assert shapes(view).get(1, 1) == RED and view.find_withtag("text")


def test_bad_sources_empty_ones_and_destroy(tk_root: tk.Tk, tmp_path: Path) -> None:
    view = show(tk_root, SQUARE)
    seen: list[Any] = []
    view.on_change = seen.append
    for bad in (tmp_path / "none.svg", "not a file either", "<svg", b"\x00", "<svg>\ud800</svg>"):
        with pytest.raises(SvgError):
            view.load(bad)
    tk_root.update()
    assert view.value == SQUARE and shapes(view) and not seen
    for empty in (None, "", b""):
        view.load(empty)
        tk_root.update()
        assert not view.find_all() and view.unsupported == []
    view.value = svg('<image href="x.png"/>')
    assert view.unsupported == ["element <image>"] and len(seen) == 4
    assert str(view.cget("takefocus")) == "0"
    view.load(SQUARE)
    view.destroy()  # with a redraw still waiting
    tk_root.update()


def test_it_agrees_with_librsvg() -> None:
    gi = pytest.importorskip("gi")
    cairo = pytest.importorskip("cairo")
    try:
        gi.require_version("Rsvg", "2.0")
        from gi.repository import Rsvg
    except (ValueError, ImportError):
        pytest.skip("librsvg is not installed")
    source = svg(
        '<linearGradient id="g" x2="1" y2="1"><stop stop-color="orange"/><stop offset="1" stop-color="purple"/></linearGradient>'
        '<radialGradient id="r" fx=".3" fy=".3"><stop stop-color="white"/><stop offset="1" stop-color="royalblue"/></radialGradient>'
        '<rect x="2" y="2" width="55" height="40" rx="9" fill="url(#g)"/><circle cx="90" cy="25" r="22" fill="url(#r)"/>'
        '<ellipse cx="145" cy="25" rx="28" ry="14" fill="#2a7" stroke="#063" stroke-width="3" transform="rotate(20 145 25)"/>'
        '<path d="M10 90C30 40 55 50 60 80S95 120 105 75Q115 50 130 75T160 75" fill="none" stroke="crimson" stroke-width="6" stroke-linecap="round"/>'
        '<path d="M170 60a15 15 0 1120 20l-5-15z" fill="gold" stroke="black"/>'
        '<polygon points="30,100 45,145 8,117 52,117 15,145" fill-rule="evenodd" stroke="#333" stroke-width="2"/>'
        '<polyline points="60,140 75,110 82,140 100,110" fill="none" stroke="teal" stroke-width="5"/>'
        '<line x1="105" y1="105" x2="195" y2="105" stroke="#444" stroke-width="3" stroke-dasharray="12 6 2 6"/>'
        '<circle cx="130" cy="128" r="16" fill="red" opacity=".5"/><circle cx="147" cy="128" r="16" fill="blue" fill-opacity=".5"/>',
        (200, 150))
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 150)
    context = cairo.Context(surface)
    context.set_source_rgb(1, 1, 1)
    context.paint()
    viewport = Rsvg.Rectangle()
    viewport.x, viewport.y, viewport.width, viewport.height = 0, 0, 200, 150
    Rsvg.Handle.new_from_data(source.encode()).render_document(context, viewport)
    theirs = bytes(surface.get_data())  # blue, green, red, alpha
    ours = Picture(source, 200, 150)
    errors = []
    for y in range(150):
        for x in range(200):
            blue, green, red = theirs[(y * 200 + x) * 4:(y * 200 + x) * 4 + 3]
            errors.append(max(abs(a - b) for a, b in zip(ours(x, y), (red, green, blue))))
    assert sum(errors) / len(errors) < 1.5
    assert sum(error > 64 for error in errors) < len(errors) * 0.004


def _hostile(body: str) -> bytes:
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">{body}</svg>'.encode()


def _render(body: str, side: int = 100) -> Renderer:
    renderer = svgview.Renderer(svgview.Drawing(_hostile(body)), side, side, lambda font, text: (len(text) * 5, 3))
    renderer.render()
    return renderer


@pytest.mark.parametrize("body", [
    '<radialGradient id="g" r="1e-200"><stop offset="0" stop-color="red"/><stop offset="1"/></radialGradient>'
    '<rect width="5" height="5" fill="url(#g)"/>',
    '<path stroke="red" d="M0 0 A1e-300 1e-300 0 0 1 5 5"/>',
])
def test_numbers_close_to_zero_do_not_crash(body: str) -> None:
    assert _render(body).layers


@pytest.mark.parametrize("body", [
    '<rect width="5" height="5" fill="url(' + " " * 100_000 + 'x"/>',
    "<style>@" + "a" * 100_000 + "</style>",
    "<style>" + "@a" * 90_000 + "</style>",
    '<rect width="5" height="5" transform="' + " " * 100_000 + 'x"/>',
    '<rect width="5" height="5" transform="' + "a" * 100_000 + '"/>',
])
def test_long_runs_in_css_and_transforms_are_read_in_one_pass(body: str) -> None:
    # read once this takes milliseconds; backtracking over them takes minutes and the file's run timeout ends it
    assert _render(body)


def test_close_commands_count_as_pieces(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svgview, "MAX_SEGMENTS", 100)
    assert any("too many" in note for note in _render('<path d="M0 0' + "z" * 200 + '"/>').unsupported)


def test_drawing_stops_at_the_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svgview, "MAX_SECONDS", 0.0)
    renderer = _render('<rect width="5" height="5"/>')
    assert not renderer.layers and any("too long" in note for note in renderer.unsupported)


def test_layers_between_texts_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svgview, "MAX_LAYER_PIXELS", 25_000)
    renderer = _render('<rect width="100" height="100"/><text y="9">a</text>' * 20)
    assert len([layer for layer in renderer.layers if isinstance(layer, tuple)]) <= 4
    assert any("layers" in note for note in renderer.unsupported)
