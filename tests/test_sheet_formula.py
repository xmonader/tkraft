"""The formulas of a sheet: reading, computing, recalculating, limits, and references that follow the cells."""

from __future__ import annotations

import random
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tkraft import sheet_formula as sf
from tkraft.sheet_formula import Engine


def engine(cells: dict[str, str] | None = None, rows: int = 100, columns: int = 26) -> Engine:
    made = Engine(rows, columns)
    put(made, cells or {})
    return made


def put(target: Engine, cells: dict[str, str]) -> set[str]:
    return {sf.cell_name(*where) for where in target.set_many({sf.parse_cell(name): text for name, text in cells.items()})}


def at(target: Engine, name: str) -> Any:
    value = target.value(*sf.parse_cell(name))
    return str(value) if isinstance(value, sf.CellError) else value


def source(target: Engine, name: str) -> str:
    return target.source(*sf.parse_cell(name))


def result(formula: str, **cells: str) -> Any:
    return at(engine({**cells, "Z99": formula}), "Z99")


# -- names of cells ----------------------------------------------------------------------------------


def test_columns_have_the_letters_of_a_spreadsheet() -> None:
    assert [sf.column_name(index) for index in (0, 25, 26, 51, 52, 701, 702, 16383)] == ["A", "Z", "AA", "AZ", "BA", "ZZ", "AAA", "XFD"]
    assert all(sf.column_index(sf.column_name(index)) == index for index in range(0, 16384, 7))
    assert sf.parse_cell("b$3") == (2, 1) and sf.cell_name(2, 1) == "B3"
    assert sf.parse_range("B9:A1") == (0, 0, 8, 1) and sf.parse_range("C2") == (1, 2, 1, 2)


@pytest.mark.parametrize("bad", ["", "A0", "1A", "A1:", "A1:B2:C3", "AAAA1", "XFE1", "A1048577", "A-1", None, 7])
def test_a_bad_cell_name_is_refused(bad: Any) -> None:
    with pytest.raises(ValueError, match="cell"):
        sf.parse_range(bad)


# -- what is typed -----------------------------------------------------------------------------------


@pytest.mark.parametrize(("typed", "value"), [
    ("", None), ("12", 12), (" -3.5 ", -3.5), ("+4", 4), ("1,234,567.5", 1234567.5), ("50%", 0.5), ("1e3", 1000), (".5", 0.5), ("true", True),
    ("FALSE", False), ("hello", "hello"), ("12 apples", "12 apples"), ("1,23", "1,23"), ("0,123", "0,123"), ("007", "007"), ("0", 0), ("0.5", 0.5), ("'12", "12"),
    ("'=A1", "=A1"), ("'tis", "'tis"), ("''tis", "'tis"), ("'@home", "@home"), ("'-abc", "-abc"), ("''-a", "'-a"), ("=", "="), ("1e999", "1e999"), ("9" * 5000, "9" * 5000), ("\u0663", "\u0663"),
    ("inf", "inf"), ("nan", "nan"), ("1_000", "1_000"),
])
def test_typed_text_becomes_a_number_a_truth_value_or_text(typed: str, value: Any) -> None:
    found = sf.read_input(typed)
    assert found == value and type(found) in ({type(value), float, int} if isinstance(value, int | float) and not isinstance(value, bool) else {type(value)})


def test_any_text_can_be_written_so_that_it_is_read_back_as_text() -> None:
    letters = "'=1a.%, -+@0TRUE"
    chance = random.Random(4)
    for text in ["", "'", "''", "'=", "=1", "TRUE", "'tis", "''tis", *("".join(chance.choices(letters, k=chance.randint(1, 5))) for _ in range(3000))]:
        if text:
            assert engine({"A1": sf.text_source(text)}).value(0, 0) == text


def test_numbers_are_written_with_at_most_fifteen_digits() -> None:
    assert [sf.number_text(value) for value in (3, 3.0, -0.0, 0.1 + 0.2, 1 / 3, 1e21, 1.5e-7, True)] == [
        "3", "3", "0", "0.3", "0.333333333333333", "1E+21", "1.5E-07", "TRUE"]


# -- operators ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(("formula", "value"), [
    ("=1+2*3", 7), ("=(1+2)*3", 9), ("=2^3^2", 64), ("=-2^2", 4), ("=10-2-3", 5), ("=8/4/2", 1), ("=7/2", 3.5), ("=50%*4", 2), ("=-5%", -0.05),
    ("=1+2&3", "33"), ('="a"&"b""c"', 'ab"c'), ("=1&TRUE", "1TRUE"), ("=1<2", True), ("=2<=1", False), ("=1<>1", False), ('="A"="a"', True),
    ('="b">"A"', True), ('="1"=1', False), ('=99<"a"', True), ('="z"<FALSE', True), ("=0.1+0.2=0.3", True), ('="3"+4', 7), ("=TRUE+1", 2),
    ("=--3", 3), ("=+3", 3), ("= 1 + 1 ", 2), ("=2^0.5", 2 ** 0.5), ("=2^-1", 0.5), ("=1e2", 100), ("=.5+1.", 1.5), ("=3=3=TRUE", True),
])
def test_operators_bind_and_compute_as_in_a_spreadsheet(formula: str, value: Any) -> None:
    found = result(formula)
    assert found == value and isinstance(found, bool) == isinstance(value, bool)


def test_an_empty_cell_is_zero_or_no_text() -> None:
    assert result("=A1+1") == 1 and result('=A1&"x"') == "x" and result("=A1") == 0
    assert result("=A1=0") is True and result('=A1=""') is True and result("=A1=B1") is True


@pytest.mark.parametrize(("formula", "code"), [
    ("=1/0", "#DIV/0!"), ("=0^-1", "#DIV/0!"), ('="x"+1', "#VALUE!"), ("=NOPE(1)", "#NAME?"), ("=nope", "#NAME?"), ("=A101", "#REF!"),
    ("=AA1", "#REF!"), ("=SUM(A1:A101)", "#REF!"), ("=A1:A3", "#VALUE!"), ("=A1:A3+1", "#VALUE!"), ("=1+", "#VALUE!"), ("=(1", "#VALUE!"),
    ("=1 2", "#VALUE!"), ('="abc', "#VALUE!"), ("=#REF!+1", "#REF!"), ("=9^9^9^9", "#VALUE!"), ("=(-1)^0.5", "#VALUE!"), ("=1e999", "#VALUE!"),
    ("=IF()", "#VALUE!"), ("=ABS(1,2)", "#VALUE!"), ("=__import__(1)", "#NAME?"), ("=A1.__class__", "#NAME?"), ("=[1]", "#VALUE!"), ("=)", "#VALUE!"),
    ("=1/0+nope", "#DIV/0!"),
])
def test_errors_are_values(formula: str, code: str) -> None:
    assert result(formula) == code


def test_an_error_says_why() -> None:
    made = engine({"A1": "=1+", "A2": "=NOPE(1)", "A3": "=IF()"})
    reasons = [made.value(row, 0).reason for row in range(3)]
    assert "end" in reasons[0] and "NOPE" in reasons[1] and "IF" in reasons[2]


# -- functions ---------------------------------------------------------------------------------------


DATA = {"A1": "1", "A2": "2.5", "A3": "text", "A4": "TRUE", "A5": "", "A6": "-4", "B1": "10"}


@pytest.mark.parametrize(("formula", "value"), [
    ("=SUM(A1:A6)", -0.5), ("=sum(a1:b6, 100)", 109.5), ("=SUM()", "#VALUE!"), ("=SUM(A3)", 0), ('=SUM("3",TRUE)', 4), ('=SUM("x")', "#VALUE!"),
    ("=AVERAGE(A1:A2)", 1.75), ("=AVERAGE(A3)", "#DIV/0!"), ("=MIN(A1:A6)", -4), ("=MAX(A1:B6)", 10), ("=MAX(A3)", 0), ("=COUNT(A1:B6)", 4),
    ('=COUNT(1,"2","x",TRUE,1/0)', 3), ("=IF(A1>0,\"yes\",\"no\")", "yes"), ("=IF(A6>0,1)", False), ("=IF(1,2,1/0)", 2), ("=IF(0,1/0,3)", 3),
    ('=IF("x",1,2)', "#VALUE!"), ("=IF(1/0,1,2)", "#DIV/0!"), ("=IF(TRUE,,2)", 0), ("=ROUND(2.675,2)", 2.68), ("=ROUND(-2.5,0)", -3), ("=ROUND(1234,-2)", 1200),
    ("=ROUND(2.5)", 3), ("=ROUND(1.5,99999)", 1.5), ("=ROUND(15,-99999)", 0), ("=ROUND(1e300,2)", 1e300), ("=ROUND(1.79E308,-308)", "#VALUE!"), ("=ABS(A6)", 4), ('=LEN("abcd")', 4), ("=LEN(A5)", 0),
    ("=LEN(12.5)", 4), ('=CONCAT(A1:A4,"-",B1)', "12.5textTRUE-10"), ("=CONCAT(1/0)", "#DIV/0!"), ("=SUM($A$1:A$2)", 3.5), ("=SUM(B1:A1)", 11),
])
def test_functions(formula: str, value: Any) -> None:
    found = result(formula, **DATA)
    assert found == pytest.approx(value) if isinstance(value, float) else found == value


def test_the_first_error_of_a_range_passes_through_but_count_skips_it() -> None:
    cells = {"A1": "1", "A2": "=1/0", "A3": '="x"*1'}
    assert result("=SUM(A1:A3)", **cells) == "#DIV/0!" and result("=MAX(A3,A1:A2)", **cells) == "#VALUE!" and result("=COUNT(A1:A3)", **cells) == 1


# -- recalculation -----------------------------------------------------------------------------------


def test_only_what_depends_on_a_change_is_computed_again() -> None:
    made = engine({"A1": "1", "B1": "5", "A2": "=A1+1", "A3": "=A2+1", "B2": "=B1*2", "C1": "=SUM(A1:A3)"})
    assert at(made, "C1") == 6
    assert put(made, {"A1": "10"}) == {"A1", "A2", "A3", "C1"}
    assert made.evaluated == 3 and at(made, "C1") == 33 and at(made, "B2") == 10
    assert put(made, {"D9": "8"}) == {"D9"} and made.evaluated == 0


def test_a_result_that_stays_the_same_stops_the_chain() -> None:
    made = engine({"A1": "5", "A2": "=IF(A1>0,1,2)", "A3": "=A2*2", "A4": "=SUM(A2:A3)"})
    assert put(made, {"A1": "7"}) == {"A1"} and made.evaluated == 1
    assert put(made, {"A1": "-1"}) == {"A1", "A2", "A3", "A4"} and made.evaluated == 3 and at(made, "A4") == 6


def test_each_cell_is_computed_once_and_after_what_it_reads() -> None:
    cells = {"A1": "1"}
    for row in range(2, 40):  # every cell reads all above it: a naive recalculation doubles its work with each row
        cells[f"A{row}"] = f"=SUM(A$1:A{row - 1})+A{row - 1}*0"
    made = engine(cells)
    assert at(made, "A39") == 2 ** 37
    put(made, {"A1": "3"})
    assert made.evaluated == 38 and at(made, "A39") == 3 * 2 ** 37


def test_a_very_long_chain_does_not_run_out_of_stack() -> None:
    made = engine({"A1": "1", **{f"A{row}": f"=A{row - 1}+1" for row in range(2, 20001)}}, rows=20000)
    assert at(made, "A20000") == 20000
    put(made, {"A1": "2"})
    assert at(made, "A20000") == 20001


def test_an_emptied_cell_and_a_replaced_formula_are_forgotten() -> None:
    made = engine({"A1": "1", "A2": "=A1", "A3": "=COUNT(A1:A2)"})
    put(made, {"A1": ""})
    assert at(made, "A2") == 0 and at(made, "A3") == 1 and made.source(0, 0) == "" and (0, 0) not in dict(made.items())
    put(made, {"A2": "7"})
    assert put(made, {"A1": "5"}) == {"A1", "A3"}, "A2 no longer reads A1"


def test_random_edits_give_what_a_fresh_sheet_gives() -> None:
    chance = random.Random(11)
    names = [f"{column}{row}" for column in "ABCD" for row in range(1, 9)]

    def content() -> str:
        one, two = chance.choice(names), chance.choice(names)
        return chance.choice(["", str(chance.randint(-5, 5)), "word", f"={one}+{two}", f"=SUM({one}:{two})", f"=IF({one}>0,{two},1)", f"=COUNT({one}:{two})",
                              f"=SUM(A$1:{one})", f"=SUM({one}:D$8)", f"=1/{one}"])

    made, kept = engine(rows=8, columns=4), dict[str, str]()
    for _ in range(400):
        edit = {chance.choice(names): content() for _ in range(chance.randint(1, 3))}
        before = {name: at(made, name) for name in names}
        told = put(made, edit)
        kept.update(edit)
        fresh = engine(kept, 8, 4)
        assert {name: at(made, name) for name in names} == {name: at(fresh, name) for name in names}
        assert {name for name in names if type(before[name]) is not type(at(made, name)) or before[name] != at(made, name)} <= told


# -- cycles ------------------------------------------------------------------------------------------


def test_every_cell_of_a_cycle_says_so_and_recovers() -> None:
    made = engine({"A1": "=B1+1", "B1": "=C1", "C1": "=A1", "D1": "=A1*2", "E1": "=COUNT(A1)"})
    assert [at(made, f"{column}1") for column in "ABCD"] == ["#CYCLE!"] * 4 and at(made, "E1") == 0
    put(made, {"C1": "4"})
    assert [at(made, f"{column}1") for column in "ABCDE"] == [5, 4, 4, 10, 1]


@pytest.mark.parametrize("formula", ["=A1", "=SUM(A1:A3)", "=SUM(A1:B2)", "=IF(TRUE,1,A1)"])
def test_a_cell_that_reads_itself_is_a_cycle(formula: str) -> None:
    assert at(engine({"A1": formula}), "A1") == "#CYCLE!"


def test_a_cycle_is_the_same_whatever_was_typed_first() -> None:
    cells = {"A1": "=B1+D1", "B1": "=A1", "D1": "=COUNT(B1)", "C1": "=COUNT(A1:B1)"}
    for seed in range(12):
        order = list(cells)
        random.Random(seed).shuffle(order)
        made = engine()
        for name in order:
            put(made, {name: cells[name]})
        assert [at(made, f"{column}1") for column in "ABCD"] == ["#CYCLE!", "#CYCLE!", 0, "#CYCLE!"], order


def test_a_cycle_that_ends_in_the_word_cycle_is_still_computed_again() -> None:
    made = engine({"A1": "=COUNT(B1)", "B1": "=A1"})
    put(made, {"B1": "=#CYCLE!"})
    assert at(made, "A1") == 0


# -- limits ------------------------------------------------------------------------------------------


def test_deep_nesting_is_an_error_and_not_a_crash() -> None:
    levels = sf.MAX_DEPTH
    assert result("=" + "1=1&1+1*1^(" * levels + "1" + ")" * levels) in (True, False), "the deepest formula that is allowed"
    assert result("=" + "(" * levels + "1" + ")" * levels) == 1 and result("=" + "(" * (levels + 1) + "1" + ")" * (levels + 1)) == "#VALUE!"
    assert result("=" + "(" * 5000 + "1" + ")" * 5000) == "#VALUE!"
    assert result("=" + "ABS(" * 5000 + "1" + ")" * 5000) == "#VALUE!"
    assert result("=" + "-" * 9000 + "1") == 1 and result("=1" + "+1" * 9000) == 9001


def test_text_that_doubles_in_every_cell_stops_at_the_limit() -> None:
    made = engine({"A1": "0123456789", **{f"A{row}": f"=A{row - 1}&A{row - 1}" for row in range(2, 90)}})
    assert at(made, "A89") == "#VALUE!" and max(len(str(value)) for _where, value in made.values()) <= sf.MAX_TEXT
    assert result("=CONCAT(A1:A9)", **{f"A{row}": "x" * 30000 for row in range(1, 10)}) == "#VALUE!"
    assert result("=LEN(CONCAT(A1:A9))", **{f"A{row}": "x" * 30000 for row in range(1, 10)}) == "#VALUE!", "also inside a formula"


def test_numbers_that_square_in_every_cell_do_not_grow_without_end() -> None:
    made = engine({"A1": "9", **{f"A{row}": f"=A{row - 1}*A{row - 1}" for row in range(2, 60)}})
    assert at(made, "A59") == "#VALUE!" and isinstance(at(made, "A9"), float)


def test_a_huge_range_costs_only_the_cells_that_are_filled() -> None:
    made = Engine(sf.MAX_ROWS, sf.MAX_COLUMNS)
    put(made, {"A2": "3", "C1": "4", "B1": "=SUM(A2:XFD1048576,C1)"})
    assert at(made, "B1") == 7 and made.reads < 50


def test_running_totals_cost_one_row_each() -> None:
    count = 3000
    made = Engine(count, 3)
    made.set_many({**{(row, 0): "1" for row in range(count)}, **{(row, 1): f"=SUM(A$1:A{row + 1})" for row in range(count)}})
    assert made.value(count - 1, 1) == count and made.reads < 10 * count
    made.set_many({(0, 0): "2"})
    assert made.value(count - 1, 1) == count + 1 and made.reads < 10 * count


def test_totals_from_here_to_the_end_cost_one_row_each() -> None:
    count = 4000
    made = Engine(count, 3)
    made.set_many({**{(row, 0): "1" for row in range(count)}, **{(row, 1): f"=SUM(A{row + 1}:A${count})" for row in range(count)}})
    assert [str(made.value(row, 1)) for row in range(count)] == [str(count - row) for row in range(count)]
    assert made.reads < 20 * count
    assert len(made.set_many({(count - 1, 0): "2"})) == count + 1 and made.value(0, 1) == count + 1 and made.reads < 20 * count


def test_the_search_for_what_a_change_affects_looks_at_each_range_few_times() -> None:
    def visits(count: int) -> int:
        """How many functions are called while every row changes, with a total from each row to the end."""
        made = Engine(count, 3)
        made.set_many({(row, 1): f"=COUNT(A{row + 1}:A${count})" for row in range(count)})
        calls = 0

        def count_calls(_frame: Any, event: str, _argument: Any) -> None:
            nonlocal calls
            calls += event in ("call", "c_call")

        sys.setprofile(count_calls)
        try:
            made.set_many({(row, 0): "x" for row in range(count)})
        finally:
            sys.setprofile(None)
        return calls

    assert visits(1200) < 6 * visits(300), "four times the rows, not sixteen times the work"


def test_a_search_that_gets_too_long_computes_everything_instead(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sf, "MAX_SEARCH", 3)
    made = engine({f"{column}{row}": str(row) for column in "ABC" for row in range(1, 30)}, rows=40)
    put(made, {"E1": "=SUM(A1:C20)", "E2": "=SUM(A2:B25)", "E3": "=E1+E2", "E4": "=COUNT(C1:C40)", "F1": "=SUM(E1:E3)", "F2": "=F2"})
    told = put(made, {f"A{row}": "0" for row in range(1, 30)})
    assert [at(made, name) for name in ("E1", "E2", "E3", "E4", "F1", "F2")] == [420, 324, 744, 29, 1488, "#CYCLE!"]
    assert told == {*(f"A{row}" for row in range(1, 30)), "E1", "E2", "E3", "F1"}


def test_a_sum_is_the_same_whatever_other_ranges_there_are() -> None:
    numbers = {"A1": "1E16", "A2": "1", "A3": "-1E16", "A4": "0.1", "A5": "0.2"}
    others = {"C1": "=SUM(A2:A5)", "C2": "=SUM(A3:A5)", "C3": "=SUM(A4:A5)", "C4": "=SUM(A1:A2)", "C5": "=SUM(A1:A3)"}
    assert at(engine({**numbers, "B1": "=SUM(A1:A5)"}), "B1") == at(engine({**numbers, **others, "B1": "=SUM(A1:A5)"}), "B1") == 1.3


def test_comparing_long_texts_counts_as_work(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sf, "MAX_READS", 400_000)  # a tenth of the time
    made = Engine(100, 26)
    many = "=" + "+".join(["(Z1=Z1)"] * 4000)
    made.set_many({(0, 25): "\u00c9" * sf.MAX_TEXT, **{(row, 0): many for row in range(3)}})
    values = [made.value(row, 0) for row in range(3)]
    assert made.reads > sf.MAX_READS and isinstance(values[-1], sf.CellError) and "too much" in values[-1].reason
    assert all(value == 4000 or isinstance(value, sf.CellError) for value in values)


def test_the_steps_of_a_formula_count_as_work() -> None:
    made = engine({"A1": "=1" + "+1" * 9000})
    assert at(made, "A1") == 9001 and made.reads > 4000


def test_the_texts_that_formulas_make_have_a_limit_together() -> None:
    made = Engine(5001, 2)
    made.set_many({(0, 0): "x" * (sf.MAX_TEXT - 1), **{(row, 0): '=A$1&"1"' if row % 2 else '=CONCAT(A$1,"1")' for row in range(1, 5001)}})
    made_texts = [value for (row, _column), value in made.values() if row and isinstance(value, str)]
    assert made_texts and sum(map(len, made_texts)) < 80_000_000 and any(isinstance(value, sf.CellError) for _where, value in made.values())
    made = Engine(5001, 1)
    made.set_many({(0, 0): "x" * sf.MAX_TEXT, **{(row, 0): "=A$1" for row in range(1, 5001)}})
    assert made.value(5000, 0) == "x" * sf.MAX_TEXT, "the same text again takes no room"


def test_too_much_work_ends_with_an_error_that_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sf, "MAX_READS", 2000)
    made = Engine(300, 5)
    made.set_many({**{(row, 0): "1" for row in range(300)}, **{(row, 1): f"=SUM(A{row + 1}:A{row + 100})" for row in range(200)}})
    values = [made.value(row, 1) for row in range(200)]
    assert all(value == 100 or isinstance(value, sf.CellError) for value in values), "none is left without a result"
    failed = [value for value in values if isinstance(value, sf.CellError)]
    assert failed and all("too much" in value.reason for value in failed) and made.reads <= 2400
    monkeypatch.setattr(sf, "MAX_READS", 10 ** 7)
    made.recalculate()
    assert [made.value(row, 1) for row in range(200)] == [100] * 200


def test_bad_cells_and_sizes_are_refused_before_anything_changes() -> None:
    made = engine({"A1": "1"})
    for changes in ({(0, 0): "2", (100, 0): "x"}, {(0, 0): "2", (0, -1): "x"}, {(0, 0): "2", (1, 0): "x" * (sf.MAX_TEXT + 1)}):
        with pytest.raises(ValueError, match="cell"):
            made.set_many(changes)
    with pytest.raises(TypeError, match="text"):
        made.set_many({(0, 0): 5})  # type: ignore[dict-item]
    assert at(made, "A1") == 1
    for rows, columns in ((0, 1), (1, 0), (sf.MAX_ROWS + 1, 1), (1, sf.MAX_COLUMNS + 1), (True, 1)):
        with pytest.raises(ValueError):
            Engine(rows, columns)


def test_the_module_needs_no_window_and_runs_no_code_from_a_formula() -> None:
    text = Path(sf.__file__).read_text(encoding="utf-8")
    assert "eval(" not in text and "exec(" not in text and "compile(" not in text.replace("re.compile(", "")
    script = "import sys; sys.modules['tkinter'] = None; import tkraft.sheet_formula"
    done = subprocess.run([sys.executable, "-c", script], env={"PYTHONPATH": str(Path(sf.__file__).parents[1])}, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


# -- references follow the cells ----------------------------------------------------------------------


def test_inserted_rows_move_the_references() -> None:
    made = engine({"A1": "1", "A2": "2", "A3": "3", "B1": "=SUM(A1:A3)", "B2": "= a2 + $A$3", "C5": "=B2", "D1": "=SUM(A3:A1)"})
    made.insert("row", 1, 2)
    assert made.rows == 102 and source(made, "B1") == "=SUM(A1:A5)" and source(made, "B4") == "= A4 + $A$5" and source(made, "C7") == "=B4"
    assert source(made, "D1") == "=SUM(A5:A1)", "the order of the corners stays"
    assert at(made, "B1") == 6 and at(made, "C7") == 5 and at(made, "A2") is None
    put(made, {"A2": "10"})
    assert at(made, "B1") == 16, "the new row is in the range"


def test_deleted_rows_take_their_references_with_them() -> None:
    made = engine({f"A{row}": str(row) for row in range(1, 7)})
    put(made, {"B1": "=SUM(A2:A5)", "C1": "=A3", "D1": "=A6", "E1": "=SUM(A3:A4)", "F1": "=SUM(A3:A6)", "G1": "=SUM(A1:A3)", "B4": "=1"})
    lost = made.delete("row", 2, 2)  # rows 3 and 4
    assert made.rows == 98
    assert [source(made, f"{column}1") for column in "BCDEFG"] == ["=SUM(A2:A3)", "=#REF!", "=A4", "=SUM(#REF!)", "=SUM(A3:A4)", "=SUM(A1:A2)"]
    assert [at(made, f"{column}1") for column in "BCDEFG"] == [7, "#REF!", 6, "#REF!", 11, 3]
    assert lost[(2, 0)] == "3" and lost[(3, 1)] == "=1" and lost[(0, 2)] == "=A3" and (5, 0) not in lost


def test_columns_move_the_same_way_and_keep_absolute_signs() -> None:
    made = engine({"A1": "1", "B1": "2", "C1": "3", "D1": "=$B1+C$1", "E1": "=SUM($A1:$C1)"})
    made.insert("column", 1, 1)
    assert source(made, "E1") == "=$C1+D$1" and source(made, "F1") == "=SUM($A1:$D1)" and at(made, "F1") == 6
    made.delete("column", 2, 1)
    assert source(made, "D1") == "=#REF!+C$1" and source(made, "E1") == "=SUM($A1:$C1)" and at(made, "E1") == 4


def test_undoing_a_structural_change_gives_the_same_sheet() -> None:
    chance = random.Random(3)
    names = [f"{column}{row}" for column in "ABCDE" for row in range(1, 9)]
    for _ in range(150):
        cells = {name: chance.choice(["1", "2", f"={chance.choice(names)}", f"=SUM({chance.choice(names)}:{chance.choice(names)})", f"= {chance.choice(names).lower()}*2",
                                     f"=SUM({chance.choice(names)}:{chance.choice(['E1048576', 'XFD8', 'E9'])})"])
                 for name in chance.sample(names, 14)}
        made = engine(cells, 9, 6)
        before = (made.rows, made.columns, dict(made.items()), {where: str(value) for where, value in made.values()})
        axis, spot, count = chance.choice(["row", "column"]), chance.randint(0, 5), chance.randint(1, 3)
        act, back = (made.insert, made.delete) if chance.random() < 0.5 else (made.delete, made.insert)
        if spot + count > (made.rows if axis == "row" else made.columns):
            continue
        lost = act(axis, spot, count)
        after = engine({sf.cell_name(*where): text for where, text in made.items()}, made.rows, made.columns)
        assert {where: str(value) for where, value in made.values()} == {where: str(value) for where, value in after.values()}
        back(axis, spot, count)
        made.set_many(lost)
        assert (made.rows, made.columns, dict(made.items()), {where: str(value) for where, value in made.values()}) == before


def test_undoing_an_insert_restores_ranges_that_reach_the_last_row_or_column() -> None:
    cells = {"A1": "=SUM(B5:B1048576)", "A2": "=SUM($C$1:$C$1048576)", "A3": "=SUM(B9:XFD9)", "B6": "4", "A4": "=B1048576"}
    for axis in sf.AXES:
        made = engine(cells)
        before = {where: str(value) for where, value in made.values()}
        lost = made.insert(axis, 10, 1)
        made.delete(axis, 10, 1)
        made.set_many(lost, checked=True)
        assert {sf.cell_name(*where): text for where, text in made.items()} == cells
        assert {where: str(value) for where, value in made.values()} == before


def test_a_range_that_gets_inside_the_sheet_when_it_grows_is_computed() -> None:
    made = Engine(sf.MAX_ROWS - 1, 3)
    put(made, {"A1": "=SUM(B1:B1048576)", "B1": "5"})
    assert at(made, "A1") == "#REF!"
    made.insert("row", 3, 1)
    assert source(made, "A1") == "=SUM(B1:B1048576)" and at(made, "A1") == 5


def test_formulas_whose_references_only_moved_are_not_computed_again() -> None:
    made = Engine(200, 5)
    made.set_many({**{(row, 0): str(row) for row in range(200)}, **{(row, 1): f"=SUM(A{row + 1}:A{row + 50})" for row in range(100)}})
    made.insert("row", 30, 2)
    assert made.evaluated == 0 and made.value(0, 1) == sum(range(50)) and made.value(101, 1) == sum(range(99, 149))
    made.delete("row", 30, 2)
    assert made.evaluated == 0 and made.source(99, 1) == "=SUM(A100:A149)"
    made.delete("row", 30, 1)
    assert made.evaluated > 0 and made.value(0, 1) == sum(range(50)) - 30


def test_a_range_that_shrinks_to_one_cell_has_its_value() -> None:
    made = engine({"A1": "7", "C1": "=A1:A2"})
    assert at(made, "C1") == "#VALUE!"
    made.delete("row", 1, 1)
    assert source(made, "C1") == "=A1:A1" and at(made, "C1") == 7


def test_values_lost_to_the_limit_can_be_put_back(monkeypatch: pytest.MonkeyPatch) -> None:
    made = Engine(200, 5)
    made.set_many({(row, 0): "1" for row in range(200)})
    made.set_many({(row, 1): f"=SUM(A{row + 1}:A{row + 50})" for row in range(100)})
    monkeypatch.setattr(sf, "MAX_READS", 1000)
    made.set_many({(row, 0): "2" for row in range(200)})
    known = made.spoiled
    assert known and any(isinstance(made.value(row, 1), sf.CellError) for row in range(100))
    made.set_many({(row, 0): "1" for row in range(200)})
    made.restore(known)
    assert [made.value(row, 1) for row in range(100)] == [50] * 100
    made.set_many({(199, 4): "1"})
    assert made.spoiled == {}


def test_impossible_inserts_and_deletes_are_refused() -> None:
    made = Engine(5, 5)
    for act, spot, count in ((made.delete, 0, 5), (made.delete, 4, 2), (made.insert, 6, 1), (made.insert, -1, 1), (made.insert, 0, 0),
                             (made.insert, 0, sf.MAX_ROWS)):
        with pytest.raises(ValueError):
            act("row", spot, count)
    with pytest.raises(ValueError, match="axis"):
        made.insert("diagonal", 0, 1)
    assert made.rows == 5


def test_a_copied_formula_moves_its_relative_parts() -> None:
    assert sf.shift("=A1+$B$2*C$3-$D4", 2, 1) == "=B3+$B$2*D$3-$D6"
    assert sf.shift("=SUM(A1:B2)", 1, 0) == "=SUM(A2:B3)" and sf.shift('="A1"&A1', 1, 1) == '="A1"&B2'
    assert sf.shift("=A1+A5", -1, 0) == "=#REF!+A4" and sf.shift("=SUM(A1:A3)", 0, -1) == "=SUM(#REF!)"
    assert sf.shift("=LOG10(A1)", 1, 0) == "=LOG10(A2)" and sf.shift("=1+", 1, 0) == "=1+" and sf.shift("A1", 1, 0) == "A1"


def test_a_moved_block_takes_the_references_to_it_along() -> None:
    made = engine({"A1": "1", "A2": "2", "B1": "=A1+A2", "B2": "=SUM(A1:A2)", "B3": "=SUM(A1:A9)"})
    assert made.after_move((0, 0, 1, 0), 4, 2) == {(0, 1): "=C5+C6", (1, 1): "=SUM(C5:C6)"}
    assert sf.moved("=A1+B1", (0, 0, 0, 0), 4, 2) == "=C5+B1"


def test_more_room_makes_a_reference_good() -> None:
    made = engine({"A1": "=A150"})
    assert at(made, "A1") == "#REF!"
    assert made.resize(200, 26) == {(0, 0)} and at(made, "A1") == 0
    put(made, {"B180": "1"})
    with pytest.raises(ValueError, match="B180"):
        made.resize(100, 26)


# -- series and formats -------------------------------------------------------------------------------


@pytest.mark.parametrize(("start", "count", "backwards", "after"), [
    (["1", "2"], 3, False, ["3", "4", "5"]), (["10", "8"], 2, False, ["6", "4"]), (["0.1", "0.2"], 3, False, ["0.3", "0.4", "0.5"]),
    (["3", "4"], 2, True, ["2", "1"]), (["5"], 2, False, None), (["1", "2", "4"], 2, False, None), (["Item 9"], 2, False, ["Item 10", "Item 11"]),
    (["x08", "x10"], 2, False, ["x12", "x14"]), (["a1", "b2"], 1, False, None), (["Item 1"], 2, True, None), (["word"], 1, False, None), ([""], 1, False, None),
    (["2024-02-28"], 2, False, ["2024-02-29", "2024-03-01"]), (["2024-01-01", "2024-01-08"], 1, False, ["2024-01-15"]), (["9999-12-31"], 1, False, None),
    (["1000000000000001", "1000000000000002"], 2, False, ["1000000000000003", "1000000000000004"]),
    (["4111111111111111", "4111111111111112"], 2, True, ["4111111111111110", "4111111111111109"]), (["1E+20", "2E+20"], 1, False, ["3E+20"]),
    (["=A1", "=A2"], 1, False, None), (["1", "x"], 1, False, None), (["TRUE", "FALSE"], 1, False, None), (["1.5"], 1, False, None),
])
def test_a_series_goes_on(start: list[str], count: int, backwards: bool, after: list[str] | None) -> None:
    assert sf.continue_series(start, count, backwards) == after


@pytest.mark.parametrize(("pattern", "value", "text"), [
    ("general", 1234.5, "1234.5"), ("0", 2.5, "3"), ("0.00", 2.675, "2.68"), ("#,##0", 1234567, "1,234,567"), ("#,##0.00", -1234.5, "-1,234.50"),
    ("0%", 0.256, "26%"), ("0.0%", 0.256, "25.6%"), ("$#,##0.00", -5, "-$5.00"), ('0.0" km"', 3, "3.0 km"), ("0.00E+00", 12345, "1.23E+04"), ("000", 7, "007"),
    ("0.00", -0.001, "0.00"), ("0.00", "word", "word"), ("0.00", True, "TRUE"), ("0.00", None, ""), ("#,##0.00", 1e40, "1" + "0" * 40), ("@", 5, "5"),
    ("0.00", sf.CellError("#REF!"), "#REF!"),
])
def test_number_formats(pattern: str, value: Any, text: str) -> None:
    assert sf.format_value(value, pattern).replace(",", "" if value == 1e40 else ",").removesuffix(".00" if value == 1e40 else "\0") == text


@pytest.mark.parametrize("bad", ["", "0.0.0", "abc", "#,#", "0" * 60, '"open0', "{0}", 5, None])
def test_a_bad_number_format_is_refused(bad: Any) -> None:
    with pytest.raises(ValueError, match="format"):
        sf.check_format(bad)
