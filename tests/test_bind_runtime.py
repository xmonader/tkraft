"""Two-way binding to objects and dataclasses, and expression bindings, on real Tk widgets."""

from __future__ import annotations

import dataclasses
import datetime
import tkinter as tk
from decimal import Decimal

import pytest

from tkraft import bind as tkrad_bind
from tkraft import validate as tkrad_validate
from tkraft.bind import Binder, BindingError


@pytest.fixture(autouse=True)
def fixed_scale(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TKRAD_SCALE", "1")
    probe = tk.Tk()
    original = probe.tk.call("tk", "scaling")
    probe.destroy()
    yield
    probe = tk.Tk()
    probe.tk.call("tk", "scaling", original)
    probe.destroy()


class Form(tk.Frame):
    def __init__(self, root: tk.Tk) -> None:
        super().__init__(root, width=400, height=300)
        self.pack()
        self.errors: list[BaseException] = []

    def report_callback_exception(self, kind, error, trace) -> None:  # type: ignore[override]
        self.errors.append(error)


@dataclasses.dataclass
class Address:
    city: str = "Cairo"


@dataclasses.dataclass
class Person:
    name: str = "Ada"
    age: int = 36
    height: float = 1.7
    price: Decimal = Decimal("9.50")
    active: bool = True
    born: datetime.date = datetime.date(1990, 5, 17)
    tags: list = dataclasses.field(default_factory=lambda: ["a", "b"])
    address: Address = dataclasses.field(default_factory=Address)


def entry(form: Form, name: str, y: int = 10) -> tk.Entry:
    var = tk.StringVar(form)
    widget = tk.Entry(form, textvariable=var, name=name)
    widget._var = var
    widget.place(x=10, y=y, width=150, height=22)
    setattr(form, name, widget)
    return widget


@pytest.fixture
def form(tk_root: tk.Tk) -> Form:
    tk_root.deiconify()
    made = Form(tk_root)
    yield made
    made.destroy()


def test_binding_shows_the_object_and_typing_writes_it(form: Form, tk_root: tk.Tk) -> None:
    person = Person()
    binder = Binder(form)
    name, age = entry(form, "name_e"), entry(form, "age_e", 40)
    binder.add(name, "name")
    binder.add(age, "age")
    binder.bind(person)
    assert name._var.get() == "Ada" and age._var.get() == "36"
    name._var.set("Grace")
    age._var.set("45")
    assert person.name == "Grace" and person.age == 45 and isinstance(person.age, int)


def test_changing_the_object_changes_the_control_without_echoing_back(form: Form, tk_root: tk.Tk) -> None:
    person = Person()
    binder = Binder(form)
    name = entry(form, "name_e")
    writes: list[str] = []
    binder.add(name, "name")
    binder.bind(person)
    tk_root.update()
    original_trace = name._var.trace_add("write", lambda *_: writes.append(name._var.get()))
    person.name = "Linus"
    binder.sync()
    assert name._var.get() == "Linus"
    assert person.name == "Linus"
    assert writes == ["Linus"]  # the control was written once, and that did not write the object again


def test_the_poll_finds_changes_by_itself(form: Form, tk_root: tk.Tk) -> None:
    import time

    person = Person()
    binder = Binder(form)
    name = entry(form, "name_e")
    binder.add(name, "name")
    binder.bind(person)
    person.name = "Polled"
    end = time.monotonic() + 2
    while time.monotonic() < end and name._var.get() != "Polled":
        tk_root.update()
        time.sleep(0.01)
    assert name._var.get() == "Polled"


def test_nested_paths_and_dict_models(form: Form) -> None:
    person = Person()
    binder = Binder(form)
    city = entry(form, "city_e")
    binder.add(city, "address.city")
    binder.bind(person)
    assert city._var.get() == "Cairo"
    city._var.set("Oslo")
    assert person.address.city == "Oslo"
    data = {"user": {"name": "x"}}
    other = Binder(form)
    box = entry(form, "box_e", 60)
    other.add(box, "user.name")
    other.bind(data)
    box._var.set("changed")
    assert data["user"]["name"] == "changed"
    data["user"]["name"] = "again"
    other.sync()
    assert box._var.get() == "again"


def test_converters_follow_the_type_of_the_attribute(form: Form) -> None:
    person = Person()
    binder = Binder(form)
    fields = {n: entry(form, f"{n}_e", 10 + i * 30) for i, n in enumerate(("height", "price", "active", "born", "tags"))}
    for key, widget in fields.items():
        binder.add(widget, key)
    binder.bind(person)
    assert fields["active"]._var.get() == "yes" and fields["born"]._var.get() == "1990-05-17"
    assert fields["tags"]._var.get() == "a, b" and fields["price"]._var.get() == "9.50"
    fields["height"]._var.set("1,8")
    fields["price"]._var.set("1.234,50")
    fields["active"]._var.set("no")
    fields["born"]._var.set("2001-02-03")
    fields["tags"]._var.set("x, y , z")
    assert person.height == 1.8 and person.price == Decimal("1234.50") and person.active is False
    assert person.born == datetime.date(2001, 2, 3) and person.tags == ["x", "y", "z"]


def test_text_that_does_not_convert_leaves_the_object_alone_and_marks_the_field(form: Form) -> None:
    person = Person()
    binder = Binder(form)
    validator = tkrad_validate.attach(form)
    age = entry(form, "age_e")
    binder.add(age, "age")
    validator.add(age)
    binder.bind(person)
    age._var.set("abc")
    assert person.age == 36
    assert validator.field(age).problem() == "Enter a whole number."
    age._var.set("12.5")
    assert person.age == 36 and validator.field(age).problem() == "Enter a whole number."
    age._var.set("40")
    assert person.age == 40 and validator.field(age).problem() == ""
    age._var.set("")  # empty is no number: the object keeps 40
    assert person.age == 40


def test_a_field_that_fails_its_rules_does_not_write(form: Form) -> None:
    person = Person()
    binder = Binder(form)
    validator = tkrad_validate.attach(form)
    age = entry(form, "age_e")
    binder.add(age, "age")
    validator.add(age, minimum="0", maximum="120")
    binder.bind(person)
    age._var.set("200")
    assert person.age == 36
    age._var.set("99")
    assert person.age == 99


def test_a_second_object_replaces_the_first_and_none_unbinds(form: Form) -> None:
    one, two = Person(name="One"), Person(name="Two")
    binder = Binder(form)
    name = entry(form, "name_e")
    binder.add(name, "name")
    binder.bind(one)
    binder.bind(two)
    name._var.set("changed")
    assert one.name == "One" and two.name == "changed"
    binder.bind(None)
    name._var.set("after")
    assert two.name == "changed"


def test_a_missing_attribute_is_reported_not_swallowed(form: Form) -> None:
    binder = Binder(form)
    box = entry(form, "box_e")
    binder.add(box, "nothing_here")
    binder.bind(Person())
    assert len(form.errors) == 1 and isinstance(form.errors[0], BindingError) and "nothing_here" in str(form.errors[0])


def test_bad_paths_and_converters_are_refused_when_added(form: Form) -> None:
    binder = Binder(form)
    box = entry(form, "box_e")
    with pytest.raises(BindingError, match="not an attribute path"):
        binder.add(box, "a-b")
    with pytest.raises(BindingError, match="Unknown converter"):
        binder.add(box, "a", "hex")


def test_checkbutton_scale_and_text_bind_too(form: Form) -> None:
    person = Person()
    binder = Binder(form)
    var = tk.BooleanVar(form)
    check = tk.Checkbutton(form, variable=var)
    check.place(x=0, y=100)
    scale_var = tk.DoubleVar(form)
    scale = tk.Scale(form, variable=scale_var, from_=0, to=3, resolution=0.1)
    scale.place(x=0, y=130)
    text = tk.Text(form, width=10, height=2)
    text.place(x=0, y=200)
    binder.add(check, "active")
    binder.add(scale, "height")
    binder.add(text, "name")
    binder.bind(person)
    assert var.get() is True and scale.get() == pytest.approx(1.7) and text.get("1.0", "end-1c") == "Ada"
    var.set(False)
    scale.set(2.5)
    assert person.active is False and person.height == pytest.approx(2.5)
    person.active = True
    binder.sync()
    assert var.get() is True


# -- expressions ------------------------------------------------------------------------------------


def test_enabled_follows_the_text_of_another_field(form: Form, tk_root: tk.Tk) -> None:
    binder = Binder(form)
    name = entry(form, "name_entry")
    ok = tk.Button(form, text="OK")
    ok.place(x=10, y=100)
    form.ok_button = ok
    binder.expression(ok, "enabled", "self.name_entry.value != ''")
    binder.start()
    assert str(ok.cget("state")) == "disabled"
    name._var.set("x")
    assert str(ok.cget("state")) == "normal"
    name._var.set("")
    assert str(ok.cget("state")) == "disabled"


def test_visible_follows_a_checkbutton_and_the_model(form: Form, tk_root: tk.Tk) -> None:
    person = Person(age=10)
    binder = Binder(form)
    box = tk.Entry(form)
    box.place(x=0, y=0, width=50, height=20)
    form.box = box
    binder.bind(person)
    binder.expression(box, "visible", "model.age >= 18")
    binder.start()
    tk_root.update()
    assert not box.winfo_ismapped()
    person.age = 30
    binder.sync()
    tk_root.update()
    assert box.winfo_ismapped()
    person.address.city = "Oslo"  # something the expression never read: nothing to do
    binder.sync()
    assert box.winfo_ismapped()


def test_expressions_over_bound_fields_follow_in_both_directions(form: Form, tk_root: tk.Tk) -> None:
    person = Person(age=10)
    binder = Binder(form)
    age = entry(form, "age_entry")
    adult = tk.Label(form, text="adult")
    adult.place(x=0, y=100)
    form.adult = adult
    binder.add(age, "age")
    binder.bind(person)
    binder.expression(adult, "visible", "model.age >= 18")
    binder.start()
    tk_root.update()
    assert not adult.winfo_ismapped()
    age._var.set("21")  # typing changes the model, the model changes the label
    tk_root.update()
    assert adult.winfo_ismapped()
    person.age = 5
    binder.sync()
    tk_root.update()
    assert not adult.winfo_ismapped() and age._var.get() == "5"


def test_an_error_in_an_expression_is_reported_once_and_the_control_keeps_its_state(form: Form) -> None:
    binder = Binder(form)
    box = entry(form, "box_e")
    other = tk.Button(form, text="b")
    other.place(x=0, y=100)
    binder.expression(other, "enabled", "self.missing_control.value")
    binder.start()
    binder.evaluate_all()
    binder.evaluate_all()
    assert len(form.errors) == 1
    message = str(form.errors[0])
    assert "enabled" in message and "missing_control" in message
    assert str(other.cget("state")) == "normal"


def test_a_syntax_error_is_refused_when_the_expression_is_added(form: Form) -> None:
    binder = Binder(form)
    other = tk.Button(form)
    with pytest.raises(BindingError, match="enabled"):
        binder.expression(other, "enabled", "self.a ==")
    with pytest.raises(BindingError, match="can drive"):
        binder.expression(other, "color", "True")


def test_an_expression_that_keeps_changing_its_own_input_is_caught_as_a_loop(form: Form) -> None:
    binder = Binder(form)
    one = tk.Button(form)
    one.place(x=0, y=0)
    two = tk.Button(form)
    two.place(x=0, y=40)
    form.one, form.two = one, two
    binder.expression(one, "visible", "not self.one.visible")  # flips every time it runs
    with pytest.raises(tkrad_bind.ExpressionError, match="loop"):
        binder.start()


def test_valid_in_an_expression_follows_the_validator(form: Form, tk_root: tk.Tk) -> None:
    validator = tkrad_validate.attach(form)
    binder = Binder(form)
    box = entry(form, "box_e")
    validator.add(box, required=True)
    ok = tk.Button(form, text="ok")
    ok.place(x=0, y=100)
    binder.expression(ok, "enabled", "self.box_e.valid")
    binder.start()
    assert str(ok.cget("state")) == "disabled"
    box._var.set("x")
    assert str(ok.cget("state")) == "normal"


def test_a_destroyed_form_stops_the_poll(form: Form, tk_root: tk.Tk) -> None:
    binder = Binder(form)
    binder.bind(Person())
    assert binder._poll_job is not None
    form.destroy()
    tk_root.update()
    assert binder._closed and binder._poll_job is None


def test_pushing_the_object_into_a_control_never_writes_the_object_back(form: Form) -> None:
    class Counted:
        def __init__(self) -> None:
            self._name = "a"
            self.sets = 0

        @property
        def name(self) -> str:
            return self._name

        @name.setter
        def name(self, value: str) -> None:
            self.sets += 1
            self._name = value

    model = Counted()
    binder = Binder(form)
    box = entry(form, "box_e")
    binder.add(box, "name")
    binder.bind(model)
    model._name = "from outside"
    binder.sync()
    binder.sync()
    assert box._var.get() == "from outside" and model.sets == 0
    box._var.set("typed")
    binder.sync()
    assert model.sets == 1 and model.name == "typed"
