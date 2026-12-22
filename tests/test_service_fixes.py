"""Regression tests for the service modules: data source, dispatcher, tasks, settings, sockets, catalogs and more."""

from __future__ import annotations

import datetime as dt
import errno
import io
import json
import os
import socket
import sqlite3
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from tkraft import cursor, errors, i18n, net, runtime, schedule, settings, tasks, thread, tray
from tkraft import logging as tk_logging
from tkraft.runtime import DataSource, DataSourceError, DBGrid

GIVE_UP = 15.0  # only a failing test ever waits this long


def pump(root: tk.Misc, until: Callable[[], object]) -> bool:
    deadline = time.monotonic() + GIVE_UP
    while time.monotonic() < deadline:
        root.update()
        if until():
            return True
        time.sleep(0.002)
    return False


@pytest.fixture(autouse=True)
def no_message_box(monkeypatch) -> Iterator[None]:
    """An error report nobody expected fails the test; a real box would wait for a click for ever."""
    shown: list[tuple] = []

    def refuse(*args, **_options) -> None:
        shown.append(args)
        raise AssertionError(f"unexpected message box: {args}")

    for name in ("showerror", "showwarning", "showinfo", "askyesno"):
        monkeypatch.setattr(runtime.messagebox, name, refuse)
    yield
    assert not shown


@pytest.fixture
def source(tk_root: tk.Tk, tmp_path: Path):
    made = []

    def build(sql: str, **options) -> DataSource:
        path = tmp_path / f"data{len(made)}.db"
        connection = sqlite3.connect(path)
        connection.executescript(sql)
        connection.close()
        options.setdefault("table", "t")
        made.append(DataSource(tk_root, database=path.name, base_dir=str(tmp_path), active=True, **options))
        assert made[-1].active
        return made[-1]

    yield build
    for item in made:
        item.close()


ROWS = "create table t(id integer primary key, n text unique, q integer); insert into t(id, n) values(1,'a'),(2,'b'),(3,'c');"


# -- the data source ---------------------------------------------------------------------------------


def test_a_refused_write_releases_the_database(source, tmp_path: Path) -> None:
    data = source(ROWS)
    with pytest.raises(DataSourceError):
        data.update({"n": "b"})
    other = sqlite3.connect(tmp_path / "data0.db", timeout=0)
    try:
        other.execute("insert into t(id, n) values(9, 'z')")
        other.commit()
    finally:
        other.close()


def test_a_number_too_large_for_the_database_is_reported_and_the_edit_kept(source) -> None:
    data = source(ROWS)
    data.set_field("q", "99999999999999999999")
    with pytest.raises(DataSourceError):
        data.post()
    assert data.pending("q") == "99999999999999999999"


@pytest.mark.parametrize("key", [1, "1"])
def test_deleting_the_current_record_by_key_drops_its_edits(source, key) -> None:
    data = source(ROWS)
    data.set_field("n", "edit of 1")
    data.delete(key=key)
    assert not data.modified
    data.post()
    assert [row[1] for row in data.rows] == ["b", "c"]


def test_deleting_another_record_keeps_the_edits_of_the_current_one(source) -> None:
    data = source(ROWS)
    data.set_field("n", "edited")
    data.delete(key=2)
    data.post()
    assert [row[:2] for row in data.rows] == [(1, "edited"), (3, "c")]


def test_changing_another_record_settles_an_unposted_new_one(source) -> None:
    data = source(ROWS)
    data.append()
    data.delete(key=1)
    assert not data.inserting
    data.cancel()
    assert [row[0] for row in data.rows] == [2, 3]
    data.append()
    data.set_field("n", "new")
    data.update({"n": "B"}, key=2)
    assert not data.inserting and [row[1] for row in data.rows] == ["B", "c", "new"]


@pytest.mark.parametrize(
    ("sql", "values", "key"),
    [
        ("create table t(id integer primary key, n text); insert into t values(9,'z')", {"id": "", "n": "new"}, 10),
        ("create table t(id text primary key, n text); insert into t values('9','z')", {"id": 5, "n": "new"}, "5"),
        ("create table t(id text primary key, n text) without rowid", {"id": "k", "n": "new"}, "k"),
    ],
)
def test_insert_returns_the_key_the_database_stored(source, sql: str, values: dict, key: object) -> None:
    data = source(sql)
    assert data.insert(values) == key
    assert data.record == {"id": key, "n": "new"} and data.notice == ""


def test_a_database_path_may_start_with_a_dot_but_not_climb(tmp_path: Path) -> None:
    assert DataSource(database="./a/./f.db", base_dir=str(tmp_path)).search_paths()[0] == str(tmp_path / "a" / "f.db")
    for hostile in ("../f.db", "./../f.db", "a/../../f.db", "/etc/f.db"):
        with pytest.raises(DataSourceError):
            DataSource(database=hostile, base_dir=str(tmp_path)).search_paths()


def test_query_columns_with_one_name_are_numbered_and_line_up_in_the_grid(tk_root: tk.Tk, source) -> None:
    data = source(
        "create table a(id int, b_id int); create table b(id int, name text);"
        "insert into a values(1, 7); insert into b values(7, 'Bob');",
        table="", query="select a.id, b.id, b.name from a join b on b.id = a.b_id",
    )
    assert data.columns == ["id", "id_2", "name"] and data.record == {"id": 1, "id_2": 7, "name": "Bob"}
    grid = DBGrid(tk_root)
    grid.attach(data)
    assert str(grid.set("0", "id_2")) == "7" and grid.set("0", "name") == "Bob"
    assert runtime._unique_names(["id", "id", "id_2", "id"]) == ["id", "id_3", "id_2", "id_4"]


def test_leaving_a_cell_unchanged_keeps_null(tk_root: tk.Tk, source) -> None:
    data = source("create table t(id integer primary key, n text); insert into t values(1, null)")
    grid = DBGrid(tk_root, editable=True)
    grid.pack()
    grid.attach(data)
    tk_root.deiconify()

    def edit(text: str) -> None:
        tk_root.update()
        x, y, width, height = grid.bbox("0", "#2")
        # The middle: Tk counts the first pixels of a cell as the column before it.
        grid._begin_edit(SimpleNamespace(x=x + width // 2, y=y + height // 2))
        assert grid._editor[1] == "n"
        grid._editor[0].insert("end", text)
        grid._end_edit(commit=True)

    edit("")
    assert data.rows == [(1, None)]
    edit("x")
    assert data.rows == [(1, "x")]


def test_the_font_dialog_returns_when_its_window_is_destroyed(tk_root: tk.Tk, monkeypatch) -> None:
    waiting, rescued = [], []

    class Recorded(tk.BooleanVar):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            waiting.append(self)

    def rescue() -> None:
        rescued.append(True)
        for variable in waiting:
            variable.set(True)

    monkeypatch.setattr(runtime.tk, "BooleanVar", Recorded)
    window = tk.Toplevel(tk_root)
    dialog = runtime.FontDialog(window)
    if not dialog._fontchooser_available():
        pytest.skip("this Tk has no font chooser")
    tk_root.after(50, window.destroy)
    job = tk_root.after(int(GIVE_UP * 1000), rescue)
    assert dialog.execute() is None
    tk_root.after_cancel(job)
    assert not rescued


# -- the dispatcher ----------------------------------------------------------------------------------


def test_work_posted_while_an_item_shows_a_modal_window_still_runs(tk_root: tk.Tk) -> None:
    dispatcher = thread.Dispatcher.of(tk_root)
    log: list[str] = []

    def modal() -> None:
        window = tk.Toplevel(tk_root)
        window.wait_visibility()
        window.grab_set()
        dispatcher.post(lambda: (log.append("inner"), window.destroy()))
        rescue = tk_root.after(int(GIVE_UP * 1000), lambda: (log.append("rescued"), window.destroy()))
        window.wait_window()
        tk_root.after_cancel(rescue)
        log.append("closed")

    dispatcher.post(modal)
    assert pump(tk_root, lambda: "closed" in log)
    assert log == ["inner", "closed"]


def test_an_item_that_updates_the_window_ends_before_the_next_starts(tk_root: tk.Tk) -> None:
    dispatcher = thread.Dispatcher.of(tk_root)
    ended: list[int] = []

    def item(number: int) -> None:
        for _ in range(3):
            time.sleep(thread.TICK_MS / 1000)
            tk_root.update()
        ended.append(number)

    for number in range(6):
        dispatcher.post(item, number)
    assert pump(tk_root, lambda: len(ended) >= 6)
    assert ended == list(range(6))


def test_modal_windows_inside_each_other_are_limited_and_nothing_starves(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    tk_root.update()
    dispatcher = thread.Dispatcher.of(tk_root)
    ran, depths = [], []

    def item(number: int) -> None:
        ran.append(number)
        depths.append(dispatcher._depth)
        window = tk.Toplevel(tk_root)
        window.wait_visibility()
        window.grab_set()
        for _ in range(6):
            time.sleep(0.005)
            tk_root.update()
        window.destroy()

    total = thread.MAX_NESTED * 2
    for number in range(total):
        dispatcher.post(item, number)
    assert pump(tk_root, lambda: len(ran) >= total and dispatcher._depth == 0)
    assert ran == list(range(total)) and max(depths) <= thread.MAX_NESTED


# -- background tasks --------------------------------------------------------------------------------


def test_starting_from_the_done_handler_joins_the_queue(tk_root: tk.Tk) -> None:
    task = tasks.BackgroundTask(tk_root, "queue", when_started_again="queue")
    active, most, done = [], [], []
    release = threading.Event()

    def work(_run: tasks.Run, number: int) -> int:
        active.append(number)
        most.append(len(active))
        release.wait(GIVE_UP)
        time.sleep(0.02)
        active.remove(number)
        return number

    def finished(_run: tasks.Run, number: int) -> None:
        done.append(number)
        if number == 1:
            assert task.start(3)

    task.work, task.done = work, finished
    task.start(1)
    task.start(2)
    release.set()
    assert pump(tk_root, lambda: len(done) == 3 and not task.running)
    assert done == [1, 2, 3] and max(most) == 1


def test_closing_a_form_with_a_running_task_gives_the_cursors_back(tk_root: tk.Tk) -> None:
    form = tk.Toplevel(tk_root)
    task = tasks.BackgroundTask(form, busy_cursor=True)
    task.work = lambda run: run.sleep(GIVE_UP)
    task.start()
    assert cursor.is_busy(tk_root)
    form.destroy()
    assert pump(tk_root, lambda: not cursor.is_busy(tk_root))
    assert str(tk_root.cget("cursor")) == ""


def test_dropping_the_queue_from_a_handler_ends_the_busy_cursor(tk_root: tk.Tk) -> None:
    task = tasks.BackgroundTask(tk_root, when_started_again="queue", busy_cursor=True)
    done = []
    task.work = lambda _run: None
    task.done = lambda _run, _result: (task.cancel(), done.append(True))
    task.start()
    task.start()
    assert pump(tk_root, lambda: done and not cursor.is_busy(tk_root))
    assert done == [True] and not task.running


# -- the schedule ------------------------------------------------------------------------------------


def test_a_change_to_daylight_saving_time_does_not_move_an_interval(tk_root: tk.Tk) -> None:
    clock = {"seconds": 0.0, "offset": 0.0}
    start = dt.datetime(2026, 3, 29)
    scheduler = schedule.Scheduler(
        tk_root, mode="every", seconds=4 * 3600, enabled=False,
        wall=lambda: start + dt.timedelta(seconds=clock["seconds"] + clock["offset"]),
        mono=lambda: clock["seconds"], utc=lambda: 1.7e9 + clock["seconds"],
    )
    fired = []
    scheduler.run = lambda: fired.append(clock["seconds"] / 3600)
    scheduler.start()
    for minute in range(1, 5 * 60):
        clock["seconds"] = minute * 60.0
        if minute == 120:
            clock["offset"] = 3600.0
        scheduler.check()
    scheduler.stop()
    assert fired == [4.0] and scheduler.missed_runs == 0


def test_the_schedule_measures_real_time_unless_a_wall_clock_is_given(tk_root: tk.Tk) -> None:
    assert schedule.Scheduler(tk_root, enabled=False)._utc is time.time
    assert schedule.Scheduler(tk_root, enabled=False, wall=dt.datetime.now)._utc is None


# -- settings ----------------------------------------------------------------------------------------


KEYS = [{"name": "recent", "type": "json", "default": "[]"}, {"name": "size", "type": "int", "default": 12}]


def test_a_json_setting_changed_in_place_is_noticed_and_its_default_is_safe(tk_root: tk.Tk, tmp_path: Path) -> None:
    made = settings.Settings(tk_root, folder=str(tmp_path), keys=KEYS, remember_window=False)
    changes = []
    made.changed = lambda _settings, key, value: changes.append((key, list(value)))
    recent = made["recent"]
    recent.append("x")
    made["recent"] = recent
    assert made["recent"] == ["x"] and changes == [("recent", ["x"])]
    made["recent"].append("y")  # not announced, but a save still writes it
    made.save()
    assert settings.Settings(tk_root, folder=str(tmp_path), keys=KEYS, remember_window=False)["recent"] == ["x", "y"]
    made.reset("recent")
    assert made["recent"] == []


def test_a_value_of_the_wrong_type_leaves_a_copy_of_the_file(tk_root: tk.Tk, tmp_path: Path) -> None:
    text = '{"size": "14", "recent": [1]}'
    (tmp_path / "settings.json").write_text(text)
    made = settings.Settings(tk_root, folder=str(tmp_path), keys=KEYS, remember_window=False)
    assert made["size"] == 12 and made["recent"] == [1]
    made.save()
    assert (tmp_path / "settings.json.bad").read_text() == text


def test_a_nan_in_an_unknown_key_does_not_block_saving(tk_root: tk.Tk, tmp_path: Path) -> None:
    (tmp_path / "settings.json").write_text('{"size": 14, "future": NaN}')
    made = settings.Settings(tk_root, folder=str(tmp_path), keys=KEYS, remember_window=False)
    made["size"] = 20
    made.save()
    saved = json.loads((tmp_path / "settings.json").read_text())
    assert saved["size"] == 20 and saved["future"] != saved["future"]


def test_the_place_of_the_window_frame_is_saved(tk_root: tk.Tk, tmp_path: Path, monkeypatch) -> None:
    tk_root.deiconify()
    tk_root.geometry("300x200+100+100")
    tk_root.update()
    made = settings.Settings(tk_root, folder=str(tmp_path))
    # What a window manager with a title bar makes of it: the inside sits below the frame's corner.
    monkeypatch.setattr(tk_root, "winfo_geometry", lambda: "300x200+101+122", raising=False)
    made._remember_window()
    assert (made._window_state["x"], made._window_state["y"]) == (100, 100)
    monkeypatch.setattr(tk_root, "wm_geometry", lambda: "300x200-20+30", raising=False)
    made._remember_window()
    assert (made._window_state["x"], made._window_state["y"]) == (tk_root.winfo_screenwidth() - 320, 30)


def test_a_window_partly_beyond_the_left_edge_comes_back_there(tk_root: tk.Tk, tmp_path: Path) -> None:
    # The entry has the form that older versions wrote.
    window = {"x": -50, "y": 30, "width": 300, "height": 200, "state": "normal"}
    (tmp_path / "settings.json").write_text(json.dumps({"window": window}))
    tk_root.deiconify()
    made = settings.Settings(tk_root, folder=str(tmp_path))
    tk_root.update()
    assert (tk_root.winfo_x(), tk_root.winfo_y()) == (-50, 30)
    made._remember_window()
    assert (made._window_state["x"], made._window_state["width"]) == (-50, 300)


# -- sockets -----------------------------------------------------------------------------------------


def test_closing_the_window_closes_its_sockets(tk_root: tk.Tk) -> None:
    form = tk.Toplevel(tk_root)
    server, udp = net.TcpServer(form), net.UdpSocket(form)
    assert server.start() and udp.start()
    client = net.TcpClient(form, port=server.port)
    client.connect()
    assert pump(tk_root, lambda: client.is_connected and server.clients)
    hooks = len(thread.Dispatcher.of(tk_root)._close_hooks)
    form.destroy()
    assert not server.listening and not udp.listening and not client.is_connected
    assert len(thread.Dispatcher.of(tk_root)._close_hooks) == hooks - 3
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", server.port), 1)


def test_a_failed_accept_is_reported_and_the_server_goes_on(tk_root: tk.Tk, monkeypatch) -> None:
    accept, failures = socket.socket.accept, [OSError(errno.EMFILE, "Too many open files")]

    def flaky(self: socket.socket):
        if failures:
            raise failures.pop()
        return accept(self)

    monkeypatch.setattr(socket.socket, "accept", flaky)
    server, problems = net.TcpServer(tk_root), []
    server.failed = lambda _server, message: problems.append(message)
    assert server.start()
    with socket.create_connection(("127.0.0.1", server.port), GIVE_UP):
        assert pump(tk_root, lambda: server.clients and problems)
    assert len(problems) == 1 and "Too many open files" in problems[0]
    server.close()


def test_udp_stops_reading_while_the_tk_thread_is_behind(tk_root: tk.Tk) -> None:
    udp, got = net.UdpSocket(tk_root), []
    udp.message = lambda _udp, data, _address: got.append(data)
    assert udp.start()
    full = 2000
    with udp._lock:
        udp._backlog += full
    for text in ("one", "two", "three"):
        assert udp.send_to(text, "127.0.0.1", udp.port)
    deadline = time.monotonic() + GIVE_UP
    while udp._backlog <= full and time.monotonic() < deadline:
        time.sleep(0.005)
    time.sleep(0.2)
    assert udp._backlog == full + 1
    with udp._lock:
        udp._backlog -= full
    assert pump(tk_root, lambda: len(got) == 3)
    udp.close()


def test_an_impossible_host_name_is_reported(tk_root: tk.Tk) -> None:
    client, problems = net.TcpClient(tk_root, host="a..b", port=1), []
    client.failed = lambda _client, message: problems.append(message)
    client.connect()
    assert pump(tk_root, lambda: problems)
    client.close()


# -- translations ------------------------------------------------------------------------------------


STRINGS = 'msgid "Open"\nmsgstr "Öffnen"\n\nmsgid "Quit"\nmsgstr "Beenden"\n'


def translator(root: tk.Tk, folder: Path, code: str = "de", header: str = "UTF-8") -> i18n.Translator:
    start = f'msgid ""\nmsgstr "Language: {code}\\n"\n"Content-Type: text/plain; charset={header}\\n"\n\n' if header else ""
    (folder / f"{code}.po").write_text(start + STRINGS, encoding="utf-8")
    return i18n.Translator(root, folder=str(folder))


@pytest.mark.parametrize("header", ["CHARSET", "ISO-8859-1", ""])
def test_the_charset_named_in_a_po_header_does_not_matter(tk_root: tk.Tk, tmp_path: Path, header: str) -> None:
    made = translator(tk_root, tmp_path, header=header)
    assert made.set_language("de") == "de"
    assert made.tr("Open") == "Öffnen" and made.problems == []


def test_an_mo_file_with_an_unknown_charset_is_a_catalog_error(tmp_path: Path) -> None:
    data = i18n.compile_mo(i18n.parse_po('msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n' + STRINGS))
    (tmp_path / "de.mo").write_bytes(data.replace(b"UTF-8", b"XYZ-8"))
    with pytest.raises(i18n.CatalogError):
        i18n.read_catalog(str(tmp_path / "de.mo"))


def test_menu_entries_moved_by_an_insert_go_back_to_their_own_text(tk_root: tk.Tk, tmp_path: Path) -> None:
    menu = tk.Menu(tk_root, tearoff=0)
    menu.add_command(label="Open")
    menu.add_command(label="Quit")
    made = translator(tk_root, tmp_path)
    made.set_language("de")
    menu.insert_command(0, label="New")
    made.set_language("en")
    assert [menu.entrycget(index, "label") for index in range(3)] == ["New", "Open", "Quit"]


def test_a_window_opened_in_a_right_to_left_language_is_mirrored_once(tk_root: tk.Tk, tmp_path: Path) -> None:
    made = translator(tk_root, tmp_path, "ar")
    made.set_language("ar")
    window = tk.Toplevel(tk_root)
    label = tk.Label(window, text="Open", justify="left")
    label.pack(side="left")
    made.apply(window)
    assert label.pack_info()["side"] == "right" and str(label["justify"]) == "right"
    made.set_language("ar")
    assert label.pack_info()["side"] == "right" and str(label["justify"]) == "right"
    made.set_language("en")
    assert label.pack_info()["side"] == "left" and str(label["justify"]) == "left"


def test_a_column_added_to_a_mirrored_grid_is_left_and_listed(tk_root: tk.Tk, tmp_path: Path) -> None:
    frame = tk.Frame(tk_root)
    frame.pack()
    tk.Label(frame, text="a").grid(row=0, column=0)
    made = translator(tk_root, tmp_path, "ar")
    made.set_language("ar")
    late = tk.Label(frame, text="b")
    late.grid(row=0, column=1)
    made.set_language("ar")
    assert int(late.grid_info()["column"]) == 1 and made.rtl_skipped == [str(late)]


# -- logging, errors, the busy cursor and notifications ----------------------------------------------


def test_closing_an_older_logger_leaves_the_newer_one_of_that_name(tk_root: tk.Tk, tmp_path: Path) -> None:
    first, second = tk.Toplevel(tk_root), tk.Toplevel(tk_root)
    path = tmp_path / "app.log"
    tk_logging.Logger(first, "service-fixes", file=str(path), console=False)
    newer = tk_logging.Logger(second, "service-fixes", file=str(path), console=False)
    first.destroy()
    newer.info("still here")
    assert "still here" in path.read_text(encoding="utf-8")
    second.destroy()
    assert newer.logger.handlers == []


def test_an_error_is_logged_and_shown_when_stderr_is_closed(tk_root: tk.Tk, tmp_path: Path, monkeypatch) -> None:
    reporter = errors.ErrorReporter(tk_root, "Closed", log_dir=tmp_path)
    broken = io.StringIO()
    broken.close()
    monkeypatch.setattr(sys, "stderr", broken)
    for _ in range(2):  # the second one takes the path of a repeated error
        try:
            raise ValueError("lost?")
        except ValueError as error:
            reporter.handle(type(error), error, error.__traceback__)
    text = (tmp_path / errors.LOG_NAME).read_text(encoding="utf-8")
    assert "lost?" in text and "(repeat 1)" in text and reporter.dialog is not None
    reporter.close()


def test_the_librarys_own_callbacks_are_not_the_programs(tk_root: tk.Tk) -> None:
    assert not cursor._is_user_callback(runtime.Timer(tk_root)._tick)
    assert not cursor._is_user_callback(tk_root.destroy)
    assert cursor._is_user_callback(lambda: None)


def test_closing_does_not_wait_for_a_notification_program_that_hangs(tk_root: tk.Tk) -> None:
    waits: list[float] = []
    notifier = tray.Notifier(tk_root)
    notifier._threads = [SimpleNamespace(join=waits.append), SimpleNamespace(join=waits.append)]  # type: ignore[list-item]
    notifier.close()
    assert len(waits) == 2 and max(waits) <= tray.CLOSE_SECONDS < 2


def test_a_message_on_its_way_is_not_cut_off_by_closing(tk_root: tk.Tk, tmp_path: Path, monkeypatch) -> None:
    if os.name == "nt":
        pytest.skip("uses a shell script in place of the notification program")
    program, shown = tmp_path / "notify-send", tmp_path / "shown"
    program.write_text(f'#!/bin/sh\necho "$8" > "{shown}"\n')
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    notifier = tray.Notifier(tk_root)
    notifier.platform = "linux"
    assert notifier.notify("Bye") == "notify-send"
    notifier.close()
    deadline = time.monotonic() + GIVE_UP
    while not (shown.exists() and shown.read_text()) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert shown.read_text().strip() == "Bye"


def test_a_column_named_rowid_does_not_make_an_edit_hit_other_rows(source) -> None:
    table = source("create table t(rowid text, n text); insert into t values('same','a'),('same','b');")
    table.update({"n": "changed"})
    assert [row[1] for row in table._rows] == ["changed", "b"]
    table.delete()
    assert [row[1] for row in table._rows] == ["b"]


def test_a_table_that_hides_every_row_number_is_read_only(source) -> None:
    table = source("create table t(rowid, oid, _rowid_); insert into t values(1,1,1);")
    assert not table.editable
