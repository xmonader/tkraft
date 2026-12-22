"""The example programs, driven the way a person uses them."""

import runpy
import time
import tkinter as tk
from collections.abc import Callable, Iterator
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

import pytest

from tkraft import grid, search

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def widgets(parent: tk.Misc) -> Iterator[tk.Misc]:
    for child in parent.winfo_children():
        yield child
        yield from widgets(child)


def button(root: tk.Tk, text: str) -> ttk.Button:
    return next(w for w in widgets(root) if isinstance(w, ttk.Button) and str(w.cget("text")).startswith(text))


def wait_for(root: tk.Tk, ready: Callable[[], bool], seconds: float = 15.0) -> None:
    deadline = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < deadline, "the example never got there"
        root.update()
        time.sleep(0.005)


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


def test_showcase_opens_every_tab(run_example) -> None:
    def visit(root: tk.Tk) -> None:
        book = next(w for w in root.winfo_children() if isinstance(w, ttk.Notebook))
        for tab in book.tabs():
            book.select(tab)
            root.update()

    run_example("showcase", visit)


def test_contacts_deletes_the_person_shown_in_a_filtered_grid(run_example, monkeypatch) -> None:
    asked: list[str] = []
    monkeypatch.setattr(messagebox, "askyesno", lambda _title, question: bool(asked.append(question)) or True)

    def delete_grace(root: tk.Tk) -> None:
        table = next(w for w in widgets(root) if isinstance(w, grid.DataGrid))
        finder = next(w for w in widgets(root) if isinstance(w, search.SearchBox))
        finder.on_search("grace")
        table.select(0)
        button(root, "Delete").invoke()
        finder.on_search("")
        source = table.view.source
        assert [source.row(index)["name"] for index in range(source.count())] == ["Ada Lovelace", "Alan Turing"]

    run_example("contacts", delete_grace)
    assert asked == ["Delete Grace Hopper?"]


def test_responsive_reports_the_end_and_a_cancel(run_example) -> None:
    def use(root: tk.Tk) -> None:
        status = next(w for w in widgets(root) if isinstance(w, ttk.Label))
        start = button(root, "Start")
        start.invoke()
        wait_for(root, lambda: str(status.cget("text")).startswith("step"))
        start.invoke()
        wait_for(root, lambda: status.cget("text") == "Cancelled")
        start.invoke()
        wait_for(root, lambda: status.cget("text") == "Finished: done")

    run_example("responsive", use)
