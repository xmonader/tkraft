"""Notifier and TrayIcon: desktop notifications and a system tray icon, each optional on each system.

    self.notifier.notify("Download finished", "report.pdf is ready")      # returns the way it was shown
    self.notifier.toast = self.toast1                                       # shown there when the system has no way

Notifier asks the system, in this order. Linux: the ``notify-send`` program, then ``gdbus`` calling the
notification service of the desktop. macOS: ``osascript``. Windows: PowerShell (a balloon tip). Each is run
as a program with an argument list, never through a shell, and the title and text are passed as data. When
none of them is there or one fails, the text is shown in the Toast component linked as ``toast`` (a message
inside your own window), and ``backend`` says ``"toast"``; with no Toast either, ``backend`` is ``"none"``
and ``failed`` fires, so a program never loses a message without saying so. ``backend`` always tells which
way the last message went.

TrayIcon needs the optional ``pystray`` package (and Pillow). Without them ``available`` is False,
``reason`` says why, ``show()`` returns False and the ``unavailable`` event fires once; nothing else is
affected, and the program can fall back to notifications. On the three systems the tray backend is the one
that ``pystray`` provides. The macOS, Windows and tray paths are written to the documented interfaces but were
not run on those systems.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable
from typing import Any

from .thread import Dispatcher

URGENCIES = ("low", "normal", "critical")
RUN_SECONDS = 8.0
CLOSE_SECONDS = 1.0  # how long closing the application may wait for messages that are being shown
MAX_TEXT = 2000
POWERSHELL_SCRIPT = (
    "Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing; "
    "$n = New-Object System.Windows.Forms.NotifyIcon; $n.Icon = [System.Drawing.SystemIcons]::Information; "
    "$n.BalloonTipTitle = $env:TKRAFT_TITLE; $n.BalloonTipText = $env:TKRAFT_BODY; $n.Visible = $true; "
    "$n.ShowBalloonTip([int]$env:TKRAFT_MS); Start-Sleep -Milliseconds ([int]$env:TKRAFT_MS + 500); $n.Dispose()"
)


def _applescript(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _plan(platform: str, app_name: str, title: str, body: str, urgency: str, ms: int) -> list[tuple[str, list[str], dict[str, str]]]:
    """The ways to show a message on this system: (backend, argument list, extra environment), best first."""
    plans: list[tuple[str, list[str], dict[str, str]]] = []
    if platform.startswith("linux") or platform.startswith("freebsd"):
        plans.append(("notify-send", ["notify-send", "-a", app_name, "-u", urgency, "-t", str(ms), "--", title, body], {}))
        urgent = {"low": 0, "normal": 1, "critical": 2}[urgency]
        plans.append(("gdbus", ["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                                "--object-path", "/org/freedesktop/Notifications", "--method", "org.freedesktop.Notifications.Notify",
                                "--",  # the text below is the user's: a leading dash must not be read as an option
                                app_name, "0", "", title, body, "[]", f"{{'urgency': <byte {urgent}>}}", str(ms)], {}))
    elif platform == "darwin":
        script = f"display notification {_applescript(body)} with title {_applescript(title)}"
        plans.append(("osascript", ["osascript", "-e", script], {}))
    elif platform in ("win32", "cygwin"):
        plans.append(("powershell", ["powershell", "-NoProfile", "-NonInteractive", "-Command", POWERSHELL_SCRIPT],
                      {"TKRAFT_TITLE": title, "TKRAFT_BODY": body, "TKRAFT_MS": str(ms)}))
    return plans


class Notifier:
    notified: Callable[..., Any] | None = None   # (notifier, backend)
    failed: Callable[..., Any] | None = None     # (notifier, message)

    def __init__(self, master: tk.Misc, name: str = "", app_name: str = "", timeout_ms: int = 5000, toast: Any = "") -> None:
        if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or not 0 <= timeout_ms <= 600_000:
            raise ValueError(f"Notifier timeout_ms must be from 0 to 600000: {timeout_ms!r}")
        self.master, self.name = master, name
        self.window = master.winfo_toplevel()
        self.app_name = app_name or str(self.window.title()) or "TKraft"
        self.timeout_ms = timeout_ms
        self.toast: Any = None if isinstance(toast, str) else toast
        self.backend = ""
        self.platform = sys.platform
        self._dispatcher = Dispatcher.of(master)
        self._threads: list[threading.Thread] = []
        self._closed = False
        self._dispatcher.on_close(self.close)

    def notify(self, title: str, body: str = "", urgency: str = "normal") -> str:
        """Show a message. The backend is found and a program started at once; the answer of the system comes
        through ``notified`` or ``failed``. Returns the backend that was started (``"toast"`` or ``"none"`` included)."""
        if urgency not in URGENCIES:
            raise ValueError(f"urgency must be one of {', '.join(URGENCIES)}: {urgency!r}")
        title, body = str(title).replace("\x00", "")[:MAX_TEXT], str(body).replace("\x00", "")[:MAX_TEXT]
        if self._closed:
            return "none"
        for backend, argv, environment in _plan(self.platform, self.app_name, title, body, urgency, self.timeout_ms):
            if shutil.which(argv[0]) is None:
                continue
            self.backend = backend
            self._run(backend, argv, environment, title, body)
            return backend
        return self._fallback(title, body, urgency, f"no notification program found on {self.platform}")

    def _fallback(self, title: str, body: str, urgency: str, why: str) -> str:
        if self.toast is not None:
            kind = {"low": "info", "normal": "info", "critical": "error"}[urgency]
            self.toast.show(body or title, kind=kind, title=title if body else "")
            self.backend = "toast"
            self._fire(self.notified, "toast")
        else:
            self.backend = "none"
            self._fire(self.failed, f"The message could not be shown ({why}) and there is no Toast to fall back to: {title}")
        return self.backend

    def _run(self, backend: str, argv: list[str], environment: dict[str, str], title: str, body: str) -> None:
        thread = threading.Thread(target=self._work, args=(backend, argv, environment, title, body), name=f"Notifier:{self.name}", daemon=True)
        self._threads = [t for t in self._threads if t.is_alive()] + [thread]
        thread.start()

    def _work(self, backend: str, argv: list[str], environment: dict[str, str], title: str, body: str) -> None:
        problem = ""
        process: subprocess.Popen[str] | None = None
        try:
            process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,  # noqa: S603
                                       env={**os.environ, **environment}, start_new_session=os.name != "nt")
            output, errors = process.communicate(timeout=RUN_SECONDS)
            if process.returncode != 0:
                problem = f"{backend} exited with {process.returncode}: {(errors or output).strip()[:200]}"
        except subprocess.TimeoutExpired:
            problem = f"{backend} did not answer in {RUN_SECONDS:g} seconds"
            self._kill(process)
        except (OSError, ValueError) as error:
            problem = f"{backend} could not be started: {error}"
        if problem:
            self._dispatcher.post(self._after_failure, problem, title, body)
        else:
            self._dispatcher.post(self._fire, self.notified, backend)

    @staticmethod
    def _kill(process: subprocess.Popen[str] | None) -> None:
        """Stop the program and anything it started."""
        if process is None:
            return
        try:
            if os.name == "nt":
                process.kill()
            else:
                os.killpg(process.pid, 9)
        except OSError:
            pass
        try:
            process.communicate(timeout=2)
        except (subprocess.TimeoutExpired, OSError):
            pass

    def _after_failure(self, problem: str, title: str, body: str) -> None:
        if self._closed:
            return
        if self.toast is not None:
            self._fallback(title, body, "normal", problem)
        else:
            self.backend = "none"
            self._fire(self.failed, problem)

    def _fire(self, handler: Callable[..., Any] | None, *args: Any) -> None:
        if handler is None or self._closed:
            return
        try:
            handler(self, *args)
        except Exception:  # noqa: BLE001
            self.window.report_callback_exception(*sys.exc_info())

    def close(self) -> None:
        """Wait a moment for messages on their way. A program that hangs is left to end by itself: stopping it
        could lose the message, and waiting for it would freeze the exit."""
        self._closed = True
        deadline = time.monotonic() + CLOSE_SECONDS
        for thread in list(self._threads):
            if thread is not threading.current_thread():
                thread.join(max(0.0, deadline - time.monotonic()))


class TrayIcon:
    clicked: Callable[..., Any] | None = None       # (tray)
    menu_chosen: Callable[..., Any] | None = None   # (tray, item)
    unavailable: Callable[..., Any] | None = None   # (tray, reason)

    def __init__(self, master: tk.Misc, name: str = "", title: str = "", image: str = "", items: Any = (),
                 base_dir: str = "") -> None:
        self.master, self.name = master, name
        self.window = master.winfo_toplevel()
        self.title = title or str(self.window.title()) or "TKraft"
        self.image, self.base_dir = str(image), str(base_dir)
        self.items = [str(item) for item in (items or []) if str(item).strip()]
        self.reason = ""
        self.visible = False
        self._icon: Any = None
        self._dispatcher = Dispatcher.of(master)
        self._reported = False
        self._dispatcher.on_close(self.hide)
        self.available = self._check()

    def _module(self) -> Any:
        import importlib

        return importlib.import_module("pystray")

    def _check(self) -> bool:
        try:
            self._module()
            import PIL.Image  # noqa: F401
        except ImportError as error:
            self.reason = f"the optional package {error.name or 'pystray'} is not installed"
            return False
        return True

    def _picture(self) -> Any:
        from PIL import Image

        if self.image:
            path = self.image if os.path.isabs(self.image) or not self.base_dir else os.path.join(self.base_dir, self.image)
            try:
                return Image.open(path).convert("RGBA")
            except (OSError, ValueError) as error:
                self.reason = f"the tray image cannot be read: {error}"
        return Image.new("RGBA", (64, 64), (60, 120, 200, 255))

    def show(self) -> bool:
        """Put the icon in the tray; False (and ``unavailable`` once) when this system or install cannot."""
        if self.visible:
            return True
        if not self.available:
            if not self._reported:
                self._reported = True
                self._fire(self.unavailable, self.reason)
            return False
        pystray = self._module()
        entries = [pystray.MenuItem(text, lambda _icon, _item, text=text: self._dispatcher.post(self._fire, self.menu_chosen, text))
                   for text in self.items]
        entries.append(pystray.MenuItem("Show", lambda _icon, _item: self._dispatcher.post(self._fire, self.clicked), default=True))
        try:
            self._icon = pystray.Icon(self.name or "tkraft", self._picture(), self.title, pystray.Menu(*entries))
            self._icon.run_detached()
        except Exception as error:  # noqa: BLE001 - a missing display or tray host is reported, not raised
            self.reason = f"the tray icon could not be shown: {error}"
            self.available = False
            self._fire(self.unavailable, self.reason)
            return False
        self.visible = True
        return True

    def hide(self) -> None:
        icon, self._icon = self._icon, None
        self.visible = False
        if icon is not None:
            try:
                icon.stop()
            except Exception:  # noqa: BLE001
                pass

    def _fire(self, handler: Callable[..., Any] | None, *args: Any) -> None:
        if handler is None:
            return
        try:
            handler(self, *args)
        except Exception:  # noqa: BLE001
            self.window.report_callback_exception(*sys.exc_info())


__all__ = ["Notifier", "TrayIcon"]
