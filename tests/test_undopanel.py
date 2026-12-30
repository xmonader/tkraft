"""UndoPanel: the lines of the history, going back and forth, the saved mark, failing steps and following the manager."""

from __future__ import annotations

import gc
import tkinter as tk
import weakref
from typing import Any

import pytest

from tkraft import theme, undo
from tkraft.undopanel import UndoPanel


def make(root: tk.Tk, count: int = 4, **options: Any) -> tuple[undo.UndoManager, UndoPanel, list[int]]:
    """A manager whose steps add to a list, and a panel on it."""
    root.deiconify()
    manager = undo.UndoManager(root)
    done: list[int] = []
    for number in range(1, count + 1):
        manager.execute(f"Step {number}", lambda number=number: done.append(number), lambda: done.pop())
    panel = UndoPanel(root, manager, **options)
    panel.pack(fill="both", expand=True)
    root.update()
    return manager, panel, done


def texts(panel: UndoPanel, tag: str = "name") -> list[str]:
    panel.update()
    return [panel.rows.itemcget(item, "text") for item in panel.rows.find_withtag(tag)]


def click(panel: UndoPanel, row: int) -> None:
    y = (row - panel.rows.top) * panel.rows.row_height + 5
    panel.rows.event_generate("<ButtonPress-1>", x=20, y=y)
    panel.rows.event_generate("<ButtonRelease-1>", x=20, y=y)
    panel.update()


def key(panel: UndoPanel, name: str) -> None:
    panel.rows.focus_force()
    panel.update()
    panel.rows.event_generate(f"<KeyPress-{name}>")
    panel.update()


def test_a_click_undoes_and_redoes_up_to_the_line(tk_root: tk.Tk) -> None:
    _manager, panel, done = make(tk_root)
    heard: list[int] = []
    panel.on_change = heard.append
    assert texts(panel) == ["Start", "Step 1", "Step 2", "Step 3", "Step 4"] and panel.value == 4
    click(panel, 1)
    assert done == [1] and panel.value == 1
    assert texts(panel, "done") == ["Start", "Step 1"] and texts(panel, "undone") == ["Step 2", "Step 3", "Step 4"]
    colours = {tag: panel.rows.itemcget(panel.rows.find_withtag(tag)[-1], "fill") for tag in ("done", "undone")}
    assert colours["done"] != colours["undone"]
    (tick,) = panel.rows.find_withtag("current")
    assert panel.rows.coords(tick)[1] == 1.5 * panel.rows.row_height
    click(panel, 3)
    assert done == [1, 2, 3]
    click(panel, 0)
    assert done == [] and heard == [1, 3, 0]


def test_the_keys_move_without_changing_until_enter(tk_root: tk.Tk) -> None:
    _manager, panel, done = make(tk_root)
    key(panel, "Up")
    key(panel, "Up")
    assert done == [1, 2, 3, 4] and panel.rows.current == 2
    key(panel, "Return")
    assert done == [1, 2]
    key(panel, "End")
    key(panel, "space")
    assert done == [1, 2, 3, 4]
    key(panel, "Home")
    key(panel, "KP_Enter")
    assert done == []


def test_the_panel_follows_the_manager_and_scrolls_to_the_current_line(tk_root: tk.Tk) -> None:
    manager, panel, _done = make(tk_root, count=60)
    assert panel.rows.row_box(60) is not None and panel.rows.row_box(0) is None
    manager.clear()
    assert texts(panel) == ["Start"] and panel.value == 0
    manager.record("Rename\nfile", lambda: None, lambda: None)
    assert texts(panel) == ["Start", "Rename file"] and panel.value == 1
    manager.undo()
    assert texts(panel, "undone") == ["Rename file"]
    panel.value = 1
    assert manager.can_undo and not manager.can_redo


def test_the_saved_state_is_marked(tk_root: tk.Tk) -> None:
    manager, panel, _done = make(tk_root)
    assert texts(panel, "saved") == []
    manager.mark_saved()
    assert texts(panel, "saved") == ["saved"]
    panel.value = 1
    (mark,) = panel.rows.find_withtag("saved")
    assert panel.rows.coords(mark)[1] == 4.5 * panel.rows.row_height


@pytest.mark.parametrize("going", ["undo", "redo"])
def test_a_step_that_raises_stops_the_jump_and_leaves_the_list_right(tk_root: tk.Tk, going: str) -> None:
    manager, panel, _done = make(tk_root, count=0)
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign]
    ran: list[str] = []

    def boom() -> None:
        raise OSError("disk gone")

    for name in "abcd":
        bad = name == "b" and going == "undo"
        late = name == "c" and going == "redo"
        manager.record(name, boom if bad else lambda name=name: ran.append(f"-{name}"), boom if late else lambda name=name: ran.append(f"+{name}"))
    if going == "redo":
        panel.value = 0
        ran.clear()
    panel.update()
    click(panel, 0 if going == "undo" else 4)
    assert [type(error) for error in errors] == [OSError]
    if going == "undo":
        assert ran == ["-d", "-c"] and manager.history == ("a", "c", "d") and panel.value == 1
    else:
        assert ran == ["+a", "+b"] and manager.history == ("a", "b", "d") and panel.value == 2
    assert texts(panel) == ["Start", *manager.history]
    assert texts(panel, "done") == ["Start", *manager.history[: panel.value]]


def test_a_click_on_an_out_of_date_list_changes_nothing(tk_root: tk.Tk) -> None:
    manager, panel, done = make(tk_root)
    manager.undo()  # the panel has not been drawn again yet
    panel._pick(0)
    assert done == [1, 2, 3] and panel.rows.position == 3


def test_disabled_does_nothing_and_a_wrong_argument_is_named(tk_root: tk.Tk) -> None:
    manager, panel, done = make(tk_root, state="disabled")
    click(panel, 0)
    key(panel, "Return")
    assert done == [1, 2, 3, 4] and panel.cget("state") == "disabled"
    panel.configure(state="normal")
    click(panel, 0)
    assert done == []
    for options, match in (({"state": "off"}, "state"), ({"width": 0}, "width"), ({"height": "tall"}, "height")):
        with pytest.raises(ValueError, match=match):
            UndoPanel(tk_root, manager, **options)
    with pytest.raises(ValueError, match="manager"):
        UndoPanel(tk_root, None)  # type: ignore[arg-type]
    for position in (-1, 5, 1.5):
        with pytest.raises(ValueError, match="value"):
            panel.value = position


def test_a_destroyed_panel_is_let_go_of(tk_root: tk.Tk) -> None:
    manager, panel, _done = make(tk_root)
    manager.undo()  # a redraw is waiting
    gone = weakref.ref(panel)
    panel.destroy()
    assert manager._listeners == []
    del panel
    for _turn in range(5):
        tk_root.update()
    gc.collect()
    assert gone() is None
    manager.redo()


@pytest.mark.parametrize(("style", "mode"), [("modern", "dark"), ("win95", "light"), ("beos", "light")])
def test_it_draws_in_every_style_without_a_box_too(tk_root: tk.Tk, style: str, mode: str) -> None:
    theme.attach(tk_root, {"style": style, "mode": mode})
    _manager, panel, _done = make(tk_root, outlined=False)
    assert panel.backing is None
    theme.get(tk_root).set_contrast("high")
    panel.value = 2
    assert texts(panel, "undone") == ["Step 3", "Step 4"]


def test_a_jump_ends_when_a_listener_puts_back_every_step_it_takes(tk_root: tk.Tk) -> None:
    manager, panel, _done = make(tk_root)
    calls: list[int] = []

    def put_back(history: undo.UndoManager) -> None:
        calls.append(len(history))
        if len(calls) < 50 and len(history) < 4:  # the limit only keeps a broken panel from hanging the test
            history.record("Put back", lambda: None, lambda: None)

    manager.watch(put_back)
    panel.value = 0
    assert len(calls) == 2  # one step taken back, one recorded by the listener
