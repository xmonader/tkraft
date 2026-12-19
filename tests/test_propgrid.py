"""PropertyGrid behaviour."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from test_controls_buttons import show
from tkraft import propgrid

# -- PropertyGrid -------------------------------------------------------------------------------------------------


FIELDS = [
    {"name": "title", "type": "text", "category": "General"},
    {"name": "pages", "type": "int", "category": "General"},
    {"name": "ratio", "type": "float", "category": "General"},
    {"name": "done", "type": "bool", "category": "Status"},
    {"name": "kind", "type": "choice", "choices": "memo,report", "category": "Status"},
    {"name": "id", "type": "int", "readonly": True, "category": "Status"},
    {"name": "day", "type": "date"},
    {"name": "colour", "type": "colour"},
    {"name": "face", "type": "font"},
]


def make_grid(root: tk.Tk, target: Any, **options: Any) -> propgrid.PropertyGrid:
    return show(root, propgrid.PropertyGrid(root, fields=FIELDS, target=target, **options), 340, 360)


RECORD = {"title": "Report", "pages": 12, "ratio": 1.5, "done": False, "kind": "memo", "id": 7, "day": "2024-02-29", "colour": "#2563eb", "face": "Sans 10"}


def test_edits_are_written_to_a_dict_with_the_right_types_and_reported(tk_root: tk.Tk) -> None:
    record = dict(RECORD)
    grid = make_grid(tk_root, record)
    seen: list[Any] = []
    grid.on_change = lambda name, value: seen.append((name, value))
    grid.set_value("pages", "40")
    grid.set_value("ratio", "2.25")
    grid.set_value("done", True)
    grid.set_value("kind", "report")
    grid.set_value("title", "Annual")
    assert record["pages"] == 40 and record["ratio"] == 2.25 and record["done"] is True
    assert record["kind"] == "report" and record["title"] == "Annual"
    assert seen == [("pages", 40), ("ratio", 2.25), ("done", True), ("kind", "report"), ("title", "Annual")]
    grid.set_value("title", "Annual")  # no change, no report
    assert len(seen) == 5


def test_edits_are_written_to_an_object(tk_root: tk.Tk) -> None:
    class Doc:
        title, pages, ratio, done, kind, id, day, colour, face = "T", 1, 0.5, False, "memo", 1, "2024-01-01", "#000000", "Sans 9"

    doc = Doc()
    grid = make_grid(tk_root, doc)
    grid.set_value("pages", 9)
    assert doc.pages == 9


@pytest.mark.parametrize(
    ("name", "bad", "message"),
    [("pages", "x", "not a whole number"), ("pages", "1.5", "not a whole number"), ("ratio", "nan", "finite"), ("ratio", "abc", "not a number"),
     ("kind", "memoir", "not one of"), ("day", "2024-13-40", "not a date"), ("colour", "red-ish", "not a colour")],
)
def test_a_bad_value_is_refused_reported_and_leaves_the_target_alone(tk_root: tk.Tk, name: str, bad: str, message: str) -> None:
    record = dict(RECORD)
    grid = make_grid(tk_root, record)
    problems: list[Any] = []
    changes: list[Any] = []
    grid.on_invalid = lambda field, text: problems.append((field, text))
    grid.on_change = lambda field, value: changes.append(field)
    grid.set_value(name, bad)
    assert record == RECORD and changes == []
    assert len(problems) == 1 and problems[0][0] == name and message in problems[0][1]
    assert grid.value[name] == RECORD[name] or str(grid.value[name]) == str(RECORD[name])


def test_a_read_only_field_and_a_disabled_grid_cannot_be_edited(tk_root: tk.Tk) -> None:
    record = dict(RECORD)
    grid = make_grid(tk_root, record)
    grid.set_value("id", 99)
    assert record["id"] == 7
    assert str(grid._rows["id"].editor.cget("state")) == "disabled"
    off = make_grid(tk_root, dict(RECORD), state="disabled")
    off.set_value("title", "x")
    assert off.value["title"] == "Report"


def test_the_grid_has_a_header_per_category_and_a_row_per_field(tk_root: tk.Tk) -> None:
    grid = make_grid(tk_root, dict(RECORD))
    assert [header.cget("text") for header in grid._headers] == ["General", "Status"]
    assert list(grid._rows) == ["title", "pages", "ratio", "done", "kind", "id", "day", "colour", "face"]


def test_a_grid_without_a_target_starts_from_the_values_of_its_fields(tk_root: tk.Tk) -> None:
    grid = show(tk_root, propgrid.PropertyGrid(tk_root, fields=[{"name": "n", "type": "int", "value": "5"}, {"name": "t", "type": "text"}]), 300, 100)
    assert grid.value == {"n": 5, "t": ""}


@pytest.mark.parametrize(
    "fields",
    [[{"name": "a"}, {"name": "a"}], [{"name": ""}], [{"name": "a", "type": "matrix"}], [{"name": "a", "type": "choice"}], [{"name": "a", "bogus": 1}], [{"name": "a", "label": "x" * 500}]],
)
def test_a_grid_refuses_fields_it_cannot_build(tk_root: tk.Tk, fields: list[dict[str, Any]]) -> None:
    with pytest.raises(ValueError):
        propgrid.PropertyGrid(tk_root, fields=fields)


def test_a_target_missing_a_field_is_reported_not_ignored(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="has no 'pages'"):
        propgrid.PropertyGrid(tk_root, fields=[{"name": "pages", "type": "int"}], target={})


def test_fields_are_worked_out_from_a_dict_when_none_are_given(tk_root: tk.Tk) -> None:
    grid = show(tk_root, propgrid.PropertyGrid(tk_root, target={"name": "x", "age": 3, "ok": True, "score": 1.5}), 300, 200)
    assert {field.name: field.type for field in grid.fields} == {"name": "text", "age": "int", "ok": "bool", "score": "float"}


