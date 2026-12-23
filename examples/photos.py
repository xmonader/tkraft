"""A picture browser: thumbnails in tiles, one picture in an image view with zoom and fit, and a slide show in a carousel.

    python examples/photos.py [folder]    # the folder to open; the pictures of the website without one
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import carousel, dialogs, feedback, imageview, imaging, look, press, theme, tiles

THUMBNAIL = 96  # pixels along the longer side
READ_FOR = 0.03  # seconds of reading before the window gets its turn again


class Photos:
    slide_ms = 3000  # how long the slide show stays on a picture

    def __init__(self, root: tk.Tk, folder: Path) -> None:
        self.root = root
        self.paths: list[Path] = []
        self.thumbnails: dict[str, tk.PhotoImage] = {}
        self.waiting: list[Path] = []  # files of the folder that have not been read yet
        self.skipped = 0
        self.need_pillow = 0  # JPEG and WebP pictures that this Python cannot read
        self.reading = 0  # counts the folders that were opened, so that a reading in progress knows when it is out of date
        self.playing = False

        def px(value: int) -> int:  # design pixels as pixels of this screen
            return look.px(root, value)


        bar = ttk.Frame(root)
        bar.pack(fill="x", padx=px(12), pady=px(12))
        press.Button(bar, "Open folder", self.choose_folder, icon="folder").pack(side="left")
        self.where = ttk.Label(bar)
        self.where.pack(side="left", padx=px(12))
        self.play_button = press.Button(bar, "Slide show", self.toggle_slide_show, kind="accent", icon="play", state="disabled")
        self.play_button.pack(side="right")

        foot = ttk.Frame(root)
        foot.pack(side="bottom", fill="x", padx=px(12), pady=px(8))
        self.status = ttk.Label(foot)
        self.status.pack(side="left")
        self.zoom = ttk.Label(foot)
        self.zoom.pack(side="right")
        self.progress = feedback.ProgressBar(root, 0, height=4)

        self.tiles = tiles.TileView(root, tile_width=THUMBNAIL + 16, icon_size=THUMBNAIL, loader=self.thumbnails.__getitem__)
        self.tiles.empty_text = "No pictures to show"
        self.tiles.configure(width=px(3 * (THUMBNAIL + 16) + 56))
        self.tiles.pack(side="left", fill="y", padx=(px(12), 0))
        self.tiles.on_select = self.show_selected
        self.tiles.on_activate = lambda _index: self.toggle_slide_show()

        self.stage = ttk.Frame(root)
        self.stage.pack(side="left", fill="both", expand=True, padx=px(12))
        self.viewer = imageview.ImageView(self.stage)
        self.viewer.on_zoom = lambda _zoom: self.show_zoom()
        self.viewer.on_load = self.loaded
        self.viewer.pack(fill="both", expand=True)
        self.slides = carousel.Carousel(self.stage, wrap=True, empty_text="No pictures to show")
        self.slides.on_change = self.slide_changed
        self.open(folder)

    # -- reading a folder ----------------------------------------------------------------------------------------

    def choose_folder(self) -> None:
        folder = dialogs.FolderDialog(self.root, title="Open a folder of pictures", initialdir=str(self.folder)).execute()
        if folder:
            self.open(Path(folder))

    def open(self, folder: Path) -> None:
        """Read the pictures of ``folder``, a few at a time so that the window keeps answering."""
        self.stop_slide_show()
        self.folder = folder
        self.where.configure(text=str(folder))
        self.paths, self.skipped, self.need_pillow = [], 0, 0
        self.thumbnails.clear()
        self.tiles.items = []
        self.viewer.source = None
        self.zoom.configure(text="")
        self.play_button.configure(state="disabled")
        try:
            self.waiting = sorted((path for path in folder.iterdir() if path.is_file() and not path.name.startswith(".")), key=lambda path: path.name.lower())
        except OSError as error:
            self.waiting = []
            self.status.configure(text=f"This folder cannot be opened: {error.strerror or error}")
            return
        self.total = len(self.waiting)
        self.progress.value = 0
        self.progress.pack(side="bottom", fill="x", before=self.tiles)
        self.status.configure(text=f"Reading {len(self.waiting)} files")
        self.reading += 1
        self.read_some(self.reading)

    def read_some(self, reading: int) -> None:
        if reading != self.reading:
            return  # another folder was opened in the meantime
        until = time.monotonic() + READ_FOR
        while self.waiting and time.monotonic() < until:
            path = self.waiting.pop(0)
            try:
                # The file is read once for its thumbnail and let go: a folder of large photos would fill the memory.
                self.thumbnails[str(path)] = imaging.open_picture(self.root, str(path)).render("contain", THUMBNAIL, THUMBNAIL)
                self.paths.append(path)
            except imaging.MissingPillow:
                self.need_pillow += 1
            except imaging.ImagingError:
                self.skipped += 1  # a text file or a broken picture
        self.progress.value = 100 * (self.total - len(self.waiting)) / max(1, self.total)
        if self.waiting:
            look.later(self.root, lambda: self.read_some(reading), 1)
        else:
            self.show_folder()

    def show_folder(self) -> None:
        self.progress.pack_forget()
        self.tiles.items = [{"text": path.name, "image": str(path)} for path in self.paths]
        self.play_button.configure(state="normal" if self.paths else "disabled")
        self.status.configure(text=self.summary())
        if self.paths:
            self.tiles.select(0)

    def summary(self) -> str:
        return f"{len(self.paths)} picture{'' if len(self.paths) == 1 else 's'}{self.skipped_note()}" if self.paths else f"No pictures in this folder{self.skipped_note()}"

    def skipped_note(self) -> str:
        note = ""
        if self.skipped:
            note = f". {self.skipped} file{' that is not a readable picture was' if self.skipped == 1 else 's that are not readable pictures were'} skipped"
        if self.need_pillow:
            note += f". {self.need_pillow} picture{' needs' if self.need_pillow == 1 else 's need'} the Pillow package: pip install Pillow"
        return note

    # -- one picture ---------------------------------------------------------------------------------------------

    def show_selected(self, chosen: list[int]) -> None:
        if self.playing:
            return  # the slide show moves the selection along; the viewer catches up when it ends
        self.viewer.source = str(self.paths[chosen[0]]) if chosen else None
        if not chosen:
            self.zoom.configure(text="")

    def show_zoom(self) -> None:
        self.zoom.configure(text=f"{'Fitted, ' if self.viewer.fitted else ''}{self.viewer.zoom:.0%}")

    def loaded(self, problem: str) -> None:
        """The viewer has read the file in the background, or says why it could not."""
        chosen = self.tiles.selection
        if chosen and not self.playing:
            self.zoom.configure(text="")
            if not problem:
                self.show_zoom()
            name = self.paths[chosen[0]].name
            self.status.configure(text=f"{name} cannot be shown: {problem}" if problem else f"{name}, picture {chosen[0] + 1} of {len(self.paths)}{self.skipped_note()}")

    # -- the slide show ------------------------------------------------------------------------------------------

    def toggle_slide_show(self) -> None:
        if self.playing:
            self.stop_slide_show()
        elif self.paths:
            first = (self.tiles.selection or [0])[0]  # before the slides move the selection along
            self.playing = True
            self.slides.items = [str(path) for path in self.paths]
            self.slides.value = first
            self.slides.interval = self.slide_ms
            self.viewer.pack_forget()
            self.slides.pack(fill="both", expand=True)
            self.play_button.configure(text="Stop", icon="stop")
            self.zoom.configure(text=f"A new picture every {self.slide_ms / 1000:g} seconds")

    def stop_slide_show(self) -> None:
        if not self.playing:
            return
        self.playing = False
        self.slides.interval = 0
        self.slides.pack_forget()
        self.viewer.pack(fill="both", expand=True)
        self.play_button.configure(text="Slide show", icon="play")
        self.zoom.configure(text="")
        self.show_selected(self.tiles.selection)

    def slide_changed(self, index: int | None) -> None:
        if self.playing and index is not None:
            self.tiles.select(index)
            self.status.configure(text=f"{self.paths[index].name}, picture {index + 1} of {len(self.paths)}{self.skipped_note()}")


def default_folder() -> Path:
    """The pictures of the website, which are WebP and need Pillow; without it, the one PNG of the documentation."""
    try:
        imaging.pillow()
    except imaging.MissingPillow:
        return ROOT / "docs"
    return ROOT / "site" / "shots"


def main() -> None:
    root = tk.Tk()
    root.title("TKraft photos")
    kit = theme.attach(root, {"mode": "system"})
    root.geometry(kit.size(1180, 720))
    root.minsize(kit.px(760), kit.px(420))
    Photos(root, Path(sys.argv[1]) if len(sys.argv) > 1 else default_folder())
    root.mainloop()


if __name__ == "__main__":
    main()
