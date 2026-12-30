"""ColumnBrowser: folders side by side, each choice opening the next column. Standard library only.

    browser = ColumnBrowser(parent, [{"text": "Documents", "children": [{"text": "notes.txt"}]}, {"text": "todo.txt"}])

    def list_folder(node):                 # runs in a worker thread: never touch widgets here
        path = root_path if node is None else node["id"]
        return [{"text": e.name, "id": e.path, "folder": e.is_dir()} for e in os.scandir(path)]

    browser = ColumnBrowser(parent, children=list_folder)

A node is a dict with ``text`` and, if wanted, ``id`` (unique among its siblings), ``icon`` (a name from ``icons``) and
whatever else the program keeps in it. It is a folder when it has ``children`` (a list of nodes) or ``folder=True``.
The first column is ``items``, or what ``children(None)`` returns. ``items`` may also be flat, with a ``parent`` id
in each node, as ``tree.DataTree`` takes them. A folder that has no ``children`` of its own is asked from
``children(node)``, off the Tk thread; an answer that comes after the choice has moved on is dropped, and an error
is shown in the column. Choosing the folder again, or ``reload()``, asks again.

``preview(frame, node)`` builds what is shown beside a chosen leaf, in a new frame each time.

Keys: Up, Down, Home, End and Page keys choose in the active column, Right goes into a folder, Left back, typing
jumps to a name, Enter goes into a folder or activates a leaf. Ctrl+Shift+Left and Right change the width of the
active column, as does dragging the line beside a column. Shift and the wheel scroll sideways.

``value`` is the keys (``id``, else ``text``) of the chosen nodes from the first column on; setting it opens that
path, loading as it goes. ``<<Changed>>`` and ``<<Activated>>`` are sent, ``on_change(value)`` and
``on_activate(node)`` are called.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable, Mapping
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from . import cells as cells
from . import ctl as ctl
from . import icons as icons
from . import look as look
from . import overlay as overlay
from . import paint as paint
from . import tasks as tasks

MAX_DEPTH = 256  # columns: nested data that holds itself would open folders for ever
MIN_WIDTH, MAX_WIDTH = 80, 2000  # design pixels
GRIP = 7  # design pixels
ICON = 16
WORKERS = 4  # calls of ``children`` at once; a call that hangs does not stop the others
LOADING_AFTER = 150  # milliseconds before a column says that it is loading
TYPE_PAUSE = 1000
SHIFT, CONTROL, ALT = 0x1, 0x4, 0x8


def _is_folder(node: Mapping[str, Any]) -> bool:
    return node.get("children") is not None or bool(node.get("folder"))


def _key(node: Mapping[str, Any]) -> Any:
    found = node.get("id")
    return str(node["text"]) if found is None or found == "" else found


def _check_nodes(nodes: Any) -> list[Mapping[str, Any]]:
    """The nodes of one column, as the program gave them, or a ValueError that says what is wrong."""
    if nodes is None:
        return []
    if isinstance(nodes, (str, bytes, Mapping)) or not isinstance(nodes, Iterable):
        raise ValueError(f"The children of a folder are a list of nodes, not {nodes!r}")
    found, seen = [], set()
    for node in nodes:
        if not isinstance(node, Mapping) or node.get("text") is None:
            raise ValueError(f"A node is a dict with a text, not {node!r}")
        icon = node.get("icon")
        if icon and icon not in icons.names():
            raise ValueError(f"icon {icon!r} is not in tkraft.icons")
        key = node.get("id")
        if key is not None and key != "":
            if key in seen:
                raise ValueError(f"Two nodes have the id {key!r}")
            seen.add(key)
        found.append(node)
    return found


def _nest(nodes: Any) -> list[Mapping[str, Any]]:
    """Nodes that name their parent, as nested ones; nodes that do not are returned as they are."""
    given = _check_nodes(nodes)
    if not any(node.get("parent") not in (None, "") for node in given):
        return given
    made = [dict(node) for node in given]
    by_id: dict[Any, dict[str, Any]] = {}
    for node in made:
        key = node.get("id")
        if key is not None and key != "":
            if key in by_id:
                raise ValueError(f"Two nodes have the id {key!r}")
            by_id[key] = node
    top: list[dict[str, Any]] = []
    for node in made:
        parent = node.get("parent")
        if parent in (None, ""):
            top.append(node)
            continue
        if parent not in by_id:
            raise ValueError(f"The node {node.get('id')!r} has an unknown parent {parent!r}")
        above = by_id[parent]
        if not isinstance(above.get("children"), list):
            above["children"] = list(above.get("children") or ())
        above["children"].append(node)
    reached, waiting = 0, list(top)
    while waiting:
        node = waiting.pop()
        reached += 1
        waiting.extend(child for child in node.get("children") or () if isinstance(child, dict) and child.get("parent") not in (None, ""))
    if reached != len(made):
        raise ValueError("The nodes are in a cycle of parents")
    return top


class _Column:
    """One list of the browser."""

    def __init__(self, browser: ColumnBrowser, depth: int) -> None:
        self.depth = depth
        self.frame = tk.Frame(browser.viewport, borderwidth=0, takefocus=0)
        self.grip = tk.Frame(self.frame, width=look.px(browser, GRIP), borderwidth=0, takefocus=0, cursor="sb_h_double_arrow")
        self.line = tk.Frame(self.grip, width=max(1, look.px(browser, 1)), borderwidth=0, takefocus=0)
        self.line.place(relx=0.5, rely=0, relheight=1, anchor="n")
        self.canvas = tk.Canvas(self.frame, highlightthickness=0, borderwidth=0, takefocus=0, width=1, height=1)
        self.vbar = ttk.Scrollbar(self.frame, orient="vertical", command=lambda *args: browser._column_bar(self, *args))
        self.grip.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.node: Mapping[str, Any] | None = None  # the folder it lists, None for the first
        self.items: list[Mapping[str, Any]] = []
        self.status = "ready"  # ``loading``, ``ready`` or ``error``
        self.message = ""
        self.chosen = -1
        self.top = 0
        self.ticket: object | None = None  # the request that this column waits for
        self.spinner = False  # loading has lasted long enough to say so
        self.job: str | None = None
        for sequence, call in (("<Button-1>", browser._click), ("<Double-Button-1>", browser._double)):
            self.canvas.bind(sequence, lambda event, call=call: call(self, event))
        self.canvas.bind("<Configure>", lambda _event: browser._sized(self))
        for sequence in cells.WHEEL:
            for widget in (self.canvas, self.grip, self.vbar):
                widget.bind(sequence, lambda event: browser._wheel(self, event))
        for widget in (self.grip, self.line):
            widget.bind("<ButtonPress-1>", lambda event: browser._grab(self, event))
            widget.bind("<B1-Motion>", lambda event: browser._drag(self, event))


class ColumnBrowser(look.StateOption, look.Watchable, cells.Panel):
    """Folders side by side, each choice opening the next column. See the module text."""

    def __init__(
        self,
        master: tk.Misc,
        items: Iterable[Mapping[str, Any]] | None = None,
        children: Callable[[Mapping[str, Any] | None], Iterable[Mapping[str, Any]]] | None = None,
        preview: Callable[[tk.Frame, Mapping[str, Any]], Any] | None = None,
        column_width: int = 200,
        state: str = "normal",
        outlined: bool = True,
        **options: Any,
    ) -> None:
        if options:
            raise TypeError(f"ColumnBrowser does not take {', '.join(sorted(options))}")
        for name, function in (("children", children), ("preview", preview)):
            if function is not None and not callable(function):
                raise ValueError(f"{name} must be a function or None, not {function!r}")
        self._check_state(state)
        width = ctl.whole(column_width, "column_width", MIN_WIDTH, MAX_WIDTH)
        nodes = None if items is None else _nest(items)
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=1)
        self._init_panel(radius=8, outlined=bool(outlined))
        self._init_watch()
        self._init_state(state)
        self.children_function, self.preview = children, preview
        self.column_width = width
        self.on_activate: Callable[[Mapping[str, Any]], Any] | None = None
        self.error = ""
        self._nodes = nodes
        self._widths: dict[int, int] = {}  # depth to width in screen pixels, when the user changed one
        self._columns: list[_Column] = []  # those on show
        self._spare: list[_Column] = []
        self._active = 0
        self._x = 0  # how far the columns are moved to the left
        self._reveal = True
        self._want: list[Any] | None = None  # the keys of a path that is being opened
        self._enter: int | None = None  # the column that the keyboard goes into as soon as it has loaded
        self._tasks: list[tasks.BackgroundTask] = []
        self._pending: _Column | None = None
        self._job: str | None = None
        self._grabbed = (0, 0)
        self._typed, self._typed_at = "", 0
        self._told: list[Any] = []
        self._leaf: Mapping[str, Any] | None = None  # the node the preview shows
        self._pictures: list[tk.PhotoImage] = []
        self._font = tkfont.nametofont("TkDefaultFont", root=self._root())  # type: ignore[attr-defined]
        self._cuts = cells.Cuts(self)

        edge, cap = look.px(self, cells.EDGE), cells.cap(self)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.rowconfigure(2, minsize=cap)
        self.viewport = self.body = tk.Frame(self, borderwidth=0, takefocus=0, width=look.px(self, 3 * column_width), height=look.px(self, 300))
        self.viewport.grid(row=0, column=0, sticky="nsew", padx=edge, pady=(cap, 0))
        self.hbar = ttk.Scrollbar(self, orient="horizontal", command=self._bar)
        self.hbar.grid(row=1, column=0, sticky="ew", padx=edge)
        self.hbar.grid_remove()
        self.preview_frame = tk.Frame(self.viewport, borderwidth=0, takefocus=0)
        self._ground = overlay.Ground(self.preview_frame, chosen=True)  # ``_restyle`` says its colour
        self._preview_body: tk.Frame | None = None
        self.viewport.bind("<Configure>", lambda _event: self._resized())
        for sequence, handler in (("<Key>", self._key_press), ("<FocusIn>", self._focus_changed), ("<FocusOut>", self._focus_changed),
                                  ("<Button-1>", lambda _event: self._take_focus())):
            self.bind(sequence, handler, add="+")
        self.viewport.bind("<Button-1>", lambda _event: self._take_focus())
        for widget in (self, self.viewport, self.hbar, self.preview_frame):
            for sequence in cells.WHEEL:
                widget.bind(sequence, lambda event: self._wheel(None, event))
        self.bind("<Destroy>", self._forget, add="+")
        look.follow(self, self._restyle)
        self._restyle()
        self._start()

    # -- the public face ------------------------------------------------------------------------------------------
    @property
    def items(self) -> list[Mapping[str, Any]] | None:
        """The nodes of the first column as given; None when ``children`` lists it."""
        return None if self._nodes is None else list(self._nodes)

    @items.setter
    def items(self, items: Iterable[Mapping[str, Any]] | None) -> None:
        nodes = None if items is None else _nest(items)
        self._nodes = nodes
        self._start()

    @property
    def path(self) -> list[Mapping[str, Any]]:
        """The chosen nodes, from the first column on."""
        found = []
        for column in self._columns:
            if column.chosen < 0:
                break
            found.append(column.items[column.chosen])
        return found

    @property
    def selected(self) -> Mapping[str, Any] | None:
        """The last chosen node."""
        path = self.path
        return path[-1] if path else None

    @property
    def value(self) -> list[Any]:
        return [_key(node) for node in self.path]

    @value.setter
    def value(self, keys: Iterable[Any] | None) -> None:
        if isinstance(keys, (str, bytes)):
            raise ValueError(f"value is a list of keys, not {keys!r}")
        wanted = list(keys or ())
        if len(wanted) > MAX_DEPTH:
            raise ValueError(f"A path has at most {MAX_DEPTH} keys, not {len(wanted)}")
        self._enter = None
        if not wanted:
            self._want = None
            self._unchoose(0)
            return
        self._want = wanted
        self._open_wanted()

    @property
    def active(self) -> int:
        """The column the keys act on, 0 for the first."""
        return self._active

    @property
    def column_count(self) -> int:
        """How many lists are on show; the preview is not one."""
        return len(self._columns)

    @property
    def column_widths(self) -> list[int]:
        """The width of each column on show, in screen pixels."""
        return [self._width_of(column.depth) for column in self._columns]

    @property
    def loading(self) -> bool:
        return any(column.status == "loading" for column in self._columns)

    def items_of(self, depth: int) -> list[Mapping[str, Any]]:
        """The nodes that column ``depth`` lists; empty while it loads."""
        return list(self._column(depth).items)

    def status_of(self, depth: int) -> str:
        """``loading``, ``ready`` or ``error``."""
        return self._column(depth).status

    def row_area(self, depth: int, index: int) -> tuple[int, int, int, int]:
        """Where a row is on the canvas of its column, which is the widget ``column_widget(depth)``."""
        column = self._column(depth)
        if not 0 <= index < len(column.items):
            raise ValueError(f"There is no row {index!r}")
        height = look.row_height(self)
        top = index * height - column.top
        return 0, top, column.canvas.winfo_width(), top + height

    def column_widget(self, depth: int) -> tk.Canvas:
        return self._column(depth).canvas

    def reload(self) -> None:
        """Ask again for the active column and forget what was opened from it."""
        column = self._columns[self._active]
        self._want = self._enter = None
        chosen = None if column.chosen < 0 else _key(column.items[column.chosen])
        self._cut(column.depth + 1)
        self._load(column, column.node)
        if chosen is not None:
            self._want = [*self.value[:column.depth], chosen]
            if column.status == "ready":
                self._open_wanted()
        self._tell()

    def see(self, index: int, depth: int | None = None) -> None:
        """Scroll a column as little as needed to show a row."""
        column = self._column(self._active if depth is None else depth)
        if not 0 <= index < len(column.items):
            return
        height, view = look.row_height(self), self._view_of(column)
        if view <= height:
            return  # not laid out yet: the column shows its choice when it gets its size
        top = index * height
        if top < column.top:
            column.top = top
        elif top + height > column.top + view:
            column.top = top + height - view
        self._draw(column)

    def _column(self, depth: int) -> _Column:
        if isinstance(depth, bool) or not isinstance(depth, int) or not 0 <= depth < len(self._columns):
            raise ValueError(f"There is no column {depth!r}")
        return self._columns[depth]

    # -- loading -----------------------------------------------------------------------------------------------------
    def _start(self) -> None:
        self._want = self._enter = None
        self._cut(0)
        self._widths.clear()
        self._active = 0
        column = self._add_column(0)
        self._load(column, None)
        self._tell()
        self._schedule()

    def _add_column(self, depth: int) -> _Column:
        column = self._spare.pop() if self._spare else _Column(self, depth)
        column.depth = depth
        self._columns.append(column)
        self._paint_column(column)
        return column

    def _cut(self, count: int) -> None:
        """Keep the first ``count`` columns and remove the preview."""
        for column in self._columns[count:]:
            self._cancel_spinner(column)
            column.ticket = None
            column.items, column.node, column.chosen = [], None, -1
            column.frame.place_forget()
            if self._pending is column:
                self._pending = None
            self._spare.append(column)
        del self._columns[count:]
        self._drop_preview()
        self._active = max(0, min(self._active, count - 1))

    def _load(self, column: _Column, node: Mapping[str, Any] | None) -> None:
        self._cancel_spinner(column)
        column.node, column.items, column.chosen, column.top, column.message = node, [], -1, 0, ""
        column.ticket = None
        given = self._nodes if node is None else node.get("children")
        if column.depth >= MAX_DEPTH:
            self._fail(column, f"No more than {MAX_DEPTH} folders can be opened")
        elif given is not None:
            try:
                self._loaded(column, _check_nodes(given))
            except ValueError as error:
                self._fail(column, str(error))
        elif self.children_function is None:
            self._loaded(column, [])
        else:
            column.status, column.spinner = "loading", False
            column.ticket = object()
            column.job = look.later(self, lambda: self._slow(column), LOADING_AFTER)
            self._pending = column
            self._next_load()
        self._draw(column)

    def _next_load(self) -> None:
        column = self._pending
        if column is None:
            return
        task = next((task for task in self._tasks if not task.running), None)
        if task is None:
            if len(self._tasks) >= WORKERS:
                return  # the first call to come back starts it
            task = tasks.BackgroundTask(self, name=f"ColumnBrowser children {len(self._tasks) + 1}")
            task.work = self._work
            task.done = self._answered
            task.error = self._failed
            self._tasks.append(task)
        self._pending = None
        task.start(column.node, column.ticket, column)

    def _work(self, _run: tasks.Run, node: Mapping[str, Any] | None, _ticket: object, _column: _Column) -> list[Mapping[str, Any]]:
        assert self.children_function is not None
        return _check_nodes(self.children_function(node))

    def _answered(self, run: tasks.Run, nodes: list[Mapping[str, Any]]) -> None:
        _node, ticket, column = run.args
        if column.ticket is ticket:  # else the choice has moved on
            column.ticket = None
            self._loaded(column, nodes)
            self._draw(column)
            self._after_load(column)
        self._next_load()

    def _failed(self, run: tasks.Run, error: BaseException) -> None:
        _node, ticket, column = run.args
        if column.ticket is ticket:
            column.ticket = None
            self._fail(column, f"{type(error).__name__}: {error}")
            self._draw(column)
        self._next_load()

    def _loaded(self, column: _Column, nodes: list[Mapping[str, Any]]) -> None:
        self._cancel_spinner(column)
        column.items, column.status, column.message = list(nodes), "ready", ""

    def _fail(self, column: _Column, message: str) -> None:
        self._cancel_spinner(column)
        column.status, column.message, column.items = "error", message, []
        self.error = message
        self._want = self._enter = None

    def _after_load(self, column: _Column) -> None:
        if self._want is not None:
            self._open_wanted()
        elif self._enter == column.depth:
            self._enter = None
            if column.items:
                self._choose(column.depth, 0)

    def _slow(self, column: _Column) -> None:
        column.job = None
        if column.status == "loading":
            column.spinner = True
            self._draw(column)

    def _cancel_spinner(self, column: _Column) -> None:
        if column.job is not None:
            look.cancel_later(self, column.job)
            column.job = None
        column.spinner = False

    def _open_wanted(self) -> None:
        """Choose the next steps of the path that was asked for, as far as the columns have loaded."""
        while self._want is not None and look.alive(self):  # a handler of <<Changed>> can destroy the browser
            depth = next((n for n, column in enumerate(self._columns) if column.chosen < 0 or (n < len(self._want) and _key(column.items[column.chosen]) != self._want[n])), len(self._columns))
            if depth >= len(self._want):
                wanted, self._want = self._want, None
                self._unchoose(len(wanted))
                return
            if depth >= len(self._columns) or self._columns[depth].status != "ready":
                if depth >= len(self._columns):
                    self._want = None  # the path goes on below a leaf
                return
            column = self._columns[depth]
            index = next((n for n, node in enumerate(column.items) if _key(node) == self._want[depth]), None)
            if index is None:
                self._want = None
                self._unchoose(depth)
                return
            self._choose(depth, index, wanted=True)

    # -- choosing ------------------------------------------------------------------------------------------------------
    def _choose(self, depth: int, index: int, wanted: bool = False) -> None:
        column = self._columns[depth]
        if not wanted:
            self._want = self._enter = None
        node = column.items[index]
        same = column.chosen == index
        column.chosen, self._active, self._reveal = index, depth, True
        self.see(index, depth)
        failed = len(self._columns) > depth + 1 and self._columns[depth + 1].status == "error"
        if failed or not (same and (len(self._columns) > depth + 1 or self._leaf is node)):
            if _is_folder(node):
                if len(self._columns) > depth + 1:
                    self._cut(depth + 2)
                    child = self._columns[depth + 1]
                else:
                    self._drop_preview()
                    child = self._add_column(depth + 1)
                self._load(child, node)
            else:
                self._cut(depth + 1)
                self._active = depth
                self._show_preview(node)
                if not look.alive(self):
                    return  # the preview closed the window
        elif len(self._columns) > depth + 1:  # chosen again from further right: the columns after the next one go
            self._cut(depth + 2)
            self._columns[depth + 1].chosen = -1
            self._drop_preview()
            self._active = depth
        self._draw_all()
        self._schedule()
        self._tell()

    def _unchoose(self, depth: int) -> None:
        """Nothing is chosen in column ``depth`` or after it."""
        if depth >= len(self._columns):
            return
        self._cut(depth + 1)
        self._columns[depth].chosen = -1
        self._reveal = True
        self._draw_all()
        self._schedule()
        self._tell()

    def _tell(self) -> None:
        now = self.value
        if now != self._told and look.alive(self):
            self._told = now
            self.event_generate("<<Changed>>")
            if look.alive(self):
                self._changed()

    def _activate(self, node: Mapping[str, Any]) -> None:
        self.event_generate("<<Activated>>")
        if self.on_activate is not None and look.alive(self):
            self.on_activate(node)

    # -- the preview ----------------------------------------------------------------------------------------------------
    def _show_preview(self, node: Mapping[str, Any]) -> None:
        self._leaf = node
        if self.preview is None:
            return
        self._drop_preview()
        self._leaf = node
        body = self._preview_body = tk.Frame(self.preview_frame, borderwidth=0, takefocus=0)
        body.pack(fill="both", expand=True, padx=look.px(self, 12), pady=look.px(self, 12))
        self._ground.add(body)
        try:
            self.preview(body, node)
        except Exception as error:  # noqa: BLE001 - reported; the column says that there is no preview
            self._root().report_callback_exception(type(error), error, error.__traceback__)  # type: ignore[attr-defined]
            if look.alive(body):
                for child in body.winfo_children():
                    child.destroy()
                tk.Label(body, text="No preview", background=look.ground(self, self.palette()),
                         foreground=self.palette()["text_muted"]).pack()
        if look.alive(self) and look.alive(body):
            self._ground.paint()
            self._disable_preview()

    def _drop_preview(self) -> None:
        self._leaf = None
        if self._preview_body is not None:
            if self._focus_path().startswith(str(self._preview_body)):
                self.focus_set()
            self._preview_body.destroy()
            self._preview_body = None
        self.preview_frame.place_forget()

    def _disable_preview(self) -> None:
        if self.enabled or self._preview_body is None:
            return
        waiting = list(self._preview_body.winfo_children())
        while waiting:
            widget = waiting.pop()
            waiting.extend(widget.winfo_children())
            if isinstance(widget, ttk.Widget):
                if widget.winfo_class() not in ("TFrame", "TLabelframe", "TSeparator"):
                    widget.state(["disabled"])
            elif "state" in widget.keys():
                widget.configure(state="disabled")  # type: ignore[call-arg]

    # -- layout ------------------------------------------------------------------------------------------------------
    def _schedule(self) -> None:
        if self._job is None and look.alive(self):
            self._job = look.later(self, self._layout)

    def _resized(self) -> None:
        self._reveal = True
        self._schedule()

    def _width_of(self, depth: int) -> int:
        return self._widths.get(depth) or look.px(self, self.column_width)

    def _preview_width(self, before: int) -> int:
        """The preview takes the room that the columns leave, and at least its usual width."""
        return max(look.px(self, max(self.column_width, 240)), self.viewport.winfo_width() - before)

    def _spans(self) -> tuple[list[tuple[int, int]], int]:
        """Where each column starts and how wide it is, and the width of everything."""
        spans, x = [], 0
        for column in self._columns:
            width = self._width_of(column.depth)
            spans.append((x, width))
            x += width
        if self._preview_body is not None:
            x += self._preview_width(x)
        return spans, x

    def _layout(self) -> None:
        if self._job is not None:
            look.cancel_later(self, self._job)
            self._job = None
        width, height = self.viewport.winfo_width(), self.viewport.winfo_height()
        if width <= 1:
            return
        spans, total = self._spans()
        if self._reveal:
            self._reveal = False
            left, size = spans[min(self._active, len(spans) - 1)]
            end = left + size
            if len(spans) > self._active + 1:
                end = sum(spans[self._active + 1])
            elif self._preview_body is not None:
                end = total
            self._x = min(max(self._x, end - width), left)
        self._x = max(0, min(self._x, total - width))
        for column, (left, size) in zip(self._columns, spans):
            x = left - self._x
            if x + size <= 0 or x >= width:
                column.frame.place_forget()
            else:
                column.frame.place(x=x, y=0, width=size, height=height)
        if self._preview_body is not None:
            left = spans[-1][0] + spans[-1][1]
            self.preview_frame.place(x=left - self._x, y=0, width=self._preview_width(left), height=height)
        if total > width:
            self.hbar.set(self._x / total, (self._x + width) / total)
            self.hbar.grid()
        else:
            self.hbar.grid_remove()

    def _scroll_sideways(self, x: int) -> None:
        self._x = x
        self._layout()

    def _bar(self, what: str, amount: str, unit: str | None = None) -> None:
        _spans, total = self._spans()
        width = self.viewport.winfo_width()
        if what == "moveto":
            self._scroll_sideways(round(float(amount) * total))
        else:
            step = max(1, width - look.px(self, 40)) if unit == "pages" else look.px(self, 40)
            self._scroll_sideways(self._x + int(float(amount)) * step)

    def _view_of(self, column: _Column) -> int:
        height = column.canvas.winfo_height()
        return height if height > 1 else max(1, self.viewport.winfo_height())

    def _column_bar(self, column: _Column, what: str, amount: str, unit: str | None = None) -> None:
        row, view = look.row_height(self), self._view_of(column)
        if what == "moveto":
            column.top = round(float(amount) * len(column.items) * row)
        else:
            column.top += int(float(amount)) * (max(row, view - row) if unit == "pages" else row)
        self._draw(column)

    def _wheel(self, column: _Column | None, event: tk.Event) -> str:
        up = event.num == 4 or getattr(event, "delta", 0) > 0
        step = -1 if up else 1
        if column is None or int(event.state) & SHIFT:
            self._scroll_sideways(self._x + step * look.px(self, 60))
        else:
            column.top += step * 2 * look.row_height(self)
            self._draw(column)
        return "break"

    def _grab(self, column: _Column, event: tk.Event) -> str:
        self._grabbed = (event.x_root, self._width_of(column.depth))
        return "break"

    def _drag(self, column: _Column, event: tk.Event) -> str:
        if self.enabled:
            start, width = self._grabbed
            self._resize(column.depth, width + event.x_root - start)
        return "break"

    def _resize(self, depth: int, width: int) -> None:
        self._widths[depth] = max(look.px(self, MIN_WIDTH), min(look.px(self, MAX_WIDTH), width))
        self._layout()

    # -- drawing -----------------------------------------------------------------------------------------------------
    def _restyle(self) -> None:
        if not look.alive(self):
            return
        self._paint_panel(self._focus_path() == str(self))
        palette = self.palette()
        self.viewport.configure(background=palette["surface"])
        # in a classic style labels are panel grey: the preview is then a panel, not grey boxes on the white of a list
        self.preview_frame.configure(background=look.ground(self, palette))
        for column in [*self._columns, *self._spare]:
            self._paint_column(column)
        self._cuts.reset()
        self._ground.paint()
        self._draw_all()
        self._schedule()

    def _paint_column(self, column: _Column) -> None:
        palette = self.palette()
        for widget in (column.frame, column.grip, column.canvas):
            widget.configure(background=palette["surface"])
        column.line.configure(background=palette["border"])

    def _sized(self, column: _Column) -> None:
        if column in self._columns and column.chosen >= 0:
            self.see(column.chosen, column.depth)
        self._draw(column)

    def _draw_all(self) -> None:
        for column in self._columns:
            self._draw(column)

    def _draw(self, column: _Column) -> None:
        if not look.alive(column.canvas):
            return
        canvas, palette = column.canvas, self.palette()
        width, height = canvas.winfo_width(), self._view_of(column)
        if width <= 1:
            width = self._width_of(column.depth) - look.px(self, GRIP)
        row, total = look.row_height(self), len(column.items) * look.row_height(self)
        column.top = max(0, min(column.top, total - height))
        canvas.delete("all")
        pictures: list[tk.PhotoImage] = []
        muted = palette["text_muted"] if self.enabled else palette["text_disabled"]
        if total > height:
            column.vbar.set(column.top / total, (column.top + height) / total)
            if not column.vbar.winfo_manager():
                column.vbar.pack(side="right", fill="y", after=column.grip)
        elif column.vbar.winfo_manager():
            column.vbar.pack_forget()
        note = {"loading": "Loading\u2026" if column.spinner else "", "error": column.message, "ready": "" if column.items else "Empty folder"}[column.status]
        if note:
            canvas.create_text(width // 2, look.px(self, 24), text=note, anchor="n", justify="center", width=max(20, width - look.px(self, 16)),
                               fill=palette["danger"] if column.status == "error" else muted, tags="note")
        px = lambda value: look.px(self, value)  # noqa: E731
        focused = self._focus_path() == str(self)
        for index in range(column.top // row, min(len(column.items), (column.top + height) // row + 1)):
            node, y = column.items[index], index * row - column.top
            chosen = index == column.chosen
            active = column.depth == self._active
            ink = palette["text"] if self.enabled else palette["text_disabled"]
            if chosen:
                fill, ink = self._chosen_colours(palette, focused and active) if self.enabled else (palette["surface_alt"], ink)
                pictures.append(paint.box(self, max(1, width - px(8)), max(1, row - px(2)), px(6), fill))
                canvas.create_image(px(4), y + px(1), image=pictures[-1], anchor="nw", tags=("row", "chosen"))
            if focused and active and self.enabled and index == max(column.chosen, 0):
                pictures.append(paint.box(self, max(1, width - px(8)), max(1, row - px(2)), px(6), "", look.style_colour(self, "focus", palette["accent"]),
                                          look.focus_width(self)))
                canvas.create_image(px(4), y + px(1), image=pictures[-1], anchor="nw", tags=("row", "ring"))
            if not self.enabled:
                ink = palette["text_disabled"]
            folder = _is_folder(node)
            icon = icons.image(self, node.get("icon") or ("folder" if folder else "file"), px(ICON), ink)
            canvas.create_image(px(10), y + row // 2, image=icon, anchor="w", tags=("row", "icon"))
            left = px(10 + ICON + 8)
            room = width - left - (px(ICON + 8) if folder else px(8))
            text = str(node["text"]).partition("\n")[0]
            canvas.create_text(left, y + row // 2, text=self._cuts.cut(text, room), anchor="w", font=self._font, fill=ink, tags=("row", "text"))
            if folder:
                arrow = icons.image(self, "chevron_right", px(ICON), ink if chosen else muted)
                canvas.create_image(width - px(6), y + row // 2, image=arrow, anchor="e", tags=("row", "arrow"))
        canvas.pictures = pictures  # type: ignore[attr-defined]  # Tk blanks an image nobody holds

    def _chosen_colours(self, palette: dict[str, str], focused: bool) -> tuple[str, str]:
        """In the modern style the chosen row of the column with the keyboard is tinted and those of the way to it
        are grey."""
        if focused or look.solid(self):
            return look.chosen(self, palette, focused)
        grey = palette["surface_alt"] if palette["surface_alt"] != palette["surface"] else palette["hover"]
        return grey, palette["text"]

    # -- mouse and keys ----------------------------------------------------------------------------------------------
    def _focus_path(self) -> str:
        try:
            return str(self.tk.call("focus", "-lastfor", self.winfo_toplevel()._w))  # type: ignore[attr-defined]
        except tk.TclError:
            return ""

    def _take_focus(self) -> None:
        if self.enabled:
            self.focus_set()

    def _focus_changed(self, event: tk.Event) -> None:
        if event.widget is self:
            self._paint_panel(self._focus_path() == str(self))
            self._draw_all()

    def _index_at(self, column: _Column, y: int) -> int | None:
        index = (y + column.top) // look.row_height(self)
        return index if 0 <= index < len(column.items) else None

    def _click(self, column: _Column, event: tk.Event) -> str:
        if self.enabled:
            self.focus_set()
            index = self._index_at(column, event.y)
            if index is not None:
                self._choose(column.depth, index)
            else:
                self._active, self._reveal = column.depth, True
                self._draw_all()
                self._schedule()
        return "break"

    def _double(self, column: _Column, event: tk.Event) -> str:
        index = self._index_at(column, event.y)
        if self.enabled and index is not None and column in self._columns and column.chosen == index and not _is_folder(column.items[index]):
            self._activate(column.items[index])
        return "break"

    def _key_press(self, event: tk.Event) -> str | None:
        if event.widget is not self or not self.enabled:
            return None
        key, state = event.keysym, int(event.state)
        column = self._columns[self._active]
        count = len(column.items)
        typing = self._typed and event.time - self._typed_at <= TYPE_PAUSE
        if event.char and event.char.isprintable() and not state & (CONTROL | ALT) and (key != "space" or typing):
            self._type(event.char, event.time)
            return "break"
        if key in ("Up", "Down", "Home", "End", "Prior", "Next"):
            self._typed = ""
            if count:
                page = max(1, self._view_of(column) // look.row_height(self) - 1)
                step = {"Up": -1, "Down": 1, "Prior": -page, "Next": page}
                if key == "Home":
                    index = 0
                elif key == "End":
                    index = count - 1
                else:
                    index = 0 if column.chosen < 0 else max(0, min(count - 1, column.chosen + step[key]))
                self._choose(column.depth, index)
            return "break"
        if key in ("Left", "Right") and state & CONTROL and state & SHIFT:
            self._resize(column.depth, self._width_of(column.depth) + look.px(self, 16) * (1 if key == "Right" else -1))
            return "break"
        if key == "Left":
            self._typed = ""
            if self._active:
                self._want = self._enter = None
                self._active -= 1
                self._unchoose_after(self._active)
            return "break"
        if key in ("Right", "Return", "KP_Enter"):
            self._typed = ""
            if column.chosen >= 0:
                node = column.items[column.chosen]
                if _is_folder(node):
                    self._go_in(column.depth)
                elif key != "Right":
                    self._activate(node)
            elif count:
                self._choose(column.depth, 0)
            return "break"
        return None

    def _unchoose_after(self, depth: int) -> None:
        """Keep the choice of column ``depth`` and show what it holds with nothing chosen in it."""
        if len(self._columns) > depth + 1:
            self._unchoose(depth + 1)
        self._reveal = True
        self._draw_all()
        self._schedule()
        self.see(self._columns[depth].chosen, depth)

    def _go_in(self, depth: int) -> None:
        if len(self._columns) <= depth + 1:
            return
        child = self._columns[depth + 1]
        self._want = None
        self._active, self._reveal = depth + 1, True
        if child.status == "loading":
            self._enter = depth + 1
        elif child.items and child.chosen < 0:
            self._choose(depth + 1, 0)
            return
        self._draw_all()
        self._schedule()

    def _type(self, char: str, time: int) -> None:
        """Jump to the next name that starts with what was typed. The same letter again goes to the next one."""
        if time - self._typed_at > TYPE_PAUSE:
            self._typed = ""
        self._typed += char.casefold()
        self._typed_at = time
        column = self._columns[self._active]
        count = len(column.items)
        if not count:
            return
        repeated = len(set(self._typed)) == 1
        wanted = self._typed[0] if repeated else self._typed
        start = 0 if column.chosen < 0 else column.chosen + (1 if repeated else 0)
        for step in range(count):
            index = (start + step) % count
            if str(column.items[index]["text"]).casefold().startswith(wanted):
                self._choose(column.depth, index)
                return

    # -- state and end -------------------------------------------------------------------------------------------------
    def _apply_enabled(self) -> None:
        tk.Frame.configure(self, takefocus=1 if self.enabled else 0)
        if not self.enabled and self._focus_path().startswith(str(self)):
            self.winfo_toplevel().focus_set()
        if self._leaf is not None and self.preview is not None:
            self._show_preview(self._leaf)  # built again: enabled, or then disabled
            self._schedule()
        self._draw_all()

    def _forget(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        for column in self._columns:
            self._cancel_spinner(column)
            column.ticket = None
        if self._job is not None:
            look.cancel_later(self, self._job)
            self._job = None
        self._pending = None


__all__ = ["ColumnBrowser"]
