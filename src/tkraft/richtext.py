"""RichTextEditor: text with formats, lists, links and pictures, and a bar of buttons for them. Standard library only.

    editor = RichTextEditor(parent, placeholder="Write something")
    editor.value = [{"type": "heading", "level": 1, "runs": [{"text": "Plan"}]},
                    {"type": "bullet", "runs": [{"text": "Buy "}, {"text": "milk", "bold": True}]}]
    editor.on_change = lambda document: save(json.dumps(document))
    editor.to_markdown(); editor.from_html("<p>Hello <b>you</b></p>")
    find.FindReplace(window, attach_to=editor)      # the find window of your own; editor.show_find() opens a built-in one

``value`` is a list of blocks; ``rich_format`` describes them and converts them without a display. ``blocks()`` goes over
them one at a time. ``toolbar=False`` leaves the buttons out, and a ``FormatBar(anywhere, editor)`` puts them elsewhere.

Keys: Ctrl+B, I and U, Ctrl+Shift+X (strikethrough), Ctrl+E (code), Ctrl+K (link), Alt+Enter (open the link), Ctrl+Space
(remove the formats), Ctrl+Alt+0 to 3 (paragraph and headings), Ctrl+Alt+4 to 8 (bullets, numbers, check list, quote, code
block), Tab and Shift+Tab (level of a list item), Ctrl+Enter (tick a check item), Shift+Enter (a line break inside the
paragraph), Ctrl+Z, Ctrl+Y and Ctrl+Shift+Z, Ctrl+F, Ctrl+H and F3. Ctrl+Tab leaves the editor. Shift+F10 opens the
context menu. Ctrl+click opens a link; a click does when the editor is read only.

Typing goes on with the format at the cursor, and a format chosen without a selection counts for what is typed next. An
undo step is a burst of typing or one command. ``undo_manager`` is an ``undo.UndoManager``: connect your Edit menu to it.

``on_change`` gets the whole document, which takes time for a long one; ``watch(callback)`` only says that it changed.
A picture is a block of its own. A picture on the web is not loaded, and shows its description.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import json
import os
import re
import tempfile
import time
import tkinter as tk
import webbrowser
from collections.abc import Callable, Iterable, Iterator, Sequence
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any, NamedTuple

from . import ctl, dialogs, fieldbox, icons, look, overlay, paint, pickers, rich_format
from . import find as finding
from . import imaging as imaging
from . import input as inputs
from . import theme as theme_api
from .markdown import HEADING_SCALE
from .navigation import PopupMenu, Toolbar, _ToolButton
from .rich_format import LISTS, OBJECTS
from .tooltip import Tooltip
from .undo import UndoManager

CLIPBOARD_TYPE = "application/x-tkraft-richtext"
BURST_MS = 1000
SURVEY_ROWS = 300  # how much of a selection the bar looks at
CODE_INDENT = "    "
READABLE = 4  # the contrast a coloured text has at least
APART = 10  # design pixels above a block that starts another group, such as a quote after a list
HIGHLIGHTS = (
    "#fef08a", "#fde68a", "#fed7aa", "#fecaca", "#fbcfe8", "#ddd6fe", "#bfdbfe", "#a5f3fc",
    "#99f6e4", "#bbf7d0", "#d9f99d", "#e5e7eb", "#facc15", "#fb923c", "#4ade80", "#38bdf8",
)
PICTURES = ("Pictures|*.png *.gif *.jpg *.jpeg *.webp *.bmp *.ppm *.pgm", "All files|*.*")
KIND_NAMES = {"paragraph": "Paragraph", "heading": "Heading", "bullet": "Bullet list", "number": "Numbered list", "check": "Check list",
              "quote": "Quote", "code": "Code block"}

Format = tuple[tuple[str, Any], ...]  # the formats of a piece of text, in the order of rich_format.FORMATS
Piece = tuple[str | None, Format]  # None instead of a text: the picture or rule that fills its line
Line = list[Piece]


class Para(NamedTuple):
    """What one line of the text is. A block with line breaks takes several lines: ``more`` marks all but the first."""

    type: str = "paragraph"
    level: int = 0
    align: str = "left"
    checked: bool = False
    language: str = ""
    src: str = ""
    alt: str = ""
    width: int = 0
    more: bool = False


PLAIN = Para()
_FIRST_HALF = re.compile("[\udcf0-\udcf4\ud800-\udbff]")  # what Python gets for the first byte or unit of such a character
_HALF = re.compile("[\udc80-\udcff]")


class _Change(NamedTuple):
    """One change of the text, with what it takes to go back. ``kind`` is text, look (the same text, other formats) or
    paras (only the paragraphs)."""

    kind: str
    start: str
    end_old: str
    end_new: str
    old: list[Line]
    new: list[Line]
    paras_old: list[Para]
    paras_new: list[Para]


def _format(values: dict[str, Any]) -> Format:
    return tuple((name, values[name]) for name in rich_format.FORMATS if values.get(name) is not None)


def _joined(line: Line) -> Line:
    """A line whose neighbouring pieces differ: Tk cuts its text at every mark and at the ends of the selection, which can
    even cut a character beyond U+FFFF into halves."""
    found: list[tuple[list[str] | None, Format]] = []
    for text, look_of in line:
        if text is not None and found and found[-1][0] is not None and found[-1][1] == look_of:
            found[-1][0].append(text)
        else:
            found.append((None if text is None else [text], look_of))
    pieces: Line = []
    for parts, look_of in found:
        text = None if parts is None else "".join(parts)
        if text is not None and _HALF.search(text):
            text = text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
        pieces.append((text, look_of))
    return pieces


def _base(para: Para) -> str:
    """What decides the font of a line's text besides its formats."""
    return f"h{para.level}" if para.type == "heading" else "code" if para.type == "code" else ""


def to_lines(document: Iterable[dict[str, Any]]) -> tuple[list[Line], list[Para]]:
    """The lines of text a document is shown as."""
    lines: list[Line] = []
    paras: list[Para] = []
    for block in document:
        para = Para(block["type"], block["level"], block["align"], block.get("checked", False), block.get("language", ""),
                    block.get("src", ""), block.get("alt", ""), block.get("width", 0))
        lines.append([(None, ())] if para.type in OBJECTS else [])
        paras.append(para)
        for run in block["runs"]:
            look_of = _format(run)
            for number, part in enumerate(run["text"].split("\n")):
                if number:
                    lines.append([])
                    paras.append(para._replace(more=True))
                if part:
                    lines[-1].append((part, look_of))
    return lines, paras


def _goes_on(before: Para | None, para: Para) -> bool:
    return para.more and before is not None and before._replace(more=True) == para


def to_blocks(lines: Iterable[Line], paras: Iterable[Para]) -> Iterator[dict[str, Any]]:
    """The blocks that lines of text stand for."""
    block: dict[str, Any] | None = None
    before: Para | None = None
    for line, para in zip(lines, paras):
        runs = [{"text": text, **dict(look_of)} for text, look_of in line if text is not None]
        if block is not None and _goes_on(before, para):
            last = block["runs"][-1] if block["runs"] else {"text": ""}
            block["runs"] += [{**last, "text": "\n"}, *runs]
        else:
            if block is not None:
                yield {**block, "runs": rich_format.join_runs(block["runs"])}
            block = {"type": para.type, "level": para.level, "align": para.align, "runs": runs}
            if para.type == "check":
                block["checked"] = para.checked
            elif para.type == "code":
                block["language"] = para.language
            elif para.type == "image":
                block.update(src=para.src, alt=para.alt, width=para.width)
        before = para
    if block is not None:
        yield {**block, "runs": rich_format.join_runs(block["runs"])}


# -- the link window ----------------------------------------------------------------------------------------------------


class _LinkWindow(dialogs._Modal):
    """Asks for the text and the address of a link. ``result`` is (text, address), with "" to remove it, or None."""

    def __init__(self, master: tk.Misc, text: str, address: str, check: Callable[[str], str], fixed_text: bool) -> None:
        super().__init__(master, "Link")
        self.result: tuple[str, str] | None = None
        self._check = check
        body = self.body
        self.heading(body, "Edit link" if address else "Insert link").pack(anchor="w", pady=(0, self.px(12)))
        self.words = tk.StringVar(master=self, value=text)
        self.address = tk.StringVar(master=self, value=address)
        self.entries: list[ttk.Entry] = []
        for name, variable in (("Text", self.words), ("Address", self.address)):
            ttk.Label(body, text=name).pack(anchor="w", pady=(self.px(8) if self.entries else 0, 0))
            entry = ttk.Entry(body, textvariable=variable, width=46)
            entry.pack(fill="x", pady=(self.px(6), 0))
            self.entries.append(entry)
        if fixed_text:  # several formats or lines: the text is edited in the editor
            self.entries[0].state(["disabled"])
        self.message = ttk.Label(body, text="", wraplength=self.px(380), justify="left", font=look.font(self, factor=0.92))
        self.tint(self.message, "danger").pack(anchor="w", pady=(self.px(4), 0))
        row = self.button_row()
        self.ok = self.button(row, "OK", self.accept, "Accent.TButton")
        self.cancel_button = self.button(row, "Cancel", self.dismiss)
        buttons = {self.cancel_button: self.dismiss}
        if address:
            self.remove_button = ttk.Button(row, text="Remove link", command=self.remove)
            self.remove_button.pack(side="left", padx=(0, self.px(24)))
            buttons[self.remove_button] = self.remove
        for button, command in buttons.items():
            button.bind("<Return>", lambda _event, command=command: command() or "break")  # not the window's Return
        self.first_focus = self.entries[1]
        self.entries[1].selection_range(0, "end")
        self.entries[1].icursor("end")
        look.trace(self, self.address, self._typed)
        self.bind("<Return>", lambda _event: self.accept())
        self.bind("<Escape>", lambda _event: self.dismiss())
        self.protocol("WM_DELETE_WINDOW", self.dismiss)

    def _typed(self) -> None:
        self.message.configure(text="")
        self.entries[1].state(["!invalid"])

    def accept(self) -> None:
        try:
            address = self._check(self.address.get())
        except ValueError as error:
            self.message.configure(text=str(error))
            self.entries[1].state(["invalid"])
            self.entries[1].focus_set()
            return
        self.result = (self.words.get(), address)
        self.dismiss()

    def remove(self) -> None:
        self.result = (self.words.get(), "")
        self.dismiss()


# -- the editor -----------------------------------------------------------------------------------------------------------

# Every change of the text goes through the editor, whoever makes it: a key, an input method, the find window or the
# program. The widget's own command is renamed and this one takes its place.
_WATCH = """
rename {path} {real}
proc {path} {{cmd args}} {{
    switch -glob -- $cmd {{
        ins* - del* - rep* {{
            foreach index [lrange $args 0 [expr {{[string match ins* $cmd] ? 0 : 1}}]] {{ {real} index $index }}
            return [{call} $cmd {{*}}$args]
        }}
        mark {{
            set found [uplevel 1 [list {real} mark {{*}}$args]]
            if {{[lindex $args 0] eq "set" && [lindex $args 1] eq "insert"}} {{ {call} moved }}
            return $found
        }}
        default {{ uplevel 1 [list {real} $cmd {{*}}$args] }}
    }}
}}
"""


class RichTextEditor(look.StateOption, look.Watchable, tk.Frame):
    """A rich text field. See the module text."""

    STATES = ("normal", "readonly", "disabled")

    def __init__(self, master: tk.Misc, value: Any = None, toolbar: bool = True, state: str = "normal", placeholder: str = "",
                 base_dir: str = "", on_link: Callable[[str], Any] | None = None, width: int = 60, height: int = 14,
                 max_image_width: int = 640, undo_limit: int = 200, **options: Any) -> None:
        self._check_state(state)
        ctl.whole(width, "width", 1)
        ctl.whole(height, "height", 1)
        self.max_image_width = ctl.whole(max_image_width, "max_image_width", 1)
        super().__init__(master, borderwidth=0, highlightthickness=0, **options)
        self._init_watch()
        self._init_state(state)
        self.on_link, self.base_dir = on_link, str(base_dir)
        self._focused = False
        self._paras: list[Para] = [PLAIN]
        self._shown: list[tuple[str, ...]] = [()]  # the paragraph tags that every line has now
        self._counts: list[tuple[int, ...]] = []  # the list numbering after each line, as far as it was needed
        self._tags: dict[tuple[Format, str], str] = {}
        self._formats: dict[str, Format] = {}  # the same tags, by their name
        self._para_tags: dict[str, Para] = {}
        self._pending: tuple[str, Format] | None = None  # the format for what is typed at a place
        self._changes: list[_Change] = []
        self._depth = 0
        self._burst: dict[str, Any] | None = None
        self._one_go = False
        self._pictures: dict[tuple[str, int], tk.PhotoImage] = {}
        self._broken: dict[str, str] = {}
        self._labels: list[tk.Label] = []
        self._bars: list[tk.Frame] = []
        self._decor_job = self._bar_job = False
        self._drawn_width = 0
        self._find: finding.FindReplace | None = None
        self._formatters: list[Callable[[], Any]] = []

        self.backing = fieldbox.Edge(self)
        inset = look.px(self, look.Backing.INSET)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        self.text = tk.Text(self, width=width, height=height, wrap="word", undo=False, borderwidth=0, highlightthickness=0,
                            padx=look.px(self, 14), pady=look.px(self, 10), insertwidth=look.px(self, 2))
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self._show_scroll = look.hide_when_not_needed(self.scroll)
        self.text.grid(row=2, column=0, sticky="nsew", padx=inset, pady=inset)
        self.scroll.grid(row=2, column=1, sticky="ns", padx=(0, inset), pady=look.px(self, 4))
        self.undo_manager = UndoManager(self, limit=undo_limit, merge_ms=0, bind_keys=False)
        self.bar: FormatBar | None = None
        self._line = tk.Frame(self, borderwidth=0, height=look.px(self, 1))
        self._hint = tk.Label(self.text, text=str(placeholder), anchor="nw", justify="left", borderwidth=0, padx=0, pady=0, cursor="xterm")
        self._hint.bind("<Button-1>", lambda _event: self.text.focus_set())
        self._rule = tk.PhotoImage(master=self)
        self.menu = PopupMenu(self.text)

        self._real = f"{self.text}_real"
        self._watch_text()
        self._bind_keys()
        self.text.configure(yscrollcommand=self._viewed)
        look.follow(self, self.restyle)
        if toolbar:
            self.bar = FormatBar(self, self)
            self.bar.grid(row=0, column=0, columnspan=2, sticky="ew", padx=inset, pady=(inset, 0))
            self._line.grid(row=1, column=0, columnspan=2, sticky="ew", padx=inset)
        self._apply_enabled()
        self._load(value)

    # -- the text widget ------------------------------------------------------------------------------------

    def _watch_text(self) -> None:
        call = self.text.register(self._command)
        self.tk.eval(_WATCH.format(path=self.text, real=self._real, call=call))

        def restore(event: tk.Event) -> None:
            if event.widget is self.text:  # Tk has deleted the renamed command, not the one in its place
                self.tk.deletecommand(str(self.text))

        self.text.bind("<Destroy>", restore, add="+")

    def _raw(self, *args: Any) -> Any:
        return self.tk.call(self._real, *args)

    def _command(self, command: str, *args: str) -> str:
        """What was asked of the text widget by a key binding, another module or the program."""
        if command == "moved":
            self._format_later()
        elif self.state != "normal":
            return ""
        elif command.startswith("ins"):
            self._type(args[0], "".join(args[1::2]))
        elif command.startswith("del"):
            pairs = [(args[place], args[place + 1] if place + 1 < len(args) else f"{args[place]}+1c") for place in range(0, len(args), 2)]
            for start, end in reversed(pairs):
                self._erase(start, end)
        else:
            self._erase(args[0], args[1])
            self._type(args[0], "".join(args[2::2]))
        return ""

    def _at(self, index: str) -> str:
        """An index as line.column, not after the end of the text. Tcl 8.6 has a place in the middle of a character beyond
        U+FFFF, where a change would break it: that is the place before the character."""
        found = self.text.index(index)
        row, column = found.split(".")
        if column != "0" and _FIRST_HALF.fullmatch(self.text.get(f"{row}.{int(column) - 1}", found)):
            found = f"{row}.{int(column) - 1}"
        return self.text.index("end-1c") if self.text.compare(found, ">", "end-1c") else found

    @staticmethod
    def _row(index: str) -> int:
        return int(index.split(".")[0])

    def _units(self, text: str) -> int:
        """How many columns a text takes: Tcl 8.6 counts a character beyond U+FFFF as two."""
        return len(text) if text.isascii() or max(text) < "\U00010000" else int(self.tk.call("string", "length", text))

    # -- changing the text: everything ends in _change, and undo runs _apply again -----------------------------------------

    def _slice(self, start: str, end: str) -> list[Line]:
        """The text between two places, line by line, with its formats."""
        lines: list[Line] = [[]]
        if not self.text.compare(start, "<", end):
            return lines
        now = next((name for name in self.text.tag_names(start) if name in self._formats), "")
        for kind, value, _index in self.text.dump(start, end, text=True, tag=True, image=True):
            if kind == "tagon":
                now = value if value in self._formats else now
            elif kind == "tagoff":
                now = "" if value == now else now
            elif kind == "image":
                lines[-1].append((None, ()))
            else:
                for number, part in enumerate(value.split("\n")):
                    if number:
                        lines.append([])
                    if part:
                        lines[-1].append((part, self._formats.get(now, ())))
        return [_joined(line) if len(line) > 1 else line for line in lines]

    def _change(self, start: str, end: str, lines: list[Line], paras: list[Para], kind: str = "text") -> str:
        """Put ``lines`` in the place of what is between two indices, make the lines they fall on ``paras``, and remember
        how to go back. Returns the index after the new text."""
        first, last = self._row(start), self._row(end)
        before = self._paras[first - 1:last]
        column = self._units("".join(text or "\ufffc" for text, _look in lines[-1])) if kind == "text" else 0
        after = f"{first + len(lines) - 1}.{column + (int(start.split('.')[1]) if len(lines) == 1 else 0)}"
        if kind == "text":
            # The font of a text depends on its line: what stays of a line whose kind changes is written again too.
            if _base(before[0]) != _base(paras[0]) and not start.endswith(".0"):
                lines = [self._slice(f"{first}.0", start)[0] + lines[0], *lines[1:]]
                start = f"{first}.0"
            if _base(before[-1]) != _base(paras[-1]) and self.text.compare(end, "<", f"{last}.end"):
                lines = [*lines[:-1], lines[-1] + self._slice(end, f"{last}.end")[0]]
                end = self.text.index(f"{last}.end")
        elif all(_base(old) == _base(new) for old, new in zip(before, paras)) and kind == "paras":
            lines = []
        else:
            kind = "look"
        lines = [[(text, () if para.type == "code" else look_of) for text, look_of in line] for line, para in zip(lines, paras)]
        old = [] if kind == "paras" else self._slice(start, end)
        if kind == "look" and [[part[0] for part in line] for line in old] == [[part[0] for part in line] for line in lines] and old == lines and before == paras:
            return after
        change = _Change(kind, start, end, "", old, lines, before, paras)
        change = change._replace(end_new=self._apply(kind, start, end, lines, paras))
        self._changes.append(change)
        return after

    def _apply(self, kind: str, start: str, end: str, lines: list[Line], paras: list[Para]) -> str:
        first, last = self._row(start), self._row(end)
        state = str(self.text.cget("state"))
        self._raw("configure", "-state", "normal")
        try:
            if kind == "text":
                held = tuple({name: None for shown in self._shown[first - 1:last] for name in shown})
                if start != end:
                    self._raw("delete", start, end)
                end = self._write(start, lines, paras)
                self._shown[first - 1:last] = [held] * len(paras)
            elif kind == "look":
                self._retag(first, start, end, lines, paras)
            self._paras[first - 1:last] = paras
            del self._counts[first - 1:]
            self._dress(first, first + len(paras) - 1)
        finally:
            self._raw("configure", "-state", state)
        return end

    def _write(self, start: str, lines: list[Line], paras: list[Para]) -> str:
        """Insert lines and return the index after them."""
        self._raw("mark", "set", "rich_end", start)
        self._raw("mark", "gravity", "rich_end", "right")
        parts: list[Any] = []
        plain: list[str] = []

        def flush() -> None:
            if plain:
                parts.extend(("".join(plain), ()))
                plain.clear()
            if parts:
                self._raw("insert", "rich_end", *parts)
                parts.clear()

        for number, (line, para) in enumerate(zip(lines, paras)):
            if number:
                plain.append("\n")
            for text, look_of in line:
                if text is None:
                    flush()
                    gap = 0 if para.type == "rule" else look.px(self, 3)
                    self._raw("image", "create", "rich_end", "-image", self._picture(para), "-padx", gap, "-pady", gap)
                elif tag := self._tag(look_of, _base(para)):
                    if plain:
                        parts.extend(("".join(plain), ()))
                        plain.clear()
                    parts.extend((text, (tag,)))
                else:
                    plain.append(text)
        flush()
        end = str(self._raw("index", "rich_end"))
        self._raw("mark", "unset", "rich_end")
        return end

    def _retag(self, first: int, start: str, end: str, lines: list[Line], paras: list[Para]) -> None:
        for tag in {name for name in self._raw("tag", "names", start) if name in self._formats} | {
                value for kind, value, _index in self.text.dump(start, end, tag=True) if kind == "tagon" and value in self._formats}:
            self._raw("tag", "remove", tag, start, end)
        places: dict[str, list[str]] = {}
        for number, (line, para) in enumerate(zip(lines, paras)):
            row, column = first + number, int(start.split(".")[1]) if not number else 0
            for text, look_of in line:
                wide = 1 if text is None else self._units(text)
                if text is not None and (tag := self._tag(look_of, _base(para))):
                    places.setdefault(tag, []).extend((f"{row}.{column}", f"{row}.{column + wide}"))
                column += wide
        for tag, ranges in places.items():
            self._raw("tag", "add", tag, *ranges)

    @contextlib.contextmanager
    def _step(self, name: str, typing: bool = False) -> Iterator[None]:
        """What changes inside is one undo step. ``typing`` lets it join the step before it."""
        self._depth += 1
        caret = self._at("insert")
        try:
            yield
        finally:
            self._depth -= 1
            if not self._depth and self._changes:
                changes, self._changes = self._changes, []
                self._record(name, changes, caret, typing)
                self._after_change()

    def _record(self, name: str, changes: list[_Change], caret: str, typing: bool) -> None:
        now, burst = time.monotonic(), self._burst
        if typing and burst is not None and self.undo_manager.undo_name == name == burst["name"] and not self.undo_manager.can_redo:
            touches = changes[0].start == burst["end"] or changes[-1].end_old == burst["end"]
            if self._one_go or (touches and (now - burst["time"]) * 1000 <= BURST_MS):
                burst["changes"].extend(changes)
                burst.update(end=changes[-1].end_new, time=now)
                self._go_on()
                return
        self.undo_manager.record(name, lambda: self._revert(changes, caret), lambda: self._repeat(changes))
        self._burst = {"name": name, "changes": changes, "end": changes[-1].end_new, "time": now} if typing else None
        if typing:
            self._go_on()

    def _go_on(self) -> None:
        """What other code changes before the event loop is idle again is one step, wherever it is."""
        if not self._one_go:
            self._one_go = True
            look.later(self, lambda: setattr(self, "_one_go", False))

    def _revert(self, changes: list[_Change], caret: str) -> None:
        for change in reversed(changes):
            self._apply(change.kind, change.start, change.end_new, change.old, change.paras_old)
        self._undone(caret)

    def _repeat(self, changes: list[_Change]) -> None:
        for change in changes:
            self._apply(change.kind, change.start, change.end_old, change.new, change.paras_new)
        self._undone(changes[-1].end_new)

    def _undone(self, caret: str) -> None:
        self._burst = self._pending = None
        self.text.tag_remove("sel", "1.0", "end")
        self.text.mark_set("insert", caret)
        self.text.see("insert")
        self._after_change()

    def _after_change(self) -> None:
        self._place_hint()
        self._decorate_later()
        self._format_later()
        self._changed()

    # -- typing and erasing -------------------------------------------------------------------------------------

    def _format_at(self, index: str) -> Format:
        """The format of the character at an index."""
        return next((self._formats[name] for name in self.text.tag_names(index) if name in self._formats), ())

    def _typing_format(self, index: str) -> Format:
        """The format that text typed at a place gets: that of the character before it. A link does not grow at its end."""
        if self._pending is not None and self._pending[0] == index:
            return self._pending[1]
        if index.endswith(".0"):
            found = self._format_at(index) if self.text.compare(index, "<", f"{index} lineend") else ()
            return tuple(item for item in found if item[0] != "link")
        found = self._format_at(f"{index}-1c")
        link = dict(found).get("link")
        after = dict(self._format_at(index)) if self.text.compare(index, "<", f"{index} lineend") else {}
        return tuple(item for item in found if item[0] != "link") if link and after.get("link") != link else found

    def _type(self, index: str, text: str) -> None:
        """Insert plain text the way typing does."""
        text = rich_format.clean_text(text)
        if not text:
            return
        index = self._at(index)
        para, parts = self._paras[self._row(index) - 1], text.split("\n")
        look_of = self._typing_format(index)
        lines: list[Line] = [[(part, look_of)] if part else [] for part in parts]
        with self._step("Typing", typing=True):
            if para.type in OBJECTS:  # beside a picture or a rule: a paragraph of its own
                fresh = [PLAIN] * len(lines)
                if index.endswith(".0"):
                    self._change(index, index, [*lines, []], [*fresh, para])
                else:
                    self._change(index, index, [[], *lines], [para, *fresh])
            else:
                follow = para._replace(more=para.type == "code", checked=False)
                self._change(index, index, lines, [para, *[follow] * (len(lines) - 1)])
        self._pending = None

    def _erase(self, start: str, end: str) -> None:
        """Delete text. A picture or a rule never shares its line with text."""
        start, end = self._at(start), self._at(end)
        if not self.text.compare(start, "<", end):
            return
        first, last = self._row(start), self._row(end)
        head, tail = self._paras[first - 1], self._paras[last - 1]
        if first == last:
            para = PLAIN if head.type in OBJECTS else head
        else:
            head_left = not start.endswith(".0")
            tail_left = self.text.compare(end, "<", f"{last}.end")
            if head_left and tail_left and (head.type in OBJECTS or tail.type in OBJECTS):
                if head.type in OBJECTS:  # keep the line end after the picture
                    start, first = f"{first + 1}.0", first + 1
                    if not self.text.compare(start, "<", end):
                        return
                    para = tail
                else:
                    end = self.text.index(f"{end}-1c")
                    if not self.text.compare(start, "<", end):
                        return
                    para = head
            elif head_left:
                para = head
            elif tail_left or end.endswith(".0"):  # whole lines: the one after them stays what it is
                para = tail
            else:
                para = PLAIN if head.type in OBJECTS else head
        if para.more and first == 1:
            para = para._replace(more=False)
        look_of = self._format_at(start)
        behind = self.text.compare("insert", "!=", start) or bool(self.text.tag_ranges("sel"))
        with self._step("Typing", typing=True):
            self._change(start, end, [[]], [para])
        self._pending = (start, look_of) if behind and look_of else None

    # -- what is shown -------------------------------------------------------------------------------------------

    def _continues(self, number: int) -> bool:
        """Whether a line (counted from 0) belongs to the block of the line before it."""
        return self._paras[number].more and number > 0 and _goes_on(self._paras[number - 1], self._paras[number])

    def _tags_of(self, number: int) -> tuple[str, ...]:
        para = self._paras[number]
        found = [self._para_tag(para)]
        after = self._paras[number + 1] if number + 1 < len(self._paras) else None
        above, below = self._continues(number), after is not None and self._continues(number + 1)
        if para.type == "code":
            found += [] if above else ["code_first"]
            found += [] if below else ["code_last"]
        else:
            found += ["joined_above"] if above else ["after_code"] if number and self._paras[number - 1].type == "code" else []
            found += ["joined_below"] if below else ["before_code"] if after is not None and after.type == "code" else []
        if not number:
            found += ["top"] if para.type == "heading" else []
        elif not above and self._apart(self._paras[number - 1], para):
            found.append("apart")
        return tuple(found)

    @staticmethod
    def _apart(before: Para, para: Para) -> bool:
        """Whether two blocks are of different groups and need a space between them. Headings, code and the objects have
        their own."""
        if before.type == para.type or before.type not in ("paragraph", "quote", *LISTS) or para.type not in ("paragraph", "quote", *LISTS):
            return False
        inside = before.type in LISTS and para.type in LISTS and (before.level or para.level)
        return not inside and not (before.type == "paragraph" and para.type in LISTS)

    def _dress(self, first: int, last: int) -> None:
        """Give lines the tags of their paragraphs. The lines beside them may look different now too."""
        low, high = max(1, first - 1), min(len(self._paras), last + 1)
        row = low
        while row <= high:
            tags, held, end = self._tags_of(row - 1), self._shown[row - 1], row
            while end < high and self._shown[end] == held and self._tags_of(end) == tags:
                end += 1
            inside = row <= last and end >= first
            if tags != held or inside:
                for name in held:
                    if name not in tags:
                        self._raw("tag", "remove", name, f"{row}.0", f"{end + 1}.0")
                for name in tags:
                    self._raw("tag", "add", name, f"{row}.0", f"{end + 1}.0")
                self._shown[row - 1:end] = [tags] * (end - row + 1)
            row = end + 1

    def _para_tag(self, para: Para) -> str:
        name = f"para-{para.type}-{para.level}-{para.align}{'-done' if para.checked else ''}"
        if name not in self._para_tags:
            self._para_tags[name] = para
            self._style_para(name, para)
            self._raw("tag", "lower", name)  # the tags of text and of joined lines count more
        return name

    def _indent(self, para: Para) -> int:
        return look.px(self, 30 + 26 * para.level) if para.type in LISTS else look.px(self, 18) if para.type == "quote" else 0

    def _style_para(self, name: str, para: Para) -> None:
        palette, px, left = self._colours(), lambda value: look.px(self, value), self._indent(para)
        wanted: dict[str, Any] = {"justify": para.align, "lmargin1": left, "lmargin2": left, "spacing1": px(4), "spacing2": px(3),
                                  "spacing3": px(4)}
        if para.type == "heading":
            wanted.update(font=self._font((), _base(para)), spacing1=px({1: 14, 2: 12, 3: 10}[para.level]), spacing3=px(5))
        elif para.type in LISTS:
            wanted.update(spacing1=px(2), spacing3=px(2))
        elif para.type == "quote":
            wanted.update(spacing1=px(3), spacing3=px(3))
        elif para.type == "code":
            side, shade = px(14), palette["code"]
            wanted.update(font=self._font((), "code"), background=shade, lmargin1=side, lmargin2=side, rmargin=side, lmargincolor=shade,
                          rmargincolor=shade, spacing1=px(1), spacing3=px(1))
        if para.type == "quote" or para.checked:
            wanted["foreground"] = palette["muted"]
        self.text.tag_configure(name, **wanted)

    def _tag(self, look_of: Format, base: str) -> str:
        """The tag for text with a format on a line of a kind: Tk does not combine the fonts of two tags."""
        if not look_of or base == "code":
            return ""
        name = self._tags.get((look_of, base))
        if name is None:
            name = self._tags[(look_of, base)] = f"look{len(self._tags)}"
            self._formats[name] = look_of
            self._style_text(name, look_of, base)
            self._raw("tag", "raise", "sel")  # or a background hides the selection
        return name

    def _font(self, look_of: Format, base: str) -> tkfont.Font:
        wanted = dict(look_of)
        fixed = base == "code" or "code" in wanted
        name = "TkFixedFont" if fixed else "TkDefaultFont"
        factor = HEADING_SCALE[int(base[1:])] if base.startswith("h") else 1.0
        if "size" in wanted:
            points = abs(int(tkfont.nametofont(name, root=self._root()).actual("size"))) or 10
            factor = wanted["size"] / points
        weight = "bold" if "bold" in wanted or base.startswith("h") else "normal"
        found = look.font(self, name, factor, weight, "italic" if "italic" in wanted else "roman")
        if "family" not in wanted or fixed:
            return found
        kept: dict[tuple[str, str], tkfont.Font] = self._root().__dict__.setdefault("_tkraft_rich_fonts", {})
        key = (str(found), wanted["family"])
        if key not in kept:
            kept[key] = found.copy()
            kept[key].configure(family=wanted["family"])
            theme_api.hold_font(self, kept[key])
        return kept[key]

    def _style_text(self, name: str, look_of: Format, base: str) -> None:
        palette, wanted = self._colours(), dict(look_of)
        back = wanted.get("highlight") or (palette["code"] if "code" in wanted and not base else "")
        behind = back or palette["field"]
        ink = wanted.get("color") or (palette["accent"] if "link" in wanted else "")
        if self.state == "disabled":
            ink = palette["ink"]
        elif ink:
            ink = self._readable(ink, behind, palette)
        elif back and "highlight" in wanted:  # a light colour under light text in dark mode
            ink = max((palette["ink"], palette["field"]), key=lambda colour: theme_api.contrast_ratio(colour, back))
        self.text.tag_configure(name, font=self._font(look_of, base), foreground=ink, background=back,
                                underline="underline" in wanted or "link" in wanted, overstrike="strike" in wanted)

    def _readable(self, ink: str, behind: str, palette: dict[str, str]) -> str:
        """``ink``, moved towards black or white when it cannot be read on ``behind``, as black text in dark mode."""
        if theme_api.contrast_ratio(ink, behind) >= READABLE:
            return ink
        ends = (palette["ink"], palette["field"])
        far = max(ends, key=lambda colour: theme_api.contrast_ratio(colour, behind))
        for amount in (0.25, 0.5, 0.75):
            mixed = look.blend(self, ink, far, amount)
            if theme_api.contrast_ratio(mixed, behind) >= READABLE:
                return mixed
        return far

    def _colours(self) -> dict[str, str]:
        palette, state = look.colours(self), self.state
        field = palette["surface"] if state == "normal" else palette["surface_alt"]
        off = state == "disabled"
        shade = palette["surface_alt"] if state == "normal" else look.blend(self, palette["surface_alt"], palette["text"], 0.06)
        return {**palette, "field": field, "ink": palette["text_disabled" if off else "text"], "muted": palette["text_disabled" if off else "text_muted"],
                "code": shade}

    def restyle(self) -> None:
        """Colour everything for the present state and theme."""
        palette = self._colours()
        super().configure(background=palette["field"])
        self.text.configure(background=palette["field"], foreground=palette["ink"], insertbackground=palette["ink"], font=look.font(self),
                            selectbackground=palette["accent"], inactiveselectbackground=palette["accent"],
                            selectforeground=palette["accent_text"], cursor="arrow" if self.state == "disabled" else "xterm",
                            takefocus=0 if self.state == "disabled" else 1)
        fieldbox.paint_bar(self.scroll, palette["field"])
        self._line.configure(background=palette["border"])
        self._hint.configure(background=palette["field"], foreground=palette["text_disabled" if self.state == "disabled" else "text_muted"],
                             font=look.font(self))
        px = lambda value: look.px(self, value)  # noqa: E731
        for name, spaces in {"joined_above": {"spacing1": 0}, "joined_below": {"spacing3": px(2)}, "before_code": {"spacing3": px(12)},
                             "after_code": {"spacing1": px(12)}, "code_first": {"spacing1": px(10)}, "code_last": {"spacing3": px(10)},
                             "top": {"spacing1": px(4)}, "apart": {"spacing1": px(APART)}}.items():
            self.text.tag_configure(name, **spaces)
        for name, para in self._para_tags.items():
            self._style_para(name, para)
        for (look_of, base), name in self._tags.items():
            self._style_text(name, look_of, base)
        self._edge()
        self._draw_rule()
        for (source, _width), picture in self._pictures.items():
            if source in self._broken:
                self._draw_missing(picture)
        self._place_hint()
        for bar in self._bars:
            bar.configure(background=palette["border"])
        for label in self._labels:
            label.__dict__["seen"] = None
        self._decorate_later()

    def _edge(self) -> None:
        palette = self._colours()
        self.backing.paint(palette["field"], *look.field_edge(self, palette, self._focused and self.state != "disabled"))
        if self.bar is not None and self.bar.cget("background") != self.bar.ground(palette["field"]):
            self.bar.restyle()

    def _apply_enabled(self) -> None:
        self.text.configure(state="normal" if self.state == "normal" else "disabled")
        self.restyle()
        self._format_later()

    def _focus_changed(self, focused: bool) -> None:
        self._focused = focused
        self._edge()

    def _place_hint(self) -> None:
        if self._hint.cget("text") and self._is_empty():
            self._hint.place(x=look.px(self, 14), y=look.px(self, 14), bordermode="outside")
        else:
            self._hint.place_forget()

    @property
    def placeholder(self) -> str:
        """The grey text of an empty editor."""
        return str(self._hint.cget("text"))

    @placeholder.setter
    def placeholder(self, text: Any) -> None:
        self._hint.configure(text="" if text is None else str(text))
        self._place_hint()

    def _is_empty(self) -> bool:
        return self._paras == [PLAIN] and self.text.index("end-1c") == "1.0"

    # -- what stands beside the text: bullets, numbers, check boxes, and the bars of quotes ------------------------------

    def _viewed(self, first: str, last: str) -> None:
        self._show_scroll(first, last)
        self._decorate_later()

    def _decorate_later(self) -> None:
        if not self._decor_job:
            self._decor_job = True
            look.later(self, self._decorate)

    def _count(self, number: int) -> int:
        """The number of a list item. The numbering is kept, so that scrolling does not count a long list again."""
        while len(self._counts) <= number:
            place = len(self._counts)
            before = self._counts[-1] if place else ()
            para = self._paras[place]
            self._counts.append(before if self._continues(place) else rich_format.next_counts(before, para.type, para.level))
        return self._counts[number][-1]

    def _decorate(self) -> None:
        """Put the decorations beside the lines that are in view. They are not part of the text."""
        self._decor_job = False
        high = self.text.winfo_height()
        number = self._row(self.text.index("@0,0")) - 1
        labels: list[tuple[int, tuple[Any, ...], int, int]] = []
        bars: list[tuple[int, int]] = []
        edge = look.px(self, 14)
        while number < len(self._paras):
            row, para = number + 1, self._paras[number]
            info = self.text.dlineinfo(f"{row}.0")
            if info is None and self.text.compare(f"{row}.0", ">", "@0,0"):
                break
            if info is not None and para.type in LISTS and not self._continues(number):
                x, top, base = info[0] - look.px(self, 8), info[1], info[4]
                if para.type == "number":
                    labels.append((number, ("number", f"{self._count(number)}."), x, top + base))
                else:
                    labels.append((number, (para.type, para.checked, para.level % 3), x, top + base))
            elif info is not None and para.type == "image" and para.src in self._broken:
                labels.append((number, ("note", f"{para.alt or os.path.basename(para.src)[:80]}: {self._broken[para.src]}"),
                               info[0] + info[2] + look.px(self, 8), info[1] + info[3] // 2))
            if para.type == "code" and number and self._paras[number - 1].type == "code" and not self._continues(number) and info is not None:
                bars.append((info[1], -look.px(self, 6)))  # a gap between two blocks of code
            if para.type == "quote":
                end = self.text.dlineinfo(f"{row}.end")
                top, bottom = info[1] if info else 0, end[1] + end[3] if end else high
                if info and "apart" in self._shown[number]:
                    top += look.px(self, APART) - look.px(self, 3)
                if end and "before_code" in self._shown[number]:
                    bottom -= look.px(self, 12) - look.px(self, 3)
                if bars and bars[-1][0] + bars[-1][1] == top and bars[-1][1] > 0:
                    bars[-1] = (bars[-1][0], bars[-1][1] + bottom - top)
                else:
                    bars.append((top, bottom - top))
            number += 1
        palette = self._colours()
        while len(self._bars) < len(bars):
            self._bars.append(self._beside(tk.Frame(self.text, borderwidth=0)))
        for bar, (top, tall) in zip(self._bars, bars):
            if tall < 0:
                bar.configure(background=palette["field"])
                bar.place(x=0, y=top, relwidth=1, height=-tall, bordermode="outside")
            else:
                bar.configure(background=palette["border"])
                bar.place(x=edge, y=top, relwidth=0, width=look.px(self, 3), height=tall, bordermode="outside")
        for bar in self._bars[len(bars):]:
            bar.place_forget()
        while len(self._labels) < len(labels):
            label = self._beside(tk.Label(self.text, borderwidth=0, padx=0, pady=0))
            label.bind("<Button-1>", lambda event: self._label_clicked(event.widget))
            self._labels.append(label)
        for label, (number, what, x, y) in zip(self._labels, labels):
            label.__dict__["number"] = number
            if label.__dict__.get("seen") != what:
                label.__dict__["seen"] = what
                self._draw_label(label, what, palette)
            if what[0] == "note":
                label.place(x=x, y=y, anchor="w", bordermode="outside")
            elif what[0] == "number":
                label.place(x=x, y=y - look.font(self).metrics("ascent"), anchor="ne", bordermode="outside")
            else:  # in the middle of the small letters
                label.place(x=x, y=y - round(look.font(self).metrics("ascent") * 0.36), anchor="e", bordermode="outside")
        for label in self._labels[len(labels):]:
            label.place_forget()

    def _beside(self, widget: Any) -> Any:
        """A decoration lets the wheel through to the text."""
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            widget.bind(sequence, self._wheel)
        if not isinstance(widget, tk.Label):
            widget.bind("<Button-1>", lambda _event: self.text.focus_set())
        return widget

    def _wheel(self, event: tk.Event) -> str:
        self.text.yview_scroll(inputs.wheel_units(event, str(self.tk.call("tk", "windowingsystem"))) * inputs.TEXT_LINES_PER_NOTCH, "units")
        return "break"

    def _draw_label(self, label: tk.Label, what: tuple[Any, ...], palette: dict[str, str]) -> None:
        label.configure(background=palette["field"], font=look.font(self), foreground=palette["muted"], cursor="arrow")
        if what[0] in ("number", "note"):
            label.configure(text=what[1], image="")
            return
        if what[0] == "check":
            pictures = look.check_images(self, palette, enabled=self.state != "disabled")
            picture = pictures["on" if what[1] else "off"]
            label.configure(cursor="hand2" if self.state == "normal" else "arrow")
        else:
            size, colour = look.px(self, 6), palette["muted"]
            picture = [paint.disc(self, size, colour), paint.disc(self, size, "", colour, max(1, look.px(self, 1))),
                       paint.box(self, size, size, 1, colour)][what[2]]
        label.configure(text="", image=picture)
        label.__dict__["picture"] = picture

    def _label_clicked(self, label: Any) -> None:
        number = label.__dict__["number"]
        if self.state == "disabled" or number >= len(self._paras):
            return
        self.text.focus_set()
        if self._paras[number].type == "check":
            self.toggle_check(number + 1)
        else:
            self.text.tag_remove("sel", "1.0", "end")
            self.text.mark_set("insert", f"{number + 1}.0")

    def _resized(self, event: tk.Event) -> None:
        if event.width != self._drawn_width:
            self._drawn_width = event.width
            self._draw_rule()
            self._hint.configure(wraplength=max(1, event.width - 2 * look.px(self, 14)))
        self._decorate_later()

    # -- pictures --------------------------------------------------------------------------------------------------

    def _draw_rule(self) -> None:
        """One picture for every rule, as wide as the text."""
        width, high, line = max(1, self.text.winfo_width() - 2 * look.px(self, 14)), look.px(self, 17), look.px(self, 1)
        self._rule.blank()
        self._rule.configure(width=width, height=high)
        self._rule.put(self._colours()["border"], to=(0, high // 2, width, high // 2 + line))

    def _picture(self, para: Para) -> tk.PhotoImage:
        if para.type == "rule":
            return self._rule
        key = (para.src, para.width)
        if key not in self._pictures:
            try:
                self._pictures[key] = self._open_picture(para)
                self._broken.pop(para.src, None)
            except (imaging.ImagingError, OSError, ValueError) as error:
                self._broken[para.src] = str(error)
                self._pictures[key] = tk.PhotoImage(master=self)
                self._draw_missing(self._pictures[key])
        return self._pictures[key]

    def _draw_missing(self, picture: tk.PhotoImage) -> None:
        shown = icons.image(self, "image", look.px(self, 24), self._colours()["muted"])
        picture.blank()
        picture.configure(width=shown.width(), height=shown.height())
        self.tk.call(picture, "copy", shown)

    def _open_picture(self, para: Para) -> tk.PhotoImage:
        source, made = para.src, ""
        if source.startswith("data:"):
            kind, _comma, data = source.partition(",")
            if not rich_format.safe_picture(source):
                raise ValueError("not a picture")
            try:
                raw = base64.b64decode(data, validate=True)
            except binascii.Error:
                raise ValueError("the picture is damaged") from None
            handle, made = tempfile.mkstemp(suffix="." + kind.split("/")[1].split(";")[0])
            with os.fdopen(handle, "wb") as file:
                file.write(raw)
            path = made
        elif source.lower().startswith(("http:", "https:")):
            raise ValueError("web pictures are not loaded")
        elif source.startswith(("//", "\\\\")) or not rich_format.safe_picture(source):  # opening //server/file signs in there
            raise ValueError("not a file of this computer")
        else:
            path = os.path.join(self.base_dir, source)
            if os.path.exists(path) and not os.path.isfile(path):  # reading a device or a pipe may never end
                raise ValueError("not a file")
        try:
            opened = imaging.open_picture(self, path)
            room = look.px(self, self.max_image_width)
            width = max(1, min(look.px(self, para.width) if para.width else opened.width, room))
            return opened.render("stretch", width, max(1, round(opened.height * width / opened.width)), 1.0)
        finally:
            if made:
                os.unlink(made)

    # -- the document -------------------------------------------------------------------------------------------------

    def blocks(self) -> Iterator[dict[str, Any]]:
        """The blocks of the document in order, each a dictionary as ``rich_format`` describes."""
        if self._is_empty():
            return iter(())
        return to_blocks(self._slice("1.0", "end-1c"), list(self._paras))

    @property
    def value(self) -> list[dict[str, Any]]:
        """The document, a list of blocks (see ``rich_format``). Setting it forgets the undo steps."""
        return list(self.blocks())

    @value.setter
    def value(self, document: Any) -> None:
        document = rich_format.clean(document)
        changed = document != self.value
        self._load(document)
        if changed:
            self._changed()

    def _load(self, document: Any) -> None:
        lines, paras = to_lines(rich_format.blocks(document))
        self._pictures.clear()
        self._broken.clear()
        self._apply("text", "1.0", self.text.index("end-1c"), lines or [[]], paras or [PLAIN])
        self.undo_manager.clear()
        self._burst = self._pending = None
        self.text.tag_remove("sel", "1.0", "end")
        self.text.mark_set("insert", "1.0")
        self.text.yview_moveto(0)
        self._place_hint()
        self._decorate_later()
        self._format_later()

    @property
    def plain_text(self) -> str:
        """The text without formats, one line for each block."""
        return rich_format.plain_text(self.blocks())

    def to_markdown(self) -> str:
        """The document as Markdown."""
        return rich_format.to_markdown(self.blocks())

    def from_markdown(self, text: str) -> None:
        """Show a Markdown text; sets ``value``."""
        self.value = rich_format.from_markdown(text)

    def to_html(self) -> str:
        """The document as a piece of HTML."""
        return rich_format.to_html(self.blocks())

    def from_html(self, text: str) -> None:
        """Show a piece of HTML; sets ``value``."""
        self.value = rich_format.from_html(text)

    # -- undo --------------------------------------------------------------------------------------------------------

    def undo(self) -> bool:
        """Take back the last step; False when there is none or the editor cannot be edited."""
        return self.state == "normal" and self.undo_manager.undo()

    def redo(self) -> bool:
        """Do again what was undone last."""
        return self.state == "normal" and self.undo_manager.redo()

    # -- character formats ----------------------------------------------------------------------------------------------

    def _selection(self) -> tuple[str, str] | None:
        found = self.text.tag_ranges("sel")
        if not found:
            return None
        start, end = self._at(str(found[0])), self._at(str(found[-1]))
        return (start, end) if self.text.compare(start, "<", end) else None

    def _survey(self) -> list[Format]:
        """The formats in the selection (its first part when it is long), or the one at the cursor."""
        chosen = self._selection()
        if chosen is not None:
            start, end = chosen
            if self._row(end) - self._row(start) > SURVEY_ROWS:
                end = f"{self._row(start) + SURVEY_ROWS}.0"
            found = {look_of for line in self._slice(start, end) for text, look_of in line if text is not None}
            if found:
                return list(found)
        return [self._typing_format(self._at("insert"))]

    @property
    def format(self) -> dict[str, Any]:
        """The formats that all of the selection has, or that typing goes on with, as the keys of a run."""
        first, *rest = (dict(look_of) for look_of in self._survey())
        return {name: value for name, value in first.items() if all(other.get(name) == value for other in rest)}

    def set_format(self, **formats: Any) -> None:
        """Set formats of the selection, or of what is typed next: ``bold=True``, ``color="#b91c1c"``, ``size=None`` (None
        or False takes a format away). The names are those of a run in ``rich_format``."""
        values = {}
        for name, value in formats.items():
            if name in ("color", "highlight"):
                value = pickers.as_colour(self, value, name)
            values[name] = rich_format.check_format(name, value)
        if self.state != "normal" or not values:
            return
        name = next(iter(values)).capitalize() if len(values) == 1 else "Format"
        self._look_at(lambda look_of: _format({**dict(look_of), **values}), name)

    def _look_at(self, change: Callable[[Format], Format], name: str) -> None:
        """Pass the formats of the selection, or the one for typing, through a function."""
        chosen = self._selection()
        if chosen is None:
            index = self._at("insert")
            self._pending = (index, change(self._typing_format(index)))
            self._burst = None
            self._format_later()
            return
        start, end = chosen
        paras = self._paras[self._row(start) - 1:self._row(end)]
        lines = [[(text, look_of if text is None else change(look_of)) for text, look_of in line] for line in self._slice(start, end)]
        with self._step(name):
            self._change(start, end, lines, paras, "look")

    def toggle(self, name: str) -> None:
        """Switch ``bold``, ``italic``, ``underline``, ``strike`` or ``code``: off when all of the selection has it."""
        if name not in rich_format.FLAGS:
            raise ValueError(f"name must be one of {', '.join(rich_format.FLAGS)}, not {name!r}")
        chosen = self._selection()
        if chosen is None:
            on = name in dict(self._typing_format(self._at("insert")))
        else:
            first = self._row(chosen[0]) - 1
            found = [name in dict(look_of) for number, line in enumerate(self._slice(*chosen)) for text, look_of in line
                     if text is not None and self._paras[first + number].type != "code"]
            on = bool(found) and all(found)
        self.set_format(**{name: not on})

    def clear_format(self) -> None:
        """Take every format but a link from the selection, or from what is typed next."""
        if self.state == "normal":
            self._look_at(lambda look_of: tuple(item for item in look_of if item[0] == "link"), "Clear format")

    # -- paragraph formats -------------------------------------------------------------------------------------------------

    def _rows(self) -> tuple[int, int]:
        """The first and last line of the blocks that the selection or the cursor touches."""
        chosen = self._selection()
        first, last = (self._row(chosen[0]), self._row(chosen[1])) if chosen else (self._row(self._at("insert")),) * 2
        if chosen and last > first and chosen[1].endswith(".0"):
            last -= 1  # the selection ends before the first character of the line
        while self._continues(first - 1):
            first -= 1
        while last < len(self._paras) and self._continues(last):
            last += 1
        return first, last

    def _set_paras(self, first: int, paras: list[Para], name: str) -> None:
        last = first + len(paras) - 1
        if paras == self._paras[first - 1:last]:
            return
        start, end = f"{first}.0", self.text.index(f"{last}.end")
        with self._step(name):
            same = all(_base(old) == _base(new) for old, new in zip(self._paras[first - 1:last], paras))
            self._change(start, end, [] if same else self._slice(start, end), paras, "paras")

    @property
    def block(self) -> dict[str, Any]:
        """``type``, ``level`` and ``align`` of the block with the cursor (the first of a selection)."""
        para = self._paras[self._rows()[0] - 1]
        return {"type": para.type, "level": para.level, "align": para.align}

    def set_block(self, kind: str, level: int | None = None, language: str = "") -> None:
        """Make the chosen blocks a "paragraph", "heading" (level 1 to 3), "bullet", "number", "check", "quote" or "code".
        Pictures and rules stay what they are. Code has no formats, so they are lost."""
        if kind not in KIND_NAMES:
            raise ValueError(f"kind must be one of {', '.join(KIND_NAMES)}, not {kind!r}")
        if level is not None:
            ctl.whole(level, "level", 1 if kind == "heading" else 0, 3 if kind == "heading" else rich_format.MAX_LEVEL if kind in LISTS else 0)
        if self.state != "normal":
            return
        first, last = self._rows()
        paras: list[Para] = []
        for number in range(first - 1, last):
            old = self._paras[number]
            if old.type in OBJECTS:
                paras.append(old)
                continue
            depth = level if level is not None else 1 if kind == "heading" else old.level if kind in LISTS and old.type in LISTS else 0
            more = self._continues(number) and (old.type != "code" or kind == "code")
            if kind == "code" and paras and paras[-1].type == "code":
                more = True  # what was chosen becomes one block
            paras.append(Para(kind, depth, old.align if kind != "code" else "left", old.checked and kind == "check",
                              language if kind == "code" else "", more=more))
        self._set_paras(first, paras, KIND_NAMES[kind])

    def toggle_block(self, kind: str) -> None:
        """``set_block``, or back to paragraphs when all the chosen blocks are of that kind."""
        first, last = self._rows()
        every = all(para.type == kind for para in self._paras[first - 1:last])
        self.set_block("paragraph" if every and kind in KIND_NAMES else kind)

    def set_align(self, align: str) -> None:
        """Align the chosen blocks "left", "center" or "right"."""
        if align not in rich_format.ALIGNS:
            raise ValueError(f"align must be one of {', '.join(rich_format.ALIGNS)}, not {align!r}")
        if self.state == "normal":
            first, last = self._rows()
            self._set_paras(first, [para if para.type in ("code", "rule") else para._replace(align=align) for para in self._paras[first - 1:last]], "Align")

    def indent(self, step: int = 1) -> bool:
        """Move the chosen list items ``step`` levels in, or out when it is negative. In a code block it adds or takes
        four spaces. False when there is neither."""
        ctl.whole(step, "step")
        first, last = self._rows()
        paras = self._paras[first - 1:last]
        if self.state != "normal" or not any(para.type in (*LISTS, "code") for para in paras):
            return False
        with self._step("Indent" if step > 0 else "Outdent"):
            self._set_paras(first, [para._replace(level=max(0, min(rich_format.MAX_LEVEL, para.level + step))) if para.type in LISTS else para
                                    for para in paras], "Indent")
            chosen = self._selection()
            low, high = (self._row(chosen[0]), self._row(chosen[1])) if chosen else (self._row(self._at("insert")),) * 2
            for row in range(low, high + 1):
                para = self._paras[row - 1]
                if para.type != "code" or (row == high > low and chosen and chosen[1].endswith(".0")):
                    continue
                if step > 0:
                    self._change(f"{row}.0", f"{row}.0", [[(CODE_INDENT * step, ())]], [para])
                else:
                    head = self.text.get(f"{row}.0", f"{row}.0+{-step * len(CODE_INDENT)}c").split("\n")[0]
                    blank = len(head) - len(head.lstrip(" "))
                    self._change(f"{row}.0", f"{row}.{blank}", [[]], [para])
        return True

    def toggle_check(self, line: int | None = None) -> None:
        """Tick the chosen check items, or take the tick away when all have it. ``line`` is a line of the text widget."""
        if self.state != "normal":
            return
        first, last = self._rows() if line is None else (ctl.whole(line, "line", 1, len(self._paras)),) * 2
        while last < len(self._paras) and self._continues(last):
            last += 1
        paras = self._paras[first - 1:last]
        items = [para for para in paras if para.type == "check"]
        if items:
            on = not all(para.checked for para in items)
            self._set_paras(first, [para._replace(checked=on) if para.type == "check" else para for para in paras], "Tick")

    # -- links ---------------------------------------------------------------------------------------------------------------

    def _link_at(self, index: str) -> tuple[str, str, str]:
        """The address, start and end of the link at a place, or three empty strings."""
        index = self._at(index)
        row, column = map(int, index.split("."))
        found, start, at = "", 0, 0
        spans = []
        for text, look_of in [*self._slice(f"{row}.0", f"{row}.end")[0], ("", ())]:
            address = dict(look_of).get("link", "")
            if address != found:
                if found:
                    spans.append((found, start, at))
                found, start = address, at
            at += 1 if text is None else self._units(text) if text else 0
        for address, start, end in spans:
            if start <= column < end or column == end:
                return address, f"{row}.{start}", f"{row}.{end}"
        return "", "", ""

    @property
    def link(self) -> str:
        """The address of the link at the cursor, or ""."""
        return self._link_at("insert")[0]

    def _check_link(self, address: str) -> str:
        address = address.strip()
        if address and not rich_format._SCHEME.match(address) and self.on_link is None:
            address = f"mailto:{address}" if "@" in address and "/" not in address else f"https://{address}"
        if not address or (self.on_link is None and not ctl.safe_url(address)) or " " in address:
            raise ValueError("Enter a web address or a mail address.")
        return str(rich_format.check_format("link", address))

    def set_link(self, address: str, text: str | None = None) -> None:
        """Make the selection, or the link at the cursor, a link to ``address``. ``text`` replaces its text; without a
        selection a new link is inserted. An empty address removes the link. A selection over several lines keeps its text."""
        address = rich_format.check_format("link", address) or ""
        if self.state != "normal":
            return
        chosen = self._selection()
        start, end = chosen or self._link_at("insert")[1:]
        if not start:
            if not address:
                return
            start = end = self._at("insert")
            text = text or address
            if self._paras[self._row(start) - 1].type in (*OBJECTS, "code"):
                return  # neither has room for a link
        lines = self._slice(start, end)
        paras = self._paras[self._row(start) - 1:self._row(end)]
        kind = "look"
        if len(lines) > 1 or paras[0].type in OBJECTS:
            text = None  # the text of several blocks stays
        if text is not None and text != "\n".join("".join(part or "" for part, _look in line) for line in lines):
            text = rich_format.clean_text(text).replace("\n", " ") or address
            first = next((look_of for line in lines for part, look_of in line if part), self._typing_format(start))
            lines, paras, kind = [[(text, first)]], paras[:1], "text"
        lines = [[(part, look_of if part is None else _format({**dict(look_of), "link": address or None})) for part, look_of in line] for line in lines]
        with self._step("Link" if address else "Remove link"):
            after = self._change(start, end, lines, paras, kind)
        if kind == "text" and look.alive(self):
            self.text.tag_remove("sel", "1.0", "end")
            self.text.mark_set("insert", after)

    def remove_link(self) -> None:
        """Make the link at the cursor, or those in the selection, plain text again."""
        self.set_link("")

    def edit_link(self) -> None:
        """Ask for the text and the address of the link at the cursor, or of a new one."""
        if self.state != "normal":
            return
        chosen = self._selection()
        address, start, end = self._link_at(chosen[0] if chosen else "insert")
        if chosen:
            start, end = chosen
            address = dict(next((look_of for line in self._slice(*chosen) for _text, look_of in line), ())).get("link", "")
        row = self._row(self.text.index(start or "insert"))
        if self._paras[row - 1].type in (*OBJECTS, "code"):
            return
        lines = self._slice(start, end) if start else [[]]
        text = " ".join("".join(part or "" for part, _look in line) for line in lines)
        window = _LinkWindow(self, text, address, self._check_link, fixed_text=len(lines) > 1 or len(lines[0]) > 1)
        window.popup()
        window.wait_window()
        if not look.alive(self):
            return
        self.text.focus_set()
        if window.result is not None:
            words, address = window.result
            if not chosen and start:
                self.text.mark_set("insert", start)
            self.set_link(address, words if address and words != text else None)

    def open_link(self, index: str = "insert") -> bool:
        """Open the link at a place: ``on_link(address)`` when it is set, else the browser for http, https and mailto."""
        address = self._link_at(index)[0]
        if not address:
            return False
        if self.on_link is not None:
            self.on_link(address)
            return True
        if not ctl.safe_url(address):
            return False
        webbrowser.open(address)
        return True

    # -- pictures and rules ----------------------------------------------------------------------------------------------------

    def insert_image(self, picture: Any, alt: str = "", width: int = 0) -> None:
        """Insert a picture as a block: the path of a file, or a ``PhotoImage``, which the document then holds as PNG
        data. ``width`` is in design pixels, 0 for its own width."""
        if isinstance(picture, tk.PhotoImage):
            handle, path = tempfile.mkstemp(suffix=".png")
            os.close(handle)
            try:
                picture.write(path, format="png")
                with open(path, "rb") as file:
                    picture = "data:image/png;base64," + base64.b64encode(file.read()).decode("ascii")
            finally:
                os.unlink(path)
        if not isinstance(picture, (str, os.PathLike)) or not str(picture):
            raise ValueError(f"picture must be the path of a file or a PhotoImage, not {picture!r}")
        block = next(rich_format.blocks([{"type": "image", "src": str(picture), "alt": alt, "width": width}]))
        self._insert_blocks([block], "Insert picture")

    def choose_image(self) -> None:
        """Ask for the file of a picture and insert it."""
        if self.state != "normal":
            return
        path = dialogs.OpenDialog(self, "Insert picture", PICTURES).execute()
        if path and look.alive(self):
            self.insert_image(path, alt=os.path.splitext(os.path.basename(path))[0])
            self.text.focus_set()

    def insert_rule(self) -> None:
        """Insert a horizontal line."""
        self._insert_blocks([next(rich_format.blocks([{"type": "rule"}]))], "Insert line")

    def insert_blocks(self, document: Any) -> None:
        """Insert a document (a list of blocks) at the cursor, in place of the selection."""
        self._insert_blocks(rich_format.clean(document), "Insert")

    def _insert_blocks(self, document: list[dict[str, Any]], name: str) -> None:
        if self.state != "normal" or not document:
            return
        lines, paras = to_lines(document)
        with self._step(name):
            self._erase_selection()
            after = self._put(self._at("insert"), lines, paras)
        self._caret_to(after)

    def _erase_selection(self) -> None:
        chosen = self._selection()
        if chosen is not None:
            self._erase(*chosen)
            self.text.tag_remove("sel", "1.0", "end")

    def _caret_to(self, index: str) -> None:
        if not look.alive(self):  # ``on_change`` has closed the window
            return
        self.text.tag_remove("sel", "1.0", "end")
        self.text.mark_set("insert", index)
        self.text.see("insert")

    def _put(self, index: str, lines: list[Line], paras: list[Para]) -> str:
        """Insert lines with formats; returns the index after them. The first and the last join the text around them."""
        row, para = self._row(index), self._paras[self._row(index) - 1]
        lines, paras = list(lines), list(paras)
        head, tail = not index.endswith(".0"), self.text.compare(index, "<", f"{row}.end")
        if para.type == "code":  # code takes the text
            lines = [line for line in lines if (None, ()) not in line] or [[]]
            return self._change(index, index, lines, [para, *[para._replace(more=True)] * (len(lines) - 1)])
        if para.type in OBJECTS and not head:
            self._change(index, index, [*lines, []], [*paras, para])
            return self.text.index(f"{row + len(lines) - 1}.end")
        if para.type in OBJECTS:
            return self._change(index, index, [[], *lines], [para, *paras])
        extra = 0
        single = len(lines) == 1
        if paras[0].type in OBJECTS:
            if head:
                lines, paras = [[], *lines], [para, *paras]
        elif head or (single and (tail or para != PLAIN)):
            paras[0] = para
        else:
            paras[0] = paras[0]._replace(more=False)
        if paras[-1].type in OBJECTS:  # room to go on typing
            lines, paras, extra = [*lines, []], [*paras, para._replace(more=False) if tail else PLAIN], 1
        elif len(lines) > 1 and not lines[-1] and (tail or paras[-1] == PLAIN):
            paras[-1] = para._replace(more=False)
        after = self._change(index, index, lines, paras)
        return f"{self._row(after)}.0" if extra else after

    # -- the clipboard -------------------------------------------------------------------------------------------------------------

    def copy(self) -> bool:
        """Copy the selection: with its formats for an editor, as plain text for other programs."""
        chosen = self._selection()
        if chosen is None or self.state == "disabled":
            return False
        lines = self._slice(*chosen)
        first, last = self._row(chosen[0]), self._row(chosen[1])
        paras = self._paras[first - 1:last]
        if last > first and chosen[1].endswith(".0") and not self._continues(last - 1) and self.text.compare(chosen[1], "<", f"{last}.end"):
            paras[-1] = PLAIN  # only the line end before it was chosen
        paras = [PLAIN if para.type in OBJECTS and not line else para for line, para in zip(lines, paras)]
        document = list(to_blocks(lines, [paras[0]._replace(more=False), *paras[1:]]))
        self.clipboard_clear()
        self.clipboard_append(rich_format.plain_text(document, markers=len(document) > 1))
        self.clipboard_append(json.dumps(document), type=CLIPBOARD_TYPE)
        return True

    def cut(self) -> bool:
        """Copy the selection and delete it."""
        if self.state != "normal" or not self.copy():
            return False
        with self._step("Cut"):
            self._erase_selection()
        if look.alive(self):
            self.text.see("insert")
        return True

    def paste(self, plain: bool = False) -> bool:
        """Insert the clipboard: with its formats when it comes from an editor, else (or with ``plain``) as plain text."""
        if self.state != "normal":
            return False
        found: tuple[list[Line], list[Para]] | None = None
        if not plain:
            with contextlib.suppress(tk.TclError, ValueError, RecursionError):  # another program holds it, or it is not a document
                found = to_lines(list(rich_format.blocks(json.loads(self.clipboard_get(type=CLIPBOARD_TYPE)))))
        try:
            text = "" if found else rich_format.clean_text(self.clipboard_get())
        except tk.TclError:
            return False  # it is empty, or holds no text
        if not text and not (found and found[0]):
            return False
        with self._step("Paste"):
            self._erase_selection()
            if found:
                after = self._put(self._at("insert"), *found)
            else:
                self._type("insert", text)
                after = ""
        self._burst = None
        self._caret_to(after or "insert")
        return True

    def select_all(self) -> None:
        """Select the whole text."""
        inputs.select_all(self.text)

    # -- the keyboard and the mouse -------------------------------------------------------------------------------------------

    def _bind_keys(self) -> None:
        def bind(sequence: str, action: Callable[[], Any], always: bool = False) -> None:
            def run(_event: tk.Event) -> str | None:
                if self.state != "normal" and not always:
                    return "break"
                return None if action() is NotImplemented else "break"

            self.text.bind(sequence, run)

        def key(letters: str, action: Callable[[], Any], always: bool = False) -> None:
            for mod in ("Control", "Command") if self.tk.call("tk", "windowingsystem") == "aqua" else ("Control",):
                bind(f"<{mod}-{letters}>", action, always)

        for letter, name in (("b", "bold"), ("i", "italic"), ("u", "underline"), ("e", "code")):
            for form in (letter, letter.upper()):  # the upper case letter comes with Caps Lock
                key(form, lambda name=name: self.toggle(name))
        key("X", lambda: self.toggle("strike"))
        key("k", self.edit_link)
        key("space", self.clear_format)
        for number, (kind, level) in enumerate((("paragraph", None), ("heading", 1), ("heading", 2), ("heading", 3), ("bullet", None),
                                                ("number", None), ("check", None), ("quote", None), ("code", None))):
            key(f"Alt-Key-{number}", lambda kind=kind, level=level: self.set_block(kind, level))
        key("z", self.undo)
        key("y", self.redo)
        key("Z", self.redo)
        key("Return", self.toggle_check)
        key("f", self.show_find, True)
        key("h", lambda: self.show_find(True), True)
        key("a", self.select_all, True)
        bind("<F3>", lambda: self._finder().find_next(), True)
        bind("<Shift-F3>", lambda: self._finder().find_previous(), True)
        bind("<Alt-Return>", self.open_link, True)
        for name in ("Return", "KP_Enter"):
            bind(f"<{name}>", self._enter)
            bind(f"<Shift-{name}>", self._break_line)
        bind("<Tab>", self._tab)
        for sequence in ("<Shift-Tab>", "<ISO_Left_Tab>"):
            with contextlib.suppress(tk.TclError):  # the second name exists on X11 only
                bind(sequence, lambda: None if self.indent(-1) else NotImplemented)
        bind("<BackSpace>", self._backspace)
        bind("<Delete>", self._delete)
        bind("<<Copy>>", self.copy, True)
        bind("<<Cut>>", self.cut)
        bind("<<Paste>>", self.paste)
        bind("<<Undo>>", self.undo)
        bind("<<Redo>>", self.redo)
        aqua = self.tk.call("tk", "windowingsystem") == "aqua"
        for sequence in ("<Button-2>", "<Control-Button-1>") if aqua else ("<Button-3>",):
            self.text.bind(sequence, self._context)
        for sequence in ("<Shift-F10>", "<Menu>"):
            with contextlib.suppress(tk.TclError):
                self.text.bind(sequence, self._context)
        self.text.bind("<Command-Button-1>" if aqua else "<Control-Button-1>", self._open_clicked)
        self.text.bind("<ButtonPress-1>", self._pressed)
        self.text.bind("<ButtonRelease-1>", self._released, add="+")
        self.text.bind("<Motion>", self._hover)
        self.text.bind("<<Selection>>", lambda _event: self._format_later(), add="+")
        self.text.bind("<FocusIn>", lambda _event: self._focus_changed(True), add="+")
        self.text.bind("<FocusOut>", lambda _event: self._focus_changed(False), add="+")
        self.text.bind("<Configure>", self._resized, add="+")

    def focus_set(self) -> None:
        """Put the keyboard in the text."""
        self.text.focus_set()

    def _enter(self) -> None:
        with self._step("Typing", typing=True):
            self._erase_selection()
            index = self._at("insert")
            row = self._row(index)
            para = self._paras[row - 1]
            start, end = index.endswith(".0"), index == self.text.index(f"{row}.end")
            alone = start and end and not self._continues(row - 1) and not (row < len(self._paras) and self._continues(row))
            look_of = tuple(item for item in self._typing_format(index) if item[0] != "link")
            if para.type in OBJECTS:
                self._change(index, index, [[], []], [PLAIN, para] if start else [para, PLAIN])
                if start:
                    self._caret_to(index)
                    return
            elif alone and para.type in (*LISTS, "quote"):
                self._lower(row)
                return
            elif para.type == "code":
                last = not (row < len(self._paras) and self._continues(row))
                if start and end and last and self._continues(row - 1):  # an empty last line: leave the code
                    self._set_paras(row, [PLAIN], "Typing")
                    return
                text = self.text.get(f"{row}.0", index)
                blank = text[: len(text) - len(text.lstrip(" \t"))]
                self._change(index, index, [[], [(blank, ())] if blank else []], [para, para._replace(more=True)])
            elif para.type == "heading" and (start or end):  # a paragraph before or after it
                self._change(index, index, [[], []], [PLAIN, para] if start and not end else [para, PLAIN])
                look_of = ()
            else:
                self._change(index, index, [[], []], [para, para._replace(more=False, checked=False)])
        after = f"{row + 1}.{self._units(blank) if para.type == 'code' else 0}"
        self._caret_to(after)
        self._pending = (after, look_of) if look_of else None

    def _lower(self, row: int) -> None:
        """One level out, or an ordinary paragraph when it is the outermost."""
        last = row
        while last < len(self._paras) and self._continues(last):
            last += 1
        self._set_paras(row, [para._replace(level=para.level - 1) if para.type in LISTS and para.level else PLAIN._replace(align=para.align, more=para.more)
                              for para in self._paras[row - 1:last]], "Typing")

    def _break_line(self) -> None:
        """A new line of the same block."""
        with self._step("Typing", typing=True):
            self._erase_selection()
            index = self._at("insert")
            para = self._paras[self._row(index) - 1]
            if para.type in OBJECTS:
                self._enter()
                return
            look_of = self._typing_format(index)
            self._change(index, index, [[], []], [para, para._replace(more=True)])
        after = f"{self._row(index) + 1}.0"
        self._caret_to(after)
        self._pending = (after, look_of) if look_of else None

    def _tab(self) -> None:
        if self._selection() is None and self.block["type"] == "code":
            self._type("insert", CODE_INDENT)
            if look.alive(self):
                self.text.see("insert")
        elif not self.indent(1):
            with self._step("Typing", typing=True):
                self._erase_selection()
                self._type("insert", "\t")
            if look.alive(self):
                self.text.see("insert")

    def _remove_line(self, row: int) -> None:
        """Take a whole line out, with its line end."""
        with self._step("Typing", typing=True):
            if row < len(self._paras):
                self._change(f"{row}.0", f"{row + 1}.0", [[]], [self._paras[row]])
            else:
                self._change(self.text.index(f"{row - 1}.end"), self.text.index(f"{row}.end"), [[]], [self._paras[row - 2]])

    def _backspace(self) -> Any:
        index = self._at("insert")
        if self._selection() is not None or not index.endswith(".0"):
            return NotImplemented
        row = self._row(index)
        para, above = self._paras[row - 1], self._paras[row - 2] if row > 1 else None
        if para.type not in ("paragraph", *OBJECTS) and not self._continues(row - 1):
            empty = self.text.index(f"{row}.end") == index and not (row < len(self._paras) and self._continues(row))
            if para.type != "code" or empty:
                with self._step("Typing", typing=True):
                    self._lower(row)
                return None
        if above is not None and (above.type in OBJECTS or para.type in OBJECTS):
            if above.type in OBJECTS and self.text.index(f"{row}.end") != index:
                self._remove_line(row - 1)
            elif above.type in OBJECTS:  # an empty line under a picture goes first
                self._remove_line(row)
                self._caret_to(f"{row - 1}.end")
            elif self.text.index(f"{row - 1}.end") == f"{row - 1}.0":
                self._remove_line(row - 1)
            else:
                self._caret_to(f"{row - 1}.end")
            return None
        return NotImplemented

    def _delete(self) -> Any:
        index = self._at("insert")
        row = self._row(index)
        if self._selection() is not None or index != self.text.index(f"{row}.end") or row == len(self._paras):
            return NotImplemented
        para, below = self._paras[row - 1], self._paras[row]
        if below.type in OBJECTS and index.endswith(".0"):
            self._remove_line(row)
            self._caret_to(f"{row}.0")
        elif below.type in OBJECTS or (para.type in OBJECTS and self.text.index(f"{row + 1}.end") == f"{row + 1}.0"):
            self._remove_line(row + 1)
        elif para.type not in OBJECTS:
            return NotImplemented
        return None

    def _pressed(self, _event: tk.Event) -> str | None:
        if self.state == "disabled":
            return "break"
        self.text.focus_set()  # Tk leaves it out for a text that cannot be edited
        self._burst = None
        return None

    def _released(self, event: tk.Event) -> None:
        if self.state == "readonly" and self._selection() is None and self._on_link(event):
            self.open_link(f"@{event.x},{event.y}")

    def _on_link(self, event: tk.Event) -> bool:
        index = f"@{event.x},{event.y}"
        box = self.text.bbox(index)
        return bool(box) and box[0] <= event.x < box[0] + box[2] and "link" in dict(self._format_at(index))  # type: ignore[index]

    def _open_clicked(self, event: tk.Event) -> str:
        if self.state != "disabled" and self._on_link(event):
            self.open_link(f"@{event.x},{event.y}")
        return "break"

    def _hover(self, event: tk.Event) -> None:
        if self.state == "disabled":
            return
        held = int(event.state) & (0x8 if self.tk.call("tk", "windowingsystem") == "aqua" else 0x4)
        wanted = "hand2" if (held or self.state == "readonly") and self._on_link(event) else "xterm"
        if str(self.text.cget("cursor")) != wanted:
            self.text.configure(cursor=wanted)

    def _context(self, event: tk.Event) -> str:
        if self.state == "disabled":
            return "break"
        self.text.focus_set()
        by_key = event.type == tk.EventType.KeyPress
        if not by_key and self._selection() is None:
            self.text.mark_set("insert", f"@{event.x},{event.y}")
        able, chosen = self.state == "normal", self._selection() is not None
        items: list[Any] = [
            {"text": "Undo", "icon": "undo", "command": self.undo, "shortcut": "Ctrl+Z", "enabled": able and self.undo_manager.can_undo},
            {"text": "Redo", "icon": "redo", "command": self.redo, "shortcut": "Ctrl+Y", "enabled": able and self.undo_manager.can_redo}, "-",
            {"text": "Cut", "command": self.cut, "shortcut": "Ctrl+X", "enabled": able and chosen},
            {"text": "Copy", "icon": "copy", "command": self.copy, "shortcut": "Ctrl+C", "enabled": chosen},
            {"text": "Paste", "command": self.paste, "shortcut": "Ctrl+V", "enabled": able},
            {"text": "Paste as plain text", "command": lambda: self.paste(plain=True), "enabled": able},
            {"text": "Select all", "command": self.select_all, "shortcut": "Ctrl+A"}, "-"]
        if self.link:
            items += [{"text": "Open link", "icon": "globe", "command": self.open_link, "shortcut": "Alt+Enter"},
                      {"text": "Edit link", "icon": "edit", "command": self.edit_link, "shortcut": "Ctrl+K", "enabled": able},
                      {"text": "Remove link", "icon": "close", "command": self.remove_link, "enabled": able}]
        else:
            items.append({"text": "Insert link", "icon": "link", "command": self.edit_link, "shortcut": "Ctrl+K", "enabled": able})
        self.menu.items = items
        box = self.text.bbox("insert") if by_key else None
        x, y = (self.text.winfo_rootx() + box[0], self.text.winfo_rooty() + box[1] + box[3]) if box else (event.x_root, event.y_root)
        self.menu.open_at(x, y)
        if by_key:
            self.menu.move(1)
        return "break"

    # -- finding ---------------------------------------------------------------------------------------------------------------------

    def _finder(self) -> finding.FindReplace:
        if self._find is None:
            self._find = finding.FindReplace(self, bind_keys=False, attach_to=self)
        return self._find

    def show_find(self, replace: bool = False) -> None:
        """Open the find window of the editor; ``replace`` shows the row to replace with."""
        self._finder().show(replace and self.state == "normal")

    # -- telling a bar what is at the cursor --------------------------------------------------------------------------------------------

    def watch_format(self, callback: Callable[[], Any]) -> None:
        """Call ``callback()`` when the format at the cursor, the state or the undo steps may have changed."""
        if callback not in self._formatters:
            self._formatters.append(callback)

    def unwatch_format(self, callback: Callable[[], Any]) -> None:
        """Stop calling ``callback``."""
        if callback in self._formatters:
            self._formatters.remove(callback)

    def _format_later(self) -> None:
        if not self._bar_job:
            self._bar_job = True
            look.later(self, self._tell_format)

    def _tell_format(self) -> None:
        self._bar_job = False
        for callback in list(self._formatters):
            callback()


# -- the bar --------------------------------------------------------------------------------------------------------------------------


class _BarButton(_ToolButton):
    """A button that opens a panel: below itself, or below the three dots when the bar has no room for it."""

    def __init__(self, bar: FormatBar, hint: str, **options: Any) -> None:
        self.hint = hint
        super().__init__(bar, **options)
        Tooltip(self, hint)
        bar._add("button", self)

    @property
    def anchor(self) -> tk.Misc:
        return self if self.winfo_ismapped() else self.bar.more


class _ChoiceButton(_BarButton):
    """Shows the present choice and an arrow, and opens a menu. Its width does not change with the choice."""

    def __init__(self, bar: FormatBar, hint: str, wide: int, items: Callable[[], Sequence[Any]]) -> None:
        self.wide, self._items = wide, items
        self.shown = ""  # not ``text``: the menu behind the three dots calls the button by its hint
        super().__init__(bar, hint)
        self.menus = PopupMenu(self)

    def _fit(self) -> None:
        super()._fit()
        tk.Canvas.configure(self, width=self.px(self.wide))

    def show_text(self, text: str) -> None:
        if text != self.shown:
            self.shown = text
            self.invalidate()

    def invoke(self) -> None:
        if not self.enabled:
            return
        if self.menus.is_open:
            self.menus.close()
            return
        self.menus.items = self._items()
        anchor = self.anchor
        if anchor is self:
            self.menus.open()
        else:
            self.menus.open_at(anchor.winfo_rootx(), anchor.winfo_rooty() + anchor.winfo_height())

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self.classic:  # flat on the bar; it rises under the pointer and goes in while held
            if self.enabled and (self._over or self._down):
                self.round_rect(0, 0, width, height, self.px(8), fill=palette["window"], relief="pressed" if self._down else "raised")
        elif self.enabled and (self._over or self._down):
            self.round_rect(0, 0, width, height, self.px(8), fill=look.blend(self, self.backdrop(), palette["text"], 0.14 if self._down else 0.07))
        room = width - self.px(10) - self.px(24)
        self.create_text(self.px(10), height / 2, text=ctl.fit_text(self.font(), self.shown, room), anchor="w", font=self.font(), fill=self.ink(palette))
        self.chevron(width - self.px(13), height / 2, self.ink(palette, "text_muted"), size=3.5)
        self.ring(0, 0, width, height, palette, self.px(8))


class _ColourButton(_BarButton):
    """An icon over a stripe in the present colour. It opens a panel of colours."""

    def __init__(self, bar: FormatBar, hint: str, icon: str, colours: Sequence[str], choose: Callable[[str], Any]) -> None:
        self.colour, self._colours, self._choose = "", list(colours), choose
        super().__init__(bar, hint, icon=icon)
        self._panel: fieldbox.Drop | None = None

    def show_colour(self, colour: str) -> None:
        if colour != self.colour:
            self.colour = colour
            self.invalidate()

    def invoke(self) -> None:
        if not self.enabled:
            return
        if self._panel is not None and self._panel.is_open:
            self._panel.close()
            return
        panel = self._panel = fieldbox.Drop(self.anchor)
        inside = tk.Frame(panel.body, borderwidth=0, background=look.colours(self)["surface"])
        inside.pack(padx=self.px(10), pady=self.px(10))
        none = overlay.FlatButton(inside, text="No colour", icon="close", size=30, command=lambda: self._chosen(""))
        none.pack(anchor="w", pady=(0, self.px(8)))
        self.swatches = pickers._Swatches(inside, self._colours, self.px(248), lambda colour, _close: self._chosen(colour))
        self.swatches.pack()
        self.swatches.show_colour(self.colour)
        look.follow(inside, lambda: inside.configure(background=look.colours(self)["surface"]))
        panel.show(self.px(268))
        self.swatches.focus_force()

    def _chosen(self, colour: str) -> None:
        if self._panel is not None:
            self._panel.close()
        self._choose(colour)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        super().draw(width, height, palette)
        wide, thick = self.px(16), self.px(3)
        left, top = round((width - wide) / 2), round(height / 2 + self.px(7))
        colour = self.colour or palette["border"]
        self.round_rect(left, top, left + wide, top + thick, thick / 2, fill=self.faded(colour, palette))


BAR_ITEMS = ("undo", "redo", "-", "style", "size", "-", "bold", "italic", "underline", "strike", "color", "highlight", "-", "bullet",
             "number", "check", "outdent", "indent", "-", "link", "image", "align", "-", "code", "quote", "rule", "family", "clear")
SIZES = (8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 36, 48)
FAMILIES = ("Arial", "Courier New", "DejaVu Sans", "DejaVu Serif", "Georgia", "Helvetica", "Liberation Sans", "Liberation Serif", "Noto Sans",
            "Noto Serif", "Segoe UI", "Times New Roman", "Ubuntu", "Verdana")


class FormatBar(Toolbar):
    """The buttons of a rich text editor. They show the format at the cursor. The bar may stand anywhere:

        bar = FormatBar(window, editor, items=("bold", "italic", "-", "bullet", "number"))

    ``items`` picks the buttons from ``BAR_ITEMS``, "-" is a separator. ``families`` are the fonts to offer; those that
    are not installed are left out. Buttons without room are in the menu behind the three dots."""

    def ground(self, behind: str) -> str:
        """The colour of the bar: that of what it stands on, and the grey of the window in a classic style."""
        return look.colours(self)["window"] if paint.shape_of(self).classic else behind

    def restyle(self) -> None:
        super().restyle()
        if paint.shape_of(self).classic:
            tk.Frame.configure(self, background=self.ground(""))
            for _kind, widget in self._parts:
                if isinstance(widget, ctl.Control):
                    widget.invalidate()
            self.more.invalidate()

    def __init__(self, master: tk.Misc, editor: RichTextEditor | None = None, items: Iterable[str] = BAR_ITEMS,
                 families: Iterable[str] = FAMILIES, **options: Any) -> None:
        items = [items] if isinstance(items, str) else list(items)
        for item in items:
            if item not in BAR_ITEMS:
                raise ValueError(f"items must be from {', '.join(dict.fromkeys(BAR_ITEMS))}, not {item!r}")
        super().__init__(master, **options)
        self.editor: RichTextEditor | None = None
        self.families = list(families)
        self.buttons: dict[str, Any] = {}
        for item in items:
            self.add_separator() if item == "-" else self._make(item)
        self.bind("<Destroy>", lambda event: self.attach(None) if event.widget is self else None, add="+")
        self.attach(editor)

    def attach(self, editor: RichTextEditor | None) -> None:
        """Work for another editor, or for none."""
        if self.editor is not None:
            self.editor.unwatch_format(self.refresh)
        self.editor = editor
        if editor is not None:
            editor.watch_format(self.refresh)
            editor.bind("<Destroy>", lambda event: self._editor_gone(editor) if event.widget is editor else None, add="+")
        if look.alive(self):
            self.refresh()

    def _editor_gone(self, editor: RichTextEditor) -> None:
        if self.editor is editor:
            self.editor = None
            look.later(self, self.refresh) if look.alive(self) else None

    def _run(self, action: Callable[[RichTextEditor], Any]) -> Callable[..., None]:
        def run(*_state: Any) -> None:
            if self.editor is not None:
                action(self.editor)
                if look.alive(self):
                    self.refresh()  # a toggle has turned itself, whatever came of it

        return run

    def _make(self, item: str) -> None:
        run = self._run
        pushes: dict[str, tuple[str, str, Callable[[RichTextEditor], Any]]] = {
            "undo": ("undo", "Undo (Ctrl+Z)", lambda editor: editor.undo()), "redo": ("redo", "Redo (Ctrl+Y)", lambda editor: editor.redo()),
            "outdent": ("outdent", "Level out (Shift+Tab)", lambda editor: editor.indent(-1)),
            "indent": ("indent", "Level in (Tab)", lambda editor: editor.indent(1)),
            "image": ("image", "Insert picture", lambda editor: editor.choose_image()),
            "rule": ("minus", "Insert line", lambda editor: editor.insert_rule()),
            "clear": ("clear_format", "Remove formats (Ctrl+Space)", lambda editor: editor.clear_format()),
        }
        toggles: dict[str, tuple[str, str, Callable[[RichTextEditor], Any]]] = {
            "bold": ("bold", "Bold (Ctrl+B)", lambda editor: editor.toggle("bold")),
            "italic": ("italic", "Italic (Ctrl+I)", lambda editor: editor.toggle("italic")),
            "underline": ("underline", "Underline (Ctrl+U)", lambda editor: editor.toggle("underline")),
            "strike": ("strikethrough", "Strikethrough (Ctrl+Shift+X)", lambda editor: editor.toggle("strike")),
            "code": ("code", "Code (Ctrl+E)", lambda editor: editor.toggle("code")),
            "link": ("link", "Link (Ctrl+K)", lambda editor: editor.edit_link()),
            "bullet": ("list_bullet", "Bullet list", lambda editor: editor.toggle_block("bullet")),
            "number": ("list_number", "Numbered list", lambda editor: editor.toggle_block("number")),
            "check": ("list_check", "Check list", lambda editor: editor.toggle_block("check")),
            "quote": ("quote", "Quote", lambda editor: editor.toggle_block("quote")),
        }
        if item in pushes:
            icon, hint, action = pushes[item]
            made: Any = self.add_button(icon, command=run(action), tooltip=hint)
        elif item in toggles:
            icon, hint, action = toggles[item]
            made = self.add_toggle(icon, command=run(action), tooltip=hint)
        elif item == "style":
            made = _ChoiceButton(self, "Style of the paragraph", 122, self._style_items)
        elif item == "size":
            made = _ChoiceButton(self, "Size of the text", 62, self._size_items)
        elif item == "family":
            made = _ChoiceButton(self, "Font", 132, self._family_items)
        elif item == "align":
            made = _AlignButton(self, self._align_items)
        elif item == "color":
            made = _ColourButton(self, "Text colour", "text_color", pickers.PALETTE, lambda colour: run(lambda editor: self._colour(editor, color=colour))())
        else:
            made = _ColourButton(self, "Highlight", "highlight", HIGHLIGHTS, lambda colour: run(lambda editor: self._colour(editor, highlight=colour))())
        self.buttons[item] = made

    @staticmethod
    def _colour(editor: RichTextEditor, **formats: str) -> None:
        editor.text.focus_force()  # the panel had the keyboard
        editor.set_format(**formats)

    # -- the menus ------------------------------------------------------------------------------------------------

    def _style_items(self) -> list[Any]:
        block = self.editor.block if self.editor is not None else {}
        kinds = [("Paragraph", "paragraph", None, "0"), *((f"Heading {level}", "heading", level, str(level)) for level in (1, 2, 3)),
                 ("Quote", "quote", None, "7"), ("Code block", "code", None, "8")]
        return [{"text": text, "shortcut": f"Ctrl+Alt+{key}", "checked": block.get("type") == kind and level in (None, block["level"]),
                 "command": self._run(lambda editor, kind=kind, level=level: editor.set_block(kind, level))} for text, kind, level, key in kinds]

    def _size_items(self) -> list[Any]:
        now = self.editor.format.get("size") if self.editor is not None else None
        return [{"text": "Normal" if size is None else str(size), "checked": now == size,
                 "command": self._run(lambda editor, size=size: editor.set_format(size=size))} for size in (None, *SIZES)]

    def _family_items(self) -> list[Any]:
        now = self.editor.format.get("family") if self.editor is not None else None
        installed = {name.lower() for name in tkfont.families(self)}
        names = [name for name in self.families if name.lower() in installed]
        if now and now not in names:
            names.append(now)
        return [{"text": name or "Normal", "checked": (now or "") == name,
                 "command": self._run(lambda editor, name=name: editor.set_format(family=name))} for name in ("", *names)]

    def _align_items(self) -> list[Any]:
        now = self.editor.block["align"] if self.editor is not None else ""
        return [{"text": text, "checked": now == align, "command": self._run(lambda editor, align=align: editor.set_align(align))}
                for text, align in (("Left", "left"), ("Centre", "center"), ("Right", "right"))]

    # -- the state -----------------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        """Show the format at the cursor."""
        editor = self.editor
        able = editor is not None and editor.state == "normal"
        look_of = editor.format if editor is not None else {}
        block = editor.block if editor is not None else {"type": "", "level": 0, "align": "left"}
        kind, level = block["type"], block["level"]
        for item, button in self.buttons.items():
            usable = able
            if item in ("undo", "redo") and editor is not None:
                usable = able and (editor.undo_manager.can_undo if item == "undo" else editor.undo_manager.can_redo)
            elif item in ("outdent", "indent"):
                usable = able and (kind == "code" or (kind in LISTS and (level > 0 if item == "outdent" else level < rich_format.MAX_LEVEL)))
            elif item in (*rich_format.FLAGS, "color", "highlight", "size", "family", "link", "clear"):
                usable = able and kind != "code"
            if usable != button.enabled:
                button.set_enabled(usable)
            if isinstance(button, _ColourButton):
                button.show_colour(look_of.get(item, ""))
            elif item == "style":
                button.show_text(f"Heading {level}" if kind == "heading" else KIND_NAMES.get(kind, "Paragraph"))
            elif item == "size":
                button.show_text(str(look_of.get("size") or self._normal_size()))
            elif item == "family":
                button.show_text(look_of.get("family") or "Normal font")
            elif item == "align":
                button.show_icon(f"align_{block['align']}")
            elif button.toggles:
                on = item in look_of or item == kind
                if on != button.checked:
                    button.checked = on

    def _normal_size(self) -> int:
        return abs(int(tkfont.nametofont("TkDefaultFont", root=self._root()).actual("size"))) or 10


class _AlignButton(_ChoiceButton):
    """The present alignment as an icon, with the menu to change it."""

    def __init__(self, bar: FormatBar, items: Callable[[], Sequence[Any]]) -> None:
        self.picture = "align_left"
        super().__init__(bar, "Alignment", 48, items)

    def show_icon(self, icon: str) -> None:
        if icon != self.picture:
            self.picture = icon
            self.invalidate()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        super().draw(width, height, palette)
        glyph = self.px(16)
        self.stamp(icons.image(self, self.picture, glyph, self.ink(palette, "text_muted")), self.px(9), (height - glyph) / 2)


__all__ = ["BAR_ITEMS", "FormatBar", "RichTextEditor"]
