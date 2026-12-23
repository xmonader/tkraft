"""The layout containers, driven on a real window: where the children end up after they are added, removed, hidden,
shown and after the window is resized."""

import tkinter as tk
from tkinter import ttk
from typing import Any

import pytest

from tkraft import fields, layouts, look, theme
from tkraft.layouts import FlowPanel, FormLayout, UniformGrid, anchor

STYLES = ("win95", "beos")


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("500x400+0+0")
    tk_root.update()
    return tk_root


def settle(root: tk.Misc, rounds: int = 6) -> None:
    for _ in range(rounds):
        root.update_idletasks()
        root.update()


def box(master: tk.Misc, width: int = 100, height: int = 30, **options: Any) -> tk.Frame:
    return tk.Frame(master, width=width, height=height, **options)


def spot(widget: tk.Misc) -> tuple[int, int, int, int]:
    return widget.winfo_x(), widget.winfo_y(), widget.winfo_width(), widget.winfo_height()


def filled(window: tk.Tk, count: int, width: int = 320, **options: Any) -> tuple[FlowPanel, list[tk.Frame]]:
    panel = FlowPanel(window, gap=10, **options)
    parts = [panel.add(box(panel)) for _ in range(count)]
    panel.place(x=0, y=0, width=width)
    settle(window)
    return panel, parts


# -- FlowPanel -----------------------------------------------------------------------------------------


def test_children_wrap_to_the_next_line_and_the_panel_asks_for_the_height(window: tk.Tk) -> None:
    panel, parts = filled(window, 4)
    assert [spot(p)[:2] for p in parts] == [(0, 0), (110, 0), (220, 0), (0, 40)]
    assert panel.winfo_height() == 70
    assert panel.height_for_width(100) == 150 and panel.height_for_width(1000) == 30


def test_a_resize_flows_the_children_again(window: tk.Tk) -> None:
    panel, parts = filled(window, 4)
    panel.place_configure(width=210)
    settle(window)
    assert [spot(p)[:2] for p in parts] == [(0, 0), (110, 0), (0, 40), (110, 40)]
    assert panel.winfo_height() == 70
    panel.place_configure(width=450)
    settle(window)
    assert panel.winfo_height() == 30


@pytest.mark.parametrize("align, first", [("start", 0), ("center", 55), ("end", 110)])
def test_a_line_is_aligned(window: tk.Tk, align: str, first: int) -> None:
    _, parts = filled(window, 2, align=align)
    assert [spot(p)[0] for p in parts] == [first, first + 110]


def test_a_column_wraps_to_the_next_column_and_asks_for_the_width(window: tk.Tk) -> None:
    panel = FlowPanel(window, direction="column", gap=10)
    parts = [panel.add(box(panel)) for _ in range(4)]
    panel.place(x=0, y=0, height=110)
    settle(window)
    assert [spot(p)[:2] for p in parts] == [(0, 0), (0, 40), (0, 80), (110, 0)]
    assert panel.winfo_width() == 210 and panel.width_for_height(30) == 430


def test_hidden_removed_and_destroyed_children_leave_no_hole(window: tk.Tk) -> None:
    panel, parts = filled(window, 4)
    panel.hide(parts[0])
    settle(window)
    assert not parts[0].winfo_ismapped() and spot(parts[1])[:2] == (0, 0) and panel.winfo_height() == 30
    panel.show(parts[0])
    settle(window)
    assert spot(parts[0])[:2] == (0, 0) and spot(parts[3])[:2] == (0, 40)
    panel.remove(parts[1])
    settle(window)
    assert not parts[1].winfo_ismapped() and spot(parts[2])[:2] == (110, 0)
    parts[0].destroy()
    settle(window)
    assert panel.items() == [parts[2], parts[3]] and spot(parts[2])[:2] == (0, 0)


def test_a_child_added_later_takes_its_place_and_a_child_that_grows_moves_the_rest(window: tk.Tk) -> None:
    panel, parts = filled(window, 2)
    early = panel.add(box(panel), before=parts[0])
    settle(window)
    assert [spot(w)[0] for w in (early, *parts)] == [0, 110, 220]
    early.configure(width=200)
    settle(window)
    assert spot(parts[0])[:2] == (210, 0) and spot(parts[1])[:2] == (0, 40)


def test_tab_goes_through_the_children_in_the_order_shown(window: tk.Tk) -> None:
    panel = FlowPanel(window)
    second = panel.add(tk.Entry(panel, width=5))
    first = panel.add(tk.Entry(panel, width=5), before=second)
    third = panel.add(tk.Entry(panel, width=5))
    panel.pack(fill="x")
    settle(window)
    assert str(first.tk_focusNext()) == str(second) and str(second.tk_focusNext()) == str(third)


def test_properties_change_the_flow_and_an_event_says_so(window: tk.Tk) -> None:
    panel, parts = filled(window, 2)
    seen: list[int] = []
    panel.bind("<<Reflowed>>", lambda _e: seen.append(1), add="+")
    panel.align = "end"
    settle(window)
    assert spot(parts[1])[0] == 220 and seen
    panel.gap = 0
    settle(window)
    assert spot(parts[1])[0] - spot(parts[0])[0] == 100
    panel.direction = "column"
    panel.place_configure(height=200)
    settle(window)
    assert spot(parts[1])[1] == 170, "the end of the column"


@pytest.mark.parametrize("bad", [{"align": "left"}, {"direction": "down"}, {"gap": -1}, {"gap": 1.5}, {"width": 0}])
def test_bad_flow_arguments_are_refused(window: tk.Tk, bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=next(iter(bad))):
        FlowPanel(window, **bad)


def test_only_children_of_the_panel_can_be_managed_once(window: tk.Tk) -> None:
    panel = FlowPanel(window)
    part = panel.add(box(panel))
    with pytest.raises(ValueError, match="already"):
        panel.add(part)
    with pytest.raises(ValueError, match="child of"):
        panel.add(box(window))
    with pytest.raises(TypeError, match="widget"):
        panel.add("text")  # type: ignore[type-var]
    for act in (panel.remove, panel.hide, panel.show):
        with pytest.raises(ValueError, match="not in"):
            act(box(panel))
    with pytest.raises(ValueError, match="not in"):
        panel.add(box(panel), before=box(panel))


def test_display_scaling_scales_the_gap(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TKRAFT_SCALE", "2")
    theme.attach(tk_root)
    tk_root.deiconify()
    tk_root.geometry("500x400+0+0")
    _, parts = filled(tk_root, 2)
    assert spot(parts[1])[0] == 120


# -- UniformGrid ---------------------------------------------------------------------------------------


def grid_of(window: tk.Tk, sizes: list[tuple[int, int]], width: int = 320, **options: Any) -> tuple[UniformGrid, list[tk.Frame]]:
    grid = UniformGrid(window, gap=10, **options)
    parts = [grid.add(box(grid, w, h)) for w, h in sizes]
    grid.place(x=0, y=0, width=width)
    settle(window)
    return grid, parts


def test_every_cell_has_the_size_of_the_largest(window: tk.Tk) -> None:
    grid, parts = grid_of(window, [(40, 20), (80, 50), (60, 30), (40, 20)], columns=3)
    assert [spot(p) for p in parts] == [(0, 0, 100, 50), (110, 0, 100, 50), (220, 0, 100, 50), (0, 60, 100, 50)]
    assert grid.winfo_height() == 110


def test_columns_follow_from_the_minimum_cell_width(window: tk.Tk) -> None:
    grid, parts = grid_of(window, [(20, 20)] * 4, min_width=100)
    assert grid.column_count == 3
    grid.place_configure(width=210)
    settle(window)
    assert grid.column_count == 2 and [spot(p) for p in parts[:3]] == [(0, 0, 100, 20), (110, 0, 100, 20), (0, 30, 100, 20)]
    grid.place_configure(width=60)
    settle(window)
    assert grid.column_count == 1 and spot(parts[3]) == (0, 90, 60, 20)


def test_a_grid_follows_hidden_added_removed_and_growing_children(window: tk.Tk) -> None:
    grid, parts = grid_of(window, [(20, 20)] * 3, width=210, columns=2)
    grid.hide(parts[0])
    settle(window)
    assert not parts[0].winfo_ismapped() and spot(parts[1])[:2] == (0, 0) and grid.winfo_height() == 20
    grid.show(parts[0])
    settle(window)
    assert spot(parts[0])[:2] == (0, 0) and grid.winfo_height() == 50
    parts[1].configure(height=60)
    settle(window)
    assert spot(parts[0])[3] == 60 and grid.winfo_height() == 130
    for part in parts:
        grid.remove(part)
    settle(window)
    assert grid.winfo_height() <= 1
    later = grid.add(box(grid, 20, 40))
    settle(window)
    assert spot(later) == (0, 0, 100, 40) and grid.winfo_height() == 40


def test_the_number_of_columns_can_change(window: tk.Tk) -> None:
    grid, parts = grid_of(window, [(20, 20)] * 4, columns=4)
    grid.columns = 2
    settle(window)
    assert [spot(p)[:3] for p in parts[:3]] == [(0, 0, 155), (165, 0, 155), (0, 30, 155)]


@pytest.mark.parametrize("bad", [{"columns": 0}, {"columns": True}, {"min_width": 0}, {"columns": 2, "min_width": 50}])
def test_bad_grid_arguments_are_refused(window: tk.Tk, bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="columns|min_width"):
        UniformGrid(window, **bad)


# -- FormLayout ----------------------------------------------------------------------------------------


def form_of(window: tk.Tk, width: int = 420, **options: Any) -> tuple[FormLayout, tk.Entry, tk.Entry]:
    form = FormLayout(window, **options)
    name, mail = tk.Entry(form), tk.Entry(form)
    form.add("Name", name, required=True)
    form.add("Electronic mail", mail, help="Used for receipts")
    form.place(x=0, y=0, width=width)
    settle(window)
    return form, name, mail


def test_fields_stand_in_one_column_beside_their_labels(window: tk.Tk) -> None:
    form, name, mail = form_of(window)
    first, second = form.row_of(name), form.row_of(mail)
    assert not form.narrow and name.winfo_x() == mail.winfo_x() > 0
    assert name.winfo_x() + name.winfo_width() == 420
    assert first.label.winfo_x() == second.label.winfo_x() == 0 and first.label.winfo_y() < name.winfo_y() + name.winfo_height()
    assert first.mark.winfo_ismapped() and first.mark.cget("text") == "*" and not second.mark.winfo_ismapped()
    assert second.help.winfo_y() >= mail.winfo_y() + mail.winfo_height() and second.help.winfo_x() == mail.winfo_x()
    assert not first.help.winfo_ismapped() and not first.error.winfo_ismapped()
    assert form.winfo_height() == second.help.winfo_y() + second.help.winfo_height()


def test_below_the_threshold_the_label_stacks_above_the_field(window: tk.Tk) -> None:
    form, name, _ = form_of(window, narrow=300)
    label = form.row_of(name).label
    form.place_configure(width=250)
    settle(window)
    assert form.narrow and name.winfo_x() == 0 and name.winfo_width() == 250
    assert label.winfo_y() + label.winfo_height() <= name.winfo_y()
    form.place_configure(width=420)
    settle(window)
    assert not form.narrow and name.winfo_x() > 0


def test_errors_help_and_required_can_be_set_later(window: tk.Tk) -> None:
    form, name, mail = form_of(window)
    before = form.winfo_height()
    form.set_error(name, "Enter a name")
    settle(window)
    row = form.row_of(name)
    assert row.error.winfo_ismapped() and row.error.cget("text") == "Enter a name" and form.winfo_height() > before
    assert row.error.winfo_y() < form.row_of(mail).label.winfo_y()
    form.set_error(name, "")
    settle(window)
    assert not row.error.winfo_ismapped() and form.winfo_height() == before
    form.set_help(mail, "")
    form.set_required(name, False)
    settle(window)
    assert not form.row_of(mail).help.winfo_ismapped() and not row.mark.winfo_ismapped() and form.winfo_height() < before


def test_an_error_lights_a_field_that_can_show_it(window: tk.Tk) -> None:
    form = FormLayout(window)
    field = fields.LabeledEntry(form)
    form.add("Name", field, error="Required")
    assert field.invalid
    form.set_error(field, "")
    assert not field.invalid


def test_long_messages_wrap_inside_the_field_column(window: tk.Tk) -> None:
    form, name, _ = form_of(window, width=300, narrow=0)
    form.set_error(name, "This value is not accepted because it is much too long for one line of the form")
    settle(window)
    error = form.row_of(name).error
    line = form.row_of(name).label.winfo_height()
    assert error.winfo_height() >= 2 * line and error.winfo_x() + error.winfo_width() <= 300


def test_rows_and_sections_are_hidden_shown_and_removed(window: tk.Tk) -> None:
    form, name, mail = form_of(window)
    heading = form.section("Contact", before=mail)
    settle(window)
    assert name.winfo_y() < heading.winfo_y() < mail.winfo_y()
    assert heading.cget("text") == "Contact" and form.row_of(heading).rule.winfo_ismapped()
    full = form.winfo_height()
    form.hide(mail)
    settle(window)
    assert not mail.winfo_ismapped() and not form.row_of(mail).label.winfo_ismapped() and form.winfo_height() < full
    form.show(mail)
    settle(window)
    assert mail.winfo_ismapped() and form.winfo_height() == full
    label = form.row_of(name).label
    form.remove(name)
    settle(window)
    assert not name.winfo_ismapped() and name.winfo_exists() and not label.winfo_exists() and form.items() == [heading, mail]
    mail.destroy()
    settle(window)
    assert form.items() == [heading]


def test_a_click_on_the_label_and_tab_reach_the_fields(window: tk.Tk) -> None:
    form, name, mail = form_of(window)
    window.focus_force()
    settle(window)
    form.row_of(mail).label.event_generate("<Button-1>")
    settle(window)
    assert window.focus_get() is mail
    assert str(name.tk_focusNext()) == str(mail)


def test_a_disabled_form_greys_its_labels_and_fields(window: tk.Tk) -> None:
    form, name, mail = form_of(window)
    mail.configure(state="disabled")
    label = form.row_of(name).label
    normal = label.cget("foreground")
    form.configure(state="disabled")
    settle(window)
    assert str(name.cget("state")) == "disabled" and label.cget("foreground") == look.colours(form)["text_disabled"] != normal
    window.focus_force()
    settle(window)
    form.row_of(name).label.event_generate("<Button-1>")
    settle(window)
    assert window.focus_get() is not name
    form.configure(state="normal")
    assert str(name.cget("state")) == "normal" and str(mail.cget("state")) == "disabled" and label.cget("foreground") == normal
    with pytest.raises(ValueError, match="state"):
        form.configure(state="off")


def test_bad_form_arguments_are_refused(window: tk.Tk) -> None:
    form, name, _ = form_of(window)
    with pytest.raises(ValueError, match="narrow"):
        FormLayout(window, narrow=-1)
    with pytest.raises(TypeError, match="label"):
        form.add(3, tk.Entry(form))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="title"):
        form.section("  ")
    with pytest.raises(ValueError, match="already"):
        form.add("Again", name)
    with pytest.raises(ValueError, match="not in"):
        form.set_error(tk.Entry(form), "x")


@pytest.mark.parametrize("style", STYLES)
def test_the_containers_take_the_window_grey_and_the_texts_the_palette(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    tk_root.deiconify()
    tk_root.geometry("500x400+0+0")
    p = look.colours(tk_root)
    form, name, mail = form_of(tk_root)
    heading = form.section("Contact")
    form.set_error(name, "Wrong")
    flow = FlowPanel(tk_root)
    child = flow.add(tk.Label(flow, text="x"))
    grid = UniformGrid(tk_root)
    grid.add(box(grid))
    flow.place(x=0, y=200)
    grid.place(x=0, y=300)
    settle(tk_root)
    for widget in (form, flow, grid, child):
        assert str(widget.cget("background")) == p["window"], widget
    row, other = form.row_of(name), form.row_of(mail)
    assert str(row.label.cget("foreground")) == p["text"] and str(heading.cget("foreground")) == p["text"]
    assert str(row.mark.cget("foreground")) == p["danger"] == str(row.error.cget("foreground"))
    assert str(other.help.cget("foreground")) == p["text_muted"]
    assert str(row.label.cget("background")) == p["window"]


def test_a_theme_change_repaints_the_form(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root)
    tk_root.deiconify()
    form, name, _ = form_of(tk_root)
    form.set_error(name, "Wrong")
    before = look.colours(tk_root)["danger"]
    attached.set_style("win95")
    settle(tk_root)
    p = look.colours(tk_root)
    row = form.row_of(name)
    assert str(form.cget("background")) == p["window"] == str(row.label.cget("background"))
    assert str(row.error.cget("foreground")) == p["danger"] != before


@pytest.mark.parametrize("make", [FlowPanel, UniformGrid, FormLayout])
def test_a_container_on_a_card_takes_the_colour_of_the_card(tk_root: tk.Tk, make: Any) -> None:
    theme.attach(tk_root)
    card = ttk.Frame(tk_root, style="Card.TFrame")
    card.pack()
    held = make(card)
    held.pack()
    settle(tk_root)
    assert str(held.cget("background")) == look.colours(tk_root)["surface"] != look.colours(tk_root)["window"]


def test_a_filled_container_can_be_destroyed_without_errors(window: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(window, "report_callback_exception", lambda *error: errors.append(error))
    form, _, _ = form_of(window)
    form.section("More")
    panel, _ = filled(window, 3)
    form.destroy()
    panel.destroy()
    settle(window)
    assert errors == []


@pytest.mark.parametrize("make", [FlowPanel, UniformGrid, FormLayout])
@pytest.mark.parametrize("by_hand", [False, True], ids=["idle", "refresh"])
def test_a_container_destroyed_while_it_arranges_raises_nothing(
    window: tk.Tk, monkeypatch: pytest.MonkeyPatch, make: Any, by_hand: bool
) -> None:
    errors: list[str] = []
    monkeypatch.setattr(window, "report_callback_exception", lambda _type, error, _trace: errors.append(str(error)))
    held = make(window)
    held.pack()
    child = tk.Label(held, text="a")
    held.add("a", child) if make is FormLayout else held.add(child)
    child.bind("<Map>", lambda _e: held.destroy())
    if by_hand:
        held.refresh()
    settle(window)
    assert errors == [] and not held.winfo_exists()


@pytest.mark.parametrize("make", [UniformGrid, FormLayout])
def test_a_container_destroyed_by_a_reflow_handler_raises_nothing(
    window: tk.Tk, monkeypatch: pytest.MonkeyPatch, make: Any
) -> None:
    errors: list[str] = []
    monkeypatch.setattr(window, "report_callback_exception", lambda _type, error, _trace: errors.append(str(error)))
    held = make(window)
    held.pack()
    child = tk.Label(held, text="a")
    held.add("a", child) if make is FormLayout else held.add(child)
    held.bind("<<Reflowed>>", lambda _e: held.destroy())
    held.refresh()
    settle(window)
    assert errors == [] and not held.winfo_exists()


def test_a_very_long_label_wraps_and_leaves_room_for_the_field(window: tk.Tk) -> None:
    form = FormLayout(window)
    form.place(x=0, y=0, width=420)
    entry = form.add("L" * 300, tk.Entry(form), error="Must not be empty please")
    settle(window)
    row = form.row_of(entry)
    assert not form.narrow and entry.winfo_width() >= 150 and row.label.winfo_width() <= 260
    assert entry.winfo_x() + entry.winfo_width() == 420
    assert row.error.winfo_height() < 3 * entry.winfo_height()
    line = row.error.winfo_reqheight()
    assert row.label.winfo_height() > line
    form.place_configure(width=300)
    settle(window)
    assert form.narrow and row.label.winfo_reqwidth() <= 300 and entry.winfo_width() == 300


def test_a_long_label_is_on_one_line_again_when_the_form_is_wide_enough(window: tk.Tk) -> None:
    window.geometry("900x400")
    form = FormLayout(window)
    form.place(x=0, y=0, width=300, height=300)
    entry = form.add("The name that is printed on the card you pay with", tk.Entry(form, width=10))
    settle(window)
    label = form.row_of(entry).label
    wrapped = label.winfo_height()
    form.place_configure(width=800)
    settle(window)
    assert label.winfo_height() < wrapped and label.winfo_width() > 260


# -- anchor --------------------------------------------------------------------------------------------


def parent_of(window: tk.Tk) -> tk.Frame:
    parent = tk.Frame(window, width=300, height=200)
    parent.place(x=0, y=0)
    settle(window)
    return parent


def test_anchors_keep_the_distances_when_the_parent_resizes(window: tk.Tk) -> None:
    parent = parent_of(window)
    stretched, corner, middle = box(parent), box(parent, 50, 20), box(parent, 50, 20)
    anchor(stretched, left=10, top=20, right=30, bottom=40)
    anchor(corner, right=5, bottom=6)
    anchor(middle, top=1)
    settle(window)
    assert spot(stretched) == (10, 20, 260, 140) and spot(corner) == (245, 174, 50, 20) and spot(middle) == (125, 1, 50, 20)
    parent.place_configure(width=400, height=300)
    settle(window)
    assert spot(stretched) == (10, 20, 360, 240) and spot(corner) == (345, 274, 50, 20) and spot(middle) == (175, 1, 50, 20)


def test_an_anchored_widget_is_hidden_shown_moved_and_released(window: tk.Tk) -> None:
    parent = parent_of(window)
    part = box(parent, 50, 20)
    held = anchor(part, left=10, top=10, right=10)
    settle(window)
    held.hide()
    settle(window)
    assert not part.winfo_ismapped()
    held.show()
    settle(window)
    assert spot(part) == (10, 10, 280, 20)
    held.set(right=0, bottom=0)
    settle(window)
    assert spot(part) == (250, 180, 50, 20)
    held.hide()
    held.set(left=1, top=1)
    settle(window)
    assert part.winfo_manager() == "", "new distances do not show a hidden widget"


def test_anchor_distances_follow_the_display_scale(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TKRAFT_SCALE", "2")
    theme.attach(tk_root)
    tk_root.deiconify()
    part = box(parent_of(tk_root), 50, 20)
    anchor(part, left=10, top=10)
    settle(tk_root)
    assert spot(part)[:2] == (20, 20)


def test_bad_anchors_are_refused(window: tk.Tk) -> None:
    parent = parent_of(window)
    with pytest.raises(ValueError, match="at least one"):
        anchor(box(parent))
    for bad in (-1, 2.5, True, "3"):
        with pytest.raises(ValueError, match="left"):
            anchor(box(parent), left=bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="window"):
        anchor(tk.Toplevel(window), left=1)
    assert layouts.__all__ == ["FlowPanel", "UniformGrid", "FormLayout", "FormRow", "Anchor", "anchor"]
