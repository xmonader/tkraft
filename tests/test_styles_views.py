"""The data views, the display and the editors in the styles of Windows 95 and BeOS: a chosen row in the selection colour,
headings that are raised buttons, edges that lie in, and no soft tints."""

import datetime
import tkinter as tk
from tkinter import ttk
from typing import Any

import pytest

from tkraft import agenda, carousel, chart, codeview, grid, imageview, look, printing, richtext, theme, tiles, tree
from tkraft.printing import Document

NAVY, WHITE, GREY = "#000080", "#ffffff", "#c0c0c0"
COLUMNS = ({"key": "name", "heading": "Name"}, {"key": "city", "heading": "City"})
ROWS = [{"name": name, "city": city} for name, city in (("Alice", "Paris"), ("Bob", "Cairo"), ("Carol", "Vienna"), ("Dina", "Lisbon"))]


def show(root: tk.Tk, *widgets: tk.Misc, size: str = "640x420") -> None:
    root.geometry(size)
    for widget in widgets:
        widget.pack(fill="both", expand=True)  # type: ignore[attr-defined]
    root.deiconify()
    settle(root)


def settle(root: tk.Tk, rounds: int = 6) -> None:
    for _ in range(rounds):
        root.update()


def boxes(root: tk.Tk) -> set[tuple[str, str, str]]:
    """The fill, the border and the relief of every box that was painted."""
    return {(key[4], key[5], key[-3]) for key in root.__dict__.get("_tkrad_paint", {}) if key[0] == "box"}


def fills(canvas: tk.Canvas, kind: str, tag: str = "all") -> list[str]:
    return [str(canvas.itemcget(item, "fill")) for item in canvas.find_withtag(tag) if canvas.type(item) == kind]


def reads(ink: str, back: str) -> bool:
    return bool(theme.contrast_ratio(ink, back) >= 4.5)


def test_a_chosen_row_is_tinted_in_the_modern_style_and_filled_in_a_classic_one(tk_root: tk.Tk) -> None:
    kit = theme.attach(tk_root)
    palette = kit.palette()
    assert look.chosen(tk_root, palette) == look.chosen(tk_root, palette, False) == (palette["accent_soft"], palette["text"])
    assert look.lit(tk_root, palette) == palette["hover"]
    modern = look.tree_style(tk_root, palette)
    assert look.tree_style(tk_root, palette, focused=False) == modern, "the modern style has one look, with the keyboard or without"
    kit.set_style("win95")
    palette = kit.palette()
    assert look.chosen(tk_root, palette) == (NAVY, WHITE) and look.chosen(tk_root, palette, False) == (GREY, "#000000")
    assert look.lit(tk_root, palette) == WHITE, "nothing lights up under the pointer"
    kit.set_style("beos")
    palette = kit.palette()
    assert look.chosen(tk_root, palette) == look.chosen(tk_root, palette, False) == ("#bebebe", "#000000"), "one grey, with or without the keyboard"
    assert look.lit(tk_root, palette) == "#e8e8e8"
    assert all(reads(ink, back) for back, ink in (look.chosen(tk_root, palette), look.chosen(tk_root, palette, False)))


@pytest.mark.parametrize(("style", "fill"), [("win95", NAVY), ("beos", "#bebebe")])
def test_the_rows_of_a_classic_style_have_raised_headings_and_a_selection_that_follows_the_keyboard(tk_root: tk.Tk, style: str, fill: str) -> None:
    kit = theme.attach(tk_root, {"style": style})
    palette = kit.palette()
    with_keys, without = look.tree_style(tk_root, palette), look.tree_style(tk_root, palette, focused=False)
    assert with_keys != without
    styles = ttk.Style(tk_root)
    assert dict(styles.map(with_keys))["background"][-1] == ("selected", fill)
    assert dict(styles.map(with_keys))["foreground"][-1] == ("selected", WHITE if style == "win95" else "#000000")
    grey = look.chosen(tk_root, palette, False)[0]
    assert dict(styles.map(without))["background"][-1] == ("selected", grey) and dict(styles.map(without))["foreground"][-1] == ("selected", "#000000")
    heading = str(styles.layout(f"{with_keys}.Heading"))
    assert "headface" in heading and "headrule" not in heading, "a grey button and no line under it"
    assert styles.lookup(f"{with_keys}.Heading", "background") == palette["window"] and styles.lookup(f"{with_keys}.Heading", "foreground") == palette["text"]
    assert "leftend" not in str(styles.layout(f"{look.tree_style(tk_root, palette, rows='rounded')}.Row")), "a chosen row has no round ends"


def test_the_latch_of_a_tree_of_windows_95_is_a_box_with_a_plus_or_a_minus(tk_root: tk.Tk) -> None:
    edge, ink, inside = (128, 128, 128), (0, 0, 0), (255, 255, 255)
    plus = tk.PhotoImage(master=tk_root, data=look._latch_png(20, 1, False, edge, ink, inside), format="png")
    minus = tk.PhotoImage(master=tk_root, data=look._latch_png(20, 1, True, edge, ink, inside), format="png")
    assert plus.transparency_get(2, 2) and plus.get(5, 5) == edge and plus.get(13, 13) == edge and plus.get(6, 6) == inside
    assert plus.get(9, 9) == ink and plus.get(9, 7) == ink and plus.get(7, 9) == ink, "the two strokes of the plus"
    assert minus.get(9, 9) == ink and minus.get(7, 9) == ink and minus.get(9, 7) == inside, "the minus has the level stroke only"


def test_a_grid_shows_its_chosen_row_in_navy_with_the_keyboard_and_in_grey_without(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "win95"})
    table = grid.DataGrid(tk_root, columns=COLUMNS, rows=ROWS)
    show(tk_root, table)
    table.select(1)
    settle(tk_root)
    row = table.tree.get_children()[1]
    table.tree.event_generate("<FocusOut>")
    settle(tk_root)
    idle = str(table.tree.cget("style"))
    assert table._row_colour(row) == GREY and table.chosen(table._colours) == (GREY, "#000000")
    table.tree.event_generate("<FocusIn>")
    settle(tk_root)
    assert table._row_colour(row) == NAVY and table.chosen(table._colours) == (NAVY, WHITE)
    assert str(table.tree.cget("style")) != idle, "the rows took the style of a view with the keyboard"
    assert dict(ttk.Style(tk_root).map(str(table.tree.cget("style"))))["background"][-1] == ("selected", NAVY)
    assert not any(corner.winfo_manager() for corner in table._corners), "square corners need no pictures over the rows"
    assert int(table.grid_rowconfigure(0)["minsize"]) == look.px(table, 2), "and the rows reach up to the edge of two tones"
    backing = [str(table._backing.itemcget(item, "fill")) for item in table._backing.find_all()]
    assert backing[:5] == [WHITE, WHITE, "#808080", "#dfdfdf", "#000000"], "the panel lies in and has no line for the focus"


def test_a_group_heading_of_a_grid_does_not_light_up_where_nothing_does(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "win95"})
    table = grid.DataGrid(tk_root, columns=COLUMNS, rows=ROWS)
    show(tk_root, table)
    table.group_by(["city"])
    settle(tk_root)
    heading = table._headings_drawn[0]
    place = heading.winfo_y() - table.tree.winfo_y() + 5
    table._hover.at(place)
    settle(tk_root)
    assert str(heading.cget("background")) == "#dfdfdf", "the grey of a heading, with the pointer on it too"
    assert GREY in fills(heading, "rectangle"), "the line under it is the grey of the lines between the rows"


def test_a_tree_and_a_list_take_the_selection_colours_and_drop_the_focus_line(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "beos"})
    view = tree.DataTree(tk_root)
    first = view.tree.insert("", "end", text="src")
    show(tk_root, view)
    view.tree.selection_set(first)
    view.tree.event_generate("<FocusIn>")
    settle(tk_root)
    assert view._row_colour(first) == "#bebebe"
    assert str(view._backing.itemcget(view._backing.find_all()[0], "fill")) == WHITE, "no line in the accent colour around the panel"
    view.tree.event_generate("<FocusOut>")
    settle(tk_root)
    assert view._row_colour(first) == "#bebebe"


@pytest.mark.parametrize(("style", "fill"), [("win95", NAVY), ("beos", "#bebebe")])
def test_a_chosen_tile_is_filled_and_its_caption_reads_on_the_fill(tk_root: tk.Tk, style: str, fill: str) -> None:
    theme.attach(tk_root, {"style": style})
    view = tiles.TileView(tk_root, items=["Alice", "Bob", "Carol"])
    show(tk_root, view)
    view.select(1)
    view.canvas.focus_force()
    settle(tk_root)
    focused = view._has_focus()
    back, ink = look.chosen(view, look.colours(view), focused)
    assert (back == fill) == (focused or style == "beos") and view._box(1, view._colours_now(), focused) == (back, "", look.px(view, 2))
    assert fills(view.canvas, "text", "tile1") == [ink] and fills(view.canvas, "text", "tile0") == ["#000000"] and reads(ink, back)
    assert (back, "", "") in boxes(tk_root)


def test_raised_tiles_are_grey_buttons_and_the_chosen_one_is_pressed_in(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "win95"})
    view = tiles.TileView(tk_root, items=["Alice", "Bob"], shadow=True)
    show(tk_root, view)
    view.select(0)
    settle(tk_root)
    assert (GREY, "", "raised") in boxes(tk_root) and (GREY, "", "pressed") in boxes(tk_root)
    assert all(view._backing.type(item) == "image" for item in view._backing.find_all()), "the view itself has no edge: the tiles stand on the window"


def week() -> tuple[list[agenda.Event], datetime.datetime]:
    monday = datetime.datetime(2026, 3, 2)
    return [agenda.Event("plan", "Planning", monday.replace(hour=9), monday.replace(hour=10), location="Room 1"),
            agenda.Event("lunch", "Lunch", monday.replace(hour=12), monday.replace(hour=13), colour="warning")], monday


@pytest.mark.parametrize(("style", "fill", "edge"), [("win95", NAVY, ["#808080", WHITE, "#000000", "#dfdfdf"]), ("beos", "#bebebe", ["#c8c8c8", "#e7e7e7", "#818181", "#858585"])])
def test_a_calendar_is_a_grid_that_lies_in_with_white_events_and_a_filled_chosen_one(tk_root: tk.Tk, style: str, fill: str, edge: list[str]) -> None:
    theme.attach(tk_root, {"style": style})
    events, monday = week()
    plan = agenda.Agenda(tk_root, events, view="week", date=monday.date())
    plan.now = lambda: monday.replace(hour=11)  # type: ignore[method-assign]
    show(tk_root, plan, size="900x640")
    board = plan.board
    board.focus_force()
    plan.select(events[0])
    board.redraw()
    focused = board.focused
    back, ink = look.chosen(board, board.palette, focused)
    assert (back == fill) == (focused or style == "beos")
    assert sorted(set(fills(board, "rectangle", "frame"))) == sorted(set(edge)), "the edge of two tones, with no round corners"
    drawn = set(fills(board, "rectangle"))
    tints = {board.tone(colour)[number] for colour in ("", "warning") for number in (0, 1)}
    assert back in drawn and board.palette["border"] in drawn and not tints & drawn, "the chosen event is filled, the other is a white box with a line"
    texts = {str(board.itemcget(item, "text")): str(board.itemcget(item, "fill")) for item in board.find_all() if board.type(item) == "text"}
    assert texts["Planning"] == ink and texts["Lunch"] == "#000000" and reads(ink, back)


def test_today_has_a_dark_frame_and_a_chosen_day_of_the_month_is_filled(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "win95"})
    events, monday = week()
    plan = agenda.Agenda(tk_root, events, view="month", date=monday.date())
    plan.now = lambda: monday.replace(hour=11)  # type: ignore[method-assign]
    show(tk_root, plan, size="900x640")
    board = plan.board
    assert ("", "#000000", "") in boxes(tk_root) and (NAVY, "", "") not in boxes(tk_root), "a frame around today and no disc"
    plan._explicit = True
    board._focused = True
    board.redraw()
    start = plan.chosen_range()
    assert start is not None and board.on_chosen_day(start[0].date()) and not board.on_chosen_day(start[0].date() + datetime.timedelta(days=1))
    assert NAVY in fills(board, "rectangle"), "the cell of the chosen day"
    number = str(start[0].day)
    inks = [str(board.itemcget(item, "fill")) for item in board.find_all() if board.type(item) == "text" and str(board.itemcget(item, "text")) == number]
    assert WHITE in inks, "its number reads on the fill"


def test_the_frame_of_a_chart_is_drawn_with_plain_parts(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "win95"})
    graph = chart.Chart(tk_root, kind="line", zoom=True, overview=True)
    graph.set_data([f"n{number}" for number in range(12)], {"online": [number % 5 + 1 for number in range(12)], "shop": [number % 3 + 2 for number in range(12)]})
    show(tk_root, graph)
    swatches = [item for item in graph.find_withtag("swatch")]
    assert swatches and all(graph.type(item) == "rectangle" and str(graph.itemcget(item, "outline")) == "#000000" for item in swatches), "square marks in the legend"
    graph._draw_selection((100, 60, 200, 160))
    chosen = [item for item in graph.find_all() if graph.type(item) == "rectangle" and graph.coords(item)[:2] == [100.0, 60.0]]
    assert chosen and str(graph.itemcget(chosen[0], "fill")) == "" and str(graph.itemcget(chosen[0], "outline")) == "#000000", "a line and no tint"
    graph.event_generate("<Enter>", x=200, y=120)
    graph.event_generate("<Motion>", x=200, y=120)
    settle(tk_root)
    assert graph.find_withtag("tipcard") and ("#ffffe1", "#000000", "") in boxes(tk_root), "the tool tip is a pale yellow note with a dark line"
    graph.zoom_to(3, 8)
    settle(tk_root)
    assert graph.find_withtag("reset") and (GREY, "", "raised") in boxes(tk_root), "the button that shows everything again is a small grey one"
    assert (GREY, "", "raised") in {(key[4], key[5], key[-3]) for key in tk_root.__dict__["_tkrad_paint"] if key[0] == "box" and key[1] == 2 * look.px(graph, 4)}, \
        "and the strip below has raised grey handles"
    strip = {str(graph.itemcget(item, "fill")) for tag in ("strip", "window") for item in graph.find_withtag(tag)}
    assert strip == {"#dfdfdf", WHITE}, "a grey track with the part in view in white"


def test_a_code_editor_has_no_tints_and_its_chosen_suggestion_is_filled(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "win95"})
    editor = codeview.CodeEditor(tk_root, "import os\n\ndef main():\n    return os.pa\n")
    show(tk_root, editor)
    assert str(editor.text.tag_cget("currentline", "background")) == WHITE and str(editor.text.tag_cget("bracket", "background")) == "#dfdfdf"
    editor.text.focus_force()
    editor.text.mark_set("insert", "4.16")
    editor.complete()
    settle(tk_root)
    assert editor.suggestions, "the list is open"
    rows = editor._suggestions.window.list
    rows.redraw()
    assert (NAVY, "", "") in boxes(tk_root)
    first = editor.suggestions[0].text
    inks = {str(rows.itemcget(item, "fill")) for item in rows.find_all() if rows.type(item) == "text" and str(rows.itemcget(item, "text")) and str(rows.itemcget(item, "text")) in first}
    assert inks == {WHITE}, "every part of the chosen row reads on navy"
    editor.fold(3)
    settle(tk_root)
    assert any(key[1:3] == ("#dfdfdf", WHITE) or "#dfdfdf" in key for key in tk_root.__dict__.get("_tkraft_dots", {})), "the mark of hidden lines is grey"


def test_the_bar_of_a_rich_text_editor_is_grey_and_its_choice_rises_under_the_pointer(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "win95"})
    editor = richtext.RichTextEditor(tk_root)
    show(tk_root, editor, size="900x400")
    bar = editor.bar
    assert bar is not None and str(bar.cget("background")) == GREY
    choice = next(widget for _kind, widget in bar._parts if isinstance(widget, richtext._ChoiceButton))
    assert str(choice.cget("background")) == GREY and not choice.find_withtag("all") == ()
    before = boxes(tk_root)
    choice._over = True
    choice.redraw()
    assert (GREY, "", "raised") in boxes(tk_root) - before or (GREY, "", "raised") in before and any(choice.type(item) == "image" for item in choice.find_all())
    images = len([item for item in choice.find_all() if choice.type(item) == "image"])
    choice._over = False
    choice.redraw()
    assert len([item for item in choice.find_all() if choice.type(item) == "image"]) == images - 1, "flat again without the pointer"
    choice._over = choice._down = True
    choice.redraw()
    assert (GREY, "", "pressed") in boxes(tk_root)


def test_the_arrows_of_a_carousel_are_small_buttons_and_the_tools_of_a_viewer_stand_on_grey(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "win95"})
    slides = carousel.Carousel(tk_root, items=[lambda frame: tk.Label(frame, text="one").pack(), lambda frame: tk.Label(frame, text="two").pack()], height=120)
    viewer = imageview.ImageView(tk_root)
    show(tk_root, slides, viewer)
    assert str(viewer._tools.cget("background")) == GREY and str(viewer._strip.cget("background")) == GREY
    viewer.stage.redraw()
    assert [viewer.stage.type(item) for item in viewer.stage.find_all()].count("image") == 1, "the sign of an empty viewer stands on no tinted disc"
    dots = next(widget for widget in slides.winfo_children() if isinstance(widget, carousel._Dots))
    dots.hot = "next"
    dots.redraw()
    assert (GREY, "", "raised") in boxes(tk_root)
    dots.held = "next"
    dots.redraw()
    assert (GREY, "", "pressed") in boxes(tk_root)


def test_a_page_of_the_print_preview_has_a_dark_line_and_no_soft_shadow(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "win95"})
    document = Document(title="Report")
    document.paragraph("One page")
    window = printing.PrintPreview(tk_root, document)
    for _ in range(4000):
        tk_root.update()
        if window.layout is not None and window.pages.drawn:
            break
    tk_root.update()
    pages: Any = window.pages
    under = [str(pages.itemcget(item, "fill")) for item in pages.find_withtag("page0") if pages.type(item) == "rectangle"][:3]
    assert under == ["#808080", "#000000", WHITE], "a plain shadow at two sides, a dark line, the paper"
    window.destroy()
