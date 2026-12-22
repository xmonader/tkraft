"""RichTextEditor and FormatBar, driven by keys, clicks and calls."""

from __future__ import annotations

import json
import random
import tkinter as tk
import tkinter.font
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tkraft import look, rich_format, theme
from tkraft.find import FindReplace
from tkraft.richtext import CLIPBOARD_TYPE, FormatBar, RichTextEditor


def show(root: tk.Tk, value: Any = None, **options: Any) -> RichTextEditor:
    root.deiconify()
    root.geometry("1100x600")
    editor = RichTextEditor(root, value, **options)
    editor.pack(fill="both", expand=True)
    root.update()
    editor.text.focus_force()
    root.update()
    return editor


def md(root: tk.Tk, source: str, **options: Any) -> RichTextEditor:
    return show(root, rich_format.from_markdown(source), **options)


def keys(editor: RichTextEditor, *names: str) -> None:
    for name in names:
        editor.text.event_generate(name if name.startswith("<") else f"<Key-{name}>")
    editor.update()


def write(editor: RichTextEditor, text: str) -> None:
    keys(editor, *({" ": "space", "\n": "Return", ".": "period", "-": "minus"}.get(char, char) for char in text))


def runs(editor: RichTextEditor, number: int = 0) -> list[dict[str, Any]]:
    return editor.value[number]["runs"]


def kinds(editor: RichTextEditor) -> list[tuple[str, int, str]]:
    return [(block["type"], block["level"], "".join(run["text"] for run in block["runs"])) for block in editor.value]


def select(editor: RichTextEditor, start: str, end: str) -> None:
    editor.text.tag_remove("sel", "1.0", "end")
    editor.text.tag_add("sel", start, end)
    editor.text.mark_set("insert", end)
    editor.update()


def labels(editor: RichTextEditor) -> list[Any]:
    return [label for label in editor._labels if label.winfo_ismapped()]


EVERYTHING = """# Title

Some **bold**, _italic_, **_both_**, `code`, ~~gone~~ and [a link](https://a.b).

1. one
2. two
   - in \U0001f600 here

- [x] done
- [ ] open

> said

```python
a = 1

b = 2
```

---

&nbsp;

End
"""


def test_the_value_comes_back_as_it_was_set(tk_root: tk.Tk) -> None:
    document = rich_format.from_markdown(EVERYTHING)
    document[1]["runs"] += [{"text": "x\ny", "color": "#b91c1c", "highlight": "#fef08a", "size": 18, "family": "DejaVu Serif", "underline": True}]
    document += [{"type": "code", "runs": [{"text": "a"}]}, {"type": "code", "runs": [{"text": "b"}]}, {"type": "bullet", "level": 8, "align": "center", "runs": [{"text": "\n\n"}]}]
    document = rich_format.clean(document)
    editor = show(tk_root, document)
    assert editor.value == document == list(editor.blocks())
    assert json.loads(json.dumps(editor.value)) == document
    assert editor.to_html() == rich_format.to_html(document) and editor.to_markdown() == rich_format.to_markdown(document)
    editor.from_html(editor.to_html())
    assert editor.value == document
    editor.value = None
    assert editor.value == [] and editor.plain_text == ""
    with pytest.raises(ValueError, match="type"):
        editor.value = [{"type": "nonsense"}]


def test_typing_goes_on_with_the_format_at_the_cursor(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    write(editor, "a")
    keys(editor, "<Control-b>")
    write(editor, "b")
    keys(editor, "<Control-i>", "<Control-u>")
    write(editor, "c")
    keys(editor, "<Control-b>", "<Control-i>", "<Control-u>")
    write(editor, "d")
    assert runs(editor) == [{"text": "a"}, {"text": "b", "bold": True}, {"text": "c", "bold": True, "italic": True, "underline": True}, {"text": "d"}]
    editor.text.mark_set("insert", "1.2")
    write(editor, "x")
    assert runs(editor)[1] == {"text": "bx", "bold": True}


def test_a_chosen_format_is_dropped_when_the_cursor_moves(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "ab")
    editor.text.mark_set("insert", "1.1")
    keys(editor, "<Control-b>")
    editor.text.mark_set("insert", "1.2")
    write(editor, "c")
    assert runs(editor) == [{"text": "abc"}]


def test_formats_of_a_selection_combine_and_toggle(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "one **two** three")
    select(editor, "1.0", "1.end")
    keys(editor, "<Control-b>")  # only a part is bold: all becomes bold
    assert runs(editor) == [{"text": "one two three", "bold": True}]
    select(editor, "1.4", "1.7")
    keys(editor, "<Control-i>")
    editor.set_format(color="#ff0000", size=20, family="DejaVu Serif")
    assert runs(editor)[1] == {"text": "two", "bold": True, "italic": True, "color": "#ff0000", "size": 20, "family": "DejaVu Serif"}
    font = tk.font.Font(root=tk_root, font=editor.text.tag_cget(next(name for name in editor.text.tag_names("1.5") if name in editor._formats), "font"))
    actual = font.actual()
    assert (actual["weight"], actual["slant"], abs(actual["size"])) == ("bold", "italic", 20)
    select(editor, "1.0", "1.end")
    keys(editor, "<Control-b>")
    assert all("bold" not in run for run in runs(editor))
    assert editor.format == {}
    editor.clear_format()
    assert runs(editor) == [{"text": "one two three"}]


def test_enter_continues_a_list_and_ends_it_on_an_empty_item(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    editor.set_block("number")
    write(editor, "a\nb\n")
    assert kinds(editor) == [("number", 0, "a"), ("number", 0, "b"), ("number", 0, "")]
    keys(editor, "Return")
    write(editor, "c")
    assert kinds(editor) == [("number", 0, "a"), ("number", 0, "b"), ("paragraph", 0, "c")]


def test_tab_changes_the_level_and_the_numbers_follow(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "1. a\n2. b\n3. c\n4. d")
    numbers = lambda: [label.cget("text") for label in labels(editor)]  # noqa: E731
    assert numbers() == ["1.", "2.", "3.", "4."]
    editor.text.mark_set("insert", "2.0")
    keys(editor, "Tab")
    assert kinds(editor)[1] == ("number", 1, "b") and numbers() == ["1.", "1.", "2.", "3."]
    keys(editor, "Return")
    keys(editor, "<Shift-Tab>")
    assert numbers() == ["1.", "1.", "2.", "3.", "4."]
    editor.text.delete("1.0", "2.0")
    editor.update()
    assert numbers() == ["1.", "1.", "2.", "3."]
    keys(editor, *["Tab"] * 12)
    assert max(level for _kind, level, _text in kinds(editor)) == rich_format.MAX_LEVEL


def test_enter_in_headings_quotes_code_and_with_shift(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "# ab")
    editor.text.mark_set("insert", "1.end")
    write(editor, "\nx")
    assert kinds(editor) == [("heading", 1, "ab"), ("paragraph", 0, "x")]
    editor.text.mark_set("insert", "1.1")
    write(editor, "\n")
    assert kinds(editor)[:2] == [("heading", 1, "a"), ("heading", 1, "b")]
    editor.from_markdown("```\n  a\n```")
    editor.text.mark_set("insert", "1.end")
    write(editor, "\nb\n")
    assert kinds(editor) == [("code", 0, "  a\n  b\n  ")]
    keys(editor, "BackSpace", "BackSpace", "Return")
    write(editor, "c")
    assert kinds(editor) == [("code", 0, "  a\n  b"), ("paragraph", 0, "c")]
    editor.from_markdown("- a")
    editor.text.mark_set("insert", "1.end")
    keys(editor, "<Shift-Return>")
    write(editor, "b\nc")
    assert kinds(editor) == [("bullet", 0, "a\nb"), ("bullet", 0, "c")]
    assert len(labels(editor)) == 2  # the second line of an item has no bullet


def test_backspace_at_the_start_leaves_the_list(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "- a\n  - b")
    editor.text.mark_set("insert", "2.0")
    keys(editor, "BackSpace")
    assert kinds(editor)[1] == ("bullet", 0, "b")
    keys(editor, "BackSpace")
    assert kinds(editor)[1] == ("paragraph", 0, "b")
    keys(editor, "BackSpace")
    assert kinds(editor) == [("bullet", 0, "ab")]


def test_paragraph_formats(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "a\n\n**b**\n\nc")
    select(editor, "1.0", "2.1")
    editor.set_align("center")
    editor.set_block("heading", 2)
    assert [(block["type"], block["level"], block["align"]) for block in editor.value] == [("heading", 2, "center")] * 2 + [("paragraph", 0, "left")]
    assert editor.block == {"type": "heading", "level": 2, "align": "center"}
    editor.set_block("code")
    assert kinds(editor) == [("code", 0, "a\nb"), ("paragraph", 0, "c")] and runs(editor) == [{"text": "a\nb"}]
    editor.undo()
    assert runs(editor, 1) == [{"text": "b", "bold": True}]
    editor.toggle_block("bullet")
    editor.toggle_block("bullet")
    assert editor.block["type"] == "paragraph"
    for call, words in ((lambda: editor.set_block("table"), "kind.*'table'"), (lambda: editor.set_block("heading", 7), "level"),
                        (lambda: editor.set_align("up"), "align.*'up'"), (lambda: editor.toggle("size"), "name.*'size'"),
                        (lambda: editor.set_format(color="nocolour"), "color"), (lambda: editor.set_format(weight=1), "weight")):
        with pytest.raises(ValueError, match=words):
            call()


def test_code_block_tab_indents(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "```\na\nb\n```")
    select(editor, "1.0", "2.1")
    keys(editor, "Tab")
    assert kinds(editor)[0][2] == "    a\n    b"
    keys(editor, "<Shift-Tab>")
    assert kinds(editor)[0][2] == "a\nb"


def test_check_items_are_ticked_by_click_and_by_key(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "- [ ] a\n- [ ] b")
    labels(editor)[1].event_generate("<Button-1>")
    editor.update()
    assert [block["checked"] for block in editor.value] == [False, True]
    editor.text.mark_set("insert", "1.0")
    keys(editor, "<Control-Return>")
    assert [block["checked"] for block in editor.value] == [True, True]
    editor.text.mark_set("insert", "2.end")
    keys(editor, "Return")
    assert editor.value[2]["checked"] is False
    editor.undo_manager.clear()
    editor.configure(state="readonly")
    labels(editor)[0].event_generate("<Button-1>")
    assert editor.value[0]["checked"] is True


def test_undo_restores_formats_and_groups_typing(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [100.0]
    monkeypatch.setattr("tkraft.richtext.time.monotonic", lambda: clock[0])
    editor = md(tk_root, "**bold** x")
    start = editor.value
    editor.text.mark_set("insert", "1.end")
    write(editor, "abc")
    clock[0] += 5
    write(editor, "de")
    typed = editor.value
    select(editor, "1.0", "1.4")
    keys(editor, "BackSpace")
    cut = editor.value
    assert runs(editor) == [{"text": " xabcde"}]
    keys(editor, "<Control-z>")
    assert editor.value == typed
    keys(editor, "<Control-z>")
    assert editor.plain_text == "bold xabc"
    keys(editor, "<Control-z>")
    assert editor.value == start and not editor.undo()
    keys(editor, "<Control-y>", "<Control-y>", "<Control-Z>")
    assert editor.value == cut and not editor.redo()


def test_every_command_can_be_undone_and_done_again(tk_root: tk.Tk) -> None:
    document = rich_format.from_markdown(EVERYTHING)
    editor = show(tk_root, document)
    image = tk.PhotoImage(master=tk_root, width=8, height=8)
    commands: list[Callable[[], Any]] = [
        lambda: editor.toggle("strike"), lambda: editor.set_format(highlight="#ffff00", size=30), lambda: editor.set_block("quote"),
        lambda: editor.set_block("code"), lambda: editor.set_block("heading", 3), lambda: editor.set_block("check"), lambda: editor.indent(1),
        lambda: editor.set_align("right"), lambda: editor.set_link("https://x.y"), editor.clear_format, editor.insert_rule,
        lambda: editor.insert_image(image), lambda: editor.text.delete("sel.first", "sel.last"), lambda: editor.text.insert("insert", "new\nline"),
        editor.cut, editor.paste, lambda: editor.insert_blocks(document), lambda: keys(editor, "Return"), lambda: keys(editor, "<Shift-Return>"),
        lambda: keys(editor, "Tab"), lambda: keys(editor, "BackSpace"), lambda: keys(editor, "Delete"), editor.toggle_check]
    last = int(editor.text.index("end-1c").split(".")[0])
    for command in commands:
        for first in range(1, last + 1, 3):
            editor.value = document
            select(editor, f"{first}.1", f"{min(last, first + 4)}.2")
            before = editor.value
            command()
            editor.update()
            after = editor.value
            assert rich_format.clean(after) == after
            steps = 0
            while editor.undo():
                steps += 1
            assert editor.value == before
            for _ in range(steps):
                editor.redo()
            assert editor.value == after
            assert len(editor._paras) == int(editor.text.index("end-1c").split(".")[0]) == len(editor._shown)


def test_copy_and_paste_keep_formats_and_text_from_outside_is_plain(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "a **b** c\n\n- _i_\n\nend")
    select(editor, "1.2", "2.1")
    keys(editor, "<<Copy>>")
    assert tk_root.clipboard_get() == "b c\n- i"
    select(editor, "3.end", "3.end")
    keys(editor, "<<Paste>>")
    assert kinds(editor)[2:] == [("paragraph", 0, "endb c"), ("bullet", 0, "i")]
    assert runs(editor, 2) == [{"text": "end"}, {"text": "b", "bold": True}, {"text": " c"}] and runs(editor, 3) == [{"text": "i", "italic": True}]
    tk_root.clipboard_clear()
    tk_root.clipboard_append("<b>x</b>\r\ny")
    editor.value = None
    keys(editor, "<<Paste>>")
    assert kinds(editor) == [("paragraph", 0, "<b>x</b>"), ("paragraph", 0, "y")]
    keys(editor, "<Control-z>")
    assert editor.value == []
    tk_root.clipboard_clear()
    assert not editor.paste()
    tk_root.clipboard_append("plain")
    tk_root.clipboard_append('[{"type": "evil"}]', type=CLIPBOARD_TYPE)  # another program may offer anything
    assert editor.paste() and editor.plain_text == "plain"


def test_a_very_large_paste_is_written_in_one_go(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    editor = show(tk_root)
    calls: list[str] = []
    raw = editor._raw
    monkeypatch.setattr(editor, "_raw", lambda *args: calls.append(args[0]) or raw(*args))
    tk_root.clipboard_clear()
    tk_root.clipboard_append("a line of text\n" * 50_000)
    assert editor.paste() and len(calls) < 60
    editor.update()
    assert len(editor._paras) == 50_001
    calls.clear()
    write(editor, "x")
    assert len(calls) < 40 and editor.value[-1]["runs"] == [{"text": "x"}]
    editor.undo_manager.undo()
    editor.undo_manager.undo()
    assert editor.value == []


def test_only_the_lines_in_view_are_decorated(tk_root: tk.Tk) -> None:
    editor = show(tk_root, [{"type": "number", "runs": [{"text": "x"}]}] * 3000)
    assert 5 < len(editor._labels) < 60
    editor.text.yview_moveto(1)
    editor.update()
    assert labels(editor)[-1].cget("text") == "3000." and len(editor._labels) < 60


def test_links(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr("tkraft.richtext.webbrowser.open", opened.append)
    editor = md(tk_root, "see [the docs](https://a.b) now")
    editor.text.mark_set("insert", "1.6")
    assert editor.link == "https://a.b"
    x, y, _wide, high = editor.text.bbox("1.6")
    editor.text.event_generate("<Button-1>", x=x + 1, y=y + high // 2)
    assert opened == []
    editor.text.event_generate("<Control-Button-1>", x=x + 1, y=y + high // 2)
    keys(editor, "<Alt-Return>")
    assert opened == ["https://a.b"] * 2
    editor.set_link("javascript:alert(1)")
    assert not editor.open_link() and len(opened) == 2
    editor.on_link = opened.append
    assert editor.open_link() and opened[-1] == "javascript:alert(1)"
    editor.set_link("https://c.d", "manual")
    assert runs(editor) == [{"text": "see "}, {"text": "manual", "link": "https://c.d"}, {"text": " now"}]
    write(editor, "s")  # a link does not grow at its end
    assert runs(editor)[1]["text"] == "manual"
    editor.text.mark_set("insert", "1.5")
    editor.remove_link()
    assert runs(editor) == [{"text": "see manuals now"}]


def link_window(editor: RichTextEditor, act: Callable[[Any], None]) -> None:
    def later() -> None:
        act(next(child for child in editor.winfo_children() if isinstance(child, tk.Toplevel)))

    editor.after(150, later)
    editor.edit_link()


def test_the_link_window_inserts_edits_and_removes(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "go")
    editor.text.mark_set("insert", "1.end")

    def insert(window: Any) -> None:
        window.address.set("not an address")
        window.accept()
        assert window.winfo_exists() and window.message.cget("text")
        window.words.set("here")
        window.address.set("example.org/x")
        window.entries[1].event_generate("<Return>")

    link_window(editor, insert)
    assert runs(editor) == [{"text": "go"}, {"text": "here", "link": "https://example.org/x"}]
    editor.text.mark_set("insert", "1.3")
    link_window(editor, lambda window: (window.address.set("a@b.c"), window.accept()))
    assert runs(editor)[1] == {"text": "here", "link": "mailto:a@b.c"}
    link_window(editor, lambda window: window.dismiss())
    assert runs(editor)[1]["link"]
    link_window(editor, lambda window: window.remove_button.invoke())
    assert runs(editor) == [{"text": "gohere"}]


def test_pictures(tk_root: tk.Tk, tmp_path: Path) -> None:
    photo = tk.PhotoImage(master=tk_root, width=30, height=20)
    photo.put("#ff0000", to=(0, 0, 30, 20))
    photo.write(str(tmp_path / "red.png"), format="png")
    editor = md(tk_root, "ab", base_dir=str(tmp_path))
    editor.text.mark_set("insert", "1.1")
    editor.insert_image(photo, alt="red")
    assert [block["type"] for block in editor.value] == ["paragraph", "image", "paragraph"]
    assert editor.value[1]["src"].startswith("data:image/png;base64,")
    editor.insert_image("red.png", width=60)
    editor.insert_image("missing.png")
    editor.insert_image("https://a.b/x.png")
    editor.insert_image("//server/share.png")
    editor.update()
    assert set(editor._broken) == {"missing.png", "https://a.b/x.png", "//server/share.png"}
    shown = {name: tk_root.tk.call("image", "width", str(editor.text.image_cget(name, "image"))) for name in editor.text.image_names()}
    assert 30 in shown.values() and 60 in shown.values()
    document = editor.value
    editor.from_html(editor.to_html())
    assert editor.value == document
    with pytest.raises(ValueError, match="picture"):
        editor.insert_image("")


def test_a_picture_and_a_rule_never_share_a_line_with_text(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "a\n\n---\n\nb")
    editor.text.mark_set("insert", "2.1")
    write(editor, "x")
    assert kinds(editor) == [("paragraph", 0, "a"), ("rule", 0, ""), ("paragraph", 0, "x"), ("paragraph", 0, "b")]
    editor.text.mark_set("insert", "2.0")
    write(editor, "y")
    assert [kind for kind, _level, _text in kinds(editor)] == ["paragraph", "paragraph", "rule", "paragraph", "paragraph"]
    editor.text.mark_set("insert", "4.0")
    keys(editor, "BackSpace")
    assert kinds(editor) == [("paragraph", 0, text) for text in "ayxb"]
    editor.insert_rule()
    editor.text.delete("1.1", "end")
    assert kinds(editor) == [("paragraph", 0, "a")]


def test_characters_beyond_the_basic_plane(tk_root: tk.Tk) -> None:
    editor = show(tk_root, [{"runs": [{"text": "\U0001f600\U0001f680", "bold": True}, {"text": "x"}]}])
    editor.text.mark_set("insert", "1.end-1c")
    editor.set_format(italic=True)
    editor.text.insert("insert", "\U0001f44d")
    assert runs(editor) == [{"text": "\U0001f600\U0001f680", "bold": True}, {"text": "\U0001f44d", "bold": True, "italic": True}, {"text": "x"}]
    keys(editor, "BackSpace", "BackSpace")
    assert runs(editor) == [{"text": "\U0001f600", "bold": True}, {"text": "x"}]
    json.dumps(editor.value, ensure_ascii=False).encode()
    editor.undo_manager.undo()
    editor.select_all()
    editor.toggle("strike")
    assert all(run["strike"] for run in runs(editor))


def test_the_bar_shows_the_format_and_applies_it(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "plain **bold**\n\n## Head\n\n- item")
    bar = editor.bar
    assert bar is not None
    editor.text.mark_set("insert", "1.8")
    editor.update()
    assert bar.buttons["bold"].checked and not bar.buttons["italic"].checked and bar.buttons["style"].shown == "Paragraph"
    assert not bar.buttons["undo"].enabled and not bar.buttons["indent"].enabled
    editor.text.mark_set("insert", "3.0")
    editor.update()
    assert bar.buttons["bullet"].checked and bar.buttons["indent"].enabled and not bar.buttons["bold"].checked
    editor.text.mark_set("insert", "2.0")
    editor.update()
    assert bar.buttons["style"].shown == "Heading 2"
    select(editor, "1.0", "1.5")
    bar.buttons["italic"].invoke()
    editor.update()
    assert runs(editor)[0] == {"text": "plain", "italic": True} and bar.buttons["italic"].checked and bar.buttons["undo"].enabled
    bar.buttons["undo"].invoke()
    assert "italic" not in runs(editor)[0]


def test_the_menus_and_colours_of_the_bar(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "word")
    bar = editor.bar
    assert bar is not None
    select(editor, "1.0", "1.4")
    item = next(item for item in bar._size_items() if item["text"] == "24")
    item["command"]()
    next(item for item in bar._style_items() if item["text"] == "Heading 3")["command"]()
    next(item for item in bar._align_items() if item["text"] == "Right")["command"]()
    bar.buttons["style"].invoke()
    editor.update()
    assert bar.buttons["style"].menus.is_open
    bar.buttons["style"].invoke()
    bar.buttons["color"].invoke()
    editor.update()
    bar.buttons["color"].swatches.event_generate("<Right>")
    bar.buttons["color"].swatches.event_generate("<Return>")
    editor.update()
    assert editor.value == [{"type": "heading", "level": 3, "align": "right", "runs": [{"text": "word", "color": "#374151", "size": 24}]}]
    assert bar.buttons["color"].colour == "#374151"


def test_a_bar_elsewhere(tk_root: tk.Tk) -> None:
    editor = show(tk_root, toolbar=False)
    assert editor.bar is None
    bar = FormatBar(tk_root, editor, items=("bold", "-", "bullet"))
    bar.pack()
    tk_root.update()
    bar.buttons["bullet"].invoke()
    assert editor.block["type"] == "bullet"
    with pytest.raises(ValueError, match="items.*'nope'"):
        FormatBar(tk_root, editor, items=("nope",))
    editor.destroy()
    tk_root.update()
    assert bar.editor is None and not bar.buttons["bold"].enabled
    other = show(tk_root, toolbar=False)
    bar.attach(other)
    bar.destroy()
    write(other, "a")
    assert other.plain_text == "a"


def test_readonly_and_disabled(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "a **b**", state="readonly")
    before = editor.value
    write(editor, "x\n")
    keys(editor, "<Control-b>", "BackSpace", "Tab", "<<Paste>>")
    editor.text.insert("1.0", "y")
    editor.set_block("heading")
    editor.insert_rule()
    editor.set_format(bold=True)
    assert editor.value == before and editor.bar is not None and not editor.bar.buttons["bold"].enabled
    select(editor, "1.0", "1.3")
    assert editor.copy() and tk_root.clipboard_get() == "a b"
    editor.value = [{"runs": [{"text": "from code"}]}]
    assert editor.plain_text == "from code"
    editor.configure(state="disabled")
    assert editor.cget("state") == "disabled" and not editor.copy() and int(str(editor.text.cget("takefocus"))) == 0
    editor.set_enabled(True)
    assert editor.state == "readonly"
    editor.configure(state="normal")
    write(editor, "z")
    assert "z" in editor.plain_text
    with pytest.raises(ValueError, match="state.*'off'"):
        editor.configure(state="off")


def test_changes_are_told_once(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    told: list[Any] = []
    seen: list[int] = []
    editor.on_change = told.append
    editor.watch(lambda: seen.append(1))
    write(editor, "ab")
    assert [document[0]["runs"][0]["text"] for document in told] == ["a", "ab"] and len(seen) == 2
    select(editor, "1.0", "1.2")
    editor.toggle("bold")
    editor.toggle("bold")
    editor.value = [{"runs": [{"text": "c"}]}]
    assert len(told) == len(seen) == 5
    editor.value = editor.value
    editor.set_align("left")
    assert len(told) == 5


def test_the_placeholder_shows_only_while_it_is_empty(tk_root: tk.Tk) -> None:
    editor = show(tk_root, placeholder="Write")
    assert editor._hint.winfo_ismapped()
    write(editor, "a")
    assert not editor._hint.winfo_ismapped()
    keys(editor, "BackSpace")
    assert editor._hint.winfo_ismapped()
    editor.toggle_block("bullet")
    editor.update()
    assert not editor._hint.winfo_ismapped()


def test_find_and_replace_keep_formats_and_are_one_step(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "red **red** red\n\n- red")
    finder = FindReplace(tk_root, attach_to=editor, bind_keys=False)
    finder.query, finder.replacement = "red", "blue"
    before = editor.value
    assert finder.find_next() and editor.text.get("sel.first", "sel.last") == "red"
    assert finder.replace_all() == 4
    editor.update()
    assert runs(editor) == [{"text": "blue "}, {"text": "blue", "bold": True}, {"text": " blue"}] and kinds(editor)[1] == ("bullet", 0, "blue")
    assert editor.undo() and editor.value == before
    keys(editor, "<Control-f>")
    assert editor._find is not None and editor._find._window is not None
    editor._find.close()


def test_the_theme_recolours_everything(tk_root: tk.Tk) -> None:
    look_of = theme.attach(tk_root)
    look_of.set_mode("light")
    editor = show(tk_root, [{"runs": [{"text": "x", "code": True}, {"text": "y", "color": "#111827"}, {"text": "z", "link": "https://a.b"}]},
                            {"type": "bullet", "runs": [{"text": "b"}]}, {"type": "quote", "runs": [{"text": "q"}]}, {"type": "code", "runs": [{"text": "c"}]}])
    options = lambda: {name: (str(editor.text.tag_cget(name, "foreground")), str(editor.text.tag_cget(name, "background")))  # noqa: E731
                       for name in (*editor._formats, *editor._para_tags)}
    light = options()
    look_of.set_mode("dark")
    tk_root.update()
    dark = options()
    assert editor.text.cget("background") == look.colours(editor)["surface"] == labels(editor)[0].cget("background")
    assert all(light[name] != dark[name] for name in light if any(light[name]))
    name = next(name for name, look_ in editor._formats.items() if dict(look_).get("color"))
    assert theme.contrast_ratio(dark[name][0], look.colours(editor)["surface"]) >= 4  # near black text on a dark page
    assert runs(editor)[1]["color"] == "#111827"


def test_closing_with_work_waiting(tk_root: tk.Tk) -> None:
    editor = show(tk_root, placeholder="x")
    write(editor, "a")
    editor.show_find()
    editor.text.insert("insert", "b")
    path = str(editor.text)
    editor.destroy()
    assert not tk_root.tk.eval(f"info commands {path}*")
    tk_root.update()
    show(tk_root)  # and one that is open when the application closes
    tk_root.destroy()


def test_bad_arguments(tk_root: tk.Tk) -> None:
    for options, words in (({"state": "off"}, "state.*'off'"), ({"width": 0}, "width"), ({"height": "a"}, "height.*'a'"), ({"max_image_width": -1}, "max_image_width")):
        with pytest.raises(ValueError, match=words):
            RichTextEditor(tk_root, **options)
    editor = RichTextEditor(tk_root)
    with pytest.raises(tk.TclError):
        editor.text.insert("nowhere", "x")


def test_a_place_inside_a_character_is_the_place_before_it(tk_root: tk.Tk) -> None:
    editor = show(tk_root, [{"runs": [{"text": "a\U0001f600b"}]}])
    if editor.text.index("1.end") != "1.4":
        pytest.skip("this Tcl counts every character as one")
    editor.text.insert("1.2", "x")
    assert editor.plain_text == "ax\U0001f600b"


def test_a_link_over_a_picture_leaves_it_whole(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "a\n\n---\n\nb")
    select(editor, "1.0", "3.1")
    editor.set_link("https://a.b", "other")
    assert kinds(editor) == [("paragraph", 0, "a"), ("rule", 0, ""), ("paragraph", 0, "b")]
    assert runs(editor, 2) == [{"text": "b", "link": "https://a.b"}]


@pytest.mark.parametrize("seed", range(6))
def test_random_work_keeps_the_text_and_the_blocks_in_step(tk_root: tk.Tk, seed: int) -> None:
    rand = random.Random(seed)
    document = rich_format.from_markdown(EVERYTHING)
    editor = show(tk_root, document)
    place = lambda: editor.text.index(f"{rand.randint(1, len(editor._paras))}.0+{rand.randint(0, 9)}c")  # noqa: E731
    pressed = ("<Return>", "<BackSpace>", "<Delete>", "<Tab>", "<Shift-Tab>", "<Shift-Return>", "<Key-a>", "<Key-b>", "<Up>", "<Down>", "<Control-t>")
    actions: list[Callable[[], Any]] = [
        *[lambda: editor.text.event_generate(rand.choice(pressed))] * 8, lambda: editor.text.mark_set("insert", place()),
        lambda: editor.text.tag_add("sel", place(), place()), lambda: editor.text.tag_remove("sel", "1.0", "end"), editor.copy, editor.cut, editor.paste,
        lambda: editor.paste(plain=True), lambda: editor.toggle(rand.choice(rich_format.FLAGS)), lambda: editor.set_align(rand.choice(rich_format.ALIGNS)),
        lambda: editor.set_block(rand.choice(("paragraph", "heading", "bullet", "number", "check", "quote", "code"))), editor.insert_rule,
        lambda: editor.set_link("https://a.b", "text"), editor.toggle_check, editor.undo, editor.redo]
    for _ in range(80):
        rand.choice(actions)()
        value = editor.value
        assert rich_format.clean(value) == value
        for number, para in enumerate(editor._paras):
            held = editor.text.dump(f"{number + 1}.0", f"{number + 1}.end", image=True, text=True)
            assert (para.type in rich_format.OBJECTS) == ([kind for kind, _value, _index in held] == ["image"])
            assert set(editor._tags_of(number)) == {name for name in editor.text.tag_names(f"{number + 1}.0")
                                                    if name not in editor._formats and name != "sel"}
    while editor.undo():
        pass
    assert editor.value == document


def test_pasting_replaces_the_selection_in_one_step(tk_root: tk.Tk) -> None:
    editor = md(tk_root, "one **two** three")
    before = editor.value
    select(editor, "1.4", "1.7")
    assert editor.copy()
    select(editor, "1.0", "1.4")
    keys(editor, "<<Paste>>")
    assert runs(editor) == [{"text": "twotwo", "bold": True}, {"text": " three"}]
    assert editor.undo() and editor.value == before and not editor.undo()
