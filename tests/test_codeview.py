"""CodeEditor: highlighting, line numbers, current line, indent and dedent, auto indent, bracket matching."""

from __future__ import annotations

import tkinter as tk

import pytest

from tkraft import look
from tkraft.codeview import (
    SYNTAX_DARK,
    SYNTAX_LIGHT,
    CodeEditor,
    bracket_partner,
    highlight_spans,
    indent_after,
    offsets_of,
)

SOURCE = '@decorator\ndef greet(name):\n    """Say hi."""\n    return (name + [1, 2.5])  # note (\n\nclass A: pass\n'


def _ready(root: tk.Tk, editor: CodeEditor) -> CodeEditor:
    """Show the editor with the keyboard focus, so generated key presses reach it."""
    root.deiconify()
    editor.pack(fill="both", expand=True)
    root.update()
    editor.text.focus_force()
    root.update()
    return editor


def _words(editor: CodeEditor, tag: str) -> list[str]:
    ranges = editor.text.tag_ranges(tag)
    return [editor.text.get(str(ranges[i]), str(ranges[i + 1])) for i in range(0, len(ranges), 2)]


def test_spans_cover_keywords_names_strings_numbers_comments_and_decorators() -> None:
    spans, complete = highlight_spans(SOURCE)
    assert complete
    by_tag: dict[str, list[str]] = {}
    lines = SOURCE.split("\n")
    for tag, line1, col1, line2, col2 in spans:
        if line1 == line2:
            by_tag.setdefault(tag, []).append(lines[line1 - 1][col1:col2])
    assert by_tag["keyword"] == ["def", "return", "class", "pass"]
    assert by_tag["definition"] == ["greet", "A"] and by_tag["decorator"] == ["@", "decorator"]
    assert by_tag["number"] == ["1", "2.5"] and by_tag["comment"] == ["# note ("]
    assert any(text.startswith('"""') for text in by_tag["string"])


def test_a_source_that_cannot_be_read_to_the_end_keeps_what_was_coloured_and_says_so() -> None:
    spans, complete = highlight_spans("x = 1\ny = (\n")
    assert not complete and ("number", 1, 4, 1, 5) in spans
    assert highlight_spans("") == ([], True)


def test_a_bracket_finds_its_partner_both_ways_and_skips_strings_and_comments() -> None:
    source = "f(a, [b, (c)], '(')  # )\n"
    skip = offsets_of(source, highlight_spans(source)[0])
    assert bracket_partner(source, 1, skip) == source.index(")", 14)
    assert bracket_partner(source, source.index(")", 14), skip) == 1
    assert bracket_partner(source, source.index("["), skip) == source.index("]")
    assert bracket_partner(source, source.index("'(") + 1, skip) is None, "a bracket in a string has no partner"


def test_a_lone_or_crossed_bracket_has_no_partner() -> None:
    assert bracket_partner("(a", 0, []) is None and bracket_partner("a)", 1, []) is None
    assert bracket_partner("(]", 0, []) is None and bracket_partner("([)]", 0, []) is None


def test_the_next_line_keeps_the_indent_and_adds_a_level_after_a_colon() -> None:
    assert indent_after("    x = 1", "    ") == "    "
    assert indent_after("    if x:", "    ") == "        "
    assert indent_after("    if x:  # why:", "    ") == "        "
    assert indent_after("", "    ") == ""


def test_the_editor_shows_the_source_with_line_numbers_that_follow_edits(tk_root: tk.Tk) -> None:
    editor = CodeEditor(tk_root, value="a\nb\nc")
    assert editor.value == "a\nb\nc" and editor.line_count() == 3
    assert editor.gutter.get("1.0", "end").split() == ["1", "2", "3"]
    editor.text.insert("end", "\nd\ne")
    tk_root.update()
    assert editor.gutter.get("1.0", "end").split() == ["1", "2", "3", "4", "5"]
    editor.value = "only"
    assert editor.gutter.get("1.0", "end").split() == ["1"]


def test_highlighting_reaches_the_text_and_follows_edits(tk_root: tk.Tk) -> None:
    editor = CodeEditor(tk_root, value="def f(): return 1\n")
    assert _words(editor, "keyword") == ["def", "return"] and _words(editor, "definition") == ["f"]
    editor.text.insert("end", "# hi\n")
    tk_root.update()
    for _ in range(40):
        tk_root.update()
        tk_root.after(10)
        if _words(editor, "comment"):
            break
    assert _words(editor, "comment") == ["# hi"]


def test_the_current_line_is_shaded_and_moves_with_the_cursor(tk_root: tk.Tk) -> None:
    editor = CodeEditor(tk_root, value="one\ntwo\nthree")
    editor.goto_line(2)
    assert editor.text.tag_ranges("currentline") and str(editor.text.tag_ranges("currentline")[0]) == "2.0"
    editor.goto_line(3)
    assert str(editor.text.tag_ranges("currentline")[0]) == "3.0"
    assert editor.gutter.tag_ranges("current") and str(editor.gutter.tag_ranges("current")[0]) == "3.0"
    editor.goto_line(99)
    assert editor.text.index("insert").startswith("3.")


def test_tab_inserts_spaces_to_the_next_stop_and_shift_tab_takes_a_level_off(tk_root: tk.Tk) -> None:
    editor = _ready(tk_root, CodeEditor(tk_root, value="ab"))
    editor.text.mark_set("insert", "1.2")
    editor.text.event_generate("<Tab>")
    assert editor.value == "ab  ", "from column 2 the next stop of 4 is two spaces away"
    editor.value = "        x"
    editor.text.mark_set("insert", "1.8")
    editor.text.event_generate("<Shift-Tab>")
    assert editor.value == "    x"


def test_tab_over_several_lines_indents_each_and_leaves_empty_lines_alone(tk_root: tk.Tk) -> None:
    editor = _ready(tk_root, CodeEditor(tk_root, value="a\n\nb\nc"))
    editor.text.tag_add("sel", "1.0", "3.1")
    editor.text.event_generate("<Tab>")
    assert editor.value == "    a\n\n    b\nc"
    editor.text.tag_add("sel", "1.0", "3.1")
    editor.dedent(1, 3)
    assert editor.value == "a\n\nb\nc"


def test_enter_keeps_the_indent_and_adds_a_level_after_a_colon(tk_root: tk.Tk) -> None:
    editor = _ready(tk_root, CodeEditor(tk_root, value="    if x:"))
    editor.text.mark_set("insert", "1.end")
    editor.text.event_generate("<Return>")
    assert editor.value == "    if x:\n        "
    editor.text.insert("end", "y = 1")
    editor.text.event_generate("<Return>")
    assert editor.value.endswith("y = 1\n        ")


def test_the_bracket_beside_the_cursor_is_joined_to_its_partner_or_marked_wrong(tk_root: tk.Tk) -> None:
    editor = CodeEditor(tk_root, value="f(a[0])\n(")
    editor.text.mark_set("insert", "1.2")
    editor._cursor_moved()
    assert [str(i) for i in editor.text.tag_ranges("bracket")][::2] == ["1.1", "1.6"]
    editor.text.mark_set("insert", "2.1")
    editor._cursor_moved()
    assert editor.text.tag_ranges("badbracket") and not editor.text.tag_ranges("bracket")
    editor.text.mark_set("insert", "1.0")
    editor._cursor_moved()
    assert not editor.text.tag_ranges("bracket") and not editor.text.tag_ranges("badbracket")


def test_a_read_only_editor_refuses_every_edit(tk_root: tk.Tk) -> None:
    editor = _ready(tk_root, CodeEditor(tk_root, value="a", read_only=True))
    editor.text.event_generate("<Tab>")
    editor.text.event_generate("<Return>")
    editor.text.insert("end", "x")
    assert editor.value == "a" and str(editor.text.cget("state")) == "disabled"
    editor.indent(1, 1)
    assert editor.value == "a"


def test_changes_are_reported_and_a_bad_tab_width_is_refused(tk_root: tk.Tk) -> None:
    seen: list[str] = []
    editor = CodeEditor(tk_root, value="")
    editor.on_change = seen.append
    editor.text.insert("end", "x = 1")
    tk_root.update()
    assert seen and seen[-1] == "x = 1"
    with pytest.raises(ValueError, match="tab_width"):
        CodeEditor(tk_root, tab_width=0)


def test_the_colours_come_from_the_theme_and_a_dark_surface_picks_the_dark_syntax_colours(tk_root: tk.Tk) -> None:
    editor = CodeEditor(tk_root, value="def f(): pass")
    palette = look.colours(editor)
    assert editor.text.cget("background") == palette["surface"]
    assert editor.text.tag_cget("keyword", "foreground") in {SYNTAX_LIGHT["keyword"], SYNTAX_DARK["keyword"]}
    original = look.colours
    look.colours = lambda widget, override=None: {**original(widget, override), "surface": "#1e1f22", "window": "#1e1f22", "text": "#dddddd"}  # type: ignore[assignment]
    try:
        editor._restyle()
    finally:
        look.colours = original
    assert editor.text.tag_cget("keyword", "foreground") == SYNTAX_DARK["keyword"]


def test_a_very_long_file_is_still_edited_without_highlighting(tk_root: tk.Tk) -> None:
    editor = CodeEditor(tk_root, value="x = 1\n" * 7000)
    assert editor.line_count() == 7001 and not _words(editor, "number")
