"""Slides that move sideways, one at a time. Standard library only.

    def welcome(slide):                                  # builds the content of a slide in the frame it gets
        ttk.Label(slide, text="Welcome").pack(expand=True)

    slides = Carousel(parent, [welcome, "beach.png", "hills.png"], wrap=True)
    slides.pack(fill="both", expand=True)
    slides.on_change = lambda index: print("slide", index)
    slides.value = 2                                     # or slides.next(), slides.previous()
    Carousel(parent, photos, interval=5000)              # goes on by itself every five seconds

An item is a picture (a path or a ``PhotoImage``) or a function that fills a frame. A slide is made the first time it
shows; one that a function built is kept, a picture is let go again when it is out of view. Left and Right turn the
slides, Home and End go to the first and the last, a click on a dot goes to its slide. Automatic play waits while the
pointer is on the slides, while the keyboard is in them and while they are hidden.

With Pillow the pictures are scaled smoothly. Without it, and for a ``PhotoImage``, Tk scales them in whole-number ratios,
and JPEG and WebP files show a message that names the package. A picture is read when its slide is about to show; with
Pillow a large one is read on a thread of its own, one after the other, and its slide says so in the meantime.
"""

from __future__ import annotations

import os
import threading
import tkinter as tk
import weakref
from collections.abc import Callable, Iterable
from typing import Any

from . import ctl as ctl
from . import icons as icons
from . import imageview as imageview
from . import imaging as imaging
from . import look as look
from . import overlay as overlay
from . import paint as paint
from . import press as press
from .thread import Dispatcher

FITS = ("contain", "cover")
FRAME_MS = 14
TICK_MS = 250  # how often automatic play looks whether it is paused
PITCH = 18  # from one dot to the next
MOST_DOTS = 15  # more slides than this are counted instead
LARGE = 2_000_000  # pixels: reading as many takes about as long as one step of a slide that moves
_reading = threading.Lock()  # one large picture at a time: each may need hundreds of megabytes


def _is_large(path: str) -> bool:
    """Whether a picture takes long to read. Only the head of the file is looked at; a damaged one is not large."""
    try:
        with imaging.pillow().open(path) as image:
            return bool(image.width * image.height > LARGE)
    except Exception:  # whoever reads the picture says what is wrong with it
        return False


class _Held(imaging.Source):
    """A ``PhotoImage`` of the program as a picture source."""

    def __init__(self, master: tk.Misc, photo: tk.PhotoImage) -> None:
        self._given = photo
        super().__init__(master, str(photo))

    def _load(self) -> None:
        self._photo = self._given
        self.width, self.height = self._given.width(), self._given.height()


class _PictureSlide(ctl.Control):
    """A picture fitted into the slide, or the reason why it cannot be shown."""

    focusable = False

    def __init__(self, master: tk.Misc, item: Any, fit: str) -> None:
        self.fit, self.error = fit, ""
        self.source: imaging.Source | None = None
        self.picture: imageview.PillowPicture | None = None
        self._tile: tuple[tuple[Any, ...], tk.PhotoImage] | None = None
        self.loading = False
        try:
            if isinstance(item, tk.PhotoImage):
                self.source = _Held(master, item)
            elif not imageview.has_pillow():
                self.source = imaging.open_picture(master, os.fspath(item))
            elif _is_large(os.fspath(item)):
                self.loading = True
            else:
                self.picture = imageview.read_with_pillow(os.fspath(item))
        except imaging.ImagingError as error:
            self.error = imaging.describe_failure(error)
        super().__init__(master, width=1, height=1)
        if self.loading:
            self._read(os.fspath(item))

    def _read(self, path: str) -> None:
        dispatcher, slide, gone = Dispatcher.of(self), weakref.ref(self), threading.Event()
        self.listen("<Destroy>", lambda _event: gone.set())

        def work() -> None:
            picture, problem = None, ""
            with _reading:
                if gone.is_set():
                    return
                try:
                    picture = imageview.read_with_pillow(path)
                except Exception as error:  # a broken file can make a decoder fail in any way: the person has to see it
                    problem = imaging.describe_failure(error)
            dispatcher.post(imageview._deliver, slide, 0, picture, problem)

        threading.Thread(target=work, name="tkraft-slide", daemon=True).start()

    def _loaded(self, _ticket: int, picture: imageview.PillowPicture | None, problem: str) -> None:
        if look.alive(self):
            self.loading, self.picture, self.error = False, picture, problem
            self.invalidate()

    def _smooth(self, picture: imageview.PillowPicture, width: int, height: int) -> None:
        """Draw the part of the picture that the slide shows, on the colour of the slide."""
        ground = "#{:02x}{:02x}{:02x}".format(*paint.rgb(self, self.backdrop()))
        key = (width, height, ground)
        zoom = (min if self.fit == "contain" else max)(width / picture.width, height / picture.height)
        shown = picture.shown_size(zoom)
        left, top = max(0, (shown[0] - width) // 2), max(0, (shown[1] - height) // 2)
        if self._tile is None or self._tile[0] != key:
            box = (left, top, min(shown[0], left + width), min(shown[1], top + height))
            self._tile = key, picture.part(self, zoom, box, 0, False, (ground, ground))
        self.stamp(self._tile[1], max(0, (width - shown[0]) // 2), max(0, (height - shown[1]) // 2))

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self.picture is not None:
            self._smooth(self.picture, width, height)
            return
        if self.source is not None and self.source.width and self.source.height:
            self.stamp(self.source.render(self.fit, width, height, at_most=self.fit == "contain"), 0, 0)
            return
        if self.loading:
            self.create_text(width / 2, height / 2, text="Loading the picture", font=self.font(), fill=palette["text_muted"], tags="loading")
            return
        size, middle = self.px(24), height / 2
        self.stamp(icons.image(self, "image", size, palette["text_muted"]), (width - size) / 2, middle - size - self.px(4))
        self.create_text(width / 2, middle + self.px(4), text=self.error or "The picture is empty", font=self.font(), fill=palette["text_muted"],
                         anchor="n", justify="center", width=max(40, width - self.px(32)), tags="problem")


class _Dots(press.Pressable):
    """The dots under the slides with an arrow at each side. It has the keyboard for the whole carousel."""

    def __init__(self, owner: Carousel) -> None:
        self.owner = owner
        super().__init__(owner)
        for name, action in (("Left", owner.previous), ("Right", owner.next), ("Home", lambda: owner.go(0)), ("End", lambda: owner.go(owner.count - 1))):
            self.listen(f"<{name}>", lambda _event, action=action: self._act(action))

    def _act(self, action: Callable[[], Any]) -> str:
        self._by_pointer = False
        if self.enabled and self.owner.count and not self.owner.building:
            action()
        self.invalidate()
        return "break"

    @property
    def counted(self) -> bool:
        return self.owner.count > MOST_DOTS or self.owner.count * self.px(PITCH) > self._room() - 2 * self.px(34)

    def _room(self) -> int:
        return self.winfo_width() if self.winfo_width() > 3 else 10_000

    def _middle_width(self) -> int:
        if self.counted:
            return self.font().measure(f"{self.owner.count} / {self.owner.count}") + self.px(20)
        return self.owner.count * self.px(PITCH) + self.px(8)

    def natural(self, width: int) -> tuple[int, int]:
        return self.px(120), self.px(34)

    def _places(self) -> dict[str, tuple[float, float]]:
        """The left and right end of each part."""
        side, middle = self.px(30), self._middle_width()
        start = (self.winfo_width() - middle) / 2
        parts = {"previous": (start - side, start), "next": (start + middle, start + middle + side)}
        if not self.counted:
            pitch, first = self.px(PITCH), start + self.px(4)
            parts.update({str(index): (first + index * pitch, first + (index + 1) * pitch) for index in range(self.owner.count)})
        return parts

    def part_at(self, x: int, y: int) -> str:
        if not 0 <= y < self.winfo_height():
            return ""
        part = next((name for name, (left, right) in self._places().items() if left <= x < right), "")
        return "" if part in ("previous", "next") and not self.owner.can_go(-1 if part == "previous" else 1) else part

    def press(self, part: str) -> None:
        if self.owner.building:
            return
        {"previous": self.owner.previous, "next": self.owner.next}.get(part, lambda: self.owner.go(int(part)))()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        owner, middle = self.owner, height / 2
        if not owner.count:
            return
        places = self._places()
        back = self.backdrop()
        for part, way, step in (("previous", "left", -1), ("next", "right", 1)):
            left, right = places[part]
            usable = self.enabled and owner.can_go(step)
            if usable and self.hot == part and self.classic:  # a small grey button that goes in while held
                centre, half = (left + right) / 2, self.px(14)
                self.round_rect(centre - half, middle - half, centre + half, middle + half, 0, fill=palette["window"],
                                relief="pressed" if self.held == part else "raised")
            elif usable and self.hot == part:
                self.disc((left + right) / 2, middle, self.px(14), fill=look.blend(self, back, palette["text"], 0.16 if self.held == part else 0.08))
            self.chevron((left + right) / 2, middle, palette["text"] if usable else palette["text_disabled"], way, 5)
        if self.counted:
            text = ctl.fit_text(self.font(), f"{(owner.value or 0) + 1} / {owner.count}", width)
            self.create_text(width / 2, middle, text=text, font=self.font(), fill=self.ink(palette, "text_muted"), tags="count")
        else:
            idle = look.blend(self, back, palette["text_muted"], 0.45)
            for index in range(owner.count):
                left, right = places[str(index)]
                chosen, hot = index == owner.value, self.hot == str(index)
                colour = palette["accent"] if chosen else palette["text_muted"] if hot else idle
                self.disc((left + right) / 2, middle, self.px(5 if chosen else 4), fill=self.faded(colour, palette), tags="dot")
        if self.ringed:
            self.ring(places["previous"][0], 1, places["next"][1], height - 1, palette, self.px(8))


class _Stage(ctl.Control):
    """What the slides move over. It shows the text of a carousel without slides."""

    focusable = False
    empty_text = ""

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self.empty_text:
            self.create_text(width / 2, height / 2, text=self.empty_text, font=self.font(), fill=palette["text_muted"], width=max(40, width - self.px(24)),
                             justify="center")


class Carousel(look.StateOption, look.Watchable, tk.Frame):
    """Shows one of ``items`` at a time. ``value`` is the number of the slide, from 0, or None without slides.

    ``interval`` is the time in milliseconds after which it goes on by itself, 0 for never. ``wrap`` goes on from the last
    slide to the first; automatic play always does. ``fit`` is ``contain`` (all of a picture) or ``cover`` (it fills the slide and
    is cut). ``controls`` shows the dots and arrows, ``animated`` lets the slides move. ``on_change(index)`` runs after a change.
    A function that builds a slide cannot change ``value`` or ``items``: that raises a ``RuntimeError``."""

    def __init__(self, master: tk.Misc, items: Iterable[Any] = (), value: int = 0, wrap: bool = False, interval: int = 0, animated: bool = True,
                 controls: bool = True, fit: str = "contain", empty_text: str = "Nothing to show", state: str = "normal", width: int = 480,
                 height: int = 300, **options: Any) -> None:
        if fit not in FITS:
            raise ValueError(f"fit must be one of {', '.join(FITS)}, not {fit!r}")
        self._check_state(state)
        items = self._check_items(items)
        first = ctl.whole(value, "value", 0, max(0, len(items) - 1))
        wide, high = ctl.whole(width, "width", 1, 10000), ctl.whole(height, "height", 1, 10000)
        interval = self._check_interval(interval)
        chosen = "background" in options or "bg" in options
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=0, width=look.px(master, wide), height=look.px(master, high), **options)
        self.pack_propagate(False)
        self._init_watch()
        self._init_state(state)
        self.wrap, self.animated, self.fit = bool(wrap), bool(animated), fit
        self._items: list[Any] = []
        self._value: int | None = None
        self._slides: dict[int, tk.Widget] = {}
        self._leaving: int | None = None
        self.building = False  # the function of a slide runs
        self._shift = 0.0  # how far the slide on show still has to go, as a part of the width; below zero it comes from the left
        self._job: str | None = None
        self._waited = 0
        self.stage = _Stage(self, width=1, height=1)
        self.dots = _Dots(self)
        if controls:
            self.dots.pack(side="bottom", fill="x", pady=(look.px(self, 4), 0))
        self.stage.pack(side="top", fill="both", expand=True)
        self.stage.empty_text = str(empty_text) if not items else ""
        self._empty_text = str(empty_text)
        self._ground = overlay.Ground(self, chosen=chosen)
        self._play = press.Ticker(self.stage, TICK_MS, self._tick)
        self.stage.listen("<Configure>", lambda _event: self._put())
        look.follow(self, self._ground.paint)
        self._ground.paint()
        self._interval = 0
        self.interval = interval
        self.dots.configure(state=self.state)
        self._items = items
        if items:
            self._show(first)

    # -- what is in it --------------------------------------------------------------------------------

    @staticmethod
    def _check_items(items: Any) -> list[Any]:
        if isinstance(items, (str, bytes, os.PathLike)) or not isinstance(items, Iterable):
            raise ValueError(f"items must be a list of pictures and functions, not {items!r}")
        found = list(items)
        for item in found:
            if not item or not (callable(item) or isinstance(item, (str, os.PathLike, tk.PhotoImage))):
                raise ValueError(f"items must hold paths, PhotoImages and functions, not {item!r}")
        return found

    @staticmethod
    def _check_interval(interval: Any) -> int:
        if ctl.whole(interval, "interval", 0) and interval < TICK_MS:
            raise ValueError(f"interval must be 0 or at least {TICK_MS} milliseconds, not {interval}")
        return int(interval)

    @property
    def items(self) -> list[Any]:
        return list(self._items)

    @items.setter
    def items(self, items: Iterable[Any]) -> None:
        """Other slides, from the first one on. The old ones are destroyed."""
        checked = self._check_items(items)
        self._check_built()
        self._finish()
        self._keep_keyboard()
        for slide in self._slides.values():
            slide.destroy()
        self._slides, self._ground.parts = {}, []
        self._items, before, self._value = checked, self._value, None
        self.stage.empty_text = "" if checked else self._empty_text
        self.stage.invalidate()
        if checked:
            self._show(0)
        self.dots.invalidate()
        if before != self._value:
            self._changed()

    @property
    def count(self) -> int:
        return len(self._items)

    # -- going to a slide -----------------------------------------------------------------------------

    @property
    def value(self) -> int | None:
        return self._value

    @value.setter
    def value(self, value: Any) -> None:
        if not self._items:
            raise ValueError(f"value cannot be {value!r}: the carousel has no slides")
        self._go(ctl.whole(value, "value", 0, len(self._items) - 1), None)

    def can_go(self, step: int) -> bool:
        """Whether there is a slide after (1) or before (-1) this one."""
        return self._value is not None and self.count > 1 and (self.wrap or 0 <= self._value + step < self.count)

    def next(self) -> None:
        """Go to the next slide. On the last one it goes to the first with ``wrap`` and stays otherwise."""
        self._step(1)

    def previous(self) -> None:
        self._step(-1)

    def go(self, index: int) -> None:
        """Go to a slide, as a click on its dot does."""
        self.value = index

    def _step(self, step: int, around: bool = False) -> None:
        if self._value is not None and self.count > 1 and (around or self.can_go(step)):
            self._go((self._value + step) % self.count, step)

    def _go(self, index: int, way: int | None) -> None:
        if index == self._value:
            return
        assert self._value is not None
        self._check_built()
        self._finish()
        self._show(index, way or (1 if index > self._value else -1))
        self._changed()

    def _check_built(self) -> None:
        if self.building:
            raise RuntimeError("the slides cannot change while the function of a slide runs; use after_idle for that")

    def _show(self, index: int, way: int = 0) -> None:
        slide = self._slide(index)  # first: when its function fails the old slide stays
        before, self._value = self._value, index
        self._waited = 0
        if before is not None:
            self._leaving = before
            self._keep_keyboard()
        self._shift = float(way) if self.animated and self.stage.winfo_viewable() else 0.0
        self._put()
        tk.Misc.lift(slide)  # a canvas has a method of its own with that name
        self.dots.invalidate()
        self._move()

    def _slide(self, index: int) -> tk.Widget:
        found = self._slides.get(index)
        if found is not None and found.winfo_exists():
            return found
        item = self._items[index]
        if callable(item) and not isinstance(item, tk.PhotoImage):
            frame = tk.Frame(self.stage, borderwidth=0, background=str(self.cget("background")))
            frame.pack_propagate(False)
            frame.grid_propagate(False)
            self.building = True
            try:
                item(frame)
            except BaseException:
                frame.destroy()
                raise
            finally:
                self.building = False
            self._ground.add(frame)
            self._slides[index] = frame
        else:
            self._slides[index] = _PictureSlide(self.stage, item, self.fit)
        return self._slides[index]

    def _keep_keyboard(self) -> None:
        """The slide that leaves had the keyboard: the dots take it, or the carousel when they do not show."""
        slide = self._slides.get(self._leaving if self._leaving is not None else self._value if self._value is not None else -1)
        if slide is not None and f"{self.tk.call('focus')}.".startswith(f"{slide}."):
            self.focus_set()

    # -- moving ---------------------------------------------------------------------------------------

    def _move(self) -> None:
        """One step of the way. The steps get shorter towards the end."""
        self._job = None
        self._shift *= 0.72
        if abs(self._shift) * max(1, self.stage.winfo_width()) < 1:
            self._finish()
            return
        self._put()
        self._job = look.later(self, self._move, FRAME_MS)

    def _finish(self) -> None:
        """Put the slide in its place and let go of the one that left."""
        if self._job is not None:
            look.cancel_later(self, self._job)
            self._job = None
        self._shift = 0.0
        if self._leaving is not None and self._leaving != self._value:
            gone = self._slides.get(self._leaving)
            if isinstance(gone, _PictureSlide):
                del self._slides[self._leaving]
                gone.destroy()
            elif gone is not None and gone.winfo_exists():
                gone.place_forget()
        self._leaving = None
        self._put()

    @property
    def moving(self) -> bool:
        return self._job is not None

    def _put(self) -> None:
        if self._value is None:
            return
        width = max(1, self.stage.winfo_width())
        place = round(self._shift * width)
        for index, x in ((self._value, place), (self._leaving, place - width if self._shift > 0 else place + width)):
            slide = self._slides.get(index) if index is not None else None
            if slide is not None and slide.winfo_exists():
                slide.place(x=x, y=0, relwidth=1, relheight=1)

    # -- automatic play -------------------------------------------------------------------------------

    @property
    def interval(self) -> int:
        """Milliseconds between slides that change by themselves; 0 when they do not."""
        return self._interval

    @interval.setter
    def interval(self, interval: Any) -> None:
        self._interval, self._waited = self._check_interval(interval), 0
        if self._interval:
            self._play.start()
        else:
            self._play.stop()

    @property
    def paused(self) -> bool:
        """Whether automatic play waits: the pointer or the keyboard is on the carousel, or it is disabled."""
        if not self.enabled or f"{self.tk.call('focus')}.".startswith(f"{self}."):
            return True
        x, y = self.winfo_pointerxy()
        under = str(self.tk.call("winfo", "containing", x, y))
        return f"{under}.".startswith(f"{self}.")

    def _tick(self) -> None:
        self._waited = 0 if self.paused or self.building else self._waited + TICK_MS
        if self._waited >= self._interval:
            self._waited = 0
            self._step(1, around=True)

    # -- state ----------------------------------------------------------------------------------------

    def focus_set(self) -> None:
        if self.dots.winfo_manager():
            self.dots.focus_set()
        else:
            super().focus_set()  # Tab goes on in the slide

    def _apply_enabled(self) -> None:
        self.dots.configure(state=self.state)


__all__ = ["Carousel", "FITS"]
