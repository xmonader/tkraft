"""The SQLite Studio example: schema tree, table editing, queries, statements that change the schema, and bad files."""

import runpy
import sqlite3
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
EXAMPLE = EXAMPLES / "sqlite_studio.py"

SCHEMA = """
CREATE TABLE person (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER);
CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT);
INSERT INTO person (id, name, age) VALUES (1, 'Ada', 36), (2, 'Grace', 85);
INSERT INTO notes (id, body) VALUES (1, 'first');
"""


def make_database(path: Path) -> Path:
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA)
    connection.commit()
    connection.close()
    return path


def ask(path: Path, script: str) -> list[Any]:
    connection = sqlite3.connect(path)
    try:
        return connection.execute(script).fetchall()
    finally:
        connection.close()


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


@pytest.fixture
def database(tmp_path: Path) -> Path:
    return make_database(tmp_path / "shop.db")


@pytest.fixture
def studio(tk_root: tk.Tk, database: Path, errors: list[Any]) -> Any:
    program = runpy.run_path(str(EXAMPLE), run_name="example")
    app = program["SqliteStudio"](tk_root, database)
    tk_root.deiconify()
    tk_root.update()
    return app


def schema_names(app: Any) -> list[str]:
    return [app.schema.get(node)["text"] for node in app.schema.child_ids("")]


def test_the_schema_tables_and_the_first_table_are_shown(studio: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    assert schema_names(studio) == ["notes", "person"]
    assert studio.table == "notes" and studio.table in studio.tables
    assert [studio.schema.get(child)["text"] for child in studio.schema.child_ids(studio.schema_node("table", "person"))] == ["id  INTEGER", "name  TEXT", "age  INTEGER"]
    assert studio.source is not None and studio.source.count == 1
    assert studio.editor.value == 'SELECT * FROM "notes" LIMIT 100;'
    assert str(studio.where.text) == str(studio.path) and "shop.db" in studio.app.title
    assert list(studio.form.editors) == ["id", "body"] and studio.rows_note.text == "1 row"

    person = studio.schema_node("table", "person")
    studio.schema.select(person)
    tk_root.update()
    assert studio.table == "person" and studio.source.count == 2 and list(studio.form.editors) == ["id", "name", "age"]
    assert studio.rows_note.text == "2 rows" and studio.grid.source is studio.source
    assert list(studio.grid.get_children()) == ["0", "1"], "the grid shows one row for each record"
    assert [studio.grid.set(row, "name") for row in studio.grid.get_children()] == ["Ada", "Grace"]

    studio.schema.select(studio.schema.child_ids(person)[0])
    tk_root.update()
    assert studio.table == "person", "choosing a column keeps the table open"
    assert errors == []


def test_editing_through_the_table_is_written_to_the_database(studio: Any, tk_root: tk.Tk, database: Path) -> None:
    person = studio.schema_node("table", "person")
    studio.schema.select(person)
    tk_root.update()
    studio.source.set_field("name", "Ada Lovelace")
    assert studio.source.post()
    tk_root.update()
    assert ask(database, "SELECT name FROM person WHERE id = 1") == [("Ada Lovelace",)]
    assert studio.grid.set("0", "name") == "Ada Lovelace"

    studio.navigator.buttons["insert"].invoke()
    tk_root.update()
    studio.source.set_field("name", "Linus")
    studio.source.set_field("age", 55)
    assert studio.source.post()
    tk_root.update()
    assert ask(database, "SELECT name, age FROM person WHERE id = 3") == [("Linus", 55)]
    assert studio.rows_note.text == "3 rows"


def test_a_query_shows_its_columns_and_rows_and_a_bad_one_clears_them(studio: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    studio.editor.value = "SELECT name, age FROM person ORDER BY age"
    result = studio.run_query()
    tk_root.update()
    assert result == {"rows": 2, "more": False, "columns": ["name", "age"]}
    assert str(studio.result_note.cget("text")) == "2 rows"
    assert [column.heading for column in studio.results.view.columns] == ["name", "age"]
    assert list(studio.results.view.values("c0")) == ["Ada", "Grace"]
    assert list(studio.results.view.values("c1")) == [36, 85]

    studio.editor.value = "SELECT 1 AS a, 2 AS a"
    result = studio.run_query()
    tk_root.update()
    assert result["columns"] == ["a", "a"] and list(studio.results.view.values("c0")) == [1], "duplicate names get their own keys"

    studio.editor.value = "SELECT * FROM missing_table"
    result = studio.run_query()
    tk_root.update()
    assert "no such table" in result["error"] and "Query failed" in str(studio.result_note.cget("text"))
    assert studio.results.view.count() == 0

    studio.editor.value = "   "
    result = studio.run_query()
    tk_root.update()
    assert "Type a statement" in str(studio.result_note.cget("text")) and "error" in result and studio.results.view.count() == 0
    assert errors == []


def test_statements_change_the_rows_and_the_schema_and_follow_them(studio: Any, tk_root: tk.Tk, database: Path, errors: list[Any]) -> None:
    studio.schema.select(studio.schema_node("table", "person"))
    tk_root.update()
    studio.editor.value = "UPDATE person SET age = age + 1 WHERE name = 'Ada'"
    result = studio.run_query()
    tk_root.update()
    assert result["changed"] == 1 and "1 row changed" in str(studio.result_note.cget("text"))
    assert ask(database, "SELECT age FROM person WHERE name = 'Ada'") == [(37,)]
    assert studio.table == "person" and studio.source.row(0)[2] == 37 and studio.rows_note.text == "2 rows"

    studio.editor.value = "CREATE TABLE tags (id INTEGER PRIMARY KEY, label TEXT)"
    result = studio.run_query()
    tk_root.update()
    assert "Statement ran" in str(studio.result_note.cget("text")) and result["changed"] == -1
    assert schema_names(studio) == ["notes", "person", "tags"]

    studio.editor.value = "DROP TABLE person"
    studio.run_query()
    tk_root.update()
    assert schema_names(studio) == ["notes", "tags"]
    assert studio.table == "notes" and studio.source.table == "notes" and list(studio.form.editors) == ["id", "body"]
    assert errors == []


def test_a_pattern_that_never_ends_is_stopped(studio: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    studio.timeout = 0.15
    studio.editor.value = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT count(*) FROM n"
    result = studio.run_query()
    tk_root.update()
    assert "Stopped after 0.15 seconds." == result["error"] and "Stopped after" in str(studio.result_note.cget("text"))
    studio.timeout = 5.0
    studio.editor.value = "SELECT 42 AS answer"
    assert studio.run_query()["rows"] == 1 and list(studio.results.view.values("c0")) == [42]
    assert errors == []


def test_a_missing_or_broken_database_is_refused_and_the_open_one_stays(studio: Any, tk_root: tk.Tk, tmp_path: Path, database: Path) -> None:
    assert studio.open_database(tmp_path / "missing.db") is False
    assert studio.toast.history[-1][1] == "error" and "missing.db" in studio.toast.history[-1][2]
    assert studio.path == database and studio.table == "notes" and studio.source.active

    broken = tmp_path / "broken.db"
    broken.write_text("this is not a database", encoding="utf-8")
    assert studio.open_database(broken) is False
    assert studio.path == database and schema_names(studio) == ["notes", "person"] and studio.connection is not None
    assert studio.connection.execute("SELECT count(*) FROM person").fetchone() == (2,)


def test_the_main_window_opens_a_sample_database(run_example, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["sqlite_studio.py"])

    def use(root: tk.Tk) -> None:
        studio = root.studio
        assert studio.path is not None and studio.path.exists() and {"items", "suppliers"} <= set(studio.tables)
        assert studio.table == "items" and studio.source.count == 5 and studio.form.editors
        assert studio.editor.value == 'SELECT * FROM "items" LIMIT 100;'

    run_example("sqlite_studio", use)
