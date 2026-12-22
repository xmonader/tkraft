"""Writing the rows of a grid as CSV or as text for the clipboard. Standard library only.

    grid.to_csv("people.csv")                                       # every row that the filters keep, the visible columns
    grid.to_csv("people.csv", selected_only=True, delimiter=";")
    grid.to_csv(handle, visible_only=False)                         # hidden columns too, into an open text file
    text = grid.to_text()                                           # tab separated, as Ctrl+C puts it on the clipboard

A spreadsheet runs a cell that starts with ``=``, ``+``, ``-`` or ``@`` as a formula, also when it comes from a file. A
name such as ``=HYPERLINK(...)`` that a stranger typed into a form would then act with the rights of whoever opens the
export. ``safe`` (on by default) puts an apostrophe before such a text. Numbers are left alone, and so is a text that
reads as a plain number (``-5``, ``+3.25``).
"""

from __future__ import annotations

import contextlib
import datetime
import decimal
import io
import os
import re
import secrets
import stat
from collections.abc import Callable, Iterable, Iterator
from typing import TYPE_CHECKING, Any, TextIO

from . import model as models

# Some programs pass over blanks and unseen characters in front, and East Asian versions of Excel read wide signs like the plain ones.
RISKY = re.compile("[\t\r\n]|[\\s\0\u200b\ufeff]*[-=+@\uff1d\uff0b\uff0d\uff20]")
_PLAIN_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")


def safe_text(text: str) -> str:
    """The text with an apostrophe before it when a spreadsheet would take it for a formula."""
    return f"'{text}" if RISKY.match(text) and not _PLAIN_NUMBER.fullmatch(text.strip(" ")) else text


def cell_text(column: models.Column, value: Any, formatted: bool = False, safe: bool = True) -> str:
    """One value as text: as the grid shows it with ``formatted``, else so that a program reads it back (a plain
    number, an ISO date, true or false)."""
    if value is None:
        return ""
    if formatted:
        text = column.display(value)
        text = {models.CHECKED: "Yes", models.UNCHECKED: "No"}.get(text, text)
    elif isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, datetime.datetime):
        text = value.isoformat(sep=" ")
    elif isinstance(value, datetime.date | datetime.time):
        text = value.isoformat()
    else:
        text = str(value)
    if not safe:
        return text
    if isinstance(value, int | float | decimal.Decimal) and text[:1] in "+-":
        return text  # a negative number, however it is formatted
    return safe_text(text)


def check_delimiter(delimiter: Any) -> str:
    """One character that can separate cells; ``ValueError`` for anything else."""
    if not isinstance(delimiter, str) or len(delimiter) != 1 or delimiter in '"\r\n':
        raise ValueError(f"delimiter must be one character other than a quote or a line end, not {delimiter!r}")
    return delimiter


def line_of(cells: Iterable[str], delimiter: str) -> str:
    """One line without its end. A cell is quoted when it holds the delimiter, a quote, a line end or a space at a side."""
    found = []
    for text in cells:
        if delimiter in text or '"' in text or "\n" in text or "\r" in text or text != text.strip():
            text = '"' + text.replace('"', '""') + '"'
        found.append(text)
    return '""' if found == [""] else delimiter.join(found)  # a reader skips a line with nothing on it


def write_file(path: str | os.PathLike[str], write: Callable[[TextIO], None], encoding: str) -> None:
    """Write a file under another name in the same folder and then put it in the place of ``path``: when something
    fails half way, the file that was there is still whole."""
    real = os.path.realpath(path)  # replacing a link would leave the file it points to unchanged
    with contextlib.suppress(FileNotFoundError):  # a file that may not be written is not to be replaced either
        with open(real, "r+b"):
            pass
    temporary = os.path.join(os.path.dirname(real), f".tkraft-{secrets.token_hex(8)}.tmp")
    try:
        with open(temporary, "x", newline="", encoding=encoding) as handle:
            with contextlib.suppress(FileNotFoundError):  # a new file has the permissions the system gives one
                os.chmod(temporary, stat.S_IMODE(os.stat(real).st_mode))
            write(handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, real)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


class ExportTools:
    """The part of ``DataGrid`` that hands its rows to other programs."""

    view: models.ModelView

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...  # the other parts of DataGrid

    def _export_lines(self, visible_only: bool, selected_only: bool, headings: bool, delimiter: str, formatted: bool, safe: bool) -> Iterator[str]:
        columns = [self.view.column(key) for key in (self.visible_columns if visible_only else self.column_order)]
        if headings:
            yield line_of([safe_text(column.heading) if safe else column.heading for column in columns], delimiter)
        for row in self.selection if selected_only else range(self.view.count()):
            yield line_of([cell_text(column, self.view.value(row, column.key), formatted, safe) for column in columns], delimiter)

    def to_csv(self, target: Any, visible_only: bool = True, delimiter: str = ",", selected_only: bool = False, headings: bool = True,
               formatted: bool = False, safe: bool = True, encoding: str = "utf-8") -> int:
        """Write the rows that the filters keep, in the order of the grid, to a path or an open file. Returns how many.

        ``visible_only`` leaves the hidden columns out. ``formatted`` writes the texts of the grid (``1,234.50``)
        in place of plain values (``1234.5``). ``safe`` keeps a spreadsheet from running a text as a formula. The rows of
        closed groups are written, the group headings are not. Some versions of Excel read UTF-8 only with
        ``encoding="utf-8-sig"``. A file that exists is replaced once the new one is complete."""
        check_delimiter(delimiter)
        lines = self._export_lines(visible_only, selected_only, headings, delimiter, formatted, safe)

        def write(handle: TextIO) -> None:
            handle.writelines(f"{line}\r\n" for line in lines)

        if isinstance(target, str | os.PathLike):
            write_file(target, write, encoding)
        elif isinstance(target, io.RawIOBase | io.BufferedIOBase) or "b" in str(getattr(target, "mode", "")):  # a temporary file is neither
            text = io.TextIOWrapper(target, encoding=encoding, newline="", write_through=True)  # type: ignore[type-var]
            try:
                write(text)
            finally:
                text.detach()  # the file stays open: it belongs to the program
        elif hasattr(target, "write"):
            for line in lines:
                target.write(f"{line}\r\n")
        else:
            raise ValueError(f"target must be a path or a file open for writing, not {target!r}")
        return len(self.selection) if selected_only else self.view.count()

    def to_text(self, visible_only: bool = True, selected_only: bool = False, headings: bool = False, formatted: bool = True,
                safe: bool = True, delimiter: str = "\t") -> str:
        """The rows as lines of tab separated cells, which a spreadsheet takes from the clipboard. The options are those
        of ``to_csv``; here the cells hold the texts that the grid shows."""
        return "\n".join(self._export_lines(visible_only, selected_only, headings, check_delimiter(delimiter), formatted, safe))

    def copy(self, headings: bool = False) -> int:
        """Put the selected rows on the clipboard, as Ctrl+C does. Returns how many; none leaves the clipboard alone."""
        count = len(self.selection)
        if count:
            text = self.to_text(selected_only=True, headings=headings)
            self.clipboard_clear()
            self.clipboard_append(text)
        return count


__all__ = ["ExportTools", "cell_text", "check_delimiter", "line_of", "safe_text", "write_file"]
