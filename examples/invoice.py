"""An invoice maker: a form, an editable grid of lines with running totals, a print preview and a PDF file.

    python examples/invoice.py [file]    # the invoice to work on; one in your configuration folder without it
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import datetime
import json
import tkinter as tk
from decimal import ROUND_HALF_UP, Decimal
from tkinter import ttk
from typing import Any

from tkraft import (
    cards,
    dialogs,
    fields,
    grid,
    look,
    model,
    pdf,
    pickers,
    press,
    printing,
    settings,
    theme,
    toast,
    window,
)
from tkraft.print_layout import Document

SELLER = ("Harbour Print Shop", "12 Quay Street, Bristol BS1 4DJ", "VAT number GB 123 4567 89")
CENT = Decimal("0.01")
COLUMNS = [
    {"key": "description", "heading": "Description", "width": 420},
    {"key": "quantity", "heading": "Quantity", "type": "float", "format": "g", "minimum": "0", "width": 110},
    {"key": "price", "heading": "Unit price", "type": "float", "format": ",.2f", "minimum": "0", "width": 130},
    {"key": "amount", "heading": "Amount", "type": "float", "format": ",.2f", "formula": "quantity * price", "width": 130},
]
SEED = {
    "customer": "Marlowe & Finch Booksellers", "address": "48 Park Row, Bristol BS1 5LH", "number": "2026-0142", "tax": "20",
    "lines": [
        {"description": "Catalogue, 24 pages, stapled", "quantity": 500, "price": 1.18},
        {"description": "Window poster, A1", "quantity": 12, "price": 14.5},
        {"description": "Design of the cover, hours", "quantity": 3.5, "price": 60.0},
    ],
}  # fmt: skip


def money(amount: Decimal) -> str:
    return f"{amount.quantize(CENT, ROUND_HALF_UP):,.2f}"


def read(path: Path) -> dict[str, Any]:
    """The invoice a file holds; ValueError when it holds something else. A cell that was left empty is None."""
    content = json.loads(path.read_text(encoding="utf-8"))
    try:
        lines = [{"description": str(line["description"]), **{key: None if line[key] is None else float(line[key]) for key in ("quantity", "price")}} for line in content["lines"]]
        found = {key: str(content[key]) for key in ("customer", "address", "number", "date", "tax")}
    except (KeyError, TypeError) as error:
        raise ValueError(f"this is not an invoice: {error!r}") from None
    if found["date"]:
        datetime.date.fromisoformat(found["date"])
    float(found["tax"] or 0)
    return {**found, "lines": lines}


class Invoice:
    """The window. ``path`` is the JSON file that holds the invoice between two runs."""

    def __init__(self, root: tk.Tk, path: Path) -> None:
        self.root, self.path = root, path
        self.unreadable = ""  # why the file could not be read; it is then never written
        content = {**SEED, "date": datetime.date.today().isoformat()}
        if path.exists():
            try:
                content = read(path)
            except (OSError, ValueError) as error:
                self.unreadable, content = str(error), {"lines": []}
        self.table = model.TableModel(COLUMNS, [dict(line) for line in content["lines"]])
        self.app = window.AppWindow(root, "Invoice", size=(1000, 720), min_size=(820, 600), on_close=self.may_close)
        self.toast = toast.Toast(root)
        gap = look.px(root, 12)
        self.build_form(content).pack(fill="x", padx=gap, pady=gap)
        self.build_actions().pack(side="bottom", fill="x", padx=gap, pady=gap)
        self.build_lines().pack(fill="both", expand=True, padx=gap)
        self.table.subscribe(lambda _change: self.changed())
        self.saved = self.content()
        self.changed()
        if self.unreadable:
            self.problem.configure(text=f"{path.name} could not be read and stays as it is. This is a new invoice that cannot be saved over it.")

    # -- the parts of the window -----------------------------------------------------------------------------

    def build_form(self, content: dict[str, Any]) -> tk.Widget:
        card = cards.Card(self.app.body, title="Invoice", subtitle=f"From {SELLER[0]}")
        gap = look.px(self.root, 6)
        self.inputs: dict[str, Any] = {
            "customer": fields.LabeledEntry(card.body, placeholder="Who pays", icon="user"),
            "number": fields.LabeledEntry(card.body, placeholder="2026-0001"),
            "date": pickers.DateField(card.body, value=content.get("date")),
            "address": fields.LabeledEntry(card.body, placeholder="Street, town and post code"),
            "tax": fields.NumberEntry(card.body, minimum=0, maximum=100, justify="left", value=content.get("tax", "20")),
        }
        labels = {"customer": "Customer", "number": "Invoice number", "date": "Date", "address": "Address", "tax": "Tax in percent"}
        for place, (key, field) in enumerate(self.inputs.items()):
            row, column = divmod(place, 3)
            ttk.Label(card.body, text=labels[key], style="Muted.TLabel").grid(row=2 * row, column=column, sticky="w", padx=(0, 2 * gap), pady=(gap, 0))
            field.grid(row=2 * row + 1, column=column, sticky="ew", padx=(0, 2 * gap), pady=(gap, 0))
            if key not in ("date", "tax"):
                field.value = content.get(key, "")
            field.watch(self.changed)
        card.body.columnconfigure(0, weight=3)
        card.body.columnconfigure((1, 2), weight=1)
        return card

    def build_lines(self) -> tk.Widget:
        card = cards.Card(self.app.body, title="Lines", subtitle="Double-click a cell to change it")
        gap = look.px(self.root, 8)
        bar = ttk.Frame(card.body, style="Surface.TFrame")
        bar.pack(side="bottom", fill="x", pady=(gap, 0))
        press.Button(bar, "Add line", self.add_line, icon="plus").pack(side="left")
        press.Button(bar, "Remove line", self.remove_line, icon="trash").pack(side="left", padx=gap)
        self.totals: dict[str, ttk.Label] = {}
        for key in ("total", "tax", "subtotal"):
            self.totals[key] = ttk.Label(bar, style="Title.TLabel" if key == "total" else "Muted.TLabel")
            self.totals[key].pack(side="right", padx=(3 * gap, 0))
        self.lines = grid.DataGrid(card.body, model=self.table, editable=True, sortable=False, empty_text="No lines yet", column_menu=False)
        self.lines.pack(fill="both", expand=True)
        return card

    def build_actions(self) -> tk.Widget:
        bar = ttk.Frame(self.app.body)
        gap = look.px(self.root, 8)
        press.Button(bar, "Save PDF", self.save_pdf, kind="accent", icon="download").pack(side="right")
        press.Button(bar, "Preview", self.preview, icon="print").pack(side="right", padx=gap)
        press.Button(bar, "Save invoice", self.save, icon="save").pack(side="right")
        self.target = fields.PickerField(bar, mode="save", placeholder="Where the PDF goes", title="Save the invoice as PDF", file_types="PDF|*.pdf")
        self.target.pack(side="right", padx=gap)
        self.target.configure(width=28)
        self.problem = ttk.Label(bar, foreground=theme.attach(self.root).colour("danger"), wraplength=look.px(self.root, 330), justify="left")
        self.problem.pack(side="left", fill="x")
        return bar

    # -- the invoice -----------------------------------------------------------------------------------------

    def content(self) -> dict[str, Any]:
        """The invoice as the file holds it."""
        day, tax = self.inputs["date"].value, self.inputs["tax"].value
        lines = [{key: self.table.value(row, key) for key in ("description", "quantity", "price")} for row in range(self.table.count())]
        return {"customer": self.inputs["customer"].value.strip(), "address": self.inputs["address"].value.strip(), "number": self.inputs["number"].value.strip(),
                "date": day.isoformat() if day else "", "tax": str(tax) if tax is not None else "", "lines": lines}

    def sums(self) -> tuple[Decimal, Decimal, Decimal]:
        """Subtotal, tax and total. Money is counted in decimal numbers, each line rounded to a cent."""
        subtotal = Decimal(0)
        for row in range(self.table.count()):
            quantity, price = self.table.value(row, "quantity"), self.table.value(row, "price")
            subtotal += (Decimal(str(quantity or 0)) * Decimal(str(price or 0))).quantize(CENT, ROUND_HALF_UP)
        tax = (subtotal * Decimal(self.inputs["tax"].value or 0) / 100).quantize(CENT, ROUND_HALF_UP)
        return subtotal, tax, subtotal + tax

    def changed(self) -> None:
        subtotal, tax, total = self.sums()
        self.totals["subtotal"].configure(text=f"Subtotal {money(subtotal)}")
        self.totals["tax"].configure(text=f"Tax {money(tax)}")
        self.totals["total"].configure(text=f"Total {money(total)}")
        self.app.modified = self.content() != self.saved
        if not self.unreadable:
            self.problem.configure(text="")

    def complaint(self) -> str:
        """What keeps the invoice from going on paper, or an empty text."""
        content = self.content()
        for key, text in (("customer", "The invoice needs a customer."), ("number", "The invoice needs a number."), ("date", "The invoice needs a date."),
                          ("tax", "The tax is a number from 0 to 100.")):
            wrong = not content[key] or (key == "tax" and not 0 <= Decimal(content["tax"]) <= 100)  # the field hands on a number that is too large
            self.inputs[key].invalid = wrong
            if wrong:
                self.inputs[key].focus_set()
                return text
        if not content["lines"]:
            return "Add a line first."
        for number, line in enumerate(content["lines"], 1):
            if not str(line["description"] or "").strip() or line["quantity"] is None or line["price"] is None:
                self.lines.select(number - 1)
                return f"Line {number} needs a description, a quantity and a price."
        return ""

    def add_line(self) -> None:
        self.table.append({"description": "", "quantity": 1, "price": 0.0})
        row = self.table.count() - 1
        self.lines.select(row)
        self.lines.see(row)
        self.lines.edit(row, "description")

    def remove_line(self) -> None:
        if not self.lines.selection:
            self.toast.show("Select a line first", kind="warning")
            return
        self.table.remove(self.lines.selection[0])

    # -- paper and files -------------------------------------------------------------------------------------

    def document(self) -> Document | None:
        """The invoice on paper, or None (and a message in the window) when something is missing."""
        problem = self.complaint()
        if problem:
            self.problem.configure(text=problem)
            return None
        content, (subtotal, tax, total) = self.content(), self.sums()
        day = datetime.date.fromisoformat(content["date"])
        paper = Document(title=f"Invoice {content['number']}", author=SELLER[0], header=("", "", SELLER[0]), footer=("{title}", "", "Page {page} of {pages}"))
        paper.heading("Invoice").paragraph(f"Number {content['number']}\n{day:%d %B %Y}", colour="#555555").space(10)
        paper.paragraph([{"text": "From\n", "bold": True}, {"text": "\n".join(SELLER)}])
        paper.paragraph([{"text": "To\n", "bold": True}, {"text": content["customer"] + ("\n" + content["address"] if content["address"] else "")}]).space(10)
        rows = [[line["description"], f"{line['quantity']:g}", f"{line['price']:,.2f}", money(Decimal(str(line["quantity"])) * Decimal(str(line["price"])))] for line in content["lines"]]
        paper.table(["Description", *({"title": title, "align": "right"} for title in ("Quantity", "Unit price", "Amount"))], rows).space(6)
        paper.paragraph(f"Subtotal   {money(subtotal)}\nTax {float(content['tax']):g} %   {money(tax)}", align="right")
        paper.paragraph([{"text": f"Total   {money(total)}", "bold": True}], align="right", size=13).space(18)
        return paper.paragraph("Please pay within 30 days of the date above. Thank you for your order.", colour="#555555")

    def preview(self) -> None:
        paper = self.document()
        if paper is not None:
            self.shown = printing.PrintPreview(self.root, paper)

    def save_pdf(self) -> None:
        paper = self.document()
        if paper is None or not (self.target.value.strip() or self.target.choose()):
            return
        path = Path(self.target.value.strip())
        try:
            pdf.write_file(path, paper.to_bytes())
        except (OSError, pdf.PdfError) as error:
            self.toast.show(f"The PDF was not saved: {error}", kind="error")
            return
        self.toast.show(f"Saved as {path.name}", kind="success")

    def save(self) -> bool:
        """Write the invoice to its file; False when that did not happen."""
        if self.unreadable:
            self.toast.show(f"{self.path.name} could not be read, so it is not replaced", kind="error")
            return False
        content = self.content()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            pdf.write_file(self.path, json.dumps(content, indent=2).encode("utf-8"))  # the old file stays until the new one is whole
        except OSError as error:
            self.toast.show(f"The invoice was not saved: {error}", kind="error")
            return False
        self.saved = content
        self.changed()
        self.toast.show(f"Saved in {self.path.name}", kind="success")
        return True

    def may_close(self) -> bool:
        return not self.app.modified or dialogs.confirm(self.root, "Quit without saving?", "The changes to this invoice are lost.", ok="Quit", danger=True)


def main() -> None:
    path = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(settings.config_root()) / "tkraft-invoice" / "invoice.json"
    root = tk.Tk()
    theme.attach(root, {"mode": "system"})
    root.invoice = Invoice(root, path)  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
