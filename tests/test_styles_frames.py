"""Status, navigation, windows and dialogs in the classic styles: what each asks the painter for, and that its text reads."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

import pytest

from tkraft import (
    cards,
    choosers,
    dialogs,
    docking,
    feedback,
    indicators,
    look,
    navigation,
    overlay,
    pages,
    panes,
    popover,
    theme,
    toast,
    tooltip,
    window,
)

GREY, NAVY, WHITE, BLACK, YELLOW = "#c0c0c0", "#000080", "#ffffff", "#000000", "#ffcb00"


def attach(root: tk.Tk, style: str = "win95") -> dict[str, str]:
    kit = theme.attach(root, {"style": style})
    root.geometry("700x500")
    root.deiconify()
    root.update()
    return kit.palette()


def settle(root: tk.Misc) -> None:
    for _ in range(3):
        root.update()


def painted(root: tk.Misc) -> list[tuple[Any, ...]]:
    """The keys of the pictures that were painted."""
    return list(root._root().__dict__.get("_tkrad_paint", ()))


def forget(root: tk.Misc) -> None:
    """Empty the store of pictures, so that what is painted next is seen."""
    root._root().__dict__.pop("_tkrad_paint", None)
    root._root().__dict__.pop("_tkrad_paint_pixels", None)


def boxes(root: tk.Misc) -> set[tuple[str, str, str]]:
    """The fill, the line around and the relief of every box that was painted."""
    return {(key[4], key[5], key[-3]) for key in painted(root) if key[0] == "box"}


def drawn(root: tk.Misc, run: Any) -> set[tuple[str, str, str]]:
    """The boxes that ``run`` paints anew."""
    forget(root)
    run()
    settle(root)
    return boxes(root)


def fills(canvas: tk.Canvas, kind: str) -> list[str]:
    return [str(canvas.itemcget(item, "fill")) for item in canvas.find_all() if canvas.type(item) == kind]


def reads(ink: str, back: str) -> bool:
    return theme.contrast_ratio(ink, back) >= 4.5


def test_the_shared_colours_of_a_chosen_entry_and_of_a_title_read_in_both_styles(tk_root: tk.Tk) -> None:
    palette = attach(tk_root)
    assert overlay.chosen(tk_root, palette) == overlay.chosen(tk_root, palette, menu=True) == (NAVY, WHITE)
    assert overlay.title_colours(tk_root, palette) == (NAVY, WHITE) and overlay.panel(tk_root, palette) == GREY
    quiet = overlay.title_colours(tk_root, palette, active=False)
    assert quiet[0] != NAVY and reads(quiet[1], quiet[0])
    theme.attach(tk_root).set_style("beos")
    palette = look.colours(tk_root)
    fill, ink = overlay.chosen(tk_root, palette, menu=True)
    assert fill not in (palette["accent"], palette["window"]) and ink == BLACK and reads(ink, fill), "a darker grey in a menu of BeOS"
    assert overlay.chosen(tk_root, palette) == ("#bebebe", BLACK), "and the lighter grey of a chosen row in a list"
    for active in (True, False):
        assert reads(*overlay.title_colours(tk_root, palette, active)[::-1])
    assert overlay.title_colours(tk_root, palette)[0] == YELLOW


@pytest.mark.parametrize(("style", "chosen", "ink"), [("win95", NAVY, WHITE), ("beos", "#999999", BLACK)])
def test_a_menu_is_a_raised_grey_panel_whose_chosen_entry_has_the_selection_colour(tk_root: tk.Tk, style: str, chosen: str, ink: str) -> None:
    palette = attach(tk_root, style)
    owner = tk.Frame(tk_root, width=80, height=20)
    owner.pack()
    menu = navigation.PopupMenu(owner, [navigation.MenuItem("New", lambda: None, icon="plus"), "-", navigation.MenuItem("Delete", lambda: None, danger=True)])
    menu.open()
    settle(tk_root)
    panel = menu._levels[0][1]
    assert (palette["window"], "", "raised") in boxes(tk_root)
    assert not panel.find_withtag("chosen")
    panel.activate(2)
    settle(tk_root)
    assert [str(panel.itemcget(item, "fill")) for item in panel.find_withtag("chosen")] == [chosen]
    texts = dict(zip(("New", "Delete"), fills(panel, "text")))
    assert texts["Delete"] == ink and reads(ink, chosen) and texts["New"] == BLACK, "the entry of a danger is as readable as the others when it is chosen"
    assert fills(panel, "line") == [palette["border"], WHITE], "a groove between the groups"
    menu.close()


def test_a_tool_tip_is_pale_yellow_with_a_black_line(tk_root: tk.Tk) -> None:
    attach(tk_root)
    tip = tooltip.bubble(tk_root, "Save the file")
    tip.deiconify()
    settle(tk_root)
    label = next(child for child in tip.winfo_children() if isinstance(child, tk.Label))
    assert (str(label.cget("background")), str(label.cget("foreground"))) == ("#ffffe1", BLACK)
    assert ("#ffffe1", BLACK, "") in boxes(tk_root)
    tip.destroy()


def test_a_toast_is_a_raised_grey_panel_with_a_plain_disc_for_its_kind(tk_root: tk.Tk) -> None:
    palette = attach(tk_root)
    shown = toast.Toast(tk_root, animated=False)
    shown.show("Saved", kind="success", duration=0)
    settle(tk_root)
    item = shown._shown[0]
    assert (GREY, "", "raised") in boxes(tk_root) and str(item.frame.cget("background")) == GREY
    labels = [child for child in item.frame.winfo_children()[1].winfo_children() if isinstance(child, tk.Label)]
    assert labels and all(reads(str(label.cget("foreground")), GREY) for label in labels)
    assert ("disc" in {key[0] for key in painted(tk_root)}) or (palette["success"], "", "") in boxes(tk_root), "the disc has the colour itself, not a tint of it"
    assert not any(look.blend(tk_root, GREY, palette["success"], 0.12) in key for key in painted(tk_root))


def test_the_chosen_entry_of_a_sidebar_is_white_on_the_selection_colour(tk_root: tk.Tk) -> None:
    attach(tk_root)
    side = navigation.Sidebar(tk_root, [navigation.NavItem("home", "Home", "home", badge="3"), navigation.NavItem("files", "Files", "folder")], value="home")
    side.pack(side="left", fill="y")
    settle(tk_root)
    assert (NAVY, "", "") in boxes(tk_root)
    captions = dict(zip(("3", "Home", "Files"), fills(side.list, "text")))
    assert captions["Home"] == WHITE and captions["Files"] == BLACK and captions["3"] == NAVY, "the badge swaps the two colours"
    side.list.over = "files"
    assert (GREY, "", "") not in drawn(tk_root, side.list.invalidate), "nothing lights up under the pointer in Windows 95"


def test_a_flat_button_is_raised_under_the_pointer_pressed_while_held_and_lies_in_when_checked(tk_root: tk.Tk) -> None:
    palette = attach(tk_root)
    button = overlay.FlatButton(tk_root, "Save", "save")
    button.pack(padx=30, pady=30)
    settle(tk_root)
    assert drawn(tk_root, button.invalidate) == set(), "flat at rest"
    assert drawn(tk_root, lambda: button.event_generate("<Enter>")) == {(GREY, "", "raised")}
    assert drawn(tk_root, lambda: button.event_generate("<ButtonPress-1>", x=4, y=4)) == {(GREY, "", "pressed")}
    button.event_generate("<ButtonRelease-1>", x=4, y=4)
    button.event_generate("<Leave>")
    button.checked = True
    assert drawn(tk_root, button.invalidate) == {(palette["surface_alt"], "", "sunken")}
    assert fills(button, "text") == [BLACK]
    soft = overlay.FlatButton(tk_root, "Undo", kind="soft")
    soft.pack()
    assert (GREY, "", "raised") in drawn(tk_root, soft.invalidate), "a soft one always stands out"


def test_a_stepper_has_square_marks_and_pagination_the_selection_colour(tk_root: tk.Tk) -> None:
    attach(tk_root)
    steps = navigation.Stepper(tk_root, ["Cart", "Address", "Done"], 1)
    steps.pack(fill="x")
    settle(tk_root)
    made = drawn(tk_root, steps.invalidate)
    assert {(WHITE, "", "sunken"), (NAVY, BLACK, ""), (GREY, "", "raised")} <= made, "done, present and to come"
    pager = navigation.Pagination(tk_root, total=100, page_size=20)
    pager.pack(fill="x")
    settle(tk_root)
    assert (NAVY, "", "") in drawn(tk_root, pager.invalidate)
    numbers = [text for text in fills(pager, "text")]
    assert WHITE in numbers and BLACK in numbers
    pager._over = 3
    assert (GREY, "", "raised") in drawn(tk_root, pager.invalidate)


@pytest.mark.parametrize(("style", "bar", "ink"), [("win95", NAVY, WHITE), ("beos", YELLOW, BLACK)])
def test_a_drawer_has_the_title_of_a_window(tk_root: tk.Tk, style: str, bar: str, ink: str) -> None:
    attach(tk_root, style)
    drawer = navigation.Drawer(tk_root, title="Settings", animated=False)
    drawer.open()
    settle(tk_root)
    assert (str(drawer.caption.cget("background")), str(drawer.caption.cget("foreground"))) == (bar, ink)
    assert str(drawer.header.cget("background")) == (bar if style == "win95" else "#d8d8d8"), "a bar in Windows 95, a tab in BeOS"
    assert drawer.close_button.kind == "soft" and str(drawer.body.cget("background")) == (WHITE if style == "win95" else "#d8d8d8")
    theme.attach(tk_root).set_style("modern")
    settle(tk_root)
    assert drawer.close_button.kind == "ghost" and str(drawer.caption.cget("background")) == look.colours(tk_root)["surface"]


def test_the_command_palette_is_a_raised_panel_with_a_field_and_a_chosen_row(tk_root: tk.Tk) -> None:
    attach(tk_root)
    palette = navigation.CommandPalette(tk_root, [navigation.Command("Open", lambda: None, icon="folder", shortcut="Ctrl+O"), navigation.Command("Close", lambda: None)])
    palette.open()
    settle(tk_root)
    assert (GREY, "", "raised") in boxes(tk_root) and str(palette.panel.cget("background")) == GREY
    assert isinstance(palette._field, look.Backing) and str(palette.entry.cget("background")) == WHITE
    assert (NAVY, "", "") in drawn(tk_root, palette.list.invalidate)
    assert WHITE in fills(palette.list, "text") and BLACK in fills(palette.list, "text")
    palette.close()


def test_document_tabs_are_raised_on_the_grey_of_the_window(tk_root: tk.Tk) -> None:
    attach(tk_root)
    tabs = pages.DocumentTabs(tk_root, height=100)
    tabs.pack(fill="both", expand=True)
    for name in ("Notes", "Budget"):
        tabs.add(ttk.Frame(tabs), name)
    settle(tk_root)
    assert str(tabs.strip.cget("background")) == GREY
    made = drawn(tk_root, tabs._restyle)
    assert (GREY, "", "raised") in made and not any(line for _fill, line, _relief in made), "both tabs, without a line around them"
    assert all(str(tab.cget("background")) == GREY for tab in tabs._tabs.values())
    tops = {page is tabs.current: tab.canvas.coords(tab.canvas.find_withtag("all")[0])[1] for page, tab in tabs._tabs.items()}
    assert tops[True] < tops[False], "the chosen tab is taller"


def test_the_title_of_a_panel_that_folds_stands_out_and_a_splitter_is_grey(tk_root: tk.Tk) -> None:
    palette = attach(tk_root)
    part = panes.Collapsible(tk_root, "Details")
    part.pack(fill="x")
    settle(tk_root)
    assert part.backing.relief == "raised" and str(part.header.cget("background")) == GREY
    assert [str(part.backing.itemcget(item, "fill")) for item in part.backing.find_all()][1:3] == [BLACK, WHITE], "the tones of a raised edge"
    split = panes.Panes(tk_root)
    split._lines, split._lit = [tk.Frame(split)], 0
    split._paint_lines()
    assert str(split._lines[0].cget("background")) == palette["text_muted"]


@pytest.mark.parametrize("style", ["win95", "beos"])
def test_a_menu_bar_is_grey_and_its_open_title_shows_it(tk_root: tk.Tk, style: str) -> None:
    palette = attach(tk_root, style)
    holder = tk.Frame(tk_root, background=WHITE)
    holder.pack(fill="both", expand=True)
    bar = window.MenuBar(holder)
    bar.pack(fill="x")
    menu = bar.add_menu("&File", [navigation.MenuItem("New", lambda: None)])
    other = bar.add_menu("&Edit", [navigation.MenuItem("Copy", lambda: None)])
    settle(tk_root)
    assert str(bar.cget("background")) == palette["window"], "grey also on a white panel"
    titles = [menu._title, other._title]
    face = set() if style == "win95" else {(palette["window"], "", "band")}  # flat, or shaded with the bar
    assert drawn(tk_root, titles[0].invalidate) == face
    made = drawn(tk_root, lambda: bar._open(menu)) - face
    if style == "win95":
        assert (GREY, "", "sunken") in made, "pressed in while its menu is open"
        titles[1]._over = True
        assert drawn(tk_root, titles[1].invalidate) == {(GREY, "", "raised")}
    else:
        fill, ink = overlay.chosen(tk_root, palette, menu=True)
        assert (fill, "", "") in made and fills(titles[0], "text") == [ink]
    bar.close()


def test_a_status_bar_has_sunken_panels_and_no_lines_between_them(tk_root: tk.Tk) -> None:
    attach(tk_root)
    holder = tk.Frame(tk_root, background=WHITE)
    holder.pack(fill="both", expand=True)
    bar = window.StatusBar(holder)
    bar.pack(fill="x")
    bar.add_panel("Ready", width="stretch")
    held = bar.add_panel("UTF-8", command=lambda: None)
    settle(tk_root)
    assert str(bar.cget("background")) == GREY and {str(line.cget("background")) for line in (bar._edge, *bar._lines)} == {GREY}
    assert drawn(tk_root, held.invalidate) == {(GREY, "", "sunken")} and fills(held, "text") == [BLACK]
    held._down = True
    assert drawn(tk_root, held.invalidate) == {(GREY, "", "pressed")}


def test_a_splash_screen_is_a_raised_panel_with_room_for_its_bar(tk_root: tk.Tk) -> None:
    attach(tk_root)
    forget(tk_root)
    splash = window.SplashScreen(tk_root, "Ledger", "Reading", min_ms=0)
    settle(tk_root)
    assert (GREY, "", "raised") in boxes(tk_root) and (GREY, "", "sunken") in boxes(tk_root), "the panel and the trough of its bar"
    assert splash._bar.winfo_height() >= look.px(tk_root, feedback.CLASSIC_BAR)
    splash.close()
    settle(tk_root)


@pytest.mark.parametrize("style", ["win95", "beos"])
def test_the_title_of_a_docked_panel_shows_whether_it_is_the_active_one(tk_root: tk.Tk, style: str) -> None:
    palette = attach(tk_root, style)
    area = docking.DockArea(tk_root, animated=False)
    area.pack(fill="both", expand=True)
    area.add("files", "Files", lambda body: tk.Text(body, width=10, height=4), side="left", icon="folder", size=200)
    area.add("more", "More", lambda body: tk.Text(body, width=10, height=4), side="tabs", beside="files")
    settle(tk_root)
    header = area._header_of("files")
    assert header is not None
    for lit in (False, True):
        fill, ink = overlay.title_colours(tk_root, palette, lit)
        made = drawn(tk_root, lambda lit=lit: (header.show(header.names, header.front, lit), header.invalidate()))
        texts = fills(header, "text")
        if style == "win95":
            assert header.backdrop() == fill and str(header.cget("background")) == fill and texts[0] == ink
            assert all(reads(text, fill) for text in texts), "the title in front and the one behind it"
            assert header.buttons["close"].kind == "soft"
        else:
            assert header.backdrop() == palette["window"] and (fill, "", "raised") in made and texts[0] == ink and reads(ink, fill)
            assert header.buttons["close"].kind == "ghost"
    assert overlay.title_colours(tk_root, palette, True)[0] == (NAVY if style == "win95" else YELLOW)


def test_the_tabs_of_hidden_panels_and_the_guides_are_small_buttons(tk_root: tk.Tk) -> None:
    palette = attach(tk_root)
    area = docking.DockArea(tk_root, animated=False)
    area.pack(fill="both", expand=True)
    area.add("files", "Files", lambda body: tk.Text(body, width=10, height=4), side="left", size=200)
    settle(tk_root)
    area._toggle_pin("files")
    settle(tk_root)
    strip = next(child for child in area.winfo_children() if isinstance(child, docking._Strip) and child.names)
    assert (GREY, "", "raised") in drawn(tk_root, strip.invalidate) and fills(strip, "text") == [BLACK]
    guide = docking._Guide(area, "left", "")
    guide.place(x=0, y=0)
    assert (GREY, "", "raised") in drawn(tk_root, guide.invalidate)
    guide.lit = True
    assert (palette["surface_alt"], "", "pressed") in drawn(tk_root, guide.invalidate)


def test_a_popover_is_a_white_note_with_a_dark_line_and_no_arrow(tk_root: tk.Tk) -> None:
    attach(tk_root)
    button = tk.Button(tk_root, text="Share")
    button.pack(pady=40)
    settle(tk_root)
    panel = popover.Popover(button)
    tk.Label(panel.body, text="Share this file").pack()
    forget(tk_root)
    panel.open()
    settle(tk_root)
    assert (WHITE, BLACK, "") in boxes(tk_root)
    assert not [key for key in painted(tk_root) if key[0] in ("polygon", "strokes")], "the arrow is left out"
    panel.close()


@pytest.mark.parametrize("style", ["win95", "beos"])
def test_a_dialog_is_a_raised_panel_and_leaves_its_title_to_the_desktop(tk_root: tk.Tk, style: str) -> None:
    palette = attach(tk_root, style)
    modal = dialogs._Modal(tk_root, "Rename")
    label = ttk.Label(modal.body, text="New name")
    label.pack()
    modal.popup()
    settle(tk_root)
    assert (palette["window"], "", "raised") in boxes(tk_root) and modal.title() == "Rename"
    assert [child for child in modal.winfo_children() if isinstance(child, tk.Label)] == [], "a second title inside the window would repeat the desktop's"
    assert int(modal.body.pack_info()["padx"]) == theme.attach(tk_root).px(3)
    theme.attach(tk_root).set_style("modern")
    settle(tk_root)
    assert modal._edge is None and int(modal.body.pack_info()["padx"]) == 0
    modal.dismiss()


@pytest.mark.parametrize(("style", "trough", "blocks"), [("win95", GREY, True), ("beos", WHITE, False)])
def test_a_progress_bar_lies_in_a_trough(tk_root: tk.Tk, style: str, trough: str, blocks: bool) -> None:
    palette = attach(tk_root, style)
    bar = feedback.ProgressBar(tk_root, 50)
    bar.pack(fill="x", padx=20, pady=20)
    settle(tk_root)
    bar._shown = 0.5
    assert drawn(tk_root, bar.invalidate) == {(trough, "", "sunken")}
    done = bar.find_withtag("done")
    assert (len(done) > 5) is blocks and len(done) >= 1 and {str(bar.itemcget(item, "fill")) for item in done} == {palette["accent"] if blocks else "#3296ff"}
    assert bar.winfo_height() >= look.px(tk_root, feedback.CLASSIC_BAR)
    right = max(bar.coords(item)[2] for item in done)
    assert abs(right - bar.winfo_width() / 2) <= look.px(tk_root, 12), "half of the trough is filled"
    bar.configure(state="disabled")
    settle(tk_root)
    assert {str(bar.itemcget(item, "fill")) for item in bar.find_withtag("done")} == {palette["text_disabled"]}


def test_an_alert_is_a_raised_grey_panel_and_a_chip_a_small_button(tk_root: tk.Tk) -> None:
    palette = attach(tk_root)
    alert = feedback.Alert(tk_root, "Storage is almost full", "Two gigabytes are left.", "warning", closable=True)
    alert.pack(fill="x")
    settle(tk_root)
    assert (GREY, "", "raised") in drawn(tk_root, alert.invalidate) and alert.inside == GREY
    assert all(reads(ink, GREY) for ink in fills(alert, "text"))
    chip = feedback.Chip(tk_root, "Paid", "check", "success", selectable=True)
    chip.pack()
    settle(tk_root)
    assert drawn(tk_root, chip.invalidate) == {(GREY, "", "raised")}
    assert fills(chip, "text") == [BLACK] and [str(chip.itemcget(item, "fill")) for item in chip.find_withtag("kind")] == [palette["success"]]
    chip.value = True
    assert drawn(tk_root, chip.invalidate) == {(palette["surface_alt"], "", "sunken")}
    off = feedback.Chip(tk_root, "Late", kind="danger", state="disabled")
    off.pack()
    settle(tk_root)
    assert not off.find_withtag("kind") and fills(off, "text") == [palette["text_disabled"]]


def test_a_skeleton_follows_the_corners_of_the_style_and_an_area_has_no_see_through_colour(tk_root: tk.Tk) -> None:
    palette = attach(tk_root)
    bones = feedback.Skeleton(tk_root, lines=2)
    bones.pack(fill="x")
    settle(tk_root)
    assert {part[4] for part in bones._parts} == {0}
    forget(tk_root)
    line = feedback.Sparkline(tk_root, (1, 3, 2, 5), "area", "success")
    line.pack()
    settle(tk_root)
    shapes = [key for key in painted(tk_root) if key[0] == "polygon"]
    assert shapes and all(palette["surface_alt"] in key and 0.16 not in key for key in shapes)


def test_a_light_and_a_display_lie_in_the_panel(tk_root: tk.Tk) -> None:
    palette = attach(tk_root)
    lamp = indicators.Led(tk_root, True, "danger", "Failed")
    lamp.pack()
    settle(tk_root)
    assert drawn(tk_root, lamp.invalidate) == {(palette["danger"], "", "sunken")}, "one disc, without a glow around it"
    assert fills(lamp, "text") == [BLACK]
    lamp.value = False
    made = drawn(tk_root, lamp.invalidate)
    assert len(made) == 1 and next(iter(made))[2] == "sunken" and next(iter(made))[0] != palette["danger"]
    display = indicators.SevenSegment(tk_root, "12", 3)
    display.pack()
    settle(tk_root)
    assert (WHITE, "", "sunken") in drawn(tk_root, display.invalidate)


def test_the_cards_have_wells_and_marks_without_tints(tk_root: tk.Tk) -> None:
    palette = attach(tk_root)
    stat = cards.StatCard(tk_root, "Revenue", "$48,290", delta=12.4, icon="chart")
    stat.pack()
    line = cards.Timeline(tk_root, [{"title": "Paid", "status": "success"}])
    line.pack()
    empty = cards.EmptyState(tk_root, "folder", "No projects yet")
    empty.pack()
    settle(tk_root)
    forget(tk_root)
    for widget in (line, empty, *[child for child in stat.winfo_children() if isinstance(child, cards._StatFace)]):
        widget.invalidate()
    settle(tk_root)
    made = boxes(tk_root)
    assert (GREY, "", "sunken") in made, "the well of an icon"
    tints = {look.blend(tk_root, WHITE, palette["success"], share) for share in (0.1, 0.2)}
    assert not tints & {fill for fill, _line, _relief in made}
    assert (palette["success"], "", "") in made


def test_the_two_colours_of_the_colour_dialog_lie_in_a_box(tk_root: tk.Tk) -> None:
    attach(tk_root)
    compare = choosers._Compare(tk_root, ("#ff0000", 1.0), 200, lambda: None)
    compare.pack()
    settle(tk_root)
    assert ("", "", "sunken") in drawn(tk_root, compare.invalidate)


@pytest.mark.parametrize(("style", "ground"), [("modern", WHITE), ("win95", WHITE), ("beos", "#d8d8d8")])
def test_a_card_is_grey_in_beos_and_what_stands_on_it_agrees(tk_root: tk.Tk, style: str, ground: str) -> None:
    theme.attach(tk_root, {"style": style, "mode": "light"})
    card = cards.Card(tk_root, title="Order", subtitle="1001")
    card.pack()
    label = ttk.Label(card.body, text="Total", style="Surface.TLabel")
    tk_root.update()
    lookup = ttk.Style(tk_root).lookup
    assert {str(lookup(name, "background")) for name in ("Surface.TFrame", "Surface.TLabel", "Title.TLabel", "Muted.TLabel")} == {ground}
    assert look.behind(label) == ground and overlay.fill_of(card) == ground


@pytest.mark.parametrize("style", ["win95", "beos"])
@pytest.mark.parametrize("orient", ["vertical", "horizontal"])
def test_a_classic_scroll_bar_has_arrows_that_scroll_and_a_thumb_to_drag(tk_root: tk.Tk, style: str, orient: str) -> None:
    kit = theme.attach(tk_root, {"mode": "light"})
    tk_root.deiconify()
    asked: list[tuple[str, ...]] = []
    bar = ttk.Scrollbar(tk_root, orient=orient, command=lambda *how: asked.append(how))
    upright = orient == "vertical"
    bar.place(x=0, y=0, **({"height": 200} if upright else {"width": 200}))
    bar.set(0.4, 0.6)
    tk_root.update()

    def part(along: int) -> str:
        return str(bar.identify(*((5, along) if upright else (along, 5))))

    assert part(100).endswith("thumb") and "arrow" not in part(3) + part(196), "no arrows in the modern style"
    kit.set_style(style)
    tk_root.update()
    assert part(3).endswith("uparrow" if upright else "leftarrow") and part(196).endswith("downarrow" if upright else "rightarrow")
    assert part(100).endswith("thumb") and part(30).endswith("trough")
    for along in (3, 196):
        bar.event_generate("<ButtonPress-1>", x=5 if upright else along, y=along if upright else 5)
        bar.event_generate("<ButtonRelease-1>", x=5 if upright else along, y=along if upright else 5)
    assert [how[:2] for how in asked] == [("scroll", "-1"), ("scroll", "1")]
    kit.set_style("modern")
    tk_root.update()
    assert part(3) and "arrow" not in part(3)


def test_the_menu_bar_of_beos_is_shaded_from_edge_to_edge_and_flat_in_the_other_styles(tk_root: tk.Tk) -> None:
    kit = theme.attach(tk_root, {"style": "beos"})
    tk_root.deiconify()
    bar = window.MenuBar(tk_root)
    bar.add_menu("&File")
    bar.pack(fill="x")
    settle(tk_root)
    shade, title = bar._ground.__dict__["_shade"], bar._menus[0]._title
    assert shade.height() == bar.winfo_height() and shade.width() >= bar.winfo_width()
    column = [shade.get(20, row)[0] for row in range(2, shade.height() - 2)]
    assert column == sorted(column, reverse=True) and column[0] - column[-1] > 10, "lighter at the top"
    assert title.__dict__["_shade"].height() == bar.winfo_height(), "the title continues the face of the bar"
    tk_root.geometry("900x200")
    settle(tk_root)
    assert bar.winfo_width() > 800 and bar._ground.__dict__["_shade"].width() >= bar.winfo_width(), "the face grows with the window"
    kit.set_style("win95")
    settle(tk_root)
    assert not bar._ground.winfo_ismapped()
