"""AnimatedImage: reading GIF files, composing their frames, playing, stepping and stopping."""

from __future__ import annotations

import io
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from tkraft import animation, imaging, theme
from tkraft.animation import AnimatedImage, read_gif

# palette of every file made here
RED, GREEN, BLUE, WHITE = range(4)
COLOURS = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]


def lzw(pixels: list[int]) -> bytes:
    """GIF image data for colours 0 to 3, uncompressed: a clear code before every pixel."""
    codes = [code for pixel in pixels for code in (4, pixel)] + [5]
    value = sum(code << (3 * place) for place, code in enumerate(codes))
    raw = value.to_bytes((3 * len(codes) + 7) // 8, "little")
    return b"\x02" + b"".join(bytes([len(raw[i:i + 255])]) + raw[i:i + 255] for i in range(0, len(raw), 255)) + b"\0"


def frame(pixels: list[int], x: int, y: int, width: int, height: int, delay: int = 10, disposal: int = 0, clear: int | None = None) -> bytes:
    control = bytes([0x21, 0xF9, 4, disposal << 2 | (clear is not None)]) + delay.to_bytes(2, "little") + bytes([clear or 0, 0])
    place = b"".join(number.to_bytes(2, "little") for number in (x, y, width, height))
    return control + b"," + place + b"\0" + lzw(pixels)


def gif(*frames: bytes, width: int = 8, height: int = 6, loops: int | None = 0) -> bytes:
    screen = width.to_bytes(2, "little") + height.to_bytes(2, "little") + bytes([0x91, 0, 0])
    again = b"" if loops is None else b"!\xff\x0bNETSCAPE2.0\x03\x01" + loops.to_bytes(2, "little") + b"\0"
    return b"GIF89a" + screen + bytes(value for colour in COLOURS for value in colour) + again + b"".join(frames) + b";"


def full(colour: int, **options: Any) -> bytes:
    return frame([colour] * 48, 0, 0, 8, 6, **options)


def patch(colour: int, x: int, y: int, **options: Any) -> bytes:
    return frame([colour] * 4, x, y, 2, 2, **options)


def show(root: tk.Tk, source: Any = None, **options: Any) -> AnimatedImage:
    root.deiconify()
    view = AnimatedImage(root, source, **options)
    view.pack(fill="both", expand=True)
    root.update()
    return view


def pixels(image: tk.PhotoImage) -> str:
    """The picture as rows of letters; a dot is a pixel with nothing on it."""
    return "/".join("".join("." if image.transparency_get(x, y) else "RGBW"[COLOURS.index(image.get(x, y))]  # type: ignore[arg-type]
                            for x in range(image.width())) for y in range(image.height()))


def expected(under: str, *patches: tuple[str, int, int]) -> str:
    rows = [[under] * 8 for _ in range(6)]
    for letter, left, top in patches:
        for y in range(top, top + 2):
            for x in range(left, left + 2):
                rows[y][x] = letter
    return "/".join("".join(row) for row in rows)


def wait(root: tk.Tk, condition: Any, turns: int = 400) -> None:
    """Run the event loop until ``condition()``; a delay of its own gives the player's timer its turn."""
    for _ in range(turns):
        root.update()
        if condition():
            return
        done = tk.BooleanVar(root)
        root.after(25, done.set, True)
        root.wait_variable(done)
    raise AssertionError("it did not happen")


PARTIAL = gif(full(RED), patch(GREEN, 1, 1, disposal=1), patch(BLUE, 4, 2, disposal=2), patch(WHITE, 6, 0, disposal=3),
              patch(GREEN, 0, 4), frame([GREEN, BLUE, BLUE, GREEN], 3, 3, 2, 2, clear=BLUE))
COMPOSED = [
    expected("R"),
    expected("R", ("G", 1, 1)),
    expected("R", ("G", 1, 1), ("B", 4, 2)),
    expected("R", ("G", 1, 1), (".", 4, 2), ("W", 6, 0)),  # the blue place was cleared after its frame
    expected("R", ("G", 1, 1), (".", 4, 2), ("G", 0, 4)),  # the white one was put back
]


def test_partial_frames_are_composed_and_disposed_of_in_any_order_of_steps(tk_root: tk.Tk) -> None:
    last = [list(row) for row in COMPOSED[-1].split("/")]
    last[3][3] = last[4][4] = "G"  # the transparent pixels of the last patch keep what is there
    wanted = [*COMPOSED, "/".join("".join(row) for row in last)]
    view = show(tk_root, PARTIAL, autoplay=False)
    assert view.frame_count == 6 and view.image_size == (8, 6)
    for index in (0, 1, 2, 3, 4, 5, 2, 4, 1, 3, 0, 5):
        view.seek(index)
        assert pixels(view.picture) == wanted[index], index


def test_a_frame_that_reaches_past_the_screen_is_cut(tk_root: tk.Tk) -> None:
    view = show(tk_root, gif(full(RED), patch(GREEN, 7, 5), patch(BLUE, 20, 20, disposal=3), patch(WHITE, 0, 0)), autoplay=False)
    view.seek(3)
    assert view.image_size == (8, 6)
    rows = [list("R" * 8) for _ in range(6)]
    rows[5][7] = "G"
    rows[0][0] = rows[0][1] = rows[1][0] = rows[1][1] = "W"
    assert pixels(view.picture) == "/".join("".join(row) for row in rows)


def test_delays_and_loop_count_are_read_from_the_file() -> None:
    read = read_gif(gif(full(RED, delay=0), full(GREEN, delay=1), full(BLUE, delay=2), full(RED, delay=250), loops=7))
    assert [found.delay for found in read.frames] == [100, 100, 20, 2500]
    assert read.loops == 7 and not read.truncated
    assert read_gif(gif(full(RED), loops=None)).loops is None


def test_pillow_and_tk_agree_on_a_file_written_by_pillow(tk_root: tk.Tk) -> None:
    image_module = pytest.importorskip("PIL.Image")
    draw = pytest.importorskip("PIL.ImageDraw")
    sequence = pytest.importorskip("PIL.ImageSequence")
    frames = []
    for number in range(30):  # longer than the gap between two snapshots
        picture = image_module.new("RGB", (40, 30), (255, 255, 255))
        draw.Draw(picture).rectangle((number, number % 7, number + 9, number % 7 + 9), fill=(255, 0, 0) if number % 2 else (0, 0, 255))
        frames.append(picture)
    out = io.BytesIO()
    frames[0].save(out, "GIF", save_all=True, append_images=frames[1:], duration=40, loop=0, optimize=True)
    theirs = [picture.convert("RGB").tobytes() for picture in sequence.Iterator(image_module.open(out))]
    view = show(tk_root, out.getvalue(), autoplay=False)
    assert view.frame_count == 30
    for index in [*range(30), 27, 9, 20, 3, 29, 0]:
        view.seek(index)
        ours = bytes(part for y in range(30) for x in range(40) for part in view.picture.get(x, y))  # type: ignore[union-attr]
        assert ours == theirs[index], index


def test_it_plays_round_and_stops_after_the_loop_count(tk_root: tk.Tk) -> None:
    view = show(tk_root, gif(full(RED, delay=2), full(GREEN, delay=2), full(BLUE, delay=2), loops=1), autoplay=False)
    seen: list[int] = []
    real = view._go

    def watched(index: int) -> bool:
        seen.append(index)
        return real(index)

    view._go = watched  # type: ignore[method-assign]
    view.play()
    wait(tk_root, lambda: not view.playing)
    assert seen == [1, 2, 0, 1, 2]  # one loop count means two runs
    assert view.value == 2 and pixels(view.picture) == expected("B")
    view.play()  # from the start again
    assert view.playing and view.value == 0


def test_a_file_without_a_loop_count_plays_once_and_zero_plays_on(tk_root: tk.Tk) -> None:
    view = show(tk_root, gif(full(RED, delay=2), full(GREEN, delay=2), loops=None))
    wait(tk_root, lambda: not view.playing)
    assert view.value == 1
    view.load(gif(full(RED, delay=2), full(GREEN, delay=2), loops=0))
    changes = []
    for _ in range(5):
        now = view.value
        wait(tk_root, lambda now=now: view.value != now)
        changes.append(view.value)
    assert changes == [1, 0, 1, 0, 1] and view.playing


def test_nothing_runs_while_it_is_hidden_disabled_or_paused(tk_root: tk.Tk) -> None:
    holder = tk.Frame(tk_root)
    view = AnimatedImage(holder, gif(full(RED, delay=2), full(GREEN, delay=2)))
    view.pack()
    tk_root.deiconify()
    tk_root.update()
    assert view.playing and view._timer is None  # its parent is not shown
    holder.pack()
    wait(tk_root, lambda: view._timer is not None)
    holder.pack_forget()
    wait(tk_root, lambda: view._timer is None)
    now = view.value
    for _ in range(5):
        tk_root.update()
    assert view.value == now and view.playing
    holder.pack()
    wait(tk_root, lambda: view.value != now)
    view.configure(state="disabled")
    assert view._timer is None
    view.configure(state="normal")
    assert view._timer is not None
    view.pause()
    assert view._timer is None and not view.playing


def test_keys_play_pause_and_step(tk_root: tk.Tk) -> None:
    view = show(tk_root, gif(full(RED), full(GREEN), full(BLUE)), autoplay=False)
    seen: list[int] = []
    view.on_change = seen.append
    view.focus_force()
    tk_root.update()
    assert view.find_withtag("ring")

    def key(name: str) -> None:
        view.event_generate(name)
        tk_root.update()

    key("<Right>")
    key("<Right>")
    key("<Right>")
    key("<Left>")
    key("<Home>")
    key("<End>")
    assert seen == [1, 2, 0, 2, 0, 2]
    key("<space>")
    assert view.playing
    key("<space>")
    assert not view.playing
    view.configure(state="disabled")
    key("<Right>")
    key("<space>")
    assert view.value == 2 and not view.playing and str(view.cget("takefocus")) == "0"


def test_the_picture_keeps_its_size_and_shrinks_into_less(tk_root: tk.Tk) -> None:
    big = gif(frame([RED] * (100 * 60), 0, 0, 100, 60), frame([GREEN] * (100 * 60), 0, 0, 100, 60), width=100, height=60)
    view = show(tk_root, big, autoplay=False)
    shown = view.itemcget(view.find_withtag("picture")[0], "image")
    assert shown == str(view.picture)
    tk_root.geometry("60x60")
    tk_root.update()
    shown = view.itemcget(view.find_withtag("picture")[0], "image")
    assert int(tk_root.tk.call("image", "width", shown)) == 50
    view.step()
    colour = tk_root.tk.call(shown, "get", 25, 15)
    assert tuple(map(int, colour)) == (0, 255, 0)  # the shrunk copy follows the frames


@pytest.mark.parametrize("style", ["modern", "win95", "beos"])
def test_still_pictures_and_every_style(tk_root: tk.Tk, tmp_path: Path, style: str) -> None:
    theme.attach(tk_root, {"style": style, "mode": "dark"})
    still = tk.PhotoImage(master=tk_root, width=12, height=9)
    still.put("#ff0000", to=(0, 0, 12, 9))
    still.write(tmp_path / "still.png", format="png")
    view = show(tk_root, tmp_path / "still.png")
    assert view.frame_count == 1 and not view.animated and not view.playing and view.image_size == (12, 9)
    view.play()
    view.step()
    assert not view.playing and view.value == 0
    assert view.find_withtag("picture")
    view.load(gif(full(BLUE)))
    assert view.frame_count == 1 and pixels(view.picture) == expected("B")
    view.load(None)
    tk_root.update()
    assert view.frame_count == 0 and view.picture is None and not view.find_withtag("picture")


def test_bad_files_are_refused_and_the_old_picture_stays(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    view = show(tk_root, gif(full(RED)))
    huge = b"GIF89a\xff\xff\xff\xff\x00\x00\x00" + b",\0\0\0\0\x01\0\x01\0\0" + lzw([0]) + b";"
    for bad in (b"", b"plain text", gif(), huge, b"GIF89a\x08\0", b"\x89PNG\r\n\x1a\n" + b"\0" * 8 + b"\xff" * 8, tmp_path / "missing.gif"):
        with pytest.raises(imaging.ImagingError):
            view.load(bad)
    monkeypatch.setattr(animation, "MAX_BYTES", 20)
    with pytest.raises(imaging.ImagingError, match="larger than"):
        view.load(gif(full(RED)))
    assert pixels(view.picture) == expected("R")
    for wrong in (5, -1, 1.5):
        with pytest.raises(ValueError):
            view.seek(wrong)  # type: ignore[arg-type]


def test_a_cut_off_file_plays_the_whole_frames_and_says_so(tk_root: tk.Tk) -> None:
    whole = gif(full(RED), full(GREEN), full(BLUE))
    view = show(tk_root, whole[:-30], autoplay=False)
    assert view.frame_count == 2 and "cut off" in view.error
    view.step()
    assert pixels(view.picture) == expected("G")
    view.load(whole)
    assert view.error == ""


def test_a_damaged_frame_stops_the_player_and_is_reported(tk_root: tk.Tk) -> None:
    damaged = frame([GREEN] * 48, 0, 0, 8, 6, delay=2).replace(lzw([GREEN] * 48), b"\x0d\x01\x00\x00")  # no such code size
    view = show(tk_root, gif(full(RED, delay=2), damaged))
    wait(tk_root, lambda: not view.playing)
    assert "frame 2" in view.error


def test_destroying_a_playing_picture_leaves_nothing_behind(tk_root: tk.Tk) -> None:
    before = len(tk_root.tk.splitlist(tk_root.tk.call("after", "info")))
    view = show(tk_root, gif(full(RED, delay=2), full(GREEN, delay=2)))
    assert view._timer is not None
    view.destroy()
    tk_root.update()
    assert len(tk_root.tk.splitlist(tk_root.tk.call("after", "info"))) <= before


def long_gif() -> bytes:
    """41 frames of 2 by 2: red all over, then a patch that is green in odd frames and blue in even ones."""
    return gif(full(RED), *(patch(GREEN if n % 2 else BLUE, n % 4, 0, disposal=2 if n % 5 == 0 else 1) for n in range(1, 41)))


def counted(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Every frame composed from now on; a chunk has room for two."""
    seen: list[int] = []
    real = AnimatedImage._advance

    def advance(view: AnimatedImage) -> None:
        real(view)
        seen.append(view._index)

    monkeypatch.setattr(AnimatedImage, "_advance", advance)
    monkeypatch.setattr(animation, "CHUNK_PIXELS", 2 * animation.FRAME_OVERHEAD + 100)
    return seen


def test_a_long_seek_is_composed_in_chunks(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    view = show(tk_root, long_gif(), autoplay=False)
    view.seek(40)
    straight = pixels(view.picture)
    view.seek(0)
    view._snapshots.clear()
    seen = counted(monkeypatch)
    told: list[int] = []
    view.watch(lambda *_a: told.append(view.value))
    view.seek(40)
    assert len(seen) == 2 and view.value == 40 and told == [40]  # asked for at once, composed bit by bit
    wait(tk_root, lambda: len(seen) == 40)
    assert pixels(view.picture) == straight


def test_a_newer_seek_replaces_the_one_under_way(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    view = show(tk_root, long_gif(), autoplay=False)
    seen = counted(monkeypatch)
    view.seek(40)
    view.seek(3)
    wait(tk_root, lambda: view._index == 3 and view._target is None)
    for _ in range(50):
        tk_root.update()
    assert view.value == 3 and max(seen) <= 3 and len(seen) <= 5


def test_destroying_ends_a_seek(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    view = show(tk_root, long_gif(), autoplay=False)
    seen = counted(monkeypatch)
    view.seek(40)
    view.destroy()
    done = len(seen)
    for _ in range(50):
        tk_root.after(2)
        tk_root.update()
    assert len(seen) == done == 2


def test_a_step_that_needs_too_many_pixels_is_refused(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    view = show(tk_root, long_gif(), autoplay=False)
    monkeypatch.setattr(animation, "MAX_REBUILD_PIXELS", 5 * animation.FRAME_OVERHEAD + 100)
    view.seek(40)
    assert view.value == 0 and "too far" in view.error
    view.seek(3)
    assert view.value == 3


def test_frames_too_large_to_play_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(animation, "MAX_FRAME_PIXELS", 40)
    with pytest.raises(imaging.ImagingError, match="too large to play"):
        read_gif(gif(full(RED), full(BLUE)))
    assert len(read_gif(gif(full(RED))).frames) == 1  # a still picture only has the limit of pictures
