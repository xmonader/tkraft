"""A notes program: a list with a search box, a rich text editor with its formatting bar, and one Markdown file for each note.

    python examples/notes.py [folder]    # the folder of the notes; one in your configuration folder without it
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import dialogs, grid, look, model, panes, press, richtext, search, settings, theme, toast, window
from tkraft.navigation import MenuItem

FORBIDDEN = '/\\:*?"<>|'  # what no file name may hold on one system or another
SEED = {
    "Welcome": "# Welcome\n\nEvery note is a **Markdown file** in one folder, so other programs can read them too.\n\n"
               "- Select text and use the bar above it for *italics*, headings, lists and links\n"
               "- Ctrl+S saves the note\n- The box above the list searches the names and the texts\n\n> A note that has changes is never dropped without a question.\n",
    "Shopping list": "# Shopping list\n\n- [x] Coffee beans\n- [ ] Oat milk\n- [ ] Two lemons\n- [ ] Paper for the printer\n",
    "Trip to Lisbon": "# Trip to Lisbon\n\n## Booked\n\n1. Flight on 14 March, 07:40\n2. Three nights near the Alfama\n\n## To see\n\n"
                      "- The tile museum\n- Tram 28, early in the morning\n- [Timetables](https://www.cp.pt) for the train to Sintra\n",
}


class Notes:
    """The window. ``folder`` holds the notes; the name of a file without ``.md`` is the title of its note."""

    def __init__(self, root: tk.Tk, folder: Path) -> None:
        self.root, self.folder = root, folder
        self.current: str | None = None  # the title of the note in the editor
        self.saved = ""  # that note as it is on the disk
        self.texts: dict[str, str] = {}  # what the search looks through, by title
        self.showing = False  # the program itself is moving the selection
        if not folder.exists():
            folder.mkdir(parents=True)
            for title, text in SEED.items():
                (folder / f"{title}.md").write_text(text, encoding="utf-8")
        self.app = window.AppWindow(root, "Notes", size=(1060, 680), min_size=(680, 420), on_close=self.may_leave)
        self.toast = toast.Toast(root, margin=48)  # above the status bar
        self.app.menu_bar.add_menu("&File", [MenuItem("New note", self.new, icon="plus", shortcut="Ctrl+N"), MenuItem("Save", self.save, icon="save", shortcut="Ctrl+S"),
                                             "-", MenuItem("Quit", self.app.close, shortcut="Ctrl+Q")])
        self.app.menu_bar.add_menu("&View", [MenuItem("Light or dark", lambda: theme.attach(root).toggle(), icon="eye", shortcut="Ctrl+T")])
        self.place = self.app.status_bar.add_panel(str(folder), width="stretch", icon="folder")
        self.words = self.app.status_bar.add_panel("No note", width=110)
        split = panes.Panes(self.app.body)
        split.pack(fill="both", expand=True)
        split.add_pane(self.build_list(split), size=look.px(root, 330), minsize=look.px(root, 300))
        split.add_pane(self.build_editor(split), minsize=look.px(root, 360), weight=1)
        self.fill_list()
        if self.table.count():
            self.list.select(0)

    # -- the parts of the window -----------------------------------------------------------------------------

    def build_list(self, parent: tk.Misc) -> tk.Widget:
        gap = look.px(self.root, 8)
        side = ttk.Frame(parent, padding=gap)
        self.finder = search.SearchBox(side, placeholder="Search the notes", search_on="change")
        self.finder.on_search = self.search
        self.finder.pack(fill="x")
        buttons = ttk.Frame(side)
        buttons.pack(side="bottom", fill="x")
        press.Button(buttons, "New", self.new, kind="accent", icon="plus").pack(side="left")
        press.Button(buttons, "Rename", self.rename, icon="edit").pack(side="left", padx=gap)
        press.Button(buttons, "Delete", self.delete, icon="trash").pack(side="left")
        self.table = model.TableModel([{"key": "title", "heading": "Note"}])
        self.list = grid.DataGrid(side, model=self.table, empty_text="No notes yet", column_menu=False)
        self.list.on_select = self.selected
        self.list.pack(fill="both", expand=True, pady=gap)
        return side

    def build_editor(self, parent: tk.Misc) -> tk.Widget:
        gap = look.px(self.root, 8)
        side = ttk.Frame(parent, padding=(0, gap, gap, gap))
        head = ttk.Frame(side)
        head.pack(fill="x", pady=(0, gap))
        self.heading = ttk.Label(head, font=theme.attach(self.root).font("heading"))
        self.heading.pack(side="left")
        press.Button(head, "Save", self.save, icon="save").pack(side="right")
        self.editor = richtext.RichTextEditor(side, placeholder="Choose a note, or make a new one", base_dir=str(self.folder), state="disabled")
        self.editor.watch(self.edited)
        self.editor.pack(fill="both", expand=True)
        return side

    # -- the list --------------------------------------------------------------------------------------------

    def path(self, title: str) -> Path:
        return self.folder / f"{title}.md"

    def fill_list(self) -> None:
        """Read the folder again. A note that cannot be read stays in the list and is found by its name only."""
        self.texts = {}
        for path in sorted(self.folder.glob("*.md"), key=lambda path: path.stem.casefold()):
            try:
                self.texts[path.stem] = path.read_text(encoding="utf-8").casefold()
            except (OSError, UnicodeDecodeError):
                self.texts[path.stem] = ""
        self.table.reset([{"title": title} for title in self.texts])

    def search(self, text: str) -> None:
        needle = text.casefold()
        self.list.set_filter(None if not needle else lambda record: needle in record["title"].casefold() or needle in self.texts[record["title"]])
        self.mark_current()

    def mark_current(self) -> None:
        """Select the row of the note in the editor, when the search shows it."""
        self.showing = True
        self.list.clear_selection()
        for row in range(self.list.view.count()):
            if self.list.view.row(row)["title"] == self.current:
                self.list.select(row)
        self.showing = False

    def selected(self, rows: list[int]) -> None:
        if self.showing or not rows:
            return
        title = self.list.view.row(rows[0])["title"]
        if title != self.current:
            if self.may_leave():
                self.show(title)
            else:
                self.mark_current()

    # -- the note in the editor ------------------------------------------------------------------------------

    @property
    def modified(self) -> bool:
        return self.current is not None and self.editor.to_markdown() != self.saved

    def show(self, title: str | None) -> None:
        """Put a note in the editor. One that cannot be read is not shown, so that saving cannot replace it."""
        text = ""
        if title is not None:
            try:
                text = self.path(title).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as error:
                self.toast.show(f"{title} cannot be read: {error}", kind="error")
                title = None
        self.current = None  # while the editor is filled, nothing is modified
        self.editor.configure(state="normal")
        self.editor.from_markdown(text)
        self.editor.configure(state="disabled" if title is None else "normal")
        self.current, self.saved = title, self.editor.to_markdown()
        self.heading.configure(text=title or "")
        self.app.title = f"{title}, Notes" if title else "Notes"
        self.mark_current()
        self.edited()

    def edited(self) -> None:
        self.app.modified = self.modified
        count = len(self.editor.plain_text.split())
        self.words.text = "No note" if self.current is None else "1 word" if count == 1 else f"{count} words"

    def save(self) -> bool:
        """Write the note in the editor; False when there is none or the disk refused it."""
        if self.current is None:
            self.toast.show("Choose a note first", kind="warning")
            return False
        text = self.editor.to_markdown()
        try:
            self.path(self.current).write_text(text, encoding="utf-8")
        except OSError as error:
            self.toast.show(f"{self.current} was not saved: {error}", kind="error")
            return False
        self.saved, self.texts[self.current] = text, text.casefold()
        self.edited()
        self.app.status_bar.show_message(f"{self.current} was saved")
        return True

    def may_leave(self) -> bool:
        """Ask what to do with unsaved changes; False when the note has to stay in the editor."""
        if not self.modified:
            return True
        answer = dialogs.MessageDialog(self.root, f"Save the changes to {self.current}?", "Without saving, what you wrote since the last save is lost.",
                                       kind="question", buttons=("Discard", "Cancel", "Save"), default="Save", cancel="Cancel").execute()
        return self.save() if answer == "Save" else answer == "Discard"

    # -- new, rename and delete ------------------------------------------------------------------------------

    def ask_title(self, heading: str, initial: str = "") -> str | None:
        """A name for a note that can be a file name and is not taken, or None."""
        answer = dialogs.InputDialog(self.root, title=heading, prompt="Name of the note:", initial=initial, required=True).execute()
        if answer is None:
            return None
        title = str(answer).strip()
        problem = ""
        if not title or title.startswith(".") or any(letter in FORBIDDEN or ord(letter) < 32 for letter in title):
            problem = f"A name cannot be empty, start with a dot or hold any of {FORBIDDEN}"
        elif title.casefold() in (other.casefold() for other in self.texts):  # some disks do not tell A from a
            problem = f"There is a note called {title} already."
        if problem:
            dialogs.alert(self.root, "This name cannot be used.", problem, kind="warning")
            return None
        return title

    def new(self) -> None:
        if not self.may_leave():
            return
        title = self.ask_title("New note")
        if title is None:
            return
        try:
            self.path(title).write_text(f"# {title}\n", encoding="utf-8")
        except OSError as error:
            self.toast.show(f"The note was not made: {error}", kind="error")
            return
        self.finder.clear()
        self.fill_list()
        self.show(title)
        self.editor.focus_set()

    def rename(self) -> None:
        old = self.current
        if old is None:
            self.toast.show("Choose a note first", kind="warning")
            return
        title = self.ask_title(f"Rename {old}", old)
        if title is None:
            return
        try:
            self.path(old).rename(self.path(title))
        except OSError as error:
            self.toast.show(f"{old} was not renamed: {error}", kind="error")
            return
        self.current = title  # the text in the editor, saved or not, belongs to the new name
        self.heading.configure(text=title)
        self.app.title = f"{title}, Notes"
        self.fill_list()
        self.mark_current()

    def delete(self) -> None:
        title = self.current
        if title is None:
            self.toast.show("Choose a note first", kind="warning")
            return
        if not dialogs.confirm(self.root, f"Delete {title}?", "Its file is removed from the folder.", ok="Delete", danger=True):
            return
        try:
            self.path(title).unlink()
        except OSError as error:
            self.toast.show(f"{title} was not deleted: {error}", kind="error")
            return
        self.fill_list()
        self.show(None)
        self.toast.show(f"{title} was deleted", kind="info")


def main() -> None:
    folder = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(settings.config_root()) / "tkraft-notes"
    root = tk.Tk()
    theme.attach(root, {"mode": "system"})
    root.notes = Notes(root, folder)  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
