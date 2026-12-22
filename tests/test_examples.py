"""The example programs, driven the way a person uses them."""

import runpy
import time
import tkinter as tk
from collections.abc import Callable, Iterator
from pathlib import Path
from tkinter import ttk
from typing import Any

import pytest

from tkraft import dialogs, grid, press, search

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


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


def test_contacts_deletes_the_person_shown_in_a_filtered_grid(run_example, monkeypatch) -> None:
    asked: list[str] = []
    monkeypatch.setattr(dialogs, "confirm", lambda _root, title, *_text, **_options: bool(asked.append(title)) or True)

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


def test_contacts_adds_a_person_from_the_form_and_asks_for_a_name(run_example) -> None:
    def add(root: tk.Tk) -> None:
        form = root.contacts
        button(root, "Add contact").invoke()
        root.update()
        button(root, "Save contact").invoke()
        assert "needs a name" in str(form.problem.cget("text")) and form.table.count() == 3
        form.inputs["name"].value = "  Katherine Johnson "
        button(root, "Save contact").invoke()
        assert form.table.row(3)["name"] == "Katherine Johnson" and not form.drawer.is_open

    run_example("contacts", add)


def test_responsive_reports_the_end_and_a_cancel(run_example) -> None:
    def use(root: tk.Tk) -> None:
        def shown() -> list[str]:
            return [str(w.cget("text")) for w in widgets(root) if isinstance(w, ttk.Label)]

        button(root, "Start").invoke()
        wait_for(root, lambda: any(text.startswith("Step") for text in shown()))
        button(root, "Cancel").invoke()
        wait_for(root, lambda: "Cancelled" in shown())
        button(root, "Start").invoke()
        wait_for(root, lambda: any(text.startswith("Finished") for text in shown()))

    run_example("responsive", use)


def test_the_workbench_opens_checks_saves_and_runs_a_file(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: errors.append(error))
    monkeypatch.setattr(dialogs, "confirm", lambda *_text, **_options: False)
    (tmp_path / "sums.py").write_text("def add(a, b):\n    return a + b\n\n\nprint(add(20, 22))\n", encoding="utf-8")
    (tmp_path / "data.json").write_text('{"a": 1}', encoding="utf-8")
    bench = runpy.run_path(str(EXAMPLES / "workbench.py"), run_name="example")["Workbench"](tk_root, tmp_path, "light")
    tk_root.deiconify()
    bench.files.on_activate("sums.py")
    bench.files.on_activate("data.json")
    bench.files.on_activate("sums.py")
    tk_root.update()
    assert len(bench.tabs.pages) == 2 and bench.page.path.name == "sums.py"
    assert bench.count.text == "No problems" and bench.outline.get("1")["text"] == "add"
    bench.run()
    wait_for(tk_root, lambda: not bench.runner.running and "42" in bench.output.get("1.0", "end"))
    bench.page.editor.text.insert("1.0", "def (:\n")
    bench.check()
    assert bench.count.text == "1 problem" and [marker.line for marker in bench.page.editor.markers] == [1]
    assert bench.page.modified and not bench.may_close(), "a changed file is not dropped without a question"
    bench.save()
    assert (tmp_path / "sums.py").read_text(encoding="utf-8").startswith("def (:") and bench.may_close()
    bench.preview()
    tk_root.update()
    assert errors == []


@pytest.mark.parametrize("mode", ["plain", "dark"])
def test_the_ordinary_ttk_program_runs_with_and_without_the_theme(mode: str, tk_root: tk.Tk) -> None:
    program = runpy.run_path(str(EXAMPLES / "before_after.py"), run_name="example")
    if mode != "plain":
        program["theme"].attach(tk_root, {"mode": mode})
    program["build"](tk_root)
    tk_root.update()
    assert tk_root.express.get() is True and tk_root.speed.get() == "week"
