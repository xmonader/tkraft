"""One error path for a Tk application: stderr, a rotating log file and a readable dialog.

    reporter = errors.install(root, "My App")        # once; a second call returns the first
    reporter.handler = lambda error, details: False        # True means "handled, show no dialog"

It takes over three places where Python would only print a traceback: exceptions in Tk callbacks
(``root.report_callback_exception``, which also receives the errors of background tasks, async
handlers and timers), exceptions that end a plain ``threading.Thread`` (``threading.excepthook``,
handed to the Tk thread first), and its own ``handle`` method. A standard traceback is still
printed to stderr, so the IDE's clickable ``File "x.py", line N`` links keep working.

The log is ``errors.log`` in the platform's log folder (``%LOCALAPPDATA%\\<app>\\Logs``,
``~/Library/Logs/<app>`` or ``$XDG_STATE_HOME/<app>``) and rotates at ``max_kb`` with ``backups``
old files. The dialog shows the message, the log location and, on request, the traceback with a
Copy button. Only one dialog is open at a time: errors that arrive while it is open are counted in
it, and an error that repeats within ``REPEAT_SECONDS`` of its last occurrence (a timer or a paint
handler that fails every tick) shows no dialog and logs one short line instead. Failures inside
the reporting itself go to stderr and the log and never start another report. Standard library only.
"""

from __future__ import annotations

import atexit
import logging
import logging.handlers
import os
import platform
import re
import sys
import threading
import time
import tkinter as tk
import traceback
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk
from types import TracebackType
from typing import Any

from . import look as look
from . import overlay as overlay
from . import theme as theme_api
from .thread import Dispatcher

REPEAT_SECONDS = 30.0
LOG_NAME = "errors.log"
Handler = Callable[[BaseException, str], Any]


def log_path(app_name: str) -> Path:
    """Where the error log of an application lives on this platform."""
    name = re.sub(r'[\\/:*?"<>|\s]+', "_", app_name.strip()) if re.search(r"[\\/:*?\"<>|]", app_name) else app_name.strip()
    name = name or "app"
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / name / "Logs" / LOG_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / name / LOG_NAME
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / name / LOG_NAME


def summary_of(error: BaseException) -> str:
    """The one line a person reads first: ``ValueError: message``."""
    text = str(error).strip().splitlines()
    line = f"{type(error).__name__}: {text[0]}" if text else type(error).__name__
    return line if len(line) <= 300 else line[:297] + "..."


def _to_stderr(text: str) -> None:
    """Write to stderr if there is one that works: a windowed program has none, and a closed terminal
    makes every write fail. The log and the dialog must still be reached."""
    try:
        if sys.stderr is not None:
            sys.stderr.write(text)
            sys.stderr.flush()
    except (OSError, ValueError):
        pass


def _signature(kind: type, trace: TracebackType | None) -> tuple:
    """What makes two errors 'the same': the type and the innermost place it was raised."""
    place = ("", 0)
    for frame, line in traceback.walk_tb(trace):
        place = (frame.f_code.co_filename, line)
    return (kind, *place)


class ErrorDialog(tk.Toplevel):
    """The window an error is shown in: message, log location, Details and Copy."""

    def __init__(
        self,
        reporter: ErrorReporter,
        summary: str,
        details: str,
        repeats: int = 0,
    ) -> None:
        super().__init__(reporter.root)
        self.reporter = reporter
        self.report_text = reporter.report_text(details)
        self.title(reporter.app_name)
        if reporter.root.winfo_viewable():
            self.transient(reporter.root)
        self.resizable(True, True)
        theme = reporter.theme
        if theme is not None:
            theme.bind(self, background="window")
        self.more = 0
        self.details_visible = False

        def px(value: int) -> int:
            return look.px(self, value)

        self.muted: list[ttk.Label] = []

        def quiet(master: tk.Misc, text: str = "", factor: float = 1.0) -> ttk.Label:
            label = ttk.Label(master, text=text, wraplength=px(440), justify="left", font=look.font(self, factor=factor))
            self.muted.append(label)
            return label

        body = ttk.Frame(self, padding=px(20))
        body.pack(fill="both", expand=True)
        top = ttk.Frame(body)
        top.pack(fill="x")
        self.icon = overlay.StatusIcon(top, "error", 40)
        self.icon.pack(side="left", anchor="n", padx=(0, px(16)))
        self.texts = ttk.Frame(top)
        self.texts.pack(side="left", fill="x", expand=True)
        ttk.Label(self.texts, text="Something went wrong", font=look.font(self, factor=1.2, weight="bold")).pack(anchor="w")
        ttk.Label(self.texts, text=summary, wraplength=px(440), justify="left").pack(anchor="w", pady=(px(6), 0))
        if repeats > 1:
            quiet(self.texts, f"This error happened {repeats} times since it was last shown.").pack(anchor="w", pady=(px(6), 0))
        self.more_label = quiet(self.texts)
        # packed by add_more: an empty label would leave a blank row above the log location
        self.log_label: ttk.Label | None = None
        if reporter.log_file is not None:
            self.log_label = quiet(self.texts, f"Log file: {reporter.log_file}", 0.92)
            self.log_label.pack(anchor="w", pady=(px(8), 0))
        self.buttons = ttk.Frame(body)
        self.buttons.pack(side="bottom", fill="x", pady=(px(20), 0))
        self.toggle_button = ttk.Button(self.buttons, text="Show details", command=self.toggle_details, style="Ghost.TButton")
        self.toggle_button.pack(side="left")
        self.close_button = ttk.Button(self.buttons, text="Close", command=self.close, style="Accent.TButton", width=8)
        self.close_button.pack(side="right")
        self.copy_button = ttk.Button(self.buttons, text="Copy", command=self.copy, width=8)
        self.copy_button.pack(side="right", padx=px(8))
        for button in (self.toggle_button, self.copy_button, self.close_button):
            button.lift()  # Tab follows the stacking order: from left to right
            button.bind("<Return>", lambda _event, button=button: button.invoke() and None)
        look.follow(self, self._restyle)
        self._restyle()
        self.detail_frame = ttk.Frame(body)
        self.details = tk.Text(
            self.detail_frame, width=72, height=14, wrap="none", font=theme.font("mono") if theme else "TkFixedFont", relief="flat",
            borderwidth=0, highlightthickness=1, padx=px(10), pady=px(8),
        )
        if theme is not None:
            theme.bind(self.details, background="surface", foreground="text", insertbackground="text", highlightbackground="border", highlightcolor="border")
        scroll_y = ttk.Scrollbar(self.detail_frame, orient="vertical", command=self.details.yview)
        scroll_x = ttk.Scrollbar(self.detail_frame, orient="horizontal", command=self.details.xview)
        self.details.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)
        self.details.insert("1.0", details.rstrip() + "\n")
        self.details.configure(state="disabled")
        self.detail_frame.columnconfigure(0, weight=1)
        self.detail_frame.rowconfigure(0, weight=1)
        self.details.grid(row=0, column=0, sticky="nsew")
        scroll_y.grid(row=0, column=1, sticky="ns")
        scroll_x.grid(row=1, column=0, sticky="ew")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _event: self.close())
        if theme is not None:
            theme.apply(self)

    def _restyle(self) -> None:
        for label in self.muted:
            label.configure(foreground=look.colours(self)["text_muted"])

    def add_more(self) -> None:
        self.more += 1
        noun = "error" if self.more == 1 else "errors"
        if not self.more_label.winfo_manager():
            self.more_label.pack(anchor="w", pady=(look.px(self, 6), 0), **({"before": self.log_label} if self.log_label else {}))
        self.more_label.configure(text=f"{self.more} more {noun} happened since this window opened (see the log).")

    def toggle_details(self) -> None:
        self.details_visible = not self.details_visible
        if self.details_visible:
            self.detail_frame.pack(fill="both", expand=True, pady=(look.px(self, 16), 0))
            self.toggle_button.configure(text="Hide details")
        else:
            self.detail_frame.pack_forget()
            self.toggle_button.configure(text="Show details")

    def copy(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.report_text)
        self.copy_button.configure(text="Copied")
        look.later(self, lambda: self.copy_button.configure(text="Copy"), 1500)
        self.update_idletasks()

    def close(self) -> None:
        self.reporter.dialog_closed(self)
        self.destroy()


class ErrorReporter:
    """The application's error path. Create it once per application with ``install``."""

    def __init__(
        self,
        root: tk.Tk,
        app_name: str = "app",
        *,
        show_dialog: bool = True,
        write_log: bool = True,
        log_dir: str | Path | None = None,
        max_kb: int = 256,
        backups: int = 3,
        handler: Handler | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.root = root
        self.app_name = app_name
        self.show_dialog = show_dialog
        self.handler = handler
        self.clock = clock
        self.theme = theme_api.get(root) if theme_api is not None else None
        self.dialog: ErrorDialog | None = None
        self.suppressed = 0
        self.log_file: Path | None = None
        self.logger_name = f"tkrad.errors.{id(self)}"
        self._logger = logging.getLogger(self.logger_name)
        self._logger.propagate = False
        self._logger.setLevel(logging.INFO)
        self._busy = False
        self._dialog_failed = False
        self._last_seen: dict[tuple, float] = {}
        self._repeats: dict[tuple, int] = {}
        self._dispatcher = Dispatcher.of(root)
        self._closed = False
        self._queued: list[threading.ExceptHookArgs] = []  # worker errors handed over and not shown yet
        atexit.register(self._flush_lost)
        if write_log:
            self._open_log(Path(log_dir) if log_dir is not None else log_path(app_name).parent, max_kb, backups)
        self._previous_thread_hook = threading.excepthook
        threading.excepthook = self._thread_hook
        root.report_callback_exception = self.handle  # type: ignore[method-assign]
        root._tkrad_errors = self  # type: ignore[attr-defined]

    # -- the log -----------------------------------------------------------------------

    def _open_log(self, folder: Path, max_kb: int, backups: int) -> None:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            handler = logging.handlers.RotatingFileHandler(
                folder / LOG_NAME, maxBytes=max(1, max_kb) * 1024, backupCount=max(0, backups), encoding="utf-8"
            )
        except OSError as error:
            _to_stderr(f"{self.app_name}: cannot write the log file in {folder}: {error}\n")
            return
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        self._logger.addHandler(handler)
        self.log_file = folder / LOG_NAME

    def _log(self, text: str) -> None:
        if self.log_file is None:
            return
        try:
            self._logger.error(text)
        except Exception as error:  # noqa: BLE001 - a log that stops working must not stop the report
            _to_stderr(f"{self.app_name}: writing the log file failed: {error}\n")

    def report_text(self, details: str) -> str:
        """What Copy puts on the clipboard: the traceback with what a bug report needs."""
        return (
            f"{self.app_name}\nPython {platform.python_version()} on {platform.platform()}\n"
            + (f"Log file: {self.log_file}\n" if self.log_file else "")
            + f"\n{details.rstrip()}\n"
        )

    # -- reporting ---------------------------------------------------------------------

    def handle(
        self,
        kind: type[BaseException],
        error: BaseException,
        trace: TracebackType | None,
        thread: str = "",
    ) -> None:
        """Report one exception. Runs on the Tk thread; never raises."""
        if self._busy:
            # An error while reporting: stderr and the log only, never another dialog or handler.
            self._write_plain(kind, error, trace, f"{thread or 'main'} (while reporting another error)")
            return
        self._busy = True
        try:
            self._report(kind, error, trace, thread)
        except Exception:  # noqa: BLE001 - the last line of defence
            _to_stderr(traceback.format_exc())
        finally:
            self._busy = False

    def _write_plain(self, kind: type, error: BaseException, trace: TracebackType | None, origin: str) -> str:
        details = "".join(traceback.format_exception(kind, error, trace))
        _to_stderr(details)
        self._log(f"[{origin}]\n{details}")
        return details

    def _report(self, kind: type, error: BaseException, trace: TracebackType | None, thread: str) -> None:
        signature = _signature(kind, trace)
        now = self.clock()
        previous = self._last_seen.get(signature)
        self._last_seen[signature] = now
        if previous is not None and now - previous < REPEAT_SECONDS:
            self._repeats[signature] = self._repeats.get(signature, 0) + 1
            self.suppressed += 1
            line = f"{summary_of(error)} (repeat {self._repeats[signature]})"
            _to_stderr(line + "\n")
            self._log(f"[{thread or 'main'}] {line}")
            if self.dialog is not None and self.dialog.winfo_exists():
                self.dialog.add_more()
            return
        repeats = self._repeats.pop(signature, 0) + 1
        details = self._write_plain(kind, error, trace, thread or "main")
        if self.handler is not None:
            try:
                if self.handler(error, details) is True:
                    return
            except Exception:  # noqa: BLE001 - a broken handler is reported, then the dialog still shows
                self._write_plain(*sys.exc_info(), f"{thread or 'main'} (the error handler failed)")  # type: ignore[arg-type]
        if not self.show_dialog or self._dialog_failed:
            return
        if self.dialog is not None and not self.dialog.winfo_exists():
            self.dialog = None  # removed from outside, without its Close button
        if self.dialog is not None:
            self.dialog.add_more()
            return
        try:
            self.dialog = ErrorDialog(self, summary_of(error), details, repeats)
        except Exception as failure:  # noqa: BLE001 - no dialog: stderr and the log have it
            self._dialog_failed = True
            self.dialog = None
            self._write_plain(type(failure), failure, failure.__traceback__, "the error dialog failed")

    def dialog_closed(self, dialog: ErrorDialog) -> None:
        if self.dialog is dialog:
            self.dialog = None

    def _thread_hook(self, args: threading.ExceptHookArgs) -> None:
        if args.exc_type is SystemExit or args.exc_value is None:
            return
        name = args.thread.name if args.thread is not None else "thread"
        if self._dispatcher.on_ui_thread():
            self.handle(args.exc_type, args.exc_value, args.exc_traceback, name)
            return
        self._queued.append(args)
        if not self._dispatcher.post(self._deliver_queued, args, name):
            self._queued.remove(args)
            if self._dispatcher.closed:
                self._previous_thread_hook(args)
            else:
                self.handle(args.exc_type, args.exc_value, args.exc_traceback, name)

    def _deliver_queued(self, args: threading.ExceptHookArgs, name: str) -> None:
        if args in self._queued:
            self._queued.remove(args)
            self.handle(args.exc_type, args.exc_value, args.exc_traceback, name)

    def _flush_lost(self) -> None:
        """Errors handed to the Tk thread that it never showed (the window closed or the loop ended)."""
        lost, self._queued = self._queued, []
        for args in lost:
            name = args.thread.name if args.thread is not None else "thread"
            self._write_plain(args.exc_type, args.exc_value, args.exc_traceback, name)

    def close(self) -> None:
        """Give back the hooks, close the log and the dialog."""
        if self._closed:
            return
        self._closed = True
        self._flush_lost()
        atexit.unregister(self._flush_lost)
        if threading.excepthook == self._thread_hook:
            threading.excepthook = self._previous_thread_hook
        if self.root.__dict__.get("report_callback_exception") == self.handle:
            try:
                del self.root.report_callback_exception
            except AttributeError:
                pass
        if getattr(self.root, "_tkrad_errors", None) is self:
            self.root._tkrad_errors = None  # type: ignore[attr-defined]
        for handler in list(self._logger.handlers):
            self._logger.removeHandler(handler)
            handler.close()
        if self.dialog is not None:
            try:
                self.dialog.destroy()
            except tk.TclError:
                pass
            self.dialog = None


def install(root: tk.Tk, app_name: str = "app", **options: Any) -> ErrorReporter:
    """The application's reporter, made on first use (later calls return it and ignore their options)."""
    found = getattr(root, "_tkrad_errors", None)
    if found is None:
        found = ErrorReporter(root, app_name, **options)
        root.bind("<Destroy>", lambda event: found.close() if event.widget is root else None, add="+")
    return found
