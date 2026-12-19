"""The built-in icon set: names, search, drawing at several sizes and following a widget."""

import tkinter as tk

import pytest

from tkraft import icons


def test_every_icon_draws_something_inside_its_box_at_every_size() -> None:
    for name in icons.names():
        for size in (12, 16, 24, 48):
            alpha = icons.coverage(name, size)
            assert len(alpha) == size * size
            assert max(alpha) > 120, f"{name} at {size}px is blank"


def test_a_plus_is_symmetric_and_empty_in_the_corners() -> None:
    alpha = icons.coverage("plus", 24)
    assert alpha[12 * 24 + 12] > 230 and alpha[0] == 0 and alpha[23] == 0
    assert alpha[12 * 24 + 6] > 150 and alpha[6 * 24 + 12] > 150, "both arms of the cross are drawn"
    assert alpha[6 * 24 + 6] == 0, "nothing is drawn on the diagonal"


def test_the_icon_grows_with_the_size() -> None:
    def ink(size: int) -> int:
        return sum(1 for value in icons.coverage("check", size) if value > 128)

    assert ink(48) > 2.5 * ink(24) > 2.5 * 2.5 * ink(12) * 0.6


def test_search_matches_names_and_tags_and_needs_every_word() -> None:
    assert "trash" in icons.search("delete") and "trash" in icons.search("TRASH")
    assert icons.search("arrow") and all("arrow" in name or "arrow" in icons.tags(name) for name in icons.search("arrow"))
    assert icons.search("delete bin") == ["trash"]
    assert icons.search("zzzz") == []
    assert icons.search("") == icons.names()


def test_an_unknown_icon_names_the_problem() -> None:
    with pytest.raises(icons.MissingIcon, match="no icon named 'nope'"):
        icons.coverage("nope", 16)


def test_the_image_has_the_asked_size_and_colour(tk_root: tk.Tk) -> None:
    picture = icons.image(tk_root, "plus", 20, "#ff0000")
    assert (picture.width(), picture.height()) == (20, 20)
    assert tuple(picture.get(10, 10)) == (255, 0, 0)
    assert icons.image(tk_root, "plus", 20, "#ff0000") is picture, "the same icon is drawn once"


def test_attach_follows_the_foreground_and_dims_when_disabled(tk_root: tk.Tk) -> None:
    button = tk.Button(tk_root, text="Add", foreground="#00aa00")
    icon = icons.attach(button, "plus", size=20)
    assert tuple(icon._shown.get(10, 10)) == (0, 170, 0)  # type: ignore[union-attr]
    assert str(button.cget("compound")) == "left", "a button with text shows the icon beside it"
    button.configure(foreground="#0000cc")
    assert tuple(icon._shown.get(10, 10)) == (0, 0, 204)  # type: ignore[union-attr]
    assert icon.current_colour() == ("#0000cc", 1.0)
    before = icon._shown
    button.configure(state="disabled")
    assert icon.current_colour()[1] < 1.0 or icon.current_colour()[0] != "#0000cc"
    assert icon._shown is not before, "the disabled icon is a different picture"
    button.configure(state="normal")
    assert icon.current_colour() == ("#0000cc", 1.0)


def test_an_explicit_colour_wins_over_the_foreground(tk_root: tk.Tk) -> None:
    label = tk.Label(tk_root, foreground="#00ff00")
    icon = icons.attach(label, "check", size=24, colour="#112233")
    assert icon.current_colour() == ("#112233", 1.0)
    assert str(label.cget("compound")) in {"none", ""}, "a label without text needs no compound"


def test_refresh_all_redraws_every_attached_icon(tk_root: tk.Tk) -> None:
    frame = tk.Frame(tk_root)
    first, second = tk.Label(frame, foreground="#ff0000"), tk.Label(frame, foreground="#ff0000")
    icons.attach(first, "plus", size=16), icons.attach(second, "plus", size=16)
    first.tk.call(first._w, "configure", "-foreground", "#0000ff")  # a change the hook cannot see
    assert icons.refresh_all(frame) == 2
    assert tuple(first._tkrad_icon._shown.get(8, 8)) == (0, 0, 255)  # type: ignore[attr-defined]


def test_a_theme_token_written_with_an_at_sign_is_looked_up_not_taken_as_a_colour_name(tk_root: tk.Tk) -> None:
    label = tk.Label(tk_root)
    icon = icons.attach(label, "star", size=16, colour="@accent")
    colour, opacity = icon.current_colour()
    assert not colour.startswith("@") and opacity == 1.0
