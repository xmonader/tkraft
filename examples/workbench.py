"""A small Python editor: a menu bar, panels that dock and float, tabs, problems while you type, and print preview.

    python examples/workbench.py [folder]    # the folder to open; this library's own code without one
"""

from __future__ import annotations

import codecs
import subprocess
import sys
import threading
import time
import tkinter as tk
import warnings
from collections import deque
from pathlib import Path
from typing import IO

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tkraft import (
    codeview,
    dialogs,
    docking,
    feedback,
    grid,
    logging,
    look,
    pages,
    printing,
    tasks,
    theme,
    toast,
    tree,
    window,
)
from tkraft.navigation import MenuItem
from tkraft.print_layout import Document

SKIPPED = {"__pycache__", "node_modules"}
RUN_LIMIT = 30  # seconds a program started with F5 may take
MOST_LINES, LONGEST = 5000, 10_000  # lines that are kept of what a program prints, and characters in one


def problems_of(source: str, name: str) -> list[codeview.Marker]:
    """What Python itself says about the source, without running it."""
    found: list[codeview.Marker] = []
    with warnings.catch_warnings(record=True) as heard:
        warnings.simplefilter("always")
        try:
            compile(source, name, "exec")
        except SyntaxError as error:
            line, column = min(error.lineno or 1, source.count("\n") + 1), max(0, (error.offset or 1) - 1)
            end = error.end_offset - 1 if error.end_offset and error.end_lineno == error.lineno else None
            found.append(codeview.Marker(line, column, end if end and end > column else None, "error", str(error.msg)))
        except ValueError as error:  # a null character
            found.append(codeview.Marker(1, 0, None, "error", str(error)))
        except (MemoryError, RecursionError):
            found.append(codeview.Marker(1, 0, None, "error", "This is nested too deeply for Python to read"))
    found += [codeview.Marker(warning.lineno, 0, None, "warning", str(warning.message)) for warning in heard]
    return found


class Tail(threading.Thread):
    """Reads what a program prints and keeps the last lines, so that one that never stops printing does not fill the memory."""

    def __init__(self, stream: IO[str]) -> None:
        super().__init__(daemon=True)
        self.stream = stream
        self.lines: deque[str] = deque(maxlen=MOST_LINES)
        self.count = 0
        self.start()

    def run(self) -> None:
        with self.stream:
            while line := self.stream.readline(LONGEST):
                self.lines.append(line.rstrip("\n"))
                self.count += 1

    def kept(self) -> list[str]:
        """The lines, once the program has ended. Another one that it started may still hold on to the stream."""
        self.join(1)
        lines = list(self.lines)
        left_out = self.count - len(lines)
        return [f"({left_out} earlier lines are left out)", *lines] if left_out > 0 else lines


class Page(tk.Frame):
    """One open file. It is saved with the line ends and the byte order mark it came with."""

    def __init__(self, tabs: tk.Misc, path: Path) -> None:
        content = path.read_bytes()
        source = content.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
        super().__init__(tabs, borderwidth=0)
        self.path = path
        self.encoding = "utf-8-sig" if content.startswith(codecs.BOM_UTF8) else "utf-8"
        self.line_end = "\r\n" if content.count(b"\r\n") * 2 > content.count(b"\n") else "\n"
        self.editor = codeview.CodeEditor(self, value=source, highlighter=codeview.JSON if path.suffix == ".json" else codeview.PYTHON)
        self.editor.pack(fill="both", expand=True)
        self.saved = self.editor.value

    @property
    def modified(self) -> bool:
        return self.editor.value != self.saved

    def save(self) -> None:
        source = self.editor.value
        content = source.replace("\n", self.line_end).encode(self.encoding)  # before the file is opened, which empties it
        self.path.write_bytes(content)
        self.saved = source


class Workbench:
    def __init__(self, root: tk.Tk, folder: Path, mode: str = "system") -> None:
        self.root, self.folder = root, folder
        self.theme = theme.attach(root, {"mode": mode})
        self.app = window.AppWindow(root, "Workbench", size=(1240, 800), min_size=(720, 480), on_close=self.may_close)
        self.toast = toast.Toast(root, margin=48)  # above the status bar
        self.area = docking.DockArea(self.app.body)
        self.area.pack(fill="both", expand=True, padx=look.px(root, 8), pady=look.px(root, 8))
        self.tabs = pages.DocumentTabs(self.area.central)
        self.tabs.pack(fill="both", expand=True)
        self.tabs.on_changed = lambda _tabs, _page: self.show_page()
        self.tabs.on_close = self.may_close_page
        self.area.add("files", "Files", self.build_files, side="left", icon="folder", size=230)
        self.area.add("outline", "Outline", self.build_outline, side="right", icon="list_bullet", size=210)
        self.area.add("output", "Output", self.build_output, side="bottom", icon="terminal", size=190)
        self.area.add("problems", "Problems", self.build_problems, side="tabs", beside="output", icon="warning")
        self.log = logging.Logger(root, name="workbench", console=False)
        self.runner = tasks.BackgroundTask(root, wait_on_exit=True)  # long enough to stop the program
        self.runner.work = self.run_program
        self.runner.done = lambda _run, code: self.program_ended(code)
        self.runner.error = lambda _run, error: self.program_ended(str(error))
        self.check_job = ""
        self.build_menus()
        self.build_status()
        self.show_page()

    # -- the parts of the window -----------------------------------------------------------------------------

    def build_menus(self) -> None:
        bar = self.app.menu_bar
        bar.add_menu("&File", [MenuItem("Save", self.save, icon="save", shortcut="Ctrl+S"), MenuItem("Print preview", self.preview, icon="print", shortcut="Ctrl+P"), "-",
                               MenuItem("Close tab", self.close_page, shortcut="Ctrl+W"), MenuItem("Quit", self.app.close, shortcut="Ctrl+Q")])
        bar.add_menu("&Code", [MenuItem("Run", self.run, icon="play", shortcut="F5"), MenuItem("Next problem", lambda: self.with_editor("next_marker"), shortcut="F8"), "-",
                               MenuItem("Fold everything", lambda: self.with_editor("fold_all")), MenuItem("Unfold everything", lambda: self.with_editor("unfold_all"))])
        bar.add_menu("&View", [*[MenuItem(name, lambda k=key: self.area.show(k)) for key, name in (("files", "Files"), ("outline", "Outline"), ("output", "Output"), ("problems", "Problems"))],
                               "-", MenuItem("Light or dark", self.switch_theme, icon="eye", shortcut="Ctrl+T"), MenuItem("Full screen", self.app.toggle_full_screen)])
        for icon, text, command in (("save", "Save", self.save), ("play", "Run", self.run), ("print", "Print", self.preview)):
            self.app.toolbar.add_button(icon, text, command)

    def build_status(self) -> None:
        bar = self.app.status_bar
        self.where = bar.add_panel(str(self.folder), width="stretch")
        self.busy = feedback.ProgressBar(bar, indeterminate=True)
        self.count = bar.add_panel("No problems", icon="check", command=lambda: self.area.activate("problems"))
        self.place = bar.add_panel("Ln 1, Col 1", width=110)
        bar.add_panel("UTF-8")

    def build_files(self, parent: tk.Misc) -> None:
        nodes = []
        for path in sorted(self.folder.rglob("*"), key=lambda path: (path.is_file(), path.name.lower())):
            inside = path.relative_to(self.folder)
            if SKIPPED.intersection(inside.parts) or any(part.startswith(".") for part in inside.parts):
                continue
            if path.is_dir() or path.suffix in (".py", ".json"):
                nodes.append({"id": str(inside), "parent": "" if len(inside.parts) == 1 else str(inside.parent), "text": path.name})
        self.files = tree.DataTree(parent, nodes=nodes, outlined=False)
        self.files.on_activate = lambda iid: self.open(self.folder / iid)
        self.files.pack(fill="both", expand=True)

    def build_outline(self, parent: tk.Misc) -> None:
        self.outline = tree.DataTree(parent, outlined=False)
        self.outline.on_select = lambda chosen: self.with_editor("goto_line", int(chosen[0])) if chosen else None
        self.outline.pack(fill="both", expand=True)

    def build_output(self, parent: tk.Misc) -> None:
        self.output = logging.LogViewer(parent, "workbench")
        self.output.pack(fill="both", expand=True)

    def build_problems(self, parent: tk.Misc) -> None:
        self.problems = grid.DataGrid(parent, columns=[{"key": "line", "heading": "Line", "type": "int", "width": 70}, {"key": "kind", "heading": "Kind", "width": 100}, {"key": "message", "heading": "Message", "width": 600}],
                                      empty_text="No problems found", outlined=False)
        self.problems.on_activate = lambda row: self.with_editor("goto_line", self.problems.view.value(row, "line"))
        self.problems.pack(fill="both", expand=True)

    # -- files -------------------------------------------------------------------------------------------------

    @property
    def page(self) -> Page | None:
        return self.tabs.current if isinstance(self.tabs.current, Page) else None

    def with_editor(self, name: str, *values: object) -> None:
        if self.page is not None:
            getattr(self.page.editor, name)(*values)
            self.page.editor.text.focus_set()

    def open(self, path: Path) -> None:
        if path.is_dir():
            return
        for page in self.tabs.documents:
            if isinstance(page, Page) and page.path == path:
                self.tabs.select(page)
                return
        try:
            page = Page(self.tabs, path)
        except (OSError, UnicodeDecodeError) as error:
            self.toast.show(f"{path.name} cannot be opened: {error}", kind="error")
            return
        page.editor.on_change = lambda _source: self.edited(page)
        for sequence in ("<KeyRelease>", "<ButtonRelease-1>"):
            page.editor.text.bind(sequence, lambda _event: self.show_place(), add="+")
        self.tabs.add(page, path.name)
        self.tabs.select(page)

    def save(self) -> bool:
        """Write the file in front; False when that failed."""
        page = self.page
        if page is None:
            return False
        try:
            page.save()
        except (OSError, UnicodeEncodeError) as error:
            self.toast.show(f"{page.path.name} was not saved: {error}", kind="error")
            return False
        self.edited(page)
        self.app.status_bar.show_message(f"{page.path.name} was saved")
        return True

    def may_close_page(self, page: tk.Widget) -> bool:
        return not (isinstance(page, Page) and page.modified) or dialogs.confirm(self.root, f"Close {page.path.name} without saving?", "Your changes are lost.", ok="Close", danger=True)

    def may_close(self) -> bool:
        if not self.tabs.may_close_windows():  # the files in windows of their own ask one by one
            return False
        changed = [page.path.name for page in self.tabs.pages if isinstance(page, Page) and page.modified]
        return not changed or dialogs.confirm(self.root, "Quit without saving?", f"Changed files: {', '.join(changed)}", ok="Quit", danger=True)

    def close_page(self) -> None:
        if self.page is not None:
            self.tabs.close(self.page)

    # -- the file in front ----------------------------------------------------------------------------------

    def show_page(self) -> None:
        page = self.page
        self.app.title = f"{page.path.name}, Workbench" if page else "Workbench"
        self.where.text = str(page.path.relative_to(self.folder.parent) if page else self.folder)
        self.app.modified = bool(page and page.modified)
        self.show_place()
        self.check()

    def show_place(self) -> None:
        line, column = self.page.editor.text.index("insert").split(".") if self.page else ("1", "0")
        self.place.text = f"Ln {line}, Col {int(column) + 1}"

    def edited(self, page: Page) -> None:
        self.tabs.set_text(page, f"{page.path.name} *" if page.modified else page.path.name)
        self.app.modified = page.modified
        if not self.check_job:
            self.check_job = look.later(self.root, self.check, 400)

    def check(self) -> None:
        """Mark what is wrong in the source and list its classes and functions."""
        self.check_job = ""
        page = self.page
        found: list[codeview.Marker] = []
        self.outline.clear()
        if page is not None and page.path.suffix == ".py":
            source = page.editor.value
            found = problems_of(source, page.path.name)
            page.editor.set_markers(found)
            owner = ""
            for number, line in enumerate(source.split("\n"), 1):
                word, _space, rest = line.strip().removeprefix("async ").partition(" ")
                if word in ("class", "def") and rest:
                    inner = line[0].isspace() and bool(owner)
                    self.outline.add(owner if inner else "", rest.split("(")[0].rstrip(":"), iid=str(number), open=True)
                    owner = owner if inner else str(number)
        self.problems.model = grid.models.TableModel(self.problems.view.columns, [{"line": m.line, "kind": m.kind.capitalize(), "message": m.message} for m in found])
        self.count.text = "No problems" if not found else "1 problem" if len(found) == 1 else f"{len(found)} problems"
        self.count.icon = "warning" if found else "check"

    # -- running and printing ---------------------------------------------------------------------------------

    def run(self) -> None:
        if self.page is None or self.page.path.suffix != ".py" or self.runner.running:
            return
        if (self.page.modified or not self.page.path.exists()) and not self.save():
            return  # what is on the disk is not what is on the screen
        self.area.activate("output")
        self.log.info("Running %s", self.page.path.name)
        self.runner.start(self.page.path)

    def run_program(self, run: tasks.Run, path: Path) -> int:
        """In a worker thread: start the file and pass its lines on. It ends with its time or with the window, whichever is first."""
        program = subprocess.Popen([sys.executable, str(path)], cwd=path.parent, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
        assert program.stdout is not None and program.stderr is not None
        printed, complained = Tail(program.stdout), Tail(program.stderr)
        begun, late = time.monotonic(), False
        try:
            while program.poll() is None and not late:
                run.sleep(0.05)  # raises Cancelled when the window closes
                late = time.monotonic() - begun > RUN_LIMIT
        finally:
            program.kill()
            code = program.wait()
        for line in printed.kept():
            self.log.info("%s", line)
        for line in complained.kept():
            self.log.error("%s", line)
        if late:
            raise TimeoutError(f"it ran for longer than {RUN_LIMIT} seconds")
        return code

    def program_ended(self, code: int | str) -> None:
        self.toast.show("The program ended" if code == 0 else f"The program stopped: {code}", kind="success" if code == 0 else "error")

    def preview(self) -> None:
        if self.page is not None:
            paper = Document(title=self.page.path.name, header="{title}", footer="{page} of {pages}")
            paper.code(self.page.editor.value)
            printing.PrintPreview(self.root, paper)

    def switch_theme(self) -> None:
        self.theme.set_mode("light" if self.theme.appearance == "dark" else "dark")


def main() -> None:
    arguments = [word for word in sys.argv[1:] if word not in theme.MODES]
    folder = Path(arguments[0]).resolve() if arguments else ROOT / "src" / "tkraft"
    if not folder.is_dir():
        sys.exit(f"{folder} is not a folder")
    root = tk.Tk()
    bench = Workbench(root, folder, next((word for word in sys.argv[1:] if word in theme.MODES), "system"))
    root.workbench = bench  # type: ignore[attr-defined]  # for scripts that drive the window
    if not arguments:
        bench.open(folder / "press.py")
    root.mainloop()


if __name__ == "__main__":
    main()
