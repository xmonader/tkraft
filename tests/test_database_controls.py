"""DataSource controls: a LookupCombo bound to a field, and the column alignment of a DBGrid."""

from __future__ import annotations

import datetime
import os
import sqlite3
import tkinter as tk
from tkinter import ttk

import pytest

from tkraft import lookup, pickers, runtime, theme, tree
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
