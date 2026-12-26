"""Gantt: fitting the time axis to all tasks, and panning."""

from __future__ import annotations

import datetime
import tkinter as tk
from typing import Any

import pytest

from tkraft import gantt as gantts
from tkraft import look, theme
from tkraft.gantt import Gantt, Task

D = datetime.date
START = D(2026, 3, 2)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gantts, "today", lambda: D(2026, 12, 9))


def tasks(days: int) -> list[Task]:
    return [Task("a", "First", START, START + datetime.timedelta(days=2)),
            Task("b", "Last", START + datetime.timedelta(days=days - 3), START + datetime.timedelta(days=days - 1))]


def show(root: tk.Tk, found: list[Task], **options: Any) -> Gantt:
    root.deiconify()
    root.geometry("900x300+0+0")
    chart = Gantt(root, found, **options)
    chart.pack(fill="both", expand=True)
    root.update()
    chart.board.focus_force()
    root.update()
    return chart


def whole(chart: Gantt) -> bool:
    """Whether every bar lies inside the time area."""
    areas = [chart.bar_area(task.id) for task in chart.tasks]
    return all(area is not None and area[0] >= chart.names_width and area[2] <= chart.board.right() for area in areas)


@pytest.mark.parametrize(("days", "zoom"), [(10, "day"), (40, "week"), (120, "month")])
def test_fitting_takes_the_most_detailed_step_that_shows_everything(tk_root: tk.Tk, days: int, zoom: str) -> None:
    chart = show(tk_root, tasks(days), zoom="month" if zoom == "day" else "day", date="2030-01-01")
    assert not whole(chart)  # it starts somewhere else
    chart.zoom_to_fit()
    tk_root.update()
    assert chart.zoom == zoom and whole(chart)
    assert 0 <= (START - chart.first_day).days <= 3


def test_milestones_at_both_ends_are_whole_in_the_narrowest_step(tk_root: tk.Tk) -> None:
    chart = show(tk_root, [Task(1, "a", START, milestone=True), Task(2, "b", START + datetime.timedelta(days=130), milestone=True)])
    chart.zoom_to_fit()
    tk_root.update()
    assert chart.zoom == "month" and whole(chart)


def test_tasks_too_long_for_any_step_show_their_start(tk_root: tk.Tk) -> None:
    chart = show(tk_root, tasks(2000), date="2030-01-01")
    chart.zoom_to_fit()
    tk_root.update()
    assert chart.zoom == "month" and 0 <= (START - chart.first_day).days <= 3


def test_folded_tasks_count_and_no_tasks_change_nothing(tk_root: tk.Tk) -> None:
    chart = show(tk_root, [Task("g", "Group", START), *[Task(t.id, t.name, t.start, t.end, parent="g") for t in tasks(120)]])
    chart.collapse("g")
    chart.zoom_to_fit()
    assert chart.zoom == "month"
    chart.set_tasks([])
    chart.go_to("2030-01-01")
    chart.zoom_to_fit()
    assert chart.zoom == "month" and chart.first_day == D(2030, 1, 1)


def test_a_fit_asked_for_before_the_chart_is_shown_is_made_again_when_it_is(tk_root: tk.Tk) -> None:
    chart = Gantt(tk_root, tasks(40), width=200, height=200)  # asks for less room than it will get
    chart.board.configure(width=200)
    chart.zoom_to_fit()
    tk_root.deiconify()
    tk_root.geometry("900x300+0+0")
    chart.pack(fill="both", expand=True)
    tk_root.update()
    assert chart.zoom == "week" and whole(chart)


def test_a_later_choice_of_the_program_is_not_undone_by_a_waiting_fit(tk_root: tk.Tk) -> None:
    chart = Gantt(tk_root, tasks(10))
    chart.zoom_to_fit()
    chart.go_to("2030-01-01")
    chart.zoom = "month"
    tk_root.deiconify()
    chart.pack(fill="both", expand=True)
    tk_root.update()
    assert chart.zoom == "month" and chart.first_day == D(2030, 1, 1)


def test_f_fits_and_control_f_is_left_to_the_program(tk_root: tk.Tk) -> None:
    chart = show(tk_root, tasks(40))
    chart.board.event_generate("<Control-Key-f>")
    tk_root.update()
    assert chart.zoom == "day"
    chart.board.event_generate("<Key-f>")
    tk_root.update()
    assert chart.zoom == "week" and whole(chart)
    chart.zoom = "day"
    chart.configure(state="disabled")
    chart.board.event_generate("<Key-F>")
    tk_root.update()
    assert chart.zoom == "day"
    chart.zoom_to_fit()  # the program may still
    assert chart.zoom == "week"


def test_panning_moves_by_days_and_stops_at_the_ends(tk_root: tk.Tk) -> None:
    chart = show(tk_root, tasks(120), date=START)
    assert chart.pan(10) is True and chart.first_day == START + datetime.timedelta(days=10)
    assert chart.pan(-4) is True and chart.first_day == START + datetime.timedelta(days=6)
    assert chart.pan(0) is False
    assert chart.pan(10**400) is True and chart.first_day < D(2027, 6, 1)
    assert chart.pan(5) is False
    assert chart.pan(-(10**400)) is True and chart.first_day == START - datetime.timedelta(days=7)
    for bad in (1.5, "3", None, True):
        with pytest.raises(ValueError, match="days"):
            chart.pan(bad)  # type: ignore[arg-type]


def waiting(root: tk.Tk, found: list[Task]) -> Gantt:
    """A chart that was asked to fit before it was shown, with less room than it will get."""
    chart = Gantt(root, found, width=200, height=200)
    chart.board.configure(width=200)
    chart.zoom_to_fit()
    assert chart.board.fit_pending and chart.zoom == "month"
    return chart


def mapped(root: tk.Tk, chart: Gantt) -> None:
    root.deiconify()
    root.geometry("900x300+0+0")
    chart.pack(fill="both", expand=True)
    root.update()


@pytest.mark.parametrize("zoom", ["day", "month"])  # another one, and the present one
def test_setting_the_zoom_alone_cancels_a_waiting_fit(tk_root: tk.Tk, zoom: str) -> None:
    chart = waiting(tk_root, tasks(40))
    chart.zoom = zoom
    mapped(tk_root, chart)
    assert chart.zoom == zoom


def test_panning_alone_cancels_a_waiting_fit_even_when_nothing_moves(tk_root: tk.Tk) -> None:
    chart = waiting(tk_root, tasks(40))
    assert chart.pan(0) is False
    mapped(tk_root, chart)
    assert chart.zoom == "month"


def test_a_waiting_fit_ends_with_an_emptied_chart(tk_root: tk.Tk) -> None:
    chart = waiting(tk_root, tasks(40))
    chart.set_tasks([])
    mapped(tk_root, chart)
    assert not chart.board.fit_pending
    chart.set_tasks(tasks(10))
    tk_root.update()
    assert chart.zoom == "month"


def topmost_fill(chart: Gantt, x: int, y: int) -> str:
    """The colour of the rectangle that lies on top at a place, leaving out outlines and grid lines."""
    board = chart.board
    found = [item for item in board.find_overlapping(x, y, x, y)
             if board.type(item) == "rectangle" and board.itemcget(item, "fill") and "grid" not in board.gettags(item)]
    return str(board.itemcget(found[-1], "fill"))


@pytest.mark.parametrize("look_of", [{"contrast": "high", "mode": "light"}, {"contrast": "high", "mode": "dark"},
                                     {"style": "win95"}, {"style": "beos"}])
def test_the_marks_of_a_chosen_row_stand_apart_from_its_ground(tk_root: tk.Tk, look_of: dict[str, str]) -> None:
    app = theme.attach(tk_root, look_of)
    found = [Task("a", "Done", START, START + datetime.timedelta(days=2), progress=1.0),
             Task("m", "Roof on", START + datetime.timedelta(days=5), milestone=True, depends=("a",))]
    chart = show(tk_root, found, date=START)
    palette = app.palette()
    for key in ("a", "m"):
        chart.current = key
        tk_root.update()
        area = chart.bar_area(key)
        assert area is not None
        ground = topmost_fill(chart, area[2] + 60, (area[1] + area[3]) // 2)
        bar = look.style_colour(chart.board, "bar", palette["accent"])
        marks = [bar] if key == "a" else [palette["text" if look_of.get("style") else "accent"], palette["text_muted"]]
        for mark in marks:
            assert theme.contrast_ratio(mark, ground) >= 3, (key, mark, ground)


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_the_part_that_is_left_of_a_bar_has_an_edge_in_high_contrast(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    attached = theme.attach(tk_root, {"contrast": "high", "mode": mode})
    chart = Gantt(tk_root, [Task("a", "Design", datetime.date(2026, 1, 1), datetime.date(2026, 1, 9), progress=0.2)], date=datetime.date(2026, 1, 1))
    chart.pack(fill="both", expand=True)
    tk_root.deiconify()
    tk_root.update()
    edges = []
    monkeypatch.setattr(chart.board, "round_rect", lambda *_place, outline="", **_more: edges.append(outline))
    chart.board.redraw()
    ground = attached.palette()["surface"]
    assert edges and all(edge and theme.contrast_ratio(edge, ground) >= 3 for edge in edges)
