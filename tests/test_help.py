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


def test_whats_this_shows_a_box_that_a_click_closes(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    tk_root.geometry("300x200+0+0")
    label = tk.Label(tk_root, text="Total")
    label.pack()
    tk_root.update()
    helper = ContextHelp(tk_root)
    helper.mark(label, text="The sum of all lines.")
    helper.start_whats_this()
    x, y = label.winfo_rootx() + 5, label.winfo_rooty() + 5
    label.event_generate("<ButtonPress>", button=1, x=5, y=5, rootx=x, rooty=y)
    tk_root.update()
    box = helper._popup
    assert box is not None and box.winfo_viewable()
    assert any(isinstance(part, tk.Label) and part.cget("text") == "The sum of all lines." for part in box.winfo_children())
    box.event_generate("<ButtonPress>", button=1, x=2, y=2)
    assert helper._popup is None and helper._popup_job is None and not box.winfo_exists()
