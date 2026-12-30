"""AnimatedImage: plays an animated GIF with Tk alone, and shows still pictures. Standard library only.

The blocks of the GIF file give the frames, their places, delays, disposals and the loop count. Each frame is
handed to Tk as a GIF of its own (the file's ``gif -index n`` reads every frame before the one asked for, which
takes half a second a frame in a long file) and put onto one picture the size of the animation. So only the
file, that picture and a few snapshots for stepping back are in memory, however long the animation is.

As in web browsers, a delay of 10 ms or less is played as 100 ms, "restore to background" clears to
transparent, a file without a loop count plays once, and a loop count of n plays n + 1 times.
"""

from __future__ import annotations

import math
import os
import tkinter as tk
from dataclasses import dataclass
from typing import Any

from . import ctl, imaging, look

MAX_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 4096 * 4096  # of the animation or still picture
MAX_FRAMES = 20_000
MAX_FRAME_PIXELS = 2_100_000  # of an animation and each of its frames: full HD, about a tenth of a second to compose
CHUNK_PIXELS = 1_000_000  # composed at one go while seeking, about 50 ms; then the window has its turn
MAX_REBUILD_PIXELS = 500_000_000  # composed for one step or jump
FRAME_OVERHEAD = 20_000  # what a frame costs beside its pixels, counted in pixels
SNAPSHOT_PIXELS = 8_000_000  # held for stepping back, over all snapshots
SNAPSHOTS = 16


@dataclass(frozen=True)
class Frame:
    x: int
    y: int
    width: int
    height: int
    delay: int  # milliseconds, as played
    disposal: int  # 2 clears the frame's place afterwards, 3 puts back what was there
    transparent: bool
    control: bytes  # the graphic control extension, or nothing
    start: int  # of the image descriptor's flags byte in the file
    end: int


@dataclass(frozen=True)
class Gif:
    data: bytes
    width: int
    height: int
    screen: bytes  # flags, background and aspect of the screen, then the global colour table
    frames: tuple[Frame, ...]
    loops: int | None  # None: no loop count in the file; 0: for ever
    truncated: bool

    def single(self, index: int) -> bytes:
        """Frame ``index`` as a GIF of its own, of the frame's size."""
        frame = self.frames[index]
        size = frame.width.to_bytes(2, "little") + frame.height.to_bytes(2, "little")
        return b"".join((b"GIF89a", size, self.screen, frame.control, b",\0\0\0\0", size, self.data[frame.start:frame.end], b";"))


def _blocks_end(data: bytes, at: int) -> int:
    """Past the data sub-blocks that begin at ``at``; IndexError when the file ends first."""
    while data[at]:
        at += data[at] + 1
    return at + 1


def read_gif(data: bytes) -> Gif:
    """The frames of a GIF file. A file that is cut off gives the frames that are whole, and says so."""
    if data[:6] not in (b"GIF87a", b"GIF89a") or len(data) < 13:
        raise imaging.ImagingError("this is not a GIF file")
    width, height = int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
    flags = data[10]
    at = 13 + (3 << (flags & 7) + 1 if flags & 0x80 else 0)
    screen = data[10:at]
    frames: list[Frame] = []
    loops: int | None = None
    control, delay, disposal, transparent = b"", 0, 0, False
    truncated = False
    try:
        while True:
            kind = data[at]
            if kind == 0x3B:
                break
            if kind == 0x21:
                label, start = data[at + 1], at + 2
                end = _blocks_end(data, start)
                if label == 0xF9 and data[start] >= 4:
                    packed = data[start + 1]
                    control = data[at:end]
                    delay = int.from_bytes(data[start + 2:start + 4], "little") * 10
                    disposal, transparent = packed >> 2 & 7, bool(packed & 1)
                elif label == 0xFF and data[start + 1:start + 12] in (b"NETSCAPE2.0", b"ANIMEXTS1.0"):
                    sub = start + 12
                    if data[sub] >= 3 and data[sub + 1] == 1:
                        loops = int.from_bytes(data[sub + 2:sub + 4], "little")
                at = end
                continue
            if kind != 0x2C:
                truncated = True  # something that is no block: what was read stands
                break
            x, y, wide, tall = (int.from_bytes(data[at + i:at + i + 2], "little") for i in (1, 3, 5, 7))
            packed = data[at + 9]
            table = 3 << (packed & 7) + 1 if packed & 0x80 else 0
            end = _blocks_end(data, at + 10 + table + 1)
            if wide and tall:
                if wide * tall > MAX_PIXELS:
                    raise imaging.ImagingError(f"a frame of {wide} by {tall} pixels is too large")
                if len(frames) >= MAX_FRAMES:
                    raise imaging.ImagingError(f"the animation has more than {MAX_FRAMES} frames")
                frames.append(Frame(x, y, wide, tall, delay if delay > 10 else 100, disposal, transparent, control, at + 9, end))
            control, delay, disposal, transparent = b"", 0, 0, False
            at = end
    except IndexError:
        truncated = True
    if not frames:
        raise imaging.ImagingError("the GIF file holds no whole picture")
    width = width or max(frame.x + frame.width for frame in frames)
    height = height or max(frame.y + frame.height for frame in frames)
    if width * height > MAX_PIXELS:
        raise imaging.ImagingError(f"a picture of {width} by {height} pixels is too large")
    largest = max(width * height, *(frame.width * frame.height for frame in frames))
    if len(frames) > 1 and largest > MAX_FRAME_PIXELS:
        raise imaging.ImagingError(f"an animation with {largest:,} pixels in a frame is too large to play; {MAX_FRAME_PIXELS:,} are the most")
    return Gif(data, width, height, screen, tuple(frames), loops, truncated)


class AnimatedImage(ctl.Control):
    """Shows a picture and plays it when it is an animated GIF.

    ``source`` is a path or the bytes of a file: GIF, PNG or PPM, and JPEG or WebP with Pillow. The picture keeps
    its own size times the display scale, centred; in a smaller widget it is shrunk by a whole number. Playing
    stops costing anything while the widget is not on screen or disabled, and goes on when it is again.

    Space plays and pauses, Left and Right step a frame, Home and End go to the first and last one. ``value`` is
    the number of the frame shown, from 0; watchers hear of steps and jumps, not of each frame played.
    A file that cannot be read raises ``imaging.ImagingError`` and leaves the widget as it was.
    """

    default_size = (160, 120)

    def __init__(self, master: tk.Misc, source: str | os.PathLike[str] | bytes | None = None, autoplay: bool = True,
                 state: str = "normal", **options: Any) -> None:
        self._gif: Gif | None = None
        self._canvas: tk.PhotoImage | None = None  # the composited picture, at its own size
        self._view: tk.PhotoImage | None = None  # that picture zoomed or shrunk for the widget
        self._ratio = (1, 1)
        self._index = 0
        self._playing = False
        self._played = 0  # whole runs finished
        self._timer: str | None = None
        self._target: int | None = None  # the frame being composed towards
        self._job_seek: str | None = None
        self._saved: tk.PhotoImage | None = None  # what disposal 3 puts back
        self._snapshots: dict[int, tuple[tk.PhotoImage, tk.PhotoImage | None]] = {}
        self.error = ""
        self._given = {name for name in ("width", "height") if name in options}
        super().__init__(master, state=state, **options)
        for key, action in (("<space>", self.toggle), ("<Left>", lambda: self.step(-1)), ("<Right>", lambda: self.step(1)),
                            ("<Home>", lambda: self.seek(0)), ("<End>", lambda: self.seek(self.frame_count - 1))):
            self.listen(key, lambda _event, action=action: self._key(action))
        for sequence in ("<Map>", "<Expose>"):
            self.listen(sequence, lambda _event: self._resume())
        self.listen("<Destroy>", self._stop_on_destroy)
        if source is not None:
            self.load(source, autoplay)

    # -- loading -----------------------------------------------------------------------------------------------------

    def load(self, source: str | os.PathLike[str] | bytes | None, autoplay: bool = True) -> None:
        """Show another file (or nothing, for None) and play it when it is animated and ``autoplay`` is true."""
        gif, canvas, size = None, None, (0, 0)
        if source is not None:
            data = self._read(source)
            if data[:4] == b"GIF8":
                gif = read_gif(data)
                size = gif.width, gif.height
                canvas = tk.PhotoImage(master=self, width=size[0], height=size[1])
                self._draw_frame(gif, canvas, 0)
            else:
                canvas = self._still(data, source)
                size = canvas.width(), canvas.height()
        self._cancel()
        self._stop_seek()
        self._gif, self._canvas, self._view = gif, canvas, None
        self._index, self._played, self._saved, self.error = 0, 0, None, ""
        self._snapshots = {}
        if gif is not None and gif.truncated:
            self.error = "the file is cut off or damaged; some frames are missing"
        if gif is not None and gif.frames[0].disposal == 3:
            self._saved = self._blank(gif.frames[0].width, gif.frames[0].height)
        self._playing = bool(autoplay and self.animated)
        self._request(size)
        self.invalidate()
        self._resume()

    @staticmethod
    def _read(source: str | os.PathLike[str] | bytes) -> bytes:
        if isinstance(source, bytes):
            data = source
        else:
            try:
                with open(source, "rb") as file:
                    data = file.read(MAX_BYTES + 1)
            except OSError as error:
                raise imaging.ImagingError(f"cannot read {os.path.basename(os.fspath(source))}: {error.strerror or error}") from error
        if len(data) > MAX_BYTES:
            raise imaging.ImagingError(f"the file is larger than {MAX_BYTES // 1024 // 1024} MB")
        if not data:
            raise imaging.ImagingError("the file is empty")
        return data

    def _still(self, data: bytes, source: str | os.PathLike[str] | bytes) -> tk.PhotoImage:
        if data[:8] == b"\x89PNG\r\n\x1a\n" and int.from_bytes(data[16:20], "big") * int.from_bytes(data[20:24], "big") > MAX_PIXELS:
            raise imaging.ImagingError("the picture is too large")
        if not isinstance(source, bytes) and imaging.needs_pillow(os.fspath(source)):
            picture = imaging.Source(self, os.fspath(source))
            if picture.width * picture.height > MAX_PIXELS:
                raise imaging.ImagingError("the picture is too large")
            return picture.render("none", picture.width, picture.height)
        try:
            return tk.PhotoImage(master=self, data=data)
        except tk.TclError as error:
            raise imaging.ImagingError(f"cannot read the picture: {error}") from error

    # -- compositing -------------------------------------------------------------------------------------------------

    def _blank(self, width: int, height: int) -> tk.PhotoImage:
        return tk.PhotoImage(master=self, width=width, height=height)

    def _part(self, gif: Gif, frame: Frame) -> tuple[int, int]:
        """The width and height of the frame that lie on the screen of the animation."""
        return max(0, min(frame.width, gif.width - frame.x)), max(0, min(frame.height, gif.height - frame.y))

    def _draw_frame(self, gif: Gif, canvas: tk.PhotoImage, index: int) -> None:
        frame = gif.frames[index]
        try:
            picture = tk.PhotoImage(master=self, data=gif.single(index), format="gif")
        except tk.TclError as error:
            raise imaging.ImagingError(f"frame {index + 1} cannot be read: {error}") from error
        wide, tall = self._part(gif, frame)
        if wide and tall:
            self.tk.call(canvas, "copy", picture, "-from", 0, 0, wide, tall, "-to", frame.x, frame.y, "-compositingrule", "overlay")

    def _advance(self) -> None:
        """Compose the frame after the one shown (not past the last)."""
        gif, canvas = self._gif, self._canvas
        assert gif is not None and canvas is not None
        old = gif.frames[self._index]
        wide, tall = self._part(gif, old)
        if wide and tall and old.disposal in (2, 3):
            back = self._saved if old.disposal == 3 and self._saved is not None else self._blank(wide, tall)
            self.tk.call(canvas, "copy", back, "-from", 0, 0, wide, tall, "-to", old.x, old.y, "-compositingrule", "set")
        frame = gif.frames[self._index + 1]
        self._saved = None
        wide, tall = self._part(gif, frame)
        if frame.disposal == 3 and wide and tall:
            self._saved = self._blank(wide, tall)
            self.tk.call(self._saved, "copy", canvas, "-from", frame.x, frame.y, frame.x + wide, frame.y + tall, "-compositingrule", "set")
        self._index += 1
        self._draw_frame(gif, canvas, self._index)
        self._keep_snapshot()

    def _keep_snapshot(self) -> None:
        gif, canvas = self._gif, self._canvas
        assert gif is not None and canvas is not None
        room = min(SNAPSHOTS, SNAPSHOT_PIXELS // (gif.width * gif.height))
        if not room:
            return
        every = max(8, math.ceil(len(gif.frames) / room))
        if self._index % every == 0 and self._index not in self._snapshots:
            self._snapshots[self._index] = canvas.copy(), self._saved

    def _cost(self, gif: Gif, index: int) -> int:
        frame = gif.frames[index]
        return frame.width * frame.height + FRAME_OVERHEAD

    def _go(self, index: int) -> bool:
        """Start to compose frame ``index``, in chunks when it is far; False when it cannot be shown."""
        gif, canvas = self._gif, self._canvas
        if gif is None or canvas is None:
            return True
        if index == self._index:
            self._stop_seek()
            return True
        start = max((place for place in self._snapshots if place <= index), default=0)
        again = index < self._index or start > self._index
        first_needed = start + 1 if again else self._index + 1
        if sum(self._cost(gif, place) for place in range(first_needed, index + 1)) > MAX_REBUILD_PIXELS:
            self.error = f"frame {index + 1} is too far to compose in one step"
            return False
        self._stop_seek()
        spent = 0
        try:
            if again:
                canvas.blank()
                if start:
                    picture, self._saved = self._snapshots[start]
                    self.tk.call(canvas, "copy", picture, "-compositingrule", "set")
                else:
                    first = gif.frames[0]
                    self._saved = self._blank(*self._part(gif, first)) if first.disposal == 3 and all(self._part(gif, first)) else None
                    self._draw_frame(gif, canvas, 0)
                    spent = self._cost(gif, 0)
                self._index = start
        except imaging.ImagingError as error:
            self._failed(error)
            return False
        self._target = index
        return self._compose(spent)

    def _compose(self, spent: int = 0) -> bool:
        """One chunk of the way to the frame asked for; the rest follows from the event loop."""
        self._job_seek = None
        gif, target = self._gif, self._target
        assert gif is not None and target is not None
        try:
            while self._index < target:
                cost = self._cost(gif, self._index + 1)
                if spent and spent + cost > CHUNK_PIXELS:
                    self._cancel()
                    self._job_seek = look.later(self, self._compose, 1)
                    return True
                self._advance()
                spent += cost
            self._target = None
        except imaging.ImagingError as error:
            self._failed(error)
            return False
        finally:
            self._refresh()
        self._resume()
        return True

    def _failed(self, error: imaging.ImagingError) -> None:
        later = self._target is not None
        self.error = str(error)
        self._playing = False
        self._cancel()
        self._stop_seek()
        self._refresh()
        if later:  # watchers were told of a frame that will not come
            self._changed()

    def _stop_seek(self) -> None:
        if self._job_seek is not None:
            look.cancel_later(self, self._job_seek)
        self._job_seek = self._target = None

    # -- playing -----------------------------------------------------------------------------------------------------

    @property
    def animated(self) -> bool:
        return self.frame_count > 1

    @property
    def frame_count(self) -> int:
        return len(self._gif.frames) if self._gif else int(self._canvas is not None)

    @property
    def delays(self) -> list[int]:
        """The milliseconds each frame stays, as played."""
        return [frame.delay for frame in self._gif.frames] if self._gif else []

    @property
    def loop_count(self) -> int | None:
        """The loop count in the file: None when it has none, 0 for ever."""
        return self._gif.loops if self._gif else None

    @property
    def image_size(self) -> tuple[int, int]:
        return (self._canvas.width(), self._canvas.height()) if self._canvas else (0, 0)

    @property
    def picture(self) -> tk.PhotoImage | None:
        """The frame shown, composed, at the size in the file. Do not change it."""
        return self._canvas

    @property
    def playing(self) -> bool:
        return self._playing

    def play(self) -> None:
        """Play from the frame shown; after the last run has ended, from the start."""
        if not self.animated:
            return
        gif = self._gif
        assert gif is not None
        if self.value == len(gif.frames) - 1 and self._runs_over():
            self._played = 0
            if not self._go(0):
                return
        self._playing = True
        self._resume()

    def pause(self) -> None:
        self._playing = False
        self._cancel()

    def toggle(self) -> None:
        if self._playing:
            self.pause()
        else:
            self.play()

    def step(self, count: int = 1) -> None:
        """Pause and show the frame ``count`` after this one (before it when negative), round the ends."""
        ctl.whole(count, "count")
        self.pause()
        if self.frame_count > 1:
            self.seek((self.value + count) % self.frame_count)

    def seek(self, index: int) -> None:
        """Show frame ``index``, from 0; playing goes on from there."""
        ctl.whole(index, "index", 0, max(0, self.frame_count - 1))
        if index == self.value:
            return
        if self._go(index):
            self._played = 0
            self._changed()
            self._resume()

    @property
    def value(self) -> int:
        return self._index if self._target is None else self._target

    @value.setter
    def value(self, index: int) -> None:
        self.seek(index)

    def _key(self, action: Any) -> str:
        if self.enabled and self.animated:
            action()
        return "break"

    def _runs_over(self) -> bool:
        loops = self._gif.loops if self._gif else None
        return loops != 0 and self._played >= (loops or 0) + 1

    def _on_screen(self) -> bool:
        return bool(self.winfo_viewable())

    def _resume(self) -> None:
        if self._playing and self._timer is None and self._target is None and self.enabled and self._gif is not None and self._on_screen():
            self._timer = look.later(self, self._tick, self._gif.frames[self._index].delay)

    def _cancel(self) -> None:
        if self._timer is not None:
            look.cancel_later(self, self._timer)
            self._timer = None

    def _tick(self) -> None:
        self._timer = None
        gif = self._gif
        if not (self._playing and gif is not None and self.enabled and self._on_screen()):
            return  # <Map> or <Expose> starts it again
        if self._index < len(gif.frames) - 1:
            self._go(self._index + 1)
        else:
            self._played += 1
            if self._runs_over():
                self._playing = False
                return
            self._go(0)
        self._resume()

    def _apply_enabled(self) -> None:
        if self.enabled:
            self._resume()
        else:
            self._cancel()

    def _stop_on_destroy(self, event: tk.Event) -> None:
        if event.widget is self:
            self._playing = False
            self._cancel()
            self._stop_seek()

    # -- drawing -----------------------------------------------------------------------------------------------------

    def _request(self, size: tuple[int, int]) -> None:
        scale = max(1, round(look.px(self, 100) / 100))
        if size == (0, 0):
            wanted = {"width": self.px(self.default_size[0]), "height": self.px(self.default_size[1])}
        else:  # not more than the screen
            wanted = {"width": min(size[0] * scale, self.winfo_screenwidth()), "height": min(size[1] * scale, self.winfo_screenheight())}
        edge = 2 * look.focus_width(self)  # room for the focus ring round the picture
        self.configure(**{name: value + edge for name, value in wanted.items() if name not in self._given})

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        canvas = self._canvas
        if canvas is None:
            return
        edge = 2 * look.focus_width(self)
        room = max(1, width - edge), max(1, height - edge)
        size = self.image_size
        shrink = max(1, math.ceil(size[0] / room[0]), math.ceil(size[1] / room[1]))
        zoom = 1 if shrink > 1 else max(1, min(round(look.px(self, 100) / 100), room[0] // size[0], room[1] // size[1]))
        if (zoom, shrink) != self._ratio or (self._view is None and (zoom, shrink) != (1, 1)):
            self._ratio = zoom, shrink
            self._view = None if (zoom, shrink) == (1, 1) else tk.PhotoImage(
                master=self, width=max(1, -(-size[0] // shrink)) * zoom, height=max(1, -(-size[1] // shrink)) * zoom)
            self._refresh()
        self.stamp(self._view or canvas, width // 2, height // 2, anchor="center", tags="picture")
        self.ring(0, 0, width, height, palette)

    def _refresh(self) -> None:
        if self._view is not None and self._canvas is not None:
            zoom, shrink = self._ratio
            option = ("-zoom", zoom) if shrink == 1 else ("-subsample", shrink)
            self.tk.call(self._view, "copy", self._canvas, *option, "-compositingrule", "set")


__all__ = ["AnimatedImage", "Gif", "Frame", "read_gif"]
