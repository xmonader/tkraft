"""DragSource and DropTarget: drag text and items between the widgets of one program, and drop files from the desktop.

    self.source.dragged = self.on_drag              # (source, event)   optional: set source.data to send something else
    self.target.dropped = self.on_drop              # (target, data, kind)   kind is "text" or "files"

Inside the program it always works, with the mouse: press on the source widget, move more than a few pixels, and a
small label with the text follows the pointer; releasing over a target that accepts the kind calls ``dropped``.
What is sent is ``source.data`` when your code set it in ``dragged``, otherwise what the widget has selected
(a Listbox's or Treeview's selected rows as lines, an Entry's or Text's selection, a Label's or Button's text).

Files from the desktop (a file manager) need the optional Tcl package ``tkdnd``. ``os_drop_available`` says
whether it was found; when it was not, a target still offers ``browse()`` (a file dialog) and ``paste_files()``
(file names copied to the clipboard), and both end in the same ``dropped(target, paths, "files")``. Dropping from
the desktop needs a display with a drag source, so it was not run under the test display; the code that reads
what the desktop sends (names with spaces, ``file://`` addresses, percent escapes) is tested.
"""

from __future__ import annotations

import os
import sys
import tkinter as tk
from collections.abc import Callable
from tkinter import filedialog
from typing import Any
from urllib.parse import unquote, urlsplit

THRESHOLD = 6
KINDS = ("text", "files", "any")
MAX_FILES = 1000


def parse_drop_files(data: str, tk_split: Callable[[str], tuple[str, ...]] | None = None) -> list[str]:
    """File names from what a desktop sends: a Tcl list (names with spaces in braces) or lines, plain or ``file://``."""
    items: list[str] = []
    pieces = list(tk_split(data)) if tk_split is not None else data.splitlines()
    for piece in pieces:
        for line in piece.splitlines() or [""]:
            line = line.strip().strip("\x00")
            if not line or line.startswith("#"):
                continue
            if line.lower().startswith("file:"):
                try:
                    parts = urlsplit(line)
                except ValueError:
                    continue  # not an address at all
                if parts.netloc not in ("", "localhost"):
                    continue  # a file on another computer
                line = unquote(parts.path)
                if os.name == "nt" and len(line) > 2 and line[0] == "/" and line[2] == ":":
                    line = line[1:]
            items.append(line)
    return items[:MAX_FILES]


def _selected_text(widget: tk.Misc) -> str:
    try:
        if isinstance(widget, tk.Listbox):
            return "\n".join(str(widget.get(i)) for i in widget.curselection())
        if hasattr(widget, "selection") and hasattr(widget, "item") and hasattr(widget, "get_children"):
            rows = []
            for iid in widget.selection():
                values = widget.item(iid, "values")
                rows.append("\t".join(str(v) for v in values) if values else str(widget.item(iid, "text")))
            return "\n".join(rows)
        if isinstance(widget, tk.Text):
            return widget.get("sel.first", "sel.last") if widget.tag_ranges("sel") else ""
        if hasattr(widget, "selection_present") and widget.selection_present():
            return widget.selection_get()
        for option in ("text",):
            if option in widget.keys():
                return str(widget.cget(option))
    except tk.TclError:
        pass
    return ""


class DragSource:
    dragged: Callable[..., Any] | None = None    # (source, event)  before the drag starts; set ``source.data`` or ``source.cancel()``
    dropped_on: Callable[..., Any] | None = None  # (source, target, data)  after a drop was accepted
    cancelled: Callable[..., Any] | None = None   # (source)  released over nothing that accepts it

    def __init__(self, master: tk.Misc, name: str = "", source: Any = "", kind: str = "text") -> None:
        if kind not in KINDS:
            raise ValueError(f"DragSource kind must be one of {', '.join(KINDS)}: {kind!r}")
        self.master, self.name, self.kind = master, name, kind
        self.window = master.winfo_toplevel()
        self.data: str | list[str] | None = None
        self._source: Any = None
        self._press: tuple[int, int] | None = None
        self._ghost: tk.Toplevel | None = None
        self._cancel = False
        self._cursor = ""
        self._over: DropTarget | None = None
        self._bound: list[tuple[str, str]] = []
        if source and not isinstance(source, str):
            self.source = source

    @property
    def source(self) -> Any:
        return self._source

    @source.setter
    def source(self, widget: Any) -> None:
        if self._source is not None:
            for sequence, funcid in self._bound:
                try:
                    self._source.unbind(sequence, funcid)
                except tk.TclError:
                    pass
            self._bound = []
        self._source = None if isinstance(widget, str) or widget is None else widget
        if self._source is not None:
            for sequence, handler in (("<ButtonPress-1>", self._on_press), ("<B1-Motion>", self._on_motion), ("<ButtonRelease-1>", self._on_release)):
                self._bound.append((sequence, self._source.bind(sequence, handler, add="+")))

    def cancel(self) -> None:
        """Stop the drag that is starting (call it from ``dragged``)."""
        self._cancel = True

    # -- the mouse ----------------------------------------------------------------------------------

    def _on_press(self, event: Any) -> None:
        self._press = (event.x_root, event.y_root)
        self._cancel = False
        self.data = None

    def _on_motion(self, event: Any) -> None:
        if self._press is None:
            return
        if self._ghost is None:
            if abs(event.x_root - self._press[0]) + abs(event.y_root - self._press[1]) < THRESHOLD:
                return
            self._begin(event)
            if self._ghost is None:
                self._press = None
                return
        self._ghost.geometry(f"+{event.x_root + 12}+{event.y_root + 14}")
        target = DropTarget.find(self._source, event.x_root, event.y_root, self.kind, self._payload_kind())
        if target is not self._over:
            if self._over is not None:
                self._over._leave()
            self._over = target
            if target is not None:
                target._enter()

    def _begin(self, event: Any) -> None:
        self._fire(self.dragged, event)
        if self._cancel:
            return
        data = self.data if self.data is not None else _selected_text(self._source)
        if isinstance(data, list):
            text = "\n".join(map(str, data))
        else:
            text = str(data)
        if not text:
            return
        self.data = data
        ghost = tk.Toplevel(self._source)
        ghost.overrideredirect(True)
        try:
            ghost.attributes("-topmost", True)
        except tk.TclError:
            pass
        label = tk.Label(ghost, text=text if len(text) < 60 else text[:57] + "...", relief="solid", borderwidth=1, padx=6, pady=2,
                         background="#ffffe0", foreground="#000000")
        label.pack()
        self._ghost = ghost
        try:
            self._cursor = str(self._source.cget("cursor"))
            self._source.configure(cursor="hand2")
        except tk.TclError:
            pass

    def _payload_kind(self) -> str:
        return "files" if isinstance(self.data, list) else "text"

    def _on_release(self, event: Any) -> None:
        ghost, self._ghost, self._press = self._ghost, None, None
        over, self._over = self._over, None
        if ghost is None:
            return
        try:
            ghost.destroy()
        except tk.TclError:
            pass
        try:
            self._source.configure(cursor=self._cursor)
        except tk.TclError:
            pass
        if over is not None:
            over._leave()
        target = DropTarget.find(self._source, event.x_root, event.y_root, self.kind, self._payload_kind())
        data = self.data
        self.data = None
        if target is None or data is None:
            self._fire(self.cancelled)
            return
        kind = "files" if isinstance(data, list) else "text"
        target._receive(data, kind)
        self._fire(self.dropped_on, target, data)

    def _fire(self, handler: Callable[..., Any] | None, *args: Any) -> None:
        if handler is None:
            return
        try:
            handler(self, *args)
        except Exception:  # noqa: BLE001
            self.window.report_callback_exception(*sys.exc_info())


class DropTarget:
    dropped: Callable[..., Any] | None = None    # (target, data, kind)
    entered: Callable[..., Any] | None = None    # (target)  something droppable is over it
    left: Callable[..., Any] | None = None       # (target)

    _registry: dict[Any, list[DropTarget]] = {}

    def __init__(self, master: tk.Misc, name: str = "", attach_to: Any = "", accepts: str = "any", highlight: bool = True,
                 os_drop: bool = True) -> None:
        if accepts not in KINDS:
            raise ValueError(f"DropTarget accepts must be one of {', '.join(KINDS)}: {accepts!r}")
        self.master, self.name, self.accepts, self.highlight, self.os_drop = master, name, accepts, bool(highlight), bool(os_drop)
        self.window = master.winfo_toplevel()
        self._target: Any = None
        self._saved: dict[str, Any] = {}
        self.os_drop_available = False
        if attach_to and not isinstance(attach_to, str):
            self.attach_to = attach_to

    @property
    def attach_to(self) -> Any:
        return self._target

    @attach_to.setter
    def attach_to(self, widget: Any) -> None:
        if self._target is not None and self in self._registry.get(self._target, []):
            self._registry[self._target].remove(self)
        self._target = None if isinstance(widget, str) or widget is None else widget
        if self._target is None:
            return
        self._registry.setdefault(self._target, []).append(self)
        self._target.bind("<Destroy>", lambda e, w=self._target: self._registry.pop(w, None) if e.widget is w else None, add="+")
        if self.os_drop and self.accepts in ("files", "any"):
            self.os_drop_available = self._register_os()

    # -- finding the target under the pointer -----------------------------------------------------------------

    @classmethod
    def find(cls, origin: tk.Misc, x: int, y: int, source_kind: str, payload_kind: str) -> DropTarget | None:
        try:
            widget = origin.winfo_containing(x, y)
        except (KeyError, tk.TclError):
            return None
        while widget is not None:
            for candidate in cls._registry.get(widget, []):
                if candidate._wants(source_kind, payload_kind):
                    return candidate
            widget = getattr(widget, "master", None)
        return None

    def _wants(self, source_kind: str, payload_kind: str) -> bool:
        return self.accepts in ("any", payload_kind) and source_kind in ("any", payload_kind)

    # -- feedback and delivery -----------------------------------------------------------------------------------

    def _enter(self) -> None:
        widget = self._target
        if self.highlight and widget is not None and not self._saved:
            for option, value in (("highlightthickness", 2), ("highlightbackground", "#3c78c8"), ("highlightcolor", "#3c78c8")):
                try:
                    self._saved[option] = widget.cget(option)
                    widget.configure(**{option: value})
                except tk.TclError:
                    pass
        self._fire(self.entered)

    def _leave(self) -> None:
        widget = self._target
        for option, value in self._saved.items():
            try:
                widget.configure(**{option: value})
            except tk.TclError:
                pass
        self._saved = {}
        self._fire(self.left)

    def _receive(self, data: Any, kind: str) -> None:
        self._fire(self.dropped, data, kind)

    def _fire(self, handler: Callable[..., Any] | None, *args: Any) -> None:
        if handler is None:
            return
        try:
            handler(self, *args)
        except Exception:  # noqa: BLE001
            self.window.report_callback_exception(*sys.exc_info())

    # -- files from the desktop ------------------------------------------------------------------------------------

    def _register_os(self) -> bool:
        """Offer the widget to the desktop through tkdnd when that package is installed."""
        widget = self._target
        try:
            widget.tk.call("package", "require", "tkdnd")
            widget.tk.call("tkdnd::drop_target", "register", widget._w, "DND_Files")
            command = widget.register(self._os_dropped)
            widget.tk.call("bind", widget._w, "<<Drop:DND_Files>>", f"{command} %D")
        except tk.TclError:
            return False
        return True

    def _os_dropped(self, data: str) -> str:
        paths = parse_drop_files(data, self._target.tk.splitlist)
        if paths:
            self._receive(paths, "files")
        return "copy"

    def browse(self, title: str = "Choose files") -> list[str]:
        """The fallback for a desktop drop: a file dialog whose choice arrives as ``dropped(target, paths, "files")``."""
        chosen = filedialog.askopenfilenames(parent=self.window, title=title)
        paths = [str(path) for path in chosen][:MAX_FILES]
        if paths:
            self._receive(paths, "files")
        return paths

    def paste_files(self) -> list[str]:
        """The fallback for a desktop drop: file names (or ``file://`` addresses) on the clipboard."""
        try:
            data = self.window.clipboard_get()
        except tk.TclError:
            return []
        paths = [p for p in parse_drop_files(data) if os.path.exists(p)]
        if paths:
            self._receive(paths, "files")
        return paths


__all__ = ["DragSource", "DropTarget", "parse_drop_files"]
