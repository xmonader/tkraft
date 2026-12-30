"""Barcode: the encoders against published vectors and outside programs, and the widget.

Where the system has the ZBar and ZXing decoders or the libqrencode encoder, they are called through ctypes and
those tests read or compare real output; elsewhere they are skipped. A small QR reader written here from the
standard checks the QR codes everywhere."""

from __future__ import annotations

import ctypes as C
import random
import string
import tkinter as tk
import xml.etree.ElementTree as ElementTree
import zlib
from pathlib import Path
from typing import Any

import pytest

from tkraft import theme
from tkraft.barcode import Barcode, check_digit, code128_values, encode, format_bits, qr_matrix, reed_solomon


def gray(png: bytes) -> tuple[bytes, int, int]:
    """The grey pixels of a PNG as ``paint.png`` writes it (RGBA, no filters)."""
    width, height = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
    length = int.from_bytes(png[33:37], "big")
    raw = zlib.decompress(png[41:41 + length])
    stride = width * 4 + 1
    return b"".join(raw[row * stride + 1:(row + 1) * stride:4] for row in range(height)), width, height


# -- published vectors ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("digits", "check"), [("400638133393", 1), ("590123412345", 7), ("978030640615", 7), ("03600029145", 2), ("7351353", 7)])
def test_check_digits_of_published_numbers(digits: str, check: int) -> None:
    assert check_digit(digits) == check


def test_code128_values_and_switching() -> None:
    # the article's example "PJJ123C" written with start B: check value 55
    assert code128_values("PJJ123C") == [104, 48, 42, 42, 17, 18, 19, 35, 55, 106]
    assert code128_values("123456") == [105, 12, 34, 56, 44, 106]  # pairs in set C
    assert code128_values("AB123456")[:7] == [104, 33, 34, 99, 12, 34, 56]  # changes to C for the digits
    assert code128_values("a1")[:3] == [104, 65, 17]  # too few digits to change
    assert code128_values("\x01A")[0] == 103  # control characters need set A
    assert code128_values("a\x01a")[1:5] == [65, 98, 65, 65]  # one shift, not two changes
    with pytest.raises(ValueError, match="ASCII"):
        code128_values("é")


def test_code128_is_never_longer_than_with_any_other_choice() -> None:
    def shortest(text: str, limit: int = 40) -> int:
        """Data symbols of the best writing, by a search of its own."""
        cost = {("A", len(text)): 0, ("B", len(text)): 0, ("C", len(text)): 0}

        def best(code: str, at: int) -> int:
            if (code, at) not in cost:
                found = limit
                for other in "ABC":
                    change = 0 if other == code else 1
                    if other == "C":
                        if text[at:at + 2].isdigit() and len(text[at:at + 2]) == 2:
                            found = min(found, change + 1 + best("C", at + 2))
                    else:
                        native = ord(text[at]) <= 95 if other == "A" else ord(text[at]) >= 32
                        found = min(found, change + (1 if native else 2) + best(other, at + 1))
                cost[code, at] = found
            return cost[code, at]

        return min(best(code, 0) for code in "ABC")

    chance = random.Random(7)
    for _ in range(300):
        text = "".join(chance.choice("Aa12\x01") for _ in range(chance.randint(1, 14)))
        assert len(code128_values(text)) - 3 == shortest(text), repr(text)


def bars(data: str, symbology: str) -> str:
    return "".join("1" if bit else "0" for bit in encode(data, symbology).rows[0])


def test_ean_and_code39_patterns() -> None:
    # 5901234123457, the usual example: guards, parity of the first digit 5 (LGGLLG) and the right half
    assert bars("5901234123457", "ean13") == (
        "101" "0001011" "0100111" "0110011" "0010011" "0111101" "0011101" "01010"
        "1100110" "1101100" "1000010" "1011100" "1001110" "1000100" "101")
    assert bars("590123412345", "ean13") == bars("5901234123457", "ean13")
    assert bars("036000291452", "upca") == bars("0036000291452", "ean13")
    assert len(bars("73513537", "ean8")) == 67
    assert bars("A", "code39") == "1000101110111010" + "111010100010111" + "0" + "100010111011101"
    assert encode("96385074", "ean8").text == "9638 5074"


@pytest.mark.parametrize(("data", "symbology"), [("4006381333932", "ean13"), ("73513530", "ean8"), ("036000291453", "upca"),
                                                 ("12345", "ean13"), ("12345678901a", "upca"), ("١٢٣٤٥٦٧", "ean8"), ("abc", "code39"),
                                                 ("A*B", "code39"), ("é", "code128"), ("x" * 201, "code128"), ("", "code128"),
                                                 (b"12", "code128"), ("1", "pdf417")])
def test_data_that_cannot_be_written_is_refused(data: Any, symbology: str) -> None:
    with pytest.raises(ValueError):
        encode(data, symbology)


def test_reed_solomon_and_format_bits_of_the_standard() -> None:
    words = bytes([32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17])  # HELLO WORLD, version 1-M
    assert list(reed_solomon(words, 10)) == [196, 35, 39, 119, 235, 215, 231, 226, 93, 23]
    assert format_bits("L", 0) == 0b111011111000100 and format_bits("M", 0) == 0b101010000010010
    assert format_bits("H", 7) == 0b000100000111011


# -- a QR reader of its own ----------------------------------------------------------------------------------------

# version and level: error correction bytes per block, data bytes of each block (table 9 of the standard)
STRUCTURE = {(1, "L"): (7, [19]), (1, "M"): (10, [16]), (1, "H"): (17, [9]), (2, "Q"): (22, [22]), (5, "Q"): (18, [15, 15, 16, 16]),
             (7, "H"): (26, [13, 13, 13, 13, 14]), (10, "M"): (26, [43, 43, 43, 43, 44]), (10, "L"): (18, [68, 68, 69, 69])}
CENTRES = {1: [], 2: [6, 18], 5: [6, 30], 7: [6, 22, 38], 10: [6, 28, 50]}
EXP = [1]
for _ in range(254):
    EXP.append((EXP[-1] << 1) ^ (0x11D if EXP[-1] & 0x80 else 0))


def syndromes(block: bytes, count: int) -> list[int]:
    found = []
    for root in range(count):
        value = 0
        for byte in block:
            value = (EXP[(EXP.index(value) + root) % 255] if value else 0) ^ byte
        found.append(value)
    return found


def read_qr(matrix: list[list[bool]]) -> tuple[str, int, bytes]:
    size = len(matrix)
    version = (size - 17) // 4
    bits = [matrix[r][8] for r in (0, 1, 2, 3, 4, 5, 7, 8)] + [matrix[8][c] for c in (7, 5, 4, 3, 2, 1, 0)]
    word = sum(bit << place for place, bit in enumerate(bits)) ^ 0x5412
    again = [matrix[8][size - 1 - i] for i in range(8)] + [matrix[size - 7 + i][8] for i in range(7)]
    assert word == sum(bit << place for place, bit in enumerate(again)) ^ 0x5412
    level, mask = {1: "L", 0: "M", 3: "Q", 2: "H"}[word >> 13], (word >> 10) & 7
    taken = set()

    def block(left: int, top: int, wide: int, tall: int) -> None:
        taken.update((c, r) for c in range(left, left + wide) for r in range(top, top + tall))

    block(0, 0, 9, 9), block(size - 8, 0, 8, 9), block(0, size - 8, 9, 8), block(6, 0, 1, size), block(0, 6, size, 1)
    for x in CENTRES[version]:
        for y in CENTRES[version]:
            if (x, y) not in ((6, 6), (6, CENTRES[version][-1]), (CENTRES[version][-1], 6)):
                block(x - 2, y - 2, 5, 5)
    if version >= 7:
        block(size - 11, 0, 3, 6), block(0, size - 11, 6, 3)
    flips = [lambda i, j: (i + j) % 2, lambda i, j: i % 2, lambda i, j: j % 3, lambda i, j: (i + j) % 3, lambda i, j: (i // 2 + j // 3) % 2,
             lambda i, j: (i * j) % 2 + (i * j) % 3, lambda i, j: ((i * j) % 2 + (i * j) % 3) % 2, lambda i, j: ((i + j) % 2 + (i * j) % 3) % 2]
    stream, up, column = [], True, size - 1
    while column > 0:
        column -= column == 6
        for row in (range(size - 1, -1, -1) if up else range(size)):
            for c in (column, column - 1):
                if (c, row) not in taken:
                    stream.append(matrix[row][c] ^ (flips[mask](row, c) == 0))
        up, column = not up, column - 2
    words = bytes(int("".join("1" if b else "0" for b in stream[i:i + 8]), 2) for i in range(0, len(stream) - 7, 8))
    checks, sizes = STRUCTURE[version, level]
    blocks = [bytearray() for _ in sizes]
    source = iter(words)
    for i in range(max(sizes)):
        for number, length in enumerate(sizes):
            if i < length:
                blocks[number].append(next(source))
    for _i in range(checks):
        for part in blocks:
            part.append(next(source))
    for part in blocks:
        assert syndromes(bytes(part), checks) == [0] * checks
    data = "".join(f"{byte:08b}" for part, length in zip(blocks, sizes) for byte in part[:length])
    mode, at = int(data[:4], 2), 4

    def take(n: int) -> int:
        nonlocal at
        at += n
        return int(data[at - n:at], 2)

    count = take({1: 10, 2: 9, 4: 8}[mode] if version < 10 else {1: 12, 2: 11, 4: 16}[mode])
    if mode == 4:
        return level, mask, bytes(take(8) for _ in range(count))
    if mode == 1:
        text = "".join(f"{take(1 + 3 * min(3, count - i)):0{min(3, count - i)}d}" for i in range(0, count, 3))
    else:
        alphabet = string.digits + string.ascii_uppercase + " $%*+-./:"
        text = ""
        for i in range(0, count, 2):
            if count - i > 1:
                first, second = divmod(take(11), 45)
                text += alphabet[first] + alphabet[second]
            else:
                text += alphabet[take(6)]
    return level, mask, text.encode()


@pytest.mark.parametrize(("data", "level", "version"), [
    ("HELLO WORLD", "M", 1), ("0123456789012345", "H", 1), ("tkraft", "L", 1), ("https://example.org/", "Q", 2),
    ("Grüße ✓ " * 3, "Q", 5), ("7" * 120, "H", 7), ("A1 $%*+-./:" * 20, "M", 10), ("z" * 271, "L", 10)])
def test_a_reader_of_its_own_reads_qr_codes(data: str, level: str, version: int) -> None:
    for mask in (None, *range(8)):
        matrix, used, chosen = qr_matrix(data, level, version=version, mask=mask)
        assert used == version
        assert read_qr(matrix) == (level, chosen, data.encode())


def test_the_smallest_version_and_the_limits_of_capacity() -> None:
    # capacities of the standard: version 40-L holds 7089 digits, 4296 alphanumerics or 2953 bytes; version 1-H 17, 10, 7
    for digit, level, most, version in (("7", "L", 7089, 40), ("A", "L", 4296, 40), ("a", "L", 2953, 40), ("7", "H", 17, 1), ("A", "H", 10, 1), ("a", "H", 7, 1)):
        assert qr_matrix(digit * most, level, mask=0)[1] == version
        if version == 1:
            assert qr_matrix(digit * (most + 1), level)[1] == 2
        else:
            with pytest.raises(ValueError):
                qr_matrix(digit * (most + 1), level)
    for bad in ("", b"", "x" * 8000, "\ud800"):
        with pytest.raises(ValueError):
            qr_matrix(bad)
    for options in ({"level": "X"}, {"version": 41}, {"mask": 8}, {"mode": "kanji"}, {"mode": "numeric"}):
        with pytest.raises(ValueError):
            qr_matrix("abc", **options)


# -- outside programs ----------------------------------------------------------------------------------------------

P = C.c_void_p


def library(name: str) -> Any:
    try:
        return C.CDLL(name)
    except OSError:
        pytest.skip(f"{name} is not installed")


def call(lib: Any, name: str, result: Any, *args: Any) -> Any:
    function = getattr(lib, name)
    function.restype, function.argtypes = result, list(args)
    return function


def zxing_reads(png: bytes) -> list[bytes]:
    zx = library("libZXing.so.3")
    pixels, width, height = gray(png)
    view = call(zx, "ZXing_ImageView_new", P, C.c_char_p, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int)(pixels, width, height, 0x01000000, 0, 0)
    codes = call(zx, "ZXing_ReadBarcodes", P, P, P)(view, call(zx, "ZXing_ReaderOptions_new", P)())
    found = []
    for index in range(call(zx, "ZXing_Barcodes_size", C.c_int, P)(codes) if codes else 0):
        code = call(zx, "ZXing_Barcodes_at", P, P, C.c_int)(codes, index)
        length = C.c_int()
        data = call(zx, "ZXing_Barcode_bytes", P, P, C.POINTER(C.c_int))(code, C.byref(length))
        found.append(C.string_at(data, length.value))
    return found


def zbar_reads(png: bytes) -> list[bytes]:
    zb = library("libzbar.so.0")
    pixels, width, height = gray(png)
    scanner = call(zb, "zbar_image_scanner_create", P)()
    call(zb, "zbar_image_scanner_set_config", C.c_int, P, C.c_int, C.c_int, C.c_int)(scanner, 0, 0, 1)
    image = call(zb, "zbar_image_create", P)()
    call(zb, "zbar_image_set_format", None, P, C.c_ulong)(image, int.from_bytes(b"Y800", "little"))
    call(zb, "zbar_image_set_size", None, P, C.c_uint, C.c_uint)(image, width, height)
    buffer = C.create_string_buffer(pixels, len(pixels))
    call(zb, "zbar_image_set_data", None, P, P, C.c_ulong, P)(image, buffer, len(pixels), None)
    call(zb, "zbar_scan_image", C.c_int, P, P)(scanner, image)
    symbol, found = call(zb, "zbar_image_first_symbol", P, P)(image), []
    while symbol:
        data = call(zb, "zbar_symbol_get_data", P, P)(symbol)
        found.append(C.string_at(data, call(zb, "zbar_symbol_get_data_length", C.c_uint, P)(symbol)))
        symbol = call(zb, "zbar_symbol_next", P, P)(symbol)
    return found


def linear_cases() -> list[tuple[str, str]]:
    chance = random.Random(3)
    cases = [("code128", "".join(chr(point) for point in range(start, start + 32))) for start in range(0, 128, 32)]
    # every value of the pattern table: all pairs of set C
    cases += [("code128", "".join(f"{value:02d}" for value in range(start, start + 20))) for start in range(0, 100, 20)]
    cases += [("code128", "".join(chance.choice("Aa1234567890\x01 ~") for _ in range(chance.randint(1, 30)))) for _ in range(30)]
    characters = string.digits + string.ascii_uppercase + " -.$/+%"
    cases += [("code39", characters[start:start + 11]) for start in range(0, len(characters), 11)]
    for first in range(10):  # every parity pattern
        cases.append(("ean13", str(first or 4) + "".join(chance.choice(string.digits) for _ in range(11))))
        cases.append(("ean8", "".join(chance.choice(string.digits) for _ in range(7))))
        cases.append(("upca", "".join(chance.choice(string.digits) for _ in range(11))))
    return cases


@pytest.mark.parametrize("reads", [zxing_reads, zbar_reads])
def test_outside_scanners_read_the_linear_codes(reads: Any) -> None:
    for symbology, data in linear_cases():
        symbol = encode(data, symbology)
        wanted = {data.encode() if symbology.startswith("code") else symbol.text.replace(" ", "").encode()}
        if symbology == "upca":
            wanted |= {b"0" + value for value in wanted}  # a UPC-A is an EAN-13 that starts with 0
        found = reads(symbol.to_png(3))
        assert wanted & set(found), (symbology, data, found)


@pytest.mark.parametrize("reads", [zxing_reads, zbar_reads])
def test_outside_scanners_read_qr_codes(reads: Any) -> None:
    for data, level in (("4071505", "L"), ("HELLO WORLD $%*+-./:", "H"), ("Grüße ✓ https://example.org/?q=1", "M"),
                        ("x" * 1000, "Q"), ("7" * 7089, "L")):
        assert data.encode() in reads(encode(data, "qr", level).to_png(3)), data[:20]


def test_every_version_and_level_is_the_same_as_from_libqrencode() -> None:
    qr = library("libqrencode.so.4")

    class Code(C.Structure):
        _fields_ = [("version", C.c_int), ("width", C.c_int), ("data", C.POINTER(C.c_ubyte))]

    chance = random.Random(5)
    places = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    compared = 0
    for version in range(1, 41):
        for number, level in enumerate("LMQH"):
            data = bytes(chance.randrange(97, 123) for _ in range(min(5 * version, 200) + 2))
            theirs_input = call(qr, "QRinput_new2", P, C.c_int, C.c_int)(version, number)
            call(qr, "QRinput_append", C.c_int, P, C.c_int, C.c_int, C.c_char_p)(theirs_input, 2, len(data), data)
            made = call(qr, "QRcode_encodeInput", C.POINTER(Code), P)(theirs_input)
            if not made or made.contents.version != version:
                continue
            width = made.contents.width
            theirs = [[bool(made.contents.data[row * width + column] & 1) for column in range(width)] for row in range(width)]
            word = sum(theirs[row][column] << place for place, (column, row) in enumerate(places))
            mask = next(mask for mask in range(8) if format_bits(level, mask) == word)
            assert qr_matrix(data, level, version=version, mask=mask, mode="byte")[0] == theirs, (version, level)
            compared += 1
    assert compared >= 155


# -- the widget ----------------------------------------------------------------------------------------------------


def show(root: tk.Tk, data: Any, **options: Any) -> Barcode:
    root.deiconify()
    code = Barcode(root, data, **options)
    code.pack(fill="both", expand=True)
    root.update()
    return code


def picture(code: Barcode) -> tk.PhotoImage:
    item = code.find_withtag("symbol")[0]
    return code._pictures[0] if code.itemcget(item, "image") else None  # type: ignore[return-value]


@pytest.mark.parametrize(("style", "mode"), [("modern", "light"), ("modern", "dark"), ("win95", "light"), ("beos", "dark")])
def test_it_is_dark_on_light_in_every_theme(tk_root: tk.Tk, style: str, mode: str) -> None:
    theme.attach(tk_root, {"style": style, "mode": mode})
    code = show(tk_root, "tkraft", symbology="qr")
    image = picture(code)
    assert image.get(0, 0) == (255, 255, 255)  # the quiet zone
    edge = 4 * code.module_size
    assert image.get(edge, edge) == (0, 0, 0)
    assert image.get(edge + code.module_size, edge + code.module_size) == (255, 255, 255)
    assert code.itemcget(code.find_withtag("paper")[0], "fill") == "#ffffff"


def test_modules_are_whole_pixels_and_follow_the_size(tk_root: tk.Tk) -> None:
    code = show(tk_root, "abc", symbology="qr")
    assert code.module_size == 4
    assert int(code.cget("width")) == 29 * 4
    tk_root.geometry("300x250")
    tk_root.update()
    assert code.module_size == 250 // 29
    assert picture(code).width() == 29 * (250 // 29)
    code.symbology = "code128"
    tk_root.update()
    assert code.module_size == 300 // code.symbol.columns  # type: ignore[union-attr]
    tk_root.geometry("40x100")
    tk_root.update()
    assert code.module_size == 0 and not code.find_withtag("symbol")
    assert code.itemcget(code.find_withtag("message")[0], "text").startswith("Too small")


def test_a_fixed_module_is_kept_and_text_goes_below(tk_root: tk.Tk) -> None:
    code = show(tk_root, "4006381333931", symbology="ean13", module=2, show_text=True)
    tk_root.geometry("600x300")
    tk_root.update()
    assert code.module_size == 2
    label = code.find_withtag("label")[0]
    assert code.itemcget(label, "text") == "4 006381 333931"
    assert code.bbox(label)[1] >= code.bbox(code.find_withtag("symbol")[0])[3]
    code.show_text = False
    tk_root.update()
    assert not code.find_withtag("label")


def test_the_data_changes_and_bad_data_changes_nothing(tk_root: tk.Tk) -> None:
    code = show(tk_root, "96385074", symbology="ean8")
    seen: list[Any] = []
    code.on_change = seen.append
    code.value = "73513537"
    tk_root.update()
    assert seen == ["73513537"] and code.symbol.text == "7351 3537"  # type: ignore[union-attr]
    with pytest.raises(ValueError):
        code.value = "73513530"
    with pytest.raises(ValueError):
        code.symbology = "upca"
    assert code.value == "73513537" and code.symbology == "ean8"
    for empty in ("", None):
        code.value = empty
        tk_root.update()
        assert code.symbol is None and not code.find_withtag("symbol") and code.find_withtag("paper")
        with pytest.raises(ValueError, match="no data"):
            code.to_svg()
    for bad in ({"symbology": "x"}, {"level": "x"}, {"module": 0}):
        with pytest.raises(ValueError):
            Barcode(tk_root, "", **bad)


def test_disabled_stays_readable_and_keyboard_focus_passes_by(tk_root: tk.Tk) -> None:
    code = show(tk_root, "abc", symbology="qr")
    assert str(code.cget("takefocus")) == "0"
    code.configure(state="disabled")
    tk_root.update()
    edge = 4 * code.module_size
    assert picture(code).get(edge, edge) == (110, 110, 110)
    assert zxing_reads(code.symbol.png(3, ink=(110, 110, 110))) == [b"abc"]  # type: ignore[union-attr]


def test_export_to_files(tk_root: tk.Tk, tmp_path: Path) -> None:
    code = show(tk_root, "<a&b>", symbology="code128", show_text=True)
    code.save(tmp_path / "a.svg", module=2, height=50)
    code.save(tmp_path / "a.png", module=2, height=50)
    svg = ElementTree.parse(tmp_path / "a.svg").getroot()
    columns = code.symbol.columns  # type: ignore[union-attr]
    assert svg.get("width") == str(columns * 2) and svg.get("height") == "70"
    assert svg[-1].text == "<a&b>"
    assert svg[1].get("d").startswith("M20 0h4v50h-4z")  # type: ignore[union-attr]  # the quiet zone, then the first bar
    image = tk.PhotoImage(master=tk_root, file=str(tmp_path / "a.png"))
    assert (image.width(), image.height()) == (columns * 2, 50)
    assert image.get(19, 0) == (255, 255, 255) and image.get(20, 49) == (0, 0, 0)
    with pytest.raises(ValueError, match="svg or .png"):
        code.save(tmp_path / "a.jpg")
    with pytest.raises(ValueError, match="too large"):
        encode("x" * 2000, "qr").to_png(1000)
