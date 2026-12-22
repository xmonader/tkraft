"""Dockable panels: the layout, dragging, floating windows, auto-hide, the keyboard and saved layouts."""

import copy
import json
import tkinter as tk
from tkinter import ttk

import pytest

from tkraft import docking, look, theme
from tkraft.docking import CENTRAL, DockArea, cap_widths, share_out

TESTS_PER_PART = 12


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    errors: list[object] = []
    tk_root.report_callback_exception = lambda *error: errors.append(error)  # type: ignore[method-assign]
    tk_root.deiconify()
    tk_root.geometry("900x600+20+20")
    tk_root.update()
    yield tk_root
    assert errors == []


def settle(widget: tk.Misc, rounds: int = 6) -> None:
    for _ in range(rounds):
        widget.update_idletasks()
        widget.update()


def text_panel(body: tk.Frame) -> tk.Text:
    return tk.Text(body, undo=True, width=10, height=4)


def make(window: tk.Tk, **options: object) -> DockArea:
    area = DockArea(window, animated=False, **options)  # type: ignore[arg-type]
    area.pack(fill="both", expand=True)
    area.editor = tk.Text(area.central, width=10, height=4)  # type: ignore[attr-defined]
    area.editor.pack(fill="both", expand=True)  # type: ignore[attr-defined]
    area.add("files", "Files", text_panel, side="left", icon="folder", size=200)
    area.add("props", "Properties", text_panel, side="right", size=220)
    area.add("output", "Output", text_panel, side="bottom", size=150)
    area.add("errors", "Problems", text_panel, side="tabs", beside="output")
    settle(window)
    return area


def text_of(area: DockArea, key: str) -> tk.Text:
    return area.body(key).winfo_children()[0]  # type: ignore[return-value]


def box(widget: tk.Misc) -> tuple[int, int, int, int]:
    left, top = widget.winfo_rootx(), widget.winfo_rooty()
    return left, top, left + widget.winfo_width(), top + widget.winfo_height()


def focus(area: DockArea, widget: tk.Misc) -> None:
    widget.focus_force()
    settle(area)
    assert area.focus_get() is widget


# -- pointer -------------------------------------------------------------------------------------------------------


def spot(area: DockArea, key: str) -> tuple[docking._Header, int, int]:
    header = area._header_of(key)
    assert header is not None
    left, right = next((left, right) for left, right, name in header._spots if name == key)
    return header, (left + right) // 2, header.winfo_height() // 2


def pull(area: DockArea, key: str, x: int, y: int) -> docking._Header:
    """Press on a title and move to a place on the screen."""
    header, at_x, at_y = spot(area, key)
    header.event_generate("<ButtonPress-1>", x=at_x, y=at_y)
    move(header, x, y)
    return header


def move(header: tk.Misc, x: int, y: int, kind: str = "<B1-Motion>") -> None:
    header.event_generate(kind, x=x - header.winfo_rootx(), y=y - header.winfo_rooty())
    settle(header)


def middle(widget: tk.Misc) -> tuple[int, int]:
    left, top, right, bottom = box(widget)
    return (left + right) // 2, (top + bottom) // 2


def aim(area: DockArea, header: tk.Misc, side: str, beside: str = "") -> None:
    assert area._drag is not None
    guide = next(guide for guide in area._drag.guides if (guide.side, guide.beside) == (side, beside))
    move(header, *middle(guide))


def drop(header: tk.Misc, x: int, y: int) -> None:
    move(header, x, y, "<ButtonRelease-1>")


def drag_to(area: DockArea, key: str, over: tk.Misc, side: str, beside: str = "") -> None:
    header = pull(area, key, *middle(over))
    aim(area, header, side, beside)
    guide = area._drag.target  # type: ignore[union-attr]
    drop(header, *middle(guide))  # type: ignore[arg-type]


# -- sizes ---------------------------------------------------------------------------------------------------------


def test_sizes_keep_the_centre_at_its_minimum_and_always_fill_the_room() -> None:
    assert share_out([200, 0, 300], [50, 200, 50], 1000, 1) == [200, 500, 300]
    assert share_out([400, 0, 400], [50, 200, 50], 700, 1) == [250, 200, 250]
    assert share_out([400, 0], [100, 200], 220, 1) == [20, 200]
    assert share_out([1, 3], [0, 0], 400) == [100, 300]
    assert share_out([1, 9], [80, 0], 400) == [80, 320]
    assert share_out([1, 1], [100, 300], 200) == [50, 150]
    for room in (0, 1, 7, 333):
        assert sum(share_out([0.3, 0.3, 0.4], [10, 20, 30], room)) == room


def test_long_tabs_are_cut_before_short_ones() -> None:
    assert cap_widths([50, 60], 200, 40) == [50, 60]
    assert cap_widths([50, 300, 300], 250, 40) == [50, 100, 100]
    assert cap_widths([50, 300], 60, 40) == [40, 40]


# -- the layout ---------------------------------------------------------------------------------------------------------


def test_panels_take_their_sides_and_sizes(window: tk.Tk) -> None:
    area = make(window)
    files, props, output, centre = (box(widget) for widget in (area.panel("files"), area.panel("props"), area.panel("output"), area.central))
    assert files[2] < centre[0] and centre[2] < props[0] and centre[3] < output[1]
    assert abs(files[2] - files[0] - 200) < 10 and abs(props[2] - props[0] - 220) < 10
    assert output[2] - output[0] > 880, "the last side that was opened has the whole length"
    assert area.panel("output").winfo_ismapped() and not area.panel("errors").winfo_ismapped(), "the first tab stays in front"


def test_a_second_panel_at_a_side_shares_it(window: tk.Tk) -> None:
    area = make(window)
    before = box(area.central)
    area.add("outline", "Outline", side="left")
    settle(window)
    files, outline = box(area.panel("files")), box(area.panel("outline"))
    assert files[0] == outline[0] and files[2] == outline[2] and files[3] < outline[1]
    assert box(area.central) == before


def test_sizes_keep_their_share_and_the_centre_its_minimum(window: tk.Tk) -> None:
    area = make(window, central_minsize=(300, 100))
    share = area.panel("files").winfo_width() / area.winfo_width()
    window.geometry("1200x700")
    settle(window)
    assert abs(area.panel("files").winfo_width() / area.winfo_width() - share) < 0.02
    window.geometry("420x300")
    settle(window)
    assert area.central.winfo_width() == 300
    window.geometry("120x90")
    settle(window)
    window.geometry("900x600")
    settle(window)
    assert abs(area.panel("files").winfo_width() / area.winfo_width() - share) < 0.01, "a small window does not spoil the sizes"


def test_a_splitter_follows_the_pointer_and_stops_at_the_minimum(window: tk.Tk) -> None:
    area = make(window)
    index = next(index for index, cut in enumerate(area._plan.cuts) if cut.split.flat and cut.before == 0)
    sash, wide = area._sashes[index], area.panel("files").winfo_width()
    x, y = middle(sash)
    sash.event_generate("<ButtonPress-1>", x=4, y=50)
    start = sash.winfo_rootx() + 4
    move(sash, start + 60, y)
    assert area.panel("files").winfo_width() == wide + 60
    move(sash, start + 3000, y)
    assert area.central.winfo_width() == 200
    move(sash, start - 3000, y)
    sash.event_generate("<ButtonRelease-1>", x=4, y=50)
    assert area.panel("files").winfo_width() == 120


def test_dock_moves_a_panel_to_every_side_and_into_tabs(window: tk.Tk) -> None:
    area = make(window)
    for side, checks in {"left": lambda a, b: a[2] < b[0], "right": lambda a, b: a[0] > b[2], "top": lambda a, b: a[3] < b[1], "bottom": lambda a, b: a[1] > b[3]}.items():
        area.dock("props", side)
        settle(window)
        assert checks(box(area.panel("props")), box(area.central)), side
        area.dock("props", side, beside="files")
        settle(window)
        assert checks(box(area.panel("props")), box(area.panel("files"))), f"{side} of files"
        area.dock("props", side, beside=CENTRAL)
        settle(window)
        assert checks(box(area.panel("props")), box(area.central)), f"{side} of the centre"
    area.dock("props", "tabs", beside="files")
    settle(window)
    assert area.panel("props").winfo_ismapped() and not area.panel("files").winfo_ismapped()
    assert sorted(area.panels()) == ["errors", "files", "output", "props"]


def test_bad_arguments_name_the_argument(window: tk.Tk) -> None:
    area = make(window)
    for call, name in (
        (lambda: area.add("files", "Again"), "key"), (lambda: area.add("", "x"), "key"), (lambda: area.add(CENTRAL, "x"), "key"),
        (lambda: area.add("x", "x", side="middle"), "side"), (lambda: area.add("x", "x", side="tabs"), "beside"),
        (lambda: area.add("x", "x", beside="nobody"), "beside"), (lambda: area.add("x", "x", icon="nothing"), "icon"),
        (lambda: area.add("x", "x", 5), "build_or_widget"), (lambda: area.add("x", "x", tk.Frame(window)), "build_or_widget"),
        (lambda: area.add("x", "x", minsize=(1,)), "minsize"), (lambda: area.add("x", "x", size=-1), "size"),
        (lambda: area.show("nobody"), "key"), (lambda: area.dock("files", "tabs"), "beside"), (lambda: area.dock("files", "left", "files"), "beside"),
        (lambda: area.auto_hide("files", "tabs"), "side"), (lambda: area.float("files", x="a"), "x"),  # type: ignore[arg-type]
    ):
        with pytest.raises(ValueError, match=name):
            call()
    assert sorted(area.panels()) == ["errors", "files", "output", "props"]


def test_contents_come_from_a_function_a_class_or_a_widget_in_the_body(window: tk.Tk) -> None:
    area = make(window)
    label = tk.Label(area.body("ready"), text="ready")
    area.add("ready", "Ready", label)
    area.add("class", "Class", ttk.Treeview)
    settle(window)
    assert label.winfo_ismapped() and area.body("class").winfo_children()[0].winfo_ismapped()

    def broken(_body: tk.Frame) -> None:
        raise RuntimeError("no contents")

    with pytest.raises(RuntimeError):
        area.add("broken", "Broken", broken)
    assert "broken" not in area.panels()
    area.add("broken", "Repaired")


# -- showing and hiding -------------------------------------------------------------------------------------------------


def test_a_hidden_panel_comes_back_to_its_place(window: tk.Tk) -> None:
    area = make(window)
    before, centre = box(area.panel("files")), box(area.central)
    area.hide("files")
    settle(window)
    assert not area.is_visible("files") and not area.panel("files").winfo_ismapped()
    assert box(area.central)[0] < centre[0], "the centre takes the room"
    area.show("files")
    settle(window)
    assert area.is_visible("files") and box(area.panel("files")) == before and box(area.central) == centre


def test_close_asks_and_the_close_button_uses_it(window: tk.Tk) -> None:
    area = make(window)
    asked: list[str] = []
    area.on_close = lambda key: asked.append(key) or key != "files"
    for key in ("files", "props"):
        header = area._header_of(key)
        assert header is not None
        header.buttons["close"].invoke()
    settle(window)
    assert asked == ["files", "props"] and area.is_visible("files") and not area.is_visible("props")
    assert area.close("files") is False


def test_a_panel_without_a_close_button_cannot_be_closed_by_the_user(window: tk.Tk) -> None:
    area = make(window)
    area.add("fixed", "Fixed", side="right", closable=False)
    settle(window)
    header = area._header_of("fixed")
    assert header is not None and not header.buttons["close"].winfo_ismapped()
    header.focus_force()
    header.event_generate("<Delete>")
    assert area.is_visible("fixed") and "Close" not in [item.text for item in area._menu_of("fixed") if item != "-"]


def test_remove_and_destroy_take_a_panel_away(window: tk.Tk) -> None:
    area = make(window)
    area.float("props")
    settle(window)
    area.remove("props")
    area.panel("files").destroy()
    settle(window)
    assert area.panels() == ["output", "errors"]
    area.add("files", "Files")
    settle(window)
    assert area.panel("files").winfo_ismapped()


# -- floating --------------------------------------------------------------------------------------------------------------


def test_floating_keeps_the_contents_and_the_keyboard(window: tk.Tk) -> None:
    area = make(window)
    text = text_of(area, "files")
    text.insert("1.0", "first\nsecond")
    text.edit_separator()
    text.insert("2.3", "XY")
    text.mark_set("insert", "2.4")
    focus(area, text)
    for _ in range(3):
        area.float("files")
        settle(window)
        assert area.mode("files") == "floating" and text.winfo_toplevel() is area.panel("files") and text.winfo_viewable()
        assert area.focus_get() is text
        area.dock("files")
        settle(window)
        assert text.winfo_toplevel() is window and text.winfo_viewable() and area.focus_get() is text
    assert text.get("1.0", "end-1c") == "first\nsecXYond" and text.index("insert") == "2.4"
    text.edit_undo()
    assert text.get("1.0", "end-1c") == "first\nsecond"


def test_floating_another_panel_leaves_the_keyboard_alone(window: tk.Tk) -> None:
    area = make(window)
    lost: list[int] = []
    focus(area, area.editor)
    area.editor.bind("<FocusOut>", lambda _event: lost.append(1))
    area.dock("props", "left")
    area.dock("files", "bottom", beside="props")
    settle(window)
    assert lost == [], "docked panels move without touching the keyboard"
    area.float("files")
    settle(window)
    assert area.focus_get() is area.editor


def test_a_treeview_keeps_its_selection_and_shortcuts_reach_a_floating_panel(window: tk.Tk) -> None:
    area = make(window)
    tree = ttk.Treeview(area.body("tree"))
    area.add("tree", "Tree", tree)
    tree.insert("", "end", iid="a", open=True)
    tree.insert("a", "end", iid="b")
    tree.selection_set("b")
    saved: list[int] = []
    window.bind("<Control-s>", lambda _event: saved.append(1))
    area.float("tree")
    settle(window)
    focus(area, tree)
    tree.event_generate("<Control-s>")
    assert tree.selection() == ("b",) and tree.item("a", "open") and saved == [1]
    area.dock("tree")
    settle(window)
    tree.event_generate("<Control-s>")
    assert saved == [1, 1] and tree.bindtags().count(".") == 1 and str(area.panel("tree")) not in tree.bindtags()


def test_the_window_close_button_hides_the_panel_and_show_floats_it_again(window: tk.Tk) -> None:
    area = make(window)
    area.float("files", 100, 120)
    settle(window)
    panel = area.panel("files")
    assert (panel.winfo_rootx(), panel.winfo_rooty()) == (100, 120)
    window.tk.call(*window.tk.splitlist(panel.wm_protocol("WM_DELETE_WINDOW")))
    settle(window)
    assert not area.is_visible("files")
    area.show("files")
    settle(window)
    assert area.mode("files") == "floating" and (panel.winfo_rootx(), panel.winfo_rooty()) == (100, 120)


def test_closing_the_program_with_everything_open_raises_nothing(window: tk.Tk) -> None:
    area = make(window)
    area.float("files")
    area.auto_hide("props")
    area.activate("props")
    pull(area, "output", *middle(area.central))
    window.destroy()


def test_a_destroyed_area_leaves_the_window_alone(window: tk.Tk) -> None:
    area = make(window)
    area.float("files")
    settle(window)
    area.destroy()
    window.event_generate("<F6>")
    settle(window)
    make(window)


# -- dragging -------------------------------------------------------------------------------------------------------------


def test_drag_to_a_side_of_the_area_and_of_a_panel(window: tk.Tk) -> None:
    area = make(window)
    drag_to(area, "files", area.central, "right")
    settle(window)
    assert box(area.panel("files"))[0] > box(area.panel("props"))[2]
    drag_to(area, "files", area.panel("props"), "top", "props")
    settle(window)
    files, props = box(area.panel("files")), box(area.panel("props"))
    assert files[0] == props[0] and files[3] < props[1]


def test_the_preview_shows_where_the_panel_lands(window: tk.Tk) -> None:
    area = make(window)
    for side, beside, over in (("left", CENTRAL, "central"), ("bottom", "props", "props"), ("tabs", "output", "output"), ("top", "", "central")):
        header = pull(area, "files", *middle(area.central if over == "central" else area.panel(over)))
        aim(area, header, side, beside)
        drag = area._drag
        assert drag is not None and drag.preview is not None and drag.preview.winfo_ismapped()
        promised = area._places[drag.preview]
        drop(header, *middle(drag.target))  # type: ignore[arg-type]
        settle(window)
        assert area._plan.groups[area._tree.leaf("files")] == promised, side
        assert area._drag is None and not [child for child in area.winfo_children() if isinstance(child, (docking._Guide, docking._Preview))]


def test_drag_into_tabs_and_out_again(window: tk.Tk) -> None:
    area = make(window)
    drag_to(area, "files", area.panel("output"), "tabs", "output")
    settle(window)
    header = area._header_of("files")
    assert header is not None and header.names == ["output", "errors", "files"] and header.front == "files"
    header = pull(area, "errors", window.winfo_rootx() + 1000, 300)
    drop(header, window.winfo_rootx() + 1000, 300)
    settle(window)
    assert area.mode("errors") == "floating" and abs(area.panel("errors").winfo_rootx() - 1000) < 100


def test_drag_a_floating_panel_back(window: tk.Tk) -> None:
    area = make(window)
    area.float("files", 950, 100)
    settle(window)
    size = area.panel("files").winfo_height()
    header = pull(area, "files", 1000, 400)
    drop(header, 1000, 400)
    settle(window)
    assert area.mode("files") == "floating" and area.panel("files").winfo_rooty() > 300 and area.panel("files").winfo_height() == size
    drag_to(area, "files", area.central, "bottom", CENTRAL)
    settle(window)
    assert area.mode("files") == "docked" and box(area.panel("files"))[1] > box(area.central)[3]
    area.float("files")
    settle(window)
    assert area.panel("files").winfo_height() == size, "folded for the drag, it is not remembered as that small"


@pytest.mark.parametrize("floating", [False, True])
def test_escape_cancels_a_drag(window: tk.Tk, floating: bool) -> None:
    area = make(window)
    focus(area, area.editor)
    if floating:
        area.float("files", 950, 100)
        settle(window)
    tags, before, place = area.editor.bindtags(), area.layout(), box(area.panel("files"))
    header = pull(area, "files", *middle(area.central))
    aim(area, header, "right", CENTRAL)
    area.editor.event_generate("<Escape>")
    settle(window)
    drop(header, *middle(area.central))
    settle(window)
    assert area.layout() == before and box(area.panel("files")) == place
    assert area._drag is None and area.editor.bindtags() == tags and area.focus_get() is area.editor


def test_a_small_movement_is_a_click_that_gives_the_keyboard(window: tk.Tk) -> None:
    area = make(window)
    header, x, y = spot(area, "errors")
    header.event_generate("<ButtonPress-1>", x=x, y=y)
    header.event_generate("<B1-Motion>", x=x + 2, y=y)
    header.event_generate("<ButtonRelease-1>", x=x + 2, y=y)
    settle(window)
    assert area.mode("errors") == "docked" and area.panel("errors").winfo_ismapped() and area.focus_get() is text_of(area, "errors")


def test_tabs_are_sorted_by_dragging_and_escape_undoes_it(window: tk.Tk) -> None:
    area = make(window)
    focus(area, area.editor)
    header, x, y = spot(area, "output")
    other = spot(area, "errors")[1]
    header.event_generate("<ButtonPress-1>", x=x, y=y)
    header.event_generate("<B1-Motion>", x=other + 20, y=y)
    settle(window)
    assert header.names == ["errors", "output"] and area._drag is not None and area._drag.guides == []
    area.editor.event_generate("<Escape>")
    settle(window)
    assert header.names == ["output", "errors"]


def test_a_double_click_floats_and_docks(window: tk.Tk) -> None:
    area = make(window)
    place = box(area.panel("files"))
    for mode in ("floating", "docked"):
        header, x, y = spot(area, "files")
        for sequence in ("<ButtonPress-1>", "<ButtonRelease-1>", "<ButtonPress-1>", "<ButtonRelease-1>"):
            header.event_generate(sequence, x=x, y=y)
        settle(window)
        assert area.mode("files") == mode
    assert box(area.panel("files")) == place


def test_removing_the_dragged_panel_ends_the_drag(window: tk.Tk) -> None:
    area = make(window)
    header = pull(area, "files", *middle(area.central))
    area.remove("files")
    settle(window)
    assert area._drag is None and header.winfo_exists() == 0


def test_moving_over_the_same_place_makes_no_new_guides(window: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    area = make(window)
    x, y = middle(area.central)
    header = pull(area, "files", x + 100, y + 60)
    made: list[int] = []
    monkeypatch.setattr(area, "_make_guides", lambda *_args: made.append(1))
    for step in range(20):
        move(header, x + 100 + step, y + 60)
    assert made == []


# -- auto-hide -------------------------------------------------------------------------------------------------------------


def test_an_auto_hidden_panel_slides_out_on_a_click_and_leaves_with_the_keyboard(window: tk.Tk) -> None:
    area = make(window)
    area.auto_hide("files")
    settle(window)
    strip, panel = area._strips["left"], area.panel("files")
    assert area.mode("files") == "auto" and strip.winfo_ismapped() and not panel.winfo_ismapped()
    centre = box(area.central)
    strip.event_generate("<ButtonPress-1>", x=10, y=20)
    settle(window)
    assert panel.winfo_ismapped() and area.focus_get() is text_of(area, "files")
    assert box(panel)[2] > centre[0] and box(area.central) == centre, "it lies over the centre"
    area.editor.focus_set()
    settle(window)
    assert not panel.winfo_ismapped() and area.focus_get() is area.editor
    area.dock("files")
    settle(window)
    assert panel.winfo_ismapped() and not strip.winfo_ismapped()


def test_the_strip_opens_panels_from_the_keyboard(window: tk.Tk) -> None:
    area = make(window)
    area.add("outline", "Outline", text_panel, side="left")
    for key in ("files", "outline"):
        area.auto_hide(key)
    settle(window)
    strip = area._strips["left"]
    focus(area, strip)
    assert area.panel("files").winfo_ismapped()
    strip.event_generate("<Down>")
    settle(window)
    assert area.panel("outline").winfo_ismapped() and not area.panel("files").winfo_ismapped() and area.focus_get() is strip
    strip.event_generate("<Return>")
    settle(window)
    assert area.focus_get() is text_of(area, "outline")
    text_of(area, "outline").event_generate("<Escape>")
    settle(window)
    assert not area.panel("outline").winfo_ismapped() and area.focus_get() is area.editor


def test_a_click_beside_an_open_panel_folds_it(window: tk.Tk) -> None:
    area = make(window)
    area.auto_hide("props")
    area.activate("props")
    settle(window)
    assert area.panel("props").winfo_ismapped()
    area.panel("props").header.event_generate("<ButtonPress-3>", x=5, y=5)  # type: ignore[union-attr]
    settle(window)
    assert area.panel("props").winfo_ismapped(), "its own menu does not close it"
    area._header_of("files").menu.close()  # type: ignore[union-attr]
    area.central.event_generate("<ButtonPress-1>", x=5, y=5)
    settle(window)
    assert not area.panel("props").winfo_ismapped()


def test_the_slide_is_animated_and_survives_being_interrupted(window: tk.Tk) -> None:
    area = make(window)
    area.animated = True
    area.auto_hide("files")
    settle(window)
    area.activate("files")
    assert area._sliding is not None and area._reach < 1
    area.hide("files")
    settle(window)
    assert area._sliding is None and not area.panel("files").winfo_ismapped()


# -- the keyboard -----------------------------------------------------------------------------------------------------------


def test_f6_goes_round_the_panels_and_back(window: tk.Tk) -> None:
    area = make(window)
    area.float("props")
    settle(window)
    focus(area, area.editor)
    for key in ("files", "output", "props"):
        area.focus_get().event_generate("<F6>")
        settle(window)
        assert area.focus_get() is text_of(area, key)
    area.focus_get().event_generate("<F6>")
    settle(window)
    assert area.focus_get() is area.editor
    area.focus_get().event_generate("<Shift-F6>")
    settle(window)
    assert area.focus_get() is text_of(area, "props")


def test_the_menu_makes_every_move(window: tk.Tk) -> None:
    area = make(window)

    def choose(key: str, *texts: str) -> None:
        items = area._menu_of(key)
        for text in texts:
            item = next(item for item in items if item != "-" and item.text == text)
            items = item.items
        item.command()
        settle(window)

    choose("files", "Float")
    assert area.mode("files") == "floating"
    choose("files", "Dock right")
    assert area._tree.side_of("files") == "right"
    choose("files", "Dock beside", "Above Properties")
    assert box(area.panel("files"))[3] < box(area.panel("props"))[1]
    choose("files", "Dock as a tab of", "Problems")
    assert area._tree.leaf("files") is area._tree.leaf("errors")
    choose("files", "Auto-hide")
    assert area.mode("files") == "auto"
    choose("files", "Dock")
    choose("files", "Close")
    assert not area.is_visible("files")


def test_the_title_opens_its_menu_by_key_and_keeps_the_keyboard(window: tk.Tk) -> None:
    area = make(window)
    header = area._header_of("files")
    assert header is not None
    focus(area, header)
    header.event_generate("<Return>")
    settle(window)
    assert header.menu.is_open
    area.focus_get().event_generate("<Return>")  # the first item: Float
    settle(window)
    assert area.mode("files") == "floating" and area.focus_get() is area.panel("files").header


def test_keys_on_the_title_change_move_resize_and_close(window: tk.Tk) -> None:
    area = make(window)
    header = area._header_of("output")
    assert header is not None
    focus(area, header)
    header.event_generate("<Right>")
    settle(window)
    assert header.front == "errors" and area.panel("errors").winfo_ismapped() and area.focus_get() is header
    header.event_generate("<Shift-Left>")
    assert header.names == ["errors", "output"]
    high = area.panel("errors").winfo_height()
    header.event_generate("<Control-Down>")
    settle(window)
    assert area.panel("errors").winfo_height() == high + docking.STEP
    header.event_generate("<Delete>")
    settle(window)
    assert not area.is_visible("errors") and header.front == "output" and area.focus_get() is header


def test_hiding_the_panel_with_the_keyboard_gives_it_to_the_centre(window: tk.Tk) -> None:
    area = make(window)
    focus(area, area.editor)
    focus(area, text_of(area, "files"))
    area.hide("files")
    settle(window)
    assert area.focus_get() is area.editor


# -- saved layouts --------------------------------------------------------------------------------------------------------


def test_a_layout_survives_json_with_every_kind_of_panel(window: tk.Tk) -> None:
    area = make(window)
    area.add("outline", "Outline", side="left")
    area.add("log", "Log", side="right")
    settle(window)
    area.resize("props", width=40)
    area.float("files", 200, 150)
    area.auto_hide("outline")
    area.hide("log")
    area.show("errors")
    settle(window)
    saved, places = json.loads(json.dumps(area.layout())), {key: box(area.panel(key)) for key in ("files", "props", "errors")}
    for key in area.panels():
        area.dock(key, "top")
    settle(window)
    area.restore(copy.deepcopy(saved))
    settle(window)
    assert area.layout() == saved
    assert {key: area.mode(key) for key in area.panels()} == {"files": "floating", "outline": "auto", "props": "docked", "log": "hidden", "output": "docked", "errors": "docked"}
    assert {key: box(area.panel(key)) for key in places} == places


def test_restore_ignores_unknown_panels_and_keeps_new_ones(window: tk.Tk) -> None:
    area = make(window)
    saved = area.layout()
    area.remove("props")
    area.add("new", "New", side="right")
    settle(window)
    area.restore(saved)
    settle(window)
    assert sorted(area.panels()) == ["errors", "files", "new", "output"]
    assert area.panel("new").winfo_ismapped() and box(area.panel("new"))[0] > box(area.central)[2]


@pytest.mark.parametrize("data", [None, 5, "layout", [], {}, {"tree": {}}, {"version": 1, "tree": [], "panels": {}}, {"version": 99, "tree": {}, "panels": {}}])
def test_data_that_is_no_layout_is_refused_and_changes_nothing(window: tk.Tk, data: object) -> None:
    area = make(window)
    before = area.layout()
    with pytest.raises(ValueError, match="layout"):
        area.restore(data)
    assert area.layout() == before


def test_damaged_parts_keep_their_present_value(window: tk.Tk) -> None:
    area = make(window)
    before = area.layout()
    deep: dict[str, object] = {"type": "central"}
    for _ in range(3000):
        deep = {"type": "split", "children": [deep]}
    for tree in ({}, {"type": "tabs", "panels": ["files"]}, {"type": "split", "children": [{"type": "central"}, {"type": "central"}]},
                 {"type": "split", "children": 7}, deep):
        area.restore({"version": 1, "tree": tree, "panels": {"files": 3, "props": {"mode": "upside down", "extents": ["a", None], "window": [1, 2]}, "ghost": {}}})
        settle(window)
        assert area.layout() == before
    tree = copy.deepcopy(before["tree"])
    tree["children"][1]["share"] = float("nan")
    tree["children"][1]["panels"] += ["files", 4, None]
    area.restore({**before, "tree": tree})
    settle(window)
    assert sorted(area.panels()) == ["errors", "files", "output", "props"] and area.central.winfo_height() >= 120


def test_floating_windows_are_restored_on_the_screen(window: tk.Tk) -> None:
    area = make(window)
    saved = area.layout()
    saved["panels"]["files"].update(mode="floating", window=[90000, -5000, 99999, 300])
    area.restore(saved)
    settle(window)
    left, top, right, bottom = box(area.panel("files"))
    assert left >= 0 and top >= 0 and right <= window.winfo_screenwidth() and bottom <= window.winfo_screenheight()


def test_a_layout_can_be_restored_before_the_window_is_shown(tk_root: tk.Tk) -> None:
    area = DockArea(tk_root)
    area.pack(fill="both", expand=True)
    area.add("files", "Files", side="left", size=200)
    saved = json.loads(json.dumps(area.layout()))
    area.restore(saved)
    tk_root.geometry("800x500")
    tk_root.deiconify()
    settle(tk_root)
    assert abs(area.panel("files").winfo_width() - 200) < 10


def test_on_layout_reports_a_run_of_changes_once(window: tk.Tk) -> None:
    area = make(window)
    told: list[int] = []
    area.on_layout = lambda: told.append(1)
    area.hide("files")
    area.show("files")
    area.dock("files", "right")
    settle(window)
    assert told == [1]


# -- drawing ------------------------------------------------------------------------------------------------------------------


def test_many_tabs_and_long_titles_stay_inside_the_title(window: tk.Tk) -> None:
    area = make(window)
    for number in range(40):
        area.add(f"n{number}", f"A very long title {number} " * 20, side="tabs", beside="files")
    area.show("n39")
    settle(window)
    header = area._header_of("n39")
    assert header is not None
    assert all(right <= header.winfo_width() - 24 for _left, right, _name in header._spots)
    assert "n39" in [name for *_rest, name in header._spots] and "*" in [name for *_rest, name in header._spots]
    for number in range(40):
        area.auto_hide(f"n{number}")
    settle(window)
    assert area._strips["left"]._spots


def test_a_theme_change_reaches_every_part(window: tk.Tk) -> None:
    attached = theme.attach(window)
    area = make(window)
    area.float("files")
    area.auto_hide("props")
    settle(window)
    attached.toggle()
    settle(window)
    surface = attached.palette()["surface"]
    assert {str(area.panel(key).cget("background")) for key in area.panels()} == {surface}
    assert str(area.body("files").cget("background")) == surface


def test_a_resize_draws_each_title_once(window: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    area = make(window)
    drawn: list[str] = []
    draw = docking._Header.draw
    monkeypatch.setattr(docking._Header, "draw", lambda self, *args: (drawn.append(self.front), draw(self, *args))[1])
    area.dock("props", "right")
    settle(window)
    assert len(drawn) <= 4, drawn


def test_a_panel_has_its_colour_before_its_contents_are_built(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"mode": "dark"})
    area = DockArea(tk_root)
    seen: list[str] = []
    area.add("files", "Files", lambda body: seen.append(str(body.cget("background"))))
    assert seen == [look.colours(tk_root)["surface"]]
