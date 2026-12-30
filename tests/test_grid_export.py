"""DataGrid.to_xlsx: the rows and columns of to_csv, with typed values."""

from __future__ import annotations

import datetime
import decimal
import io
import tkinter as tk
import zipfile
from pathlib import Path
from typing import Any

import pytest

from tkraft import xlsx
from tkraft.grid import DataGrid

D = datetime.date
COLUMNS: list[Any] = [
    {"key": "name", "heading": "Name"}, {"key": "count", "heading": "Count", "type": "int", "format": ",d"},
    {"key": "price", "heading": "Price", "type": "float", "format": ",.2f"}, {"key": "due", "heading": "Due", "type": "date", "format": "%d.%m.%Y"},
    {"key": "paid", "heading": "Paid", "type": "bool"}, {"key": "exact", "heading": "Exact"},
]
ROWS = [
    {"name": "=HYPERLINK(1)", "count": 1200, "price": 2.5, "due": D(2030, 1, 31), "paid": True, "exact": decimal.Decimal("1.50")},
    {"name": "Bo", "count": None, "price": "", "due": None, "paid": False, "exact": None},
    {"name": "Cy", "count": 3, "price": 4.0, "due": D(2030, 2, 1), "paid": None, "exact": "x"},
]


def read(grid: DataGrid, **options: Any) -> tuple[int, list[list[Any]], str, str]:
    handle = io.BytesIO()
    count = grid.to_xlsx(handle, **options)
    with zipfile.ZipFile(handle) as package:
        sheet, styles = package.read("xl/worksheets/sheet1.xml").decode(), package.read("xl/styles.xml").decode()
    handle.seek(0)
    return count, xlsx.read(handle)["Sheet1"].rows(), sheet, styles


def test_values_are_typed_and_headings_are_bold_and_frozen(tk_root: tk.Tk) -> None:
    grid = DataGrid(tk_root, columns=COLUMNS, rows=ROWS)
    count, rows, sheet, styles = read(grid)
    assert count == 3
    assert rows == [["Name", "Count", "Price", "Due", "Paid", "Exact"], ["=HYPERLINK(1)", 1200, 2.5, D(2030, 1, 31), True, 1.5],
                    ["Bo", None, None, None, False, None], ["Cy", 3, 4.0, D(2030, 2, 1), None, "x"]]
    assert "<f>" not in sheet and 'state="frozen"' in sheet
    assert 'formatCode="#,##0.00"' in styles and 'formatCode="#,##0"' in styles and 'formatCode="dd\\.mm\\.yyyy"' in styles


def test_the_choice_of_rows_and_columns_is_that_of_to_csv(tk_root: tk.Tk, tmp_path: Path) -> None:
    grid = DataGrid(tk_root, columns=COLUMNS, rows=ROWS, selectmode="extended")
    grid.hide_column("price")
    grid.sort("name", True)
    names = [row[0] for row in read(grid)[1]]
    assert names == ["Name", "Cy", "Bo", "=HYPERLINK(1)"]
    assert "Price" not in read(grid)[1][0] and "Price" in read(grid, visible_only=False)[1][0]
    grid.value = [1]
    count, rows, sheet, _styles = read(grid, selected_only=True, headings=False)
    assert count == 1 and rows[0][0] == "Bo" and "frozen" not in sheet
    grid.set_filter_text("name", "cy")
    assert read(grid)[1][1:] == [["Cy", 3, D(2030, 2, 1), None, "x"]]
    path = tmp_path / "a.xlsx"
    assert grid.to_xlsx(path) == 1 and xlsx.read(path)["Sheet1"].get(1, 0) == "Cy"


def test_text_from_a_database_is_read_by_the_type_of_its_column(tk_root: tk.Tk) -> None:
    grid = DataGrid(tk_root, columns=COLUMNS[:5])
    from tkraft import model

    grid.model = model.TableModel(COLUMNS[:5], [{"name": "7", "count": "12", "price": "n/a", "due": "31.01.2030", "paid": "yes"}])
    assert read(grid)[1][1] == ["7", 12, "n/a", D(2030, 1, 31), True]


def test_an_empty_grid_and_a_wrong_target(tk_root: tk.Tk) -> None:
    grid = DataGrid(tk_root, columns=COLUMNS)
    assert read(grid)[:2] == (0, [["Name", "Count", "Price", "Due", "Paid", "Exact"]])
    with pytest.raises(ValueError, match="path"):
        grid.to_xlsx(None)
