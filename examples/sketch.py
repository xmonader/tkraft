"""A drawing program: a menu bar and a toolbar with shared actions, undo and redo, a colour dialog, a slider, and files as JSON and SVG.

    python examples/sketch.py [folder]    # where the file dialogs start; the current folder without one
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import filedialog

from tkraft import actions, buttons, choosers, dialogs, look, slider, theme, toast, undo, window
from tkraft.navigation import MenuItem

TOOLS = {"Pen": "freehand", "Line": "line", "Rectangle": "rectangle", "Ellipse": "ellipse"}
PAPER, INK = "#ffffff", "#1f2933"
THINNEST, THICKEST = 1, 24
Shape = dict[str, Any]  # kind, points (x, y, x, y, ...), colour and width


def checked(shape: Any) -> Shape:
    """One shape as a file gives it, or a ValueError that says what is wrong with it."""
    if not isinstance(shape, dict) or shape.get("kind") not in TOOLS.values():
        raise ValueError(f"a shape is one of {', '.join(TOOLS.values())}")
    points, colour, width = shape.get("points"), shape.get("colour"), shape.get("width")
    if not isinstance(points, list) or len(points) < 4 or len(points) % 2 or not all(type(number) in (int, float) for number in points):
        raise ValueError("the points of a shape are two or more pairs of numbers")
    if shape["kind"] != "freehand" and len(points) != 4:
        raise ValueError(f"a {shape['kind']} has two corners")
    if not isinstance(colour, str) or not re.fullmatch("#[0-9a-fA-F]{6}", colour):
        raise ValueError("a colour is written as #rrggbb")
    if type(width) is not int or not THINNEST <= width <= THICKEST:
        raise ValueError(f"a stroke is {THINNEST} to {THICKEST} pixels wide")
    return {"kind": shape["kind"], "points": points, "colour": colour, "width": width}


def svg_of(shapes: list[Shape], width: int, height: int) -> str:
    """The drawing as an SVG document of ``width`` x ``height`` pixels."""
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             f'  <rect width="{width}" height="{height}" fill="{PAPER}"/>']
    for shape in shapes:
        points, stroke = shape["points"], f'fill="none" stroke="{shape["colour"]}" stroke-width="{shape["width"]}"'
        left, top, right, bottom = min(points[0::2]), min(points[1::2]), max(points[0::2]), max(points[1::2])
        if shape["kind"] == "rectangle":
            parts.append(f'  <rect x="{left:g}" y="{top:g}" width="{right - left:g}" height="{bottom - top:g}" {stroke}/>')
        elif shape["kind"] == "ellipse":
            parts.append(f'  <ellipse cx="{(left + right) / 2:g}" cy="{(top + bottom) / 2:g}" rx="{(right - left) / 2:g}" ry="{(bottom - top) / 2:g}" {stroke}/>')
        else:
            pairs = " ".join(f"{x:g},{y:g}" for x, y in zip(points[0::2], points[1::2]))
            parts.append(f'  <polyline points="{pairs}" {stroke} stroke-linecap="round" stroke-linejoin="round"/>')
    return "\n".join([*parts, "</svg>", ""])


class Sketch:
    def __init__(self, root: tk.Tk, folder: Path) -> None:
        self.root, self.folder = root, folder
        self.path: Path | None = None
        self.shapes: list[Shape] = []
        self.colour, self.stroke = INK, 3
        self.draft: Shape | None = None  # the shape under the pointer while the button is down
        self.app = window.AppWindow(root, "Sketch", size=(1000, 680), min_size=(640, 420), on_close=self.may_discard)
        self.toast = toast.Toast(root, margin=48)  # above the status bar
        self.history = undo.UndoManager(root, bind_keys=False)  # the two actions below bring the keys
        self.undo_action = actions.Action(root, "Undo", shortcut="<Control-z>")
        self.redo_action = actions.Action(root, "Redo", shortcut="<Control-y>")
        self.history.undo_action, self.history.redo_action = self.undo_action, self.redo_action
        self.history.changed = lambda _history: self.show_state()
        self.tool = tk.StringVar(root, "Pen")
        self.build_menus()
        self.build_toolbar()
        self.canvas = tk.Canvas(self.app.body, background=PAPER, highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True, padx=look.px(root, 12), pady=look.px(root, 12))
        for sequence, handler in (("<ButtonPress-1>", self.begin), ("<B1-Motion>", self.stretch), ("<ButtonRelease-1>", self.finish)):
            self.canvas.bind(sequence, handler)
        self.count = self.app.status_bar.add_panel("", width="stretch")
        self.name = self.app.status_bar.add_panel("")
        self.show_state()

    # -- the parts of the window ---------------------------------------------------------------------------------

    def build_menus(self) -> None:
        bar = self.app.menu_bar
        bar.add_menu("&File", [MenuItem("New", self.new, icon="file", shortcut="Ctrl+N"), MenuItem("Open...", self.open, icon="folder", shortcut="Ctrl+O"),
                               MenuItem("Save", self.save, icon="save", shortcut="Ctrl+S"), MenuItem("Save as...", self.save_as, shortcut="Ctrl+Shift+S"),
                               MenuItem("Export as SVG...", self.export, icon="download", shortcut="Ctrl+E"), "-", MenuItem("Quit", self.app.close, shortcut="Ctrl+Q")])
        bar.add_menu("&Edit", [window.ActionItem(self.undo_action, icon="undo"), window.ActionItem(self.redo_action, icon="redo"), "-",
                               MenuItem("Clear", self.clear, icon="trash", danger=True)])
        bar.add_menu("&Tool", [window.RadioItem(name, lambda: self.choose_tool(self.tool.get()), shortcut=f"Ctrl+{number}", variable=self.tool, value=name)
                               for number, name in enumerate(TOOLS, 1)])

    def build_toolbar(self) -> None:
        bar = self.app.toolbar

        def px(value: int) -> int:  # design pixels as pixels of this screen
            return look.px(self.root, value)

        bar.add_button("folder", "Open", self.open)
        bar.add_button("save", "Save", self.save)
        bar.add_separator()
        self.undo_button = bar.add_button("undo", command=self.undo_action.invoke, tooltip="Undo (Ctrl+Z)")
        self.redo_button = bar.add_button("redo", command=self.redo_action.invoke, tooltip="Redo (Ctrl+Y)")
        bar.add_separator()
        self.tools = buttons.ButtonGroup(bar, items=list(TOOLS), value=self.tool.get(), width=px(360))
        self.tools.on_change = self.choose_tool
        bar.add_widget(self.tools)
        bar.add_separator()
        bar.add_button("edit", "Colour", self.choose_colour)
        self.swatch = tk.Frame(bar, width=px(22), height=px(22), background=self.colour, highlightthickness=1, highlightbackground=look.colours(bar)["border"])
        bar.add_widget(self.swatch)
        bar.add_separator()
        self.thickness = slider.Slider(bar, THINNEST, THICKEST, self.stroke, show_value=True, width=px(170))
        self.thickness.on_change = lambda value: setattr(self, "stroke", int(value))
        bar.add_widget(self.thickness)

    def show_state(self) -> None:
        """The window follows the drawing: the buttons of undo and redo, the title and the status bar."""
        self.undo_button.set_enabled(self.history.can_undo)
        self.redo_button.set_enabled(self.history.can_redo)
        self.count.text = f"{len(self.shapes)} shape{'' if len(self.shapes) == 1 else 's'}" if self.shapes else "Drag on the paper to draw"
        self.name.text = self.path.name if self.path else "Not saved yet"

    def choose_tool(self, name: str) -> None:
        self.tool.set(name)
        self.tools.value = name

    def choose_colour(self) -> None:
        colour = choosers.ColorDialog(self.root, "Stroke colour", initialcolor=self.colour).execute()
        if colour:
            self.colour = colour
            self.swatch.configure(background=colour)

    # -- drawing -------------------------------------------------------------------------------------------------

    def paint(self) -> None:
        self.canvas.delete("all")
        for shape in [*self.shapes, *([self.draft] if self.draft else [])]:
            if shape["kind"] in ("freehand", "line"):
                self.canvas.create_line(*shape["points"], fill=shape["colour"], width=shape["width"], capstyle="round", joinstyle="round")
            else:
                make = self.canvas.create_rectangle if shape["kind"] == "rectangle" else self.canvas.create_oval
                make(*shape["points"], outline=shape["colour"], width=shape["width"])

    def begin(self, event: tk.Event) -> None:
        self.draft = {"kind": TOOLS[self.tool.get()], "points": [event.x, event.y, event.x, event.y], "colour": self.colour, "width": self.stroke}

    def stretch(self, event: tk.Event) -> None:
        if self.draft is None:
            return
        if self.draft["kind"] == "freehand":
            self.draft["points"] += [event.x, event.y]
        else:
            self.draft["points"][2:] = [event.x, event.y]
        self.paint()

    def finish(self, _event: tk.Event) -> None:
        shape, self.draft = self.draft, None
        if shape is None:
            return
        points = shape["points"]
        if shape["kind"] == "freehand":
            del points[2:4]  # the second point was a copy of the first, for the shapes with two corners
        if len(points) < 4 or (max(points[0::2]) - min(points[0::2]) < 2 and max(points[1::2]) - min(points[1::2]) < 2):
            self.paint()
            self.app.status_bar.show_message("A click draws nothing: hold the button and move")
            return
        self.change(f"Draw {shape['kind']}", [*self.shapes, shape])

    def change(self, name: str, shapes: list[Shape]) -> None:
        """Replace the shapes in a step that can be undone."""
        before = self.shapes

        def put(these: list[Shape]) -> None:
            self.shapes = these
            self.app.modified = True
            self.paint()

        self.history.execute(name, do=lambda: put(shapes), undo=lambda: put(before))

    def clear(self) -> None:
        if self.shapes:
            self.change("Clear", [])

    # -- files ---------------------------------------------------------------------------------------------------

    def may_discard(self) -> bool:
        return not self.app.modified or dialogs.confirm(self.root, "Discard the changes?", "The drawing has changes that are not saved.", ok="Discard", danger=True)

    def start(self, shapes: list[Shape], path: Path | None) -> None:
        """Show another drawing. What was undone and done belongs to the old one."""
        self.shapes, self.path = shapes, path
        self.history.clear()
        self.app.modified = False
        self.paint()
        self.show_state()

    def new(self) -> None:
        if self.may_discard():
            self.start([], None)

    def open(self) -> None:
        if not self.may_discard():
            return
        chosen = dialogs.OpenDialog(self.root, "Open a drawing", ("Drawings|*.json", "All files|*.*"), initialdir=str(self.folder)).execute()
        if chosen:
            self.read(Path(chosen))

    def read(self, path: Path) -> bool:
        try:
            content = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(content, dict) or not isinstance(content.get("shapes"), list):
                raise ValueError("it holds no list of shapes")
            shapes = [checked(shape) for shape in content["shapes"]]
        except (OSError, ValueError, RecursionError) as error:  # a JSONDecodeError and a UnicodeDecodeError are ValueErrors
            self.toast.error(f"{path.name} is not a drawing that can be opened: {error}")
            return False
        self.start(shapes, path)
        return True

    def save(self) -> bool:
        return self.write(self.path) if self.path else self.save_as()

    def save_as(self) -> bool:
        chosen = filedialog.asksaveasfilename(parent=self.root, title="Save the drawing", defaultextension=".json", initialdir=str(self.folder),
                                              initialfile=self.path.name if self.path else "drawing.json", filetypes=[("Drawings", "*.json")])
        return bool(chosen) and self.write(Path(chosen))

    def write(self, path: Path) -> bool:
        try:
            path.write_text(json.dumps({"shapes": self.shapes}, indent=1) + "\n", encoding="utf-8")
        except OSError as error:
            self.toast.error(f"{path.name} cannot be saved: {error.strerror or error}")
            return False
        self.path, self.app.modified = path, False
        self.show_state()
        self.app.status_bar.show_message(f"Saved {path.name}")
        return True

    def export(self) -> bool:
        if not self.shapes:
            self.toast.warning("There is nothing to export: the drawing is empty")
            return False
        chosen = filedialog.asksaveasfilename(parent=self.root, title="Export as SVG", defaultextension=".svg", initialdir=str(self.folder),
                                              initialfile=f"{self.path.stem if self.path else 'drawing'}.svg", filetypes=[("SVG pictures", "*.svg")])
        if not chosen:
            return False
        try:
            Path(chosen).write_text(svg_of(self.shapes, self.canvas.winfo_width(), self.canvas.winfo_height()), encoding="utf-8")
        except OSError as error:
            self.toast.error(f"{Path(chosen).name} cannot be saved: {error.strerror or error}")
            return False
        self.app.status_bar.show_message(f"Exported {Path(chosen).name}")
        return True


def main() -> None:
    root = tk.Tk()
    theme.attach(root, {"mode": "system"})
    root.sketch = Sketch(root, Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd())  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
