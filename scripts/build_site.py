"""Build the website from ``site/`` into a folder: every page gets the same header, menu and search.

    python scripts/build_site.py build/site     # then open build/site/index.html, or: make site
    python scripts/build_site.py OUT https://github.com/someone/tkraft   # the address behind __REPOSITORY__

``site/pages`` holds what is particular to a page, as HTML. ``{{shot NAME | TEXT}}`` stands for the light and the dark
picture ``shots/NAME-light.webp`` and ``-dark.webp`` (or the one picture ``shots/NAME.webp``). ``{{code}}`` and ``{{/code}}`` on
lines of their own surround a sample of Python. The lists called "Reference"
at the end of the component pages are the one place where a component is named: the list of all components and the search
are made from them. Each of those components has a page of its own, made from the source (``api``) and the texts in
``site/reference``. Standard library only.
"""

from __future__ import annotations

import functools
import html
import io
import json
import keyword
import re
import shutil
import sys
import tokenize
from pathlib import Path

import api

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
GROUPS = {  # the menu: a heading, then the pages below it with their titles
    "Data": {"grid": "Data grid", "sheet": "Spreadsheet", "lists": "Trees and lists", "charts": "Charts", "calendar": "Calendar and Gantt", "data": "Databases and binding"},
    "Input": {"buttons": "Buttons", "fields": "Text fields", "selection": "Selection", "pickers": "Pickers"},
    "Text and pictures": {"writing": "Rich text and Markdown", "editors": "Code editor", "printing": "Printing and PDF", "pictures": "Pictures", "diagrams": "Diagrams"},
    "Windows": {"navigation": "Navigation and ribbon", "docking": "Docking and tabs", "windows": "Windows and pop-ups", "dialogs": "Dialogs", "layout": "Layout"},
    "Status": {"feedback": "Feedback", "indicators": "Indicators"},
    "Program": {"services": "Program services"},
}
COMPONENTS = {page: title for pages in GROUPS.values() for page, title in pages.items()}
OTHERS = {"index": "TKraft: modern components for Tkinter", "components": "Components", "guide": "Guide", "styles": "Styles", "examples": "Examples", "start": "Get started"}
MENU = ("components", "guide", "styles", "examples", "start")
ENTRY = re.compile(r"<li><code>(\w+\.\w+)</code> (.*?)</li>")
PART = re.compile(r'<section id="([\w-]+)">\s*<h2>(.*?)</h2>')
CODE = re.compile(r"\{\{code\}\}\n(.*?)\n\{\{/code\}\}", re.S)  # a sample of Python, coloured here and run by a test
SHOT = re.compile(r"\{\{shot ([\w-]+) \| (.*?)\}\}")


def size_of(picture: Path) -> tuple[int, int]:
    """The width and height in the head of a WebP file."""
    head = picture.read_bytes()[:30]
    if head[12:16] == b"VP8 ":
        return int.from_bytes(head[26:28], "little") & 0x3FFF, int.from_bytes(head[28:30], "little") & 0x3FFF
    if head[12:16] == b"VP8L":
        bits = int.from_bytes(head[21:25], "little")
        return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
    if head[12:16] == b"VP8X":
        return int.from_bytes(head[24:27], "little") + 1, int.from_bytes(head[27:30], "little") + 1
    raise ValueError(f"{picture} is not a WebP picture")


def image(name: str, text: str, kind: str = "", lazy: bool = True) -> str:
    width, height = size_of(SITE / "shots" / f"{name}.webp")
    return (f'<img{f" class={chr(34)}{kind}{chr(34)}" if kind else ""} src="shots/{name}.webp" width="{width}" height="{height}" '
            f'alt="{html.escape(html.unescape(text))}"{" loading=" + chr(34) + "lazy" + chr(34) if lazy else ""}>')


def shot(name: str, text: str, lazy: bool = True) -> str:
    """The picture in both appearances; the style sheet shows the one that fits the page."""
    if (SITE / "shots" / f"{name}-light.webp").is_file():
        return image(f"{name}-light", text, "light", lazy) + image(f"{name}-dark", f"{text}, dark" if text else "", "dark", lazy)
    return image(name, text, "", lazy)


def source(page: str) -> str:
    text = (SITE / "pages" / f"{page}.html").read_text(encoding="utf-8")
    return CODE.sub(lambda found: f'<pre tabindex="0"><code data-run>{coloured(found[1])}</code></pre>', text)


@functools.cache
def entries() -> dict[str, tuple[str, str]]:
    """Every component in the reference lists: its page and what it does."""
    found: dict[str, tuple[str, str]] = {}
    for page in COMPONENTS:
        for name, text in ENTRY.findall(source(page)):
            if name in found:
                raise ValueError(f"{name} is on the pages {found[name][0]} and {page}")
            found[name] = (page, text)
    return found


def side_menu(current: str, parts: list[tuple[str, str]], inside: tuple[str, str, list[tuple[str, str]]] | None = None) -> str:
    lines = ['<nav class="side" aria-label="Components">', f'<a href="components.html"{here(current, "components")}>All components</a>']
    for group, pages in GROUPS.items():
        lines += [f"<h2>{group}</h2>", "<ul>"]
        for page, title in pages.items():
            inner = "".join(f'<li><a href="#{key}">{text}</a></li>' for key, text in parts) if page == current else ""
            if inside and page == current:  # the page of one component, below the page it belongs to
                name, short, own = inside
                inner = f'<li><a href="{name}.html" aria-current="page">{short}</a><ul>' + "".join(f'<li><a href="#{key}">{text}</a></li>' for key, text in own) + "</ul></li>"
            lines.append(f'<li><a href="{page}.html"{"" if inside else here(current, page)}>{title}</a>{f"<ul>{inner}</ul>" if inner else ""}</li>')
        lines.append("</ul>")
    return "\n".join([*lines, "</nav>"])


def here(current: str, page: str) -> str:
    return ' aria-current="page"' if current == page else ""


def reference(match: re.Match[str]) -> str:
    name, text = match.groups()
    return f'<li id="{name}"><a href="{name}.html"><code>{name}</code></a> <span>{text}</span></li>'


def component_page(page: str) -> str:
    body = source(page)
    parts = PART.findall(body)
    order = list(COMPONENTS)
    at = order.index(page)
    beside = [(order[at - 1], "Previous") if at else None, (order[at + 1], "Next") if at + 1 < len(order) else None]
    turn = "".join(f'<a href="{key}.html"><small>{word}</small>{COMPONENTS[key]}</a>' if key else "<span></span>" for key, word in (item or ("", "") for item in beside))
    return (f'<div class="docs">\n{side_menu(page, parts)}\n<main id="main">\n<p class="trail"><a href="components.html">Components</a></p>\n'
            f'<h1>{COMPONENTS[page]}</h1>\n{ENTRY.sub(reference, body)}\n<nav class="turn" aria-label="Pages beside this one">{turn}</nav>\n</main>\n</div>')


def marked(text: str, own: str = "") -> str:
    """HTML for a text of the reference: `code`, [words](address), blank lines between paragraphs and lines that begin with *."""
    def inline(part: str) -> str:
        part = re.sub(r"``?([^`]+)``?", lambda code: f'<a href="{code[1]}.html"><code>{code[1]}</code></a>' if code[1] in entries() and code[1] != own else f"<code>{code[1]}</code>", html.escape(part, quote=False))
        return re.sub(r"\[([^\]]+)\]\(([\w.#/:-]+)\)", r'<a href="\2">\1</a>', part)
    blocks = []
    for block in re.split(r"\n\s*\n", text.strip()):
        rows = re.split(r"\n?^\* ", block, flags=re.M)
        if rows[0].strip():
            blocks.append(f"<p>{inline(' '.join(rows[0].split()))}</p>")
        if len(rows) > 1:
            blocks.append("<ul>" + "".join(f"<li>{inline(' '.join(row.split()))}</li>" for row in rows[1:]) + "</ul>")
    return "\n".join(blocks)


def coloured(code: str) -> str:
    """A sample of Python with its keywords, texts and comments marked."""
    lines, out, at = code.splitlines(keepends=True), [], (1, 0)

    def between(start: tuple[int, int], end: tuple[int, int]) -> str:
        if start[0] == end[0]:
            return lines[start[0] - 1][start[1]:end[1]] if start[0] <= len(lines) else ""
        return lines[start[0] - 1][start[1]:] + "".join(lines[start[0]:end[0] - 1]) + (lines[end[0] - 1][:end[1]] if end[0] <= len(lines) else "")

    for token in tokenize.generate_tokens(io.StringIO(code).readline):
        kind = tokenize.tok_name[token.type]
        mark = "b" if kind == "NAME" and keyword.iskeyword(token.string) else "s" if kind == "STRING" or kind.startswith("FSTRING") else "i" if kind == "COMMENT" else ""
        if mark:
            out += [html.escape(between(at, token.start), quote=False), f"<{mark}>{html.escape(between(token.start, token.end), quote=False)}</{mark}>"]
            at = token.end
    return "".join([*out, html.escape(between(at, (len(lines) + 1, 0)), quote=False)]).rstrip()


def rows_of(items: list[api.Item], prefix: str = "") -> str:
    """A list of names with their type, default and description."""
    rows = []
    for item in items:
        type_ = item.type if item.kind == "method" else f": {item.type}" if item.type else ""
        extra = f" = {item.default}" if item.default is not None else ""
        note = " <small>read only</small>" if item.kind == "property" and not item.settable else ""
        rows.append(f'<div><dt id="{prefix}{item.kind}-{item.name.strip("*<>")}"><code><strong>{html.escape(item.name)}</strong>{html.escape(type_ + extra)}</code>{note}</dt><dd>{marked(api.described(item))}</dd></div>')
    return '<dl class="api">\n' + "\n".join(rows) + "\n</dl>"


def live_note(names: list[str]) -> str:
    if not names:
        return ""
    listed = ", ".join(f"<code>{name}</code>" for name in names)
    return f"<p>You can change {listed} later, as an attribute (<code>widget.{names[0]} = ...</code>) or with <code>configure</code>.</p>\n"


KINDS = {"property": "Properties", "handler": "Handlers", "event": "Events", "method": "Methods"}
KIND_NOTES = {
    "handler": "Assign a function to the attribute; it is called with the arguments in the brackets.",
    "event": "Virtual events of Tk. Receive one with <code>widget.bind(name, function)</code>.",
}


def api_of(name: str, whole: api.Component, level: int = 2, prefix: str = "") -> tuple[str, list[tuple[str, str]]]:
    """The options and members of a component; what it has from a class it is made from is folded away."""
    out, parts, short = [], [], name.partition(".")[2]
    head = f"h{level}"

    def add(title: str, body: str) -> None:
        key = prefix + title.lower()
        parts.append((key, title))
        out.append(f'<section id="{key}">\n<{head}>{title}</{head}>\n{body}\n</section>')

    if whole.options:
        given = ["root"] if whole.is_class and issubclass_of_widget(name) else []
        given += [item.name for item in whole.options if item.default is None and not item.name.startswith("*")]
        given += ["..."] if any(item.default is not None for item in whole.options) else []
        add("Options" if whole.is_class else "Arguments", f'<p class="call"><code>{short}({", ".join(given)})</code></p>\n{live_note(whole.live)}{rows_of(whole.options, prefix)}')
    own = [item for item in whole.members if item.owner.partition(".")[2] == short]
    for kind, title in KINDS.items():
        if items := [item for item in own if item.kind == kind]:
            add(title, (f"<p>{KIND_NOTES[kind]}</p>\n" if kind in KIND_NOTES else "") + rows_of(items, prefix))
    owners = list(dict.fromkeys(item.owner for item in whole.members if item.owner.partition(".")[2] != short))
    if owners:
        folds = [f"<details><summary>From <code>{owner}</code>: {', '.join(html.escape(item.name) for item in whole.members if item.owner == owner)}</summary>\n{rows_of([item for item in whole.members if item.owner == owner], prefix)}\n</details>" for owner in owners]
        add("Inherited", "<p>These come from the classes it is made from.</p>\n" + "\n".join(folds))
    return "\n".join(out), parts


def issubclass_of_widget(name: str) -> bool:
    """Whether the first argument of a class is the widget it goes into."""
    module, _, short = name.partition(".")
    target = api.definition(module, short)
    for _place, node in api.family(target[0], target[1]) if target and isinstance(target[1], api.ast.ClassDef) else []:
        for line in node.body:
            if isinstance(line, api.ast.FunctionDef) and line.name == "__init__":
                return len(line.args.args) > 1 and line.args.args[1].arg in ("master", "parent", "owner", "root")
    return False


def reference_page(name: str, page: str, summary: str) -> str:
    """The page of one component: what it is for, a sample, and everything it has."""
    module, _, short = name.partition(".")
    whole, text = api.component(name), api.text_for(name)
    body, parts = api_of(name, whole)
    pieces = []
    for part in api.parts_of(name):
        inner, _ = api_of(part, api.component(part), 3, part.partition(".")[2].lower() + "-")
        key = part.partition(".")[2]
        about = marked(str(api.text_for(part).get("about", "")) or api.component(part).doc)
        parts.append((key, key))
        pieces.append(f'<section id="{key}">\n<h2>{key}</h2>\n{about}\n<details><summary>Options and members of <code>{key}</code></summary>\n{inner}\n</details>\n</section>')
    sample = f'<pre tabindex="0"><code data-run>{coloured(text["sample"].strip())}</code></pre>' if text.get("sample") else ""
    menu = side_menu(page, [], (name, short, parts))
    jump = "".join(f'<li><a href="#{key}">{title}</a></li>' for key, title in [("guide", "How to use it"), *parts])
    return (f'<div class="docs">\n{menu}\n<main id="main">\n<p class="trail"><a href="components.html">Components</a> / <a href="{page}.html">{COMPONENTS[page]}</a></p>\n'
            f'<h1>{short}</h1>\n<p>{summary[0].upper() + summary[1:]}.</p>\n<p class="from"><code>from tkraft.{module} import {short}</code> <a href="__REPOSITORY__/blob/HEAD/src/tkraft/{module}.py">Source</a></p>\n<ul class="jump" aria-label="On this page">{jump}</ul>\n'
            f'{sample}\n<section id="guide">\n<h2>How to use it</h2>\n{marked(text.get("guide", ""), name)}\n</section>\n{body}\n' + "\n".join(pieces) + "\n</main>\n</div>")


def components_page() -> str:
    """Cards that lead to the pages, then every name in one list that the search box filters."""
    names = entries()
    cards, lists = [], []
    for group, pages in GROUPS.items():
        cards.append(f'<h2>{group}</h2>\n<ul class="cards">')
        for page, title in pages.items():
            body = source(page)
            picture = SHOT.search(body)
            told = html.escape(", ".join(title for key, title in PART.findall(body) if key != "reference"))
            also = f"<small>{told}</small>" if told else ""
            face = f'<div class="shot">{shot(picture[1], "")}</div>' if picture else '<div class="shot none" aria-hidden="true">undo<br>settings<br>tasks</div>'
            cards.append(f'<li><a href="{page}.html">{face}<strong>{title}</strong>{also}</a></li>')
        cards.append("</ul>")
        for page, title in pages.items():
            rows = "\n".join(f'<li><a href="{name}.html"><code>{name}</code></a> <span>{text}</span></li>' for name, (where, text) in names.items() if where == page)
            lists.append(f'<section>\n<h3><a href="{page}.html">{title}</a></h3>\n<ul class="names">\n{rows}\n</ul>\n</section>')
    text = source("components").replace("{{cards}}", "\n".join(cards)).replace("{{names}}", "\n".join(lists)).replace("{{count}}", str(len(names)))
    return f'<div class="docs">\n{side_menu("components", [])}\n<main id="main">\n{text}\n</main>\n</div>'


def whole(page: str, body: str) -> str:
    """The page with its head, header and foot."""
    title = OTHERS["index"] if page == "index" else f"{COMPONENTS.get(page) or OTHERS.get(page) or page} · TKraft"
    first = re.search(r"<p[^>]*>(?!<a)(.*?)</p>", body, re.S)
    about = html.escape(html.unescape(re.sub(r"<[^>]+>", "", first[1] if first else title)))
    part = page if page in OTHERS else "components"
    menu = "\n".join(f'<a href="{key}.html"{here(part, key)}>{OTHERS[key]}</a>' for key in MENU)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{about}">
<meta name="color-scheme" content="light dark">
<link rel="icon" href="icon.svg" type="image/svg+xml">
<link rel="preload" href="recursive.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="style.css">
<script src="site.js"></script>
<script src="search.js" defer></script>
</head>
<body class="{'home' if page == 'index' else 'inner'}">
<a class="skip" href="#main">Skip to the content</a>
<header class="top">
<a class="name" href="index.html">TKraft</a>
<nav aria-label="Website">
{menu}
<a href="__REPOSITORY__">Source</a>
</nav>
<form class="search" role="search" action="components.html">
<input type="search" name="q" placeholder="Find a component" aria-label="Find a component" autocomplete="off" role="combobox" aria-expanded="false" aria-controls="found">
<ul id="found" role="listbox" aria-label="Components found" hidden></ul>
</form>
<button type="button" id="mode" hidden>Dark</button>
</header>
{body}
<footer><p>TKraft is free software under the <a href="__REPOSITORY__/blob/HEAD/LICENSE">MIT license</a>. The typeface is Recursive, under the <a href="recursive-license.txt">SIL Open Font License</a>.</p></footer>
</body>
</html>
"""


def pages() -> dict[str, str]:
    """Every page of the website by its file name."""
    made = {page: source(page) for page in OTHERS if page != "components"}
    made |= {"components": components_page()} | {page: component_page(page) for page in COMPONENTS}
    made |= {name: reference_page(name, page, text) for name, (page, text) in entries().items()}
    return {f"{page}.html": whole(page, SHOT.sub(lambda found: f'<div class="shot">{shot(found[1], found[2])}</div>', body)) for page, body in made.items()}


def search_data() -> str:
    found = [[name, html.unescape(re.sub(r"<[^>]+>", "", text)), f"{name}.html", COMPONENTS[page]] for name, (page, text) in entries().items()]
    return "window.COMPONENTS = " + json.dumps(found, ensure_ascii=False, separators=(",", ":")) + ";\n"


def build(out: Path, repository: str) -> int:
    """Write the website into ``out``, which holds nothing else afterwards. The number of pages."""
    if out.exists():
        if any(out.iterdir()) and not (out / "search.js").is_file():
            raise SystemExit(f"{out} holds something that is not this website")
        shutil.rmtree(out)
    shutil.copytree(SITE, out, ignore=shutil.ignore_patterns("pages", "reference"))
    made = pages()
    for name, text in made.items():
        (out / name).write_text(text.replace("__REPOSITORY__", repository), encoding="utf-8")
    (out / "search.js").write_text(search_data(), encoding="utf-8")
    return len(made)


if __name__ == "__main__":
    if not 2 <= len(sys.argv) <= 3:
        sys.exit("usage: build_site.py FOLDER [ADDRESS OF THE REPOSITORY]")
    count = build(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "https://github.com/xmonader/tkraft")
    print(f"{count} pages in {sys.argv[1]}")
