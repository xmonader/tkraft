"""MemoryTable: typed rows held in memory, loaded from and saved to CSV or JSON. Standard library only.

    table = MemoryTable(form, columns=[{"key": "item"}, {"key": "qty", "type": "int"}], source="stock.csv")
    table.load()                         # reads the file named by ``source``
    table.model.append(["pear", 3])      # a grid on table.model redraws
    table.save()                         # writes it back, all or nothing

Columns have a type (text, int, float, bool, date, time, datetime). A CSV file holds text, so each cell
is read as its column's type and a cell that does not fit is an error that names the row and the column.
With no columns defined, the first row names them and each column gets the narrowest type that fits
every value (whole numbers, then numbers, then ISO dates, then yes/no, else text). Digits with a leading
zero, a comma or an underscore (``00501``) are a code and not a quantity: such a column stays text.
A JSON file is a list
of objects, or ``{"columns": [...], "rows": [...]}``; numbers and booleans keep their type, dates are
written and read as ISO text. A calculated column (``formula``) is not stored in the file.

A relative file name is looked for next to the application. Saving writes a temporary file and then
replaces the target, so a failure cannot leave half a file; the file keeps its permissions, and a link keeps
pointing to it. An edit that waits to be posted is posted first. ``autosave`` saves after changes.
"""

from __future__ import annotations

import contextlib
import csv
import datetime
import json
import os
import re
import secrets
import stat
from collections.abc import Iterable
from typing import Any, TextIO

from . import model as models
from . import records as records

FORMATS = ("auto", "csv", "json")
_TRUE = {"true", "yes", "y", "1"}
_FALSE = {"false", "no", "n", "0"}
_CODE = re.compile(r"[+-]?0\d|.*[,_]")  # text that a number would not give back


class TableFileError(records.RecordError):
    """A file could not be read or written; the message names the file, row and column."""


def _iso(value: Any) -> Any:
    if isinstance(value, datetime.datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, datetime.date | datetime.time):
        return value.isoformat(timespec="seconds") if isinstance(value, datetime.time) else value.isoformat()
    return value


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(_iso(value))


def infer_type(cells: Iterable[str]) -> str:
    """The narrowest column type that reads every non-blank cell."""
    present = [cell.strip() for cell in cells if cell.strip()]
    if not present:
        return "text"
    for kind in ("int", "float", "bool", "date", "datetime"):
        column = models.Column("probe", type=kind)
        if kind in {"int", "float"} and any(_CODE.match(cell) for cell in present):
            continue
        try:
            if kind == "bool":
                if not all(cell.lower() in _TRUE | _FALSE and cell not in {"0", "1"} for cell in present):
                    continue
            for cell in present:
                column.parse(cell)
            return kind
        except ValueError:
            continue
    return "text"


class MemoryTable(records.RecordSet):
    """Rows in memory with typed columns, shown by any view and stored as CSV or JSON."""

    def __init__(
        self,
        master: Any = None,
        name: str = "table",
        columns: Iterable[Any] = (),
        rows: Iterable[Any] = (),
        source: str = "",
        format: str = "auto",
        delimiter: str = ",",
        encoding: str = "utf-8",
        autosave: bool = False,
        base_dir: str | None = None,
    ) -> None:
        super().__init__(master, name)
        if format not in FORMATS:
            raise ValueError(f"format must be one of {', '.join(FORMATS)}, not {format!r}")
        if len(delimiter) != 1 or delimiter in "\r\n\"":
            raise ValueError("The delimiter must be one character that is not a quote or a line break")
        self.source = source
        self.format = format
        self.delimiter = delimiter
        self.encoding = encoding
        self.autosave = bool(autosave)
        self.base_dir = base_dir
        self._declared = [models.Column.of(spec) for spec in columns]
        self._save_job: Any = None
        self._use_model(models.TableModel(self._declared, rows, coerce=True))
        if self.model.count():
            self._current = 0
        self.subscribe(self._maybe_save)

    # -- files -------------------------------------------------------------------------------------------------------
    def path(self, name: str | None = None) -> str:
        name = name or self.source
        if not name:
            raise TableFileError(f"{self.name} has no file: set source or pass a path")
        if os.path.isabs(name):
            return name
        relative = os.path.join(*name.split("/"))
        for folder in (self.base_dir, os.getcwd()):
            if folder and os.path.exists(os.path.join(folder, relative)):
                return os.path.normpath(os.path.join(folder, relative))
        return os.path.normpath(os.path.join(self.base_dir or os.getcwd(), relative))

    def _format_of(self, path: str, format: str | None) -> str:
        chosen = format or self.format
        if chosen != "auto":
            return chosen
        extension = os.path.splitext(path)[1].lower()
        if extension == ".json":
            return "json"
        if extension in {".csv", ".tsv", ".txt"}:
            return "csv"
        raise TableFileError(f"Cannot tell the format of {os.path.basename(path)}: use .csv or .json, or set format")

    def load(self, path: str | None = None, format: str | None = None) -> int:
        """Replace the rows with the file's. Returns the number of rows. On an error nothing changes."""
        target = self.path(path)
        kind = self._format_of(target, format)
        try:
            columns, rows = self._read_csv(target) if kind == "csv" else self._read_json(target)
        except OSError as error:
            raise TableFileError(f"Cannot read {target}: {error.strerror or error}") from error
        except UnicodeDecodeError as error:
            raise TableFileError(f"{os.path.basename(target)} is not {self.encoding} text ({error.reason})") from error
        except (csv.Error, LookupError) as error:  # LookupError: an encoding that does not exist
            raise TableFileError(f"Cannot read {target}: {error}") from error
        self._replace(columns, rows)
        return len(rows)

    def load_csv(self, path: str | None = None) -> int:
        return self.load(path, "csv")

    def load_json(self, path: str | None = None) -> int:
        return self.load(path, "json")

    def _replace(self, columns: list[models.Column], rows: list[dict[str, Any]]) -> None:
        models.TableModel(columns, rows)  # checks the columns and the formulas before anything changes
        old = self.model
        old.columns = list(columns)
        old._index_columns()
        self._loading = True
        try:
            old.reset(rows)
        finally:
            self._loading = False
        self._pending = {}
        self._inserting = -1
        self._current = 0 if old.count() else -1
        self._tell("reload")

    def _read_csv(self, path: str) -> tuple[list[models.Column], list[dict[str, Any]]]:
        with open(path, newline="", encoding=self.encoding) as handle:
            reader = csv.reader(handle, delimiter=self.delimiter)
            table = [row for row in reader]
        if not table:
            raise TableFileError(f"{os.path.basename(path)} is empty: a CSV file needs a header row")
        header, body = [cell.strip() for cell in table[0]], table[1:]
        if table[0] and table[0][0].startswith("\ufeff"):
            header[0] = header[0].lstrip("\ufeff")
        if len(set(header)) != len(header) or not all(header):
            raise TableFileError(f"{os.path.basename(path)}: the header row needs a different, non-empty name for each column")
        columns = self._columns_for(header, [[row[i] if i < len(row) else "" for row in body] for i in range(len(header))])
        wanted = {column.key: column for column in columns}
        rows: list[dict[str, Any]] = []
        for number, line in enumerate(body, 2):
            if not any(cell.strip() for cell in line):
                continue
            if len(line) > len(header):
                raise TableFileError(f"{os.path.basename(path)}, row {number}: {len(line)} cells but the header has {len(header)}")
            row: dict[str, Any] = {}
            for key, cell in zip(header, line + [""] * (len(header) - len(line))):
                column = wanted[key]
                try:
                    row[key] = column.parse(cell) if column.type != "text" else cell
                except ValueError as error:
                    raise TableFileError(f"{os.path.basename(path)}, row {number}, column {column.heading}: {error}") from None
            rows.append(row)
        return columns, rows

    def _columns_for(self, header: list[str], cells: list[list[str]]) -> list[models.Column]:
        if self._declared:
            known = {column.key for column in self._declared}
            missing = [key for key in header if key not in known]
            if missing:
                raise TableFileError(f"The file has columns the table does not: {', '.join(missing)}")
            absent = [c.key for c in self._declared if c.key not in header and not c.formula]
            if absent:
                raise TableFileError(f"The file has no column {', '.join(absent)}")
            return list(self._declared)
        return [models.Column(key, type=infer_type(values)) for key, values in zip(header, cells)]

    def _read_json(self, path: str) -> tuple[list[models.Column], list[dict[str, Any]]]:
        with open(path, encoding=self.encoding) as handle:
            try:
                document = json.load(handle)
            except json.JSONDecodeError as error:
                raise TableFileError(f"{os.path.basename(path)} is not valid JSON: {error.msg} (line {error.lineno})") from None
        declared: list[Any] = []
        if isinstance(document, dict):
            declared = document.get("columns") or []
            document = document.get("rows")
        if not isinstance(document, list) or not all(isinstance(item, dict) for item in document):
            raise TableFileError(f"{os.path.basename(path)} must hold a list of objects (or an object with columns and rows)")
        if declared and not self._declared:
            try:
                columns = [models.Column.of(spec) for spec in declared]
            except (ValueError, TypeError) as error:
                raise TableFileError(f"{os.path.basename(path)}: {error}") from None
        elif self._declared:
            columns = list(self._declared)
        else:
            keys: list[str] = []
            for item in document:
                keys.extend(key for key in item if key not in keys)
            columns = [models.Column(key, type=self._json_type([item.get(key) for item in document])) for key in keys]
        wanted = {column.key: column for column in columns}
        rows: list[dict[str, Any]] = []
        for number, item in enumerate(document, 1):
            unknown = [key for key in item if key not in wanted]
            if unknown:
                raise TableFileError(f"{os.path.basename(path)}, row {number}: unknown column {', '.join(map(str, unknown))}")
            row: dict[str, Any] = {}
            for column in columns:
                if column.formula:
                    continue
                value = item.get(column.key)
                try:
                    row[column.key] = column.coerce(value) if isinstance(value, str) else value
                except ValueError as error:
                    raise TableFileError(f"{os.path.basename(path)}, row {number}, column {column.heading}: {error}") from None
            rows.append(row)
        return columns, rows

    @staticmethod
    def _json_type(cells: list[Any]) -> str:
        present = [cell for cell in cells if cell is not None]
        if present and all(isinstance(cell, bool) for cell in present):
            return "bool"
        if present and all(isinstance(cell, int) and not isinstance(cell, bool) for cell in present):
            return "int"
        if present and all(isinstance(cell, int | float) and not isinstance(cell, bool) for cell in present):
            return "float"
        if present and all(isinstance(cell, str) for cell in present):
            return infer_type(present) if infer_type(present) in {"date", "datetime"} else "text"
        return "text"

    def save(self, path: str | None = None, format: str | None = None) -> str:
        """Write every row (not the calculated columns). Returns the path written."""
        target = self.path(path)
        kind = self._format_of(target, format)
        if self.modified and not self.post():
            raise TableFileError(f"Cannot write {target}: {self.error}")
        real = os.path.realpath(target)  # replacing a link would leave the file it points to unchanged
        directory = os.path.dirname(real)
        temporary = os.path.join(directory, f".tkrad-{secrets.token_hex(8)}.tmp")
        try:
            os.makedirs(directory, exist_ok=True)
            with open(temporary, "x", newline="", encoding=self.encoding) as handle:
                self._copy_mode(real, temporary)
                self._write_rows(handle, kind)
            os.replace(temporary, real)
        except BaseException as error:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
            if isinstance(error, OSError | TypeError | ValueError | LookupError | csv.Error):
                raise TableFileError(f"Cannot write {target}: {getattr(error, 'strerror', None) or error}") from error
            raise
        return target

    @staticmethod
    def _copy_mode(source: str, target: str) -> None:
        try:
            mode = stat.S_IMODE(os.stat(source).st_mode)
        except FileNotFoundError:
            return  # a new file has the permissions the system gives one
        if mode != stat.S_IMODE(os.stat(target).st_mode):
            os.chmod(target, mode)

    def _write_rows(self, handle: TextIO, kind: str) -> None:
        keys = [column.key for column in self.model.columns if not column.formula]
        if kind == "csv":
            writer = csv.writer(handle, delimiter=self.delimiter, lineterminator="\n")
            writer.writerow(keys)
            for index in range(self.model.count()):
                writer.writerow([_cell_text(self.model.value(index, key)) for key in keys])
        else:
            document = [
                {key: _iso(self.model.value(index, key)) for key in keys} for index in range(self.model.count())
            ]
            json.dump(document, handle, indent=2, ensure_ascii=False)
            handle.write("\n")

    def save_csv(self, path: str | None = None) -> str:
        return self.save(path, "csv")

    def save_json(self, path: str | None = None) -> str:
        return self.save(path, "json")

    # -- saving after changes ------------------------------------------------------------------------------------------
    def _maybe_save(self, event: str) -> None:
        if not self.autosave or event not in {"post", "change"} or not self.source or self.modified:
            return
        if self._save_job is not None or not isinstance(self.master, __import__("tkinter").Misc):
            return
        self._save_job = self.master.after_idle(self._autosave_now)

    def _autosave_now(self) -> None:
        self._save_job = None
        if self.modified:
            return  # save() would post an edit that can still be cancelled; its post or cancel asks again
        try:
            self.save()
        except records.RecordError as error:
            self._report(error)


__all__ = ["FORMATS", "MemoryTable", "TableFileError", "infer_type"]
