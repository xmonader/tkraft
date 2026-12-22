import time
import tkinter as tk
from tkinter import filedialog, messagebox
from tkinter import font as tkfont

import pytest

from tkraft import choosers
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


def drive(root: tk.Tk, act) -> None:
    """Run ``act(window)`` on the next colour or font dialog that opens."""
    def look_for() -> None:
        found = [child for child in root.winfo_children() if isinstance(child, choosers._Window) and child.winfo_viewable()]
        act(found[0]) if found else root.after(20, look_for)

    root.after(20, look_for)


def test_color_dialog_returns_hex_or_none(tk_root: tk.Tk) -> None:
    dialog = ColorDialog(tk_root, title="Tint", initialcolor="#ff0000")
    seen: list[tuple[str, str]] = []

    def choose(window) -> None:
        seen.append((window.title(), window.colour))
        window.hex.variable.set("#010203")
        window.accept()

    drive(tk_root, choose)
    assert dialog.execute() == "#010203"
    drive(tk_root, lambda window: window.cancel())
    assert dialog.execute() is None
    assert seen == [("Tint", "#ff0000")]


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


def test_font_dialog_returns_font_tuple(tk_root: tk.Tk) -> None:
    def choose(window) -> None:
        assert window.title() == "Pick font" and window.value()[1:] == (12, "bold")
        window.styles.rows.step(2)
        window.size_field.variable.set("14")
        window.accept()

    drive(tk_root, choose)
    family, *rest = FontDialog(tk_root, title="Pick font", initialfont="Helvetica 12 bold").execute()
    assert rest == [14, "bold", "italic"]
    assert family == tkfont.Font(tk_root, font="Helvetica 12").actual("family")


def test_font_dialog_returns_none_when_it_is_dismissed(tk_root: tk.Tk) -> None:
    drive(tk_root, lambda window: window.cancel())
    assert FontDialog(tk_root).execute() is None


def test_font_dialog_chooses_from_the_installed_families(tk_root: tk.Tk) -> None:
    def choose(window) -> None:
        window.list.rows.step(-10_000)
        window.accept()

    drive(tk_root, choose)
    assert FontDialog(tk_root, initialfont="Helvetica 9").execute() == (choosers.font_families(tk_root)[0], 9)


def test_font_dialog_opens_with_an_unusable_font_and_ends_when_destroyed(tk_root: tk.Tk) -> None:
    drive(tk_root, lambda window: window.destroy())
    assert FontDialog(tk_root, initialfont="no such font ???").execute() is None
