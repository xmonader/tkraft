"""CodeEditor: a Text for Python source with line numbers, highlighting, auto indent and bracket matching.

    editor = CodeEditor(parent, value="def f(x):\n    return (x + 1)\n")
    editor.value                      # the source
    editor.on_change = lambda text: ...

    editor.set_markers([Marker(2, 11, 12, "error", "x is not defined")])
    editor.completer = lambda context: ["alpha", Completion("beta", "function", "beta(x)")]
    editor.fold(1); editor.unfold_all()
    query = CodeEditor(parent, highlighter=SQL)

Tab indents (a selection indents every line it touches), Shift+Tab dedents, Enter keeps the indentation of
the line and adds one level after a colon. The line the cursor is on is shaded, and the bracket next to the
cursor is joined with its partner (a bracket with no partner is shown in the error colour). Brackets inside
strings and comments are ignored.

Ctrl+Space opens a list of suggestions, and so does typing (``complete_after`` letters, 0 for never). Ctrl+Shift+[ folds the lines
under the cursor and Ctrl+Shift+] opens them, as do the arrows beside the text; going to a hidden line opens it. F8 and Shift+F8 go to the
next and the previous marker. Ctrl+/ comments lines, Alt+Up and Alt+Down move them and Ctrl+D doubles them.

``highlighter``, ``folder`` and ``completer`` are hooks for other languages: see ``code_language`` and ``code_complete``. An error in one of
them goes to the application's ``report_callback_exception``, once for as long as it stays the same, and typing goes on.
Work after a key press covers the changed lines and those in view, not the document. Only ``on_change``, which gets the whole
text, costs more in a longer document.
Only the standard library is used. Colours follow the project's theme and flip with light and dark.
"""

from __future__ import annotations

import bisect
import contextlib
import io
import keyword
import re
import sys
import tkinter as tk
import tokenize
from collections.abc import Callable, Iterable, Iterator
from tkinter import ttk
from typing import Any

from . import code_margin as margin
from . import ctl as ctl
from . import fieldbox as fieldbox
from . import icons as icons
from . import look as look
from . import paint as paint
from . import tooltip as tooltip
from . import value as values
from .code_buffer import Buffer, Change, Place, from_tk, to_tk
from .code_complete import Completer, Completion, CompletionContext, Suggestions, python_completer, word_completer
from .code_fold import Folds
from .code_language import BUILTINS, JSON, PYTHON, SQL, Folder, Highlighter, RegexHighlighter, python_folds
from .code_marker import KINDS, Marker, Markers
from .code_paint import AT_ONCE, TAGS, Painter

PAIRS = {"(": ")", "[": "]", "{": "}"}
CLOSERS = {value: key for key, value in PAIRS.items()}
SYNTAX_LIGHT = {"keyword": "#0033b3", "builtin": "#00627a", "string": "#067d17", "comment": "#8c8c8c", "number": "#1750eb", "definition": "#8a2be2", "decorator": "#9e880d"}
SYNTAX_DARK = {"keyword": "#cf8e6d", "builtin": "#56a8f5", "string": "#6aab73", "comment": "#7a7e85", "number": "#2aacb8", "definition": "#ffc66d", "decorator": "#bbb529"}
BRACKET = re.compile(r"[()\[\]{}]")
NEAR, FAR = 60, 2000  # lines around the cursor in which a bracket is matched: tried first, and at most
STRING_OR_COMMENT = re.compile(r"""('(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")|#.*""")

Span = tuple[str, int, int, int, int]  # tag, start line, start column, end line, end column


def highlight_spans(source: str) -> tuple[list[Span], bool]:
    """Spans to colour and whether all of ``source`` could be read (False after a tokenizing error).
    This reads a whole Python source at once; the editor itself colours line by line with ``PYTHON``."""
    spans: list[Span] = []
    previous = ""
    at_line_start = False  # the name right after a decorator @
    complete = True
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            tag = ""
            if token.type == tokenize.NAME:
                if previous in {"def", "class"}:
                    tag = "definition"
                elif at_line_start and not keyword.iskeyword(token.string):
                    tag = "decorator"
                elif keyword.iskeyword(token.string):
                    tag = "keyword"
                elif token.string in BUILTINS:
                    tag = "builtin"
            elif token.type == tokenize.STRING or token.type == getattr(tokenize, "FSTRING_START", -1) or token.type == getattr(tokenize, "FSTRING_MIDDLE", -1) or token.type == getattr(tokenize, "FSTRING_END", -1):
                tag = "string"
            elif token.type == tokenize.COMMENT:
                tag = "comment"
            elif token.type == tokenize.NUMBER:
                tag = "number"
            elif token.type == tokenize.OP and token.string == "@" and token.line[: token.start[1]].strip() == "":
                tag = "decorator"
            at_line_start = tag == "decorator" and token.type == tokenize.OP
            if tag:
                spans.append((tag, token.start[0], token.start[1], token.end[0], token.end[1]))
            if token.type not in {tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.COMMENT}:
                previous = token.string
    except (tokenize.TokenError, IndentationError, SyntaxError):
        complete = False
    return spans, complete


def offsets_of(source: str, spans: list[Span], tags: tuple[str, ...] = ("string", "comment")) -> list[tuple[int, int]]:
    """Character ranges (start, end) of the spans with these tags, for skipping them."""
    starts = [0]
    for line in source.split("\n"):
        starts.append(starts[-1] + len(line) + 1)
    found = []
    for tag, line1, col1, line2, col2 in spans:
        if tag in tags and line1 < len(starts) and line2 < len(starts):
            found.append((starts[line1 - 1] + col1, starts[line2 - 1] + col2))
    return found


def bracket_partner(source: str, position: int, skip: list[tuple[int, int]]) -> int | None:
    """The offset of the bracket matching the one at ``position``; None when it has no partner."""
    found = _partner(source, position, skip)
    return found if found is not None and found >= 0 else None


def _partner(source: str, position: int, skip: list[tuple[int, int]]) -> int | None:
    """The same, but -1 when the text ended before the partner came."""
    ranges = sorted(skip)
    starts = [low for low, _high in ranges]

    def inside(offset: int) -> bool:
        place = bisect.bisect_right(starts, offset) - 1
        return place >= 0 and offset < ranges[place][1]

    if inside(position):
        return None
    forward = source[position] in PAIRS
    partner = PAIRS if forward else CLOSERS
    places: Iterable[int] = (found.start() for found in BRACKET.finditer(source, position))
    if not forward:
        places = reversed([found.start() for found in BRACKET.finditer(source, 0, position + 1)])
    stack: list[str] = []
    for index in places:
        if inside(index):
            continue
        current = source[index]
        if current in partner:
            stack.append(partner[current])
        elif current != stack.pop():
            return None
        elif not stack:
            return index
    return -1


def indent_after(line: str, unit: str) -> str:
    """The indentation a new line gets after ``line``: its own, plus one level when it ends with a colon."""
    indent = line[: len(line) - len(line.lstrip(" \t"))]
    code = STRING_OR_COMMENT.sub(lambda match: "''" if match.group(1) else "", line).rstrip()
    return indent + unit if code.endswith(":") else indent


class CodeEditor(tk.Frame):
    """The editor. ``text`` is the ``tk.Text`` inside, for everything that has no method here.

    ``highlighter`` colours the lines (``PYTHON``, ``JSON``, ``SQL``, a ``RegexHighlighter``, a function, or None for no colours).
    ``folder`` finds what can be folded; None takes the arrows away. ``completer`` returns suggestions: ``"default"`` offers the words of the
    document, with Python's own names when the language is Python, and None turns the list off. It opens by itself after
    ``complete_after`` letters of a word (0: only on Ctrl+Space) and after any of the characters in ``complete_on``."""

    def __init__(self, master: tk.Misc, value: str = "", tab_width: int = 4, line_numbers: bool = True, read_only: bool = False,
                 highlighter: Highlighter | None = PYTHON, folder: Folder | None = python_folds, completer: Completer | str | None = "default",
                 complete_after: int = 2, complete_on: str = "", **options: Any) -> None:
        if not 1 <= tab_width <= 16:
            raise ValueError(f"tab_width must be from 1 to 16, not {tab_width!r}")
        self._check_hook("highlighter", highlighter)
        self._check_hook("folder", folder)
        self._check_hook("completer", None if completer == "default" else completer)
        text_options = {name: options.pop(name) for name in ("width", "height", "wrap") if name in options}
        self._complete_after = ctl.whole(complete_after, "complete_after", 0)
        self.complete_on = str(complete_on)
        super().__init__(master, **options)
        self.tab_width, self.read_only = tab_width, read_only
        self.on_change: Callable[[str], None] | None = None
        self.numbers_shown = line_numbers
        self.backing = fieldbox.Edge(self)
        self._focused = False
        self._override: dict[str, str] | None = None
        self._job: str | None = None
        self._cursor_is_new = self._edited = False
        self._typed = ""  # the character of the key that is being handled
        self._moving = False  # lines are being rearranged: folds and markers follow at the end
        self._said: dict[str, tuple[Any, str]] = {}  # the last error of each hook
        self._bracket_job: str | None = None
        self._line_colour = ""
        self._pointed: list[Marker] = []
        self._numbered = 1
        self._view: Any = None

        side, gap = look.px(self, 14), look.px(self, 4)
        # The space between lines is mostly under the letters, where the waves of the markers go.
        shared: dict[str, Any] = {"borderwidth": 0, "highlightthickness": 0, "pady": gap, "spacing1": look.px(self, 1), "spacing2": look.px(self, 4), "spacing3": look.px(self, 3)}
        self.gutter = tk.Text(self, width=4, padx=look.px(self, 2), state="disabled", takefocus=0, cursor="arrow", wrap="none", **shared)
        self.text = tk.Text(self, undo=True, wrap=text_options.pop("wrap", "none"), padx=look.px(self, 6), **shared, **text_options)
        self.marks = margin.Strip(self, side, self._mark_pressed, self._mark_pointed, self.text.focus_set)
        self.arrows = margin.Strip(self, side, self._arrow_pressed, lambda _line: self._touch(), self.text.focus_set)
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self._scroll_both)
        self._show_bar = look.hide_when_not_needed(self.scroll)
        self.text.configure(yscrollcommand=self._on_scroll)
        self.columnconfigure(3, weight=1)
        self.rowconfigure(0, weight=1)
        self.scroll.grid(row=0, column=4, sticky="ns", padx=(0, gap), pady=gap)
        self.marks.grid(row=0, column=0, sticky="ns", padx=(gap, 0), pady=gap)
        self.gutter.grid(row=0, column=1, sticky="ns", pady=gap)
        self.arrows.grid(row=0, column=2, sticky="ns", padx=(gap if not line_numbers else 0, 0), pady=gap)
        self.text.grid(row=0, column=3, sticky="nsew", padx=(0, gap), pady=gap)

        self.buffer = Buffer(self.text, self._changed, self._moved, self._reveal, self._touch)
        self._painter = Painter(self.buffer, highlighter, lambda: self._report("highlighter"), self._touch)
        self._folds = Folds(self.buffer, self.gutter, folder, lambda: self._report("folder"), self._touch)
        self._markers = Markers(self.buffer)
        self._completer: Completer | str | None = completer
        self._suggestions = Suggestions(self.buffer, self._chosen_completer(), lambda again: self._report("completer", again), self._replace,
                                        lambda: self._override)
        self._overlays = margin.Overlays(self.text, self._arrow_pressed)
        self._tip = tooltip.Tooltip(self.text, lambda: self._message(self._pointed), area=self._pointed_area)
        self._mark_tip = tooltip.Tooltip(self.marks, lambda: self._message(self._markers_beside(self.marks.hot)) if self.marks.hot else "", side="right",
                                         area=lambda: self.marks.area(self.marks.hot))
        self._bind_keys()
        self._show_columns()
        look.follow(self, self._restyle)
        self._restyle()
        self.set_source(value)

    @staticmethod
    def _check_hook(name: str, hook: Any) -> None:
        if hook is not None and not callable(hook):
            raise ValueError(f"{name} must be callable or None, not {hook!r}")

    def _bind_keys(self) -> None:
        text = self.text
        # A tag of its own in front of the widget: the list of suggestions gets a key before the bindings of the program do.
        self._tag = f"TkraftCode{id(self)}"
        text.bindtags((self._tag, *text.bindtags()))
        handlers = (("<KeyPress>", self._key), ("<Button-1>", lambda _event: self._suggestions.close()), ("<FocusOut>", lambda _event: self._suggestions.close()))
        self._handlers = [text.bind_class(self._tag, sequence, handler) for sequence, handler in handlers]
        for sequence in ("<FocusIn>", "<FocusOut>"):
            text.bind(sequence, lambda event: self._focus_changed(event.type == tk.EventType.FocusIn), add="+")
        keys: dict[str, Callable[[tk.Event], Any]] = {
            "<Tab>": self._tab, "<Shift-Tab>": self._dedent_key, "<Return>": self._return, "<KP_Enter>": self._return,
            "<Control-bracketright>": self._indent_key, "<Control-bracketleft>": self._dedent_key,
            "<Control-Shift-bracketleft>": lambda _event: self._fold_key(True), "<Control-Shift-bracketright>": lambda _event: self._fold_key(False),
            "<Control-braceleft>": lambda _event: self._fold_key(True), "<Control-braceright>": lambda _event: self._fold_key(False),
            "<Control-space>": lambda _event: self.complete() or "break",
            "<F8>": lambda _event: self._marker_key(True), "<Shift-F8>": lambda _event: self._marker_key(False),
            "<Control-slash>": self._comment_key, "<Control-KP_Divide>": self._comment_key, "<Control-d>": self._duplicate_key,
            "<Alt-Up>": lambda _event: self._move_key(-1), "<Alt-Down>": lambda _event: self._move_key(1),
        }
        if self.tk.call("tk", "windowingsystem") == "x11":
            keys["<ISO_Left_Tab>"] = self._dedent_key
        for sequence, handler in keys.items():
            text.bind(sequence, handler)
        text.bind("<<Modified>>", self._modified)
        text.bind("<<Selection>>", lambda _event: self._moved(), add="+")
        text.bind("<Configure>", lambda _event: self._touch(), add="+")
        text.bind("<Motion>", self._pointer_moved, add="+")
        text.bind("<Leave>", lambda _event: self._point([]), add="+")
        # The gutter is no text to select: it does without the bindings of its class.
        self.gutter.bindtags((str(self.gutter), str(self.winfo_toplevel()), "all"))
        self.gutter.bind("<Button-1>", lambda _event: self.text.focus_set())
        for strip in (self.gutter, self.marks, self.arrows):
            strip.bind("<MouseWheel>", lambda event: self._scroll_both("scroll", -1 if event.delta > 0 else 1, "units") or "break")
            if self.tk.call("tk", "windowingsystem") == "x11":
                for number, lines in ((4, -3), (5, 3)):
                    strip.bind(f"<Button-{number}>", lambda _e, lines=lines: self._scroll_both("scroll", lines, "units") or "break")
        self.bind("<Destroy>", self._destroyed, add="+")

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self:
            for sequence in ("<KeyPress>", "<Button-1>", "<FocusOut>"):
                with contextlib.suppress(tk.TclError):
                    self.unbind_class(self._tag, sequence)
            look.drop_commands(self, self._handlers)

    def _report(self, hook: str, again: bool = True) -> None:
        """Send the error of a hook, which is being handled, to the application. A hook runs for every key, so the same error is sent
        once until something else happens, unless the user asked ``again``."""
        kind, error, _trace = sys.exc_info()
        said = (kind, str(error))
        if self._said.get(hook) != said or (hook == "completer" and again):
            self._said[hook] = said
            values.report_error(self)

    # -- the source ------------------------------------------------------------------------

    @property
    def value(self) -> str:
        return self.get_source()

    @value.setter
    def value(self, source: str) -> None:
        self.set_source(source)

    def get_source(self) -> str:
        return self.text.get("1.0", "end-1c")

    def set_source(self, source: str) -> None:
        """Show another text. Its undo history, folds and markers start empty."""
        self._suggestions.close()
        self.text.configure(state="normal")
        with self.buffer.quiet():
            self.text.delete("1.0", "end")
            self.text.insert("1.0", str(source).replace("\r\n", "\n"))
            self.text.edit_reset()
            self.text.edit_modified(False)
            self.text.mark_set("insert", "1.0")
        self._markers.set([])
        self._suggestions.words.forget()
        self._count_lines()
        self._folds.clear()
        self._painter.load()
        self._cursor_moved()
        self._touch()
        self.text.configure(state="disabled" if self.read_only else "normal")

    def line_count(self) -> int:
        return len(self.buffer.lines)

    def goto_line(self, line: int) -> None:
        """Put the cursor at the start of a line (the nearest one that exists) and show it."""
        line = max(1, min(line, self.line_count()))
        self.text.mark_set("insert", f"{line}.0")
        self.text.see("insert")
        self._cursor_moved()

    # -- hooks for languages -----------------------------------------------------------------

    @property
    def highlighter(self) -> Highlighter | None:
        """What colours the lines: see ``code_language``."""
        return self._painter.highlighter

    @highlighter.setter
    def highlighter(self, highlighter: Highlighter | None) -> None:
        self._check_hook("highlighter", highlighter)
        self._said.pop("highlighter", None)
        self._painter.highlighter = highlighter
        self._painter.load()
        self._suggestions.completer = self._chosen_completer()
        self._moved()

    @property
    def folder(self) -> Folder | None:
        """What finds the lines that can be folded: see ``code_language``."""
        return self._folds.folder

    @folder.setter
    def folder(self, folder: Folder | None) -> None:
        self._check_hook("folder", folder)
        self._said.pop("folder", None)
        self._folds.folder = folder
        self._folds.clear()
        self._show_columns()

    @property
    def completer(self) -> Completer | str | None:
        """What returns suggestions: a callable, ``"default"`` or None."""
        return self._completer

    @completer.setter
    def completer(self, completer: Completer | str | None) -> None:
        self._check_hook("completer", None if completer == "default" else completer)
        self._said.pop("completer", None)
        self._completer = completer
        self._suggestions.close()
        self._suggestions.completer = self._chosen_completer()

    def _chosen_completer(self) -> Completer | None:
        if self._completer == "default":
            return python_completer if self._painter.highlighter is PYTHON else word_completer
        return self._completer  # type: ignore[return-value]

    @property
    def complete_after(self) -> int:
        """After how many letters of a word the suggestions open by themselves; 0 for never."""
        return self._complete_after

    @complete_after.setter
    def complete_after(self, letters: int) -> None:
        self._complete_after = ctl.whole(letters, "complete_after", 0)

    # -- looks -----------------------------------------------------------------------------

    def apply_palette(self, palette: dict[str, str] | None) -> None:
        """Colours the designer chose for the preview; a running program gets them from its theme."""
        self._override = palette
        self._restyle()

    def _restyle(self) -> None:
        colours = look.colours(self, self._override)
        red, green, blue = (part >> 8 for part in self.winfo_rgb(colours["surface"]))
        dark = (0.299 * red + 0.587 * green + 0.114 * blue) < 128
        syntax = SYNTAX_DARK if dark else SYNTAX_LIGHT
        font = look.font(self, "TkFixedFont")
        self.text.configure(background=colours["surface"], foreground=colours["text"], insertbackground=colours["text"], font=font,
                            selectbackground=colours["accent"], inactiveselectbackground=colours["accent"], selectforeground=colours["accent_text"])
        quiet = "text_muted" if paint.shape_of(self).contrast else "text_disabled"  # line numbers are text to read
        self.gutter.configure(background=colours["surface"], foreground=colours[quiet], font=font)
        self.gutter.tag_configure("right", justify="right")
        self.gutter.tag_configure("current", foreground=colours["text"])
        for part in (self, self.marks, self.arrows):
            part.configure(background=colours["surface"])
        fieldbox.paint_bar(self.scroll, colours["surface"])
        self._edge()
        marked = look.blend(self, colours["surface"], colours["accent"], 0.08)
        for tag, colour in syntax.items():
            self.text.tag_configure(tag, foreground=look.legible(self, colour, [colours["surface"], marked]))
        classic = paint.shape_of(self).classic  # no tints there: the line of the caret is not marked, a bracket is on plain grey
        self._line_colour = colours["surface"] if classic else look.blend(self, colours["surface"], colours["accent"], 0.08)
        self.text.tag_configure("currentline", background=self._line_colour)
        self.text.tag_configure("bracket", background=colours["surface_alt"] if classic else look.blend(self, colours["surface"], colours["accent"], 0.35))
        self.text.tag_configure("badbracket", background=colours["danger"], foreground=colours["accent_text"])
        self.text.tag_lower("bracket")
        self.text.tag_lower("currentline")  # lowest: the bracket is always on the current line
        self.text.tag_configure("sel", background=colours["accent"], foreground=colours["accent_text"])
        self.text.tag_raise("sel")
        unit = font.measure(" " * self.tab_width)
        self.text.configure(tabs=(unit,))
        self._touch()

    def _focus_changed(self, focused: bool) -> None:
        self._focused = focused
        self._edge()

    def _edge(self) -> None:
        colours = look.colours(self, self._override)
        self.backing.paint(colours["surface"], *look.field_edge(self, colours, self._focused))

    def use_design_size(self) -> None:
        """Draw text at the size the stored box assumes (the IDE's designer calls this on a HiDPI display)."""
        self.design_size = True
        self._restyle()

    def _show_columns(self) -> None:
        """Show the parts beside the text that are in use."""
        for part, shown in ((self.gutter, self.numbers_shown), (self.marks, self.numbers_shown or bool(self._markers.items)),
                            (self.arrows, self._folds.folder is not None)):
            part.grid() if shown else part.grid_remove()

    # -- following the text ------------------------------------------------------------------

    def _changed(self, change: Change) -> None:
        """The text changed: only the lines of the change are looked at here."""
        self._painter.change(change)
        self._suggestions.words.change(change)
        self._count_lines()
        if not self._moving:
            self._markers.change(change)
            self._folds.change(change)
            if self._folds.folded:
                self._folds.reveal(self.buffer.cursor[0])
        typed, self._typed = self._typed, ""
        if typed and change.shift == 0 and change.new_end == (change.start[0], change.start[1] + 1) == self.buffer.cursor:
            line, column = change.new_end
            if typed in self.complete_on or not self._painter.quiet_at(line, column):
                self._suggestions.typed(typed, self._complete_after, self.complete_on)
        self._edited = True
        self._moved()

    def _moved(self) -> None:
        """The cursor or the selection is somewhere else."""
        if self._folds.folded and not self._moving:
            self._folds.reveal(self.buffer.cursor[0])
        self._tip.hide()
        self._cursor_is_new = True
        self._touch()

    def _reveal(self, line: int) -> None:
        """Something is about to be scrolled into view."""
        if not self._moving:
            self._folds.reveal(min(line, self.line_count()))
        self._touch()

    def _modified(self, _event: tk.Event) -> None:
        if not self.text.edit_modified():
            return
        self.text.edit_modified(False)
        if self.on_change is not None:
            self.on_change(self.get_source())

    def _touch(self) -> None:
        """Bring what is drawn up to date once Tk is idle; any number of calls make one update."""
        if self._job is None:
            self._job = look.later(self, self._refresh)

    def _refresh(self) -> None:
        if self._job is not None:
            look.cancel_later(self, self._job)
            self._job = None
        if self._cursor_is_new:
            self._cursor_moved()
        edited, self._edited = self._edited, False
        rows = self._rows()
        self._painter.show([number for number, _info in rows])
        if not rows and self.line_count() <= AT_ONCE:
            self._painter.show(range(1, self.line_count() + 1))  # a short text is coloured before it is on the screen
        if rows:
            self._line_up(rows)
            self._draw_beside(rows)
            self._draw_over(rows)
        self._suggestions.follow(edited)

    # -- lines and numbers ----------------------------------------------------------------------

    def _rows(self) -> list[tuple[int, Any]]:
        """The lines in view with what ``dlineinfo`` says of their first row; None when that is above the view."""
        height = self.text.winfo_height()
        if height <= 1 or not self.text.winfo_ismapped():
            return []
        line, last = self.buffer.place("@0,0")[0], self.buffer.place(f"@0,{height}")[0]
        rows = []
        while line <= last:
            rows.append((line, self.text.dlineinfo(f"{line}.0")))
            line = self._folds.next_visible(line)
        return rows

    def _count_lines(self) -> None:
        """Give the gutter as many numbers as there are lines."""
        count, had = self.line_count(), self._numbered
        if count == had and self.gutter.get("1.0", "1.end"):
            return
        digits = max(3, len(str(count)))
        self.gutter.configure(width=digits, state="normal")
        if had > count:
            self.gutter.delete(f"{count}.end", "end-1c")
        else:
            first = had + 1 if self.gutter.get("1.0", "1.end") else 1
            self.gutter.insert("end-1c", ("\n" if first > 1 else "") + "\n".join(str(number) for number in range(first, count + 1)), "right")
        self.gutter.configure(state="disabled")
        self._numbered = count

    def _mark_number(self) -> None:
        self.gutter.tag_remove("current", "1.0", "end")
        line = self.buffer.cursor[0]
        self.gutter.tag_add("current", f"{line}.0", f"{line}.end")

    def _scroll_both(self, *args: Any) -> None:
        self.text.yview(*args)

    def _on_scroll(self, first: str, last: str) -> None:
        self._show_bar(first, last)
        self.gutter.yview_moveto(first)
        self._touch()

    def _line_up(self, rows: list[tuple[int, Any]]) -> None:
        """Put each number beside its line, to the pixel, also when lines are wrapped."""
        if not self.numbers_shown:
            return
        gutter, text = self.gutter, self.text
        above = 0
        if str(text.cget("wrap")) != "none":
            for tag in gutter.tag_names():
                if tag.startswith("rows"):
                    gutter.tag_delete(tag)
            first, between, below = (int(str(text.cget(name))) for name in ("spacing1", "spacing2", "spacing3"))
            for number, _info in rows:
                down = self._count("ypixels", f"{number}.0", f"{number}.end")  # to the last row of the line
                if down:
                    more = below + down + between - between // 2 - first  # Tk puts half of spacing2 above a row
                    gutter.tag_configure(f"rows{more}", spacing3=more)
                    gutter.tag_add(f"rows{more}", f"{number}.0", f"{number}.end+1c")
            above = self._count("ypixels", f"{rows[0][0]}.0", "@0,0")
        top = text.dlineinfo("@0,0")
        if top is None:
            return
        wanted = top[1] - above
        now = gutter.dlineinfo(f"{rows[0][0]}.0")
        if now is None or now[1] != wanted:
            gutter.yview(f"{rows[0][0]}.0")
            now = gutter.dlineinfo(f"{rows[0][0]}.0")
            if now is not None and now[1] != wanted:
                gutter.yview_scroll(now[1] - wanted, "pixels")

    def _count(self, what: str, first: str, last: str) -> int:
        """``Text.count`` for one unit: its result in Python differs between versions."""
        return int(self.tk.call(str(self.text), "count", f"-{what}", first, last) or 0)

    # -- pictures beside and over the text ------------------------------------------------------------

    def _draw_beside(self, rows: list[tuple[int, Any]]) -> None:
        colours = look.colours(self, self._override)
        size = look.px(self, 12)
        arrows, marks = [], []
        for number, info in rows:
            if info is None:
                continue
            top, height = info[1], info[3]
            if number in self._folds.regions:
                folded, hot = number in self._folds.folded, number == self.arrows.hot
                colour = colours["accent"] if hot or folded else colours["text_disabled"]
                lit = look.lit(self, colours)
                arrows.append((number, top, height, self._arrow(folded, colour), lit if hot and lit != colours["surface"] else ""))
            found = self._markers_beside(number)
            if found:
                kind = min((marker.kind for marker in found), key=list(KINDS).index)
                marks.append((number, top, height, icons.image(self, kind, size, colours[KINDS[kind]]), ""))
        self.arrows.show(arrows)
        self.marks.show(marks)

    def _arrow(self, folded: bool, colour: str) -> tk.PhotoImage:
        box, reach = look.px(self, 12), look.px(self, 100) / 100 * 3.4
        points = [(-reach / 2, -reach), (reach / 2, 0.0), (-reach / 2, reach)]
        turned = [(box / 2 + (x if folded else y), box / 2 + (y if folded else x)) for x, y in points]
        return margin.paint.strokes(self, box, box, [(turned, max(1.4, look.px(self, 100) / 100 * 1.5), colour)])

    def _draw_over(self, rows: list[tuple[int, Any]]) -> None:
        """The waves under the markers in view and the dots after folded lines."""
        if not self._markers.items and not self._folds.folded:
            self._overlays.show([])
            return
        colours = look.colours(self, self._override)
        wide, high = self.text.winfo_width(), look.px(self, 3)
        chosen = tuple(self.buffer.place(str(index)) for index in self.text.tag_ranges("sel")[:2])
        current = 0 if chosen else self.buffer.cursor[0]
        waves: list[margin.Piece] = []
        dots: list[margin.Piece] = []
        for number, info in rows:
            back = self._line_colour if number == current else colours["surface"]
            for marker in self._markers.within(number, number):
                picture = margin.wave(self, high, colours[KINDS[marker.kind]])
                for left, bottom, width in self._under(marker, chosen):
                    for x in range(left, left + width, margin.WAVE):
                        if x < wide and x + margin.WAVE > 0:
                            waves.append((x, bottom - high, min(margin.WAVE, left + width - x), high, picture, back, 0))
            if number in self._folds.folded and info is not None:
                left, size = info[0] + info[2] + look.px(self, 6), info[3] - look.px(self, 6)
                if left < wide and size > 0:  # of the last line in view maybe only the top shows
                    tones = ("surface_alt", "text") if paint.shape_of(self).classic else ("accent_soft", "accent")
                    picture = margin.dots(self, size, colours[tones[0]], back, colours[tones[1]])
                    dots.append((left, info[1] + (info[3] - size) // 2, picture.width(), size, picture, back, number))
        self._overlays.show(waves + dots)

    def _under(self, marker: Marker, chosen: tuple[Place, ...]) -> list[tuple[int, int, int]]:
        """Left, bottom and width of the parts of a marker, one for each row of a wrapped line. The selection hides what it covers."""
        line, start, end = marker.line, marker.column, marker.end_column or 0
        parts = [(start, end)]
        if chosen and end > start:
            low = 0 if chosen[0][0] < line else chosen[0][1] if chosen[0][0] == line else end
            high = 0 if chosen[1][0] < line else chosen[1][1] if chosen[1][0] == line else end
            if low < high:
                parts = [(start, min(end, low)), (max(start, high), end)]
        found = []
        for begin, stop in parts:
            if begin > stop or (begin == stop and end > start):
                continue
            at, last = self.buffer.index((line, begin)), self.buffer.index((line, stop))
            while True:
                row_end = self.text.index(f"{at} display lineend")
                to = last if self.text.compare(last, "<=", row_end) else row_end
                info = self.text.dlineinfo(at)
                if info is not None:
                    left = info[0] + self._count("xpixels", f"{at} display linestart", at)
                    width = self._count("xpixels", at, to) if to != row_end or to == last else info[0] + info[2] - left
                    found.append((left, info[1] + info[3], max(width, look.px(self, 8) if end == start else 1)))
                if to == last:
                    break
                following = self.text.index(f"{row_end} +1 indices")
                if self.text.compare(following, ">=", last) or following == at:
                    break
                at = following
        return found

    # -- the cursor ------------------------------------------------------------------------

    def _cursor_moved(self) -> None:
        self._cursor_is_new = False
        self.text.tag_remove("currentline", "1.0", "end")
        if not self.text.tag_ranges("sel"):
            line = self.buffer.cursor[0]
            self.text.tag_add("currentline", f"{line}.0", f"{line + 1}.0")
        self._mark_number()
        self._match_bracket()

    def _match_bracket(self) -> None:
        if self._bracket_job is not None:
            look.cancel_later(self, self._bracket_job)
            self._bracket_job = None
        if self._bracket_within(NEAR) is None:  # far away or not there at all: not worth a wait at each key
            self._bracket_job = look.later(self, self._match_far, 120)

    def _match_far(self) -> None:
        self._bracket_job = None
        self._bracket_within(FAR)

    def _bracket_within(self, reach: int) -> bool | None:
        """Mark the bracket beside the cursor and its partner. None when the partner is not among the lines within ``reach``, but
        there are more lines."""
        self.text.tag_remove("bracket", "1.0", "end")
        self.text.tag_remove("badbracket", "1.0", "end")
        number, column = self.buffer.cursor
        line = self.buffer.line(number)
        for place in (column - 1, column):  # the bracket just before the cursor wins over the one after it
            if not 0 <= place < len(line) or not (line[place] in PAIRS or line[place] in CLOSERS):
                continue
            if any(tag in ("string", "comment") and start <= place < end for tag, start, end in self._painter.spans(number)):
                continue
            forward = line[place] in PAIRS
            first, last = (number, min(self.line_count(), number + reach)) if forward else (max(1, number - reach), number)
            starts, skip, offset = [], [], 0
            for row in range(first, last + 1):
                starts.append(offset)
                skip += [(offset + start, offset + end) for tag, start, end in self._painter.spans(row) if tag in ("string", "comment")]
                offset += len(self.buffer.line(row)) + 1
            partner = _partner("\n".join(self.buffer.lines[first - 1:last]), starts[number - first] + place, skip)
            if partner == -1 and (last < self.line_count() if forward else first > 1):
                return None
            here = self.buffer.index((number, place))
            if partner is None or partner == -1:
                self.text.tag_add("badbracket", here)
                return True
            row = bisect.bisect_right(starts, partner) - 1
            self.text.tag_add("bracket", here)
            self.text.tag_add("bracket", self.buffer.index((first + row, partner - starts[row])))
            return True
        return True

    # -- suggestions -------------------------------------------------------------------------

    def complete(self) -> None:
        """Open the list of suggestions for the word at the cursor, as Ctrl+Space does."""
        if not self.read_only:
            self.text.see("insert")
            self._suggestions.ask(explicit=True)

    @property
    def suggestions(self) -> list[Completion]:
        """What the open list of suggestions shows, the best first; empty when it is closed."""
        return self._suggestions.shown

    def _key(self, event: tk.Event) -> str | None:
        """Every key comes here before the text gets it."""
        self._typed = event.char if event.char and event.char.isprintable() else ""
        if self._suggestions.key(event) == "break":
            return "break"
        # Below a fold at the end of the text there is only the hidden end of the text, where these keys would go.
        if event.keysym in ("Down", "Right") and self._folds.folded:
            line, column = self.buffer.cursor
            if self._folds.next_visible(line) > self.line_count() > line and (event.keysym == "Down" or column == len(self.buffer.line(line))):
                return "break"
        return None

    def _replace(self, start: Place, end: Place, new: str) -> None:
        """Put a suggestion in the place of what was typed."""
        if self.read_only:
            return
        with self._one_step():
            first = self.buffer.index(start)
            self.text.delete(first, self.buffer.index(end))
            self.text.insert(first, new)
        self.text.tag_remove("sel", "1.0", "end")
        self.text.see("insert")

    # -- folding ------------------------------------------------------------------------------

    @property
    def folded_lines(self) -> list[int]:
        """The lines that are folded: the first line of each fold, which stays in view."""
        return sorted(self._folds.folded)

    @property
    def fold_regions(self) -> list[tuple[int, int]]:
        """What can be folded, as pairs of the first and the last line."""
        self._folds.ready()
        return sorted(self._folds.regions.items())

    def fold(self, line: int) -> bool:
        """Hide the lines that belong to ``line``, or else the smallest part around it that is not folded yet. False when there is nothing
        to fold."""
        ctl.whole(line, "line", 1, self.line_count())
        around = [first for first in self._folds.around(line) if first not in self._folds.folded]
        if around:
            self._fold([around[-1]])
        return bool(around)

    def fold_all(self) -> None:
        """Fold everything that can be folded."""
        self._folds.ready()
        self._fold(list(self._folds.regions))

    def _fold(self, first: list[int]) -> None:
        self._suggestions.close()
        self._folds.fold(first)
        line = self.buffer.cursor[0]
        header = self._folds.header(line)
        if header != line:  # the cursor cannot stay on a hidden line
            self.text.mark_set("insert", f"{header}.end")
        self._moved()

    def unfold(self, line: int) -> bool:
        """Show the lines under ``line`` again; for a hidden line, open everything that hides it. False when it was not folded."""
        ctl.whole(line, "line", 1, self.line_count())
        if self._folds.reveal(line):
            return True
        if line not in self._folds.folded:
            return False
        self._folds.unfold([line])
        return True

    def unfold_all(self) -> None:
        """Show every line."""
        self._folds.unfold(list(self._folds.folded))

    def _arrow_pressed(self, line: int) -> None:
        self.text.focus_set()
        if line in self._folds.folded:
            self.unfold(line)
        elif line in self._folds.regions:
            self._fold([line])

    def _fold_key(self, fold: bool) -> str:
        line = self.buffer.cursor[0]
        self.fold(line) if fold else self.unfold(line)
        return "break"

    # -- markers --------------------------------------------------------------------------------

    @property
    def markers(self) -> list[Marker]:
        """The markers where they are now, in the order of the text."""
        return list(self._markers.items)

    def set_markers(self, markers: Iterable[Marker]) -> None:
        """Show these markers instead of the ones before. They follow their text while it is edited, and are gone when it is deleted."""
        self._markers.set(markers)
        self._show_columns()
        self._point([])
        self._touch()

    def clear_markers(self) -> None:
        """Take all markers away."""
        self.set_markers([])

    def next_marker(self) -> Marker | None:
        """Go to the next marker after the cursor (the first one after the last) and show its message."""
        return self._go_to(self._markers.beside(self.buffer.cursor, True))

    def previous_marker(self) -> Marker | None:
        """Go to the marker before the cursor (the last one before the first) and show its message."""
        return self._go_to(self._markers.beside(self.buffer.cursor, False))

    def _marker_key(self, forward: bool) -> str:
        self.next_marker() if forward else self.previous_marker()
        return "break"

    def _go_to(self, marker: Marker | None) -> Marker | None:
        if marker is None:
            return None
        self._suggestions.close()
        self.text.tag_remove("sel", "1.0", "end")
        self.text.mark_set("insert", self.buffer.index((marker.line, marker.column)))
        self.text.see("insert")
        self._refresh()
        self._pointed = self._markers.at(marker.line, marker.column)
        if self.text.winfo_viewable():
            self._tip.show()
        return marker

    def _markers_beside(self, line: int) -> list[Marker]:
        """The markers a mark in the gutter stands for: those of the line and of the lines hidden under it."""
        return self._markers.within(line, self._folds.block_end(line)) if self._markers.items else []

    @staticmethod
    def _message(markers: list[Marker]) -> str:
        messages = list(dict.fromkeys(marker.message for marker in markers if marker.message))
        return "\n".join(messages[:8] + ([f"and {len(messages) - 8} more"] if len(messages) > 8 else []))

    def _mark_pressed(self, line: int) -> None:
        self.text.focus_set()
        self._go_to(self._markers_beside(line)[0])

    def _mark_pointed(self, line: int) -> None:
        self._mark_tip.restart() if line else self._mark_tip.hide()

    def _pointer_moved(self, event: tk.Event) -> None:
        if not self._markers.items:
            return
        index = f"@{event.x},{event.y}"
        line, column = self.buffer.place(index)
        row = self.text.dlineinfo(index)
        room = look.px(self, 8) if column == len(self.buffer.line(line)) else 0  # a marker at the end of a line is that wide
        inside = row is not None and row[1] <= event.y < row[1] + row[3] and event.x < row[0] + row[2] + room
        self._point(self._markers.at(line, column) if inside else [])

    def _point(self, markers: list[Marker]) -> None:
        if markers != self._pointed:
            self._pointed = markers
            self._tip.restart()

    def _pointed_area(self) -> tuple[int, int, int, int]:
        """Where the marker of the message is."""
        for left, bottom, width in self._under(self._pointed[0], ()):
            return left, bottom - self.text.dlineinfo("@0,0")[3], width, self.text.dlineinfo("@0,0")[3]
        return 0, 0, self.text.winfo_width(), 1

    # -- editing ---------------------------------------------------------------------------

    @contextlib.contextmanager
    def _one_step(self) -> Iterator[None]:
        """What is done inside is undone at once."""
        text = self.text
        auto = text.cget("autoseparators")
        text.configure(autoseparators=False)
        text.edit_separator()
        try:
            yield
        finally:
            text.edit_separator()
            text.configure(autoseparators=auto)

    def _selected_lines(self) -> tuple[int, int] | None:
        if not self.text.tag_ranges("sel"):
            return None
        (first, _column), (last, end) = self.buffer.place("sel.first"), self.buffer.place("sel.last")
        return first, last - 1 if end == 0 and last > first else last

    def _lines_at_cursor(self) -> tuple[int, int]:
        """The selected lines, or the one with the cursor, with the lines that are hidden under the last one."""
        line = self.buffer.cursor[0]
        first, last = self._selected_lines() or (line, line)
        return first, self._folds.block_end(last)

    def _check_lines(self, first: int, last: int) -> None:
        ctl.whole(first, "first", 1, self.line_count())
        ctl.whole(last, "last", first, self.line_count())

    def _tab(self, _event: tk.Event) -> str:
        if self.read_only:
            return "break"
        lines = self._selected_lines()
        if lines is not None and lines[0] != lines[1]:
            self.indent(*lines)
        else:
            with self._one_step():
                if lines is not None:
                    self.text.delete("sel.first", "sel.last")
                column = int(self.text.index("insert").split(".")[1])
                self.text.insert("insert", " " * (self.tab_width - column % self.tab_width))
        return "break"

    def _indent_key(self, _event: tk.Event) -> str:
        self.indent(*self._lines_at_cursor())
        return "break"

    def _dedent_key(self, _event: tk.Event) -> str:
        self.dedent(*self._lines_at_cursor())
        return "break"

    def indent(self, first: int, last: int) -> None:
        """Add one level of indentation to lines ``first`` to ``last`` (empty lines stay empty)."""
        if self.read_only:
            return
        with self._one_step():
            for line in range(first, last + 1):
                if self.buffer.line(line).strip():
                    self.text.insert(f"{line}.0", " " * self.tab_width)

    def dedent(self, first: int, last: int) -> None:
        """Take one level of indentation off lines ``first`` to ``last``."""
        if self.read_only:
            return
        with self._one_step():
            for line in range(first, last + 1):
                content = self.buffer.line(line)
                remove = min(len(content) - len(content.lstrip(" ")), self.tab_width)
                if content.startswith("\t"):
                    remove = 1
                if remove:
                    self.text.delete(f"{line}.0", f"{line}.{remove}")

    def _return(self, _event: tk.Event) -> str:
        if self.read_only:
            return "break"
        with self._one_step():
            if self.text.tag_ranges("sel"):
                self.text.delete("sel.first", "sel.last")
            line, column = self.buffer.cursor
            before = self.buffer.line(line)[:column]
            indent = indent_after(before, " " * self.tab_width) if before.strip() else before
            self.text.insert("insert", "\n" + indent)
        self.text.see("insert")
        self._cursor_moved()
        return "break"

    @property
    def comment(self) -> str:
        """What starts a comment: the ``comment`` attribute of the highlighter, or ``#`` when it has none."""
        return str(getattr(self._painter.highlighter, "comment", "#"))

    def _comment_key(self, _event: tk.Event) -> str:
        self.toggle_comment(*self._lines_at_cursor())
        return "break"

    def toggle_comment(self, first: int, last: int) -> None:
        """Turn lines ``first`` to ``last`` into comments, or back into code when all of them are comments. Empty lines stay as
        they are. Nothing happens in a language without comments, such as JSON."""
        self._check_lines(first, last)
        token = self.comment
        lines = [(number, self.buffer.line(number)) for number in range(first, last + 1) if self.buffer.line(number).strip()]
        if self.read_only or not token or not lines:
            return
        indents = [len(line) - len(line.lstrip()) for _number, line in lines]
        with self._one_step():
            if all(line.lstrip().startswith(token) for _number, line in lines):
                for (number, line), indent in zip(lines, indents):
                    end = indent + len(token)
                    self.text.delete(f"{number}.{indent}", f"{number}.{end + (line[end:end + 1] == ' ')}")
            else:
                for number, _line in lines:
                    self.text.insert(f"{number}.{min(indents)}", token + " ")

    def _move_key(self, step: int) -> str:
        self.move_lines(*self._lines_at_cursor(), step)
        return "break"

    def move_lines(self, first: int, last: int, step: int) -> bool:
        """Move lines ``first`` to ``last`` up (``step`` -1) or down (1) past the line beside them. A folded part moves as a whole and
        is passed as a whole. False when they are at the end of the text already."""
        self._check_lines(first, last)
        if step not in (-1, 1):
            raise ValueError(f"step must be -1 or 1, not {step!r}")
        first, last = self._folds.header(first), self._folds.block_end(self._folds.header(last))
        if self.read_only or (first == 1 if step < 0 else last == self.line_count()):
            return False
        low, high = (self._folds.header(first - 1), first - 1) if step < 0 else (last + 1, self._folds.block_end(last + 1))
        passed, moved = high - low + 1, last - first + 1

        def where(line: int) -> int:
            return line - step * moved if low <= line <= high else line + step * passed if first <= line <= last else line

        beside = "\n".join(self.buffer.lines[low - 1:high])
        with self._rearranging(where):
            if step < 0:
                self.text.insert(f"{last}.end", "\n" + beside)
                self.text.delete(f"{low}.0", f"{first}.0")
            else:
                self.text.delete(f"{last}.end", f"{high}.end")
                self.text.insert(f"{first}.0", beside + "\n")
        return True

    def _duplicate_key(self, _event: tk.Event) -> str:
        self.duplicate_lines(*self._lines_at_cursor())
        return "break"

    def duplicate_lines(self, first: int, last: int) -> None:
        """Put a copy of lines ``first`` to ``last`` under them. The cursor stays where it is."""
        self._check_lines(first, last)
        if self.read_only:
            return
        first, last = self._folds.header(first), self._folds.block_end(self._folds.header(last))
        copy = "\n".join(self.buffer.lines[first - 1:last])
        with self._rearranging(lambda line: line + last - first + 1 if line > last else line):
            self.text.insert(f"{last}.end", "\n" + copy)

    @contextlib.contextmanager
    def _rearranging(self, where: Callable[[int], int]) -> Iterator[None]:
        """Lines change places inside, as one step to undo. Afterwards line n is line ``where(n)``: the cursor, the selection, the
        folds and the markers go there with their lines."""
        self._suggestions.close()
        cursor, folded, markers = self.buffer.cursor, dict(self._folds.folded), list(self._markers.items)
        chosen = [self.buffer.place(str(index)) for index in self.text.tag_ranges("sel")[:2]]
        self._moving = True
        try:
            with self._one_step():
                yield
            self._folds.rearrange(folded, where)
            self._markers.rearrange(markers, where)
            self.text.mark_set("insert", self.buffer.index((where(cursor[0]), cursor[1])))
            self.text.tag_remove("sel", "1.0", "end")
            if chosen:
                (low, start), (high, end) = chosen
                # A selection up to the start of a line ends with the line before it, and that is the one that moved.
                after = where(high - 1) + 1 if end == 0 and high > low else where(high)
                self.text.tag_add("sel", self.buffer.index((where(low), start)), f"{after}.{to_tk(self.buffer.line(after), end) if after <= self.line_count() else 0}")
        finally:
            self._moving = False
        self.text.see("insert")
        self._moved()


__all__ = [
    "BUILTINS", "CodeEditor", "Completion", "CompletionContext", "JSON", "Marker", "PYTHON", "RegexHighlighter", "SQL", "SYNTAX_DARK",
    "SYNTAX_LIGHT", "TAGS", "bracket_partner", "from_tk", "highlight_spans", "indent_after", "offsets_of", "python_completer", "python_folds", "to_tk",
]
