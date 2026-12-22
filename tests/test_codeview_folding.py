"""CodeEditor: folding lines, by the keyboard, the mouse and the program, and while the text is edited."""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable
from typing import Any

import pytest

from tkraft import code_fold
from tkraft.codeview import CodeEditor, python_folds
from tkraft.find import FindReplace

SOURCE = """import os

def first(a):
    if a:
        return 1
    # why not

    return 2

class Second:
    def inside(self):
        pass
end = 1
"""


def shown(root: tk.Tk, value: str = SOURCE, **options: Any) -> CodeEditor:
    root.deiconify()
    root.geometry("500x400+20+20")
    editor = CodeEditor(root, value=value, width=10, height=5, **options)
    editor.pack(fill="both", expand=True)
    root.update()
    editor.text.focus_force()
    root.update()
    return editor


def press(editor: CodeEditor, *keys: str) -> None:
    for key in keys:
        editor.text.event_generate(f"<{key}>")
        editor.update()


def wait(editor: CodeEditor, until: Callable[[], Any]) -> bool:
    for _ in range(200):
        editor.update()
        if until():
            return True
        time.sleep(0.01)
    return False


def seen(editor: CodeEditor) -> list[int]:
    """The numbers of the lines that have a height, checked against the numbers in the gutter."""
    editor.update()
    found = [line for line in range(1, editor.line_count() + 1) if (editor.text.dlineinfo(f"{line}.0") or (0, 0, 0, 0))[3] > 0]
    beside = [line for line in range(1, editor.line_count() + 1) if (editor.gutter.dlineinfo(f"{line}.0") or (0, 0, 0, 0))[3] > 0]
    assert beside == found
    for line in found:
        assert editor.text.dlineinfo(f"{line}.0")[1] == editor.gutter.dlineinfo(f"{line}.0")[1], "each number stands beside its line"
    return found


def folds(source: str) -> list[tuple[int, int]]:
    best: dict[int, int] = {}
    for pair in python_folds(source.split("\n")):
        if pair:
            best[pair[0]] = max(pair[1], best.get(pair[0], 0))
    return sorted(best.items())


# -- what can be folded --------------------------------------------------------------------------------------


def test_blocks_brackets_and_strings_can_be_folded() -> None:
    assert folds(SOURCE) == [(3, 8), (4, 5), (10, 12), (11, 12)]
    assert folds("x = {\n'a': [\n1,\n2],\n}\ny") == [(1, 4), (2, 4)], "the closing line stays in view unless it holds more"
    assert folds('def f():\n    """One\ntwo\n    """\n    return 1\nz') == [(1, 5), (2, 4)], "text in a string is no code"
    assert folds("") == folds("a\nb") == folds("\n\n") == []


def test_code_that_does_not_parse_is_folded_as_far_as_it_makes_sense() -> None:
    assert folds("def a(\n    return 1\ndef b(:\n    return ]\n    y\nz") == [(1, 2), (3, 5)]
    assert folds("def a():\n    x = 'open\n    y\n  odd\nz") == [(1, 4)]


def test_a_comment_belongs_to_the_block_it_is_indented_for() -> None:
    assert folds("if a:\n    b\n# low\n    c\n    # high\n# next\nd") == [(1, 5)]


# -- folding ---------------------------------------------------------------------------------------------------


def test_folding_hides_the_lines_and_keeps_their_numbers(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    assert editor.fold(3) and editor.folded_lines == [3]
    assert seen(editor) == [1, 2, 3, 9, 10, 11, 12, 13, 14]
    assert editor.value == SOURCE and editor.line_count() == 14
    assert editor.unfold(3) and editor.folded_lines == [] and seen(editor) == list(range(1, 15))
    assert not editor.unfold(3) and not editor.fold(1)
    with pytest.raises(ValueError, match="line"):
        editor.fold(99)


def test_fold_takes_the_smallest_part_around_a_line_and_all_goes_both_ways(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.fold(5)
    assert editor.folded_lines == [4]
    editor.fold(4)
    assert editor.folded_lines == [3, 4], "folding again takes the part around it"
    editor.fold_all()
    assert editor.folded_lines == [3, 4, 10, 11] and seen(editor) == [1, 2, 3, 9, 10, 13, 14]
    editor.unfold(3)
    assert seen(editor)[:5] == [1, 2, 3, 4, 6], "what was folded inside stays so"
    editor.unfold_all()
    assert editor.folded_lines == [] and len(seen(editor)) == 14


def test_the_keys_fold_at_the_cursor_and_take_it_out_of_the_hidden_lines(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.goto_line(5)
    press(editor, "Control-braceleft")
    assert editor.folded_lines == [4] and editor.text.index("insert") == "4.9"
    press(editor, "Control-Shift-bracketleft")
    assert editor.folded_lines == [3, 4] and editor.text.index("insert") == "3.13"
    press(editor, "Control-braceright")
    assert editor.folded_lines == [4]


def test_the_arrows_in_the_gutter_fold_and_show_the_state_and_the_pointer(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    assert wait(editor, lambda: editor.arrows.rows)
    assert [row[0] for row in editor.arrows.rows] == [3, 4, 10, 11]
    before = editor.arrows.rows[0]
    middle = before[1] + before[2] // 2
    editor.arrows.event_generate("<Motion>", x=5, y=middle)
    editor.update()
    assert editor.arrows.rows[0][3:] != before[3:] and editor.arrows.cget("cursor") == "hand2"
    editor.arrows.event_generate("<Button-1>", x=5, y=middle)
    editor.arrows.event_generate("<Leave>")
    editor.update()
    assert editor.folded_lines == [3] and [row[0] for row in editor.arrows.rows] == [3, 10, 11]
    assert editor.arrows.rows[0][3] is not before[3]
    dots = editor._overlays.pieces
    assert len(dots) == 1 and dots[0][-1] == 3
    editor._overlays._labels[0].event_generate("<Button-1>", x=3, y=3)
    editor.update()
    assert editor.folded_lines == [] and editor._overlays.pieces == []


def test_the_cursor_steps_over_a_fold_and_going_into_it_opens_it(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.fold(3)
    editor.goto_line(3)
    press(editor, "Down")
    assert editor.text.index("insert") == "9.0" and editor.folded_lines == [3]
    press(editor, "Left")
    assert editor.text.index("insert") == "3.13" and editor.folded_lines == [3]
    press(editor, "Right")
    assert editor.text.index("insert") == "9.0"
    editor.goto_line(6)
    assert editor.folded_lines == [] and editor.text.bbox("6.0")
    editor.fold(3)
    editor.text.mark_set("insert", "7.0")
    assert editor.folded_lines == [], "also when the program only puts the cursor there"


def test_a_fold_at_the_end_of_the_text_keeps_the_cursor_out(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "a\ndef f():\n    x\n    y")
    editor.fold(2)
    editor.text.mark_set("insert", "2.end")
    press(editor, "Down", "Right")
    assert editor.text.index("insert") == "2.8" and editor.folded_lines == [2]
    assert seen(editor) == [1, 2]


def test_finding_text_in_a_fold_opens_it(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.fold_all()
    find = FindReplace(tk_root, attach_to=editor)
    find.query = "return 1"
    assert find.find_next()
    assert editor.text.get("sel.first", "sel.last") == "return 1" and editor.text.bbox("sel.first")
    assert editor.folded_lines == [10, 11], "only what hides it is opened"
    editor.fold_all()
    find.query, find.replacement = "pass", "return 3"
    assert find.replace_all() == 1
    assert "        return 3\n" in editor.value and seen(editor) == [1, 2, 3, 9, 10, 13, 14], "a change of hidden text stays hidden"


def test_copying_over_a_fold_takes_the_hidden_lines_too(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.fold(3)
    editor.text.mark_set("insert", "3.0")
    press(editor, "Shift-Down")
    assert editor.folded_lines == [3]
    editor.text.event_generate("<<Copy>>")
    assert editor.clipboard_get() == "\n".join(SOURCE.split("\n")[2:8]) + "\n"
    press(editor, "Delete")
    assert editor.value == SOURCE.replace("\n".join(SOURCE.split("\n")[2:8]) + "\n", "") and editor.folded_lines == []
    editor.text.edit_undo()
    assert editor.value == SOURCE and len(seen(editor)) == 14, "what comes back is in view"


# -- editing -----------------------------------------------------------------------------------------------------


def test_folds_stay_with_their_lines_while_other_lines_are_edited(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.fold(3)
    editor.fold(11)
    editor.text.insert("1.0", "# one\n# two\n")
    assert editor.folded_lines == [5, 13] and seen(editor) == [1, 2, 3, 4, 5, 11, 12, 13, 15, 16]
    editor.text.delete("1.0", "2.0")
    assert editor.folded_lines == [4, 12]
    editor.text.edit_undo()
    editor.text.edit_undo()
    assert editor.value == SOURCE and editor.folded_lines == [3, 11] and seen(editor) == [1, 2, 3, 9, 10, 11, 13, 14]
    editor.text.insert("3.0", "\n")
    assert editor.folded_lines == [4, 12], "a new line in front of the first one moves it down"
    editor.text.insert("4.7", "_")
    assert editor.folded_lines == [4, 12] and seen(editor)[3:5] == [4, 10], "editing the first line leaves it folded"


def test_a_folded_line_that_joins_the_one_above_stays_folded(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.fold(3)
    editor.text.mark_set("insert", "3.0")
    press(editor, "BackSpace")
    assert editor.folded_lines == [2] and seen(editor)[:3] == [1, 2, 8]
    editor.text.delete("1.end", "2.0")
    assert editor.folded_lines == [1] and seen(editor)[:2] == [1, 7], "also behind other text"


@pytest.mark.parametrize("place, key", [("3.end", "Return"), ("3.end", "Delete"), ("9.0", "BackSpace")])
def test_editing_across_the_edge_of_a_fold_opens_it(tk_root: tk.Tk, place: str, key: str) -> None:
    editor = shown(tk_root)
    editor.fold(3)
    editor.text.mark_set("insert", place)
    press(editor, key)
    assert editor.folded_lines == []
    assert len(seen(editor)) == editor.line_count() == (15 if key == "Return" else 13)
    editor.text.edit_undo()
    assert editor.value == SOURCE and len(seen(editor)) == 14


def test_an_undo_inside_a_fold_opens_it(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.text.mark_set("insert", "5.end")
    press(editor, "x")
    editor.fold(3)
    assert editor.folded_lines == [3]
    editor.text.edit_undo()
    editor.update()
    assert editor.value == SOURCE and editor.folded_lines == [] and editor.text.bbox("insert")


def test_a_fold_whose_block_is_gone_opens_and_a_longer_block_hides_more(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.fold(11)
    editor.text.insert("12.end", "\n        more")
    assert editor.folded_lines == [11] and 13 not in seen(editor)
    editor.goto_line(1)
    editor.text.replace("11.0", "11.end", "        deep")
    assert wait(editor, lambda: editor.folded_lines == [])
    assert len(seen(editor)) == editor.line_count()


def test_moving_and_doubling_lines_takes_folds_as_a_whole(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "a\ndef f():\n    x\n    y\nb\nc")
    editor.fold(2)
    editor.goto_line(5)
    press(editor, "Alt-Up")
    assert editor.value == "a\nb\ndef f():\n    x\n    y\nc" and editor.folded_lines == [3] and editor.text.index("insert") == "2.0"
    editor.goto_line(3)
    press(editor, "Alt-Down")
    assert editor.value == "a\nb\nc\ndef f():\n    x\n    y" and editor.folded_lines == [4] and seen(editor) == [1, 2, 3, 4]
    press(editor, "Control-d")
    assert editor.value == "a\nb\nc" + "\ndef f():\n    x\n    y" * 2 and editor.folded_lines == [4]
    assert seen(editor) == [1, 2, 3, 4, 7, 8, 9]


def test_comments_go_to_the_hidden_lines_too(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "def f():\n    x\n\nb")
    editor.fold(1)
    press(editor, "Control-slash")
    assert editor.value == "# def f():\n#     x\n\nb"


# -- the hook and the cost ------------------------------------------------------------------------------------------


def test_a_folder_of_the_program(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "a\nb\nc\nd", folder=lambda lines: [(1, len(lines) - 1)])
    assert editor.fold_regions == [(1, 3)]
    editor.fold(2)
    assert seen(editor) == [1, 4]
    editor.folder = None
    assert editor.folded_lines == [] and not editor.fold(1) and not editor.arrows.winfo_manager()
    with pytest.raises(ValueError, match="folder"):
        editor.folder = 3  # type: ignore[assignment]


@pytest.mark.parametrize("folder", [lambda lines: [(2, 1)], lambda lines: [(1, 99)], lambda lines: [7], lambda lines: 1 / 0])
def test_a_folder_that_fails_is_reported_once(tk_root: tk.Tk, folder: Any) -> None:
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda kind, error, trace: errors.append(error)  # type: ignore[method-assign]
    editor = shown(tk_root, "a\nb", folder=folder)
    assert wait(editor, lambda: errors)
    press(editor, "x")
    editor.fold(1)
    assert editor.value == "xa\nb" and len(errors) == 1 and editor.folded_lines == []


def test_new_text_starts_unfolded(tk_root: tk.Tk) -> None:
    editor = shown(tk_root)
    editor.fold_all()
    editor.value = SOURCE
    assert editor.folded_lines == [] and len(seen(editor)) == 14


def test_a_long_document_is_searched_for_folds_only_after_a_pause(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    runs: list[int] = []

    def counting(lines: list[str]) -> Any:
        runs.append(len(lines))
        return python_folds(lines)

    editor = shown(tk_root, "def f():\n    x = (1)\n" * 10000, folder=counting, completer=None)
    assert wait(editor, lambda: len(editor._folds.regions) == 10000)
    runs.clear()
    press(editor, *"abcde")
    assert runs == [], "nothing at each key"
    assert wait(editor, lambda: runs) and len(runs) == 1
    editor.fold_all()
    applied: list[int] = []
    original = code_fold.Folds._apply
    monkeypatch.setattr(code_fold.Folds, "_apply", lambda self, *a: applied.append(1) or original(self, *a))
    editor.text.mark_set("insert", "1.0")
    press(editor, "y")
    assert applied == [], "a key in a line of its own does not touch the folds"
    assert len(editor._rows()) < 40
