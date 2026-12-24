"""HexEditor: bytes as offsets, hex columns and a text column. Standard library only.

    editor = HexEditor(parent, open("firmware.bin", "rb"))     # or bytes, or a bytearray
    editor.goto(0x1F0)
    editor.find(b"\\x7fELF")                                    # or find("text", backwards=True)
    editor.bind("<<Changed>>", lambda _event: title(editor.modified))
    with open("patched.bin", "wb") as out:
        editor.save(out)
        editor.mark_saved()

Only the rows in view are read and drawn, so the size of the data does not matter for scrolling. A file is read
in blocks when they are needed and is never written to: edits are kept beside the source, and ``save`` writes the
result to another file. A file must stay open and unchanged while it is shown. A bytearray is copied.

Arrows, Home, End (the row), Ctrl+Home, Ctrl+End (the data), Page Up and Page Down move the caret, and Shift with
them selects; in insert mode, where the caret is a line between two bytes, what is chosen this way ends at that
line. Tab and Shift+Tab switch between the hex and the text side; Ctrl+Tab and Ctrl+Shift+Tab leave the
control. Hex digits (two to a byte) or printable ASCII characters overwrite. Insert switches to insert mode, where
typing adds bytes and Delete and Backspace remove them; when overwriting, Backspace moves left and Delete does
nothing. Ctrl+Z undoes, Ctrl+Y or Ctrl+Shift+Z redoes, Ctrl+A selects all, Ctrl+C copies in the form of the side
with the caret, Escape drops the selection.

``<<CaretMoved>>`` is sent when the caret, the selection or the side changes and ``<<Changed>>`` when the bytes do.
``on_change`` gets the editor, not the bytes: ``value`` copies all of them, which is slow for large data.
``read_only`` refuses the user's edits; the methods of the program still work.
"""

from __future__ import annotations

import io
import os
import tkinter as tk
from bisect import bisect_right
from collections import OrderedDict
from collections.abc import Callable, Iterator
from tkinter import ttk
from typing import Any, BinaryIO

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import look as look
from . import paint as paint
from . import undo as undo_api

BLOCK = 64 * 1024  # what is read of a file at a time
BLOCKS = 32  # how many blocks are kept
CHUNK = 1024 * 1024  # what is searched or saved at a time
MAX_COPY = 4 * 1024 * 1024  # bytes; their text on the clipboard is up to three times as long
MAX_ROW = 64
GROUP = 8
UNDO_STEPS = 1000
DAY_MS = 24 * 3600 * 1000  # the two digits of a byte are one step however long the user takes
HEX_DIGITS = "0123456789abcdefABCDEF"
PRINTABLE = "".join(chr(code) if 32 <= code < 127 else "." for code in range(256))
COPIED = "".join(chr(code) if 32 <= code < 127 or code in (9, 10, 13) else "." for code in range(256))
SHIFT, LOCK, CONTROL = 0x1, 0x2, 0x4

Source = bytes | bytearray | memoryview | BinaryIO
Piece = tuple[int, int, int]  # (0 the source or 1 the added bytes, where it starts there, how long)


class _Store:
    """The bytes as pieces of the source and of what was added, so an edit never copies the data."""

    def __init__(self, data: Any) -> None:
        self.file: Any = None
        self.blocks: OrderedDict[int, bytes] = OrderedDict()
        self.added = bytearray()
        if isinstance(data, (bytes, bytearray, memoryview)):
            self.source = bytes(data)
            size = len(self.source)
        elif hasattr(data, "read") and hasattr(data, "seek") and not isinstance(data, io.TextIOBase):
            if getattr(data, "closed", False) or (hasattr(data, "seekable") and not data.seekable()):
                raise ValueError(f"data must be an open file that can seek, not {data!r}")
            self.file, self.source = data, b""
            size = data.seek(0, os.SEEK_END)
        else:
            raise TypeError(f"data must be bytes, a bytearray or a binary file, not {type(data).__name__}")
        self.size = size  # of the source
        self.pieces: list[Piece] = [(0, 0, size)] if size else []
        self._index()
        self.saved: tuple[list[tuple[int, int]], list[tuple[int, int]]] = ([(0, size)] if size else [], [])

    def _index(self) -> None:
        self.starts: list[int] = []
        total = 0
        for piece in self.pieces:
            self.starts.append(total)
            total += piece[2]
        self.length = total

    def _from_file(self, start: int, count: int) -> bytes:
        self.file.seek(start)
        parts: list[bytes] = []
        left = count
        while left:
            part = self.file.read(left)
            if not part:
                raise OSError(f"the file ends before byte {start + count}: it has changed since it was opened")
            parts.append(bytes(part))
            left -= len(part)
        return b"".join(parts)

    def _original(self, start: int, count: int) -> bytes:
        if self.file is None:
            return self.source[start : start + count]
        if count >= BLOCK:
            return self._from_file(start, count)
        parts = []
        end = start + count
        for number in range(start // BLOCK, (end - 1) // BLOCK + 1):
            block = self.blocks.get(number)
            if block is None:
                block = self._from_file(number * BLOCK, min(BLOCK, self.size - number * BLOCK))
                self.blocks[number] = block
                while len(self.blocks) > BLOCKS:
                    self.blocks.popitem(last=False)
            self.blocks.move_to_end(number)
            parts.append(block[max(0, start - number * BLOCK) : end - number * BLOCK])
        return b"".join(parts)

    def parts(self, offset: int, count: int) -> Iterator[tuple[int, int, int]]:
        """The pieces that hold ``count`` bytes from ``offset``."""
        end = min(offset + count, self.length)
        index = max(0, bisect_right(self.starts, offset) - 1)
        while offset < end:
            source, start, length = self.pieces[index]
            skip = offset - self.starts[index]
            take = min(length - skip, end - offset)
            yield source, start + skip, take
            offset += take
            index += 1

    def read(self, offset: int, count: int) -> bytes:
        return b"".join(self._original(start, take) if source == 0 else bytes(self.added[start : start + take])
                        for source, start, take in self.parts(offset, count))

    def add(self, data: bytes) -> list[Piece]:
        if not data:
            return []
        start = len(self.added)
        self.added += data
        return [(1, start, len(data))]

    def splice(self, offset: int, remove: int, new: list[Piece]) -> list[Piece]:
        """Put ``new`` where ``remove`` bytes were at ``offset``; returns the pieces that were there."""
        removed = list(self.parts(offset, remove))
        joined: list[Piece] = []
        for piece in [*self.parts(0, offset), *new, *self.parts(offset + remove, self.length)]:
            if joined and joined[-1][0] == piece[0] and joined[-1][1] + joined[-1][2] == piece[1]:
                joined[-1] = (piece[0], joined[-1][1], joined[-1][2] + piece[2])
            else:
                joined.append(piece)
        self.pieces = joined
        self._index()
        return removed

    def mark_saved(self) -> None:
        found: tuple[list[tuple[int, int]], list[tuple[int, int]]] = ([], [])
        for source, start, length in sorted(self.pieces):
            spans = found[source]
            if spans and start <= spans[-1][1]:
                spans[-1] = (spans[-1][0], max(spans[-1][1], start + length))
            else:
                spans.append((start, start + length))
        self.saved = found

    def changed(self, offset: int, count: int) -> list[bool]:
        """For each byte from ``offset``, whether it was not there when the data was opened or last saved."""
        flags: list[bool] = []
        for source, start, take in self.parts(offset, count):
            spans = self.saved[source]
            index = max(0, bisect_right(spans, (start, float("inf"))) - 1)
            for position in range(start, start + take):
                while index + 1 < len(spans) and spans[index + 1][0] <= position:
                    index += 1
                flags.append(not (spans and spans[index][0] <= position < spans[index][1]))
        return flags


class _View(ctl.Control):
    """The canvas of a ``HexEditor``; the editor draws on it."""

    def __init__(self, owner: HexEditor, state: str) -> None:
        self.owner = owner
        super().__init__(owner, state=state)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self.owner._paint(width, height, palette)


class HexEditor(look.StateOption, look.Watchable, tk.Frame):
    """A viewer and editor of bytes. See the module text."""

    def __init__(self, master: tk.Misc, data: Source = b"", bytes_per_row: int = 16, rows: int = 16, read_only: bool = False,
                 insert: bool = False, state: str = "normal", on_change: Callable[[HexEditor], Any] | None = None,
                 **options: Any) -> None:
        self._check_state(state)
        self._bytes_per_row = ctl.whole(bytes_per_row, "bytes_per_row", 1, MAX_ROW)
        self.rows = ctl.whole(rows, "rows", 1)
        store = _Store(data)
        super().__init__(master, **options)
        self._init_state(state)
        self._init_watch()
        self.on_change = on_change
        self.read_only = bool(read_only)
        self._insert = bool(insert)
        self._override: dict[str, str] | None = None
        self._focused = False
        self._last_find: str | None = None
        self._drag: int | None = None
        self._pointer = (0, 0)
        self._scroll_job: str | None = None
        self._failed = ""
        self._cw, self._row_h, self._pad, self._digits = 8.0, 16, 6, 8
        self._font: Any = None

        self.backing = fieldbox.Edge(self)
        self.view = _View(self, state)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.yview)
        self.hbar = ttk.Scrollbar(self, orient="horizontal", command=self.xview)
        inset = look.px(self, look.Backing.INSET)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.view.grid(row=0, column=0, sticky="nsew", padx=(inset, 0), pady=(inset, 0))
        self.vbar.grid(row=0, column=1, sticky="ns", padx=(0, inset), pady=(inset, 0))
        self.hbar.grid(row=1, column=0, sticky="ew", padx=(inset, 0), pady=(0, inset))
        self.grid_rowconfigure(1, minsize=inset)
        self.grid_columnconfigure(1, minsize=inset)
        self._show_vbar = look.hide_when_not_needed(self.vbar)
        self._show_hbar = look.hide_when_not_needed(self.hbar)
        self.vbar.grid_remove()
        self.hbar.grid_remove()

        for sequence, handler in (("<KeyPress>", self._key), ("<ButtonPress-1>", self._press), ("<B1-Motion>", self._motion),
                                  ("<ButtonRelease-1>", self._release), ("<MouseWheel>", self._wheel), ("<Button-4>", self._wheel),
                                  ("<Button-5>", self._wheel), ("<FocusIn>", lambda _event: self._focus_changed(True)),
                                  ("<FocusOut>", lambda _event: self._focus_changed(False))):
            self.view.listen(sequence, handler)
        look.follow(self, self._restyle)
        self._start(store)
        self._restyle()

    def _start(self, store: _Store) -> None:
        self._store = store
        self._undo = undo_api.UndoManager(self, limit=UNDO_STEPS, merge_ms=DAY_MS, bind_keys=False)
        self._caret, self._side, self._anchor = 0, "hex", None
        # Set between the two digits of a byte: what the first one replaced and where its redo puts the caret. Both
        # are None when the second digit is a step of its own.
        self._pending: tuple[tuple[list[Piece], int, int] | None, list[int] | None] | None = None
        self._between = False  # the selection was made with keys that move the caret
        self._top, self._left = 0, 0
        self._serial = self._saved_serial = self._next_serial = 0
        self._told: tuple[Any, ...] = (0, None, "hex")

    # -- the data ------------------------------------------------------------------------------------

    def set_data(self, data: Source) -> None:
        """Show other data: the caret goes to the start and the undo history is empty."""
        side = self._side
        self._start(_Store(data))
        self._side = side
        self._told = (-1, None, side)
        self._failed = ""
        self._measure()
        self._data_changed()

    @property
    def value(self) -> bytes:
        """All the bytes, as one new object."""
        return self._store.read(0, self.length)

    @value.setter
    def value(self, data: Source) -> None:
        self.set_data(data)

    @property
    def length(self) -> int:
        return self._store.length

    def read(self, offset: int, count: int) -> bytes:
        """Up to ``count`` bytes from ``offset``."""
        ctl.whole(offset, "offset", 0, self.length)
        ctl.whole(count, "count", 0)
        return self._store.read(offset, count)

    def is_changed(self, offset: int) -> bool:
        ctl.whole(offset, "offset", 0, self.length - 1)
        return self._store.changed(offset, 1)[0]

    @property
    def modified(self) -> bool:
        return self._serial != self._saved_serial

    def mark_saved(self) -> None:
        """What is shown now is what is saved: nothing is marked as changed."""
        self._store.mark_saved()
        self._saved_serial = self._serial
        if self._pending is not None:
            self._pending = None, None  # the second digit still belongs to the byte, but not to the saved step
        self.view.invalidate()

    def save(self, target: BinaryIO) -> None:
        """Write all the bytes to ``target``, a binary file other than the one being shown. Opening the shown file for
        writing empties it, so save beside it and rename."""
        if self._store.file is not None:
            same = target is self._store.file
            try:
                same = same or os.path.samestat(os.fstat(target.fileno()), os.fstat(self._store.file.fileno()))
            except (AttributeError, OSError):
                pass  # one of them is not a file of the system
            if same:
                raise ValueError("target must not be the same file as the one being shown")
        for start in range(0, self.length, CHUNK):
            data = self._store.read(start, CHUNK)
            sent = 0
            while sent < len(data):
                rest = memoryview(data)[sent:] if sent else data
                count = target.write(rest)
                if count is None and not isinstance(target, io.RawIOBase):
                    count = len(rest)  # a writer of the program's own that reports no count
                if not count:  # an unbuffered file may take a part, or nothing, without an error
                    raise OSError(f"could not write all the bytes: {start + sent} of {self.length} were written")
                sent += count

    # -- edits by the program ------------------------------------------------------------------------

    def write_bytes(self, offset: int, data: bytes) -> None:
        """Overwrite from ``offset``; the data does not grow."""
        data = self._bytes(data)
        ctl.whole(offset, "offset", 0, self.length - len(data))
        if data:
            self._edit(offset, len(data), data, self._caret, "Write")

    def insert_bytes(self, offset: int, data: bytes) -> None:
        data = self._bytes(data)
        ctl.whole(offset, "offset", 0, self.length)
        if data:
            caret = self._caret + len(data) if self._caret >= offset and self.length else self._caret
            self._edit(offset, 0, data, caret, "Insert")

    def delete_bytes(self, offset: int, count: int) -> None:
        ctl.whole(offset, "offset", 0, self.length)
        ctl.whole(count, "count", 0, self.length - offset)
        if count:
            caret = self._caret if self._caret < offset else max(offset, self._caret - count)
            self._edit(offset, count, b"", caret, "Delete")

    @staticmethod
    def _bytes(data: Any) -> bytes:
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError(f"data must be bytes, not {type(data).__name__}")
        return bytes(data)

    def _edit(self, offset: int, remove: int, data: bytes, caret: int, name: str, key: Any = None,
              first: tuple[list[Piece], int, int] | None = None, half: bool = False) -> None:
        """Replace ``remove`` bytes and record it. ``first`` is what the first digit of a byte replaced, so that
        redoing the joined step starts from the data before both digits. ``half`` says that this is a first digit."""
        new = self._store.add(data)
        removed = self._store.splice(offset, remove, new)
        old, old_length, before = first or (removed, remove, self._serial)
        old_caret = self._caret
        self._next_serial += 1
        after = self._next_serial
        end = [caret]  # where redo puts the caret; a second digit that changes no byte still moves it

        def undo() -> None:
            self._store.splice(offset, len(data), old)
            self._serial, self._caret = before, old_caret

        def redo() -> None:
            self._store.splice(offset, old_length, new)
            self._serial, self._caret = after, end[0]

        self._undo.record(name, undo, redo, merge_key=key)
        self._serial, self._caret, self._anchor = after, caret, None
        # set before the handlers run: what they do, such as set_data or goto, ends the half typed byte
        self._pending = ((old, old_length, before), end) if half else None
        self._data_changed()

    @property
    def can_undo(self) -> bool:
        return self._undo.can_undo

    @property
    def can_redo(self) -> bool:
        return self._undo.can_redo

    def undo(self) -> bool:
        return self._history(self._undo.undo)

    def redo(self) -> bool:
        return self._history(self._undo.redo)

    def _history(self, step: Callable[[], bool]) -> bool:
        self._pending = None
        if not step():
            return False
        self._anchor = None
        self._data_changed()
        return True

    def _data_changed(self) -> None:
        self._caret = min(self._caret, self._limit)
        self._see()
        self.view.invalidate()
        self.event_generate("<<Changed>>")
        self._changed()
        self._tell()

    def _changed(self) -> None:
        if self._silent:
            return
        for callback in list(self._watchers):
            callback()
        if self.on_change is not None:
            self.on_change(self)

    # -- caret and selection -------------------------------------------------------------------------

    @property
    def _limit(self) -> int:
        """The last place the caret can be: the one after the data only when bytes can be inserted."""
        return self.length if self._insert else max(0, self.length - 1)

    @property
    def caret(self) -> int:
        return self._caret

    @property
    def side(self) -> str:
        """``hex`` or ``text``: the side the caret is on."""
        return self._side

    @side.setter
    def side(self, side: str) -> None:
        if side not in ("hex", "text"):
            raise ValueError(f"side must be hex or text, not {side!r}")
        self._side, self._pending = side, None
        self._see()
        self._tell()

    @property
    def insert_mode(self) -> bool:
        return self._insert

    @insert_mode.setter
    def insert_mode(self, on: bool) -> None:
        self._insert, self._pending = bool(on), None
        self._caret = min(self._caret, self._limit)
        self.view.invalidate()
        self._tell()

    @property
    def bytes_per_row(self) -> int:
        return self._bytes_per_row

    @bytes_per_row.setter
    def bytes_per_row(self, count: int) -> None:
        self._bytes_per_row = ctl.whole(count, "bytes_per_row", 1, MAX_ROW)
        self._measure()
        self._see()

    @property
    def selection(self) -> tuple[int, int] | None:
        """The chosen bytes as (first, end), ``end`` not included; None without a selection."""
        if self._anchor is None:
            return None
        start, end = sorted((self._anchor, self._caret))
        if not (self._between and self._insert):  # otherwise the byte after the caret line is not passed
            end = min(end + 1, self.length)
        return (start, end) if start < end else None

    def selected_bytes(self) -> bytes:
        chosen = self.selection
        return self._store.read(chosen[0], chosen[1] - chosen[0]) if chosen else b""

    def select(self, start: int, end: int) -> None:
        """Choose the bytes from ``start`` up to ``end``; the caret goes to the last of them."""
        ctl.whole(start, "start", 0, self.length)
        ctl.whole(end, "end", start, self.length)
        self._pending = None
        self._anchor, self._between = start if end > start else None, False
        self._caret = end - 1 if end > start else min(start, self._limit)
        self._see()
        self._tell()

    def clear_selection(self) -> None:
        self._anchor = None
        self._tell()
        self.view.invalidate()

    def goto(self, offset: int) -> None:
        """Put the caret on ``offset`` and show it."""
        self._move(ctl.whole(offset, "offset", 0, self._limit))

    def _move(self, offset: int, extend: bool = False, keys: bool = False) -> None:
        offset = max(0, min(offset, self._limit))
        if not extend:
            self._anchor = None
        elif self._anchor is None:
            self._anchor, self._between = self._caret, keys
        elif not keys:
            self._between = False  # the mouse chooses the bytes it is on
        self._caret, self._pending = offset, None
        self._see()
        self._tell()

    def _tell(self) -> None:
        """Send ``<<CaretMoved>>`` when the caret, the selection or the side is not what was last told."""
        if not look.alive(self):  # a handler of <<Changed>> or on_change may have destroyed the editor
            return
        now = (self._caret, self.selection, self._side)
        self.view.invalidate()
        if now != self._told:
            self._told = now
            self.event_generate("<<CaretMoved>>")

    # -- find and copy -------------------------------------------------------------------------------

    def find(self, what: bytes | str, backwards: bool = False, wrap: bool = True) -> int | None:
        """Choose the next place where ``what`` (text is taken as UTF-8) is, from the caret or past the selection,
        and return its offset; None when there is none, and then nothing moves."""
        if not isinstance(what, (str, bytes, bytearray)):
            raise TypeError(f"find needs bytes or text, not {type(what).__name__}")
        needle = what.encode("utf-8") if isinstance(what, str) else bytes(what)
        if not needle:
            raise ValueError("find needs at least one byte, not an empty value")
        chosen = self.selection
        size, width = self.length, len(needle)
        if backwards:
            start = chosen[0] if chosen else self._caret
            found = self._search(needle, 0, min(size, start + width - 1), True)
            if found is None and wrap:
                found = self._search(needle, start, size, True)
        else:
            start = chosen[0] + 1 if chosen else self._caret
            found = self._search(needle, start, size, False)
            if found is None and wrap:
                found = self._search(needle, 0, min(size, start + width - 1), False)
        if found is not None:
            self.select(found, found + width)
        return found

    def _search(self, needle: bytes, low: int, high: int, backwards: bool) -> int | None:
        """The first (or last) place of ``needle`` that lies wholly between ``low`` and ``high``."""
        overlap = len(needle) - 1
        while high - low > overlap:
            if backwards:
                begin = max(low, high - CHUNK - overlap)
                at = self._store.read(begin, high - begin).rfind(needle)
                if at >= 0:
                    return begin + at
                high = begin + overlap
            else:
                at = self._store.read(low, min(CHUNK + overlap, high - low)).find(needle)
                if at >= 0:
                    return low + at
                low += CHUNK
        return None

    def copy(self, as_text: bool | None = None) -> bool:
        """Put the selection (or the byte at the caret) on the clipboard, as hex or as text. ``as_text`` None takes the
        side of the caret. Text keeps printable ASCII, tabs and line ends; other bytes become dots."""
        start, end = self.selection or (self._caret, min(self._caret + 1, self.length))
        if end <= start:
            return False
        if end - start > MAX_COPY:
            raise ValueError(f"cannot copy {end - start} bytes: the most is {MAX_COPY}")
        data = self._store.read(start, end - start)
        if as_text if as_text is not None else self._side == "text":
            text = data.decode("latin-1").translate(dict(enumerate(COPIED)))
        else:
            text = data.hex(" ").upper()
        self.clipboard_clear()
        self.clipboard_append(text)
        return True

    # -- the keyboard --------------------------------------------------------------------------------

    def _key(self, event: tk.Event) -> str | None:
        key, state = event.keysym, event.state if isinstance(event.state, int) else 0
        if key.startswith("KP_") and not event.char:
            key = key[3:]
        control, shift = bool(state & CONTROL), bool(state & SHIFT)
        if key in ("Tab", "ISO_Left_Tab"):
            if not control:
                if self.enabled:
                    self.side = "text" if self._side == "hex" else "hex"
                    return "break"
                return None
            back = shift or key == "ISO_Left_Tab"
            other = self.view.tk_focusPrev() if back else self.view.tk_focusNext()
            if other is not None:
                other.focus_set()
            return "break"
        if not self.enabled:
            return None
        row, end = self._bytes_per_row, self._limit
        caret, page = self._caret, self._full_rows() * row
        moves = {
            "Left": caret - 1, "Right": caret + 1,
            "Up": caret - row if caret >= row else caret,
            "Down": caret + row if caret + row <= end else (end if caret // row < end // row else caret),
            "Home": 0 if control else caret - caret % row,
            "End": end if control else caret - caret % row + row - 1,
            "Prior": caret - page if caret >= page else caret % row,
            "Next": caret + page,
        }
        if key in moves:
            self._move(moves[key], shift, keys=True)
            return "break"
        if control:
            return self._shortcut(key, state)
        if key == "Escape" and self._anchor is not None:
            self.clear_selection()
        elif state & (0x20000 if self.tk.call("tk", "windowingsystem") == "win32" else 0x20008):
            return None  # Alt (Command on macOS) with a key belongs to the menu
        elif key == "Insert" and not shift:
            if not self.read_only:
                self.insert_mode = not self._insert
        elif key in ("Delete", "BackSpace"):
            self._erase(key == "BackSpace")
        elif len(event.char) == 1 and " " <= event.char <= "~":
            self._type(event.char)
        else:
            return None
        return "break"

    def _shortcut(self, key: str, state: int) -> str | None:
        letter = key.lower()
        if letter == "a":
            self.select(0, self.length)
        elif letter == "c":
            try:
                self.copy()
            except ValueError:
                self.bell()
        elif letter in ("z", "y"):
            if not self.read_only:
                redo = letter == "y" or bool(state & SHIFT) or (key == "Z" and not state & LOCK)
                self.redo() if redo else self.undo()
        else:
            return None
        return "break"

    def _type(self, char: str) -> None:
        if self.read_only or (self._side == "hex" and char not in HEX_DIGITS):
            self.bell()
            return
        chosen = self.selection
        if chosen:  # typing starts where the selection does; inserting replaces it
            self._anchor, self._caret, self._pending = None, chosen[0], None
        at = self._caret
        replaced = chosen[1] - chosen[0] if chosen and self._insert else 0
        if not self._insert and at >= self.length:
            self.bell()
            return
        if self._side == "text":
            if self._insert:
                self._edit(at, replaced, bytes([ord(char)]), at + 1, "Typing")
            else:
                self._overwrite(at, ord(char), min(at + 1, self._limit), None)
        elif self._pending is None:
            digit = int(char, 16)
            key = ("byte", self._next_serial + 1)
            if self._insert:
                self._edit(at, replaced, bytes([digit << 4]), at, "Typing", key, half=True)
            else:
                old = self._store.read(at, 1)[0]
                if not self._overwrite(at, digit << 4 | old & 0x0F, at, key, half=True):
                    self._pending = None, None  # nothing was recorded: the second digit stands by itself
        else:
            first, end = self._pending
            value = self._store.read(at, 1)[0] & 0xF0 | int(char, 16)
            after = min(at + 1, self._limit)
            if value != self._store.read(at, 1)[0]:
                key = ("byte", self._next_serial) if first else None
                self._edit(at, 1, bytes([value]), after, "Typing", key, first)
            else:
                self._caret, self._pending = after, None
                if end:
                    end[0] = after
        if not look.alive(self):  # a handler of the change may destroy the editor
            return
        self._see()
        self._tell()

    def _overwrite(self, at: int, value: int, caret: int, key: Any, half: bool = False) -> bool:
        """Set one byte; a byte that already has the value is left as it is."""
        if self._store.read(at, 1)[0] == value:
            self._caret = caret
            return False
        self._edit(at, 1, bytes([value]), caret, "Typing", key, half=half)
        return True

    def _erase(self, back: bool) -> None:
        if self.read_only:
            self.bell()
            return
        if not self._insert:
            if back:
                self._move(self._caret - 1)
            return
        chosen = self.selection
        if chosen:
            self._edit(chosen[0], chosen[1] - chosen[0], b"", chosen[0], "Delete")
            return
        at = self._caret - 1 if back else self._caret
        if 0 <= at < self.length:
            self._edit(at, 1, b"", at, "Delete")

    # -- the mouse -----------------------------------------------------------------------------------

    def _hit(self, x: int, y: int, side: str | None = None) -> tuple[int, str]:
        row_length = self._bytes_per_row
        x_pixel = x + self._left
        side = side or ("text" if x_pixel >= self._text_x() - self._cw else "hex")
        if side == "text":
            column = int((x_pixel - self._text_x()) // self._cw)
        else:
            column = min(range(row_length), key=lambda i: abs(x_pixel - (self._hex_x() + (self._column(i) + 1) * self._cw)))
        row = self._top + (y - self._pad) // self._row_h
        offset = max(0, row) * row_length + max(0, min(column, row_length - 1))
        return min(offset, self._limit), side

    def _press(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        offset, side = self._hit(event.x, event.y)
        self._side = side
        self._move(offset, bool(isinstance(event.state, int) and event.state & SHIFT))
        self._drag = offset

    def _motion(self, event: tk.Event) -> None:
        if self._drag is None or not self.enabled:
            return
        self._pointer = (event.x, event.y)
        self._drag_to()
        if not 0 <= event.y < self.view.winfo_height() and self._scroll_job is None:
            self._scroll_job = look.later(self, self._autoscroll, 60)

    def _drag_to(self) -> None:
        x, y = self._pointer
        y = max(-self._row_h, min(y, self.view.winfo_height() + self._row_h))
        offset, _side = self._hit(x, y, self._side)
        if offset != self._caret:
            self._move(offset, True)

    def _autoscroll(self) -> None:
        self._scroll_job = None
        if self._drag is None or 0 <= self._pointer[1] < self.view.winfo_height():
            return
        self._drag_to()
        self._scroll_job = look.later(self, self._autoscroll, 60)

    def _release(self, _event: tk.Event) -> None:
        self._drag = None
        if self._scroll_job is not None:
            look.cancel_later(self, self._scroll_job)
            self._scroll_job = None

    def _wheel(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        number = getattr(event, "num", 0)
        step = -1 if number == 4 or (number != 5 and event.delta > 0) else 1
        before = (self._top, self._left)
        if isinstance(event.state, int) and event.state & SHIFT:
            self.xview("scroll", step, "units")
        else:
            self.yview("scroll", step * 3, "units")
        return "break" if (self._top, self._left) != before else None

    # -- scrolling -----------------------------------------------------------------------------------

    def _height(self) -> int:
        height = self.view.winfo_height()
        return height if height > 1 else int(self.view.cget("height"))

    def _width(self) -> int:
        width = self.view.winfo_width()
        return width if width > 1 else int(self.view.cget("width"))

    def _full_rows(self) -> int:
        return max(1, (self._height() - 2 * self._pad) // self._row_h)

    def _total_rows(self) -> int:
        return self._limit // self._bytes_per_row + 1

    def yview(self, *args: Any) -> tuple[float, float] | None:
        """As the ``yview`` of a Tk widget: ``moveto`` a fraction or ``scroll`` by units (rows) or pages."""
        total, full = self._total_rows(), self._full_rows()
        if not args:
            return self._top / total, min(1.0, (self._top + full) / total)
        if args[0] == "moveto":
            top = round(float(args[1]) * total)
        else:
            top = self._top + int(args[1]) * (full if args[2] == "pages" else 1)
        self._top = max(0, min(top, total - full))
        self.view.invalidate()
        return None

    def xview(self, *args: Any) -> tuple[float, float] | None:
        total, width = self._content_width(), self._width()
        if not args:
            return self._left / total, min(1.0, (self._left + width) / total)
        if args[0] == "moveto":
            left = round(float(args[1]) * total)
        else:
            left = self._left + round(int(args[1]) * (width if args[2] == "pages" else 3 * self._cw))
        self._left = max(0, min(left, total - width))
        self.view.invalidate()
        return None

    def _see(self) -> None:
        """Scroll so that the caret is in view."""
        row, full = self._caret // self._bytes_per_row, self._full_rows()
        top = min(self._top, row)
        top = max(top, row - full + 1)
        self._top = max(0, min(top, self._total_rows() - full))
        if self.view.winfo_width() > 1:
            column = self._caret % self._bytes_per_row
            if self._side == "text":
                left, right = self._text_x() + column * self._cw, self._text_x() + (column + 1) * self._cw
            else:
                left = self._hex_x() + self._column(column) * self._cw
                right = left + 2 * self._cw
            width = self._width()
            self._left = int(max(min(self._left, left - self._pad), right + self._pad - width))
            self._left = max(0, min(self._left, self._content_width() - width))
        self.view.invalidate()

    # -- layout and drawing --------------------------------------------------------------------------

    @staticmethod
    def _column(index: int) -> int:
        """The character column of a byte in the hex part: two digits, a space, and one more space every group."""
        return index * 3 + index // GROUP

    def _hex_x(self) -> float:
        return self._pad + (self._digits + 2) * self._cw

    def _text_x(self) -> float:
        return self._hex_x() + (self._column(self._bytes_per_row - 1) + 4) * self._cw

    def _content_width(self) -> int:
        return round(self._text_x() + self._bytes_per_row * self._cw + self._pad)

    def cell_box(self, offset: int, side: str) -> tuple[int, int, int, int]:
        """Where the byte at ``offset`` is drawn in ``view``, on the ``hex`` or the ``text`` side."""
        row, column = divmod(offset, self._bytes_per_row)
        top = self._pad + (row - self._top) * self._row_h
        if side == "text":
            left, width = self._text_x() + column * self._cw, self._cw
        else:
            left, width = self._hex_x() + self._column(column) * self._cw, 2 * self._cw
        return round(left) - self._left, top, round(left + width) - self._left, top + self._row_h

    def _measure(self) -> None:
        self._font = look.font(self.view, "TkFixedFont")
        self._cw = self._font.measure("0" * 64) / 64
        self._row_h = self._font.metrics("linespace") + self.view.px(4)
        self._pad = self.view.px(6)
        self._digits = max(8, len(f"{self.length:X}"))
        self.view.configure(width=self._content_width(), height=self.rows * self._row_h + 2 * self._pad)
        self.view.invalidate()

    def _colours(self) -> dict[str, str]:
        return look.colours(self, self._override)

    def apply_palette(self, palette: dict[str, str]) -> None:
        """The designer gives the control the colours of the preview."""
        self._override = dict(palette)
        self.view.apply_palette(palette)
        self._restyle()

    def _restyle(self) -> None:
        surface = self._colours()["surface"]
        self.configure(background=surface)
        for bar in (self.vbar, self.hbar):
            fieldbox.paint_bar(bar, surface)
        self._edge()
        self._measure()

    def _edge(self) -> None:
        colours = self._colours()
        self.backing.paint(colours["surface"], *look.field_edge(self, colours, self._focused and self.enabled))

    def _focus_changed(self, focused: bool) -> None:
        self._focused = focused
        self._edge()

    def _apply_enabled(self) -> None:
        self.view.configure(state="normal" if self.enabled else "disabled")
        self._drag = self._pending = None
        self._edge()

    def focus_set(self) -> None:
        self.view.focus_set()

    def focus_force(self) -> None:
        self.view.focus_force()

    def _paint(self, width: int, height: int, palette: dict[str, str]) -> None:
        view, row_length = self.view, self._bytes_per_row
        total, full = self._total_rows(), max(1, (height - 2 * self._pad) // self._row_h)
        self._top = max(0, min(self._top, total - full))
        self._left = max(0, min(self._left, self._content_width() - width))
        self._show_vbar(str(self._top / total), str(min(1.0, (self._top + full) / total)))
        self._show_hbar(str(self._left / self._content_width()), str(min(1.0, (self._left + width) / self._content_width())))
        count = min(total - self._top, (height - self._pad) // self._row_h + 1)
        first = self._top * row_length
        try:
            data = self._store.read(first, count * row_length)
        except (OSError, ValueError) as error:
            view.create_text(self._pad, self._pad, text=str(error), anchor="nw", fill=palette["danger"], width=width - 2 * self._pad,
                             tags="error")
            if str(error) != self._failed:
                self._failed = str(error)
                self._root().report_callback_exception(type(error), error, error.__traceback__)
            return
        changed = self._store.changed(first, len(data))
        chosen = self.selection or (0, 0)
        fill, chosen_ink = look.chosen(self, palette, self._focused)
        ink, muted, danger = view.ink(palette), view.ink(palette, "text_muted"), view.ink(palette, "danger")
        for number in range(count):
            start = first + number * row_length
            y = self._pad + number * self._row_h
            text_y = y + self.view.px(2)
            view.create_text(self._pad - self._left, text_y, text=f"{start:0{self._digits}X}", anchor="nw", font=self._font,
                             fill=muted, tags="offset")
            row = data[start - first : start - first + row_length]
            low, high = max(chosen[0], start), min(chosen[1], start + len(row))
            if low < high:
                for side in ("hex", "text"):
                    left = self.cell_box(low, side)[0]
                    right = self.cell_box(high - 1, side)[2]
                    pad = round(self._cw / 2) if side == "hex" else 0
                    view.create_rectangle(left - pad, y, right + pad, y + self._row_h, fill=fill, width=0, tags="selection")
            # A run is a stretch of bytes drawn alike: one item each.
            looks = [(changed[start - first + i], chosen[0] <= start + i < chosen[1]) for i in range(len(row))]
            begin = 0
            for end in range(1, len(row) + 1):
                if end < len(row) and looks[end] == looks[begin]:
                    continue
                marked, selected = looks[begin]
                colour = ink if not marked else danger
                if selected:
                    colour = view.ink({**palette, "text": chosen_ink})
                part = row[begin:end]
                hexes = ""
                for i, byte in enumerate(part, begin):
                    hexes = hexes.ljust(self._column(i) - self._column(begin)) + f"{byte:02X}"
                chars = part.decode("latin-1").translate(dict(enumerate(PRINTABLE)))
                for side, tag, words in (("hex", "hex", hexes), ("text", "ascii", chars)):
                    left = self.cell_box(start + begin, side)[0]
                    view.create_text(left, text_y, text=words, anchor="nw", font=self._font, fill=colour,
                                     tags=(tag, "changed") if marked else (tag,))
                    if marked:  # a line too, so that the mark shows on a selection and without colour
                        right = self.cell_box(start + end - 1, side)[2]
                        view.create_line(left, y + self._row_h - 2, right, y + self._row_h - 2, fill=colour, tags="mark")
                begin = end
        self._paint_caret(palette)

    def _paint_caret(self, palette: dict[str, str]) -> None:
        if not self.enabled:
            return
        view = self.view
        for side in ("hex", "text"):
            left, top, right, bottom = self.cell_box(self._caret, side)
            active = side == self._side
            colour = look.style_colour(self, "focus", palette["accent"]) if active and self._focused else palette["text_muted"]
            thick = view.px(2) if active else 1
            chosen = self.selection
            if chosen and chosen[0] <= self._caret < chosen[1]:  # the line must not vanish into the colour of the selection
                fill, ink = look.chosen(self, palette, self._focused)
                colour = ink if colour == fill else colour
            if self._insert:
                view.create_line(left, top + 1, left, bottom - 1, fill=colour, width=thick, tags=("caret", f"caret-{side}"))
                continue
            if active and side == "hex" and self._pending is not None:
                left = (left + right) // 2  # the second digit is next
            view.create_rectangle(left, top, right, bottom - 1, outline=colour, width=thick, tags=("caret", f"caret-{side}"))


__all__ = ["HexEditor", "MAX_COPY"]
