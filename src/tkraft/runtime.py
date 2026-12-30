"""Runtime support for TKraft non-visual components. Standard library only."""

import contextlib
import datetime
import math
import os
import re
import sqlite3
import sys
import tempfile
import tkinter as tk
from decimal import Decimal
from tkinter import filedialog, messagebox, ttk
from urllib.parse import quote

from . import choosers, icons, look, paint
from .duration import format_duration
from .tooltip import Tooltip

__all__ = [
    "ColorDialog",
    "DataConflictError",
    "DataSource",
    "DataSourceError",
    "DataLink",
    "DBGrid",
    "DBNavigator",
    "FontDialog",
    "MessageBox",
    "OpenDialog",
    "SaveDialog",
    "Timer",
    "bind_field",
]


class Timer:
    """Calls ``command`` every ``interval`` milliseconds while ``enabled``.

    ``start()`` and ``stop()`` (or assigning ``enabled``) control it; changing
    ``interval`` while running restarts the countdown. The timer stops by itself
    when its master widget is destroyed.
    """

    def __init__(self, master, interval=1000, enabled=False, command=None):
        self.master = master
        self.command = command
        self._interval = self._check_interval(interval)
        self._job = None
        master.bind("<Destroy>", self._master_destroyed, add="+")
        if enabled:
            self.start()

    @staticmethod
    def _check_interval(interval):
        if isinstance(interval, bool) or not isinstance(interval, int) or interval < 1:
            raise ValueError(f"Timer interval must be a positive number of milliseconds: {interval!r}")
        return interval

    @property
    def interval(self):
        return self._interval

    @interval.setter
    def interval(self, value):
        self._interval = self._check_interval(value)
        if self.enabled:
            self.stop()
            self.start()

    @property
    def enabled(self):
        return self._job is not None

    @enabled.setter
    def enabled(self, value):
        if value:
            self.start()
        else:
            self.stop()

    def start(self):
        """Start ticking; does nothing when already running."""
        if self._job is None:
            self._job = self.master.after(self._interval, self._tick)

    def stop(self):
        """Stop ticking; does nothing when stopped."""
        job, self._job = self._job, None
        if job is not None:
            try:
                self.master.after_cancel(job)
            except tk.TclError:
                pass  # the master window is already gone

    def _tick(self):
        # Re-arm before calling out so the period does not include the handler's run time
        # and a handler that calls stop() really stops the timer.
        self._job = self.master.after(self._interval, self._tick)
        if self.command is not None:
            self.command()

    def _master_destroyed(self, event):
        if event.widget is self.master:
            self.stop()


def _filetypes(items):
    """Turn ``"Label|*.txt *.md"`` strings (or (label, patterns) pairs) into Tk filetypes."""
    types = []
    for item in items:
        if isinstance(item, str):
            label, separator, patterns = item.partition("|")
            if not separator or not label.strip() or not patterns.strip():
                raise ValueError(f"File type must look like 'Label|*.ext': {item!r}")
            types.append((label.strip(), patterns.strip()))
        else:
            types.append(tuple(item))
    return types


class _FileDialog:
    def __init__(
        self,
        master,
        title,
        filetypes=("All files|*.*",),
        initialdir="",
        defaultextension="",
    ):
        self.master = master
        self.title = title
        self.filetypes = list(filetypes)
        self.initialdir = initialdir
        self.defaultextension = defaultextension

    def execute(self):
        """Show the dialog; return the chosen path, or None when cancelled."""
        options = {"parent": self.master, "filetypes": _filetypes(self.filetypes)}
        for name in ("title", "initialdir", "defaultextension"):
            if getattr(self, name):
                options[name] = getattr(self, name)
        path = self._ask(**options)
        # Tk returns '' (or an empty tuple) when the user cancels.
        return str(path) if path else None


class OpenDialog(_FileDialog):
    """Ask for an existing file with ``execute()``."""

    def __init__(
        self,
        master,
        title="Open",
        filetypes=("All files|*.*",),
        initialdir="",
        defaultextension="",
    ):
        super().__init__(master, title, filetypes, initialdir, defaultextension)

    def _ask(self, **options):
        return filedialog.askopenfilename(**options)


class SaveDialog(_FileDialog):
    """Ask for a file name to save to with ``execute()``."""

    def __init__(
        self,
        master,
        title="Save As",
        filetypes=("All files|*.*",),
        initialdir="",
        defaultextension="",
    ):
        super().__init__(master, title, filetypes, initialdir, defaultextension)

    def _ask(self, **options):
        return filedialog.asksaveasfilename(**options)


class ColorDialog:
    """Ask for a colour with ``execute()``; returns ``'#rrggbb'`` or None."""

    def __init__(self, master, title="Choose color", initialcolor=""):
        self.master = master
        self.title = title
        self.initialcolor = initialcolor

    def execute(self):
        return choosers.ColorDialog(self.master, self.title, self.initialcolor).execute()


class FontDialog:
    """Ask for a font with ``execute()``; returns ``(family, size, *styles)`` or None."""

    def __init__(self, master, title="Choose font", initialfont=""):
        self.master = master
        self.title = title
        self.initialfont = initialfont

    def execute(self):
        return choosers.FontDialog(self.master, self.title, self.initialfont).execute()


class MessageBox:
    """Show a message with ``show(message)``; returns the pressed button's name.

    ``type`` is one of ``ok``, ``okcancel``, ``yesno``, ``yesnocancel`` or
    ``retrycancel``; the result is ``'ok'``, ``'cancel'``, ``'yes'``, ``'no'`` or
    ``'retry'``. ``icon`` is ``info``, ``warning``, ``error`` or ``question``.
    """

    TYPES = ("ok", "okcancel", "yesno", "yesnocancel", "retrycancel")
    ICONS = ("info", "warning", "error", "question")

    def __init__(self, master, title="Message", icon="info", type="ok"):
        if type not in self.TYPES:
            raise ValueError(f"Unknown message box type: {type!r}")
        if icon not in self.ICONS:
            raise ValueError(f"Unknown message box icon: {icon!r}")
        self.master = master
        self.title = title
        self.icon = icon
        self.type = type

    def show(self, message):
        result = messagebox.Message(
            master=self.master,
            title=self.title,
            message=str(message),
            icon=self.icon,
            type=self.type,
        ).show()
        return str(result)


class DataSourceError(Exception):
    """A database problem, worded for the user (includes the SQL that failed).

    ``column`` names the column whose value was refused, when there is one; controls bound
    to it are then highlighted.
    """

    def __init__(self, message, column=None):
        super().__init__(message)
        self.column = column


class DataConflictError(DataSourceError):
    """An edit was not written because the row is no longer as it was read.

    ``columns`` are the columns about to be written that somebody else has changed, and
    ``stored`` is the row as the database holds it now (``{column: value}``), or None when
    the row is ``gone``.
    """

    def __init__(self, message, columns=(), stored=None):
        super().__init__(message, column=columns[0] if columns else None)
        self.columns = list(columns)
        self.stored = stored

    @property
    def gone(self):
        return self.stored is None


def _identical(one, other):
    return type(one) is type(other) and one == other


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def _affinity(declared):
    """SQLite's column affinity for a declared type (``integer``, ``text``, ``blob``, ``real``
    or ``numeric``); an unknown column is ``blob``, which stores whatever it is given."""
    declared = (declared or "").upper()
    if "INT" in declared:
        return "integer"
    if "CHAR" in declared or "CLOB" in declared or "TEXT" in declared:
        return "text"
    if not declared or "BLOB" in declared:
        return "blob"
    if "REAL" in declared or "FLOA" in declared or "DOUB" in declared:
        return "real"
    return "numeric"


# Declared types that SQLite would file under "numeric" but that mean something else; the first word decides.
_DECLARED_KINDS = {
    "DATE": "date", "DATETIME": "datetime", "TIMESTAMP": "datetime", "TIMESTAMPTZ": "datetime", "TIME": "time",
    "BOOLEAN": "boolean", "BOOL": "boolean", "MEMO": "text",
}
_TRUTH_WORDS = {"true": 1, "yes": 1, "1": 1, "false": 0, "no": 0, "0": 0}


def _kind(declared):
    """``date``, ``datetime``, ``time`` or ``boolean`` when the declared type says so, else the affinity."""
    word = re.match(r"\s*([A-Za-z]*)", declared or "").group(1).upper()
    return _DECLARED_KINDS.get(word) or _affinity(declared)


def _temporal(name, kind, value):
    """ISO text for a DATE, DATETIME or TIME column, from ISO text or a date, time or datetime."""
    given = value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        parser = {"date": datetime.date, "datetime": datetime.datetime, "time": datetime.time}[kind]
        with contextlib.suppress(ValueError):
            value = parser.fromisoformat(text)
    if value is None:
        return None
    if kind == "time" and isinstance(value, datetime.time):
        return value.isoformat()
    if kind == "datetime" and isinstance(value, datetime.date):
        if not isinstance(value, datetime.datetime):
            value = datetime.datetime.combine(value, datetime.time())
        return value.isoformat(" ")
    if kind == "date" and isinstance(value, datetime.date):
        if not isinstance(value, datetime.datetime):
            return value.isoformat()
        if value.tzinfo is None and value.time() == datetime.time():
            return value.date().isoformat()
    wanted = {"date": "a date like 2030-12-31", "datetime": "a date and time like 2030-12-31 13:45", "time": "a time like 13:45"}[kind]
    raise DataSourceError(f"Column {name!r} expects {wanted}, got {given!r}", column=name)


def _boolean(name, value):
    """1 or 0 for a BOOLEAN column, None for empty."""
    if value is None:
        return None
    if isinstance(value, str):
        word = value.strip().lower()
        if not word:
            return None
        if word in _TRUTH_WORDS:
            return _TRUTH_WORDS[word]
    elif isinstance(value, (int, float, Decimal)) and value in (0, 1):
        return int(value)
    raise DataSourceError(f"Column {name!r} expects true, false, yes, no, 1 or 0, got {value!r}", column=name)


def _plain_number(value):
    """A Decimal as what SQLite stores: an integer when it is whole, else a float (about 15 digits)."""
    return int(value) if value.is_finite() and value == value.to_integral_value() else float(value)


def _still(columns):
    """SQL that holds while each column is what the parameters say, NULL and case included. In
    groups: SQLite refuses a chain of a thousand ANDs, and a table may have more columns."""
    tests = [f"{_quote(name)} IS ? COLLATE BINARY" for name in columns]
    return "".join(f" AND ({' AND '.join(tests[start:start + 100])})" for start in range(0, len(tests), 100))


def _archive_of(folder):
    """The ``.pyz`` file a module folder lives in (``/x/App.pyz`` for ``/x/App.pyz/pkg``)."""
    while folder and not os.path.isdir(folder):
        if os.path.isfile(folder):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    return None


def _data_home():
    if os.name == "nt":
        return os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")


def _database_relative(database):
    """A ``/``-separated path that stays inside the application folder."""
    text = str(database or "").replace("\\", "/")
    if not text:
        return ""
    if text.startswith("/") or (len(text) >= 2 and text[1] == ":"):
        raise DataSourceError(f"Database path {database!r} must stay inside the application folder")
    parts = [part for part in text.split("/") if part]
    if ".." in parts:
        raise DataSourceError(f"Database path {database!r} must stay inside the application folder")
    parts = [part for part in parts if part != "."]
    return os.path.join(*parts) if parts else ""


def _unique_names(names):
    """Column names with repeats numbered: ``id, id, name`` gives ``id, id_2, name``."""
    taken, result = set(names), []
    for name in names:
        unique, number = name, 2
        while unique in result or (unique != name and unique in taken):
            unique = f"{name}_{number}"
            number += 1
        result.append(unique)
    return result


def _extract_embedded(archive, database):
    """Copy ``_data/<database>`` of a ``.pyz`` to the user data folder (first run, or when the
    archive carries a different copy) and return its path; None when it is not embedded."""
    import zipfile
    import zlib

    relative = _database_relative(database)
    member = "_data/" + relative.replace("\\", "/")
    with zipfile.ZipFile(archive) as bundle:
        try:
            info = bundle.getinfo(member)
        except KeyError:
            return None
        name = os.path.splitext(os.path.basename(archive))[0]
        target = os.path.join(_data_home(), "tkraft-apps", name, relative)
        if os.path.isfile(target):
            with open(target, "rb") as existing:
                if zlib.crc32(existing.read()) == info.CRC:
                    return target
            os.chmod(target, 0o600)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as out:
            out.write(bundle.read(member))
    os.chmod(target, 0o444)
    return target


class DataSource:
    """A sqlite3 table or query with a current record, navigation, editing and notifications.

    ``database`` is a ``/``-separated path relative to the application folder; the source
    opens on creation only when ``active`` is true, otherwise call ``open()``. Rows come
    from ``query`` (parameters from ``params``, bound positionally) or, without a query, from
    ``table``. Records are identified by ``key`` (default: the table's single primary key
    column, else ``rowid``). Without a ``table`` a query is read-only; with both, ``key`` must
    be a column of the query result. All SQL is parameterized; table and column names are
    validated and quoted. Columns of a query that share a name are numbered (``id``, ``id_2``).

    ``fields`` (a list of ``{"name": column, "label": heading, "format": ..., "visible":
    bool, "width": pixels, "readonly": bool}``, every key but ``name`` optional) describes
    how each column is shown: DBGrid uses the label, format, visibility and width, bound
    controls honour ``readonly`` (and Labels the format).

    ``rows``, ``columns`` and ``current`` (an index, -1 when there are no rows) describe the
    data; ``first()``, ``prior()``, ``next()`` and ``last()`` move. ``set_field`` buffers an
    edit of the current record that ``post()`` writes (moving, ``insert`` and ``refresh``
    post or discard it first); ``insert``, ``update`` and ``delete`` write at once.

    A write never silently replaces somebody else's change: when a column to be written no
    longer holds the value that was read, or the row is gone, DataConflictError is raised and
    the edit stays pending. ``cancel()`` then drops it and reads the stored rows, and
    ``post(overwrite=True)`` writes it anyway.

    Listeners
    added with ``subscribe`` and the ``change`` attribute are called after every change.
    A detail source takes ``follows`` (the master DataSource) and ``link`` (the column of its
    table that holds the master's key, or the value of ``master_column``). It shows the rows of
    the master's current record, gives new records that value, and saves its pending edit before
    the master moves; a refused edit keeps the master where it is.

    Foreign keys are enforced, so a delete or insert that would break one is refused.
    Every failure raises DataSourceError.
    """

    def __init__(
        self,
        master=None,
        database="",
        table="",
        query="",
        params=(),
        key="",
        active=False,
        base_dir=None,
        readonly=False,
        change=None,
        fields=(),
        follows=None,
        link="",
        master_column="",
    ):
        if follows is not None and not link:
            raise ValueError("a detail source needs link, the column that holds the master's key")
        if follows is not None and (query or not table):
            raise ValueError("a detail source shows a table, not a query")
        self.follows = follows
        self.link = link
        self.master_column = master_column
        self._linked = None  # the master's value the rows were read for
        self._details = []
        self.master = master
        self.database = database
        self.table = table
        self.query = query
        self.params = list(params)
        self.key = key
        self.readonly = readonly
        self.change = change
        self.base_dir = base_dir
        self.fields = {item["name"]: dict(item) for item in fields if item.get("name")}
        self._field_formatters = {}
        self._conn = None
        self._columns = []
        self._rows = []
        self._keys = []
        self._current = -1
        self._pending = {}
        self._seen = {}  # column -> the value it had when its pending edit began
        self._table_rows = {}  # for a query: key -> the row as the table holds it
        self._conflict = False  # the pending edit was refused because the row had changed
        self._inserting = False
        self._before_insert = -1
        self._types = {}
        self._required = set()  # columns declared NOT NULL
        self._key_column = None
        self._read_only_reason = ""
        self.notice = ""
        self._listeners = []
        self._controls = []
        if master is not None:
            master.bind("<Destroy>", self._master_destroyed, add="+")
        if follows is not None:
            follows._details.append(self)
            follows.subscribe(self._master_changed)
        if active:
            try:
                self.open()
            except DataSourceError as error:
                if master is None:
                    raise
                # The form still opens, without data; the report waits until the form has
                # stored this component, so the message can name it.
                master.after_idle(self._report_open_error, error)

    # -- state ---------------------------------------------------------------------------

    @property
    def active(self):
        return self._conn is not None

    @property
    def columns(self):
        return list(self._columns)

    @property
    def rows(self):
        return list(self._rows)

    def row(self, index):
        """The values of row ``index`` as a tuple in the order of ``columns``, without the copy
        of every row that ``rows`` makes."""
        return self._rows[index]

    @property
    def count(self):
        return len(self._rows)

    @property
    def current(self):
        return self._current

    @current.setter
    def current(self, index):
        self.move_to(index)

    @property
    def record(self):
        """The current record as a ``{column: value}`` dict (``None`` without rows)."""
        if self._current < 0:
            return None
        return dict(zip(self._columns, self._rows[self._current]))

    @property
    def modified(self):
        return bool(self._pending) or self._inserting

    @property
    def inserting(self):
        """True while the current record is a new one that ``post()`` has not inserted."""
        return self._inserting

    @property
    def editable(self):
        return not self._read_only_reason

    def field_label(self, name):
        """Heading of a column: its field label, else the column name."""
        return self.fields.get(name, {}).get("label") or name

    def field_visible(self, name):
        return self.fields.get(name, {}).get("visible", True)

    def field_width(self, name):
        """Pixel width from the field definition, or 0 for automatic."""
        return int(self.fields.get(name, {}).get("width") or 0)

    def field_readonly(self, name):
        return bool(self.fields.get(name, {}).get("readonly", False))

    def field_formatter(self, name):
        """Function turning a raw value into display text for the column (None: as it is)."""
        spec = self.fields.get(name, {}).get("format", "")
        if not spec:
            return None
        if name not in self._field_formatters:
            self._field_formatters[name] = parse_formats(f"{name}:{spec}")[name]
        return self._field_formatters[name]

    def controls(self, column):
        """The DataLinks (bound controls) showing ``column``."""
        return [link for link in self._controls if link.field == column]

    def column_affinity(self, name):
        """``integer``, ``real``, ``numeric``, ``text`` or ``blob`` for a column of the table."""
        return _affinity(self._types.get(name))

    def column_kind(self, name):
        """``date``, ``datetime``, ``time`` or ``boolean`` when the column's declared type says so,
        else its affinity (see ``column_affinity``)."""
        return _kind(self._types.get(name))

    def search_paths(self):
        """Where the database file is looked for, in order.

        Next to the ``.pyz`` archive or the frozen executable, then in the module folder, then
        in the current directory. Embedded copies (``--add-data`` of a PyInstaller build, the
        ``_data/`` folder of a ``.pyz``) come last and are opened read-only.
        """
        relative = _database_relative(self.database)
        base = self.base_dir or ""
        archive = _archive_of(base)
        folders = []
        if getattr(sys, "frozen", False):
            folders.append(os.path.dirname(sys.executable))
        if archive:
            folders.append(os.path.dirname(archive))
        if base and os.path.isdir(base):
            folders.append(base)
        folders.append(os.getcwd())
        paths = []
        for folder in folders:
            path = os.path.normpath(os.path.join(folder, relative))
            if path not in paths:
                paths.append(path)
        return paths

    def _embedded_path(self):
        """The embedded database copy as a real file (extracted on demand), or None."""
        relative = _database_relative(self.database)
        bundle = getattr(sys, "_MEIPASS", None)
        if bundle:
            path = os.path.normpath(os.path.join(bundle, relative))
            if os.path.isfile(path):
                return path
        archive = _archive_of(self.base_dir or "")
        if archive:
            return _extract_embedded(archive, self.database)
        return None

    def path(self):
        """Absolute path of the database file: the first search path that exists (else the
        first one, so errors name it)."""
        candidates = self.search_paths()
        for path in candidates:
            if os.path.isfile(path):
                return path
        return candidates[0]

    # -- opening -------------------------------------------------------------------------

    def open(self):
        """Connect and load the rows; does nothing when already open."""
        if self._conn is not None:
            return
        if not self.database:
            raise DataSourceError("DataSource has no database set")
        if not self.table and not self.query:
            raise DataSourceError("DataSource needs a table or a query")
        path = self.path()
        mode = "ro" if self.readonly else "rw"
        if not os.path.isfile(path):
            try:
                embedded = self._embedded_path()
            except OSError as error:
                raise DataSourceError(
                    f"Cannot extract the embedded database {self.database}: {error}"
                ) from error
            if embedded is None:
                tried = "".join(f"\n  {item}" for item in self.search_paths())
                raise DataSourceError(
                    f"Database file {self.database!r} not found. Looked in:{tried}"
                )
            path, mode = embedded, "ro"
            self.readonly = True  # an embedded copy is never written
        target = f"file:{quote(path)}?mode={mode}"
        try:
            self._conn = sqlite3.connect(target, uri=True)
            self._conn.execute("PRAGMA foreign_keys = ON")  # SQLite has it off for each new connection
        except sqlite3.Error as error:
            self.close()
            raise DataSourceError(f"Cannot open database {path}: {error}") from error
        try:
            self._load()
        except DataSourceError:
            self.close()
            raise
        self._conflict = False
        self._current = 0 if self._rows else -1
        self._notify("open")

    def _report_open_error(self, error):
        try:
            report_error(self.master, error, self)
        except tk.TclError:
            log_error(self, error)  # the form was closed before the message box could show

    def close(self):
        """Disconnect (unposted edits are discarded)."""
        connection, self._conn = self._conn, None
        self._pending = {}
        self._inserting = False
        if connection is not None:
            connection.close()
            self._rows, self._keys, self._current = [], [], -1
            self._notify("close")

    def _master_destroyed(self, event):
        if event.widget is self.master and self._conn is not None:
            self._conn.close()
            self._conn = None

    def _require_open(self):
        if self._conn is None:
            raise DataSourceError("DataSource is not open; call open() first")

    def _execute(self, sql, parameters=()):
        self._require_open()
        try:
            return self._conn.execute(sql, parameters)
        except (sqlite3.Error, OverflowError) as error:  # OverflowError: an integer of more than 64 bits
            raise DataSourceError(f"{error} (SQL: {sql})") from error

    def _write(self, sql, parameters, missed=None):
        """Run one INSERT/UPDATE/DELETE and commit it, rolling back on failure. When it changes
        no row, ``missed()`` is asked, inside the same transaction, for the error to raise."""
        self._require_open()
        try:
            cursor = self._execute(sql, parameters)
            if missed is not None and cursor.rowcount == 0:
                raise missed()
            self._conn.commit()
        except DataSourceError as error:
            self._conn.rollback()  # a refused statement leaves its transaction, and so its lock, open
            refused = re.search(r"constraint failed: (\w+)\.(\w+) \(SQL", str(error))
            if refused and refused[1] == self.table:
                error.column = refused[2]  # so that the control of the column is marked
            raise
        except sqlite3.Error as error:
            self._conn.rollback()
            raise DataSourceError(f"{error} (SQL: {sql})") from error
        return cursor

    def _load(self):
        """Read the table definition (when a table is set) and decide how rows are keyed."""
        self._types, self._key_column, self._read_only_reason = {}, None, ""
        if self.readonly:
            self._read_only_reason = "the DataSource is read-only"
        if not self.table:
            self._read_only_reason = self._read_only_reason or (
                "a query without a table cannot be edited; set the table and key properties"
            )
            self._fetch()
            return
        if not isinstance(self.table, str) or not _IDENTIFIER.match(self.table):
            raise DataSourceError(
                f"Invalid table name {self.table!r}: use letters, digits and '_' only"
            )
        info = self._execute(f"PRAGMA table_info({_quote(self.table)})").fetchall()
        if not info:
            raise DataSourceError(f"Table {self.table!r} not found in {self.database}")
        self._types = {row[1]: row[2] for row in info}
        if self.follows is not None and self.link not in self._types:
            raise DataSourceError(f"Link {self.link!r} is not a column of table {self.table!r}")
        self._required = {row[1] for row in info if row[3]}
        self._check_foreign_keys()
        primary = [row[1] for row in info if row[5]]
        taken = {row[1].lower() for row in info}  # a column of one of these names hides the row number
        self._rowid = next((name for name in ("rowid", "_rowid_", "oid") if name not in taken), "")
        if self.key:
            if self.key not in self._types:
                raise DataSourceError(f"Key {self.key!r} is not a column of table {self.table!r}")
            self._key_column = self.key
        elif len(primary) == 1:
            self._key_column = primary[0]
        elif self.query:
            self._read_only_reason = self._read_only_reason or (
                "set the key property to edit a query"
            )
        else:
            try:  # WITHOUT ROWID tables with a composite key have no rowid to fall back on
                self._conn.execute(f"SELECT {self._rowid} FROM {_quote(self.table)} LIMIT 0")
            except sqlite3.Error:
                self._read_only_reason = self._read_only_reason or (
                    f"table {self.table!r} has no single primary key; set the key property"
                )
        self._fetch()

    def _check_foreign_keys(self):
        """A foreign key that names no usable key makes SQLite refuse every write to the tables
        it joins. Such a database could be written before keys were enforced, and still can."""
        table = _quote(self.table)
        same = ", ".join(f"{_quote(name)} = {_quote(name)}" for name in self._types)
        for statement in (f"INSERT INTO {table} DEFAULT VALUES", f"UPDATE {table} SET {same}", f"DELETE FROM {table}"):
            try:
                self._conn.execute(f"EXPLAIN {statement}").close()  # compiles it, runs nothing
            except sqlite3.Error as error:
                if str(error).startswith(("foreign key mismatch", "no such table")):
                    self._conn.execute("PRAGMA foreign_keys = OFF")
                    log_error(self, f"Foreign keys are not enforced: {error}")
                    return

    def _fetch(self):
        rowid = not self.query and self.table and self._key_column is None and self.editable
        where, parameters = "", []
        if self.follows is not None:
            self._linked = self._master_value()
            where, parameters = f" WHERE {_quote(self.link)} = ?", [self._linked]  # NULL matches nothing
        if self.query:
            sql, parameters = self.query, self.params
        elif rowid:
            quoted = _quote(self.table)
            sql = f"SELECT {self._rowid} AS __tkrad_rowid__, * FROM {quoted}{where} ORDER BY {self._rowid}"
        else:
            order = f" ORDER BY {_quote(self._key_column)}" if self._key_column else ""
            sql = f"SELECT * FROM {_quote(self.table)}{where}{order}"
        with self._one_read():
            self._read_rows(sql, parameters, rowid)

    @contextlib.contextmanager
    def _one_read(self):
        """Hold one view of the database over several statements, so that what is shown and
        what a write is compared with cannot differ."""
        began = bool(self.query) and not self._conn.in_transaction
        if began:
            self._execute("BEGIN")
        try:
            yield
        finally:
            if began:
                self._conn.rollback()

    def _read_rows(self, sql, parameters, rowid):
        cursor = self._execute(sql, parameters)
        if cursor.description is None:
            raise DataSourceError(f"The query does not return rows (SQL: {sql})")
        names = _unique_names([item[0] for item in cursor.description])
        try:
            fetched = cursor.fetchall()
        except sqlite3.Error as error:
            raise DataSourceError(f"{error} (SQL: {sql})") from error
        if rowid:
            self._keys = [row[0] for row in fetched]
            self._columns = names[1:]
            self._rows = [tuple(row[1:]) for row in fetched]
            return
        self._columns = names
        self._rows = [tuple(row) for row in fetched]
        self._table_rows = {}
        if self._key_column is None:
            self._keys = [None] * len(self._rows)
            return
        if self._key_column not in names:
            raise DataSourceError(f"Key {self._key_column!r} is not in the query result columns")
        index = names.index(self._key_column)
        self._keys = [row[index] for row in self._rows]
        if self.query and self.editable:
            self._fetch_table_rows()

    def _fetch_table_rows(self):
        """A query may compute or rename a column, so what a write is compared with comes from
        the table itself."""
        keys = [key for key in self._keys if key is not None]
        key = _quote(self._key_column)
        for start in range(0, len(keys), 500):  # SQLite limits the parameters of one statement
            chunk = keys[start:start + 500]
            marks = ", ".join("?" * len(chunk))
            cursor = self._execute(f"SELECT {key}, * FROM {_quote(self.table)} WHERE {key} IN ({marks})", chunk)
            names = [item[0] for item in cursor.description][1:]
            for row in cursor.fetchall():
                self._table_rows[row[0]] = dict(zip(names, row[1:]))
        by_text = {str(found): row for found, row in self._table_rows.items()}
        for value in keys:  # a query may hand the key over as another type, such as 1 as "1"
            if value not in self._table_rows and str(value) in by_text:
                self._table_rows[value] = by_text[str(value)]

    def _loaded(self, position):
        """``{column: value}`` of the row at ``position`` as it was read from the table."""
        if position < 0:
            return {}
        if self.query:
            return self._table_rows.get(self._keys[position], {})
        return dict(zip(self._columns, self._rows[position]))

    # -- master and detail ---------------------------------------------------------------

    def _master_value(self):
        """What the linked column of this detail must hold now: None without a stored master record."""
        master = self.follows
        if not master.active:
            return None
        column = self.master_column or master.key_column
        if column not in master.columns:
            raise DataSourceError(
                f"Cannot follow column {column!r}; set master_column to one of {', '.join(master.columns)}"
            )
        return master.field(column)

    def _master_changed(self, event):
        if self._conn is None or event == "edit":
            return
        value = self._master_value()
        moved = not _identical(value, self._linked)
        if moved or (event == "refresh" and not self.modified):  # an unsaved edit is not thrown away
            self.refresh()  # keeps the current record, or starts at the first one of another master

    def _require_master(self):
        if self.follows is not None and self._master_value() is None:
            raise DataSourceError("Save the master record before adding a record to it")

    # -- notifications -------------------------------------------------------------------

    def subscribe(self, callback):
        """Call ``callback(event)`` after changes; returns a function that unsubscribes.

        ``event`` is ``open``, ``close``, ``move``, ``edit`` (a buffered edit), ``refresh``,
        ``insert``, ``update`` or ``delete``.
        """
        self._listeners.append(callback)

        def unsubscribe():
            if callback in self._listeners:
                self._listeners.remove(callback)

        return unsubscribe

    def _notify(self, event):
        if event not in ("insert", "update"):
            self.notice = ""  # a note about a hidden record is only for the change that made it
        for callback in list(self._listeners):
            callback(event)
        if self.change is not None:
            self.change()

    # -- navigation ----------------------------------------------------------------------

    def move_to(self, index):
        """Make row ``index`` current (posting pending edits first); False when unchanged."""
        self._require_open()
        if isinstance(index, bool) or not isinstance(index, int):
            raise DataSourceError(f"Row index must be an integer: {index!r}")
        if not self._rows:
            return False
        index = max(0, min(index, len(self._rows) - 1))
        if index == self._current:
            return False
        target = self._keys[index] if self.editable and self.modified else None  # posting may reorder
        self._leave()
        if target is not None and target in self._keys:
            index = self._keys.index(target)
        self._current = min(index, len(self._rows) - 1)
        self._notify("move")
        return True

    def first(self):
        return self.move_to(0)

    def prior(self):
        return self.move_to(self._current - 1)

    def next(self):
        return self.move_to(self._current + 1)

    def last(self):
        return self.move_to(len(self._rows) - 1)

    def field(self, name):
        """The current record's value in column ``name`` (``None`` without a current row)."""
        if name not in self._columns:
            raise DataSourceError(f"Unknown column {name!r}; columns are {', '.join(self._columns)}")
        if self._current < 0:
            return None
        return self._rows[self._current][self._columns.index(name)]

    # -- editing -------------------------------------------------------------------------

    def _require_editable(self):
        self._require_open()
        if self._read_only_reason:
            raise DataSourceError(f"Cannot edit: {self._read_only_reason}")

    def _coerce(self, name, value):
        """Turn what a control or a program hands over into what the column stores, by its declared type.

        DATE, DATETIME, TIMESTAMP and TIME columns take ISO text or a date, time or datetime and
        store ISO text. BOOLEAN takes true, false, yes, no, 1 or 0 and stores 1 or 0. Text for an
        INTEGER, REAL or NUMERIC (also DECIMAL) column is parsed. Empty text means NULL in all of
        these. A DECIMAL column holds what SQLite can: a whole number of 64 bits or a float of about
        15 digits. Anything else is refused with a clear message.
        """
        kind = self.column_kind(name) if name in self._types else "text"
        if kind in {"date", "datetime", "time"}:
            return _temporal(name, kind, value)
        if kind == "boolean":
            return _boolean(name, value)
        if isinstance(value, Decimal):
            if kind in {"text", "blob"}:
                return str(value)
            if not value.is_finite():
                raise DataSourceError(f"Column {name!r} expects a number, got {value!r}", column=name)
            return _plain_number(value)
        if kind in {"text", "blob"}:
            return value
        refused = DataSourceError(
            f"Column {name!r} expects {'a whole number' if kind == 'integer' else 'a number'}, got {value!r}",
            column=name,
        )
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None
            try:
                if kind == "integer":
                    return int(text)
                if kind == "numeric":
                    with contextlib.suppress(ValueError):
                        return int(text)
                value = float(text)
            except ValueError:
                raise refused from None
        if isinstance(value, float) and not math.isfinite(value):
            raise refused  # SQLite would quietly store a NaN as NULL
        return value

    @property
    def key_column(self):
        """The column that identifies a record of the table, or None (rows told apart by rowid)."""
        return self._key_column

    def column_type(self, name):
        """The type the table declares for a column, as written there; "" when it declares none."""
        return self._types.get(name) or ""

    def references(self, name):
        """``(table, column)`` that a column refers to by a foreign key of its own, or None."""
        if name not in self._types:
            return None
        keys = self._execute(f"PRAGMA foreign_key_list({_quote(self.table)})").fetchall()
        for key in keys:
            if key[3] == name and sum(other[0] == key[0] for other in keys) == 1:
                table, column = key[2], key[4]
                if column is None:  # the other table's primary key
                    info = self._execute(f"PRAGMA table_info({_quote(table)})").fetchall()
                    column = next((row[1] for row in info if row[5]), None)
                return (table, column) if column else None
        return None

    def column_nullable(self, name):
        """True for a column of the table that may hold NULL."""
        return name in self._types and name not in self._required

    def _check_columns(self, names):
        if self.table and self._types:
            unknown = [name for name in names if name not in self._types]
            if unknown:
                raise DataSourceError(
                    f"Unknown column {unknown[0]!r} in table {self.table!r}; "
                    f"columns are {', '.join(self._types)}"
                )

    def set_field(self, name, value):
        """Buffer an edit of the current record; ``post()`` writes it.

        Empty text for a column that may hold NULL and was NULL (every column of a new record
        was) is NULL again, so typing into a field and erasing it changes nothing.
        """
        self._require_editable()
        if self._current < 0:
            raise DataSourceError("There is no current record to edit")
        self._check_columns([name])
        if self.field_readonly(name):
            raise DataSourceError(f"Column {name!r} is read-only", column=name)
        if name not in self._pending:
            loaded = {} if self._inserting else self._loaded(self._current)
            self._seen.pop(name, None)
            if name in loaded:
                self._seen[name] = loaded[name]
        was_null = self._inserting or (name in self._seen and self._seen[name] is None)
        if value == "" and was_null and self.column_nullable(name):
            value = None
        self._pending[name] = value
        self._notify("edit")

    def pending(self, name, default=None):
        """The unposted value of ``name`` if it was edited, else ``default``."""
        return self._pending.get(name, default)

    def append(self):
        """Add an unsaved blank record at the end and make it current.

        Fill it with ``set_field`` and write it with ``post()``; ``cancel()`` (or moving away
        from it untouched) drops it.
        """
        self._require_editable()
        self._require_master()
        self._leave()
        self._before_insert = self._current
        self._rows.append(tuple(
            self._linked if self.follows is not None and name == self.link else None for name in self._columns
        ))
        self._keys.append(None)
        self._current = len(self._rows) - 1
        self._inserting = True
        self._notify("insert")

    def _discard_new_row(self):
        self._rows.pop()
        self._keys.pop()
        self._inserting = False
        self._pending = {}
        self._current = min(self._before_insert, len(self._rows) - 1)

    def _leave(self):
        """Settle the current record before leaving it: post edits, drop an untouched new row.
        Details first, so that a refused one keeps this source where it is."""
        self._leave_details()
        if self._inserting and not self._pending:
            self._discard_new_row()
        else:
            self.post()

    def _leave_details(self):
        for detail in self._details:
            if detail.active:
                inserting = detail._inserting
                detail._leave()
                if inserting and not detail.modified:
                    detail._notify("move")  # an untouched new record was dropped

    def cancel(self):
        """Discard unposted edits (and an unposted new record). After a DataConflictError the
        rows are read again, so the stored values show."""
        if self._inserting:
            self._discard_new_row()
            self._notify("move")
        elif self._pending:
            self._pending = {}
            if self._conflict:
                self.refresh()
            else:
                self._notify("move")

    def post(self, overwrite=False):
        """Write buffered edits (or insert the new record); True when something was written.

        Raises DataConflictError when the row changed since it was read; ``overwrite`` writes
        over such a change.
        """
        if self._inserting:
            values, self._pending = self._pending, {}
            try:
                self._insert_row(values)
            except DataSourceError:
                self._pending = values  # keep what the user typed so they can fix and retry
                raise
            return True
        if not self._pending:
            return False
        values, self._pending = self._pending, {}
        seen = {name: self._seen[name] for name in values if name in self._seen}

        def typed_back(name, value):
            return name in seen and _identical(value, seen[name])

        try:
            self._require_editable()
            changed = {name: self._coerce(name, value) for name, value in values.items() if not typed_back(name, value)}
            changed = {name: value for name, value in changed.items() if not typed_back(name, value)}
            if changed:
                self._store(changed, self._keys[self._current], {} if overwrite else seen)
        except DataSourceError as error:
            self._pending = values
            self._conflict = isinstance(error, DataConflictError)
            raise
        self._conflict = False
        if not changed:
            self._notify("edit")  # nothing to write, but the record is no longer modified
        return bool(changed)

    def _key_where(self):
        if self._key_column is None:
            return f"{self._rowid} = ?"
        return f"{_quote(self._key_column)} = ?"

    def _locate(self, key, fallback):
        try:
            self._current = self._keys.index(key)
        except ValueError:
            self._current = min(fallback, len(self._rows) - 1)

    def update(self, values, key=None, overwrite=False):
        """UPDATE the record with ``key`` (default: the current one) from ``{column: value}``.

        Like ``post()``, raises DataConflictError when one of the columns changed since it was
        read, unless ``overwrite``.
        """
        self._require_editable()
        if not values:
            return
        if key is not None and self._inserting:
            self._leave()  # reading the rows again would drop the unposted record
        self._check_columns(values)
        values = {name: self._coerce(name, value) for name, value in values.items()}
        if key is None:
            if self._inserting:
                raise DataSourceError("Post the new record before updating it")
            if self._current < 0:
                raise DataSourceError("There is no current record to update")
            key = self._keys[self._current]
        expected = {}
        mine = self._current >= 0 and self._keys[self._current] == key  # the current record
        if not overwrite and key in self._keys:
            loaded = self._loaded(self._keys.index(key))
            expected = {name: loaded[name] for name in values if name in loaded}
            if mine:
                expected.update({name: self._seen[name] for name in values if name in self._pending and name in self._seen})
        self._store(values, key, expected)
        if mine and self._current >= 0:  # a pending edit of a column just written starts from the new value
            loaded = self._loaded(self._current)
            self._seen.update({name: loaded[name] for name in values if name in self._pending and name in loaded})

    def _store(self, values, key, expected):
        """Write ``values`` to the row with ``key`` in one statement that matches only while the
        columns in ``expected`` still hold those values (NULL included, case and all)."""
        assignments = ", ".join(f"{_quote(name)} = ?" for name in values)
        conditions = _still(expected)
        sql = f"UPDATE {_quote(self.table)} SET {assignments} WHERE {self._key_where()}{conditions}"
        # An edit of a detail belongs to the key the master has now, so it is saved before that key changes.
        if any(detail.modified and (detail.master_column or self._key_column) in values for detail in self._details):
            self._leave_details()
        self._write(sql, [*values.values(), key, *expected.values()], lambda: self._why_missed(key, expected))
        position = self._current  # noqa: F841
        followed = self._keys[position] if position >= 0 else None
        if followed == key and self._key_column:
            followed = values.get(self._key_column, key)  # the current record's key was edited
        self._fetch()
        if followed not in self._keys:
            self._pending = {}  # they belong to a record that is no longer shown
        self._locate(followed, position)
        self.notice = (
            "" if followed in self._keys
            else "Saved; the query no longer shows this record"
        )
        self._notify("update")

    def _why_missed(self, key, expected, deleting=False):
        """The error for an UPDATE or DELETE that matched no row."""
        cursor = self._execute(f"SELECT * FROM {_quote(self.table)} WHERE {self._key_where()}", [key])
        row = cursor.fetchone()
        if row is None:
            done = "There was nothing to delete." if deleting else "Your change was not saved."
            return DataConflictError(f"No row with key {key!r} in table {self.table!r}: it was deleted. {done}")
        stored = dict(zip([item[0] for item in cursor.description], row))
        changed = [name for name, value in expected.items() if not _identical(stored.get(name), value)]
        if not changed:
            return DataSourceError(f"The database did not write the row with key {key!r} of table {self.table!r}")
        outcome = (
            "It was not deleted: look at the stored values, then delete it again if you still want to."
            if deleting else "Your change was not saved: cancel it to see the stored values."
        )
        return DataConflictError(
            f"Somebody else changed {', '.join(changed)} of this record after it was read. {outcome}",
            changed, stored,
        )

    def insert(self, values=None):
        """INSERT a record (all defaults when ``values`` is empty), make it current and return
        its key."""
        self._require_editable()
        self._leave()
        return self._insert_row(values)

    def _insert_row(self, values):
        values = dict(values or {})
        if self.follows is not None and values.get(self.link) in (None, ""):
            self._require_master()
            values[self.link] = self._master_value()
        self._check_columns(values)
        values = {name: self._coerce(name, value) for name, value in values.items()}
        table = _quote(self.table)
        if values:
            names = ", ".join(_quote(name) for name in values)
            marks = ", ".join("?" for _ in values)
            sql = f"INSERT INTO {table} ({names}) VALUES ({marks})"
        else:
            sql = f"INSERT INTO {table} DEFAULT VALUES"
        cursor = self._write(sql, list(values.values()))
        new_key = self._stored_key(values, cursor.lastrowid)
        self._inserting = False
        self._fetch()
        self._locate(new_key, len(self._rows) - 1)
        self.notice = (
            "" if new_key in self._keys
            else "Saved; the query does not show the new record"
        )
        self._notify("insert")
        return new_key

    def _stored_key(self, values, rowid):
        """The new record's key as the database stored it: it may have made or converted the value."""
        if self._key_column is None:
            return rowid
        if not self._rowid:
            return values.get(self._key_column, rowid)
        sql = f"SELECT {_quote(self._key_column)} FROM {_quote(self.table)} WHERE {self._rowid} = ?"
        try:
            row = self._execute(sql, [rowid]).fetchone()
        except DataSourceError:
            row = None  # a WITHOUT ROWID table
        return row[0] if row else values.get(self._key_column, rowid)

    def delete(self, key=None):
        """DELETE the record with ``key`` (default: the current one)."""
        self._require_editable()
        if key is not None and self._inserting:
            self._leave()  # reading the rows again would drop the unposted record
        if key is None:
            if self._current < 0:
                raise DataSourceError("There is no current record to delete")
            if self._inserting:  # nothing was stored yet: deleting means dropping the new row
                self._discard_new_row()
                self._notify("delete")
                return
            key = self._keys[self._current]
        expected = self._loaded(self._keys.index(key)) if key in self._keys else {}
        conditions = _still(expected)
        sql = f"DELETE FROM {_quote(self.table)} WHERE {self._key_where()}{conditions}"
        try:
            self._write(sql, [key, *expected.values()], lambda: self._why_missed(key, expected, deleting=True))
        except DataConflictError:
            self._read_again()  # nothing of the user's is in the way: show what is stored now
            self._notify("update")
            raise
        self._read_again()
        self._notify("delete")

    def _read_again(self):
        """Read the rows again, keeping the current record and its pending edit if it is still there."""
        position = self._current
        followed = self._keys[position] if position >= 0 else None
        self._fetch()
        if followed not in self._keys:
            self._pending = {}  # they belong to a record that is gone, not to the one that takes its place
        self._locate(followed, position)

    def refresh(self):
        """Re-read the rows (discarding unposted edits) and keep the current record if it
        still exists."""
        self._require_open()
        self._pending = {}
        self._conflict = False
        if self._inserting:
            self._discard_new_row()
        key = self._keys[self._current] if self._current >= 0 else None
        position = self._current  # noqa: F841
        self._load()
        if key is not None:
            self._locate(key, 0)  # a record the new result no longer holds: start at the top
        else:
            self._current = 0 if self._rows else -1
        self._notify("refresh")

    def execute(self, sql, params=()):
        """Run one parameterized statement (for example ``CREATE TABLE``), commit it and
        refresh; returns the number of rows changed."""
        if self.readonly:
            raise DataSourceError("Cannot execute: the DataSource is read-only")
        cursor = self._write(sql, list(params))
        changed = cursor.rowcount
        self._pending = {}
        self._inserting = False
        self._load()
        self._current = min(max(self._current, 0), len(self._rows) - 1) if self._rows else -1
        self._notify("refresh")
        return changed


def _component_reference(source):
    """``form_module.name`` of a DataSource on its form, or None; the IDE turns it into a link."""
    master = getattr(source, "master", None)
    if master is None:
        return None
    for name, value in vars(master).items():
        if value is source:
            return f"{type(master).__module__}.{name}"
    return None


INVALID_BACKGROUND = "#ffd9d9"
INVALID_BORDER = "#d32f2f"


def log_error(source, error):
    """Write a database error to stderr (the IDE's Output panel) naming the DataSource."""
    reference = _component_reference(source) if source is not None else None
    text = str(error)
    line = f"[TKraft] {reference}: {text}" if reference else f"[TKraft] DataSource: {text}"
    try:
        sys.stderr.write(line + "\n")
        sys.stderr.flush()
    except (OSError, ValueError):
        pass  # no usable stderr (a windowed executable); the message box still tells the user


def report_error(widget, error, source=None):
    """Tell the user about a database error raised while they were using a control: a message
    box in the application and an entry in the Output panel."""
    source = source if source is not None else getattr(widget, "source", None)
    log_error(source, error)
    messagebox.showerror("Database error", str(error), parent=widget.winfo_toplevel())
    column = getattr(error, "column", None)
    if source is not None and column is not None:
        for index, link in enumerate(source.controls(column)):
            link.mark_invalid(focus=index == 0)


MAX_PICTURE_PIXELS = 40_000_000  # a small file can claim a picture that would not fit in memory
_SIZE_IN_HEADER = re.compile(rb"P[1-6]\s+(?:#[^\n]*\n\s*)*(\d{1,9})\s+(?:#[^\n]*\n\s*)*(\d{1,9})\s")


def _picture_kind(data):
    """``(suffix, pixels)`` of the bytes of a picture file, from its first bytes; ``pixels`` is
    None when the header does not say (JPEG and WebP, which Pillow checks). None for no picture."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return ".png", int.from_bytes(data[16:20], "big") * int.from_bytes(data[20:24], "big")
    if data.startswith((b"GIF87a", b"GIF89a")) and len(data) >= 10:
        return ".gif", int.from_bytes(data[6:8], "little") * int.from_bytes(data[8:10], "little")
    header = _SIZE_IN_HEADER.match(data[:1024])
    if header:
        return ".ppm", int(header[1]) * int(header[2])
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg", None
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp", None
    return None


def _show_picture(box, value):
    """Show a picture in an ImageBox from its path or from the bytes of the file (a BLOB). What
    is no picture, or too large, shows as no picture."""
    if not isinstance(value, bytes):
        box.value = value
        return
    kind = _picture_kind(value)
    if kind is None or (kind[1] or 0) > MAX_PICTURE_PIXELS:
        box.value = ""
        return
    handle, path = tempfile.mkstemp(suffix=kind[0])  # ImageBox reads files; it keeps the pixels
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(value)
        box.value = path
    finally:
        os.remove(path)


class DataLink:
    """Keeps one control showing a field of a DataSource's current record.

    Typing in the control buffers an edit (``DataSource.set_field``); it is written to the
    database when the record is posted (``post()``, a DBNavigator, or moving to another
    record). Supported controls are Entry, Spinbox and Combobox (through their
    ``StringVar``), Checkbutton (``BooleanVar``), Text, Label (display only), ImageBox
    (display only, from a path or a BLOB), and any
    other control with a ``value`` and ``watch``/``unwatch`` methods (see ``look.Watchable``),
    such as a LookupCombo, which stores the id of the name shown, or a DateField.

    Such a control gets the field's value, or ``hold_value(value)`` when it has that method;
    a value it refuses leaves it empty (a control that cannot be empty, such as a Slider, stays
    as it was) and the field unchanged. Dates and times are stored as
    ISO text and lists as comma separated text. Changes made while its ``reloading`` is true
    are not edits.
    """

    def __init__(self, widget, source, field, variable=None):
        self.widget = widget
        self.source = source
        self.field = field
        self.variable = variable
        self._updating = False
        self._kind = {
            "Entry": "text", "TEntry": "text", "Spinbox": "text", "TSpinbox": "text",
            "TCombobox": "text", "Checkbutton": "check", "TCheckbutton": "check",
            "Text": "memo", "Label": "label", "TLabel": "label",
        }.get(widget.winfo_class())
        if self._kind == "label" and hasattr(widget, "watch") and hasattr(type(widget), "value"):
            self._kind = "picture"  # an ImageBox is a Label that shows a picture, not the text of the path
        self._picture = None
        if self._kind is None and hasattr(type(widget), "value") and hasattr(widget, "watch") and hasattr(widget, "unwatch"):
            self._kind = "value"
        if self._kind is None:
            raise TypeError(f"Cannot bind a {widget.winfo_class()} widget to data")
        if self._kind in {"text", "check"} and variable is None:
            raise TypeError(f"Binding a {widget.winfo_class()} needs its variable")
        if source.active and field not in source.columns:
            raise DataSourceError(
                f"Unknown column {field!r}; columns are {', '.join(source.columns)}"
            )
        if self._kind in {"text", "check"}:
            self._trace = variable.trace_add("write", self._variable_written)
        elif self._kind == "memo":
            widget.bind("<<Modified>>", self._memo_modified, add="+")
        elif self._kind == "value":
            self._many = isinstance(widget.value, (list, tuple))
            widget.watch(self._control_changed)
        self._apply_readonly()
        self._unsubscribe = source.subscribe(self._source_changed)
        self._invalid = None  # what to restore when the control stops being marked
        source._controls.append(self)
        widget.bind("<Destroy>", self._widget_destroyed, add="+")
        self.display()

    def _apply_readonly(self):
        """A field marked read-only, or any field of a DataSource that cannot be edited (an
        embedded copy, a query without a key), cannot be edited in its control: it is locked
        up front instead of failing on the first keystroke."""
        source = self.source
        if not (source.field_readonly(self.field) or (source.active and not source.editable)):
            return
        widget = self.widget
        state = "readonly" if self._kind == "text" else "disabled"
        if self._kind in {"label", "picture"}:
            return
        if self._kind == "value":
            if "readonly" in getattr(widget, "STATES", ()):
                widget.configure(state="readonly")
            elif hasattr(widget, "set_enabled"):
                widget.set_enabled(False)
            else:
                widget.configure(state=state)
            return
        if hasattr(widget, "state"):  # a ttk widget
            widget.state([state])
        else:
            widget.configure(state=state)

    def _widget_destroyed(self, event):
        if event.widget is self.widget:
            self._unsubscribe()
            if self._kind == "value":
                self.widget.unwatch(self._control_changed)
            if self in self.source._controls:
                self.source._controls.remove(self)

    def _source_changed(self, event):
        if event == "open":
            self._apply_readonly()
        if event != "edit":
            self.mark_valid()  # moved, cancelled, refreshed or posted: the bad value is gone
        self.display()

    def mark_invalid(self, focus=False):
        """Show that this control holds the value the database refused (red until edited)."""
        if self._invalid is not None or self._kind in {"label", "picture"}:
            return
        widget = self.widget
        background, border = INVALID_BACKGROUND, INVALID_BORDER
        if paint.shape_of(widget).contrast:  # the pink would hide the white text of a dark ground: the line says it
            palette = look.colours(widget)
            background, border = palette["surface"], palette["danger"]
        try:
            flag = getattr(type(widget), "invalid", None)
            if self._kind == "value" and getattr(flag, "fset", None) is not None:
                self._invalid = ("flag", widget.invalid)
                widget.invalid = True
            elif widget.winfo_class().startswith("T"):
                base = widget.cget("style") or widget.winfo_class()
                name = "TkradInvalid." + base
                style = ttk.Style(widget)
                style.configure(
                    name, fieldbackground=background, background=background,
                    bordercolor=border, lightcolor=border, darkcolor=border,
                )
                self._invalid = ("style", widget.cget("style"))
                widget.configure(style=name)
            else:
                saved = {
                    key: widget.cget(key)
                    for key in ("background", "highlightbackground", "highlightcolor", "highlightthickness")
                }
                self._invalid = ("options", saved)
                widget.configure(
                    background=background, highlightbackground=border,
                    highlightcolor=border, highlightthickness=2,
                )
            if focus:
                getattr(widget, "entry", widget).focus_set()
                if hasattr(widget, "selection_range") and self._kind == "text":
                    widget.selection_range(0, "end")
        except tk.TclError:
            self._invalid = None  # the control is gone

    def mark_valid(self):
        """Remove the red marking."""
        invalid, self._invalid = self._invalid, None
        if invalid is None:
            return
        try:
            if invalid[0] == "flag":
                self.widget.invalid = invalid[1]
            elif invalid[0] == "style":
                self.widget.configure(style=invalid[1])
            else:
                self.widget.configure(**invalid[1])
        except tk.TclError:
            pass

    @property
    def invalid(self):
        """True while the control is marked as holding a refused value."""
        return self._invalid is not None

    def _value(self):
        if not self.source.active or self.source.current < 0:
            return None
        return self.source.pending(self.field, self.source.field(self.field))

    def display(self):
        """Show the current record's value in the control."""
        value = self._value()
        self._updating = True
        try:
            # Only touch a control whose content differs, so typing is never interrupted.
            if self._kind == "check":
                if self.variable.get() != self._truth(value):
                    self.variable.set(self._truth(value))
            elif self._kind == "text":
                if self.variable.get() != self._text(value):
                    self.variable.set(self._text(value))
            elif self._kind == "value":
                self._show_value(value)
            elif self._kind == "picture":
                if self._picture != (type(value), value):  # decoding is slow: only a new value
                    _show_picture(self.widget, value)
                    self._picture = (type(value), value)
            elif self._kind == "label":
                shown = self._label_text(value)
                if str(self.widget.cget("text")) != shown:
                    self.widget.configure(text=shown)
            elif self.widget.get("1.0", "end-1c") != self._text(value):
                self._show_memo(self._text(value))
        except tk.TclError:
            pass  # the control is being destroyed
        finally:
            self._updating = False

    def _show_value(self, value):
        """Put ``value`` in a control with a ``value`` of its own."""
        widget = self.widget
        hold = getattr(widget, "hold_value", None)
        if hold is not None:
            hold(value)
            return
        if self._same(self._stored(widget.value), value):
            return
        if self._many:
            value = [part.strip() for part in self._text(value).split(",") if part.strip()]
        try:
            widget.value = value
        except (TypeError, ValueError):  # not a value of this control: show nothing, keep the field
            with contextlib.suppress(TypeError, ValueError):
                widget.value = None

    @staticmethod
    def _stored(value):
        """A control's value as the database holds it."""
        if isinstance(value, Decimal):
            return _plain_number(value)
        if isinstance(value, datetime.datetime):
            return value.isoformat(" ")
        if isinstance(value, (datetime.date, datetime.time)):
            return value.isoformat()
        if isinstance(value, datetime.timedelta):
            return format_duration(value)
        if isinstance(value, (list, tuple)):
            return ",".join(str(item) for item in value)
        return value

    @staticmethod
    def _same(shown, value):
        """Whether a control showing ``shown`` leaves ``value`` as it is (an id 1 is the text "1")."""
        if value is None:
            return shown is None or shown == ""
        if isinstance(value, bytes) or isinstance(shown, bytes):
            return shown == value  # no text of megabytes
        return shown is not None and (shown == value or str(shown) == str(value))

    def _control_changed(self):
        if self._updating or getattr(self.widget, "reloading", False):
            return
        self.mark_valid()
        value = self._stored(self.widget.value)
        if self.source.active and not self._same(value, self._value()):
            self._edited(value)

    def _label_text(self, value):
        """A Label shows the field's display format; editable controls always show raw text."""
        formatter = self.source.field_formatter(self.field)
        if formatter is None or value is None or isinstance(value, bytes):
            return self._text(value)
        return formatter(value)

    @staticmethod
    def _text(value):
        if value is None:
            return ""
        if isinstance(value, bytes):
            return f"<{len(value)} bytes>"
        return str(value)

    @staticmethod
    def _truth(value):
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "y", "t"}
        return bool(value)

    def _show_memo(self, text):
        state = self.widget.cget("state")
        self.widget.configure(state="normal")
        self.widget.delete("1.0", "end")
        self.widget.insert("1.0", text)
        self.widget.edit_modified(False)
        self.widget.configure(state=state)

    def _edited(self, value):
        """Buffer a user edit; a refused edit is reported and the old value shown again."""
        if self._updating or not self.source.active:
            return
        try:
            if isinstance(self.source.field(self.field), bytes) and not isinstance(value, (bytes, type(None))):
                raise DataSourceError(f"Column {self.field!r} holds binary data and is read-only")
            self.source.set_field(self.field, value)
        except DataSourceError as error:
            report_error(self.widget, error, self.source)
            self.display()

    def _variable_written(self, *_arguments):
        if not self._updating:
            self.mark_valid()
        value = self.variable.get()
        self._edited(int(value) if self._kind == "check" else value)

    def _memo_modified(self, _event):
        if self.widget.edit_modified():
            self.widget.edit_modified(False)
            if not self._updating:
                self.mark_valid()
                self._edited(self.widget.get("1.0", "end-1c"))


def bind_field(widget, source, field, variable=None):
    """Show ``field`` of ``source``'s current record in ``widget`` and edit it (see DataLink)."""
    return DataLink(widget, source, field, variable)


class DBNavigator(ttk.Frame):
    """First, prior, next, last, insert, delete, post, cancel and refresh as icon buttons in one bar for
    a DataSource, with a ``record / count`` label. Buttons that do not apply are disabled.

    ``attach(source)`` connects it. Insert adds an unsaved blank record (``append``) that
    Post writes. With ``confirm_delete`` the user is asked before a record is deleted.
    Database errors are shown in a message box.
    """

    ACTIONS = (  # name, icon, tooltip; None leaves a rule between two groups
        ("first", "first", "First record"),
        ("prior", "chevron_left", "Previous record"),
        ("next", "chevron_right", "Next record"),
        ("last", "last", "Last record"),
        None,
        ("insert", "plus", "New record"),
        ("delete", "trash", "Delete record"),
        None,
        ("post", "check", "Save changes"),
        ("cancel", "close", "Discard changes"),
        None,
        ("refresh", "refresh", "Read again"),
    )

    def __init__(self, master, confirm_delete=True, **options):
        super().__init__(master, **options)
        self.confirm_delete = confirm_delete
        self.source = None
        self._unsubscribe = None
        self.buttons = {}
        self._pictures = {}
        self._rules = []
        self._backing = look.Backing(self)
        inset = look.px(self, 4)
        for action in self.ACTIONS:
            if action is None:
                rule = tk.Frame(self, width=look.px(self, 1), borderwidth=0, highlightthickness=0)
                rule.pack(side="left", fill="y", padx=inset, pady=look.px(self, 9))
                self._rules.append(rule)
                continue
            name, _icon, tip = action
            button = ttk.Button(self, style="Navigator.Ghost.TButton", command=lambda action=name: self._press(action))
            button.pack(side="left", padx=(inset if name == "first" else 0, inset if name == "refresh" else 0), pady=inset)
            Tooltip(button, tip)
            self.buttons[name] = button
            if name == "prior":
                self.position = ttk.Label(self, anchor="center", width=9, style="Navigator.TLabel")
                self.position.pack(side="left", padx=look.px(self, 2))
        self.note = ttk.Label(self, style="NavigatorNote.TLabel")
        self.bind("<Destroy>", self._destroyed, add="+")
        self._update_state()
        look.follow(self, self._restyle)
        self._restyle()

    def _restyle(self):
        palette = look.colours(self)
        style = ttk.Style(self)
        surface = palette["surface"]
        style.configure("Navigator.Ghost.TButton", background=surface, padding=look.px(self, 6))
        style.configure("Navigator.TLabel", background=surface, foreground=palette["text_muted"])
        style.configure("NavigatorNote.TLabel", background=surface, foreground=palette["warning"])
        self._backing.paint(surface, palette["border"], look.px(self, 1))
        for rule in self._rules:
            rule.configure(background=palette["border"])
        for action in self.ACTIONS:
            if action is None:
                continue
            name, icon, _tip = action
            normal, off = (self._picture(icon, palette[role]) for role in ("text", "text_disabled"))
            self._pictures[name] = (normal, off)  # Tk blanks an image nobody holds
            self.buttons[name].configure(image=(normal, "disabled", off))

    def _picture(self, icon, colour):
        """An icon of the set, or the arrow to the first or last record, which the set does not have."""
        size = look.px(self, 16)
        if icon not in ("first", "last"):
            return icons.image(self, icon, size, colour)
        unit = size / 24
        lines = [[(17, 6), (11, 12), (17, 18)], [(7, 6), (7, 18)]]
        if icon == "last":
            lines = [[(24 - x, y) for x, y in line] for line in lines]
        return paint.strokes(self, size, size, [([(x * unit, y * unit) for x, y in line], 1.75 * unit, colour) for line in lines])

    def attach(self, source):
        """Control ``source`` (a DataSource); replaces any earlier one."""
        if self._unsubscribe is not None:
            self._unsubscribe()
        self.source = source
        self._unsubscribe = source.subscribe(lambda _event: self._update_state())
        self._update_state()

    def _destroyed(self, event):
        if event.widget is self and self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    def _update_state(self):
        source = self.source
        live = source is not None and source.active
        count = source.count if live else 0
        current = source.current if live else -1
        editable = live and source.editable
        enabled = {
            "first": current > 0,
            "prior": current > 0,
            "next": 0 <= current < count - 1,
            "last": 0 <= current < count - 1,
            "insert": editable,
            "delete": editable and current >= 0,
            "post": live and source.modified,
            "cancel": live and source.modified,
            "refresh": live,
        }
        try:
            for name, button in self.buttons.items():
                button.state(["!disabled"] if enabled[name] else ["disabled"])
            self.position.configure(text=f"{current + 1} / {count}")
            notice = source.notice if live else ""
            self.note.configure(text=notice)
            if notice:
                self.note.pack(side="left", padx=(look.px(self, 4), look.px(self, 12)))
            else:
                self.note.pack_forget()
        except tk.TclError:
            pass  # being destroyed

    def _press(self, action):
        source = self.source
        if source is None:
            return
        try:
            if action == "delete":
                if self.confirm_delete and not messagebox.askyesno(
                    "Delete record", "Delete the current record?", parent=self.winfo_toplevel()
                ):
                    return
                source.delete()
            elif action == "insert":
                source.append()
            else:
                getattr(source, action)()
        except DataSourceError as error:
            report_error(self, error)


def split_names(text):
    """Names from a comma separated string (or a sequence of names), blanks dropped."""
    if not text:
        return []
    parts = text.split(",") if isinstance(text, str) else text
    return [str(part).strip() for part in parts if str(part).strip()]


def split_top_level(text):
    """Split ``text`` on commas that are not inside ``{}`` or ``()`` (a ``{:,}`` format has one)."""
    parts, depth, start = [], 0, 0
    for position, char in enumerate(text):
        if char in "{(":
            depth += 1
        elif char in "})":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            parts.append(text[start:position])
            start = position + 1
    parts.append(text[start:])
    return [part.strip() for part in parts if part.strip()]


def _bool_formatter(argument):
    true_text, false_text = "\u2713", ""
    if argument is not None:
        true_text, separator, false_text = argument.partition("/")
        if not separator:
            raise ValueError(f"bool({argument}) needs two texts: bool(Yes/No)")

    def format_bool(value):
        return true_text if value else false_text

    return format_bool


def _pattern_formatter(spec):
    pattern = spec if "{" in spec else "{:" + spec + "}"
    problems = []
    for sample in (1, 1.5, "x"):
        try:
            pattern.format(sample)
            break
        except IndexError:
            raise ValueError(
                f"format {spec!r} must use exactly one replacement field such as {{:.2f}}"
            ) from None
        except KeyError:
            raise ValueError(
                f"format {spec!r} must not name its field; use an unnamed one such as {{:.2f}}"
            ) from None
        except ValueError as error:
            problems.append(str(error))
    else:
        raise ValueError(f"format {spec!r} is not valid: {problems[0]}")

    def format_value(value):
        try:
            return pattern.format(value)
        except (ValueError, TypeError):
            return str(value)

    return format_value


def parse_formats(text):
    """Column name -> function turning a raw value into display text.

    ``text`` is a comma list of ``column:format``: ``bool`` (a check mark, or blank, with
    ``bool(Yes/No)`` for other texts) or a ``str.format`` pattern such as ``{:.2f}`` or
    ``{:,}`` (the braces may be left out: ``price:.2f``). NULL always shows as blank.
    """
    formatters = {}
    for entry in split_top_level(text or ""):
        name, colon, spec = entry.partition(":")
        name, spec = name.strip(), spec.strip()
        if not colon or not name or not spec:
            raise ValueError(f"column format {entry!r} must look like 'price:{{:.2f}}'")
        if spec == "bool":
            formatters[name] = _bool_formatter(None)
        elif spec.startswith("bool(") and spec.endswith(")"):
            formatters[name] = _bool_formatter(spec[5:-1])
        else:
            formatters[name] = _pattern_formatter(spec)
    return formatters


def parse_tags(text):
    """Tag name -> Treeview tag options, from ``name:background`` or ``name:background/foreground``."""
    tags = {}
    for entry in split_top_level((text or "").replace(";", ",")):
        name, colon, colors = entry.partition(":")
        name = name.strip()
        background, _, foreground = colors.partition("/")
        if not colon or not name or not (background.strip() or foreground.strip()):
            raise ValueError(f"row tag {entry!r} must look like 'low:#ffe0e0' or 'late:#fff/#c00'")
        options = {}
        if background.strip():
            options["background"] = background.strip()
        if foreground.strip():
            options["foreground"] = foreground.strip()
        tags[name] = options
    return tags


class DBGrid(ttk.Treeview):
    """A table of a DataSource's rows; the selected row is the DataSource's current record.

    ``attach(source)`` connects it and builds the columns from ``source.columns``. With
    ``editable``, double-click a cell to edit it: Enter stores it (and posts it, except in a
    new record that the navigator's Post button writes), Escape cancels. A refused edit is
    shown in a message box and the old value comes back.

    ``formats`` (``price:{:.2f}, active:bool``) sets how columns are displayed and ``tags``
    (``low:#ffe0e0``) defines row tags; assign ``on_row_style(row)`` (``row`` is a dict of
    raw values) to return a tag name, or None, for each row. Editing always shows and
    writes raw values, never the formatted text.
    """

    def __init__(self, master, editable=False, columns=None, formats="", tags="", **options):
        options.setdefault("selectmode", "browse")
        options["show"] = "headings"
        super().__init__(master, **options)
        self.editable = editable
        self.source = None
        self._unsubscribe = None
        self._syncing = False
        self._editor = None
        self._drawn = 0  # how many items the tree holds
        self._marked = -1  # the row last drawn as the current one
        self.on_row_style = None
        self._formatters = parse_formats(formats)
        for tag, tag_options in parse_tags(tags).items():
            self.tag_configure(tag, **tag_options)
        self.bind("<<TreeviewSelect>>", self._selected)
        self.bind("<Double-Button-1>", self._begin_edit)
        self.bind("<Destroy>", self._destroyed, add="+")
        declared = split_names(columns)
        if declared:
            self.set_columns(declared)

    def attach(self, source):
        """Show ``source`` (a DataSource); replaces any earlier one."""
        if self._unsubscribe is not None:
            self._unsubscribe()
        self.source = source
        self._unsubscribe = source.subscribe(self._source_changed)
        self._rebuild()

    def column_names(self):
        """The grid's current column names (declared up front or taken from the source)."""
        return list(self.tk.splitlist(self.cget("columns")))

    def set_columns(self, names):
        """Use ``names`` as the columns (also used before a source is open).

        A column that is already there keeps its heading text and width, so declared columns
        that the data source also has survive ``open()``.
        """
        kept = {
            name: (self.heading(name, "text"), self.column(name, "width"))
            for name in self.column_names()
        }
        names = list(dict.fromkeys(names))
        self.configure(columns=tuple(names))
        for name in names:
            text, width = kept.get(name, (name, max(60, 10 * len(name) + 20)))
            self.heading(name, text=text)
            self.column(name, width=width, stretch=True)

    def _apply_fields(self):
        """Heading, width and visibility the DataSource's field definitions set explicitly;
        anything a field does not define stays as the application configured the grid."""
        source = self.source
        names = self.column_names()
        for name in names:
            if source.fields.get(name, {}).get("label"):
                self.heading(name, text=source.field_label(name))
            width = source.field_width(name)
            if width:
                self.column(name, width=width)
        if any(not source.field_visible(name) for name in names):
            shown = self.tk.splitlist(self.cget("displaycolumns"))
            shown = names if shown == ("#all",) else [name for name in shown if name in names]
            self.configure(displaycolumns=[name for name in shown if source.field_visible(name)])

    def _destroyed(self, event):
        if event.widget is self and self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    @staticmethod
    def _raw_text(value):
        if value is None:
            return ""
        if isinstance(value, bytes):
            return f"<{len(value)} bytes>"
        return str(value)

    def _cell(self, name, value):
        if value is None:
            return ""
        formatter = self._formatters.get(name)
        if formatter is None and self.source is not None:
            formatter = self.source.field_formatter(name)
        if formatter is None or isinstance(value, bytes):
            return self._raw_text(value)
        return formatter(value)

    def _raw_values(self, index):
        source = self.source
        values = list(source.row(index))
        if index == source.current:
            for position, name in enumerate(source.columns):
                values[position] = source.pending(name, values[position])
        return values

    def _row_values(self, index):
        return [
            self._cell(name, value)
            for name, value in zip(self.source.columns, self._raw_values(index))
        ]

    def _row_tags(self, index):
        if self.on_row_style is None:
            return ()
        row = dict(zip(self.source.columns, self._raw_values(index)))
        try:
            tag = self.on_row_style(row)
        except Exception:  # a failing handler must not blank the grid; report it like Tk does
            self.winfo_toplevel().report_callback_exception(*sys.exc_info())
            return ()
        return (tag,) if tag else ()

    def _item_options(self, index):
        return {"values": self._row_values(index), "tags": self._row_tags(index)}

    def _rebuild(self):
        self._end_edit(commit=False)
        source = self.source
        self._syncing = True
        try:
            self.delete(*self.get_children())
            self._drawn, self._marked = 0, -1
            if source is None or not source.active:
                return
            if self.column_names() != source.columns:
                self.set_columns(source.columns)
            self._apply_fields()
            for index in range(source.count):
                self.insert("", "end", iid=str(index), **self._item_options(index))
            self._drawn, self._marked = source.count, source.current
            self._select_current()
        except tk.TclError:
            pass  # being destroyed
        finally:
            self._syncing = False

    def _select_current(self):
        source = self.source
        if source.current >= 0 and self.exists(str(source.current)):
            iid = str(source.current)
            self.selection_set(iid)
            self.focus(iid)
            self.see(iid)
        else:
            self.selection_set(())

    def _source_changed(self, event):
        if event in {"move", "edit"} and self.source.active and not self._editor:
            self._syncing = True
            try:
                if event == "edit" and self.source.current >= 0:
                    self.item(str(self.source.current), **self._item_options(self.source.current))
                elif event == "move":
                    self._show_move()
            except tk.TclError:
                pass
            finally:
                self._syncing = False
        else:
            self._rebuild()

    def _show_move(self):
        """Redraw what a move can change: the row left and the row arrived at, and the new
        record that was dropped. Anything else that changes rows sends its own event."""
        source = self.source
        if source.count == self._drawn - 1:  # an untouched new record, always the last
            self.delete(str(source.count))
            self._drawn = source.count
        if source.count != self._drawn:
            self._rebuild()
            return
        for index in {self._marked, source.current}:
            if 0 <= index < self._drawn:
                self.item(str(index), **self._item_options(index))
        self._marked = source.current
        self._select_current()

    def _selected(self, _event):
        if self._syncing or self.source is None or not self.source.active:
            return
        chosen = self.selection()
        if not chosen:
            return
        try:
            self.source.move_to(int(chosen[0]))
        except DataSourceError as error:
            report_error(self, error)
            self._rebuild()

    # -- in-place editing ----------------------------------------------------------------

    def _begin_edit(self, event):
        if not self.editable or self.source is None or not self.source.active:
            return None
        if self.identify_region(event.x, event.y) != "cell":
            return None
        iid, column = self.identify_row(event.y), self.identify_column(event.x)
        index = int(iid)
        shown = self.tk.splitlist(self.cget("displaycolumns"))
        if shown == ("#all",):
            shown = self.source.columns
        name = shown[int(column.lstrip("#")) - 1]  # "#n" counts the displayed columns
        position = self.source.columns.index(name)
        if self.source.field_readonly(name):
            return "break"
        if index != self.source.current:
            try:
                self.source.move_to(index)
            except DataSourceError as error:
                report_error(self, error)
                return "break"
            if self.source.current != index:
                return "break"  # moving posted a record and reordered the rows
        if isinstance(self.source.row(index)[position], bytes):
            return "break"
        x, y, width, height = self.bbox(iid, column)
        entry = ttk.Entry(self)
        entry.insert(0, self._raw_text(self._raw_values(index)[position]))
        entry.select_range(0, "end")
        entry.place(x=x, y=y, width=width, height=height)
        entry.focus_set()
        entry.bind("<Return>", lambda _e: self._end_edit(commit=True))
        entry.bind("<Escape>", lambda _e: self._end_edit(commit=False))
        entry.bind("<FocusOut>", lambda _e: self._end_edit(commit=True))
        self._editor = (entry, name)
        return "break"

    def _end_edit(self, commit):
        if self._editor is None:
            return
        entry, name = self._editor
        self._editor = None
        text = entry.get()
        entry.destroy()
        if not commit:
            return
        source = self.source
        others = any(other != name for other in source._pending)  # typed elsewhere, not to be lost with the cell
        try:
            # An unchanged text is not an edit: writing it would turn NULL into an empty string.
            if not source.active or text != self._raw_text(source.pending(name, source.field(name))):
                source.set_field(name, text)
            if not source.inserting:
                source.post()
        except DataSourceError as error:
            report_error(self, error)
            if not source.inserting:
                if others:
                    source._pending.pop(name, None)
                    source._notify("edit")
                else:
                    source.cancel()
        self._rebuild()
