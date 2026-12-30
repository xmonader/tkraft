"""Repeater: few widgets for many records, the keyboard in a row, following the model, the wheel, Tab and errors."""

from __future__ import annotations

import gc
import tkinter as tk
import weakref
from tkinter import ttk
from typing import Any

import pytest

from tkraft import theme
from tkraft.model import Change, ModelView, TableModel
from tkraft.repeater import Repeater

built: list[dict[str, Any]] = []


def make(frame: tk.Frame) -> dict[str, Any]:
    name = ttk.Label(frame, width=12)
    name.pack(side="left")
    amount = ttk.Entry(frame, width=8)
    amount.pack(side="left")
    note = ttk.Entry(frame, width=8)
    note.pack(side="left")
    parts = {"name": name, "amount": amount, "note": note}
    built.append(parts)
    return parts


def fill(parts: dict[str, Any], record: Any) -> None:
    parts["name"].configure(text=record["name"])
    for key in ("amount", "note"):
        parts[key].delete(0, "end")
        parts[key].insert(0, record[key])


def records(count: int) -> TableModel:
    return TableModel(["name", "amount", "note"], [{"name": f"item {n}", "amount": str(n), "note": ""} for n in range(count)])


def show(root: tk.Tk, model: Any = None, makes: Any = make, fills: Any = fill, size: tuple[int, int] = (420, 300), **options: Any) -> Repeater:
    built.clear()
    root.deiconify()
    root.geometry("600x500")
    view = Repeater(root, records(100) if model is None else model, makes, fills, **options)
    view.place(x=0, y=0, width=size[0], height=size[1])
    root.update()
    view.focus_force()
    root.update()
    return view


def names(view: Repeater) -> list[str]:
    return [view.widgets(index)["name"].cget("text") for index in view.visible]


def focus(root: tk.Tk, widget: tk.Misc) -> None:
    widget.focus_force()
    root.update()


def send(root: tk.Tk, widget: tk.Misc, sequence: str, **more: Any) -> None:
    widget.event_generate(sequence, **more)
    root.update()


def key(root: tk.Tk, sequence: str) -> None:
    send(root, root.focus_get(), sequence)  # type: ignore[arg-type]


def test_a_hundred_thousand_records_need_only_the_rows_in_view(tk_root: tk.Tk) -> None:
    view = show(tk_root, records(100_000))
    for target in (99_999, 0, 50_000, 3, 99_000):
        view.see(target)
        tk_root.update()
        assert target in view.visible
        assert names(view) == [f"item {n}" for n in view.visible]
    assert len(built) < 25
    view.see(99_999)
    tk_root.update()
    assert view.visible[-1] == 99_999
    row = view.widgets(99_999)["name"].master.master
    assert row.winfo_y() + row.winfo_height() == view.viewport.winfo_height()  # the last row ends where the view does


def test_the_wheel_over_a_child_scrolls_the_list_and_never_edits_a_combobox(tk_root: tk.Tk) -> None:
    def combo(frame: tk.Frame) -> ttk.Combobox:
        box = ttk.Combobox(frame, values=["a", "b", "c"])
        box.pack()
        return box

    view = show(tk_root, records(100), combo, lambda box, record: box.set("b"))
    box = view.widgets(0)
    send(tk_root, box, "<Button-5>")
    assert box.get() == "b"
    assert view.first_visible > 0 or view.widgets(0) is None or view.widgets(0).winfo_rooty() < view.viewport.winfo_rooty()
    view.scroll_to(0)
    tk_root.update()
    send(tk_root, view.widgets(0), "<Button-4>")  # at the top: nothing to scroll, and still no change of value
    assert view.widgets(0).get() == "b"
    label = show(tk_root).widgets(1)["name"]
    before = label.winfo_rooty()
    send(tk_root, label, "<Button-5>")
    assert label.winfo_rooty() < before


def test_a_text_that_scrolls_itself_keeps_the_wheel(tk_root: tk.Tk) -> None:
    def text(frame: tk.Frame) -> tk.Text:
        widget = tk.Text(frame, height=2, width=20)
        widget.pack()
        return widget

    def long(widget: tk.Text, _record: Any) -> None:
        widget.delete("1.0", "end")
        widget.insert("1.0", "\n".join(map(str, range(30))))

    view = show(tk_root, records(50), text, long)
    send(tk_root, view.widgets(0), "<Button-5>")
    assert view.first_visible == 0 and view.widgets(0).winfo_rooty() >= view.viewport.winfo_rooty()
    assert view.widgets(0).yview()[0] > 0


def test_a_row_with_the_keyboard_is_kept_and_its_typing_never_shows_elsewhere(tk_root: tk.Tk) -> None:
    view = show(tk_root, records(1000))
    entry = view.widgets(2)["amount"]
    focus(tk_root, entry)
    entry.insert("end", "-typed")
    for target in (500, 999, 250):
        view.see(target)
        tk_root.update()
        assert tk_root.focus_get() is entry and view.index_of(entry) == 2
        assert entry.get() == "2-typed"
        assert [view.widgets(i)["amount"].get() for i in view.visible] == [str(i) for i in view.visible]
    view.see(2)
    tk_root.update()
    assert view.widgets(2)["amount"] is entry and entry.get() == "2-typed"
    view.see(700)
    tk_root.update()
    send(tk_root, entry, "<KeyPress>", keysym="x")
    assert 2 in view.visible  # typing brings the row back
    view.focus_set()
    tk_root.update()
    view.see(800)
    tk_root.update()
    assert view.widgets(2) is None  # without the keyboard the row is used again
    assert all("typed" not in view.widgets(i)["amount"].get() for i in view.visible)


def test_the_model_changing_the_record_in_use_keeps_what_was_typed_elsewhere(tk_root: tk.Tk) -> None:
    model = records(10)
    view = show(tk_root, model)
    entry = view.widgets(1)["amount"]
    focus(tk_root, entry)
    entry.insert("end", "99")
    entry.icursor(2)
    model.update(1, note="from outside")
    tk_root.update()
    assert entry.get() == "199" and entry.index("insert") == 2
    assert view.widgets(1)["note"].get() == "from outside"
    model.update(1, amount="5")  # the model decides about the value it changed
    tk_root.update()
    assert entry.get() == "5"


def test_removing_the_record_in_use_leaves_no_trace_of_it_in_another(tk_root: tk.Tk) -> None:
    model = records(20)
    view = show(tk_root, model)
    saved: list[tuple[int | None, str]] = []
    entry = view.widgets(3)["amount"]
    entry.bind("<FocusOut>", lambda _event: saved.append((view.index_of(entry), entry.get())), add="+")
    focus(tk_root, entry)
    entry.insert("end", "xx")
    model.remove(3)
    tk_root.update()
    assert not entry.winfo_exists()
    assert tk_root.focus_get() is view
    assert all(index is None for index, _text in saved)
    assert names(view)[3] == "item 4" and view.widgets(3)["amount"].get() == "4"


def test_a_reset_with_the_same_records_keeps_the_choice_and_the_row_in_use(tk_root: tk.Tk) -> None:
    rows = [{"name": f"item {n}", "amount": str(n), "note": ""} for n in range(30)]
    model = TableModel(["name", "amount", "note"], rows)
    view = show(tk_root, model, selectmode="extended")
    view.value = [1, 4]
    entry = view.widgets(4)["amount"]
    focus(tk_root, entry)
    entry.insert("end", "!")
    model.reset(list(reversed(rows)))
    tk_root.update()
    assert view.value == [25, 28]
    assert view.index_of(entry) == 25 and entry.get() == "4!"
    model.reset([{"name": "new", "amount": "1", "note": ""}])
    tk_root.update()
    assert view.value == [] and names(view) == ["new"] and not entry.winfo_exists()


def test_a_sorted_view_moving_the_edited_record_takes_its_row_along(tk_root: tk.Tk) -> None:
    model = records(8)
    sorted_view = ModelView(model)
    sorted_view.sort("amount")
    view = show(tk_root, sorted_view)
    view.value = [1]
    entry = view.widgets(1)["note"]
    focus(tk_root, entry)
    entry.insert("end", "keep")
    model.update(1, amount="90")
    tk_root.update()
    assert view.value == [7] and view.index_of(entry) == 7 and entry.get() == "keep"


def test_inserting_and_removing_moves_the_choice_and_keeps_the_view_still(tk_root: tk.Tk) -> None:
    model = records(100)
    view = show(tk_root, model, selectmode="extended")
    view.scroll_to(50)
    view.value = [52, 53]
    tk_root.update()
    model.insert_rows(0, [{"name": "a", "amount": "1", "note": ""}] * 3)
    tk_root.update()
    assert view.value == [55, 56] and names(view)[0] == "item 50"
    changes: list[list[int]] = []
    view.on_change = changes.append
    model.remove(55)
    tk_root.update()
    assert view.value == [55] and changes == [[55]] and names(view)[0] == "item 50"


def test_tab_goes_on_past_the_last_row_built_and_out_after_the_last_record(tk_root: tk.Tk) -> None:
    after = ttk.Entry(tk_root)
    view = show(tk_root, records(40))
    after.place(x=0, y=350)
    tk_root.update()
    focus(tk_root, view)
    key(tk_root, "<Tab>")
    assert tk_root.focus_get() is view.widgets(0)["amount"]
    for index in range(40):
        for part in ("amount", "note"):
            assert tk_root.focus_get() is view.widgets(index)[part], (index, part)
            assert view.index_of(tk_root.focus_get()) == index
            assert index in view.visible
            key(tk_root, "<Tab>")
    assert tk_root.focus_get() is after


def test_shift_tab_goes_back_over_rows_that_are_not_built_and_to_the_list(tk_root: tk.Tk) -> None:
    view = show(tk_root, records(40))
    view.see(30)
    tk_root.update()
    focus(tk_root, view.widgets(30)["amount"])
    for index in range(29, -1, -1):
        for part in ("note", "amount"):
            key(tk_root, "<Shift-Tab>")
            assert tk_root.focus_get() is view.widgets(index)[part], (index, part)
    key(tk_root, "<Shift-Tab>")
    assert tk_root.focus_get() is view
    key(tk_root, "<Tab>")
    key(tk_root, "<Escape>")
    assert tk_root.focus_get() is view and view.cursor == 0


def test_shift_tab_from_after_the_list_enters_at_its_last_row(tk_root: tk.Tk) -> None:
    after = ttk.Entry(tk_root)
    view = show(tk_root, records(40))
    after.place(x=0, y=350)
    view.see(30)
    tk_root.update()
    for _ in range(12):  # rows are used again here: their order on the screen is not the one they were made in
        send(tk_root, view.viewport, "<Button-5>")
    focus(tk_root, after)
    key(tk_root, "<Shift-Tab>")
    last = max(row.index for row in view._rows.values())
    assert view.index_of(tk_root.focus_get()) == last and last in (view.visible[-1], view.visible[-1] + 1)


def test_keys_on_the_list_choose_and_activate(tk_root: tk.Tk) -> None:
    opened: list[int] = []
    view = show(tk_root, records(100), selectmode="extended")
    view.on_activate = opened.append
    for keysym, expected in (("<Down>", 0), ("<Down>", 1), ("<Down>", 2), ("<Up>", 1), ("<End>", 99), ("<Home>", 0)):
        key(tk_root, keysym)
        assert view.value == [expected] and expected in view.visible, keysym
    key(tk_root, "<Shift-Down>")
    key(tk_root, "<Shift-Down>")
    assert view.value == [0, 1, 2]
    key(tk_root, "<Control-Down>")
    assert view.cursor == 3 and view.value == [0, 1, 2]
    key(tk_root, "<space>")
    assert view.value == [0, 1, 2, 3]
    key(tk_root, "<Return>")
    key(tk_root, "<Next>")
    assert opened == [3] and view.cursor > 5
    key(tk_root, "<Control-a>")
    assert len(view.value) == 100


def test_clicks_choose_and_a_click_on_a_widget_keeps_a_larger_choice(tk_root: tk.Tk) -> None:
    opened: list[int] = []
    view = show(tk_root, records(20), selectmode="extended")
    view.on_activate = opened.append
    send(tk_root, view.widgets(1)["name"], "<ButtonPress-1>")
    assert view.value == [1] and tk_root.focus_get() is view
    send(tk_root, view.widgets(3)["name"], "<ButtonPress-1>", state=0x1)
    assert view.value == [1, 2, 3]
    send(tk_root, view.widgets(2)["name"], "<ButtonPress-1>", state=0x4)
    assert view.value == [1, 3]
    send(tk_root, view.widgets(3)["amount"], "<ButtonPress-1>")
    assert view.value == [1, 3] and view.cursor == 3
    send(tk_root, view.widgets(5)["amount"], "<ButtonPress-1>")
    assert view.value == [5]
    for widget, when in ((view.widgets(4)["name"], 5000), (view.widgets(4)["amount"], 9000)):
        send(tk_root, widget, "<ButtonPress-1>", time=when)
        send(tk_root, widget, "<ButtonPress-1>", time=when + 50)
    assert opened == [4]


def test_selectmode_none_and_browse(tk_root: tk.Tk) -> None:
    view = show(tk_root, records(5), selectmode="none")
    send(tk_root, view.widgets(1)["name"], "<ButtonPress-1>")
    key(tk_root, "<Down>")
    assert view.value == [] and view.cursor == 2
    other = show(tk_root, records(5))
    other.value = [3, 1]
    assert other.value == [1]


def uneven(frame: tk.Frame) -> tk.Label:
    label = tk.Label(frame, justify="left")
    label.pack(anchor="w")
    return label


def lines(label: tk.Label, record: Any) -> None:
    label.configure(text="\n".join(["line"] * (1 + record["value"] % 5)) + str(record["value"]))


def test_rows_of_different_heights_are_measured_and_the_scroll_bar_stays_put(tk_root: tk.Tk) -> None:
    view = show(tk_root, list(range(2000)), uneven, lines)
    heights = {view.widgets(i).master.master.winfo_height() for i in view.visible}
    assert len(heights) > 2
    for index in view.visible:
        holder = view.widgets(index).master.master
        assert holder.winfo_height() >= view.widgets(index).winfo_reqheight()
    sizes = []
    for _ in range(40):
        send(tk_root, view.viewport, "<Button-5>")
        low, high = view.vbar.get()
        sizes.append(high - low)
    assert max(sizes) - min(sizes) < 0.002
    tops = [view.vbar.get()[0]]
    for _ in range(10):
        send(tk_root, view.viewport, "<Button-4>")
        tops.append(view.vbar.get()[0])
    assert tops == sorted(tops, reverse=True)
    view.vbar.tk.call(view.vbar.cget("command"), "moveto", "1.0")
    tk_root.update()
    assert view.visible[-1] == 1999
    last = view.widgets(1999).master.master
    assert last.winfo_y() + last.winfo_height() == view.viewport.winfo_height()
    view.vbar.tk.call(view.vbar.cget("command"), "moveto", "0")
    tk_root.update()
    assert view.visible[0] == 0 and view.widgets(0).master.master.winfo_y() == 0


def test_a_row_that_grows_after_it_was_measured_pushes_the_next_one_down(tk_root: tk.Tk) -> None:
    view = show(tk_root, list(range(10)), uneven, lines)
    first = view.widgets(0).master.master
    height = first.winfo_height()
    view.widgets(0).configure(text="a\nb\nc\nd\ne\nf")
    tk_root.update()
    assert first.winfo_height() > height
    assert view.widgets(1).master.master.winfo_y() == first.winfo_y() + first.winfo_height()


def test_a_fixed_height_and_cards_in_columns(tk_root: tk.Tk) -> None:
    view = show(tk_root, records(101), row_height=60, columns=3)
    holder = lambda index: view.widgets(index)["name"].master.master  # noqa: E731
    assert holder(0).winfo_height() == 60
    assert holder(0).winfo_y() == holder(2).winfo_y() and holder(2).winfo_x() > holder(1).winfo_x() > holder(0).winfo_x()
    assert holder(3).winfo_y() == holder(0).winfo_y() + 68
    key(tk_root, "<Down>")
    key(tk_root, "<Down>")
    key(tk_root, "<Right>")
    assert view.value == [4]
    view.see(100)
    tk_root.update()
    assert view.visible[-1] == 100 and names(view)[-1] == "item 100"
    view.columns = 1
    view.row_height = None
    view.see(100)
    tk_root.update()
    assert holder(100).winfo_x() == 0


def test_an_empty_model_shows_its_text_and_rows_appear_later(tk_root: tk.Tk) -> None:
    model = TableModel(["name", "amount", "note"])
    view = show(tk_root, model, empty_text="Nothing here")
    assert view._empty.winfo_ismapped() and view._empty.cget("text") == "Nothing here"
    assert view.first_visible == -1 and not view.vbar.winfo_ismapped()
    key(tk_root, "<Down>")
    model.append({"name": "one", "amount": "1", "note": ""})
    tk_root.update()
    assert not view._empty.winfo_ismapped() and names(view) == ["one"]
    model.remove(0)
    tk_root.update()
    assert view._empty.winfo_ismapped() and view.cursor == -1
    assert Repeater(tk_root, None, make, fill).visible == range(0, 0)


def test_errors_of_the_functions_are_reported_once_and_shown_in_the_row(tk_root: tk.Tk) -> None:
    reported: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: reported.append(error)  # type: ignore[method-assign]

    def bad(parts: dict[str, Any], record: Any) -> None:
        if record.index % 2:
            raise KeyError("price")
        fill(parts, record)

    view = show(tk_root, records(100), fills=bad)
    view.see(90)
    tk_root.update()
    assert [type(error) for error in reported] == [KeyError]
    failed = [row for row in view._rows.values() if row.failed is not None and row.failed.winfo_ismapped()]
    assert failed and all(row.index % 2 for row in failed)
    view.see(0)
    tk_root.update()
    assert not [row for row in view._rows.values() if not row.index % 2 and row.failed is not None and row.failed.winfo_ismapped()]
    reported.clear()

    def broken(frame: tk.Frame) -> None:
        ttk.Label(frame, text="half").pack()
        raise RuntimeError("no icons")

    view = show(tk_root, records(5), broken, fill)
    assert [str(error) for error in reported] == ["no icons"]
    assert view._rows[0].failed.cget("text") == "This row could not be built"
    assert view._rows[0].content.winfo_children() == [view._rows[0].failed]


def test_a_fill_that_writes_back_into_the_model_does_not_run_for_ever(tk_root: tk.Tk) -> None:
    model = records(3)
    filled: list[int] = []

    def echo(parts: dict[str, Any], record: Any) -> None:
        filled.append(record.index)
        fill(parts, record)
        model.update(record.index, note=record["note"])

    show(tk_root, model, fills=echo)
    for _ in range(5):
        tk_root.update()
    assert len(filled) == 3


def test_a_change_of_theme_repaints_the_rows_and_keeps_typing(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    view = show(tk_root)
    entry = view.widgets(1)["amount"]
    focus(tk_root, entry)
    entry.insert("end", "77")
    holder = entry.master.master
    light = holder.cget("background")
    attached.set_mode("dark")
    tk_root.update()
    assert holder.cget("background") != light and entry.get() == "177"
    attached.set_style("win95")
    view.value = [0]
    tk_root.update()
    assert view.widgets(0)["name"].master.master.cget("background") != entry.master.master.cget("background")


def test_the_choice_shows_on_the_widgets_of_a_row_and_a_chosen_colour_stays(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {"mode": "light"})

    def marked(frame: tk.Frame) -> tuple[ttk.Label, tk.Label]:
        plain, red = ttk.Label(frame, style="Title.TLabel", text="t"), tk.Label(frame, background="red", text="r")
        plain.pack()
        red.pack()
        return plain, red

    view = show(tk_root, records(3), marked, lambda parts, record: None)
    style = lambda i: str(ttk.Style(tk_root).lookup(view.widgets(i)[0].cget("style"), "background"))  # noqa: E731
    before = style(1)
    view.select(1)
    tk_root.update()
    assert style(1) != before and style(0) == before and view.widgets(1)[0].cget("style").endswith("Title.TLabel")
    assert view.widgets(1)[1].cget("background") == "red"


def test_a_check_box_without_a_variable_keeps_what_fill_set_when_chosen(tk_root: tk.Tk) -> None:
    theme.attach(tk_root)

    def check(frame: tk.Frame) -> ttk.Checkbutton:
        box = ttk.Checkbutton(frame)
        box.pack()
        return box

    view = show(tk_root, records(3), check, lambda box, record: box.state(["!alternate", "selected"]))
    view.select(1)
    tk_root.update()
    assert view.widgets(1).instate(["selected", "!alternate"])


def test_disabled_ignores_input_and_disables_the_widgets_and_back(tk_root: tk.Tk) -> None:
    view = show(tk_root, records(10))
    view.widgets(2)["note"].configure(state="disabled")
    view.configure(state="disabled")
    tk_root.update()
    assert view.widgets(0)["amount"].instate(["disabled"]) and str(view.cget("takefocus")) == "0"
    send(tk_root, view.widgets(1)["name"], "<ButtonPress-1>")
    send(tk_root, view, "<Down>")
    assert view.value == []
    view.see(9)
    tk_root.update()
    assert view.widgets(9)["amount"].instate(["disabled"])
    view.configure(state="normal")
    tk_root.update()
    assert not view.widgets(9)["amount"].instate(["disabled"])


def test_refused_arguments_and_indexes(tk_root: tk.Tk) -> None:
    for options in ({"row_height": 0}, {"columns": 0}, {"columns": 1.5}, {"selectmode": "multi"}, {"state": "off"}):
        with pytest.raises(ValueError):
            Repeater(tk_root, [], make, fill, **options)
    with pytest.raises(ValueError, match="functions"):
        Repeater(tk_root, [], None, fill)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="colour"):
        Repeater(tk_root, [], make, fill, colour="red")
    view = Repeater(tk_root, ["a"], make, fill)
    for index in (-1, 1, True, 0.5, None):
        with pytest.raises(ValueError, match="record"):
            view.see(index)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        view.value = [4]


def test_destroying_it_leaves_nothing_behind(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root)
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign]
    model = records(100)
    tk_root.update()
    listeners, commands = len(attached._listeners), len(tk_root._tclCommands or ())
    view = show(tk_root, model)
    focus(tk_root, view.widgets(1)["amount"])
    model.update(1, note="x")  # a redraw is waiting
    view.destroy()
    tk_root.update()
    assert not model._subscribers and len(attached._listeners) == listeners and errors == []
    assert not tk_root.__dict__.get("_tkrad_jobs")
    gone = weakref.ref(view)
    built.clear()
    del view
    gc.collect()
    assert gone() is None
    assert len(tk_root._tclCommands or ()) <= commands + 3


def slider(frame: tk.Frame) -> ttk.Scale:
    scale = ttk.Scale(frame, from_=0, to=100, length=300)
    scale.pack(anchor="w")
    return scale


def test_a_drag_inside_a_row_never_writes_into_another_record(tk_root: tk.Tk) -> None:
    written: list[int | None] = []

    def level(scale: ttk.Scale, record: Any) -> None:
        scale.configure(command="")
        scale.set(int(record["amount"]))
        scale.configure(command=lambda _value: written.append(view.index_of(scale)))

    view = show(tk_root, records(100), slider, level)
    scale = view.widgets(2)
    y = scale.winfo_height() // 2
    send(tk_root, scale, "<ButtonPress-1>", x=int(scale.coords()[0]), y=y)
    for _ in range(8):
        send(tk_root, view.viewport, "<Button-5>")
    written.clear()
    send(tk_root, scale, "<B1-Motion>", x=200, y=y, state=0x100)
    assert written == [2] and view.index_of(scale) == 2
    send(tk_root, scale, "<ButtonRelease-1>", x=200, y=y)
    for _ in range(8):
        send(tk_root, view.viewport, "<Button-5>")
    assert view.index_of(scale) != 2  # let go of, the row is used again


def test_a_pressed_row_and_the_row_with_the_keyboard_each_follow_their_own_record(tk_root: tk.Tk) -> None:
    rows = [{"name": f"item {n}", "amount": str(n), "note": ""} for n in range(30)]
    model = TableModel(["name", "amount", "note"], rows)
    view = show(tk_root, model)
    entry, pressed = view.widgets(4)["amount"], view.widgets(2)["name"]
    focus(tk_root, entry)
    send(tk_root, pressed, "<ButtonPress-1>")
    focus(tk_root, entry)  # a press on a check box or a slider leaves the keyboard where it was
    model.reset(list(reversed(rows)))
    tk_root.update()
    assert view.index_of(pressed) == 27 and pressed.cget("text") == "item 2"
    assert view.index_of(entry) == 25
    model.remove(27)
    tk_root.update()
    assert not pressed.winfo_exists() and tk_root.focus_get() is entry


def test_a_record_that_could_not_be_shown_leaves_no_editable_text_of_another(tk_root: tk.Tk) -> None:
    tk_root.report_callback_exception = lambda *_args: None  # type: ignore[method-assign]

    def bad(parts: dict[str, Any], record: Any) -> None:
        if record.index == 60:
            raise KeyError("price")
        fill(parts, record)

    view = show(tk_root, records(100), fills=bad)
    view.see(30)
    view.see(60)
    tk_root.update()
    parts = view.widgets(60)
    assert view._focusable(60) == [] and parts["amount"].instate(["disabled"])
    view.see(5)  # the same widgets are fine again for a record that can be shown
    tk_root.update()
    assert all(view.widgets(i)["amount"].instate(["!disabled"]) for i in view.visible)


@pytest.mark.parametrize("where", ["make", "fill"])
def test_a_function_that_moves_the_records_leaves_no_stray_row(tk_root: tk.Tk, where: str) -> None:
    model = records(100)
    calls: list[str] = []

    def move(at: str) -> None:
        calls.append(at)
        if at == where and calls.count(at) == 3:
            model.insert(0, {"name": "new", "amount": "0", "note": ""})

    def makes(frame: tk.Frame) -> dict[str, Any]:
        move("make")
        return make(frame)

    def fills(parts: dict[str, Any], record: Any) -> None:
        move("fill")
        fill(parts, record)

    view = show(tk_root, model, makes, fills)
    tk_root.update()
    shown = [w for w in view.viewport.winfo_children() if w is not view._empty and w.winfo_manager()]
    assert len(shown) == len(view._rows)
    assert names(view) == [model.value(i, "name") for i in view.visible]


def test_one_change_of_several_records_fills_them_all(tk_root: tk.Tk) -> None:
    model = records(10)
    view = show(tk_root, model)
    for index in range(3):
        model.row(index)["name"] = f"changed {index}"
    model.notify(Change("update", 0, 3))
    tk_root.update()
    assert names(view)[:3] == ["changed 0", "changed 1", "changed 2"]


def test_the_corners_of_rounded_widgets_take_the_colour_of_their_row(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"mode": "dark"})

    def controls(frame: tk.Frame) -> list[ttk.Widget]:
        made = [ttk.Entry(frame, width=6), ttk.Combobox(frame, width=4), ttk.Spinbox(frame, width=4),
                ttk.Button(frame, text="Go", style="Accent.TButton")]
        for widget in made:
            widget.pack(side="left")
        return made

    view = show(tk_root, records(3), controls, lambda _parts, _record: None)
    ground = view.widgets(1)[0].master.cget("background")
    for widget in view.widgets(1):
        assert ttk.Style(tk_root).lookup(str(widget.cget("style")), "background") == ground, widget.winfo_class()
    assert ground != attached.colour("window")
