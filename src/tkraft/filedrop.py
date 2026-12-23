"""FileDrop: choose files from a dialog or paste their paths, and see what was chosen. Standard library only.

    drop = FileDrop(parent, "Add the photos", extensions=["png", "jpg"], on_files=upload)
    drop.files                              # the paths, in the order they were added
    drop.add(["/home/me/cat.png"])          # as if they were chosen; returns the ones that were accepted
    drop.clear()

A click, Space or Enter opens the file dialog. Ctrl+V takes paths from the clipboard, one per line, which is what
copying files in most file managers puts there. ``on_files(paths)`` runs with all chosen files when they change.
``multiple=False`` keeps one file, the last one chosen.

Tk itself cannot receive files dragged from the file manager: that needs a Tk extension (tkdnd). A program that
has one passes the dropped paths to ``add``.

Up and Down move through the chosen files, Delete removes the marked one. A file that does not exist, has
another extension or is a folder is left out, and ``message`` says so under the title.
"""

from __future__ import annotations

import os
import sys
import tkinter as tk
from collections.abc import Callable, Iterable
from tkinter import filedialog
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

from . import ctl as ctl
from . import look as look
from . import paint as paint
from . import press as press
from .press import Option, Pressable, handler, words


def human_size(count: int) -> str:
    """A file size as people read it: 512 B, 3.4 KB, 12 MB."""
    size = float(count)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 999.5 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" or size >= 9.95 else f"{size:.1f} {unit}"
        size /= 1024
    raise AssertionError("not reached: the last unit takes everything")


def pasted_paths(text: str) -> list[str]:
    """The paths in clipboard text: one per line, plain, quoted or as file:// addresses."""
    found = []
    for line in text.splitlines():
        line = line.strip().strip("\0")
        if len(line) > 1 and line[0] == line[-1] and line[0] in "\"'":
            line = line[1:-1]
        if line.lower().startswith("file://"):
            line = url2pathname(urlsplit(line).path)
        if line and line not in ("copy", "cut"):  # GNOME puts the action on the first line
            found.append(os.path.expanduser(line))
    return found


def endings(extensions: Any) -> tuple[str, ...]:
    """Extensions as ``.png``; "png", ".PNG" and "*.png" are the same."""
    found = []
    for item in ctl.text_list(extensions, "extensions"):
        plain = item.strip().lower().lstrip("*").lstrip(".")
        if not plain or any(char in plain for char in "*?/\\ "):
            raise ValueError(f"extensions must look like png or .png, not {item!r}")
        found.append(f".{plain}")
    return tuple(dict.fromkeys(found))


class FileDrop(Pressable):
    """An area that collects files. ``value`` and ``files`` are the list of paths."""

    text = Option(words)
    on_files = Option(handler)
    AREA, ROW = 124, 40  # heights in design pixels

    def __init__(self, master: tk.Misc, text: str = "Choose files", extensions: Iterable[str] | str = (), multiple: bool = True,
                 on_files: Callable[[list[str]], Any] | None = None, state: str = "normal", **options: Any) -> None:
        self.text, self.on_files, self.multiple = text, on_files, bool(multiple)
        self.extensions = endings(extensions if isinstance(extensions, str) else list(extensions))
        self.message = ""
        self._files: list[tuple[str, int]] = []
        self._row = -1  # the marked file
        super().__init__(master, state=state, **options)
        for key in ("<space>", "<Return>", "<KP_Enter>"):
            self.listen(key, lambda _event: self._key_press("area"))
        self.listen("<<Paste>>", lambda _event: self._paste())
        self.listen("<Up>", lambda _event: self._mark(-1))
        self.listen("<Down>", lambda _event: self._mark(1))
        for key in ("<Delete>", "<BackSpace>"):
            self.listen(key, lambda _event: self._remove_marked())

    # -- the files ----------------------------------------------------------------------------------

    @property
    def files(self) -> list[str]:
        return [path for path, _size in self._files]

    @property
    def value(self) -> list[str]:
        return self.files

    @value.setter
    def value(self, paths: Any) -> None:
        if isinstance(paths, (str, bytes)) or not isinstance(paths, Iterable):
            raise ValueError(f"value must be a list of paths, not {paths!r}")
        good, bad = self._sort(paths)
        if bad:
            raise ValueError(f"value holds a file that cannot be taken: {bad[0]}")
        self._show(list(dict(good).items()) if self.multiple else good[-1:])

    def add(self, paths: Iterable[str]) -> list[str]:
        """Take the files that exist and have a right extension, and return them; ``message`` names one that was left out."""
        if isinstance(paths, (str, bytes)):
            raise ValueError(f"paths must be a list of paths, not {paths!r}")
        good, bad = self._sort(paths)
        self.message = bad[0] + (f" (and {len(bad) - 1} more)" if len(bad) > 1 else "") if bad else ""
        self.invalidate()
        if good:
            self._show(list(dict([*self._files, *good]).items()) if self.multiple else good[-1:])
        return [path for path, _size in good]

    def remove(self, path: str) -> None:
        """Take a file off the list; the file itself stays."""
        if path not in self.files:
            raise ValueError(f"path must be one of the chosen files, not {path!r}")
        self._show([file for file in self._files if file[0] != path])

    def clear(self) -> None:
        self.message = ""
        self.invalidate()
        self._show([])

    def _sort(self, paths: Iterable[str]) -> tuple[list[tuple[str, int]], list[str]]:
        """The files that can be taken with their sizes, and what is wrong with the others."""
        good, bad = [], []
        for item in paths:
            path = os.path.abspath(os.fspath(item))
            name = os.path.basename(path) or path
            if self.extensions and not name.lower().endswith(self.extensions):
                bad.append(f"{name} is not {self._kinds()}")
            elif os.path.isdir(path):
                bad.append(f"{name} is a folder")
            else:
                try:
                    good.append((path, os.path.getsize(path)))
                except (OSError, ValueError) as error:  # ValueError: a null character in the name
                    bad.append(f"{name}: {getattr(error, 'strerror', None) or error}")
        return good, bad

    def _show(self, files: list[tuple[str, int]]) -> None:
        changed = [path for path, _size in files] != self.files
        marked = self._files[self._row][0] if 0 <= self._row < len(self._files) else None
        self._files = files
        self._row = self.files.index(marked) if marked in self.files else min(self._row, len(files) - 1)
        self._fit()
        self.invalidate()
        if changed:
            self._changed()
            if self.on_files is not None:
                self.on_files(self.files)

    def _kinds(self) -> str:
        names = [ending[1:].upper() for ending in self.extensions]
        return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"

    # -- mouse and keyboard ---------------------------------------------------------------------------

    def browse(self) -> None:
        """Open the file dialog."""
        if not self.enabled:
            return
        options: dict[str, Any] = {"parent": self}
        if self.extensions:
            both = self.extensions if sys.platform in ("win32", "darwin") else [form for ending in self.extensions for form in (ending, ending.upper())]
            options["filetypes"] = [(self._kinds(), tuple(f"*{ending}" for ending in both))]
        if self.multiple:
            chosen = filedialog.askopenfilenames(**options)
        else:
            one = filedialog.askopenfilename(**options)
            chosen = (one,) if one else ()
        if chosen and self.winfo_exists():
            self.add(chosen)

    def _paste(self) -> str:
        if self.enabled:
            try:
                paths = pasted_paths(self.clipboard_get())
            except tk.TclError:  # empty, or a picture
                paths = []
            if paths:
                self.add(paths)
            else:
                self.message = "The clipboard holds no file path"
                self.invalidate()
        return "break"

    def _mark(self, way: int) -> str:
        if self.enabled and self._files:
            self._by_pointer = False
            self._row = max(-1, min(len(self._files) - 1, self._row + way))
            self.invalidate()
        return "break"

    def _remove_marked(self) -> str:
        if self.enabled and 0 <= self._row < len(self._files):
            self.remove(self._files[self._row][0])
        return "break"

    def _area(self, height: int) -> int:
        """The height of the dashed area: what the rows leave."""
        rows = len(self._files) * self.px(self.ROW) + (self.px(8) if self._files else 0)
        return max(self.px(72), height - rows)

    def part_at(self, x: int, y: int) -> str:
        if not super().part_at(x, y):
            return ""
        area = self._area(self.winfo_height())
        if y < area:
            return "area"
        row = (y - area - self.px(8)) // self.px(self.ROW)
        if 0 <= row < len(self._files):
            return f"cross {row}" if x >= self.winfo_width() - self.px(40) else ""
        return ""

    def press(self, part: str) -> None:
        if part == "area":
            self.browse()
        else:
            self.remove(self._files[int(part.split()[1])][0])

    # -- drawing --------------------------------------------------------------------------------------

    def natural(self, width: int) -> tuple[int, int]:
        rows = len(self._files) * self.px(self.ROW) + (self.px(8) if self._files else 0)
        return self.px(380), self.px(self.AREA) + rows

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        p, area, hot = palette, self._area(height), self.hot == "area"
        if not self.enabled:
            fill, edge = p["surface_alt"], p["border"]
        elif hot:
            fill = look.blend(self, p["surface"], p["accent"], 0.13 if self.held else 0.06)
            edge = p["accent"]
        else:
            fill, edge = p["surface"], look.blend(self, p["border"], p["text_muted"], 0.35)
        ring = self.ringed and self._row < 0
        if self.classic:  # a well that lies in, as a list does; nothing lights up under the pointer
            fill = p["surface"] if self.enabled else p["surface_alt"]
        self.round_rect(0, 0, width, area, self.px(12), fill=fill, outline=p["accent"] if ring else "", width=self.px(2), tags="ring" if ring else "",
                        relief="sunken")
        if not ring and not self.classic:
            self._dashes(width, area, edge)
        self._invitation(width, area, p, hot)
        for index, (path, size) in enumerate(self._files):
            self._file(index, path, size, area + self.px(8) + index * self.px(self.ROW), width, p)

    def _invitation(self, width: int, area: int, p: dict[str, str], hot: bool) -> None:
        font, small = self.font(1.0, "bold"), self.font(0.9)
        tile, first, second = self.px(36), font.metrics("linespace"), small.metrics("linespace")
        total = tile + self.px(8) + first + self.px(2) + second
        room = width - 2 * self.px(16)
        y = (area - total) / 2
        if y >= self.px(6):  # a low area goes without the icon
            back = p["accent_soft"] if self.enabled else p["border"]
            if self.classic:  # the tile is a grey button, pressed in while the area is held
                press.classic_button(self, width / 2 - tile / 2, y, width / 2 + tile / 2, y + tile, p, held=hot and self.held == "area")
            else:
                self.disc(width / 2, y + tile / 2, tile / 2, fill=look.blend(self, back, p["accent"], 0.12) if hot else back)
            self.picture("upload", width / 2, y + tile / 2, self.px(18), p["text" if self.classic else "accent"] if self.enabled else p["text_disabled"])
            y += tile + self.px(8)
        else:
            y = (area - first - self.px(2) - second) / 2
        self.create_text(width / 2, y + first / 2, text=ctl.fit_text(font, self.text, room), font=font, fill=self.ink(p))
        paste = "Cmd+V" if sys.platform == "darwin" else "Ctrl+V"
        hint = self.message or (f"{self._kinds()}, or paste a path with {paste}" if self.extensions else f"or paste a path with {paste}")
        ink = p["danger"] if self.message and self.enabled else self.ink(p, "text_muted")
        self.create_text(width / 2, y + first + self.px(2) + second / 2, text=ctl.fit_text(small, hint, room), font=small, fill=ink)

    def _file(self, index: int, path: str, size: int, top: int, width: int, p: dict[str, str]) -> None:
        high, font, small = self.px(self.ROW) - self.px(6), self.font(), self.font(0.9)
        marked, middle = self.ringed and index == self._row, top + high / 2
        self.round_rect(0, top, width, top + high, self.px(8), fill=p["surface"] if self.enabled else p["surface_alt"],
                        outline=p["accent"] if marked else "" if self.classic else p["border"], width=self.px(2 if marked else 1),
                        tags="ring" if marked else "", relief="sunken")
        self.picture("file", self.px(12) + self.px(8), middle, self.px(16), self.ink(p, "text_muted"))
        cx, over = width - self.px(20), self.hot == f"cross {index}"
        if over and self.classic:
            half = self.px(11)
            press.classic_button(self, cx - half, middle - half, cx + half, middle + half, p, held=bool(self.held))
        elif over:
            half = self.px(11)
            self.round_rect(cx - half, middle - half, cx + half, middle + half, self.px(6), fill=p["border"] if self.held else p["surface_alt"])
        self.picture("close", cx, middle, self.px(14), self.ink(p, "text" if over else "text_muted"))
        shown = human_size(size)
        right = width - self.px(40)
        self.create_text(right, middle, text=shown, font=small, fill=self.ink(p, "text_muted"), anchor="e")
        left = self.px(36)
        name = ctl.fit_text(font, os.path.basename(path), right - small.measure(shown) - self.px(12) - left)
        self.create_text(left, middle, text=name, font=font, fill=self.ink(p), anchor="w")

    def _dashes(self, width: int, height: int, colour: str) -> None:
        """A dashed rounded outline: the corners are smooth pictures, the straight dashes are exact."""
        radius, thick, dash = self.px(12), max(1, round(self.px(3) / 2)), self.px(6)
        size, half = radius + 1, thick / 2
        turn = radius - half
        for x, y, image in (
            (0, 0, [(radius, half), (half, radius)]), (width - size, 0, [(size - radius, half), (size - half, radius)]),
            (0, height - size, [(half, size - radius), (radius, size - half)]), (width - size, height - size, [(size - radius, size - half), (size - half, size - radius)]),
        ):
            cx, cy = radius if x == 0 else size - radius, radius if y == 0 else size - radius
            (x0, y0), (x1, y1) = image
            points = []
            for step in range(9):  # a quarter of a circle between the two ends
                part = step / 8
                dx, dy = (x0 - cx) * (1 - part) + (x1 - cx) * part, (y0 - cy) * (1 - part) + (y1 - cy) * part
                scale = turn / max(0.001, (dx * dx + dy * dy) ** 0.5)
                points.append((round(cx + dx * scale, 2), round(cy + dy * scale, 2)))
            self.stamp(paint.strokes(self, size, size, [(points, thick, colour)]), x, y)
        for long, place in ((width, lambda a, b: ((a, 0, b, thick), (a, height - thick, b, height))),
                            (height, lambda a, b: ((0, a, thick, b), (width - thick, a, width, b)))):
            room = long - 2 * radius
            count = max(0, round((room - dash) / (2 * dash)))
            pitch = (room - count * dash) / (count + 1)  # the space between dashes, the same everywhere
            for index in range(count):
                begin = round(radius + pitch + index * (dash + pitch))
                for box in place(begin, begin + dash):
                    self.create_rectangle(*box, fill=colour, width=0)


__all__ = ["FileDrop"]
