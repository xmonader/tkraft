"""A task list: add, edit, tick off, delete and drag tasks, with undo, actions in a menu bar, a command palette, dnd and settings."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from tkraft import (
    actions,
    buttons,
    cards,
    dialogs,
    dnd,
    feedback,
    fields,
    icons,
    look,
    navigation,
    press,
    scroll,
    settings,
    theme,
    toast,
    toggles,
    undo,
    window,
)

Task = dict[str, Any]  # {"text": "Buy milk", "done": False}
FILTERS = ("All", "Open", "Done")
LONGEST = 200  # characters in one task


def read_tasks(saved: Any) -> tuple[list[Task], int]:
    """The tasks in what the settings file held, and how many of its entries were left out because they are not tasks."""
    entries = saved if isinstance(saved, list) else [saved]
    tasks = [{"text": entry["text"].strip()[:LONGEST], "done": entry.get("done") is True}
             for entry in entries if isinstance(entry, dict) and isinstance(entry.get("text"), str) and entry["text"].strip()]
    return tasks, len(entries) - len(tasks)


class Todo:
    """The window. ``tasks`` is never changed in place: every change makes a new list, so an undo step can keep the old one."""

    def __init__(self, root: tk.Tk, folder: Path) -> None:
        self.root = root
        root.title("TKraft tasks")
        # The settings keep one file aside that they could not read. An older one moves on, so that the next one is kept as well.
        bad = folder / "settings.json.bad"
        if bad.exists():
            bad.replace(next(spare for n in range(1, 10_000) if not (spare := folder / f"settings.json.bad.{n}").exists()))
        self.settings = settings.Settings(root, app_name="tkraft-todo", folder=str(folder), keys=[
            {"name": "tasks", "type": "json", "default": []}, {"name": "filter", "type": "text", "default": "All"}])
        self.tasks, left_out = read_tasks(self.settings["tasks"])
        self.selected: int | None = None  # a position in ``tasks``
        self.markers: dict[int, tk.Frame] = {}
        self.toast = toast.Toast(root)
        self.struck = tkfont.Font(root, font="TkDefaultFont")
        self.struck.configure(overstrike=True)
        self.undo = undo.UndoManager(root, bind_keys=False)  # the two actions below carry the keys
        self.make_actions()
        gap = self.gap = look.px(root, 8)

        card = cards.Card(root, title="Tasks", subtitle="Drag the handle of a task to move it. Double-click a task to edit it.")
        card.pack(fill="both", expand=True, padx=gap, pady=gap)
        problems = list(self.settings.problems)
        if bad.exists():
            problems.append("The file that could not be read is kept next to it, with .bad at the end of its name.")
        if left_out:
            problems.append(f"{left_out} saved entries were not tasks and were left out.")
            try:  # the next change writes the file without them
                shutil.copy2(self.settings.path, bad.with_name("settings.json.before"))
                problems.append("The file as it was is kept next to it, with .before at the end of its name.")
            except OSError as error:
                problems.append(f"No copy of the file as it was could be made: {error}")
        if problems:
            feedback.Alert(card.body, "The saved list could not be read in full", " ".join(problems), kind="warning", closable=True).pack(fill="x", pady=(0, gap))
        top = ttk.Frame(card.body, style="Surface.TFrame")
        top.pack(fill="x")
        press.Button(top, "Add", self.add, kind="accent", icon="plus").pack(side="right", padx=(gap, 0))
        self.entry = fields.LabeledEntry(top, placeholder="What needs doing?")
        self.entry.pack(fill="x")
        self.entry.entry.bind("<Return>", lambda _event: self.add())
        self.entry.on_change = lambda _text: self.refuse("")
        self.note = ttk.Label(card.body, style="Muted.TLabel")
        self.note.pack(anchor="w")
        bar = ttk.Frame(card.body, style="Surface.TFrame")
        bar.pack(fill="x", pady=(0, gap))
        self.filter = buttons.ButtonGroup(bar, FILTERS, value=self.settings["filter"] if self.settings["filter"] in FILTERS else "All")
        self.filter.pack(side="left")
        self.filter.on_change = self.filter_chosen
        press.IconButton(bar, "search", lambda: self.palette.open(), tooltip="All commands (Ctrl+K)").pack(side="right")
        self.count = ttk.Label(bar, style="Muted.TLabel")
        self.count.pack(side="right", padx=gap)
        self.list = scroll.ScrollFrame(card.body, fit_width=True)
        self.list.pack(fill="both", expand=True)
        look.follow(self.list, self.show)
        self.show()

    def make_actions(self) -> None:
        def action(text: str, shortcut: str, command: Any) -> actions.Action:
            made = actions.Action(self.root, text, shortcut)
            made.command = command
            return made

        # Keys that an entry does not use itself: Delete or Ctrl+D would also change the text being typed.
        self.new = action("&New task", "<Control-n>", lambda: self.entry.focus_set())
        self.edit = action("&Edit task...", "<F2>", self.edit_task)
        self.tick = action("&Mark as done", "<Control-m>", self.toggle)
        self.remove = action("&Delete task", "<Control-r>", self.delete)
        self.up = action("Move &up", "<Alt-Up>", lambda: self.step(-1))
        self.down = action("Move d&own", "<Alt-Down>", lambda: self.step(1))
        self.clear = action("&Clear finished tasks", "", self.clear_done)
        self.undo.undo_action = actions.Action(self.root, "Undo", "<Control-z>")  # the manager gives them their command,
        self.undo.redo_action = actions.Action(self.root, "Redo", "<Control-y>")  # their state and "Undo Add task"
        task_items = [(self.new, "plus"), (self.edit, "edit"), (self.tick, "check"), (self.remove, "trash"), (self.up, "arrow_up"),
                      (self.down, "arrow_down"), (self.clear, "list_check")]
        edit_items = [(self.undo.undo_action, "undo"), (self.undo.redo_action, "redo")]
        menu = window.MenuBar(self.root)
        menu.pack(fill="x")
        menu.add_menu("&Task", [window.ActionItem(item, icon) for item, icon in task_items])
        menu.add_menu("&Edit", [window.ActionItem(item, icon) for item, icon in edit_items])
        self.palette = navigation.CommandPalette(self.root, [
            navigation.Command(actions.split_caption(item.text)[0].rstrip("."), lambda item=item: self.run(item), icon,
                               actions.describe_shortcut(item.shortcut), group)
            for group, items in (("Task", task_items), ("Edit", edit_items)) for item, icon in items
        ] + [navigation.Command(f"Show {name.lower()} tasks", lambda name=name: self.choose_filter(name), "filter", group="View") for name in FILTERS])

    def run(self, action: actions.Action) -> None:
        """Run an action from the palette, which also lists the ones that cannot run now."""
        if not action.invoke():
            self.toast.warning("Nothing to undo or redo." if action in (self.undo.undo_action, self.undo.redo_action)
                               else "No task is finished." if action is self.clear else "Select a task first.")

    # -- what the window shows ------------------------------------------------------------------

    def show(self) -> None:
        for row in self.list.body.winfo_children():
            row.destroy()
        self.markers = {}
        colours = look.colours(self.root)
        wanted = self.filter.value
        for index, task in enumerate(self.tasks):
            if wanted == "All" or (wanted == "Done") == task["done"]:
                self.add_row(index, task, colours)
        if not self.markers:
            cards.EmptyState(self.list.body, "list_check", "No tasks here", "Write one above and press Enter." if wanted != "Done" else "Tick a task off and it shows here.").pack(pady=4 * self.gap)
        done = sum(task["done"] for task in self.tasks)
        self.count.configure(text=f"{len(self.tasks) - done} open, {done} done")
        self.list.refresh()
        self.select(self.selected if self.selected in self.markers else None)

    def add_row(self, index: int, task: Task, colours: dict[str, str]) -> None:
        surface = look.ground(self.root, colours)
        row = tk.Frame(self.list.body, background=surface)
        row.pack(fill="x")
        self.markers[index] = tk.Frame(row, width=look.px(row, 3), background=surface)
        self.markers[index].pack(side="left", fill="y")
        handle = tk.Label(row, image=icons.image(row, "menu", look.px(row, 16), colours["text_muted"]), background=surface, cursor="fleur", padx=self.gap)
        handle.pack(side="left", padx=self.gap // 2)
        box = toggles.Checkbox(row, checked=task["done"])
        box.pack(side="left")
        box.on_change = lambda _value: self.toggle(index)
        press.IconButton(row, "trash", lambda: self.delete(index), tooltip="Delete").pack(side="right")
        press.IconButton(row, "edit", lambda: self.edit_task(index), tooltip="Edit").pack(side="right")
        label = tk.Label(row, text=task["text"], anchor="w", background=surface, pady=self.gap, font=self.struck if task["done"] else "TkDefaultFont",
                         foreground=colours["text_muted" if task["done"] else "text"])
        label.pack(side="left", fill="x", expand=True)
        for part in (row, label):
            part.bind("<Button-1>", lambda _event: self.select(index))
            part.bind("<Double-Button-1>", lambda _event: self.edit_task(index))
        # The handle is what is dragged and the whole row is where a task can be dropped; the position travels as text.
        source = dnd.DragSource(row, source=handle)
        source.dragged = lambda dragged, _event: setattr(dragged, "data", str(index))
        target = dnd.DropTarget(row, attach_to=row, accepts="text", os_drop=False)
        target.dropped = lambda _target, data, _kind: self.move(int(data), index) if str(data).isdigit() else None

    def select(self, index: int | None) -> None:
        self.selected = index
        colours = look.colours(self.root)
        for position, marker in self.markers.items():
            marker.configure(background=colours["accent"] if position == index else look.ground(self.root, colours))
        chosen = index is not None
        for action in (self.edit, self.tick, self.remove):
            action.enabled = chosen
        self.tick.text = "&Mark as open" if chosen and self.tasks[index]["done"] else "&Mark as done"
        self.up.enabled, self.down.enabled = chosen and index > 0, chosen and index < len(self.tasks) - 1
        self.clear.enabled = any(task["done"] for task in self.tasks)

    def refuse(self, reason: str) -> None:
        self.note.configure(text=reason)
        self.entry.invalid = bool(reason)

    def filter_chosen(self, name: str) -> None:
        self.settings["filter"] = name
        self.show()

    def choose_filter(self, name: str) -> None:
        self.filter.value = name
        self.filter_chosen(name)

    # -- changes, each one undo step ----------------------------------------------------------

    def change(self, name: str, tasks: list[Task], selected: int | None) -> None:
        before, chosen = self.tasks, self.selected
        self.undo.execute(name, do=lambda: self.put(tasks, selected), undo=lambda: self.put(before, chosen))

    def put(self, tasks: list[Task], selected: int | None) -> None:
        self.tasks, self.selected = tasks, selected
        self.settings["tasks"] = tasks
        try:
            self.settings.save()  # now, and not a moment later as the settings do by themselves: a list that is not kept must be said
        except OSError as error:
            self.toast.error(f"The list could not be saved: {error}")
        self.show()

    def add(self) -> None:
        text = " ".join(self.entry.value.split())
        if not text or len(text) > LONGEST:
            self.refuse("A task needs some text." if not text else f"A task has at most {LONGEST} characters, this one has {len(text)}.")
            self.entry.focus_set()
            return
        self.entry.value = ""
        self.change("Add task", [*self.tasks, {"text": text, "done": False}], len(self.tasks))

    def edit_task(self, index: int | None = None) -> None:
        index = self.selected if index is None else index
        self.select(index)
        asked = dialogs.InputDialog(self.root, title="Edit task", prompt="Task:", initial=self.tasks[index]["text"], required=True).execute()
        text = " ".join(str(asked or "").split())
        if len(text) > LONGEST:
            self.toast.warning(f"A task has at most {LONGEST} characters, so this one was left as it was.")
        elif text and text != self.tasks[index]["text"]:
            self.change("Edit task", [*self.tasks[:index], {**self.tasks[index], "text": text}, *self.tasks[index + 1:]], index)

    def toggle(self, index: int | None = None) -> None:
        index = self.selected if index is None else index
        task = self.tasks[index]
        self.change("Reopen task" if task["done"] else "Finish task", [*self.tasks[:index], {**task, "done": not task["done"]}, *self.tasks[index + 1:]], index)

    def delete(self, index: int | None = None) -> None:
        index = self.selected if index is None else index
        name = self.tasks[index]["text"]
        self.change("Delete task", [*self.tasks[:index], *self.tasks[index + 1:]], None)
        self.toast.info(f"Deleted: {name}. Ctrl+Z brings it back.")

    def move(self, index: int, to: int) -> None:
        if index == to or not (0 <= index < len(self.tasks) and 0 <= to < len(self.tasks)):
            return
        tasks = [*self.tasks]
        tasks.insert(to, tasks.pop(index))
        self.change("Move task", tasks, to)

    def step(self, direction: int) -> None:
        """Move the selected task past its neighbour in the list as it is shown: a filter hides tasks in between."""
        shown = sorted(self.markers)
        place = shown.index(self.selected) + direction
        if 0 <= place < len(shown):
            self.move(self.selected, shown[place])

    def clear_done(self) -> None:
        finished = sum(task["done"] for task in self.tasks)
        self.change(f"Clear {finished} finished", [task for task in self.tasks if not task["done"]], None)


def main() -> None:
    root = tk.Tk()
    kit = theme.attach(root, {"mode": "system"})
    root.geometry(kit.size(620, 640))  # the settings put the window back where it was the last time
    root.todo = Todo(root, Path(settings.config_root()) / "tkraft-todo")  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
