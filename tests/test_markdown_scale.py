"""MarkdownView padding and picture spacing follow the display scale; values the caller passes are kept."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path

import pytest

from tkraft import theme
from tkraft.markdown import MarkdownView


def attach_at_scale(root: tk.Tk, monkeypatch: pytest.MonkeyPatch, scale: str) -> None:
    """Attach the theme with a fixed display scale, as the TKRAFT_SCALE environment variable does."""
    monkeypatch.setenv("TKRAFT_SCALE", scale)
    theme.attach(root, {"mode": "light"})


@pytest.mark.parametrize(("scale", "padx", "pady"), [("1", "16", "12"), ("2", "32", "24")])
def test_default_padding_follows_the_display_scale(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch,
                                                   scale: str, padx: str, pady: str) -> None:
    attach_at_scale(tk_root, monkeypatch, scale)
    view = MarkdownView(tk_root)
    assert (str(view.cget("padx")), str(view.cget("pady"))) == (padx, pady)


def test_padding_the_caller_passes_is_kept_at_scale_two(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    attach_at_scale(tk_root, monkeypatch, "2")
    view = MarkdownView(tk_root, padx=5, pady=7)
    assert (str(view.cget("padx")), str(view.cget("pady"))) == ("5", "7")


@pytest.mark.parametrize(("scale", "spacing"), [("1", "2"), ("2", "4")])
def test_picture_spacing_follows_the_display_scale(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch,
                                                   tmp_path: Path, scale: str, spacing: str) -> None:
    picture = tk.PhotoImage(master=tk_root, width=4, height=4)
    picture.put("#ff0000", to=(0, 0, 4, 4))
    picture.write(str(tmp_path / "red.png"), format="png")
    attach_at_scale(tk_root, monkeypatch, scale)
    view = MarkdownView(tk_root, base_dir=str(tmp_path))
    view.set_markdown("![red](red.png)")
    index = next(where for kind, _name, where in view.dump("1.0", "end", image=True) if kind == "image")
    assert (str(view.image_cget(index, "padx")), str(view.image_cget(index, "pady"))) == (spacing, spacing)
