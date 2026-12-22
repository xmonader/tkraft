"""The form field widgets: groups, pickers, labelled entry, number entry and shortcut recording."""

from __future__ import annotations

import re
import tkinter as tk
from decimal import Decimal

import pytest

from tkraft import bind as tkrad_bind
from tkraft import fields as tkrad_fields
from tkraft import theme as tkrad_theme
from tkraft import validate as tkrad_validate
from tkraft import value as tkrad_value
from tkraft.fields import (
    CheckGroup,
    LabeledEntry,
    NumberEntry,
    PickerField,
    RadioGroup,
    ShortcutEntry,
    parse_filetypes,
    sequence_of,
    shortcut_from_event,
    shortcut_of,
)

KEY_BINDING = re.compile(r"^<(?:[A-Za-z0-9]+-)*[A-Za-z0-9_]+>$")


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


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("600x400+0+0")
    tk_root.update()
    return tk_root


# -- groups --------------------------------------------------------------------------------------------------


def test_a_radio_group_holds_one_item(screen: tk.Tk) -> None:
    group = RadioGroup(screen, items=["Small", "Medium", "Large"], value="Medium")
    group.pack()
    screen.update()
    assert group.value == "Medium" and group.items == ["Small", "Medium", "Large"]
    seen: list[str] = []
    group.on_change = seen.append
    group._buttons[2].invoke()
    assert group.value == "Large" and seen == ["Large"]
    group.value = "Small"
    assert seen == ["Large", "Small"]
    group.value = ""
    assert group.value == ""
    with pytest.raises(ValueError, match="not one of the items"):
        group.value = "Huge"


def test_a_check_group_holds_a_list_in_item_order(screen: tk.Tk) -> None:
    group = CheckGroup(screen, items=["a", "b", "c"], value=["c", "a"])
    group.pack()
    assert group.value == ["a", "c"]
    seen: list[list[str]] = []
    group.on_change = seen.append
    group._buttons[1].invoke()
    assert group.value == ["a", "b", "c"] and seen[-1] == ["a", "b", "c"]
    group.value = ["b"]
    assert group.value == ["b"]
    group.value = []
    assert group.value == []
    with pytest.raises(ValueError, match="Not items"):
        group.value = ["z"]


def test_changing_the_items_keeps_the_choice_that_still_exists(screen: tk.Tk) -> None:
    group = RadioGroup(screen, items=["a", "b"], value="b")
    group.items = ["b", "c"]
    assert group.value == "b" and [b.cget("text") for b in group._buttons] == ["b", "c"]
    group.items = ["x"]
    assert group.value == ""
    with pytest.raises(ValueError, match="different"):
        group.items = ["a", "a"]
    check = CheckGroup(screen, items=["a", "b"], value=["a"])
    check.items = ["a", "c"]
    assert check.value == ["a"]


def grid_cells(group) -> list[tuple[str, int, int]]:
    return [(b.cget("text"), int(b.grid_info()["row"]), int(b.grid_info()["column"])) for b in group._buttons]


def test_orientation_and_columns_place_the_buttons(screen: tk.Tk) -> None:
    items = ["1", "2", "3", "4", "5"]
    vertical = RadioGroup(screen, items=items, orientation="vertical", columns=2)
    assert grid_cells(vertical) == [("1", 0, 0), ("2", 1, 0), ("3", 2, 0), ("4", 0, 1), ("5", 1, 1)]
    horizontal = RadioGroup(screen, items=items, orientation="horizontal", columns=2)
    assert grid_cells(horizontal) == [("1", 0, 0), ("2", 0, 1), ("3", 1, 0), ("4", 1, 1), ("5", 2, 0)]
    one_row = CheckGroup(screen, items=items, orientation="horizontal", columns=5)
    assert {row for _, row, _ in grid_cells(one_row)} == {0}
    column = CheckGroup(screen, items=items)
    assert {col for _, _, col in grid_cells(column)} == {0}
    wide = RadioGroup(screen, items=["a", "b"], columns=9)
    assert grid_cells(wide) == [("a", 0, 0), ("b", 0, 1)]  # more columns than items is fine


def test_bad_group_settings_are_refused(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="orientation"):
        RadioGroup(screen, items=["a"], orientation="diagonal")
    with pytest.raises(ValueError, match="columns"):
        RadioGroup(screen, items=["a"], columns=0)
    with pytest.raises(TypeError, match="does not take"):
        RadioGroup(screen, items=["a"], bogus=1)


def test_a_group_can_be_disabled_and_empty(screen: tk.Tk) -> None:
    group = RadioGroup(screen, items=["a", "b"], value="a")
    group.set_enabled(False)
    assert all(str(b.cget("state")) == "disabled" for b in group._buttons) and not group.enabled
    group.set_enabled(True)
    assert group.enabled
    assert RadioGroup(screen, items=[]).value == "" and CheckGroup(screen).value == []


def test_groups_work_with_validation_and_binding(screen: tk.Tk) -> None:
    class Form(tk.Frame):
        def report_callback_exception(self, *args):  # type: ignore[override]
            raise args[1]

    form = Form(screen)
    form.pack()
    group = RadioGroup(form, items=["a", "b"])
    group.pack()
    validator = tkrad_validate.Validator(form)
    validator.add(group, required=True)
    assert validator.field(group).problem() == "This field is required."
    group.value = "b"
    assert validator.field(group).problem() == ""
    toppings = CheckGroup(form, items=["x", "y"])
    toppings.pack()
    binder = tkrad_bind.Binder(form)

    class Order:
        size = "a"
        extras = ["y"]

    order = Order()
    binder.add(group, "size")
    binder.add(toppings, "extras")
    binder.bind(order)
    assert group.value == "a" and toppings.value == ["y"]
    toppings.value = ["x", "y"]
    group.value = "b"
    assert order.extras == ["x", "y"] and order.size == "b"
    order.size = "a"
    binder.sync()
    assert group.value == "a"


# -- labelled entry -------------------------------------------------------------------------------------------


def test_labelled_entry_shows_prefix_and_suffix_but_the_value_is_only_the_text(screen: tk.Tk) -> None:
    field = LabeledEntry(screen, text="12", prefix="$", suffix="USD")
    field.pack()
    screen.update()
    assert field.value == "12" and field.prefix_label.cget("text") == "$" and field.suffix_label.cget("text") == "USD"
    assert field.prefix_label.winfo_ismapped() and field.suffix_label.winfo_ismapped()
    assert field.prefix_label.winfo_x() < field.entry.winfo_x() < field.suffix_label.winfo_x()
    bare = LabeledEntry(screen)
    bare.pack()
    screen.update()
    assert not bare.prefix_label.winfo_ismapped() and not bare.suffix_label.winfo_ismapped()


def test_the_clear_button_appears_with_text_and_empties_the_field(screen: tk.Tk) -> None:
    field = LabeledEntry(screen)
    field.pack()
    screen.update()
    assert not field.clear_button.winfo_ismapped()
    seen: list[str] = []
    field.on_change = seen.append
    field.entry.insert(0, "abc")
    screen.update()
    assert field.clear_button.winfo_ismapped() and seen[-1] == "abc"
    field.clear_button.event_generate("<Button-1>", x=2, y=2)
    screen.update()
    assert field.value == "" and not field.clear_button.winfo_ismapped() and seen[-1] == ""
    assert screen.focus_lastfor() is field.entry
    no_button = LabeledEntry(screen, text="x", clear_button=False)
    no_button.pack()
    screen.update()
    assert not no_button.clear_button.winfo_ismapped()


def test_labelled_entry_with_placeholder_mask_and_disabled_state(screen: tk.Tk) -> None:
    field = LabeledEntry(screen, placeholder="Phone", input_mask="(###) ###-####")
    field.pack()
    screen.update()
    assert field.entry._tkrad_placeholder.showing
    field.value = "5551234567"
    assert field.value == "(555) 123-4567"
    field.set_enabled(False)
    screen.update()
    assert not field.enabled and not field.clear_button.winfo_ismapped()
    assert field.entry.get() == "(555) 123-4567"


def test_labelled_entry_follows_dark_mode(screen: tk.Tk) -> None:
    theme = tkrad_theme.attach(screen, {})
    field = LabeledEntry(screen, prefix="@")
    field.pack()
    screen.update()
    assert str(field.prefix_label.cget("foreground")) == tkrad_theme.LIGHT["text_muted"]
    assert str(field.cget("background")) == tkrad_theme.LIGHT["surface"]
    theme.set_mode("dark")
    screen.update()
    screen.update()
    assert str(field.prefix_label.cget("foreground")) == tkrad_theme.DARK["text_muted"]
    assert str(field.cget("background")) == tkrad_theme.DARK["surface"]
    assert str(field.prefix_label.cget("background")) == tkrad_theme.DARK["surface"]
    theme.set_mode("light")


# -- number entry --------------------------------------------------------------------------------------------------


def test_number_entry_has_a_typed_value(screen: tk.Tk) -> None:
    field = NumberEntry(screen, mode="currency", value="1234.5", symbol="€")
    field.pack()
    assert field.get() == "€1,234.50" and field.value == Decimal("1234.50")
    whole = NumberEntry(screen, mode="integer", value=7, minimum="1", maximum="10")
    assert whole.value == 7 and isinstance(whole.value, int)
    empty = NumberEntry(screen)
    assert empty.value is None
    seen: list = []
    whole.on_change = seen.append
    whole.value = 9
    assert seen == [9] and whole.get() == "9"
    whole.set_enabled(False)
    assert not whole.enabled


def test_number_entry_range_feeds_validation(screen: tk.Tk) -> None:
    class Form(tk.Frame):
        def report_callback_exception(self, *args):  # type: ignore[override]
            raise args[1]

    form = Form(screen)
    form.pack()
    field = NumberEntry(form, mode="integer", minimum="1", maximum="10")
    field.pack()
    validator = tkrad_validate.Validator(form)
    validator.add(field, required=True)
    assert validator.field(field).problem() == "This field is required."
    field.value = 11
    assert validator.field(field).problem() == "Enter a value from 1 to 10."
    field.value = 5
    assert validator.field(field).problem() == ""


# -- pickers ----------------------------------------------------------------------------------------------------------


def test_filetypes_text_becomes_tk_filetypes() -> None:
    assert parse_filetypes("Python|*.py;Text|*.txt *.md") == [("Python", "*.py"), ("Text", "*.txt *.md")]
    assert parse_filetypes("") == [("All files", "*.*")]
    with pytest.raises(ValueError, match="needs a name and patterns"):
        parse_filetypes("oops")


def test_each_picker_mode_asks_its_own_dialog_and_takes_the_answer(screen: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict]] = []

    def fake(name: str, answer):
        def dialog(**options):
            calls.append((name, options))
            return answer
        return dialog

    monkeypatch.setattr(tkrad_fields.filedialog, "askopenfilename", fake("file", "/tmp/a.txt"))
    monkeypatch.setattr(tkrad_fields.filedialog, "asksaveasfilename", fake("save", "/tmp/out.png"))
    monkeypatch.setattr(tkrad_fields.filedialog, "askdirectory", fake("folder", "/tmp/dir"))
    monkeypatch.setattr(tkrad_fields.colorchooser, "askcolor", fake("color", ((255, 0, 0), "#ff0000")))
    monkeypatch.setattr(tkrad_fields, "ask_font", lambda widget, current, title: calls.append(("font", {"current": current})) or "Helvetica 12 bold")
    results = {}
    for mode in ("file", "save", "folder", "color", "font"):
        field = PickerField(screen, mode=mode, title=f"Pick {mode}", file_types="Text|*.txt")
        field.pack()
        seen: list[str] = []
        field.on_change = seen.append
        field.button.invoke()
        results[mode] = (field.value, seen)
    assert results == {
        "file": ("/tmp/a.txt", ["/tmp/a.txt"]), "save": ("/tmp/out.png", ["/tmp/out.png"]),
        "folder": ("/tmp/dir", ["/tmp/dir"]), "color": ("#ff0000", ["#ff0000"]),
        "font": ("Helvetica 12 bold", ["Helvetica 12 bold"]),
    }
    file_options = calls[0][1]
    assert file_options["filetypes"] == [("Text", "*.txt")] and file_options["title"] == "Pick file"


def test_cancelling_a_dialog_keeps_the_value(screen: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tkrad_fields.filedialog, "askopenfilename", lambda **options: "")
    field = PickerField(screen, mode="file", value="/keep/me.txt")
    assert field.choose() is None and field.value == "/keep/me.txt"
    monkeypatch.setattr(tkrad_fields.colorchooser, "askcolor", lambda **options: (None, None))
    color = PickerField(screen, mode="color", value="#00ff00")
    assert color.choose() is None and color.value == "#00ff00"


def test_the_dialog_starts_where_the_current_value_is(screen: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}
    monkeypatch.setattr(tkrad_fields.filedialog, "askopenfilename", lambda **options: seen.update(options) or "")
    PickerField(screen, mode="file", value="/home/u/doc.txt").choose()
    assert seen["initialdir"] == "/home/u" and seen["initialfile"] == "doc.txt"
    monkeypatch.setattr(tkrad_fields.colorchooser, "askcolor", lambda **options: seen.update(options) or (None, None))
    PickerField(screen, mode="color", value="#123456").choose()
    assert seen["color"] == "#123456"


def test_the_colour_swatch_shows_the_value_and_ignores_text_that_is_no_colour(screen: tk.Tk) -> None:
    field = PickerField(screen, mode="color", value="#336699")
    field.pack()
    screen.update()

    def pixel() -> tuple[int, ...]:
        picture = field._swatch_image
        return tuple(picture.get(picture.width() // 2, picture.height() // 2)[:3])

    assert field.swatch_colour == "#336699" and pixel() == (0x33, 0x66, 0x99)
    field.value = "not a colour"
    assert field.swatch_colour == "" and pixel() != (0x33, 0x66, 0x99)
    field.value = "red"
    assert field.swatch_colour == "red" and pixel() == (255, 0, 0)
    assert PickerField(screen, mode="file").swatch is None


def test_a_picker_value_can_be_typed_and_validated(screen: tk.Tk) -> None:
    class Form(tk.Frame):
        def report_callback_exception(self, *args):  # type: ignore[override]
            raise args[1]

    form = Form(screen)
    form.pack()
    field = PickerField(form, mode="folder", placeholder="Choose a folder")
    field.pack()
    screen.update()
    assert field.entry._tkrad_placeholder.showing and field.value == ""
    validator = tkrad_validate.Validator(form)
    validator.add(field, required=True)
    assert validator.field(field).problem() == "This field is required."
    field.entry.insert(0, "/tmp")
    assert field.value == "/tmp" and validator.field(field).problem() == ""
    field.set_enabled(False)
    assert not field.enabled and str(field.button.cget("state")) == "disabled"


def test_bad_picker_settings_are_refused(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="mode must be"):
        PickerField(screen, mode="printer")
    with pytest.raises(ValueError, match="needs a name"):
        PickerField(screen, file_types="bad")


def test_font_description_quotes_families_with_spaces() -> None:
    assert tkrad_fields.font_description("Helvetica", 12, "bold") == "Helvetica 12 bold"
    assert tkrad_fields.font_description("DejaVu Sans", 10) == "{DejaVu Sans} 10"


# -- shortcut recording -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "keysym", "expected"),
    [
        (0x4, "s", "Ctrl+S"), (0x4 | 0x1, "S", "Ctrl+Shift+S"), (0x4 | 0x8, "x", "Ctrl+Alt+X"),
        (0, "F5", "F5"), (0x1, "F5", "Shift+F5"), (0x4, "Return", "Ctrl+Enter"), (0, "Escape", "Esc"),
        (0x4, "comma", "Ctrl+,"), (0x4, "plus", "Ctrl++"), (0x4, "Prior", "Ctrl+PageUp"),
        (0, "s", None), (0x1, "s", None), (0, "Tab", None), (0x4, "Control_L", None), (0x1, "Shift_L", None),
        (0, "BackSpace", ""), (0, "Delete", ""),
    ],
)
def test_key_presses_become_shortcuts(state: int, keysym: str, expected) -> None:
    assert shortcut_from_event(state, keysym) == expected


def test_alt_is_a_different_bit_on_windows() -> None:
    assert shortcut_from_event(0x20000, "x", "win32") == "Alt+X"  # on Windows Alt is bit 0x20000 (not run on Windows)
    assert shortcut_from_event(0x8, "x", "win32") is None  # 0x8 is not Alt there
    assert shortcut_from_event(0x20000 | 0x4, "x", "win32") == "Ctrl+Alt+X"


def test_shortcut_text_and_tk_sequences_convert_both_ways() -> None:
    for text, sequence in [
        ("Ctrl+S", "<Control-s>"), ("Ctrl+Shift+S", "<Control-Shift-S>"), ("Ctrl+Alt+Delete", "<Control-Alt-Delete>"),
        ("F5", "<F5>"), ("Ctrl++", "<Control-plus>"), ("Esc", "<Escape>"), ("Ctrl+Enter", "<Control-Return>"),
    ]:
        assert sequence_of(text) == sequence and KEY_BINDING.match(sequence), text
        assert shortcut_of(sequence) == text
    assert sequence_of("") == ""
    for bad in ("Ctrl+", "Hyper+S", "Ctrl+Ctrl+S", "+"):
        if bad == "+":
            assert sequence_of(bad) == "<plus>"
            continue
        with pytest.raises(ValueError):
            sequence_of(bad)
    with pytest.raises(ValueError, match="key sequence"):
        shortcut_of("Control-s")


def test_pressing_keys_records_the_shortcut_and_it_binds(screen: tk.Tk) -> None:
    field = ShortcutEntry(screen)
    field.pack()
    other = tk.Entry(screen)
    other.pack()
    field.focus_force()
    screen.update()
    field.event_generate("<KeyPress>", keysym="s", state=0x4 | 0x1)
    screen.update()
    assert field.value == "Ctrl+Shift+S" and field.sequence == "<Control-Shift-S>"
    hits: list[str] = []
    other.bind(field.sequence, lambda _event: hits.append("hit"))
    other.focus_force()
    screen.update()
    other.event_generate("<Control-Shift-S>")
    assert hits == ["hit"]
    field.focus_force()
    field.event_generate("<KeyPress>", keysym="Control_L", state=0)
    screen.update()
    assert field.value == "Ctrl+Shift+S"  # a modifier alone changes nothing
    field.event_generate("<KeyPress>", keysym="BackSpace", state=0)
    screen.update()
    assert field.value == "" and field.sequence == ""


def test_plain_letters_do_not_type_into_the_shortcut_field(screen: tk.Tk) -> None:
    field = ShortcutEntry(screen, value="Ctrl+K")
    field.pack()
    field.focus_force()
    screen.update()
    field.event_generate("<KeyPress>", keysym="a", state=0)
    screen.update()
    assert field.value == "Ctrl+K" and field.get() == "Ctrl+K"


def test_a_shortcut_value_is_checked_and_accepts_a_tk_sequence(screen: tk.Tk) -> None:
    field = ShortcutEntry(screen)
    field.value = "<Control-Shift-S>"
    assert field.value == "Ctrl+Shift+S"
    seen: list[str] = []
    field.on_change = seen.append
    field.value = "F2"
    assert seen == ["F2"]
    with pytest.raises(ValueError):
        field.value = "Hyper+S"
    field.set_enabled(False)
    assert not field.enabled and str(field.cget("state")) == "disabled"


def test_every_field_answers_to_tkrad_value(screen: tk.Tk) -> None:
    widgets = [
        RadioGroup(screen, items=["a"], value="a"), CheckGroup(screen, items=["a"], value=["a"]),
        LabeledEntry(screen, text="t"), NumberEntry(screen, value="3", mode="integer"),
        PickerField(screen, value="/x"), ShortcutEntry(screen, value="F1"),
    ]
    assert [tkrad_value.read(w) for w in widgets] == ["a", ["a"], "t", 3, "/x", "F1"]
    hits: list[int] = []
    for index, widget in enumerate(widgets):
        tkrad_value.watch(widget, lambda index=index: hits.append(index))
    tkrad_value.write(widgets[0], "")
    tkrad_value.write(widgets[2], "u")
    tkrad_value.write(widgets[3], 4)
    assert hits == [0, 2, 3]
    for widget in widgets:
        tkrad_value.set_enabled(widget, False)
        assert not tkrad_value.is_enabled(widget)


def test_the_buttons_keep_their_size_when_the_field_is_narrow(screen: tk.Tk) -> None:
    picker = PickerField(screen, mode="color", value="#336699")
    picker.place(x=10, y=10, width=120, height=28)
    labelled = LabeledEntry(screen, text="some long text", suffix="USD")
    labelled.place(x=10, y=60, width=120, height=28)
    screen.update()
    assert picker.button.winfo_width() >= picker.button.winfo_reqwidth()
    assert labelled.suffix_label.winfo_width() >= labelled.suffix_label.winfo_reqwidth()
    assert labelled.clear_button.winfo_ismapped()
    assert labelled.clear_button.winfo_width() >= labelled.clear_button.winfo_reqwidth()
