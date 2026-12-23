"""Customers and their orders: two grids as master and detail, record sets, a checked form with a lookup, and a JSON file."""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import (
    cards,
    dialogs,
    feedback,
    fields,
    grid_export,
    look,
    lookup,
    panes,
    pickers,
    press,
    records,
    settings,
    table,
    theme,
    toast,
    validate,
)
from tkraft import grid as datagrid

CUSTOMER_COLUMNS = [
    {"key": "id", "heading": "No.", "type": "int", "editable": False, "width": 44},
    {"key": "name", "heading": "Name", "required": True, "message": "A customer needs a name.", "width": 140},
    {"key": "email", "heading": "Email", "pattern": r"^[^@\s]+@[^@\s]+\.[^@\s]+$", "message": "This is not an email address.", "width": 190},
    {"key": "city", "heading": "City", "width": 90},
]
ORDER_COLUMNS = [
    {"key": "id", "heading": "Order", "type": "int", "width": 64},
    {"key": "customer", "heading": "Customer", "type": "int"},
    {"key": "date", "heading": "Date", "type": "date", "width": 100},
    {"key": "item", "heading": "Item", "width": 190},
    {"key": "quantity", "heading": "Quantity", "type": "int", "width": 80},
    {"key": "price", "heading": "Price", "type": "float", "format": ",.2f", "width": 80},
    {"key": "total", "heading": "Total", "type": "float", "format": ",.2f", "formula": "quantity * price", "width": 96},
]
# What the form asks of every field of an order, with the message that is shown next to the field.
RULES = {
    "customer": {"required": True, "message": "Choose the customer."},
    "date": {"required": True, "message": "An order needs a date."},
    "item": {"required": True, "message": "Say what was ordered."},
    "quantity": {"required": True, "minimum": 1, "message": "At least 1."},
    "price": {"required": True, "minimum": "0.01", "message": "More than zero."},
}


def seed() -> dict[str, list[dict[str, Any]]]:
    customers = [(1, "Ada Lovelace", "ada@analytical.example", "London"), (2, "Grace Hopper", "grace@cobol.example", "New York"),
                 (3, "Katherine Johnson", "katherine@orbit.example", "Hampton"), (4, "Linus Torvalds", "", "Portland")]
    orders = [(1001, 1, 12, "Punched cards, box of 500", 4, 18.5), (1002, 1, 5, "Brass gear set", 1, 129.0), (1003, 2, 9, "Compiler manual", 2, 42.0),
              (1004, 2, 3, "Nanosecond wire, 30 cm", 25, 0.8), (1005, 3, 7, "Slide rule", 1, 64.9), (1006, 3, 1, "Graph paper, 100 sheets", 3, 7.25)]
    today = datetime.date.today()
    return {"customers": [dict(zip(("id", "name", "email", "city"), customer)) for customer in customers],
            "orders": [{"id": number, "customer": customer, "date": today - datetime.timedelta(days=ago), "item": item, "quantity": quantity, "price": price}
                       for number, customer, ago, item, quantity, price in orders]}


def read(path: Path) -> dict[str, list[dict[str, Any]]]:
    """The customers and orders of a file. Anything that is not what this program wrote raises an error."""
    data = json.loads(path.read_text(encoding="utf-8"))
    customers = [{"id": int(one["id"]), "name": str(one["name"]), "email": str(one["email"]), "city": str(one["city"])} for one in data["customers"]]
    orders = [{"id": int(one["id"]), "customer": int(one["customer"]), "date": datetime.date.fromisoformat(one["date"]), "item": str(one["item"]),
               "quantity": int(one["quantity"]), "price": float(one["price"])} for one in data["orders"]]
    known, numbers = {customer["id"] for customer in customers}, {order["id"] for order in orders}
    if len(known) < len(customers) or len(numbers) < len(orders):
        raise ValueError("a number is used twice")
    if any(order["customer"] not in known or order["quantity"] < 1 or not order["price"] > 0 for order in orders):
        raise ValueError("an order has no customer, no quantity or no price")
    return {"customers": customers, "orders": orders}


def load(path: Path) -> tuple[dict[str, list[dict[str, Any]]], str]:
    """What is in the file and nothing to say, or the first customers and what went wrong with the file."""
    if not path.exists():
        return seed(), ""
    try:
        return read(path), ""
    except (OSError, ValueError, KeyError, TypeError) as error:
        kept = path.with_name(path.name + ".broken")
        try:
            path.replace(kept)  # the next save must not destroy what somebody may want to repair
        except OSError:
            return seed(), f"{path.name} could not be read ({error}) and could not be moved out of the way. Nothing is saved in this session."
        return seed(), f"{path.name} could not be read ({error}). It is kept as {kept.name}, and these are sample customers."


class Orders:
    def __init__(self, root: tk.Tk, path: Path) -> None:
        self.root, self.path = root, path
        data, problem = load(path)
        self.saving = not (problem and path.exists())  # a broken file that is still in its place is not written over
        self.customers = table.MemoryTable(root, "customers", CUSTOMER_COLUMNS, data["customers"])
        self.orders = table.MemoryTable(root, "orders", ORDER_COLUMNS, data["orders"])
        self.customer_id: int | None = None  # whose orders are shown
        self.is_new = True  # the form holds an order that is not in the table yet
        root.title("Customers and orders")
        root.geometry(f"{look.px(root, 1320)}x{look.px(root, 740)}")
        self.toast = toast.Toast(root)
        if problem:
            feedback.Alert(root, "The file was not used", problem, "warning", closable=True).pack(fill="x", padx=look.px(root, 12), pady=(look.px(root, 12), 0))
        split = panes.Panes(root)
        split.pack(fill="both", expand=True, padx=look.px(root, 6), pady=look.px(root, 6))
        left, right = ttk.Frame(split), ttk.Frame(split)
        split.add_pane(left, size=look.px(root, 570), minsize=look.px(root, 320), weight=1)
        split.add_pane(right, size=look.px(root, 741), minsize=look.px(root, 520), weight=2)
        self.build_customers(cards.Card(left, title="Customers", subtitle="Double-click a cell to change it"))
        self.order_card = cards.Card(right, title="Orders")
        self.build_form(cards.Card(right))  # packed first, at the bottom: the grid above it takes what is left
        self.build_orders(self.order_card)
        # From here on the selected row of each grid is the current row of its record set.
        records.attach(self.order_grid, self.orders)
        records.attach(self.customer_grid, self.customers)
        self.customers.subscribe(lambda _event: self.show_customer())
        self.customers.model.subscribe(lambda _change: self.save())  # a cell that was changed in the grid
        self.show_customer()

    def build_customers(self, card: cards.Card) -> None:
        gap = look.px(self.root, 6)
        card.pack(fill="both", expand=True, padx=gap, pady=gap)
        bar = ttk.Frame(card.body, style="Surface.TFrame")
        bar.pack(fill="x", pady=(0, 2 * gap))
        press.Button(bar, "Add customer", self.add_customer, icon="plus").pack(side="left")
        press.Button(bar, "Delete customer", self.delete_customer, icon="trash").pack(side="left", padx=gap)
        self.customer_grid = datagrid.DataGrid(card.body, editable=True, empty_text="No customers")
        self.customer_grid.pack(fill="both", expand=True)

    def build_orders(self, card: cards.Card) -> None:
        gap = look.px(self.root, 6)
        card.pack(fill="both", expand=True, padx=gap, pady=gap)
        self.order_grid = datagrid.DataGrid(card.body, model=self.orders.model, empty_text="No orders yet", footer=[{"key": "total", "function": "sum"}])
        self.order_grid.hide_column("customer")  # the card says whose orders these are
        self.order_grid.on_select = self.order_selected
        self.order_grid.pack(fill="both", expand=True)

    def build_form(self, card: cards.Card) -> None:
        gap = look.px(self.root, 6)
        card.pack(side="bottom", fill="x", padx=gap, pady=gap)
        form = card.body
        self.form_card, self.rules = card, validate.attach(form)
        self.inputs: dict[str, Any] = {
            "customer": lookup.LookupCombo(form, model=self.customers.model, key="id", text="name"),
            "date": pickers.DateField(form),
            "item": fields.LabeledEntry(form, placeholder="What was ordered"),
            "quantity": fields.NumberEntry(form, mode="integer", justify="left"),
            "price": fields.NumberEntry(form, justify="left"),
        }
        places = {"customer": (0, 0, 2), "date": (0, 2, 2), "item": (2, 0, 2), "quantity": (2, 2, 1), "price": (2, 3, 1)}  # row, column and columns taken
        form.columnconfigure((0, 1, 2, 3), weight=1, uniform="quarter")
        for key, (row, column, span) in places.items():
            left = 2 * gap if column else 0  # room between two fields, none at the edges of the card
            ttk.Label(form, text=self.orders.model.column(key).heading, style="Muted.TLabel").grid(row=row, column=column, sticky="w", padx=(left, 0), pady=(2 * gap, gap))
            self.inputs[key].grid(row=row + 1, column=column, columnspan=span, sticky="ew", padx=(left, 0), pady=(0, 2 * gap))
        bar = ttk.Frame(form, style="Surface.TFrame")
        bar.grid(row=4, column=0, columnspan=4, sticky="e", pady=(2 * gap, 0))
        press.Button(bar, "Delete order", self.delete_order, icon="trash").pack(side="left")
        press.Button(bar, "New order", lambda: self.order_grid.clear_selection() or self.fill(None), icon="plus").pack(side="left", padx=2 * gap)
        press.Button(bar, "Save order", self.save_order, kind="accent", icon="check").pack(side="left")

    # -- the master: one customer

    def show_customer(self) -> None:
        """Show the orders of the current customer. It runs after every change of the customers, so it does little when the customer is the same."""
        customer = self.customers.record
        self.order_card.title = f"Orders of {customer['name']}" if customer else "Orders"
        number = customer["id"] if customer else None
        if number == self.customer_id:
            return
        self.customer_id = number
        self.order_grid.set_filter(lambda order: order["customer"] == number)
        if self.order_grid.row_count:
            self.order_grid.select(0)
        else:
            self.fill(None)

    def add_customer(self) -> None:
        name = dialogs.InputDialog(self.root, title="New customer", prompt="Name:", required=True).execute()
        if name is None:
            return
        number = max(self.customers.values_of("id"), default=0) + 1
        self.customers.model.append({"id": number, "name": name.strip(), "email": "", "city": ""})
        self.customers.select(self.customers.find(id=number))
        self.toast.success(f"{name.strip()} was added. Double-click the other cells to fill them.")

    def delete_customer(self) -> None:
        customer = self.customers.record
        if customer is None:
            self.toast.warning("There is no customer to delete")
            return
        theirs = [index for index, owner in enumerate(self.orders.values_of("customer")) if owner == customer["id"]]
        detail = f"The {len(theirs)} orders of this customer are deleted as well." if theirs else "This customer has no orders."
        if dialogs.confirm(self.root, f"Delete {customer['name']}?", detail, ok="Delete", danger=True):
            with self.orders.model.batch():
                for index in reversed(theirs):
                    self.orders.model.remove(index)
            self.customers.delete()
            self.toast.info(f"{customer['name']} was deleted")

    # -- the detail: one order in the form

    def order_selected(self, rows: list[int]) -> None:
        self.fill(self.orders.record if rows else None)

    def fill(self, order: dict[str, Any] | None) -> None:
        """Put an order in the form, or the start of a new one for the customer on show."""
        self.is_new = order is None
        order = order or {"customer": self.customer_id, "date": datetime.date.today(), "item": "", "quantity": 1, "price": None}
        for key, field in self.inputs.items():
            field.value = order[key]
            self.rules.add(field, **RULES[key])  # adding the rules again takes away a message from the order before
        self.form_card.title = "New order" if self.is_new else f"Order {order['id']}"

    def save_order(self) -> None:
        if not self.rules.validate_all():
            return
        order = {key: field.value for key, field in self.inputs.items()}
        order.update(item=order["item"].strip(), price=float(order["price"]))
        if self.is_new:
            order["id"] = max(self.orders.values_of("id"), default=1000) + 1
            self.orders.model.append(order)
        else:
            order["id"] = self.orders.field("id")
            for key in self.inputs:
                self.orders.set_field(key, order[key])
            self.orders.post()
        self.save()
        self.show_order(order)
        self.toast.success(f"Order {order['id']} was saved")

    def show_order(self, order: dict[str, Any]) -> None:
        """Go to an order wherever it is now: a save may have given it to another customer."""
        self.customers.select(self.customers.find(id=order["customer"]))
        shown = self.order_grid.view_index_of(self.orders.find(id=order["id"]))
        if shown is not None:
            self.order_grid.select(shown)
            self.order_grid.see(shown)

    def delete_order(self) -> None:
        if self.is_new or not self.order_grid.selection:
            self.toast.warning("Select the order to delete first")
            return
        order = self.orders.record
        if dialogs.confirm(self.root, f"Delete order {order['id']}?", f"{order['quantity']} of {order['item']}", ok="Delete", danger=True):
            row = self.order_grid.selection[0]
            self.orders.delete()
            self.save()
            if self.order_grid.row_count:
                self.order_grid.select(min(row, self.order_grid.row_count - 1))  # the order that took its place, or the last one
            else:
                self.fill(None)
            self.toast.info(f"Order {order['id']} was deleted")

    def save(self) -> None:
        if not self.saving:
            return
        stored = [column["key"] for column in ORDER_COLUMNS if "formula" not in column]  # the total is worked out, not kept
        orders = [{key: order[key] for key in stored} | {"date": order["date"].isoformat()} for order in self.orders.model.rows]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            grid_export.write_file(self.path, lambda file: json.dump({"customers": self.customers.model.rows, "orders": orders}, file, indent=2), "utf-8")
        except OSError as error:
            self.toast.error(f"{self.path.name} was not saved: {error}")


def main() -> None:
    root = tk.Tk()
    theme.attach(root, {"mode": "system"})
    Orders(root, Path(settings.config_root()) / "tkraft-examples" / "orders.json")
    root.mainloop()


if __name__ == "__main__":
    main()
