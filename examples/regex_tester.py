"""Test a regular expression: pattern, flags, sample text and every match in a table.

    python examples/regex_tester.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import codeview, fields, grid, look, model, panes, press, theme, toggles, window

PATTERN = r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"
SAMPLE = """Order 1042 was sent to ada@example.com on 2026-03-14.
Refunds go to BILLING@EXAMPLE.COM, not to the shop.
Call 555-0142 or write to grace.hopper@navy.mil before Friday.
The invoice number is INV-2026-0042 and the total is 129.50.
"""
LIMIT = 200  # matches shown in the table
MAX_TEXT = 100_000  # characters of sample text sent to the search process
TIMEOUT = 1.0  # seconds a pattern may run before it is stopped

# run_search sends one request to this program; a pattern that backtracks forever is killed by the timeout
CHECKER = r"""
import json, re, sys

request = json.load(sys.stdin)
try:
    pattern = re.compile(request["pattern"], request["flags"])
    limit = request["limit"]
    matches = []
    more = False
    for number, match in enumerate(pattern.finditer(request["text"]), 1):
        if number > limit:
            more = True
            break
        groups = ["" if group is None else group for group in match.groups()]
        matches.append({"n": number, "match": match.group(0), "at": f"{match.start()}-{match.end()}", "groups": ", ".join(groups)})
    print(json.dumps({"matches": matches, "more": more}))
except re.error as error:
    print(json.dumps({"error": str(error)}))
except Exception as error:
    print(json.dumps({"error": f"{type(error).__name__}: {error}"}))
"""
COLUMNS = (
    {"key": "n", "heading": "#", "type": "int", "width": 56, "align": "right"},
    {"key": "match", "heading": "Match", "width": 260},
    {"key": "at", "heading": "At", "width": 100},
    {"key": "groups", "heading": "Groups", "width": 220},
)


def flag_bits(ignore_case: bool = False, multiline: bool = False, dotall: bool = False) -> int:
    """The ``re`` flags for the three choices of the window."""
    return (re.IGNORECASE if ignore_case else 0) | (re.MULTILINE if multiline else 0) | (re.DOTALL if dotall else 0)


def run_search(pattern: str, text: str, flags: int = 0, limit: int = LIMIT, timeout: float = TIMEOUT) -> dict[str, Any]:
    """Find the matches of ``pattern`` in ``text`` in another process, so a slow pattern can be stopped.

    Returns ``{"matches": [...], "more": bool}`` or ``{"error": text}``.
    """
    import json

    if len(text) > MAX_TEXT:
        return {"error": f"The sample is too long: at most {MAX_TEXT:,} characters, this one has {len(text):,}."}
    request = json.dumps({"pattern": pattern, "text": text, "flags": int(flags), "limit": limit})
    try:
        done = subprocess.run([sys.executable, "-c", CHECKER], input=request, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return {"error": f"The pattern took longer than {timeout:g} seconds and was stopped."}
    except OSError as error:
        return {"error": f"The search could not start: {error}"}
    try:
        return json.loads(done.stdout)
    except ValueError:
        lines = (done.stderr or done.stdout).strip().splitlines()
        return {"error": lines[-1] if lines else "The search produced no answer."}


class RegexTester:
    """The window: a pattern, its flags, the sample text and the matches found."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.timeout = TIMEOUT
        self.searching = False  # guards against calling run_search again from a widget the result rebuilds
        theme.attach(root, {"mode": "system"})
        px = look.px(root, 10)
        self.app = window.AppWindow(root, "Regex tester", size=(1060, 680), min_size=(680, 440))
        body = ttk.Frame(self.app.body, padding=(px, px, px, px))
        body.pack(fill="both", expand=True)

        top = ttk.Frame(body)
        top.pack(fill="x")
        self.pattern = fields.LabeledEntry(top, text=PATTERN, placeholder=r"\bword\b", icon="search")
        self.pattern.pack(side="left", fill="x", expand=True)
        press.Button(top, "Run", self.test, kind="accent", icon="search").pack(side="left", padx=(px, 0))
        self.ignore_case = toggles.Checkbox(top, "Ignore case", False)
        self.multiline = toggles.Checkbox(top, "Multiline", False)
        self.dotall = toggles.Checkbox(top, "Dot matches newline", False)
        for box in (self.ignore_case, self.multiline, self.dotall):
            box.pack(side="left", padx=(px, 0))
            box.on_change = lambda _value: self.test()
        self.pattern.on_change = lambda _value: self.test()
        self.problem = ttk.Label(body, style="Muted.TLabel")
        self.problem.pack(fill="x", pady=(look.px(root, 4), look.px(root, 6)))

        split = panes.Panes(body)
        split.pack(fill="both", expand=True)
        side = ttk.Frame(split, padding=(0, 0, px, 0))
        ttk.Label(side, text="Sample text", style="Muted.TLabel").pack(anchor="w", pady=(0, look.px(root, 4)))
        self.editor = codeview.CodeEditor(side, value=SAMPLE, highlighter=None, folder=None, completer=None)
        self.editor.pack(fill="both", expand=True)
        self.editor.on_change = lambda _text: self.test()
        right = ttk.Frame(split, padding=(px, 0, 0, 0))
        head = ttk.Frame(right)
        head.pack(fill="x", pady=(0, look.px(root, 4)))
        self.summary = ttk.Label(head, text="Matches", style="Muted.TLabel")
        self.summary.pack(side="left")
        self.table = grid.DataGrid(right, model=model.TableModel(COLUMNS), empty_text="No matches")
        self.table.pack(fill="both", expand=True)
        split.add_pane(side, minsize=look.px(root, 240), weight=1)
        split.add_pane(right, minsize=look.px(root, 240), weight=1)
        self.test()

    def flags(self) -> int:
        return flag_bits(bool(self.ignore_case.value), bool(self.multiline.value), bool(self.dotall.value))

    def test(self) -> dict[str, Any]:
        """Run the pattern on the sample and show the matches or what is wrong. Returns the result."""
        if self.searching:
            return {"matches": [], "more": False}
        self.searching = True
        try:
            pattern = self.pattern.value
            if not pattern:
                self.table.model.reset([])
                self.summary.configure(text="Matches")
                self.problem.configure(text="Type a pattern to search for.")
                self.pattern.invalid = False
                return {"matches": [], "more": False}
            result = run_search(pattern, self.editor.value, self.flags(), limit=LIMIT, timeout=self.timeout)
            if "error" in result:
                self.table.model.reset([])
                self.summary.configure(text="Matches")
                self.problem.configure(text=result["error"])
                self.pattern.invalid = True
                return result
            matches = result["matches"]
            self.table.model.reset(matches)
            self.pattern.invalid = False
            if matches:
                text = f"{len(matches):,} match{'es' if len(matches) != 1 else ''}"
                if result.get("more"):
                    text += f", first {len(matches):,} shown"
                self.summary.configure(text=text)
                self.problem.configure(text="")
            else:
                self.summary.configure(text="No matches")
                self.problem.configure(text="")
            return result
        finally:
            self.searching = False


def main() -> None:
    root = tk.Tk()
    root.tester = RegexTester(root)  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
