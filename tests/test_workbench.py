"""The editor in ``examples/workbench.py``: files keep what is in them, and programs that run end when they should."""

from __future__ import annotations

import os
import runpy
import time
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "workbench.py"


def wait_for(ready: Callable[[], bool], root: tk.Tk | None = None) -> None:
    deadline = time.monotonic() + 20
    while not ready():
        assert time.monotonic() < deadline, "it never happened"
        if root is not None:
            root.update()
        time.sleep(0.01)


@pytest.fixture
def bench(tk_root: tk.Tk, tmp_path: Path) -> Callable[..., Any]:
    """Open a file with these bytes in the editor. What it logs and shows in toasts is kept in ``heard``."""

    def start(content: bytes, name: str = "program.py") -> Any:
        path = tmp_path / name
        path.write_bytes(content)
        module = runpy.run_path(str(EXAMPLE))
        editor = module["Workbench"](tk_root, tmp_path, "light")
        heard: list[str] = []
        editor.log = SimpleNamespace(info=lambda text, *values: heard.append(text % values), error=lambda text, *values: heard.append(text % values))
        editor.toast.show = lambda text, **_options: heard.append(text)
        editor.open(path)
        tk_root.update()
        return SimpleNamespace(editor=editor, path=path, heard=heard, module=module)

    return start


def finish(it: Any) -> str:
    it.editor.run()
    wait_for(lambda: not it.editor.runner.running, it.editor.root)
    return "\n".join(it.heard)


@pytest.mark.parametrize("content", [b"x = 1\r\ny = 2\r\n", b"\xef\xbb\xbfx = 1\n", b"\xef\xbb\xbfx = 1\r\n", b"x = 1\ny = 2", b""])
def test_saving_keeps_the_line_ends_and_the_mark_at_the_start(bench: Any, content: bytes) -> None:
    it = bench(content)
    assert it.editor.count.text == "No problems" and not it.editor.page.modified
    it.editor.save()
    assert it.path.read_bytes() == content


def test_text_that_cannot_be_written_leaves_the_file_alone(bench: Any) -> None:
    it = bench(b"x = 1\n")
    page = it.editor.page
    it.editor.root.tk.eval(f"{page.editor.text._w} insert 1.0 \\ud800")
    it.editor.save()
    assert it.path.read_bytes() == b"x = 1\n" and page.modified
    assert "program.py was not saved" in it.heard[-1]


def test_a_program_that_could_not_be_saved_is_not_run(bench: Any) -> None:
    it = bench(b"print('old')\n")
    it.editor.page.editor.text.insert("1.0", "print('new')\n")
    it.path.unlink()
    it.path.mkdir()  # writing fails, for the owner of the computer too
    assert "was not saved" in finish(it) and not any(text.startswith("Running") for text in it.heard)


def test_a_file_that_may_not_be_written_can_be_run_as_it_is(bench: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    it = bench(b"print('as it is')\n")

    def refuse(*_values: Any, **_options: Any) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "write_text", refuse)
    monkeypatch.setattr(Path, "write_bytes", refuse)
    said = finish(it)
    assert "as it is" in said and "not saved" not in said


def test_files_that_cannot_be_opened_leave_nothing_behind(bench: Any, tmp_path: Path) -> None:
    it = bench(b"")
    (tmp_path / "latin.py").write_bytes(b"# \xe9\n")
    before = len(it.editor.tabs.winfo_children())
    it.editor.open(tmp_path / "latin.py")
    assert "latin.py cannot be opened" in it.heard[-1] and len(it.editor.tabs.winfo_children()) == before


@pytest.mark.parametrize("source", ["x = " + "-" * 200_000 + "1\n", "x = y" + ".a" * 50_000 + "\n"])
def test_source_too_deep_for_python_is_a_problem_and_no_crash(bench: Any, source: str) -> None:
    it = bench(b"")
    assert [marker.kind for marker in it.module["problems_of"](source, "deep.py")] == ["error"]


def test_what_a_program_printed_is_shown_when_its_time_is_up(bench: Any, tmp_path: Path) -> None:
    it = bench(b"import pathlib, time\nprint('begun', flush=True)\npathlib.Path('ready').touch()\nwhile True: time.sleep(0.1)\n")
    limit = it.module["Workbench"].run_program.__globals__
    limit["RUN_LIMIT"] = 15
    it.editor.run()
    wait_for((tmp_path / "ready").exists, it.editor.root)
    limit["RUN_LIMIT"] = 0
    wait_for(lambda: not it.editor.runner.running, it.editor.root)
    said = "\n".join(it.heard)
    assert "begun" in said and "The program stopped: it ran for longer than 0 seconds" in said


def test_only_the_last_lines_of_a_long_output_are_kept(bench: Any) -> None:
    it = bench(b"for number in range(200_000): print('line', number)\n")
    said = finish(it)
    assert "line 199999" in said and len(it.heard) < 10_000 and "earlier lines are left out" in said


def test_closing_the_window_ends_the_program_that_runs(bench: Any, tmp_path: Path) -> None:
    mark = tmp_path / "pid.txt"
    it = bench(b"import os, pathlib, time\npathlib.Path('pid.new').write_text(str(os.getpid()))\nos.replace('pid.new', 'pid.txt')\nwhile True: time.sleep(0.1)\n")
    it.editor.run()
    wait_for(mark.exists, it.editor.root)
    number = int(mark.read_text())
    it.editor.app.close()

    def gone() -> bool:
        try:
            os.kill(number, 0)
        except ProcessLookupError:
            return True
        return False

    try:
        wait_for(gone)
    finally:
        if not gone():
            os.kill(number, 9)
