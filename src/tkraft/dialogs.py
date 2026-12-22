"""Dialogs for programs: several files, a folder, one typed value and a progress window. Standard library only.

    files = OpenDialog(self, multiple=True).execute()        # a list of paths; [] when cancelled
    folder = FolderDialog(self, title="Backup to").execute()   # a path, or None when cancelled
    age = InputDialog(self, prompt="Age", kind="number", integer=True, minimum=0).execute()
    bar = ProgressDialog(self, title="Copying", cancellable=True)
    bar.attach(self.copy_task); self.copy_task.start()         # shows, follows progress, closes

Dialogs are modal: they grab the window that owns them and give it back on every way out, including
Escape and the window's close button. They take the program's theme (light or dark, scaled) when the
project has one. ``InputDialog`` keeps OK disabled and shows the reason under the field while the value
is wrong, so ``execute`` only ever returns a valid value. ``ProgressDialog.update`` may be called from
any thread: it hands the change to the Tk thread through the program's dispatcher.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import filedialog, ttk
from typing import Any

from . import look as look
from . import theme as theme_api
from .thread import Dispatcher
from .tooltip import keep_on_screen

INPUT_KINDS = ("text", "number", "choice")


def _filetypes(items: Any) -> list[tuple[str, str]]:
    """Turn ``"Label|*.txt *.md"`` strings (or (label, patterns) pairs) into Tk filetypes."""
    types = []
    for item in items:
        if isinstance(item, str):
            label, separator, patterns = item.partition("|")
            if not separator or not label.strip() or not patterns.strip():
                raise ValueError(f"File type must look like 'Label|*.ext': {item!r}")
            types.append((label.strip(), patterns.strip()))
        else:
            types.append(tuple(item))
    return types


class OpenDialog:
    """Ask for existing files with ``execute()``: a list of paths when ``multiple`` (``[]`` when
    cancelled), otherwise one path or None, the same as the ``OpenDialog`` of the form runtime."""

    def __init__(self, master: tk.Misc, title: str = "Open", filetypes: Any = ("All files|*.*",), initialdir: str = "",
                 defaultextension: str = "", multiple: bool = False) -> None:
        self.master, self.title, self.filetypes = master, title, list(filetypes)
        self.initialdir, self.defaultextension, self.multiple = initialdir, defaultextension, bool(multiple)

    def _ask(self, **options: Any) -> Any:
        return filedialog.askopenfilenames(**options) if self.multiple else filedialog.askopenfilename(**options)

    def execute(self) -> Any:
        options: dict[str, Any] = {"parent": self.master, "filetypes": _filetypes(self.filetypes)}
        for name in ("title", "initialdir", "defaultextension"):
            if getattr(self, name):
                options[name] = getattr(self, name)
        found = self._ask(**options)
        if not self.multiple:
            return str(found) if found else None
        if isinstance(found, str):  # an older Tk hands back one Tcl list in a string
            found = self.master.tk.splitlist(found)
        return [str(path) for path in found or ()]


class FolderDialog:
    """Ask for a folder with ``execute()``: its path, or None when cancelled."""

    def __init__(self, master: tk.Misc, name: str = "", title: str = "Choose a folder", initialdir: str = "",
                 must_exist: bool = True) -> None:
        self.master, self.name = master, name
        self.title, self.initialdir, self.must_exist = title, initialdir, bool(must_exist)

    def execute(self) -> str | None:
        options: dict[str, Any] = {"parent": self.master, "title": self.title, "mustexist": self.must_exist}
        if self.initialdir:
            options["initialdir"] = self.initialdir
        path = filedialog.askdirectory(**options)
        return str(path) if path else None


def _theme(master: tk.Misc) -> Any:
    return theme_api.get(master) if theme_api is not None else None


class _Modal(tk.Toplevel):
    """A themed window that holds the grab while it is open and always lets it go."""

    def __init__(self, master: tk.Misc, title: str) -> None:
        super().__init__(master)
        self.owner = master
        self.theme = _theme(master)
        self.title(title)
        self.withdraw()
        self.resizable(False, False)
        if self.theme is not None:
            self.theme.bind(self, background="window")
        self.body = ttk.Frame(self, padding=self.px(14))
        self.body.pack(fill="both", expand=True)
        self._closed = False
        self._grab_before: tk.Misc | None = None
        self.first_focus: tk.Misc = self
        self.bind("<Destroy>", self._destroyed, add="+")

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self:
            self._closed = True  # also when the owner took the window with it

    def px(self, value: int) -> int:
        return self.theme.px(value) if self.theme is not None else value

    def popup(self) -> None:
        """Show it centred over its owner and take the grab."""
        if self.theme is not None:
            self.theme.apply(self)
        self.update_idletasks()
        owner = self.owner.winfo_toplevel()
        if owner.winfo_viewable():
            self.transient(owner)
            x = owner.winfo_rootx() + (owner.winfo_width() - self.winfo_reqwidth()) // 2
            y = owner.winfo_rooty() + (owner.winfo_height() - self.winfo_reqheight()) // 3
        else:
            x = (self.winfo_screenwidth() - self.winfo_reqwidth()) // 2
            y = (self.winfo_screenheight() - self.winfo_reqheight()) // 3
        x, y = keep_on_screen(self, x, y)
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        self.wait_visibility()
        try:
            self._grab_before = self.grab_current()
        except KeyError:
            pass  # held by a window tkinter does not know, such as a drop-down list
        try:
            self.grab_set()
        except tk.TclError:
            pass  # another application holds the grab: the dialog still works, it is just not modal
        self.update_idletasks()  # maps the field: keys sent to one that is not mapped yet are lost
        self.first_focus.focus_force()  # a modal window takes the keyboard too, so Enter and Escape reach it

    def dismiss(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass
        try:
            if self._grab_before is not None and self._grab_before.winfo_exists():
                self._grab_before.grab_set()  # the modal window this one was opened from
        except tk.TclError:
            pass


class _InputWindow(_Modal):
    def __init__(self, master: tk.Misc, dialog: InputDialog) -> None:
        super().__init__(master, dialog.title)
        self.dialog = dialog
        self.result: Any = None
        body = self.body
        ttk.Label(body, text=dialog.prompt, wraplength=self.px(380), justify="left").pack(anchor="w")
        self.variable = tk.StringVar(master=self, value=str(dialog.initial))
        if dialog.kind == "choice":
            self.field: tk.Misc = ttk.Combobox(body, textvariable=self.variable, values=list(dialog.choices), state="readonly", width=32)
            if not self.variable.get() and dialog.choices:
                self.variable.set(dialog.choices[0])
        else:
            self.field = ttk.Entry(body, textvariable=self.variable, width=34, show="*" if dialog.password else "")
        self.field.pack(fill="x", pady=(self.px(8), 0))
        self.first_focus = self.field
        self.message = ttk.Label(body, text="", wraplength=self.px(380), justify="left")
        self.message.configure(foreground=look.colours(self)["danger"])
        self.message.pack(anchor="w", pady=(self.px(4), 0))
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(self.px(10), 0))
        self.ok = ttk.Button(row, text="OK", command=self.accept, default="active")
        self.ok.pack(side="right")
        self.cancel_button = ttk.Button(row, text="Cancel", command=self.cancel)
        self.cancel_button.pack(side="right", padx=(0, self.px(6)))
        self.cancel_button.bind("<Return>", self._cancel_return)
        self.variable.trace_add("write", lambda *_: self.check())
        self.bind("<Return>", lambda _e: self.accept())
        self.bind("<Escape>", lambda _e: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.check()

    def check(self) -> bool:
        try:
            self.dialog.parse(self.variable.get())
            problem = ""
        except ValueError as error:
            problem = str(error)
        self.message.configure(text=problem)
        self.ok.state(["disabled"] if problem else ["!disabled"])
        return not problem

    def accept(self) -> None:
        if self.check():
            self.result = self.dialog.parse(self.variable.get())
            self.dismiss()

    def cancel(self) -> None:
        self.result = None
        self.dismiss()

    def _cancel_return(self, _event: tk.Event) -> str:
        self.cancel()
        return "break"  # or the window's Return would accept


def _bound(name: str, value: Any) -> float | None:
    """A limit given as a number or as text (empty text means no limit)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"InputDialog {name} must be a number or empty: {value!r}") from None


def _limit(value: float) -> str:
    """A limit as a person writes it: 1234567, not 1.23457e+06."""
    return str(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value)


class InputDialog:
    """Ask for one value. ``execute()`` returns it typed (text, number or the chosen item), or None.

    ``kind`` is ``text`` (``required`` refuses an empty text), ``number`` (``integer`` accepts whole
    numbers only, ``minimum`` and ``maximum`` bound it) or ``choice`` (``choices`` is the list)."""

    def __init__(self, master: tk.Misc, name: str = "", title: str = "Input", prompt: str = "Value:", kind: str = "text",
                 initial: str = "", choices: Any = (), minimum: Any = "", maximum: Any = "",
                 integer: bool = False, required: bool = False, password: bool = False) -> None:
        if kind not in INPUT_KINDS:
            raise ValueError(f"InputDialog kind must be one of {', '.join(INPUT_KINDS)}: {kind!r}")
        choices = [str(item) for item in choices]
        minimum, maximum = _bound("minimum", minimum), _bound("maximum", maximum)
        if kind == "choice" and not choices:
            raise ValueError("an InputDialog of kind choice needs choices")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError(f"InputDialog minimum {minimum} is above its maximum {maximum}")
        self.master, self.name = master, name
        self.title, self.prompt, self.kind, self.initial = title, prompt, kind, initial
        self.choices, self.minimum, self.maximum = choices, minimum, maximum
        self.integer, self.required, self.password = bool(integer), bool(required), bool(password)

    def parse(self, text: str) -> Any:
        """The typed value of ``text``, or ValueError whose message says what is wrong."""
        if self.kind == "choice":
            if text not in self.choices:
                raise ValueError("Choose one of the items.")
            return text
        if self.kind == "text":
            if self.required and not text.strip():
                raise ValueError("A value is required.")
            return text
        try:
            value: Any = int(text) if self.integer else float(text)
        except ValueError:
            raise ValueError("Enter a whole number." if self.integer else "Enter a number.") from None
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("Enter a number.")
        if self.minimum is not None and value < self.minimum:
            raise ValueError(f"The value must be at least {_limit(self.minimum)}.")
        if self.maximum is not None and value > self.maximum:
            raise ValueError(f"The value must be at most {_limit(self.maximum)}.")
        return value

    def execute(self) -> Any:
        window = _InputWindow(self.master, self)
        window.popup()
        window.wait_window()
        return window.result


class ProgressDialog:
    """A progress window. ``show()`` opens it, ``update`` moves the bar, ``close()`` ends it.

    ``cancel`` is called (no arguments but the dialog) when the user presses Cancel, Escape or the close
    button; ``was_cancelled`` stays True afterwards. An indeterminate dialog (``maximum`` 0) shows a
    moving bar. ``attach(task)`` links a ``BackgroundTask``: it shows at start, follows ``progress`` (a
    value from 0 to ``maximum``), asks the task to cancel on Cancel and closes on done, error or cancel."""

    cancel: Callable[..., Any] | None = None

    def __init__(self, master: tk.Misc, name: str = "", title: str = "Working", message: str = "",
                 cancellable: bool = True, maximum: float = 100) -> None:
        if maximum < 0:
            raise ValueError("ProgressDialog maximum cannot be negative")
        self.master, self.name = master, name
        self.title, self.message, self.cancellable, self.maximum = title, message, bool(cancellable), float(maximum)
        self.was_cancelled = False
        self._window: _Modal | None = None
        self._bar: ttk.Progressbar | None = None
        self._label: ttk.Label | None = None
        self._task: Any = None
        self._dispatcher = Dispatcher.of(master)

    @property
    def is_open(self) -> bool:
        return self._window is not None and not self._window._closed

    def show(self) -> None:
        if not self._dispatcher.on_ui_thread():
            self._dispatcher.post(self.show)
            return
        if self.is_open:
            return
        self.was_cancelled = False
        window = _Modal(self.master, self.title)
        self._window = window
        self._label = ttk.Label(window.body, text=self.message, wraplength=window.px(360), justify="left")
        self._label.pack(anchor="w")
        mode = "indeterminate" if self.maximum == 0 else "determinate"
        self._bar = ttk.Progressbar(window.body, mode=mode, maximum=self.maximum or 100, length=window.px(360))
        self._bar.pack(fill="x", pady=(window.px(10), 0))
        if mode == "indeterminate":
            self._bar.start(40)
        if self.cancellable:
            row = ttk.Frame(window.body)
            row.pack(fill="x", pady=(window.px(12), 0))
            ttk.Button(row, text="Cancel", command=self._cancel).pack(side="right")
            window.bind("<Escape>", lambda _e: self._cancel())
        window.protocol("WM_DELETE_WINDOW", self._cancel if self.cancellable else lambda: None)
        window.popup()

    def update(self, value: float | None = None, message: str | None = None) -> None:
        """Move the bar to ``value`` and/or change the message. Safe to call from a worker thread."""
        if not self._dispatcher.on_ui_thread():
            # Separate keys: a newer message must not replace a value that is still waiting.
            if value is not None:
                self._dispatcher.post_latest(("progress", id(self)), self.update, value)
            if message is not None:
                self._dispatcher.post_latest(("progress message", id(self)), self.update, None, message)
            return
        if not self.is_open:
            return
        if value is not None and self._bar is not None and self.maximum:
            self._bar.configure(value=max(0.0, min(float(value), self.maximum)))
        if message is not None and self._label is not None:
            self._label.configure(text=message)

    def close(self) -> None:
        if not self._dispatcher.on_ui_thread():
            self._dispatcher.post(self.close)
            return
        window, self._window = self._window, None
        if window is not None:
            if self._bar is not None:
                try:
                    self._bar.stop()
                except tk.TclError:
                    pass
            window.dismiss()

    def _cancel(self) -> None:
        self.was_cancelled = True
        task = self._task
        if task is not None and getattr(task, "running", False):
            task.cancel()
        handler = self.cancel
        try:
            if handler is not None:
                handler(self)
        finally:
            if task is None or not getattr(task, "running", False):
                self.close()  # nothing will report back: the window closes itself

    def attach(self, task: Any) -> None:
        """Follow a BackgroundTask; handlers already set on it still run."""
        self._task = task
        before = {name: getattr(task, name) for name in ("started", "progress", "done", "error", "cancelled")}

        def chain(name: str, action: Callable[..., None]) -> None:
            previous = before[name]

            def handler(run: Any, *rest: Any) -> Any:
                try:
                    action(run, *rest)
                except tk.TclError:
                    pass  # the window is already gone
                if previous is not None:
                    return previous(run, *rest)

            setattr(task, name, handler)

        chain("started", lambda run: self.show())
        chain("progress", lambda run, value=None, message="": self.update(value if isinstance(value, int | float) else None, message or None))
        for name in ("done", "error", "cancelled"):
            chain(name, lambda run, *rest: self.close())


__all__ = ["FolderDialog", "InputDialog", "OpenDialog", "ProgressDialog"]
