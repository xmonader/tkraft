"""Faults that a review found in the rich text editor, the PDF writer and printing, each with the case that showed it."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tkraft import pdf, printing, rich_format
from tkraft.grid import DataGrid
from tkraft.print_layout import BoxOp, Document, ImageOp, PathOp, TextOp
from tkraft.printing import PrintDialog, widget_document
from tkraft.richtext import RichTextEditor

SRC = Path(__file__).resolve().parents[1] / "src"
PATIENCE = 20  # seconds: the slow inputs took minutes before, and take well under a second now


def within_patience(code: str, *arguments: str, memory: int = 0) -> str:
    """The output of a program that has to end by itself. It runs apart, because what hangs cannot be stopped from here."""
    limit = f"import resource; resource.setrlimit(resource.RLIMIT_AS, ({memory}, {memory}))\n" if memory else ""
    try:
        done = subprocess.run([sys.executable, "-c", limit + code, *arguments], capture_output=True, text=True, timeout=PATIENCE,
                              env={**os.environ, "PYTHONPATH": str(SRC)}, check=False)
    except subprocess.TimeoutExpired:
        pytest.fail(f"it was still busy after {PATIENCE} seconds")
    assert done.returncode == 0, done.stderr[-600:]
    return done.stdout.strip()


def text_of(document: Document) -> str:
    return " ".join(op.text for page in document.layout().pages for op in page if isinstance(op, TextOp))


def paragraph(text: str, **look: Any) -> dict[str, Any]:
    return {"type": "paragraph", "level": 0, "align": "left", "runs": [{"text": text, **look}] if text else []}


@pytest.fixture
def editor(tk_root: tk.Tk) -> RichTextEditor:
    tk_root.deiconify()
    made = RichTextEditor(tk_root)
    made.pack()
    tk_root.update()
    return made


# -- pictures that are not files -------------------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "linux", reason="needs a named pipe")
def test_a_picture_that_is_a_pipe_does_not_stop_the_editor(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "photo.png")
    code = ("import sys, tkinter as tk\nfrom tkraft.richtext import RichTextEditor\neditor = RichTextEditor(tk.Tk())\n"
            "editor.from_markdown(f'![x]({sys.argv[1]})')\nprint(*editor._broken.values())")
    assert "not a file" in within_patience(code, str(tmp_path / "photo.png"))


@pytest.mark.skipif(sys.platform != "linux", reason="needs /dev/zero")
def test_a_picture_without_an_end_does_not_fill_the_memory() -> None:
    code = ("from tkraft.print_layout import Document, TextOp\n"
            "page = Document.from_blocks([{'type': 'image', 'src': '/dev/zero', 'alt': 'a cat'}], footer='').layout().pages[0]\n"
            "print(*(op.text for op in page if isinstance(op, TextOp)))")
    assert within_patience(code, memory=1 << 30) == "a cat"


# -- printing widgets ------------------------------------------------------------------------------------------------


def test_a_printed_grid_has_no_hidden_columns_and_keeps_their_order(tk_root: tk.Tk) -> None:
    grid = DataGrid(tk_root, ["name", "salary", "team"], [{"name": "Amira", "salary": 5100, "team": "North"}])
    grid.hide_column("salary")
    grid.move_column("team", 0)
    assert text_of(widget_document(grid, footer="")) == "team name North Amira"
    assert "5100" in text_of(Document.from_model(grid, columns=["name", "salary"], footer=""))  # when it is asked for


def test_a_printed_editor_has_its_whole_text(tk_root: tk.Tk, editor: RichTextEditor) -> None:
    editor.value = [{"type": "heading", "level": 1, "runs": [{"text": "Plan"}]}, *(paragraph(f"line{number}") for number in range(120))]
    document = widget_document(editor, "Notes", footer="")
    assert text_of(document).split() == ["Plan", *(f"line{number}" for number in range(120))]
    assert len(document.layout().pages) > 1


def test_a_scrolled_canvas_prints_what_it_shows(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    canvas = tk.Canvas(tk_root, width=200, height=100, highlightthickness=0, background="white", scrollregion=(0, 0, 2000, 2000))
    canvas.pack()
    canvas.create_text(10, 20, text="near", anchor="w")
    canvas.create_text(1500, 50, text="far", anchor="w")
    canvas.create_rectangle(100, 50, 1900, 90, fill="red")
    canvas.create_line(-50, 10, 50, 10, 50, 900, 150, 900, 150, 10, 900, 10, fill="#00ff00")
    canvas.create_polygon(150, 10, 900, 10, 900, 900, fill="blue")
    tk_root.update()
    ops, width, height = printing.canvas_ops(canvas)
    assert (width, height) == (200, 100)
    assert [op.text for op in ops if isinstance(op, TextOp)] == ["near"]
    corners = [point for op in ops if isinstance(op, PathOp) for point in op.points]
    corners += [point for op in ops if isinstance(op, BoxOp) for point in ((op.x, op.y), (op.x + op.width, op.y + op.height))]
    assert corners and all(-1 <= x <= 201 and -1 <= y <= 101 for x, y in corners)
    lines = [op.points for op in ops if isinstance(op, PathOp) and op.outline == "#00ff00"]
    assert lines == [[(0, 10), (50, 10), (50, 100)], [(150, 100), (150, 10), (200, 10)]]


def test_a_canvas_with_an_empty_or_a_deleted_picture_is_printed(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    canvas = tk.Canvas(tk_root, width=200, height=100)
    canvas.pack()
    canvas.create_text(10, 20, text="near", anchor="w")
    empty, deleted = tk.PhotoImage(master=tk_root), tk.PhotoImage(master=tk_root, width=9, height=9)
    canvas.create_image(5, 5, image=empty)
    tk_root.update()
    assert text_of(widget_document(canvas, footer="")) == "near"
    canvas.create_image(50, 50, image=deleted)
    del deleted
    tk_root.update()
    assert text_of(widget_document(canvas, footer="")) == "near"


def test_a_picture_and_a_text_at_the_edge_of_a_canvas_are_cut(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    canvas = tk.Canvas(tk_root, width=200, height=100, highlightthickness=0)
    canvas.pack()
    shown = tk.PhotoImage(master=tk_root, width=60, height=40)
    shown.put("red", to=(0, 0, 60, 40))
    canvas.create_image(180, -10, image=shown, anchor="nw")
    canvas.create_text(100, 50, text="word " * 60, anchor="w")
    tk_root.update()
    ops, _width, _height = printing.canvas_ops(canvas)
    picture = next(op for op in ops if isinstance(op, ImageOp))
    assert (picture.x, picture.y, picture.width, picture.height, picture.image.width, picture.image.height) == (180, 0, 20, 30, 20, 30)
    words = [op for op in ops if isinstance(op, TextOp)]
    assert words[0].text.startswith("word") and max(op.x + op.width for op in words) <= 200


# -- the print dialog ------------------------------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "linux", reason="needs the programs of CUPS")
def test_cancel_stops_the_job_that_is_being_sent(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def program(name: str, body: str) -> None:
        (tmp_path / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (tmp_path / name).chmod(0o755)

    os.mkfifo(tmp_path / "gate")
    program("lp", f"echo $$ > '{tmp_path}/started'\nread line < '{tmp_path}/gate'\necho taken > '{tmp_path}/taken'\necho 'request id is Office-1 (1 file(s))'")
    program("lpstat", "case \"$1\" in -e) echo Office;; *) echo 'printer Office is idle.';; esac")
    monkeypatch.setenv("PATH", str(tmp_path))  # no real printer can be reached
    started = tmp_path / "started"

    def drive() -> None:
        window = next((child for child in tk_root.winfo_children() if isinstance(child, printing._PrintWindow)), None)
        if window is None or not window.printers:
            tk_root.after(20, drive)
        elif not window.sender.running:
            window.accept()
            tk_root.after(20, drive)
        elif not started.exists() or not started.read_text():
            tk_root.after(20, drive)
        else:
            window.dismiss()

    tk_root.after(20, drive)
    assert PrintDialog(tk_root, Document(footer="").paragraph("x")).execute() is None
    process = Path("/proc", started.read_text().strip())
    for _turn in range(500):  # the worker ends the program; ten seconds at most
        if not process.exists():
            break
        tk_root.update()
        tk_root.after(20)
    alive = process.exists()
    if alive:  # let it go on, as the queue of a printer would
        (tmp_path / "gate").write_text("go\n", encoding="utf-8")
    assert not alive, "lp went on after the dialog said that nothing was printed"
    assert not (tmp_path / "taken").exists()


# -- hostile Markdown and HTML ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("source", ["[" * 10_000 + "a" + "](b)" * 10_000, "![" * 10_000 + "a" + "](b)" * 10_000], ids=["links", "pictures"])
def test_markdown_nested_without_end_is_text(source: str) -> None:
    assert rich_format.from_markdown(source)


@pytest.mark.parametrize("name, make", [
    ("fence", "read('```' + ' ' * 20_000 + '`')"),
    ("heading", "read('# a' + ' ' * 200_000 + 'b')"),
    ("address", "read('[a](' + ' ' * 100_000 + 'x')"),
    ("escaped backticks", "read('\\\\`' * 700_000)"),
    ("stars", "read('*a ' * 150_000 + 'b_ ' * 150_000)"),
    ("colour", "html('<p style=\"color: rgb(1' + ' ' * 5000 + '2' + ' ' * 5000 + '3' + ' ' * 5000 + 'x\">a</p>')"),
    ("hashes", "write([{'type': 'heading', 'level': 1, 'runs': [{'text': '#' * 400_000 + 'c'}]}])"),
])
def test_the_time_grows_with_the_length_of_the_text(name: str, make: str) -> None:
    within_patience(f"from tkraft.rich_format import from_html as html, from_markdown as read, to_markdown as write\n{make}")


@pytest.mark.parametrize("source, text", [
    ("# a #", "a"), ("# #", ""), ("#", ""), ("## a \\#", "a #"), ("# a#", "a#"), ("#\ta ##  ", "a"), ("# a # b", "a # b"), ("#a", None), ("####### a", None),
])
def test_the_end_of_a_heading(source: str, text: str | None) -> None:
    found = rich_format.from_markdown(source)
    assert ("".join(run["text"] for run in found[0]["runs"]) if found[0]["type"] == "heading" else None) == text


# -- what a round trip keeps -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("family", ["Serif", "Monospace", "Sans-Serif", "system-ui"])
def test_html_keeps_a_font_with_a_general_name(family: str) -> None:
    document = rich_format.clean([paragraph("a", family=family)])
    assert rich_format.from_html(rich_format.to_html(document)) == document
    assert rich_format.from_html(f'<p><span style="font-family: {family}">a</span></p>') == [paragraph("a")]  # not the name of a font


@pytest.mark.parametrize("language", ["C\\#", "x&amp;y", "a\\\\b", "c++"])
def test_markdown_keeps_the_language_of_code(language: str) -> None:
    document = rich_format.clean([{"type": "code", "language": language, "runs": [{"text": "x"}]}])
    assert rich_format.from_markdown(rich_format.to_markdown(document)) == document


@pytest.mark.parametrize("text", ["\xa0-", "\u2028- ", "a\n\xa0---", "\u3000-|-", "- a", "---"])
def test_markdown_adds_no_backslash_before_a_wide_space(text: str) -> None:
    document = rich_format.clean([paragraph(text)])
    assert rich_format.from_markdown(rich_format.to_markdown(document)) == document


def test_the_document_that_was_set_comes_back(editor: RichTextEditor) -> None:
    document = rich_format.from_html("<p>a<b><br>b</b></p><p><i><br>c</i></p>")
    editor.value = document
    assert editor.value == document
    calls: list[int] = []
    editor.watch(lambda: calls.append(1))
    editor.value = document
    assert not calls  # nothing has changed


# -- the clipboard ---------------------------------------------------------------------------------------------------


def copied(editor: RichTextEditor, end: str = "end-1c") -> list[dict[str, Any]]:
    editor.text.tag_add("sel", "1.0", end)
    assert editor.copy()
    editor.value = None
    editor.paste()
    return editor.value


@pytest.mark.parametrize("below", [{"type": "image", "src": "cat.png"}, {"type": "rule"}])
def test_a_copied_line_does_not_take_the_picture_below_it(editor: RichTextEditor, below: dict[str, Any]) -> None:
    editor.value = [paragraph("a"), below]
    assert [block["type"] for block in copied(editor, "2.0")] == ["paragraph", "paragraph"]
    assert editor.clipboard_get() == "a\n"


@pytest.mark.parametrize("last", [
    {"type": "bullet", "level": 1, "align": "left", "runs": []}, {"type": "heading", "level": 2, "align": "left", "runs": []}, paragraph("b\n"),
    {"type": "code", "level": 0, "align": "left", "runs": [{"text": "x\n"}], "language": "c"},
], ids=["bullet", "heading", "line break", "code"])
def test_an_empty_last_line_is_pasted_as_it_was(editor: RichTextEditor, last: dict[str, Any]) -> None:
    editor.value = [paragraph("a"), last]
    assert copied(editor) == [paragraph("a"), last]


def test_a_nested_clipboard_is_pasted_as_text(editor: RichTextEditor) -> None:
    editor.clipboard_clear()
    editor.clipboard_append("plain")
    editor.clipboard_append("[" * 200_000, type="application/x-tkraft-richtext")
    assert editor.paste()
    assert editor.plain_text == "plain"


# -- callbacks -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("act", [
    lambda editor: editor._enter(), lambda editor: editor._break_line(), lambda editor: editor.paste(), lambda editor: editor.cut(),
    lambda editor: editor._tab(), lambda editor: editor.insert_rule(), lambda editor: editor.set_link("https://www.python.org", "Python"),
], ids=["enter", "line break", "paste", "cut", "tab", "rule", "link"])
def test_on_change_may_close_the_editor(editor: RichTextEditor, act: Callable[[RichTextEditor], Any]) -> None:
    editor.value = [paragraph("hello")]
    editor.clipboard_clear()
    editor.clipboard_append("x")
    editor.text.tag_add("sel", "1.0", "1.2")
    editor.on_change = lambda _document: editor.destroy()
    act(editor)
    assert not editor.tk.call("winfo", "exists", str(editor))


# -- JPEG pictures ---------------------------------------------------------------------------------------------------


def photo(turned: int = 0) -> bytes:
    from PIL import Image

    made = Image.new("RGB", (64, 32), "white")
    made.paste((200, 0, 0), (0, 0, 16, 16))  # red in the corner at the upper left
    facts = Image.Exif()
    if turned:
        facts[0x112] = turned
    buffer = io.BytesIO()
    made.save(buffer, "JPEG", quality=95, exif=facts)
    return buffer.getvalue()


def test_a_jpeg_that_ends_before_its_pixels_is_refused() -> None:
    pytest.importorskip("PIL")
    data = photo()
    with pytest.raises(pdf.PdfError, match="damaged"):
        pdf.Image(data[: data.index(b"\xff\xda")])


@pytest.mark.parametrize("turned", range(1, 9))
def test_a_photo_stands_upright(tk_root: tk.Tk, turned: int) -> None:
    pytest.importorskip("PIL")
    from PIL import Image, ImageOps

    data = photo(turned)
    right = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    picture = pdf.Image(data)
    assert (picture.width, picture.height) == right.size
    book = pdf.Pdf()
    page = book.add_page((100, 100))
    page.image(0, 0, picture.width, picture.height, picture)
    a, b, c, d, e, f = map(float, page._out[-1].split()[1:7])
    x, y = a / 8 + c * 3 / 4 + e, 100 - (b / 8 + d * 3 / 4 + f)  # the middle of the red corner, from the top left of the page
    assert right.convert("RGB").getpixel((int(x), int(y)))[1] < 90
    shown = printing._Picture(tk_root, data)
    assert (shown.width, shown.height) == right.size
