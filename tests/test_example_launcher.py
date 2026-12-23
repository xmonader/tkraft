"""The launcher in ``examples/launcher.py``: it lists the folder, shows a source, and starts and stops a program."""

import runpy
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from driving import wait_for
from tkraft import theme

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def launcher(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Build the launcher on a folder; every program it started is ended, and an error in a Tk callback fails the test."""
    errors: list[Any] = []
    built: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: errors.append(error))
    program = runpy.run_path(str(EXAMPLES / "launcher.py"), run_name="example")

    def build(folder: Path = tmp_path) -> Any:
        built.append(program["Launcher"](tk_root, theme.attach(tk_root, {"mode": "light"}), folder))
        tk_root.deiconify()
        tk_root.update()
        return built[-1]

    yield build
    for window in built:
        for process, _errors in window.running.values():
            process.kill()
            process.wait()
    assert errors == []


def names(window: Any) -> list[str]:
    return [item.value for item in window.sidebar.items]


def test_it_lists_every_example_of_the_folder_with_what_it_says_about_itself(launcher) -> None:
    window = launcher(EXAMPLES)
    files = sorted(path.stem for path in EXAMPLES.glob("*.py") if path.stem != "launcher")
    assert names(window) == files and len(files) >= 5
    assert all(example.readable and not example.about.startswith("This file") for example in window.examples.values())
    window.sidebar.on_select("contacts")
    assert window.title.cget("text") == "Contacts" and window.about.cget("text").startswith("A small contact manager")
    assert window.editor.value.rstrip() == (EXAMPLES / "contacts.py").read_text(encoding="utf-8").rstrip()
    assert window.status.cget("text") == "python3 examples/contacts.py"


def test_the_filter_looks_in_names_and_descriptions_and_keeps_the_chosen_example(launcher, tmp_path: Path) -> None:
    (tmp_path / "alpha.py").write_text('"""Draws a clock."""\n', encoding="utf-8")
    (tmp_path / "beta.py").write_text('"""Counts words."""\n', encoding="utf-8")
    window = launcher()
    window.show("beta")
    window.finder.value = "CLOCK"
    window.root.update()
    assert names(window) == ["alpha"] and window.current == "beta" and window.title.cget("text") == "Beta"
    window.finder.value = "bet"
    window.root.update()
    assert names(window) == ["beta"] and window.sidebar.value == "beta"
    window.finder.value = "nothing has this"
    window.root.update()
    assert names(window) == []


def test_a_program_is_started_and_its_end_is_noticed(launcher, tmp_path: Path) -> None:
    (tmp_path / "hello.py").write_text('"""Leaves a file."""\nfrom pathlib import Path\nPath("made.txt").write_text("done")\n', encoding="utf-8")
    window = launcher()
    assert window.start.text == "Run"
    window.start.invoke()
    assert window.start.text == "Stop" and window.sidebar.items[0].badge == "running"
    wait_for(window.root, lambda: not window.running)
    assert (tmp_path / "made.txt").read_text() == "done"
    assert window.status.cget("text") == "hello.py ended" and window.start.text == "Run" and window.sidebar.items[0].badge == ""


def test_a_program_that_fails_is_reported_with_its_last_line(launcher, tmp_path: Path) -> None:
    (tmp_path / "broken.py").write_text('"""Fails."""\nraise RuntimeError("no disk")\n', encoding="utf-8")
    (tmp_path / "calm.py").write_text('"""Does nothing."""\n', encoding="utf-8")
    window = launcher()
    window.start.invoke()
    window.show("calm")  # the report comes even when another example is shown by then
    wait_for(window.root, lambda: not window.running)
    assert window.status.cget("text") == "broken.py ended with an error: RuntimeError: no disk"


def test_stop_ends_a_program_that_runs_and_says_so(launcher, tmp_path: Path) -> None:
    (tmp_path / "long.py").write_text('"""Waits."""\nimport time\ntime.sleep(60)\n', encoding="utf-8")
    window = launcher()
    window.start.invoke()
    process = window.running["long"][0]
    window.start.invoke()
    wait_for(window.root, lambda: not window.running)
    assert process.poll() is not None and window.status.cget("text") == "long.py was stopped" and window.start.text == "Run"


def test_a_file_that_is_no_python_is_listed_and_cannot_be_run(launcher, tmp_path: Path) -> None:
    (tmp_path / "torn.py").write_text("def (:\n", encoding="utf-8")
    (tmp_path / "bytes.py").write_bytes(b"\xff\xfe\x00")
    window = launcher()
    assert names(window) == ["bytes", "torn"]
    for name in names(window):
        window.show(name)
        assert window.about.cget("text").startswith("This file cannot be read") and window.start.cget("state") == "disabled"
        assert window.start.invoke() is None and not window.running


def test_an_empty_folder_gives_a_window_that_says_so(launcher) -> None:
    window = launcher()
    assert names(window) == [] and window.title.cget("text") == "No examples in this folder" and window.start.cget("state") == "disabled"


def test_the_readme_lists_every_example() -> None:
    readme = (EXAMPLES.parent / "README.md").read_text(encoding="utf-8")
    missing = [path.name for path in sorted(EXAMPLES.glob("*.py")) if f"`{path.name}`" not in readme and path.name not in readme.split("## Examples")[1]]
    assert missing == []
    assert f"holds {len(list(EXAMPLES.glob('*.py'))) - 1} programs" in readme
