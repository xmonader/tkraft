"""The invoice example, driven the way a person uses it: the form, the grid of lines, the preview and the files."""

import json
import re
import runpy
import tkinter as tk
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from driving import button, widgets
from tkraft import dialogs, printing, toast

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SEEN: list[str] = []  # what the program told the person, newest last


def printed(data: bytes) -> tuple[int, str]:
    """How many pages a PDF has, and the text on them."""
    assert data.startswith(b"%PDF-")
    pages = int(re.search(rb"/Count (\d+)", data)[1])
    streams = [zlib.decompress(found[1]) for found in re.finditer(rb"stream\n(.*?)\nendstream", data, re.S) if found[1][:1] == b"x"]
    return pages, " ".join(text.decode("latin-1") for stream in streams for text in re.findall(rb"\((.*?)\) Tj", stream))


def type_in_cell(app: Any, row: int, key: str, text: str) -> bool:
    """Open a cell, replace its text and press Enter; False when the grid refused the text."""
    assert app.lines.edit(row, key)
    app.lines.editor.widget.delete(0, tk.END)
    app.lines.editor.widget.insert(0, text)
    taken = app.lines.editor.finish(True)
    if not taken:
        app.lines.editor.finish(False)
    return taken


def labels(app: Any) -> list[str]:
    return [str(label.cget("text")) for label in app.totals.values()]


@pytest.fixture
def start(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[Path], Any]]:
    errors: list[Any] = []
    SEEN.clear()
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: errors.append(error))
    monkeypatch.setattr(toast.Toast, "show", lambda _toast, text, **_options: SEEN.append(text) or 0)

    def build(path: Path) -> Any:
        program = runpy.run_path(str(EXAMPLES / "invoice.py"), run_name="example")
        program["theme"].attach(tk_root, {"mode": "light"})
        app = program["Invoice"](tk_root, path)
        tk_root.deiconify()
        tk_root.update()
        return app

    yield build
    tk_root.update()
    assert errors == []


def test_invoice_counts_while_the_lines_change_and_writes_the_pdf(start, tk_root: tk.Tk, tmp_path: Path) -> None:
    app = start(tmp_path / "invoice.json")
    assert labels(app) == ["Total 1,168.80", "Tax 194.80", "Subtotal 974.00"]
    assert type_in_cell(app, 1, "quantity", "10")
    assert labels(app) == ["Total 1,134.00", "Tax 189.00", "Subtotal 945.00"] and app.lines.view.text(1, "amount") == "145.00"
    app.inputs["tax"].value = "7.5"
    assert labels(app) == ["Total 1,015.88", "Tax 70.88", "Subtotal 945.00"]
    button(tk_root, "Add line").invoke()
    assert app.lines.editor is not None and app.lines.editor.column.key == "description", "the new line is ready to be typed"
    app.lines.editor.widget.insert(0, "Delivery")
    assert app.lines.editor.finish(True) and type_in_cell(app, 3, "price", "25")
    app.lines.select(0)
    button(tk_root, "Remove line").invoke()
    assert labels(app)[2] == "Subtotal 380.00" and app.table.count() == 3
    app.target.value = str(tmp_path / "out.pdf")
    button(tk_root, "Save PDF").invoke()
    pages, text = printed((tmp_path / "out.pdf").read_bytes())
    assert pages == 1 and SEEN == ["Saved as out.pdf"]
    for expected in ("Marlowe & Finch Booksellers", "Invoice 2026-0142", "Window poster, A1", "145.00", "Delivery", "Subtotal   380.00", "Tax 7.5 %   28.50", "Total   408.50"):
        assert expected in text
    assert "Catalogue" not in text


def test_invoice_shows_the_paper_before_it_is_printed(start, tk_root: tk.Tk, tmp_path: Path) -> None:
    app = start(tmp_path / "invoice.json")
    app.table.extend({"description": f"Reprint of sheet {number}", "quantity": number, "price": 0.4} for number in range(1, 61))
    button(tk_root, "Preview").invoke()
    tk_root.update()
    shown = [w for w in widgets(tk_root) if isinstance(w, printing.PrintPreview)]
    assert len(shown) == 1 and len(shown[0].document.layout().pages) == 3
    pages, text = printed(shown[0].document.to_bytes())
    assert pages == 3 and "Reprint of sheet 60" in text and "Page 3 of 3" in text and "Total   2,047.20" in text
    shown[0].destroy()


def test_invoice_refuses_what_cannot_go_on_paper(start, tk_root: tk.Tk, tmp_path: Path) -> None:
    app = start(tmp_path / "invoice.json")
    app.target.value = str(tmp_path / "out.pdf")

    def refused(press: str = "Save PDF") -> str:
        button(tk_root, press).invoke()
        tk_root.update()
        assert not (tmp_path / "out.pdf").exists() and not [w for w in widgets(tk_root) if isinstance(w, printing.PrintPreview)]
        return str(app.problem.cget("text"))

    assert not type_in_cell(app, 0, "quantity", "many") and not type_in_cell(app, 0, "price", "-2")
    assert app.table.value(0, "quantity") == 500 and app.table.value(0, "price") == 1.18
    app.inputs["customer"].value = "   "
    assert refused() == "The invoice needs a customer." and app.inputs["customer"].invalid
    assert refused("Preview") == "The invoice needs a customer."
    app.inputs["customer"].value = "Marlowe & Finch"
    assert str(app.problem.cget("text")) == "", "the message goes when the form changes"
    app.inputs["date"].value = None
    assert refused() == "The invoice needs a date."
    app.inputs["date"].value = "2026-12-24"
    tax = app.inputs["tax"].entry
    tax.delete(0, tk.END)
    tax.insert(0, "150")
    assert refused() == "The tax is a number from 0 to 100."
    app.inputs["tax"].value = 20
    button(tk_root, "Add line").invoke()
    app.lines.editor.finish(False)
    assert refused() == "Line 4 needs a description, a quantity and a price." and app.lines.selection == [3]
    app.lines.clear_selection()
    button(tk_root, "Remove line").invoke()
    assert SEEN == ["Select a line first"] and app.table.count() == 4
    app.table.reset()
    assert refused() == "Add a line first." and labels(app)[0] == "Total 0.00"


def test_invoice_says_when_the_pdf_cannot_be_written(start, tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = start(tmp_path / "invoice.json")
    asked: list[str] = []
    monkeypatch.setattr(app.target, "ask", lambda: asked.append("where") or "")
    button(tk_root, "Save PDF").invoke()
    assert asked == ["where"] and SEEN == [], "without a place the program asks for one, and a cancel ends it"
    app.target.value = str(tmp_path / "no such folder" / "out.pdf")
    button(tk_root, "Save PDF").invoke()
    assert len(SEEN) == 1 and SEEN[0].startswith("The PDF was not saved") and not (tmp_path / "no such folder").exists()


def test_invoice_keeps_its_work_in_a_file_and_asks_before_it_is_lost(start, tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "desk" / "invoice.json"
    asked: list[str] = []
    monkeypatch.setattr(dialogs, "confirm", lambda _root, message, *_text, **_options: bool(asked.append(message)))
    app = start(path)
    assert not path.exists() and not app.app.modified
    app.inputs["customer"].value = "Quay Street Bakery"
    assert type_in_cell(app, 2, "description", "Menu cards")
    assert app.app.modified and app.app.close() is False and asked == ["Quit without saving?"] and tk_root.winfo_exists()
    button(tk_root, "Save invoice").invoke()
    kept = json.loads(path.read_text(encoding="utf-8"))
    assert kept["customer"] == "Quay Street Bakery" and kept["lines"][2] == {"description": "Menu cards", "quantity": 3.5, "price": 60.0}
    assert not app.app.modified and SEEN == ["Saved in invoice.json"]
    assert app.app.close() is True and asked == ["Quit without saving?"], "a saved invoice closes without a question"


def test_invoice_opens_the_file_of_the_last_run(start, tmp_path: Path) -> None:
    path = tmp_path / "invoice.json"
    path.write_text(json.dumps({"customer": "Ada Lovelace", "address": "", "number": "7", "date": "2026-02-28", "tax": "0",
                                "lines": [{"description": "Notes on the engine", "quantity": 2, "price": 12.25}, {"description": "", "quantity": None, "price": 3}]}), encoding="utf-8")
    app = start(path)
    assert app.inputs["customer"].value == "Ada Lovelace" and app.inputs["date"].value.isoformat() == "2026-02-28"
    assert labels(app) == ["Total 24.50", "Tax 0.00", "Subtotal 24.50"] and app.table.count() == 2 and not app.app.modified


@pytest.mark.parametrize("content", [b"{not json", b'{"lines": 3}', b"\xff\xfe", b'{"customer": "A", "address": "", "number": "1", "date": "soon", "tax": "0", "lines": []}'])
def test_invoice_never_writes_over_a_file_it_could_not_read(start, tk_root: tk.Tk, tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "invoice.json"
    path.write_bytes(content)
    app = start(path)
    assert str(app.problem.cget("text")).startswith("invoice.json could not be read") and app.table.count() == 0
    app.inputs["customer"].value = "Somebody"
    assert str(app.problem.cget("text")).startswith("invoice.json could not be read"), "the warning stays while the person works"
    button(tk_root, "Save invoice").invoke()
    assert path.read_bytes() == content and SEEN == ["invoice.json could not be read, so it is not replaced"]


def test_invoice_starts_from_the_command_line_on_the_file_it_is_given(run_example, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["invoice.py", str(tmp_path / "mine.json")])

    def look(root: tk.Tk) -> None:
        assert root.invoice.path == tmp_path / "mine.json" and labels(root.invoice)[0] == "Total 1,168.80" and root.title() == "Invoice"

    run_example("invoice", look)
    assert not (tmp_path / "mine.json").exists(), "nothing is written before the person saves"
