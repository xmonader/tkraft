"""The hex viewer example: opening files, searching text and bytes, row widths and errors."""

import runpy
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
EXAMPLE = EXAMPLES / "hex_viewer.py"
DATA = bytes(range(256)) + b"Hello\x00worldHello"


@pytest.fixture
def program() -> dict[str, Any]:
    return runpy.run_path(str(EXAMPLE), run_name="example")


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


@pytest.fixture
def binary(tmp_path: Path) -> Path:
    path = tmp_path / "sample.bin"
    path.write_bytes(DATA)
    return path


@pytest.fixture
def viewer(tk_root: tk.Tk, binary: Path, errors: list[Any]) -> Any:
    program = runpy.run_path(str(EXAMPLE), run_name="example")
    app = program["HexViewer"](tk_root, binary)
    tk_root.deiconify()
    tk_root.update()
    return app


def test_the_file_is_shown_read_only_with_its_size_and_caret(viewer: Any, binary: Path, tk_root: tk.Tk, errors: list[Any]) -> None:
    assert viewer.path == binary and viewer.editor.read_only and viewer.editor.length == len(DATA)
    assert viewer.editor.read(250, 10) == DATA[250:260]
    assert str(viewer.where.text) == str(binary) and "sample.bin" in viewer.app.title
    assert str(viewer.size_panel.text) == "272 bytes (0x110)"
    assert str(viewer.caret_panel.text) == "Offset 0x00000000"
    viewer.editor.goto(0x41)
    tk_root.update()
    assert str(viewer.caret_panel.text) == "Offset 0x00000041"
    assert viewer.editor.insert_mode is False and not viewer.editor.modified
    assert errors == []


def test_text_and_hex_searches_find_the_next_place_and_wrap(viewer: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    viewer.needle.value = "Hello"
    assert viewer.find_next() == 256 and "0x00000100 (256)" in str(viewer.message.cget("text"))
    assert viewer.editor.selection == (256, 261) and "5 selected" in str(viewer.caret_panel.text)
    assert viewer.find_next() == 267 and "0x0000010B (267)" in str(viewer.message.cget("text"))
    assert viewer.find_next() == 256, "after the last one it starts again at the top"

    viewer.needle.value = "nowhere"
    assert viewer.find_next() is None and str(viewer.message.cget("text")) == "Not found: nowhere"
    assert viewer.editor.selection == (256, 261), "a search that finds nothing moves nothing"
    assert not viewer.needle.invalid

    viewer.hex_box.toggle()
    viewer.needle.value = "48 65 6c 6c 6f"
    assert viewer.find_next() == 267
    viewer.needle.value = "0x48 0x65 0x6c 0x6c 0x6f"
    assert viewer.find_next() == 256
    assert not viewer.needle.invalid
    assert errors == []


def test_bad_search_text_says_why_and_does_not_move(viewer: Any, program: dict[str, Any], tk_root: tk.Tk) -> None:
    parse = program["parse_search"]
    assert parse("Hello", False) == b"Hello" and parse(" 48 65 ", True) == b"He" and parse("0x48 0x65", True) == b"He"
    for text, pattern in (("", "Type something"), ("   ", "Type something"), ("4", "even number"), ("4g", "0-9 and a-f"), ("0x", "0-9 and a-f")):
        with pytest.raises(ValueError, match=pattern):
            parse(text, True)
    with pytest.raises(ValueError, match="Type something"):
        parse(" ", False)

    viewer.hex_box.toggle()
    for text, pattern in (("", "Type something"), ("4", "even number"), ("zz", "0-9 and a-f")):
        viewer.needle.value = text
        assert viewer.find_next() is None and pattern in str(viewer.message.cget("text")) and viewer.needle.invalid
    viewer.needle.value = "00 01 02"
    viewer.editor.clear_selection()
    viewer.editor.goto(0)
    assert viewer.find_next() == 0 and not viewer.needle.invalid and "0x00000000" in str(viewer.message.cget("text"))


def test_the_row_width_changes_by_the_buttons_and_refuses_other_numbers(viewer: Any, tk_root: tk.Tk) -> None:
    assert viewer.editor.bytes_per_row == 16
    viewer.row_group.value = "8"
    tk_root.update()
    assert viewer.editor.bytes_per_row == 8
    viewer.row_group.value = "32"
    tk_root.update()
    assert viewer.editor.bytes_per_row == 32
    assert viewer.set_row_width(7) is False and viewer.editor.bytes_per_row == 32
    assert viewer.set_row_width(16) is True and viewer.editor.bytes_per_row == 16


def test_opening_another_file_replaces_the_first_and_a_bad_file_keeps_it(viewer: Any, tmp_path: Path, tk_root: tk.Tk, errors: list[Any]) -> None:
    first = viewer.file
    second = tmp_path / "other.bin"
    second.write_bytes(b"ABC")
    assert viewer.open_file(second)
    tk_root.update()
    assert viewer.path == second and first.closed and viewer.editor.length == 3 and viewer.editor.read(0, 3) == b"ABC"
    assert str(viewer.size_panel.text) == "3 bytes (0x3)" and "other.bin" in viewer.app.title
    assert "0x00000000" in str(viewer.caret_panel.text)

    handle, path = viewer.file, viewer.path
    assert viewer.open_file(tmp_path / "missing.bin") is False
    assert viewer.toast.history[-1][1] == "error" and "missing.bin" in viewer.toast.history[-1][2]
    assert viewer.path == path and viewer.file is handle and not handle.closed and viewer.editor.read(0, 3) == b"ABC"

    assert viewer.open_file(tmp_path) is False and viewer.path == path and viewer.editor.read(0, 3) == b"ABC"

    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    assert viewer.open_file(empty) and viewer.editor.length == 0 and str(viewer.size_panel.text) == "0 bytes (0x0)"
    viewer.needle.value = "A"
    assert viewer.find_next() is None
    assert errors == []


def test_searching_before_a_file_is_open_asks_for_one(viewer: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    program = runpy.run_path(str(EXAMPLE), run_name="example")
    empty_root = tk.Toplevel(tk_root)
    app = program["HexViewer"](empty_root)
    empty_root.update()
    app.needle.value = "x"
    assert app.find_next() is None and "Open a file first" in str(app.message.cget("text"))
    app.open_file(Path(__file__))
    assert app.path == Path(__file__) and app.find_next() is not None
    empty_root.destroy()
    tk_root.update()
    assert errors == []


def test_the_main_window_opens_its_own_source(run_example, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["hex_viewer.py"])

    def use(root: tk.Tk) -> None:
        viewer = root.viewer
        assert viewer.path == EXAMPLE.resolve() and viewer.editor.length == EXAMPLE.stat().st_size and viewer.editor.read_only

    run_example("hex_viewer", use)
