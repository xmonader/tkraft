"""Time the heavy controls on real windows: DataGrid, Chart and CodeEditor.

Every timed step ends with the drawing done: the controls draw when Tk is idle, and ``update()`` runs that inside the
timed part. Work a control puts off by a fixed delay, such as the last touch to a chart, is not counted. After the
clock stops, each step checks its result, so a step that did nothing fails instead of timing nothing. Data comes from
a fixed seed, so repeated runs use the same records, points and lines.

Run it under a virtual display, as ``make bench`` does: ``xvfb-run -a python3 scripts/bench.py``.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
import tkinter as tk
import traceback
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tkraft import chart, codeview, grid  # noqa: E402

SEED = 20260101
GRID_ROWS = 100_000
CHART_POINTS = 100_000
APPEND_POINTS = 500
EDITOR_LINES = 20_000
SCROLL_STEPS = 200
TYPED_CHARACTERS = 100
DEFAULT_REPEATS = 3
MAX_SCALE = 100.0  # ten million records; far beyond it the data does not fit in memory
MIN_GRID_ROWS = 100  # more than a window shows
MIN_EDITOR_LINES = 200  # several screens, so that there is something to scroll however small the scale

COLUMNS = [
    {"key": "id", "heading": "Id", "type": "int"},
    {"key": "name", "heading": "Name"},
    {"key": "city", "heading": "City"},
    {"key": "amount", "heading": "Amount", "type": "float"},
]
CITIES = ["Paris", "Lyon", "Lille", "Nantes", "Cairo", "Quito", "Oslo", "Riga"]
FIRST_NAMES = ["Ada", "Ben", "Chen", "Dara", "Eli", "Fatima", "Gus", "Hana", "Ivo", "Jun"]
LAST_NAMES = ["Abbott", "Brandt", "Cruz", "Dominguez", "Eriksen", "Farouk", "Gomez", "Holm", "Ito", "Jansen"]
TYPED = ("total_value = counter + 1 " * 10)[:TYPED_CHARACTERS]
KEYSYMS = {" ": "space", "_": "underscore", "=": "equal", "+": "plus"}


def timed(root: tk.Tk, action: Callable[[], Any], check: Callable[[], None]) -> float:
    """Milliseconds for ``action`` plus the drawing it causes. ``check`` runs after the clock stops."""
    began = time.perf_counter()
    action()
    root.update()
    elapsed = (time.perf_counter() - began) * 1000
    check()
    return elapsed


def open_window() -> tk.Tk:
    root = tk.Tk()
    root.title("tkraft bench")
    root.geometry("1000x640+0+0")
    root.deiconify()
    for _ in range(500):
        root.update()
        if root.winfo_viewable():
            return root
        time.sleep(0.01)
    raise RuntimeError("the benchmark window never appeared on the screen")


def records(count: int, rng: random.Random) -> list[dict[str, Any]]:
    return [{"id": i, "name": f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}", "city": rng.choice(CITIES),
             "amount": round(rng.uniform(0, 10_000), 2)} for i in range(count)]


def python_source(lines: int, rng: random.Random) -> str:
    out: list[str] = []
    index = 0
    while len(out) < lines:
        out += [f"def compute_{index}(first, second):", f"    total = first * {rng.randint(1, 99)} + second", "    return total", ""]
        index += 1
    return "\n".join(out[:lines])


def scaled(full: int, scale: float) -> int:
    return max(1, round(full * scale))


# -- DataGrid --------------------------------------------------------------------------------------------------------

def grid_case(root: tk.Tk, scale: float, rng: random.Random) -> dict[str, float]:
    rows = records(max(MIN_GRID_ROWS, scaled(GRID_ROWS, scale)), rng)
    count = len(rows)
    step = max(1, count // 400)
    cheapest = min(rows, key=lambda row: row["amount"])
    lyon = sum(1 for row in rows if row["city"] == "Lyon")
    made: dict[str, grid.DataGrid] = {}

    def build() -> None:
        made["grid"] = view = grid.DataGrid(root, columns=COLUMNS, rows=rows)
        view.pack(fill="both", expand=True)

    def first_row_is(identifier: int) -> bool:
        return int(made["grid"].tree.set(made["grid"].tree.get_children("")[0], "id")) == identifier

    def check_built() -> None:
        assert made["grid"].view.count() == count and first_row_is(0), "the first draw shows row 0 at the top"

    def scroll() -> None:
        for position in range(1, SCROLL_STEPS + 1):
            made["grid"].scroll_to(position * step)
            root.update()

    def check_scrolled() -> None:
        last_page = count - made["grid"].visible_rows  # the grid stops at the last full page
        expected = min(SCROLL_STEPS * step, last_page)
        assert first_row_is(expected), f"the last scroll step should show row {expected} at the top"

    def sort() -> None:
        made["grid"].sort("amount")

    def check_sorted() -> None:
        view = made["grid"].view
        top = view.value(0, "amount")
        assert top == cheapest["amount"], f"sorted top amount is {top}, expected {cheapest['amount']}"
        shown_top = int(made["grid"].tree.set(made["grid"].tree.get_children("")[0], "id"))
        assert shown_top == view.value(0, "id"), "the top row on screen is not the top row of the sorted view"

    def filter_text() -> None:
        made["grid"].set_filter_text("city", "Lyon")

    def check_filtered() -> None:
        assert made["grid"].view.count() == lyon, f"filter kept {made['grid'].view.count()} rows, expected {lyon}"
        assert made["grid"].view.value(0, "city") == "Lyon", "the first row after the filter is not a Lyon row"

    result = {
        "grid.draw": timed(root, build, check=check_built),
        "grid.scroll": timed(root, scroll, check=check_scrolled),
        "grid.sort": timed(root, sort, check=check_sorted),
        "grid.filter": timed(root, filter_text, check=check_filtered),
    }
    made["grid"].destroy()
    return result


# -- Chart -----------------------------------------------------------------------------------------------------------

def chart_case(root: tk.Tk, scale: float, rng: random.Random) -> dict[str, float]:
    points = scaled(CHART_POINTS, scale)
    appended = scaled(APPEND_POINTS, scale)
    labels = list(range(points))
    values, level = [], 0.0
    for _ in range(points + appended):
        level += rng.uniform(-1, 1)
        values.append(round(level, 3))
    made: dict[str, chart.Chart] = {}

    def draw() -> None:
        made["chart"] = plot = chart.Chart(root, kind="line", width=900, height=420)
        plot.pack(fill="both", expand=True)
        plot.set_data(labels, {"Walk": values[:points]})

    def check_drawn() -> None:
        assert made["chart"].count == points, f"the chart holds {made['chart'].count} points, expected {points}"

    def append_all() -> None:
        for position in range(points, points + appended):
            made["chart"].append(position, {"Walk": values[position]})
            root.update()

    def check_appended() -> None:
        assert made["chart"].count == points + appended, f"the chart holds {made['chart'].count} points after appending"

    result = {"chart.draw": timed(root, draw, check=check_drawn)}
    result["chart.append"] = timed(root, append_all, check=check_appended)
    made["chart"].destroy()
    return result


# -- CodeEditor ------------------------------------------------------------------------------------------------------

def top_line(editor: codeview.CodeEditor) -> int:
    return int(editor.text.index("@0,0").split(".")[0])


def type_text(editor: codeview.CodeEditor, text: str) -> None:
    editor.text.focus_force()
    for character in text:
        editor.text.event_generate("<KeyPress>", keysym=KEYSYMS.get(character, character))
        editor.text.update()


def editor_case(root: tk.Tk, scale: float, rng: random.Random) -> dict[str, float]:
    source = python_source(max(MIN_EDITOR_LINES, scaled(EDITOR_LINES, scale)), rng)
    lines = source.count("\n") + 1
    step = max(1, lines // 800)
    made: dict[str, codeview.CodeEditor] = {}
    before: dict[str, Any] = {}

    def open_source() -> None:
        made["editor"] = editor = codeview.CodeEditor(root, value=source)
        editor.pack(fill="both", expand=True)

    def check_opened() -> None:
        editor = made["editor"]
        assert editor.line_count() == lines, f"the editor holds {editor.line_count()} lines, expected {lines}"
        assert editor.text.get("1.0", "1.end") == source.split("\n")[0], "the first line is not the first line of the source"

    def scroll() -> None:
        before["top"] = top_line(made["editor"])
        for _ in range(SCROLL_STEPS):
            made["editor"].text.yview_scroll(step, "units")
            root.update()

    def check_scrolled() -> None:
        moved = top_line(made["editor"])
        assert moved > before["top"], f"the top line stayed at {moved} after scrolling"

    def type_characters() -> None:
        editor = made["editor"]
        editor.text.mark_set("insert", "end-1c")
        before["length"] = len(editor.text.get("1.0", "end-1c"))
        type_text(editor, TYPED)

    def check_typed() -> None:
        editor = made["editor"]
        grown = len(editor.text.get("1.0", "end-1c")) - before["length"]
        assert grown == TYPED_CHARACTERS, f"the editor gained {grown} characters, expected {TYPED_CHARACTERS}"
        assert editor.text.get("insert-100c", "insert") == TYPED, "the typed characters are not the ones sent"

    result = {
        "editor.open": timed(root, open_source, check=check_opened),
        "editor.scroll": timed(root, scroll, check=check_scrolled),
        "editor.type": timed(root, type_characters, check=check_typed),
    }
    made["editor"].destroy()
    return result


# -- runner ----------------------------------------------------------------------------------------------------------

GROUPS: dict[str, Callable[[tk.Tk, float, random.Random], dict[str, float]]] = {
    "grid": grid_case,
    "chart": chart_case,
    "editor": editor_case,
}


def run_group(root: tk.Tk, group: str, scale: float, repeats: int) -> dict[str, list[float]]:
    samples: dict[str, list[float]] = {}
    for _ in range(repeats):
        for name, ms in GROUPS[group](root, scale, random.Random(SEED)).items():
            samples.setdefault(name, []).append(ms)
    return samples


def summarise(samples: dict[str, list[float]]) -> list[dict[str, Any]]:
    return [{"name": name, "median_ms": statistics.median(times), "slowest_ms": max(times),
             "samples_ms": times} for name, times in samples.items()]


def table(entries: Iterable[dict[str, Any]]) -> str:
    lines = [f"{'case':<16}{'median ms':>12}{'slowest ms':>14}"]
    for entry in entries:
        lines.append(f"{entry['name']:<16}{entry['median_ms']:>12.1f}{entry['slowest_ms']:>14.1f}")
    return "\n".join(lines)


def positive_scale(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"--scale needs a number, not {text!r}") from None
    if not 0 < value <= MAX_SCALE:
        raise argparse.ArgumentTypeError(f"--scale must be above 0 and at most {MAX_SCALE:g}, not {text!r}")
    return value


def unwritable(path: Path) -> str:
    """Why a file cannot be written there, or an empty text; found out before the run rather than after it."""
    existed = path.exists()
    try:
        path.open("a").close()
    except OSError as error:
        return error.strerror or str(error)
    if not existed:
        path.unlink()
    return ""


def parse(arguments: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Time DataGrid, Chart and CodeEditor on real windows.")
    parser.add_argument("--only", choices=sorted(GROUPS), metavar="NAME",
                        help="run one case: " + ", ".join(sorted(GROUPS)) + " (default: all)")
    parser.add_argument("--repeats", type=int, default=DEFAULT_REPEATS, help="runs of each case (default: %(default)s)")
    parser.add_argument("--scale", type=positive_scale, default=1.0,
                        help="size of the data, 1.0 for 100,000 records and 20,000 lines (default: %(default)s)")
    parser.add_argument("--json", metavar="FILE", help="also write the results to FILE as JSON")
    options = parser.parse_args(arguments)
    if options.repeats < 1:
        parser.error(f"--repeats must be 1 or more, not {options.repeats}")
    if options.json:
        if problem := unwritable(Path(options.json)):
            parser.error(f"--json cannot write {options.json}: {problem}")
    return options


def main(arguments: list[str] | None = None) -> int:
    options = parse(arguments)
    try:
        root = open_window()
    except tk.TclError as error:
        print(f"bench: no display ({error}); run it under xvfb as make bench does", file=sys.stderr)
        return 1
    entries: list[dict[str, Any]] = []
    failed = False
    try:
        for group in [options.only] if options.only else list(GROUPS):
            try:
                entries += summarise(run_group(root, group, options.scale, options.repeats))
            except Exception as error:
                failed = True
                print(f"bench: case {group!r} failed:", file=sys.stderr)
                traceback.print_exc()
                entries.append({"name": group, "error": f"{type(error).__name__}: {error}"})
    finally:
        root.destroy()
    timed_entries = [entry for entry in entries if "error" not in entry]
    print(table(timed_entries))
    if options.json:
        Path(options.json).write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
