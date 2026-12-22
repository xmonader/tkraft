"""Validation rules, inline messages and button guards on real Tk widgets."""

from __future__ import annotations

import tkinter as tk
from decimal import Decimal

import pytest

from tkraft import fields
from tkraft import theme as tkrad_theme
from tkraft import validate as tkrad_validate
from tkraft import value as tkrad_value
from tkraft.validate import Validator


@pytest.fixture(autouse=True)
def fixed_scale(monkeypatch: pytest.MonkeyPatch):
    """Pin the scale and give back Tk's scaling afterwards: Tk keeps it per display, not per root."""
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


def entry(form: tk.Frame, name: str = "e", text: str = "", y: int = 10) -> tk.Entry:
    var = tk.StringVar(form, value=text)
    widget = tk.Entry(form, textvariable=var)
    widget._var = var  # keep the variable alive
    widget.place(x=10, y=y, width=200, height=24)
    return widget


def settle(root: tk.Tk) -> None:
    root.update()


@pytest.fixture
def form(tk_root: tk.Tk) -> Form:
    tk_root.deiconify()
    tk_root.geometry("500x400+0+0")
    made = Form(tk_root)
    yield made
    made.destroy()


def test_required_range_and_pattern_report_the_right_message(form: Form, tk_root: tk.Tk) -> None:
    validator = Validator(form)
    name = entry(form, "name")
    age = entry(form, "age", y=60)
    code = entry(form, "code", y=110)
    validator.add(name, required=True)
    validator.add(age, minimum="18", maximum="65")
    validator.add(code, pattern=r"[A-Z]{3}-\d{3}")
    assert validator.field(name).problem() == "This field is required."
    assert validator.field(age).problem() == ""  # empty and not required is fine
    age.insert(0, "17")
    assert validator.field(age).problem() == "Enter a value from 18 to 65."
    age.delete(0, "end")
    age.insert(0, "abc")
    assert validator.field(age).problem() == "Enter a number."
    age.delete(0, "end")
    age.insert(0, "1,5")  # locale-neutral: a comma is read as a decimal mark here
    assert validator.field(age).problem() == "Enter a value from 18 to 65."
    age.delete(0, "end")
    age.insert(0, "30")
    assert validator.field(age).problem() == ""
    code.insert(0, "ab-12")
    assert validator.field(code).problem() == "This does not match the expected format."
    code.delete(0, "end")
    code.insert(0, "ABC-123")
    assert validator.field(code).problem() == ""


def test_a_one_sided_range_says_which_side(form: Form) -> None:
    validator = Validator(form)
    low = entry(form)
    validator.add(low, minimum="5")
    low.insert(0, "2")
    assert validator.field(low).problem() == "Must be at least 5."
    high = entry(form, y=50)
    validator.add(high, maximum="9.5")
    high.insert(0, "10")
    assert validator.field(high).problem() == "Must be at most 9.5."


def test_a_custom_function_may_return_a_message_false_or_nothing(form: Form) -> None:
    validator = Validator(form)
    box = entry(form, text="x")
    field = validator.add(box)
    box.on_validate = lambda value: "no x allowed" if "x" in value else None
    assert field.problem() == "no x allowed"
    box.on_validate = lambda value: False
    assert field.problem() == "This value is not valid."
    box.on_validate = lambda value: True
    assert field.problem() == ""


def test_an_error_in_a_custom_function_is_reported_not_swallowed(form: Form) -> None:
    validator = Validator(form)
    box = entry(form, text="x")
    field = validator.add(box)

    def broken(value):
        raise KeyError("boom")

    box.on_validate = broken
    assert field.problem() == "This value could not be checked."
    assert len(form.errors) == 1 and isinstance(form.errors[0], KeyError)


def test_the_message_appears_on_focus_out_below_the_field_and_clears_when_fixed(form: Form, tk_root: tk.Tk) -> None:
    validator = Validator(form)
    box = entry(form)
    other = entry(form, y=100)
    validator.add(box, required=True)
    box.focus_force()
    settle(tk_root)
    assert validator.field(box)._label is None  # nothing shown while the user has not left the field
    other.focus_force()
    settle(tk_root)
    label = validator.field(box)._label
    assert label is not None and label.winfo_ismapped() and label.cget("text") == "This field is required."
    assert label.winfo_y() >= box.winfo_y() + box.winfo_height()
    assert label.winfo_x() == box.winfo_x()
    box.insert(0, "ok")  # once shown, a fix clears it at once, without leaving the field again
    settle(tk_root)
    assert not label.winfo_ismapped()


def test_the_message_can_sit_to_the_right_of_the_field(form: Form, tk_root: tk.Tk) -> None:
    validator = Validator(form)
    box = entry(form)
    validator.add(box, required=True, position="right")
    validator.validate_all(show=True, focus=False)
    settle(tk_root)
    label = validator.field(box)._label
    assert label.winfo_x() >= box.winfo_x() + box.winfo_width()


def test_no_message_on_every_key_unless_asked(form: Form, tk_root: tk.Tk) -> None:
    validator = Validator(form)
    quiet = entry(form)
    live = entry(form, y=60)
    validator.add(quiet, pattern=r"\d+")
    validator.add(live, pattern=r"\d+", trigger="key")
    quiet.insert(0, "a")
    live.insert(0, "a")
    settle(tk_root)
    assert validator.field(quiet)._label is None
    assert validator.field(live)._label is not None and validator.field(live).shown


def test_validate_all_shows_every_message_and_focuses_the_first_bad_field(form: Form, tk_root: tk.Tk) -> None:
    validator = Validator(form)
    one, two = entry(form), entry(form, y=60)
    validator.add(one, required=True)
    validator.add(two, required=True)
    two.insert(0, "x")
    tk_root.focus_force()
    settle(tk_root)
    assert validator.validate_all() is False
    settle(tk_root)
    assert tk_root.focus_get() is one
    assert validator.errors() == {one.winfo_name(): "This field is required."}
    one.insert(0, "y")
    assert validator.validate_all() is True


def test_an_error_message_overrides_the_builtin_text(form: Form) -> None:
    validator = Validator(form)
    box = entry(form)
    validator.add(box, required=True, message="Tell us your name")
    assert validator.field(box).problem() == "Tell us your name"


def test_a_disable_guard_keeps_the_button_off_until_everything_is_valid(form: Form, tk_root: tk.Tk) -> None:
    validator = Validator(form)
    box = entry(form)
    ok = tk.Button(form, text="OK")
    ok.place(x=10, y=200)
    validator.add(box, required=True)
    validator.guard(ok, "disable")
    assert str(ok.cget("state")) == "disabled"
    assert validator.field(box)._label is None  # disabling the button shows no message
    box.insert(0, "a")
    assert str(ok.cget("state")) == "normal"
    box.delete(0, "end")
    assert str(ok.cget("state")) == "disabled"


def test_a_refuse_guard_shows_the_messages_and_does_not_run_the_command(form: Form, tk_root: tk.Tk) -> None:
    validator = Validator(form)
    box = entry(form)
    ran: list[int] = []
    ok = tk.Button(form, text="OK", command=lambda: ran.append(1))
    ok.place(x=10, y=200)
    validator.add(box, required=True)
    validator.guard(ok, "refuse")
    ok.invoke()
    settle(tk_root)
    assert ran == [] and validator.field(box)._label.winfo_ismapped()
    box.insert(0, "a")
    ok.invoke()
    assert ran == [1]


def test_the_form_tells_its_listeners_when_validity_flips(form: Form) -> None:
    validator = Validator(form)
    box = entry(form)
    validator.add(box, required=True)
    seen: list[bool] = []
    validator.on_change(lambda: seen.append(validator.valid))
    box.insert(0, "a")
    box.delete(0, "end")
    assert seen == [True, False]


def test_numbers_and_booleans_count_as_values_for_required(form: Form) -> None:
    assert tkrad_validate.is_blank("  ") and tkrad_validate.is_blank(None) and tkrad_validate.is_blank([])
    assert not tkrad_validate.is_blank(0) and not tkrad_validate.is_blank(False) and not tkrad_validate.is_blank(Decimal(0))


def test_the_message_follows_dark_mode(tk_root: tk.Tk) -> None:
    theme = tkrad_theme.attach(tk_root, {})
    theme.set_mode("dark")
    tk_root.deiconify()
    frame = Form(tk_root)
    box = entry(frame)
    validator = Validator(frame)
    validator.add(box, required=True)
    validator.validate_all(show=True, focus=False)
    label = validator.field(box)._label
    assert str(label.cget("foreground")) == theme.colour("danger") == tkrad_theme.DARK["danger"]
    theme.set_mode("light")
    tk_root.update()
    assert str(label.cget("foreground")) == tkrad_theme.LIGHT["danger"]
    frame.destroy()


def test_destroying_a_field_removes_its_message_and_its_rules(form: Form, tk_root: tk.Tk) -> None:
    validator = Validator(form)
    box = entry(form)
    validator.add(box, required=True)
    validator.validate_all(show=True, focus=False)
    label = validator.field(box)._label
    box.destroy()
    settle(tk_root)
    assert validator.fields == [] and not label.winfo_exists()


def test_a_bad_rule_setting_is_refused(form: Form) -> None:
    box = entry(form)
    with pytest.raises(ValueError, match="validate_on"):
        Validator(form).add(box, trigger="always")
    with pytest.raises(ValueError, match="not a number|empty"):
        Validator(form).add(box, minimum="abc")


def test_read_write_and_watch_work_on_each_kind_of_control(tk_root: tk.Tk) -> None:
    frame = tk.Frame(tk_root)
    var = tk.StringVar(frame, value="a")
    entry_widget = tk.Entry(frame, textvariable=var)
    text = tk.Text(frame)
    check_var = tk.BooleanVar(frame, value=False)
    check = tk.Checkbutton(frame, variable=check_var)
    scale_var = tk.DoubleVar(frame)
    scale = tk.Scale(frame, variable=scale_var, from_=0, to=10)
    seen: list[str] = []
    tkrad_value.watch(entry_widget, lambda: seen.append("entry"))
    tkrad_value.watch(check, lambda: seen.append("check"))
    tkrad_value.write(entry_widget, "hello")
    assert tkrad_value.read(entry_widget) == "hello" and var.get() == "hello"
    tkrad_value.write(check, True)
    assert tkrad_value.read(check) is True and check_var.get() is True
    tkrad_value.write(text, "line")
    assert tkrad_value.read(text) == "line"
    tkrad_value.write(scale, 4)
    assert tkrad_value.read(scale) == 4.0
    assert seen == ["entry", "check"]
    var.set("typed")  # a change from anywhere reaches the watcher
    assert seen[-1] == "entry"
    with pytest.raises(tkrad_value.NoValue):
        tkrad_value.read(tk.Canvas(frame))


def test_enabled_and_visible_for_a_control_and_a_container(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    holder = tk.Frame(tk_root)
    holder.pack()
    inner = tk.Entry(holder)
    inner.pack()
    button = tk.Button(tk_root, text="b")
    button.place(x=5, y=7, width=60, height=20)
    tk_root.update()
    tkrad_value.set_enabled(holder, False)
    assert str(inner.cget("state")) == "disabled"
    tkrad_value.set_enabled(holder, True)
    assert str(inner.cget("state")) == "normal"
    tkrad_value.set_visible(button, False)
    tk_root.update()
    assert not button.winfo_ismapped() and not tkrad_value.is_visible(button)
    tkrad_value.set_visible(button, True)
    tk_root.update()
    assert button.winfo_ismapped() and (button.winfo_x(), button.winfo_y()) == (5, 7)
    tkrad_value.set_visible(inner, False)
    tkrad_value.set_visible(inner, True)
    tk_root.update()
    assert inner.winfo_manager() == "pack"


def test_a_partly_filled_mask_and_a_bad_number_make_the_field_invalid(form: Form, tk_root: tk.Tk) -> None:
    from decimal import Decimal

    from tkraft.input import attach_mask, attach_number

    validator = Validator(form)
    phone = entry(form)
    attach_mask(phone, "(###) ###-####")
    amount = entry(form, y=60)
    attach_number(amount, mode="decimal", minimum=Decimal(0), maximum=Decimal(10))
    validator.add(phone)
    validator.add(amount)
    phone._var.set("555")
    assert validator.field(phone).problem() == "Complete the value."
    phone._var.set("5551234567")
    assert validator.field(phone).problem() == ""
    amount._var.set("11")
    assert validator.field(amount).problem() == "Enter a value from 0.00 to 10.00."
    amount._var.set("-")
    assert validator.field(amount).problem() == "Enter a number."
    amount._var.set("5")
    assert validator.field(amount).problem() == "" and validator.valid


def test_a_field_with_a_message_gets_the_red_outline_until_it_is_fixed_or_released(tk_root: tk.Tk) -> None:
    entry = fields.LabeledEntry(tk_root)
    entry.pack()
    form = Validator(tk_root)
    form.add(entry, required=True)
    assert not form.check(entry, show=False) and not entry.invalid
    assert not form.check(entry) and entry.invalid
    entry.value = "Ada"
    assert form.check(entry) and not entry.invalid
    entry.value = ""
    assert not form.check(entry) and entry.invalid
    form.drop(entry)
    assert not entry.invalid
