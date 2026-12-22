"""ImageView: zoom at the pointer, fit, moving, turning, both ways of drawing, large and broken files."""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from tkraft import imageview, imaging, theme
from tkraft.imageview import ImageView, TkPicture, turn_pixels

RED, GREEN, BLUE, WHITE = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)
GIVE_UP = 20.0


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    """A visible window; a test fails when a callback raised."""
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("420x340+0+0")
    tk_root.update()
    yield tk_root
    assert errors == []


@pytest.fixture(params=["pillow", "tk"])
def engine(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Both ways of drawing: with Pillow, and as if it were not installed."""
    if request.param == "pillow":
        pytest.importorskip("PIL")
    else:
        without_pillow(monkeypatch)
    return str(request.param)


def without_pillow(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> Any:
        raise imaging.MissingPillow("no Pillow")

    monkeypatch.setattr(imaging, "pillow", missing)


def quarters(screen: tk.Tk, width: int = 40, height: int = 20) -> tk.PhotoImage:
    """Red and green above blue and white."""
    photo = tk.PhotoImage(master=screen, width=width, height=height)
    for colour, x, y in (("#ff0000", 0, 0), ("#00ff00", 1, 0), ("#0000ff", 0, 1), ("#ffffff", 1, 1)):
        photo.put(colour, to=(x * width // 2, y * height // 2, (x + 1) * width // 2, (y + 1) * height // 2))
    return photo


def wait(view: ImageView, until: Callable[[], bool] | None = None) -> None:
    ends = time.monotonic() + GIVE_UP
    while view.loading if until is None else not until():
        assert time.monotonic() < ends, "the picture never came"
        view.update()
        time.sleep(0.002)
    view.update()


def make(screen: tk.Tk, source: Any = None, **options: Any) -> ImageView:
    view = ImageView(screen, source, **options)
    view.pack(fill="both", expand=True)
    screen.update()
    wait(view)
    return view


def saved(screen: tk.Tk, folder: Path, **size: int) -> str:
    path = folder / "quarters.png"
    quarters(screen, **size).write(str(path), format="png")
    return str(path)


def tile(view: ImageView) -> tk.PhotoImage:
    view.update()
    assert view.stage._tile is not None
    return view.stage._tile[1]


def corners(view: ImageView) -> tuple[Any, ...]:
    shown = tile(view)
    right, bottom = shown.width() - 2, shown.height() - 2
    return shown.get(1, 1), shown.get(right, 1), shown.get(1, bottom), shown.get(right, bottom)


def key(view: ImageView, name: str) -> None:
    view.stage.focus_force()
    view.stage.event_generate(f"<{name}>")
    view.update()


def wheel(view: ImageView, x: int, y: int, up: bool = True) -> None:
    view.stage.event_generate("<Button-4>" if up else "<Button-5>", x=x, y=y)
    view.update()


# -- drawing -------------------------------------------------------------------------------------------


def test_turning_and_mirroring_show_every_corner_where_it_belongs(screen: tk.Tk, engine: str, tmp_path: Path) -> None:
    view = make(screen, saved(screen, tmp_path))
    assert view.error == "" and corners(view) == (RED, GREEN, BLUE, WHITE)
    key(view, "r")
    assert (tile(view).width(), tile(view).height()) == (20, 40) and corners(view) == (BLUE, RED, WHITE, GREEN)
    key(view, "m")
    assert corners(view) == (RED, BLUE, GREEN, WHITE)
    key(view, "r")
    assert corners(view) == (GREEN, RED, WHITE, BLUE), "it turns right as the person sees it, also when mirrored"
    key(view, "m")
    key(view, "R")
    key(view, "R")
    assert corners(view) == (WHITE, BLUE, GREEN, RED)


@pytest.mark.parametrize("turns", [0, 1, 2, 3])
@pytest.mark.parametrize("mirrored", [False, True])
def test_a_part_of_a_turned_picture_is_the_same_part_that_the_whole_shows(screen: tk.Tk, engine: str, tmp_path: Path, turns: int, mirrored: bool) -> None:
    """The visible part is cut before turning: its pixels must be those of the whole picture at that place."""
    photo = tk.PhotoImage(master=screen, width=60, height=44)
    for x in range(0, 60, 2):
        for y in range(0, 44, 2):
            photo.put(f"#{x * 4:02x}{y * 5:02x}{(x * y) % 256:02x}", to=(x, y, x + 2, y + 2))
    path = str(tmp_path / "many.png")
    photo.write(path, format="png")
    view = make(screen, path)
    view.turns, view.mirrored = turns, mirrored
    view._arrange()
    whole = tile(view)
    wide, high = view.shown_size
    box = (8, 6, 30, 28)
    assert view.picture is not None
    part = view.picture.part(view, 1.0, view.unturned(box), turns, mirrored, ("#ffffff", "#cccccc"))
    assert (part.width(), part.height()) == (22, 22) and (whole.width(), whole.height()) == (wide, high)
    assert [part.get(x, y) for x in (0, 11, 21) for y in (0, 11, 21)] == [whole.get(8 + x, 6 + y) for x in (0, 11, 21) for y in (0, 11, 21)]


def test_turned_pixels_by_hand() -> None:
    a, b, c, d, e, f = (bytes([number, number + 100, 7]) for number in range(6))
    pixels = a + b + c + d + e + f  # a b c over d e f
    assert turn_pixels(3, 2, pixels, 0, False) == (3, 2, pixels)
    assert turn_pixels(3, 2, pixels, 1, False) == (2, 3, d + a + e + b + f + c)
    assert turn_pixels(3, 2, pixels, 2, False) == (3, 2, f + e + d + c + b + a)
    assert turn_pixels(3, 2, pixels, 3, False) == (2, 3, c + f + b + e + a + d)
    assert turn_pixels(3, 2, pixels, 0, True) == (3, 2, c + b + a + f + e + d)


def test_a_transparent_picture_stands_on_a_checkerboard_that_follows_the_theme(screen: tk.Tk, engine: str, tmp_path: Path) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    photo = tk.PhotoImage(master=screen, width=40, height=40)
    photo.put("#ff0000", to=(0, 0, 8, 40))
    path = str(tmp_path / "clear.png")
    photo.write(path, format="png")
    view = make(screen, path)
    shown = tile(view)
    assert shown.get(2, 2) == RED
    first, second = shown.get(20, 2), shown.get(28, 2)
    assert first != second and WHITE in (first, second) and shown.get(20, 10) == second
    attached.set_mode("dark")
    screen.update()
    assert WHITE not in (tile(view).get(20, 2), tile(view).get(28, 2))


# -- zoom ----------------------------------------------------------------------------------------------


def test_the_wheel_keeps_the_place_under_the_pointer(screen: tk.Tk, engine: str, tmp_path: Path) -> None:
    view = make(screen, saved(screen, tmp_path, width=800, height=600))
    view.zoom = 1
    seen: list[float] = []
    view.on_zoom = seen.append

    def under(x: int, y: int) -> tuple[float, float]:
        return (view.offset[0] + x) / view.zoom, (view.offset[1] + y) / view.zoom

    before = under(100, 70)
    for _turn in range(3):
        wheel(view, 100, 70)
    assert view.zoom > 1.5 and seen[-1] == view.zoom and len(seen) == 3
    assert under(100, 70) == pytest.approx(before, abs=1.5)
    wheel(view, 100, 70, up=False)
    assert view.zoom < seen[-2] and not view.fitted


def test_keys_and_buttons_zoom_and_fit(screen: tk.Tk, engine: str, tmp_path: Path) -> None:
    view = make(screen, saved(screen, tmp_path, width=1000, height=500))
    fitted = view.zoom
    assert view.fitted and view.shown_size[0] <= view._area.winfo_width() and fitted < 0.5
    key(view, "plus")
    assert view.zoom > fitted and view.percent.text == f"{view.zoom:.0%}"
    key(view, "minus")
    assert view.zoom == pytest.approx(fitted)
    key(view, "Key-0")
    assert view.zoom == 1 and view.percent.text == "100%"
    key(view, "f")
    assert view.zoom == fitted
    view.tools[2].invoke()
    assert view.zoom > fitted
    view.tools[3].invoke()
    assert view.zoom == fitted and view.fitted


def test_zoom_has_whole_steps_without_pillow_and_stops_at_the_ends(screen: tk.Tk) -> None:
    view = make(screen, quarters(screen))
    found = []
    for _turn in range(3):
        view.zoom_by(1)
        found.append(view.zoom)
    assert found == [2, 3, 4]
    view.zoom_by(-6)
    assert view.zoom == 1 / 4 and view.shown_size == (10, 5)
    view.zoom = 0.4
    assert view.zoom == 1 / 2
    view.zoom_by(100)
    assert view.zoom == imageview.LARGEST
    view.zoom_by(1)
    assert view.zoom == imageview.LARGEST


def test_fit_follows_the_window_until_the_user_zooms(screen: tk.Tk, engine: str, tmp_path: Path) -> None:
    view = make(screen, saved(screen, tmp_path, width=1000, height=1000))
    small = view.zoom
    screen.geometry("620x640")
    screen.update()
    assert view.zoom > small
    view.zoom = 1
    screen.geometry("420x340")
    screen.update()
    assert view.zoom == 1


# -- moving --------------------------------------------------------------------------------------------


def test_dragging_arrows_and_scroll_bars_move_it_no_further_than_its_edge(screen: tk.Tk, engine: str, tmp_path: Path) -> None:
    view = make(screen, saved(screen, tmp_path, width=900, height=700))
    assert not view.bars["x"].winfo_ismapped() and not view.can_move
    view.zoom = 1
    screen.update()
    assert view.bars["x"].winfo_ismapped() and view.bars["y"].winfo_ismapped()
    view.move_to(100, 100)
    view.stage.event_generate("<ButtonPress-1>", x=50, y=50)
    view.stage.event_generate("<B1-Motion>", x=20, y=10)
    view.stage.event_generate("<ButtonRelease-1>", x=20, y=10)
    assert view.offset == (130, 140)
    key(view, "Left")
    key(view, "Down")
    assert view.offset == (90, 180)
    first = view.bars["x"].get()[0]
    assert first == pytest.approx(90 / 900)
    view._scroll(1, ("moveto", "0.5"))
    assert view.offset[1] == min(350, 700 - view._view[1])
    view.move(99999, 99999)
    assert view.offset == (900 - view._view[0], 700 - view._view[1]) and corners(view)[3] == WHITE
    view.move(-99999, -99999)
    assert view.offset == (0, 0) and corners(view)[0] == RED


def test_ten_thousand_by_eight_thousand_pixels_never_make_a_large_tk_picture(screen: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    image = pytest.importorskip("PIL.Image").new("RGB", (10_000, 8_000), "#ff0000")
    image.paste((0, 0, 255), (9_900, 7_900, 10_000, 8_000))
    made: list[tuple[int, int]] = []

    class Counted(tk.PhotoImage):
        def __init__(self, *args: Any, **options: Any) -> None:
            super().__init__(*args, **options)
            made.append((self.width(), self.height()))

    monkeypatch.setattr(tk, "PhotoImage", Counted)
    view = ImageView(screen, image)
    view.pack(fill="both", expand=True)
    screen.update()
    assert view.shown_size[0] <= view._view[0]
    made.clear()
    for zoom in (0.02, 0.3, 1, 7, 32):
        view.zoom = zoom
        view.move(1e9, 1e9)
        assert tile(view).get(tile(view).width() - 2, tile(view).height() - 2)[2] > 200
        view.rotate()
        screen.update()
        view.rotate(-1)
    room = view._area.winfo_width(), view._area.winfo_height()
    assert made and all(width <= room[0] and height <= room[1] for width, height in made)


def test_nothing_is_drawn_again_when_nothing_changed(screen: tk.Tk, engine: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    view = make(screen, saved(screen, tmp_path))
    drawn: list[int] = []
    part = type(view.picture).part
    monkeypatch.setattr(type(view.picture), "part", lambda *args: drawn.append(1) or part(*args))
    view.stage.focus_force()
    screen.update()
    view.stage.event_generate("<Motion>", x=5, y=5)
    view.fit()
    screen.update()
    assert drawn == []
    view.zoom = 2
    screen.update()
    assert drawn == [1]


# -- loading -------------------------------------------------------------------------------------------


def test_missing_damaged_and_empty_files_say_what_is_wrong(screen: tk.Tk, engine: str, tmp_path: Path) -> None:
    damaged = tmp_path / "damaged.png"
    damaged.write_bytes(b"\x89PNG\r\n\x1a\nnothing")
    (tmp_path / "empty.gif").write_bytes(b"")
    told: list[str] = []
    view = make(screen)
    view.on_load = told.append
    for name, words in (("nowhere.png", "No such file"), ("damaged.png", "damaged"), ("empty.gif", "damaged"), ("", "")):
        view.source = tmp_path / name if name else str(tmp_path)
        wait(view)
        problem = view.stage.itemcget("problem", "text")
        assert view.picture is None and (name or "it is a folder") in problem and words in problem and told[-1] == problem
        assert view.percent.state == "disabled"
    key(view, "plus")
    wheel(view, 5, 5)
    view.source = None
    screen.update()
    assert view.error == "" and not view.stage.find_withtag("problem")


def test_a_jpeg_without_pillow_names_the_package(screen: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    without_pillow(monkeypatch)
    (tmp_path / "photo.jpg").write_bytes(b"\xff\xd8\xff")
    assert "pip install Pillow" in make(screen, tmp_path / "photo.jpg").error


def test_the_newest_source_wins_and_a_destroyed_view_ignores_what_comes(screen: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("PIL")
    path, release = saved(screen, tmp_path), []
    read = imageview.read_with_pillow

    def slow(name: str) -> imageview.PillowPicture:
        ends = time.monotonic() + GIVE_UP
        while name.endswith("slow.png") and not release and time.monotonic() < ends:
            time.sleep(0.002)
        return read(path)

    monkeypatch.setattr(imageview, "read_with_pillow", slow)
    told: list[str] = []
    view = ImageView(screen, "slow.png")
    view.pack()
    view.on_load = told.append
    screen.update()
    assert view.loading and view.picture is None
    wait(view, lambda: view.stage.spinner.wanted)
    assert view.stage.find_all(), "a wait that lasts shows that something is going on"
    view.source = path
    wait(view)
    first = view.picture
    assert told == [""] and first is not None
    release.append(True)
    gone = ImageView(screen, "slow.png")
    gone.destroy()
    for _turn in range(20):
        screen.update()
        time.sleep(0.005)
    assert view.picture is first and told == [""]


def test_a_photo_stands_upright_as_the_camera_held_it(screen: tk.Tk, tmp_path: Path) -> None:
    module = pytest.importorskip("PIL.Image")
    image = module.new("RGB", (40, 20), "#ff0000")
    exif = module.Exif()
    exif[0x0112] = 6
    image.save(tmp_path / "phone.jpg", exif=exif)
    assert make(screen, tmp_path / "phone.jpg").shown_size == (20, 40)


def test_sixteen_bit_grey_keeps_its_shades(screen: tk.Tk) -> None:
    module = pytest.importorskip("PIL.Image")
    view = make(screen, module.new("I;16", (10, 10), 32896))
    assert tile(view).get(5, 5) == (128, 128, 128)


# -- the rest ------------------------------------------------------------------------------------------


def test_the_tool_bar_hides_and_drops_buttons_that_do_not_fit(screen: tk.Tk) -> None:
    view = make(screen, quarters(screen))
    assert all(part.winfo_ismapped() for part in view.tools)
    assert view.stage.tk_focusNext() is view.stage, "the view is the only stop for Tab"
    high = view.stage.winfo_height()
    view.toolbar = False
    screen.update()
    assert view.stage.winfo_height() > high and not view.tools[0].winfo_viewable() and view.toolbar is False
    view.toolbar = True
    screen.geometry("150x200")
    screen.update()
    assert view.tools[0].winfo_ismapped() and not view.tools[-1].winfo_ismapped()
    screen.geometry("420x340")
    screen.update()
    assert view.tools[-1].winfo_ismapped()


def test_a_disabled_view_does_not_react(screen: tk.Tk) -> None:
    view = make(screen, quarters(screen, 900, 700), state="disabled")
    before = view.zoom
    wheel(view, 5, 5)
    key(view, "plus")
    view.tools[0].invoke()
    assert view.zoom == before and view.state == "disabled"
    view.configure(state="normal")
    wheel(view, 5, 5)
    assert view.zoom != before


def test_bad_arguments_are_named(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="source must be .* not 5"):
        ImageView(screen, 5)
    view = make(screen, quarters(screen))
    for zoom, message in ((0, "zoom must be from"), ("big", "zoom must be a finite number"), (float("nan"), "zoom must be a finite")):
        with pytest.raises(ValueError, match=message):
            view.zoom = zoom
    with pytest.raises(ValueError, match="turns must be a whole number"):
        view.rotate(0.5)  # type: ignore[arg-type]
    assert isinstance(view.picture, TkPicture)


def test_the_window_can_close_while_a_picture_loads(screen: tk.Tk, tmp_path: Path) -> None:
    ImageView(screen, saved(screen, tmp_path)).pack()  # the fixture destroys the window and fails when that raises
    screen.update_idletasks()
