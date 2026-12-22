"""The busy cursor covers the window and restores the original cursors."""

from __future__ import annotations

import tkinter as tk

from tkraft import cursor


def test_busy_sets_and_restores_the_watch_cursor(tk_root: tk.Tk) -> None:
    button = tk.Button(tk_root, text="Save", cursor="hand2")
    button.pack()
    tk_root.update()
    with cursor.busy(tk_root):
        assert cursor.is_busy(tk_root)
        assert str(button.cget("cursor")) == cursor.BUSY
        assert str(tk_root.cget("cursor")) == cursor.BUSY
    assert not cursor.is_busy(tk_root)
    assert str(button.cget("cursor")) == "hand2"


def test_nested_begin_keeps_the_cursor_until_the_last_end(tk_root: tk.Tk) -> None:
    cursor.begin(tk_root)
    cursor.begin(tk_root)
    cursor.end(tk_root)
    assert cursor.is_busy(tk_root)
    cursor.end(tk_root)
    assert not cursor.is_busy(tk_root)
