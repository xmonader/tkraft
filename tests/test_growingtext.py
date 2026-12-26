"""GrowingText: its height follows the text, typing and binding report changes, and Enter can submit."""

from __future__ import annotations

import time
import tkinter as tk
from typing import Any

import pytest

from test_controls_buttons import key, settle
from tkraft import records, theme
from tkraft.growingtext import GrowingText
from tkraft.table import MemoryTable


def show(root: tk.Tk, field: GrowingText, width: int = 300) -> GrowingText:
    root.deiconify()
    root.geometry("500x400+0+0")
    field.place(x=10, y=10, width=width)
    root.update()
    return field


def typed(field: GrowingText, text: str) -> None:
    field.text.focus_force()
    field.update()
    field.text.insert("insert", text)
    field.update()


def lines(field: GrowingText) -> int:
    field.update()
    return int(field.text.cget("height"))


def test_it_grows_with_the_lines_up_to_the_maximum_then_scrolls(tk_root: tk.Tk) -> None:
    field = show(tk_root, GrowingText(tk_root, min_lines=2, max_lines=4))
    assert lines(field) == 2 and not field.bar.winfo_ismapped()
    low = field.winfo_height()
    typed(field, "one\ntwo\nthree")
    assert lines(field) == 3 and field.winfo_height() > low
    assert field.text.yview() == (0.0, 1.0)  # nothing scrolled away while it still grew
    typed(field, "\nfour\nfive\nsix")
    assert lines(field) == 4 and field.bar.winfo_ismapped()
    assert field.text.bbox("insert") is not None  # the cursor line is in view
    field.value = ""
    assert lines(field) == 2 and not field.bar.winfo_ismapped()


def test_wrapped_lines_count_and_a_new_width_counts_again_without_a_loop(tk_root: tk.Tk) -> None:
    field = show(tk_root, GrowingText(tk_root, max_lines=20), width=600)
    field.value = "a sentence with several words in it " * 3
    wide = lines(field)
    field.place_configure(width=160)
    tk_root.update()
    narrow = lines(field)
    assert narrow > wide
    sizes: list[int] = []
    field.text.bind("<Configure>", lambda event: sizes.append(event.height), add="+")
    for _ in range(20):
        tk_root.update()
    assert sizes == []
    field.place_configure(width=600)
    tk_root.update()
    assert lines(field) == wide


def test_text_set_before_it_is_shown_is_measured_at_the_width_it_gets(tk_root: tk.Tk) -> None:
    field = GrowingText(tk_root, "short words " * 4)
    show(tk_root, field, width=480)
    assert lines(field) == 1


def test_value_on_change_and_clear(tk_root: tk.Tk) -> None:
    field = show(tk_root, GrowingText(tk_root, "start"))
    seen: list[str] = []
    field.on_change = seen.append
    assert field.value == field.get() == "start" and seen == []
    typed(field, "!")
    field.value = "other"
    field.value = "other"
    field.clear()
    assert seen == ["start!", "other", ""]
    field.value = None
    assert field.value == ""


def test_undo_takes_back_typing_but_not_a_value_set_by_the_program(tk_root: tk.Tk) -> None:
    field = show(tk_root, GrowingText(tk_root))
    seen: list[str] = []
    field.value = "record"
    typed(field, " typed")
    field.on_change = seen.append
    field.text.event_generate("<<Undo>>")
    field.update()
    assert field.value == "record" and seen == ["record"]
    field.text.event_generate("<<Undo>>")
    field.update()
    assert field.value == "record"


def test_the_maximum_length_limits_what_is_typed_and_pasted_but_not_what_the_program_sets(tk_root: tk.Tk) -> None:
    field = show(tk_root, GrowingText(tk_root, max_length=8))
    typed(field, "abcde")
    tk_root.clipboard_clear()
    tk_root.clipboard_append("FGHIJKL")
    field.text.event_generate("<<Paste>>")
    field.update()
    assert field.value == "abcdeFGH"
    field.text.event_generate("<Key-x>")
    field.update()
    assert field.value == "abcdeFGH"
    field.text.replace("1.0", "1.2", "123456")  # two go, so two fit
    assert field.value == "12cdeFGH"
    field.value = "a longer text from the database"
    assert field.value == "a longer text from the database"
    typed(field, "more")
    assert field.value == "a longer text from the database"
    field.configure(max_length=0)
    field.value = ""
    typed(field, "x" * 20)
    assert len(field.value) == 20


def test_enter_submits_and_shift_enter_makes_a_line(tk_root: tk.Tk) -> None:
    field = show(tk_root, GrowingText(tk_root, submit_on_enter=True, max_lines=5))
    sent: list[str] = []
    field.on_submit = sent.append
    typed(field, "hello")
    key(field.text, "Shift-Return")
    typed(field, "there")
    key(field.text, "Return")
    key(field.text, "KP_Enter")
    assert sent == ["hello\nthere", "hello\nthere"] and field.value == "hello\nthere" and lines(field) == 2


def test_without_submit_enter_makes_a_line(tk_root: tk.Tk) -> None:
    field = show(tk_root, GrowingText(tk_root))
    typed(field, "a")
    key(field.text, "Return")
    assert field.value == "a\n" and lines(field) == 2


def test_tab_moves_on_instead_of_typing_a_tab(tk_root: tk.Tk) -> None:
    field = GrowingText(tk_root)
    after = tk.Entry(tk_root)
    show(tk_root, field)
    after.place(x=10, y=200)
    tk_root.update()
    key(field.text, "Tab")
    assert tk_root.focus_get() is after and field.value == ""


def test_readonly_and_disabled_refuse_typing_but_take_a_value(tk_root: tk.Tk) -> None:
    field = show(tk_root, GrowingText(tk_root, "kept", submit_on_enter=True))
    sent: list[str] = []
    field.on_submit = sent.append
    for state, focus in (("readonly", "1"), ("disabled", "0")):
        field.configure(state=state)
        typed(field, "no")
        key(field.text, "Return")
        assert field.state == field.cget("state") == state and str(field.text.cget("takefocus")) == focus
        assert field.value == "kept" and sent == []
    field.value = "new"
    assert field.value == "new" and str(field.text.cget("state")) == "disabled"
    field.configure(state="normal")
    typed(field, "!")
    assert "!" in field.value


def test_the_placeholder_shows_only_while_it_is_empty(tk_root: tk.Tk) -> None:
    field = show(tk_root, GrowingText(tk_root, placeholder="Write a message"))
    assert field.hint.winfo_ismapped() and field.hint.cget("text") == "Write a message"
    typed(field, "h")
    assert not field.hint.winfo_ismapped()
    field.clear()
    field.update()
    assert field.hint.winfo_ismapped()
    field.configure(placeholder="")
    field.update()
    assert not field.hint.winfo_ismapped()


def test_the_outline_follows_focus_invalid_and_theme(tk_root: tk.Tk) -> None:
    look_ = theme.attach(tk_root, {"mode": "light"})
    field = show(tk_root, GrowingText(tk_root))
    resting = field.backing._look
    field.text.focus_force()
    settle(field, lambda: field.backing._look != resting)
    focused = field.backing._look
    field.invalid = True
    assert field.backing._look[1] == look_.palette()["danger"] != focused[1]
    look_.set_mode("dark")
    settle(field, lambda: str(field.text.cget("background")) == look_.palette()["surface"])
    assert str(field.text.cget("highlightthickness")) == "0"


def test_bad_arguments_name_themselves(tk_root: tk.Tk) -> None:
    for options, word in (({"min_lines": 0}, "min_lines"), ({"max_lines": 0}, "max_lines"), ({"min_lines": 3, "max_lines": 2}, "max_lines"),
                          ({"max_length": -1}, "max_length"), ({"state": "off"}, "state")):
        with pytest.raises(ValueError, match=word):
            GrowingText(tk_root, **options)
    field = GrowingText(tk_root, max_lines=3)
    with pytest.raises(ValueError, match="min_lines"):
        field.configure(min_lines=4)
    assert field.cget("min_lines") == 1
    field.configure(min_lines=2, max_lines=8)
    assert field.cget("max_lines") == 8 and field.configure("min_lines")[-1] == 2


def test_a_field_of_a_record_is_shown_and_stored(tk_root: tk.Tk) -> None:
    table = MemoryTable(tk_root, "notes", columns=[{"key": "note", "type": "text"}], rows=[{"note": "first\nsecond"}, {"note": ""}])
    field = show(tk_root, GrowingText(tk_root, max_lines=4))
    records.FieldLink(field, table, "note")
    assert field.value == "first\nsecond" and lines(field) == 2
    typed(field, " more")
    field.text.focus_force()
    other = tk.Entry(tk_root)
    other.pack()
    tk_root.update()
    other.focus_force()
    tk_root.update()
    assert table.field("note") == field.value != "first\nsecond"
    table.next()
    assert field.value == "" and lines(field) == 1


def test_it_ends_cleanly_with_work_waiting(tk_root: tk.Tk) -> None:
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *args: errors.append(args)  # type: ignore[method-assign]
    field = show(tk_root, GrowingText(tk_root))
    field.on_change = lambda _value: field.destroy()
    field.text.insert("end", "gone\n\n")
    tk_root.update()
    assert not field.winfo_exists() and errors == []
    second = GrowingText(tk_root, "x")
    second.destroy()
    tk_root.update()
    assert errors == []


def test_a_key_in_one_long_paragraph_costs_about_what_it_does_in_a_plain_text(tk_root: tk.Tk) -> None:
    field = show(tk_root, GrowingText(tk_root, max_lines=6))
    plain = tk.Text(tk_root, width=30, height=6, wrap="word", undo=True)
    plain.place(x=10, y=200, width=300)

    def seconds_a_key(widget: tk.Text) -> float:
        widget.insert("1.0", "word " * 3000)
        tk_root.update()
        times = []
        for _ in range(3):
            start = time.perf_counter()
            widget.insert("end", "x")
            tk_root.update()
            times.append(time.perf_counter() - start)
        return min(times)

    usual = seconds_a_key(plain)
    assert seconds_a_key(field.text) < 20 * usual + 0.5  # counting every line took seconds
    assert lines(field) == 6 and field.bar.winfo_ismapped()


def test_the_height_is_right_at_each_line_around_the_maximum(tk_root: tk.Tk) -> None:
    field = show(tk_root, GrowingText(tk_root, min_lines=2, max_lines=4))
    for text in ("", "a", "a\n", "a\nb\nc", "a\nb\nc\n", "a\nb\nc\nd", "a\nb\nc\nd\n", "a\n" * 20, "a\nb\nc\nd", "a\nb", ""):
        field.value = text
        count = text.count("\n") + 1
        assert lines(field) == max(2, min(4, count)), repr(text)
        assert bool(field.bar.winfo_ismapped()) == (count > 4), repr(text)
