"""Preview and print documents. Standard library only; the pages come from ``print_layout`` and the files from ``pdf``.

    report = Document(title="Sales", footer="{page} / {pages}")
    report.heading("Sales").table(["Shop", "Units"], [["Cairo", 804], ["Giza", 400]])

    PrintPreview(root, report)                       # a window with the pages, zoom, page setup, Print and Save as PDF
    job = PrintDialog(root, report).execute()        # asks for the printer; a PrintJob, or None when cancelled
    print_document(report, printer="Office", copies=2, pages="1-3,5", duplex="long")     # without a window
    print_widget(chart)                              # a preview of a chart, a grid or another widget

On Linux and macOS the job goes to CUPS with the ``lp`` program and ``lpstat`` lists the printers. On Windows the file
is handed to the program that opens PDF files with the "print" verb: it always goes to the default printer, its choice of
two-sided printing cannot be changed, Windows does not report what became of it, and it needs a PDF program that knows
the verb. ``print_document`` blocks until the job is handed over, so call it from a worker thread or use the dialog,
which does. Every failure is a ``PrintError`` with a message for the person.

Keys in the preview: the arrows, Page Up, Page Down, Home and End scroll; Ctrl+Page Up and Ctrl+Page Down turn a page;
Ctrl with plus, minus, 0 (100 %), 1 (fit page) and 2 (fit width) zoom, and so does Ctrl with the wheel; Ctrl+P prints, Ctrl+S saves,
Ctrl+G goes to a page and Escape closes. In the narrow column of small pages the arrows go from page to page.
"""

from __future__ import annotations

import math
import os
import re
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from tkinter import filedialog, ttk
from tkinter import font as tkfont
from typing import Any

from . import chart as charts
from . import dialogs, fieldbox, imaging, look, navigation, overlay, paint, pdf, press
from .markdown import MarkdownView
from .print_layout import BoxOp, Document, ImageOp, Layout, Op, PathOp, TextOp, moved
from .richtext import RichTextEditor
from .slider import NumberStepper
from .tasks import BackgroundTask

DUPLEX = {"none": "one-sided", "long": "two-sided-long-edge", "short": "two-sided-short-edge"}
DUPLEX_TEXTS = {"none": "One-sided", "long": "Two-sided, turn on the long edge", "short": "Two-sided, turn on the short edge"}
ZOOMS = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0)
MIN_ZOOM, MAX_ZOOM = 0.1, 5.0
MAX_COPIES = 999
LIST_SECONDS, SEND_SECONDS = 15, 120
KEEP_FILES = 24 * 3600  # seconds a file stays for the program Windows prints with, which never says when it is done
LARGEST_SMOOTH = 1500  # pixels: a larger shape is drawn by Tk, with steps in its slanted edges
SMALLEST_TEXT = 4  # pixels: smaller text is shown as a grey bar
WINDOWS_LIMITS = "On Windows a document can only go to the default printer with its own settings"
Page = list[Op]


class PrintError(Exception):
    """The document could not be printed; the message is meant for the person."""


@dataclass(frozen=True)
class Printer:
    """A printer of this system. ``name`` is what ``print_document`` takes; an empty one is the default printer."""

    name: str
    status: str = ""
    default: bool = False


@dataclass(frozen=True)
class PrintJob:
    """A job the printing system has taken. ``id`` is its name there, empty when the system gives none."""

    printer: str
    id: str
    pages: int
    copies: int = 1


# -- the printing system -----------------------------------------------------------------------------------------


def _on_windows() -> bool:
    return sys.platform == "win32"


def _run(command: list[str], seconds: float, check: Callable[[], None] = lambda: None) -> subprocess.CompletedProcess[str]:
    """Run a program of CUPS. The arguments go to it as they are: no shell reads them. ``check`` is called while it runs; when
    that raises, the program is ended."""
    end = time.monotonic() + seconds
    try:
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                              errors="replace", env={**os.environ, "LC_ALL": "C"}) as process:
            try:
                while True:
                    try:
                        out, problems = process.communicate(timeout=max(0.0, min(0.1, end - time.monotonic())))
                        return subprocess.CompletedProcess(command, process.returncode, out, problems)
                    except subprocess.TimeoutExpired:
                        check()
                        if time.monotonic() >= end:
                            raise
            except BaseException:
                process.kill()
                raise
    except FileNotFoundError as error:
        raise PrintError(f"The program {command[0]!r} is missing. Install the CUPS client programs to print (package cups-client or cups).") from error
    except subprocess.TimeoutExpired as error:
        raise PrintError(f"The printing system did not answer within {seconds:g} seconds.") from error
    except (OSError, ValueError) as error:
        raise PrintError(f"The program {command[0]!r} cannot be started: {error}") from error


def list_printers() -> list[Printer]:
    """The printers of this system, the default one first. It asks a program, so do not call it on the Tk thread.

    On Windows the list has one entry that stands for the default printer."""
    if _on_windows():
        return [Printer("", "Default printer of Windows", True)]
    done = _run(["lpstat", "-p", "-d"], LIST_SECONDS)
    found: dict[str, str] = {}
    default = ""
    for line in done.stdout.splitlines():
        if match := re.match(r"printer (\S+) (?:is |now )?(.*)", line):
            state = match[2]
            found[match[1]] = "Disabled" if state.startswith("disabled") else "Printing" if state.startswith("printing") else "Ready"
        elif match := re.match(r"system default destination: (\S+)", line):
            default = match[1].partition("/")[0]
    # Printers on the network that nobody has set up yet are only in the other list; old versions of CUPS do not have it.
    more = _run(["lpstat", "-e"], LIST_SECONDS)
    if more.returncode == 0:
        for name in more.stdout.split():
            found.setdefault(name, "Ready")
    if not found and done.returncode and "no destinations" not in done.stderr.lower():
        raise PrintError(f"The printers cannot be listed: {_reason(done)}")
    return [Printer(name, state, name == default) for name, state in sorted(found.items(), key=lambda item: (item[0] != default, item[0].lower()))]


def _reason(done: subprocess.CompletedProcess[str]) -> str:
    text = " ".join((done.stderr or done.stdout).split())
    return re.sub(r"^(lp|lpstat): (Error - )?", "", text) or f"the program ended with code {done.returncode}"


def parse_pages(text: str, count: int) -> list[int]:
    """The pages of ``"1-3,5"`` in a document of ``count`` pages, in the order given. ``"4-"`` goes to the last page,
    ``"-3"`` starts at the first, and an empty text means all of them."""
    if not str(text).strip():
        return list(range(1, count + 1))
    found: list[int] = []
    for part in str(text).split(","):
        match = re.fullmatch(r"\s*(\d{1,9})?\s*(-)?\s*(\d{1,9})?\s*", part, re.ASCII)
        if not match or not (match[1] or match[3]) or (match[1] and match[3] and not match[2]):
            raise ValueError(f"pages must look like 1-3,5 and not {text!r}")
        first = int(match[1] or 1)
        last = int(match[3] or count) if match[2] else first
        if not 1 <= first <= count or not 1 <= last <= count:
            raise ValueError(f"pages {part.strip()!r} is outside the document, which has {count} page{'s' if count != 1 else ''}")
        if last < first:
            raise ValueError(f"pages {part.strip()!r} runs backwards")
        found.extend(page for page in range(first, last + 1))
    return list(dict.fromkeys(found))


def _duplex(duplex: str | bool | None) -> str:
    way = {None: "none", False: "none", True: "long"}.get(duplex, duplex)  # type: ignore[arg-type]
    if way not in DUPLEX:
        raise ValueError(f"duplex must be one of {', '.join(DUPLEX)}, not {duplex!r}")
    return str(way)


def print_document(document: Document, printer: str | None = None, copies: int = 1, pages: str = "", duplex: str | bool | None = "none") -> PrintJob:
    """Send a document to a printer, the default one without a name, and return when the job has been taken.

    ``pages`` picks pages (see ``parse_pages``). ``duplex`` is ``none``, ``long`` or ``short``, the edge the paper is turned on; True
    is ``long``. Raises ``PrintError`` when there is no printer, a program is missing or the system refuses the job."""
    return _send(document.layout(), document.paper, printer or "", copies, pages, duplex)


def _send(layout: Layout, paper: Any, printer: str, copies: int, pages: str, duplex: str | bool | None, check: Callable[[], None] = lambda: None) -> PrintJob:
    if isinstance(copies, bool) or not isinstance(copies, int) or not 1 <= copies <= MAX_COPIES:
        raise ValueError(f"copies must be a whole number from 1 to {MAX_COPIES}, not {copies!r}")
    if printer and (printer[0] == "-" or re.search(r"[\s/#\x00-\x1f]", printer)):
        raise ValueError(f"printer must be the name of a printer, not {printer!r}")
    chosen, way = parse_pages(pages, len(layout.pages)), _duplex(duplex)
    if _on_windows():
        if printer or way != "none":
            raise PrintError(f"{WINDOWS_LIMITS}. Choose the printer and two-sided printing in the settings of Windows, or save the document as a PDF.")
        data = layout.to_pdf(chosen, copies)  # the verb knows no number of copies: they are in the file
        check()
        _start_windows(data)
        return PrintJob("", "", len(chosen), copies)
    data = layout.to_pdf(chosen)
    check()
    handle, path = tempfile.mkstemp(prefix="tkraft-print-", suffix=".pdf")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        title = re.sub(r"[\x00-\x1f\x7f]+", " ", layout.title).strip()[:120] or "Document"
        media = str(paper) if isinstance(paper, str) else "Custom.{:.0f}x{:.0f}".format(*sorted((layout.width, layout.height)))
        command = ["lp", *(["-d", printer] if printer else []), "-n", str(copies), "-t", title, "-o", f"media={media}", "-o", f"sides={DUPLEX[way]}", path]
        done = _run(command, SEND_SECONDS, check)
    except OSError as error:
        raise PrintError(f"The file for the printer cannot be written: {error.strerror or error}") from error
    finally:
        os.unlink(path)  # lp has copied it to the queue
    if done.returncode:
        reason = _reason(done)
        if "no default destination" in reason.lower():
            raise PrintError("There is no default printer. Set one up in the settings of the system, or choose a printer.")
        raise PrintError(f"The printer {printer or 'of the system'} did not take the job: {reason}")
    job = re.search(r"request id is (\S+)", done.stdout)
    name = job[1] if job else ""
    return PrintJob(printer or name.rpartition("-")[0], name, len(chosen), copies)


def _start_windows(data: bytes) -> None:
    folder = os.path.join(tempfile.gettempdir(), "tkraft-print")
    try:
        os.makedirs(folder, exist_ok=True)
        for old in os.scandir(folder):
            if old.is_file() and time.time() - old.stat().st_mtime > KEEP_FILES:
                os.unlink(old.path)
        handle, path = tempfile.mkstemp(dir=folder, suffix=".pdf")
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
    except OSError as error:
        raise PrintError(f"The file for the printer cannot be written: {error.strerror or error}") from error
    try:
        os.startfile(path, "print")  # type: ignore[attr-defined]
    except OSError as error:
        raise PrintError("Windows cannot print the PDF: no installed program offers to print PDF files. Install one, or save the document as a PDF "
                         f"and print it from the program that shows it. ({error.strerror or error})") from error


# -- drawing a page on a canvas ----------------------------------------------------------------------------------

_SCREEN_FONTS = {  # the fonts with the shapes and widths of the standard ones, the best first
    "Helvetica": ("Nimbus Sans", "Helvetica", "Liberation Sans", "Arial"), "Times": ("Nimbus Roman", "Times New Roman", "Liberation Serif", "Times"),
    "Courier": ("Nimbus Mono PS", "Courier New", "Liberation Mono", "Courier"), "Symbol": ("Standard Symbols PS", "DejaVu Sans", "Segoe UI Symbol", "Arial Unicode MS"),
    "ZapfDingbats": ("D050000L", "DejaVu Sans", "Segoe UI Symbol", "Zapf Dingbats"),
}


class _Picture(imaging.Source):
    """A picture of a document, whose bytes are in memory."""

    def __init__(self, master: tk.Misc, data: bytes) -> None:
        self.data = data
        super().__init__(master, "")

    def _load(self) -> None:
        try:  # Pillow scales to any size; without it Tk shows PNG at the nearest whole ratio
            import io

            self._pil = imaging.pillow().open(io.BytesIO(self.data))
            from PIL import ImageOps

            self._pil = ImageOps.exif_transpose(self._pil)  # upright, as on paper
            self._pil.load()
            self.width, self.height = self._pil.size
        except imaging.MissingPillow:
            self._pil = None
            try:
                self._photo = tk.PhotoImage(master=self.master, data=self.data)
            except tk.TclError as error:
                raise imaging.ImagingError("This picture can be printed, but only shown when the Pillow package is installed.") from error
            self.width, self.height = self._photo.width(), self._photo.height()
        except (OSError, ValueError) as error:
            raise imaging.ImagingError(f"The picture cannot be shown: {error}") from error

    def at(self, width: int, height: int) -> tk.PhotoImage:
        """The picture at a size in pixels. The shared cache of ``imaging`` is not used: pages are large."""
        plan, box = imaging.Plan(width, height, 0, 0), (width, height)
        return self._draw_pillow(plan, box) if self._pil is not None else self._draw_tk(plan, box)


class Painter:
    """Draws recorded pages on a canvas. It keeps the fonts, and the pictures of the pages that show."""

    def __init__(self, canvas: tk.Canvas) -> None:
        self.canvas = canvas
        self._families: dict[str, str] = {}
        self._fonts: dict[tuple[str, int, bool, bool], tkfont.Font] = {}
        self._sources: dict[int, tuple[pdf.Image, _Picture | str]] = {}
        self._held: dict[str, list[tk.PhotoImage]] = {}  # by the tag of a page

    def forget(self, tag: str) -> None:
        """Take a page off the canvas."""
        self.canvas.delete(tag)
        self._held.pop(tag, None)

    def _family(self, font: pdf.Font) -> str:
        if font.embedded:
            return font.family
        if font.family not in self._families:
            there = {name.lower() for name in tkfont.families(self.canvas)}
            names = _SCREEN_FONTS[font.family]
            self._families[font.family] = next((name for name in names if name.lower() in there), names[-1])
        return self._families[font.family]

    def _font(self, font: pdf.Font, pixels: int) -> tkfont.Font:
        key = (self._family(font), pixels, font.bold, font.italic)
        if key not in self._fonts:
            self._fonts[key] = tkfont.Font(root=self.canvas, family=key[0], size=-pixels, weight="bold" if font.bold else "normal",
                                           slant="italic" if font.italic else "roman")
        return self._fonts[key]

    def draw(self, ops: Iterable[Op], x: float, y: float, scale: float, tag: str) -> None:
        """Draw operations with the corner of their page at ``x``, ``y`` and ``scale`` pixels to a point."""
        for op in ops:
            if isinstance(op, TextOp):
                self._text(op, x, y, scale, tag)
            elif isinstance(op, BoxOp):
                self._box(op, x, y, scale, tag)
            elif isinstance(op, PathOp):
                self._path(op, x, y, scale, tag)
            elif isinstance(op, ImageOp):
                self._image(op, x, y, scale, tag)

    def _path(self, op: PathOp, x: float, y: float, scale: float, tag: str) -> None:
        if len(op.points) < 2 or not (op.fill and op.closed or op.outline):
            return
        points, line = [(x + px * scale, y + py * scale) for px, py in op.points], max(1.0, op.line * scale) if op.outline else 0.0
        across, down = [point[0] for point in points], [point[1] for point in points]
        straight = min(max(across) - min(across), max(down) - min(down)) < 0.01
        edge = math.ceil(line) + 1
        left, top = math.floor(min(across)) - edge, math.floor(min(down)) - edge
        wide, high = math.ceil(max(across)) + edge - left, math.ceil(max(down)) + edge - top
        if straight or max(wide, high) > LARGEST_SMOOTH:
            flat = [value for point in points for value in point]
            if op.closed:
                self.canvas.create_polygon(flat, fill=op.fill, outline=op.outline, width=line, joinstyle="round", tags=tag)
            elif op.outline:
                self.canvas.create_line(flat, fill=op.outline, width=line, joinstyle="round", capstyle="round", tags=tag)
            return
        inside = [(px - left, py - top) for px, py in points]
        picture = paint.polygon(self.canvas, wide, high, inside, op.fill, op.outline, line) if op.closed else paint.strokes(
            self.canvas, wide, high, [(inside, line, op.outline)])
        self._held.setdefault(tag, []).append(picture)
        self.canvas.create_image(left, top, image=picture, anchor="nw", tags=tag)

    def _text(self, op: TextOp, x: float, y: float, scale: float, tag: str) -> None:
        pixels = round(op.size * scale)
        across, turn = x + op.x * scale, math.radians(op.angle)
        base, cos, sin = y + op.y * scale, math.cos(turn), math.sin(turn)
        if pixels < SMALLEST_TEXT:
            ink = look.blend(self.canvas, op.colour, "#ffffff", 0.55)
            reach = op.width * scale
            self.canvas.create_line(across, base - pixels * 0.35, across + reach * cos, base - pixels * 0.35 - reach * sin, fill=ink,
                                    width=max(1, round(pixels * 0.5)), tags=tag)
            return
        font = self._font(op.font, pixels)
        rise = font.metrics("ascent")
        # Screen fonts are a little wider or narrower at a whole number of pixels. Each word starts where it does on paper.
        for word in re.finditer(r"[^ ]+", op.text):
            along = op.font.width(op.text[:word.start()], op.size) * scale
            left, top = across + along * cos - rise * sin, base - along * sin - rise * cos
            if op.angle:
                self.canvas.create_text(left, top, text=word.group(), anchor="nw", font=font, fill=op.colour, angle=op.angle, tags=tag)
            else:
                self.canvas.create_text(left, round(top), text=word.group(), anchor="nw", font=font, fill=op.colour, tags=tag)

    def _box(self, op: BoxOp, x: float, y: float, scale: float, tag: str) -> None:
        left, top = round(x + op.x * scale), round(y + op.y * scale)
        right, bottom = max(left + 1, round(x + (op.x + op.width) * scale)), max(top + 1, round(y + (op.y + op.height) * scale))
        radius, line = round(op.radius * scale), max(1, round(op.line * scale)) if op.outline else 0
        if radius < 2 or min(right - left, bottom - top) < 2 * (radius + line + 1):
            if op.outline:
                self.canvas.create_rectangle(left, top, right - 1, bottom - 1, fill=op.fill, outline=op.outline, width=line, tags=tag)
            elif op.fill:
                self.canvas.create_rectangle(left, top, right, bottom, fill=op.fill, width=0, tags=tag)
            return
        # Four small pictures for the corners: one picture of a page-wide box would take megabytes.
        part, pictures = paint.corners(self.canvas, radius, op.fill, op.outline, line)
        self._held.setdefault(tag, []).extend(pictures)
        for picture, (px, py) in zip(pictures, ((left, top), (right - part, top), (left, bottom - part), (right - part, bottom - part))):
            self.canvas.create_image(px, py, image=picture, anchor="nw", tags=tag)

        def fill(x1: int, y1: int, x2: int, y2: int, colour: str) -> None:
            if colour and x2 > x1 and y2 > y1:
                self.canvas.create_rectangle(x1, y1, x2, y2, fill=colour, width=0, tags=tag)

        fill(left + part, top, right - part, bottom, op.fill)
        fill(left, top + part, left + part, bottom - part, op.fill)
        fill(right - part, top + part, right, bottom - part, op.fill)
        if line:
            fill(left + part, top, right - part, top + line, op.outline)
            fill(left + part, bottom - line, right - part, bottom, op.outline)
            fill(left, top + part, left + line, bottom - part, op.outline)
            fill(right - line, top + part, right, bottom - part, op.outline)

    def _image(self, op: ImageOp, x: float, y: float, scale: float, tag: str) -> None:
        kept = self._sources.get(id(op.image))
        if kept is None:
            try:
                source: _Picture | str = _Picture(self.canvas, op.image.data)
            except imaging.ImagingError as error:
                source = str(error)
            kept = self._sources[id(op.image)] = op.image, source  # with the picture, so that its id stays its own
        left, top = round(x + op.x * scale), round(y + op.y * scale)
        wide, high = max(1, round(op.width * scale)), max(1, round(op.height * scale))
        if isinstance(kept[1], str):
            self.canvas.create_rectangle(left, top, left + wide - 1, top + high - 1, fill="#f3f5f7", outline="#d1d9e0", tags=tag)
            if high > 30 and wide > 80:
                self.canvas.create_text(left + wide / 2, top + high / 2, text=kept[1], width=wide - 12, justify="center", fill="#59636e",
                                        font=look.font(self.canvas, factor=0.85), tags=tag)
            return
        picture = kept[1].at(wide, high)
        self._held.setdefault(tag, []).append(picture)
        self.canvas.create_image(left, top, image=picture, anchor="nw", tags=tag)


# -- the pages in a column ---------------------------------------------------------------------------------------


class _Pages(tk.Canvas):
    """Pages under each other. Only those that can be seen are on the canvas."""

    def __init__(self, master: tk.Misc, numbered: bool = False) -> None:
        super().__init__(master, borderwidth=0, highlightthickness=look.px(master, 2), takefocus=1, yscrollincrement=1, xscrollincrement=1)
        self.numbered = numbered
        self.painter = Painter(self)
        self.layout: Layout | None = None
        self.scale_now, self.current = 1.0, 0
        self.drawn: set[int] = set()
        self.moved: Callable[[], None] = lambda: None  # called after the view has moved
        self.bar: ttk.Scrollbar | None = None
        self._job: str | None = None
        self.configure(yscrollcommand=self._scrolled)

    # -- where the pages are: worked out, never searched -----------------------------------------------------------

    @property
    def pad(self) -> int:
        return look.px(self, 12 if self.numbered else 24)

    @property
    def gap(self) -> int:
        return look.px(self, 34 if self.numbered else 20)

    @property
    def page_size(self) -> tuple[int, int]:
        assert self.layout is not None
        return max(1, round(self.layout.width * self.scale_now)), max(1, round(self.layout.height * self.scale_now))

    def left(self) -> int:
        return max(self.pad, (self._room()[0] - self.page_size[0]) // 2)

    def top(self, index: int) -> int:
        return self.pad + index * (self.page_size[1] + self.gap)

    def _room(self) -> tuple[int, int]:
        edge = 2 * int(str(self.cget("highlightthickness")))
        return max(1, self.winfo_width() - edge), max(1, self.winfo_height() - edge)

    def seen(self) -> range:
        """The pages that are in view."""
        if self.layout is None or self.winfo_width() < 4:
            return range(0)
        step, above, count = self.page_size[1] + self.gap, self.canvasy(0), len(self.layout.pages)
        first = max(0, int((above - self.pad - look.px(self, 8)) // step))
        return range(min(first, count), min(count, int((above + self.winfo_height() - self.pad + look.px(self, 8)) // step) + 1))

    def page_at(self, y: float) -> int:
        """The page at a height of the column, or the nearest."""
        assert self.layout is not None
        return max(0, min(len(self.layout.pages) - 1, int((y - self.pad + self.gap / 2) // (self.page_size[1] + self.gap))))

    # -- showing -----------------------------------------------------------------------------------------------------

    def show(self, layout: Layout | None, scale: float) -> None:
        """Show these pages at a scale (pixels to a point)."""
        self.layout, self.scale_now = layout, scale
        self.clear()
        if layout is None:
            self.configure(scrollregion=(0, 0, 1, 1))
            return
        wide, _high = self.page_size
        room = self._room()
        total = 2 * self.pad + len(layout.pages) * (self.page_size[1] + self.gap) - self.gap + (look.px(self, 22) if self.numbered else 0)
        self.configure(scrollregion=(0, 0, max(room[0], wide + 2 * self.pad), max(room[1], total)))
        self.refresh()

    def clear(self) -> None:
        for index in self.drawn:
            self.painter.forget(f"page{index}")
        self.drawn = set()
        self.delete("mark")

    def _scrolled(self, first: str, last: str) -> None:
        if self.bar is not None:
            self.bar.set(first, last)
        if self._job is None:
            self._job = look.later(self, self.refresh)

    def refresh(self) -> None:
        """Draw the pages that came into view and drop those that left it."""
        if self._job is not None:
            look.cancel_later(self, self._job)
            self._job = None
        wanted = set(self.seen())
        for index in self.drawn - wanted:
            self.painter.forget(f"page{index}")
        for index in sorted(wanted - self.drawn):
            self._draw_page(index)
        self.drawn = wanted
        self.moved()

    def _draw_page(self, index: int) -> None:
        assert self.layout is not None
        colours, tag = look.colours(self), f"page{index}"
        (wide, high), x, y = self.page_size, self.left(), self.top(index)
        dark = overlay.is_dark(self, str(self.cget("background")))
        reach = look.px(self, 3 if self.numbered else 6)
        if paint.shape_of(self).classic:  # a dark line around the page and a plain shadow at two sides, no soft one
            ink, step = colours["text"], look.px(self, 1)
            self.create_rectangle(x + 2 * step, y + 2 * step, x + wide + 3 * step, y + high + 3 * step, fill=colours["border"], width=0, tags=tag)
            self.create_rectangle(x - step, y - step, x + wide + step, y + high + step, fill=ink, width=0, tags=tag)
            reach = 0
        for step in range(reach, 0, -1):  # the shadow: rectangles that get darker towards the page
            shade = look.blend(self, str(self.cget("background")), "#000000", (0.45 if dark else 0.16) * (1 - step / (reach + 1)) ** 2)
            self.create_rectangle(x - step, y - step + reach // 3, x + wide + step, y + high + step + reach // 3, fill=shade, width=0, tags=tag)
        self.create_rectangle(x, y, x + wide, y + high, fill="#ffffff", width=0, tags=(tag, "paper"))
        self.painter.draw(self.layout.pages[index], x, y, self.scale_now, tag)
        if self.numbered:
            on = index == self.current
            if on:
                line = look.px(self, 2)
                self.create_rectangle(x - line, y - line, x + wide + line - 1, y + high + line - 1, outline=colours["accent"], width=line, tags=tag)
            self.create_text(x + wide / 2, y + high + look.px(self, 15), text=str(index + 1), fill=colours["accent" if on else "text_muted"],
                             font=look.font(self, factor=0.9, weight="bold" if on else "normal"), tags=(tag, "number"))

    def mark(self, index: int) -> None:
        """Make a page the current one of the narrow column and bring it into view."""
        before, self.current = self.current, index
        for page in {before, index} & self.drawn:
            self.painter.forget(f"page{page}")
            self.drawn.discard(page)
        if self.layout is None:
            return
        top, bottom, above, high = self.top(index) - self.pad, self.top(index) + self.page_size[1] + self.gap, self.canvasy(0), self.winfo_height()
        if top < above:
            self.go(top)
        elif bottom > above + high:
            self.go(bottom - high)
        self.refresh()

    def go(self, y: float) -> None:
        """Scroll so that ``y`` is at the top."""
        region = [float(part) for part in str(self.cget("scrollregion")).split()]
        self.yview_moveto(max(0.0, y) / max(1.0, region[3]))

    def restyle(self) -> None:
        colours = look.colours(self)
        back = colours["surface"] if self.numbered else look.blend(self, colours["surface_alt"], colours["text"], 0.07)
        self.configure(background=back, highlightbackground=back, highlightcolor=colours["accent"])
        self.clear()
        self.refresh()


# -- the preview -------------------------------------------------------------------------------------------------


class PrintPreview(tk.Toplevel):
    """A window that shows a document as it will be printed, with page setup, Print and Save as PDF.

    ``page`` is the number of the page in view and ``zoom`` is ``"width"``, ``"page"`` or a factor (1 is the size on paper); both can be
    set. ``refresh()`` shows the document again after the program changed it. Pages are laid out in a worker thread."""

    def __init__(self, master: tk.Misc, document: Document, title: str = "", zoom: str | float = "width", thumbnails: bool = True) -> None:
        if not isinstance(document, Document):
            raise ValueError(f"document must be a Document, not {document!r}")
        self._zoom: str | float = self._check_zoom(zoom)
        super().__init__(master)
        self.withdraw()
        self.document = document
        self.title(title or (f"{document.title} (print preview)" if document.title else "Print preview"))
        self.layout: Layout | None = None
        self._page = 0
        self._again = False
        self._fit_job: str | None = None
        self._note = ""
        theme = look.theme_of(self)
        if theme is not None:
            theme.bind(self, background="window")
        self.task = BackgroundTask(self, "layout", when_started_again="restart")
        self.task.work = lambda run: document.layout(run.check)
        self.task.done, self.task.error = self._laid_out, self._failed
        self.saving = BackgroundTask(self, "save")
        self.saving.done, self.saving.error = self._saved, self._save_failed
        self._build(thumbnails)
        self._bind_keys()
        look.follow(self, self._restyle)
        self._restyle()
        self._place()
        self.refresh()

    def _build(self, thumbnails: bool) -> None:
        px = lambda value: look.px(self, value)  # noqa: E731
        self.rowconfigure(2, weight=1)
        self.columnconfigure(2, weight=1)
        bar = self.toolbar = navigation.Toolbar(self)
        bar.grid(row=0, column=0, columnspan=4, sticky="ew", padx=px(6), pady=px(2))
        self.side_button = bar.add_toggle("menu", command=self._show_side, value=thumbnails, tooltip="Small pages")
        bar.add_separator()
        self.back_button = bar.add_button("chevron_left", command=lambda: self._turn(-1), tooltip="Previous page (Ctrl+Page Up)")
        self._page_text = tk.StringVar(self)
        self.page_box = ttk.Entry(bar, textvariable=self._page_text, width=5, justify="center")
        bar.add_widget(self.page_box)
        self.count_label = ttk.Label(bar, text="")
        bar.add_widget(self.count_label)
        self.next_button = bar.add_button("chevron_right", command=lambda: self._turn(1), tooltip="Next page (Ctrl+Page Down)")
        bar.add_separator()
        self.out_button = bar.add_button("minus", command=lambda: self.zoom_by(-1), tooltip="Smaller (Ctrl+minus)")
        self._zoom_text = tk.StringVar(self)
        self.zoom_box = ttk.Combobox(bar, textvariable=self._zoom_text, width=9, state="readonly", values=["Fit width", "Fit page", *(f"{zoom:.0%}" for zoom in ZOOMS)])
        bar.add_widget(self.zoom_box)
        self.in_button = bar.add_button("plus", command=lambda: self.zoom_by(1), tooltip="Larger (Ctrl+plus)")
        bar.add_spacer()
        self.print_button = press.Button(bar, "Print", self.print, kind="accent", icon="print")
        self.setup_button = bar.add_button("settings", "Page setup", self.page_setup)
        self.save_button = bar.add_button("save", "Save as PDF", lambda: self.save())
        bar.add_widget(self.print_button)

        self._rules = [tk.Frame(self, height=px(1), borderwidth=0), tk.Frame(self, width=px(1), borderwidth=0), tk.Frame(self, height=px(1), borderwidth=0)]
        self._rules[0].grid(row=1, column=0, columnspan=4, sticky="ew")
        self.side = tk.Frame(self, borderwidth=0)
        self.side.rowconfigure(0, weight=1)
        self.small = _Pages(self.side, numbered=True)
        self.small.configure(width=px(136))
        self.small.grid(row=0, column=0, sticky="ns")
        self.small.bar = ttk.Scrollbar(self.side, orient="vertical", command=self.small.yview)
        self.small.bar.grid(row=0, column=1, sticky="ns")
        self.pages = _Pages(self)
        self.pages.grid(row=2, column=2, sticky="nsew")
        self.pages.bar = self.bar = ttk.Scrollbar(self, orient="vertical", command=self.pages.yview)
        self.bar.grid(row=2, column=3, sticky="ns")
        self.across = ttk.Scrollbar(self, orient="horizontal", command=self.pages.xview)
        self.across.grid(row=3, column=2, sticky="ew")
        self.pages.configure(xscrollcommand=look.hide_when_not_needed(self.across))
        self._rules[2].grid(row=4, column=0, columnspan=4, sticky="ew")
        self.status = tk.Label(self, anchor="w", borderwidth=0, padx=px(14), pady=px(6))
        self.status.grid(row=5, column=0, columnspan=4, sticky="ew")
        self.pages.moved = self._view_moved
        self._show_side(thumbnails)

    def _place(self) -> None:
        wide, high = min(look.px(self, 980), self.winfo_screenwidth() - 40), min(look.px(self, 760), self.winfo_screenheight() - 80)
        owner = self.master.winfo_toplevel()
        x, y = (self.winfo_screenwidth() - wide) // 2, (self.winfo_screenheight() - high) // 3
        if owner.winfo_viewable():
            x, y = owner.winfo_rootx() + (owner.winfo_width() - wide) // 2, owner.winfo_rooty() + (owner.winfo_height() - high) // 3
            x, y = max(0, min(x, self.winfo_screenwidth() - wide)), max(0, min(y, self.winfo_screenheight() - high))
        self.geometry(f"{wide}x{high}+{x}+{y}")
        self.minsize(look.px(self, 420), look.px(self, 320))
        self.deiconify()
        self.pages.focus_set()

    def _bind_keys(self) -> None:
        pages, small = self.pages, self.small
        for keys, action in ((("<Up>", "<KP_Up>"), lambda: self._scroll(-0.1)), (("<Down>", "<KP_Down>"), lambda: self._scroll(0.1)),
                             (("<Prior>",), lambda: self._scroll(-0.9)), (("<Next>", "<space>"), lambda: self._scroll(0.9)),
                             (("<Home>",), lambda: self._show_page(0)), (("<End>",), lambda: self._show_page(10 ** 9, end=True)),
                             (("<Left>",), lambda: pages.xview_scroll(-look.px(self, 40), "units")),
                             (("<Right>",), lambda: pages.xview_scroll(look.px(self, 40), "units"))):
            for key in keys:
                pages.bind(key, lambda _event, action=action: action() or "break")
        for key, step in (("<Up>", -1), ("<Down>", 1), ("<Prior>", -5), ("<Next>", 5), ("<Home>", -10 ** 9), ("<End>", 10 ** 9)):
            small.bind(key, lambda _event, step=step: self._turn(step) or "break")
        for key, action in (("<Control-Prior>", lambda: self._turn(-1)), ("<Control-Next>", lambda: self._turn(1)),
                            ("<Control-plus>", lambda: self.zoom_by(1)), ("<Control-equal>", lambda: self.zoom_by(1)), ("<Control-KP_Add>", lambda: self.zoom_by(1)),
                            ("<Control-minus>", lambda: self.zoom_by(-1)), ("<Control-KP_Subtract>", lambda: self.zoom_by(-1)),
                            ("<Control-Key-0>", lambda: self._set_zoom(1.0)), ("<Control-Key-1>", lambda: self._set_zoom("page")),
                            ("<Control-Key-2>", lambda: self._set_zoom("width")), ("<Control-p>", self.print), ("<Control-s>", lambda: self.save()),
                            ("<Control-g>", self._ask_page), ("<Escape>", self.destroy)):
            self.bind(key, lambda event, action=action: action() if event.widget.winfo_toplevel() is self else None)
        for key in ("<Control-Prior>", "<Control-Next>"):  # before the keys of the canvas itself
            for widget in (pages, small):
                widget.bind(key, lambda _event, step=-1 if "Prior" in key else 1: self._turn(step) or "break")
        pages.bind("<Button-1>", lambda _event: pages.focus_set())
        small.bind("<Button-1>", self._small_clicked)
        for widget in (pages, small):
            for key in navigation.WHEEL:
                widget.bind(key, lambda event, widget=widget: self._wheel(event, widget))
            for key in ("<Shift-MouseWheel>", "<Shift-Button-4>", "<Shift-Button-5>"):
                widget.bind(key, lambda event, widget=widget: widget.xview_scroll(navigation._wheel_step(event) * look.px(self, 60), "units") or "break")
        for key in ("<Control-MouseWheel>", "<Control-Button-4>", "<Control-Button-5>"):
            pages.bind(key, self._wheel_zoom)
        pages.bind("<Configure>", lambda _event: self._fit_soon())
        for change in ("<Configure>", "<Map>"):
            small.bind(change, lambda _event: self._show_small())
        self.page_box.bind("<Return>", lambda _event: self._typed_page())
        self.page_box.bind("<KP_Enter>", lambda _event: self._typed_page())
        self.page_box.bind("<Escape>", lambda _event: (self._update_bar(), pages.focus_set(), "break")[-1])
        self.page_box.bind("<FocusIn>", lambda _event: self.page_box.selection_range(0, "end"))
        self.page_box.bind("<FocusOut>", lambda _event: self._update_bar())
        self.zoom_box.bind("<<ComboboxSelected>>", lambda _event: self._picked_zoom())

    def _restyle(self) -> None:
        colours = look.colours(self)
        self.configure(background=colours["window"])
        for rule in self._rules:
            rule.configure(background=colours["border"])
        self.side.configure(background=colours["surface"])
        self.status.configure(background=colours["window"], foreground=colours["text_muted"], font=look.font(self, factor=0.92))
        for pages, bars in ((self.pages, (self.bar, self.across)), (self.small, (self.small.bar,))):
            pages.restyle()
            for bar in bars:
                assert bar is not None
                fieldbox.paint_bar(bar, str(pages.cget("background")))
        if self.layout is None:
            self._say(self._note)

    # -- the pages -------------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        """Lay the document out again and show it."""
        if self.layout is None:
            self._say("Preparing the pages\u2026")
        self.status.configure(text="Preparing the pages\u2026")
        for button in (self.save_button, self.print_button):
            button.set_enabled(False)
        self.task.start()

    def _say(self, text: str) -> None:
        """A message in the middle of the empty pages."""
        self._note = text
        self.pages.delete("note")
        if text:
            self.pages.create_text(self.pages.winfo_width() / 2, self.pages.winfo_height() / 2, text=text, tags="note", width=look.px(self, 420), justify="center",
                                   fill=look.colours(self)["text_muted"], font=look.font(self, factor=1.1))

    def _laid_out(self, _run: Any, layout: Layout) -> None:
        self.layout = layout
        self._say("")
        self._page = min(self._page, len(layout.pages) - 1)
        for button in (self.save_button, self.print_button):
            button.set_enabled(True)
        self._fit(keep=False)
        self._show_small()
        self._show_page(self._page)
        self._update_bar()

    def _failed(self, _run: Any, error: BaseException) -> None:
        self.layout = None
        self.pages.show(None, 1)
        self.small.show(None, 1)
        self._say(f"The document cannot be shown.\n{error}")
        self.status.configure(text="")

    @staticmethod
    def _check_zoom(zoom: Any) -> str | float:
        if zoom in ("width", "page"):
            return zoom
        if isinstance(zoom, bool) or not isinstance(zoom, int | float) or not MIN_ZOOM <= zoom <= MAX_ZOOM:
            raise ValueError(f"zoom must be width, page or a number from {MIN_ZOOM} to {MAX_ZOOM}, not {zoom!r}")
        return float(zoom)

    def _unit(self) -> float:
        """Pixels to a point at 100 %."""
        return 96 / 72 * look.px(self, 100) / 100

    @property
    def factor(self) -> float:
        """The zoom as a number, also while it follows the window."""
        return self.pages.scale_now / self._unit()

    def _scale(self) -> float:
        assert self.layout is not None
        if not isinstance(self._zoom, str):
            return self._zoom * self._unit()
        wide, high = self.pages._room()
        across = (wide - 2 * self.pages.pad) / self.layout.width
        scale = across if self._zoom == "width" else min(across, (high - 2 * self.pages.pad) / self.layout.height)
        scale = max(MIN_ZOOM * self._unit(), min(scale, MAX_ZOOM * self._unit()))
        # Tk has letters of whole pixels only. A page that is a little smaller, with its text at such a size, looks right.
        pixels = math.floor(scale * self.document.size)
        return pixels / self.document.size if pixels >= 9 else scale

    def _fit_soon(self) -> None:
        if self._fit_job is None:
            self._fit_job = look.later(self, self._fit)

    def _fit(self, keep: bool = True, at: tuple[int, int] = (0, 0)) -> None:
        """Show the pages at the zoom. The point ``at`` of the view stays where it is."""
        self._fit_job = None
        if self.layout is None:
            self._say(self._note)
            return
        pages, scale = self.pages, self._scale()
        if keep and pages.layout is self.layout:
            index = pages.page_at(pages.canvasy(at[1]))
            down, before = pages.canvasy(at[1]) - pages.top(index), pages.page_size[1]
            along = (pages.canvasx(at[0]) - pages.left()) / pages.page_size[0]
            pages.show(self.layout, scale)
            if down > 0:  # below the top of the page, not in the gap above it
                down *= pages.page_size[1] / before
            pages.go(pages.top(index) + down - at[1])
            region = float(str(pages.cget("scrollregion")).split()[2])
            pages.xview_moveto(max(0.0, pages.left() + along * pages.page_size[0] - at[0]) / region)
            pages.refresh()
        else:
            pages.show(self.layout, scale)
        self._update_bar()

    def _show_small(self) -> None:
        if self.layout is not None and self.small.winfo_ismapped():
            room = look.px(self, 100)
            self.small.current = self._page
            self.small.show(self.layout, min(room / self.layout.width, room * 1.5 / self.layout.height))
            self.small.mark(self._page)

    def _show_side(self, show: bool) -> None:
        if show:
            self.side.grid(row=2, column=0, rowspan=2, sticky="ns")
            self._rules[1].grid(row=2, column=1, rowspan=2, sticky="ns")
        else:
            if self.focus_get() is self.small:
                self.pages.focus_set()
            self.side.grid_remove()
            self._rules[1].grid_remove()

    def _view_moved(self) -> None:
        if self.layout is None:
            return
        pages = self.pages
        page = pages.page_at(pages.canvasy(0) + pages.winfo_height() * 0.4)
        if self._asked is not None and self._asked[1] == pages.canvasy(0):
            page = self._asked[0]
        if page != self._page:
            self._page = page
            self.small.mark(page)
        self._update_bar()

    # The page that was asked for and where the view stood then: until it moves that is the page in view, also when it
    # is one of the last and cannot be at the top.
    _asked: tuple[int, float] | None = None

    @property
    def page(self) -> int:
        """The number of the page in view, from 1."""
        return self._page + 1

    @page.setter
    def page(self, number: int) -> None:
        count = len(self.layout.pages) if self.layout is not None else 1
        if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= count:
            raise ValueError(f"page must be a whole number from 1 to {count}, not {number!r}")
        self._show_page(number - 1)

    def _turn(self, step: int) -> None:
        self._show_page(self._page + step)

    def _show_page(self, index: int, end: bool = False) -> None:
        if self.layout is None:
            return
        index = max(0, min(index, len(self.layout.pages) - 1))
        self.pages.go(self.pages.top(index) - self.pages.pad + (self.pages.page_size[1] if end else 0))
        self._asked = index, self.pages.canvasy(0)
        self.pages.refresh()

    def _scroll(self, share: float) -> None:
        self.pages.yview_scroll(round(self.pages.winfo_height() * share), "units")

    def _wheel(self, event: tk.Event, widget: _Pages) -> str:
        if event.state & 4:  # type: ignore[operator]  # Control
            return self._wheel_zoom(event)
        widget.yview_scroll(navigation._wheel_step(event) * look.px(self, 60), "units")
        return "break"

    def _wheel_zoom(self, event: tk.Event) -> str:
        self.zoom_by(-1 if navigation._wheel_step(event) > 0 else 1, (event.x, event.y))
        return "break"

    def _small_clicked(self, event: tk.Event) -> None:
        self.small.focus_set()
        if self.layout is not None:
            self._show_page(self.small.page_at(self.small.canvasy(event.y)))

    def _ask_page(self) -> None:
        self.page_box.focus_set()

    def _typed_page(self) -> str:
        text = self._page_text.get().strip()
        if text.isascii() and text.isdigit():
            self._show_page(int(text) - 1)
        self._update_bar()
        self.pages.focus_set()
        return "break"

    # -- zoom --------------------------------------------------------------------------------------------------------

    @property
    def zoom(self) -> str | float:
        """``width``, ``page`` or a factor."""
        return self._zoom

    @zoom.setter
    def zoom(self, zoom: str | float) -> None:
        self._set_zoom(self._check_zoom(zoom))

    def _set_zoom(self, zoom: str | float, at: tuple[int, int] = (0, 0)) -> None:
        self._zoom = zoom
        self._fit(at=at)

    def zoom_by(self, step: int, at: tuple[int, int] = (0, 0)) -> None:
        """One step larger (1) or smaller (-1)."""
        if self.layout is None:
            return
        now = self.factor
        steps = (MIN_ZOOM, 0.25, *ZOOMS, MAX_ZOOM)
        larger, smaller = [zoom for zoom in steps if zoom > now * 1.01], [zoom for zoom in steps if zoom < now * 0.99]
        if (larger if step > 0 else smaller):
            self._set_zoom(larger[0] if step > 0 else smaller[-1], at)

    def _picked_zoom(self) -> None:
        text = self._zoom_text.get()
        self.zoom_box.selection_clear()
        self.pages.focus_set()
        self._set_zoom({"Fit width": "width", "Fit page": "page"}.get(text) or float(text.rstrip("%")) / 100)

    def _update_bar(self) -> None:
        if self.layout is None:
            return
        count = len(self.layout.pages)
        if self.focus_get() is not self.page_box or not self._page_text.get():
            self._page_text.set(str(self._page + 1))
        self.count_label.configure(text=f"of {count}")
        self._zoom_text.set({"width": "Fit width", "page": "Fit page"}.get(str(self._zoom), f"{self.factor:.0%}"))
        self.back_button.set_enabled(self._page > 0)
        self.next_button.set_enabled(self._page < count - 1)
        self.out_button.set_enabled(self.factor > MIN_ZOOM * 1.01)
        self.in_button.set_enabled(self.factor < MAX_ZOOM * 0.99)
        if not self.saving.running:
            self.status.configure(text=self._message or f"Page {self._page + 1} of {count}   \u00b7   {describe_paper(self.document)}   \u00b7   {self.factor:.0%}")

    _message = ""  # shown in place of the page until something else happens

    def _tell(self, text: str) -> None:
        self._message = text
        self.status.configure(text=text)
        look.later(self, self._untell, 6000)

    def _untell(self) -> None:
        self._message = ""
        self._update_bar()

    # -- actions -------------------------------------------------------------------------------------------------------

    def page_setup(self) -> bool:
        """Ask for the paper, its direction and the margins. True when they were changed."""
        window = _SetupWindow(self, self.document)
        window.popup()
        window.wait_window()
        if window.changed and look.alive(self):
            self.refresh()
        return window.changed

    def print(self) -> PrintJob | None:
        """Open the print dialog for the document."""
        if self.layout is None or not self.print_button.enabled:
            return None
        job = PrintDialog(self, self.document, self.page).execute()
        if job is not None and look.alive(self):
            self._tell(_job_text(job))
        return job

    def save(self, path: str = "") -> None:
        """Write the PDF to ``path``, or ask where. The file is made in a worker thread."""
        layout = self.layout
        if layout is None or not self.save_button.enabled or self.saving.running:
            return
        path = path or _ask_file(self, self.document)
        if not path:
            return

        def work(_run: Any) -> str:
            pdf.write_file(path, layout.to_pdf())
            return path

        self.saving.work = work
        self.status.configure(text=f"Saving {os.path.basename(path)}\u2026")
        self.saving.start()

    def _saved(self, _run: Any, path: str) -> None:
        self._tell(f"Saved as {path}")

    def _save_failed(self, _run: Any, error: BaseException) -> None:
        self._update_bar()
        dialogs.alert(self, "The PDF was not saved.", _failure(error), kind="error")


def _failure(error: BaseException) -> str:
    return str(error.strerror or error) if isinstance(error, OSError) else str(error)


def _job_text(job: PrintJob) -> str:
    what = f"{job.pages} page{'s' if job.pages != 1 else ''}" + (f", {job.copies} copies," if job.copies > 1 else "")
    return f"Sent {what} to {job.printer or 'the default printer'}" + (f" ({job.id})" if job.id else "")


def _ask_file(master: tk.Misc, document: Document) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", document.title).strip(" .")[:100] or "document"
    return str(filedialog.asksaveasfilename(parent=master, title="Save as PDF", defaultextension=".pdf", initialfile=f"{name}.pdf",
                                            filetypes=[("PDF", "*.pdf"), ("All files", "*.*")]) or "")


def _millimetres(points: float) -> float:
    return points * 25.4 / 72


def describe_paper(document: Document) -> str:
    """The paper of a document in words: ``A4 landscape, 297 x 210 mm``."""
    width, height = (_millimetres(side) for side in document.page_size)
    name = document.paper if isinstance(document.paper, str) else "Custom"
    return f"{name}{' landscape' if document.landscape else ''}, {width:.0f} \u00d7 {height:.0f} mm"


class _SetupWindow(dialogs._Modal):
    """Paper, direction and margins."""

    SIDES = ("Left", "Top", "Right", "Bottom")

    def __init__(self, master: tk.Misc, document: Document) -> None:
        super().__init__(master, "Page setup")
        self.document, self.changed = document, False
        body, px = self.body, self.px
        self.heading(body, "Page setup").pack(anchor="w", pady=(0, px(14)))
        form = ttk.Frame(body)
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        self._papers: dict[str, Any] = {}
        for name, (width, height) in pdf.PAGE_SIZES.items():
            self._papers[f"{name}  ({_millimetres(width):.0f} \u00d7 {_millimetres(height):.0f} mm)"] = name
        if not isinstance(document.paper, str):
            self._papers["Custom  ({:.0f} \u00d7 {:.0f} mm)".format(*map(_millimetres, document.paper))] = document.paper
        self.paper = tk.StringVar(self, next(text for text, paper in self._papers.items() if paper == document.paper))
        self.paper_box = ttk.Combobox(form, textvariable=self.paper, values=list(self._papers), state="readonly", width=28)
        self.way = tk.StringVar(self, "landscape" if document.landscape else "portrait")
        ways = ttk.Frame(form)
        for number, way in enumerate(("portrait", "landscape")):
            ttk.Radiobutton(ways, text=way.capitalize(), value=way, variable=self.way).pack(side="left", padx=(px(16) if number else 0, 0))
        for row, (text, field) in enumerate((("Paper", self.paper_box), ("Direction", ways))):
            ttk.Label(form, text=text).grid(row=row, column=0, sticky="w", padx=(0, px(16)), pady=px(5))
            field.grid(row=row, column=1, sticky="ew", pady=px(5))
        ttk.Label(form, text="Margins, mm").grid(row=2, column=0, sticky="nw", padx=(0, px(16)), pady=(px(12), 0))
        edges = ttk.Frame(form)
        edges.grid(row=2, column=1, sticky="ew", pady=(px(10), 0))
        self.margins = [tk.StringVar(self, f"{_millimetres(edge):.1f}".removesuffix(".0")) for edge in document.margins]
        self._edges_before = [variable.get() for variable in self.margins]
        for number, (side, variable) in enumerate(zip(self.SIDES, self.margins)):
            edges.columnconfigure(number, weight=1, uniform="edges")
            self.tint(ttk.Label(edges, text=side, font=look.font(self, factor=0.92)), "text_muted").grid(row=0, column=number, sticky="w", padx=(px(8) if number else 0, 0))
            ttk.Entry(edges, textvariable=variable, width=6, justify="right").grid(row=1, column=number, sticky="ew", padx=(px(8) if number else 0, 0), pady=(px(2), 0))
        self.message = self.tint(ttk.Label(body, text=" ", wraplength=px(380), justify="left", font=look.font(self, factor=0.92)), "danger")
        self.message.pack(anchor="w", pady=(px(8), 0))
        row = self.button_row()
        self.ok = self.button(row, "OK", self.accept, "Accent.TButton")
        cancel = self.button(row, "Cancel", self.dismiss)
        cancel.lower()  # Tab goes from left to right
        cancel.bind("<Return>", lambda _event: self.dismiss() or "break")
        self.first_focus = self.paper_box
        self.bind("<Return>", lambda _event: self.accept())
        self.bind("<Escape>", lambda _event: self.dismiss())
        self.protocol("WM_DELETE_WINDOW", self.dismiss)
        for variable in (self.paper, self.way, *self.margins):
            look.trace(self, variable, self.check)

    def _read(self) -> tuple[Any, bool, tuple[float, ...]]:
        edges = []
        for side, variable, before, now in zip(self.SIDES, self.margins, self._edges_before, self.document.margins):
            text = variable.get().strip().replace(",", ".")
            try:
                edge = now if text == before else pdf.mm(float(text))  # what was not touched keeps its exact length
            except ValueError:
                raise ValueError(f"{side}: enter a number of millimetres.") from None
            if not 0 <= edge < pdf.LARGEST_SIDE:
                raise ValueError(f"{side}: enter 0 or more millimetres.")
            edges.append(edge)
        return self._papers[self.paper.get()], self.way.get() == "landscape", tuple(edges)

    def check(self) -> bool:
        problem = ""
        try:
            paper, landscape, edges = self._read()
            Document(paper=paper, landscape=landscape, margins=edges)
        except ValueError as error:
            problem = str(error) if str(error).endswith(".") else "These margins leave no room for the text."
        self.message.configure(text=problem or " ")
        self.ok.state(["disabled"] if problem else ["!disabled"])
        return not problem

    def accept(self) -> None:
        if self.check():
            wanted = self._read()
            self.changed = wanted != (self.document.paper, self.document.landscape, self.document.margins)
            if self.changed:
                self.document.setup(*wanted)
            self.dismiss()


# -- the print dialog -----------------------------------------------------------------------------------------------


class _PrintWindow(dialogs._Modal):
    def __init__(self, master: tk.Misc, dialog: PrintDialog) -> None:
        super().__init__(master, "Print")
        self.dialog, self.result = dialog, None
        self.printers: list[Printer] = []
        body, px = self.body, self.px
        self.heading(body, "Print").pack(anchor="w", pady=(0, px(14)))
        form = ttk.Frame(body)
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        self.printer = tk.StringVar(self, "Looking for printers\u2026")
        self.printer_box = ttk.Combobox(form, textvariable=self.printer, state="disabled", width=36)
        self.copies = NumberStepper(form, 1, MAX_COPIES, dialog.copies)
        self.which = tk.StringVar(self, "some" if dialog.pages else "all")
        self.pages = tk.StringVar(self, dialog.pages)
        which = ttk.Frame(form)
        which.columnconfigure(1, weight=1)
        ttk.Radiobutton(which, text="All", value="all", variable=self.which).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, px(4)))
        ttk.Radiobutton(which, text=f"Page {dialog.page}, the one in view", value="this", variable=self.which).grid(row=1, column=0, columnspan=2, sticky="w", pady=px(4))
        ttk.Radiobutton(which, text="Pages", value="some", variable=self.which).grid(row=2, column=0, sticky="w")
        self.pages_box = ttk.Entry(which, textvariable=self.pages, width=16)
        self.pages_box.grid(row=2, column=1, sticky="ew", padx=(px(10), 0))
        self.tint(ttk.Label(which, text="For example 1-3,5", font=look.font(self, factor=0.92)), "text_muted").grid(row=3, column=1, sticky="w", padx=(px(10), 0))
        self.duplex = tk.StringVar(self, DUPLEX_TEXTS[dialog.duplex])
        self.duplex_box = ttk.Combobox(form, textvariable=self.duplex, values=list(DUPLEX_TEXTS.values()), state="disabled" if _on_windows() else "readonly", width=36)
        for row, (text, field) in enumerate((("Printer", self.printer_box), ("Copies", self.copies), ("Pages", which), ("Sides", self.duplex_box))):
            ttk.Label(form, text=text).grid(row=row, column=0, sticky="nw" if field is which else "w", padx=(0, px(20)), pady=px(7 if field is which else 6))
            field.grid(row=row, column=1, sticky="w" if field is self.copies else "ew", pady=px(6))
        self.message = ttk.Label(body, text=" ", wraplength=px(420), justify="left", font=look.font(self, factor=0.92))
        self.message.pack(anchor="w", fill="x", pady=(px(8), 0))
        row = self.button_row()
        self.ok = self.button(row, "Print", self.accept, "Accent.TButton")
        self.cancel_button = self.button(row, "Cancel", self.dismiss)
        self.save_button = ttk.Button(row, text="Save as PDF", command=self.save, style="TButton")
        self.save_button.pack(side="left")
        for made in (self.cancel_button, self.save_button):
            made.lower()
            made.bind("<Return>", lambda _event, made=made: made.invoke() or "break")
        self.first_focus = self.pages_box if dialog.pages else self.ok
        self.bind("<Return>", lambda _event: self.accept())
        self.bind("<Escape>", lambda _event: self.dismiss())
        self.protocol("WM_DELETE_WINDOW", self.dismiss)
        self.pages_box.bind("<FocusIn>", lambda _event: self.which.set("some"), add="+")
        for variable in (self.which, self.pages, self.printer):
            look.trace(self, variable, self.check)
        self.finder = BackgroundTask(self, "printers")
        self.finder.work = lambda _run: list_printers()
        self.finder.done, self.finder.error = self._found, self._not_found
        self.sender = BackgroundTask(self, "print")
        self.sender.done, self.sender.error = self._sent, self._not_sent
        self._busy = True
        self.check()
        self.finder.start()

    def say(self, text: str, role: str = "text_muted") -> None:
        self._tints = [tint for tint in self._tints if tint[0] is not self.message]
        self.tint(self.message, role).configure(text=text or " ")

    # -- finding the printers ----------------------------------------------------------------------------------------

    def _found(self, _run: Any, printers: list[Printer]) -> None:
        self._busy, self.printers = False, printers
        if not printers:
            self._no_printer("No printer is set up on this system. The document can be saved as a PDF.")
            return
        names = [self._shown_name(printer) for printer in printers]
        self.printer_box.configure(values=names, state="readonly")
        wanted = next((number for number, printer in enumerate(printers) if self.dialog.printer and printer.name == self.dialog.printer), 0)
        self.printer.set(names[wanted])
        if _on_windows():
            self.say(f"{WINDOWS_LIMITS}.")

    def _not_found(self, _run: Any, error: BaseException) -> None:
        self._busy = False
        self._no_printer(str(error))

    def _no_printer(self, why: str) -> None:
        self.printer.set("No printer")
        self.say(why, "danger")
        self.save_button.focus_set()

    @staticmethod
    def _shown_name(printer: Printer) -> str:
        notes = [note for note in ("default" if printer.default and printer.name else "", printer.status.lower() if printer.status not in ("", "Ready") and printer.name else "") if note]
        return (printer.name or printer.status) + (f"  ({', '.join(notes)})" if notes else "")

    # -- what was chosen ------------------------------------------------------------------------------------------------

    def chosen_pages(self) -> str:
        """The pages as ``print_document`` takes them, or ValueError."""
        which = self.which.get()
        text = str(self.dialog.page) if which == "this" else self.pages.get() if which == "some" else ""
        if which == "some" and not text.strip():
            raise ValueError("pages is empty")
        parse_pages(text, self.dialog.count)
        return text

    def check(self) -> bool:
        problem = ""
        try:
            self.chosen_pages()
        except ValueError as error:
            problem = "" if str(error) == "pages is empty" else str(error)[:1].upper() + str(error)[1:] + "."
            good = False
        else:
            good = True
        self.pages_box.state(["invalid" if problem else "!invalid"])
        ready = good and bool(self.printers) and not self._busy
        self.ok.state(["!disabled"] if ready else ["disabled"])
        if problem:
            self.say(problem, "danger")
        elif self.printers and not self._busy:
            self.say(f"{WINDOWS_LIMITS}." if _on_windows() else "")
        return ready

    def accept(self) -> None:
        if not self.check():
            return
        number = [self._shown_name(printer) for printer in self.printers].index(self.printer.get())
        way = next(way for way, text in DUPLEX_TEXTS.items() if text == self.duplex.get())
        layout, paper = self.dialog.document.layout(), self.dialog.document.paper
        options = (self.printers[number].name, self.copies.value, self.chosen_pages(), way)
        self.sender.work = lambda run: _send(layout, paper, *options, check=run.check)
        self._busy = True
        self.check()
        self.say("Sending the document to the printer\u2026")
        self.sender.start()

    def _sent(self, _run: Any, job: PrintJob) -> None:
        self.result = job
        self.dismiss()

    def _not_sent(self, _run: Any, error: BaseException) -> None:
        self._busy = False
        self.check()
        self.say(str(error), "danger")

    def save(self) -> None:
        path = _ask_file(self, self.dialog.document)
        if not path:
            return
        layout = self.dialog.document.layout()

        def work(_run: Any) -> None:
            pdf.write_file(path, layout.to_pdf())

        saver = self.saver = BackgroundTask(self, "save")
        saver.work = work
        saver.done = lambda _run, _result: self.say(f"Saved as {path}")
        saver.error = lambda _run, error: self.say(f"The PDF was not saved: {_failure(error)}", "danger")
        self.save_button.focus_set()
        saver.start()


class PrintDialog:
    """Asks for the printer, the copies, the pages and the sides, and sends the job. ``execute()`` returns the ``PrintJob``,
    or None when it was cancelled, which also stops a job that the printing system has not taken yet. A failure is shown in the dialog, which stays open. ``page`` is the page in view."""

    def __init__(self, master: tk.Misc, document: Document, page: int = 1, printer: str = "", copies: int = 1, pages: str = "",
                 duplex: str | bool | None = "none") -> None:
        if not isinstance(document, Document):
            raise ValueError(f"document must be a Document, not {document!r}")
        self.master, self.document, self.printer, self.pages, self.duplex = master, document, str(printer), str(pages), _duplex(duplex)
        if isinstance(copies, bool) or not isinstance(copies, int) or not 1 <= copies <= MAX_COPIES:
            raise ValueError(f"copies must be a whole number from 1 to {MAX_COPIES}, not {copies!r}")
        self.copies = copies
        self.count = len(document.layout().pages)
        if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= self.count:
            raise ValueError(f"page must be a whole number from 1 to {self.count}, not {page!r}")
        self.page = page

    def execute(self) -> PrintJob | None:
        window = _PrintWindow(self.master, self)
        window.popup()
        window.wait_window()
        return window.result


# -- printing a widget ---------------------------------------------------------------------------------------------


def _inside(path: list[tuple[float, float]], width: float, height: float) -> list[list[tuple[float, float]]]:
    """The parts of a line that are within a box from 0, 0."""
    found: list[list[tuple[float, float]]] = []
    for (x1, y1), (x2, y2) in zip(path, path[1:]):
        low, high = 0.0, 1.0  # the share of this piece that is inside
        for start, step, edge in ((x1, x2 - x1, width), (y1, y2 - y1, height)):
            if step:
                ends = sorted((-start / step, (edge - start) / step))
                low, high = max(low, ends[0]), min(high, ends[1])
            elif not 0 <= start <= edge:
                high = -1.0
        if low > high:
            continue
        first, last = ((x1 + (x2 - x1) * share, y1 + (y2 - y1) * share) for share in (low, high))
        if low == 0 and found and found[-1][-1] == first:
            found[-1].append(last)
        else:
            found.append([first, last])
    return found


def _cut_shape(shape: list[tuple[float, float]], width: float, height: float) -> list[tuple[float, float]]:
    """The part of a filled shape that is within a box from 0, 0: what is beyond each side is cut off in turn."""
    for axis, edge, sign in ((0, 0.0, 1), (0, width, -1), (1, 0.0, 1), (1, height, -1)):
        kept: list[tuple[float, float]] = []
        for before, point in zip([*shape[-1:], *shape], shape):
            depth, there = (sign * (before[axis] - edge), sign * (point[axis] - edge))
            if (depth < 0) != (there < 0):
                share = depth / (depth - there)
                kept.append((before[0] + (point[0] - before[0]) * share, before[1] + (point[1] - before[1]) * share))
            if there >= 0:
                kept.append(point)
        shape = kept
    return shape


def _cut(op: Op, width: float, height: float) -> list[Op]:
    """What shows of an operation that goes over the edge of a canvas. A letter is left out when a part of it is outside."""
    if isinstance(op, BoxOp):
        right, bottom = op.x + op.width, op.y + op.height
        op = PathOp([(op.x, op.y), (right, op.y), (right, bottom), (op.x, bottom)], op.fill, op.outline, op.line, closed=True)
    if isinstance(op, PathOp):
        shape = _cut_shape(op.points, width, height) if op.fill else []
        around = [*op.points, op.points[0]] if op.closed else op.points
        return [*([PathOp(shape, op.fill, closed=True)] if len(shape) > 2 else []),
                *(PathOp(path, outline=op.outline, line=op.line) for path in (_inside(around, width, height) if op.outline else ()))]
    if isinstance(op, TextOp):
        kept, start = "", 0.0
        cos, sin = math.cos(math.radians(op.angle)), math.sin(math.radians(op.angle))
        places = [op.font.width(op.text[:number], op.size) for number in range(len(op.text) + 1)]
        for letter, *ends in zip(op.text, places, places[1:]):
            if all(0 <= op.x + place * cos <= width and 0 <= op.y - place * sin <= height for place in ends):
                start = start if kept else ends[0]
                kept += letter
        return [TextOp(op.x + start * cos, op.y - start * sin, kept, op.font, op.size, op.colour, op.font.width(kept, op.size), op.angle)] if kept else []
    return [op]


def canvas_ops(canvas: tk.Canvas) -> tuple[list[Op], float, float]:
    """What a canvas shows as recorded operations, with its width and height, for ``Document.drawing``. What is scrolled
    away is left out.

    Texts, lines and shapes stay sharp at any size. Embedded windows, arrow heads, dashes, stipples and bitmaps are left out."""
    canvas.update_idletasks()
    width, height = canvas.winfo_width(), canvas.winfo_height()
    if width < 4 or height < 4:
        raise PrintError("The widget has no size yet. Show it before it is printed.")
    left, top = canvas.canvasx(0), canvas.canvasy(0)
    ops: list[Op] = []
    pictures: dict[tuple[str, tuple[int, ...]], pdf.Image] = {}

    def colour(item: int, option: str) -> str:
        value = str(canvas.itemcget(item, option))
        return "#{:02x}{:02x}{:02x}".format(*(part >> 8 for part in canvas.winfo_rgb(value))) if value else ""

    for item in canvas.find_all():
        kind, at = canvas.type(item), canvas.coords(item)
        state = str(canvas.itemcget(item, "state"))
        box = canvas.bbox(item)
        if state == "hidden" or not at or not box:
            continue
        x1, y1, x2, y2 = box[0] - left, box[1] - top, box[2] - left, box[3] - top
        if x2 <= 0 or y2 <= 0 or x1 >= width or y1 >= height:
            continue
        whole = x1 >= -2 and y1 >= -2 and x2 <= width + 2 and y2 <= height + 2  # Tk adds a pixel or two around a shape
        place = len(ops)
        points = [(at[number] - left, at[number + 1] - top) for number in range(0, len(at) - 1, 2)]
        line = float(canvas.itemcget(item, "width") or 1) if kind in ("line", "rectangle", "polygon", "oval", "arc") else 1.0
        if kind == "line":
            ops.append(PathOp(points, outline=colour(item, "fill"), line=line))
        elif kind == "polygon":
            ops.append(PathOp(points, colour(item, "fill"), colour(item, "outline"), line, closed=True))
        elif kind == "rectangle":
            (left_x, top_y), (right_x, bottom_y) = points
            ops.append(BoxOp(left_x, top_y, right_x - left_x, bottom_y - top_y, colour(item, "fill"), colour(item, "outline") if line else "", line))
        elif kind in ("oval", "arc"):
            ops.append(_curve(canvas, item, kind, points, line, colour))
        elif kind == "text":
            ops += _text_ops(canvas, item, points[0], colour(item, "fill"))
        elif kind == "image":
            name = str(canvas.itemcget(item, "image"))
            if name not in canvas.image_names() or str(canvas.tk.call("image", "type", name)) != "photo":
                continue  # none, or one that was deleted
            cut = tuple(round(part) for part in (max(0, -x1), max(0, -y1), min(x2, width) - x1, min(y2, height) - y1))
            if (name, cut) not in pictures:
                pictures[name, cut] = pdf.Image(canvas.tk.call(name, "data", "-format", "png", "-from", *cut))
            ops.append(ImageOp(x1 + cut[0], y1 + cut[1], cut[2] - cut[0], cut[3] - cut[1], pictures[name, cut]))
        if not whole:
            ops[place:] = [part for op in ops[place:] for part in _cut(op, width, height)]
    return ops, float(width), float(height)


def _curve(canvas: tk.Canvas, item: int, kind: str, points: list[tuple[float, float]], line: float, colour: Callable[[int, str], str]) -> PathOp:
    (x1, y1), (x2, y2) = points
    cx, cy, rx, ry = (x1 + x2) / 2, (y1 + y2) / 2, (x2 - x1) / 2, (y2 - y1) / 2
    start, sweep, style = 0.0, 360.0, "oval"
    if kind == "arc":
        start, sweep, style = float(canvas.itemcget(item, "start")), float(canvas.itemcget(item, "extent")), str(canvas.itemcget(item, "style"))
    steps = max(8, round(abs(sweep) / 4))
    path = [(cx + rx * math.cos(math.radians(start + sweep * step / steps)), cy - ry * math.sin(math.radians(start + sweep * step / steps))) for step in range(steps + 1)]
    if style == "pieslice":
        path.append((cx, cy))
    fill = colour(item, "fill")
    return PathOp(path, fill if style != "arc" else "", colour(item, "outline"), line, closed=style != "arc")


def _text_ops(canvas: tk.Canvas, item: int, at: tuple[float, float], colour: str) -> list[Op]:
    font = tkfont.Font(root=canvas, font=str(canvas.itemcget(item, "font")))
    facts, size = font.actual(), font.actual("size")
    pixels = -size if size < 0 else size * float(canvas.tk.call("tk", "scaling"))
    bold, italic, angle = facts["weight"] == "bold", facts["slant"] == "italic", float(canvas.itemcget(item, "angle"))
    room = float(canvas.itemcget(item, "width") or 0)
    lines: list[str] = []
    for text in str(canvas.itemcget(item, "text")).split("\n"):
        line = ""
        for word in re.findall(r"\s*\S+|\s+$", text) if room else ():
            if line and font.measure(line + word) > room:
                lines.append(line)
                word = word.lstrip()
                line = ""
            line += word
        lines.append(line if room else text)
    wide = [pdf.fonts.width(line, facts["family"], pixels, bold, italic) for line in lines]
    high, full = font.metrics("linespace"), max(wide)
    anchor, side = str(canvas.itemcget(item, "anchor")), str(canvas.itemcget(item, "justify"))
    dx = 0.0 if "w" in anchor else -full if anchor in ("e", "ne", "se") else -full / 2
    dy = 0.0 if anchor in ("n", "nw", "ne") else -high * len(lines) if anchor in ("s", "sw", "se") else -high * len(lines) / 2
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    ops: list[Op] = []
    for number, (line, width) in enumerate(zip(lines, wide)):
        across = dx + {"left": 0.0, "center": (full - width) / 2, "right": full - width}[side]
        down = dy + number * high + font.metrics("ascent")
        for part_font, part in pdf.fonts.split(line, facts["family"], bold, italic):
            length = part_font.width(part, pixels)
            ops.append(TextOp(at[0] + across * cos + down * sin, at[1] - across * sin + down * cos, part, part_font, pixels, colour or "#000000", length, angle))
            across += length
    return ops


def _chart_ops(chart: charts.Chart) -> tuple[list[Op], float, float]:
    """A chart in the light colours and on white, whatever the window looks like."""
    theme, before, owner = look.theme_of(chart), chart._override, chart.master
    white = tk.Frame(owner, background="#ffffff")  # the chart takes the colour behind it from its master
    try:
        chart.master = white
        if theme is not None:
            chart._override = {**theme.palette("light"), "window": "#ffffff", "surface": "#ffffff"}
        chart.redraw(quick=True)  # the quick way draws lines and wedges, the other one pictures of them
        return canvas_ops(chart)
    finally:
        chart.master, chart._override = owner, before
        white.destroy()
        chart.redraw()


def _grab(widget: tk.Misc) -> pdf.Image:
    """A picture of what the screen shows where the widget is."""
    try:
        from PIL import ImageGrab
    except ImportError as error:
        raise PrintError("A picture of this widget needs the Pillow package (pip install Pillow). Charts, canvases, grids and texts are printed without it.") from error
    if not widget.winfo_viewable():
        raise PrintError("The widget is not on the screen, so there is no picture of it. Show it before it is printed.")
    widget.winfo_toplevel().lift()
    widget.update()
    x, y, width, height = widget.winfo_rootx(), widget.winfo_rooty(), widget.winfo_width(), widget.winfo_height()
    options = {"xdisplay": widget.winfo_screen()} if widget.tk.call("tk", "windowingsystem") == "x11" else {}
    try:
        return pdf.Image.load(ImageGrab.grab(bbox=(x, y, x + width, y + height), **options))
    except (OSError, ValueError, pdf.PdfError) as error:
        raise PrintError(f"The screen does not give a picture of the widget: {error}") from error


def widget_document(widget: tk.Misc, title: str = "", **options: Any) -> Document:
    """A document of a widget. ``options`` go to ``Document``.

    A ``DataGrid`` becomes a table of all its rows, a ``MarkdownView``, a ``RichTextEditor`` and a ``Text`` their whole text, and a ``Chart``
    or another canvas (the ``board`` of an ``Agenda`` is one) a drawing of the part that shows.
    Of any other widget it is a picture of the screen, which needs Pillow. That picture has only what can be seen: the
    parts that are scrolled away or under another window are not in it, and Wayland does not allow it at all."""
    if hasattr(widget, "view") and hasattr(widget, "totals_now"):
        return Document.from_model(widget, title=title, **options)
    if isinstance(widget, MarkdownView):
        return Document.from_markdown(widget.value, widget.base_dir, title=title, **options)
    if isinstance(widget, RichTextEditor):
        return Document.from_blocks(widget.blocks(), widget.base_dir, title=title, **options)
    if isinstance(widget, tk.Text):
        return Document.from_text(widget.get("1.0", "end-1c"), title=title, **options)
    document = Document(title=title, **options)
    scale = 72 / 96 / (look.px(widget, 100) / 100)  # points to a pixel
    if isinstance(widget, tk.Canvas):
        if isinstance(widget, charts.Chart):
            ops, width, height = _chart_ops(widget)
        else:
            ops, width, height = canvas_ops(widget)
            back = "#{:02x}{:02x}{:02x}".format(*(part >> 8 for part in widget.winfo_rgb(str(widget.cget("background")))))
            if back != "#ffffff":
                ops.insert(0, BoxOp(0, 0, width, height, back))
        return document.drawing([moved(op, 0, 0, scale) for op in ops], width * scale, height * scale, "center")
    picture = _grab(widget)
    return document.image(picture, picture.width * scale, align="center")


def print_widget(widget: tk.Misc, title: str = "", **options: Any) -> PrintPreview:
    """Show the print preview of a widget (see ``widget_document`` for what can be printed) and return its window."""
    return PrintPreview(widget.winfo_toplevel(), widget_document(widget, title, **options))


__all__ = ["DUPLEX", "Document", "Painter", "PrintDialog", "PrintError", "PrintJob", "PrintPreview", "Printer", "canvas_ops", "describe_paper", "list_printers",
           "parse_pages", "print_document", "print_widget", "widget_document"]
