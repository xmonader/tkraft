"""SearchBox, TagInput and Breadcrumb."""

from __future__ import annotations

import time
import tkinter as tk
from typing import Any

import pytest

from test_controls_buttons import click, key, show
from tkraft import search


def pump(root: tk.Tk, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        time.sleep(0.005)


def test_a_search_box_searches_on_enter_and_not_while_typing(tk_root: tk.Tk) -> None:
    box = show(tk_root, search.SearchBox(tk_root, search_on="enter"), 220, 30)
    heard: list[str] = []
    box.on_search = heard.append
    box.value = "tk"
    pump(tk_root, 0.1)
    assert heard == []
    box.entry.focus_force()
    box.entry.event_generate("<Return>")
    assert heard == ["tk"]


def test_a_search_box_in_change_mode_waits_for_a_pause_and_searches_once(tk_root: tk.Tk) -> None:
    box = show(tk_root, search.SearchBox(tk_root, search_on="change", delay=60), 220, 30)
    heard: list[str] = []
    box.on_search = heard.append
    for text in ("t", "tk", "tki"):
        box.value = text
        pump(tk_root, 0.01)
    assert heard == []
    pump(tk_root, 0.25)
    assert heard == ["tki"]
    box.entry.event_generate("<Return>")  # Enter searches at once and cancels what waits
    box.value = "x"
    box.search()
    pump(tk_root, 0.2)
    assert heard == ["tki", "x"]


def test_the_clear_button_and_escape_empty_the_box_and_search_for_nothing(tk_root: tk.Tk) -> None:
    box = show(tk_root, search.SearchBox(tk_root, value="abc"), 220, 30)
    heard: list[str] = []
    box.on_search = heard.append
    assert box.clear_button.winfo_manager() == "pack"
    box.clear_button.event_generate("<Button-1>")
    assert box.value == "" and heard == [""]
    assert box.clear_button.winfo_manager() == ""  # nothing to clear: the button is gone
    box.value = "zz"
    box.entry.focus_force()
    box.entry.event_generate("<Escape>")
    assert box.value == "" and heard == ["", ""]
    box.clear()  # already empty: no second search
    assert heard == ["", ""]


def test_a_disabled_search_box_cannot_be_typed_in_or_cleared_and_shows_no_clear_button(tk_root: tk.Tk) -> None:
    box = show(tk_root, search.SearchBox(tk_root, value="abc", state="disabled"), 220, 30)
    assert str(box.entry.cget("state")) == "disabled" and box.clear_button.winfo_manager() == ""
    box.clear()
    assert box.value == "abc"
    box.configure(state="normal")
    assert str(box.entry.cget("state")) == "normal" and box.clear_button.winfo_manager() == "pack"


def test_a_search_box_shows_its_hint_only_while_empty_and_refuses_bad_settings(tk_root: tk.Tk) -> None:
    box = show(tk_root, search.SearchBox(tk_root, placeholder="Find"), 220, 30)
    assert box._hint.label.winfo_manager() == "place"
    box.value = "x"
    assert box._hint.label.winfo_manager() == ""
    with pytest.raises(ValueError, match="search_on must be"):
        search.SearchBox(tk_root, search_on="never")
    with pytest.raises(ValueError, match="delay must be"):
        search.SearchBox(tk_root, delay=-1)
    with pytest.raises(ValueError, match="whole number"):
        search.SearchBox(tk_root, delay=1.5)


def test_a_search_box_that_is_destroyed_while_waiting_does_not_search_later(tk_root: tk.Tk) -> None:
    box = show(tk_root, search.SearchBox(tk_root, search_on="change", delay=30), 220, 30)
    heard: list[str] = []
    box.on_search = heard.append
    box.value = "gone"
    box.destroy()
    pump(tk_root, 0.15)
    assert heard == []


def test_a_tag_input_makes_a_tag_on_enter_and_on_a_comma(tk_root: tk.Tk) -> None:
    tags = show(tk_root, search.TagInput(tk_root, tags=["python"]), 260, 32)
    seen: list[Any] = []
    tags.on_change = seen.append
    tags.variable.set("tkinter")
    tags.entry.focus_force()
    tags.entry.event_generate("<Return>")
    assert tags.value == ["python", "tkinter"] and tags.variable.get() == ""
    tags.variable.set("sqlite,go, ru")
    assert tags.value == ["python", "tkinter", "sqlite", "go"] and tags.variable.get() == "ru"
    assert seen[-1] == ["python", "tkinter", "sqlite", "go"]


def test_a_tag_input_refuses_empty_duplicate_and_surplus_tags(tk_root: tk.Tk) -> None:
    tags = show(tk_root, search.TagInput(tk_root, tags=["a"], max_tags=2), 260, 32)
    assert tags.add("  ") is False
    assert tags.add("A") is False  # the same tag in another case
    assert tags.add("b") is True
    assert tags.add("c") is False  # one too many
    assert tags.value == ["a", "b"]
    loose = search.TagInput(tk_root, allow_duplicates=True)
    assert loose.add("x") and loose.add("x") and loose.value == ["x", "x"]
    assert loose.add("a,b") is False
    with pytest.raises(ValueError, match="already there"):
        search.TagInput(tk_root, tags=["a", "A"])
    with pytest.raises(ValueError, match="comma"):
        search.TagInput(tk_root, tags=["a,b"])
    with pytest.raises(ValueError, match="at most 100"):
        search.TagInput(tk_root, tags=["x" * 101])


def test_backspace_in_an_empty_box_removes_the_last_tag_and_in_a_typed_box_edits_the_text(tk_root: tk.Tk) -> None:
    tags = show(tk_root, search.TagInput(tk_root, tags=["a", "b"]), 260, 32)
    tags.entry.focus_force()
    tags.entry.event_generate("<BackSpace>")
    assert tags.value == ["a"]
    tags.variable.set("xy")
    tags.entry.event_generate("<BackSpace>")
    assert tags.value == ["a"]


def test_the_cross_on_a_chip_removes_that_tag(tk_root: tk.Tk) -> None:
    tags = show(tk_root, search.TagInput(tk_root, tags=["a", "b", "c"]), 260, 32)
    crosses = [part for chip in tags._chips for part in chip.winfo_children() if isinstance(part, tk.Label) and part.cget("text") == "\u00d7"]
    assert len(crosses) == 3
    crosses[1].event_generate("<Button-1>")
    assert tags.value == ["a", "c"] and len(tags._chips) == 2


def test_a_disabled_tag_input_has_no_crosses_and_changes_nothing(tk_root: tk.Tk) -> None:
    tags = show(tk_root, search.TagInput(tk_root, tags=["a"], state="disabled"), 260, 32)
    assert not [part for chip in tags._chips for part in chip.winfo_children() if isinstance(part, tk.Label) and part.cget("text") == "\u00d7"]
    assert tags.add("b") is False and tags.remove("a") is False
    assert tags.value == ["a"]


def test_tag_chips_wrap_to_a_new_row_and_the_entry_stays_in_view(tk_root: tk.Tk) -> None:
    tags = show(tk_root, search.TagInput(tk_root, tags=[f"tag number {n}" for n in range(8)]), 200, 60)
    tk_root.update()
    tags._layout()
    rows = {int(chip.place_info()["y"]) for chip in tags._chips}
    assert len(rows) > 1
    entry_y = int(tags.entry.place_info()["y"])
    assert 0 <= entry_y < tags.winfo_height()


def test_suggestions_appear_while_typing_and_a_pick_becomes_a_tag(tk_root: tk.Tk) -> None:
    tags = show(tk_root, search.TagInput(tk_root, suggestions=["tkinter", "tkrad", "sqlite"]), 260, 32)
    tags.entry.focus_force()
    tk_root.update()
    tags.variable.set("tk")
    tk_root.update()
    assert tags._listbox is not None and list(tags._listbox.get(0, "end")) == ["tkinter", "tkrad"]
    tags.entry.event_generate("<Down>")
    tags.entry.event_generate("<Down>")
    tags.entry.event_generate("<Return>")
    assert tags.value == ["tkrad"] and tags._listbox is None
    tags.variable.set("tk")
    tk_root.update()
    assert list(tags._listbox.get(0, "end")) == ["tkinter"]  # one that is already a tag is not offered again
    tags.entry.event_generate("<Escape>")
    assert tags._listbox is None
    tags.variable.set("zzz")
    assert tags._listbox is None


def test_a_breadcrumb_reports_the_segment_and_the_path_up_to_it(tk_root: tk.Tk) -> None:
    crumb = show(tk_root, search.Breadcrumb(tk_root, path=["Home", "Projects", "TKRad"]), 300, 28)
    heard: list[Any] = []
    crumb.on_select = lambda index, path: heard.append((index, path))
    crumb.update()
    crumb.redraw()
    middle = next(box for box in crumb._boxes if box[2] == 1)
    click(crumb, int((middle[0] + middle[1]) / 2), 14)
    assert heard == [(1, ["Home", "Projects"])]
    click(crumb, 290, 14)  # past the last segment: nothing
    assert len(heard) == 1
    assert crumb.path == ["Home", "Projects", "TKRad"]  # it does not move by itself


def test_a_breadcrumb_folds_leading_segments_into_a_menu_when_they_do_not_fit(tk_root: tk.Tk) -> None:
    crumb = show(tk_root, search.Breadcrumb(tk_root, path=["Home", "Documents", "Projects", "TKRad", "src", "tkrad"]), 150, 28)
    crumb.redraw()
    assert crumb._first_shown > 0
    assert crumb._boxes[0][2] == search.Breadcrumb.FOLDED
    shown = [box[2] for box in crumb._boxes if box[2] >= 0]
    assert shown[-1] == 5  # the last segment is always there
    heard: list[Any] = []
    crumb.on_select = lambda index, path: heard.append(index)
    opened: list[int] = []
    crumb.menu = None
    original = tk.Menu.tk_popup
    tk.Menu.tk_popup = lambda self, x, y, entry="": opened.append(self.index("end"))  # type: ignore[method-assign]
    try:
        click(crumb, int(crumb._boxes[0][0]) + 3, 14)
    finally:
        tk.Menu.tk_popup = original  # type: ignore[method-assign]
    assert opened == [crumb._first_shown - 1]
    crumb.menu.invoke(0)
    assert heard == [0]
    wide = show(tk_root, search.Breadcrumb(tk_root, path=["Home", "Documents"]), 400, 28)
    wide.redraw()
    assert wide._first_shown == 0 and all(box[2] >= 0 for box in wide._boxes)


def test_a_breadcrumb_is_driven_from_the_keyboard_and_a_disabled_one_is_not(tk_root: tk.Tk) -> None:
    crumb = show(tk_root, search.Breadcrumb(tk_root, path=["A", "B", "C"]), 300, 28)
    heard: list[int] = []
    crumb.on_select = lambda index, path: heard.append(index)
    key(crumb, "Left")
    key(crumb, "Return")
    assert heard == [1]
    key(crumb, "Left")
    key(crumb, "space")
    assert heard == [1, 0]
    key(crumb, "Right")
    key(crumb, "Right")
    key(crumb, "Right")  # stays on the last
    key(crumb, "Return")
    assert heard == [1, 0, 2]
    crumb.configure(state="disabled")
    key(crumb, "Return")
    click(crumb, 10, 14)
    assert heard == [1, 0, 2]


def test_a_breadcrumb_with_a_path_set_later_moves_its_cursor_to_the_end(tk_root: tk.Tk) -> None:
    crumb = show(tk_root, search.Breadcrumb(tk_root, path=[]), 300, 28)
    crumb.redraw()
    assert crumb._boxes == []
    crumb.path = ["A", "B"]
    crumb.redraw()
    assert [box[2] for box in crumb._boxes] == [0, 1]
