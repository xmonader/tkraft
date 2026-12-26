"""The list and table model: columns, typed values, change events, sorted and filtered views, feeds."""

from __future__ import annotations

import datetime
import tkinter as tk
from dataclasses import dataclass

import pytest

from tkraft.model import (
    Change,
    Column,
    Model,
    ModelView,
    TableModel,
    design_model,
    feed_combobox,
    feed_listbox,
)

PEOPLE = [
    {"name": "Cara", "age": 31, "joined": datetime.date(2020, 5, 17)},
    {"name": "adam", "age": 25, "joined": datetime.date(2019, 1, 2)},
    {"name": "Bob", "age": 31, "joined": None},
    {"name": "Dee", "age": None, "joined": datetime.date(2021, 7, 30)},
]
COLUMNS = [
    Column("name", "Name"),
    Column("age", "Age", type="int"),
    Column("joined", "Joined", type="date"),
]


def people() -> TableModel:
    return TableModel(COLUMNS, [dict(row) for row in PEOPLE])


def names(model: Model) -> list[str]:
    return [model.value(i, "name") for i in range(model.count())]


class Recorder:
    def __init__(self, model: Model) -> None:
        self.changes: list[Change] = []
        model.subscribe(self.changes.append)


# -- rows of any shape -------------------------------------------------------------------------------------------


def test_rows_may_be_dicts_tuples_lists_or_objects() -> None:
    @dataclass
    class Item:
        name: str
        age: int

    for rows in (
        [{"name": "a", "age": 1}], [("a", 1)], [["a", 1]], [Item("a", 1)],
    ):
        model = TableModel([Column("name"), Column("age", type="int")], rows)
        assert (model.value(0, "name"), model.value(0, "age")) == ("a", 1), rows
        model.set_value(0, "age", 5)
        assert model.value(0, "age") == 5, rows
    assert [c.key for c in TableModel(rows=[Item("a", 1)]).columns] == ["name", "age"]
    assert [c.key for c in TableModel(rows=[{"x": 1, "y": 2}]).columns] == ["x", "y"]
    plain = TableModel(rows=["a", "b"])
    assert [c.key for c in plain.columns] == ["value"] and plain.value(1, "value") == "b"


def test_a_tuple_row_is_replaced_not_mutated_and_a_short_row_reads_blank() -> None:
    row = ("a",)
    model = TableModel([Column("name"), Column("age", type="int")], [row])
    assert model.value(0, "age") is None
    model.set_value(0, "age", 3)
    assert model.row(0) == ("a", 3) and row == ("a",)


def test_unknown_columns_and_duplicate_keys_are_refused() -> None:
    with pytest.raises(ValueError, match="appears twice"):
        TableModel([Column("a"), Column("a")])
    model = people()
    with pytest.raises(KeyError, match="no column 'zip'"):
        model.set_value(0, "zip", 1)
    with pytest.raises(KeyError, match="the columns are name, age, joined"):
        model.column("zip")
    with pytest.raises(IndexError):
        model.remove(9)
    with pytest.raises(IndexError):
        model.insert(9, {})


# -- columns -----------------------------------------------------------------------------------------------------


def test_column_display_and_parse_round_trip() -> None:
    price = Column("price", type="float", format=",.2f")
    assert price.display(1234.5) == "1,234.50" and price.parse("1,234.5") == 1234.5
    assert Column("n", type="int").parse(" 1,000 ") == 1000 and Column("n", type="int").parse("") is None
    day = Column("d", type="date", format="%d.%m.%Y")
    assert day.display(datetime.date(2024, 3, 9)) == "09.03.2024" and day.parse("09.03.2024") == datetime.date(2024, 3, 9)
    assert day.parse("2024-03-09") == datetime.date(2024, 3, 9)  # the ISO form is always accepted
    assert Column("t", type="time").parse("13:45") == datetime.time(13, 45)
    assert Column("b", type="bool").display(True) == "\u2611" and Column("b", type="bool", format="Yes;No").display(False) == "No"
    assert Column("b", type="bool").parse("yes") is True and Column("b", type="bool").parse("0") is False
    assert Column("s", format="<{}>").display("x") == "<x>" and Column("s", format=str.upper).display("x") == "X"
    assert Column("s").display(None) == ""
    for column, text in ((Column("n", type="int"), "1.5"), (Column("f", type="float"), "abc"), (day, "31.31.2024"), (Column("b", type="bool"), "maybe")):
        with pytest.raises(ValueError):
            column.parse(text)
    with pytest.raises(ValueError, match="Enter a date like 31.12.2030"):
        day.parse("nope")


def test_column_validation_reuses_the_batch_six_rules() -> None:
    age = Column("age", type="int", required=True, minimum="0", maximum="120")
    assert age.check(30) == "" and age.check(None) == "This field is required."
    assert age.check(130) == "Enter a value from 0 to 120." and age.check(-1) == "Enter a value from 0 to 120."
    assert Column("age", type="int", minimum="0", message="Too low").check(-5) == "Too low"
    code = Column("code", pattern=r"^[A-Z]{3}$")
    assert code.check("ABC") == "" and code.check("abc") == "This does not match the expected format."
    when = Column("when", type="date", minimum="2020-01-01", maximum="2020-12-31")
    assert when.check(datetime.date(2020, 6, 1)) == ""
    assert when.check(datetime.date(2019, 1, 1)).startswith("Must be on or after 2020-01-01")
    assert when.check(datetime.date(2021, 1, 1)).startswith("Must be on or before 2020-12-31")
    with pytest.raises(ValueError, match="not a regular expression"):
        Column("x", pattern="(")
    with pytest.raises(ValueError, match="not a format for a number"):
        Column("x", type="int", format="{:q}")
    with pytest.raises(ValueError, match="type must be one of"):
        Column("x", type="money")


def test_designed_columns_and_rows_are_read_as_text() -> None:
    model = design_model(
        [{"key": "n", "type": "int"}, {"key": "ok", "type": "bool", "choices": "a, b"}, {"key": "d", "type": "date"}],
        [{"n": "7", "ok": "yes", "d": "2024-02-29"}, {"n": ""}],
    )
    assert model.row(0) == {"n": 7, "ok": True, "d": datetime.date(2024, 2, 29)}
    assert model.value(1, "n") is None and model.column("ok").choices == ("a", "b")
    with pytest.raises(ValueError, match="whole number"):
        design_model([{"key": "n", "type": "int"}], [{"n": "x"}])
    with pytest.raises(ValueError, match="no zip"):
        Column.of({"key": "n", "zip": 1})


# -- change events ------------------------------------------------------------------------------------------------


def test_every_change_is_announced_with_its_place() -> None:
    model = people()
    seen = Recorder(model)
    model.insert(1, {"name": "Eve"})
    model.append({"name": "Fay"})
    model.extend([{"name": "G"}, {"name": "H"}])
    model.update(0, name="Cora")
    model.update(2, {"name": "Evie"})
    model.set_value(3, "age", 40)
    model.remove(1)
    model.remove(0, 2)
    model.reset([{"name": "x"}])
    assert seen.changes == [
        Change("insert", 1, 1), Change("insert", 5, 1), Change("insert", 6, 2),
        Change("update", 0, 1, ("name",)), Change("update", 2, 1), Change("update", 3, 1, ("age",)),
        Change("remove", 1, 1), Change("remove", 0, 2), Change("reset"),
    ]
    assert names(model) == ["x"]


def test_a_batch_sends_one_reset_and_unsubscribe_stops_calls() -> None:
    model = people()
    seen = Recorder(model)
    with model.batch():
        model.append({"name": "x"})
        model.remove(0)
    assert seen.changes == [Change("reset")]
    calls: list[Change] = []
    stop = model.subscribe(calls.append)
    model.append({"name": "y"})
    stop()
    stop()
    model.append({"name": "z"})
    assert len(calls) == 1


def test_move_is_a_remove_and_an_insert() -> None:
    model = people()
    seen = Recorder(model)
    model.move(0, 2)
    assert names(model) == ["adam", "Bob", "Cara", "Dee"]
    assert seen.changes == [Change("remove", 0, 1), Change("insert", 2, 1)]


# -- sorting and filtering ----------------------------------------------------------------------------------------


def test_sort_is_typed_case_blind_stable_and_keeps_blanks_last() -> None:
    view = ModelView(people())
    view.sort("name")
    assert names(view) == ["adam", "Bob", "Cara", "Dee"]  # case blind
    view.sort("age")
    assert names(view) == ["adam", "Cara", "Bob", "Dee"]  # 25, 31, 31 (Cara before Bob: source order), blank last
    view.sort("age", descending=True)
    assert names(view) == ["Cara", "Bob", "adam", "Dee"]  # ties keep source order, blank still last
    view.sort("joined")
    assert names(view) == ["adam", "Cara", "Dee", "Bob"]
    view.sort(None)
    assert names(view) == names(people())
    ints = TableModel([Column("n", type="int")], [{"n": n} for n in (10, 9, 100, 2)])
    by_size = ModelView(ints)
    by_size.sort("n")
    assert [by_size.value(i, "n") for i in range(4)] == [2, 9, 10, 100]  # numbers, not text
    with pytest.raises(ValueError, match="cannot be sorted"):
        locked = ModelView(TableModel([Column("n", sortable=False)], [{"n": 1}]))
        locked.sort("n")


def test_a_heading_click_cycles_ascending_descending_off() -> None:
    view = ModelView(people())
    assert view.cycle_sort("age") == ("age", False)
    assert view.cycle_sort("age") == ("age", True)
    assert view.cycle_sort("age") is None
    view.cycle_sort("age")
    assert view.cycle_sort("name") == ("name", False)


def test_filters_by_column_text_and_by_function_combine() -> None:
    view = ModelView(people())
    view.set_text_filter("name", "A")  # case blind, anywhere in the text
    assert names(view) == ["Cara", "adam"]
    view.set_filter(lambda record: record["age"] is not None and record.age > 30)
    assert names(view) == ["Cara"]
    view.set_text_filter("name", "")
    view.set_filter(None)
    assert view.count() == 4
    view.set_text_filter("joined", "2019")  # matched against the text shown
    assert names(view) == ["adam"]
    view.clear_filters()
    assert view.count() == 4 and view.text_filters == {}
    with pytest.raises(KeyError):
        view.set_text_filter("zip", "x")


def test_the_view_maps_rows_both_ways_and_writes_through() -> None:
    model = people()
    view = ModelView(model)
    view.sort("name")
    assert view.source_index(0) == 1 and view.view_index(1) == 0
    view.set_filter(lambda r: r["name"] == "Dee")
    assert view.view_index(0) is None and view.view_index(3) == 0
    view.set_value(0, "age", 50)
    assert model.value(3, "age") == 50


def test_view_follows_source_changes_without_rebuilding_when_sorted() -> None:
    model = people()
    view = ModelView(model)
    view.sort("name")
    seen = Recorder(view)
    model.append({"name": "Carl", "age": 3})
    assert names(view) == ["adam", "Bob", "Cara", "Carl", "Dee"] and seen.changes == [Change("insert", 3, 1)]
    seen.changes.clear()
    model.set_value(0, "age", 99)  # an unsorted column: the row stays
    assert seen.changes == [Change("update", view.view_index(0), 1, ("age",))]
    seen.changes.clear()
    model.set_value(0, "name", "Zed")  # the sort key changes: the row moves
    assert names(view) == ["adam", "Bob", "Carl", "Dee", "Zed"]
    assert seen.changes == [Change("remove", 2, 1), Change("insert", 4, 1)]
    seen.changes.clear()
    model.remove(1)  # source row 1 is "adam"
    assert names(view) == ["Bob", "Carl", "Dee", "Zed"] and seen.changes == [Change("remove", 0, 1)]
    assert [view.row(i)["name"] for i in range(4)] == names(view)


def test_view_descending_insert_keeps_the_stable_rule() -> None:
    model = TableModel([Column("k", type="int"), Column("tag")], [{"k": 1, "tag": "a"}, {"k": 2, "tag": "b"}])
    view = ModelView(model)
    view.sort("k", descending=True)
    model.append({"k": 2, "tag": "c"})  # ties after "b": source order
    model.append({"k": None, "tag": "blank"})
    model.insert(0, {"k": 2, "tag": "first"})  # ties before "b"
    assert [view.value(i, "tag") for i in range(view.count())] == ["first", "b", "c", "a", "blank"]
    fresh = ModelView(model)
    fresh.sort("k", descending=True)
    assert [fresh.value(i, "tag") for i in range(5)] == [view.value(i, "tag") for i in range(5)]


def test_filtered_view_gains_and_loses_rows_as_they_change() -> None:
    model = people()
    view = ModelView(model)
    view.set_text_filter("name", "a")
    seen = Recorder(view)
    assert names(view) == ["Cara", "adam"]
    model.set_value(2, "name", "Barb")  # now matches
    assert names(view) == ["Cara", "adam", "Barb"] and seen.changes == [Change("insert", 2, 1)]
    model.set_value(0, "name", "Cody")  # no longer matches
    assert names(view) == ["adam", "Barb"] and seen.changes[-1] == Change("remove", 0, 1)
    model.insert(0, {"name": "Zoe"})  # filtered out, but everything after shifts
    model.insert(0, {"name": "Ana"})
    assert names(view) == ["Ana", "adam", "Barb"]
    assert [view.source_index(i) for i in range(3)] == [0, 3, 4]
    model.remove(0, 3)  # Ana, Zoe and Cody (hidden) go; adam and Barb stay
    assert names(view) == ["adam", "Barb"] and [view.source_index(i) for i in range(2)] == [0, 1]


def test_view_after_every_kind_of_change_equals_a_fresh_view() -> None:
    """The incremental result must be what a rebuild gives, for a run of mixed changes."""
    import random

    generator = random.Random(7)
    model = TableModel([Column("n", type="int"), Column("s")], [{"n": generator.randint(0, 9), "s": "x" * generator.randint(0, 3)} for _ in range(30)])
    view = ModelView(model)
    view.sort("n", descending=True)
    view.set_text_filter("s", "x")
    for _ in range(300):
        action = generator.choice(["insert", "remove", "set_n", "set_s", "reset_rare"])
        if action == "insert":
            model.insert(generator.randint(0, model.count()), {"n": generator.choice([None, *range(10)]), "s": "x" * generator.randint(0, 3)})
        elif action == "remove" and model.count() > 3:
            model.remove(generator.randrange(model.count()), generator.randint(1, 2))
        elif action == "set_n" and model.count():
            model.set_value(generator.randrange(model.count()), "n", generator.choice([None, *range(10)]))
        elif action == "set_s" and model.count():
            model.set_value(generator.randrange(model.count()), "s", "x" * generator.randint(0, 3))
        fresh = ModelView(model)
        fresh.sort("n", descending=True)
        fresh.set_text_filter("s", "x")
        assert [view.source_index(i) for i in range(view.count())] == [fresh.source_index(i) for i in range(fresh.count())], action


def test_unsorted_unfiltered_view_passes_changes_straight_through() -> None:
    model = people()
    view = ModelView(model)
    seen = Recorder(view)
    model.insert(2, {"name": "New"})
    model.remove(0)
    assert seen.changes == [Change("insert", 2, 1), Change("remove", 0, 1)]
    assert view.count() == 4 and view.identity


# -- a model that is not a list in memory ---------------------------------------------------------------------------


class Numbers(Model):
    """Rows computed on demand (what a database model looks like to a view). Its ``order`` is called with
    the sort and filters, so a real one can turn them into SQL; this one records the call."""

    def __init__(self, count: int) -> None:
        super().__init__()
        self.columns = [Column("n", type="int"), Column("square", type="int")]
        self._count = count
        self.asked: list[tuple] = []

    def count(self) -> int:
        return self._count

    def value(self, index: int, key: str) -> int:
        return index if key == "n" else index * index

    def order(self, sort, texts, predicate):
        self.asked.append((sort, dict(texts)))
        if sort == ("n", True) and not texts and predicate is None:
            return range(self._count - 1, -1, -1)
        return super().order(sort, texts, predicate)


def test_a_database_style_model_plugs_into_the_view() -> None:
    model = Numbers(1000)
    view = ModelView(model)
    assert view.count() == 1000 and view.value(5, "square") == 25
    view.sort("n", descending=True)
    assert model.asked == [(("n", True), {})] and view.value(0, "n") == 999
    view.set_text_filter("square", "81")
    shown = [view.value(i, "n") for i in range(view.count())]
    assert shown == sorted(shown, reverse=True) and 9 in shown and all("81" in str(n * n) for n in shown)
    assert model.asked[-1] == (("n", True), {"square": "81"})
    with pytest.raises(TypeError, match="read only"):
        view.set_value(0, "n", 1)
    assert not view.editable
    model._count = 1001
    model.notify(Change("reset"))
    assert view.count() == len([i for i in range(1001) if "81" in str(i * i)])


# -- feeding the Tk widgets that already exist ---------------------------------------------------------------------


def test_a_listbox_follows_the_model_line_by_line(tk_root: tk.Tk) -> None:
    box = tk.Listbox(tk_root)
    model = people()
    feed = feed_listbox(box, model, "name")
    assert box.get(0, tk.END) == ("Cara", "adam", "Bob", "Dee")
    box.selection_set(1)
    model.insert(0, {"name": "New"})
    assert box.get(0, tk.END)[:2] == ("New", "Cara")
    model.set_value(2, "name", "ADAM")  # the selected line keeps its selection
    assert box.get(2) == "ADAM" and box.curselection() == (2,)
    model.set_value(2, "age", 1)  # another column: untouched
    model.remove(0, 2)
    assert box.get(0, tk.END) == ("ADAM", "Bob", "Dee")
    model.reset([{"name": "z", "age": 1, "joined": None}])
    assert box.get(0, tk.END) == ("z",)
    feed.detach()
    model.append({"name": "late"})
    assert box.get(0, tk.END) == ("z",)
    with pytest.raises(KeyError):
        feed_listbox(box, model, "nope")


def test_a_listbox_fed_from_a_plain_list_and_a_view_shows_formatted_text(tk_root: tk.Tk) -> None:
    box = tk.Listbox(tk_root)
    feed_listbox(box, ["b", "a"])
    assert box.get(0, tk.END) == ("b", "a")
    view = ModelView(people())
    view.sort("age")
    shown = tk.Listbox(tk_root)
    feed_listbox(shown, view, "age")
    assert shown.get(0, tk.END) == ("25", "31", "31", "")


def test_a_listbox_stops_following_when_destroyed(tk_root: tk.Tk) -> None:
    box = tk.Listbox(tk_root)
    model = people()
    feed_listbox(box, model, "name")
    assert len(model._subscribers) == 1
    box.destroy()
    assert model._subscribers == []
    model.append({"name": "x"})  # no TclError from a dead widget


def test_a_combobox_takes_its_list_from_a_column(tk_root: tk.Tk) -> None:
    from tkinter import ttk

    combo = ttk.Combobox(tk_root)
    combo.set("typed")
    model = people()
    feed_combobox(combo, model, "name")
    assert tuple(combo.cget("values")) == ("Cara", "adam", "Bob", "Dee")
    model.append({"name": "Eve"})
    assert tuple(combo.cget("values"))[-1] == "Eve" and combo.get() == "typed"


def test_a_reset_that_makes_a_column_unsortable_takes_it_out_of_the_sort() -> None:
    source = TableModel([{"key": "a"}, {"key": "b"}], [(1, 2), (0, 3)])
    view = ModelView(source)
    view.sort_columns = [("a", False)]
    source.columns = [Column("a", sortable=False), Column("b")]
    source.notify(Change("reset"))
    assert view.sort_columns == []
    view.cycle_sort("b", add=True)  # raised ValueError
    assert view.sort_columns == [("b", False)]
