"""Carousel: going forth and back, slides made when they show, automatic play, the keyboard, errors."""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tkraft import carousel, imaging, theme
from tkraft.carousel import Carousel

GIVE_UP = 20.0


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    """A visible window; a test fails when a callback raised."""
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("420x340+0+0")
    tk_root.update()
    tk_root.event_generate("<Motion>", warp=True, x=600, y=600)  # the pointer is not on the slides
    tk_root.update()
    yield tk_root
    assert errors == []


class Builders:
    """Functions that put a labelled entry in a slide and count how often they ran."""

    def __init__(self, count: int) -> None:
        self.built: list[int] = []
        self.entries: dict[int, tk.Entry] = {}
        self.items = [lambda slide, index=index: self._build(slide, index) for index in range(count)]

    def _build(self, slide: tk.Frame, index: int) -> None:
        self.built.append(index)
        tk.Label(slide, text=f"Slide {index}").pack()
        self.entries[index] = tk.Entry(slide)
        self.entries[index].pack()


def make(screen: tk.Tk, items: Any = (), **options: Any) -> Carousel:
    options.setdefault("animated", False)
    slides = Carousel(screen, items, **options)
    slides.pack(fill="both", expand=True)
    screen.update()
    screen.update()
    return slides


def key(slides: Carousel, name: str) -> None:
    slides.dots.focus_force()
    slides.dots.event_generate(f"<{name}>")
    slides.update()


def click(slides: Carousel, part: str) -> None:
    left, right = slides.dots._places()[part]
    for sequence in ("<Motion>", "<ButtonPress-1>", "<ButtonRelease-1>"):
        slides.dots.event_generate(sequence, x=round((left + right) / 2), y=slides.dots.winfo_height() // 2)
    slides.update()


def picture(screen: tk.Tk, path: Path, colour: str = "#ff0000") -> str:
    photo = tk.PhotoImage(master=screen, width=80, height=40)
    photo.put(colour, to=(0, 0, 80, 40))
    photo.write(str(path), format="png")
    return str(path)


def test_keys_dots_and_arrows_turn_the_slides(screen: tk.Tk) -> None:
    builders, seen = Builders(4), []
    slides = make(screen, builders.items)
    slides.on_change = seen.append
    key(slides, "Right")
    key(slides, "End")
    key(slides, "Right")
    key(slides, "Left")
    key(slides, "Home")
    key(slides, "Left")
    assert seen == [1, 3, 2, 0]
    click(slides, "2")
    click(slides, "next")
    click(slides, "next")
    click(slides, "previous")
    assert seen[4:] == [2, 3, 2] and slides.value == 2
    assert builders.entries[2].winfo_viewable() and not builders.entries[3].winfo_viewable()


def test_a_slide_is_made_when_it_shows_and_kept(screen: tk.Tk) -> None:
    builders = Builders(500)
    slides = make(screen, builders.items, value=7)
    assert builders.built == [7]
    builders.entries[7].insert(0, "typed")
    slides.next()
    slides.previous()
    assert builders.built == [7, 8] and builders.entries[7].get() == "typed"
    assert slides.dots.itemcget("count", "text") == "8 / 500"


def test_wrap_goes_around_in_the_same_direction(screen: tk.Tk) -> None:
    slides = make(screen, Builders(3).items, wrap=True, animated=True)
    slides.previous()
    assert slides.value == 2 and slides._shift < 0, "the last slide comes from the left"
    slides.next()
    assert slides.value == 0 and slides._shift > 0
    assert make(screen, Builders(1).items, wrap=True).can_go(1) is False


def test_it_slides_and_then_stands_still(screen: tk.Tk) -> None:
    builders = Builders(3)
    slides = make(screen, builders.items, animated=True)
    places: list[int] = []
    slides.next()
    assert slides.moving
    ends = time.monotonic() + GIVE_UP
    while slides.moving and time.monotonic() < ends:
        places.append(slides._slides[1].winfo_x())
        screen.update()
        time.sleep(0.002)
    screen.update()
    assert not slides.moving and slides._slides[1].winfo_x() == 0 and len(set(places)) > 3
    assert max(places) > 50 and not slides._slides[0].winfo_ismapped()
    slides.next()
    slides.previous()
    slides.next()
    slides.animated = False
    slides.previous()
    screen.update()
    assert not slides.moving and slides.value == 1 and [index for index, slide in slides._slides.items() if slide.winfo_ismapped()] == [1]


def test_the_keyboard_moves_to_the_dots_when_its_slide_leaves(screen: tk.Tk) -> None:
    builders = Builders(2)
    slides = make(screen, builders.items)
    builders.entries[0].focus_force()
    screen.update()
    slides.next()
    screen.update()
    assert screen.focus_get() is slides.dots
    builders.entries[1].focus_force()
    builders.entries[1].event_generate("<Left>")
    screen.update()
    assert slides.value == 1, "an entry in a slide keeps its own keys"


def test_automatic_play_goes_round_and_waits_for_the_pointer_and_the_keyboard(screen: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    slides = make(screen, Builders(2).items, interval=500)
    other = tk.Entry(screen)
    other.pack()
    other.focus_force()
    screen.update()
    assert slides._play.wanted and not slides.paused
    slides._play.stop()  # the test gives the ticks
    slides._tick()
    assert slides.value == 0
    slides._tick()
    assert slides.value == 1
    for _tick in range(2):
        slides._tick()
    assert slides.value == 0, "it starts again after the last slide, also without wrap"
    slides.focus_set()
    screen.update()
    assert slides.paused
    for _tick in range(3):
        slides._tick()
    assert slides.value == 0
    other.focus_force()
    slides.stage.event_generate("<Motion>", warp=True, x=20, y=20)
    screen.update()
    assert slides.paused
    monkeypatch.setattr(slides, "winfo_pointerxy", lambda: (900, 700))
    assert not slides.paused


def test_automatic_play_runs_by_itself_and_can_be_stopped(screen: tk.Tk) -> None:
    slides = make(screen, Builders(3).items, interval=250)
    other = tk.Entry(screen)
    other.pack()
    other.focus_force()
    ends = time.monotonic() + GIVE_UP
    while slides.value == 0 and time.monotonic() < ends:
        screen.update()
        time.sleep(0.005)
    assert slides.value == 1
    slides.interval = 0
    assert not slides._play.running


@pytest.mark.parametrize("pillow", [True, False])
def test_pictures_are_fitted_and_let_go(screen: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pillow: bool) -> None:
    if pillow:
        pytest.importorskip("PIL")
    else:
        monkeypatch.setattr(carousel.imageview, "has_pillow", lambda: False)
    red, blue = picture(screen, tmp_path / "red.png"), picture(screen, tmp_path / "blue.png", "#0000ff")
    slides = make(screen, [red, blue, tmp_path / "gone.png", tk.PhotoImage(master=screen, width=10, height=10)], width=400, height=300)
    slide = slides._slides[0]
    assert isinstance(slide, carousel._PictureSlide)
    shown = slide._pictures[0]
    assert shown.get(shown.width() // 2, shown.height() // 2) == (255, 0, 0)
    assert shown.width() <= slide.winfo_width() and shown.height() <= slide.winfo_height()
    slides.value = 2
    screen.update()
    assert list(slides._slides) == [2] and not slide.winfo_exists()
    assert "gone.png" in slides._slides[2].itemcget("problem", "text")  # type: ignore[attr-defined]
    slides.value = 3
    screen.update()
    assert list(slides._slides) == [3]


def test_cover_fills_the_slide(screen: tk.Tk, tmp_path: Path) -> None:
    pytest.importorskip("PIL")
    slides = make(screen, [picture(screen, tmp_path / "red.png")], fit="cover")
    slide = slides._slides[0]
    shown = slide._pictures[0]  # type: ignore[attr-defined]
    assert (shown.width(), shown.height()) == (slide.winfo_width(), slide.winfo_height())


def test_a_jpeg_without_pillow_names_the_package(screen: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> Any:
        raise imaging.MissingPillow("Install it with: pip install Pillow")

    monkeypatch.setattr(imaging, "pillow", missing)
    (tmp_path / "photo.jpg").write_bytes(b"\xff\xd8")
    slide = make(screen, [tmp_path / "photo.jpg"])._slides[0]
    assert "pip install Pillow" in slide.itemcget("problem", "text")  # type: ignore[attr-defined]


def test_a_function_that_fails_leaves_the_old_slide(screen: tk.Tk) -> None:
    builders = Builders(1)

    def broken(_slide: tk.Frame) -> None:
        raise RuntimeError("no data")

    slides = make(screen, [*builders.items, broken])
    with pytest.raises(RuntimeError, match="no data"):
        slides.next()
    screen.update()
    assert slides.value == 0 and builders.entries[0].winfo_viewable() and list(slides._slides) == [0]


def test_items_can_be_replaced_and_emptied(screen: tk.Tk) -> None:
    first, second, seen = Builders(3), Builders(2), []
    slides = make(screen, first.items, value=2)
    slides.on_change = seen.append
    first.entries[2].focus_force()
    slides.items = second.items
    screen.update()
    assert seen == [0] and second.entries[0].winfo_viewable() and not first.entries[2].winfo_exists()
    slides.items = []
    screen.update()
    assert seen == [0, None] and slides.value is None and slides.stage.find_all()
    key(slides, "Right")
    slides.next()
    with pytest.raises(ValueError, match="value cannot be 0"):
        slides.value = 0


def test_it_follows_the_theme_and_a_disabled_one_does_not_react(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    slides = make(screen, Builders(3).items, state="disabled")
    click(slides, "1")
    key(slides, "Right")
    assert slides.value == 0 and slides.paused
    attached.set_mode("dark")
    screen.update()
    screen.update()
    window = attached.palette()["window"]
    label = slides._slides[0].winfo_children()[0]
    assert str(slides._slides[0].cget("background")) == window and str(label.cget("background")) == window
    slides.configure(state="normal")
    click(slides, "1")
    assert slides.value == 1


def test_bad_arguments_are_named(screen: tk.Tk) -> None:
    good = Builders(2).items
    for items, options, message in ((good, {"value": 2}, "value must be from 0 to 1, not 2"), (good, {"fit": "tile"}, "fit must be one of .*'tile'"),
                                    (good, {"interval": 20}, "interval must be 0 or at least 250"), ("a.png", {}, "items must be a list"),
                                    ([5], {}, "items must hold .* not 5"), ([""], {}, "items must hold"), (good, {"state": "off"}, "state must be one of")):
        with pytest.raises(ValueError, match=message):
            Carousel(screen, items, **options)  # type: ignore[arg-type]


def test_the_window_can_close_while_slides_move_and_play(screen: tk.Tk) -> None:
    make(screen, Builders(3).items, animated=True, interval=250).next()  # the fixture destroys the window
