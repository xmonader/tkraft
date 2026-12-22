"""Context help opens a topic from a folder and refuses a path-like name."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path

import pytest

from tkraft.help import ContextHelp, HelpError


def test_a_markdown_topic_opens_in_a_window(tk_root: tk.Tk, tmp_path: Path) -> None:
    folder = tmp_path / "help"
    folder.mkdir()
    (folder / "intro.md").write_text("# Intro\n\nHello.\n", encoding="utf-8")
    helper = ContextHelp(tk_root, folder=str(folder), format="md")
    opened = helper.show_topic("intro")
    tk_root.update()
    assert Path(opened).name == "intro.md"
    assert helper._viewers and helper._viewers[-1].winfo_exists()


def test_a_topic_name_cannot_be_a_path(tk_root: tk.Tk, tmp_path: Path) -> None:
    helper = ContextHelp(tk_root, folder=str(tmp_path), format="md")
    with pytest.raises(HelpError):
        helper.show_topic("../secret")
    with pytest.raises(HelpError):
        helper.mark(tk_root, topic="a/b")


def test_a_missing_topic_is_reported(tk_root: tk.Tk, tmp_path: Path) -> None:
    helper = ContextHelp(tk_root, folder=str(tmp_path), format="md")
    with pytest.raises(HelpError, match="no help page"):
        helper.show_topic("missing")
