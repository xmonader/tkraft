"""Save, About and Page setup dialogs in the library's own drawing. Standard library only.

    path = SaveDialog(self, filetypes=(("Text", "*.txt"), "Markdown|*.md *.markdown"), initialfile="notes").execute()
    AboutDialog(self, "Ledger", "2.1", description="Draws invoices.", website="https://example.org/", licence=text).execute()
    setup = PageSetupDialog(self, PageSetup("A4", landscape=True)).execute()
    if setup is not None:
        setup.apply(report)                                      # a print_layout.Document

All three are modal like the ones in ``dialogs``: ``execute()`` opens the window and waits. Escape and the close
button give None.

``SaveDialog`` returns a ``pathlib.Path`` and writes no file. In the list, Enter or a double click opens a folder or
saves over a file, and Backspace or Alt+Up goes to the parent folder. A folder typed in the name field is opened.
The extension of the chosen type is added to a name without one, unless the name starts with a dot, is already in
the folder or matches the type as it stands. It asks before it returns a file that exists, and it keeps nothing from
one run to the next.

``PageSetup`` holds millimetres. ``margins`` are left, top, right and bottom; ``custom`` is the width and the height
of a paper of your own, upright (the width is not more than the height), and None for a named paper.
"""

from __future__ import annotations

import fnmatch
import math
import os
import sys
import tkinter as tk
import webbrowser
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from tkinter import ttk
from typing import Any

from . import buttons, choosers, ctl, dialogs, fieldbox, fields, icons, look, pdf, press, toggles
from .print_layout import LEAST_AREA, Document

PAPERS = ("A4", "A5", "Letter", "Legal")  # names of pdf.PAGE_SIZES
CUSTOM = "Custom"
SIDES = ("left", "top", "right", "bottom")
WINDOWS_FORBIDDEN = '<>:"/\\|?*'
WINDOWS_DEVICES = frozenset(["CON", "PRN", "AUX", "NUL", *(f"{port}{number}" for port in ("COM", "LPT") for number in range(1, 10))])
NAME_LIMIT = 255  # bytes, where the system does not say
PICTURE_SIZE = 128  # design pixels: a larger picture in the About dialog is made smaller
DESCRIPTION_HEIGHT = 160  # design pixels: a taller description in the About dialog gets a box that scrolls


def _millimetres(points: float) -> float:
    return points * 25.4 / 72


SMALLEST_SIDE = _millimetres(LEAST_AREA)
LARGEST_SIDE = _millimetres(pdf.LARGEST_SIDE)


def _shown(number: float) -> str:
    """A length as a person writes it: one decimal, none for a whole number."""
    return f"{number:.1f}".removesuffix(".0")


def _button_row(window: dialogs._Modal, *made: tuple[str, Callable[[], Any], str]) -> list[press.Button]:
    """Drawn buttons at the lower right, given from left to right, which is also the order Tab takes."""
    row = window.button_row()
    group = ttk.Frame(row)
    group.pack(side="right")
    out = []
    for text, command, kind in made:
        button = press.Button(group, text, command, kind=kind)
        button.pack(side="left", padx=(window.px(8), 0))
        out.append(button)
    return out


def _bind_closing(window: dialogs._Modal, accept: Callable[[], Any], cancel: Callable[[], Any]) -> None:
    for sequence in ("<Return>", "<KP_Enter>"):
        window.bind(sequence, lambda _event: accept())
    window.bind("<Escape>", lambda _event: cancel())
    window.protocol("WM_DELETE_WINDOW", cancel)


# -- save -----------------------------------------------------------------------------------------


def name_problem(name: str, folder: str | os.PathLike[str], windows: bool | None = None) -> str:
    """Why a file or folder in ``folder`` cannot be called ``name``, as a sentence; empty when it can."""
    windows = os.name == "nt" if windows is None else windows
    if not name:
        return "Enter a file name."
    if name in (".", ".."):
        return f'"{name}" is not a file name.'
    separator = next((mark for mark in ("/", "\\" if windows else "/") if mark in name), "")
    if separator:
        return f'A file name cannot contain "{separator}".'
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        return "A file name cannot contain control characters."
    if windows:
        wrong = next((char for char in name if char in WINDOWS_FORBIDDEN), "")
        if wrong:
            return f'A file name cannot contain "{wrong}".'
        if name.endswith((".", " ")):
            return "A file name cannot end with a dot or a space."
        if name.split(".")[0].rstrip().upper() in WINDOWS_DEVICES:
            return f'"{name}" is a name Windows keeps for a device.'
    try:
        length = len(os.fsencode(name))
    except UnicodeError:
        return "This name has characters the disk cannot store."
    try:
        limit = os.pathconf(folder, "PC_NAME_MAX")
    except (AttributeError, OSError, ValueError):  # Windows has no pathconf; a folder may have gone
        limit = NAME_LIMIT
    if length > limit > 0:
        return f"This name is too long: {length} bytes, and the disk takes {limit}."
    return ""


def _types(filetypes: Iterable[Any]) -> list[tuple[str, tuple[str, ...]]]:
    """The (label, patterns) pairs of ``filetypes``, checked."""
    if isinstance(filetypes, str):
        raise ValueError(f"filetypes must be a list of file types, not {filetypes!r}")
    out = []
    for entry in dialogs._filetypes(filetypes):
        if len(entry) != 2:
            raise ValueError(f"filetypes must hold (label, patterns) pairs, not {entry!r}")
        label, patterns = entry
        parts = patterns.split() if isinstance(patterns, str) else list(patterns)
        if not str(label).strip() or not parts or not all(isinstance(part, str) and part for part in parts):
            raise ValueError(f"filetypes needs a label and at least one pattern in each pair, not {entry!r}")
        out.append((str(label), tuple(parts)))
    if not out:
        raise ValueError("filetypes must name at least one file type, not an empty list")
    return out


def _extension(patterns: Sequence[str]) -> str:
    """The extension a name of this type gets: that of the first pattern like ``*.txt``."""
    for pattern in patterns:
        tail = pattern[1:]
        if pattern.startswith("*.") and len(tail) > 1 and not any(char in tail for char in "*?["):
            return tail
    return ""


def _matches(name: str, patterns: Sequence[str]) -> bool:
    return any(pattern in ("*", "*.*") or fnmatch.fnmatchcase(name.casefold(), pattern.casefold()) for pattern in patterns)


def _writable(folder: Path) -> bool:
    return os.access(folder, os.W_OK | os.X_OK)


def _printable(name: str) -> str:
    """A name Tk can show, also when its bytes are not text."""
    return name.encode("utf-8", "replace").decode("utf-8")


class SaveDialog:
    """Ask where to save a file. ``execute()`` returns its ``pathlib.Path``, or None when cancelled.

    ``filetypes`` are ``(label, patterns)`` pairs or ``"Label|*.a *.b"`` texts; the first is chosen at the start.
    ``initialdir`` is the folder shown first (the current one when empty), ``initialfile`` the name offered."""

    def __init__(self, master: tk.Misc, title: str = "Save as", filetypes: Iterable[Any] = (("All files", "*.*"),),
                 initialdir: str | os.PathLike[str] = "", initialfile: str = "") -> None:
        if not isinstance(initialdir, str | os.PathLike):
            raise TypeError(f"initialdir must be a path, not {initialdir!r}")
        if not isinstance(initialfile, str):
            raise TypeError(f"initialfile must be text, not {initialfile!r}")
        if str(initialdir) and not Path(initialdir).expanduser().is_dir():
            raise ValueError(f"initialdir is not a folder: {str(initialdir)!r}")
        self.master, self.title, self.filetypes = master, str(title), _types(filetypes)
        self.initialdir, self.initialfile = str(initialdir), initialfile

    def start_folder(self) -> Path:
        if self.initialdir:
            return Path(os.path.abspath(Path(self.initialdir).expanduser()))
        try:
            return Path.cwd()
        except OSError:  # the current folder was deleted
            return Path.home()

    def execute(self) -> Path | None:
        window = _SaveWindow(self.master, self)
        window.popup()
        window.wait_window()
        return window.result


class _SaveWindow(dialogs._Modal):
    def __init__(self, master: tk.Misc, dialog: SaveDialog) -> None:
        super().__init__(master, dialog.title)
        self.dialog = dialog
        self.result: Path | None = None
        self.folder = dialog.start_folder()
        self._entries: list[tuple[str, bool]] = []  # the name and whether it is a folder, one for each row
        self._asking = self._double = self._repeated = False
        body, px = self.body, self.px
        if dialog.title:
            self.heading(body, dialog.title).pack(anchor="w", pady=(0, px(12)))

        bar = ttk.Frame(body)
        bar.pack(fill="x")
        self.up = press.IconButton(bar, "arrow_up", self.go_up, tooltip="Parent folder", kind="default")
        self.up.pack(side="left")
        self.new_folder = press.Button(bar, "New folder", self.make_folder, icon="folder")
        self.new_folder.pack(side="right")
        self.location = ttk.Label(bar, text="", wraplength=px(280), justify="left")
        self.location.pack(side="left", fill="x", expand=True, padx=px(8))

        panel = choosers._Panel(body, choosers._Choices, px(460), px(224), empty_text="Nothing to show")
        panel.pack(fill="x", pady=(px(8), 0))
        self.file_list = panel.rows
        self.file_list.on_move = self._moved
        self.file_list.on_pick = self._picked
        self.file_list.bind("<ButtonPress-1>", self._clicked, add="+")
        self.file_list.bind("<Double-Button-1>", self._double_clicked, add="+")
        self.file_list.listen("<Triple-Button-1>", self._clicked_again)  # Tk would take it for another double click
        for sequence in ("<Return>", "<KP_Enter>"):
            self.file_list.listen(sequence, lambda _event: self._activate(self.file_list.current))
        for sequence in ("<BackSpace>", "<Alt-Up>"):
            self.file_list.listen(sequence, lambda _event: self.go_up() or "break")

        self._hidden = tk.BooleanVar(self, False)
        self.hidden = toggles.Checkbox(body, "Show hidden files", variable=self._hidden)
        self.hidden.pack(anchor="w", pady=(px(6), 0))
        look.trace(self, self._hidden, self.refresh)

        form = ttk.Frame(body)
        form.pack(fill="x", pady=(px(8), 0))
        form.columnconfigure(1, weight=1)
        ttk.Label(form, text="File name").grid(row=0, column=0, sticky="w", padx=(0, px(16)), pady=px(4))
        self.name_field = fields.LabeledEntry(form, text=dialog.initialfile)
        self.name_field.grid(row=0, column=1, sticky="ew", pady=px(4))
        ttk.Label(form, text="File type").grid(row=1, column=0, sticky="w", padx=(0, px(16)), pady=px(4))
        labels = [f"{label} ({' '.join(patterns)})" for label, patterns in dialog.filetypes]
        self._kind = tk.StringVar(self, labels[0])
        self.kind = ttk.Combobox(form, textvariable=self._kind, values=labels, state="readonly")
        self.kind.grid(row=1, column=1, sticky="ew", pady=px(4))
        look.trace(self, self._kind, self.refresh)

        self.message = self.tint(ttk.Label(body, text=" ", wraplength=px(460), justify="left"), "danger")
        self.message.pack(anchor="w", pady=(px(6), 0))
        self.cancel_button, self.save = _button_row(self, ("Cancel", self.dismiss, "default"), ("Save", self.accept, "accent"))
        look.trace(self, self.name_field.variable, self._typed)
        _bind_closing(self, self.accept, self.dismiss)
        self.bind("<Alt-Up>", lambda _event: self.go_up())
        self.first_focus = self.name_field
        stem = os.path.splitext(dialog.initialfile)[0]
        self.name_field.selection_range(0, len(stem))  # typing replaces the name and keeps the extension
        self.name_field.icursor(len(stem))
        self.save.set_enabled(bool(dialog.initialfile.strip()))
        self.refresh()

    # -- the folder --------------------------------------------------------------------------------

    @property
    def patterns(self) -> tuple[str, ...]:
        return self.dialog.filetypes[max(0, self.kind.current())][1]

    def refresh(self) -> None:
        """Read the folder again: folders first, then the files of the chosen type."""
        folders: list[str] = []
        files: list[str] = []
        problem = ""
        try:
            with os.scandir(self.folder) as found:
                for entry in found:
                    if entry.name.startswith(".") and not self.hidden.value:
                        continue
                    try:
                        is_folder = entry.is_dir()
                    except OSError:  # a link that leads where we may not look
                        is_folder = False
                    if is_folder:
                        folders.append(entry.name)
                    elif _matches(entry.name, self.patterns):
                        files.append(entry.name)
        except OSError as error:
            problem = f"This folder cannot be read: {error.strerror or error}."
        self._entries = [(name, True) for name in sorted(folders, key=str.casefold)]
        self._entries += [(name, False) for name in sorted(files, key=str.casefold)]
        self.file_list.rows = [_printable(name) + ("/" if is_folder else "") for name, is_folder in self._entries]
        self.file_list.current = -1
        self.file_list.top = 0
        self.location.configure(text=_printable(str(self.folder)))
        self.up.set_enabled(self.folder.parent != self.folder)
        self.new_folder.set_enabled(_writable(self.folder))
        self._say(problem)

    def go(self, folder: Path) -> None:
        self.folder = folder
        self.refresh()

    def go_up(self) -> None:
        if self.folder.parent != self.folder:
            self.go(self.folder.parent)

    def _say(self, problem: str) -> None:
        self.message.configure(text=problem or " ")

    def _typed(self) -> None:
        self._say("")
        self.save.set_enabled(bool(self.name_field.value.strip()))

    # -- the list ----------------------------------------------------------------------------------

    def _offer(self, row: int) -> None:
        """Put the name of a file row in the name field."""
        if 0 <= row < len(self._entries) and not self._entries[row][1]:
            name = self._entries[row][0]
            if _printable(name) == name:
                self.name_field.value = name
            else:
                self._say("This file has a name that is not text, so it cannot be chosen.")

    def _moved(self, row: int) -> None:
        self._offer(row)

    def _clicked(self, _event: tk.Event) -> None:
        self._double = self._repeated = False  # a double click that ended on no row leaves nothing behind

    def _double_clicked(self, _event: tk.Event) -> None:
        self._double = True  # acted on at the release, or that release would pick a row of the next folder

    def _clicked_again(self, _event: tk.Event) -> str:
        self._repeated = True  # the third press and later ones: the list may show another folder by now
        return "break"

    def _picked(self, row: int) -> None:
        if self._repeated:
            return
        double, self._double = self._double, False
        if double:
            self._activate(row)
        else:
            self._offer(row)

    def _activate(self, row: int) -> str:
        if 0 <= row < len(self._entries):
            name, is_folder = self._entries[row]
            if is_folder:
                self.go(self.folder / name)
            elif _printable(name) == name:
                self.name_field.value = name
                self.accept()
        else:
            self.accept()
        return "break"

    # -- actions -----------------------------------------------------------------------------------

    def make_folder(self) -> None:
        if not self.new_folder.enabled:
            return
        name = dialogs.InputDialog(self, title="New folder", prompt="Folder name", required=True).execute()
        if name is None or not look.alive(self):
            return
        name = name.strip()
        problem = name_problem(name, self.folder) if name else "Enter a folder name."
        if not problem:
            try:
                (self.folder / name).mkdir()
            except FileExistsError:
                problem = f'"{name}" already exists.'
            except OSError as error:
                problem = f"The folder was not made: {error.strerror or error}."
        if problem:
            self._say(problem)
        else:
            self.go(self.folder / name)

    def _complete(self, name: str) -> bool:
        """Whether ``name`` is used as it is, with no extension added."""
        if os.path.splitext(name)[1] or name.startswith(".") or os.path.lexists(self.folder / name):
            return True
        return _matches(name, [pattern for pattern in self.patterns if pattern not in ("*", "*.*")])

    def accept(self) -> None:
        """Save under the typed name, open the typed folder, or say what is wrong."""
        if self._asking or self._closed:
            return
        typed_text = self.name_field.value
        name = typed_text.strip()
        if typed_text != name and os.path.lexists(os.path.join(self.folder, typed_text)):
            name = typed_text  # a file whose name starts or ends with a space
        if name:
            typed = os.path.expanduser(name) if name.startswith("~") else name
            path = os.path.normpath(os.path.join(self.folder, typed))
            if os.path.isdir(path):
                self.name_field.value = ""
                self.go(Path(path))
                return
        problem = name_problem(name, self.folder)
        if not problem and not self._complete(name):
            name += _extension(self.patterns)
            problem = name_problem(name, self.folder)
        target = self.folder / name
        if not problem:
            if not self.folder.is_dir():
                problem = "This folder no longer exists."
            elif not _writable(self.folder):
                problem = "You cannot save in this folder: it is not writable."
            elif os.path.isdir(target):
                problem = f'A folder called "{name}" is already here.'
            elif os.path.exists(target) and not os.access(target, os.W_OK):
                problem = f'"{name}" is read only.'
        if problem:
            self._say(problem)
            return
        if os.path.lexists(target):
            self._asking = True
            try:
                replace = dialogs.confirm(self, f'Replace "{name}"?', detail="The file exists. Its contents will be lost.",
                                          title="Replace file", ok="Replace", danger=True)
            finally:
                self._asking = False
            if not replace or not look.alive(self):
                return
        self.result = target
        self.dismiss()


# -- about ----------------------------------------------------------------------------------------


class AboutDialog:
    """Say what a program is. ``execute()`` shows the window and returns None when it is closed.

    ``picture`` is a ``tk.PhotoImage`` or the path of a PNG or GIF file; without one the ``icon`` (a name of
    ``icons.names()``) is drawn. ``credits`` is a text or a list of lines. ``website`` is an http, https or mailto
    address, opened only when its link is followed, with ``opener`` (``webbrowser.open`` unless given)."""

    def __init__(self, master: tk.Misc, name: str, version: str = "", description: str = "", copyright: str = "",
                 website: str = "", credits: str | Sequence[str] = "", licence: str = "",
                 picture: tk.PhotoImage | str | os.PathLike[str] | None = None, icon: str = "info",
                 opener: Callable[[str], Any] | None = None, title: str = "") -> None:
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"name must be the name of the program, not {name!r}")
        if website and not ctl.safe_url(website):
            raise ValueError(f"website must be an http, https or mailto address, not {website!r}")
        if not isinstance(credits, str | list | tuple):
            raise TypeError(f"credits must be text or a list of lines, not {credits!r}")
        if opener is not None and not callable(opener):
            raise TypeError(f"opener must be a function that takes an address, not {opener!r}")
        self.master, self.name, self.version = master, name.strip(), str(version)
        self.description, self.copyright, self.website = str(description), str(copyright), website
        self.credits = credits if isinstance(credits, str) else "\n".join(str(line) for line in credits)
        self.licence, self.opener = str(licence), opener
        self.title = str(title) or f"About {self.name}"
        self.icon = press.icon_name(icon, "icon") or "info"
        self.picture = self._load(picture)

    def _load(self, picture: Any) -> tk.PhotoImage | None:
        if picture is None:
            return None
        if not isinstance(picture, tk.PhotoImage):
            if not isinstance(picture, str | os.PathLike):
                raise TypeError(f"picture must be a PhotoImage or a path, not {picture!r}")
            try:
                picture = tk.PhotoImage(master=self.master, file=os.fspath(picture))
            except tk.TclError as error:
                raise ValueError(f"picture cannot be read as a PNG or GIF file: {error}") from None
        limit = look.px(self.master, PICTURE_SIZE)
        factor = math.ceil(max(picture.width(), picture.height()) / limit)
        return picture.subsample(factor) if factor > 1 else picture

    def execute(self) -> None:
        window = _AboutWindow(self.master, self)
        window.popup()
        window.restyle_text()  # the theme paints a new window as it opens it
        window.wait_window()


class _AboutWindow(dialogs._Modal):
    def __init__(self, master: tk.Misc, dialog: AboutDialog) -> None:
        super().__init__(master, dialog.title)
        self.dialog = dialog
        self.pages: dict[str, tk.Text] = {}
        self.boxes: dict[str, fieldbox.Edge] = {}
        self._bars: dict[str, ttk.Scrollbar] = {}
        self._role = "text_muted"
        px = self.px
        more = [(label, text) for label, text in (("Credits", dialog.credits), ("Licence", dialog.licence)) if text.strip()]
        self.book: ttk.Notebook | None = None
        if more:
            self.book = ttk.Notebook(self.body)
            self.book.pack(fill="both", expand=True)
            self.book.enable_traversal()
            first = ttk.Frame(self.book, padding=(0, px(16), 0, 0))
            self.book.add(first, text="About")
        else:
            first = ttk.Frame(self.body)
            first.pack(fill="both", expand=True)
        self._build_first(first)
        for label, text in more:
            self._build_text(label, text)

        self.message = ttk.Label(self.body, text=" ", wraplength=px(380), justify="left")
        self.message.pack(anchor="w", pady=(px(8), 0))
        self.copy, close = _button_row(self, ("Copy name and version", self.copy_name, "default"), ("Close", self.dismiss, "accent"))
        _bind_closing(self, self.dismiss, self.dismiss)
        self.first_focus = close
        self.restyle_text()

    def _build_first(self, page: ttk.Frame) -> None:
        dialog, px = self.dialog, self.px
        self.picture = dialog.picture
        self._icon = ttk.Label(page)
        if self.picture is not None:
            self._icon.configure(image=self.picture)
        self._icon.pack(pady=(0, px(12)))
        self.heading(page, dialog.name, 360).pack()
        lines = [(f"Version {dialog.version}" if dialog.version else "", "text_muted"), (dialog.description, "text"),
                 (dialog.copyright, "text_muted")]
        for number, (text, role) in enumerate(lines):
            if not text:
                continue
            label = ttk.Label(page, text=text, wraplength=px(360), justify="center")
            label.pack(pady=(px(6), 0))
            if number == 1:  # the description, which may be longer than the screen is high
                self.update_idletasks()
                if label.winfo_reqheight() > px(DESCRIPTION_HEIGHT):
                    label.destroy()
                    self._build_scrolled(page, "Description", text, width=44, height=8).pack(fill="x", pady=(px(6), 0))
                    continue
            self.tint(label, role)
        if dialog.website:
            wide = look.font(page, "TkDefaultFont").measure(dialog.website) + 2 * look.px(page, 3)  # as LinkLabel does
            link = buttons.LinkLabel(page, dialog.website, dialog.website, width=min(wide, px(360)))
            link.on_click = self._open
            link.pack(pady=(px(8), 0))

    def _build_text(self, label: str, content: str) -> None:
        assert self.book is not None
        px = self.px
        page = ttk.Frame(self.book, padding=(0, px(12), 0, 0))
        self.book.add(page, text=label)
        self._build_scrolled(page, label, content, width=50, height=12).pack(fill="both", expand=True)

    def _build_scrolled(self, page: ttk.Frame, label: str, content: str, width: int, height: int) -> tk.Frame:
        """A read-only text with a scroll bar in a field, ``width`` characters by ``height`` lines. The caller packs it."""
        px = self.px
        holder = tk.Frame(page, borderwidth=0, highlightthickness=0)
        holder.columnconfigure(0, weight=1)
        holder.rowconfigure(0, weight=1)
        self.boxes[label] = fieldbox.Edge(holder)
        text = tk.Text(holder, width=width, height=height, wrap="word", relief="flat", borderwidth=0, highlightthickness=0, padx=px(6), pady=px(4))
        text.insert("1.0", content)
        text.configure(state="disabled", cursor="arrow")
        bar = ttk.Scrollbar(holder, orient="vertical", command=text.yview, takefocus=0)
        text.grid(row=0, column=0, sticky="nsew", padx=px(4), pady=px(4))
        bar.grid(row=0, column=1, sticky="ns", padx=(0, px(4)), pady=px(4))
        text.configure(yscrollcommand=look.hide_when_not_needed(bar))
        moves = {"<Up>": ("scroll", -1, "units"), "<Down>": ("scroll", 1, "units"), "<Prior>": ("scroll", -1, "pages"),
                 "<Next>": ("scroll", 1, "pages"), "<Home>": ("moveto", 0), "<End>": ("moveto", 1)}
        for sequence, how in moves.items():
            text.bind(sequence, lambda _event, text=text, how=how: text.yview(*how) or "break")
        text.bind("<Tab>", lambda event: event.widget.tk_focusNext().focus_set() or "break")
        text.bind("<<PrevWindow>>", lambda event: event.widget.tk_focusPrev().focus_set() or "break")
        for sequence in ("<FocusIn>", "<FocusOut>"):
            text.bind(sequence, lambda _event: self.restyle_text(), add="+")
        self.pages[label], self._bars[label] = text, bar
        return holder

    def restyle_text(self) -> None:
        """Colour the parts that are neither ttk nor drawn controls."""
        if not look.alive(self):
            return
        palette = look.colours(self)
        try:
            focused = self.focus_get()
        except KeyError:  # the keyboard is in a drop-down list tkinter does not know
            focused = None
        for label, text in self.pages.items():
            text.master.configure(background=palette["surface"])  # type: ignore[call-arg]
            text.configure(background=palette["surface"], foreground=palette["text"], font=look.font(self),
                           selectbackground=palette["accent"], selectforeground=palette["accent_text"])
            self.boxes[label].paint(palette["surface"], *look.field_edge(self, palette, focused is text))
            fieldbox.paint_bar(self._bars[label], palette["surface"])
        if self.picture is None:
            self._drawn = icons.image(self, self.dialog.icon, self.px(48), palette["accent"])
            self._icon.configure(image=self._drawn)
        self.message.configure(foreground=palette[self._role])

    def _restyle(self) -> None:
        super()._restyle()
        self.restyle_text()

    def _say(self, text: str, role: str) -> None:
        self._role = role
        self.message.configure(text=text, foreground=look.colours(self)[role])

    def _open(self, address: str) -> None:
        try:
            opened = (self.dialog.opener or webbrowser.open)(address)
        except Exception:  # noqa: BLE001  # whatever stops the browser is reported and told
            self._root().report_callback_exception(*sys.exc_info())
            opened = False
        if look.alive(self):
            self._say(f"The browser could not be opened. The address is {address}" if opened is False else " ", "danger")

    def copy_name(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(f"{self.dialog.name} {self.dialog.version}".strip())
        self._say("Copied to the clipboard.", "text_muted")


# -- page setup -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class PageSetup:
    """Paper, direction and margins. Lengths are millimetres; see the module text."""

    paper: str = "A4"
    landscape: bool = False
    margins: tuple[float, float, float, float] = (20.0, 20.0, 20.0, 20.0)
    custom: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        if self.paper not in (*PAPERS, CUSTOM):
            raise ValueError(f"paper must be one of {', '.join((*PAPERS, CUSTOM))}, not {self.paper!r}")
        custom = None
        if self.paper == CUSTOM:
            try:
                custom = tuple(ctl.number(side, "custom") for side in self.custom)  # type: ignore[union-attr]
            except TypeError:
                custom = ()
            if len(custom) != 2 or not all(SMALLEST_SIDE <= side <= LARGEST_SIDE for side in custom):
                raise ValueError(f"custom must be a width and a height from {_shown(SMALLEST_SIDE)} to {LARGEST_SIDE:.0f} mm, not {self.custom!r}")
            if custom[0] > custom[1]:  # pdf.page_size would keep it wide in both directions
                raise ValueError(f"custom must be upright, the width not more than the height, not {self.custom!r}; "
                                 "set landscape=True for a wide page")
        object.__setattr__(self, "custom", custom)  # a named paper has no size of its own
        object.__setattr__(self, "landscape", bool(self.landscape))
        if not isinstance(self.margins, list | tuple) or len(self.margins) != 4:
            raise ValueError(f"margins must be four lengths (left, top, right, bottom), not {self.margins!r}")
        margins = tuple(ctl.number(edge, "margins") for edge in self.margins)
        if min(margins) < 0:
            raise ValueError(f"margins must be 0 or more, not {self.margins!r}")
        object.__setattr__(self, "margins", margins)
        width, height = pdf.page_size(self._paper_points(), self.landscape)
        left, top, right, bottom = (pdf.mm(edge) for edge in margins)
        if width - left - right < LEAST_AREA or height - top - bottom < LEAST_AREA:  # the rule of print_layout.Document
            raise ValueError(f"margins {margins} leave no room for the text on this page")

    def _paper_points(self) -> str | tuple[float, float]:
        return self.paper if self.custom is None else (pdf.mm(self.custom[0]), pdf.mm(self.custom[1]))

    @property
    def page_size(self) -> tuple[float, float]:
        """Width and height of the page in millimetres, turned when it is landscape."""
        width, height = pdf.page_size(self._paper_points(), self.landscape)
        return _millimetres(width), _millimetres(height)

    def apply(self, document: Document) -> Document:
        """Give a document this paper, direction and margins."""
        return document.setup(self._paper_points(), self.landscape, tuple(pdf.mm(edge) for edge in self.margins))


class PageSetupDialog:
    """Ask for paper, direction and margins. ``execute()`` returns a ``PageSetup``, or None when cancelled."""

    def __init__(self, master: tk.Misc, setup: PageSetup | None = None, title: str = "Page setup") -> None:
        if setup is not None and not isinstance(setup, PageSetup):
            raise TypeError(f"setup must be a PageSetup, not {setup!r}")
        self.master, self.setup, self.title = master, setup or PageSetup(), str(title)

    def execute(self) -> PageSetup | None:
        window = _PageWindow(self.master, self)
        window.popup()
        window.wait_window()
        return window.result


class _Preview(ctl.Control):
    """The page to scale on a grey ground, with a dashed line where the margins are."""

    default_size = (180, 220)
    focusable = False

    def __init__(self, master: tk.Misc) -> None:
        self.size: tuple[float, float] = (210.0, 297.0)
        self.edges: tuple[float, float, float, float] | None = None
        super().__init__(master)

    def show(self, size: tuple[float, float], edges: tuple[float, float, float, float] | None) -> None:
        """A page of ``size`` millimetres; ``edges`` None draws no margins."""
        self.size, self.edges = size, edges
        self.invalidate()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self.round_rect(0, 0, width, height, self.px(8), fill=palette["window"] if self.classic else palette["surface_alt"], relief="sunken")
        room = self.px(14)
        wide, high = self.size
        scale = min((width - 2 * room) / wide, (height - 2 * room) / high)
        left, top = (width - wide * scale) / 2, (height - high * scale) / 2
        right, bottom = left + wide * scale, top + high * scale
        self.create_rectangle(left, top, right, bottom, fill=palette["surface"], outline=palette["border"], tags="page")
        if self.edges is not None:
            a, b, c, d = (edge * scale for edge in self.edges)
            self.create_rectangle(left + a, top + b, right - c, bottom - d, outline=palette["accent"], dash=(3, 2), tags="margins")


class _PageWindow(dialogs._Modal):
    def __init__(self, master: tk.Misc, dialog: PageSetupDialog) -> None:
        super().__init__(master, dialog.title)
        self.result: PageSetup | None = None
        given = self._given = dialog.setup
        body, px = self.body, self.px
        if dialog.title:
            self.heading(body, dialog.title).pack(anchor="w", pady=(0, px(14)))
        top = ttk.Frame(body)
        top.pack(fill="both")
        form = ttk.Frame(top)
        form.pack(side="left", anchor="n")
        self.preview = _Preview(top)
        self.preview.pack(side="right", anchor="n", padx=(px(20), 0))

        self._names = (*PAPERS, CUSTOM)
        labels = ["{} ({:.0f} \u00d7 {:.0f} mm)".format(name, *map(_millimetres, pdf.PAGE_SIZES[name])) for name in PAPERS] + [CUSTOM]
        self._paper = tk.StringVar(self, labels[self._names.index(given.paper)])
        self._way = tk.StringVar(self, "landscape" if given.landscape else "portrait")
        ttk.Label(form, text="Paper").grid(row=0, column=0, sticky="w", padx=(0, px(12)), pady=px(4))
        self.paper = ttk.Combobox(form, textvariable=self._paper, values=labels, state="readonly", width=24)
        self.paper.grid(row=0, column=1, columnspan=3, sticky="ew", pady=px(4))

        def field(text: str, row: int, column: int, value: str) -> fields.LabeledEntry:
            ttk.Label(form, text=text).grid(row=row, column=column, sticky="w", padx=(px(12) if column else 0, px(12)), pady=px(4))
            made = fields.LabeledEntry(form, text=value, suffix="mm", clear_button=False, justify="right", width=7)
            made.grid(row=row, column=column + 1, sticky="ew", pady=px(4))
            return made

        self._custom = [_shown(side) for side in given.custom] if given.custom else None
        width, height = given.custom or self._named(given.paper)
        self.width = field("Width", 1, 0, _shown(width))
        self.height = field("Height", 1, 2, _shown(height))
        ttk.Label(form, text="Direction").grid(row=2, column=0, sticky="w", padx=(0, px(12)), pady=px(4))
        ways = ttk.Frame(form)
        ways.grid(row=2, column=1, columnspan=3, sticky="w", pady=px(4))
        self.ways = [toggles.Radio(ways, way.capitalize(), way, self._way) for way in ("portrait", "landscape")]
        for number, radio in enumerate(self.ways):
            radio.pack(side="left", padx=(px(16) if number else 0, 0))
        ttk.Label(form, text="Margins", font=look.font(self, weight="bold")).grid(row=3, column=0, columnspan=4, sticky="w", pady=(px(10), px(2)))
        self.margins = [field(side.capitalize(), 4 + number // 2, 2 * (number % 2), _shown(given.margins[number]))
                        for number, side in enumerate(SIDES)]
        self._margins_before = [made.value for made in self.margins]

        self.message = self.tint(ttk.Label(body, text=" ", wraplength=px(480), justify="left"), "danger")
        self.message.pack(anchor="w", pady=(px(8), 0))
        _cancel, self.ok = _button_row(self, ("Cancel", self.dismiss, "default"), ("OK", self.accept, "accent"))
        _bind_closing(self, self.accept, self.dismiss)
        self.first_focus = self.paper
        self._shown_paper = given.paper
        self._open_custom()
        look.trace(self, self._paper, self._paper_chosen)
        for variable in (self._way, self.width.variable, self.height.variable, *(made.variable for made in self.margins)):
            look.trace(self, variable, self.check)
        self.check()

    @staticmethod
    def _named(paper: str) -> tuple[float, float]:
        width, height = pdf.PAGE_SIZES[paper if paper in PAPERS else "A4"]
        return _millimetres(width), _millimetres(height)

    @property
    def chosen_paper(self) -> str:
        return self._names[self.paper.current()]

    def _open_custom(self) -> None:
        for made in (self.width, self.height):
            made.configure(state="normal" if self.chosen_paper == CUSTOM else "disabled")

    def _paper_chosen(self) -> None:
        before, now = self._shown_paper, self.chosen_paper
        self._shown_paper = now
        if before == CUSTOM and now != CUSTOM:
            self._custom = [self.width.value, self.height.value]
        texts = self._custom if now == CUSTOM else [_shown(side) for side in self._named(now)]
        if texts is not None:
            self.width.value, self.height.value = texts
        self._open_custom()
        self.check()

    def _length(self, made: fields.LabeledEntry, name: str, exact: float | None) -> float:
        """The millimetres in a field; ``exact`` is the value behind a text that was not touched."""
        if exact is not None:
            return exact
        try:
            value = float(made.value.strip().replace(",", "."))
        except ValueError:
            raise ValueError(f"{name}: enter a number of millimetres.") from None
        if not 0 <= value <= LARGEST_SIDE:  # also refuses nan
            raise ValueError(f"{name}: enter from 0 to {LARGEST_SIDE:.0f} mm.")
        return value

    def _size(self) -> tuple[float, float] | None:
        """The custom size in the fields, or None for a named paper."""
        if self.chosen_paper != CUSTOM:
            return None
        sides = []
        for number, (made, name) in enumerate(((self.width, "Width"), (self.height, "Height"))):
            old = self._given.custom
            side = self._length(made, name, old[number] if old and made.value == _shown(old[number]) else None)
            if side < SMALLEST_SIDE:
                raise ValueError(f"{name}: enter at least {_shown(SMALLEST_SIDE)} mm.")
            sides.append(side)
        if sides[0] > sides[1]:
            raise ValueError("Width cannot be more than Height. For a wide page, choose Landscape.")
        return sides[0], sides[1]

    def read(self) -> PageSetup:
        """The values as they stand; ValueError says what is wrong."""
        custom = self._size()
        edges = [self._length(made, side.capitalize(), old if made.value == before else None)
                 for made, side, old, before in zip(self.margins, SIDES, self._given.margins, self._margins_before)]
        try:
            return PageSetup(self.chosen_paper, self._way.get() == "landscape", (edges[0], edges[1], edges[2], edges[3]), custom)
        except ValueError:
            raise ValueError("These margins leave no room for the text on this paper.") from None

    def check(self) -> PageSetup | None:
        """Show what is wrong and what the page looks like; the values when they are right."""
        found, problem = None, ""
        try:
            found = self.read()
        except ValueError as error:
            problem = str(error)
        self.message.configure(text=problem or " ")
        self.ok.set_enabled(found is not None)
        if found is not None:
            self.preview.show(found.page_size, found.margins)
        else:
            try:  # the paper may be right while a margin is not: show it without margins
                size = PageSetup(self.chosen_paper, self._way.get() == "landscape", (0, 0, 0, 0), self._size()).page_size
            except ValueError:
                size = self.preview.size
            self.preview.show(size, None)
        return found

    def accept(self) -> None:
        found = self.check()
        if found is not None:
            self.result = found
            self.dismiss()


__all__ = ["AboutDialog", "PageSetup", "PageSetupDialog", "SaveDialog", "name_problem"]
