"""Gantt: the helpers, the tasks, what is drawn, the mouse, the keys, the states and the three styles."""

from __future__ import annotations

import datetime
import tkinter as tk
from typing import Any

import pytest

from tkraft import gantt as gantts
from tkraft import look, theme
from tkraft.gantt import Change, Gantt, Task, date_to_x, find_cycle, summary_span, x_to_date

D = datetime.date
MONDAY = D(2026, 12, 7)
TODAY = D(2026, 12, 9)
STYLES = ("win95", "beos")


def day(number: int) -> D:
    return D(2026, 12, number)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gantts, "today", lambda: TODAY)


def plan() -> list[Task]:
    return [
        Task("build", "Build", day(1), day(1)),
        Task("a", "Foundations", day(7), day(9), progress=0.5, parent="build"),
        Task("b", "Walls", day(10), day(15), parent="build", depends=("a",)),
        Task("m", "Roof on", day(17), milestone=True, depends=("b",)),
    ]


def show(root: tk.Tk, tasks: Any = None, width: int = 900, height: int = 400, style: str | None = None, **options: Any) -> Gantt:
    if style:
        theme.attach(root, {"style": style})
    root.deiconify()
    root.geometry(f"{width}x{height}+0+0")
    options.setdefault("date", MONDAY)
    made = Gantt(root, plan() if tasks is None else tasks, **options)
    made.pack(fill="both", expand=True)
    root.update()
    made.board.focus_force()
    root.update()
    return made


def send(chart: Gantt, sequence: str, x: float = 0, y: float = 0, **more: Any) -> None:
    chart.board.event_generate(sequence, x=round(x), y=round(y), **more)
    chart.update()


def key(chart: Gantt, keysym: str) -> None:
    chart.board.event_generate(f"<{keysym}>")
    chart.update()


def middle(chart: Gantt, task: Any) -> tuple[float, float]:
    area = chart.bar_area(task)
    assert area is not None
    return (area[0] + area[2]) / 2, (area[1] + area[3]) / 2


def drag(chart: Gantt, start: tuple[float, float], days: float, drop: bool = True) -> None:
    send(chart, "<Motion>", *start)
    send(chart, "<ButtonPress-1>", *start)
    end = start[0] + days * chart.day_width
    send(chart, "<B1-Motion>", end, start[1], state=0x100)
    if drop:
        send(chart, "<ButtonRelease-1>", end, start[1])


def dates(chart: Gantt, task: Any) -> tuple[D, D]:
    found = chart.get(task)
    return found.start, found.end


def items(chart: Gantt, tag: str) -> tuple[int, ...]:
    chart.update()
    return chart.board.find_withtag(tag)


def texts(chart: Gantt, tag: str) -> list[str]:
    return [chart.board.itemcget(item, "text") for item in items(chart, tag)]


def fills(chart: Gantt, tag: str) -> set[str]:
    board = chart.board
    return {board.itemcget(item, "fill") for item in items(chart, tag) if board.type(item) != "image"}


# -- helpers


def test_dates_and_places_turn_into_each_other() -> None:
    assert date_to_x(day(10), day(7), 30) == 90
    assert date_to_x(day(5), day(7), 30) == -60
    assert x_to_date(0, day(7), 30) == day(7)
    assert x_to_date(29.9, day(7), 30) == day(7)
    assert x_to_date(30, day(7), 30) == day(8)
    assert x_to_date(-1, day(7), 30) == day(6)
    assert x_to_date(1e12, day(7), 30) == D.max and x_to_date(-1e12, day(7), 30) == D.min
    with pytest.raises(ValueError, match="day_width"):
        x_to_date(1, day(7), 0)


def test_a_group_spans_its_children() -> None:
    assert summary_span([(day(10), day(12)), (day(7), day(8))]) == (day(7), day(12))
    assert summary_span([]) is None


def test_a_cycle_is_found_and_a_tree_is_not_one() -> None:
    assert find_cycle({"a": ["b", "c"], "b": ["c"], "c": []}) == []
    found = find_cycle({"a": ["b"], "b": ["c"], "c": ["a"]})
    assert found[0] == found[-1] and set(found) == {"a", "b", "c"}
    assert find_cycle({1: [1]}) == [1, 1]
    long = {number: [number + 1] for number in range(5000)}
    assert find_cycle(long) == []


@pytest.mark.parametrize("values, error", [
    (dict(id=None, name="x", start=day(1)), ValueError),
    (dict(id=1, name="x", start="2026-12-01"), TypeError),
    (dict(id=1, name="x", start=datetime.datetime(2026, 12, 1)), TypeError),
    (dict(id=1, name="x", start=day(3), end=day(2)), ValueError),
    (dict(id=1, name="x", start=day(3), progress=1.5), ValueError),
    (dict(id=1, name="x", start=day(3), progress=float("nan")), ValueError),
    (dict(id=1, name="x", start=day(3), end=day(4), milestone=True), ValueError),
    (dict(id=1, name="x", start=day(3), depends="a"), TypeError),
    (dict(id=[], name="x", start=day(3)), ValueError),
])
def test_bad_values_of_a_task_are_refused(values: dict[str, Any], error: type[Exception]) -> None:
    with pytest.raises(error):
        Task(**values)


@pytest.mark.parametrize("tasks, words", [
    ([Task(1, "a", day(1)), Task(1, "b", day(1))], "twice"),
    ([Task(1, "a", day(1), depends=(2,))], "unknown"),
    ([Task(1, "a", day(1), parent=2)], "unknown"),
    ([Task(1, "a", day(1), depends=(2,)), Task(2, "b", day(1), depends=(1,))], "cycle"),
    ([Task(1, "a", day(1), depends=(1,))], "cycle"),
    ([Task(1, "a", day(1), parent=2), Task(2, "b", day(1), parent=1)], "cycle"),
    ([Task(1, "g", day(1)), Task(2, "c", day(1), parent=1, depends=(1,))], "cycle"),
    ([Task(1, "g", day(1), depends=(3,)), Task(2, "c", day(1), parent=1), Task(3, "x", day(1), depends=(2,))], "cycle"),
    ([Task(1, "g", day(1), milestone=True), Task(2, "c", day(1), parent=1)], "milestone"),
    (["nothing"], "Task"),
])
def test_bad_sets_of_tasks_are_refused_and_change_nothing(tk_root: tk.Tk, tasks: list[Any], words: str) -> None:
    chart = show(tk_root)
    with pytest.raises(ValueError, match=words):
        chart.set_tasks(tasks)
    assert [task.id for task in chart.tasks] == ["build", "a", "b", "m"]


@pytest.mark.parametrize("options, words", [
    (dict(zoom="year"), "zoom"), (dict(state="off"), "state"), (dict(first_weekday=7), "weekday"), (dict(names_width=-1), "names_width"),
    (dict(on_change=3), "on_change"), (dict(date="soon"), "date"), (dict(variable="x"), "variable"), (dict(work_days=(9,)), "work_days"),
])
def test_bad_options_are_refused(tk_root: tk.Tk, options: dict[str, Any], words: str) -> None:
    with pytest.raises(ValueError, match=words):
        Gantt(tk_root, **options)


# -- tasks and rows


def test_tasks_can_be_added_replaced_and_removed(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    chart.add(Task("n", "New", day(20), depends=("m",)))
    assert chart.get("n").end == day(20)
    with pytest.raises(ValueError, match="twice"):
        chart.add(Task("n", "Again", day(20)))
    chart.replace(Task("n", "Renamed", day(21)))
    assert chart.get("n").name == "Renamed"
    with pytest.raises(ValueError, match="unknown"):
        chart.replace(Task("zz", "x", day(1)))
    with pytest.raises(ValueError, match="cycle"):
        chart.replace(Task("a", "Foundations", day(7), day(9), parent="build", depends=("b",)))
    assert chart.get("a").depends == ()
    chart.current = "b"
    chart.remove("build")
    assert [task.id for task in chart.tasks] == ["m", "n"] and chart.get("m").depends == () and chart.current is None
    with pytest.raises(ValueError, match="unknown"):
        chart.remove("build")


def test_a_group_shows_the_span_and_progress_of_its_children_and_folds(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    assert chart.span("build") == (day(7), day(15))
    assert chart.progress("build") == pytest.approx(1.5 / 9)
    assert chart.visible_ids() == ["build", "a", "b", "m"] and texts(chart, "name") == ["Build", "Foundations", "Walls", "Roof on"]
    chart.current = "b"
    chart.collapse("build")
    assert chart.visible_ids() == ["build", "m"] and chart.current == "build" and chart.is_collapsed("build")
    assert chart.bar_area("a") is None and texts(chart, "name") == ["Build", "Roof on"]
    assert len(items(chart, "arrow")) > 0, "the arrow from the hidden task starts at its group"
    chart.expand("build")
    assert chart.visible_ids() == ["build", "a", "b", "m"]
    chart.current = "a"
    chart.collapse("build")
    chart.current = "a"
    assert not chart.is_collapsed("build"), "choosing a hidden task unfolds its group"


def test_bars_stand_under_their_days_and_a_milestone_is_a_diamond(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    assert chart.day_width == 30
    a, b, m = chart.bar_area("a"), chart.bar_area("b"), chart.bar_area("m")
    assert a[2] - a[0] == 3 * 30 and b[2] - b[0] == 6 * 30 and b[0] == a[2] and a[1] < b[1]
    assert m[2] - m[0] == m[3] - m[1] and (m[0] + m[2]) / 2 == b[0] + (17 - 10) * 30 + 15
    assert len(items(chart, "diamond")) == 1 and len(items(chart, "summary")) > 0
    assert a[0] == chart.names_width


def test_only_what_is_on_show_is_drawn(tk_root: tk.Tk) -> None:
    chart = show(tk_root, [Task(number, f"T{number}", day(7), day(8)) for number in range(2000)])
    assert 5 < len(texts(chart, "name")) < 20
    assert len(chart.board.find_all()) < 400
    assert chart.bar_area(1500) is None
    chart.see(1500)
    chart.update()
    assert "T1500" in texts(chart, "name") and chart.bar_area(1500) is not None


@pytest.mark.parametrize("zoom, width, upper, lower", [
    ("day", 30, "December 2026", "8"), ("week", 14, "December 2026", "W50"), ("month", 4, "2026", "Dec"),
])
def test_the_heading_follows_the_zoom(tk_root: tk.Tk, zoom: str, width: int, upper: str, lower: str) -> None:
    chart = show(tk_root, zoom=zoom)
    assert chart.day_width == width
    assert upper in texts(chart, "upper") and lower in texts(chart, "lower")
    chart.zoom = "month" if zoom != "month" else "day"
    assert lower not in texts(chart, "lower") or zoom == "day"
    assert chart.first_day == MONDAY, "the same day stays at the left edge"


def test_today_has_a_line_and_weekends_are_shaded(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    (line,) = items(chart, "today")
    assert chart.board.coords(line)[0] == chart.names_width + 2 * 30 + 15
    lefts = sorted(chart.board.coords(item)[0] for item in items(chart, "weekend"))
    assert lefts[0] == chart.names_width + 5 * 30, "Saturday the 12th"
    assert lefts[1] - lefts[0] == 30 and lefts[2] - lefts[0] == 7 * 30
    chart.go_to(D(2027, 6, 1))
    assert items(chart, "today") == ()


def test_a_late_start_turns_the_arrow_red(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    danger = look.colours(chart)["danger"]
    assert danger not in fills(chart, "arrow")
    chart.replace(Task("b", "Walls", day(8), day(15), parent="build", depends=("a",)))
    assert danger in fills(chart, "arrow")


# -- the mouse


def test_dragging_a_bar_moves_the_task_by_whole_days(tk_root: tk.Tk) -> None:
    seen: list[Change] = []
    chart = show(tk_root, on_change=seen.append)
    events: list[Any] = []
    chart.bind("<<TaskChanged>>", lambda _event: events.append(chart.last_change))
    drag(chart, middle(chart, "b"), 2.4, drop=False)
    assert dates(chart, "b") == (day(10), day(15)) and items(chart, "ghost"), "nothing changes before the drop"
    send(chart, "<ButtonRelease-1>", middle(chart, "b")[0] + 2.4 * 30, middle(chart, "b")[1])
    assert dates(chart, "b") == (day(12), day(17))
    assert seen == [Change("b", "move", day(10), day(15), day(12), day(17))] and events == seen
    assert items(chart, "ghost") == () and chart.current == "b"


def test_dragging_an_end_changes_the_length_and_never_below_one_day(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    left, top, right, bottom = chart.bar_area("b")
    send(chart, "<Motion>", right - 2, (top + bottom) / 2)
    assert str(chart.board.cget("cursor")) == "sb_h_double_arrow"
    drag(chart, (right - 2, (top + bottom) / 2), 2)
    assert dates(chart, "b") == (day(10), day(17))
    left, top, right, bottom = chart.bar_area("b")
    drag(chart, (left + 2, (top + bottom) / 2), 30)
    assert dates(chart, "b") == (day(17), day(17))


def test_a_refused_change_leaves_the_task_alone(tk_root: tk.Tk) -> None:
    events: list[int] = []
    chart = show(tk_root, on_change=lambda change: False)
    chart.bind("<<TaskChanged>>", lambda _event: events.append(1))
    drag(chart, middle(chart, "b"), 3)
    assert dates(chart, "b") == (day(10), day(15)) and events == [] and chart.last_change is None


def test_a_task_that_the_program_changes_in_the_callback_stays_as_it_made_it(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    chart.on_change = lambda change: chart.replace(Task("b", "Walls", day(20), day(21), parent="build"))
    drag(chart, middle(chart, "b"), 3)
    assert dates(chart, "b") == (day(20), day(21))


def test_escape_cancels_a_drag(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    drag(chart, middle(chart, "b"), 3, drop=False)
    key(chart, "Escape")
    send(chart, "<ButtonRelease-1>", *middle(chart, "b"))
    assert dates(chart, "b") == (day(10), day(15)) and items(chart, "ghost") == ()


def test_a_click_that_shakes_a_little_is_not_a_drag(tk_root: tk.Tk) -> None:
    chart = show(tk_root, zoom="month")
    x, y = middle(chart, "b")
    send(chart, "<ButtonPress-1>", x, y)
    send(chart, "<B1-Motion>", x + 3, y)
    send(chart, "<ButtonRelease-1>", x + 3, y)
    assert dates(chart, "b") == (day(10), day(15)) and chart.current == "b"


def test_a_group_and_a_task_that_is_not_editable_do_not_move(tk_root: tk.Tk) -> None:
    chart = show(tk_root, plan() + [Task("f", "Fixed", day(8), day(9), editable=False)])
    drag(chart, middle(chart, "build"), 3)
    drag(chart, middle(chart, "f"), 3)
    assert chart.span("build") == (day(7), day(15)) and dates(chart, "f") == (day(8), day(9))


def test_a_milestone_moves_but_has_no_length(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    left, top, right, bottom = chart.bar_area("m")
    drag(chart, (right - 1, (top + bottom) / 2), 1)
    assert dates(chart, "m") == (day(18), day(18))


def test_clicks_choose_fold_and_open(tk_root: tk.Tk) -> None:
    chosen: list[Any] = []
    opened: list[Any] = []
    chart = show(tk_root, on_select=lambda task: chosen.append(task and task.id), on_open=lambda task: opened.append(task.id))
    heard: list[int] = []
    chart.bind("<<TaskSelected>>", lambda _event: heard.append(1))
    left, top, right, bottom = chart.name_area("b")
    send(chart, "<ButtonPress-1>", left + 90, (top + bottom) / 2)
    send(chart, "<ButtonRelease-1>", left + 90, (top + bottom) / 2)
    assert chart.current == "b" and chosen == ["b"] and heard == [1]
    send(chart, "<ButtonPress-1>", left + 90, (top + bottom) / 2)
    send(chart, "<ButtonRelease-1>", left + 90, (top + bottom) / 2)
    assert opened == ["b"]
    left, top, right, bottom = chart.name_area("build")
    send(chart, "<ButtonPress-1>", left + 10, (top + bottom) / 2, time=100000)
    assert chart.is_collapsed("build")


def test_the_divider_is_dragged_within_limits(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    send(chart, "<Motion>", chart.names_width, 200)
    assert str(chart.board.cget("cursor")) == "sb_h_double_arrow"
    for target, wanted in ((300, 300), (5, 80), (5000, chart.board.winfo_width() - 120)):
        send(chart, "<ButtonPress-1>", chart.names_width, 200, time=target * 100)
        send(chart, "<B1-Motion>", target, 200, state=0x100)
        send(chart, "<ButtonRelease-1>", target, 200)
        assert chart.names_width == wanted


def test_the_wheel_and_the_bars_scroll_and_control_zooms(tk_root: tk.Tk) -> None:
    chart = show(tk_root, [Task(number, f"T{number}", day(7 + number % 5), day(20)) for number in range(60)])
    send(chart, "<Button-5>", 400, 200)
    assert texts(chart, "name")[0] != "T0"
    send(chart, "<Shift-Button-5>", 400, 200)
    assert chart.first_day > MONDAY
    chart.board.yview("moveto", "0")
    chart.board.xview("moveto", "0")
    chart.update()
    assert texts(chart, "name")[0] == "T0" and chart.first_day < MONDAY
    send(chart, "<Control-Button-5>", 400, 200)
    assert chart.zoom == "week"
    send(chart, "<Control-Button-4>", 400, 200)
    assert chart.zoom == "day"


# -- keys and the variable


def test_up_and_down_choose_and_left_and_right_move(tk_root: tk.Tk) -> None:
    seen: list[Change] = []
    chart = show(tk_root, on_change=seen.append)
    key(chart, "Down")
    assert chart.current == "build"
    key(chart, "Down")
    key(chart, "Down")
    assert chart.current == "b"
    key(chart, "Right")
    assert dates(chart, "b") == (day(11), day(16))
    key(chart, "Left")
    key(chart, "Left")
    assert dates(chart, "b") == (day(9), day(14))
    key(chart, "Shift-Right")
    assert dates(chart, "b") == (day(9), day(15))
    for _ in range(9):
        key(chart, "Shift-Left")
    assert dates(chart, "b") == (day(9), day(9))
    assert [change.kind for change in seen[:4]] == ["move", "move", "move", "end"] and len(seen) == 10
    key(chart, "Up")
    assert chart.current == "a"
    key(chart, "End")
    assert chart.current == "m"
    key(chart, "Shift-Right")
    assert dates(chart, "m") == (day(17), day(17))
    key(chart, "Home")
    assert chart.current == "build"


def test_keys_fold_a_group_open_a_task_and_zoom(tk_root: tk.Tk) -> None:
    opened: list[Any] = []
    chart = show(tk_root, on_open=lambda task: opened.append(task.id))
    chart.current = "build"
    key(chart, "Left")
    assert chart.is_collapsed("build")
    key(chart, "Right")
    assert not chart.is_collapsed("build")
    key(chart, "space")
    assert chart.is_collapsed("build")
    key(chart, "Return")
    assert opened == ["build"]
    key(chart, "minus")
    assert chart.zoom == "week"
    key(chart, "plus")
    assert chart.zoom == "day"


def test_a_moved_task_stays_on_show(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    chart.current = "b"
    for _ in range(30):
        key(chart, "Right")
    left, _top, right, _bottom = chart.bar_area("b")
    assert left >= chart.names_width and right <= chart.board.winfo_width()


def test_the_ends_of_the_calendar_do_not_fail(tk_root: tk.Tk) -> None:
    chart = show(tk_root, [Task(1, "last", D.max), Task(2, "first", D.min)], date=D.max)
    chart.current = 1
    key(chart, "Right")
    key(chart, "Shift-Right")
    assert dates(chart, 1) == (D.max, D.max)
    for zoom in ("week", "month"):
        chart.zoom = zoom
        chart.go_to(D.min)
        chart.update()
        chart.go_to(D.max)
        chart.update()
    assert texts(chart, "lower")


def test_the_variable_holds_the_chosen_task_both_ways(tk_root: tk.Tk) -> None:
    variable = tk.StringVar(tk_root, "a")
    chart = show(tk_root, variable=variable)
    assert chart.current == "a"
    key(chart, "Down")
    assert variable.get() == "b"
    variable.set("m")
    assert chart.current == "m"
    variable.set("nothing")
    assert chart.current is None and variable.get() == "nothing"
    chart.current = "b"
    chart.remove("b")
    assert variable.get() == ""


def test_readonly_looks_and_chooses_but_does_not_change(tk_root: tk.Tk) -> None:
    opened: list[Any] = []
    chart = show(tk_root, state="readonly", on_open=lambda task: opened.append(task.id))
    drag(chart, middle(chart, "b"), 3)
    assert chart.current == "b"
    key(chart, "Right")
    key(chart, "Shift-Right")
    key(chart, "Return")
    assert dates(chart, "b") == (day(10), day(15)) and opened == ["b"]
    assert chart.first_day > MONDAY, "the arrows scroll when they cannot move"


def test_disabled_ignores_the_mouse_and_the_keys(tk_root: tk.Tk) -> None:
    chart = show(tk_root, state="disabled")
    drag(chart, middle(chart, "b"), 3)
    key(chart, "Down")
    send(chart, "<Button-5>", 400, 200)
    send(chart, "<ButtonPress-1>", chart.name_area("build")[0] + 10, (chart.name_area("build")[1] + chart.name_area("build")[3]) / 2)
    assert chart.current is None and dates(chart, "b") == (day(10), day(15)) and not chart.is_collapsed("build")
    assert str(chart.board.cget("takefocus")) == "0" and chart.cget("state") == "disabled"
    assert fills(chart, "name") == {look.colours(chart)["text_disabled"]}
    chart.configure(state="normal")
    key(chart, "Down")
    assert chart.current == "build"


def test_disabling_during_a_drag_drops_it(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    drag(chart, middle(chart, "b"), 3, drop=False)
    chart.configure(state="disabled")
    send(chart, "<ButtonRelease-1>", *middle(chart, "b"))
    assert dates(chart, "b") == (day(10), day(15)) and items(chart, "ghost") == ()


def test_the_chart_can_be_destroyed_and_redrawn_when_empty(tk_root: tk.Tk) -> None:
    chart = show(tk_root, [])
    assert texts(chart, "name") == [] and texts(chart, "lower")
    key(chart, "Down")
    key(chart, "Right")
    assert chart.current is None
    chart.set_tasks(plan())
    assert texts(chart, "name")
    chart.destroy()
    tk_root.update()


# -- the styles


def drawn(root: tk.Tk, chart: Gantt) -> set[tuple[str, str, str]]:
    """Fill, outline and relief of every box the chart draws now."""
    chart.update()
    root.__dict__.setdefault("_tkrad_paint", {}).clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    chart.board.redraw()
    return {(k[4], k[5], k[-3]) for k in root.__dict__["_tkrad_paint"] if k[0] == "box"}


@pytest.mark.parametrize("style", STYLES)
def test_in_a_classic_style_bars_are_grey_buttons_and_nothing_lights_up(tk_root: tk.Tk, style: str) -> None:
    chart = show(tk_root, style=style)
    p = look.colours(chart)
    found = drawn(tk_root, chart)
    assert (p["window"], "", "raised") in found
    assert not any(fill == p["accent_soft"] for fill, _outline, _relief in found)
    before = [(chart.board.type(item), chart.board.coords(item)) for item in chart.board.find_all()]
    send(chart, "<Motion>", *middle(chart, "a"))
    send(chart, "<Motion>", 20, chart.name_area("b")[1] + 5)
    assert [(chart.board.type(item), chart.board.coords(item)) for item in chart.board.find_all()] == before
    assert items(chart, "hover") == ()
    chart.current = "a"  # a redraw, with the pointer still over another row
    assert items(chart, "hover") == ()
    assert fills(chart, "chosen") == {look.chosen(chart.board, p, True)[0]}
    focus = look.style_colour(chart, "focus", p["accent"])
    assert any(outline == focus for _fill, outline, _relief in drawn(tk_root, chart))
    drag(chart, middle(chart, "b"), 1, drop=False)
    assert (p["window"], "", "pressed") in drawn(tk_root, chart)


@pytest.mark.parametrize("style", STYLES)
def test_in_a_classic_style_weekends_differ_and_the_progress_is_the_bar_colour(tk_root: tk.Tk, style: str) -> None:
    chart = show(tk_root, style=style)
    p = look.colours(chart)
    assert fills(chart, "weekend") == {p["surface_alt"]} and p["surface_alt"] != p["surface"]
    assert fills(chart, "progress") == {look.style_colour(chart, "bar", p["accent"])}


def test_the_modern_style_lights_the_row_under_the_pointer_and_follows_the_theme(tk_root: tk.Tk) -> None:
    chart = show(tk_root, style="modern")
    send(chart, "<Motion>", 20, chart.name_area("b")[1] + 5)
    assert fills(chart, "hover") == {look.colours(chart)["hover"]}
    assert sorted(chart.board.coords(item)[0] for item in items(chart, "hover")) == [0, chart.names_width], "the name and the time of the row"
    theme.get(tk_root).set_style("win95")
    tk_root.update()
    assert (look.colours(chart)["window"], "", "raised") in drawn(tk_root, chart)


def test_a_callback_may_remove_the_task_or_destroy_the_chart(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[BaseException] = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda _kind, error, _trace: errors.append(error))
    chart = show(tk_root)
    chart.on_select = lambda task: task and chart.remove(task.id)
    send(chart, "<ButtonPress-1>", *middle(chart, "b"))
    assert [task.id for task in chart.tasks] == ["build", "a", "m"] and errors == []
    chart.on_select = None
    chart.current = "a"
    chart.on_change = lambda change: chart.destroy()
    chart.board.event_generate("<Right>")
    tk_root.update()
    assert errors == []


def test_the_view_starts_at_the_first_task_and_then_stays_put(tk_root: tk.Tk) -> None:
    chart = show(tk_root, [], date=None)
    assert chart.first_day == day(7), "two days before today"
    chart.set_tasks([Task("a", "Foundations", day(7), day(9))])
    chart.update()
    assert chart.first_day == day(5)
    chart.add(Task("early", "Early", day(1)))
    chart.update()
    assert chart.first_day == day(5)


# -- reviewed defects


def test_a_groups_own_dates_do_not_move_the_first_view(tk_root: tk.Tk) -> None:
    chart = show(tk_root, [Task("p", "P", D(2020, 1, 1)), Task("a", "A", day(7), day(9), parent="p")], date=None)
    assert chart.first_day == day(5)
    assert chart.bar_area("a")[0] < chart.board.winfo_width()


def test_a_drag_follows_the_view_when_it_scrolls_under_the_pointer(tk_root: tk.Tk) -> None:
    chart = show(tk_root)
    x, y = middle(chart, "b")
    send(chart, "<ButtonPress-1>", x, y)
    send(chart, "<B1-Motion>", x + 30, y, state=0x100)
    for _ in range(5):
        send(chart, "<Shift-Button-5>", x + 30, y)
    scrolled = (chart.first_day - MONDAY).days
    assert scrolled > 0
    words = [chart.board.itemcget(item, "text") for item in items(chart, "ghost") if chart.board.type(item) == "text"]
    assert words == [f"{11 + scrolled} Dec \u2013 {16 + scrolled} Dec"], "the ghost moved with the view"
    send(chart, "<B1-Motion>", x + 31, y, state=0x100)
    send(chart, "<ButtonRelease-1>", x + 31, y)
    assert dates(chart, "b") == (day(11 + scrolled), day(16 + scrolled))


def test_closing_the_application_in_on_change_during_a_drag_is_quiet(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[BaseException] = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda _kind, error, _trace: errors.append(error))
    chart = show(tk_root)
    chart.on_change = lambda change: tk_root.destroy()
    x, y = middle(chart, "b")
    chart.board.event_generate("<ButtonPress-1>", x=round(x), y=round(y))
    chart.board.event_generate("<B1-Motion>", x=round(x) + 60, y=round(y), state=0x100)
    chart.board.event_generate("<ButtonRelease-1>", x=round(x) + 60, y=round(y))
    assert errors == []


@pytest.mark.parametrize("add", [False, True])
def test_the_variable_may_name_a_task_that_arrives_later(tk_root: tk.Tk, add: bool) -> None:
    variable = tk.StringVar(tk_root, "a")
    chosen: list[Any] = []
    chart = show(tk_root, [], variable=variable, on_select=lambda task: chosen.append(task.id))
    task = Task("a", "A", day(7))
    if add:
        chart.add(task)
    else:
        chart.set_tasks([task])
    assert chart.current == "a" and chosen == ["a"] and variable.get() == "a"


@pytest.mark.parametrize("keysym", ["t", "T"])
def test_t_goes_to_today_with_or_without_shift(tk_root: tk.Tk, keysym: str) -> None:
    chart = show(tk_root, date=D(2027, 3, 1))
    chart.board.event_generate("<Key>", keysym=keysym)
    chart.update()
    assert chart.first_day == TODAY


@pytest.mark.parametrize("sequence", ["<Control-t>", "<Alt-t>", "<Control-T>"])
def test_t_with_control_or_alt_is_left_to_the_application(tk_root: tk.Tk, sequence: str) -> None:
    chart = show(tk_root, date=D(2027, 3, 1))
    seen: list[str] = []
    tk_root.bind(sequence, lambda _event: seen.append(sequence))
    chart.board.event_generate(sequence)
    chart.update()
    assert seen == [sequence] and chart.first_day == D(2027, 3, 1)


@pytest.mark.parametrize("change", [lambda chart: chart.set_tasks(plan()), lambda chart: chart.expand("build")], ids=["set_tasks", "expand"])
def test_a_change_of_the_rows_drops_a_drag(tk_root: tk.Tk, change: Any) -> None:
    chart = show(tk_root)
    chart.add(Task("g", "Group", day(1)))
    chart.add(Task("c", "Child", day(8), parent="g"))
    chart.collapse("build")
    drag(chart, middle(chart, "m"), 3, drop=False)
    assert items(chart, "ghost")
    change(chart)
    chart.update()
    assert items(chart, "ghost") == ()
    send(chart, "<ButtonRelease-1>", 400, 100)
    assert dates(chart, "m") == (day(17), day(17))


def test_zooming_an_empty_chart_keeps_the_day_at_the_left(tk_root: tk.Tk) -> None:
    chart = show(tk_root, [], date=None)
    chart.zoom = "week"
    chart.set_tasks([Task("a", "A", D(2027, 5, 1))])
    chart.update()
    assert chart.first_day == day(7)


@pytest.mark.parametrize("tasks", [
    [Task("m", "M", day(9), milestone=True), Task("b", "B", day(9), day(12), depends=("m",))],
    [Task("a", "A", day(7), day(9)), Task("m", "M", day(9), milestone=True, depends=("a",))],
], ids=["task-after", "milestone-after"])
def test_a_milestone_on_the_shared_day_is_not_late(tk_root: tk.Tk, tasks: list[Task]) -> None:
    chart = show(tk_root, tasks)
    assert items(chart, "arrow") and look.colours(chart)["danger"] not in fills(chart, "arrow")


def test_the_today_line_moves_at_midnight_and_the_timer_ends_with_the_chart(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gantts, "TICK_MS", 10)
    chart = show(tk_root)

    def line() -> float:
        chart.after(60)
        chart.update()
        return chart.board.coords(chart.board.find_withtag("today")[0])[0]

    before = line()
    monkeypatch.setattr(gantts, "today", lambda: day(10))
    assert line() == before + chart.day_width
    chart.destroy()
    tk_root.update_idletasks()
    assert not tk_root.tk.call("after", "info")
