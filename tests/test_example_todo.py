"""The task list example: every change by hand, undone and redone, kept in the settings file, and a broken file survived."""

import json
import runpy
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from driving import button, wait_for, widgets
from tkraft import cards, dialogs, feedback, press, toggles

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "todo.py"


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


def start(root: tk.Tk, folder: Path) -> Any:
    todo = runpy.run_path(str(EXAMPLE), run_name="example")["Todo"](root, folder)
    root.geometry("620x640+0+0")
    root.deiconify()
    root.update()
    return todo


def add(todo: Any, *texts: str) -> None:
    for text in texts:
        todo.entry.value = text
        button(todo.root, "Add").invoke()
    todo.root.update()


def rows(todo: Any) -> list[tk.Frame]:
    return [row for row in todo.list.body.winfo_children() if type(row) is tk.Frame]


def shown(todo: Any) -> list[str]:
    return [next(str(w.cget("text")) for w in widgets(row) if isinstance(w, tk.Label) and w.cget("text")) for row in rows(todo)]


def names(todo: Any) -> list[str]:
    return [("x " if task["done"] else "") + task["text"] for task in todo.tasks]


def press_key(todo: Any, sequence: str) -> None:
    """A key pressed while the cursor is in the field, where a person's hands are."""
    todo.entry.focus_force()
    todo.root.update()
    todo.entry.entry.event_generate(sequence)
    todo.root.update()


def saved(folder: Path) -> dict[str, Any]:
    return json.loads((folder / "settings.json").read_text(encoding="utf-8"))


def test_tasks_are_added_ticked_edited_and_deleted_and_bad_text_is_refused(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, errors: list[Any]) -> None:
    todo = start(tk_root, tmp_path)
    assert any(isinstance(w, cards.EmptyState) for w in widgets(todo.list.body)), "an empty list says that it is empty"
    add(todo, "  Buy   milk ")
    todo.entry.value = "Call the plumber"
    press_key(todo, "<Return>")
    assert shown(todo) == ["Buy milk", "Call the plumber"] and todo.entry.value == ""

    button(tk_root, "Add").invoke()
    assert str(todo.note.cget("text")) == "A task needs some text." and todo.entry.invalid and len(todo.tasks) == 2
    todo.entry.value = "x" * 201
    button(tk_root, "Add").invoke()
    assert "at most 200 characters, this one has 201" in str(todo.note.cget("text")) and len(todo.tasks) == 2
    todo.entry.value = "Water the plants"
    assert str(todo.note.cget("text")) == "" and not todo.entry.invalid, "the reason goes away when the text changes"
    add(todo, "Water the plants")

    next(w for w in widgets(rows(todo)[1]) if isinstance(w, toggles.Checkbox)).toggle()
    tk_root.update()
    assert names(todo) == ["Buy milk", "x Call the plumber", "Water the plants"] and str(todo.count.cget("text")) == "2 open, 1 done"

    answers = iter(["Buy oat milk", None, "   ", "y" * 201])
    asked: list[str] = []
    monkeypatch.setattr(dialogs.InputDialog, "__init__", lambda self, _master, **options: asked.append(options["initial"]))
    monkeypatch.setattr(dialogs.InputDialog, "execute", lambda _self: next(answers))
    for _attempt in range(4):  # an answer, a cancelled dialog, an answer of spaces and one that is too long
        next(w for w in widgets(rows(todo)[0]) if isinstance(w, press.IconButton) and w.icon == "edit").invoke()
        tk_root.update()
    assert asked == ["Buy milk", "Buy oat milk", "Buy oat milk", "Buy oat milk"] and shown(todo)[0] == "Buy oat milk"
    assert "at most 200 characters" in todo.toast.history[-1][2]

    next(w for w in widgets(rows(todo)[2]) if isinstance(w, press.IconButton) and w.icon == "trash").invoke()
    tk_root.update()
    assert names(todo) == ["Buy oat milk", "x Call the plumber"] and "Deleted: Water the plants" in todo.toast.history[-1][2]
    assert errors == []


def test_every_change_is_undone_and_redone_with_the_keys_one_step_at_a_time(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    todo = start(tk_root, tmp_path)
    assert not todo.undo.undo_action.enabled
    add(todo, "One", "Two", "Three")
    assert todo.undo.undo_action.text == "Undo Add task"
    todo.select(0)
    press_key(todo, "<Control-m>")
    press_key(todo, "<Alt-Down>")
    press_key(todo, "<Control-r>")
    assert names(todo) == ["Two", "Three"] and todo.selected is None
    seen = []
    for _step in range(3):
        press_key(todo, "<Control-z>")
        seen.append(names(todo))
        assert todo.selected == [1, 0, 0][_step], "the task that was selected before the change is selected again"
    assert seen == [["Two", "x One", "Three"], ["x One", "Two", "Three"], ["One", "Two", "Three"]]
    assert todo.undo.redo_action.text == "Redo Finish task" and shown(todo) == ["One", "Two", "Three"]
    press_key(todo, "<Control-y>")
    press_key(todo, "<Control-y>")
    assert names(todo) == ["Two", "x One", "Three"] and todo.selected == 1
    add(todo, "Four")
    assert not todo.undo.redo_action.enabled, "a new change ends what could be redone"
    todo.clear.invoke()
    assert names(todo) == ["Two", "Three", "Four"] and not todo.clear.enabled
    press_key(todo, "<Control-z>")
    assert names(todo) == ["Two", "x One", "Three", "Four"]
    assert errors == []


def test_a_task_is_dragged_by_its_handle_onto_another_row(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    todo = start(tk_root, tmp_path)
    add(todo, "One", "Two", "Three")

    def drag(index: int, onto: int) -> None:
        handle = next(w for w in widgets(rows(todo)[index]) if isinstance(w, tk.Label) and w.cget("image"))
        target = rows(todo)[onto]
        x0, y0, x1, y1 = handle.winfo_rootx() + 5, handle.winfo_rooty() + 5, target.winfo_rootx() + 80, target.winfo_rooty() + 8
        for sequence, x, y in (("<ButtonPress-1>", x0, y0), ("<B1-Motion>", x0 + 30, y0), ("<B1-Motion>", x1, y1), ("<ButtonRelease-1>", x1, y1)):
            handle.event_generate(sequence, x=5, y=5, rootx=x, rooty=y)
            tk_root.update()

    drag(0, 2)
    assert names(todo) == ["Two", "Three", "One"] == shown(todo) and todo.selected == 2
    drag(1, 0)
    assert names(todo) == ["Three", "Two", "One"]
    drag(1, 1)
    assert names(todo) == ["Three", "Two", "One"] and todo.undo.undo_name == "Move task"
    todo.undo.undo()
    todo.undo.undo()
    assert names(todo) == ["One", "Two", "Three"] and not [w for w in tk_root.winfo_children() if isinstance(w, tk.Toplevel)]
    assert errors == []


def test_the_filter_and_the_palette_choose_what_is_shown_and_run_commands(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    todo = start(tk_root, tmp_path)
    add(todo, "One", "Two", "Three")
    todo.toggle(1)
    todo.filter.choose(1)
    assert shown(todo) == ["One", "Three"] and todo.settings["filter"] == "Open"
    todo.filter.choose(2)
    assert shown(todo) == ["Two"]

    def palette(words: str) -> None:
        press_key(todo, "<Control-k>")
        assert todo.palette.is_open
        todo.palette.entry.insert(0, words)
        tk_root.update()
        todo.palette.entry.event_generate("<Return>")
        tk_root.update()

    palette("show all")
    assert shown(todo) == ["One", "Two", "Three"] and todo.filter.value == "All" and todo.settings["filter"] == "All"
    palette("delete task")
    assert len(todo.tasks) == 3 and todo.toast.history[-1][1:] == ("warning", "Select a task first.")
    todo.select(2)
    palette("delete task")
    assert names(todo) == ["One", "x Two"]
    palette("undo")
    assert names(todo) == ["One", "x Two", "Three"]
    palette("clear finished")
    assert names(todo) == ["One", "Three"]
    palette("clear finished")
    assert todo.toast.history[-1][2] == "No task is finished."
    assert errors == []


def test_the_list_and_the_filter_come_back_from_the_file(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    todo = start(tk_root, tmp_path)
    add(todo, "One", "Two")
    todo.toggle(0)
    todo.filter.choose(2)
    assert saved(tmp_path)["tasks"] == [{"text": "One", "done": True}, {"text": "Two", "done": False}], "a change is on disk at once"
    wait_for(tk_root, lambda: saved(tmp_path)["filter"] == "Done")  # a preference is written a moment after it changed
    for child in tk_root.winfo_children():
        child.destroy()
    again = start(tk_root, tmp_path)
    assert names(again) == ["x One", "Two"] and again.filter.value == "Done" and shown(again) == ["One"]
    assert not [w for w in widgets(tk_root) if isinstance(w, feedback.Alert)]
    assert errors == []


def test_a_file_that_cannot_be_read_is_kept_aside_and_said(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    (tmp_path / "settings.json").write_text('{"tasks": [{"text": "half a fi', encoding="utf-8")
    todo = start(tk_root, tmp_path)
    alert = next(w for w in widgets(tk_root) if isinstance(w, feedback.Alert))
    assert todo.tasks == [] and "could not be read" in alert.text and ".bad" in alert.text
    assert (tmp_path / "settings.json.bad").read_text(encoding="utf-8") == '{"tasks": [{"text": "half a fi'
    add(todo, "Start again")
    for child in tk_root.winfo_children():
        child.destroy()
    (tmp_path / "settings.json").write_text("broken a second time", encoding="utf-8")
    start(tk_root, tmp_path)
    assert (tmp_path / "settings.json.bad").read_text(encoding="utf-8") == "broken a second time", "the second one is kept as well"
    assert (tmp_path / "settings.json.bad.1").read_text(encoding="utf-8") == '{"tasks": [{"text": "half a fi'
    for child in tk_root.winfo_children():
        child.destroy()
    todo = start(tk_root, tmp_path)
    assert not [w for w in widgets(tk_root) if isinstance(w, feedback.Alert)], "a file that reads well is not complained about"
    add(todo, "Start again")
    assert saved(tmp_path)["tasks"] == [{"text": "Start again", "done": False}]
    assert errors == []


def test_a_list_that_cannot_be_saved_is_said_and_stays_in_the_window(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    (tmp_path / "taken").write_text("a file where a folder is needed", encoding="utf-8")
    todo = start(tk_root, tmp_path / "taken" / "todo")
    add(todo, "Not lost yet")
    assert shown(todo) == ["Not lost yet"] and todo.toast.history[-1][1] == "error" and "could not be saved" in todo.toast.history[-1][2]
    assert (tmp_path / "taken").read_text(encoding="utf-8") == "a file where a folder is needed"
    assert errors == []


def test_saved_entries_that_are_not_tasks_are_left_out_and_counted(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    content = {"tasks": [{"text": "Real", "done": True}, 7, {"text": "   "}, {"done": True}, {"text": "No done key"}], "filter": "Sideways"}
    (tmp_path / "settings.json").write_text(json.dumps(content), encoding="utf-8")
    todo = start(tk_root, tmp_path)
    assert names(todo) == ["x Real", "No done key"] and todo.filter.value == "All"
    assert "3 saved entries were not tasks" in next(w for w in widgets(tk_root) if isinstance(w, feedback.Alert)).text
    add(todo, "One more")
    assert len(saved(tmp_path)["tasks"]) == 3 and json.loads((tmp_path / "settings.json.before").read_text(encoding="utf-8")) == content
    assert errors == []


def test_under_a_filter_a_task_moves_past_the_hidden_ones_to_its_shown_neighbour(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    todo = start(tk_root, tmp_path)
    add(todo, "One", "Two", "Three", "Four")
    todo.toggle(1)
    todo.toggle(2)
    todo.choose_filter("Open")
    tk_root.update()
    assert shown(todo) == ["One", "Four"]
    todo.select(3)
    press_key(todo, "<Alt-Up>")
    assert shown(todo) == ["Four", "One"] and todo.tasks[todo.selected]["text"] == "Four", "one press changes what the person sees"
    press_key(todo, "<Alt-Up>")
    assert shown(todo) == ["Four", "One"], "the first shown task has nowhere to go"
    press_key(todo, "<Alt-Down>")
    assert shown(todo) == ["One", "Four"] and names(todo) == ["One", "Four", "x Two", "x Three"]
    assert errors == []
