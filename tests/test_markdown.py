"""MarkdownView: parsing, the tags that reach the Text, links that open only safe schemes, images from the project folder only."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path

import pytest

from tkraft.markdown import MarkdownView, parse_blocks, parse_inline


def _tagged(view: MarkdownView, tag: str) -> list[str]:
    ranges = view.tag_ranges(tag)
    return [view.get(str(ranges[i]), str(ranges[i + 1])) for i in range(0, len(ranges), 2)]


def test_blocks_are_recognised() -> None:
    blocks = parse_blocks("# Title\n\npara one\nstill one\n\n- a\n  - b\n2. x\n> quoted\n```py\nprint(1)\n```\n---\n###### six")
    assert [kind for kind, _ in blocks] == ["heading", "paragraph", "bullet", "bullet", "number", "quote", "code", "rule", "heading"]
    assert blocks[0][1] == (1, "Title") and blocks[1][1] == "para one still one"
    assert blocks[3][1] == (1, "b") and blocks[4][1] == (0, "2", "x") and blocks[6][1] == ("print(1)", "py")
    assert blocks[8][1] == (6, "six")


def test_an_unclosed_code_fence_takes_the_rest_and_empty_text_has_no_blocks() -> None:
    assert parse_blocks("```\na\nb") == [("code", ("a\nb", ""))]
    assert parse_blocks("") == [] and parse_blocks("\n\n  \n") == []


def test_inline_styles_nest_and_underscores_inside_words_stay() -> None:
    spans = parse_inline("a **b *c*** `d` snake_case_name 2*3*4")
    assert ("text", ("bold",), "b ") in spans and ("text", ("bold", "italic"), "c") in spans and ("code", (), "d") in spans
    assert spans[-1] == ("text", (), " snake_case_name 2*3*4")


def test_a_backslash_makes_a_marker_plain() -> None:
    assert "".join(text for _, _, text in parse_inline(r"\*not italic\*")) == "*not italic*"


def test_headings_bold_italic_code_and_lists_reach_the_text_widget(tk_root: tk.Tk) -> None:
    view = MarkdownView(tk_root, text="# Big\n\nplain **bold** *it* `code`\n\n- one\n- two\n\n1. first")
    assert _tagged(view, "h1") == ["Big"] and _tagged(view, "bold") == ["bold"] and _tagged(view, "italic") == ["it"]
    assert _tagged(view, "code") == ["code"]
    content = view.get("1.0", "end")
    assert "\u2022 one" in content and "\u2022 two" in content and "1. first" in content
    assert view._fonts["h1"].actual("size") > view._fonts["plain"].actual("size")
    assert str(view.cget("state")) == "disabled", "the viewer is read-only"


def test_the_text_cannot_be_typed_into(tk_root: tk.Tk) -> None:
    view = MarkdownView(tk_root, text="hello")
    view.insert("end", "x")
    view.event_generate("<Key-a>")
    assert view.get("1.0", "end").strip() == "hello"


def test_setting_new_markdown_replaces_the_old_and_links_start_over(tk_root: tk.Tk) -> None:
    view = MarkdownView(tk_root, text="[a](https://one.example)")
    assert list(view.links.values()) == ["https://one.example"]
    view.value = "# Only a heading"
    assert view.links == {} and view.get("1.0", "end").strip() == "Only a heading"


def test_a_web_link_is_handed_to_the_browser_and_other_schemes_are_ignored(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr("tkraft.markdown.webbrowser.open", opened.append)
    view = MarkdownView(tk_root, text="[web](https://py.example/x) [mail](mailto:a@b.example) [bad](javascript:alert) [file](file:///etc/passwd)")
    for tag in list(view.links):
        view._follow(tag)
    assert opened == ["https://py.example/x", "mailto:a@b.example"] and view.opened == opened


def test_on_link_receives_every_link_instead_of_the_browser(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tkraft.markdown.webbrowser.open", lambda url: pytest.fail("the browser must not open"))
    seen: list[str] = []
    view = MarkdownView(tk_root, text="[doc](#section) [web](https://x.example)", on_link=seen.append)
    for tag in list(view.links):
        view._follow(tag)
    assert seen == ["#section", "https://x.example"]


def test_clicking_a_link_follows_it(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    seen: list[str] = []
    view = MarkdownView(tk_root, text="go [here](https://x.example) now", on_link=seen.append, width=40, height=5)
    view.pack()
    tk_root.update()
    bbox = view.bbox(view.tag_ranges("link")[0])
    view.event_generate("<Motion>", x=bbox[0] + 2, y=bbox[1] + 2)  # Tk finds the tag under the pointer from motion
    tk_root.update()
    view.event_generate("<Button-1>", x=bbox[0] + 2, y=bbox[1] + 2)
    tk_root.update()
    assert seen == ["https://x.example"]


def test_an_image_in_the_project_folder_is_shown_and_others_are_replaced_by_their_alt_text(tk_root: tk.Tk, tmp_path: Path) -> None:
    picture = tk.PhotoImage(master=tk_root, width=30, height=20)
    picture.put("red", to=(0, 0, 30, 20))
    (tmp_path / "pics").mkdir()
    picture.write(str(tmp_path / "pics" / "red.png"), format="png")
    picture.write(str(tmp_path.parent / "outside.png"), format="png")
    view = MarkdownView(tk_root, base_dir=str(tmp_path))
    view.set_markdown("![ok](pics/red.png)\n\n![web](https://x.example/a.png)\n\n![up](../outside.png)\n\n![gone](nothing.png)")
    assert len(view._images) == 1 and view.dump("1.0", "end", image=True)
    content = view.get("1.0", "end")
    assert "[image: web - web images are not loaded]" in content
    assert "[image: up - outside the project folder]" in content
    assert "[image: gone - file not found]" in content


def test_a_jpeg_without_pillow_explains_what_to_install(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "PIL", None)
    (tmp_path / "p.jpg").write_bytes(b"\xff\xd8\xff\xe0jpeg")
    view = MarkdownView(tk_root, text="![photo](p.jpg)", base_dir=str(tmp_path))
    assert "pip install Pillow" in view.get("1.0", "end")


def test_empty_text_and_a_very_long_line_do_not_fail(tk_root: tk.Tk) -> None:
    view = MarkdownView(tk_root, text="")
    assert view.get("1.0", "end").strip() == ""
    view.set_markdown("word " * 5000 + "**" * 3 + "[]()" + "![](")
    assert view.get("1.0", "end").startswith("word")


def test_the_colours_follow_the_theme_palette(tk_root: tk.Tk) -> None:
    from tkraft import look

    view = MarkdownView(tk_root, text="[a](https://x.example)")
    palette = look.colours(view)
    assert view.cget("background") == palette["window"] and view.cget("foreground") == palette["text"]
    assert view.tag_cget("link", "foreground") == palette["accent"]
