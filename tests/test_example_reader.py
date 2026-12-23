"""The Markdown reader example, driven the way a person uses it: the tree, the outline, the links and the find window."""

import runpy
import tkinter as tk
import webbrowser
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from tkraft import dialogs, theme, toast

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
GUIDE = "# Guide\n\nRead [the manual](docs/manual.md#second-part), [the start](#use) or [the web](https://www.python.org/about/).\n\n## Install\n\nCopy the folder.\n\n### On Linux\n\nUse the package.\n\n## Use\n\nStart it.\n"
MANUAL = "# Manual\n\n" + "".join(f"Paragraph {number} of the first part.\n\n" for number in range(1, 90)) + "## Second part\n\nThe needle is here.\n\n" + "More of the second part.\n\n" * 60
SEEN: list[str] = []  # what the program told the person, newest last


def outline(app: Any, parent: str = "") -> list[Any]:
    """The outline as nested lists of titles."""
    return [[app.outline.get(node)["text"], *outline(app, node)] for node in app.outline.child_ids(parent)]


def top_line(app: Any) -> str:
    """The first line of the page that the window shows now."""
    line = app.view.index("@0,0").split(".")[0]
    return app.view.get(f"{line}.0", f"{line}.end")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    for name, text in (("README.md", GUIDE), ("docs/manual.md", MANUAL), ("docs/api.md", "# Calls\n"), ("notes.txt", "not Markdown"), (".git/HEAD.md", "# Hidden"), ("node_modules/pkg/README.md", "# Somebody else's")):
        (tmp_path / "book" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "book" / name).write_text(text, encoding="utf-8")
    (tmp_path / "book" / "broken.md").write_bytes(b"# Caf\xe9\n")
    return tmp_path / "book"


@pytest.fixture
def start(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Any]]:
    errors: list[Any] = []
    SEEN.clear()
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: errors.append(error))
    monkeypatch.setattr(toast.Toast, "show", lambda _toast, text, **_options: SEEN.append(text) or 0)

    def build(*where: Any) -> Any:
        program = runpy.run_path(str(EXAMPLES / "reader.py"), run_name="example")
        program["theme"].attach(tk_root, {"mode": "light"})
        app = program["Reader"](tk_root, *where)
        tk_root.deiconify()
        tk_root.update()
        return app

    yield build
    tk_root.update()
    assert errors == []


def test_reader_lists_the_markdown_files_and_shows_the_one_that_is_chosen(start, tk_root: tk.Tk, folder: Path) -> None:
    app = start(folder)
    assert app.files.child_ids("") == ["broken.md", "README.md", "docs"] and app.files.child_ids("docs") == ["docs/api.md", "docs/manual.md"]
    assert app.page == folder / "README.md" and app.files.selection == ["README.md"] and app.app.title == "README.md, Reader"
    assert outline(app) == [["Guide", ["Install", ["On Linux"]], ["Use"]]]
    assert "Read the manual, the start or the web." in app.view.get("1.0", "end") and app.words.text == "21 words"
    app.files.select("docs/manual.md")
    tk_root.update()
    assert app.page == folder / "docs" / "manual.md" and outline(app) == [["Manual", ["Second part"]]]
    assert top_line(app) == "Manual" and app.words.text == "841 words"
    app.files.select("docs")
    tk_root.update()
    assert app.page == folder / "docs" / "manual.md" and SEEN == [], "a folder is not a page"


def test_reader_jumps_to_a_heading_and_finds_a_word(start, tk_root: tk.Tk, folder: Path) -> None:
    app = start(folder)
    app.files.select("docs/manual.md")
    tk_root.update()
    second = app.outline.child_ids(app.outline.child_ids("")[0])[0]
    app.outline.select(second)
    tk_root.update()
    assert top_line(app) == "Second part"
    app.view.yview_moveto(0)
    app.tools["Find"].invoke()
    app.finder.query = "NEEDLE"
    assert app.finder.find_next() is True
    start_of, end_of = app.view.tag_ranges("sel")
    assert app.view.get(start_of, end_of) == "needle" and app.view.bbox(start_of) is not None, "the match is selected and in sight"
    app.finder.query = "haystack"
    assert app.finder.find_next() is False and app.finder.status != ""
    app.finder.close()


def test_reader_follows_links_to_pages_sections_and_the_web(start, tk_root: tk.Tk, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    visited: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda address, *_how: visited.append(address))
    app = start(folder)
    assert sorted(app.view.links.values()) == ["#use", "docs/manual.md#second-part", "https://www.python.org/about/"]
    app.view.on_link("https://www.python.org/about/")  # what the view does with a click on a link
    assert visited == ["https://www.python.org/about/"] and app.page == folder / "README.md"
    app.view.on_link("missing.md")
    app.view.on_link("notes.txt")
    assert SEEN == ["missing.md is not a Markdown file", "notes.txt is not a Markdown file"] and app.page == folder / "README.md"
    app.view.on_link("docs/manual.md#second-part")
    tk_root.update()
    assert app.page == folder / "docs" / "manual.md" and app.files.selection == ["docs/manual.md"] and top_line(app) == "Second part"
    assert visited == ["https://www.python.org/about/"]


def test_reader_keeps_the_page_when_a_file_cannot_be_read(start, tk_root: tk.Tk, folder: Path) -> None:
    app = start(folder)
    shown = app.view.get("1.0", "end")
    app.files.select("broken.md")
    tk_root.update()
    assert len(SEEN) == 1 and SEEN[0].startswith("broken.md cannot be read")
    assert app.page == folder / "README.md" and app.view.get("1.0", "end") == shown and app.files.selection == ["README.md"]
    (folder / "docs" / "manual.md").unlink()
    app.files.select("docs/manual.md")
    tk_root.update()
    assert len(SEEN) == 2 and SEEN[1].startswith("manual.md cannot be read") and app.page == folder / "README.md"


def test_reader_switches_between_light_and_dark(start, tk_root: tk.Tk, folder: Path) -> None:
    app = start(folder)
    light = str(app.view.cget("background"))
    app.tools["Light or dark"].invoke()
    tk_root.update()
    assert theme.get(tk_root).mode == "dark" and str(app.view.cget("background")) != light
    app.tools["Light or dark"].invoke()
    tk_root.update()
    assert theme.get(tk_root).mode == "light" and str(app.view.cget("background")) == light


def test_reader_opens_another_folder_and_says_when_it_has_nothing(start, tk_root: tk.Tk, folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[str | None] = [None, str(folder / "docs"), str(tmp_path / "empty")]
    monkeypatch.setattr(dialogs.FolderDialog, "execute", lambda _dialog: answers.pop(0))
    (tmp_path / "empty").mkdir()
    app = start(folder, ("README.md", "docs"))
    assert app.files.child_ids("") == ["README.md", "docs"], "only the named files and folders"
    app.tools["Open folder"].invoke()
    assert app.folder == folder and app.page == folder / "README.md", "a cancelled dialog changes nothing"
    app.tools["Open folder"].invoke()
    tk_root.update()
    assert app.folder == folder / "docs" and app.files.child_ids("") == ["api.md", "manual.md"] and app.page == folder / "docs" / "api.md"
    assert app.where.text == str(folder / "docs")
    app.tools["Open folder"].invoke()
    tk_root.update()
    assert app.files.child_ids("") == [] and app.page is None and outline(app) == [["Nothing to read"]] and app.app.title == "Reader"


def test_reader_starts_on_the_documents_of_the_library(run_example, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["reader.py"])

    def read(root: tk.Tk) -> None:
        app = root.reader
        assert app.files.child_ids("") == ["README.md", "CHANGELOG.md", "docs"] and app.page.name == "README.md"
        assert app.outline.child_ids("") and "design.md" in [app.files.get(node)["text"] for node in app.files.child_ids("docs")]

    run_example("reader", read)
