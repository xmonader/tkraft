"""MarkdownView: shows Markdown in a read-only Text. Standard library only, no network.

    view = MarkdownView(parent, base_dir=".")
    view.set_markdown("# Title\n\nSome **bold**, *italic* and `code`.\n\n- one\n- two\n\n[Docs](https://docs.python.org)")

Supported: headings (# to ######), paragraphs, **bold**, *italic*, ***both***, `code`, fenced code blocks,
bullet and numbered lists (nested by indent), block quotes, horizontal rules, tables (``| a | b |`` with
a line of dashes under the header; ``:--``, ``:-:`` and ``--:`` align a column), [links](url) and
![images](path). A table that is too wide for the view wraps the text in its cells. A link on ``http``, ``https`` or ``mailto`` opens in the browser (or goes to ``on_link(url)``
when you set it); any other scheme does nothing. An image is read from a file below ``base_dir``: a
web address or a path that leaves that folder shows its alt text instead, and nothing is downloaded.
Colours and sizes follow the project's theme and display scale.
"""

from __future__ import annotations

import os
import re
import tkinter as tk
import webbrowser
from collections.abc import Callable
from tkinter import font as tkfont
from typing import Any

from . import look as look

OPENABLE = ("http", "https", "mailto")
HEADING_SCALE = {1: 1.8, 2: 1.5, 3: 1.3, 4: 1.15, 5: 1.05, 6: 1.0}
INLINE = re.compile(
    r"\\(?P<esc>[\\`*_{}\[\]()#+\-.!>])"
    r"|!\[(?P<alt>[^\]]*)\]\((?P<src>[^)\s]+)\)"
    r"|\[(?P<text>[^\]]+)\]\((?P<url>[^)\s]+)\)"
    r"|(?P<tick>`+)(?!`)(?P<code>.*?[^`])(?P=tick)(?!`)"
    r"|(?P<bi>\*\*\*|___)(?P<bitext>.+?)(?P=bi)"
    r"|(?P<b>\*\*|__)(?P<btext>.+?)(?P=b)(?![*_])"
    r"|(?<![\w*])(?P<i>[*_])(?P<itext>[^*_\s][^*_]*?)(?P=i)(?![\w*])"
)
BLOCK_START = re.compile(r"^(#{1,6}\s|>|\s*[-*+]\s|\s*\d+[.)]\s|```|(-{3,}|\*{3,}|_{3,})\s*$)")

TABLE_LINE = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")

Piece = tuple[str, tuple[str, ...]]  # a word, or the space between two, and its tags


def table_cells(line: str) -> list[str]:
    """The cells of one line of a table; ``\\|`` is a bar inside a cell."""
    inner = line.strip().removeprefix("|")
    if inner.endswith("|") and not inner.endswith("\\|"):
        inner = inner[:-1]
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", inner)]


def _table_at(lines: list[str], index: int) -> tuple[list[str], list[str], list[list[str]]] | None:
    """Header, alignments and rows of the table that starts at a line, or None when there is none."""
    if index + 1 >= len(lines) or "|" not in lines[index]:
        return None
    under = lines[index + 1].strip()
    header = table_cells(lines[index])
    if "|" not in under or not TABLE_LINE.match(under) or len(table_cells(under)) != len(header):
        return None
    aligns = ["center" if mark.startswith(":") and mark.endswith(":") else "right" if mark.endswith(":") else "left" for mark in table_cells(under)]
    rows = []
    for line in lines[index + 2:]:
        if not line.strip() or "|" not in line:
            break
        cells = table_cells(line)[: len(header)]
        rows.append(cells + [""] * (len(header) - len(cells)))
    return header, aligns, rows


def parse_blocks(text: str) -> list[tuple[str, Any]]:
    """Block structure of ``text`` as (kind, data) pairs: heading, paragraph, bullet, number, quote, code,
    rule and table (its header, alignments and rows)."""
    blocks: list[tuple[str, Any]] = []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    index = 0
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            blocks.append(("paragraph", " ".join(part.strip() for part in paragraph)))
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if stripped.startswith("```") and "`" not in stripped.lstrip("`"):  # else it is code inside a line
            flush()
            language = stripped[3:].strip()
            code: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith("```"):
                code.append(lines[index])
                index += 1
            blocks.append(("code", ("\n".join(code), language)))
        elif not stripped:
            flush()
        elif table := _table_at(lines, index):
            flush()
            blocks.append(("table", table))
            index += 1 + len(table[2])
        elif match := re.match(r"^(#{1,6})\s+(.*?)(?:\s+#+)?\s*$", stripped):
            flush()
            blocks.append(("heading", (len(match.group(1)), match.group(2))))
        elif re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            flush()
            blocks.append(("rule", None))
        elif stripped.startswith(">"):
            flush()
            blocks.append(("quote", stripped.lstrip(">").strip()))
        elif match := re.match(r"^(\s*)[-*+]\s+(.*)$", line):
            flush()
            blocks.append(("bullet", (len(match.group(1).replace("\t", "    ")) // 2, match.group(2))))
        elif match := re.match(r"^(\s*)(\d+)[.)]\s+(.*)$", line):
            flush()
            blocks.append(("number", (len(match.group(1).replace("\t", "    ")) // 2, match.group(2), match.group(3))))
        else:
            paragraph.append(line)
        index += 1
    flush()
    return blocks


def parse_inline(text: str) -> list[tuple[str, tuple[str, ...], str]]:
    """Spans of one line as (kind, styles, text) with kind text, code, link or image; ``text`` of a link is
    its label and of an image its alt text, and the target is the last style entry prefixed ``=``."""
    spans: list[tuple[str, tuple[str, ...], str]] = []

    def walk(chunk: str, styles: tuple[str, ...]) -> None:
        position = 0
        for match in INLINE.finditer(chunk):
            if match.start() > position:
                spans.append(("text", styles, chunk[position:match.start()]))
            position = match.end()
            if match.group("esc") is not None:
                spans.append(("text", styles, match.group("esc")))
            elif match.group("src") is not None:
                spans.append(("image", (*styles, f"={match.group('src')}"), match.group("alt")))
            elif match.group("url") is not None:
                spans.append(("link", (*styles, f"={match.group('url')}"), match.group("text")))
            elif match.group("code") is not None:
                spans.append(("code", styles, match.group("code")))
            elif match.group("bitext") is not None:
                walk(match.group("bitext"), (*styles, "bold", "italic"))
            elif match.group("btext") is not None:
                walk(match.group("btext"), (*styles, "bold"))
            else:
                walk(match.group("itext"), (*styles, "italic"))
        if position < len(chunk):
            spans.append(("text", styles, chunk[position:]))

    walk(text, ())
    return spans


class MarkdownView(tk.Text):
    def __init__(self, master: tk.Misc, text: str = "", base_dir: str = "", max_image_width: int = 480,
                 on_link: Callable[[str], None] | None = None, **options: Any) -> None:
        options.setdefault("wrap", "word")
        options.setdefault("borderwidth", 0)
        options.setdefault("highlightthickness", 0)
        options.setdefault("padx", look.px(master, 16))  # design pixels, scaled by the display scale
        options.setdefault("pady", look.px(master, 12))
        options.setdefault("cursor", "arrow")
        options.setdefault("takefocus", 1)
        self._yscroll = options.pop("yscrollcommand", None)
        super().__init__(master, **options)
        self._bars: list[tk.Frame] = []  # the lines at the left of the quotes
        self._quotes: list[tuple[str, str]] = []
        self._bar_job: str | None = None
        self._has_table = False
        self._drawn_width = 0
        self._rule = tk.PhotoImage(master=self)  # one line for every rule: the lowest line of text Tk makes is 3 pixels high
        tk.Text.configure(self, yscrollcommand=self._viewed)
        self.bind("<Configure>", self._resized, add="+")
        self.base_dir, self.max_image_width, self.on_link = base_dir, max_image_width, on_link
        self.text = text
        self.links: dict[str, str] = {}
        self._images: list[Any] = []
        self.opened: list[str] = []  # every address handed to the browser or on_link, newest last
        self._override: dict[str, str] | None = None
        # Once on the shared tag: a binding per link would leave its Tcl commands behind at every render.
        self.tag_bind("link", "<Button-1>", self._clicked)
        self.tag_bind("link", "<Enter>", lambda _event: self.configure(cursor="hand2"))
        self.tag_bind("link", "<Leave>", lambda _event: self.configure(cursor="arrow"))
        look.follow(self, self._restyle)
        self._restyle()
        self._render()

    @property
    def value(self) -> str:
        return self.text

    @value.setter
    def value(self, text: str) -> None:
        self.set_markdown(text)

    def use_design_size(self) -> None:
        """Draw text at the size the stored box assumes (the IDE's designer calls this on a HiDPI display)."""
        self.design_size = True
        self._restyle()

    def configure(self, cnf: Any = None, **options: Any) -> Any:  # type: ignore[override]
        if isinstance(cnf, dict):
            options, cnf = {**cnf, **options}, None
        if "yscrollcommand" in options:  # the view calls it itself, after it has moved the bars of the quotes
            self._yscroll = options.pop("yscrollcommand")
            if self._yscroll:
                self._yscroll(*map(str, self.yview()))
            if not options:
                return None
        return super().configure(cnf, **options)

    config = configure  # type: ignore[assignment]

    def _viewed(self, first: str, last: str) -> None:
        self._place_bars()
        if callable(self._yscroll):
            self._yscroll(first, last)
        elif self._yscroll:
            self.tk.call(self._yscroll, first, last)

    def _place_bars_later(self) -> None:
        if self._bars and self._bar_job is None:
            self._bar_job = look.later(self, self._place_bars)

    def _place_bars(self) -> None:
        """Put a bar beside the part of each quote that is in view."""
        self._bar_job = None
        height, above = self.winfo_height(), int(str(self.cget("pady")))  # a child is placed inside the padding
        for bar, (start, end) in zip(self._bars, self._quotes, strict=True):
            if self.compare(end, "<", "@0,0") or self.compare(start, ">", f"@0,{height}"):
                bar.place_forget()
                continue
            first, last = self.dlineinfo(start), self.dlineinfo(end)
            top = first[1] if first else 0
            bottom = last[1] + last[3] if last else height
            bar.place(x=0, y=top - above, width=look.px(self, 3), height=max(1, bottom - top))

    def _resized(self, event: tk.Event) -> None:
        if event.width != self._drawn_width:
            self._drawn_width = event.width
            self._draw_rule()
            if self._has_table:
                look.later(self, self._render_in_place)
                return
        self._place_bars_later()

    def _draw_rule(self) -> None:
        width = max(1, self.winfo_width() - 2 * int(str(self.cget("padx"))))
        high = look.px(self, 1)
        self._rule.configure(width=width, height=high)
        self._rule.put(look.colours(self, self._override)["border"], to=(0, 0, width, high))

    def _insert_rule(self) -> None:
        self.image_create("end", image=self._rule)
        self.insert("end", "\n")
        self.tag_add("rule", "end-3c", "end-1c")

    # -- showing ---------------------------------------------------------------------------

    def set_markdown(self, text: str) -> None:
        self.text = str(text)
        self._render()

    def apply_palette(self, palette: dict[str, str] | None) -> None:
        """Colours the designer chose for the preview; a running program gets them from its theme."""
        self._override = palette
        self._restyle()

    def _restyle(self) -> None:
        colours = look.colours(self, self._override)
        px = lambda value: look.px(self, value)  # noqa: E731
        self._fonts = {
            "plain": look.font(self), "bold": look.font(self, weight="bold"), "italic": look.font(self, slant="italic"),
            "bolditalic": look.font(self, weight="bold", slant="italic"), "code": look.font(self, "TkFixedFont"),
        }
        back = look.behind(self) if look.theme_of(self) is not None and not self._override else colours["window"]
        self.configure(background=back, foreground=colours["text"], selectbackground=colours["accent"], inactiveselectbackground=colours["accent"], selectforeground=colours["accent_text"], insertwidth=0, font=self._fonts["plain"])
        self.tag_configure("paragraph", spacing2=px(4))
        self.tag_configure("item", spacing1=px(3), spacing2=px(4), spacing3=px(3))
        self.tag_configure("quote", foreground=colours["text_muted"], lmargin1=px(18), lmargin2=px(18), spacing1=px(3), spacing2=px(4), spacing3=px(3))
        for name in ("bold", "italic", "bolditalic"):
            self.tag_configure(name, font=self._fonts[name])
        self.tag_configure("code", font=self._fonts["code"], background=colours["surface_alt"])
        self.tag_configure("cellcode", font=self._fonts["code"])
        self.tag_configure("codeblock", font=self._fonts["code"], background=colours["surface_alt"], lmargin1=px(14), lmargin2=px(14), rmargin=px(14),
                           lmargincolor=colours["surface_alt"], rmargincolor=colours["surface_alt"], spacing1=px(1), spacing3=px(1))
        self.tag_configure("codefirst", spacing1=px(12))
        self.tag_configure("codelast", spacing3=px(12))
        self.tag_configure("link", foreground=colours["accent"], underline=True)
        thin = look.font(self, factor=0.01)
        self.tag_configure("gap", font=thin, spacing1=px(9))  # lines of their own: the shade of inline code fills the spacing of its line
        self.tag_configure("rule", font=thin, wrap="none", spacing1=0, spacing3=0)
        self.tag_configure("cells", wrap="none", spacing1=px(2), spacing3=px(2))
        self.tag_configure("cellsfirst", spacing1=px(8))
        self.tag_configure("cellslast", spacing3=px(8))
        self.tag_configure("header", background=colours["surface_alt"])
        for level, factor in HEADING_SCALE.items():
            self._fonts[f"h{level}"] = look.font(self, factor=factor, weight="bold")
            self.tag_configure(f"h{level}", font=self._fonts[f"h{level}"], spacing1=px(16 if level < 3 else 10), spacing3=px(8))
        self.tag_configure("top", spacing1=0)
        self.tag_raise("sel")  # or the background of code hides the selection
        self._draw_rule()
        for bar in self._bars:
            bar.configure(background=colours["border"])
        if getattr(self, "_rendered", False):
            self._render_in_place()

    def _render_in_place(self) -> None:
        top = self.index("@0,0")
        self._render()
        self.yview(top)

    def _render(self) -> None:
        self._rendered = True
        self.configure(state="normal")
        self.delete("1.0", "end")
        for tag in list(self.links):
            self.tag_delete(tag)
        self.links.clear()
        self._images.clear()
        for bar in self._bars:
            bar.destroy()
        self._bars, self._quotes, self._has_table = [], [], False
        blocks, lists = parse_blocks(self.text), {"bullet", "number"}
        for number, (kind, data) in enumerate(blocks):
            follower = blocks[number + 1][0] if number + 1 < len(blocks) else ""
            if kind == "heading":
                self._line(data[1], (f"h{data[0]}", *(() if number else ("top",))))
            elif kind == "paragraph":
                self._line(data, ("paragraph",))
            elif kind in lists:
                marker = "\u2022 " if kind == "bullet" else f"{data[1]}. "
                tags = ("item", self._list_tag(data[0], marker))
                self.insert("end", marker, tags)
                self._line(data[-1], tags)
            elif kind == "quote":
                self._quote_line(data, starts=not number or blocks[number - 1][0] != "quote")
            elif kind == "code":
                lines = (data[0] or " ").split("\n")
                for row, line in enumerate(lines):
                    self.insert("end", line + "\n", ("codeblock", *(("codefirst",) if not row else ()), *(("codelast",) if row == len(lines) - 1 else ())))
            elif kind == "rule":
                self._insert_rule()
            elif kind == "table":
                self._table(*data)
            joined = kind == "heading" or (kind in lists and follower in lists) or kind == follower == "quote"
            if follower and not joined:
                self.insert("end", "\n", ("gap",))
        if blocks and blocks[-1][0] != "code":  # the shade of a code block needs its last line end
            self.delete("end-2c", "end-1c")
        self.configure(state="disabled")
        self._place_bars_later()

    def _line(self, text: str, tags: tuple[str, ...]) -> None:
        self._inline(text, tags)
        self.insert("end", "\n", () if text else tags)

    def _list_tag(self, depth: int, marker: str) -> str:
        """The tag that puts the text of a list item at the same place whatever the width of its marker."""
        wide = self._fonts["plain"].measure(marker)
        indent = look.px(self, 24 + 22 * depth)
        tag = f"list{depth}-{wide}"
        self.tag_configure(tag, lmargin1=max(0, indent - wide), lmargin2=indent)
        return tag

    def _quote_line(self, text: str, starts: bool) -> None:
        begin = self.index("end-1c")
        self._line(text, ("quote",))
        if starts:
            self._quotes.append((begin, begin))
            self._bars.append(tk.Frame(self, borderwidth=0, background=look.colours(self, self._override)["border"]))
            self._bars[-1].bind("<Button-1>", lambda _event: self.focus_set())
        self._quotes[-1] = (self._quotes[-1][0], self.index("end-2c"))

    # -- tables ----------------------------------------------------------------------------

    def _table(self, header: list[str], aligns: list[str], rows: list[list[str]]) -> None:
        self._has_table = True
        edge, gap = look.px(self, 12), look.px(self, 24)
        table = [[self._pieces(cell, ("bold",) if not number else ()) for cell in row] for number, row in enumerate((header, *rows))]
        room = self.winfo_width() - 2 * int(str(self.cget("padx"))) - 2 * edge - gap * (len(header) - 1)
        widths = self._column_widths(table, room if self.winfo_width() > 1 else 10_000)
        stops: list[Any] = []
        left = edge
        for wide, align in zip(widths, aligns, strict=True):
            stops += [left + {"left": 0, "center": wide // 2, "right": wide}[align], align]
            left += wide + gap
        tag = "table" + "-".join(map(str, stops))
        self.tag_configure(tag, tabs=tuple(stops))
        for number, row in enumerate(table):
            cells = [self._wrapped(pieces, wide) for pieces, wide in zip(row, widths, strict=True)]
            high = max(len(lines) for lines in cells)
            for line in range(high):
                base = ("cells", tag, *(("header",) if not number else ()), *(("cellsfirst",) if not line else ()), *(("cellslast",) if line == high - 1 else ()))
                for lines in cells:
                    self.insert("end", "\t", base)
                    for word, tags in lines[line] if line < len(lines) else ():
                        self.insert("end", word, (*base, *tags))
                self.insert("end", "\n", base)
            self._insert_rule()

    def _pieces(self, text: str, base: tuple[str, ...]) -> list[Piece]:
        """The words of a cell with their tags. An image shows its alt text: a cell holds text only."""
        pieces: list[Piece] = []
        for content, tags in self._spans(text, base):
            tags = tuple("cellcode" if tag == "code" else tag for tag in tags)  # the shade would fill the height of the row
            pieces += [(word, tags) for word in re.findall(r"\s+|\S+", content)]
        return pieces

    def _measure(self, piece: Piece) -> int:
        word, tags = piece
        name = "code" if "cellcode" in tags else next((name for name in ("bolditalic", "bold", "italic") if name in tags), "plain")
        font: tkfont.Font = self._fonts[name]
        return font.measure(word)

    def _column_widths(self, table: list[list[list[Piece]]], room: int) -> list[int]:
        """The natural widths, or when they do not fit narrower ones: a column keeps at least its longest word."""
        columns = list(zip(*table, strict=True))
        natural = [max(sum(map(self._measure, cell)) for cell in column) for column in columns]
        if sum(natural) <= room:
            return natural
        least = [max((self._measure(piece) for cell in column for piece in cell), default=0) for column in columns]
        spare, wanted = max(0, room - sum(least)), sum(natural) - sum(least)
        return [low + (spare * (full - low) // wanted if wanted else 0) for low, full in zip(least, natural, strict=True)]

    def _wrapped(self, pieces: list[Piece], width: int) -> list[list[Piece]]:
        lines: list[list[Piece]] = [[]]
        used = 0
        for piece in pieces:
            wide = self._measure(piece)
            if used and used + wide > width and not piece[0].isspace():
                lines.append([])
                used = 0
            if used or not piece[0].isspace():
                lines[-1].append(piece)
                used += wide
        for line in lines:
            while line and line[-1][0].isspace():
                line.pop()  # it would push right-aligned text away from the edge
        return lines

    def _spans(self, text: str, base: tuple[str, ...], image: Callable[[str, str, tuple[str, ...]], None] | None = None) -> list[tuple[str, tuple[str, ...]]]:
        """The texts of a line with their tags; a link gets a tag of its own. ``image`` shows a picture at once."""
        found: list[tuple[str, tuple[str, ...]]] = []
        for kind, styles, content in parse_inline(text):
            tags = list(base)
            names = [name for name in styles if not name.startswith("=")]
            target = next((name[1:] for name in styles if name.startswith("=")), "")
            if "bold" in names and "italic" in names:
                tags.append("bolditalic")
            else:
                tags.extend(name for name in names if name in {"bold", "italic"})
            if kind == "code":
                tags.append("cellcode" if base and base[0] in self._fonts else "code")  # no shade in a heading, which has space above it
            elif kind == "link":
                tag = f"link{len(self.links)}"
                self.links[tag] = target
                tags += ["link", tag]
            elif kind == "image" and image is not None:
                self._insert(found)
                found = []
                image(target, content, tuple(tags))
                continue
            found.append((content, tuple(tags)))
        return found

    def _insert(self, spans: list[tuple[str, tuple[str, ...]]]) -> None:
        for content, tags in spans:
            self.insert("end", content, tags)

    def _inline(self, text: str, base: tuple[str, ...]) -> None:
        self._insert(self._spans(text, base, self._image))

    def _image(self, source: str, alt: str, tags: tuple[str, ...]) -> None:
        path, problem = self._local_path(source)
        picture = None
        if path:
            from . import imaging as imaging
            try:
                opened = imaging.open_picture(self, path)
                width = min(opened.width, look.px(self, self.max_image_width))
                height = max(1, round(opened.height * width / opened.width))
                picture = opened.render("stretch", width, height, 1.0)
            except imaging.ImagingError as error:
                problem = imaging.describe_failure(error)
        if picture is None:
            self.insert("end", f"[image: {alt or source}{' - ' + problem if problem else ''}]", tags)
            return
        self._images.append(picture)
        self.image_create("end", image=picture, padx=look.px(self, 2), pady=look.px(self, 2))

    def _local_path(self, source: str) -> tuple[str, str]:
        """(absolute path, "") of an image file below ``base_dir``, else ("", the reason it is not shown)."""
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", source) and not re.match(r"^[a-zA-Z]:[\\/]", source):
            return "", "web images are not loaded"
        if "\x00" in source:
            return "", "file not found"
        root = os.path.realpath(self.base_dir or ".")
        full = os.path.realpath(os.path.join(root, source))
        if os.path.commonpath([root, full]) != root:
            return "", "outside the project folder"
        if not os.path.isfile(full):
            return "", "file not found"
        return full, ""

    def _clicked(self, event: tk.Event) -> None:
        for tag in self.tag_names(f"@{event.x},{event.y}"):
            if tag in self.links:
                self._follow(tag)
                return

    def _follow(self, tag: str) -> None:
        url = self.links.get(tag, "")
        scheme = url.split(":", 1)[0].lower() if ":" in url else ""
        in_app = scheme == "" and not url.startswith("//")  # "#section", "other.md": only a handler can follow these
        if scheme not in OPENABLE and not (in_app and self.on_link is not None):  # javascript:, file:, data: and the rest go nowhere
            return
        self.opened.append(url)
        if self.on_link is not None:
            self.on_link(url)
        else:
            webbrowser.open(url)
