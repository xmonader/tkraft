"""The calculation of a pivot table: groups, totals from the data, blanks, sorting, folding and the table for a file."""

from __future__ import annotations

import datetime
import decimal
import math
from typing import Any

import pytest

from tkraft import model, pivot_data
from tkraft.pivot_data import Data, Value

D = datetime.date
SALES: list[dict[str, Any]] = [
    {"city": "Oslo", "item": "tea", "year": 2029, "total": 10.0, "who": "ana"},
    {"city": "Oslo", "item": "tea", "year": 2030, "total": 20.0, "who": "ana"},
    {"city": "Oslo", "item": "tea", "year": 2030, "total": 60.0, "who": "bo"},
    {"city": "Oslo", "item": "milk", "year": 2030, "total": 2.0, "who": "cy"},
    {"city": "Rome", "item": "tea", "year": 2029, "total": 8.0, "who": "ana"},
]


def measures(*functions: str) -> list[Value]:
    return [Value("total", name) for name in functions]


def named(node: pivot_data.Node, *labels: str) -> pivot_data.Node:
    for label in labels:
        node = next(child for child in node.children if child.label == label)
    return node


def test_subtotals_and_grand_totals_come_from_the_rows_not_from_results() -> None:
    found = Data(SALES).pivot(["city", "item"], ["year"], measures("sum", "avg", "min", "max", "count"))
    everything = found.columns
    assert [found.value(found.rows, everything, n) for n in range(5)] == [100.0, 20.0, 2.0, 60.0, 5]
    oslo = named(found.rows, "Oslo")
    assert [found.value(oslo, everything, n) for n in range(5)] == [92.0, 23.0, 2.0, 60.0, 4]
    # the average of the two item averages (30 and 2) would be 16, and of the two city averages 15.5
    assert found.value(oslo, everything, 1) != 16 and found.value(found.rows, everything, 1) != 15.5
    late = named(everything, "2030")
    assert found.value(named(found.rows, "Oslo", "tea"), late, 0) == 80.0
    assert found.value(named(found.rows, "Rome"), late, 0) is None
    assert found.source(oslo, late) == [1, 2, 3] and found.source(found.rows, everything) == [0, 1, 2, 3, 4]


def test_distinct_counts_are_not_added_up() -> None:
    found = Data(SALES).pivot(["city"], ["year"], [Value("who", "distinct")])
    assert found.value(named(found.rows, "Oslo"), found.columns, 0) == 3
    assert found.value(found.rows, found.columns, 0) == 3  # ana is in both cities
    assert [found.value(found.rows, year, 0) for year in found.columns.children] == [1, 3]


def test_blanks_case_and_mixed_values() -> None:
    rows = [{"k": "A", "v": 1}, {"k": "a", "v": None}, {"k": "", "v": "n/a"}, {"k": None, "v": math.nan}, {"v": 5}, {"k": "b", "v": True}]
    found = Data(rows).pivot(["k"], [], [Value("v", "sum"), Value("v", "count"), Value("v", "distinct"), Value("v", "max")])
    assert [node.label for node in found.rows.children] == ["A", "b", "(blank)"]
    assert [found.value(named(found.rows, "A"), found.columns, n) for n in range(4)] == [1, 1, 1, 1]
    assert found.value(named(found.rows, "b"), found.columns, 0) is None  # a truth value is not a number
    blank = named(found.rows, "(blank)")
    assert found.value(blank, found.columns, 0) == 5 and found.value(blank, found.columns, 1) == 2
    assert found.value(blank, found.columns, 3) is None  # a text and a number do not compare


def test_decimals_and_floats_add_up_and_infinities_do_not_break_it() -> None:
    found = Data([{"v": decimal.Decimal("0.10")}, {"v": 0.2}, {"v": 1}]).pivot(values=[Value("v")])
    assert found.value(found.rows, found.columns, 0) == decimal.Decimal("1.30")
    for numbers in ([math.inf, -math.inf], [1e308, 1e308], [decimal.Decimal("Infinity"), decimal.Decimal("-Infinity")]):
        found = Data([{"v": number} for number in numbers]).pivot(values=[Value("v")])
        assert found.value(found.rows, found.columns, 0) in (None, math.inf)
    found = Data([{"v": 0.1}] * 10).pivot(values=[Value("v")])
    assert found.value(found.rows, found.columns, 0) == 1.0


def test_dates_group_and_read_and_min_is_a_date() -> None:
    rows = [{"when": D(2030, 1, 2), "v": 1}, {"when": D(2029, 5, 1), "v": 2}]
    found = Data(rows).pivot(["when"], [], [Value("when", "min")])
    assert [node.label for node in found.rows.children] == ["2029-05-01", "2030-01-02"]
    assert found.value(found.rows, found.columns, 0) == D(2029, 5, 1) and found.text(D(2029, 5, 1), 0) == "2029-05-01"


def test_a_model_is_read_with_its_types_and_formulas() -> None:
    table = model.TableModel([{"key": "q", "type": "int"}, {"key": "p", "type": "float", "format": ",.1f"}, {"key": "t", "type": "float", "formula": "q * p"}],
                             [{"q": 3, "p": 2000.0}, {"q": 1, "p": 0.5}])
    data = Data(table)
    found = data.pivot(values=[Value("t"), Value("q"), Value("p", "max")])
    total = found.value(found.rows, found.columns, 0)
    assert total == 6000.5 and found.value(found.rows, found.columns, 1) == 4
    assert found.text(2000.0, 2) == "2,000.0" and found.heading(0) == "Sum of t"
    assert data.usual_function("p") == "sum" and Data(SALES).usual_function("city") == "count"


def test_excluded_values_leave_their_rows_out() -> None:
    data = Data(SALES)
    found = data.pivot(["city"], [], measures("sum"), {"item": {model.group_key(data.column("item"), "tea")}})
    assert found.count == 1 and [node.label for node in found.rows.children] == ["Oslo"] and found.value(found.rows, found.columns, 0) == 2.0
    assert data.pivot(["city"], [], measures("sum"), {"city": set(data.keys("city"))}).count == 0


def test_the_columns_lines_order_and_folding() -> None:
    found = Data(SALES).pivot(["city", "item"], ["year", "item"], measures("sum"))
    paths = [(column.label if column.parent else "all", column.depth) for column, _ in found.column_list()]
    assert paths == [("tea", 2), ("2029", 1), ("milk", 2), ("tea", 2), ("2030", 1), ("all", 0)]
    found = Data(SALES).pivot(["city", "item"], ["year"], measures("sum"))
    assert [node.label for node in found.lines()] == ["Oslo", "milk", "tea", "Rome", "tea", ""]
    by_value = found.lines(found.order((found.columns, 0, False)))
    assert [node.label for node in by_value] == ["Rome", "tea", "Oslo", "milk", "tea", ""]
    y2029 = found.columns.children[0]
    low = found.lines(found.order((y2029, 0, False)))
    assert [node.label for node in low][:4] == ["Rome", "tea", "Oslo", "tea"]  # milk has nothing in 2029: last
    high = found.lines(found.order((y2029, 0, True)))
    assert [node.label for node in high][:4] == ["Oslo", "tea", "milk", "Rome"]
    assert [node.label for node in found.lines(found.order((None, 0, True)))] == ["Rome", "tea", "Oslo", "tea", "milk", ""]
    oslo = named(found.rows, "Oslo")
    assert [node.label for node in found.lines(folded=[oslo.path])] == ["Oslo", "Rome", "tea", ""]


def test_the_table_for_a_file_has_a_column_for_each_row_field_and_typed_numbers() -> None:
    found = Data(SALES).pivot(["city", "item"], ["year"], measures("sum", "count"))
    table, head = found.table(found.lines(), found.column_list())
    assert head == 2
    assert table[0] == ["", "", "2029", "", "2030", "", "Total", ""]
    assert table[1] == ["city", "item", *["Sum of total", "Count of total"] * 3]
    assert table[2] == ["Oslo", "", 10.0, 1, 82.0, 3, 92.0, 4]
    assert table[3] == ["Oslo", "milk", None, None, 2.0, 1, 2.0, 1]
    assert table[-1] == ["Total", "", 18.0, 2, 82.0, 3, 100.0, 5]


def test_headings_of_two_column_fields() -> None:
    found = Data(SALES).pivot(["city"], ["year", "item"], measures("sum"))
    table, head = found.table(found.lines(), found.column_list())
    assert head == 2 and table[0] == ["", "2029", "", "2030", "", "", "Total"] and table[1] == ["city", "tea", "Total", "milk", "tea", "Total", ""]


def test_empty_data_and_no_fields() -> None:
    for data in (Data(), Data([])):
        found = data.pivot()
        assert found.count == 0 and found.lines() == [found.rows] and found.column_list() == []
        assert found.table(found.lines(), [])[0] == [[""], ["Total"]]
    found = Data(SALES).pivot(values=measures("sum"))
    assert [(column.depth, value) for column, value in found.column_list()] == [(0, 0)]


def test_other_values_share_the_groups() -> None:
    found = Data(SALES).pivot(["city"], [], measures("sum"))
    other = found.with_values(measures("max"))
    assert other.value(other.rows, other.columns, 0) == 60.0 and found.value(found.rows, found.columns, 0) == 100.0


@pytest.mark.parametrize(("make", "word"), [
    (lambda: Data("abc"), "data"), (lambda: Data({"a": 1}), "data"), (lambda: Data([1]), "data"), (lambda: Data([{1: 2}]), "key"),
    (lambda: Data(SALES).pivot(["nope"]), "nope"), (lambda: Data(SALES).pivot(values=[Value("nope")]), "nope"),
    (lambda: Data(SALES).pivot(["city"] * 9), "At most"), (lambda: Value("total", "median"), "median"), (lambda: Value(""), "key"),
    (lambda: Value("total", format="q"), "format"),
])
def test_bad_arguments(make: Any, word: str) -> None:
    with pytest.raises(ValueError, match=word):
        make()


def test_too_many_columns_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pivot_data, "MAX_COLUMNS", 3)
    with pytest.raises(ValueError, match="more than 3"):
        Data(SALES).pivot([], ["who", "year"], measures("sum")).column_list()


def test_a_whole_number_format_for_a_count():
    data = pivot_data.Data([{"v": 1}] * 1200)
    found = data.pivot(values=[pivot_data.Value("v", "count", format=",d")])
    assert found.text(found.value(found.rows, found.columns, 0), 0) == "1,200"


def test_a_signaling_nan_is_blank():
    data = pivot_data.Data([{"v": decimal.Decimal("sNaN")}, {"v": decimal.Decimal(1)}])
    found = data.pivot(rows=["v"], values=[pivot_data.Value("v", "sum"), pivot_data.Value("v", "count")])
    assert [found.value(found.rows, found.columns, n) for n in (0, 1)] == [1, 1]
