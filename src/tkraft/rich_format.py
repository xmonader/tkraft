"""The document of the rich text editor, and its conversions to and from Markdown and HTML. It needs no display.

    document = rich_format.from_markdown("# Title\\n\\nSome **bold** text.\\n\\n- one\\n- two")
    rich_format.to_html(document)
    for block in rich_format.blocks(document):
        print(block["type"], "".join(run["text"] for run in block["runs"]))

A document is a list of blocks, made of plain dictionaries, lists, strings, numbers and booleans, so ``json`` can store
it. Every block has these four keys:

``type``
    "paragraph", "heading", "bullet", "number", "check", "quote", "code", "rule" or "image".
``level``
    1 to 3 for a heading. 0 to 8 for a bullet, number or check item, where 0 is the outermost list. 0 for the others.
``align``
    "left", "center" or "right".
``runs``
    A list of pieces of text. A run is ``{"text": str}`` with a key for each format that is set, and no key for a format
    that is not: ``bold``, ``italic``, ``underline``, ``strike`` and ``code`` (True), ``color`` and ``highlight``
    ("#rrggbb"), ``size`` (whole points, 1 to 400), ``family`` (the name of a font) and ``link`` (an address). A "\\n" in
    a text is a line break inside the block. No run is empty, and two runs side by side differ in their formats. A code
    block has at most one run and it has no formats. A rule and an image have no runs.

Three types have more keys. "check" has ``checked`` (a bool). "code" has ``language`` (a string, empty when unknown).
"image" has ``src`` (the path of a file, a web address or a ``data:image/...;base64,`` address), ``alt`` (a string) and
``width`` (design pixels, 0 for the picture's own width).

A line break has no format of its own: it gets those of the text before it in its block.

A table is a "paragraph" block with one more key, ``table``::

    {"header": True, "aligns": ["left", "right"], "rows": [[runs, runs], [runs, runs]]}

``header`` says whether the first row is a header, ``aligns`` has the alignment of each column and every cell is a list of
runs on one line. Its ``runs`` are made from the rows, with tabs between the cells and a line break between the rows, so that
what does not know tables still shows the text; they are not read back. A table has at most ``MAX_COLUMNS`` columns and
``MAX_CELLS`` cells.

A numbered item does not hold its number: ``numbers(document)`` works them out. The empty document is ``[]``, and one empty
plain paragraph is the same document.

``blocks`` accepts blocks that leave out keys, and yields them complete. It raises ``ValueError`` for what cannot be a
document.

Markdown keeps the block types, list levels (an item is at most one level below the one before it), line breaks, bold, italic, strikethrough, inline code and links; underline is
written as ``<u>``. It has no alignment, colours, sizes, font families or image widths, and no bold spaces: a space at the
end of a bold word is written after the closing stars. HTML keeps everything. Both leave out an address that could run a
program (``javascript:`` and the like) and keep its text. A heading of level 4 to 6 is read as level 3. Text of unknown
HTML elements is kept, the contents of ``script`` and ``style`` are not.

Both read and write tables. Markdown always has a header row: a table without one is written with an empty header, which is
read back as no header, and so is a header whose cells are all empty. An HTML table is read as a table when its cells hold text; one that is used to lay out a page, with
headings, lists, several paragraphs or other tables in its cells, or with one column and no header, is read as its text.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Iterable, Iterator
from html.parser import HTMLParser
from typing import Any

from . import markdown

Block = dict[str, Any]
Run = dict[str, Any]
Format = dict[str, Any]

LISTS = ("bullet", "number", "check")
OBJECTS = ("rule", "image")
TYPES = ("paragraph", "heading", *LISTS, "quote", "code", *OBJECTS)
ALIGNS = ("left", "center", "right")
FLAGS = ("bold", "italic", "underline", "strike", "code")
FORMATS = (*FLAGS, "color", "highlight", "size", "family", "link")
MAX_LEVEL = 8
MAX_SIZE = 400
MAX_COLUMNS = 50  # of a table
MAX_CELLS = 5000  # of a table

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]")
_SCHEME = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*:")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_FAMILY = re.compile(r"[^\x00-\x1f\x7f\"'`;:,{}<>\\]+")
_PICTURE_DATA = re.compile(r"data:image/(?:png|gif|jpeg|webp|bmp);base64,[A-Za-z0-9+/=]*")
_LINK_SCHEMES = ("http:", "https:", "mailto:", "tel:")


# -- checking -------------------------------------------------------------------------------------------------------


def clean_text(text: str) -> str:
    """``text`` with "\\n" line ends and without the control characters that no format can hold."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return _CONTROL.sub(lambda match: "\ufffd" if match.group() >= "\ud800" else "", text)


def check_format(name: str, value: Any) -> Any:
    """The value of one character format as a run holds it, or None when it means "not set"."""
    if name not in FORMATS:
        raise ValueError(f"format must be one of {', '.join(FORMATS)}, not {name!r}")
    if value is None or value is False or value == "":
        return None
    if name in FLAGS:
        if value is not True:
            raise ValueError(f"{name} must be True or False, not {value!r}")
        return True
    if name == "size":
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_SIZE:
            raise ValueError(f"size must be a whole number of points from 1 to {MAX_SIZE}, not {value!r}")
        return value
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text, not {value!r}")
    if name == "link":
        value = value.strip()
        if _CONTROL.search(value) or "\n" in value or "\t" in value:
            raise ValueError(f"link must be an address on one line, not {value!r}")
        return value or None
    if name == "family":
        value = value.strip()
        if not _FAMILY.fullmatch(value):
            raise ValueError(f"family must be the name of a font, not {value!r}")
        return value
    if not _HEX.fullmatch(value):
        raise ValueError(f"{name} must be a colour like #2563eb, not {value!r}")
    return value.lower()


def _clean_run(run: Any) -> Run:
    if not isinstance(run, dict) or not isinstance(run.get("text"), str):
        raise ValueError(f"runs must hold dictionaries with a text, not {run!r}")
    unknown = set(run) - {"text", *FORMATS}
    if unknown:
        raise ValueError(f"run has an unknown key {sorted(map(str, unknown))[0]!r}")
    found: Run = {"text": clean_text(run["text"])}
    for name in FORMATS:
        value = check_format(name, run.get(name))
        if value is not None:
            found[name] = value
    return found


def join_runs(runs: Iterable[Run]) -> list[Run]:
    """Runs without empty ones, those with the same formats joined."""
    texts: list[list[str]] = []
    looks: list[Format] = []
    for run in runs:
        look = {name: run[name] for name in FORMATS if name in run}
        if not run["text"]:
            continue
        if looks and looks[-1] == look:
            texts[-1].append(run["text"])
        else:
            looks.append(look)
            texts.append([run["text"]])
    return [{"text": "".join(parts), **look} for parts, look in zip(texts, looks)]


def _breaks_joined(runs: list[Run]) -> list[Run]:
    """A line break shows no format of its own: it gets the one of the text before it, so equal documents compare equal."""
    if not any("\n" in run["text"] for run in runs):
        return runs
    found: list[Run] = []
    before: Format = {}
    for run in runs:
        look = {name: value for name, value in run.items() if name != "text"}
        for number, part in enumerate(run["text"].split("\n")):
            if number:
                found.append({"text": "\n", **before})
            if part:
                found.append({"text": part, **look})
                before = look
    return join_runs(found)


def _one_line(value: Any, name: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text, not {value!r}")
    return clean_text(value).replace("\n", " ").strip()


def _cell_runs(cell: Any) -> list[Run]:
    """The runs of a cell of a table: one line without tabs."""
    if cell is None:
        return []
    if isinstance(cell, str):
        cell = [{"text": cell}]
    if not isinstance(cell, (list, tuple)):
        raise ValueError(f"a cell of a table is a list of runs, not {cell!r:.80}")
    runs = [_clean_run(run) for run in cell]
    return join_runs({**run, "text": run["text"].replace("\n", " ").replace("\t", " ")} for run in runs)


def table_runs(rows: list[list[list[Run]]], header: bool) -> list[Run]:
    """The text of a table for what does not know tables: a line for each row, tabs between the cells."""
    found: list[Run] = []
    for number, row in enumerate(rows):
        for column, cell in enumerate(row):
            if number or column:
                found.append({"text": "\t" if column else "\n"})
            found += [{**run, "bold": True} if header and not number else run for run in cell]
    return _breaks_joined(join_runs(found))


def _clean_table(block: Block) -> Block:
    table = block["table"]
    if block.get("type", "paragraph") != "paragraph":
        raise ValueError(f"a table is a block of type paragraph, not {block.get('type')!r}")
    if not isinstance(table, dict) or not isinstance(table.get("rows"), (list, tuple)) or not table["rows"]:
        raise ValueError("a table is a dictionary with rows, and at least one")
    header, aligns = table.get("header", True), table.get("aligns") or []
    if not isinstance(header, bool):
        raise ValueError(f"header of a table must be True or False, not {header!r}")
    if not isinstance(aligns, (list, tuple)) or any(align not in ALIGNS for align in aligns):
        raise ValueError(f"aligns of a table must be a list of {', '.join(ALIGNS)}, not {aligns!r:.80}")
    if not all(isinstance(row, (list, tuple)) for row in table["rows"]):
        raise ValueError("a row of a table is a list of cells")
    width = max(len(aligns), *(len(row) for row in table["rows"]))
    if not width:
        raise ValueError("a table needs a column")
    if width > MAX_COLUMNS or width * len(table["rows"]) > MAX_CELLS:
        raise ValueError(f"a table has at most {MAX_COLUMNS} columns and {MAX_CELLS} cells, not {width} columns and {len(table['rows'])} rows")
    rows = [[_cell_runs(row[column] if column < len(row) else None) for column in range(width)] for row in table["rows"]]
    aligns = [*aligns, *["left"] * (width - len(aligns))]
    return {"type": "paragraph", "level": 0, "align": "left", "runs": table_runs(rows, header),
            "table": {"header": header, "aligns": aligns, "rows": rows}}


def _clean_block(block: Any) -> Block:
    if not isinstance(block, dict):
        raise ValueError(f"document must hold dictionaries, not {block!r}")
    if block.get("table") is not None:
        return _clean_table(block)
    kind, align = block.get("type", "paragraph"), block.get("align", "left")
    if kind not in TYPES:
        raise ValueError(f"type must be one of {', '.join(TYPES)}, not {kind!r}")
    if align not in ALIGNS:
        raise ValueError(f"align must be one of {', '.join(ALIGNS)}, not {align!r}")
    low, high = (1, 3) if kind == "heading" else (0, MAX_LEVEL) if kind in LISTS else (0, 0)
    level = block.get("level", low)
    if isinstance(level, bool) or not isinstance(level, int) or not low <= level <= high:
        raise ValueError(f"level of a {kind} must be from {low} to {high}, not {level!r}")
    runs = block.get("runs") or []
    if not isinstance(runs, (list, tuple)):
        raise ValueError(f"runs must be a list, not {runs!r}")
    runs = _breaks_joined(join_runs(_clean_run(run) for run in runs))
    if kind == "code":
        runs = join_runs({"text": run["text"]} for run in runs)
    found: Block = {"type": kind, "level": level, "align": align, "runs": [] if kind in OBJECTS else runs}
    if kind == "check":
        if not isinstance(block.get("checked", False), bool):
            raise ValueError(f"checked must be True or False, not {block['checked']!r}")
        found["checked"] = block.get("checked", False)
    elif kind == "code":
        found["language"] = _one_line(block.get("language"), "language").replace("`", "")
    elif kind == "image":
        found["src"], found["alt"] = _one_line(block.get("src"), "src"), _one_line(block.get("alt"), "alt")
        if not found["src"]:
            raise ValueError("src of an image must not be empty")
        width = block.get("width", 0)
        if isinstance(width, bool) or not isinstance(width, int) or width < 0:
            raise ValueError(f"width of an image must be a whole number from 0, not {width!r}")
        found["width"] = width
    return found


def blocks(document: Any) -> Iterator[Block]:
    """The blocks of a document, each complete and checked (see the module text). None is the empty document."""
    if document is None:
        return
    if isinstance(document, (str, bytes, dict)) or not isinstance(document, Iterable):
        raise ValueError(f"document must be a list of blocks, not {document!r:.80}")
    for block in document:
        yield _clean_block(block)


def clean(document: Any) -> list[Block]:
    """The document in its one normal form: two documents that say the same are equal afterwards."""
    found = list(blocks(document))
    return [] if found == [{"type": "paragraph", "level": 0, "align": "left", "runs": []}] else found


def next_counts(counts: tuple[int, ...], kind: str, level: int) -> tuple[int, ...]:
    """The numbering after an item, from that before it: how many items each open level has counted."""
    if kind not in LISTS:
        return ()
    if kind != "number":
        return counts[:level]
    counts = (*counts, *(0,) * (level + 1))[: level + 1]
    return (*counts[:level], counts[level] + 1)


def numbers(document: Iterable[Block]) -> list[int]:
    """The number of every block: 1 and up for a numbered item, 0 for the others."""
    found, counts = [], ()
    for block in document:
        counts = next_counts(counts, block["type"], block["level"])
        found.append(counts[-1] if block["type"] == "number" else 0)
    return found


def plain_text(document: Any, markers: bool = False) -> str:
    """The text alone, a line for each block. ``markers`` writes "- ", "1. " or "[x] " before list items."""
    whole = list(blocks(document))
    lines = []
    for block, number in zip(whole, numbers(whole)):
        text = block["alt"] if block["type"] == "image" else "".join(run["text"] for run in block["runs"])
        if markers:
            text = {"bullet": "- ", "number": f"{number}. ", "check": "[x] " if block.get("checked") else "[ ] ",
                    "rule": "---"}.get(block["type"], "") + text
            text = "    " * (block["level"] if block["type"] in LISTS else 0) + text
        lines.append(text)
    return "\n".join(lines)


def safe_link(address: str) -> str:
    """The address when a page may hold it: http, https, mailto, tel or one without a scheme. Otherwise ""."""
    address = address.strip()
    if _CONTROL.search(address) or "\n" in address or "\t" in address:
        return ""
    scheme = _SCHEME.match(address)
    return address if not scheme or scheme.group().lower() in _LINK_SCHEMES else ""


def safe_picture(source: str) -> str:
    """The source when a page may hold it: a path, a web address or the data of a picture. Otherwise ""."""
    source = source.strip()
    scheme = _SCHEME.match(source)
    if not scheme or len(scheme.group()) == 2 or scheme.group().lower() in ("http:", "https:"):  # C: is a drive
        return "" if _CONTROL.search(source) or "\n" in source else source
    return source if _PICTURE_DATA.fullmatch(source) else ""


def _image(source: str, alt: str, width: int = 0) -> Block:
    """An image, or a paragraph with its description when the source is not to be used."""
    alt, source = _one_line(alt, "alt"), safe_picture(source)
    if source:
        return _clean_block({"type": "image", "src": source, "alt": alt, "width": width})
    return _clean_block({"runs": [{"text": alt}]})


# -- nesting formats: shared by both writers ------------------------------------------------------------------------------


def _nested(runs: list[Run], order: tuple[str, ...]) -> list[tuple[str, Any, Any]]:
    """The runs as ("open", name, value), ("text", text, run) and ("close", name, value), properly nested. A format that
    lasts longer is opened first; between equals ``order`` decides."""
    found: list[tuple[str, Any, Any]] = []
    ends: list[Format] = [{} for _run in runs]  # where each format of a run ends
    for index in reversed(range(len(runs))):
        for name in order:
            if name in runs[index]:
                follows = index + 1 < len(runs) and runs[index + 1].get(name) == runs[index][name]
                ends[index][name] = ends[index + 1][name] if follows else index
    stack: list[tuple[str, Any]] = []
    for index, run in enumerate(runs):
        keep = next((depth for depth, (name, value) in enumerate(stack) if run.get(name) != value), len(stack))
        while len(stack) > keep:
            found.append(("close", *stack.pop()))
        held = {name for name, _value in stack}
        missing = [name for name in order if name in run and name not in held]
        for name in sorted(missing, key=lambda name: -ends[index][name]):
            stack.append((name, run[name]))
            found.append(("open", name, run[name]))
        found.append(("text", run["text"], run))
    while stack:
        found.append(("close", *stack.pop()))
    return found


# -- writing Markdown -------------------------------------------------------------------------------------------------

_MARKS = {"bold": "**", "italic": "_", "strike": "~~"}
_TAGS = {"bold": "strong", "italic": "em", "strike": "s", "underline": "u"}
_ORDER = ("link", "underline", "bold", "italic", "strike")
_ENTITY = re.compile(r"&(?=#?\w+;)")
_LINE_START = re.compile(r"(#{1,6}(?=[ \t]|$)|>|[+-](?=[ \t]|$)|[-=]+[ \t]*$|-(?=[ \t-]*$))")
_LINE_NUMBER = re.compile(r"(\d{1,9})([.)])(?=[ \t]|$)")
_EMPTY = "&nbsp;"  # stands for an empty line: a real no-break space is written as the character


def _blank(char: str) -> bool:
    return not char or char.isspace()


def _mark(char: str) -> bool:
    """Whether Markdown counts a character as punctuation."""
    return bool(char) and unicodedata.category(char)[0] in "PS"


def _sides(before: str, after: str) -> tuple[bool, bool]:
    """Whether a row of delimiters between two characters can open and can close (the flanking rules of CommonMark)."""
    left = not _blank(after) and (not _mark(after) or _blank(before) or _mark(before))
    right = not _blank(before) and (not _mark(before) or _blank(after) or _mark(after))
    return left, right


def _can(mark: str, before: str, after: str) -> tuple[bool, bool]:
    left, right = _sides(before, after)
    if mark == "_":
        return left and (not right or _mark(before)), right and (not left or _mark(after))
    return left, right


def _bare_edges(runs: list[Run]) -> list[Run]:
    """Bold, italic and strikethrough taken off the spaces at their ends, where Markdown cannot write them."""
    pieces = [{**run, "text": part} for run in runs for part in ([run["text"]] if "code" in run else re.split(r"(\s+)", run["text"])) if part]
    for name in ("bold", "italic", "strike"):
        for way in (range(len(pieces)), reversed(range(len(pieces)))):
            inside = False
            for index in way:
                piece = pieces[index]
                if name not in piece:
                    inside = False
                elif not inside and piece["text"].isspace() and "code" not in piece:
                    del piece[name]
                else:
                    inside = True
    return join_runs(pieces)


def _escaped(text: str) -> str:
    text = re.sub(r"([\\`*_\[\]])", r"\\\1", text)
    text = re.sub(r"~(?=~)|(?<=~)~|^~|~$", r"\\~", text)
    text = re.sub(r"<(?=[a-zA-Z/!?])", r"\\<", text)
    text = re.sub(r"!$", r"\\!", text)  # or a link after it becomes a picture
    return _ENTITY.sub("&amp;", text)


def _target(address: str) -> str:
    """An address as the target of a link or picture."""
    if re.fullmatch(r"[^\s()<>\\]+", address):
        return _ENTITY.sub("&amp;", address)
    return "<" + _ENTITY.sub("&amp;", re.sub(r"([\\<>])", r"\\\1", address)) + ">"


def _code_span(text: str) -> str:
    fence = "`" * (max((len(row) for row in re.findall(r"`+", text)), default=0) + 1)
    pad = " " if text[:1] == "`" or text[-1:] == "`" or (text[0] == text[-1] == " " and text.strip(" ")) else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _markdown_inline(runs: list[Run]) -> str:
    """The runs of a block in Markdown. "\\n" stands for a line break."""
    kept = []
    for run in runs:
        look = {name: run[name] for name in ("bold", "italic", "underline", "strike", "code") if name in run}
        if safe_link(run.get("link", "")):
            look["link"] = safe_link(run["link"])
        kept.append({"text": run["text"], **look})
    parts: list[str] = []
    marks: list[tuple[int, str, bool]] = []  # place in parts, format, opens
    for what, value, more in _nested(_bare_edges(join_runs(kept)), _ORDER):
        if what == "text":
            if "code" in more:
                parts.append("\n".join(_code_span(part) if part else "" for part in value.split("\n")))
            else:
                parts.append(_escaped(value))
        elif value == "link":
            parts.append("[" if what == "open" else f"]({_target(more)})")
        elif value == "underline":
            parts.append("<u>" if what == "open" else "</u>")
        else:
            marks.append((len(parts), value, what == "open"))
            parts.append(_MARKS[value])

    # Where Markdown would not see a delimiter as one (as in "**a.**b"), both ends are written as HTML tags.
    pairs, waiting = [], []
    for place, name, opens in marks:
        if opens:
            waiting.append((place, name))
        else:
            pairs.append((*waiting.pop(), place))
    changed = True
    while changed:  # a tag changes what is beside its neighbours
        changed = False
        for start, name, end in pairs:
            mark = _MARKS[name]
            if parts[start] != mark:
                continue
            fits = _can(mark, parts[start - 1][-1:] if start else "", parts[start + 1][:1])[0]
            if not fits or not _can(mark, parts[end - 1][-1:], parts[end + 1][:1] if end + 1 < len(parts) else "")[1]:
                parts[start], parts[end] = f"<{_TAGS[name]}>", f"</{_TAGS[name]}>"
                changed = True
    return "".join(parts)


def _markdown_lines(runs: list[Run]) -> list[str]:
    """The lines of a block, with line breaks and with what would start another kind of block escaped."""
    source = _markdown_inline(runs).split("\n")
    if source == [""]:
        return [""]
    lines = []
    for line in source:
        body = line.strip(" \t")
        if not body:
            lines.append("".join("&#9;" if char == "\t" else "&#32;" for char in line))
            continue
        if _LINE_START.match(body) or markdown.TABLE_LINE.match(body):
            place = len(body) - len(body.lstrip())  # behind a no-break space, which Markdown does not escape
            body = body[:place] + "\\" + body[place:]
        body = _LINE_NUMBER.sub(r"\1\\\2", body, count=1) if _LINE_NUMBER.match(body) else body
        start, end = line[: len(line) - len(line.lstrip(" \t"))], line[len(line.rstrip(" \t")):]
        edges = ["".join("&#9;" if char == "\t" else "&#32;" for char in part) for part in (start, end)]
        lines.append(edges[0] + body + edges[1])
    joined = lines[0]
    for before, after in zip(lines, lines[1:]):  # a backslash cannot stand beside an empty line
        joined += ("\\\n" if before and after else "<br>") + after
    return joined.split("\n")


def _markdown_cell(runs: list[Run]) -> str:
    source = _markdown_inline(runs)
    body = source.strip(" ")
    start, end = source[: len(source) - len(source.lstrip(" "))], source[len(source.rstrip(" ")):] if body else ""
    return ("&#32;" * len(start) + body + "&#32;" * len(end)).replace("|", "\\|")


def _markdown_table(table: dict[str, Any]) -> str:
    rows = table["rows"] if table["header"] else [[[]] * len(table["aligns"]), *table["rows"]]
    lines = ["| " + " | ".join(_markdown_cell(cell) for cell in row) + " |" for row in rows]
    marks = {"left": "---", "center": ":---:", "right": "---:"}
    lines.insert(1, "| " + " | ".join(marks[align] for align in table["aligns"]) + " |")
    return "\n".join(lines)


def to_markdown(document: Any) -> str:
    """The document as Markdown (CommonMark, with check lists and strikethrough as GitHub writes them)."""
    whole = list(blocks(document))
    parts: list[tuple[str, str]] = []  # type, source
    open_items: list[tuple[int, int]] = []  # level and width of the lines of every list item this one is in
    for block, number in zip(whole, numbers(whole)):
        kind = block["type"]
        if kind not in LISTS:
            open_items = []
        if "table" in block:
            kind, source = "table", _markdown_table(block["table"])
        elif kind == "rule":
            source = "---"
        elif kind == "image":
            alt = _escaped(block["alt"])
            picture = safe_picture(block["src"])
            source = f"![{alt}]({_target(picture)})" if picture else "\n".join(_markdown_lines([{"text": block["alt"]}])) or _EMPTY
        elif kind == "code":
            text = "".join(run["text"] for run in block["runs"])
            fence = "`" * max(3, max((len(row) for row in re.findall(r"`+", text)), default=0) + 1)
            language = _ENTITY.sub("&amp;", re.sub(r"\\(?=[!-/:-@\[-`{-~])", r"\\\\", block["language"]))
            source = f"{fence}{language}\n{text}\n{fence}"
        else:
            lines = _markdown_lines(block["runs"])
            if kind == "heading":
                body = "<br>".join(line.removesuffix("\\") if index + 1 < len(lines) else line for index, line in enumerate(lines))
                bare = body.rstrip("#")
                body = body if bare == body else bare + "\\" + body[len(bare):]  # or they close the heading
                source = ("#" * block["level"] + " " + body).rstrip(" ")
            elif kind == "quote":
                source = "\n".join("> " + (line or _EMPTY) for line in lines)
            elif kind in LISTS:
                while open_items and open_items[-1][0] >= block["level"]:
                    open_items.pop()
                left = sum(width for _level, width in open_items)
                marker = f"{number}. " if kind == "number" else "- "
                open_items.append((block["level"], len(marker)))
                box = ("[x] " if block["checked"] else "[ ] ") if kind == "check" else ""
                source = "\n".join(" " * (left + (0 if not index else len(marker))) + (marker + box if not index else "") + line
                                   for index, line in enumerate(lines)).rstrip(" ")
            else:
                source = "\n".join(lines) or _EMPTY
        parts.append((kind, source))
    out = ""
    for index, (kind, source) in enumerate(parts):
        before = parts[index - 1][0] if index else ""
        if index:
            out += "\n" if kind in LISTS and before in LISTS else "\n>\n" if kind == before == "quote" else "\n\n"
        out += source
    return out + "\n" if out else ""


# -- reading Markdown ---------------------------------------------------------------------------------------------------

# What repeats and could match the same characters as its neighbour is possessive (``*+``): a long row of spaces is read once.
_FENCE = re.compile(r"( {0,3})(`{3,}+|~{3,}+)([^`]*)$")
_RULE = re.compile(r" {0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$")
_HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t](.*))?$")
_ITEM = re.compile(r"([ \t]*)([-*+]|\d{1,9}[.)])(?:([ \t]+)(.*)|$)")
_CHECK = re.compile(r"\[([ xX])\](?:[ \t]+|$)")
_INLINE_TAG = re.compile(r"</?([a-zA-Z][a-zA-Z0-9]*)(?:\s[^<>]*)?/?>")
_AUTOLINK = re.compile(r"<((?:https?://|mailto:)[^\s<>]+)>", re.IGNORECASE)
_TAG_FORMATS = {"b": "bold", "strong": "bold", "i": "italic", "em": "italic", "u": "underline", "ins": "underline",
                "s": "strike", "del": "strike", "strike": "strike", "code": "code", "kbd": "code"}
_ESCAPABLE = set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")


def _unescape(text: str) -> str:
    """Escapes and entities resolved. An entity needs its semicolon: ``&copy=1`` in an address is not a sign."""
    return re.sub(r"\\([!-/:-@\[-`{-~])|&#?\w+;", lambda match: match.group(1) or html.unescape(match.group()), text)


def _bracket_ends(text: str) -> dict[int, int]:
    """The place of the closing bracket for every opening one, leaving out escaped ones and those in code."""
    ends, waiting, index = {}, [], 0
    rows = _code_ends(text)
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 1
        elif char == "`":
            if index in rows:
                index = rows[index][1]
                continue
            while text[index + 1:index + 2] == "`":
                index += 1
        elif char == "[":
            waiting.append(index)
        elif char == "]" and waiting:
            ends[waiting.pop()] = index
        index += 1
    return ends


def _code_ends(text: str) -> dict[int, tuple[str, int]]:
    """The content and the end of the code span that starts at each row of backticks, where one does."""
    found: dict[int, tuple[str, int]] = {}
    rows = [(match.start(), match.end()) for match in re.finditer(r"`+", text)]
    by_size: dict[int, list[int]] = {}
    for number, (start, end) in enumerate(rows):
        by_size.setdefault(end - start, []).append(number)
    position = {size: 0 for size in by_size}
    skip = -1
    for number, (start, end) in enumerate(rows):
        size = end - start
        if number <= skip:
            continue
        slashes = start
        while slashes and text[slashes - 1] == "\\":
            slashes -= 1
        if (start - slashes) % 2:
            # The first backtick is escaped; the others of the row still count, as a shorter row.
            size, start = size - 1, start + 1
            if not size:
                continue
        same = by_size.get(size, [])
        at = position.get(size, 0)
        while at < len(same) and same[at] <= number:
            at += 1
        position[size] = at
        if at < len(same):
            close = rows[same[at]]
            content = text[end:close[0]].replace("\n", " ")
            if content[:1] == content[-1:] == " " and content.strip(" "):
                content = content[1:-1]
            found[start] = (content, close[1])
            skip = same[at]
    return found


_DESTINATION = re.compile(
    r"\(\s*+(?:<((?:\\.|[^<>\\\n])*+)>|((?:\\.|[^\s()\\]|\((?:\\.|[^\s()\\])*+\))*+))(?:\s++(?:\"[^\"]*\"|'[^']*'))?+\s*+\)")
_DEEPEST_LABEL = 20  # links and pictures inside each other; what is deeper is text


class _Inline:
    """Reads the inline part of Markdown into runs. A picture becomes a ("image", source, alt) entry."""

    def __init__(self, text: str, look: Format | None = None, depth: int = 0) -> None:
        self.depth = depth  # labels around this text
        self.pieces: list[Any] = []  # a run, a picture, or [mark, count, opens, closes, place] for delimiters
        self._read(text, look or {})

    def runs(self) -> list[Any]:
        return self.pieces

    def _read(self, text: str, look: Format) -> None:
        out: list[Any] = []
        codes, brackets = _code_ends(text), _bracket_ends(text) if self.depth < _DEEPEST_LABEL else {}
        plain: list[str] = []
        tags: list[tuple[str, str]] = []
        index = 0

        def flush() -> None:
            if plain:
                out.append({"text": "".join(plain), **look, **{name: True for _tag, name in tags}})
                plain.clear()

        while index < len(text):
            char = text[index]
            if char == "\\" and index + 1 < len(text) and (text[index + 1] in _ESCAPABLE or text[index + 1] == "\n"):
                plain.append(text[index + 1])
                index += 2
            elif char == "`" and index in codes:
                flush()
                content, index = codes[index]
                out.append({"text": content, **look, **{name: True for _tag, name in tags}, "code": True})
            elif char == "`":
                while text[index:index + 1] == "`":
                    plain.append("`")
                    index += 1
            elif char in "*_~":
                end = index
                while end < len(text) and text[end] == char:
                    end += 1
                flush()
                opens, closes = _can(char, text[index - 1:index] if index else "", text[end:end + 1])
                out.append([char, end - index, opens, closes, {**look, **{name: True for _tag, name in tags}}])
                index = end
            elif char in "![" and (start := index + (char == "!")) in brackets and (match := _DESTINATION.match(text, brackets[start] + 1)):
                flush()
                address = _unescape(match.group(1) if match.group(1) is not None else match.group(2))
                label = text[start + 1:brackets[start]]
                here = {**look, **{name: True for _tag, name in tags}}
                if char == "!":
                    alt = "".join(piece["text"] if isinstance(piece, dict) else piece[2] for piece in _Inline(label, None, self.depth + 1).runs())
                    out.append(("image", address, alt))
                else:
                    if safe_link(address):
                        here["link"] = safe_link(address)
                    out.extend(_Inline(label, here, self.depth + 1).runs())
                index = match.end()
            elif char == "<" and (match := _AUTOLINK.match(text, index)):
                flush()
                out.append({"text": match.group(1), **look, "link": match.group(1)})
                index = match.end()
            elif char == "<" and (match := _INLINE_TAG.match(text, index)) and self._tag(match, tags, flush, plain):
                index = match.end()
            elif char == "&" and (match := re.compile(r"&#?\w+;").match(text, index)):
                plain.append(html.unescape(match.group()))
                index = match.end()
            else:
                plain.append(char)
                index += 1
        flush()
        self.pieces.extend(_resolve(out))

    @staticmethod
    def _tag(match: re.Match[str], tags: list[tuple[str, str]], flush: Any, plain: list[str]) -> bool:
        name = match.group(1).lower()
        if name == "br":
            plain.append("\n")
            return True
        if name not in _TAG_FORMATS:
            return False
        flush()
        if match.group().startswith("</"):
            for place in reversed(range(len(tags))):
                if tags[place][0] == name:
                    del tags[place]
                    break
        else:
            tags.append((name, _TAG_FORMATS[name]))
        return True


def _resolve(pieces: list[Any]) -> list[Any]:
    """Match the delimiters (the method of the CommonMark specification) and give the text between them its formats."""
    looks: list[Format] = [{} for _piece in pieces]
    counts = [piece[1] if isinstance(piece, list) else 0 for piece in pieces]
    openers: list[int] = []
    searched: dict[tuple[Any, ...], int] = {}  # kind of closing row: the last opening row that is known not to fit it
    ranges: list[tuple[int, int, str]] = []
    for index, piece in enumerate(pieces):
        if not isinstance(piece, list):
            continue
        char, whole, opens, closes, _look = piece
        failed = False
        while closes and counts[index] and not failed:
            failed = True
            kind = (char, opens, whole % 3, counts[index] > 1)
            for place in reversed(range(len(openers))):
                start = openers[place]
                if start <= searched.get(kind, -1):
                    break
                other = pieces[start]
                if other[0] != char or (char == "~" and (counts[start] < 2 or counts[index] < 2)):
                    continue
                if char != "~" and (opens or other[3]) and (other[1] + whole) % 3 == 0 and (other[1] % 3 or whole % 3):
                    continue
                used = 2 if counts[start] >= 2 and counts[index] >= 2 else 1
                ranges.append((start, index, "strike" if char == "~" else "bold" if used == 2 else "italic"))
                counts[start] -= used
                counts[index] -= used
                del openers[place + 1:]
                if not counts[start]:
                    openers.pop()
                failed = False
                break
            if failed and openers:
                searched[kind] = openers[-1]
        if opens and counts[index]:
            openers.append(index)
    starts: dict[int, list[str]] = {}
    ends: dict[int, list[str]] = {}
    for start, end, name in ranges:
        starts.setdefault(start, []).append(name)
        ends.setdefault(end, []).append(name)
    active = {"bold": 0, "italic": 0, "strike": 0}
    found: list[Any] = []
    for index, piece in enumerate(pieces):
        for name in ends.get(index, ()):
            active[name] -= 1
        looks[index] = {name: True for name, depth in active.items() if depth}
        if isinstance(piece, list):
            if counts[index]:
                found.append({"text": piece[0] * counts[index], **piece[4], **looks[index]})
        elif isinstance(piece, dict):
            found.append({**piece, **looks[index]})
        else:
            found.append(piece)
        for name in starts.get(index, ()):
            active[name] += 1
    return found


def _inline_blocks(source: str, block: Block) -> list[Block]:
    """``block`` with the runs of ``source``; a picture inside it becomes a block of its own."""
    found: list[Block] = []
    runs: list[Run] = []
    pictures = 0
    for piece in _Inline(source).runs():
        if isinstance(piece, dict):
            runs.append(piece)
            continue
        if "".join(run["text"] for run in runs).strip():
            found.append({**block, "runs": runs})
        found.append(_image(piece[1], piece[2]))
        runs, pictures = [], pictures + 1
    if not pictures or "".join(run["text"] for run in runs).strip():
        found.append({**block, "runs": runs})
    return found


def _paragraph_source(lines: list[str]) -> str:
    """The lines of a paragraph as one text, where only a line break is a "\\n"."""
    out = ""
    for index, line in enumerate(lines):
        body = line.strip(" \t")
        if index + 1 == len(lines):
            return out + body
        slashes = len(body) - len(body.rstrip("\\"))
        out += body[:-1] + "<br>" if slashes % 2 else body + ("<br>" if line.endswith("  ") else " ")
    return out


def _columns(space: str) -> int:
    wide = 0
    for char in space:
        wide += 4 - wide % 4 if char == "\t" else 1
    return wide


def _read_markdown(lines: list[str], depth: int = 0) -> list[Block]:
    found: list[Block] = []
    text: list[str] = []
    target: Block = {"type": "paragraph"}  # what the lines in ``text`` belong to
    items: list[int] = []  # the column of the text of every list item that is open
    blank = False
    index = 0

    def flush() -> None:
        nonlocal target
        if text or target["type"] != "paragraph":
            source = _paragraph_source(text) if text else ""
            found.extend([{**target, "runs": []}] if source == _EMPTY else _inline_blocks(source, target))
        text.clear()
        target = {"type": "paragraph"}

    while index < len(lines):
        line = lines[index]
        index += 1
        if not line.strip(" \t"):
            flush()
            blank = True
            continue
        wide = _columns(line[: len(line) - len(line.lstrip(" \t"))])
        inside = [column for column in items if column <= wide]
        body = line.lstrip(" \t")
        fence = _FENCE.match(body)
        if fence and (fence.group(2)[0] == "`" or "~" in fence.group(2)):
            flush()
            code: list[str] = []
            closing = re.compile(rf"[ \t]*{re.escape(fence.group(2)[0])}{{{len(fence.group(2))},}}[ \t]*$")
            while index < len(lines) and not closing.match(lines[index]):
                row = lines[index]
                cut = min(wide, len(row) - len(row.lstrip(" ")))
                code.append(row[cut:])
                index += 1
            index += 1
            found.append({"type": "code", "language": _unescape(fence.group(3).strip()), "runs": [{"text": "\n".join(code)}]})
        elif text and target["type"] == "paragraph" and wide < 4 and re.fullmatch(r"(=+|-+)[ \t]*", body):
            target = {"type": "heading", "level": 1 if body[0] == "=" else 2}
            flush()
        elif _RULE.match(body):
            flush()
            items = inside
            found.append({"type": "rule"})
        elif match := _HEADING.match(body):
            flush()
            items = inside
            target = {"type": "heading", "level": min(3, len(match.group(1)))}
            title = (match.group(2) or "").strip(" \t")
            bare = title.rstrip("#")
            text.append(bare.rstrip(" \t") if not bare or bare[-1] in " \t" else title)  # a row of # at the end closes it
            flush()
        elif body.startswith(">"):
            flush()
            items = []
            quoted = [body]
            while index < len(lines) and lines[index].lstrip(" \t").startswith(">"):
                quoted.append(lines[index].lstrip(" \t"))
                index += 1
            inner = [row[2:] if row[1:2] == " " else row[1:] for row in quoted]
            if depth < 20:
                found.extend({**block, "type": "quote"} if block["type"] == "paragraph" and "table" not in block else block for block in _read_markdown(inner, depth + 1))
            else:  # a wall of > characters is text, not a tree to climb
                found.append({"type": "quote", "runs": [{"text": "\n".join(inner)}]})
        elif match := _ITEM.match(line):
            flush()
            marker, gap, rest = match.group(2), match.group(3) or " ", match.group(4) or ""
            items = inside
            kind: Block = {"type": "bullet" if marker in "-*+" else "number", "level": min(MAX_LEVEL, len(items))}
            items = [*items, wide + len(marker) + (_columns(gap) if _columns(gap) < 5 else 1)]
            box = _CHECK.match(rest)
            if box and kind["type"] == "bullet":
                kind.update(type="check", checked=box.group(1) != " ")
                rest = rest[box.end():]
            target = kind
            if rest:
                text.append(rest)
        elif not text and target["type"] == "paragraph" and (rows := _table_rows(lines, index - 1)):
            found.append(_read_table(rows))
            index += len(rows) - 1
        else:
            if blank and not text:
                items = inside
            text.append(line)
        blank = False
    flush()
    return found


def _table_rows(lines: list[str], index: int) -> list[str]:
    """The lines of the table that starts here, if one does."""
    if index + 1 >= len(lines) or "|" not in lines[index] or "|" not in lines[index + 1]:
        return []
    if not markdown.TABLE_LINE.match(lines[index + 1].strip()):
        return []
    if len(markdown.table_cells(lines[index])) != len(markdown.table_cells(lines[index + 1])):
        return []
    end = index
    while end < len(lines) and "|" in lines[end]:
        end += 1
    return [line.strip() for line in lines[index:end]]


def _read_table(lines: list[str]) -> Block:
    """A table of Markdown: its header, the line under it and its rows. One that is too large is shown as it is written."""
    marks = markdown.table_cells(lines[1])
    width = len(marks)
    if width > MAX_COLUMNS or width * (len(lines) - 1) > MAX_CELLS:
        return {"type": "code", "runs": [{"text": "\n".join(lines)}]}
    aligns = ["center" if mark.startswith(":") and mark.endswith(":") else "right" if mark.endswith(":") else "left" for mark in marks]
    rows = []
    for line in (lines[0], *lines[2:]):
        cells = markdown.table_cells(line)[:width]
        rows.append([[piece if isinstance(piece, dict) else {"text": piece[2]} for piece in _Inline(cell).runs()]
                     for cell in [*cells, *[""] * (width - len(cells))]])
    header = any(run["text"] for cell in rows[0] for run in cell)
    if not header and len(rows) > 1:
        del rows[0]
    return {"type": "paragraph", "table": {"header": header, "aligns": aligns, "rows": rows}}


def from_markdown(text: str) -> list[Block]:
    """The document of a Markdown text. It never fails: what is not Markdown is text."""
    if not isinstance(text, str):
        raise ValueError(f"text must be a string, not {text!r:.80}")
    return clean(_read_markdown(clean_text(text).split("\n")))


# -- writing HTML ---------------------------------------------------------------------------------------------------------

_HTML_ORDER = ("link", "family", "size", "color", "highlight", "bold", "italic", "underline", "strike", "code")
_HTML_TAGS = {"bold": "strong", "italic": "em", "underline": "u", "strike": "s", "code": "code"}
_STYLES = {"color": "color: {}", "highlight": "background-color: {}", "size": "font-size: {}pt", "family": "font-family: '{}'"}
_SPACES = re.compile(r"^[ \t]|[ \t]$|[ \t]{2}|\t|[ \t]\n|\n[ \t]")


def _html_runs(runs: list[Run]) -> str:
    kept = [{name: value for name, value in run.items() if name != "link" or safe_link(value)} for run in runs]
    out = []
    for what, value, more in _nested(join_runs(kept), _HTML_ORDER):
        if what == "text":
            out.append(html.escape(value).replace("\n", "<br>"))
        elif value == "link":
            out.append(f'<a href="{html.escape(safe_link(more))}">' if what == "open" else "</a>")
        elif value in _HTML_TAGS:
            out.append(f"<{_HTML_TAGS[value]}>" if what == "open" else f"</{_HTML_TAGS[value]}>")
        else:
            out.append(f'<span style="{html.escape(_STYLES[value].format(more))}">' if what == "open" else "</span>")
    text = "".join(run["text"] for run in runs)
    inner = "".join(out) + ("<br>" if not text or text.endswith("\n") else "")  # browsers do not show the last line break
    return f'<span style="white-space: pre-wrap">{inner}</span>' if _SPACES.search(text) else inner


def _html_table(table: dict[str, Any]) -> str:
    def row(cells: list[list[Run]], tag: str) -> str:
        parts = []
        for cell, align in zip(cells, table["aligns"]):
            style = f' style="text-align: {align}"' if align != "left" or tag == "th" else ""
            parts.append(f"<{tag}{style}>{_html_runs(cell) if cell else ''}</{tag}>")
        return f"<tr>{''.join(parts)}</tr>"

    rows = table["rows"]
    head = f"<thead>\n{row(rows[0], 'th')}\n</thead>\n" if table["header"] else ""
    body = "".join(f"{row(cells, 'td')}\n" for cells in rows[1 if table["header"] else 0:])
    return f"<table>\n{head}" + (f"<tbody>\n{body}</tbody>\n" if body else "") + "</table>"


def to_html(document: Any) -> str:
    """The document as a piece of HTML to put in the body of a page. Every text and address is escaped."""
    out: list[str] = []
    lists: list[list[str]] = []  # tag of each open list and the align of its open item, which stays open for the lists inside it

    def close(depth: int) -> None:
        while len(lists) > depth:
            tag, item = lists.pop()
            out.append(f"{'</li>' if item else ''}</{tag}>")

    for block in blocks(document):
        kind = block["type"]
        style = f' style="text-align: {block["align"]}"' if block["align"] != "left" else ""
        if kind in LISTS:
            tag, level = "ol" if kind == "number" else "ul", block["level"]
            close(level + 1)
            if len(lists) == level + 1 and lists[-1][0] != tag:
                close(level)
            elif len(lists) == level + 1 and lists[-1][1]:
                out.append("</li>")
            while len(lists) <= level:
                out.append(f"{chr(10) if out else ''}<{tag}>")
                lists.append([tag, ""])
            above = next((align for _tag, align in reversed(lists[:-1]) if align), "left")  # an item inherits it
            lists[-1][1] = block["align"]
            box = f'<input type="checkbox" disabled{" checked" if block["checked"] else ""}> ' if kind == "check" else ""
            look = "; ".join(part for part in ("list-style: none" if box else "", f"text-align: {block['align']}" if block["align"] != above else "") if part)
            out.append(f"\n<li{f' style={chr(34)}{look}{chr(34)}' if look else ''}>{box}{_html_runs(block['runs'])}")
            continue
        close(0)
        if out:
            out.append("\n")
        if "table" in block:
            out.append(_html_table(block["table"]))
        elif kind == "rule":
            out.append(f"<hr{style}>")
        elif kind == "image":
            source = safe_picture(block["src"])
            width = f' width="{block["width"]}"' if block["width"] else ""
            picture = f'<img src="{html.escape(source)}" alt="{html.escape(block["alt"])}"{width}>' if source else html.escape(block["alt"])
            out.append(f"<p{style}>{picture or '<br>'}</p>")
        elif kind == "code":
            text = html.escape("".join(run["text"] for run in block["runs"]))
            language = f' class="language-{html.escape(block["language"])}"' if block["language"] else ""
            out.append(f"<pre{style}><code{language}>{text}\n</code></pre>")
        elif kind == "quote":
            out.append(f"<blockquote{style}><p>{_html_runs(block['runs'])}</p></blockquote>")
        else:
            tag = f"h{block['level']}" if kind == "heading" else "p"
            out.append(f"<{tag}{style}>{_html_runs(block['runs'])}</{tag}>")
    close(0)
    return "".join(out) + "\n" if out else ""


# -- reading HTML -----------------------------------------------------------------------------------------------------------

_DROPPED = ("script", "style", "title", "template")
_VOID = ("br", "hr", "img", "input", "meta", "link", "base", "col", "embed", "source", "track", "wbr", "area", "param")
_HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 3, "h5": 3, "h6": 3}
_BOXES = ("p", "div", "section", "article", "header", "footer", "main", "nav", "aside", "address", "figure", "figcaption", "form",
          "fieldset", "table", "caption", "thead", "tbody", "tfoot", "tr", "dl", "dt", "dd", "details", "summary", "center", "body",
          "html", "head", "ul", "ol", "menu", "li", "blockquote", "pre", *_HEADINGS)
_HTML_FORMATS = {**_TAG_FORMATS, "cite": "italic", "var": "italic", "dfn": "italic", "samp": "code", "tt": "code"}
_NAMED = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000", "blue": "#0000ff", "yellow": "#ffff00",
    "cyan": "#00ffff", "aqua": "#00ffff", "magenta": "#ff00ff", "fuchsia": "#ff00ff", "gray": "#808080", "grey": "#808080",
    "silver": "#c0c0c0", "maroon": "#800000", "olive": "#808000", "lime": "#00ff00", "teal": "#008080", "navy": "#000080",
    "purple": "#800080", "orange": "#ffa500", "pink": "#ffc0cb", "brown": "#a52a2a", "gold": "#ffd700", "violet": "#ee82ee",
    "indigo": "#4b0082", "crimson": "#dc143c", "tomato": "#ff6347", "salmon": "#fa8072", "coral": "#ff7f50", "khaki": "#f0e68c",
    "darkgray": "#a9a9a9", "darkgrey": "#a9a9a9", "lightgray": "#d3d3d3", "lightgrey": "#d3d3d3", "darkred": "#8b0000",
    "darkgreen": "#006400", "darkblue": "#00008b", "lightblue": "#add8e6", "lightgreen": "#90ee90", "lightyellow": "#ffffe0",
}
_PAGE_LAYOUT = ("ul", "ol", "menu", "blockquote", "pre", "hr", "table", *_HEADINGS)  # in a cell: the table lays out a page
_DEEPEST = 400  # elements inside each other; what is deeper is read as if it stood here
_MARK = "#ffff00"  # what browsers show for <mark>


def css_colour(text: str) -> str:
    """The colour of a style as "#rrggbb", or "" when it is not one of the usual ways to write one."""
    text = text.strip().lower()
    if text in _NAMED:
        return _NAMED[text]
    if re.fullmatch(r"#[0-9a-f]{3}", text):
        return "#" + "".join(char * 2 for char in text[1:])
    if _HEX.fullmatch(text):
        return text
    match = re.fullmatch(r"rgba?\(\s*(\d{1,3})(?:\s*+,\s*|\s+)(\d{1,3})(?:\s*+,\s*|\s+)(\d{1,3})\s*(?:[,/]\s*([\d.]+%?)\s*)?\)", text)
    if match and match.group(4) not in ("0", "0.0", "0%"):
        return "#{:02x}{:02x}{:02x}".format(*(min(255, int(part)) for part in match.groups()[:3]))
    return ""


def _css(style: str) -> dict[str, str]:
    found = {}
    for part in style.split(";"):
        name, colon, value = part.partition(":")
        if colon:
            found[name.strip().lower()] = value.replace("!important", "").strip()
    return found


def _style_formats(style: dict[str, str], look: Format) -> None:
    """Put the formats of a style into ``look``."""
    weight = style.get("font-weight", "").lower()
    if weight:
        bold = weight in ("bold", "bolder") or (weight.isascii() and weight.isdigit() and int(weight) >= 600)
        look["bold"] = bold or None
    if "font-style" in style:
        look["italic"] = style["font-style"].lower() in ("italic", "oblique") or None
    lines = (style.get("text-decoration", "") + " " + style.get("text-decoration-line", "")).lower()
    if "underline" in lines:
        look["underline"] = True
    if "line-through" in lines:
        look["strike"] = True
    if colour := css_colour(style.get("color", "")):
        look["color"] = colour
    if colour := css_colour(style.get("background-color", style.get("background", ""))):
        look["highlight"] = colour
    size = re.fullmatch(r"(\d{1,5}(?:\.\d{1,9})?)(pt|px)", style.get("font-size", "").lower())
    if size:
        points = round(float(size.group(1)) * (1 if size.group(2) == "pt" else 0.75))
        if 1 <= points <= MAX_SIZE:
            look["size"] = points
    written = style.get("font-family", "").split(",")[0].strip()
    family = written.strip("'\"").strip()
    general = written.lower() in ("inherit", "initial", "serif", "sans-serif", "monospace", "system-ui")  # in quotes it is the name of a font
    if family and _FAMILY.fullmatch(family) and not general:
        look["family"] = family


class _Element:
    __slots__ = ("tag", "look", "align", "pre", "item")

    def __init__(self, tag: str, look: Format, align: str, pre: bool) -> None:
        self.tag, self.look, self.align, self.pre = tag, look, align, pre
        self.item: Block | None = None  # for li: the block, once it has begun


class _Grid:
    """A table as it is read."""

    def __init__(self, depth: int) -> None:
        self.depth = depth  # of the element of the table in the stack
        self.rows: list[list[list[Run]]] = []
        self.heads: list[bool] = []  # of each row: whether all its cells are headers
        self.aligns: dict[int, str] = {}
        self.spans: dict[int, int] = {}  # by column: how many rows a cell from above still covers
        self.cell: tuple[int, int, str] | None = None  # the columns and rows that the open cell spans, and its alignment

    def row(self) -> None:
        self.rows.append([])
        self.heads.append(True)

    def skip(self) -> None:
        """Leave empty the cells that one from a row above covers."""
        row = self.rows[-1]
        while self.spans.get(len(row), 0) and len(row) < MAX_COLUMNS:
            self.spans[len(row)] -= 1
            row.append([])


class _Layouts(HTMLParser):
    """Which tables of a page hold data, by the order in which they start."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.data: list[bool] = []
        self.open: list[list[Any]] = []  # [number, cells in this row, most cells, has a header, paragraphs in this cell]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.open:
            table = self.open[-1]
            if tag in _PAGE_LAYOUT:
                self.data[table[0]] = False
            if tag == "tr":
                table[1] = 0
            elif tag in ("td", "th"):
                table[1] += 1
                table[2], table[3], table[4] = max(table[2], table[1]), table[3] or tag == "th", 0
            elif tag in ("p", "div", "li"):
                table[4] += 1
                if table[4] > 1:
                    self.data[table[0]] = False
        if tag == "table" and len(self.open) < _DEEPEST:
            self.open.append([len(self.data), 0, 0, False, 0])
            self.data.append(True)

    def handle_endtag(self, tag: str) -> None:
        if tag == "table" and self.open:
            number, _now, most, head, _paragraphs = self.open.pop()
            if not most or (most < 2 and not head):
                self.data[number] = False

    def finish(self) -> list[bool]:
        while self.open:
            self.handle_endtag("table")
        return self.data


class _HtmlReader(HTMLParser):
    def __init__(self, data: list[bool] | None = None) -> None:
        super().__init__(convert_charrefs=True)
        self.data = data or []  # of each table, whether it is to be read as one
        self.tables = 0
        self.grid: _Grid | None = None
        self.found: list[Block] = []
        self.stack = [_Element("", {}, "left", False)]
        self.lists: list[str] = []
        self.dropped = ""
        self.runs: list[tuple[str, Format, bool]] | None = None  # the block being read: text, formats, keeps its spaces
        self.block: Block = {}
        self.cells = 0

    # -- the block that is being read ------------------------------------------------------------------------

    def _begin(self) -> None:
        """Start the block that text at this place belongs to."""
        self.runs, self.block = [], {"type": "paragraph"}
        for place in range(len(self.stack) - 1, -1, -1):
            element = self.stack[place]
            if element.tag in _HEADINGS:
                if any(outer.tag == "li" for outer in self.stack[:place]):
                    continue  # the text of a list item, in large letters
                self.block = {"type": "heading", "level": _HEADINGS[element.tag]}
            elif element.tag == "pre":
                self.block = {"type": "code", "language": ""}
            elif element.tag == "blockquote":
                self.block = {"type": "quote"}
            elif element.tag == "li":
                if element.item is not None:  # a second paragraph of the item, or text after a list inside it
                    if self.found and self.found[-1] is element.item:
                        self.found.pop()
                        self.block, self.runs = element.item, element.item.pop("pieces")
                        self.runs.append(("\n", {}, True))
                        return
                    break
                level = min(MAX_LEVEL, max(0, len(self.lists) - 1))
                self.block = {"type": "number" if self.lists[-1:] == ["ol"] else "bullet", "level": level}
                element.item = self.block
            else:
                continue
            break
        self.block["align"] = self.stack[-1].align

    def _end(self) -> None:
        """Finish the block."""
        if self.runs is None:
            return
        block, pieces, self.runs = self.block, self.runs, None
        block["pieces"] = pieces
        self.found.append(block)

    @staticmethod
    def finished(block: Block) -> Block:
        """The block with its spaces collapsed the way a browser does."""
        if "pieces" not in block:
            return block
        pieces = block.pop("pieces")
        if block["type"] == "code":
            text = "".join(text for text, _look, _pre in pieces)
            block["runs"] = [{"text": text.removesuffix("\n")}]
            return block
        runs: list[Run] = []
        kept: list[bool] = []
        fresh = True  # at the start of a line, or after a space: a space here is not shown
        for text, look, pre in pieces:
            if not pre:
                text = re.sub(r"[ \t\n\f]+", " ", text)
                if fresh:
                    text = text.removeprefix(" ")
            if text:
                if text[0] == "\n" and pre and runs and not kept[-1]:
                    runs[-1]["text"] = runs[-1]["text"].removesuffix(" ")
                fresh = text[-1] == "\n" or (text[-1] == " " and not pre)
                runs.append({"text": text, **{name: value for name, value in look.items() if value is not None}})
                kept.append(pre)
        if runs and not kept[-1]:
            runs[-1]["text"] = runs[-1]["text"].removesuffix(" ")
        while runs and not runs[-1]["text"]:
            runs.pop()
        if runs:
            runs[-1]["text"] = runs[-1]["text"].removesuffix("\n")  # the last line break of a block is not shown
        block["runs"] = runs
        return block

    def _add(self, text: str, pre: bool) -> None:
        if self.runs is None:
            self._begin()
        assert self.runs is not None
        self.runs.append((text, self.stack[-1].look, pre))

    # -- tables ----------------------------------------------------------------------------------------------------

    def _end_cell(self) -> None:
        grid = self.grid
        if grid is None or grid.cell is None:
            return
        columns, rows, align = grid.cell
        grid.cell = None
        pieces, self.runs = self.runs or [], None
        block = self.finished({"type": "paragraph", "pieces": pieces})
        row = grid.rows[-1]
        if align != "left":
            grid.aligns.setdefault(len(row), align)
        for number in range(columns):
            if len(row) >= MAX_COLUMNS:
                break
            if rows > 1:
                grid.spans[len(row)] = rows - 1
            row.append(block["runs"] if not number else [])

    def _end_table(self) -> None:
        self._end_cell()
        grid, self.grid = self.grid, None
        assert grid is not None
        self._end()
        rows = [(row, head) for row, head in zip(grid.rows, grid.heads) if row]
        if not rows:
            return
        width = max(len(row) for row, _head in rows)
        rows = rows[: max(1, MAX_CELLS // width)]
        aligns = [grid.aligns.get(column, "left") for column in range(width)]
        self.found.append({"table": {"header": rows[0][1], "aligns": aligns, "rows": [row for row, _head in rows]}})

    def _table_start(self, tag: str, given: dict[str, str]) -> bool:
        """A tag inside a table that is read as one. False for one that is read as anywhere else."""
        grid = self.grid
        assert grid is not None
        if tag == "tr":
            self._end_cell()
            self._end()  # a caption
            del self.stack[grid.depth + 1 :]
            grid.row()
        elif tag in ("td", "th"):
            self._end_cell()
            self._end()
            del self.stack[grid.depth + 1 :]
            if not grid.rows:
                grid.row()
            grid.skip()
            grid.heads[-1] = grid.heads[-1] and tag == "th"
            spans = [int(value) if value.isascii() and value.isdigit() and len(value) < 6 else 1
                     for value in (given.get("colspan", "1"), given.get("rowspan", "1"))]
            above = self.stack[-1]
            look = dict(above.look)
            _style_formats(_css(given.get("style", "")), look)
            look.pop("highlight", None)
            look.pop("bold", None) if tag == "th" else None  # the header row says it
            self.stack.append(_Element(tag, look, self._align(given, "left"), False))
            grid.cell = max(1, min(spans[0], MAX_COLUMNS)), max(1, spans[1]), self.stack[-1].align
            self.runs, self.block = [], {"type": "paragraph"}
        elif grid.cell is None:
            return False
        elif tag in ("p", "div", "li"):
            columns, rows, align = grid.cell
            grid.cell = columns, rows, self._align(given, align)
            if self.runs and any(text.strip() for text, _look, _pre in self.runs):
                self._add(" ", False)
        elif tag == "br":
            self._add(" ", False)
        else:
            return False
        return True

    # -- what the parser reports ----------------------------------------------------------------------------------

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.dropped:
            return
        if tag in _DROPPED:
            self.dropped = tag
            return
        given = {name: value or "" for name, value in reversed(attrs)}  # of two with one name the first counts
        if tag == "table":
            number, self.tables = self.tables, self.tables + 1
            if self.grid is None and number < len(self.data) and self.data[number]:
                self._close_open(tag)
                self._end()
                self.grid = _Grid(len(self.stack))
                self.stack.append(_Element(tag, dict(self.stack[-1].look), "left", False))
                return
        if self.grid is not None and self._table_start(tag, given):
            return
        if tag == "br":
            self._add("\n", True)
            return
        if tag == "hr":
            self._end()
            self.found.append({"type": "rule", "align": self._align(given, "left")})
            return
        if tag == "img":
            self._picture(given)
            return
        if tag == "input":
            if given.get("type", "").lower() == "checkbox":
                if self.runs is None:
                    self._begin()
                if self.block["type"] in ("bullet", "number") and not any(text.strip() for text, _look, _pre in self.runs or ()):
                    self.block.update(type="check", checked="checked" in given)
            return
        if tag in _VOID:
            return
        style = _css(given.get("style", ""))
        above = self.stack[-1]
        if tag in _BOXES:
            self._close_open(tag)
            above = self.stack[-1]
            self._end()
        elif tag in ("td", "th"):
            if self.cells:
                self._add("\t", True)
            self.cells += 1
        if len(self.stack) >= _DEEPEST:
            return
        look = dict(above.look)
        if tag in _HTML_FORMATS and not (tag == "code" and any(element.tag == "pre" for element in self.stack)):
            look[_HTML_FORMATS[tag]] = True
        if tag == "mark":
            look["highlight"] = _MARK
        if tag == "a" and safe_link(given.get("href", "")):
            look["link"] = safe_link(given["href"])
        if tag == "font":
            style = {"color": given.get("color", ""), "font-family": given.get("face", ""), **style}
        _style_formats(style, look)
        if tag in _BOXES and "highlight" in look and look.get("highlight") != above.look.get("highlight"):
            del look["highlight"]  # the background of a box is not that of its text
            if "highlight" in above.look:
                look["highlight"] = above.look["highlight"]
        space = style.get("white-space", "").lower()
        pre = tag == "pre" or (space.startswith(("pre", "break-spaces")) and space != "pre-line" if space else above.pre)
        self.stack.append(_Element(tag, look, "center" if tag == "center" else self._align(given, above.align), pre))
        if tag in ("ul", "ol", "menu"):
            self.lists.append("ol" if tag == "ol" else "ul")
        elif tag == "tr":
            self.cells = 0
        elif tag in ("p", "li", "blockquote", "pre", *_HEADINGS) and not (tag in ("p", *_HEADINGS) and self._begun_item()):
            if tag != "blockquote":
                self._begin()
        if tag == "code" and self.runs is not None and self.block["type"] == "code":
            name = next((part[9:] for part in [given.get("class", "")] if part.startswith("language-")), "")
            self.block["language"] = name or self.block["language"]

    def _begun_item(self) -> bool:
        """Whether a list item has begun and holds nothing yet: its first paragraph is the item itself."""
        item = self.stack[-2].item if len(self.stack) > 1 and self.stack[-2].tag == "li" else None
        if item is not None and self.found and self.found[-1] is item and not any(text.strip(" \t\n\f") or pre for text, _look, pre in item["pieces"]):
            self.found.pop()
            self.block, self.runs = item, item.pop("pieces")
            return True
        return False

    def _close_open(self, tag: str) -> None:
        """Close what the new element cannot be in: a paragraph, or the item before a list item."""
        for place in reversed(range(1, len(self.stack))):
            open_tag = self.stack[place].tag
            if open_tag == "p" or (tag == "li" and open_tag == "li") or (tag in _HEADINGS and open_tag in _HEADINGS):
                self._pop_to(place)
                return
            if open_tag in _BOXES:
                return

    def _pop_to(self, place: int) -> None:
        for element in self.stack[place:]:
            if element.tag in ("ul", "ol", "menu"):
                self.lists.pop()
        if any(element.tag in _BOXES for element in self.stack[place:]):
            self._end()
        del self.stack[place:]

    @staticmethod
    def _align(given: dict[str, str], above: str) -> str:
        wanted = (_css(given.get("style", "")).get("text-align") or given.get("align", "")).lower()
        wanted = {"start": "left", "end": "right", "justify": "left"}.get(wanted, wanted)
        return wanted if wanted in ALIGNS else above

    def _picture(self, given: dict[str, str]) -> None:
        align = self.stack[-1].align
        if self.runs is not None and not any(text.strip() for text, _look, _pre in self.runs) and self.block["type"] == "paragraph":
            self.runs = None  # the paragraph around the picture
        else:
            self._end()
        wide = given.get("width", "").strip().removesuffix("px")
        width = int(wide) if wide.isascii() and wide.isdigit() and len(wide) < 6 else 0
        self.found.append({**_image(given.get("src", ""), given.get("alt", ""), width), "align": align})

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)  # a browser does not read the slash of <b/>

    def handle_endtag(self, tag: str) -> None:
        if self.dropped:
            self.dropped = "" if tag == self.dropped else self.dropped
            return
        if self.grid is not None:
            if tag == "table":
                depth = self.grid.depth
                self._end_table()
                del self.stack[depth:]
                return
            if tag in ("td", "th", "tr"):
                self._end_cell()
                return
            if self.grid.cell is not None and tag in ("p", "div", "li", "br"):
                return
        if tag == "br":
            self._add("\n", True)
            return
        for place in reversed(range(1, len(self.stack))):
            open_tag = self.stack[place].tag
            if open_tag == tag:
                self._pop_to(place)
                return
            if tag not in _BOXES and open_tag in _BOXES:  # </b> does not end the paragraph around it
                return

    def handle_data(self, data: str) -> None:
        if self.dropped:
            return
        pre = self.stack[-1].pre
        if self.runs is None and not data.strip(" \t\n\f"):
            return  # between two blocks
        if self.runs == [] and self.block["type"] == "code":
            data = data.removeprefix("\n") if self.stack[-1].tag == "pre" else data
        self._add(data, pre)

    def error(self, message: str) -> None:  # some versions of the parser look for it
        raise ValueError(message)


def from_html(text: str) -> list[Block]:
    """The document of a page or a piece of HTML. It never fails: what it does not know is read as text."""
    if not isinstance(text, str):
        raise ValueError(f"text must be a string, not {text!r:.80}")
    text = clean_text(text)
    layouts = _Layouts()
    layouts.feed(text)
    layouts.close()
    reader = _HtmlReader(layouts.finish())
    reader.feed(text)
    reader.close()
    if reader.grid is not None:  # the page ends inside a table
        reader._end_table()
    reader._end()
    return clean(reader.finished(block) for block in reader.found)


__all__ = [
    "ALIGNS", "FLAGS", "FORMATS", "LISTS", "MAX_CELLS", "MAX_COLUMNS", "MAX_LEVEL", "OBJECTS", "TYPES", "blocks", "check_format", "clean", "clean_text", "css_colour",
    "from_html", "from_markdown", "join_runs", "next_counts", "numbers", "plain_text", "safe_link", "safe_picture", "table_runs", "to_html", "to_markdown",
]
