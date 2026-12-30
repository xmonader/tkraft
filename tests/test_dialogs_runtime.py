"""Multi-file open, folder, input and progress dialogs, driven through real windows."""

from __future__ import annotations

import gc
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Any

import pytest

from tkraft import dialogs, theme, toggles
from tkraft.settings import Settings
from tkraft.tasks import BackgroundTask


def dialog_window(root: tk.Tk) -> tk.Toplevel:
    return next(child for child in root.winfo_children() if isinstance(child, tk.Toplevel))


def find(widget: tk.Misc, kind: type) -> list[Any]:
    found = [widget] if isinstance(widget, kind) else []
    for child in widget.winfo_children():
        found += find(child, kind)
    return found


def button(window: tk.Misc, text: str) -> ttk.Button:
    return next(item for item in find(window, ttk.Button) if item.cget("text") == text)


# -- OpenDialog ----------------------------------------------------------------------------------


def test_multiple_returns_a_list_and_an_empty_list_when_cancelled(tk_root: tk.Tk, monkeypatch) -> None:
    seen: dict[str, Any] = {}

    def fake(**options: Any) -> Any:
        seen.update(options)
        return ("/a/one.txt", "/b/two.txt")

    monkeypatch.setattr(filedialog, "askopenfilenames", fake)
    dialog = dialogs.OpenDialog(tk_root, title="Pick", filetypes=("Text|*.txt",), multiple=True)
    assert dialog.execute() == ["/a/one.txt", "/b/two.txt"]
    assert seen["title"] == "Pick" and seen["filetypes"] == [("Text", "*.txt")] and seen["parent"] is tk_root
    monkeypatch.setattr(filedialog, "askopenfilenames", lambda **o: "")
    assert dialog.execute() == []
    monkeypatch.setattr(filedialog, "askopenfilenames", lambda **o: "{/a/with space.txt} /b/x.txt")
    assert dialog.execute() == ["/a/with space.txt", "/b/x.txt"]


def test_single_mode_still_returns_one_path_or_none(tk_root: tk.Tk, monkeypatch) -> None:
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **o: "/a/one.txt")
    assert dialogs.OpenDialog(tk_root).execute() == "/a/one.txt"
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **o: "")
    assert dialogs.OpenDialog(tk_root).execute() is None


def test_a_bad_file_type_is_refused(tk_root: tk.Tk, monkeypatch) -> None:
    monkeypatch.setattr(filedialog, "askopenfilenames", lambda **o: ())
    with pytest.raises(ValueError, match="Label"):
        dialogs.OpenDialog(tk_root, filetypes=("nonsense",), multiple=True).execute()


# -- FolderDialog --------------------------------------------------------------------------------


def test_the_folder_dialog_passes_its_options_and_maps_cancel_to_none(tk_root: tk.Tk, monkeypatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(filedialog, "askdirectory", lambda **o: seen.update(o) or "/data")
    assert dialogs.FolderDialog(tk_root, title="Backup", initialdir="/home", must_exist=False).execute() == "/data"
    assert seen == {"parent": tk_root, "title": "Backup", "mustexist": False, "initialdir": "/home"}
    monkeypatch.setattr(filedialog, "askdirectory", lambda **o: "")
    assert dialogs.FolderDialog(tk_root).execute() is None


# -- InputDialog ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("options", "text", "expected"),
    [
        ({"kind": "text"}, "hello", "hello"),
        ({"kind": "text", "required": True}, "  ", ValueError),
        ({"kind": "number"}, "2.5", 2.5),
        ({"kind": "number", "integer": True}, "2.5", ValueError),
        ({"kind": "number", "integer": True}, "7", 7),
        ({"kind": "number", "minimum": 1}, "0", ValueError),
        ({"kind": "number", "maximum": "10"}, "10.5", ValueError),
        ({"kind": "number"}, "nan", ValueError),
        ({"kind": "number"}, "inf", ValueError),
        ({"kind": "number"}, "", ValueError),
        ({"kind": "choice", "choices": ["a", "b"]}, "b", "b"),
        ({"kind": "choice", "choices": ["a", "b"]}, "c", ValueError),
    ],
)
def test_the_dialog_parses_and_refuses_values(tk_root: tk.Tk, options: dict, text: str, expected: Any) -> None:
    dialog = dialogs.InputDialog(tk_root, **options)
    if expected is ValueError:
        with pytest.raises(ValueError):
            dialog.parse(text)
    else:
        assert dialog.parse(text) == expected


def test_bad_settings_are_refused(tk_root: tk.Tk) -> None:
    for options in ({"kind": "date"}, {"kind": "choice"}, {"kind": "number", "minimum": 5, "maximum": 1}, {"minimum": "abc"}):
        with pytest.raises(ValueError):
            dialogs.InputDialog(tk_root, **options)


def run_dialog(root: tk.Tk, dialog: Any, script: Any) -> Any:
    """Open ``dialog`` and run ``script(window)`` once it is up; return what execute() returned."""
    root.deiconify()
    root.update()
    root.after(80, lambda: script(dialog_window(root)))
    root.after(4000, lambda: [w.destroy() for w in root.winfo_children() if isinstance(w, tk.Toplevel)])  # never hang a run
    result = dialog.execute()
    assert root.grab_current() is None, "the dialog kept the grab"
    root.update()
    assert not [child for child in root.winfo_children() if isinstance(child, tk.Toplevel)]
    return result


def test_ok_stays_disabled_until_the_number_is_valid_and_returns_it(tk_root: tk.Tk) -> None:
    dialog = dialogs.InputDialog(tk_root, kind="number", integer=True, minimum=1, maximum=9, initial="0")
    states: list[tuple] = []

    def script(window: tk.Toplevel) -> None:
        variable = next(item for item in find(window, ttk.Entry)).cget("textvariable")
        ok = button(window, "OK")
        _message = next(item for item in find(window, ttk.Label) if "least" in str(item.cget("text")) or True)
        for text in ("0", "x", "12", "5"):
            window.setvar(str(variable), text)
            window.update()
            states.append((text, ok.instate(["disabled"]), [str(i.cget("text")) for i in find(window, ttk.Label)][-1]))
        ok.invoke()

    assert run_dialog(tk_root, dialog, script) == 5
    assert states == [("0", True, "The value must be at least 1."), ("x", True, "Enter a whole number."),
                      ("12", True, "The value must be at most 9."), ("5", False, "")]


def test_cancel_escape_and_the_close_button_all_return_none_and_free_the_grab(tk_root: tk.Tk) -> None:
    for way in ("cancel", "escape", "close"):
        dialog = dialogs.InputDialog(tk_root, initial="keep")

        def script(window: tk.Toplevel, way: str = way) -> None:
            if way == "cancel":
                button(window, "Cancel").invoke()
            elif way == "escape":
                window.event_generate("<Escape>")
            else:
                window.event_generate("<<TkRadClose>>")  # not bound: use the protocol handler instead
                window.tk.call(window.protocol("WM_DELETE_WINDOW"))

        assert run_dialog(tk_root, dialog, script) is None, way


def test_enter_accepts_a_valid_text_and_a_choice_dialog_returns_the_item(tk_root: tk.Tk) -> None:
    dialog = dialogs.InputDialog(tk_root, kind="choice", choices=["red", "green"], initial="green")
    assert run_dialog(tk_root, dialog, lambda window: window.event_generate("<Return>")) == "green"
    dialog = dialogs.InputDialog(tk_root, kind="text", initial="abc")
    assert run_dialog(tk_root, dialog, lambda window: window.event_generate("<Return>")) == "abc"


def test_enter_does_nothing_while_the_value_is_wrong(tk_root: tk.Tk) -> None:
    dialog = dialogs.InputDialog(tk_root, kind="number", initial="x")

    def script(window: tk.Toplevel) -> None:
        window.event_generate("<Return>")
        window.update()
        assert window.winfo_exists()
        button(window, "Cancel").invoke()

    assert run_dialog(tk_root, dialog, script) is None


# -- ProgressDialog ------------------------------------------------------------------------------


def test_the_bar_and_the_message_follow_update_and_a_cancel_is_reported(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    dialog = dialogs.ProgressDialog(tk_root, title="Copy", message="start", maximum=200)
    events: list[Any] = []
    dialog.cancel = lambda d: events.append(d)
    dialog.show()
    window = dialog_window(tk_root)
    assert tk_root.grab_current() is window
    dialog.update(50, "halfway")
    bar = find(window, ttk.Progressbar)[0]
    assert float(bar.cget("value")) == 50 and str(find(window, ttk.Label)[0].cget("text")) == "halfway"
    dialog.update(9999)
    assert float(bar.cget("value")) == 200  # clamped
    button(window, "Cancel").invoke()
    tk_root.update()
    assert dialog.was_cancelled and events == [dialog] and not dialog.is_open and tk_root.grab_current() is None


def test_an_uncancellable_dialog_ignores_escape_and_close(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    dialog = dialogs.ProgressDialog(tk_root, cancellable=False)
    dialog.show()
    window = dialog_window(tk_root)
    window.event_generate("<Escape>")
    window.tk.call(window.protocol("WM_DELETE_WINDOW"))
    tk_root.update()
    assert dialog.is_open and not dialog.was_cancelled and not find(window, ttk.Button)
    dialog.close()
    tk_root.update()
    assert not dialog.is_open and tk_root.grab_current() is None


def test_an_indeterminate_dialog_shows_a_moving_bar(tk_root: tk.Tk) -> None:
    dialog = dialogs.ProgressDialog(tk_root, maximum=0)
    dialog.show()
    bar = find(dialog_window(tk_root), ttk.Progressbar)[0]
    assert str(bar.cget("mode")) == "indeterminate"
    dialog.close()


def pump(root: tk.Tk, until: Any, seconds: float = 5.0) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        root.update()
        time.sleep(0.01)
    assert until(), "timed out"


def test_it_follows_a_background_task_from_start_to_done(tk_root: tk.Tk) -> None:
    gc.collect()
    tk_root.deiconify()
    task = BackgroundTask(tk_root, name="copy")
    log: list[str] = []
    gate = threading.Event()

    def work(run: Any) -> str:
        run.progress(40, "forty")
        gate.wait(5)
        return "ok"

    task.work = work
    task.done = lambda run, value: log.append(f"done:{value}")  # a handler set before attach still runs
    dialog = dialogs.ProgressDialog(tk_root, title="Task")
    dialog.attach(task)
    assert task.start()
    pump(tk_root, lambda: dialog.is_open and str(find(dialog_window(tk_root), ttk.Label)[0].cget("text")) == "forty")
    assert float(find(dialog_window(tk_root), ttk.Progressbar)[0].cget("value")) == 40
    gate.set()
    pump(tk_root, lambda: not dialog.is_open and log)
    assert log == ["done:ok"] and tk_root.grab_current() is None


def test_cancel_in_the_dialog_cancels_the_task_and_the_dialog_closes(tk_root: tk.Tk) -> None:
    gc.collect()
    tk_root.deiconify()
    task = BackgroundTask(tk_root, name="copy")
    cancelled: list[str] = []
    task.work = lambda run: [run.sleep(0.02) for _ in range(500)]
    task.cancelled = lambda run: cancelled.append("yes")
    dialog = dialogs.ProgressDialog(tk_root)
    dialog.attach(task)
    task.start()
    pump(tk_root, lambda: dialog.is_open)
    button(dialog_window(tk_root), "Cancel").invoke()
    pump(tk_root, lambda: cancelled and not dialog.is_open)
    assert dialog.was_cancelled and not task.running


def test_a_failing_task_closes_the_dialog_and_still_reports_its_error(tk_root: tk.Tk) -> None:
    gc.collect()
    tk_root.deiconify()
    task = BackgroundTask(tk_root, name="copy")
    errors: list[str] = []

    def work(run: Any) -> None:
        raise RuntimeError("disk full")

    task.work = work
    task.error = lambda run, error: errors.append(str(error))
    dialog = dialogs.ProgressDialog(tk_root)
    dialog.attach(task)
    task.start()
    pump(tk_root, lambda: errors and not dialog.is_open)
    assert errors == ["disk full"]


def test_update_from_a_worker_thread_reaches_the_window(tk_root: tk.Tk) -> None:
    gc.collect()
    tk_root.deiconify()
    dialog = dialogs.ProgressDialog(tk_root)
    dialog.show()
    worker = threading.Thread(target=lambda: dialog.update(77, "from a thread"))
    worker.start()
    worker.join()
    window = dialog_window(tk_root)
    pump(tk_root, lambda: float(find(window, ttk.Progressbar)[0].cget("value")) == 77)
    dialog.close()


# -- messages --------------------------------------------------------------------------------------


def test_confirm_is_true_only_for_its_ok_button(tk_root: tk.Tk) -> None:
    class Ask:
        def __init__(self, **options: Any) -> None:
            self.options = options

        def execute(self) -> bool:
            return dialogs.confirm(tk_root, "Delete 3 files?", detail="They cannot be restored.", ok="Delete", **self.options)

    assert run_dialog(tk_root, Ask(), lambda window: button(window, "Delete").invoke()) is True
    assert run_dialog(tk_root, Ask(), lambda window: button(window, "Cancel").invoke()) is False
    assert run_dialog(tk_root, Ask(), lambda window: window.event_generate("<Escape>")) is False
    assert run_dialog(tk_root, Ask(), lambda window: window.tk.call(window.protocol("WM_DELETE_WINDOW"))) is False


def press_enter(window: tk.Toplevel) -> None:
    window.focus_get().event_generate("<Return>")


def test_enter_presses_the_main_button_and_cancels_a_dangerous_question(tk_root: tk.Tk) -> None:
    make = dialogs.MessageDialog
    options = {"buttons": ("Discard", "Cancel", "Save"), "cancel": "Cancel"}
    assert run_dialog(tk_root, make(tk_root, "Save?", **options), press_enter) == "Save"
    assert run_dialog(tk_root, make(tk_root, "Save?", danger=True, **options), press_enter) == "Cancel"


def test_arrow_keys_walk_the_buttons_and_there_is_one_main_button(tk_root: tk.Tk) -> None:
    dialog = dialogs.MessageDialog(tk_root, "Save?", buttons=("Discard", "Cancel", "Save"))
    styles: list[str] = []

    def script(window: Any) -> None:
        styles.extend(str(item.cget("style")) for item in window.buttons.values())
        for expected in ("Cancel", "Discard", "Save", "Cancel"):
            window.focus_get().event_generate("<Left>")
            window.update()
            assert window.focus_get().cget("text") == expected
        xs = [window.buttons[text].winfo_x() for text in dialog.buttons]
        assert xs == sorted(xs), "the buttons stand in the order given"
        press_enter(window)

    assert run_dialog(tk_root, dialog, script) == "Cancel"
    assert styles.count("Accent.TButton") == 1


def test_alert_closes_with_escape_and_the_window_can_follow_the_mode(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    seen: list[str] = []

    class Tell:
        def execute(self) -> None:
            return dialogs.alert(tk_root, "Saved", detail="All 3 files", kind="success")

    def script(window: Any) -> None:
        attached.set_mode("dark")
        window.update()
        window.update()
        detail = next(item for item in find(window, ttk.Label) if item.cget("text") == "All 3 files")
        seen.append(str(detail.cget("foreground")))
        window.event_generate("<Escape>")

    assert run_dialog(tk_root, Tell(), script) is None
    assert seen == [attached.colour("text_muted")]


def test_a_message_dialog_whose_owner_goes_returns_the_cancel_value(tk_root: tk.Tk) -> None:
    owner = tk.Toplevel(tk_root)
    tk_root.after(80, owner.destroy)
    assert dialogs.MessageDialog(owner, "Save?", buttons=("No", "Yes"), cancel="No").execute() == "No"


def test_bad_message_settings_are_named(tk_root: tk.Tk) -> None:
    for options, word in (({"kind": "loud"}, "kind"), ({"buttons": ()}, "buttons"), ({"buttons": "OK"}, "buttons"),
                          ({"buttons": ("A", "A")}, "buttons"), ({"default": "Maybe"}, "default")):
        with pytest.raises(ValueError, match=word):
            dialogs.MessageDialog(tk_root, "x", **options)


def test_an_empty_required_field_is_not_scolded_before_typing(tk_root: tk.Tk) -> None:
    dialog = dialogs.InputDialog(tk_root, required=True)
    seen: list[tuple] = []

    def script(window: Any) -> None:
        def look_at() -> None:
            seen.append((window.message.cget("text"), window.ok.instate(["disabled"]), window.field.instate(["invalid"])))

        look_at()
        window.variable.set("a")
        window.variable.set("")
        look_at()
        window.cancel()

    assert run_dialog(tk_root, dialog, script) is None
    assert seen == [("", True, False), ("A value is required.", True, True)]


# -- "Do not show this again" ----------------------------------------------------------------------


def store(root: tk.Tk, folder: Any) -> Settings:
    return Settings(root, app_name="answers", keys=[dialogs.REMEMBER_KEY], folder=str(folder), remember_window=False, autosave=False)


def answer(root: tk.Tk, dialog: Any, press: str, tick: bool = True) -> Any:
    """Run a dialog, tick its box as a user would and press a button, Escape or the close button."""

    def script(window: tk.Toplevel) -> None:
        (box,) = find(window, toggles.Checkbox)
        assert box.text == "Do not show this again"
        if tick:
            box.event_generate("<ButtonPress-1>", x=10, y=10)
            box.event_generate("<ButtonRelease-1>", x=10, y=10)
            window.update()
            assert box.value
        if press == "escape":
            window.event_generate("<Escape>")
        elif press == "close":
            window.tk.call(window.protocol("WM_DELETE_WINDOW"))
        else:
            button(window, press).invoke()

    return run_dialog(root, dialog, script)


def test_a_ticked_answer_is_returned_at_once_until_it_is_forgotten(tk_root: tk.Tk, tmp_path: Any) -> None:
    kept = store(tk_root, tmp_path)
    ask = dialogs.MessageDialog(tk_root, "Keep it?", buttons=("No", "Yes"), remember="keep", settings=kept)
    assert answer(tk_root, ask, "No") == "No"
    assert ask.execute() == "No"  # no window: a window would wait for ever
    assert not [child for child in tk_root.winfo_children() if isinstance(child, tk.Toplevel)]
    kept.save()
    assert dialogs.MessageDialog(tk_root, "Keep it?", buttons=("No", "Yes"), remember="keep",
                                 settings=store(tk_root, tmp_path)).execute() == "No"  # after a restart too
    dialogs.forget_answers(kept, "keep")
    assert answer(tk_root, ask, "Yes", tick=False) == "Yes"
    assert answer(tk_root, ask, "Yes") == "Yes"


@pytest.mark.parametrize("way", ["escape", "close"])
def test_a_dialog_that_was_closed_is_not_remembered(tk_root: tk.Tk, tmp_path: Any, way: str) -> None:
    kept = store(tk_root, tmp_path)
    ask = dialogs.MessageDialog(tk_root, "Save?", buttons=("Discard", "Cancel", "Save"), cancel="Cancel", remember="save", settings=kept)
    assert answer(tk_root, ask, way) == "Cancel"
    assert kept.get("remembered_answers") == {}


def test_the_cancel_button_is_not_remembered_and_the_short_functions_keep_their_results(tk_root: tk.Tk, tmp_path: Any) -> None:
    kept = store(tk_root, tmp_path)

    class Ask:
        def execute(self) -> bool:
            return dialogs.confirm(tk_root, "Delete?", ok="Delete", remember="delete", settings=kept)

    assert answer(tk_root, Ask(), "Cancel") is False
    assert kept.get("remembered_answers") == {}
    assert answer(tk_root, Ask(), "Delete") is True
    assert Ask().execute() is True

    class Tell:
        def execute(self) -> None:
            return dialogs.alert(tk_root, "Saved.", remember="saved", settings=kept)

    assert answer(tk_root, Tell(), "OK") is None
    assert Tell().execute() is None
    assert kept.get("remembered_answers") == {"delete": "Delete", "saved": "OK"}
    dialogs.forget_answers(kept)
    assert kept.get("remembered_answers") == {}


@pytest.mark.parametrize("held", ['["Yes"]', '{"q": 5}', '{"q": "Maybe"}', '{"q": ["Yes"]}', "7", "null"])
def test_a_stored_value_that_is_no_answer_of_the_dialog_asks_again(tk_root: tk.Tk, tmp_path: Any, held: str) -> None:
    (tmp_path / "settings.json").write_text(f'{{"remembered_answers": {held}}}', encoding="utf-8")
    kept = store(tk_root, tmp_path)
    ask = dialogs.MessageDialog(tk_root, "?", buttons=("No", "Yes"), remember="q", settings=kept)
    assert answer(tk_root, ask, "Yes") == "Yes"
    assert kept.get("remembered_answers")["q"] == "Yes"


def test_a_dialog_without_a_name_has_no_box_and_a_bad_store_is_refused(tk_root: tk.Tk, tmp_path: Any) -> None:
    run_dialog(tk_root, dialogs.MessageDialog(tk_root, "Plain"),
               lambda window: (find(window, toggles.Checkbox) == [] or pytest.fail("a box")) and window.event_generate("<Escape>"))
    without = Settings(tk_root, app_name="x", folder=str(tmp_path), remember_window=False)
    wrong = Settings(tk_root, app_name="x", folder=str(tmp_path), remember_window=False, keys=[{"name": "remembered_answers"}])
    for given in (None, without, wrong, {}):
        with pytest.raises(ValueError, match="REMEMBER_KEY"):
            dialogs.MessageDialog(tk_root, "x", remember="q", settings=given)
        with pytest.raises(ValueError, match="REMEMBER_KEY"):
            dialogs.forget_answers(given)
    with pytest.raises(ValueError, match="remember"):
        dialogs.MessageDialog(tk_root, "x", remember=3, settings=store(tk_root, tmp_path))  # type: ignore[arg-type]
