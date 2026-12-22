"""The rich text editor's document, printed."""

from __future__ import annotations

import base64
import re
import struct
import tkinter as tk
import zlib
from pathlib import Path
from typing import Any

from tkraft import rich_format
from tkraft.print_layout import Document, ImageOp
from tkraft.richtext import RichTextEditor


def streams(data: bytes) -> bytes:
    """The unpacked page contents of a PDF."""
    out = b""
    for body in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        try:
            out += zlib.decompress(body)
        except zlib.error:
            continue
    return out


def paint_png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    rows = zlib.compress((b"\0" + b"\xff\0\0" * width) * height)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", rows) + chunk(b"IEND", b"")


def test_every_format_of_the_editor_reaches_the_page(tk_root: tk.Tk) -> None:
    editor = RichTextEditor(tk_root, [{"type": "paragraph", "runs": [
        {"text": "plain "}, {"text": "red", "color": "#ff0000"}, {"text": "marked", "highlight": "#00ff00"}, {"text": "big", "size": 31}]}])
    plain = streams(Document.from_blocks([{"type": "paragraph", "runs": [{"text": "plain redmarkedbig"}]}]).to_bytes())
    page = streams(Document.from_blocks(editor.blocks()).to_bytes())
    for mark in (rb"\b1 0 0 rg", rb"\b0 1 0 rg", rb"\b31(\.0+)? Tf"):
        assert re.search(mark, page) and not re.search(mark, plain), mark


def test_every_kind_of_block_prints(tk_root: tk.Tk) -> None:
    text = "# Title\n\nWords\n\n1. one\n2. two\n\n- dot\n\n- [x] done\n- [ ] open\n\n> said\n\n```python\nx = 1\n```\n\n---\n\nend\n"
    editor = RichTextEditor(tk_root, rich_format.from_markdown(text))
    kinds = {block["type"] for block in editor.blocks()}
    assert kinds >= {"heading", "paragraph", "number", "bullet", "check", "quote", "code", "rule"}
    assert Document.from_blocks(editor.blocks()).to_bytes().startswith(b"%PDF")


def test_pictures_of_the_editor_print_and_a_missing_one_shows_its_description(tmp_path: Path) -> None:
    dot = paint_png(4, 2)
    (tmp_path / "dot.png").write_bytes(dot)
    inline = "data:image/png;base64," + base64.b64encode(dot).decode()

    def pictures(*blocks: dict[str, Any]) -> tuple[bytes, list[tuple[float, float]]]:
        document = Document.from_blocks([{"type": "image", **block} for block in blocks], base_dir=str(tmp_path))
        return document.to_bytes(), [(op.width, op.height) for page in document.layout().pages for op in page if isinstance(op, ImageOp)]

    data, sizes = pictures({"src": inline}, {"src": "dot.png", "width": 100})
    assert sizes == [(3, 1.5), (75, 37.5)] and b"/Subtype /Image" in data
    for source in ("gone.png", "https://example.org/a.png", "data:image/png;base64,@@@"):
        data, sizes = pictures({"src": source, "alt": "A red dot"})
        assert sizes == [] and b"(A red dot)" in streams(data)
