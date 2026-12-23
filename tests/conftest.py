import contextlib
import gc
import runpy
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
EXAMPLES = SRC.parent / "examples"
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
    open_still = False
    with contextlib.suppress(tk.TclError):  # the test closed it
        open_still = bool(root.winfo_exists())
    if open_still:
        root.tk.call("tk", "scaling", scaling)
        root.destroy()  # an error here is a defect: the application could not close
    gc.collect()


@pytest.fixture
def run_example(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> Callable[[str, Callable[[tk.Tk], None]], None]:
    """Run one example with its main loop replaced by a script; an error in any Tk callback fails the test."""

    def run(name: str, script: Callable[[tk.Tk], None]) -> None:
        errors: list[Any] = []

        def loop(root: tk.Tk, _n: int = 0) -> None:
            try:
                root.update()
                script(root)
                root.update()
            finally:
                root.destroy()

        monkeypatch.setattr(tk.Tk, "mainloop", loop)
        monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: errors.append(error))
        runpy.run_path(str(EXAMPLES / f"{name}.py"), run_name="__main__")
        assert errors == []

    return run
