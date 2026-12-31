"""A SQLite browser: schema tree, editable table with a form, and a SQL editor with results.

    python examples/sqlite_studio.py [database.db]    # without one a small sample database is opened
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import (
    codeview,
    dbfields,
    dialogs,
    grid,
    look,
    model,
    panes,
    press,
    runtime,
    scroll,
    theme,
    toast,
    tree,
    window,
)
from tkraft.navigation import MenuItem

ROW_LIMIT = 1000  # rows shown for one query
QUERY_TIMEOUT = 5.0  # seconds before a running statement is stopped
DEMO_SQL = """
CREATE TABLE suppliers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT
);
CREATE TABLE items (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    supplier_id INTEGER REFERENCES suppliers(id),
    quantity INTEGER NOT NULL DEFAULT 0,
    price REAL
);
INSERT INTO suppliers (id, name, country) VALUES
    (1, 'Northwind Traders', 'United Kingdom'),
    (2, 'Acme Supply', 'United States'),
    (3, 'Kontor GmbH', 'Germany');
INSERT INTO items (id, name, supplier_id, quantity, price) VALUES
    (1, 'Tea, 250 g', 1, 14, 4.50),
    (2, 'Coffee beans, 1 kg', 2, 6, 18.00),
    (3, 'Paper cups, 100', 3, 40, 7.25),
    (4, 'Honey, 500 g', 1, 9, 8.75),
    (5, 'Desk lamp', 2, 2, 34.90);
"""


def quote_name(name: str) -> str:
    """A table name as SQLite writes it between double quotes."""
    return '"' + name.replace('"', '""') + '"'


def make_demo_database(folder: Path) -> Path:
    """Write the sample database into ``folder`` unless it is already there."""
    path = folder / "studio-demo.db"
    if not path.exists():
        connection = sqlite3.connect(path)
        try:
            connection.executescript(DEMO_SQL)
            connection.commit()
        finally:
            connection.close()
    return path


def connect_database(path: Path) -> sqlite3.Connection:
    """Open a SQLite file for reading and writing, without creating one that is missing."""
    if not path.is_file():
        raise sqlite3.OperationalError(f"{path} is not a file")
    connection = sqlite3.connect(f"file:{quote(str(path.resolve()))}?mode=rw", uri=True)
    connection.isolation_level = None  # every statement is committed as it finishes
    try:
        connection.execute("SELECT name FROM sqlite_master LIMIT 1").fetchall()  # a file that is not a database fails here
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def read_schema(connection: sqlite3.Connection) -> dict[str, list[tuple[str, str]]]:
    """The tables of an open database, with the name and declared type of each column, in order."""
    found: dict[str, list[tuple[str, str]]] = {}
    names = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    for name in names:
        columns = connection.execute("SELECT name, type FROM pragma_table_info(?) ORDER BY cid", (name,)).fetchall()
        found[name] = [(str(column), str(kind or "")) for column, kind in columns]
    return found


class SqliteStudio:
    """The window. ``connection`` answers the schema and the SQL editor; each table has its own DataSource."""

    def __init__(self, root: tk.Tk, database: Path | None = None) -> None:
        self.root = root
        self.path: Path | None = None
        self.connection: sqlite3.Connection | None = None
        self.tables: dict[str, list[tuple[str, str]]] = {}
        self.source: runtime.DataSource | None = None
        self.table: str | None = None
        self.timeout = QUERY_TIMEOUT
        self._unsubscribe = None  # of the table's DataSource
        self._schema_nodes: dict[str, tuple[str, str]] = {}  # tree id -> ("table" or "column", table name)
        self._demo: tempfile.TemporaryDirectory[str] | None = None

        px = theme.attach(root, {"mode": "system"}).px
        self.app = window.AppWindow(root, "SQLite Studio", size=(1180, 760), min_size=(780, 520))
        self.app.menu_bar.add_menu("&File", [
            MenuItem("Open database", self.choose_database, icon="folder", shortcut="Ctrl+O"), "-", MenuItem("Quit", self.app.close, shortcut="Ctrl+Q"),
        ])
        self.app.toolbar.add_button("folder", "Open", self.choose_database)
        self.where = self.app.status_bar.add_panel("No database open", width="stretch")
        self.rows_note = self.app.status_bar.add_panel("", width=160)
        self.toast = toast.Toast(root, margin=48)

        pad = px(10)
        body = ttk.Frame(self.app.body, padding=(pad, pad, pad, pad))
        body.pack(fill="both", expand=True)
        split = panes.Panes(body)
        split.pack(fill="both", expand=True)
        self.schema = tree.DataTree(split, heading="Schema", selectmode="browse")
        self.schema.on_select = self.schema_chosen
        right = panes.Panes(split, orient="vertical")
        self.table_area = ttk.Frame(right)
        self.navigator: runtime.DBNavigator | None = None
        self.grid: runtime.DBGrid | None = None
        self.form: dbfields.DbForm | None = None

        bottom = ttk.Frame(right, padding=(0, px(6), 0, 0))
        bar = ttk.Frame(bottom)
        bar.pack(fill="x")
        ttk.Label(bar, text="Query", style="Muted.TLabel").pack(side="left")
        self.result_note = ttk.Label(bar, text="", style="Muted.TLabel")
        self.result_note.pack(side="left", padx=(px(8), 0))
        press.Button(bar, "Run", self.run_query, kind="accent", icon="play").pack(side="right")
        editor_host = ttk.Frame(bottom, height=px(104))
        editor_host.pack(fill="x", pady=(px(4), px(6)))
        editor_host.pack_propagate(False)
        self.editor = codeview.CodeEditor(editor_host, value="", highlighter=codeview.SQL, folder=None, completer=None)
        self.editor.pack(fill="both", expand=True)
        self.editor.text.bind("<Control-Return>", self._run_key, add="+")
        self.results = grid.DataGrid(bottom, empty_text="Run a query to see its rows")
        self.results.pack(fill="both", expand=True)

        split.add_pane(self.schema, size=px(230), minsize=px(150))
        split.add_pane(right, minsize=px(420), weight=1)
        right.add_pane(self.table_area, minsize=px(200), weight=1)
        right.add_pane(bottom, minsize=px(180), weight=1)
        root.bind("<Destroy>", self._root_destroyed, add="+")
        if database is None:
            self._demo = tempfile.TemporaryDirectory(prefix="tkraft-sqlite-")
            database = make_demo_database(Path(self._demo.name))
        self.open_database(database)

    # -- opening ----------------------------------------------------------------------------------

    def choose_database(self) -> None:
        chosen = dialogs.OpenDialog(self.root, "Open a SQLite database", ("SQLite databases|*.db *.sqlite *.sqlite3", "All files|*.*")).execute()
        if chosen:
            self.open_database(Path(chosen))

    def open_database(self, path: Path) -> bool:
        """Open a database file; a file that is not one leaves the one already open as it was."""
        path = Path(path)
        try:
            connection = connect_database(path)
            tables = read_schema(connection)
        except sqlite3.Error as error:
            self.toast.show(f"Cannot open {path.name}: {error}", kind="error")
            return False
        self._clear_table()
        if self.connection is not None:
            self.connection.close()
        self.connection, self.path, self.tables = connection, path, tables
        self.schema_nodes_reset()
        self.fill_schema()
        self.where.text = str(path)
        self.app.title = f"{path.name} - SQLite Studio"
        self.results.model = model.TableModel()
        self.result_note.configure(text="")
        self.rows_note.text = ""
        if tables:
            first = next(iter(tables))
            self.select_node("table", first)
            self.show_table(first)
            self.editor.value = f"SELECT * FROM {quote_name(first)} LIMIT 100;"
        else:
            self.editor.value = "-- This database has no tables yet.\nCREATE TABLE notes (id INTEGER PRIMARY KEY, text TEXT);"
        return True

    # -- schema tree ------------------------------------------------------------------------------

    def schema_nodes_reset(self) -> None:
        self._schema_nodes = {}

    def fill_schema(self) -> None:
        self.schema.clear()
        self._schema_nodes = {}
        for table_name, columns in self.tables.items():
            node = self.schema.add("", table_name, open=True)
            self._schema_nodes[node] = ("table", table_name)
            for column_name, column_type in columns:
                child = self.schema.add(node, f"{column_name}  {column_type}".rstrip())
                self._schema_nodes[child] = ("column", table_name)

    def schema_node(self, kind: str, table_name: str) -> str | None:
        return next((node for node, found in self._schema_nodes.items() if found == (kind, table_name)), None)

    def select_node(self, kind: str, table_name: str) -> None:
        node = self.schema_node(kind, table_name)
        if node is not None:
            self.schema.select(node)

    def schema_chosen(self, chosen: list[str]) -> None:
        if not chosen:
            return
        kind, table_name = self._schema_nodes.get(chosen[0], ("", ""))
        if kind == "table":
            self.show_table(table_name)

    def reload_schema(self) -> None:
        """Read the tables again after a statement that may have changed them."""
        if self.connection is None:
            return
        try:
            self.tables = read_schema(self.connection)
        except sqlite3.Error as error:
            self.toast.show(f"Cannot read the schema: {error}", kind="error")
            return
        self.fill_schema()
        if self.table in self.tables:
            self.select_node("table", str(self.table))
            self.show_table(self.table, force=True)
        elif self.tables:
            first = next(iter(self.tables))
            self.select_node("table", first)
            self.show_table(first)
        else:
            self._clear_table()

    # -- the table --------------------------------------------------------------------------------

    def _clear_table(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self.source is not None:
            self.source.close()
        self.source = None
        self.table = None
        self.navigator = self.grid = self.form = None
        for child in self.table_area.winfo_children():
            child.destroy()
        self.rows_note.text = ""

    def show_table(self, name: str, force: bool = False) -> None:
        """Show the rows and form of a table. A table that cannot be opened leaves the last one showing."""
        if not force and name == self.table and self.source is not None and self.source.active:
            return
        try:
            source = runtime.DataSource(self.root, database=Path(self.path or "").name, base_dir=str(Path(self.path or "").parent), table=name, active=False)
            source.open()
        except runtime.DataSourceError as error:
            source.close()
            self.toast.show(f"Cannot open {name}: {error}", kind="error")
            return
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self.source is not None:
            self.source.close()
        for child in self.table_area.winfo_children():
            child.destroy()
        self.source, self.table = source, name
        self._unsubscribe = source.subscribe(lambda _event, source=source: self._rows_changed(source))

        gap = look.px(self.root, 6)
        self.navigator = runtime.DBNavigator(self.table_area)
        self.navigator.pack(fill="x", pady=(0, gap))
        self.navigator.attach(source)
        middle = panes.Panes(self.table_area)
        middle.pack(fill="both", expand=True)
        self.grid = runtime.DBGrid(middle, editable=True, height=10)
        self.grid.attach(source)
        form_scroll = scroll.ScrollFrame(middle, scrollbars="vertical", fit_width=True)
        self.form = dbfields.DbForm(form_scroll.body, source)
        self.form.pack(fill="x", padx=gap, pady=gap)
        middle.add_pane(self.grid, minsize=look.px(self.root, 240), weight=1)
        middle.add_pane(form_scroll, size=look.px(self.root, 310), minsize=look.px(self.root, 200))
        form_scroll.refresh()
        self._rows_changed(source)

    def _rows_changed(self, source: runtime.DataSource) -> None:
        if source is self.source:
            self.rows_note.text = f"{source.count:,} row{'s' if source.count != 1 else ''}" if source.active else ""

    # -- the query --------------------------------------------------------------------------------

    def _run_key(self, _event: tk.Event) -> str:
        self.run_query()
        return "break"

    def run_query(self) -> dict[str, object]:
        """Run the statement in the editor and show its rows or what it changed."""
        sql = self.editor.value.strip()
        if self.connection is None:
            self.result_note.configure(text="Open a database first.")
            self.results.model = model.TableModel()
            return {"error": "No database is open."}
        if not sql:
            self.result_note.configure(text="Type a statement to run.")
            self.results.model = model.TableModel()
            return {"error": "No statement."}
        deadline = time.monotonic() + self.timeout
        self.connection.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
        try:
            cursor = self.connection.execute(sql)
            if cursor.description is None:
                changed = cursor.rowcount
                note = f"Statement ran. {changed:,} row{'s' if changed != 1 else ''} changed." if changed >= 0 else "Statement ran."
                self.result_note.configure(text=note)
                self.reload_schema()
                return {"rows": 0, "changed": changed, "note": note}
            names = [str(description[0]) if description[0] else f"column {number + 1}" for number, description in enumerate(cursor.description)]
            found = cursor.fetchmany(ROW_LIMIT + 1)
        except sqlite3.Error as error:
            message = f"Stopped after {self.timeout:g} seconds." if "interrupted" in str(error).lower() else f"Query failed: {error}"
            self.result_note.configure(text=message)
            self.results.model = model.TableModel()
            return {"error": message}
        finally:
            self.connection.set_progress_handler(None, 0)
        more = len(found) > ROW_LIMIT
        shown = found[:ROW_LIMIT]
        columns = [{"key": f"c{number}", "heading": name} for number, name in enumerate(names)]
        self.results.model = model.TableModel(columns, shown)
        count = f"{len(shown):,} row{'s' if len(shown) != 1 else ''}"
        note = f"{count} (first {ROW_LIMIT:,} shown)" if more else count
        self.result_note.configure(text=note)
        return {"rows": len(shown), "more": more, "columns": names}

    def _root_destroyed(self, event: tk.Event) -> None:
        if event.widget is not self.root:
            return
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self.source is not None:
            self.source.close()
            self.source = None
        if self.connection is not None:
            self.connection.close()
            self.connection = None
        if self._demo is not None:
            self._demo.cleanup()
            self._demo = None


def main() -> None:
    database = None
    if len(sys.argv) > 1:
        database = Path(sys.argv[1]).resolve()
        if not database.is_file():
            sys.exit(f"{database} is not a file")
    root = tk.Tk()
    root.studio = SqliteStudio(root, database)  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
