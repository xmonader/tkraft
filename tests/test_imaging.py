"""Fit modes, scaling, caching and the optional Pillow formats of tkrad_imaging."""

import sys
import tkinter as tk
from pathlib import Path

import pytest

from tkraft import imaging


def make_png(root: tk.Tk, path: Path, width: int, height: int) -> Path:
    """A picture whose left half is red and right half blue, fully opaque."""
    image = tk.PhotoImage(master=root, width=width, height=height)
    image.put("#ff0000", to=(0, 0, width // 2, height))
    image.put("#0000ff", to=(width // 2, 0, width, height))
    image.write(str(path), format="png")
    return path


def pixel(image: tk.PhotoImage, x: int, y: int) -> tuple[int, int, int]:
    return tuple(image.get(x, y))  # type: ignore[return-value]


def test_plan_for_every_mode() -> None:
    assert imaging.plan("stretch", (40, 20), (100, 100)) == imaging.Plan(100, 100, 0, 0)
    assert imaging.plan("contain", (40, 20), (100, 100)) == imaging.Plan(100, 50, 0, 25)
    assert imaging.plan("cover", (40, 20), (100, 100)) == imaging.Plan(200, 100, -50, 0)
    assert imaging.plan("none", (40, 20), (100, 100)) == imaging.Plan(40, 20, 0, 0)
    assert imaging.plan("centre", (40, 20), (100, 100)) == imaging.Plan(40, 20, 30, 40)
    assert imaging.plan("tile", (40, 20), (100, 100)) == imaging.Plan(40, 20, 0, 0, tiled=True)
    assert imaging.plan("centre", (40, 20), (100, 100), scale=2) == imaging.Plan(80, 40, 10, 30)


def test_plan_refuses_an_unknown_mode_and_survives_a_tiny_box() -> None:
    with pytest.raises(ValueError, match="unknown fit mode 'zoom'"):
        imaging.plan("zoom", (4, 4), (10, 10))
    assert imaging.plan("contain", (400, 200), (1, 1)).width >= 1
    assert imaging.plan("contain", (0, 0), (0, 0)).width >= 1  # an empty picture and box do not divide by zero


def test_ratio_is_close_and_can_be_forced_upwards() -> None:
    zoom, sub = imaging.ratio(100, 40)
    assert abs(zoom / sub - 2.5) < 0.05
    zoom, sub = imaging.ratio(101, 100, at_least=True)
    assert zoom / sub >= 1.01


@pytest.fixture
def picture(tk_root: tk.Tk, tmp_path: Path) -> imaging.Source:
    return imaging.open_picture(tk_root, str(make_png(tk_root, tmp_path / "p.png", 40, 20)))


def test_every_mode_fills_exactly_the_box(picture: imaging.Source) -> None:
    for mode in imaging.FIT_MODES:
        image = picture.render(mode, 100, 80)
        assert (image.width(), image.height()) == (100, 80), mode


def test_stretch_covers_every_pixel_and_keeps_both_halves(picture: imaging.Source) -> None:
    image = picture.render("stretch", 100, 80)
    assert pixel(image, 2, 2) == (255, 0, 0)
    assert pixel(image, 97, 77) == (0, 0, 255)
    assert not image.transparency_get(0, 0) and not image.transparency_get(99, 79)


def test_contain_leaves_bars_and_cover_leaves_none(picture: imaging.Source) -> None:
    contained = picture.render("contain", 100, 100)
    assert contained.transparency_get(50, 2), "the bar above a wide picture stays empty"
    assert not contained.transparency_get(50, 50)
    covered = picture.render("cover", 100, 100)
    assert not any(covered.transparency_get(x, y) for x in (0, 50, 99) for y in (0, 50, 99))


def test_none_draws_the_natural_size_in_a_corner_and_scale_enlarges_it(picture: imaging.Source) -> None:
    natural = picture.render("none", 100, 100)
    assert not natural.transparency_get(39, 19) and natural.transparency_get(41, 21)
    doubled = picture.render("none", 100, 100, scale=2)
    assert not doubled.transparency_get(79, 39) and doubled.transparency_get(81, 41)


def test_centre_puts_the_natural_size_in_the_middle(picture: imaging.Source) -> None:
    image = picture.render("centre", 100, 100)
    assert image.transparency_get(5, 5) and not image.transparency_get(50, 50)


def test_tile_repeats_the_picture(picture: imaging.Source) -> None:
    image = picture.render("tile", 100, 60)
    assert pixel(image, 2, 2) == pixel(image, 42, 2) == pixel(image, 82, 22) == (255, 0, 0)
    assert pixel(image, 38, 2) == pixel(image, 78, 2) == (0, 0, 255)


def test_the_same_box_is_served_from_the_cache(picture: imaging.Source) -> None:
    first = picture.render("contain", 90, 70)
    assert picture.render("contain", 90, 70) is first
    assert picture.render("contain", 91, 70) is not first
    assert picture.render("contain", 90, 70, scale=2) is not first


def test_a_changed_file_is_not_served_from_the_old_cache(tk_root: tk.Tk, tmp_path: Path) -> None:
    path = make_png(tk_root, tmp_path / "p.png", 40, 20)
    before = imaging.open_picture(tk_root, str(path)).render("stretch", 50, 50)
    make_png(tk_root, path, 20, 20)
    import os

    os.utime(path, ns=(1, 2_000_000_000))
    after = imaging.open_picture(tk_root, str(path)).render("stretch", 50, 50)
    assert after is not before


def test_missing_and_broken_files_give_a_message(tk_root: tk.Tk, tmp_path: Path) -> None:
    with pytest.raises(imaging.ImagingError, match="cannot read nothing.png"):
        imaging.open_picture(tk_root, str(tmp_path / "nothing.png"))
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not a picture")
    with pytest.raises(imaging.ImagingError, match="cannot read broken.png"):
        imaging.open_picture(tk_root, str(broken))


def make_jpeg(tmp_path: Path, name: str = "p.jpg") -> Path:
    pil = pytest.importorskip("PIL.Image")
    path = tmp_path / name
    pil.new("RGB", (40, 20), (200, 30, 30)).save(path)
    return path


def test_jpeg_and_webp_render_through_pillow(tk_root: tk.Tk, tmp_path: Path) -> None:
    jpeg = imaging.open_picture(tk_root, str(make_jpeg(tmp_path)))
    image = jpeg.render("contain", 100, 100)
    assert (image.width(), image.height()) == (100, 100)
    red, _, _ = pixel(image, 50, 50)
    assert red > 150
    assert image.transparency_get(50, 5), "contain leaves a bar above a wide picture"
    pil = pytest.importorskip("PIL.Image")
    webp = tmp_path / "p.webp"
    try:
        pil.new("RGB", (30, 30), (0, 200, 0)).save(webp)
    except (OSError, KeyError, ValueError):
        pytest.skip("this Pillow has no WebP support")
    assert imaging.open_picture(tk_root, str(webp)).render("stretch", 20, 20).width() == 20


def test_without_pillow_a_jpeg_says_what_to_install(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "p.jpg"
    path.write_bytes(b"\xff\xd8\xff\xd9")
    monkeypatch.setitem(sys.modules, "PIL", None)
    monkeypatch.delitem(sys.modules, "PIL.Image", raising=False)
    with pytest.raises(imaging.MissingPillow) as caught:
        imaging.open_picture(tk_root, str(path))
    assert "pip install Pillow" in str(caught.value) and "JPEG" in str(caught.value)


def test_pillow_is_not_imported_for_a_png(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "PIL", None)  # an import of PIL would raise now
    source = imaging.open_picture(tk_root, str(make_png(tk_root, tmp_path / "p.png", 8, 8)))
    assert source.render("stretch", 16, 16).width() == 16


def test_fitted_follows_the_box(tk_root: tk.Tk, tmp_path: Path) -> None:
    box = [60, 40]
    fitted = imaging.Fitted(tk_root, lambda: (box[0], box[1]))
    fitted.open(str(make_png(tk_root, tmp_path / "p.png", 40, 20)))
    assert fitted.image("stretch").width() == 60  # type: ignore[union-attr]
    box[:] = [80, 30]
    image = fitted.image("stretch")
    assert (image.width(), image.height()) == (80, 30)  # type: ignore[union-attr]
    fitted.open(str(tmp_path / "gone.png"))
    assert "cannot read gone.png" in fitted.error and fitted.image("stretch") is None
