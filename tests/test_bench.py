"""The benchmark script: one case at a small size, the JSON it writes, and a name it does not know."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "scripts" / "bench.py"


def run_bench(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    return subprocess.run([sys.executable, str(BENCH), *arguments], cwd=ROOT, env=environment, text=True,
                          capture_output=True, timeout=240)


@pytest.fixture
def display(tk_root: tk.Tk) -> None:
    """The benchmark opens real windows, so the test needs a display. ``tk_root`` skips the test without one."""


def test_only_runs_one_case_at_a_small_size_and_writes_json(display: None, tmp_path: Path) -> None:
    report = tmp_path / "bench.json"
    done = run_bench("--only", "editor", "--scale", "0.01", "--repeats", "1", "--json", str(report))

    assert done.returncode == 0, done.stderr[-2000:]
    entries = json.loads(report.read_text(encoding="utf-8"))
    names = [entry["name"] for entry in entries]
    assert names == ["editor.open", "editor.scroll", "editor.type"]
    for entry in entries:
        assert entry["median_ms"] > 0, entry
        assert entry["slowest_ms"] >= entry["median_ms"], entry
        assert len(entry["samples_ms"]) == 1, entry
    assert "editor.open" in done.stdout and "median" in done.stdout


def test_every_case_name_appears_in_the_json_when_run_together(display: None, tmp_path: Path) -> None:
    report = tmp_path / "all.json"
    done = run_bench("--scale", "0.002", "--repeats", "1", "--json", str(report))

    assert done.returncode == 0, done.stderr[-2000:]
    names = {entry["name"] for entry in json.loads(report.read_text(encoding="utf-8"))}
    assert names == {"grid.draw", "grid.scroll", "grid.sort", "grid.filter",
                     "chart.draw", "chart.append", "editor.open", "editor.scroll", "editor.type"}


def test_an_unknown_name_fails_and_names_the_choices(tmp_path: Path) -> None:
    done = run_bench("--only", "nosuch", "--json", str(tmp_path / "never.json"))

    assert done.returncode != 0
    assert "nosuch" in done.stderr
    assert "grid" in done.stderr and "chart" in done.stderr and "editor" in done.stderr
    assert not (tmp_path / "never.json").exists()


def test_a_scale_that_is_not_positive_is_refused(tmp_path: Path) -> None:
    done = run_bench("--only", "editor", "--scale", "0", "--repeats", "1")

    assert done.returncode != 0
    assert "--scale" in done.stderr


@pytest.mark.parametrize("case", ["grid", "editor"])
def test_a_scale_too_small_to_fill_the_window_still_scrolls(display: None, case: str) -> None:
    done = run_bench("--only", case, "--scale", "0.0001", "--repeats", "1")

    assert done.returncode == 0, done.stderr[-2000:]


@pytest.mark.parametrize("scale", ["inf", "nan", "1e300"])
def test_a_scale_without_an_end_is_refused_in_words(scale: str) -> None:
    done = run_bench("--only", "editor", "--scale", scale, "--repeats", "1")

    assert done.returncode == 2
    assert "--scale must be" in done.stderr and "Traceback" not in done.stderr


def test_a_report_that_cannot_be_written_is_refused_before_the_run(tmp_path: Path) -> None:
    done = run_bench("--only", "editor", "--scale", "0.001", "--repeats", "1", "--json", str(tmp_path / "missing" / "a.json"))

    assert done.returncode == 2
    assert "--json cannot write" in done.stderr and "editor.open" not in done.stdout
