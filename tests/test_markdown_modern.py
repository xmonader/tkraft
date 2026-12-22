"""MarkdownView: tables, the bars of quotes. CodeEditor: its panel and scrollbar. FindReplace: its buttons."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Iterator

import pytest

from tkraft import theme
from tkraft.codeview import CodeEditor
from tkraft.find import FindReplace
from tkraft.markdown import MarkdownView, parse_blocks, table_cells


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    """A visible window; a test fails when a callback raised."""
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("700x600+0+0")
    tk_root.update()
    yield tk_root
    assert errors == []


def key(widget: tk.Misc, keysym: str, state: int = 0) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    widget.update()


def click(widget: tk.Misc, x: int, y: int, state: int = 0) -> None:
    widget.event_generate("<ButtonPress-1>", x=x, y=y, state=state)
    widget.event_generate("<ButtonRelease-1>", x=x, y=y, state=state)
    widget.update()



TABLE = "| Name | Note | Price |\n|:--|:-:|--:|\n| Basic | **one** seat with [mail](https://example.org) | 9 |\n| Team | ten |\n\nafter"


def test_a_table_is_read_with_its_alignments_and_short_rows_are_filled() -> None:
    kind, (header, aligns, rows) = parse_blocks(TABLE)[0]
    assert kind == "table" and header == ["Name", "Note", "Price"] and aligns == ["left", "center", "right"]
    assert rows[1] == ["Team", "ten", ""] and parse_blocks(TABLE)[1] == ("paragraph", "after")
    assert table_cells(r"| a \| b | c |") == ["a | b", "c"]


@pytest.mark.parametrize("text", ["a | b", "a | b\n---", "a | b\n|---|", "a | b\nc | d"])
def test_what_only_looks_like_a_table_is_none(text: str) -> None:
    assert "table" not in [kind for kind, _data in parse_blocks(text)]


def view_of(screen: tk.Tk, text: str, width: int = 500, height: int = 300) -> MarkdownView:
    view = MarkdownView(screen, text=text)
    view.place(x=0, y=0, width=width, height=height)
    screen.update()
    return view


def test_a_narrow_view_wraps_the_cells_and_a_wide_one_joins_them_again(screen: tk.Tk) -> None:
    view = view_of(screen, TABLE)
    wide = int(view.index("end").split(".")[0])
    assert "\tBasic\tone seat with mail\t9" in view.get("1.0", "end")
    view.place(width=230)
    screen.update()
    assert int(view.index("end").split(".")[0]) > wide
    view.place(width=500)
    screen.update()
    assert int(view.index("end").split(".")[0]) == wide
    assert list(view.links.values()) == ["https://example.org"]


def test_a_quote_has_a_bar_that_scrolls_with_it(screen: tk.Tk) -> None:
    view = view_of(screen, "> one\n> two\n\n" + "\n\n".join(f"line {number}" for number in range(60)), height=150)
    seen: list[tuple[str, str]] = []
    view.configure(yscrollcommand=lambda first, last: seen.append((first, last)))
    assert len(view._bars) == 1 and view._bars[0].winfo_ismapped()
    first, last = view.dlineinfo("1.0"), view.dlineinfo("2.0")
    assert abs(view._bars[0].winfo_y() - first[1]) <= 1 and view._bars[0].winfo_height() > last[1] - first[1]
    view.tk.call(str(view), "sync")  # Tk works out the heights of the lines out of view later, when it is idle
    view.yview_moveto(1.0)
    screen.update()
    assert not view._bars[0].winfo_ismapped() and float(seen[-1][1]) == 1.0
    view.set_markdown("no quote")
    screen.update()
    assert view._bars == []


def test_the_editor_shows_its_focus_and_hides_the_bar_when_all_fits(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    editor = CodeEditor(screen, value="x = 1\n")
    editor.place(x=0, y=0, width=400, height=200)
    screen.update()
    plain = editor.backing._look[1]
    assert not editor.scroll.winfo_ismapped()
    editor.text.focus_force()
    screen.update()
    assert editor.backing._look[1] != plain
    editor.value = "x = 1\n" * 100
    screen.update()
    assert editor.scroll.winfo_ismapped()
    for line in (1, 5):  # the numbers stand beside their lines
        assert editor.gutter.dlineinfo(f"{line}.0")[1] == editor.text.dlineinfo(f"{line}.0")[1]
    attached.set_mode("dark")
    screen.update()
    assert str(editor.gutter.cget("background")) == str(editor.text.cget("background")) == editor.backing._look[0]
    editor.destroy()


def test_the_replace_buttons_come_and_go_in_order(screen: tk.Tk) -> None:
    theme.attach(screen, {"mode": "light"})
    text = tk.Text(screen)
    text.pack()
    finder = FindReplace(screen, attach_to=text)
    finder.show(replace=True)
    screen.update()

    def shown() -> list[str]:
        mapped = [button for button in finder._buttons.values() if button.winfo_ismapped()]
        return [str(button.cget("text")) for button in sorted(mapped, key=lambda button: button.winfo_x())]

    assert shown() == ["Close", "Replace", "Replace all", "Previous", "Find next"]
    finder._show_replace(False)
    screen.update()
    assert shown() == ["Close", "Previous", "Find next"]
    assert str(finder._buttons["next"].cget("style")) == "Accent.TButton"
    finder.close()


def test_the_shade_of_code_covers_the_block_and_not_the_space_under_a_paragraph(screen: tk.Tk) -> None:
    view = view_of(screen, "plain\n\nwith `code`\n\n```\nlast\n```")
    ranges = [str(index) for index in view.tag_ranges("codeblock")]
    assert view.get(*ranges) == "last\n"  # with its line end, which carries the shade to the edge
    plain, inline = view.dlineinfo("1.0"), view.dlineinfo(str(view.tag_ranges("code")[0]))
    assert inline[3] - plain[3] <= 4
