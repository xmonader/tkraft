"""MarkdownView: shows Markdown in a read-only Text. Standard library only, no network.

    view = MarkdownView(parent, base_dir=".")
    view.set_markdown("# Title\n\nSome **bold**, *italic* and `code`.\n\n- one\n- two\n\n[Docs](https://docs.python.org)")

Supported: headings (# to ######), paragraphs, **bold**, *italic*, ***both***, `code`, fenced code blocks,
bullet and numbered lists (nested by indent), block quotes, horizontal rules, [links](url) and
![images](path). A link on ``http``, ``https`` or ``mailto`` opens in the browser (or goes to ``on_link(url)``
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


def parse_blocks(text: str) -> list[tuple[str, Any]]:
    """Block structure of ``text`` as (kind, data) pairs: heading, paragraph, bullet, number, quote, code, rule."""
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
        options.setdefault("padx", 12)
        options.setdefault("pady", 8)
        options.setdefault("cursor", "arrow")
        options.setdefault("takefocus", 1)
        super().__init__(master, **options)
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
        fixed_name = "TkFixedFont"
        self._fonts = {
            "plain": look.font(self), "bold": look.font(self, weight="bold"), "italic": look.font(self, slant="italic"),
            "bolditalic": look.font(self, weight="bold", slant="italic"), "code": look.font(self, fixed_name),
        }
        self.configure(background=colours["window"], foreground=colours["text"], selectbackground=colours["accent"], selectforeground=colours["accent_text"], insertwidth=0, font=self._fonts["plain"])
        self.tag_configure("bold", font=self._fonts["bold"])
        self.tag_configure("italic", font=self._fonts["italic"])
        self.tag_configure("bolditalic", font=self._fonts["bolditalic"])
        self.tag_configure("code", font=self._fonts["code"], background=colours["surface_alt"])
        self.tag_configure("codeblock", font=self._fonts["code"], background=colours["surface_alt"], lmargin1=look.px(self, 12), lmargin2=look.px(self, 12),
                           spacing1=0, spacing3=0)
        self.tag_configure("quote", foreground=colours["text_muted"], lmargin1=look.px(self, 20), lmargin2=look.px(self, 20), font=self._fonts["italic"])
        self.tag_configure("link", foreground=colours["accent"], underline=True)
        self.tag_configure("rule", font=self._fonts["plain"], foreground=colours["border"])
        for level, factor in HEADING_SCALE.items():
            self._fonts[f"h{level}"] = look.font(self, factor=factor, weight="bold")
            self.tag_configure(f"h{level}", font=self._fonts[f"h{level}"], spacing1=look.px(self, 10), spacing3=look.px(self, 4))
        self.tag_raise("sel")  # or the background of code hides the selection
        if getattr(self, "_rendered", False):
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
        first = True
        for kind, data in parse_blocks(self.text):
            if not first:
                self.insert("end", "\n")
            first = False
            if kind == "heading":
                self._inline(data[1], (f"h{data[0]}",))
            elif kind == "paragraph":
                self._inline(data, ())
            elif kind in {"bullet", "number"}:
                depth = data[0]
                marker = "\u2022 " if kind == "bullet" else f"{data[1]}. "
                indent = look.px(self, 18 + 18 * depth)
                tag = f"list{depth}"
                self.tag_configure(tag, lmargin1=indent - look.px(self, 14), lmargin2=indent)
                self.insert("end", marker, (tag,))
                self._inline(data[-1], (tag,))
            elif kind == "quote":
                self._inline(data, ("quote",))
            elif kind == "code":
                self.insert("end", data[0] or " ", ("codeblock",))
            elif kind == "rule":
                self.insert("end", "\u2500" * 40, ("rule",))
        self.configure(state="disabled")

    def _inline(self, text: str, base: tuple[str, ...]) -> None:
        for kind, styles, content in parse_inline(text):
            tags = list(base)
            names = [name for name in styles if not name.startswith("=")]
            target = next((name[1:] for name in styles if name.startswith("=")), "")
            if "bold" in names and "italic" in names:
                tags.append("bolditalic")
            else:
                tags.extend(name for name in names if name in {"bold", "italic"})
            if kind == "code":
                tags.append("code")
            elif kind == "link":
                tag = f"link{len(self.links)}"
                self.links[tag] = target
                tags += ["link", tag]
            elif kind == "image":
                self._image(target, content, tuple(tags))
                continue
            self.insert("end", content, tuple(tags))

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
        self.image_create("end", image=picture, padx=2, pady=2)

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
