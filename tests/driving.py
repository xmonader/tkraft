"""What the tests of the example programs share: find a widget, press a button, wait for a result."""

import time
import tkinter as tk
from collections.abc import Callable, Iterator

from tkraft import press


def widgets(parent: tk.Misc) -> Iterator[tk.Misc]:
    for child in parent.winfo_children():
        yield child
        yield from widgets(child)


def button(root: tk.Tk, text: str) -> press.Button:
    return next(w for w in widgets(root) if isinstance(w, press.Button) and w.text.startswith(text))


def wait_for(root: tk.Tk, ready: Callable[[], bool], seconds: float = 15.0) -> None:
    deadline = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < deadline, "the example never got there"
        root.update()
        time.sleep(0.005)
