import contextlib
import gc
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import tkinter as tk  # noqa: E402


@pytest.fixture
def tk_root() -> Iterator[tk.Tk]:
    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(f"Tk display unavailable: {error}")
    root.withdraw()
    scaling = root.tk.call("tk", "scaling")
    yield root
    with contextlib.suppress(tk.TclError):
        root.tk.call("tk", "scaling", scaling)
    with contextlib.suppress(tk.TclError):
        root.destroy()
    gc.collect()
