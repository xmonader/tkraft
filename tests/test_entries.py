"""PasswordEntry and IpEntry: typing, pasting, the keyboard, the mouse, the variable, states and the three styles."""

from __future__ import annotations

import ipaddress
import tkinter as tk
from collections.abc import Iterator
from typing import Any

import pytest

from tkraft import entries, look, model, records, theme

STYLES = ("win95", "beos")


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    """A visible window; a test fails when a callback raised."""
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("700x500+0+0")
    tk_root.update()
    yield tk_root
    assert errors == []


def show(control: Any) -> Any:
    control.pack(padx=20, pady=10, anchor="w")
    control.update()
    return control


def focus(widget: tk.Misc) -> None:
    widget.focus_force()
    widget.update()


def key(widget: tk.Misc, keysym: str, state: int = 0) -> None:
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    widget.update()


def type_in(screen: tk.Tk, text: str) -> None:
    """Type into whatever has the focus, as a person does: the focus may move between keys."""
    for char in text:
        target = screen.focus_get()
        assert target is not None
        key(target, {".": "period", " ": "space", "-": "minus"}.get(char, char))


def click(widget: tk.Misc, x: int = 3, y: int = 3) -> None:
    widget.event_generate("<ButtonPress-1>", x=x, y=y)
    widget.event_generate("<ButtonRelease-1>", x=x, y=y)
    widget.update()


def clipboard(screen: tk.Tk) -> str:
    return str(screen.clipboard_get())


# -- strength ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "score"), [
    ("", 0), ("Ab1!x", 0), ("Ab1!xyz", 0),  # under 8 characters
    ("aaaaaaaaaaaa", 0), ("abababababab", 0),  # under 4 different characters
    ("password", 0), ("Password123!", 0), ("12345678", 0), ("Qwerty2024", 0),  # common, also with digits added
    ("tmvkqzhw", 1), ("tmvkqzhw7", 2), ("Tmvkqzhw7", 3), ("Tmvkq!hw", 3),
    ("tmvkqzhwpxra", 2), ("tmvkqzhwpxra7", 3), ("tmvkqzhwpxrajjdy", 3), ("Tmvkqzhw7pxra", 4),
])
def test_strength_follows_its_rules(text: str, score: int) -> None:
    assert entries.strength(text) == score


@pytest.mark.parametrize("text", ["abcd1234!", "12345678!", "trustno1!", "abc123!!!", "1q2w3e4r2024."])
def test_a_common_password_ending_in_a_digit_stays_common_with_more_added(text: str) -> None:
    assert entries.strength(text) == 0


def test_strength_takes_text_only() -> None:
    with pytest.raises(TypeError):
        entries.strength(None)  # type: ignore[arg-type]


# -- password ------------------------------------------------------------------------------------------


def test_a_password_is_hidden_until_the_eye_is_clicked(screen: tk.Tk) -> None:
    field = show(entries.PasswordEntry(screen))
    assert field.value == "" and field.revealed is False and field.entry.cget("show") == "\u2022"
    focus(field.entry)
    type_in(screen, "s3cret")
    assert field.value == "s3cret" and field.entry.cget("show") == "\u2022"
    click(field.eye)
    assert field.revealed is True and field.entry.cget("show") == ""
    click(field.eye)
    assert field.revealed is False and field.entry.cget("show") == "\u2022"


@pytest.mark.parametrize("keysym", ["F4", "Alt-Down"])
def test_the_eye_has_keys(screen: tk.Tk, keysym: str) -> None:
    field = show(entries.PasswordEntry(screen, text="abc"))
    focus(field.entry)
    if keysym == "F4":
        key(field.entry, "F4")
    else:
        field.entry.event_generate("<Alt-Down>")
        field.update()
    assert field.revealed is True and field.entry.cget("show") == ""


@pytest.mark.parametrize("event", ["<<Copy>>", "<<Cut>>"])
def test_hidden_text_does_not_reach_the_clipboard(screen: tk.Tk, event: str) -> None:
    field = show(entries.PasswordEntry(screen, text="s3cret"))
    screen.clipboard_clear()
    screen.clipboard_append("before")
    focus(field.entry)
    field.entry.selection_range(0, "end")
    field.entry.event_generate(event)
    field.update()
    assert clipboard(screen) == "before" and field.value == "s3cret"
    with pytest.raises(tk.TclError):
        screen.selection_get()  # nor the selection that a middle click pastes


def test_shown_text_can_be_copied(screen: tk.Tk) -> None:
    field = show(entries.PasswordEntry(screen, text="s3cret"))
    field.revealed = True
    focus(field.entry)
    field.entry.selection_range(0, "end")
    field.entry.event_generate("<<Copy>>")
    field.update()
    assert clipboard(screen) == "s3cret"
    field.revealed = False
    with pytest.raises(tk.TclError):
        screen.selection_get()


def test_caps_lock_is_told_while_typing_with_it_on(screen: tk.Tk) -> None:
    field = show(entries.PasswordEntry(screen))
    focus(field.entry)
    assert field.caps_lock is False and not field.warning.winfo_ismapped()
    key(field.entry, "A", state=2)
    assert field.caps_lock is True and field.warning.winfo_ismapped() and "Caps Lock" in field.warning.cget("text")
    key(field.entry, "b")
    assert field.caps_lock is False and not field.warning.winfo_ismapped()
    key(field.entry, "Caps_Lock")  # turning it on: the state is the one before the key
    assert field.caps_lock is True
    key(field.entry, "Caps_Lock", state=2)
    assert field.caps_lock is False
    key(field.entry, "A", state=2)
    other = tk.Entry(screen)
    other.pack()
    focus(other)
    assert field.caps_lock is False and not field.warning.winfo_ismapped()


def test_the_meter_shows_the_strength_and_its_word(screen: tk.Tk) -> None:
    field = show(entries.PasswordEntry(screen, meter=True))
    assert field.meter is not None and field.meter.score == 0 and field.meter.word == ""
    focus(field.entry)
    type_in(screen, "tmvk")
    assert (field.meter.score, field.meter.word) == (0, "Very weak")
    type_in(screen, "qzhw7")
    assert (field.meter.score, field.meter.word) == (2, "Fair")
    screen.update()
    texts = [field.meter.itemcget(item, "text") for item in field.meter.find_all() if field.meter.type(item) == "text"]
    assert texts == ["Fair"]
    assert show(entries.PasswordEntry(screen)).meter is None


def test_password_variable_and_callbacks(screen: tk.Tk) -> None:
    variable = tk.StringVar(screen, value="from the variable")
    field = show(entries.PasswordEntry(screen, variable=variable, meter=True))
    seen: list[str] = []
    calls: list[int] = []
    field.on_change = seen.append
    field.watch(lambda: calls.append(1))
    assert field.value == "from the variable" and field.variable is variable
    variable.set("outside")
    assert field.value == "outside" and field.entry.get() == "outside"
    field.value = "inside"
    assert variable.get() == "inside" and seen == ["outside", "inside"] and len(calls) == 2
    field.value = None
    assert field.value == ""
    assert entries.PasswordEntry(screen, text="given", variable=variable).value == "given" == variable.get()


def test_a_disabled_password_takes_nothing(screen: tk.Tk) -> None:
    field = show(entries.PasswordEntry(screen, text="abc"))
    field.revealed = True
    field.configure(state="disabled")
    assert field.cget("state") == "disabled" and field.revealed is False and field.entry.cget("show") == "\u2022"
    assert str(field.entry.cget("state")) == "disabled"
    click(field.eye)
    assert field.revealed is False
    field.entry.event_generate("<F4>")
    field.update()
    assert field.revealed is False
    field.revealed = True
    assert field.revealed is False
    field.set_enabled(True)
    assert field.state == "normal" and str(field.entry.cget("state")) == "normal"


@pytest.mark.parametrize(("options", "error"), [
    ({"state": "off"}, ValueError), ({"show": "*"}, TypeError), ({"exportselection": True}, TypeError), ({"mask": "**"}, ValueError),
    ({"mask": ""}, ValueError), ({"text": 3}, TypeError), ({"variable": "name"}, TypeError), ({"colour": "red"}, TypeError),
])
def test_password_bad_input(screen: tk.Tk, options: dict[str, Any], error: type[Exception]) -> None:
    with pytest.raises(error):
        entries.PasswordEntry(screen, **options)


def test_password_refuses_bad_values_and_options_later(screen: tk.Tk) -> None:
    field = show(entries.PasswordEntry(screen))
    with pytest.raises(TypeError):
        field.value = 5
    with pytest.raises(TypeError):
        field.configure(show="")
    with pytest.raises(ValueError):
        field.configure(state="x")
    assert field.entry.cget("show") == "\u2022"


# -- address -------------------------------------------------------------------------------------------


def texts(field: entries.IpEntry) -> list[str]:
    return [part.get() for part in field.parts]


def focused(screen: tk.Tk, field: entries.IpEntry) -> int:
    return field.parts.index(screen.focus_get())  # type: ignore[arg-type]


def test_an_empty_address(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen))
    assert field.value == "" and field.address is None and field.is_empty and not field.complete and len(field.parts) == 4


def test_typing_moves_on_after_three_digits_and_on_a_dot(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen))
    focus(field)
    type_in(screen, "192")
    assert focused(screen, field) == 1
    type_in(screen, ".")  # already moved on: the dot does not skip a part
    assert focused(screen, field) == 1
    type_in(screen, "168.1.20")
    assert texts(field) == ["192", "168", "1", "20"] and focused(screen, field) == 3
    assert field.value == "192.168.1.20" and field.address == ipaddress.IPv4Address("192.168.1.20") and field.complete


def test_a_dot_on_an_empty_part_stays(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen))
    focus(field)
    type_in(screen, "..")
    assert focused(screen, field) == 0


def test_a_dot_after_automatic_advance_does_not_skip_an_old_part(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen, text="10.20.30.40"))
    focus(field)
    field.parts[0].selection_range(0, "end")
    type_in(screen, "172.16")
    assert texts(field) == ["172", "16", "30", "40"]


def test_a_part_over_255_and_a_letter_are_refused(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen))
    focus(field)
    type_in(screen, "25")
    type_in(screen, "6a-")
    assert texts(field) == ["25", "", "", ""] and focused(screen, field) == 0
    type_in(screen, "5")
    assert texts(field)[0] == "255" and focused(screen, field) == 1
    field.parts[2].insert(0, "999")  # nor from code or a class binding
    assert texts(field)[2] == ""


def test_partly_filled_is_not_a_value(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen))
    other = tk.Entry(screen)
    other.pack()
    focus(field)
    type_in(screen, "10.0.")
    assert field.value == "10.0.." and field.address is None and not field.is_empty and not field.complete
    assert field.invalid is False, "no complaint while it is being typed"
    assert field.tkrad_incomplete() is True
    focus(other)
    assert field.invalid is True
    focus(field.parts[0])
    assert field.invalid is False


def test_leading_zeros_count_as_decimal(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen))
    focus(field)
    type_in(screen, "010.001.000.007")
    assert texts(field) == ["010", "001", "000", "007"] and field.value == "10.1.0.7"


def test_backspace_goes_back_across_parts(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen))
    focus(field)
    type_in(screen, "10.2")
    key(field.parts[1], "BackSpace")
    assert texts(field) == ["10", "", "", ""] and focused(screen, field) == 1
    key(field.parts[1], "BackSpace")
    assert texts(field) == ["1", "", "", ""] and focused(screen, field) == 0
    key(field.parts[0], "BackSpace")
    key(field.parts[0], "BackSpace")
    assert texts(field) == ["", "", "", ""] and field.value == ""


def test_delete_and_a_selection(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen, text="100.2.3.4"))
    focus(field)
    field.parts[0].icursor(0)
    key(field.parts[0], "Delete")
    assert texts(field)[0] == "00"
    field.parts[0].selection_range(0, "end")
    key(field.parts[0], "BackSpace")
    assert texts(field)[0] == "" and focused(screen, field) == 0


def test_arrows_home_and_end(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen, text="10.20.30.40"))
    focus(field)
    field.parts[0].icursor("end")
    key(field.parts[0], "Right")
    assert focused(screen, field) == 1 and field.parts[1].index("insert") == 0
    key(field.parts[1], "Right")
    assert focused(screen, field) == 1 and field.parts[1].index("insert") == 1
    key(field.parts[1], "Left")
    key(field.parts[1], "Left")
    assert focused(screen, field) == 0 and field.parts[0].index("insert") == 2
    key(field.parts[0], "End")
    assert focused(screen, field) == 3 and field.parts[3].index("insert") == 2
    key(field.parts[3], "Home")
    assert focused(screen, field) == 0 and field.parts[0].index("insert") == 0
    key(field.parts[0], "Left")
    assert focused(screen, field) == 0


def test_tab_stops_once(screen: tk.Tk) -> None:
    before, field, after = tk.Entry(screen), entries.IpEntry(screen), tk.Entry(screen)
    for each in (before, field, after):
        each.pack()
    screen.update()
    assert before.tk_focusNext() is field.parts[0] and field.parts[0].tk_focusNext() is after
    focus(field)
    type_in(screen, "1.2.")
    assert field.parts[2].tk_focusNext() is after and field.parts[2].tk_focusPrev() is before


@pytest.mark.parametrize("at", [0, 2])
def test_pasting_a_whole_address_fills_every_part(screen: tk.Tk, at: int) -> None:
    field = show(entries.IpEntry(screen))
    screen.clipboard_clear()
    screen.clipboard_append("  172.16.254.1\n")
    focus(field.parts[at])
    field.parts[at].event_generate("<<Paste>>")
    field.update()
    assert texts(field) == ["172", "16", "254", "1"] and focused(screen, field) == 3


@pytest.mark.parametrize("junk", ["300.1.1.1", "1.2.3", "1.2.3.4.5", "hello", "1234", "", "a.b.c.d", "\u0661.2.3.4"])
def test_pasting_junk_changes_nothing(screen: tk.Tk, junk: str) -> None:
    field = show(entries.IpEntry(screen, text="9.9.9.9"))
    screen.clipboard_clear()
    screen.clipboard_append(junk)
    focus(field)
    field.parts[0].selection_range(0, "end")
    field.parts[0].event_generate("<<Paste>>")
    field.update()
    assert texts(field) == ["9", "9", "9", "9"]


def test_pasting_digits_goes_into_the_part(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen))
    screen.clipboard_clear()
    screen.clipboard_append("42")
    focus(field.parts[1])
    field.parts[1].event_generate("<<Paste>>")
    field.update()
    assert texts(field) == ["", "42", "", ""]


def test_address_variable_value_and_callbacks(screen: tk.Tk) -> None:
    variable = tk.StringVar(screen, value="10.0.0.1")
    field = show(entries.IpEntry(screen, variable=variable))
    seen: list[str] = []
    field.on_change = seen.append
    assert field.value == "10.0.0.1"
    field.value = "192.168.0.254"
    assert variable.get() == "192.168.0.254" and seen == ["192.168.0.254"], "one call for the whole address"
    variable.set("8.8.4.4")
    assert texts(field) == ["8", "8", "4", "4"] and seen[-1] == "8.8.4.4" and len(seen) == 2
    field.address = ipaddress.IPv4Address("1.2.3.4")
    assert field.value == "1.2.3.4"
    field.address = None
    assert field.value == "" and variable.get() == ""
    focus(field)
    type_in(screen, "7")
    assert variable.get() == "7..." and seen[-1] == "7..."
    field.value = field.value  # what value gives can be set again
    assert texts(field) == ["7", "", "", ""]


def test_a_variable_with_junk_is_shown_as_wrong(screen: tk.Tk) -> None:
    variable = tk.StringVar(screen, value="1.2.3.4")
    field = show(entries.IpEntry(screen, variable=variable))
    variable.set("nonsense")
    assert field.value == "" and field.address is None and field.invalid is True and variable.get() == "nonsense"
    field.value = "1.1.1.1"
    assert field.invalid is False and variable.get() == "1.1.1.1"


@pytest.mark.parametrize(("value", "error"), [
    ("1.2.3", ValueError), ("256.0.0.1", ValueError), ("a.b.c.d", ValueError), ("0001.2.3.4", ValueError), (5, TypeError),
    (ipaddress.IPv6Address("::1"), TypeError),
])
def test_address_bad_input(screen: tk.Tk, value: Any, error: type[Exception]) -> None:
    with pytest.raises(error):
        entries.IpEntry(screen, text=value)
    field = show(entries.IpEntry(screen, text="1.1.1.1"))
    with pytest.raises(error):
        field.value = value
    assert field.value == "1.1.1.1"


def test_address_bad_options(screen: tk.Tk) -> None:
    with pytest.raises(ValueError):
        entries.IpEntry(screen, state="off")
    with pytest.raises(TypeError):
        entries.IpEntry(screen, variable=3)
    with pytest.raises(TypeError):
        entries.IpEntry(screen, width=3)
    with pytest.raises(ValueError):
        entries.IpEntry(screen, text="1.1.1.1", variable=tk.StringVar(screen, value="x"), state="nope")


@pytest.mark.parametrize("state", ["disabled", "readonly"])
def test_a_field_that_is_off_keeps_its_address(screen: tk.Tk, state: str) -> None:
    field = show(entries.IpEntry(screen, text="10.0.0.1", state=state))
    screen.clipboard_clear()
    screen.clipboard_append("2.2.2.2")
    part = field.parts[0]
    focus(part)
    for keysym in ("5", "BackSpace", "Delete"):
        key(part, keysym)
    part.event_generate("<<Paste>>")
    part.event_generate("<<Cut>>")
    field.update()
    assert field.value == "10.0.0.1" and str(part.cget("state")) == state and field.cget("state") == state
    field.value = "3.3.3.3"  # code may still set it
    assert field.value == "3.3.3.3" and str(part.cget("state")) == state
    field.configure(state="normal")
    assert str(part.cget("state")) == "normal"
    field.set_enabled(False)
    assert str(part.cget("state")) == "disabled"


def test_a_click_on_the_box_goes_to_the_first_empty_part(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen, text="1.2.."))
    screen.focus_force()
    click(field.backing)
    assert focused(screen, field) == 2


def test_moving_between_the_parts_does_not_leave_the_field(screen: tk.Tk) -> None:
    source = records.RecordSet(screen)
    source.model = model.TableModel(["ip", "name"], [("10.0.0.1", "a")])
    source.first()
    field = show(entries.IpEntry(screen))
    records.bind_field(field, source, "ip")
    left: list[str] = []
    field.bind("<FocusOut>", lambda _event: left.append(field.value), add="+")
    other = tk.Entry(screen)
    other.pack()
    focus(field.parts[0])
    field.parts[0].selection_range(0, "end")
    type_in(screen, "192.168.1.20")
    key(field.parts[3], "Home")
    assert left == []
    assert source.model.value(0, "ip") == "10.0.0.1", "stored only when the field is left"
    focus(other)
    assert left and set(left) == {"192.168.1.20"}
    assert source.model.value(0, "ip") == "192.168.1.20"


@pytest.mark.parametrize("through", ["value", "address", "variable"])
def test_clearing_a_focused_address_starts_again_at_the_first_part(screen: tk.Tk, through: str) -> None:
    field = show(entries.IpEntry(screen))
    focus(field)
    type_in(screen, "192.168.1.1")
    if through == "variable":
        field.variable.set("")
    else:
        setattr(field, through, None)
    screen.update()
    assert focused(screen, field) == 0
    type_in(screen, "10.0.0.7")
    assert field.value == "10.0.0.7"


def test_clearing_an_address_leaves_the_keyboard_elsewhere(screen: tk.Tk) -> None:
    field = show(entries.IpEntry(screen, text="1.2.3.4"))
    other = tk.Entry(screen)
    other.pack()
    focus(other)
    field.value = ""
    screen.update()
    assert screen.focus_get() is other


def test_a_variable_that_already_holds_junk_is_shown_as_wrong(screen: tk.Tk) -> None:
    variable = tk.StringVar(screen, value="n/a")
    field = show(entries.IpEntry(screen, variable=variable))
    assert field.value == "" and field.invalid is True and field.tkrad_incomplete() is True
    assert variable.get() == "n/a"
    field.value = "1.1.1.1"
    assert field.invalid is False and variable.get() == "1.1.1.1"
    with pytest.raises(ValueError):
        entries.IpEntry(screen, text="n/a")


# -- the three styles ----------------------------------------------------------------------------------


def attach(screen: tk.Tk, style: str) -> dict[str, str]:
    theme.attach(screen, {"style": style})
    return look.colours(screen)


def outer(field: Any) -> str:
    """The colour of the outermost drawn rectangle of the box: the line, or the field itself when there is none."""
    return str(field.backing.itemcget(field.backing.find_all()[0], "fill"))


def painted(screen: tk.Tk, draw: Any) -> set[tuple[str, str, str]]:
    """The fill, outline and relief of the boxes that ``draw()`` asks ``paint`` for."""
    screen.update()
    screen.__dict__.setdefault("_tkrad_paint", {}).clear()
    screen.__dict__["_tkrad_paint_pixels"] = 0
    draw()
    screen.update()
    return {(k[4], k[5], k[-3]) for k in screen.__dict__["_tkrad_paint"] if k[0] == "box"}


@pytest.mark.parametrize("style", STYLES)
def test_classic_boxes_are_white_with_no_line_until_focused(screen: tk.Tk, style: str) -> None:
    p = attach(screen, style)
    password, address = show(entries.PasswordEntry(screen)), show(entries.IpEntry(screen))
    focus_colour = look.style_colour(screen, "focus", p["accent"])
    for field, box, entry in ((password, password.field, password.entry), (address, address, address.parts[0])):
        assert box.backing.relief == "sunken" and outer(box) == p["surface"] == str(entry.cget("background"))
        box.event_generate("<Enter>")
        screen.update()
        assert outer(box) == p["surface"], "nothing lights up under the pointer"
        focus(entry)
        assert outer(box) == focus_colour, field


@pytest.mark.parametrize("style", STYLES)
def test_the_eye_is_a_grey_button_that_stays_pressed_while_the_text_shows(screen: tk.Tk, style: str) -> None:
    p = attach(screen, style)
    field = show(entries.PasswordEntry(screen))
    assert field.eye.is_button
    face = (p["window"], "", "raised")
    assert face in painted(screen, field.field.restyle)
    seen = painted(screen, lambda: setattr(field, "revealed", True))
    assert (p["window"], "", "pressed") in seen and face not in seen


@pytest.mark.parametrize("style", STYLES)
def test_the_meter_lies_in_on_white_in_a_classic_style(screen: tk.Tk, style: str) -> None:
    p = attach(screen, style)
    field = show(entries.PasswordEntry(screen, meter=True, text="Tmvkqzhw7pxra"))
    assert field.meter is not None
    seen = painted(screen, field.meter.redraw)
    assert (p["surface"], "", "sunken") in seen
    assert p["accent_soft"] not in {fill for fill, _edge, _relief in seen}
    fills = [field.meter.itemcget(i, "fill") for i in field.meter.find_withtag("segment")]
    assert fills == [p["success"]] * 4


def test_modern_meter_and_theme_change(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    field = show(entries.PasswordEntry(screen, meter=True, text="tmvkqzhw"))
    address = show(entries.IpEntry(screen))
    before = str(address.parts[0].cget("background"))
    assert str(field.meter.cget("background")) == look.behind(field.meter)  # type: ignore[union-attr,arg-type]
    attached.set_mode("dark")
    screen.update()
    p = look.colours(screen)
    assert str(address.parts[0].cget("background")) == p["surface"] != before
    assert str(field.entry.cget("background")) == p["surface"]
    assert str(field.cget("background")) == p["window"]


def test_a_destroyed_field_leaves_its_variable_alone(screen: tk.Tk) -> None:
    variable = tk.StringVar(screen)
    for make in (entries.PasswordEntry, entries.IpEntry):
        make(screen, variable=variable).destroy()
    variable.set("after")
    screen.update()
    assert variable.trace_info() == []
