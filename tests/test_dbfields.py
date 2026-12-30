"""The data-aware editors of tkraft.dbfields and the form built from a table, on real SQLite files."""

from __future__ import annotations

import datetime
import sqlite3
import tkinter as tk

import pytest

from tkraft import cards, dbfields, runtime, theme

SCHEMA = """
CREATE TABLE country(id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER, height REAL, born DATE, seen DATETIME,
    wakes TIME, vip BOOLEAN, member BOOLEAN NOT NULL DEFAULT 0, country_id INTEGER REFERENCES country(id),
    note MEMO, photo BLOB);
INSERT INTO country VALUES (1, 'Portugal'), (2, 'Japan');
INSERT INTO person VALUES (1, 'Ada', 36, 1.6500000000000001, '1815-12-10', '2030-01-02 03:04:05', '07:30:00', 1, 1, 2, 'one
two', NULL);
INSERT INTO person(id, name, born) VALUES (2, 'Bob', '10/12/1815');
"""


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "people.db"
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA)
    connection.commit()
    connection.close()
    return path


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.geometry("600x900+0+0")
    tk_root.deiconify()
    tk_root.update()
    return tk_root


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch, tk_root: tk.Tk) -> list:
    found: list = []
    monkeypatch.setattr(runtime.messagebox, "showerror", lambda _title, text, **_options: found.append(text))
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda *info: found.append(info[1]))
    return found


def run(path, statement: str) -> list:
    connection = sqlite3.connect(path)
    try:
        with connection:
            return connection.execute(statement).fetchall()
    finally:
        connection.close()


def stored(path, column: str, row: int = 1):
    return run(path, f"SELECT {column} FROM person WHERE id = {row}")[0][0]


def open_people(root, path, **options) -> runtime.DataSource:
    return runtime.DataSource(root, database=path.name, base_dir=str(path.parent), table="person", active=True, **options)


def make_form(root, source, **options) -> dbfields.DbForm:
    form = dbfields.DbForm(root, source, **options)
    form.pack(fill="x")
    root.update()
    return form


def type_into(widget: tk.Misc, text: str) -> None:
    """Replace what an entry or text holds as a user does: select all and type."""
    widget.focus_force()
    widget.update()
    if isinstance(widget, tk.Text):
        widget.delete("1.0", "end")
    else:
        widget.delete(0, "end")
        widget.event_generate("<Key>", keysym="BackSpace")
        widget.update()
    for character in text:
        widget.insert("insert", character)
        widget.event_generate("<Key>", keysym="Shift_L")
        widget.update()


def test_the_form_chooses_an_editor_for_each_kind_of_column(screen, database, errors) -> None:
    source = open_people(screen, database)
    editors = make_form(screen, source).editors
    assert {name: type(editor).__name__ for name, editor in editors.items()} == {
        "id": "DbNumber", "name": "DbText", "age": "DbNumber", "height": "DbNumber", "born": "DbDate", "seen": "DbDate",
        "wakes": "DbDate", "vip": "DbCheck", "member": "DbCheck", "country_id": "DbLookup", "note": "DbMemo", "photo": "DbImage"}
    assert editors["id"].state == "readonly" and editors["vip"].tristate and not editors["member"].tristate
    assert editors["born"].mode == "date" and editors["seen"].mode == "datetime" and editors["wakes"].mode == "time"
    assert editors["country_id"].label == "Japan" and editors["vip"].value is True
    assert editors["height"].entry.get() == "1.6500000000000001" or editors["height"].entry.get() == "1.65"


def test_moving_through_records_changes_nothing(screen, database, errors) -> None:
    source = open_people(screen, database)
    editors = make_form(screen, source).editors
    before = run(database, "SELECT * FROM person")
    events: list[str] = []
    source.subscribe(events.append)
    for _round in range(2):
        source.next()
        screen.update()
        assert editors["name"].value == "Bob" and editors["vip"].value is None and editors["note"].value == ""
        assert editors["born"].text == "10/12/1815" and editors["born"].error and editors["country_id"].label == ""
        for editor in editors.values():  # visiting a field and leaving it is no edit
            editor.focus_set()
            screen.update()
        source.first()
        screen.update()
        assert editors["born"].text == "1815-12-10" and not editors["born"].error and editors["born"].value == datetime.date(1815, 12, 10)
        for editor in editors.values():
            editor.focus_set()
            screen.update()
    assert "edit" not in events and not source.modified and run(database, "SELECT * FROM person") == before and errors == []


def test_what_is_typed_and_clicked_is_posted_with_its_type(screen, database, errors) -> None:
    source = open_people(screen, database)
    editors = make_form(screen, source).editors
    type_into(editors["name"].entry, "Ada L")
    type_into(editors["age"].entry, "37")
    type_into(editors["born"].entry, "1815-12-11")
    assert editors["born"].entry.get() == "1815-12-11"  # not rewritten while it was typed
    type_into(editors["note"].text, "three\nfour")
    editors["vip"].focus_force()
    screen.update()
    editors["vip"].event_generate("<space>")
    editors["country_id"].entry.focus_force()
    screen.update()
    editors["country_id"].entry.delete(0, "end")
    editors["country_id"].entry.insert(0, "Portugal")
    editors["country_id"].entry.event_generate("<Return>")
    screen.update()
    assert source.modified and source.post()
    assert run(database, "SELECT name, age, born, note, vip, country_id, height, seen FROM person WHERE id = 1") == [
        ("Ada L", 37, "1815-12-11", "three\nfour", 0, 1, 1.6500000000000001, "2030-01-02 03:04:05")]
    assert errors == []


def test_cancel_puts_every_editor_back(screen, database, errors) -> None:
    source = open_people(screen, database)
    editors = make_form(screen, source).editors
    type_into(editors["name"].entry, "X")
    type_into(editors["born"].entry, "1900-01-01")
    type_into(editors["note"].text, "x")
    editors["vip"].toggle()
    source.cancel()
    screen.update()
    assert editors["name"].value == "Ada" and editors["born"].text == "1815-12-10" and editors["vip"].value is True
    assert editors["note"].value == "one\ntwo" and not source.modified


def test_a_refused_value_is_marked_at_its_field(screen, database, errors) -> None:
    source = open_people(screen, database)
    editors = make_form(screen, source).editors
    navigator = runtime.DBNavigator(screen)
    navigator.pack()
    navigator.attach(source)
    for name, text in (("age", "old"), ("born", "someday"), ("name", "")):
        type_into(editors[name].entry, text)
        if name == "name":
            source.set_field("name", None)
        screen.update()
        navigator.buttons["post"].invoke()
        screen.update()
        assert len(errors) == 1 and name in errors[0], (name, errors)
        assert editors[name].invalid and source.modified, name
        assert stored(database, "age") == 36 and stored(database, "born") == "1815-12-10"
        source.cancel()
        screen.update()
        assert not editors[name].invalid and editors[name].value not in ("", None)
        errors.clear()


def test_a_number_that_is_none_has_the_red_outline_once_left(screen, database, errors) -> None:
    source = open_people(screen, database)
    editors = make_form(screen, source).editors
    age = editors["age"]
    type_into(age.entry, "1.5")
    assert not age._is_invalid()  # not while typing
    editors["name"].entry.focus_force()
    screen.update()
    assert age._is_invalid()
    source.cancel()
    screen.update()
    assert not age._is_invalid() and age.value == "36"


def test_a_half_typed_date_blocks_a_move_and_escape_drops_it(screen, database, errors) -> None:
    source = open_people(screen, database)
    born = make_form(screen, source).editors["born"]
    type_into(born.entry, "1815-13")
    assert source.pending("born") == "1815-13"
    with pytest.raises(runtime.DataSourceError, match="born"):
        source.next()
    born.entry.focus_force()
    born.entry.event_generate("<Escape>")
    screen.update()
    assert born.text == "1815-12-10" and source.post() is False and stored(database, "born") == "1815-12-10"
    type_into(born.entry, "")
    assert source.post() and stored(database, "born") is None


def test_an_unreadable_stored_date_can_be_cleared(screen, database, errors) -> None:
    source = open_people(screen, database)
    born = make_form(screen, source).editors["born"]
    source.next()
    screen.update()
    type_into(born.entry, "")
    assert source.post() and stored(database, "born", 2) is None


def test_a_new_record_is_filled_and_stored(screen, database, errors) -> None:
    source = open_people(screen, database)
    editors = make_form(screen, source).editors
    source.append()
    screen.update()
    assert editors["name"].value == "" and editors["born"].value is None and editors["vip"].value is None
    type_into(editors["name"].entry, "Cyd")
    source.post()
    assert run(database, "SELECT id, name, age, vip, member, note FROM person WHERE id = 3") == [(3, "Cyd", None, None, 0, None)]
    assert editors["id"].value == "3" and errors == []


def test_read_only_fields_and_sources_lock_their_editors(screen, database, errors) -> None:
    source = open_people(screen, database, fields=[{"name": "name", "readonly": True}])
    editors = make_form(screen, source).editors
    assert editors["name"].state == "readonly" and editors["age"].state == "normal"
    locked = open_people(screen, database, readonly=True)
    other = make_form(screen, locked).editors
    assert all(other[name].state in ("readonly", "disabled") for name in other if name not in ("vip", "member"))
    assert not other["vip"].enabled
    other["vip"].event_generate("<space>")
    assert other["vip"].value is True and not other["photo"].load(__file__)
    assert str(other["photo"].load_button.cget("state")) == "disabled"


def picture(root, path, width: int = 5, height: int = 4) -> bytes:
    image = tk.PhotoImage(master=root, width=width, height=height)
    image.put("#336699", to=(0, 0, width, height))
    image.write(str(path), format="png")
    return path.read_bytes()


def test_a_picture_is_loaded_stored_shown_and_cleared(screen, database, tmp_path, monkeypatch, errors) -> None:
    data = picture(screen, tmp_path / "a.png")
    source = open_people(screen, database)
    photo = make_form(screen, source).editors["photo"]
    assert str(photo.clear_button.cget("state")) == "disabled"
    monkeypatch.setattr(dbfields.filedialog, "askopenfilename", lambda **_options: str(tmp_path / "a.png"))
    photo.load_button.focus_force()
    screen.update()
    photo.load_button.event_generate("<space>")
    screen.update()
    assert photo.value == data and str(photo.box.cget("image")) and source.post() and stored(database, "photo") == data
    source.next()
    screen.update()
    assert photo.value is None and not str(photo.box.cget("image"))
    source.first()
    screen.update()
    assert photo.value == data and str(photo.box.cget("image"))
    photo.clear()
    assert source.post() and stored(database, "photo") is None and errors == []


@pytest.mark.parametrize("content, reason", [
    (b"hello", "not a PNG"),
    (b"\x89PNG\r\n\x1a\n" + bytes(30), "damaged"),
    (b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\x7f\xff\xff\xff\x7f\xff\xff\xff", "too many pixels"),
    (None, "no such file"),
    ("large", "larger than 10 MB"),
])
def test_a_file_that_is_no_picture_is_refused(screen, database, tmp_path, content, reason, errors) -> None:
    source = open_people(screen, database)
    photo = make_form(screen, source).editors["photo"]
    file = tmp_path / "bad.png"
    if content is not None:
        file.write_bytes(bytes(dbfields.MAX_PICTURE_BYTES + 1) if content == "large" else content)
    assert photo.load(file) is False
    assert reason in photo.error and photo.message.winfo_manager() and not source.modified and photo.value is None
    source.next()
    screen.update()
    assert not photo.error and not photo.message.winfo_manager()


def test_a_lookup_follows_its_list_and_lets_go_of_it(screen, database, errors) -> None:
    source = open_people(screen, database)
    countries = runtime.DataSource(screen, database=database.name, base_dir=str(database.parent), table="country", active=True)
    shared = dbfields.DbLookup(screen, source, "country_id", countries)
    own = dbfields.DbLookup(screen, source, "country_id", "country")
    for combo in (shared, own):
        combo.pack()
    screen.update()
    countries.update({"name": "Nippon"}, key=2)
    screen.update()
    assert shared.label == "Nippon" and own.label == "Japan"
    source.refresh()
    screen.update()
    assert own.label == "Nippon" and not source.modified
    countries.append()
    screen.update()
    assert shared.items == ["Portugal", "Nippon"]
    countries.cancel()
    listeners, held = len(countries._listeners), own.rows_from
    shared.destroy()
    own.destroy()
    screen.update()
    assert len(countries._listeners) == listeners - 1 and countries.active and not held.active
    assert not source._listeners and not source._controls and errors == []


def test_bad_arguments_are_refused(screen, database) -> None:
    source = open_people(screen, database)
    with pytest.raises(TypeError, match="rows_from"):
        dbfields.DbLookup(screen, source, "country_id", 5)
    with pytest.raises(ValueError, match="nope"):
        dbfields.DbLookup(screen, source, "country_id", "country", text="nope")
    with pytest.raises(runtime.DataSourceError, match="nope"):
        dbfields.DbText(screen, source, "nope")
    for columns in (["nope"], ["name", "name"]):
        with pytest.raises(ValueError, match="columns"):
            dbfields.DbForm(screen, source, columns=columns)
    with pytest.raises(ValueError, match="open"):
        dbfields.DbForm(screen, runtime.DataSource(screen, database=database.name, table="person"))
    assert list(dbfields.DbForm(screen, source, columns=["age", "name"]).editors) == ["age", "name"]


@pytest.mark.parametrize("style, mode, contrast", [("modern", "dark", "normal"), ("win95", "light", "normal"),
                                                   ("beos", "light", "normal"), ("modern", "light", "high")])
def test_the_form_survives_themes_and_leaves_nothing_behind(screen, database, errors, style, mode, contrast) -> None:
    theme.attach(screen, {"style": style, "mode": mode, "contrast": contrast})
    source = open_people(screen, database)
    form = make_form(screen, source)
    form.editors["photo"].invalid = True
    form.editors["vip"].invalid = True
    screen.update()
    assert form.editors["vip"].find_withtag("invalid")
    form.destroy()
    screen.update()
    source.next()
    screen.update()
    assert not source._controls and not source._listeners and errors == []


@pytest.mark.parametrize("column, text", [("born", "2024-3-4"), ("wakes", "7:30")])
def test_tabbing_through_an_odd_stored_date_does_not_rewrite_it(screen, database, errors, column, text) -> None:
    run(database, f"UPDATE person SET {column} = '{text}' WHERE id = 1")
    source = open_people(screen, database)
    editor = dbfields.DbDate(screen, source, column)
    editor.pack()
    screen.update()
    editor.entry.focus_force()
    screen.update()
    screen.focus_force()
    screen.update()
    assert not source.modified and editor.text == text


def test_unreadable_typed_text_does_not_follow_to_the_next_record(screen, database, errors) -> None:
    source = open_people(screen, database)
    editor = dbfields.DbDate(screen, source, "note")  # a text column: what is no date is not stored
    other = dbfields.DbDate(screen, source, "seen")
    run(database, "UPDATE person SET seen = NULL, note = NULL")
    source.refresh()
    editor.pack()
    other.pack()
    screen.update()
    for field in (editor, other):
        field.entry.focus_force()
        screen.update()
    editor._text.set("zz")
    source.next()
    screen.update()
    assert editor.text == "" and editor.error == ""


def test_a_form_survives_a_foreign_key_to_a_missing_table(screen, tmp_path, errors) -> None:
    run(tmp_path / "broken.db", "CREATE TABLE t(id INTEGER PRIMARY KEY, r INTEGER REFERENCES nothere(id))")
    source = runtime.DataSource(screen, database="broken.db", base_dir=str(tmp_path), table="t", active=True)
    form = make_form(screen, source)
    assert isinstance(form.editors["r"], dbfields.DbNumber)


def test_a_form_in_a_card_stands_on_the_colour_of_the_card(screen, database) -> None:
    card = cards.Card(screen, "Person")
    card.pack()
    form = dbfields.DbForm(card.body, open_people(screen, database))
    form.pack()
    screen.update()
    labels = [child for child in form.winfo_children() if child.winfo_class() == "TLabel"]
    assert labels and form.cget("style") == "Surface.TFrame" and {str(label.cget("style")) for label in labels} == {"Surface.TLabel"}
    assert dbfields.DbForm(screen, open_people(screen, database)).cget("style") == "", "in a window it keeps the colour of the window"
