"""Data-aware editors: each shows one column of a DataSource's current record and edits it. Standard library only.

    customers = DataSource(root, "shop.db", "customers", base_dir=here, active=True)
    DbText(root, customers, "name").pack()
    DbDate(root, customers, "since").pack()
    DbLookup(root, customers, "country_id", "countries").pack()
    DbForm(root, customers).pack(fill="x")        # or every column at once, with labels

An editor needs no other wiring. It follows the current record, and what the user changes is a pending edit that
``post()``, ``cancel()`` and moving treat like the edit of any bound control (see ``runtime.DataLink``, which each
editor keeps as ``link``). A field or a source that is read-only locks the editor. A value the database refuses
leaves the edit pending and marks the editor red until it is changed or dropped.

``DbForm`` chooses the editor of each column: a foreign key gives a ``DbLookup``, a date, datetime or time column a
``DbDate``, a boolean a ``DbCheck``, a number a ``DbNumber``, a BLOB a ``DbImage``, MEMO or CLOB a ``DbMemo`` and
anything else a ``DbText``.
"""

from __future__ import annotations

import datetime
import io
import math
import os
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Any

from . import fields as fields
from . import growingtext as growingtext
from . import look as look
from . import lookup as lookup
from . import model as models
from . import pickers as pickers
from . import press as press
from . import runtime as runtime
from . import toggles as toggles

MAX_PICTURE_BYTES = 10 * 1024 * 1024
TEMPORAL = ("date", "datetime", "time")
PICTURE_TYPES = (("Pictures", "*.png *.gif *.ppm *.pgm *.jpg *.jpeg *.webp"), ("All files", "*.*"))


def _text(value: Any) -> str:
    return runtime.DataLink._text(value)


class DbText(fields.LabeledEntry):
    """One line of text bound to a column. Other options are those of ``fields.LabeledEntry``."""

    def __init__(self, master: tk.Misc, source: runtime.DataSource, field: str, **options: Any) -> None:
        self._source, self._field = source, field
        super().__init__(master, **options)
        self.link = runtime.bind_field(self, source, field)

    def hold_value(self, value: Any) -> None:
        """Show the value of the record; the link calls this, a program does not need to."""
        text = _text(value)
        if self.variable.get() != text:
            self.variable.set(text)


class DbNumber(DbText):
    """A number bound to an integer, real or decimal column. The text is the stored number, never rounded or
    regrouped; text that is no number has the red outline once the field is left, and ``post()`` refuses it."""

    _wrong = False

    def __init__(self, master: tk.Misc, source: runtime.DataSource, field: str, justify: str = "right", **options: Any) -> None:
        super().__init__(master, source, field, justify=justify, **options)

    def _reads(self) -> bool:
        """Whether the text is empty or a number the column takes."""
        text = self.variable.get().strip()
        if not text:
            return True
        try:
            return math.isfinite(int(text) if self._source.column_kind(self._field) == "integer" else float(text))
        except (ValueError, OverflowError):
            return False

    def _is_invalid(self) -> bool:
        self._wrong = not self._entry_focus and not self._reads()
        return self._wrong or super()._is_invalid()

    def _text_changed(self) -> None:
        super()._text_changed()
        if self._wrong != (not self._entry_focus and not self._reads()):
            self.restyle()


class DbDate(pickers.DateField):
    """A date, a time or both, bound to a column; typed or picked from a calendar. The mode follows the column's
    declared type unless ``mode`` says otherwise. A stored value that is no date stays as it is and is shown with the
    red outline; typed text that is no date is refused by ``post()``."""

    def __init__(self, master: tk.Misc, source: runtime.DataSource, field: str, mode: str = "", **options: Any) -> None:
        self._source, self._field = source, field
        self._raw: str | None = None  # text that stands for no date
        self._stored_text: str | None = None  # the stored text shown because it is no ISO date
        self._moved = False  # another record may be shown: what was typed belongs to the one before
        kind = source.column_kind(field) if source.active else "date"
        super().__init__(master, mode=mode or (kind if kind in TEMPORAL else "date"), **options)
        self._stop = source.subscribe(self._record_changed)  # before the link, which then shows the record
        self.bind("<Destroy>", self._date_destroyed, add="+")
        self.link = runtime.bind_field(self, source, field)

    def _record_changed(self, event: str) -> None:
        if event != "edit":
            self._moved = True

    def _date_destroyed(self, event: tk.Event) -> None:
        if event.widget is self:
            self._stop()

    @property
    def value(self) -> Any:
        """The date, time or datetime; the text itself while it is none."""
        return self._raw if self._raw is not None else self._value

    @value.setter
    def value(self, value: Any) -> None:
        self._raw = None
        pickers.DateField.value.fset(self, value)  # type: ignore[attr-defined]

    def hold_value(self, value: Any) -> None:
        """Show the value of the record; the link calls this, a program does not need to."""
        moved, self._moved = self._moved, False
        if not moved and self._raw is not None and value == self._raw:
            return  # what is being typed
        stored = runtime.DataLink._stored(self.value)
        if not moved and self._raw is None and not self.error and stored == value:
            return  # the same moment: typed text such as 2030-1-2 is not rewritten under the cursor
        self._stored_text = None
        try:
            moment = value
            if isinstance(value, str) and value:
                parser = {"date": datetime.date, "datetime": datetime.datetime, "time": datetime.time}[self.mode]
                moment = parser.fromisoformat(value)
                if getattr(moment, "tzinfo", None) is not None:
                    raise ValueError("a time zone would be lost")
            self.value = moment
            self._show_text()
            self.error = ""
        except (ValueError, TypeError):
            self.value = None
            self._raw = self._stored_text = str(value)
            self._text.set(self._raw)
            self.error = f"{self._raw!r} is not a {self.mode} this field can show."
        self.restyle()

    def _keeps_text(self) -> bool:
        """Only a column that checks dates may be given unreadable text: any other would store it."""
        return self._source.active and self._source.column_kind(self._field) in TEMPORAL

    def _unreadable(self) -> str | None:
        text = self._text.get().strip()
        if not text:
            return None
        try:
            self._read()
        except ValueError:
            return text
        return None

    def _take(self, read: Any) -> Any:
        """Run one of the reading methods of the field, keeping ``value`` in step with the text."""
        had, self._raw = self._raw, None
        before = self._value
        result = read()
        if self._keeps_text():
            self._raw = self._unreadable()
        if self._raw != had and (self._raw is not None or self._value == before):
            self._changed()  # a change of the date alone was already told
        return result

    def _untouched(self) -> bool:
        """Whether this is stored text nobody changed. The calendar might read it as a date, such as
        7:30, but leaving the field must not rewrite it."""
        return self._raw is not None and self._raw == self._stored_text == self._text.get()

    def _commit(self, reformat: bool) -> bool:
        if self._untouched():
            return False
        if self.state != "normal":
            return True
        return bool(self._take(lambda: pickers.DateField._commit(self, reformat)))

    def _recheck(self) -> None:
        if self.state == "normal" and not self._untouched():
            self._take(lambda: pickers.DateField._recheck(self))

    def open_popup(self) -> None:
        """Open the calendar or the time panel."""
        super().open_popup()
        if self._raw is not None and not self._text.get().strip():
            self._raw = None  # the panel cleared the unreadable text
            self._changed()

    def _escape(self, event: tk.Event) -> str | None:
        if self.is_open or self._raw is None:
            return super()._escape(event)
        self._raw, self.error = None, ""
        self._show_text()
        source = self._source
        self.hold_value(source.field(self._field) if source.active else None)  # back to what is stored
        self._changed()
        return None


class DbCheck(toggles.Checkbox):
    """A check box bound to a boolean column. A column that may hold NULL shows NULL as the mixed mark; a click
    then chooses yes or no. ``text`` is the caption, by default the label of the field."""

    def __init__(self, master: tk.Misc, source: runtime.DataSource, field: str, text: str | None = None, **options: Any) -> None:
        nullable = source.active and source.column_nullable(field)
        self._invalid = False
        caption = source.field_label(field) if text is None else text
        super().__init__(master, caption, checked=None if nullable else False, tristate=nullable, **options)
        self.link = runtime.bind_field(self, source, field)

    def hold_value(self, value: Any) -> None:
        """Show the value of the record; the link calls this, a program does not need to."""
        self.value = None if value is None and self.tristate else runtime.DataLink._truth(value)

    @property
    def invalid(self) -> bool:
        """Whether the box has the red outline of a refused value."""
        return self._invalid

    @invalid.setter
    def invalid(self, wrong: bool) -> None:
        self._invalid = bool(wrong)
        self.invalidate()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        super().draw(width, height, palette)
        if self._invalid:
            self.create_rectangle(0, 0, width - 1, height - 1, outline=palette["danger"], width=self.px(2), tags="invalid")


class DbMemo(growingtext.GrowingText):
    """Several lines of text bound to a column. Other options are those of ``growingtext.GrowingText``."""

    def __init__(self, master: tk.Misc, source: runtime.DataSource, field: str, min_lines: int = 3, max_lines: int = 8, **options: Any) -> None:
        super().__init__(master, min_lines=min_lines, max_lines=max_lines, **options)
        self.link = runtime.bind_field(self, source, field)

    def hold_value(self, value: Any) -> None:
        """Show the value of the record; the link calls this, a program does not need to."""
        self.value = _text(value)


class DbImage(look.StateOption, look.Watchable, ttk.Frame):
    """A picture stored in a BLOB column, with buttons to load one from a file and to clear it. A column that holds
    the path of a file shows that picture; ``base_dir`` is where a relative path starts. A file that is no picture, or
    larger than 10 MB, is refused with a message under the picture."""

    STATES = ("normal", "readonly", "disabled")

    def __init__(self, master: tk.Misc, source: runtime.DataSource, field: str, max_width: int = 160, max_height: int = 160,
                 base_dir: str = "", state: str = "normal", **options: Any) -> None:
        self._check_state(state)
        super().__init__(master, **options)
        self._init_watch()
        self._init_state(state)
        self._value: Any = None
        self._invalid = False
        self.error = ""
        self.rim = tk.Frame(self, borderwidth=0, highlightthickness=1)
        self.rim.pack(anchor="w")
        self.box = lookup.ImageBox(self.rim, base_dir=base_dir, max_width=max_width, max_height=max_height)
        self.box.pack(padx=look.px(self, 4), pady=look.px(self, 4))
        bar = ttk.Frame(self)
        bar.pack(anchor="w", pady=(look.px(self, 8), 0))
        self.load_button = press.Button(bar, "Load\u2026", self.choose, size="sm")
        self.load_button.pack(side="left")
        self.clear_button = press.Button(bar, "Clear", self.clear, kind="ghost", size="sm")
        self.clear_button.pack(side="left", padx=(look.px(self, 8), 0))
        self.message = tk.Label(self, borderwidth=0, anchor="w", justify="left", wraplength=look.px(self, 260))
        look.follow(self, self._restyle)
        self._restyle()
        self._apply_enabled()
        self.link = runtime.bind_field(self, source, field)
        self._stop = source.subscribe(self._record_changed)
        self.bind("<Destroy>", self._image_destroyed, add="+")

    def _record_changed(self, event: str) -> None:
        if event != "edit":
            self._report("")  # the message was about a file offered to the record that was shown

    def _image_destroyed(self, event: tk.Event) -> None:
        if event.widget is self:
            self._stop()

    @property
    def value(self) -> Any:
        """The bytes of the picture file (or the path a text column holds), or None."""
        return self._value

    def hold_value(self, value: Any) -> None:
        """Show the value of the record; the link calls this, a program does not need to."""
        if type(value) is type(self._value) and value == self._value:
            return
        self._value = value
        runtime._show_picture(self.box, value)
        self._apply_enabled()

    def choose(self) -> None:
        """Ask for a file and load it, as the Load button does."""
        if self.state != "normal":
            return
        path = filedialog.askopenfilename(parent=self.winfo_toplevel(), title="Load picture", filetypes=PICTURE_TYPES)
        if path:
            self.load(path)

    def load(self, path: str | os.PathLike[str]) -> bool:
        """Take the picture in the file ``path`` as the new value; False (with ``error``) when it is none."""
        if self.state != "normal":
            return False
        try:
            data = self._read_picture(os.fspath(path))
        except (OSError, ValueError) as error:
            self._report(f"Not loaded: {error.strerror if isinstance(error, OSError) else error}")
            return False
        self._report("")
        self.hold_value(data)
        self._changed()
        return True

    def _read_picture(self, path: str) -> bytes:
        if not os.path.isfile(path):
            raise ValueError("there is no such file")
        with open(path, "rb") as file:
            data = file.read(MAX_PICTURE_BYTES + 1)
        if len(data) > MAX_PICTURE_BYTES:
            raise ValueError("the file is larger than 10 MB")
        kind = runtime._picture_kind(data)
        if kind is None:
            raise ValueError("the file is not a PNG, GIF, PPM, JPEG or WebP picture")
        suffix, pixels = kind
        if (pixels or 0) > runtime.MAX_PICTURE_PIXELS:
            raise ValueError("the picture has too many pixels")
        if suffix in (".jpg", ".webp"):
            self._check_with_pillow(data)
        else:
            try:
                tk.PhotoImage(master=self, data=data)
            except tk.TclError:
                raise ValueError("the picture is damaged") from None
        return data

    @staticmethod
    def _check_with_pillow(data: bytes) -> None:
        """Without Pillow a JPEG or WebP file is stored unchecked, and shows as needing Pillow."""
        try:
            from PIL import Image
        except ImportError:
            return
        try:
            with Image.open(io.BytesIO(data)) as picture:
                if picture.width * picture.height > runtime.MAX_PICTURE_PIXELS:
                    raise ValueError("the picture has too many pixels")
                picture.verify()
        except (OSError, SyntaxError, Image.DecompressionBombError):
            raise ValueError("the picture is damaged") from None

    def clear(self) -> None:
        """Take the picture away (NULL once posted)."""
        if self.state != "normal" or self._value is None:
            return
        self.hold_value(None)
        self._changed()

    def focus_set(self) -> None:
        """Put the keyboard on the Load button."""
        self.load_button.focus_set()

    focus = focus_set  # type: ignore[assignment]

    @property
    def invalid(self) -> bool:
        """Whether the picture has the red outline of a refused value."""
        return self._invalid

    @invalid.setter
    def invalid(self, wrong: bool) -> None:
        self._invalid = bool(wrong)
        self._restyle()

    def _report(self, message: str) -> None:
        self.error = message
        if message:
            self.message.configure(text=message)
            self.message.pack(anchor="w", pady=(look.px(self, 8), 0))
        else:
            self.message.pack_forget()
        self._restyle()

    def _restyle(self) -> None:
        palette = look.colours(self)
        wrong = self._invalid or bool(self.error)
        edge = palette["danger" if wrong else "border"]
        self.rim.configure(background=palette["surface"], highlightbackground=edge, highlightcolor=edge,
                           highlightthickness=look.px(self, 2 if wrong else 1))
        self.message.configure(background=palette["window"], foreground=palette["danger"], font=look.font(self))

    def configure(self, cnf: Any = None, **options: Any) -> Any:  # type: ignore[override]
        if isinstance(cnf, str):
            return super().configure(cnf)
        options = {**(cnf or {}), **options}
        if "state" in options:
            state = self._check_state(options.pop("state"))
            self._init_state(state)
            self._apply_enabled()
            if not options:
                return None
        return super().configure(**options)

    config = configure  # type: ignore[assignment]

    def _apply_enabled(self) -> None:
        usable = self.state == "normal"
        self.load_button.configure(state="normal" if usable else "disabled")
        self.clear_button.configure(state="normal" if usable and self._value is not None else "disabled")


class DbLookup(lookup.LookupCombo):
    """Chooses from a list: the column stores the key, the field shows the text. ``rows_from`` is the list, as a
    DataSource or the name of a table in the same database. ``key`` defaults to that table's key and ``text`` to its
    first text column. The list is read again when its source changes, and with the record's ``refresh()``."""

    def __init__(self, master: tk.Misc, source: runtime.DataSource, field: str, rows_from: runtime.DataSource | str,
                 key: str = "", text: str = "", **options: Any) -> None:
        self._owned = isinstance(rows_from, str)
        if isinstance(rows_from, str):
            rows = runtime.DataSource(database=source.database, table=rows_from, base_dir=source.base_dir, readonly=True)
            rows.open()
        elif isinstance(rows_from, runtime.DataSource):
            rows = rows_from
            rows.open()
        else:
            raise TypeError(f"rows_from must be a DataSource or a table name, not {rows_from!r}")
        self.rows_from = rows
        key = key or rows.key_column or rows.columns[0]
        others = [name for name in rows.columns if name != key]
        text = text or next((name for name in others if rows.column_kind(name) == "text"), others[0] if others else key)
        for name in (key, text):
            if name not in rows.columns:
                raise ValueError(f"the list has no column {name!r}; columns are {', '.join(rows.columns)}")
        self._table = models.TableModel(rows.columns, self._list_rows())
        super().__init__(master, self._table, key=key, text=text, **options)
        self._listening = [rows.subscribe(self._list_changed), source.subscribe(lambda event: self._record_changed(source, event))]
        self.bind("<Destroy>", self._lookup_destroyed, add="+")
        self.link = runtime.bind_field(self, source, field)

    def _list_rows(self) -> list[dict[str, Any]]:
        rows = self.rows_from.rows
        if self.rows_from.inserting:
            rows = rows[:-1]  # not yet stored, so nothing can refer to it
        return [dict(zip(self.rows_from.columns, row)) for row in rows]

    def _list_changed(self, event: str) -> None:
        if event in ("open", "refresh", "insert", "update", "delete"):
            self._table.reset(self._list_rows())

    def _record_changed(self, source: runtime.DataSource, event: str) -> None:
        same = source.database == self.rows_from.database and source.table == self.rows_from.table
        if self._owned and (event == "refresh" or (same and event in ("insert", "update", "delete") and not source.inserting)):
            self.rows_from.refresh()

    def _lookup_destroyed(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        for stop in self._listening:
            stop()
        if self._owned:
            self.rows_from.close()


def editor_for(master: tk.Misc, source: runtime.DataSource, name: str) -> tk.Widget:
    """The editor that suits the column ``name`` of an open ``source``."""
    refers = source.references(name)
    if refers is not None:
        try:
            return DbLookup(master, source, name, refers[0], key=refers[1])
        except (runtime.DataSourceError, ValueError):
            pass  # the list it refers to cannot be shown: edit the stored key itself
    kind, declared = source.column_kind(name), source.column_type(name).upper()
    if kind in TEMPORAL:
        return DbDate(master, source, name)
    if kind == "boolean":
        return DbCheck(master, source, name, text="")
    if "BLOB" in declared:
        return DbImage(master, source, name)
    if "MEMO" in declared or "CLOB" in declared:
        return DbMemo(master, source, name)
    if kind in ("integer", "real", "numeric"):
        # the database numbers an integer key itself
        state = "readonly" if name == source.key_column and kind == "integer" else "normal"
        return DbNumber(master, source, name, state=state)
    return DbText(master, source, name)


class DbForm(ttk.Frame):
    """A label and an editor for each column of an open DataSource, or for those named in ``columns``, in that
    order. Without ``columns``, a column whose field definition says it is not visible is left out. ``editors`` maps
    each column name to its editor."""

    def __init__(self, master: tk.Misc, source: runtime.DataSource, columns: list[str] | tuple[str, ...] | None = None,
                 **options: Any) -> None:
        if not source.active:
            raise ValueError("source must be open: the editors depend on its columns")
        names = [name for name in source.columns if source.field_visible(name)] if columns is None else list(columns)
        unknown = [name for name in names if name not in source.columns]
        if unknown or len(set(names)) != len(names):
            raise ValueError(f"columns must be different columns of the source, not {columns!r}")
        if isinstance(master, ttk.Frame) and str(master.cget("style")) == "Surface.TFrame":  # in a card
            options.setdefault("style", "Surface.TFrame")
        super().__init__(master, **options)
        text = "Surface.TLabel" if str(self.cget("style")) == "Surface.TFrame" else "TLabel"
        self.editors: dict[str, tk.Widget] = {}
        self.columnconfigure(1, weight=1)
        gap, rows = look.px(self, 8), look.px(self, 4)
        for row, name in enumerate(names):
            label = ttk.Label(self, text=source.field_label(name), style=text)
            label.grid(row=row, column=0, sticky="nw", padx=(0, gap * 2), pady=(rows + gap, rows))
            editor = editor_for(self, source, name)
            editor.grid(row=row, column=1, sticky="w" if isinstance(editor, (DbCheck, DbImage)) else "ew", pady=rows)
            label.bind("<Button-1>", lambda _event, editor=editor: editor.focus_set())
            self.editors[name] = editor


__all__ = ["DbCheck", "DbDate", "DbForm", "DbImage", "DbLookup", "DbMemo", "DbNumber", "DbText", "editor_for"]
