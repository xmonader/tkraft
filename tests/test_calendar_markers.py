"""Day markers of MonthCalendar: the store, the dots in every state and style, and the tips."""

from __future__ import annotations

import datetime
import tkinter as tk
from typing import Any

import pytest

from tkraft import look, paint, theme
from tkraft.pickers import DayMarker, MonthCalendar

D = datetime.date
DAY = D(2024, 2, 14)
RED, GREEN, BLUE = "#ff0000", "#00ff00", "#0000ff"


def show(root: tk.Tk, style: str | None = None, mode: str = "light", **options: Any) -> MonthCalendar:
    if style:
        theme.attach(root, {"style": style, "mode": mode})
    root.deiconify()
    options.setdefault("value", D(2024, 2, 10))
    calendar = MonthCalendar(root, **options)
    calendar.pack()
    root.update()
    return calendar


def cell(calendar: MonthCalendar, day: D) -> tk.Label:
    return calendar._cells[calendar._days.index(day)]


def pixels(calendar: MonthCalendar, day: D) -> list[list[str]]:
    image = str(cell(calendar, day).cget("image"))
    tk_ = calendar.tk
    wide, high = int(tk_.call("image", "width", image)), int(tk_.call("image", "height", image))
    return [["#{:02x}{:02x}{:02x}".format(*map(int, tk_.call(image, "get", x, y))) for x in range(wide)] for y in range(high)]


def has(calendar: MonthCalendar, day: D, colour: str) -> bool:
    return any(colour in row for row in pixels(calendar, day))


def near(first: str, second: str) -> bool:
    return all(abs(int(first[at:at + 2], 16) - int(second[at:at + 2], 16)) < 24 for at in (1, 3, 5))


def test_markers_are_added_read_removed_and_cleared(tk_root: tk.Tk) -> None:
    calendar = show(tk_root)
    first = calendar.add_marker(DAY, "danger", "Invoice due")
    calendar.add_marker("2024-02-14", GREEN)
    assert first == DayMarker("danger", "Invoice due")
    assert calendar.markers(DAY) == (first, DayMarker(GREEN))
    assert calendar.markers("2024-02-15") == () and list(calendar.marked()) == [DAY]
    assert calendar.remove_marker(DAY, first) is True and calendar.markers(DAY) == (DayMarker(GREEN),)
    assert calendar.remove_marker(DAY, first) is False
    assert calendar.remove_marker(DAY) is True and calendar.marked() == {} and calendar.remove_marker(DAY) is False
    calendar.set_markers({DAY: [BLUE, DayMarker(RED, "Trip")], "2024-02-20": "warning", D(2024, 2, 21): []})
    assert calendar.marked() == {DAY: (DayMarker(BLUE), DayMarker(RED, "Trip")), D(2024, 2, 20): (DayMarker("warning"),)}
    calendar.clear_markers()
    assert calendar.marked() == {}


def test_a_bad_marker_is_refused_and_changes_nothing(tk_root: tk.Tk) -> None:
    calendar = show(tk_root)
    calendar.add_marker(DAY, RED)
    for bad, word in (({"colour": "nonsense"}, "nonsense"), ({"colour": None}, "None"), ({"tip": 7}, "7")):
        with pytest.raises(ValueError, match=word):
            calendar.add_marker(DAY, **bad)
    with pytest.raises(ValueError, match="date"):
        calendar.add_marker(None)
    with pytest.raises(ValueError, match="nonsense"):
        calendar.set_markers({D(2024, 2, 1): BLUE, D(2024, 2, 2): ["nonsense"]})
    with pytest.raises(ValueError, match="markers"):
        calendar.set_markers([DAY])  # type: ignore[arg-type]
    assert calendar.marked() == {DAY: (DayMarker(RED),)}


def test_a_calendar_without_markers_looks_as_it_did(tk_root: tk.Tk) -> None:
    calendar = show(tk_root)
    before = [str(part.cget("image")) for part in calendar._cells]
    calendar.add_marker(DAY, RED)
    tk_root.update()
    assert has(calendar, DAY, RED) and str(cell(calendar, DAY).cget("image")) not in before
    calendar.clear_markers()
    tk_root.update()
    assert [str(part.cget("image")) for part in calendar._cells] == before


def test_up_to_three_dots_show_and_more_are_marked_with_a_plus(tk_root: tk.Tk) -> None:
    calendar = show(tk_root)
    fourth = "#ff00ff"
    for colour in (RED, GREEN, BLUE):
        calendar.add_marker(DAY, colour)
    three = pixels(calendar, DAY)
    assert all(has(calendar, DAY, colour) for colour in (RED, GREEN, BLUE))
    calendar.add_marker(DAY, fourth)
    assert not has(calendar, DAY, fourth)
    muted = look.colours(calendar)["text_muted"]
    assert has(calendar, DAY, muted) and not any(muted in row for row in three)
    # the dots are under the number, in the lower part of the cell
    rows = [y for y, row in enumerate(pixels(calendar, DAY)) if RED in row]
    assert min(rows) > len(three) * 0.6


@pytest.mark.parametrize(("style", "mode"), [("modern", "light"), ("modern", "dark"), ("win95", "light"), ("beos", "light")])
def test_dots_show_on_a_selected_today_and_disabled_day(tk_root: tk.Tk, style: str, mode: str) -> None:
    today = D.today()
    calendar = show(tk_root, style, mode, value=today)
    other = today.replace(day=1 if today.day != 1 else 2)
    calendar.add_marker(today, "accent")  # the same colour as the fill of the chosen day
    calendar.add_marker(other, RED)
    accent = look.colours(calendar)["accent"]
    text = look.colours(calendar)["accent_text"]
    chosen = pixels(calendar, today)
    lower = chosen[len(chosen) * 2 // 3:]
    assert any(near(colour, text) for row in lower for colour in row), "a rim keeps the dot apart from the fill"
    assert any(accent in row for row in lower)
    assert has(calendar, other, RED)
    calendar.value = other  # today, not chosen
    assert has(calendar, today, accent) and has(calendar, other, RED)
    calendar.configure(state="disabled")
    tk_root.update()
    faded = [look.blend(calendar, RED, fill, 0.55) for fill in (look.colours(calendar)[name] for name in ("surface", "surface_alt"))]
    assert not has(calendar, other, RED) and any(has(calendar, other, colour) for colour in faded)


def test_dots_follow_a_change_of_style(tk_root: tk.Tk) -> None:
    calendar = show(tk_root, "modern")
    calendar.add_marker(DAY, "danger")
    theme.attach(tk_root).set_style("win95")
    tk_root.update()
    assert has(calendar, DAY, look.colours(calendar)["danger"])


def test_the_tip_of_a_day_follows_the_pointer_and_the_keys(tk_root: tk.Tk) -> None:
    calendar = show(tk_root)
    calendar.add_marker(DAY, RED, "Invoice due")
    calendar.add_marker(DAY, BLUE)
    calendar.add_marker(DAY, GREEN, "Call Ada")
    tips = calendar._tips[calendar._days.index(DAY)]
    assert tips.text() == "Invoice due\nCall Ada"
    cell(calendar, DAY).event_generate("<Enter>")
    tips.show()
    assert tips._tip is not None
    cell(calendar, DAY).event_generate("<Leave>")
    tk_root.update()
    assert tips._tip is None
    calendar.value = DAY - datetime.timedelta(days=1)
    calendar.focus_force()
    tk_root.update()
    calendar.event_generate("<Key-Right>")
    tk_root.update()
    assert tips._job is not None, "the keyboard asks for the tip too"
    calendar.event_generate("<Key-Right>")
    tk_root.update()
    assert tips._job is None and tips._tip is None


def test_a_destroyed_calendar_with_a_tip_waiting_is_quiet(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: errors.append(error))
    calendar = show(tk_root, value=DAY - datetime.timedelta(days=1))
    calendar.add_marker(DAY, RED, "Tip")
    calendar.focus_force()
    tk_root.update()
    calendar.event_generate("<Key-Right>")
    calendar.destroy()
    tk_root.after(700, tk_root.quit)
    tk_root.mainloop()
    assert errors == []


def test_a_key_that_closes_the_calendar_leaves_no_tip_waiting(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: errors.append(error))
    calendar = show(tk_root)
    calendar.add_marker(calendar.cursor, RED, "Tip")
    tips = calendar._tips[calendar._days.index(calendar.cursor)]
    calendar.on_activate = lambda _day: calendar.destroy()
    calendar.focus_force()
    tk_root.update()
    calendar.event_generate("<Key-Return>")
    tk_root.update()
    assert not calendar.winfo_exists() and tips._job is None and errors == []


def ratio(widget: tk.Misc, first: str, second: str) -> float:
    return theme.contrast_ratio(*(look.hex_of(paint.rgb(widget, colour)) for colour in (first, second)))


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_given_colours_and_the_middle_of_a_range_are_seen_in_high_contrast(tk_root: tk.Tk, mode: str) -> None:
    calendar = show(tk_root, mode=mode, range_mode=True, value=(D(2024, 2, 5), D(2024, 2, 9)))
    theme.attach(tk_root, {"mode": mode, "contrast": "high"})
    faint = "#ffff00" if mode == "light" else "#000080"  # no contrast with the page as they are
    outside, inside = D(2024, 2, 20), D(2024, 2, 7)
    calendar.add_marker(outside, faint)
    calendar.add_marker(inside, faint)
    tk_root.update()
    palette = look.colours(calendar)
    page = palette["surface"]
    assert not has(calendar, outside, faint)
    dots = {colour for row in pixels(calendar, outside)[-10:] for colour in row}
    assert any(ratio(calendar, colour, page) >= 3 and colour != palette["text"] for colour in dots), dots
    middle = pixels(calendar, inside)
    fill = middle[len(middle) // 2][len(middle[0]) // 2]
    assert ratio(calendar, fill, page) >= 3, fill
    assert ratio(calendar, str(cell(calendar, inside).cget("foreground")), fill) >= 7
    rim = [colour for row in middle[-10:] for colour in row if ratio(calendar, colour, fill) >= 3]
    assert rim, "the dot does not stand out of the fill"
