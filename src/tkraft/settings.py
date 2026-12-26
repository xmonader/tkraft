"""Settings: typed keys with defaults in a JSON file of the user's own folder, plus the window's place.

    self.settings = settings.Settings(self, app_name="Notes", keys=[
        {"name": "font_size", "type": "int", "default": 12}, {"name": "theme", "type": "text", "default": "light"}])
    size = self.settings["font_size"]            # 12 until the user changed it
    self.settings["font_size"] = 14              # checked against the type, saved a moment later
    self.settings.changed = lambda settings, key, value: ...     # (settings, key, value)

The file is ``settings.json`` in the per-user configuration folder under the application name
(``$XDG_CONFIG_HOME`` or ``~/.config`` on Linux, ``%APPDATA%`` on Windows, ``~/Library/Application
Support`` on macOS). A save writes a temporary file next to it and renames it over the old one, so an
interrupted save leaves the old file whole. A file that cannot be read as JSON, or that holds a value of
the wrong type, never stops the program: the file is kept as ``settings.json.bad`` (the first time), the
defaults are used, and ``problems`` lists what was wrong. Assign a ``json`` value back after
changing it in place, so that ``changed`` runs and it is saved. Keys the program does not know are kept and
written back, so a newer version's settings survive an older one.

``remember_window`` stores the position, size and maximised state of the main window (key ``window``)
and puts it back at the next start. A saved position that is no longer on a screen (another monitor
layout, a smaller screen) is moved so that the title bar can be reached, and a window larger than the
screen is shrunk to fit. Types: text, int, float, bool and json (any JSON value). Standard library only.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import sys
import tempfile
import tkinter as tk
from collections.abc import Callable
from typing import Any

TYPES = ("text", "int", "float", "bool", "json")
FILE_NAME = "settings.json"
WINDOW_KEY = "window"
SAVE_DELAY_MS = 400
GRAB_PIXELS = 80  # how much of a window must stay on a screen so that it can be dragged back


class SettingsError(ValueError):
    """A key or a value that the settings do not accept."""


def safe_name(app_name: str) -> str:
    """``app_name`` as one folder name: nothing in it can leave the configuration folder."""
    name = re.sub(r"[^\w .-]", "_", str(app_name)).strip(" .")
    return name or "app"


def config_root() -> str:
    """The per-user configuration folder of this platform (not specific to an application)."""
    if sys.platform.startswith("win"):
        return os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")


def settings_path(app_name: str, folder: str = "") -> str:
    return os.path.join(folder or os.path.join(config_root(), safe_name(app_name)), FILE_NAME)


def convert(kind: str, value: Any, key: str = "value") -> Any:
    """``value`` as the type ``kind`` (an int is accepted for a float); SettingsError when it is not one."""
    if kind == "bool":
        if isinstance(value, bool):
            return value
    elif kind == "int":
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    elif kind == "float":
        if isinstance(value, int | float) and not isinstance(value, bool):
            try:
                number = float(value)  # an int too large for a float raises OverflowError
            except OverflowError:
                number = float("inf")
            if number == number and abs(number) != float("inf"):
                return number
    elif kind == "text":
        if isinstance(value, str):
            return value
    elif kind == "json":
        try:
            json.dumps(value, allow_nan=False)
        except (TypeError, ValueError):
            raise SettingsError(f"setting {key!r} must be JSON data, not {value!r}") from None
        return value
    else:
        raise SettingsError(f"setting {key!r} has the unknown type {kind!r} (choose from {', '.join(TYPES)})")
    raise SettingsError(f"setting {key!r} must be {kind}, not {value!r}")


def default_value(kind: str, text: Any) -> Any:
    """The default a registry row holds (text from the inspector, or a real value) as ``kind``."""
    if kind == "text":
        return "" if text is None else str(text)
    if isinstance(text, str):
        if kind == "bool":
            return text.strip().lower() in ("1", "true", "yes", "on")
        if kind == "json":
            return json.loads(text) if text.strip() else None
        if text.strip() == "":
            return {"int": 0, "float": 0.0}[kind]
        return int(text) if kind == "int" else float(text)
    return convert(kind, text)


def parse_rows(rows: Any) -> dict[str, tuple[str, Any]]:
    """The ``keys`` list as ``{name: (type, default)}``; SettingsError says what is wrong."""
    keys: dict[str, tuple[str, Any]] = {}
    for number, row in enumerate(rows or (), 1):
        if not isinstance(row, dict):
            raise SettingsError(f"key {number} must have a name, a type and a default")
        name, kind = row.get("name", ""), row.get("type", "text")
        if not isinstance(name, str) or not name.isidentifier() or name == WINDOW_KEY:
            raise SettingsError(f"key {number}: {name!r} is not a plain name that is free to use")
        if name in keys:
            raise SettingsError(f"the key {name!r} is listed twice")
        if kind not in TYPES:
            raise SettingsError(f"key {name!r} has the unknown type {kind!r} (choose from {', '.join(TYPES)})")
        try:
            keys[name] = (kind, default_value(kind, row.get("default", "")))
        except (ValueError, SettingsError) as error:
            raise SettingsError(f"key {name!r}: the default is not a {kind}: {error}") from None
    return keys


def clamp_window(x: int, y: int, width: int, height: int, screen: tuple[int, int, int, int],
                 minimum: tuple[int, int] = (120, 80)) -> tuple[int, int, int, int]:
    """Put a window rectangle on ``screen`` (left, top, width, height): shrink it when it is larger than
    the screen and move it so that at least ``GRAB_PIXELS`` of its top edge are visible and reachable."""
    left, top, sw, sh = screen
    width = max(minimum[0], min(width, sw))
    height = max(minimum[1], min(height, sh))
    x = max(left - width + GRAB_PIXELS, min(x, left + sw - GRAB_PIXELS))
    y = max(top, min(y, top + sh - GRAB_PIXELS))
    return x, y, width, height


class Settings:
    """See the module text."""

    changed: Callable[..., Any] | None = None  # (settings, key, value)
    loaded: Callable[..., Any] | None = None   # (settings) after the file was read

    def __init__(self, master: tk.Misc, name: str = "", app_name: str = "", keys: Any = (), remember_window: bool = True,
                 folder: str = "", autosave: bool = True) -> None:
        self.master, self.name = master, name
        self.window = master.winfo_toplevel()
        self.keys = parse_rows(keys)
        self.autosave = bool(autosave)
        self.remember_window = bool(remember_window)
        title = app_name or str(self.window.title()) or "app"
        self.path = os.path.abspath(settings_path(title, folder))  # the program may change directory
        self.problems: list[str] = []
        self.last_error: str = ""
        self._values: dict[str, Any] = {}
        self._announced: dict[str, Any] = {}  # copies of the values as they were last set or read
        self._extra: dict[str, Any] = {}
        self._window_state: dict[str, Any] = {}
        self._after: str | None = None
        self._destroyed = False
        self.reload()
        if self.remember_window:
            self.restore_window()
            self.window.bind("<Configure>", self._configured, add="+")
        self.window.bind("<Destroy>", self._window_destroyed, add="+")

    # -- reading and writing keys -------------------------------------------------------

    def get(self, key: str) -> Any:
        if key not in self.keys:
            raise KeyError(f"there is no setting called {key!r}")
        return self._values[key]

    __getitem__ = get

    def set(self, key: str, value: Any) -> None:
        if key not in self.keys:
            raise KeyError(f"there is no setting called {key!r}")
        value = convert(self.keys[key][0], value, key)
        # The caller may have changed the list or dict that get() gave out: compare with what was announced too.
        if all(value == held and type(value) is type(held) for held in (self._values[key], self._announced[key])):
            return
        self._values[key], self._announced[key] = value, copy.deepcopy(value)
        if self.changed is not None:
            try:
                self.changed(self, key, value)
            except Exception:  # noqa: BLE001 - reported like any handler error; the value is kept
                self.master._root().report_callback_exception(*sys.exc_info())
        self._schedule_save()

    __setitem__ = set

    def reset(self, key: str | None = None) -> None:
        """Back to the defaults (one key, or all of them)."""
        for name in [key] if key else list(self.keys):
            self.set(name, copy.deepcopy(self.keys[name][1]))

    def __contains__(self, key: object) -> bool:
        return key in self.keys

    # -- the file -------------------------------------------------------------------------

    def reload(self) -> None:
        """Read the file again. A missing file is normal; an unreadable one is kept aside and reported."""
        self.problems = []
        for key, (_kind, default) in self.keys.items():
            self._values[key] = copy.deepcopy(default)
        self._extra, self._window_state = {}, {}
        try:
            with open(self.path, encoding="utf-8") as stream:
                data = json.load(stream)
            if not isinstance(data, dict):
                raise ValueError("the file does not hold a JSON object")
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError, UnicodeError) as error:
            self.problems.append(f"{self.path} could not be read ({error}); the defaults are used")
            self._keep_bad_file()
            data = {}
        for key, value in data.items():
            if key == WINDOW_KEY:
                if isinstance(value, dict):
                    self._window_state = value
                continue
            if key in self.keys:
                try:
                    self._values[key] = convert(self.keys[key][0], value, key)
                except SettingsError as error:
                    self.problems.append(f"{error}; the default is used")
                    self._keep_bad_file(move=False)
            else:
                self._extra[key] = value
        self._announced = copy.deepcopy(self._values)
        if self.loaded is not None:
            try:
                self.loaded(self)
            except Exception:  # noqa: BLE001
                self.master._root().report_callback_exception(*sys.exc_info())

    def _keep_bad_file(self, move: bool = True) -> None:
        backup = self.path + ".bad"
        try:
            if not os.path.exists(backup):
                (os.replace if move else shutil.copy2)(self.path, backup)
        except OSError:
            pass  # the next save replaces it anyway

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {**self._extra, **self._values}
        if self.remember_window and self._window_state:
            data[WINDOW_KEY] = self._window_state
        return data

    def save(self) -> None:
        """Write the file now (atomically). Raises OSError when the folder cannot be written."""
        if self._after is not None:
            try:
                self.master.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        folder = os.path.dirname(self.path)
        os.makedirs(folder, exist_ok=True)
        handle, temporary = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=folder)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                # Our own values cannot hold NaN (see convert). One in a key of another version is written
                # back as it was read; refusing it would block every save.
                json.dump(self.to_dict(), stream, indent=2, ensure_ascii=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
        self.last_error = ""

    def _schedule_save(self) -> None:
        if not self.autosave or self._destroyed or self._after is not None:
            return
        try:
            self._after = self.master.after(SAVE_DELAY_MS, self._autosave)
        except tk.TclError:
            self._after = None

    def _autosave(self) -> None:
        self._after = None
        self._safe_save()

    def _safe_save(self) -> None:
        try:
            self.save()
        except (OSError, ValueError, TypeError) as error:
            self.last_error = f"settings were not saved to {self.path}: {error}"
            print(self.last_error, file=sys.stderr)

    # -- the window -----------------------------------------------------------------------

    def _screen(self) -> tuple[int, int, int, int]:
        window = self.window
        return (window.winfo_vrootx(), window.winfo_vrooty(),
                max(window.winfo_vrootwidth(), window.winfo_screenwidth()),
                max(window.winfo_vrootheight(), window.winfo_screenheight()))

    def restore_window(self) -> bool:
        """Apply the saved position, size and state to the window; False when nothing was saved."""
        state = self._window_state
        try:
            width, height = int(state["width"]), int(state["height"])
            x, y = int(state.get("x", 0)), int(state.get("y", 0))
        except (KeyError, TypeError, ValueError, OverflowError):  # infinity, a number too large
            return False
        window = self.window
        old_scale, scale = state.get("scale"), float(window.tk.call("tk", "scaling"))
        if isinstance(old_scale, int | float) and old_scale > 0 and abs(old_scale - scale) > 0.01:
            width, height = round(width * scale / old_scale), round(height * scale / old_scale)  # another display density
        x, y, width, height = clamp_window(x, y, width, height, self._screen())
        window.geometry(f"{width}x{height}+{x}+{y}")  # "-5" would mean 5 pixels from the right edge
        if state.get("state") == "zoomed":
            self._maximise()
        return True

    def _maximise(self) -> None:
        try:
            self.window.state("zoomed")
        except tk.TclError:
            try:
                self.window.attributes("-zoomed", True)
            except tk.TclError:
                pass  # no window manager that maximises

    def _is_maximised(self) -> bool:
        try:
            if self.window.state() == "zoomed":
                return True
            return bool(self.window.attributes("-zoomed"))
        except tk.TclError:
            return False

    def _is_full_screen(self) -> bool:
        try:
            return bool(self.window.attributes("-fullscreen"))
        except tk.TclError:
            return False

    def _remember_window(self) -> None:
        window = self.window
        try:
            if not window.winfo_exists():
                return
            if self._is_full_screen():
                return  # not a size to come back to
            maximised = self._is_maximised()
            if maximised and self._window_state:
                self._window_state["state"] = "zoomed"  # keep the last normal place to come back to
                return
            # wm_geometry gives the place of the window's frame, which is what restoring sets;
            # winfo_geometry gives the inside, and the window would move by its title bar at every start.
            match = re.match(r"\d+x\d+([+-])(-?\d+)([+-])(-?\d+)", window.wm_geometry())
            if match is None:
                return
            width, height = window.winfo_width(), window.winfo_height()
            x, y = int(match[2]), int(match[4])
            if match[1] == "-":  # counted from the right or the bottom edge
                x = window.winfo_screenwidth() - x - width
            if match[3] == "-":
                y = window.winfo_screenheight() - y - height
            if width < 2 or height < 2:
                return  # not mapped yet
            self._window_state = {"x": x, "y": y, "width": width, "height": height,
                                  "state": "zoomed" if maximised else "normal",
                                  "scale": round(float(window.tk.call("tk", "scaling")), 4)}
        except tk.TclError:
            return

    def _configured(self, event: Any) -> None:
        if event.widget is not self.window:
            return
        self._remember_window()
        self._schedule_save_window()

    def _schedule_save_window(self) -> None:
        if self.autosave:
            self._schedule_save()

    def _window_destroyed(self, event: Any) -> None:
        if event.widget is not self.window or self._destroyed:
            return
        self._destroyed = True
        if self._after is not None:
            try:
                self.master.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        if self.autosave:
            self._safe_save()


__all__ = ["Settings", "SettingsError", "TYPES", "clamp_window", "config_root", "safe_name", "settings_path"]
