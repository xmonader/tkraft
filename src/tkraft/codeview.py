"""CodeEditor: a Text for Python source with line numbers, highlighting, auto indent and bracket matching.

    editor = CodeEditor(parent, value="def f(x):\n    return (x + 1)\n")
    editor.value                      # the source
    editor.on_change = lambda text: ...

Tab indents (a selection indents every line it touches), Shift+Tab dedents, Enter keeps the indentation of
the line and adds one level after a colon. The line the cursor is on is shaded, and the bracket next to the
cursor is joined with its partner (a bracket with no partner is shown in the error colour). Brackets inside
strings and comments are ignored. Highlighting uses the standard library's ``tokenize``; a file that cannot be
tokenized yet (an unclosed string while you type) keeps the colours of the part that could be read.
Only the standard library is used. Colours follow the project's theme and flip with light and dark.
"""

from __future__ import annotations

import builtins
import io
import keyword
import re
import tkinter as tk
import tokenize
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from . import fieldbox as fieldbox
from . import look as look

PAIRS = {"(": ")", "[": "]", "{": "}"}
CLOSERS = {value: key for key, value in PAIRS.items()}
BUILTINS = frozenset(dir(builtins))
MAX_HIGHLIGHT_LINES = 6000
SYNTAX_LIGHT = {"keyword": "#0033b3", "builtin": "#00627a", "string": "#067d17", "comment": "#8c8c8c", "number": "#1750eb", "definition": "#8a2be2", "decorator": "#9e880d"}
SYNTAX_DARK = {"keyword": "#cf8e6d", "builtin": "#56a8f5", "string": "#6aab73", "comment": "#7a7e85", "number": "#2aacb8", "definition": "#ffc66d", "decorator": "#bbb529"}
TAGS = tuple(SYNTAX_LIGHT)
STRING_OR_COMMENT = re.compile(r"""('(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")|#.*""")

Span = tuple[str, int, int, int, int]  # tag, start line, start column, end line, end column


def highlight_spans(source: str) -> tuple[list[Span], bool]:
    """Spans to colour and whether all of ``source`` could be read (False after a tokenizing error)."""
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


def to_tk(line: str, column: int) -> int:
    """Tk counts a character outside the Basic Multilingual Plane (an emoji) as two columns; Python counts one."""
    return column + sum(1 for character in line[:column] if ord(character) > 0xFFFF)


def from_tk(line: str, column: int) -> int:
    seen = 0
    for number, character in enumerate(line):
        if seen >= column:
            return number
        seen += 2 if ord(character) > 0xFFFF else 1
    return len(line)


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
    char = source[position]
    inside = lambda offset: any(low <= offset < high for low, high in skip)  # noqa: E731
    if inside(position):
        return None
    if char in PAIRS:
        _wanted, direction, stack = PAIRS[char], 1, []
    else:
        _wanted, direction, stack = CLOSERS[char], -1, []
    index = position
    while 0 <= index < len(source):
        current = source[index]
        if not inside(index):
            if current in PAIRS or current in CLOSERS:
                opens = current in PAIRS if direction == 1 else current in CLOSERS
                if opens:
                    stack.append(current)
                else:
                    if not stack:
                        return None
                    top = stack.pop()
                    expected = PAIRS[top] if direction == 1 else CLOSERS[top]
                    if current != expected:
                        return None
                    if not stack:
                        return index
        index += direction
    return None


def indent_after(line: str, unit: str) -> str:
    """The indentation a new line gets after ``line``: its own, plus one level when it ends with a colon."""
    indent = line[: len(line) - len(line.lstrip(" \t"))]
    code = STRING_OR_COMMENT.sub(lambda match: "''" if match.group(1) else "", line).rstrip()
    return indent + unit if code.endswith(":") else indent


class CodeEditor(tk.Frame):
    def __init__(self, master: tk.Misc, value: str = "", tab_width: int = 4, line_numbers: bool = True,
                 read_only: bool = False, **options: Any) -> None:
        if not 1 <= tab_width <= 16:
            raise ValueError("tab_width must be from 1 to 16")
        text_options = {name: options.pop(name) for name in ("width", "height", "wrap") if name in options}
        super().__init__(master, **options)
        self.tab_width, self.read_only = tab_width, read_only
        self.on_change: Callable[[str], None] | None = None
        self.numbers_shown = line_numbers
        self._job: str | None = None
        self._source_version = ""
        self._skip: list[tuple[int, int]] = []
        self.backing = fieldbox.Edge(self)
        self._focused = False
        side, gap, line = look.px(self, 10), look.px(self, 4), look.px(self, 2)
        shared: dict[str, Any] = {"borderwidth": 0, "highlightthickness": 0, "pady": gap, "spacing1": line, "spacing3": line}  # the same line height
        self.gutter = tk.Text(self, width=4, padx=side, state="disabled", takefocus=0, cursor="arrow", wrap="none", **shared)
        self.text = tk.Text(self, undo=True, wrap=text_options.pop("wrap", "none"), padx=look.px(self, 6), **shared, **text_options)
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self._scroll_both)
        self._show_bar = look.hide_when_not_needed(self.scroll)
        self.text.configure(yscrollcommand=self._on_scroll)
        self.gutter.configure(yscrollcommand=lambda *_: None)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        self.scroll.grid(row=0, column=2, sticky="ns", padx=(0, gap), pady=gap)
        if line_numbers:
            self.gutter.grid(row=0, column=0, sticky="ns", padx=(gap, 0), pady=gap)
        self.text.grid(row=0, column=1, sticky="nsew", padx=(0 if line_numbers else gap, gap), pady=gap)
        for sequence in ("<FocusIn>", "<FocusOut>"):
            self.text.bind(sequence, lambda event: self._focus_changed(event.type == tk.EventType.FocusIn), add="+")
        self.gutter.bind("<Button-1>", lambda _event: self.text.focus_set())
        for sequence, handler in (("<Tab>", self._tab), ("<ISO_Left_Tab>", self._dedent_key), ("<Shift-Tab>", self._dedent_key),
                                  ("<Return>", self._return), ("<KP_Enter>", self._return), ("<Control-bracketright>", self._indent_key),
                                  ("<Control-bracketleft>", self._dedent_key)):
            self.text.bind(sequence, handler)
        self.text.bind("<<Modified>>", self._modified)
        self.text.bind("<KeyRelease>", lambda _event: self._cursor_moved(), add="+")
        self.text.bind("<ButtonRelease-1>", lambda _event: self._cursor_moved(), add="+")
        self.text.bind("<Configure>", lambda _event: self._numbers(), add="+")
        self.gutter.bind("<MouseWheel>", lambda event: self._scroll_both("scroll", -1 if event.delta > 0 else 1, "units") or "break")
        if self.tk.call("tk", "windowingsystem") == "x11":
            for number, lines in ((4, -3), (5, 3)):
                self.gutter.bind(f"<Button-{number}>", lambda _e, lines=lines: self._scroll_both("scroll", lines, "units") or "break")
        self.bind("<Destroy>", self._destroyed, add="+")
        self._override: dict[str, str] | None = None
        look.follow(self, self._restyle)
        self._restyle()
        self.set_source(value)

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
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", str(source).replace("\r\n", "\n"))
        self.text.edit_reset()
        self.text.edit_modified(False)
        self.text.mark_set("insert", "1.0")
        self._rehighlight()
        self._numbers()
        self._cursor_moved()
        self.text.configure(state="disabled" if self.read_only else "normal")

    def line_count(self) -> int:
        return int(self.text.index("end-1c").split(".")[0])

    def goto_line(self, line: int) -> None:
        line = max(1, min(line, self.line_count()))
        self.text.mark_set("insert", f"{line}.0")
        self.text.see("insert")
        self._cursor_moved()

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
                            selectbackground=colours["accent"], selectforeground=colours["accent_text"])
        self.gutter.configure(background=colours["surface"], foreground=colours["text_disabled"], font=font)
        self.gutter.tag_configure("right", justify="right")
        self.gutter.tag_configure("current", foreground=colours["text"])
        self.configure(background=colours["surface"])
        fieldbox.paint_bar(self.scroll, colours["surface"])
        self._edge()
        for tag, colour in syntax.items():
            self.text.tag_configure(tag, foreground=colour)
        self.text.tag_configure("currentline", background=look.blend(self, colours["surface"], colours["accent"], 0.08))
        self.text.tag_configure("bracket", background=look.blend(self, colours["surface"], colours["accent"], 0.35))
        self.text.tag_configure("badbracket", background=colours["danger"], foreground=colours["accent_text"])
        self.text.tag_lower("bracket")
        self.text.tag_lower("currentline")  # lowest: the bracket is always on the current line
        self.text.tag_configure("sel", background=colours["accent"], foreground=colours["accent_text"])
        self.text.tag_raise("sel")
        unit = font.measure(" " * self.tab_width)
        self.text.configure(tabs=(unit,))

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
        self._numbers()

    # -- highlighting and numbers ----------------------------------------------------------

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self and self._job is not None:
            self.after_cancel(self._job)

    def _modified(self, _event: tk.Event) -> None:
        if not self.text.edit_modified():
            return
        self.text.edit_modified(False)
        if self._job is None:
            self._job = self.after(120, self._settle)
        self._numbers()
        if self.on_change is not None:
            self.on_change(self.get_source())

    def _settle(self) -> None:
        self._job = None
        if self.winfo_exists():
            self._rehighlight()
            self._cursor_moved()

    def _rehighlight(self) -> None:
        for tag in TAGS:
            self.text.tag_remove(tag, "1.0", "end")
        source = self.get_source()
        if source.count("\n") > MAX_HIGHLIGHT_LINES:
            self._skip = []
            return
        spans, _complete = highlight_spans(source)
        lines = source.split("\n")
        for tag, line1, col1, line2, col2 in spans:
            self.text.tag_add(tag, f"{line1}.{to_tk(lines[line1 - 1], col1)}", f"{line2}.{to_tk(lines[line2 - 1], col2)}")
        self._skip = offsets_of(source, spans)

    def _numbers(self) -> None:
        if not self.numbers_shown:
            return
        count = self.line_count()
        digits = max(3, len(str(count)))
        self.gutter.configure(width=digits + 1, state="normal")
        self.gutter.delete("1.0", "end")
        self.gutter.insert("1.0", "\n".join(str(number) for number in range(1, count + 1)), "right")
        self.gutter.configure(state="disabled")
        self.gutter.yview_moveto(self.text.yview()[0])
        self._mark_number()

    def _mark_number(self) -> None:
        if not self.numbers_shown:
            return
        self.gutter.tag_remove("current", "1.0", "end")
        line = self.text.index("insert").split(".")[0]
        self.gutter.tag_add("current", f"{line}.0", f"{line}.end")

    def _scroll_both(self, *args: Any) -> None:
        self.text.yview(*args)
        self.gutter.yview(*args)

    def _on_scroll(self, first: str, last: str) -> None:
        self._show_bar(first, last)
        self.gutter.yview_moveto(first)

    # -- the cursor ------------------------------------------------------------------------

    def _cursor_moved(self) -> None:
        self.text.tag_remove("currentline", "1.0", "end")
        self.text.tag_remove("bracket", "1.0", "end")
        self.text.tag_remove("badbracket", "1.0", "end")
        if not self.text.tag_ranges("sel"):
            line = self.text.index("insert").split(".")[0]
            self.text.tag_add("currentline", f"{line}.0", f"{int(line) + 1}.0")
        self._mark_number()
        self._match_bracket()

    def _match_bracket(self) -> None:
        source = self.get_source()
        here = self._offset("insert")
        for position in (here - 1, here):  # the bracket just before the cursor wins over the one after it
            if 0 <= position < len(source) and (source[position] in PAIRS or source[position] in CLOSERS):
                if any(low <= position < high for low, high in self._skip):
                    continue
                partner = bracket_partner(source, position, self._skip)
                if partner is None:
                    self.text.tag_add("badbracket", self._index(position))
                else:
                    self.text.tag_add("bracket", self._index(position))
                    self.text.tag_add("bracket", self._index(partner))
                return

    def _offset(self, index: str) -> int:
        line, column = (int(part) for part in self.text.index(index).split("."))
        lines = self.get_source().split("\n")
        return sum(len(item) + 1 for item in lines[: line - 1]) + from_tk(lines[line - 1], column)

    def _index(self, offset: int) -> str:
        lines = self.get_source().split("\n")
        for number, item in enumerate(lines, 1):
            if offset <= len(item):
                return f"{number}.{to_tk(item, offset)}"
            offset -= len(item) + 1
        return "end-1c"

    # -- editing ---------------------------------------------------------------------------

    def _selected_lines(self) -> tuple[int, int] | None:
        if not self.text.tag_ranges("sel"):
            return None
        first = int(self.text.index("sel.first").split(".")[0])
        last_index = self.text.index("sel.last")
        last = int(last_index.split(".")[0])
        if last_index.endswith(".0") and last > first:
            last -= 1
        return first, last

    def _tab(self, _event: tk.Event) -> str:
        if self.read_only:
            return "break"
        lines = self._selected_lines()
        if lines is not None and lines[0] != lines[1]:
            self.indent(*lines)
        else:
            if lines is not None:
                self.text.delete("sel.first", "sel.last")
            column = int(self.text.index("insert").split(".")[1])
            self.text.insert("insert", " " * (self.tab_width - column % self.tab_width))
        return "break"

    def _indent_key(self, _event: tk.Event) -> str:
        line = int(self.text.index("insert").split(".")[0])
        self.indent(*(self._selected_lines() or (line, line)))
        return "break"

    def _dedent_key(self, _event: tk.Event) -> str:
        line = int(self.text.index("insert").split(".")[0])
        self.dedent(*(self._selected_lines() or (line, line)))
        return "break"

    def indent(self, first: int, last: int) -> None:
        """Add one level of indentation to lines ``first`` to ``last`` (empty lines stay empty)."""
        if self.read_only:
            return
        self.text.edit_separator()
        for line in range(first, last + 1):
            if self.text.get(f"{line}.0", f"{line}.end").strip():
                self.text.insert(f"{line}.0", " " * self.tab_width)
        self.text.edit_separator()

    def dedent(self, first: int, last: int) -> None:
        """Take one level of indentation off lines ``first`` to ``last``."""
        if self.read_only:
            return
        self.text.edit_separator()
        for line in range(first, last + 1):
            content = self.text.get(f"{line}.0", f"{line}.end")
            remove = min(len(content) - len(content.lstrip(" ")), self.tab_width)
            if content.startswith("\t"):
                remove = 1
            if remove:
                self.text.delete(f"{line}.0", f"{line}.{remove}")
        self.text.edit_separator()

    def _return(self, _event: tk.Event) -> str:
        if self.read_only:
            return "break"
        if self.text.tag_ranges("sel"):
            self.text.delete("sel.first", "sel.last")
        line, column = (int(part) for part in self.text.index("insert").split("."))
        before = self.text.get(f"{line}.0", f"{line}.{column}")
        unit = " " * self.tab_width
        indent = indent_after(before, unit) if before.strip() else before
        self.text.insert("insert", "\n" + indent)
        self.text.see("insert")
        self._cursor_moved()
        return "break"
