"""The customers and orders of the examples, driven the way a person uses them."""

import datetime
import json
import runpy
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from driving import button, widgets
from tkraft import dialogs, feedback

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "orders.py"
TODAY = datetime.date.today()


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


@pytest.fixture
def answers(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What the user answers: ``confirm`` to a question and ``name`` to the dialog that asks for one. ``asked`` collects the questions."""
    given: dict[str, Any] = {"confirm": True, "name": None, "asked": []}
    monkeypatch.setattr(dialogs, "confirm", lambda _root, title, detail="", **_options: bool(given["asked"].append((title, detail))) or given["confirm"])
    monkeypatch.setattr(dialogs.InputDialog, "execute", lambda _dialog: given["name"])
    return given


def start(root: tk.Tk, path: Path) -> Any:
    program = runpy.run_path(str(EXAMPLE), run_name="example")
    program["theme"].attach(root, {"mode": "light"})
    app = program["Orders"](root, path)
    root.deiconify()
    root.update()
    return app


def stored(path: Path) -> dict[str, list[dict[str, Any]]]:
    return json.loads(path.read_text(encoding="utf-8"))


def shown_orders(app: Any) -> list[int]:
    return app.order_grid.view.values("id")


def form(app: Any) -> dict[str, Any]:
    return {key: field.value for key, field in app.inputs.items()}


def messages(root: tk.Tk) -> list[str]:
    return [str(w.cget("text")) for w in widgets(root) if type(w) is tk.Label and w.winfo_ismapped() and str(w.cget("text")).endswith(".")]


def test_the_orders_and_the_form_follow_the_selected_customer(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    app = start(tk_root, tmp_path / "orders.json")
    assert app.order_card.title == "Orders of Ada Lovelace" and shown_orders(app) == [1001, 1002] and app.form_card.title == "Order 1001"
    app.customer_grid.select(1)
    assert app.order_card.title == "Orders of Grace Hopper" and shown_orders(app) == [1003, 1004]
    assert app.form_card.title == "Order 1003" and form(app)["item"] == "Compiler manual" and app.inputs["customer"].label == "Grace Hopper"
    assert app.order_grid.totals_now() == {"total": pytest.approx(104.0)}
    app.order_grid.select(1)
    assert app.form_card.title == "Order 1004" and form(app)["quantity"] == 25
    app.customer_grid.select(3)
    assert shown_orders(app) == [] and app.form_card.title == "New order" and app.inputs["customer"].label == "Linus Torvalds"
    assert not (tmp_path / "orders.json").exists(), "looking around writes nothing"
    assert errors == []


def test_a_changed_order_is_saved_to_the_table_and_the_file(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "shop" / "orders.json"
    app = start(tk_root, path)
    app.order_grid.select(1)
    app.inputs["quantity"].value = 3
    app.inputs["item"].value = "  Brass gear set, large "
    button(tk_root, "Save order").invoke()
    tk_root.update()
    assert app.orders.model.record_dict(1) == {"id": 1002, "customer": 1, "date": TODAY - datetime.timedelta(days=5), "item": "Brass gear set, large",
                                               "quantity": 3, "price": 129.0, "total": 387.0}
    assert stored(path)["orders"][1] == {"id": 1002, "customer": 1, "date": (TODAY - datetime.timedelta(days=5)).isoformat(), "item": "Brass gear set, large",
                                         "quantity": 3, "price": 129.0}
    assert app.order_grid.selection == [1] and app.form_card.title == "Order 1002" and len(stored(path)["customers"]) == 4
    again = load_again(path)
    assert again["orders"][1]["quantity"] == 3 and again["orders"][1]["date"] == TODAY - datetime.timedelta(days=5) and len(again["customers"]) == 4
    assert errors == []


def type_in_cell(grid: Any, row: int, key: str, text: str) -> None:
    """Open the editor of a cell, or go on in the one that is open, replace its text and press Enter."""
    assert grid.editor is not None or grid.edit(row, key)
    entry = grid.editor.widget
    entry.delete(0, tk.END)
    entry.insert(0, text)
    entry.focus_force()
    entry.update()
    entry.event_generate("<KeyPress>", keysym="Return")
    entry.update()


def load_again(path: Path) -> dict[str, list[dict[str, Any]]]:
    """What the program reads from the file when it starts the next time."""
    data, problem = runpy.run_path(str(EXAMPLE), run_name="example")["load"](path)
    assert problem == ""
    return data


def test_a_new_order_goes_to_the_customer_on_show(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "orders.json"
    app = start(tk_root, path)
    app.customer_grid.select(2)
    button(tk_root, "New order").invoke()
    assert app.form_card.title == "New order" and app.order_grid.selection == []
    assert form(app) == {"customer": 3, "date": TODAY, "item": "", "quantity": 1, "price": None}
    app.inputs["item"].value = "Star chart"
    app.inputs["price"].value = "12.5"
    button(tk_root, "Save order").invoke()
    assert shown_orders(app) == [1005, 1006, 1007] and app.order_grid.selection == [2] and app.form_card.title == "Order 1007"
    assert stored(path)["orders"][-1] == {"id": 1007, "customer": 3, "date": TODAY.isoformat(), "item": "Star chart", "quantity": 1, "price": 12.5}
    assert errors == []


@pytest.mark.parametrize("wrong, message", [
    ({"item": "  "}, "Say what was ordered."),
    ({"quantity": 0}, "At least 1."),
    ({"quantity": ""}, "At least 1."),
    ({"price": ""}, "More than zero."),
    ({"price": "0"}, "More than zero."),
    ({"date": None}, "An order needs a date."),
    ({"customer": None}, "Choose the customer."),
])
def test_an_order_that_lacks_something_is_refused_with_a_message(wrong: dict[str, Any], message: str, tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "orders.json"
    app = start(tk_root, path)
    before = app.orders.rows
    for key, value in wrong.items():
        app.inputs[key].value = value
    button(tk_root, "Save order").invoke()
    tk_root.update()
    assert app.orders.rows == before and not path.exists()
    assert messages(tk_root) == [message]
    button(tk_root, "New order").invoke()
    tk_root.update()
    assert form(app)["item"] == "" and messages(tk_root) == [], "a new order starts without the messages of the last one"
    assert errors == []


def test_the_lookup_gives_an_order_to_another_customer_and_the_program_goes_there(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    app = start(tk_root, tmp_path / "orders.json")
    app.inputs["customer"].value = 4
    assert app.inputs["customer"].label == "Linus Torvalds"
    button(tk_root, "Save order").invoke()
    assert app.customers.record["name"] == "Linus Torvalds" and app.customer_grid.selection == [3]
    assert shown_orders(app) == [1001] and app.order_grid.selection == [0] and app.form_card.title == "Order 1001"
    assert stored(tmp_path / "orders.json")["orders"][0]["customer"] == 4
    assert errors == []


def test_an_order_is_deleted_only_after_a_yes(tk_root: tk.Tk, tmp_path: Path, errors: list[Any], answers: dict[str, Any]) -> None:
    path = tmp_path / "orders.json"
    app = start(tk_root, path)
    answers["confirm"] = False
    button(tk_root, "Delete order").invoke()
    assert answers["asked"] == [("Delete order 1001?", "4 of Punched cards, box of 500")] and app.orders.count == 6 and not path.exists()
    answers["confirm"] = True
    button(tk_root, "Delete order").invoke()
    assert shown_orders(app) == [1002] and app.orders.count == 5 and [order["id"] for order in stored(path)["orders"]] == [1002, 1003, 1004, 1005, 1006]
    assert app.form_card.title == "Order 1002", "the form shows the order that is selected now"
    button(tk_root, "Delete order").invoke()
    assert shown_orders(app) == [] and app.form_card.title == "New order"
    button(tk_root, "Delete order").invoke()
    assert len(answers["asked"]) == 3 and app.orders.count == 4, "there is no order to delete: nothing is asked"
    assert errors == []


def test_a_customer_is_deleted_with_the_orders_after_a_yes(tk_root: tk.Tk, tmp_path: Path, errors: list[Any], answers: dict[str, Any]) -> None:
    path = tmp_path / "orders.json"
    app = start(tk_root, path)
    app.customer_grid.select(1)
    answers["confirm"] = False
    button(tk_root, "Delete customer").invoke()
    assert answers["asked"] == [("Delete Grace Hopper?", "The 2 orders of this customer are deleted as well.")] and app.customers.count == 4 and not path.exists()
    answers["confirm"] = True
    button(tk_root, "Delete customer").invoke()
    tk_root.update()
    assert app.customers.values_of("name") == ["Ada Lovelace", "Katherine Johnson", "Linus Torvalds"]
    assert app.orders.values_of("id") == [1001, 1002, 1005, 1006]
    saved = stored(path)
    assert [one["id"] for one in saved["customers"]] == [1, 3, 4] and [one["id"] for one in saved["orders"]] == [1001, 1002, 1005, 1006]
    assert app.order_card.title == "Orders of Katherine Johnson" and shown_orders(app) == [1005, 1006] and "Grace Hopper" not in app.inputs["customer"].items
    assert errors == []


def test_a_customer_is_added_by_name_and_changed_in_the_grid(tk_root: tk.Tk, tmp_path: Path, errors: list[Any], answers: dict[str, Any]) -> None:
    path = tmp_path / "orders.json"
    app = start(tk_root, path)
    button(tk_root, "Add customer").invoke()
    assert app.customers.count == 4 and not path.exists(), "the dialog was cancelled"
    answers["name"] = " Margaret Hamilton "
    button(tk_root, "Add customer").invoke()
    tk_root.update()
    assert app.customers.record == {"id": 5, "name": "Margaret Hamilton", "email": "", "city": ""} and app.customer_grid.selection == [4]
    assert app.order_card.title == "Orders of Margaret Hamilton" and shown_orders(app) == [] and form(app)["customer"] == 5
    assert stored(path)["customers"][4]["name"] == "Margaret Hamilton"
    grid = app.customer_grid
    type_in_cell(grid, 4, "email", "margaret at apollo")
    assert grid.editor.error == "This is not an email address." and stored(path)["customers"][4]["email"] == ""
    type_in_cell(grid, 4, "email", "margaret@apollo.example")
    assert grid.editor is None and stored(path)["customers"][4]["email"] == "margaret@apollo.example"
    type_in_cell(grid, 4, "name", "")
    assert grid.editor.error == "A customer needs a name." and app.customers.record["name"] == "Margaret Hamilton"
    type_in_cell(grid, 4, "name", "Margaret H. Hamilton")
    assert app.order_card.title == "Orders of Margaret H. Hamilton" and "Margaret H. Hamilton" in app.inputs["customer"].items
    assert not grid.edit(4, "id"), "the number of a customer is not changed by hand"
    assert errors == []


GOOD = {"customers": [{"id": 7, "name": "Hedy Lamarr", "email": "", "city": "Vienna"}],
        "orders": [{"id": 12, "customer": 7, "date": "2026-11-02", "item": "Piano roll", "quantity": 2, "price": 31.5}]}


def test_a_file_from_an_earlier_session_is_shown(tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "orders.json"
    path.write_text(json.dumps(GOOD), encoding="utf-8")
    app = start(tk_root, path)
    assert app.customers.rows == GOOD["customers"] and not [w for w in widgets(tk_root) if isinstance(w, feedback.Alert)]
    assert app.orders.rows == [{"id": 12, "customer": 7, "date": datetime.date(2026, 11, 2), "item": "Piano roll", "quantity": 2, "price": 31.5, "total": 63.0}]
    assert errors == []


def broken(**changes: Any) -> str:
    return json.dumps({**GOOD, **changes})


@pytest.mark.parametrize("content", [
    "",
    '{"customers": []}',
    broken(orders=[{**GOOD["orders"][0], "customer": 8}]),
    broken(orders=[{**GOOD["orders"][0], "date": "2 November"}]),
    broken(orders=[{**GOOD["orders"][0], "quantity": "two"}]),
    broken(orders=[{**GOOD["orders"][0], "quantity": 0}]),
    broken(orders=[{**GOOD["orders"][0], "price": -1}]),
    broken(orders=[GOOD["orders"][0], GOOD["orders"][0]]),
    broken(customers=[GOOD["customers"][0], GOOD["customers"][0]]),
    broken(customers=[{"id": 7}]),
    broken(customers="Hedy"),
])
def test_a_file_that_cannot_be_read_is_set_aside_and_said(content: str, tk_root: tk.Tk, tmp_path: Path, errors: list[Any]) -> None:
    path = tmp_path / "orders.json"
    path.write_text(content, encoding="utf-8")
    app = start(tk_root, path)
    alert = next(w for w in widgets(tk_root) if isinstance(w, feedback.Alert))
    assert "orders.json could not be read" in alert.text and "kept as orders.json.broken" in alert.text
    assert app.customers.count == 4 and app.orders.count == 6, "the sample data"
    assert (tmp_path / "orders.json.broken").read_text(encoding="utf-8") == content and not path.exists()
    button(tk_root, "Save order").invoke()
    assert len(stored(path)["orders"]) == 6, "from here on the program saves as usual"
    assert errors == []


def test_a_broken_file_that_cannot_be_moved_is_never_written_over(tk_root: tk.Tk, tmp_path: Path, errors: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "orders.json"
    path.write_text("{half", encoding="utf-8")

    def refuse(_path: Path, _target: Path) -> None:
        raise PermissionError("the folder is read only")

    monkeypatch.setattr(Path, "replace", refuse)
    app = start(tk_root, path)
    alert = next(w for w in widgets(tk_root) if isinstance(w, feedback.Alert))
    assert "Nothing is saved in this session" in alert.text
    app.inputs["quantity"].value = 9
    button(tk_root, "Save order").invoke()
    assert app.orders.model.value(0, "quantity") == 9 and path.read_text(encoding="utf-8") == "{half"
    assert errors == []
