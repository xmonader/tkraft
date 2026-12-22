"""Take the pictures of the website: real windows of the examples, in light and dark, at double density.

    python scripts/site_shots.py              # all of them, into site/shots (needs xvfb-run and Pillow)
    python scripts/site_shots.py charts grid  # some of them
"""

from __future__ import annotations

import os
import runpy
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "site" / "shots"
PAGES = ("overview", "buttons", "fields", "selection", "pickers", "grid", "lists", "charts", "calendar", "pictures", "feedback", "indicators", "navigation", "docking", "windows", "editors", "writing")
OTHERS = ("workbench", "orders", "preview")
SCALE = 2
JOBS = 4

ORDERS_PY = '''"""Orders and what they add up to."""

from dataclasses import dataclass, field


@dataclass
class Line:
    name: str
    price: int  # in cents
    count: int = 1


@dataclass
class Order:
    """One customer's order."""

    number: int
    lines: list[Line] = field(default_factory=list)

    def total(self, discount: float = 0.0) -> int:
        """The sum in cents, less a discount."""
        if discount > 1:
            raise ValueError(f"discount is a fraction, not {discount!r}")
        amount = sum(line.price * line.count for line in self.lines)
        return round(amount * (1 - discount))


def report(orders: list[Order]) -> None:
    for order in orders:
        print(f"Order {order.number}: {order.total() / 100:8.2f}")
    print(f"{len(orders)} orders")


if __name__ == "__main__":
    tea, milk = Line("Tea", 420, 2), Line("Milk", 135)
    report([Order(1001, [tea, milk]), Order(1002, [tea]), Order(1003, [milk])])
'''


def settle(root: tk.Tk, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        time.sleep(0.01)


def save(root: tk.Tk, name: str) -> None:
    from PIL import ImageGrab

    box = root.winfo_rootx(), root.winfo_rooty(), root.winfo_rootx() + root.winfo_width(), root.winfo_rooty() + root.winfo_height()
    ImageGrab.grab(bbox=box, xdisplay="").save(SHOTS / f"{name}.webp", quality=88, method=6)


def example(name: str) -> dict[str, Any]:
    return runpy.run_path(str(ROOT / "examples" / f"{name}.py"), run_name="shot")


def gallery(root: tk.Tk, page: str, mode: str) -> None:
    example("showcase")["Gallery"](root, mode, page)
    root.geometry(f"{1180 * SCALE}x{780 * SCALE}+0+0")


def orders(root: tk.Tk, mode: str) -> None:
    program = example("before_after")
    if mode != "plain":
        program["theme"].attach(root, {"mode": mode})
    program["build"](root)
    scale = 1 if mode == "plain" else SCALE
    root.geometry(f"{760 * scale}x{500 * scale}+0+0")


def preview(root: tk.Tk, mode: str) -> None:
    window = example("showcase")["Gallery"](root, mode, "windows")
    window.print_report()
    root.withdraw()
    window.preview.geometry(f"{1180 * SCALE}x{780 * SCALE}+0+0")
    root.shown = window.preview  # type: ignore[attr-defined]


def workbench(root: tk.Tk, mode: str, folder: Path) -> None:
    project = folder / "orders"
    (project / "tests").mkdir(parents=True)
    (project / "orders.py").write_text(ORDERS_PY, encoding="utf-8")
    (project / "tests" / "test_orders.py").write_text('from orders import Line, Order\n\n\ndef test_total():\n    assert Order(1, [Line("Tea", 420)]).total() == 420\n', encoding="utf-8")
    (project / "package.json").write_text('{"name": "orders", "version": "1.2.0"}\n', encoding="utf-8")
    bench = example("workbench")["Workbench"](root, project, mode)
    root.geometry(f"{1240 * SCALE}x{800 * SCALE}+0+0")
    bench.open(project / "tests" / "test_orders.py")
    bench.open(project / "orders.py")
    settle(root, 0.5)
    bench.run()
    settle(root, 5.5)  # until the message has gone
    text = bench.page.editor.text
    text.insert("25.0", "        limit = = 3\n")
    text.focus_force()
    text.mark_set("insert", "24.0 lineend")
    text.see("30.0")
    bench.show_place()


def take(name: str, mode: str) -> None:
    """In a process and on a display of its own: open one window and save its picture."""
    sys.path.insert(0, str(ROOT / "src"))
    failed: list[str] = []
    tk.Tk.report_callback_exception = lambda _root, _kind, error, _trace: failed.append(repr(error))  # type: ignore[assignment,method-assign,misc]
    root = tk.Tk()
    root.shown = root  # type: ignore[attr-defined]
    openers: dict[str, Callable[[], None]] = {"orders": lambda: orders(root, mode), "preview": lambda: preview(root, mode)}
    with tempfile.TemporaryDirectory() as folder:
        if name == "workbench":
            workbench(root, mode, Path(folder))
        else:
            openers.get(name, lambda: gallery(root, name, mode))()
        settle(root, 3)  # a chart draws its smooth edges once its size has stopped changing
        save(root.shown, f"{name}-{mode}")  # type: ignore[attr-defined]
        root.destroy()
    if failed:
        sys.exit(f"{name} {mode}: {failed}")


def main() -> int:
    if sys.argv[1:2] == ["--take"]:
        take(*sys.argv[2:4])
        return 0
    SHOTS.mkdir(parents=True, exist_ok=True)
    wanted = sys.argv[1:] or [*OTHERS, *PAGES]
    unknown = set(wanted) - {*OTHERS, *PAGES}
    if unknown:
        sys.exit(f"no such picture: {', '.join(sorted(unknown))}")
    shots = [(name, mode) for name in wanted for mode in ("light", "dark", *(["plain"] if name == "orders" else []))]

    def one(shot: tuple[str, str]) -> int:
        scale = {} if shot[1] == "plain" else {"TKRAFT_SCALE": str(SCALE)}
        command = ["xvfb-run", "-a", "-s", "-screen 0 2560x1680x24", sys.executable, __file__, "--take", *shot]
        return subprocess.run(command, env={**os.environ, **scale}, timeout=120).returncode

    with ThreadPoolExecutor(JOBS) as pool:
        codes = list(pool.map(one, shots))
    print(f"{codes.count(0)} of {len(shots)} pictures in {SHOTS}")
    return int(any(codes))


if __name__ == "__main__":
    sys.exit(main())
