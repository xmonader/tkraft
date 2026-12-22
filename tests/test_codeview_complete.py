"""CodeEditor: the list of suggestions, the highlighter hook, and how much work a key press makes."""

from __future__ import annotations

import random
import threading
import time
import tkinter as tk
from collections.abc import Callable
from typing import Any

import pytest

from tkraft import code_complete, code_paint, theme
from tkraft.codeview import JSON, PYTHON, SQL, CodeEditor, Completion, CompletionContext, RegexHighlighter


def shown(root: tk.Tk, value: str = "", place: str = "500x300+40+40", **options: Any) -> CodeEditor:
    """An editor on the screen with the keyboard focus."""
    root.deiconify()
    root.geometry(place)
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


def pause(editor: CodeEditor) -> None:
    """Longer than the list takes to open by itself."""
    end = time.monotonic() + 0.25
    while time.monotonic() < end:
        editor.update()
        time.sleep(0.01)


def texts(editor: CodeEditor) -> list[str]:
    return [item.text for item in editor.suggestions]


def errors_of(root: tk.Tk) -> list[BaseException]:
    seen: list[BaseException] = []
    root.report_callback_exception = lambda kind, error, trace: seen.append(error)  # type: ignore[method-assign]
    return seen


NAMES = ["apple", "apricot", "banana", "Apex", "grape"]


def test_ctrl_space_opens_the_list_and_enter_takes_the_chosen_one(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "x = ap", completer=lambda _context: NAMES)
    editor.text.mark_set("insert", "end-1c")
    press(editor, "Control-space")
    assert texts(editor) == ["apple", "apricot", "Apex", "grape"], "those that start with the word come first"
    assert str(editor.tk.call("focus")) == str(editor.text), "the text keeps the keyboard"
    press(editor, "Down", "Return")
    assert editor.value == "x = apricot" and editor.suggestions == []
    editor.text.edit_undo()
    assert editor.value == "x = ap", "one step to undo"


def test_typing_opens_the_list_after_enough_letters_and_filters_it(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, completer=lambda _context: NAMES)
    press(editor, "a")
    pause(editor)
    assert texts(editor) == []
    press(editor, "p")
    assert wait(editor, lambda: texts(editor))
    press(editor, "r")
    assert texts(editor) == ["apricot"]
    press(editor, "BackSpace")
    assert texts(editor) == ["apple", "apricot", "Apex", "grape"], "a shorter word brings the others back"
    press(editor, "x")
    assert texts(editor) == []


def test_opening_by_itself_can_be_changed_or_turned_off(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, completer=lambda _context: NAMES, complete_after=0)
    press(editor, "a", "p", "p")
    pause(editor)
    assert texts(editor) == []
    editor.complete_on = "."
    press(editor, "period")
    assert wait(editor, lambda: texts(editor)) and texts(editor) == NAMES
    editor.completer = None
    press(editor, "Control-space")
    assert texts(editor) == []
    with pytest.raises(ValueError, match="complete_after"):
        editor.complete_after = -1
    with pytest.raises(ValueError, match="completer"):
        editor.completer = 5  # type: ignore[assignment]


def test_the_keys_of_the_list_move_in_it_and_escape_closes_it(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, completer=lambda _context: [f"name{number:02}" for number in range(30)])
    press(editor, "Control-space")
    rows = editor._suggestions.window.list
    press(editor, "Up")
    assert rows.current == 29 and rows.row_box(29) is not None, "from the first to the last one, scrolled into view"
    press(editor, "Down", "Next")
    assert rows.current == code_complete.ROWS
    press(editor, "Prior")
    assert rows.current == 0 and editor.text.index("insert") == "1.0"
    press(editor, "Escape")
    assert texts(editor) == [] and editor.value == ""
    press(editor, "Control-space", "Down", "Tab")
    assert editor.value == "name01"


def test_a_click_takes_a_suggestion_and_leaves_the_focus_in_the_text(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, completer=lambda _context: NAMES)
    press(editor, "Control-space")
    rows = editor._suggestions.window.list
    left, top, _width, height = rows.row_box(2)
    rows.event_generate("<ButtonPress-1>", x=left + 40, y=top + height // 2)
    rows.event_generate("<ButtonRelease-1>", x=left + 40, y=top + height // 2)
    editor.update()
    assert editor.value == "banana" and texts(editor) == [] and str(editor.tk.call("focus")) == str(editor.text)


@pytest.mark.parametrize("leave", ["click", "scroll", "focus", "move", "cursor", "source", "outside"])
def test_the_list_closes_when_the_user_turns_to_something_else(tk_root: tk.Tk, leave: str) -> None:
    editor = shown(tk_root, "a\n" * 100, completer=lambda _context: NAMES)
    other = tk.Entry(tk_root)
    other.pack(before=editor, side="bottom")
    tk_root.update()
    press(editor, "Control-space")
    window = editor._suggestions.window
    assert texts(editor)
    if leave == "click":
        editor.text.event_generate("<Button-1>", x=5, y=5)
    elif leave == "scroll":
        editor.text.yview_scroll(5, "units")
    elif leave == "focus":
        other.focus_force()
    elif leave == "move":
        tk_root.geometry("+90+90")
    elif leave == "cursor":
        press(editor, "Right")
    elif leave == "source":
        editor.value = "new"
    else:
        other.event_generate("<ButtonPress-1>", x=3, y=3)
    assert wait(editor, lambda: not window.winfo_exists()) and texts(editor) == []


def test_the_list_stays_on_the_screen_and_goes_above_the_line_near_the_bottom(tk_root: tk.Tk) -> None:
    high, wide = tk_root.winfo_screenheight(), tk_root.winfo_screenwidth()
    editor = shown(tk_root, "\n" * 9 + " " * 20, f"300x260+{wide - 300}+{high - 260}", completer=lambda _context: [f"name{number}" for number in range(30)])
    editor.text.mark_set("insert", "end-1c")
    press(editor, "Control-space")
    window = editor._suggestions.window
    line = editor.text.winfo_rooty() + editor.text.dlineinfo("insert")[1]
    assert window.winfo_rooty() + window.winfo_height() <= line, "above the line"
    assert window.winfo_rootx() + window.winfo_width() <= wide and window.winfo_rooty() >= 0
    press(editor, "9")
    assert texts(editor)[0] == "name9" and window.winfo_rooty() + window.winfo_height() <= line, "a shorter list still ends at the line"
    assert window.winfo_rooty() + window.winfo_height() > line - 12


def test_enter_after_a_finished_word_is_a_new_line(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, completer=lambda _context: ["pass", "passage"])
    press(editor, *"pas")
    assert wait(editor, lambda: texts(editor))
    press(editor, "s", "Return")
    assert editor.value == "pass\n"


def test_the_default_offers_keywords_builtins_and_words_of_the_document(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "printer = 1\n")
    editor.text.mark_set("insert", "end-1c")
    press(editor, *"pri")
    assert wait(editor, lambda: texts(editor))
    assert texts(editor) == ["print", "printer"] and [item.kind for item in editor.suggestions] == ["builtin", "word"]
    editor.text.insert("1.0", "private = 2\n")
    press(editor, "Escape", "Control-space")
    assert "private" in texts(editor), "the words follow the text"
    editor.text.delete("1.0", "2.0")
    press(editor, "Escape", "Control-space")
    assert "private" not in texts(editor)
    editor.highlighter = SQL
    press(editor, "Escape", "Control-space")
    assert texts(editor) == ["printer"], "another language has no Python names"


def test_the_list_does_not_open_by_itself_in_a_comment(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "# ", completer=lambda _context: NAMES)
    editor.text.mark_set("insert", "end-1c")
    press(editor, "a", "p")
    pause(editor)
    assert texts(editor) == []
    press(editor, "Control-space")
    assert texts(editor)


def test_a_completer_that_fails_does_not_stop_the_typing_and_is_reported_once(tk_root: tk.Tk) -> None:
    seen = errors_of(tk_root)

    def broken(_context: CompletionContext) -> list[str]:
        raise RuntimeError("no server")

    editor = shown(tk_root, completer=broken)
    for key in "abcd":
        press(editor, key)
        pause(editor)
    assert editor.value == "abcd" and [str(error) for error in seen] == ["no server"]
    press(editor, "Control-space")
    assert len(seen) == 2, "asking for the list tells it again"
    editor.completer = lambda _context: [3]  # type: ignore[list-item,return-value]
    press(editor, "Control-space")
    assert isinstance(seen[-1], ValueError)


def test_suggestions_may_come_later_and_from_another_thread(tk_root: tk.Tk) -> None:
    asked: list[CompletionContext] = []
    editor = shown(tk_root, "ap", completer=lambda context: asked.append(context))
    editor.text.mark_set("insert", "end-1c")
    press(editor, "Control-space")
    context = asked[0]
    assert (context.line, context.column, context.prefix, context.source, context.explicit) == (1, 2, "ap", "ap", True)
    worker = threading.Thread(target=lambda: context.offer(NAMES))
    worker.start()
    worker.join()
    assert wait(editor, lambda: texts(editor)) and texts(editor)[0] == "apple"
    context.offer([Completion("apply", "function")])
    assert "apply" in texts(editor), "a second offer adds to the first"
    with pytest.raises(ValueError, match="items"):
        context.offer([None])  # type: ignore[list-item]


def test_a_late_offer_is_ignored_when_the_cursor_moved_on(tk_root: tk.Tk) -> None:
    asked: list[CompletionContext] = []
    editor = shown(tk_root, "ap ap", completer=lambda context: asked.append(context))
    editor.text.mark_set("insert", "1.2")
    press(editor, "Control-space", "End")
    asked[0].offer(NAMES)
    editor.update()
    assert texts(editor) == []
    editor.text.mark_set("insert", "1.2")
    press(editor, "Control-space")
    editor.text.mark_set("insert", "1.5")
    asked[-1].offer(NAMES)
    assert texts(editor) == [], "also right after the move"
    editor.text.mark_set("insert", "1.2")
    press(editor, "Control-space", "Escape")
    press(editor, "Control-space")
    editor.destroy()
    asked[-1].offer(NAMES)


def test_what_is_inserted_may_differ_and_bad_completions_are_refused(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, completer=lambda _context: [Completion("call", "function", "call(x)", "call()"), "x" * 3000])
    press(editor, "Control-space", "Return")
    assert editor.value == "call()"
    for options in ({"text": ""}, {"text": 3}, {"text": "a", "insert": 5}, {"text": "a", "detail": None}):
        with pytest.raises(ValueError):
            Completion(**options)  # type: ignore[arg-type]


def test_a_read_only_editor_has_no_suggestions_and_closing_the_application_with_them_open_is_quiet(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "a", read_only=True, completer=lambda _context: NAMES)
    press(editor, "Control-space")
    assert texts(editor) == []
    editor.destroy()
    editor = shown(tk_root, completer=lambda _context: NAMES)
    press(editor, "Control-space")
    assert texts(editor)
    tk_root.destroy()


def test_the_open_list_follows_the_theme(tk_root: tk.Tk) -> None:
    look = theme.attach(tk_root, {"mode": "light"})
    editor = shown(tk_root, completer=lambda _context: NAMES)
    press(editor, "Control-space")
    body = editor._suggestions.window.body
    before = body.cget("background")
    look.set_mode("dark")
    assert wait(editor, lambda: body.cget("background") != before) and texts(editor)
    assert editor.marks.cget("background") == editor.text.cget("background") == body.cget("background")


def test_many_suggestions_draw_only_the_rows_in_view(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    editor = shown(tk_root, completer=lambda _context: [f"name{number}" for number in range(20000)])
    drawn: list[int] = []
    original = code_complete.SuggestionList.create_text
    monkeypatch.setattr(code_complete.SuggestionList, "create_text", lambda self, *a, **k: drawn.append(1) or original(self, *a, **k))
    press(editor, "Control-space")
    assert len(texts(editor)) == 20000 and 0 < len(drawn) < 100


# -- languages ---------------------------------------------------------------------------------------------------


def words(editor: CodeEditor, tag: str) -> list[str]:
    ranges = [str(index) for index in editor.text.tag_ranges(tag)]
    return [editor.text.get(first, last) for first, last in zip(ranges[::2], ranges[1::2])]


def test_json_and_sql_have_colours_of_their_own(tk_root: tk.Tk) -> None:
    editor = CodeEditor(tk_root, value='{"a": [1, "b:"], "c\\"": true}', highlighter=JSON)
    assert words(editor, "definition") == ['"a"', '"c\\""'] and words(editor, "string") == ['"b:"']
    assert words(editor, "number") == ["1"] and words(editor, "keyword") == ["true"]
    editor.value = "Select count(*) from t -- don't\nwhere a = 'it''s' /* x\ny */ and 1"
    editor.highlighter = SQL
    assert words(editor, "keyword") == ["Select", "from", "where", "and"] and words(editor, "builtin") == ["count"]
    assert words(editor, "comment") == ["-- don't", "/* x", "y */"] and words(editor, "definition") == []
    editor.highlighter = None
    assert not words(editor, "keyword")


def test_a_highlighter_of_the_program_with_its_own_tag(tk_root: tk.Tk) -> None:
    editor = CodeEditor(tk_root, value="[a]\nb=1 ; c", highlighter=RegexHighlighter([("section", r"^\[.*\]"), ("comment", ";.*")], comment=";"))
    assert words(editor, "section") == ["[a]"] and words(editor, "comment") == ["; c"]
    editor.toggle_comment(1, 2)
    assert editor.value == "; [a]\n; b=1 ; c"
    with pytest.raises(ValueError, match="highlighter"):
        editor.highlighter = "python"  # type: ignore[assignment]
    with pytest.raises(ValueError, match="valid patterns"):
        RegexHighlighter([("a", "(")])


def test_a_highlighter_that_fails_is_reported_once_and_the_text_stays_editable(tk_root: tk.Tk) -> None:
    seen = errors_of(tk_root)

    def broken(_line: str, _state: Any) -> Any:
        raise RuntimeError("bad rule")

    editor = shown(tk_root, "a\nb\nc", highlighter=broken)
    press(editor, "x")
    assert editor.value == "xa\nb\nc" and [str(error) for error in seen] == ["bad rule"]


def test_a_string_over_several_lines_colours_the_lines_below_it_and_gives_them_back(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "a = 1\nfor b in c:\n    pass")
    editor.text.insert("1.4", '"""')
    editor.update()
    assert words(editor, "keyword") == [] and words(editor, "string") == ['"""1', "for b in c:", "    pass"]
    editor.text.delete("1.4", "1.7")
    editor.update()
    assert words(editor, "keyword") == ["for", "in", "pass"] and words(editor, "string") == []


def test_after_any_edits_the_lines_and_colours_are_those_of_a_fresh_editor(tk_root: tk.Tk) -> None:
    chance = random.Random(7)
    pieces = ['"""', "'", "# note", "\n", "\n\n", "def f(x):\n    return 'a'\n", "(", ")", "1.5", "é\U0001f600 ", "    ", "\\", 'f"{x}"']
    editor = CodeEditor(tk_root, value="def a():\n    pass\n" * 40, completer=None)
    for step in range(400):
        first = f"{chance.randint(1, editor.line_count())}.{chance.randint(0, 12)}"
        action = chance.random()
        if action < 0.5:
            editor.text.insert(first, chance.choice(pieces))
        elif action < 0.75:
            editor.text.delete(first, f"{first} +{chance.randint(1, 30)}c")
        elif action < 0.8:
            editor.text.delete(first, "end")
            editor.text.insert("end", "\nx = 1\n" * 30)
        elif action < 0.85:
            editor.text.replace(first, f"{first} +4c", chance.choice(pieces))
        else:
            editor.text.edit_separator()
            try:
                editor.text.edit_undo() if action < 0.95 else editor.text.edit_redo()
            except tk.TclError:
                pass  # nothing to undo
        if step % 40 == 0:
            editor.update()
        assert "\n".join(editor.buffer.lines) == editor.value, step
    while editor._painter._next < editor.line_count():
        editor._painter.scan(1000)
    fresh = CodeEditor(tk_root, value=editor.value)
    while fresh._painter._next < fresh.line_count():
        fresh._painter.scan(1000)
    assert editor._painter._spans == fresh._painter._spans
    editor._painter.show(range(1, editor.line_count() + 1))
    fresh._painter.show(range(1, fresh.line_count() + 1))
    for tag in code_paint.TAGS:
        assert words(editor, tag) == words(fresh, tag)
    assert editor.gutter.get("1.0", "end").split() == [str(number + 1) for number in range(editor.line_count())]


def test_a_key_in_a_long_document_reads_and_colours_only_its_line(tk_root: tk.Tk) -> None:
    read: list[str] = []

    def counting(line: str, state: Any) -> Any:
        read.append(line)
        return PYTHON(line, state)

    editor = shown(tk_root, "x = (1, 'a')\n" * 20000, highlighter=counting, completer=None)
    editor.goto_line(10000)
    assert wait(editor, lambda: editor._painter._next >= editor.line_count())
    assert words(editor, "number"), "a long document has colours too"
    pause(editor)
    asked: list[Any] = []
    original = editor.text.get
    editor.text.get = lambda *a: asked.append(a) or original(*a)  # type: ignore[method-assign]
    read.clear()
    press(editor, "y")
    assert read == ["yx = (1, 'a')"] and asked == []
    press(editor, "Return")
    assert len(read) == 3


# -- editing by lines ------------------------------------------------------------------------------------------------


def test_ctrl_slash_comments_the_lines_and_takes_it_back(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "if a:\n    b\n\n    c\nd")
    editor.text.tag_add("sel", "2.0", "4.5")
    press(editor, "Control-slash")
    assert editor.value == "if a:\n    # b\n\n    # c\nd"
    editor.text.insert("1.0", "# ")
    press(editor, "Control-slash")
    assert editor.value == "# if a:\n    b\n\n    c\nd"
    editor.text.edit_undo()
    assert "    # b\n\n    # c" in editor.value, "one step"
    json = CodeEditor(tk_root, value="1", highlighter=JSON)
    json.toggle_comment(1, 1)
    assert json.value == "1"
    with pytest.raises(ValueError, match="last"):
        json.toggle_comment(1, 2)


def test_alt_up_and_down_move_lines_with_cursor_and_selection(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "a\nb\nc\nd")
    editor.text.mark_set("insert", "3.1")
    press(editor, "Alt-Up")
    assert editor.value == "a\nc\nb\nd" and editor.text.index("insert") == "2.1"
    editor.text.edit_undo()
    assert editor.value == "a\nb\nc\nd"
    editor.text.tag_add("sel", "1.0", "3.0")
    editor.text.mark_set("insert", "3.0")
    press(editor, "Alt-Down", "Alt-Down")
    assert editor.value == "c\nd\na\nb" and editor.text.get("sel.first", "sel.last").strip() == "a\nb"
    assert editor.move_lines(3, 4, 1) is False and editor.move_lines(1, 1, -1) is False
    with pytest.raises(ValueError, match="step"):
        editor.move_lines(1, 1, 2)


def test_ctrl_d_doubles_the_lines_and_keeps_the_cursor(tk_root: tk.Tk) -> None:
    editor = shown(tk_root, "a\nbc")
    editor.text.mark_set("insert", "2.2")
    press(editor, "Control-d")
    assert editor.value == "a\nbc\nbc" and editor.text.index("insert") == "2.2"
    editor.text.edit_undo()
    assert editor.value == "a\nbc"
    locked = CodeEditor(tk_root, value="a\nb", read_only=True)
    locked.duplicate_lines(1, 1)
    locked.toggle_comment(1, 1)
    assert locked.move_lines(1, 1, 1) is False and locked.value == "a\nb"
