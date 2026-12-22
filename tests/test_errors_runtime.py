"""tkrad_errors: one error path with a log file, a readable dialog, and no endless dialogs."""

import gc
import logging
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

import pytest

from tkraft import errors as tkrad_errors
from tkraft import theme as theme_module
from tkraft.errors import ErrorReporter, log_path


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def failure(message: str = "boom") -> BaseException:
    try:
        raise ValueError(message)
    except ValueError as error:
        return error


def report(reporter: ErrorReporter, error: BaseException) -> None:
    reporter.handle(type(error), error, error.__traceback__)


def dialogs(root: tk.Tk) -> list[tk.Toplevel]:
    return [child for child in root.winfo_children() if isinstance(child, tk.Toplevel)]


def all_text(widget: tk.Misc) -> str:
    parts = []
    for child in [widget, *widget.winfo_children()]:
        if child is not widget:
            parts.append(all_text(child))
        for option in ("text",):
            try:
                parts.append(str(child.cget(option)))
            except tk.TclError:
                pass
    return "\n".join(parts)


@pytest.fixture
def reporter(tk_root: tk.Tk, tmp_path: Path):
    clock = Clock()
    made = ErrorReporter(tk_root, "Demo App", log_dir=tmp_path / "logs", clock=clock)
    made.clock = clock
    yield made
    made.close()


def test_log_location_follows_each_platform(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert log_path("Demo App") == tmp_path / "local" / "Demo App" / "Logs" / "errors.log"
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path / "home"))
    assert log_path("Demo App") == tmp_path / "home" / "Library" / "Logs" / "Demo App" / "errors.log"
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    assert log_path("Demo App") == tmp_path / "state" / "Demo App" / "errors.log"
    monkeypatch.delenv("XDG_STATE_HOME")
    assert log_path("Demo App") == tmp_path / "home" / ".local" / "state" / "Demo App" / "errors.log"
    assert log_path("a/b:c") .parent.name == "a_b_c"  # a name cannot escape its folder


def test_an_error_goes_to_stderr_the_log_and_one_dialog(
    tk_root: tk.Tk, reporter: ErrorReporter, capsys: pytest.CaptureFixture[str]
) -> None:
    report(reporter, failure("disk is full"))
    err = capsys.readouterr().err
    assert "Traceback (most recent call last):" in err and 'File "' in err and "ValueError: disk is full" in err
    logged = (reporter.log_file).read_text()
    assert "ValueError: disk is full" in logged and "test_errors_runtime.py" in logged
    (dialog,) = dialogs(tk_root)
    text = all_text(dialog)
    assert "disk is full" in text and str(reporter.log_file) in text
    assert "Traceback" not in text  # the details wait until they are asked for


def test_details_show_on_demand_and_copy_puts_the_whole_report_on_the_clipboard(
    tk_root: tk.Tk, reporter: ErrorReporter
) -> None:
    report(reporter, failure("bad value"))
    dialog = reporter.dialog
    assert not dialog.details_visible
    dialog.toggle_details()
    assert dialog.details_visible and "ValueError: bad value" in dialog.details.get("1.0", "end")
    dialog.toggle_details()
    assert not dialog.details_visible
    dialog.copy()
    pasted = tk_root.clipboard_get()
    assert "ValueError: bad value" in pasted and "Traceback" in pasted


def test_a_repeating_error_opens_one_dialog_and_is_counted(
    tk_root: tk.Tk, reporter: ErrorReporter
) -> None:
    for _ in range(50):
        report(reporter, failure("tick failed"))
    assert len(dialogs(tk_root)) == 1
    assert "49 more" in all_text(dialogs(tk_root)[0])
    reporter.dialog.close()
    assert dialogs(tk_root) == []
    for _ in range(50):  # the same failure right after closing stays quiet
        report(reporter, failure("tick failed"))
    assert dialogs(tk_root) == []
    assert reporter.suppressed == 99  # 49 counted in the open dialog, 50 after it closed
    reporter.clock.now += tkrad_errors.REPEAT_SECONDS + 1  # after a while it may show again, with the count
    report(reporter, failure("tick failed"))
    assert "100 times" in all_text(dialogs(tk_root)[0])


def test_a_different_error_while_a_dialog_is_open_is_counted_in_it(
    tk_root: tk.Tk, reporter: ErrorReporter
) -> None:
    report(reporter, failure("first"))
    report(reporter, KeyError("second"))
    assert len(dialogs(tk_root)) == 1
    assert "1 more" in all_text(dialogs(tk_root)[0])
    assert "KeyError" in reporter.log_file.read_text()  # but it is logged in full


def test_the_application_handler_can_take_over_the_dialog(
    tk_root: tk.Tk, reporter: ErrorReporter
) -> None:
    seen = []
    reporter.handler = lambda error, details: seen.append((type(error), "boom" in details)) or True
    report(reporter, failure("boom"))
    assert seen == [(ValueError, True)] and dialogs(tk_root) == []
    assert "boom" in reporter.log_file.read_text()  # still logged


def test_a_failing_handler_is_logged_and_the_dialog_still_shows(
    tk_root: tk.Tk, reporter: ErrorReporter, capsys: pytest.CaptureFixture[str]
) -> None:
    def handler(error, details):
        raise RuntimeError("handler broke")

    reporter.handler = handler
    report(reporter, failure("original"))
    assert len(dialogs(tk_root)) == 1
    logged = reporter.log_file.read_text()
    assert "handler broke" in logged and "original" in logged
    assert "handler broke" in capsys.readouterr().err


def test_a_dialog_that_cannot_be_built_falls_back_to_stderr_and_does_not_recurse(
    tk_root: tk.Tk, reporter: ErrorReporter, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = []

    def broken(*args, **kwargs):
        calls.append(1)
        raise tk.TclError("no display for the dialog")

    monkeypatch.setattr(tkrad_errors, "ErrorDialog", broken)
    report(reporter, failure("first"))
    assert calls == [1]
    err = capsys.readouterr().err
    assert "first" in err and "no display for the dialog" in err
    assert "no display for the dialog" in reporter.log_file.read_text()
    report(reporter, failure("second"))  # a dialog that failed is not retried on every error
    assert calls == [1]
    assert "second" in reporter.log_file.read_text()


def test_an_error_while_reporting_does_not_recurse(
    tk_root: tk.Tk, reporter: ErrorReporter, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = []

    def handler(error, details):
        calls.append(type(error))
        report(reporter, KeyError("inside the handler"))  # a different error, reported from inside the report
        return True

    reporter.handler = handler
    report(reporter, failure("outer"))
    assert calls == [ValueError]  # the nested error did not run the handler again
    err = capsys.readouterr().err
    assert "outer" in err and "inside the handler" in err
    assert dialogs(tk_root) == []


def test_tk_callback_errors_reach_the_reporter(tk_root: tk.Tk, reporter: ErrorReporter) -> None:
    def broken():
        raise ZeroDivisionError("in a timer")

    tk_root.after(0, broken)
    tk_root.update()
    time.sleep(0.01)
    tk_root.update()
    assert "ZeroDivisionError: in a timer" in reporter.log_file.read_text()
    assert len(dialogs(tk_root)) == 1


def test_an_uncaught_error_in_a_plain_thread_reaches_the_reporter_on_the_tk_thread(
    tk_root: tk.Tk, reporter: ErrorReporter
) -> None:
    ran_on = []
    reporter.handler = lambda error, details: ran_on.append(threading.get_ident()) or True

    def work():
        raise OSError("worker failed")

    gc.collect()  # see test_logging_runtime: a worker must not free an old Tk interpreter
    thread = threading.Thread(target=work, name="plain-worker")
    thread.start()
    thread.join()
    end = time.monotonic() + 5
    while not ran_on and time.monotonic() < end:
        tk_root.update()
        time.sleep(0.001)
    assert ran_on == [threading.get_ident()]
    assert "plain-worker" in reporter.log_file.read_text()  # the thread is named in the log
    assert "OSError: worker failed" in reporter.log_file.read_text()


def test_the_log_rotates_and_keeps_a_number_of_backups(tk_root: tk.Tk, tmp_path: Path) -> None:
    made = ErrorReporter(tk_root, "Rot", log_dir=tmp_path / "r", max_kb=1, backups=2, show_dialog=False)
    try:
        for number in range(60):
            report(made, failure(f"error number {number} " + "x" * 80))
        names = sorted(path.name for path in (tmp_path / "r").iterdir())
        assert names == ["errors.log", "errors.log.1", "errors.log.2"]
        assert "number 59" in made.log_file.read_text()
    finally:
        made.close()


def test_an_unwritable_log_does_not_stop_reporting(
    tk_root: tk.Tk, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a folder")
    made = ErrorReporter(tk_root, "Demo", log_dir=blocker / "logs")
    try:
        report(made, failure("still reported"))
        err = capsys.readouterr().err
        assert "still reported" in err and "log file" in err
        assert made.log_file is None
        assert "Log file" not in all_text(dialogs(tk_root)[0])
    finally:
        made.close()


def test_install_is_once_per_application_and_close_restores_the_hooks(tk_root: tk.Tk, tmp_path: Path) -> None:
    before = threading.excepthook
    first = tkrad_errors.install(tk_root, "Demo", log_dir=tmp_path / "a")
    second = tkrad_errors.install(tk_root, "Other", log_dir=tmp_path / "b")
    assert first is second and threading.excepthook is not before
    first.close()
    assert threading.excepthook is before
    assert tk_root.report_callback_exception != first.handle


def test_the_logger_leaves_no_handlers_behind(tk_root: tk.Tk, tmp_path: Path) -> None:
    made = ErrorReporter(tk_root, "Demo", log_dir=tmp_path / "l")
    logger = logging.getLogger(made.logger_name)
    assert logger.handlers
    made.close()
    assert not logger.handlers


def test_an_error_is_still_reported_and_logged_when_there_is_no_stderr(tk_root, tmp_path, monkeypatch) -> None:
    """A program started with pythonw has no stderr; the dialog and the log must not depend on it."""
    reporter = tkrad_errors.ErrorReporter(tk_root, "no-stderr", show_dialog=True, write_log=True, log_dir=tmp_path)
    monkeypatch.setattr(sys, "stderr", None)
    try:
        raise ValueError("nowhere to print")
    except ValueError as error:
        reporter.handle(type(error), error, error.__traceback__, "")
    assert reporter.dialog is not None
    assert "nowhere to print" in (tmp_path / "errors.log").read_text(encoding="utf-8")
    reporter.dialog.close()
    reporter.close()


def test_a_dialog_destroyed_from_outside_does_not_block_the_next_one(
    tk_root: tk.Tk, reporter: ErrorReporter
) -> None:
    report(reporter, failure("first"))
    dialogs(tk_root)[0].destroy()  # a window manager or a test removed it without Close
    report(reporter, KeyError("second"))
    assert len(dialogs(tk_root)) == 1 and "KeyError" in all_text(dialogs(tk_root)[0])


def test_the_dialog_follows_the_mode_and_copy_says_that_it_did(tk_root: tk.Tk, tmp_path: Path) -> None:
    attached = theme_module.attach(tk_root, {"mode": "light"})
    reporter = ErrorReporter(tk_root, "Themed", log_dir=tmp_path)
    try:
        report(reporter, failure("bad value"))
        dialog = reporter.dialog
        attached.set_mode("dark")
        tk_root.update()
        assert str(dialog.log_label.cget("foreground")) == attached.colour("text_muted")
        dialog.copy()
        assert dialog.copy_button.cget("text") == "Copied"
        dialog.close()
    finally:
        reporter.close()
