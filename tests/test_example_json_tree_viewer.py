"""The JSON tree viewer example: parsing, paths, the kinds of values, errors, the node limit and formatting."""

import json
import runpy
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
EXAMPLE = EXAMPLES / "json_tree_viewer.py"


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


@pytest.fixture
def app(tk_root: tk.Tk, errors: list[Any]) -> Any:
    program = runpy.run_path(str(EXAMPLE), run_name="example")
    made = program["JsonTreeViewer"](tk_root)
    tk_root.deiconify()
    tk_root.update()
    return made


def by_path(app: Any, path: str) -> str:
    return next(iid for iid, (found, _value) in app.paths.items() if found == path)


def texts(app: Any, parent: str = "") -> list[str]:
    return [app.tree.get(iid)["text"] for iid in app.tree.child_ids(parent)]


def values(app: Any, path: str) -> dict[str, Any]:
    return app.tree.get(by_path(app, path))["values"]


def load(app: Any, text: str) -> bool:
    app.editor.value = text
    return app.parse()


def test_the_sample_is_valid_and_its_tree_shows_every_value(app: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    assert app.valid and app.parsed == json.loads(app.editor.value)
    root = app.tree.child_ids("")[0]
    assert app.tree.get(root)["text"] == "$" and app.tree.get(root)["values"] == {"type": "object", "preview": "6 keys"}
    assert texts(app, root) == ["name", "components", "modern", "license", "tags", "maintainer"]
    assert str(app.status.cget("text")) == "Valid JSON, 13 values"
    assert app.editor.markers == []
    assert values(app, "$.name") == {"type": "string", "preview": '"TKraft"'}
    assert values(app, "$.components") == {"type": "number", "preview": "238"}
    assert values(app, "$.modern") == {"type": "boolean", "preview": "true"}
    assert values(app, "$.license") == {"type": "null", "preview": "null"}
    assert values(app, "$.tags") == {"type": "array", "preview": "3 items"}
    assert values(app, "$.maintainer.contact.email") == {"type": "string", "preview": '"ada@example.com"'}

    app.tree.select(by_path(app, "$.maintainer.contact.email"))
    tk_root.update()
    assert str(app.detail.cget("text")) == '$.maintainer.contact.email = "ada@example.com"'
    app.tree.select(by_path(app, "$.components"))
    tk_root.update()
    assert str(app.detail.cget("text")) == "$.components = 238"
    assert errors == []


def test_odd_keys_arrays_and_nested_values_get_useful_paths(app: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    text = '{"a b": [10, {"c": false}], "ok": "line\\nbreak", "": null, "big": "' + "x" * 100 + '"}'
    assert load(app, text)
    root = app.tree.child_ids("")[0]
    assert texts(app, root) == ["a b", "ok", "", "big"]
    assert app.tree.get(root)["values"]["preview"] == "4 keys"
    assert by_path(app, '$["a b"][0]') and by_path(app, '$["a b"][1].c') and by_path(app, "$.ok") and by_path(app, '$[""]')
    assert values(app, '$["a b"][1].c') == {"type": "boolean", "preview": "false"}
    assert values(app, "$.ok") == {"type": "string", "preview": '"line\\nbreak"'}
    assert values(app, "$.big")["preview"].endswith("...") and len(values(app, "$.big")["preview"]) == 60
    app.tree.select(by_path(app, '$["a b"][0]'))
    tk_root.update()
    assert str(app.detail.cget("text")) == '$["a b"][0] = 10'

    assert load(app, '{"empty": {}, "list": []}')
    assert values(app, "$.empty") == {"type": "object", "preview": "0 keys"}
    assert values(app, "$.list") == {"type": "array", "preview": "0 items"}
    assert app.tree.child_ids(by_path(app, "$.empty")) == [] and app.tree.child_ids(by_path(app, "$.list")) == []
    assert errors == []


def test_broken_json_is_marked_and_a_valid_document_clears_the_mark(app: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    assert not load(app, '{\n  "a": 1,\n  "b": ')
    assert app.tree.child_ids("") == [] and not app.valid and app.parsed is None
    assert "Line 3, column" in str(app.status.cget("text"))
    marker = app.editor.markers[0]
    assert marker.line == 3 and marker.kind == "error" and marker.message
    assert "Select a value" in str(app.detail.cget("text"))

    assert not load(app, '{"x": NaN}')
    assert "NaN is not JSON" in str(app.status.cget("text")) and app.editor.markers[0].line == 1
    assert not load(app, '{"x": Infinity}') and "Infinity is not JSON" in str(app.status.cget("text"))
    assert not load(app, '{"a": 1,}') and app.editor.markers and app.tree.child_ids("") == []

    assert load(app, '{"a": [1, 2]}')
    assert app.valid and app.editor.markers == [] and str(app.status.cget("text")) == "Valid JSON, 4 values"
    assert texts(app, app.tree.child_ids("")[0]) == ["a"]
    assert errors == []


def test_too_many_values_are_cut_off_and_the_limit_is_said(app: Any, tk_root: tk.Tk) -> None:
    app.max_nodes = 4
    assert load(app, '{"a": 1, "b": 2, "c": 3, "d": 4, "e": 5}')
    assert len(app.paths) == 4 and len(app.tree.child_ids(app.tree.child_ids("")[0])) == 3
    assert str(app.status.cget("text")) == "Valid JSON, 4 values (first 4 shown)"

    app.max_nodes = 1000
    assert load(app, '{"a": 1, "b": 2, "c": 3, "d": 4, "e": 5}')
    assert len(app.paths) == 6 and str(app.status.cget("text")) == "Valid JSON, 6 values"
    assert texts(app, by_path(app, "$")) == ["a", "b", "c", "d", "e"]


def test_deep_nesting_is_shown_up_to_the_limit_and_recursion_is_said_so(app: Any, tk_root: tk.Tk, errors: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    deep = "[" * 5000 + "]" * 5000
    assert load(app, deep)
    assert len(app.paths) == 1000 and str(app.status.cget("text")) == "Valid JSON, 1,000 values (first 1,000 shown)"

    def too_deep(*_args: Any, **_options: Any) -> Any:
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(json, "loads", too_deep)
    assert not load(app, "[]")
    assert "nested too deeply" in str(app.status.cget("text")) and app.tree.child_ids("") == []
    assert errors == []


def test_formatting_only_changes_valid_json(app: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    assert load(app, '{"word":"café","n":1}')
    assert app.format_json() and app.editor.value == '{\n  "word": "café",\n  "n": 1\n}'
    assert app.valid and app.tree.child_ids("") and str(app.status.cget("text")) == "Valid JSON, 3 values"
    assert app.format_json() and app.editor.value == '{\n  "word": "café",\n  "n": 1\n}', "already formatted stays the same"

    broken = '{"word": "café"'
    assert not load(app, broken)
    assert app.format_json() is False and app.editor.value == broken and not app.valid
    assert errors == []


def test_the_main_window_opens_with_the_sample(run_example) -> None:
    def use(root: tk.Tk) -> None:
        app = root.json_viewer
        assert app.valid and app.tree.child_ids("") and str(app.status.cget("text")).startswith("Valid JSON,")

    run_example("json_tree_viewer", use)
