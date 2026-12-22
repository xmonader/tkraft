"""Responsive Tkinter: background work, progress, logging and scheduling."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import logging as tlog
from tkraft import tasks, theme

root = tk.Tk()
root.title("TKraft responsive demo")
root.geometry("520x360")
theme.attach(root, {"mode": "system"})

progress = ttk.Progressbar(root, maximum=100)
progress.pack(fill="x", padx=12, pady=8)

status = ttk.Label(root, text="Idle")
status.pack(anchor="w", padx=12)

logger = tlog.Logger(root, name="demo", level="INFO")
viewer = tlog.LogViewer(root, logger_name="demo", max_lines=200)
viewer.pack(fill="both", expand=True, padx=12, pady=8)

task = tasks.BackgroundTask(root, name="worker", busy_cursor=True)


def work(run) -> str:
    for step in range(1, 21):
        run.check()
        run.sleep(0.1)
        run.progress(step * 5, f"step {step}/20")
        logger.info(f"completed step {step}")
    return "done"


task.work = work
task.progress = lambda run, value, message="": (progress.config(value=value), status.config(text=message))
task.done = lambda run, result: (status.config(text=f"Finished: {result}"), logger.info("finished"))
task.error = lambda run, error: (status.config(text=f"Error: {error}"), logger.error(str(error)))
task.cancelled = lambda run: (status.config(text="Cancelled"), logger.info("cancelled"))


def start() -> None:
    if task.running:
        task.cancel()
    else:
        progress.config(value=0)
        task.start()


ttk.Button(root, text="Start / Cancel", command=start).pack(pady=6)

root.mainloop()