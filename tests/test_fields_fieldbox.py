"""The rounded field, its list and the panel that opens under it: looks per state, mouse and keyboard."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Iterator

import pytest

from tkraft import fieldbox, fields, theme


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    """A visible window; a test fails when a callback raised."""
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("700x600+0+0")
    tk_root.update()
    yield tk_root
    assert errors == []


def key(widget: tk.Misc, keysym: str, state: int = 0) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    widget.update()


def click(widget: tk.Misc, x: int, y: int, state: int = 0) -> None:
    widget.event_generate("<ButtonPress-1>", x=x, y=y, state=state)
    widget.event_generate("<ButtonRelease-1>", x=x, y=y, state=state)
    widget.update()





def border(field: fieldbox.FieldBox) -> tuple[str, str, float]:
    fill, edge, width, _outside = field.backing._look
    return fill, edge, width


@pytest.mark.parametrize("make", [fields.LabeledEntry, fields.NumberEntry, fields.PickerField, fields.ShortcutEntry])
def test_every_field_is_34_high_and_shows_each_state(screen: tk.Tk, make: type[fieldbox.FieldBox]) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    field = make(screen)
    other = tk.Entry(screen)
    field.pack(fill="x")
    other.pack()
    other.focus_force()
    screen.update()
    palette = field.palette()
    assert field.winfo_height() == attached.px(34)
    assert border(field)[:2] == (palette["surface"], palette["border"])
    field.focus_force()
    screen.update()
    assert border(field)[1] == palette["accent"] and border(field)[2] > 1
    field.invalid = True
    assert border(field)[1] == palette["danger"]
    field.set_enabled(False)
    assert border(field)[0] == palette["surface_alt"] and str(field.entry.cget("state")) == "disabled"
    assert border(field)[1] != palette["danger"]


def test_a_field_follows_the_theme_and_the_pointer(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    field = fields.LabeledEntry(screen, icon="search")
    field.pack()
    screen.update()
    before, plain = border(field)[0], border(field)[1]
    field.event_generate("<Enter>", x=2, y=2)
    assert border(field)[1] != plain
    field.event_generate("<Leave>", x=-5, y=-5)
    assert border(field)[1] == plain
    attached.set_mode("dark")
    screen.update()
    assert border(field)[0] != before and str(field.entry.cget("background")) == border(field)[0] == field.palette()["surface"]


def test_a_binding_on_a_field_hears_its_entry_and_options_reach_it(screen: tk.Tk) -> None:
    field = fields.LabeledEntry(screen, width=12)
    field.pack()
    heard: list[str] = []
    field.bind("<KeyPress-a>", lambda event: heard.append(event.keysym))
    key(field.entry, "a")
    assert heard == ["a"] and field.get() == "a"
    field.insert("end", "bc")
    field.delete(0, 1)
    assert field.value == "bc" and field.cget("width") == 12
    field.configure(width=20)
    assert field.entry.cget("width") == 20
    with pytest.raises(TypeError, match="does not take nonsense"):
        fields.LabeledEntry(screen, nonsense=1)
    with pytest.raises(ValueError, match="icon"):
        fields.LabeledEntry(screen, icon="no such icon")
    with pytest.raises(ValueError, match="state"):
        fields.LabeledEntry(screen, state="asleep")


def test_a_number_outside_the_range_is_marked_when_the_field_is_left(screen: tk.Tk) -> None:
    field = fields.NumberEntry(screen, mode="integer", maximum=10)
    other = tk.Entry(screen)
    field.pack()
    other.pack()
    field.focus_force()
    screen.update()
    field.insert(0, "99")
    assert border(field)[1] == field.palette()["accent"]
    assert field.tkrad_problem() != ""
    other.focus_force()
    screen.update()
    if field.get() == "99":
        assert border(field)[1] == field.palette()["danger"]
    else:
        assert field.value == 10


def test_a_group_is_one_tab_stop_and_the_arrows_move_in_it(screen: tk.Tk) -> None:
    group = fields.RadioGroup(screen, items=["a", "b", "c"], value="b")
    group.pack()
    screen.update()
    assert [str(button.cget("takefocus")) for button in group._buttons] == ["0", "ttk::takefocus", "0"]
    key(group._buttons[1], "Down")
    assert group.value == "c"
    key(group._buttons[2], "Down")
    assert group.value == "a" and str(group._buttons[0].cget("takefocus")) == "ttk::takefocus"
    checks = fields.CheckGroup(screen, items=["a", "b"])
    checks.pack()
    key(checks._buttons[0], "Down")
    assert checks.value == [] and str(screen.focus_get()) == str(checks._buttons[1])
    checks.set_enabled(False)
    assert all(str(button.cget("state")) == "disabled" for button in checks._buttons)


# -- the list ----------------------------------------------------------------------------------------------------------


@pytest.fixture
def panel(screen: tk.Tk) -> fieldbox.ListPanel:
    made = fieldbox.ListPanel(screen, rows=[f"row {number}" for number in range(100)], mode="extended")
    made.place(x=0, y=0, width=200, height=200)
    screen.update()
    return made


def test_the_mouse_chooses_ranges_and_single_rows(panel: fieldbox.ListPanel) -> None:
    rows = panel.rows
    high = rows.row_height
    click(rows, 20, high + 3)
    assert rows.chosen == [1]
    click(rows, 20, 3 * high + 3, state=0x1)
    assert rows.chosen == [1, 2, 3]
    click(rows, 20, 2 * high + 3, state=0x4)
    assert rows.chosen == [1, 3]


def test_the_keys_move_extend_and_scroll(panel: fieldbox.ListPanel) -> None:
    rows = panel.rows
    key(rows, "Down")
    assert rows.chosen == [0]
    key(rows, "Down", 0x1)
    assert rows.chosen == [0, 1]
    key(rows, "End")
    assert rows.chosen == [99] and rows.row_box(99) is not None and rows.row_box(0) is None
    assert panel.bar.get()[1] == 1.0
    key(rows, "a", 0x4)
    assert len(rows.chosen) == 100
    key(rows, "Home")
    assert rows.top == 0
    panel.bar.tk.call(*panel.bar.tk.splitlist(panel.bar.cget("command")), "moveto", "0.5")
    assert rows.top == 50


def test_a_list_checks_its_arguments_and_a_disabled_one_ignores_the_user(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="mode must be one of"):
        fieldbox.RowList(screen, mode="many")
    rows = fieldbox.RowList(screen, rows=["a", "b"], state="disabled")
    rows.pack()
    screen.update()
    click(rows, 10, 5)
    key(rows, "Down")
    assert rows.chosen == []
    with pytest.raises(ValueError, match="chosen"):
        rows.chosen = [7]


def test_a_panel_opens_under_its_field_and_goes_with_it(screen: tk.Tk) -> None:
    field = fields.LabeledEntry(screen)
    field.pack(pady=20)
    screen.update()
    drop = fieldbox.Drop(field)
    tk.Label(drop.body, text="inside").pack()
    drop.show()
    screen.update()
    assert drop.winfo_viewable() and drop.winfo_rooty() == field.winfo_rooty() + field.winfo_height()
    field.destroy()
    screen.update()
    assert not drop.is_open


def test_a_boxed_list_shows_its_focus(screen: tk.Tk, panel: fieldbox.ListPanel) -> None:
    other = tk.Entry(screen)
    other.place(x=300, y=0)
    assert panel.backing is not None
    looks = []
    for widget in (other, panel.rows, other):
        widget.focus_force()
        screen.update()
        looks.append(panel.backing._look)
    assert looks[0] == looks[2] != looks[1]
