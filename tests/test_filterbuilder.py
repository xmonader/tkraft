"""FilterBuilder: the plain data, the predicate over records, and the rows the user builds."""

from __future__ import annotations

import datetime
import json
import tkinter as tk
from decimal import Decimal
from typing import Any

import pytest

from driving import widgets
from test_controls_buttons import show
from tkraft import fields, pickers, press, theme
from tkraft import filterbuilder as fb
from tkraft import model as models
from tkraft.grid import DataGrid

FIELDS = [
    fb.Field("name", "Name", "text"),
    fb.Field("price", "Price", "number"),
    fb.Field("made", "Made", "date"),
    fb.Field("stock", "In stock", "boolean"),
    fb.Field("colour", "Colour", "choice", choices=("Red", "Blue")),
]
DAY = datetime.date(2026, 3, 1)


def rule(field: str, op: str, *value: Any) -> dict[str, Any]:
    found: dict[str, Any] = {"field": field, "op": op}
    if value:
        found["value"] = value[0] if len(value) == 1 else list(value)
    return found


def group(*rules: dict[str, Any], match: str = "all") -> dict[str, Any]:
    return {"match": match, "rules": list(rules)}


def holds(condition: dict[str, Any], record: dict[str, Any]) -> bool:
    return fb.make_predicate(group(condition), FIELDS)(record)


@pytest.mark.parametrize(("condition", "value", "expected"), [
    (rule("name", "contains", "PP"), "Apple", True),
    (rule("name", "not_contains", "pp"), "Apple", False),
    (rule("name", "not_contains", "zz"), "Apple", True),
    (rule("name", "equals", "apple"), "Apple", True),
    (rule("name", "not_equals", "apple"), "Apple", False),
    (rule("name", "starts_with", "ap"), "Apple", True),
    (rule("name", "ends_with", "ap"), "Apple", False),
    (rule("price", "equals", 0.1), Decimal("0.10"), True),
    (rule("price", "equals", 0.1), 0.1, True),
    (rule("price", "not_equals", 2), 3, True),
    (rule("price", "less", 2), 2, False),
    (rule("price", "less_or_equal", 2), 2, True),
    (rule("price", "greater", 2), 3, True),
    (rule("price", "greater_or_equal", 2), 1, False),
    (rule("price", "between", 1, 3), 3, True),
    (rule("price", "between", 3, 1), 2, True),
    (rule("price", "between", 1, 3), 4, False),
    (rule("made", "equals", "2026-03-01"), DAY, True),
    (rule("made", "equals", "2026-03-01"), datetime.datetime(2026, 3, 1, 23, 59), True),
    (rule("made", "before", "2026-03-01"), DAY, False),
    (rule("made", "on_or_before", "2026-03-01"), DAY, True),
    (rule("made", "after", "2026-02-28"), DAY, True),
    (rule("made", "on_or_after", "2026-03-02"), DAY, False),
    (rule("made", "between", "2026-02-01", "2026-04-01"), DAY, True),
    (rule("stock", "equals", False), False, True),
    (rule("stock", "equals", True), False, False),
    (rule("colour", "equals", "Red"), "Red", True),
    (rule("colour", "not_equals", "Red"), "Blue", True),
    (rule("name", "is_empty"), "  ", True),
    (rule("name", "is_empty"), None, True),
    (rule("name", "is_not_empty"), None, False),
    (rule("price", "is_empty"), 0, False),
    (rule("stock", "is_not_empty"), False, True),
])
def test_an_operator_compares_the_value_of_the_record(condition: dict[str, Any], value: Any, expected: bool) -> None:
    assert holds(condition, {condition["field"]: value}) is expected


@pytest.mark.parametrize("condition", [
    rule("name", "not_contains", "a"), rule("name", "not_equals", "a"), rule("price", "not_equals", 1), rule("price", "less", 1),
    rule("price", "between", 1, 2), rule("made", "before", "2026-01-01"), rule("made", "not_equals", "2026-01-01"),
    rule("stock", "equals", False), rule("colour", "not_equals", "Red"),
])
@pytest.mark.parametrize("value", [None, object(), [1], float("nan"), Decimal("sNaN")], ids=["none", "object", "list", "nan", "snan"])
def test_none_and_a_value_of_the_wrong_type_never_match(condition: dict[str, Any], value: Any) -> None:
    assert holds(condition, {condition["field"]: value}) is False
    assert holds(condition, {}) is False  # a record without the field


def test_text_in_a_number_field_and_a_bool_as_a_number_do_not_match() -> None:
    assert not holds(rule("price", "equals", 1), {"price": "1"})
    assert not holds(rule("price", "equals", 1), {"price": True})
    assert not holds(rule("stock", "equals", True), {"stock": 1})


def test_case_can_count() -> None:
    assert not fb.make_predicate(group(rule("name", "contains", "a")), FIELDS, case_sensitive=True)({"name": "A"})


def test_groups_join_their_rules_with_all_or_any_and_nest() -> None:
    data = group(rule("stock", "equals", True), group(rule("price", "less", 2), rule("name", "equals", "kiwi"), match="any"))
    predicate = fb.make_predicate(data, FIELDS)
    assert predicate({"stock": True, "price": 1, "name": "fig"})
    assert predicate({"stock": True, "price": 9, "name": "kiwi"})
    assert not predicate({"stock": True, "price": 9, "name": "fig"})
    assert not predicate({"stock": False, "price": 1, "name": "kiwi"})
    assert fb.make_predicate(group(match="any"), FIELDS)({})  # no rules: everything


@pytest.mark.parametrize("data", [
    [], "x", {}, {"match": "one", "rules": []}, {"match": "all"}, {"match": "all", "rules": {}}, {"match": "all", "rules": [], "extra": 1},
    group(1), group({}), group(rule("nope", "equals", 1)), group(rule("name", "less", "a")), group(rule("name", "equals")),
    group(rule("name", "equals", "")), group(rule("name", "equals", 3)), group(rule("price", "equals", "abc")),
    group(rule("price", "equals", True)), group(rule("price", "equals", float("nan"))), group(rule("price", "between", 1)),
    group(rule("price", "between", 1, 2, 3)), group(rule("made", "equals", "yesterday")), group(rule("made", "equals", "2026-02-30")),
    group(rule("stock", "equals", "yes")), group(rule("colour", "equals", "Green")), group(rule("name", "is_empty", "x")),
    group({"field": ["name"], "op": "equals", "value": "a"}), group({"field": "name", "op": {}, "value": "a"}),
])
def test_malformed_data_is_refused(data: Any) -> None:
    with pytest.raises(ValueError):
        fb.make_predicate(data, FIELDS)


def test_data_nested_too_deep_or_too_long_is_refused_without_a_recursion_error() -> None:
    deep: dict[str, Any] = group()
    for _ in range(5000):
        deep = group(deep)
    with pytest.raises(ValueError):
        fb.make_predicate(deep, FIELDS)
    with pytest.raises(ValueError):
        fb.make_predicate(group(*[rule("name", "is_empty")] * (fb.MAX_RULES + 1)), FIELDS)


@pytest.mark.parametrize("bad", [
    [], [fb.Field("a"), fb.Field("a", "B")], [fb.Field("a", "T"), fb.Field("b", "T")], [("a", "A", "money")], [("a", "A", "choice")], [""],
])
def test_bad_field_declarations_are_refused(tk_root: tk.Tk, bad: Any) -> None:
    with pytest.raises(ValueError):
        fb.FilterBuilder(tk_root, bad)


# -- the widget


def make(root: tk.Tk, **options: Any) -> fb.FilterBuilder:
    root.deiconify()
    root.geometry("900x600+0+0")
    builder = fb.FilterBuilder(root, FIELDS, **options)
    builder.pack(fill="x")
    root.update()
    return builder


def found(parent: tk.Misc, kind: type) -> list[Any]:
    return [widget for widget in widgets(parent) if type(widget) is kind]


def button(parent: tk.Misc, text: str, at: int = 0) -> press.Button:
    return [w for w in found(parent, press.Button) if w.text == text][at]


def click(widget: tk.Misc) -> None:
    widget.event_generate("<ButtonPress-1>", x=5, y=5)
    widget.event_generate("<ButtonRelease-1>", x=5, y=5)
    widget.update()


def type_in(field: Any, text: str, key: str = "<Return>") -> None:
    field.entry.focus_force()
    field.update()
    field.entry.delete(0, "end")
    field.entry.insert(0, text)
    field.entry.event_generate(key)
    field.update()


def combos(builder: fb.FilterBuilder) -> list[pickers.AutoCombobox]:
    return found(builder, pickers.AutoCombobox)


def test_the_user_builds_a_condition_and_an_incomplete_row_is_ignored(tk_root: tk.Tk) -> None:
    builder = make(tk_root)
    seen: list[Any] = []
    builder.on_change = seen.append
    click(button(builder, "Add condition"))
    assert builder.incomplete == 1 and builder.value == group() and seen == []
    assert [label for label in found(builder, tk.Label) if label.cget("text") == "Incomplete" and label.winfo_ismapped()]
    field_box, op_box = combos(builder)[:2]
    type_in(field_box, "Price")
    assert combos(builder)[1] is op_box and "between" in op_box.items
    type_in(op_box, "between")
    low, high = found(builder, fields.NumberEntry)
    type_in(low, "5")
    assert builder.incomplete == 1 and seen == []  # one end is not a range
    type_in(high, "10")
    assert builder.incomplete == 0 and builder.value == group(rule("price", "between", 5, 10))
    assert seen[-1] == builder.value
    assert not [label for label in found(builder, tk.Label) if label.cget("text") == "Incomplete" and label.winfo_ismapped()]
    type_in(high, "")
    assert builder.value == group() and builder.incomplete == 1


def test_remove_match_any_and_nested_groups(tk_root: tk.Tk) -> None:
    builder = make(tk_root, max_depth=2)
    click(button(builder, "Add group"))
    assert len(found(builder, press.Button)) >= 3
    assert [w.text for w in found(builder, press.Button)].count("Add group") == 1  # the nested one is as deep as allowed
    click(button(builder, "Add condition", 0))
    type_in(combos(builder)[1], "is empty")
    assert builder.value == group(group(rule("name", "is_empty")))
    switches = found(builder, fb.buttons.ButtonGroup)
    switches[0].focus_force()
    switches[0].event_generate("<Right>")
    switches[0].event_generate("<space>")
    tk_root.update()
    assert builder.value["match"] == "any"
    removes = found(builder, press.IconButton)
    removes = [w for w in removes if w.tooltip == "Remove condition"]
    removes[0].focus_force()
    removes[0].event_generate("<space>")
    tk_root.update()
    assert builder.value == group(match="any") and builder.incomplete == 0
    click(next(w for w in found(builder, press.IconButton) if w.tooltip == "Remove group"))
    assert len(found(builder, fb.buttons.ButtonGroup)) == 1


def test_the_value_survives_json_and_fills_the_editors(tk_root: tk.Tk) -> None:
    data = group(
        rule("name", "contains", "a"), rule("price", "greater", 2.5), rule("made", "between", "2026-01-01", "2026-12-31"),
        rule("stock", "equals", False), group(rule("colour", "equals", "Blue"), rule("made", "is_not_empty"), match="any"),
    )
    builder = make(tk_root, value=data)
    assert builder.value == data and builder.incomplete == 0
    builder.value = json.loads(json.dumps(builder.value))
    tk_root.update()
    assert builder.value == data
    assert [f.value for f in found(builder, pickers.DateField)] == [datetime.date(2026, 1, 1), datetime.date(2026, 12, 31)]
    assert found(builder, fields.NumberEntry)[0].value == Decimal("2.50")
    builder.clear()
    assert builder.value == group()


def test_a_bad_value_changes_nothing(tk_root: tk.Tk) -> None:
    builder = make(tk_root, value=group(rule("name", "contains", "a")))
    with pytest.raises(ValueError):
        builder.value = group(rule("name", "contains", "b"), rule("zz", "equals", 1))
    assert builder.value == group(rule("name", "contains", "a"))


def test_a_date_that_cannot_be_read_makes_the_row_incomplete(tk_root: tk.Tk) -> None:
    builder = make(tk_root, value=group(rule("made", "equals", "2026-01-01")))
    date = found(builder, pickers.DateField)[0]
    type_in(date, "not a date")
    assert builder.incomplete == 1 and builder.value == group()
    type_in(date, "2026-05-05")
    assert builder.value == group(rule("made", "equals", "2026-05-05"))


def test_another_field_of_the_same_operator_keeps_the_operator_and_drops_the_value(tk_root: tk.Tk) -> None:
    builder = make(tk_root, value=group(rule("price", "equals", 3)))
    type_in(combos(builder)[0], "Name")
    assert combos(builder)[1].value == "equals" and builder.incomplete == 1


def test_disabled_and_the_limit_of_rules(tk_root: tk.Tk) -> None:
    builder = make(tk_root, value=group(rule("name", "contains", "a")), state="disabled")
    assert all(str(w.state) == "disabled" for w in combos(builder) + found(builder, press.Button))
    click(button(builder, "Add condition"))
    assert builder.incomplete == 0
    builder.configure(state="normal")
    builder.value = group(*[rule("name", "is_empty")] * fb.MAX_RULES)
    tk_root.update()
    assert button(builder, "Add condition").state == "disabled"


@pytest.mark.parametrize("style", theme.STYLES)
def test_a_style_or_mode_change_while_shown(tk_root: tk.Tk, style: str) -> None:
    kit = theme.attach(tk_root, {"mode": "light"})
    builder = make(tk_root, value=group(rule("name", "contains", "a"), group(rule("price", "is_empty"))))
    kit.set_style(style)
    tk_root.update()
    kit.set_mode("dark")
    tk_root.update()
    assert builder.value["rules"]


def test_the_predicate_filters_a_real_grid(tk_root: tk.Tk) -> None:
    columns = [models.Column("name"), models.Column("price", type="float"), models.Column("made", type="date"),
               models.Column("stock", type="bool")]
    rows = [("apple", 1.2, datetime.date(2026, 1, 5), True), ("banana", 0.5, datetime.date(2026, 2, 10), False), ("cherry", None, None, True)]
    grid = DataGrid(tk_root, columns=columns, rows=rows)
    show(tk_root, grid, 400, 200)
    builder = fb.FilterBuilder(tk_root, FIELDS[:4])
    builder.on_change = lambda _value: grid.set_filter(builder.predicate())

    def names() -> list[str]:
        return [grid.view.value(row, "name") for row in range(grid.view.count())]

    builder.value = group(rule("price", "less", 1))
    assert names() == ["banana"]
    builder.value = group(rule("price", "is_empty"), rule("made", "after", "2026-02-01"), match="any")
    assert names() == ["banana", "cherry"]
    builder.value = group(rule("stock", "equals", True), rule("made", "before", "2026-02-01"))
    assert names() == ["apple"]
    builder.clear()
    assert names() == ["apple", "banana", "cherry"]


# -- the program may change the builder from on_change


def two_rules() -> dict[str, Any]:
    return group(rule("name", "equals", "a"), rule("name", "equals", "b"))


@pytest.mark.parametrize("act", [lambda b: b.destroy(), lambda b: b.clear(), lambda b: setattr(b, "value", two_rules())])
@pytest.mark.parametrize("data", [two_rules(), group(rule("name", "equals", "a")), group(group(rule("name", "equals", "a")))])
def test_removing_a_row_or_group_lets_on_change_replace_or_destroy_the_builder(tk_root: tk.Tk, act: Any, data: Any) -> None:
    builder = make(tk_root, value=data)
    builder.on_change = lambda _value: act(builder)
    builder._top.items[0].delete_self() if "rules" in data["rules"][0] else builder._top.items[0].delete()  # raised TclError
    tk_root.update()


def test_adding_a_row_after_on_change_is_safe(tk_root: tk.Tk) -> None:
    builder = make(tk_root)
    builder.on_change = lambda _value: builder.destroy()
    click(button(builder, "Add condition"))
    click(button(builder, "Add group"))


# -- only the rows that changed are built again


def rows_of(builder: fb.FilterBuilder) -> list[Any]:
    return [item.frame for item in builder._top.items]


def named(*values: str) -> dict[str, Any]:
    return group(*[rule("name", "contains", value) for value in values])


def test_a_new_value_keeps_the_rows_that_did_not_change(tk_root: tk.Tk) -> None:
    builder = make(tk_root, value=named("a", "b", "c", "d"))
    a, b, c, d = rows_of(builder)
    builder.value = named("a", "b", "c", "d")
    assert rows_of(builder) == [a, b, c, d]
    builder.value = named("a", "c", "d")  # one row went
    assert rows_of(builder) == [a, c, d] and not b.winfo_exists()
    builder.value = named("new", "a", "c", "changed")
    tk_root.update()
    new, *rest = rows_of(builder)
    assert rest == [a, c, d] and new not in (a, c, d)
    assert [item.editors[0].value for item in builder._top.items] == ["new", "a", "c", "changed"]
    assert builder.value == named("new", "a", "c", "changed")
    assert new.winfo_y() < a.winfo_y() < c.winfo_y() < d.winfo_y()
    assert list(builder._top.body.winfo_children()) == [new, a, c, d]  # the order in which Tab goes through them


def test_a_new_value_resets_text_that_was_typed_and_not_accepted(tk_root: tk.Tk) -> None:
    builder = make(tk_root, value=group(rule("colour", "equals", "Red")))
    box = builder._top.items[0].editors[0]
    box.entry.delete(0, "end")
    box.entry.insert(0, "Bl")
    builder.value = group(rule("colour", "equals", "Red"))
    assert box.entry.get() == "Red"


def test_rows_change_kind_and_field_in_place(tk_root: tk.Tk) -> None:
    builder = make(tk_root, value=group(rule("name", "contains", "a"), group(rule("price", "equals", 1))))
    for data in (group(group(rule("name", "is_empty"), match="any"), rule("price", "between", 1, 2)),
                 group(rule("stock", "equals", False), group(rule("made", "equals", "2026-01-01"), rule("colour", "equals", "Blue"))),
                 group(), group(rule("name", "equals", "z"), match="any")):
        builder.value = data
        tk_root.update()
        assert builder.value == data and builder.incomplete == 0


def looks(parent: tk.Misc) -> list[tuple[str, ...]]:
    return [tuple(str(widget.cget(key)) for key in ("background", "foreground", "state") if key in widget.keys())
            for widget in widgets(parent)]


@pytest.mark.parametrize("state", ["normal", "disabled"])
def test_new_rows_look_right_and_old_rows_are_not_dressed_again(tk_root: tk.Tk, state: str, monkeypatch: pytest.MonkeyPatch) -> None:
    theme.attach(tk_root, {"mode": "dark"})
    builder = make(tk_root, value=named("a", "b", "c"), state=state)
    dressed: list[Any] = []
    real = builder._dress_row
    monkeypatch.setattr(builder, "_dress_row", lambda row: (dressed.append(row.frame), real(row)))
    builder.value = named("a", "b", "c", "d")
    tk_root.update()
    assert set(dressed) == {rows_of(builder)[-1]}
    dressed.clear()
    builder.configure(state="normal")
    builder._top.items[0].delete()
    builder.configure(state=state)
    dressed.clear()
    tk_root.update()
    fresh = looks(builder)
    builder.restyle()
    tk_root.update()
    assert looks(builder) == fresh
    assert all(box.state == state for box in combos(builder))


# -- numbers and choices stay what the program gave


@pytest.mark.parametrize(("value", "decimals"), [(0.004, 2), (2.5, 0), ("1.001", 2), (0.1 + 0.2, 2)])
def test_a_number_with_more_decimals_than_the_field_has_is_refused(tk_root: tk.Tk, value: Any, decimals: int) -> None:
    price = [fb.Field("price", "Price", "number", decimals=decimals)]
    with pytest.raises(ValueError, match="decimals"):
        fb.make_predicate(group(rule("price", "greater", value)), price)
    builder = fb.FilterBuilder(tk_root, price)
    with pytest.raises(ValueError, match="decimals"):
        builder.value = group(rule("price", "between", 0, value))


@pytest.mark.parametrize("value", [1.5, "1.50000", Decimal("1.500"), 1e25, -2])
def test_a_number_the_field_can_show_is_exact(value: Any) -> None:
    price = [fb.Field("price", "Price", "number")]
    assert fb.make_predicate(group(rule("price", "equals", value)), price)({"price": Decimal(str(value))})


def test_choices_keep_the_values_of_the_program(tk_root: tk.Tk) -> None:
    fields_ = [fb.Field("level", "Level", "choice", choices=(0, 1, 2))]
    keep = fb.make_predicate(group(rule("level", "equals", 1)), fields_)
    assert [keep({"level": level}) for level in (1, "1", True, 2)] == [True, False, False, False]
    other = fb.make_predicate(group(rule("level", "not_equals", 1)), fields_)
    assert [other({"level": level}) for level in (0, "0", None)] == [True, False, False]
    with pytest.raises(ValueError):
        fb.make_predicate(group(rule("level", "equals", "1")), fields_)
    builder = fb.FilterBuilder(tk_root, fields_, value=group(rule("level", "equals", 0)))
    assert builder.value == group(rule("level", "equals", 0))
    editor = builder._top.items[0].editors[0]
    assert editor.value == "0"
    editor.value = "2"
    assert builder.value == group(rule("level", "equals", 2))


@pytest.mark.parametrize("choices", [(1, "1"), (object(),), (float("nan"),), (None,)])
def test_choices_that_cannot_be_told_apart_or_saved_are_refused(choices: Any) -> None:
    with pytest.raises(ValueError):
        fb.Field("c", "C", "choice", choices=choices)


def test_setting_a_value_replaces_a_date_that_could_not_be_read(tk_root: tk.Tk) -> None:
    builder = make(tk_root, value=group(rule("made", "equals", "2026-01-01")))
    date = found(builder, pickers.DateField)[0]
    type_in(date, "not a date")
    builder.value = group(rule("made", "equals", "2026-01-01"))
    assert found(builder, pickers.DateField) == [date] and date.entry.get() != "not a date" and builder.incomplete == 0


def test_a_row_that_is_kept_keeps_a_number_its_field_cannot_show(tk_root: tk.Tk) -> None:
    data = group(rule("price", "equals", 10**60))
    builder = make(tk_root, value=data)
    builder.value = data
    tk_root.update()
    assert builder.value == data and builder.incomplete == 0
