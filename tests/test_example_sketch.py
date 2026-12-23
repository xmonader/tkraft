"""The drawing program of the examples, driven with the mouse and the keyboard."""

import json
import runpy
import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from typing import Any
from xml.etree import ElementTree

import pytest

from driving import widgets
from tkraft import choosers, dialogs
from tkraft.overlay import FlatButton

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "sketch.py"
SVG = "{http://www.w3.org/2000/svg}"


class Desk:
    """The program, what it said in toasts, and the answers that its dialogs get."""

    def __init__(self, root: tk.Tk, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.root, self.said, self.errors = root, [], []
        self.save_as: Any = None  # the path the next save dialog answers with; None is Cancel
        self.opened: Any = None
        self.discard = False
        self.asked: list[str] = []
        monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: self.errors.append(error))
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **_options: str(self.save_as or ""))
        monkeypatch.setattr(dialogs.OpenDialog, "execute", lambda _dialog: str(self.opened) if self.opened else None)
        monkeypatch.setattr(dialogs, "confirm", lambda _root, message, *_text, **_options: bool(self.asked.append(message)) or self.discard)
        program = runpy.run_path(str(EXAMPLE), run_name="example")
        program["theme"].attach(root, {"mode": "light"})
        self.app = program["Sketch"](root, folder)
        self.app.toast.show = lambda text, kind="info", **_options: self.said.append((kind, text))
        root.deiconify()
        root.update()
        self.app.canvas.focus_force()
        root.update()

    def drag(self, *points: tuple[int, int]) -> None:
        canvas = self.app.canvas
        canvas.event_generate("<ButtonPress-1>", x=points[0][0], y=points[0][1])
        for x, y in points[1:]:
            canvas.event_generate("<B1-Motion>", x=x, y=y, state=0x100)
        canvas.event_generate("<ButtonRelease-1>", x=points[-1][0], y=points[-1][1], state=0x100)
        self.root.update()

    def key(self, sequence: str) -> None:
        self.app.canvas.event_generate(sequence)
        self.root.update()

    def tool(self, name: str) -> None:
        """Click one of the tools, which share the width of their group."""
        group = self.app.tools
        x = int(group.winfo_width() * (group.items.index(name) + 0.5) / len(group.items))
        for sequence in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            group.event_generate(sequence, x=x, y=group.winfo_height() // 2)
        self.root.update()

    def press(self, text: str) -> None:
        next(w for w in widgets(self.root) if isinstance(w, FlatButton) and w.text == text and w.winfo_ismapped()).invoke()
        self.root.update()

    def drawn(self) -> list[tuple[str, list[float], str, float]]:
        """What is on the paper: the kind of each item, where it is, its colour and how thick it is."""
        canvas = self.app.canvas
        return [(canvas.type(item), canvas.coords(item), canvas.itemcget(item, "fill" if canvas.type(item) == "line" else "outline"), float(canvas.itemcget(item, "width")))
                for item in canvas.find_all()]


@pytest.fixture
def desk(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Desk:
    return Desk(tk_root, tmp_path, monkeypatch)


def test_sketch_draws_with_each_tool_in_the_chosen_colour_and_width(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    app = desk.app
    desk.drag((20, 30), (40, 60), (80, 50))
    assert desk.drawn() == [("line", [20.0, 30.0, 40.0, 60.0, 80.0, 50.0], "#1f2933", 3.0)]

    desk.tool("Line")
    assert app.tool.get() == "Line"
    monkeypatch.setattr(choosers.ColorDialog, "execute", lambda dialog: "#c0392b" if dialog.initialcolor == "#1f2933" else None)
    desk.press("Colour")
    assert app.colour == "#c0392b" and app.swatch.cget("background") == "#c0392b"
    desk.press("Colour")  # this time the dialog is cancelled
    assert app.colour == "#c0392b"
    app.thickness.focus_force()
    app.thickness.event_generate("<End>")
    desk.drag((100, 100), (150, 120), (200, 180))
    assert desk.drawn()[1] == ("line", [100.0, 100.0, 200.0, 180.0], "#c0392b", 24.0)

    app.thickness.event_generate("<Home>")
    desk.key("<Control-Key-3>")  # the rectangle, from the menu of the tools
    assert app.tool.get() == "Rectangle" and app.tools.value == "Rectangle"
    desk.drag((300, 200), (250, 120))
    desk.tool("Ellipse")
    desk.drag((300, 300), (400, 360))
    assert desk.drawn()[2:] == [("rectangle", [250.0, 120.0, 300.0, 200.0], "#c0392b", 1.0), ("oval", [300.0, 300.0, 400.0, 360.0], "#c0392b", 1.0)]
    assert [shape["kind"] for shape in app.shapes] == ["freehand", "line", "rectangle", "ellipse"]
    assert app.count.text == "4 shapes" and app.app.modified

    desk.drag((500, 300))  # a click
    desk.drag((500, 300), (501, 300))
    assert len(desk.drawn()) == 4 and app.count.shown == "A click draws nothing: hold the button and move"
    assert desk.errors == []


def test_sketch_undoes_and_redoes_and_refuses_when_there_is_nothing_left(desk: Desk) -> None:
    app = desk.app
    assert not app.undo_button.enabled and not app.redo_button.enabled and not app.undo_action.enabled
    desk.key("<Control-z>")
    app.undo_button.invoke()
    assert app.history.undo() is False and desk.drawn() == [] and app.count.text == "Drag on the paper to draw"

    desk.drag((10, 10), (60, 60))
    desk.tool("Rectangle")
    desk.drag((100, 100), (160, 140))
    assert len(desk.drawn()) == 2 and app.undo_button.enabled and app.undo_action.text == "Undo Draw rectangle"
    desk.key("<Control-z>")
    assert [kind for kind, *_rest in desk.drawn()] == ["line"] and app.redo_button.enabled and app.count.text == "1 shape"
    app.undo_button.invoke()
    assert desk.drawn() == [] and not app.undo_button.enabled
    desk.key("<Control-z>")  # nothing is left to undo
    assert desk.drawn() == [] and app.history.can_redo
    desk.key("<Control-y>")
    app.redo_button.invoke()
    assert [kind for kind, *_rest in desk.drawn()] == ["line", "rectangle"] and not app.redo_button.enabled
    desk.key("<Control-y>")  # and nothing to redo
    assert len(desk.drawn()) == 2

    edit = next(menu for menu in app.app.menu_bar.menus if menu.text == "&Edit")
    clear = next(item for item in edit.items if getattr(item, "text", "") == "Clear")
    clear.command()
    assert desk.drawn() == [] and app.undo_action.text == "Undo Clear"
    desk.key("<Control-z>")
    assert len(desk.drawn()) == 2
    desk.drag((200, 200), (220, 260))  # a new step ends what could be redone
    assert not app.history.can_redo and len(desk.drawn()) == 3
    assert desk.errors == []


def test_sketch_saves_opens_and_exports_a_drawing(desk: Desk, tmp_path: Path) -> None:
    app = desk.app
    desk.drag((20, 30), (40, 60), (80, 50))
    desk.tool("Ellipse")
    desk.drag((100, 100), (200, 160))
    desk.tool("Rectangle")
    desk.drag((300, 100), (360, 180))
    desk.press("Save")  # the dialog is cancelled
    assert app.app.modified and app.path is None and list(tmp_path.iterdir()) == []
    desk.save_as = tmp_path / "house.json"
    desk.press("Save")
    saved = json.loads((tmp_path / "house.json").read_text(encoding="utf-8"))
    assert saved == {"shapes": [
        {"kind": "freehand", "points": [20, 30, 40, 60, 80, 50], "colour": "#1f2933", "width": 3},
        {"kind": "ellipse", "points": [100, 100, 200, 160], "colour": "#1f2933", "width": 3},
        {"kind": "rectangle", "points": [300, 100, 360, 180], "colour": "#1f2933", "width": 3}]}
    assert not app.app.modified and app.name.text == "house.json" and app.count.shown == "Saved house.json"

    desk.save_as = tmp_path / "house.svg"
    desk.key("<Control-e>")
    picture = ElementTree.parse(tmp_path / "house.svg").getroot()
    assert picture.tag == f"{SVG}svg" and int(picture.get("width")) == app.canvas.winfo_width() > 400
    paper, line, ellipse, box = list(picture)
    assert paper.attrib == {"width": picture.get("width"), "height": picture.get("height"), "fill": "#ffffff"}
    assert line.tag == f"{SVG}polyline" and line.get("points") == "20,30 40,60 80,50" and line.get("stroke") == "#1f2933" and line.get("fill") == "none"
    assert ellipse.tag == f"{SVG}ellipse" and [ellipse.get(name) for name in ("cx", "cy", "rx", "ry", "stroke-width")] == ["150", "130", "50", "30", "3"]
    assert box.tag == f"{SVG}rect" and [box.get(name) for name in ("x", "y", "width", "height")] == ["300", "100", "60", "80"]

    before = desk.drawn()
    desk.key("<Control-n>")
    assert desk.drawn() == [] and app.path is None and not app.history.can_undo and app.name.text == "Not saved yet"
    desk.opened = tmp_path / "house.json"
    desk.press("Open")
    assert desk.drawn() == before and app.path == tmp_path / "house.json" and not app.app.modified and not app.history.can_undo
    desk.drag((400, 300), (460, 360))
    desk.key("<Control-s>")  # to the file it came from, without a dialog
    assert len(json.loads((tmp_path / "house.json").read_text(encoding="utf-8"))["shapes"]) == 4
    assert desk.asked == [] and desk.said == [] and desk.errors == []


def test_sketch_asks_before_it_drops_changes_and_refuses_files_it_cannot_read(desk: Desk, tmp_path: Path) -> None:
    app = desk.app
    desk.key("<Control-e>")
    assert desk.said == [("warning", "There is nothing to export: the drawing is empty")] and list(tmp_path.iterdir()) == []
    desk.drag((20, 30), (80, 50))
    desk.key("<Control-n>")
    assert desk.asked == ["Discard the changes?"] and len(desk.drawn()) == 1, "the answer was no"
    assert app.app.close() is False and app.canvas.winfo_exists()

    desk.discard = True
    good = {"kind": "line", "points": [1, 2, 30, 40], "colour": "#123456", "width": 2}
    broken = {
        "cut.json": '{"shapes": [',
        "list.json": "[1, 2, 3]",
        "kind.json": json.dumps({"shapes": [{**good, "kind": "star"}]}),
        "points.json": json.dumps({"shapes": [{**good, "points": [1, 2, "three", 4]}]}),
        "corners.json": json.dumps({"shapes": [{**good, "kind": "rectangle", "points": [1, 2, 3, 4, 5, 6]}]}),
        "colour.json": json.dumps({"shapes": [{**good, "colour": "red; rm -rf"}]}),
        "width.json": json.dumps({"shapes": [{**good, "width": 9000}]}),
        "missing.json": None,
    }
    for name, content in broken.items():
        if content is not None:
            (tmp_path / name).write_text(content, encoding="utf-8")
        desk.opened = tmp_path / name
        desk.press("Open")
        kind, said = desk.said[-1]
        assert kind == "error" and said.startswith(f"{name} is not a drawing that can be opened: "), name
        assert len(desk.drawn()) == 1 and app.path is None and app.app.modified, name
    assert len(desk.said) == 1 + len(broken)
    (tmp_path / "bytes.json").write_bytes(b"\xff\xfe\x00{")
    assert app.read(tmp_path / "bytes.json") is False and len(desk.drawn()) == 1

    (tmp_path / "good.json").write_text(json.dumps({"shapes": [good]}), encoding="utf-8")
    desk.opened = tmp_path / "good.json"
    desk.press("Open")
    assert desk.drawn() == [("line", [1.0, 2.0, 30.0, 40.0], "#123456", 2.0)] and app.name.text == "good.json"

    desk.drag((50, 50), (90, 90))
    desk.save_as = tmp_path / "no such folder" / "drawing.json"
    assert app.save_as() is False and desk.said[-1][1].startswith("drawing.json cannot be saved: ") and app.app.modified
    assert desk.errors == []
