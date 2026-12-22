"""The fields, lists and editors on a card: no rectangle of the window colour around them, also after a theme switch."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Any

import pytest

from tkraft import cards, codeview, duallist, fields, look, markdown, pickers, propgrid, theme

MAKERS: dict[str, Callable[[tk.Misc], Any]] = {
    "field": lambda master: fields.LabeledEntry(master, text="a"),
    "number": fields.NumberEntry,
    "picker": fields.PickerField,
    "shortcut": fields.ShortcutEntry,
    "radio": lambda master: fields.RadioGroup(master, items=["a", "b"]),
    "check": lambda master: fields.CheckGroup(master, items=["a", "b"]),
    "date": pickers.DateField,
    "time": pickers.TimeField,
    "colour": pickers.ColorField,
    "combo": pickers.AutoCombobox,
    "calendar": pickers.MonthCalendar,
    "dual": lambda master: duallist.DualList(master, items=["a", "b"], searchable=True),
    "grid": lambda master: propgrid.PropertyGrid(master, target={"name": "x"}),
    "markdown": lambda master: markdown.MarkdownView(master, text="# Title\n\n> quote\n\ntext"),
    "code": lambda master: codeview.CodeEditor(master, value="x = 1\n"),
}


def backgrounds(widget: tk.Misc) -> set[str]:
    found = set()
    for part in (widget, *widget.winfo_children()):
        if "background" in part.keys():
            found.add(str(part.cget("background")))
        if part is not widget:
            found |= backgrounds(part)
    return found


@pytest.mark.parametrize("name", MAKERS)
def test_nothing_on_a_card_has_the_colour_of_the_window(tk_root: tk.Tk, name: str) -> None:
    attached = theme.attach(tk_root, {"mode": "light"})
    tk_root.deiconify()
    tk_root.geometry("600x500+0+0")
    card = cards.Card(tk_root, title="Card")
    card.pack(fill="both", expand=True)
    widget = MAKERS[name](card.body)
    widget.pack()
    for mode in ("light", "dark", "light"):
        attached.set_mode(mode)
        tk_root.update()
        palette = look.colours(widget)
        assert palette["window"] != palette["surface"]
        assert palette["window"] not in backgrounds(widget), mode
