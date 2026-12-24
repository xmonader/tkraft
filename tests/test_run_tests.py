"""The test runner itself: tests that were skipped because their virtual display did not start must not count as a pass."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_a_part_without_its_virtual_display_fails_and_says_why(tmp_path: Path) -> None:
    fake = tmp_path / "xvfb-run"
    fake.write_text('#!/bin/sh\nshift\nunset DISPLAY WAYLAND_DISPLAY\nexec "$@"\n', encoding="utf-8")  # starts no server
    fake.chmod(0o755)
    environment = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    ran = subprocess.run([sys.executable, str(ROOT / "scripts/run_tests.py"), str(ROOT / "tests/test_styles.py")],
                         env=environment, capture_output=True, text=True, timeout=60)
    assert ran.returncode == 1, ran.stdout
    assert "Tk display unavailable: no display name" in ran.stdout and "in 0 of 1 files" in ran.stdout
