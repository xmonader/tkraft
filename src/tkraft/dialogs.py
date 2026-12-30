"""Dialogs for programs: messages, questions, files, a folder, one typed value and a progress window. Standard library only.

    alert(self, "The file was saved.", kind="success")
    if confirm(self, "Delete 3 files?", detail="They cannot be restored.", ok="Delete", danger=True): ...
    answer = MessageDialog(self, "Save the changes?", buttons=("Discard", "Cancel", "Save"), cancel="Cancel").execute()
    files = OpenDialog(self, multiple=True).execute()        # a list of paths; [] when cancelled
    folder = FolderDialog(self, title="Backup to").execute()   # a path, or None when cancelled
    age = InputDialog(self, prompt="Age", kind="number", integer=True, minimum=0).execute()
    bar = ProgressDialog(self, title="Copying", cancellable=True)
    bar.attach(self.copy_task); self.copy_task.start()         # shows, follows progress, closes

A message can carry the check box "Do not show this again". The program declares one key for the answers in its
``settings.Settings`` and gives every such message a name of its own:

    store = Settings(self, app_name="Ledger", keys=[REMEMBER_KEY, ...])
    if confirm(self, "Delete the draft?", ok="Delete", remember="delete_draft", settings=store): ...
    forget_answers(store, "delete_draft")      # ask that one again; forget_answers(store) asks all of them again

A remembered message is not shown: the stored answer comes back at once. Only a button that was pressed with the box
ticked is remembered, and not the ``cancel`` button, which means the same as Escape and the close button.

Dialogs are modal: they grab the window that owns them and give it back on every way out, including
Escape and the window's close button. They take the program's theme (light or dark, scaled) when the
project has one. ``InputDialog`` keeps OK disabled and shows the reason under the field while the value
is wrong, so ``execute`` only ever returns a valid value. ``alert``, ``confirm`` and ``MessageDialog`` take the place
of ``tkinter.messagebox``. ``ProgressDialog.update`` may be called from
any thread: it hands the change to the Tk thread through the program's dispatcher.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable
from tkinter import filedialog, ttk
from typing import Any

from . import look as look
from . import overlay as overlay
from . import paint as paint
from . import theme as theme_api
from . import toggles as toggles
from .thread import Dispatcher
from .tooltip import keep_on_screen

INPUT_KINDS = ("text", "number", "choice")
PADDING = 20
BUTTON_WIDTH = 8  # characters: short texts get buttons of the same width
REMEMBERED = "remembered_answers"  # the settings key that holds the answers, by the name of each message
REMEMBER_KEY = {"name": REMEMBERED, "type": "json", "default": "{}"}  # the row a program puts in ``Settings(keys=...)``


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


def _answers(settings: Any) -> dict[str, Any]:
    """The remembered answers in a program's settings; a file that holds something else there counts as none."""
    declared = getattr(settings, "keys", None)
    if not isinstance(declared, dict) or declared.get(REMEMBERED, ("",))[0] != "json":
        raise ValueError(f"settings must be a settings.Settings with dialogs.REMEMBER_KEY among its keys, not {settings!r}")
    found = settings.get(REMEMBERED)
    return dict(found) if isinstance(found, dict) else {}


def forget_answers(settings: Any, remember: str | None = None) -> None:
    """Show a remembered message again: the one called ``remember``, or all of them when no name is given."""
    answers = _answers(settings)
    if remember is None:
        answers = {}
    else:
        answers.pop(remember, None)
    settings.set(REMEMBERED, answers)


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
        self.body = ttk.Frame(self, padding=self.px(PADDING))
        self.body.pack(fill="both", expand=True)
        self._closed = False
        self._grab_before: tk.Misc | None = None
        self.first_focus: tk.Misc = self
        self._tints: list[tuple[Any, str]] = []
        self._edge: overlay.Sheet | None = None
        self.bind("<Destroy>", self._destroyed, add="+")
        look.follow(self, self._restyle)

    # -- the parts of a dialog ---------------------------------------------------------------------

    def heading(self, master: tk.Misc, text: str, wrap: int = 380) -> ttk.Label:
        return ttk.Label(master, text=text, font=look.font(self, factor=1.2, weight="bold"), wraplength=self.px(wrap), justify="left")

    def tint(self, label: Any, role: str) -> Any:
        """Write a label in a colour of the theme, also after the appearance changes."""
        self._tints.append((label, role))
        label.configure(foreground=look.colours(self)[role])
        return label

    def button_row(self) -> ttk.Frame:
        row = ttk.Frame(self.body)
        row.pack(side="bottom", fill="x", pady=(self.px(20), 0))
        return row

    def button(self, row: tk.Misc, text: str, command: Callable[[], Any], style: str = "TButton") -> ttk.Button:
        """A button at the right of the row, to the left of the ones that are there."""
        made = ttk.Button(row, text=text, command=command, style=style, width=max(BUTTON_WIDTH, len(text)))
        made.pack(side="right", padx=(self.px(8), 0))
        return made

    def _restyle(self) -> None:
        for label, role in self._tints:
            if label.winfo_exists():
                label.configure(foreground=look.colours(self)[role])
        self._dress()

    def _dress(self) -> None:
        """In a classic style the window is a raised grey panel. The title stays with the desktop, which draws one already."""
        if not overlay.classic(self):
            if self._edge is not None:
                self._edge.destroy()
                self._edge = None
                self.body.pack_configure(padx=0, pady=0)
            return
        edge = self.px(3)
        if self._edge is None:
            self._edge = overlay.Sheet(self, radius=0)
            self.body.pack_configure(padx=edge, pady=edge)
        self._edge.paint(look.colours(self)["window"], "", "raised")

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self:
            self._closed = True  # also when the owner took the window with it

    def px(self, value: int) -> int:
        return self.theme.px(value) if self.theme is not None else value

    def popup(self) -> None:
        """Show it centred over its owner and take the grab."""
        if self.theme is not None:
            self.theme.apply(self)
        self._dress()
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
        if dialog.title:
            self.heading(body, dialog.title).pack(anchor="w", pady=(0, self.px(12)))
        ttk.Label(body, text=dialog.prompt, wraplength=self.px(380), justify="left").pack(anchor="w")
        self.variable = tk.StringVar(master=self, value=str(dialog.initial))
        if dialog.kind == "choice":
            self.field: tk.Misc = ttk.Combobox(body, textvariable=self.variable, values=list(dialog.choices), state="readonly", width=40)
            if not self.variable.get() and dialog.choices:
                self.variable.set(dialog.choices[0])
        else:
            self.field = ttk.Entry(body, textvariable=self.variable, width=42, show="\u2022" if dialog.password else "")
        self.field.pack(fill="x", pady=(self.px(6), 0))
        self.first_focus = self.field
        self._touched = bool(self.variable.get())  # an empty field is not scolded before anything was typed
        self.message = ttk.Label(body, text="", wraplength=self.px(380), justify="left", font=look.font(self, factor=0.92))
        self.tint(self.message, "danger").pack(anchor="w", pady=(self.px(4), 0))
        row = self.button_row()
        self.ok = self.button(row, "OK", self.accept, "Accent.TButton")
        self.cancel_button = self.button(row, "Cancel", self.cancel)
        self.cancel_button.bind("<Return>", self._cancel_return)
        look.trace(self, self.variable, self._typed)
        if dialog.kind != "choice":
            self.field.selection_range(0, "end")  # type: ignore[attr-defined]  # typing replaces what was offered
            self.field.icursor("end")  # type: ignore[attr-defined]
        self.bind("<Return>", lambda _e: self.accept())
        self.bind("<Escape>", lambda _e: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.check()

    def _typed(self) -> None:
        self._touched = True
        self.check()

    def check(self) -> bool:
        try:
            self.dialog.parse(self.variable.get())
            problem = ""
        except ValueError as error:
            problem = str(error)
        self.message.configure(text=problem if self._touched else "")
        if self.dialog.kind != "choice":
            self.field.state(["invalid" if problem and self._touched else "!invalid"])  # type: ignore[attr-defined]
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


class _MessageWindow(_Modal):
    """An icon, a message, a detail and buttons. Enter presses the button with the keyboard, Escape cancels."""

    def __init__(self, master: tk.Misc, dialog: MessageDialog) -> None:
        super().__init__(master, dialog.title)
        self.result: str | None = dialog.cancel
        top = ttk.Frame(self.body)
        top.pack(fill="both", expand=True)
        top.columnconfigure(1, weight=1, minsize=self.px(240))
        self.icon = overlay.StatusIcon(top, dialog.kind, 40)
        self.icon.grid(row=0, column=0, rowspan=2, sticky="n", padx=(0, self.px(16)))
        message = self.heading(top, dialog.message, 360) if dialog.detail else ttk.Label(
            top, text=dialog.message, wraplength=self.px(360), justify="left")
        message.grid(row=0, column=1, sticky="w")
        if dialog.detail:
            detail = ttk.Label(top, text=dialog.detail, wraplength=self.px(360), justify="left")
            self.tint(detail, "text_muted").grid(row=1, column=1, sticky="nw", pady=(self.px(6), 0))
        else:
            top.rowconfigure(0, minsize=self.px(40))  # one line stands in the middle of the icon
        row, self.buttons = self.button_row(), {}
        self.again: toggles.Checkbox | None = None
        for text in reversed(dialog.buttons):
            style = "TButton" if text != dialog.default else "Danger.TButton" if dialog.danger else "Accent.TButton"
            made = self.buttons[text] = self.button(row, text, lambda text=text: self.choose(text), style)
            for key in ("<Return>", "<KP_Enter>"):
                made.bind(key, lambda _event, text=text: self.choose(text) or "break")
            made.bind("<Left>", lambda _event, text=text: self._step(text, -1))
            made.bind("<Right>", lambda _event, text=text: self._step(text, 1))
            made.lower()  # Tab follows the stacking order: from left to right
        if dialog.remember:
            self.again = toggles.Checkbox(row, "Do not show this again")
            self.again.pack(side="left", padx=(0, self.px(8)))
            tk.Misc.lower(self.again)  # first for Tab, as it stands left of the buttons
        self.order = list(dialog.buttons)
        safe = dialog.cancel if dialog.danger and dialog.cancel in self.buttons else dialog.default
        self.first_focus = self.buttons[safe]
        self.bind("<Escape>", lambda _event: self.choose(dialog.cancel))
        self.protocol("WM_DELETE_WINDOW", lambda: self.choose(dialog.cancel))
        self.cancel = dialog.cancel
        self.remembered: str | None = None  # the pressed button, when the box asks to keep it

    def choose(self, text: str | None) -> None:
        self.result = text
        if self.again is not None and self.again.value and text != self.cancel:
            self.remembered = text
        self.dismiss()

    def _step(self, text: str, step: int) -> str:
        self.buttons[self.order[(self.order.index(text) + step) % len(self.order)]].focus_set()
        return "break"


class MessageDialog:
    """A message with buttons. ``execute()`` returns the text of the button that was pressed, or ``cancel`` (None unless
    you name one) on Escape and the close button.

    ``kind`` picks the icon: info, success, warning, error or question. The buttons stand in the order given and
    ``default``, the last one unless you name another, is the main one. With ``danger`` the main button is red and the
    keyboard starts on ``cancel``, so that Enter does no harm. ``detail`` is a second, quieter text.

    ``remember`` is a name under which the answer is kept in ``settings`` when the user ticks "Do not show this again";
    see the module text."""

    def __init__(self, master: tk.Misc, message: str = "", detail: str = "", title: str = "", kind: str = "info",
                 buttons: Iterable[str] = ("OK",), default: str = "", cancel: str | None = None, danger: bool = False,
                 remember: str = "", settings: Any = None) -> None:
        if kind not in overlay.KINDS:
            raise ValueError(f"kind must be one of {', '.join(overlay.KINDS)}, not {kind!r}")
        if isinstance(buttons, str):
            raise ValueError(f"buttons must be a list of texts, not {buttons!r}")
        names = [str(text) for text in buttons]
        if not names or len(set(names)) != len(names):
            raise ValueError(f"buttons must be one or more different texts, not {names!r}")
        if default and default not in names:
            raise ValueError(f"default must be one of the buttons, not {default!r}")
        if not isinstance(remember, str):
            raise ValueError(f"remember must be a name as text, not {remember!r}")
        if remember:
            _answers(settings)  # refuses a missing or unfit store now, not when the user has answered
        self.remember, self.settings = remember, settings
        self.master, self.message, self.detail, self.title, self.kind = master, str(message), str(detail), str(title), kind
        self.buttons, self.default, self.cancel, self.danger = names, default or names[-1], cancel, bool(danger)

    def execute(self) -> str | None:
        if self.remember:
            answer = _answers(self.settings).get(self.remember)
            if answer in self.buttons and answer != self.cancel:  # an answer the message no longer offers is asked again
                return str(answer)
        window = _MessageWindow(self.master, self)
        window.popup()
        window.wait_window()
        if window.remembered is not None:
            self.settings.set(REMEMBERED, {**_answers(self.settings), self.remember: window.remembered})
        return window.result


def alert(master: tk.Misc, message: str, detail: str = "", title: str = "", kind: str = "info", ok: str = "OK",
          remember: str = "", settings: Any = None) -> None:
    """Show a message and wait until it is closed."""
    MessageDialog(master, message, detail, title, kind, (ok,), remember=remember, settings=settings).execute()


def confirm(master: tk.Misc, message: str, detail: str = "", title: str = "", kind: str = "", ok: str = "OK", cancel: str = "Cancel",
            danger: bool = False, remember: str = "", settings: Any = None) -> bool:
    """Ask before doing something: True only when the user pressed the ``ok`` button."""
    kind = kind or ("warning" if danger else "question")
    return MessageDialog(master, message, detail, title, kind, (cancel, ok), ok, cancel, danger, remember, settings).execute() == ok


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
        self._share: ttk.Label | None = None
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
        # Made first, shown second: the message is the first label of the window for whoever looks for it.
        self._label = ttk.Label(window.body, text=self.message, wraplength=window.px(360), justify="left")
        if self.title:
            window.heading(window.body, self.title, 360).pack(anchor="w", pady=(0, window.px(6)))
        window.tint(self._label, "text_muted").pack(anchor="w")
        mode = "indeterminate" if self.maximum == 0 else "determinate"
        line = ttk.Frame(window.body)
        line.pack(fill="x", pady=(window.px(14), 0))
        self._bar = ttk.Progressbar(line, mode=mode, maximum=self.maximum or 100, length=window.px(320 if self.maximum else 360))
        self._bar.pack(side="left", fill="x", expand=True)
        self._share = None
        if mode == "indeterminate":
            self._bar.start(40)
        else:
            self._share = window.tint(ttk.Label(line, text="0%", width=5, anchor="e"), "text_muted")
            self._share.pack(side="right")
        if self.cancellable:
            cancel = window.button(window.button_row(), "Cancel", self._cancel)  # not first in line for the keyboard: a key typed ahead would stop the work
            for key in ("<Return>", "<KP_Enter>"):
                cancel.bind(key, lambda _e: self._cancel())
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
            shown = max(0.0, min(float(value), self.maximum))
            self._bar.configure(value=shown)
            if self._share is not None:
                self._share.configure(text=f"{int(100 * shown / self.maximum)}%")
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


__all__ = ["FolderDialog", "InputDialog", "MessageDialog", "OpenDialog", "ProgressDialog", "REMEMBER_KEY", "alert", "confirm",
           "forget_answers"]
