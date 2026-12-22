"""FindReplace: a find and replace window for a Text or CodeEditor of your own program. Standard library only.

    self.find = find.FindReplace(self, attach_to=self.text1)     # Ctrl+F, Ctrl+H and F3 work in the form
    self.find.show()                  # the window; show(replace=True) opens it with the replace row
    self.find.query = "colour"; self.find.replacement = "color"
    self.find.find_next(); self.find.replace_all()      # the same actions, without the window

Options: match case, whole word, regular expression (Python syntax; ``\\1`` and ``\\g<name>`` work in the
replacement) and wrap around. A bad expression is reported in the window and changes nothing. Matches of
zero length (``^`` or ``a*``) are skipped. Replace all edits the text from the end towards the start, so
tags and marks before each match stay where they are, and it is one undo step: for a Text with Tk's own
undo it is bracketed by undo separators; for a text an ``UndoManager`` follows (``undo``), the manager
records one "Replace all" step. A read-only text is searched but not changed. The expression engine has no
time limit, so a pattern with catastrophic backtracking on a very large text blocks the window until it
ends, as it would anywhere else in Python. Tk thread only.
"""

from __future__ import annotations

import re
import tkinter as tk
from tkinter import ttk
from typing import Any

from . import look
from . import theme as theme_api

OBJECT = "\ufffc"  # Unicode's stand-in for an embedded object


class FindError(ValueError):
    """The search cannot run; the message says why (a bad regular expression, an empty query)."""


def build_pattern(query: str, match_case: bool = False, whole_word: bool = False, regex: bool = False) -> re.Pattern[str]:
    """The compiled search for ``query``; FindError when it is empty or not a valid expression."""
    if not query:
        raise FindError("Type something to find.")
    source = query if regex else re.escape(query)
    if whole_word:
        source = rf"(?<!\w)(?:{source})(?!\w)"
    try:
        return re.compile(source, 0 if match_case else re.IGNORECASE | re.UNICODE)
    except re.error as error:
        raise FindError(f"Not a valid regular expression: {error}") from None
    except (RecursionError, OverflowError):
        raise FindError("The expression is too complicated.") from None


def text_widget(widget: Any) -> tk.Text:
    """The ``tk.Text`` of a Text or of a CodeEditor (which holds one in ``.text``)."""
    inner = widget if isinstance(widget, tk.Text) else getattr(widget, "text", None)
    if not isinstance(inner, tk.Text):
        raise TypeError(f"FindReplace works on a Text or a CodeEditor, not a {type(widget).__name__}")
    return inner


class Searcher:
    """Finds and replaces in one text widget. No window; the dialog and the keys both use it."""

    def __init__(self, widget: Any, undo: Any = None) -> None:
        self.text = text_widget(widget)
        self.undo = undo

    # -- positions ---------------------------------------------------------------------

    def _units(self, prefix: str) -> int:
        """How many characters Tk counts in ``prefix`` (Tcl 8.6 counts a character beyond U+FFFF as two)."""
        if prefix.isascii() or max(prefix, default="\0") < "\U00010000":
            return len(prefix)
        return int(self.text.tk.call("string", "length", prefix))

    def _index(self, content: str, offset: int) -> str:
        line = content.count("\n", 0, offset)
        start = content.rfind("\n", 0, offset) + 1
        return f"{line + 1}.{self._units(content[start:offset])}"

    def _offset(self, content: str, index: str) -> int:
        """The character position in ``content`` of a Tk index (the inverse of ``_index``)."""
        line, _, column = self.text.index(index).partition(".")
        lines = content.split("\n")
        row = lines[min(int(line) - 1, len(lines) - 1)]
        before = sum(len(item) + 1 for item in lines[: int(line) - 1])
        wanted, used = int(column), 0
        for position, char in enumerate(row):
            if used >= wanted:
                return before + position
            used += self._units(char)
        return before + len(row)

    def _content(self) -> str:
        text = self.text
        if not text.image_names() and not text.window_names():
            return text.get("1.0", "end-1c")
        # Tk indices count an embedded image or window as one character, but ``get`` leaves it out.
        parts = text.dump("1.0", "end-1c", text=True, image=True, window=True)
        return "".join(value if kind == "text" else OBJECT for kind, value, _index in parts)

    # -- finding -------------------------------------------------------------------------

    def find(self, pattern: re.Pattern[str], forward: bool = True, wrap: bool = True) -> tuple[str, str] | None:
        """Select the next (or previous) match after the selection or the cursor; None when there is none."""
        content = self._content()
        if self.text.tag_ranges("sel"):
            anchor = self.text.index("sel.last" if forward else "sel.first")
        else:
            anchor = self.text.index("insert")
        position = self._offset(content, anchor)
        matches = [m for m in pattern.finditer(content) if m.end() > m.start()]
        chosen = None
        if forward:
            chosen = next((m for m in matches if m.start() >= position), None)
            if chosen is None and wrap and matches:
                chosen = matches[0]
        else:
            chosen = next((m for m in reversed(matches) if m.end() <= position), None)
            if chosen is None and wrap and matches:
                chosen = matches[-1]
        if chosen is None:
            return None
        start, end = self._index(content, chosen.start()), self._index(content, chosen.end())
        self.select(start, end)
        return start, end

    def select(self, start: str, end: str) -> None:
        self.text.tag_remove("sel", "1.0", "end")
        self.text.tag_add("sel", start, end)
        self.text.mark_set("insert", end)
        self.text.see(start)

    def count(self, pattern: re.Pattern[str]) -> int:
        return sum(1 for m in pattern.finditer(self._content()) if m.end() > m.start())

    # -- replacing -----------------------------------------------------------------------

    def _writable(self) -> None:
        if str(self.text.cget("state")) == "disabled":
            raise FindError("The text is read only.")

    @staticmethod
    def _expand(match: re.Match[str], replacement: str, regex: bool) -> str:
        if not regex:
            return replacement
        try:
            return match.expand(replacement)
        except (re.error, IndexError) as error:
            raise FindError(f"Not a valid replacement: {error}") from None

    def replace_selection(self, pattern: re.Pattern[str], replacement: str, regex: bool = False) -> bool:
        """Replace the selection when it is a match; False when it is not (or nothing is selected)."""
        self._writable()
        if not self.text.tag_ranges("sel"):
            return False
        content = self._content()
        start = self._offset(content, "sel.first")
        end = self._offset(content, "sel.last")
        # Not ``fullmatch(content, start, end)``: its end position hides the text after it from look-arounds.
        match = next((m for m in pattern.finditer(content) if m.span() == (start, end)), None) if start < end else None
        if match is None:
            return False
        text = self._expand(match, replacement, regex)
        first = self.text.index("sel.first")
        self.text.delete("sel.first", "sel.last")
        self.text.insert(first, text)
        self.text.mark_set("insert", f"{first}+{len(text)}c")
        self.text.tag_remove("sel", "1.0", "end")
        self._sync("Replace")
        return True

    def replace_all(self, pattern: re.Pattern[str], replacement: str, regex: bool = False) -> int:
        """Replace every match as one undo step; the number of replacements."""
        self._writable()
        content = self._content()
        matches = [m for m in pattern.finditer(content) if m.end() > m.start()]
        if not matches:
            return 0
        pieces = [self._expand(m, replacement, regex) for m in matches]  # all checked before anything changes
        text = self.text
        separators = bool(text.cget("undo"))
        auto = text.cget("autoseparators") if separators else None
        if separators:
            text.configure(autoseparators=False)
            text.edit_separator()
        try:
            for match, piece in zip(reversed(matches), reversed(pieces), strict=True):
                start, end = self._index(content, match.start()), self._index(content, match.end())
                text.delete(start, end)
                text.insert(start, piece)
        finally:
            if separators:
                text.edit_separator()
                text.configure(autoseparators=auto)
        text.tag_remove("sel", "1.0", "end")
        self._sync("Replace all")
        return len(matches)

    def _sync(self, name: str) -> None:
        if self.undo is not None:
            self.undo.sync(self.text, name)


class FindReplace:
    """The component: a window and the actions behind it. See the module text."""

    def __init__(self, master: tk.Misc, name: str = "", match_case: bool = False, whole_word: bool = False,
                 regex: bool = False, wrap: bool = True, bind_keys: bool = True, attach_to: Any = "", undo: Any = "") -> None:
        self.master, self.name = master, name
        self.match_case, self.whole_word, self.regex, self.wrap = bool(match_case), bool(whole_word), bool(regex), bool(wrap)
        self._attached: Any = None
        self._undo: Any = None
        self._window: tk.Toplevel | None = None
        self._query = self._replacement = ""
        self._bind_keys = bool(bind_keys)
        self._text_keys: list[tuple[tk.Text, str, str]] = []
        self.status = ""
        if bind_keys:
            window = master.winfo_toplevel()
            window.bind("<Control-f>", lambda _e: self._key(False), add="+")
            window.bind("<Control-h>", lambda _e: self._key(True), add="+")
            window.bind("<F3>", lambda _e: self._key_find(True), add="+")
            window.bind("<Shift-F3>", lambda _e: self._key_find(False), add="+")
        if undo and not isinstance(undo, str):
            self.undo = undo
        if attach_to and not isinstance(attach_to, str):
            self.attach_to = attach_to

    # -- what is searched ----------------------------------------------------------------

    @property
    def attach_to(self) -> Any:
        return self._attached

    @attach_to.setter
    def attach_to(self, widget: Any) -> None:
        text = None if isinstance(widget, str) or widget is None else text_widget(widget)  # refuses anything else
        for bound, sequence, identifier in self._text_keys:
            look.unbind(bound, sequence, identifier)
        self._text_keys = []
        self._attached = None if text is None else widget
        if text is not None and self._bind_keys:
            # Tk's own Text keys (Ctrl+H deletes, Ctrl+F drops the selection) run before the window's bindings.
            for sequence, replace in (("<Control-f>", False), ("<Control-h>", True)):
                handler = text.bind(sequence, lambda _e, replace=replace: self._key(replace), add="+")
                self._text_keys.append((text, sequence, handler))

    @property
    def undo(self) -> Any:
        return self._undo

    @undo.setter
    def undo(self, manager: Any) -> None:
        self._undo = None if isinstance(manager, str) else manager

    def _searcher(self) -> Searcher:
        if self._attached is None:
            raise FindError("There is no text to search: set attach_to.")
        return Searcher(self._attached, self._undo)

    def _pattern(self) -> re.Pattern[str]:
        return build_pattern(self.query, self.match_case, self.whole_word, self.regex)

    # -- state shared with the window ---------------------------------------------------------------

    @property
    def query(self) -> str:
        """What is searched for: the window's field while it is open."""
        return self._vars["find"].get() if self._window is not None else self._query

    @query.setter
    def query(self, text: str) -> None:
        self._query = text
        if self._window is not None:
            self._vars["find"].set(text)

    @property
    def replacement(self) -> str:
        return self._vars["replace"].get() if self._window is not None else self._replacement

    @replacement.setter
    def replacement(self, text: str) -> None:
        self._replacement = text
        if self._window is not None:
            self._vars["replace"].set(text)

    def _say(self, message: str) -> None:
        self.status = message
        if self._window is not None:
            self._vars["status"].set(message)

    # -- the actions ----------------------------------------------------------------------------

    def find_next(self, forward: bool = True) -> bool:
        """Select the next match; False (and a message in ``status``) when there is none."""
        try:
            found = self._searcher().find(self._pattern(), forward, self.wrap)
        except FindError as error:
            self._say(str(error))
            return False
        self._say("" if found else "Not found.")
        return found is not None

    def find_previous(self) -> bool:
        return self.find_next(False)

    def replace(self) -> bool:
        """Replace the selected match and select the next one."""
        try:
            searcher, pattern = self._searcher(), self._pattern()
            if not searcher.replace_selection(pattern, self.replacement, self.regex):
                return self.find_next()
        except FindError as error:
            self._say(str(error))
            return False
        self._say("Replaced.")
        searcher.find(pattern, True, self.wrap)
        return True

    def replace_all(self) -> int:
        try:
            count = self._searcher().replace_all(self._pattern(), self.replacement, self.regex)
        except FindError as error:
            self._say(str(error))
            return 0
        self._say(f"{count} replaced." if count else "Not found.")
        return count

    # -- the window -----------------------------------------------------------------------------------

    def _key(self, replace: bool) -> str:
        self.show(replace=replace)
        return "break"

    def _key_find(self, forward: bool) -> str:
        self.find_next(forward)
        return "break"

    def show(self, replace: bool = False) -> None:
        """Open the find window (or bring it forward); ``replace`` shows the replace row too."""
        if self._window is not None and self._window.winfo_exists():
            self._window.deiconify()
            self._window.lift()
            self._show_replace(replace or self._replace_visible)
            self._entries["find"].focus_set()
            return
        self._open(replace)

    _replace_visible = False

    def _open(self, replace: bool) -> None:
        theme = theme_api.get(self.master) if theme_api is not None else None
        px = theme.px if theme is not None else (lambda value: value)
        window = tk.Toplevel(self.master)
        window.title("Find and replace")
        window.resizable(False, False)
        owner = self.master.winfo_toplevel()
        if owner.winfo_viewable():
            window.transient(owner)
        if theme is not None:
            theme.bind(window, background="window")
        body = ttk.Frame(window, padding=px(16))
        body.pack(fill="both", expand=True)
        selected = ""
        if self._attached is not None:
            inner = text_widget(self._attached)
            if inner.tag_ranges("sel"):
                selected = inner.get("sel.first", "sel.last")
        self._vars = {
            "find": tk.StringVar(master=window, value=selected.split("\n")[0] if selected else self.query),
            "replace": tk.StringVar(master=window, value=self.replacement),
            "status": tk.StringVar(master=window, value=self.status),
            "case": tk.BooleanVar(master=window, value=self.match_case),
            "word": tk.BooleanVar(master=window, value=self.whole_word),
            "regex": tk.BooleanVar(master=window, value=self.regex),
            "wrap": tk.BooleanVar(master=window, value=self.wrap),
        }
        self._window = window
        self._entries: dict[str, ttk.Entry] = {}
        ttk.Label(body, text="Find").grid(row=0, column=0, sticky="w", padx=(0, px(12)), pady=(0, px(8)))
        self._entries["find"] = ttk.Entry(body, textvariable=self._vars["find"], width=42)
        self._entries["find"].grid(row=0, column=1, columnspan=2, sticky="ew", pady=(0, px(8)))
        self._replace_label = ttk.Label(body, text="Replace with")
        self._replace_label.grid(row=1, column=0, sticky="w", padx=(0, px(12)), pady=(0, px(8)))
        self._entries["replace"] = ttk.Entry(body, textvariable=self._vars["replace"], width=42)
        self._entries["replace"].grid(row=1, column=1, columnspan=2, sticky="ew", pady=(0, px(8)))
        options = ttk.Frame(body)
        options.grid(row=2, column=1, columnspan=2, sticky="w", pady=(px(4), px(8)))
        for text, key in (("Match case", "case"), ("Whole word", "word"), ("Regular expression", "regex"), ("Wrap around", "wrap")):
            check = ttk.Checkbutton(options, text=text, variable=self._vars[key], command=self._options_changed)
            check.pack(side="left", padx=(0, px(16)))
        status = ttk.Label(body, textvariable=self._vars["status"], wraplength=px(380))
        if theme is not None:
            theme.bind(status, foreground="text_muted")
        status.grid(row=3, column=1, columnspan=2, sticky="w", pady=(0, px(8)))
        buttons = ttk.Frame(body)
        buttons.grid(row=4, column=0, columnspan=3, sticky="ew")
        accent = {"style": "Accent.TButton"} if theme is not None else {}
        self._buttons = {
            "previous": ttk.Button(buttons, text="Previous", command=self.find_previous),
            "next": ttk.Button(buttons, text="Find next", command=self.find_next, default="active", **accent),
            "replace": ttk.Button(buttons, text="Replace", command=self.replace),
            "all": ttk.Button(buttons, text="Replace all", command=self.replace_all),
            "close": ttk.Button(buttons, text="Close", command=self.close),
        }
        self._gap = px(8)
        for button in self._buttons.values():
            button.bind("<Return>", self._button_return)
        self._buttons["close"].pack(side="left")
        self._buttons["next"].pack(side="right", padx=(self._gap, 0))
        self._buttons["previous"].pack(side="right", padx=(self._gap, 0))
        body.columnconfigure(1, weight=1)
        window.bind("<Return>", lambda _e: self.find_next())
        window.bind("<Shift-Return>", lambda _e: self.find_previous())
        window.bind("<Escape>", lambda _e: self.close())
        window.protocol("WM_DELETE_WINDOW", self.close)
        self._show_replace(replace)
        if theme is not None:
            theme.apply(window)
        self._entries["find"].focus_set()
        self._entries["find"].selection_range(0, "end")

    def _show_replace(self, visible: bool) -> None:
        self._replace_visible = visible
        for widget in (self._replace_label, self._entries["replace"]):
            widget.grid() if visible else widget.grid_remove()
        for name in ("all", "replace"):  # to the left of Previous, in the order Replace, Replace all
            if visible:
                self._buttons[name].pack(side="right", padx=(self._gap, 0))
            else:
                self._buttons[name].pack_forget()

    @staticmethod
    def _button_return(event: tk.Event) -> str | None:
        """Enter presses the focused button instead of finding; Shift+Enter still finds the previous match."""
        if event.state & 0x1:
            return None
        event.widget.invoke()
        return "break"

    def _options_changed(self) -> None:
        self.match_case, self.whole_word = self._vars["case"].get(), self._vars["word"].get()
        self.regex, self.wrap = self._vars["regex"].get(), self._vars["wrap"].get()

    def close(self) -> None:
        self._query, self._replacement = self.query, self.replacement
        window, self._window = self._window, None
        if window is not None:
            try:
                window.destroy()
            except tk.TclError:
                pass


__all__ = ["FindError", "FindReplace", "Searcher", "build_pattern", "text_widget"]
