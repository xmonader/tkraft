"""An expense tracker: a grouped grid with totals, a checked form, a chart that follows the rows, search, CSV and a JSON file."""

from __future__ import annotations

import datetime
import json
import math
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import (
    buttons,
    cards,
    chart,
    dialogs,
    feedback,
    fields,
    grid_export,
    look,
    model,
    pickers,
    press,
    runtime,
    search,
    settings,
    theme,
    toast,
    validate,
    window,
)
from tkraft import grid as datagrid

# What every field needs, with the message for a value that will not do. The form and the cells of the grid both follow it.
RULES = {
    "date": {"required": True, "message": "An expense needs a date."},
    "category": {"required": True, "message": "An expense needs a category."},
    "payee": {"required": True, "message": "Say who was paid."},
    "amount": {"required": True, "minimum": "0.01", "message": "Give an amount above zero."},
}
COLUMNS = [
    {"key": "date", "heading": "Date", "type": "date", "width": 110, **RULES["date"]},
    {"key": "category", "heading": "Category", "type": "text", "width": 130, **RULES["category"]},
    {"key": "payee", "heading": "Payee", "type": "text", "width": 220, **RULES["payee"]},
    {"key": "amount", "heading": "Amount", "type": "float", "format": ",.2f", "width": 110, **RULES["amount"]},
]
CATEGORIES = ["Groceries", "Housing", "Transport", "Eating out", "Health", "Leisure"]


def seed() -> list[dict[str, Any]]:
    """Three weeks of expenses that end today, for a first start without a file."""
    today = datetime.date.today()
    spent = [(20, "Housing", "Harbour Street Lettings", 940.0), (18, "Groceries", "Greenfield Market", 62.4), (17, "Transport", "City Rail monthly pass", 79.0),
             (14, "Eating out", "Noodle Bar Saigon", 23.5), (12, "Groceries", "Greenfield Market", 48.15), (9, "Health", "Riverside Pharmacy", 17.9),
             (7, "Leisure", "Odeon Cinema", 24.0), (5, "Groceries", "Baker and Sons", 12.8), (3, "Transport", "Bike repair shop", 35.0), (1, "Eating out", "Cafe Lumen", 11.2)]
    return [{"date": today - datetime.timedelta(days=ago), "category": category, "payee": payee, "amount": amount} for ago, category, payee, amount in spent]


def expense_of(record: Any) -> dict[str, Any]:
    """One record of the file as a row of the table. Anything that is not an expense raises an error."""
    amount = float(record["amount"])
    if not (math.isfinite(amount) and amount > 0):
        raise ValueError(f"{record['amount']!r} is not an amount")
    return {"date": datetime.date.fromisoformat(record["date"]), "category": str(record["category"]), "payee": str(record["payee"]), "amount": amount}


def load(path: Path) -> tuple[list[dict[str, Any]], str]:
    """The expenses in the file and nothing to say, or the first expenses and what went wrong with the file."""
    if not path.exists():
        return seed(), ""
    try:
        return [expense_of(record) for record in json.loads(path.read_text(encoding="utf-8"))["expenses"]], ""
    except (OSError, ValueError, KeyError, TypeError) as error:
        kept = path.with_name(path.name + ".broken")
        try:
            path.replace(kept)  # the next save must not destroy what somebody may want to repair
        except OSError:
            return seed(), f"{path.name} could not be read ({error}) and could not be moved out of the way. Nothing is saved in this session."
        return seed(), f"{path.name} could not be read ({error}). It is kept as {kept.name}, and these are sample expenses."


class Expenses:
    def __init__(self, root: tk.Tk, path: Path) -> None:
        self.root, self.path = root, path
        rows, problem = load(path)
        self.saving = not (problem and path.exists())  # a broken file that is still in its place is not written over
        self.table = model.TableModel(COLUMNS, rows)
        self.app = window.AppWindow(root, "Expenses", size=(1200, 760), min_size=(900, 560))
        self.toast = toast.Toast(root, margin=48)  # above the status bar
        self.total = self.app.status_bar.add_panel("", width="stretch")
        self.app.status_bar.add_panel(str(path), icon="file")
        body, gap = self.app.body, look.px(root, 12)
        if problem:
            feedback.Alert(body, "The file was not used", problem, "warning", closable=True).pack(fill="x", padx=gap, pady=(gap, 0))
        side = ttk.Frame(body)
        side.pack(side="right", fill="y", padx=(0, gap), pady=gap)
        self.build_form(cards.Card(side, title="New expense"))
        self.build_chart(cards.Card(side, title="Spending by category", subtitle="Of the rows that are shown"))
        self.build_list(cards.Card(body, title="Expenses", subtitle="Double-click a cell to change it"))
        # The view is what the grid shows: it tells about every change of the table and of the filter.
        self.grid.view.subscribe(lambda _change: self.refresh())
        self.table.subscribe(lambda _change: self.save())
        self.refresh()

    def build_list(self, card: cards.Card) -> None:
        gap = look.px(self.root, 12)
        card.pack(side="left", fill="both", expand=True, padx=gap, pady=gap)
        bar = ttk.Frame(card.body, style="Surface.TFrame")
        bar.pack(fill="x", pady=(0, gap))
        self.finder = search.SearchBox(bar, placeholder="Search payee or category", search_on="change")
        self.finder.pack(side="left")
        self.finder.on_search = self.search
        self.grouped = buttons.Switch(bar, checked=True, text="Group by category")
        self.grouped.pack(side="left", padx=gap)
        self.grouped.on_change = lambda on: self.grid.group_by(["category"] if on else None)
        press.Button(bar, "Export CSV", self.ask_export, icon="download").pack(side="right", padx=(gap // 2, 0))
        press.Button(bar, "Delete", self.delete, icon="trash").pack(side="right")
        self.grid = datagrid.DataGrid(card.body, model=self.table, editable=True, selectmode="extended", empty_text="No expense matches",
                                      footer=[{"key": "amount", "function": "sum"}])
        self.grid.group_by(["category"])
        self.grid.sort("date", descending=True)
        self.grid.pack(fill="both", expand=True)

    def build_form(self, card: cards.Card) -> None:
        card.pack(fill="x")
        gap = look.px(self.root, 6)
        self.inputs: dict[str, Any] = {
            "date": pickers.DateField(card.body, value=datetime.date.today()),
            "category": pickers.AutoCombobox(card.body, items=self.categories(), strict=False, placeholder="Choose one or type a new one"),
            "payee": fields.LabeledEntry(card.body, placeholder="Who was paid"),
            "amount": fields.NumberEntry(card.body, placeholder="0.00", justify="left"),
        }
        self.rules = validate.attach(card.body)
        card.body.columnconfigure((0, 1), weight=1, uniform="half")
        places = {"date": (0, 0, 1), "amount": (0, 1, 1), "category": (2, 0, 2), "payee": (4, 0, 2)}  # row, column and columns taken
        for column in COLUMNS:
            row, at, span = places[column["key"]]
            ttk.Label(card.body, text=column["heading"], style="Muted.TLabel").grid(row=row, column=at, sticky="w", padx=(at * 2 * gap, 0), pady=(3 * gap, gap))
            self.inputs[column["key"]].grid(row=row + 1, column=at, columnspan=span, sticky="ew", padx=(at * 2 * gap, 0))
        self.fresh_rules()
        press.Button(card.body, "Add expense", self.add, kind="accent", icon="plus").grid(row=6, column=0, columnspan=2, sticky="e", pady=(5 * gap, 0))

    def fresh_rules(self) -> None:
        """Say what every field needs. Adding the rules again takes away the messages of the expense before."""
        for key, rule in RULES.items():
            self.rules.add(self.inputs[key], **rule)

    def build_chart(self, card: cards.Card) -> None:
        card.pack(fill="both", expand=True, pady=(look.px(self.root, 12), 0))
        self.chart = chart.Chart(card.body, kind="hbar", legend=False, width=look.px(self.root, 300), height=look.px(self.root, 220))
        self.chart.set_axis("y", minimum=0, format=lambda value: f"{value:,.0f}")
        self.chart.pack(fill="both", expand=True)

    def categories(self) -> list[str]:
        return sorted({*CATEGORIES, *self.table.values("category")})

    # -- what the buttons do

    def add(self) -> None:
        if not self.rules.validate_all():
            return
        expense = {key: field.value for key, field in self.inputs.items()}
        expense.update(category=expense["category"].strip(), payee=expense["payee"].strip(), amount=float(expense["amount"]))
        self.table.append(expense)
        self.inputs["category"].items = self.categories()
        self.inputs["payee"].value = ""
        self.inputs["amount"].value = ""
        self.fresh_rules()
        self.toast.success(f"{expense['payee']}, {expense['amount']:,.2f}, was added")

    def delete(self) -> None:
        chosen = sorted((self.grid.view.source_index(row) for row in self.grid.selection), reverse=True)  # table rows, the last one first
        if not chosen:
            self.toast.warning("Select the rows to delete first")
            return
        what = f"the expense at {self.table.row(chosen[0])['payee']}" if len(chosen) == 1 else f"{len(chosen)} expenses"
        if dialogs.confirm(self.root, f"Delete {what}?", "This cannot be undone.", ok="Delete", danger=True):
            with self.table.batch():
                for index in chosen:
                    self.table.remove(index)
            self.toast.info(f"Deleted {what}")

    def search(self, text: str) -> None:
        needle = text.strip().casefold()
        self.grid.set_filter(None if not needle else lambda record: needle in f"{record['payee']} {record['category']}".casefold())

    def ask_export(self) -> None:
        path = runtime.SaveDialog(self.root, "Export the rows that are shown", ("CSV|*.csv",), defaultextension=".csv").execute()
        if path:
            self.export(Path(path))

    def export(self, path: Path) -> None:
        try:
            count = self.grid.to_csv(path)
        except OSError as error:
            self.toast.error(f"{path.name} was not written: {error}")
            return
        self.toast.success(f"{count} rows were written to {path.name}")

    # -- what follows the rows

    def refresh(self) -> None:
        """Draw the chart and the status bar again from the rows that the grid shows."""
        view, spent = self.grid.view, {}
        for row in range(view.count()):
            category = view.value(row, "category")
            spent[category] = spent.get(category, 0.0) + (view.value(row, "amount") or 0.0)
        names = sorted(spent, key=lambda name: -spent[name])
        self.chart.set_data(names, {"Spent": [spent[name] for name in names]})
        self.total.text = f"{view.count()} of {self.table.count()} expenses shown, {sum(spent.values()):,.2f} in total"

    def save(self) -> None:
        if not self.saving:
            return
        expenses = [{**row, "date": row["date"].isoformat()} for row in self.table.rows]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            grid_export.write_file(self.path, lambda file: json.dump({"expenses": expenses}, file, indent=2), "utf-8")
        except OSError as error:
            self.toast.error(f"{self.path.name} was not saved: {error}")


def main() -> None:
    root = tk.Tk()
    theme.attach(root, {"mode": "system"})
    Expenses(root, Path(settings.config_root()) / "tkraft-examples" / "expenses.json")
    root.mainloop()


if __name__ == "__main__":
    main()
