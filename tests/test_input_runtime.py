"""Placeholder, input masks, number fields, and the shared edit behaviour on real Tk widgets."""

from __future__ import annotations

import tkinter as tk
from decimal import Decimal
from tkinter import ttk

import pytest

from tkraft import input as tkrad_input
from tkraft import theme as tkrad_theme
from tkraft.input import Mask, attach_mask, attach_number, attach_placeholder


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


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("500x400+0+0")
    tk_root.update()
    return tk_root


def make_entry(root: tk.Tk, text: str = "") -> tk.Entry:
    var = tk.StringVar(root, value=text)
    widget = tk.Entry(root, textvariable=var)
    widget._var = var
    widget.pack(padx=10, pady=10)
    root.update()
    return widget


def press(root: tk.Tk, widget: tk.Misc, *keys: str) -> None:
    widget.focus_force()
    root.update()
    for key in keys:
        widget.event_generate("<KeyPress>", keysym=key)
        root.update()


def type_text(root: tk.Tk, widget: tk.Misc, text: str) -> None:
    names = {"(": "parenleft", ")": "parenright", "-": "minus", " ": "space", ".": "period", ",": "comma", "$": "dollar"}
    press(root, widget, *[names.get(c, c) for c in text])


# -- placeholder --------------------------------------------------------------------------------------


def test_the_hint_shows_on_an_empty_unfocused_entry_and_is_never_the_value(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    hint = attach_placeholder(entry, "Your name")
    screen.update()
    assert hint.showing and hint.label.cget("text") == "Your name"
    assert entry.get() == "" and entry._var.get() == ""


def test_the_hint_goes_on_focus_and_on_typing_and_returns_when_emptied(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    other = make_entry(screen)
    hint = attach_placeholder(entry, "Your name")
    entry.focus_force()
    screen.update()
    assert not hint.showing  # vanishes on focus
    type_text(screen, entry, "ab")
    other.focus_force()
    screen.update()
    assert not hint.showing and entry.get() == "ab"
    entry.delete(0, "end")
    screen.update()
    assert hint.showing


def test_setting_the_variable_hides_and_shows_the_hint(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    hint = attach_placeholder(entry, "hint")
    entry._var.set("filled")
    screen.update()
    assert not hint.showing
    entry._var.set("")
    screen.update()
    assert hint.showing


def test_clicking_the_hint_focuses_the_entry(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    other = make_entry(screen)
    hint = attach_placeholder(entry, "hint")
    other.focus_force()
    screen.update()
    hint.label.event_generate("<Button-1>", x=3, y=3)
    screen.update()
    assert screen.focus_get() is entry


def test_the_hint_follows_the_theme_and_dark_mode(screen: tk.Tk) -> None:
    theme = tkrad_theme.attach(screen, {})
    entry = make_entry(screen)
    theme.bind(entry, background="surface", foreground="text")
    hint = attach_placeholder(entry, "hint")
    assert str(hint.label.cget("foreground")) == tkrad_theme.LIGHT["text_muted"]
    assert str(hint.label.cget("background")) == tkrad_theme.LIGHT["surface"]
    theme.set_mode("dark")
    screen.update()
    assert str(hint.label.cget("foreground")) == tkrad_theme.DARK["text_muted"]
    assert str(hint.label.cget("background")) == tkrad_theme.DARK["surface"]
    theme.set_mode("light")


def test_changing_the_text_of_the_hint_and_destroying_the_entry(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    hint = attach_placeholder(entry, "one")
    assert attach_placeholder(entry, "two") is hint and hint.label.cget("text") == "two"
    label = hint.label
    entry.destroy()
    screen.update()
    assert not label.winfo_exists()


# -- masks --------------------------------------------------------------------------------------------


def test_mask_rendering_parsing_and_fit() -> None:
    mask = Mask("(###) ###-####")
    assert mask.render("") == "" and mask.render("5") == "(5" and mask.render("555") == "(555"
    assert mask.render("5551") == "(555) 1" and mask.render("5551234567") == "(555) 123-4567"
    assert mask.parse("(555) 123-4567") == "5551234567"
    assert mask.parse("+1 555 abc 123") == "1555123"  # letters dropped, digits kept in order
    assert mask.fits("555") and not mask.fits("55a") and not mask.fits("55512345678")
    assert mask.complete("5551234567") and not mask.complete("555")
    assert Mask("AA-##").render("ab12") == "ab-12" and Mask("**").fits("a1")
    assert Mask(r"\#\# ##").render("12") == "## 12"


def test_a_mask_needs_a_slot_and_cannot_end_in_a_backslash() -> None:
    with pytest.raises(ValueError, match="no place to type"):
        Mask("---")
    with pytest.raises(ValueError, match="backslash"):
        Mask("##\\")


def test_typing_digits_builds_the_phone_number_and_keeps_the_caret_at_the_end(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    attach_mask(entry, "(###) ###-####")
    type_text(screen, entry, "5551234567")
    assert entry.get() == "(555) 123-4567" and entry._var.get() == "(555) 123-4567"
    assert entry.index("insert") == len("(555) 123-4567")


def test_letters_and_extra_digits_are_refused(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    attach_mask(entry, "##/##/####")
    type_text(screen, entry, "1a2b3")
    assert entry.get() == "12/3"
    type_text(screen, entry, "45678999")
    assert entry.get() == "12/34/5678"


def test_typing_in_the_middle_shifts_the_rest_and_puts_the_caret_after_the_new_character(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    attach_mask(entry, "(###) ###-####")
    type_text(screen, entry, "12345")  # (123) 45
    entry.icursor(2)  # after "(1": one typed character is before the caret
    entry.focus_force()
    screen.update()
    entry.event_generate("<KeyPress>", keysym="9")
    screen.update()
    assert entry.get() == "(192) 345"  # 1, the new 9, then 2345 moved along
    assert entry.index("insert") == 3  # right after the 9


def test_backspace_removes_the_character_before_the_caret_not_a_literal(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    attach_mask(entry, "(###) ###-####")
    type_text(screen, entry, "5551")  # (555) 1
    entry.icursor("end")
    press(screen, entry, "BackSpace")
    assert entry.get() == "(555" and entry.index("insert") == 4
    press(screen, entry, "BackSpace")
    assert entry.get() == "(55" and entry.index("insert") == 3
    entry.icursor(0)
    press(screen, entry, "BackSpace")
    assert entry.get() == "(55"  # nothing before the caret


def test_delete_removes_the_character_at_the_caret_and_selection_is_replaced(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    attach_mask(entry, "(###) ###-####")
    type_text(screen, entry, "5551234567")
    entry.icursor(1)
    press(screen, entry, "Delete")
    assert entry.get() == "(551) 234-567"
    entry.selection_range(1, 4)  # "551"
    press(screen, entry, "9")
    assert entry.get() == "(923) 456-7"
    assert entry.index("insert") == 2


def test_paste_keeps_only_what_fits_and_replaces_the_selection(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    attach_mask(entry, "(###) ###-####")
    screen.clipboard_clear()
    screen.clipboard_append("555-987-6543 ext 2")
    entry.focus_force()
    screen.update()
    entry.event_generate("<<Paste>>")
    screen.update()
    assert entry.get() == "(555) 987-6543"
    screen.clipboard_clear()
    screen.clipboard_append("no digits")
    entry.event_generate("<<Paste>>")
    screen.update()
    assert entry.get() == "(555) 987-6543"  # refused, unchanged


def test_cut_and_clear_through_the_mask(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    attach_mask(entry, "###-####")
    type_text(screen, entry, "1234567")
    entry.selection_range(0, 3)
    entry.event_generate("<<Cut>>")
    screen.update()
    assert entry.get() == "456-7" and screen.clipboard_get() == "123"


def test_setting_the_variable_to_unformatted_text_formats_it_and_an_incomplete_value_is_flagged(screen: tk.Tk) -> None:
    entry = make_entry(screen)
    attach_mask(entry, "(###) ###-####")
    entry._var.set("5551234567")
    screen.update()
    assert entry.get() == "(555) 123-4567" and not entry.tkrad_incomplete()
    entry._var.set("555")
    screen.update()
    assert entry.get() == "(555" and entry.tkrad_incomplete()
    entry._var.set("")
    assert not entry.tkrad_incomplete()


def test_a_readonly_masked_entry_ignores_typing(screen: tk.Tk) -> None:
    entry = make_entry(screen, "")
    attach_mask(entry, "###")
    entry.configure(state="readonly")
    type_text(screen, entry, "12")
    assert entry.get() == ""


# -- numbers ------------------------------------------------------------------------------------------


def number_entry(screen: tk.Tk, **options) -> tk.Entry:
    entry = make_entry(screen)
    attach_number(entry, **options)
    return entry


def test_only_number_characters_can_be_typed(screen: tk.Tk) -> None:
    entry = number_entry(screen, mode="decimal")
    type_text(screen, entry, "1a2.5x")
    assert entry.get() == "12.5"
    type_text(screen, entry, "-")  # a minus only at the start
    assert entry.get() == "12.5"
    entry.delete(0, "end")
    type_text(screen, entry, "-4")
    assert entry.get() == "-4"


def test_typing_never_moves_the_caret(screen: tk.Tk) -> None:
    entry = number_entry(screen, mode="decimal")
    type_text(screen, entry, "1234")
    entry.icursor(2)
    press(screen, entry, "9")
    assert entry.get() == "12934" and entry.index("insert") == 3


def test_leaving_the_field_fixes_the_decimals_and_entering_selects_the_plain_number(screen: tk.Tk) -> None:
    entry = number_entry(screen, mode="decimal", decimals=2)
    other = make_entry(screen)
    type_text(screen, entry, "12.5")
    other.focus_force()
    screen.update()
    assert entry.get() == "12.50"
    entry.focus_force()
    screen.update()
    assert entry.get() == "12.50" and entry.selection_present()


def test_a_currency_field_shows_the_symbol_and_grouping_but_edits_the_plain_number(screen: tk.Tk) -> None:
    entry = number_entry(screen, mode="currency", symbol="$")
    other = make_entry(screen)
    type_text(screen, entry, "1234.5")
    other.focus_force()
    screen.update()
    assert entry.get() == "$1,234.50"
    assert entry._tkrad_number.value == Decimal("1234.50")
    entry.focus_force()
    screen.update()
    assert entry.get() == "1234.50"
    entry.delete(0, "end")
    type_text(screen, entry, "-5")
    other.focus_force()
    screen.update()
    assert entry.get() == "-$5.00"


def test_an_integer_field_has_an_int_value_and_rounds_nothing_silently(screen: tk.Tk) -> None:
    entry = number_entry(screen, mode="integer")
    type_text(screen, entry, "42")
    assert entry._tkrad_number.value == 42 and isinstance(entry._tkrad_number.value, int)
    entry.delete(0, "end")
    type_text(screen, entry, "1.234")  # a group mark in a whole-number field
    assert entry._tkrad_number.value == 1234


def test_the_range_is_reported_as_a_problem_and_empty_is_fine(screen: tk.Tk) -> None:
    entry = number_entry(screen, mode="integer", minimum=Decimal(1), maximum=Decimal(10))
    behaviour = entry._tkrad_number
    assert behaviour.problem() == ""  # empty
    type_text(screen, entry, "11")
    assert behaviour.problem() == "Enter a value from 1 to 10."
    entry.delete(0, "end")
    type_text(screen, entry, "5")
    assert behaviour.problem() == ""
    entry.delete(0, "end")
    type_text(screen, entry, "-")
    assert behaviour.problem() == "Enter a number."


def test_paste_is_cleaned_and_text_that_is_not_a_number_is_refused(screen: tk.Tk) -> None:
    entry = number_entry(screen, mode="currency", symbol="$")
    screen.clipboard_clear()
    screen.clipboard_append("$1,234.50")
    entry.focus_force()
    screen.update()
    entry.event_generate("<<Paste>>")
    screen.update()
    assert entry.get() == "1234.50"
    screen.clipboard_clear()
    screen.clipboard_append("twelve")
    entry.event_generate("<<Paste>>")
    screen.update()
    assert entry.get() == "1234.50"


def test_set_accepts_numbers_and_text_and_none(screen: tk.Tk) -> None:
    entry = number_entry(screen, mode="decimal", decimals=3)
    behaviour = entry._tkrad_number
    behaviour.set(2)
    assert entry.get() == "2.000"
    behaviour.set("1,5")
    assert behaviour.value == Decimal("1.500")
    behaviour.set(None)
    assert entry.get() == "" and behaviour.value is None
    with pytest.raises(ValueError):
        behaviour.set(True)
    with pytest.raises(ValueError):
        behaviour.set("abc")


def test_bad_number_settings_are_refused(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="one of"):
        attach_number(make_entry(screen), mode="hex")
    with pytest.raises(ValueError, match="minimum is larger"):
        attach_number(make_entry(screen), minimum=Decimal(5), maximum=Decimal(1))
    with pytest.raises(ValueError, match="decimals"):
        attach_number(make_entry(screen), decimals=20)


# -- select all, the menu and the wheel ----------------------------------------------------------------


def test_ctrl_a_selects_everything_in_each_kind_of_field(screen: tk.Tk) -> None:
    tkrad_input.install(screen)
    entry = make_entry(screen, "hello world")
    spin = tk.Spinbox(screen)
    spin.pack()
    combo = ttk.Combobox(screen, values=["alpha", "beta"])
    combo.pack()
    combo.set("alpha")
    text = tk.Text(screen, height=3)
    text.pack()
    text.insert("1.0", "one\ntwo")
    screen.update()
    for widget in (entry, spin, combo, text):
        widget.focus_force()
        screen.update()
        widget.event_generate("<Control-a>")
        screen.update()
    entry.focus_force()
    entry.event_generate("<Control-a>")
    assert entry.selection_get() == "hello world"
    text.focus_force()
    text.event_generate("<Control-a>")
    assert text.get("sel.first", "sel.last") == "one\ntwo"
    combo.focus_force()
    combo.event_generate("<Control-a>")
    assert combo.selection_present()
    assert entry.index("insert") == 11  # the caret did not jump to the line start (the Tk default on X11)


def test_the_menu_offers_cut_copy_paste_select_all_and_undo_only_where_it_exists(screen: tk.Tk) -> None:
    tkrad_input.install(screen)
    entry = make_entry(screen, "abc")
    entry.focus_force()
    screen.update()
    menu = tkrad_input.edit_menu(entry)
    labels = [menu.entrycget(i, "label") for i in range(menu.index("end") + 1) if menu.type(i) == "command"]
    assert labels == ["Cut", "Copy", "Paste", "Select all"]
    assert menu.entrycget(0, "state") == "disabled" and menu.entrycget(1, "state") == "disabled"  # nothing selected
    entry.selection_range(0, 2)
    menu = tkrad_input.edit_menu(entry)
    assert menu.entrycget(0, "state") == "normal" and menu.entrycget(1, "state") == "normal"
    text = tk.Text(screen, undo=True)
    text.pack()
    labels = []
    menu = tkrad_input.edit_menu(text)
    labels = [menu.entrycget(i, "label") for i in range(menu.index("end") + 1) if menu.type(i) == "command"]
    assert labels == ["Undo", "Cut", "Copy", "Paste", "Select all"]
    plain = tk.Text(screen)
    plain.pack()
    menu = tkrad_input.edit_menu(plain)
    assert "Undo" not in [menu.entrycget(i, "label") for i in range(menu.index("end") + 1) if menu.type(i) == "command"]


def test_menu_commands_edit_the_field_and_a_readonly_field_cannot_be_cut_or_pasted(screen: tk.Tk) -> None:
    tkrad_input.install(screen)
    entry = make_entry(screen, "hello")
    entry.focus_force()
    entry.selection_range(0, 5)
    menu = tkrad_input.edit_menu(entry)
    menu.invoke(0)  # Cut
    screen.update()
    assert entry.get() == "" and screen.clipboard_get() == "hello"
    menu = tkrad_input.edit_menu(entry)
    menu.invoke(2)  # Paste
    screen.update()
    assert entry.get() == "hello"
    entry.configure(state="readonly")
    entry.selection_range(0, 5)
    menu = tkrad_input.edit_menu(entry)
    assert (menu.entrycget(0, "state"), menu.entrycget(1, "state"), menu.entrycget(2, "state")) == ("disabled", "normal", "disabled")


def test_undo_in_the_menu_undoes_text_typing(screen: tk.Tk) -> None:
    text = tk.Text(screen, undo=True)
    text.pack()
    text.insert("end", "typed")
    text.edit_separator()
    menu = tkrad_input.edit_menu(text)
    menu.invoke(0)
    assert text.get("1.0", "end-1c") == ""


def test_right_click_opens_the_menu_for_the_field_under_the_pointer(screen: tk.Tk) -> None:
    tkrad_input.install(screen)
    entry = make_entry(screen, "hello")
    posted: list[tuple[int, int]] = []
    original = tk.Menu.tk_popup
    tk.Menu.tk_popup = lambda self, x, y, entry=0: posted.append((x, y))  # type: ignore[method-assign]
    try:
        entry.event_generate("<Button-3>", x=4, y=4)
        screen.update()
    finally:
        tk.Menu.tk_popup = original  # type: ignore[method-assign]
    assert len(posted) == 1 and screen.focus_lastfor() is entry


def test_the_wheel_scrolls_a_text_by_a_fixed_step_on_x11_buttons(screen: tk.Tk) -> None:
    tkrad_input.install(screen)
    text = tk.Text(screen, height=5, width=20)
    text.pack()
    text.insert("1.0", "\n".join(str(n) for n in range(100)))
    screen.update()
    text.event_generate("<Button-5>")
    screen.update()
    assert text.index("@0,0").startswith("4.")  # three lines per notch
    text.event_generate("<Button-4>")
    screen.update()
    assert text.index("@0,0").startswith("1.")


def test_the_wheel_changes_a_spinbox_or_combobox_only_when_it_has_the_focus(screen: tk.Tk) -> None:
    tkrad_input.install(screen)
    spin = tk.Spinbox(screen, from_=0, to=10)
    spin.pack()
    combo = ttk.Combobox(screen, values=["a", "b", "c"], state="readonly")
    combo.pack()
    combo.current(0)
    other = make_entry(screen)
    other.focus_force()
    screen.update()
    spin.event_generate("<Button-5>")
    combo.event_generate("<Button-5>")
    screen.update()
    assert spin.get() == "0" and combo.get() == "a"  # not focused: the wheel leaves the value alone
    spin.focus_force()
    screen.update()
    spin.event_generate("<Button-4>")
    screen.update()
    assert spin.get() == "1"
    combo.focus_force()
    screen.update()
    combo.event_generate("<Button-5>")
    screen.update()
    assert combo.get() == "b"


def test_an_unfocused_field_lets_the_wheel_reach_the_scroll_area_around_it(screen: tk.Tk) -> None:
    from tkraft import scroll as tkrad_scroll

    tkrad_input.install(screen)
    frame = tkrad_scroll.ScrollFrame(screen, width=200, height=80)
    frame.pack()
    for _number in range(10):
        ttk.Combobox(frame.body, values=["a", "b"], state="readonly").pack(pady=8)
    tkrad_scroll.install(frame)
    screen.update()
    combo = frame.body.winfo_children()[0]
    combo.current(0)
    before = frame.canvas.yview()[0]
    combo.event_generate("<Button-5>")
    screen.update()
    assert combo.get() == "a" and frame.canvas.yview()[0] > before


def test_wheel_units_for_each_system() -> None:
    class Event:
        def __init__(self, num: int = 0, delta: int = 0) -> None:
            self.num, self.delta = num, delta

    assert tkrad_input.wheel_units(Event(num=4), "x11") == -1 and tkrad_input.wheel_units(Event(num=5), "x11") == 1
    assert tkrad_input.wheel_units(Event(delta=120), "win32") == -1 and tkrad_input.wheel_units(Event(delta=-240), "win32") == 2
    assert tkrad_input.wheel_units(Event(delta=3), "aqua") == -3 and tkrad_input.wheel_units(Event(), "x11") == 0


def test_install_is_once_per_application(screen: tk.Tk) -> None:
    tkrad_input.install(screen)
    first = screen.bind_class("Entry", "<Control-a>")
    tkrad_input.install(screen)
    assert screen.bind_class("Entry", "<Control-a>") == first
