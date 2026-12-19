"""FindReplace: patterns, searching in a Text and a CodeEditor, replace all as one undo step, the window."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import pytest

from tkraft import find as f
from tkraft.codeview import CodeEditor
from tkraft.undo import UndoManager

TEXT = "Color colour COLOR\nthe colorful colors\nno match here\ncolor"


def make(root: tk.Tk, content: str = TEXT, **options) -> tuple[tk.Text, f.FindReplace]:
    root.deiconify()
    text = tk.Text(root, undo=True)
    text.pack()
    text.insert("1.0", content)
    text.edit_reset()
    finder = f.FindReplace(root, attach_to=text, **options)
    return text, finder


def selected(text: tk.Text) -> str:
    return text.get("sel.first", "sel.last") if text.tag_ranges("sel") else ""


# -- patterns -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("options", "subject", "found"),
    [
        ({}, "Color", True),
        ({"match_case": True}, "Color", False),
        ({}, "a.c", True),
        ({"whole_word": True}, "colorful", False),
        ({"whole_word": True}, "a color.", True),
        ({"regex": True}, "colour", True),
    ],
)
def test_patterns(options: dict, subject: str, found: bool) -> None:
    query = "colou?r" if options.get("regex") else ("a.c" if subject == "a.c" else "color")
    pattern = f.build_pattern(query, **options)
    assert bool(pattern.search(subject)) is found


def test_a_plain_query_is_literal_and_a_bad_expression_is_an_error_not_a_crash() -> None:
    assert f.build_pattern("a.c").search("abc") is None
    for bad in ("(", "[a-", "*x", "(?P<n"):
        with pytest.raises(f.FindError, match="valid regular expression"):
            f.build_pattern(bad, regex=True)
    with pytest.raises(f.FindError, match="Type something"):
        f.build_pattern("")


# -- finding ------------------------------------------------------------------------------------------


def test_find_next_walks_the_matches_wraps_and_find_previous_goes_back(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root)
    finder.query = "color"
    seen = []
    for _ in range(6):
        assert finder.find_next()
        seen.append((selected(text), text.index("sel.first")))
    assert [s[1] for s in seen] == ["1.0", "1.13", "2.4", "2.13", "4.0", "1.0"]  # the sixth wrapped round
    assert finder.find_previous() and text.index("sel.first") == "4.0"
    finder.wrap = False
    text.mark_set("insert", "1.0")
    text.tag_remove("sel", "1.0", "end")
    assert not finder.find_previous() and finder.status == "Not found."


def test_a_missing_word_and_a_bad_expression_set_the_status(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root)
    finder.query = "zebra"
    assert not finder.find_next() and finder.status == "Not found."
    finder.query, finder.regex = "(", True
    assert not finder.find_next() and "valid regular expression" in finder.status
    finder.query = ""
    assert not finder.find_next() and "Type something" in finder.status


def test_positions_are_right_after_characters_beyond_the_basic_plane(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root, "\U0001F600 tail\n\U0001F600\U0001F600 tail again tail")
    finder.query = "tail"
    for _ in range(3):
        assert finder.find_next()
        assert selected(text) == "tail"
    finder.query, finder.match_case = "again", True
    assert finder.find_next() and selected(text) == "again"


def test_a_code_editor_can_be_searched_and_changed(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    editor = CodeEditor(tk_root)
    editor.pack()
    editor.value = "def a():\n    return a\n"
    finder = f.FindReplace(tk_root, attach_to=editor)
    finder.query, finder.replacement, finder.whole_word = "a", "alpha", True
    assert finder.replace_all() == 2
    assert editor.value == "def alpha():\n    return alpha\n"


def test_anything_that_is_not_a_text_is_refused(tk_root: tk.Tk) -> None:
    with pytest.raises(TypeError, match="Text or a CodeEditor"):
        f.FindReplace(tk_root, attach_to=tk.Entry(tk_root))


def test_find_without_a_text_says_so(tk_root: tk.Tk) -> None:
    finder = f.FindReplace(tk_root)
    finder.query = "x"
    assert not finder.find_next() and "attach_to" in finder.status


# -- replacing --------------------------------------------------------------------------------------


def test_replace_all_is_one_undo_step_in_a_text_with_native_undo(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root)
    finder.query, finder.replacement = "color", "hue"
    assert finder.replace_all() == 5 and finder.status == "5 replaced."
    assert text.get("1.0", "end-1c") == "hue colour hue\nthe hueful hues\nno match here\nhue"
    text.edit_undo()
    assert text.get("1.0", "end-1c") == TEXT, "one undo must bring everything back"
    text.edit_redo()
    assert text.get("1.0", "end-1c").startswith("hue colour hue")
    assert text.cget("autoseparators") in (1, True, "1")  # restored


def test_replace_all_is_one_step_for_an_undo_manager(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root)
    manager = UndoManager(tk_root)
    manager.attach(text)
    finder.undo = manager
    finder.query, finder.replacement = "color", "hue"
    finder.replace_all()
    tk_root.update()
    assert len(manager) == 1 and manager.undo_name == "Replace all"
    manager.undo()
    assert text.get("1.0", "end-1c") == TEXT
    manager.redo()
    assert "hue" in text.get("1.0", "end-1c")


def test_replace_changes_the_selected_match_then_selects_the_next(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root)
    finder.query, finder.replacement = "color", "hue"
    assert finder.replace()  # nothing selected: it only finds
    assert selected(text) == "Color" and text.index("sel.first") == "1.0"
    assert finder.replace()  # replaces "Color"; "colour" is not a match, so "COLOR" is next
    assert text.get("1.0", "1.3") == "hue"
    assert selected(text) == "COLOR" and text.index("sel.first") == "1.11"
    assert text.get("1.0", "end-1c").count("hue") == 1


def test_regex_replacement_uses_groups_and_a_bad_one_changes_nothing(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root, "2024-01-05 and 2025-12-31")
    finder.regex, finder.query, finder.replacement = True, r"(\d+)-(\d+)-(\d+)", r"\3/\2/\1"
    assert finder.replace_all() == 2 and text.get("1.0", "end-1c") == "05/01/2024 and 31/12/2025"
    text.delete("1.0", "end")
    text.insert("1.0", "2024-01-05")
    finder.replacement = r"\9"
    assert finder.replace_all() == 0 and "valid replacement" in finder.status
    assert text.get("1.0", "end-1c") == "2024-01-05"


def test_a_plain_replacement_is_literal(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root, "a-b")
    finder.query, finder.replacement = "-", r"\1\g<0>"
    finder.replace_all()
    assert text.get("1.0", "end-1c") == r"a\1\g<0>b"


def test_zero_length_matches_are_skipped_and_never_loop(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root, "abc\ndef")
    finder.regex, finder.query, finder.replacement = True, "^", ">"
    assert finder.replace_all() == 0 and text.get("1.0", "end-1c") == "abc\ndef"
    finder.query = "x*"
    assert finder.replace_all() == 0 and not finder.find_next()


def test_tags_and_marks_before_a_match_stay_put(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root, "keep this and replace this")
    text.tag_add("bold", "1.0", "1.4")
    text.mark_set("here", "1.4")
    finder.query, finder.replacement = "this", "that!!"
    finder.replace_all()
    assert text.tag_ranges("bold") and str(text.tag_ranges("bold")[0]) == "1.0" and text.index("here") == "1.4"


def test_a_read_only_text_is_searched_but_not_changed(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root)
    text.configure(state="disabled")
    finder.query, finder.replacement = "color", "hue"
    assert finder.find_next()
    assert finder.replace_all() == 0 and finder.status == "The text is read only."
    assert not finder.replace() and text.get("1.0", "end-1c") == TEXT


def test_a_large_text_replaces_everything_correctly(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root, ("line one with word\n" * 3000))
    finder.query, finder.replacement = "word", "term"
    assert finder.replace_all() == 3000
    assert text.get("1.0", "end-1c").count("term") == 3000 and "word" not in text.get("1.0", "end-1c")


# -- the window --------------------------------------------------------------------------------------


def window_of(root: tk.Tk) -> tk.Toplevel:
    return next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))


def labelled(window: tk.Misc, kind: type) -> list:
    found = [window] if isinstance(window, kind) else []
    for child in window.winfo_children():
        found += labelled(child, kind)
    return found


def test_the_window_finds_and_replaces_through_its_buttons_and_keys(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root)
    finder.show(replace=True)
    window = window_of(tk_root)
    entries = labelled(window, ttk.Entry)
    entries[0].insert(0, "colour")
    entries[1].insert(0, "shade")
    buttons = {b.cget("text"): b for b in labelled(window, ttk.Button)}
    assert set(buttons) == {"Previous", "Find next", "Replace", "Replace all", "Close"}
    buttons["Find next"].invoke()
    assert selected(text) == "colour"
    buttons["Replace"].invoke()
    assert "shade" in text.get("1.0", "end-1c")
    buttons["Replace all"].invoke()
    window.update()
    assert finder.status == "Not found."
    window.event_generate("<Escape>")
    window.focus_force()
    window.update()
    finder.close()
    assert not [w for w in tk_root.winfo_children() if isinstance(w, tk.Toplevel)]


def test_the_find_window_hides_the_replace_row_until_asked(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root)
    finder.show()
    window = window_of(tk_root)
    window.update()
    buttons = {b.cget("text"): b for b in labelled(window, ttk.Button)}
    assert not buttons["Replace all"].winfo_ismapped() and buttons["Find next"].winfo_ismapped()
    finder.show(replace=True)
    window.update()
    assert buttons["Replace all"].winfo_ismapped()
    finder.close()


def test_the_options_in_the_window_change_the_search(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root)
    finder.show()
    window = window_of(tk_root)
    checks = {c.cget("text"): c for c in labelled(window, ttk.Checkbutton)}
    labelled(window, ttk.Entry)[0].insert(0, "COLOR")
    checks["Match case"].invoke()
    assert finder.match_case
    finder.find_next()
    assert selected(text) == "COLOR"
    checks["Regular expression"].invoke()
    assert finder.regex
    finder.close()
    assert finder.query == "COLOR"


def test_the_selection_fills_the_find_box(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root)
    text.tag_add("sel", "2.4", "2.9")
    finder.show()
    assert labelled(window_of(tk_root), ttk.Entry)[0].get() == "color"
    finder.close()


def test_ctrl_f_ctrl_h_and_f3_work_in_the_form(tk_root: tk.Tk) -> None:
    text, finder = make(tk_root)
    finder.query = "color"
    text.focus_force()
    tk_root.update()
    text.event_generate("<F3>")
    tk_root.update()
    assert selected(text) == "Color"
    text.event_generate("<Control-f>")
    tk_root.update()
    assert finder._window is not None
    finder.close()
    text.focus_force()
    tk_root.update()
    text.event_generate("<Control-h>")
    tk_root.update()
    assert finder._window is not None and finder._replace_visible
    finder.close()
