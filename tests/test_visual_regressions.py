"""Defects that were visible on screen: clipping, borders painted over, colours left behind."""

import tkinter as tk
from tkinter import ttk

import pytest

from tkraft import codeview, duallist, grid, paint, panes, propgrid, search, sliders, theme


@pytest.fixture
def shown(tk_root: tk.Tk) -> tk.Tk:
    theme.attach(tk_root, {"mode": "light"})
    tk_root.deiconify()
    return tk_root


def test_property_editors_stay_inside_a_narrow_grid(shown: tk.Tk) -> None:
    holder = tk.Frame(shown, width=240, height=200)
    holder.pack_propagate(False)
    holder.pack()
    properties = propgrid.PropertyGrid(holder, target={"name": "Ada", "score": 3})
    properties.pack(fill="both", expand=True)
    shown.update()
    shown.update()
    for row in properties._rows.values():
        assert row.editor.winfo_x() + row.editor.winfo_width() <= properties.scroller.canvas.winfo_width()


def test_a_single_row_of_tags_leaves_the_border_visible(shown: tk.Tk) -> None:
    tags = search.TagInput(shown, tags=["python"])
    tags.pack()
    shown.update()
    ring = int(str(tags.cget("highlightthickness")))
    for part in (*tags._chips, tags.entry):
        assert part.winfo_y() >= ring
        assert part.winfo_y() + part.winfo_height() <= tags.winfo_height() - ring


def test_code_editor_scrollbar_follows_the_theme(shown: tk.Tk) -> None:
    assert isinstance(codeview.CodeEditor(shown).scroll, ttk.Scrollbar)


def test_rating_stars_are_gold_in_light_mode(shown: tk.Tk) -> None:
    rating = sliders.Rating(shown, value=5)
    rating.pack()
    shown.update()
    assert rating._pictures[0].get(rating._pictures[0].width() // 2, 15) == (0xE8, 0xA6, 0x00) == paint.rgb(shown, sliders.GOLD)


def test_restyling_a_dual_list_does_not_pile_up_bindings(shown: tk.Tk) -> None:
    both = duallist.DualList(shown, items=["a"])
    button = next(iter(both.buttons.values()))
    before = len(button._tclCommands)
    for _ in range(5):
        both.restyle()
    assert len(button._tclCommands) == before


def test_collapsible_header_stays_lit_over_its_title(shown: tk.Tk) -> None:
    panel = panes.Collapsible(shown, "Details", height=80)
    panel.pack(fill="x")
    shown.geometry("300x200")
    shown.update()
    plain = panel.header.cget("background")
    panel.header.event_generate("<Enter>", x=2, y=2)
    lit = panel.header.cget("background")
    assert lit != plain
    panel.header.event_generate("<Leave>", x=40, y=10)  # onto the title, which is still the header
    assert panel.header.cget("background") == lit
    panel.header.event_generate("<Leave>", x=40, y=-3)
    assert panel.header.cget("background") == plain


def test_collapsible_header_shows_keyboard_focus(shown: tk.Tk) -> None:
    assert int(str(panes.Collapsible(shown, "Details").header.cget("highlightthickness"))) > 0


def test_filter_boxes_have_room_beside_the_text(shown: tk.Tk) -> None:
    table = grid.DataGrid(shown, columns=["name"], rows=[{"name": "Ada"}], filter_row=True)
    assert int(str(table._filter_entries["name"].cget("borderwidth"))) >= 2


def test_attaching_a_theme_paints_what_was_there_before_it() -> None:
    root = tk.Tk(className="Ledger")
    try:
        root.withdraw()
        early, own = tk.Label(root, text="early"), tk.Label(root, text="own", background="#123456")
        attached = theme.attach(root, {"mode": "dark"})
        assert root.cget("background") == attached.colour("window")
        assert (early.cget("background"), early.cget("foreground")) == (attached.colour("window"), attached.colour("text"))
        assert own.cget("background") == "#123456"
        attached.set_mode("light")
        assert root.cget("background") == attached.colour("window")
    finally:
        root.destroy()


def test_attaching_a_theme_leaves_a_widget_with_its_own_colours_alone(tk_root: tk.Tk) -> None:
    class Plain(tk.Label):
        def configure(self, **options):  # type: ignore[override]  # takes no option name to ask about
            return super().configure(**options)

    note, plain = tk.Label(tk_root, background="yellow", foreground="black"), Plain(tk_root)
    attached = theme.attach(tk_root, {"mode": "dark"})
    assert (note.cget("background"), note.cget("foreground")) == ("yellow", "black")
    assert plain.cget("background") == attached.colour("window")


def test_a_collapsible_keeps_the_text_colour_it_was_given(shown: tk.Tk) -> None:
    attached = theme.get(shown)
    own, bound, plain = (panes.Collapsible(shown, name) for name in ("own", "bound", "plain"))
    own.title.configure(foreground="red")
    attached.bind(bound.title, foreground="danger")
    for panel in (own, bound):
        panel._set_hover(True)
        panel._set_hover(False)
    attached.set_mode("dark")
    shown.update()
    assert own.title.cget("foreground") == "red"
    assert bound.title.cget("foreground") == attached.colour("danger")
    assert plain.title.cget("foreground") == attached.colour("text")
    assert plain.title.cget("background") == attached.colour("surface_alt")


def test_a_loop_may_destroy_every_section(shown: tk.Tk) -> None:
    stack = panes.Accordion(shown)
    for name in "abcd":
        panes.Collapsible(stack, name)
    for section in stack.sections:
        section.destroy()
    assert stack.sections == [] and stack.winfo_children() == []
