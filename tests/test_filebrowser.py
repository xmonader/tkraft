"""FileBrowser: reading off the UI thread, moving about, choosing, renaming, the root it stays in and awkward files."""

from __future__ import annotations

import os
import sys
import threading
import tkinter as tk
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from driving import wait_for
from tkraft import filebrowser, theme
from tkraft.filebrowser import FileBrowser, rename_new, size_text, within


@pytest.fixture(autouse=True)
def only_tmp_places(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The tree must not read the real home or drives."""
    monkeypatch.setattr(filebrowser, "places", lambda: [("Work", str(tmp_path))])


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    top = tmp_path / "top"
    (top / "Sub").mkdir(parents=True)
    (top / "beta").mkdir()
    (top / "Sub" / "inner.txt").write_text("in")
    (top / "a.txt").write_text("x" * 3000)
    (top / "c.md").write_text("y")
    (top / ".secret").write_text("z")
    return top


def settle(files: FileBrowser) -> None:
    root = files._root()
    wait_for(root, lambda: not files.loading and not files._tree_tokens)
    root.update()


def show(master: tk.Tk, path: Path, **options: Any) -> FileBrowser:
    master.deiconify()
    master.geometry("900x500")
    files = FileBrowser(master, path, **options)
    files.pack(fill="both", expand=True)
    master.update()
    settle(files)
    return files


def middle(files: FileBrowser, name: str) -> tuple[int, int]:
    index = next(i for i, record in enumerate(files.list.records) if record.name == name)
    left, top, right, bottom = files.list.label_box(index)
    return left + 4, (top + bottom) // 2


def click(files: FileBrowser, name: str, sequence: str = "<ButtonPress-1>", **more: Any) -> None:
    x, y = middle(files, name)
    canvas = files.list.canvas
    canvas.event_generate(sequence, x=x, y=y, **more)
    canvas.event_generate("<ButtonRelease-1>", x=x, y=y)
    files.update()


def double(files: FileBrowser, name: str) -> None:
    """Two presses at one place and nearly one time: Tk makes the double click itself."""
    x, y = middle(files, name)
    canvas = files.list.canvas
    for time in (5000, 5050):
        canvas.event_generate("<ButtonPress-1>", x=x, y=y, time=time)
        canvas.event_generate("<ButtonRelease-1>", x=x, y=y, time=time + 10)
        files.update()


def key(files: FileBrowser, sequence: str) -> None:
    files.list.canvas.focus_force()
    files.update()
    files.list.canvas.event_generate(sequence)
    files.update()


def test_folders_come_first_and_hidden_files_wait_to_be_asked(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder)
    assert files.names == ["beta", "Sub", "a.txt", "c.md"]
    assert files.status.cget("text") == "4 items"
    key(files, "<Control-h>")
    assert files.names == ["beta", "Sub", ".secret", "a.txt", "c.md"]
    assert files.hidden_button.value is True
    files.hidden = False
    assert files.names == ["beta", "Sub", "a.txt", "c.md"]


def test_sorting_by_size_uses_the_bytes_and_keeps_folders_first(tk_root: tk.Tk, folder: Path) -> None:
    (folder / "big.bin").write_bytes(b"0" * 200_000)  # "195.3 KB" would sort before "2.9 KB" as text
    files = show(tk_root, folder)
    files.sort("size")
    assert files.names == ["beta", "Sub", "c.md", "a.txt", "big.bin"]
    left, right = files.list.column_span("size")
    for press in ("<ButtonPress-1>", "<ButtonRelease-1>"):
        files.list.canvas.event_generate(press, x=(left + right) // 2, y=10)
    files.update()
    assert files.names == ["beta", "Sub", "big.bin", "a.txt", "c.md"]


def test_a_typed_filter_keeps_folders(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder)
    files.filter_field.entry.insert(0, "*.md")
    files.update()
    assert files.names == ["beta", "Sub", "c.md"]
    assert files.status.cget("text") == "3 of 4 items"
    files.pattern = "A.T"  # no wildcard: any part of the name, without regard to case
    assert files.names == ["beta", "Sub", "a.txt"]
    files.pattern = ""
    assert len(files.names) == 4


def test_open_folder_back_forward_and_up(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder)
    seen: list[Path] = []
    files.on_navigate = seen.append
    double(files, "Sub")
    settle(files)
    assert files.path == folder / "Sub" and files.names == ["inner.txt"]
    key(files, "<Alt-Left>")
    settle(files)
    assert files.path == folder
    key(files, "<Alt-Right>")
    settle(files)
    assert files.path == folder / "Sub"
    key(files, "<BackSpace>")
    settle(files)
    assert files.path == folder and files.value == [folder / "Sub"]  # the folder that was left is chosen
    assert seen == [folder / "Sub", folder, folder / "Sub", folder]


def test_enter_on_a_file_opens_it_and_clicks_choose_several(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder)
    opened: list[Path] = []
    chosen: list[list[Path]] = []
    files.on_open = opened.append
    files.on_change = chosen.append
    click(files, "a.txt")
    click(files, "c.md", state=0x4)  # Control
    assert files.value == [folder / "a.txt", folder / "c.md"]
    assert chosen[-1] == files.value and files.status.cget("text") == "4 items, 2 chosen"
    key(files, "<Return>")
    assert opened == [folder / "c.md"]


def test_browse_mode_chooses_one(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder, selectmode="browse")
    click(files, "a.txt")
    click(files, "c.md", state=0x4)
    assert files.value == [folder / "c.md"]


def test_value_takes_paths_of_this_folder_only(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder)
    files.value = [folder / "a.txt", "c.md", folder / "Sub" / "beta"]
    assert files.value == [folder / "a.txt", folder / "c.md"]
    files.value = None
    assert files.value == []


def test_the_delete_key_asks_the_program_and_removes_nothing(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder)
    asked: list[list[Path]] = []
    click(files, "a.txt")
    key(files, "<Delete>")  # nothing is set: nothing happens
    assert "Delete" not in menu_labels(files)
    files.on_delete = asked.append
    key(files, "<Delete>")
    assert asked == [[folder / "a.txt"]] and (folder / "a.txt").exists()
    assert "Delete" in menu_labels(files)


def menu_labels(files: FileBrowser) -> list[str]:
    menu = files.make_menu()
    return [menu.entrycget(i, "label") for i in range(int(menu.index("end")) + 1) if menu.type(i) == "command"]


def rename(files: FileBrowser, old: str, new: str) -> None:
    click(files, old)
    key(files, "<F2>")
    entry = files.list.editor
    assert entry is not None
    entry.delete(0, "end")
    entry.insert(0, new)
    entry.event_generate("<Return>")
    files.update()


def test_rename_in_place(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder)
    told: list[tuple[Path, Path]] = []
    files.on_rename = lambda old, new: told.append((old, new))
    rename(files, "a.txt", "z.log")
    assert not (folder / "a.txt").exists() and (folder / "z.log").read_text() == "x" * 3000
    assert told == [(folder / "a.txt", folder / "z.log")]
    assert files.value == [folder / "z.log"]
    assert files.list._items[files.list.cursor].values["type"] == "LOG file"


@pytest.mark.parametrize("taken", ["c.md", "beta"])
def test_rename_never_overwrites(tk_root: tk.Tk, folder: Path, taken: str) -> None:
    files = show(tk_root, folder)
    rename(files, "a.txt", taken)
    assert files.list.editor is not None and "already exists" in files.list.error
    assert (folder / "a.txt").read_text() == "x" * 3000
    assert (folder / "c.md").read_text() == "y" and (folder / "beta").is_dir()


def test_rename_refuses_a_path_as_a_name(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder)
    rename(files, "a.txt", "../a.txt")
    assert "cannot contain" in files.list.error
    assert (folder / "a.txt").exists() and not (folder.parent / "a.txt").exists()


@pytest.mark.parametrize("kind", ["file", "empty folder", "broken link"])
def test_rename_new_does_not_replace_what_appeared(tmp_path: Path, kind: str) -> None:
    source, target = tmp_path / "from", tmp_path / "to"
    if kind == "empty folder":  # os.rename alone would replace it
        source.mkdir()
        target.mkdir()
        (source / "kept").touch()
    else:
        source.write_text("one")
        if kind == "file":
            target.write_text("two")
        else:
            target.symlink_to("nowhere")
    with pytest.raises(FileExistsError):
        rename_new(str(source), str(target))
    assert os.path.lexists(source) and os.path.lexists(target)
    if kind == "file":
        assert target.read_text() == "two"


def test_new_folder_starts_a_rename_and_takes_a_free_name(tk_root: tk.Tk, folder: Path) -> None:
    (folder / "New folder").mkdir()
    files = show(tk_root, folder)
    key(files, "<Control-N>")
    assert (folder / "New folder 2").is_dir() and files.list.editor is not None
    assert files.list.editor.get() == "New folder 2"
    files.list.editor.delete(0, "end")
    files.list.editor.insert(0, "photos")
    files.list.editor.event_generate("<Return>")
    files.update()
    assert (folder / "photos").is_dir() and not (folder / "New folder 2").exists()


def test_new_folder_where_nothing_may_be_written_says_so(tk_root: tk.Tk, folder: Path) -> None:
    locked = folder / "Sub"
    locked.chmod(0o500)
    try:
        if os.access(locked, os.W_OK):
            pytest.skip("this user writes everywhere")
        files = show(tk_root, locked)
        files.new_folder()
        assert files.status.cget("text").startswith("The folder was not made")
    finally:
        locked.chmod(0o700)


def test_a_folder_that_may_not_be_read_or_is_gone(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder / "Sub")
    (folder / "Sub" / "inner.txt").unlink()
    (folder / "Sub").rmdir()
    key(files, "<F5>")
    settle(files)
    assert files.names == [] and files.status.cget("text") == "This folder no longer exists."
    key(files, "<Alt-Up>")
    settle(files)
    assert files.path == folder and "beta" in files.names
    locked = folder / "beta"
    locked.chmod(0)
    try:
        if not os.access(locked, os.R_OK):
            files.navigate(locked)
            settle(files)
            assert files.status.cget("text") == "You do not have permission to read this folder."
    finally:
        locked.chmod(0o700)


@pytest.mark.skipif(sys.platform == "win32", reason="needs symbolic links")
def test_broken_links_and_link_loops_are_shown_not_opened(tk_root: tk.Tk, folder: Path) -> None:
    (folder / "broken").symlink_to("nowhere")
    (folder / "loop").symlink_to("loop")
    (folder / "round").symlink_to(folder)
    os.mkfifo(folder / "pipe")
    files = show(tk_root, folder)
    types = {record.name: record.item["values"]["type"] for record in files.list.records}
    assert types["broken"] == "Broken link" and types["loop"] == "Link loop"
    assert types["round"] == "Link to folder" and types["pipe"] == "Special file"
    opened: list[Path] = []
    files.on_open = opened.append
    for name, words in (("broken", "leads nowhere"), ("loop", "goes round"), ("pipe", "not an ordinary file")):
        double(files, name)
        assert words in files.status.cget("text")
    assert opened == [] and files.path == folder


@pytest.mark.skipif(sys.platform != "linux", reason="other systems refuse such names")
def test_a_name_that_is_not_text(tk_root: tk.Tk, folder: Path) -> None:
    raw = os.fsencode(folder) + b"/bad\xff.txt"
    with open(raw, "wb"):
        pass
    files = show(tk_root, folder)
    assert "bad\udcff.txt" in files.names
    files.value = ["bad\udcff.txt"]
    assert os.fsencode(files.value[0]) == raw
    index = files.list.value[0]
    assert files.list.items[index]["text"] == "bad?.txt"
    assert files.list.begin_rename(index)
    files.list.editor.event_generate("<Return>")  # left as it is: the bytes stay
    files.update()
    assert os.path.exists(raw)


@pytest.mark.skipif(sys.platform == "win32", reason="needs symbolic links")
def test_root_is_checked_after_links_are_resolved(tk_root: tk.Tk, folder: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text("p")
    (folder / "way-out").symlink_to(outside)
    (folder / "file-out").symlink_to(outside / "private.txt")
    files = show(tk_root, folder, root=folder)
    assert files.up_button.state == "disabled" and files.breadcrumb.path == ["top"]
    opened: list[Path] = []
    files.on_open = opened.append
    for target in ("way-out", str(outside), "..", str(tmp_path / "top" / ".." / "outside")):
        files.navigate(target)
        settle(files)
        assert files.path == folder and "private.txt" not in files.names, target
        assert "outside the folder" in files.status.cget("text")
    assert files.back_button.state == "disabled"  # a refused move leaves no history
    double(files, "file-out")
    assert opened == [] and "outside the folder" in files.status.cget("text")
    assert files.tree is not None
    node = files.tree.child_ids()[0]
    files._read_node(node)
    settle(files)
    assert sorted(files.tree.get(child)["text"] for child in files.tree.child_ids(node)) == ["Sub", "beta"]


def test_within_is_not_a_prefix_of_the_text(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "database").mkdir()
    root = os.path.realpath(tmp_path / "data")
    assert within(str(tmp_path / "data"), root)
    assert not within(str(tmp_path / "database"), root)


def test_a_path_outside_root_is_refused_at_the_start(tk_root: tk.Tk, folder: Path) -> None:
    with pytest.raises(ValueError, match="path must lie in root"):
        FileBrowser(tk_root, folder.parent, root=folder)


@pytest.mark.parametrize(
    ("options", "words"),
    [({"view": "grid"}, "view must be"), ({"selectmode": "none"}, "selectmode"), ({"pattern": None}, "pattern"),
     ({"state": "off"}, "state"), ({"root": "no/such/folder"}, "root must be a folder"), ({"path": 5}, "path must be a path"),
     ({"path": "a\0b"}, "path must be a path")],
)
def test_bad_arguments(tk_root: tk.Tk, options: dict[str, Any], words: str) -> None:
    with pytest.raises(ValueError, match=words):
        FileBrowser(tk_root, **options)


def test_the_path_field_takes_a_folder_or_a_file(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder)
    key(files, "<Control-l>")
    assert files.path_field.winfo_ismapped() and files.path_field.get() == str(folder)
    files.path_field.delete(0, "end")
    files.path_field.insert(0, "Sub/inner.txt")
    files.path_field.event_generate("<Return>")
    settle(files)
    assert files.path == folder / "Sub" and files.value == [folder / "Sub" / "inner.txt"]
    assert files.breadcrumb.winfo_ismapped() and not files.path_field.winfo_ismapped()
    assert files.breadcrumb.path[-2:] == ["top", "Sub"]
    files.breadcrumb.select(len(files.breadcrumb.path) - 2)
    settle(files)
    assert files.path == folder


def test_the_tree_reads_a_folder_when_it_is_opened(tk_root: tk.Tk, folder: Path, tmp_path: Path) -> None:
    files = show(tk_root, folder)
    tree = files.tree
    assert tree is not None
    place = tree.child_ids()[0]
    assert tree.get(place)["text"] == "Work" and len(tree.child_ids(place)) == 1  # not read yet
    tree.tree.focus_force()
    tree.tree.selection_set(place)
    tree.tree.focus(place)
    files.update()
    settle(files)
    assert files.path == tmp_path  # choosing a place goes there
    tree.tree.event_generate("<Right>")
    files.update()
    settle(files)
    top = tree.child_ids(place)[0]
    assert tree.get(top)["text"] == "top"
    files.navigate(folder)
    settle(files)
    assert tree.selection == [top]
    files.new_folder()
    settle(files)
    tree.expand(top)
    files._read_node(top)
    settle(files)
    assert [tree.get(child)["text"] for child in tree.child_ids(top)] == ["beta", "New folder", "Sub"]


def test_reading_runs_off_the_ui_thread_and_can_be_stopped(tk_root: tk.Tk, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    files = show(tk_root, folder)
    gate, real, readers = threading.Event(), filebrowser._record, []

    def held(found: Any) -> Any:
        readers.append(threading.current_thread())
        gate.wait(10)
        return real(found)

    monkeypatch.setattr(filebrowser, "_record", held)
    files.navigate("Sub")
    wait_for(tk_root, lambda: bool(readers))
    files.update()
    assert files.loading and readers[0] is not threading.main_thread()
    assert files.stop_button.winfo_ismapped() and files.names == []
    assert files.status.cget("text").startswith("Reading")
    key(files, "<Escape>")
    assert not files.loading and not files.stop_button.winfo_ismapped()
    gate.set()
    for thread in set(readers):
        thread.join(10)
    for _ in range(5):
        tk_root.update()
    assert files.names == []  # the late answer is dropped


def test_a_late_answer_never_replaces_a_newer_folder(tk_root: tk.Tk, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    files = show(tk_root, folder)
    gate, real, readers = threading.Event(), filebrowser._record, []

    def held(found: Any) -> Any:
        if found.name == "inner.txt":
            readers.append(threading.current_thread())
            gate.wait(10)
        return real(found)

    monkeypatch.setattr(filebrowser, "_record", held)
    files.navigate("Sub")
    wait_for(tk_root, lambda: bool(readers))
    files.navigate(folder / "beta")
    settle(files)
    gate.set()
    readers[0].join(10)
    for _ in range(5):
        tk_root.update()
    assert files.path == folder / "beta" and files.names == []


def test_fifty_thousand_entries_are_drawn_only_where_seen(tk_root: tk.Tk, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    made = [filebrowser._Entry(f"f{n:05}.txt", "file", False, n, 0.0, False) for n in range(50_000)]
    monkeypatch.setattr(filebrowser, "read_folder", lambda *args, **more: filebrowser._Listing(str(folder), made))
    files = show(tk_root, folder)
    assert len(files.names) == 50_000
    assert len(files.list.canvas.find_all()) < 500
    key(files, "<End>")
    assert files.value == [folder / "f49999.txt"]
    files.pattern = "f4999"
    assert len(files.names) == 10


def test_context_menu_and_right_click(tk_root: tk.Tk, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    files = show(tk_root, folder)
    popped: list[tk.Menu] = []
    monkeypatch.setattr(tk.Menu, "tk_popup", lambda self, x, y: popped.append(self))
    click(files, "c.md", "<Button-3>")
    assert files.value == [folder / "c.md"] and len(popped) == 1
    assert [popped[0].entrycget(i, "label") for i in (0, 1)] == ["Open", "Rename"]
    opened: list[Path] = []
    files.on_open = opened.append
    popped[0].invoke(0)
    assert opened == [folder / "c.md"]
    key(files, "<Shift-F10>")
    assert len(popped) == 2
    popped[1].invoke("Show hidden files")
    assert files.hidden


def test_tiles(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder)
    files.tiles_button.invoke()
    files.update()
    assert files.view == "large" and files.list.columns_shown > 1
    files.view = "details"
    assert not files.tiles_button.value


def test_disabled_ignores_everything(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder, state="disabled")
    opened: list[Path] = []
    files.on_open = opened.append
    double(files, "Sub")
    files.new_folder()
    assert files.path == folder and files.value == [] and not (folder / "New folder").exists()
    assert files.up_button.state == "disabled" and str(files.filter_field.entry.cget("state")) == "disabled"
    files.configure(state="normal")
    files.update()
    double(files, "Sub")
    settle(files)
    assert files.path == folder / "Sub"


@pytest.fixture
def errors(tk_root: tk.Tk) -> Iterator[list[BaseException]]:
    found: list[BaseException] = []
    tk_root.report_callback_exception = lambda kind, error, trace: found.append(error)  # type: ignore[method-assign]
    yield found
    assert found == []


@pytest.mark.parametrize(("style", "mode", "contrast"), [("modern", "dark", "normal"), ("win95", "light", "normal"),
                                                         ("beos", "light", "normal"), ("modern", "light", "high")])
def test_styles_scale_and_a_clean_end(tk_root: tk.Tk, folder: Path, errors: list[BaseException], style: str, mode: str,
                                      contrast: str) -> None:
    tk_root.tk.call("tk", "scaling", 2.0)
    theme.attach(tk_root, {"style": style, "mode": mode, "contrast": contrast})
    files = show(tk_root, folder)
    assert files.list.canvas.find_all()
    files.navigate("Sub")
    files.destroy()  # while a folder is being read
    for _ in range(20):
        tk_root.update()
    theme.get(tk_root).set_mode("light")
    tk_root.update()


def test_sizes_in_words() -> None:
    assert [size_text(n) for n in (0, 1023, 1024, 1536, 1024**2 - 1, 5 * 1024**3)] == \
        ["0 B", "1023 B", "1.0 KB", "1.5 KB", "1.0 MB", "5.0 GB"]


def test_an_answer_already_on_its_way_is_dropped_too(tk_root: tk.Tk, folder: Path) -> None:
    files = show(tk_root, folder)
    seen: list[Path] = []
    files.on_navigate = seen.append
    files.navigate("Sub")
    for thread in threading.enumerate():
        if thread.name == "filebrowser":
            thread.join(10)  # its answer waits in the queue: the window has not been updated
    files.navigate(folder / "beta")
    settle(files)
    assert seen == [folder / "beta"]


@pytest.mark.skipif(os.name == "nt", reason="Windows refuses an existing target itself")
@pytest.mark.parametrize("kind", ["empty folder", "file without hard links"])
def test_rename_does_not_replace_what_appears_after_the_check(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, kind: str) -> None:
    """On a disk that cannot rename without replacing: the target is there although the check did not see it."""
    import ctypes

    source, target = tmp_path / "from", tmp_path / "to"
    if kind == "empty folder":
        source.mkdir()
        target.mkdir()
    else:
        source.write_text("mine")
        target.write_text("theirs")
    monkeypatch.setattr(ctypes, "CDLL", lambda *_a, **_k: object())  # no rename call that refuses to replace

    def no_links(*_a: Any, **_k: Any) -> None:
        raise PermissionError(1, "no hard links")

    monkeypatch.setattr(os, "link", no_links)
    monkeypatch.setattr(os.path, "lexists", lambda _path: False)
    with pytest.raises(FileExistsError):
        rename_new(str(source), str(target))
    assert source.exists() and target.exists()
    assert kind == "empty folder" or target.read_text() == "theirs"


@pytest.mark.skipif(os.name == "nt", reason="needs links")
@pytest.mark.parametrize("then", ["stop", "again", "refresh"])
def test_the_path_stays_in_root_when_a_refused_reading_is_interrupted(tk_root: tk.Tk, folder: Path, tmp_path: Path, then: str) -> None:
    (tmp_path / "other").mkdir()
    (tmp_path / "third").mkdir()
    files = show(tk_root, folder, root=folder)
    files.navigate(tmp_path / "other")
    if then == "stop":
        files.cancel()
    elif then == "again":
        files.navigate(tmp_path / "third")
    else:
        files.refresh()
    settle(files)
    assert files.path == folder
    assert files.names == ["beta", "Sub", "a.txt", "c.md"]


@pytest.mark.skipif(os.name == "nt", reason="needs links")
def test_a_folder_swapped_for_a_link_out_of_root_is_left_alone(tk_root: tk.Tk, folder: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    (outside / "private").mkdir(parents=True)
    (outside / "inner.txt").write_text("theirs")
    files = show(tk_root, folder, root=folder)
    files.navigate(folder / "Sub")
    settle(files)
    (folder / "Sub").rename(folder / "was")
    (folder / "Sub").symlink_to(outside)
    rename(files, "inner.txt", "taken.txt")
    assert "outside" in files.list.error
    assert sorted(os.listdir(outside)) == ["inner.txt", "private"]
    found, problem = filebrowser.subfolders(str(folder / "Sub"), str(folder), filebrowser.CancelToken(), False)
    assert found == [] and "outside" in problem


@pytest.mark.skipif(sys.platform != "linux", reason="other systems do not keep names that are not text")
def test_a_name_that_is_not_text_is_never_saved_with_replacement_signs(tk_root: tk.Tk, folder: Path) -> None:
    raw = os.fsencode(folder) + b"/caf\xe9.txt"
    with open(raw, "wb"):
        pass
    files = show(tk_root, folder)
    shown = "caf?.txt"
    old = os.fsdecode(b"caf\xe9.txt")
    rename(files, old, shown)  # not changed: nothing happens
    assert os.path.exists(raw)
    for wrong in ("caf?.md", "caf\ufffd.md"):
        rename(files, old, wrong)
        assert "not valid text" in files.list.error and os.path.exists(raw)
        files.list.end_rename(False)
    rename(files, old, "cafe.md")
    assert (folder / "cafe.md").exists() and not os.path.exists(raw)
