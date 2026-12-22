"""FileDrop: choosing, pasting, removing and refusing files."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from test_controls_buttons import click, key, settle, show
from tkraft import filedrop, look, theme


@pytest.fixture
def photos(tmp_path: Path) -> list[str]:
    made = []
    for name, size in (("cat.png", 10), ("dog one.JPG", 3500), ("notes.txt", 1)):
        (tmp_path / name).write_bytes(b"x" * size)
        made.append(str(tmp_path / name))
    return made


def test_a_click_and_space_open_the_dialog_and_the_files_are_reported(tk_root: tk.Tk, photos: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[Any] = []
    monkeypatch.setattr(filedrop.filedialog, "askopenfilenames", lambda **options: asked.append(options) or (photos[len(asked) - 1],))
    seen: list[Any] = []
    drop = show(tk_root, filedrop.FileDrop(tk_root, extensions=["png", ".JPG"], on_files=seen.append), 380, 220)
    click(drop, 100, 40)
    key(drop, "space")
    assert drop.files == drop.value == photos[:2] and seen == [photos[:1], photos[:2]]
    assert "*.png" in asked[0]["filetypes"][0][1]


def test_a_cancelled_dialog_changes_nothing(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(filedrop.filedialog, "askopenfilename", lambda **_options: "")
    drop = show(tk_root, filedrop.FileDrop(tk_root, multiple=False), 380, 124)
    click(drop, 100, 40)
    assert drop.files == []


def test_pasted_paths_are_added(tk_root: tk.Tk, photos: list[str]) -> None:
    drop = show(tk_root, filedrop.FileDrop(tk_root), 380, 220)
    tk_root.clipboard_clear()
    tk_root.clipboard_append(f"copy\n{Path(photos[1]).as_uri()}\n\"{photos[0]}\"\n")
    drop.focus_force()
    drop.update()
    drop.event_generate("<<Paste>>")
    assert drop.files == [photos[1], photos[0]]
    tk_root.clipboard_clear()
    drop.event_generate("<<Paste>>")
    assert "clipboard" in drop.message and len(drop.files) == 2


def test_control_v_is_the_paste_key(tk_root: tk.Tk, photos: list[str]) -> None:
    drop = show(tk_root, filedrop.FileDrop(tk_root), 380, 220)
    tk_root.clipboard_clear()
    tk_root.clipboard_append(photos[0])
    key(drop, "Control-v")
    assert drop.files == photos[:1]


def test_files_that_cannot_be_taken_are_named(tk_root: tk.Tk, photos: list[str], tmp_path: Path) -> None:
    drop = filedrop.FileDrop(tk_root, extensions="png, jpg")
    assert drop.add([photos[2], photos[0]]) == [photos[0]]
    assert drop.message == "notes.txt is not PNG or JPG"
    assert drop.add([str(tmp_path / "gone.png"), photos[2]]) == [] and "gone.png" in drop.message and "1 more" in drop.message
    assert drop.add([photos[0]]) == [photos[0]] and drop.files == photos[:1] and drop.message == ""
    every = filedrop.FileDrop(tk_root)
    every.add([str(tmp_path), "bad\0name"])
    assert every.files == [] and "is a folder" in every.message


def test_the_cross_and_the_keys_remove_files(tk_root: tk.Tk, photos: list[str]) -> None:
    drop = show(tk_root, filedrop.FileDrop(tk_root), 380, 252)
    drop.value = photos
    tk_root.update()
    area = drop._area(drop.winfo_height())
    click(drop, 360, area + 8 + 10)
    assert drop.files == photos[1:]
    drop.update()
    key(drop, "Down")
    key(drop, "Down")
    key(drop, "Delete")
    assert drop.files == photos[1:2]
    key(drop, "Delete")
    key(drop, "Delete")
    assert drop.files == [] and all(Path(photo).exists() for photo in photos)


def test_a_single_file_is_replaced(tk_root: tk.Tk, photos: list[str]) -> None:
    drop = filedrop.FileDrop(tk_root, multiple=False)
    drop.add(photos[:2])
    assert drop.files == photos[1:2]
    drop.clear()
    assert drop.files == []


def test_a_disabled_area_ignores_the_user(tk_root: tk.Tk, photos: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(filedrop.filedialog, "askopenfilenames", lambda **_options: pytest.fail("the dialog opened"))
    drop = show(tk_root, filedrop.FileDrop(tk_root, state="disabled"), 380, 200)
    drop.add(photos[:1])
    drop.update()
    click(drop, 100, 20)
    click(drop, 360, drop._area(200) + 20)
    key(drop, "space")
    tk_root.clipboard_clear()
    tk_root.clipboard_append(photos[1])
    drop.event_generate("<<Paste>>")
    assert drop.files == photos[:1]


def test_bad_arguments_are_refused(tk_root: tk.Tk, photos: list[str]) -> None:
    with pytest.raises(ValueError, match="extensions must look like"):
        filedrop.FileDrop(tk_root, extensions=["p*g"])
    with pytest.raises(ValueError, match="on_files must be a function"):
        filedrop.FileDrop(tk_root, on_files="x")  # type: ignore[arg-type]
    drop = filedrop.FileDrop(tk_root)
    with pytest.raises(ValueError, match="value must be a list"):
        drop.value = photos[0]
    with pytest.raises(ValueError, match="value holds a file"):
        drop.value = ["/no/such/file"]
    with pytest.raises(ValueError, match="path must be one of"):
        drop.remove("x")


@pytest.mark.parametrize(("count", "text"), [(0, "0 B"), (999, "999 B"), (1000, "1.0 KB"), (3500, "3.4 KB"), (12 * 1024**2, "12 MB"), (5 * 1024**5, "5120 TB")])
def test_sizes_read_well(count: int, text: str) -> None:
    assert filedrop.human_size(count) == text


def test_the_colours_follow_the_theme(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    drop = show(tk_root, filedrop.FileDrop(tk_root), 380, 124)
    attached.set_mode("dark")
    settle(tk_root, lambda: {drop.itemcget(item, "fill") for item in drop.find_all() if drop.type(item) == "text"}
           == {look.colours(drop)["text"], look.colours(drop)["text_muted"]})
