"""FontCombo: the list and its fonts, typing to find, recent families, fixed width, symbol and emoji fonts."""

from __future__ import annotations

import gc
import tkinter as tk
from tkinter import font as tkfont
from typing import Any

import pytest

from tkraft import choosers, theme
from tkraft.fontcombo import FontCombo

MANY = [f"Family {number:03d}" for number in range(400)]


@pytest.fixture
def errors(tk_root: tk.Tk) -> Any:
    found: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: found.append(error)  # type: ignore[method-assign]
    yield found
    assert found == []


def show(root: tk.Tk, items: list[str] | None = None, **options: Any) -> FontCombo:
    root.deiconify()
    later = {name: options.pop(name) for name in ("value", "recent") if items is not None and name in options}
    combo = FontCombo(root, **options)
    if items is not None:
        combo.items = items
    for name, value in later.items():
        setattr(combo, name, value)
    combo.pack()
    root.update()
    combo.entry.focus_force()
    root.update()
    return combo


def settle(combo: FontCombo) -> None:
    """Run the event loop until every font of the rows in view is open."""
    for _turn in range(2000):
        combo.update()
        rows = combo._list
        if rows is None or (rows._loader is None and rows._job is None and (combo._fixed is None or not combo._fixed.left)):
            return
        combo.after(2)
    raise AssertionError("the list never settled")


def press(combo: FontCombo, key: str) -> None:
    combo.entry.event_generate(f"<KeyPress-{key}>")
    combo.update()


def names(combo: FontCombo) -> list[str]:
    rows = combo._list
    assert rows is not None
    return [rows.itemcget(item, "text") for item in rows.find_withtag("name")]


def font_of(combo: FontCombo, row: int) -> str:
    assert combo._list is not None
    return str(combo._list.itemcget(f"name{row}", "font"))


def family_of(combo: FontCombo, row: int) -> str:
    return str(tkfont.Font(combo, name=font_of(combo, row), exists=True).cget("family"))


def test_only_the_rows_in_view_get_a_font_and_no_font_is_left_behind(tk_root: tk.Tk, errors: list) -> None:
    tk_root.deiconify()
    FontCombo(tk_root).destroy()
    gc.collect()
    before = len(tkfont.names(tk_root))
    combo = show(tk_root, MANY)
    press(combo, "Down")
    settle(combo)
    assert names(combo)[:3] == MANY[:3]
    assert [family_of(combo, row) for row in range(3)] == MANY[:3]  # each name in its own face
    assert 0 < len(combo._faces._fonts) <= 10
    for _page in range(12):
        press(combo, "Next")
        settle(combo)
    assert len(combo._faces._fonts) <= choosers.FACES
    press(combo, "Escape")
    assert not combo.is_open
    opened = len(tkfont.names(tk_root))
    for _time in range(3):
        press(combo, "Down")
        settle(combo)
        press(combo, "Escape")
    assert len(tkfont.names(tk_root)) <= opened + 10  # opening again does not pile up fonts
    combo.destroy()
    del combo
    gc.collect()
    tk_root.update()
    assert len(tkfont.names(tk_root)) <= before + 2  # the program's own cached fonts stay


def test_opening_hundreds_of_families_returns_before_their_fonts_are_open(tk_root: tk.Tk, errors: list) -> None:
    combo = show(tk_root, MANY)
    combo.open_list()
    assert len(combo._faces._fonts) == 0  # nothing was opened while the list was made


def test_typing_finds_a_family_and_enter_chooses_it(tk_root: tk.Tk, errors: list) -> None:
    combo = show(tk_root, ["Alpha", "Beta Mono", "Gamma Beta", "Delta"])
    seen: list[str] = []
    combo.on_change = seen.append
    for letter in "bet":
        press(combo, letter)
    settle(combo)
    assert names(combo) == ["Beta Mono", "Gamma Beta"]
    press(combo, "Return")
    assert combo.value == "Beta Mono" and seen == ["Beta Mono"] and combo.recent == ["Beta Mono"] and not combo.is_open
    for letter in "zz":  # the chosen name is selected: typing starts a new search
        press(combo, letter)
    assert names(combo) == [] and combo.entry.get() == "zz"
    press(combo, "Return")
    assert combo.value == "Beta Mono" and combo.entry.get() == "Beta Mono"


def test_recent_families_stand_on_top_above_a_line(tk_root: tk.Tk, errors: list) -> None:
    combo = show(tk_root, ["Alpha", "Beta", "Gamma", "Delta"], max_rows=10)
    combo.recent = ["delta", "No Such Font", "Beta", "Beta"]
    assert combo.recent == ["Delta", "Beta"]
    combo.value = "Gamma"  # set by the program: not a choice of the user
    assert combo.recent == ["Delta", "Beta"]
    press(combo, "Down")
    settle(combo)
    assert names(combo) == ["Delta", "Beta", "Alpha", "Beta", "Gamma", "Delta"]
    rows = combo._list
    assert rows is not None
    (split,) = rows.find_withtag("split")
    assert rows.coords(split)[1] == 2 * rows.row_height - 1
    assert combo.active is None
    press(combo, "Down")
    press(combo, "Down")
    press(combo, "Return")
    assert combo.value == "Beta" and combo.recent == ["Beta", "Delta"]
    press(combo, "a")
    assert names(combo)[0] == "Alpha" and combo._list is not None and not combo._list.find_withtag("split")


def test_the_list_opens_at_the_top_with_recent_families_and_else_at_the_chosen_one(tk_root: tk.Tk, errors: list) -> None:
    combo = show(tk_root, MANY, value=MANY[300])
    press(combo, "Down")
    settle(combo)
    assert combo._list is not None and combo._list.row_box(300) is not None and combo.active == MANY[300]
    press(combo, "Escape")
    combo.recent = [MANY[200]]
    press(combo, "Down")
    settle(combo)
    assert combo._list.top == 0 and names(combo)[0] == MANY[200]


def test_the_recent_list_is_short_and_a_click_adds_to_it(tk_root: tk.Tk, errors: list) -> None:
    combo = show(tk_root, MANY)
    combo.recent = MANY[:9]
    assert combo.recent == MANY[:5]
    press(combo, "Down")
    settle(combo)
    rows = combo._list
    assert rows is not None
    y = 6 * rows.row_height + 5
    rows.event_generate("<ButtonPress-1>", x=20, y=y)
    rows.event_generate("<ButtonRelease-1>", x=20, y=y)
    tk_root.update()
    assert combo.value == MANY[1] and combo.recent == [MANY[1], MANY[0], MANY[2], MANY[3], MANY[4]]


def test_a_symbol_font_keeps_a_readable_name_and_an_emoji_font_is_never_opened(tk_root: tk.Tk, errors: list) -> None:
    combo = show(tk_root, ["Plain", "Standard Symbols PS", "Noto Color Emoji"])
    press(combo, "Down")
    settle(combo)
    rows = combo._list
    assert rows is not None
    assert family_of(combo, 0) == "Plain" and font_of(combo, 1) == str(rows.font()) and font_of(combo, 2) == str(rows.font())
    assert [tkfont.Font(combo, name=rows.itemcget(item, "font"), exists=True).cget("family") for item in rows.find_withtag("face")] == ["Standard Symbols PS"]
    assert "Noto Color Emoji" not in combo._faces._fonts


def test_fixed_only_offers_the_fixed_width_families(tk_root: tk.Tk, errors: list, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(choosers._FixedFonts, "is_fixed", lambda _self, family: "Mono" in family)
    tk_root.__dict__.pop("_tkraft_fixed_fonts", None)
    combo = show(tk_root, ["Alpha", "Beta Mono", "Gamma", "Delta Mono"], value="Alpha", recent=["Alpha", "Delta Mono"], max_rows=10)
    combo.fixed_only = True
    assert combo.value == ""  # it was not of fixed width
    press(combo, "Down")
    settle(combo)
    assert names(combo) == ["Delta Mono", "Beta Mono", "Delta Mono"]
    press(combo, "Escape")
    with pytest.raises(ValueError, match="Gamma"):
        combo.value = "Gamma"
    combo.value = "beta mono"
    assert combo.value == "Beta Mono"
    combo.fixed_only = False
    press(combo, "Down")
    settle(combo)
    assert "Gamma" in names(combo)


def test_the_real_fonts_of_this_computer_are_listed(tk_root: tk.Tk, errors: list) -> None:
    combo = show(tk_root)
    assert combo.items == choosers.font_families(tk_root) and combo.items
    combo.value = combo.items[0].upper()
    assert combo.value == combo.items[0]
    combo.value = None
    assert combo.value == ""


@pytest.mark.parametrize(("options", "match"), [({"value": "No Such Font At All"}, "No Such Font"), ({"recent": "Arial"}, "recent"),
                                                 ({"recent": [3]}, "recent"), ({"recent": None}, "recent"), ({"max_rows": 0}, "max_rows"),
                                                 ({"state": "off"}, "state")])
def test_wrong_options_are_named(tk_root: tk.Tk, options: dict, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        FontCombo(tk_root, **options)


def test_a_disabled_combo_does_not_open_and_destroying_an_open_one_leaves_nothing(tk_root: tk.Tk, errors: list) -> None:
    combo = show(tk_root, MANY, state="disabled")
    combo.open_list()
    assert not combo.is_open
    combo.configure(state="normal")
    combo.open_list()
    combo.update_idletasks()
    combo.destroy()  # while its fonts are still being opened
    for _turn in range(20):
        tk_root.update()
        tk_root.after(2)
    assert not [child for child in tk_root.winfo_children() if isinstance(child, tk.Toplevel)]


@pytest.mark.parametrize(("style", "mode"), [("modern", "light"), ("modern", "dark"), ("win95", "light"), ("beos", "light")])
def test_the_list_draws_in_every_style(tk_root: tk.Tk, errors: list, style: str, mode: str) -> None:
    theme.attach(tk_root, {"style": style, "mode": mode})
    combo = show(tk_root, ["Alpha", "Standard Symbols PS"], value="Alpha")
    press(combo, "Down")
    settle(combo)
    theme.get(tk_root).set_contrast("high")
    settle(combo)
    assert names(combo) == ["Alpha", "Standard Symbols PS"]


def test_looking_for_fixed_fonts_keeps_the_place_and_the_highlight(tk_root: tk.Tk, errors: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The list grows while it is open: what the user scrolled or moved to must stay."""
    tk_root.__dict__.pop("_tkraft_fixed_fonts", None)
    monkeypatch.setattr(choosers._FixedFonts, "is_fixed", lambda _self, _family: True)
    combo = show(tk_root, MANY, fixed_only=True)
    combo.fixed_only = True
    finder = combo._finder()
    finder.known.update({name: True for name in MANY[100:200]})
    combo.recent = [MANY[150]]
    monkeypatch.setattr(choosers._FixedFonts, "_again", lambda _self: None)  # the test hands out the portions
    combo.open_list()
    combo.update()
    rows = combo._list
    assert rows is not None
    rows.top = 40
    top = combo.shown[40]
    finder.known.update({name: True for name in MANY[:100]})
    finder.found()
    assert combo.shown[rows.top] == top
    place = len(combo.shown) - 1 - combo.shown[::-1].index(MANY[150])  # its line below the recent one
    combo._navigated, combo._active = True, place
    finder.known.update({name: True for name in MANY[200:]})
    finder.found()
    assert combo.active == MANY[150] and combo._active > 0
    combo.close_list()
    tk_root.__dict__.pop("_tkraft_fixed_fonts", None)


def test_emoji_fonts_are_not_opened_to_find_the_fixed_ones(tk_root: tk.Tk, errors: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    tk_root.__dict__.pop("_tkraft_fixed_fonts", None)
    opened: list[str] = []
    monkeypatch.setattr(choosers._FixedFonts, "is_fixed", lambda _self, family: opened.append(family) or True)
    combo = show(tk_root, ["Noto Color Emoji", "Plain Mono"], fixed_only=True)
    combo.open_list()
    settle(combo)
    assert combo.shown == ["Plain Mono"] and opened == ["Plain Mono"]
    with pytest.raises(ValueError, match="not one of"):
        combo.value = "Noto Color Emoji"
    assert "Noto Color Emoji" not in opened
    combo.close_list()
    tk_root.__dict__.pop("_tkraft_fixed_fonts", None)
