"""The expense tracker of the examples, driven the way a person uses it."""

import csv
import datetime
import json
import runpy
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from driving import button, widgets
from tkraft import dialogs, feedback, runtime

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "expenses.py"
TODAY = datetime.date.today()


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


def start(root: tk.Tk, path: Path) -> Any:
    program = runpy.run_path(str(EXAMPLE), run_name="example")
    program["theme"].attach(root, {"mode": "light"})
    app = program["Expenses"](root, path)
    root.deiconify()
    root.update()
    return app


def fill(app: Any, **values: Any) -> None:
    for key, value in values.items():
        app.inputs[key].value = value


def messages(root: tk.Tk) -> list[str]:
    """The texts that the validator shows under the fields."""
    return [str(w.cget("text")) for w in widgets(root) if type(w) is tk.Label and w.winfo_ismapped() and str(w.cget("text")).endswith(".")]


def type_in_cell(grid: Any, key: str, text: str) -> None:
    """Open the editor of a cell of the first row, or go on in the one that is open, replace its text and press Enter."""
    assert grid.editor is not None or grid.edit(0, key)
    entry = grid.editor.widget
    entry.delete(0, tk.END)
    entry.insert(0, text)
    entry.focus_force()
    entry.update()
    entry.event_generate("<KeyPress>", keysym="Return")
    entry.update()


def stored(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))["expenses"]


def select(app: Any, payee: str) -> None:
    view = app.grid.view
    app.grid.select(next(row for row in range(view.count()) if view.value(row, "payee") == payee))


def test_an_expense_from_the_form_reaches_the_grid_the_chart_the_total_and_the_file(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "money" / "expenses.json"
    app = start(tk_root, path)
    assert app.table.count() == 10 and not path.exists(), "the first start shows sample rows and writes nothing"
    fill(app, date=TODAY, category=" Books ", payee=" Page and Turner ", amount="1250.5")
    button(tk_root, "Add expense").invoke()
    tk_root.update()
    assert app.table.row(10) == {"date": TODAY, "category": "Books", "payee": "Page and Turner", "amount": 1250.5}
    assert stored(path)[10] == {"date": TODAY.isoformat(), "category": "Books", "payee": "Page and Turner", "amount": 1250.5}
    assert app.chart.labels[0] == "Books", "the largest sum is the first bar"
    assert app.total.text == "11 of 11 expenses shown, 2,504.45 in total" and app.grid.totals_now() == {"amount": pytest.approx(2504.45)}
    assert "Books" in app.inputs["category"].items and app.inputs["payee"].value == "" and app.inputs["amount"].value is None
    assert messages(tk_root) == [], "the emptied fields are not complained about"
    assert load_again(path) == (app.table.rows, "")
    assert errors == []


def load_again(path: Path) -> tuple[list[dict[str, Any]], str]:
    """What the program reads from the file when it starts the next time."""
    return runpy.run_path(str(EXAMPLE), run_name="example")["load"](path)


@pytest.mark.parametrize("wrong, message", [
    ({"payee": "Cafe Lumen", "category": "Eating out", "amount": ""}, "Give an amount above zero."),
    ({"payee": "Cafe Lumen", "category": "Eating out", "amount": "0"}, "Give an amount above zero."),
    ({"payee": "   ", "category": "Eating out", "amount": "4"}, "Say who was paid."),
    ({"payee": "Cafe Lumen", "category": "", "amount": "4"}, "An expense needs a category."),
    ({"payee": "Cafe Lumen", "category": "Eating out", "amount": "4", "date": None}, "An expense needs a date."),
])
def test_an_expense_that_lacks_something_is_refused_with_a_message(wrong: dict[str, Any], message: str, tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "expenses.json"
    app = start(tk_root, path)
    fill(app, **wrong)
    button(tk_root, "Add expense").invoke()
    tk_root.update()
    assert app.table.count() == 10 and not path.exists()
    assert messages(tk_root) == [message]
    assert errors == []


def test_search_narrows_the_grid_the_chart_and_the_total(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    app = start(tk_root, tmp_path / "expenses.json")
    assert app.grid.groups == ("category",) and len(app.chart.labels) == 6
    app.finder.value = "greenfield"
    app.finder.search()
    tk_root.update()
    assert app.grid.row_count == 2 and app.chart.labels == ["Groceries"]
    assert app.total.text == "2 of 10 expenses shown, 110.55 in total"
    app.finder.value = "TRANSPORT"
    app.finder.search()
    assert sorted(app.grid.view.values("payee")) == ["Bike repair shop", "City Rail monthly pass"]
    app.finder.clear()
    app.grouped.toggle()
    tk_root.update()
    assert app.grid.row_count == 10 and app.grid.groups == ()
    assert errors == []


def test_delete_asks_first_and_takes_the_selected_row_out_of_the_file(tk_root: tk.Tk, tmp_path: Path, errors: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []
    answer = [False]
    monkeypatch.setattr(dialogs, "confirm", lambda _root, title, *_text, **_options: bool(asked.append(title)) or answer[0])
    path = tmp_path / "expenses.json"
    app = start(tk_root, path)
    button(tk_root, "Delete").invoke()
    assert asked == [] and app.table.count() == 10, "nothing is selected"
    select(app, "Odeon Cinema")
    button(tk_root, "Delete").invoke()
    assert asked == ["Delete the expense at Odeon Cinema?"] and app.table.count() == 10 and not path.exists(), "the answer was no"
    answer[0] = True
    button(tk_root, "Delete").invoke()
    tk_root.update()
    assert "Odeon Cinema" not in app.table.values("payee") and app.table.count() == 9
    assert [record["payee"] for record in stored(path)] == app.table.values("payee")
    assert "Leisure" not in app.chart.labels
    assert errors == []


def test_export_writes_the_rows_that_are_shown_as_csv(tk_root: tk.Tk, tmp_path: Path, errors: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "out.csv"
    chosen: list[str | None] = [None]
    monkeypatch.setattr(runtime.SaveDialog, "execute", lambda _dialog: chosen[0])
    app = start(tk_root, tmp_path / "expenses.json")
    app.finder.value = "market"
    app.finder.search()
    button(tk_root, "Export CSV").invoke()
    assert not target.exists(), "the dialog was cancelled"
    chosen[0] = str(target)
    button(tk_root, "Export CSV").invoke()
    with target.open(newline="", encoding="utf-8") as file:
        rows = list(csv.reader(file))
    assert rows[0] == ["Date", "Category", "Payee", "Amount"] and [row[2] for row in rows[1:]] == ["Greenfield Market", "Greenfield Market"]
    assert sorted(float(row[3]) for row in rows[1:]) == [48.15, 62.4]
    app.export(tmp_path / "no such folder" / "out.csv")
    tk_root.update()
    assert errors == [], "a file that cannot be written is reported, not raised"


def test_a_cell_changed_in_the_grid_is_saved(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "expenses.json"
    path.write_text(json.dumps({"expenses": [{"date": "2026-11-30", "category": "Health", "payee": "Dentist", "amount": 80}]}), encoding="utf-8")
    app = start(tk_root, path)
    assert app.table.rows == [{"date": datetime.date(2026, 11, 30), "category": "Health", "payee": "Dentist", "amount": 80.0}]
    assert not [w for w in widgets(tk_root) if isinstance(w, feedback.Alert)]
    type_in_cell(app.grid, "amount", "-95")
    assert app.grid.editor.error == "Give an amount above zero." and stored(path)[0]["amount"] == 80, "the cells follow the rules of the form"
    type_in_cell(app.grid, "amount", "95.5")
    assert app.grid.editor is None and stored(path) == [{"date": "2026-11-30", "category": "Health", "payee": "Dentist", "amount": 95.5}]
    type_in_cell(app.grid, "payee", "")
    assert app.grid.editor.error == "Say who was paid." and app.table.row(0)["payee"] == "Dentist"
    assert errors == []


@pytest.mark.parametrize("content", [
    "{not json",
    '{"expenses": [{"date": "yesterday", "category": "Health", "payee": "Dentist", "amount": 80}]}',
    '{"expenses": [{"date": "2026-11-30", "category": "Health", "payee": "Dentist", "amount": "a lot"}]}',
    '{"expenses": [{"date": "2026-11-30", "category": "Health", "payee": "Dentist", "amount": -5}]}',
    '[1, 2, 3]',
    '{"expenses": [{"date": "2026-11-30"}]}',
])
def test_a_file_that_cannot_be_read_is_set_aside_and_said(content: str, tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "expenses.json"
    path.write_text(content, encoding="utf-8")
    app = start(tk_root, path)
    alert = next(w for w in widgets(tk_root) if isinstance(w, feedback.Alert))
    assert "expenses.json could not be read" in alert.text and "expenses.json.broken" in alert.text
    assert app.table.count() == 10, "the sample rows"
    fill(app, category="Health", payee="Dentist", amount="80")
    button(tk_root, "Add expense").invoke()
    assert len(stored(path)) == 11
    assert (tmp_path / "expenses.json.broken").read_text(encoding="utf-8") == content, "what was in the file is still there"
    assert errors == []


def test_a_broken_file_that_cannot_be_moved_is_never_written_over(tk_root: tk.Tk, tmp_path: Path, errors: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "expenses.json"
    path.write_text("{half", encoding="utf-8")

    def refuse(_path: Path, _target: Path) -> None:
        raise PermissionError("the folder is read only")

    monkeypatch.setattr(Path, "replace", refuse)
    app = start(tk_root, path)
    assert "Nothing is saved in this session" in next(w for w in widgets(tk_root) if isinstance(w, feedback.Alert)).text
    fill(app, category="Health", payee="Dentist", amount="80")
    button(tk_root, "Add expense").invoke()
    assert app.table.count() == 11 and path.read_text(encoding="utf-8") == "{half"
    assert errors == []
