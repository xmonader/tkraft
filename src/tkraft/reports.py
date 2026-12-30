"""Reports: rows grouped into bands, with totals, laid out over pages. Standard library only.

    report = Report(
        ["item", Field("amount", "Amount", format=",.2f")],
        groups=[Group("region", header="{value}", footer="Total for {value}")],
        totals={"amount": "sum"}, page_totals={"amount": "sum"}, title="Sales", paper="A4")
    document = report.document(rows)          # a model, a list of dictionaries, or any rows
    printing.PrintPreview(root, document)     # print, save as PDF and page setup work as for any Document

The bands, from the top of a report: the title and ``report_header``, once; then for each group a header, its rows
(the detail band) and a footer with its totals; then the totals of all rows and ``report_footer``. The column headings
are repeated at the top of every page, with the page header and footer of the document (``header=`` and ``footer=``,
where ``{page}`` and ``{pages}`` are filled in) and, above the page footer, the totals of the rows on that page.

Rows of one group stand together: groups come in the order in which their first row appears, and the rows of a group
keep their order. A header that would be empty, as for a value of None, says ``(none)``. A group header stays on a page with the first row, a group footer with the last row, and a row is
cut over pages only when it is taller than a whole page. A row cut in two counts for the page where it starts.

The data is read when ``document()`` is called, so a later change needs a new document. Formats and calculated
values are applied then too, except ``header`` and ``footer`` functions of a group, which run while the pages are laid
out, possibly in a worker thread: they must not touch Tk. Decimal values are added as Decimal and lose nothing.
"""

from __future__ import annotations

import dataclasses
import datetime
import decimal
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from . import model as models
from . import print_layout as pages

FUNCTIONS = models.AGGREGATES
_NAMES = {"sum": "Sum", "count": "Count", "avg": "Average", "min": "Lowest", "max": "Highest"}
_FIELD = re.compile(r"\{(\w+)\}")
_PRECISION = 100  # digits kept while adding Decimal values
Template = str | Callable[[list[dict[str, Any]]], str]


@dataclass
class Field:
    """One column of a report.

    ``key`` names the value in a row. ``formula`` makes it from the row instead: an expression over other keys such as
    ``quantity * price``, or a function of the row. ``running`` shows the sum of the field named there so far, started
    again at each group of ``reset``. ``format`` is as in ``model.Column``. ``width`` is in points, 0 for what the text
    needs. A ``hidden`` field is read but not printed."""

    key: str
    title: str = ""
    format: Any = ""
    align: str = ""
    width: float = 0
    formula: str | Callable[[Any], Any] = ""
    running: str = ""
    reset: str = ""
    hidden: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not self.key:
            raise ValueError(f"a field needs a key, not {self.key!r}")
        if self.align not in ("", "left", "center", "right"):
            raise ValueError(f"align must be left, center or right, not {self.align!r}")
        if isinstance(self.width, bool) or not isinstance(self.width, int | float) or not 0 <= self.width <= 1000:
            raise ValueError(f"width must be a length from 0 to 1000, not {self.width!r}")
        if not (isinstance(self.formula, str) or callable(self.formula)):
            raise ValueError(f"formula must be text or a function, not {self.formula!r}")
        if self.running and self.formula:
            raise ValueError(f"field {self.key!r} has both a formula and running")
        if self.reset and not self.running:
            raise ValueError(f"field {self.key!r} has reset without running")

    @staticmethod
    def of(spec: Any) -> Field:
        """A Field from a Field, a key, or a dictionary of its values."""
        if isinstance(spec, Field):
            return spec
        if isinstance(spec, str):
            return Field(spec)
        if isinstance(spec, dict):
            unknown = sorted(set(spec) - set(Field.__dataclass_fields__), key=str)
            if unknown:
                raise ValueError(f"a field has no {', '.join(map(str, unknown))}")
            return Field(**spec)
        raise ValueError(f"a field is a Field, a key or a dictionary, not {spec!r}")


@dataclass
class Group:
    """Rows with the same value of ``by`` stand together, between ``header`` and ``footer``.

    A header or footer is text, in which ``{value}``, ``{count}`` and the key of a field (its value in the first row) are
    filled in, or a function of the rows of the group; empty text leaves the band out, except that a footer with totals
    is printed without words. A ``footer`` of None says "Total" and the value when there are totals. ``totals`` is the report's when None. ``page_break`` starts each group but the first on a
    new page."""

    by: str
    header: Template = "{value}"
    footer: Template | None = None
    totals: Mapping[str, Any] | None = None
    page_break: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.by, str) or not self.by:
            raise ValueError(f"a group needs the key it is made by, not {self.by!r}")
        for name in ("header", "footer"):
            value = getattr(self, name)
            if not (value is None or isinstance(value, str) or callable(value)):
                raise ValueError(f"{name} must be text or a function, not {value!r}")

    @staticmethod
    def of(spec: Any) -> Group:
        """A Group from a Group, a key, or a dictionary of its values."""
        if isinstance(spec, Group):
            return spec
        if isinstance(spec, str):
            return Group(spec)
        if isinstance(spec, dict):
            unknown = sorted(set(spec) - set(Group.__dataclass_fields__), key=str)
            if unknown:
                raise ValueError(f"a group has no {', '.join(map(str, unknown))}")
            return Group(**spec)
        raise ValueError(f"a group is a Group, a key or a dictionary, not {spec!r}")


def _totals(value: Any, fields: Mapping[str, Field], name: str) -> list[dict[str, str]]:
    """The lines of a totals band: each maps a field key to the function shown under it. One function to a field
    makes one line; when a field has several, there is one line for each function, so that every line has a name."""
    if value is None:
        return []
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must map field keys to functions, not {value!r}")
    asked: dict[str, tuple[str, ...]] = {}
    for key, functions in value.items():
        if key not in fields or fields[key].hidden:
            raise ValueError(f"{name} names {key!r}, which is not a printed field")
        if isinstance(functions, str):
            functions = (functions,)
        if not isinstance(functions, list | tuple) or not all(one in FUNCTIONS for one in functions):
            raise ValueError(f"{name}: a function is one of {', '.join(FUNCTIONS)}, not {functions!r}")
        asked[key] = tuple(dict.fromkeys(functions))
    if not any(len(functions) > 1 for functions in asked.values()):
        line = {key: functions[0] for key, functions in asked.items() if functions}
        return [line] if line else []
    order = dict.fromkeys(function for functions in asked.values() for function in functions)
    return [{key: function for key, functions in asked.items() if function in functions} for function in order]


def _group_key(value: Any) -> Any:
    """What tells two groups apart: a value that can be looked up, in which True is not 1 and every NaN is one."""
    try:
        if value != value:
            return ("nan",)
        hash(value)
    except (TypeError, decimal.InvalidOperation):
        return (type(value).__name__, repr(value))
    return (isinstance(value, bool), value)


class Report:
    """A description of a report. ``document(data)`` fills it with rows.

    ``fields`` are keys, ``Field`` objects or dictionaries; without them they are the columns of the data. ``groups``
    are outermost first. ``totals`` maps a field key to ``sum``, ``count``, ``avg``, ``min`` or ``max``, or to several of
    them, shown after all rows and, for a group without totals of its own, after each group; ``page_totals`` likewise for
    each page. ``report_header`` and ``report_footer`` are text for the start and the end, in which ``{count}`` is the
    number of rows. ``page`` holds the options of ``print_layout.Document``: paper, landscape, margins, family, size,
    header, footer, author and date."""

    def __init__(
        self,
        fields: Iterable[Any] | None = None,
        groups: Iterable[Any] = (),
        totals: Mapping[str, Any] | None = None,
        page_totals: Mapping[str, Any] | None = None,
        title: str = "",
        report_header: str = "",
        report_footer: str = "",
        total_label: str = "Total",
        page_total_label: str = "Page total",
        empty: str = "There are no rows.",
        **page: Any,
    ) -> None:
        if isinstance(fields, str | dict) or isinstance(groups, str | dict):
            raise ValueError(f"fields and groups must be lists, not {fields if isinstance(fields, str | dict) else groups!r}")
        self.fields = None if fields is None else [Field.of(spec) for spec in fields]
        self.groups = [Group.of(spec) for spec in groups]
        self.totals, self.page_totals = totals, page_totals
        self.title, self.report_header, self.report_footer = str(title), str(report_header), str(report_footer)
        self.total_label, self.page_total_label, self.empty = str(total_label), str(page_total_label), str(empty)
        self.page = dict(page)
        pages.Document(title=self.title, **self.page)  # a wrong paper or margin is reported now
        if self.fields is not None:
            self._check(self.fields)

    def _check(self, fields: list[Field]) -> None:
        keys = [item.key for item in fields]
        twice = sorted({key for key in keys if keys.count(key) > 1})
        if twice:
            raise ValueError(f"the field {twice[0]!r} appears twice")
        by_key = {item.key: item for item in fields}
        grouped = [group.by for group in self.groups]
        if len(set(grouped)) < len(grouped):
            raise ValueError(f"two groups are made by the same key: {', '.join(grouped)}")
        for item in fields:
            if item.running and item.running not in by_key:
                raise ValueError(f"field {item.key!r} runs over {item.running!r}, which is not a field")
            if item.running and by_key[item.running].running:
                raise ValueError(f"field {item.key!r} runs over another running field")
            if item.reset and item.reset not in grouped:
                raise ValueError(f"field {item.key!r} is reset at {item.reset!r}, which is not a group")
        running = [key for key in grouped if key in by_key and by_key[key].running]
        if running:
            raise ValueError(f"a group cannot be made by the running field {running[0]!r}")
        _totals(self.totals, by_key, "totals")
        _totals(self.page_totals, by_key, "page_totals")
        for group in self.groups:
            _totals(group.totals, by_key, f"the totals of the group {group.by!r}")

    def document(self, data: Any = None) -> pages.Document:
        """The report filled with ``data``: a ``model.Model``, a list of dictionaries or other rows, or None."""
        source = data if isinstance(data, models.Model) else None
        if source is None:
            if isinstance(data, str | bytes | Mapping):
                raise ValueError(f"data must be rows, not {data!r}")
            try:
                rows = list(data) if data is not None else []
            except TypeError:
                raise ValueError(f"data must be rows, not {data!r}") from None
        else:
            rows = [models.Record(source, index) for index in range(source.count())]
        fields = self.fields
        if fields is None:
            columns = source.columns if source is not None else models._columns_from(rows)
            fields = [Field(column.key, column.heading, align=column.align) for column in columns]
        if fields:  # no rows and no fields: there is nothing to check the description against
            self._check(fields)
        if not any(not item.hidden for item in fields) and rows:
            raise ValueError("a report needs at least one printed field")
        read = self._read(fields, rows, source)
        return _ReportDocument(self, fields, read, source)

    def _read(self, fields: list[Field], rows: list[Any], source: models.Model | None) -> list[dict[str, Any]]:
        """Each row as a dictionary of every value the report needs, calculated ones included."""
        formulas = {item.key: models.compile_formula(item.formula, item.key) for item in fields if isinstance(item.formula, str) and item.formula}
        calculated = {item.key for item in fields if item.formula or item.running}
        wanted = [item.key for item in fields if item.key not in calculated]
        wanted += [group.by for group in self.groups if group.by not in calculated and group.by not in wanted]
        for formula in formulas.values():
            wanted += sorted(name for name in formula.names if name not in calculated and name not in wanted)
        if source is not None:
            missing = [key for key in wanted if key not in source.keys]
        else:
            missing = [key for key in wanted if rows and all(isinstance(row, Mapping) and key not in row for row in rows)]
        if missing:
            raise ValueError(f"the data has no {missing[0]!r}")
        positions = {item.key: number for number, item in enumerate(item for item in fields if item.key not in calculated)}
        found = []
        for number, row in enumerate(rows):
            if source is not None:
                values = {key: row[key] for key in wanted}
            elif isinstance(row, list | tuple):
                if any(key not in positions for key in wanted):
                    raise ValueError("rows that are lists need a field for every value, in their order (hidden=True hides one)")
                values = {key: models._read(row, key, positions[key]) for key in wanted}
            elif isinstance(row, Mapping):
                values = {key: row.get(key) for key in wanted}
            else:
                lacking = [key for key in wanted if not hasattr(row, key)]
                if lacking:
                    raise ValueError(f"row {number + 1} has no {lacking[0]!r}: {row!r:.80}")
                values = {key: getattr(row, key) for key in wanted}
            for item in fields:
                if not item.formula:
                    continue
                try:
                    if item.key in formulas:
                        names = formulas[item.key].names
                        lacking = [name for name in sorted(names) if name not in values]
                        if lacking:
                            raise ValueError(f"{lacking[0]!r} is calculated after it, or not at all")
                        values[item.key] = None if any(values[name] is None for name in names) else formulas[item.key]({name: values[name] for name in names})
                    else:
                        values[item.key] = item.formula(row)  # type: ignore[operator]
                except Exception as error:  # a total over a value that silently went missing would be wrong
                    raise ValueError(f"field {item.key!r}, row {number + 1}: {type(error).__name__}: {error}") from error
            found.append(values)
        return found


class _Flow(pages._Flow):
    """Where the next thing goes, with something to draw when a page is left and when a new one starts."""

    leaving: Callable[[], None] = staticmethod(lambda: None)
    entering: Callable[[], None] = staticmethod(lambda: None)
    blank = True  # no band but the column headings is on this page

    def new_page(self) -> None:
        self.leaving()
        super().new_page()
        self.blank = True
        self.entering()


class _ReportDocument(pages.Document):
    """The document of a report: a ``print_layout.Document`` whose pages are made from bands."""

    def __init__(self, report: Report, fields: list[Field], rows: list[dict[str, Any]], source: models.Model | None) -> None:
        super().__init__(title=report.title, **report.page)
        self._report = report
        self._shown = [item for item in fields if not item.hidden]
        self._columns = {item.key: self._column(item, source) for item in fields}
        self._rows, self._paths = self._arrange(rows)
        self._run_totals(fields)
        self._check_templates()

    def _add(self, block: Any) -> pages.Document:
        raise ValueError("a report is made from its data: add bands to the Report, not to its document")

    @staticmethod
    def _column(item: Field, source: models.Model | None) -> models.Column:
        base = source.column(item.key) if source is not None and item.key in source.keys else models.Column(item.key, item.title)
        changes: dict[str, Any] = {"formula": "", "heading": item.title or base.heading, "align": item.align or base.align}
        if item.format:
            changes["format"] = item.format
        return dataclasses.replace(base, **changes)

    def _arrange(self, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[tuple[Any, ...]]]:
        """The rows with those of a group together, and for each row the keys of its groups."""
        ranks: list[dict[Any, int]] = [{} for _group in self._report.groups]
        keyed = []
        for row in rows:
            path, order = (), ()
            for level, group in enumerate(self._report.groups):
                key = _group_key(row[group.by])
                path += (key,)
                order += (ranks[level].setdefault(path, len(ranks[level])),)
            keyed.append((order, path, row))
        keyed.sort(key=lambda found: found[0])  # stable: the rows of a group keep their order
        return [row for _order, _path, row in keyed], [path for _order, path, _row in keyed]

    def _run_totals(self, fields: list[Field]) -> None:
        levels = {group.by: level for level, group in enumerate(self._report.groups)}
        with decimal.localcontext(prec=_PRECISION):
            for item in fields:
                if not item.running:
                    continue
                total: Any = None
                for number, row in enumerate(self._rows):
                    level = levels.get(item.reset)
                    if number and level is not None and self._paths[number][:level + 1] != self._paths[number - 1][:level + 1]:
                        total = None
                    value = row[item.running]
                    if value is not None and value != "":
                        total = models.summarize("sum", [value] if total is None else [total, value])
                    row[item.key] = total

    def _check_templates(self) -> None:
        keys = set(self._columns) | {"count"}
        report = self._report
        given = [(report.report_header, "report_header", {"count"}), (report.report_footer, "report_footer", {"count"})]
        for group in report.groups:
            given += [(group.header, "header", keys | {"value"}), (group.footer, "footer", keys | {"value"})]
        if not self._columns:
            return
        for template, name, allowed in given:
            unknown = [key for key in _FIELD.findall(template) if key not in allowed] if isinstance(template, str) else []
            if unknown:
                raise ValueError(f"{name} names {{{unknown[0]}}}, which it cannot fill in")

    # -- texts ----------------------------------------------------------------------------------------------------

    def _show(self, key: str, value: Any, function: str = "") -> str:
        if value is None:
            return ""
        if function == "count":
            return f"{value:,}"
        column = self._columns[key]
        whole_only = isinstance(column.format, str) and column.format.rstrip("}").endswith(("d", "n"))
        if function == "avg" and (not column.format or whole_only) and not isinstance(value, int):
            return f"{value:,.2f}"
        return column.display(value)

    def _fill(self, template: Template, level: int, first: int, last: int) -> str:
        """The text of a group band over the rows ``first`` to ``last`` (not included)."""
        if not template:
            return ""
        rows = self._rows[first:last]
        if callable(template):
            return str(template(rows))
        by = self._report.groups[level].by

        def part(match: re.Match[str]) -> str:
            name = match[1]
            if name == "count":
                return f"{len(rows):,}"
            key = by if name == "value" else name
            value = rows[0][key]
            return self._columns[key].display(value) if key in self._columns else "" if value is None else str(value)

        return _FIELD.sub(part, template)

    def _summary(self, lines: list[dict[str, str]], first: int, last: int) -> list[dict[str, tuple[str, str]]]:
        """For each totals line, the text under each field and its function."""
        found = []
        with decimal.localcontext(prec=_PRECISION):
            for line in lines:
                found.append({key: (self._show(key, models.summarize(function, (row[key] for row in self._rows[first:last])), function), function)
                              for key, function in line.items()})
        return found

    # -- the pages ------------------------------------------------------------------------------------------------

    def layout(self, check: pages.Check | None = None) -> pages.Layout:
        """Place the bands on pages. The result is kept until the document changes."""
        date = self.date or datetime.date.today().isoformat()
        header, footer = pages._parts(self.header, "header", False), pages._parts(self.footer, "footer", True)
        made_from = (self._changes, self.title, self.author, date, header, footer, self.family, self.size)
        if self._layout is not None and self._layout[0] == made_from:
            return self._layout[1]
        made = _Pages(self, header, footer, date, check).make()
        self._layout = made_from, made
        return made


class _Pages:
    """One run of the layout of a report."""

    def __init__(self, document: _ReportDocument, header: tuple[str, ...], footer: tuple[str, ...], date: str, check: pages.Check | None) -> None:
        self.document, self.report = document, document._report
        self.header, self.footer, self.date = header, footer, date
        self.shown = document._shown
        fields = {item.key: item for item in self.shown}
        self.total_lines = _totals(self.report.totals, fields, "totals") if fields else []
        self.page_lines = _totals(self.report.page_totals, fields, "page_totals") if fields else []
        self.group_lines = [_totals(group.totals, fields, "totals") if fields and group.totals is not None else self.total_lines for group in self.report.groups]
        self.base = replace(document.style, size=document.size * 0.92)
        self.bold = replace(self.base, bold=True)
        width, height = document.page_size
        left, top, right, bottom = document.margins
        self.small = document.size * 0.82
        self.above = max(top, 2.8 * self.small) if any(header) else top
        self.below = max(bottom, 2.8 * self.small) if any(footer) else bottom
        self.line = self.base.size * pages.LEADING + 2 * pages.CELL_Y
        # The label of the page totals needs a line of its own when the first column has a total.
        self.page_label_line = bool(self.page_lines and self.report.page_total_label and self.shown[0].key in self.page_lines[0])
        reserve = (len(self.page_lines) + self.page_label_line) * self.line + 6 if self.page_lines else 0.0
        self.flow = _Flow(left, width - left - right, self.above, height - self.below - reserve, check)
        if self.flow.tall < 4 * self.line:
            raise ValueError("the page is too small for the report: use smaller margins or fewer page totals")
        self.left, self.right, self.width, self.height = left, right, width, height
        self.on_page: list[int] = []  # the rows that started on this page

    def make(self) -> pages.Layout:
        flow, document = self.flow, self.document
        self._opening()
        self._columns()
        flow.entering, flow.leaving = self._headings, self._page_total
        self._headings()
        flow.blank = True
        if not document._rows:
            self._paragraph(self.report.empty, replace(self.base, colour=pages.MUTED))
        self._details()
        self._closing()
        self._page_total()
        made = pages.Layout(self.width, self.height, document.title, document.author, flow.pages)
        document._margins_text(made, self.header, self.footer, self.date, self.left, self.right, self.above, self.height - self.below, self.small)
        return made

    def _count(self, text: str) -> str:
        return _FIELD.sub(lambda _match: f"{len(self.document._rows):,}", text)

    def _paragraph(self, text: str, style: pages.Style, before: float = 0, after: float = 6) -> None:
        block = pages._Text(pages.runs_of(text, style), style, after=after)
        self.flow.y += min(before, max(0.0, self.flow.room))
        block.place(self.flow)
        self.flow.y += min(after, max(0.0, self.flow.room))

    def _opening(self) -> None:
        document = self.document
        if document.title:
            size = document.size * pages.HEADINGS[1]
            self._paragraph(document.title, replace(document.style, size=size, bold=True), after=size * 0.35)
        if self.report.report_header:
            self._paragraph(self._count(self.report.report_header), document.style, after=8)

    def _columns(self) -> None:
        """Make the table that draws the rows: its cells as runs, and the width of each column."""
        document, shown = self.document, self.shown
        self.table: pages._Table | None = None
        self.widths: list[float] = []
        if not shown:
            return
        cells, numbers, filled = [], [True] * len(shown), [False] * len(shown)
        for count, row in enumerate(document._rows):
            if count % 500 == 499:
                self.flow.check()
            made = []
            for number, item in enumerate(shown):
                value = row[item.key]
                if value is not None and value != "":
                    filled[number] = True
                    if isinstance(value, bool) or not isinstance(value, int | float | decimal.Decimal):
                        numbers[number] = False
                text = document._show(item.key, value)
                made.append([(text, self.base)] if text else [])
            cells.append(made)
        self.cells = cells
        columns = [document._columns[item.key] for item in shown]
        self.aligns = [column.align or ("right" if numbers[number] and filled[number] else "left") for number, column in enumerate(columns)]
        titles = [pages.runs_of(column.heading, self.bold) for column in columns]
        # The totals of all rows are usually the widest thing in their column.
        sums = [[[(line[item.key][0], self.bold)] if item.key in line else [] for item in shown]
                for line in document._summary(self.total_lines, 0, len(document._rows))]
        self.table = pages._Table(titles, cells + sums, self.aligns, [float(item.width) for item in shown], self.base, True)
        self.widths = self.table.widths(self.flow)
        self.head = self.table._cells(titles, self.widths)
        self.head_height = self.table._height(self.head)
        self.repeat = self.head_height <= self.flow.tall / 2

    def _headings(self) -> None:
        if self.table is not None and self.repeat:
            self.table._row(self.flow, self.head, self.widths, True, False)

    def _page_total(self) -> None:
        """The totals of the rows on the page that is being left, in the room kept under the text."""
        flow = self.flow
        if not self.page_lines or not self.on_page:
            return
        summary = []
        with decimal.localcontext(prec=_PRECISION):
            rows = [self.document._rows[number] for number in self.on_page]
            for line in self.page_lines:
                summary.append({key: (self.document._show(key, models.summarize(function, (row[key] for row in rows)), function), function)
                                for key, function in line.items()})
        y = flow.bottom + 6
        if self.page_label_line:
            self._cell(self.report.page_total_label, self.bold, flow.left, y, sum(self.widths), "left")
            y += self.line
        for number, line in enumerate(summary):
            self._totals_line(line, self.report.page_total_label if not number and not self.page_label_line else "", y)
            y += self.line
        self.on_page = []

    def _totals_line(self, line: dict[str, tuple[str, str]], label: str, y: float) -> None:
        """One line of totals: the label in the columns before the first total, each total under its column."""
        ops, x, width = self.flow.ops, self.flow.left, sum(self.widths)
        first = next((number for number, item in enumerate(self.shown) if item.key in line), 0)
        if not label and len({function for _text, function in line.values()}) == 1:
            label = _NAMES[next(iter(line.values()))[1]]
        ops.append(pages.BoxOp(x, y - 0.4, width, 0.8, pages.MUTED))
        room = sum(self.widths[:first])
        if label and room:
            self._cell(label, self.bold, x, y, room, "left")
        at = x
        for number, (item, wide) in enumerate(zip(self.shown, self.widths)):
            if item.key in line:
                self._cell(line[item.key][0], self.bold, at, y, wide, self.aligns[number])
            at += wide

    def _cell(self, text: str, style: pages.Style, x: float, y: float, wide: float, align: str) -> None:
        room = max(4.0, wide - 2 * pages.CELL_X)
        text = pages._shorten(" ".join(text.split()), style, room)
        measured = style.width(text)
        pages.draw_line(self.flow.ops, pages.Line([(text, style, measured)], measured, style.size), x + pages.CELL_X, y + pages.CELL_Y, room, align, pages.LEADING)

    # -- the bands -------------------------------------------------------------------------------------------------

    def _spans(self) -> list[list[int]]:
        """For each row and level, the row after the last one of its group."""
        paths, levels = self.document._paths, len(self.report.groups)
        ends = [[len(paths)] * levels for _path in paths]
        for number in range(len(paths) - 2, -1, -1):
            for level in range(levels):
                ends[number][level] = ends[number + 1][level] if paths[number][:level + 1] == paths[number + 1][:level + 1] else number + 1
        return ends

    def _header_style(self, level: int) -> pages.Style:
        return replace(self.bold, size=self.document.size * (1.15 if not level else 1.0))

    def _header_band(self, level: int, first: int, last: int) -> tuple[list[pages.Line], float]:
        template = self.report.groups[level].header
        text = self.document._fill(template, level, first, last)
        if template and not text.strip():
            text = "(none)"  # without a header these rows would look like part of the group above
        if not text:
            return [], 0.0
        style = self._header_style(level)
        lines = pages.break_lines(pages.runs_of(text, style), self.flow.width - 10 * level - 2 * pages.CELL_X, style.size)
        most = max(1, int(self.flow.tall / 4 / (style.size * pages.LEADING)))  # a header must fit a page with its first row
        if len(lines) > most:
            lines = lines[:most]
        height = sum(line.size for line in lines) * pages.LEADING + 2 * pages.CELL_Y + (6 if not level else 2)
        return lines, height

    def _footer_band(self, level: int, first: int, last: int) -> tuple[str, list[dict[str, tuple[str, str]]], float]:
        template = self.report.groups[level].footer
        if template is None:
            template = "Total {value}" if self.group_lines[level] else ""
        text = self.document._fill(template, level, first, last)
        summary = self.document._summary(self.group_lines[level], first, last) if self.shown else []
        if not summary:
            return text, [], self.line + 4 if text else 0.0
        return text, summary, (len(summary) + self._own_line(text, summary)) * self.line + 4

    def _own_line(self, text: str, summary: list[dict[str, tuple[str, str]]]) -> bool:
        """Whether the words of a totals band need a line of their own: the first column has a total."""
        return bool(text) and self.shown[0].key in summary[0]

    def _report_total_height(self) -> float:
        if not self.total_lines or not self.shown:
            return 0.0
        return (len(self.total_lines) + (self.shown[0].key in self.total_lines[0] and bool(self.report.total_label))) * self.line + 4

    def _details(self) -> None:
        flow, rows, paths = self.flow, self.document._rows, self.document._paths
        if self.table is None:
            return
        table, groups = self.table, self.report.groups
        ends = self._spans()
        starts = [0] * len(groups)
        room_full = flow.tall - (self.head_height if self.repeat else 0.0)
        if not self.repeat and rows:
            table._row(flow, self.head, self.widths, True, True)
        for number in range(len(rows)):
            if number % 200 == 199:
                flow.check()
            opened = next((level for level in range(len(groups)) if not number or paths[number][:level + 1] != paths[number - 1][:level + 1]), len(groups))
            if number and any(groups[level].page_break for level in range(opened, len(groups))) and not flow.blank:
                flow.new_page()
            headers = []
            for level in range(opened, len(groups)):
                starts[level] = number
                headers.append((level, *self._header_band(level, number, ends[number][level])))
            cells = table._cells(self.cells[number], self.widths)
            height = table._height(cells)
            closing = [level for level in range(len(groups) - 1, -1, -1) if ends[number][level] == number + 1]
            footers = {level: self._footer_band(level, starts[level], number + 1) for level in closing}
            after = sum(band[2] for band in footers.values()) + (self._report_total_height() if number == len(rows) - 1 else 0.0)
            above = sum(found[2] for found in headers)
            # Keep the headers with this row, and this row with the footers that follow it, where a page can hold them.
            need = above + height + after
            if need > room_full:
                need = above + height  # the footers cannot come along
            if need > room_full:
                need = above + min(height, table._some())
            if need > flow.room and need <= room_full and not flow.blank:
                flow.new_page()
            for level, lines, tall in headers:
                if lines:
                    self._draw_header(level, lines, tall)
            if height > flow.room + 0.01 and not flow.blank and (above + height <= room_full or flow.room < min(table._some(), room_full)):
                flow.new_page()
            self.on_page.append(number)
            table._row(flow, cells, self.widths, False, height > flow.room + 0.01)
            flow.blank = False
            for level in closing:
                self._draw_footer(*footers[level])

    def _draw_header(self, level: int, lines: list[pages.Line], tall: float) -> None:
        flow = self.flow
        if tall > flow.room and not flow.blank:
            flow.new_page()
        space = 6 if not level else 2
        flow.y += space
        x, height = flow.left + 10 * level, tall - space
        if not level:
            flow.ops.append(pages.BoxOp(flow.left, flow.y, flow.width, height, pages.SHADE, radius=3))
        y = flow.y + pages.CELL_Y
        for line in lines:
            pages.draw_line(flow.ops, line, x + pages.CELL_X, y, flow.width - 10 * level - 2 * pages.CELL_X, "left", pages.LEADING)
            y += line.size * pages.LEADING
        flow.used(height)
        flow.blank = False

    def _draw_footer(self, text: str, summary: list[dict[str, tuple[str, str]]], tall: float) -> None:
        flow = self.flow
        if not tall:
            return
        if tall > flow.room and not flow.blank:
            flow.new_page()
        own = bool(summary) and self._own_line(text, summary)
        if not summary or own:
            self._cell(text, self.bold, flow.left, flow.y, flow.width, "left")
            flow.used(self.line)
        for number, line in enumerate(summary):
            self._totals_line(line, text if not number and not own else "", flow.y)
            flow.used(self.line)
        flow.used(4)
        flow.blank = False

    def _closing(self) -> None:
        flow, document = self.flow, self.document
        if self.table is not None and self.total_lines:
            summary = document._summary(self.total_lines, 0, len(document._rows))
            tall = self._report_total_height()
            if tall > flow.room and not flow.blank:
                flow.new_page()
            flow.used(4)
            own = self._own_line(self.report.total_label, summary)
            if own:
                self._cell(self.report.total_label, self.bold, flow.left, flow.y, flow.width, "left")
                flow.used(self.line)
            for number, line in enumerate(summary):
                self._totals_line(line, self.report.total_label if not number and not own else "", flow.y)
                flow.used(self.line)
            flow.blank = False
        if self.report.report_footer:
            self._paragraph(self._count(self.report.report_footer), document.style, before=8)


__all__ = ["FUNCTIONS", "Field", "Group", "Report"]
