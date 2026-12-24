"""Build the website from ``site/`` into a folder: every page gets the same header, menu and search.

    python scripts/build_site.py build/site     # then open build/site/index.html, or: make site
    python scripts/build_site.py OUT https://github.com/someone/tkraft   # the address behind __REPOSITORY__

``site/pages`` holds what is particular to a page, as HTML. ``{{shot NAME | TEXT}}`` stands for the light and the dark
picture ``shots/NAME-light.webp`` and ``-dark.webp`` (or the one picture ``shots/NAME.webp``). The lists called "Reference"
at the end of the component pages are the one place where a component is named: the list of all components and the search
are made from them. Standard library only.
"""

from __future__ import annotations

import html
import json
import re
import shutil
import sys
from pathlib import Path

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
OTHERS = {"index": "TKraft: modern components for Tkinter", "components": "Components", "styles": "Styles", "examples": "Examples", "start": "Get started"}
MENU = ("components", "styles", "examples", "start")
ENTRY = re.compile(r"<li><code>(\w+\.\w+)</code> (.*?)</li>")
PART = re.compile(r'<section id="([\w-]+)">\s*<h2>(.*?)</h2>')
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
    return (SITE / "pages" / f"{page}.html").read_text(encoding="utf-8")


def entries() -> dict[str, tuple[str, str]]:
    """Every component in the reference lists: its page and what it does."""
    found: dict[str, tuple[str, str]] = {}
    for page in COMPONENTS:
        for name, text in ENTRY.findall(source(page)):
            if name in found:
                raise ValueError(f"{name} is on the pages {found[name][0]} and {page}")
            found[name] = (page, text)
    return found


def side_menu(current: str, parts: list[tuple[str, str]]) -> str:
    lines = ['<nav class="side" aria-label="Components">', f'<a href="components.html"{here(current, "components")}>All components</a>']
    for group, pages in GROUPS.items():
        lines += [f"<h2>{group}</h2>", "<ul>"]
        for page, title in pages.items():
            inner = "".join(f'<li><a href="#{key}">{text}</a></li>' for key, text in parts) if page == current else ""
            lines.append(f'<li><a href="{page}.html"{here(current, page)}>{title}</a>{f"<ul>{inner}</ul>" if inner else ""}</li>')
        lines.append("</ul>")
    return "\n".join([*lines, "</nav>"])


def here(current: str, page: str) -> str:
    return ' aria-current="page"' if current == page else ""


def reference(match: re.Match[str]) -> str:
    name, text = match.groups()
    module = name.partition(".")[0]
    return (f'<li id="{name}"><code>{name}</code> <span>{text}</span> '
            f'<a href="__REPOSITORY__/blob/HEAD/src/tkraft/{module}.py" aria-label="Source of {name}">source</a></li>')


def component_page(page: str) -> str:
    body = source(page)
    parts = PART.findall(body)
    order = list(COMPONENTS)
    at = order.index(page)
    beside = [(order[at - 1], "Previous") if at else None, (order[at + 1], "Next") if at + 1 < len(order) else None]
    turn = "".join(f'<a href="{key}.html"><small>{word}</small>{COMPONENTS[key]}</a>' if key else "<span></span>" for key, word in (item or ("", "") for item in beside))
    return (f'<div class="docs">\n{side_menu(page, parts)}\n<main id="main">\n<p class="trail"><a href="components.html">Components</a></p>\n'
            f'<h1>{COMPONENTS[page]}</h1>\n{ENTRY.sub(reference, body)}\n<nav class="turn" aria-label="Pages beside this one">{turn}</nav>\n</main>\n</div>')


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
            rows = "\n".join(f'<li><a href="{page}.html#{name}"><code>{name}</code></a> <span>{text}</span></li>' for name, (where, text) in names.items() if where == page)
            lists.append(f'<section>\n<h3><a href="{page}.html">{title}</a></h3>\n<ul class="names">\n{rows}\n</ul>\n</section>')
    text = source("components").replace("{{cards}}", "\n".join(cards)).replace("{{names}}", "\n".join(lists)).replace("{{count}}", str(len(names)))
    return f'<div class="docs">\n{side_menu("components", [])}\n<main id="main">\n{text}\n</main>\n</div>'


def whole(page: str, body: str) -> str:
    """The page with its head, header and foot."""
    title = OTHERS["index"] if page == "index" else f"{COMPONENTS.get(page) or OTHERS[page]} · TKraft"
    first = re.search(r"<p[^>]*>(?!<a)(.*?)</p>", body, re.S)
    about = html.escape(html.unescape(re.sub(r"<[^>]+>", "", first[1] if first else title)))
    part = "components" if page in COMPONENTS else page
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
    return {f"{page}.html": whole(page, SHOT.sub(lambda found: f'<div class="shot">{shot(found[1], found[2])}</div>', body)) for page, body in made.items()}


def search_data() -> str:
    found = [[name, html.unescape(re.sub(r"<[^>]+>", "", text)), f"{page}.html#{name}", COMPONENTS[page]] for name, (page, text) in entries().items()]
    return "window.COMPONENTS = " + json.dumps(found, ensure_ascii=False, separators=(",", ":")) + ";\n"


def build(out: Path, repository: str) -> int:
    """Write the website into ``out``, which holds nothing else afterwards. The number of pages."""
    if out.exists():
        if any(out.iterdir()) and not (out / "search.js").is_file():
            raise SystemExit(f"{out} holds something that is not this website")
        shutil.rmtree(out)
    shutil.copytree(SITE, out, ignore=shutil.ignore_patterns("pages"))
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
