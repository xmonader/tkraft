import time
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox
from tkinter import font as tkfont

import pytest

from tkraft import runtime
from tkraft.runtime import (
    ColorDialog,
    FontDialog,
    MessageBox,
    OpenDialog,
    SaveDialog,
    Timer,
)


def pump(root: tk.Tk, until, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not until() and time.monotonic() < deadline:
        root.update()
        time.sleep(0.005)


def test_timer_fires_repeatedly_until_stopped(tk_root: tk.Tk) -> None:
    ticks: list[int] = []
    timer = Timer(tk_root, interval=10, command=lambda: ticks.append(1))
    assert not timer.enabled

    timer.start()
    pump(tk_root, lambda: len(ticks) >= 3)
    assert timer.enabled and len(ticks) >= 3

    timer.stop()
    count = len(ticks)
    pump(tk_root, lambda: False, timeout=0.1)
    assert not timer.enabled and len(ticks) == count


def test_timer_enabled_at_creation_and_assignment(tk_root: tk.Tk) -> None:
    ticks: list[int] = []
    timer = Timer(tk_root, interval=10, enabled=True, command=lambda: ticks.append(1))
    pump(tk_root, lambda: ticks)
    assert ticks

    timer.enabled = False
    assert not timer.enabled
    timer.enabled = True
    assert timer.enabled


def test_handler_can_stop_its_own_timer(tk_root: tk.Tk) -> None:
    ticks: list[int] = []

    def handler() -> None:
        ticks.append(1)
        timer.stop()

    timer = Timer(tk_root, interval=5, enabled=True, command=handler)
    pump(tk_root, lambda: False, timeout=0.15)
    assert ticks == [1]


def test_changing_the_interval_restarts_a_running_timer(tk_root: tk.Tk) -> None:
    ticks: list[int] = []
    timer = Timer(tk_root, interval=100000, enabled=True, command=lambda: ticks.append(1))
    timer.interval = 10
    pump(tk_root, lambda: ticks)
    assert ticks and timer.interval == 10


@pytest.mark.parametrize("interval", [0, -5, 1.5, "10", True])
def test_timer_rejects_bad_intervals(tk_root: tk.Tk, interval) -> None:
    with pytest.raises(ValueError, match="positive"):
        Timer(tk_root, interval=interval)
    timer = Timer(tk_root)
    with pytest.raises(ValueError, match="positive"):
        timer.interval = interval
    assert timer.interval == 1000


def test_timer_stops_when_its_window_is_destroyed() -> None:
    try:
        window = tk.Tk()
    except tk.TclError as error:
        pytest.skip(f"Tk display unavailable: {error}")
    ticks: list[int] = []
    timer = Timer(window, interval=5, enabled=True, command=lambda: ticks.append(1))
    window.update()
    window.destroy()
    assert not timer.enabled
    time.sleep(0.05)


def test_timer_ignores_destroy_of_child_widgets(tk_root: tk.Tk) -> None:
    timer = Timer(tk_root, interval=1000, enabled=True)
    child = tk.Frame(tk_root)
    child.destroy()
    tk_root.update()
    assert timer.enabled
    timer.stop()


@pytest.mark.parametrize(("dialog", "function"), [
    (OpenDialog, "askopenfilename"),
    (SaveDialog, "asksaveasfilename"),
])
def test_file_dialogs_pass_options_and_return_path_or_none(
    tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch, dialog, function
) -> None:
    calls: list[dict] = []
    answers = iter(["/tmp/a.txt", "", ()])

    def fake(**options):
        calls.append(options)
        return next(answers)

    monkeypatch.setattr(filedialog, function, fake)
    instance = dialog(
        tk_root,
        title="Pick",
        filetypes=["Text files|*.txt *.md", "All files|*.*"],
        initialdir="/tmp",
        defaultextension=".txt",
    )

    assert instance.execute() == "/tmp/a.txt"
    assert instance.execute() is None
    assert instance.execute() is None
    assert calls[0] == {
        "parent": tk_root,
        "title": "Pick",
        "filetypes": [("Text files", "*.txt *.md"), ("All files", "*.*")],
        "initialdir": "/tmp",
        "defaultextension": ".txt",
    }


def test_file_dialog_omits_empty_options(
    tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(filedialog, "askopenfilename", lambda **options: calls.append(options) or "")

    assert OpenDialog(tk_root).execute() is None
    assert calls == [{"parent": tk_root, "title": "Open", "filetypes": [("All files", "*.*")]}]


def test_file_dialog_rejects_malformed_filetypes(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="File type"):
        OpenDialog(tk_root, filetypes=["no separator"]).execute()


def test_color_dialog_returns_hex_or_none(
    tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict] = []
    answers = iter([((1, 2, 3), "#010203"), (None, None)])

    def fake(**options):
        calls.append(options)
        return next(answers)

    monkeypatch.setattr(colorchooser, "askcolor", fake)
    dialog = ColorDialog(tk_root, title="Tint", initialcolor="#ff0000")

    assert dialog.execute() == "#010203"
    assert dialog.execute() is None
    assert calls[0] == {"parent": tk_root, "title": "Tint", "color": "#ff0000"}


@pytest.mark.parametrize("kind", MessageBox.TYPES)
def test_message_box_returns_the_button_name(
    tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    seen: list[dict] = []

    class FakeMessage:
        def __init__(self, **options):
            seen.append(options)

        def show(self):
            return "yes" if "yes" in kind else "ok"

    monkeypatch.setattr(messagebox, "Message", FakeMessage)
    box = MessageBox(tk_root, title="Hi", icon="warning", type=kind)

    assert box.show("Save?") == ("yes" if "yes" in kind else "ok")
    assert seen == [
        {"master": tk_root, "title": "Hi", "message": "Save?", "icon": "warning", "type": kind}
    ]


def test_message_box_rejects_unknown_type_and_icon(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="type"):
        MessageBox(tk_root, type="abortretryignore")
    with pytest.raises(ValueError, match="icon"):
        MessageBox(tk_root, icon="smile")


def test_message_box_shows_real_tk_dialog_arguments(tk_root: tk.Tk) -> None:
    captured: dict = {}

    class Capture(messagebox.Message):
        def show(self, **options):
            captured.update(self.options)
            return "retry"

    original = messagebox.Message
    messagebox.Message = Capture
    try:
        assert MessageBox(tk_root, type="retrycancel", icon="error").show(42) == "retry"
    finally:
        messagebox.Message = original
    assert captured["message"] == "42" and captured["type"] == "retrycancel"


def test_font_dialog_uses_tk_fontchooser_and_returns_font_tuple(tk_root: tk.Tk) -> None:
    dialog = FontDialog(tk_root, title="Pick font", initialfont="Helvetica 12 bold")
    assert dialog._fontchooser_available()

    def choose() -> None:
        command = str(tk_root.tk.call("tk", "fontchooser", "configure", "-command"))
        tk_root.tk.call(command, "{DejaVu Sans} 14 bold italic")
        tk_root.tk.call("tk", "fontchooser", "hide")

    tk_root.after(200, choose)
    assert dialog.execute() == ("DejaVu Sans", 14, "bold", "italic")


def test_font_dialog_returns_none_when_chooser_is_dismissed(tk_root: tk.Tk) -> None:
    tk_root.after(200, lambda: tk_root.tk.call("tk", "fontchooser", "hide"))
    assert FontDialog(tk_root).execute() is None


def test_font_dialog_falls_back_to_family_picker_without_fontchooser(
    tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(FontDialog, "_fontchooser_available", lambda self: False)
    tk_root.deiconify()
    tk_root.update()

    def drive() -> None:
        picker = next(
            child for child in tk_root.winfo_children() if isinstance(child, runtime._FontPicker)
        )
        picker.listbox.selection_clear(0, "end")
        picker.listbox.selection_set(0)
        picker._family_selected()
        picker.size.set(18)
        picker.bold.set(True)
        picker.accept()

    tk_root.after(200, drive)
    result = FontDialog(tk_root, initialfont="Helvetica 9").execute()

    family = sorted(set(tkfont.families(tk_root)))[0]
    assert result == (family, 18, "bold")


def test_font_picker_cancel_returns_none(
    tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(FontDialog, "_fontchooser_available", lambda self: False)
    tk_root.deiconify()
    tk_root.update()
    tk_root.after(
        200,
        lambda: next(
            child for child in tk_root.winfo_children() if isinstance(child, runtime._FontPicker)
        ).destroy(),
    )
    assert FontDialog(tk_root, initialfont="no such font ???").execute() is None
