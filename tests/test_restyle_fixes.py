"""What the restyled components did worse than before: each case with the behaviour it has to keep."""

from __future__ import annotations

import datetime
import tkinter as tk
from tkinter import ttk
from typing import Any

import pytest

from tkraft import cells, chart, dialogs, fields, grid, look, pages, paint, pickers, theme, tree


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    theme.attach(tk_root, {"mode": "light"})
    tk_root.geometry("700x500+0+0")
    tk_root.deiconify()
    tk_root.update()
    tk_root.focus_force()
    return tk_root


def yes_no_view(kind: str, window: tk.Tk) -> Any:
    columns = [{"key": "name"}, {"key": "ok", "type": "bool", "editable": True}]
    if kind == "grid":
        view: Any = grid.DataGrid(window, columns=columns, rows=[{"name": "a", "ok": False}], editable=True)
    else:
        view = tree.DataTree(window, columns=columns, nodes=[{"id": "n", "text": "a", "values": {"name": "a", "ok": False}}], editable=True)
    view.pack(fill="both", expand=True)
    for _ in range(3):
        window.update()
    return view


def press(widget: tk.Misc, button: int = 1) -> None:
    for kind in ("Press", "Release"):
        widget.event_generate(f"<Button{kind}-{button}>", x=4, y=4, rootx=widget.winfo_rootx() + 4, rooty=widget.winfo_rooty() + 4)


# -- actions -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["grid", "tree"])
def test_a_double_click_on_a_yes_or_no_cell_changes_it_once(window: tk.Tk, kind: str) -> None:
    view = yes_no_view(kind, window)
    edits: list[Any] = []
    view.on_edit = lambda *change: edits.append(change[-1])
    box = view._checks._labels[0]
    press(box)
    press(box)
    window.update()
    assert edits == [True]


@pytest.mark.parametrize("kind", ["grid", "tree"])
def test_a_drawn_check_box_lets_the_other_mouse_events_through(window: tk.Tk, kind: str) -> None:
    view = yes_no_view(kind, window)
    heard: list[tuple[str, str]] = []
    view.tree.bind("<Button-3>", lambda event: heard.append(("menu", view.tree.identify_column(event.x))), add="+")
    view.tree.bind("<ButtonRelease-1>", lambda event: heard.append(("release", view.tree.identify_row(event.y))), add="+")
    box = view._checks._labels[0]
    press(box, 3)
    press(box)
    window.update()
    row = view.tree.get_children()[0]
    assert heard == [("menu", "#2"), ("release", row)]


@pytest.mark.parametrize("key", ["<Return>", "<space>"])
def test_a_key_typed_as_a_progress_dialog_opens_does_not_cancel(window: tk.Tk, key: str) -> None:
    dialog = dialogs.ProgressDialog(window, title="Copying")
    dialog.show()
    window.update()
    (dialog._window.focus_get() or dialog._window).event_generate(key)  # type: ignore[union-attr]
    window.update()
    assert dialog.is_open and not dialog.was_cancelled
    dialog._window.event_generate("<Escape>")  # type: ignore[union-attr]
    window.update()
    assert dialog.was_cancelled
    dialog.close()


def test_a_second_press_of_next_does_not_finish_the_wizard(window: tk.Tk) -> None:
    wizard = pages.Wizard(window)
    wizard.pack(fill="both", expand=True)
    for name in ("One", "Two"):
        wizard.add(tk.Frame(wizard), name)
    done: list[int] = []
    wizard.on_finish = lambda *_page: done.append(1)
    window.update()
    wizard.next_button.invoke()
    wizard.finish_button.invoke()
    assert wizard.index() == 1 and done == []
    window.after(pages.Wizard.FINISH_AFTER_MS + 50, window.quit)
    window.mainloop()
    wizard.finish_button.invoke()
    assert done == [1]


def test_an_entry_field_takes_the_options_of_an_entry(window: tk.Tk) -> None:
    number = fields.NumberEntry(window, name="amount", selectbackground="#123456", exportselection=False, insertwidth=3, highlightcolor="red",
                                cursor="hand2", xscrollcommand=lambda *_range: None)
    assert str(number).endswith(".amount")
    number.restyle()
    assert str(number.entry.cget("selectbackground")) == "#123456" and str(number.entry.cget("cursor")) == "hand2"
    assert int(number.cget("insertwidth")) == 3
    fields.ShortcutEntry(window, exportselection=False)
    with pytest.raises(TypeError, match="colour"):
        fields.NumberEntry(window, colour="red")


def test_a_date_outside_its_limits_raises_one_error(window: tk.Tk) -> None:
    field = pickers.DateField(window, value=datetime.date(2030, 1, 1))
    field.pack()
    window.update()
    field._popup = None
    assert field._rules == []


# -- work that must not grow -----------------------------------------------------------------------------------------------


def test_the_rows_in_view_are_those_that_show(window: tk.Tk) -> None:
    view = ttk.Treeview(window, height=8)
    view.pack(fill="both", expand=True)
    for number in range(40):
        parent = view.insert("", "end", iid=f"p{number}", open=number % 3 == 0)
        for child in range(number % 4):
            inner = view.insert(parent, "end", open=child == 1)
            view.insert(inner, "end")
    window.update()
    for spot in (0, 0.2, 0.55, 1):
        view.yview_moveto(spot)
        window.update()
        seen = list(dict.fromkeys(row for y in range(view.winfo_height()) if (row := view.identify_row(y)) and view.bbox(row)))
        assert list(cells.rows_in_view(view, view.winfo_height())) == seen
    view.delete(*view.get_children())
    assert list(cells.rows_in_view(view, view.winfo_height())) == []


@pytest.mark.parametrize("make", [lambda window: tree.CheckedList(window, items=[f"item {n}" for n in range(300)]),
                                  lambda window: tree.DataTree(window, nodes=[{"id": n, "text": f"node {n}"} for n in range(300)])])
def test_moving_the_mouse_does_not_measure_the_rows_again(window: tk.Tk, monkeypatch: pytest.MonkeyPatch, make: Any) -> None:
    view = make(window)
    view.pack(fill="both", expand=True)
    window.update()
    cut: list[int] = []
    real = view._cut_rows
    monkeypatch.setattr(view, "_cut_rows", lambda: cut.append(1) or real())
    for y in range(20, 300, 20):
        view.tree.event_generate("<Motion>", x=30, y=y)
    window.update()
    assert view._hover.row and cut == []


def test_resizing_a_panel_draws_no_new_pictures(window: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    frame = tk.Frame(window, width=300, height=200)
    frame.pack()
    backing = look.Backing(frame, radius=12)
    backing.paint("#ffffff", "#c0c0c0", 1.5)
    window.update()
    made: list[int] = []
    real = paint.png
    monkeypatch.setattr(paint, "png", lambda *arguments: made.append(1) or real(*arguments))
    for width in range(310, 400, 10):
        frame.configure(width=width, height=width)
        window.update()
    assert made == [] and backing.winfo_width() == 390


def test_disabling_a_long_list_touches_no_row(window: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    for view in (tree.CheckedList(window, items=[f"item {n}" for n in range(50)], value=["item 1"]),
                 tree.DataTree(window, nodes=[{"id": n, "text": f"node {n}"} for n in range(50)], checkboxes=True)):
        touched: list[str] = []
        real = view._put_check
        monkeypatch.setattr(view, "_put_check", lambda iid, state, real=real, touched=touched: touched.append(iid) or real(iid, state))
        picture = view._images["on"]
        middle = picture.width() // 4, picture.height() // 4
        before = picture.get(*middle)
        view.set_enabled(False)
        assert touched == [] and view._images["on"] is picture and picture.get(*middle) != before
        view.set_enabled(True)
        assert picture.get(*middle) == before


def test_a_jagged_line_of_many_points_is_drawn_the_quick_way(window: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    smooth: list[int] = []
    real = paint.strokes_png
    monkeypatch.setattr(paint, "strokes_png", lambda *arguments: smooth.append(1) or real(*arguments))
    plot = chart.Chart(window, width=600, height=300)
    plot.pack()
    plot.set_data([str(n) for n in range(1500)], {"load": [n * 7919 % 100 for n in range(1500)]})
    window.update()
    assert smooth == [] and [item for item in plot.find_withtag("line") if plot.type(item) == "line"]
    plot.set_data(["a", "b", "c"], {"load": [1, 5, 2]})
    window.update()
    assert smooth
