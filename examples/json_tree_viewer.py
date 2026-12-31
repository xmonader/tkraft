"""A JSON viewer: edit JSON on the left, see its tree on the right, and click a value for its path.

    python examples/json_tree_viewer.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import codeview, panes, press, theme, tree, window

SAMPLE = """{
  "name": "TKraft",
  "components": 238,
  "modern": true,
  "license": null,
  "tags": ["tkinter", "standard library", "desktop"],
  "maintainer": {
    "name": "Ada",
    "contact": {"email": "ada@example.com"}
  }
}"""
MAX_NODES = 1000  # values shown in the tree; more than this is cut off
PREVIEW = 60  # characters of a value in the tree column
DETAIL = 600  # characters of the selected value at the bottom
COLUMNS = (
    {"key": "type", "heading": "Type", "width": 90},
    {"key": "preview", "heading": "Value", "width": 260},
)


def json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def preview(value: Any) -> str:
    """A short text for the Value column."""
    if isinstance(value, dict):
        return f"{len(value)} key{'s' if len(value) != 1 else ''}"
    if isinstance(value, list):
        return f"{len(value)} item{'s' if len(value) != 1 else ''}"
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= PREVIEW else text[: PREVIEW - 3] + "..."


def child_path(parent: str, key: Any, in_object: bool) -> str:
    """The path of a child: ``$.name`` where the key is a name, ``$["a b"]`` or ``$[0]`` otherwise."""
    if not in_object:
        return f"{parent}[{key}]"
    return f"{parent}.{key}" if key.isidentifier() else f"{parent}[{json.dumps(key, ensure_ascii=False)}]"


def build_tree(shown: tree.DataTree, data: Any, limit: int = MAX_NODES) -> tuple[dict[str, tuple[str, Any]], int, bool]:
    """Fill ``shown`` from ``data``, a value before the ones under it, stopping at ``limit`` nodes.

    Returns the path and value of each node id, how many nodes were added, and whether some were left out.
    """
    limit = max(1, int(limit))
    shown.clear()
    paths: dict[str, tuple[str, Any]] = {}
    root = shown.add("", "$", {"type": json_type(data), "preview": preview(data)}, open=True)
    paths[root] = ("$", data)
    count, truncated = 1, False
    waiting: list[tuple[str, str, Any, int]] = [(root, "$", data, 0)]
    while waiting and not truncated:
        parent_id, parent_path, value, depth = waiting.pop()
        in_object = isinstance(value, dict)
        if not in_object and not isinstance(value, list):
            continue
        items = list(value.items()) if in_object else list(enumerate(value))
        for key, child in items:
            if count >= limit:
                truncated = True
                break
            path = child_path(parent_path, key, in_object)
            label = str(key) if in_object else f"[{key}]"
            container = isinstance(child, (dict, list))
            node = shown.add(parent_id, label, {"type": json_type(child), "preview": preview(child)}, open=container and depth < 1)
            paths[node] = (path, child)
            count += 1
            if container:
                waiting.append((node, path, child, depth + 1))
    return paths, count, truncated


def reject_constant(name: str) -> Any:
    """NaN and Infinity are Python's own; JSON does not have them."""
    raise ValueError(f"{name} is not JSON")


class JsonTreeViewer:
    """The window: the editor, the tree, the path of the chosen value and the status line."""

    def __init__(self, root: tk.Tk, text: str = SAMPLE) -> None:
        self.root = root
        self.max_nodes = MAX_NODES
        self.paths: dict[str, tuple[str, Any]] = {}
        self.parsed: Any = None
        self.valid = False
        px = theme.attach(root, {"mode": "system"}).px
        self.app = window.AppWindow(root, "JSON tree viewer", size=(1120, 700), min_size=(720, 460))
        pad = px(10)
        body = ttk.Frame(self.app.body, padding=(pad, pad, pad, pad))
        body.pack(fill="both", expand=True)
        top = ttk.Frame(body)
        top.pack(fill="x", pady=(0, px(6)))
        self.status = ttk.Label(top, text="", style="Muted.TLabel")
        self.status.pack(side="left")
        self.format_button = press.Button(top, "Format", self.format_json, icon="indent")
        self.format_button.pack(side="right")

        split = panes.Panes(body)
        split.pack(fill="both", expand=True)
        left = ttk.Frame(split, padding=(0, 0, pad, 0))
        ttk.Label(left, text="JSON", style="Muted.TLabel").pack(anchor="w", pady=(0, px(4)))
        self.editor = codeview.CodeEditor(left, value=text, highlighter=codeview.JSON, folder=None, completer=None)
        self.editor.pack(fill="both", expand=True)
        self.editor.on_change = lambda _source: self.parse()
        right = ttk.Frame(split, padding=(pad, 0, 0, 0))
        ttk.Label(right, text="Tree", style="Muted.TLabel").pack(anchor="w", pady=(0, px(4)))
        self.tree = tree.DataTree(right, columns=COLUMNS, selectmode="browse")
        self.tree.on_select = self.selected
        self.tree.pack(fill="both", expand=True)
        self.detail = ttk.Label(right, text="Select a value to see its path and contents.", style="Muted.TLabel")
        self.detail.pack(fill="x", pady=(px(6), 0))
        self.detail.bind("<Configure>", lambda event: self.detail.configure(wraplength=event.width))
        split.add_pane(left, weight=1, minsize=px(260))
        split.add_pane(right, weight=1, minsize=px(260))
        self.parse()

    def parse(self) -> bool:
        """Read the editor as JSON, fill the tree or mark the error. Returns whether the JSON is valid."""
        source = self.editor.value
        try:
            data = json.loads(source, parse_constant=reject_constant)
        except json.JSONDecodeError as error:
            self._invalid(f"Line {error.lineno}, column {error.colno}: {error.msg}", error.lineno, max(0, error.colno - 1), error.msg)
            return False
        except RecursionError:
            self._invalid("This JSON is nested too deeply to show.", 1, 0, "Nested too deeply")
            return False
        except ValueError as error:
            self._invalid(str(error), 1, 0, str(error))
            return False
        self.parsed, self.valid = data, True
        self.editor.clear_markers()
        self.paths, count, truncated = build_tree(self.tree, data, self.max_nodes)
        self.detail.configure(text="Select a value to see its path and contents.")
        note = f"Valid JSON, {count:,} value{'s' if count != 1 else ''}"
        if truncated:
            note += f" (first {self.max_nodes:,} shown)"
        self.status.configure(text=note)
        return True

    def _invalid(self, status: str, line: int, column: int, message: str) -> None:
        self.parsed, self.valid = None, False
        self.paths = {}
        self.tree.clear()
        self.editor.set_markers([codeview.Marker(line, column, None, "error", message)])
        self.detail.configure(text="Select a value to see its path and contents.")
        self.status.configure(text=status)

    def selected(self, chosen: list[str]) -> None:
        if not chosen or chosen[0] not in self.paths:
            self.detail.configure(text="Select a value to see its path and contents.")
            return
        path, value = self.paths[chosen[0]]
        shown = json.dumps(value, ensure_ascii=False)
        if len(shown) > DETAIL:
            shown = shown[: DETAIL - 3] + "..."
        self.detail.configure(text=f"{path} = {shown}")

    def format_json(self) -> bool:
        """Indent a valid document; invalid JSON and text that is already indented stay as they are."""
        if not self.valid:
            return False
        formatted = json.dumps(self.parsed, indent=2, ensure_ascii=False)
        if formatted != self.editor.value:
            self.editor.value = formatted
            self.parse()
        return True


def main() -> None:
    root = tk.Tk()
    root.json_viewer = JsonTreeViewer(root)  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
