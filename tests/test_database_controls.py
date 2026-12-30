"""DataSource controls: a LookupCombo bound to a field, and the column alignment of a DBGrid."""

from __future__ import annotations

import contextlib
import datetime
import os
import sqlite3
import tkinter as tk
from decimal import Decimal
from tkinter import ttk

import pytest

from tkraft import fields, lookup, pickers, runtime, theme, tree
from tkraft.table import MemoryTable

PEOPLE = [{"id": 1, "name": "Ann"}, {"id": 2, "name": "Bob"}, {"id": 3, "name": "Cyd"}]


@pytest.fixture
def screen(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> tk.Tk:
    tk_root.geometry("600x400+0+0")
    tk_root.deiconify()
    tk_root.update()
    return tk_root


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The text of every database message box, and of every error Tk reports from a callback."""
    found: list[str] = []
    monkeypatch.setattr(runtime.messagebox, "showerror", lambda _title, text, **_options: found.append(text))
    return found


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "orders.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        "CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER, code TEXT, due TEXT, tags TEXT);"
        "INSERT INTO orders VALUES (1, 1, '1', '2030-01-02', 'a,c'), (2, 2, '2', NULL, ''),"
        " (3, NULL, NULL, NULL, NULL), (4, 9, '9', NULL, NULL);"
    )
    connection.commit()
    connection.close()
    return path


def stored(path, column: str, row: int):
    connection = sqlite3.connect(path)
    try:
        return connection.execute(f"SELECT {column} FROM orders WHERE id = ?", (row,)).fetchone()[0]
    finally:
        connection.close()


def open_orders(root: tk.Tk, path, **options) -> runtime.DataSource:
    return runtime.DataSource(root, database=path.name, base_dir=str(path.parent), table="orders", active=True, **options)


def combo_of(root: tk.Tk, rows=PEOPLE, **options) -> tuple[lookup.LookupCombo, MemoryTable]:
    people = MemoryTable(root, "people", columns=[{"key": "id", "type": "int"}, {"key": "name"}], rows=[dict(r) for r in rows])
    combo = lookup.LookupCombo(root, model=people.model, key="id", text="name", **options)
    combo.pack()
    root.update()
    return combo, people


def pick(combo: lookup.LookupCombo, name: str) -> None:
    """Choose a name as a user does: type it and press Enter."""
    combo.entry.focus_force()
    combo.update()
    combo.entry.delete(0, "end")
    combo.entry.insert(0, name)
    combo.entry.event_generate("<Return>")
    combo.update()


# -- LookupCombo bound to a field ----------------------------------------------------------------------------------


def test_moving_shows_the_name_and_is_not_an_edit(screen, database, errors) -> None:
    source = open_orders(screen, database)
    combo, _people = combo_of(screen)
    events: list[str] = []
    source.subscribe(events.append)
    runtime.bind_field(combo, source, "customer_id")
    assert combo.text == "Ann"
    shown = []
    for _ in range(3):
        source.next()
        screen.update()
        shown.append(combo.text)
    assert shown == ["Bob", "", ""]  # record 3 is NULL, record 4 holds an id the list does not have
    source.first()
    assert combo.text == "Ann" and "edit" not in events and not source.modified
    assert stored(database, "customer_id", 3) is None and stored(database, "customer_id", 4) == 9 and errors == []


def test_a_choice_writes_the_id_and_post_saves_it_and_cancel_restores(screen, database, errors) -> None:
    source = open_orders(screen, database)
    combo, _people = combo_of(screen)
    runtime.bind_field(combo, source, "customer_id")
    pick(combo, "Cyd")
    assert source.pending("customer_id") == 3 and combo.text == "Cyd"
    source.cancel()
    assert combo.text == "Ann" and not source.modified
    pick(combo, "Bob")
    assert source.post() and stored(database, "customer_id", 1) == 2
    pick(combo, "")  # the user empties the box
    source.next()  # moving posts
    assert stored(database, "customer_id", 1) is None and errors == []


def test_a_choice_replaces_an_unknown_id(screen, database, errors) -> None:
    source = open_orders(screen, database)
    combo, _people = combo_of(screen)
    runtime.bind_field(combo, source, "customer_id")
    source.last()
    pick(combo, "")  # leaving an empty box as it is changes nothing
    assert not source.modified
    pick(combo, "Ann")
    source.post()
    assert stored(database, "customer_id", 4) == 1 and errors == []


def test_the_list_may_be_filled_and_changed_after_binding(screen, database, errors) -> None:
    source = open_orders(screen, database)
    combo, people = combo_of(screen, rows=[])
    runtime.bind_field(combo, source, "customer_id")
    assert combo.text == ""
    people.model.reset([{"id": 2, "name": "Bob"}])  # not yet the id of record 1
    screen.update()
    assert combo.text == "" and not source.modified
    people.model.reset([dict(row) for row in PEOPLE])
    screen.update()
    assert combo.text == "Ann" and not source.modified
    people.model.reset([{"id": 2, "name": "Bob"}])  # the shown row goes away
    screen.update()
    assert combo.text == "" and not source.modified
    people.model.reset([{"id": 1, "name": "Anne"}])
    screen.update()
    assert combo.text == "Anne" and not source.modified
    source.last()  # id 9
    people.model.reset([{"id": 9, "name": "Zoe"}])
    screen.update()
    assert combo.text == "Zoe" and not source.modified
    source.prior()  # NULL: a later list must not bring the id of the record before back
    people.model.reset([{"id": 9, "name": "Zoe"}, *PEOPLE])
    screen.update()
    assert combo.text == "" and not source.modified and errors == []


def test_a_text_column_matches_number_ids(screen, database, errors) -> None:
    source = open_orders(screen, database)
    combo, _people = combo_of(screen)
    runtime.bind_field(combo, source, "code")
    assert combo.text == "Ann" and not source.modified  # "1" in the table, 1 in the list
    pick(combo, "Bob")
    source.post()
    assert stored(database, "code", 1) == "2" and combo.text == "Bob" and errors == []


def test_closed_empty_and_read_only_sources(screen, database, errors) -> None:
    source = open_orders(screen, database)
    combo, _people = combo_of(screen)
    runtime.bind_field(combo, source, "customer_id")
    source.close()
    screen.update()
    assert combo.text == ""
    pick(combo, "Bob")  # nothing to write to
    source.open()
    assert combo.text == "Ann" and stored(database, "customer_id", 1) == 1 and errors == []

    locked = open_orders(screen, database, readonly=True)
    other, _ = combo_of(screen)
    runtime.bind_field(other, locked, "customer_id")
    assert other.text == "Ann" and other.state == "readonly"
    other.open_list()
    assert not other.is_open

    source.execute("DELETE FROM orders")
    assert combo.text == ""
    pick(combo, "Cyd")  # as an Entry does: the refusal is reported and the box shows the record again
    assert len(errors) == 1 and "no current record" in errors[0] and combo.text == ""


def test_a_refused_value_marks_the_box_until_the_next_record(screen, database, errors) -> None:
    source = open_orders(screen, database)
    combo, _people = combo_of(screen)
    link = runtime.bind_field(combo, source, "customer_id")
    runtime.report_error(combo, runtime.DataSourceError("no", column="customer_id"), source)
    assert link.invalid and combo.invalid
    source.next()
    assert not link.invalid and not combo.invalid


def test_destroying_the_box_ends_the_link(screen, database, errors) -> None:
    source = open_orders(screen, database)
    combo, people = combo_of(screen)
    runtime.bind_field(combo, source, "customer_id")
    combo.destroy()
    screen.update()
    assert source.controls("customer_id") == [] and source._listeners == []
    source.next()
    people.model.reset([])
    assert errors == []


# -- other controls with a value -----------------------------------------------------------------------------------


def test_a_date_field_and_a_checked_list_store_text(screen, database, errors) -> None:
    source = open_orders(screen, database)
    day = pickers.DateField(screen)
    checks = tree.CheckedList(screen, items=["a", "b", "c"])
    day.pack()
    checks.pack()
    runtime.bind_field(day, source, "due")
    runtime.bind_field(checks, source, "tags")
    screen.update()
    assert day.value == datetime.date(2030, 1, 2) and checks.value == ["a", "c"] and not source.modified
    day.value = datetime.date(2031, 5, 6)
    checks.value = ["b", "c"]
    source.next()
    assert stored(database, "due", 1) == "2031-05-06" and stored(database, "tags", 1) == "b,c"
    assert day.value is None and checks.value == [] and not source.modified and errors == []


# -- DBGrid columns ------------------------------------------------------------------------------------------------


def ink(image, box: tuple[int, int, int, int]) -> tuple[int, int]:
    """The empty space left and right of what is drawn in ``box``."""
    region = image.crop(box)
    background = max(region.getcolors(region.width * region.height))[1]
    across = [
        x for x in range(region.width) for y in range(region.height)
        if sum(abs(a - b) for a, b in zip(region.getpixel((x, y)), background)) > 120
    ]
    return min(across), region.width - 1 - max(across)


@pytest.mark.parametrize("style", ["modern", "win95", "beos"])
@pytest.mark.parametrize("scale", ["1", "2"])
def test_grid_cells_line_up_with_their_headings(screen, database, monkeypatch, style, scale) -> None:
    grab = pytest.importorskip("PIL.ImageGrab")
    monkeypatch.setenv("TKRAFT_SCALE", scale)
    theme.attach(screen, {"style": style})
    source = runtime.DataSource(screen, database=database.name, base_dir=str(database.parent), query="SELECT 'HHHH' AS a, 'HHHH' AS b", active=True)
    grid = runtime.DBGrid(screen)
    grid.attach(source)
    for name, anchor in (("a", "w"), ("b", "e")):
        grid.heading(name, text="HHHH", anchor=anchor)
        grid.column(name, width=200, anchor=anchor, stretch=False)
    grid.place(x=0, y=0, width=404, height=200)
    screen.update()
    screen.after(100)
    screen.update()
    image = grab.grab(xdisplay=os.environ["DISPLAY"]).convert("RGB")
    left, top = grid.winfo_rootx(), grid.winfo_rooty()
    _x, header, width, row = grid.bbox("0", "a")

    def space(column: int, y: int, height: int) -> tuple[int, int]:
        x = left + column * width
        return ink(image, (x + 2, top + y + 2, x + width - 2, top + y + height - 2))

    assert abs(space(0, 0, header)[0] - space(0, header, row)[0]) <= 1  # left aligned column
    assert abs(space(1, 0, header)[1] - space(1, header, row)[1]) <= 1  # right aligned column
    assert isinstance(grid, ttk.Treeview)


# -- declared column types --------------------------------------------------------------------------------------------


def run(path, script: str) -> list:
    """Run one statement on the file from another connection and commit it."""
    connection = sqlite3.connect(path)
    try:
        with connection:
            return connection.execute(script).fetchall()
    finally:
        connection.close()


def make(tmp_path, script: str, name: str = "t.db"):
    path = tmp_path / name
    connection = sqlite3.connect(path)
    connection.executescript(script)
    connection.commit()
    connection.close()
    return path


def open_table(path, table: str, root=None, **options) -> runtime.DataSource:
    return runtime.DataSource(root, database=path.name, base_dir=str(path.parent), table=table, active=True, **options)


TYPED = (
    "CREATE TABLE person(id INTEGER PRIMARY KEY, born DATE, seen DATETIME, stamp TIMESTAMP, start TIME,"
    " vip BOOLEAN, credit DECIMAL(10,2), name TEXT);"
    "INSERT INTO person(id, born, name) VALUES (1, '10/12/1815', 'Ada');"
)


@pytest.mark.parametrize("column, given, kept", [
    ("born", "1815-12-11", "1815-12-11"),
    ("born", datetime.date(1815, 12, 11), "1815-12-11"),
    ("born", " ", None),
    ("born", datetime.datetime(2030, 1, 2), "2030-01-02"),
    ("seen", "2030-01-02T03:04", "2030-01-02 03:04:00"),
    ("seen", datetime.date(2030, 1, 2), "2030-01-02 00:00:00"),
    ("stamp", datetime.datetime(2030, 1, 2, 3, 4, 5), "2030-01-02 03:04:05"),
    ("start", "9:30".zfill(5), "09:30:00"),
    ("start", datetime.time(23, 59), "23:59:00"),
    ("vip", "true", 1), ("vip", "No", 0), ("vip", "YES", 1), ("vip", "0", 0), ("vip", True, 1), ("vip", 0, 0), ("vip", "", None),
    ("credit", "0.10", 0.1), ("credit", "5", 5), ("credit", Decimal("12.50"), 12.5), ("credit", Decimal("7"), 7),
    ("name", Decimal("7.10"), "7.10"),
])
def test_a_value_is_stored_as_its_declared_type_asks(tmp_path, column, given, kept) -> None:
    path = make(tmp_path, TYPED)
    source = open_table(path, "person")
    source.set_field(column, given)
    source.post()
    found = run(path, f"SELECT {column} FROM person")[0][0]
    assert found == kept and type(found) is type(kept)


@pytest.mark.parametrize("column, given", [
    ("born", "1"), ("born", "tomorrow"), ("born", "2030-02-30"), ("born", 1), ("born", datetime.datetime(2030, 1, 2, 3)),
    ("born", datetime.time(1)), ("born", b"x"), ("seen", "soon"), ("seen", datetime.time(1)), ("start", "25:00"),
    ("start", datetime.date(2030, 1, 1)), ("vip", "maybe"), ("vip", 2), ("credit", "nan"), ("credit", "inf"),
    ("credit", Decimal("NaN")), ("credit", float("nan")),
])
def test_nonsense_is_refused_and_names_the_column(tmp_path, column, given) -> None:
    path = make(tmp_path, TYPED)
    source = open_table(path, "person")
    before = run(path, "SELECT * FROM person")
    source.set_field(column, given)
    with pytest.raises(runtime.DataSourceError) as refused:
        source.post()
    assert refused.value.column == column and column in str(refused.value)
    assert run(path, "SELECT * FROM person") == before


def test_an_old_date_that_is_not_iso_loads_and_leaves_the_row_editable(tmp_path) -> None:
    path = make(tmp_path, TYPED)
    source = open_table(path, "person")
    assert source.field("born") == "10/12/1815"
    source.set_field("name", "Ada L")
    assert source.post()
    assert run(path, "SELECT born, name FROM person") == [("10/12/1815", "Ada L")]


def test_a_number_field_bound_to_a_decimal_column_can_be_saved(screen, tmp_path, errors) -> None:
    path = make(tmp_path, TYPED)
    source = open_table(path, "person", screen)
    field = fields.NumberEntry(screen)
    field.pack()
    runtime.bind_field(field, source, "credit")
    field.entry.focus_force()
    screen.update()
    field.entry.insert(0, "3.25")
    screen.update()
    source.post()
    assert run(path, "SELECT credit FROM person") == [(3.25,)] and errors == []


# -- foreign keys ------------------------------------------------------------------------------------------------------


KEYED = (
    "CREATE TABLE customer(id INTEGER PRIMARY KEY, name TEXT);"
    "CREATE TABLE ord(id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customer(id) ON DELETE RESTRICT);"
    "CREATE TABLE note(id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customer(id) DEFERRABLE INITIALLY DEFERRED);"
    "INSERT INTO customer VALUES (1, 'Ada'), (2, 'Bob');"
    "INSERT INTO ord VALUES (1, 1);"
)


def test_foreign_keys_are_enforced_and_a_refusal_leaves_the_source_usable(tmp_path) -> None:
    path = make(tmp_path, KEYED)
    customers, orders = open_table(path, "customer"), open_table(path, "ord")
    with pytest.raises(runtime.DataSourceError, match="FOREIGN KEY"):
        customers.delete()
    with pytest.raises(runtime.DataSourceError, match="FOREIGN KEY"):
        orders.insert({"customer_id": 99})
    notes = open_table(path, "note")
    with pytest.raises(runtime.DataSourceError, match="FOREIGN KEY"):
        notes.insert({"customer_id": 99})  # checked only when it is committed
    assert run(path, "SELECT count(*) FROM customer")[0][0] == 2 and run(path, "SELECT count(*) FROM ord")[0][0] == 1
    assert run(path, "SELECT count(*) FROM note")[0][0] == 0 and customers.count == 2
    customers.set_field("name", "Ada L")
    assert customers.post()
    notes.insert({"customer_id": 2})
    orders.insert({"customer_id": 2})
    assert run(path, "SELECT name FROM customer WHERE id = 1") == [("Ada L",)]


# -- a row changed by somebody else ------------------------------------------------------------------------------------


PEOPLE_TABLE = (
    "CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT COLLATE NOCASE, city TEXT, age INTEGER);"
    "INSERT INTO person VALUES (1, 'Ada', NULL, 36), (2, 'Bob', 'Leeds', 40);"
)


@pytest.fixture
def people_db(tmp_path):
    return make(tmp_path, PEOPLE_TABLE)


def person(path, row: int = 1) -> tuple:
    return run(path, f"SELECT name, city, age FROM person WHERE id = {row}")[0]


@pytest.mark.parametrize("column, theirs, mine", [
    ("name", "'Theirs'", "Mine"),
    ("name", "'ADA'", "Mine"),  # only the case differs, which a NOCASE column must still notice
    ("city", "'York'", "Hull"),  # NULL when it was read
])
def test_post_does_not_overwrite_a_change_made_elsewhere(people_db, column, theirs, mine) -> None:
    source = open_table(people_db, "person")
    source.set_field(column, mine)
    run(people_db, f"UPDATE person SET {column} = {theirs} WHERE id = 1")
    before = person(people_db)
    with pytest.raises(runtime.DataConflictError) as conflict:
        source.post()
    assert conflict.value.column == column and conflict.value.columns == [column] and column in str(conflict.value)
    assert conflict.value.stored[column] == theirs.strip("'") and not conflict.value.gone
    assert person(people_db) == before and source.pending(column) == mine and source.modified
    with pytest.raises(runtime.DataConflictError):
        source.next()  # moving posts, so it stays
    assert source.current == 0


def test_the_caller_takes_the_stored_row_or_overwrites_it(people_db) -> None:
    source = open_table(people_db, "person")
    source.set_field("name", "Mine")
    run(people_db, "UPDATE person SET name = 'Theirs', age = 99 WHERE id = 1")
    with pytest.raises(runtime.DataConflictError):
        source.post()
    source.cancel()  # take theirs
    assert source.field("name") == "Theirs" and source.field("age") == 99 and not source.modified
    source.set_field("name", "Mine")
    run(people_db, "UPDATE person SET name = 'Again' WHERE id = 1")
    with pytest.raises(runtime.DataConflictError):
        source.post()
    assert source.post(overwrite=True) and person(people_db) == ("Mine", None, 99)
    assert source.field("name") == "Mine" and not source.modified


def test_a_change_to_another_column_is_no_conflict_and_is_kept(people_db) -> None:
    source = open_table(people_db, "person")
    source.set_field("city", "Hull")
    run(people_db, "UPDATE person SET age = 50 WHERE id = 1")
    assert source.post() and person(people_db) == ("Ada", "Hull", 50) and source.field("age") == 50


def test_a_value_typed_back_is_not_written_over_their_change(people_db) -> None:
    source = open_table(people_db, "person")
    source.set_field("age", "36")
    run(people_db, "UPDATE person SET age = 50 WHERE id = 1")
    assert source.post() is False and person(people_db)[2] == 50 and not source.modified


def test_a_deleted_row_is_reported_as_gone(people_db) -> None:
    source = open_table(people_db, "person")
    source.set_field("name", "Mine")
    run(people_db, "DELETE FROM person WHERE id = 1")
    with pytest.raises(runtime.DataConflictError, match="deleted") as conflict:
        source.post()
    assert conflict.value.gone and source.pending("name") == "Mine"
    with pytest.raises(runtime.DataConflictError):
        source.post(overwrite=True)  # there is nothing to overwrite
    source.cancel()
    assert source.count == 1 and source.field("name") == "Bob"


def test_update_checks_the_row_it_read_even_after_the_rows_are_read_again(people_db) -> None:
    source = open_table(people_db, "person")
    source.set_field("name", "Mine")
    run(people_db, "UPDATE person SET name = 'Theirs' WHERE id = 1")
    source.update({"age": 41}, key=2)  # reads every row again, the edited one too
    with pytest.raises(runtime.DataConflictError):
        source.post()
    assert person(people_db)[0] == "Theirs"
    source.refresh()
    run(people_db, "UPDATE person SET city = 'Bath' WHERE id = 1")
    with pytest.raises(runtime.DataConflictError):
        source.update({"city": "Hull"})
    source.update({"city": "Hull"}, overwrite=True)
    assert person(people_db)[1] == "Hull"


def test_an_edit_made_before_and_after_update_is_no_false_conflict(people_db) -> None:
    source = open_table(people_db, "person")
    source.set_field("name", "Typed")
    source.update({"name": "Program"})
    assert source.post() and person(people_db)[0] == "Typed"


def test_a_query_that_computes_a_column_is_compared_with_the_table(tmp_path) -> None:
    path = make(tmp_path, PEOPLE_TABLE)
    source = open_table(path, "person", query="SELECT id, upper(name) AS name, city FROM person ORDER BY id;", key="id")
    assert source.field("name") == "ADA"
    source.set_field("name", "Ada L")
    assert source.post() and person(path)[0] == "Ada L"
    source.set_field("city", "Hull")
    run(path, "UPDATE person SET city = 'York' WHERE id = 1")
    with pytest.raises(runtime.DataConflictError):
        source.post()


def test_the_grid_shows_the_stored_value_after_a_conflict(screen, people_db, errors) -> None:
    source = open_table(people_db, "person", screen)
    grid = runtime.DBGrid(screen, editable=True)
    grid.pack()
    grid.attach(source)
    screen.update()
    x, y, width, height = grid.bbox("0", "#2")
    for _click in range(2):  # a double click
        grid.event_generate("<ButtonPress-1>", x=x + width // 2, y=y + height // 2)
        grid.event_generate("<ButtonRelease-1>", x=x + width // 2, y=y + height // 2)
    screen.update()
    entry = next(w for w in grid.winfo_children() if isinstance(w, ttk.Entry))
    run(people_db, "UPDATE person SET name = 'Theirs' WHERE id = 1")
    entry.delete(0, "end")
    entry.insert(0, "Mine")
    entry.focus_force()
    entry.event_generate("<Return>")
    screen.update()
    assert len(errors) == 1 and "changed" in errors[0] and person(people_db)[0] == "Theirs"
    assert grid.set("0", "name") == "Theirs" and not source.modified


# -- the work a grid does ------------------------------------------------------------------------------------------


def big_grid(root, tmp_path, count: int):
    path = tmp_path / f"big{count}.db"
    connection = sqlite3.connect(path)
    with connection:
        connection.execute("CREATE TABLE big(id INTEGER PRIMARY KEY, name TEXT)")
        connection.executemany("INSERT INTO big VALUES (?, ?)", [(n, f"n{n}") for n in range(count)])
    connection.close()
    source = open_table(path, "big", root)
    grid = runtime.DBGrid(root)
    grid.pack()
    return source, grid


def counted(monkeypatch, grid) -> dict[str, int]:
    """How often the grid formats a row, writes an item and copies all rows from now on."""
    work = {"formatted": 0, "written": 0, "copied": 0}
    row_values, item, rows = grid._row_values, grid.item, runtime.DataSource.rows.fget

    def count(name, function):
        def wrapper(*args, **kwargs):
            work[name] += 1
            return function(*args, **kwargs)
        return wrapper

    monkeypatch.setattr(grid, "_row_values", count("formatted", row_values))
    monkeypatch.setattr(grid, "item", count("written", item))
    monkeypatch.setattr(runtime.DataSource, "rows", property(count("copied", rows)))
    return work


@pytest.mark.parametrize("rows", [20, 2000])
def test_attaching_copies_no_rows_and_a_move_redraws_two(screen, tmp_path, monkeypatch, rows) -> None:
    source, grid = big_grid(screen, tmp_path, rows)
    work = counted(monkeypatch, grid)
    grid.attach(source)
    assert work == {"formatted": rows, "written": 0, "copied": 0}
    screen.update()
    for move, shown in ((source.next, 1), (source.last, rows - 1), (source.first, 0)):
        work.update(formatted=0, written=0, copied=0)
        assert move()
        screen.update()
        assert work == {"formatted": 2, "written": 2, "copied": 0}
        assert grid.selection() == (str(shown),)


def test_a_move_still_shows_what_changed(screen, tmp_path, monkeypatch) -> None:
    source, grid = big_grid(screen, tmp_path, 5)
    grid.on_row_style = lambda row: "here" if row["id"] == source.field("id") else None
    grid.attach(source)
    source.append()
    screen.update()
    assert len(grid.get_children()) == 6 and grid.selection() == ("5",)
    work = counted(monkeypatch, grid)
    source.first()  # drops the untouched new row without drawing the others again
    screen.update()
    assert len(grid.get_children()) == 5 and work["written"] == 1 and work["formatted"] == 1
    assert [bool(grid.item(str(n), "tags")) for n in range(5)] == [True, False, False, False, False]
    source.next()
    assert [bool(grid.item(str(n), "tags")) for n in range(5)] == [False, True, False, False, False]
    source.set_field("name", "edited")
    assert grid.set("1", "name") == "edited"
    source.cancel()
    assert grid.set("1", "name") == "n1"
    source.set_field("name", "posted")
    source.next()
    assert grid.set("1", "name") == "posted" and grid.selection() == ("2",)


# -- emptying a field ------------------------------------------------------------------------------------------------


NOTES = (
    "CREATE TABLE note(id INTEGER PRIMARY KEY, kept TEXT, gone TEXT, must TEXT NOT NULL DEFAULT '', draft TEXT DEFAULT 'new');"
    "INSERT INTO note VALUES (1, 'abc', NULL, '', NULL);"
)


def test_a_field_that_was_null_goes_back_to_null_when_emptied(screen, tmp_path, errors) -> None:
    path = make(tmp_path, NOTES)
    source = open_table(path, "note", screen)
    variable = tk.StringVar(screen)
    entry = ttk.Entry(screen, textvariable=variable)
    memo = tk.Text(screen)
    runtime.bind_field(entry, source, "gone", variable=variable)
    runtime.bind_field(memo, source, "draft")
    screen.update()
    for text in ("a", ""):
        variable.set(text)
        memo.delete("1.0", "end")
        memo.insert("1.0", text)
        screen.update()
    assert source.pending("gone", "-") is None and source.pending("draft", "-") is None
    assert source.post() is False and run(path, "SELECT gone, draft FROM note") == [(None, None)] and errors == []


def test_emptying_keeps_empty_text_where_there_was_text_or_null_is_not_allowed(tmp_path) -> None:
    path = make(tmp_path, NOTES)
    source = open_table(path, "note")
    for name in ("kept", "gone", "must"):
        source.set_field(name, "")
    source.post()
    assert run(path, "SELECT kept, gone, must FROM note") == [("", None, "")]


def test_a_new_record_stores_null_for_a_field_typed_and_emptied(tmp_path) -> None:
    path = make(tmp_path, NOTES)
    source = open_table(path, "note")
    source.append()
    source.set_field("gone", "a")
    source.set_field("gone", "")
    source.set_field("must", "")
    source.post()
    assert run(path, "SELECT gone, must, draft FROM note WHERE id = 2") == [(None, "", "new")]
    source.update({"gone": ""})  # a program that says empty text means it
    assert run(path, "SELECT gone FROM note WHERE id = 2") == [("",)]


# -- a picture ---------------------------------------------------------------------------------------------------------


def png(root, path, width: int, height: int) -> bytes:
    picture = tk.PhotoImage(master=root, width=width, height=height)
    picture.put("#336699", to=(0, 0, width, height))
    picture.write(str(path), format="png")
    return path.read_bytes()


def shown_size(box: lookup.ImageBox) -> tuple[int, int] | None:
    """The size of the picture the box shows, or None when it shows words."""
    name = str(box.cget("image"))
    if not name:
        return None
    return int(box.tk.call("image", "width", name)), int(box.tk.call("image", "height", name))


@pytest.mark.parametrize("fit", ["", "none"])
def test_a_bound_image_box_shows_the_picture_from_a_path_or_a_blob(screen, tmp_path, errors, fit) -> None:
    small, wide = png(screen, tmp_path / "small.png", 4, 3), png(screen, tmp_path / "wide.png", 9, 2)
    path = make(tmp_path, "CREATE TABLE p(id INTEGER PRIMARY KEY, file TEXT, data BLOB);")
    connection = sqlite3.connect(path)
    with connection:
        connection.executemany("INSERT INTO p VALUES (?, ?, ?)", [
            (1, "small.png", wide), (2, "wide.png", small), (3, None, None), (4, "none.png", b"not a picture"),
            (5, None, b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\x7f\xff\xff\xff\x7f\xff\xff\xff" + bytes(20)),
        ])
    connection.close()
    source = open_table(path, "p", screen)
    by_path = lookup.ImageBox(screen, base_dir=str(tmp_path), fit=fit)
    by_blob = lookup.ImageBox(screen, fit=fit)
    for box, column in ((by_path, "file"), (by_blob, "data")):
        box.pack(fill="both", expand=True)
        runtime.bind_field(box, source, column)
    shown = []
    for _row in range(5):
        screen.update()
        shown.append((shown_size(by_path), shown_size(by_blob)))
        source.next()
    if fit:  # the picture is drawn into the whole box: only whether there is one shows
        assert [(a is not None, b is not None) for a, b in shown] == [(True, True), (True, True)] + [(False, False)] * 3
    else:
        assert shown == [((4, 3), (9, 2)), ((9, 2), (4, 3)), (None, None), (None, None), (None, None)]
    source.first()
    screen.update()
    assert shown_size(by_blob) is not None and by_blob.cget("text") == "" and not source.modified and errors == []


# -- what the editors of dbfields need from the source --------------------------------------------------------------


def test_the_source_says_what_a_column_refers_to_and_which_one_a_constraint_refused(tmp_path) -> None:
    path = make(tmp_path, "CREATE TABLE a(id INTEGER PRIMARY KEY, code TEXT UNIQUE);"
                          "CREATE TABLE b(id INTEGER PRIMARY KEY, a_id INTEGER REFERENCES a, a_code TEXT REFERENCES a(code),"
                          " must TEXT NOT NULL DEFAULT 'x', note MEMO);")
    source = open_table(path, "b")
    assert source.references("a_id") == ("a", "id") and source.references("a_code") == ("a", "code")
    assert source.references("note") is None and source.column_type("note") == "MEMO" and source.key_column == "id"
    assert source.column_nullable("note") and not source.column_nullable("must")
    source.insert({})
    with pytest.raises(runtime.DataSourceError) as refused:
        source.update({"must": None})
    assert refused.value.column == "must"


# -- master and detail ---------------------------------------------------------------------------------------------


SHOP = (
    "CREATE TABLE customer(id INTEGER PRIMARY KEY, name TEXT);"
    "CREATE TABLE ord(id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customer(id), item TEXT NOT NULL DEFAULT 'x');"
    "INSERT INTO customer VALUES (1, 'Ada'), (2, 'Bob'), (3, 'Cyd');"
    "INSERT INTO ord VALUES (1, 1, 'tiles'), (2, 2, 'oak'), (3, 1, 'paint');"
)


def shop(tmp_path, root=None):
    path = make(tmp_path, SHOP)
    customers = open_table(path, "customer", root)
    orders = open_table(path, "ord", root, follows=customers, link="customer_id")
    return path, customers, orders


def items(source) -> list:
    return [source.row(index)[2] for index in range(source.count)]


def test_the_detail_shows_the_rows_of_the_master_record(screen, tmp_path) -> None:
    _path, customers, orders = shop(tmp_path, screen)
    grid = runtime.DBGrid(screen)
    grid.pack()
    grid.attach(orders)
    seen = []
    for _ in range(3):
        seen.append((items(orders), orders.current, len(grid.get_children())))
        customers.next()
    assert seen == [(["tiles", "paint"], 0, 2), (["oak"], 0, 1), ([], -1, 0)]
    customers.first()
    orders.next()
    customers.refresh()
    assert items(orders) == ["tiles", "paint"]
    customers.close()
    assert orders.count == 0
    customers.open()
    assert items(orders) == ["tiles", "paint"]


def test_a_new_detail_record_gets_the_key_of_the_master(tmp_path) -> None:
    path, customers, orders = shop(tmp_path)
    customers.next()
    orders.append()
    assert orders.field("customer_id") == 2
    orders.set_field("item", "nails")
    assert orders.post()
    orders.insert({"item": "glue"})
    orders.insert()
    assert run(path, "SELECT customer_id, item FROM ord WHERE id > 3 ORDER BY id") == [(2, "nails"), (2, "glue"), (2, "x")]
    assert items(orders) == ["oak", "nails", "glue", "x"]


def test_a_detail_needs_a_stored_master_record(tmp_path) -> None:
    path, customers, orders = shop(tmp_path)
    customers.append()
    customers.set_field("name", "Dee")
    assert orders.count == 0
    for add in (orders.append, orders.insert):
        with pytest.raises(runtime.DataSourceError, match="Save the master record"):
            add()
    customers.post()
    orders.insert({"item": "sand"})
    assert run(path, "SELECT customer_id FROM ord WHERE item = 'sand'") == [(4,)]


def test_moving_the_master_saves_the_detail_first_and_stays_when_it_is_refused(tmp_path) -> None:
    path, customers, orders = shop(tmp_path)
    orders.set_field("item", "slate")
    customers.next()
    assert run(path, "SELECT item FROM ord WHERE id = 1") == [("slate",)] and items(orders) == ["oak"]
    orders.set_field("item", None)
    with pytest.raises(runtime.DataSourceError, match="NOT NULL"):
        customers.next()
    assert customers.field("id") == 2 and orders.modified and items(orders) == ["oak"]
    orders.cancel()
    orders.append()
    customers.first()  # an untouched new record is dropped
    assert run(path, "SELECT count(*) FROM ord")[0][0] == 3


def test_a_detail_of_a_detail_follows_both(tmp_path) -> None:
    path = make(tmp_path, SHOP + "CREATE TABLE line(id INTEGER PRIMARY KEY, ord_id INTEGER, note TEXT);"
                                 "INSERT INTO line VALUES (1, 1, 'a'), (2, 2, 'b');")
    customers = open_table(path, "customer")
    orders = open_table(path, "ord", follows=customers, link="customer_id")
    lines = open_table(path, "line", follows=orders, link="ord_id")
    assert lines.field("note") == "a"
    lines.set_field("note", "changed")
    customers.next()
    assert lines.field("note") == "b" and run(path, "SELECT note FROM line WHERE id = 1") == [("changed",)]


def test_a_detail_that_cannot_work_says_why(tmp_path) -> None:
    path, customers, _orders = shop(tmp_path)
    with pytest.raises(runtime.DataSourceError, match="nope"):
        open_table(path, "ord", follows=customers, link="nope")
    with pytest.raises(runtime.DataSourceError, match="nope"):
        open_table(path, "ord", follows=customers, link="customer_id", master_column="nope")
    with pytest.raises(ValueError, match="link"):
        runtime.DataSource(follows=customers, table="ord")
    with pytest.raises(ValueError, match="table"):
        runtime.DataSource(follows=customers, link="customer_id", query="SELECT 1")


# -- delete, pending edits and existing databases ----------------------------------------------------------------


@pytest.mark.parametrize("theirs", ["name = 'Theirs'", "city = 'York'"])
def test_delete_does_not_remove_a_row_changed_elsewhere(people_db, theirs) -> None:
    source = open_table(people_db, "person")
    run(people_db, f"UPDATE person SET {theirs} WHERE id = 1")
    with pytest.raises(runtime.DataConflictError) as conflict:
        source.delete()
    assert not conflict.value.gone and theirs.split()[0] in conflict.value.columns
    assert run(people_db, "SELECT COUNT(*) FROM person WHERE id = 1")[0][0] == 1
    assert source.field(theirs.split()[0]) == theirs.split("'")[1], "the stored values show"
    source.delete()  # now seen, so it may go
    assert run(people_db, "SELECT COUNT(*) FROM person WHERE id = 1")[0][0] == 0


def test_deleting_a_row_already_deleted_says_so_and_drops_it(people_db) -> None:
    source = open_table(people_db, "person")
    run(people_db, "DELETE FROM person WHERE id = 1")
    with pytest.raises(runtime.DataConflictError, match="deleted"):
        source.delete()
    assert source.count == 1 and source.field("id") == 2


def test_a_query_is_read_in_one_piece(tmp_path, monkeypatch) -> None:
    path = make(tmp_path, "CREATE TABLE t(id INTEGER PRIMARY KEY, a TEXT); INSERT INTO t VALUES (1, 'x');")
    read, written = runtime.DataSource._fetch_table_rows, []

    def write_in_between(source):
        other = sqlite3.connect(path, timeout=0)
        with contextlib.suppress(sqlite3.OperationalError):  # locked out is as good as never written
            with other:
                other.execute("UPDATE t SET a = 'theirs'")
            written.append(True)
        other.close()
        read(source)

    monkeypatch.setattr(runtime.DataSource, "_fetch_table_rows", write_in_between)
    source = open_table(path, "t", query="SELECT id, a FROM t", key="id")
    monkeypatch.undo()
    source.set_field("a", "mine")
    try:
        source.post()
    except runtime.DataConflictError:
        return
    assert not written, "their value was on neither screen and is overwritten"


def test_a_query_key_of_another_type_is_still_checked(tmp_path) -> None:
    path = make(tmp_path, "CREATE TABLE t(id INTEGER PRIMARY KEY, a TEXT); INSERT INTO t VALUES (1, 'x');")
    source = open_table(path, "t", query="SELECT CAST(id AS TEXT) AS id, a FROM t", key="id")
    source.set_field("a", "mine")
    run(path, "UPDATE t SET a = 'theirs'")
    with pytest.raises(runtime.DataConflictError):
        source.post()
    assert run(path, "SELECT a FROM t")[0][0] == "theirs"


@pytest.mark.parametrize("broken", [
    "CREATE TABLE t(id INTEGER PRIMARY KEY, a TEXT, r INTEGER REFERENCES nothere(id));",
    "CREATE TABLE q(name TEXT); CREATE TABLE t(id INTEGER PRIMARY KEY, a TEXT, r TEXT REFERENCES q(name));",
    "CREATE TABLE t(id INTEGER PRIMARY KEY, a TEXT, r INTEGER); CREATE TABLE z(p TEXT REFERENCES t(a));",
])
def test_a_broken_foreign_key_does_not_make_a_table_unwritable(tmp_path, broken) -> None:
    path = make(tmp_path, broken + "INSERT INTO t(id, a) VALUES (1, 'x');")
    source = open_table(path, "t")
    source.update({"a": "y"})
    source.insert({"a": "n"})
    source.delete()
    assert run(path, "SELECT a FROM t") == [("y",)]


MASTER_DETAIL = (
    "CREATE TABLE m(id INTEGER PRIMARY KEY, code TEXT, t TEXT); CREATE TABLE d(id INTEGER PRIMARY KEY, mc TEXT, n TEXT);"
    "INSERT INTO m VALUES (1, 'A', 't'); INSERT INTO d VALUES (1, 'A', 'old');"
)


def master_detail(tmp_path):
    path = make(tmp_path, MASTER_DETAIL)
    master = open_table(path, "m")
    return path, master, open_table(path, "d", follows=master, link="mc", master_column="code")


def test_changing_the_linked_column_saves_the_pending_detail_edit_first(tmp_path) -> None:
    path, master, detail = master_detail(tmp_path)
    detail.set_field("n", "typed")
    master.set_field("code", "B")
    master.post()
    assert run(path, "SELECT mc, n FROM d") == [("A", "typed")]


def test_cancelling_a_master_conflict_keeps_the_detail_edit(tmp_path) -> None:
    path, master, detail = master_detail(tmp_path)
    detail.set_field("n", "typed")
    master.set_field("t", "mine")
    run(path, "UPDATE m SET t = 'theirs'")
    with pytest.raises(runtime.DataConflictError):
        master.post()
    master.cancel()
    assert master.field("t") == "theirs" and detail.pending("n") == "typed"


def test_a_detail_told_when_its_untouched_new_record_is_dropped(tmp_path) -> None:
    path, master, detail = master_detail(tmp_path)
    detail.append()
    master.set_field("t", "mine")
    run(path, "UPDATE m SET t = 'theirs'")
    heard = []
    detail.subscribe(heard.append)
    with pytest.raises(runtime.DataConflictError):
        master.insert({"t": "new"})
    assert detail.count == 1 and heard, "a grid would still show the dropped record"


def test_a_refused_grid_cell_keeps_the_edits_of_other_fields(screen, people_db, errors) -> None:
    source = open_table(people_db, "person", screen)
    grid = runtime.DBGrid(screen, editable=True)
    grid.pack()
    grid.attach(source)
    screen.update()
    source.set_field("city", "typed in the form")
    screen.update()
    x, y, width, height = grid.bbox("0", "#2")
    for _click in range(2):
        grid.event_generate("<ButtonPress-1>", x=x + width // 2, y=y + height // 2)
        grid.event_generate("<ButtonRelease-1>", x=x + width // 2, y=y + height // 2)
    screen.update()
    entry = next(w for w in grid.winfo_children() if isinstance(w, ttk.Entry))
    run(people_db, "UPDATE person SET name = 'Theirs' WHERE id = 1")
    entry.delete(0, "end")
    entry.insert(0, "Mine")
    entry.focus_force()
    entry.event_generate("<Return>")
    screen.update()
    assert len(errors) == 1 and person(people_db)[0] == "Theirs"
    assert source.pending("city") == "typed in the form" and grid.set("0", "city") == "typed in the form"


def test_a_table_of_more_than_a_thousand_columns_can_still_be_written(tmp_path) -> None:
    columns = ", ".join(f"c{number} TEXT" for number in range(1200))
    path = make(tmp_path, f"CREATE TABLE wide(id INTEGER PRIMARY KEY, {columns}); INSERT INTO wide(id) VALUES (1);")
    source = open_table(path, "wide")
    source.update({"c7": "x"})
    source.delete()
    assert source.count == 0
