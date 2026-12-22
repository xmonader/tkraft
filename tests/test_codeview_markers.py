"""CodeEditor: markers under the text and beside it, their messages, and how they follow the text."""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable
from typing import Any

import pytest

from tkraft import code_margin, theme
from tkraft.codeview import CodeEditor, Marker

SOURCE = "alpha = beta\nif alpha:\n    gamma(alpha)\nend\n"


def shown(root: tk.Tk, value: str = SOURCE, **options: Any) -> CodeEditor:
    root.deiconify()
    root.geometry("400x300+20+20")
    editor = CodeEditor(root, value=value, width=10, height=5, completer=None, **options)
    editor.pack(fill="both", expand=True)
    root.update()
    editor.text.focus_force()
    root.update()
    return editor


def wait(editor: CodeEditor, until: Callable[[], Any]) -> bool:
    for _ in range(200):
        editor.update()
        if until():
            return True
        time.sleep(0.01)
    return False


def waves(editor: CodeEditor) -> list[tuple[int, int, int, int]]:
    """The places of the waves on the screen, as Tk has them."""
    editor.update()
    labels = editor._overlays._labels[: len(editor._overlays.pieces)]
    assert all(label.winfo_ismapped() for label in labels)
    assert not any(label.winfo_ismapped() for label in editor._overlays._labels[len(labels):])
    return [(label.winfo_x(), label.winfo_y(), label.winfo_width(), label.winfo_height()) for label in labels]


def places(editor: CodeEditor) -> list[tuple[int, int, int | None]]:
    return [(marker.line, marker.column, marker.end_column) for marker in editor.markers]


def test_a_wave_lies_under_the_marked_text(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.set_markers([Marker(1, 8, 12, "error", "beta is not defined")])
    (x, y, width, height), = waves(editor)
    first, last = editor.text.bbox("1.8"), editor.text.bbox("1.11")
    line = editor.text.dlineinfo("1.0")
    assert (x, width) == (first[0], last[0] + last[2] - first[0])
    assert y + height == line[1] + line[3] and y >= line[1] + line[3] - 4, "in the free space under the letters"
    editor.clear_markers()
    assert waves(editor) == [] and editor.markers == [] and editor.marks.rows == []


def test_the_waves_follow_scrolling_both_ways_and_only_those_in_view_exist(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, ("x" * 300 + "\n") * 2000)
    editor.set_markers([Marker(line, 20, 30, "warning", "long") for line in range(1, 2001)])
    assert 5 < len(waves(editor)) < 40
    editor.text.yview_moveto(0.5)
    editor.text.xview_scroll(5, "units")
    top = int(editor.text.index("@0,0").split(".")[0])
    found = waves(editor)
    assert top > 900 and len(editor._overlays._labels) < 40
    for number, (x, y, _width, height) in enumerate(found[1:5], top + 1):
        line = editor.text.dlineinfo(f"{number}.0")
        assert x == editor.text.bbox(f"{number}.20")[0] and y + height == line[1] + line[3]
    editor.text.xview_moveto(0.9)
    assert all(x + width <= 0 for x, _y, width, _height in waves(editor)), "scrolled out at the left"


def test_a_wave_goes_on_in_the_next_row_of_a_wrapped_line(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "word " * 40 + "\nnext", wrap="word")
    editor.set_markers([Marker(1, 0, 199, "info", "all")])
    found = waves(editor)
    assert len(found) == editor._count("displaylines", "1.0", "1.end") + 1 > 2
    assert len({y for _x, y, _width, _height in found}) == len(found)
    assert editor.gutter.dlineinfo("2.0")[1] == editor.text.dlineinfo("2.0")[1], "the numbers know of the wrapped rows"
    editor.text.yview_scroll(2, "units")
    editor.update()
    assert editor.gutter.dlineinfo("2.0")[1] == editor.text.dlineinfo("2.0")[1]


def test_the_selection_hides_the_part_of_a_wave_it_covers(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.set_markers([Marker(1, 8, 12)])
    whole = waves(editor)[0]
    editor.text.tag_add("sel", "1.0", "1.10")
    (x, _y, width, _height), = waves(editor)
    assert x == editor.text.bbox("1.10")[0] and width == whole[2] // 2
    editor.text.tag_add("sel", "1.0", "2.0")
    assert waves(editor) == []


def test_the_gutter_shows_the_worst_kind_of_a_line_and_of_the_lines_hidden_in_it(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.set_markers([Marker(2, 3, 8, "info", "one"), Marker(3, 4, 9, "warning", "two"), Marker(3, 10, 15, "error", "three")])
    editor.update()
    assert [row[0] for row in editor.marks.rows] == [2, 3]
    info, worst = (row[3] for row in editor.marks.rows)
    editor.fold(2)
    editor.update()
    assert [(row[0], row[3]) for row in editor.marks.rows] == [(2, worst)] and info is not worst
    editor.marks.event_generate("<Motion>", x=5, y=editor.marks.rows[0][1] + 5)
    editor._mark_tip.show()
    assert editor._mark_tip._text() == "one\ntwo\nthree" and editor._mark_tip._tip.winfo_exists()
    editor.marks.event_generate("<Button-1>", x=5, y=editor.marks.rows[0][1] + 5)
    assert editor.text.index("insert") == "2.3"


def test_the_message_shows_when_the_pointer_rests_on_the_text_or_the_wave(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    from tkraft import tooltip

    monkeypatch.setattr(tooltip, "DELAY_MS", 10)
    editor = shown(tk_root)
    editor.set_markers([Marker(1, 8, 12, "error", "beta is not defined")])
    x, y, width, height = editor.text.bbox("1.9")
    editor.text.event_generate("<Motion>", x=x + 1, y=y + 3)
    assert wait(editor, lambda: editor._tip._tip)
    editor.text.event_generate("<Motion>", x=x + 1, y=y + 5 * height)
    assert editor._tip._tip is None
    (left, _top, _width, _height), = waves(editor)
    label = editor._overlays._labels[0]
    label.event_generate("<Motion>", x=2, y=1)
    assert wait(editor, lambda: editor._tip._tip), "the wave passes the pointer on"
    label.event_generate("<Button-1>", x=x - left, y=1)
    label.event_generate("<ButtonRelease-1>", x=x - left, y=1)
    assert editor.text.index("insert") == "1.9" and editor._tip._tip is None


def test_f8_goes_round_the_markers_and_shows_the_message(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.set_markers([Marker(3, 4, 9, "error", "gamma"), Marker(1, 8, 12, "warning", "beta")])
    editor.fold(2)
    seen = []
    for key in ("<F8>", "<F8>", "<F8>", "<Shift-F8>"):
        editor.text.event_generate(key)
        editor.update()
        seen.append(editor.text.index("insert"))
        assert editor._tip._tip is not None and editor._message(editor._pointed) == ("beta" if seen[-1] == "1.8" else "gamma")
    assert seen == ["1.8", "3.4", "1.8", "3.4"] and editor.folded_lines == [], "a hidden marker comes into view"
    editor.text.event_generate("<Right>")
    editor.update()
    assert editor._tip._tip is None
    editor.clear_markers()
    assert editor.next_marker() is None and editor.previous_marker() is None


def test_markers_follow_their_text(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.set_markers([Marker(1, 8, 12), Marker(3, 4, 9), Marker(3, 10, 15)])
    editor.text.insert("1.0", "\U0001f600é = 1; ")
    assert places(editor) == [(1, 16, 20), (3, 4, 9), (3, 10, 15)], "columns count characters, also those beyond U+FFFF"
    editor.text.insert("1.17", "= ")
    assert places(editor)[0] == (1, 18, 22), "text put right in front does not belong to it"
    editor.text.delete("1.17", "1.19")
    editor.text.insert("2.0", "new\nlines\n")
    editor.text.insert("5.6", "MM")
    assert places(editor) == [(1, 16, 20), (5, 4, 11), (5, 12, 17)], "text put inside makes it longer"
    editor.text.delete("5.0", "5.12")
    assert places(editor) == [(1, 16, 20), (5, 0, 5)], "a marker goes with its text"
    editor.text.insert("5.5", "z")
    assert places(editor)[1] == (5, 0, 5), "text behind it does not belong to it"
    editor.text.insert("5.2", "\n")
    assert places(editor)[1] == (5, 0, 2), "cut in two it keeps its first line"
    editor.value = "other"
    assert editor.markers == []


def test_undo_and_moved_lines_take_the_markers_along(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.set_markers([Marker(1, 8, 12), Marker(4, 0, 3)])
    editor.text.insert("2.0", "one\ntwo\n")
    editor.text.edit_undo()
    assert places(editor) == [(1, 8, 12), (4, 0, 3)]
    editor.move_lines(1, 1, 1)
    assert places(editor) == [(2, 8, 12), (4, 0, 3)]
    editor.duplicate_lines(3, 3)
    assert places(editor) == [(2, 8, 12), (5, 0, 3)]
    editor.toggle_comment(2, 2)
    assert places(editor)[0] == (2, 10, 14)
    editor.text.edit_undo()
    assert places(editor)[0] == (2, 8, 12)


def test_places_outside_the_text_and_missing_ends_are_settled(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "ab cd\n")
    editor.set_markers([Marker(1, 3), Marker(1, 99, 120), Marker(9, 2, None, "info")])
    assert places(editor) == [(1, 3, 5), (1, 5, 5), (2, 0, 0)]
    assert all(width >= 8 for _x, _y, width, _height in waves(editor)[1:]), "a marker without text can still be seen"
    editor.set_markers(marker for marker in ())
    assert editor.markers == []


@pytest.mark.parametrize("options", [{"line": 0}, {"line": 1, "column": -1}, {"line": 1, "column": 5, "end_column": 4}, {"line": 1, "kind": "bad"}, {"line": 1.5}])
def test_bad_markers_are_refused(options: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        Marker(**options)


def test_anything_but_a_marker_is_refused(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="Marker"):
        CodeEditor(tk_root).set_markers([(1, 2)])  # type: ignore[list-item]


def test_without_numbers_the_marks_come_with_the_markers(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, line_numbers=False)
    assert not editor.marks.winfo_ismapped() and not editor.gutter.winfo_ismapped()
    editor.set_markers([Marker(1, 0)])
    editor.update()
    assert editor.marks.winfo_ismapped() and editor.marks.rows
    editor.clear_markers()
    editor.update()
    assert not editor.marks.winfo_ismapped()


def test_the_waves_take_the_colours_of_the_theme_and_of_the_line(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    editor = shown(tk_root)
    editor.set_markers([Marker(1, 0, 5), Marker(3, 4, 9)])
    editor.update()
    current, other = (label.cget("background") for label in editor._overlays._labels)
    assert current == editor.text.tag_cget("currentline", "background") != other == editor.text.cget("background")
    attached.set_mode("dark")
    assert wait(editor, lambda: editor._overlays._labels[1].cget("background") == editor.text.cget("background") != other)
    tk_root.destroy()


def test_a_key_does_not_draw_again_what_stayed_the_same(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    editor = shown(tk_root, SOURCE * 50)
    editor.set_markers([Marker(3, 4, 9)])
    editor.goto_line(5)
    assert wait(editor, lambda: editor.arrows.rows)
    drawn: list[str] = []
    monkeypatch.setattr(code_margin.Strip, "delete", lambda self, *a: drawn.append("strip"))
    monkeypatch.setattr(tk.Label, "place", lambda self, **k: drawn.append("wave"))
    editor.text.event_generate("<x>")
    editor.update()
    assert editor.text.get("5.0", "5.2") == "xa" and drawn == []
