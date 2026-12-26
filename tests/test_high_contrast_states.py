"""High contrast: a chosen or active part is filled, not only tinted, and marks stand apart from their tracks."""

import datetime
import tkinter as tk
from collections.abc import Iterator

import pytest

from tkraft import agenda as agendas
from tkraft import docking, indicators, look, mdi, navigation, press, ribbon, sheet, sliders, theme
from tkraft.nodes import Node, NodeEditor, NodeGraph
from tkraft.theme import contrast_ratio

APPEARANCES = ("light", "dark")
DAY = datetime.date(2026, 6, 22)


@pytest.fixture(autouse=True)
def fixed_scale(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("TKRAFT_SCALE", "1")
    monkeypatch.setattr(agendas, "present", lambda tz=None: datetime.datetime(2026, 6, 22, 12))
    probe = tk.Tk()
    original = probe.tk.call("tk", "scaling")
    probe.destroy()
    yield
    probe = tk.Tk()
    probe.tk.call("tk", "scaling", original)
    probe.destroy()


def high(root: tk.Tk, appearance: str) -> theme.Theme:
    root.deiconify()
    root.geometry("900x600+0+0")
    return theme.attach(root, {"mode": appearance, "contrast": "high"})


def settle(root: tk.Misc) -> None:
    for _ in range(5):
        root.update_idletasks()
        root.update()


def canvases(widget: tk.Misc) -> Iterator[tk.Canvas]:
    for child in widget.winfo_children():
        if isinstance(child, tk.Canvas):
            yield child
        yield from canvases(child)


def middle(canvas: tk.Canvas, item: int) -> str:
    """The colour in the middle of a picture or a rectangle."""
    if canvas.type(item) == "rectangle":
        return canvas.itemcget(item, "fill")
    name = canvas.itemcget(item, "image")
    wide, tall = int(canvas.tk.call("image", "width", name)), int(canvas.tk.call("image", "height", name))
    return "#{:02x}{:02x}{:02x}".format(*canvas.tk.call(name, "get", wide // 2, tall // 2))


def fills(canvas: tk.Canvas) -> set[str]:
    return {middle(canvas, item) for item in canvas.find_all() if canvas.type(item) in ("image", "rectangle")}


def ink(canvas: tk.Canvas, text: str) -> str:
    return next(canvas.itemcget(item, "fill") for item in canvas.find_all()
                if canvas.type(item) == "text" and canvas.itemcget(item, "text") == text)


def filled(app: theme.Theme, canvas: tk.Canvas, text: str, fill: str = "accent") -> None:
    """``text`` is written on a solid fill of the token, and reads on it."""
    assert app.colour(fill) in fills(canvas), f"nothing is filled with {fill}"
    assert ink(canvas, text) == app.colour("accent_text")
    assert contrast_ratio(ink(canvas, text), app.colour(fill)) >= 7


def holding(root: tk.Misc, text: str) -> tk.Canvas:
    return next(canvas for canvas in canvases(root)
                if any(canvas.type(item) == "text" and canvas.itemcget(item, "text") == text for item in canvas.find_all()))


@pytest.mark.parametrize("appearance", APPEARANCES)
@pytest.mark.parametrize(("number", "text", "fill"), [(0, "Open", "accent"), (1, "Delete", "danger")])
def test_the_active_row_of_a_menu_is_filled(tk_root: tk.Tk, appearance: str, number: int, text: str, fill: str) -> None:
    app = high(tk_root, appearance)
    menu = navigation.PopupMenu(tk_root, [navigation.MenuItem("Open", shortcut="Ctrl+O"), navigation.MenuItem("Delete", danger=True)])
    settle(tk_root)
    menu.open_at(50, 50)
    panel = menu._levels[0][1]
    panel.active = number
    panel.invalidate()
    settle(tk_root)
    filled(app, panel, text, fill)
    menu.close()


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_the_heading_of_the_chosen_cell_is_filled(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    grid = sheet.Sheet(tk_root)
    grid.pack(fill="both", expand=True)
    settle(tk_root)
    filled(app, grid.view, "A")
    assert ink(grid.view, "B") == app.colour("text_muted")


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_the_title_of_the_active_child_is_filled_and_its_buttons_read(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    area = mdi.MdiArea(tk_root)
    area.pack(fill="both", expand=True)
    for number in (1, 2):
        area.add(f"Letter {number}", tk.Text, size=(300, 200), position=(40 * number, 40 * number))
    settle(tk_root)
    title = holding(tk_root, "Letter 2")
    filled(app, title, "Letter 2")
    assert ink(holding(tk_root, "Letter 1"), "Letter 1") == app.colour("text_muted")
    for shown in (title, holding(tk_root, "Letter 1")):  # the active title, and the one that is not
        shown.hot = "maximise"
        shown.invalidate()
        settle(tk_root)
        hot = [middle(shown, item) for item in shown.find_withtag("button")]
        left, top, right, bottom = shown.spots["maximise"]
        on_it = [item for item in shown.find_withtag("glyph") if left <= shown.coords(item)[0] < right]
        glyphs = {shown.itemcget(item, "fill") for item in on_it if shown.type(item) == "rectangle"} - {hot[0]}
        assert glyphs and all(contrast_ratio(glyph, hot[0]) >= 7 for glyph in glyphs), (hot, glyphs)


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_a_toggle_that_stays_down_is_filled(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    bar = ribbon.Ribbon(tk_root)
    bar.pack(fill="x")
    group = bar.add_tab("Home").add_group("Text")
    down = group.add_toggle("Bold", value=True)
    up = group.add_toggle("Italic")
    settle(tk_root)
    holding(tk_root, "Bold")
    filled(app, holding(tk_root, "Bold"), "Bold")
    assert ink(holding(tk_root, "Italic"), "Italic") != app.colour("accent_text")
    assert down.value and not up.value


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_the_title_and_the_outline_of_a_chosen_node_are_filled(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    graph = NodeGraph([Node("a", "Chosen", x=40, y=40), Node("b", "Other", x=300, y=40)])
    editor = NodeEditor(tk_root, graph, overview=False)
    editor.pack(fill="both", expand=True)
    editor.selection = ["a"]
    settle(tk_root)
    board = editor.board
    titles = {board.itemcget(item, "text"): board.itemcget(item, "fill") for item in board.find_withtag("title")}
    assert titles == {"Chosen": app.colour("accent_text"), "Other": app.colour("text")}
    heads = [middle(board, item) for item in board.find_withtag("head") if board.type(item) in ("image", "rectangle")]
    assert app.colour("accent") in heads


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_the_tab_of_the_panel_that_is_out_is_filled(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    area = docking.DockArea(tk_root, animated=False)
    area.pack(fill="both", expand=True)
    area.add("files", "Files", lambda panel: tk.Label(panel).pack(), side="left", size=200)
    area.add("other", "Other", lambda panel: tk.Label(panel).pack(), side="left", size=200)
    area.auto_hide("files", "left")
    area.auto_hide("other", "left")
    area.activate("files")
    settle(tk_root)
    strip = next(canvas for canvas in canvases(tk_root) if type(canvas).__name__ == "_Strip" and canvas.winfo_ismapped())
    filled(app, strip, "Files")
    assert ink(strip, "Other") != app.colour("accent_text")


@pytest.mark.parametrize("appearance", APPEARANCES)
def test_the_chosen_line_of_more_events_is_filled(tk_root: tk.Tk, appearance: str) -> None:
    app = high(tk_root, appearance)
    events = [agendas.Event(n, f"All {n}", DAY, DAY, all_day=True) for n in range(40)]
    made = agendas.Agenda(tk_root, events, date=DAY, all_day_limit=3)
    made.pack(fill="both", expand=True)
    settle(tk_root)
    board = made.board
    board.focus_force()
    more = next(block for layer in (board.fixed, board.moving) for block in layer.blocks if block.kind == "more")
    made.current = more.stop
    board.invalidate()
    settle(tk_root)
    text = next(word for word in (f"{more.count} more", f"+{more.count}")
                if any(board.type(item) == "text" and board.itemcget(item, "text") == word for item in board.find_all()))
    assert ink(board, text) == app.colour("accent_text")
    assert app.colour("accent") in fills(board)


@pytest.mark.parametrize("appearance", APPEARANCES)
@pytest.mark.parametrize("colour", ["", "danger", "success", "warning", "#777777", "#ffff00"])
def test_the_text_of_an_event_reads(tk_root: tk.Tk, appearance: str, colour: str) -> None:
    app = high(tk_root, appearance)
    made = agendas.Agenda(tk_root, [], date=DAY)
    made.pack(fill="both", expand=True)
    settle(tk_root)
    fill, warm, _strip, quiet = made.board.tone(colour)
    assert contrast_ratio(quiet, fill) >= 7 and contrast_ratio(app.colour("text"), warm) >= 7


def stamped(canvas: tk.Canvas, monkeypatch: pytest.MonkeyPatch, module: object) -> list[tuple[str, str]]:
    """The colours of the arc and of the track of every ring drawn from now on."""
    seen: list[tuple[str, str]] = []
    real = module.paint.ring  # type: ignore[attr-defined]

    def ring(widget: tk.Misc, size: int, thick: int, start: float, sweep: float, colour: str = "", track: str = "", *rest: object) -> object:
        seen.append((colour, track))
        return real(widget, size, thick, start, sweep, colour, track, *rest)

    monkeypatch.setattr(module.paint, "ring", ring)  # type: ignore[attr-defined]
    canvas.invalidate()  # type: ignore[attr-defined]
    settle(canvas)
    return seen


@pytest.mark.parametrize("appearance", APPEARANCES)
@pytest.mark.parametrize("kind", ["gauge", "spinner", "knob"])
def test_the_filled_part_of_a_ring_stands_apart_from_its_track(tk_root: tk.Tk, appearance: str, kind: str,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    app = high(tk_root, appearance)
    make, module = {"gauge": (lambda: indicators.RadialGauge(tk_root, value=60), indicators),
                    "spinner": (lambda: indicators.BusySpinner(tk_root), indicators),
                    "knob": (lambda: sliders.Dial(tk_root, value=60), sliders)}[kind]
    control = make()
    control.pack()
    settle(tk_root)
    colour, track = stamped(control, monkeypatch, module)[-1]
    assert contrast_ratio(colour, track) >= 3, (colour, track)
    assert contrast_ratio(track, app.colour("surface")) >= 2.5 and contrast_ratio(track, app.colour("window")) >= 2.5


@pytest.mark.parametrize("appearance", APPEARANCES)
@pytest.mark.parametrize("ground", ["window", "surface"])
def test_a_ghost_button_under_the_pointer_shows_as_much_as_a_normal_one(tk_root: tk.Tk, appearance: str, ground: str) -> None:
    app = high(tk_root, appearance)
    holder = tk.Frame(tk_root, background=app.colour(ground))
    holder.pack()
    button = press.Button(holder, "Save", kind="ghost")
    button.pack()
    settle(tk_root)
    button.hot = "main"
    fill = button.face(look.colours(button), "ghost")[0]
    assert contrast_ratio(fill, button.backdrop()) >= 1.4
    assert contrast_ratio(app.colour("text"), fill) >= 7
