"""A picture that can be zoomed, moved, turned and mirrored. Pillow is used when it is installed.

    view = ImageView(parent, "photo.jpg")
    view.pack(fill="both", expand=True)
    view.on_zoom = lambda zoom: status.set(f"{zoom:.0%}")
    view.on_load = lambda problem: print(problem or "ready")
    view.source = "other.png"            # a path, a PhotoImage, a Pillow image or None
    view.zoom = 2                        # two screen pixels for each pixel of the picture
    view.fit()

The wheel zooms at the pointer and dragging moves the picture. Keys: + and - zoom, 0 shows the actual size, F fits the
picture in the window, the arrows move it (with Shift a whole page), R turns it right, Shift+R left and M mirrors it.
Keys with Ctrl or Alt are left to the program.

With Pillow every format that Pillow knows opens, on a thread of its own, zooming is smooth, photos stand upright as the
camera held them and only the visible part is ever turned into a Tk picture, so 10,000 x 8,000 pixels are no problem.

Without Pillow, and for a ``PhotoImage``, Tk does the work and some things are lost: only PNG, GIF and PPM files open, the
zoom has whole steps (1/3, 1/2, 1, 2, 3) without smoothing, the window waits while a large file loads and Tk keeps all
its pixels in memory. An animated picture shows its first frame.
"""

from __future__ import annotations

import math
import os
import threading
import tkinter as tk
import weakref
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import icons as icons
from . import imaging as imaging
from . import look as look
from . import paint as paint
from . import press as press
from .thread import Dispatcher

SMALLEST, LARGEST = 0.01, 32.0  # zoom
STEP = 1.25  # of the wheel, the keys and the buttons
SHARP = 4  # from this zoom on the pixels show as squares
KEEP_SIDE = 2000  # smaller copies are made of a picture until it is about as large as a window
CHECK = 8  # pixels of a field of the checkerboard
SPINNER_AFTER_MS = 150
ARROW_STEP = 40
Size = tuple[int, int]
Box = tuple[int, int, int, int]


# -- pictures ----------------------------------------------------------------------------------------


def _checks(colours: tuple[str, str]) -> tuple[bytes, bytes]:
    first, second = (bytes(int(colour[index:index + 2], 16) for index in (1, 3, 5)) for colour in colours)
    return first, second


def _ppm(width: int, height: int, pixels: bytes) -> bytes:
    return b"P6 %d %d 255\n" % (width, height) + pixels


def turn_pixels(width: int, height: int, pixels: bytes, turns: int, mirrored: bool) -> tuple[int, int, bytes]:
    """RGB pixels turned right by quarter ``turns`` and then mirrored: the new width, height and pixels."""
    planes = [pixels[channel::3] for channel in range(3)]
    turns %= 4
    if turns == 2:
        planes = [plane[::-1] for plane in planes]
    elif turns:
        start, step = ((height - 1) * width, -width) if turns == 1 else (width - 1, width)
        side = 1 if turns == 1 else -1
        # A row of the result is a column of the source: upwards from the bottom, or downwards from the right one.
        planes = [b"".join(plane[start + side * line::step] for line in range(width)) for plane in planes]
        width, height = height, width
    if mirrored:
        planes = [b"".join(plane[row * width:(row + 1) * width][::-1] for row in range(height)) for plane in planes]
    out = bytearray(len(pixels))
    for channel, plane in enumerate(planes):
        out[channel::3] = plane
    return width, height, bytes(out)


class Picture:
    """A picture of ``width`` x ``height`` pixels of which any part can be drawn at a zoom."""

    width = height = 0

    def nearest(self, zoom: float) -> float:
        """The zoom closest to ``zoom`` that this picture can be drawn at."""
        return zoom

    def fitting(self, zoom: float) -> float:
        """The largest zoom that is not above ``zoom``."""
        return zoom

    def next_zoom(self, zoom: float, steps: int) -> float:
        """``steps`` steps larger, or smaller below zero. It stops at the actual size on the way."""
        wanted = zoom * STEP ** steps
        return 1.0 if (zoom < 1 < wanted or wanted < 1 < zoom) or abs(wanted - 1) < 0.02 else wanted

    def shown_size(self, zoom: float) -> Size:
        return max(1, round(self.width * zoom)), max(1, round(self.height * zoom))

    def part(self, master: tk.Misc, zoom: float, box: Box, turns: int, mirrored: bool, checks: tuple[str, str]) -> tk.PhotoImage:
        """The part ``box`` (left, top, right, bottom) of the picture at ``zoom``, then turned and mirrored."""
        raise NotImplementedError


class PillowPicture(Picture):
    """A picture that Pillow scales. It keeps halved copies, so drawing it small does not read all its pixels."""

    def __init__(self, image: Any) -> None:
        clear = image.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in image.info
        if image.mode.startswith(("I", "F")):  # 16 bits for each pixel: Pillow would cut them off at 255
            low, high = image.convert("F").getextrema()
            scale = 255 / 65535 if image.mode.startswith("I;16") or high > 255 else 255 if high <= 1 and low >= 0 and image.mode == "F" else 1
            image = image.convert("F").point(lambda value: value * scale + 0).convert("L")
        self.image = image.convert("RGBA" if clear else "RGB")
        self.width, self.height = self.image.size
        self.levels = [self.image]
        while max(self.levels[-1].size) > KEEP_SIDE and min(self.levels[-1].size) > 1:
            self.levels.append(self.levels[-1].reduce(2))

    def part(self, master: tk.Misc, zoom: float, box: Box, turns: int, mirrored: bool, checks: tuple[str, str]) -> tk.PhotoImage:
        module = imaging.pillow()
        full, size = self.shown_size(zoom), (box[2] - box[0], box[3] - box[1])
        level = min(len(self.levels) - 1, max(0, math.floor(math.log2(self.width / full[0]))))
        source = self.levels[level]
        across, down = source.width / full[0], source.height / full[1]
        area = (box[0] * across, box[1] * down, min(source.width, box[2] * across), min(source.height, box[3] * down))
        shown = source.resize(size, module.Resampling.NEAREST if zoom >= SHARP else module.Resampling.BICUBIC, box=area)
        if turns:
            shown = shown.transpose((module.Transpose.ROTATE_270, module.Transpose.ROTATE_180, module.Transpose.ROTATE_90)[turns - 1])
        if mirrored:
            shown = shown.transpose(module.Transpose.FLIP_LEFT_RIGHT)
        if shown.mode == "RGBA":
            under = self._checkerboard(module, shown.size, checks)
            under.paste(shown, (0, 0), shown)
            shown = under
        return tk.PhotoImage(master=master, data=_ppm(*shown.size, shown.tobytes()), format="ppm")

    @staticmethod
    def _checkerboard(module: Any, size: Size, checks: tuple[str, str]) -> Any:
        first, second = _checks(checks)
        pairs = size[0] // (2 * CHECK) + 1
        rows = [((one * CHECK + other * CHECK) * pairs)[:size[0] * 3] * CHECK for one, other in ((first, second), (second, first))]
        return module.frombytes("RGB", size, (b"".join(rows) * (size[1] // (2 * CHECK) + 1))[:size[0] * size[1] * 3])


class TkPicture(Picture):
    """A picture that Tk scales, by whole numbers: 1/3, 1/2, 1, 2, 3."""

    def __init__(self, photo: tk.PhotoImage) -> None:
        self.photo = photo
        self.width, self.height = photo.width(), photo.height()

    def nearest(self, zoom: float) -> float:
        return float(max(1, round(zoom))) if zoom >= 0.75 else 1 / max(2, round(1 / zoom))

    def fitting(self, zoom: float) -> float:
        return float(math.floor(zoom + 1e-9)) if zoom >= 1 else 1 / math.ceil(1 / zoom - 1e-9)

    def next_zoom(self, zoom: float, steps: int) -> float:
        place = round(zoom) if zoom >= 1 else 2 - round(1 / zoom)  # 1/3, 1/2, 1, 2 are -1, 0, 1, 2
        place += steps
        return float(place) if place >= 1 else 1 / (2 - place)

    def shown_size(self, zoom: float) -> Size:
        if zoom >= 1:
            return self.width * round(zoom), self.height * round(zoom)
        shrink = round(1 / zoom)
        return -(-self.width // shrink), -(-self.height // shrink)

    def part(self, master: tk.Misc, zoom: float, box: Box, turns: int, mirrored: bool, checks: tuple[str, str]) -> tk.PhotoImage:
        left, top, right, bottom = box
        width, height, call = right - left, bottom - top, master.tk.call
        grow, shrink = (round(zoom), 1) if zoom >= 1 else (1, round(1 / zoom))
        pixels = (left // grow * shrink, top // grow * shrink, min(self.width, -(-right // grow) * shrink), min(self.height, -(-bottom // grow) * shrink))
        scaled = tk.PhotoImage(master=master)
        call(scaled, "copy", self.photo, "-from", *pixels, "-zoom", grow, grow, "-subsample", shrink, shrink)
        out = tk.PhotoImage(master=master, width=width, height=height)
        first, second = _checks(checks)
        tile = b"".join((one * CHECK + other * CHECK) * CHECK for one, other in ((first, second), (second, first)))
        call(out, "copy", tk.PhotoImage(master=master, data=_ppm(2 * CHECK, 2 * CHECK, tile), format="ppm"), "-to", 0, 0, width, height)
        x, y = left % grow, top % grow
        call(out, "copy", scaled, "-from", x, y, x + width, y + height, "-to", 0, 0)
        if not turns and not mirrored:
            return out
        shown = call(out, "data", "-format", "ppm")  # Tk cannot turn a picture
        turned = turn_pixels(width, height, shown[len(shown) - width * height * 3:], turns, mirrored)
        return tk.PhotoImage(master=master, data=_ppm(*turned), format="ppm")


def has_pillow() -> bool:
    """Whether the Pillow package is installed."""
    try:
        imaging.pillow()
    except imaging.MissingPillow:
        return False
    return True


def _check_file(path: str) -> None:
    name = os.path.basename(path) or path
    try:
        os.stat(path)
    except (OSError, ValueError) as error:
        raise imaging.ImagingError(f"cannot read {name}: {getattr(error, 'strerror', None) or error}") from error
    if os.path.isdir(path):
        raise imaging.ImagingError(f"cannot read {name}: it is a folder")


def read_with_pillow(path: str) -> PillowPicture:
    """Read a file; may run on any thread. ``imaging.ImagingError`` says what is wrong with it."""
    _check_file(path)
    module = imaging.pillow()
    from PIL import ImageOps

    try:
        with module.open(path) as image:
            return PillowPicture(ImageOps.exif_transpose(image))
    except (OSError, ValueError, SyntaxError, EOFError, MemoryError, module.DecompressionBombError) as error:
        reason = "the file is damaged or not a picture" if isinstance(error, module.UnidentifiedImageError) else str(error) or type(error).__name__
        raise imaging.ImagingError(f"cannot read {os.path.basename(path)}: {reason}") from error


def read_with_tk(master: tk.Misc, path: str) -> TkPicture:
    """Read a PNG, GIF or PPM file without Pillow."""
    _check_file(path)
    if imaging.needs_pillow(path):
        raise imaging.MissingPillow(imaging.missing_pillow_message(path))
    try:
        return TkPicture(tk.PhotoImage(master=master, file=path))
    except tk.TclError as error:
        raise imaging.ImagingError(f"cannot read {os.path.basename(path)}: the file is damaged or needs the Pillow package") from error


# -- the widget --------------------------------------------------------------------------------------


class _Tool(press.IconButton):
    """A button of the tool bar. Its action has a key, so it is not a stop for Tab."""

    focusable = False


class _Percent(press.Button):
    focusable = False


class _Stage(ctl.Control):
    """The area that shows the picture or a message."""

    def __init__(self, owner: ImageView, master: tk.Misc) -> None:
        self.owner = owner
        self._drag: tuple[int, int, float, float] | None = None
        self._angle = 0
        self._tile: tuple[Any, tk.PhotoImage] | None = None
        super().__init__(master, width=1, height=1)
        self.spinner = press.Ticker(self, press.SPIN_MS, self._spin)
        system = self.tk.call("tk", "windowingsystem")
        self._others = 0x4 | 0x20000 | (0 if system == "win32" else 0x8)  # Ctrl and Alt, or Command, in the state of an event
        keys: dict[str, Callable[[], Any]] = {
            "plus": lambda: owner.zoom_by(1), "equal": lambda: owner.zoom_by(1), "KP_Add": lambda: owner.zoom_by(1),
            "minus": lambda: owner.zoom_by(-1), "KP_Subtract": lambda: owner.zoom_by(-1),
            "Key-0": owner.actual_size, "KP_0": owner.actual_size, "f": owner.fit, "F": owner.fit,
            "m": owner.mirror, "M": owner.mirror,
        }
        for name, across, down in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            keys[name] = lambda across=across, down=down: owner.move(across * self.px(ARROW_STEP), down * self.px(ARROW_STEP))
            keys[f"Shift-{name}"] = lambda across=across, down=down: owner.move(across * self.winfo_width() * 0.9, down * self.winfo_height() * 0.9)
        for name, action in keys.items():
            self.listen(f"<{name}>", lambda event, action=action: self._key(event, action))
        for name in ("r", "R"):  # Caps Lock gives the capital letter as well
            self.listen(f"<{name}>", lambda event: self._key(event, lambda: owner.rotate(-1 if event.state & 0x1 else 1)))
        self.listen("<ButtonPress-1>", self._grab)
        self.listen("<B1-Motion>", self._dragged)
        self.listen("<ButtonRelease-1>", lambda _event: self._let_go())
        self.listen("<MouseWheel>", lambda event: self._wheel(event, round(event.delta / 120) or (1 if event.delta > 0 else -1)))
        self.listen("<Button-4>", lambda event: self._wheel(event, 1))
        self.listen("<Button-5>", lambda event: self._wheel(event, -1))

    def _run(self, event: tk.Event, action: Callable[[], Any]) -> str | None:
        if not self.enabled or self.owner.picture is None:
            return None
        action()
        if self._drag is not None:  # it goes on from the new place
            self._drag = event.x, event.y, *self.owner.offset
        return "break"

    def _key(self, event: tk.Event, action: Callable[[], Any]) -> str | None:
        """Tk also calls the binding of a plain key when Ctrl or Alt is held: those are shortcuts of the program."""
        return None if int(event.state) & self._others else self._run(event, action)

    def _wheel(self, event: tk.Event, steps: int) -> str | None:
        return self._run(event, lambda: self.owner.zoom_by(steps, (event.x, event.y)))

    def _grab(self, event: tk.Event) -> None:
        if self.enabled and self.owner.can_move:
            self._drag = event.x, event.y, *self.owner.offset
            tk.Canvas.configure(self, cursor="fleur")

    def _dragged(self, event: tk.Event) -> None:
        if self._drag is not None:
            x, y, left, top = self._drag
            self.owner.move_to(left + x - event.x, top + y - event.y)

    def _let_go(self) -> None:
        self._drag = None
        tk.Canvas.configure(self, cursor="")

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._let_go()

    def _spin(self) -> None:
        self._angle = (self._angle + press.SPIN_DEGREES) % 360
        self.invalidate()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self.owner.picture is not None:
            self._draw_picture(self.owner.picture, palette)
        else:
            self._draw_message(width, height, palette)
        if self._focused and self.enabled:
            line = self.px(2)
            for box in ((0, 0, width, line), (0, height - line, width, height), (0, 0, line, height), (width - line, 0, width, height)):
                self.create_rectangle(*box, fill=palette["accent"], width=0, tags="ring")

    def _draw_picture(self, picture: Picture, palette: dict[str, str]) -> None:
        owner = self.owner
        x, y, box = owner.visible_part()
        checks = (palette["surface"], look.blend(self, palette["surface"], palette["text"], 0.12))
        checks = tuple("#{:02x}{:02x}{:02x}".format(*paint.rgb(self, colour)) for colour in checks)  # type: ignore[assignment]
        key = (picture, owner.zoom, box, owner.turns, owner.mirrored, checks)
        if self._tile is None or self._tile[0] != key:
            self._tile = key, picture.part(self, owner.zoom, owner.unturned(box), owner.turns, owner.mirrored, checks)
        self.stamp(self._tile[1], x, y, tags="picture")

    def forget_tile(self) -> None:
        self._tile = None

    def _draw_message(self, width: int, height: int, palette: dict[str, str]) -> None:
        owner, middle, size = self.owner, height / 2, self.px(44)
        if owner.loading:
            if self.spinner.wanted:
                ring = paint.ring(self, self.px(28), self.px(3), self._angle, 100, palette["accent"], palette["border"])
                self.stamp(ring, width / 2, middle - self.px(14), "center")
                self.create_text(width / 2, middle + self.px(20), text="Loading the picture", font=self.font(), fill=palette["text_muted"])
            return
        failed = bool(owner.error)
        colour = self.ink(palette, "danger" if failed else "text_muted")
        if not self.classic:  # a classic style has no tinted disc behind the sign
            self.disc(width / 2, middle - self.px(30), size / 2, fill=look.blend(self, self.backdrop(), colour, 0.14))
        glyph = self.px(22)
        self.stamp(icons.image(self, "warning" if failed else "image", glyph, colour), (width - glyph) / 2, middle - self.px(30) - glyph / 2)
        title = "The picture cannot be shown" if failed else "No picture"
        self.create_text(width / 2, middle + self.px(12), text=ctl.fit_text(self.font(1.0, "bold"), title, width - self.px(16)), font=self.font(1.0, "bold"), fill=self.ink(palette))
        if failed:
            self.create_text(width / 2, middle + self.px(26), text=owner.error, font=self.font(), fill=self.ink(palette, "text_muted"), anchor="n",
                             justify="center", width=max(40, width - self.px(48)), tags="problem")


def _deliver(view: weakref.ref[ImageView], ticket: int, picture: Picture | None, problem: str) -> None:
    found = view()
    if found is not None:
        found._loaded(ticket, picture, problem)


class ImageView(look.StateOption, tk.Frame):
    """Shows ``source``: a path, a ``PhotoImage``, a Pillow image or None. See the module text for the keys.

    ``on_zoom(zoom)`` runs when the zoom changes, also when the picture is fitted again after a resize. ``on_load(problem)``
    runs when a picture is ready, with "" or with what is wrong. ``toolbar`` shows or hides the buttons."""

    def __init__(self, master: tk.Misc, source: Any = None, toolbar: bool = True, state: str = "normal", width: int = 480, height: int = 360,
                 **options: Any) -> None:
        self._init_state(self._check_state(state))
        wide, high = ctl.whole(width, "width", 1, 10000), ctl.whole(height, "height", 1, 10000)
        super().__init__(master, borderwidth=0, highlightthickness=max(1, look.px(master, 1)), takefocus=0,
                         width=look.px(master, wide), height=look.px(master, high), **options)
        self.pack_propagate(False)
        self.on_zoom: Callable[[float], Any] | None = None
        self.on_load: Callable[[str], Any] | None = None
        self.picture: Picture | None = None
        self.error = ""
        self.turns, self.mirrored = 0, False
        self.offset = (0.0, 0.0)  # the place in the shown picture that is at the left top of the view; negative around a small one
        self._source: Any = None
        self._zoom, self._fitting = 1.0, True
        self._untold = False  # the zoom was changed while there was no picture
        self._view: Size = (1, 1)
        self._ticket = 0  # of the newest load: an older one that ends later is thrown away
        self._loading = False
        self._toolbar_shown = bool(toolbar)
        self._area = tk.Frame(self, borderwidth=0, highlightthickness=0)
        self.stage = _Stage(self, self._area)
        self.bars = {"x": ttk.Scrollbar(self._area, orient="horizontal", command=lambda *how: self._scroll(0, how), takefocus=0),
                     "y": ttk.Scrollbar(self._area, orient="vertical", command=lambda *how: self._scroll(1, how), takefocus=0)}
        self._area.rowconfigure(0, weight=1)
        self._area.columnconfigure(0, weight=1)
        self._area.grid_propagate(False)
        self.stage.grid(row=0, column=0, sticky="nsew")
        self._build_toolbar()
        self._area.pack(side="top", fill="both", expand=True)
        self._area.bind("<Configure>", lambda _event: self._arrange())
        look.follow(self, self.restyle)
        self.restyle()
        self._apply_enabled()
        self.source = source

    def _build_toolbar(self) -> None:
        self._strip = tk.Frame(self, borderwidth=0)
        self._rule = tk.Frame(self._strip, borderwidth=0, height=max(1, look.px(self, 1)))
        self._tools = tk.Frame(self._strip, borderwidth=0)
        self._rule.pack(side="top", fill="x")
        self._tools.pack(side="top", pady=look.px(self, 4))
        self.percent = _Percent(self._tools, "100%", self.actual_size, kind="ghost", size="sm", width=look.px(self, 60))
        press.tooltips.Tooltip(self.percent, "Actual size (0)")

        def tool(icon: str, tip: str, command: Callable[[], Any]) -> _Tool:
            return _Tool(self._tools, icon, command, tip, size="sm")

        self.tools = [tool("zoom_out", "Zoom out (-)", lambda: self.zoom_by(-1)), self.percent, tool("zoom_in", "Zoom in (+)", lambda: self.zoom_by(1)),
                      tool("fit", "Fit in the window (F)", self.fit), tool("rotate_left", "Turn left (Shift+R)", lambda: self.rotate(-1)),
                      tool("rotate_right", "Turn right (R)", self.rotate), tool("mirror", "Mirror (M)", self.mirror)]
        self._tools_shown = 0
        self._strip.bind("<Configure>", lambda _event: self._fit_tools())
        self._fit_tools()
        self._show_toolbar()

    def _fit_tools(self) -> None:
        """As many buttons as there is room for, the last ones go first. All of them have a key."""
        room, count = self._strip.winfo_width(), 0
        for part in self.tools:
            room -= part.winfo_reqwidth() + look.px(self, 2)
            count += room >= 0
        count = count if self._strip.winfo_width() > 1 else len(self.tools)
        if count != self._tools_shown:
            self._tools_shown = count
            for index, part in enumerate(self.tools):
                part.pack_forget()
                if index < count:
                    part.pack(side="left", padx=(look.px(self, 8 if index == 3 or index == 4 else 1), look.px(self, 1)))

    def _show_toolbar(self) -> None:
        if self._toolbar_shown:
            self._strip.pack(side="bottom", fill="x", before=self._area if self._area.winfo_manager() else None)
        else:
            self._strip.pack_forget()

    @property
    def toolbar(self) -> bool:
        return self._toolbar_shown

    @toolbar.setter
    def toolbar(self, shown: Any) -> None:
        self._toolbar_shown = bool(shown)
        self._show_toolbar()

    # -- loading --------------------------------------------------------------------------------------

    @property
    def source(self) -> Any:
        return self._source

    @source.setter
    def source(self, source: Any) -> None:
        """Show another picture, upright and fitted in the window. A file is read in the background."""
        path = ""
        if isinstance(source, (str, os.PathLike)):
            path = os.fspath(source)
        elif source is not None and not isinstance(source, tk.PhotoImage) and not (hasattr(source, "convert") and hasattr(source, "getextrema")):
            raise ValueError(f"source must be a path, a PhotoImage, a Pillow image or None, not {source!r}")
        self._ticket += 1
        self._source, self.picture, self.error, self._loading = source, None, "", False
        self.turns, self.mirrored, self._fitting = 0, False, True
        self.stage.forget_tile()
        self.stage.spinner.stop()
        if path:
            self._loading = True
            self._read(path, self._ticket)
        elif source is not None and not isinstance(source, (str, os.PathLike)):
            self._loaded(self._ticket, TkPicture(source) if isinstance(source, tk.PhotoImage) else PillowPicture(source), "")
            return  # on_load may have destroyed the view
        self._show_state()

    def reload(self) -> None:
        """Read the file again."""
        self.source = self._source

    @property
    def loading(self) -> bool:
        return self._loading

    def _read(self, path: str, ticket: int) -> None:
        def slow() -> None:
            if ticket == self._ticket and self._loading:
                self.stage.spinner.start()
                self.stage.invalidate()

        look.later(self, slow, SPINNER_AFTER_MS)
        if not has_pillow():
            def read_here() -> None:
                if ticket == self._ticket:
                    try:
                        self._loaded(ticket, read_with_tk(self, path), "")
                    except imaging.ImagingError as error:
                        self._loaded(ticket, None, imaging.describe_failure(error))

            look.later(self, read_here, 1)
            return
        dispatcher, view = Dispatcher.of(self), weakref.ref(self)  # the thread must not be the last to let go of a widget

        def work() -> None:
            picture, problem = None, ""
            try:
                picture = read_with_pillow(path)
            except Exception as error:  # a broken file can make a decoder fail in any way: the person has to see it
                problem = imaging.describe_failure(error)
            dispatcher.post(_deliver, view, ticket, picture, problem)

        threading.Thread(target=work, name="tkraft-picture", daemon=True).start()

    def _loaded(self, ticket: int, picture: Picture | None, problem: str) -> None:
        if ticket != self._ticket or not look.alive(self):
            return
        self._loading, self.picture, self.error = False, picture, problem
        if picture is not None and (picture.width < 1 or picture.height < 1):
            self.picture, self.error = None, "the picture is empty"
        self.stage.spinner.stop()
        self._show_state()
        if self.picture is not None:
            told, self._untold = self._untold, False
            if not self._fitting:
                self._zoom = self.picture.nearest(self._zoom)
            self._arrange(center=True, told=told)
        if self.on_load is not None:
            self.on_load(self.error)

    def _show_state(self) -> None:
        state = "normal" if self.enabled and self.picture is not None else "disabled"
        for part in self.tools:
            part.configure(state=state)
        if self.picture is None:
            for bar in self.bars.values():
                bar.grid_remove()
        self.stage.invalidate()

    # -- zoom -----------------------------------------------------------------------------------------

    @property
    def zoom(self) -> float:
        """Screen pixels for one pixel of the picture. Setting it keeps the middle of the view in place. A zoom that is
        set while a file loads is used, and reported, when the picture is there."""
        return self._zoom

    @zoom.setter
    def zoom(self, zoom: Any) -> None:
        value = ctl.number(zoom, "zoom")
        if not SMALLEST <= value <= LARGEST:
            raise ValueError(f"zoom must be from {SMALLEST} to {LARGEST:g}, not {zoom!r}")
        self._fitting = False
        self._set_zoom(self.picture.nearest(value) if self.picture is not None else value)

    def zoom_by(self, steps: int, at: tuple[int, int] | None = None) -> None:
        """Zoom in, or out below zero. The place ``at`` in the view (its middle when left out) stays where it is."""
        if self.picture is None:
            return
        wanted = self.picture.next_zoom(self._zoom, steps)
        low = min(SMALLEST, self._zoom)
        if wanted > LARGEST or wanted < low:
            wanted = LARGEST if wanted > LARGEST else self._zoom if isinstance(self.picture, TkPicture) else low
        if wanted != self._zoom:
            self._fitting = False
            self._set_zoom(wanted, at)

    def actual_size(self) -> None:
        """One screen pixel for each pixel of the picture."""
        self.zoom = 1

    def fit(self) -> None:
        """Show the whole picture, and go on doing so when the window changes. A small one is not enlarged."""
        self._fitting = True
        self._arrange()

    @property
    def fitted(self) -> bool:
        return self._fitting

    def _set_zoom(self, zoom: float, at: tuple[int, int] | None = None) -> None:
        if self.picture is None:
            self._untold = self._untold or zoom != self._zoom
            self._zoom = zoom
            return
        x, y = at if at is not None else (self._view[0] / 2, self._view[1] / 2)
        before = self.shown_size
        place = (self.offset[0] + x) / before[0], (self.offset[1] + y) / before[1]
        changed, self._zoom = zoom != self._zoom, zoom
        now = self.shown_size
        self.offset = place[0] * now[0] - x, place[1] * now[1] - y
        self._arrange(told=changed)

    # -- turning --------------------------------------------------------------------------------------

    def rotate(self, turns: int = 1) -> None:
        """Turn the picture right by quarter turns, or left below zero."""
        turns = ctl.whole(turns, "turns")
        if self.picture is None:
            return
        self.turns = (self.turns + (-turns if self.mirrored else turns)) % 4  # the mirror is behind the turn
        self._arrange(center=True)

    def mirror(self) -> None:
        """Swap left and right."""
        if self.picture is not None:
            self.mirrored = not self.mirrored
            self.offset = self.shown_size[0] - self._view[0] - self.offset[0], self.offset[1]
            self._arrange()

    # -- places ---------------------------------------------------------------------------------------

    @property
    def shown_size(self) -> Size:
        """How large the whole picture is on the screen at this zoom, turned as it is."""
        if self.picture is None:
            return 1, 1
        size = self.picture.shown_size(self._zoom)
        return (size[1], size[0]) if self.turns % 2 else size

    @property
    def can_move(self) -> bool:
        shown = self.shown_size
        return self.picture is not None and (shown[0] > self._view[0] or shown[1] > self._view[1])

    def move(self, across: float, down: float) -> None:
        """Move the view over the picture, in screen pixels."""
        self.move_to(self.offset[0] + across, self.offset[1] + down)

    def move_to(self, left: float, top: float) -> None:
        """Put this place of the shown picture at the left top of the view, as far as the picture reaches."""
        shown = self.shown_size
        self.offset = tuple(  # type: ignore[assignment]
            (size - room) / 2 if size <= room else max(0.0, min(wanted, size - room)) for wanted, size, room in zip((left, top), shown, self._view))
        for axis, bar in enumerate(self.bars.values()):
            bar.set(max(0.0, self.offset[axis] / shown[axis]), min(1.0, (self.offset[axis] + self._view[axis]) / shown[axis]))
        self.stage.invalidate()

    def _scroll(self, axis: int, how: tuple[str, ...]) -> None:
        if how[0] == "moveto":
            place = float(how[1]) * self.shown_size[axis]
        else:
            place = self.offset[axis] + int(how[1]) * (self._view[axis] * 0.9 if how[2].startswith("page") else look.px(self, ARROW_STEP))
        self.move_to(*((place, self.offset[1]) if axis == 0 else (self.offset[0], place)))

    def _arrange(self, center: bool = False, told: bool = False) -> None:
        """Zoom to fit when that is wanted, show the scroll bars that are needed and keep the view on the picture."""
        room = self._area.winfo_width(), self._area.winfo_height()
        if self.picture is None or room[0] < 2 or room[1] < 2:
            return
        if self._fitting:
            size = (self.picture.height, self.picture.width) if self.turns % 2 else (self.picture.width, self.picture.height)
            zoom = self.picture.fitting(min(1.0, room[0] / size[0], room[1] / size[1]))
            told, self._zoom = told or zoom != self._zoom, zoom
        shown, thick = self.shown_size, {axis: (bar.winfo_reqheight() if axis == "x" else bar.winfo_reqwidth()) for axis, bar in self.bars.items()}
        across = down = False
        for _again in range(2):  # one bar takes room, which can make the other one necessary
            across = not self._fitting and shown[0] > room[0] - (thick["y"] if down else 0)
            down = not self._fitting and shown[1] > room[1] - (thick["x"] if across else 0)
        for needed, bar, place in ((across, self.bars["x"], {"row": 1, "column": 0, "sticky": "ew"}), (down, self.bars["y"], {"row": 0, "column": 1, "sticky": "ns"})):
            if needed != bool(bar.winfo_manager()):
                bar.grid(**place) if needed else bar.grid_remove()
        self._view = max(1, room[0] - (thick["y"] if down else 0)), max(1, room[1] - (thick["x"] if across else 0))
        self.percent.text = f"{self._zoom:.0%}" if self._zoom >= 0.1 else f"{self._zoom:.1%}"
        self.move_to(*(((shown[0] - self._view[0]) / 2, (shown[1] - self._view[1]) / 2) if center else self.offset))
        if told and self.on_zoom is not None:
            self.on_zoom(self._zoom)

    def visible_part(self) -> tuple[int, int, Box]:
        """Where in the view the picture begins, and the part of the shown picture that is in view."""
        shown, places, box = self.shown_size, [], []
        for offset, size, room in zip(self.offset, shown, self._view):
            first = max(0, math.floor(offset))
            places.append(round(-offset) if offset < 0 else first - math.floor(offset))
            box.append((first, max(first + 1, min(size, first + room))))
        return places[0], places[1], (box[0][0], box[1][0], box[0][1], box[1][1])

    def unturned(self, box: Box) -> Box:
        """The same part in the shown picture before it was turned and mirrored."""
        left, top, right, bottom = box
        wide, high = self.shown_size
        if self.mirrored:
            left, right = wide - right, wide - left
        return {0: (left, top, right, bottom), 1: (top, wide - right, bottom, wide - left), 2: (wide - right, high - bottom, wide - left, high - top),
                3: (high - bottom, left, high - top, right)}[self.turns]

    # -- looks ----------------------------------------------------------------------------------------

    def focus_set(self) -> None:
        self.stage.focus_set()

    def _apply_enabled(self) -> None:
        self.stage.configure(state="normal" if self.enabled else "disabled")
        self._show_state()

    def restyle(self) -> None:
        palette = look.colours(self)
        tk.Frame.configure(self, background=palette["surface"], highlightbackground=palette["border"], highlightcolor=palette["border"])
        self._area.configure(background=palette["surface_alt"])
        self._rule.configure(background=palette["border"])
        for part in (self._strip, self._tools):
            part.configure(background=palette["window" if paint.shape_of(self).classic else "surface"])  # a tool bar is grey there
        for bar in self.bars.values():
            fieldbox.paint_bar(bar, palette["surface_alt"])
        for control in (self.stage, *self.tools):
            control.invalidate()


__all__ = ["ImageView", "Picture", "PillowPicture", "TkPicture", "has_pillow", "read_with_pillow", "read_with_tk"]
