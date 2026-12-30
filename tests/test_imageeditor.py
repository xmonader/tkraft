"""ImageEditor: loading, marks, cropping, turning, undo and what really ends up in the saved file."""

from __future__ import annotations

import os
import struct
import sys
import tkinter as tk
import zlib
from pathlib import Path
from typing import Any

import pytest

from tkraft import imageeditor, imaging, paint, theme
from tkraft.imageeditor import ImageEditor

W, H = 60, 40


def colour(x: int, y: int) -> bytes:
    """A different colour for every pixel, none of them black."""
    return bytes((50 + x * 3 % 200, 50 + y * 5 % 200, 200, 255))


def picture(path: Path, width: int = W, height: int = H) -> Path:
    rows = [b"".join(colour(x, y) for x in range(width)) for y in range(height)]
    path.write_bytes(paint.png(width, height, rows))
    return path


def saved(path: Path) -> tuple[int, int, list[list[bytes]]]:
    """The pixels of a PNG this module wrote, read by hand: it must hold nothing but header, pixels and end."""
    data = path.read_bytes()
    at, chunks = 8, {}
    order = []
    while at < len(data):
        size = struct.unpack(">I", data[at:at + 4])[0]
        order.append(data[at + 4:at + 8])
        chunks[order[-1]] = data[at + 8:at + 8 + size]
        at += 12 + size
    assert order == [b"IHDR", b"IDAT", b"IEND"]
    width, height = struct.unpack(">II", chunks[b"IHDR"][:8])
    raw = zlib.decompress(chunks[b"IDAT"])
    stride = width * 4 + 1
    assert all(raw[y * stride] == 0 for y in range(height))
    return width, height, [[raw[y * stride + 1 + x * 4:y * stride + 5 + x * 4] for x in range(width)] for y in range(height)]


def huge_png() -> bytes:
    """A small file that claims 100,000 by 100,000 pixels."""
    content = bytearray(paint.png(1, 1, [bytes(4)]))
    content[16:24] = struct.pack(">II", 100_000, 100_000)
    content[29:33] = struct.pack(">I", zlib.crc32(content[12:29]))
    return bytes(content)


def without_pillow(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "PIL", None)
    monkeypatch.delitem(sys.modules, "PIL.Image", raising=False)


@pytest.fixture(params=["pillow", "tk"])
def engine(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    if request.param == "pillow":
        pytest.importorskip("PIL")
    else:
        without_pillow(monkeypatch)
    return str(request.param)


def show(root: tk.Tk, source: Any, **options: Any) -> ImageEditor:
    root.deiconify()
    root.geometry("800x600")
    editor = ImageEditor(root, source, **options)
    editor.pack(fill="both", expand=True)
    root.update()
    return editor


def at(editor: ImageEditor, x: float, y: float) -> dict[str, int]:
    editor.update()
    across, down = editor.to_view(x, y)
    return {"x": round(across), "y": round(down)}


def drag(editor: ImageEditor, start: tuple[float, float], *path: tuple[float, float]) -> None:
    editor.stage.event_generate("<ButtonPress-1>", **at(editor, *start))
    for point in path:
        editor.stage.event_generate("<B1-Motion>", state=0x100, **at(editor, *point))
    editor.stage.event_generate("<ButtonRelease-1>", **at(editor, *(path[-1] if path else start)))
    editor.update()


def key(editor: ImageEditor, sequence: str) -> None:
    editor.stage.focus_force()
    editor.update()
    editor.stage.event_generate(sequence)
    editor.update()


def big(root: tk.Tk, tmp_path: Path) -> ImageEditor:
    return show(root, picture(tmp_path / "big.png", 600, 400))


def test_saving_without_changes_keeps_every_pixel(tk_root: tk.Tk, tmp_path: Path, engine: str) -> None:
    editor = show(tk_root, picture(tmp_path / "in.png"))
    assert editor.size == (W, H) and not editor.modified
    editor.save(tmp_path / "out.png")
    width, height, pixels = saved(tmp_path / "out.png")
    assert (width, height) == (W, H) and all(pixels[y][x] == colour(x, y) for y in range(H) for x in range(W))
    assert not list(tmp_path.glob("*.part"))


def test_a_blocked_out_area_is_gone_from_the_file(tk_root: tk.Tk, tmp_path: Path, engine: str) -> None:
    editor = show(tk_root, picture(tmp_path / "in.png"))
    editor.add("blackout", [(10.5, 5.5), (29.2, 19.2)])  # partly covered pixels go too
    editor.save(tmp_path / "out.png")
    _w, _h, pixels = saved(tmp_path / "out.png")
    for y in range(H):
        for x in range(W):
            inside = 10 <= x < 30 and 5 <= y < 20
            assert pixels[y][x] == (b"\x00\x00\x00\xff" if inside else colour(x, y)), (x, y)


def test_blur_leaves_only_averages(tk_root: tk.Tk, tmp_path: Path, engine: str) -> None:
    editor = show(tk_root, picture(tmp_path / "in.png"))
    editor.add("blur", [(0, 0), (24, 24)], width=3)  # cells of 12 pixels
    editor.save(tmp_path / "out.png")
    _w, _h, pixels = saved(tmp_path / "out.png")
    for left in (0, 12):
        for top in (0, 12):
            cell = {pixels[y][x] for y in range(top, top + 12) for x in range(left, left + 12)}
            assert cell == {bytes((round(50 + (left + 5.5) * 3), round(50 + (top + 5.5) * 5), 200, 255))}
    assert pixels[30][30] == colour(30, 30)


def test_marks_are_drawn_where_they_are(tk_root: tk.Tk, tmp_path: Path, engine: str) -> None:
    editor = show(tk_root, picture(tmp_path / "in.png"))
    editor.add("rectangle", [(5, 5), (25, 25)], colour="#ff0000", width=2)
    editor.add("ellipse", [(30, 5), (50, 25)], colour="#00ff00", width=2)
    editor.add("arrow", [(5, 35), (40, 35)], colour="#ff0000", width=2)
    editor.add("pen", [(55, 2), (55, 20), (58, 30)], colour="#ff0000", width=3)
    editor.add("highlighter", [(2, 30), (20, 30)], colour="#ffff00", width=1)
    editor.save(tmp_path / "out.png")
    _w, _h, pixels = saved(tmp_path / "out.png")
    red = b"\xff\x00\x00\xff"
    assert pixels[5][15] == red and pixels[15][15] == colour(15, 15)  # the edge, not the middle
    assert pixels[5][40] == b"\x00\xff\x00\xff" and pixels[15][40] == colour(40, 15) and pixels[5][30] == colour(30, 5)
    assert pixels[35][20] == red and pixels[33][33] == red and pixels[33][20] == colour(20, 33)  # shaft and head
    assert pixels[10][55] == red
    marked, plain = pixels[30][10], colour(10, 30)
    assert marked[0] == plain[0] and marked[1] == plain[1] and marked[2] == 0  # yellow takes the blue, the rest stays


@pytest.mark.parametrize(("turns", "flips", "size", "corner"), [
    (1, (), (H, W), (0, H - 1)), (2, (), (W, H), (W - 1, H - 1)), (3, (), (H, W), (W - 1, 0)),
    (0, (False,), (W, H), (W - 1, 0)), (0, (True,), (W, H), (0, H - 1)), (1, (False,), (H, W), (0, 0))])
def test_turning_and_flipping_move_the_pixels(tk_root: tk.Tk, tmp_path: Path, turns: int, flips: tuple[bool, ...],
                                              size: tuple[int, int], corner: tuple[int, int]) -> None:
    editor = show(tk_root, picture(tmp_path / "in.png"))
    editor.rotate(turns)
    for vertical in flips:
        editor.flip(vertical)
    editor.save(tmp_path / "out.png")
    width, height, pixels = saved(tmp_path / "out.png")
    assert (width, height) == size == editor.size
    assert pixels[0][0] == colour(*corner)  # the pixel of the picture that is now at the top left
    # and the place on the screen agrees with the file
    x, y = editor.to_view(corner[0] + 0.5, corner[1] + 0.5)
    assert (x - editor._offset[0], y - editor._offset[1]) == pytest.approx((0.5, 0.5))
    assert editor.from_view(x, y) == pytest.approx((corner[0] + 0.5, corner[1] + 0.5))


def test_turning_a_flipped_picture_still_turns_it_as_shown(tk_root: tk.Tk, tmp_path: Path) -> None:
    editor = show(tk_root, picture(tmp_path / "in.png"))
    editor.flip()  # the top left now shows pixel (W - 1, 0)
    editor.rotate()  # turned to the right, the bottom left comes to the top left: that was pixel (W - 1, H - 1)
    editor.save(tmp_path / "out.png")
    assert saved(tmp_path / "out.png")[2][0][0] == colour(W - 1, H - 1)


def test_cropped_parts_are_not_in_the_file(tk_root: tk.Tk, tmp_path: Path, engine: str) -> None:
    editor = show(tk_root, picture(tmp_path / "in.png"))
    editor.begin_crop()
    editor.update()
    assert editor.cropping == (0, 0, W, H) and editor.crop_bar.winfo_ismapped()
    editor._cropping = (10, 5, 40, 25)
    editor.apply_crop()
    assert editor.size == (30, 20) and editor.tool == "select" and not editor.crop_bar.winfo_ismapped()
    editor.save(tmp_path / "out.png")
    width, height, pixels = saved(tmp_path / "out.png")
    assert (width, height) == (30, 20) and pixels[0][0] == colour(10, 5) and pixels[19][29] == colour(39, 24)


def test_crop_handles_follow_the_pointer_and_the_ratio(tk_root: tk.Tk, tmp_path: Path) -> None:
    editor = big(tk_root, tmp_path)
    editor.tool = "crop"
    drag(editor, (0, 0), (100, 50))
    assert editor.cropping == pytest.approx((100, 50, 600, 400), abs=2)
    drag(editor, (300, 200), (250, 180))  # inside: the box moves and keeps its size
    assert editor.cropping == pytest.approx((50, 30, 550, 380), abs=3)
    editor.ratio = "1:1"
    left, top, right, bottom = editor.cropping
    assert right - left == bottom - top == 350
    drag(editor, (right, bottom), (900, 900))
    left, top, right, bottom = editor.cropping
    assert right - left == bottom - top and right <= 600 and bottom <= 400
    drag(editor, (right, (top + bottom) / 2), (left + 100, (top + bottom) / 2))
    left, top, right, bottom = editor.cropping
    assert right - left == bottom - top == pytest.approx(100, abs=2)
    editor.cancel_crop()
    assert editor.size == (600, 400) and not editor.modified


def test_the_ratio_is_of_the_picture_as_shown(tk_root: tk.Tk, tmp_path: Path) -> None:
    editor = big(tk_root, tmp_path)
    editor.rotate()
    editor.tool = "crop"
    editor.ratio_box.set("16:9")
    editor.apply_button.invoke()
    width, height = editor.size
    assert width / height == pytest.approx(16 / 9, abs=0.02)


def test_drawing_with_the_pointer_and_changing_it_later(tk_root: tk.Tk, tmp_path: Path, engine: str) -> None:
    editor = big(tk_root, tmp_path)
    seen: list[int] = []
    editor.on_change = lambda marks: seen.append(len(marks))
    editor.tools.event_generate("<ButtonRelease-1>", x=editor.tools.px(32) * 3 + 5, y=10)  # the rectangle
    assert editor.tool == "rectangle"
    drag(editor, (100, 100), (200, 150), (300, 200))
    mark, = editor.annotations
    assert mark.kind == "rectangle" and mark.bounds() == pytest.approx((100, 100, 300, 200), abs=2) and seen[-1] == 1
    drag(editor, (400, 300))  # a click draws nothing
    assert len(editor.annotations) == 1
    editor.tool = "select"
    drag(editor, (150, 100), (170, 130))
    moved = editor.selected
    assert moved is not None and moved.bounds() == pytest.approx((120, 130, 320, 230), abs=3)
    drag(editor, (320, 230), (400, 300))  # its bottom right handle
    assert editor.selected is not None and editor.selected.bounds() == pytest.approx((120, 130, 400, 300), abs=3)
    editor.colours.event_generate("<ButtonRelease-1>", x=editor.colours.px(32) * 4 + 5, y=10)
    assert editor.selected.colour == imageeditor.COLOURS[4][1]
    assert len(editor.history) == 4
    for _ in range(3):
        key(editor, "<Control-z>")
    assert editor.annotations == (mark,)
    key(editor, "<Control-z>")
    assert editor.annotations == () and not editor.modified
    key(editor, "<Control-y>")
    assert editor.annotations == (mark,) and editor.modified
    key(editor, "<Control-Z>")
    assert editor.annotations[0].bounds() == pytest.approx((120, 130, 320, 230), abs=3)


def test_freehand_follows_the_path_and_stays_on_the_picture(tk_root: tk.Tk, tmp_path: Path) -> None:
    editor = big(tk_root, tmp_path)
    editor.tool = "pen"
    drag(editor, (100, 100), (200, 120), (300, 90), (900, 500))
    mark, = editor.annotations
    assert len(mark.points) == 4 and mark.points[-1] == (600, 400)


def test_everything_from_the_keys(tk_root: tk.Tk, tmp_path: Path) -> None:
    editor = big(tk_root, tmp_path)
    editor.tools.focus_force()
    editor.update()
    for _ in range(3):
        editor.tools.event_generate("<Right>")
    assert editor.tool == "rectangle"
    key(editor, "<Return>")
    mark = editor.selected
    assert mark is not None and mark.bounds() == (225, 150, 375, 250) and editor.tool == "select"
    for sequence in ("<Right>", "<Right>", "<Shift-Down>"):
        key(editor, sequence)
    assert editor.selected.bounds() == (227, 160, 377, 260)
    key(editor, "<Control-Right>")
    assert editor.selected.bounds() == (227, 160, 378, 260)
    key(editor, "<Control-z>")
    key(editor, "<Control-z>")
    assert editor.annotations[0].bounds() == (225, 150, 375, 250)  # the moves in a row were one step
    key(editor, "<Next>")
    assert editor.selected is editor.annotations[0]
    key(editor, "<Delete>")
    assert editor.annotations == ()
    editor.tool = "crop"
    key(editor, "<Control-Left>")
    key(editor, "<Control-Up>")
    key(editor, "<Return>")
    assert editor.size == (599, 399)


def test_keys_move_the_way_the_picture_is_shown(tk_root: tk.Tk, tmp_path: Path) -> None:
    editor = big(tk_root, tmp_path)
    editor.selected = None
    editor.add("rectangle", [(100, 100), (200, 200)])
    editor.rotate()
    editor.selected = editor.annotations[0]
    editor.update()
    before = editor.to_view(*editor.selected.points[0])
    key(editor, "<Shift-Right>")
    after = editor.to_view(*editor.selected.points[0])
    assert after[0] - before[0] == pytest.approx(10 * editor._scale) and after[1] == pytest.approx(before[1])


def test_text_is_typed_in_place_and_edited(tk_root: tk.Tk, tmp_path: Path) -> None:
    pytest.importorskip("PIL")
    editor = big(tk_root, tmp_path)
    editor.tool = "text"
    drag(editor, (100, 100))
    assert editor.entry is not None
    editor.entry.insert(0, "Total")
    editor.entry.event_generate("<Return>")
    mark, = editor.annotations
    assert mark.text == "Total" and editor.entry is None
    editor.save(tmp_path / "out.png")
    _w, _h, pixels = saved(tmp_path / "out.png")
    red = [(x, y) for y in range(400) for x in range(600) if pixels[y][x][:3] == b"\xe5\x48\x4d"]
    assert red and min(x for x, _y in red) >= 99 and min(y for _x, y in red) >= 99
    editor.tool = "select"
    editor.selected = mark
    key(editor, "<Return>")
    assert editor.entry is not None and editor.entry.get() == "Total"
    editor.entry.delete(0, "end")
    editor.entry.insert(0, "Sum")
    editor.entry.event_generate("<Escape>")
    assert editor.annotations == (mark,)
    drag(editor, (500, 300))
    editor.tool = "text"
    drag(editor, (400, 300))
    editor.entry.event_generate("<Return>")  # nothing typed, nothing added
    assert len(editor.annotations) == 1


def test_without_pillow_text_is_off_and_says_why(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    without_pillow(monkeypatch)
    editor = show(tk_root, picture(tmp_path / "in.png"))
    assert editor.tools.off == {"text"} and "Pillow" in editor.tools.names["text"]
    for call in (lambda: editor.add("text", [(1, 1)], text="a"), lambda: setattr(editor, "tool", "text")):
        with pytest.raises(imaging.MissingPillow, match="Pillow"):
            call()
    jpeg = tmp_path / "photo.jpg"
    jpeg.write_bytes(b"\xff\xd8\xff\xe0" + bytes(100))
    with pytest.raises(imaging.MissingPillow, match="only PNG and GIF"):
        editor.load(jpeg)
    assert editor.size == (W, H)  # what was open stays


def test_a_photo_image_and_transparency(tk_root: tk.Tk, tmp_path: Path, engine: str) -> None:
    clear = tmp_path / "clear.png"
    clear.write_bytes(paint.png(4, 4, [bytes((255, 0, 0, 255)) * 2 + bytes((0, 0, 0, 0)) * 2] * 4))
    editor = show(tk_root, clear)
    editor.save(tmp_path / "out.png")
    pixel = saved(tmp_path / "out.png")[2][0][3]
    assert pixel == (b"\x00\x00\x00\x00" if engine == "pillow" else b"\xff\xff\xff\xff")
    editor.load(tk.PhotoImage(master=tk_root, file=str(picture(tmp_path / "in.png"))))
    assert editor.size == (W, H)
    editor.load(None)
    editor.update()
    assert editor.size == (0, 0) and editor.stage.find_withtag("empty")


def test_a_jpeg_stands_as_the_camera_held_it(tk_root: tk.Tk, tmp_path: Path) -> None:
    image = pytest.importorskip("PIL.Image")
    photo = image.new("RGB", (40, 20), "#336699")
    exif = image.Exif()
    exif[0x0112] = 6  # turned
    photo.save(tmp_path / "p.jpg", exif=exif)
    editor = show(tk_root, tmp_path / "p.jpg")
    assert editor.size == (20, 40)
    editor.load(photo)
    assert editor.size == (40, 20)


@pytest.mark.parametrize(("content", "words"), [
    (b"", "cannot read|only PNG"), (b"not a picture at all", "cannot read|only PNG"),
    (huge_png(), "too large"),
    (b"GIF89a" + struct.pack("<HH", 60000, 60000) + bytes(20), "too large|cannot read")])
def test_bad_files_say_why_and_change_nothing(tk_root: tk.Tk, tmp_path: Path, engine: str, content: bytes, words: str) -> None:
    editor = show(tk_root, picture(tmp_path / "in.png"))
    bad = tmp_path / "bad.png"
    bad.write_bytes(content)
    with pytest.raises(imaging.ImagingError, match=words):
        editor.load(bad)
    with pytest.raises(imaging.ImagingError):
        editor.load(tmp_path / "missing.png")
    assert editor.size == (W, H)


def test_bad_arguments(tk_root: tk.Tk, tmp_path: Path) -> None:
    editor = show(tk_root, picture(tmp_path / "in.png"))
    for call, words in (
            (lambda: editor.add("circle", [(0, 0), (1, 1)]), "kind"), (lambda: editor.add("arrow", [(0, 0)]), "points"),
            (lambda: editor.add("arrow", [(0, 0), (float("nan"), 1)]), "near"), (lambda: editor.add("arrow", [(0, 0), (1e9, 1)]), "near"),
            (lambda: editor.add("arrow", [(0, 0), (1, 1)], colour="red"), "colour"),
            (lambda: editor.add("arrow", [(0, 0), (1, 1)], width=-1), "width"), (lambda: editor.add("pen", [1, 2]), "pairs"),
            (lambda: setattr(editor, "tool", "lasso"), "tool"), (lambda: setattr(editor, "ratio", "5:1"), "ratio"),
            (lambda: setattr(editor, "colour", None), "colour"), (lambda: editor.load(7), "source"),
            (lambda: editor.remove(imageeditor.Annotation("arrow", ((0, 0), (1, 1)))), "not on the picture")):
        with pytest.raises(ValueError, match=words):
            call()
    assert editor.annotations == () and not editor.modified


def test_disabled_and_no_picture(tk_root: tk.Tk, tmp_path: Path) -> None:
    editor = show(tk_root, None)
    assert editor.stage.find_withtag("empty")
    drag_events = ("<ButtonPress-1>", "<ButtonRelease-1>")
    for sequence in drag_events:
        editor.stage.event_generate(sequence, x=5, y=5)
    key(editor, "<Return>")
    editor.rotate()
    with pytest.raises(ValueError, match="no picture"):
        editor.save(tmp_path / "x.png")
    editor.load(picture(tmp_path / "in.png"))
    editor.configure(state="disabled")
    editor.tool = "rectangle"
    drag(editor, (5, 5), (30, 30))
    editor.rotate()
    key(editor, "<Return>")
    assert editor.annotations == () and editor.size == (W, H)
    assert editor.tools.state == "disabled" and editor.stage.find_withtag("veil")
    editor.configure(state="normal")
    drag(editor, (5, 5), (30, 30))
    assert len(editor.annotations) == 1


@pytest.mark.parametrize(("style", "mode", "contrast"), [("modern", "dark", "normal"), ("win95", "light", "normal"),
                                                         ("beos", "light", "normal"), ("modern", "light", "high")])
def test_styles_scale_and_a_clean_end(tk_root: tk.Tk, tmp_path: Path, style: str, mode: str, contrast: str) -> None:
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda kind, error, trace: errors.append(error)  # type: ignore[method-assign]
    tk_root.tk.call("tk", "scaling", 2.0)
    theme.attach(tk_root, {"style": style, "mode": mode, "contrast": contrast})
    editor = show(tk_root, picture(tmp_path / "in.png"))
    editor.add("rectangle", [(5, 5), (20, 20)])
    editor.selected = editor.annotations[0]
    editor.tool = "crop"
    editor.update()
    theme.get(tk_root).set_mode("light")
    editor.tool = "select"
    editor.destroy()
    for _ in range(5):
        tk_root.update()
    assert errors == []


@pytest.mark.skipif(not imageeditor.has_pillow(), reason="16-bit pictures need Pillow")
def test_a_16_bit_picture_keeps_its_shades(tk_root: tk.Tk, tmp_path: Path) -> None:
    from PIL import Image

    Image.new("I;16", (8, 8), 20000).save(tmp_path / "grey16.png")
    editor = ImageEditor(tk_root, tmp_path / "grey16.png")
    assert editor.render()[2][:4] == bytes((78, 78, 78, 255))


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such permissions")
def test_saving_over_a_private_file_keeps_it_private(tk_root: tk.Tk, tmp_path: Path) -> None:
    target = tmp_path / "shot.png"
    target.write_bytes(b"old")
    target.chmod(0o600)
    photo = tk.PhotoImage(master=tk_root, width=8, height=8)
    photo.put("#336699", to=(0, 0, 8, 8))
    ImageEditor(tk_root, photo).save(target)
    assert target.stat().st_mode & 0o777 == 0o600
