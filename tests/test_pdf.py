"""The PDF writer and the page layout. Nothing here needs a display; the tests that need ghostscript are skipped without it."""

from __future__ import annotations

import datetime
import glob
import io
import os
import re
import shutil
import struct
import subprocess
import warnings
import zlib
from pathlib import Path

import pytest

from tkraft import pdf, print_layout
from tkraft.model import TableModel
from tkraft.print_layout import BoxOp, Document, ImageOp, LinkOp, PathOp, TextOp

GS = shutil.which("gs")
needs_gs = pytest.mark.skipif(GS is None, reason="ghostscript is not installed")

# -- helpers -----------------------------------------------------------------------------------------------------


def objects(data: bytes) -> dict[int, bytes]:
    """The objects of a file, found through its cross reference table (so the table is checked too)."""
    start = int(re.search(rb"startxref\n(\d+)\n%%EOF\n$", data)[1])
    assert data[start:start + 5] == b"xref\n"
    count = int(re.match(rb"xref\n0 (\d+)\n", data[start:])[1])
    places = [int(line[:10]) for line in data[start:].split(b"\n")[3:2 + count]]
    found = {}
    for number, place in enumerate(places, 1):
        assert data[place:].startswith(b"%d 0 obj\n" % number)
        body = data[place:]
        head = body.split(b"\n", 2)[1]
        length = re.search(rb"/Length (\d+)", head)
        end = body.index(b"endobj") if not length else body.index(b"stream\n") + 7 + int(length[1])
        found[number] = body[len(b"%d 0 obj\n" % number):end]
        if length:
            assert body[end:end + 17] == b"\nendstream\nendobj"
    return found


def stream_of(body: bytes) -> bytes:
    data = body[body.index(b"stream\n") + 7:]
    return zlib.decompress(data) if b"/FlateDecode" in body.split(b"stream\n")[0] else data


def contents(book: pdf.Pdf) -> str:
    """What the pages draw."""
    found = objects(book.to_bytes())
    return "\n".join(stream_of(found[int(number)]).decode("ascii") for body in list(found.values()) for number in re.findall(rb"/Contents (\d+) 0 R", body))


def png(width: int, height: int, bits: int, colour: int, rows: list[bytes], laced: bool = False, filters: int = 0, **chunks: bytes) -> bytes:
    """A PNG from raw rows, which are filtered here with filter ``filters``."""
    pixel = max(1, bits * {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour] // 8)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">L", len(data)) + kind + data + struct.pack(">L", zlib.crc32(kind + data))

    body, above = b"", bytes(len(rows[0]))
    for row in () if laced else rows:
        out = bytearray()
        for at, byte in enumerate(row):
            left, up, corner = row[at - pixel] if at >= pixel else 0, above[at], above[at - pixel] if at >= pixel else 0
            guess = left + up - corner
            near = min((left, up, corner), key=lambda value: abs(guess - value))
            out.append((byte - (0, left, up, (left + up) // 2, near)[filters]) & 255)
        body += bytes([filters]) + out
        above = row
    if laced:
        body = b"".join(rows)  # the caller has put the passes together
    extra = b"".join(chunk(name.encode(), data) for name, data in chunks.items())
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">LLBBBBB", width, height, bits, colour, 0, 0, int(laced))) + extra
            + chunk(b"IDAT", zlib.compress(body)) + chunk(b"IEND", b""))


def plain(part: tuple[dict[str, str], bytes], size: int, pixel: int) -> bytes:
    """The samples of a picture in a PDF, without the PNG filters."""
    return pdf._unfilter(zlib.decompress(part[1]), size, pixel)


def tiny_font(folder: Path, family: str = "Tiny", chars: str = "\u0416\u0436\u4e2d", bold: bool = False, licence: int = 0) -> Path:
    """A TrueType font of our own: a box for each character, the last one made of the first."""
    def box(side: int) -> bytes:
        points = struct.pack(">hhhhh", 1, 0, 0, side, side) + struct.pack(">HH", 3, 0) + b"\x01" * 4
        return points + struct.pack(">4h", 0, side, 0, -side) + struct.pack(">4h", 0, 0, side, 0)

    composite = struct.pack(">hhhhh", -1, 0, 0, 500, 500) + struct.pack(">HHbb", 0x0002, 1, 0, 0)
    outlines = [box(400)] + [box(500 + 50 * number) for number in range(len(chars) - 1)] + [composite]
    outlines = [outline + bytes(-len(outline) % 4) for outline in outlines]
    offsets = [sum(map(len, outlines[:number])) for number in range(len(outlines) + 1)]
    codes = sorted((ord(char), glyph) for glyph, char in enumerate(chars, 1))
    count = len(codes) + 1
    segments = [*((code, code, (glyph - code) & 0xFFFF) for code, glyph in codes), (0xFFFF, 0xFFFF, 1)]
    cmap = struct.pack(">HHHHHHH", 4, 16 + 8 * count, 0, 2 * count, 0, 0, 0) + b"".join(struct.pack(">H", end) for _s, end, _d in segments) + b"\0\0"
    cmap += b"".join(struct.pack(">H", start) for start, _e, _d in segments) + b"".join(struct.pack(">H", delta) for *_r, delta in segments) + bytes(2 * count)
    names = [(1, family), (2, "Bold" if bold else "Regular"), (6, family.replace(" ", "") + ("-Bold" if bold else ""))]
    texts, records, at = b"", b"", 0
    for number, name in names:
        raw = name.encode("utf-16-be")
        records += struct.pack(">6H", 3, 1, 0x409, number, len(raw), at)
        texts += raw
        at += len(raw)
    glyphs = len(outlines)
    tables = {
        "head": struct.pack(">LLLLHHQQhhhhHHhhh", 0x10000, 0, 0, 0x5F0F3CF5, 0, 1000, 0, 0, 0, 0, 600, 600, int(bold), 8, 2, 1, 0),
        "hhea": struct.pack(">LhhhHhhhhhh4hhH", 0x10000, 800, -200, 0, 700, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, glyphs),
        "maxp": struct.pack(">LH", 0x10000, glyphs) + bytes(26), "hmtx": b"".join(struct.pack(">Hh", 600 + 10 * glyph, 0) for glyph in range(glyphs)),
        "cmap": struct.pack(">HHHHL", 0, 1, 3, 1, 12) + cmap, "loca": struct.pack(f">{len(offsets)}L", *offsets), "glyf": b"".join(outlines),
        "name": struct.pack(">HHH", 0, len(names), 6 + 12 * len(names)) + records + texts,
        "OS/2": struct.pack(">HhHHH", 4, 600, 700 if bold else 400, 5, licence) + bytes(86),
    }
    path = folder / f"{family}{'-Bold' if bold else ''}.ttf"
    path.write_bytes(pdf._font_file(tables))
    return path


def texts(document: Document, page: int = 1) -> list[TextOp]:
    return [op for op in document.layout().pages[page - 1] if isinstance(op, TextOp)]


def words(document: Document, page: int = 1) -> str:
    return " ".join(op.text for op in texts(document, page))


def render(data: bytes, folder: Path, page: int = 1, dots: int = 72) -> tuple[int, int, bytes]:
    """Ghostscript's picture of a page: width, height and RGB bytes."""
    (folder / "in.pdf").write_bytes(data)
    done = subprocess.run([GS, "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=ppmraw", f"-r{dots}", f"-dFirstPage={page}", f"-dLastPage={page}",
                           f"-sOutputFile={folder / 'out.ppm'}", str(folder / "in.pdf")], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and "rror" not in done.stdout + done.stderr, done.stdout + done.stderr
    head, body = re.match(rb"P6\s(?:#.*\n)?(\d+) (\d+)\s255\s", (raw := (folder / "out.ppm").read_bytes())), b""
    body = raw[head.end():]
    return int(head[1]), int(head[2]), body


def ink(picture: tuple[int, int, bytes], left: float, top: float, right: float, bottom: float) -> int:
    """How many pixels of an area are not white."""
    width, _height, body = picture
    rows = (body[3 * (y * width + int(left)):3 * (y * width + int(right))] for y in range(int(top), int(bottom)))
    return sum(1 for row in rows for at in range(0, len(row), 3) if row[at:at + 3] != b"\xff\xff\xff")


# -- the standard fonts ------------------------------------------------------------------------------------------

AFM = {"Helvetica": "NimbusSans-Regular", "Helvetica-Bold": "NimbusSans-Bold", "Helvetica-Oblique": "NimbusSans-Italic",
       "Helvetica-BoldOblique": "NimbusSans-BoldItalic", "Times-Roman": "NimbusRoman-Regular", "Times-Bold": "NimbusRoman-Bold",
       "Times-Italic": "NimbusRoman-Italic", "Times-BoldItalic": "NimbusRoman-BoldItalic", "Courier": "NimbusMonoPS-Regular",
       "Courier-Bold": "NimbusMonoPS-Bold", "Courier-Oblique": "NimbusMonoPS-Italic", "Courier-BoldOblique": "NimbusMonoPS-BoldItalic",
       "Symbol": "StandardSymbolsPS", "ZapfDingbats": "D050000L"}


def test_there_are_14_standard_fonts() -> None:
    assert set(pdf.STANDARD_FONTS) == set(AFM)


@pytest.mark.parametrize("name", AFM)
def test_widths_are_those_of_the_metrics_file(name: str) -> None:
    found = glob.glob(f"/usr/share/fonts/**/{AFM[name]}.afm", recursive=True)
    if not found:
        pytest.skip("the URW fonts are not installed")
    lines = re.findall(r"^C (-?\d+) ; WX (\d+) ; N (\S+)", Path(found[0]).read_text("latin-1"), re.MULTILINE)
    by_name, by_code = {glyph: int(wide) for _code, wide, glyph in lines}, {int(code): int(wide) for code, wide, _glyph in lines}
    font = pdf.STANDARD_FONTS[name]
    if name in ("Symbol", "ZapfDingbats"):
        assert all(font.widths[char] == by_code[code] for char, code in font.codes.items())
        return
    glyphs = {"A": "A", "z": "z", " ": "space", "'": "quotesingle", "`": "grave", "\u20ac": "Euro", "\u2019": "quoteright", "\u2014": "emdash", "\u0152": "OE",
              "\xe9": "eacute", "\xdf": "germandbls", "\xb5": "mu", "\xfe": "thorn", "\xbd": "onehalf", "\u2030": "perthousand", "\u2022": "bullet",
              "\xa0": "space", "\xff": "ydieresis", "@": "at", "\u0192": "florin", "\xc6": "AE", "\xd7": "multiply"}
    assert {char: font.widths[char] for char in glyphs} == {char: by_name[glyph] for char, glyph in glyphs.items()}
    assert len(font.codes) == 217  # every character of WinAnsi but the soft hyphen


def test_known_widths_without_any_file() -> None:
    assert pdf.fonts.width("Hello", "Helvetica", 1000) == 722 + 556 + 222 + 222 + 556
    assert pdf.fonts.width("Hello", "Times", 1000, bold=True) == 778 + 444 + 278 + 278 + 500
    assert pdf.fonts.width("Hello", "Courier", 10, italic=True) == 30


def test_text_is_escaped_and_encoded() -> None:
    book = pdf.Pdf()
    book.add_page().text(10, 20, "a(b)\\c \u20ac\xe9\r\n\x00", "Helvetica", 12)
    assert r"(a\050b\051\134c \200\351) Tj" in contents(book)


def test_common_family_names_are_the_standard_fonts() -> None:
    assert pdf.fonts.font("Arial", bold=True).name == "Helvetica-Bold"
    assert pdf.fonts.font("times new roman", italic=True).name == "Times-Italic"
    assert pdf.fonts.font("TkFixedFont").name == "Courier"
    assert pdf.fonts.font("Helvetica-Bold").name == "Helvetica-Bold"


def test_signs_come_from_the_symbol_fonts() -> None:
    book = pdf.FontBook([])
    assert [(font.name, text) for font, text in book.split("a \u2264 b \u2713")] == [("Helvetica", "a "), ("Symbol", "\u2264"), ("Helvetica", " b "), ("ZapfDingbats", "\u2713")]


# -- fonts of the system -------------------------------------------------------------------------------------------


def test_a_missing_character_shows_a_box_and_warns_once() -> None:
    book = pdf.FontBook([])
    with pytest.warns(pdf.FontWarning, match=r"U\+0416"):
        parts = book.split("a\u0416b")
    assert [(font.name, text) for font, text in parts] == [("Helvetica", "a"), ("ZapfDingbats", pdf.MISSING), ("Helvetica", "b")]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        book.split("\u0416")


@pytest.mark.parametrize("text", ["\ud800", "\ue000", "\U0010ffff", "\x00\x1b\u200d\ufe0f", "\t", "", "e\u0301"])
def test_strange_characters_do_not_crash(text: str) -> None:
    book = pdf.Pdf(font_book=pdf.FontBook([]))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        book.add_page().text(0, 10, text)
    objects(book.to_bytes())


def test_accents_that_stand_alone_are_joined_to_their_letter() -> None:
    assert pdf.FontBook([]).split("e\u0301")[0][1] == "\xe9"


def test_a_truetype_font_is_found_and_embedded(tmp_path: Path) -> None:
    tiny_font(tmp_path)
    fonts = pdf.FontBook([str(tmp_path)])
    book = pdf.Pdf(font_book=fonts)
    assert book.add_page().text(10, 20, "a \u0416\u4e2d", size=10) == pytest.approx((556 + 278 + 610 + 630) / 100)
    found = objects(book.to_bytes())
    everything = b"\n".join(found.values())
    assert b"/Encoding /Identity-H" in everything and b"+Tiny " in everything and b"/W [1 [610] 3 [630]]" in everything
    assert "<00010003> Tj" in contents(book)
    unicode = next(stream_of(body) for body in found.values() if b"stream" in body and b"beginbfchar" in stream_of(body))
    assert b"<0001> <0416>" in unicode and b"<0003> <4E2D>" in unicode


def test_the_subset_has_the_used_glyphs_and_their_parts_only(tmp_path: Path) -> None:
    font = pdf.TrueTypeFont(tiny_font(tmp_path))
    small = tmp_path / "small.ttf"
    small.write_bytes(font.subset([3]))  # made of glyph 1

    class Bare(pdf.TrueTypeFont):  # the subset has no names and no character table
        def __init__(self, data: bytes) -> None:
            self._data, self._places, self._long = data, pdf._tables(io.BytesIO(data)), True
            self.glyphs = struct.unpack_from(">H", self.table("maxp"), 4)[0]

    places = Bare(small.read_bytes())._outlines()
    sizes = [end - start for start, end in zip(places, places[1:])]
    assert sizes[1] and sizes[3] and not sizes[2]
    data = small.read_bytes() + bytes(-small.stat().st_size % 4)
    assert sum(struct.unpack(f">{len(data) // 4}L", data)) & 0xFFFFFFFF == 0xB1B0AFBA  # the checksum of the whole file


def test_the_bold_file_of_a_family_is_used_and_a_missing_one_is_imitated(tmp_path: Path) -> None:
    tiny_font(tmp_path, "Pair")
    tiny_font(tmp_path, "Pair", bold=True)
    tiny_font(tmp_path, "Single")
    fonts = pdf.FontBook([str(tmp_path)])
    assert fonts.font("Pair", bold=True).name == "Pair-Bold" and not fonts.font("Pair", bold=True).fake_bold
    single = fonts.font("Single", bold=True, italic=True)
    assert single.fake_bold and single.fake_italic
    book = pdf.Pdf(font_book=fonts)
    book.add_page().text(0, 10, "\u0416", "Single", bold=True, italic=True)
    assert " 2 Tr " in contents(book) and "1 0 0.21 1" in contents(book)


def test_a_font_that_may_not_be_embedded_is_left_alone(tmp_path: Path) -> None:
    tiny_font(tmp_path, "Closed", licence=2)
    fonts = pdf.FontBook([str(tmp_path)])
    with pytest.warns(pdf.FontWarning, match="Closed"):
        assert fonts.font("Closed").name == "Helvetica"


def test_a_word_with_one_missing_letter_moves_to_the_other_font_as_a_whole(tmp_path: Path) -> None:
    tiny_font(tmp_path, chars="ab\u0142")
    parts = pdf.FontBook([str(tmp_path)]).split("ab ba\u0142")
    assert [(font.family, text) for font, text in parts] == [("Helvetica", "ab "), ("Tiny", "ba\u0142")]


@pytest.mark.parametrize("damage", [b"", b"\0\1\0\0", b"ttcf\0\1\0\0\0\0\0\5", b"\0\1\0\0\0\x20" + b"\xff" * 80, b"OTTO" + bytes(60)])
def test_damaged_font_files_are_passed_over(tmp_path: Path, damage: bytes) -> None:
    (tmp_path / "bad.ttf").write_bytes(damage)
    tiny_font(tmp_path)
    assert pdf.FontBook([str(tmp_path)]).split("\u0416")[0][0].family == "Tiny"
    with pytest.raises(pdf.PdfError):
        pdf.TrueTypeFont(tmp_path / "bad.ttf")


# -- pictures ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("filters", range(5))
def test_png_alpha_is_parted_from_the_colours_under_every_filter(filters: int) -> None:
    rows = [bytes((x * 40 + y * 7 + part * 90) & 255 for x in range(5) for part in range(4)) for y in range(4)]
    image = pdf.Image(png(5, 4, 8, 6, rows, filters=filters))
    entries, data, alpha = image._parts
    assert entries["ColorSpace"] == "/DeviceRGB" and alpha is not None
    pixels = b"".join(rows)
    assert plain((entries, data), 15, 3) == b"".join(pixels[at:at + 3] for at in range(0, len(pixels), 4))
    assert plain(alpha, 5, 1) == pixels[3::4]


def test_an_opaque_png_goes_in_as_it_is() -> None:
    data = png(2, 1, 8, 2, [b"\1\2\3\4\5\6"])
    image = pdf.Image(data)
    assert image._parts[1] in data and image._parts[2] is None


def test_png_palette_with_transparency() -> None:
    image = pdf.Image(png(4, 1, 2, 3, [bytes([0b00011011])], PLTE=bytes(range(12)), tRNS=b"\x00\x80"))
    entries, _data, alpha = image._parts
    assert entries["ColorSpace"] == "[/Indexed /DeviceRGB 3 <000102030405060708090a0b>]" and alpha is not None
    assert plain(alpha, 4, 1) == b"\x00\x80\xff\xff"


def test_interlaced_png() -> None:
    size = 9
    pixels = [[(x * 3 + y * 17) & 255 for x in range(size)] for y in range(size)]
    passes = [b"\0" + bytes(row[x::across]) for x, y, across, down in pdf._LACES for row in pixels[y::down] if row[x::across]]
    image = pdf.Image(png(size, size, 8, 0, passes, laced=True))
    assert plain(image._parts[:2], size, 1) == bytes(value for row in pixels for value in row)


@pytest.mark.parametrize("data", [
    b"", b"GIF89a", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff\xd9", b"\xff\xd8", b"\xff\xd8\xff\xc0\x00\x11\x08",
    png(4, 4, 8, 2, [bytes(12)] * 4)[:-30], png(9, 9, 8, 2, [bytes(12)] * 4), png(4, 1, 8, 3, [bytes(4)]), png(60000, 60000, 8, 0, [b"\0"]),
])
def test_damaged_pictures_say_so(data: bytes) -> None:
    with pytest.raises(pdf.PdfError):
        pdf.Image(data)


def test_a_jpeg_is_passed_through() -> None:
    frame = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 20, 30, 1) + b"\1\x11\0"
    data = b"\xff\xd8\xff\xe0\0\x04ab\xff\xff" + frame[1:] + b"\xff\xd9"
    image = pdf.Image(data)
    assert (image.width, image.height, image._parts[0]["ColorSpace"], image._parts[1]) == (30, 20, "/DeviceGray", data)


def test_a_picture_used_twice_is_in_the_file_once() -> None:
    book, data = pdf.Pdf(), png(2, 1, 8, 2, [b"\1\2\3\4\5\6"])
    for _number in range(3):
        book.add_page().image(0, 0, 10, 10, pdf.Image(data))
    assert book.to_bytes().count(b"/Subtype /Image") == 1


def test_a_picture_that_is_not_there(tmp_path: Path) -> None:
    with pytest.raises(pdf.PdfError, match="nothing.png"):
        Document().image(tmp_path / "nothing.png")
    with pytest.raises(ValueError, match="source"):
        Document().image(5)


# -- the file ----------------------------------------------------------------------------------------------------


def test_metadata_links_and_page_sizes() -> None:
    book = pdf.Pdf(title="\u0416 (1)", author="A\\B", created=datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.UTC))
    page = book.add_page("Letter", landscape=True)
    page.link(10, 20, 30, 40, "https://www.python.org/a b(c)\u0416")
    book.add_page((100, 200))
    data = book.to_bytes()
    objects(data)
    assert b"/Title <feff04160020002800310029>" in data and rb"/Author (A\134B)" in data and b"(D:20260102030405+00'00')" in data
    assert b"/MediaBox [0 0 792 612]" in data and b"/MediaBox [0 0 100 200]" in data
    assert b"/Rect [10 552 40 592]" in data and rb"/URI (https://www.python.org/a%20b\050c\051%D0%96)" in data


def test_a_document_without_pages_still_opens() -> None:
    assert b"/Count 1" in pdf.Pdf().to_bytes()


@pytest.mark.parametrize(("call", "name"), [
    (lambda page: pdf.page_size("A9"), "size"), (lambda page: pdf.page_size((0, 5)), "size"), (lambda page: pdf.page_size(7), "size"),
    (lambda page: page.text(0, 0, "a", colour="nope"), "colour"), (lambda page: page.rect(0, 0, 1, 1, fill="#12"), "fill"),
    (lambda page: page.text(0, 0, "a", size=0), "size"), (lambda page: page.line(0, float("nan"), 1, 1), "finite"), (lambda page: page.link(0, 0, 1, 1, " "), "url"),
])
def test_bad_arguments_name_the_argument(call, name: str) -> None:
    with pytest.raises(ValueError, match=name):
        call(pdf.Pdf().add_page())


def test_saving_replaces_a_file_only_when_it_is_complete(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "a.pdf"
    path.write_bytes(b"old")
    os.chmod(path, 0o640)
    monkeypatch.setattr(os, "replace", lambda *_args: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError):
        Document().save(path)
    assert path.read_bytes() == b"old" and os.listdir(tmp_path) == ["a.pdf"]
    monkeypatch.undo()
    Document().save(path)
    assert path.read_bytes().startswith(b"%PDF-1.7") and path.stat().st_mode & 0o777 == 0o640
    stream = io.BytesIO()
    Document().save(stream)
    objects(stream.getvalue())


# -- breaking lines ------------------------------------------------------------------------------------------------


def broken(content, width: float) -> list[str]:
    style = print_layout.Style(family="Courier", size=10)  # each character is 6 points wide
    return ["".join(piece[0] for piece in line.pieces) for line in print_layout.break_lines(print_layout.runs_of(content, style), width, 10)]


def test_lines_break_at_spaces_and_dashes() -> None:
    assert broken("aa bb cc", 30) == ["aa bb", "cc"]
    assert broken("aa bb-cc", 36) == ["aa bb-", "cc"]
    assert broken("a\n\nb", 100) == ["a", "", "b"]
    assert broken("", 100) == [""]


def test_a_word_wider_than_the_line_is_cut() -> None:
    assert broken("abcdefgh", 18) == ["abc", "def", "gh"]
    assert broken("x abcdefgh", 18) == ["x", "abc", "def", "gh"]
    assert broken("abc", 1) == ["a", "b", "c"]


def test_a_very_long_word_is_not_measured_as_a_whole_for_every_line(monkeypatch) -> None:
    measured = []
    real = pdf.FontBook.width
    monkeypatch.setattr(pdf.FontBook, "width", lambda self, text, *args: measured.append(len(text)) or real(self, text, *args))
    assert len(broken("x" * 60_000, 600)) == 600
    assert sum(measured) < 60_000 * 20


def test_a_word_in_two_styles_stays_together() -> None:
    assert broken(["aa b", {"text": "b", "bold": True}, "b cc"], 30) == ["aa", "bbb", "cc"]


def test_chinese_breaks_anywhere_but_before_a_full_stop() -> None:
    style = print_layout.Style(size=10)
    lines = print_layout.break_lines([("\u4e2d\u6587\u5b57\u3002\u4f53", style)], style.width("\u4e2d\u6587\u5b57") + 0.1, 10)
    assert ["".join(piece[0] for piece in line.pieces) for line in lines] == ["\u4e2d\u6587", "\u5b57\u3002\u4f53"]


def test_no_line_is_wider_than_it_may_be() -> None:
    style = print_layout.Style()
    text = "The committee looked at every shop, and wrote-down what it found: antidisestablishmentarianism. " * 5
    for width in (15, 40, 90, 200):
        lines = print_layout.break_lines([(text, style), (text, print_layout.Style(bold=True, size=14))], width, 10)
        assert max(line.width for line in lines) <= width + 0.02
        assert "".join(piece[0] for line in lines for piece in line.pieces).replace(" ", "") == (2 * text).replace(" ", "")


# -- the flow ------------------------------------------------------------------------------------------------------


def test_alignment() -> None:
    def ends(align: str) -> tuple[float, float]:
        op = texts(Document(footer="").paragraph("abc", align=align))[0]
        return op.x, op.x + op.width

    left, right = 56.7, pdf.PAGE_SIZES["A4"][0] - 56.7
    assert ends("left")[0] == pytest.approx(left) and ends("right")[1] == pytest.approx(right)
    assert sum(ends("center")) / 2 == pytest.approx((left + right) / 2)


def test_justified_lines_reach_both_edges_but_the_last() -> None:
    ops = texts(Document(footer="").paragraph("some words of a text " * 12, align="justify"))
    rows = {}
    for op in ops:
        rows.setdefault(round(op.y, 2), []).append(op)
    lines = [rows[y] for y in sorted(rows)]
    right = pdf.PAGE_SIZES["A4"][0] - 56.7
    assert len(lines) > 2 and all(line[-1].x + line[-1].width == pytest.approx(right) for line in lines[:-1])
    assert lines[-1][-1].x + lines[-1][-1].width < right - 5


def test_a_run_has_its_looks_and_an_unsafe_link_is_plain_text() -> None:
    document = Document(footer="").paragraph([{"text": "a", "bold": True, "colour": "red", "size": 20, "underline": True, "strike": True, "highlight": "yellow"},
                                              {"text": "b", "link": "https://python.org"}, {"text": "c", "link": "javascript:alert(1)"}])
    a, b, c = texts(document)
    page = document.layout().pages[0]
    assert (a.font.name, a.colour, a.size) == ("Helvetica-Bold", "#ff0000", 20)
    assert [op.fill for op in page if isinstance(op, BoxOp)][:3] == ["#ffff00", "#ff0000", "#ff0000"]
    assert [op.url for op in page if isinstance(op, LinkOp)] == ["https://python.org"]
    assert b.colour == print_layout.LINK and c.colour == print_layout.INK


def test_header_and_footer_fields() -> None:
    document = Document(title="T", header=("{title}", "{date}", "{other}"), footer="{page} of {pages}", date="1 May").page_break()
    assert words(document, 1) == "T 1 May {other} 1 of 2" and words(document, 2) == "T 1 May {other} 2 of 2"


def test_a_change_makes_a_new_layout_and_no_change_keeps_it() -> None:
    document = Document(title="a", header="{title}")
    first = document.layout()
    assert document.layout() is first
    document.title = "b"
    assert "b" in words(document) and document.layout() is not first


def test_a_change_during_the_layout_is_not_lost() -> None:
    document = Document(footer="")
    for number in range(400):
        document.paragraph(str(number))
    changed = []

    def change() -> None:
        if not changed:
            changed.append(document.setup(landscape=True))

    assert document.layout(change).width < document.layout().width


def test_a_heading_is_never_the_last_thing_on_a_page() -> None:
    for lines in range(20, 60):
        document = Document(footer="")
        for _number in range(lines):
            document.paragraph("text")
        document.heading("HEAD").heading("SECOND", 2).paragraph("after " * 60)
        for number in range(1, len(document.layout().pages) + 1):
            shown = words(document, number)
            assert ("HEAD" in shown) == ("SECOND" in shown) == ("after" in shown and "HEAD" in shown)


def test_no_line_of_a_paragraph_stands_alone() -> None:
    for before in range(30, 48):
        document = Document(footer="")
        for _number in range(before):
            document.paragraph("text")
        document.paragraph("long " * 90)
        for number in range(1, len(document.layout().pages) + 1):
            assert len({op.y for op in texts(document, number) if "long" in op.text}) != 1


def test_nothing_is_outside_the_margins() -> None:
    document = Document(paper="A5", footer="", margins=(30, 40, 50, 60))
    document.heading("A heading " * 20).paragraph("word " * 900).code("x" * 500 + "\n" * 60).bullets(["item " * 50, ["deep " * 40]]).table(["a", "b"], [["c " * 900, "d"]])
    document.image(png(2, 1, 8, 2, [bytes(6)]), width=5000)
    width, height = document.page_size
    for page in document.layout().pages:
        for op in page:
            if isinstance(op, TextOp):
                assert op.x >= 30 - 0.1 and op.x + op.width <= width - 50 + 0.1 and 40 <= op.y <= height - 60
            elif isinstance(op, BoxOp | ImageOp):
                assert op.x >= 30 - 0.1 and op.x + op.width <= width - 50 + 0.1 and op.y >= 40 - 0.5 and op.y + op.height <= height - 60 + 0.5


# -- tables ------------------------------------------------------------------------------------------------------


def test_a_long_table_repeats_its_heading_and_loses_no_row() -> None:
    document = Document(footer="").table(["Name", "Value"], [[f"row{number}", number] for number in range(150)])
    pages = document.layout().pages
    assert len(pages) > 2 and all(words(document, number).startswith("Name Value") for number in range(1, len(pages) + 1))
    shown = [op.text for page in pages for op in page if isinstance(op, TextOp) and op.text.startswith("row")]
    assert shown == [f"row{number}" for number in range(150)]


def test_a_row_is_not_split_when_it_fits_on_a_page() -> None:
    document = Document(footer="").table(["a"], [["one\ntwo\nthree\nfour\nfive"]] * 30)
    for number in range(1, len(document.layout().pages) + 1):
        shown = [op.text for op in texts(document, number)]
        assert shown.count("one") == shown.count("five")


def test_a_row_taller_than_a_page_goes_on() -> None:
    document = Document(footer="").table(["a", "b"], [["\n".join(f"n{number}" for number in range(200)), "side"], ["end", "x"]])
    pages = document.layout().pages
    shown = [op.text for page in pages for op in page if isinstance(op, TextOp)]
    assert [text for text in shown if text[0] == "n"] == [f"n{number}" for number in range(200)]
    assert shown.count("side") == 1 and shown[-2:] == ["end", "x"] and shown.count("a") == len(pages)


def test_a_heading_taller_than_the_page_does_not_hang() -> None:
    document = Document(paper="A5", footer="").table(["word\n" * 120], [["cell"]] * 3)
    assert sum(words(document, number).count("cell") for number in range(1, len(document.layout().pages) + 1)) == 3


def test_columns_get_the_width_their_text_needs() -> None:
    document = Document(footer="").table(["Id", "Text"], [["Shop 12", "many words " * 40]] * 3)
    rows = [op.text for op in texts(document)]
    assert rows.count("Shop 12") == 3  # the short column is not squeezed by the long one
    numbers = Document(footer="").table(["n"], [[5], [1234]])
    five, more = texts(numbers)[1:]
    assert five.x + five.width == pytest.approx(more.x + more.width)  # numbers stand at the right


def test_ten_thousand_rows_measure_each_cell_a_few_times(monkeypatch) -> None:
    calls = []
    real = pdf.FontBook.width
    monkeypatch.setattr(pdf.FontBook, "width", lambda *args, **options: calls.append(1) or real(*args, **options))
    document = Document().table(["a", "b", "c"], [[number, f"name {number}", "x"] for number in range(10_000)])
    assert len(document.layout().pages) > 200
    assert len(calls) < 10_000 * 3 * 4


@pytest.mark.parametrize(("call", "name"), [
    (lambda d: d.table([], []), "columns"), (lambda d: d.table(["a"], [[1, 2]]), "rows"), (lambda d: d.table([{"titel": "a"}], []), "titel"),
    (lambda d: d.heading("a", 7), "level"), (lambda d: d.paragraph("a", align="middle"), "align"), (lambda d: d.paragraph({"txt": "a"}), "txt"),
    (lambda d: d.paragraph({"text": "a", "colour": "zz"}), "colour"), (lambda d: d.paragraph("a", size=0), "size"), (lambda d: d.bullets("abc"), "items"),
    (lambda d: d.setup(margins=400), "margins"), (lambda d: d.setup(margins=(1, 2)), "margins"), (lambda d: d.setup(paper="B7"), "size"), (lambda d: d.space(-1), "height"),
    (lambda d: Document(header=("a", "b")), "header"), (lambda d: Document.from_blocks([{"type": "video"}]), "type"), (lambda d: d.image(b"", width=0), "PNG"),
])
def test_bad_arguments_of_a_document(call, name: str) -> None:
    with pytest.raises((ValueError, pdf.PdfError), match=name):
        call(Document())


def test_none_and_empty_content() -> None:
    document = Document(footer="").paragraph(None).paragraph("").bullets([]).table(["", None], [[None, ""], []]).table(["a"], []).heading("")
    assert words(document) == "a" and len(document.layout().pages) == 1


# -- from other things ---------------------------------------------------------------------------------------------


def test_from_text_keeps_spaces_and_form_feeds() -> None:
    document = Document.from_text("  a\n\tb\fc", monospace=True, footer="")
    assert [op.text for op in texts(document)] == ["  a", " " * 8 + "b"] and words(document, 2) == "c"


def test_from_markdown(tmp_path: Path) -> None:
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.png").write_bytes(png(2, 1, 8, 2, [bytes(6)]))
    (tmp_path / "out.png").write_bytes(png(2, 1, 8, 2, [bytes(6)]))
    text = ("# Head\n\nSome **bold** and `code` and [link](https://python.org).\n\n- one\n  - two\n\n3. three\n\n> first\n> second\n\n```\nx = 1\n```\n\n---\n\n"
            "| a | b |\n|---|--:|\n| 1 | **2** |\n\n![pic](a.png)\n\n![far](../out.png)")
    document = Document.from_markdown(text, str(tmp_path / "in"), footer="")
    page, shown = document.layout().pages[0], texts(document)
    look = {op.text.strip(): op.font.name for op in shown}
    assert look["Head"] == look["bold"] == look["2"] == "Helvetica-Bold" and look["code"] == look["x = 1"] == "Courier"
    assert {"\u2022", "\u2013", "3.", "first", "second", "[far]"} <= set(look)
    assert sum(isinstance(op, ImageOp) for op in page) == 1 and sum(isinstance(op, LinkOp) for op in page) == 1


def test_from_model() -> None:
    model = TableModel([{"key": "name", "heading": "Name"}, {"key": "price", "type": "float", "format": ",.2f"}, {"key": "ok", "type": "bool"}],
                       [{"name": "Tea", "price": 1234.5, "ok": True}, {"name": "Milk", "price": None, "ok": False}])
    assert words(Document.from_model(model, title="Stock", footer="")) == "Stock Name price ok Tea 1,234.50 \u2713 Milk"
    assert words(Document.from_model(model, columns=["name"], footer="")) == "Name Tea Milk"
    assert words(Document.from_model([], footer="")) == "There are no rows."


def test_from_blocks_takes_every_type_and_missing_keys() -> None:
    blocks = [{}, {"type": "heading", "level": 2, "runs": [{"text": "Head"}]}, {"type": "bullet", "runs": [{"text": "dot"}]},
              {"type": "number", "runs": [{"text": "n1"}]}, {"type": "number", "level": 1, "runs": [{"text": "n1a"}]}, {"type": "number", "runs": [{"text": "n2"}]},
              {"type": "paragraph", "align": "center", "runs": [{"text": "p", "family": "Courier", "new_key": 1}]}, {"type": "number", "runs": [{"text": "again"}]},
              {"type": "check", "checked": True, "runs": [{"text": "done"}]}, {"type": "check", "runs": [{"text": "open"}]},
              {"type": "quote", "runs": [{"text": "q"}]}, {"type": "code", "runs": [{"text": "c1"}]}, {"type": "code", "runs": [{"text": "c2"}]},
              {"type": "rule"}, {"type": "image", "data": png(2, 1, 8, 2, [bytes(6)])}]
    document = Document.from_blocks(blocks, footer="")
    page = document.layout().pages[0]
    assert words(document) == "Head \u2022 dot 1. n1 1. n1a 2. n2 p 1. again done open q c1 c2"
    assert sum(isinstance(op, PathOp) for op in page) == 1  # one tick
    assert sum(isinstance(op, BoxOp) and op.fill == print_layout.SHADE for op in page) == 1  # one box around both lines of code
    assert sum(isinstance(op, ImageOp) for op in page) == 1


# -- with ghostscript ------------------------------------------------------------------------------------------------


@needs_gs
def test_ghostscript_draws_text_where_the_layout_says(tmp_path: Path) -> None:
    document = Document(footer="").heading("Head").paragraph("words " * 60).table(["a", "b"], [["x", 5]] * 60)
    layout = document.layout()
    picture = render(document.to_bytes(), tmp_path, page=2)
    assert picture[:2] == (595, 842)
    for op in layout.pages[1]:
        if isinstance(op, TextOp):
            assert ink(picture, op.x, op.y - op.size * 0.7, op.x + op.width + 1, op.y)
    assert not ink(picture, 0, 0, 55, 842) and not ink(picture, 541, 0, 595, 842)


@needs_gs
def test_ghostscript_agrees_with_the_widths(tmp_path: Path) -> None:
    for family in ("Helvetica", "Times", "Courier"):
        for bold in (False, True):
            book = pdf.Pdf()
            page = book.add_page((400, 60))
            wide = page.text(10, 40, "Hamburgefonstiv \xe9\u20ac\u0153 \u201cMW\u201d|", family, 20, bold)
            page.rect(10 + wide, 0, 1, 60, fill="red")
            picture = render(book.to_bytes(), tmp_path, dots=144)
            assert not ink(picture, 2 * (12 + wide), 0, 800, 120)  # nothing goes past the measured end
            assert ink(picture, 2 * (wide - 2), 20, 2 * (10 + wide), 90)  # and the last letter is right before it


@needs_gs
def test_ghostscript_draws_embedded_fonts_and_pictures(tmp_path: Path) -> None:
    fonts_in = tmp_path / "fonts"
    fonts_in.mkdir()
    tiny_font(fonts_in)
    book = pdf.Pdf(font_book=pdf.FontBook([str(fonts_in)]))
    page = book.add_page((100, 100))
    page.text(10, 50, "\u0416\u4e2d", size=40, colour="#ff0000")  # both are a box of 20 points
    rows = [b"\0\0\xff\xff" + b"\0\0\xff\0"] * 2  # blue, and clear
    page.rect(50, 60, 40, 40, fill="#00ff00")
    page.image(50, 60, 40, 40, pdf.Image(png(2, 2, 8, 6, rows)))
    with page.clip(0, 60, 10, 10):
        page.rect(0, 60, 40, 40, fill="black")
    width, _height, body = render(book.to_bytes(), tmp_path)

    def at(x: int, y: int) -> bytes:
        return body[3 * (y * width + x):3 * (y * width + x) + 3]

    assert at(20, 40) == b"\xff\0\0" and at(44, 40) == b"\xff\0\0" and at(32, 40) == b"\xff\xff\xff"
    assert at(60, 80) == b"\0\0\xff" and at(80, 80) == b"\0\xff\0"
    assert at(5, 65) == b"\0\0\0" and at(20, 65) == b"\xff\xff\xff"
