"""UndoManager: stacks, merging, limits, groups, keys, Action state, typing in Entry and Text."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from tkraft import undo as u
from tkraft.actions import Action


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def manager(root: tk.Tk, **options: Any) -> tuple[u.UndoManager, Clock]:
    clock = Clock()
    return u.UndoManager(root, clock=clock, **options), clock


def counter() -> tuple[dict, Any, Any]:
    state = {"n": 0}

    def add(delta: int):
        def do() -> None:
            state["n"] += delta
        return do

    return state, add, lambda delta: add(-delta)


def test_undo_and_redo_walk_the_stacks_and_a_new_step_clears_redo(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root)
    state, add, sub = counter()
    for delta in (1, 10, 100):
        undo.execute(f"add {delta}", add(delta), sub(delta))
    assert state["n"] == 111 and undo.undo_name == "add 100" and len(undo) == 3
    assert undo.undo() and state["n"] == 11 and undo.redo_name == "add 100"
    assert undo.undo() and undo.undo() and state["n"] == 0
    assert not undo.undo() and not undo.can_undo
    assert undo.redo() and state["n"] == 1
    undo.execute("add 5", add(5), sub(5))
    assert not undo.can_redo and state["n"] == 6
    assert not undo.redo()


def test_the_limit_drops_the_oldest_steps(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root, limit=3)
    state, add, sub = counter()
    for delta in range(1, 8):
        undo.execute(str(delta), add(delta), sub(delta))
    assert len(undo) == 3
    while undo.undo():
        pass
    assert state["n"] == 1 + 2 + 3 + 4  # the first four could no longer be undone


def test_steps_with_one_merge_key_inside_the_window_become_one(tk_root: tk.Tk) -> None:
    undo, clock = manager(tk_root, merge_ms=500)
    state = {"text": ""}

    def type_char(char: str) -> None:
        before = state["text"]
        state["text"] += char
        after = state["text"]
        undo.record("Typing", lambda: state.update(text=before), lambda: state.update(text=after), merge_key="k")
        clock.now += 0.2

    for char in "hello":
        type_char(char)
    assert len(undo) == 1
    clock.now += 2  # a pause longer than merge_ms
    type_char("!")
    assert len(undo) == 2 and state["text"] == "hello!"
    undo.undo()
    assert state["text"] == "hello"
    undo.undo()
    assert state["text"] == ""
    undo.redo()
    assert state["text"] == "hello"  # the redo of the merged step is the latest one


def test_other_keys_and_an_unmergeable_step_after_undo_do_not_merge(tk_root: tk.Tk) -> None:
    undo, clock = manager(tk_root)
    undo.record("a", lambda: None, lambda: None, merge_key="x")
    undo.record("b", lambda: None, lambda: None, merge_key="y")
    undo.record("c", lambda: None, lambda: None)
    undo.record("d", lambda: None, lambda: None)
    assert len(undo) == 4
    undo.undo()
    undo.redo()
    undo.record("e", lambda: None, lambda: None, merge_key="y")
    assert len(undo) == 5  # a step that was redone is never merged into


def test_a_group_is_one_step_and_an_empty_group_adds_none(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root)
    state, add, sub = counter()
    with undo.group("Paste"):
        undo.execute("a", add(1), sub(1))
        with undo.group("inner"):
            undo.execute("b", add(10), sub(10))
        undo.execute("c", add(100), sub(100))
    with undo.group("nothing"):
        pass
    assert len(undo) == 1 and undo.undo_name == "Paste" and state["n"] == 111
    undo.undo()
    assert state["n"] == 0
    undo.redo()
    assert state["n"] == 111


def test_a_group_that_fails_keeps_what_was_recorded(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root)
    state, add, sub = counter()
    with pytest.raises(RuntimeError), undo.group("partial"):
        undo.execute("a", add(1), sub(1))
        raise RuntimeError("stop")
    assert len(undo) == 1 and undo.undo() and state["n"] == 0


def test_execute_records_nothing_when_the_change_fails(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root)
    with pytest.raises(ZeroDivisionError):
        undo.execute("bad", lambda: 1 / 0, lambda: None)
    assert len(undo) == 0


def test_changes_made_while_undoing_are_not_recorded(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root)
    state = {"v": 0}

    def change(value: int) -> None:
        old = state["v"]
        state["v"] = value
        undo.record("set", lambda: change(old), lambda: change(value))  # a handler that records its own undo

    change(5)
    assert len(undo) == 1
    undo.undo()
    assert state["v"] == 0 and len(undo) == 0 and undo.can_redo


def test_a_step_that_raises_is_dropped_reported_and_the_rest_works(tk_root: tk.Tk, monkeypatch) -> None:
    undo, _ = manager(tk_root)
    errors: list[type] = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda *info: errors.append(info[0]))
    state, add, sub = counter()
    undo.execute("ok", add(1), sub(1))
    undo.record("bad", lambda: 1 / 0, lambda: None)
    assert undo.undo() is False and errors == [ZeroDivisionError]
    assert len(undo) == 1 and not undo.can_redo
    assert undo.undo() and state["n"] == 0


def test_bad_settings_are_refused(tk_root: tk.Tk) -> None:
    for options in ({"limit": 0}, {"limit": True}, {"limit": 2.5}, {"merge_ms": -1}):
        with pytest.raises(ValueError):
            u.UndoManager(tk_root, **options)


def test_changed_fires_and_the_actions_follow_the_stacks(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root)
    edit_undo, edit_redo = Action(tk_root, text="Undo"), Action(tk_root, text="Redo")
    undo.undo_action, undo.redo_action = edit_undo, edit_redo
    seen: list[tuple] = []
    undo.changed = lambda m: seen.append((m.can_undo, m.can_redo))
    assert (edit_undo.enabled, edit_redo.enabled) == (False, False)
    undo.record("Rename", lambda: None, lambda: None)
    assert (edit_undo.enabled, edit_redo.enabled, edit_undo.text) == (True, False, "Undo Rename")
    edit_undo.invoke()  # the menu item runs the manager
    assert (edit_undo.enabled, edit_redo.enabled, edit_redo.text, edit_undo.text) == (False, True, "Redo Rename", "Undo")
    edit_redo.invoke()
    assert seen == [(True, False), (False, True), (True, False)]


def test_a_handler_the_form_gave_the_action_is_kept(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root)
    action = Action(tk_root, text="Undo")
    action.command = lambda: None
    command = action.command
    undo.undo_action = action
    assert action.command is command


def press(root: tk.Tk, widget: tk.Misc, sequence: str) -> None:
    root.deiconify()
    root.update()
    widget.focus_force()
    root.update()
    widget.event_generate(sequence)
    root.update()


def test_ctrl_z_ctrl_y_and_ctrl_shift_z_work_from_any_widget(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root)
    entry = tk.Entry(tk_root)
    entry.pack()
    state, add, sub = counter()
    undo.execute("a", add(1), sub(1))
    undo.execute("b", add(2), sub(2))
    press(tk_root, entry, "<Control-z>")
    assert state["n"] == 1
    press(tk_root, entry, "<Control-y>")
    assert state["n"] == 3
    press(tk_root, entry, "<Control-z>")
    press(tk_root, entry, "<Control-Z>")  # Ctrl+Shift+Z
    assert state["n"] == 3


def test_bind_keys_off_leaves_the_keys_alone(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root, bind_keys=False)
    entry = tk.Entry(tk_root)
    entry.pack()
    state, add, sub = counter()
    undo.execute("a", add(1), sub(1))
    press(tk_root, entry, "<Control-z>")
    assert state["n"] == 1


def test_a_text_with_its_own_undo_keeps_ctrl_z(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root)
    text = tk.Text(tk_root, undo=True)
    text.pack()
    state, add, sub = counter()
    undo.execute("a", add(1), sub(1))
    press(tk_root, text, "<Control-z>")
    assert state["n"] == 1  # Tk's own undo took it


# -- typing -----------------------------------------------------------------------------------------


def type_into(root: tk.Tk, widget: Any, text: str) -> None:
    widget.focus_force()
    root.update()
    for char in text:
        widget.insert("end", char) if isinstance(widget, tk.Text) else widget.insert("end", char)
        widget.event_generate("<KeyRelease>")
        root.update()


def test_typing_in_an_entry_is_one_merged_step_that_undo_and_redo_restore(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    undo, _ = manager(tk_root)
    entry = tk.Entry(tk_root)
    entry.pack()
    undo.attach(entry)
    type_into(tk_root, entry, "hello")
    assert len(undo) == 1 and entry.get() == "hello"
    undo.undo()
    assert entry.get() == ""
    undo.redo()
    assert entry.get() == "hello"


def test_typing_in_a_text_is_one_step_and_native_undo_is_switched_off(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    undo, _ = manager(tk_root)
    text = tk.Text(tk_root, undo=True)
    text.pack()
    undo.attach(text)
    assert not text.cget("undo")
    for char in "abc\ndef":
        text.insert("end", char)
        tk_root.update()
    assert len(undo) == 1 and text.get("1.0", "end-1c") == "abc\ndef"
    undo.undo()
    assert text.get("1.0", "end-1c") == ""
    undo.redo()
    assert text.get("1.0", "end-1c") == "abc\ndef"


def test_a_programmatic_change_of_an_entry_is_an_undoable_step_too(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    undo, clock = manager(tk_root)
    entry = tk.Entry(tk_root)
    entry.pack()
    entry.insert(0, "start")
    undo.attach(entry)
    clock.now += 5
    entry.delete(0, "end")
    entry.insert(0, "replaced")
    entry.focus_force()
    tk_root.update()
    entry.event_generate("<FocusOut>")
    tk_root.update()
    undo.undo()
    assert entry.get() == "start"


def test_attach_refuses_a_widget_it_cannot_follow(tk_root: tk.Tk) -> None:
    with pytest.raises(TypeError, match="record"):
        u.UndoManager(tk_root).attach(tk.Frame(tk_root))


def test_history_lists_done_and_undone_steps_in_order_and_watchers_hear_of_changes(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root)
    heard: list[tuple[str, ...]] = []
    own: list[int] = []
    undo.changed = lambda m: own.append(len(m))

    def listen(m: u.UndoManager) -> None:
        heard.append(m.history)

    undo.watch(listen)
    undo.watch(listen)
    for name in "abc":
        undo.record(name, lambda: None, lambda: None)
    undo.undo()
    undo.undo()
    assert undo.history == ("a", "b", "c") and len(undo) == 1
    assert len(heard) == 5 and own == [1, 2, 3, 2, 1]
    undo.unwatch(listen)
    undo.unwatch(listen)
    undo.clear()
    assert len(heard) == 5 and undo.history == ()


def test_the_saved_state_is_followed_through_undo_merging_the_limit_and_clear(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root, limit=3)

    def step(name: str, key: Any = None) -> None:
        undo.record(name, lambda: None, lambda: None, merge_key=key)

    assert undo.saved is None
    undo.mark_saved()
    assert undo.saved == 0
    step("a", "k")
    undo.mark_saved()
    step("b", "k")  # a change after saving is a step of its own
    assert undo.history == ("a", "b") and undo.saved == 1
    undo.undo()
    assert undo.saved == 1
    undo.undo()
    step("c")  # the saved state was among the undone steps that are gone now
    assert undo.saved is None
    undo.mark_saved()
    for name in "def":
        step(name)
    assert undo.history == ("d", "e", "f") and undo.saved == 0  # the oldest was the saved one: it is the start now
    step("g")
    assert undo.saved is None
    undo.mark_saved()
    undo.clear()
    assert undo.saved == 0
    step("h")
    undo.clear()
    assert undo.saved is None


def test_a_step_that_fails_leaves_no_saved_position(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root)
    tk_root.report_callback_exception = lambda *_: None  # type: ignore[method-assign]
    undo.record("a", lambda: None, lambda: None)
    undo.mark_saved()
    undo.record("b", lambda: 1 / 0, lambda: None)
    assert not undo.undo()
    assert undo.saved is None and undo.history == ("a",)


def test_saving_in_the_middle_of_a_group_marks_no_position(tk_root: tk.Tk) -> None:
    undo, _ = manager(tk_root)
    undo.record("a", lambda: None, lambda: None)
    with undo.group("g"):
        undo.record("b", lambda: None, lambda: None)
        undo.mark_saved()  # the saved data holds half of the group
        undo.record("c", lambda: None, lambda: None)
    assert undo.saved is None
    undo.undo()
    assert undo.saved is None
