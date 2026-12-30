"""EmojiPicker: categories, the search by name, picking, recent ones, and signs that cannot be drawn safely."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from tkraft import emojipicker, look, theme
from tkraft.emojipicker import EmojiPicker, catalogue, find, name_of

ROCKET, DOG, PIZZA = "\U0001F680", "\U0001F415", "\U0001F355"


def show(root: tk.Tk, **options: Any) -> EmojiPicker:
    root.deiconify()
    picker = EmojiPicker(root, **options)
    picker.pack()
    root.update()
    return picker


def click(picker: EmojiPicker, index: int) -> None:
    left, top, right, bottom = picker.signs.box_of(index)
    picker.signs.event_generate("<ButtonRelease-1>", x=(left + right) // 2, y=(top + bottom) // 2)
    picker.update()


def key(widget: tk.Misc, name: str) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate(name)
    widget.update()


def test_the_catalogue_has_named_signs_each_once() -> None:
    signs = [sign for group in catalogue().values() for sign in group]
    assert len(signs) == len(set(signs)) > 1000 and all(name_of(sign) for sign in signs)
    assert DOG in catalogue()["Nature"] and PIZZA in catalogue()["Food"] and ROCKET in catalogue()["Travel"]


def test_find_wants_every_word_and_puts_word_starts_first() -> None:
    assert find("rocket") == [ROCKET] and find("SLICE pizza") == [PIZZA]
    found = find("cat")
    assert name_of(found[0]).split()[0].startswith("cat") or "cat" in name_of(found[0]).split()
    assert find("") == [] and find("qqqq") == [] and find("x" * 100_000) == []


def test_starts_on_smileys_or_on_recent_and_a_category_shows_its_signs(tk_root: tk.Tk) -> None:
    picker = show(tk_root)
    assert picker.category == "Smileys" and picker.signs.signs == list(catalogue()["Smileys"])
    other = show(tk_root, recent=[DOG])
    assert other.category == "Recent" and other.signs.signs == [DOG]
    picker.category = "Food"
    assert picker.signs.signs == list(catalogue()["Food"])
    with pytest.raises(ValueError, match="Toys"):
        picker.category = "Toys"


def test_keys_in_the_category_list_change_the_signs(tk_root: tk.Tk) -> None:
    picker = show(tk_root)
    key(picker.categories, "<Down>")
    assert picker.category == "People" and picker.signs.signs == list(catalogue()["People"])
    key(picker.categories, "<End>")
    assert picker.category == "Symbols"


def test_click_picks_tells_and_remembers(tk_root: tk.Tk) -> None:
    picker = show(tk_root)
    picked: list[str] = []
    changed: list[str] = []
    picker.on_pick = picked.append
    picker.on_change = changed.append
    first, second = picker.signs.signs[0], picker.signs.signs[1]
    click(picker, 0)
    click(picker, 1)
    click(picker, 1)
    click(picker, 0)
    assert picked == [first, second, second, first] and changed == [first, second, first]
    assert picker.value == first and picker.recent == [first, second]
    picker.category = "Recent"
    assert picker.signs.signs == [first, second]


def test_the_keys_move_over_the_squares_and_enter_picks(tk_root: tk.Tk) -> None:
    picker = show(tk_root)
    picked: list[str] = []
    picker.on_pick = picked.append
    signs = picker.signs
    for name in ("<Right>", "<Right>", "<Down>"):
        key(signs, name)
    assert signs.at == 2 + signs.columns
    key(signs, "<Return>")
    assert picked == [signs.signs[2 + signs.columns]]
    assert picker.status.cget("text") == name_of(signs.signs[signs.at])
    key(signs, "<End>")
    assert signs.at == len(signs.signs) - 1 and signs.box_of(signs.at)[3] <= signs.winfo_height() + signs.side
    assert signs.top > 0
    key(signs, "<Home>")
    assert signs.at == 0 and signs.top == 0


def test_typing_searches_all_categories_and_enter_picks_the_first(tk_root: tk.Tk) -> None:
    picker = show(tk_root)
    picked: list[str] = []
    picker.on_pick = picked.append
    picker.search_box.entry.focus_force()
    tk_root.update()
    picker.search_box.entry.insert(0, "rocket")
    tk_root.update()
    assert picker.signs.signs == [ROCKET]
    key(picker.search_box.entry, "<Return>")
    assert picked == [ROCKET]
    picker.search_box.value = "zzzz"
    tk_root.update()
    assert picker.signs.signs == [] and picker.signs.find_withtag("empty")
    key(picker.search_box.entry, "<Down>")
    assert tk_root.focus_get() is picker.signs
    picker.category = "Food"
    assert picker.search_box.value == "" and picker.signs.signs == list(catalogue()["Food"])


def test_a_saved_recent_list_is_cleaned(tk_root: tk.Tk) -> None:
    saved = [DOG, "nonsense", "", DOG, PIZZA, *catalogue()["Objects"]]
    picker = EmojiPicker(tk_root, recent=saved)
    assert picker.recent[:2] == [DOG, PIZZA] and len(picker.recent) == emojipicker.MAX_RECENT
    for bad in ("abc", [1], 5):
        with pytest.raises(ValueError, match="recent"):
            picker.recent = bad  # type: ignore[assignment]
    with pytest.raises(ValueError, match="value"):
        picker.value = "ab"


def test_a_sign_from_a_colour_font_is_not_drawn_and_not_picked(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    tk_root._tkraft_colour_fonts = True  # type: ignore[attr-defined]
    bad = catalogue()["Smileys"][1]
    monkeypatch.setattr(emojipicker, "family_of", lambda _widget, _font, sign: "Noto Color Emoji" if sign == bad else "DejaVu Sans")
    picker = show(tk_root)
    picked: list[str] = []
    picker.on_pick = picked.append
    drawn = {picker.signs.itemcget(item, "text") for item in picker.signs.find_withtag("sign")}
    assert bad not in drawn and catalogue()["Smileys"][0] in drawn and len(picker.signs.find_withtag("missing")) == 1
    click(picker, 1)
    assert picked == [] and picker.value == "" and picker.recent == []
    key(picker.signs, "<Left>")
    key(picker.signs, "<Right>")
    assert "no safe font" in picker.status.cget("text")


@pytest.mark.parametrize("version, looked_up", [(0, True), (20304, True), (20306, False)])
def test_signs_are_looked_up_only_for_a_libxft_that_may_crash(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch, version: int, looked_up: bool) -> None:
    asked: list[str] = []
    monkeypatch.setattr(emojipicker, "xft_version", lambda: version)
    monkeypatch.setattr(emojipicker, "_colour_family", lambda _family: True)  # every font is a colour font
    monkeypatch.setattr(emojipicker, "family_of", lambda _widget, _font, sign: asked.append(sign) or "Noto Color Emoji")
    font = str(look.font(tk_root))
    assert emojipicker.drawable(tk_root, font, ROCKET) is not looked_up and bool(asked) is looked_up


def test_without_a_colour_font_nothing_is_looked_up(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    tk_root._tkraft_colour_fonts = False  # type: ignore[attr-defined]
    monkeypatch.setattr(emojipicker, "family_of", lambda *_args: pytest.fail("looked up"))
    assert show(tk_root).signs.find_withtag("sign")


def test_disabled(tk_root: tk.Tk) -> None:
    picker = show(tk_root, state="disabled")
    picked: list[str] = []
    picker.on_pick = picked.append
    click(picker, 0)
    left, top, width, high = picker.categories.row_box(4)
    for sequence in ("<ButtonPress-1>", "<ButtonRelease-1>"):
        picker.categories.event_generate(sequence, x=left + 10, y=top + high // 2)
    assert picked == [] and picker.category == "Smileys"
    assert picker.search_box.state == "disabled" and picker.signs.state == "disabled"
    picker.configure(state="normal")
    click(picker, 0)
    assert picked


@pytest.mark.parametrize("style", ["modern", "win95", "beos"])
def test_destroys_cleanly(tk_root: tk.Tk, style: str, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda *args: errors.append(args))
    look = theme.attach(tk_root, {"style": style})
    picker = show(tk_root)
    look.set_mode("dark")
    look.set_contrast("high")
    tk_root.update()
    picker.destroy()
    tk_root.update()
    assert errors == []


def test_a_letter_is_not_an_emoji(tk_root) -> None:
    picker = EmojiPicker(tk_root)
    with pytest.raises(ValueError):
        picker.value = "a"
    assert picker.value == ""
