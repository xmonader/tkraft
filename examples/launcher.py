"""Every example in this folder in one window: read what it does, read its source, run it."""

from __future__ import annotations

import ast
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import IO

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import buttons, codeview, look, navigation, press, search, theme

HERE = Path(__file__).resolve().parent
POLL_MS = 300  # how often a started example is asked whether it still runs


@dataclass
class Example:
    path: Path
    about: str  # the first paragraph of the file's docstring
    source: str
    readable: bool = True

    @property
    def name(self) -> str:
        return self.path.stem

    @property
    def title(self) -> str:
        return self.name.replace("_", " ").capitalize()


def catalogue(folder: Path) -> list[Example]:
    """The programs of ``folder`` in the order of their names. A file that cannot be read or parsed is listed and cannot be run."""
    found = []
    for path in sorted(folder.glob("*.py")):
        if path.resolve() == Path(__file__).resolve():
            continue
        try:
            source = path.read_text(encoding="utf-8")
            about = ast.get_docstring(ast.parse(source)) or "This file does not say what it does."
            found.append(Example(path, " ".join(about.split("\n\n")[0].split()), source))
        except (OSError, ValueError, SyntaxError) as error:
            found.append(Example(path, f"This file cannot be read: {error}", "", readable=False))
    return found


class Launcher:
    """The window: the examples at the side, and the chosen one with its source and a button that starts it."""

    def __init__(self, root: tk.Tk, kit: theme.Theme, folder: Path = HERE) -> None:
        self.root = root
        self.examples = {example.name: example for example in catalogue(folder)}
        self.running: dict[str, tuple[subprocess.Popen[bytes], IO[bytes]]] = {}
        self.stopped: set[str] = set()  # ended by the Stop button, so their exit code is no error
        self.current = ""
        px = kit.px
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)

        self.sidebar = navigation.Sidebar(root, title="Examples", width=230, collapsible=False)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.on_select = self.show
        self.finder = search.SearchBox(self.sidebar.footer, placeholder="Filter", search_on="change", delay=0)
        self.finder.pack(fill="x")
        self.finder.on_search = lambda _text: self.list_examples()

        main = ttk.Frame(root, padding=(px(24), px(18), px(24), px(18)))
        main.grid(row=0, column=1, sticky="nsew")
        bar = ttk.Frame(main)
        bar.pack(fill="x")
        self.start = press.Button(bar, "Run", self.run_or_stop, kind="accent", icon="play", state="disabled")
        self.start.pack(side="right", padx=(px(12), 0))
        dark = buttons.Switch(bar, checked=kit.appearance == "dark", text="Dark")
        dark.pack(side="right")
        dark.on_change = lambda on: kit.set_mode("dark" if on else "light")
        self.title = ttk.Label(bar, font=look.font(root, factor=1.6, weight="bold"), text="No examples in this folder")
        self.title.pack(anchor="w")
        self.about = ttk.Label(main, justify="left")
        self.about.pack(fill="x", pady=(px(4), 0))
        self.about.bind("<Configure>", lambda event: self.about.configure(wraplength=event.width))
        self.status = ttk.Label(main)
        self.status.pack(fill="x", pady=(px(6), px(10)))
        self.editor = codeview.CodeEditor(main, read_only=True, completer=None)
        self.editor.pack(fill="both", expand=True)

        self.list_examples()
        if self.examples:
            self.show(next(iter(self.examples)))

    def list_examples(self) -> None:
        """Fill the side with the examples that match the filter; one that runs says so."""
        needle = self.finder.value.casefold()
        shown = [example for example in self.examples.values() if needle in f"{example.name} {example.about}".casefold()]
        self.sidebar.items = [
            navigation.NavItem(example.name, example.title, icon="file", badge="running" if example.name in self.running else "")
            for example in shown
        ]
        if self.current in {example.name for example in shown}:
            self.sidebar.value = self.current

    def show(self, name: str) -> None:
        example = self.examples[name]
        self.current = name
        self.sidebar.value = name
        self.title.configure(text=example.title)
        self.about.configure(text=example.about)
        self.status.configure(text=f"python3 examples/{example.path.name}" if example.readable else "")
        self.editor.value = example.source
        self.editor.goto_line(1)
        self.show_button()

    def show_button(self) -> None:
        runs = self.current in self.running
        self.start.text, self.start.icon = ("Stop", "stop") if runs else ("Run", "play")
        self.start.configure(state="normal" if self.current and self.examples[self.current].readable else "disabled")

    def run_or_stop(self) -> None:
        if self.current in self.running:
            self.stopped.add(self.current)
            self.running[self.current][0].terminate()
            return
        example = self.examples[self.current]
        errors = tempfile.TemporaryFile()  # a pipe that nobody reads would stop the example once it is full
        try:
            process = subprocess.Popen([sys.executable, str(example.path)], cwd=example.path.parent, stderr=errors)
        except OSError as error:
            errors.close()
            self.status.configure(text=f"{example.path.name} did not start: {error}")
            return
        if not self.running:
            look.later(self.root, self.watch, POLL_MS)
        self.running[example.name] = (process, errors)
        self.status.configure(text=f"{example.path.name} is running")
        self.list_examples()
        self.show_button()

    def watch(self) -> None:
        """Notice the examples that ended, and say why when one ended with an error."""
        for name, (process, errors) in list(self.running.items()):
            code = process.poll()
            if code is None:
                continue
            del self.running[name]
            errors.seek(0)
            last = errors.read().decode("utf-8", "replace").strip().splitlines()[-1:]
            errors.close()
            file = self.examples[name].path.name
            if name in self.stopped:
                self.stopped.discard(name)
                said = f"{file} was stopped"
            elif code:
                said = f"{file} ended with an error: {last[0] if last else f'exit code {code}'}"
            else:
                said = f"{file} ended"
            if name == self.current or code:
                self.status.configure(text=said)
            self.list_examples()
            self.show_button()
        if self.running:
            look.later(self.root, self.watch, POLL_MS)


def main() -> None:
    root = tk.Tk()
    root.title("TKraft examples")
    kit = theme.attach(root, {"mode": "system"})
    root.geometry(kit.size(1040, 680))
    root.launcher = Launcher(root, kit)  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()  # the examples that still run stay open: each is a program of its own


if __name__ == "__main__":
    main()
