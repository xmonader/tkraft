"""Ribbon: tabs, groups that shrink, folding, contextual tabs, the quick-access row, key tips, actions and the three styles."""

import gc
import tkinter as tk
import weakref
from collections.abc import Iterator
from tkinter import ttk
from typing import Any

import pytest

from tkraft import look, ribbon, theme
from tkraft.actions import Action
from tkraft.ribbon import Choice, Ribbon, assign_keys, fit_levels

CLASSIC = ("win95", "beos")
FULL, SMALL, ICONS, BUTTON = range(4)
clock = 0


@pytest.fixture
def window(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    errors: list[object] = []
    tk_root.report_callback_exception = lambda *error: errors.append(error)  # type: ignore[method-assign]
    tk_root.deiconify()
    tk_root.geometry("900x420+10+10")
    tk_root.event_generate("<Motion>", warp=True, x=1100, y=700)  # out of the way: without a window manager the keyboard follows it
    tk_root.update()
    yield tk_root
    assert errors == []


def settle(widget: tk.Misc) -> None:
    for _ in range(4):
        done = tk.BooleanVar(widget, False)
        widget.after(8, done.set, True)
        widget.wait_variable(done)
        widget.update()


def resize(window: tk.Tk, width: int, height: int = 420) -> None:
    window.geometry(f"{width}x{height}")
    settle(window)


def click(widget: tk.Misc, x: int = 6, y: int = 6, double: bool = False) -> None:
    global clock
    root = widget._root()  # the command may destroy the widget
    clock += 5000  # Tk takes two presses for a double click when they are close in time
    widget.event_generate("<Enter>", x=x, y=y)
    for number in range(2 if double else 1):
        widget.event_generate("<ButtonPress-1>", x=x, y=y, time=clock + 50 * number)
        widget.event_generate("<ButtonRelease-1>", x=x, y=y, time=clock + 50 * number + 20)
    settle(root)


def click_tab(bar: Ribbon, name: str, double: bool = False) -> None:
    left, top, right, bottom = bar.strip.box_of(bar.tab(name))
    click(bar.strip, (left + right) // 2, (top + bottom) // 2, double)


def key(widget: tk.Misc, name: str) -> None:
    """A key for whatever widget has the keyboard."""
    (widget.focus_get() or widget).event_generate(f"<{name}>")
    settle(widget)


def tap_alt(widget: tk.Misc) -> None:
    key(widget, "KeyPress-Alt_L")
    key(widget, "KeyRelease-Alt_L")


def words(canvas: Any) -> list[str]:
    return [canvas.itemcget(item, "text") for item in canvas.find_all() if canvas.type(item) == "text"]


def boxes(control: Any) -> set[tuple[str, str, str]]:
    """The fill, the outline and the relief of every box a control draws now."""
    root = control._root()
    settle(control)
    root.__dict__.setdefault("_tkrad_paint", {}).clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    control.redraw()
    return {(item[4], item[5], item[-3]) for item in root.__dict__["_tkrad_paint"] if item[0] == "box"}


def build(window: tk.Tk, ran: list[Any] | None = None, **options: Any) -> Ribbon:
    """Two tabs: Home with three groups, Insert with one. An entry stands for the page."""
    ran = [] if ran is None else ran
    window.page = tk.Entry(window)  # type: ignore[attr-defined]
    bar = Ribbon(window, **options)
    home = bar.add_tab("Home")
    clip = home.add_group("Clipboard", icon="copy")
    clip.add_button("Paste", lambda: ran.append("paste"), icon="copy", large=True)
    clip.add_button("Cut", lambda: ran.append("cut"), icon="close")
    clip.add_button("Copy", lambda: ran.append("copy"), icon="copy")
    clip.add_button("Format painter", lambda: ran.append("painter"), icon="edit")
    font = home.add_group("Font", icon="bold")
    font.add_toggle("Bold", lambda on: ran.append(("bold", on)), icon="bold")
    font.add_toggle("Italic", lambda on: ran.append(("italic", on)), icon="italic")
    find = home.add_group("Editing", icon="search")
    find.add_button("Find", lambda: ran.append("find"), icon="search", large=True)
    find.add_button("Go to line", icon="arrow_right", large=True)
    for text in ("Select all", "Count words", "Check spelling"):
        find.add_button(text, icon="check")
    find.add_button("Replace", lambda: ran.append("replace"), icon="refresh")
    insert = bar.add_tab("Insert")
    insert.add_group("Tables").add_button("Table", lambda: ran.append("table"), icon="menu", large=True)
    bar.pack(fill="x")
    window.page.pack(fill="x", pady=(200, 0))  # type: ignore[attr-defined]
    window.page.focus_force()  # type: ignore[attr-defined]
    settle(window)
    return bar


def command(bar: Ribbon, tab: str, text: str) -> Any:
    return next(item for group in bar.tab(tab).groups for item in group.commands if getattr(item, "text", "") == text)


# -- the two rules without a window ---------------------------------------------------------------------------------


def test_groups_shrink_stage_by_stage_from_the_last_one_and_skip_a_step_that_saves_nothing() -> None:
    widths = [(100, 80, 40, 30), (200, 150, 60, 30), (50, 50, 20, 25)]
    assert fit_levels(widths, 350) == [0, 0, 0]
    assert fit_levels(widths, 349) == [0, 1, 0], "the third has no large command, so the second gives way"
    assert fit_levels(widths, 299) == [1, 1, 0]
    assert fit_levels(widths, 279) == [1, 1, 2], "small to icons starts once nothing is large"
    assert fit_levels(widths, 249) == [1, 2, 2]
    assert fit_levels(widths, 119) == [2, 3, 2], "a button wider than the icons is no gain"
    assert fit_levels(widths, 0) == [3, 3, 2]
    assert fit_levels(widths, 355, gap=3) == [0, 1, 0] and fit_levels([], 10) == []


def test_every_key_is_its_own_and_none_begins_another() -> None:
    assert assign_keys([("", "Paste"), ("", "Print"), ("F", "Bold"), ("", "Format")]) == ["P", "R", "F", "O"]
    many = assign_keys([("", "Same")] * 200)
    assert len(set(many)) == 200 and all(many)
    assert not any(a != b and b.startswith(a) for a in many for b in many)
    assert assign_keys([("FS", "Size"), ("", "Fonts"), ("", "")]) == ["FS", "O", "A"], "F would hide FS"
    assert assign_keys([("", ""), ("", "Ant")]) == ["B", "A"], "a command without a text takes what is left"
    assert assign_keys([]) == []


# -- tabs ----------------------------------------------------------------------------------------------------------


def test_the_first_tab_is_shown_and_a_click_changes_it(window: tk.Tk) -> None:
    bar = build(window)
    heard: list[Any] = []
    bar.bind("<<RibbonTabChanged>>", lambda _event: heard.append("event"))
    bar.on_change = heard.append
    paste, table = command(bar, "Home", "Paste"), command(bar, "Insert", "Table")
    assert bar.value == "Home" and paste.winfo_viewable() and not table.winfo_viewable()
    click_tab(bar, "Insert")
    assert bar.value == "Insert" and table.winfo_viewable() and not paste.winfo_viewable()
    assert sorted(heard) == ["Insert", "event"]
    bar.value = "Home"
    settle(window)
    assert paste.winfo_viewable() and heard.count("event") == 2
    click_tab(bar, "Home")
    assert heard.count("event") == 2, "no change, no event"


def test_bad_arguments_are_refused_and_change_nothing(window: tk.Tk) -> None:
    bar = build(window)
    group = bar.tab("Home").groups[0]
    count = len(group.commands)
    for wrong in (lambda: bar.add_tab(""), lambda: bar.add_tab("Home"), lambda: bar.add_tab("X", colour="nonsense"), lambda: bar.add_tab("X", key="!"),
                  lambda: setattr(bar, "value", "Nowhere"), lambda: Ribbon(window, state="asleep"), lambda: group.add_button("", icon=""),
                  lambda: group.add_button("X", icon="no such icon"), lambda: group.add_button("X", command=3), lambda: group.add_menu("X", 5),
                  lambda: group.add_menu("X", ["text"]), lambda: group.add_toggle("X", variable="v"), lambda: group.add_widget(tk.Label(window)),
                  lambda: group.add_widget(tk.Label(group), rows=4), lambda: group.add_gallery("X", [("a", "A"), ("a", "B")]),
                  lambda: group.add_gallery("X", ["a"], value="b"), lambda: group.add_gallery("X", ["a"], columns=0),
                  lambda: group.add_gallery("X", [Choice("a", icon="no such icon")]), lambda: group.add_button("X", action="save"),
                  lambda: bar.tab("Home").add_group("X", icon="no such icon"), lambda: bar.tab("Nowhere")):
        with pytest.raises((ValueError, KeyError)):
            wrong()
    assert len(group.commands) == count and [tab.text for tab in bar.tabs] == ["Home", "Insert"]
    group.add_button("Kept", key="K")
    with pytest.raises(ValueError, match="key"):
        group.add_button("Other", key="k")
    with pytest.raises(ValueError, match="key"):
        group.add_button("Other", key="KA")


def test_tabs_that_do_not_fit_are_in_a_menu_and_the_current_one_stays(window: tk.Tk) -> None:
    bar = build(window)
    for number in range(20):
        bar.add_tab(f"Another tab {number}")
    bar.value = "Another tab 19"
    resize(window, 400)
    shown = [tab.text for tab in bar.tabs if bar.strip.box_of(tab) is not None]
    assert "Another tab 19" in shown and "Home" in shown and len(shown) < 10
    more = bar.strip.box_of("more")
    click(bar.strip, more[0] + 4, more[1] + 8)
    assert bar.strip.menu.is_open and [item.text for item in bar.strip.menu.items] == [tab.text for tab in bar.tabs if tab.text not in shown]
    bar.strip.menu.move(1)
    key(window, "Return")
    assert bar.value == next(tab.text for tab in bar.tabs if tab.text not in shown)
    assert bar.value not in shown and bar.strip.box_of(bar.tab(bar.value)) is not None


def test_a_contextual_tab_comes_and_goes_in_its_colour(window: tk.Tk) -> None:
    palette = look.colours(window)
    bar = build(window)
    picture = bar.add_tab("Picture", colour="danger", visible=False)
    picture.add_group("Adjust").add_button("Crop", icon="fit")
    settle(window)
    assert bar.strip.box_of(picture) is None and bar.value == "Home"
    with pytest.raises(ValueError, match="hidden"):
        bar.value = "Picture"
    bar.value = "Insert"
    picture.show(select=True)
    settle(window)
    assert bar.value == "Picture" and command(bar, "Picture", "Crop").winfo_viewable()
    marks = {bar.strip.itemcget(item, "fill") for item in bar.strip.find_withtag("context")}
    assert marks == {palette["danger"]}
    picture.visible = False
    settle(window)
    assert bar.value == "Insert", "back to the tab before it" and not command(bar, "Picture", "Crop").winfo_viewable()
    bar.tab("Insert").visible = False
    bar.tab("Home").visible = False
    settle(window)
    assert bar.value == "" and bar.winfo_viewable()
    bar.tab("Home").visible = True
    settle(window)
    assert bar.value == "Home"


def test_a_tab_and_a_group_can_be_removed(window: tk.Tk) -> None:
    bar = build(window)
    home = bar.tab("Home")
    paste = command(bar, "Home", "Paste")
    home.groups[0].destroy()
    settle(window)
    assert [group.text for group in home.groups] == ["Font", "Editing"] and not paste.winfo_exists()
    left = home.groups[0]
    bar.remove_tab(home)
    settle(window)
    assert bar.value == "Insert" and not left.winfo_exists() and [tab.text for tab in bar.tabs] == ["Insert"]
    with pytest.raises(ValueError, match="tab"):
        bar.remove_tab(home)


# -- commands ------------------------------------------------------------------------------------------------------


def test_a_click_runs_a_command_and_leaves_the_keyboard_on_the_page(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    click(command(bar, "Home", "Paste"))
    click(command(bar, "Home", "Cut"))
    assert ran == ["paste", "cut"] and window.focus_get() is window.page  # type: ignore[attr-defined]
    for part in (bar.band, bar.tab("Home").groups[0].face, bar.strip):
        click(part, part.winfo_width() - 60, 3)
        assert window.focus_get() is window.page, part  # type: ignore[attr-defined]


def test_a_toggle_passes_its_state_and_follows_its_variable(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    flag = tk.StringVar(window, "1")
    group = bar.tab("Home").groups[1]
    wrap = group.add_toggle("Wrap", lambda on: ran.append(on), variable=flag)
    settle(window)
    assert wrap.value is True
    click(wrap)
    assert ran == [False] and flag.get() == "0"
    flag.set("yes")
    assert wrap.value is True and ran == [False], "the program changed it, no command"
    seen: list[Any] = []
    wrap.on_change = seen.append
    wrap.value = False
    assert flag.get() == "0" and seen == [False]


def test_a_disabled_command_does_nothing_and_is_passed_over(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    cut = command(bar, "Home", "Cut")
    cut.configure(state="disabled")
    click(cut)
    cut.invoke()
    assert ran == []
    command(bar, "Home", "Paste").focus_set()
    settle(window)
    key(window, "Right")
    assert window.focus_get() is command(bar, "Home", "Copy"), "past the disabled one"
    assert int(cut.cget("takefocus")) == 0


@pytest.mark.parametrize("style", ["modern", *CLASSIC])
@pytest.mark.parametrize("kind", ["menu", "split"])
def test_disabling_a_command_closes_its_open_menu(window: tk.Tk, style: str, kind: str) -> None:
    theme.attach(window, {"style": style})
    ran: list[Any] = []
    bar = build(window)
    group = bar.tab("Home").groups[0]
    entries = [("As text", lambda: ran.append("as text"))]
    made = group.add_menu("More", entries) if kind == "menu" else group.add_split("More", None, entries)
    settle(window)
    made.open_menu(first=True)
    settle(window)
    assert made.menu.is_open
    made.configure(state="disabled")
    settle(window)
    assert not made.menu.is_open
    key(window, "Return")
    assert ran == [] and window.focus_get() is window.page, "the keyboard goes back to the page"  # type: ignore[attr-defined]


def test_a_disabled_ribbon_ignores_everything_and_comes_back(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran, state="disabled")
    cut = command(bar, "Home", "Cut")
    cut.configure(state="disabled")
    click(command(bar, "Home", "Paste"))
    click_tab(bar, "Insert")
    click_tab(bar, "Insert", double=True)
    tap_alt(window)
    assert ran == [] and bar.value == "Home" and not bar.folded and bar.key_tips == {}
    assert str(bar.cget("state")) == "disabled"
    bar.configure(state="normal")
    click(command(bar, "Home", "Paste"))
    click(cut)
    assert ran == ["paste"], "a command that was disabled itself stays so"


def test_a_menu_button_and_a_split_button(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    group = bar.tab("Home").groups[1]
    menu = group.add_menu("Case", [("Upper", lambda: ran.append("upper")), "-", ("Lower", lambda: ran.append("lower"))], icon="text_color")
    split = group.add_split("Colour", lambda: ran.append("colour"), lambda: [(f"Shade {len(ran)}", lambda: ran.append("shade"))], icon="highlight", large=True)
    settle(window)
    click(menu)
    assert menu.menu.is_open
    key(window, "Down")
    key(window, "Return")
    assert ran == ["upper"] and window.focus_get() is window.page  # type: ignore[attr-defined]
    click(split, 10, 6)
    assert ran == ["upper", "colour"] and not split.menu.is_open
    click(split, split.winfo_width() // 2, split.winfo_height() - 5)
    assert split.menu.is_open and [item.text for item in split.menu.items] == ["Shade 2"], "the function is asked each time"
    click(split, split.winfo_width() // 2, split.winfo_height() - 5)
    assert not split.menu.is_open, "a second click closes it"
    split.large = False
    settle(window)
    click(split, split.winfo_width() - 4, 8)
    assert split.menu.is_open, "the arrow of a small one is at its right"
    split.menu.close()


def test_an_action_gives_text_state_and_check_mark(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    action = Action(window, "&Save", shortcut="<Control-s>", tooltip="Write the file")
    action.command = lambda: ran.append("save")
    group = bar.tab("Home").groups[0]
    save = group.add_button(action=action, icon="save")
    settle(window)
    before = save.winfo_width()
    assert save.text == "Save" and "Ctrl+S" in save.hint() and "Write the file" in save.hint()
    action.text = "Save everything now"
    settle(window)
    assert save.text == "Save everything now" and save.winfo_width() > before and words(save) == ["Save everything now"]
    action.enabled = False
    click(save)
    assert not save.enabled and ran == []
    action.enabled = True
    click(save)
    assert ran == ["save"]
    bold = Action(window, "Bold", checkable=True)
    toggle = bar.tab("Home").groups[1].add_toggle(action=bold, icon="bold")
    settle(window)
    click(toggle)
    assert bold.checked and toggle.value is True, "once, not there and back"
    bold.checked = False
    assert toggle.value is False


def test_a_widget_of_the_program_stands_in_a_group(window: tk.Tk) -> None:
    bar = build(window)
    group = bar.tab("Home").groups[1]
    box = group.add_widget(ttk.Combobox(group, values=["Sans", "Serif"], width=12))
    settle(window)
    assert box.winfo_viewable() and box in group.commands
    width = group.winfo_width()
    box.configure(width=30)
    settle(window)
    assert group.winfo_width() > width + 50, "the group follows the widget"
    box.destroy()
    settle(window)
    assert group.winfo_width() < width and box not in group.commands


# -- gallery ---------------------------------------------------------------------------------------------------------


def gallery(window: tk.Tk, ran: list[Any], count: int = 12, **options: Any) -> tuple[Ribbon, Any]:
    bar = build(window, ran)
    made = bar.tab("Insert").groups[0].add_gallery("Styles", [(f"s{n}", f"Style {n}") for n in range(count)], ran.append, columns=4, **options)
    bar.value = "Insert"
    settle(window)
    return bar, made


def test_a_gallery_chooses_in_the_row_and_in_the_list_of_all(window: tk.Tk) -> None:
    ran: list[Any] = []
    name = tk.StringVar(window, "s2")
    bar, made = gallery(window, ran, variable=name)
    assert made.value == "s2" and words(made) == [f"Style {n}" for n in range(4)]
    left, top, right, bottom = made.box_of("cell:1")
    click(made, (left + right) // 2, (top + bottom) // 2)
    assert ran == ["s1"] and name.get() == "s1"
    left, top, right, bottom = made.box_of("down")
    click(made, left + 3, top + 3)
    assert words(made) == [f"Style {n}" for n in range(4, 8)]
    name.set("s9")
    settle(window)
    assert made.value == "s9" and "Style 9" in words(made) and ran == ["s1"], "it comes into view"
    left, top, right, bottom = made.box_of("all")
    click(made, left + 3, top + 3)
    grid = made.drop
    assert made.is_open and words(grid) == [f"Style {n}" for n in range(12)]
    left, top, right, bottom = grid.box_of(11)
    click(grid, left + 5, top + 5)
    assert ran == ["s1", "s11"] and not made.is_open and window.focus_get() is window.page  # type: ignore[attr-defined]
    name.set("unknown")
    assert made.value == "s11", "a value that is no choice changes nothing"


def test_a_gallery_works_with_the_keys(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar, made = gallery(window, ran, value="s0")
    made.focus_set()
    settle(window)
    for name in ("Right", "Right", "Return"):
        key(window, name)
    assert ran == ["s2"]
    key(window, "Down")
    assert made.is_open
    for name in ("Down", "End", "Return"):
        key(window, name)
    assert ran == ["s2", "s11"] and made.value == "s11" and not made.is_open and window.focus_get() is made
    key(window, "Down")
    key(window, "Escape")
    assert not made.is_open and window.focus_get() is made and ran == ["s2", "s11"]


def test_disabling_a_gallery_closes_its_list(window: tk.Tk) -> None:
    ran: list[Any] = []
    _bar, made = gallery(window, ran, value="s0")
    made.open()
    settle(window)
    assert made.is_open
    made.configure(state="disabled")
    settle(window)
    assert not made.is_open
    key(window, "Return")
    assert ran == [] and made.value == "s0" and window.focus_get() is window.page  # type: ignore[attr-defined]


def test_new_choices_without_the_chosen_value_empty_the_variable(window: tk.Tk) -> None:
    name = tk.StringVar(window, "s1")
    _bar, made = gallery(window, [], variable=name)
    changes: list[Any] = []
    made.on_change = lambda *_: changes.append((made.value, name.get()))
    made.choices = ["c", "d"]
    settle(window)
    assert made.value is None and name.get() == ""
    assert changes == [(None, "")], "the variable is already empty when the change is told"
    name.set("d")
    assert made.value == "d"


def test_new_choices_keep_a_variable_that_already_names_one_of_them(window: tk.Tk) -> None:
    name = tk.StringVar(window, "s1")
    _bar, made = gallery(window, [], variable=name)
    name.set("d")  # no choice yet, so the gallery keeps s1
    made.choices = ["c", "d"]
    settle(window)
    assert name.get() == "d", "what the program set is not thrown away"


def test_an_empty_and_a_huge_gallery(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar, made = gallery(window, ran, count=0)
    click(made)
    made.focus_set()
    settle(window)
    key(window, "Down")
    key(window, "Return")
    assert ran == [] and not made.is_open
    made.choices = [f"Number {n}" for n in range(5000)]
    settle(window)
    made.open()
    settle(window)
    assert len(made.drop.find_all()) < 400, "only what shows is drawn"
    made.drop.see(4999)
    settle(window)
    assert "Number 4999" in words(made.drop)
    made.close()


# -- shrinking and growing -------------------------------------------------------------------------------------------------


def test_groups_shrink_in_the_order_of_the_rule_and_grow_back(window: tk.Tk) -> None:
    bar = build(window)
    home, paste = bar.tab("Home"), command(bar, "Home", "Paste")
    fill_out(bar)
    wide, seen = [group.winfo_width() for group in home.groups], []
    for width in range(900, 119, -20):
        resize(window, width)
        levels = tuple(group.level for group in home.groups)
        if not seen or seen[-1] != levels:
            seen.append(levels)
        for group in home.groups:
            part = group if group.level < BUTTON else group.button
            assert not part.winfo_viewable() or part.winfo_rootx() + part.winfo_width() <= bar.winfo_rootx() + width
    assert seen[:3] == [(FULL, FULL, FULL), (FULL, FULL, SMALL), (FULL, FULL, ICONS)], "the others have nothing to gain from the first step"
    assert (ICONS, ICONS, ICONS) in seen and (ICONS, ICONS, BUTTON) in seen and max(seen[-1]) > BUTTON
    assert all(a <= b for first, second in zip(seen, seen[1:]) for a, b in zip(first, second)), "narrower never makes a group larger"
    assert not paste.winfo_viewable()
    resize(window, 900)
    assert [group.winfo_width() for group in home.groups] == wide and paste.winfo_viewable() and words(paste) == ["Paste"]


def test_small_commands_stand_in_columns_of_three_and_become_icons(window: tk.Tk) -> None:
    bar = build(window)
    paste, cut, copy, painter = (command(bar, "Home", name) for name in ("Paste", "Cut", "Copy", "Format painter"))
    assert cut.winfo_x() == copy.winfo_x() == painter.winfo_x() > paste.winfo_x()
    assert cut.winfo_y() < copy.winfo_y() < painter.winfo_y() and paste.winfo_height() > 3 * cut.winfo_height()
    group = bar.tab("Home").groups[0]
    for width in range(900, 100, -20):
        resize(window, width)
        if group.level == ICONS:
            break
    assert words(cut) == [] and cut.hint().startswith("Cut"), "the text is in the tooltip"
    assert paste.winfo_height() == cut.winfo_height() and painter.winfo_x() > paste.winfo_x(), "the fourth starts a new column"


def fill_out(bar: Ribbon) -> None:
    """Give the last group of Home a third column of icons. A group is one button only at widths where that saves room, and with
    two columns the saving depends on the font: a few pixels, which a sweep in steps steps over, or nothing at all."""
    group = bar.tab("Home").groups[2]
    for text in ("Bookmark", "Comment", "Protect"):
        group.add_button(text, icon="star")
    settle(bar)
    _full, _small, icons, button = group.widths()
    assert icons - button >= 20, "no sweep below steps by more than 20"


def narrow(window: tk.Tk, bar: Ribbon, level: int = BUTTON) -> Any:
    """Make the window so narrow that the last group is one button."""
    fill_out(bar)
    group = bar.tab("Home").groups[2]
    for width in range(900, 100, -10):
        resize(window, width)
        if group.level == level:
            return group
    raise AssertionError("the group never got there")


def test_a_group_that_is_one_button_opens_in_a_panel(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    group = narrow(window, bar)
    find = command(bar, "Home", "Find")
    assert group.button.winfo_viewable() and not find.winfo_viewable()
    click(group.button)
    edge = 2 * bar.panel.sheet.inset
    fitting = [group.plan(level)[0] for level in (FULL, SMALL, ICONS) if group.plan(level)[0] + edge <= window.winfo_width()]
    assert group.is_open and find.winfo_viewable() and group.winfo_width() == fitting[0], "as large as the window allows"
    assert find.winfo_rooty() >= bar.winfo_rooty() + bar.winfo_height()
    assert find.winfo_containing(find.winfo_rootx() + 5, find.winfo_rooty() + 5) is find, "over the page"
    right = window.winfo_rootx() + window.winfo_width()
    assert group.winfo_rootx() + group.winfo_width() <= right
    click(group.button)
    assert not group.is_open and not find.winfo_viewable()
    click(group.button)
    click(find)
    assert ran == ["find"] and not group.is_open, "a command closes the panel"
    click(group.button)
    window.page.event_generate("<ButtonPress-1>")  # type: ignore[attr-defined]
    settle(window)
    assert not group.is_open
    click(group.button)
    resize(window, 900)
    assert not group.is_open and group.level == FULL and find.winfo_viewable()


def test_groups_without_room_even_for_a_button_are_in_a_menu(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    for number in range(8):
        bar.tab("Home").add_group(f"Extra {number}").add_button(f"Do {number}", lambda number=number: ran.append(number), icon="star")
    resize(window, 260)
    hidden = [group for group in bar.tab("Home").groups if group.level > BUTTON]
    assert hidden and bar.more.winfo_viewable()
    click(bar.more)
    assert [item.text for item in bar.more.menu.items] == [group.text for group in hidden]
    key(window, "End")
    key(window, "Return")
    assert hidden[-1].is_open
    click(command(bar, "Home", "Do 7"))
    assert ran == [7]


# -- folding -----------------------------------------------------------------------------------------------------------


def test_a_double_click_folds_the_ribbon_and_ctrl_f1_unfolds_it(window: tk.Tk) -> None:
    bar = build(window)
    heard: list[Any] = []
    bar.bind("<<RibbonFolded>>", lambda _event: heard.append("event"))
    bar.on_fold = heard.append
    tall, paste = bar.winfo_height(), command(bar, "Home", "Paste")
    click_tab(bar, "Home", double=True)
    assert bar.folded and bar.winfo_height() < tall / 2 and not paste.winfo_viewable()
    assert sorted(heard, key=str) == [True, "event"]
    key(window, "Control-F1")
    assert not bar.folded and bar.winfo_height() == tall and paste.winfo_viewable()
    bar.folded = True
    bar.folded = True
    settle(window)
    assert heard.count("event") == 3
    click_tab(bar, "Home", double=True)
    assert not bar.folded and not bar.is_open
    left, top, right, bottom = bar.strip.box_of("fold")
    click(bar.strip, left + 5, top + 8)
    assert bar.folded


def test_a_tab_of_a_folded_ribbon_opens_over_the_page(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    below = tk.Text(window, height=20)
    below.pack(fill="both", expand=True, before=window.page)  # type: ignore[attr-defined]
    bar.folded = True
    settle(window)
    low, page = bar.winfo_height(), window.page.winfo_y()  # type: ignore[attr-defined]
    click_tab(bar, "Insert")
    table = command(bar, "Insert", "Table")
    assert bar.is_open and bar.value == "Insert" and table.winfo_viewable() and bar.winfo_height() == low
    assert window.page.winfo_y() == page, "the page does not move"  # type: ignore[attr-defined]
    assert table.winfo_containing(table.winfo_rootx() + 5, table.winfo_rooty() + 5) is table
    click_tab(bar, "Home")
    assert bar.is_open and command(bar, "Home", "Paste").winfo_viewable() and not table.winfo_viewable()
    click_tab(bar, "Home")
    assert not bar.is_open, "a click on the open tab closes it"
    click_tab(bar, "Home")
    click(command(bar, "Home", "Cut"))
    assert ran == ["cut"] and not bar.is_open and bar.folded
    click_tab(bar, "Home")
    key(window, "Escape")
    assert not bar.is_open and window.focus_get() is window.page  # type: ignore[attr-defined]
    click_tab(bar, "Home")
    window.page.event_generate("<ButtonPress-1>")  # type: ignore[attr-defined]
    settle(window)
    assert not bar.is_open


def test_a_menu_closed_with_escape_leaves_the_open_tab(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    menu = bar.tab("Home").groups[1].add_menu("Case", [("Upper", lambda: ran.append("upper"))])
    bar.folded = True
    settle(window)
    click_tab(bar, "Home")
    click(menu)
    key(window, "Escape")
    assert not menu.menu.is_open and bar.is_open
    click(menu)
    key(window, "Down")
    key(window, "Return")
    assert ran == ["upper"] and not bar.is_open


# -- the quick-access row ------------------------------------------------------------------------------------------------


def test_the_quick_access_row_comes_with_its_first_command(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    tall = bar.winfo_height()
    assert not bar.quick.winfo_viewable()
    save = bar.quick.add_button("Save", lambda: ran.append("save"), icon="save")
    mark = bar.quick.add_toggle("Mark", ran.append, icon="star")
    settle(window)
    assert bar.quick.winfo_viewable() and bar.winfo_height() > tall and words(save) == [] and save.hint() == "Save"
    click(save)
    click(mark)
    assert ran == ["save", True]
    bar.folded = True
    settle(window)
    assert save.winfo_viewable(), "also while the ribbon is folded"
    save.destroy()
    mark.destroy()
    settle(window)
    assert not bar.quick.winfo_viewable()


def test_quick_commands_that_do_not_fit_are_in_a_menu(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    for number in range(20):
        bar.quick.add_button(f"Quick {number}", lambda number=number: ran.append(number), icon="star")
    bar.quick.add_menu("Last", [("Deep", lambda: ran.append("deep"))])
    resize(window, 220)
    assert bar.quick.hidden and bar.quick.more.winfo_viewable()
    last = max(part.winfo_x() + part.winfo_width() for part in bar.quick.commands if part.winfo_viewable())
    assert last <= bar.quick.more.winfo_x() < 220
    click(bar.quick.more)
    assert bar.quick.more.menu.items[-2].text == "Quick 19"
    key(window, "End")
    key(window, "Up")
    key(window, "Return")
    assert ran == [19]
    click(bar.quick.more)
    key(window, "End")
    key(window, "Return")
    key(window, "Down")
    key(window, "Return")
    assert ran == [19, "deep"], "a menu of a hidden command opens too"


# -- the keyboard ---------------------------------------------------------------------------------------------------------------


def test_the_arrow_keys_go_through_tabs_and_commands(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    bar.strip.focus_set()
    settle(window)
    key(window, "Right")
    assert bar.value == "Insert"
    key(window, "Home")
    assert bar.value == "Home"
    key(window, "End")
    key(window, "Left")
    assert bar.value == "Home"
    key(window, "Down")
    order = [command(bar, "Home", name) for name in ("Paste", "Cut", "Copy", "Format painter", "Bold", "Italic", "Find")]
    paste, cut, copy, painter, bold, italic, find = order
    assert window.focus_get() is paste
    for name, wanted in (("Right", cut), ("Down", copy), ("Down", painter), ("Down", painter), ("Right", italic), ("Up", bold), ("Right", find),
                         ("End", command(bar, "Home", "Replace")), ("Home", paste)):
        key(window, name)
        assert window.focus_get() is wanted, name
    key(window, "space")
    key(window, "Return")
    assert ran == ["paste", "paste"] and window.focus_get() is paste, "the keyboard stays for the next command"
    key(window, "Up")
    assert window.focus_get() is bar.strip
    key(window, "Escape")
    assert window.focus_get() is window.page  # type: ignore[attr-defined]


def test_tab_reaches_the_tabs_once_and_the_commands_once(window: tk.Tk) -> None:
    bar = build(window)
    save = bar.quick.add_button("Save", icon="save")
    bar.quick.add_button("Undo", icon="undo")
    settle(window)
    save.focus_force()
    settle(window)
    key(window, "Tab")
    assert window.focus_get() is bar.strip
    key(window, "Tab")
    assert window.focus_get() is command(bar, "Home", "Paste")
    key(window, "Right")
    key(window, "Tab")
    assert window.focus_get() is window.page  # type: ignore[attr-defined]
    command(bar, "Home", "Cut").focus_set()
    settle(window)
    (window.focus_get() or window).event_generate("<Shift-Tab>")
    settle(window)
    assert window.focus_get() is bar.strip


def test_tab_keeps_its_order_when_the_ribbon_shares_a_frame_with_the_page(window: tk.Tk) -> None:
    holder = tk.Frame(window)
    holder.pack(fill="both", expand=True)
    bar = Ribbon(holder)
    button = bar.add_tab("One").add_group("Group").add_button("Go", icon="play")
    bar.pack(fill="x")
    page = tk.Entry(holder)
    page.pack()
    bar.strip.focus_force()
    settle(window)
    key(window, "Tab")
    assert window.focus_get() is button, "not the entry that Tk has next"
    key(window, "Shift-Tab")
    assert window.focus_get() is bar.strip


def test_folding_takes_the_keyboard_out_of_the_commands(window: tk.Tk) -> None:
    bar = build(window)
    command(bar, "Home", "Cut").focus_set()
    settle(window)
    key(window, "Control-F1")
    assert bar.folded and window.focus_get() is bar.strip


def test_keys_open_a_folded_tab_and_escape_goes_back_one_step_at_a_time(window: tk.Tk) -> None:
    bar = build(window)
    group = narrow(window, bar)
    bar.folded = True
    bar.strip.focus_force()
    settle(window)
    key(window, "Return")
    assert bar.is_open and window.focus_get() is not bar.strip
    group.button.focus_set()
    settle(window)
    key(window, "Return")
    assert group.is_open and window.focus_get() is command(bar, "Home", "Find")
    key(window, "Escape")
    assert not group.is_open and bar.is_open and window.focus_get() is group.button
    key(window, "Escape")
    assert not bar.is_open and window.focus_get() is bar.strip


def test_alt_shows_letters_that_open_tabs_and_run_commands(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    bar.quick.add_button("Save", lambda: ran.append("save"), icon="save")
    settle(window)
    page = window.page  # type: ignore[attr-defined]
    tap_alt(window)
    assert bar.key_tips == {"H": "Home", "I": "Insert", "1": "Save"}
    key(window, "KeyPress-i")
    assert bar.value == "Insert" and bar.key_tips == {"T": "Table"}
    key(window, "Escape")
    assert set(bar.key_tips) == {"H", "I", "1"}, "one step back"
    key(window, "Escape")
    assert bar.key_tips == {} and window.focus_get() is page
    tap_alt(window)
    key(window, "KeyPress-h")
    command(bar, "Home", "Cut")
    letters = {text: letter for letter, text in bar.key_tips.items()}
    assert letters["Paste"] == "P" and letters["Cut"] == "C" and len(set(letters.values())) == 12
    key(window, "KeyPress-c")
    assert ran == ["cut"] and bar.key_tips == {} and window.focus_get() is page and page.get() == "", "no letter reaches the page"
    tap_alt(window)
    key(window, "KeyPress-1")
    assert ran == ["cut", "save"]
    key(window, "F10")
    assert bar.key_tips
    tap_alt(window)
    assert bar.key_tips == {} and window.focus_get() is page


def test_alt_with_a_letter_goes_straight_on_and_alt_with_another_key_does_nothing(window: tk.Tk) -> None:
    bar = build(window)
    heard: list[str] = []
    window.bind("<Alt-h>", lambda _event: heard.append("own"))
    key(window, "Alt-KeyPress-i")
    assert bar.value == "Insert" and bar.key_tips == {"T": "Table"}
    window.page.event_generate("<ButtonPress-1>")  # type: ignore[attr-defined]
    settle(window)
    assert bar.key_tips == {}
    window.page.focus_force()  # type: ignore[attr-defined]
    settle(window)
    key(window, "Alt-KeyPress-h")
    assert heard == ["own"] and bar.value == "Insert", "a shortcut of the program wins"
    key(window, "KeyPress-Alt_L")
    key(window, "Alt-KeyPress-Down")
    key(window, "KeyRelease-Alt_L")
    assert bar.key_tips == {}


def test_letters_of_two_characters_and_of_the_program(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    group = bar.tab("Insert").groups[0]
    group.add_button("Shape", lambda: ran.append("shape"), key="sh")
    group.add_button("Sound", lambda: ran.append("sound"), key="so")
    settle(window)
    key(window, "Alt-KeyPress-i")
    assert bar.key_tips == {"T": "Table", "SH": "Shape", "SO": "Sound"}
    key(window, "KeyPress-s")
    assert set(bar.key_tips) == {"SH", "SO"}
    key(window, "KeyPress-x")
    assert set(bar.key_tips) == {"SH", "SO"}, "a letter that fits nothing is ignored"
    key(window, "Escape")
    assert len(bar.key_tips) == 3, "back to the whole set"
    key(window, "KeyPress-s")
    key(window, "KeyPress-o")
    assert ran == ["sound"]


def test_letters_reach_a_menu_a_folded_tab_and_a_group_in_a_panel(window: tk.Tk) -> None:
    ran: list[Any] = []
    bar = build(window, ran)
    split = bar.tab("Home").groups[2].add_split("Mark", lambda: ran.append("mark"), [("All", lambda: ran.append("all"))], icon="check")
    box = bar.tab("Insert").groups[0].add_widget(ttk.Entry(bar.tab("Insert").groups[0]), key="E")
    group = narrow(window, bar)
    bar.folded = True
    settle(window)
    key(window, "Alt-KeyPress-h")
    assert bar.is_open
    letter = next(letter for letter, text in bar.key_tips.items() if text == "Editing")
    key(window, f"KeyPress-{letter.lower()}")
    assert group.is_open and {"Find", "Replace", "Mark"} <= set(bar.key_tips.values())
    key(window, "Escape")
    assert not group.is_open and bar.is_open and "Editing" in bar.key_tips.values()
    key(window, f"KeyPress-{letter.lower()}")
    opens = [letter for letter, text in bar.key_tips.items() if text == "Mark"]
    assert len(opens) == 2, "one runs it, one opens its menu"
    key(window, f"KeyPress-{opens[1].lower()}")
    assert split.menu.is_open
    key(window, "Return")
    assert ran == ["all"] and not group.is_open and not bar.is_open and window.focus_get() is window.page  # type: ignore[attr-defined]
    key(window, "Alt-KeyPress-i")
    key(window, "KeyPress-e")
    assert window.focus_get() is box and bar.key_tips == {}


def test_a_disabled_command_has_no_letter(window: tk.Tk) -> None:
    bar = build(window)
    key(window, "Alt-KeyPress-h")
    before = {text: letter for letter, text in bar.key_tips.items()}
    key(window, "Escape")
    key(window, "Escape")
    command(bar, "Home", "Cut").configure(state="disabled")
    key(window, "Alt-KeyPress-h")
    after = {text: letter for letter, text in bar.key_tips.items()}
    assert "Cut" not in after and after == {text: letter for text, letter in before.items() if text != "Cut"}, "the others keep theirs"


def test_a_tooltip_names_the_command(window: tk.Tk) -> None:
    bar = build(window)
    tip = bar.tab("Home").groups[0].add_button("Spelling", icon="check", tooltip="Look for mistakes")
    settle(window)
    tip._tkrad_tooltip.show()
    label = next(child for child in tip._tkrad_tooltip._tip.winfo_children() if isinstance(child, tk.Label))
    assert label.cget("text") == "Look for mistakes"
    tip._tkrad_tooltip.hide()


# -- how it looks ------------------------------------------------------------------------------------------------------------------


def test_the_modern_style_lights_a_command_and_tints_a_chosen_one(window: tk.Tk) -> None:
    theme.attach(window, {"style": "modern"})
    palette = look.colours(window)
    bar = build(window)
    cut, bold = command(bar, "Home", "Cut"), command(bar, "Home", "Bold")
    assert boxes(cut) == set(), "flat at rest"
    cut.event_generate("<Enter>", x=4, y=4)
    (fill, _line, _relief), = boxes(cut)
    assert fill not in ("", palette["surface"])
    bold.value = True
    assert (palette["accent_soft"], "", "") in boxes(bold)


@pytest.mark.parametrize("style", CLASSIC)
def test_a_classic_ribbon_is_raised_grey_panels_with_sunken_chosen_buttons(window: tk.Tk, style: str) -> None:
    theme.attach(window, {"style": style})
    palette = look.colours(window)
    bar = build(window)
    group, cut, bold = bar.tab("Home").groups[0], command(bar, "Home", "Cut"), command(bar, "Home", "Bold")
    raised, sunken = (palette["window"], "", "raised"), (palette["surface_alt"], "", "sunken")
    assert boxes(group.face) == {raised} and str(group.cget("background")) == palette["window"]
    assert boxes(cut) == {raised} == boxes(bold)
    cut.event_generate("<Enter>", x=4, y=4)
    assert boxes(cut) == {raised}, "nothing lights up under the pointer"
    cut.event_generate("<ButtonPress-1>", x=4, y=4)
    assert boxes(cut) == {(palette["window"], "", "pressed")}
    cut.event_generate("<ButtonRelease-1>", x=4, y=4)
    bold.value = True
    assert boxes(bold) == {sunken}
    assert raised in boxes(bar.strip) and palette["accent_soft"] not in {fill for fill, *_rest in boxes(bar.strip)}
    cut.focus_force()
    settle(window)
    assert ("", look.style_colour(window, "focus", palette["accent"]), "") in boxes(cut)


@pytest.mark.parametrize("style", CLASSIC)
def test_a_classic_gallery_is_a_white_box_that_lies_in(window: tk.Tk, style: str) -> None:
    theme.attach(window, {"style": style})
    palette = look.colours(window)
    ran: list[Any] = []
    _bar, made = gallery(window, ran, value="s1")
    drawn = boxes(made)
    assert (palette["surface"], "", "sunken") in drawn and (palette["window"], "", "raised") in drawn
    fills = {made.itemcget(item, "fill") for item in made.find_withtag("chosen")}
    assert fills == {look.chosen(made, palette, False)[0]}
    assert palette["accent_soft"] not in {fill for fill, *_rest in drawn} | fills or style == "beos"


@pytest.mark.parametrize("style", CLASSIC)
def test_a_classic_panel_and_the_letters(window: tk.Tk, style: str) -> None:
    theme.attach(window, {"style": style})
    bar = build(window)
    group = narrow(window, bar)
    click(group.button)
    assert bar.panel.sheet._skin == (look.colours(window)["window"], "", "raised")
    bar.show_key_tips()
    settle(window)
    label = bar._tips.labels[0]
    assert (look.TIP, look.colours(window)["text"], "") in boxes(label)


# -- rough treatment --------------------------------------------------------------------------------------------------------------------


def test_the_style_can_change_while_things_are_open(window: tk.Tk) -> None:
    theme.attach(window, {"style": "modern"})
    bar = build(window)
    made = bar.tab("Home").groups[0].add_gallery("Styles", ["a", "b"])
    bar.folded = True
    settle(window)
    click_tab(bar, "Home")
    made.open()
    settle(window)
    look.theme_of(window).set_style("win95")
    settle(window)
    assert made.is_open and str(bar.band.cget("background")) == look.colours(window)["window"]
    made.close()
    group = narrow(window, bar)
    click_tab(bar, "Home") if not bar.is_open else None
    click(group.button)
    look.theme_of(window).set_style("beos")
    settle(window)
    assert group.is_open
    bar.show_key_tips()
    look.theme_of(window).set_style("modern")
    settle(window)
    key(window, "Escape")
    key(window, "Escape")
    key(window, "Escape")


def test_a_command_may_destroy_the_ribbon_or_its_tab(window: tk.Tk) -> None:
    bar = build(window)
    insert = bar.tab("Insert")
    insert.groups[0].add_button("Remove", lambda: bar.remove_tab(insert), icon="trash")
    bar.value = "Insert"
    settle(window)
    click(command(bar, "Insert", "Remove"))
    assert bar.value == "Home"
    end = bar.tab("Home").groups[0].add_toggle("End", lambda _on: bar.destroy(), icon="trash")
    settle(window)
    click(end)
    assert not bar.winfo_exists() and not end.winfo_exists()


@pytest.mark.parametrize("state", ["press", "folded", "panel", "tips", "menu", "gallery"])
def test_the_ribbon_can_be_destroyed_in_any_state(window: tk.Tk, state: str) -> None:
    bar = build(window)
    group = bar.tab("Home").groups[2]
    menu = bar.tab("Home").groups[0].add_menu("Menu", ["-", ("One", None)])
    made = bar.tab("Home").groups[0].add_gallery("Styles", ["a", "b"])
    settle(window)
    if state == "press":
        command(bar, "Home", "Cut").event_generate("<ButtonPress-1>", x=3, y=3)
    elif state == "folded":
        bar.folded = True
        settle(window)
        click_tab(bar, "Home")
    elif state == "panel":
        narrow(window, bar)
        click(group.button)
    elif state == "tips":
        tap_alt(window)
        assert bar.key_tips
    elif state == "menu":
        menu.open_menu()
    else:
        made.open()
    window.update_idletasks()
    bar.destroy()
    settle(window)
    left = [child for child in window.winfo_children() if type(child) is not tk.Canvas]  # that one holds the fonts of the theme
    assert left == [window.page]  # type: ignore[attr-defined]
    window.page.focus_force()  # type: ignore[attr-defined]
    settle(window)
    key(window, "KeyPress-a")
    tap_alt(window)
    assert window.page.get() == "a"  # type: ignore[attr-defined]


def test_the_children_of_the_window_can_go_in_any_order(window: tk.Tk) -> None:
    bar = build(window)
    for child in reversed(window.winfo_children()):
        child.destroy()
        window.update()  # the ribbon arranges itself again after each
    settle(window)
    assert not bar.winfo_exists() and window.winfo_children() == []


def test_nothing_outlives_the_ribbon(window: tk.Tk) -> None:
    window.bind("<FocusIn>", lambda _event: None)
    sequences = ("<ButtonPress>", "<FocusIn>", "<Escape>", "<F10>", "<Control-F1>", "<Alt-KeyPress>")
    before = [str(window.tk.call("bind", ".", sequence)).strip() for sequence in sequences]
    flag, action = tk.BooleanVar(window), Action(window, "Save")
    bar = build(window)
    group = bar.tab("Home").groups[0]
    group.add_toggle("Flag", variable=flag)
    group.add_button(action=action)
    group.add_gallery("Styles", ["a", "b"], variable=tk.StringVar(window))
    bar.folded = True
    settle(window)
    click_tab(bar, "Home")
    gone = [weakref.ref(bar), weakref.ref(group)]
    bar.destroy()
    del bar, group
    settle(window)
    assert [str(window.tk.call("bind", ".", sequence)).strip() for sequence in sequences] == before
    assert flag.trace_info() == []
    action.text = "Drops the link"
    gc.collect()
    assert [ref() for ref in gone] == [None, None]


def test_the_band_stays_visible_when_the_program_raises_the_page_of_the_ribbon(window: tk.Tk) -> None:
    holder = tk.Frame(window)
    holder.pack(fill="both", expand=True)
    bar = Ribbon(holder)
    button = bar.add_tab("One").add_group("Group").add_button("Go", icon="play", large=True)
    bar.pack(fill="x")
    settle(window)
    holder.tkraise()
    settle(window)
    assert button.winfo_containing(button.winfo_rootx() + 5, button.winfo_rooty() + 5) is button
    holder.pack_forget()
    settle(window)
    assert not button.winfo_viewable(), "the commands go with the ribbon"


def test_a_change_in_the_ribbon_does_not_lift_it_over_what_covers_the_window(window: tk.Tk) -> None:
    bar = build(window)
    cover = tk.Frame(window)
    cover.place(relwidth=1, relheight=1)
    settle(window)
    bar.tab("Home").groups[0].add_button("More of it", icon="star")
    bar.value = "Insert"
    settle(window)
    assert window.winfo_containing(window.winfo_rootx() + 20, bar.band.winfo_rooty() + 20) is cover


def test_the_keyboard_never_stays_in_what_is_hidden(window: tk.Tk) -> None:
    bar = build(window)
    group = bar.tab("Home").groups[1]
    box = group.add_widget(ttk.Entry(group))
    settle(window)
    box.focus_force()
    settle(window)
    bar.value = "Insert"
    settle(window)
    assert window.focus_get() is bar.strip
    bar.value = "Home"
    cut = command(bar, "Home", "Cut")
    cut.focus_set()
    settle(window)
    cut.configure(state="disabled")
    settle(window)
    assert window.focus_get() is command(bar, "Home", "Paste")
    command(bar, "Home", "Find").focus_set()
    settle(window)
    resize(window, 150)
    focus = window.focus_get()
    assert focus is not None and focus.winfo_viewable()


def test_long_and_empty_texts(window: tk.Tk) -> None:
    bar = build(window)
    tab = bar.add_tab("A very long name of a tab " * 20)
    group = tab.add_group("")
    long = group.add_button("word " * 400, icon="star", large=True)
    small = group.add_button("x" * 5000)
    bar.value = tab.text
    settle(window)
    assert long.winfo_width() < 200 and small.winfo_width() < 400 and all(len(text) < 100 for text in words(long) + words(small))
    assert bar.strip.box_of(tab)[2] <= bar.strip.winfo_width()
    assert ribbon.__all__
