"""tkrad_logging: a Logger over the standard logging module and a bounded log viewer."""

import gc
import logging
import threading
import time
import tkinter as tk
from pathlib import Path

import pytest

from tkraft.logging import Logger, LogViewer


def pump(root: tk.Misc, done, limit: float = 10.0) -> None:
    end = time.monotonic() + limit
    while not done():
        root.update()
        assert time.monotonic() < end, "timed out"
        time.sleep(0.001)


@pytest.fixture
def form(tk_root: tk.Tk):
    window = tk.Toplevel(tk_root)
    yield window
    if window.winfo_exists():
        window.destroy()


def lines_of(path: Path) -> list[str]:
    return path.read_text().splitlines()


def test_a_logger_writes_the_levels_it_was_asked_for_to_its_file(form: tk.Misc, tmp_path: Path) -> None:
    log = Logger(form, name="t1", level="WARNING", file=str(tmp_path / "app.log"), console=False)
    log.debug("hidden")
    log.info("hidden too")
    log.warning("disk %s%% full", 91)
    log.error("lost the connection")
    try:
        raise KeyError("missing")
    except KeyError:
        log.exception("failed to read")
    text = (tmp_path / "app.log").read_text()
    assert "hidden" not in text
    assert "WARNING t1: disk 91% full" in text and "ERROR t1: lost the connection" in text
    assert "ERROR t1: failed to read" in text and "KeyError: 'missing'" in text
    log.set_level("DEBUG")
    log.debug("now visible")
    assert "DEBUG t1: now visible" in (tmp_path / "app.log").read_text()


def test_a_bare_file_name_goes_to_the_platform_log_folder(form: tk.Misc, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    log = Logger(form, name="t2", file="events.log", app_name="Demo App", console=False)
    log.warning("hello")
    assert log.path == tmp_path / "state" / "Demo App" / "events.log"
    assert "hello" in log.path.read_text()


def test_the_file_rotates_at_the_size_limit_and_keeps_the_backups(form: tk.Misc, tmp_path: Path) -> None:
    log = Logger(form, name="t3", file=str(tmp_path / "r.log"), max_kb=1, backups=2, console=False)
    for number in range(80):
        log.info("entry %03d %s", number, "x" * 60)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["r.log", "r.log.1", "r.log.2"]
    assert "entry 079" in (tmp_path / "r.log").read_text()


def test_many_threads_can_log_at_once_without_mixing_lines(form: tk.Misc, tmp_path: Path) -> None:
    log = Logger(form, name="t4", file=str(tmp_path / "t.log"), max_kb=4096, console=False)
    gc.collect()  # a worker that triggers collection must not be the one to free an old Tk interpreter

    def work(number: int) -> None:
        for step in range(200):
            log.info("worker %d step %d done", number, step)

    threads = [threading.Thread(target=work, args=(number,)) for number in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    lines = lines_of(tmp_path / "t.log")
    assert len(lines) == 1600
    assert all(" INFO t4: worker " in line and line.endswith(" done") for line in lines)


def test_two_loggers_with_one_name_do_not_double_every_line(form: tk.Misc, tmp_path: Path) -> None:
    Logger(form, name="t5", file=str(tmp_path / "a.log"), console=False)
    second = Logger(form, name="t5", file=str(tmp_path / "a.log"), console=False)
    second.warning("once")
    assert lines_of(tmp_path / "a.log").count(next(line for line in lines_of(tmp_path / "a.log") if "once" in line)) == 1
    assert len(lines_of(tmp_path / "a.log")) == 1


def test_destroying_the_form_closes_the_file_and_removes_the_handlers(tk_root: tk.Tk, tmp_path: Path) -> None:
    window = tk.Toplevel(tk_root)
    log = Logger(window, name="t6", file=str(tmp_path / "c.log"), console=False)
    assert logging.getLogger("t6").handlers
    window.destroy()
    tk_root.update()
    assert logging.getLogger("t6").handlers == []
    assert log.closed


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"level": "LOUD"}, "level"),
        ({"max_kb": 0}, "max_kb"),
        ({"backups": -1}, "backups"),
        ({"format": "%(nonsense)s"}, "format"),
    ],
)
def test_bad_settings_are_refused_with_a_message(form: tk.Misc, options: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Logger(form, name="bad", console=False, **options)


def test_the_viewer_shows_the_newest_lines_and_never_more_than_it_may(tk_root: tk.Tk, form: tk.Misc) -> None:
    log = Logger(form, name="t7", console=False)
    viewer = LogViewer(form, logger_name="t7", max_lines=50)
    viewer.pack()
    for number in range(1000):
        log.info("message %d", number)
    pump(tk_root, lambda: "message 999" in viewer.get("1.0", "end"))
    shown = viewer.get("1.0", "end").strip().splitlines()
    assert len(shown) == 50 and "message 950" in shown[0] and "message 999" in shown[-1]
    assert str(viewer.cget("state")) == "disabled"  # read only


def test_lines_that_arrive_in_several_batches_are_trimmed_from_the_top(tk_root: tk.Tk, form: tk.Misc) -> None:
    log = Logger(form, name="t7b", console=False)
    viewer = LogViewer(form, logger_name="t7b", max_lines=50)
    viewer.pack()
    for batch in range(3):
        for number in range(40):
            log.info("batch %d line %d", batch, number)
        pump(tk_root, lambda b=batch: f"batch {b} line 39" in viewer.get("1.0", "end"))
    shown = viewer.get("1.0", "end").strip().splitlines()
    assert len(shown) == 50 and "batch 1 line 30" in shown[0] and "batch 2 line 39" in shown[-1]


def test_the_viewer_is_only_touched_on_the_tk_thread_when_workers_log(tk_root: tk.Tk, form: tk.Misc) -> None:
    log = Logger(form, name="t8", console=False)
    viewer = LogViewer(form, logger_name="t8", max_lines=1000)
    viewer.pack()
    seen: list[int] = []
    original = viewer.insert
    gc.collect()
    viewer.insert = lambda *args, **kwargs: (seen.append(threading.get_ident()), original(*args, **kwargs))[1]
    threads = [threading.Thread(target=lambda n=n: [log.info("w%d %d", n, i) for i in range(100)]) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    pump(tk_root, lambda: viewer.get("1.0", "end").count("\n") >= 401)
    assert seen and set(seen) == {threading.get_ident()}


def test_the_viewer_filters_by_level_and_colours_problems(tk_root: tk.Tk, form: tk.Misc) -> None:
    log = Logger(form, name="t9", level="DEBUG", console=False)
    viewer = LogViewer(form, logger_name="t9", level="WARNING")
    viewer.pack()
    log.info("quiet")
    log.warning("careful")
    log.error("broken")
    pump(tk_root, lambda: "broken" in viewer.get("1.0", "end"))
    text = viewer.get("1.0", "end")
    assert "quiet" not in text and "careful" in text
    assert viewer.tag_ranges("error") and viewer.tag_ranges("warning")
    assert str(viewer.tag_cget("error", "foreground")) != str(viewer.tag_cget("warning", "foreground"))


def test_a_viewer_without_a_name_shows_every_logger(tk_root: tk.Tk, form: tk.Misc) -> None:
    first = Logger(form, name="t10a", console=False)
    second = Logger(form, name="t10b", console=False)
    viewer = LogViewer(form)
    viewer.pack()
    first.info("from a")
    second.info("from b")
    pump(tk_root, lambda: "from b" in viewer.get("1.0", "end"))
    assert "from a" in viewer.get("1.0", "end")
    viewer.destroy()
    assert not [h for h in logging.getLogger().handlers if h.__class__.__name__ == "_ViewerHandler"]


def test_destroying_the_viewer_detaches_it(tk_root: tk.Tk, form: tk.Misc) -> None:
    Logger(form, name="t11", console=False)
    before = len(logging.getLogger("t11").handlers)
    viewer = LogViewer(form, logger_name="t11")
    assert len(logging.getLogger("t11").handlers) == before + 1
    viewer.destroy()
    assert len(logging.getLogger("t11").handlers) == before


def test_a_viewer_size_must_be_sensible(form: tk.Misc) -> None:
    for bad in (0, 9, 200001):
        with pytest.raises(ValueError, match="max_lines"):
            LogViewer(form, max_lines=bad)
    with pytest.raises(ValueError, match="level"):
        LogViewer(form, level="LOUD")
