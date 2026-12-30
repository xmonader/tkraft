"""FileBrowser: a panel with places, a folder tree and the files of one folder. Standard library only.

    files = FileBrowser(parent, path="~/Projects")
    files.on_open = lambda path: print("open", path)
    files.on_delete = lambda paths: ...   # the widget never deletes anything itself

Above are back, forward, up, the path as links (Ctrl+L turns it into a field), a filter by pattern, hidden files, tiles,
new folder and refresh. At the left the tree starts at the places (home, desktop, mounted drives) and reads a folder
when it is opened. At the right are the files, as a table that sorts by a click on a heading or as tiles.

Folders are read on a worker thread, which ``cancel()`` or the Stop button ends. Broken links, link loops, names that
are not valid text and folders that may not be read or have gone are shown as such, never raised.

``value`` is the list of chosen paths. Enter or a double click opens a folder, or calls ``on_open(path)`` for a file.
F2 renames and never replaces a file that exists. Delete calls ``on_delete(paths)`` when the program has set it.
Alt+Left, Alt+Right and Alt+Up go back, forward and up, as does Backspace for up. F5 reads again, Ctrl+H shows hidden
files, Ctrl+Shift+N makes a folder, the Menu key or Shift+F10 opens the context menu, Escape stops a reading.

With ``root`` the browser does not leave that folder: every path is checked after its links are resolved. That guards
against mistakes and stray links. It is not a sandbox against another process that changes the disk while it reads.
"""

from __future__ import annotations

import errno
import os
import re
import stat
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable, Iterable
from pathlib import Path
from tkinter import ttk
from typing import Any

from . import look as look
from .fields import LabeledEntry
from .listview import ListView
from .press import IconButton
from .search import Breadcrumb
from .sysdialogs import _matches, name_problem
from .thread import Cancelled, CancelToken, Dispatcher
from .tree import DataTree

VIEWS = ("details", "large")
TREE_LIMIT = 2000  # subfolders of one folder in the tree; the list shows them all
PROGRESS_EVERY = 200
MANY = 5000  # from here on a typed filter waits for a pause: each change takes a noticeable time
FILTER_PAUSE = 250
IMAGE_SUFFIXES = frozenset((".png", ".gif", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff", ".svg", ".ico"))
COLUMNS = (
    {"key": "size", "heading": "Size", "width": 90, "anchor": "e"},
    {"key": "type", "heading": "Type", "width": 100},
    {"key": "modified", "heading": "Modified", "width": 130},
)
_HIDDEN_FLAG = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x2)


def printable(text: str) -> str:
    """Text Tk can show: bytes of a name that are not text become question marks."""
    return text.encode("utf-8", "replace").decode("utf-8", "replace")


def size_text(size: int) -> str:
    """A number of bytes as a person writes it, with 1 KB as 1024 bytes."""
    if size < 1024:
        return f"{size} B"
    amount = float(size)
    for unit in ("KB", "MB", "GB", "TB", "PB"):
        amount /= 1024
        if amount < 1023.95 or unit == "PB":
            break
    return f"{amount:.1f} {unit}"


def _time_text(mtime: float | None) -> str:
    if mtime is None:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime))
    except (OverflowError, OSError, ValueError):  # a time stamp no calendar has
        return ""


def within(path: str, root: str) -> bool:
    """Whether ``path``, with its links resolved, is ``root`` or lies under it. ``root`` must be a resolved path."""
    real = os.path.normcase(os.path.realpath(path))
    top = os.path.normcase(root)
    try:
        return os.path.commonpath([real, top]) == top
    except ValueError:  # another drive
        return False


class _Entry:
    """One file of a folder, as the worker read it."""

    __slots__ = ("name", "kind", "link", "size", "mtime", "hidden", "item")

    def __init__(self, name: str, kind: str, link: bool, size: int | None, mtime: float | None, hidden: bool) -> None:
        self.name, self.kind, self.link, self.size, self.mtime, self.hidden = name, kind, link, size, mtime, hidden
        self.item: dict[str, Any] = {}
        self.describe()

    @property
    def folder(self) -> bool:
        return self.kind == "folder"

    def type_text(self) -> str:
        if self.kind == "folder":
            return "Link to folder" if self.link else "Folder"
        fixed = {"broken": "Broken link", "loop": "Link loop", "special": "Special file", "unknown": "Unknown"}
        if self.kind in fixed:
            return fixed[self.kind]
        suffix = os.path.splitext(self.name)[1][1:]
        kind = f"{printable(suffix).upper()} file" if suffix else "File"
        return f"Link to {kind}" if self.link else kind

    def describe(self) -> None:
        """Make the item the list shows from the name and the facts."""
        if self.kind == "folder":
            icon = "folder"
        elif self.kind in ("broken", "loop", "unknown"):
            icon = "warning"
        elif os.path.splitext(self.name)[1].lower() in IMAGE_SUFFIXES:
            icon = "image"
        else:
            icon = "file"
        size = "" if self.size is None or self.kind != "file" else size_text(self.size)
        values = {"size": size, "type": self.type_text(), "modified": _time_text(self.mtime)}
        self.item = {"text": printable(self.name), "icon": icon, "values": values}


def _record(found: os.DirEntry[str]) -> _Entry | None:
    """The entry for one name of a folder, or None when it vanished while the folder was read."""
    try:
        link = found.is_symlink()
    except OSError:
        link = False
    hidden = found.name.startswith(".")
    try:
        info = found.stat()
    except OSError as error:
        try:
            own = found.stat(follow_symlinks=False)
        except FileNotFoundError:
            return None
        except OSError:
            return _Entry(found.name, "unknown", link, None, None, hidden)
        kind = "loop" if error.errno == errno.ELOOP else "broken" if link else "unknown"
        return _Entry(found.name, kind, link, None, own.st_mtime, hidden)
    if os.name == "nt" and getattr(info, "st_file_attributes", 0) & _HIDDEN_FLAG:
        hidden = True
    kind = "folder" if stat.S_ISDIR(info.st_mode) else "file" if stat.S_ISREG(info.st_mode) else "special"
    return _Entry(found.name, kind, link, info.st_size, info.st_mtime, hidden)


def _reason(error: OSError) -> str:
    if isinstance(error, FileNotFoundError):
        return "This folder no longer exists."
    if isinstance(error, NotADirectoryError):
        return "This is not a folder."
    if isinstance(error, PermissionError):
        return "You do not have permission to read this folder."
    if error.errno == errno.ELOOP:
        return "This link goes round in a circle."
    return f"This folder cannot be read: {error.strerror or error}."


class _Listing:
    def __init__(self, path: str, entries: list[_Entry], problem: str = "", refused: bool = False, select: str = "") -> None:
        self.path, self.entries, self.problem, self.refused, self.select = path, entries, problem, refused, select


def read_folder(path: str, root: str, token: CancelToken, progress: Callable[[int], Any], file_too: bool = False) -> _Listing:
    """Read one folder (worker thread). With ``file_too`` a path to a file reads its folder and names the file."""
    select = ""
    real = os.path.realpath(path) if root else path
    if root and not within(real, root):
        return _Listing(path, [], "This is outside the folder you may browse.", refused=True)
    if file_too and os.path.lexists(real) and not os.path.isdir(real):
        real, select = os.path.split(real)
    entries: list[_Entry] = []
    problem = ""
    try:
        with os.scandir(real) as found:
            for number, each in enumerate(found):
                if number % PROGRESS_EVERY == 0:
                    token.check()
                    progress(number)
                made = _record(each)
                if made is not None:
                    entries.append(made)
    except OSError as error:
        problem = _reason(error)
    token.check()
    return _Listing(real, entries, problem, select=select)


def subfolders(path: str, root: str, token: CancelToken, hidden: bool) -> tuple[list[tuple[str, str, bool]], str]:
    """The folders in a folder for the tree (worker thread): name, path and whether it may be opened further."""
    out: list[tuple[str, str, bool]] = []
    problem = ""
    here = os.path.realpath(path)
    if root and not within(here, root):  # it was replaced by a link since it was listed
        return [], "This is outside the folder you may browse."
    try:
        with os.scandir(path) as found:
            for number, each in enumerate(found):
                if number % PROGRESS_EVERY == 0:
                    token.check()
                try:
                    if not each.is_dir() or (not hidden and each.name.startswith(".")):
                        continue
                    link = each.is_symlink()
                except OSError:
                    continue
                if root and link and not within(each.path, root):
                    continue
                # a link back to a folder above itself would open for ever
                circle = link and within(here, os.path.realpath(each.path))
                out.append((each.name, each.path, not circle))
    except OSError as error:
        problem = _reason(error)
    token.check()
    out.sort(key=lambda one: (one[0].casefold(), one[0]))
    return out, problem


def _desktop(home: str) -> str:
    """The desktop folder, as the desktop's own settings name it where there are any."""
    found = os.path.join(home, "Desktop")
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    try:
        with open(os.path.join(config, "user-dirs.dirs"), encoding="utf-8", errors="replace") as handle:
            text = handle.read(65536)
    except OSError:
        return found
    match = re.search(r'^\s*XDG_DESKTOP_DIR="(.*)"\s*$', text, re.MULTILINE)
    return match.group(1).replace("$HOME", home) if match else found


def _drives() -> list[tuple[str, str]]:
    """The mounted drives. Their folders are not touched: a dead network drive would stop the window."""
    if os.name == "nt":
        import ctypes

        mask = ctypes.windll.kernel32.GetLogicalDrives()  # type: ignore[attr-defined]
        return [(f"{chr(65 + n)}:", f"{chr(65 + n)}:\\") for n in range(26) if mask >> n & 1]
    found = [("File system", "/")]
    if sys.platform == "darwin":
        try:
            with os.scandir("/Volumes") as volumes:
                found += [(one.name, one.path) for one in volumes if not one.is_symlink()]
        except OSError:
            pass
        return found
    try:
        with open("/proc/mounts", encoding="utf-8", errors="surrogateescape") as handle:
            lines = handle.read(1 << 20).splitlines()
    except OSError:
        return found
    for line in lines:
        parts = line.split()
        if len(parts) < 2:
            continue
        where = re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), parts[1])
        if where.startswith(("/media/", "/run/media/", "/mnt/")) and (os.path.basename(where), where) not in found:
            found.append((os.path.basename(where), where))
    return found


def places() -> list[tuple[str, str]]:
    """Label and path of home, the desktop and the mounted drives."""
    out: list[tuple[str, str]] = []
    home = os.path.expanduser("~")
    if os.path.isdir(home):
        out.append(("Home", home))
    desktop = _desktop(home)
    if os.path.normpath(desktop) != os.path.normpath(home) and os.path.isdir(desktop):
        out.append(("Desktop", desktop))
    return out + _drives()


def rename_new(source: str, target: str) -> None:
    """Rename without ever replacing what is at ``target``: FileExistsError when something is there."""
    if os.name == "nt":
        os.rename(source, target)  # Windows refuses an existing target itself
        return
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    old, new = os.fsencode(source), os.fsencode(target)
    result = None
    if sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        result = libc.renamex_np(old, new, 4)  # RENAME_EXCL
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, old, -100, new, 1)  # AT_FDCWD, RENAME_NOREPLACE
    if result == 0:
        return
    if result is not None:
        code = ctypes.get_errno()
        if code not in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP):  # else this disk cannot do it in one step
            raise OSError(code, os.strerror(code), source, None, target)
    if os.path.lexists(target):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), target)
    folder = os.path.isdir(source) and not os.path.islink(source)
    if not folder:
        try:
            os.link(source, target, follow_symlinks=False)  # fails when the target appeared meanwhile
        except FileExistsError:
            raise
        except (OSError, NotImplementedError):  # a disk without hard links
            pass
        else:
            os.unlink(source)
            return
    # take the name first, which fails when it is taken, then rename onto what was taken
    if folder:
        os.mkdir(target)
    else:
        os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    try:
        os.rename(source, target)
    except OSError:
        (os.rmdir if folder else os.unlink)(target)
        raise


class _FileList(ListView):
    """A ListView that keeps folders before files and sorts by the facts, not by the texts that show them."""

    def __init__(self, master: tk.Misc, **options: Any) -> None:
        self.records: list[_Entry] = []
        super().__init__(master, columns=COLUMNS, renamable=True, **options)
        self._sort = ("text", False)

    def show(self, records: list[_Entry]) -> None:
        self.records = records
        self.items = [record.item for record in records]

    def _arrange(self) -> None:
        records = self.records
        key, descending = self._sort or ("text", False)
        order = sorted(range(len(self._items)), key=lambda i: (records[i].name.casefold(), records[i].name))
        if key != "text":
            fact: Callable[[int], Any] = {
                "size": lambda i: records[i].size if records[i].kind == "file" else 0,
                "type": lambda i: records[i].item["values"]["type"].casefold(),
                "modified": lambda i: records[i].mtime or 0.0,
            }[key]
            order.sort(key=fact, reverse=descending)
        elif descending:
            order.reverse()
        self._sorted = [i for i in order if records[i].folder] + [i for i in order if not records[i].folder]
        if self._query:
            self._search_refresh()
        else:
            self._put_in_order(self._sorted)


def _path_text(value: Any, name: str) -> str:
    if not isinstance(value, (str, os.PathLike)):
        raise ValueError(f"{name} must be a path, not {value!r}")
    text = os.fspath(value)
    if not isinstance(text, str) or "\0" in text:
        raise ValueError(f"{name} must be a path, not {value!r}")
    return text


class FileBrowser(look.StateOption, look.Watchable, ttk.Frame):
    """Browse the files of the computer, or of one folder. See the module text."""

    def __init__(
        self,
        master: tk.Misc,
        path: str | os.PathLike[str] = "",
        root: str | os.PathLike[str] | None = None,
        view: str = "details",
        selectmode: str = "extended",
        pattern: str = "",
        hidden: bool = False,
        tree: bool = True,
        state: str = "normal",
        **options: Any,
    ) -> None:
        if view not in VIEWS:
            raise ValueError(f"view must be one of {', '.join(VIEWS)}, not {view!r}")
        if selectmode not in ("browse", "extended"):
            raise ValueError(f"selectmode must be one of browse, extended, not {selectmode!r}")
        self._check_state(state)
        if not isinstance(pattern, str):
            raise ValueError(f"pattern must be text, not {pattern!r}")
        self._root_folder = ""
        if root is not None:
            given = os.path.expanduser(_path_text(root, "root"))
            if not os.path.isdir(given):
                raise ValueError(f"root must be a folder, not {root!r}")
            self._root_folder = os.path.realpath(given)
        start = os.path.expanduser(_path_text(path, "path"))
        start = os.path.abspath(start or self._root_folder or os.path.expanduser("~"))
        if self._root_folder:
            start = os.path.realpath(start)
            if not within(start, self._root_folder):
                raise ValueError(f"path must lie in root, not {path!r}")
        super().__init__(master, **options)
        self._init_watch()
        self._init_state(state)
        self.on_open: Callable[[Path], Any] | None = None
        self.on_delete: Callable[[list[Path]], Any] | None = None
        self.on_navigate: Callable[[Path], Any] | None = None
        self.on_rename: Callable[[Path, Path], Any] | None = None
        self.menu: tk.Menu | None = None
        self.problem = ""
        self._path = start
        self._listed = ""  # the folder the entries below belong to
        self._entries: list[_Entry] = []
        self._pattern = pattern
        self._hidden = bool(hidden)
        self._back: list[str] = []
        self._forward: list[str] = []
        self._undo_move: tuple[str, list[str], list[str]] | None = None
        self._token: CancelToken | None = None
        self._filter_job: str | None = None
        self._notice = ""
        self._tree_tokens: dict[str, CancelToken] = {}
        self._read_count = 0
        self._wanted: set[str] = set()  # names to choose once the folder has been read
        self._announced: str | None = None
        self._nodes: dict[str, str] = {}  # tree node: path
        self._loaded: set[str] = set()  # tree nodes whose folders have been read
        self._node_number = 0
        self._crumbs: list[str] = []
        self._dispatcher = Dispatcher.of(self)
        self._build(view, selectmode, tree)
        look.follow(self, self._restyle)
        self._restyle()
        self.bind("<Destroy>", self._destroyed, add="+")
        self._apply_enabled()
        self._load()

    # -- building ----------------------------------------------------------------------------------------------

    def _build(self, view: str, selectmode: str, tree: bool) -> None:
        gap = look.px(self, 8)
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, gap))
        self.back_button = IconButton(bar, "arrow_left", self.go_back, tooltip="Back (Alt+Left)")
        self.forward_button = IconButton(bar, "arrow_right", self.go_forward, tooltip="Forward (Alt+Right)")
        self.up_button = IconButton(bar, "arrow_up", self.go_up, tooltip="Up one folder (Alt+Up)")
        for button in (self.back_button, self.forward_button, self.up_button):
            button.pack(side="left")
        self.refresh_button = IconButton(bar, "refresh", self.refresh, tooltip="Read again (F5)")
        self.stop_button = IconButton(bar, "stop", self.cancel, tooltip="Stop reading (Esc)")
        self.new_button = IconButton(bar, "plus", self.new_folder, tooltip="New folder (Ctrl+Shift+N)")
        self.tiles_button = IconButton(bar, "image", self._tiles_pressed, tooltip="Show as tiles", toggle=True)
        self.hidden_button = IconButton(bar, "eye", self._hidden_pressed, tooltip="Show hidden files (Ctrl+H)", toggle=True)
        self.tiles_button.value = view == "large"
        self.hidden_button.value = self._hidden
        self.filter_field = LabeledEntry(bar, text=self._pattern, placeholder="Filter, such as *.txt", icon="filter")
        self.filter_field.entry.configure(width=18)
        look.trace(self, self.filter_field.variable, self._filter_written)
        self.path_button = IconButton(bar, "edit", self.show_path_field, tooltip="Type a path (Ctrl+L)")
        for widget in (self.refresh_button, self.new_button, self.tiles_button, self.hidden_button):
            widget.pack(side="right")
        self.filter_field.pack(side="right", padx=(gap, gap))
        self.path_button.pack(side="right")
        self._where = ttk.Frame(bar)
        self._where.pack(side="left", fill="x", expand=True, padx=(gap, 0))
        self.breadcrumb = Breadcrumb(self._where, path=[])
        self.breadcrumb.on_select = self._crumb_chosen
        self.breadcrumb.pack(fill="x")
        self.path_field = ttk.Entry(self._where)
        for sequence in ("<Return>", "<KP_Enter>"):
            self.path_field.bind(sequence, lambda _e: self._path_entered())
        self.path_field.bind("<Escape>", lambda _e: self._path_left(True))
        self.path_field.bind("<FocusOut>", lambda _e: self._path_left(False))

        self.status = ttk.Label(self, anchor="w")
        self.status.pack(side="bottom", fill="x", pady=(look.px(self, 4), 0))

        panes = ttk.PanedWindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True)
        self.tree: DataTree | None = None
        if tree:
            self.tree = DataTree(panes)
            self.tree.tree.configure(height=10)
            self.tree.tree.column("#0", width=look.px(self, 170), minwidth=look.px(self, 100))
            panes.add(self.tree, weight=0)
            self.tree.on_select = self._tree_chosen
            self.tree.tree.bind("<<TreeviewOpen>>", self._tree_opened, add="+")
            self._fill_places()
        self.list = _FileList(panes, view=view, selectmode=selectmode, name_width=220)
        panes.add(self.list, weight=1)
        self.list.on_activate = self._activate
        self.list.on_rename = self._rename
        self.list.on_change = lambda _indexes: self._selection_changed()
        canvas = self.list.canvas
        for sequence, call in (
            ("<Alt-Left>", self.go_back), ("<Alt-Right>", self.go_forward), ("<Alt-Up>", self.go_up), ("<BackSpace>", self.go_up),
            ("<F5>", self.refresh), ("<Control-h>", self._toggle_hidden), ("<Control-l>", self.show_path_field),
            ("<Control-N>", self.new_folder), ("<Delete>", self.request_delete), ("<Escape>", self._escape),
            ("<Shift-F10>", self._menu_at_cursor), ("<Menu>", self._menu_at_cursor),
        ):
            canvas.bind(sequence, lambda _event, run=call: self._key(run))
        canvas.bind("<Button-2>" if self.tk.call("tk", "windowingsystem") == "aqua" else "<Button-3>", self._right_click)

    def _restyle(self) -> None:
        if not look.alive(self):
            return
        palette = look.colours(self)
        self.status.configure(foreground=palette["danger" if self.problem else "text_muted"])

    def _key(self, run: Callable[[], Any]) -> str:
        if self.enabled:
            run()
        return "break"

    # -- what is shown ------------------------------------------------------------------------------------------

    @property
    def path(self) -> Path:
        """The folder that is shown, or being read."""
        return Path(self._path)

    @path.setter
    def path(self, path: str | os.PathLike[str]) -> None:
        self.navigate(path)

    @property
    def root(self) -> Path | None:
        return Path(self._root_folder) if self._root_folder else None

    @property
    def loading(self) -> bool:
        return self._token is not None

    @property
    def names(self) -> list[str]:
        """The names in view, in the order shown."""
        return [self.list.records[index].name for index in self.list.order]

    @property
    def value(self) -> list[Path]:
        """The chosen files and folders, in the order shown."""
        records, chosen = self.list.records, set(self.list.value)
        return [Path(self._listed, records[index].name) for index in self.list.order if index in chosen]

    @value.setter
    def value(self, paths: Iterable[str | os.PathLike[str]] | str | os.PathLike[str] | None) -> None:
        if paths is None:
            paths = []
        elif isinstance(paths, (str, os.PathLike)):
            paths = [paths]
        texts = [_path_text(one, "value") for one in paths]
        wanted = {os.path.basename(one) for one in texts if os.path.dirname(one) in ("", self._path)}
        if self.loading:
            self._wanted = wanted
            return
        self.list.value = [index for index, record in enumerate(self.list.records) if record.name in wanted]

    @property
    def view(self) -> str:
        return self.list.view

    @view.setter
    def view(self, view: str) -> None:
        if view not in VIEWS:
            raise ValueError(f"view must be one of {', '.join(VIEWS)}, not {view!r}")
        self.list.view = view
        self.tiles_button.value = view == "large"

    @property
    def pattern(self) -> str:
        return self._pattern

    @pattern.setter
    def pattern(self, pattern: str) -> None:
        if not isinstance(pattern, str):
            raise ValueError(f"pattern must be text, not {pattern!r}")
        self.filter_field.value = pattern
        self._filter_typed()

    @property
    def hidden(self) -> bool:
        return self._hidden

    @hidden.setter
    def hidden(self, hidden: bool) -> None:
        self.hidden_button.value = bool(hidden)
        if bool(hidden) == self._hidden:
            return
        self._hidden = bool(hidden)
        self._show_entries()
        for node in list(self._loaded):
            self._read_node(node)

    def sort(self, key: str, descending: bool = False) -> None:
        """Sort by ``text`` (the name), ``size``, ``type`` or ``modified``. Folders stay first."""
        self.list.sort(key, descending)

    # -- moving about -------------------------------------------------------------------------------------------

    def navigate(self, path: str | os.PathLike[str]) -> None:
        """Show another folder. A relative path starts at the folder shown; a file shows its folder with it chosen."""
        text = os.path.expanduser(_path_text(path, "path"))
        if not text:
            raise ValueError("path must not be empty")
        target = os.path.abspath(os.path.join(self._path, text))
        if target == self._path:
            self.refresh()
            return
        before = (self._path, list(self._back), list(self._forward))
        self._back.append(self._path)
        self._forward.clear()
        self._move(target, before, file_too=True)

    def go_back(self) -> None:
        if self._back:
            before = (self._path, list(self._back), list(self._forward))
            self._forward.append(self._path)
            self._move(self._back.pop(), before)

    def go_forward(self) -> None:
        if self._forward:
            before = (self._path, list(self._back), list(self._forward))
            self._back.append(self._path)
            self._move(self._forward.pop(), before)

    def go_up(self) -> None:
        parent = os.path.dirname(self._path)
        if self._can_go_up():
            came_from = os.path.basename(self._path)
            self.navigate(parent)
            self._wanted = {came_from}

    def _can_go_up(self) -> bool:
        return os.path.dirname(self._path) != self._path and self._path != self._root_folder

    def _move(self, target: str, before: tuple[str, list[str], list[str]], file_too: bool = False) -> None:
        self.list._editor_left()  # a name half typed belongs to the folder that is left
        if not look.alive(self):
            return
        if self._token is None or self._undo_move is None:  # else the place to return to is the one last shown
            self._undo_move = before
        self._path = target
        self._wanted = set()
        self._notice = ""
        self._load(file_too)

    def refresh(self) -> None:
        """Read the folder again and keep what is chosen."""
        self.list._editor_left()
        if not look.alive(self):
            return
        chosen = {path.name for path in self.value} if self._listed == self._path else set()
        if self._token is None:
            self._undo_move = None
        self._load()
        self._wanted = chosen or self._wanted
        if self.tree is not None:
            self._fill_places()
            node = self._node_of(self._path)
            if node in self._loaded:
                self._read_node(node)

    def cancel(self) -> None:
        """Stop reading the folder."""
        if self._token is None:
            return
        self._token.cancel()
        self._token = None
        if self._undo_move is not None and self._root_folder and not within(self._path, self._root_folder):
            self._path, self._back, self._forward = self._undo_move
            self._undo_move = None
            self._load()
            return
        if self._listed != self._path:
            self._listed = self._path
        self.list.empty_text = "Reading was stopped"
        self.list.redraw()
        self._say("")

    # -- reading ------------------------------------------------------------------------------------------------

    def _load(self, file_too: bool = False) -> None:
        if self._token is not None:
            self._token.cancel()
        token = self._token = CancelToken()
        self._read_count = 0
        if self._listed != self._path:  # nothing of another folder may be opened or renamed as if it were here
            self._entries = []
            self._listed = self._path
            self.list.empty_text = "Reading..."
            self.list.show([])
        self._say("")
        self._show_path()
        self._buttons()
        path, root, post = self._path, self._root_folder, self._dispatcher

        def work() -> None:
            try:
                listing = read_folder(path, root, token, lambda count: post.post_latest((id(token), "count"), self._counted, token, count), file_too)
            except Cancelled:
                return
            except Exception as error:  # noqa: BLE001 - shown in the panel, never lost
                listing = _Listing(path, [], f"This folder cannot be read: {error}.")
            post.post(self._read_done, token, listing)

        threading.Thread(target=work, name="filebrowser", daemon=True).start()

    def _counted(self, token: CancelToken, count: int) -> None:
        if token is self._token and look.alive(self):
            self._read_count = count
            self._say("")

    def _read_done(self, token: CancelToken, listing: _Listing) -> None:
        if token is not self._token or not look.alive(self):
            return
        self._token = None
        if listing.refused:
            if self._undo_move is not None:
                self._path, self._back, self._forward = self._undo_move
                self._undo_move = None
                self._listed = ""
                self._load()
                self._notice = listing.problem  # said once the folder we stay in has been read
                return
        self._undo_move = None
        moved = listing.path != self._announced
        self._path = self._listed = listing.path
        self._announced = listing.path
        self._entries = listing.entries
        if listing.select:
            self._wanted = {listing.select}
        self.list.empty_text = "Nothing to show" if listing.problem else "This folder is empty"
        self._show_entries()
        self._show_path()
        self._buttons()
        self._say(listing.problem or self._notice)
        self._notice = ""
        self._mark_tree()
        if moved and self.on_navigate is not None:
            self.on_navigate(Path(self._path))

    def _show_entries(self) -> None:
        """Put the entries that pass the filters in the list, keeping the choice."""
        chosen = self._wanted or {path.name for path in self.value}
        self._wanted = set()
        patterns = [part if any(mark in part for mark in "*?[") else f"*{part}*" for part in re.split(r"[\s;]+", self._pattern) if part]
        shown = [entry for entry in self._entries
                 if (self._hidden or not entry.hidden) and (entry.folder or not patterns or _matches(entry.name, patterns))]
        before = self.list.value
        self.list._silent += 1
        try:
            self.list.show(shown)
            found = [index for index, entry in enumerate(shown) if entry.name in chosen]
            if found:
                self.list.value = found
                self.list.see(self.list.value[0])
        finally:
            self.list._silent -= 1
        if before or self.list.value:
            self._selection_changed()
        else:
            self._say(self.problem)

    def _filter_written(self) -> None:
        if len(self._entries) < MANY:
            self._filter_typed()
            return
        if self._filter_job is not None:
            look.cancel_later(self, self._filter_job)
        self._filter_job = look.later(self, self._filter_typed, FILTER_PAUSE)

    def _filter_typed(self) -> None:
        self._filter_job = None
        text = self.filter_field.value
        if text != self._pattern:
            self._pattern = text
            self._show_entries()

    def _selection_changed(self) -> None:
        self._say(self.problem)
        self._changed()

    def _say(self, problem: str) -> None:
        """The line under the panes: a problem, or how much there is."""
        self.problem = problem
        if self.loading:
            text = f"Reading... {self._read_count:,} items" if self._read_count else "Reading..."
        elif problem:
            text = problem
        else:
            shown, total = len(self.list.records), sum(self._hidden or not entry.hidden for entry in self._entries)
            text = f"{shown:,} item" + ("" if shown == 1 else "s")
            if shown != total:
                text = f"{shown:,} of {total:,} items"
            chosen = len(self.list.value)
            if chosen:
                text += f", {chosen:,} chosen"
        self.status.configure(text=printable(text))
        self._restyle()
        if self.loading:
            self.refresh_button.pack_forget()
            if not self.stop_button.winfo_manager():
                self.stop_button.pack(side="right", before=self.new_button)
        else:
            self.stop_button.pack_forget()
            if not self.refresh_button.winfo_manager():
                self.refresh_button.pack(side="right", before=self.new_button)

    def _buttons(self) -> None:
        on = self.enabled
        self.back_button.set_enabled(on and bool(self._back))
        self.forward_button.set_enabled(on and bool(self._forward))
        self.up_button.set_enabled(on and self._can_go_up())
        self.new_button.set_enabled(on and not self.loading)

    # -- the path -----------------------------------------------------------------------------------------------

    def _show_path(self) -> None:
        top = self._root_folder
        parts: list[tuple[str, str]] = []
        current = self._path
        while True:
            parent = os.path.dirname(current)
            if current == top or parent == current:
                parts.append((os.path.basename(current) or current, current))
                break
            parts.append((os.path.basename(current), current))
            current = parent
        parts.reverse()
        self._crumbs = [full for _label, full in parts]
        self.breadcrumb.path = [printable(label) for label, _full in parts]

    def _crumb_chosen(self, index: int, _labels: list[str]) -> None:
        if 0 <= index < len(self._crumbs):
            self.navigate(self._crumbs[index])

    def show_path_field(self) -> None:
        """Turn the links of the path into a field to type in."""
        if not self.enabled:
            return
        self.breadcrumb.pack_forget()
        self.path_field.pack(fill="x")
        self.path_field.delete(0, "end")
        self.path_field.insert(0, printable(self._path))
        self.path_field.select_range(0, "end")
        self.path_field.focus_set()

    def _path_entered(self) -> str:
        text = self.path_field.get()
        self._path_left(True)
        if text and text != printable(self._path):
            self.navigate(text)
        return "break"

    def _path_left(self, focus_list: bool) -> str:
        if self.path_field.winfo_manager():
            self.path_field.pack_forget()
            self.breadcrumb.pack(fill="x")
            if focus_list:
                self.list.focus_set()
        return "break"

    # -- opening, renaming, making, deleting ---------------------------------------------------------------------

    def _activate(self, index: int) -> None:
        if not self.enabled:
            return
        record = self.list.records[index]
        full = os.path.join(self._listed, record.name)
        if record.kind == "folder":
            self.navigate(full)
        elif record.kind != "file":
            what = {"broken": "leads nowhere", "loop": "goes round in a circle", "special": "is not an ordinary file"}
            self._say(f'"{record.name}" {what.get(record.kind, "cannot be opened")}.')
        elif self._root_folder and not within(full, self._root_folder):
            self._say(f'"{record.name}" leads outside the folder you may browse.')
        elif self.on_open is not None:
            self.on_open(Path(full))

    def _rename(self, index: int, name: str) -> bool | str:
        record = self.list.records[index]
        folder = self._listed
        source = os.path.join(folder, record.name)
        problem = name_problem(name, folder)
        if problem:
            return problem
        if printable(record.name) != record.name and ("?" in name or "\ufffd" in name):  # what is shown for the bytes
            return "The old name is not valid text. Type a name without the ? signs that stand for its bytes."
        target = os.path.join(folder, name)
        if self._root_folder and not within(folder, self._root_folder):
            return "This is outside the folder you may browse."
        try:
            if record.name != name and record.name.casefold() == name.casefold() and self._same_file(folder, source, target, name):
                os.rename(source, target)  # only the case changes, on a disk that does not tell them apart
            else:
                rename_new(source, target)
        except FileExistsError:
            return f'"{printable(name)}" already exists.'
        except FileNotFoundError:
            return f'"{printable(record.name)}" no longer exists.'
        except OSError as error:
            return f"Not renamed: {error.strerror or error}."
        record.name = name
        record.hidden = record.hidden or name.startswith(".")
        record.describe()
        item = self.list._items[index]
        item.values, item.icon = record.item["values"], record.item["icon"]
        node = self._node_of(folder)
        if node in self._loaded:
            self._read_node(node)
        if self.on_rename is not None:
            self.on_rename(Path(source), Path(target))
        return True

    @staticmethod
    def _same_file(folder: str, source: str, target: str, name: str) -> bool:
        try:
            return name not in os.listdir(folder) and os.path.samestat(os.lstat(source), os.lstat(target))
        except OSError:
            return False

    def begin_rename(self) -> bool:
        """Start to rename the chosen item in place."""
        cursor = self.list.cursor
        return self.enabled and cursor >= 0 and cursor in self.list.value and self.list.begin_rename(cursor)

    def new_folder(self) -> None:
        """Make a folder here and start to rename it."""
        if not self.enabled or self.loading:
            return
        number = 1
        while True:
            name = "New folder" if number == 1 else f"New folder {number}"
            full = os.path.join(self._listed, name)
            try:
                if self._root_folder and not within(self._listed, self._root_folder):
                    self._say("This is outside the folder you may browse.")
                    return
                os.mkdir(full)
                break
            except FileExistsError:
                number += 1
            except OSError as error:
                self._say(f"The folder was not made: {error.strerror or error}.")
                return
        self.list.end_rename(False)
        self._entries.append(_Entry(name, "folder", False, None, time.time(), False))
        self._wanted = {name}
        self._show_entries()
        node = self._node_of(self._listed)
        if node in self._loaded:
            self._read_node(node)
        if self.list.value:
            self.list.begin_rename(self.list.value[0])

    def request_delete(self) -> None:
        """Ask the program to delete what is chosen. The widget deletes nothing."""
        chosen = self.value
        if self.enabled and chosen and self.on_delete is not None:
            self.on_delete(chosen)

    # -- the context menu ----------------------------------------------------------------------------------------

    def _right_click(self, event: tk.Event) -> str:
        if not self.enabled:
            return "break"
        self.list.focus_set()
        index = self.list.index_at(event.x, event.y)
        if index is None:
            self.list.clear_selection()
        elif index not in self.list.value:
            self.list.select(index)
        self._popup(event.x_root, event.y_root)
        return "break"

    def _menu_at_cursor(self) -> None:
        canvas, cursor = self.list.canvas, self.list.cursor
        x, y = self.list.label_box(cursor)[::3] if cursor >= 0 and cursor in self.list.value else (0, 0)
        self._popup(canvas.winfo_rootx() + x, canvas.winfo_rooty() + y)

    def make_menu(self) -> tk.Menu:
        """The context menu for what is chosen now."""
        if self.menu is not None:
            self.menu.destroy()
        menu = self.menu = tk.Menu(self, tearoff=0)
        chosen = self.list.value
        if chosen:
            cursor = self.list.cursor if self.list.cursor in chosen else chosen[0]
            menu.add_command(label="Open", command=lambda: self._activate(cursor))
            menu.add_command(label="Rename", command=self.begin_rename, state="normal" if len(chosen) == 1 else "disabled")
            if self.on_delete is not None:
                menu.add_command(label="Delete", command=self.request_delete)
            menu.add_separator()
        menu.add_command(label="New folder", command=self.new_folder, state="disabled" if self.loading else "normal")
        menu.add_command(label="Refresh", command=self.refresh)
        menu.add_command(label="Hide hidden files" if self._hidden else "Show hidden files", command=self._toggle_hidden)
        return menu

    def _popup(self, x: int, y: int) -> None:
        menu = self.make_menu()
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    # -- the buttons and keys ------------------------------------------------------------------------------------

    def _tiles_pressed(self) -> None:
        self.view = "large" if self.tiles_button.value else "details"

    def _hidden_pressed(self) -> None:
        self.hidden = self.hidden_button.value

    def _toggle_hidden(self) -> None:
        self.hidden = not self._hidden

    def _escape(self) -> None:
        if self.loading:
            self.cancel()
        else:
            self.list.clear_selection()

    # -- the tree -------------------------------------------------------------------------------------------------

    def _new_node(self, parent: str, label: str, path: str, deeper: bool = True) -> str:
        assert self.tree is not None
        self._node_number += 1
        node = f"f{self._node_number}"
        self.tree.add(parent, printable(label), iid=node)
        self._nodes[node] = path
        if deeper:
            self.tree.add(node, "Reading...", iid=f"{node}:more")
        return node

    def _fill_places(self) -> None:
        assert self.tree is not None
        if self._root_folder:
            wanted = [(os.path.basename(self._root_folder) or self._root_folder, self._root_folder)]
        else:
            wanted = places()
        tops = {self._nodes[node]: node for node in self.tree.child_ids()}
        for path, node in tops.items():
            if path not in [each for _label, each in wanted]:
                self._forget(node)
                self.tree.delete(node)
        for label, path in wanted:
            if path not in tops:
                self._new_node("", label, path)

    def _forget(self, node: str) -> None:
        """Drop what is kept about a node and everything under it."""
        assert self.tree is not None
        for each in [node, *self.tree._walk(node)]:
            self._nodes.pop(each, None)
            self._loaded.discard(each)
            token = self._tree_tokens.pop(each, None)
            if token is not None:
                token.cancel()

    def _node_of(self, path: str) -> str:
        return next((node for node, each in self._nodes.items() if each == path), "")

    def _tree_opened(self, _event: tk.Event) -> None:
        assert self.tree is not None
        node = str(self.tree.tree.focus())
        if node in self._nodes and node not in self._loaded and node not in self._tree_tokens:
            self._read_node(node)

    def _read_node(self, node: str) -> None:
        if node in self._tree_tokens:
            self._tree_tokens[node].cancel()
        token = self._tree_tokens[node] = CancelToken()
        path, root, hidden, post = self._nodes[node], self._root_folder, self._hidden, self._dispatcher

        def work() -> None:
            try:
                found, problem = subfolders(path, root, token, hidden)
            except Cancelled:
                return
            except Exception as error:  # noqa: BLE001 - shown in the panel, never lost
                found, problem = [], f"This folder cannot be read: {error}."
            post.post(self._node_read, node, token, found, problem)

        threading.Thread(target=work, name="filebrowser-tree", daemon=True).start()

    def _node_read(self, node: str, token: CancelToken, found: list[tuple[str, str, bool]], problem: str) -> None:
        if not look.alive(self) or self.tree is None or self._tree_tokens.get(node) is not token:
            return
        del self._tree_tokens[node]
        self._loaded.add(node)
        kept = {self._nodes.get(child, ""): child for child in self.tree.child_ids(node) if child in self._nodes}
        for child in self.tree.child_ids(node):
            if child not in self._nodes:
                self.tree.delete(child)
        wanted = found[:TREE_LIMIT]
        paths = {path for _name, path, _deeper in wanted}
        for path, child in kept.items():
            if path not in paths:
                self._forget(child)
                self.tree.delete(child)
        for place, (name, path, deeper) in enumerate(wanted):
            if path not in kept:
                child = self._new_node(node, name, path, deeper)
                self.tree.tree.move(child, node, place)
        if len(found) > TREE_LIMIT:
            self.tree.add(node, f"{len(found) - TREE_LIMIT:,} more folders: see the list", iid=f"{node}:rest")
        if problem:
            self._say(problem)
        self._mark_tree()

    def _tree_chosen(self, chosen: list[str]) -> None:
        if not self.enabled or not chosen:
            return
        path = self._nodes.get(chosen[0])
        if path is not None and path != self._path:
            self.navigate(path)

    def _mark_tree(self) -> None:
        if self.tree is None:
            return
        node = self._node_of(self._path)
        view = self.tree.tree
        if node:
            if list(view.selection()) != [node]:
                self.tree.select(node)
        elif view.selection():
            view.selection_remove(*view.selection())

    # -- state and end ---------------------------------------------------------------------------------------------

    def _apply_enabled(self) -> None:
        if not hasattr(self, "list"):
            return
        on = self.enabled
        if not on:
            self._path_left(False)
        for widget in (self.refresh_button, self.stop_button, self.tiles_button, self.hidden_button, self.path_button, self.breadcrumb):
            widget.set_enabled(on)
        self.filter_field.configure(state="normal" if on else "disabled")
        self.list.set_enabled(on)
        if self.tree is not None:
            self.tree.set_enabled(on)
        self._buttons()

    def focus_set(self) -> None:
        self.list.focus_set()

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        if self._token is not None:
            self._token.cancel()
            self._token = None
        for token in self._tree_tokens.values():
            token.cancel()
        self._tree_tokens.clear()


__all__ = ["FileBrowser", "VIEWS", "places", "printable", "rename_new", "size_text", "within"]
