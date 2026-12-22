"""Loading, fitting and resizing pictures (standard library only; Pillow when a format needs it).

PNG, GIF and PPM load with Tk alone. JPEG and WebP need Pillow, which is imported the first time
such a file is opened: without it ``MissingPillow`` says which package to install. A ``Source``
holds one picture and draws it into a box with a fit mode (``FIT_MODES``); the result is cached by
file, modification time, mode, box and display scale, so a resize that repeats a size costs nothing.

Tk can only enlarge and shrink by whole-number ratios, so without Pillow a picture is scaled by the
closest ratio ``zoom / subsample`` (at most 8 and 64; whole steps beyond that) and cut or padded to the
exact box: the box is exact, the picture inside it is within about 3 percent of the true scale (more beyond
those limits). Pillow resamples exactly.
"""

from __future__ import annotations

import base64
import os
import tkinter as tk
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

FIT_MODES = ("none", "stretch", "contain", "cover", "centre", "tile")
NATIVE_EXTENSIONS = (".png", ".gif", ".ppm", ".pgm", ".pnm")
PILLOW_EXTENSIONS = (".jpg", ".jpeg", ".jpe", ".webp")
CACHE_LIMIT = 48
MAX_ZOOM, MAX_SUBSAMPLE = 8, 64


class ImagingError(Exception):
    """A picture could not be read or drawn; the message is meant for the person using the program."""


class MissingPillow(ImagingError):
    """A JPEG or WebP picture was asked for and Pillow is not installed."""


def extension(path: str) -> str:
    return os.path.splitext(str(path))[1].lower()


def needs_pillow(path: str) -> bool:
    return extension(path) in PILLOW_EXTENSIONS


def missing_pillow_message(path: str) -> str:
    kind = extension(path).lstrip(".").upper() or "These"
    kind = "JPEG" if kind in {"JPG", "JPE"} else kind
    return f"{kind} pictures need the Pillow package. Install it with: pip install Pillow"


def pillow() -> Any:
    """The ``PIL.Image`` module, imported now (never at start-up)."""
    try:
        from PIL import Image
    except ImportError as error:
        raise MissingPillow("JPEG and WebP pictures need the Pillow package. Install it with: pip install Pillow") from error
    return Image


@dataclass(frozen=True)
class Plan:
    """How a picture of a given size sits in a box: its drawn size and where its top-left corner is
    (a negative offset means the picture is cut by the box). ``tiled`` repeats it over the box."""

    width: int
    height: int
    x: int
    y: int
    tiled: bool = False


def plan(mode: str, source: tuple[int, int], box: tuple[int, int], scale: float = 1.0) -> Plan:
    """The drawn size and offset of ``source`` pixels in ``box`` pixels for a fit ``mode``.

    ``none``, ``centre`` and ``tile`` keep the natural size times ``scale`` (the display scale of the
    program); ``stretch`` fills the box; ``contain`` fits inside it; ``cover`` fills it and is cut.
    """
    if mode not in FIT_MODES:
        raise ValueError(f"unknown fit mode {mode!r} (choose from {', '.join(FIT_MODES)})")
    sw, sh = max(1, source[0]), max(1, source[1])
    bw, bh = max(1, box[0]), max(1, box[1])
    natural = (max(1, round(sw * scale)), max(1, round(sh * scale)))
    if mode == "stretch":
        return Plan(bw, bh, 0, 0)
    if mode in {"contain", "cover"}:
        ratio = min(bw / sw, bh / sh) if mode == "contain" else max(bw / sw, bh / sh)
        width, height = max(1, round(sw * ratio)), max(1, round(sh * ratio))
        return Plan(width, height, (bw - width) // 2, (bh - height) // 2)
    if mode == "centre":
        return Plan(natural[0], natural[1], (bw - natural[0]) // 2, (bh - natural[1]) // 2)
    return Plan(natural[0], natural[1], 0, 0, tiled=mode == "tile")


def ratio(target: int, source: int, at_least: bool = False, at_most: bool = False) -> tuple[int, int]:
    """The ``(zoom, subsample)`` pair nearest to ``target / source``; with ``at_least`` it is never
    smaller, with ``at_most`` never larger."""
    target, source = max(1, target), max(1, source)
    if target > source * MAX_ZOOM:
        zoom = -(-target // source) if at_least else target // source if at_most else round(target / source)
        return zoom, 1
    if target * MAX_SUBSAMPLE < source:
        subsample = source // target if at_least else -(-source // target) if at_most else round(source / target)
        return 1, subsample
    wanted = target / source
    best = (1, 1)
    best_error = float("inf")
    for zoom in range(1, MAX_ZOOM + 1):
        for subsample in range(1, MAX_SUBSAMPLE + 1):
            value = zoom / subsample
            if at_least and value < wanted - 1e-9:
                continue
            if at_most and value > wanted + 1e-9:
                continue
            error = abs(value - wanted) / wanted
            if error < best_error - 1e-12:
                best, best_error = (zoom, subsample), error
    return best


def _shown_part(offset: int, box: int, source: int, zoom: int) -> tuple[int, int]:
    """The source pixels (first, past the last) of one axis that end up in the box; all of them up to MAX_ZOOM."""
    if zoom <= MAX_ZOOM or offset >= 0:
        return 0, source
    return min(source - 1, -offset // zoom), min(source, -(-(box - offset) // zoom))


_cache: OrderedDict[tuple[Any, ...], tk.PhotoImage] = OrderedDict()


def _alive(image: tk.PhotoImage) -> bool:
    try:
        image.width()
    except tk.TclError:
        return False
    return True


class Source:
    """One picture file. Make it once; ``render`` it as often as the box changes."""

    def __init__(self, master: tk.Misc, path: str) -> None:
        self.master = master
        self.path = path
        self._mtime = 0
        self._photo: tk.PhotoImage | None = None
        self._pil: Any = None
        self._load()

    # -- loading -------------------------------------------------------------------------

    def _load(self) -> None:
        path = self.path
        try:
            self._mtime = os.stat(path).st_mtime_ns
        except OSError as error:
            raise ImagingError(f"cannot read {os.path.basename(path) or 'the picture'}: {error.strerror or error}") from error
        if needs_pillow(path):
            image_module = pillow()
            try:
                self._pil = image_module.open(path)
                self._pil.load()
            except (OSError, ValueError, image_module.DecompressionBombError) as error:  # PIL.UnidentifiedImageError is an OSError
                raise ImagingError(f"cannot read {os.path.basename(path)}: {error}") from error
            self.width, self.height = self._pil.size
            return
        try:
            self._photo = tk.PhotoImage(master=self.master, file=path)
        except tk.TclError as error:
            raise ImagingError(f"cannot read {os.path.basename(path)}: {error}") from error
        self.width, self.height = self._photo.width(), self._photo.height()

    # -- drawing -------------------------------------------------------------------------

    def render(self, mode: str, width: int, height: int, scale: float = 1.0, at_most: bool = False) -> tk.PhotoImage:
        """The picture drawn into a ``width`` x ``height`` box. Cached; do not modify the result.
        ``at_most`` keeps the picture inside the box when Tk's whole-number ratios cannot hit it."""
        box = (max(1, int(width)), max(1, int(height)))
        key = (id(self.master._root()), self.path, self._mtime, mode, box, round(scale, 3), at_most)
        found = _cache.get(key)
        if found is not None and _alive(found):
            _cache.move_to_end(key)
            return found
        placed = plan(mode, (self.width, self.height), box, scale)
        image = self._draw_pillow(placed, box) if self._pil is not None else self._draw_tk(placed, box, at_most)
        _cache[key] = image
        while len(_cache) > CACHE_LIMIT:
            _cache.popitem(last=False)
        return image

    def _draw_tk(self, placed: Plan, box: tuple[int, int], at_most: bool = False) -> tk.PhotoImage:
        assert self._photo is not None
        scaled, cut_x, cut_y = self._scaled_photo(placed, box, at_most)
        out = tk.PhotoImage(master=self.master, width=box[0], height=box[1])
        call = out.tk.call
        if placed.tiled:
            call(out, "copy", scaled, "-to", 0, 0, box[0], box[1])
            return out
        sx, sy = max(0, -placed.x) - cut_x, max(0, -placed.y) - cut_y
        dx, dy = max(0, placed.x), max(0, placed.y)
        width = min(scaled.width() - sx, box[0] - dx)
        height = min(scaled.height() - sy, box[1] - dy)
        if width > 0 and height > 0:
            call(out, "copy", scaled, "-from", sx, sy, sx + width, sy + height, "-to", dx, dy)
        return out

    def _scaled_photo(
        self, placed: Plan, box: tuple[int, int], at_most: bool = False
    ) -> tuple[tk.PhotoImage, int, int]:
        """The picture at its drawn size, and how many drawn pixels were left off its left and top."""
        assert self._photo is not None
        photo = self._photo
        if (placed.width, placed.height) == (photo.width(), photo.height()):
            return photo, 0, 0
        # Cover and stretch must reach the box, so they never round down.
        reach = placed.x <= 0 and placed.y <= 0 and not placed.tiled
        zx, sx = ratio(placed.width, photo.width(), reach and not at_most, at_most)
        zy, sy = ratio(placed.height, photo.height(), reach and not at_most, at_most)
        # Covering a box with a thin strip enlarges it hundreds of times: enlarge only what the box shows.
        left, right = _shown_part(placed.x, box[0], photo.width(), zx)
        top, bottom = _shown_part(placed.y, box[1], photo.height(), zy)
        out = tk.PhotoImage(master=self.master)
        out.tk.call(out, "copy", photo, "-from", left, top, right, bottom, "-zoom", zx, zy, "-subsample", sx, sy)
        return out, left * zx, top * zy

    def _draw_pillow(self, placed: Plan, box: tuple[int, int]) -> tk.PhotoImage:
        image_module = pillow()
        source = self._pil.convert("RGBA")
        resample = image_module.Resampling.LANCZOS
        scaled = source if (placed.width, placed.height) == source.size else source.resize((placed.width, placed.height), resample)
        canvas = image_module.new("RGBA", box, (0, 0, 0, 0))
        if placed.tiled:
            for top in range(0, box[1], scaled.height):
                for left in range(0, box[0], scaled.width):
                    canvas.paste(scaled, (left, top))
        else:
            canvas.paste(scaled, (placed.x, placed.y))
        import io

        buffer = io.BytesIO()
        canvas.save(buffer, format="PNG")
        return tk.PhotoImage(master=self.master, data=base64.b64encode(buffer.getvalue()))


def open_picture(master: tk.Misc, path: str) -> Source:
    return Source(master, path)


def describe_failure(error: BaseException) -> str:
    """Text a picture control shows in place of the picture."""
    return str(error) if isinstance(error, ImagingError) else f"cannot show the picture: {error}"


class Fitted:
    """Keeps a picture drawn into whatever box ``get_box`` reports; call ``update`` when the box changes."""

    def __init__(self, master: tk.Misc, get_box: Callable[[], tuple[int, int]], scale: Callable[[], float] = lambda: 1.0) -> None:
        self.master, self.get_box, self.get_scale = master, get_box, scale
        self.source: Source | None = None
        self.error = ""

    def open(self, path: str) -> None:
        self.source, self.error = None, ""
        if not path:
            return
        try:
            self.source = Source(self.master, path)
        except ImagingError as error:
            self.error = describe_failure(error)

    def image(self, mode: str) -> tk.PhotoImage | None:
        if self.source is None:
            return None
        width, height = self.get_box()
        if width < 2 or height < 2:
            return None
        return self.source.render(mode, width, height, self.get_scale())
