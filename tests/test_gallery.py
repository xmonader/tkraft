"""The gallery shows every component: each page opens in light mode and again after a switch to dark."""

from __future__ import annotations

import runpy
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

SHOWCASE = Path(__file__).resolve().parents[1] / "examples" / "showcase.py"
TESTS_PER_PART = 1  # for scripts/run_tests.py: every page builds the whole window
INPUTS = ("buttons", "fields", "selection", "pickers", "entry")
DATA = ("overview", "grid", "lists", "charts", "calendar", "pictures", "records", "analysis", "planning")
STRUCTURE = ("feedback", "messages", "indicators", "navigation", "docking", "windows", "editors", "writing")


@pytest.fixture
def open_page(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Any]:
    """Open the gallery on one page in light mode, then switch it to dark."""

    def run(page: str) -> Any:
        errors: list[Any] = []
        monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: errors.append(error))
        gallery = runpy.run_path(str(SHOWCASE), run_name="gallery")["Gallery"](tk_root, "light", page)
        tk_root.deiconify()
        tk_root.update()
        assert gallery.built[page].winfo_ismapped() and gallery.sidebar.value == page
        gallery.toggle_theme()
        tk_root.update()
        assert errors == []
        return gallery

    return run


@pytest.mark.parametrize("page", INPUTS)
def test_the_pages_of_input_controls_open_and_turn_dark(open_page: Callable[[str], Any], page: str) -> None:
    open_page(page)


@pytest.mark.parametrize("page", DATA)
def test_the_pages_of_data_open_and_turn_dark(open_page: Callable[[str], Any], page: str) -> None:
    gallery = open_page(page)
    assert set(gallery.pages) == {*INPUTS, *DATA, *STRUCTURE}, "a page of the gallery has no test"


@pytest.mark.parametrize("page", STRUCTURE)
def test_the_pages_of_status_and_structure_open_and_turn_dark(open_page: Callable[[str], Any], page: str) -> None:
    open_page(page)
