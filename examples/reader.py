"""A Markdown reader: a tree of files, the rendered page, an outline of its headings, find in the page, light and dark.

    python examples/reader.py [folder]    # the folder to read; the documents of this library without it
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import os
import re
import tkinter as tk
import webbrowser
from collections.abc import Sequence

from tkraft import dialogs, find, markdown, panes, scroll, theme, toast, tree, window
from tkraft.navigation import MenuItem

SKIPPED = {"node_modules", "__pycache__", "venv", "build", "dist"}
NOTHING = "# Nothing to read\n\nThere is no Markdown file in this folder. Open another one with **Open folder**."


def markdown_files(folder: Path, names: Sequence[str] = ()) -> list[Path]:
    """The Markdown files below a folder, as paths inside it. ``names`` keeps only these files and folders of it."""
    found: list[Path] = []
    for top in [folder / name for name in names] or [folder]:
        if top.is_file():
            found.append(top.relative_to(folder))
        for here, folders, files in os.walk(top):
            folders[:] = sorted(name for name in folders if not name.startswith(".") and name not in SKIPPED)  # os.walk does not go into what is taken out
            found += [Path(here, name).relative_to(folder) for name in sorted(files, key=str.casefold) if name.lower().endswith(".md")]
    return found


class Reader:
    """The window. ``folder`` is what the tree shows; ``names`` limits it to some files and folders of it."""

    def __init__(self, root: tk.Tk, folder: Path, names: Sequence[str] = ()) -> None:
        self.root = root
        self.folder = folder
        self.page: Path | None = None  # the file that is shown
        self.listed: set[str] = set()  # the nodes of the tree, files and folders
        self.sections: dict[str, str] = {}  # the line of every heading, by the name a link gives it
        self.app = window.AppWindow(root, "Reader", size=(1180, 760), min_size=(720, 440))
        self.toast = toast.Toast(root, margin=48)  # above the status bar
        self.app.menu_bar.add_menu("&File", [MenuItem("Open folder", self.choose_folder, icon="folder", shortcut="Ctrl+O"), "-", MenuItem("Quit", self.app.close, shortcut="Ctrl+Q")])
        self.app.menu_bar.add_menu("&View", [MenuItem("Find in the page", self.show_find, icon="search"), MenuItem("Light or dark", self.switch_theme, icon="eye", shortcut="Ctrl+T")])
        self.tools = {text: self.app.toolbar.add_button(icon, text, command)
                      for icon, text, command in (("folder", "Open folder", self.choose_folder), ("search", "Find", self.show_find), ("eye", "Light or dark", self.switch_theme))}
        self.where = self.app.status_bar.add_panel("", width="stretch", icon="folder")
        self.words = self.app.status_bar.add_panel("", width=110)

        px = theme.attach(root).px
        split = panes.Panes(self.app.body)
        split.pack(fill="both", expand=True, padx=px(8), pady=px(8))
        side = panes.Panes(split, orient="vertical")
        self.files = tree.DataTree(side, heading="Files")
        self.files.on_select = lambda chosen: self.chosen(chosen[0]) if chosen else None
        self.outline = tree.DataTree(side, heading="On this page")
        self.outline.on_select = lambda chosen: self.jump(chosen[0]) if chosen else None
        side.add_pane(self.files, minsize=px(120), weight=1)
        side.add_pane(self.outline, minsize=px(120), weight=1)
        host = scroll.ScrollHost(split, scrollbars="vertical")
        self.view = markdown.MarkdownView(host, on_link=self.follow, max_image_width=720)
        host.attach(self.view)
        split.add_pane(side, size=px(300), minsize=px(200))
        split.add_pane(host, minsize=px(360), weight=1)
        self.finder = find.FindReplace(root, attach_to=self.view)  # it takes Ctrl+F and F3 for itself
        self.open_folder(folder, names)

    # -- the folder ------------------------------------------------------------------------------------------

    def choose_folder(self) -> None:
        chosen = dialogs.FolderDialog(self.root, title="Open a folder of Markdown files", initialdir=str(self.folder)).execute()
        if chosen:
            self.open_folder(Path(chosen))

    def open_folder(self, folder: Path, names: Sequence[str] = ()) -> None:
        """Fill the tree with the Markdown files of a folder and show the first one."""
        found = markdown_files(folder, names)
        self.folder = folder
        self.files.clear()
        self.listed = set()
        for path in found:
            for above in reversed(path.parents[:-1]):  # the folders above the file, the highest first
                if above.as_posix() not in self.listed:
                    self.files.add(self.node(above.parent), above.name, iid=self.node(above), open=True)
            self.files.add(self.node(path.parent), path.name, iid=self.node(path))
        self.where.text = str(folder)
        if found:
            self.show(folder / next((path for path in found if path.name.lower() == "readme.md"), found[0]))
        else:
            self.display(None, NOTHING)

    def node(self, inside: Path) -> str:
        """The name of a file or folder in the tree; the folder itself is the top, which Tk calls ""."""
        name = "" if inside == Path(".") else inside.as_posix()
        self.listed.add(name)
        return name

    def chosen(self, iid: str) -> None:
        path = self.folder / iid
        if not path.is_dir() and path != self.page:
            self.show(path)

    # -- the page --------------------------------------------------------------------------------------------

    def show(self, path: Path) -> bool:
        """Read a file and show it; False (and the page stays) when it cannot be read."""
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            self.toast.show(f"{path.name} cannot be read: {error}", kind="error")
            if self.page is not None:
                self.mark(self.page)
            return False
        self.display(path, text)
        return True

    def display(self, path: Path | None, text: str) -> None:
        self.page = path
        self.view.base_dir = str(path.parent) if path else ""  # where the pictures of the page are looked for
        self.view.set_markdown(text)
        self.app.title = f"{path.name}, Reader" if path else "Reader"
        self.words.text = f"{len(self.view.get('1.0', 'end').split()):,} words" if path else ""
        self.fill_outline()
        if path is not None:
            self.mark(path)

    def mark(self, path: Path) -> None:
        """Select the file in the tree, when the tree has it."""
        if path.is_relative_to(self.folder):
            iid = path.relative_to(self.folder).as_posix()
            if iid in self.listed and self.files.selection != [iid]:
                self.files.select(iid)

    def fill_outline(self) -> None:
        """One node for each heading, under the heading of a higher level before it. The view marks the lines of a heading with the tag h1 to h6."""
        self.outline.clear()
        self.sections = {}
        above: list[tuple[int, str]] = []  # the level and the node of every heading that is still open
        for line in range(1, int(self.view.index("end").split(".")[0])):
            level = next((int(tag[1]) for tag in self.view.tag_names(f"{line}.0") if len(tag) == 2 and tag[0] == "h" and tag[1].isdigit()), 0)
            if level:
                while above and above[-1][0] >= level:
                    above.pop()
                title = self.view.get(f"{line}.0", f"{line}.end")
                node = self.outline.add(above[-1][1] if above else "", title, iid=str(line), open=True)
                self.sections.setdefault(re.sub(r"[^\w -]", "", title.casefold()).replace(" ", "-"), node)
                above.append((level, node))

    def jump(self, line: str) -> None:
        self.view.yview(f"{line}.0")

    def follow(self, address: str) -> None:
        """A click on a link: another Markdown file opens here, a web address in the browser."""
        if address.split(":", 1)[0].lower() in markdown.OPENABLE:
            webbrowser.open(address)
            return
        name, _mark, section = address.partition("#")
        target = Path(os.path.normpath(self.page.parent / name)) if self.page and name else self.page  # "../other.md" without the dots
        if target is None or target.suffix.lower() != ".md" or not target.is_file():
            self.toast.show(f"{address} is not a Markdown file", kind="warning")
        elif (target == self.page or self.show(target)) and section.casefold() in self.sections:
            self.jump(self.sections[section.casefold()])

    def show_find(self) -> None:
        self.finder.show()

    def switch_theme(self) -> None:
        theme.attach(self.root).toggle()


def main() -> None:
    folder = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT
    if not folder.is_dir():
        sys.exit(f"{folder} is not a folder")
    root = tk.Tk()
    theme.attach(root, {"mode": "system"})
    root.reader = Reader(root, folder, () if len(sys.argv) > 1 else ("README.md", "CHANGELOG.md", "docs"))  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
