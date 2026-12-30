"""Reports: bands, groups, totals over page breaks, exact Decimal, awkward data and the preview."""

from __future__ import annotations

import datetime
import random
import tkinter as tk
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest

from tkraft import model, printing
from tkraft.print_layout import BoxOp, Document, Layout, TextOp
from tkraft.reports import Field, Group, Report


def lines(layout: Layout, page: int) -> list[list[str]]:
    """The texts of a page as lines from the top, each from left to right."""
    found: dict[float, list[tuple[float, str]]] = {}
    for op in layout.pages[page]:
        if isinstance(op, TextOp):
            found.setdefault(round(op.y, 1), []).append((op.x, op.text))
    return [[text for _x, text in sorted(found[y])] for y in sorted(found)]


def all_lines(layout: Layout) -> list[list[str]]:
    return [line for number in range(len(layout.pages)) for line in lines(layout, number)]


def starting(layout: Layout, label: str) -> list[list[str]]:
    return [line for line in all_lines(layout) if line[0] == label]


def laid(report: Report, data: Any) -> Layout:
    return report.document(data).layout()


SALES = [{"region": region, "item": f"{region}-{number}", "amount": Decimal("0.10")} for number in range(100) for region in ("north", "south")]
SIMPLE = dict(fields=["item", Field("amount", format=",.2f")], totals={"amount": "sum"}, date="2030-01-01")


def test_bands_come_in_order_with_their_texts() -> None:
    report = Report(groups=[Group("region", header="Region {value} ({count})", footer="Sum of {value}")], title="Sales",
                    report_header="{count} rows", report_footer="The end of {count}", **SIMPLE)
    layout = laid(report, SALES[:4])
    assert all_lines(layout) == [
        ["Sales"], ["4 rows"], ["item", "amount"],
        ["Region north (2)"], ["north-0", "0.10"], ["north-1", "0.10"], ["Sum of north", "0.20"],
        ["Region south (2)"], ["south-0", "0.10"], ["south-1", "0.10"], ["Sum of south", "0.20"],
        ["Total", "0.40"], ["The end of 4"], ["1 / 1"]]


def test_totals_of_groups_pages_and_report_are_right_over_page_breaks() -> None:
    report = Report(groups=[Group("region")], page_totals={"amount": "sum"}, **SIMPLE)
    layout = laid(report, SALES)
    assert len(layout.pages) > 3
    page_sums = []
    for number in range(len(layout.pages)):
        page = lines(layout, number)
        assert page[0] == ["item", "amount"]  # the headings are on every page
        rows = sum(line[0].startswith(("north-", "south-")) for line in page)
        total = next(line for line in page if line[0] == "Page total")
        assert Decimal(total[1]) == Decimal("0.10") * rows
        page_sums.append(Decimal(total[1]))
        assert page.index(total) == len(page) - 2  # the last thing above the page footer
    assert sum(page_sums) == Decimal("20.00")
    assert starting(layout, "Total north") == [["Total north", "10.00"]]
    assert starting(layout, "Total south") == [["Total south", "10.00"]]
    assert starting(layout, "Total") == [["Total", "20.00"]]
    names = [line[0] for line in all_lines(layout) if line[0].startswith(("north-", "south-"))]
    assert names == [f"north-{n}" for n in range(100)] + [f"south-{n}" for n in range(100)]


def test_decimal_values_are_added_exactly() -> None:
    values = [Decimal("0.1")] * 10 + [Decimal("100000000000000000000000000000.001"), Decimal("-100000000000000000000000000000")]
    report = Report(["name", "amount", Field("so_far", running="amount")], totals={"amount": "sum"})
    layout = laid(report, [{"name": "n", "amount": value} for value in values])
    assert starting(layout, "Total") == [["Total", "1.001"]]
    assert all_lines(layout)[-3] == ["n", "-100000000000000000000000000000", "1.001"]


def test_every_function_and_several_to_a_field() -> None:
    report = Report(["name", Field("count", format=",d"), "price"], totals={"count": ("sum", "avg"), "price": ("sum", "min", "max", "count")})
    rows = [{"name": "a", "count": 1, "price": Decimal("2.5")}, {"name": "b", "count": 2, "price": Decimal("7")}, {"name": "c", "count": None, "price": None}]
    layout = laid(report, rows)
    assert [line for line in all_lines(layout) if line[0] in ("Total", "Average", "Lowest", "Highest", "Count")] == [
        ["Total", "3", "9.5"], ["Average", "1.50"], ["Lowest", "2.5"], ["Highest", "7"], ["Count", "2"]]
    one = laid(Report(["name", "count", "price"], totals={"count": "count", "price": "avg"}), rows)
    assert starting(one, "Total") == [["Total", "2", "4.75"]]


def test_a_total_in_the_first_column_has_its_words_on_a_line_of_their_own() -> None:
    report = Report(["amount", "name"], groups=[Group("kind")], totals={"amount": "sum"})
    layout = laid(report, [{"amount": 3, "name": "a", "kind": "x"}])
    assert all_lines(layout)[:-1] == [["amount", "name"], ["x"], ["3", "a"], ["Total x"], ["3"], ["Total"], ["3"]]


def test_nested_groups_stand_together_in_the_order_they_first_appear() -> None:
    rows = [{"a": a, "b": b, "n": n} for n, (a, b) in enumerate([("z", 1), ("y", 1), ("z", 2), ("y", 1), ("z", 1)])]
    report = Report(["n"], groups=[Group("a", footer=""), Group("b", header="b{value}", footer="")])
    assert [line[0] for line in all_lines(laid(report, rows))[:-1]] == ["n", "z", "b1", "0", "4", "b2", "2", "y", "b1", "1", "3"]


def test_values_that_look_alike_are_different_groups_and_nan_is_one() -> None:
    rows = [{"g": value, "n": 1} for value in (1, True, float("nan"), float("nan"), [1], [1], None)]
    report = Report(["n"], groups=[Group("g", header="<{value}>", footer="{count}")])
    headers = [line[0] for line in all_lines(laid(report, rows)) if line[0].startswith("<")]
    assert headers == ["<1>", "<True>", "<nan>", "<[1]>", "<>"]


def test_running_totals_start_again_at_a_group() -> None:
    fields = ["g", Field("n"), Field("all", running="n"), Field("here", running="n", reset="g")]
    rows = [{"g": "a", "n": 1}, {"g": "b", "n": 10}, {"g": "a", "n": 2}, {"g": "b", "n": None}]
    layout = laid(Report(fields, groups=[Group("g", header="", footer="")]), rows)
    assert all_lines(layout)[1:-1] == [["a", "1", "1", "1"], ["a", "2", "3", "3"], ["b", "10", "13", "10"], ["b", "13", "10"]]


def test_page_break_before_a_group() -> None:
    report = Report(["item"], groups=[Group("region", page_break=True)])
    layout = laid(report, SALES[:6])
    assert [lines(layout, number)[:2] for number in range(2)] == [[["item"], ["north"]], [["item"], ["south"]]]
    assert len(layout.pages) == 2


@pytest.mark.parametrize("height", range(150, 420, 7))
def test_a_header_keeps_its_first_row_and_a_footer_its_last_row(height: int) -> None:
    rows = [{"g": f"g{number // 3}", "item": f"row{number}", "n": 1} for number in range(30)]
    report = Report(["item", "n"], groups=[Group("g", header="head {value}", footer="foot {value}")], totals={"n": "sum"}, paper=(300, height), margins=20, footer="")
    layout = laid(report, rows)
    for number in range(len(layout.pages)):
        names = [line[0] for line in lines(layout, number)][1:]
        assert not names[-1].startswith("head")
        assert not names[0].startswith(("foot", "Total"))
    assert [line[0] for line in all_lines(layout) if line[0].startswith("row")] == [f"row{n}" for n in range(30)]


def test_nothing_is_drawn_below_the_bottom_margin() -> None:
    rows = [{"g": n % 4, "item": "word " * (n * 7 % 40), "n": n} for n in range(120)]
    report = Report(["item", "n"], groups=[Group("g")], totals={"n": ("sum", "max")}, page_totals={"n": "sum"}, paper="A5", margins=30, footer="")
    layout = laid(report, rows)
    for page in layout.pages:
        assert all(op.y <= layout.height - 30 + 0.5 for op in page if isinstance(op, TextOp | BoxOp))


def test_a_row_taller_than_what_is_left_moves_and_one_taller_than_a_page_is_cut() -> None:
    size = dict(paper=(300, 300), margins=20, footer="")
    rows = [{"item": f"row{n}"} for n in range(7)] + [{"item": "tall " * 100}]
    layout = laid(Report(["item"], **size), rows)
    first = [line[0] for line in lines(layout, 0)]
    assert first[-1] == "row6" and not any("tall" in text for text in first)
    assert lines(layout, 1)[1][0].startswith("tall")
    huge = [{"item": "word " * 2000, "n": 5}]
    cut = laid(Report(["item", "n"], page_totals={"n": "sum"}, totals={"n": "sum"}, **size), huge)
    words = sum(text.split().count("word") for line in all_lines(cut) for text in line)
    assert words == 2000 and len(cut.pages) > 3
    assert all(lines(cut, number)[0][-1] == "n" for number in range(len(cut.pages)))
    assert starting(cut, "Page total") == [["Page total", "5"]]  # a row counts once, where it starts


@pytest.mark.parametrize("data", [None, [], (), iter(()), model.TableModel(["region", "item", "amount"], [])])
def test_no_data_says_so_and_totals_nothing(data: Any) -> None:
    layout = laid(Report(groups=[Group("region")], title="Empty", page_totals={"amount": "sum"}, **SIMPLE), data)
    assert all_lines(layout) == [["Empty"], ["item", "amount"], ["There are no rows."], ["Total", "0.00"], ["1 / 1"]]


def test_a_report_without_fields_and_without_rows_is_a_title_and_a_note() -> None:
    assert all_lines(laid(Report(title="T"), None))[:2] == [["T"], ["There are no rows."]]


def test_ten_thousand_rows() -> None:
    rnd = random.Random(4)
    rows = [{"g": f"g{n // 250}", "item": f"item {n}", "amount": Decimal(rnd.randrange(1, 99999)) / 100} for n in range(10_000)]
    calls = []
    document = Report(groups=[Group("g")], page_totals={"amount": "sum"}, **SIMPLE).document(rows)
    layout = document.layout(lambda: calls.append(1))
    total = sum((row["amount"] for row in rows), Decimal(0))
    assert starting(layout, "Total")[-1] == ["Total", f"{total:,.2f}"]
    paged = sum(Decimal(line[1].replace(",", "")) for line in starting(layout, "Page total"))
    assert paged == total
    assert sum(line[0].startswith("item ") for line in all_lines(layout)) == 10_000
    assert len(calls) > 20 and layout is document.layout()


def test_a_model_dataclasses_tuples_and_calculated_values() -> None:
    table = model.TableModel([{"key": "day", "heading": "Day", "type": "date", "format": "%d/%m"}, {"key": "paid", "type": "bool", "format": "yes;no"},
                              {"key": "n", "type": "int"}, {"key": "twice", "formula": "n * 2"}], [{"day": datetime.date(2030, 3, 4), "paid": True, "n": 4}])
    assert all_lines(laid(Report(), table))[:2] == [["Day", "paid", "n", "twice"], ["04/03", "yes", "4", "8"]]

    @dataclass
    class Line:
        name: str
        price: int
        count: int

    report = Report(["name", Field("price", hidden=True), "count", Field("sum", formula="price * count"), Field("big", formula=lambda row: row.price > 2)])
    assert all_lines(laid(report, [Line("tea", 3, 2), Line("gum", 1, None)]))[1:3] == [["tea", "2", "6", "True"], ["gum", "False"]]
    tuples = Report([Field("kind", hidden=True), "name", "n"], groups=[Group("kind")], totals={"n": "sum"})
    assert all_lines(laid(tuples, [("x", "a", 1), ("x", "b", 2)]))[1:5] == [["x"], ["a", "1"], ["b", "2"], ["Total x", "3"]]


def test_the_data_is_read_once_when_the_document_is_made() -> None:
    rows = [{"n": 1}]
    document = Report(["n"]).document(rows)
    rows[0]["n"] = 9
    rows.append({"n": 2})
    assert all_lines(document.layout())[:2] == [["n"], ["1"]]


@pytest.mark.parametrize(("options", "message"), [
    (dict(fields=["a", "a"]), "twice"),
    (dict(fields="a"), "must be lists"),
    (dict(fields=[{"key": "a", "colour": 1}]), "no colour"),
    (dict(fields=["a"], totals={"b": "sum"}), "not a printed field"),
    (dict(fields=["a"], totals={"a": "median"}), "function is one of"),
    (dict(fields=["a"], page_totals=["a"]), "must map"),
    (dict(fields=["a"], groups=["a", "a"]), "two groups"),
    (dict(fields=[Field("a", running="b")]), "not a field"),
    (dict(fields=["a", Field("b", running="a", reset="a")]), "not a group"),
    (dict(groups=["b"], fields=["a", Field("b", running="a")]), "running field"),
    (dict(paper="A99"), "A99"),
    (dict(margins=900), "no room"),
])
def test_a_wrong_description_is_refused(options: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Report(**options)


@pytest.mark.parametrize(("report", "data", "message"), [
    (Report(["a"]), "text", "must be rows"),
    (Report(["a"]), {"a": 1}, "must be rows"),
    (Report(["a"]), 7, "must be rows"),
    (Report(["a"]), [{"b": 1}], "no 'a'"),
    (Report(["a"], groups=["g"]), [{"a": 1}], "no 'g'"),
    (Report(["a"]), model.TableModel(["b"], []), "no 'a'"),
    (Report(["a"]), [(1,), "xy"], "row 2 has no 'a'"),
        (Report(["a"]), [None], "row 1 has no 'a'"),
    (Report(["a", Field("b", formula="a + 'x'")]), [{"a": 1}], "field 'b', row 1: TypeError"),
    (Report(["a", Field("b", formula="c + 1"), Field("c", formula="a")]), [{"a": 1}], "calculated after"),
    (Report(["a"], report_header="{nope}"), [], "nope"),
    (Report(["a"], groups=[Group("a", footer="{nope}")]), [], "nope"),
])
def test_wrong_data_is_refused(report: Report, data: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        report.document(data)


def test_a_field_called_count_leaves_the_count_of_rows_and_a_long_header_stays_on_the_page() -> None:
    report = Report(["count"], groups=[Group("g", header="{value}", footer="")], report_header="{count} rows", paper=(300, 300), margins=20, footer="")
    layout = laid(report, [{"g": "long " * 2000, "count": 1}])
    assert ["1 rows"] in all_lines(layout)
    assert all(op.y <= 280.5 for page in layout.pages for op in page if isinstance(op, TextOp))
    assert starting(layout, "1") == [["1"]]


def test_nothing_is_added_to_the_document_by_hand() -> None:
    with pytest.raises(ValueError, match="Report"):
        Report(["a"]).document([]).paragraph("more")


def test_the_preview_shows_it_and_page_setup_lays_it_out_again(tk_root: tk.Tk, tmp_path: Any) -> None:
    document = Report(["item", "amount"], totals={"amount": "sum"}, title="Sales").document(SALES[:60])
    assert isinstance(document, Document)
    preview = printing.PrintPreview(tk_root, document)

    def wait(pages: int) -> None:
        for _ in range(2000):
            tk_root.update()
            if preview.pages.layout is not None and len(preview.pages.layout.pages) == pages:
                return
            tk_root.after(5)
        raise AssertionError("the preview did not show the report")

    wait(len(document.layout().pages))
    before = len(document.layout().pages)
    document.setup(paper="A5")
    preview.refresh()
    assert len(document.layout().pages) > before
    wait(len(document.layout().pages))
    preview.destroy()
    document.save(tmp_path / "sales.pdf")
    assert (tmp_path / "sales.pdf").read_bytes().startswith(b"%PDF")


def test_a_group_header_is_not_left_behind_by_a_row_almost_as_tall_as_a_page() -> None:
    report = Report(["t"], groups=["g"], paper="A5")
    for height in range(28, 42):
        tall = "\n".join(f"L{number}" for number in range(height))
        layout = laid(report, [{"g": "A", "t": "x"}, {"g": "B", "t": tall}])
        for page in range(len(layout.pages)):
            found = [line[0] for line in lines(layout, page)]
            assert "B" not in found or "L0" in found, f"{height} lines: the header of B is alone on page {page + 1}"


def test_the_page_total_keeps_its_label_when_the_first_column_is_totalled() -> None:
    report = Report(["amount", "item"], page_totals={"amount": "sum"}, paper="A5")
    layout = laid(report, [{"amount": number, "item": "a"} for number in range(1, 80)])
    for page in range(len(layout.pages)):
        found = lines(layout, page)
        assert ["Page total"] in found, f"page {page + 1}"
    assert max(op.y for ops in layout.pages for op in ops if isinstance(op, TextOp)) < layout.height - 20


def test_rows_of_a_blank_group_do_not_look_like_part_of_the_group_above() -> None:
    found = all_lines(laid(Report(["item"], groups=["g"]), [{"g": "North", "item": "a"}, {"g": None, "item": "b"}]))
    assert found.index(["a"]) < found.index(["(none)"]) < found.index(["b"])


def test_no_rows_and_no_fields_is_an_empty_report_and_not_an_error() -> None:
    report = Report(groups=[Group("region", footer="{region}")], totals={"amount": "sum"}, page_totals={"amount": "sum"})
    assert ["There are no rows."] in all_lines(laid(report, []))
