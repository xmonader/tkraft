"""Run every test file in a process and on a virtual display of its own, several at a time.

A file with many tests is split into parts that run side by side. A file that hangs is stopped and reported by name instead of holding up the others. Without
``xvfb-run`` the files share the real display, so they run one after another.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PART = 20
NO_TESTS = 5  # pytest's exit code when a file holds none
running: set[subprocess.Popen[str]] = set()


def parts_of(path: Path) -> list[list[str]]:
    """The file as pytest arguments, in parts of at most ``PART`` test functions (or classes).

    A file of slow tests asks for smaller parts with a line such as ``TESTS_PER_PART = 1``."""
    body = ast.parse(path.read_text(encoding="utf-8")).body
    most = next((node.value.value for node in body if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                 and getattr(node.targets[0], "id", "") == "TESTS_PER_PART"), PART)
    names = [node.name for node in body
             if (isinstance(node, ast.FunctionDef) and node.name.startswith("test")) or (isinstance(node, ast.ClassDef) and node.name.startswith("Test"))]
    if len(names) <= most:
        return [[str(path)]]
    count = -(-len(names) // most)
    return [[f"{path}::{name}" for name in names[start::count]] for start in range(count)]


def run_part(arguments: list[str], limit: float) -> tuple[Path, int, float, str]:
    path = Path(arguments[0].split("::")[0])
    display = shutil.which("xvfb-run")
    command = [*([display, "-a"] if display else []), sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
               "-o", f"faulthandler_timeout={limit * 0.8:.0f}", *arguments]
    paths = [str(ROOT / "src"), os.environ.get("PYTHONPATH", "")]
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join(item for item in paths if item)}
    began = time.monotonic()
    process = subprocess.Popen(command, cwd=ROOT, env=environment, text=True, errors="replace",
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    running.add(process)
    try:
        output, _ = process.communicate(timeout=limit)
        code = process.returncode
        if display and code == 0 and "Tk display unavailable" in output:
            code = 1  # the virtual display did not start: the tests were skipped, not passed
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)  # xvfb-run, its X server and pytest
        output, _ = process.communicate()
        output += f"\nstopped after {limit:.0f} s"
        code = 124
    finally:
        running.discard(process)
    return path, code, time.monotonic() - began, output


def stop_all(_signal: int, _frame: object) -> None:
    """The runner was told to stop: take the test processes with it, they have process groups of their own."""
    for process in list(running):
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    os._exit(143)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", type=Path, help="test files (all of them by default)")
    parser.add_argument("--jobs", type=int, default=min(12, max(1, (os.cpu_count() or 2) // 2)))
    parser.add_argument("--limit", type=float, default=180, help="seconds one part of a file may take")
    options = parser.parse_args()
    files = options.files or sorted((ROOT / "tests").glob("test_*.py"), key=lambda path: -path.stat().st_size)
    if not files:
        parser.error("there are no test files")
    jobs = max(1, options.jobs) if shutil.which("xvfb-run") else 1
    signal.signal(signal.SIGTERM, stop_all)
    began = time.monotonic()
    with ThreadPoolExecutor(jobs) as pool:
        parts = [part for path in files for part in parts_of(path)]
        results = list(pool.map(lambda part: run_part(part, options.limit), parts))
    failed = [result for result in results if result[1] not in (0, NO_TESTS)]
    for path, code, seconds, output in failed:
        print(f"==== {path.name}: exit {code} after {seconds:.0f} s\n{output.strip()}\n")
    for path, _code, _seconds, output in results:
        if " skipped" in output:
            print(f"{path.name}: {output.strip().splitlines()[-1]}")
    passed = sum(int(word) for *_, output in results for word, kind in _counts(output) if kind == "passed")
    broken = {result[0] for result in failed}
    print(f"{passed} passed in {len(files) - len(broken)} of {len(files)} files, {time.monotonic() - began:.0f} s")
    return 1 if failed else 0


def _counts(output: str) -> list[tuple[str, str]]:
    """The ``12 passed`` style pairs of pytest's last line."""
    words = output.strip().splitlines()[-1].replace(",", "").split() if output.strip() else []
    return [(number, kind) for number, kind in zip(words, words[1:]) if number.isdigit()]


if __name__ == "__main__":
    sys.exit(main())
