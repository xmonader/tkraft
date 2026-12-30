"""ImageEditor: crop, turn and write on a picture, then save it as a PNG. Standard library; Pillow adds text and formats.

    editor = ImageEditor(parent, "screenshot.png")
    editor.on_change = lambda annotations: save_button.configure(state="normal")
    ...
    editor.save("for-the-report.png")

The strip at the top chooses a tool: select, crop, arrow, rectangle, ellipse, pen, highlighter, text, blur and block
out. Drag over the picture to draw. With the select tool a click chooses what was drawn, a drag moves it, its handles
resize it, a colour recolours it, and a double click edits a text. Crop shows handles over the whole picture and a
choice of ratios; Apply or Enter keeps the part, Cancel or Escape does not.

Nothing is lost until the picture is saved: turning, cropping and every mark can be undone. In the saved file the marks
are part of the pixels. A blocked out area holds black and nothing else, a cropped edge is not there, and no metadata of
the source is written. Blur makes large squares of the average colour; use block out for anything secret, as blurred
text can sometimes be guessed.

Without Pillow only PNG and GIF files and ``tk.PhotoImage`` objects open, the text tool is off, transparent parts turn
white, and a large picture is shown at a whole fraction of its size. Everything else works the same.

Keys on the picture: with a tool, Enter adds a mark in the middle. Arrows move the chosen mark or the crop by one pixel
of the picture (Shift: ten), Ctrl+arrows resize it, Page Up and Page Down choose the next mark, Delete removes it,
Enter edits a text or applies the crop, Escape lets go. Ctrl+Z undoes, Ctrl+Y and Ctrl+Shift+Z redo.
"""

from __future__ import annotations

import math
import os
import struct
import tempfile
import tkinter as tk
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import imaging as imaging
from . import look as look
from . import paint as paint
from . import tooltip as tooltips
from .press import Button, IconButton
from .undo import UndoManager

MAX_PIXELS = 40_000_000
MAX_BYTES = 200 * 1024 * 1024
MAX_MARKS = 1000
MAX_POINTS = 10_000
MAX_TEXT = 500
LINES = ("pen", "highlighter")
BOXES = ("rectangle", "ellipse", "blur", "blackout")
KINDS = ("arrow", "rectangle", "ellipse", "pen", "highlighter", "text", "blur", "blackout")
TOOLS = ("select", "crop", *KINDS)
NAMES = {"select": "Select", "crop": "Crop", "arrow": "Arrow", "rectangle": "Rectangle", "ellipse": "Ellipse", "pen": "Pen",
         "highlighter": "Highlighter", "text": "Text", "blur": "Blur", "blackout": "Block out"}
COLOURS = (("Red", "#e5484d"), ("Orange", "#f76b15"), ("Yellow", "#ffd60a"), ("Green", "#2b9a66"), ("Blue", "#0b73e0"),
           ("Black", "#111111"), ("White", "#ffffff"))
RATIOS: dict[str, float | None] = {"Free": None, "Original": 0.0, "1:1": 1.0, "4:3": 4 / 3, "3:4": 3 / 4, "3:2": 3 / 2,
                                   "2:3": 2 / 3, "16:9": 16 / 9, "9:16": 9 / 16}
FONTS = ("DejaVuSans.ttf", "arial.ttf", "Arial.ttf", "Helvetica.ttc", "LiberationSans-Regular.ttf")

Point = tuple[float, float]
Box = tuple[float, float, float, float]


@dataclass(frozen=True, eq=False)
class Annotation:
    """A mark on the picture. ``points`` are pixels of the picture as it was opened, before turning and cropping:
    two corners of a box, the ends of an arrow, the path of a pen, or the top left corner of a text."""

    kind: str
    points: tuple[Point, ...]
    colour: str = "#e5484d"
    width: float = 4.0  # of the line, or for a text the height of its letters

    text: str = ""

    def bounds(self) -> Box:
        xs, ys = [p[0] for p in self.points], [p[1] for p in self.points]
        return min(xs), min(ys), max(xs), max(ys)


@dataclass(frozen=True)
class _State:
    marks: tuple[Annotation, ...] = ()
    crop: tuple[int, int, int, int] = (0, 0, 1, 1)
    turns: int = 0  # quarter turns to the right, made after the crop
    mirrored: bool = False  # left and right exchanged, made after the turns


class _Pixels:
    """RGBA pixels in memory."""

    def __init__(self, width: int, height: int, data: bytearray) -> None:
        self.width, self.height, self.data = width, height, data

    def copy(self) -> _Pixels:
        return _Pixels(self.width, self.height, bytearray(self.data))

    def cropped(self, box: tuple[int, int, int, int]) -> _Pixels:
        left, top, right, bottom = box
        if box == (0, 0, self.width, self.height):
            return self
        rows = (self.data[(row * self.width + left) * 4:(row * self.width + right) * 4] for row in range(top, bottom))
        return _Pixels(right - left, bottom - top, bytearray(b"".join(rows)))

    def turned(self, turns: int, mirrored: bool) -> _Pixels:
        width, height = self.width, self.height
        if not turns % 4 and not mirrored:
            return self
        view = memoryview(self.data).cast("I")  # one item for each pixel
        turns %= 4
        if turns == 1:  # a row of the result is a column of the source, from the bottom up
            rows = [view[(height - 1) * width + x::-width].tobytes() for x in range(width)]
        elif turns == 2:
            rows = [view[(y + 1) * width - 1:y * width - 1 if y else None:-1].tobytes() for y in range(height - 1, -1, -1)]
        elif turns == 3:
            rows = [view[x::width].tobytes() for x in range(width - 1, -1, -1)]
        else:
            rows = [view[y * width:(y + 1) * width].tobytes() for y in range(height)]
        if turns % 2:
            width, height = height, width
        if mirrored:
            rows = [memoryview(row).cast("I")[::-1].tobytes() for row in rows]
        return _Pixels(width, height, bytearray(b"".join(rows)))

    def every(self, step: int) -> _Pixels:
        """Every ``step``-th pixel of every ``step``-th row."""
        view = memoryview(self.data).cast("I")
        rows = [view[y * self.width:(y + 1) * self.width:step].tobytes() for y in range(0, self.height, step)]
        return _Pixels(len(range(0, self.width, step)), len(rows), bytearray(b"".join(rows)))

    def png(self) -> bytes:
        stride = self.width * 4
        return paint.png(self.width, self.height, [self.data[row * stride:(row + 1) * stride] for row in range(self.height)])

    def ppm(self) -> bytes:
        rgb = bytearray(self.width * self.height * 3)
        for channel in range(3):
            rgb[channel::3] = self.data[channel::4]
        return b"P6 %d %d 255\n" % (self.width, self.height) + bytes(rgb)


# -- drawing marks into pixels ---------------------------------------------------------------------------------


def _rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


def _blend(target: _Pixels, cover: dict[int, dict[int, float]], colour: str, multiply: bool = False) -> None:
    data, ink = target.data, _rgb(colour)
    for row, columns in cover.items():
        for column, part in columns.items():
            if part <= 0:
                continue
            part = min(1.0, part)
            at = (row * target.width + column) * 4
            below = data[at + 3] / 255
            for channel in range(3):
                old = data[at + channel]
                new = old * ink[channel] / 255 if multiply and below else ink[channel]
                data[at + channel] = round(old + (new - old) * (part if below else 1.0))
            data[at + 3] = round(255 * (part + below * (1 - part)))


def _area(mark: Annotation, scale: float, width: int, height: int) -> tuple[int, int, int, int]:
    """The whole pixels a box touches: rounded outwards, so that nothing shows at an edge."""
    left, top, right, bottom = mark.bounds()
    return (max(0, math.floor(left * scale)), max(0, math.floor(top * scale)),
            min(width, math.ceil(right * scale)), min(height, math.ceil(bottom * scale)))


def _black_out(target: _Pixels, box: tuple[int, int, int, int]) -> None:
    left, top, right, bottom = box
    if right <= left:
        return
    line = b"\x00\x00\x00\xff" * (right - left)
    for row in range(top, bottom):
        at = (row * target.width + left) * 4
        target.data[at:at + len(line)] = line


def _mosaic(target: _Pixels, box: tuple[int, int, int, int], cell: int) -> None:
    left, top, right, bottom = box
    data, stride = target.data, target.width * 4
    for y in range(top, bottom, cell):
        rows = range(y, min(bottom, y + cell))
        for x in range(left, right, cell):
            wide = min(right, x + cell) - x
            sums = [sum(sum(data[row * stride + x * 4 + c:row * stride + (x + wide) * 4:4]) for row in rows) for c in range(4)]
            line = bytes(round(total / (wide * len(rows))) for total in sums) * wide
            for row in rows:
                data[row * stride + x * 4:row * stride + (x + wide) * 4] = line


def _head(start: Point, end: Point, width: float) -> tuple[Point, list[Point]]:
    """Where the shaft of an arrow ends and the triangle of its head."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    long = min(length, width * 4)
    base = end[0] - ux * long, end[1] - uy * long
    half = long * 0.55
    return base, [end, (base[0] - uy * half, base[1] + ux * half), (base[0] + uy * half, base[1] - ux * half)]


def _ellipse(left: float, top: float, right: float, bottom: float) -> list[Point]:
    rx, ry = (right - left) / 2, (bottom - top) / 2
    steps = max(24, min(720, int((rx + ry) / 2)))
    return [(left + rx + rx * math.cos(2 * math.pi * n / steps), top + ry + ry * math.sin(2 * math.pi * n / steps))
            for n in range(steps + 1)]


def _text_font(size: float) -> Any:
    from PIL import ImageFont

    for name in FONTS:
        try:
            return ImageFont.truetype(name, max(1, round(size)))
        except OSError:
            continue
    return ImageFont.load_default(size=max(1, round(size)))


def _text_mask(mark: Annotation, scale: float) -> tuple[Any, int, int]:
    """The letters of a text as a Pillow mask, and where its top left corner goes."""
    from PIL import Image, ImageDraw

    font = _text_font(mark.width * scale)
    measure = ImageDraw.Draw(Image.new("L", (1, 1)))
    box = measure.multiline_textbbox((0, 0), mark.text, font=font)
    mask = Image.new("L", (max(1, math.ceil(box[2])), max(1, math.ceil(box[3]))), 0)
    ImageDraw.Draw(mask).multiline_text((0, 0), mark.text, font=font, fill=255)
    return mask, round(mark.points[0][0] * scale), round(mark.points[0][1] * scale)


def draw_mark(target: _Pixels, mark: Annotation, scale: float = 1.0) -> None:
    """Put one mark into pixels that are ``scale`` times the size of the picture."""
    width, height = target.width, target.height
    thick = max(1.0, mark.width * scale)
    points = [(x * scale, y * scale) for x, y in mark.points]
    if mark.kind == "blackout":
        _black_out(target, _area(mark, scale, width, height))
        return
    if mark.kind == "blur":
        box = _area(mark, scale, width, height)
        side = min(box[2] - box[0], box[3] - box[1])
        _mosaic(target, box, max(2, round(max(12 * scale, mark.width * 4 * scale)), side // 8))
        return
    cover: dict[int, dict[int, float]] = {}
    if mark.kind == "text":
        mask, left, top = _text_mask(mark, scale)
        data = mask.tobytes()
        for row in range(max(0, -top), min(mask.height, height - top)):
            line = data[row * mask.width:(row + 1) * mask.width]
            cover[top + row] = {left + column: value / 255 for column, value in enumerate(line) if value and 0 <= left + column < width}
    elif mark.kind == "arrow":
        base, triangle = _head(points[0], points[1], thick)
        paint._stroke(cover, [points[0], base], thick, width, height)
        _blend(target, cover, mark.colour)
        cover = {}
        paint._fill(cover, triangle, width, height)
    elif mark.kind == "rectangle":
        (x0, y0), (x1, y1) = points
        paint._stroke(cover, [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], thick, width, height)
    elif mark.kind == "ellipse":
        left, top, right, bottom = mark.bounds()
        paint._stroke(cover, _ellipse(left * scale, top * scale, right * scale, bottom * scale), thick, width, height)
    else:
        paint._stroke(cover, points, thick * (4 if mark.kind == "highlighter" else 1), width, height)
    _blend(target, cover, mark.colour, multiply=mark.kind == "highlighter")


# -- opening ---------------------------------------------------------------------------------------------------


def has_pillow() -> bool:
    try:
        imaging.pillow()
    except imaging.MissingPillow:
        return False
    return True


def _check_size(width: int, height: int) -> None:
    if width < 1 or height < 1:
        raise imaging.ImagingError("the picture is empty")
    if width * height > MAX_PIXELS:
        raise imaging.ImagingError(f"the picture is too large: {width} by {height} pixels, and {MAX_PIXELS:,} are the most")


def _header_size(head: bytes) -> tuple[int, int]:
    """The size a PNG or GIF claims, read before anything is decoded."""
    if head[:8] == b"\x89PNG\r\n\x1a\n" and len(head) >= 24:
        width, height = struct.unpack(">II", head[16:24])
    elif head[:6] in (b"GIF87a", b"GIF89a") and len(head) >= 10:
        width, height = struct.unpack("<HH", head[6:10])
    else:
        raise imaging.MissingPillow("Without the Pillow package only PNG and GIF files open. Install it with: pip install Pillow")
    return width, height


def _from_photo(photo: tk.PhotoImage) -> _Pixels:
    width, height = photo.width(), photo.height()
    _check_size(width, height)
    flat = tk.PhotoImage(master=photo, width=width, height=height)
    flat.tk.call(flat, "put", "#ffffff", "-to", 0, 0, width, height)
    flat.tk.call(flat, "copy", photo)
    ppm = flat.tk.call(flat, "data", "-format", "ppm")
    rgb = ppm[len(ppm) - width * height * 3:]
    data = bytearray(b"\xff") * (width * height * 4)
    for channel in range(3):
        data[channel::4] = rgb[channel::3]
    return _Pixels(width, height, data)


def _from_pillow(image: Any) -> _Pixels:
    _check_size(*image.size)
    shown = image.convert("RGBA")
    return _Pixels(shown.width, shown.height, bytearray(shown.tobytes()))


def load_pixels(master: tk.Misc, source: Any) -> tuple[_Pixels, bool]:
    """The pixels of a path, ``tk.PhotoImage`` or Pillow image, and whether some of them are not opaque."""
    if isinstance(source, tk.PhotoImage):
        return _from_photo(source), False
    if isinstance(source, (str, os.PathLike)):
        path = os.fspath(source)
        try:
            if os.path.getsize(path) > MAX_BYTES:
                raise imaging.ImagingError(f"the file is larger than {MAX_BYTES // 1024 // 1024} MB")
            if not os.path.isfile(path):
                raise imaging.ImagingError("this is not a file")
            if not has_pillow():
                with open(path, "rb") as handle:
                    _check_size(*_header_size(handle.read(24)))
                return _from_photo(tk.PhotoImage(master=master, file=path)), False
            from PIL import Image, ImageOps

            try:
                with Image.open(path) as opened:
                    _check_size(*opened.size)
                    upright = ImageOps.exif_transpose(opened)
                    if upright.mode.startswith("I;16") or (upright.mode == "I" and opened.format == "PNG"):
                        upright = upright.convert("I").point(lambda value: value / 256).convert("L")  # else all but black turns white
                    pixels = _from_pillow(upright)
            except Image.DecompressionBombError as error:
                raise imaging.ImagingError(f"the picture is too large: {error}") from error
        except (OSError, ValueError, SyntaxError, tk.TclError) as error:  # Pillow raises the last two for damaged files
            raise imaging.ImagingError(f"cannot read {os.path.basename(path)}: {error}") from error
    elif hasattr(source, "convert") and hasattr(source, "size"):
        pixels = _from_pillow(source)
    else:
        raise ValueError(f"source must be a path, a PhotoImage, a Pillow image or None, not {source!r}")
    return pixels, pixels.data[3::4].count(255) != pixels.width * pixels.height


# -- the two strips of the toolbar ------------------------------------------------------------------------------


class _Strip(ctl.Control):
    """A row of choices of which one is taken: one Tab stop, Left and Right move."""

    CELL = 32

    def __init__(self, master: tk.Misc, keys: Sequence[str], names: dict[str, str], picture: Callable[..., None],
                 picked: Callable[[str], Any], chosen: str) -> None:
        self.keys, self.names, self.picture, self.picked = tuple(keys), names, picture, picked
        self.chosen = chosen
        self.off: set[str] = set()
        self._hover = -1
        self.default_size = (self.CELL * len(self.keys), 34)
        super().__init__(master)
        self._tip = tooltips.Tooltip(self, lambda: self.names[self.keys[self._hover]] if self._hover >= 0 else "")
        self.listen("<Motion>", lambda event: self._over(self._at(event.x)))
        self.listen("<Leave>", lambda _e: self._over(-1))
        self.listen("<ButtonRelease-1>", lambda event: self._take(self._at(event.x)))
        for sequence, step in (("<Left>", -1), ("<Right>", 1)):
            self.listen(sequence, lambda _e, step=step: self._step(step))

    def _at(self, x: int) -> int:
        number = int(x // self.px(self.CELL))
        return number if 0 <= number < len(self.keys) else -1

    def _over(self, number: int) -> None:
        if number != self._hover:
            self._hover = number
            self._tip.restart()
            self.invalidate()

    def _take(self, number: int) -> None:
        if self.enabled and number >= 0 and self.keys[number] not in self.off:
            self.picked(self.keys[number])

    def _step(self, step: int) -> str:
        usable = [key for key in self.keys if key not in self.off]
        if self.enabled:
            at = usable.index(self.chosen) if self.chosen in usable else 0
            self.picked(usable[(at + step) % len(usable)])
        return "break"

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        cell = self.px(self.CELL)
        for number, key in enumerate(self.keys):
            left = number * cell
            taken = key == self.chosen
            if taken:
                if self.classic:
                    self.round_rect(left + 1, 1, left + cell - 1, height - 1, self.px(3), fill=palette["surface_alt"], relief="pressed",
                                    tags="taken")
                else:
                    self.round_rect(left + 1, 1, left + cell - 1, height - 1, self.px(8), fill=palette["accent_soft"],
                                    outline=palette["accent"], tags="taken")
            elif number == self._hover and self.enabled and key not in self.off and not self.classic:
                self.round_rect(left + 1, 1, left + cell - 1, height - 1, self.px(8), fill=palette["hover"])
            ink = palette["text"] if self.enabled and key not in self.off else palette["text_disabled"]
            self.picture(self, key, left + cell / 2, height / 2, ink, palette)
            if taken and self._focused and self.enabled:
                self.ring(left, 0, left + cell, height, palette, self.px(8))


def _tool_picture(strip: _Strip, key: str, cx: float, cy: float, ink: str, palette: dict[str, str]) -> None:
    side = strip.px(16)
    unit = side / 16

    def at(*pairs: float) -> list[Point]:
        return [(pairs[i] * unit, pairs[i + 1] * unit) for i in range(0, len(pairs), 2)]

    shapes = {
        "select": [at(3, 2, 3, 13, 6, 10, 8, 14, 10, 13, 8, 9, 12, 9, 3, 2)],
        "crop": [at(4, 1, 4, 12, 15, 12), at(1, 4, 12, 4, 12, 15)],
        "arrow": [at(2, 14, 13, 3), at(6, 3, 13, 3, 13, 10)],
        "rectangle": [at(2, 3, 14, 3, 14, 13, 2, 13, 2, 3)],
        "ellipse": [_ellipse(2 * unit, 3 * unit, 14 * unit, 13 * unit)],
        "pen": [at(2, 12, 5, 8, 7, 10, 10, 5, 12, 7, 14, 3)],
        "highlighter": [at(5, 9, 11, 3, 13, 5, 7, 11, 5, 9), at(2, 14, 14, 14)],
        "text": [at(3, 3, 13, 3), at(8, 3, 8, 13)],
        "blur": [at(x, y, x, y) for x in (3, 8, 13) for y in (3, 8, 13)],
        "blackout": [at(3, y, 13, y) for y in range(4, 13)],
    }
    thick = 3.2 * unit if key == "blur" else 1.5 * unit
    image = paint.strokes(strip, side + 2, side + 2, [([(x + 1, y + 1) for x, y in line], thick, ink) for line in shapes[key]])
    strip.stamp(image, cx - side / 2 - 1, cy - side / 2 - 1, tags=key)


def _colour_picture(strip: _Strip, key: str, cx: float, cy: float, _ink: str, palette: dict[str, str]) -> None:
    fill = key if strip.enabled else look.blend(strip, key, palette["window"], 0.6)
    strip.disc(cx, cy, strip.px(9), fill=fill, outline=palette["border"], width=strip.px(1), tags=key)


class _Stage(ctl.Control):
    """The picture and what lies over it."""

    default_size = (480, 320)

    def __init__(self, editor: ImageEditor, master: tk.Misc) -> None:
        self.editor = editor
        super().__init__(master)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self.editor._draw(width, height, palette)


class ImageEditor(look.StateOption, look.Watchable, ttk.Frame):
    """Crop, turn and mark a picture. See the module text."""

    def __init__(self, master: tk.Misc, source: Any = None, state: str = "normal", **options: Any) -> None:
        self._check_state(state)
        super().__init__(master, **options)
        self._init_watch()
        self._init_state(state)
        self._base: _Pixels | None = None
        self._source: Any = None
        self._alpha = False
        self._now = _State()
        self._clean = _State()
        self._tool = "select"
        self._colour = COLOURS[0][1]
        self._selected: Annotation | None = None
        self._draft: Annotation | None = None  # being drawn or moved, not yet in the history
        self._moving: Annotation | None = None  # what the draft will replace
        self._cropping: tuple[int, int, int, int] | None = None
        self._ratio = "Free"
        self._grab: tuple[str, Any, Point] | None = None
        self._scale = 1.0
        self._offset = (0, 0)
        self._scaled: tuple[float, _Pixels] | None = None
        self._under: tuple[Any, _Pixels] | None = None  # the scaled picture with the marks below the draft
        self._shown: tuple[Any, tk.PhotoImage] | None = None
        self._entry: ttk.Entry | None = None
        self._entry_for: tuple[Point, Annotation | None] = ((0, 0), None)
        self.history = UndoManager(self, bind_keys=False)
        self.history.changed = lambda _manager: self._buttons()
        self._build()
        self.bind("<Destroy>", self._destroyed, add="+")
        self._apply_enabled()
        if source is not None:
            self.load(source)

    # -- building ----------------------------------------------------------------------------------------------

    def _build(self) -> None:
        gap = look.px(self, 8)
        top, second = ttk.Frame(self), ttk.Frame(self)
        top.pack(fill="x", pady=(0, gap))
        second.pack(fill="x", pady=(0, gap))
        self.tools = _Strip(top, TOOLS, NAMES, _tool_picture, self._tool_picked, "select")
        if not has_pillow():
            self.tools.off.add("text")
            self.tools.names = {**NAMES, "text": "Text needs the Pillow package"}
        self.tools.pack(side="left")
        self.redo_button = IconButton(top, "redo", self.redo, tooltip="Redo (Ctrl+Y)")
        self.undo_button = IconButton(top, "undo", self.undo, tooltip="Undo (Ctrl+Z)")
        self.redo_button.pack(side="right")
        self.undo_button.pack(side="right", padx=(gap, 0))
        names = {value: name for name, value in COLOURS}
        self.colours = _Strip(second, [value for _name, value in COLOURS], names, _colour_picture, self._colour_picked, self._colour)
        self.colours.pack(side="left")
        self.turn_buttons = []
        for icon, tip, command in (("rotate_left", "Turn left", lambda: self.rotate(-1)), ("rotate_right", "Turn right", self.rotate),
                                   ("mirror", "Flip left to right", self.flip)):
            button = IconButton(second, icon, command, tooltip=tip)
            button.pack(side="left", padx=(gap if not self.turn_buttons else 0, 0))
            self.turn_buttons.append(button)
        self.flip_down_button = Button(second, "Flip top to bottom", lambda: self.flip(vertical=True), kind="ghost")
        self.flip_down_button.pack(side="left")
        self.turn_buttons.append(self.flip_down_button)
        self.crop_bar = ttk.Frame(self)
        ttk.Label(self.crop_bar, text="Ratio").pack(side="left", padx=(0, gap))
        self._ratio_text = tk.StringVar(self, "Free")
        self.ratio_box = ttk.Combobox(self.crop_bar, textvariable=self._ratio_text, values=list(RATIOS), state="readonly", width=9)
        self.ratio_box.pack(side="left")
        look.trace(self, self._ratio_text, lambda: setattr(self, "ratio", self._ratio_text.get()))
        self.apply_button = Button(self.crop_bar, "Apply", self.apply_crop, kind="accent")
        self.cancel_button = Button(self.crop_bar, "Cancel", self.cancel_crop)
        self.apply_button.pack(side="left", padx=(gap, 0))
        self.cancel_button.pack(side="left", padx=(gap, 0))
        self.stage = _Stage(self, self)
        self.stage.pack(fill="both", expand=True)
        for sequence, call in (("<ButtonPress-1>", self._press), ("<B1-Motion>", self._drag), ("<ButtonRelease-1>", self._release),
                               ("<Double-Button-1>", self._double), ("<Motion>", self._motion), ("<Key>", self._key),
                               ("<Control-z>", lambda _e: self._key_history(self.undo)), ("<Control-y>", lambda _e: self._key_history(self.redo)),
                               ("<Control-Z>", lambda _e: self._key_history(self.redo))):
            self.stage.listen(sequence, call)

    @staticmethod
    def _key_history(step: Callable[[], bool]) -> str:
        step()
        return "break"

    def focus_set(self) -> None:
        self.stage.focus_set()

    # -- the picture -------------------------------------------------------------------------------------------

    def load(self, source: Any) -> None:
        """Open a path, a ``tk.PhotoImage``, a Pillow image or None. ImagingError says why a file cannot be read."""
        pixels, alpha = (None, False) if source is None else load_pixels(self, source)  # on failure nothing changes
        self._close_entry(False)
        self._base, self._alpha, self._source = pixels, alpha, source
        self._now = self._clean = _State(crop=(0, 0, pixels.width, pixels.height) if pixels else (0, 0, 1, 1))
        self._selected = self._draft = self._moving = self._cropping = self._grab = None
        self._scaled = self._under = self._shown = None
        if self._tool == "crop":
            self._tool = self.tools.chosen = "select"
            self.crop_bar.pack_forget()
        self.history.clear()
        self.tools.invalidate()
        self.stage.invalidate()
        self._changed()

    @property
    def source(self) -> Any:
        return self._source

    @property
    def size(self) -> tuple[int, int]:
        """The width and height the saved picture will have; (0, 0) without one."""
        if self._base is None:
            return 0, 0
        left, top, right, bottom = self._now.crop
        width, height = right - left, bottom - top
        return (height, width) if self._now.turns % 2 else (width, height)

    @property
    def modified(self) -> bool:
        return self._now != self._clean

    @property
    def value(self) -> tuple[Annotation, ...]:
        return self._now.marks

    @property
    def annotations(self) -> tuple[Annotation, ...]:
        return self._now.marks

    def render(self) -> tuple[int, int, bytes]:
        """The width, height and RGBA bytes of the picture as it will be saved."""
        if self._base is None:
            raise ValueError("there is no picture to render")
        self._close_entry(True)
        pixels = self._base.copy()
        for mark in self._now.marks:
            draw_mark(pixels, mark)
        result = pixels.cropped(self._now.crop).turned(self._now.turns, self._now.mirrored)
        return result.width, result.height, bytes(result.data)

    def save(self, path: str | os.PathLike[str]) -> None:
        """Write the picture as a PNG. A file that is there is replaced, and only once the new one is complete."""
        target = os.path.abspath(os.fspath(path))
        width, height, data = self.render()
        content = _Pixels(width, height, bytearray(data)).png()
        handle, temporary = tempfile.mkstemp(dir=os.path.dirname(target), suffix=".part")
        try:
            with os.fdopen(handle, "wb") as out:
                out.write(content)
            try:  # a file that is replaced keeps who may read it
                mode = os.stat(target).st_mode & 0o777
            except FileNotFoundError:
                mask = os.umask(0)  # mkstemp makes a private file: give it the usual permissions
                os.umask(mask)
                mode = 0o666 & ~mask
            os.chmod(temporary, mode)
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        self._clean = self._now

    # -- changes -----------------------------------------------------------------------------------------------

    def _set(self, state: _State) -> None:
        self._now = state
        if self._selected not in state.marks:
            self._selected = None
        self._draft = self._moving = None
        self.stage.invalidate()
        self._changed()

    def _do(self, name: str, state: _State, merge: Any = None) -> None:
        old = self._now
        if state == old:
            self.stage.invalidate()
            return
        self.history.record(name, lambda: self._set(old), lambda: self._set(state), merge)
        self._set(state)

    def undo(self) -> bool:
        if not self.enabled:
            return False
        self._close_entry(False)
        self.cancel_crop()
        return self.history.undo()

    def redo(self) -> bool:
        if not self.enabled:
            return False
        self._close_entry(False)
        self.cancel_crop()
        return self.history.redo()

    def _need_picture(self) -> _Pixels:
        if self._base is None:
            raise ValueError("there is no picture")
        return self._base

    def _default_width(self, kind: str) -> float:
        base = self._need_picture()
        side = max(base.width, base.height)
        return float(max(14, side // 30) if kind == "text" else max(3, side // 250))

    def _checked(self, mark: Annotation) -> Annotation:
        base = self._need_picture()
        if mark.kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}, not {mark.kind!r}")
        try:
            points = tuple((float(x), float(y)) for x, y in mark.points)
        except (TypeError, ValueError):
            raise ValueError(f"points must be (x, y) pairs, not {mark.points!r}") from None
        limit = 4 * max(base.width, base.height)
        if not all(math.isfinite(v) and -limit <= v <= limit for point in points for v in point):
            raise ValueError("points must be near the picture")
        wanted = 1 if mark.kind == "text" else 2
        if len(points) < wanted or (mark.kind not in LINES and len(points) != wanted) or len(points) > MAX_POINTS:
            raise ValueError(f"points of a {mark.kind} must be {wanted}{' or more' if mark.kind in LINES else ''}, not {len(points)}")
        if not isinstance(mark.colour, str) or len(mark.colour) != 7 or mark.colour[0] != "#" \
                or any(c not in "0123456789abcdefABCDEF" for c in mark.colour[1:]):
            raise ValueError(f"colour must be like #e5484d, not {mark.colour!r}")
        width = ctl.number(mark.width, "width")
        if not 0 < width <= limit:
            raise ValueError(f"width must be more than 0, not {mark.width!r}")
        if mark.kind == "text":
            if not isinstance(mark.text, str) or not mark.text.strip() or len(mark.text) > MAX_TEXT:
                raise ValueError(f"text must have 1 to {MAX_TEXT} characters, not {mark.text!r}")
            if not has_pillow():
                raise imaging.MissingPillow("Text needs the Pillow package. Install it with: pip install Pillow")
        return replace(mark, points=points, width=float(width))

    def add(self, kind: str, points: Iterable[Point], colour: str = "", width: float | None = None, text: str = "") -> Annotation:
        """Add a mark. ``points`` are pixels of the picture as opened. Without them colour and width are the usual ones."""
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}, not {kind!r}")
        if len(self._now.marks) >= MAX_MARKS:
            raise ValueError(f"a picture takes at most {MAX_MARKS} marks")
        colour = colour or ("#ffd60a" if kind == "highlighter" else self._colour)
        mark = self._checked(Annotation(kind, tuple(points), colour, self._default_width(kind) if width is None else width, text))
        self._do(f"Add {NAMES[kind].lower()}", replace(self._now, marks=(*self._now.marks, mark)))
        return mark

    def change(self, mark: Annotation, **changes: Any) -> Annotation:
        """Give a mark other ``points``, ``colour``, ``width`` or ``text``; returns the new mark that replaces it."""
        if mark not in self._now.marks:
            raise ValueError("this mark is not on the picture")
        unknown = set(changes) - {"points", "colour", "width", "text"}
        if unknown:
            raise ValueError(f"a mark has no {', '.join(sorted(unknown))} to change")
        new = self._checked(replace(mark, **changes))
        self._replace(mark, new, "Change")
        return new

    def _replace(self, old: Annotation, new: Annotation, name: str, merge: Any = None) -> None:
        chosen = self._selected is old
        marks = tuple(new if mark is old else mark for mark in self._now.marks)
        self._selected = None
        self._do(f"{name} {NAMES[new.kind].lower()}", replace(self._now, marks=marks), merge)
        if chosen:
            self._selected = new
            self.stage.invalidate()

    def remove(self, mark: Annotation) -> None:
        if mark not in self._now.marks:
            raise ValueError("this mark is not on the picture")
        self._do(f"Delete {NAMES[mark.kind].lower()}", replace(self._now, marks=tuple(m for m in self._now.marks if m is not mark)))

    @property
    def selected(self) -> Annotation | None:
        return self._selected

    @selected.setter
    def selected(self, mark: Annotation | None) -> None:
        if mark is not None and mark not in self._now.marks:
            raise ValueError("this mark is not on the picture")
        self._selected = mark
        self.stage.invalidate()

    def rotate(self, quarter_turns: int = 1) -> None:
        """Turn the picture as shown to the right, or left with -1."""
        if not self.enabled or self._base is None:
            return
        turns = ctl.whole(quarter_turns, "quarter_turns")
        now = self._now
        self._do("Turn", replace(now, turns=(now.turns + (-turns if now.mirrored else turns)) % 4))

    def flip(self, vertical: bool = False) -> None:
        """Exchange left and right of the picture as shown, or top and bottom."""
        if not self.enabled or self._base is None:
            return
        now = self._now
        self._do("Flip", replace(now, mirrored=not now.mirrored, turns=(now.turns + (2 if vertical else 0)) % 4))

    # -- cropping ----------------------------------------------------------------------------------------------

    @property
    def cropping(self) -> tuple[int, int, int, int] | None:
        """The box being chosen (pixels of the picture as opened), or None outside the crop tool."""
        return self._cropping

    @property
    def ratio(self) -> str:
        return self._ratio

    @ratio.setter
    def ratio(self, ratio: str) -> None:
        if ratio not in RATIOS:
            raise ValueError(f"ratio must be one of {', '.join(RATIOS)}, not {ratio!r}")
        self._ratio = ratio
        if self._ratio_text.get() != ratio:
            self._ratio_text.set(ratio)
        wanted = self._base_ratio()
        if self._cropping is not None and wanted:
            left, top, right, bottom = self._cropping
            width, height = min(right - left, (bottom - top) * wanted), min(bottom - top, (right - left) / wanted)
            x, y = (left + right - width) / 2, (top + bottom - height) / 2
            self._cropping = self._whole_box((x, y, x + width, y + height))
            self.stage.invalidate()

    def _base_ratio(self) -> float | None:
        """The chosen ratio as width to height of the picture as opened."""
        ratio, base = RATIOS[self._ratio], self._base
        if ratio is None or base is None:
            return None
        if ratio == 0.0:
            return base.width / base.height
        return 1 / ratio if self._now.turns % 2 else ratio

    def _whole_box(self, box: Box) -> tuple[int, int, int, int]:
        base = self._need_picture()
        left, top, right, bottom = (round(v) for v in box)
        left, top = max(0, min(base.width - 1, left)), max(0, min(base.height - 1, top))
        return left, top, max(left + 1, min(base.width, right)), max(top + 1, min(base.height, bottom))

    def begin_crop(self) -> None:
        self.tool = "crop"

    def apply_crop(self) -> None:
        if self._cropping is None or not self.enabled:
            return
        box = self._cropping
        self.tool = "select"
        self._do("Crop", replace(self._now, crop=box))

    def cancel_crop(self) -> None:
        if self._cropping is not None:
            self.tool = "select"

    # -- tools -------------------------------------------------------------------------------------------------

    @property
    def tool(self) -> str:
        return self._tool

    @tool.setter
    def tool(self, tool: str) -> None:
        if tool not in TOOLS:
            raise ValueError(f"tool must be one of {', '.join(TOOLS)}, not {tool!r}")
        if tool in self.tools.off:
            raise imaging.MissingPillow("Text needs the Pillow package. Install it with: pip install Pillow")
        self._close_entry(True)
        self._tool = self.tools.chosen = tool
        self._grab = self._draft = self._moving = None
        if tool != "select":
            self._selected = None
        if tool == "crop" and self._base is not None:
            self._cropping = self._now.crop
            self.crop_bar.pack(fill="x", pady=(0, look.px(self, 8)), before=self.stage)
            self.ratio = self._ratio
        else:
            self._cropping = None
            self.crop_bar.pack_forget()
        self.tools.invalidate()
        self.stage.invalidate()

    def _tool_picked(self, tool: str) -> None:
        self.tool = tool

    @property
    def colour(self) -> str:
        """The colour of the next marks."""
        return self._colour

    @colour.setter
    def colour(self, colour: str) -> None:
        self._checked_colour(colour)
        self._colour = self.colours.chosen = colour
        self.colours.invalidate()

    @staticmethod
    def _checked_colour(colour: Any) -> None:
        if not isinstance(colour, str) or len(colour) != 7 or colour[0] != "#" or any(c not in "0123456789abcdefABCDEF" for c in colour[1:]):
            raise ValueError(f"colour must be like #e5484d, not {colour!r}")

    def _colour_picked(self, colour: str) -> None:
        self.colour = colour
        if self._selected is not None and self._selected.kind not in ("blur", "blackout"):
            self._replace(self._selected, replace(self._selected, colour=colour), "Recolour")

    # -- from the picture to the screen -------------------------------------------------------------------------

    def _view_state(self) -> tuple[tuple[int, int, int, int], int, bool]:
        """Crop, turns and mirror as shown now: the whole picture while cropping."""
        base = self._need_picture()
        crop = (0, 0, base.width, base.height) if self._cropping is not None else self._now.crop
        return crop, self._now.turns, self._now.mirrored

    def to_view(self, x: float, y: float) -> Point:
        """Where a pixel of the picture as opened is on the stage."""
        (left, top, right, bottom), turns, mirrored = self._view_state()
        width, height = right - left, bottom - top
        u, v = x - left, y - top
        u, v = ((u, v), (height - v, u), (width - u, height - v), (v, width - u))[turns]
        if mirrored:
            u = (height if turns % 2 else width) - u
        return self._offset[0] + u * self._scale, self._offset[1] + v * self._scale

    def from_view(self, x: float, y: float) -> Point:
        """The pixel of the picture as opened under a point of the stage."""
        (left, top, right, bottom), turns, mirrored = self._view_state()
        width, height = right - left, bottom - top
        u, v = (x - self._offset[0]) / self._scale, (y - self._offset[1]) / self._scale
        if mirrored:
            u = (height if turns % 2 else width) - u
        u, v = ((u, v), (v, height - u), (width - u, height - v), (width - v, u))[turns]
        return u + left, v + top

    def _layout(self, width: int, height: int) -> None:
        (left, top, right, bottom), turns, _mirrored = self._view_state()
        wide, high = right - left, bottom - top
        if turns % 2:
            wide, high = high, wide
        margin = self.stage.px(12)
        scale = min(1.0, max(1, width - 2 * margin) / wide, max(1, height - 2 * margin) / high)
        if not has_pillow():
            scale = 1 / math.ceil(1 / scale - 1e-9)
        self._scale = scale
        self._offset = (round((width - wide * scale) / 2), round((height - high * scale) / 2))

    def _small(self) -> _Pixels:
        """The whole picture at the scale it is shown."""
        base = self._need_picture()
        if self._scaled is None or self._scaled[0] != self._scale:
            if self._scale >= 1:
                small = base
            elif has_pillow():
                from PIL import Image

                size = max(1, round(base.width * self._scale)), max(1, round(base.height * self._scale))
                image = Image.frombuffer("RGBA", (base.width, base.height), bytes(base.data), "raw", "RGBA", 0, 1)
                small = _Pixels(*size, bytearray(image.resize(size, Image.Resampling.BOX).tobytes()))
            else:
                small = base.every(round(1 / self._scale))
            self._scaled = (self._scale, small)
        return self._scaled[1]

    def _composite(self) -> _Pixels:
        """The scaled picture with its marks, the draft among them."""
        marks = self._now.marks
        at = next((i for i, mark in enumerate(marks) if mark is (self._moving or self._selected)), len(marks))
        below = marks[:at]
        key = (self._scale, below)
        if self._under is None or self._under[0] != key:
            under = self._small().copy()
            for mark in below:
                draw_mark(under, mark, self._scale)
            self._under = (key, under)
        pixels = self._under[1].copy()
        rest = list(marks[at:])
        if self._draft is not None:
            if self._moving is not None:
                rest = [self._draft if mark is self._moving else mark for mark in rest]
            else:
                rest.append(self._draft)
        for mark in rest:
            draw_mark(pixels, mark, self._scale)
        return pixels

    def _image(self) -> tk.PhotoImage:
        crop, turns, mirrored = self._view_state()
        key = (self._scale, self._now.marks, self._draft, crop, turns, mirrored, self._cropping)
        if self._shown is not None and self._shown[0] == key:
            return self._shown[1]
        pixels = self._composite()
        if self._cropping is not None:  # what will be cut off is darkened
            dimmed = _Pixels(pixels.width, pixels.height, bytearray(pixels.data))
            table = bytes(value * 2 // 5 for value in range(256))
            for channel in range(3):
                dimmed.data[channel::4] = bytes(dimmed.data[channel::4]).translate(table)
            left, top, right, bottom = (round(v * self._scale) for v in self._cropping)
            right, bottom = min(right, pixels.width), min(bottom, pixels.height)
            for row in range(top, bottom):
                a, b = (row * pixels.width + left) * 4, (row * pixels.width + right) * 4
                dimmed.data[a:b] = pixels.data[a:b]
            pixels = dimmed
        else:
            left, top, right, bottom = (round(v * self._scale) for v in crop)
            pixels = pixels.cropped((left, top, max(left + 1, min(right, pixels.width)), max(top + 1, min(bottom, pixels.height))))
        pixels = pixels.turned(turns, mirrored)
        data, kind = (pixels.png(), "png") if self._alpha else (pixels.ppm(), "ppm")
        image = tk.PhotoImage(master=self, data=data, format=kind)
        self._shown = (key, image)
        return image

    # -- drawing -----------------------------------------------------------------------------------------------

    def _handles(self) -> list[tuple[Any, Point]]:
        """The handles shown now: what each moves, and where it is on the stage."""
        if self._cropping is not None:
            box: Box = self._cropping
        else:
            mark = self._draft or self._selected
            if mark is None or mark.kind == "text" or (self._tool != "select"):
                return []
            if mark.kind == "arrow":
                return [(number, self.to_view(*point)) for number, point in enumerate(mark.points)]
            box = mark.bounds()
        left, top, right, bottom = box
        return [((fx, fy), self.to_view(left + (right - left) * fx, top + (bottom - top) * fy))
                for fx in (0, 0.5, 1) for fy in (0, 0.5, 1) if (fx, fy) != (0.5, 0.5)]

    def _text_size(self, mark: Annotation) -> tuple[float, float]:
        if not has_pillow():
            return mark.width, mark.width
        mask, _left, _top = _text_mask(mark, 1.0)
        return mask.width, mask.height

    def _mark_bounds(self, mark: Annotation) -> Box:
        if mark.kind == "text":
            (x, y), (wide, high) = mark.points[0], self._text_size(mark)
            return x, y, x + wide, y + high
        return mark.bounds()

    def _draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        stage = self.stage
        if self._base is None:
            stage.create_text(width / 2, height / 2, text="No picture", fill=palette["text_muted"], font=stage.font(), tags="empty")
            return
        self._layout(width, height)
        image = self._image()
        stage.create_image(*self._offset, image=image, anchor="nw", tags="picture")
        accent = look.style_colour(self, "focus", palette["accent"])
        thick = stage.px(1)
        if self._cropping is not None:
            left, top, right, bottom = self._cropping
            for number in (1, 2):
                stage.create_line(*self.to_view(left + (right - left) * number / 3, top), *self.to_view(left + (right - left) * number / 3, bottom),
                                  fill="#ffffff", width=thick, tags="third")
                stage.create_line(*self.to_view(left, top + (bottom - top) * number / 3), *self.to_view(right, top + (bottom - top) * number / 3),
                                  fill="#ffffff", width=thick, tags="third")
            stage.create_rectangle(*self.to_view(left, top), *self.to_view(right, bottom), outline="#ffffff", width=stage.px(2), tags="crop")
        elif (mark := self._draft or self._selected) is not None and self._tool == "select":
            left, top, right, bottom = self._mark_bounds(mark)
            stage.create_rectangle(*self.to_view(left, top), *self.to_view(right, bottom), outline=accent, width=thick, dash=(4, 3),
                                   tags="selection")
        for _part, (x, y) in self._handles():
            stage.disc(x, y, stage.px(5), fill="#ffffff", outline=accent, width=stage.px(2), tags="handle")
        if not self.enabled:
            veil = bytes((*paint.rgb(self, palette["window"]), 128)) * image.width()
            stage.stamp(tk.PhotoImage(master=self, data=paint.png(image.width(), image.height(), [veil] * image.height()), format="png"),
                        *self._offset, tags="veil")
        if stage._focused and self.enabled:
            line = look.focus_width(self)
            stage.create_rectangle(line // 2, line // 2, width - (line + 1) // 2, height - (line + 1) // 2, outline=accent, width=line,
                                   tags="ring")
        if self._entry is not None:
            self._place_entry()

    # -- the mouse ---------------------------------------------------------------------------------------------

    def _ready(self) -> bool:
        return self.enabled and self._base is not None

    def _reach(self) -> float:
        return self.stage.px(8) / self._scale

    def mark_at(self, x: float, y: float) -> Annotation | None:
        """The topmost mark at a pixel of the picture as opened."""
        reach = self._reach()
        for mark in reversed(self._now.marks):
            if mark.kind in ("arrow", *LINES):
                half = mark.width * (2 if mark.kind == "highlighter" else 0.5)
                for (ax, ay), (bx, by) in zip(mark.points, mark.points[1:]):
                    dx, dy = bx - ax, by - ay
                    square = dx * dx + dy * dy
                    t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / square)) if square else 0.0
                    if math.hypot(x - ax - t * dx, y - ay - t * dy) <= half + reach:
                        return mark
                continue
            left, top, right, bottom = self._mark_bounds(mark)
            if left - reach <= x <= right + reach and top - reach <= y <= bottom + reach:
                return mark
        return None

    def _handle_at(self, x: float, y: float) -> Any:
        found = [(math.hypot(x - hx, y - hy), number) for number, (_part, (hx, hy)) in enumerate(self._handles())]
        near = min(found, default=(math.inf, -1))
        return self._handles()[near[1]][0] if near[0] <= self.stage.px(9) else None

    def _press(self, event: tk.Event) -> None:
        if not self._ready():
            return
        self._close_entry(True)
        point = self.from_view(event.x, event.y)
        handle = self._handle_at(event.x, event.y)
        if self._cropping is not None:
            left, top, right, bottom = self._cropping
            if handle is not None:
                self._grab = ("crop", handle, point)
            elif left <= point[0] <= right and top <= point[1] <= bottom:
                self._grab = ("move-crop", self._cropping, point)
            return
        if self._tool == "select":
            if handle is not None and self._selected is not None:
                self._grab = ("handle", handle, point)
            else:
                self._selected = self.mark_at(*point)
                self._grab = ("move", None, point) if self._selected is not None else None
            self._moving = self._selected if self._grab else None
            self.stage.invalidate()
        elif self._tool == "text":
            self._open_entry(point, None)
        else:
            self._grab = ("new", None, self._inside(point))

    def _inside(self, point: Point) -> Point:
        left, top, right, bottom = self._now.crop
        return max(left, min(right, point[0])), max(top, min(bottom, point[1]))

    def _drag(self, event: tk.Event) -> None:
        if self._grab is None or not self._ready():
            return
        kind, what, start = self._grab
        point = self.from_view(event.x, event.y)
        if kind == "new":
            point = self._inside(point)
            colour = "#ffd60a" if self._tool == "highlighter" else self._colour
            if self._tool in LINES:
                points = self._draft.points if self._draft else (start,)
                if len(points) < MAX_POINTS and math.dist(points[-1], point) * self._scale >= 2:
                    points = (*points, point)
                if len(points) < 2:
                    return
            else:
                points = (start, point)
            self._draft = Annotation(self._tool, points, colour, self._default_width(self._tool))
        elif kind == "move" and self._moving is not None:
            dx, dy = point[0] - start[0], point[1] - start[1]
            if self._draft is None and math.hypot(dx, dy) * self._scale < 3:
                return  # a shaky click only chooses
            self._draft = replace(self._moving, points=tuple((x + dx, y + dy) for x, y in self._moving.points))
        elif kind == "handle" and self._moving is not None:
            self._draft = self._resized(self._moving, what, point)
        elif kind == "crop":
            self._cropping = self._crop_resized(what, point)
            self._grab = (kind, what, start)
        elif kind == "move-crop":
            base = self._need_picture()
            left, top, right, bottom = what
            dx = max(-left, min(base.width - right, round(point[0] - start[0])))
            dy = max(-top, min(base.height - bottom, round(point[1] - start[1])))
            self._cropping = (left + dx, top + dy, right + dx, bottom + dy)
        self.stage.invalidate()

    def _release(self, _event: tk.Event) -> None:
        grab, self._grab = self._grab, None
        draft, moving = self._draft, self._moving
        self._draft = self._moving = None
        if grab is None or draft is None or not self._ready():
            return
        if grab[0] == "new":
            left, top, right, bottom = draft.bounds()
            if math.hypot(right - left, bottom - top) * self._scale < 4 or len(self._now.marks) >= MAX_MARKS:
                self.stage.invalidate()  # a click, not a drawing
                return
            self._do(f"Add {NAMES[draft.kind].lower()}", replace(self._now, marks=(*self._now.marks, draft)))
        elif moving is not None:
            self._replace(moving, draft, "Move" if grab[0] == "move" else "Resize")

    def _resized(self, mark: Annotation, handle: Any, point: Point) -> Annotation:
        if mark.kind == "arrow":
            points = list(mark.points)
            points[handle] = point
            return replace(mark, points=tuple(points))
        left, top, right, bottom = mark.bounds()
        fx, fy = handle
        new_left, new_right = (point[0], right) if fx == 0 else (left, point[0]) if fx == 1 else (left, right)
        new_top, new_bottom = (point[1], bottom) if fy == 0 else (top, point[1]) if fy == 1 else (top, bottom)
        if mark.kind not in LINES:
            return replace(mark, points=((new_left, new_top), (new_right, new_bottom)))
        across = (new_right - new_left) / (right - left) if right > left else 1
        down = (new_bottom - new_top) / (bottom - top) if bottom > top else 1
        return replace(mark, points=tuple((new_left + (x - left) * across, new_top + (y - top) * down) for x, y in mark.points))

    def _crop_resized(self, handle: tuple[float, float], point: Point) -> tuple[int, int, int, int]:
        """The crop box after its handle went to ``point``, inside the picture and in the chosen ratio."""
        assert self._cropping is not None
        base = self._need_picture()
        left, top, right, bottom = self._cropping
        fx, fy = handle
        x, y = max(0.0, min(base.width, point[0])), max(0.0, min(base.height, point[1]))
        ratio = self._base_ratio()
        if ratio is None:
            new_left, new_right = (min(x, right - 1), right) if fx == 0 else (left, max(x, left + 1)) if fx == 1 else (left, right)
            new_top, new_bottom = (min(y, bottom - 1), bottom) if fy == 0 else (top, max(y, top + 1)) if fy == 1 else (top, bottom)
            return self._whole_box((new_left, new_top, new_right, new_bottom))
        # The opposite corner or the middle of the opposite side stays where it is.
        ax = {0: right, 1: left, 0.5: (left + right) / 2}[fx]
        ay = {0: bottom, 1: top, 0.5: (top + bottom) / 2}[fy]
        sx, sy = -1 if fx == 0 else 1, -1 if fy == 0 else 1
        room_x = 2 * min(ax, base.width - ax) if fx == 0.5 else (ax if sx < 0 else base.width - ax)
        room_y = 2 * min(ay, base.height - ay) if fy == 0.5 else (ay if sy < 0 else base.height - ay)
        wide = abs(x - ax) if fx != 0.5 else abs(y - ay) * ratio
        if fx != 0.5 and fy != 0.5:
            wide = max(wide, abs(y - ay) * ratio)
        wide = max(1.0, ratio, min(wide, room_x, room_y * ratio))
        high = wide / ratio
        new_left = ax - wide / 2 if fx == 0.5 else min(ax, ax + sx * wide)
        new_top = ay - high / 2 if fy == 0.5 else min(ay, ay + sy * high)
        return self._whole_box((new_left, new_top, new_left + wide, new_top + high))

    def _double(self, event: tk.Event) -> None:
        if not self._ready() or self._tool != "select":
            return
        mark = self.mark_at(*self.from_view(event.x, event.y))
        if mark is not None and mark.kind == "text" and has_pillow():
            self._grab = self._moving = self._draft = None
            self._open_entry(mark.points[0], mark)

    def _motion(self, event: tk.Event) -> None:
        cursor = ""
        if self._ready():
            if self._handle_at(event.x, event.y) is not None:
                cursor = "crosshair"
            elif self._tool == "select":
                cursor = "fleur" if self.mark_at(*self.from_view(event.x, event.y)) is not None else ""
            elif self._tool != "crop":
                cursor = "xterm" if self._tool == "text" else "crosshair"
        self.stage.configure(cursor=cursor)

    # -- typing a text -----------------------------------------------------------------------------------------

    @property
    def entry(self) -> ttk.Entry | None:
        """The field in which a text is being typed."""
        return self._entry

    def _open_entry(self, point: Point, mark: Annotation | None) -> None:
        self._entry_for = (point, mark)
        entry = self._entry = ttk.Entry(self.stage, width=24)
        if mark is not None:
            entry.insert(0, mark.text)
            entry.select_range(0, "end")
        for sequence in ("<Return>", "<KP_Enter>"):
            entry.bind(sequence, lambda _e: self._close_entry(True, True))
        entry.bind("<Escape>", lambda _e: self._close_entry(False, True))
        entry.bind("<FocusOut>", lambda _e: self._close_entry(True))
        self._place_entry()
        entry.focus_force()

    def _place_entry(self) -> None:
        assert self._entry is not None
        x, y = self.to_view(*self._entry_for[0])
        self._entry.place(x=max(0, min(x, self.stage.winfo_width() - self._entry.winfo_reqwidth())), y=max(0, y))

    def _close_entry(self, keep: bool, refocus: bool = False) -> str:
        entry, self._entry = self._entry, None
        if entry is None:
            return "break"
        text = entry.get()[:MAX_TEXT]
        point, mark = self._entry_for
        entry.destroy()
        if keep and text.strip():
            if mark is None:
                self.add("text", [point], text=text)
            elif text != mark.text and mark in self._now.marks:
                self.change(mark, text=text)
        if refocus:
            self.stage.focus_set()
        return "break"

    # -- the keys ----------------------------------------------------------------------------------------------

    def _key(self, event: tk.Event) -> str | None:
        if not self._ready():
            return None
        key = event.keysym
        state = event.state if isinstance(event.state, int) else 0
        steps = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}
        if key in steps:
            amount = 10 if state & 0x1 else 1
            return self._nudge(steps[key][0] * amount, steps[key][1] * amount, bool(state & 0x4))
        if state & 0x4:
            return None
        if key in ("Return", "KP_Enter"):
            if self._cropping is not None:
                self.apply_crop()
            elif self._selected is not None and self._selected.kind == "text" and has_pillow():
                self._open_entry(self._selected.points[0], self._selected)
            elif self._tool in KINDS:
                self._add_in_middle()
        elif key == "Escape":
            if self._cropping is not None:
                self.cancel_crop()
            else:
                self._selected = self._draft = self._moving = self._grab = None
                self.tool = "select"
        elif key in ("Delete", "BackSpace") and self._selected is not None:
            self.remove(self._selected)
        elif key in ("Prior", "Next") and self._now.marks and self._cropping is None:
            marks = self._now.marks
            back = key == "Prior"
            at = marks.index(self._selected) if self._selected in marks else (0 if back else -1)
            self.tool = "select"
            self.selected = marks[(at + (-1 if back else 1)) % len(marks)]
        else:
            return None
        return "break"

    def _add_in_middle(self) -> None:
        """A mark of the chosen kind in the middle of the picture, chosen so that the arrows can place it."""
        kind = self._tool
        left, top, right, bottom = self._now.crop
        x, y, wide, high = (left + right) / 2, (top + bottom) / 2, (right - left) / 4, (bottom - top) / 4
        if kind == "text":
            self._open_entry((x - wide / 2, y), None)
            return
        points = ((x - wide / 2, y), (x + wide / 2, y)) if kind in ("arrow", *LINES) else ((x - wide / 2, y - high / 2), (x + wide / 2, y + high / 2))
        mark = self.add(kind, points)
        self.tool = "select"
        self.selected = mark

    def _nudge(self, dx: int, dy: int, resize: bool) -> str | None:
        """Move the chosen mark or crop, or with ``resize`` its right and bottom edge."""
        if self._cropping is not None:
            base = self._need_picture()
            (x0, y0), (dx_b, dy_b) = self._turn_step(0, 0), self._turn_step(dx, dy)
            dx, dy = dx_b - x0, dy_b - y0
            left, top, right, bottom = self._cropping
            if resize:
                self._cropping = self._crop_resized((1, 1), (right + dx, bottom + dy))
            else:
                dx = max(-left, min(base.width - right, dx))
                dy = max(-top, min(base.height - bottom, dy))
                self._cropping = (left + dx, top + dy, right + dx, bottom + dy)
            self.stage.invalidate()
            return "break"
        mark = self._selected
        if mark is None:
            return None
        dx, dy = self._turn_step(dx, dy)
        if not resize:
            new = replace(mark, points=tuple((x + dx, y + dy) for x, y in mark.points))
        elif mark.kind == "text":
            new = replace(mark, width=max(4.0, mark.width + dx + dy))
        elif mark.kind == "arrow":
            new = replace(mark, points=(mark.points[0], (mark.points[1][0] + dx, mark.points[1][1] + dy)))
        else:
            _left, _top, right, bottom = mark.bounds()
            new = self._resized(mark, (1, 1), (right + dx, bottom + dy))
        self._replace(mark, new, "Resize" if resize else "Move", merge=("nudge", resize, len(self._now.marks), mark.kind, self._now.marks.index(mark)))
        return "break"

    def _turn_step(self, dx: int, dy: int) -> tuple[int, int]:
        """A step on the screen as a step in the picture as opened."""
        if self._now.mirrored:
            dx = -dx
        return ((dx, dy), (dy, -dx), (-dx, -dy), (-dy, dx))[self._now.turns]

    # -- state and end ---------------------------------------------------------------------------------------------

    def _buttons(self) -> None:
        if not look.alive(self):
            return
        self.undo_button.set_enabled(self.enabled and self.history.can_undo)
        self.redo_button.set_enabled(self.enabled and self.history.can_redo)

    def _apply_enabled(self) -> None:
        if not hasattr(self, "stage"):
            return
        on = self.enabled
        if not on:
            self._close_entry(False)
            self._grab = self._draft = self._moving = None
        for widget in (self.tools, self.colours, self.stage, *self.turn_buttons, self.apply_button, self.cancel_button):
            widget.set_enabled(on)
        self.ratio_box.configure(state="readonly" if on else "disabled")
        self._buttons()
        self.stage.invalidate()

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self:
            self._base = self._scaled = self._under = self._shown = None
            self._entry = None
            self.history.changed = None


__all__ = ["ImageEditor", "Annotation", "draw_mark", "load_pixels", "has_pillow", "KINDS", "TOOLS", "RATIOS"]
