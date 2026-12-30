"""Barcodes: Code 128, EAN-13, EAN-8, UPC-A, Code 39 and QR, drawn on whole pixels. Standard library only.

``encode`` turns text into a ``Symbol`` of dark and light modules; ``Barcode`` is the widget that shows one. A symbol
is always dark on light with its quiet zone, in the dark theme too, because scanners need that. ``Symbol.to_svg`` and
``Symbol.to_png`` export it.

* Code 128 takes ASCII (0 to 127) and switches between the sets A, B and C to make the shortest symbol.
* EAN-13, EAN-8 and UPC-A take the digits with or without the check digit; a wrong check digit is refused.
* Code 39 takes digits, capital letters, space and ``- . $ / + %``. It has no check digit.
* QR takes text (written as UTF-8) or bytes, versions 1 to 40, levels L, M, Q and H, in numeric, alphanumeric or byte
  mode, one mode for the whole of the data.
"""

from __future__ import annotations

import os
import tkinter as tk
from dataclasses import dataclass
from typing import Any
from xml.sax.saxutils import escape

from . import ctl, look, paint

SYMBOLOGIES = ("code128", "ean13", "ean8", "upca", "code39", "qr")
LEVELS = ("L", "M", "Q", "H")
MAX_LINEAR = 200  # characters in a linear barcode; a longer one is too wide for any scanner
MAX_QR_DATA = 7089  # digits in the largest QR symbol
MAX_PIXELS = 36_000_000  # of an exported or drawn picture

# -- Code 128 ----------------------------------------------------------------------------------------------------------

_C128 = (
    "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 "
    "123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 "
    "232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 "
    "313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 314111 221411 431111 111224 "
    "111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 "
    "111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 "
    "114311 411113 411311 113141 114131 311141 411131 211412 211214 211232 2331112").split()
_SHIFT, _CODE_C, _CODE_B, _CODE_A, _START = 98, 99, 100, 101, {"A": 103, "B": 104, "C": 105}
_SWITCH = {"A": _CODE_A, "B": _CODE_B, "C": _CODE_C}


def _in_set(code: str, char: str) -> int | None:
    """The value of ``char`` in the set A or B, or None."""
    point = ord(char)
    if code == "A":
        return point - 32 if 32 <= point <= 95 else point + 64 if point < 32 else None
    return point - 32 if 32 <= point <= 127 else None


def code128_values(text: str) -> list[int]:
    """The symbol values of ``text``: start, data and switches, check value and stop. The shortest there is."""
    bad = next((char for char in text if ord(char) > 127), None)
    if bad is not None:
        raise ValueError(f"Code 128 holds ASCII only, not {bad!r}")
    size = len(text)
    # best[set][i]: the values that write text[i:] in the fewest symbols when the set is current, the set after the
    # first step, and the characters that step writes
    Step = tuple[int, list[int], str, int]
    best: dict[str, list[Step]] = {code: [(0, [], code, 0)] * (size + 1) for code in "ABC"}
    for index in range(size - 1, -1, -1):
        stay: dict[str, Step] = {}
        for code in "ABC":
            if code == "C":
                pair = text[index:index + 2]
                if len(pair) == 2 and pair.isdigit():
                    stay[code] = 1 + best["C"][index + 2][0], [int(pair)], "C", 2
                continue
            value = _in_set(code, text[index])
            if value is not None:
                stay[code] = 1 + best[code][index + 1][0], [value], code, 1
            else:  # one character of the other set
                other = _in_set("B" if code == "A" else "A", text[index])
                assert other is not None
                stay[code] = 2 + best[code][index + 1][0], [_SHIFT, other], code, 1
        for code in "ABC":
            options = [stay[code]] if code in stay else []
            options += [(1 + cost, [_SWITCH[other], *values], after, used)
                        for other, (cost, values, after, used) in stay.items() if other != code]
            best[code][index] = min(options, key=lambda option: option[0])
    current = min("BCA", key=lambda code: best[code][0][0])  # B first: it is the usual set when nothing decides
    values = [_START[current]]
    index = 0
    while index < size:
        _cost, chunk, current, used = best[current][index]
        values += chunk
        index += used
    check = (values[0] + sum(place * value for place, value in enumerate(values[1:], 1))) % 103
    return [*values, check, 106]


def _from_widths(widths: str) -> list[bool]:
    """Bars and spaces in turn, starting with a bar."""
    return [place % 2 == 0 for place, width in enumerate(widths) for _ in range(int(width))]


# -- EAN and UPC -------------------------------------------------------------------------------------------------------

_EAN_L = ("0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011")
_EAN_R = tuple(code.translate(str.maketrans("01", "10")) for code in _EAN_L)
_EAN_G = tuple(code[::-1] for code in _EAN_R)
_PARITY = ("LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL")


def check_digit(digits: str) -> int:
    """The check digit of EAN and UPC for the digits before it."""
    return -sum(int(digit) * (3 if place % 2 == 0 else 1) for place, digit in enumerate(reversed(digits))) % 10


def _retail(data: str, length: int, name: str) -> str:
    """``data`` as ``length`` digits, the check digit added or verified."""
    if not (data.isascii() and data.isdigit()) or len(data) not in (length - 1, length):
        raise ValueError(f"{name} takes {length - 1} or {length} digits, not {data[:40]!r}")
    expected = check_digit(data[:length - 1])
    if len(data) == length and int(data[-1]) != expected:
        raise ValueError(f"the check digit of {name} {data!r} should be {expected}")
    return data[:length - 1] + str(expected)


def _ean_bits(left: str, right: str, parity: str) -> list[bool]:
    bits = "101"
    bits += "".join((_EAN_L if kind == "L" else _EAN_G)[int(digit)] for digit, kind in zip(left, parity))
    bits += "01010"
    bits += "".join(_EAN_R[int(digit)] for digit in right)
    bits += "101"
    return [bit == "1" for bit in bits]


# -- Code 39 -----------------------------------------------------------------------------------------------------------


def _code39_table() -> dict[str, str]:
    """Nine widths for each character (bar, space, bar ... bar), ``1`` narrow and ``3`` wide."""
    bars = ("10001", "01001", "11000", "00101", "10100", "01100", "00011", "10010", "01010", "00110")
    table: dict[str, str] = {}
    for row, spaces in (("1234567890", "0100"), ("ABCDEFGHIJ", "0010"), ("KLMNOPQRST", "0001"), ("UVWXYZ-. *", "1000")):
        for char, five in zip(row, bars):
            table[char] = "".join("3" if bit == "1" else "1" for pair in zip(five, spaces + " ") for bit in pair if bit != " ")
    for char, spaces in (("$", "1110"), ("/", "1101"), ("+", "1011"), ("%", "0111")):
        table[char] = "".join("1" + ("3" if bit == "1" else "1") for bit in spaces) + "1"
    return table


_C39 = _code39_table()


# -- QR ----------------------------------------------------------------------------------------------------------------

# For each level, versions 1 to 40: error correction bytes in a block, and the number of blocks.
_ECC_LENGTH = {
    "L": "7 10 15 20 26 18 20 24 30 18 20 24 26 30 22 24 28 30 28 28 28 28 30 30 26 28 30 30 30 30 30 30 30 30 30 30 30 30 30 30",
    "M": "10 16 26 18 24 16 18 22 22 26 30 22 22 24 24 28 28 26 26 26 26 28 28 28 28 28 28 28 28 28 28 28 28 28 28 28 28 28 28 28",
    "Q": "13 22 18 26 18 24 18 22 20 24 28 26 24 20 30 24 28 28 26 30 28 30 30 30 30 28 30 30 30 30 30 30 30 30 30 30 30 30 30 30",
    "H": "17 28 22 16 22 28 26 26 24 28 24 28 22 24 24 30 28 28 26 28 30 24 30 30 30 30 30 30 30 30 30 30 30 30 30 30 30 30 30 30",
}
_BLOCKS = {
    "L": "1 1 1 1 1 2 2 2 2 4 4 4 4 4 6 6 6 6 7 8 8 9 9 10 12 12 12 13 14 15 16 17 18 19 19 20 21 22 24 25",
    "M": "1 1 1 2 2 4 4 4 5 5 5 8 9 9 10 10 11 13 14 16 17 17 18 20 21 23 25 26 28 29 31 33 35 37 38 40 43 45 47 49",
    "Q": "1 1 2 2 4 4 6 6 8 8 8 10 12 16 12 17 16 18 21 20 23 23 25 27 29 34 34 35 38 40 43 45 48 51 53 56 59 62 65 68",
    "H": "1 1 2 4 4 4 5 6 8 8 11 11 16 16 18 16 19 21 25 25 25 34 30 32 35 37 40 42 45 48 51 54 57 60 63 66 70 74 77 81",
}
_LEVEL_BITS = {"L": 1, "M": 0, "Q": 3, "H": 2}
_ALNUM = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
_MODE_BITS = {"numeric": 1, "alphanumeric": 2, "byte": 4}
_COUNT_BITS = {"numeric": (10, 12, 14), "alphanumeric": (9, 11, 13), "byte": (8, 16, 16)}

_EXP = [1] * 512
_LOG = [0] * 256
for _power in range(1, 255):
    _EXP[_power] = (_EXP[_power - 1] << 1) ^ (0x11D if _EXP[_power - 1] & 0x80 else 0)
for _power in range(255):
    _LOG[_EXP[_power]] = _power
for _power in range(255, 512):
    _EXP[_power] = _EXP[_power - 255]


def reed_solomon(data: bytes, length: int) -> bytes:
    """The ``length`` error correction bytes of ``data`` in the field of QR codes."""
    generator = [1]
    for root in range(length):
        generator = [left ^ (_EXP[_LOG[right] + root] if right else 0) for left, right in zip([*generator, 0], [0, *generator])]
    logs = [_LOG[value] for value in generator[1:]]  # no coefficient of the generator is zero
    rest = [0] * length
    for byte in data:
        factor = byte ^ rest.pop(0)
        rest.append(0)
        if factor:
            log = _LOG[factor]
            for place in range(length):
                rest[place] ^= _EXP[log + logs[place]]
    return bytes(rest)


def _raw_bits(version: int) -> int:
    """The modules of a version that hold data and error correction."""
    result = (16 * version + 128) * version + 64
    if version >= 2:
        count = version // 7 + 2
        result -= (25 * count - 10) * count - 55
        if version >= 7:
            result -= 36
    return result


def _blocks(version: int, level: str) -> tuple[int, int, int]:
    """Error correction bytes per block, number of blocks, and data bytes in all."""
    length = int(_ECC_LENGTH[level].split()[version - 1])
    count = int(_BLOCKS[level].split()[version - 1])
    return length, count, _raw_bits(version) // 8 - length * count


def _mode_of(data: str | bytes) -> str:
    if isinstance(data, str):
        if data.isascii() and data.isdigit():
            return "numeric"
        if all(char in _ALNUM for char in data):
            return "alphanumeric"
    return "byte"


def _payload(data: str | bytes, mode: str) -> tuple[int, list[tuple[int, int]]]:
    """The character count and the bit groups ``(value, length)`` of the data in ``mode``."""
    if mode == "byte":
        try:
            raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        except UnicodeEncodeError as error:
            raise ValueError(f"QR data is not valid text: {error.reason}") from None
        return len(raw), [(byte, 8) for byte in raw]
    if not isinstance(data, str) or (mode == "numeric" and not (data.isascii() and data.isdigit())) or any(char not in _ALNUM for char in data):
        raise ValueError(f"the data cannot be written in {mode} mode")
    if mode == "numeric":
        return len(data), [(int(data[i:i + 3]), 1 + 3 * len(data[i:i + 3])) for i in range(0, len(data), 3)]
    pairs = [data[i:i + 2] for i in range(0, len(data), 2)]
    return len(data), [(_ALNUM.index(p[0]) * 45 + _ALNUM.index(p[1]), 11) if len(p) == 2 else (_ALNUM.index(p), 6) for p in pairs]


def _codewords(data: str | bytes, level: str, version: int | None, mode: str) -> tuple[int, bytes]:
    """The version and the data bytes with mode, count, end mark and padding."""
    count, groups = _payload(data, mode)
    used = 4 + sum(length for _value, length in groups)
    for tried in [version] if version else range(1, 41):
        width = _COUNT_BITS[mode][0 if tried <= 9 else 1 if tried <= 26 else 2]
        capacity = _blocks(tried, level)[2] * 8
        if count < 1 << width and used + width <= capacity:
            break
    else:
        raise ValueError(f"{count} characters do not fit a QR code of {'version ' + str(version) if version else 'any version'} at level {level}")
    bits = format(_MODE_BITS[mode], "04b") + format(count, f"0{width}b") + "".join(format(value, f"0{length}b") for value, length in groups)
    bits += "0" * min(4, capacity - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = bytearray(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
    for place in range(capacity // 8 - len(words)):
        words.append(0x11 if place % 2 else 0xEC)
    return tried, bytes(words)


def _interleave(words: bytes, version: int, level: str) -> bytes:
    length, count, _data = _blocks(version, level)
    total = _raw_bits(version) // 8
    short = count - total % count
    size = total // count - length
    blocks, start = [], 0
    for number in range(count):
        end = start + size + (number >= short)
        blocks.append(words[start:end])
        start = end
    checks = [reed_solomon(block, length) for block in blocks]
    out = bytearray(block[i] for i in range(size + 1) for block in blocks if i < len(block))
    out += bytes(check[i] for i in range(length) for check in checks)
    return bytes(out)


def alignment_places(version: int) -> list[int]:
    """The rows (and columns) of the centres of the alignment patterns."""
    if version == 1:
        return []
    count = version // 7 + 2
    step = 26 if version == 32 else (version * 4 + count * 2 + 1) // (count * 2 - 2) * 2
    return [6, *sorted(version * 4 + 10 - step * number for number in range(count - 1))]


def _with_remainder(value: int, divisor: int, degree: int) -> int:
    rest = value
    for _ in range(degree):
        rest = (rest << 1) ^ ((rest >> (degree - 1)) * divisor)
    return value << degree | rest


def format_bits(level: str, mask: int) -> int:
    return _with_remainder(_LEVEL_BITS[level] << 3 | mask, 0x537, 10) ^ 0x5412


class _Matrix:
    """The modules of a QR code under construction; ``fixed`` marks those that are no data."""

    def __init__(self, version: int) -> None:
        self.version = version
        self.size = size = version * 4 + 17
        self.dark = [bytearray(size) for _ in range(size)]
        self.fixed = [bytearray(size) for _ in range(size)]
        for place in range(size):
            self.set(6, place, place % 2 == 0)
            self.set(place, 6, place % 2 == 0)
        for column, row in ((3, 3), (size - 4, 3), (3, size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    if 0 <= column + dx < size and 0 <= row + dy < size:
                        self.set(column + dx, row + dy, max(abs(dx), abs(dy)) not in (2, 4))
        places = alignment_places(version)
        last = len(places) - 1
        for i, column in enumerate(places):
            for j, row in enumerate(places):
                if (i, j) not in ((0, 0), (0, last), (last, 0)):
                    for dy in range(-2, 3):
                        for dx in range(-2, 3):
                            self.set(column + dx, row + dy, max(abs(dx), abs(dy)) != 1)
        self.format("L", 0)  # keeps the places; the true bits come with the mask
        if version >= 7:
            bits = _with_remainder(version, 0x1F25, 12)
            for place in range(18):
                across, down = size - 11 + place % 3, place // 3
                self.set(across, down, bool(bits >> place & 1))
                self.set(down, across, bool(bits >> place & 1))

    def set(self, column: int, row: int, dark: bool) -> None:
        self.dark[row][column] = dark
        self.fixed[row][column] = 1

    def format(self, level: str, mask: int) -> None:
        bits = format_bits(level, mask)
        size = self.size
        first = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
        second = [(size - 1 - i, 8) for i in range(8)] + [(8, size - 15 + i) for i in range(8, 15)]
        for places in (first, second):
            for place, (column, row) in enumerate(places):
                self.set(column, row, bool(bits >> place & 1))
        self.set(8, size - 8, True)

    def place(self, words: bytes) -> None:
        """Write the bits in the zigzag from the lower right; what is left over stays light."""
        index, total, size = 0, len(words) * 8, self.size
        right = size - 1
        while right >= 1:
            if right == 6:
                right = 5
            upward = (right + 1) & 2 == 0
            for step in range(size):
                row = size - 1 - step if upward else step
                for column in (right, right - 1):
                    if not self.fixed[row][column] and index < total:
                        self.dark[row][column] = words[index >> 3] >> (7 - (index & 7)) & 1
                        index += 1
            right -= 2

    def masked(self, mask: int) -> list[bytearray]:
        rule = MASKS[mask]
        # every mask repeats after 12 modules both ways
        tiles = [bytes(rule(column, row) for column in range(12)) for row in range(12)]
        rows = []
        for number, row in enumerate(self.dark):
            tile = (tiles[number % 12] * (self.size // 12 + 1))[:self.size]
            rows.append(bytearray(bit ^ (flip & (not fixed)) for bit, flip, fixed in zip(row, tile, self.fixed[number])))
        return rows


MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


def penalty(rows: list[bytearray]) -> int:
    """The score of the four rules of the standard; the mask with the lowest one is used."""
    lines = [bytes(row) for row in rows] + [bytes(column) for column in zip(*rows)]
    score = 0
    finder = bytes((1, 0, 1, 1, 1, 0, 1))
    light = bytes(4)
    for line in lines:
        run, last = 0, -1
        for bit in line:
            if bit == last:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run, last = 1, bit
        padded = light + line + light  # the quiet zone is light
        found = padded.find(finder)
        while found >= 0:
            if padded[found - 4:found] == light or padded[found + 7:found + 11] == light:
                score += 40
            found = padded.find(finder, found + 1)
    for upper, lower in zip(rows, rows[1:]):
        above = [a + b for a, b in zip(upper, lower)]
        score += 3 * sum(1 for a, b in zip(above, above[1:]) if a + b in (0, 4))
    dark = sum(sum(row) for row in rows)
    total = len(rows) * len(rows)
    score += 10 * ((abs(dark * 20 - total * 10) + total - 1) // total - 1)
    return score


def qr_matrix(data: str | bytes, level: str = "M", version: int | None = None, mask: int | None = None,
              mode: str | None = None) -> tuple[list[list[bool]], int, int]:
    """The modules of a QR code (rows of dark flags, without quiet zone), its version and its mask.

    ``version``, ``mask`` and ``mode`` are chosen from the data when they are None."""
    if level not in LEVELS:
        raise ValueError(f"level must be one of {', '.join(LEVELS)}, not {level!r}")
    if version is not None:
        ctl.whole(version, "version", 1, 40)
    if mask is not None:
        ctl.whole(mask, "mask", 0, 7)
    if not data:
        raise ValueError("there is no data for the QR code")
    if len(data) > MAX_QR_DATA:
        raise ValueError(f"a QR code holds at most {MAX_QR_DATA} characters, not {len(data)}")
    if mode is None:
        mode = _mode_of(data)
    elif mode not in _MODE_BITS:
        raise ValueError(f"mode must be numeric, alphanumeric or byte, not {mode!r}")
    version, words = _codewords(data, level, version, mode)
    matrix = _Matrix(version)
    matrix.place(_interleave(words, version, level))
    best: tuple[int, int, list[bytearray]] | None = None
    for tried in [mask] if mask is not None else range(8):
        matrix.format(level, tried)
        rows = matrix.masked(tried)
        score = penalty(rows) if mask is None else 0
        if best is None or score < best[0]:
            best = score, tried, rows
    assert best is not None
    return [[bool(bit) for bit in row] for row in best[2]], version, best[1]


# -- symbols and export ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Symbol:
    """An encoded barcode. ``rows`` are the modules without the quiet zone (one row for a linear code),
    ``quiet`` the quiet zone left and right (and above and below a QR code) in modules, ``text`` what is
    written under it."""

    symbology: str
    rows: tuple[tuple[bool, ...], ...]
    quiet: tuple[int, int]
    text: str

    @property
    def linear(self) -> bool:
        return self.symbology != "qr"

    @property
    def columns(self) -> int:
        """The width in modules, quiet zones included."""
        return len(self.rows[0]) + sum(self.quiet)

    def bar_height(self, module: int) -> int:
        """A comfortable height in pixels for the bars of a linear code: 15% of its width and at least 40 modules."""
        return max(40 * module, round(self.columns * module * 0.15))

    def size(self, module: int, height: int | None = None) -> tuple[int, int]:
        """The width and height in pixels, quiet zones included, text not."""
        width = self.columns * module
        if not self.linear:
            return width, (len(self.rows) + sum(self.quiet)) * module
        return width, height or self.bar_height(module)

    def spans(self, row: tuple[bool, ...]) -> list[tuple[int, int]]:
        """The dark stretches of a row as (first column, width), quiet zone counted."""
        found, start = [], -1
        for column, dark in enumerate((*row, False)):
            if dark and start < 0:
                start = column
            elif not dark and start >= 0:
                found.append((start + self.quiet[0], column - start))
                start = -1
        return found

    def png(self, module: int, height: int | None = None, ink: paint.RGB = (0, 0, 0), back: paint.RGB = (255, 255, 255)) -> bytes:
        ctl.whole(module, "module", 1, 1000)
        width, tall = self.size(module, height)
        if width * tall > MAX_PIXELS:
            raise ValueError(f"a picture of {width} by {tall} pixels is too large; use a smaller module")
        light, dark = bytes((*back, 255)), bytes((*ink, 255))

        def line(row: tuple[bool, ...]) -> bytes:
            out = bytearray(light * width)
            for column, run in self.spans(row):
                out[column * module * 4:(column + run) * module * 4] = dark * (run * module)
            return bytes(out)

        if self.linear:
            return paint.png(width, tall, [line(self.rows[0])] * tall)
        margin = [light * width] * (self.quiet[0] * module)
        return paint.png(width, tall, margin + [pixels for row in self.rows for pixels in [line(row)] * module] + margin)

    def to_png(self, module: int = 4, height: int | None = None) -> bytes:
        """The symbol as a PNG file, black on white. ``height`` is for the bars of a linear code. No text."""
        if height is not None:
            ctl.whole(height, "height", 1, 100_000)
        return self.png(module, height)

    def to_svg(self, module: int = 4, height: int | None = None, show_text: bool = True) -> str:
        """The symbol as an SVG document, black on white, with the text under it when ``show_text`` is true."""
        ctl.whole(module, "module", 1, 1000)
        if height is not None:
            ctl.whole(height, "height", 1, 100_000)
        width, tall = self.size(module, height)
        label = self.text if show_text else ""
        total = tall + (module * 10 if label else 0)
        bars = []
        for number, row in enumerate(self.rows):
            top = 0 if self.linear else (number + self.quiet[0]) * module
            bars += [f"M{column * module} {top}h{run * module}v{tall if self.linear else module}h-{run * module}z"
                     for column, run in self.spans(row)]
        parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{total}" viewBox="0 0 {width} {total}">',
                 f'<rect width="{width}" height="{total}" fill="#fff"/>',
                 f'<path fill="#000" shape-rendering="crispEdges" d="{"".join(bars)}"/>']
        if label:
            clean = "".join(char if char.isprintable() else " " for char in label)
            parts.append(f'<text x="{width / 2:g}" y="{tall + module * 8}" font-family="monospace" font-size="{module * 8}" '
                         f'text-anchor="middle" fill="#000" xml:space="preserve">{escape(clean)}</text>')
        return "".join(parts) + "</svg>\n"

    def save(self, path: str | os.PathLike[str], **options: Any) -> None:
        """Write a ``.svg`` or ``.png`` file."""
        kind = os.path.splitext(os.fspath(path))[1].lower()
        if kind not in (".svg", ".png"):
            raise ValueError(f"a barcode is saved as .svg or .png, not {os.fspath(path)!r}")
        data = self.to_svg(**options).encode("utf-8") if kind == ".svg" else self.to_png(**options)
        with open(path, "wb") as file:
            file.write(data)


def encode(data: str | bytes, symbology: str = "code128", level: str = "M") -> Symbol:
    """The ``Symbol`` for ``data``. ``level`` is the error correction of a QR code and ignored by the others."""
    if symbology not in SYMBOLOGIES:
        raise ValueError(f"symbology must be one of {', '.join(SYMBOLOGIES)}, not {symbology!r}")
    if level not in LEVELS:
        raise ValueError(f"level must be one of {', '.join(LEVELS)}, not {level!r}")
    if symbology == "qr":
        matrix, _version, _mask = qr_matrix(data, level)
        text = data if isinstance(data, str) else ""
        return Symbol("qr", tuple(tuple(row) for row in matrix), (4, 4), text)
    if not isinstance(data, str) or not data:
        raise ValueError(f"{symbology} takes a non-empty text, not {data!r:.40}")
    if len(data) > MAX_LINEAR:
        raise ValueError(f"{symbology} takes at most {MAX_LINEAR} characters, not {len(data)}")
    if symbology == "code128":
        bits = _from_widths("".join(_C128[value] for value in code128_values(data)))
        return Symbol(symbology, (tuple(bits),), (10, 10), data)
    if symbology == "code39":
        bad = next((char for char in data if char not in _C39 or char == "*"), None)
        if bad is not None:
            raise ValueError(f"Code 39 has no {bad!r}: it takes digits, capital letters, space and - . $ / + %")
        widths = "1".join(_C39[char] for char in f"*{data}*")  # a narrow space between characters
        return Symbol(symbology, (tuple(_from_widths(widths)),), (10, 10), data)
    if symbology == "ean8":
        digits = _retail(data, 8, "EAN-8")
        bits = _ean_bits(digits[:4], digits[4:], "LLLL")
        return Symbol(symbology, (tuple(bits),), (7, 7), f"{digits[:4]} {digits[4:]}")
    if symbology == "upca":
        digits = _retail(data, 12, "UPC-A")
        bits = _ean_bits(digits[:6], digits[6:], "LLLLLL")
        return Symbol(symbology, (tuple(bits),), (9, 9), f"{digits[0]} {digits[1:6]} {digits[6:11]} {digits[11]}")
    digits = _retail(data, 13, "EAN-13")
    bits = _ean_bits(digits[1:7], digits[7:], _PARITY[int(digits[0])])
    return Symbol(symbology, (tuple(bits),), (11, 7), f"{digits[0]} {digits[1:7]} {digits[7:]}")


# -- the widget --------------------------------------------------------------------------------------------------------


class Barcode(ctl.Control):
    """Shows ``data`` as a barcode, dark on white in every theme, each module a whole number of pixels.

    The widget asks for the size of its symbol at ``module`` pixels (unless given, 2 design pixels, 4 for QR). In a
    larger or smaller space the modules grow or shrink in whole pixels; when not even one pixel per module
    fits, it says so and draws no half-readable symbol. ``value`` is the data. Empty data or None shows an
    empty white box. Data that the symbology cannot hold raises ValueError and leaves the widget as it was.
    """

    focusable = False

    def __init__(self, master: tk.Misc, data: str | bytes | None = "", symbology: str = "code128", level: str = "M",
                 show_text: bool = False, module: int | None = None, state: str = "normal", **options: Any) -> None:
        if module is not None:
            ctl.whole(module, "module", 1, 100)
        self._symbol = self._encode(data, symbology, level)
        self._data, self._symbology, self._level = data, symbology, level
        self._show_text, self._module = bool(show_text), module
        self._shown_module = 0
        self._given = {name for name in ("width", "height") if name in options}
        super().__init__(master, state=state, **options)
        self._request()

    @staticmethod
    def _encode(data: str | bytes | None, symbology: str, level: str) -> Symbol | None:
        if data is None or data == "" or data == b"":
            if symbology not in SYMBOLOGIES:
                raise ValueError(f"symbology must be one of {', '.join(SYMBOLOGIES)}, not {symbology!r}")
            if level not in LEVELS:
                raise ValueError(f"level must be one of {', '.join(LEVELS)}, not {level!r}")
            return None
        return encode(data, symbology, level)

    def _set(self, data: str | bytes | None, symbology: str, level: str) -> None:
        if (data, symbology, level) == (self._data, self._symbology, self._level):
            return
        self._symbol = self._encode(data, symbology, level)
        changed = data != self._data
        self._data, self._symbology, self._level = data, symbology, level
        self._request()
        self.invalidate()
        if changed:
            self._changed()

    @property
    def value(self) -> str | bytes | None:
        return self._data

    @value.setter
    def value(self, data: str | bytes | None) -> None:
        self._set(data, self._symbology, self._level)

    @property
    def symbology(self) -> str:
        return self._symbology

    @symbology.setter
    def symbology(self, symbology: str) -> None:
        self._set(self._data, symbology, self._level)

    @property
    def level(self) -> str:
        return self._level

    @level.setter
    def level(self, level: str) -> None:
        self._set(self._data, self._symbology, level)

    @property
    def show_text(self) -> bool:
        return self._show_text

    @show_text.setter
    def show_text(self, show: bool) -> None:
        self._show_text = bool(show)
        self._request()
        self.invalidate()

    @property
    def symbol(self) -> Symbol | None:
        """What is shown, or None when there is no data."""
        return self._symbol

    @property
    def module_size(self) -> int:
        """The pixels of one module as drawn last; 0 when nothing is drawn."""
        return self._shown_module

    def _natural_module(self) -> int:
        return self._module or self.px(4 if self._symbology == "qr" else 2)

    def _text_height(self) -> int:
        return self.font().metrics("linespace") + self.px(4) if self._show_text and self._symbol and self._symbol.text else 0

    def _request(self) -> None:
        if self._symbol is None:
            width = height = self.px(96)
        else:
            width, height = self._symbol.size(self._natural_module())
        wanted = {"width": width, "height": height + self._text_height()}
        self.configure(**{name: value for name, value in wanted.items() if name not in self._given})

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        ink = (0, 0, 0) if self.enabled else (110, 110, 110)  # still enough contrast to be scanned
        colour = look.hex_of(ink)
        symbol = self._symbol
        self._shown_module = 0
        if symbol is None:
            side = min(width, height)
            self.create_rectangle((width - side) // 2, (height - side) // 2, (width + side) // 2, (height + side) // 2,
                                  fill="#ffffff", width=0, tags="paper")
            return
        room = height - self._text_height()
        across = width // symbol.columns
        down = across if symbol.linear else room // (len(symbol.rows) + sum(symbol.quiet))
        module = min(across, down, self._module or across)
        if module < 1 or (symbol.linear and room < 8 * module):
            self.create_text(width // 2, height // 2, text="Too small for the barcode", fill=palette["text_muted"],
                             font=self.font(0.9), width=width, justify="center", tags="message")
            return
        bars = min(room, symbol.bar_height(max(module, self._natural_module()))) if symbol.linear else None
        wide, tall = symbol.size(module, bars)
        total = tall + self._text_height()
        label = symbol.text if self._show_text else ""
        font = self.font()
        if label:
            label = "".join(char if char.isprintable() else " " for char in label)
            label = ctl.fit_text(font, label, max(wide, width - self.px(8)))
        paper = max(wide, font.measure(label) + self.px(8)) if label else wide
        left, top = (width - wide) // 2, max(0, (height - total) // 2)
        self.create_rectangle((width - paper) // 2, top, (width - paper) // 2 + paper, top + total, fill="#ffffff", width=0, tags="paper")
        self._shown_module = module
        self.stamp(tk.PhotoImage(master=self, data=symbol.png(module, bars, ink), format="png"), left, top, tags="symbol")
        if label:
            self.create_text(width // 2, top + tall + self.px(2), text=label, anchor="n", fill=colour, font=font, tags="label")

    # -- export ------------------------------------------------------------------------------------------------------

    def _need_symbol(self) -> Symbol:
        if self._symbol is None:
            raise ValueError("there is no data to export")
        return self._symbol

    def to_svg(self, module: int = 4, height: int | None = None) -> str:
        """The symbol as an SVG document, with its text when ``show_text`` is on."""
        return self._need_symbol().to_svg(module, height, self._show_text)

    def to_png(self, module: int = 4, height: int | None = None) -> bytes:
        """The symbol as a PNG file, without text."""
        return self._need_symbol().to_png(module, height)

    def save(self, path: str | os.PathLike[str], module: int = 4, height: int | None = None) -> None:
        """Write a ``.svg`` or ``.png`` file."""
        options: dict[str, Any] = {"module": module, "height": height}
        if os.path.splitext(os.fspath(path))[1].lower() == ".svg":
            options["show_text"] = self._show_text
        self._need_symbol().save(path, **options)


__all__ = ["Barcode", "Symbol", "encode", "qr_matrix", "code128_values", "check_digit", "SYMBOLOGIES", "LEVELS"]
