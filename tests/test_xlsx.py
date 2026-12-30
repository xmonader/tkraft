"""xlsx: what is written and read back, files made by others, and files that are hostile."""

from __future__ import annotations

import datetime
import decimal
import io
import math
import os
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import pytest

from tkraft import xlsx

D, T, S = datetime.date, datetime.time, datetime.datetime
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def written(*sheets: xlsx.Worksheet) -> bytes:
    handle = io.BytesIO()
    xlsx.write(handle, list(sheets))
    return handle.getvalue()


def back(data: bytes, **limits: Any) -> xlsx.Workbook:
    return xlsx.read(io.BytesIO(data), **limits)


def part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        return package.read(name).decode()


def test_every_type_comes_back_as_it_went(tmp_path: Path) -> None:
    row = ["Tea", -3, 2.5, decimal.Decimal("2.25"), True, False, D(2030, 1, 31), T(13, 45, 10), S(2030, 1, 31, 8, 5, 1, 500000), None, "last"]
    path = tmp_path / "a.xlsx"
    xlsx.write(path, xlsx.Worksheet("One", [row]))
    sheet = xlsx.read(path)["One"]
    assert sheet.rows() == [[*row[:3], 2.25, *row[4:]]]
    assert [type(value) for value in sheet.rows()[0][:3]] == [str, int, float]
    assert (0, 9) not in sheet.cells


def test_a_text_that_looks_like_a_formula_stays_a_text() -> None:
    data = written(xlsx.Worksheet("s", [["=1+1", "+2", "@x", xlsx.Formula("=A1&B1"), xlsx.Formula("SUM(1,2)", 3)]]))
    sheet = back(data)["s"]
    assert [sheet.get(0, n) for n in range(3)] == ["=1+1", "+2", "@x"]
    assert sheet.formulas == {(0, 3): "A1&B1", (0, 4): "SUM(1,2)"}
    assert sheet.get(0, 4) == 3 and sheet.get(0, 3) is None
    assert part(data, "xl/worksheets/sheet1.xml").count("<f>") == 2


def test_awkward_texts_and_numbers_lose_nothing() -> None:
    texts = ["  spaced  ", "a\nb\tc", "cr\r\nlf", "nul\x00bell\x07", "_x0041_", "_x005F_x0041_", "<a>&\"'", "\U0001F600", "lone \ud800", "\ufffe"]
    sheet = back(written(xlsx.Worksheet("s", [texts])))["s"]
    assert sheet.rows()[0] == [*texts[:8], "lone \ufffd", texts[9]]
    odd = [10**20, -(2**53), 2**53 + 1, math.nan, math.inf, decimal.Decimal("NaN"), D(1899, 12, 31), S(2030, 1, 1, tzinfo=datetime.UTC)]
    found = back(written(xlsx.Worksheet("s", [odd])))["s"].rows()[0]
    assert found[:3] == [str(10**20), -(2**53), str(2**53 + 1)]
    assert found[3:6] == ["#NUM!"] * 3 and all(isinstance(value, xlsx.CellError) for value in found[3:6])
    assert found[6:] == ["1899-12-31", "2030-01-01T00:00:00+00:00"]


def test_dates_around_the_29_february_1900_that_never_was() -> None:
    days = [D(1900, 1, 1), D(1900, 2, 28), D(1900, 3, 1), D(9999, 12, 31)]
    data = written(xlsx.Worksheet("s", [days]))
    assert back(data)["s"].rows()[0] == days
    xml = part(data, "xl/worksheets/sheet1.xml")
    assert "<v>1</v>" in xml and "<v>59</v>" in xml and "<v>61</v>" in xml


def test_names_widths_header_and_formats() -> None:
    data = written(xlsx.Worksheet("Data & <1>", [["a", "b"], [1234.5, 2]], widths=[20, None], formats={0: "#,##0.00"}, header=True),
                   xlsx.Worksheet("Two", [], widths={3: 7.5}))
    assert back(data).names == ["Data & <1>", "Two"]
    first = part(data, "xl/worksheets/sheet1.xml")
    assert '<pane ySplit="1" topLeftCell="A2"' in first and 'state="frozen"' in first
    assert '<col min="1" max="1" width="20" customWidth="1"/>' in first and 'min="2"' not in first
    styles = part(data, "xl/styles.xml")
    assert 'formatCode="#,##0.00"' in styles and "<b/>" in styles
    assert 'r="A1" s="1" t="s"' in first and 'r="A2" s="2"' in first  # bold heading, formatted number
    assert 'min="4" max="4" width="7.5"' in part(data, "xl/worksheets/sheet2.xml")


@pytest.mark.parametrize("name", ["", "   ", "a" * 32, "a/b", "a[1]", "'a", "a'", "History", "x?y", 5])
def test_a_sheet_name_that_a_spreadsheet_refuses(name: Any) -> None:
    with pytest.raises(ValueError, match="sheet"):
        written(xlsx.Worksheet(name, []))


def test_bad_arguments() -> None:
    with pytest.raises(ValueError, match="Two sheets"):
        written(xlsx.Worksheet("a", []), xlsx.Worksheet("A", []))
    with pytest.raises(ValueError, match="at least one"):
        written()
    with pytest.raises(ValueError, match="32767"):
        written(xlsx.Worksheet("a", [["x" * 32768]]))
    with pytest.raises(ValueError, match="width"):
        written(xlsx.Worksheet("a", [], widths=[0]))
    with pytest.raises(ValueError, match="row is a list"):
        written(xlsx.Worksheet("a", ["abc"]))
    with pytest.raises(ValueError, match="columns"):
        written(xlsx.Worksheet("a", [[1] * 16385]))
    with pytest.raises(ValueError, match="formula"):
        xlsx.Formula("=")
    with pytest.raises(ValueError, match="path"):
        xlsx.write(3, xlsx.Worksheet("a"))


def test_a_file_that_fails_half_way_leaves_the_good_one(tmp_path: Path) -> None:
    path = tmp_path / "a.xlsx"
    xlsx.write(path, xlsx.Worksheet("good", [[1]]))
    good = path.read_bytes()

    def rows() -> Any:
        yield [2]
        raise RuntimeError("the database went away")

    with pytest.raises(RuntimeError):
        xlsx.write(path, xlsx.Worksheet("bad", rows()))
    assert path.read_bytes() == good and os.listdir(tmp_path) == ["a.xlsx"]


# -- files made by others ------------------------------------------------------------------------------------


def made(sheet: str, shared: str = "", styles: str = "", workbook: str = "", extra: dict[str, str] | None = None,
         prefix: str = "") -> bytes:
    """A package as another program writes it, with the parts given."""
    relations = f'<Relationship Id="a" Type="{REL}/worksheet" Target="{prefix}sheets/one.xml"/>'
    parts = {
        "_rels/.rels": f'<Relationships><Relationship Id="r" Type="{REL}/officeDocument" Target="/xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{MAIN}" xmlns:r="{REL}">{workbook}<sheets><sheet name="S" sheetId="1" r:id="a"/></sheets></workbook>',
        "xl/sheets/one.xml": f'<worksheet xmlns="{MAIN}"><sheetData>{sheet}</sheetData></worksheet>',
    }
    if shared:
        relations += f'<Relationship Id="b" Type="{REL}/sharedStrings" Target="strings.xml"/>'
        parts["xl/strings.xml"] = f'<sst xmlns="{MAIN}">{shared}</sst>'
    if styles:
        relations += f'<Relationship Id="c" Type="{REL}/styles" Target="/xl/styles.xml"/>'
        parts["xl/styles.xml"] = f'<styleSheet xmlns="{MAIN}">{styles}</styleSheet>'
    parts["xl/_rels/workbook.xml.rels"] = f"<Relationships>{relations}</Relationships>"
    parts.update(extra or {})
    handle = io.BytesIO()
    with zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED) as package:
        for name, text in parts.items():
            package.writestr(name, text)
    return handle.getvalue()


def test_shared_rich_and_inline_texts_errors_and_sparse_cells() -> None:
    data = made('<row r="3"><c r="B3" t="s"><v>0</v></c><c t="s"><v>1</v></c><c r="E3" t="e"><v>#DIV/0!</v></c></row>'
                '<row><c t="inlineStr"><is><r><t>in</t></r><r><t>line</t></r></is></c><c t="b"><v>1</v></c>'
                '<c t="str"><f>A1</f><v>made</v></c><c t="d"><v>2030-05-06</v></c><c s="0"/></row>',
                shared='<si><t>plain</t></si><si><r><t>rich </t></r><r><t>text</t></r><rPh><t>spoken</t></rPh></si>')
    sheet = back(data)["S"]
    assert sheet.cells == {(2, 1): "plain", (2, 2): "rich text", (2, 4): "#DIV/0!", (3, 0): "inline", (3, 1): True, (3, 2): "made",
                           (3, 3): D(2030, 5, 6)}
    assert repr(sheet.get(2, 4)) == "CellError('#DIV/0!')" and sheet.formulas == {(3, 2): "A1"} and sheet.size == (4, 5)


def styled(numbers: list[int], codes: dict[int, str]) -> str:
    formats = "".join(f'<numFmt numFmtId="{n}" formatCode=\'{code}\'/>' for n, code in codes.items())
    return f"<numFmts>{formats}</numFmts><cellStyleXfs><xf numFmtId=\"14\"/></cellStyleXfs><cellXfs>" + "".join(
        f'<xf numFmtId="{n}"/>' for n in numbers) + "</cellXfs>"


def test_dates_are_told_by_their_number_format() -> None:
    codes = {170: "d\\.m\\.yy", 171: '#,##0 "days"', 172: "[h]:mm", 173: "[$-409]h:mm AM/PM", 174: "[Red]0.00", 175: "mmmm", 176: "yyyy-mm-dd hh:mm"}
    looks = [0, 14, 20, 22, 46, *codes]
    cells = "".join(f'<c s="{n}"><v>{value}</v></c>' for n, value in enumerate([45000, 45000, 0.5, 45000.25, 1.5, 45000, 45000, 1.5, 0.25, 45000, 61, 45000.5]))
    found = back(made(f"<row>{cells}</row>", styles=styled(looks, codes)))["S"].rows()[0]
    day = D(2023, 3, 15)
    assert found == [45000, day, T(12), S(2023, 3, 15, 6), 1.5, day, 45000, 1.5, T(6), 45000, D(1900, 3, 1), S(2023, 3, 15, 12)]


def test_a_number_format_beyond_any_real_one_is_not_searched() -> None:
    assert xlsx.date_kind(170, "yyyy" + " " * 251) == "date"
    assert xlsx.date_kind(170, "yyyy" + " " * 252) == ""
    assert xlsx.date_kind(170, "[" * 3_000_000) == ""  # minutes of work for the patterns


def test_the_1904_calendar_and_numbers_that_are_no_date() -> None:
    data = made('<row><c s="1"><v>0</v></c><c s="1"><v>1</v></c><c s="1"><v>-1</v></c><c s="1"><v>1e10</v></c></row>',
                styles=styled([0, 14], {}), workbook='<workbookPr date1904="1"/>')
    assert back(data)["S"].rows()[0] == [D(1904, 1, 1), D(1904, 1, 2), -1, 1e10]
    data = made('<row><c s="1"><v>60</v></c></row>', styles=styled([0, 14], {}))
    assert back(data)["S"].get(0, 0) == 60  # the day that never was stays a number


@pytest.mark.parametrize("data", [b"", b"not a zip", b"PK\x05\x06" + b"\0" * 18])
def test_what_is_not_a_workbook(data: bytes) -> None:
    with pytest.raises(xlsx.XlsxError):
        back(data)


@pytest.mark.parametrize("cells", ['<row r="0"/>', '<row r="x"/>', '<row><c r="1A"><v>1</v></c></row>', '<row><c r="XFE1"><v>1</v></c></row>',
                                   '<row><c><v>abc</v></c></row>', '<row><c><v>nan</v></c></row>', '<row><c t="s"><v>7</v></c></row>',
                                   '<row><c t="d"><v>soon</v></c></row>', "<row><c>"])
def test_broken_cells(cells: str) -> None:
    with pytest.raises(xlsx.XlsxError):
        back(made(cells))


def test_entity_declarations_are_refused_in_any_encoding() -> None:
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]><sst><si><t>&b;</t></si></sst>'
    with pytest.raises(xlsx.XlsxError, match="entity"):
        back(made("", shared="<si/>", extra={"xl/strings.xml": bomb}))
    handle = io.BytesIO(made("", shared="<si/>"))
    with zipfile.ZipFile(handle) as old, zipfile.ZipFile(out := io.BytesIO(), "w") as new:
        for name in old.namelist():
            new.writestr(name, ("\ufeff" + bomb).encode("utf-16-le") if name == "xl/strings.xml" else old.read(name))
    with pytest.raises(xlsx.XlsxError, match="entity"):
        back(out.getvalue())


def test_limits_of_size_cells_and_depth() -> None:
    data = made("<row>" + "<c><v>1</v></c>" * 50 + "</row>")
    assert len(back(data, max_cells=50)["S"].cells) == 50
    with pytest.raises(xlsx.XlsxError, match="cells"):
        back(data, max_cells=49)
    with pytest.raises(xlsx.XlsxError, match="unpacks"):
        back(made("<row/>" * 100_000), max_size=100_000)
    with pytest.raises(xlsx.XlsxError, match="nests"):
        back(made("<a>" * 200 + "</a>" * 200))
    far = back(made('<row r="1048576"><c r="XFD1048576"><v>1</v></c></row>'))["S"]
    assert far.size == (1048576, 16384)
    with pytest.raises(xlsx.XlsxError, match="spans"):
        far.rows()


@pytest.mark.parametrize("name", ["../evil.xml", "/etc/passwd", "a\\b.xml", "c:/x"])
def test_parts_with_paths_that_lead_outside(name: str) -> None:
    with pytest.raises(xlsx.XlsxError, match="path"):
        back(made("", extra={name: "<a/>"}))


def test_a_relation_that_points_outside_and_two_parts_of_one_name() -> None:
    with pytest.raises(xlsx.XlsxError, match="outside"):
        back(made("", prefix="../../"))
    with pytest.raises(xlsx.XlsxError, match="two parts"):
        back(made("", extra={"XL/workbook.xml": "<a/>"}))


# -- another program -----------------------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice is not installed")
def test_libreoffice_reads_a_written_file_and_this_reads_the_one_it_makes(tmp_path: Path) -> None:
    rows = [["Item", "Count", "Price", "When", "Sum", "Note"],
            ["Tea", 2, decimal.Decimal("2.50"), D(2030, 1, 31), xlsx.Formula("B2*C2"), "=1+1"],
            [" Milk & <x> ", -3, 1234.5, S(2030, 1, 31, 8, 5), True, "_x0041_"]]
    source = tmp_path / "a.xlsx"
    xlsx.write(source, xlsx.Worksheet("Stock", rows, widths=[20], formats={2: "#,##0.00"}, header=True))
    run = subprocess.run(["soffice", f"-env:UserInstallation={(tmp_path / 'profile').as_uri()}", "--headless", "--convert-to", "xlsx",
                          "--outdir", str(tmp_path / "out"), str(source)], capture_output=True, text=True, timeout=150)
    assert run.returncode == 0, run.stderr
    sheet = xlsx.read(tmp_path / "out" / "a.xlsx")["Stock"]
    assert sheet.rows() == [rows[0], ["Tea", 2, 2.5, D(2030, 1, 31), 5, "=1+1"], rows[2]]
    assert sheet.formulas[1, 4] == "B2*C2"  # computed by LibreOffice: the file held no result


@pytest.mark.parametrize("value, back", [
    (decimal.Decimal("0.1234567890123456789"), "0.1234567890123456789"),
    (decimal.Decimal("12345678901234567890"), "12345678901234567890"),
    (decimal.Decimal("1E400"), "1E+400"),
    (decimal.Decimal("2.50"), 2.5),
    ("_x0041\r", "_x0041\r"),
    ("_x0041\x01", "_x0041\x01"),
    (datetime.time(23, 59, 59, 999999), datetime.time(23, 59, 59, 999000)),
])
def test_values_that_were_changed_by_a_round_trip(value, back):
    target = io.BytesIO()
    xlsx.write(target, xlsx.Worksheet("S", [[value]]))
    assert xlsx.read(target)["S"].get(0, 0) == back


def test_formula_values_and_names_that_broke_the_file():
    target = io.BytesIO()
    moment = datetime.datetime(2020, 1, 1)
    xlsx.write(target, xlsx.Worksheet("a_x0041_b", [[decimal.Decimal("sNaN"), xlsx.Formula("A1", 10**400), xlsx.Formula("A1", moment)]]))
    book = xlsx.read(target)
    assert book.names == ["a_x0041_b"]
    assert book[0].get(0, 0) == "#NUM!" and book[0].get(0, 1) == str(10**400)
    assert b"hh:mm:ss" in zipfile.ZipFile(target).read("xl/styles.xml")
    for bad in (xlsx.Worksheet("a\ud800"), xlsx.Worksheet("a\uffff"), xlsx.Worksheet("S", [[1]], formats={0: "0\x00"})):
        with pytest.raises(ValueError):
            xlsx.write(io.BytesIO(), bad)
