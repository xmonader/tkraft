"""Dialogs that ask for a colour or a font. Standard library only.

    colour = ColorDialog(window, initialcolor="#2563eb").execute()        # "#rrggbb", or None when cancelled
    clear = ColorDialog(window, initialcolor="#2563eb80", alpha=True).execute()        # "#rrggbbaa"
    chosen = FontDialog(window, initialfont="Helvetica 12 bold").execute()
    if chosen:
        label.configure(font=chosen)                                       # ("Helvetica", 12, "bold")

Both are modal, take the theme of the program and work with the keyboard alone: Tab goes from part to part, the arrows
move inside a part, Enter accepts and Escape cancels.

The colour that a dialog returned is offered under Recent the next time, for as long as the program runs. The button with the
pipette takes a colour from anywhere on the screen. Tk cannot read the screen, so the button needs Pillow, and it is left
out where the desktop does not let programs look at the screen (Wayland).

A computer may have thousands of fonts and Tk needs about 10 ms to open one. The list of families therefore opens the fonts of
the rows in view only, one at a time, and "Monospace only" looks through the others in small portions while the list fills.
"""

from __future__ import annotations

import colorsys
import os
import re
import time
import tkinter as tk
from collections import OrderedDict
from collections.abc import Callable, Iterable
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import dialogs as dialogs
from . import fieldbox as fieldbox
from . import imaging as imaging
from . import look as look
from . import overlay as overlay
from . import paint as paint
from . import pickers as pickers
from . import press as press
from . import search as search
from . import toggles as toggles

COLUMN = 248  # the width of each half of the colour dialog
RECENT = 16  # colours remembered
THEME_COLOURS = ("accent", "success", "warning", "danger", "text", "text_muted", "border", "surface")
STYLES = ("Regular", "Bold", "Italic", "Bold italic")
SIZES = (8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48, 60, 72)
LARGEST_SIZE = 999
FACES = 60  # fonts kept open for the list
SAMPLE = "The quick brown fox jumps over the lazy dog 0123456789"
FIXED_NAMES = re.compile(r"mono|code|courier|consol|typewriter|terminal|fixed|cursor", re.IGNORECASE)
RGB = tuple[int, int, int]


# -- parts of both ---------------------------------------------------------------------------------------


class _Field(fieldbox.FieldBox):
    """A small entry with a letter before it. ``changed(value)`` runs for each text that ``read`` accepts, which raises
    ValueError for the others; Up and Down change a number by one, with Shift by ten."""

    def __init__(self, master: tk.Misc, prefix: str, read: Callable[[str], Any], changed: Callable[[Any], Any], restore: Callable[[], Any],
                 numeric: bool = True, width: int = 4) -> None:
        super().__init__(master)
        self.read, self.changed, self.restore = read, changed, restore
        self.wrong = False  # the text is no value; it is marked when the user tries to leave with it
        self._own = False
        self.variable = tk.StringVar(self)
        self._make_entry(self.variable, width=width)
        self.prefix = tk.Label(self, text=prefix, borderwidth=0, padx=0, pady=0) if prefix else None
        look.trace(self, self.variable, self._typed)
        self.entry.bind("<FocusOut>", lambda _event: self.settle(), add="+")
        self.entry.bind("<FocusIn>", lambda _event: self.entry.selection_range(0, "end"), add="+")
        if numeric:
            for key, step in (("<Up>", 1), ("<Down>", -1), ("<Shift-Up>", 10), ("<Shift-Down>", -10)):
                self.entry.bind(key, lambda _event, step=step: self._step(step))
        self._finish()

    def show(self, text: str) -> None:
        """Write a value the program chose."""
        if self.variable.get() != text:
            self._own = True
            self.variable.set(text)
            self._own = False
        self.wrong = self.invalid = False

    def settle(self) -> None:
        """Put the value back in place of a text that is none."""
        if fieldbox.alive(self):
            self.restore()

    def _typed(self) -> None:
        if self._own:
            return
        try:
            value = self.read(self.variable.get().strip())
        except ValueError:
            self.wrong = True
            return
        self.wrong = self.invalid = False
        self.changed(value)

    def _step(self, step: int) -> str:
        if self.wrong:
            self.restore()
        try:
            value = self.read(str(int(self.variable.get()) + step))
        except ValueError:
            return "break"  # at the end of the range
        self.show(str(value))
        self.changed(value)
        return "break"

    def _parts(self) -> tuple[list[tk.Widget], list[tk.Widget]]:
        return [self.prefix] if self.prefix is not None else [], []

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        super()._dress(palette, field, ink, muted)
        if self.prefix is not None:
            self.prefix.configure(background=field, foreground=muted, font=look.font(self))


def _whole(low: int, high: int) -> Callable[[str], int]:
    def read(text: str) -> int:
        if not text.isascii() or not text.isdigit() or not low <= int(text) <= high:
            raise ValueError(f"Enter a number from {low} to {high}.")
        return int(text)

    return read


class _Window(dialogs._Modal):
    """What the two dialogs share: OK, Cancel and their keys."""

    def __init__(self, master: tk.Misc, title: str) -> None:
        super().__init__(master, title)
        self.result: Any = None
        self.fields: list[_Field] = []
        row = self.button_row()
        self.ok = self.button(row, "OK", self.accept, "Accent.TButton")
        self.cancel_button = self.button(row, "Cancel", self.cancel)
        self.notice = self.tint(ttk.Label(row, wraplength=self.px(260), justify="left"), "danger")
        self.notice.pack(side="left")
        self.cancel_button.bind("<Return>", lambda _event: self.cancel() or "break")
        self.top = ttk.Frame(self.body)
        self.top.pack(side="top", fill="both", expand=True)
        row.lift()  # Tab follows the stacking order
        self.cancel_button.lower(self.ok)
        for key in ("<Return>", "<KP_Enter>"):
            self.bind(key, lambda _event: self.accept())
        self.bind("<Escape>", lambda _event: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)

    def caption(self, master: tk.Misc, text: str) -> ttk.Label:
        return self.tint(ttk.Label(master, text=text, font=look.font(self, factor=0.92)), "text_muted")

    def value(self) -> Any:
        raise NotImplementedError

    def accept(self) -> None:
        wrong = next((field for field in self.fields if field.wrong), None)
        if wrong is not None:
            wrong.invalid = True
            wrong.focus_set()
            return
        self.result = self.value()
        self.dismiss()

    def cancel(self) -> None:
        self.result = None
        self.dismiss()

    def ask(self) -> Any:
        try:
            self.popup()
        except tk.TclError:
            if look.alive(self):
                raise
            return None  # the program closed the window before it was on the screen
        self.wait_window()
        return self.result


# -- colour ----------------------------------------------------------------------------------------------


def _strip_png(columns: list[tuple[RGB, float]], height: int, radius: float, field: int, checks: tuple[RGB, RGB]) -> bytes:
    """A box with round corners whose columns have a colour and an opacity, over a checkerboard of ``field`` pixels."""
    width, kinds = len(columns), []
    for kind in (0, 1):
        line = bytearray()
        for column, (colour, opacity) in enumerate(columns):
            under = checks[(column // field + kind) % 2]
            line += bytes((*(round(below + (above - below) * opacity) for above, below in zip(colour, under)), 255))
        kinds.append(line)
    rows, edge = [], int(radius) + 1
    for row in range(height):
        line = bytearray(kinds[row // field % 2])
        down = max(radius - row - 0.5, row + 0.5 - height + radius)
        if down > 0:
            for column in range(min(edge, width)):
                across = radius - column - 0.5
                if across > 0:
                    cover = round(255 * min(1.0, max(0.0, radius - (across * across + down * down) ** 0.5 + 0.5)))
                    line[column * 4 + 3] = line[(width - 1 - column) * 4 + 3] = cover
        rows.append(bytes(line))
    return paint.png(width, height, rows)


def _checks(widget: ctl.Control, palette: dict[str, str]) -> tuple[RGB, RGB]:
    return (255, 255, 255), paint.rgb(widget, look.blend(widget, "#ffffff", "#000000", 0.2))


class _OpacityBar(ctl.Control):
    """From clear at the left to solid at the right. ``amount`` is from 0 to 1."""

    def __init__(self, master: tk.Misc, width: int, height: int, moved: Callable[[], Any]) -> None:
        self.amount, self.colour, self.moved = 1.0, "#000000", moved
        super().__init__(master, width=width, height=height, cursor="hand2")
        for sequence in ("<ButtonPress-1>", "<B1-Motion>"):
            self.listen(sequence, lambda event: self._go((event.x - self.px(8)) / max(1, self.winfo_width() - 1 - 2 * self.px(8))))
        for key, step in (("Left", -1), ("Down", -1), ("Right", 1), ("Up", 1)):
            self.listen(f"<{key}>", lambda _event, step=step: self._go(self.amount + step / 100) or "break")
            self.listen(f"<Shift-{key}>", lambda _event, step=step: self._go(self.amount + step / 10) or "break")

    def show(self, colour: str, amount: float) -> None:
        self.colour, self.amount = colour, amount
        self.invalidate()

    def _go(self, amount: float) -> None:
        self.show(self.colour, min(1.0, max(0.0, amount)))
        self.moved()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        thick, inset, colour = self.px(10), self.px(8), paint.rgb(self, self.colour)
        span = max(1, width - 1 - 2 * inset)
        columns = [(colour, min(1.0, max(0.0, (column - inset) / span))) for column in range(width)]
        strip = _strip_png(columns, thick, thick / 2, max(2, thick // 2), _checks(self, palette))
        self.stamp(tk.PhotoImage(master=self, data=strip, format="png"), 0, (height - thick) / 2)
        self.disc(inset + self.amount * span, height / 2, self.px(8), fill=look.blend(self, "#ffffff", self.colour, self.amount),
                  outline=palette["accent"] if self._focused else "#ffffff", width=self.px(2), shadow=self.px(2))


class _Compare(press.Pressable):
    """The colour from before beside the new one. A click on the old one, Enter or Space takes it back."""

    def __init__(self, master: tk.Misc, old: tuple[str, float], width: int, restore: Callable[[], Any]) -> None:
        self.old, self.new, self.restore = old, old, restore
        super().__init__(master, width=width)
        for key in ("<space>", "<Return>", "<KP_Enter>"):
            self.listen(key, lambda _event: self._key_press("old"))

    def natural(self, width: int) -> tuple[int, int]:
        return self.px(COLUMN), self.px(44) + self.px(4) + self.font(0.92).metrics("linespace")

    def part_at(self, x: int, y: int) -> str:
        return "old" if 0 <= x < self.winfo_width() / 2 and 0 <= y < self.px(44) else ""

    def press(self, part: str) -> None:
        self.restore()

    def show(self, new: tuple[str, float]) -> None:
        self.new = new
        self.invalidate()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        high, half, radius = self.px(44), width // 2, self.px(8)
        columns = [(paint.rgb(self, colour), opacity) for colour, opacity in (self.old, self.new)]
        strip = _strip_png([columns[0]] * half + [columns[1]] * (width - half), high, radius, self.px(6), _checks(self, palette))
        self.stamp(tk.PhotoImage(master=self, data=strip, format="png"), 0, 0)
        if self.classic:  # the two colours lie in a box, as a colour well of the time
            self.round_rect(0, 0, width, high, radius, relief="sunken")
        else:
            self.round_rect(0, 0, width, high, radius, outline=palette["text_muted"] if self.hot else palette["border"], width=self.px(1))
        if self.ringed:
            self.round_rect(0, 0, width, high, radius, outline=palette["accent"], width=self.px(2), tags="ring")
        for text, x in (("Before", half / 2), ("New", half + (width - half) / 2)):
            self.create_text(x, high + self.px(4), text=text, anchor="n", font=self.font(0.92), fill=palette["text_muted"])


def split_opacity(widget: tk.Misc, value: Any, alpha: bool, name: str = "colour") -> tuple[str, float]:
    """``#rrggbb`` and an opacity from 0 to 1 out of a colour; ``#rrggbbaa`` only where opacity is asked for."""
    text = "" if value is None else str(value).strip()
    if alpha and re.fullmatch(r"#?[0-9a-fA-F]{8}", text):
        text = text.lstrip("#").lower()
        return f"#{text[:6]}", int(text[6:], 16) / 255
    return pickers.as_colour(widget, text, name), 1.0


def recent_colours(master: tk.Misc) -> list[str]:
    """The colours that the dialogs of this program returned, the newest first."""
    return list(master._root().__dict__.get("_tkraft_recent_colours", ()))


def _remember(master: tk.Misc, colour: str) -> None:
    kept = [colour, *(other for other in recent_colours(master) if other != colour)]
    master._root().__dict__["_tkraft_recent_colours"] = kept[:RECENT]


def can_read_screen(widget: tk.Misc) -> bool:
    """Whether a colour can be taken from the screen: Pillow is there and the desktop allows it."""
    try:
        imaging.pillow()
        from PIL import ImageGrab, features  # noqa: F401
    except (imaging.MissingPillow, ImportError):
        return False
    if widget.tk.call("tk", "windowingsystem") != "x11":
        return True
    wayland = os.environ.get("WAYLAND_DISPLAY") or os.environ.get("XDG_SESSION_TYPE") == "wayland"
    return not wayland and bool(features.check_feature("xcb"))


def read_screen(widget: tk.Misc) -> Any:
    """A Pillow image of the screen. Raises OSError when the desktop refuses."""
    from PIL import ImageGrab

    if widget.tk.call("tk", "windowingsystem") == "x11":
        return ImageGrab.grab(xdisplay=widget.winfo_screen()).convert("RGB")
    return ImageGrab.grab().convert("RGB")


class _ScreenPicker(tk.Toplevel):
    """A picture of the screen over the screen, with a magnifier at the pointer. A click or Enter takes the colour in the
    middle of it, the arrows move the pointer by a pixel (with Shift by ten), Escape and the right button give up."""

    PIXELS = 11  # across the magnifier

    def __init__(self, master: tk.Misc, image: Any, done: Callable[[str | None], Any]) -> None:
        super().__init__(master, cursor="crosshair", borderwidth=0, highlightthickness=0)
        self.withdraw()
        self.overrideredirect(True)
        self.image, self.done = image, done
        self.zoom = look.px(self, 10)
        self.colour = "#000000"
        wide, high = self.winfo_screenwidth(), self.winfo_screenheight()
        self._scale = image.width / wide, image.height / high  # a dense screen has more pixels than Tk counts
        shown = image if image.size == (wide, high) else image.resize((wide, high))
        self._screen = tk.PhotoImage(master=self, data=b"P6 %d %d 255\n" % (wide, high) + shown.tobytes(), format="ppm")
        self.canvas = tk.Canvas(self, width=wide, height=high, borderwidth=0, highlightthickness=0)
        self.canvas.pack()
        self.canvas.create_image(0, 0, image=self._screen, anchor="nw")
        self._lens: tk.PhotoImage | None = None
        self.geometry(f"{wide}x{high}+0+0")
        self.bind("<Motion>", lambda event: self.look_at(event.x_root, event.y_root))
        self.bind("<ButtonRelease-1>", lambda _event: self._end(self.colour))
        self.bind("<Button-3>", lambda _event: self._end(None))
        self.bind("<Escape>", lambda _event: self._end(None))
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            self.bind(key, lambda _event: self._end(self.colour))
        for key, across, down in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            self.bind(f"<{key}>", lambda _event, across=across, down=down: self._nudge(across, down))
            self.bind(f"<Shift-{key}>", lambda _event, across=across, down=down: self._nudge(across * 10, down * 10))
        self.deiconify()
        self.lift()
        self.update_idletasks()
        try:
            self.grab_set()
        except tk.TclError:
            pass  # another program holds the pointer: the clicks on this window still arrive
        self.focus_force()
        self.look_at(*self.winfo_pointerxy())

    def look_at(self, x: int, y: int) -> None:
        """Show the magnifier for a place on the screen."""
        wide, high = self.winfo_screenwidth(), self.winfo_screenheight()
        self.at = max(0, min(x, wide - 1)), max(0, min(y, high - 1))
        column, row = (min(size - 1, int((place + 0.5) * scale)) for place, scale, size in zip(self.at, self._scale, self.image.size))
        self.colour = "#{:02x}{:02x}{:02x}".format(*self.image.getpixel((column, row)))
        half, side = self.PIXELS // 2, self.PIXELS * self.zoom
        part = self.image.crop((column - half, row - half, column + half + 1, row + half + 1)).resize((side, side), 0)  # 0 keeps the pixels square
        self._lens = tk.PhotoImage(master=self, data=b"P6 %d %d 255\n" % part.size + part.tobytes(), format="ppm")
        gap, text = look.px(self, 18), look.px(self, 26)
        left = self.at[0] + gap if self.at[0] + gap + side < wide else self.at[0] - gap - side
        top = self.at[1] + gap if self.at[1] + gap + side + text < high else self.at[1] - gap - side - text
        palette, canvas = look.colours(self), self.canvas
        canvas.delete("lens")
        canvas.create_rectangle(left - 2, top - 2, left + side + 1, top + side + text + 1, fill=palette["surface"], outline=palette["border"], tags="lens")
        canvas.create_image(left, top, image=self._lens, anchor="nw", tags="lens")
        middle = left + half * self.zoom, top + half * self.zoom
        for grow, colour in ((1, "#000000"), (0, "#ffffff")):
            canvas.create_rectangle(middle[0] - grow, middle[1] - grow, middle[0] + self.zoom - 1 + grow, middle[1] + self.zoom - 1 + grow, outline=colour, tags="lens")
        chip = look.px(self, 14)
        canvas.create_rectangle(left + 6, top + side + (text - chip) // 2, left + 6 + chip, top + side + (text + chip) // 2, fill=self.colour, outline=palette["border"], tags="lens")
        canvas.create_text(left + 14 + chip, top + side + text / 2, text=self.colour, anchor="w", font=look.font(self), fill=palette["text"], tags=("lens", "code"))

    def _nudge(self, across: int, down: int) -> str:
        x, y = self.at[0] + across, self.at[1] + down
        self.look_at(x, y)
        self.event_generate("<Motion>", warp=True, x=self.at[0], y=self.at[1])
        return "break"

    def _end(self, colour: str | None) -> None:
        self.destroy()
        self.done(colour)


class _ColourWindow(_Window):
    def __init__(self, master: tk.Misc, dialog: ColorDialog) -> None:
        super().__init__(master, dialog.title or "Choose a colour")
        self.alpha = dialog.alpha
        colour, self.opacity = split_opacity(self, dialog.initialcolor, self.alpha, "initialcolor")
        self.before = colour or "#000000", self.opacity
        self.hsv = colorsys.rgb_to_hsv(*(part / 255 for part in paint.rgb(self, self.before[0])))
        wide, space = self.px(COLUMN), self.px(12)
        left, right, below, beside = (ttk.Frame(self.top) for _part in range(4))
        for place, part in enumerate((left, right, below, beside)):
            part.grid(row=place // 2, column=place % 2, sticky="n", padx=(self.px(20) if place % 2 else 0, 0))
        self.area = pickers._ColourArea(left, wide, self.px(168), self._dragged)
        self.hue = pickers._HueBar(left, wide, self.px(20), self._dragged)
        self.area.pack()
        self.hue.pack(pady=(space, 0))
        self.bar: _OpacityBar | None = None
        if self.alpha:
            self.bar = _OpacityBar(left, wide, self.px(20), self._faded)
            self.bar.pack(pady=(self.px(8), 0))
        self.caption(below, "Palette").pack(anchor="w", pady=(space, self.px(6)))
        self.palette_grid = pickers._Swatches(below, dialog.swatches, wide, self._picked)
        self.palette_grid.pack()
        self._build_fields(right, wide)
        self.caption(beside, "Theme").pack(anchor="w", pady=(space, self.px(6)))
        self.theme_grid = pickers._Swatches(beside, self._theme_colours(), wide, self._picked)
        self.theme_grid.pack()
        self.caption(beside, "Recent").pack(anchor="w", pady=(space, self.px(6)))
        recent = recent_colours(self)
        self.recent_grid: pickers._Swatches | None = None
        if recent:
            self.recent_grid = pickers._Swatches(beside, recent, wide, self._picked)
            self.recent_grid.pack()
        else:
            self.caption(beside, "The colours you choose appear here.").pack(anchor="w")
        self.first_focus = self.hex.entry
        self._show()

    def _build_fields(self, master: tk.Misc, wide: int) -> None:
        self.compare = _Compare(master, self.before, wide, self._take_back)
        self.compare.pack()
        line = ttk.Frame(master)
        line.pack(fill="x", pady=(self.px(12), 0))
        self.hex = _Field(line, "Hex", self._read_hex, self._typed_hex, self._show, numeric=False, width=9)
        self.pipette: press.IconButton | None = None
        if can_read_screen(self):
            self.pipette = press.IconButton(line, "pipette", self.pick_from_screen, tooltip="Take a colour from the screen", kind="default")
            self.pipette.pack(side="right", padx=(self.px(8), 0))
        self.hex.pack(side="left", fill="x", expand=True)
        self.fields.append(self.hex)
        if self.alpha:
            self.percent = _Field(line, "%", _whole(0, 100), self._typed_opacity, self._show, width=3)
            self.percent.pack(side="left", padx=(self.px(8), 0))
            self.fields.append(self.percent)
        self.numbers: dict[str, _Field] = {}
        for group, typed in (((("R", 255), ("G", 255), ("B", 255)), self._typed_rgb), ((("H", 360), ("S", 100), ("V", 100)), self._typed_hsv)):
            row = ttk.Frame(master)
            row.pack(fill="x", pady=(self.px(8), 0))
            for place, (name, high) in enumerate(group):
                field = self.numbers[name] = _Field(row, name, _whole(0, high), lambda value, name=name, typed=typed: typed(name, value), self._show)
                field.grid(row=0, column=place, sticky="ew", padx=(self.px(8) if place else 0, 0))
                row.columnconfigure(place, weight=1, uniform="number")
                self.fields.append(field)

    def _theme_colours(self) -> list[str]:
        palette = look.colours(self)
        return list(dict.fromkeys(pickers.as_colour(self, palette[name]) for name in THEME_COLOURS))

    def _restyle(self) -> None:
        super()._restyle()
        self.theme_grid.colours = self._theme_colours()
        self.theme_grid.show_colour(self.colour)

    # -- the colour -----------------------------------------------------------------------------------

    @property
    def colour(self) -> str:
        return pickers._hex(*self.hsv)

    def value(self) -> str:
        _remember(self, self.colour)
        return f"{self.colour}{round(self.opacity * 255):02x}" if self.alpha else self.colour

    def _set(self, colour: str, source: _Field | None = None) -> None:
        """A colour given as text. A grey has no hue and black no saturation: those stay as they were."""
        hue, full, bright = colorsys.rgb_to_hsv(*(part / 255 for part in paint.rgb(self, colour)))
        self.hsv = hue if full and bright else self.hsv[0], full if bright else self.hsv[1], bright
        self._show(source)

    def _show(self, source: _Field | None = None) -> None:
        """Bring every part up to date, except the field that is being typed in."""
        colour, (hue, full, bright) = self.colour, self.hsv
        self.area.show_colour(hue, (full, bright))
        self.hue.show_hue(hue)
        if self.bar is not None:
            self.bar.show(colour, self.opacity)
        self.compare.show((colour, self.opacity))
        for grid in (self.palette_grid, self.theme_grid, self.recent_grid):
            if grid is not None:
                grid.show_colour(colour)
        red, green, blue = paint.rgb(self, colour)
        texts = {"R": red, "G": green, "B": blue, "H": round(hue * 360), "S": round(full * 100), "V": round(bright * 100)}
        for name, number in texts.items():
            if self.numbers[name] is not source:
                self.numbers[name].show(str(number))
        if self.hex is not source:
            self.hex.show(colour)
        if self.alpha and self.percent is not source:
            self.percent.show(str(round(self.opacity * 100)))

    def _dragged(self) -> None:
        self.hsv = self.hue.hue, *self.area.at
        self._show()

    def _faded(self) -> None:
        assert self.bar is not None
        self.opacity = self.bar.amount
        self._show()

    def _picked(self, colour: str, _by_key: bool) -> None:
        self._set(colour)

    def _take_back(self) -> None:
        self.opacity = self.before[1]
        self._set(self.before[0])

    def _read_hex(self, text: str) -> tuple[str, float | None]:
        colour, opacity = split_opacity(self, text, self.alpha)
        if not colour:
            raise ValueError("Enter a colour like #2563eb.")
        return colour, opacity if len(text.lstrip("#")) == 8 and self.alpha else None

    def _typed_hex(self, value: tuple[str, float | None]) -> None:
        if value[1] is not None:
            self.opacity = value[1]
        self._set(value[0], self.hex)

    def _typed_opacity(self, percent: int) -> None:
        self.opacity = percent / 100
        self._show(self.percent)

    def _typed_rgb(self, name: str, value: int) -> None:
        parts = dict(zip("RGB", paint.rgb(self, self.colour)))
        parts[name] = value
        self._set("#{R:02x}{G:02x}{B:02x}".format(**parts), self.numbers[name])

    def _typed_hsv(self, name: str, value: int) -> None:
        parts = dict(zip("HSV", self.hsv))
        parts[name] = value / (360 if name == "H" else 100)
        self.hsv = parts["H"], parts["S"], parts["V"]
        self._show(self.numbers[name])

    # -- a colour from the screen ---------------------------------------------------------------------

    def pick_from_screen(self) -> None:
        """Hide the dialog and let the user point at a colour."""
        place = f"+{self.winfo_x()}+{self.winfo_y()}"
        self.notice.configure(text="")

        def back(colour: str | None) -> None:
            self.geometry(place)
            self.deiconify()
            self.lift()
            try:
                self.grab_set()
            except tk.TclError:
                pass  # another program holds the pointer: the dialog works all the same
            if self.pipette is not None:
                self.pipette.focus_force()
            if colour is not None:
                self._set(colour)

        def look_now() -> None:
            try:
                image = read_screen(self)
            except (OSError, ValueError, tk.TclError) as error:
                back(None)
                self.notice.configure(text=f"The screen cannot be read: {error}")
                return
            _ScreenPicker(self, image, back)

        self.withdraw()
        look.later(self, look_now, 250)  # what was behind the dialog needs a moment to appear


class ColorDialog:
    """Ask for a colour with ``execute()``: ``#rrggbb``, or None when the user cancels.

    ``alpha`` adds the opacity; the colours are ``#rrggbbaa`` then. ``swatches`` replaces the colours of the palette."""

    def __init__(self, master: tk.Misc, title: str = "Choose a colour", initialcolor: str = "", alpha: bool = False,
                 swatches: Iterable[str] | None = None) -> None:
        self.master, self.title, self.initialcolor, self.alpha = master, str(title or ""), initialcolor, bool(alpha)
        split_opacity(master, initialcolor, self.alpha, "initialcolor")
        self.swatches = [pickers.as_colour(master, colour, "swatches entry") for colour in (pickers.PALETTE if swatches is None else swatches)]
        if not self.swatches or "" in self.swatches:
            raise ValueError(f"swatches must be one or more colours, not {self.swatches!r}")

    def execute(self) -> str | None:
        return _ColourWindow(self.master, self).ask()


# -- font -----------------------------------------------------------------------------------------------


def font_families(master: tk.Misc) -> list[str]:
    """The families of this computer in alphabetical order, without the sideways and hidden ones."""
    return sorted({name for name in tkfont.families(master) if name and name[0] not in "@."}, key=str.casefold)


class _Faces:
    """The fonts that the rows in view are drawn with, the last ones used. Tk closes a font that nothing shows: a text on a
    canvas that is never on the screen keeps each of them open."""

    def __init__(self, master: tk.Misc) -> None:
        self.holder = tk.Canvas(master, width=1, height=1)
        self._fonts: OrderedDict[str, tuple[tkfont.Font, int]] = OrderedDict()

    def get(self, family: str) -> tkfont.Font | None:
        if family not in self._fonts:
            return None
        self._fonts.move_to_end(family)
        return self._fonts[family][0]

    def load(self, family: str) -> tkfont.Font:
        size = abs(tkfont.nametofont("TkDefaultFont", self.holder).actual("size")) or 10
        made = tkfont.Font(self.holder, family=family, size=round(size * 1.15))
        self._fonts[family] = made, self.holder.create_text(0, 0, text="Aa", font=made)
        while len(self._fonts) > FACES:
            _family, (_font, item) = self._fonts.popitem(last=False)
            self.holder.delete(item)
        return made


class _Choices(fieldbox.RowList):
    """A list that tells which row the user moved to, by key or by click."""

    on_move: Callable[[int], Any] | None = None

    def _go(self, row: int, extend: bool = False) -> None:
        before = self._current
        super()._go(row, extend)
        if self._current != before and self.on_move is not None:
            self.on_move(self._current)


class _FamilyList(_Choices):
    """The names in the font of the program, each with a sample of its own font once that is open."""

    def __init__(self, master: tk.Misc, **options: Any) -> None:
        self.faces = _Faces(master)
        self._waiting: list[int] = []
        self._loader: str | None = None
        super().__init__(master, **options)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self._waiting = []
        if not self._rows:
            super().draw(width, height, palette)
            return
        font, high, pad, inset = self.font(), self.row_height, self.px(10), self.px(1)
        for row in range(self._top, min(len(self._rows), self._top + height // high + 1)):
            y = (row - self._top) * high
            fill = palette["accent_soft"] if row in self._chosen_rows else palette["hover"] if row == self._hot else ""
            ink = self.ink(palette)
            if look.solid(self):  # the chosen family in the selection colour; the pointer lights only what the desktop lit
                fill = "" if fill == palette["hover"] == palette["window"] else fill
                if self._lit(row):
                    fill, ink = overlay.chosen(self, palette)
            if fill:
                self.round_rect(0, y + inset, width, y + high - inset, self.px(6), fill=fill)
            name = ctl.fit_text(font, self._rows[row], width - 3 * pad - self.px(40))
            self.create_text(pad, y + high / 2, text=name, anchor="w", font=font, fill=ink)
            face = self.faces.get(self._rows[row])
            if face is None:
                self._waiting.append(row)
            else:
                self._sample(row, face, palette)
        if self._waiting and self._loader is None:
            self._loader = look.later(self, self._load_one, 1)

    def _lit(self, row: int) -> bool:
        """Whether the row is drawn in the selection colour of a classic style."""
        return look.solid(self) and self.enabled and row in self._chosen_rows

    def _sample(self, row: int, face: tkfont.Font, palette: dict[str, str]) -> None:
        self.create_text(self.winfo_width() - self.px(10), (row - self._top + 0.5) * self.row_height, text="Aa", anchor="e", font=face,
                         fill=overlay.chosen(self, palette)[1] if self._lit(row) else palette["text_muted"], tags="face")

    def _load_one(self) -> None:
        """Open one font and return to the event loop, so that scrolling and typing go on."""
        self._loader = None
        if self._job is not None:
            return  # the rows changed or moved: the drawing that is due says which fonts are missing now
        if self._waiting:
            row = self._waiting.pop(0)
            self._sample(row, self.faces.load(self._rows[row]), look.colours(self, self._override))
        if self._waiting:
            self._loader = look.later(self, self._load_one, 1)


class _Panel(fieldbox.ListPanel):
    """A ``ListPanel`` around a list of another class."""

    def __init__(self, master: tk.Misc, kind: type[_Choices], width: int, height: int, **options: Any) -> None:
        tk.Frame.__init__(self, master, borderwidth=0, highlightthickness=0, takefocus=0)
        self._override = None
        self.backing = fieldbox.Edge(self)
        pad = look.px(self, 4)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.rows = kind(self, width=width - 2 * pad, height=height, **options)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.rows.scroll_to, takefocus=0)
        self.rows.on_scroll = look.hide_when_not_needed(self.bar)
        self.rows.grid(row=0, column=0, sticky="nsew", padx=pad, pady=pad)
        self.bar.grid(row=0, column=1, sticky="ns", padx=(0, pad), pady=pad)
        self.grid_propagate(False)  # the scroll bar takes its room from the rows
        self.configure(width=width, height=height + 2 * pad)
        for sequence in ("<FocusIn>", "<FocusOut>"):
            self.rows.listen(sequence, lambda event: self._edge(event.type == tk.EventType.FocusIn))
        look.follow(self, self.restyle)
        self.restyle()


class _FixedFonts:
    """Finds the families whose letters all have the same width. Each one has to be opened, so it works in portions of a
    few hundredths of a second, starts with the likely names and remembers what it found for the whole program."""

    PORTION = 0.015

    def __init__(self, master: tk.Misc, families: list[str], found: Callable[[], Any]) -> None:
        self.master, self.families, self.found = master, families, found
        self.known: dict[str, bool] = master._root().__dict__.setdefault("_tkraft_fixed_fonts", {})
        self._left: list[str] = []
        self._job: str | None = None

    @property
    def left(self) -> int:
        return len(self._left)

    def start(self) -> None:
        self._left = sorted((name for name in self.families if name not in self.known), key=lambda name: not FIXED_NAMES.search(name))
        self._again()

    def stop(self) -> None:
        self._left = []
        if self._job is not None:
            look.cancel_later(self.master, self._job)
            self._job = None

    def _again(self) -> None:
        if self._left and self._job is None:
            self._job = look.later(self.master, self._portion, 1)

    def _portion(self) -> None:
        self._job, began, news = None, time.monotonic(), False
        while self._left:
            name = self._left.pop(0)
            self.known[name] = self.is_fixed(name)
            news = news or self.known[name]
            if time.monotonic() - began > self.PORTION:
                break
        self._again()
        if news or not self._left or len(self._left) % 20 == 0:
            self.found()

    def is_fixed(self, family: str) -> bool:
        return bool(tkfont.Font(self.master, family=family, size=10).metrics("fixed"))


class _FontWindow(_Window):
    def __init__(self, master: tk.Misc, dialog: FontDialog) -> None:
        super().__init__(master, dialog.title or "Choose a font")
        start = self._start(dialog.initialfont)
        self.family, self.size = str(start["family"]), start["size"]
        self.given = self._given_name(dialog.initialfont)  # returned until the user chooses another family
        self.families = font_families(self)
        self.fixed = _FixedFonts(self, self.families, self._filter)
        self._drawing: str | None = None
        gap, row = self.px(12), self.px(fieldbox.ROW)
        room = self.winfo_screenheight() - self.px(400)  # what the other parts and the title bar need
        high = max(3, min(8, room // row)) * row
        for place, text in enumerate(("Family", "Style", "Size")):
            self.caption(self.top, text).grid(row=0, column=place, sticky="w", padx=(gap if place else 0, 0), pady=(0, self.px(6)))
        self.top.rowconfigure(2, weight=1)  # the lists take the height that the styles need beside them
        self.search = search.SearchBox(self.top, placeholder="Search fonts")
        self.search.grid(row=1, column=0, sticky="ew")
        self.list = _Panel(self.top, _FamilyList, self.px(280), high, empty_text="No font has this name")
        self.list.grid(row=2, column=0, sticky="nsew", pady=(self.px(8), 0))
        middle = ttk.Frame(self.top)
        middle.grid(row=1, column=1, rowspan=2, sticky="n", padx=(gap, 0))
        self.styles = _Panel(middle, _Choices, self.px(140), 4 * self.px(fieldbox.ROW), rows=STYLES)
        self.styles.pack()
        self.underline = toggles.Checkbox(middle, "Underline", checked=bool(start["underline"]))
        self.strikeout = toggles.Checkbox(middle, "Strikeout", checked=bool(start["overstrike"]))
        self.underline.pack(anchor="w", pady=(gap, 0))
        self.strikeout.pack(anchor="w", pady=(self.px(4), 0))
        self.size_field = _Field(self.top, "", _whole(1, LARGEST_SIZE), self._typed_size, self._show_size, width=6)
        self.size_field.grid(row=1, column=2, sticky="ew", padx=(gap, 0))
        self.fields.append(self.size_field)
        self.sizes = _Panel(self.top, _Choices, self.px(92), high, rows=[str(size) for size in SIZES])
        self.sizes.grid(row=2, column=2, sticky="nsew", padx=(gap, 0), pady=(self.px(8), 0))
        line = ttk.Frame(self.top)
        line.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(self.px(8), 0))
        self.monospace = toggles.Checkbox(line, "Monospace only")
        self.monospace.pack(side="left")
        self.status = self.caption(line, "")
        self.status.pack(side="right")
        self._build_sample(dialog.sample)
        self._wire(start)
        self.first_focus = self.search.entry

    def _build_sample(self, text: str) -> None:
        self.sample_text = text
        self.sheet = tk.Frame(self.top, height=self.px(88), borderwidth=0, highlightthickness=0)
        self.sheet.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(self.px(12), 0))
        self.sheet.pack_propagate(False)
        self.edge = fieldbox.Edge(self.sheet)
        self.sample = tk.Label(self.sheet, anchor="w", borderwidth=0, padx=0, pady=0)
        self.sample.pack(fill="both", expand=True, padx=self.px(12), pady=self.px(4))

    def _wire(self, start: dict[str, Any]) -> None:
        self.search.on_change = lambda _text: self._filter(pick=True)
        entry, rows = self.search.entry, self.list.rows
        for key, step in (("<Up>", lambda: -1), ("<Down>", lambda: 1), ("<Prior>", lambda: -rows._page()), ("<Next>", lambda: rows._page())):
            entry.bind(key, lambda _event, step=step: rows.step(step()) or "break")
        entry.bind("<Escape>", lambda _event: (self.search.clear() if self.search.value else self.cancel()) or "break")
        for key in ("<Return>", "<KP_Enter>"):
            entry.bind(key, lambda _event: self.accept() or "break")
        rows.on_move = lambda row: self._chose_family(rows._rows[row])
        rows.listen("<ButtonPress-1>", lambda event: self._chose_family(rows._rows[rows.row_at(event.y)]) if rows.row_at(event.y) >= 0 else None)
        self.sizes.rows.on_move = lambda row: self._chose_size(SIZES[row])
        self.styles.rows.on_move = lambda _row: self._draw_sample()
        for panel in (self.list, self.sizes, self.styles):
            panel.rows.listen("<Double-Button-1>", lambda event: self.accept() if event.widget.row_at(event.y) >= 0 else None)
        for box in (self.underline, self.strikeout):
            box.on_change = lambda _on: self._draw_sample()
        self.monospace.on_change = self._only_fixed
        style = STYLES.index({(False, False): "Regular", (True, False): "Bold", (False, True): "Italic", (True, True): "Bold italic"}[
            start["weight"] == "bold", start["slant"] == "italic"])
        self.styles.rows.chosen, self.styles.rows.current = [style], style
        self._show_size()
        self._filter()
        self._restyle()

    def _start(self, initial: Any) -> dict[str, Any]:
        """The parts of the initial font; the default font for one that Tk cannot read. The size is in points."""
        default = tkfont.nametofont("TkDefaultFont", self)
        try:
            actual: dict[str, Any] = dict((tkfont.Font(self, font=initial) if initial else default).actual())
        except tk.TclError:
            actual = dict(default.actual())
        size = int(actual["size"])
        if size < 0:  # pixels
            size = round(-size / float(self.tk.call("tk", "scaling")))
        return {**actual, "size": max(1, min(LARGEST_SIZE, size)) if size else 10}

    def _given_name(self, initial: Any) -> str:
        """The family that a description such as ``Helvetica 12 bold`` names. Tk may show another one in its place, but
        what the program saved must not change for that. Empty for a named font and for one that Tk cannot read."""
        try:
            if not initial or isinstance(initial, tkfont.Font) or str(initial) in tkfont.names(self):
                return ""
            tkfont.Font(self, font=initial)
            parts = [str(part) for part in (initial if isinstance(initial, (tuple, list)) else self.tk.splitlist(initial))]
        except tk.TclError:
            return ""
        if not parts[0].startswith("-"):
            return parts[0]
        return parts[parts.index("-family") + 1] if "-family" in parts else ""

    # -- the list of families -------------------------------------------------------------------------

    def _filter(self, pick: bool = False) -> None:
        """Show the families that match. ``pick`` goes to the first one when the chosen one is not among them."""
        if pick and self.search.value.strip():  # who searches chooses what is shown
            self.given = ""
        names = self.families
        if self.monospace.value:
            names = [name for name in names if self.fixed.known.get(name)]
        names = pickers.matches(names, self.search.value.strip()) if self.search.value.strip() else names
        rows = self.list.rows
        if names != rows._rows:
            rows.rows = names
            self.notice.configure(text="")
        if self.family in names:
            place = names.index(self.family)
        elif pick and names:
            place = 0
            self._chose_family(names[0])
        else:
            place = -1
        if place != rows.current or (place >= 0) != bool(rows.chosen):
            rows.chosen = [place] if place >= 0 else []
            rows.current = place
            if place >= 0 and rows.row_box(place) is None:
                rows.top = place - rows._page() // 2
        checked = len(self.families) - self.fixed.left
        self.status.configure(text=f"Checked {checked} of {len(self.families)} fonts" if self.fixed.left else f"{len(names)} fonts" if len(names) != 1 else "1 font")

    def _only_fixed(self, on: Any) -> None:
        self.fixed.start() if on else self.fixed.stop()
        self._filter()

    def _chose_family(self, family: str) -> None:
        self.family, self.given = family, ""
        self._draw_sample()

    # -- size, style and sample -----------------------------------------------------------------------

    def _chose_size(self, size: int) -> None:
        self.size = size
        self._show_size()

    def _typed_size(self, size: int) -> None:
        self.size = size
        self._mark_size()

    def _show_size(self) -> None:
        self.size_field.show(str(self.size))
        self._mark_size()

    def _mark_size(self) -> None:
        rows = self.sizes.rows
        place = SIZES.index(self.size) if self.size in SIZES else -1
        rows.chosen, rows.current = [place] if place >= 0 else [], place
        if place >= 0:
            rows.see(place)
        self._draw_sample()

    def value(self) -> tuple[Any, ...]:
        style = STYLES[max(0, self.styles.rows.current)].lower()
        flags = (("bold", "bold" in style), ("italic", "italic" in style), ("overstrike", self.strikeout.value), ("underline", self.underline.value))
        return (self.given or self.family, self.size, *(name for name, on in flags if on))

    def accept(self) -> None:
        if not self.list.rows._rows:
            self.notice.configure(text="Choose a font from the list.")
            self.search.entry.focus_set()
            return
        super().accept()

    def _draw_sample(self) -> None:
        """Soon, once: a held arrow key passes many fonts, and each has to be opened."""
        def draw() -> None:
            self._drawing = None
            text = self.sample_text
            if "emoji" in self.family.lower():
                text = "".join(letter for letter in text if not letter.isdigit())  # colour digits can end the program on X11
            self.sample.configure(font=self.value(), text=text)

        if self._drawing is None:
            self._drawing = look.later(self, draw, 40)

    def _restyle(self) -> None:
        super()._restyle()
        palette = look.colours(self)
        self.sheet.configure(background=palette["surface"])
        self.edge.paint(palette["surface"], palette["border"], look.px(self, 1))
        self.sample.configure(background=palette["surface"], foreground=palette["text"])


class FontDialog:
    """Ask for a font with ``execute()``: ``(family, size, *styles)``, or None when the user cancels.

    The size is in points and the styles are some of ``bold``, ``italic``, ``overstrike`` and ``underline``: what the ``font``
    option of a widget takes. ``initialfont`` is any font Tk can read, and its family comes back as it was given until the
    user chooses another; ``sample`` is the text shown in the chosen font."""

    def __init__(self, master: tk.Misc, title: str = "Choose a font", initialfont: Any = "", sample: str = SAMPLE) -> None:
        self.master, self.title, self.initialfont = master, str(title or ""), initialfont
        self.sample = str(sample).replace("\n", " ") or SAMPLE

    def execute(self) -> tuple[Any, ...] | None:
        return _FontWindow(self.master, self).ask()


__all__ = ["ColorDialog", "FontDialog", "can_read_screen", "font_families", "recent_colours", "split_opacity"]
