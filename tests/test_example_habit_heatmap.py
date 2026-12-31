"""The habit heatmap example: deterministic sample data, streaks, marking days, habits and years."""

import datetime
import runpy
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
EXAMPLE = EXAMPLES / "habit_heatmap.py"
D = datetime.date
TODAY = D(2026, 12, 31)


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


@pytest.fixture
def program() -> dict[str, Any]:
    return runpy.run_path(str(EXAMPLE), run_name="example")


@pytest.fixture
def app(tk_root: tk.Tk, program: dict[str, Any], errors: list[Any]) -> Any:
    made = program["HabitHeatmap"](tk_root, today=TODAY, year=2026)
    tk_root.deiconify()
    tk_root.update()
    return made


def figures(app: Any) -> dict[str, str]:
    return {key: card.value for key, card in app.cards.items()}


def expected(program: dict[str, Any], data: dict[D, float], end: D) -> dict[str, str]:
    return {
        "days": f"{len(data):,}",
        "current": f"{program['streak_ending'](set(data), end):,} days",
        "longest": f"{program['longest_streak'](set(data)):,} days",
        "sessions": f"{int(sum(data.values())):,}",
    }


def test_the_sample_data_and_streak_helpers_are_deterministic(program: dict[str, Any]) -> None:
    sample, longest, streak = program["sample_sessions"], program["longest_streak"], program["streak_ending"]
    first = sample("Read", 2026, TODAY)
    assert first == sample("Read", 2026, TODAY) and first != sample("Walk", 2026, TODAY)
    assert all(D(2026, 1, 1) <= day <= TODAY for day in first) and set(first.values()) <= {1.0, 2.0, 3.0}
    clipped = sample("Read", 2026, D(2026, 3, 1))
    assert clipped and max(clipped) <= D(2026, 3, 1) and all(clipped[day] == first[day] for day in clipped)
    assert sample("Read", 2027, TODAY) == {}

    days = {D(2025, 1, 1), D(2025, 1, 2), D(2025, 1, 3), D(2025, 1, 5), D(2025, 1, 6)}
    assert longest(days) == 3 and longest(set()) == 0
    assert streak(days, D(2025, 1, 6)) == 2 and streak(days, D(2025, 1, 5)) == 1
    assert streak(days, D(2025, 1, 4)) == 0 and streak(days, D(2025, 1, 1)) == 1


def test_the_window_shows_the_habit_year_and_its_figures(app: Any, program: dict[str, Any], tk_root: tk.Tk, errors: list[Any]) -> None:
    data = program["sample_sessions"]("Read", 2026, TODAY)
    assert app.habit == "Read" and app.year == 2026 and str(app.year_label.cget("text")) == "2026"
    assert app.heat.start == D(2026, 1, 1) and app.heat.end == D(2026, 12, 31) and app.heat.data == data
    assert figures(app) == expected(program, data, TODAY)
    assert "Choose a day" in str(app.detail.cget("text"))
    assert errors == []


def test_a_day_is_marked_and_unmarked_and_the_figures_follow(app: Any, program: dict[str, Any], tk_root: tk.Tk, errors: list[Any]) -> None:
    data = app.current_data()
    missing = next(day for day in (D(2026, 1, 1) + datetime.timedelta(days=n) for n in range(365)) if day not in data)
    done = app.toggle(missing)
    tk_root.update()
    assert done and data[missing] == 1.0 and app.heat.get(missing) == 1.0
    assert missing in app.current_data() and str(app.detail.cget("text")) == f"{missing.strftime('%A')} {missing.day} {missing.strftime('%B %Y')}: 1 session"
    assert figures(app) == expected(program, data, TODAY)
    assert app.toggle(missing) is False
    tk_root.update()
    assert missing not in data and app.heat.get(missing) is None and "not done" in str(app.detail.cget("text"))
    assert figures(app) == expected(program, data, TODAY)

    existing = next(day for day, value in data.items() if value >= 2)
    app.heat.on_activate(existing)  # what a double-click or Enter calls
    tk_root.update()
    assert existing not in data and app.heat.get(existing) is None and figures(app) == expected(program, data, TODAY)
    assert errors == []


def test_choosing_a_habit_and_a_year_changes_the_heatmap_and_keeps_each_one_apart(app: Any, program: dict[str, Any], tk_root: tk.Tk, errors: list[Any]) -> None:
    app.habit_group.value = "Walk"
    tk_root.update()
    walk = program["sample_sessions"]("Walk", 2026, TODAY)
    assert app.habit == "Walk" and app.heat.data == walk and figures(app) == expected(program, walk, TODAY)
    assert "Choose a day" in str(app.detail.cget("text"))
    day = next(day for day in (D(2026, 1, 1) + datetime.timedelta(days=n) for n in range(365)) if day not in walk)
    app.toggle(day)
    assert app.sessions[("Walk", 2026)][day] == 1.0 and len(app.sessions) == 2

    app.previous_button.invoke()
    tk_root.update()
    walk_2025 = program["sample_sessions"]("Walk", 2025, TODAY)
    assert app.year == 2025 and str(app.year_label.cget("text")) == "2025"
    assert app.heat.start == D(2025, 1, 1) and app.heat.end == D(2025, 12, 31) and app.heat.data == walk_2025
    assert figures(app) == expected(program, walk_2025, D(2025, 12, 31))
    other = next(day for day in (D(2025, 1, 1) + datetime.timedelta(days=n) for n in range(365)) if day not in walk_2025)
    app.toggle(other)
    assert other in app.sessions[("Walk", 2025)] and app.sessions[("Walk", 2025)][other] == 1.0

    app.next_button.invoke()
    tk_root.update()
    assert app.year == 2026 and app.heat.data == app.sessions[("Walk", 2026)] and app.sessions[("Walk", 2026)][day] == 1.0, "a change stays with its habit and year"

    app.habit_group.value = "Read"
    tk_root.update()
    assert app.habit == "Read" and app.heat.data == program["sample_sessions"]("Read", 2026, TODAY), "the other habit was not changed"
    app.next_button.invoke()
    tk_root.update()
    assert app.year == 2027 and app.heat.data == {} and figures(app)["current"] == "0 days" and figures(app)["days"] == "0"
    app.choose_habit("Nothing")
    assert app.habit == "Read"
    assert errors == []


def test_the_main_window_opens_on_this_year(run_example, program: dict[str, Any]) -> None:
    def use(root: tk.Tk) -> None:
        app = root.habits
        assert app.year == datetime.date.today().year and app.habit == "Read"
        end = min(app.today, D(app.year, 12, 31))
        assert app.heat.start.year == app.year and figures(app) == expected(program, app.current_data(), end)

    run_example("habit_heatmap", use)
