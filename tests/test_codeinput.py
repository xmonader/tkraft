"""CodeInput: typing, Backspace, paste, the complete event, masking, the mouse and bad values."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from tkraft import theme
from tkraft.codeinput import CodeInput


def show(root: tk.Tk, **options: Any) -> CodeInput:
    root.deiconify()
    code = CodeInput(root, **options)
    code.pack(padx=10, pady=10)
    root.update()
    code.focus_force()
    root.update()
    return code


def press(code: CodeInput, *keys: str) -> None:
    for key in keys:
        code.event_generate(f"<KeyPress-{key}>")
    code.update()


def heard(code: CodeInput) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    code.on_change = lambda value: found.append(("change", value))
    code.on_complete = lambda value: found.append(("complete", value))
    return found


def texts(code: CodeInput, tag: str) -> list[str]:
    code.update()
    return [code.itemcget(item, "text") for item in code.find_withtag(tag)]


def test_typing_fills_the_boxes_and_tells_when_complete(tk_root: tk.Tk) -> None:
    code = show(tk_root, length=4)
    log = heard(code)
    press(code, "1", "2", "a", "3")
    assert code.value == "123" and not code.complete and texts(code, "char") == ["1", "2", "3"]
    press(code, "4")
    assert code.value == "1234" and code.complete and log[-2:] == [("change", "1234"), ("complete", "1234")]
    press(code, "9")  # the cursor stays on the last box and types over it
    assert code.value == "1239" and log[-1] == ("complete", "1239")


def test_backspace_goes_back(tk_root: tk.Tk) -> None:
    code = show(tk_root, length=4, value="1234")
    press(code, "BackSpace")
    assert code.value == "123"
    press(code, "BackSpace")
    assert code.value == "12"
    press(code, "BackSpace", "BackSpace", "BackSpace")
    assert code.value == ""
    press(code, "7")
    assert code.value == "7"


def test_arrows_move_and_typing_replaces_delete_removes(tk_root: tk.Tk) -> None:
    code = show(tk_root, length=4, value="1234")
    press(code, "Home", "9")
    assert code.value == "9234"
    press(code, "Delete")
    assert code.value == "934"
    press(code, "Home", "Right", "BackSpace")  # in the middle: the one before goes, the rest move up
    assert code.value == "34"
    press(code, "Right", "5")
    assert code.value == "35"


def test_click_picks_a_box_but_not_past_what_is_typed(tk_root: tk.Tk) -> None:
    code = show(tk_root, length=6, value="123")
    for index, typed, expected in ((1, "8", "183"), (5, "4", "1834")):
        left, top, right, bottom = code.box_of(index)
        code.event_generate("<Button-1>", x=(left + right) // 2, y=(top + bottom) // 2)
        press(code, typed)
        assert code.value == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("493021", "493021"), (" 493 021\n", "493021"), ("493-021", "493021"), ("Your code is 493021. It ends in 10 minutes", "493021"),
])
def test_paste_fills_every_box(tk_root: tk.Tk, text: str, expected: str) -> None:
    code = show(tk_root, value="11")
    log = heard(code)
    code.clipboard_clear()
    code.clipboard_append(text)
    code.event_generate("<<Paste>>")
    code.update()
    assert code.value == expected and log == [("change", expected), ("complete", expected)]


@pytest.mark.parametrize("text", ["", "abc", "1234567", "111111 or 222222", "9" * 10_000, "\u0661\u0662\u0663\u0664\u0665\u0666"])
def test_paste_that_holds_no_code_changes_nothing(tk_root: tk.Tk, text: str) -> None:
    code = show(tk_root, value="11")
    assert not code.paste(text) and code.value == "11"


def test_a_short_paste_goes_in_at_the_cursor(tk_root: tk.Tk) -> None:
    code = show(tk_root, value="12")
    assert code.paste("345") and code.value == "12345"


def test_letters(tk_root: tk.Tk) -> None:
    code = show(tk_root, letters=True)
    press(code, "A", "b", "1", "minus")
    assert code.value == "Ab1"
    assert code.paste("Your code: X7K9QZ today") and code.value == "X7K9QZ"


def test_mask_shows_dots_and_cannot_be_copied(tk_root: tk.Tk) -> None:
    code = show(tk_root, value="123", mask=True)
    assert texts(code, "char") == [] and len(code.find_withtag("dot")) == 3
    code.clipboard_clear()
    code.clipboard_append("old")
    code.event_generate("<<Copy>>")
    assert code.clipboard_get() == "old"
    code.mask = False
    assert texts(code, "char") == ["1", "2", "3"]
    code.event_generate("<<Copy>>")
    assert code.clipboard_get() == "123"


def test_setting_the_value_does_not_say_complete(tk_root: tk.Tk) -> None:
    code = show(tk_root)
    log = heard(code)
    code.value = "123456"
    code.clear()
    code.value = None
    assert log == [("change", "123456"), ("change", "")]


@pytest.mark.parametrize("value", ["1234567", "12a", 12, "1 2"])
def test_bad_values(tk_root: tk.Tk, value: Any) -> None:
    code = show(tk_root)
    with pytest.raises(ValueError, match="value"):
        code.value = value


@pytest.mark.parametrize("length", [0, 13, 2.5, True])
def test_bad_length(tk_root: tk.Tk, length: Any) -> None:
    with pytest.raises(ValueError, match="length"):
        CodeInput(tk_root, length=length)


def test_disabled_ignores_everything_and_has_no_focus(tk_root: tk.Tk) -> None:
    code = show(tk_root, value="12", state="disabled")
    press(code, "3", "BackSpace")
    assert not code.paste("123456") and code.value == "12" and str(code.tk.call(code._w, "cget", "-takefocus")) == "0"
    code.configure(state="normal")
    code.focus_force()
    press(code, "3")
    assert code.value == "123"


def test_a_narrow_widget_shrinks_the_boxes(tk_root: tk.Tk) -> None:
    code = CodeInput(tk_root, length=8, width=160)
    code.pack()
    tk_root.update()
    assert code.box_of(7)[2] <= 160


@pytest.mark.parametrize("style", ["modern", "win95", "beos"])
def test_focus_line_on_the_current_box_and_clean_destroy(tk_root: tk.Tk, style: str, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda *args: errors.append(args))
    look = theme.attach(tk_root, {"style": style})
    code = show(tk_root, value="12")
    assert len(code.find_withtag("current")) == 1
    look.set_mode("dark")
    look.set_contrast("high")
    tk_root.update()
    code.destroy()
    tk_root.update()
    assert errors == []
