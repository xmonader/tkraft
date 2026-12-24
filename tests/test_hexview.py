"""HexEditor: the layout, the caret and selection, editing with undo, find, copy, big files and the three styles."""

from __future__ import annotations

import io
import tkinter as tk
from typing import Any

import pytest

from tkraft import look, theme
from tkraft.hexview import HexEditor

STYLES = ("win95", "beos")
SAMPLE = bytes(range(256))


def make(root: tk.Tk, data: Any = SAMPLE, **options: Any) -> HexEditor:
    root.deiconify()
    editor = HexEditor(root, data, **options)
    editor.pack(fill="both", expand=True)
    root.update()
    editor.focus_force()
    root.update()
    return editor


def key(editor: HexEditor, sequence: str) -> None:
    editor.view.event_generate(sequence, when="now")
    editor.update()


def typed(editor: HexEditor, text: str) -> None:
    for char in text:
        keysym = {" ": "space", "!": "exclam"}.get(char, char)
        key(editor, f"<KeyPress-{keysym}>")


def drawn(editor: HexEditor, tag: str) -> list[str]:
    """What the items with ``tag`` say, in reading order."""
    view = editor.view
    items = sorted(view.find_withtag(tag), key=lambda item: (view.coords(item)[1], view.coords(item)[0]))
    return [view.itemcget(item, "text") for item in items]


def centre(editor: HexEditor, offset: int, side: str) -> tuple[int, int]:
    left, top, right, bottom = editor.cell_box(offset, side)
    return (left + right) // 2, (top + bottom) // 2


def click(editor: HexEditor, offset: int, side: str = "hex", state: int = 0) -> None:
    x, y = centre(editor, offset, side)
    editor.view.event_generate("<ButtonPress-1>", x=x, y=y, state=state, when="now")
    editor.view.event_generate("<ButtonRelease-1>", x=x, y=y, when="now")
    editor.update()


class Sparse(io.RawIOBase):
    """A file of ``length`` bytes that are never held in memory; it counts what is read."""

    def __init__(self, length: int) -> None:
        self.length, self.at, self.taken = length, 0, 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = 0) -> int:
        self.at = offset + (0, self.at, self.length)[whence]
        return self.at

    def read(self, count: int = -1) -> bytes:
        count = max(0, min(count, self.length - self.at))
        self.at += count
        self.taken += count
        return bytes(count)


# -- layout -------------------------------------------------------------------------------------------


def test_default_state(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"Hello\x00\xffworld!!!ABCD")
    assert (editor.length, editor.caret, editor.side, editor.selection) == (19, 0, "hex", None)
    assert not editor.modified and not editor.insert_mode and not editor.read_only and editor.bytes_per_row == 16
    assert drawn(editor, "offset") == ["00000000", "00000010"]
    assert drawn(editor, "hex")[0] == "48 65 6C 6C 6F 00 FF 77  6F 72 6C 64 21 21 21 41"
    assert drawn(editor, "ascii") == ["Hello..world!!!A", "BCD"]


def test_bytes_per_row_is_configurable(tk_root: tk.Tk) -> None:
    editor = make(tk_root, SAMPLE, bytes_per_row=4)
    assert drawn(editor, "offset")[:3] == ["00000000", "00000004", "00000008"]
    assert drawn(editor, "hex")[1] == "04 05 06 07"
    editor.bytes_per_row = 8
    editor.update()
    assert drawn(editor, "hex")[1] == "08 09 0A 0B 0C 0D 0E 0F"


def test_only_visible_rows_are_drawn_and_read(tk_root: tk.Tk) -> None:
    source = Sparse(100 * 1024 * 1024)
    editor = make(tk_root, source, rows=10)
    assert len(drawn(editor, "offset")) <= 12 and source.taken <= 256 * 1024
    editor.goto(100 * 1024 * 1024 - 1)
    editor.update()
    assert drawn(editor, "offset")[-1] == "063FFFF0" and source.taken <= 512 * 1024


def test_the_scrollbar_and_the_wheel_scroll(tk_root: tk.Tk) -> None:
    editor = make(tk_root, bytes(16 * 100), rows=8)
    editor.yview("moveto", "0.5")
    editor.update()
    assert drawn(editor, "offset")[0] == "00000320"
    editor.yview("scroll", "1", "units")
    editor.update()
    assert drawn(editor, "offset")[0] == "00000330"
    key(editor, "<Button-5>")
    assert drawn(editor, "offset")[0] == "00000360"
    assert editor.vbar.winfo_ismapped()


# -- caret, selection ---------------------------------------------------------------------------------


def test_the_keyboard_moves_the_caret(tk_root: tk.Tk) -> None:
    editor = make(tk_root, bytes(1000), rows=8)
    steps = [("<Right>", 1), ("<Down>", 17), ("<Left>", 16), ("<Up>", 0), ("<Left>", 0), ("<End>", 15), ("<Home>", 0),
             ("<Control-End>", 999), ("<Right>", 999), ("<Down>", 999), ("<Control-Home>", 0)]
    for sequence, expected in steps:
        key(editor, sequence)
        assert editor.caret == expected, sequence
    key(editor, "<Next>")
    page = editor.caret
    assert page > 0 and page % 16 == 0
    key(editor, "<Prior>")
    assert editor.caret == 0


def test_tab_switches_side(tk_root: tk.Tk) -> None:
    editor = make(tk_root)
    key(editor, "<Tab>")
    assert editor.side == "text" and tk_root.focus_get() is editor.view
    key(editor, "<Tab>")
    assert editor.side == "hex"


def test_shift_selects_and_both_sides_show_it(tk_root: tk.Tk) -> None:
    editor = make(tk_root)
    key(editor, "<Shift-Right>")
    key(editor, "<Shift-Down>")
    assert editor.selection == (0, 18) and editor.selected_bytes() == SAMPLE[:18]
    boxes = editor.view.find_withtag("selection")
    for side in ("hex", "text"):
        for offset in (0, 17):
            x, y = centre(editor, offset, side)
            assert any(item in boxes for item in editor.view.find_overlapping(x, y, x, y)), (side, offset)
        x, y = centre(editor, 18, side)
        assert not any(item in boxes for item in editor.view.find_overlapping(x, y, x, y)), side
    key(editor, "<Right>")
    assert editor.selection is None and not editor.view.find_withtag("selection")
    key(editor, "<Control-a>")
    assert editor.selection == (0, 256)
    key(editor, "<Escape>")
    assert editor.selection is None


def test_the_mouse_places_the_caret_and_selects(tk_root: tk.Tk) -> None:
    editor = make(tk_root)
    click(editor, 21, "text")
    assert (editor.caret, editor.side, editor.selection) == (21, "text", None)
    click(editor, 9, "hex")
    assert (editor.caret, editor.side) == (9, "hex")
    click(editor, 12, "hex", state=1)
    assert editor.selection == (9, 13)
    x, y = centre(editor, 3, "hex")
    editor.view.event_generate("<ButtonPress-1>", x=x, y=y, when="now")
    x, y = centre(editor, 36, "hex")
    editor.view.event_generate("<B1-Motion>", x=x, y=y, state=0x100, when="now")
    editor.view.event_generate("<ButtonRelease-1>", x=x, y=y, when="now")
    assert editor.selection == (3, 37)


def test_events_tell_of_the_caret_and_the_data(tk_root: tk.Tk) -> None:
    seen: list[str] = []
    editor = make(tk_root)
    editor.bind("<<CaretMoved>>", lambda _event: seen.append("caret"), add="+")
    editor.bind("<<Changed>>", lambda _event: seen.append("data"), add="+")
    editor.on_change = lambda changed: seen.append(f"callback {changed.modified}")
    key(editor, "<Right>")
    assert seen == ["caret"]
    seen.clear()
    typed(editor, "f")
    assert seen.count("data") == 1 and "callback True" in seen
    seen.clear()
    key(editor, "<Left>")
    key(editor, "<Left>")  # already at the start: nothing moved
    assert seen == ["caret"]


# -- editing ------------------------------------------------------------------------------------------


def test_hex_digits_overwrite_a_nibble_at_a_time(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"\x12\x34")
    typed(editor, "A")
    assert editor.value == b"\xa2\x34" and editor.caret == 0
    typed(editor, "b")
    assert editor.value == b"\xab\x34" and editor.caret == 1 and editor.modified
    typed(editor, "g")  # not a hex digit
    assert editor.value == b"\xab\x34"
    typed(editor, "cdef")  # the end: overwriting never grows the data
    assert editor.value == b"\xab\xef" and editor.length == 2


def test_characters_overwrite_on_the_text_side(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"hello")
    key(editor, "<Tab>")
    typed(editor, "J !")
    assert editor.value == b"J !lo" and editor.caret == 3


def test_changed_bytes_are_marked(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"abcdef")
    key(editor, "<Tab>")
    key(editor, "<Right>")
    typed(editor, "X")
    assert drawn(editor, "changed") == ["58", "X"]
    assert editor.is_changed(1) and not editor.is_changed(0)
    typed(editor, "c")  # the same byte as before is no change
    assert not editor.is_changed(2)
    editor.mark_saved()
    editor.update()
    assert not editor.modified and drawn(editor, "changed") == []


def test_undo_and_redo(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"\x00\x00\x00")
    typed(editor, "1234")
    assert editor.value == b"\x12\x34\x00"
    key(editor, "<Control-z>")
    assert editor.value == b"\x12\x00\x00" and editor.caret == 1, "two digits are one step"
    key(editor, "<Control-z>")
    assert editor.value == bytes(3) and not editor.modified and not editor.is_changed(0)
    key(editor, "<Control-y>")
    assert editor.value == b"\x12\x00\x00" and editor.modified
    key(editor, "<Control-Z>")
    assert editor.value == b"\x12\x34\x00" and not editor.can_redo
    editor.mark_saved()
    editor.undo()
    assert editor.modified and editor.is_changed(1), "undone past the save"


def test_insert_mode(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"\x11\x22")
    key(editor, "<Insert>")
    assert editor.insert_mode
    typed(editor, "ab")
    assert editor.value == b"\xab\x11\x22" and editor.caret == 1
    editor.undo()
    assert editor.value == b"\x11\x22"
    editor.redo()
    assert editor.value == b"\xab\x11\x22", "redo of the merged step puts the whole byte back"
    key(editor, "<Control-End>")
    assert editor.caret == 3, "the place after the last byte"
    typed(editor, "7")
    assert editor.value == b"\xab\x11\x22\x70"


def test_delete_and_backspace_need_insert_mode(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"abcdef")
    key(editor, "<Delete>")
    assert editor.value == b"abcdef"
    key(editor, "<Right>")
    key(editor, "<BackSpace>")
    assert editor.value == b"abcdef" and editor.caret == 0
    editor.insert_mode = True
    key(editor, "<Delete>")
    assert editor.value == b"bcdef"
    editor.select(1, 3)
    key(editor, "<Delete>")
    assert editor.value == b"bef" and editor.caret == 1 and editor.selection is None
    key(editor, "<BackSpace>")
    assert editor.value == b"ef" and editor.caret == 0
    editor.undo()
    editor.undo()
    editor.undo()
    assert editor.value == b"abcdef" and not editor.modified


def test_program_edits_and_many_pieces(tk_root: tk.Tk) -> None:
    editor = make(tk_root, bytes(64))
    model = bytearray(64)
    for step in range(60):
        offset = (step * 37) % len(model)
        if step % 3 == 0:
            offset = min(offset, len(model) - 2)
            editor.write_bytes(offset, b"\x01\x02")
            model[offset:offset + 2] = b"\x01\x02"
        elif step % 3 == 1:
            editor.insert_bytes(offset, b"zz")
            model[offset:offset] = b"zz"
        else:
            editor.delete_bytes(offset, min(3, len(model) - offset))
            del model[offset:offset + 3]
    assert editor.value == bytes(model) and editor.read(5, 20) == bytes(model[5:25])
    while editor.can_undo:
        editor.undo()
    assert editor.value == bytes(64) and not editor.modified


def test_read_only(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"abc", read_only=True)
    for sequence in ("<KeyPress-1>", "<KeyPress-2>", "<Delete>", "<BackSpace>", "<Insert>", "<Control-z>"):
        key(editor, sequence)
    key(editor, "<Right>")
    assert editor.value == b"abc" and editor.caret >= 1 and not editor.insert_mode
    editor.write_bytes(0, b"z")  # the program may still change it
    key(editor, "<Control-z>")
    assert editor.value == b"zbc"


def test_disabled_ignores_mouse_and_keys(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"abcdef")
    editor.configure(state="disabled")
    editor.update()
    assert editor.cget("state") == "disabled" and int(editor.view.cget("takefocus")) == 0
    key(editor, "<Right>")
    typed(editor, "1")
    click(editor, 3)
    assert (editor.value, editor.caret) == (b"abcdef", 0)
    colours = {editor.view.itemcget(item, "fill") for item in editor.view.find_withtag("hex")}
    assert colours == {look.colours(editor)["text_disabled"]}
    editor.set_enabled(True)
    click(editor, 3)
    assert editor.caret == 3


# -- go to, find, copy --------------------------------------------------------------------------------


def test_goto(tk_root: tk.Tk) -> None:
    editor = make(tk_root, bytes(16 * 500), rows=8)
    editor.goto(16 * 300 + 2)
    editor.update()
    assert editor.caret == 4802 and "000012C0" in drawn(editor, "offset")
    for bad in (-1, 8000, 1.5, "3", True):
        with pytest.raises(ValueError, match="offset"):
            editor.goto(bad)


def test_find_both_ways(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"one two one two")
    assert editor.find("one") == 0 and editor.selection == (0, 3)
    assert editor.find("one") == 8 and editor.caret == 10
    assert editor.find("one") == 0, "round to the start"
    assert editor.find("one", wrap=False, backwards=True) is None and editor.selection == (0, 3)
    assert editor.find("one", backwards=True) == 8
    assert editor.find(b"two", backwards=True) == 4
    assert editor.find(b"\xff") is None
    for bad in ("", b""):
        with pytest.raises(ValueError, match="find"):
            editor.find(bad)
    with pytest.raises(TypeError, match="find"):
        editor.find(12)  # type: ignore[arg-type]


def test_find_across_blocks_and_edits(tk_root: tk.Tk) -> None:
    data = bytearray(3 * 1024 * 1024)
    data[(1 << 20) - 2 : (1 << 20) + 3] = b"MAGIC"
    editor = make(tk_root, io.BytesIO(bytes(data)))
    assert editor.find(b"MAGIC") == (1 << 20) - 2
    editor.goto(len(data) - 1)
    assert editor.find(b"MAGIC", backwards=True) == (1 << 20) - 2
    editor.write_bytes(2_000_000, b"NEW")
    assert editor.find(b"NEW") == 2_000_000


def test_copy_as_hex_or_text(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"Hi\x00\n")
    editor.select(0, 4)
    key(editor, "<Control-c>")
    assert tk_root.clipboard_get() == "48 69 00 0A"
    key(editor, "<Tab>")
    key(editor, "<Control-c>")
    assert tk_root.clipboard_get() == "Hi.\n"
    assert editor.copy(as_text=False) and tk_root.clipboard_get() == "48 69 00 0A"
    editor.clear_selection()
    assert editor.copy(as_text=False) and tk_root.clipboard_get() == "0A", "without a selection, the byte at the caret"


def test_a_huge_copy_is_refused(tk_root: tk.Tk) -> None:
    editor = make(tk_root, Sparse(50 * 1024 * 1024))
    editor.select(0, editor.length)
    with pytest.raises(ValueError, match="copy"):
        editor.copy()


# -- sources ------------------------------------------------------------------------------------------


def test_a_file_is_read_and_saved_and_left_alone(tk_root: tk.Tk, tmp_path: Any) -> None:
    path = tmp_path / "in.bin"
    path.write_bytes(SAMPLE * 1000)
    with open(path, "r+b") as handle:
        editor = make(tk_root, handle)
        editor.write_bytes(70000, b"!!")
        out = io.BytesIO()
        editor.save(out)
        expected = bytearray(SAMPLE * 1000)
        expected[70000:70002] = b"!!"
        assert out.getvalue() == bytes(expected)
        with open(path, "r+b") as again, pytest.raises(ValueError, match="same file"):
            editor.save(again)
    assert path.read_bytes() == SAMPLE * 1000


def test_a_bytearray_is_copied(tk_root: tk.Tk) -> None:
    data = bytearray(b"abc")
    editor = make(tk_root, data)
    editor.write_bytes(0, b"z")
    data.clear()
    assert editor.value == b"zbc"


def test_set_data_starts_again(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"abc")
    editor.write_bytes(0, b"z")
    editor.goto(2)
    editor.value = b"other"
    editor.update()
    assert (editor.value, editor.caret, editor.modified, editor.can_undo) == (b"other", 0, False, False)
    assert drawn(editor, "ascii") == ["other"]


def test_empty_data(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"")
    for sequence in ("<Right>", "<Down>", "<Control-End>", "<Delete>", "<BackSpace>", "<Control-a>", "<Control-c>"):
        key(editor, sequence)
    typed(editor, "12")
    assert (editor.value, editor.caret, editor.selection) == (b"", 0, None) and editor.find(b"x") is None
    editor.insert_mode = True
    typed(editor, "12")
    assert editor.value == b"\x12"


def test_bad_arguments(tk_root: tk.Tk) -> None:
    for data in ("text", 5, io.StringIO("x")):
        with pytest.raises(TypeError, match="data"):
            HexEditor(tk_root, data)  # type: ignore[arg-type]
    for name, value in (("bytes_per_row", 0), ("bytes_per_row", 65), ("rows", 0), ("state", "off")):
        with pytest.raises(ValueError, match=name):
            HexEditor(tk_root, b"", **{name: value})
    editor = make(tk_root, b"abc")
    for call in (lambda: editor.select(2, 1), lambda: editor.select(0, 4), lambda: editor.read(-1, 1),
                 lambda: editor.write_bytes(4, b"x"), lambda: editor.delete_bytes(0, -1)):
        with pytest.raises(ValueError):
            call()
    with pytest.raises(TypeError):
        editor.write_bytes(0, "x")  # type: ignore[arg-type]


# -- styles -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("style", STYLES)
def test_a_classic_style_is_a_white_box_lying_in(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    editor = make(tk_root)
    p = look.colours(tk_root)
    focus = look.style_colour(tk_root, "focus", p["accent"])
    assert editor.backing.relief == "sunken" and editor.view.cget("background") == p["surface"]

    def lines() -> set[str]:
        return {editor.backing.itemcget(item, "fill") for item in editor.backing.find_all()}

    assert focus in lines(), "the focus line"
    editor.select(1, 4)
    editor.update()
    fill, ink = look.chosen(editor, p, True)
    assert {editor.view.itemcget(item, "fill") for item in editor.view.find_withtag("selection")} == {fill}
    assert ink in {editor.view.itemcget(item, "fill") for item in editor.view.find_withtag("hex")}
    other = tk.Entry(tk_root)
    other.pack()
    other.focus_force()
    tk_root.update()
    assert focus not in lines(), "no outline at rest"
    rest, _ink = look.chosen(editor, p, False)
    assert {editor.view.itemcget(item, "fill") for item in editor.view.find_withtag("selection")} == {rest}
    before = [(editor.view.type(item), editor.view.coords(item)) for item in editor.view.find_all()]
    editor.view.event_generate("<Motion>", x=40, y=10, when="now")
    editor.update()
    assert [(editor.view.type(item), editor.view.coords(item)) for item in editor.view.find_all()] == before


def test_the_modern_style_tints_the_selection(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"style": "modern"})
    editor = make(tk_root)
    editor.select(0, 2)
    editor.update()
    p = look.colours(tk_root)
    assert {editor.view.itemcget(item, "fill") for item in editor.view.find_withtag("selection")} == {p["accent_soft"]}
    theme.get(tk_root).set_style("win95")
    tk_root.update()
    assert {editor.view.itemcget(item, "fill") for item in editor.view.find_withtag("selection")} == {look.colours(tk_root)["accent"]}


@pytest.mark.parametrize("style", STYLES)
def test_the_caret_shows_on_a_selection(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    editor = make(tk_root)
    editor.select(1, 4)
    editor.update()
    fill = look.chosen(editor, look.colours(tk_root), True)[0]
    outlines = {editor.view.itemcget(item, "outline") for item in editor.view.find_withtag("caret")}
    assert fill not in outlines


def test_alt_and_a_letter_is_left_to_the_menu(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"abc")
    key(editor, "<Alt-KeyPress-f>")
    assert editor.value == b"abc" and not editor.modified


def test_the_program_edits_keep_the_caret_on_its_byte(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"abcdef")
    editor.goto(3)
    editor.insert_bytes(0, b"xx")
    assert editor.caret == 5 and editor.read(editor.caret, 1) == b"d"
    editor.delete_bytes(0, 2)
    assert editor.caret == 3
    editor.delete_bytes(2, 3)
    assert editor.caret == 2


def test_a_file_that_shrinks_is_reported(tk_root: tk.Tk, tmp_path: Any) -> None:
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[assignment]
    path = tmp_path / "shrinks.bin"
    path.write_bytes(bytes(200_000))
    with open(path, "rb", buffering=0) as handle:
        editor = make(tk_root, handle)
        with open(path, "r+b") as other:
            other.truncate(10)
        editor.goto(199_999)
        editor.update()
        assert drawn(editor, "error") and len(errors) == 1 and isinstance(errors[0], OSError)


def test_find_backwards_across_a_chunk_edge(tk_root: tk.Tk) -> None:
    data = bytearray(3 * 1024 * 1024)
    at = len(data) - (1 << 20) - 6  # astride the first place where the search splits the data
    data[at : at + 4] = b"EDGE"
    editor = make(tk_root, data)
    editor.goto(len(data) - 1)
    assert editor.find(b"EDGE", backwards=True) == at


def test_insert_mode_from_the_start(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"ab", insert=True)
    key(editor, "<Tab>")
    typed(editor, "z")
    assert editor.value == b"zab"


# -- saving, changes made by a handler, and the caret after them ---------------------------------------


class Short(io.RawIOBase):
    """A raw file that takes at most ``most`` bytes a call, ``total`` in all, and then answers ``full``."""

    def __init__(self, most: int, total: int, full: int | None = 0) -> None:
        self.most, self.total, self.full, self.taken = most, total, full, bytearray()

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int | None:
        count = min(self.most, len(data), self.total - len(self.taken))
        self.taken += bytes(data[:count])
        return count if count else self.full


def test_save_writes_all_of_it_to_a_file_that_takes_a_part(tk_root: tk.Tk) -> None:
    data = SAMPLE * 20
    editor = make(tk_root, data)
    target = Short(1000, len(data))
    editor.save(target)
    assert bytes(target.taken) == data


@pytest.mark.parametrize("full", (0, None))
def test_save_fails_when_the_file_takes_nothing_more(tk_root: tk.Tk, full: int | None) -> None:
    editor = make(tk_root, bytes(5000))
    with pytest.raises(OSError, match="3000 of 5000"):
        editor.save(Short(1000, 3000, full))


def test_save_accepts_a_writer_that_reports_no_count(tk_root: tk.Tk) -> None:
    parts: list[bytes] = []

    class Quiet:
        def write(self, data: Any) -> None:
            parts.append(bytes(data))

    editor = make(tk_root, b"abc")
    editor.save(Quiet())  # type: ignore[arg-type]
    assert b"".join(parts) == b"abc"


def test_set_data_from_on_change_between_two_digits(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"12345678")
    calls: list[int] = []

    def replace(changed: HexEditor) -> None:
        calls.append(1)
        if len(calls) == 1:
            changed.set_data(b"WXYZ")

    editor.on_change = replace
    editor.goto(6)
    typed(editor, "ab")
    assert editor.value == b"\xb7XYZ", "the second digit starts a byte of the new data"
    editor.undo()
    assert (editor.value, editor.length, editor.modified) == (b"WXYZ", 4, False)


def test_goto_from_on_change_between_two_digits_starts_a_new_byte(tk_root: tk.Tk) -> None:
    editor = make(tk_root, bytes(4))
    editor.on_change = lambda changed: changed.goto(2) if changed.caret == 0 else None
    typed(editor, "ab")
    assert editor.value == b"\xa0\x00\xb0\x00"


@pytest.mark.parametrize("how", ("on_change", "<<Changed>>"))
@pytest.mark.parametrize(("side", "keys"), (("hex", "1"), ("hex", "12"), ("text", "1")))
@pytest.mark.parametrize("insert", (False, True))
def test_a_handler_may_destroy_the_editor_while_typing(tk_root: tk.Tk, how: str, side: str, keys: str, insert: bool) -> None:
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[assignment]
    editor = make(tk_root, b"abcd", insert=insert)
    editor.side = side
    typed(editor, keys[:-1])

    def destroy(*_args: Any) -> None:
        editor.destroy()

    if how == "on_change":
        editor.on_change = destroy
    else:
        editor.bind(how, destroy)
    editor.view.event_generate(f"<KeyPress-{keys[-1]}>", when="now")
    tk_root.update()
    assert not editor.winfo_exists() and errors == []


def test_undo_and_redo_of_an_inserted_byte_ending_in_0(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"zz", insert=True)
    typed(editor, "a0")
    editor.undo()
    editor.redo()
    assert editor.caret == 1
    typed(editor, "b1")
    assert editor.value == b"\xa0\xb1zz"


def test_redo_of_an_overwritten_byte_whose_second_digit_stays(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"\x00\x00")
    typed(editor, "a0")
    editor.undo()
    editor.redo()
    assert (editor.value, editor.caret) == (b"\xa0\x00", 1)


@pytest.mark.parametrize("insert", (False, True))
def test_a_save_between_two_digits_keeps_the_byte_whole(tk_root: tk.Tk, insert: bool) -> None:
    editor = make(tk_root, b"zz", insert=insert)
    typed(editor, "a")
    editor.mark_saved()
    half = editor.value
    typed(editor, "b")
    assert editor.value == (b"\xabzz" if insert else b"\xabz") and editor.caret == 1 and editor.modified
    editor.undo()
    assert editor.value == half and not editor.modified, "the second digit is not joined to the saved step"
    editor.redo()
    assert editor.caret == 1 and editor.modified


def test_a_keyboard_selection_in_insert_mode_ends_at_the_caret(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"abcd", insert=True)
    key(editor, "<Shift-Right>")
    assert (editor.caret, editor.selection) == (1, (0, 1))
    key(editor, "<Delete>")
    assert editor.value == b"bcd"
    editor.goto(2)
    key(editor, "<Shift-Left>")
    assert editor.selection == (1, 2)
    key(editor, "<Shift-Right>")
    assert editor.selection is None and not editor.view.find_withtag("selection")
    key(editor, "<Shift-Right>")
    assert editor.selection == (2, 3)
    key(editor, "<Control-Shift-End>")
    assert editor.selection == (2, 3)


def test_other_selections_in_insert_mode_keep_the_byte_at_the_caret(tk_root: tk.Tk) -> None:
    editor = make(tk_root, b"abcdef", insert=True)
    click(editor, 1)
    click(editor, 3, state=1)
    assert editor.selection == (1, 4), "the mouse chooses the bytes it is on"
    editor.select(1, 3)
    key(editor, "<Shift-Right>")
    assert editor.selection == (1, 4)
    editor.goto(1)
    key(editor, "<Shift-Right>")
    click(editor, 3, state=1)
    assert editor.selection == (1, 4)


# -- focus, dragging and the cache of a file -----------------------------------------------------------


def test_control_tab_leaves_the_control(tk_root: tk.Tk) -> None:
    editor = make(tk_root)
    other = tk.Entry(tk_root)
    other.pack()
    editor.focus_force()
    tk_root.update()
    key(editor, "<Control-Tab>")
    assert tk_root.focus_get() is other and editor.side == "hex"


def test_dragging_below_the_view_scrolls(tk_root: tk.Tk) -> None:
    editor = make(tk_root, bytes(16 * 100), rows=8)
    x, y = centre(editor, 0, "hex")
    editor.view.event_generate("<ButtonPress-1>", x=x, y=y, when="now")
    editor.view.event_generate("<B1-Motion>", x=x, y=editor.view.winfo_height() + 40, state=0x100, when="now")
    first = editor.caret
    done = tk.BooleanVar(tk_root)
    tk_root.after(400, done.set, True)
    tk_root.wait_variable(done)
    assert editor.caret >= first + 3 * 16
    editor.view.event_generate("<ButtonRelease-1>", x=x, y=y, when="now")


def test_a_file_keeps_a_limited_number_of_blocks(tk_root: tk.Tk) -> None:
    source = Sparse(100 * 64 * 1024)
    editor = make(tk_root, source)
    for number in range(40, 80):
        editor.read(number * 64 * 1024, 1)
    before = source.taken
    editor.read(79 * 64 * 1024, 1)
    assert source.taken == before, "a block read lately is kept"
    editor.read(40 * 64 * 1024, 1)
    assert source.taken == before + 64 * 1024, "an old one is dropped"


def test_save_to_an_unbuffered_file_on_a_full_disk_fails(tk_root: tk.Tk, tmp_path: Any) -> None:
    resource = pytest.importorskip("resource")  # a size limit stands in for the full disk
    editor = make(tk_root, bytes(5000))
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    with open(tmp_path / "out.bin", "wb", buffering=0) as out:
        resource.setrlimit(resource.RLIMIT_FSIZE, (3000, hard))
        try:
            with pytest.raises(OSError):
                editor.save(out)
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
