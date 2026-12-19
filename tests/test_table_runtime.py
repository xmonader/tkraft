"""MemoryTable: typed columns, CSV and JSON in and out."""

from __future__ import annotations

import datetime
import json
from pathlib import Path

import pytest

from tkraft.table import MemoryTable, TableFileError, infer_type

CSV = "item,qty,price,due,fresh,note\npear,3,2.50,2030-03-08,yes,\"a, \"\"b\"\"\"\nfig,,5,,no,\n"


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_csv_without_declared_columns_infers_types(tmp_path: Path) -> None:
    path = write(tmp_path, "t.csv", CSV)
    table = MemoryTable(source=str(path))
    assert table.load() == 2
    assert {c.key: c.type for c in table.model.columns} == {
        "item": "text", "qty": "int", "price": "float", "due": "date", "fresh": "bool", "note": "text",
    }
    assert table.model.record_dict(0) == {
        "item": "pear", "qty": 3, "price": 2.5, "due": datetime.date(2030, 3, 8), "fresh": True, "note": 'a, "b"',
    }
    assert table.model.value(1, "qty") is None and table.model.value(1, "due") is None


def test_csv_with_declared_columns_reads_each_cell_as_its_type_and_names_a_bad_cell(tmp_path: Path) -> None:
    columns = [{"key": "item"}, {"key": "qty", "type": "int"}]
    good = MemoryTable(columns=columns, source=str(write(tmp_path, "a.csv", "item,qty\nx,1\ny,2\n")))
    good.load()
    assert good.model.values("qty") == [1, 2]
    bad = MemoryTable(columns=columns, source=str(write(tmp_path, "b.csv", "item,qty\nx,1\ny,two\n")))
    with pytest.raises(TableFileError, match=r"b\.csv, row 3, column qty: Enter a whole number"):
        bad.load()
    assert bad.model.count() == 0  # nothing changed


def test_a_failed_load_keeps_the_old_rows(tmp_path: Path) -> None:
    table = MemoryTable(columns=[{"key": "n", "type": "int"}], rows=[{"n": "7"}])
    path = write(tmp_path, "x.csv", "n\nnot a number\n")
    with pytest.raises(TableFileError):
        table.load(str(path))
    assert table.model.values("n") == [7]


@pytest.mark.parametrize("text, message", [
    ("", "is empty"), ("a,a\n1,2\n", "different, non-empty"), ("a,b\n1,2,3\n", "3 cells but the header has 2"),
])
def test_bad_csv_files_are_explained(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(TableFileError, match=message):
        MemoryTable().load(str(write(tmp_path, "bad.csv", text)))


def test_csv_round_trip_keeps_types_quotes_commas_newlines_and_unicode(tmp_path: Path) -> None:
    columns = [
        {"key": "name"}, {"key": "n", "type": "int"}, {"key": "x", "type": "float"}, {"key": "day", "type": "date"},
        {"key": "at", "type": "datetime"}, {"key": "ok", "type": "bool"},
    ]
    rows = [
        {"name": 'Zoë "the" boss, Jr.\nline two', "n": 5, "x": 0.1, "day": datetime.date(2031, 1, 2),
         "at": datetime.datetime(2031, 1, 2, 3, 4, 5), "ok": True},
        {"name": "", "n": None, "x": None, "day": None, "at": None, "ok": False},
    ]
    table = MemoryTable(columns=columns, rows=rows, source=str(tmp_path / "out.csv"))
    table.save()
    again = MemoryTable(columns=columns, source=str(tmp_path / "out.csv"))
    again.load()
    assert [again.model.record_dict(i) for i in range(2)] == rows


def test_json_round_trip_and_the_two_shapes(tmp_path: Path) -> None:
    columns = [{"key": "k"}, {"key": "n", "type": "int"}, {"key": "when", "type": "date"}, {"key": "ok", "type": "bool"}]
    rows = [{"k": "é", "n": 1, "when": datetime.date(2030, 5, 6), "ok": True}, {"k": "b", "n": None, "when": None, "ok": False}]
    table = MemoryTable(columns=columns, rows=rows, source=str(tmp_path / "t.json"))
    table.save()
    document = json.loads((tmp_path / "t.json").read_text(encoding="utf-8"))
    assert document[0] == {"k": "é", "n": 1, "when": "2030-05-06", "ok": True}
    again = MemoryTable(columns=columns, source=str(tmp_path / "t.json"))
    again.load()
    assert [again.model.record_dict(i) for i in range(2)] == rows
    shaped = write(tmp_path, "s.json", json.dumps({"columns": [{"key": "a", "type": "int"}], "rows": [{"a": 4}]}))
    other = MemoryTable()
    other.load(str(shaped))
    assert other.model.column("a").type == "int" and other.model.values("a") == [4]
    inferred = write(tmp_path, "i.json", json.dumps([{"a": 1, "b": 2.5, "c": True, "d": "x"}, {"a": 2, "b": 1, "c": False, "d": "y"}]))
    third = MemoryTable()
    third.load(str(inferred))
    assert {c.key: c.type for c in third.model.columns} == {"a": "int", "b": "float", "c": "bool", "d": "text"}


def test_bad_json_is_explained(tmp_path: Path) -> None:
    with pytest.raises(TableFileError, match="not valid JSON"):
        MemoryTable().load(str(write(tmp_path, "a.json", "{oops")))
    with pytest.raises(TableFileError, match="list of objects"):
        MemoryTable().load(str(write(tmp_path, "b.json", "[1, 2]")))
    with pytest.raises(TableFileError, match="unknown column z"):
        MemoryTable(columns=[{"key": "a"}]).load(str(write(tmp_path, "c.json", '[{"a": 1, "z": 2}]')))


def test_calculated_columns_are_not_saved_and_come_back_from_the_formula(tmp_path: Path) -> None:
    columns = [{"key": "q", "type": "int"}, {"key": "p", "type": "float"}, {"key": "t", "type": "float", "formula": "q * p"}]
    table = MemoryTable(columns=columns, rows=[{"q": 2, "p": 1.5}], source=str(tmp_path / "c.csv"))
    table.save()
    assert (tmp_path / "c.csv").read_text().splitlines() == ["q,p", "2,1.5"]
    again = MemoryTable(columns=columns, source=str(tmp_path / "c.csv"))
    again.load()
    assert again.model.value(0, "t") == 3.0


def test_saving_is_all_or_nothing(tmp_path: Path) -> None:
    path = write(tmp_path, "keep.json", '[{"a": 1}]')
    table = MemoryTable(columns=[{"key": "a"}], rows=[{"a": object()}], source=str(path))
    with pytest.raises(TableFileError):
        table.save()
    assert path.read_text() == '[{"a": 1}]'
    assert [p.name for p in tmp_path.iterdir()] == ["keep.json"]  # no temporary file left


def test_the_format_follows_the_extension_or_must_be_said(tmp_path: Path) -> None:
    table = MemoryTable(columns=[{"key": "a"}], rows=[{"a": "x"}])
    with pytest.raises(TableFileError, match="Cannot tell the format"):
        table.save(str(tmp_path / "data.dat"))
    assert table.save(str(tmp_path / "data.dat"), "csv").endswith("data.dat")
    assert (tmp_path / "data.dat").read_text() == "a\nx\n"


def test_a_semicolon_delimiter_and_a_bom(tmp_path: Path) -> None:
    path = write(tmp_path, "s.csv", "\ufeffa;b\n1;2\n")
    table = MemoryTable(delimiter=";")
    table.load(str(path))
    assert table.model.keys == ["a", "b"] and table.model.values("a") == [1]


def test_a_relative_source_is_found_next_to_the_application(tmp_path: Path) -> None:
    write(tmp_path, "rel.csv", "a\n1\n")
    table = MemoryTable(source="rel.csv", base_dir=str(tmp_path))
    assert table.load() == 1


def test_infer_type_picks_the_narrowest() -> None:
    assert infer_type(["1", "2", ""]) == "int"
    assert infer_type(["1", "2.5"]) == "float"
    assert infer_type(["yes", "no"]) == "bool"
    assert infer_type(["1", "0"]) == "int"  # digits are numbers, not booleans
    assert infer_type(["2030-01-02"]) == "date"
    assert infer_type(["a", "1"]) == "text"
    assert infer_type([]) == "text"
