"""ContextHelp: F1 opens the help of the focused control, and a "What's This?" mode explains a clicked one.

    self.help.mark(self.entry1, topic="customer-name", text="The name as printed on the invoice.")
    self.help.help_requested = self.on_help          # (help, widget, topic)   handle it yourself, or leave it unset
    self.help.help_for(self.entry1)                   # the same as pressing F1 there
    self.help.start_whats_this()                      # Shift+F1: the next click shows the widget's text

F1 looks at the focused widget, then its parents, for the nearest one that has a topic. With a
``help_requested`` handler the handler decides what happens. Without one the topic names a file in
``folder``: ``<topic>.html`` is opened in the browser, ``<topic>.md`` in a window of its own. A topic is a
plain name (letters, digits, ``_``, ``-``, ``.``; never a path), the file must be inside ``folder``, and a
missing file is reported as a message, not a crash. The "What's This?" mode swallows the next click, shows
that widget's ``text`` in a small box and ends; Escape or a click on a widget without help ends it too.
"""

from __future__ import annotations

import os
import re
import sys
import tkinter as tk
import webbrowser
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk
from typing import Any
from urllib.parse import unquote

from . import markdown
from . import theme as theme_api

TOPIC = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
FORMATS = ("html", "md")
TAG = "TkradWhatsThis"
MAX_FILE = 5_000_000


class HelpError(ValueError):
    """The topic cannot be shown; the message says why."""


class ContextHelp:
    help_requested: Callable[..., Any] | None = None    # (help, widget, topic)
    whats_this: Callable[..., Any] | None = None        # (help, widget, text)   instead of the small box
    failed: Callable[..., Any] | None = None            # (help, message)

    def __init__(self, master: tk.Misc, name: str = "", folder: str = "help", format: str = "html", bind_keys: bool = True,
                 base_dir: str = "") -> None:
        if format not in FORMATS:
            raise ValueError(f"ContextHelp format must be one of {', '.join(FORMATS)}: {format!r}")
        self.master, self.name = master, name
        self.window = master.winfo_toplevel()
        self.folder, self.format, self.base_dir = str(folder), format, str(base_dir)
        self.opener: Callable[[str], Any] = webbrowser.open  # replaceable (the tests do)
        self.status = ""
        self.marks: dict[tk.Misc, tuple[str, str]] = {}
        self._mode = False
        self._tagged: list[tk.Misc] = []
        self._popup: tk.Toplevel | None = None
        self._popup_job: str | None = None
        self._viewers: list[tk.Toplevel] = []
        if bind_keys:
            self.window.bind("<F1>", self._f1, add="+")
            self.window.bind("<Shift-F1>", self._shift_f1, add="+")
        self.window.bind("<Destroy>", self._gone, add="+")

    # -- what has help -----------------------------------------------------------------------------

    def mark(self, widget: tk.Misc, topic: str = "", text: str = "") -> None:
        """Give a widget a topic (a help file) and/or a short text for the "What's This?" box."""
        if topic and not TOPIC.fullmatch(topic):
            raise HelpError(f"A help topic is a plain name of letters, digits, _ - and .: {topic!r}")
        self.marks[widget] = (topic, text)

    def _nearest(self, widget: tk.Misc | None) -> tk.Misc | None:
        while widget is not None:
            if widget in self.marks:
                return widget
            widget = getattr(widget, "master", None)
        return None

    # -- F1 -----------------------------------------------------------------------------------------

    def _f1(self, _event: Any = None) -> str:
        self.help_for(self._focused())
        return "break"

    def _shift_f1(self, _event: Any = None) -> str:
        self.start_whats_this()
        return "break"

    def _focused(self) -> tk.Misc | None:
        try:
            return self.window.focus_get()
        except (KeyError, tk.TclError):  # a popdown or a window of another application has the focus
            return None

    def help_for(self, widget: tk.Misc | None) -> bool:
        """Show the help of the widget (or of its nearest parent that has some); False when there is none."""
        found = self._nearest(widget)
        if found is None or not self.marks[found][0]:
            self._say("There is no help for this part of the window.")
            return False
        topic = self.marks[found][0]
        if self.help_requested is not None:
            self._fire(self.help_requested, found, topic)
            return True
        try:
            self.show_topic(topic)
        except HelpError as error:
            self._say(str(error))
            return False
        return True

    def show_topic(self, topic: str) -> str:
        """Open the file of a topic; the path that was opened. HelpError when it cannot."""
        if not TOPIC.fullmatch(topic or ""):
            raise HelpError(f"Not a help topic name: {topic!r}")
        root = Path(self.folder if os.path.isabs(self.folder) or not self.base_dir else os.path.join(self.base_dir, self.folder))
        try:
            root = root.resolve(strict=True)
            path = (root / f"{topic}.{self.format}").resolve(strict=True)
        except OSError:
            raise HelpError(f"There is no help page named {topic!r} in {self.folder!r}.") from None
        if root not in path.parents or not path.is_file():
            raise HelpError(f"There is no help page named {topic!r} in {self.folder!r}.")
        if path.stat().st_size > MAX_FILE:
            raise HelpError(f"The help page {topic!r} is too large to show.")
        if self.format == "html":
            self.opener(path.as_uri())
        else:
            self._show_markdown(path, topic)
        return str(path)

    def _show_markdown(self, path: Path, topic: str) -> None:
        text = path.read_text(encoding="utf-8", errors="replace")
        window = tk.Toplevel(self.window)
        window.title(topic.replace("-", " ").replace("_", " ").capitalize())
        theme = theme_api.get(self.window) if theme_api is not None else None
        px = theme.px if theme is not None else (lambda value: value)
        window.geometry(f"{px(560)}x{px(420)}")
        if theme is not None:
            theme.bind(window, background="window")
        view = markdown.MarkdownView(
            window, text=text, base_dir=str(path.parent),
            on_link=lambda url, base=path.parent: self._follow_link(url, base),
        )
        scroll = ttk.Scrollbar(window, command=view.yview)
        view.configure(yscrollcommand=scroll.set, state="disabled")
        scroll.pack(side="right", fill="y")
        view.pack(side="left", fill="both", expand=True)
        window.bind("<Escape>", lambda _e: window.destroy())
        self._viewers = [v for v in self._viewers if v.winfo_exists()] + [window]

    def _help_root(self) -> Path:
        root = Path(self.folder if os.path.isabs(self.folder) or not self.base_dir else os.path.join(self.base_dir, self.folder))
        return root.resolve()

    def _follow_link(self, url: str, base: Path) -> None:
        raw = str(url).strip()
        address, hash_mark, section = raw.partition("#")
        scheme = address.split(":", 1)[0].lower() if ":" in address else ""
        if scheme in {"http", "https", "mailto"}:
            self.opener(raw)
            return
        if scheme or address.startswith("//"):
            return
        path = unquote(address.partition("?")[0])
        if not path or "\x00" in path:
            return
        try:
            root = self._help_root()
            target = (base / path).resolve()  # after unquoting, so an escaped ".." is checked too
            target.relative_to(root)
        except (OSError, ValueError):
            return
        if target.suffix.lower() == ".md" and target.is_file():
            if target.stat().st_size > MAX_FILE:
                self._say(f"The help page {target.name!r} is too large to show.")
                return
            self._show_markdown(target, target.stem)
            return
        if target.is_file() and target.suffix.lower() in {".html", ".htm"}:
            self.opener(target.as_uri() + hash_mark + section)

    # -- "What's This?" ---------------------------------------------------------------------------------

    @property
    def whats_this_active(self) -> bool:
        return self._mode

    def start_whats_this(self) -> None:
        """The next click shows the help text of the widget under the pointer instead of using it."""
        if self._mode:
            return
        self._mode = True
        self.hide_popup()
        everything = self._walk(self.window)
        for widget in everything:
            widget.bindtags((TAG,) + tuple(widget.bindtags()))
            self._tagged.append(widget)
        self.window.bind_class(TAG, "<ButtonPress>", self._click)
        self.window.bind_class(TAG, "<Key-Escape>", self._escape)
        for widget in everything:
            self._remember_cursor(widget)

    def _walk(self, widget: tk.Misc) -> list[tk.Misc]:
        found = [widget]
        for child in widget.winfo_children():
            if not isinstance(child, tk.Toplevel):
                found += self._walk(child)
        return found

    _cursors: dict[tk.Misc, str]

    def _remember_cursor(self, widget: tk.Misc) -> None:
        if not hasattr(self, "_cursors"):
            self._cursors = {}
        try:
            self._cursors[widget] = str(widget.cget("cursor"))
            widget.configure(cursor="question_arrow")
        except tk.TclError:
            pass

    def end_whats_this(self) -> None:
        if not self._mode:
            return
        self._mode = False
        for widget in self._tagged:
            try:
                widget.bindtags(tuple(tag for tag in widget.bindtags() if tag != TAG))
            except tk.TclError:
                pass  # the widget was destroyed while the mode was on
        self._tagged = []
        for widget, cursor in getattr(self, "_cursors", {}).items():
            try:
                widget.configure(cursor=cursor)
            except tk.TclError:
                pass
        self._cursors = {}

    def _escape(self, _event: Any) -> str:
        self.end_whats_this()
        return "break"

    def _click(self, event: Any) -> str:
        self.end_whats_this()
        try:
            under = self.window.winfo_containing(event.x_root, event.y_root) or event.widget
        except (KeyError, tk.TclError):
            under = event.widget
        found = self._nearest(under)
        if found is not None:
            topic, text = self.marks[found]
            if self.whats_this is not None:
                self._fire(self.whats_this, found, text)
            elif text:
                self.show_popup(found, text, event.x_root, event.y_root)
            elif topic:
                self.help_for(found)
        return "break"

    def show_popup(self, widget: tk.Misc, text: str, x: int, y: int) -> None:
        """The small box with a widget's help text, near the pointer; any key or click closes it."""
        self.hide_popup()
        theme = theme_api.get(self.window) if theme_api is not None else None
        px = theme.px if theme is not None else (lambda value: value)
        box = tk.Toplevel(self.window)
        box.withdraw()
        box.overrideredirect(True)
        background = theme.colour("surface_alt") if theme is not None else "#ffffe0"
        foreground = theme.colour("text") if theme is not None else "#000000"
        border = theme.colour("border") if theme is not None else "#888888"
        box.configure(background=border)
        label = tk.Label(box, text=text, justify="left", wraplength=px(300), background=background, foreground=foreground,
                         padx=px(10), pady=px(8), borderwidth=0)
        label.pack(padx=1, pady=1)
        box.update_idletasks()
        x = max(0, min(x + px(12), box.winfo_screenwidth() - box.winfo_reqwidth()))
        y = max(0, min(y + px(16), box.winfo_screenheight() - box.winfo_reqheight()))
        box.geometry(f"+{x}+{y}")
        box.deiconify()
        self._popup = box
        for sequence in ("<ButtonPress>", "<Key>"):
            box.bind(sequence, lambda _e: self.hide_popup())
        self._popup_job = self.window._root().after(10000, self.hide_popup)

    def hide_popup(self) -> None:
        job, self._popup_job = self._popup_job, None
        if job is not None:
            try:
                self.window._root().after_cancel(job)
            except tk.TclError:
                pass  # the application is going away
        box, self._popup = self._popup, None
        if box is not None:
            try:
                box.destroy()
            except tk.TclError:
                pass

    # -- helpers --------------------------------------------------------------------------------------

    def _say(self, message: str) -> None:
        self.status = message
        if self.failed is not None:
            self._fire(self.failed, message)

    def _fire(self, handler: Callable[..., Any], *args: Any) -> None:
        try:
            handler(self, *args)
        except Exception:  # noqa: BLE001
            self.window.report_callback_exception(*sys.exc_info())

    def _gone(self, event: Any) -> None:
        if event.widget is self.window:
            self._mode = False
            self.hide_popup()
            self.marks.clear()


__all__ = ["ContextHelp", "HelpError", "TOPIC"]
