"""What ``CodeEditor`` knows about languages: colouring line by line, and where code can be folded.

    editor.highlighter = SQL                      # or JSON, PYTHON, or one of your own:
    ini = RegexHighlighter([("comment", r"[;#].*"), ("keyword", r"^\\[.*\\]"), ("definition", r"^\\w+(?==)")], comment=";")

A highlighter is a callable ``highlighter(line, state)`` that returns ``(spans, state)``. ``spans`` holds one
``(tag, start column, end column)`` for each coloured part. ``state`` is ``""`` for the first line of a document, and
after that whatever the call for the line before returned: it carries what is still open at the end of a line, such as
a comment over several lines. Working line by line is what lets the editor colour only the lines that changed. An
attribute ``comment`` with the text that starts a comment makes Ctrl+/ use it.

A folder is a callable ``folder(lines)`` that returns pairs ``(first line, last line)``, counted from 1: the first
line stays in view and the others can be hidden. It may be a generator. The editor then pauses it between two items to
keep the window responsive, and an item that is ``None`` is only such a chance to pause.
Standard library only.
"""

from __future__ import annotations

import builtins
import keyword
import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from functools import lru_cache
from typing import Any

LineSpan = tuple[str, int, int]  # tag, start column, end column
Highlighter = Callable[[str, Any], tuple[Sequence[LineSpan], Any]]
Folder = Callable[[list[str]], Iterable[tuple[int, int] | None]]

BUILTINS = frozenset(dir(builtins))
REMEMBERED = 65536  # lines whose result is kept; a second pass over a long document is then cheap


# -- any language, with regular expressions -------------------------------------------------------------


class RegexHighlighter:
    """Colours lines with regular expressions.

    ``rules`` are ``(tag, pattern)`` pairs, tried in this order at each place of the line. A rule with an empty tag
    passes over text without a colour. ``blocks`` are ``(tag, opening pattern, closing pattern)`` for what can go on
    over several lines, and come before the rules. ``comment`` starts a comment to the end of the line, for Ctrl+/ ("" when the
    language has none). Patterns cannot use numbered back references."""

    def __init__(self, rules: Sequence[tuple[str, str]], blocks: Sequence[tuple[str, str, str]] = (), comment: str = "",
                 ignore_case: bool = False) -> None:
        flags = re.IGNORECASE if ignore_case else 0
        self.comment = str(comment)
        self._tags = [tag for tag, _pattern in rules]
        self._blocks = [(tag, re.compile(closing, flags)) for tag, _opening, closing in blocks]
        parts = [f"(?P<b{number}_>{opening})" for number, (_tag, opening, _closing) in enumerate(blocks)]
        parts += [f"(?P<r{number}_>{pattern})" for number, (_tag, pattern) in enumerate(rules)]
        if not parts:
            raise ValueError(f"rules must hold at least one (tag, pattern) pair, not {rules!r}")
        try:
            self._start = re.compile("|".join(parts), flags)
        except re.error as error:
            raise ValueError(f"rules and blocks must be valid patterns: {error}") from None

    def __call__(self, line: str, state: Any = "") -> tuple[list[LineSpan], Any]:
        spans: list[LineSpan] = []
        at = opened = 0
        while True:
            if state != "":
                tag, closing = self._blocks[state]
                end = closing.search(line, at)
                if end is None:
                    if len(line) > opened:
                        spans.append((tag, opened, len(line)))
                    return spans, state
                spans.append((tag, opened, end.end()))
                at, state = end.end(), ""
            found = self._start.search(line, at)
            while found is not None and found.end() == found.start():  # an empty match would never move on
                found = self._start.search(line, found.end() + 1) if found.end() < len(line) else None
            if found is None:
                return spans, ""
            name = str(found.lastgroup)
            number, at = int(name[1:-1]), found.end()
            if name[0] == "b":
                state, opened = number, found.start()
            elif self._tags[number]:
                spans.append((self._tags[number], found.start(), at))


JSON = RegexHighlighter([
    ("definition", r'"(?:\\.|[^"\\])*"(?=\s*:)'),
    ("string", r'"(?:\\.|[^"\\])*"?'),
    ("number", r"-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b"),
    ("keyword", r"\b(?:true|false|null)\b"),
])

_SQL_KEYWORDS = """add all alter and any as asc begin between by cascade case check column commit constraint create cross current
    database default delete desc distinct drop else end escape except exists explain fetch first following for foreign from full
    function grant group having if ilike in index inner insert intersect into is join key last lateral left like limit
    materialized natural not null nulls of offset on only or order outer over partition preceding primary procedure range recursive
    references release rename replace returning revoke right rollback row rows savepoint select set some table temporary then
    to transaction trigger truncate unbounded union unique update using vacuum values view when where window with true false"""
_SQL_TYPES = """bigint bigserial binary bit blob bool boolean bytea char character clob date datetime decimal double float
    int integer interval json jsonb money numeric nvarchar precision real serial smallint text time timestamp timestamptz tinyint
    uuid varbinary varchar xml"""
SQL = RegexHighlighter(
    [
        ("comment", r"--.*"),
        ("", r'"[^"]*"|`[^`]*`'),
        ("keyword", rf"\b(?:{'|'.join(_SQL_KEYWORDS.split())})\b"),
        ("builtin", rf"\b(?:{'|'.join(_SQL_TYPES.split())})\b|\b[a-z_]\w*(?=\()"),
        ("number", r"\b\d+(?:\.\d+)?(?:e[+-]?\d+)?\b"),
        ("", r"\w+"),
    ],
    blocks=[("comment", r"/\*", r"\*/"), ("string", "'", "'")],  # a doubled '' closes one string and opens the next
    comment="--", ignore_case=True,
)


# -- Python ------------------------------------------------------------------------------------------------

_TOKEN = re.compile(r"""
    (?P<string>(?P<prefix>(?<!\w)[rRbBuUfFtT]{1,2})?(?P<quote>\"{3}|'{3}|"|'))
    |(?P<comment>\#.*)
    |(?P<decorator>(?<!\S)@[\w.]*)
    |(?P<number>(?<!\w)(?:0[xX][\da-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d+)?[jJ]?))
    |(?P<name>[^\W\d]\w*)
""", re.VERBOSE)
_CLOSING = {quote: re.compile(rf"(?:\\.|\\$|[^\\])*?{quote}") for quote in ('"""', "'''", '"', "'")}
_FIELD = re.compile(r"\{\{|\}\}|\{")


class PythonHighlighter:
    """Colours Python, line by line. ``PYTHON`` is the one to use: it keeps nothing of its own."""

    comment = "#"

    def __call__(self, line: str, state: str = "") -> tuple[tuple[LineSpan, ...], str]:
        """The spans of ``line``. ``state`` is the opening of a string that began on an earlier line, such as ``f'''``."""
        return _python_line(line, state)


PYTHON = PythonHighlighter()


@lru_cache(maxsize=REMEMBERED)
def _python_line(line: str, state: str) -> tuple[tuple[LineSpan, ...], str]:
    spans: list[LineSpan] = []
    state = _python_code(line, 0, len(line), state, spans)
    return tuple(spans), state


def _python_code(line: str, at: int, stop: int, state: str, spans: list[LineSpan]) -> str:
    before = ""  # the name in front
    if state:
        at, state = _python_string(line, at, at, stop, state, spans)
    while at < stop:
        found = _TOKEN.search(line, at, stop)
        if found is None:
            break
        kind, start, at = str(found.lastgroup), found.start(), found.end()
        if found["quote"]:
            at, state = _python_string(line, start, at, stop, (found["prefix"] or "").lower() + found["quote"], spans)
        elif kind == "decorator":
            if line[:start].strip():
                at = start + 1  # the operator between two matrices
            else:
                spans.append(("decorator", start, at))
        elif kind != "name":
            spans.append((kind, start, at))
        else:
            name = found[0]
            if before in ("def", "class"):
                spans.append(("definition", start, at))
            elif keyword.iskeyword(name):
                spans.append(("keyword", start, at))
            elif name in BUILTINS and line[start - 1:start] != ".":
                spans.append(("builtin", start, at))
            before = name
            continue
        before = ""
    return state


def _python_string(line: str, start: int, body: int, stop: int, opening: str, spans: list[LineSpan]) -> tuple[int, str]:
    """Colour a string from ``start``; its text begins at ``body``. Where it ends, and what is open after the line."""
    quote = opening.lstrip("rbuft")
    found = _CLOSING[quote].match(line, body, stop)
    end = found.end() if found else stop
    # A string with one quote goes on only after a backslash at the very end of the line.
    still_open = found is None and (len(quote) == 3 or (stop == len(line) and line.endswith("\\") and not line.endswith("\\\\")))
    if "f" in opening or "t" in opening:
        inner = end - len(quote) if found else end
        at = body
        while True:
            field = _FIELD.search(line, at, inner)
            if field is None:
                break
            at = field.end()
            if field[0] != "{":
                continue
            close = _field_end(line, at, inner)
            spans.append(("string", start, at))
            _python_code(line, at, close, "", spans)
            start = at = close
    if end > start:
        spans.append(("string", start, end))
    return end, opening if still_open else ""


def _field_end(line: str, at: int, stop: int) -> int:
    """Where the expression of an f-string field ends: at its ``}``, ``:`` or ``!r``."""
    depth = 0
    for place in range(at, stop):
        character = line[place]
        if character in "([{":
            depth += 1
        elif character in ")]}" and depth:
            depth -= 1
        elif not depth and (character in "}:" or (character == "!" and line[place + 1:place + 2] != "=")):
            return place
    return stop


# -- folding -------------------------------------------------------------------------------------------------

_BRACKET = re.compile(r"[()\[\]{}]")
_CLOSES = {")": "(", "]": "[", "}": "{"}
# A line that starts with one of these begins a statement, so a bracket that is still open was never closed.
_STATEMENT = re.compile(r"\s*(?:@|(?:async\s+def|def|class|return|import|while|with|try|raise|pass|break|continue|del|global|nonlocal"
                        r"|assert|elif|except|finally)\b)")
_BLANK, _COMMENT, _CODE = 0, 1, 2


@lru_cache(maxsize=REMEMBERED)
def _shape(line: str, state: str) -> tuple[int, int, str, str]:
    """Kind of line, width of its indentation, the brackets without a partner on the line, and the state after it."""
    spans, after = _python_line(line, state)
    text = line.lstrip()
    if not text:
        return _BLANK, 0, "", after
    indent = len(line[:len(line) - len(text)].expandtabs(8))
    if text[0] == "#" and not state:
        return _COMMENT, indent, "", after
    left: list[str] = []
    quiet = [(start, end) for tag, start, end in reversed(spans) if tag in ("string", "comment")]  # the next one last
    for found in _BRACKET.finditer(line):
        place, bracket = found.start(), found[0]
        while quiet and quiet[-1][1] <= place:
            quiet.pop()
        if quiet and quiet[-1][0] <= place:
            continue
        if left and left[-1] == _CLOSES.get(bracket):
            left.pop()
        else:
            left.append(bracket)
    return _CODE, indent, "".join(left), after


def python_folds(lines: list[str]) -> Iterator[tuple[int, int] | None]:
    """The parts of Python source that can be folded: a line and the deeper lines under it, brackets and strings over several lines.

    It works by indentation, so it needs no colon and copes with code that does not parse. It also suits other languages
    that indent their blocks or use brackets, such as JSON and SQL."""
    blocks: list[tuple[int, int, int]] = []  # indentation, first and last line of the statements that are still open
    brackets: list[tuple[str, int]] = []
    trailing: list[tuple[int, int]] = []  # comments since the last code: they belong to the block they are indented for
    last = string_line = 0  # the last line with code
    state = ""

    def closed(block: tuple[int, int, int]) -> tuple[int, int]:
        """The lines of a statement and of what is indented under it. Alone it is no block, whatever lines it has."""
        end = last
        for line_number, indent in trailing:
            if indent <= block[0]:
                break
            end = line_number
        return block[1], end if end > block[2] else 0

    def extend(number: int) -> None:
        nonlocal last
        last = number
        if blocks:
            blocks[-1] = (*blocks[-1][:2], number)

    for number, line in enumerate(lines, 1):
        if number % 100 == 0:
            yield None
        inside = state
        kind, indent, marks, state = _shape(line, state)
        if inside:
            extend(number)
            if state != inside and number > string_line:
                yield string_line, number
        elif kind == _BLANK:
            continue
        elif brackets and not _STATEMENT.match(line):
            extend(number)
        elif kind == _COMMENT:
            trailing.append((number, indent))
            continue
        else:
            brackets.clear()
            while blocks and blocks[-1][0] >= indent:
                first, end = closed(blocks.pop())
                if end > first:
                    yield first, end
            blocks.append((indent, number, number))
            trailing.clear()
            last = number
        if state and state != inside:
            string_line = number
        for bracket in marks:
            if bracket not in _CLOSES:
                brackets.append((bracket, number))
                continue
            place = next((place for place in range(len(brackets) - 1, -1, -1) if brackets[place][0] == _CLOSES[bracket]), -1)
            if place < 0:
                continue  # nothing opened it
            first = brackets[place][1]
            del brackets[place:]
            end = number - 1 if line.lstrip()[0] in _CLOSES else number  # the closing line stays in view
            if end > first:
                yield first, end
    while blocks:
        first, end = closed(blocks.pop())
        if end > first:
            yield first, end


__all__ = ["BUILTINS", "Folder", "Highlighter", "JSON", "LineSpan", "PYTHON", "PythonHighlighter", "RegexHighlighter", "SQL", "python_folds"]
