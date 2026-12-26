"""The current record of a table of rows, and controls bound to its fields. Standard library only.

``RecordSet`` is what ``Query`` (a database) and ``MemoryTable`` (rows in memory, CSV or JSON) share:

    source.model            the ``TableModel`` a grid, list or combo shows
    source.current          the index of the current row (-1 when there are no rows); ``select(i)``,
                            ``first()``, ``prior()``, ``next()``, ``last()`` move it
    source.record           the current row as a dict; ``source.row`` is a live mapping to it
    source.set_field(k, v)  change a field of the current row; ``post()`` writes it, and moving away
                            from the row posts it first. ``cancel_edit()`` drops the change.
    source.append()         start a new row; ``post()`` stores it, ``cancel_edit()`` drops it, and so does
                            moving away from it before any field was set
    source.delete()         remove the current row
    source.subscribe(cb)    ``cb(event)`` after ``move``, ``change``, ``reload``, ``post`` or ``error``

A change that cannot be stored (the database refuses it, a value breaks a rule of its column) is reported through
``on_error(source, error)`` (a message box when none is set), the row keeps what the user typed, and the
call returns False. Nothing is lost and nothing is half written.

``bind_field(control, source, "column")`` shows a field in a control and writes the control's changes
back: text boxes post when they lose focus, check boxes, lists, radio buttons and pickers post at once.
A text box is a Tk or ttk entry, spin box, combo box or text, and a field of this library whose class sets
``posts_on_exit = True`` (``fields.LabeledEntry`` and ``fields.NumberEntry`` do). A new row is the exception:
its fields are filled one after another, so no control posts it. ``post()`` or moving away from it does.
``attach(grid, source)`` shows the model in a DataGrid and keeps the grid's selection and the current
row the same.
"""

from __future__ import annotations

import datetime
import tkinter as tk
from collections.abc import Callable, Iterator, MutableMapping
from typing import Any

from . import model as models
from . import value as values
from .duration import format_duration


class RecordError(Exception):
    """A record operation that was refused; the message is for the user."""


class RowProxy(MutableMapping):
    """The current row as a mapping that follows the current row: reads show a field that is waiting to be
    posted, writes wait for ``post()`` (and so do not hit the database on every key)."""

    def __init__(self, source: RecordSet) -> None:
        self._source = source

    def __getitem__(self, key: str) -> Any:
        if self._source.current < 0 or key not in self._source.model.keys:
            raise KeyError(key)
        return self._source.field(key)

    def __setitem__(self, key: str, value: Any) -> None:
        self._source.set_field(key, value)

    def __delitem__(self, key: str) -> None:
        raise TypeError("A field cannot be removed")

    def __iter__(self) -> Iterator[str]:
        return iter(self._source.model.keys if self._source.current >= 0 else ())

    def __len__(self) -> int:
        return len(self._source.model.keys) if self._source.current >= 0 else 0

    def __repr__(self) -> str:
        return f"<row {dict(self) if self._source.current >= 0 else None}>"


class RecordSet:
    """A model plus a current row, a pending edit and listeners."""

    def __init__(self, master: Any = None, name: str = "records") -> None:
        self.master = master
        self.name = name
        self.model: models.TableModel = models.TableModel()
        self.on_error: Callable[[RecordSet, Exception], Any] | None = None
        self.error = ""
        self._current = -1
        self._pending: dict[str, Any] = {}
        self._inserting = -1  # the index of a new row that is not stored yet
        self._blank = False  # the new row is as ``append()`` made it: no value given, none set since
        self._loading = False  # the owner is replacing every row and sets the current row itself
        self._listeners: list[Callable[[str], None]] = []
        self._unsubscribe_model: Callable[[], None] | None = None
        self.row = RowProxy(self)

    # -- the model -----------------------------------------------------------------------------------------
    def _use_model(self, model: models.TableModel) -> None:
        if self._unsubscribe_model is not None:
            self._unsubscribe_model()
        self.model = model
        self._unsubscribe_model = model.subscribe(self._model_changed)

    def _model_changed(self, change: models.Change) -> None:
        count = self.model.count()
        if change.kind == "reset":
            if self._loading:
                return
            self._pending, self._inserting = {}, -1  # nothing says which of the new rows they belonged to
            self._current = min(self._current, count - 1)
        elif change.kind == "insert":
            if change.index <= self._current:
                self._current += change.count
            if change.index <= self._inserting:
                self._inserting += change.count
        elif change.kind == "remove":
            if change.index <= self._current < change.index + change.count:
                self._current = min(change.index, count - 1)
                self._pending = {}
            elif change.index < self._current:
                self._current -= change.count
            if change.index <= self._inserting < change.index + change.count:
                self._inserting = -1
            elif change.index < self._inserting:
                self._inserting -= change.count
        if count == 0:
            self._current = -1
        elif self._current < 0:
            self._current = 0
        self._tell("change")

    # -- state ------------------------------------------------------------------------------------------------
    @property
    def count(self) -> int:
        return self.model.count()

    @property
    def current(self) -> int:
        return self._current

    @current.setter
    def current(self, index: int) -> None:
        self.select(index)

    @property
    def columns(self) -> list[models.Column]:
        return list(self.model.columns)

    @property
    def rows(self) -> list[dict[str, Any]]:
        return [self.model.record_dict(i) for i in range(self.model.count())]

    @property
    def record(self) -> dict[str, Any] | None:
        """The current row as a dict, with the edit that waits to be posted."""
        if self._current < 0:
            return None
        found = {key: self.model.value(self._current, key) for key in self.model.keys}
        found.update(self._pending)
        return found

    @property
    def modified(self) -> bool:
        return bool(self._pending) or self._inserting >= 0

    @property
    def inserting(self) -> bool:
        return self._inserting >= 0 and self._inserting == self._current

    def field(self, name: str) -> Any:
        """A field of the current row (the pending value when it has been changed)."""
        self.model.column(name)
        if self._current < 0:
            raise RecordError(f"{self.name} has no current row")
        if name in self._pending:
            return self._pending[name]
        return self.model.value(self._current, name)

    def readonly(self, name: str) -> bool:
        """Whether a field cannot be changed (calculated, not editable, or the source is read only)."""
        column = self.model.column(name)
        return not column.editable or not self.writable

    @property
    def writable(self) -> bool:
        return True

    # -- listeners ----------------------------------------------------------------------------------------------
    def subscribe(self, callback: Callable[[str], None]) -> Callable[[], None]:
        self._listeners.append(callback)
        return lambda: self._listeners.remove(callback) if callback in self._listeners else None

    def _tell(self, event: str) -> None:
        for callback in list(self._listeners):
            try:
                callback(event)
            except Exception as error:  # noqa: BLE001 - one listener failing must not stop the others
                self._report(error, quiet=True)

    def _report(self, error: Exception, quiet: bool = False) -> None:
        """Say that something failed: ``on_error``, else the application's error path (a message box for
        a refused change)."""
        if isinstance(error, models.EditRefused | RecordError) or not quiet:
            self.error = str(error)
        if self.on_error is not None:
            self.on_error(self, error)
            return
        parent = self.master if isinstance(self.master, tk.Misc) else None
        if isinstance(error, models.EditRefused | RecordError):
            try:
                from tkinter import messagebox

                messagebox.showerror("Cannot save", str(error), parent=parent)
                return
            except tk.TclError:
                pass
        root = parent._root() if parent is not None else getattr(tk, "_default_root", None)
        if root is not None:
            root.report_callback_exception(type(error), error, error.__traceback__)
        else:
            models.report_error(error)

    # -- moving ---------------------------------------------------------------------------------------------------
    def select(self, index: int) -> bool:
        """Make a row current. A pending edit is posted first; when that fails the move is refused."""
        count = self.model.count()
        if count == 0:
            self._current = -1
            return False
        index = max(0, min(int(index), count - 1))
        if index == self._current:
            return True
        if not self._leave_row():
            return False
        count = self.model.count()
        self._current = max(0, min(index, count - 1)) if count else -1
        self._tell("move")
        return True

    def first(self) -> bool:
        return self.select(0)

    def last(self) -> bool:
        return self.select(self.model.count() - 1)

    def next(self) -> bool:
        return self.select(self._current + 1)

    def prior(self) -> bool:
        return self.select(self._current - 1)

    # -- editing ------------------------------------------------------------------------------------------------
    def set_field(self, name: str, value: Any) -> None:
        """Change a field of the current row. It is written by ``post()``."""
        column = self.model.column(name)
        if self._current < 0:
            raise RecordError(f"{self.name} has no current row to change")
        if column.formula:
            raise RecordError(f"{column.heading} is calculated and cannot be edited")
        if not self.writable or not column.editable:
            raise RecordError(f"{column.heading} cannot be edited")
        if value == self.model.value(self._current, name) and name not in self._pending:
            return
        self._pending[name] = value
        self._blank = False
        self._tell("change")

    def cancel_edit(self) -> None:
        """Drop what was typed since the last post; a new row that was not stored is removed."""
        was_new = self._inserting >= 0
        self._pending = {}
        if was_new:
            index, self._inserting = self._inserting, -1
            self._remove_local(index)
        self._tell("change")

    def _remove_local(self, index: int) -> None:
        models.TableModel.remove(self.model, index)

    def _leave_row(self) -> bool:
        """Settle the current row before another becomes current: a new row that nobody filled is dropped,
        anything else that waits is posted. False when the post was refused."""
        if self.inserting and self._blank and not self._pending:
            self.cancel_edit()
            return True
        return self.post()

    def _check(self) -> None:
        """Hold what is about to be written against the column rules (``Column.check``, which a grid's cell
        editor asks too). A new row is checked in every column, a stored row in the fields that changed."""
        if self._current < 0:
            return
        new = self._inserting == self._current
        for column in self.model.columns:
            if column.formula or not (new or column.key in self._pending):
                continue
            message = column.check(self.field(column.key))
            if message:
                raise RecordError(f"{column.heading}: {message}")

    def post(self) -> bool:
        """Write the pending edit. True when there was nothing to write or it was stored. A value that breaks
        a rule of its column (``required``, ``minimum``, ``maximum``, ``pattern``) is not stored: the reason
        is reported and the call returns False."""
        if not self.modified:
            return True
        try:
            self._check()
            self._write()
        except (models.EditRefused, RecordError) as error:
            self._report(error)
            return False
        self.error = ""
        self._pending = {}
        self._inserting = -1
        self._tell("post")
        return True

    def _write(self) -> None:
        """Store ``_pending`` in the current row. A subclass that has a database overrides this."""
        index = self._current
        if self._pending:
            self.model.set_fields(index, self._pending)

    def append(self, **values: Any) -> bool:
        """Start a new row (after the last) and make it current; ``post()`` stores it."""
        if not self._leave_row():
            return False
        blank = {key: None for key in self.model.keys if not self.model.column(key).formula}
        blank.update(values)
        index = self.model.count()
        models.TableModel.insert_rows(self.model, index, [blank])
        self._inserting = index
        self._blank = not values
        self._current = index
        self._tell("move")
        return True

    def delete(self, index: int | None = None) -> bool:
        """Remove a row (the current one by default)."""
        index = self._current if index is None else index
        if not 0 <= index < self.model.count():
            return False
        try:
            if index == self._inserting:
                self.cancel_edit()
                return True
            self._delete(index)
        except (models.EditRefused, RecordError) as error:
            self._report(error)
            return False
        return True

    def _delete(self, index: int) -> None:
        self.model.remove(index)

    # -- reading helpers ------------------------------------------------------------------------------------------
    def values_of(self, key: str) -> list[Any]:
        return self.model.values(key)

    def find(self, **where: Any) -> int:
        """The index of the first row whose fields equal ``where``, or -1."""
        for index in range(self.model.count()):
            if all(self.model.value(index, key) == wanted for key, wanted in where.items()):
                return index
        return -1


# -- controls bound to a field ----------------------------------------------------------------------------------------------

TEXT_CONTROLS = frozenset({"Entry", "TEntry", "Spinbox", "TSpinbox", "Text", "TCombobox", "Combobox"})


class FieldLink:
    """One control showing and editing one field of a record set."""

    def __init__(self, widget: tk.Misc, source: RecordSet, field: str) -> None:
        self.widget = widget
        self.source = source
        self.field = field
        self._busy = False
        self._invalid = ""
        self._reported = False  # a missing column is reported once, not at every move
        if values.widget_class(widget) in values.TEXT_VARIABLE_KINDS and not values.has_own_value(widget):
            if not str(widget.cget("textvariable")):  # typing is only seen through a variable
                widget._tkrad_variable = tk.StringVar(widget)  # type: ignore[attr-defined]
                widget.configure(textvariable=widget._tkrad_variable)  # type: ignore[attr-defined]
        self._listbox = isinstance(widget, tk.Listbox)
        try:
            self._many = isinstance(values.read(widget), list | tuple)
        except (values.NoValue, tk.TclError):
            self._many = False
        self._text = (
            not self._listbox and not values.has_own_value(widget) and values.widget_class(widget) in TEXT_CONTROLS
        ) or bool(getattr(widget, "posts_on_exit", False))
        if self._listbox:
            widget.bind("<<ListboxSelect>>", lambda _e: self._edited(), add="+")
        else:
            values.watch(widget, self._edited)
        # A field of this library has the keyboard in the entry inside it, and that is what loses the focus.
        typing = getattr(widget, "entry", None) if self._text and values.has_own_value(widget) else None
        (typing if isinstance(typing, tk.Misc) else widget).bind("<FocusOut>", lambda _e: self._left(), add="+")
        self._own = False  # this link is changing the field: it must not rewrite the text being typed
        self._unsubscribe = source.subscribe(self._heard)
        widget.bind("<Destroy>", self._gone, add="+")
        self.show()

    def _heard(self, _event: str) -> None:
        if not self._own:
            self.show()

    def _gone(self, event: tk.Event) -> None:
        if event.widget is self.widget:
            self._unsubscribe()

    def show(self) -> None:
        """Put the field's value in the control, and switch it off when there is nothing to edit."""
        if not self.widget.winfo_exists():
            return
        source = self.source
        self._busy = True
        try:
            has_row = source.current >= 0
            value = source.field(self.field) if has_row else None
            if self._listbox:
                self._write_list(value)
            else:
                values.write(self.widget, self._for_control(value))
            values.set_enabled(self.widget, has_row and not source.readonly(self.field), "record")
        except (values.NoValue, tk.TclError):
            pass
        except KeyError as error:  # a query that has answered has no such column
            if not self._reported:
                self._reported = True
                source._report(RecordError(str(error.args[0])))
        finally:
            self._busy = False

    def _for_control(self, value: Any) -> Any:
        if self._many:
            return [part.strip() for part in str(value or "").split(",") if part.strip()]
        if value is None and self.field not in self.source.model.keys:
            return ""  # the query has not answered, so there is no column to ask about
        column = self.source.model.column(self.field)
        if value is None:
            return False if column.type == "bool" else ""
        if values.has_own_value(self.widget) or values.widget_class(self.widget) in {"Checkbutton", "TCheckbutton", "Scale", "TScale"}:
            return value
        return column.display(value) if column.type != "text" else str(value)

    def _write_list(self, value: Any) -> None:
        box = self.widget
        box.selection_clear(0, "end")
        for position, item in enumerate(box.get(0, "end")):
            if str(item) == ("" if value is None else str(value)):
                box.selection_set(position)
                box.see(position)
                break

    def _read(self) -> Any:
        if self._listbox:
            chosen = self.widget.curselection()
            return str(self.widget.get(chosen[0])) if chosen else None
        found = values.read(self.widget)
        if isinstance(found, list | tuple):  # a list of checked items is one comma separated field
            return ",".join(str(item) for item in found)
        return found

    def _edited(self) -> None:
        if self._busy or self.source.current < 0:
            return
        column = self.source.model.column(self.field)
        try:
            typed = self._convert(column, self._read())
        except ValueError as error:
            # What was typed is not a value of the column: nothing is written for this field, and the text
            # stays in the control until the person leaves it (then the message is shown).
            self.source._pending.pop(self.field, None)
            self.source.error = f"{column.heading}: {error}"
            self._invalid = self.source.error
            return
        self._invalid = ""
        self._own = True
        try:
            self.source.set_field(self.field, typed)
        except RecordError:
            return
        finally:
            self._own = False
        if not self._text and not self.source.inserting:
            self.source.post()

    @staticmethod
    def _convert(column: models.Column, raw: Any) -> Any:
        if isinstance(raw, str) and column.type != "text":
            return column.parse(raw)
        if column.type == "text" and isinstance(raw, datetime.timedelta):
            return format_duration(raw)
        if column.type == "text" and raw is not None and not isinstance(raw, str):
            return str(raw)
        return raw

    def _left(self) -> None:
        if self._invalid and self.widget.winfo_exists():
            message, self._invalid = self._invalid, ""
            self.source._report(RecordError(message))
            self.widget.after_idle(self._refocus)
            return
        if self._text and self.source.modified and not self.source.inserting:
            if not self.source.post():
                self.widget.after_idle(self._refocus)

    def _refocus(self) -> None:
        if self.widget.winfo_exists():
            self.widget.focus_set()


def bind_field(widget: tk.Misc, source: RecordSet, field: str) -> FieldLink:
    """Show ``field`` of ``source``'s current row in ``widget`` and write the widget's changes back."""
    if source.model.columns:
        source.model.column(field)  # a wrong column name is reported now, with the names there are
    link = FieldLink(widget, source, field)
    links = getattr(widget, "_tkrad_links", None)
    if links is None:
        links = []
        widget._tkrad_links = links  # type: ignore[attr-defined]
    links.append(link)
    return link


def attach(grid: Any, source: RecordSet) -> Callable[[], None]:
    """Show ``source.model`` in a DataGrid and keep the grid's selected row and the current row together.
    Returns the function that undoes it."""
    grid.model = source.model
    state = {"busy": False}

    def selected(rows: list[int]) -> None:
        if state["busy"] or not rows:
            return
        state["busy"] = True
        try:
            if not source.select(grid.view.source_index(rows[0])):
                shown = grid.view_index_of(source.current)
                if shown is not None:
                    grid.select(shown)
        finally:
            state["busy"] = False

    def follow(event: str) -> None:
        if state["busy"] or event not in {"move", "reload"} or source.current < 0 or not grid.winfo_exists():
            return
        shown = grid.view_index_of(source.current)
        if shown is not None and grid.selection != [shown]:
            state["busy"] = True
            try:
                grid.select(shown)
                grid.see(shown)
            finally:
                state["busy"] = False

    previous = grid.on_select

    def chained(rows: list[int]) -> None:
        selected(rows)
        if previous is not None:
            previous(rows)

    grid.on_select = chained
    unsubscribe = source.subscribe(follow)
    follow("move")

    def detach() -> None:
        unsubscribe()
        grid.on_select = previous

    return detach


__all__ = ["FieldLink", "RecordError", "RecordSet", "RowProxy", "attach", "bind_field"]
