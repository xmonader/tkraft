"""The regex tester example: matches, flags, errors, the row limit and a pattern that never ends."""

import runpy
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
EXAMPLE = EXAMPLES / "regex_tester.py"


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


@pytest.fixture
def tester(tk_root: tk.Tk, errors: list[Any]) -> Any:
    program = runpy.run_path(str(EXAMPLE), run_name="example")
    app = program["RegexTester"](tk_root)
    tk_root.deiconify()
    tk_root.update()
    return app


def rows(app: Any) -> list[dict[str, Any]]:
    view = app.table.view
    return [{key: view.value(index, key) for key in ("n", "match", "at", "groups")} for index in range(view.count())]


def test_the_sample_is_searched_as_the_pattern_and_flags_change(tester: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    assert [row["match"] for row in rows(tester)] == ["ada@example.com", "BILLING@EXAMPLE.COM", "grace.hopper@navy.mil"]
    assert rows(tester)[0]["n"] == 1 and rows(tester)[0]["at"] == "23-38" and str(tester.summary.cget("text")) == "3 matches"

    tester.editor.value = "Room 42 and room 7"
    tester.pattern.value = r"room\s+\d+"
    tk_root.update()
    assert [row["match"] for row in rows(tester)] == ["room 7"] and str(tester.summary.cget("text")) == "1 match"

    tester.ignore_case.toggle()
    tk_root.update()
    assert [row["match"] for row in rows(tester)] == ["Room 42", "room 7"]
    assert str(tester.summary.cget("text")) == "2 matches"
    assert errors == []


def test_multiline_and_dotall_flags_are_passed_to_the_pattern(tester: Any, tk_root: tk.Tk) -> None:
    tester.editor.value = "one\ntwo\nthree"
    tester.pattern.value = "^two$"
    tk_root.update()
    assert rows(tester) == [] and str(tester.summary.cget("text")) == "No matches"
    tester.multiline.toggle()
    tk_root.update()
    assert [row["match"] for row in rows(tester)] == ["two"]

    tester.pattern.value = "one.three"
    tester.editor.value = "one\nthree"
    tk_root.update()
    tester.multiline.toggle()  # off again: it does not matter for this pattern
    tk_root.update()
    assert rows(tester) == []
    tester.dotall.toggle()
    tk_root.update()
    assert [row["match"] for row in rows(tester)] == ["one\nthree"]


def test_groups_are_listed_and_an_invalid_pattern_says_why_and_clears_the_matches(tester: Any, tk_root: tk.Tk) -> None:
    tester.editor.value = "2026-03-14"
    tester.pattern.value = r"(\d{4})-(\d{2})-(\d{2})"
    tk_root.update()
    assert rows(tester) == [{"n": 1, "match": "2026-03-14", "at": "0-10", "groups": "2026, 03, 14"}]

    tester.pattern.value = "("
    tk_root.update()
    assert rows(tester) == [] and str(tester.summary.cget("text")) == "Matches"
    assert tester.pattern.invalid and str(tester.problem.cget("text"))
    tester.pattern.value = r"(?P<year>\d{4})"
    tk_root.update()
    assert not tester.pattern.invalid and str(tester.problem.cget("text")) == ""
    assert rows(tester)[0]["groups"] == "2026"


def test_an_empty_pattern_asks_for_one_and_a_long_sample_is_refused(tester: Any, tk_root: tk.Tk) -> None:
    tester.pattern.value = ""
    tk_root.update()
    assert rows(tester) == [] and "Type a pattern" in str(tester.problem.cget("text")) and not tester.pattern.invalid

    tester.editor.value = "x" * 100_001
    tester.pattern.value = "x"
    tk_root.update()
    assert rows(tester) == [] and "too long" in str(tester.problem.cget("text")) and tester.pattern.invalid


def test_the_limit_marks_that_more_matches_were_found(tester: Any, tk_root: tk.Tk) -> None:
    tester.editor.value = "12345"
    tester.pattern.value = r"\d"
    tk_root.update()
    assert len(rows(tester)) == 5

    program = runpy.run_path(str(EXAMPLE), run_name="example")
    found = program["run_search"](r"\d", "12345", limit=2)
    assert found["more"] is True and [match["match"] for match in found["matches"]] == ["1", "2"]
    found = program["run_search"](r"(", "text")
    assert "error" in found and not found.get("matches")


def test_a_pattern_that_backtracks_forever_is_stopped(tester: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    program = runpy.run_path(str(EXAMPLE), run_name="example")
    found = program["run_search"](r"(a+)+$", "a" * 32 + "!", timeout=0.25)
    assert "took longer than 0.25 seconds" in found["error"]

    tester.timeout = 0.25
    tester.editor.value = "a" * 32 + "!"
    tester.pattern.value = r"(a+)+$"
    tk_root.update()
    assert rows(tester) == [] and "was stopped" in str(tester.problem.cget("text"))
    assert tester.pattern.invalid
    tester.pattern.value = "a"
    tk_root.update()
    assert rows(tester) and not tester.pattern.invalid and errors == []


def test_the_main_window_opens_with_the_table_filled(run_example) -> None:
    def use(root: tk.Tk) -> None:
        assert root.tester.table.view.count() == 3 and str(root.tester.summary.cget("text")) == "3 matches"

    run_example("regex_tester", use)
