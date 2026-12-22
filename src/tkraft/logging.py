"""Logger and LogViewer: the standard logging module wired to a rotating file and a bounded viewer.

    self.log = logging.Logger(self, name="app", level="INFO", file="app.log")
    self.log.info("started %s", version)        # also safe from worker threads and async handlers
    self.view = logging.LogViewer(self, logger_name="app", max_lines=500)

``Logger`` owns a ``logging.Logger`` of that name (``log.logger``) with a console handler and, when
``file`` is set, a rotating file handler (``max_kb`` per file, ``backups`` old files). A relative
``file`` is placed in the platform's log folder (see ``errors.log_path``); an absolute one is
used as given. The standard library makes every call thread safe. ``LogViewer`` is a read only Text
widget that shows the newest ``max_lines`` lines of one logger (or of every logger when
``logger_name`` is empty) at or above ``level``. Workers only queue lines; the widget is touched on
the Tk thread, one batch per tick, and lines beyond what a batch can show are dropped from the front.
Standard library only.
"""

from __future__ import annotations

import collections
import logging
import logging.handlers
import threading
import tkinter as tk
from pathlib import Path
from typing import Any

from . import look
from . import theme as theme_api
from .errors import log_path
from .thread import Dispatcher

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
DEFAULT_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
MIN_LINES, MAX_LINES = 10, 200000
_OWNED = "_tkrad_logging"


def level_number(value: Any) -> int:
    if not isinstance(value, str) or value.upper() not in LEVELS:
        raise ValueError(f"level must be one of {', '.join(LEVELS)}: {value!r}")
    return int(getattr(logging, value.upper()))


def check_format(text: str) -> None:
    try:
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "message", None, None)
        logging.Formatter(text).format(record)
    except (KeyError, ValueError, TypeError) as error:
        raise ValueError(f"format is not a valid logging format ({error!r}): {text!r}") from None


class Logger:
    """A named logger with console and rotating file output. Call it from any thread."""

    def __init__(
        self,
        master: tk.Misc,
        name: str = "app",
        level: str = "INFO",
        file: str = "",
        max_kb: int = 256,
        backups: int = 3,
        console: bool = True,
        format: str = DEFAULT_FORMAT,  # noqa: A002 - the property is called format in the inspector
        app_name: str = "",
    ) -> None:
        number = level_number(level)
        if isinstance(max_kb, bool) or not isinstance(max_kb, int) or max_kb < 1:
            raise ValueError(f"max_kb must be a whole number of kilobytes, at least 1: {max_kb!r}")
        if isinstance(backups, bool) or not isinstance(backups, int) or backups < 0:
            raise ValueError(f"backups must be a whole number, 0 or more: {backups!r}")
        check_format(format)
        self.master = master
        self.name = name or "app"
        self.logger = logging.getLogger(self.name)
        self.closed = False
        self.path: Path | None = None
        self._handlers: list[logging.Handler] = []
        for handler in [h for h in self.logger.handlers if getattr(h, _OWNED, False)]:
            self.logger.removeHandler(handler)  # a second Logger of the same name replaces the first
            handler.close()
        self.logger.setLevel(number)
        formatter = logging.Formatter(format)
        if console:
            handler = logging.StreamHandler()
            handler.setFormatter(formatter)
            self._add(handler)
        if file:
            self.path = self._resolve(file, app_name or self._app_name(master))
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handler = logging.handlers.RotatingFileHandler(
                self.path, maxBytes=max_kb * 1024, backupCount=backups, encoding="utf-8"
            )
            handler.setFormatter(formatter)
            self._add(handler)
        master.bind("<Destroy>", self._master_destroyed, add="+")

    def _add(self, handler: logging.Handler) -> None:
        setattr(handler, _OWNED, True)
        self._handlers.append(handler)
        self.logger.addHandler(handler)

    @staticmethod
    def _app_name(master: tk.Misc) -> str:
        found = getattr(master._root(), "_tkrad_app", None)
        return getattr(found, "app_name", "") or master._root().title() or "app"

    @staticmethod
    def _resolve(file: str, app_name: str) -> Path:
        path = Path(file)
        return path if path.is_absolute() else log_path(app_name).parent / path

    def set_level(self, level: str) -> None:
        self.logger.setLevel(level_number(level))

    def log(self, level: str | int, message: object, *args: Any, **kwargs: Any) -> None:
        self.logger.log(level_number(level) if isinstance(level, str) else level, message, *args, **kwargs)

    def debug(self, message: object, *args: Any, **kwargs: Any) -> None:
        self.logger.debug(message, *args, **kwargs)

    def info(self, message: object, *args: Any, **kwargs: Any) -> None:
        self.logger.info(message, *args, **kwargs)

    def warning(self, message: object, *args: Any, **kwargs: Any) -> None:
        self.logger.warning(message, *args, **kwargs)

    def error(self, message: object, *args: Any, **kwargs: Any) -> None:
        self.logger.error(message, *args, **kwargs)

    def critical(self, message: object, *args: Any, **kwargs: Any) -> None:
        self.logger.critical(message, *args, **kwargs)

    def exception(self, message: object, *args: Any, **kwargs: Any) -> None:
        self.logger.exception(message, *args, **kwargs)

    def close(self) -> None:
        """Close the file and remove this logger's handlers."""
        if self.closed:
            return
        self.closed = True
        for handler in self._handlers:  # a newer Logger of this name keeps its own
            self.logger.removeHandler(handler)
            handler.close()

    def _master_destroyed(self, event: Any) -> None:
        if event.widget is self.master:
            self.close()


class _ViewerHandler(logging.Handler):
    """Queues formatted records from any thread and asks the Tk thread to show them."""

    def __init__(self, viewer: LogViewer, level: int, capacity: int) -> None:
        super().__init__(level)
        self.viewer = viewer
        self.pending: collections.deque[tuple[str, str]] = collections.deque(maxlen=capacity)
        self.guard = threading.Lock()
        self.dispatcher = Dispatcher.of(viewer)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = self.format(record)
            with self.guard:
                self.pending.append((record.levelname.lower(), text))
            self.dispatcher.post_latest(("tkrad-logview", id(self.viewer)), self.viewer._flush)
        except Exception:  # noqa: BLE001 - logging must never break the program that logs
            self.handleError(record)

    def take(self) -> list[tuple[str, str]]:
        with self.guard:
            taken = list(self.pending)
            self.pending.clear()
        return taken


class LogViewer(tk.Text):
    """A read only view of the newest lines of a logger. See the module text."""

    def __init__(
        self,
        master: tk.Misc,
        logger_name: str = "",
        level: str = "DEBUG",
        max_lines: int = 500,
        wrap: str = "none",
        **options: Any,
    ) -> None:
        number = level_number(level)
        if isinstance(max_lines, bool) or not isinstance(max_lines, int) or not MIN_LINES <= max_lines <= MAX_LINES:
            raise ValueError(f"max_lines must be a whole number from {MIN_LINES} to {MAX_LINES}: {max_lines!r}")
        for side, space in (("padx", 10), ("pady", 8)):
            options.setdefault(side, look.px(master, space))
        super().__init__(master, wrap=wrap, state="disabled", **options)
        self.max_lines = max_lines
        self.theme = theme_api.get(self) if theme_api is not None else None
        self._colour_tags()
        if self.theme is not None:
            self.theme.on_change(lambda _appearance: self._colour_tags())
        self._logger = logging.getLogger(logger_name or None)
        self._handler = _ViewerHandler(self, number, max_lines)
        self._logger.addHandler(self._handler)
        self.bind("<Destroy>", self._destroyed, add="+")

    def _colour_tags(self) -> None:
        if self.theme is not None:
            colours = {
                "debug": self.theme.colour("text_muted"),
                "warning": self.theme.colour("warning"),
                "error": self.theme.colour("danger"),
                "critical": self.theme.colour("danger"),
            }
        else:
            colours = {"debug": "#6e7781", "warning": "#9a6700", "error": "#b3261e", "critical": "#82071e"}
        try:
            for tag, colour in colours.items():
                self.tag_configure(tag, foreground=colour)
            self.tag_configure("critical", underline=True)
        except tk.TclError:
            pass  # the widget is gone

    def _flush(self) -> None:
        """Show what was logged since the last tick (Tk thread)."""
        try:
            lines = self._handler.take()
            if not lines:
                return
            at_end = self.yview()[1] >= 0.999
            self.configure(state="normal")
            for tag, text in lines:
                self.insert("end", text + "\n", tag)
            total = int(self.index("end-1c").split(".")[0]) - 1
            if total > self.max_lines:
                self.delete("1.0", f"{total - self.max_lines + 1}.0")
            self.configure(state="disabled")
            if at_end:
                self.see("end")
        except tk.TclError:
            pass  # destroyed while a flush was queued

    def _destroyed(self, event: Any) -> None:
        if event.widget is self:
            self._logger.removeHandler(self._handler)
            self._handler.close()
