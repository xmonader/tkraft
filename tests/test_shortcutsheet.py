"""ShortcutSheet: reading shortcuts, the groups and search, key caps, the opening keys and the warning."""

from __future__ import annotations

import tkinter as tk
import warnings
from typing import Any

import pytest

from tkraft import theme
from tkraft.actions import Action
from tkraft.shortcutsheet import ShortcutSheet, key_caps, parse_shortcut


@pytest.mark.parametrize(
    ("shortcut", "x11", "aqua"),
    [
        ("<Control-s>", ["Ctrl", "S"], ["\u2303", "S"]),
        ("<Control-S>", ["Ctrl", "Shift", "S"], ["\u2303", "\u21e7", "S"]),
        ("<Control-Shift-s>", ["Ctrl", "Shift", "S"], ["\u2303", "\u21e7", "S"]),
        ("Shift+Ctrl+s", ["Ctrl", "Shift", "S"], ["\u2303", "\u21e7", "S"]),
        ("<Command-comma>", ["Cmd", ","], ["\u2318", ","]),
        ("<Control-Key-1>", ["Ctrl", "1"], ["\u2303", "1"]),
        ("<Control-1>", ["Ctrl", "Click"], ["\u2303", "Click"]),
        ("<Double-Button-3>", ["Double Right click"], ["Double Right click"]),
        ("Ctrl++", ["Ctrl", "+"], ["\u2303", "+"]),
        ("+", ["+"], ["+"]),
        ("<Control-question>", ["Ctrl", "?"], ["\u2303", "?"]),
        ("<Return>", ["Enter"], ["Return"]),
        ("Alt+PageUp", ["Alt", "Page Up"], ["\u2325", "Page Up"]),
        ("<BackSpace>", ["Backspace"], ["\u232b"]),
        ("F11", ["F11"], ["F11"]),
    ],
)
def test_a_shortcut_is_written_with_the_names_of_the_platform(tk_root: tk.Tk, shortcut: str, x11: list, aqua: list) -> None:
    (chord,) = parse_shortcut(tk_root, shortcut)
    assert key_caps(chord, "x11") == x11 and key_caps(chord, "aqua") == aqua


def test_chords_and_virtual_events_and_windows_names(tk_root: tk.Tk) -> None:
    assert [key_caps(chord, "win32") for chord in parse_shortcut(tk_root, "<Control-k><Super-c>")] == [["Ctrl", "K"], ["Win", "C"]]
    assert key_caps(parse_shortcut(tk_root, "<<Copy>>")[0], "x11") == ["Ctrl", "C"]
    assert parse_shortcut(tk_root, "  ") == ()


@pytest.mark.parametrize("shortcut", ["<Control->", "<Control>", "<Foo-s>", "Foo+S", "Ctrl+", "Shift", "<<NoSuchThing>>", "<KeyPress>", "<>", "<<>>", "<Control-s><", "<Control-s", 3])
def test_a_text_that_is_no_shortcut_is_refused(tk_root: tk.Tk, shortcut: Any) -> None:
    with pytest.raises(ValueError, match="shortcut"):
        parse_shortcut(tk_root, shortcut)


def listed(sheet: ShortcutSheet) -> list[str]:
    window = sheet._window
    assert window is not None
    return list(window.list.rows)


def drawn(sheet: ShortcutSheet, tag: str) -> list[str]:
    window = sheet._window
    assert window is not None
    window.update()
    return [window.list.itemcget(item, "text") for item in window.list.find_withtag(tag)]


def opened(root: tk.Tk, entries: Any, **options: Any) -> ShortcutSheet:
    root.deiconify()
    root.update()
    sheet = ShortcutSheet(root, entries, **options)
    sheet.open()
    root.update()
    return sheet


def entries(root: tk.Tk) -> list[Any]:
    save = Action(root, "&Save", "<Control-s>")
    save.category = "File"  # type: ignore[attr-defined]
    silent = Action(root, "No key")
    return [save, ("Quit", "Ctrl+Q", "File"), {"title": "Zoom in", "shortcut": "Ctrl++", "category": "View"}, ("Help", "F1"), silent]


def test_the_commands_stand_in_their_groups_with_key_caps(tk_root: tk.Tk) -> None:
    sheet = opened(tk_root, entries(tk_root))
    assert listed(sheet) == ["Help", "File", "Save", "Quit", "View", "Zoom in"]
    assert drawn(sheet, "heading") == ["File", "View"]
    assert drawn(sheet, "title") == ["Help", "Save", "Quit", "Zoom in"]
    assert sorted(drawn(sheet, "key")) == sorted(["F1", "Ctrl", "S", "Ctrl", "Q", "Ctrl", "+"])
    window = sheet._window
    assert window is not None and len(window.list.find_withtag("cap")) == 7
    sheet.close()
    assert not sheet.is_open and tk_root.grab_current() is None


@pytest.mark.parametrize(("query", "found"), [("save", ["File", "Save"]), ("view", ["View", "Zoom in"]), ("ctrl+q", ["File", "Quit"]),
                                             ("CTRL file", ["File", "Save", "Quit"]), ("nothing like it", [])])
def test_search_looks_at_titles_groups_and_keys(tk_root: tk.Tk, query: str, found: list) -> None:
    sheet = opened(tk_root, entries(tk_root))
    assert sheet._window is not None
    sheet._window.search.value = query
    tk_root.update()
    assert listed(sheet) == found
    if not found:
        assert "No shortcut matches" in [sheet._window.list.itemcget(item, "text") for item in sheet._window.list.find_all()
                                         if sheet._window.list.type(item) == "text"]


def test_escape_empties_the_search_and_then_closes(tk_root: tk.Tk) -> None:
    sheet = opened(tk_root, entries(tk_root))
    assert sheet._window is not None
    entry = sheet._window.search.entry
    assert entry.focus_get() is entry
    sheet._window.search.value = "zoom"
    entry.event_generate("<Escape>")
    tk_root.update()
    assert sheet.is_open and sheet._window.search.value == ""
    entry.event_generate("<Escape>")
    tk_root.update()
    assert not sheet.is_open


def test_the_keys_scroll_a_long_list_and_only_the_rows_in_view_are_drawn(tk_root: tk.Tk) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sheet = opened(tk_root, [(f"Command {number}", f"F{number % 24 + 1}", "All") for number in range(500)])
    window = sheet._window
    assert window is not None and len(window.list.find_withtag("title")) < 30
    window.search.entry.event_generate("<Next>")
    tk_root.update()
    first = window.list.top
    assert first > 0 and drawn(sheet, "title")[0] == f"Command {first - 1}"
    window.list.focus_force()
    tk_root.update()
    window.list.event_generate("<End>")
    assert drawn(sheet, "title")[-1] == "Command 499"
    window.list.event_generate("<Home>")
    assert drawn(sheet, "heading") == ["All"]


def test_actions_are_read_when_the_sheet_opens(tk_root: tk.Tk) -> None:
    action = Action(tk_root, "Run", "<F5>")
    sheet = opened(tk_root, [action])
    sheet.close()
    action.text, action.shortcut = "Run all", "<F6>"
    sheet.open()
    assert listed(sheet) == ["Run all"] and drawn(sheet, "key") == ["F6"]


def test_two_commands_with_one_shortcut_are_reported(tk_root: tk.Tk) -> None:
    save = Action(tk_root, "Save", "<Control-s>")
    with pytest.warns(UserWarning, match=r"Ctrl\+S.*'Save' and 'Search'"):
        sheet = ShortcutSheet(tk_root, [save, ("Search", "Ctrl+S")])
    assert sheet.duplicates == [("Ctrl+S", ["Save", "Search"])]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        ShortcutSheet(tk_root, [save, save, ("Quit", "Ctrl+Q"), ("Quit", "Ctrl+Q"), ("Upper", "<Control-S>")])
        fine = ShortcutSheet(tk_root, [save, ("Other", "F2")])
    assert fine.duplicates == []
    other = Action(tk_root, "Later", "")
    later = ShortcutSheet(tk_root, [save, other])
    other.shortcut = "<Control-s>"
    tk_root.deiconify()
    with pytest.warns(UserWarning, match="Later"):
        later.open()


@pytest.mark.parametrize("bad", ["Ctrl+S", {"title": "x"}, [("only",)], [("a", "F1", "b", "c")], [("", "F1")], [(None, "F1")],
                                 [{"title": "x", "shortcut": "F1", "extra": 1}], [5], 7, [("x", "Nope+Q")]])
def test_entries_that_cannot_be_read_are_refused_and_the_old_ones_stay(tk_root: tk.Tk, bad: Any) -> None:
    sheet = ShortcutSheet(tk_root, [("Help", "F1")])
    with pytest.raises(ValueError):
        sheet.set_entries(bad)
    tk_root.deiconify()
    sheet.open()
    assert listed(sheet) == ["Help"]


def test_no_entries_says_so_and_a_change_reaches_an_open_sheet(tk_root: tk.Tk) -> None:
    sheet = opened(tk_root, None)
    assert listed(sheet) == []
    sheet.set_entries([("Help", "F1")])
    assert listed(sheet) == ["Help"]


@pytest.mark.parametrize("key", ["<F1>", "<Control-question>"])
def test_f1_and_ctrl_question_open_and_close_it_only_when_asked_for(tk_root: tk.Tk, key: str) -> None:
    tk_root.deiconify()
    entry = tk.Entry(tk_root)
    entry.pack()
    tk_root.update()
    quiet = ShortcutSheet(tk_root, [("Help", "F1")])
    entry.focus_force()
    tk_root.update()
    entry.event_generate(key)
    tk_root.update()
    assert not quiet.is_open
    sheet = ShortcutSheet(tk_root, [("Help", "F1")], bind_keys=True)
    entry.event_generate(key)
    tk_root.update()
    assert sheet.is_open and sheet._window is not None
    sheet._window.search.entry.event_generate(key)
    tk_root.update()
    assert not sheet.is_open
    assert tk_root.focus_get() is entry
    sheet.destroy()
    entry.event_generate(key)
    tk_root.update()
    assert not sheet.is_open


@pytest.mark.parametrize(("style", "mode"), [("modern", "dark"), ("win95", "light"), ("beos", "light")])
def test_it_opens_in_every_style_and_with_high_contrast(tk_root: tk.Tk, style: str, mode: str) -> None:
    theme.attach(tk_root, {"style": style, "mode": mode})
    sheet = opened(tk_root, entries(tk_root))
    theme.get(tk_root).set_contrast("high")
    tk_root.update()
    assert drawn(sheet, "title") == ["Help", "Save", "Quit", "Zoom in"]
    sheet.close()


@pytest.mark.parametrize(("text", "sequence"), [("Ctrl+f4", "<Control-F4>"), ("Ctrl+PgUp", "<Control-Prior>"), ("Ctrl+PgDn", "<Control-Next>")])
def test_function_and_page_keys_written_two_ways_are_the_same_keys(tk_root: tk.Tk, text: str, sequence: str) -> None:
    assert parse_shortcut(tk_root, text) == parse_shortcut(tk_root, sequence)


def test_a_sheet_can_be_destroyed_after_its_master_and_gives_back_its_keys(tk_root: tk.Tk) -> None:
    frame = tk.Frame(tk_root)
    before = tk_root.bind("<F1>")
    sheet = ShortcutSheet(frame, [], bind_keys=True)
    frame.destroy()
    sheet.destroy()
    assert tk_root.bind("<F1>").strip() == before.strip()
