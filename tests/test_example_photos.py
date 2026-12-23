"""The picture browser of the examples, driven the way a person uses it."""

import runpy
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from driving import button, wait_for, widgets
from tkraft import dialogs, imaging, press

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "photos.py"


def picture(root: tk.Tk, path: Path, colour: str, width: int = 60, height: int = 40) -> Path:
    image = tk.PhotoImage(master=root, width=width, height=height)
    image.put(colour, to=(0, 0, width, height))
    image.write(str(path), format=path.suffix[1:])
    return path


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


def browse(root: tk.Tk, folder: Path) -> Any:
    program = runpy.run_path(str(EXAMPLE), run_name="example")
    program["theme"].attach(root, {"mode": "light"})
    root.geometry("1000x640")
    root.deiconify()
    app = program["Photos"](root, folder)
    settle(root, app)
    return app


def settle(root: tk.Tk, app: Any) -> None:
    """Until the folder is read and the chosen picture is on the screen."""
    wait_for(root, lambda: not text(app.status).startswith("Reading") and not app.viewer.loading)
    root.update()


def text(label: tk.Misc) -> str:
    return str(label.cget("text"))


def captions(app: Any) -> list[str]:
    return [item["text"] for item in app.tiles.items]


def click_tile(root: tk.Tk, app: Any, caption: str, times: int = 1) -> None:
    canvas = app.tiles.canvas
    item = next(item for item in canvas.find_all() if canvas.type(item) == "text" and canvas.itemcget(item, "text") == caption)
    left, top, right, bottom = canvas.bbox(item)
    for _press in range(times):
        for sequence in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            canvas.event_generate(sequence, x=(left + right) // 2, y=(top + bottom) // 2)
    root.update()


def tool(app: Any, tooltip: str) -> press.IconButton:
    return next(w for w in widgets(app.viewer) if isinstance(w, press.IconButton) and w.tooltip.startswith(tooltip))


def test_photos_shows_the_pictures_of_a_folder_and_counts_what_it_skips(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    red = picture(tk_root, tmp_path / "red.png", "#c0392b", 300, 200)
    blue = picture(tk_root, tmp_path / "Blue.gif", "#2980b9")
    (tmp_path / "notes.txt").write_text("not a picture", encoding="utf-8")
    (tmp_path / "broken.png").write_bytes(b"\x89PNG\r\n\x1a\nthis is where the picture ends")
    (tmp_path / "folder.png").mkdir()
    app = browse(tk_root, tmp_path)
    assert captions(app) == ["Blue.gif", "red.png"]
    assert text(app.status) == "Blue.gif, picture 1 of 2. 2 files that are not readable pictures were skipped"
    assert app.tiles.selection == [0] and app.viewer.source == str(blue) and app.viewer.shown_size == (60, 40)

    click_tile(tk_root, app, "red.png")
    settle(tk_root, app)
    assert app.viewer.source == str(red) and app.viewer.shown_size == (300, 200)
    assert text(app.status).startswith("red.png, picture 2 of 2") and text(app.zoom) == "Fitted, 100%"
    tool(app, "Zoom in").invoke()
    tk_root.update()
    assert app.viewer.zoom > 1 and text(app.zoom) == f"{app.viewer.zoom:.0%}"
    tool(app, "Fit in the window").invoke()
    tk_root.update()
    assert app.viewer.fitted and text(app.zoom) == "Fitted, 100%"
    assert errors == []


def test_photos_plays_a_slide_show_and_comes_back_to_the_picture_it_stopped_on(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    paths = [picture(tk_root, tmp_path / f"{name}.png", colour) for name, colour in (("a", "#c0392b"), ("b", "#27ae60"), ("c", "#2980b9"))]
    app = browse(tk_root, tmp_path)
    app.slide_ms = 300
    click_tile(tk_root, app, "b.png")
    settle(tk_root, app)
    button(tk_root, "Slide show").invoke()
    tk_root.update()
    assert app.slides.winfo_ismapped() and not app.viewer.winfo_ismapped()
    assert app.slides.items == [str(path) for path in paths] and app.slides.value == 1 and app.slides.interval == 300
    tk_root.event_generate("<Motion>", warp=True, x=5, y=5)  # the show waits while the pointer rests on the picture
    wait_for(tk_root, lambda: app.slides.value == 2 and not app.slides.moving)  # it goes on by itself
    assert app.tiles.selection == [2] and text(app.status) == "c.png, picture 3 of 3"
    wait_for(tk_root, lambda: app.slides.value == 0)  # and from the last picture to the first
    button(tk_root, "Stop").invoke()
    settle(tk_root, app)
    assert app.viewer.winfo_ismapped() and not app.slides.winfo_ismapped() and app.slides.interval == 0
    assert app.viewer.source == str(paths[0]) and button(tk_root, "Slide show").text == "Slide show"

    click_tile(tk_root, app, "c.png", times=2)  # a double click starts it at that picture
    assert app.slides.winfo_ismapped() and app.slides.value == 2
    assert errors == []


def test_photos_says_so_when_a_folder_has_no_pictures(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    app = browse(tk_root, tmp_path)
    assert captions(app) == [] and text(app.status) == "No pictures in this folder"
    start = button(tk_root, "Slide show")
    assert not start.enabled
    start.invoke()
    app.toggle_slide_show()
    tk_root.update()
    assert not app.playing and app.viewer.winfo_ismapped() and app.viewer.source is None

    (tmp_path / "broken.gif").write_bytes(b"GIF89a")
    app.open(tmp_path)
    settle(tk_root, app)
    assert captions(app) == [] and text(app.status) == "No pictures in this folder. 1 file that is not a readable picture was skipped"
    assert errors == []


def test_photos_opens_another_folder_and_refuses_one_that_is_not_there(tk_root: tk.Tk, tmp_path: Path, errors: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    picture(tk_root, first / "one.png", "#c0392b")
    picture(tk_root, second / "two.png", "#27ae60")
    picture(tk_root, second / "three.png", "#2980b9")
    app = browse(tk_root, first)
    assert captions(app) == ["one.png"] and text(app.status) == "one.png, picture 1 of 1"

    asked: list[str] = []
    monkeypatch.setattr(dialogs.FolderDialog, "execute", lambda dialog: asked.append(dialog.initialdir) or str(second))
    button(tk_root, "Open folder").invoke()
    settle(tk_root, app)
    assert asked == [str(first)] and text(app.where) == str(second)
    assert captions(app) == ["three.png", "two.png"] and app.viewer.source == str(second / "three.png")

    monkeypatch.setattr(dialogs.FolderDialog, "execute", lambda _dialog: None)  # the person closed the dialog
    button(tk_root, "Open folder").invoke()
    assert captions(app) == ["three.png", "two.png"]

    app.open(tmp_path / "gone")
    settle(tk_root, app)
    assert captions(app) == [] and text(app.status).startswith("This folder cannot be opened: ")
    assert app.viewer.source is None and not button(tk_root, "Slide show").enabled
    assert errors == []


def test_without_pillow_the_window_says_what_the_other_pictures_need(tk_root: tk.Tk, tmp_path: Path, errors: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    def no_pillow() -> Any:
        raise imaging.MissingPillow("JPEG and WebP pictures need the Pillow package. Install it with: pip install Pillow")

    monkeypatch.setattr(imaging, "pillow", no_pillow)
    picture(tk_root, tmp_path / "blue.png", "#2563eb")
    (tmp_path / "one.webp").write_bytes(b"RIFF")
    (tmp_path / "two.jpg").write_bytes(b"\xff\xd8")
    (tmp_path / "notes.txt").write_text("no picture", encoding="utf-8")
    app = browse(tk_root, tmp_path)
    assert captions(app) == ["blue.png"]
    assert text(app.status) == ("blue.png, picture 1 of 1. 1 file that is not a readable picture was skipped."
                                " 2 pictures need the Pillow package: pip install Pillow")
    program = runpy.run_path(str(EXAMPLE), run_name="example")
    assert program["default_folder"]().name == "docs", "the folder of WebP pictures would open empty"
    assert errors == []
