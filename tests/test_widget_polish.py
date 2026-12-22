"""Widget polish: theme colours, disabled states, and the usual Tk configure path."""

from __future__ import annotations

import datetime
import tkinter as tk
from tkinter import ttk

import pytest

from tkraft import look, theme
from tkraft.lookup import ImageBox
from tkraft.pages import DocumentTabs, Wizard
from tkraft.pickers import DateField, MonthCalendar
from tkraft.tooltip import Tooltip


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("640x480+0+0")
    tk_root.update()
    return tk_root


def test_document_tabs_follow_the_attached_theme_without_a_theme_argument(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "dark"})
    docs = DocumentTabs(screen)
    page = tk.Frame(docs)
    docs.add(page, "Notes")
    screen.update()
    tab = docs._tabs[page]
    assert str(tab.cget("background")).lower() != "#d9d9d9"
    assert tab.cget("background") == page.cget("background") == attached.colour("window"), "a tab and its page are one surface"
    close = tab.close_button
    assert str(close.cget("cursor")) == "hand2"


def test_wizard_buttons_take_theme_colours(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "dark"})
    wizard = Wizard(screen)
    page = tk.Frame(wizard)
    wizard.add(page, "Start")
    screen.update()
    assert wizard.next_button.cget("style") == wizard.finish_button.cget("style") == "Accent.TButton"
    assert str(ttk.Style(screen).lookup("Accent.TButton", "foreground")) == attached.colour("accent_text")
    assert wizard.step.cget("foreground") == attached.colour("text_muted")


def test_tooltip_uses_theme_surface_in_dark_mode(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "dark"})
    button = tk.Button(screen, text="Save")
    button.pack()
    tip = Tooltip(button, "Save the file")
    tip.show()
    screen.update()
    assert tip._tip is not None
    label = next(child for child in tip._tip.winfo_children() if isinstance(child, tk.Label))
    assert str(label.cget("background")).lower() == attached.colour("surface").lower()
    assert str(label.cget("foreground")).lower() == attached.colour("text").lower()
    tip.hide()


def test_image_box_set_enabled_mutes_the_placeholder(screen: tk.Tk) -> None:
    box = ImageBox(screen, value="")
    box.pack()
    screen.update()
    box.set_enabled(False)
    screen.update()
    assert box.enabled is False
    assert str(box.cget("state")) == "disabled"
    box.set_enabled(True)
    assert box.enabled is True
    assert str(box.cget("state")) == "normal"


def test_date_field_configure_state_disables_the_entry(screen: tk.Tk) -> None:
    field = DateField(screen, value=datetime.date(2024, 2, 10))
    field.pack()
    field.configure(state="disabled")
    assert str(field.entry.cget("state")) == "disabled"
    assert field.cget("state") == "disabled"
    field.configure(state="normal")
    assert str(field.entry.cget("state")) == "normal"


def test_disabled_month_calendar_does_not_change_month(screen: tk.Tk) -> None:
    calendar = MonthCalendar(screen, value=datetime.date(2024, 6, 15))
    calendar.pack()
    screen.update()
    calendar.set_enabled(False)
    shown = calendar._shown
    calendar._next.event_generate("<Button-1>")
    screen.update()
    assert calendar._shown == shown
    calendar.configure(state="disabled")
    assert calendar.enabled is False


def test_picker_configure_keeps_the_tk_query_protocol(screen: tk.Tk) -> None:
    calendar = MonthCalendar(screen, value=datetime.date(2024, 6, 15))
    field = DateField(screen, value=datetime.date(2024, 6, 15))
    for widget in (calendar, field):
        queried = widget.configure("width")
        assert isinstance(queried, tuple) and queried[0] == "width"
        state = widget.configure("state")
        assert isinstance(state, tuple) and state[0] == "state" and state[-1] == "normal"
        assert "state" in widget.keys()


def test_look_tokens_include_success_and_warning(screen: tk.Tk) -> None:
    palette = look.colours(screen)
    assert "success" in palette and "warning" in palette
    assert palette["success"].startswith("#") and palette["warning"].startswith("#")
