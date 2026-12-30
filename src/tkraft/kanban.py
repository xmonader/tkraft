"""KanbanBoard: columns of cards that are dragged from one to the next. Standard library only.

    board = KanbanBoard(parent, [Column("todo", "To do"), Column("doing", "Doing", limit=3), Column("done", "Done")])
    board.pack(fill="both", expand=True)
    board.add_card(Card(1, "todo", "Write the release notes", labels=[Label("docs", "success")], due=date(2030, 3, 9), avatar="Ada Lovelace"))
    board.on_move = lambda card, column, lane, index: column != "done" or card.progress == 1     # False refuses
    board.on_moved = lambda card, column, lane, index: save(card)

Cards and columns do not change: ``update_card`` puts another card in its place. ``lanes`` adds swimlanes, rows that go
across every column; then each card names its ``lane``. A column with a ``limit`` shows its count against it, and warns
when there are more cards than that. ``filter`` is a text or a function and hides the cards that do not match; a hidden
card still counts.

Mouse: click to choose a card, double click to open it (``on_open(card)``), drag it within its column, to another or to
another lane. A line shows where it would land. Holding a drag at an edge scrolls, Escape puts the card back. The
chevron in a column or lane heading folds it. "Add card" under a column calls ``on_add(column, lane)``.

Keys: the arrows move among headings and cards, Home, End, Page Up and Page Down jump within a column. Alt and the
arrows move the chosen card. Enter opens a card, unfolds a folded column, or on a heading asks for a new card. Space
folds or unfolds the column or lane of the heading. Insert or N asks for a new card, Escape chooses nothing.

Only the cards in view are drawn, so a board with thousands stays quick.
"""

from __future__ import annotations

import bisect
import calendar
import dataclasses
import datetime
import tkinter as tk
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from . import ctl as ctl
from . import icons as icons
from . import indicators as indicators
from . import look as look
from . import navigation as navigation
from . import paint as paint
from . import pickers as pickers
from . import press as press
from . import tiles as tiles

TEXTS = {"add": "Add card", "untitled": "(No title)", "due": "Due {date}", "empty": "No columns"}
LONGEST = 300  # letters of a title or a text that are looked at: no card holds more
MOST_LABELS = 20  # of one card: a row holds a handful
CREEP_MS = 40  # between two steps of scrolling while a drag is at an edge
Where = tuple[Any, ...]  # ("column", id), ("lane", column, lane) or ("card", id)


def today() -> datetime.date:
    """The present day, which decides what is overdue."""
    return datetime.date.today()


def _check_key(value: Any, name: str) -> None:
    try:
        hash(value)
    except TypeError:
        raise ValueError(f"{name} must be a value that can be a dictionary key, not {value!r}") from None
    if value is None:
        raise ValueError(f"{name} must not be None")


@dataclass(frozen=True)
class Label:
    """A word on a card, on a tint of ``colour``: a role of the theme such as ``danger``, or a colour."""

    text: str
    colour: str = "accent"


@dataclass(frozen=True)
class Card:
    """One card. ``column`` and ``lane`` are the ids of where it lies; ``lane`` counts only on a board with lanes.
    ``labels`` are ``Label`` objects, texts or ``(text, colour)`` pairs. ``due`` is a date or text like 2030-12-31.
    ``avatar`` is a person's name, shown as initials. ``progress`` goes from 0 to 1. ``data`` is for the program."""

    id: Any
    column: Any
    title: str = ""
    text: str = ""
    labels: tuple[Any, ...] = ()
    due: Any = None
    avatar: str = ""
    progress: float | None = None
    lane: Any = None
    data: Any = dataclasses.field(default=None, compare=False)

    def __post_init__(self) -> None:
        def put(name: str, value: Any) -> None:
            object.__setattr__(self, name, value)

        _check_key(self.id, "id")
        _check_key(self.column, "column")
        for name in ("title", "text", "avatar"):
            value = getattr(self, name)
            put(name, "" if value is None else str(value))
        given = () if self.labels is None else self.labels
        if isinstance(given, (str, Label)) or not isinstance(given, Iterable):
            raise ValueError(f"labels must be a list of labels, not {given!r}")
        made = []
        for label in given:
            if isinstance(label, str):
                label = Label(label)
            elif isinstance(label, (tuple, list)) and len(label) == 2:
                label = Label(str(label[0]), str(label[1]))
            if not isinstance(label, Label):
                raise ValueError(f"labels must hold Label objects, texts or (text, colour) pairs, not {label!r}")
            made.append(label)
        if len(made) > MOST_LABELS:
            raise ValueError(f"labels must hold at most {MOST_LABELS}, not {len(made)}")
        put("labels", tuple(made))
        put("due", pickers.as_date(self.due, "due"))
        if self.progress is not None:
            share = ctl.number(self.progress, "progress")
            if not 0 <= share <= 1:
                raise ValueError(f"progress must be from 0 to 1, not {self.progress!r}")
            put("progress", share)


@dataclass(frozen=True)
class Column:
    """One column. ``limit`` is the most cards it should hold, or None."""

    id: Any
    title: str = ""
    limit: int | None = None
    folded: bool = False

    def __post_init__(self) -> None:
        _check_key(self.id, "id")
        object.__setattr__(self, "title", str(self.id) if self.title in (None, "") else str(self.title))
        object.__setattr__(self, "folded", bool(self.folded))
        if self.limit is not None:
            ctl.whole(self.limit, "limit", 0)


@dataclass(frozen=True)
class Lane:
    """One swimlane: a row across every column."""

    id: Any
    title: str = ""
    folded: bool = False

    def __post_init__(self) -> None:
        _check_key(self.id, "id")
        object.__setattr__(self, "title", str(self.id) if self.title in (None, "") else str(self.title))
        object.__setattr__(self, "folded", bool(self.folded))


def _made(items: Any, kind: type, name: str) -> list[Any]:
    """Columns or lanes from objects or texts, with different ids."""
    if isinstance(items, (str, bytes)):
        raise ValueError(f"{name} must be a list, not {items!r}")
    found, seen = [], set()
    for item in items or ():
        if isinstance(item, str):
            item = kind(item)
        if not isinstance(item, kind):
            raise ValueError(f"{name} must hold {kind.__name__} objects or texts, not {item!r}")
        if item.id in seen:
            raise ValueError(f"{name} must have different ids: {item.id!r} is there twice")
        seen.add(item.id)
        found.append(item)
    return found


@dataclass(slots=True)
class _Slot:
    """A card, a lane heading or the line that adds a card, at its place in the content of a column."""

    kind: str  # "card", "lane" or "add"
    top: int
    bottom: int
    lane: Any
    card: Any = None  # the id of the card


@dataclass
class _Drag:
    card: Card
    grab: tuple[int, int]  # from the top left corner of the card to the pointer
    size: tuple[int, int]
    column: Any = None
    lane: Any = None
    before: Any = None  # the card it would go before, by id; None: after the last one shown
    line: tuple[int, int, int] | None = None  # left, right and y of the line, on the widget


class KanbanBoard(ctl.Control):
    """Columns of cards that can be moved. See the module text."""

    default_size = (820, 480)

    def __init__(
        self,
        master: tk.Misc,
        columns: Iterable[Any] = (),
        cards: Iterable[Card] = (),
        lanes: Iterable[Any] = (),
        filter: str | Callable[[Card], Any] | None = None,
        texts: dict[str, str] | None = None,
        on_add: Callable[[Any, Any], Any] | None = None,
        on_open: Callable[[Card], Any] | None = None,
        on_move: Callable[[Card, Any, Any, int], Any] | None = None,
        on_moved: Callable[[Card, Any, Any, int], Any] | None = None,
        state: str = "normal",
        **options: Any,
    ) -> None:
        unknown = [name for name in texts or {} if name not in TEXTS]
        if unknown:
            raise ValueError(f"texts has the unknown name {unknown[0]!r}; the names are {', '.join(TEXTS)}")
        self.texts = {**TEXTS, **(texts or {})}
        for name, call in (("on_add", on_add), ("on_open", on_open), ("on_move", on_move), ("on_moved", on_moved)):
            press.handler(call, name)
        self._columns: list[Column] = _made(columns, Column, "columns")
        self._lanes: list[Lane] = _made(lanes, Lane, "lanes")
        self._cards: dict[Any, Card] = {}
        self._cells: dict[tuple[Any, Any], list[Any]] = {}
        self._filter = self._check_filter(filter)
        self._version = 0
        self._chosen: Where | None = None
        self._hot: Where | None = None
        self._offsets: dict[Any, int] = {}  # pixels scrolled down, by column; with lanes all share the key None
        self._across = 0  # pixels scrolled to the right
        self._slots: dict[Any, list[_Slot]] = {}  # by column
        self._tops: dict[Any, list[int]] = {}
        self._ends: dict[Any, int] = {}
        self._where: dict[Any, _Slot] = {}  # the slot of each card that is laid out
        self._wrapped: dict[tuple[str, str, int, int], tuple[list[str], list[str]]] = {}
        self._layout_key: Any = None
        self._press_at: tuple[int, int, Where | None] | None = None
        self._drag: _Drag | None = None
        self._thumb: tuple[Any, int, int] | None = None  # the scroll bar that is dragged: column or "across", pointer, offset
        self._pointer = (0, 0)
        self._creep_job: str | None = None
        self._just_dragged = False
        self._reveal: Where | None = None
        self._paints: list[str] = []
        super().__init__(master, state=state, **options)
        self.on_add: Callable[[Any, Any], Any] | None = on_add
        self.on_open: Callable[[Card], Any] | None = on_open
        self.on_move: Callable[[Card, Any, Any, int], Any] | None = on_move
        self.on_moved: Callable[[Card, Any, Any, int], Any] | None = on_moved
        self._replace_cards(cards)
        for sequence, call in (("<Motion>", self._motion), ("<Leave>", self._leave), ("<ButtonPress-1>", self._press), ("<B1-Motion>", self._dragged),
                               ("<ButtonRelease-1>", self._release), ("<Double-Button-1>", self._double), ("<Key>", self._key),
                               ("<Triple-Button-1>", lambda _event: "break")):  # or it would count as another double click
            self.listen(sequence, call)
        for name, dx, dy in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            self.listen(f"<Alt-{name}>", lambda _event, dx=dx, dy=dy: self._alt(dx, dy))
        for sequence in navigation.WHEEL:
            self.listen(sequence, self._wheel)

    # -- what is on the board

    @staticmethod
    def _check_filter(filter: Any) -> Any:
        if filter is None or filter == "":
            return None
        if not isinstance(filter, str) and not callable(filter):
            raise ValueError(f"filter must be a text, a function or None, not {filter!r}")
        return filter

    def _cell(self, card: Card) -> tuple[Any, Any]:
        return card.column, card.lane if self._lanes else None

    def _check_place(self, card: Any, columns: list[Column] | None = None, lanes: list[Lane] | None = None) -> None:
        if not isinstance(card, Card):
            raise ValueError(f"cards must hold Card objects, not {card!r}")
        columns, lanes = self._columns if columns is None else columns, self._lanes if lanes is None else lanes
        if card.column not in [column.id for column in columns]:
            raise ValueError(f"column of card {card.id!r} must be the id of a column, not {card.column!r}")
        if lanes and card.lane not in [lane.id for lane in lanes]:
            raise ValueError(f"lane of card {card.id!r} must be the id of a lane, not {card.lane!r}")
        for label in card.labels:
            pickers._check_colour(self, label.colour, "label colour")

    def _replace_cards(self, cards: Iterable[Card]) -> None:
        found: dict[Any, Card] = {}
        cells: dict[tuple[Any, Any], list[Any]] = {}
        columns, lanes = {column.id for column in self._columns}, {lane.id for lane in self._lanes}
        colours: set[str] = set()
        for card in cards:
            if not isinstance(card, Card) or card.column not in columns or lanes and card.lane not in lanes:
                self._check_place(card)
            if card.id in found:
                raise ValueError(f"cards must have different ids: {card.id!r} is there twice")
            colours.update(label.colour for label in card.labels)
            found[card.id] = card
            cells.setdefault(self._cell(card), []).append(card.id)
        for colour in colours:
            pickers._check_colour(self, colour, "label colour")
        self._cards, self._cells = found, cells
        self._data_changed()

    @property
    def columns(self) -> list[Column]:
        """The columns from left to right. Setting them keeps the cards, which must all have a column among them."""
        return list(self._columns)

    @columns.setter
    def columns(self, columns: Iterable[Any]) -> None:
        made = _made(columns, Column, "columns")
        for card in self._cards.values():
            self._check_place(card, columns=made)
        self._columns = made
        self._data_changed()

    @property
    def lanes(self) -> list[Lane]:
        """The swimlanes from top to bottom; an empty list for none."""
        return list(self._lanes)

    @lanes.setter
    def lanes(self, lanes: Iterable[Any]) -> None:
        made, cards = _made(lanes, Lane, "lanes"), self.cards
        for card in cards:
            self._check_place(card, lanes=made)
        self._lanes = made
        self._offsets.clear()
        self._replace_cards(cards)

    @property
    def cards(self) -> list[Card]:
        """All cards, column by column and lane by lane, each in its order. Set a list to replace them."""
        lanes = [lane.id for lane in self._lanes] or [None]
        return [self._cards[key] for column in self._columns for lane in lanes for key in self._cells.get((column.id, lane), ())]

    @cards.setter
    def cards(self, cards: Iterable[Card]) -> None:
        self._replace_cards(cards)

    def cards_in(self, column: Any, lane: Any = None) -> list[Card]:
        """The cards of a column in order, or of one of its lanes."""
        self._column(column)
        lanes = [self._lane(lane).id] if self._lanes and lane is not None else [one.id for one in self._lanes] or [None]
        return [self._cards[key] for one in lanes for key in self._cells.get((column, one), ())]

    def count(self, column: Any) -> int:
        """How many cards a column holds, hidden ones among them."""
        self._column(column)
        return sum(len(keys) for (where, _lane), keys in self._cells.items() if where == column)

    def over_limit(self, column: Any) -> bool:
        """Whether a column holds more cards than its ``limit``."""
        limit = self._column(column).limit
        return limit is not None and self.count(column) > limit

    def _column(self, key: Any) -> Column:
        for column in self._columns:
            if column.id == key:
                return column
        raise ValueError(f"column must be the id of a column of the board, not {key!r}")

    def _lane(self, key: Any) -> Lane:
        for lane in self._lanes:
            if lane.id == key:
                return lane
        raise ValueError(f"lane must be the id of a lane of the board, not {key!r}")

    def get_card(self, key: Any) -> Card | None:
        """The card with this id, or None."""
        return self._cards.get(key)

    def _known(self, card: Any) -> Card:
        key = card.id if isinstance(card, Card) else card
        found = self._cards.get(key)
        if found is None:
            raise ValueError(f"id must belong to a card of the board, not {key!r}")
        return found

    def add_card(self, card: Card, index: int | None = None) -> Card:
        """Add a card with a new id at the end of its column (and lane), or at ``index`` in it."""
        self._check_place(card)
        if card.id in self._cards:
            raise ValueError(f"id must be new, {card.id!r} belongs to a card of the board")
        if index is not None:
            ctl.whole(index, "index", 0)
        self._cards[card.id] = card
        cell = self._cells.setdefault(self._cell(card), [])
        cell.insert(len(cell) if index is None else index, card.id)
        self._data_changed()
        return card

    def update_card(self, card: Any, **changes: Any) -> Card:
        """Put ``card`` in the place of the one with its id, or change fields: ``update_card(id, title="New")``. A card
        that changes its column or lane goes to the end there."""
        old = self._known(card)
        made = card if isinstance(card, Card) else old
        if changes:
            unknown = [name for name in changes if name not in Card.__dataclass_fields__ or name == "id"]
            if unknown:
                raise ValueError(f"changes has the name {unknown[0]!r}, which is not a field that can change")
            made = dataclasses.replace(made, **changes)
        self._check_place(made)
        self._cards[made.id] = made
        if self._cell(made) != self._cell(old):
            self._cells[self._cell(old)].remove(old.id)
            self._cells.setdefault(self._cell(made), []).append(made.id)
        self._data_changed()
        return made

    def remove_card(self, card: Any) -> Card:
        """Take out a card, given as a ``Card`` or its id, and return it."""
        found = self._known(card)
        del self._cards[found.id]
        self._cells[self._cell(found)].remove(found.id)
        self._data_changed()
        return found

    def move_card(self, card: Any, column: Any = None, lane: Any = None, index: int | None = None) -> Card:
        """Move a card to ``column`` and ``lane`` (default: where it is) before the card now at ``index`` there, counted
        without the moved one (default: at the end). No callback is called, as for every change the program makes."""
        old = self._known(card)
        column = old.column if column is None else self._column(column).id
        lane = old.lane if lane is None or not self._lanes else self._lane(lane).id
        if index is not None:
            ctl.whole(index, "index", 0)
        return self._move(old, column, lane, index)

    def _move(self, old: Card, column: Any, lane: Any, index: int | None) -> Card:
        made = dataclasses.replace(old, column=column, lane=lane)
        self._cells[self._cell(old)].remove(old.id)
        cell = self._cells.setdefault(self._cell(made), [])
        cell.insert(len(cell) if index is None else index, made.id)
        self._cards[made.id] = made
        self._data_changed()
        return made

    def fold(self, column: Any, folded: bool = True) -> None:
        """Fold a column into a narrow strip, or unfold it."""
        found = self._column(column)
        self._columns[self._columns.index(found)] = dataclasses.replace(found, folded=bool(folded))
        self._data_changed()

    def fold_lane(self, lane: Any, folded: bool = True) -> None:
        """Fold a swimlane to its heading, or unfold it."""
        found = self._lane(lane)
        self._lanes[self._lanes.index(found)] = dataclasses.replace(found, folded=bool(folded))
        self._data_changed()

    @property
    def filter(self) -> str | Callable[[Card], Any] | None:
        """A text that a card must hold in its title, text, labels or person, a function ``filter(card)`` that says
        whether to show it, or None for every card."""
        return self._filter

    @filter.setter
    def filter(self, filter: str | Callable[[Card], Any] | None) -> None:
        self._filter = self._check_filter(filter)
        self._offsets.clear()
        self._data_changed()

    def shown(self, card: Card) -> bool:
        """Whether the filter lets a card through."""
        if self._filter is None:
            return True
        if isinstance(self._filter, str):
            words = " ".join((card.title, card.text, card.avatar, *(label.text for label in card.labels)))
            return self._filter.casefold() in words.casefold()
        return bool(self._filter(card))

    # -- the chosen card

    @property
    def value(self) -> Any:
        """The id of the chosen card, or None. Setting it chooses a card."""
        return self._chosen[1] if self._chosen is not None and self._chosen[0] == "card" else None

    @value.setter
    def value(self, key: Any) -> None:
        self._choose(None if key is None else ("card", self._known(key).id))

    def see(self, card: Any) -> None:
        """Scroll to a card, unfolding its column and lane."""
        found = self._known(card)
        if self._column(found.column).folded:
            self.fold(found.column, False)
        if self._lanes and self._lane(found.lane).folded:
            self.fold_lane(found.lane, False)
        self._reveal = ("card", found.id)
        self.invalidate()

    def _choose(self, where: Where | None, reveal: bool = True) -> None:
        before = self.value
        self._chosen = where
        if reveal:
            self._reveal = where
        self.invalidate()
        if self.value != before:
            self._changed()

    def _data_changed(self) -> None:
        self._version += 1
        drag = self._drag
        if drag is not None and self._cards.get(drag.card.id) is not drag.card:
            self._stop_drag()  # what is dragged is not what it was
        chosen = self._chosen
        if chosen is not None and not self._exists(chosen):
            self._chosen = None
            if chosen[0] == "card":
                self._changed()
        if self._drag is not None:
            self._aim()
        self.invalidate()

    def _exists(self, where: Where) -> bool:
        if where[0] == "card":
            return where[1] in self._cards
        columns = [column.id for column in self._columns]
        return where[1] in columns and (where[0] == "column" or where[2] in [lane.id for lane in self._lanes])

    # -- measures

    def _height(self) -> int:
        height = self.winfo_height()
        return height if height >= 4 else int(self.cget("height"))

    def _width(self) -> int:
        width = self.winfo_width()
        return width if width >= 4 else int(self.cget("width"))

    @property
    def _head(self) -> int:
        return max(self.px(40), self.font(weight="bold").metrics("linespace") + self.px(16))

    def _wide(self, column: Column) -> int:
        return self.px(40) if column.folded else self.px(260)

    def _lefts(self) -> list[int]:
        """The left edge of every column in the content, and the width of the content after the last one."""
        lefts = [0]
        for column in self._columns:
            lefts.append(lefts[-1] + self._wide(column) + self.px(10))
        return lefts

    def _total(self) -> int:
        return max(0, self._lefts()[-1] - self.px(10))

    def _bottom(self) -> int:
        """Where the columns end: above the horizontal scroll bar when there is one."""
        return self._height() - (self.px(12) if self._total() > self._width() else 0)

    def _view(self) -> int:
        return max(1, self._bottom() - self._head - self.px(4))

    def _key_of(self, column: Any) -> Any:
        return None if self._lanes else column

    def _content(self, column: Any) -> int:
        """The height of what scrolls with a column."""
        if self._lanes:
            return max(self._ends.values(), default=0)
        return self._ends.get(column, 0)

    def _offset(self, column: Any) -> int:
        return self._offsets.get(self._key_of(column), 0)

    def _set_offset(self, column: Any, offset: float) -> bool:
        limited = max(0, min(round(offset), self._content(column) - self._view()))
        key = self._key_of(column)
        changed = limited != self._offsets.get(key, 0)
        self._offsets[key] = limited
        return changed

    def _set_across(self, across: float) -> bool:
        limited = max(0, min(round(across), self._total() - self._width()))
        changed, self._across = limited != self._across, limited
        return changed

    # -- the layout

    def _wrap(self, card: Card, width: int) -> tuple[list[str], list[str]]:
        title = " ".join((card.title or self.texts["untitled"])[:LONGEST].split())
        text = " ".join(card.text[:LONGEST].split())
        key = (title, text, width, self.font().metrics("linespace"))
        found = self._wrapped.get(key)
        if found is None:
            if len(self._wrapped) > 20000:
                self._wrapped.clear()
            lines = tiles.wrap_caption(self.font(), title, width, 3).split("\n")
            more = tiles.wrap_caption(self.font(0.9), text, width, 2).split("\n") if text else []
            found = self._wrapped[key] = lines, more
        return found

    def _card_height(self, card: Card, lines: tuple[list[str], list[str]]) -> int:
        height = self.px(20) + len(lines[0]) * self.font().metrics("linespace")
        if card.labels:
            height += self._chip() + self.px(6)
        if lines[1]:
            height += len(lines[1]) * self.font(0.9).metrics("linespace") + self.px(4)
        if card.due is not None or card.avatar:
            height += self._foot() + self.px(6)
        if card.progress is not None:
            height += self.px(14)
        return height

    def _chip(self) -> int:
        return max(self.px(18), self.font(0.8).metrics("linespace") + self.px(2))

    def _foot(self) -> int:
        return max(self.px(22), self.font(0.85).metrics("linespace"))

    def _arrange(self) -> None:
        """Work out where everything is in each column, unless nothing changed since the last time."""
        key = (self._version, self.px(100), self.font().metrics("linespace"), today(), self.on_add is None)
        if key == self._layout_key:
            return
        self._layout_key = key
        self._slots, self._tops, self._ends, self._where = {}, {}, {}, {}
        inner = self.px(260) - 2 * self.px(8) - 2 * self.px(10)
        gap, add = self.px(8), self.px(30) if self.on_add is not None else 0
        opened = [column for column in self._columns if not column.folded]
        for column in opened:
            self._slots[column.id] = []
        y = 0
        for lane in self._lanes or [None]:
            key_lane = None if lane is None else lane.id
            if lane is not None:
                for column in opened:
                    self._slots[column.id].append(_Slot("lane", y, y + self.px(30), key_lane))
                y += self.px(34)
                if lane.folded:
                    continue
            lowest = y
            for column in opened:
                place, slots = y, self._slots[column.id]
                for card_id in self._cells.get((column.id, key_lane), ()):
                    card = self._cards[card_id]
                    if not self.shown(card):
                        continue
                    height = self._card_height(card, self._wrap(card, inner))
                    slot = _Slot("card", place, place + height, key_lane, card_id)
                    slots.append(slot)
                    self._where[card_id] = slot
                    place += height + gap
                if add:
                    slots.append(_Slot("add", place, place + add, key_lane))
                    place += add + gap
                lowest = max(lowest, place)
                self._ends[column.id] = place
            y = lowest + (self.px(4) if lane is not None else 0)
        if self._lanes:
            self._ends = {column.id: y for column in opened}
        for column in opened:
            self._tops[column.id] = [slot.top for slot in self._slots[column.id]]

    def _ready(self) -> None:
        """The layout, and the scrolling kept within it."""
        self._arrange()
        self._set_across(self._across)
        for column in self._columns:
            if not column.folded:
                self._set_offset(column.id, self._offset(column.id))

    def _left_of(self, index: int) -> int:
        return self._lefts()[index] - self._across

    def card_area(self, card: Any) -> tuple[int, int, int, int] | None:
        """Left, top, right and bottom of a card on the widget, which may lie outside the view; None for a card that is
        hidden by the filter or by a fold."""
        found = self._known(card)
        self._ready()
        slot = self._where.get(found.id)
        if slot is None:
            return None
        index = [column.id for column in self._columns].index(found.column)
        left, top = self._left_of(index) + self.px(8), self._head + slot.top - self._offset(found.column)
        return left, top, left + self.px(244), top + slot.bottom - slot.top

    def _column_at(self, x: float, nearest: bool = False) -> int | None:
        if not self._columns:
            return None
        lefts = self._lefts()
        index = bisect.bisect_right(lefts, x + self._across) - 1
        if nearest:
            return max(0, min(len(self._columns) - 1, index))
        if not 0 <= index < len(self._columns) or x + self._across >= lefts[index] + self._wide(self._columns[index]):
            return None
        return index

    def part_at(self, x: int, y: int) -> tuple[Any, ...] | None:
        """What is at a place on the widget: ``("card", id)``, ``("column", id)`` for a heading or a folded column,
        ``("fold", id)`` for its chevron, ``("lane", column, lane)``, ``("add", column, lane)``, ``("thumb", column)``,
        ``("across",)`` for the horizontal scroll bar, or None."""
        self._ready()
        if self._total() > self._width() and y >= self._height() - self.px(12):
            return ("across",)
        index = self._column_at(x)
        if index is None:
            return None
        column = self._columns[index]
        left = self._left_of(index)
        if column.folded:
            return ("column", column.id) if 0 <= y < self._bottom() else None
        if 0 <= y < self._head:
            return ("fold", column.id) if x < left + self.px(30) else ("column", column.id)
        if not self._head <= y < self._bottom():
            return None
        if self._content(column.id) > self._view() and x >= left + self._wide(column) - self.px(8):
            return ("thumb", column.id)
        place = y - self._head + self._offset(column.id)
        at = bisect.bisect_right(self._tops[column.id], place) - 1
        if at >= 0:
            slot = self._slots[column.id][at]
            if place < slot.bottom and (slot.kind == "lane" or left + self.px(8) <= x < left + self.px(252)):
                if slot.kind == "card":
                    return ("card", slot.card)
                return (slot.kind, column.id, slot.lane)
        return None

    # -- drawing

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self._ready()
        if self._reveal is not None:
            self._scroll_to(self._reveal)
            if self.winfo_ismapped():
                self._reveal = None
        if not self._columns:
            self.create_text(width / 2, height / 2, text=self.texts["empty"], font=self.font(), fill=self.ink(palette, "text_muted"))
            return
        ground = palette["surface_alt"]
        head, bottom = self._head, self._bottom()
        lefts = self._lefts()
        first = max(0, bisect.bisect_right(lefts, self._across) - 1)
        for index in range(first, len(self._columns)):
            left = lefts[index] - self._across
            if left >= width:
                break
            column = self._columns[index]
            wide = self._wide(column)
            if column.folded:
                self._draw_folded(column, left, bottom, palette)
                continue
            self.create_rectangle(left, head - self.px(4), left + wide, bottom, fill=ground, width=0, tags="column")
            self._draw_slots(column, left, palette)
            # What scrolled out above the column is covered, then the heading goes on top.
            self.create_rectangle(left, 0, left + wide, head, fill=self.backdrop(), width=0, tags="cover")
            self.create_rectangle(left, bottom, left + wide, height, fill=self.backdrop(), width=0, tags="cover")
            self.round_rect(left, 0, left + wide, head, self.px(8), fill=ground, corners="top", tags="head")
            self._draw_head(column, left, palette)
            self._draw_thumb(column, left, palette)
        self._draw_across(width, height, palette)
        self._draw_drag()
        if self._chosen is None:
            self.ring(0, 0, width, height, palette, self.px(8))

    def _draw_head(self, column: Column, left: int, palette: dict[str, str]) -> None:
        head, wide, p = self._head, self._wide(column), palette
        middle = head / 2
        over = self.over_limit(column.id)
        warn = look.legible(self, p["warning"], [p["surface_alt"]], 4.5)
        if over:
            self.create_rectangle(left, head - self.px(3), left + wide, head, fill=warn, width=0, tags="warning")
        if self._hot == ("fold", column.id) and self.enabled:
            self.round_rect(left + self.px(4), middle - self.px(12), left + self.px(28), middle + self.px(12), self.px(6), fill=p["hover"])
        self.chevron(left + self.px(16), middle, self.ink(p, "text_muted"), "down")
        count = self._count_text(column)
        small = self.font(0.9, "bold")
        icon = self.px(14) if over else 0
        chip = small.measure(count) + self.px(14) + (icon + self.px(4) if over else 0)
        right = left + wide - self.px(8)
        high = self._chip() + self.px(2)
        fill = look.blend(self, p["surface"], p["warning"], 0.22) if over and self.enabled else p["surface"]
        self.round_rect(right - chip, middle - high / 2, right, middle + high / 2, high / 2, fill=fill,
                        outline=warn if over else "", tags="count")
        x = right - chip + self.px(7)
        if over:
            self.stamp(icons.image(self, "warning", icon, self.ink(p) if self.enabled else p["text_disabled"]), x, middle, "w", tags="warning")
            x += icon + self.px(4)
        self.create_text(x, middle, text=count, font=small, fill=self.ink(p), anchor="w", tags="count")
        font = self.font(weight="bold")
        room = right - chip - left - self.px(38)
        self.create_text(left + self.px(32), middle, text=ctl.fit_text(font, column.title[:LONGEST], int(room)), font=font, fill=self.ink(p), anchor="w",
                         tags="title")
        if self._chosen == ("column", column.id):
            self.ring(left + 1, 1, left + wide - 1, head - 1, p, self.px(8))
            if not self._focused:
                self.round_rect(left + 1, 1, left + wide - 1, head - 1, self.px(8), outline=p["border"], tags="ring")

    def _count_text(self, column: Column) -> str:
        total = self.count(column.id)
        text = str(total)
        if self._filter is not None:
            text = f"{sum(self.shown(self._cards[key]) for (where, _lane), keys in self._cells.items() if where == column.id for key in keys)} of {total}"
        return text if column.limit is None else f"{text} / {column.limit}"

    def _draw_folded(self, column: Column, left: int, bottom: int, palette: dict[str, str]) -> None:
        p, wide = palette, self._wide(column)
        over = self.over_limit(column.id)
        fill = p["hover"] if self._hot == ("column", column.id) and self.enabled else p["surface_alt"]
        warn = look.legible(self, p["warning"], [p["surface_alt"]], 4.5)
        self.round_rect(left, 0, left + wide, bottom, self.px(8), fill=fill, outline=warn if over else "", width=self.px(2), tags="column")
        self.chevron(left + wide / 2, self.px(20), self.ink(p, "text_muted"), "right")
        small, y = self.font(0.9, "bold"), self.px(46)
        if over:
            self.stamp(icons.image(self, "warning", self.px(16), self.ink(p)), left + wide / 2, y, "center", tags="warning")
            y += self.px(20)
        self.create_text(left + wide / 2, y, text=str(self.count(column.id)), font=small, fill=self.ink(p), tags="count")
        title = ctl.fit_text(self.font(weight="bold"), column.title[:LONGEST], int(bottom - y - self.px(30)))
        self.create_text(left + wide / 2, y + self.px(20), text=title, font=self.font(weight="bold"), fill=self.ink(p), angle=270, anchor="w", tags="title")
        if self._chosen == ("column", column.id):
            self.ring(left + 1, 1, left + wide - 1, bottom - 1, p, self.px(8))

    def _draw_slots(self, column: Column, left: int, palette: dict[str, str]) -> None:
        """What is in view in a column, and nothing else."""
        p, head, offset = palette, self._head, self._offset(column.id)
        slots, tops = self._slots.get(column.id, []), self._tops.get(column.id, [])
        first = max(0, bisect.bisect_right(tops, offset) - 1)
        last = bisect.bisect_left(tops, offset + self._view() + self.px(4))
        for slot in slots[first:last]:
            top, bottom = head + slot.top - offset, head + slot.bottom - offset
            if bottom <= head - self.px(4):
                continue
            if slot.kind == "card":
                card = self._cards[slot.card]
                self._draw_card(card, left + self.px(8), top, left + self.px(252), bottom, palette, "card")
            elif slot.kind == "add":
                if self._hot == ("add", column.id, slot.lane) and self.enabled:
                    self.round_rect(left + self.px(8), top, left + self.px(252), bottom, self.px(6), fill=p["hover"], tags="add")
                middle = (top + bottom) / 2
                self.stamp(icons.image(self, "plus", self.px(14), self.ink(p, "text_muted")), left + self.px(18), middle, "w", tags="add")
                self.create_text(left + self.px(38), middle, text=self.texts["add"], font=self.font(0.9), fill=self.ink(p, "text_muted"), anchor="w", tags="add")
            else:
                self._draw_lane(column, self._lane(slot.lane), left, top, bottom, palette)

    def _draw_lane(self, column: Column, lane: Lane, left: int, top: int, bottom: int, palette: dict[str, str]) -> None:
        p, wide, middle = palette, self._wide(column), (top + bottom) / 2
        if self._hot == ("lane", column.id, lane.id) and self.enabled:
            self.round_rect(left + self.px(4), top, left + wide - self.px(4), bottom, self.px(6), fill=p["hover"], tags="lane")
        self.create_rectangle(left + self.px(8), bottom, left + wide - self.px(8), bottom + 1, fill=p["border"], width=0, tags="lane")
        self.chevron(left + self.px(16), middle, self.ink(p, "text_muted"), "right" if lane.folded else "down")
        total = len(self._cells.get((column.id, lane.id), ()))
        font = self.font(0.9, "bold")
        title = ctl.fit_text(font, f"{lane.title[:LONGEST]} ({total})", wide - self.px(40))
        self.create_text(left + self.px(28), middle, text=title, font=font, fill=self.ink(p), anchor="w", tags="lane")
        if self._chosen == ("lane", column.id, lane.id):
            self.ring(left + self.px(4), top, left + wide - self.px(4), bottom, p, self.px(6))
            if not self._focused:
                self.round_rect(left + self.px(4), top, left + wide - self.px(4), bottom, self.px(6), outline=p["border"], tags="ring")

    def _draw_card(self, card: Card, left: int, top: int, right: int, bottom: int, palette: dict[str, str], tag: str) -> None:
        p, pad = palette, self.px(10)
        chosen = self._chosen == ("card", card.id) and tag == "card"
        ghost = tag == "drag"
        moving = self._drag is not None and self._drag.card.id == card.id and not ghost
        fill = p["surface"]
        if not self.enabled or moving:
            fill = p["surface_alt"]
        elif self._hot == ("card", card.id) and not chosen:
            fill = look.blend(self, p["surface"], p["hover"], 0.6)
        classic = self.classic
        outline, thick = "" if classic else p["border"], 1.0
        if (chosen or ghost) and self.enabled:
            outline, thick = look.style_colour(self, "focus", p["accent"]), float(look.focus_width(self))
        self.round_rect(left, top, right, bottom, self.px(8), fill=fill, outline=outline, width=thick, relief="raised" if classic else "", tags=tag)
        ink = self.ink(p) if not moving else p["text_disabled"]
        quiet = self.ink(p, "text_muted") if not moving else p["text_disabled"]
        lines = self._wrap(card, right - left - 2 * pad)
        x, y = left + pad, top + pad
        if card.labels:
            self._draw_labels(card, x, y, right - pad, p, tag, moving)
            y += self._chip() + self.px(6)
        font, small = self.font(), self.font(0.9)
        for line in lines[0]:
            self.create_text(x, y, text=line, font=font, fill=ink, anchor="nw", tags=tag)
            y += font.metrics("linespace")
        if lines[1]:
            y += self.px(4)
            for line in lines[1]:
                self.create_text(x, y, text=line, font=small, fill=quiet, anchor="nw", tags=tag)
                y += small.metrics("linespace")
        if card.due is not None or card.avatar:
            self._draw_foot(card, x, y + self.px(6), right - pad, p, tag, quiet)
            y += self._foot() + self.px(6)
        if card.progress is not None:
            y += self.px(8)
            track = look.faint(self, p, look.blend(self, p["surface"], p["border"], 0.8))
            self.round_rect(x, y, right - pad, y + self.px(6), self.px(3), fill=track, tags=tag)
            done = round((right - pad - x) * card.progress)
            if done > 0:
                colour = p["success" if card.progress >= 1 else "accent"] if self.enabled else p["text_disabled"]
                self.round_rect(x, y, x + max(self.px(6), done), y + self.px(6), self.px(3), fill=colour, tags=(tag, "progress"))

    def _draw_labels(self, card: Card, x: int, y: int, right: int, palette: dict[str, str], tag: str, moving: bool) -> None:
        p, font, high = palette, self.font(0.8), self._chip()
        for index, label in enumerate(card.labels):
            text = " ".join(label.text[:LONGEST].split())
            rest = len(card.labels) - index - 1
            room = right - x - (font.measure(f"+{rest}") + self.px(8) if rest else 0)
            wide = font.measure(text) + self.px(14)
            if wide > room:
                if index and room < self.px(40):
                    self.create_text(x, y + high / 2, text=f"+{rest + 1}", font=font, fill=self.ink(p, "text_muted"), anchor="w", tags=tag)
                    return
                text, wide = ctl.fit_text(font, text, int(room - self.px(14))), room
            base = p.get(label.colour) or label.colour
            if not self.enabled or moving:
                base = p["border"]
            fill = look.blend(self, p["surface"], base, 0.22)
            edge = look.legible(self, base, [p["surface"]], 3.0) if paint.shape_of(self).contrast else ""
            self.round_rect(x, y, x + wide, y + high, self.px(6), fill=fill, outline=edge, tags=tag)
            self.create_text(x + self.px(7), y + high / 2, text=text, font=font, fill=self.ink(p), anchor="w", tags=tag)
            x += wide + self.px(4)

    def _draw_foot(self, card: Card, x: int, y: int, right: int, palette: dict[str, str], tag: str, quiet: str) -> None:
        p, high, font = palette, self._foot(), self.font(0.85)
        middle = y + high / 2
        if card.due is not None:
            now = today()
            text = f"{card.due.day} {calendar.month_abbr[card.due.month]}" + (f" {card.due.year}" if card.due.year != now.year else "")
            text = self.texts["due"].replace("{date}", text)
            colour, urgent = quiet, ""
            if card.due <= now and self.enabled and (card.progress is None or card.progress < 1):
                urgent = "danger" if card.due < now else "warning"
                colour = look.legible(self, p[urgent], [p["surface"]], 4.5)
            self.stamp(icons.image(self, "warning" if urgent else "calendar", self.px(14), colour), x, middle, "w", tags=(tag, urgent or "due"))
            self.create_text(x + self.px(19), middle, text=text, font=font, fill=colour, anchor="w", tags=(tag, "due"))
        if card.avatar:
            size = self.px(22)
            colour = indicators.AVATAR_COLOURS[sum(map(ord, card.avatar[:LONGEST])) % len(indicators.AVATAR_COLOURS)]
            colour = look.legible(self, colour, ["#ffffff"]) if self.enabled else p["border"]
            self.disc(right - size / 2, middle, size / 2, fill=colour, tags=tag)
            self.create_text(right - size / 2, middle, text=indicators.initials(card.avatar[:LONGEST]), font=self.font(0.75, "bold"),
                             fill="#ffffff" if self.enabled else p["text_disabled"], tags=(tag, "avatar"))

    def _thumb_box(self, column: Column, left: int) -> tuple[int, int, int, int] | None:
        content, view = self._content(column.id), self._view()
        if content <= view:
            return None
        long = max(self.px(24), round(view * view / content))
        top = self._head + round((view - long) * self._offset(column.id) / (content - view))
        right = left + self._wide(column) - self.px(1)
        return right - self.px(5), top, right, top + long

    def _draw_thumb(self, column: Column, left: int, palette: dict[str, str]) -> None:
        box = self._thumb_box(column, left)
        if box is not None:
            fill = palette["text_muted"] if self._thumb and self._thumb[0] == column.id else palette["border"]
            self.round_rect(*box, self.px(3), fill=fill, tags="thumb")

    def _across_box(self) -> tuple[int, int, int, int] | None:
        total, width, height = self._total(), self._width(), self._height()
        if total <= width:
            return None
        long = max(self.px(24), round(width * width / total))
        left = round((width - long) * self._across / (total - width))
        return left, height - self.px(8), left + long, height - self.px(2)

    def _draw_across(self, width: int, height: int, palette: dict[str, str]) -> None:
        box = self._across_box()
        if box is not None:
            fill = palette["text_muted"] if self._thumb and self._thumb[0] == "across" else palette["border"]
            self.round_rect(*box, self.px(3), fill=fill, tags="thumb")

    def _draw_drag(self) -> None:
        """The card under the pointer and the line where it would go. Only this is drawn again while the pointer moves."""
        self.delete("drag", "drop")
        drag = self._drag
        if drag is None:
            return
        kept, self._pictures = self._pictures, []
        palette = look.colours(self, self._override)
        x, y = self._pointer[0] - drag.grab[0], self._pointer[1] - drag.grab[1]
        self._draw_card(drag.card, x, y, x + drag.size[0], y + drag.size[1], palette, "drag")
        if drag.line is not None:  # on top: the card under the pointer must not hide where it will land
            left, right, y = drag.line
            colour = look.style_colour(self, "focus", palette["accent"])
            self.create_rectangle(left, y - self.px(2), right, y + self.px(2), fill=colour, width=0, tags="drop")
            for x in (left, right):
                self.disc(x, y, self.px(4), fill=colour, tags="drop")
        self._paints, self._pictures = self._pictures, kept

    # -- the pointer

    def _motion(self, event: tk.Event) -> None:
        part = self.part_at(event.x, event.y) if self.enabled and self._drag is None else None
        shape = "hand2" if part is not None and part[0] not in ("thumb", "across") else ""
        if str(self.cget("cursor")) != shape:
            tk.Canvas.configure(self, cursor=shape)
        if part != self._hot:
            self._hot = part
            self.invalidate()

    def _leave(self, _event: tk.Event) -> None:
        if self._hot is not None:
            self._hot = None
            self.invalidate()

    def _press(self, event: tk.Event) -> None:
        self._press_at = self._thumb = None
        self._just_dragged = False
        if not self.enabled:
            return
        part = self.part_at(event.x, event.y)
        if part is None:
            self._choose(None)
            return
        if part[0] == "across":
            box = self._across_box()
            if box is not None and not box[0] <= event.x < box[2]:  # a page towards the click
                self._set_across(self._across + (self._width() if event.x >= box[2] else -self._width()))
            self._thumb = "across", event.x, self._across
        elif part[0] == "thumb":
            column = self._column(part[1])
            box = self._thumb_box(column, self._left_of(self._columns.index(column)))
            if box is not None and not box[1] <= event.y < box[3]:
                self._set_offset(column.id, self._offset(column.id) + (self._view() if event.y >= box[3] else -self._view()))
            self._thumb = column.id, event.y, self._offset(column.id)
        else:
            self._press_at = event.x, event.y, part
            if part[0] == "card":
                self._choose(part, reveal=False)
        self.invalidate()

    def _dragged(self, event: tk.Event) -> None:
        self._pointer = event.x, event.y
        if not self.enabled:
            return
        if self._thumb is not None:
            self._drag_thumb(event)
            return
        if self._drag is None:
            if self._press_at is None or self._press_at[2] is None or self._press_at[2][0] != "card":
                return
            x, y, part = self._press_at
            card = self._cards.get(part[1])
            area = None if card is None else self.card_area(card)
            if card is None or area is None or max(abs(event.x - x), abs(event.y - y)) < self.px(4):
                return
            self._drag = _Drag(card, (x - area[0], y - area[1]), (area[2] - area[0], area[3] - area[1]))
            self._hot = None
            self._aim()
            self.redraw()  # the card itself becomes pale
        else:
            self._aim()
            self._draw_drag()
        self._creep()

    def _drag_thumb(self, event: tk.Event) -> None:
        assert self._thumb is not None
        key, start, offset = self._thumb
        if key == "across":
            box = self._across_box()
            if box is not None:
                track = max(1, self._width() - (box[2] - box[0]))
                self._set_across(offset + (event.x - start) * (self._total() - self._width()) / track)
        elif key in self._slots:
            column = self._column(key)
            box = self._thumb_box(column, 0)
            if box is not None:
                track = max(1, self._view() - (box[3] - box[1]))
                self._set_offset(key, offset + (event.y - start) * (self._content(key) - self._view()) / track)
        self.invalidate()

    def _aim(self) -> None:
        """Where the dragged card would go, from where the pointer is."""
        drag = self._drag
        if drag is None:
            return
        self._ready()
        drag.line, drag.before = None, None
        x, y = self._pointer
        index = self._column_at(x, nearest=True)
        if index is None:
            drag.column = None
            return
        column = self._columns[index]
        drag.column = column.id
        left = self._left_of(index)
        if column.folded:
            drag.lane = drag.card.lane
            drag.line = left + self.px(4), left + self._wide(column) - self.px(4), self._bottom() - self.px(12)
            return
        offset = self._offset(column.id)
        place = max(self._head, min(self._bottom() - 1, y)) - self._head + offset
        lane = self._lanes[0] if self._lanes else None
        for one in self._lanes:
            heading = next(slot for slot in self._slots[column.id] if slot.kind == "lane" and slot.lane == one.id)
            if place >= heading.top:
                lane = one
        drag.lane = None if lane is None else lane.id
        cards = [slot for slot in self._slots[column.id] if slot.kind == "card" and slot.lane == drag.lane and slot.card != drag.card.id]
        below = next((slot for slot in cards if place < (slot.top + slot.bottom) / 2), None)
        if below is not None:
            drag.before = below.card
            line = below.top - self.px(4)
        elif cards:
            line = cards[-1].bottom + self.px(4)
        elif lane is not None:
            line = next(slot for slot in self._slots[column.id] if slot.kind == "lane" and slot.lane == lane.id).bottom + self.px(4)
        else:
            line = 0
        screen = max(self._head, min(self._bottom() - self.px(2), self._head + line - offset))
        drag.line = left + self.px(8), left + self.px(252), screen

    def _creep(self) -> None:
        """Scroll while a drag is held at an edge."""
        if self._creep_job is None and self._drag is not None:
            self._creep_step(move=False)

    def _creep_step(self, move: bool = True) -> None:
        self._creep_job = None
        drag = self._drag
        if drag is None:
            return
        x, y = self._pointer
        near, moved = self.px(28), False
        across = -1 if x < near else 1 if x > self._width() - near else 0
        down = -1 if y < self._head + near else 1 if y > self._bottom() - near else 0
        can_across = across and (self._across > 0 if across < 0 else self._across < self._total() - self._width())
        can_down = bool(down) and drag.column in self._slots and (
            self._offset(drag.column) > 0 if down < 0 else self._offset(drag.column) < self._content(drag.column) - self._view())
        if not can_across and not can_down:
            return
        if move:
            if can_across:
                moved |= self._set_across(self._across + across * self.px(20))
            if can_down:
                moved |= self._set_offset(drag.column, self._offset(drag.column) + down * self.px(16))
            if moved:
                self._aim()
                self.redraw()
        self._creep_job = look.later(self, self._creep_step, CREEP_MS)

    def _stop_drag(self) -> bool:
        busy = self._drag is not None
        self._drag = self._press_at = None
        if self._creep_job is not None:
            look.cancel_later(self, self._creep_job)
            self._creep_job = None
        if busy:
            self.delete("drag", "drop")
            self.invalidate()
        return busy

    def _release(self, event: tk.Event) -> None:
        pressed, drag = self._press_at, self._drag
        if self._thumb is not None:
            self._thumb = None
            self.invalidate()
            return
        if drag is not None:
            self._pointer = event.x, event.y
            self._aim()
            self._stop_drag()
            self._just_dragged = True
            self._drop(drag)
            return
        self._press_at = None
        if pressed is None or not self.enabled or pressed[2] is None:
            return
        part = self.part_at(event.x, event.y)
        if part != pressed[2]:
            return
        if part[0] == "fold":
            self.fold(part[1])
            self._choose(("column", part[1]), reveal=False)
        elif part[0] == "column":
            if self._column(part[1]).folded:
                self.fold(part[1], False)
            self._choose(part)
        elif part[0] == "lane":
            self.fold_lane(part[2], not self._lane(part[2]).folded)
            self._choose(part, reveal=False)
        elif part[0] == "add":
            self._ask_add(part[1], part[2])

    def _drop(self, drag: _Drag) -> None:
        card = self._cards.get(drag.card.id)
        if card is not drag.card or drag.column is None:
            return
        lane = drag.lane if self._lanes else card.lane
        rest = [key for key in self._cells.get((drag.column, lane if self._lanes else None), ()) if key != card.id]
        if drag.before in rest:
            index = rest.index(drag.before)
        else:
            shown = [position for position, key in enumerate(rest) if key in self._where]
            index = shown[-1] + 1 if shown else len(rest)
        if self._cell(card) == (drag.column, lane if self._lanes else None):
            after = [*rest[:index], card.id, *rest[index:]]
            if [key for key in after if key in self._where] == [key for key in self._cells[self._cell(card)] if key in self._where]:
                return  # dropped where it was: it does not pass the cards that the filter hides
        self._user_move(card, drag.column, lane, index)

    def _user_move(self, card: Card, column: Any, lane: Any, index: int) -> bool:
        """A move by the user: ``on_move`` may refuse it, ``on_moved`` hears of it."""
        here = self._cells[self._cell(card)]
        if self._cell(card) == (column, lane if self._lanes else None) and here.index(card.id) == index:
            return False
        if self.on_move is not None and self.on_move(card, column, lane, index) is False:
            return False
        # The program may have closed the window, changed the card or taken the column away while it was asked.
        if not look.alive(self) or self._cards.get(card.id) is not card or column not in [one.id for one in self._columns] \
                or self._lanes and lane not in [one.id for one in self._lanes]:
            return False
        moved = self._move(card, column, lane, index)
        if self.on_moved is not None:
            self.on_moved(moved, column, lane, index)
        return True

    def _double(self, event: tk.Event) -> str:
        if self._just_dragged:  # the press before this one was a drag, not a click
            self._press(event)
            return "break"
        part = self.part_at(event.x, event.y) if self.enabled else None
        self._press_at = None
        if part is not None and part[0] == "card":
            self._open(part[1])
        return "break"

    def _open(self, key: Any) -> None:
        card = self._cards.get(key)
        if card is not None and self.on_open is not None:
            self.on_open(card)

    def _ask_add(self, column: Any, lane: Any = None) -> None:
        if self.on_add is not None:
            if lane is None and self._lanes:
                lane = self._lanes[0].id
            self.on_add(column, lane)

    def _wheel(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        self._ready()
        step = navigation._wheel_step(event) * self.px(48)
        moved = False
        if event.state & 0x1:  # Shift
            moved = self._set_across(self._across + step)
        else:
            index = self._column_at(event.x, nearest=True)
            if index is not None and not self._columns[index].folded:
                column = self._columns[index].id
                moved = self._set_offset(column, self._offset(column) + step)
        if not moved:
            return None  # at its end: what is around the board may scroll
        if self._drag is not None:
            self._pointer = event.x, event.y
            self._aim()
        self.redraw()
        return "break"

    # -- the keys

    def _stops(self, column: Column) -> list[Where]:
        """The heading of a column and what is below it, from top to bottom."""
        self._ready()
        found: list[Where] = [("column", column.id)]
        for slot in self._slots.get(column.id, ()):
            if slot.kind == "card":
                found.append(("card", slot.card))
            elif slot.kind == "lane":
                found.append(("lane", column.id, slot.lane))
        return found

    def _home(self) -> tuple[int, int]:
        """The column of the keyboard cursor, and its place among the stops there."""
        chosen = self._chosen
        if chosen is None:
            return 0, 0
        key = self._cards[chosen[1]].column if chosen[0] == "card" else chosen[1]
        index = [column.id for column in self._columns].index(key)
        stops = self._stops(self._columns[index])
        return index, stops.index(chosen) if chosen in stops else 0

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled or not self._columns:
            return None
        name = event.keysym
        if name == "Escape":
            if self._stop_drag():
                self._just_dragged = True
                return "break"
            if self._chosen is None:
                return None  # a dialog closes on this one
            self._choose(None)
            return "break"
        if self._drag is not None:
            return "break"
        arrows = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}
        if name in arrows:
            self._walk(*arrows[name])
        elif name in ("Home", "End", "Prior", "Next"):
            index, place = self._home()
            stops = self._stops(self._columns[index])
            target = {"Home": 1, "End": len(stops) - 1, "Prior": place - 8, "Next": place + 8}[name]
            self._choose(stops[max(0, min(len(stops) - 1, target))])
        elif name in ("Return", "KP_Enter", "space"):
            self._activate(name == "space")
        elif name in ("Insert", "n", "N") and not event.state & 0x4:
            index, _place = self._home()
            column = self._columns[index]
            chosen = self._chosen
            lane = self._cards[chosen[1]].lane if chosen is not None and chosen[0] == "card" else chosen[2] if chosen and chosen[0] == "lane" else None
            self._ask_add(column.id, lane)
        else:
            return None
        return "break"

    def _alt(self, dx: int, dy: int) -> str | None:
        if not self.enabled or not self._columns:
            return None
        if self._drag is None:
            self._shift(dx, dy)
        return "break"

    def _activate(self, space: bool) -> None:
        chosen = self._chosen
        if chosen is None:
            return
        if chosen[0] == "card":
            self._open(chosen[1])
        elif chosen[0] == "lane":
            self.fold_lane(chosen[2], not self._lane(chosen[2]).folded)
        elif space or self._column(chosen[1]).folded:
            self.fold(chosen[1], not self._column(chosen[1]).folded)
        else:
            self._ask_add(chosen[1])

    def _walk(self, dx: int, dy: int) -> None:
        if self._chosen is None:
            stops = self._stops(self._columns[0])
            self._choose(stops[1] if len(stops) > 1 else stops[0])
            return
        index, place = self._home()
        stops = self._stops(self._columns[index])
        if dy:
            self._choose(stops[max(0, min(len(stops) - 1, place + dy))])
            return
        other = max(0, min(len(self._columns) - 1, index + dx))
        if other == index:
            return
        column = self._columns[other]
        there = self._stops(column)
        chosen = stops[place]
        if chosen[0] == "lane":
            target = ("lane", column.id, chosen[2])
        elif chosen[0] == "card":
            lane = self._cards[chosen[1]].lane if self._lanes else None
            mine = [stop for stop in stops if stop[0] == "card" and (not self._lanes or self._cards[stop[1]].lane == lane)]
            theirs = [stop for stop in there if stop[0] == "card" and (not self._lanes or self._cards[stop[1]].lane == lane)]
            heading = ("lane", column.id, lane) if self._lanes else there[0]
            target = theirs[min(mine.index(chosen), len(theirs) - 1)] if theirs else heading
        else:
            target = there[0]
        self._choose(target if target in there else there[0])

    def _shift(self, dx: int, dy: int) -> None:
        """Move the chosen card with the keys, within what the filter shows."""
        if self._chosen is None or self._chosen[0] != "card":
            return
        card = self._cards[self._chosen[1]]
        self._ready()
        if card.id not in self._where:
            return
        lane = card.lane if self._lanes else None
        cell = self._cells[(card.column, lane)]
        rest = [key for key in cell if key != card.id]
        here = cell.index(card.id)
        column = card.column
        if dy:
            visible = [key for key in cell if key in self._where]
            place = visible.index(card.id) + dy
            if 0 <= place < len(visible):
                other = rest.index(visible[place])
                index = other if dy < 0 else other + 1
            elif self._lanes:  # past the end of the lane: into the next open one
                lanes = [one.id for one in self._lanes if not one.folded]
                at = lanes.index(lane) + dy
                if not 0 <= at < len(lanes):
                    return
                lane = lanes[at]
                index = len(self._cells.get((column, lane), ())) if dy < 0 else 0
            else:
                return
        else:
            at = [one.id for one in self._columns].index(column) + dx
            if not 0 <= at < len(self._columns):
                return
            column = self._columns[at].id
            index = min(here, len(self._cells.get((column, lane), ())))
        moved = self._user_move(card, column, lane if self._lanes else card.lane, index)
        # ``on_moved`` may have closed the window, or taken the card or the column away.
        if moved and look.alive(self) and card.id in self._cards and any(one.id == column for one in self._columns):
            if self._column(column).folded:
                self._choose(("column", column))
            else:
                self._choose(("card", card.id))

    def _scroll_to(self, where: Where) -> None:
        """Scroll as little as needed to show a heading or a card."""
        if not self._exists(where):
            return
        key = self._cards[where[1]].column if where[0] == "card" else where[1]
        index = [column.id for column in self._columns].index(key)
        lefts, width = self._lefts(), self._width()
        left, right = lefts[index], lefts[index] + self._wide(self._columns[index])
        self._set_across(min(left, max(self._across, right - width)))
        slot = self._where.get(where[1]) if where[0] == "card" else None
        if where[0] == "lane":
            slot = next((one for one in self._slots.get(key, ()) if one.kind == "lane" and one.lane == where[2]), None)
        if slot is None:
            return
        offset, view = self._offset(key), self._view()
        if slot.top < offset:
            self._set_offset(key, slot.top)
        elif slot.bottom > offset + view:
            self._set_offset(key, min(slot.top, slot.bottom - view + self.px(4)))

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._stop_drag()
            self._thumb = self._hot = None
            tk.Canvas.configure(self, cursor="")

    def _forget(self, event: tk.Event) -> None:
        if event.widget is self and self._creep_job is not None:
            look.cancel_later(self, self._creep_job)
            self._creep_job = None
        super()._forget(event)


__all__ = ["Card", "Column", "KanbanBoard", "Label", "Lane", "TEXTS"]
