"""The notes example, driven the way a person uses it: the list, the editor, the buttons and the questions."""

import runpy
import tkinter as tk
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from driving import button
from tkraft import dialogs, toast

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class Desk:
    """The program on a folder of its own, with the answers a person gives to its dialogs and what it told them."""

    def __init__(self, root: tk.Tk, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.root, self.folder = root, folder
        self.answers: list[Any] = []  # to the next questions, in order
        self.asked: list[str] = []
        self.told: list[str] = []

        def answer(question: str) -> Any:
            self.asked.append(question)
            return self.answers.pop(0)

        monkeypatch.setattr(dialogs.MessageDialog, "execute", lambda dialog: answer(dialog.message))
        monkeypatch.setattr(dialogs.InputDialog, "execute", lambda dialog: answer(dialog.title))
        monkeypatch.setattr(dialogs, "confirm", lambda _root, message, *_text, **_options: answer(message))
        monkeypatch.setattr(dialogs, "alert", lambda _root, _message, detail="", **_options: self.told.append(detail))
        monkeypatch.setattr(toast.Toast, "show", lambda _toast, text, **_options: self.told.append(text) or 0)
        program = runpy.run_path(str(EXAMPLES / "notes.py"), run_name="example")
        program["theme"].attach(root, {"mode": "light"})
        self.app = program["Notes"](root, folder)
        root.deiconify()
        root.update()

    def titles(self) -> list[str]:
        view = self.app.list.view
        return [view.row(row)["title"] for row in range(view.count())]

    def choose(self, title: str) -> None:
        self.app.list.select(self.titles().index(title))
        self.root.update()

    def type(self, text: str) -> None:
        self.app.editor.text.insert("end", text)
        self.root.update()

    def press(self, text: str) -> None:
        button(self.root, text).invoke()
        self.root.update()

    def read(self, title: str) -> str:
        return (self.folder / f"{title}.md").read_text(encoding="utf-8")


@pytest.fixture
def desk(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Desk]:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: errors.append(error))
    desk = Desk(tk_root, tmp_path / "notes", monkeypatch)
    yield desk
    tk_root.update()
    assert errors == []
    assert desk.answers == [], "a question that was expected was never asked"


def test_notes_starts_with_examples_and_saves_what_is_typed(desk: Desk) -> None:
    assert desk.titles() == ["Shopping list", "Trip to Lisbon", "Welcome"]
    assert desk.app.current == "Shopping list" and "Oat milk" in desk.app.editor.plain_text
    assert not desk.app.app.modified
    before = desk.read("Shopping list")
    desk.type("\nCandles")
    assert desk.app.app.modified and desk.read("Shopping list") == before, "typing alone writes nothing"
    desk.press("Save")
    assert desk.read("Shopping list").rstrip().endswith("- [ ] Candles") and "- [x] Coffee beans" in desk.read("Shopping list")
    assert not desk.app.app.modified and desk.app.words.text == "13 words"


def test_notes_asks_before_a_changed_note_is_left(desk: Desk) -> None:
    before = desk.read("Shopping list")
    desk.type("\nCandles")
    desk.answers = ["Cancel"]
    desk.choose("Welcome")
    assert desk.asked == ["Save the changes to Shopping list?"]
    assert desk.app.current == "Shopping list" and "Candles" in desk.app.editor.plain_text
    assert desk.app.list.selected_rows == [{"title": "Shopping list"}], "the list shows the note that stayed"
    desk.answers = ["Cancel"]
    assert desk.app.app.close() is False and desk.root.winfo_exists(), "the window stays open too"
    desk.answers = ["Discard"]
    desk.choose("Welcome")
    assert desk.app.current == "Welcome" and desk.read("Shopping list") == before
    desk.type("\nOne more line")
    desk.answers = ["Save"]
    desk.choose("Trip to Lisbon")
    assert desk.app.current == "Trip to Lisbon" and "One more line" in desk.read("Welcome")
    desk.choose("Welcome")
    assert len(desk.asked) == 4, "a note without changes is left without a question"


def test_notes_makes_renames_and_deletes_a_note(desk: Desk) -> None:
    desk.answers = ["Books to read"]
    desk.press("New")
    assert desk.read("Books to read") == "# Books to read\n" and desk.app.current == "Books to read"
    assert desk.titles() == ["Books to read", "Shopping list", "Trip to Lisbon", "Welcome"]
    desk.type("\nThe Leopard")
    desk.answers = ["Reading list"]
    desk.press("Rename")
    assert not (desk.folder / "Books to read.md").exists() and desk.read("Reading list") == "# Books to read\n"
    assert desk.app.current == "Reading list" and "The Leopard" in desk.app.editor.plain_text and desk.app.app.modified
    desk.press("Save")
    assert "The Leopard" in desk.read("Reading list")
    desk.answers = [False]
    desk.press("Delete")
    assert desk.asked[-1] == "Delete Reading list?" and (desk.folder / "Reading list.md").exists()
    desk.answers = [True]
    desk.press("Delete")
    assert not (desk.folder / "Reading list.md").exists() and "Reading list" not in desk.titles()
    assert desk.app.current is None and desk.app.editor.cget("state") == "disabled"
    desk.press("Delete")
    assert desk.told[-1] == "Choose a note first"


@pytest.mark.parametrize("name", ["a/b", "..", "  ", "shopping LIST", "what?"])
def test_notes_refuses_a_name_that_cannot_be_a_file_or_is_taken(desk: Desk, name: str) -> None:
    files = sorted(desk.folder.rglob("*"))
    desk.answers = [name]
    desk.press("New")
    assert len(desk.told) == 1 and sorted(desk.folder.rglob("*")) == files and desk.app.current == "Shopping list"
    desk.answers = [name]
    desk.press("Rename")
    assert len(desk.told) == 2 and sorted(desk.folder.rglob("*")) == files and desk.app.current == "Shopping list"


def test_notes_never_writes_over_a_note_it_could_not_read(desk: Desk) -> None:
    broken = desk.folder / "Old diary.md"
    broken.write_bytes(b"caf\xe9 in Latin-1\n")
    desk.app.fill_list()
    desk.choose("Old diary")
    assert len(desk.told) == 1 and desk.told[0].startswith("Old diary cannot be read")
    assert desk.app.current is None and desk.app.editor.cget("state") == "disabled" and desk.app.editor.plain_text == ""
    desk.press("Save")
    assert desk.told[-1] == "Choose a note first" and broken.read_bytes() == b"caf\xe9 in Latin-1\n"
    desk.choose("Welcome")
    assert desk.app.current == "Welcome" and desk.app.editor.cget("state") == "normal"


def test_notes_searches_names_and_texts(desk: Desk) -> None:
    desk.app.finder.value = "LEMONS"
    desk.app.finder.search()
    assert desk.titles() == ["Shopping list"]
    desk.app.finder.value = "lisbon"
    desk.app.finder.search()
    assert desk.titles() == ["Trip to Lisbon"] and desk.app.current == "Shopping list", "a search opens nothing"
    desk.choose("Trip to Lisbon")
    desk.app.finder.clear()
    assert len(desk.titles()) == 3 and desk.app.list.selected_rows == [{"title": "Trip to Lisbon"}]


def test_notes_keeps_a_folder_that_has_notes_as_it_is(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "Mine.md").write_text("Only *this* one\n", encoding="utf-8")
    desk = Desk(tk_root, tmp_path, monkeypatch)
    assert desk.titles() == ["Mine"] and [path.name for path in tmp_path.iterdir()] == ["Mine.md"]
    assert desk.app.editor.plain_text == "Only this one"


def test_notes_starts_from_the_command_line_on_the_folder_it_is_given(run_example, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["notes.py", str(tmp_path / "mine")])

    def look(root: tk.Tk) -> None:
        assert root.notes.folder == tmp_path / "mine" and root.notes.current == "Shopping list" and root.title() == "Shopping list, Notes"

    run_example("notes", look)
    assert sorted(path.name for path in (tmp_path / "mine").iterdir()) == ["Shopping list.md", "Trip to Lisbon.md", "Welcome.md"]
