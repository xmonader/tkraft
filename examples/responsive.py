"""Responsive Tkinter: background work, progress, logging and scheduling."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk
from typing import Any

from tkraft import cards, feedback, press, tasks, theme
from tkraft import logging as tlog

STEPS = 20


def work(run: Any, logger: tlog.Logger) -> str:
    """Runs on a worker thread; ``run`` carries the progress to the window."""
    for step in range(1, STEPS + 1):
        run.check()  # ends the work here when it was cancelled
        run.sleep(0.1)
        run.progress(step, f"Step {step} of {STEPS}")
        logger.info(f"completed step {step}")
    return "every step is done"


def main() -> None:
    root = tk.Tk()
    root.title("TKraft background work")
    kit = theme.attach(root, {"mode": "system"})
    root.geometry(kit.size(720, 480))
    px = kit.px

    card = cards.Card(root, title="Background work", subtitle="The window stays responsive while a thread works")
    card.pack(fill="both", expand=True, padx=px(8), pady=px(8))
    bar = ttk.Frame(card.body, style="Surface.TFrame")
    bar.pack(fill="x")
    status = ttk.Label(bar, text="Idle", style="Muted.TLabel")
    status.pack(side="left")
    progress = feedback.ProgressBar(card.body, 0, maximum=STEPS)
    progress.pack(fill="x", pady=px(12))

    logger = tlog.Logger(root, name="demo", level="INFO")
    tlog.LogViewer(card.body, logger_name="demo", max_lines=200).pack(fill="both", expand=True)

    task = tasks.BackgroundTask(root, name="worker", busy_cursor=True)
    task.work = lambda run: work(run, logger)

    def start() -> None:
        progress.value = 0
        task.start()

    run_button = press.Button(bar, "Start", start, kind="accent", icon="play")
    run_button.pack(side="right")
    press.Button(bar, "Cancel", task.cancel).pack(side="right", padx=px(8))

    def moved(_run: Any, value: float, message: str = "") -> None:
        progress.value = value
        status.configure(text=message)

    def ended(text: str) -> None:
        status.configure(text=text)
        logger.info(text)

    task.progress = moved
    task.done = lambda _run, result: ended(f"Finished: {result}")
    task.error = lambda _run, error: ended(f"Failed: {error}")
    task.cancelled = lambda _run: ended("Cancelled")
    root.mainloop()


if __name__ == "__main__":
    main()
